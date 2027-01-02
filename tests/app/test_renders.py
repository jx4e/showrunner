"""Building a video from the app: progress, cancelling, and leaving nothing behind."""
import os
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from showrunner import cli, paths
from showrunner.app import renders
from showrunner.app.renders import Renders
from showrunner.recording import edits, runner, saved, voiceover


@pytest.fixture(autouse=True)
def scratch(tmp_path, monkeypatch):
    """Everything a render starts has this folder in its environment or its command."""
    folder = tmp_path / "scratch"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    yield folder
    assert list(folder.iterdir()) == []


@pytest.fixture
def started(scratch):
    all_of_them = Renders()
    yield all_of_them
    all_of_them.close()
    assert running(scratch) == []


def running(folder):
    """The processes that have anything to do with `folder`."""
    lines = subprocess.run(["ps", "axwwE", "-o", "pid=,command="], capture_output=True,
                           text=True).stdout.splitlines()
    return [x[:200] for x in lines if str(folder) in x and "ps axwwE" not in x
            and int(x.split()[0]) != os.getpid()]


def start(all_of_them, out_dir, text=None):
    path = paths.DEMOS_DIR / "shown.edits.json"
    all_of_them.start(out_dir, "shown", True, edits.Edits(path), text, "v1")
    return all_of_them.all[out_dir, True]


def wait_for(condition, seconds=60):
    until = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < until, "waited too long"
        time.sleep(0.05)


def files(out_dir):
    return {p.name for p in out_dir.iterdir()}


def test_makes_the_same_video_as_the_cli_and_says_how_far_it_is(keep, started, monkeypatch):
    out_dir = keep()
    text = b'{"captions": {"a": "Hi", "gone": "x"}, "cuts": [{"from": 5.5, "to": 7}]}'
    render = start(started, out_dir, text)
    seen = []
    while render.running:
        state = render.state()
        if (state["what"], state["part"]) not in seen:
            seen.append((state["what"], state["part"]))
        time.sleep(0.02)
    state = render.state()
    assert not state["error"] and not state["cancelled"] and state["version"] == "v1"
    assert state["warnings"] == [
        "skipped an edit: caption 'gone': there is no narration line 'gone'"]
    for what in ("Drawing the slides and captions", "Putting the video together"):
        parts = [part for name, part in seen if name == what]
        assert parts == sorted(parts) and len(parts) > 1 and max(parts) <= 1
    mp4 = out_dir / "shown.dry.mp4"
    made = mp4.read_bytes()
    (paths.DEMOS_DIR / "shown.edits.json").write_bytes(text)
    assert cli.main(["render", "shown", "--dry-run"]) == 0
    assert mp4.read_bytes() == made
    assert files(out_dir) == {"recording.dry", "shown.dry.mp4"}


@pytest.mark.parametrize("stage", ["Drawing the slides and captions", "Putting the video together"])
def test_cancelling_keeps_the_old_video_and_leaves_nothing(keep, started, scratch, stage):
    out_dir = keep()
    (out_dir / "shown.dry.mp4").write_bytes(b"old")
    render = start(started, out_dir)
    wait_for(lambda: render.what == stage)
    if stage.startswith("Putting"):
        wait_for(lambda: list(out_dir.glob("*.part.mp4")))
    assert running(scratch)
    render.cancel()
    wait_for(lambda: not render.running, 10)
    state = render.state()
    assert state["cancelled"] and not state["error"]
    assert (out_dir / "shown.dry.mp4").read_bytes() == b"old"
    assert files(out_dir) == {"recording.dry", "shown.dry.mp4"}
    wait_for(lambda: running(scratch) == [], 5)


def test_one_that_will_not_stop_is_killed(keep, started, scratch, monkeypatch):
    monkeypatch.setattr(renders, "GRACE", 0.1)
    out_dir = keep()
    render = start(started, out_dir)
    wait_for(lambda: list(out_dir.glob("*.part.mp4")))
    os.killpg(render.process.pid, signal.SIGSTOP)  # can't tidy up after itself
    try:
        started.close()
        assert not render.running
    finally:
        render._kill()
    assert files(out_dir) == {"recording.dry"}


def test_failures_are_in_plain_words_and_keep_the_old_video(keep, started):
    out_dir = keep()
    mp4 = out_dir / "shown.dry.mp4"
    mp4.write_bytes(b"old")
    long = '{"slides": {"c/slide1": {"component": "bullets", "settings": {"items": ["%s"]}}}}'
    render = start(started, out_dir, (long % ("too long " * 300)).encode())
    render.wait(), wait_for(lambda: not render.running)
    assert render.error.startswith("Slide 2 of the video ('bullets'): its text doesn't fit")
    (out_dir / "recording.dry" / saved.RAW).write_bytes(b"not a video")
    render = start(started, out_dir)
    render.wait(), wait_for(lambda: not render.running)
    assert render.error.startswith("ffmpeg couldn't build the video.")
    assert "Traceback" not in render.error
    assert mp4.read_bytes() == b"old" and files(out_dir) == {"recording.dry", mp4.name}


