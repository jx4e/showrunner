"""Cuts as they are in the finished mp4: every number here is read from its frames and sound."""
import array
import json
import subprocess
from dataclasses import replace

import pytest
from PIL import Image, ImageChops, ImageStat

from showrunner import cli, paths
from showrunner.recording import saved
from showrunner.recording.saved import Line, Recording
from showrunner.video.clock import FPS, FRAME
from showrunner.video.marks import Mark
from showrunner.video.overlays import Slide
from showrunner.video.render import View, Zoom

BITS = 9  # the footage shows the number of each frame in binary, as a row of white squares
SECONDS = 15
TRIM = 0.51


@pytest.fixture(scope="module")
def footage(tmp_path_factory):
    path = tmp_path_factory.mktemp("footage") / "numbered.mp4"
    squares = "+".join(f"255*mod(floor(N/{2 ** i}),2)*between(X,{i * 20},{i * 20 + 19})"
                       for i in range(BITS))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    f"color=black:s=192x108:r={FPS}:d={SECONDS}", "-vf",
                    f"format=gray,geq=lum='({squares})*lt(Y,20)',"
                    "scale=1920:1080:flags=neighbor,format=yuv420p", "-crf", "10", str(path)],
                   check=True)
    return path


@pytest.fixture
def render(tmp_path, monkeypatch):
    """Render a real recording with these cuts, and return the mp4."""
    for name in ("DEMOS_DIR", "THEMES_DIR", "MEDIA_DIR"):
        monkeypatch.setattr(paths, name, tmp_path / name)
    theme = paths.THEMES_DIR / "flat"
    theme.mkdir(parents=True)
    (theme / "theme.css").write_text(
        ".caption { background: #0f0; color: #0f0; }"
        ".card, .card * { background: #00f; color: #00f; }"
        ".card.number, .card.number * { background: #f00; color: #f00; }")
    paths.DEMOS_DIR.mkdir()
    out_dir = paths.MEDIA_DIR / "demos" / "shown"

    def build(raw, *cuts, **recorded):
        copy = tmp_path / "raw.mp4"
        copy.write_bytes(raw.read_bytes())
        values = dict(raw=copy, trim_start=TRIM, end=14.6, lines=[], theme="flat")
        kept = saved.save(Recording(**{**values, **recorded}), out_dir / "recording")
        before = {p.name: p.read_bytes() for p in (out_dir / "recording").iterdir()}
        (paths.DEMOS_DIR / "shown.edits.json").write_text(
            json.dumps({"cuts": [{"from": a, "to": b} for a, b in cuts]}))
        assert cli.main(["render", "shown"]) == 0
        assert {p.name: p.read_bytes() for p in kept.raw.parent.iterdir()} == before
        return out_dir / "shown.mp4"

    return build


def decode(video):
    """Every frame, a tenth of its size."""
    data = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-fps_mode", "passthrough",
                           "-vf", "scale=192x108:flags=area", "-f", "rawvideo", "-pix_fmt",
                           "rgb24", "-"], check=True, capture_output=True).stdout
    size = 192 * 108 * 3
    return [Image.frombytes("RGB", (192, 108), data[i:i + size])
            for i in range(0, len(data), size)]


def level(frame, box, color):
    """How much red, green or blue (0, 1 or 2) there is in part of a frame, up to 1."""
    return ImageStat.Stat(frame.crop(box)).mean[color] / 255


def number(frame):
    """Which frame of the recording this is."""
    return sum((frame.getpixel((i * 20 + 10, 10))[0] > 128) * 2 ** i for i in range(BITS))


def difference(a, b):
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def sounds(video):
    """When each sound starts."""
    rate, found, last = 44100, [], -44100
    data = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar",
                           str(rate), "-f", "s16le", "-"], check=True, capture_output=True).stdout
    for i, sample in enumerate(array.array("h", data)):
        if abs(sample) > 1000:
            if i - last > rate * 0.15:
                found.append(i / rate)
            last = i
    return found


def tone(tmp_path, seconds):
    path = tmp_path / f"{seconds}.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"sine=frequency=440:duration={seconds},volume=6", str(path)], check=True)
    return path


