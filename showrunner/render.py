"""Render: mux timed narration cues onto the raw capture."""
import subprocess
from dataclasses import dataclass
from pathlib import Path

CRF = "23"
PRESET = "medium"


@dataclass(frozen=True)
class Cue:
    path: Path
    start: float  # seconds on the capture clock (t=0 is the first frame of raw.mp4)


def mux(video: Path, cues: list[Cue], out: Path, trim_start: float = 0.0, fps: int = 30) -> Path:
    """Trim `video` to begin at `trim_start`, lay each cue at `cue.start - trim_start`.

    Writes `<out>.part.mp4` then renames, so a failed mux leaves no mp4 behind.
    """
    out = Path(out)
    part = out.with_suffix(".part.mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{trim_start:.3f}", "-i", str(video)]
    for cue in cues:
        cmd += ["-i", str(cue.path)]

    vf = f"scale=1920:1080,fps={fps},format=yuv420p"
    if cues:
        parts = []
        for i, cue in enumerate(cues, start=1):
            delay = cue.start - trim_start
            if delay < 0:
                raise ValueError(f"cue {cue.path} starts before trim_start")
            ms = round(delay * 1000)
            parts.append(f"[{i}:a]aresample=44100,adelay={ms}|{ms}[a{i}]")
        labels = "".join(f"[a{i}]" for i in range(1, len(cues) + 1))
        parts.append(f"{labels}amix=inputs={len(cues)}:duration=longest:normalize=0,apad[aout]")
        parts.append(f"[0:v]{vf}[vout]")
        cmd += ["-filter_complex", ";".join(parts), "-map", "[vout]", "-map", "[aout]",
                "-c:a", "aac", "-b:a", "128k", "-shortest"]
    else:
        cmd += ["-vf", vf, "-an"]
    cmd += ["-c:v", "libx264", "-crf", CRF, "-preset", PRESET, "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(part)]

    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        part.replace(out)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return out
