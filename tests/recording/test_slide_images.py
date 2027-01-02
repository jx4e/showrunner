"""The images of a demo's slides: found before recording, and copied into the recording."""
import json
import shutil

import pytest
from PIL import Image

from showrunner import cli, paths
from showrunner.components.component import ComponentError
from showrunner.recording import edits, runner, saved
from showrunner.recording.saved import Recording
from showrunner.video.overlays import Slide


def write(tmp_path, body, url="http://127.0.0.1:1"):
    script = tmp_path / "shown.py"
    script.write_text(f"""
NARRATION = [("a", "Hello there.")]
DEMO = {{"base_url": {url!r}}}
def setup(demo): demo.page.goto("/index.html")
def run(demo):
    with demo.voiceover("a"): pass
    {body}
""")
    return script


@pytest.mark.parametrize("call", [
    'demo.slide("image", file="img/gone.png")',
    'if 0: demo.slide("compare", images=["ok.png", "img/gone.png"])'])
def test_a_missing_image_is_found_before_anything_else(tmp_path, monkeypatch, capsys, call):
    """Before the app is looked for, the browser starts or any audio is paid for."""
    monkeypatch.setattr(paths, "MEDIA_DIR", tmp_path / "media")
    monkeypatch.setattr(cli, "_check_cost", lambda *a: pytest.fail("audio first"))
    Image.new("RGB", (5, 5)).save(tmp_path / "ok.png")
    script = write(tmp_path, call)
    for more in ([], ["--dry-run"]):
        assert cli.main(["record", str(script), *more]) == 2
        err = capsys.readouterr().err
        assert f"there is no image file {tmp_path / 'img/gone.png'}" in err
        assert "Traceback" not in err


def test_only_images_written_out_in_slides_are_looked_for(tmp_path):
    script = write(tmp_path, """
    name = "x.png"
    demo.slide("image", file=name, caption="caption.png")
    demo.slide(name, file="a.png"); demo.slide("title", heading="b.png"); other("image", file="c.png")
    demo.slide("image", file="d.png"); demo.slide("compare", images=["e.png", "f.png"])
    demo.slide("compare", values=["g.png", "h.png"])""")
    assert sorted(x.name for x in runner.images_named(script)) == ["d.png", "e.png", "f.png"]
    wrong = write(tmp_path, 'demo.slide("compare", images="a.png")')
    with pytest.raises(ComponentError, match="images must be a list of image files, got 'a.png'"):
        runner.load_demo(wrong)


def test_a_damaged_image_stops_it_before_the_demo_runs(tmp_path, site_url):
    (tmp_path / "cut.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    script = write(tmp_path, 'demo.slide("image", file="cut.png")', site_url)
    script.write_text(script.read_text().replace("demo.page.goto", "1 / 0; demo.page.goto"))
    with pytest.raises(ComponentError, match="cut.png can't be shown"):
        runner.record(script, tmp_path / "out", dry_run=True)


# ---- The copies in the recording

@pytest.fixture
def home(tmp_path, monkeypatch):
    for name, folder in (("DEMOS_DIR", "demos"), ("MEDIA_DIR", "media"), ("THEMES_DIR", "themes")):
        monkeypatch.setattr(paths, name, tmp_path / folder)
    paths.DEMOS_DIR.mkdir()
    return paths.DEMOS_DIR


def test_the_recording_has_its_own_images(home, site_url, capsys):
    """Named relative to the script, in any folder, and even if the demo deletes them."""
    for folder, color in (("one", "#f00"), ("two", "#00f")):
        (home / folder).mkdir()
        Image.new("RGB", (900, 600), color).save(home / folder / "shot.PNG", "PNG")
    write(home, """demo.slide("image", file="one/shot.PNG", seconds=0.5)
    demo.slide("compare", images=["one/shot.PNG", "two/shot.PNG"], seconds=1)
    import shutil, pathlib
    for x in ("one", "two"): shutil.rmtree(pathlib.Path(__file__).parent / x)""", site_url)
    assert cli.main(["record", "shown", "--dry-run"]) == 0
    folder = paths.MEDIA_DIR / "demos" / "shown" / "recording.dry"
    kept = saved.load(folder)
    assert [x.settings for x in kept.slides] == [
        {"file": "shot.png"}, {"images": ["shot.png", "shot-2.png"]}]
    assert [[y.name for y in x.images] for x in kept.slides] == [
        ["shot.png"], ["shot.png", "shot-2.png"]]
    assert all(y.parent == folder and y.is_file() for x in kept.slides for y in x.images)
    data = (folder / saved.DATA).read_text()
    assert json.loads(data)["slides"][0]["images"] == ["shot.png"]

    capsys.readouterr()
    assert cli.main(["render", "shown", "--dry-run"]) == 0
    assert cli.main(["timeline", "shown", "--dry-run"]) == 0
    out = capsys.readouterr()
    assert 'image {"file": "shot.png"' in out.out and out.err == ""

    moved = shutil.move(folder / "shot-2.png", home)
    assert cli.main(["render", "shown", "--dry-run"]) == 2
    assert "shot-2.png is missing; record the demo again" in capsys.readouterr().err
    shutil.move(moved, folder)


def test_a_recording_made_before_slides_had_images_still_loads(tmp_path):
    raw = tmp_path / "raw.mp4"
    raw.write_bytes(b"video")
    folder = tmp_path / "recording"
    kept = saved.save(Recording(raw, 0, 1, [], [Slide("title", {"heading": "Hi"}, 0, 1)]), folder)
    data = json.loads((folder / saved.DATA).read_text())
    del data["slides"][0]["images"]
    (folder / saved.DATA).write_text(json.dumps(data))
    assert saved.load(folder) == kept


@pytest.mark.parametrize("component,settings", [
    ("image", {"file": "other.png"}), ("image", {"caption": "Hi", "file": "/etc/passwd"}),
    ("compare", {"images": ["a.png", "b.png"]}), ("compare", {"images": []})])
def test_an_edit_cannot_change_an_image(tmp_path, component, settings):
    path = tmp_path / "shown.edits.json"
    path.write_text(json.dumps({"slides": {"a/slide1": {"component": component,
                                                        "settings": settings}}}))
    with pytest.raises(edits.EditsError, match="can't be changed here, as images are copied into "
                                               "the recording; change it in the demo script"):
        edits.load(path)
