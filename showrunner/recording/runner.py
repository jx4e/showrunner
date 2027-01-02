"""Load a demo script, record it headless, and mux the narration onto the capture.

Order of work in `record`, chosen so the video never freezes and a failure never
leaves a misleading mp4 behind (a mistake in the edits file stops it before any of this):

1. delete error.txt and error.png; any failure after this writes error.txt;
2. load the script and check the images it names and its URL (localhost, reachable);
3. resolve ALL narration audio (synthesize, or estimate in dry run), new wording in the
   edits too, before the screencast starts - a blocking network call during capture
   freezes frames. Then delete the previous output of the variant being produced (<name>.mp4
   or <name>.dry.mp4). Any failure up to here deletes it too, except one to generate audio:
   that says nothing about the demo, so the last video is still good;
4. launch Chromium, capture into out_dir/_work, run setup/run/check_all_spoken
   (teardown always), then build out_dir/<name>[.dry].mp4 from the recording
   with the edits applied;
5. keep the recording, without the edits (see saved.py), replacing the last one only now
   that all went well, or if all but a slide or callout did: an edit can fix that without recording again.
"""
import ast
import importlib.util
import os
import re
import shutil
import sys
import traceback
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from urllib.parse import urlparse

from playwright.sync_api import Page, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ..components import images
from ..components.component import ComponentError, find_component
from ..paths import AUTH_DIR
from ..themes.theme import find_theme, read_colors
from ..video.callouts import CalloutError
from ..video.compose import compose
from . import edits, reword, saved, voiceover
from .capture import LAUNCH_ARGS, ZOOM_SCALE, Capture
from .demo import AuthExpired, Demo, DevServerDown, NarrationError, RemoteURLRefused

LOCAL_HOSTS = {"localhost", "127.0.0.1"}
ROUTE_LOCAL_HOSTS = LOCAL_HOSTS | {"::1"}
REACHABLE_TIMEOUT = 3.0
SIGNED_IN_TIMEOUT_MS = 5000
LOGIN_PATH = re.compile(r"/(log[-_]?in|sign[-_]?in)\b", re.IGNORECASE)


def load_demo(path: Path) -> ModuleType:
    path = Path(path).resolve()
    spec = importlib.util.spec_from_file_location(f"showrunner_demo_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load demo {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    for name in ("NARRATION", "run", "DEMO"):
        if not hasattr(module, name):
            raise ValueError(f"{path.name}: missing {name}")
    if not callable(module.run):
        raise ValueError(f"{path.name}: run must be a function")
    demo = module.DEMO
    if not isinstance(demo, dict) or not isinstance(demo.get("base_url"), str):
        raise ValueError(f"{path.name}: DEMO must be a dict with a base_url string")
    voice = demo.get("voice", "pr")
    if voice not in voiceover.PRESETS:
        raise ValueError(f"{path.name}: voice must be one of {sorted(voiceover.PRESETS)}, "
                         f"got {voice!r}")

    if not isinstance(demo.get("captions", True), bool):
        raise ValueError(f"{path.name}: DEMO['captions'] must be True or False")
    if not isinstance(demo.get("theme", ""), str):
        raise ValueError(f"{path.name}: DEMO['theme'] must be a theme name")

    seen: set[str] = set()
    for entry in module.NARRATION:
        if not (isinstance(entry, tuple) and len(entry) == 2
                and all(isinstance(x, str) for x in entry)):
            raise ValueError(f"{path.name}: NARRATION entries must be (key, text) "
                             f"string pairs, got {entry!r}")
        key = entry[0]
        if key in seen:
            raise NarrationError(f"{path.name}: duplicate narration key {key!r}")
        seen.add(key)
    for image in images_named(path):
        images.read(image)
    return module


def images_named(script: Path) -> list[Path]:
    """The image files written out in the script's `slide` calls, to find a wrong one before
    recording. One that the script works out is checked when its slide starts."""
    found: list[Path] = []
    for call in ast.walk(ast.parse(script.read_bytes())):
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and call.func.attr == "slide" and call.args):
            continue
        try:
            component = find_component(ast.literal_eval(call.args[0]))
        except (ValueError, ComponentError):
            continue
        for given in call.keywords:
            if given.arg in component.settings and component.is_image(given.arg):
                try:
                    value = ast.literal_eval(given.value)
                except ValueError:
                    continue
                settings = component.check_some({given.arg: value})
                component.with_images(settings, lambda x: found.append(script.parent / x))
    return found


def _guard_url(base_url: str, allow_remote: bool) -> None:
    host = urlparse(base_url).hostname
    if not allow_remote and host not in LOCAL_HOSTS:
        raise RemoteURLRefused(
            f"base_url {base_url} is not localhost/127.0.0.1; "
            "set DEMO['allow_remote'] = True to record a remote site")


