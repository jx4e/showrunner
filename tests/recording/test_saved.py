import json
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from showrunner import cli, paths
from showrunner.recording import runner, saved, voiceover
from showrunner.recording.capture import LAUNCH_ARGS
from showrunner.recording.saved import Line, Recording, RecordingError
from showrunner.themes.theme import Theme
from showrunner.video.compose import compose
from showrunner.video.callouts import Callout, Element, Steps
from showrunner.video.marks import Mark, Spotlight
from showrunner.video.overlays import Slide
from showrunner.video.render import View, Zoom


def make(tmp_path, content=b"video", **changes):
    raw, audio = tmp_path / "work.mp4", tmp_path / "cached.mp3"
    raw.write_bytes(content)
    audio.write_bytes(b"audio")
    values = dict(raw=raw, trim_start=0.5, end=9.0, colors=("red", "blue"), theme="acme",
                  lines=[Line("a", "Café “one”", 1.0, 2.0, audio), Line("b", "Two", 3.0, 1.0)],
                  slides=[Slide("title", {"heading": "Hi", "subtitle": "there"}, 0.5, 1.0)], zooms=[Zoom(1.0, 0.7, View(1, 2, 960))],
                  marks=[Mark("ring", 1.5, 2, 30, 40, 1.0, 2.5)],
                  callouts=[Callout("One “click”", 1.5, 2, 30, 40, 1.0, 2.5)],
                  spotlights=[Spotlight(1, 2.5, 30, 40, 1.0, 2.5)],
                  steps=[Steps([Element(1, 2, 3, 4.5), Element(5, 6, 7, 8)], 1.0, 2.5, [None, 1])],
                  script=tmp_path / "demo.py")
    return Recording(**{**values, **changes})


def test_round_trip_is_self_contained(tmp_path):
    recording, folder = make(tmp_path), tmp_path / "out" / "recording"
    kept = saved.save(recording, folder)
    (tmp_path / "cached.mp3").unlink()
    assert saved.load(folder) == kept
    assert not recording.raw.exists() and kept.raw.read_bytes() == b"video"
    assert kept.lines[0].audio.parent == folder and kept.lines[0].audio.read_bytes() == b"audio"
    assert (kept.slides, kept.zooms, kept.colors) == (recording.slides, recording.zooms, recording.colors)
    assert kept.marks == recording.marks and kept.callouts == recording.callouts
    assert kept.spotlights == recording.spotlights and kept.steps == recording.steps
    assert kept.script == recording.script
    assert kept.lines[0].text == "Café “one”" and kept.lines[1] == recording.lines[1]


def test_recording_with_the_ring_in_its_footage_has_no_marks_to_draw(tmp_path):
    """Older versions filmed the ring and pulse, and wrote only their colors."""
    folder = tmp_path / "recording"
    saved.save(make(tmp_path), folder)
    data = json.loads((folder / saved.DATA).read_text())
    del data["marks"]
    (folder / saved.DATA).write_text(json.dumps(data))
    old = saved.load(folder)
    assert old.marks == [] and old.colors == ("red", "blue")


def test_recording_made_before_there_were_callouts_still_loads(tmp_path):
    folder = tmp_path / "recording"
    kept = saved.save(make(tmp_path, callouts=[], spotlights=[], steps=[]), folder)
    data = json.loads((folder / saved.DATA).read_text())
    assert data.pop("callouts") == data.pop("spotlights") == data.pop("steps") == []
    (folder / saved.DATA).write_text(json.dumps(data))
    assert saved.load(folder) == kept


def test_save_replaces_the_last_one_only_if_it_works(tmp_path):
    folder = tmp_path / "recording"
    saved.save(make(tmp_path, b"first"), folder)
    saved.save(make(tmp_path, b"second"), folder)
    assert saved.load(folder).raw.read_bytes() == b"second"
    broken = make(tmp_path, b"third", lines=[Line("a", "x", 0, 1, tmp_path / "gone.mp3")])
    with pytest.raises(FileNotFoundError):
        saved.save(broken, folder)
    assert saved.load(folder).raw.read_bytes() == b"second"
    assert not list(tmp_path.glob("recording.*"))


def test_load_explains_what_is_wrong(tmp_path):
    folder = tmp_path / "recording"
    with pytest.raises(RecordingError, match="record the demo first"):
        saved.load(folder)
    saved.save(make(tmp_path), folder)
    data = json.loads((folder / saved.DATA).read_text())
    (folder / saved.DATA).write_text(json.dumps({**data, "format": 99}))
    with pytest.raises(RecordingError, match="different version"):
        saved.load(folder)
    (folder / saved.DATA).write_text(json.dumps(data))
    (folder / saved.RAW).unlink()
    with pytest.raises(RecordingError, match="raw.mp4 is missing"):
        saved.load(folder)


