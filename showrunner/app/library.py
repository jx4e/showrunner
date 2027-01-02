"""The demos on disk: their videos, the last failure, and thumbnails.

Nothing is remembered between calls except what is slow to work out, so that the page always
shows what is really there.
"""
import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from ..recording import saved
from ..recording.voiceover import audio_duration
from ..web import inside

THUMBNAIL_AT = 1.0  # seconds in: past the fade-in of an opening title card
THUMBNAIL_WIDTH = 1280  # also shown in the player until the video starts


@dataclass(frozen=True)
class Video:
    path: Path
    kind: str  # "real" or "dry"
    version: str  # changes when the file does
    size: int
    date: float


def _stat(path: Path | None) -> os.stat_result | None:
    """None if it isn't there: a recording may start and delete it at any moment."""
    try:
        return path.stat() if path and path.is_file() else None
    except FileNotFoundError:
        return None


def _version(s: os.stat_result) -> str:
    return f"{s.st_mtime_ns:x}-{s.st_size:x}"


def summarize(error: str) -> str:
    """The line of a traceback that says what went wrong, without the module name."""
    last = error.rpartition("Traceback (most recent call last):\n")[2]
    line = next((x for x in last.splitlines() if x.strip() and not x[0].isspace()), "")
    return re.sub(r"^(\w+\.)+(?=\w+(:|$))", "", line) or "No details were saved."


class Library:
    def __init__(self, scripts: Path, media: Path):
        self.scripts = scripts
        self.folder = media / "demos"
        self.thumbnails = media / "thumbnails"
        self.lengths: dict[Path, tuple[str, float | None]] = {}  # by path: version, seconds

    def demo_folder(self, name: str) -> Path | None:
        folder = inside(self.folder, name)
        return folder if folder and folder.parent == self.folder.resolve() else None

    def _videos(self, name: str) -> list[Video]:
        """Newest first, at most one of each kind. The file isn't always named after its
        folder: `selftest` has example_demo.dry.mp4."""
        folder = self.demo_folder(name)
        if folder is None or not folder.is_dir():
            return []
        found = []
        for entry in folder.glob("[!.]*.mp4"):
            if entry.name.endswith(".part.mp4"):  # still being written, see render.mux
                continue
            path = inside(folder, entry)
            if path and (s := _stat(path)):
                kind = "dry" if entry.name.endswith(".dry.mp4") else "real"
                found.append(Video(path, kind, _version(s), s.st_size, s.st_mtime))
        found.sort(key=lambda v: v.date)
        return sorted({v.kind: v for v in found}.values(), key=lambda v: v.date, reverse=True)

    def video(self, name: str, kind: str) -> Video | None:
        return next((v for v in self._videos(name) if v.kind == kind), None)

    def error_image(self, name: str) -> Path | None:
        folder = self.demo_folder(name)
        return inside(folder, "error.png") if folder else None

    def _recordings(self, name: str) -> dict[str, float]:
        """The date of each kind's recording, which can be there without a video: a slide that
        doesn't fit stops the video, and an edit can put that right."""
        folder = self.demo_folder(name)
        return {kind: s.st_mtime for kind in ("real", "dry") if folder
                and (s := _stat(saved.folder_for(folder, kind == "dry") / saved.DATA))}

    def _error(self, name: str) -> dict | None:
        """The last failure. Every run starts by deleting it, so it's there only if the last
        run failed."""
        folder = self.demo_folder(name)
        path = inside(folder, "error.txt") if folder else None
        s = _stat(path)
        if path is None or s is None:
            return None
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return None
        image = _stat(self.error_image(name))
        return {"summary": summarize(text), "text": text, "date": s.st_mtime,
                "image": _version(image) if image else None}

    def _seconds(self, video: Video) -> float | None:
        """None if it can't be read, as when it is still being written."""
        version, seconds = self.lengths.get(video.path, ("", None))
        if version != video.version:
            try:
                seconds = audio_duration(video.path)
            except (OSError, ValueError, subprocess.CalledProcessError):
                seconds = None
            self.lengths[video.path] = (video.version, seconds)
        return seconds

    def demos(self) -> list[dict]:
        """Every demo that has a video, a recording, a failure or a script, newest first."""
        scripts = {p.stem: s.st_mtime for p in self.scripts.glob("[!._]*.py") if (s := _stat(p))}
        folders = {p.name for p in self.folder.iterdir()} if self.folder.is_dir() else set()
        videos = {name: self._videos(name) for name in folders | scripts.keys()}
        with ThreadPoolExecutor(8) as pool:  # the first look at a big library measures them all
            list(pool.map(self._seconds, [v for found in videos.values() for v in found]))
        demos = []
        for name, found in videos.items():
            error = self._error(name)
            recordings = self._recordings(name)
            if not (found or error or recordings or name in scripts):
                continue
            dates = ([v.date for v in found] + ([error["date"]] if error else [])
                     or list(recordings.values()))
            demos.append({
                "name": name, "date": max(dates, default=scripts.get(name)), "error": error,
                "recordings": list(recordings),
                "videos": [{"kind": v.kind, "version": v.version, "size": v.size, "date": v.date,
                            "seconds": self._seconds(v)} for v in found]})
        return sorted(demos, key=lambda d: (-d["date"], d["name"]))

    def thumbnail(self, name: str, kind: str) -> Path | None:
        """A frame of the video, kept until the video changes."""
        video = self.video(name, kind)
        if video is None:
            return None
        folder = self.thumbnails / name
        out = folder / f"{kind}-{video.version}.jpg"
        if out.is_file():
            return out
        at = min(THUMBNAIL_AT, (self._seconds(video) or 0) / 2)
        try:
            image = subprocess.run(
                ["ffmpeg", "-loglevel", "error", "-ss", f"{at:.3f}", "-i", str(video.path),
                 "-frames:v", "1", "-vf", f"scale={THUMBNAIL_WIDTH}:-2", "-q:v", "3",
                 "-f", "image2pipe", "-c:v", "mjpeg", "-"],
                stdin=subprocess.DEVNULL, capture_output=True).stdout
            if not image:
                return None
            folder.mkdir(parents=True, exist_ok=True)
            # renamed into place: another request may be making or reading the same one
            with tempfile.TemporaryDirectory(dir=folder) as work:
                part = Path(work) / out.name
                part.write_bytes(image)
                part.replace(out)
        except OSError:  # no ffmpeg, or a full disk: the page can do without a picture
            return None
        for old in folder.glob(f"{kind}-*.jpg"):
            if old != out:
                old.unlink(missing_ok=True)
        return out
