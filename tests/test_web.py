import tracemalloc
import urllib.error
import urllib.request

import pytest

from showrunner.web import Handler, RangeError, ServerError, parse_range, serve

DATA = bytes(range(256)) * 4


class Files(Handler):
    folder = None

    def get(self, path):
        self.file(self.folder, path[1:])


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "served"
    folder.mkdir()
    (folder / "a.mp4").write_bytes(DATA)
    (tmp_path / "secret.mp4").write_bytes(b"secret")
    return folder


@pytest.fixture
def url(folder):
    with serve(Files, folder=folder, subject=folder) as url:
        yield url


def get(url, method="GET", **headers):
    request = urllib.request.Request(url, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


@pytest.mark.parametrize("header,expected", [
    ("bytes=0-", (0, 1000)), ("bytes=0-0", (0, 1)), ("bytes=10-19", (10, 20)),
    ("bytes=990-5000", (990, 1000)), ("bytes=-10", (990, 1000)), ("bytes=-5000", (0, 1000)),
    (None, None), ("", None), ("bytes=-", None), ("bytes=9-5", None), ("bytes=a-b", None),
    ("items=0-5", None), ("bytes=0-1,5-6", None), ("bytes=" + "9" * 5000 + "-", None)])
def test_parse_range(header, expected):
    assert parse_range(header, 1000) == expected


@pytest.mark.parametrize("header,size", [
    ("bytes=1000-", 1000), ("bytes=-0", 1000), ("bytes=0-", 0)])
def test_parse_range_past_the_end(header, size):
    with pytest.raises(RangeError):
        parse_range(header, size)


def test_sends_the_bytes_asked_for(url):
    status, headers, body = get(url + "a.mp4")
    assert (status, body) == (200, DATA)
    assert headers["Accept-Ranges"] == "bytes" and headers["Content-Type"] == "video/mp4"

    status, headers, body = get(url + "a.mp4", Range="bytes=100-199")
    assert (status, body) == (206, DATA[100:200])
    assert headers["Content-Range"] == "bytes 100-199/1024" and headers["Content-Length"] == "100"

    assert get(url + "a.mp4", Range="bytes=-24")[2] == DATA[1000:]
    status, headers, body = get(url + "a.mp4", Range="bytes=1024-")
    assert (status, headers["Content-Range"], body) == (416, "bytes */1024", b"")
    assert get(url + "a.mp4", method="HEAD")[1]["Content-Length"] == "1024"


def test_a_long_video_is_not_read_into_memory(url, folder):
    size = 50_000_000
    with (folder / "long.mp4").open("wb") as f:
        f.truncate(size)
    tracemalloc.start()
    try:
        with urllib.request.urlopen(url + "long.mp4") as r:
            received = 0
            while data := r.read(100_000):
                received += len(data)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert received == size
    assert peak < 5_000_000


def test_hanging_up_early_is_quiet(folder, capfd):
    with (folder / "long.mp4").open("wb") as f:
        f.truncate(50_000_000)
    with serve(Files, folder=folder, subject=folder) as url:
        with urllib.request.urlopen(url + "long.mp4") as r:
            r.read(10)
        get(url + "a.mp4")  # the server is still fine
    assert capfd.readouterr().err == ""


def test_nothing_outside_the_folder_is_served(url, folder):
    (folder / "link.mp4").symlink_to(folder.parent / "secret.mp4")
    (folder / "linked").symlink_to(folder.parent)
    (folder / "inner.mp4").symlink_to(folder / "a.mp4")
    for path in ("..%2fsecret.mp4", "%2e%2e/secret.mp4", "link.mp4", "linked/secret.mp4",
                 "%2Fetc/hosts", "a.mp4%00", "assets/..%2f..%2fcli.py", ""):
        status, _, body = get(url + path)
        assert b"secret" not in body and (status == 404 or path == ""), path
    assert get(url + "inner.mp4")[2] == DATA


def test_other_websites_are_refused(url):
    assert get(url + "a.mp4", Host="evil.example")[0] == 403
    assert get(url + "a.mp4", Origin="https://evil.example")[0] == 403
    assert get(url, Host="evil.example")[0] == 403
    assert get(url + "a.mp4", method="POST")[0] == 403
    assert get(url + "a.mp4", method="POST", Origin="https://evil.example")[0] == 403
    # a plain <video> on another site sends no Origin, so the browser is told to block it
    assert get(url + "a.mp4")[1]["Cross-Origin-Resource-Policy"] == "same-origin"


def test_other_websites_cannot_frame_it(url, folder):
    """A click inside a frame counts as the page's own, so it could agree to spend credits."""
    for path in ("", "a.mp4", "none"):
        assert get(url + path)[1]["Content-Security-Policy"] == "frame-ancestors 'self'"


def test_a_port_in_use_says_what_to_do(url):
    with pytest.raises(ServerError, match="--port"):
        with serve(Files, int(url.rstrip("/").rpartition(":")[2])):
            pass
