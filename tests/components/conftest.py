"""What the tests of the diagram, compare and image slides share."""
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright

import showrunner
from showrunner.components.component import find_component
from showrunner.components.images import address
from showrunner.components.steps import step_times
from showrunner.themes.theme import Theme, show
from showrunner.video.animation import SEEK, stopped_page
from showrunner.video.overlays import Caption, Slide, render_overlays

FIGTREE = Path(showrunner.__file__).parent / "ui/assets/figtree-latin-600-normal.woff2"
SVG = '<svg xmlns="http://www.w3.org/2000/svg" {}>{}</svg>'


@pytest.fixture(scope="module")
def slide_browser():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def acme(tmp_path):
    """A light theme with a font of its own, and any more `variables`."""
    def acme(variables=""):
        css = tmp_path / "theme.css"
        css.write_text(f"""@font-face {{ font-family: Figtree; src: url("{FIGTREE.as_uri()}") }}
            :root {{ --font: Figtree; --card-background: #fff; --heading-color: #111;
                     --subtitle-color: #222; --accent: #2456e6; {variables} }}""")
        return Theme("acme", css)
    return acme


@pytest.fixture
def picture(tmp_path):
    """Make an image file of one color, which is red unless it says otherwise."""
    def picture(name, size=(400, 300), color="#f00"):
        path = tmp_path / name
        if name.endswith("svg"):
            path.write_text(SVG.format('viewBox="0 0 {} {}"'.format(*size),
                                       f'<rect width="100%" height="100%" fill="{color}"/>'))
        else:
            Image.new("RGB", size, color).save(path, lossless=True)
        return path
    return picture


@pytest.fixture
def at(slide_browser, tmp_path):
    """Open a slide, and get a function that runs JavaScript at a moment of it."""
    page = stopped_page(slide_browser.new_context())

    def open_slide(name, settings, length=6.0, theme=Theme(), images=()):
        found = find_component(name)
        times = step_times(found.count_steps(page, settings), (), length, (0, length))
        show(page, tmp_path, theme, found.fill(page, settings, times, length,
                                               {x.name: address(x) for x in images}), found.css)

        def at(seconds, script):
            page.evaluate(SEEK, seconds * 1000)
            return page.evaluate(script)
        at(0, "0")
        return at

    yield open_slide
    page.context.close()


@pytest.fixture
def draw(slide_browser, tmp_path):
    """Draw a slide as for a video, with a caption of two lines. Returns the overlay, and how far
    down the slide the caption starts."""
    def draw(name, settings, theme=Theme(), images=(), length=4):
        slide = Slide(name, settings, 0, length, images=list(images))
        drawn, caption = render_overlays(slide_browser, tmp_path, [slide],
                                         [Caption("word " * 16, 0, length)], 99, theme)
        return drawn, 1080 - caption.bottom - Image.open(caption.path).height + 40
    return draw
