"""Where each moment of a recording is in its video, once sections are cut out or frames held.

The footage, narration, captions, slides and camera all get their place from one Clock, so a cut
or a hold can't move one of them without the others. Everything is in seconds on the capture
clock, and `at` gives a time on the same clock with the cut sections closed up and the holds let in.

Both are whole frames. The footage can only lose or repeat whole frames, and if the rest moved by
anything else, every cut would put the sound a little further from the picture.

`removed` is the only sum, and the rest is made from it. A hold removes less than nothing.
"""
import math
from dataclasses import dataclass

FPS = 30
FRAME = 1 / FPS
FLASH = 0.1  # what a cut leaves less of than this would only flicker, so it goes too


def whole_frames(seconds: float) -> float:
    """Halves always go up, so that two times a frame apart stay a frame apart."""
    return math.floor(seconds * FPS + 0.5 + 1e-6) / FPS


@dataclass(frozen=True)
class Clock:
    """`cuts`: the (start, end) of each. They don't overlap, and are whole frames long.

    `holds`: the (moment, seconds) of each. The frame that ends at that moment stays for that much
    longer, so what happens at the moment itself comes after the hold. It is never inside a cut.
    """
    cuts: tuple[tuple[float, float], ...] = ()
    holds: tuple[tuple[float, float], ...] = ()

    def removed(self, start: float, end: float) -> float:
        """How much shorter the time from `start` to `end` is, or less than 0 if it is longer."""
        return (sum(max(0.0, min(b, end) - max(a, start)) for a, b in self.cuts)
                - sum(seconds for moment, seconds in self.holds if start < moment <= end))

    def at(self, moment: float) -> float:
        """A moment that was cut out is where the sections on either side of it now meet."""
        return moment - self.removed(-math.inf, moment)

    def recorded(self, moment: float) -> float:
        """Which moment of the recording is at this time of the video: `at`, backwards.

        All of a hold is the frame that it repeats. `moment` is that of a frame, so being up to
        half a frame out can't matter.
        """
        changes = sorted([*((a, False, b - a) for a, b in self.cuts),
                          *((at, True, seconds) for at, seconds in self.holds)],
                         key=lambda x: (x[0], not x[1]))  # a hold is before the cut it meets
        for at, is_hold, seconds in changes:
            if moment + FRAME / 2 < at:
                break
            if not is_hold:
                moment += seconds
            elif moment + FRAME / 2 < at + seconds:
                return at - FRAME
            else:
                moment -= seconds
        return moment

    def span(self, start: float, end: float) -> tuple[float, float] | None:
        """Where something shown from `start` to `end` is now, or None if it was cut out."""
        removed = self.removed(start, end)
        if removed and end - start - removed < FLASH:
            return None
        return self.at(start), self.at(end)
