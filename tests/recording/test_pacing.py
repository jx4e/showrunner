"""Where time is added and taken out, for footage that moves when each test says so."""
import subprocess

import pytest

from showrunner.recording import pacing
from showrunner.recording.pacing import pace
from showrunner.recording.saved import Line, Recording
from showrunner.video.callouts import Callout, Element, Steps
from showrunner.video.clock import FPS, Clock
from showrunner.video.marks import Mark, Spotlight
from showrunner.video.overlays import Slide
from showrunner.video.render import View, Zoom

ZERO = 1.0  # all the recordings here start at this time on the capture clock


@pytest.fixture
def paced(monkeypatch):
    """Two lines, a from 2 to 6 and b from 7 to 8, in 10 s. Give a a new length."""
    def run(seconds, moving=(), clock=Clock(), key="a", **changes):
        monkeypatch.setattr(pacing, "find_movement", lambda raw, start, end: [
            (a, b) for a, b in moving if b > start and a < end])
        values = dict(raw=None, trim_start=ZERO, end=10.0,
                      lines=[Line("a", "Alpha.", 2.0, 4.0), Line("b", "Beta.", 7.0, 1.0)])
        result = pace(Recording(**{**values, **changes}), {key: (None, seconds)}, clock)
        for a, b in [*result.shortened, *((at, at + x) for at, x in result.clock.holds)]:
            assert (b - a) * FPS == pytest.approx(round((b - a) * FPS))  # whole frames
            assert (a - ZERO) * FPS == pytest.approx(round((a - ZERO) * FPS))
        return result
    return run


def spans(*expected):
    return [pytest.approx(x, abs=0.034) for x in expected]


def test_a_shorter_line_loses_its_pause(paced):
    result = paced(1.5)
    assert result.shortened == spans((3.5, 6.0)) and not result.clock.holds
    assert result.clock.at(7) - result.clock.at(2) == pytest.approx(2.5, abs=0.034)  # 1 s later
    assert [x.duration for x in result.lines] == [1.5, 1.0]


@pytest.mark.parametrize("changes", [
    dict(moving=[(4.0, 4.5)]),
    dict(zooms=[Zoom(4.0, 0.5, View(0, 0, 960))]),
    dict(marks=[Mark("ring", 0, 0, 10, 10, 4.0, 4.5)]),
    dict(slides=[Slide("title", {}, 4.0, 4.5)]),  # it isn't what the line is spoken over
])
def test_a_movement_in_the_pause_is_kept(paced, changes):
    assert paced(1.5, **changes).shortened == spans((3.5, 3.9), (4.6, 6.0))


def test_a_callout_in_the_pause_can_still_be_read(paced):
    callout = Callout("One click", 0, 0, 10, 10, 4.0, 6.25)
    assert paced(1.5, callouts=[callout]).shortened == spans((3.5, 3.9), (5.1, 6.0))


def test_a_spotlight_in_the_pause_can_still_be_seen_and_fades_whole(paced):
    lit = Spotlight(0, 0, 10, 10, 4.0, 5.6)
    assert paced(1.5, spotlights=[lit]).shortened == spans((3.5, 3.9), (5.1, 5.2), (5.7, 6.0))


def test_steps_in_the_pause_leave_a_second_for_each_marker(paced):
    marked = [Element(0, 0, 10, 10)] * 2
    assert paced(1.5, steps=[Steps(marked, 3.0, 6.25)]).shortened == spans((5.1, 6.0))
    timed = Steps(marked, 1.5, 6.25, [None, 2.9])  # the second appears at 4.4
    assert paced(1.5, steps=[timed]).shortened == spans((3.6, 4.3), (5.5, 6.0))


def test_a_pause_in_which_something_always_moves_is_kept(paced):
    assert not paced(1.5, moving=[(x / 10, x / 10 + 0.03) for x in range(20, 70)]).clock.cuts


def test_a_slide_gets_as_short_as_its_line_whatever_is_behind_it(paced):
    slide = Slide("bullets", {}, 1.99, 6.26)
    result = paced(1.5, moving=[(4.0, 5.0)], slides=[slide])
    assert result.shortened == spans((3.5, 5.86))  # it still fades out
    timed = Slide("bullets", {}, 1.99, 6.26, [None, 3.0])  # so it is seen for a second
    assert paced(1.5, slides=[timed]).shortened == spans((3.5, 4.89))


def test_a_longer_line_uses_the_quiet_time_after_it_first(paced):
    for seconds in (4.5, 4.75):  # b starts a second later, and a quarter of that is left
        assert paced(seconds).clock == Clock()
    result = paced(5.5)
    assert result.clock.holds == ((pytest.approx(6.9, abs=0.034), pytest.approx(23 / 30)),)
    assert result.clock.at(7) - (2 + 5.5) == pytest.approx(0.25, abs=0.034)


