"""Callouts: a short label with an arrow to something in the app.

As with a mark, the recording keeps only where the element was and when. But a mark is part of the
page and grows with it, while a callout is laid on the finished video, where its text has one size
at any zoom, as a caption's has. So the view of every frame is worked out here, to keep the arrow on
its element while the camera moves and the label where there is room for it.

All sizes and places are in the video's pixels unless they say otherwise.
"""
import html
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from playwright.sync_api import Browser, Page

from ..themes.theme import Theme, show
from .animation import HEIGHT, SEEK, WIDTH, film, settle, stopped_page
from .clock import FPS, FRAME, Clock
from .overlays import CAPTION_BOTTOM, Caption
from .render import Overlay, View, Zoom, view_at

MAX_CHARS = 60  # about three lines; base.css sets the width they wrap at
EDGE = 24  # the least space around a label: to the frame, a caption or another callout
GAPS = (64, 30)  # from the element to the label; the second is for when there is little room
TIP_INSIDE = 4  # how far into the element the arrow reaches
HEAD = 16  # of the arrow: how far its two strokes go back and to the side
LEAST = 40  # an element with less of it than this in view isn't pointed at
FADE_FRAMES = 6
# Where a label can be, best first, and which part of it is level with the element's middle.
# Above comes first as the cursor hangs down from the middle of whatever is clicked.
# The last ones, over the captions, are for what is at the bottom of the frame behind them.
ALONG = (0.5, 0.15, 0.85)
SPOTS = [*((side, along, gap) for gap, along, side in
           product(GAPS, ALONG, ("above", "below", "right", "left"))),
         *(("over captions", along, GAPS[1]) for along in ALONG)]

# Draws one frame, then moves any animation the theme has. Same string: same picture.
DRAW = f"""ms => {{
  const all = window.calloutFrames;
  const at = all[Math.min(Math.round(ms * {FPS} / 1000), all.length - 1)];
  const whole = document.querySelector('#callout');
  whole.style.opacity = at ? at.opacity : 0;
  if (at) {{
    const [x, y] = at.start, [tx, ty] = at.tip, turn = Math.atan2(ty - y, tx - x);
    const back = (angle) => `${{tx - {HEAD * 1.4:.1f}* Math.cos(turn + angle)}} `
      + `${{ty - {HEAD * 1.4:.1f} * Math.sin(turn + angle)}}`;
    const line = `M${{x}} ${{y}}L${{tx}} ${{ty}}M${{back(.7)}}L${{tx}} ${{ty}}L${{back(-.7)}}`;
    for (const path of whole.querySelectorAll('path')) path.setAttribute('d', line);
    const label = whole.querySelector('#label').style;
    label.left = `${{at.label[0]}}px`;
    label.top = `${{at.label[1]}}px`;
  }}
  return JSON.stringify(at) + ({SEEK})(ms);
}}"""

# The size of each label. Text that wraps leaves its box as wide as it may be, so the box is made
# to fit the longest line. The lines are measured as drawn, so without any scaling by the theme.
FIT = """() => [...document.querySelectorAll('.callout')].map((label) => {
  for (const way of ['transition', 'transform', 'scale', 'rotate'])
    label.style.setProperty(way, 'none', 'important');
  const text = document.createRange();
  text.selectNodeContents(label);
  const lines = [...text.getClientRects()], style = getComputedStyle(label);
  const sides = ['paddingLeft', 'paddingRight', 'borderLeftWidth', 'borderRightWidth'];
  const fits = Math.ceil(Math.max(...lines.map((x) => x.right))
    - Math.min(...lines.map((x) => x.left))
    + sides.reduce((sum, side) => sum + parseFloat(style[side]), 0)) + 1;
  label.parentElement.style.width = `${fits}px`;
  return [fits, label.offsetHeight];
})"""


class CalloutError(Exception):
    """A callout can't be shown: its text is too long, or there is no room for it."""


@dataclass(frozen=True)
class Callout:
    """The box is the element's, in page pixels."""
    text: str
    x: float
    y: float
    width: float
    height: float
    start: float  # seconds on the capture clock
    end: float


@dataclass(frozen=True)
class Box:
    left: float
    top: float
    right: float
    bottom: float

    def near(self, other: "Box", space: float = 0) -> bool:
        return (self.left < other.right + space and other.left < self.right + space
                and self.top < other.bottom + space and other.top < self.bottom + space)


@dataclass(frozen=True)
class Place:
    """Where a callout is in one frame. The arrow goes from `start`, on the label, to `tip`."""
    label: Box
    start: tuple[float, float]
    tip: tuple[float, float]

    @property
    def arrow(self) -> Box:
        (a, b), (x, y) = self.start, self.tip
        return Box(min(a, x - HEAD), min(b, y - HEAD), max(a, x + HEAD), max(b, y + HEAD))


