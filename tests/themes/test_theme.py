import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from showrunner import cli, paths
from showrunner.recording import runner
from showrunner.video.overlays import Caption, Slide, render_overlays
from showrunner.themes.editor import save_png
from showrunner.themes.theme import Theme, ThemeError, create_theme, find_theme, read_colors, save_default


@pytest.fixture(autouse=True)
def themes_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "THEMES_DIR", tmp_path / "my themes")  # a space: URLs must cope
    monkeypatch.setattr(paths, "MEDIA_DIR", tmp_path / "media")
    return paths.THEMES_DIR


@pytest.fixture
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


def write_theme(css, name="acme"):
    path = create_theme(name)
    path.write_text(css)
    return find_theme(name)


def test_find_theme_order(monkeypatch):
    assert find_theme() == Theme()
    create_theme("acme")
    create_theme("other")
    monkeypatch.setenv("SHOWRUNNER_THEME", "acme")
    assert find_theme().name == "acme"
    assert find_theme("other").name == "other"
    assert find_theme("default") == Theme()


def test_the_default_chosen_in_the_app(monkeypatch, tmp_path, site_url, capsys):
    css = create_theme("acme")
    create_theme("other")
    save_default("acme")
    assert find_theme().name == "acme"
    assert find_theme("other").name == "other" and find_theme("default") == Theme()
    monkeypatch.setenv("SHOWRUNNER_THEME", "other")
    assert find_theme().name == "other"
    monkeypatch.delenv("SHOWRUNNER_THEME")
    with pytest.raises(ThemeError, match="no theme 'nope'"):
        save_default("nope")
    with pytest.raises(ThemeError, match="bad theme name"):
        save_default("")

    shutil.rmtree(css.parent)
    demo = tmp_path / "plain.py"
    demo.write_text(f'NARRATION = [("a", "Hi.")]\nDEMO = {{"base_url": {site_url!r}}}\n'
                    'def run(demo):\n    pass\n')
    assert cli.main(["record", str(demo), "--dry-run"]) == 2
    err = capsys.readouterr().err
    assert "no theme 'acme'" in err and "another default in `showrunner app`" in err
    paths.SETTINGS_FILE.write_text("{")
    with pytest.raises(ThemeError, match="damaged"):
        find_theme()
    save_default("default")
    assert find_theme() == Theme()


def test_bad_names_and_overwrites_refused():
    for name in ("../evil", "a/b", ""):
        with pytest.raises(ThemeError, match="bad theme name"):
            create_theme(name)
    with pytest.raises(ThemeError, match="built-in"):
        create_theme("default")
    create_theme("acme")
    with pytest.raises(ThemeError, match="already exists"):
        create_theme("acme")
    with pytest.raises(ThemeError, match="showrunner theme new nope"):
        find_theme("nope")


def test_new_theme_looks_like_the_default(browser, tmp_path):
    def draw(theme, folder):
        work = tmp_path / folder
        work.mkdir()
        return [Image.open(o.path).tobytes() for o in render_overlays(
            browser, work, [Slide("title", {"heading": "Hi", "subtitle": "there"}, 0, 1)], [Caption("Hello", 1, 2)], 3, theme)]

    create_theme("acme")
    assert draw(Theme(), "a") == draw(find_theme("acme"), "b")


def test_default_ring_and_click_colors(browser, tmp_path):
    assert read_colors(browser, tmp_path, Theme()) == ("#ff3d71", "#ff3d71")


def test_ring_and_click_colors_can_differ(browser, tmp_path):
    theme = write_theme(":root { --accent: red; --click-color: blue; }")
    assert read_colors(browser, tmp_path, theme) == ("red", "blue")


def test_theme_styles_card_with_local_image(browser, tmp_path):
    theme = write_theme(':root { --card-background: #00ff00; }\n'
                        '.card::before { content: url("logo.png"); position: absolute; top: 0; left: 0; }')
    Image.new("RGB", (50, 50), (0, 0, 255)).save(theme.css.parent / "logo.png")
    [card] = render_overlays(browser, tmp_path, [Slide("title", {"heading": "Hi"}, 0, 1)], [], 3, theme)
    img = Image.open(card.path).convert("RGB")
    assert img.getpixel((10, 10)) == (0, 0, 255)
    assert img.getpixel((1900, 1000)) == (0, 255, 0)


