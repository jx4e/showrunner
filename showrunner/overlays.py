"""Title cards and captions: drawn as PNGs in Chromium, laid over the video by render.mux.

Text is rendered by the browser because many ffmpeg builds (Homebrew's included) have no
text filters. Overlaying after capture means navigation and zooms never disturb it.
"""
import html
import textwrap
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Browser

from .render import Overlay

FADE = 0.3
CAPTION_CHARS = 84  # per caption: about two lines on screen
CAPTION_BOTTOM = 56
FONT = "font-family:system-ui,sans-serif"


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
    subtitle = (f"<p style='font-size:42px;margin:28px 0 0;color:#b6bdcc'>"
                f"{html.escape(card.subtitle)}</p>" if card.subtitle else "")
    return (f"<body style='margin:0'><div id=o style='{FONT};width:1920px;height:1080px;"
            "box-sizing:border-box;padding:0 200px;display:flex;flex-direction:column;"
            "align-items:center;justify-content:center;text-align:center;text-wrap:balance;"
            "color:#fff;background:linear-gradient(135deg,#151a26,#252d42)'>"
            "<h1 style='font-size:96px;line-height:1.1;letter-spacing:-.02em;margin:0'>"
            f"{html.escape(card.heading)}</h1>{subtitle}</div>")


def _caption_html(caption: Caption) -> str:
    return (f"<body style='margin:0'><div id=o style='{FONT};width:max-content;max-width:1240px;"
            "box-sizing:border-box;padding:14px 28px;border-radius:12px;font-size:38px;"
            "line-height:1.35;font-weight:500;text-align:center;text-wrap:balance;color:#fff;"
            f"background:rgba(12,15,22,.82)'>{html.escape(caption.text)}</div>")


def render_overlays(browser: Browser, work: Path, cards: list[Card], captions: list[Caption],
                    video_end: float) -> list[Overlay]:
    """Draw everything, cards first so captions sit on top of them."""
    if not cards and not captions:
        return []
    context = browser.new_context(viewport={"width": 1920, "height": 1080})
    try:
        page = context.new_page()

        def draw(name: str, markup: str) -> Path:
            path = work / f"{name}.png"
            page.set_content(markup)
            page.locator("#o").screenshot(path=str(path), omit_background=True, scale="css")
            return path

        overlays = []
        for i, card in enumerate(cards):
            # a card that closes the video holds to the last frame instead of fading to the app
            closes = video_end - card.end < 0.1
            overlays.append(Overlay(
                draw(f"card{i}", _card_html(card)), card.start,
                video_end if closes else card.end,
                fade_in=FADE, fade_out=0.0 if closes else FADE))
        for i, caption in enumerate(captions):
            overlays.append(Overlay(draw(f"caption{i}", _caption_html(caption)), caption.start,
                                    min(caption.end, video_end), bottom=CAPTION_BOTTOM))
        return overlays
    finally:
        context.close()
