"""The Demo object a demo script drives: page access and timed voiceover blocks.

All narration audio is resolved before recording starts (see runner.record), so
nothing here blocks outside Playwright while the screencast is running. Every
wait goes through `page.wait_for_timeout`: a plain `time.sleep` would starve
Playwright's event loop and freeze frames in the video.
"""
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, replace
from math import inf
from pathlib import Path

from playwright.sync_api import Locator, Page

from .capture import Capture
from ..components import images
from ..components.component import Component, ComponentError, find_component
from ..components.steps import check_set_times, fit
from ..video.callouts import Callout, CalloutError, Element, Steps, check_steps, check_text
from ..video.marks import Mark, Spotlight
from ..video.overlays import FADE, Slide
from ..video.render import HEIGHT, WIDTH, View, Zoom

DEFAULT_PAD = 0.25
AUTO_ZOOM_MAX = 2.0  # capture is 2x, so this is the sharpest full zoom
ZOOM_MARGIN = 60
PULSE_SECONDS = 0.45  # as in base.css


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
                 lines: dict[str, tuple[Path | None, float]], base_url: str,
                 folder: Path = Path(), work: Path = Path()):
        """`lines` maps each narration key to its pre-resolved (audio path, duration).

        A path of None means dry run: the block is timed but the video is silent.
        Image files are named relative to `folder`, and copied into `work`.
        """
        self.page = page
        self.base_url = base_url
        self.zooms: list[Zoom] = []
        self.slides: list[Slide] = []
        self.spoken: dict[str, tuple[float, float]] = {}  # key -> (start, duration)
        self.marks: list[Mark] = []  # drawn when the video is built, so a theme can restyle them
        self._shown: list[Callout | Spotlight | Steps] = []  # may still end sooner: see `_ended`
        self._speaking = False
        self._view = View()
        self.first_cue_at: float | None = None
        self._capture = capture
        self._lines = dict(lines)
        self._folder = folder
        self._images = work / "images"

    @contextmanager
    def voiceover(self, key: str, pad: float = DEFAULT_PAD) -> Iterator[float]:
        """Start line `key` now, run the block, then wait out the rest of the line + pad."""
        duration = self._duration(key)
        if key in self.spoken:
            raise NarrationError(f"narration key {key!r} spoken twice")
        start = self._capture.elapsed()
        if self.first_cue_at is None:
            self.first_cue_at = start
        self.spoken[key] = (start, duration)
        self._speaking = True
        try:
            yield duration
        finally:
            self._speaking = False
        remaining = start + duration + pad - self._capture.elapsed()
        if remaining > 0:
            self.page.wait_for_timeout(remaining * 1000)
        end = self._capture.elapsed()
        self._shown = [replace(x, end=end) if x.end == inf else x for x in self._shown]

    def _duration(self, key: str) -> float:
        if key not in self._lines:
            raise NarrationError(f"unknown narration key {key!r}")
        return self._lines[key][1]

    def title(self, heading: str, subtitle: str = "", seconds: float = 2.5,
              key: str | None = None) -> None:
        """Show a title card: a `slide` with the "title" component."""
        self.slide("title", seconds=seconds, key=key, heading=heading, subtitle=subtitle or "")

    def slide(self, component: str, /, *, seconds: float = 2.5, key: str | None = None,
              steps: Sequence[float | None] = (), **settings) -> None:
        """Cover the app with a slide for `seconds`, or while line `key` is spoken.

        `component` is a folder in showrunner/components/, and `settings` are the ones it lists.
        Any zoom is reset behind the slide. Call it between voiceover blocks.

        A slide that builds up in steps, such as one bullet at a time, spreads them over the line.
        To time some yourself, give `steps` in seconds from the slide's start: [None, None, 4]
        sets the third. None, or leaving out the last ones, still spreads those.

        Images are files, named relative to the demo script.
        """
        found = find_component(component)
        settings, steps = found.check(settings), check_set_times(steps)
        files: list[Path] = []

        def copy(name: str) -> str:  # now, as the demo may change or delete it later
            files.append(images.copy(self._folder / name, self._images))
            return files[-1].name

        settings = found.with_images(settings, copy)
        if steps or files:
            self._check_drawing(found, settings, steps, files,
                                seconds if key is None else self._duration(key) + DEFAULT_PAD)
        start = self._capture.elapsed()
        if self.first_cue_at is None:
            self.first_cue_at = start
        if self._view != View():
            self._move_view(View(), start + FADE, 0.0)
        if key is not None:
            with self.voiceover(key):
                pass
        else:
            self.pause(seconds)
        self.slides.append(Slide(component, settings, start, self._capture.elapsed(), steps,
                                 files))

    def _check_drawing(self, component: Component, settings: dict, steps: list[float | None],
                       files: list[Path], length: float) -> None:
        """Stop before the slide if `steps` or an image can't be right, not when the video is
        built: an edit can't put an image right.

        Counting a slide's steps needs JavaScript that an app's page may forbid, so it is done on
        a blank page that the recording doesn't see.
        """
        context = self.page.context.browser.new_context()
        try:
            page = context.new_page()
            images.check_shows(page, files)
            count = component.count_steps(page, settings)
        finally:
            context.close()
        _, wrong = fit(steps, length, count)
        if wrong:
            raise ComponentError(f"{component.name!r} slide: {'; '.join(wrong)}")

    def zoom(self, locator: Locator, scale: float | None = None, ms: int = 700) -> None:
        """Move in on the element and stay there until `zoom_out`, a new `zoom` or a slide.

        Without `scale`, fits the element with some margin, up to 2x.
        """
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        if box is None:
            return
        if scale is None:
            scale = min(AUTO_ZOOM_MAX, WIDTH / (box["width"] + 2 * ZOOM_MARGIN),
                        HEIGHT / (box["height"] + 2 * ZOOM_MARGIN))
        self._move_view(self._view_around(box, WIDTH / max(1.0, scale)),
                        self._capture.elapsed(), ms / 1000)
        self.page.wait_for_timeout(ms)

    def zoom_out(self, ms: int = 700) -> None:
        """Return to the full page."""
        if self._view != View():
            self._move_view(View(), self._capture.elapsed(), ms / 1000)
            self.page.wait_for_timeout(ms)

    def _move_view(self, view: View, start: float, duration: float) -> None:
        self.zooms.append(Zoom(start, duration, view))
        self._view = view

    @staticmethod
    def _view_around(box: dict, width: float) -> View:
        return View.around(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, width)

    def _keep_in_view(self, box: dict, ms: int = 500) -> None:
        """While zoomed in, pan if the element's center would be off camera."""
        v = self._view
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        if v.x <= x <= v.x + v.width and v.y <= y <= v.y + v.width * HEIGHT / WIDTH:
            return
        target = self._view_around(box, v.width)
        if target != v:
            self._move_view(target, self._capture.elapsed(), ms / 1000)
            self.page.wait_for_timeout(ms)

    def click(self, locator: Locator, glide_ms: int = 600) -> None:
        """Glide the fake cursor to the element's center, pulse, then click it."""
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        if box is not None:
            self._keep_in_view(box)
            # evaluate awaits the glide promise while Playwright's loop keeps pumping frames
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            self.page.evaluate(
                "([x, y, ms]) => window.__showrunner.moveTo(x, y, ms)", [x, y, glide_ms])
            at = self._capture.elapsed()
            self.marks.append(Mark("pulse", x, y, 0, 0, at, at + PULSE_SECONDS))
            self.page.wait_for_timeout(120)
        locator.click()

    def type(self, locator: Locator, text: str, delay_ms: int = 60) -> None:
        self.click(locator)
        locator.press_sequentially(text, delay=delay_ms)

    def highlight(self, locator: Locator, ms: int = 1500) -> None:
        """Draw a fading ring around the element for `ms`, or until the page is left.

        It stays where the element was when this was called.
        """
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        if box is None:
            self.page.wait_for_timeout(ms)
            return
        self._keep_in_view(box)
        start = self._capture.elapsed()
        end = start + ms / 1000
        opened = len(self._capture.new_page_times)
        self.page.wait_for_timeout(ms)
        self.marks.append(Mark("ring", box["x"], box["y"], box["width"], box["height"],
                               start, min([end, *self._capture.new_page_times[opened:]])))

    def callout(self, locator: Locator, text: str, seconds: float | None = None) -> None:
        """Point at the element with a short label, until the voiceover block ends.

        Unlike `highlight` it doesn't wait: the line goes on about the element, often with a zoom
        or a click, and the label stays with it meanwhile. With `seconds` it lasts that long
        instead, which it needs outside a voiceover block. It ends early if the page is left or a
        slide covers it, and points at where the element was when this was called.
        """
        check_text(text)
        [box], start, end = self._show_on(f"callout {text!r}", [locator], seconds)
        self._shown.append(Callout(text, **asdict(box), start=start, end=end))

    def spotlight(self, locator: Locator, seconds: float | None = None) -> None:
        """Dim everything except the element, for as long as a `callout` would show.

        Use it when the page is busy and the line is about one part of it. Another spotlight takes
        over from this one.
        """
        [box], start, end = self._show_on("spotlight", [locator], seconds)
        if box.x <= 0 and box.y <= 0 and box.x + box.width >= WIDTH and (
                box.y + box.height >= HEIGHT):
            raise CalloutError("spotlight: that fills the whole page, so there is nothing to dim; "
                               "choose something smaller")
        self._shown.append(Spotlight(**asdict(box), start=start, end=end))

    def steps(self, locators: Sequence[Locator], seconds: float | None = None,
              steps: Sequence[float | None] = ()) -> None:
        """Put a numbered marker on each element, one at a time, for as long as a `callout` would
        show. All of them have to be on screen at once.

        They are spread over the rest of the line. To time some yourself, give `steps` in seconds
        from this call, as for a `slide`.
        """
        if isinstance(locators, Locator):
            raise CalloutError("steps needs a list of elements, such as [a, b, c]; to mark "
                               "everything that one locator matches, give it locator.all()")
        set_times = check_steps(len(locators), steps, inf if seconds is None else seconds)
        boxes, start, end = self._show_on("steps", locators, seconds)
        self._shown.append(Steps(boxes, start, end, set_times))

    def _show_on(self, what: str, locators: Sequence[Locator],
                 seconds: float | None) -> tuple[list[Element], float, float]:
        """Bring the elements into view. Returns where they are, and when to start and end."""
        if seconds is not None and not seconds > 0:
            raise CalloutError(f"{what}: seconds must be more than 0, got {seconds!r}")
        if seconds is None and not self._speaking:
            raise CalloutError(f"{what} is outside a voiceover block, so it has no end; "
                               "move it into one, or give it seconds=")
        for locator in locators:
            locator.scroll_into_view_if_needed()
        boxes = []
        for i, locator in enumerate(locators, start=1):
            which = f"number {i} of what it points at" if len(locators) > 1 else "what it points at"
            box = locator.bounding_box()
            if box is None:
                raise CalloutError(f"{what}: {which} isn't visible; wait for it, or point at "
                                   "something else")
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            if len(locators) > 1 and not (0 <= x <= WIDTH and 0 <= y <= HEIGHT):
                raise CalloutError(f"{what}: {which} is off the screen once the others are on it; "
                                   "choose things that fit on the screen together")
            boxes.append(Element(box["x"], box["y"], box["width"], box["height"]))
        left, top = min(x.x for x in boxes), min(x.y for x in boxes)
        self._keep_in_view({"x": left, "y": top,
                            "width": max(x.x + x.width for x in boxes) - left,
                            "height": max(x.y + x.height for x in boxes) - top})
        start = self._capture.elapsed()
        return boxes, start, inf if seconds is None else start + seconds

    def _ended(self, kind: type) -> list:
        """Each ends by the time its page was replaced, or a slide had faded in over it."""
        stops = [*self._capture.new_page_times, *(x.start + FADE for x in self.slides)]
        return [replace(c, end=min([c.end, *(x for x in stops if x > c.start)]))
                for c in self._shown if isinstance(c, kind)]

    @property
    def callouts(self) -> list[Callout]:
        return self._ended(Callout)

    @property
    def spotlights(self) -> list[Spotlight]:
        return self._ended(Spotlight)

    @property
    def step_sets(self) -> list[Steps]:
        return self._ended(Steps)

    def pause(self, seconds: float) -> None:
        self.page.wait_for_timeout(seconds * 1000)

    def capture_elapsed(self) -> float:
        """Seconds on the capture clock (video t=0 is the first frame)."""
        return self._capture.elapsed()

    def check_all_spoken(self) -> None:
        unspoken = [k for k in self._lines if k not in self.spoken]
        if unspoken:
            raise NarrationError(
                "narration never spoken: " + ", ".join(repr(k) for k in unspoken))
