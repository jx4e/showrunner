"""When each step of a slide happens, such as its bullets appearing one by one.

This is worked out each time a video is built and never stored, so it follows the narration when
a line's length changes. Only times the demo or its edits set are kept: `set_times`, a list
in seconds from the slide's start, with None for a step that has none. It can stop early.

Times here are seconds from the slide's start, except where they say otherwise.
"""
import math
from collections.abc import Sequence

from .component import ComponentError

READ = 1.0  # the least time to leave the last step on screen, if the slide is long enough


def check_set_times(given: object) -> list[float | None]:
    """Refuse what would be wrong on any slide. `fit` does the rest."""
    if not isinstance(given, (list, tuple)):
        raise ComponentError("steps must be a list of seconds from the slide's start, such as "
                             f"[0, 1.5, 4], got {given!r}")
    before = 0.0
    for number, at in enumerate(given, start=1):
        if at is None:
            continue
        if not isinstance(at, (int, float)) or isinstance(at, bool) or not 0 <= at < math.inf:
            raise ComponentError(f"steps: number {number} must be seconds from the slide's start, "
                                 f"0 or more, or empty (None, or null in JSON) to have it worked "
                                 f"out; got {at!r}")
        if at < before:
            raise ComponentError(f"steps: number {number} is set to {at:g} s, before an earlier "
                                 f"step at {before:g} s; put them in order")
        before = at
    return list(given)


def fit(set_times: Sequence[float | None], length: float,
        count: int | None = None) -> tuple[list[float | None], list[str]]:
    """The set times that a slide of this length and number of steps can use, and what is wrong
    with the others. Without `count`, only the length is checked."""
    usable, wrong = list(set_times), []
    if count is not None and len(usable) > count:
        wrong.append(f"steps is a list of {len(usable)}, but the slide has {count or 'no'} "
                     f"step{'' if count == 1 else 's'}")
        del usable[count:]
    for i, at in enumerate(usable):
        if at is not None and at >= length:
            wrong.append(f"step {i + 1} is set to {at:g} s, but the slide lasts {length:.2f} s")
            usable[i] = None
    return usable, wrong


def speech_over(start: float, end: float,
                spoken: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """When someone is speaking over the slide shown from `start` to `end`: all of it if nobody is.

    These two and `spoken`, each line's (start, duration), are on the capture clock. A line counts
    if most of it is spoken over the slide, or if it goes on for most of the slide. Otherwise the
    slide isn't what the line is about, and the steps would be squeezed into its last words. Which
    began first says nothing: a slide opened in a voiceover block starts just after its line.
    """
    for at, duration in spoken:
        begins, ends = max(at, start), min(at + duration, end)
        if ends - begins > min(duration, end - start) / 2:
            return begins - start, ends - start
    return 0.0, end - start


def step_times(count: int, set_times: Sequence[float | None], length: float,
               speech: tuple[float, float]) -> list[float]:
    """When each of `count` steps happens. `set_times` must `fit`.

    The speech is split into as many equal parts as there are steps, and each step happens at the
    start of its part. So the first is there as the voice starts, and the last is on screen for as
    long as any other. If that leaves the last less than READ, they all come closer together.

    Steps between two set times are spread evenly between them. Those before the first set time
    are spread from the start of the speech, and those after the last over what is left of it.
    """
    if not count:
        return []
    begins, ends = speech
    times = [*set_times, *[None] * (count - len(set_times))]
    if times[0] is None:
        times[0] = min([begins, *(x for x in times if x is not None)])
    known = [i for i, at in enumerate(times) if at is not None]
    for a, b in zip(known, known[1:]):
        for i in range(a + 1, b):
            times[i] = times[a] + (times[b] - times[a]) * (i - a) / (b - a)
    last = known[-1]
    after, at = count - 1 - last, times[last]
    if after:
        ends = ends if ends > at else length
        gap = max(0.0, min((ends - at) / (after + 1), (length - READ - at) / after))
        times[last + 1:] = [at + gap * i for i in range(1, after + 1)]
    return [round(x, 3) for x in times]
