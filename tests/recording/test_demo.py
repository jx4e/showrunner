import time
from pathlib import Path

import pytest

from showrunner.components.component import ComponentError
from showrunner.recording.demo import Demo, NarrationError
from showrunner.video.callouts import CalloutError
from showrunner.video.overlays import FADE
from showrunner.video.render import View


class FakeCapture:
    def __init__(self):
        self._t0 = time.monotonic()
        self.new_page_times = []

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


def test_voiceover_records_start_and_waits_out_line():
    demo = make_demo()
    t0 = demo._capture.elapsed()
    with demo.voiceover("a", pad=0.25) as dur:
        assert dur == 1.0
    t1 = demo._capture.elapsed()
    start, duration = demo.spoken["a"]
    assert duration == 1.0
    assert demo.first_cue_at == start >= t0
    assert 1.2 <= t1 - t0 < 1.5
    # waits go through the page, never time.sleep
    assert demo.page.waits


def test_long_block_does_not_overlap():
    demo = make_demo()
    with demo.voiceover("a"):
        demo.page.wait_for_timeout(2000)
    with demo.voiceover("b"):
        pass
    a, b = demo.spoken["a"][0], demo.spoken["b"][0]
    assert b >= a + 2.0
    # no extra wait after an overrunning block: B starts promptly
    assert b < a + 2.2


def test_dry_run_line_is_timed():
    demo = make_demo({"a": (None, 1.0)})
    with demo.voiceover("a", pad=0):
        pass
    assert demo.spoken["a"] == (demo.first_cue_at, 1.0)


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
    assert demo.first_cue_at == demo.slides[0].start
    demo.zoom(FakeLocator(0, 0, 50, 50), ms=1)
    demo.title("Bye", key="a")
    assert demo.zooms[-1].view == View()
    assert "a" in demo.spoken
    assert demo.slides[1].end - demo.slides[1].start >= 1.0


def test_slide_is_what_title_calls():
    demo = make_demo()
    demo.zoom(FakeLocator(0, 0, 50, 50), ms=1)
    demo.slide("title", key="a", heading="Hi", subtitle="there")
    demo.title("Hi", "there", 0.01)
    demo.title("Hi", None, 0.01)  # worked before there were components
    assert demo.zooms[-1].view == View() and "a" in demo.spoken
    spoken, short, bare = demo.slides
    assert spoken.end - spoken.start >= 1.0 > short.end - short.start
    assert (spoken.component, spoken.settings) == (short.component, short.settings) == (
        "title", {"heading": "Hi", "subtitle": "there"})
    assert bare.settings["subtitle"] == ""


def test_bad_slide_fails_at_the_call():
    demo = make_demo()
    for call in (lambda: demo.slide("nope"), lambda: demo.slide("title"), lambda: demo.title(5),
                 lambda: demo.slide("title", heading="Hi", color="red"),
                 lambda: demo.slide("title", heading="Hi", steps=[2, 1])):
        with pytest.raises(ComponentError):
            call()
    assert demo.slides == [] and demo.first_cue_at is None and demo.page.waits == []


def test_callout_lets_the_demo_go_on_and_lasts_until_the_line_ends():
    demo, button = make_demo(), FakeLocator(900, 500, 120, 80)
    with demo.voiceover("a", pad=0.1):
        before = demo._capture.elapsed()
        demo.callout(button, "One click")
        demo.callout(button, "Briefly", seconds=0.3)
        assert demo._capture.elapsed() - before < 0.1
        demo.zoom(button, ms=1)
    until_end, brief = demo.callouts
    assert (until_end.text, until_end.x, until_end.width) == ("One click", 900, 120)
    assert until_end.end == pytest.approx(demo.spoken["a"][0] + 1.1, abs=0.1)
    assert brief.end - brief.start == pytest.approx(0.3)


