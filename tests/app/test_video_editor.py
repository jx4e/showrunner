"""What the page can do to the edits file, without the page."""
import json
import urllib.error
import urllib.request

import pytest

from showrunner import cli, paths
from showrunner.app.server import serve_app
from showrunner.app.video_editor import change
from showrunner.recording import edits, saved
from showrunner.themes.theme import create_theme
from showrunner.video.callouts import Callout, Element, Steps
from showrunner.video.marks import Spotlight

ZERO = 0.51  # as in conftest.py


@pytest.fixture
def url(home):
    with serve_app() as url:
        yield url


@pytest.fixture
def file(home):
    return paths.DEMOS_DIR / "shown.edits.json"


def ask(url, body=None, **headers):
    headers = {"Origin": "/".join(url.split("/")[:3])} | headers
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers)) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        text = e.read()
        return e.code, json.loads(text) if text.startswith(b"{") else {}


def state(url, kind="dry"):
    code, answer = ask(f"{url}edit/shown/{kind}/state")
    assert code == 200, answer
    return answer


def make(url, *changes, kind="dry", version=None):
    version = version or state(url, kind)["version"]
    return ask(f"{url}edit/shown/{kind}/change", {"changes": changes, "version": version})


@pytest.mark.parametrize("before,at,value,after", [
    ({}, ["captions", "a"], "Hi", {"captions": {"a": "Hi"}}),
    ({"captions": {"a": "Hi"}}, ["captions", "a"], None, {}),
    ({"captions": {"a": "Hi", "b": ""}}, ["captions", "a"], None, {"captions": {"b": ""}}),
    ({}, ["captions", "a"], None, {}),
    ({}, ["cuts", None], {"from": 1, "to": 2}, {"cuts": [{"from": 1, "to": 2}]}),
    ({"cuts": [{"from": 1, "to": 2}, {"from": 3, "to": 4}]}, ["cuts", {"to": 4, "from": 3.0}],
     None, {"cuts": [{"from": 1, "to": 2}]}),
    ({"zooms": {"a/zoom1": {"offset": 1, "scale": 2}}}, ["zooms", "a/zoom1", "scale"], 3,
     {"zooms": {"a/zoom1": {"offset": 1, "scale": 3}}}),
    ({"theme": "x", "later": [1]}, ["theme"], None, {"later": [1]})])
def test_change_touches_only_one_place(before, at, value, after):
    change(before, at, value)
    assert before == after


def test_everything_that_can_be_changed_is_written_where_the_cli_reads_it(url, keep, file, capsys):
    keep()
    create_theme("acme")
    for changes in ([[["captions", "a"], "Better."]], [
            [["slides", "(start)/slide1", "component"], "title"],
            [["slides", "(start)/slide1", "settings", "heading"], "New"]], [
            [["zooms", "a/zoom1", "scale"], 3], [["zooms", "a/zoom1", "x"], 900]], [
            [["cuts", None], {"from": 5.5, "to": 7}]], [[["theme"], "acme"]]):
        code, answer = make(url, *changes)
        assert code == 200 and not answer.get("conflict"), answer
    assert json.loads(file.read_text()) == {
        "captions": {"a": "Better."},
        "slides": {"(start)/slide1": {"component": "title", "settings": {"heading": "New"}}},
        "zooms": {"a/zoom1": {"scale": 3, "x": 900}}, "cuts": [{"from": 5.5, "to": 7}],
        "theme": "acme"}
    assert answer["lines"][0]["caption"] == "Better."
    assert answer["slides"][0]["fields"][0]["value"] == "New"
    assert answer["theme"]["chosen"] == "acme"
    assert cli.main(["timeline", "shown", "--dry-run"]) == 0
    out = capsys.readouterr()
    assert "Better." in out.out and "scale 3" in out.out and "cut until 7.00" in out.out
    assert out.err == ""


