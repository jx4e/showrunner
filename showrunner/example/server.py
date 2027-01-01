"""Serve the bundled example site on a free localhost port (selftest and tests)."""

import functools
import http.server
import threading
from collections.abc import Iterator
from contextlib import contextmanager

from ..paths import EXAMPLE_SITE


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def serve_example_site() -> Iterator[str]:
    handler = functools.partial(_QuietHandler, directory=str(EXAMPLE_SITE))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
