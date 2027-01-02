"""Spotlights as they are in finished videos: what is dimmed, and when."""
import subprocess

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright

from showrunner.recording.capture import LAUNCH_ARGS
from showrunner.recording.saved import Recording
from showrunner.themes.theme import Theme
from showrunner.video.callouts import Element, Steps
from showrunner.video.clock import FPS, Clock
from showrunner.video.compose import compose, take_turns
from showrunner.video.marks import Mark, Spotlight
from showrunner.video.overlays import Slide
from showrunner.video.render import View, Zoom

BOX = (600, 400, 300, 100)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=LAUNCH_ARGS)
        yield b
        b.close()


@pytest.fixture
def frames(browser, tmp_path):
    """Every frame of 3 s of white with these things on it."""
    def frames(clock=Clock(), theme=Theme(), **things):
        raw = tmp_path / "raw.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                        "color=white:size=3840x2160:rate=30:duration=3", "-pix_fmt", "yuv420p",
                        str(raw)], check=True)
        recording = Recording(raw, 0.0, 3.0, [], **things)
        out = compose(browser, tmp_path, recording, theme, tmp_path / "out.mp4", clock)
        data = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(out), "-f", "rawvideo",
                                        "-pix_fmt", "rgb24", "-"])
        size = 1920 * 1080 * 3
        return [Image.frombytes("RGB", (1920, 1080), data[i:i + size])
                for i in range(0, len(data), size)]
    return frames


def light(frame, x, y):
    return frame.getpixel((x, y))[1]


def test_dims_all_but_the_element_through_a_zoom_a_cut_and_a_hold(frames):
    """The cut goes through the glide, and a frame is held right after it."""
    clock = Clock(((1.2, 1.4),), ((1.8, 0.5),))
    shown = frames(clock, spotlights=[Spotlight(*BOX, 0.5, 2.5)],
                   zooms=[Zoom(1.0, 0.7, View.around(750, 450, 960))])
    assert light(shown[14], 5, 5) > 245 and light(shown[-3], 5, 5) > 245
    fading = [light(shown[n], 5, 5) for n in range(15, 25)]
    assert fading == sorted(fading, reverse=True) and fading[0] > 200 and fading[-1] < 110
    for shown_at, scale, left, top in ((shown[28], 1, 600, 400), (shown[60], 2, 660, 440)):
        right, bottom = left + 300 * scale, top + 100 * scale
        for x, y in ((left + 2, top + 2), (right - 2, bottom - 2)):
            assert light(shown_at, x, y) > 245
        for x, y in ((left - 18 * scale, top), (left, top - 18 * scale),
                     (right + 18 * scale, bottom), (right, bottom + 18 * scale), (5, 5),
                     (1915, 1075)):
            assert light(shown_at, x, y) < 110


@pytest.mark.parametrize("x,y", [(0, 0), (1820, 0), (0, 1040), (1820, 1040)])
def test_an_element_in_a_corner_of_the_page_is_lit(frames, x, y):
    shown = frames(spotlights=[Spotlight(x, y, 100, 40, 0, 3)])[45]
    assert light(shown, x + 50, y + 20) > 245 and light(shown, 960, 540) < 110
    for edge in ((0, 540), (1919, 540), (960, 0), (960, 1079)):
        assert light(shown, *edge) < 110


def test_the_next_spotlight_takes_over_without_dimming_twice(frames):
    first, second = Spotlight(*BOX, 0.2, 2.8), Spotlight(1400, 800, 200, 80, 1.5, 2.8)
    shown = frames(spotlights=[first, second])
    assert light(shown[40], 750, 450) > 245 and light(shown[60], 750, 450) < 110
    assert light(shown[60], 1500, 840) > 245
    between = [light(shown[n], 5, 5) for n in range(20, 75)]
    assert max(between) < 130 and min(between) > 80  # never bright, nor dimmed twice over
    assert take_turns([first], 0.3, Clock()) == [first]  # all of its time, if that one is removed


def test_what_a_cut_leaves_too_little_of_is_not_shown():
    lit = Spotlight(*BOX, 1, 2)
    assert take_turns([lit], 0.3, Clock(((0.5, 1.95),))) == []
    assert take_turns([lit], 0.3, Clock(((0.5, 1.5),))) == [lit]


@pytest.mark.parametrize("make", [lambda *times: Spotlight(*BOX, *times),
                                  lambda *times: Steps([Element(*BOX)] * 2, *times)])
def test_one_that_is_cut_out_does_not_end_the_one_before_it(make):
    first, second = make(0.5, 9.5), make(3, 5)
    assert take_turns([first, second], 0, Clock(((2.9, 5.1),))) == [first]
    assert take_turns([first, second], 0, Clock(((2.9, 4),))) == [make(0.5, 3), second]


def test_a_ring_is_not_dimmed_and_a_slide_covers_the_spotlight(frames, tmp_path):
    (tmp_path / "theme.css").write_text(
        ":root { --ring-color: #f00; } .ring { box-shadow: none; }"
        ".card, .card * { background: #fff; color: #fff; }")
    shown = frames(theme=Theme("plain", tmp_path / "theme.css"),
                   marks=[Mark("ring", 1200, 800, 100, 100, 0.5, 1.4)],
                   spotlights=[Spotlight(*BOX, 0, 2.3)],
                   slides=[Slide("title", {"heading": "Hi", "subtitle": ""}, 2, 3)])
    assert shown[25].getpixel((1196, 850))[0] > 240 and light(shown[25], 1196, 850) < 40
    assert light(shown[25], 1250, 850) < 110  # inside the ring is dimmed like the rest
    assert all(light(x, 5, 5) > 245 for x in shown[70:])
