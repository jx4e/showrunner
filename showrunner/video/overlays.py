"""Slides and captions: drawn in Chromium, laid over the video by render.mux.

Text is rendered by the browser because many ffmpeg builds (Homebrew's included) have no
text filters. Overlaying after capture means navigation and zooms never disturb it.

An overlay is one PNG, or a short video if its CSS animates it (see animation.py).
"""
import html
import sys
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Browser, Page

from ..components.component import Component, ComponentError, find_component
from ..components.steps import fit, speech_over, step_times
from ..themes.theme import Theme, check_loads, show
from .animation import HEIGHT, WIDTH, film, is_animated, settle, stopped_page
from .render import Overlay

FADE = 0.3
CAPTION_CHARS = 84  # per caption: about two lines on screen
CAPTION_BOTTOM = 56
CAPTION_MARGIN = 40  # transparent space kept around a caption so a theme's shadow isn't cut off

# Whether the contents of every data-fits element are inside the padding of #o.
FITS = """() => {
  const slide = document.querySelector('#o');
  if (!slide) return true;
  const box = slide.getBoundingClientRect(), style = getComputedStyle(slide);
  const space = (side) => parseFloat(style[`padding-${side}`]) - 1;  // 1px for rounding
  return [...document.querySelectorAll('[data-fits]')].every((part) => {
    const range = document.createRange();
    range.selectNodeContents(part);
    return [...range.getClientRects()].every((r) =>
      r.left >= box.left + space('left') && r.right <= box.right - space('right')
      && r.top >= box.top + space('top') && r.bottom <= box.bottom - space('bottom'));
  });
}"""


@dataclass(frozen=True)
class Slide:
    """Covers the app. Its component is looked up when it is drawn, so it can change later."""
    component: str
    settings: dict
    start: float  # seconds on the capture clock
    end: float
    steps: list[float | None] = field(default_factory=list)  # set times: see components/steps.py


@dataclass(frozen=True)
class Caption:
    text: str
    start: float
    end: float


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


def _caption_html(caption: Caption) -> str:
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
            x, y = part.evaluate("""(o, [width, bottom]) => [
                (width - o.offsetWidth) / 2 - o.offsetLeft,
                bottom - o.offsetHeight - o.offsetTop]""",
                                 [WIDTH, HEIGHT - bottom])
            show(page, work, theme, body, css)
            if x or y:
                page.evaluate("""([x, y]) => Object.assign(document.body.style,
                    {position: 'relative', left: `${x}px`, top: `${y}px`})""", [x, y])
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
        count, set_times, length, speech_over(slide.start, slide.end, spoken)))


def _check_fits(page: Page, work: Path, theme: Theme, body: str, slide: Slide, number: int,
                css: Path) -> None:
    """Only the browser can tell, as it depends on the theme's font and sizes."""
    if "data-fits" not in body:
        return
    show(page, work, theme, body, css)
    settle(page)
    if not page.evaluate(FITS):
        raise ComponentError(
            f"slide {number} of the video ({slide.component!r}): its text doesn't fit on the slide "
            f"in theme {theme.name!r}; shorten it, split it over two slides, or make the theme's "
            "text smaller")


def render_overlays(browser: Browser, work: Path, slides: list[Slide], captions: list[Caption],
                    video_end: float, theme: Theme = Theme(),
                    spoken: Sequence[tuple[float, float]] = ()) -> list[Overlay]:
    """Draw everything, slides first so captions sit on top of them.

    `spoken`: the (start, duration) of each narration line, which slides time their steps by.
    """
    if not slides and not captions:
        return []
    context = browser.new_context()
    try:
        page = stopped_page(context)
        overlays = []
        for i, slide in enumerate(slides):
            component = find_component(slide.component)
            # a slide that closes the video holds to the last frame instead of fading to the app
            closes = video_end - slide.end < 0.1
            # and one followed by another stays under it until that has faded in
            follower = slides[i + 1] if i + 1 < len(slides) else None
            covered = follower is not None and abs(follower.start - slide.end) < 0.1
            end = slide.end
            if closes:
                end = video_end
            elif follower and covered:
                end = min(follower.start + FADE + 0.1, video_end)
            body = _slide_html(page, component, slide, i + 1, spoken)
            _check_fits(page, work, theme, body, slide, i + 1, component.css)
            overlays.append(draw_overlay(
                page, work, f"slide{i}", theme, body, slide.start,
                end, fade_in=FADE, fade_out=0.0 if closes or covered else FADE,
                css=component.css, closes=closes))
        for i, caption in enumerate(captions):
            overlays.append(draw_overlay(
                page, work, f"caption{i}", theme, _caption_html(caption), caption.start,
                min(caption.end, video_end), bottom=CAPTION_BOTTOM - CAPTION_MARGIN))
        return overlays
    finally:
        context.close()
