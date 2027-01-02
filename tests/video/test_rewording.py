"""New wording in the finished mp4. Nothing here calls ElevenLabs: a fake voice says tones."""
import json
import subprocess

import pytest
from test_cuts import BITS, decode, difference, level, number, sounds

from showrunner import cli, paths
from showrunner.recording import edits, reword, saved, voiceover
from showrunner.recording.saved import Line, Recording
from showrunner.video.clock import FPS, FRAME
from showrunner.video.marks import Mark
from showrunner.video.overlays import Slide
from showrunner.video.render import View, Zoom

TRIM = 0.51
VOICE = ("test-voice", "test-model")
SAID = [("a", "Alpha."), ("b", "Beta."), ("c", "Gamma."), ("d", "Delta."), ("e", "Epsilon.")]
STARTS = [1.2, 4.3, 7.9, 11.1, 14.2]  # each line lasts 2 s, and something moves as it starts
MOVES = 0.5
END = 17.0


def tone(seconds, out):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"sine=frequency=440:duration={seconds},volume=6", str(out)], check=True)
    return out


class FakeVoice:
    """Says each text as a tone of the length in `seconds`, or 2 s."""
    def __init__(self, folder):
        self.folder, self.seconds, self.said, self.fails_on = folder, {}, [], None

    def convert(self, text, **sent):
        if text == self.fails_on:
            raise RuntimeError("quota exceeded")
        self.said.append(text)
        yield tone(self.seconds.get(text, 2), self.folder / "said.mp3").read_bytes()


@pytest.fixture
def voice(tmp_path, monkeypatch):
    import elevenlabs

    for name in ("DEMOS_DIR", "THEMES_DIR", "MEDIA_DIR"):
        monkeypatch.setattr(paths, name, tmp_path / name)
    monkeypatch.setattr(voiceover, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    fake = FakeVoice(tmp_path)
    monkeypatch.setattr(elevenlabs, "ElevenLabs",
                        lambda: type("Client", (), {"text_to_speech": fake}))
    theme = paths.THEMES_DIR / "flat"
    theme.mkdir(parents=True)
    (theme / "theme.css").write_text(".caption { background: #0f0; color: #0f0; }"
                                     ".card, .card * { background: #00f; color: #00f; }")
    paths.DEMOS_DIR.mkdir()
    return fake


@pytest.fixture(scope="module")
def footage(tmp_path_factory):
    """Shows the number of each frame in binary while something moves, as each line starts, and
    the last of those numbers until the next one does."""
    path = tmp_path_factory.mktemp("footage") / "raw.mp4"
    shown = "N"
    for start, until in zip([0, *STARTS], [*STARTS, END + 1]):
        still, moves = round((start + MOVES + TRIM) * FPS), round((until + TRIM) * FPS)
        shown = f"if(between(N,{still},{moves - 1}),{still},{shown})"
    squares = "+".join(f"255*mod(floor(({shown})/{2 ** i}),2)*between(X,{i * 20},{i * 20 + 19})"
                       for i in range(BITS + 1))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    f"color=black:s=200x108:r={FPS}:d={END + TRIM}", "-vf",
                    f"format=gray,geq=lum='({squares})*lt(Y,20)',crop=192:108:0:0,"
                    "scale=1920:1080:flags=neighbor,format=yuv420p", "-crf", "10", str(path)],
                   check=True)
    return path


def keep(raw, tmp_path, dry_run=False, **changes):
    """Keep a recording of SAID, as `record` would have made it with real audio."""
    copy = tmp_path / "raw.mp4"
    copy.write_bytes(raw.read_bytes())
    audio = None if dry_run else tone(2, tmp_path / "recorded.mp3")
    values = dict(raw=copy, trim_start=TRIM, end=TRIM + END, theme="flat",
                  voice=("", "") if dry_run else VOICE,
                  lines=[Line(key, text, TRIM + at, 2.0, audio)
                         for (key, text), at in zip(SAID, STARTS)])
    out_dir = paths.MEDIA_DIR / "demos" / "shown"
    saved.save(Recording(**{**values, **changes}), saved.folder_for(out_dir, dry_run))
    return out_dir


def edit(**content):
    (paths.DEMOS_DIR / "shown.edits.json").write_text(json.dumps(content))


def contents(video):
    """A hash of every decoded frame and of the sound."""
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(video), "-f", "framemd5",
                                    "-"])