def test_what_the_page_has_no_control_for_stays(url, keep, file):
    keep()
    file.write_text('{"slides": {"c/slide1": {"component": "bullets", "steps": [null, 1.5]}},'
                    ' "zooms": {"a/zoom1": {"offset": 2, "seconds": 0.3, "scale": 3}}}')
    make(url, [["zooms", "a/zoom1", "scale"], 1.5])
    make(url, [["slides", "c/slide1", "component"], "bullets"],
         [["slides", "c/slide1", "settings", "heading"], "Été"])
    assert json.loads(file.read_text()) == {
        "slides": {"c/slide1": {"component": "bullets", "steps": [None, 1.5],
                                "settings": {"heading": "Été"}}},
        "zooms": {"a/zoom1": {"offset": 2, "seconds": 0.3, "scale": 1.5}}}
    assert "Été" in file.read_text()  # readable, not escaped
    make(url, [["slides", "c/slide1", "settings", "heading"], None])
    assert json.loads(file.read_text())["slides"] == {
        "c/slide1": {"component": "bullets", "steps": [None, 1.5]}}


def test_resetting_the_last_field_removes_the_slide(url, keep, file):
    keep()
    at = ["slides", "(start)/slide1"]
    make(url, [[*at, "component"], "title"], [[*at, "settings", "heading"], "New"])
    make(url, [[*at, "settings", "heading"], None])
    assert not file.exists()


def test_undo_redo_and_back_to_the_original(url, keep, file):
    keep()
    make(url, [["captions", "a"], "One"])
    make(url, [["captions", "b"], "Two"])
    full = file.read_bytes()
    base = url + "edit/shown/dry/"
    _, answer = ask(base + "reset", {})
    assert not file.exists() and answer["undo"] and not answer["edited"]
    ask(base + "undo", {})
    assert file.read_bytes() == full
    _, answer = ask(base + "undo", {})
    assert json.loads(file.read_text()) == {"captions": {"a": "One"}} and answer["redo"]
    ask(base + "redo", {})
    assert file.read_bytes() == full
    ask(base + "undo", {})
    _, answer = make(url, [["captions", "c"], "Three"])
    assert not answer["redo"]
    ask(base + "undo", {}), ask(base + "undo", {})
    assert not file.exists()
    assert ask(base + "undo", {})[1]["undo"] is False


def test_typing_is_one_step_to_undo(url, keep, file):
    keep()
    for text in ("B", "Be", "Bet"):
        make(url, [["captions", "a"], text])
    ask(url + "edit/shown/dry/undo", {})
    assert not file.exists()


def test_each_thing_added_is_a_step_to_undo_but_adjusting_it_is_one(url, keep, file):
    keep()
    base, first = url + "edit/shown/dry/", {"line": "a", "offset": 1, "scale": 2}
    second = {"line": "b", "offset": 1, "scale": 2}
    make(url, [["add_zooms", None], first])
    make(url, [["add_zooms", None], second])
    for scale in (2.1, 2.2, 2.3):
        make(url, [["add_zooms", second], second := second | {"scale": scale}])
    make(url, [["add_zooms", second], None])
    for left in ([first, second], [first, second | {"scale": 2}], [first]):
        ask(base + "undo", {})
        assert json.loads(file.read_text()) == {"add_zooms": left}
    ask(base + "undo", {})
    assert not file.exists()
    make(url, [["cuts", None], {"from": 5.5, "to": 6}])
    make(url, [["cuts", None], {"from": 7, "to": 8}])
    ask(base + "undo", {})
    assert json.loads(file.read_text()) == {"cuts": [{"from": 5.5, "to": 6}]}


def test_a_file_changed_elsewhere_is_not_overwritten(url, keep, file):
    keep()
    _, mine = make(url, [["captions", "a"], "Mine"])
    file.write_text('{"captions": {"a": "Theirs", "b": "Also theirs"}}')
    _, answer = make(url, [["captions", "a"], "Mine again"], version=mine["version"])
    assert answer["conflict"] and "Theirs" in file.read_text() and "Mine" not in file.read_text()
    assert not answer["undo"]  # that would discard theirs
    _, answer = make(url, [["captions", "a"], "Mine again"], version=answer["version"])
    assert json.loads(file.read_text())["captions"] == {"a": "Mine again", "b": "Also theirs"}


def test_a_cut_changed_elsewhere_is_not_mistaken_for_another(url, keep, file):
    keep()
    file.write_text('{"cuts": [{"from": 0, "to": 1}, {"from": 5.5, "to": 7}]}')
    code, answer = make(url, [["cuts", {"from": 6, "to": 7}], None])
    assert code == 400 and "changed or removed somewhere else" in answer["error"]
    assert len(json.loads(file.read_text())["cuts"]) == 2


