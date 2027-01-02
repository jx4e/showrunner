"""showrunner command line: one cmd_ function per command (see `main`)."""
import argparse
import os
import shutil
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from . import paths
from .components.component import ComponentError
from .recording import edits, reword, runner, voiceover
from .recording.demo import AuthExpired, DevServerDown, NarrationError, RemoteURLRefused
from .recording.saved import Busy, RecordingError
from .recording.timeline import describe
from .themes import theme as themes
from .video.callouts import CalloutError
from .video.rebuild import load_kept, rebuild, recorded_voice
from .web import ServerError

KNOWN_ERRORS = (NarrationError, AuthExpired, RemoteURLRefused, DevServerDown,
                voiceover.MissingSettings, themes.ThemeError, ComponentError, RecordingError, Busy,
                edits.EditsError, CalloutError, ServerError, reword.NeedsGoAhead,
                reword.VoiceFailed)


def _demo_path(name_or_path: str) -> Path:
    if name_or_path.endswith(".py") or os.sep in name_or_path:
        return Path(name_or_path).expanduser()
    return paths.DEMOS_DIR / f"{name_or_path}.py"


def _resolve_demo(name_or_path: str) -> Path:
    path = _demo_path(name_or_path)
    if not path.is_file():
        raise FileNotFoundError(f"demo not found: {path}")
    return path


def _check_cost(module, changes: edits.Edits, allowed: int) -> int:
    """How many characters a real recording will generate.

    `record` is the go-ahead for the script's own lines. New wording in the edits file costs extra,
    and its audio is spoken as well as the script's, so that needs one of its own.
    """
    preset = voiceover.PRESETS[module.DEMO.get("voice", "pr")]
    own = reword.missing(list(voiceover.narration_neighbours(list(module.NARRATION))), preset)
    new = reword.missing(reword.spoken_again(module.NARRATION, changes.narration), preset)
    if new:
        script = f", on top of {reword.characters(own)} for the script's own lines" if own else ""
        reword.check_allowed(
            [*own, *new], preset, allowed,
            f"the new wording in {changes.path} needs {reword.cost(new, changes.narration)}"
            f"{script}. It is cheaper to put it in the script's NARRATION instead")
    elif own:  # fully cached demos need no key
        voiceover.require_settings(preset)
    return reword.characters([*own, *new])


def cmd_record(args) -> int:
    dry_run = args.dry_run or voiceover.is_dry_run()
    demo_path = _resolve_demo(args.demo).resolve()
    out_dir = paths.MEDIA_DIR / "demos" / demo_path.stem
    chars = None
    if not dry_run:
        changes = edits.load(edits.file_for(demo_path))
        # before the old output is deleted
        chars = _check_cost(runner.load_demo(demo_path), changes, args.generate)
    out = runner.record(demo_path, out_dir, dry_run=dry_run)
    print(out)
    if chars is not None:
        print(f"characters generated: {chars}")
    return 0


def cmd_render(args) -> int:
    script = _demo_path(args.demo).resolve()  # it isn't needed, but its edits are beside it
    changes = edits.load(edits.file_for(script))
    dry_run = args.dry_run or voiceover.is_dry_run()
    out, generated = rebuild(paths.MEDIA_DIR / "demos" / script.stem, script.stem, dry_run,
                             changes, args.theme, args.generate)
    print(out)
    if generated:
        print(f"characters generated: {generated}")
    return 0


def cmd_timeline(args) -> int:
    script = _demo_path(args.demo).resolve()
    changes = edits.load(edits.file_for(script))
    dry_run = args.dry_run or voiceover.is_dry_run()
    recording = load_kept(paths.MEDIA_DIR / "demos" / script.stem, script.stem, dry_run)
    rows, preset = edits.to_speak(recording, changes), voiceover.Preset(*recording.voice)
    voices = reword.estimate(rows, changes.narration, None if dry_run else preset)
    result = edits.apply(recording, changes, voices)
    print(describe(recording, result))
    if not dry_run and (new := reword.missing(rows, preset)):
        try:
            recorded_voice(recording)
            print(f"to generate: {reword.cost(new, changes.narration)}")
        except RecordingError as e:  # `render` would refuse, so there is no cost to agree to
            print(f"can't generate the new wording: {e}")
    edits.warn(result, changes)
    return 0


