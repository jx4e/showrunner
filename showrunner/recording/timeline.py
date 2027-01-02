"""`showrunner timeline`: what is in a recording, and what the edits file calls each thing."""
import json

from ..components.component import find_component
from ..video.overlays import Slide
from ..video.render import WIDTH
from .edits import START, Edited, Part, sections
from .saved import Recording


def describe(recording: Recording, edited: Edited) -> str:
    """Each narration line, then the slides and zooms that follow it, with the edits made.

    Lines are timed from the start of the video, and the rest (`+`) from the start of their line.
    """
    spoken = {x.key: x for x in recording.lines}
    captions = {x.key: x.text for x in edited.recording.lines}
    out = []
    for name, (start, _) in sections(recording).items():
        parts = sorted((x for x in edited.parts if x.line == name), key=lambda x: x.item.start)
        at = f"{start - recording.trim_start:7.2f}  "
        if name != START:
            line = spoken[name]
            out.append(f"{at}{name}: {_json(line.text)}, {line.duration:.2f} s")
            if captions[name] != line.text:
                out.append(f"{'':9}caption: {_json(captions[name])} [edited]")
        elif parts:
            out.append(f"{at}{START}")
        for part in parts:
            out.append(f"{'':9}+{max(0.0, part.item.start - start):.2f}  "
                       f"{part.ref or 'zoom'}: {_details(part)}"
                       + (f" [{part.change}]" if part.change else ""))
    return "\n".join(out)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _details(part: Part) -> str:
    item = part.item
    if isinstance(item, Slide):
        settings = {name: item.settings.get(name, x.get("default"))
                    for name, x in find_component(item.component).settings.items()}
        return (f"{item.component} {_json(settings)}, {item.end - item.start:.2f} s"
                + (f", steps {_json(item.steps)}" if item.steps else ""))
    x, y = item.view.center
    return (f"scale {WIDTH / item.view.width:.4g}, x {x:.0f}, y {y:.0f}, "
            f"seconds {item.duration:g}")
