import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright

from showrunner.recording.capture import LAUNCH_ARGS
from showrunner.themes.theme import Theme
from showrunner.video.animation import stopped_page
from showrunner.video import render
from showrunner.video.overlays import draw_overlay
from showrunner.video.render import Overlay, mux

GREEN, BLUE, CLEAR = (0, 255, 0, 255), (0, 0, 255, 255), (0, 0, 0, 0)
# a green square that crosses 1000px in a second, and stays there
SLIDE = """<style>@keyframes slide { to { transform: translateX(1000px) } }
.box { position: absolute; top: 0; left: 0; width: 100px; height: 100px; background: #0f0 }
</style><div class=box style="animation: slide 1s linear both"></div>"""


@pytest.fixture
def draw(tmp_path):
    """Draw a body with its own browser, launched as it is for a recording."""
    def draw(body, seconds, name="o", **kwargs):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=LAUNCH_ARGS)
            page = stopped_page(browser.new_context())
            overlay = draw_overlay(page, tmp_path, name, Theme(), body, 0, seconds, **kwargs)
            browser.close()
        return overlay
    return draw


def frames(path, folder):
    folder.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-pix_fmt", "rgba",
                    str(folder / "%04d.png")], check=True)
    return [Image.open(p) for p in sorted(folder.iterdir())]


def left_edge(image, y=50):
    """x of the first pixel in row `y` that isn't clear."""
    return image.crop((0, y, image.width, y + 1)).getchannel("A").getbbox()[0]


def test_each_frame_shows_its_own_moment_and_the_last_is_held(draw, tmp_path):
    overlay = draw(SLIDE, 20)
    assert overlay.animated
    shots = frames(overlay.path, tmp_path / "f")
    assert [round(left_edge(f), -1) for f in shots[::6]] == [0, 200, 400, 600, 800, 1000]
    assert len(shots) == 31  # nothing moves for the other 19 s, so it isn't drawn
    assert shots[0].size == (1920, 1080)
    assert shots[15].getpixel((550, 50)) == GREEN and shots[15].getpixel((50, 50)) == CLEAR


def test_drawing_twice_gives_the_same_frames(draw):
    body = SLIDE + """<style>@keyframes turn { to { rotate: 1turn; opacity: .2 } }</style>
        <div class=card style="background: linear-gradient(90deg, #123a, #fed8)">
        <h1 style="animation: turn 1s ease-in-out infinite">Hello there</h1></div>"""

    def digest(name):
        return subprocess.run(["ffmpeg", "-v", "error", "-i", str(draw(body, 1, name).path),
                               "-f", "framemd5", "-"], check=True, capture_output=True).stdout

    first = digest("a")
    assert first == digest("b")
    hashes = [line.split(b",")[-1] for line in first.splitlines() if not line.startswith(b"#")]
    assert len(set(hashes)) == 30


def test_pseudo_elements_delays_and_pauses(draw, tmp_path):
    overlay = draw("""<style>@keyframes show { from, to { background: #0f0 } }
        div { position: absolute; top: 0; width: 100px; height: 100px; animation: show .2s .2s }
        div::before { content: ""; position: absolute; left: 500px; width: 100px; height: 100px;
                      animation: show .2s 1s }</style><div></div>""", 3)
    shots = frames(overlay.path, tmp_path / "f")
    on = lambda x: [f.getpixel((x, 50)) == GREEN for f in shots]  # noqa: E731
    assert on(50) == [6 <= i < 12 for i in range(len(shots))]
    assert on(550) == [30 <= i < 36 for i in range(len(shots))]
    assert len(shots) == 37  # the last shows neither


def test_an_animation_starts_when_its_element_is_first_displayed(draw, tmp_path):
    overlay = draw(SLIDE.replace("<div", """<style>@keyframes reveal { from { display: none } }
        section { animation: reveal .5s step-end }</style><section><div""") + "</section>", 3)
    shots = frames(overlay.path, tmp_path / "f")
    assert shots[14].getbbox() is None
    assert left_edge(shots[15]) == 0 and round(left_edge(shots[30]), -1) == 500


def test_web_animations_and_endless_ones(draw, tmp_path):
    overlay = draw(SLIDE.split("<div")[0] + """<div class=box></div><script>
        document.querySelector('.box').animate([{ left: 0 }, { left: '1000px' }],
                                               { duration: 1000, iterations: Infinity });
        </script>""", 2)
    shots = frames(overlay.path, tmp_path / "f")
    assert len(shots) == 60
    assert round(left_edge(shots[15]), -1) == round(left_edge(shots[45]), -1) == 500