@pytest.fixture
def demo(tmp_path, site_url, monkeypatch):
    """A demo with a card, a zoom, captions and real audio."""
    audio = tmp_path / "sine.mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", str(audio)],
                   check=True)
    monkeypatch.setattr(voiceover, "synthesize", lambda *a: (audio, 1.0))
    path = tmp_path / "shown.py"
    path.write_text(f"""
import os
NARRATION = [("a", "Hello there.")]
DEMO = {{"base_url": {site_url!r}}}
def setup(demo): demo.page.goto("/index.html")
def run(demo):
    demo.title("Hi", seconds=1)
    with demo.voiceover("a"):
        demo.zoom(demo.page.locator("#inc"), ms=200)
    if os.environ.get("SR_FAIL"): raise RuntimeError("broken on purpose")
""")
    return path


def frame(video, at, dest):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(at), "-i", str(video),
                    "-frames:v", "1", str(dest)], check=True)
    return Image.open(dest).convert("RGB")


def test_kept_recording_rebuilds_the_same_video(demo, tmp_path):
    out = runner.record(demo, tmp_path / "out", dry_run=False)
    moved = shutil.move(tmp_path / "out" / "recording", tmp_path / "elsewhere")
    recording = saved.load(Path(moved))
    work = tmp_path / "work"
    work.mkdir()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=LAUNCH_ARGS)  # draws text as the recording did
        again = compose(browser, work, recording, Theme(), tmp_path / "again.mp4")
        browser.close()
    for at in (0.5, 1.8):
        a, b = frame(out, at, tmp_path / "a.png"), frame(again, at, tmp_path / "b.png")
        assert ImageChops.difference(a, b).getbbox() is None  # identical
    streams = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
                                       "-of", "csv=p=0", str(again)], text=True).split()
    assert sorted(streams) == ["audio", "video"]


def test_dry_and_real_are_kept_apart_and_survive_a_failure(demo, tmp_path, monkeypatch):
    out = tmp_path / "out"
    runner.record(demo, out, dry_run=False)
    runner.record(demo, out, dry_run=True)
    assert saved.load(out / "recording").lines[0].audio
    assert saved.load(out / "recording.dry").lines[0].audio is None
    before = (out / "recording.dry" / saved.DATA).read_bytes()
    monkeypatch.setenv("SR_FAIL", "1")
    with pytest.raises(RuntimeError, match="on purpose"):
        runner.record(demo, out, dry_run=True)
    assert (out / "recording.dry" / saved.DATA).read_bytes() == before
    assert saved.load(out / "recording.dry")


def test_a_slide_that_does_not_fit_needs_only_an_edit_and_a_render(tmp_path, site_url, monkeypatch,
                                                                   capsys):
    monkeypatch.setattr(paths, "MEDIA_DIR", tmp_path / "media")
    script, out = tmp_path / "full.py", tmp_path / "media" / "demos" / "full"
    script.write_text(f"""
NARRATION = []
DEMO = {{"base_url": {site_url!r}}}
def run(demo):
    demo.page.goto("/index.html")
    demo.slide("bullets", items=["One"] * 14, seconds=1)
""")
    assert cli.main(["record", str(script), "--dry-run"]) == 2
    err = capsys.readouterr().err
    assert "doesn't fit on the slide" in err and "kept the recording" in err
    assert sorted(x.name for x in out.iterdir()) == ["error.txt", "recording.dry"]
    script.with_name("full.edits.json").write_text(json.dumps({"slides": {"(start)/slide1": {
        "component": "bullets", "settings": {"items": ["One", "Two"]}}}}))
    assert cli.main(["render", str(script), "--dry-run"]) == 0
    assert (out / "full.dry.mp4").exists()


def test_a_callout_without_room_needs_only_an_edit_and_a_render(tmp_path, site_url, monkeypatch,
                                                                 capsys):
    monkeypatch.setattr(paths, "MEDIA_DIR", tmp_path / "media")
    script, out = tmp_path / "big.py", tmp_path / "media" / "demos" / "big"
    script.write_text(f"""
NARRATION = []
DEMO = {{"base_url": {site_url!r}}}
def run(demo):
    demo.page.goto("/index.html")
    demo.first_cue_at = demo.capture_elapsed()
    demo.callout(demo.page.locator("html"), "All of it", seconds=1)
    demo.pause(1)
""")
    assert cli.main(["record", str(script), "--dry-run"]) == 2
    err = capsys.readouterr().err
    assert "no room" in err and "kept the recording" in err and "Traceback" not in err
    script.with_name("big.edits.json").write_text(
        json.dumps({"callouts": {"(start)/callout1": {"remove": True}}}))
    assert cli.main(["render", str(script), "--dry-run"]) == 0
    assert (out / "big.dry.mp4").exists()


def test_video_is_still_made_when_the_recording_cannot_be_kept(demo, tmp_path, monkeypatch, capsys):
    def full(*args):
        raise OSError("No space left on device")
    monkeypatch.setattr(saved, "save", full)
    assert runner.record(demo, tmp_path / "out", dry_run=True).exists()
    assert "couldn't keep the recording" in capsys.readouterr().err
