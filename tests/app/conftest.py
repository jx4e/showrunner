"""A demo with a kept recording, made without a browser."""
import json
import subprocess

import pytest
from PIL import Image

from showrunner import paths
from showrunner.recording import saved, voiceover
from showrunner.recording.saved import Line, Recording
from showrunner.video.marks import Mark
from showrunner.video.overlays import FADE, Slide
from showrunner.video.render import View, Zoom

ZERO, END = 0.51, 14.6


@pytest.fixture(scope="session")
def raw(tmp_path_factory):
    """Every frame is different, and says which it is. Its size and colours are as captured."""
    path = tmp_path_factory.mktemp("raw") / "raw.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=3840x2160:rate=30:duration=15,scale=out_color_matrix=bt470bg:"
                    "out_range=pc,format=yuvj420p", "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "18", "-colorspace", "bt470bg", "-color_range", "pc", str(path)],
                   check=True)
    return path


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A render runs in another process, which only knows the environment."""
    monkeypatch.setenv("SHOWRUNNER_HOME", str(tmp_path / "home"))
    for name, folder in (("DEMOS_DIR", "demos"), ("MEDIA_DIR", "media"), ("THEMES_DIR", "themes")):
        monkeypatch.setattr(paths, name, tmp_path / "home" / folder)
    monkeypatch.setattr(voiceover, "CACHE_DIR", tmp_path / "home" / "media" / "voiceovers")
    paths.DEMOS_DIR.mkdir(parents=True)
    return tmp_path / "home"


class Voice:
    """What tests/fake_voice does, here and in the process of a render."""
    KEY = "sk-secret-of-the-test"

    def __init__(self, folder):
        self.folder = folder
        (folder / "log").touch()
        self.tell()

    def tell(self, left=9_000, seconds={}, fails={}):
        """`seconds` and `fails` are by text, and the balance is "(credits)"."""
        (self.folder / "told").write_text(json.dumps(
            {"left": left, "seconds": seconds, "fails": fails}))

    @property
    def said(self):
        """Everything ElevenLabs was asked for, in order."""
        return [json.loads(x) for x in (self.folder / "log").read_text().splitlines()]


@pytest.fixture
def voice(tmp_path, monkeypatch):
    (tmp_path / "voice").mkdir()
    monkeypatch.setenv("FAKE_VOICE", str(tmp_path / "voice"))
    monkeypatch.setenv("ELEVENLABS_API_KEY", Voice.KEY)
    return Voice(tmp_path / "voice")


@pytest.fixture
def pictured(tmp_path):
    """A diagram, a comparison of two images and one image, to keep a recording of instead."""
    files = [tmp_path / name for name in ("old.png", "new.png", "logo.svg")]
    Image.new("RGB", (1200, 800), "#c33").save(files[0])
    Image.new("RGB", (1200, 800), "#3a3").save(files[1])
    files[2].write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 20"><script>1'
                        '</script><circle cx="20" cy="10" r="10" fill="#fc0"/></svg>')
    return [Slide("diagram", {"flow": ["Browser -> API", "API -> Email"], "heading": "How"}, ZERO,
                  ZERO + 2.5),
            Slide("compare", {"images": ["old.png", "new.png"]}, ZERO + 5, ZERO + 8,
                  images=files[:2]),
            Slide("image", {"file": "logo.svg", "caption": "Acme"}, ZERO + 11, END,
                  images=files[2:])]


@pytest.fixture
def keep(home, raw, tmp_path):
    """Keep a recording of `shown`; returns its folder. Times here are from the video's start:

    0 card, 2.5 a, 4 zoom in, 5 to 9 quiet, 8 zoom out, 9 b, 11 bullets with c, 14.09 end"""
    def keep(dry_run=True, name="shown", **changes):
        copy = tmp_path / "raw.mp4"
        copy.write_bytes(raw.read_bytes())
        lines = [("a", "Alpha is the first line of all.", 2.5, 2.5),
                 ("b", "Beta comes second.", 9.0, 1.8), ("c", "Gamma is the last.", 11.0, 2.5)]
        audio = None
        if not dry_run:
            audio = tmp_path / "tone.wav"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                            "sine=duration=1.8", str(audio)], check=True)
        values = dict(
            script=paths.DEMOS_DIR.resolve() / f"{name}.py", raw=copy, trim_start=ZERO, end=END,
            lines=[Line(key, text, ZERO + at, length, audio) for key, text, at, length in lines],
            slides=[Slide("title", {"heading": "Hello", "subtitle": "there"}, ZERO, ZERO + 2.5),
                    Slide("bullets", {"items": ["One", "Two"], "heading": "List"},
                          ZERO + 11, END)],
            zooms=[Zoom(ZERO + 4, 0.7, View(480, 270, 960)), Zoom(ZERO + 8, 0.7, View()),
                   Zoom(ZERO + 11 + FADE, 0.0, View())],
            marks=[Mark("ring", 700, 400, 300, 200, ZERO + 5, ZERO + 6.5),
                   Mark("pulse", 900, 500, 0, 0, ZERO + 9.5, ZERO + 9.95)])
        out_dir = paths.MEDIA_DIR / "demos" / name
        saved.save(Recording(**{**values, **changes}), saved.folder_for(out_dir, dry_run))
        return out_dir

    return keep
