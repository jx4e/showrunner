"""Draw a page's animations one frame at a time, so they are smooth and the same on every run.

Nothing here plays in real time. The page's clock is stopped before it loads, and each
frame moves every CSS and Web Animation to that frame's moment and takes a screenshot.
Movement driven by anything else (timers, videos, animated GIFs) isn't supported.
"""
import base64
import math
import subprocess
from pathlib import Path

from playwright.sync_api import BrowserContext, Page

from .render import FPS

WIDTH, HEIGHT = 1920, 1080

# Returns what is on screen as a string: the same string means the same picture.
# An animation that only appears part way, when its element is first displayed, starts then.
SEEK = """ms => {
  const seen = window.__showrunnerSeen ??= new Map();
  for (let found = true; found;) {  // moving one animation can reveal another
    for (const [a, { start, from }] of seen) {
      if (a.playState === 'idle') seen.delete(a);  // its element is gone
      else a.currentTime = from + (ms - start) * a.playbackRate;
    }
    found = false;
    for (const a of document.getAnimations()) {
      if (seen.has(a) || a.playState !== 'running' || a.timeline !== document.timeline) continue;
      seen.set(a, { start: ms, from: a.currentTime ?? 0 });
      a.pause();
      found = true;
    }
  }
  return JSON.stringify([...seen.keys()].map(a => {
    const t = a.effect.getComputedTiming();
    return [t.progress, t.currentIteration];
  }));
}"""

SETTLE = """selector => {
  const seen = new Set();
  for (let count = -1; count !== seen.size;) {
    count = seen.size;
    for (const a of document.getAnimations())
      if (a.playState === 'running' && a.timeline === document.timeline
          && a.effect.target?.matches(selector)) { a.pause(); seen.add(a); }
    const ends = [...seen].map(a => a.effect.getComputedTiming().endTime).filter(isFinite);
    for (const a of seen) a.currentTime = Math.max(0, ...ends);
  }
}"""


def stopped_page(context: BrowserContext, height: int = HEIGHT) -> Page:
    """A page whose animations wait at their first frame until `film` or `settle` moves them."""
    page = context.new_page()
    page.set_viewport_size({"width": WIDTH, "height": height})
    session = context.new_cdp_session(page)
    session.send("Animation.enable")
    session.send("Animation.setPlaybackRate", {"playbackRate": 0})
    return page


def is_animated(page: Page) -> bool:
    return page.evaluate(SEEK, 0) != "[]"


def settle(page: Page, selector: str = "*") -> None:
    """Move the animations of matching elements to when all the ones that end have ended."""
    page.evaluate(SETTLE, selector)


def film(page: Page, seconds: float, out: Path,
         size: tuple[int, int] = (WIDTH, HEIGHT), detail: int = 1, draw: str = SEEK) -> Path:
    """Save what a `stopped_page` shows, from its start, as a lossless video with transparency.

    `size` is how much of the page to film, from its top left corner, and `detail` how many pixels
    to draw for each of the page's, across and down. `draw` is called as SEEK is, for a page that
    moves more than its animations.

    The video ends at the last change, however long `seconds` is; render.mux holds that frame.
    A full-screen 10 s animation takes about 25 s and 200 MB. Of the lossless formats with
    transparency, PNG was smallest (FFV1 330 MB, QuickTime Animation 1.3 GB), all as fast.
    """
    session = page.context.new_cdp_session(page)
    session.send("Emulation.setDefaultBackgroundColorOverride",
                 {"color": {"r": 0, "g": 0, "b": 0, "a": 0}})

    def shoot(scale: float) -> bytes:  # a third of the time page.screenshot takes
        clip = {"x": 0, "y": 0, "width": size[0], "height": size[1], "scale": scale}
        shot = session.send("Page.captureScreenshot",
                            {"format": "png", "optimizeForSpeed": True, "clip": clip})
        return base64.b64decode(shot["data"])

    # Recording launches Chromium at 2x, which the page can't see: read it off a PNG's header.
    # Chromium may also draw its first frame very slightly differently, so throw one away.
    page.evaluate(draw, 0)
    scale = detail * size[0] / int.from_bytes(shoot(1.0)[16:20], "big")
    shoot(scale)

    # Chromium leaves transparency out of a fully opaque frame's PNG. Unless told otherwise,
    # ffmpeg would take a first frame like that to mean the whole video has none.
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS),
           "-c:v", "png", "-i", "-", "-c:v", "png", "-pix_fmt", "rgba", str(out)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as ffmpeg:
        assert ffmpeg.stdin is not None
        shown, png, repeats = None, b"", 0
        for i in range(max(1, math.ceil(seconds * FPS))):
            state = page.evaluate(draw, i * 1000 / FPS)
            if state == shown:
                repeats += 1
                continue
            for _ in range(repeats):  # a pause between two movements
                ffmpeg.stdin.write(png)
            shown, png, repeats = state, shoot(scale), 0
            ffmpeg.stdin.write(png)
    if ffmpeg.returncode:
        raise subprocess.CalledProcessError(ffmpeg.returncode, cmd)
    session.detach()
    return out