def rises(found):
    return [i / FPS for i, now in enumerate(found) if now and not (i and found[i - 1])]


def test_everything_stays_in_step_with_shorter_and_longer_lines_around_a_cut(footage, voice,
                                                                             tmp_path):
    slide = Slide("title", {"heading": "Hi"}, TRIM + STARTS[4], TRIM + STARTS[4] + 2.25)
    out_dir = keep(footage, tmp_path, slides=[slide])
    kept = {p.name: p.read_bytes() for p in (out_dir / "recording").iterdir()}
    # a and d get shorter, b and c longer, and b goes on into what the cut leaves of its pause
    words = {"a": "Less.", "b": "More of it.", "c": "More again.", "d": "Little."}
    voice.seconds = {"Less.": 0.9, "More of it.": 3.3, "More again.": 4.1, "Little.": 1.0,
                     "Epsilon.": 1.4}
    edit(narration=words, cuts=[{"from": 6.6, "to": 7.2}])
    assert cli.main(["render", "shown", "--generate", "99"]) == 0
    assert {p.name: p.read_bytes() for p in (out_dir / "recording").iterdir()} == kept

    frames = decode(out_dir / "shown.mp4")
    heard = sounds(out_dir / "shown.mp4")
    captions = rises([level(x, (90, 92, 102, 104), 1) > 0.5 for x in frames])
    numbers = [number(x) for x in frames]
    assert len(heard) == 5
    for start, at in zip(STARTS[:4], heard):
        # the second frame of the movement that starts with the line, which no other moment shows
        begins = numbers.index(round((start + TRIM) * FPS) + 1) / FPS
        assert begins == pytest.approx(at + FRAME, abs=FRAME + 0.002)
    on_slide = rises([level(x, (20, 60, 60, 80), 2) > 0.03 for x in frames])
    assert on_slide == [pytest.approx(heard[4], abs=2 * FRAME + 0.002)]
    assert captions == [pytest.approx(x, abs=FRAME + 0.002) for x in heard]

    # nothing that moved is missing or comes twice
    for start in STARTS[:4]:
        first = round((start + TRIM) * FPS) + 1
        moving = [x for x in numbers if first <= x < first + MOVES * FPS - 2]
        assert moving == list(range(first, first + len(moving))) and len(moving) >= 12
    # a pause after each line, and no more than there was
    lengths = [0.9, 3.3, 4.1, 1.0, 1.4]
    gaps = [b - a - n for a, b, n in zip(heard, heard[1:], lengths)]
    assert gaps == [pytest.approx(x, abs=0.1) for x in (1.1, 0.25, 0.25, 1.1)]
    # of the last pause, what the slide needs to fade out is left
    assert len(frames) / FPS == pytest.approx(heard[4] + END - STARTS[4] - 0.45, abs=0.1)


def test_zooms_rings_and_pulses_hold_and_shrink_with_the_page(voice, tmp_path):
    """Every frame is the one of the plain video that the clock says it is."""
    raw = tmp_path / "still.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=s=1920x1080:r=30:d=1", "-vf", "trim=end_frame=1,loop=539:1,"
                    "setpts=N/30/TB", str(raw)], check=True)
    trim = 0.5  # a whole number of frames, so that both videos begin with the same one
    at = [trim + x for x in STARTS]
    keep(raw, tmp_path, captions=False, trim_start=trim, end=trim + END, lines=[
        Line(key, text, start, 2.0, tone(2, tmp_path / "recorded.mp3"))
        for (key, text), start in zip(SAID, at)], zooms=[
        Zoom(at[0] + 1.2, 0.5, View(0, 0, 960)), Zoom(at[1] + 2.4, 0.6, View(960, 540, 960)),
        Zoom(at[3] + 0.2, 0.5, View())],
        marks=[Mark("ring", 900, 600, 300, 200, at[1] + 0.2, at[1] + 1.7),
               Mark("pulse", 700, 500, 0, 0, at[2] + 1.5, at[2] + 1.95)])
    out_dir = paths.MEDIA_DIR / "demos" / "shown"
    assert cli.main(["render", "shown"]) == 0
    plain = decode(out_dir / "shown.mp4")

    voice.seconds = {"Less.": 0.7, "More.": 4.0, "Few.": 0.8}
    edit(narration={"a": "Less.", "b": "More.", "c": "Few."}, cuts=[{"from": 10.3, "to": 10.9}])
    assert cli.main(["render", "shown", "--generate", "99"]) == 0
    shown = decode(out_dir / "shown.mp4")
    changes = edits.load(paths.DEMOS_DIR / "shown.edits.json")
    recording = saved.load(out_dir / "recording")
    clock = edits.apply(recording, changes, reword.estimate(
        edits.to_speak(recording, changes), changes.narration, voiceover.Preset(*VOICE))).clock
    assert len(clock.cuts) >= 3 and len(clock.holds) == 1
    hold, extra = clock.holds[0]
    expected = []
    for n, image in enumerate(plain):
        begins, ends = trim + n / FPS, trim + (n + 1) / FPS
        if clock.removed(begins, ends - 1e-4) > FRAME / 2:
            continue
        expected += [image] * (1 + (round(extra * FPS) if abs(ends - hold) < 1e-4 else 0))
    assert len(shown) == len(expected)
    assert max(difference(a, b) for a, b in zip(shown, expected)) < 3
    assert max(difference(a, b) for a, b in zip(shown, plain)) > 20