LOGO = ("RGB", (200, 100), (0, 0, 255))


def draw_card(browser, folder, theme, **settings):
    folder.mkdir()
    [card] = render_overlays(browser, folder, [Slide("title", {"heading": "Hi", **settings}, 0, 1)],
                             [], 3, theme)
    return Image.open(card.path).convert("RGB")


def blue_box(image):
    """Where the logo is: left, top, right, bottom."""
    return image.getchannel("B").point(lambda v: 255 if v > 250 else 0).getbbox()


@pytest.mark.parametrize("more,box", [
    ("", None),
    ("--logo-size: 200px; --card-align: left;", (200, None, 600, None)),
    ("--logo-position: top left;", (100, 80, 340, 200)),
    ("--logo-position: top;", (840, 80, 1080, 200)),
    ("--logo-position: top right; --logo-size: 50px", (1720, 80, 1820, 130))])
def test_logo_size_and_position(browser, tmp_path, more, box):
    theme = write_theme(f':root {{ --card-background: #000; --text: #000; --logo: url("logo.png"); {more} }}')
    Image.new(*LOGO).save(theme.css.parent / "logo.png")
    left, top, right, bottom = blue_box(draw_card(browser, tmp_path / "w", theme))
    if box is None:  # the middle, above the heading
        assert (left, right, bottom - top) == (840, 1080, 120) and bottom < 540
    else:
        assert all(want is None or want == got for want, got in zip(box, (left, top, right, bottom)))


def test_logo_shows_in_png(tmp_path):
    theme = write_theme(':root { --logo: url("logo.png"); --logo-position: top left; }')
    Image.new(*LOGO).save(theme.css.parent / "logo.png")
    img = Image.open(save_png(theme, tmp_path / "t.png")).convert("RGB")
    assert img.getpixel((110, 90)) == (0, 0, 255) and img.getpixel((110, 1170)) != (0, 0, 255)


def test_logo_variables_alone_change_nothing(browser, tmp_path):
    by_hand = '.card::before { content: url("logo.png"); margin-bottom: 9px }'
    for i, css in enumerate(("", by_hand)):
        plain = write_theme(css, f"plain{i}")
        sized = write_theme(f":root {{ --logo-size: 300px; --logo-position: top right }} {css}", f"sized{i}")
        for theme in (plain, sized):
            Image.new(*LOGO).save(theme.css.parent / "logo.png")
        assert draw_card(browser, tmp_path / f"a{i}", plain).tobytes() == \
            draw_card(browser, tmp_path / f"b{i}", sized).tobytes()


def test_theme_can_animate_cards_and_captions(browser, tmp_path):
    fade = "@keyframes fade { from { opacity: 0; } }"
    theme = write_theme(f"{fade} .card h1, .caption {{ animation: fade .2s; }}")
    cards, captions = [Slide("title", {"heading": "Hi"}, 0, 2)], [Caption("Hello", 2, 4)]
    moving = render_overlays(browser, tmp_path, cards, captions, 9, theme)
    assert [o.animated for o in moving] == [True, True]
    assert (moving[0].start, moving[0].end, moving[0].fade_out) == (0, 2, 0.3)
    still = render_overlays(browser, tmp_path, cards, captions, 9)
    assert [o.animated for o in still] == [False, False]
    assert [o.path.name for o in still] == ["slide0.png", "caption0.png"]


def test_png_shows_animations_finished(tmp_path):
    settled = ".card { --card-background: #00ff00; } .caption { background: #00ff00; }"
    enter = "@keyframes enter { from { translate: 0 -900px; } }"
    pictures = [Image.open(save_png(write_theme(css, name), tmp_path / f"{name}.png")).tobytes()
                for name, css in (("still", settled),
                                  ("slow", f"{settled} {enter} .card {{ animation: enter 60s 5s both; }}"
                                           ".caption { animation: enter 90s; }"))]
    assert pictures[0] == pictures[1]


