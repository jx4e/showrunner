import subprocess

import pytest
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from showrunner.recording.capture import LAUNCH_ARGS
from showrunner.video.marks import Mark, render_marks
from showrunner.video.render import View, Zoom, mux


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=LAUNCH_ARGS)
        yield b
        b.close()


def frames(video):
    """Every decoded frame."""
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(video), "-f", "rawvideo",
                                   "-pix_fmt", "rgb24", "-"])
    size = 1920 * 1080 * 3
    return [Image.frombytes("RGB", (1920, 1080), raw[i:i + size]) for i in range(0, len(raw), size)]


def bounds(image, more, less):
    """Where there is clearly more of one channel (0 is red) than of another."""
    channels = image.split()
    return ImageChops.subtract(channels[more], channels[less]).point(lambda v: 255 * (v > 110)).getbbox()


def footage(path, seconds, draw="null"):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"color=white:size=3840x2160:rate=30:duration={seconds},{draw}",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_ring_stays_around_its_element_all_through_a_zoom(browser, tmp_path):
    raw = footage(tmp_path / "raw.mp4", 1.6, "drawbox=x=1200:y=800:w=600:h=200:c=0x00ff00:t=fill")
    marks = render_marks(browser, tmp_path, [Mark("ring", 600, 400, 300, 100, 0.3, 1.5)], 0.1, 1.6)
    shown = frames(mux(raw, [], tmp_path / "out.mp4", trim_start=0.1, overlays=marks, zooms=[
        Zoom(0.4, 0.5, View.around(700, 430, 960))]))
    assert [bool(bounds(f, 0, 1)) for f in shown[:8]] == [False] * 6 + [True] * 2  # from 0.2 s
    widths = []
    for f in shown[7:33]:  # before it fades
        ring, element = bounds(f, 0, 1), bounds(f, 1, 0)
        scale = (element[2] - element[0]) / 300
        widths.append(round(scale, 2))
        for outer, inner, side in zip(ring, element, (-1, -1, 1, 1)):
            assert abs(outer - (inner + side * 6 * scale)) <= 2.5
    assert widths[0] == 1 and widths[-1] == 2 and len(set(widths)) > 8  # it was gliding


def test_ring_fades_and_pulse_grows(browser, tmp_path):
    raw = footage(tmp_path / "raw.mp4", 1.5)
    marks = render_marks(browser, tmp_path, [Mark("ring", 600, 400, 300, 100, 0, 1),
                                             Mark("pulse", 1500, 500, 0, 0, 0, 0.45)], 0, 1.5)
    shown = frames(mux(raw, [], tmp_path / "out.mp4", overlays=marks))
    edge = [f.getpixel((750, 396))[1] for f in shown]  # the less green, the more ring
    assert max(edge[:20]) < 90 and edge[20] < edge[24] < edge[28] and min(edge[30:]) > 250
    # its whole area, which is only tinted
    spots = [ImageChops.subtract(*f.crop((1460, 460, 1540, 540)).split()[:2]).point(
        lambda v: 255 * (v > 12)).getbbox() for f in shown]
    sizes = [s[2] - s[0] for s in spots[:9]]
    assert sizes[0] <= 16 and sizes == sorted(sizes) and sizes[-1] > 40
    assert all(s is None for s in spots[14:])


def test_marks_partly_off_screen_are_cut_and_others_left_out(browser, tmp_path):
    raw = footage(tmp_path / "raw.mp4", 1)
    corner, edge = render_marks(browser, tmp_path, [
        Mark("ring", -100, -50, 300, 100, 0, 1), Mark("ring", 1700, 1000, 400, 300, 0, 1),
        Mark("ring", 100, 2000, 300, 100, 0, 1),  # below the page
        Mark("ring", 100, 500, 300, 100, 1, 2),  # after the video
    ], 0, 1)
    f = frames(mux(raw, [], tmp_path / "out.mp4", overlays=[corner, edge]))[5]
    assert bounds(f.crop((0, 0, 960, 540)), 0, 1) == pytest.approx((0, 0, 206, 56), abs=1)
    assert bounds(f.crop((960, 540, 1920, 1080)), 0, 1) == pytest.approx((734, 454, 960, 540), abs=1)
    assert render_marks(browser, tmp_path, [Mark("ring", 9, 9, 9, 9, 0, 1)], 1, 2) == []


def test_clicks_that_look_the_same_are_drawn_once(browser, tmp_path):
    a, b, c = render_marks(browser, tmp_path, [
        Mark("pulse", 300.2, 300.4, 0, 0, 0.1, 0.1 + 0.45), Mark("pulse", 900.4, 99.9, 0, 0, 7.3, 7.3 + 0.45),
        Mark("pulse", 5, 300, 0, 0, 8, 8.45)], 0, 10)  # the last is cut by the edge
    assert a.path == b.path != c.path
    assert (a.on_page, b.on_page) == ((270, 270), (870, 70))