def test_asks_first_and_then_charges_once(footage, voice, tmp_path, capsys):
    out_dir = keep(footage, tmp_path)
    mp4 = out_dir / "shown.mp4"
    assert cli.main(["render", "shown"]) == 0
    original = contents(mp4)
    edit(narration={"b": "Shorter."})
    voice.seconds = {"Shorter.": 1.0}
    capsys.readouterr()

    for extra in ([], ["--generate", "19"]):
        assert cli.main(["render", "shown", *extra]) == 2
        out, err = capsys.readouterr()
        assert "20 characters" in err and "'b' 8; 'a' 6, 'c' 6 beside" in err
        assert "--generate 20" in err and not out and not voice.said
    assert contents(mp4) == original

    assert cli.main(["render", "shown", "--generate", "20"]) == 0
    assert capsys.readouterr().out == f"{mp4}\ncharacters generated: 20\n"
    assert voice.said == ["Alpha.", "Shorter.", "Gamma."]
    reworded = contents(mp4)
    assert reworded != original

    assert cli.main(["render", "shown"]) == 0  # all cached, so there is nothing to ask
    assert capsys.readouterr().out == f"{mp4}\n" and contents(mp4) == reworded
    edit()
    assert cli.main(["render", "shown"]) == 0
    assert contents(mp4) == original and len(voice.said) == 3


def test_when_generating_fails_all_is_as_it_was(footage, voice, tmp_path, capsys):
    out_dir = keep(footage, tmp_path)
    (out_dir / "shown.mp4").write_bytes(b"old")
    before = {p.name: p.read_bytes() for p in (out_dir / "recording").iterdir()}
    edit(narration={"b": "Shorter."})
    voice.fails_on = "Shorter."
    assert cli.main(["render", "shown", "--generate", "20"]) == 2
    err = capsys.readouterr().err
    assert "'b': quota exceeded" in err and "Traceback" not in err
    assert sorted(p.name for p in out_dir.iterdir()) == ["recording", "shown.mp4"]
    assert (out_dir / "shown.mp4").read_bytes() == b"old"
    assert {p.name: p.read_bytes() for p in (out_dir / "recording").iterdir()} == before
    voice.fails_on = None  # the line before it is paid for already
    assert cli.main(["render", "shown", "--generate", "14"]) == 0
    assert voice.said == ["Alpha.", "Shorter.", "Gamma."]


