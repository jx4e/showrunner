"""Where each moment of a recording is in its video, once sections are cut out of it.

The footage, narration, captions, slides and camera all get their place from one Clock, so a cut
can't move one of them without the others. Everything is in seconds on the capture clock, and
`at` gives a time on the same clock with the cut sections closed up.

Cuts are whole frames. The footage can only lose whole frames, and if the rest lost anything
else, every cut would put the sound a little further from the picture.

`removed` is the only sum, and the rest is made from it. Something that lengthens the video, such
as holding a frame, would be a part that removes less than nothing.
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
    """`cuts`: the (start, end) of each. They don't overlap, and are whole frames long."""
    cuts: tuple[tuple[float, float], ...] = ()

    def removed(self, start: float, end: float) -> float:
        """How much of the time from `start` to `end` is cut out."""
        return sum(max(0.0, min(b, end) - max(a, start)) for a, b in self.cuts)

    def at(self, moment: float) -> float:
        """A moment that was cut out is where the sections on either side of it now meet."""
        return moment - self.removed(-math.inf, moment)

    def span(self, start: float, end: float) -> tuple[float, float] | None:
        """Where something shown from `start` to `end` is now, or None if it was cut out."""
        removed = self.removed(start, end)
        if removed and end - start - removed < FLASH:
            return None
        return self.at(start), self.at(end)
