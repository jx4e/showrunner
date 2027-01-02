"""Make a demo's mp4 again from its kept recording: no demo script, app or sign-in needed."""
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import Browser, sync_playwright

from ..recording import edits, saved
from ..recording.capture import LAUNCH_ARGS
from ..themes.theme import find_theme, read_colors, same_color
from .compose import compose


def load_kept(out_dir: Path, name: str, dry_run: bool) -> saved.Recording:
    """The kind asked for. If there is only the other one, the error says so."""
    folder, other = (saved.folder_for(out_dir, dry) for dry in (dry_run, not dry_run))
    if not (folder / saved.DATA).exists() and (other / saved.DATA).exists():
        if dry_run:
            raise saved.RecordingError(f"{name!r} has no dry-run recording, only a real one; "
                                       "leave out --dry-run to use it")
        raise saved.RecordingError(f"{name!r} has only a dry-run recording; add --dry-run to "
                                   "use it, or record the demo with real audio first")
    return saved.load(folder)


def _warn_about_footage(browser: Browser, recorded: tuple[str, str],
                        wanted: tuple[str, str]) -> None:
    """An older showrunner filmed the ring and click pulse, so a theme can't recolor them now."""
    stuck = [what for what, old, new in zip(("highlight ring", "click pulse"), recorded, wanted)
             if old and not same_color(browser, old, new)]
    if stuck:
        print(f"showrunner: warning: the theme's {' and '.join(stuck)} color differs from the "
              "recording's. An older showrunner made it, with the color in the footage, so this "
              "video keeps the old one; record the demo again to change it", file=sys.stderr)


def rebuild(out_dir: Path, name: str, dry_run: bool, changes: edits.Edits,
            theme_name: str | None = None) -> Path:
    """Build out_dir/<name>[.dry].mp4 from the recording kept in `out_dir`, which is only read,
    with `changes` applied."""
    out_dir = out_dir.resolve()
    recording = load_kept(out_dir, name, dry_run)
    theme = find_theme(theme_name or recording.theme)
    with tempfile.TemporaryDirectory(prefix="showrunner-") as tmp, sync_playwright() as pw:
        work = Path(tmp)
        browser = pw.chromium.launch(args=LAUNCH_ARGS)  # draws text as `record` does
        try:
            _warn_about_footage(browser, recording.colors, read_colors(browser, work, theme))
            result = edits.edited(recording, changes)
            return compose(browser, work, result.recording, theme,
                           out_dir / f"{name}{'.dry' if dry_run else ''}.mp4", result.clock)
        finally:
            browser.close()
