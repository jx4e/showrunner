"""Browser capture: CDP screencast assembled with ffmpeg.

`Capture.elapsed()` is the single clock for narration cues. See
docs/superpowers/specs/capture-spike-result.md for the method and anchor rule.
"""
import base64
import shutil
import subprocess
import time
from pathlib import Path

from playwright.sync_api import Browser, BrowserContext, CDPSession, Error, Page

WIDTH, HEIGHT, FPS = 1920, 1080, 30
ZOOM_SCALE = 2  # record at twice the output size so zoomed-in shots stay sharp
# device_scale_factor alone still yields 1x screencast frames; Chromium needs this flag too
LAUNCH_ARGS = [f"--force-device-scale-factor={ZOOM_SCALE}"]
CURSOR_JS = Path(__file__).with_name("cursor.js")


class Capture:
    def __init__(self, context: BrowserContext, page: Page, out_dir: Path, scale: int = 1):
        self._context = context
        self._page = page
        self._out_dir = out_dir
        self._size = (WIDTH * scale, HEIGHT * scale)
        self._frames_dir = out_dir / "frames"
        self._frames_dir.mkdir(parents=True, exist_ok=True)
        self._timestamps: list[float] = []
        self.new_page_times: list[float] = []  # when each page replaced the one before it
        self._cdp: CDPSession = context.new_cdp_session(page)
        self._cdp.on("Page.screencastFrame", self._on_frame)
        self._cdp.on("Page.frameNavigated", self._on_navigated)
        self._a0 = time.monotonic()  # anchor: immediately before startScreencast
        self._cdp.send("Page.startScreencast", {
            "format": "jpeg", "quality": 90,
            "maxWidth": self._size[0], "maxHeight": self._size[1], "everyNthFrame": 1,
        })
        self._cdp.send("Page.enable")  # or frameNavigated is never sent

    @classmethod
    def new_context(cls, browser: Browser, out_dir: Path, storage_state: Path | None,
                    base_url: str | None = None,
                    scale: int = 1) -> tuple["Capture", BrowserContext, Page]:
        """`scale` > 1 needs a browser launched with LAUNCH_ARGS."""
        context = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            device_scale_factor=scale,
            storage_state=str(storage_state) if storage_state else None,
            base_url=base_url,
        )
        context.add_init_script(path=CURSOR_JS)  # before the page exists: every nav gets it
        page = context.new_page()
        return cls(context, page, Path(out_dir), scale), context, page

    def _on_frame(self, params: dict) -> None:
        index = len(self._timestamps)
        (self._frames_dir / f"{index:05d}.jpg").write_bytes(base64.b64decode(params["data"]))
        self._timestamps.append(params["metadata"]["timestamp"])
        try:
            self._cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
        except Error as e:
            # teardown races the last frames: a closed session/target is expected
            if "closed" not in str(e).lower():
                raise

    def _on_navigated(self, params: dict) -> None:
        """A new document is in place, though it may still be loading.

        Playwright's own `framenavigated` won't do: it also fires when a page only changes its
        address, and `domcontentloaded` can fire long after the page is on show.
        """
        if "parentId" not in params["frame"]:  # not an iframe
            self.new_page_times.append(self.elapsed())

    def elapsed(self) -> float:
        """Seconds since video t=0."""
        return time.monotonic() - self._a0

    def finish(self, end: float | None = None) -> Path:
        """Stop capture, close the context, and return the raw mp4 path.

        `end` caps the video at that capture time (default: now). The runner passes the
        moment the last narration line finished so teardown footage is cut.
        """
        duration = self.elapsed() if end is None else end
        self._cdp.send("Page.stopScreencast")
        self._context.close()
        if not self._timestamps:
            raise RuntimeError("screencast produced no frames")
        f0 = self._timestamps[0]
        end = f0 + duration
        lines = []
        for i, ts in enumerate(self._timestamps):
            nxt = self._timestamps[i + 1] if i + 1 < len(self._timestamps) else end
            lines.append(f"file '{i:05d}.jpg'\nduration {max(nxt - ts, 0.001):.6f}\n")
        lines.append(f"file '{len(self._timestamps) - 1:05d}.jpg'\n")
        listing = self._frames_dir / "list.txt"
        listing.write_text("".join(lines))
        out = self._out_dir / "raw.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
             "-t", f"{end - f0:.3f}",
             "-vf", f"scale={self._size[0]}:{self._size[1]}:flags=lanczos,fps={FPS}",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(out)],
            check=True)
        shutil.rmtree(self._frames_dir)
        return out
