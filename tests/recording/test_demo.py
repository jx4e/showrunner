import time
from pathlib import Path

import pytest

from showrunner.recording.demo import Demo, NarrationError
from showrunner.video.render import Cue, View


class FakeCapture:
    def __init__(self):
        self._t0 = time.monotonic()

    def elapsed(self):
        return time.monotonic() - self._t0


class FakePage:
    """Stands in for a Playwright Page: only wait_for_timeout is used by Demo."""

    def __init__(self):
        self.waits: list[float] = []

    def wait_for_timeout(self, ms):
        self.waits.append(ms)
        time.sleep(ms / 1000)


LINES = {"a": (Path("a.mp3"), 1.0), "b": (Path("b.mp3"), 1.0)}


def make_demo(lines=LINES):
    return Demo(FakePage(), FakeCapture(), dict(lines), "http://127.0.0.1:1")


def test_unknown_key_raises():
    demo = make_demo()
    with pytest.raises(NarrationError, match="nope"):
        with demo.voiceover("nope"):
            pass


def test_key_spoken_twice_raises():
    demo = make_demo()
    with demo.voiceover("a", pad=0):
        pass
    with pytest.raises(NarrationError, match="'a'"):
        with demo.voiceover("a"):
            pass


def test_voiceover_appends_cue_and_waits_out_line():
    demo = make_demo()
    t0 = demo._capture.elapsed()
    with demo.voiceover("a", pad=0.25) as dur:
        assert dur == 1.0
    t1 = demo._capture.elapsed()
    assert demo.timeline == [Cue(Path("a.mp3"), demo.timeline[0].start)]
    assert demo.first_cue_at == demo.timeline[0].start
    assert demo.timeline[0].start >= t0
    assert 1.2 <= t1 - t0 < 1.5
    # waits go through the page, never time.sleep
    assert demo.page.waits


def test_long_block_does_not_overlap():
    demo = make_demo()
    with demo.voiceover("a"):
        demo.page.wait_for_timeout(2000)
    with demo.voiceover("b"):
        pass
    a, b = demo.timeline
    assert b.start >= a.start + 2.0
    # no extra wait after an overrunning block: B starts promptly
    assert b.start < a.start + 2.2


def test_dry_run_line_records_start_without_cue():
    demo = make_demo({"a": (None, 1.0)})
    with demo.voiceover("a", pad=0):
        pass
    assert demo.timeline == []
    assert demo.first_cue_at is not None


def test_check_all_spoken_lists_unspoken():
    demo = make_demo()
    with demo.voiceover("a", pad=0):
        pass
    with pytest.raises(NarrationError, match="'b'"):
        demo.check_all_spoken()


def test_failed_block_does_not_wait():
    demo = make_demo()
    start = time.monotonic()
    with pytest.raises(RuntimeError):
        with demo.voiceover("a"):
            raise RuntimeError("boom")
    assert time.monotonic() - start < 0.5


def test_pause_uses_page_wait():
    demo = make_demo()
    demo.pause(0.1)
    assert demo.page.waits == [100]


class FakeLocator:
    def __init__(self, x, y, width, height):
        self.box = {"x": x, "y": y, "width": width, "height": height}

    def scroll_into_view_if_needed(self):
        pass

    def bounding_box(self):
        return self.box


def test_zoom_centres_and_stays_on_the_page():
    demo = make_demo()
    demo.zoom(FakeLocator(900, 500, 120, 80), ms=1)
    assert demo.zooms[-1].view == View(480, 270, 960)  # capped at 2x
    demo.zoom(FakeLocator(0, 0, 50, 50), ms=1)
    assert demo.zooms[-1].view == View(0, 0, 960)
    demo.zoom(FakeLocator(0, 0, 1920, 1080), ms=1)
    assert demo.zooms[-1].view == View()


def test_off_camera_target_pans_but_visible_one_does_not():
    demo = make_demo()
    demo.zoom(FakeLocator(0, 0, 50, 50), ms=1)
    demo._keep_in_view(FakeLocator(100, 100, 50, 50).box, ms=1)
    assert len(demo.zooms) == 1
    demo._keep_in_view(FakeLocator(1800, 1000, 50, 50).box, ms=1)
    assert demo.zooms[-1].view == View(960, 540, 960)


def test_title_starts_video_resets_zoom_and_can_speak():
    demo = make_demo()
    demo.title("Hi", seconds=0.05)
    assert demo.first_cue_at == demo.cards[0].start
    demo.zoom(FakeLocator(0, 0, 50, 50), ms=1)
    demo.title("Bye", key="a")
    assert demo.zooms[-1].view == View()
    assert "a" in demo.spoken
    assert demo.cards[1].end - demo.cards[1].start >= 1.0