def cmd_login(args) -> int:
    from playwright.sync_api import sync_playwright

    paths.AUTH_DIR.mkdir(parents=True, exist_ok=True)
    target = paths.AUTH_DIR / f"{args.profile}.json"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        try:
            context = browser.new_context()
            context.new_page().goto(args.url)
            input("Sign in, then press Enter here")
            # the file holds session cookies: create it owner-only BEFORE Playwright
            # writes into it (truncate-and-write keeps the mode)
            existed = target.exists()
            os.close(os.open(target, os.O_WRONLY | os.O_CREAT, 0o600))
            os.chmod(target, 0o600)
            try:
                # indexed_db=True keeps IndexedDB-based auth (e.g. Firebase)
                context.storage_state(path=target, indexed_db=True)
            except BaseException:
                if not existed:
                    target.unlink(missing_ok=True)  # no empty/invalid profile left behind
                raise
        finally:
            browser.close()
    os.chmod(target, 0o600)
    print(f"saved {target}")
    return 0


def cmd_snapshot(args) -> int:
    from playwright.sync_api import sync_playwright

    storage_state = None
    if args.profile != "-":
        storage_state = paths.AUTH_DIR / f"{args.profile}.json"
        if not storage_state.exists():
            raise AuthExpired(f"no saved session for {args.profile!r}; "
                              f"run `showrunner login {args.profile} {args.url}`")
    host = urlparse(args.url).hostname or "page"
    out_dir = paths.MEDIA_DIR / "snapshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    png = out_dir / f"{host}-{datetime.now():%Y%m%d-%H%M%S}.png"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            context = browser.new_context(
                storage_state=str(storage_state) if storage_state else None)
            page = context.new_page()
            page.goto(args.url)
            print(page.locator("body").aria_snapshot())
            page.screenshot(path=str(png))
        finally:
            browser.close()
    print(png)
    return 0


def cmd_theme_new(args) -> int:
    print(themes.create_theme(args.name))
    print(f"next: `showrunner theme edit {args.name}`")
    return 0


