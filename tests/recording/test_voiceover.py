import subprocess
from pathlib import Path

import pytest

from showrunner.recording import voiceover
from showrunner.paths import DATA_DIR
from showrunner.recording.voiceover import PRESETS, Preset


@pytest.fixture(autouse=True)
def fake_voice(monkeypatch):
    """Tests never depend on the real voice ID in ~/.showrunner/.env."""
    for key, preset in list(PRESETS.items()):
        monkeypatch.setitem(PRESETS, key, Preset("test-voice", preset.model_id))


def test_synthesize_without_voice_id_fails_clearly(tmp_path, monkeypatch):
    monkeypatch.setattr(voiceover, "CACHE_DIR", tmp_path / "cache")
    with pytest.raises(RuntimeError, match="SHOWRUNNER_VOICE_ID"):
        voiceover.synthesize("hello", None, None, Preset("", "eleven_v4"))


@pytest.fixture
def one_second_mp3(tmp_path) -> bytes:
    out = tmp_path / "sine.mp3"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(out)],
        check=True,
    )
    return out.read_bytes()


class FakeTTS:
    def __init__(self, data: bytes, fail_429: int = 0):
        self.data = data
        self.fail_429 = fail_429
        self.calls = 0

    def convert(self, **kwargs):
        self.calls += 1
        if self.calls <= self.fail_429:
            err = Exception("too many requests")
            err.status_code = 429
            raise err
        mid = len(self.data) // 2
        yield self.data[:mid]
        yield self.data[mid:]


class FakeClient:
    def __init__(self, tts: FakeTTS):
        self.text_to_speech = tts


def install_fake(monkeypatch, tts: FakeTTS):
    import elevenlabs

    monkeypatch.setattr(elevenlabs, "ElevenLabs", lambda *a, **k: FakeClient(tts))


def test_estimate_duration():
    text = "one two three four five six seven eight nine ten one two three"
    assert voiceover.estimate_duration(text) == 5.0
    assert voiceover.estimate_duration("hi") == 1.0


def test_presets():
    assert set(PRESETS) == {"pr", "client"}
    assert PRESETS["client"].model_id == "eleven_v4"
    assert PRESETS["pr"].voice_id == PRESETS["client"].voice_id


def test_narration_neighbours():
    rows = list(voiceover.narration_neighbours([("a", "A"), ("b", "B"), ("c", "C")]))
    assert rows == [("a", "A", None, "B"), ("b", "B", "A", "C"), ("c", "C", "B", None)]


def test_cache_path_depends_on_neighbours_and_preset():
    pr, client = PRESETS["pr"], PRESETS["client"]
    base = voiceover.cache_path("hello", "before", "after", client)
    assert base == voiceover.cache_path("hello", "before", "after", client)
    assert base != voiceover.cache_path("hello", "other", "after", client)
    assert base != voiceover.cache_path("hello", "before", "other", client)
    assert base != voiceover.cache_path("hello", "before", "after", pr)
    assert base.parent == voiceover.CACHE_DIR


def test_cache_dir_independent_of_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = voiceover.cache_path("hello", None, None, PRESETS["client"])
    assert path.parent == DATA_DIR / "media" / "voiceovers"


def test_synthesize_uses_cache(tmp_path, monkeypatch, one_second_mp3):
    monkeypatch.setattr(voiceover, "CACHE_DIR", tmp_path / "cache")
    tts = FakeTTS(one_second_mp3)
    install_fake(monkeypatch, tts)
    p1, d1 = voiceover.synthesize("hello", None, "next", PRESETS["client"])
    p2, d2 = voiceover.synthesize("hello", None, "next", PRESETS["client"])
    assert p1 == p2 and p1.exists() and p1.parent == tmp_path / "cache"
    assert tts.calls == 1
    assert d1 == pytest.approx(1.0, abs=0.1)
    assert d2 == pytest.approx(1.0, abs=0.1)
    assert not list((tmp_path / "cache").glob("*.part"))


def test_synthesize_retries_429(tmp_path, monkeypatch, one_second_mp3):
    monkeypatch.setattr(voiceover, "CACHE_DIR", tmp_path / "cache")
    sleeps = []
    monkeypatch.setattr(voiceover.time, "sleep", sleeps.append)
    tts = FakeTTS(one_second_mp3, fail_429=2)
    install_fake(monkeypatch, tts)
    path, dur = voiceover.synthesize("hello", None, None, PRESETS["pr"])
    assert tts.calls == 3
    assert sleeps == [1, 2]
    assert Path(path).exists()


def test_synthesize_reraises_non_429(tmp_path, monkeypatch, one_second_mp3):
    monkeypatch.setattr(voiceover, "CACHE_DIR", tmp_path / "cache")

    class Boom(FakeTTS):
        def convert(self, **kwargs):
            raise ValueError("nope")

    install_fake(monkeypatch, Boom(one_second_mp3))
    with pytest.raises(ValueError):
        voiceover.synthesize("hello", None, None, PRESETS["pr"])


def test_dry_run_flag_read_at_call_time(monkeypatch):
    monkeypatch.delenv("SHOWRUNNER_DRY_RUN", raising=False)
    assert voiceover.is_dry_run() is False
    monkeypatch.setenv("SHOWRUNNER_DRY_RUN", "1")
    assert voiceover.is_dry_run() is True


def test_synthesize_keyboard_interrupt_leaves_no_part_file(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setattr(voiceover, "CACHE_DIR", cache)

    class Interrupted(FakeTTS):
        def convert(self, **kwargs):
            yield b"partial"
            raise KeyboardInterrupt

    install_fake(monkeypatch, Interrupted(b""))
    with pytest.raises(KeyboardInterrupt):
        voiceover.synthesize("hello", None, None, PRESETS["pr"])
    assert not list(cache.glob("*.part"))
