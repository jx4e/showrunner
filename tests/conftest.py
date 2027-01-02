import pytest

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