def _serve_app(args, what: str, screen: str = "") -> int:
    """Run the app until Ctrl-C. `screen` is the part of its address after the #."""
    import threading
    import webbrowser

    from .app.server import serve_app

    with serve_app(args.port) as url:
        url += screen and f"#{screen}"
        print(f"{what} at {url} (Ctrl-C to stop)", flush=True)
        if not args.no_open:
            webbrowser.open(url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            print()
    return 0


def cmd_theme_edit(args) -> int:
    theme = themes.find_theme(args.name)
    if args.png:
        from .themes.editor import save_png

        print(save_png(theme, paths.MEDIA_DIR / "themes" / f"{theme.name}.png"))
        return 0
    from .app.theme_library import editable_theme

    editable_theme(theme.name)
    return _serve_app(args, "editing", f"themes/{theme.name}")


def cmd_app(args) -> int:
    return _serve_app(args, "showrunner is running")


def cmd_check(args) -> int:
    return subprocess.run(["bash", str(paths.CHECK_SCRIPT), args.video]).returncode


SETTING_URLS = {
    "ELEVENLABS_API_KEY": "https://elevenlabs.io/app/settings/api-keys",
    "SHOWRUNNER_VOICE_ID": "https://elevenlabs.io/app/voice-library",
}

ENV_TEMPLATE = """\
# showrunner settings. Only needed for real (non-dry) runs.
ELEVENLABS_API_KEY=
# The ElevenLabs voice to narrate with: a voice ID from your ElevenLabs voice library.
SHOWRUNNER_VOICE_ID=
# Optional: theme for every demo that doesn't set its own. Wins over the default chosen in
# `showrunner app`.
# SHOWRUNNER_THEME=
"""


def _install_skill(link: bool) -> str:
    target = paths.CLAUDE_SKILL_TARGET
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        target.unlink()
    elif target.exists():
        skill_md = target / "SKILL.md"
        if not (skill_md.is_file() and "name: showrunner-demo" in skill_md.read_text()):
            raise FileExistsError(f"{target} exists and isn't a showrunner skill; "
                                  "move it away and re-run setup")
        shutil.rmtree(target)
    if link:
        target.symlink_to(paths.SKILL_DIR, target_is_directory=True)
        return f"linked {target} -> {paths.SKILL_DIR}"
    shutil.copytree(paths.SKILL_DIR, target, ignore=shutil.ignore_patterns("__pycache__"))
    return f"copied to {target} (re-run `showrunner setup` after upgrading)"


def cmd_setup(args) -> int:
    from dotenv import dotenv_values

    problems = []
    for d in (paths.DATA_DIR, paths.AUTH_DIR, paths.DEMOS_DIR, paths.THEMES_DIR,
              paths.ENV_CHECKS_DIR, paths.MEDIA_DIR):
        d.mkdir(parents=True, exist_ok=True)
    os.chmod(paths.DATA_DIR, 0o700)
    print(f"data dir: {paths.DATA_DIR}")

    if not paths.ENV_FILE.exists():
        fd = os.open(paths.ENV_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(ENV_TEMPLATE)
        print(f"created {paths.ENV_FILE} (fill it in for real runs)")
    values = dotenv_values(paths.ENV_FILE)  # checked for presence only, never printed
    missing = []
    for key in SETTING_URLS:
        if values.get(key) or os.environ.get(key):
            print(f"{key}: set")
        else:
            print(f"{key}: missing - add it to {paths.ENV_FILE} (dry runs work without it)")
            missing.append(key)

    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool):
            print(f"{tool}: found")
        else:
            print(f"{tool}: MISSING - install ffmpeg (e.g. `brew install ffmpeg`)")
            problems.append(tool)

    if args.skip_browser:
        print("chromium: skipped")
    else:
        rc = subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"]).returncode
        print("chromium: installed" if rc == 0 else "chromium: install FAILED")
        if rc != 0:
            problems.append("chromium")

    print(f"claude code skill: {_install_skill(args.link)}")

    if missing:  # repeated last: the lines above scroll away during the Chromium install
        print(f"\nFor real audio, add these to {paths.ENV_FILE}:")
        for key in missing:
            print(f"  {key}  (get one: {SETTING_URLS[key]})")
        print("Dry runs work without them.\n")

    if problems:
        print(f"setup incomplete: {', '.join(problems)}", file=sys.stderr)
        return 1
    print("setup done. Next: `showrunner selftest`")
    return 0


def cmd_selftest(args) -> int:
    from .example.server import serve_example_site

    out_dir = paths.MEDIA_DIR / "demos" / "selftest"
    with serve_example_site() as url:
        os.environ["SHOWRUNNER_EXAMPLE_URL"] = url
        try:
            out = runner.record(paths.EXAMPLE_DEMO, out_dir, dry_run=True)
        finally:
            os.environ.pop("SHOWRUNNER_EXAMPLE_URL", None)
    print(out)
    print("selftest ok: recorded a dry-run video of the bundled example "
          "(run `showrunner check` on it to see a contact sheet)")
    return 0


def cmd_credits(args) -> int:
    from elevenlabs import ElevenLabs

    s = ElevenLabs().user.subscription.get()  # key from ~/.showrunner/.env via voiceover
    print(f"{s.character_limit - s.character_count} characters left "
          f"(of {s.character_limit}; the counter can lag)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="showrunner")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("setup", help="create ~/.showrunner, install Chromium and the Claude Code skill")
    p.add_argument("--link", action="store_true",
                   help="symlink the skill instead of copying it (for developing showrunner)")
    p.add_argument("--skip-browser", action="store_true", help="don't install Chromium")
    p.set_defaults(fn=cmd_setup)

    p = sub.add_parser("selftest", help="dry-run the bundled example to check the install")
    p.set_defaults(fn=cmd_selftest)

    p = sub.add_parser("credits", help="remaining ElevenLabs characters")
    p.set_defaults(fn=cmd_credits)

    def add_generate(p) -> None:
        p.add_argument("--generate", type=int, default=0, metavar="N",
                       help="go ahead and generate new wording in the edits file, for up to N "
                       "ElevenLabs characters; without it, you are told how many it needs")

    p = sub.add_parser("record", help="record a demo to mp4")
    p.add_argument("demo", help="demo name (~/.showrunner/demos/<name>.py) or path")
    p.add_argument("--dry-run", action="store_true",
                   help="no ElevenLabs calls; silent estimated timing")
    add_generate(p)
    p.set_defaults(fn=cmd_record)

    p = sub.add_parser("render", help="rebuild a demo's mp4 from its last recording")
    p.add_argument("demo", help="demo name or path, as for record; the script isn't run")
    p.add_argument("--dry-run", action="store_true", help="rebuild the dry run's video")
    p.add_argument("--theme", help="default: the one in its edits, or else the one "
                                   "it was recorded with")
    add_generate(p)
    p.set_defaults(fn=cmd_render)

    p = sub.add_parser("timeline", help="list what you can edit in a demo's last recording")
    p.add_argument("demo", help="demo name or path, as for record; the script isn't run")
    p.add_argument("--dry-run", action="store_true", help="list the dry run's recording")
    p.set_defaults(fn=cmd_timeline)

    p = sub.add_parser("app", help="browse your videos and themes in your browser")
    p.add_argument("--no-open", action="store_true", help="print the URL without opening it")
    p.add_argument("--port", type=int, default=0, help="default: any free port")
    p.set_defaults(fn=cmd_app)

    p = sub.add_parser("theme", help="create or edit a video theme")
    theme_sub = p.add_subparsers(dest="theme_cmd", required=True)
    p = theme_sub.add_parser("new", help="create ~/.showrunner/themes/<name>/theme.css")
    p.add_argument("name")
    p.set_defaults(fn=cmd_theme_new)
    p = theme_sub.add_parser("edit", help="change a theme in your browser with a live preview")
    p.add_argument("name", nargs="?", help="default: the theme videos use when they don't set one")
    p.add_argument("--png", action="store_true",
                   help="save a picture of the preview and exit, without opening the editor")
    p.add_argument("--no-open", action="store_true", help="print the URL without opening it")
    p.add_argument("--port", type=int, default=0, help="default: any free port")
    p.set_defaults(fn=cmd_theme_edit)

    p = sub.add_parser("login", help="sign in once in a headed browser and save the session")
    p.add_argument("profile")
    p.add_argument("url")
    p.set_defaults(fn=cmd_login)

    p = sub.add_parser("snapshot", help="print a page's accessibility tree and save a screenshot")
    p.add_argument("profile", help="saved profile name, or - for none")
    p.add_argument("url")
    p.set_defaults(fn=cmd_snapshot)

    p = sub.add_parser("check", help="duration, audio, gaps and a contact sheet for a video")
    p.add_argument("video")
    p.set_defaults(fn=cmd_check)

    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except KNOWN_ERRORS as e:
        print(f"showrunner: {e}", file=sys.stderr)
        return 2
    except (FileNotFoundError, FileExistsError) as e:
        print(f"showrunner: {e}", file=sys.stderr)
        return 2
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