@pytest.mark.parametrize("changes,message", [
    ([[["cuts", None], {"from": 3, "to": 6}]], "it would chop through the narration of 'a'"),
    ([[["cuts", None], {"from": 7, "to": 6}]], "backwards"),
    ([[["add_zooms", None], {"line": "(start)", "offset": 1, "scale": 2}]],
     "a slide covers the app"),
    ([[["theme"], "nope"]], "no theme 'nope'"),
    ([[["theme"], "../x"]], "theme must be the name of a theme"),
    ([[["slides"], ["x"]]], "slides must"),
    ([[["slides", "(start)/slide1"], {"component": "title", "settings": {"heading": 3}}]],
     "heading must be text")])
def test_a_change_that_would_do_nothing_or_harm_is_refused(url, keep, file, changes, message):
    keep()
    code, answer = make(url, *changes)
    assert code == 400 and message in answer["error"]
    assert not file.exists()


def test_what_no_longer_fits_can_be_removed(url, keep, file):
    keep()
    file.write_text('{"captions": {"gone": "x"}, "cuts":'
                    ' [{"from": 3, "to": 4}, {"from": 6, "to": 7}]}')
    found = state(url)
    assert [x["at"] for x in found["skipped"]] == [["captions", "gone"],
                                                  ["cuts", {"from": 3, "to": 4}]]
    assert found["cuts"] == [{"from": 6, "to": 7}]
    for x in found["skipped"]:
        assert make(url, [x["at"], None])[0] == 200
    assert json.loads(file.read_text()) == {"cuts": [{"from": 6, "to": 7}]}


def test_an_invalid_file_gives_the_same_message_as_the_cli(url, keep, file, capsys):
    keep()
    file.write_text('{"captions": {"a": 3}}')
    assert cli.main(["render", "shown", "--dry-run"]) == 2
    assert state(url)["problem"] == capsys.readouterr().err.removeprefix("showrunner: ").strip()
    for what, body in (("change", {"changes": [[["theme"], "default"]], "version": "x"}),
                       ("render", {})):
        code, answer = ask(f"{url}edit/shown/dry/{what}", body)
        assert code == 400 and "'a' must be text" in answer["error"]
    assert file.read_text() == '{"captions": {"a": 3}}'
    ask(url + "edit/shown/dry/reset", {})
    assert not file.exists()
    assert ask(url + "edit/shown/dry/undo", {})[1]["problem"]


def test_dry_and_real_share_the_file_and_what_fits_only_one_is_said(url, keep, file):
    keep()
    lines = [saved.Line("a", "Alpha.", 1.0, 8.0)]
    keep(dry_run=False, lines=lines, slides=[], zooms=[], marks=[])
    _, answer = make(url, [["cuts", None], {"from": 5.5, "to": 7}])
    [other] = answer["others"]
    assert other["kind"] == "real" and "chop through the narration of 'a'" in other["skipped"][0]
    assert state(url, "real")["skipped"]
    assert ask(url + "edit/shown/real/undo", {})[1]["edited"] is False


def test_says_why_a_video_cannot_be_edited(url, keep, home):
    out_dir = keep()
    (out_dir / "shown.mp4").write_bytes(b"x")
    data = out_dir / "recording.dry" / saved.DATA

    def why():
        [demo] = ask(url + "demos")[1:]
        return demo[0]["edit"]

    assert why()["dry"] == ""
    assert "wasn't kept" in why()["real"] and "record the demo again" in why()["real"]
    good = data.read_text()
    data.write_text(good.replace(f'"format": {saved.FORMAT}', '"format": 1'))
    assert why()["dry"].startswith("its recording was made by a different version of showrunner")
    data.write_text(f'{{"format": {saved.FORMAT}}}')
    assert "damaged" in why()["dry"]
    data.write_text("[")
    assert "damaged" in why()["dry"]
    assert ask(url + "edit/shown/real/state")[0] == 400


