"""Marks: what is drawn on the app itself, over an element or a point, such as a highlight ring.

The recording keeps only where and when each one was. They are drawn here, in the theme's style,
and render.mux lays them on the footage before it zooms. So they move and grow with the page
exactly as anything in the footage does, and are as sharp, being drawn at the footage's size.

A spotlight is one too. What it dims is the page, all of it but the element, so it has to fit the
element exactly however the camera moves, and nothing in it has to be read at one size. It lies
under the rings and pulses, and what is laid on the video (callouts, captions, slides) isn't dimmed.
"""
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from playwright.sync_api import Browser

from ..recording.capture import ZOOM_SCALE
from ..themes.theme import Theme, show
from .animation import HEIGHT, WIDTH, film, stopped_page
from .render import Overlay

MARGIN = 30  # how far a mark can reach outside its box
RING_FADE = 0.3
SPOTLIGHT_FADE = 0.3


@dataclass(frozen=True)
class Mark:
    """`kind` is its class in base.css. The box is in page pixels, and has no size for a point."""
    kind: str
    x: float
    y: float
    width: float
    height: float
    start: float  # seconds on the capture clock
    end: float


@dataclass(frozen=True)
class Spotlight:
    """Dims the page around a box, which is in page pixels."""
    x: float
    y: float
    width: float
    height: float
    start: float  # seconds on the capture clock
    end: float


def _area(mark: Mark) -> tuple[int, int, int, int]:
    """The part of the page to draw: x, y, width and height, with no size if it is off screen.

    Whole pixels, so that it can be laid on the footage without moving the mark inside it.
    """
    if mark.kind == "spotlight":
        return 0, 0, WIDTH, HEIGHT
    left, top = max(0, math.floor(mark.x - MARGIN)), max(0, math.floor(mark.y - MARGIN))
    right = min(WIDTH, math.ceil(mark.x + mark.width + MARGIN))
    bottom = min(HEIGHT, math.ceil(mark.y + mark.height + MARGIN))
    return left, top, max(0, right - left), max(0, bottom - top)


def mark_html(mark: Mark, left: int = 0, top: int = 0) -> str:
    """`left` and `top`: the corner of the page that is drawn."""
    return (f'<div style="position:absolute;left:{mark.x - left}px;top:{mark.y - top}px;'
            f'width:{mark.width}px;height:{mark.height}px"><div class="{mark.kind}"></div></div>')


def place_marks(marks: Sequence[Mark], video_start: float,
                video_end: float) -> list[tuple[Mark, float]]:
    """The marks that are seen between those times, and how long each fades out for."""
    found = []
    for mark in marks:
        if not mark.width and not mark.height:
            mark = replace(mark, x=round(mark.x), y=round(mark.y))
        mark = replace(mark, end=min(mark.end, video_end))
        if mark.end > max(mark.start, video_start) and all(_area(mark)[2:]):
            seconds = round(mark.end - mark.start, 3)
            fade = {"ring": RING_FADE, "spotlight": SPOTLIGHT_FADE}.get(mark.kind, 0.0)
            found.append((mark, min(fade, seconds / 2)))
    return found


def render_marks(browser: Browser, work: Path, marks: Sequence[Mark], video_start: float,
                 video_end: float, theme: Theme = Theme(),
                 spotlights: Sequence[Spotlight] = ()) -> list[Overlay]:
    """Draw the marks that are seen between those times, in the order they were made and over the
    spotlights.

    Filming a click pulse takes half a second, so marks that look the same share one film. Points
    are moved to the nearest whole pixel for that, which is too little to see.
    """
    lit = [Mark("spotlight", x.x, x.y, x.width, x.height, x.start, x.end) for x in spotlights]
    films: dict[tuple, Path] = {}
    overlays = []
    context = browser.new_context()
    try:
        page = stopped_page(context)
        for mark, fade in place_marks([*lit, *marks], video_start, video_end):
            left, top, width, height = _area(mark)
            body, seconds = mark_html(mark, left, top), round(mark.end - mark.start, 3)
            look = (body, width, height, seconds)
            if look not in films:
                show(page, work, theme, body)
                films[look] = film(page, seconds, work / f"mark{len(films)}.mkv",
                                   (width, height), detail=ZOOM_SCALE)
            overlays.append(Overlay(films[look], mark.start, mark.end, fade_out=fade,
                                    fade_in=fade if mark.kind == "spotlight" else 0.0,
                                    animated=True, on_page=(left, top)))
        return overlays
    finally:
        context.close()
