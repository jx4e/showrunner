import pytest

from showrunner.recording import edits, reword, voiceover
from showrunner.recording.saved import Line, Recording
from showrunner.recording.voiceover import Preset

NARRATION = [("a", "Alpha."), ("b", "Beta."), ("c", "Gamma."), ("d", "Delta.")]
VOICE = Preset("voice", "model")


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(voiceover, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(voiceover, "audio_duration", lambda path: 9.0)
    return tmp_path


def test_a_new_wording_speaks_its_neighbours_again_too():
    rows = reword.spoken_again(NARRATION, {"b": "Better."})
    assert rows == [("a", "Alpha.", None, "Better."), ("b", "Better.", "Alpha.", "Gamma."),
                    ("c", "Gamma.", "Better.", "Delta.")]
    assert reword.spoken_again(NARRATION, {"b": "Beta.", "gone": "x"}) == []


def test_a_line_that_is_cut_out_costs_nothing(tmp_path):
    lines = [Line(key, text, 1.0 + 3 * i, 2.0) for i, (key, text) in enumerate(NARRATION)]
    recording = Recording(raw=None, trim_start=1.0, end=13.0, lines=lines)
    changes = edits.Edits(None, cuts=[{"from": 6, "to": 8}], narration={"b": "Better."})
    assert [x[0] for x in edits.to_speak(recording, changes)] == ["a", "b"]


def test_only_what_is_not_cached_is_counted_and_the_cost_says_why():
    wording = {"b": "Better."}
    rows = reword.spoken_again(NARRATION, wording)
    voiceover.cache_path(*rows[0][1:], VOICE).write_bytes(b"")
    new = reword.missing(rows, VOICE)
    assert reword.cost(new, wording) == (
        "13 characters of your ElevenLabs credits ('b' 7; 'c' 6 beside the new wording, spoken "
        "again to keep the tone the same)")


def test_stops_unless_the_cost_was_agreed_to(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    rows = reword.spoken_again(NARRATION, {"b": "Better."})
    for allowed in (0, 18):
        with pytest.raises(reword.NeedsGoAhead, match="--generate 19$"):
            reword.check_allowed(rows, VOICE, allowed, "x")
    reword.check_allowed(rows, VOICE, 19, "x")
    reword.check_allowed([], VOICE, 0, "x")
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    with pytest.raises(voiceover.MissingSettings):
        reword.check_allowed(rows, VOICE, 19, "x")


def test_estimates_only_the_lines_with_new_words():
    wording = {"b": "one two three four five six seven eight nine ten one two three"}
    rows = reword.spoken_again(NARRATION, wording)
    assert reword.estimate(rows, wording, None) == {"b": (None, 5.0)}
    cached = voiceover.cache_path(*rows[0][1:], VOICE)
    cached.write_bytes(b"")
    assert reword.estimate(rows, wording, VOICE) == {"a": (cached, 9.0), "b": (None, 5.0)}
