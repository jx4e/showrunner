import json
import os
import socket
import subprocess
from pathlib import Path

import pytest

from showrunner import paths
from showrunner.recording import runner, saved, voiceover
from showrunner.recording.demo import AuthExpired, DevServerDown, NarrationError, RemoteURLRefused
from showrunner.themes.theme import ThemeError, create_theme

DEMOS = Path(__file__).parents[1] / "fixtures" / "demos"
LINE_SECONDS = 1.0
PAD = 0.25


@pytest.fixture(scope="session")
def sine_mp3(tmp_path_factory):
    p = tmp_path_factory.mktemp("audio") / "sine.mp3"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", f"sine=frequency=440:duration={LINE_SECONDS}", str(p)], check=True)
    return p


@pytest.fixture(autouse=True)
def env(monkeypatch, site_url, tmp_path, sine_mp3):
    """Fixture demos read SR_TEST_URL / SR_TEST_MARKER; synthesize never hits the network."""
    monkeypatch.setenv("SR_TEST_URL", site_url)
    monkeypatch.setenv("SR_TEST_MARKER", str(tmp_path / "teardown.marker"))
    monkeypatch.delenv("SHOWRUNNER_DRY_RUN", raising=False)
    calls = []

    def fake_synthesize(text, prev, nxt, preset):
        calls.append(text)
        return sine_mp3, voiceover.audio_duration(sine_mp3)

    monkeypatch.setattr(voiceover, "synthesize", fake_synthesize)
    return calls


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format",
                          "-of", "json", str(path)], check=True, capture_output=True, text=True)
    return json.loads(out.stdout)


def no_browser(monkeypatch):
    def boom():
        raise AssertionError("browser must not be launched")
    monkeypatch.setattr(runner, "sync_playwright", boom)


def write_demo(tmp_path, name, demo_dict, body="    demo.page.goto('/index.html')\n"):
    path = tmp_path / f"{name}.py"
    path.write_text(f"NARRATION = [('a', 'hello there')]\nDEMO = {demo_dict!r}\n\n"
                    f"def run(demo):\n{body}")
    return path


def test_record_ok_demo_produces_mp4(tmp_path, env):
    out_dir = tmp_path / "out"
    out = runner.record(DEMOS / "ok_demo.py", out_dir, dry_run=False)
    assert out == out_dir / "ok_demo.mp4"
    assert out.exists()
    info = probe(out)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    expected = 2 * (LINE_SECONDS + PAD)
    assert abs(float(info["format"]["duration"]) - expected) < 0.5
    assert (tmp_path / "teardown.marker").exists()
    assert len(env) == 2
    # intermediate files are cleaned up; no stale error files
    assert sorted(p.name for p in out_dir.iterdir()) == ["ok_demo.mp4", "recording"]


def test_unspoken_key_fails_record(tmp_path):
    out_dir = tmp_path / "out"
    with pytest.raises(NarrationError, match="forgotten"):
        runner.record(DEMOS / "unspoken_demo.py", out_dir, dry_run=False)
    assert not list(out_dir.glob("*.mp4"))


def test_broken_demo_writes_error_and_no_mp4(tmp_path):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "broken_demo.mp4").write_bytes(b"stale")
    (out_dir / "broken_demo.dry.mp4").write_bytes(b"other variant")
    with pytest.raises(Exception, match="does-not-exist"):
        runner.record(DEMOS / "broken_demo.py", out_dir, dry_run=False)
    assert (out_dir / "error.txt").exists()
    assert "does-not-exist" in (out_dir / "error.txt").read_text()
    assert (out_dir / "error.png").stat().st_size > 0
    # no mp4 of the variant being produced; the other variant is left alone
    assert not (out_dir / "broken_demo.mp4").exists()
    assert (out_dir / "broken_demo.dry.mp4").read_bytes() == b"other variant"
    assert (tmp_path / "teardown.marker").exists()


def test_remote_url_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("SR_TEST_URL", "https://example.com")
    no_browser(monkeypatch)
    with pytest.raises(RemoteURLRefused):
        runner.record(DEMOS / "ok_demo.py", tmp_path / "out", dry_run=False)