def test_png_finishes_animated_variables(tmp_path):
    theme = write_theme("""@property --tint { syntax: "<color>"; inherits: true; initial-value: red }
        @property --tint2 { syntax: "<color>"; inherits: true; initial-value: red }
        @keyframes a { from { --tint: #f00 } to { --tint: #0f0 } }
        @keyframes b { from { --tint2: #f00 } to { --tint2: #00f } }
        :root { animation: a 60s both } body { animation: b 60s both }
        .card { background: linear-gradient(90deg, var(--tint) 50%, var(--tint2) 50%) }""")
    img = Image.open(save_png(theme, tmp_path / "t.png")).convert("RGB")
    card = [img.getpixel((x, 1060)) for x in (100, 1800)]
    assert card == [(0, 255, 0), (0, 0, 255)]


@pytest.mark.parametrize("keyframes", [
    "to { background-image: url(gone.png) }",
    "from, 90% { background: none } to { background: url(gone.png) }",  # only the last frame
])
def test_image_missing_from_an_animation_is_reported(browser, tmp_path, keyframes):
    theme = write_theme(f"@keyframes k {{ {keyframes} }} .card {{ animation: k .3s both }}")
    with pytest.raises(ThemeError, match="gone.png"):
        render_overlays(browser, tmp_path, [Slide("title", {"heading": "Hi"}, 0, 1)], [], 3, theme)


@pytest.mark.parametrize("css,message", [
    ('.card::before { content: url("gone.png"); }', "gone.png"),
    (':root { --logo: url("gone.png"); }', "gone.png"),
    ('@font-face { font-family: Gone; src: url("gone.woff2"); } :root { --font: Gone; }', "gone.woff2"),
    ('@font-face { font-family: Gone; src: url("gone.woff2"); } :root { --heading-font: Gone; }',
     "gone.woff2"),
    ('@font-face { font-family: Gone; src: url("gone.woff2"); } :root { --marker-font: Gone; }',
     "gone.woff2"),
    ('.spotlight { background: url("gone.png"); }', "gone.png"),
    ('.ring { background: url("gone.png"); }', "gone.png"),
    ('.pulse { background: url("gone.png"); }', "gone.png"),
    (":root { --accent: linear-gradient(red, blue); }", "must be a color"),
])
def test_broken_theme_is_reported(browser, tmp_path, css, message):
    with pytest.raises(ThemeError, match=message):
        read_colors(browser, tmp_path, write_theme(css))


def bluest(img):
    """How much more blue than red and green the bluest pixel has."""
    r, g, b = img.split()
    return ImageChops.subtract(b, ImageChops.lighter(r, g)).getextrema()[1]


def test_record_uses_theme(tmp_path, site_url):
    write_theme(":root { --card-background: #00ff00; --accent: #0000ff; }")
    demo = tmp_path / "themed.py"
    demo.write_text(f"""
NARRATION = [("a", "Hello there.")]
DEMO = {{"base_url": {site_url!r}, "theme": "acme"}}
def setup(demo): demo.page.goto("/index.html")
def run(demo):
    demo.title("Hi", seconds=1)
    with demo.voiceover("a"):
        demo.highlight(demo.page.locator("#inc"), ms=900)
""")
    out = runner.record(demo, tmp_path / "out", dry_run=True)
    png = tmp_path / "f.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "0.4", "-i", str(out),
                    "-frames:v", "1", str(png)], check=True)
    r, g, b = Image.open(png).convert("RGB").getpixel((100, 100))
    assert g > 200 and r < 60 and b < 60
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1.5", "-i", str(out),
                    "-frames:v", "1", str(png)], check=True)
    assert bluest(Image.open(png).convert("RGB")) > 200  # the ring


def test_cli_new_and_png(capsys):
    assert cli.main(["theme", "new", "acme"]) == 0
    assert str(paths.THEMES_DIR / "acme" / "theme.css") in capsys.readouterr().out
    assert cli.main(["theme", "edit", "acme", "--png"]) == 0
    png = Path(capsys.readouterr().out.strip())
    assert Image.open(png).size == (1920, 2160)
    (paths.THEMES_DIR / "acme" / "theme.css").write_text('.card::after { content: url("gone.png"); }')
    assert cli.main(["theme", "edit", "acme", "--png"]) == 2
    assert "gone.png" in capsys.readouterr().err
    shutil.rmtree(paths.THEMES_DIR / "acme")
    assert cli.main(["theme", "edit", "acme", "--png"]) == 2
    assert "Traceback" not in capsys.readouterr().err