def check_in_step(video, lines):
    """Each line's caption and its moment of the footage are there when its sound starts."""
    frames = decode(video)
    shown = [number(x) for x in frames]
    green = [False, *(level(x, (90, 92, 102, 104), 1) > 0.5 for x in frames)]
    captions = [i / FPS for i in range(len(frames)) if green[i + 1] and not green[i]]
    heard = sounds(video)
    assert len(heard) == len(captions) == len(lines)
    for at, caption, line in zip(heard, captions, lines):
        assert shown[round(at * FPS)] / FPS == pytest.approx(line.start, abs=FRAME + 0.002)
        assert caption == pytest.approx(at, abs=FRAME + 0.002)
    return shown


CUTS = [(0, 1.013), (2.271, 3.402), (5.009, 6.618), (7.9, 7.95), (9.111, 10.77), (13.0, 14.08)]


def test_sound_captions_and_picture_stay_in_step_after_several_cuts(footage, render, tmp_path):
    audio, starts = tone(tmp_path, 0.5), [2.2, 4.43, 7.604, 9.061, 11.9]
    lines = [Line(f"line{i}", "Hello.", at, 0.5, audio) for i, at in enumerate(starts)]
    video = render(footage, *CUTS, lines=lines)
    shown = check_in_step(video, lines)
    # what is left is all there, once and in order, and nothing else is
    jumps = [(a, b) for a, b in zip(shown, shown[1:]) if b != a + 1]
    assert len(jumps) == 4  # and none for the cuts at the start and end
    edges = [(shown[0], CUTS[0][1]), (shown[-1] + 1, CUTS[-1][0]),
             *((a + 1, cut[0]) for (a, _), cut in zip(jumps, CUTS[1:])),
             *((b, cut[1]) for (_, b), cut in zip(jumps, CUTS[1:]))]
    for n, at in edges:
        assert n / FPS - TRIM == pytest.approx(at, abs=FRAME + 0.002)


def test_many_cuts_do_not_add_up_to_a_drift(footage, render, tmp_path):
    """Each is a little over a number of whole frames, so 12 of them make about 5 frames."""
    cuts = [((n + 0.05) / FPS, (n + 15.45) / FPS) for n in range(5, 365, 30)]
    lines = [Line("end", "Hello.", 405.85 / FPS, 0.5, tone(tmp_path, 0.5))]
    shown = check_in_step(render(footage, *cuts, lines=lines), lines)
    assert sum(b != a + 1 for a, b in zip(shown[1:], shown[2:])) == len(cuts)


def test_removing_a_cut_brings_the_section_back(footage, render, tmp_path):
    lines = [Line("a", "Hello.", 3.0, 0.5, tone(tmp_path, 0.5))]

    def content(*cuts):
        return subprocess.check_output(["ffmpeg", "-v", "error", "-i",
                                        str(render(footage, *cuts, lines=lines)),
                                        "-f", "framemd5", "-"])

    before = content()
    assert content((0, 1)) != before
    assert content() == before


def test_the_camera_is_where_it_would_have_been(render, tmp_path):
    raw = tmp_path / "still.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=s=1920x1080:r=30:d=10", "-vf", "trim=end_frame=1,loop=299:1,"
                    "setpts=N/30/TB", str(raw)], check=True)
    zooms = [Zoom(2.0, 1.0, View(0, 0, 960)), Zoom(4.0, 0.7, View(960, 540, 960)),
             Zoom(6.0, 1.0, View(480, 0, 800)), Zoom(8.0, 0.5, View())]
    recorded = dict(trim_start=0.5, end=10.0, zooms=zooms)
    whole = decode(render(raw, **recorded))
    # part of a glide, a whole zoom, the start of a glide, and its end
    cuts = [(1.8, 2.1), (3.4, 4.5), (5.3, 5.8), (6.2, 7.2)]
    cut = decode(render(raw, *cuts, **recorded))
    left = [n for n in range(len(whole)) if not any(a <= n / FPS + 1e-6 < b for a, b in cuts)]
    assert len(cut) == len(left)
    assert max(difference(x, whole[n]) for x, n in zip(cut, left)) < 3
    assert max(difference(a, b) for a, b in zip(cut, whole)) > 20  # the cuts do matter