def test_dev_server_down(tmp_path, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    monkeypatch.setenv("SR_TEST_URL", url)
    no_browser(monkeypatch)
    with pytest.raises(DevServerDown, match=url):
        runner.record(DEMOS / "ok_demo.py", tmp_path / "out", dry_run=False)
    assert f"{url} is not reachable" in (tmp_path / "out" / "error.txt").read_text()


def test_missing_auth_file_raises_auth_expired(tmp_path, monkeypatch, site_url):
    monkeypatch.setattr(runner, "AUTH_DIR", tmp_path / "auth")
    no_browser(monkeypatch)
    demo = write_demo(tmp_path, "authed", {"base_url": site_url, "auth": "acme"})
    with pytest.raises(AuthExpired, match="showrunner login acme"):
        runner.record(demo, tmp_path / "out", dry_run=False)


def test_login_redirect_raises_auth_expired(tmp_path, monkeypatch, site_url):
    auth = tmp_path / "auth"
    auth.mkdir()
    (auth / "acme.json").write_text(json.dumps({"cookies": [], "origins": []}))
    monkeypatch.setattr(runner, "AUTH_DIR", auth)
    demo = write_demo(tmp_path, "authed", {"base_url": site_url, "auth": "acme",
                                           "signed_in_selector": "#user-menu"})
    with pytest.raises(AuthExpired, match="showrunner login"):
        runner.record(demo, tmp_path / "out", dry_run=False)
    assert not list((tmp_path / "out").glob("*.mp4"))


def test_dry_run_makes_silent_video(tmp_path, env):
    out = runner.record(DEMOS / "ok_demo.py", tmp_path / "out", dry_run=True)
    assert out.name == "ok_demo.dry.mp4"
    assert all(s["codec_type"] != "audio" for s in probe(out)["streams"])
    assert env == []
    assert "SHOWRUNNER_DRY_RUN" not in os.environ


def test_outputs_independent_of_cwd(tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    out_dir = tmp_path / "out"
    out = runner.record(DEMOS / "ok_demo.py", out_dir, dry_run=True)
    assert out.parent == out_dir
    assert out.exists()
    assert not list(elsewhere.iterdir())


def test_load_demo_rejects_duplicate_keys(tmp_path):
    path = tmp_path / "dup.py"
    path.write_text("NARRATION = [('a', 'x'), ('a', 'y')]\n"
                    "DEMO = {'base_url': 'http://localhost:1'}\n"
                    "def run(demo): pass\n")
    with pytest.raises(NarrationError, match="'a'"):
        runner.load_demo(path)


def test_login_path_raises_auth_expired(tmp_path, monkeypatch, site_url):
    auth = tmp_path / "auth"
    auth.mkdir()
    (auth / "acme.json").write_text(json.dumps({"cookies": [], "origins": []}))
    monkeypatch.setattr(runner, "AUTH_DIR", auth)
    demo = write_demo(tmp_path, "authed", {"base_url": site_url, "auth": "acme"},
                      body="    demo.page.goto('/sign-in')\n")
    with pytest.raises(AuthExpired, match="login page"):
        runner.record(demo, tmp_path / "out", dry_run=False)


@pytest.mark.parametrize("path,matches", [
    ("/login", True), ("/log-in", True), ("/users/sign_in", True), ("/signin", True),
    ("/log_in", True), ("/Sign-In", True), ("/designing", False), ("/plugin", False),
])
def test_login_path_matcher(path, matches):
    assert bool(runner.LOGIN_PATH.search(path)) is matches


def test_teardown_is_off_camera(tmp_path):
    out = runner.record(DEMOS / "slow_teardown_demo.py", tmp_path / "out", dry_run=False)
    expected = 2 * (LINE_SECONDS + PAD)
    assert abs(float(probe(out)["format"]["duration"]) - expected) < 0.3


@pytest.mark.parametrize("dry_run,deleted,kept", [
    (False, "broken_demo.mp4", "broken_demo.dry.mp4"),
    (True, "broken_demo.dry.mp4", "broken_demo.mp4"),
])
def test_stale_output_deleted_only_for_matching_variant(tmp_path, dry_run, deleted, kept):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    for n in (deleted, kept):
        (out_dir / n).write_bytes(b"stale")
    (out_dir / "error.txt").write_text("old")
    (out_dir / "error.png").write_bytes(b"old")
    with pytest.raises(Exception, match="does-not-exist"):
        runner.record(DEMOS / "broken_demo.py", out_dir, dry_run=dry_run)
    assert not (out_dir / deleted).exists()
    assert (out_dir / kept).read_bytes() == b"stale"
    assert "does-not-exist" in (out_dir / "error.txt").read_text()


def test_stale_output_deleted_before_guards(tmp_path, monkeypatch):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "ok_demo.mp4").write_bytes(b"stale")
    monkeypatch.setenv("SR_TEST_URL", "https://example.com")
    no_browser(monkeypatch)
    with pytest.raises(RemoteURLRefused):
        runner.record(DEMOS / "ok_demo.py", out_dir, dry_run=False)
    assert not (out_dir / "ok_demo.mp4").exists()
    assert "https://example.com is not localhost" in (out_dir / "error.txt").read_text()


def test_stale_output_deleted_when_demo_fails_to_load(tmp_path):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "bad.dry.mp4").write_bytes(b"stale")
    bad = tmp_path / "bad.py"
    bad.write_text("NARRATION = []\n")
    with pytest.raises(ValueError):
        runner.record(bad, out_dir, dry_run=True)
    assert not (out_dir / "bad.dry.mp4").exists()
    assert "missing run" in (out_dir / "error.txt").read_text()


