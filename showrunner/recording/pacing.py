"""Make room in a recording for narration whose length has changed, and no more room than that.

- A shorter line leaves a pause. It is taken out where nothing on screen moves, so no action is
  lost and the picture doesn't jump.
- A longer line first runs on into the quiet time after it. If that isn't enough, the picture
  stands still until the line is over: on the last frame before whatever comes next that isn't in
  the middle of a movement.

What comes next is another line, the start or end of a slide, or the end of the video, but not a
line or slide that is cut out. Each line only ever changes the time between its own start and that,
so lines can't affect each other.

A slide that the line is spoken over is drawn again, so it only gets shorter or longer.
"""
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..video.clock import FPS, FRAME, Clock
from ..video.marks import SPOTLIGHT_FADE
from ..video.overlays import FADE, Slide
from ..video.stillness import find_movement
from .reword import Voices
from .saved import Line, Recording

GAP = 0.25  # seconds of quiet to leave after a longer line, as `demo.voiceover` does
EDGE = 0.1  # seconds to stay away from a movement, which also covers times that are a frame out
READ = 1.0  # seconds to leave a callout, spotlight, marker, or slide's step set by hand on screen
# A held frame looks like a page that nobody is touching, which is normal for about one sentence.
# After 3 s, some 8 words, with not even the cursor moving, the video seems to have stopped.
LONG_HOLD = 3.0
SHORT_HOLD = 0.5  # the same, if something was moving and stops dead

Span = tuple[float, float]
# As find_movement, which decodes that part of the video and can take seconds.
Finder = Callable[[Path, float, float], list[Span]]


@dataclass(frozen=True)
class Paced:
    lines: list[Line]  # with their new audio and length
    clock: Clock
    shortened: list[Span] = field(default_factory=list)  # pauses taken out, on the capture clock
    warnings: list[str] = field(default_factory=list)
    # By line, when the picture is held for it and for how long. That can be after the next line,
    # if that one is cut out, so the time alone doesn't tell whose it is.
    held: dict[str, tuple[float, float]] = field(default_factory=dict)


def _without(spans: Sequence[Span], holes: Sequence[Span]) -> list[Span]:
    """What is left of `spans` outside `holes`."""
    left = list(spans)
    for start, end in holes:
        left = [x for a, b in left for x in ((a, min(b, start)), (max(a, end), b)) if x[1] > x[0]]
    return left


def _under(slide: Slide) -> Span:
    """When the slide hides the app completely."""
    return slide.start + FADE, slide.end - FADE


def _is_over(slide: Slide, line: Line) -> bool:
    """Whether the line is spoken over the slide from its start, so their lengths go together."""
    return abs(slide.start - line.start) < FADE


def _still(recording: Recording, span: Span, movement: Sequence[Span], keep: Sequence[Span],
           clock: Clock) -> list[Span]:
    """The parts of `span` where nothing that is seen moves, in order, without what is cut."""
    on_page = [*movement, *((x.start, x.end) for x in recording.marks),
               *((x.start, x.start + x.duration) for x in recording.zooms),
               *(x for s in recording.spotlights for x in (
                   (s.start, s.start + SPOTLIGHT_FADE), (s.end - SPOTLIGHT_FADE, s.end)))]
    fades = [x for s in recording.slides
             for x in ((s.start, s.start + FADE), (s.end - FADE, s.end))]
    hidden = [_under(x) for x in recording.slides if x.end - x.start > 2 * FADE]
    moving = [*_without(on_page, hidden), *fades, *keep]
    return _without([span], [*((a - EDGE, b + EDGE) for a, b in moving), *clock.cuts])


def _frames(recording: Recording, moment: float, rounded: Callable[[float], int]) -> float:
    """A moment on the capture clock as a whole number of frames from the start of the video."""
    return recording.trim_start + rounded((moment - recording.trim_start) * FPS) / FPS


def _up(frames: float) -> int:
    return math.ceil(frames - 1e-6)


def _down(frames: float) -> int:
    return math.floor(frames + 1e-6)


