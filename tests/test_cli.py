import shutil
from pathlib import Path

import pytest

from showrunner import cli, paths

FIXTURES = Path(__file__).parent / "fixtures" / "demos"


@pytest.fixture
def dirs(tmp_path, monkeypatch, site_url):
    demos = tmp_path / "demos"
    demos.mkdir()
    monkeypatch.setattr(paths, "DEMOS_DIR", demos)
    monkeypatch.setattr(paths, "MEDIA_DIR", tmp_path / "media")
    monkeypatch.setattr(paths, "AUTH_DIR", tmp_path / "auth")
    monkeypatch.setenv("SR_TEST_URL", site_url)
    monkeypatch.setenv("SR_TEST_MARKER", str(tmp_path / "marker"))
    return demos


def test_record_by_name_from_other_cwd(dirs, tmp_path, monkeypatch, capsys):
    shutil.copy(FIXTURES / "ok_demo.py", dirs / "fixture.py")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert cli.main(["record", "fixture", "--dry-run"]) == 0
    mp4 = tmp_path / "media" / "demos" / "fixture" / "fixture.dry.mp4"
    assert mp4.exists()
    assert str(mp4) in capsys.readouterr().out
    test_check_runs.mp4 = mp4


def test_dry_run_env_var(dirs, monkeypatch):
    shutil.copy(FIXTURES / "ok_demo.py", dirs / "fixture.py")
    monkeypatch.setenv("SHOWRUNNER_DRY_RUN", "1")
    assert cli.main(["record", "fixture"]) == 0
    assert (paths.MEDIA_DIR / "demos" / "fixture" / "fixture.dry.mp4").exists()


def test_record_known_error_returns_2(dirs, capsys):
    (dirs / "down.py").write_text(
        'NARRATION = [("a", "Hi.")]\n'
        'DEMO = {"base_url": "http://127.0.0.1:9"}\n'
        'def run(demo):\n    pass\n')
    assert cli.main(["record", "down", "--dry-run"]) == 2
    err = capsys.readouterr().err
    assert "http://127.0.0.1:9" in err
    assert "Traceback" not in err


def test_record_unknown_error_returns_1(dirs, capsys):
    (dirs / "bad.py").write_text("raise RuntimeError('boom')\n")
    assert cli.main(["record", "bad", "--dry-run"]) == 1
    assert "boom" in capsys.readouterr().err


def test_record_missing_demo_returns_2(dirs, capsys):
    assert cli.main(["record", "nope", "--dry-run"]) == 2
    assert "nope" in capsys.readouterr().err


