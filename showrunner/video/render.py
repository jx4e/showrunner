"""Render: apply zooms, overlays and timed narration cues to the raw capture."""
import secrets
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from .clock import FPS, Clock

WIDTH, HEIGHT = 1920, 1080
# Called with what is being done and how much of that is done, from 0 to 1.
Report = Callable[[str, float], None]
CRF = "23"
PRESET = "medium"


@dataclass(frozen=True)
class Cue:
    path: Path
    start: float  # seconds on the capture clock (t=0 is the first frame of raw.mp4)


@dataclass(frozen=True)
class View:
    """The part of the 1920x1080 page that fills the video."""
    x: float = 0.0
    y: float = 0.0
    width: float = 1920.0

    @property
    def height(self) -> float:
        return self.width * HEIGHT / WIDTH

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.width / 2, self.y + self.height / 2

    @classmethod
    def around(cls, x: float, y: float, width: float) -> "View":
        """Centred on a point, or as near as it can be without leaving the page."""
        height = width * HEIGHT / WIDTH
        return cls(min(max(x - width / 2, 0.0), WIDTH - width),
                   min(max(y - height / 2, 0.0), HEIGHT - height), width)


@dataclass(frozen=True)
class Zoom:
    """Glide from the previous view to `view`, starting at `start` on the capture clock."""
    start: float
    duration: float
    view: View


def between(a: View, b: View, part: float) -> View:
    """The view part of the way (0 to 1) through a zoom from `a` to `b`, eased as `_zoom_filter`
    has it."""
    part = part * part * (3 - 2 * part)
    return View(*(x + (y - x) * part for x, y in (
        (a.x, b.x), (a.y, b.y), (a.width, b.width))))


def view_at(zooms: Sequence[Zoom], moment: float) -> View:
    """What the camera shows at `moment` on the capture clock: _zoom_filter's sum, in Python."""
    at, x, y, width = View(), 0.0, 0.0, float(WIDTH)
    for z in zooms:
        p = min(max((moment - z.start) / max(z.duration, 0.001), 0.0), 1.0)
        p = p * p * (3 - 2 * p)
        x, y = x + (z.view.x - at.x) * p, y + (z.view.y - at.y) * p
        width += (z.view.width - at.width) * p
        at = z.view
    return View(x, y, width)


@dataclass(frozen=True)
class Overlay:
    """A PNG shown from `start` to `end` (capture clock), centred, `bottom` px from the bottom.

    If `animated`, `path` is a video with transparency instead. It plays from `start`, and its
    last frame is held until `end`. If `closes`, it stays until the video's last frame, as `end`
    can round to a frame before that.

    With `on_page`, it is part of the page instead of the video: that is its top left corner in
    page pixels, and it has as many pixels as the footage does there.
    """
    path: Path
    start: float
    end: float
    bottom: int = 0
    fade_in: float = 0.0
    fade_out: float = 0.0
    animated: bool = False
    closes: bool = False
    on_page: tuple[int, int] | None = None


def fades_in(start: float, video_start: float) -> bool:
    """Not if it opens the video, where the app would flash up first."""
    return start - video_start > 0.05


def _zoom_filter(zooms: Sequence[Zoom], trim_start: float, fps: int, now: str) -> str:
    """Each coordinate is its initial value plus one eased step per zoom. `now`: the time."""
    def track(attr: str) -> str:
        value = getattr(View(), attr)
        expr = f"{value:.3f}"
        for z in zooms:
            target = getattr(z.view, attr)
            p = f"clip(({now}-({z.start - trim_start:.3f}))/{max(z.duration, 0.001):.3f},0,1)"
            expr += f"+({target - value:.3f})*{p}*{p}*(3-2*{p})"
            value = target
        return expr

    return (f"zoompan=z='1920/({track('width')})':x='({track('x')})*iw/1920'"
            f":y='({track('y')})*iw/1920':d=1:s=1920x1080:fps={fps}")


