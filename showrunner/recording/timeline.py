"""`showrunner timeline`: what is in a recording, and what the edits file calls each thing."""
import json

from ..components.component import find_component
from ..video.callouts import Callout, Steps
from ..video.clock import Clock
from ..video.marks import Spotlight
from ..video.overlays import Slide
from ..video.render import WIDTH, Zoom
from .edits import START, Edited, Item, Part, sections
from .saved import Recording

QUIET = 2.0  # seconds; `showrunner check` calls 2.5 a gap


def describe(recording: Recording, edited: Edited) -> str:
    """Each narration line, then the slides, zooms, callouts, spotlights and steps that follow it,
    with the edits made.

    Lines, cuts and quiet waits are timed from the start of the recording, and the rest (`+`) from
    the start of their line. Where cuts or new wording make the time in the video differ, that is
    added. A new length is "about" right if it is only worked out from the words.
    """
    spoken = {x.key: x for x in recording.lines}
    now = {x.key: x for x in edited.recording.lines}
    zero, clock = recording.trim_start, edited.clock
    spans = [*((zero + a, f"cut until {b:.2f}, {b - a:.2f} s") for a, b in edited.cuts),
             *((a, f"pause taken out until {b - zero:.2f}, {b - a:.2f} s")
               for a, b in edited.shortened),
             *((at, f"picture held for {seconds:.2f} s") for at, seconds in clock.holds),
             *((a, f"quiet until {b - zero:.2f}, {b - a:.2f} s{_left(clock, a, b)}")
               for a, b in quiet_waits(recording))]
    out = []
    for name, (start, until) in sections(recording).items():
        rows = [(x.item.start, f"{'':9}+{max(0.0, x.item.start - start):.2f}  "
                 f"{x.ref or 'zoom'}: {_details(x)}" + (f" [{x.change}]" if x.change else "")
                 + _left(clock, x.item.start, _end(x.item)))
                for x in edited.parts if x.line == name]
        rows += [(at, f"{at - zero:7.2f}  {text}") for at, text in spans if start <= at < until]
        if name != START:
            line = spoken[name]
            out.append(f"{start - zero:7.2f}  {name}: {_json(line.text)}, {line.duration:.2f} s"
                       + _in_video(clock, zero, start, start + line.duration))
            wording, length = edited.narration.get(name, line.text), now[name].duration
            if wording != line.text or length != line.duration:
                about = "about " if line.audio and not now[name].audio else ""
                out.append(f"{'':9}narration: {_json(wording)}, {about}{length:.2f} s "
                           + ("[edited]" if wording != line.text else "[spoken again]"))
            if now[name].text != wording:
                out.append(f"{'':9}caption: {_json(now[name].text)} [edited]")
        elif rows:
            out.append(f"{start - zero:7.2f}  {START}")
        out += [text for _, text in sorted(rows, key=lambda x: x[0])]
    out.append(f"{recording.end - zero:7.2f}  (end)"
               + _in_video(clock, zero, recording.end, recording.end))
    return "\n".join(out)


def quiet_waits(recording: Recording) -> list[tuple[float, float]]:
    """When the app is on screen and nobody speaks for QUIET seconds or more.

    Something may still be moving, so a wait is only worth a look, not always worth a cut.
    """
    busy = [*((x.start, x.start + x.duration) for x in recording.lines),
            *((x.start, x.end) for x in recording.slides), (recording.end, recording.end)]
    waits, since = [], recording.trim_start
    for start, end in sorted(busy):
        if start - since >= QUIET:
            waits.append((since, start))
        since = max(since, end)
    return waits


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _end(item: Item) -> float:
    return item.start + item.duration if isinstance(item, Zoom) else item.end


def _in_video(clock: Clock, zero: float, start: float, end: float) -> str:
    """Where a line is once the edits are made, if that isn't where it was."""
    span = clock.span(start, end)
    if span is None:
        return " [cut]"
    return f" [{span[0] - zero:.2f} in the video]" if span[0] != start else ""


def _left(clock: Clock, start: float, end: float) -> str:
    """What the edits make of the length of a slide, a zoom's movement, a callout or a wait."""
    removed = clock.removed(start, end)
    if not removed:
        return ""
    if clock.span(start, end) is None:
        return " [cut]"
    return f" [{end - start - removed:.2f} s {'left' if removed > 0 else 'in the video'}]"


def _details(part: Part) -> str:
    item = part.item
    if isinstance(item, Slide):
        settings = {name: item.settings.get(name, x.get("default"))
                    for name, x in find_component(item.component).settings.items()}
        return (f"{item.component} {_json(settings)}, {item.end - item.start:.2f} s"
                + (f", steps {_json(item.steps)}" if item.steps else ""))
    if isinstance(item, Callout):
        return f"{_json(item.text)}, {item.end - item.start:.2f} s"
    if isinstance(item, Spotlight):
        return (f"x {item.x + item.width / 2:.0f}, y {item.y + item.height / 2:.0f}, "
                f"{item.end - item.start:.2f} s")
    if isinstance(item, Steps):
        return (f"{len(item.elements)} markers, {item.end - item.start:.2f} s"
                + (f", steps {_json(item.steps)}" if item.steps else ""))
    x, y = item.view.center
    return (f"scale {WIDTH / item.view.width:.4g}, x {x:.0f}, y {y:.0f}, "
            f"seconds {item.duration:g}")
