"""What the page needs to play a kept recording as its video will be.

The timing is worked out here, by the code that builds the video, and sent as a plain list of what
to show when. Each slide, caption, ring and pulse is drawn in a frame of its own, by the scripts
and the CSS that draw it for the video. So all that the page does itself is to follow the list.

Times are in seconds from the start of the recording's first moment in the video. Those of what is
on the page, and of the camera, are the recording's own. The rest are the video's: see clock.py.
"""
import html
import math
from urllib.parse import quote

from ..components.component import FILL_JS, find_component
from ..components.steps import fit, speech_over, step_times
from ..recording.edits import Edited
from ..themes.editor import folder_version
from ..themes.theme import DEFAULT, Theme
from ..video.animation import HEIGHT, SEEK, SETTLE, WIDTH
from ..video.clock import FPS, Clock
from ..video.compose import place_speech
from ..video.marks import mark_html, place_marks
from ..video.overlays import (CAPTION_BOTTOM, CAPTION_MARGIN, FITS, PLACE, SHIFT, caption_cues,
                              caption_html, place_captions, place_slides, too_long)
from ..video.render import View, Zoom, between, fades_in


def plan(result: Edited, refs: list[str], theme: Theme, sounds: dict[str, str],
         images: str) -> dict:
    """`refs`: what the edits file calls each slide, in order. `sounds`: where the page can get
    the audio of each line that has some, by key. `images`: the address of the recording's image
    files."""
    recording, clock = result.recording, result.clock
    zero, end = recording.trim_start, recording.end
    spoken = place_speech(recording, clock)
    version = folder_version(theme.css.parent) if theme.css else "0"

    def frame(component: str = "-") -> str:
        return f"/overlay/{theme.name}/{version}/{component}"

    overlays = [{
        "id": f"mark{i}", "frame": frame(), "onPage": True, "start": mark.start - zero,
        "end": mark.end - zero, "fadeIn": 0, "fadeOut": fade, "draw": {"html": mark_html(mark)}}
        for i, (mark, fade) in enumerate(place_marks(recording.marks, zero, end))]
    shown = [ref for ref, x in zip(refs, recording.slides) if clock.span(x.start, x.end)]
    for ref, x in zip(shown, place_slides(recording.slides, end, clock)):
        slide, component = x.slide, find_component(x.slide.component)
        source, settings = component.markup(
            slide.settings, {x.name: f"{images}/{quote(x.name)}" for x in slide.images})
        overlays.append({
            "id": ref, "frame": frame(component.name), "onPage": False,
            "start": slide.start - zero, "end": x.end - zero,
            "fadeIn": x.fade_in if fades_in(slide.start, zero) else 0, "fadeOut": x.fade_out,
            "draw": {"source": source, "settings": settings, "set": slide.steps,
                     "length": slide.end - slide.start, "tooLong": too_long(theme),
                     "speech": speech_over(slide.start, slide.end, list(spoken.values()))}})
    if recording.captions:
        cues = caption_cues([(x.key, x.text) for x in recording.lines], spoken)
        overlays += [{
            "id": f"caption{i}", "frame": frame(), "onPage": False, "start": x.start - zero,
            "end": x.end - zero, "fadeIn": 0, "fadeOut": 0,
            "draw": {"html": caption_html(x), "bottom": CAPTION_BOTTOM - CAPTION_MARGIN}}
            for i, x in enumerate(place_captions(cues, end, clock))]
    return {
        "zero": zero, "length": end - zero, "duration": clock.at(end) - zero,
        "keep": _kept(clock, zero, end),
        "holds": [{"at": at - zero, "seconds": seconds} for at, seconds in clock.holds],
        "camera": camera(recording.zooms, zero), "overlays": overlays,
        "sounds": [{"line": key, "url": sounds[key], "start": start - zero,
                    "end": start + length - zero}
                   for key, (start, length) in spoken.items() if key in sounds]}


def _kept(clock: Clock, zero: float, end: float) -> list[dict]:
    """The sections that are left, and when each starts in the video. A hold starts a new one."""
    kept, start = [], zero
    for a, b in sorted([*clock.cuts, *((at, at) for at, _ in clock.holds), (end, end)]):
        if start < min(a, end):
            kept.append({"from": start - zero, "to": min(a, end) - zero,
                         "at": clock.at(start) - zero})
        start = max(start, min(b, end))
    return kept


def camera(zooms: list[Zoom], zero: float) -> list[list[float]]:
    """The time and view (x, y and width) at each frame of every zoom. It is still in between."""
    points, before = [], View()
    for zoom in zooms:
        steps = max(1, math.ceil(zoom.duration * FPS))
        for i in range(steps + 1):
            view = between(before, zoom.view, i / steps)
            points.append([round(zoom.start - zero + zoom.duration * i / steps, 4),
                           round(view.x, 3), round(view.y, 3), round(view.width, 3)])
        before = zoom.view
    return points


def times(count: int, given: list[float | None], length: float,
          speech: tuple[float, float]) -> list[float]:
    """When a slide's steps happen. Only its frame can count them: see fill.js."""
    usable, _ = fit(given, length, count)
    return step_times(count, usable, length, speech)


def overlay_page(theme: str, version: str, component: str) -> str:
    """An empty page that draws what it is given, and can show any moment of its animation.

    The steps are those of overlays.draw_overlay. `draw` gives back what is wrong, if anything."""
    sheets = ["/base.css"]
    if component != "-":
        sheets.append(f"/component/{quote(find_component(component).name)}.css")
    if theme != DEFAULT:
        sheets.append(f"/theme/{quote(theme)}/v/{quote(version)}/theme.css")
    links = "".join(f'<link rel="stylesheet" href="{html.escape(x)}">' for x in sheets)
    return f"""<!doctype html><meta charset="utf-8">{links}
<body style="margin:0;background:none"><script>
const fill = {FILL_JS.read_text(encoding="utf-8")};
const settle = {SETTLE}, fits = {FITS}, place = {PLACE}, shift = {SHIFT};
window.seek = {SEEK};
const ask = async (url, body) =>
  (await fetch(url, {{ method: 'POST', body: JSON.stringify(body) }})).json();
let turn = 0;
async function draw(given) {{
  const mine = ++turn;
  let body = given.html;
  if (body === undefined) {{
    const {{ source, settings, set, length, speech }} = given;
    let [text, count] = fill([source, settings, [], length]);
    if (text !== null && count) {{
      const {{ times }} = await ask('/steps', {{ count, set, length, speech }});
      if (mine !== turn) return '';
      [text] = fill([source, settings, times, length]);
    }}
    if (text === null) return count;
    body = text;
  }}
  const put = () => {{
    document.body.style = 'margin:0;background:none';
    document.body.innerHTML = body;
  }};
  put();
  settle('*');
  document.body.offsetWidth;  // asks for the fonts
  await document.fonts.ready;
  const loaded = () => Promise.all([...document.images].map((x) => x.decode()));
  await loaded();
  if (mine !== turn) return '';
  const wrong = given.tooLong && body.includes('data-fits') && !fits() ? given.tooLong : '';
  const move = document.querySelector('#o') && place([{WIDTH}, {HEIGHT} - (given.bottom ?? 0)]);
  put();
  if (move) shift(move);
  await loaded();
  if (mine !== turn) return '';
  seek(0);
  return wrong;
}}
</script>"""
