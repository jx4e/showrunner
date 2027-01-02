"""Build the finished mp4 from a recording. Needs nothing from the demo or the app."""
from pathlib import Path

from playwright.sync_api import Browser

from ..recording.saved import Recording
from ..themes.theme import Theme
from .overlays import caption_cues, render_overlays
from .render import Cue, mux


def compose(browser: Browser, work: Path, recording: Recording, theme: Theme, out: Path) -> Path:
    captions = caption_cues([(x.key, x.text) for x in recording.lines],
                            {x.key: (x.start, x.duration) for x in recording.lines}
                            ) if recording.captions else []
    overlays = render_overlays(browser, work, recording.slides, captions, recording.end, theme,
                               [(x.start, x.duration) for x in recording.lines])
    cues = [Cue(x.audio, x.start) for x in recording.lines if x.audio is not None]
    return mux(recording.raw, cues, out, trim_start=recording.trim_start,
               zooms=recording.zooms, overlays=overlays)