def test_moves_out_of_its_box_and_ends_where_a_still_would_be(draw, tmp_path):
    body = """<style>@keyframes drop { from { transform: translateY(-500px) } }</style>
        <div id=o style="width: 200px; height: 100px; background: #0f0; %s"></div>"""
    still, moving = draw(body % "", 1, "still", bottom=30), draw(
        body % "animation: drop .5s linear", 1, "moving", bottom=30)
    assert not still.animated and still.path.suffix == ".png"
    assert Image.open(still.path).size == (200, 100) and still.bottom == 30
    shots = frames(moving.path, tmp_path / "f")
    x, y = (1920 - 200) // 2, 1080 - 30 - 100  # where mux puts the still one
    assert shots[0].getbbox() == (x, y - 500, x + 200, y - 400)
    assert shots[-1].getbbox() == (x, y, x + 200, y + 100) and moving.bottom == 0


def test_an_opaque_start_does_not_lose_later_transparency(draw, tmp_path):
    overlay = draw("""<style>@keyframes leave { to { opacity: 0 } }</style><div style="position:
        fixed; inset: 0; background: #0f0; animation: leave 1s linear both"></div>""", 1.1)
    shots = frames(overlay.path, tmp_path / "f")
    alpha = [shots[i].getpixel((960, 540))[3] for i in (0, 15, 30)]
    assert alpha == [255, pytest.approx(128, abs=2), 0]


def test_still_page_is_one_image(draw):
    overlay = draw("<p style='transition: all 1s'>Hi</p>", 5)
    assert not overlay.animated
    assert Image.open(overlay.path).size == (1920, 1080)
    assert Image.open(overlay.path).getpixel((1900, 1000)) == CLEAR


def test_one_page_can_draw_several(tmp_path):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=LAUNCH_ARGS)
        page = stopped_page(browser.new_context())
        a, still, b = [draw_overlay(page, tmp_path, name, Theme(), body, 0, 1) for name, body in
                       (("a", SLIDE), ("still", "<p>Hi</p>"), ("b", SLIDE))]
        browser.close()
    assert not still.animated
    a, b = frames(a.path, tmp_path / "fa"), frames(b.path, tmp_path / "fb")
    assert [f.tobytes() for f in a] == [f.tobytes() for f in b]


def test_mux_plays_it_on_time_over_the_video(draw, tmp_path):
    raw = tmp_path / "raw.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=blue:s=1920x1080:r=30:d=6", "-pix_fmt", "yuv420p", str(raw)], check=True)
    body = SLIDE.replace("#0f0", "rgba(0, 255, 0, .5)").replace("slide 1s", "slide 1s .5s")
    clip = draw(body, 3).path

    def video(name, start, end):
        out = mux(raw, [], tmp_path / f"{name}.mp4", trim_start=1.0,
                  overlays=[Overlay(clip, start, end, animated=True)])
        info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                               "-of", "json", str(out)], check=True, capture_output=True).stdout
        assert float(json.loads(info)["format"]["duration"]) == pytest.approx(5, abs=0.1)
        return frames(out, tmp_path / name)

    def box(frame):
        """x of the square, or None; checks that the video shows through it and around it."""
        green = [x for x in range(0, 1920, 10) if frame.getpixel((x, 50))[1] > 60]
        if not green:
            return None
        r, g, b, _ = frame.getpixel((green[0] + 50, 50))
        assert r < 40 and 90 < g < 160 and 90 < b < 160
        assert all(abs(x - y) < 40 for x, y in zip(frame.getpixel((1900, 1000)), BLUE))
        return green[0]

    shots = video("later", 2.0, 5.0)  # from 1 s to 4 s of the finished video
    assert box(shots[28]) is None and box(shots[31]) == 0
    assert box(shots[60]) == pytest.approx(500, abs=40)
    assert box(shots[80]) == box(shots[118]) == pytest.approx(1000, abs=10)  # held
    assert box(shots[121]) is None

    shots = video("cut", 0.0, 3.0)  # its first second is trimmed off
    assert box(shots[0]) == pytest.approx(500, abs=40)
    assert box(shots[58]) == pytest.approx(1000, abs=10)
    assert box(shots[61]) is None

    shots = video("cut_late", -1.5, 3.0)  # opens after the movement, and the clip, have ended
    assert box(shots[0]) == box(shots[58]) == pytest.approx(1000, abs=10)


def test_mux_reads_each_animation_with_one_thread(tmp_path, monkeypatch):
    """With ffmpeg's default of many, 60 animated captions took 7 GB of memory."""
    commands = []

    def run(cmd, **kwargs):
        commands.append(cmd)
        Path(cmd[-1]).touch()

    monkeypatch.setattr(render.subprocess, "run", run)
    clips = [tmp_path / "a.mkv", tmp_path / "b.mkv"]
    mux(tmp_path / "raw.mp4", [], tmp_path / "out.mp4",
        overlays=[Overlay(clip, 0, 1, animated=True) for clip in clips])
    [cmd] = commands
    for clip in clips:
        at = cmd.index(str(clip))
        assert cmd[at - 3:at] == ["-threads", "1", "-i"]
