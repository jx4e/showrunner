"""Callouts, a short label with an arrow to something in the app, and steps: numbered markers on
several things, which appear one at a time.

As with a mark, the recording keeps only where the element was and when. But a mark is part of the
page and grows with it, while these are laid on the finished video, where text has one size at any
zoom, as a caption's has. So the view of every frame is worked out here, to keep the arrow on its
element while the camera moves and the label where there is room for it: see placement.py.

All sizes and places are in the video's pixels unless they say otherwise.
"""
import html
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Browser, Page

from ..components.component import ComponentError
from ..components.steps import check_set_times, fit, speech_over, step_times
from ..themes.theme import Theme, show
from .animation import HEIGHT, SEEK, WIDTH, film, settle, stopped_page
from .clock import FPS, FRAME, Clock
from .overlays import CAPTION_BOTTOM, Caption, move_steps
from .placement import (EDGE, FADE_FRAMES, HEAD, MARKER_APART, MARKER_GAP, MARKER_LAST,
                        MARKER_SPOTS, SPOTS, Box, Place, follow, in_view, place_label, place_marker)
from .render import Overlay, View, Zoom, view_at

MAX_CHARS = 60  # about three lines; base.css sets the width they wrap at
# A viewer can keep about this many things in mind at once, and each needs a second or so of the
# narration. More markers than that also start to hide the app.
MAX_STEPS = 6

# Draws one frame, then moves any animation the theme has. Same string: same picture.
# An item's animations start at the frame it is first displayed, which is `from`.
DRAW = f"""ms => {{
  const frame = Math.round(ms * {FPS} / 1000), all = document.querySelectorAll('.item');
  const shown = window.items.map(({{ from, places }}, i) => {{
    const at = places[Math.min(frame, places.length - 1)], whole = all[i];
    whole.style.display = frame < from ? 'none' : '';
    whole.style.opacity = at ? at.opacity : 0;
    if (!at) return at;
    const [x, y] = at.start, [tx, ty] = at.tip, turn = Math.atan2(ty - y, tx - x);
    const back = (angle) => `${{tx - {HEAD * 1.4:.1f}* Math.cos(turn + angle)}} `
      + `${{ty - {HEAD * 1.4:.1f} * Math.sin(turn + angle)}}`;
    const line = `M${{x}} ${{y}}L${{tx}} ${{ty}}M${{back(.7)}}L${{tx}} ${{ty}}L${{back(-.7)}}`;
    for (const path of whole.querySelectorAll('path')) path.setAttribute('d', line);
    const label = whole.querySelector('.place').style;
    label.left = `${{at.label[0]}}px`;
    label.top = `${{at.label[1]}}px`;
    return at;
  }});
  return JSON.stringify(shown) + ({SEEK})(ms);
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
    """A callout, spotlight or set of steps can't be shown: there is no room for it, or what the
    demo asked for is wrong."""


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
class Element:
    """Where something in the app was, in page pixels."""
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class Steps:
    """A numbered marker on each element, in order. When each appears is worked out as the video
    is built, by the rules for a slide's steps: see components/steps.py."""
    elements: list[Element]
    start: float  # seconds on the capture clock
    end: float
    steps: list[float | None] = field(default_factory=list)  # set times, from `start`


@dataclass(frozen=True)
class Marker(Element):
    """One of some Steps."""
    text: str


def check_text(text: object) -> str:
    """Refuse what can't be read at a glance, whatever the theme's font."""
    if not isinstance(text, str) or not text.strip():
        raise CalloutError(f"a callout needs some text, got {text!r}")
    if len(text) > MAX_CHARS:
        raise CalloutError(f"callout {text!r} has {len(text)} characters, and at most {MAX_CHARS} "
                           "can be read at a glance; shorten it, or say it in the narration")
    return text


def check_steps(count: int, set_times: object, length: float) -> list[float | None]:
    """Refuse steps that are wrong in any theme. `length`: how long they all show for."""
    if not 2 <= count <= MAX_STEPS:
        raise CalloutError(f"steps can mark 2 to {MAX_STEPS} elements, got {count}; "
                           + ("use a callout or a highlight for one" if count < 2 else
                              "a viewer can't keep more in mind, so leave some out, or show a "
                              "second set after the first"))
    try:
        found = check_set_times(set_times)
    except ComponentError as e:
        raise CalloutError(str(e)) from None
    _, wrong = fit(found, length, count)
    if wrong:
        raise CalloutError("; ".join(wrong).replace("the slide", "the set"))
    return found