def _check_reachable(base_url: str) -> None:
    try:
        with urllib.request.urlopen(base_url, timeout=REACHABLE_TIMEOUT):
            pass
    except urllib.error.HTTPError:
        pass  # the server answered; status codes are the app's business
    except (OSError, ValueError) as e:
        raise DevServerDown(f"{base_url} is not reachable ({e}); is the dev server running?") \
            from e


def _resolve_lines(narration: list[tuple[str, str]], voice: str,
                   dry_run: bool) -> dict[str, tuple[Path | None, float]]:
    if dry_run:
        return {key: (None, voiceover.estimate_duration(text)) for key, text in narration}
    return reword.speak(list(voiceover.narration_neighbours(list(narration))),
                        voiceover.PRESETS[voice])


def _login_hint(auth: str, base_url: str) -> str:
    return f"run `showrunner login {auth} {base_url}`"


def _install_auth_check(page: Page, auth: str, base_url: str,
                        signed_in_selector: str | None) -> None:
    """Check the session after the first page.goto; raise AuthExpired if signed out."""
    original_goto: Callable = page.goto
    state = {"checked": False}

    def goto(*args, **kwargs):
        response = original_goto(*args, **kwargs)
        if not state["checked"]:
            state["checked"] = True
            hint = _login_hint(auth, base_url)
            if LOGIN_PATH.search(urlparse(page.url).path):
                raise AuthExpired(f"auth profile {auth!r} landed on a login page "
                                  f"({page.url}); {hint}")
            if signed_in_selector:
                try:
                    page.locator(signed_in_selector).first.wait_for(
                        state="visible", timeout=SIGNED_IN_TIMEOUT_MS)
                except PlaywrightTimeoutError:
                    raise AuthExpired(f"auth profile {auth!r} looks signed out "
                                      f"({signed_in_selector!r} not visible); {hint}") from None
        return response

    page.goto = goto  # type: ignore[method-assign]


