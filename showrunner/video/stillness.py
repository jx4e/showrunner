"""When the picture in a recording's footage is moving, so that time can be added or taken out
where nobody will see it.

Frames are compared as small gray pictures. Each is compared with the first one that looked like
it, not with the one before, so a slow fade adds up to a movement too.
"""
import subprocess
from pathlib import Path

from .clock import FPS

WIDTH, HEIGHT = 480, 270  # a letter on the page is still a few pixels wide
NOISE = 10  # of 255. Compression changes a still picture by up to 7, and a typed letter by 60
CARET = 2  # pixels: how wide a blinking text cursor can be here. A tick box is twice that


def _changed(a: bytes, b: bytes) -> list[int]:
    """The pixels that differ by more than compression does."""
    if a == b:
        return []
    return [i for i, (x, y) in enumerate(zip(a, b)) if abs(x - y) > NOISE]


def _narrow(pixels: list[int]) -> bool:
    columns = [i % WIDTH for i in pixels]
    return max(columns) - min(columns) < CARET


def find_movement(raw: Path, start: float, end: float) -> list[tuple[float, float]]:
    """The (start, end) of every change between those times, each a frame long.

    A blinking text cursor isn't one. After a click in a form there is one until the end, and no
    pause could be shortened. It is the narrow change that goes back to how it was.
    """
    pictures: list[tuple[int, bytes]] = []  # each with the number of its first frame
    changes: list[list[int]] = []  # the pixels that changed from each picture to the next
    cmd = ["ffmpeg", "-loglevel", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}",
           "-i", str(raw), "-vf", f"fps={FPS},scale={WIDTH}:{HEIGHT}:flags=area,format=gray",
           "-f", "rawvideo", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as ffmpeg:
        assert ffmpeg.stdout is not None
        number = 0
        while len(frame := ffmpeg.stdout.read(WIDTH * HEIGHT)) == WIDTH * HEIGHT:
            if not pictures:
                pictures.append((number, frame))
            elif changed := _changed(pictures[-1][1], frame):
                pictures.append((number, frame))
                changes.append(changed)
            number += 1
    if ffmpeg.returncode:
        raise subprocess.CalledProcessError(ffmpeg.returncode, cmd)

    def same(i: int, j: int) -> bool:
        return (0 <= i and j < len(pictures)
                and not _changed(pictures[i][1], pictures[j][1]))

    return [(start + (number - 1) / FPS, start + number / FPS)
            for i, ((number, _), changed) in enumerate(zip(pictures[1:], changes))
            if not (_narrow(changed) and (same(i, i + 2) or same(i - 1, i + 1)))]
