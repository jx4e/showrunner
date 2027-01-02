"""Slides and captions: drawn in Chromium, laid over the video by render.mux.

Text is rendered by the browser because many ffmpeg builds (Homebrew's included) have no
text filters. Overlaying after capture means navigation and zooms never disturb it.

An overlay is one PNG, or a short video if its CSS animates it (see animation.py).
"""
import html
import sys
import textwrap
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from playwright.sync_api import Browser, Page

from ..components import images
from ..components.component import Component, ComponentError, find_component
from ..components.steps import fit, speech_over, step_times
from ..themes.theme import Theme, check_loads, show
from .animation import HEIGHT, WIDTH, film, is_animated, settle, stopped_page
from .clock import Clock
from .render import Overlay

FADE = 0.3
CAPTION_CHARS = 84  # per caption: about two lines on screen
CAPTION_BOTTOM = 56
CAPTION_MARGIN = 40  # transparent space kept around a caption so a theme's shadow isn't cut off

# Whether the contents of every data-fits element are inside the padding of #o, or if it is
# data-fits="self" inside its own. There it may go over the padding at the top and bottom, as
# letters can be taller than their line.
FITS = """() => {
  const slide = document.querySelector('#o');
  if (!slide) return true;
  return [...document.querySelectorAll('[data-fits]')].every((part) => {
    const own = part.dataset.fits === 'self', around = own ? part : slide;
    const box = around.getBoundingClientRect(), style = getComputedStyle(around);
    const space = (side) => (own && /top|bottom/.test(side) ? 0
      : parseFloat(style[`padding-${side}`])) - 1;  // 1px for rounding
    const range = document.createRange();
    range.selectNodeContents(part);
    return [...range.getClientRects()].every((r) =>
      r.left >= box.left + space('left') && r.right <= box.right - space('right')
      && r.top >= box.top + space('top') && r.bottom <= box.bottom - space('bottom'));
  });
}"""


# Where to move #o so that it is centred, and `bottom` px from the bottom.
PLACE = """([width, bottom]) => {
  const o = document.querySelector('#o');
  return [(width - o.offsetWidth) / 2 - o.offsetLeft, bottom - o.offsetHeight - o.offsetTop];
}"""
SHIFT = """([x, y]) => Object.assign(document.body.style,
  {position: 'relative', left: `${x}px`, top: `${y}px`})"""


@dataclass(frozen=True)
class Slide:
    """Covers the app. Its component is looked up when it is drawn, so it can change later."""
    component: str
    settings: dict
    start: float  # seconds on the capture clock
    end: float
    steps: list[float | None] = field(default_factory=list)  # set times: see components/steps.py
    images: list[Path] = field(default_factory=list)  # the files that its settings name


@dataclass(frozen=True)
class Caption:
    text: str
    start: float
    end: float


@dataclass(frozen=True)
class Placed:
    """A slide where the cuts put it, and how it gives way to what is around it."""
    slide: Slide  # with its own start and end, which its steps go by
    end: float  # when it stops being shown, which can be later
    fade_in: float
    fade_out: float
    closes: bool  # the video ends on it


