"""The kept recording: the raw video and everything needed to build the mp4 from it again.

It lives beside the mp4, in `recording/` (or `recording.dry/` for dry runs). Only the latest
of each is kept, and a run that fails leaves the last good one alone, unless all that failed was
drawing a slide, a callout or steps.
"""
import fcntl
import json
import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from ..video.callouts import Callout, Element, Steps
from ..video.marks import Mark, Spotlight
from ..video.overlays import Slide
from ..video.render import View, Zoom

FORMAT = 2  # raise when an older showrunner's recordings can no longer be read
RAW = "raw.mp4"
DATA = "recording.json"


class RecordingError(Exception):
    """There is no kept recording, or this version can't read it."""


class Busy(Exception):
    """Something else is making this demo's video."""


@dataclass(frozen=True)
class Line:
    """A narration line as it was spoken. Times are seconds on the capture clock."""
    key: str
    text: str
    start: float
    duration: float
    audio: Path | None = None  # None in a dry run


@dataclass(frozen=True)
class Recording:
    raw: Path
    trim_start: float  # where the finished video begins
    end: float
    lines: list[Line]  # in NARRATION order
    slides: list[Slide] = field(default_factory=list)
    zooms: list[Zoom] = field(default_factory=list)
    captions: bool = True
    theme: str = "default"
    marks: list[Mark] = field(default_factory=list)  # highlight rings and click pulses
    callouts: list[Callout] = field(default_factory=list)
    spotlights: list[Spotlight] = field(default_factory=list)
    steps: list[Steps] = field(default_factory=list)
    # An older showrunner filmed the ring and pulse with the app and kept no marks. These are
    # their colors in its footage, or "" if it has none, as in every recording made since.
    colors: tuple[str, str] = ("", "")
    # The ElevenLabs voice and model that spoke the lines, so that new wording sounds the same.
    # Empty in a dry run, and in what an older showrunner recorded.
    voice: tuple[str, str] = ("", "")
    script: Path | None = None  # its edits are beside it; an older showrunner didn't say


def folder_for(out_dir: Path, dry_run: bool) -> Path:
    return out_dir / ("recording.dry" if dry_run else "recording")


@contextmanager
def making(out_dir: Path) -> Iterator[None]:
    """Hold the demo's folder while recording or building a video in it, or raise Busy.

    Otherwise the one that started first could finish last, and leave an older video. The system
    lets go of the folder when the process ends, however it ends.
    """
    try:
        folder = os.open(out_dir, os.O_RDONLY)
    except FileNotFoundError:  # there is nothing to share yet
        yield
        return
    try:
        try:
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Busy(f"{out_dir.name!r} is already being recorded or rendered, here or in "
                       "another window; wait for that to finish, or stop it, and try again"
                       ) from None
        yield
    finally:
        os.close(folder)


def save(recording: Recording, folder: Path) -> Recording:
    """Move the raw video and copy the audio and images into `folder`, replacing what was there."""
    part, old = folder.with_name(folder.name + ".part"), folder.with_name(folder.name + ".old")
    for leftover in (part, old):
        shutil.rmtree(leftover, ignore_errors=True)
    part.mkdir(parents=True)
    try:
        lines = []
        for i, line in enumerate(recording.lines):
            audio = None
            if line.audio is not None:  # a copy: the audio cache may be cleared
                audio = Path(f"line{i:02d}{line.audio.suffix}")
                shutil.copyfile(line.audio, part / audio)
            lines.append(replace(line, audio=audio))
        slides = []
        for slide in recording.slides:  # the demo gave each image a name of its own
            for image in slide.images:
                shutil.copyfile(image, part / image.name)
            slides.append(replace(slide, images=[Path(x.name) for x in slide.images]))
        data = asdict(replace(recording, raw=Path(RAW), lines=lines, slides=slides))
        (part / DATA).write_text(json.dumps({"format": FORMAT, **data}, indent=2, default=str),
                                 encoding="utf-8")
        shutil.move(recording.raw, part / RAW)
        if folder.exists():
            folder.rename(old)
        part.rename(folder)
    except BaseException:
        if old.exists() and not folder.exists():
            old.rename(folder)
        shutil.rmtree(part, ignore_errors=True)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return load(folder)


def load(folder: Path) -> Recording:
    try:
        data = json.loads((folder / DATA).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RecordingError(f"no kept recording in {folder}; record the demo first") from None
    except ValueError:
        raise RecordingError(f"{folder / DATA} is damaged; record the demo again") from None
    found = data.pop("format", None)
    if found != FORMAT:
        raise RecordingError(f"{folder} was made by a different version of showrunner "
                             f"(format {found}, expected {FORMAT}); record the demo again")
    script = data.pop("script", None)
    recording = Recording(
        raw=folder / data.pop("raw"), script=Path(script) if script else None,
        lines=[Line(**{**x, "audio": folder / x["audio"] if x["audio"] else None})
               for x in data.pop("lines")],
        slides=[Slide(**{**x, "images": [folder / name for name in x.get("images", [])]})
                for x in data.pop("slides")],
        zooms=[Zoom(**{**x, "view": View(**x["view"])}) for x in data.pop("zooms")],
        marks=[Mark(**x) for x in data.pop("marks", [])],
        callouts=[Callout(**x) for x in data.pop("callouts", [])],
        spotlights=[Spotlight(**x) for x in data.pop("spotlights", [])],
        steps=[Steps(**{**x, "elements": [Element(**y) for y in x["elements"]]})
               for x in data.pop("steps", [])],
        colors=tuple(data.pop("colors")), voice=tuple(data.pop("voice", ("", ""))), **data)
    for file in (recording.raw, *(x.audio for x in recording.lines if x.audio),
                 *(image for x in recording.slides for image in x.images)):
        if not file.is_file():
            raise RecordingError(f"{file} is missing; record the demo again")
    return recording
