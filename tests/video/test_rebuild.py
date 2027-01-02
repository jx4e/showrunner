import shutil
import subprocess
import tempfile

import pytest
from PIL import Image

from showrunner import cli, paths
from showrunner.components import component
from showrunner.recording import saved
from showrunner.recording.saved import Line, Recording
from showrunner.themes.theme import create_theme
from showrunner.video.marks import Mark
from showrunner.video.overlays import Slide


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    for name in ("DEMOS_DIR", "THEMES_DIR", "MEDIA_DIR"):
        monkeypatch.setattr(paths, name, tmp_path / name)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    yield
    assert not list(scratch.glob("showrunner-*"))  # cleaned up, whatever happened


def theme(name, css):
    create_theme(name).write_text(css)


def keep(tmp_path, dry_run=True, **changes):
    """Keep a 2 s gray recording of `shown` with one caption; return its demo folder."""
    raw, out_dir = tmp_path / "work.mp4", paths.MEDIA_DIR / "demos" / "shown"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=gray:size=3840x2160:rate=30:duration=2", str(raw)], check=True)
    values = dict(raw=raw, trim_start=0.0, end=2.0, lines=[Line("a", "Hello there.", 0.0, 2.0)],
                  colors=("#ff3d71", "#ff3d71"))
    saved.save(Recording(**{**values, **changes}), saved.folder_for(out_dir, dry_run))
    return out_dir


def contents(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def pictures(video):
    """A hash of every decoded frame."""
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:v",
                                    "-f", "framemd5", "-"])


def pixel(video, xy, tmp_path):
    png = tmp_path / "frame.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "0.5", "-i", str(video),
                    "-frames:v", "1", str(png)], check=True)
    return Image.open(png).convert("RGB").getpixel(xy)


def test_same_video_without_the_script_and_new_look_with_a_theme(tmp_path, site_url, capsys):
    paths.DEMOS_DIR.mkdir()
    script = paths.DEMOS_DIR / "shown.py"
    script.write_text(f"""
NARRATION = [("a", "Hello there."), ("b", "Click it.")]
DEMO = {{"base_url": {site_url!r}}}
def setup(demo):
    demo.page.goto("/index.html")
    demo.highlight(demo.page.locator("#inc"), ms=300)
def run(demo):
    demo.title("Hi", "there", seconds=1)
    with demo.voiceover("a"):
        demo.zoom(demo.page.locator("#inc"), ms=200)
    with demo.voiceover("b"):
        demo.click(demo.page.locator("#inc"))
def teardown(demo): demo.highlight(demo.page.locator("#inc"), ms=300)
""")
    assert cli.main(["record", "shown", "--dry-run"]) == 0
    script.unlink()
    out_dir = paths.MEDIA_DIR / "demos" / "shown"
    mp4, kept = out_dir / "shown.dry.mp4", contents(out_dir / "recording.dry")
    original = pictures(mp4)
    mp4.unlink()
    capsys.readouterr()

    assert cli.main(["render", "shown", "--dry-run"]) == 0
    assert capsys.readouterr() == (f"{mp4}\n", "")
    assert pictures(mp4) == original

    theme("acme", ":root { --card-background: #00ff00; --accent: blue; }")
    assert cli.main(["render", "shown", "--dry-run", "--theme", "acme"]) == 0
    r, g, b = pixel(mp4, (100, 100), tmp_path)
    assert g > 200 and r < 60 and b < 60
    assert capsys.readouterr().err == ""
    assert contents(out_dir / "recording.dry") == kept


def test_ring_and_click_take_the_theme_of_the_moment(tmp_path, capsys):
    out_dir = keep(tmp_path, colors=("", ""), captions=False, marks=[
        Mark("ring", 200, 200, 300, 100, 0.0, 2.0), Mark("pulse", 1000, 500, 0, 0, 0.35, 0.8)])
    mp4, ring, pulse = out_dir / "shown.dry.mp4", (350, 196), (1000, 500)
    assert cli.main(["render", "shown", "--dry-run"]) == 0
    assert pixel(mp4, ring, tmp_path)[0] > 200
    theme("acme", ":root { --accent: blue; --click-color: #00ff00; }")
    assert cli.main(["render", "shown", "--dry-run", "--theme", "acme"]) == 0
    r, _, b = pixel(mp4, ring, tmp_path)
    assert b > 200 and r < 60
    r, g, b = pixel(mp4, pulse, tmp_path)
    assert g > max(r, b) + 10
    assert capsys.readouterr().err == ""


def test_uses_recorded_theme_and_takes_a_script_path(tmp_path, monkeypatch):
    out_dir = keep(tmp_path, theme="acme")
    theme("acme", ".caption { background: #00ff00; padding: 40px; }")
    theme("other", ".caption { background: #ff0000; padding: 40px; }")
    monkeypatch.setenv("SHOWRUNNER_THEME", "other")
    assert cli.main(["render", "/gone/shown.py", "--dry-run"]) == 0
    r, g, b = pixel(out_dir / "shown.dry.mp4", (960, 1080 - 56 - 20), tmp_path)
    assert g > 200 and r < 60 and b < 60


