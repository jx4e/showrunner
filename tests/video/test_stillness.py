import subprocess
import tracemalloc

import pytest

from showrunner.video.clock import FPS
from showrunner.video.stillness import find_movement


@pytest.fixture
def film(tmp_path):
    """A 4 s recording of a gray page with one box on it, drawn where and when `when` says."""
    def make(box, when, color="black"):
        out = tmp_path / "raw.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                        "color=0xdddddd:size=3840x2160:rate=30:duration=4", "-vf",
                        f"drawbox={box}:color={color}:t=fill:enable='{when}'", "-preset",
                        "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(out)], check=True)
        return out
    return make


def times(found):
    return [round(end, 2) for _, end in found]


def joined(found):
    spans = []
    for a, b in found:
        if spans and a <= spans[-1][1] + 1e-6:
            spans[-1][1] = max(b, spans[-1][1])
        else:
            spans.append([a, b])
    return spans


def test_finds_something_small_appearing_and_nothing_else(film):
    letter = film("x=1000:y=1000:w=18:h=36", "gte(t,2)")
    assert times(find_movement(letter, 0.5, 3.5)) == [pytest.approx(2, abs=1.1 / FPS)]
    assert find_movement(letter, 2.2, 3.8) == []


def test_a_blinking_text_cursor_is_still_but_a_box_that_goes_back_is_not(film):
    assert find_movement(film("x=1000:y=1000:w=2:h=40", "lt(mod(t,1),0.5)"), 0.2, 3.8) == []
    ticked = film("x=1000:y=1000:w=32:h=32", "between(t,1,2)")
    assert len(find_movement(ticked, 0.2, 3.8)) == 2


def test_a_slow_fade_is_a_movement_all_the_way(tmp_path):
    raw = tmp_path / "fade.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=white:size=1920x1080:rate=30:duration=4", "-vf",
                    "fade=out:st=1:d=2", "-pix_fmt", "yuv420p", str(raw)], check=True)
    found = times(find_movement(raw, 0, 4))
    assert 1 <= found[0] < 1.2 and 2.8 < found[-1] <= 3.1
    assert max(b - a for a, b in zip(found, found[1:])) < 0.2


@pytest.mark.parametrize("gray,start,seconds", [("0xdddddd", 2, 2), ("0xeeeeee", 2, 2),
                                                ("0xc3c3c3", 2, 4)])
def test_a_faint_fade_is_one_movement_from_start_to_end(tmp_path, gray, start, seconds):
    raw = tmp_path / "fade.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=white:size=1920x1080:rate=30:duration=8", "-filter_complex",
                    f"color={gray}:size=800x500:rate=30:duration=8,format=yuva420p,"
                    f"fade=in:st={start}:d={seconds}:alpha=1[x];[0][x]overlay=500:300",
                    "-crf", "18", "-pix_fmt", "yuv420p", str(raw)], check=True)
    ((begins, ends),) = joined(find_movement(raw, 0.5, 7.5))
    assert (begins, ends) == (pytest.approx(start, abs=0.25),
                              pytest.approx(start + seconds, abs=0.25))


def test_busy_footage_does_not_fill_the_memory(tmp_path):
    raw = tmp_path / "busy.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=960x540:rate=30:duration=8", "-vf",
                    "hue=H=2*PI*t,noise=alls=40:allf=t", "-pix_fmt", "yuv420p", str(raw)],
                   check=True)
    tracemalloc.start()
    try:
        assert len(find_movement(raw, 0, 8)) > 200
        assert tracemalloc.get_traced_memory()[1] < 40e6  # all the frames would be 31 MB more
    finally:
        tracemalloc.stop()