def check_text(text: object) -> str:
    """Refuse what can't be read at a glance, whatever the theme's font."""
    if not isinstance(text, str) or not text.strip():
        raise CalloutError(f"a callout needs some text, got {text!r}")
    if len(text) > MAX_CHARS:
        raise CalloutError(f"callout {text!r} has {len(text)} characters, and at most {MAX_CHARS} "
                           "can be read at a glance; shorten it, or say it in the narration")
    return text


def _in_view(callout: Callout, view: View) -> Box | None:
    """The part of its element that the camera sees, or None if that is too little to point at."""
    scale = WIDTH / view.width
    left, top = (callout.x - view.x) * scale, (callout.y - view.y) * scale
    width, height = callout.width * scale, callout.height * scale
    box = Box(max(0.0, left), max(0.0, top), min(WIDTH, left + width), min(HEIGHT, top + height))
    if (box.right - box.left < min(LEAST, width) - 0.5
            or box.bottom - box.top < min(LEAST, height) - 0.5):
        return None
    return box


def _between(low: float, value: float, high: float) -> float:
    return max(low, min(value, high))


def _place(element: Box, size: tuple[float, float], captions: Box | None, side: str, along: float,
           gap: float) -> Place | None:
    """The label on that side of the element, or None if it would leave the frame."""
    width, height = size
    if side == "over captions":
        if captions is None:
            return None
        side, gap = "above", max(gap, element.top - captions.top + EDGE)
    x, y = (element.left + element.right) / 2, (element.top + element.bottom) / 2
    if side in ("above", "below"):
        left = _between(EDGE, x - width * along, WIDTH - EDGE - width)
        top = element.top - gap - height if side == "above" else element.bottom + gap
    else:
        left = element.left - gap - width if side == "left" else element.right + gap
        top = _between(EDGE, y - height * along, HEIGHT - EDGE - height)
    label = Box(left, top, left + width, top + height)
    if (left < EDGE or top < EDGE or label.right > WIDTH - EDGE or label.bottom > HEIGHT - EDGE):
        return None
    inside = min(TIP_INSIDE, (element.bottom - element.top) / 2, (element.right - element.left) / 2)
    corner = min(EDGE, width / 2, height / 2)  # keeps the arrow off the label's round corners
    if side in ("above", "below"):
        from_x = _between(left + corner, x, label.right - corner)
        if side == "above":
            return Place(label, (from_x, label.bottom), (x, element.top + inside))
        return Place(label, (from_x, top), (x, element.bottom - inside))
    from_y = _between(top + corner, y, label.bottom - corner)
    if side == "left":
        return Place(label, (label.right, from_y), (element.left + inside, y))
    return Place(label, (left, from_y), (element.right - inside, y))


def _follow(options: Sequence[Sequence[Place | None]]) -> list[tuple[Place, float] | None]:
    """A place and an opacity for each frame, from the places that each of SPOTS would give it.

    It keeps to one spot for as long as that works, so the label moves only as its element does.
    If it has to change, it fades out and in again, as sliding there could cover the element.
    """
    count, plan = len(options[0]), []
    while (at := len(plan)) < count:
        ends = [next((i for i in range(at, count) if spot[i] is None), count) for spot in options]
        end = max(ends)
        if end == at:
            plan.append(None)
            continue
        spot = options[ends.index(end)]
        plan += [(spot[i], round(min(1.0, (i - at + 1) / FADE_FRAMES, (end - i) / FADE_FRAMES), 3))
                 for i in range(at, end)]
    return plan


def _sizes(page: Page, work: Path, theme: Theme, callouts: Sequence[Callout],
           captions: Sequence[Caption]) -> tuple[list[tuple[float, float]], Box | None]:
    """How large each label is, and the area to keep free for captions, in this theme.

    That is the size of the largest caption, all the time: a label that moved up for each caption
    and down again after it would distract.
    """
    def column(kind: str, texts: list[str]) -> str:
        return "".join(f'<div style="position:absolute;left:0;top:0"><div class="{kind}">'
                       f'{html.escape(text)}</div></div>' for text in texts)

    show(page, work, theme, column("callout", [x.text for x in callouts])
         + column("caption", [x.text for x in captions]))
    settle(page)  # a label that grows is placed by its final size
    labels = page.evaluate(FIT)
    shown = page.evaluate("[...document.querySelectorAll('.caption')].map("
                          "x => [x.offsetWidth, x.offsetHeight])")
    if not shown:
        return labels, None
    width, height = (max(sizes) for sizes in zip(*shown))
    return labels, Box((WIDTH - width) / 2, HEIGHT - CAPTION_BOTTOM - height,
                       (WIDTH + width) / 2, HEIGHT)