def test_rings_and_pulses_are_cut_with_the_page_under_them(footage, render):
    """Times here are the video's without cuts, as in the edits file."""
    marks = [Mark("ring", 600, 400, 300, 200, 2.0, 4.0), Mark("pulse", 500, 700, 0, 0, 5.0, 5.6),
             Mark("ring", 300, 500, 200, 100, 6.0, 7.5), Mark("pulse", 900, 600, 0, 0, 9.0, 9.6)]
    recorded = dict(end=11.0, zooms=[Zoom(3.5, 1.0, View(200, 200, 1200))])
    # the middle of a ring, a whole pulse, the start of a ring, and nothing but what comes before
    cuts = [(2.5, 3.0), (4.9, 5.7), (5.9, 6.4), (8.0, 8.7)]
    on_capture_clock = [replace(m, start=m.start + TRIM, end=m.end + TRIM) for m in marks]
    drawn = decode(render(footage, *cuts, marks=on_capture_clock, **recorded))
    plain = decode(render(footage, *cuts, **recorded))
    times = [n / FPS for n in range(SECONDS * FPS)
             if not any(a <= n / FPS + 1e-6 < b for a, b in cuts)]

    seen = {t: max(high for _, high in ImageChops.difference(a, b).getextrema())
            for t, a, b in zip(times, drawn, plain)}
    for mark, kept in zip(marks, (True, False, True, True)):
        bright = mark.end - 0.35 if mark.kind == "ring" else mark.start + 0.25
        during = [seen[t] for t in seen if mark.start + 0.1 < t < bright]
        assert bool(during) == kept and min(during, default=255) > 25
    bare = [seen[t] for t in seen if not any(m.start - 0.07 < t < m.end + 0.07 for m in marks)]
    assert len(bare) > 60 and max(bare) < 12


def test_a_slide_gets_shorter_and_the_app_never_flashes(footage, render, tmp_path):
    def slide(start, end):
        return Slide("title", {"heading": "Hi", "subtitle": ""}, start, end)

    slides = [slide(TRIM + 2, TRIM + 4), slide(TRIM + 6, TRIM + 8), slide(TRIM + 9, TRIM + 10),
              slide(TRIM + 11, TRIM + 13)]
    # the first loses its start, the second its end, the third is gone, and the last now closes
    video = render(footage, (1, 3), (7, 8.5), (8.8, 10.2), (12, 14.08), slides=slides)
    shown = [level(x, (20, 60, 60, 80), 2) for x in decode(video)]
    at = lambda t: shown[round(t * FPS)]  # noqa: E731
    assert at(0.9) < 0.1 and shown[round(1 * FPS) + 1] > 0.9  # straight to the slide
    assert at(1.5) > 0.9 and at(2.2) < 0.1 and 0.1 < at(1.85) < 0.9  # but it still fades out
    assert 0.1 < at(4.15) < 0.9 and shown[round(5 * FPS) - 2] > 0.9 and at(5.1) < 0.1
    assert max(shown[round(5.1 * FPS):round(6.05 * FPS)]) < 0.1
    assert shown[-1] > 0.9 and len(shown) == pytest.approx(7.1 * FPS, abs=1)


@pytest.mark.parametrize("cut,gone", [
    ((4.2, 6), 4.2),  # the second goes as soon as it has faded in
    ((4, 5.5), 4.2),  # it has no fade in, and is already fading out after 0.2 s
    ((4.1, 5.8), 4.1),  # part of each fade is left, and nothing between them
])
def test_a_slide_does_not_show_again_after_the_little_left_of_the_next(footage, render, cut, gone):
    first = Slide("title", {"heading": "Hi", "subtitle": ""}, TRIM + 2, TRIM + 4)
    second = Slide("number", {"value": "9", "label": ""}, TRIM + 4, TRIM + 6)
    frames = decode(render(footage, cut, slides=[first, second]))
    blue, red = ([level(x, (20, 60, 60, 80), color) for x in frames] for color in (2, 0))
    start, end = round(3.9 * FPS), round(gone * FPS)
    assert blue[start] > 0.9 and max(red[start:end + 2]) > 0.5
    assert all(b <= a + 0.05 for a, b in zip(blue[start:], blue[start + 1:]))
    assert max(blue[end + 1:]) < 0.1
    assert min(a + b for a, b in zip(blue[start:end - 1], red[start:end - 1])) > 0.9