def test_a_dry_run_only_estimates(footage, voice, tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    out_dir = keep(footage, tmp_path, dry_run=True)
    assert cli.main(["render", "shown", "--dry-run"]) == 0
    frames = len(decode(out_dir / "shown.dry.mp4"))
    edit(narration={"b": "Short."})  # which takes 1 s
    assert cli.main(["render", "shown", "--dry-run", "--generate", "99"]) == 0
    assert not voice.said
    assert frames - len(decode(out_dir / "shown.dry.mp4")) == pytest.approx(FPS, abs=1)
    capsys.readouterr()
    assert cli.main(["timeline", "shown", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert 'narration: "Short.", 1.00 s [edited]' in out and "generate" not in out


def test_an_old_recording_says_why_it_cannot_be_reworded(footage, voice, tmp_path, capsys):
    keep(footage, tmp_path, voice=("", ""))
    edit(narration={"b": "Shorter."})
    assert cli.main(["render", "shown", "--generate", "99"]) == 2
    assert "didn't keep which voice" in capsys.readouterr().err and not voice.said
    assert cli.main(["timeline", "shown"]) == 0  # no cost to agree to, as it can't be spent
    out = capsys.readouterr().out
    assert "didn't keep which voice" in out and "characters" not in out


def test_the_dry_run_variable_stops_render_from_generating(footage, voice, tmp_path, capsys,
                                                           monkeypatch):
    out_dir = keep(footage, tmp_path)
    keep(footage, tmp_path, dry_run=True)
    edit(narration={"b": "Shorter."})
    monkeypatch.setenv("SHOWRUNNER_DRY_RUN", "1")
    assert cli.main(["render", "shown", "--generate", "99"]) == 0
    assert capsys.readouterr().out == f"{out_dir / 'shown.dry.mp4'}\n"
    assert not voice.said and not (out_dir / "shown.mp4").exists()
    assert cli.main(["timeline", "shown"]) == 0
    assert "to generate" not in capsys.readouterr().out


def test_timeline_shows_the_new_wording_both_clocks_and_the_cost(footage, voice, tmp_path, capsys):
    keep(footage, tmp_path)
    edit(narration={"b": "one two three four five six seven eight nine ten one two three"},
         captions={"b": "Counting"})
    assert cli.main(["timeline", "shown"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        '   1.20  a: "Alpha.", 2.00 s',
        '   4.30  b: "Beta.", 2.00 s',
        '         narration: "one two three four five six seven eight nine ten one two three", '
        'about 5.00 s [edited]',
        '         caption: "Counting" [edited]',
        '   7.73  picture held for 1.67 s',
        '   7.90  c: "Gamma.", 2.00 s [9.57 in the video]',
        '  11.10  d: "Delta.", 2.00 s [12.77 in the video]',
        '  14.20  e: "Epsilon.", 2.00 s [15.87 in the video]',
        '  17.00  (end) [18.67 in the video]',
        "to generate: 74 characters of your ElevenLabs credits ('b' 62; 'a' 6, 'c' 6 beside the "
        "new wording, spoken again to keep the tone the same)"]
    assert not voice.said


@pytest.fixture
def script(voice, site_url, monkeypatch):
    """A demo to record, and the video of its last run."""
    monkeypatch.setitem(voiceover.PRESETS, "pr", voiceover.Preset(*VOICE))
    (paths.DEMOS_DIR / "shown.py").write_text(f"""
NARRATION = [("a", "Alpha."), ("b", "Beta.")]
DEMO = {{"base_url": {site_url!r}}}
def setup(demo): demo.page.goto("/index.html")
def run(demo):
    for key in "ab":
        with demo.voiceover(key): demo.pause(0.2)
""")
    mp4 = paths.MEDIA_DIR / "demos" / "shown" / "shown.mp4"
    mp4.parent.mkdir(parents=True)
    mp4.write_bytes(b"old")
    return mp4


@pytest.mark.parametrize("fails_on", ["Alpha.", "Better."])  # the script's own, and the edit's
def test_when_generating_fails_record_keeps_the_last_video(voice, script, capsys, fails_on):
    edit(narration={"b": "Better."})
    voice.fails_on = fails_on
    assert cli.main(["record", "shown", "--generate", "24"]) == 2
    err = capsys.readouterr().err
    assert "quota exceeded" in err and "Traceback" not in err
    assert script.read_bytes() == b"old"
    assert "quota exceeded" in (script.parent / "error.txt").read_text()


def test_record_asks_before_it_deletes_anything(voice, script, capsys):
    mp4 = script
    edit(narration={"b": "Better."})
    assert cli.main(["record", "shown"]) == 2
    err = capsys.readouterr().err
    assert "13 characters" in err and "on top of 11 for the script's own" in err
    assert "--generate 24" in err and mp4.read_bytes() == b"old" and not voice.said

    voice.seconds = {"Better.": 1.2}
    assert cli.main(["record", "shown", "--generate", "24"]) == 0
    assert "characters generated: 24" in capsys.readouterr().out
    assert voice.said == ["Alpha.", "Beta.", "Alpha.", "Better."]
    kept = saved.load(mp4.parent / "recording")
    assert [x.text for x in kept.lines] == ["Alpha.", "Beta."] and kept.voice == VOICE
    length = voiceover.audio_duration(mp4)
    edit()
    assert cli.main(["render", "shown"]) == 0
    assert voiceover.audio_duration(mp4) - length == pytest.approx(0.8, abs=0.15)
