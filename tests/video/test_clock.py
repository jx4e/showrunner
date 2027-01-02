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
