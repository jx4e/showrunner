"""Reads and changes a demo's edits for the page, which never sees the file itself.

The edits file stays the source of truth, and is the one `showrunner render` uses. The page polls
for changes made elsewhere. What it changes is sent as the place in the file and the new value, and
only that is changed, so anything the page has no control for stays as it was written.

A dry run's recording and a real one's share the file. `kind` says which of them is on screen.
"""
import hashlib
import json
import shlex
import threading
import time
from pathlib import Path
from urllib.parse import quote

from .. import paths
from ..components.component import ComponentError, find_component
from ..recording import edits, saved
from ..recording.edits import Edited, Edits
from ..recording.saved import Recording
from ..recording.timeline import quiet_waits
from ..themes.theme import Theme, ThemeError, find_theme
from ..video.overlays import Slide
from ..video.render import WIDTH, Zoom
from .library import Library
from .preview import plan
from .renders import Renders
from .theme_library import ThemeLibrary

KINDS = ("real", "dry")
ERRORS = (ComponentError, saved.RecordingError, edits.EditsError)  # all say what to do
Change = tuple[list, object]  # where in the file, and the new value or None to remove it


def _version(text: bytes | None) -> str:
    return "none" if text is None else hashlib.sha256(text).hexdigest()[:16]


def change(data: dict | list, at: list, value: object) -> None:
    """Set one thing in the file, or remove it if `value` is None. What that leaves empty goes too.

    `at` has the name to look under at each level. A list's entry is given as a copy of it, since
    its number may have changed meanwhile, or as None for a new one.
    """
    name, *rest = at
    if isinstance(data, list):
        if name is None:
            data.append(value)
            return
        if name not in data:
            raise ValueError("it was changed or removed somewhere else")
        name = data.index(name)
    if not rest:
        if value is not None:
            data[name] = value
        elif isinstance(data, list) or name in data:
            del data[name]
        return
    if isinstance(data, dict) and name not in data:
        if value is None:
            return
        data[name] = {} if isinstance(rest[0], str) else []
    change(data[name], rest, value)
    if not data[name]:
        del data[name]


def _drop_bare_slides(data: dict) -> None:
    """A slide's `component` only says what the rest was written for, so it can't stay alone."""
    slides = data.get("slides")
    for ref, slide in list(slides.items()) if isinstance(slides, dict) else ():
        if isinstance(slide, dict) and slide.keys() == {"component"}:
            change(data, ["slides", ref], None)


