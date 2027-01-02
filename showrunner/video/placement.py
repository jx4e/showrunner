"""Where a callout's label or a step's marker goes in each frame, beside the element it is for.

All sizes and places are in the video's pixels. `view` is the part of the page that fills it.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import product
from typing import Protocol

from .render import HEIGHT, WIDTH, View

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
# Where a marker can be, best first: beside what it marks, or else on a corner of it. Then it only
# has to be clear of the captions and the other markers and labels.
MARKER_GAP = 10  # to what it marks, the frame and a caption
MARKER_APART = 2  # from the next marker, so that a list's rows can have one each
MARKER_SPOTS = ("left", "above", "right", "below")
MARKER_LAST = ("top left corner", "top right corner", "over captions")


class HasBox(Protocol):
    """Something in the app, in page pixels."""
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class Box:
    left: float
    top: float
    right: float
    bottom: float

    def near(self, other: "Box", space: float = 0) -> bool:
        return (self.left < other.right + space and other.left < self.right + space
                and self.top < other.bottom + space and other.top < self.bottom + space)

    def holds(self, other: "Box") -> bool:
        return (self.left <= other.left and self.top <= other.top
                and self.right >= other.right and self.bottom >= other.bottom)

    def path_to(self, point: tuple[float, float]) -> "Box":
        """What lies between it and a point."""
        x = _between(self.left, point[0], self.right)
        y = _between(self.top, point[1], self.bottom)
        return Box(min(x, point[0]), min(y, point[1]), max(x, point[0]), max(y, point[1]))


@dataclass(frozen=True)
class Place:
    """Where a callout is in one frame. The arrow goes from `start`, on the label, to `tip`.

    A marker has no arrow, so for one both are its middle.
    """
    label: Box
    start: tuple[float, float]
    tip: tuple[float, float]

    @property
    def arrow(self) -> Box:
        (a, b), (x, y) = self.start, self.tip
        return Box(min(a, x - HEAD), min(b, y - HEAD), max(a, x + HEAD), max(b, y + HEAD))


def in_view(item: HasBox, view: View) -> Box | None:
    """The part of its element that the camera sees, or None if that is too little to point at."""
    scale = WIDTH / view.width
    left, top = (item.x - view.x) * scale, (item.y - view.y) * scale
    width, height = item.width * scale, item.height * scale
    box = Box(max(0.0, left), max(0.0, top), min(WIDTH, left + width), min(HEIGHT, top + height))
    if (box.right - box.left < min(LEAST, width) - 0.5
            or box.bottom - box.top < min(LEAST, height) - 0.5):
        return None
    return box


def _between(low: float, value: float, high: float) -> float:
    return max(low, min(value, high))


def place_label(element: Box, size: tuple[float, float], captions: Box | None, side: str,
                along: float, gap: float) -> Place | None:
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


def place_marker(element: Box, size: tuple[float, float], captions: Box | None,
                 spot: str, row: int = 0) -> Place | None:
    """The marker there, or None if it would leave the frame.

    It is level with the middle of a small element, and with the start of a large one. In `row` 1
    there is space for another marker between the two, for things that are close together.
    """
    if spot == "over captions" and (captions is None or element.bottom < captions.top):
        return None
    width, height = size
    across, down = (MARKER_GAP + row * (x + MARKER_APART) for x in size)
    x = min((element.left + element.right) / 2, element.left + width / 2) - width / 2
    y = min((element.top + element.bottom) / 2, element.top + height) - height / 2
    left, top = {
        "left": (element.left - across - width, y),
        "right": (element.right + across, y),
        "above": (x, element.top - down - height),
        "below": (x, element.bottom + down),
        "top left corner": (element.left, element.top),
        "top right corner": (element.right - width, element.top),
        "over captions": (x, captions.top - MARKER_GAP - height if captions else 0),
    }[spot]
    inside = (_between(MARKER_GAP, left, WIDTH - MARKER_GAP - width),
              _between(MARKER_GAP, top, HEIGHT - MARKER_GAP - height))
    if (spot in ("left", "right") and inside[0] != left
            or spot in ("above", "below") and inside[1] != top):
        return None  # moving it into the frame would put it on the element
    left, top = inside
    middle = (left + width / 2, top + height / 2)
    return Place(Box(left, top, left + width, top + height), middle, middle)


def follow(options: Sequence[Sequence[Place | None]]) -> list[tuple[Place, float] | None]:
    """A place and an opacity for each frame, from the places that each spot would give it.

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
