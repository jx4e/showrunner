"""Make a demo's mp4 again from its kept recording: no demo script, app or sign-in needed."""
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import Browser, sync_playwright

from ..recording import edits, reword, saved
from ..recording.capture import LAUNCH_ARGS
from ..recording.voiceover import Preset
from ..themes.theme import find_theme, read_colors, same_color
from .compose import compose
from .render import Report


def load_kept(out_dir: Path, name: str, dry_run: bool) -> saved.Recording:
    """The kind asked for. If there is only the other one, the error says so."""
    folder, other = (saved.folder_for(out_dir, dry) for dry in (dry_run, not dry_run))
    if not (folder / saved.DATA).exists() and (other / saved.DATA).exists():
        if dry_run:
            raise saved.RecordingError(f"{name!r} has no dry-run recording, only a real one; "
                                       "leave out --dry-run, or SHOWRUNNER_DRY_RUN=1, to use it")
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


def recorded_voice(recording: saved.Recording) -> Preset:
    """The voice for new wording, which has to be the one in the rest of the recording."""
    preset = Preset(*recording.voice)
    if not preset.model_id:
        raise saved.RecordingError(
            "an older showrunner made this recording and didn't keep which voice it used, which "
            "new wording needs; record the demo again. Lines that are still cached cost nothing")
    return preset


def _find_voices(recording: saved.Recording, dry_run: bool, changes: edits.Edits,
                 allowed: int, report: Report | None) -> tuple[reword.Voices, int]:
    """Audio for the new wording in `changes`, and how many characters were generated for it."""
    rows = edits.to_speak(recording, changes)
    if dry_run or not rows:
        return reword.estimate(rows, changes.narration, None), 0
    preset = recorded_voice(recording)
    new = reword.missing(rows, preset)
    reword.check_allowed(new, preset, allowed, "the new wording needs "
                         + reword.cost(new, changes.narration))
    if new and report:
        report("Generating the narration", 0.0)
    return reword.speak(rows, preset), reword.characters(new)


def rebuild(out_dir: Path, name: str, dry_run: bool, changes: edits.Edits,
            theme_name: str | None = None, allowed: int = 0,
            report: Report | None = None) -> tuple[Path, int]:
    """Build out_dir/<name>[.dry].mp4 from the recording kept in `out_dir`, which is only read,
    with `changes` applied. Returns it with the number of characters generated, which is at most
    `allowed`: if more are needed, it stops first."""
    out_dir = out_dir.resolve()
    with saved.making(out_dir):
        return _rebuild(out_dir, name, dry_run, changes, theme_name, allowed, report)


def _rebuild(out_dir: Path, name: str, dry_run: bool, changes: edits.Edits,
             theme_name: str | None, allowed: int,
             report: Report | None) -> tuple[Path, int]:
    recording = load_kept(out_dir, name, dry_run)
    theme = find_theme(theme_name or changes.theme or recording.theme)
    voices, generated = _find_voices(recording, dry_run, changes, allowed, report)
    with tempfile.TemporaryDirectory(prefix="showrunner-") as tmp, sync_playwright() as pw:
        work = Path(tmp)
        browser = pw.chromium.launch(args=LAUNCH_ARGS)  # draws text as `record` does
        try:
            _warn_about_footage(browser, recording.colors, read_colors(browser, work, theme))
            result = edits.edited(recording, changes, voices)
            out = compose(browser, work, result.recording, theme,
                          out_dir / f"{name}{'.dry' if dry_run else ''}.mp4", result.clock, report)
            return out, generated
        finally:
            browser.close()