def _sizes(page: Page, work: Path, theme: Theme, items: Sequence[Callout | Marker],
           captions: Sequence[Caption]) -> tuple[list[tuple[float, float]], Box | None]:
    """How large each label and then each marker is, and the area to keep free for captions, in
    this theme.

    That is the size of the largest caption, all the time: a label that moved up for each caption
    and down again after it would distract.
    """
    def column(kind: str, texts: list[str]) -> str:
        return "".join(f'<div style="position:absolute;left:0;top:0"><div class="{kind}">'
                       f'{html.escape(text)}</div></div>' for text in texts)

    show(page, work, theme,
         column("callout", [x.text for x in items if isinstance(x, Callout)])
         + column("marker", [x.text for x in items if isinstance(x, Marker)])
         + column("caption", [x.text for x in captions]))
    settle(page)  # a label that grows is placed by its final size
    measure = ("kind => [...document.querySelectorAll(kind)].map("
               "x => [x.offsetWidth, x.offsetHeight])")
    labels = page.evaluate(FIT) + page.evaluate(measure, ".marker")
    shown = page.evaluate(measure, ".caption")
    if not shown:
        return labels, None
    width, height = (max(sizes) for sizes in zip(*shown))
    return labels, Box((WIDTH - width) / 2, HEIGHT - CAPTION_BOTTOM - height,
                       (WIDTH + width) / 2, HEIGHT)


def _arrange(items: Sequence[Callout | Marker], frames: Sequence[range], views: dict[int, View],
             sizes: Sequence[tuple[float, float]],
             captions: Box | None) -> list[list[tuple[Place, float] | None]]:
    """A place for each item in each of its `frames`, the earlier ones choosing first."""
    elements = [{n: in_view(x, views[n]) for n in span} for x, span in zip(items, frames)]
    taken: dict[int, list[Box]] = {}

    def allowed(i: int, n: int, place: Place | None, last: bool = False) -> Place | None:
        marker = isinstance(items[i], Marker)
        space = MARKER_APART if marker else EDGE
        if place is None or (
                captions and place.label.near(captions, MARKER_GAP if marker else EDGE)):
            return None
        if any(place.label.near(x, space) or place.arrow.near(x) for x in taken.get(n, ())):
            return None
        # leave what the others point at in sight, unless it is around this one or inside it
        for other in (x.get(n) for j, x in enumerate(elements) if j != i and not last):
            if other and marker:
                # and not on the far side of it, where the marker would seem to be that one's
                if (place.label.near(other) or elements[i][n].path_to(place.tip).near(other)
                        ) and not other.holds(elements[i][n]):
                    return None
            elif other and place.label.near(other) and not elements[i][n].near(other):
                return None
        return place

    def at_spot(i: int, spot: str, row: int = 0, last: bool = False) -> list[Place | None]:
        """Where marker `i` would be in each of its frames, if it always had that spot."""
        return [allowed(i, n, place_marker(box, sizes[i], captions, spot, row), last)
                if box else None for n, box in elements[i].items()]

    # markers on one side are tidier, so each set first tries the one that is free for most of it
    sides: dict[range, list[str]] = {}
    for span in {x for item, x in zip(items, frames) if isinstance(item, Marker)}:
        one_set = [i for i, x in enumerate(items) if isinstance(x, Marker) and frames[i] == span]
        free = {spot: sum(place is not None for i in one_set for place in at_spot(i, spot))
                for spot in MARKER_SPOTS}
        sides[span] = sorted(free, key=free.get, reverse=True)
    plans = []
    for i, (item, span) in enumerate(zip(items, frames)):
        if isinstance(item, Marker):
            plan = follow([at_spot(i, spot, row) for spot in sides[span] for row in (0, 1)])
            rest = follow([[None if found else place for found, place in
                            zip(plan, at_spot(i, spot, last=True))] for spot in MARKER_LAST])
            plan = [a or b for a, b in zip(plan, rest)]
        else:
            plan = follow([[
                allowed(i, n, place_label(box, sizes[i], captions, *spot))
                if (box := elements[i][n]) else None for n in span] for spot in SPOTS])
        for n, found in zip(span, plan):
            if found:
                taken.setdefault(n, []).extend((found[0].label, found[0].arrow))
            # while the camera moves there may be no room for a moment; then it is only hidden
            elif elements[i][n] and views[n] in (views.get(n - 1), views.get(n + 1)):
                raise CalloutError(_no_room(items, frames, i, n))
        plans.append(plan)
    return plans


def _name(item: Callout | Marker) -> str:
    return f"marker {item.text}" if isinstance(item, Marker) else repr(item.text)


def _no_room(items: Sequence[Callout | Marker], frames: Sequence[range], i: int, n: int) -> str:
    """Steps are named to a callout though they come later: it can't cover what they mark."""
    at = f"{n / FPS:.1f} s into the video"
    if isinstance(items[i], Marker):
        return (f"steps: there is no room for {_name(items[i])} {at}, clear of the other markers "
                "and labels; zoom in, mark things further apart, or show fewer at once")
    beside = [_name(x) for j, (x, span) in enumerate(zip(items, frames))
              if n in span and (j < i or isinstance(x, Marker))]
    return (f"callout {_name(items[i])}: there is no room for it {at}, outside the element it "
            "points at"
            + (f" and clear of {' and '.join(beside)}, which is showing too; show them one "
               "after the other" if beside else "")
            + "; zoom in less, point at something smaller, or shorten the text")


