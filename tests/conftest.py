import pytest

from showrunner.example.server import serve_example_site


@pytest.fixture(autouse=True)
def no_personal_theme(monkeypatch):
    monkeypatch.delenv("SHOWRUNNER_THEME", raising=False)


@pytest.fixture(scope="session")
def site_url():
    with serve_example_site() as url:
        yield url
