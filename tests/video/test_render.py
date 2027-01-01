import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from showrunner.video.render import Cue, mux


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


@pytest.fixture
def media(tmp_path):
    video = tmp_path / "raw.mp4"
    ff("-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=30:duration=6",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video))
    cues = []
    for i, f in enumerate((440, 880)):
        p = tmp_path / f"cue{i}.mp3"
        ff("-f", "lavfi", "-i", f"sine=frequency={f}:duration=1", str(p))
        cues.append(p)
    return video, cues


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def sound_starts(path):
    r = subprocess.run(
        ["ffmpeg", "-i", str(path), "-vn", "-af", "silencedetect=n=-40dB:d=0.3", "-f", "null", "-"],
        capture_output=True, text=True)
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return ends


def test_mux_places_cues(media, tmp_path):
    video, (a, b) = media
    out = mux(video, [Cue(a, 2.0), Cue(b, 4.0)], tmp_path / "out.mp4", trim_start=1.0)
    info = probe(out)
    assert abs(float(info["format"]["duration"]) - 5.0) < 0.15
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"], v["codec_name"]) == (1920, 1080, "h264")
    assert any(s["codec_type"] == "audio" and s["codec_name"] == "aac" for s in info["streams"])
    starts = sound_starts(out)
    assert len(starts) >= 2
    assert abs(starts[0] - 1.0) < 0.1
    assert abs(starts[1] - 3.0) < 0.1


def test_mux_no_cues_has_no_audio(media, tmp_path):
    video, _ = media
    out = mux(video, [], tmp_path / "out.mp4")
    assert all(s["codec_type"] != "audio" for s in probe(out)["streams"])


def test_mux_failure_leaves_no_file(media, tmp_path):
    video, _ = media
    out = tmp_path / "out.mp4"
    with pytest.raises(subprocess.CalledProcessError):
        mux(video, [Cue(tmp_path / "missing.mp3", 1.0)], out)
    assert not list(tmp_path.glob("out*"))


def test_two_muxes_of_one_output_at_once_leave_a_whole_video(media, tmp_path, monkeypatch):
    video, _ = media
    run, both_written = subprocess.run, Barrier(2, timeout=60)

    def run_then_wait(*args, **kwargs):
        result = run(*args, **kwargs)
        both_written.wait()  # neither renames until both ffmpegs are done, so they overlap
        return result

    out = tmp_path / "out.mp4"
    with monkeypatch.context() as patched, ThreadPoolExecutor(2) as pool:
        patched.setattr("showrunner.video.render.subprocess.run", run_then_wait)
        for done in [pool.submit(mux, video, [], out) for _ in range(2)]:
            assert done.result() == out
    ff("-xerror", "-i", str(out), "-f", "null", "-")
    assert abs(float(probe(out)["format"]["duration"]) - 6.0) < 0.15
    assert list(tmp_path.glob("out*")) == [out]
