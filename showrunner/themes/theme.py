"""Themes: one CSS file, with any fonts and images beside it, that restyles the overlays.

Title cards and captions are styled by the CSS directly. The highlight ring and click
pulse are drawn inside the recorded app with inline styles (its CSP could block a
stylesheet), so only their colors reach them: see `read_colors`.
"""
import html
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Browser, Page

from .. import paths
from ..components.component import find_component

DEFAULT = "default"
BASE_CSS = Path(__file__).with_name("base.css")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")

STARTER = """\
/* Theme for showrunner videos. Put fonts and images in this folder and use relative URLs.
   Edit it with a live preview: showrunner theme edit {name}
   Delete any line to go back to the default for it. */

/* @font-face {{ font-family: "My Font"; src: url("MyFont.woff2"); }} */

{variables}

/* To set one component apart, add any of these to the block above:
     --card-align (left, center, right)   --caption-radius   --ring-color   --click-color
     --heading-, --subtitle- or --caption- followed by font, size, weight or color

   Anything else is plain CSS. The markup is:
     <div class="card"><h1>Heading</h1><p>Subtitle</p></div>      (1920x1080)
     <div class="caption">One or two lines of narration</div>

.card::before {{ content: url("logo.svg"); margin-bottom: 48px; }}
.caption {{ border-radius: 0; }}

   Animations play when the card or caption appears:
@keyframes rise {{ from {{ opacity: 0; transform: translateY(40px); }} }}
.card h1 {{ animation: rise .6s ease-out both; }}
*/
"""


class ThemeError(Exception):
    """A theme is missing, badly named, or refers to something that doesn't load."""


@dataclass(frozen=True)
class Theme:
    name: str = DEFAULT
    css: Path | None = None  # None: just the default look


def _css_path(name: str) -> Path:
    if not NAME.fullmatch(name):
        raise ThemeError(f"bad theme name {name!r}: use letters, digits, - and _")
    return paths.THEMES_DIR / name / "theme.css"


def find_theme(name: str | None = None) -> Theme:
    """The named theme, else $SHOWRUNNER_THEME, else the default look."""
    name = name or os.environ.get("SHOWRUNNER_THEME") or DEFAULT
    if name == DEFAULT:
        return Theme()
    css = _css_path(name)
    if not css.is_file():
        raise ThemeError(f"no theme {name!r} ({css} not found); "
                         f"create it with `showrunner theme new {name}`")
    return Theme(name, css)


def create_theme(name: str) -> Path:
    css = _css_path(name)
    if name == DEFAULT:
        raise ThemeError(f"{DEFAULT!r} is the built-in theme; pick another name")
    if css.exists():
        raise ThemeError(f"theme {name!r} already exists: {css}")
    variables = re.search(r":root \{.*?\n\}", BASE_CSS.read_text(), re.DOTALL).group()
    css.parent.mkdir(parents=True, exist_ok=True)
    css.write_text(STARTER.format(name=name, variables=variables))
    return css


@contextmanager
def check_loads(page: Page, theme: Theme) -> Iterator[None]:
    """Raise ThemeError after the block if a font or image asked for during it didn't load."""
    failed: list[str] = []

    def on_failed(request):
        failed.append(request.url)

    def on_response(response):
        if response.status >= 400:
            failed.append(response.url)

    page.on("requestfailed", on_failed)
    page.on("response", on_response)
    try:
        yield
        failed += page.evaluate("""async () => {
            await document.fonts.ready;
            return [...document.fonts].filter(f => f.status === 'error').map(f => `font ${f.family}`);
        }""")
    finally:
        page.remove_listener("requestfailed", on_failed)
        page.remove_listener("response", on_response)
    if failed:
        raise ThemeError(f"theme {theme.name!r} couldn't load: {', '.join(dict.fromkeys(failed))}")


def show(page: Page, work: Path, theme: Theme, body: str, css: Path | None = None) -> None:
    """Load `body` styled by `theme`; raise ThemeError if a font or image doesn't load.

    `css` is its component's own CSS, which the theme can override.

    It is a real file, not set_content, so that the theme's file:// assets may load.
    """
    sheets = "".join(f'<link rel="stylesheet" href="{html.escape(sheet.as_uri())}">'
                     for sheet in (BASE_CSS, css, theme.css) if sheet)
    path = work / "overlay.html"
    path.write_text(f'<!doctype html><meta charset="utf-8">{sheets}'
                    f'<body style="margin:0;background:none">{body}', encoding="utf-8")
    with check_loads(page, theme):
        page.goto(path.as_uri())


def read_colors(browser: Browser, work: Path, theme: Theme) -> tuple[str, str]:
    """The theme's ring and click colors. Also loads its fonts and images, so a broken
    theme fails early."""
    context = browser.new_context()
    try:
        page = context.new_page()
        title = find_component("title")
        card = title.fill(page, {"heading": "A", "subtitle": "A"})
        show(page, work, theme, f"{card}<div class=caption>A</div>", title.css)

        def color(name: str) -> str:
            value = page.evaluate("n => getComputedStyle(document.documentElement)"
                                  ".getPropertyValue(n).trim()", name)
            if not page.evaluate("c => CSS.supports('color', c)", value):
                raise ThemeError(f"theme {theme.name!r}: {name} (from --accent unless set) "
                                 f"must be a color, got {value!r}")
            return value

        return color("--ring-color"), color("--click-color")
    finally:
        context.close()


def same_color(browser: Browser, a: str, b: str) -> bool:
    """Whether two CSS colors look the same however they are written, e.g. red and #f00."""
    page = browser.new_page()
    try:
        return page.evaluate("""colors => {
            const [a, b] = colors.map(c => {
                document.body.style.color = c;
                return getComputedStyle(document.body).color;
            });
            return a === b;
        }""", [a, b])
    finally:
        page.close()
