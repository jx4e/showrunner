"""New wording in the app, without the page: what it costs, and that only an agreement spends."""
import json
import threading
import time

import pytest
from test_renders import wait_for
from test_video_editor import ask, file, make, state, url  # noqa: F401

from showrunner import cli, paths
from showrunner.app import movement, video_editor
from showrunner.recording import saved, voiceover

VOICE = ("test-voice", "test-model")
B = "Beta comes second."  # as in conftest.py, 18 characters; a has 31 and c 18


@pytest.fixture
def real(keep, voice, url):  # noqa: F811
    """The address of a real recording's editor."""
    keep(dry_run=False, voice=VOICE)
    return url


def settled(url, kind="real"):  # noqa: F811
    wait_for(lambda: not state(url, kind)["working"])
    return state(url, kind)


def reword(url, key, text, kind="real"):  # noqa: F811
    code, answer = make(url, [["narration", key], text], kind=kind)
    assert code == 200, answer
    return answer


def post(url, what, body, kind="real"):  # noqa: F811
    return ask(f"{url}edit/shown/{kind}/{what}", body)


def rendered(url, allowed=0):  # noqa: F811
    code, answer = post(url, "render", {"allowed": allowed})
    assert code == 200, answer
    wait_for(lambda: not state(url, "real")["render"]["running"], 90)
    return state(url, "real")["render"]


def line(answer, key):
    return next(x for x in answer["lines"] if x["key"] == key)


def test_typing_and_looking_are_free_and_say_the_cost(real, voice, file, capsys):  # noqa: F811
    before = settled(real)
    assert before["speech"] == {"characters": 0, "rows": [], "problem": ""}
    assert line(before, "a")["characters"] == 0 and line(before, "a")["sound"]
    for text in ("A", "Al", "Alpha."):
        answer = reword(real, "a", text)
    assert json.loads(file.read_text()) == {"narration": {"a": "Alpha."}}
    assert answer["speech"]["characters"] == 24 and answer["speech"]["rows"] == [
        {"key": "a", "characters": 6, "isNew": True},
        {"key": "b", "characters": 18, "isNew": False}]
    a, b = line(answer, "a"), line(answer, "b")
    assert (a["text"], a["recorded"]) == ("Alpha.", "Alpha is the first line of all.")
    assert a["isEstimate"] and a["length"] == 1.0 and not a["sound"] and a["characters"] == 6
    assert not b["isEstimate"] and b["sound"].startswith("/edit/shown/real/sound/1")  # as recorded
    assert cli.main(["timeline", "shown"]) == 0
    assert "to generate: 24 characters" in capsys.readouterr().out
    answer = reword(real, "a", None)
    assert not file.exists() and answer["speech"]["characters"] == 0
    assert voice.said == []


@pytest.mark.parametrize("body", [{}, {"allowed": 0}, {"allowed": 23}])
def test_a_render_refuses_without_an_agreement_to_all_of_it(real, voice, body):
    reword(real, "a", "Alpha.")
    mp4 = paths.MEDIA_DIR / "demos" / "shown" / "shown.mp4"
    mp4.write_bytes(b"old")
    assert "than you agreed to" in rendered(real, **body)["error"]
    assert mp4.read_bytes() == b"old" and voice.said == []


@pytest.mark.parametrize("allowed", [-1, 1.5, True, "99", None, [99]])
def test_an_agreement_is_a_number(real, voice, allowed):
    reword(real, "a", "Alpha.")
    for what in ("render", "speak"):
        code, answer = post(real, what, {"allowed": allowed, "line": "a"})
        assert code == 400 and "number of characters" in answer["error"]
    assert voice.said == []


