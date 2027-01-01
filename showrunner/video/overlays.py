"""Title cards and captions: drawn in Chromium, laid over the video by render.mux.

Text is rendered by the browser because many ffmpeg builds (Homebrew's included) have no
text filters. Overlaying after capture means navigation and zooms never disturb it.

An overlay is one PNG, or a short video if its CSS animates it (see animation.py).
"""
import html
import textwrap
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Browser, Page

from ..themes.theme import Theme, check_loads, show
from .animation import HEIGHT, WIDTH, film, is_animated, settle, stopped_page
from .render import Overlay

FADE = 0.3
CAPTION_CHARS = 84  # per caption: about two lines on screen
CAPTION_BOTTOM = 56
CAPTION_MARGIN = 40  # transparent space kept around a caption so a theme's shadow isn't cut off


@dataclass(frozen=True)
class Card:
    heading: str
    subtitle: str
    start: float  # seconds on the capture clock
    end: float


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


def _card_html(card: Card) -> str:
    subtitle = f"<p>{html.escape(card.subtitle)}</p>" if card.subtitle else ""
    return f"<div id=o class=card><h1>{html.escape(card.heading)}</h1>{subtitle}</div>"


def _caption_html(caption: Caption) -> str:
    return (f"<div id=o style='width:max-content;padding:{CAPTION_MARGIN}px'>"
            f"<div class=caption>{html.escape(caption.text)}</div></div>")


def draw_overlay(page: Page, work: Path, name: str, theme: Theme, body: str, start: float,
                 end: float, bottom: int = 0, fade_in: float = 0.0,
                 fade_out: float = 0.0) -> Overlay:
    """Draw any HTML `body` as an overlay, animated if anything in it is. `page`: a stopped_page.

    An element with id "o" is cut out and placed by render.mux; without one, the overlay is
    the whole 1920x1080 page. Animations start when the overlay does.
    """
    show(page, work, theme, body)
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
            show(page, work, theme, body)
            if x or y:
                page.evaluate("""([x, y]) => Object.assign(document.body.style,
                    {position: 'relative', left: `${x}px`, top: `${y}px`})""", [x, y])
            bottom = 0
        with check_loads(page, theme):  # an image may only be asked for part way through
            path = film(page, end - start, work / f"{name}.mkv")
    else:
        path = work / f"{name}.png"
        (page if whole_page else part).screenshot(path=str(path), omit_background=True, scale="css")
    return Overlay(path, start, end, bottom, fade_in, fade_out, animated)


def render_overlays(browser: Browser, work: Path, cards: list[Card], captions: list[Caption],
                    video_end: float, theme: Theme = Theme()) -> list[Overlay]:
    """Draw everything, cards first so captions sit on top of them."""
    if not cards and not captions:
        return []
    context = browser.new_context()
    try:
        page = stopped_page(context)
        overlays = []
        for i, card in enumerate(cards):
            # a card that closes the video holds to the last frame instead of fading to the app
            closes = video_end - card.end < 0.1
            overlays.append(draw_overlay(
                page, work, f"card{i}", theme, _card_html(card), card.start,
                video_end if closes else card.end,
                fade_in=FADE, fade_out=0.0 if closes else FADE))
        for i, caption in enumerate(captions):
            overlays.append(draw_overlay(
                page, work, f"caption{i}", theme, _caption_html(caption), caption.start,
                min(caption.end, video_end), bottom=CAPTION_BOTTOM - CAPTION_MARGIN))
        return overlays
    finally:
        context.close()