def _call_quietly(fn: Callable, what: str) -> None:
    """Cleanup on the failure path: report errors, never mask the original exception."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(f"showrunner: {what} failed during error cleanup: {e!r}", file=sys.stderr)


def _install_remote_guard(context, page: Page) -> list[str]:
    """Abort main-frame navigations to non-local hosts; return the list of refused URLs.

    Subresources (CDNs, fonts, APIs) pass through untouched.
    """
    refused: list[str] = []

    def handler(route, request):
        if request.is_navigation_request() and request.frame == page.main_frame:
            parsed = urlparse(request.url)
            if parsed.scheme in ("http", "https") and parsed.hostname not in ROUTE_LOCAL_HOSTS:
                refused.append(request.url)
                route.abort()
                return
        route.continue_()

    context.route("**/*", handler)
    return refused


def _run_demo(module: ModuleType, demo: Demo, out_dir: Path) -> float:
    """Run the demo and return the capture time at which the last line finished."""
    setup = getattr(module, "setup", None)
    teardown = getattr(module, "teardown", None)
    failed = True
    end = 0.0
    try:
        if setup:
            setup(demo)
        module.run(demo)
        demo.check_all_spoken()
        end = demo.capture_elapsed()  # teardown below stays off camera
        failed = False
    except BaseException:
        # screenshot before teardown so it shows the state at the failure
        _call_quietly(lambda: demo.page.screenshot(path=str(out_dir / "error.png"), timeout=5000),
                      "error screenshot")
        raise
    finally:
        if teardown:
            if failed:
                _call_quietly(lambda: teardown(demo), "teardown")
            else:
                teardown(demo)
    return end


def _keep(recording: saved.Recording, folder: Path) -> bool:
    try:
        saved.save(recording, folder)
    except OSError as e:
        print(f"showrunner: couldn't keep the recording, so any kept one is from an "
              f"earlier run: {e}", file=sys.stderr)
        return False
    return True


def _record(module: ModuleType, name: str, video: Path, dry_run: bool,
            changes: edits.Edits) -> Path:
    out_dir = video.parent
    cfg = module.DEMO
    base_url: str = cfg["base_url"]
    auth: str | None = cfg.get("auth")
    allow_remote = bool(cfg.get("allow_remote", False))

    own = find_theme(cfg.get("theme"))
    theme = find_theme(changes.theme) if changes.theme else own

    storage_state = None
    if auth:
        storage_state = AUTH_DIR / f"{auth}.json"
        if not storage_state.exists():
            raise AuthExpired(f"no saved session for auth profile {auth!r}; "
                              f"{_login_hint(auth, base_url)}")

    lines = _resolve_lines(module.NARRATION, cfg.get("voice", "pr"), dry_run)
    preset = voiceover.PRESETS[cfg.get("voice", "pr")]
    again = reword.spoken_again(module.NARRATION, changes.narration)
    voices = (reword.estimate(again, changes.narration, None) if dry_run
              else reword.speak(again, preset))
    video.unlink(missing_ok=True)

    work = out_dir / "_work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=LAUNCH_ARGS)
            try:
                read_colors(browser, work, theme)  # stop now if the theme is broken
                images.check_all(browser, images_named(Path(module.__file__)))
                capture, context, page = Capture.new_context(
                    browser, work, storage_state, base_url=base_url, scale=ZOOM_SCALE)
                if auth:
                    _install_auth_check(page, auth, base_url, cfg.get("signed_in_selector"))
                refused = [] if allow_remote else _install_remote_guard(context, page)
                demo = Demo(page, capture, lines, base_url, Path(module.__file__).parent, work)
                try:
                    try:
                        end = _run_demo(module, demo, out_dir)
                    except BaseException as e:
                        if refused:
                            raise RemoteURLRefused(
                                f"navigation to {refused[0]} blocked: not localhost; set "
                                "DEMO['allow_remote'] = True to record a remote site") from e
                        raise
                    if refused:  # the demo swallowed the navigation error
                        raise RemoteURLRefused(f"navigation to {refused[0]} blocked: "
                                               "not localhost; set DEMO['allow_remote'] = True")
                except BaseException:
                    _call_quietly(context.close, "closing the browser context")
                    raise
                raw = capture.finish(end=end)
                recording = saved.Recording(
                    raw=raw, trim_start=demo.first_cue_at or 0.0, end=end,
                    lines=[saved.Line(key, text, *demo.spoken[key], audio=lines[key][0])
                           for key, text in module.NARRATION],
                    slides=demo.slides, zooms=demo.zooms, captions=cfg.get("captions", True),
                    theme=own.name, marks=demo.marks, callouts=demo.callouts,
                    spotlights=demo.spotlights, steps=demo.step_sets,
                    voice=("", "") if dry_run else (preset.voice_id, preset.model_id),
                    script=Path(module.__file__))
                kept_in = saved.folder_for(out_dir, dry_run)
                try:
                    result = edits.edited(recording, changes, voices)
                    if result.cuts:
                        print(f"showrunner: warning: the cuts in {changes.path} are times in an "
                              "earlier recording; check with `showrunner timeline "
                              f"{name}{' --dry-run' if dry_run else ''}` that they still fit "
                              "this one", file=sys.stderr)
                    out = compose(browser, work, result.recording, theme, video, result.clock)
                except (ComponentError, CalloutError):  # what was recorded is still fine
                    if _keep(recording, kept_in):
                        print("showrunner: kept the recording. To make the video without recording "
                              f"again, change that in {name}.edits.json, or the theme, and "
                              f"run `showrunner render {name}{' --dry-run' if dry_run else ''}`",
                              file=sys.stderr)
                    raise
            except BaseException:
                _call_quietly(browser.close, "closing the browser")
                raise
            browser.close()
        _keep(recording, kept_in)  # if that fails, the video itself is still fine
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def record(demo_path: Path, out_dir: Path, dry_run: bool) -> Path:
    """Record `demo_path` into out_dir/<name>[.dry].mp4 and return that path."""
    demo_path = Path(demo_path).resolve()
    out_dir = Path(out_dir).resolve()
    name = demo_path.stem
    changes = edits.load(edits.file_for(demo_path))  # before anything is deleted
    if changes.theme:
        find_theme(changes.theme)
    out_dir.mkdir(parents=True, exist_ok=True)
    with saved.making(out_dir):
        return _record_into(out_dir, demo_path, name, dry_run, changes)


def _record_into(out_dir: Path, demo_path: Path, name: str, dry_run: bool,
                 changes: edits.Edits) -> Path:
    before = os.environ.get("SHOWRUNNER_DRY_RUN")
    os.environ["SHOWRUNNER_DRY_RUN"] = "1" if dry_run else "0"
    try:
        video = out_dir / f"{name}{'.dry' if dry_run else ''}.mp4"
        for stale in ("error.txt", "error.png"):
            (out_dir / stale).unlink(missing_ok=True)

        try:
            module = load_demo(demo_path)
            cfg = module.DEMO
            _guard_url(cfg["base_url"], bool(cfg.get("allow_remote", False)))
            _check_reachable(cfg["base_url"])
            return _record(module, name, video, dry_run, changes)
        except BaseException as e:
            if not isinstance(e, reword.VoiceFailed):  # a failed run must not leave an old video
                video.unlink(missing_ok=True)
            (out_dir / "error.txt").write_text(traceback.format_exc())
            raise
    finally:
        if before is None:
            os.environ.pop("SHOWRUNNER_DRY_RUN", None)
        else:
            os.environ["SHOWRUNNER_DRY_RUN"] = before
