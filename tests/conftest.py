import pytest

from showrunner.example_server import serve_example_site


@pytest.fixture(scope="session")
def site_url():
    with serve_example_site() as url:
        yield url