def _arrange(callouts: Sequence[Callout], frames: Sequence[range], views: dict[int, View],
             sizes: Sequence[tuple[float, float]],
             captions: Box | None) -> list[list[tuple[Place, float] | None]]:
    """A place for each callout in each of its `frames`, the earlier ones choosing first."""
    elements = [{n: _in_view(x, views[n]) for n in span} for x, span in zip(callouts, frames)]
    taken: dict[int, list[Box]] = {}
    plans = []
    for i, (callout, span, size) in enumerate(zip(callouts, frames, sizes)):

        def allowed(place: Place | None, n: int) -> Place | None:
            if place is None or (captions and place.label.near(captions, EDGE)):
                return None
            if any(place.label.near(x, EDGE) or place.arrow.near(x) for x in taken.get(n, ())):
                return None
            # leave what the others point at in sight, unless it is around this one or inside it
            for other in (x.get(n) for j, x in enumerate(elements) if j != i):
                if other and place.label.near(other) and not elements[i][n].near(other):
                    return None
            return place

        plan = _follow([[
            allowed(_place(box, size, captions, *spot), n) if (box := elements[i][n]) else None
            for n in span] for spot in SPOTS])
        for n, found in zip(span, plan):
            if found:
                taken.setdefault(n, []).extend((found[0].label, found[0].arrow))
            # while the camera moves there may be no room for a moment; then it is only hidden
            elif elements[i][n] and views[n] in (views.get(n - 1), views.get(n + 1)):
                beside = [repr(x.text) for x, other in zip(callouts[:i], frames) if n in other]
                raise CalloutError(
                    f"callout {callout.text!r}: there is no room for it {n / FPS:.1f} s into the "
                    "video, outside the element it points at"
                    + (f" and clear of {' and '.join(beside)}, which is showing too; show them one "
                       "after the other" if beside else "")
                    + "; zoom in less, point at something smaller, or shorten the text")
        plans.append(plan)
    return plans


def render_callouts(browser: Browser, work: Path, callouts: Sequence[Callout],
                    captions: Sequence[Caption], zooms: Sequence[Zoom], video_start: float,
                    video_end: float, theme: Theme = Theme(),
                    clock: Clock = Clock()) -> list[Overlay]:
    """Draw each callout as a film of the whole frame, for render.mux to lay under the slides.

    All the times given are the recording's, and `clock` says where they are in the video. The
    films start on a frame of the video, as they have to move in step with the zooms.
    """
    shown, frames = [], []
    for callout in callouts:
        span = clock.span(max(callout.start, video_start), min(callout.end, video_end))
        if span and callout.end > video_start:
            first, last = (round((x - video_start) * FPS) for x in span)
            if last > first:
                shown.append(callout)
                frames.append(range(first, last))
    if not shown:
        return []
    views = {n: view_at(zooms, clock.recorded(video_start + n / FPS)) for x in frames for n in x}
    context = browser.new_context()
    try:
        page = stopped_page(context)
        sizes, area = _sizes(page, work, theme, shown, captions)
        overlays = []
        for i, (callout, span, size, plan) in enumerate(zip(
                shown, frames, sizes, _arrange(shown, frames, views, sizes, area))):
            if not any(plan):
                print(f"showrunner: warning: callout {callout.text!r} isn't in the video, as the "
                      "camera never shows what it points at", file=sys.stderr)
                continue
            show(page, work, theme, _callout_html(callout.text, size[0]))
            page.evaluate("frames => { window.calloutFrames = frames }",
                          [_numbers(x) for x in plan])
            path = film(page, len(span) / FPS, work / f"callout{i}.mkv", draw=DRAW)
            # a little early, so that rounding can't make it a frame late
            start, end = (video_start + (n - 0.25) * FRAME for n in (span.start, span.stop))
            overlays.append(Overlay(path, max(start, video_start), end, animated=True))
        return overlays
    finally:
        context.close()


def _callout_html(text: str, width: float) -> str:
    return ('<div id="callout"><svg class="callout-arrow" width="1920" height="1080" '
            'style="position:absolute;left:0;top:0"><path/><path/></svg>'
            f'<div id="label" style="position:absolute;width:{width}px">'
            f'<div class="callout">{html.escape(text)}</div></div></div>')


def _numbers(found: tuple[Place, float] | None) -> dict | None:
    """Whole pixels for the label, as its text would shimmer between them."""
    if found is None:
        return None
    place, opacity = found
    return {"opacity": opacity, "label": [round(place.label.left), round(place.label.top)],
            "start": [round(x, 1) for x in place.start], "tip": [round(x, 1) for x in place.tip]}
