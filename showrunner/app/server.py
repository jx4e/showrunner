"""`showrunner app`: a local page to browse and play your videos, and to edit your themes.

This is the server; the page is the React app in ui/, built into showrunner/ui/.
"""
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http import HTTPStatus

from .. import paths
from ..themes.editor import MAX_UPLOAD, TITLE, Editor
from ..themes.theme import BASE_CSS, ThemeError
from ..web import MAX_BODY, Handler, serve
from .library import Library
from .theme_library import ThemeLibrary


class _Handler(Handler):
    library: Library  # set on the subclass made by serve_app
    themes: ThemeLibrary

    def get(self, path: str) -> None:
        match path.split("/")[1:]:
            case ["demos"]:
                self.json(self.library.demos)
            case ["video", name, kind]:
                video = self.library.video(name, kind)
                self._send(self.library.folder, video and video.path)
            case ["thumbnail", name, kind]:
                self._send(self.library.thumbnails, self.library.thumbnail(name, kind))
            case ["error", name]:
                self._send(self.library.folder, self.library.error_image(name))
            case ["themes"]:
                self.subject = paths.THEMES_DIR
                self.json(self.themes.themes)
            case ["base.css"]:
                self.file(BASE_CSS.parent, BASE_CSS.name)
            case ["title.css"]:
                self.file(TITLE.css.parent, TITLE.css.name)
            case ["theme", name, "config"]:
                self.json(lambda: self._editor(name).config())
            case ["theme", name, "state"]:
                self.json(lambda: self._editor(name).state())
            case ["theme", name, "frame"]:
                self._page(lambda: self._editor(name).frame())
            case ["theme", name, "picture"]:
                self._page(lambda: self.themes.picture(name))
            case ["theme", name, "v", _, *file]:
                self._theme_file(name, "/".join(file))
            case _:
                self.send_error(HTTPStatus.NOT_FOUND)

    def post(self, path: str) -> None:
        def answer() -> dict:
            upload = path.endswith("/upload")  # files are sent as base64, which is a third longer
            body = self.body(MAX_UPLOAD * 4 // 3 + MAX_BODY if upload else MAX_BODY)
            match path.split("/")[1:]:
                case ["themes", "new"]:
                    self.subject = paths.THEMES_DIR
                    return self.themes.create(body["name"])
                case ["themes", "default"]:
                    self.subject = paths.SETTINGS_FILE
                    return self.themes.choose(body["name"])
                case ["theme", name, "undo"]:
                    return self._editor(name).undo()
                case ["theme", name, "upload"]:
                    return self._editor(name).upload(body["name"], body["files"])
                case ["theme", name, "save"] if isinstance(body.get("css"), str):
                    return self._editor(name).save_css(body["css"], body["version"])
                case ["theme", name, "save"]:
                    return self._editor(name).save(body["values"], body["version"])
            raise ValueError(f"nothing to do at {path}")

        self.json(answer)

    def _send(self, folder, path) -> None:
        if path:
            self.file(folder, path)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def _editor(self, name: str) -> Editor:
        editor = self.themes.editor(name)
        self.subject = editor.css
        return editor

    def _page(self, make: Callable[[], str]) -> None:
        try:
            self.send(make(), "text/html; charset=utf-8")
        except ThemeError:
            self.send_error(HTTPStatus.NOT_FOUND)

    def _theme_file(self, name: str, file: str) -> None:
        try:
            editor = self.themes.editor(name)
        except ThemeError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if not self.file(editor.folder, file, sandbox=True):
            editor.missing.add(file)


@contextmanager
def serve_app(port: int = 0) -> Iterator[str]:
    """Serve the app on localhost until the block ends; yields its URL."""
    library = Library(paths.DEMOS_DIR, paths.MEDIA_DIR)
    with serve(_Handler, port, library=library, themes=ThemeLibrary(),
               subject=library.folder) as url:
        yield url
