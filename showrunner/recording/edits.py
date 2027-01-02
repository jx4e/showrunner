"""A demo's edits: changes to its video, kept apart from the recording so they outlive it.

They are in one optional file beside the demo's script, <name>.edits.json:

    {
      "captions": {"count": "Press it twice."},
      "slides": {"(start)/slide1": {"component": "title", "settings": {"heading": "Hi"}}},
      "zooms": {"count/zoom1": {"offset": 1.5, "scale": 1.5}, "count/zoom2": {"remove": true}},
      "add_zooms": [{"line": "name", "offset": 0.5, "scale": 2, "x": 300, "y": 200}],
      "callouts": {"count/callout1": {"text": "Press it"}, "name/callout1": {"remove": true}},
      "spotlights": {"count/spotlight1": {"remove": true}},
      "steps": {"name/steps1": {"steps": [0, null, 4]}},
      "cuts": [{"from": 6.5, "to": 14}],
      "narration": {"name": "Type your name."},
      "theme": "acme"
    }

A position is a narration line and an `offset` in seconds from its start, as the next recording's
times will differ. A slide, zoom, callout, spotlight or set of steps in the recording is called
after the last line to start before it and counted from there, so "count/zoom2" stays the same
whatever is added to other lines. START stands for the time before the first line.

Only cuts are absolute times, as they can start and end anywhere. They are the recording's own, as
`showrunner timeline` prints them, whatever else is cut, so no cut changes the numbers of another
or an offset. video/clock.py works out what they do to the video.

Narration is what is said, and the caption too unless that has an edit of its own. pacing.py makes
room for it, which needs the length of the new audio: see reword.py.

`load` refuses a file with anything wrong in it, which needs no recording. `apply` skips an edit
that is fine in itself but has nothing to act on in this recording, and says so.
"""
import json
import math
import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..components.component import ComponentError, find_component
from ..components.steps import check_set_times, fit
from ..themes.theme import NAME
from ..video.callouts import MAX_STEPS, Callout, CalloutError, Steps, check_steps, check_text
from ..video.clock import FPS, FRAME, Clock, whole_frames
from ..video.marks import Spotlight
from ..video.overlays import FADE, Slide
from ..video.render import HEIGHT, WIDTH, View, Zoom, between
from .pacing import Finder, pace
from .reword import Row, Voices, spoken_again
from .saved import Recording

START = "(start)"
ZOOM_SECONDS = 0.7  # as in Demo.zoom
NUMBERS = {"offset": (0, 86400), "seconds": (0, 60), "scale": (1, 10),
           "x": (0, WIDTH), "y": (0, HEIGHT)}  # field -> lowest and highest
ZOOM_FIELDS = ("line", *NUMBERS)
Item = Slide | Zoom | Callout | Spotlight | Steps


class EditsError(Exception):
    """The edits file can't be read, or something in it is wrong."""


class _Skip(Exception):
    """This recording has nothing for the edit to act on. The message says what is missing."""


@dataclass(frozen=True)
class Edits:
    """The file as it is written, once `load` has checked it."""
    path: Path
    captions: dict[str, str] = field(default_factory=dict)  # by narration key
    slides: dict[str, dict] = field(default_factory=dict)  # by reference, as are zooms
    zooms: dict[str, dict] = field(default_factory=dict)
    add_zooms: list[dict] = field(default_factory=list)
    callouts: dict[str, dict] = field(default_factory=dict)
    spotlights: dict[str, dict] = field(default_factory=dict)
    steps: dict[str, dict] = field(default_factory=dict)
    cuts: list[dict] = field(default_factory=list)
    narration: dict[str, str] = field(default_factory=dict)  # by narration key
    theme: str | None = None  # instead of the one it was recorded with


@dataclass(frozen=True)
class Part:
    """A slide, zoom, callout, spotlight or set of steps, and what the edits did to it."""
    line: str  # the narration key it comes after, or START
    ref: str  # what the edits file calls it, or "" if it was added there
    item: Item
    change: str = ""  # or "edited", "added" or "removed"
    entry: dict | None = None  # what the file has for it, if it was added there