def _shorten(recording: Recording, line: Line, seconds: float, ends: float,
             clock: Clock, find: Finder) -> list[Span]:
    """The parts to take out of the pause after `line`, now that it only lasts for `seconds`."""
    quiet = (line.start + seconds, min(line.start + line.duration, ends))
    if quiet[1] - quiet[0] < EDGE:
        return []
    # a slide with a length of its own needs all of it to be read, and so does a step set by hand
    keep = [(x.start, x.end) for x in recording.slides if not _is_over(x, line)]
    keep += [(x.start + at, x.start + at + READ) for x in recording.slides if _is_over(x, line)
             for at in x.steps if at is not None]
    keep += [(x.start, min(x.end, x.start + READ))
             for x in (*recording.callouts, *recording.spotlights)]
    for x in recording.steps:  # a second for each marker, and for those timed by hand their own
        keep += [(x.start, min(x.end, x.start + READ * len(x.elements))),
                 *((x.start + at, min(x.end, x.start + at + READ)) for at in x.steps
                   if at is not None and x.start + at < x.end)]
    # from the line's start, as it takes a moment to tell a blinking text cursor from an action
    movement = find(recording.raw, line.start, ends)
    found = [(_frames(recording, a, _up), _frames(recording, b, _down))
             for a, b in _still(recording, quiet, movement, keep, clock)]
    return [(a, b) for a, b in found if b - a > EDGE]


def _hold(recording: Recording, line: Line, seconds: float, ends: float,
          clock: Clock, find: Finder) -> tuple[float, float, bool] | None:
    """The moment to hold at and for how long, and whether that stops a movement. None if the
    quiet time after the line is enough."""
    spoken_until = line.start + line.duration
    quiet = max(0.0, ends - spoken_until - clock.removed(spoken_until, ends))
    extra = seconds - line.duration - (quiet - min(GAP, quiet))
    if extra < FRAME / 2:
        return None
    window = (line.start + EDGE, ends - EDGE)
    movement = find(recording.raw, line.start, ends)
    for moving, allowed in ((movement, True), ([], False)):  # or at least not in a glide
        for a, b in reversed(_still(recording, window, moving, [], clock)):
            at = _frames(recording, b, _down)
            if at - a > FRAME:
                return at, _up(extra * FPS) / FPS, not allowed
    left = _without([(recording.trim_start, ends - EDGE)], clock.cuts)
    return _frames(recording, left[-1][1], _down), _up(extra * FPS) / FPS, True


def pace(recording: Recording, voices: Voices, clock: Clock, find: Finder | None = None) -> Paced:
    """Give lines the audio and length in `voices`. `recording` has the edits but not the cuts,
    which are in `clock`, and a line that is cut out stays as it was. The app has a `find` of its
    own, as it can't wait for the video to be decoded."""
    find = find or find_movement
    lines, shortened, warnings, held = [], [], [], {}
    slides = [x for x in recording.slides if clock.span(x.start, x.end)]
    spoken = [x for x in recording.lines if clock.span(x.start, x.start + x.duration)]
    for line in recording.lines:
        spoken_until = line.start + line.duration
        if line.key not in voices or line not in spoken:
            lines.append(line)
            continue
        audio, seconds = voices[line.key]
        lines.append(replace(line, audio=audio, duration=seconds))
        next_things = [*(x.start for x in spoken if x is not line),
                       *(t for x in slides for t in (x.start, x.end)), recording.end]
        ends = min((t for t in next_things if t > spoken_until - FRAME / 2), default=spoken_until)
        if seconds < line.duration:
            shortened += _shorten(recording, line, seconds, ends, clock, find)
        elif found := _hold(recording, line, seconds, ends, clock, find):
            at, extra, moving = found
            held[line.key] = at, extra
            on_slide = any(a <= at <= b for a, b in map(_under, recording.slides))
            if not on_slide and extra > (SHORT_HOLD if moving else LONG_HOLD):
                warnings.append(
                    f"narration {line.key!r}: the picture stands still for {extra:.1f} s, at "
                    f"{at - recording.trim_start:.2f} in the recording, until the line is over. "
                    + ("Something is moving there, so that" if moving else "That")
                    + " may look frozen. Use fewer words, or put these in the demo script and "
                    "record again")
    return Paced(lines, Clock(tuple(sorted([*clock.cuts, *shortened])),
                              tuple(sorted(held.values()))),
                 sorted(shortened), warnings, held)
