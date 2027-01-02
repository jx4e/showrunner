"""When the picture in a recording's footage is moving, so that time can be added or taken out
where nobody will see it.

Frames are compared as small gray pictures. Each is compared with the first one that looked like
it, not with the one before, so a slow fade adds up to a change too. By then it has been going on
for a while, and it may go on after its last change, so each change is followed both ways to
where the pixels in it stay the same.
"""
import subprocess
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .clock import FPS

WIDTH, HEIGHT = 480, 270  # a letter on the page is still a few pixels wide
NOISE = 10  # of 255. Compression changes a still picture by up to 7, and a typed letter by 60
CARET = 2  # pixels: how wide a blinking text cursor can be here. A tick box is twice that
SETTLED = 1 / 8  # of a change: pixels that move less than this in a second have stopped
SAMPLE = 1000  # pixels to follow, of those that changed. Their average hides the noise
KEPT = 3 * FPS  # frames to look back through for the start of a change, which is about 12 MB


def _changed(a: bytes, b: bytes) -> list[int]:
    """The pixels that differ by more than compression does."""
    if a == b:
        return []
    return [i for i, (x, y) in enumerate(zip(a, b)) if abs(x - y) > NOISE]


def _narrow(pixels: list[int]) -> bool:
    columns = [i % WIDTH for i in pixels]
    return max(columns) - min(columns) < CARET


def _settles(levels: Sequence[float], enough: float) -> int:
    """The first of `levels`, one for each frame, that is still the same a second later."""
    last = len(levels) - 1
    return next(i for i, x in enumerate(levels) if abs(levels[min(i + FPS, last)] - x) <= enough)


class _Change:
    """A change between two frames, and how far the pixels in it are in the frames around it."""
    def __init__(self, before: bytes, after: bytes, pixels: list[int], number: int):
        followed = pixels[::len(pixels) // SAMPLE + 1]
        self.brighter = [i for i in followed if after[i] > before[i]]
        self.darker = [i for i in followed if after[i] < before[i]]
        self.number = number  # of the first frame after it
        self.levels = [self.level(after)]  # from that frame on
        self.enough = (self.levels[0] - self.level(before)) * SETTLED

    def level(self, frame: bytes) -> float:
        total = sum(frame[i] for i in self.brighter) - sum(frame[i] for i in self.darker)
        return total / (len(self.brighter) + len(self.darker))

    def start(self, earlier: Sequence[bytes]) -> int:
        """The last frame before it began, where `earlier` are the ones before the change."""
        return self.number - 1 - _settles([self.level(x) for x in reversed(earlier)], self.enough)

    def end(self) -> int:
        """The first frame after it was over."""
        return self.number + _settles(self.levels, self.enough)


@dataclass
class _Narrow:
    """A change that may be a text cursor's. Its frames are `number` - 1 and `number`."""
    number: int
    returns: bool = False  # whether it, or the next change, puts back what was there before


def find_movement(raw: Path, start: float, end: float) -> list[tuple[float, float]]:
    """The (start, end) of every change between those times, in order. They can overlap.

    A blinking text cursor isn't one. After a click in a form there is one until the end, and no
    pause could be shortened. It is the narrow change that goes back to how it was.
    """
    found: list[tuple[int, int]] = []  # the last frame before each movement and the first after
    narrow: list[_Narrow] = []
    older = shown = None  # the last two pictures that differ
    previous: _Narrow | None = None  # the change between those, if it was narrow
    change: _Change | None = None  # the last one that wasn't
    earlier: deque[bytes] = deque(maxlen=KEPT)  # the frames since then
    cmd = ["ffmpeg", "-loglevel", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}",
           "-i", str(raw), "-vf", f"fps={FPS},scale={WIDTH}:{HEIGHT}:flags=area,format=gray",
           "-f", "rawvideo", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as ffmpeg:
        assert ffmpeg.stdout is not None
        number = 0
        while len(frame := ffmpeg.stdout.read(WIDTH * HEIGHT)) == WIDTH * HEIGHT:
            pixels = _changed(shown, frame) if shown else []
            now = _Narrow(number) if pixels and _narrow(pixels) else None
            if pixels:
                picture = frame
                if now:  # keep the rest as it was, or a cursor would hide a slow fade beside it
                    patched = bytearray(shown)
                    for i in pixels:
                        patched[i] = frame[i]
                    picture = bytes(patched)
                if older and (now or previous) and not _changed(older, picture):
                    for x in (now, previous):
                        if x:
                            x.returns = True
                older, shown, previous = shown, picture, now
            if now:
                narrow.append(now)
            if pixels and not now:
                if change:
                    found.append((found.pop()[0], change.end()))
                change = _Change(older, frame, pixels, number)
                found.append((change.start(earlier), number))
                earlier.clear()
            elif change:
                change.levels.append(change.level(frame))
            shown = shown or frame
            earlier.append(frame)
            number += 1
    if ffmpeg.returncode:
        raise subprocess.CalledProcessError(ffmpeg.returncode, cmd)
    if change:
        found.append((found.pop()[0], change.end()))
    found += [(x.number - 1, x.number) for x in narrow if not x.returns]
    return [(start + a / FPS, start + b / FPS) for a, b in sorted(found)]