@pytest.mark.parametrize("error,words", [
    (FileNotFoundError(2, "No such file", "ffmpeg"), "ffmpeg isn't installed"),
    (subprocess.CalledProcessError(1, "ffmpeg", stderr="x\nav: No space left on device\n"),
     "The disk is full"),
    (PermissionError(13, "Permission denied", "/x"), "Can't use /x: Permission denied."),
    (ZeroDivisionError("oops"), "ZeroDivisionError: oops")])
def test_explains_errors(error, words):
    assert words in renders.explain(error, "shown")


def test_new_wording_is_used_if_it_is_cached_and_never_paid_for(keep, started, tmp_path,
                                                                monkeypatch):
    out_dir = keep(dry_run=False, voice=("test-voice", "test-model"))
    mp4 = out_dir / "shown.mp4"
    mp4.write_bytes(b"old")
    (tmp_path / "fake").mkdir()
    called = tmp_path / "called"
    (tmp_path / "fake" / "elevenlabs.py").write_text(f"open({str(called)!r}, 'w')")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "fake"))
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    text = b'{"narration": {"a": "Other words."}}'

    def finished():
        started.start(out_dir, "shown", False, edits.Edits(paths.DEMOS_DIR / "shown.edits.json"),
                      text, "v1")
        render = started.all[out_dir, False]
        render.wait(), wait_for(lambda: not render.running)
        return render

    assert "hasn't been generated yet" in (error := finished().error)
    assert "`showrunner render shown`" in error and mp4.read_bytes() == b"old"
    recording = saved.load(out_dir / "recording")
    changes = edits.Edits(paths.DEMOS_DIR, narration={"a": "Other words."})
    for row in edits.to_speak(recording, changes):
        path = voiceover.cache_path(*row[1:], voiceover.Preset(*recording.voice))
        path = paths.MEDIA_DIR / "voiceovers" / path.relative_to(voiceover.CACHE_DIR)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(recording.lines[0].audio.read_bytes())
    assert finished().error == "" and mp4.read_bytes() != b"old"
    assert not called.exists()


def test_two_of_the_same_video_cannot_clash(keep, started, capsys, site_url):
    out_dir = keep()
    render = start(started, out_dir)
    wait_for(lambda: render.what.startswith("Drawing"))
    assert start(started, out_dir) is render  # pressed twice
    assert cli.main(["render", "shown", "--dry-run"]) == 2
    err = capsys.readouterr().err
    assert "'shown' is already being recorded or rendered" in err and "Traceback" not in err
    script = paths.DEMOS_DIR / "shown.py"
    script.write_text(f"NARRATION = []\nDEMO = {{'base_url': {site_url!r}}}\ndef run(d): pass\n")
    (out_dir / "error.txt").write_text("earlier")
    with pytest.raises(saved.Busy):
        runner.record(script, out_dir, dry_run=True)
    assert (out_dir / "error.txt").read_text() == "earlier"  # it changed nothing
    (out_dir / "error.txt").unlink()
    started.close()
    other = Renders()
    with saved.making(out_dir):  # as the CLI would
        busy = start(other, out_dir)
        wait_for(lambda: not busy.running)
    assert busy.error.startswith("'shown' is already being recorded or rendered")
    other.close()


@contextmanager
def app(tmp_path, scratch):
    process = subprocess.Popen(
        [sys.executable, "-m", "showrunner.cli", "app", "--no-open"], text=True,
        stdout=subprocess.PIPE, env=os.environ | {"TMPDIR": str(scratch)},
        cwd=Path(__file__).parents[2])
    try:
        yield process, process.stdout.readline().split(" at ")[1].split()[0]
    finally:
        process.kill()
        process.communicate()


@pytest.mark.parametrize("how", [signal.SIGINT, signal.SIGTERM, signal.SIGKILL])
def test_stopping_the_app_however_it_stops_leaves_nothing(keep, tmp_path, scratch, how):
    import urllib.request
    out_dir = keep()
    with app(tmp_path, scratch) as (process, url):
        request = urllib.request.Request(url + "edit/shown/dry/render", b"{}",
                                         {"Origin": url.rstrip("/")})
        urllib.request.urlopen(request).close()
        wait_for(lambda: any("headless" in x for x in running(scratch)))
        process.send_signal(how)
        process.wait(15)
        wait_for(lambda: running(scratch) == [], 15)
        wait_for(lambda: not list(scratch.iterdir()), 5)
    assert files(out_dir) == {"recording.dry"}