def test_offsite_navigation_refused(tmp_path):
    out_dir = tmp_path / "out"
    with pytest.raises(RemoteURLRefused, match="example.invalid"):
        runner.record(DEMOS / "offsite_demo.py", out_dir, dry_run=False)
    assert not list(out_dir.glob("*.mp4"))
    assert "example.invalid" in (out_dir / "error.txt").read_text()


def test_recording_again_says_to_check_the_cuts(tmp_path, capsys):
    demo = tmp_path / "ok_demo.py"
    demo.write_text((DEMOS / "ok_demo.py").read_text())
    whole = runner.record(demo, tmp_path / "out", dry_run=False)
    seconds = float(probe(whole)["format"]["duration"])
    assert "cuts" not in capsys.readouterr().err
    (tmp_path / "ok_demo.edits.json").write_text(
        f'{{"cuts": [{{"from": 0, "to": {LINE_SECONDS + PAD / 2}}}]}}')
    cut = runner.record(demo, tmp_path / "out", dry_run=False)
    assert float(probe(cut)["format"]["duration"]) < seconds - 0.7
    err = capsys.readouterr().err
    assert "ok_demo.edits.json are times in an earlier recording" in err
    assert "`showrunner timeline ok_demo`" in err


def test_theme_in_the_edits_is_used_but_not_kept_in_the_recording(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "THEMES_DIR", tmp_path / "themes")
    demo = write_demo(tmp_path, "themed", {"base_url": os.environ["SR_TEST_URL"]},
                      "    demo.page.goto('/index.html')\n    with demo.voiceover('a'): pass\n")
    edits, out_dir = tmp_path / "themed.edits.json", tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "themed.dry.mp4").write_bytes(b"old")
    edits.write_text('{"theme": "acme"}')
    with pytest.raises(ThemeError, match="acme"):  # before anything is deleted
        runner.record(demo, out_dir, dry_run=True)
    assert (out_dir / "themed.dry.mp4").read_bytes() == b"old"

    create_theme("acme")
    used = []
    monkeypatch.setattr(runner, "compose", lambda browser, work, recording, theme, out, *_: (
        used.append(theme.name), out)[1])
    runner.record(demo, out_dir, dry_run=True)
    assert used == ["acme"]
    kept = saved.load(out_dir / "recording.dry")
    assert kept.theme == "default"  # so removing it undoes it
    assert kept.script == demo.resolve()  # which its edits are beside
