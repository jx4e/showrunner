import math

import pytest

from showrunner.video.clock import FPS, FRAME, Clock, whole_frames

CLOCK = Clock(((2.0, 5.0), (8.0, 9.0)))


@pytest.mark.parametrize("recorded,in_video", [
    (1.0, 1.0), (2.0, 2.0), (3.7, 2.0), (5.0, 2.0), (6.0, 3.0), (8.5, 5.0), (10.0, 6.0)])
def test_moves_what_follows_a_cut(recorded, in_video):
    assert CLOCK.at(recorded) == pytest.approx(in_video)


@pytest.mark.parametrize("start,end,span", [
    (0, 1, (0, 1)), (6, 7, (3, 4)), (1, 6, (1, 3)),  # before, after, and around a cut
    (1, 3, (1, 2)), (4, 6, (2, 3)),  # loses its end, and its start
    (2.5, 4, None), (2, 5, None), (1.95, 5.03, None),  # gone, or too short to see
    (6, 6.01, (3, 3.01))])  # short, but not because of a cut
def test_says_what_is_left_of_a_span(start, end, span):
    assert CLOCK.span(start, end) == (span and pytest.approx(span))


def test_without_cuts_times_are_exactly_as_recorded():
    for t in (0.1, 1 / 3, 7.000000001):
        assert Clock().at(t) == t and Clock().span(0.1, t) == (0.1, t)


def test_a_cut_may_have_no_end():
    assert Clock(((4.0, math.inf),)).at(9.0) == 4.0


def test_times_a_frame_apart_stay_a_frame_apart():
    for n in range(10):
        a = (n + 0.5) / FPS
        assert whole_frames(a + FRAME) - whole_frames(a) == pytest.approx(FRAME)


def test_a_hold_moves_what_follows_it_and_works_with_cuts():
    clock = Clock(((2.0, 5.0), (8.0, 9.0)), ((1.0, 2.0), (6.0, 0.5)))
    at = {0.9: 0.9, 1.0: 3.0, 2.0: 4.0, 3.7: 4.0, 5.9: 4.9, 6.0: 5.5, 10.0: 8.5}
    assert [clock.at(x) for x in at] == pytest.approx(list(at.values()))
    assert clock.span(0, 1.5) == (0, 3.5)  # goes on for longer
    assert clock.span(2, 5) is None and clock.removed(0, 10) == pytest.approx(1.5)


def test_the_recorded_moment_of_each_frame_of_the_video():
    """Every frame that is kept comes once, in order, and the one that is held again and again."""
    clock = Clock(((2.0, 3.0), (4.0, 4.5)), ((1.0, 0.5), (2.0, 0.2)))  # the second meets a cut
    frames = [round(clock.recorded(n * FRAME) * FPS) for n in range(round(clock.at(6.0) * FPS))]
    assert frames == [*range(30), *[29] * 15, *range(30, 60), *[59] * 6, *range(90, 120),
                      *range(135, 180)]
