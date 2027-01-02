"""Stands in for the real package in every test and in the processes they start, so that none can
reach ElevenLabs: see tests/conftest.py. It says tones, and only in a test that asks for a voice."""
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import httpx


class ApiError(Exception):
    """As the real one, whose text has all the headers of the answer in it."""
    def __init__(self, status_code, body):
        super().__init__(f"headers: {{}}, status_code: {status_code}, body: {body}")
        self.status_code, self.body = status_code, body


class ElevenLabs:
    def __init__(self, **options):
        if "FAKE_VOICE" not in os.environ:
            raise RuntimeError("a test tried to use ElevenLabs")
        self.folder = Path(os.environ["FAKE_VOICE"])
        self.text_to_speech, self.user = self, SimpleNamespace(subscription=self)

    def _answer(self, what):
        with (self.folder / "log").open("a") as log:
            log.write(json.dumps(what) + "\n")
        told = json.loads((self.folder / "told").read_text())
        fails = told["fails"].get(what)
        if fails == "network":
            raise httpx.ConnectError("[Errno 8] nodename nor servname provided")
        if fails == "header":
            raise httpx.LocalProtocolError(
                f"Illegal header value b'{os.environ['ELEVENLABS_API_KEY']}\\n'")
        if fails:
            raise ApiError(*fails)
        return told

    def get(self):
        return SimpleNamespace(character_limit=10_000,
                               character_count=10_000 - self._answer("(credits)")["left"])

    def convert(self, text, **sent):
        seconds = self._answer(text)["seconds"].get(text, 2)
        yield subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                              f"sine=duration={seconds}", "-f", "mp3", "-"],
                             check=True, capture_output=True).stdout
