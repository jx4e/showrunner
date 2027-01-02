"""New wording for narration lines: which lines have to be spoken again, and what that costs.

Every line is generated with the text of the lines beside it, for a consistent tone. So a new
wording also means new audio for its neighbours, whose words are the same.

Credits are real money: `speak` generates only if it was told a number of characters that covers
the cost, and otherwise stops with a message that says what the number is. It doesn't ask, as
there is often nobody at a terminal to answer.
"""
from collections.abc import Mapping, Sequence
from pathlib import Path

from . import voiceover
from .voiceover import Preset

Row = tuple[str, str, str | None, str | None]  # key, text, and the texts before and after it
Voices = dict[str, tuple[Path | None, float]]  # by key: audio, or None for an estimate; seconds


class NeedsGoAhead(Exception):
    """New audio would spend credits that nobody has agreed to. The message says how many."""


class VoiceFailed(Exception):
    """ElevenLabs couldn't be reached, or refused."""


def spoken_again(narration: Sequence[tuple[str, str]], wording: Mapping[str, str]) -> list[Row]:
    """The lines whose audio is different with the new `wording` (by key) in `narration`."""
    new = [(key, wording.get(key, text)) for key, text in narration]
    return [now for was, now in zip(voiceover.narration_neighbours(list(narration)),
                                    voiceover.narration_neighbours(new)) if now != was]


def missing(rows: Sequence[Row], preset: Preset) -> list[Row]:
    """Those that aren't in the cache, so that they have to be paid for."""
    return [x for x in rows if not voiceover.cache_path(*x[1:], preset).exists()]


def characters(rows: Sequence[Row]) -> int:
    return sum(len(text) for _, text, _, _ in rows)


def cost(rows: Sequence[Row], wording: Mapping[str, str]) -> str:
    """`rows` in words, such as "143 characters ('count' 37, and ...)"."""
    def names(found: list[Row]) -> str:
        return ", ".join(f"{key!r} {len(text)}" for key, text, _, _ in found)

    changed = [x for x in rows if x[0] in wording]
    beside = [x for x in rows if x[0] not in wording]
    again = f"{names(beside)} beside the new wording, spoken again to keep the tone the same"
    return (f"{characters(rows)} characters of your ElevenLabs credits ("
            + "; ".join([x for x in (names(changed), beside and again) if x]) + ")")


def estimate(rows: Sequence[Row], wording: Mapping[str, str], preset: Preset | None) -> Voices:
    """Lengths without generating anything: of the cached audio, or worked out from the words.

    Without a `preset`, as in a dry run, all are worked out. A neighbour that isn't cached is left
    out: the length it was recorded with is a better guess.
    """
    found: Voices = {}
    for key, text, before, after in rows:
        if preset and (path := voiceover.cache_path(text, before, after, preset)).exists():
            found[key] = (path, voiceover.audio_duration(path))
        elif key in wording:
            found[key] = (None, voiceover.estimate_duration(text))
    return found


def check_allowed(rows: Sequence[Row], preset: Preset, allowed: int, explain: str) -> None:
    """Stop unless `rows`, which aren't cached, cost at most `allowed` characters."""
    if characters(rows) > allowed:
        raise NeedsGoAhead(f"{explain}. Nothing was generated or changed. `showrunner credits` "
                           "shows how many you have left. To go ahead, run the same command with "
                           f"--generate {characters(rows)}")
    if rows:
        voiceover.require_settings(preset)


def speak(rows: Sequence[Row], preset: Preset) -> Voices:
    """The audio of each line, generated if it isn't cached: see `check_allowed` first."""
    found: Voices = {}
    for key, text, before, after in rows:
        try:
            found[key] = voiceover.synthesize(text, before, after, preset)
        except Exception as e:
            raise VoiceFailed(
                f"couldn't generate the narration of {key!r}: {voiceover.why_failed(e)}. What was "
                "generated before it is kept, so trying again doesn't pay for that twice"
            ) from None  # the error itself may have the API key in it
    return found
