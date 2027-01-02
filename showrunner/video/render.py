"""Render: apply zooms, overlays and timed narration cues to the raw capture."""
import secrets
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

WIDTH, HEIGHT = 1920, 1080
FPS = 30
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


@dataclass(frozen=True)
class Overlay:
    """A PNG shown from `start` to `end` (capture clock), centred, `bottom` px from the bottom.

    If `animated`, `path` is a video with transparency instead. It plays from `start`, and its
    last frame is held until `end`. If `closes`, it stays until the video's last frame, as `end`
    can round to a frame before that.
    """
    path: Path
    start: float
    end: float
    bottom: int = 0
    fade_in: float = 0.0
    fade_out: float = 0.0
    animated: bool = False
    closes: bool = False


def _zoom_filter(zooms: Sequence[Zoom], trim_start: float, fps: int) -> str:
    """Each coordinate is its initial value plus one eased step per zoom."""
    def track(attr: str) -> str:
        value = getattr(View(), attr)
        expr = f"{value:.3f}"
        for z in zooms:
            target = getattr(z.view, attr)
            p = f"clip((on/{fps}-({z.start - trim_start:.3f}))/{max(z.duration, 0.001):.3f},0,1)"
            expr += f"+({target - value:.3f})*{p}*{p}*(3-2*{p})"
            value = target
        return expr

    return (f"zoompan=z='1920/({track('width')})':x='({track('x')})*iw/1920'"
            f":y='({track('y')})*iw/1920':d=1:s=1920x1080:fps={fps}")


def _video_graph(zooms: Sequence[Zoom], overlays: Sequence[Overlay], first_input: int,
                 trim_start: float, fps: int) -> list[str]:
    """Filter chains from [0:v] to [vout]; overlays are inputs from `first_input` on."""
    frame = _zoom_filter(zooms, trim_start, fps) if zooms else "scale=1920:1080"
    parts = [f"[0:v]fps={fps},{frame}[v0]"]
    for i, o in enumerate(overlays):
        start, length = max(0.0, o.start - trim_start), o.end - max(o.start, trim_start)
        chain = "format=rgba"
        if o.animated:
            skip = max(0.0, trim_start - o.start)  # the part that plays before the video opens
            chain = (f"fps={fps},tpad=stop=-1:stop_mode=clone,trim=start={skip:.3f}"
                     f":duration={length:.3f},setpts=PTS-STARTPTS,{chain}")
        if o.fade_in and start > 0.05:  # opening the video: no flash of the app first
            chain += f",fade=t=in:st=0:d={o.fade_in}:alpha=1"
        if o.fade_out:
            chain += f",fade=t=out:st={max(0.0, length - o.fade_out):.3f}:d={o.fade_out}:alpha=1"
        parts.append(f"[{first_input + i}:v]{chain},setpts=PTS+{start:.3f}/TB[o{i}]")
        until = "" if o.closes else f"*lt(t,{start + length:.3f})"
        parts.append(f"[v{i}][o{i}]overlay=x=(W-w)/2:y=H-h-{o.bottom}"
                     f":eof_action={'repeat' if o.closes else 'pass'}"
                     f":enable='gte(t,{start:.3f}){until}'[v{i + 1}]")
    parts.append(f"[v{len(overlays)}]format=yuv420p[vout]")
    return parts


def mux(video: Path, cues: list[Cue], out: Path, trim_start: float = 0.0, fps: int = FPS,
        zooms: Sequence[Zoom] = (), overlays: Sequence[Overlay] = ()) -> Path:
    """Trim `video` to begin at `trim_start`, lay each cue at `cue.start - trim_start`.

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

    parts = _video_graph(zooms, overlays, 1 + len(cues), trim_start, fps)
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
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        part.replace(out)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return out
