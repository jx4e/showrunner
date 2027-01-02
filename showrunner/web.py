"""The local web server behind `showrunner app`.

It serves the page built into showrunner/ui/, on this machine only. Every request is checked
here before the app's own `get` or `post` sees it, because other websites open in the same
browser can reach localhost too.
"""
import json
import re
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .paths import UI_DIR

MAX_BODY = 100_000
CHUNK = 256 * 1024


class ServerError(Exception):
    """The local server can't start."""


class RangeError(ValueError):
    """The requested bytes are past the end of the file."""


def inside(folder: Path, name: str | Path) -> Path | None:
    """The real path of `name` if it is inside `folder`, symlinks followed; otherwise None."""
    try:
        path = (folder / name).resolve()
        return path if path.is_relative_to(folder.resolve()) else None
    except (OSError, ValueError):
        return None


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """The (start, end) a Range header asks for, end excluded; None means send everything,
    which is also the standard's answer to a header we don't understand."""
    m = re.fullmatch(r"bytes=([0-9]{0,18})-([0-9]{0,18})", (header or "").strip())
    if not m or not (m[1] or m[2]):
        return None
    if not m[1]:  # the last so many bytes
        start, end = max(0, size - int(m[2])), size
    else:
        start, end = int(m[1]), min(size, int(m[2]) + 1) if m[2] else size
        if m[2] and int(m[2]) < start:
            return None
    if start >= size:
        raise RangeError(f"only {size} bytes")
    return start, end


class Handler(SimpleHTTPRequestHandler):
    subject: Path  # what the request is about, for error messages

    def get(self, path: str) -> None:
        raise NotImplementedError

    def post(self, path: str) -> None:
        self.send_error(HTTPStatus.NOT_FOUND)

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        # without this another site could embed a video or picture and learn its size and length
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        # nor show this page in a frame, where a click meant for that site could spend credits
        self.send_header("Content-Security-Policy", "frame-ancestors 'self'")
        super().end_headers()

    def _allowed(self) -> bool:
        """Only this page may use the server: other sites can reach localhost too."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        ok = self.headers.get("Host") in hosts and (
            origin in {f"http://{h}" for h in hosts} if self.command == "POST" or origin else True)
        if not ok:
            self.send_error(HTTPStatus.FORBIDDEN)
        return ok

    def do_GET(self):
        if not self._allowed():
            return
        path = unquote(urlsplit(self.path).path)
        if path == "/" or path.startswith("/assets/"):
            self.file(UI_DIR, path[1:] or "index.html")
        else:
            self.get(path)

    do_HEAD = do_GET

    def do_POST(self):
        if self._allowed():
            self.post(unquote(urlsplit(self.path).path))

    def body(self, most: int = MAX_BODY) -> dict:
        size = int(self.headers.get("Content-Length", 0))
        if size > most:
            # take it in anyway: a browser cut off while sending never sees the answer
            while size > 0 and (data := self.rfile.read(min(CHUNK, size))):
                size -= len(data)
            raise ValueError(f"too big to save: the most is {most // 1000} KB")
        if size <= 0:
            raise ValueError("bad request size")
        return json.loads(self.rfile.read(size))

    def send(self, body: str | bytes, kind: str, status: int = 200) -> None:
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def json(self, make: Callable[[], object]) -> None:
        try:
            body, status = make(), 200
        except (ValueError, TypeError, AttributeError, KeyError) as e:
            body, status = {"error": str(e)}, 400
        except OSError as e:
            body, status = {"error": f"can't use {self.subject}: {e.strerror}"}, 500
        self.send(json.dumps(body), "application/json", status)

    def file(self, folder: Path, name: str | Path, sandbox: bool = False) -> bool:
        """Send a file from inside `folder`, or a 404 and return False.

        `sandbox`: if it is opened as a page, as an SVG can be, no script in it runs.

        Sends only the bytes asked for, a piece at a time: browsers can't seek in a video
        otherwise, and a long one shouldn't have to fit in memory."""
        path = inside(folder, name)
        try:
            source = path.open("rb") if path and path.is_file() else None
        except OSError:
            source = None
        if path is None or source is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return False
        with source:
            size = source.seek(0, 2)
            try:
                part = parse_range(self.headers.get("Range"), size) \
                    if self.command == "GET" else None
            except RangeError:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return True
            start, end = part or (0, size)
            self.send_response(HTTPStatus.PARTIAL_CONTENT if part else HTTPStatus.OK)
            self.send_header("Content-Type", self.guess_type(str(path)))
            self.send_header("Content-Length", str(end - start))
            self.send_header("Accept-Ranges", "bytes")
            if sandbox:
                self.send_header("Content-Security-Policy", "sandbox")
            if part:
                self.send_header("Content-Range", f"bytes {start}-{end - 1}/{size}")
            self.end_headers()
            if self.command != "HEAD":
                source.seek(start)
                while start < end and (data := source.read(min(CHUNK, end - start))):
                    self.wfile.write(data)
                    start += len(data)
        return True


class _Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # browsers hang up mid-video all the time, for example to seek
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)


@contextmanager
def serve(handler: type[Handler], port: int = 0, **attributes) -> Iterator[str]:
    """Serve on localhost until the block ends; yields the URL.

    `attributes` are set on the handler class, which is made anew for every request."""
    try:
        server = _Server(("127.0.0.1", port), type("Handler", (handler,), attributes))
    except (OSError, OverflowError) as e:
        raise ServerError(f"can't use port {port} ({e}); choose another with --port, "
                          "or leave it out to use any free one") from e
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()