def test_listening_pays_for_that_line_and_rendering_for_the_rest(real, voice):
    voice.tell(seconds={"Alpha.": 1.3})
    reword(real, "a", "Alpha.")
    code, answer = post(real, "speak", {"line": "a", "allowed": 5})
    assert code == 400 and "than you agreed to" in answer["error"] and voice.said == []
    code, answer = post(real, "speak", {"line": "a", "allowed": 6})
    assert code == 200 and voice.said == ["Alpha."]
    a = line(answer, "a")
    assert not a["isEstimate"] and a["length"] == pytest.approx(1.3, abs=0.06)
    assert answer["speech"]["characters"] == 18
    assert a["sound"] in [x["url"] for x in answer["plan"]["sounds"]]
    assert ask(real + a["sound"][1:].replace(".mp3", ".nope"))[0] == 404
    assert post(real, "speak", {"line": "a", "allowed": 0})[0] == 200  # it is cached
    assert rendered(real, 18)["error"] == ""
    assert voice.said == ["Alpha.", B]
    assert rendered(real)["error"] == "" and len(voice.said) == 2
    answer = reword(real, "a", "Alpha!")  # b hasn't been spoken beside this
    assert answer["speech"]["characters"] == 24


def test_a_dry_run_never_generates(real, keep, voice, monkeypatch):
    keep()
    answer = reword(real, "a", "Alpha.", "dry")
    assert answer["speech"]["characters"] == 0 and line(answer, "a")["length"] == 1.0
    code, answer = post(real, "speak", {"line": "a", "allowed": 99}, "dry")
    assert code == 400 and "dry run never generates" in answer["error"]
    assert post(real, "render", {"allowed": 99}, "dry")[0] == 400
    assert post(real, "render", {}, "dry")[0] == 200
    wait_for(lambda: not state(real)["render"]["running"], 90)
    assert state(real)["render"]["error"] == ""
    monkeypatch.setenv("SHOWRUNNER_DRY_RUN", "1")
    assert "SHOWRUNNER_DRY_RUN is set" in state(real, "real")["speech"]["problem"]
    for what in ("speak", "render"):
        code, answer = post(real, what, {"line": "a", "allowed": 99})
        assert code == 400 and "SHOWRUNNER_DRY_RUN is set" in answer["error"]
    assert voice.said == []


def test_an_old_recording_says_why_it_cannot_be_reworded(keep, voice, url):  # noqa: F811
    keep(dry_run=False)
    answer = reword(url, "a", "Alpha.")
    assert "didn't keep which voice" in answer["speech"]["problem"]
    code, answer = post(url, "speak", {"line": "a", "allowed": 99})
    assert code == 400 and "didn't keep which voice" in answer["error"] and voice.said == []


QUOTA = [401, {"detail": {"status": "quota_exceeded", "message": "You have 3 credits remaining."}}]


@pytest.mark.parametrize("fails,words", [
    (QUOTA, "enough ElevenLabs credits left. It said: You have 3 credits remaining"),
    ([401, {"detail": {"status": "invalid_api_key", "message": "no"}}],
     "didn't accept the API key"),
    ([500, "<html>"], "problem of its own"),
    ([422, {"detail": [{"loc": ["x"]}]}], "refused. It said: status 422"),
    ("network", "couldn't be reached"), ("header", "can't be a key")])
def test_when_generating_fails_all_is_as_it_was(real, voice, fails, words):
    mp4 = paths.MEDIA_DIR / "demos" / "shown" / "shown.mp4"
    mp4.write_bytes(b"old")
    reword(real, "a", "Alpha.")
    voice.tell(fails={B: fails})
    error = rendered(real, 24)["error"]
    assert words in error and "headers" not in error and "Illegal" not in error
    assert "narration of 'b'" in error and "doesn't pay for that twice" in error
    assert mp4.read_bytes() == b"old" and len(list(voiceover.CACHE_DIR.iterdir())) == 1
    assert state(real, "real")["speech"]["characters"] == 18  # a is paid for, and kept
    reword(real, "a", "Alpha!")
    voice.tell(fails={"Alpha!": fails, "(credits)": fails})
    code, answer = post(real, "speak", {"line": "a", "allowed": 6})
    assert code == 400 and words in answer["error"]
    code, balance = ask(real + "credits", {})
    assert code == 200 and balance["left"] is None and words in balance["why"]
    assert voice.KEY not in json.dumps([error, answer, balance, state(real, "real")])


