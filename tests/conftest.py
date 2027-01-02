import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# Before showrunner reads the real key, as tests must never spend credits: not in this process, nor
# in those it starts.
os.environ["SHOWRUNNER_HOME"] = tempfile.mkdtemp(prefix="showrunner-tests-")
atexit.register(shutil.rmtree, os.environ["SHOWRUNNER_HOME"], ignore_errors=True)
for name in ("ELEVENLABS_API_KEY", "SHOWRUNNER_VOICE_ID"):
    os.environ.pop(name, None)
FAKE_VOICE = str(Path(__file__).parent / "fake_voice")
os.environ["PYTHONPATH"] = os.pathsep.join(
    x for x in (FAKE_VOICE, os.environ.get("PYTHONPATH")) if x)
sys.path.insert(0, FAKE_VOICE)

from showrunner import paths
from showrunner.example.server import serve_example_site


@pytest.fixture(autouse=True)
def no_personal_theme(monkeypatch, tmp_path):
    monkeypatch.delenv("SHOWRUNNER_THEME", raising=False)
    monkeypatch.setattr(paths, "SETTINGS_FILE", tmp_path / "home" / "settings.json")


@pytest.fixture(scope="session")
def site_url():
    with serve_example_site() as url:
        yield url