def _appearances(steps: Steps, span: tuple[float, float], clock: Clock,
                 spoken: Sequence[tuple[float, float]]) -> list[float]:
    """When each marker appears, in seconds from the start of `span`: their time in the video.

    As with a slide, a set time that stopped fitting is reported and not used.
    """
    length, count = span[1] - span[0], len(steps.elements)
    set_times, wrong = fit(move_steps(steps.steps, steps.start, length, clock), length, count)
    for what in wrong:
        print(f"showrunner: warning: steps on {count} elements: "
              f"{what.replace('the slide', 'the set')}; ignored that", file=sys.stderr)
    return step_times(count, set_times, length, speech_over(*span, spoken))


def _from(plan: list[tuple[Place, float] | None], at: int) -> list[tuple[Place, float] | None]:
    """`plan` with nothing before frame `at`, and fading in from there."""
    return [(found[0], round(min(found[1], (i - at + 1) / FADE_FRAMES), 3))
            if found and i >= at else None for i, found in enumerate(plan)]


def render_callouts(browser: Browser, work: Path, callouts: Sequence[Callout],
                    captions: Sequence[Caption], zooms: Sequence[Zoom], video_start: float,
                    video_end: float, theme: Theme = Theme(), clock: Clock = Clock(),
                    steps: Sequence[Steps] = (),
                    spoken: Sequence[tuple[float, float]] = ()) -> list[Overlay]:
    """Draw each callout, and each set of steps, as a film of the whole frame, for render.mux to
    lay under the slides.

    The times given are the recording's, and `clock` says where they are in the video. Only
    `spoken`, each line's (start, duration), is timed as in the video already. The films start on a
    frame of the video, as they have to move in step with the zooms.
    """
    items: list[Callout | Marker] = []
    frames: list[range] = []
    appear: list[int] = []  # the first of its frames that each item is in
    films: list[range] = []  # which items are in each
    for shown in (*callouts, *steps):
        span = clock.span(max(shown.start, video_start), min(shown.end, video_end))
        if not span or shown.end <= video_start:
            continue
        first, last = (round((x - video_start) * FPS) for x in span)
        if last <= first:
            continue
        if isinstance(shown, Callout):
            found, times = [shown], [0.0]
        else:
            found = [Marker(x.x, x.y, x.width, x.height, str(i))
                     for i, x in enumerate(shown.elements, start=1)]
            times = _appearances(shown, span, clock, spoken)
        films.append(range(len(items), len(items) + len(found)))
        items += found
        frames += [range(first, last)] * len(found)
        appear += [min(round(x * FPS), last - first - 1) for x in times]
    if not items:
        return []
    views = {n: view_at(zooms, clock.recorded(video_start + n / FPS)) for x in frames for n in x}
    context = browser.new_context()
    try:
        page = stopped_page(context)
        sizes, area = _sizes(page, work, theme, items, captions)
        plans = [_from(plan, at) for plan, at in
                 zip(_arrange(items, frames, views, sizes, area), appear)]
        overlays = []
        for number, film_of in enumerate(films):
            for i in film_of:
                if not any(plans[i]):
                    what = "steps: " if isinstance(items[i], Marker) else "callout "
                    print(f"showrunner: warning: {what}{_name(items[i])} isn't in the video, as "
                          "the camera never shows what it points at", file=sys.stderr)
            if not any(any(plans[i]) for i in film_of):
                continue
            show(page, work, theme, "".join(_item_html(items[i], sizes[i][0]) for i in film_of))
            page.evaluate("items => { window.items = items }", [
                {"from": appear[i], "places": [_numbers(x) for x in plans[i]]} for i in film_of])
            span = frames[film_of[0]]
            path = film(page, len(span) / FPS, work / f"callout{number}.mkv", draw=DRAW)
            # a little early, so that rounding can't make it a frame late
            start, end = (video_start + (n - 0.25) * FRAME for n in (span.start, span.stop))
            overlays.append(Overlay(path, max(start, video_start), end, animated=True))
        return overlays
    finally:
        context.close()


def _item_html(item: Callout | Marker, width: float) -> str:
    kind, arrow = "marker", ""
    if isinstance(item, Callout):
        kind, arrow = "callout", ('<svg class="callout-arrow" width="1920" height="1080" '
                                  'style="position:absolute;left:0;top:0"><path/><path/></svg>')
    return (f'<div class="item">{arrow}<div class="place" '
            f'style="position:absolute;width:{width}px"><div class="{kind}">'
            f'{html.escape(item.text)}</div></div></div>')


def _numbers(found: tuple[Place, float] | None) -> dict | None:
    """Whole pixels for the label, as its text would shimmer between them."""
    if found is None:
        return None
    place, opacity = found
    return {"opacity": opacity, "label": [round(place.label.left), round(place.label.top)],
            "start": [round(x, 1) for x in place.start], "tip": [round(x, 1) for x in place.tip]}