class VideoEditor:
    """One demo's edits, with what can be undone while the app runs."""

    def __init__(self, name: str, out_dir: Path, path: Path, renders: Renders,
                 themes: ThemeLibrary):
        self.name, self.out_dir, self.path = name, out_dir, path
        self.renders, self.themes = renders, themes
        self.lock = threading.Lock()
        self.past: list[bytes | None] = []  # earlier contents; None for no file
        self.future: list[bytes | None] = []  # what was undone
        self.written: object = self  # what we last wrote: anything else came from outside
        self.last_change: tuple[object, float] = (None, 0.0)  # where, and when

    # ---- The file

    def _read(self) -> bytes | None:
        try:
            text = self.path.read_bytes()
        except FileNotFoundError:
            text = None
        if text != self.written:  # going back past someone else's change would discard it
            self.past.clear()
            self.future.clear()
        return text

    def _write(self, text: bytes | None) -> None:
        if text is None:
            self.path.unlink(missing_ok=True)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            part = self.path.with_name(f".{self.path.name}.part")
            part.write_bytes(text)
            part.replace(self.path)  # a render may be reading it
        self.written = text

    def _replace(self, old: bytes | None, new: bytes | None, changes: list[Change]) -> None:
        """Changes of the same thing in quick succession are one step to undo. Adding or removing
        a list's entry is always a step of its own."""
        if new == old:
            return
        now = time.monotonic()
        places = [at for at, _ in changes]
        # an entry is known by what is in it, which has just changed
        after = [at if isinstance(at[-1], str) else [*at[:-1], value] for at, value in changes]
        alone = not changes or any(at[-1] is None for at in places + after)
        last, when = self.last_change
        if alone or not self.past or last != places or now - when >= 1.5:
            self.past.append(old)
        self.last_change = (None if alone else after, now)
        self.future.clear()
        self._write(new)

    def _edits(self, text: bytes | None) -> Edits:
        if text is None:
            return Edits(self.path)
        return edits.check(self.path, edits.parse(self.path, text))

    # ---- What the page asks for

    def recording(self, kind: str) -> Recording:
        """The errors say why this video can't be edited, and what to do about it."""
        folder = saved.folder_for(self.out_dir, kind == "dry")
        if folder.is_symlink():
            raise saved.RecordingError(f"{folder} is a link, which the app doesn't follow")
        if not (folder / saved.DATA).exists():
            raise saved.RecordingError("its recording wasn't kept: an older showrunner made it, or "
                                       "the recording has been deleted; record the demo again")
        try:
            recording = saved.load(folder)
        except saved.RecordingError as e:
            raise saved.RecordingError(str(e).replace(f"{folder} ", "its recording ")) from None
        except (KeyError, TypeError, AttributeError):
            raise saved.RecordingError("its recording is damaged; record the demo again") from None
        self._check_script(recording.script, kind)
        return recording

    def _check_script(self, script: Path | None, kind: str) -> None:
        """The CLI has a demo's edits beside its script. The app only writes in the demos folder,
        so with a script elsewhere it would make the video without them."""
        ours = self.path.with_name(f"{self.name}.py")
        if script is None:
            if not ours.exists():
                raise saved.RecordingError(
                    "its recording doesn't say where its script is, and there is none in "
                    f"{ours.parent}; record the demo again, or change it with `showrunner render "
                    "<path of the script>`")
        elif (script.stem == self.name  # the sample's isn't, and its edits go by the video's name
                and script != ours.resolve()
                and (script.exists() or not ours.exists())):  # it may have been moved here since
            command = f"showrunner render {shlex.quote(str(script))}"
            raise saved.RecordingError(
                f"it was recorded from {script}, and the app only edits demos in {ours.parent}. "
                f"Move the script there, with {edits.file_for(script).name} if it has one, or "
                f"write the changes in {edits.file_for(script)} and run "
                f"`{command}{' --dry-run' if kind == 'dry' else ''}`")

    def change(self, kind: str, changes: list[Change], seen: str) -> dict:
        """Make the changes, unless the file has changed since the page read it: `seen` is the
        version it got then. One that would do nothing in this recording is refused."""
        with self.lock:
            old = self._read()
            before = self._edits(old)
            data = {} if old is None else edits.parse(self.path, old)
            for at, value in changes:
                change(data, at, value)
            _drop_bare_slides(data)
            try:
                after = edits.check(self.path, data)
            except edits.EditsError as e:
                raise ValueError(str(e).removeprefix(f"{self.path}: ")) from None
            new = json.dumps(data, indent=2, ensure_ascii=False).encode() + b"\n" if data else None
            if after == before:
                return self._state(kind)
            if seen != _version(old):
                return self._state(kind) | {"conflict": True}
            recording = self.recording(kind)
            known = edits.apply(recording, before).reasons
            reasons = edits.apply(recording, after).reasons
            if len(reasons) > len(known):
                raise ValueError(next(why for why, at in reasons if (why, at) not in known))
            if after.theme and after.theme != before.theme:
                find_theme(after.theme)
            self._replace(old, new, changes)
            return self._state(kind)

    def undo(self, kind: str) -> dict:
        return self._step(kind, self.past, self.future)

    def redo(self, kind: str) -> dict:
        return self._step(kind, self.future, self.past)

    def _step(self, kind: str, source: list, target: list) -> dict:
        with self.lock:
            self.recording(kind)  # may say that the file isn't this video's
            now = self._read()
            if source:
                target.append(now)
                self._write(source.pop())
                self.last_change = (None, 0.0)
            return self._state(kind)

    def reset(self, kind: str) -> dict:
        """Back to the recording as it was made."""
        with self.lock:
            self.recording(kind)
            self._replace(self._read(), None, [])
            return self._state(kind)

    def render(self, kind: str) -> dict:
        with self.lock:
            text = self._read()
            self.recording(kind)  # says what is wrong now, not in a while
            self.renders.start(self.out_dir, self.name, kind == "dry", self._edits(text), text,
                               _version(text))
            return self._state(kind)

    def cancel(self, kind: str) -> dict:
        self.renders.cancel(self.out_dir, kind == "dry")
        return self.state(kind)

    def state(self, kind: str) -> dict:
        with self.lock:
            return self._state(kind)

    def _state(self, kind: str) -> dict:
        text, problem = self._read(), ""
        recording = self.recording(kind)
        try:
            changes = self._edits(text)
        except edits.EditsError as e:
            changes, problem = Edits(self.path), str(e)
        result = edits.apply(recording, changes)
        slides = [x for x in result.parts if isinstance(x.item, Slide)]
        theme, theme_problem = self._theme(changes.theme or recording.theme)
        stamp = (recording.raw.parent / saved.DATA).stat().st_mtime_ns
        return {
            "version": _version(text), "path": str(self.path), "problem": problem,
            "recording": f"{stamp:x}", "undo": bool(self.past), "redo": bool(self.future),
            "edited": text is not None, "captions": recording.captions,
            "theme": {"chosen": changes.theme, "recorded": recording.theme,
                      "problem": theme_problem},
            **_contents(recording, changes, result),
            "skipped": [{"what": what, "at": at}
                        for what, (_, at) in zip(result.skipped, result.reasons)],
            "others": [{"kind": other, "skipped": edits.apply(found, changes).skipped}
                       for other in KINDS if other != kind and (found := self._other(other))],
            "plan": plan(result, [x.ref for x in slides], theme,
                         f"/edit/{quote(self.name, safe='')}/{kind}/image/{stamp:x}"),
            "render": self.renders.state(self.out_dir, kind == "dry")}

    def _other(self, kind: str) -> Recording | None:
        try:
            return self.recording(kind)
        except saved.RecordingError:
            return None

    def _theme(self, name: str) -> tuple[Theme, str]:
        """The theme to preview with, and what is wrong if that isn't the one asked for."""
        try:
            theme = find_theme(name)
            if theme.css:
                self.themes.editor(name)  # the page can only load what the theme editor can open
            return theme, ""
        except ThemeError as e:
            return Theme(), str(e)