@dataclass(frozen=True)
class Edited:
    recording: Recording  # with its own times, as if nothing was cut; lines have their new length
    parts: list[Part]  # including removed ones
    skipped: list[str]
    cuts: list[tuple[float, float]]  # in order, in seconds from the start of the recording
    clock: Clock  # makes the cuts, and room for the new narration
    narration: dict[str, str] = field(default_factory=dict)  # the new wording, by key
    shortened: list[tuple[float, float]] = field(default_factory=list)  # on the capture clock
    warnings: list[str] = field(default_factory=list)  # edits that were made, but may look wrong
    held: dict[str, tuple[float, float]] = field(default_factory=dict)  # by line: see `Paced`
    # why each was skipped, and where it is in the file, such as ("zooms", "a/zoom1")
    reasons: list[tuple[str, tuple]] = field(default_factory=list)


def file_for(script: Path) -> Path:
    return script.with_name(f"{script.stem}.edits.json")


def load(path: Path) -> Edits:
    """Read and check the whole file. No file means no edits."""
    try:
        text = path.read_bytes()
    except FileNotFoundError:
        return Edits(path)
    except OSError as e:
        raise EditsError(f"can't read {path}: {e}") from None
    return check(path, parse(path, text))


def parse(path: Path, text: bytes) -> object:
    """What is in the file, which `check` may still refuse."""
    try:
        data = json.loads(text.decode("utf-8"), object_pairs_hook=_no_repeats)
        _check_characters(data)
        return data
    except EditsError as e:
        raise EditsError(f"{path}: {e}") from None
    except (ValueError, RecursionError) as e:
        raise EditsError(f"can't read {path}: {e}") from None


def check(path: Path, data: object) -> Edits:
    try:
        return _check(path, data)
    except EditsError as e:
        raise EditsError(f"{path}: {e}") from None


def _no_repeats(pairs: list[tuple[str, object]]) -> dict:
    """JSON would keep only the last of two entries with one name, and lose the other."""
    names = [name for name, _ in pairs]
    for name in names:
        if names.count(name) > 1:
            raise EditsError(f"{name!r} is there twice; put both changes in one entry")
    return dict(pairs)


