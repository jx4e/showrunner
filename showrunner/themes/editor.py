"""Reads, changes and previews a theme for the editor in the app; app/server.py serves it.

theme.css stays the source of truth. The page polls for changes made in a text editor, and
its own controls rewrite only the value of a variable, leaving the rest of the file alone.
"""
import hashlib
import json
import re
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import unquote

from playwright.sync_api import sync_playwright

from ..components.component import FILL_JS, find_component
from ..recording.capture import LAUNCH_ARGS, cursor_script
from ..video.animation import SETTLE, settle, stopped_page
from ..video.overlays import CAPTION_BOTTOM, CAPTION_CHARS, CAPTION_MARGIN
from .theme import BASE_CSS, DEFAULT, Theme, read_colors, show

OPAQUE = re.compile(r"""/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'"""
                    r"""|url\(\s*(?!["'\s])[^)]*\)""", re.DOTALL)
SAMPLES = {
    "heading": "Bulk export",
    "subtitle": "50 clients, one file",
    "caption": "This is a caption at its full length, so you can see how two lines sit together.",
}


def _mask(css: str) -> str:
    """Same length, with comments blanked and strings and url()s filled in, so that any
    `{ } ;` left really is CSS structure."""
    return OPAQUE.sub(lambda m: (" " if m[0].startswith("/*") else "x") * len(m[0]), css)


def _root_blocks(masked: str) -> list[tuple[int, int]]:
    """Spans between the braces of each top-level `:root { }` (not those inside @media)."""
    return [m.span(1) for m in re.finditer(r":root\s*\{([^{}]*)\}", masked)
            if masked.count("{", 0, m.start()) == masked.count("}", 0, m.start())]


def _declarations(css: str) -> dict[str, tuple[int, int]]:
    """Variable name -> span of its value. The last declaration wins, as in CSS."""
    masked, found = _mask(css), {}
    for start, end in _root_blocks(masked):
        for m in re.finditer(r"(?<![\w-])(--[\w-]+)\s*:\s*([^;]*)", masked[start:end]):
            value = m[2].rstrip()
            found[m[1]] = (start + m.start(2), start + m.start(2) + len(value))
    return found


def read_variables(css: str) -> dict[str, str]:
    return {name: css[a:b] for name, (a, b) in _declarations(css).items()}


def check_value(value: str) -> None:
    """Refuse a value that would spill out of its declaration."""
    masked = _mask(value)
    if (not value.strip() or "/*" in value or re.search(r"[;{}\"'\\\n\r]", masked)
            or masked.count("(") != masked.count(")")):
        raise ValueError(f"not a usable CSS value: {value!r}")


def set_variable(css: str, name: str, value: str) -> str:
    check_value(value)
    value = value.strip()
    spans = _declarations(css)
    if name in spans:
        a, b = spans[name]
        return css[:a] + value + css[b:]
    blocks = _root_blocks(_mask(css))
    if blocks:
        at = blocks[-1][0]
        return f"{css[:at]}\n  {name}: {value};{css[at:]}"
    return f"{css.rstrip()}\n\n:root {{\n  {name}: {value};\n}}\n".lstrip()


TITLE = find_component("title")
DEFAULTS = read_variables(BASE_CSS.read_text())


def _digest(data: bytes) -> str:
    """Unlike hash(), the same after a restart: an open page carries on with what it knew."""
    return hashlib.sha256(data).hexdigest()[:16]


def folder_version(folder: Path) -> str:
    """Changes when any file in the theme's folder does."""
    stamps = []
    for p in sorted(folder.rglob("*")):
        try:
            s = p.stat()
        except FileNotFoundError:  # an editor's temporary file
            continue
        stamps.append((str(p), s.st_mtime_ns, s.st_size))
    return _digest(repr(stamps).encode())


def _caption(caption: str) -> str:
    return f'''<div style="position:absolute;left:50%;transform:translateX(-50%);width:max-content;
  bottom:{CAPTION_BOTTOM - CAPTION_MARGIN}px;padding:{CAPTION_MARGIN}px">
  <div class="caption" id="caption">{caption}</div></div>'''


def _card() -> str:
    """The sample title card, filled in by the browser from its component, as it is for a video."""
    card = json.dumps([TITLE.html.read_text(encoding="utf-8"),
                       {name: SAMPLES[name] for name in TITLE.settings}]).replace("<", "\\u003c")
    return f"<script>document.currentScript.outerHTML = ({FILL_JS.read_text()})({card})</script>"


def _preview() -> str:
    """The same markup as a recording, over a sample app."""
    # cursor.js stays out of iframes when recording; here the iframe is the point
    script = cursor_script("var(--ring-color)", "var(--click-color)").replace("window.top !== window || ", "")
    return f"""<style>body {{ overflow: hidden; }}</style>
{BASE_CSS.with_name("sample_app.html").read_text()}
<div style="position:absolute;top:0;left:0;width:1920px;height:1080px;overflow:hidden">
  {_card()}</div>
{_caption(SAMPLES["caption"])}
<script>{script}</script>
<script>
  document.querySelector('.card h1').id = 'heading';
  document.querySelector('.card p').id = 'subtitle';
  const box = (id) => document.getElementById(id).getBoundingClientRect();
  const p = box('pulse'), sr = window.__showrunner;
  sr.moveTo(p.x + p.width / 2, p.y + p.height / 2, 0);
  sr.ring(box('ring'), 1e9);
  setInterval(() => sr.pulse(), 1600);
</script>"""


