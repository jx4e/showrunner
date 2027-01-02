"""Build the finished mp4 from a recording. Needs nothing from the demo or the app."""
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

from playwright.sync_api import Browser

from ..recording.saved import Recording
from ..themes.theme import Theme
from .callouts import Steps, render_callouts
from .clock import Clock
from .marks import SPOTLIGHT_FADE, Spotlight, render_marks
from .overlays import caption_cues, render_overlays
from .render import Cue, Report, mux


def place_speech(recording: Recording, clock: Clock) -> dict[str, tuple[float, float]]:
    """When each line is spoken in the video, and for how long, by key. Not those cut out."""
    return {x.key: (clock.at(x.start), x.duration) for x in recording.lines
            if clock.span(x.start, x.start + x.duration)}


Shown = TypeVar("Shown", Spotlight, Steps)


def take_turns(items: Sequence[Shown], overlap: float, clock: Clock) -> list[Shown]:
    """End each when the next one starts, or `overlap` seconds later, and leave out those cut.

    Two spotlights would each dim what the other is for, and two sets of steps would both count
    from 1. It is done here, not in the recording, so that removing one, or cutting it out, gives
    its time back.
    """
    items = sorted((x for x in items if clock.span(x.start, x.end)), key=lambda x: x.start)
    ended = [replace(x, end=min([x.end, *(y.start + overlap for y in items[i + 1:])]))
             for i, x in enumerate(items)]
    return [x for x in ended if clock.span(x.start, x.end)]


def compose(browser: Browser, work: Path, recording: Recording, theme: Theme, out: Path,
            clock: Clock = Clock(), report: Report | None = None) -> Path:
    """`clock` has the cuts and holds to make. The recording's own times are as if there were none,
    apart from how long each line lasts: that is as long as its audio, which nothing cuts or holds.
    """
    length = clock.at(recording.end) - recording.trim_start

    def drawn(part: float) -> None:
        if report:
            report("Drawing the slides and captions", part)

    def muxed(seconds: float) -> None:
        report("Putting the video together", min(1.0, seconds / length))

    drawn(0.0)
    spoken = place_speech(recording, clock)
    captions = caption_cues([(x.key, x.text) for x in recording.lines], spoken
                            ) if recording.captions else []
    marks = render_marks(browser, work, recording.marks, recording.trim_start, recording.end, theme,
                         take_turns(recording.spotlights, SPOTLIGHT_FADE, clock))
    callouts = render_callouts(browser, work, recording.callouts, captions, recording.zooms,
                               recording.trim_start, recording.end, theme, clock,
                               take_turns(recording.steps, 0.0, clock), list(spoken.values()))
    overlays = render_overlays(browser, work, recording.slides, captions, recording.end, theme,
                               list(spoken.values()), clock, drawn)
    cues = [Cue(x.audio, spoken[x.key][0]) for x in recording.lines
            if x.audio is not None and x.key in spoken]
    return mux(recording.raw, cues, out, trim_start=recording.trim_start,
               zooms=recording.zooms, overlays=[*marks, *callouts, *overlays], clock=clock,
               report=muxed if report else None)
