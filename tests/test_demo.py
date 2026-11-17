import time
from pathlib import Path

import pytest

from showrunner.demo import Demo, NarrationError
from showrunner.render import Cue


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
