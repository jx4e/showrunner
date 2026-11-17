"""The Demo object a demo script drives: page access and timed voiceover blocks.

All narration audio is resolved before recording starts (see runner.record), so
nothing here blocks outside Playwright while the screencast is running. Every
wait goes through `page.wait_for_timeout`: a plain `time.sleep` would starve
Playwright's event loop and freeze frames in the video.
"""
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Locator, Page

from .capture import Capture
from .render import Cue

DEFAULT_PAD = 0.25


class NarrationError(Exception):
    """A narration key is unknown, duplicated, spoken twice, or never spoken."""


class AuthExpired(Exception):
    """The saved auth profile is missing or no longer signed in."""


class RemoteURLRefused(Exception):
    """base_url is not localhost and the demo did not set allow_remote."""


class DevServerDown(Exception):
    """base_url did not respond before recording."""


class Demo:
    def __init__(self, page: Page, capture: Capture,
                 lines: dict[str, tuple[Path | None, float]], base_url: str):
        """`lines` maps each narration key to its pre-resolved (audio path, duration).

        A path of None means dry run: the block is timed but no audio cue is laid.
        """
        self.page = page
        self.base_url = base_url
        self.timeline: list[Cue] = []
        self.first_cue_at: float | None = None
        self._capture = capture
        self._lines = dict(lines)
        self._spoken: set[str] = set()

    @contextmanager
    def voiceover(self, key: str, pad: float = DEFAULT_PAD) -> Iterator[float]:
        """Start line `key` now, run the block, then wait out the rest of the line + pad."""
        if key not in self._lines:
            raise NarrationError(f"unknown narration key {key!r}")
        if key in self._spoken:
            raise NarrationError(f"narration key {key!r} spoken twice")
        path, duration = self._lines[key]
        start = self._capture.elapsed()
        if self.first_cue_at is None:
            self.first_cue_at = start
        if path is not None:
            self.timeline.append(Cue(path, start))
        self._spoken.add(key)
        yield duration
        remaining = start + duration + pad - self._capture.elapsed()
        if remaining > 0:
            self.page.wait_for_timeout(remaining * 1000)

    def click(self, locator: Locator, glide_ms: int = 600) -> None:
        """Glide the fake cursor to the element's center, pulse, then click it."""
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        if box is not None:
            # evaluate awaits the glide promise while Playwright's loop keeps pumping frames
            self.page.evaluate(
                "([x, y, ms]) => window.__showrunner.moveTo(x, y, ms)",
                [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, glide_ms])
            self.page.evaluate("() => window.__showrunner.pulse()")
            self.page.wait_for_timeout(120)
        locator.click()

    def type(self, locator: Locator, text: str, delay_ms: int = 60) -> None:
        self.click(locator)
        locator.press_sequentially(text, delay=delay_ms)

    def highlight(self, locator: Locator, ms: int = 1500) -> None:
        """Draw a fading ring around the element for `ms`."""
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        if box is not None:
            self.page.evaluate("([r, ms]) => window.__showrunner.ring(r, ms)", [box, ms])
        self.page.wait_for_timeout(ms)

    def pause(self, seconds: float) -> None:
        self.page.wait_for_timeout(seconds * 1000)

    def capture_elapsed(self) -> float:
        """Seconds on the capture clock (video t=0 is the first frame)."""
        return self._capture.elapsed()

    def check_all_spoken(self) -> None:
        unspoken = [k for k in self._lines if k not in self._spoken]
        if unspoken:
            raise NarrationError(
                "narration never spoken: " + ", ".join(repr(k) for k in unspoken))
