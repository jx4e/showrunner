"""Builds videos for the page, each in a process of its own so that it can be stopped half way.

That process runs until its input ends. The app closes that to cancel, and the system does if the
app is gone, however it went, so a render never outlives the app. It can spend credits on new
wording, but only as many characters as the user agreed to: `rebuild` stops first if it needs more.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError

from ..components.component import ComponentError
from ..recording import edits, reword, saved
from ..recording.voiceover import MissingSettings
from ..themes.theme import ThemeError
from ..video.callouts import CalloutError
from ..video.rebuild import rebuild

GRACE = 5.0  # seconds to tidy up in, once told to stop
WARNING = "showrunner: warning: "


class Render:
    """One video being built, and how that went."""

    def __init__(self, out_dir: Path, name: str, dry_run: bool, changes: edits.Edits,
                 text: bytes | None, version: str, allowed: int):
        """`text` and `version` are the edits file's, which may change while this runs. `allowed`:
        the most characters to generate."""
        self.out_dir, self.name, self.dry_run = out_dir, name, dry_run
        self.path, self.version = changes.path, version
        self.what, self.part, self.error = "Starting", 0.0, ""
        self.running, self.cancelled = True, False
        self.warnings: list[str] = []
        self.work = Path(tempfile.mkdtemp(prefix="showrunner-"))
        copy = self.work / changes.path.name
        if text is not None:
            copy.write_bytes(text)
        self.errors = (self.work / "errors.txt").open("w+", encoding="utf-8")
        self.process = subprocess.Popen(
            # -P: don't import from the folder the app was started in
            [sys.executable, "-P", "-m", "showrunner.app.renders", str(out_dir), name,
             "dry" if dry_run else "real", str(copy), str(allowed)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors, text=True,
            env=os.environ | {"TMPDIR": str(self.work)}, start_new_session=True)
        self.follower = threading.Thread(target=self._follow, daemon=True)
        self.follower.start()

    def _follow(self) -> None:
        said: dict = {}
        for line in self.process.stdout:
            said = json.loads(line)
            self.what, self.part = said.get("what", self.what), said.get("part", self.part)
        self.process.wait()
        self._kill()  # whatever it started and didn't stop
        self.errors.seek(0)
        for line in self.errors:
            if line.startswith(WARNING):
                text = line.removeprefix(WARNING).strip()
                self.warnings.append(text.replace(f" in {self.work / self.path.name}", ""))
        self.errors.close()
        shutil.rmtree(self.work, ignore_errors=True)
        if not said.get("done"):
            self._remove_part()
            if not self.cancelled:
                self.error = said.get("error") or "It stopped without saying why. Try again."
        else:
            self.cancelled = False  # too late to
        self.running = False

    def _remove_part(self) -> None:
        """If it had to be killed, the video it was writing is still there."""
        try:
            with saved.making(self.out_dir):
                for part in self.out_dir.glob("*.part.mp4"):
                    part.unlink(missing_ok=True)
        except saved.Busy:  # it may be someone else's, who is writing it now
            pass

    def _kill(self) -> None:
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):  # macOS says the latter of a dead group
            pass

    def cancel(self) -> None:
        if self.running and not self.cancelled:
            self.cancelled = True
            self.process.stdin.close()

    def wait(self) -> None:
        self.follower.join(GRACE + 3)
        if self.follower.is_alive():
            self._kill()
            self.follower.join(GRACE)

    def state(self) -> dict:
        return {"running": self.running, "what": self.what, "part": round(self.part, 3),
                "cancelled": self.cancelled, "error": self.error, "warnings": self.warnings,
                "version": self.version}


class Renders:
    """The last render of each video since the app started."""

    def __init__(self):
        self.all: dict[tuple[Path, bool], Render] = {}
        self.lock = threading.Lock()
        self.closed = False

    def start(self, out_dir: Path, name: str, dry_run: bool, changes: edits.Edits,
              text: bytes | None, version: str, allowed: int = 0) -> None:
        with self.lock:
            last = self.all.get((out_dir, dry_run))
            if self.closed or last and last.running:  # pressed twice, or in two windows
                return
            self.all[out_dir, dry_run] = Render(out_dir, name, dry_run, changes, text, version,
                                                allowed)

    def cancel(self, out_dir: Path, dry_run: bool) -> None:
        if render := self.all.get((out_dir, dry_run)):
            render.cancel()

    def state(self, out_dir: Path, dry_run: bool) -> dict | None:
        render = self.all.get((out_dir, dry_run))
        return render and render.state()

    def close(self) -> None:
        """Stop them all, and wait until they have."""
        with self.lock:
            self.closed = True
        for render in self.all.values():
            render.cancel()
        for render in self.all.values():
            render.wait()


# ---- The other end: what runs in that process.

def _stop_when_input_ends() -> None:
    sys.stdin.buffer.read()
    os.killpg(0, signal.SIGINT)  # this process, the browser's driver and ffmpeg
    time.sleep(GRACE)
    os.killpg(0, signal.SIGKILL)


def explain(e: Exception) -> str:
    """What went wrong, in words that say what to do about it."""
    if isinstance(e, subprocess.CalledProcessError):
        why = [x for x in str(e.stderr or "").splitlines() if x.strip()]
        if any("No space left" in x for x in why):
            return "The disk is full. Free some space and try again."
        return ("ffmpeg couldn't build the video. If it happens again, record the demo again. "
                f"It said: {why[-1] if why else e}")
    if isinstance(e, FileNotFoundError) and e.filename in ("ffmpeg", "ffprobe"):
        return "ffmpeg isn't installed. Install it, for example with `brew install ffmpeg`."
    if isinstance(e, PlaywrightError) and "Executable doesn't exist" in e.message:
        return "Chromium isn't installed for showrunner. Run `showrunner setup`."
    if isinstance(e, reword.NeedsGoAhead):
        return ("The new wording needs more ElevenLabs characters than you agreed to, so nothing "
                "was generated. Try again to see how many.")
    if isinstance(e, (ThemeError, ComponentError, CalloutError, saved.RecordingError, saved.Busy,
                      edits.EditsError, MissingSettings, reword.VoiceFailed)):
        text = str(e)
        return f"{text[0].upper()}{text[1:].rstrip(chr(46))}."
    if isinstance(e, OSError) and e.strerror:
        return f"Can't use {e.filename}: {e.strerror}."
    return f"Something went wrong: {type(e).__name__}: {e}"


def main(out_dir: str, name: str, kind: str, changes: str, allowed: str) -> None:
    def say(**what: object) -> None:
        print(json.dumps(what), flush=True)

    threading.Thread(target=_stop_when_input_ends, daemon=True).start()
    try:
        rebuild(Path(out_dir), name, kind == "dry", edits.load(Path(changes)),
                allowed=int(allowed), report=lambda what, part: say(what=what, part=part))
        say(done=True)
    except Exception as e:  # noqa: BLE001
        say(error=explain(e))
    finally:
        shutil.rmtree(Path(changes).parent, ignore_errors=True)  # in case the app is gone


if __name__ == "__main__":
    main(*sys.argv[1:])