def test_quiet_time_that_was_cut_cannot_be_used(paced):
    clock = Clock(((6.1, 7.0),))
    result = paced(5.0, clock=clock)
    ((at, seconds),) = result.clock.holds
    assert at <= 6.1 + 1e-6 and seconds == pytest.approx(1.0, abs=0.034)
    assert result.clock.cuts == clock.cuts


@pytest.mark.parametrize("changes", [
    dict(lines=[Line("a", "Alpha.", 2.0, 2.0), Line("b", "Beta.", 5.0, 1.0),
                Line("c", "Gamma.", 9.5, 0.5)]),
    dict(lines=[Line("a", "Alpha.", 2.0, 2.0), Line("c", "Gamma.", 9.5, 0.5)],
         slides=[Slide("title", {}, 5.0, 6.0)]),
])
def test_a_line_or_slide_that_is_cut_out_is_not_what_comes_next(paced, changes):
    clock = Clock(((4.9, 6.1),))
    result = paced(6.0, clock=clock, **changes)  # c starts 6.3 s after a, without the cut
    assert result.clock == clock and not result.warnings
    result = paced(7.0, clock=clock, **changes)
    ((at, _),) = result.clock.holds
    assert at > 9 and result.held == {"a": result.clock.holds[0]}


@pytest.mark.parametrize("changes,at", [
    (dict(moving=[(6.5, 7.0)]), 6.4),
    (dict(zooms=[Zoom(6.3, 0.7, View(0, 0, 960))]), 6.2),
    (dict(marks=[Mark("pulse", 9, 9, 0, 0, 6.5, 6.95)]), 6.4),
    (dict(slides=[Slide("title", {}, 6.5, 6.9)]), 6.4),  # before the next slide, not on it
])
def test_the_held_frame_is_the_last_one_that_is_still(paced, changes, at):
    result = paced(6.5, **changes)
    assert result.clock.holds[0][0] == pytest.approx(at, abs=0.034)
    assert not result.warnings


def test_a_hold_on_a_slide_makes_it_longer_before_it_fades(paced):
    result = paced(9.0, slides=[Slide("title", {}, 1.99, 6.26)])
    assert 5 < result.clock.holds[0][0] <= 6.26 - 0.4 + 0.001
    assert not result.warnings  # a slide is meant to be read, and is drawn again


def test_warns_when_a_hold_would_look_frozen(paced):
    assert not paced(4.75 + 2.9).warnings
    (warning,) = paced(4.75 + 3.2).warnings
    assert "'a'" in warning and "3.2 s" in warning and "record again" in warning
    always = [(x / 30, (x + 1) / 30) for x in range(300)]
    assert not paced(4.75 + 0.4, moving=always).warnings
    (warning,) = paced(4.75 + 1, moving=always).warnings
    assert "Something is moving there" in warning


def test_when_all_moves_the_held_frame_is_at_least_not_in_a_glide(paced):
    always = [(x / 30, (x + 1) / 30) for x in range(300)]
    result = paced(6.5, moving=always, zooms=[Zoom(6.3, 0.7, View(0, 0, 960))])
    assert result.clock.holds[0][0] == pytest.approx(6.2, abs=0.034)


def test_the_last_line_can_go_on_past_the_end(paced):
    result = paced(5.0, key="b", end=8.25)
    assert result.clock.at(8.25) >= 7 + 5.0 + 0.24


def test_a_line_that_is_cut_out_stays_out(paced):
    result = paced(9.0, clock=Clock(((2.0, 6.0),)))
    assert result.lines[0].duration == 4.0 and not result.clock.holds


@pytest.mark.parametrize("blinking", ["", ",drawbox=x=100:y=100:w=2:h=40:color=black:t=fill:"
                                      "enable='lt(mod(t,1),0.5)'"])
def test_a_faint_slow_fade_is_neither_cut_nor_held(tmp_path, blinking):
    """A light gray dialog fades in on a white page from 4 to 6 s, in steps too small to see."""
    raw = tmp_path / "raw.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=white:s=1920x1080:r=30:d=9", "-filter_complex",
                    "color=0xdddddd:s=800x500:r=30:d=9,format=yuva420p,"
                    f"fade=in:st=4:d=2:alpha=1[x];[0][x]overlay=500:300{blinking}", "-pix_fmt",
                    "yuv420p", str(raw)], check=True)

    def give(seconds, length, end):
        line = Line("a", "Alpha.", 1.0, length)
        return pace(Recording(raw, 0.0, end, [line], [], [], False, "flat"),
                    {"a": (None, seconds)}, Clock())

    nearly = 0.1  # seconds at each end, in which it is at most 2 of 255 levels from still
    shortened = give(1.0, 7.5, 8.9).shortened
    assert shortened == spans((2.0, 4.0), (6.0, 8.5))
    assert all(b <= 4 + nearly or a >= 6 - nearly for a, b in shortened)
    ((at, _),) = give(6.0, 4.0, 5.5).clock.holds  # the video ends while it fades
    assert at <= 4 + nearly