def test_without_a_key_it_says_where_to_put_it(real, voice, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    reword(real, "a", "Alpha.")
    for error in (rendered(real, 24)["error"],
                  post(real, "speak", {"line": "a", "allowed": 6})[1]["error"]):
        assert "ELEVENLABS_API_KEY not set; add to" in error and ".env" in error
    assert voice.said == []


def test_the_balance_is_only_asked_for_when_it_is_asked_for(real, voice):
    reword(real, "a", "Alpha.")
    for _ in range(3):
        state(real, "real")
    assert voice.said == []
    assert ask(real + "credits", {})[1] == {"left": 9000, "why": ""}
    assert ask(real + "credits")[0] == 404  # other sites can make a browser get an address


def test_two_cannot_pay_for_the_same_line(real, voice):
    reword(real, "a", "Alpha.")
    with saved.making(paths.MEDIA_DIR / "demos" / "shown"):  # as a render does
        code, answer = post(real, "speak", {"line": "a", "allowed": 6})
    assert code == 400 and "already being recorded or rendered" in answer["error"]
    assert voice.said == []


def test_the_footage_is_decoded_once_and_nobody_waits_for_it(real, monkeypatch):
    looked, go = [], threading.Event()

    def slowly(raw, start, end):
        looked.append((start, end))
        go.wait(30)
        return []

    monkeypatch.setattr(movement, "find_movement", slowly)
    began = time.monotonic()
    assert reword(real, "a", "Alpha.")["working"]
    for text in ("Alpha is", "Alpha is it", "Alpha is not it"):
        assert reword(real, "a", text)["working"]
    assert time.monotonic() - began < 10
    go.set()
    settled(real)
    assert line(reword(real, "a", "Alpha."), "a")["removed"] > 0.3
    reword(real, "a", "It is a great deal longer than what was said before it was changed to this.")
    assert not state(real, "real")["working"] and len(looked) == 1


def test_says_what_the_video_does_about_the_new_length(real):
    """What moves in this footage always does, apart from on slides, which cover it."""
    reword(real, "c", "Gamma.")
    reword(real, "b", "one two three four five six seven eight nine ten")  # 3.85 s, and was 1.8
    c, b = (line(settled(real), key) for key in "cb")
    assert c["length"] == 1.0 and c["removed"] == pytest.approx(1.5, abs=0.05) and not c["held"]
    assert b["held"] == pytest.approx(2.1, abs=0.05) and not b["heldOnSlide"]
    assert b["warning"].startswith("the picture stands still") and "record again" in b["warning"]
    reword(real, "c", "one two three four five six seven eight nine ten")
    c = line(settled(real), "c")
    assert c["heldOnSlide"] and not c["warning"]


def test_a_hold_after_a_line_that_is_cut_out_is_for_the_line_before_it(real):
    code, answer = make(real, [["cuts"], [{"from": 9.0, "to": 10.8}]], kind="real")  # all of b
    assert code == 200, answer
    reword(real, "a", " ".join(["word"] * 24))
    answer = settled(real)
    (hold,) = answer["plan"]["holds"]
    a, b = line(answer, "a"), line(answer, "b")
    assert hold["at"] > 10.8 and a["held"] == hold["seconds"] > 0.5 and a["warning"]
    assert b["isCut"] and not b["held"]


def test_audio_that_cannot_be_read_is_said(real, voice):
    reword(real, "a", "Alpha.")
    post(real, "speak", {"line": "a", "allowed": 6})
    [path] = voiceover.CACHE_DIR.iterdir()
    path.write_bytes(b"nothing")
    code, answer = ask(real + "edit/shown/real/state")
    assert code == 400 and f"{path} isn't audio" in answer["error"]


def test_the_key_is_taken_out_of_any_message(voice):
    assert voiceover.why_failed(ValueError(f"bad {voice.KEY}!")) == "bad (the API key)!"


def test_no_test_can_reach_the_real_elevenlabs(monkeypatch):
    import elevenlabs

    assert "fake_voice" in elevenlabs.__file__
    with pytest.raises(RuntimeError, match="a test tried"):
        elevenlabs.ElevenLabs()
    assert video_editor.credits_left()["left"] is None
