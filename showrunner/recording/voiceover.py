"""ElevenLabs voiceover: synthesis, on-disk cache, presets, dry-run estimates.

Audio is cached in CACHE_DIR keyed by (voice, model, previous, text, next), so
re-runs never re-bill. Neighbouring lines are sent as previous_text/next_text
so the tone stays consistent across a demo.
"""

import hashlib
import os
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from ..paths import CACHE_DIR, ENV_FILE

# ~/.showrunner/.env provides ELEVENLABS_API_KEY and SHOWRUNNER_VOICE_ID.
load_dotenv(ENV_FILE)

WORDS_PER_SEC = 2.6
# The ElevenLabs voice to narrate with (e.g. your cloned voice), kept out of the repo.
VOICE_ID = os.environ.get("SHOWRUNNER_VOICE_ID", "")


class MissingSettings(RuntimeError):
    """The ElevenLabs API key or voice ID needed for real audio is not set."""


@dataclass(frozen=True)
class Preset:
    voice_id: str
    model_id: str


# "pr": eleven_flash_v2_5, cheap drafts/PR clips (~0.5 credit per character,
# half of v4's 1.0; verified listed and the cloned voice has no model limits).
# "client": eleven_v4, full quality (~1.0 credit per character).
PRESETS: dict[str, Preset] = {
    "pr": Preset(VOICE_ID, "eleven_flash_v2_5"),
    "client": Preset(VOICE_ID, "eleven_v4"),
}


def require_settings(preset: Preset) -> None:
    """Raise MissingSettings unless both the API key and the voice ID are set."""
    missing = []
    if not os.environ.get("ELEVENLABS_API_KEY"):
        missing.append("ELEVENLABS_API_KEY")
    if not preset.voice_id:
        missing.append("SHOWRUNNER_VOICE_ID")
    if missing:
        raise MissingSettings(f"{' and '.join(missing)} not set; add to {ENV_FILE}, "
                              "or use --dry-run to record without audio")


def is_dry_run() -> bool:
    return os.environ.get("SHOWRUNNER_DRY_RUN") == "1"


def estimate_duration(text: str) -> float:
    return max(1.0, len(text.split()) / WORDS_PER_SEC)


def audio_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def narration_neighbours(
    narration: list[tuple[str, str]],
) -> Iterator[tuple[str, str, str | None, str | None]]:
    """Yield (key, text, previous_text, next_text) in playback order."""
    for i, (key, text) in enumerate(narration):
        prev_t = narration[i - 1][1] if i > 0 else None
        next_t = narration[i + 1][1] if i + 1 < len(narration) else None
        yield key, text, prev_t, next_t


def cache_path(text: str, previous_text: str | None, next_text: str | None,
               preset: Preset) -> Path:
    """Where this line's audio is (or will be) cached."""
    key = "|".join([preset.voice_id, preset.model_id, previous_text or "",
                    text, next_text or ""])
    return CACHE_DIR / f"{hashlib.sha256(key.encode()).hexdigest()[:16]}.mp3"


def synthesize(text: str, previous_text: str | None, next_text: str | None,
               preset: Preset) -> tuple[Path, float]:
    """Return (mp3 path, duration in seconds), generating only if not cached."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = cache_path(text, previous_text, next_text, preset)

    if not path.exists():
        if not preset.voice_id:
            raise RuntimeError(f"SHOWRUNNER_VOICE_ID is not set; add it to {ENV_FILE}")
        from elevenlabs import ElevenLabs

        client = ElevenLabs()  # reads ELEVENLABS_API_KEY
        # Unique temp name so parallel runs never write the same file.
        tmp = path.with_suffix(f".{os.getpid()}.part")
        try:
            for attempt in range(6):
                try:
                    audio = client.text_to_speech.convert(
                        text=text,
                        voice_id=preset.voice_id,
                        model_id=preset.model_id,
                        previous_text=previous_text,
                        next_text=next_text,
                        output_format="mp3_44100_128",
                    )
                    with open(tmp, "wb") as f:
                        for chunk in audio:
                            f.write(chunk)
                    break
                except Exception as e:
                    # 429 = too many concurrent requests: back off and retry.
                    if getattr(e, "status_code", None) != 429 or attempt == 5:
                        raise
                    time.sleep(2 ** attempt)
            tmp.rename(path)
        except BaseException:
            tmp.unlink(missing_ok=True)  # incl. KeyboardInterrupt
            raise

    return path, audio_duration(path)