def split_caption(text: str) -> list[str]:
    """Split into as few captions as fit, evenly sized so no stray word is left alone."""
    chunks = textwrap.wrap(text, CAPTION_CHARS)
    for width in range(max(1, len(text) // max(1, len(chunks))), CAPTION_CHARS):
        even = textwrap.wrap(text, width)
        if len(even) == len(chunks):
            return even
    return chunks


def caption_cues(narration: list[tuple[str, str]],
                 spoken: dict[str, tuple[float, float]]) -> list[Caption]:
    """Time each line's captions by their share of its text. `spoken`: key -> (start, duration)."""
    cues = []
    for key, text in narration:
        if key not in spoken:
            continue
        at, duration = spoken[key]
        chunks = split_caption(text)
        total = sum(map(len, chunks))
        for chunk in chunks:
            end = at + duration * len(chunk) / total
            cues.append(Caption(chunk, at, end))
            at = end
    return cues


def caption_html(caption: Caption) -> str:
    return (f"<div id=o style='width:max-content;padding:{CAPTION_MARGIN}px'>"
            f"<div class=caption>{html.escape(caption.text)}</div></div>")


def draw_overlay(page: Page, work: Path, name: str, theme: Theme, body: str, start: float,
                 end: float, bottom: int = 0, fade_in: float = 0.0,
                 fade_out: float = 0.0, css: Path | None = None,
                 closes: bool = False) -> Overlay:
    """Draw any HTML `body` as an overlay, animated if anything in it is. `page`: a stopped_page.

    An element with id "o" is cut out and placed by render.mux; without one, the overlay is
    the whole 1920x1080 page. Animations start when the overlay does. `css`: as for `show`.
    """
    show(page, work, theme, body, css)
    part = page.locator("#o")
    whole_page = part.count() == 0
    animated = is_animated(page)
    if animated:
        # Film the whole frame, with #o where mux would put it, so it can move out of its own box.
        if not whole_page:
            settle(page)  # a box that grows is placed by its final size
            x, y = page.evaluate(PLACE, [WIDTH, HEIGHT - bottom])
            show(page, work, theme, body, css)
            if x or y:
                page.evaluate(SHIFT, [x, y])
            bottom = 0
        with check_loads(page, theme):  # an image may only be asked for part way through
            path = film(page, end - start, work / f"{name}.mkv")
    else:
        path = work / f"{name}.png"
        (page if whole_page else part).screenshot(path=str(path), omit_background=True, scale="css")
    return Overlay(path, start, end, bottom, fade_in, fade_out, animated, closes)


def _slide_html(page: Page, component: Component, slide: Slide, number: int,
                spoken: Sequence[tuple[float, float]]) -> str:
    """The slide with its steps timed.

    A set time can stop fitting after the demo was recorded, by an edit or a change to the
    component. The video is worth more than that, so such a time is reported and not used.
    """
    count = component.count_steps(page, slide.settings)
    length = slide.end - slide.start
    set_times, wrong = fit(slide.steps, length, count)
    for what in wrong:
        print(f"showrunner: warning: slide {number} of the video ({slide.component!r}): {what}; "
              "ignored that", file=sys.stderr)
    return component.fill(page, slide.settings, step_times(
        count, set_times, length, speech_over(slide.start, slide.end, spoken)), length,
        {x.name: images.address(x) for x in slide.images})


def _check_fits(page: Page, work: Path, theme: Theme, body: str, slide: Slide, number: int,
                css: Path) -> None:
    """Only the browser can tell, as it depends on the theme's font and sizes."""
    if "data-fits" not in body:
        return
    show(page, work, theme, body, css)
    settle(page)
    if not page.evaluate(FITS):
        raise ComponentError(f"slide {number} of the video ({slide.component!r}): "
                             f"{too_long(theme)}")


def too_long(theme: Theme) -> str:
    return (f"its text doesn't fit on the slide in theme {theme.name!r}; shorten it, split it over "
            "two slides, or make the theme's text smaller")


def move_steps(set_times: Sequence[float | None], start: float, length: float,
               clock: Clock) -> list[float | None]:
    """The set times of what starts at `start`, once `clock` has made it `length` seconds long."""
    steps: list[float | None] = []
    for step in set_times:
        if step is not None and (moved := clock.removed(start, start + step)):
            step -= moved
            if step >= length:  # its moment is gone, so show it with the others
                step = None
        steps.append(step)
    return steps


def _place(slide: Slide, clock: Clock) -> tuple[Slide, float, float] | None:
    """The slide where `clock` puts it, and how long it fades in and out for. None if it's gone.

    A fade gets shorter by what is cut from it, so it still ends at the moment the camera moves
    behind the slide. If all of it is cut, the video goes straight to or from the slide.
    Holding a frame during the slide only makes it longer: it is drawn again at its new length.
    """
    span = clock.span(slide.start, slide.end)
    if span is None:
        return None
    steps = move_steps(slide.steps, slide.start, span[1] - span[0], clock)
    fade_in = FADE - clock.removed(slide.start, slide.start + FADE)
    fade_out = FADE - clock.removed(slide.end - FADE, slide.end)
    return (replace(slide, start=span[0], end=span[1], steps=steps), round(fade_in, 3),
            round(fade_out, 3))


def place_slides(slides: Sequence[Slide], video_end: float, clock: Clock) -> list[Placed]:
    """Those the cuts leave, in order. `video_end` is the recording's, as the slides' times are."""
    video_end = clock.at(video_end)
    placed = [found for x in slides if (found := _place(x, clock))]
    result = []
    for i, (slide, fade_in, fade_out) in enumerate(placed):
        # a slide that closes the video holds to the last frame instead of fading to the app
        closes = video_end - slide.end < 0.1
        # and one followed by another stays under it until that has faded in, but not until it
        # fades out or goes, which a cut can make so soon that this one would show again
        follower, appears, goes = placed[i + 1] if i + 1 < len(placed) else (None, 0.0, 0.0)
        covered = follower is not None and abs(follower.start - slide.end) < 0.1
        end = slide.end
        if closes:
            end = video_end
        elif follower and covered:
            hidden = max(follower.start + appears, follower.end - goes)
            end = min(follower.start + FADE + 0.1, hidden, follower.end, video_end)
        result.append(Placed(slide, end, fade_in, 0.0 if closes or covered else fade_out, closes))
    return result


def place_captions(captions: Sequence[Caption], video_end: float, clock: Clock) -> list[Caption]:
    """Timed as in the video already, but none goes on after it. `video_end`: the recording's."""
    end = clock.at(video_end)
    return [replace(x, end=min(x.end, end)) for x in captions if x.start < end]


def render_overlays(browser: Browser, work: Path, slides: list[Slide], captions: list[Caption],
                    video_end: float, theme: Theme = Theme(),
                    spoken: Sequence[tuple[float, float]] = (),
                    clock: Clock = Clock(),
                    report: Callable[[float], None] = lambda part: None) -> list[Overlay]:
    """Draw everything, slides first so captions sit on top of them.

    `spoken`: the (start, duration) of each narration line, which slides time their steps by.
    That and the captions are timed as in the video, as a line can have a new length there. The
    times of `slides` and `video_end` are the recording's, and `clock` says where they are now.
    `report` is told how much is drawn, from 0 to 1.
    """
    placed = place_slides(slides, video_end, clock)
    captions = place_captions(captions, video_end, clock)
    if not placed and not captions:
        return []
    context = browser.new_context()
    try:
        page = stopped_page(context)
        overlays: list[Overlay] = []

        def add(overlay: Overlay) -> None:
            overlays.append(overlay)
            report(len(overlays) / (len(placed) + len(captions)))

        for i, x in enumerate(placed):
            slide, component = x.slide, find_component(x.slide.component)
            body = _slide_html(page, component, slide, i + 1, spoken)
            _check_fits(page, work, theme, body, slide, i + 1, component.css)
            add(draw_overlay(page, work, f"slide{i}", theme, body, slide.start, x.end,
                             fade_in=x.fade_in, fade_out=x.fade_out, css=component.css,
                             closes=x.closes))
        for i, caption in enumerate(captions):
            add(draw_overlay(page, work, f"caption{i}", theme, caption_html(caption),
                             caption.start, caption.end, bottom=CAPTION_BOTTOM - CAPTION_MARGIN))
        return overlays
    finally:
        context.close()