def test_a_demo_recorded_by_path_is_not_edited_without_its_own_edits(url, keep, file, tmp_path):
    """Its edits are beside its script, where the CLI uses them."""
    ours, script = paths.DEMOS_DIR / "shown.py", tmp_path / "my proj" / "shown.py"
    script.parent.mkdir()
    script.write_text("")
    ours.write_text("")  # another demo with its name
    keep()
    make(url, [["captions", "a"], "Ours"])
    keep(script=script)
    for what in ("change", "undo", "reset", "render"):
        body = {"changes": [[["captions", "a"], "x"]], "version": "none"}
        code, answer = ask(f"{url}edit/shown/dry/{what}", body)
        assert code == 400 and f"render '{script}' --dry-run`" in answer["error"], what
        assert str(edits.file_for(script)) in answer["error"]
    assert json.loads(file.read_text()) == {"captions": {"a": "Ours"}}
    assert ask(url + "demos")[1][0]["edit"]["dry"].startswith("it was recorded from")
    script.unlink()  # moved to the demos folder
    assert state(url)["lines"][0]["caption"] == "Ours"


def test_an_older_recording_needs_its_script_in_the_demos_folder(url, keep):
    keep(script=None)
    code, answer = ask(url + "edit/shown/dry/state")
    assert code == 400 and "doesn't say where its script is" in answer["error"]
    (paths.DEMOS_DIR / "shown.py").write_text("")
    assert state(url)["lines"]


def test_the_sample_can_be_edited(url, keep):
    """`selftest` records it by path, but under another name, which is what its edits go by."""
    keep(name="selftest", script=paths.EXAMPLE_DEMO)
    assert ask(url + "edit/selftest/dry/state")[0] == 200


def test_nothing_outside_the_folders_is_read_or_written(url, keep, home, tmp_path):
    out_dir = keep()
    out_dir.rename(home / "outside")
    (paths.MEDIA_DIR / "demos" / "linked").symlink_to(home / "outside")
    keep(name="away")
    (home / "secret.edits.json").write_text("{}")
    (paths.DEMOS_DIR / "away.edits.json").symlink_to(home / "secret.edits.json")
    keep(name="script")
    (home / "script.py").write_text("")
    (paths.DEMOS_DIR / "script.py").symlink_to(home / "script.py")
    body = {"changes": [[["captions", "a"], "x"]], "version": "none"}
    for name in ("..", "%2e%2e", "..%2foutside", "..%2f..%2foutside", ".", "", "linked", "away",
                 "script", "nope", "%00"):
        for kind in ("dry", "real", "raw"):
            assert ask(f"{url}edit/{name}/{kind}/state")[0] in (400, 404), name
            for what in ("change", "render", "reset", "undo"):
                assert ask(f"{url}edit/{name}/{kind}/{what}", body)[0] == 400, name
            assert ask(f"{url}edit/{name}/{kind}/raw")[0] == 404, name
            assert ask(f"{url}edit/{name}/{kind}/sound/0")[0] == 404, name
    assert (home / "secret.edits.json").read_text() == "{}"
    assert sorted(p.name for p in home.iterdir()) == [
        "demos", "media", "outside", "script.py", "secret.edits.json"]
    for path in ("overlay/default/0/..", "overlay/default/0/nope", "component/nope.css",
                 "component/..%2f..%2fweb.css"):
        assert ask(url + path)[0] == 404


@pytest.mark.parametrize("what", ["change", "undo", "redo", "reset", "render", "cancel"])
def test_other_websites_cannot_edit(url, keep, file, what):
    keep()
    body = {"changes": [[["captions", "a"], "x"]], "version": "none"}
    for headers in ({"Origin": "https://evil.example"}, {"Host": "evil.example"}):
        assert ask(f"{url}edit/shown/dry/{what}", body, **headers)[0] == 403
        assert ask(f"{url}edit/shown/dry/state", **headers)[0] == 403
        assert ask(f"{url}edit/shown/dry/raw", **headers)[0] == 403
    assert not file.exists()
    assert ask(url + "steps", {}, Origin="https://evil.example")[0] == 403


def test_a_name_with_spaces(url, keep):
    keep(name="bulk & export")
    code, _ = ask(url + "edit/bulk%20%26%20export/dry/change",
                  {"changes": [[["captions", "a"], "x"]], "version": "none"})
    assert code == 200 and edits.load(paths.DEMOS_DIR / "bulk & export.edits.json").captions