def test_chars_generated_counts_only_uncached(dirs, monkeypatch, capsys, tmp_path):
    from showrunner.recording import voiceover
    shutil.copy(FIXTURES / "ok_demo.py", dirs / "fixture.py")
    monkeypatch.setattr(voiceover, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setitem(voiceover.PRESETS, "pr", voiceover.Preset("test-voice", "m"))

    def fake(text, prev, nxt, preset):
        p = voiceover.cache_path(text, prev, nxt, preset)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        return p, 1.0

    monkeypatch.setattr(voiceover, "synthesize", fake)
    # runner's real mux needs real audio; stub the recording itself
    monkeypatch.setattr(cli.runner, "record", lambda *a, **k: (
        [fake(t, p, n, voiceover.PRESETS["pr"]) for _, t, p, n in
         voiceover.narration_neighbours(cli.runner.load_demo(a[0]).NARRATION)],
        Path(a[1]) / "fixture.mp4")[1])
    assert cli.main(["record", "fixture"]) == 0
    first = capsys.readouterr().out
    n = len("Click the button once.") + len("And click it again.")
    assert f"characters generated: {n}" in first
    monkeypatch.delenv("ELEVENLABS_API_KEY")  # fully cached: no key needed
    assert cli.main(["record", "fixture"]) == 0
    assert "characters generated: 0" in capsys.readouterr().out


@pytest.mark.parametrize("key,voice,named", [
    ("", "v", ["ELEVENLABS_API_KEY"]),
    ("k", "", ["SHOWRUNNER_VOICE_ID"]),
    ("", "", ["ELEVENLABS_API_KEY", "SHOWRUNNER_VOICE_ID"]),
])
def test_record_missing_settings_keeps_old_video(dirs, monkeypatch, capsys, tmp_path,
                                                 key, voice, named):
    from showrunner.recording import voiceover
    shutil.copy(FIXTURES / "ok_demo.py", dirs / "fixture.py")
    monkeypatch.setattr(voiceover, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setenv("ELEVENLABS_API_KEY", key)
    monkeypatch.setitem(voiceover.PRESETS, "pr", voiceover.Preset(voice, "m"))
    old = paths.MEDIA_DIR / "demos" / "fixture" / "fixture.mp4"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    assert cli.main(["record", "fixture"]) == 2
    err = capsys.readouterr().err
    for name in ("ELEVENLABS_API_KEY", "SHOWRUNNER_VOICE_ID"):
        assert (name in err) == (name in named)
    assert str(voiceover.ENV_FILE) in err and "Traceback" not in err
    assert old.read_bytes() == b"old"


def test_snapshot_prints_aria(dirs, site_url, capsys):
    assert cli.main(["snapshot", "-", site_url + "/index.html"]) == 0
    out = capsys.readouterr().out
    assert "Increment" in out
    pngs = list((paths.MEDIA_DIR / "snapshots").glob("127.0.0.1-*.png"))
    assert len(pngs) == 1 and str(pngs[0]) in out


def test_check_runs(dirs, capfd):
    mp4 = getattr(test_check_runs, "mp4", None)
    if mp4 is None or not mp4.exists():
        pytest.skip("needs the mp4 from test_record_by_name_from_other_cwd")
    assert cli.main(["check", str(mp4)]) == 0
    out = capfd.readouterr().out
    assert "duration:" in out and "MB" in out


def test_login_saves_indexed_db_with_0600(dirs, monkeypatch, tmp_path):
    import json
    import stat

    import playwright.sync_api as sync_api

    seen = {}

    class Ctx:
        def new_page(self):
            return type("P", (), {"goto": lambda self, url: None})()

        def storage_state(self, **kw):
            seen.update(kw)
            Path(kw["path"]).write_text(json.dumps({"cookies": [], "origins": []}))

    class Browser:
        def new_context(self):
            return Ctx()

        def close(self):
            pass

    class PW:
        chromium = type("C", (), {"launch": lambda self, headless: Browser()})()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(sync_api, "sync_playwright", lambda: PW())
    monkeypatch.setattr("builtins.input", lambda *_: "")
    assert cli.main(["login", "acme", "http://localhost:1"]) == 0
    target = paths.AUTH_DIR / "acme.json"
    assert seen["indexed_db"] is True
    assert Path(seen["path"]) == target
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


@pytest.fixture
def home(tmp_path, monkeypatch):
    data = tmp_path / "data"
    for name, sub in [("DATA_DIR", ""), ("AUTH_DIR", "auth"), ("DEMOS_DIR", "demos"),
                      ("ENV_CHECKS_DIR", "env-checks"), ("THEMES_DIR", "themes"),
                      ("MEDIA_DIR", "media")]:
        monkeypatch.setattr(paths, name, data / sub if sub else data)
    monkeypatch.setattr(paths, "ENV_FILE", data / ".env")
    monkeypatch.setattr(paths, "CLAUDE_SKILL_TARGET", tmp_path / "skills" / "showrunner-demo")
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.delenv("SHOWRUNNER_VOICE_ID", raising=False)
    return data


def test_setup_creates_data_dir_env_template_and_skill(home, tmp_path, capsys):
    assert cli.main(["setup", "--skip-browser"]) in (0, 1)  # 1 only if ffmpeg is missing
    assert (home.stat().st_mode & 0o777) == 0o700
    env = home / ".env"
    assert (env.stat().st_mode & 0o777) == 0o600
    assert "SHOWRUNNER_VOICE_ID=" in env.read_text()
    skill = tmp_path / "skills" / "showrunner-demo"
    assert (skill / "SKILL.md").is_file() and not skill.is_symlink()
    assert (skill / "example_demo.py").is_file()
    out = capsys.readouterr().out
    assert "ELEVENLABS_API_KEY: missing" in out
    reminder = out.split("claude code skill:")[1]
    for name, url in cli.SETTING_URLS.items():
        assert name in reminder and url in reminder


def test_setup_keeps_existing_env_and_never_prints_values(home, capsys):
    home.mkdir(parents=True)
    (home / ".env").write_text("ELEVENLABS_API_KEY=sekrit-value\nSHOWRUNNER_VOICE_ID=v123\n")
    cli.main(["setup", "--skip-browser"])
    assert "sekrit-value" in (home / ".env").read_text()
    out = capsys.readouterr().out
    assert "sekrit-value" not in out and "v123" not in out
    assert "For real audio" not in out
    assert "ELEVENLABS_API_KEY: set" in out and "SHOWRUNNER_VOICE_ID: set" in out


def test_setup_link_and_refuses_foreign_dir(home, tmp_path):
    cli.main(["setup", "--skip-browser", "--link"])
    target = tmp_path / "skills" / "showrunner-demo"
    assert target.is_symlink() and target.resolve() == paths.SKILL_DIR
    target.unlink()
    target.mkdir()
    (target / "SKILL.md").write_text("name: something-else")
    assert cli.main(["setup", "--skip-browser"]) == 2
    assert (target / "SKILL.md").read_text() == "name: something-else"


def test_selftest_records_example(home, capsys):
    assert cli.main(["selftest"]) == 0
    assert (home / "media" / "demos" / "selftest" / "example_demo.dry.mp4").exists()
