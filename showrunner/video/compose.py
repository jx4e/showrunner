"""Build the finished mp4 from a recording. Needs nothing from the demo or the app."""
from pathlib import Path

from playwright.sync_api import Browser

from ..recording.saved import Recording
from ..themes.theme import Theme
from .callouts import render_callouts
from .clock import Clock
from .marks import render_marks
from .overlays import caption_cues, render_overlays
from .render import Cue, Report, mux


def place_speech(recording: Recording, clock: Clock) -> dict[str, tuple[float, float]]:
    """When each line is spoken in the video, and for how long, by key. Not those cut out."""
    return {x.key: (clock.at(x.start), x.duration) for x in recording.lines
            if clock.span(x.start, x.start + x.duration)}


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
    marks = render_marks(browser, work, recording.marks, recording.trim_start, recording.end, theme)
    callouts = render_callouts(browser, work, recording.callouts, captions, recording.zooms,
                               recording.trim_start, recording.end, theme, clock)
    overlays = render_overlays(browser, work, recording.slides, captions, recording.end, theme,
                               list(spoken.values()), clock, drawn)
    cues = [Cue(x.audio, spoken[x.key][0]) for x in recording.lines
            if x.audio is not None and x.key in spoken]
    return mux(recording.raw, cues, out, trim_start=recording.trim_start,
               zooms=recording.zooms, overlays=[*marks, *callouts, *overlays], clock=clock,
               report=muxed if report else None)
