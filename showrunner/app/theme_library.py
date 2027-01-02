"""The themes on disk, which one is the default, and an editor for each one opened.

Names come from the browser here, so each is checked every time it is used.
"""
import os
import threading
from pathlib import Path

from .. import paths
from ..themes.editor import Editor, folder_version, picture
from ..themes.theme import (DEFAULT, Theme, ThemeError, create_theme, css_path, find_theme,
                            save_default)
from ..web import inside


def _own_css(name: str) -> Path:
    """The theme's file, refusing links: following one would show and change files elsewhere."""
    css = css_path(name)
    if css.parent.is_symlink() or not inside(css.parent, css.name):
        raise ThemeError(f"theme {name!r} is a link to somewhere outside {paths.THEMES_DIR}, which "
                         "the app doesn't open; move the real folder there")
    return css


def editable_theme(name: str) -> Theme:
    if name == DEFAULT:
        raise ThemeError(f"{DEFAULT!r} is the built-in theme and can't be edited; "
                         "make your own with `showrunner theme new <name>`")
    _own_css(name)
    return find_theme(name)


def _is_listed(name: str) -> bool:
    try:
        return name != DEFAULT and _own_css(name).is_file()
    except ThemeError:  # not a theme, e.g. .DS_Store
        return False


class ThemeLibrary:
    def __init__(self):
        self.editors: dict[str, Editor] = {}  # kept while the server runs, for their undo history
        self.lock = threading.Lock()

    def themes(self) -> dict:
        """Every theme, the built-in one first, and which is the default."""
        folder = paths.THEMES_DIR
        names = [p.name for p in folder.iterdir()] if folder.is_dir() else []
        try:
            default, problem = find_theme().name, None
        except ThemeError as e:
            default, problem = None, str(e)
        return {
            "themes": [{"name": DEFAULT, "version": ""}] + [
                {"name": name, "version": folder_version(folder / name)}
                for name in sorted(filter(_is_listed, names), key=str.lower)],
            "default": default, "problem": problem,
            "setting": os.environ.get("SHOWRUNNER_THEME") or None}

    def create(self, name: str) -> dict:
        create_theme(name)
        return {"name": name}

    def choose(self, name: str) -> dict:
        """Make it the default."""
        if name != DEFAULT:
            _own_css(name)
        save_default(name)
        return self.themes()

    def editor(self, name: str) -> Editor:
        with self.lock:
            if name not in self.editors:
                self.editors[name] = Editor(editable_theme(name))
            _own_css(name)  # it may have been replaced by a link since
            return self.editors[name]

    def picture(self, name: str) -> str:
        if name != DEFAULT:
            self.editor(name)
        return picture(name)