def test_opens_and_counts_spotlights_and_steps(url, keep, file):
    at, box = (ZERO + 5, ZERO + 7), (700, 400, 300, 200)
    keep(spotlights=[Spotlight(*box, *at), Spotlight(*box, ZERO + 9.2, ZERO + 10)],
         steps=[Steps([Element(*box), Element(0, 0, 10, 10)], *at)])
    assert state(url)["unseen"] == {"callouts": 0, "spotlights": 2, "steps": 1, "narration": []}
    file.write_text(json.dumps({"spotlights": {"a/spotlight1": {"remove": True}},
                                "steps": {"a/steps1": {"remove": True}}}))
    now = state(url)
    assert now["unseen"] == {"callouts": 0, "spotlights": 1, "steps": 0, "narration": []}
    assert now["skipped"] == [] and now["problem"] == ""


def test_says_what_the_preview_leaves_out(url, keep, file):
    """New wording and callouts are in the video, but the page can't show or change them yet."""
    callouts = [Callout("One", 700, 400, 300, 200, ZERO + 5, ZERO + 7),
                Callout("Two", 700, 400, 300, 200, ZERO + 9.2, ZERO + 10)]
    keep(callouts=callouts)
    assert state(url)["unseen"] == {"callouts": 2, "spotlights": 0, "steps": 0,
                                    "narration": []}
    before = state(url)["plan"]
    file.write_text(json.dumps({"narration": {"a": "Other words.", "gone": "Hi."},
                                "callouts": {"a/callout1": {"remove": True}}}))
    now = state(url)
    assert now["unseen"] == {"callouts": 1, "spotlights": 0, "steps": 0, "narration": ["a"]}
    assert [x["what"] for x in now["skipped"]] == [
        "narration 'gone': there is no narration line 'gone'"]
    assert now["lines"][0]["text"] == now["lines"][0]["caption"] == "Other words."
    assert now["plan"]["keep"] == before["keep"] and len(now["zooms"]) == 2
    code, _ = make(url, [["captions", "b"], "Second."])
    assert code == 200 and json.loads(file.read_text())["narration"]["a"] == "Other words."


def test_image_slides_can_be_reworded_but_their_images_cannot_change(url, keep, file, pictured):
    keep(slides=pictured)
    now = state(url)
    fields = [[(x["name"], x["value"]) for x in slide["fields"]] for slide in now["slides"]]
    assert fields == [[("heading", "How"), ("flow", ["Browser -> API", "API -> Email"])],
                      [("heading", ""), ("labels", ["Before", "After"]), ("values", [])],
                      [("caption", "Acme")]]
    assert [x["hasImages"] for x in now["slides"]] == [False, True, True]
    at = ["slides", "c/slide1"]
    for name, value in (("file", "other.png"), ("file", "../../../.env")):
        code, answer = make(url, [[*at, "component"], "image"], [[*at, "settings", name], value])
        assert code == 400 and "change it in the demo script and record again" in answer["error"]
    assert not file.exists()
    code, _ = make(url, [[*at, "component"], "image"], [[*at, "settings", "caption"], "Hi"])
    assert code == 200 and json.loads(file.read_text())["slides"]["c/slide1"]["settings"] == {
        "caption": "Hi"}


def test_only_the_images_of_the_recording_are_served(url, keep, pictured):
    out_dir = keep(slides=pictured)
    keep(name="other")
    [address] = [x["draw"]["settings"]["file"] for x in state(url)["plan"]["overlays"]
                 if x["id"] == "c/slide1"]
    with urllib.request.urlopen(url + address[1:]) as r:
        assert r.read() == (out_dir / "recording.dry" / "logo.svg").read_bytes()
        assert r.headers["Content-Security-Policy"] == "sandbox"  # its script, opened as a page
    folder = address[1:].rpartition("/")[0]
    with urllib.request.urlopen(f"{url}{folder}/old.png") as r:
        assert r.status == 200
    (out_dir / "recording.dry" / "extra.png").write_bytes(b"x")
    for name in ("raw.mp4", "recording.json", "extra.png", "..%2f..%2fshown.py", "%2fetc%2fpasswd"):
        assert ask(f"{url}{folder}/{name}")[0] == 404, name
    assert ask(url + address[1:].replace("shown", "other"))[0] == 404
    assert ask(url + address[1:], Origin="https://evil.example")[0] == 403
