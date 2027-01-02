"""`showrunner app`: a local page to browse, play and edit your videos, and to edit your themes.

This is the server; the page is the React app in ui/, built into showrunner/ui/.
"""
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http import HTTPStatus
from pathlib import Path

from .. import paths
from ..components.component import ComponentError, find_component
from ..recording import voiceover
from ..recording.saved import Recording
from ..themes.editor import MAX_UPLOAD, TITLE, Editor
from ..themes.theme import BASE_CSS, ThemeError
from ..web import MAX_BODY, Handler, serve
from .library import Library
from .preview import overlay_page, times
from .renders import Renders
from .theme_library import ThemeLibrary
from .video_editor import ERRORS, VideoEditors, credits_left


class _Handler(Handler):
    library: Library  # set on the subclass made by serve_app
    themes: ThemeLibrary
    editors: VideoEditors

    def get(self, path: str) -> None:
        match path.split("/")[1:]:
            case ["demos"]:
                self.json(self._demos)
            case ["video", name, kind]:
                video = self.library.video(name, kind)
                self._send(self.library.folder, video and video.path)
            case ["thumbnail", name, kind]:
                self._send(self.library.thumbnails, self.library.thumbnail(name, kind))
            case ["error", name]:
                self._send(self.library.folder, self.library.error_image(name))
            case ["edit", name, kind, "state"]:
                self.json(lambda: self._edit(name, kind, "state", {}))
            case ["edit", name, kind, "raw"]:
                self._recorded(name, kind, lambda x: x.raw)
            case ["edit", name, kind, "sound", line]:
                self._recorded(name, kind, lambda x: x.lines[int(line)].audio)
            case ["edit", name, kind, "image", _, file]:
                self._recorded(name, kind, lambda x: next(
                    (image for slide in x.slides for image in slide.images if image.name == file),
                    None), sandbox=True)
            case ["voice", name]:
                self.file(voiceover.CACHE_DIR, name)
            case ["overlay", theme, version, component]:
                self._page(lambda: overlay_page(theme, version, component))
            case ["component", name]:
                try:
                    css = find_component(name.removesuffix(".css")).css
                except ComponentError:
                    self.send_error(HTTPStatus.NOT_FOUND)
                else:
                    self.file(css.parent, css.name)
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
                case ["edit", name, kind, ("change" | "undo" | "redo" | "reset" | "render"
                                           | "cancel" | "speak") as what]:
                    return self._edit(name, kind, what, body)
                case ["credits"]:
                    return credits_left()
                case ["steps"]:
                    return {"times": times(body["count"], body["set"], body["length"],
                                           body["speech"])}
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

    def _send(self, folder, path, sandbox: bool = False) -> None:
        if path:
            self.file(folder, path, sandbox)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def _editor(self, name: str) -> Editor:
        editor = self.themes.editor(name)
        self.subject = editor.css
        return editor

    def _page(self, make: Callable[[], str]) -> None:
        try:
            self.send(make(), "text/html; charset=utf-8")
        except (ThemeError, ComponentError):
            self.send_error(HTTPStatus.NOT_FOUND)

    def _demos(self) -> list[dict]:
        demos = self.library.demos()
        for demo in demos:
            kinds = {v["kind"] for v in demo["videos"]} | set(demo["recordings"])
            demo["edit"] = {kind: self.editors.why_not(demo["name"], kind) for kind in kinds}
        return demos

    def _edit(self, name: str, kind: str, what: str, body: dict) -> dict:
        editor = self.editors.editor(name, kind)
        self.subject = editor.path
        try:
            if what == "change":
                return editor.change(kind, body["changes"], body["version"])
            if what == "render":
                return editor.render(kind, body.get("allowed", 0))
            if what == "speak":
                return editor.speak(kind, body["line"], body["allowed"])
            return getattr(editor, what)(kind)
        except ERRORS as e:
            raise ValueError(str(e)) from e

    def _recorded(self, name: str, kind: str, pick: Callable[[Recording], Path | None],
                  sandbox: bool = False) -> None:
        try:
            path = pick(self.editors.editor(name, kind).recording(kind))
        except (ValueError, IndexError, *ERRORS):
            path = None
        self._send(self.library.folder, path, sandbox)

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
    library, themes, renders = Library(paths.DEMOS_DIR, paths.MEDIA_DIR), ThemeLibrary(), Renders()
    with serve(_Handler, port, library=library, themes=themes,
               editors=VideoEditors(library, renders, themes), subject=library.folder) as url:
        try:
            yield url
        finally:
            renders.close()
