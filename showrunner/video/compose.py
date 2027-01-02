"""Build the finished mp4 from a recording. Needs nothing from the demo or the app."""
from pathlib import Path

from playwright.sync_api import Browser

from ..recording.saved import Recording
from ..themes.theme import Theme
from .clock import Clock
from .marks import render_marks
from .overlays import caption_cues, render_overlays
from .render import Cue, mux


def compose(browser: Browser, work: Path, recording: Recording, theme: Theme, out: Path,
            clock: Clock = Clock()) -> Path:
    """`clock` has the cuts to make. The recording's own times are as if there were none."""
    captions = caption_cues([(x.key, x.text) for x in recording.lines],
                            {x.key: (x.start, x.duration) for x in recording.lines}
                            ) if recording.captions else []
    marks = render_marks(browser, work, recording.marks, recording.trim_start, recording.end, theme)
    overlays = render_overlays(browser, work, recording.slides, captions, recording.end, theme,
                               [(x.start, x.duration) for x in recording.lines], clock)
    cues = [Cue(x.audio, span[0]) for x in recording.lines if x.audio is not None
            and (span := clock.span(x.start, x.start + x.duration))]
    return mux(recording.raw, cues, out, trim_start=recording.trim_start,
               zooms=recording.zooms, overlays=[*marks, *overlays], clock=clock)
