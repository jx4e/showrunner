"""When the picture moves, worked out in the background.

New narration is fitted around what moves, which only decoding that part of the recording can tell.
It can take seconds and the page asks several times a second, so each part is decoded once and
remembered. What is looked at goes by where the lines are, not by their words, so typing never
needs it again.
"""
import subprocess
import threading
from pathlib import Path

from ..video.stillness import find_movement

Part = tuple[Path, int, float, float]  # the raw video, when it was made, and the start and end


class Movement:
    def __init__(self):
        self.found: dict[Part, list[tuple[float, float]] | None] = {}  # None: being looked for
        self.lock = threading.Lock()
        self.turn = threading.Lock()  # one at a time, as each decodes on all cores

    def find(self, raw: Path, start: float, end: float) -> list[tuple[float, float]] | None:
        """What `find_movement` says, or None if it isn't known yet: ask again later."""
        part = (raw, raw.stat().st_mtime_ns, start, end)
        with self.lock:
            if part not in self.found:
                self.found[part] = None
                threading.Thread(target=self._look, args=(part,), daemon=True).start()
            return self.found[part]

    def _look(self, part: Part) -> None:
        raw, _, start, end = part
        with self.turn:
            try:
                self.found[part] = find_movement(raw, start, end)
            except (subprocess.CalledProcessError, OSError):  # a render will say why
                self.found[part] = []