def _check_characters(data: object) -> None:
    """JSON allows half of an emoji's two \\u escapes, which can't be drawn or printed."""
    try:
        json.dumps(data, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError as e:
        raise EditsError(f"{e.object[e.start]!r} is only half of a character; "
                         "write the whole character, or both of its \\u escapes") from None


def _check(path: Path, data: object) -> Edits:
    data = _object(data, "the file", ("captions", "slides", "zooms", "add_zooms", "callouts",
                                      "spotlights", "steps", "cuts", "narration", "theme"))
    captions = _object(data.get("captions", {}), "captions")
    for key, text in captions.items():
        if not isinstance(text, str):
            raise EditsError(f"captions: {key!r} must be text, got {text!r}")
    slides = _object(data.get("slides", {}), "slides")
    for ref, edit in slides.items():
        _check_slide(_reference(ref, "slide"), edit)
    zooms = _object(data.get("zooms", {}), "zooms")
    for ref, edit in zooms.items():
        where = _reference(ref, "zoom")
        edit = _object(edit, where, (*ZOOM_FIELDS, "remove"))
        if not edit:
            raise EditsError(f"{where} doesn't say what to change")
        if "remove" in edit and (edit["remove"] is not True or len(edit) > 1):
            raise EditsError(f'{where}: to remove it, write only {{"remove": true}}')
        _check_zoom(where, edit)
    add_zooms = data.get("add_zooms", [])
    if not isinstance(add_zooms, list):
        raise EditsError(f"add_zooms must be a list [...], got {add_zooms!r}")
    for i, edit in enumerate(add_zooms, start=1):
        where = f"add_zooms number {i}"
        edit = _object(edit, where, ZOOM_FIELDS)
        for name in ("line", "scale"):
            if name not in edit:
                raise EditsError(f"{where} needs {name!r}")
        _check_zoom(where, edit)
    callouts = _object(data.get("callouts", {}), "callouts")
    for ref, edit in callouts.items():
        where = _reference(ref, "callout")
        edit = _object(edit, where, ("text", "remove"))
        if len(edit) != 1 or edit.get("remove", True) is not True:
            raise EditsError(f'{where}: write {{"text": "New words"}} or {{"remove": true}}')
        try:
            check_text(edit.get("text", "-"))
        except CalloutError as e:
            raise EditsError(f"{where}: {e}") from None
    spotlights = _object(data.get("spotlights", {}), "spotlights")
    for ref, edit in spotlights.items():
        where = _reference(ref, "spotlight")
        if _object(edit, where, ("remove",)).get("remove") is not True:
            raise EditsError(f'{where}: to remove it, write {{"remove": true}}')
    steps = _object(data.get("steps", {}), "steps")
    for ref, edit in steps.items():
        where = _reference(ref, "steps")
        edit = _object(edit, where, ("steps", "remove"))
        if len(edit) != 1 or edit.get("remove", True) is not True:
            raise EditsError(f'{where}: write {{"steps": [0, null, 4]}} or {{"remove": true}}')
        try:
            check_steps(MAX_STEPS, edit.get("steps", []), math.inf)
        except CalloutError as e:
            raise EditsError(f"{where}: {e}") from None
    cuts = data.get("cuts", [])
    _check_cuts(cuts)
    narration = _object(data.get("narration", {}), "narration")
    for key, text in narration.items():
        if not isinstance(text, str) or not text.strip():
            raise EditsError(f"narration: {key!r} must be the words to say, got {text!r}; "
                             "to remove a line, cut it")
    theme = data.get("theme")
    if "theme" in data and not (isinstance(theme, str) and NAME.fullmatch(theme)):
        raise EditsError(f"theme must be the name of a theme, got {theme!r}")
    return Edits(path, captions, slides, zooms, add_zooms, callouts, spotlights, steps, cuts,
                 narration, theme)


def _object(value: object, where: str, fields: tuple[str, ...] | None = None) -> dict:
    if not isinstance(value, dict):
        raise EditsError(f"{where} must be an object {{...}}, got {value!r}")
    for name in value:
        if fields and name not in fields:
            raise EditsError(f"{where} can't have {name!r}; choose from: {', '.join(fields)}")
    return value


def _reference(ref: str, kind: str) -> str:
    several = kind if kind == "steps" else f"{kind}s"
    if not re.fullmatch(rf".*/{kind}[1-9][0-9]*", ref, re.DOTALL):
        raise EditsError(f"{several}: {ref!r} isn't {'' if kind == several else 'a '}{kind}; write "
                         f"it like 'intro/{kind}1', as `showrunner timeline` prints it")
    return f"{several}: {ref!r}"


def _check_slide(where: str, edit: object) -> None:
    """The edit names the component so that its settings can be checked before recording."""
    edit = _object(edit, where, ("component", "settings", "steps"))
    if not isinstance(edit.get("component"), str):
        raise EditsError(f"{where} needs 'component', the kind of slide it is, such as \"title\"")
    settings = _object(edit.get("settings", {}), f"{where}: settings")
    if not settings and "steps" not in edit:
        raise EditsError(f"{where} needs 'settings' or 'steps' that say what to change")
    try:
        component = find_component(edit["component"])
        component.check_some(settings)
        check_set_times(edit.get("steps", []))
    except ComponentError as e:
        raise EditsError(f"{where}: {e}") from None
    for name in settings:
        if component.is_image(name):  # a render may only use what is in the recording
            raise EditsError(f"{where}: {name} can't be changed here, as images are copied into "
                             "the recording; change it in the demo script and record again")


def _check_number(where: str, name: str, value: object, low: float, high: float) -> None:
    if (not isinstance(value, (int, float)) or isinstance(value, bool)
            or not low <= value <= high):  # refuses NaN too
        raise EditsError(f"{where}: {name} must be a number from {low} to {high}, got {value!r}")


def _check_zoom(where: str, edit: dict) -> None:
    if not isinstance(edit.get("line", ""), str):
        raise EditsError(f"{where}: line must be a narration key, got {edit['line']!r}")
    for name, (low, high) in NUMBERS.items():
        _check_number(where, name, edit.get(name, low), low, high)
    if edit.get("scale") == 1 and edit.keys() & {"x", "y"}:
        raise EditsError(f"{where}: x and y do nothing at scale 1, which is the whole page; "
                         "leave them out or give a larger scale")


def _check_cuts(cuts: object) -> None:
    if not isinstance(cuts, list):
        raise EditsError(f"cuts must be a list [...], got {cuts!r}")
    for i, cut in enumerate(cuts, start=1):
        where = f"cuts number {i}"
        _object(cut, where, ("from", "to"))
        for name in ("from", "to"):
            if name not in cut:
                raise EditsError(f"{where} needs {name!r}")
            _check_number(where, name, cut[name], 0, 86400)
        if cut["to"] < cut["from"]:
            raise EditsError(f"{where} is backwards: it goes from {cut['from']} to {cut['to']}")
        if cut["to"] - cut["from"] < FRAME - 1e-6:
            raise EditsError(f"{where} is shorter than a frame, which is 1/{FPS} s")
    ordered = sorted(enumerate(cuts, start=1), key=lambda x: x[1]["from"])
    for (i, a), (j, b) in zip(ordered, ordered[1:]):
        if b["from"] < a["to"]:
            raise EditsError(f"cuts number {i} and {j} overlap; write them as one, "
                             f"from {a['from']} to {max(a['to'], b['to'])}")


def sections(recording: Recording) -> dict[str, tuple[float, float]]:
    """The start and end of START and of each line, which lasts until the next one starts."""
    lines = sorted(recording.lines, key=lambda x: x.start)
    starts = [(START, recording.trim_start), *((x.key, x.start) for x in lines)]
    ends = [*(x.start for x in lines), recording.end]
    return {name: (start, end) for (name, start), end in zip(starts, ends)}


def _find_parts(recording: Recording) -> dict[str, Part]:
    """Every slide, zoom, callout, spotlight and set of steps by reference.

    They go by the order things happened in, never by how long they took, so recording again
    gives the same references. The zoom out behind a slide isn't listed: see `_in_sequence`.
    """
    lines = sorted(recording.lines, key=lambda x: x.start)
    resets = {Zoom(x.start + FADE, 0.0, View()) for x in recording.slides}
    found: dict[str, Part] = {}
    counts: dict[str, int] = {}

    def add(kind: str, item: Item, before: list[str]) -> None:
        line = before[-1] if before else START
        counts[f"{line}/{kind}"] = n = counts.get(f"{line}/{kind}", 0) + 1
        found[f"{line}/{kind}{n}"] = Part(line, f"{line}/{kind}{n}", item)

    for slide in recording.slides:  # one with a line spoken over it starts just before that line
        add("slide", slide, [x.key for x in lines if x.start < slide.end])
    for zoom in recording.zooms:
        if zoom not in resets:
            add("zoom", zoom, [x.key for x in lines if x.start <= zoom.start])
    for kind, items in (("callout", recording.callouts), ("spotlight", recording.spotlights),
                        ("steps", recording.steps)):
        for item in items:
            add(kind, item, [x.key for x in lines if x.start <= item.start])
    return found


def _find(parts: dict[str, Part], spans: dict[str, tuple[float, float]], ref: str) -> Part:
    if ref in parts:
        return parts[ref]
    line, _, name = ref.rpartition("/")
    if line not in spans:
        raise _Skip(f"there is no narration line {line!r}")
    raise _Skip(f"{line!r} has no {name}")


def _aim(view: View) -> tuple[float, float]:
    """Where to point a view of another size so that it still shows what `view` was for.

    The recording doesn't say what that was. It is near the middle, unless the view was stopped
    by an edge of the page: then it is somewhere towards that edge, so aim at the edge.
    """
    def along(start: float, size: float, page: float) -> float:
        low, high = start == 0, start == page - size
        if low == high:
            return start + size / 2
        return 0.0 if low else page

    return along(view.x, view.width, WIDTH), along(view.y, view.height, HEIGHT)


def _change_zoom(zoom: Zoom, line: str, edit: dict, recording: Recording,
                 spans: dict[str, tuple[float, float]]) -> Zoom:
    """`zoom`, which comes after `line`, with the fields that `edit` gives."""
    start, view = zoom.start, zoom.view
    if "line" in edit or "offset" in edit:
        line, offset = edit.get("line", line), edit.get("offset", 0)
        if line not in spans:
            raise _Skip(f"there is no narration line {line!r}")
        begins, ends = spans[line]
        start = begins + offset
        if start >= ends:
            raise _Skip(f"offset {offset} is too late: {line!r} and what follows it last "
                        f"{ends - begins:.2f} s")
        if any(x.start <= start < x.end for x in recording.slides):
            raise _Skip(f"a slide covers the app at offset {offset} from {line!r}")
    if edit.keys() & {"scale", "x", "y"}:
        x, y = _aim(view)
        view = View.around(edit.get("x", x), edit.get("y", y),
                           WIDTH / edit["scale"] if "scale" in edit else view.width)
        if view == View() and edit.keys() & {"x", "y"}:
            raise _Skip("x and y do nothing here, as it shows the whole page; "
                        "give a scale above 1 too")
    return Zoom(start, edit.get("seconds", zoom.duration), view)


def _in_sequence(zooms: list[Zoom], slides: list[Slide]) -> list[Zoom]:
    """Put zooms in an order the renderer can play, one at a time.

    - Every slide puts the camera back to the whole page while it covers the app, as in a demo.
    - A zoom that starts while the last one is still moving takes over from where that got to.
    """
    resets = [Zoom(min(x.start + FADE, x.end), 0.0, View()) for x in slides]
    result: list[Zoom] = []
    for zoom in sorted([*zooms, *resets], key=lambda x: x.start):
        if result and result[-1].start + result[-1].duration > zoom.start:
            last = result.pop()
            result.append(_stop(last, result[-1].view if result else View(), zoom.start))
        if zoom.view != (result[-1].view if result else View()):
            result.append(zoom)
    return result


def _stop(zoom: Zoom, before: View, at: float) -> Zoom:
    """End a zoom from the view `before` early, where it has got to by then."""
    part = (at - zoom.start) / zoom.duration
    return Zoom(zoom.start, at - zoom.start, between(before, zoom.view, part))


def _make_cut(start: float, end: float, recording: Recording, clock: Clock) -> Clock:
    """`clock` with one more cut, given in seconds from the start of the recording.

    A cut may remove a whole line, but not part of one. Times can be half a frame out, which is
    more than a person loses by copying the rounded ones that `timeline` prints.
    """
    zero, length = recording.trim_start, recording.end - recording.trim_start
    if start >= length - FRAME or end > length + FRAME / 2:
        raise _Skip(f"the recording ends at {length:.2f}")
    chopped = [(x.key, a, b) for x in recording.lines
               for a, b in [(x.start - zero, x.start - zero + x.duration)]
               if any(a + FRAME / 2 < t < b - FRAME / 2 for t in (start, end))]
    if chopped:
        keep_from = max([start, *(b for _, a, b in chopped if a < start)])
        keep_to = min([end, *(a for _, a, b in chopped if b > end)])
        before, after = min(a for _, a, _ in chopped), max(b for _, _, b in chopped)
        drop_from, drop_to = min(start, before), max(end, after)
        keep = (f"cut {keep_from:.2f} to {keep_to:.2f}" if keep_to - keep_from >= FRAME
                else f"end the cut by {before:.2f} or start it at {after:.2f}")
        names = " and ".join(f"{key!r} (spoken from {a:.2f} to {b:.2f})" for key, a, b in chopped)
        what = "it" if len(chopped) == 1 else "them"
        raise _Skip(f"it would chop through the narration of {names}. To keep {what}, {keep}; "
                    f"to remove {what}, cut {drop_from:.2f} to {drop_to:.2f}")
    to = math.inf if end > length - FRAME else zero + whole_frames(end)  # no last frame left over
    longer = Clock(tuple(sorted([*clock.cuts, (zero + whole_frames(start), to)])))
    if longer.at(recording.end) - zero < FRAME:
        raise _Skip("it would leave nothing of the video")
    return longer


def to_speak(recording: Recording, edits: Edits) -> list[Row]:
    """The lines that need other audio than the recording has. One that is cut out doesn't."""
    clock = apply(recording, edits).clock
    heard = {x.key for x in recording.lines if clock.span(x.start, x.start + x.duration)}
    rows = spoken_again([(x.key, x.text) for x in recording.lines], edits.narration)
    return [x for x in rows if x[0] in heard]


def apply(recording: Recording, edits: Edits, voices: Voices | None = None,
          find: Finder | None = None) -> Edited:
    """Make the edits to a copy of `recording`. Skipped ones leave things as recorded.

    `voices` has the audio and length of each line to speak again. Without it, lines keep theirs.
    `find`: see `pace`.
    """
    spans, parts = sections(recording), _find_parts(recording)
    skipped, reasons = [], []
    lines = {x.key: x for x in recording.lines}
    added = []

    def skip(what: str, why: object, *at: object) -> None:
        skipped.append(f"{what}: {why}")
        reasons.append((str(why), at))

    narration = {}
    for key, text in edits.narration.items():
        if key not in lines:
            skip(f"narration {key!r}", f"there is no narration line {key!r}", "narration", key)
        else:
            narration[key] = text
            lines[key] = replace(lines[key], text=text)
    for key, text in edits.captions.items():
        if key not in lines:
            skip(f"caption {key!r}", f"there is no narration line {key!r}", "captions", key)
        elif not recording.captions:
            skip(f"caption {key!r}", "this demo has captions turned off", "captions", key)
        else:
            lines[key] = replace(lines[key], text=text)

    for ref, edit in edits.slides.items():
        try:
            part = _find(parts, spans, ref)
            slide = part.item
            if slide.component != edit["component"]:
                raise _Skip(f"it is a {slide.component!r} slide, not {edit['component']!r}")
            _, wrong = fit(edit.get("steps", []), slide.end - slide.start)
            if wrong:
                raise _Skip("; ".join(wrong))
            slide = replace(slide, settings={**slide.settings, **edit.get("settings", {})},
                            steps=edit.get("steps", slide.steps))
            parts[ref] = replace(part, item=slide, change="edited")
        except _Skip as e:
            skip(f"slide {ref!r}", e, "slides", ref)

    for ref, edit in edits.zooms.items():
        try:
            part = _find(parts, spans, ref)
            if "remove" in edit:
                parts[ref] = replace(part, change="removed")
            else:
                zoom = _change_zoom(part.item, part.line, edit, recording, spans)
                parts[ref] = Part(edit.get("line", part.line), ref, zoom, "edited")
        except _Skip as e:
            skip(f"zoom {ref!r}", e, "zooms", ref)
    for i, edit in enumerate(edits.add_zooms, start=1):
        try:
            zoom = _change_zoom(Zoom(0.0, ZOOM_SECONDS, View()), edit["line"],
                                {"offset": 0, **edit}, recording, spans)
            added.append(Part(edit["line"], "", zoom, "added", edit))
        except _Skip as e:
            skip(f"add_zooms number {i}", e, "add_zooms", edit)
    for ref, edit in edits.callouts.items():
        try:
            part = _find(parts, spans, ref)
            parts[ref] = (replace(part, change="removed") if "remove" in edit else
                          replace(part, item=replace(part.item, **edit), change="edited"))
        except _Skip as e:
            skip(f"callout {ref!r}", e, "callouts", ref)
    for ref in edits.spotlights:
        try:
            parts[ref] = replace(_find(parts, spans, ref), change="removed")
        except _Skip as e:
            skip(f"spotlight {ref!r}", e, "spotlights", ref)
    for ref, edit in edits.steps.items():
        try:
            part = _find(parts, spans, ref)
            if "remove" in edit:
                parts[ref] = replace(part, change="removed")
                continue
            # a wrong number of them is reported as the video is built, as a slide's is
            _, wrong = fit(edit["steps"], part.item.end - part.item.start)
            if wrong:
                raise _Skip("; ".join(wrong).replace("the slide", "the set"))
            parts[ref] = replace(part, item=replace(part.item, **edit), change="edited")
        except _Skip as e:
            skip(f"steps {ref!r}", e, "steps", ref)

    cuts, clock = [], Clock()
    for i, cut in enumerate(edits.cuts, start=1):
        try:
            clock = _make_cut(cut["from"], cut["to"], recording, clock)
            cuts.append((cut["from"], cut["to"]))
        except _Skip as e:
            skip(f"cuts number {i} ({cut['from']} to {cut['to']})", e, "cuts", cut)

    everything = [*parts.values(), *added]
    slides = [x.item for x in everything if isinstance(x.item, Slide)]
    zooms = recording.zooms
    if any(x.change for x in everything if isinstance(x.item, Zoom)):
        zooms = _in_sequence([x.item for x in everything
                              if isinstance(x.item, Zoom) and x.change != "removed"], slides)
    callouts, spotlights, steps = (
        [x.item for x in everything if isinstance(x.item, kind) and x.change != "removed"]
        for kind in (Callout, Spotlight, Steps))
    result = replace(recording, lines=list(lines.values()), slides=slides, zooms=zooms,
                     callouts=callouts, spotlights=spotlights, steps=steps)
    paced = pace(result, voices or {}, clock, find)
    return Edited(replace(result, lines=paced.lines), everything, skipped, sorted(cuts),
                  paced.clock, narration, paced.shortened, paced.warnings, paced.held,
                  reasons)


def warn(result: Edited, edits: Edits) -> None:
    for what in result.skipped:
        print(f"showrunner: warning: skipped an edit in {edits.path}: {what}", file=sys.stderr)
    for what in result.warnings:
        print(f"showrunner: warning: {what}", file=sys.stderr)


def edited(recording: Recording, edits: Edits, voices: Voices | None = None) -> Edited:
    """What to build the video from. Edits that had to be skipped are reported on stderr."""
    result = apply(recording, edits, voices)
    warn(result, edits)
    return result