@pytest.mark.parametrize("recorded,warned", [
    (("red", "red"), []),
    (("blue", "red"), ["highlight ring"]),
    (("blue", "blue"), ["highlight ring", "click pulse"]),
    (("", ""), []),  # neither is in the footage
])
def test_warns_only_about_colors_in_the_footage(tmp_path, capsys, recorded, warned):
    keep(tmp_path, colors=recorded)
    theme("acme", ":root { --accent: #F00; }")  # red, written another way
    assert cli.main(["render", "shown", "--dry-run", "--theme", "acme"]) == 0
    err = capsys.readouterr().err
    assert [x for x in ("highlight ring", "click pulse") if x in err] == warned
    assert bool(err) == bool(warned)


def test_says_when_only_the_other_kind_exists(tmp_path, capsys):
    out_dir = keep(tmp_path, dry_run=True)
    assert cli.main(["render", "shown"]) == 2
    assert "add --dry-run" in capsys.readouterr().err
    (out_dir / "recording.dry").rename(out_dir / "recording")
    assert cli.main(["render", "shown", "--dry-run"]) == 2
    assert "leave out --dry-run" in capsys.readouterr().err
    assert cli.main(["render", "shown"]) == 0
    assert (out_dir / "shown.mp4").exists() and not (out_dir / "shown.dry.mp4").exists()
    shutil.rmtree(out_dir / "recording")
    assert cli.main(["render", "shown"]) == 2
    err = capsys.readouterr().err
    assert "record the demo first" in err and "Traceback" not in err


def test_failures_are_clear_and_keep_the_old_video(tmp_path, capsys, monkeypatch):
    out_dir = keep(tmp_path)
    mp4, data = out_dir / "shown.dry.mp4", out_dir / "recording.dry" / saved.DATA
    mp4.write_bytes(b"old")
    theme("broken", '.card::before { content: url("gone.png"); }')

    def fails(code, message, *extra):
        assert cli.main(["render", "shown", "--dry-run", *extra]) == code
        err = capsys.readouterr().err
        assert message in err and ("Traceback" in err) == (code == 1)
        assert mp4.read_bytes() == b"old"
        assert {p.name for p in out_dir.iterdir()} == {"recording.dry", mp4.name}

    fails(2, "no theme 'nope'", "--theme", "nope")
    fails(2, "gone.png", "--theme", "broken")
    good = data.read_text()
    data.write_text(good.replace(f'"format": {saved.FORMAT}', '"format": 1'))
    fails(2, "different version")
    data.write_text(good[:50])
    fails(2, "damaged")
    data.write_text(good)
    (out_dir / "recording.dry" / saved.RAW).write_bytes(b"not a video")
    fails(1, "ffmpeg")


def test_changed_component_needs_only_a_render(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(component, "COMPONENTS_DIR",
                        shutil.copytree(component.COMPONENTS_DIR, tmp_path / "components"))
    out_dir = keep(tmp_path, slides=[Slide("title", {"heading": "Hi"}, 0.0, 2.0)])
    mp4, title = out_dir / "shown.dry.mp4", tmp_path / "components" / "title"
    (title / "component.css").write_text(".banner { height: 1080px; background: #00ff00; }")
    (title / "component.html").write_text('<div id="o" class="banner">${heading}</div>')
    assert cli.main(["render", "shown", "--dry-run"]) == 0
    r, g, b = pixel(mp4, (100, 900), tmp_path)
    assert g > 200 and r < 60 and b < 60
    shutil.rmtree(title)
    assert cli.main(["render", "shown", "--dry-run"]) == 2
    err = capsys.readouterr().err
    assert "no slide component 'title'" in err and "Traceback" not in err


def test_the_edits_choose_the_theme_unless_the_command_does(tmp_path):
    out_dir = keep(tmp_path, theme="recorded")
    for name, color in (("recorded", "#ff0000"), ("edited", "#00ff00"), ("asked", "#0000ff")):
        theme(name, f".caption {{ background: {color}; padding: 40px; }}")
    paths.DEMOS_DIR.mkdir(parents=True, exist_ok=True)
    (paths.DEMOS_DIR / "shown.edits.json").write_text('{"theme": "edited"}')
    for more, strongest in (([], 1), (["--theme", "asked"], 2)):
        assert cli.main(["render", "shown", "--dry-run", *more]) == 0
        rgb = pixel(out_dir / "shown.dry.mp4", (960, 1080 - 56 - 20), tmp_path)
        assert rgb[strongest] == max(rgb) > 200