def test_callout_ends_when_its_page_is_left_or_a_slide_has_covered_it():
    demo, button = make_demo(), FakeLocator(900, 500, 120, 80)
    demo._capture.new_page_times.append(demo._capture.elapsed())  # the page it is on
    demo.callout(button, "Left", seconds=60)
    demo.pause(0.05)
    left = demo._capture.elapsed()
    demo._capture.new_page_times.append(left)
    demo.pause(0.01)
    demo.callout(button, "Covered", seconds=60)
    demo.title("Hi", seconds=0.5)
    assert [x.end for x in demo.callouts] == [left, demo.slides[0].start + FADE]


def test_bad_callout_fails_at_the_call():
    demo, button = make_demo(), FakeLocator(900, 500, 120, 80)
    with pytest.raises(CalloutError, match="give it seconds="):
        demo.callout(button, "No end")
    with demo.voiceover("a", pad=0):
        pass
    with pytest.raises(CalloutError, match="give it seconds="):
        demo.callout(button, "The line is over")
    with pytest.raises(CalloutError, match="at most 60"):
        demo.callout(button, "x" * 61, seconds=1)
    for seconds in (0, -2):
        with pytest.raises(CalloutError, match="'Never': seconds must be more than 0"):
            demo.callout(button, "Never", seconds=seconds)
    button.box = None
    with pytest.raises(CalloutError, match="isn't visible"):
        demo.callout(button, "Hidden", seconds=1)
    assert demo.callouts == []


def test_spotlight_and_steps_last_as_a_callout_does():
    demo, button = make_demo(), FakeLocator(900, 500, 120, 80)
    with demo.voiceover("a", pad=0.1):
        before = demo._capture.elapsed()
        demo.spotlight(button)
        demo.steps([button, FakeLocator(1, 2, 30, 40)], steps=[None, 0.5])
        demo.steps([button, button], seconds=0.3)
        assert demo._capture.elapsed() - before < 0.1
    [lit], [both, brief] = demo.spotlights, demo.step_sets
    assert lit.end == both.end == pytest.approx(demo.spoken["a"][0] + 1.1, abs=0.1)
    assert (lit.x, lit.width) == (900, 120) and brief.end - brief.start == pytest.approx(0.3)
    assert [x.x for x in both.elements] == [900, 1] and both.steps == [None, 0.5]
    demo.spotlight(button, seconds=60)
    demo.steps([button, button], seconds=60)
    demo.pause(0.01)
    left = demo._capture.elapsed()
    demo._capture.new_page_times.append(left)
    demo.pause(0.01)
    demo.spotlight(button, seconds=60)
    demo.steps([button, button], seconds=60)
    demo.title("Hi", seconds=0.5)
    covered = demo.slides[0].start + FADE
    assert [x.end for x in demo.spotlights[1:]] == [left, covered]
    assert [x.end for x in demo.step_sets[2:]] == [left, covered]


def test_bad_spotlight_or_steps_fail_at_the_call():
    demo, button = make_demo(), FakeLocator(900, 500, 120, 80)
    for wrong, message in [
            (lambda: demo.spotlight(button), "spotlight is outside a voiceover .* seconds="),
            (lambda: demo.spotlight(FakeLocator(0, 0, 1920, 1080), seconds=1), "nothing to dim"),
            (lambda: demo.steps([button] * 2), "steps is outside a voiceover"),
            (lambda: demo.steps([button], seconds=1), "2 to 6 elements, got 1; use a callout"),
            (lambda: demo.steps([button] * 7, seconds=1), "got 7; a viewer can't keep more"),
            (lambda: demo.steps([button] * 2, seconds=1, steps=[0, 2]), "the set lasts 1.00 s"),
            (lambda: demo.steps([button] * 2, seconds=1, steps=[1, 0]), "put them in order"),
            (lambda: demo.steps([button, FakeLocator(0, 1500, 10, 10)], seconds=1),
             "number 2 of what it points at is off the screen")]:
        with pytest.raises(CalloutError, match=message):
            wrong()
    button.box = None
    with pytest.raises(CalloutError, match="number 1 of .* isn't visible"):
        demo.steps([button, button], seconds=1)
    assert demo.spotlights == demo.step_sets == []