def _page(name: str, body: str) -> str:
    """For /theme/<name>/...: theme.css comes from beside it, under a changing v/<version>/ so
    that fonts and images reload too."""
    sheet = "" if name == DEFAULT else '<link rel="stylesheet" href="v/0/theme.css" id="theme">'
    return (f'<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="/base.css">'
            f'<link rel="stylesheet" href="/title.css">{sheet}'
            f'<body style="margin:0;background:none">{body}')


def picture(name: str) -> str:
    """A title card and caption as one 1920x1080 still, for the list of themes. Animations are
    shown finished and then stand still, so that a long list costs nothing to keep open."""
    return _page(name, f"""<style>body {{ overflow: hidden; }}</style>
{_card()}
{_caption(SAMPLES["caption"])}
<script>({SETTLE})('*')</script>""")


class Editor:
    def __init__(self, theme: Theme):
        assert theme.css is not None
        self.name, self.css = theme.name, theme.css
        self.folder = theme.css.parent.resolve()
        self.lock = threading.Lock()
        self.missing: set[str] = set()  # files the preview asked for and didn't get
        self.history: list[str] = []  # earlier contents, for undo
        self.written: str | None = None  # what we last wrote: anything else came from outside
        self.last_edit: tuple[object, float] = (None, 0.0)

    def _read(self) -> str:
        return self.css.read_bytes().decode("utf-8")  # bytes: keep the file's line endings

    def _write(self, css: str) -> None:
        self.css.write_bytes(css.encode("utf-8"))
        self.written = css

    def _state(self) -> dict:
        css = self._read()
        if css != self.written:  # undoing past someone else's edit would discard it
            self.history.clear()
        used = unquote(css)
        return {"version": folder_version(self.folder), "css": css,
                "cssVersion": _digest(css.encode("utf-8")), "undo": bool(self.history),
                "values": DEFAULTS | {
                    k: v for k, v in read_variables(css).items() if k in DEFAULTS},
                "missing": sorted(f for f in self.missing
                                  if Path(f).name in used and not (self.folder / f).is_file())}

    def state(self) -> dict:
        with self.lock:
            return self._state()

    def _replace(self, old: str, new: str, what: object) -> None:
        """Write `new`; edits of the same thing in quick succession are one undo step."""
        if new == old:
            return
        if old != self.written:
            self.history.clear()
        now = time.monotonic()
        same = self.last_edit[0] == what and now - self.last_edit[1] < 1.5
        if not (same and self.history):
            self.history.append(old)
        self.last_edit = (what, now)
        self._write(new)

    def save(self, values: dict[str, str], seen: str) -> dict:
        """`seen` is the version the page is showing; `stale` tells it to reload the preview."""
        with self.lock:
            stale = folder_version(self.folder) != seen
            old = css = self._read()
            for name, value in values.items():
                if name not in DEFAULTS or not isinstance(value, str):
                    raise ValueError(f"not a theme variable: {name!r}")
                css = set_variable(css, name, value)
            self._replace(old, css, sorted(values))
            return self._state() | {"stale": stale}

    def save_css(self, css: str, seen: str) -> dict:
        """Replace the whole file, unless it changed since the page read it: `seen` is the
        `cssVersion` it got then. Other files in the folder don't matter."""
        with self.lock:
            old = self._read()
            css = css.replace("\r\n", "\n")  # textareas use \n
            if "\r\n" in old:
                css = css.replace("\n", "\r\n")
            # already the same: this save arrived before, but its answer didn't
            if css != old and _digest(old.encode("utf-8")) != seen:
                return self._state() | {"stale": True, "conflict": True}
            self._replace(old, css, "css")
            return self._state() | {"stale": True}

    def undo(self) -> dict:
        with self.lock:
            if self.history and self._read() == self.written:
                self._write(self.history.pop())
                self.last_edit = (None, 0.0)
            return self._state() | {"stale": True}

    def config(self) -> dict:
        return {"name": self.name, "path": str(self.css),
                "defaults": DEFAULTS, "captionChars": CAPTION_CHARS, "samples": SAMPLES}

    def frame(self) -> str:
        return _page(self.name, _preview())


def save_png(theme: Theme, out: Path) -> Path:
    """Save the editor's preview as a 1920x2160 PNG, for looking at without a browser window.

    A theme's animations are shown finished, or for endless ones, at the moment the rest finish.
    """
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as work:
        browser = pw.chromium.launch(headless=True, args=LAUNCH_ARGS)
        try:
            read_colors(browser, Path(work), theme)  # the same checks a recording makes
            page = stopped_page(browser.new_context(), height=2160)
            show(page, Path(work), theme, _preview(), TITLE.css)
            settle(page, ":root, body, .card, .card *, .caption, .caption *")
            page.evaluate("""() => {
                Element.prototype.remove = () => {};  // hold a click pulse for the screenshot
                window.__showrunner.pulse();
                for (const pulse of document.querySelectorAll('.__showrunner_pulse'))
                    for (const a of pulse.getAnimations()) { a.pause(); a.currentTime = 150; }
            }""")
            out.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(out), scale="css")
        finally:
            browser.close()
    return out