def _video_graph(zooms: Sequence[Zoom], overlays: Sequence[Overlay], first_input: int,
                 trim_start: float, fps: int, clock: Clock) -> list[str]:
    """Filter chains from [0:v] to [vout]; overlays are inputs from `first_input` on.

    Those on the page come first, in the recording's own time. Then the cuts, zooms and holds, so
    that all treat the footage and them as one. The rest go on top, where `clock` put them.

    The frames that are left after a cut keep their time in the recording until the camera has
    moved. So after a cut the view is what it would have been, wherever in a zoom that is. A held
    frame is repeated after that, with the view it has.
    """
    changed = clock.cuts or clock.holds
    frame = (_zoom_filter(zooms, trim_start, fps, "in_time" if changed else f"on/{fps}") if zooms
             else "scale=1920:1080")
    opening = ""
    if clock.cuts:
        early = trim_start + 0.5 / fps  # half a frame, so that rounding can't pick the wrong one
        cut = "+".join(f"gte(t,{a - early:.4f})*lt(t,{b - early:.4f})" for a, b in clock.cuts)
        frame = f"select='not({cut})',{frame}"
    if changed:
        kept = Clock(clock.cuts)
        for moment, seconds in sorted(clock.holds, reverse=True):  # so none renumbers the next
            last = round((kept.at(moment) - trim_start) * fps) - 1
            frame += f",loop=loop={round(seconds * fps)}:size=1:start={last}"
        opening, frame = ":start_time=0", f"{frame},setpts=N/({fps}*TB)"
    parts, shown = [f"[0:v]fps={fps}{opening}[page]"], "page"

    def lay(i: int, o: Overlay, place: str) -> None:
        nonlocal shown
        start, length = max(0.0, o.start - trim_start), o.end - max(o.start, trim_start)
        chain = "format=rgba"
        if o.animated:
            skip = max(0.0, trim_start - o.start)  # the part that plays before the video opens
            chain = (f"fps={fps},tpad=stop=-1:stop_mode=clone,trim=start={skip:.3f}"
                     f":duration={length:.3f},setpts=PTS-STARTPTS,{chain}")
        if o.fade_in and fades_in(o.start, trim_start):
            chain += f",fade=t=in:st=0:d={o.fade_in}:alpha=1"
        if o.fade_out:
            chain += f",fade=t=out:st={max(0.0, length - o.fade_out):.3f}:d={o.fade_out}:alpha=1"
        # in microseconds, as setpts would round the start down to a whole frame of the overlay's
        parts.append(f"[{first_input + i}:v]{chain},settb=AVTB,setpts=PTS+{start:.3f}/TB[o{i}]")
        until = "" if o.closes else f"*lt(t,{start + length:.3f})"
        parts.append(f"[{shown}][o{i}]overlay={place}"
                     f":eof_action={'repeat' if o.closes else 'pass'}"
                     f":enable='gte(t,{start:.3f}){until}'[v{i}]")
        shown = f"v{i}"

    for i, o in enumerate(overlays):
        if o.on_page:
            lay(i, o, f"x={o.on_page[0]}*W/1920:y={o.on_page[1]}*W/1920")
    parts.append(f"[{shown}]{frame}[view]")
    shown = "view"
    for i, o in enumerate(overlays):
        if not o.on_page:
            lay(i, o, f"x=(W-w)/2:y=H-h-{o.bottom}")
    parts.append(f"[{shown}]format=yuv420p[vout]")
    return parts


def mux(video: Path, cues: list[Cue], out: Path, trim_start: float = 0.0, fps: int = FPS,
        zooms: Sequence[Zoom] = (), overlays: Sequence[Overlay] = (),
        clock: Clock = Clock(), report: Callable[[float], None] | None = None) -> Path:
    """Trim `video` to begin at `trim_start`, lay each cue at `cue.start - trim_start`.

    `clock` cuts and holds `video`, and `zooms` and the overlays on the page with it. It must
    already have placed `cues` and the other overlays. `report` is told how many seconds are done.

    Writes a part file then renames, so a failed mux leaves no mp4 behind. Each call has its own
    part file, so when two build the same mp4 at once the last to finish wins with a whole video.
    """
    out = Path(out)
    part = out.with_suffix(f".{secrets.token_hex(4)}.part.mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{trim_start:.3f}", "-i", str(video)]
    for cue in cues:
        cmd += ["-i", str(cue.path)]
    overlays = [o for o in overlays if o.end > max(o.start, trim_start)]
    for o in overlays:
        if o.animated:
            # every clip is open at once, and each decoding thread keeps full-screen frames
            cmd += ["-threads", "1", "-i", str(o.path)]
            continue
        length = o.end - max(o.start, trim_start)
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{length:.3f}", "-i", str(o.path)]

    parts = _video_graph(zooms, overlays, 1 + len(cues), trim_start, fps, clock)
    if cues:
        for i, cue in enumerate(cues, start=1):
            delay = cue.start - trim_start
            if delay < 0:
                raise ValueError(f"cue {cue.path} starts before trim_start")
            ms = round(delay * 1000)
            parts.append(f"[{i}:a]aresample=44100,adelay={ms}|{ms}[a{i}]")
        labels = "".join(f"[a{i}]" for i in range(1, len(cues) + 1))
        parts.append(f"{labels}amix=inputs={len(cues)}:duration=longest:normalize=0,apad[aout]")
        cmd += ["-filter_complex", ";".join(parts), "-map", "[vout]", "-map", "[aout]",
                "-c:a", "aac", "-b:a", "128k", "-shortest"]
    else:
        cmd += ["-filter_complex", ";".join(parts), "-map", "[vout]", "-an"]
    cmd += ["-c:v", "libx264", "-crf", CRF, "-preset", PRESET, "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(part)]

    try:
        if report:
            _run_reporting(cmd, report)
        else:
            subprocess.run(cmd, check=True, capture_output=True, text=True)
        part.replace(out)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return out


def _run_reporting(cmd: list[str], report: Callable[[float], None]) -> None:
    """Run ffmpeg as subprocess.run would, passing on how far it says it is."""
    cmd = [cmd[0], "-progress", "pipe:1", *cmd[1:]]
    with tempfile.TemporaryFile("w+") as errors, \
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
                             text=True) as ffmpeg:
        try:
            for line in ffmpeg.stdout:
                name, _, value = line.strip().partition("=")
                if name == "out_time_us" and value.lstrip("-").isdigit():  # N/A to begin with
                    report(max(0, int(value)) / 1e6)
        except BaseException:
            ffmpeg.kill()
            raise
        if ffmpeg.wait():
            errors.seek(0)
            raise subprocess.CalledProcessError(ffmpeg.returncode, cmd, stderr=errors.read())