def _contents(recording: Recording, changes: Edits, result: Edited) -> dict:
    """What there is to click on, timed from the start of the recording's part in the video."""
    zero, clock = recording.trim_start, result.clock
    skipped = [at[1] for _, at in result.reasons if at[0] == "cuts"]
    shown = {x.key: x.text for x in result.recording.lines}
    original = edits.apply(recording, Edits(changes.path)).parts
    recorded = {x.ref: x.item for x in original}

    def span(start: float, end: float) -> dict:
        return {"start": start - zero, "end": end - zero,
                "isCut": clock.removed(start, end) > 0 and clock.span(start, end) is None}

    lines = [{"key": x.key, "text": result.narration.get(x.key, x.text), "caption": shown[x.key],
              **span(x.start, x.start + x.duration)}
             for x in sorted(recording.lines, key=lambda x: x.start)]
    slides, zooms = [], []
    for part in result.parts:
        item = part.item
        about = {"ref": part.ref, "line": part.line, "change": part.change}
        if isinstance(item, Slide):
            slides.append({**about, **span(item.start, item.end), "component": item.component,
                           "fields": _fields(item, recorded[part.ref]),
                           "hasImages": bool(item.images)})
        elif isinstance(item, Zoom):
            x, y = item.view.center
            zooms.append({**about, **span(item.start, item.start + item.duration), "x": x, "y": y,
                          "scale": WIDTH / item.view.width, "entry": part.entry})
    return {
        "lines": lines, "slides": slides, "zooms": zooms,
        # what will be in the video, but isn't in the preview
        "unseen": {**{name: len([x for x in getattr(result.recording, name)
                                 if clock.span(x.start, x.end)])
                      for name in ("callouts", "spotlights", "steps")},
                   "narration": [x["key"] for x in lines if x["key"] in result.narration
                                 and not x["isCut"]]},
        "cuts": [{"from": x["from"], "to": x["to"]} for x in changes.cuts
                 if x not in skipped],
        "quiet": [{"start": a - zero, "end": b - zero} for a, b in quiet_waits(recording)],
        "sections": [{"line": name, "start": a - zero, "end": b - zero}
                     for name, (a, b) in edits.sections(recording).items()]}


def _fields(slide: Slide, recorded: Slide) -> list[dict]:
    """The slide's settings that are words to read. One with `choices` only looks like it."""
    found = find_component(slide.component).settings
    return [{"name": name, "value": slide.settings.get(name, x.get("default")),
             "recorded": recorded.settings.get(name, x.get("default"))}
            for name, x in found.items()
            if x["type"] in ("text", "a list of texts") and "choices" not in x]


class VideoEditors:
    """An editor for each demo opened. Names come from the browser, so they are always checked."""

    def __init__(self, library: Library, renders: Renders, themes: ThemeLibrary):
        self.library, self.renders, self.themes = library, renders, themes
        self.editors: dict[str, VideoEditor] = {}  # kept while the server runs, for undo
        self.lock = threading.Lock()

    def editor(self, name: str, kind: str) -> VideoEditor:
        folder = self.library.demo_folder(name)
        if kind not in KINDS or folder is None or folder.name != name:
            raise ValueError(f"there is no demo {name!r}")
        path = edits.file_for(paths.DEMOS_DIR / f"{name}.py")
        for file in (path.with_name(f"{name}.py"), path):  # the CLI has them where a link leads
            if file.is_symlink():
                raise ValueError(f"{file} is a link, which the app doesn't follow; use `showrunner "
                                 f"render {name}` instead, or move the real file there")
        with self.lock:
            if name not in self.editors:
                self.editors[name] = VideoEditor(name, folder, path, self.renders, self.themes)
            return self.editors[name]

    def why_not(self, name: str, kind: str) -> str:
        """Why this video can't be edited, or "" if it can."""
        try:
            self.editor(name, kind).recording(kind)
        except (ValueError, saved.RecordingError) as e:
            return str(e)
        return ""
