import subprocess

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright

from showrunner.video.clock import Clock
from showrunner.video.overlays import (CAPTION_CHARS, FADE, Caption, Slide, _place, caption_cues,
                                       render_overlays, split_caption)
from showrunner.video.render import Overlay, View, Zoom, mux


def test_split_caption_keeps_words_and_balances():
    text = "This sentence is a little too long to fit in one caption, so it is split up evenly here."
    chunks = split_caption(text)
    assert " ".join(chunks) == text
    assert len(chunks) == 2 and all(len(c) <= CAPTION_CHARS for c in chunks)
    assert min(map(len, chunks)) > 25
    assert split_caption("Short.") == ["Short."]
    assert split_caption("") == []


def test_caption_cues_cover_the_line():
    cues = caption_cues([("a", "word " * 40), ("unspoken", "x")], {"a": (2.0, 10.0)})
    assert cues[0].start == 2.0 and cues[-1].end == pytest.approx(12.0)
    assert all(x.end == y.start for x, y in zip(cues, cues[1:]))


def frame(video, at, dest):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(at), "-i", str(video),
                    "-frames:v", "1", str(dest)], check=True)
    return Image.open(dest).convert("RGB")


def near(pixel, colour):
    return all(abs(a - b) < 40 for a, b in zip(pixel, colour))


@pytest.fixture
def video(tmp_path):
    """Four seconds: blue, with a red top-left quarter."""
    path = tmp_path / "raw.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=blue:s=3840x2160:r=30:d=4,drawbox=w=1920:h=1080:c=red:t=fill",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


RED, BLUE, GREEN = (255, 0, 0), (0, 0, 255), (0, 255, 0)


def test_zoom_moves_in_and_out_on_time(video, tmp_path):
    out = mux(video, [], tmp_path / "out.mp4", trim_start=1.0, zooms=[
        Zoom(1.5, 0.3, View(0, 0, 960)), Zoom(3.0, 0.3, View())])
    corner = (1900, 1060)
    at = lambda t: frame(out, t, tmp_path / "f.png").getpixel(corner)  # noqa: E731
    assert near(at(0.3), BLUE)
    assert near(at(1.2), RED)
    assert near(at(2.6), BLUE)


def test_overlay_shown_only_in_its_window(video, tmp_path):
    png = tmp_path / "o.png"
    Image.new("RGBA", (400, 100), (*GREEN, 255)).save(png)
    out = mux(video, [], tmp_path / "out.mp4", trim_start=1.0,
              overlays=[Overlay(png, 2.0, 3.0, bottom=50)])
    at = lambda t, y=980: frame(out, t, tmp_path / "f.png").getpixel((960, y))  # noqa: E731
    assert not near(at(0.8), GREEN)
    assert near(at(1.5), GREEN)
    assert not near(at(1.5, 1060), GREEN)
    assert not near(at(2.2), GREEN)


def test_render_overlays_escapes_text_and_holds_closing_card(tmp_path):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        opening, closing, caption = render_overlays(
            browser, tmp_path, [Slide("title", {"heading": "<b>Hi</b> & co"}, 0, 1),
                                Slide("title", {"heading": "Bye"}, 8, 9.95)],
            [Caption("<img> tags", 2, 3)], video_end=10)
        browser.close()
    assert Image.open(opening.path).size == (1920, 1080)
    assert opening.fade_out > 0
    assert closing.end == 10 and closing.fade_out == 0
    assert Image.open(caption.path).getpixel((0, 0))[3] == 0  # transparent rounded corner


def test_app_never_shows_between_back_to_back_slides_or_after_the_last(tmp_path):
    """The app is white, and every slide is dark."""
    raw, end = tmp_path / "raw.mp4", 4.18
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=white:size=1920x1080:rate=30:duration=4.1666", str(raw)], check=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        overlays = render_overlays(browser, tmp_path, [
            Slide("title", {"heading": "One"}, 0.0, 1.0),
            Slide("bullets", {"items": ["Two"]}, 1.002, 2.0),
            Slide("number", {"value": "3", "count": True}, 2.507, end - 0.0001),
        ], [], video_end=end)
        browser.close()
    out = mux(raw, [], tmp_path / "out.mp4", trim_start=0.0095, overlays=overlays)
    light = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(out), "-vf",
                            "scale=1:1:flags=area,format=gray", "-f", "rawvideo", "-"],
                           check=True, capture_output=True).stdout
    shows_app = [i / 30 for i, value in enumerate(light) if value > 70]
    assert shows_app, "there is half a second of app between the last two slides"
    assert min(shows_app) > 1.6 and max(shows_app) < 2.9


@pytest.mark.parametrize("cut,times,steps,fades", [
    ((1, 2), (9, 13), [0, None, 1.5, 3], (0.3, 0.3)),  # before it
    ((9, 11.1), (9, 11.9), [0, None, 0.4, 1.9], (0, 0.3)),  # its start
    ((9, 10.1), (9, 12.9), [0, None, 1.4, 2.9], (0.2, 0.3)),  # part of its fade
    ((11, 12), (10, 13), [0, None, 1, 2], (0.3, 0.3)),  # its middle, where a step is
    ((12.5, 15), (10, 12.5), [0, None, 1.5, None], (0.3, 0)),  # its end: spread that step again
])
def test_a_cut_shortens_a_slide_and_moves_its_steps(cut, times, steps, fades):
    """A fade ends when it would have, as the camera moves behind the slide at that moment."""
    slide, *found = _place(Slide("title", {}, 10, 14, [0, None, 1.5, 3]), Clock((cut,)))
    assert (slide.start, slide.end) == pytest.approx(times)
    assert slide.steps == [x if x is None else pytest.approx(x) for x in steps]
    assert found == pytest.approx(fades)


def test_without_cuts_a_slide_is_as_recorded():
    slide = Slide("title", {}, 10.1, 14.3, [0, None, 9.0])
    assert _place(slide, Clock()) == (slide, FADE, FADE)
