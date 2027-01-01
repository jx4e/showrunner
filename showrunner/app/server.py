"""`showrunner app`: a local page to browse and play your videos.

This is the server; the page is the React app in ui/, built into showrunner/ui/.
"""
from collections.abc import Iterator
from contextlib import contextmanager
from http import HTTPStatus

from .. import paths
from ..web import Handler, serve
from .library import Library


class _Handler(Handler):
    library: Library  # set on the subclass made by serve_app

    def get(self, path: str) -> None:
        match path.split("/")[1:]:
            case ["config"]:
                self.json(lambda: {"screen": "videos"})
            case ["demos"]:
                self.json(self.library.demos)
            case ["video", name, kind]:
                video = self.library.video(name, kind)
                self._send(self.library.folder, video and video.path)
            case ["thumbnail", name, kind]:
                self._send(self.library.thumbnails, self.library.thumbnail(name, kind))
            case ["error", name]:
                self._send(self.library.folder, self.library.error_image(name))
            case _:
                self.send_error(HTTPStatus.NOT_FOUND)

    def _send(self, folder, path) -> None:
        if path:
            self.file(folder, path)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)


@contextmanager
def serve_app(port: int = 0) -> Iterator[str]:
    """Serve the app on localhost until the block ends; yields its URL."""
    library = Library(paths.DEMOS_DIR, paths.MEDIA_DIR)
    with serve(_Handler, port, library=library, subject=library.folder) as url:
        yield url
