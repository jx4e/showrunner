"""`showrunner theme edit`: a local page to click parts of a theme and change them live.

This is the server; the page is the React app in ui/, built into showrunner/ui/.

theme.css stays the source of truth. The page polls for changes made in a text editor, and
its own controls rewrite only the value of a variable, leaving the rest of the file alone.
"""
import json
import re
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.sync_api import sync_playwright

from ..paths import UI_DIR
from ..recording.capture import LAUNCH_ARGS, cursor_script
from ..video.animation import settle, stopped_page
from ..video.overlays import CAPTION_BOTTOM, CAPTION_CHARS, CAPTION_MARGIN
from .theme import BASE_CSS, DEFAULT, Theme, ThemeError, read_colors

OPAQUE = re.compile(r"""/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'"""
                    r"""|url\(\s*(?!["'\s])[^)]*\)""", re.DOTALL)
MAX_BODY = 100_000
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


DEFAULTS = read_variables(BASE_CSS.read_text())


class _Editor:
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

    def _version(self) -> str:
        """Changes when any file in the theme's folder does."""
        stamps = []
        for p in sorted(self.folder.rglob("*")):
            try:
                s = p.stat()
            except FileNotFoundError:  # an editor's temporary file
                continue
            stamps.append((str(p), s.st_mtime_ns, s.st_size))
        return f"{hash(tuple(stamps)):x}"

    def _state(self) -> dict:
        css = self._read()
        if css != self.written:  # undoing past someone else's edit would discard it
            self.history.clear()
        used = unquote(css)
        return {"version": self._version(), "css": css, "undo": bool(self.history),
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
            stale = self._version() != seen
            old = css = self._read()
            for name, value in values.items():
                if name not in DEFAULTS or not isinstance(value, str):
                    raise ValueError(f"not a theme variable: {name!r}")
                css = set_variable(css, name, value)
            self._replace(old, css, sorted(values))
            return self._state() | {"stale": stale}

    def save_css(self, css: str, seen: str) -> dict:
        """Replace the whole file, unless it changed since the page read it."""
        with self.lock:
            if self._version() != seen:
                return self._state() | {"stale": True, "conflict": True}
            old = self._read()
            css = css.replace("\r\n", "\n")  # textareas use \n
            self._replace(old, css.replace("\n", "\r\n") if "\r\n" in old else css, "css")
            return self._state() | {"stale": True}

    def undo(self) -> dict:
        with self.lock:
            if self.history and self._read() == self.written:
                self._write(self.history.pop())
                self.last_edit = (None, 0.0)
            return self._state() | {"stale": True}

    def config(self) -> dict:
        return {"name": self.name, "path": str(self.css), "defaults": DEFAULTS,
                "captionChars": CAPTION_CHARS, "samples": SAMPLES}

    def frame(self) -> str:
        """The preview: the same markup and CSS as a recording, over a sample app."""
        # cursor.js stays out of iframes when recording; here the iframe is the point
        script = cursor_script("var(--ring-color)", "var(--click-color)").replace("window.top !== window || ", "")
        return f"""<!doctype html><meta charset="utf-8">
<link rel="stylesheet" href="/base.css"><link rel="stylesheet" href="/v/0/theme.css" id="theme">
<body style="margin:0;background:none;overflow:hidden">{BASE_CSS.with_name("sample_app.html").read_text()}
<div style="position:absolute;top:0;left:0;width:1920px;height:1080px;overflow:hidden">
  <div class="card"><h1 id="heading">{SAMPLES["heading"]}</h1><p id="subtitle">{SAMPLES["subtitle"]}</p></div></div>
<div class="shot" style="bottom:{CAPTION_BOTTOM - CAPTION_MARGIN}px;width:max-content;padding:{CAPTION_MARGIN}px">
  <div class="caption" id="caption">{SAMPLES["caption"]}</div></div>
<script>{script}</script>
<script>
  const box = (id) => document.getElementById(id).getBoundingClientRect();
  const p = box('pulse'), sr = window.__showrunner;
  sr.moveTo(p.x + p.width / 2, p.y + p.height / 2, 0);
  sr.ring(box('ring'), 1e9);
  setInterval(() => sr.pulse(), 1600);
</script>"""


class _Handler(SimpleHTTPRequestHandler):
    editor: _Editor  # set on the subclass made by serve_editor

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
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

    def _send(self, body: str | bytes, kind: str, status: int = 200) -> None:
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, make) -> None:
        try:
            body, status = make(), 200
        except (ValueError, TypeError, AttributeError, KeyError) as e:
            body, status = {"error": str(e)}, 400
        except OSError as e:
            body, status = {"error": f"can't use {self.editor.css}: {e.strerror}"}, 500
        self._send(json.dumps(body), "application/json", status)

    def do_GET(self):
        if not self._allowed():
            return
        path = unquote(urlsplit(self.path).path)
        if path == "/" or path.startswith("/assets/"):
            self._file(UI_DIR, path[1:] or "index.html")
        elif path == "/config":
            self._json(self.editor.config)
        elif path == "/frame":
            self._send(self.editor.frame(), "text/html; charset=utf-8")
        elif path == "/base.css":
            self._send(BASE_CSS.read_bytes(), "text/css; charset=utf-8")
        elif path == "/state":
            self._json(self.editor.state)
        elif re.match(r"/v/\w+/", path):
            # served under a changing /v/<version>/ so that fonts and images reload too
            name = path.split("/", 3)[3]
            if not self._file(self.editor.folder, name):
                self.editor.missing.add(name)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    do_HEAD = do_GET

    def _file(self, folder: Path, name: str) -> bool:
        """Send a file from inside `folder`, or a 404 and return False."""
        try:
            file = (folder / name).resolve()
            data = file.read_bytes() if file.is_relative_to(folder) else None
        except (OSError, ValueError):
            data = None
        if data is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return False
        self._send(data, self.guess_type(str(file)))
        return True

    def do_POST(self):
        if not self._allowed():
            return
        if self.path not in ("/save", "/undo"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        def save():
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= MAX_BODY:
                raise ValueError("bad request size")
            body = json.loads(self.rfile.read(size))
            if self.path == "/undo":
                return self.editor.undo()
            if isinstance(body.get("css"), str):
                return self.editor.save_css(body["css"], body["version"])
            return self.editor.save(body["values"], body["version"])

        self._json(save)


@contextmanager
def serve_editor(theme: Theme, port: int = 0) -> Iterator[str]:
    """Serve the editor on localhost until the block ends; yields its URL."""
    if theme.css is None:
        raise ThemeError(f"{DEFAULT!r} is the built-in theme and can't be edited; "
                         "make your own with `showrunner theme new <name>`")
    handler = type("Handler", (_Handler,), {"editor": _Editor(theme)})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def save_png(theme: Theme, out: Path) -> Path:
    """Save the editor's preview as a 1920x2160 PNG, for looking at without a browser window.

    A theme's animations are shown finished, or for endless ones, at the moment the rest finish.
    """
    with serve_editor(theme) as url, sync_playwright() as pw, \
            tempfile.TemporaryDirectory() as work:
        browser = pw.chromium.launch(headless=True, args=LAUNCH_ARGS)
        try:
            read_colors(browser, Path(work), theme)  # the same checks a recording makes
            page = stopped_page(browser.new_context(), height=2160)
            page.goto(url + "frame")
            page.evaluate("document.fonts.ready.then(() => {})")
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
