"""The two slides, measured in the browser at the moments a video would show them."""
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright

import showrunner
from showrunner.components.component import ComponentError, find_component
from showrunner.components.steps import step_times
from showrunner.themes.theme import Theme, show
from showrunner.video.animation import SEEK, stopped_page
from showrunner.video.overlays import Caption, Slide, render_overlays

LONG = ("Reviewers used to open every client one at a time, download the file, rename it and paste "
        "it into a shared folder")
# its digits have different widths
FIGTREE = Path(showrunner.__file__).parent / "ui/assets/figtree-latin-600-normal.woff2"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def themed(tmp_path):
    def themed(variables):
        css = tmp_path / "theme.css"
        css.write_text(f"""@font-face {{ font-family: Figtree; src: url("{FIGTREE.as_uri()}") }}
                       :root {{ {variables} }}""")
        return Theme("acme", css)
    return themed


@pytest.fixture
def at(browser, tmp_path):
    """Open a slide of some length, and get a function that runs JavaScript at a moment of it."""
    page = stopped_page(browser.new_context())

    def open_slide(name, settings, length=4.0, theme=Theme(), set_times=()):
        found = find_component(name)
        times = step_times(found.count_steps(page, settings), set_times, length, (0, length))
        show(page, tmp_path, theme, found.fill(page, settings, times), found.css)

        def at(seconds, script):
            page.evaluate(SEEK, seconds * 1000)
            return page.evaluate(script)
        at(0, "0")
        return at

    yield open_slide
    page.context.close()


def draw(browser, work, name, settings, length=4, theme=Theme(), captions=()):
    return render_overlays(browser, work, [Slide(name, settings, 0, length)], list(captions), 99,
                           theme)


OPACITY = "[...document.querySelectorAll('li')].map(x => +getComputedStyle(x).opacity)"
BOXES = """[...document.querySelectorAll('h1, li')].map(x => {
    const r = x.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom] })"""


def test_bullets_appear_one_at_a_time_and_nothing_else_moves(at):
    slide = at("bullets", {"heading": "Recap", "items": ["a", "b", "c"]}, length=6)
    shown = [slide(t, OPACITY) for t in (0, 1, 1.99, 2.5, 3.9, 4.5)]
    assert shown == [[0, 0, 0], [1, 0, 0], [1, 0, 0], [1, 1, 0], [1, 1, 0], [1, 1, 1]]
    assert slide(1, BOXES)[:2] == slide(5, BOXES)[:2]


@pytest.mark.parametrize("settings", [
    {"items": ["One"]}, {"heading": "Six", "items": ["A short one"] * 6},
    {"heading": "Long", "items": [LONG] * 3}, {"items": [LONG] * 4},
    {"heading": "A word too long for a line", "items": ["x" * 120]}])
@pytest.mark.parametrize("variables", ["", "--font: Figtree; --heading-size: 150px"])
def test_bullets_that_fit_stay_clear_of_the_caption(browser, at, themed, tmp_path, settings,
                                                    variables):
    theme = themed(variables)
    _, caption = draw(browser, tmp_path, "bullets", settings, theme=theme,
                      captions=[Caption("word " * 16, 0, 4)])
    boxes = at("bullets", settings, theme=theme)(4, BOXES)
    top = 1080 - caption.bottom - Image.open(caption.path).height + 40  # 40 is a clear margin
    assert all(200 <= left and right <= 1720 and bottom < top
               for left, _, right, bottom in boxes)
    assert min(y for _, y, _, _ in boxes) >= 80


@pytest.mark.parametrize("align", ["left", "center", "right"])
def test_bullets_follow_the_card_align_as_one_block(at, themed, align):
    slide = at("bullets", {"items": ["Short", "Rather longer"]},
               theme=themed(f"--card-align: {align}"))
    (left, _, right, _), second = slide(4, BOXES)
    assert (left, right) == (second[0], second[2])  # lined up whichever side they are on
    assert {"left": left == 200, "right": right == 1720,
            "center": left + right == pytest.approx(1920, abs=1)}[align]


@pytest.mark.parametrize("settings,variables", [
    ({"items": ["One"] * 12}, ""), ({"items": [LONG] * 7}, ""),
    ({"heading": "Heading", "items": ["One"] * 6}, "--subtitle-size: 90px")])
def test_too_many_bullets_stop_with_an_error(browser, tmp_path, themed, settings, variables):
    with pytest.raises(ComponentError, match="slide 1 of the video .'bullets'.*doesn't fit on the "
                                             "slide in theme 'acme'; shorten it"):
        draw(browser, tmp_path, "bullets", settings, theme=themed(variables))


NUMBER = """(() => {  // the line in the window, and how far right each of its digits is
    const box = document.querySelector('.shown'), top = box.getBoundingClientRect().top;
    const lines = [...box.querySelectorAll('.column > div')].filter(
        x => Math.abs(x.getBoundingClientRect().top - top) < 1);
    if (!lines.length) return [box.textContent, []];
    if (lines.length > 1) throw new Error('two lines at once');
    return [lines[0].textContent,
            [...lines[0].querySelectorAll('b')].map(x => x.getBoundingClientRect().left)];
})()"""


def frames(slide, count=45):
    return [slide(i / 30, NUMBER) for i in range(count)]


@pytest.mark.parametrize("value,early,halfway", [
    ("$1,234.50", "$0.00", "$1,080.19"), ("50x", "0x", "44x"), ("99.95%", "0.00%", "87.46%"),
    ("-12%", "0%", "-11%"), ("\u2212$1,000", "$0", "\u2212$875"), ("1.234.567,8 €", "0,0 €",
                                                         "1.080.246,8 €"),
    ("1 234 567", "0", "1 080 246"), ("12,34,567", "0", "10,80,246"), ("3.141", "0.000", "2.748"),
    ("+1000000 users", "+0 users", "+875000 users"), ("0", "0", "0"), ("1.5M", "0.0M", "1.3M"),
    (".05", ".00", ".04"), ("$.99", "$.00", "$.87"), ("-.50", ".00", "-.44"),
    ("Rs.500", "Rs.0", "Rs.438")])
def test_number_counts_in_the_format_of_its_value(at, value, early, halfway):
    shown = [text for text, _ in frames(at("number", {"value": value, "count": True}))]
    assert shown[0] == early and shown[18] in (halfway, shown[17], shown[19])
    assert halfway in shown[17:20]
    assert shown[36:] == [value] * 9

    def size(text):
        return int("".join(c for c in text if c.isdecimal()))
    assert sorted(shown, key=size) == shown


@pytest.mark.parametrize("value", ["3 in 4", "24/7", "1.2.3", "Free", "2024-25", ""])
def test_other_text_is_shown_as_it_is(at, value):
    found = {text for text, _ in frames(at("number", {"value": value, "count": True}))}
    assert found == {value}


def test_number_only_counts_when_asked(at):
    assert {text for text, _ in frames(at("number", {"value": "50"}))} == {"50"}


@pytest.mark.parametrize("align", ["left", "center", "right"])
def test_digits_stay_in_place_while_counting(at, themed, align):
    theme = themed(f"--font: Figtree; --card-align: {align}")
    shown = frames(at("number", {"value": "$1,111,117", "count": True}, theme=theme))
    final = shown[-1][1]
    for _, digits in shown:
        assert digits == pytest.approx(final[-len(digits):], abs=0.1)


@pytest.mark.parametrize("length,set_times", [
    (0.5, ()), (1.5, ()), (2.5, [2.4]), (2.5, [1.2, 2.49]), (2.5, [1, 1.05])])
def test_counting_is_done_before_a_short_slide_ends(at, length, set_times):
    slide = at("number", {"value": "9,876", "count": True}, length, set_times=set_times)
    assert slide((int(length * 30) - 1) / 30, NUMBER)[0] == "9,876"


def test_number_can_wait_for_its_word(at):
    slide = at("number", {"value": "50", "label": "files", "count": True}, set_times=[2])
    assert slide(1.9, "getComputedStyle(document.querySelector('.shown')).opacity") == "0"
    assert slide(1.9, NUMBER)[0] == "0" and slide(3.3, NUMBER)[0] == "50"


@pytest.mark.parametrize("value", ["7", "$1,234,567,890.50", "WWWW", "Three out of every four"])
@pytest.mark.parametrize("variables", ["", "--font: Figtree; --heading-size: 220px"])
def test_number_stays_on_one_line_inside_the_slide(at, browser, tmp_path, themed, value, variables):
    settings, theme = {"value": value, "label": LONG, "count": True}, themed(variables)
    draw(browser, tmp_path, "number", settings, theme=theme)  # or it raises
    left, right, lines = at("number", settings, theme=theme)(4, """(() => {
        const r = document.querySelector('.shown').getBoundingClientRect();
        const size = parseFloat(getComputedStyle(document.querySelector('.shown')).fontSize);
        return [r.left, r.right, r.height / size] })()""")
    assert 199 <= left and right <= 1721 and lines == pytest.approx(1.3, abs=0.05)


@pytest.mark.parametrize("value", ["1,234,567%", "12,500 MWh", "100% \u2192 50%", "$4,000,000 \u2192 $0",
                                   "COMMUNITY", "1億2000万円", "98%のお客様が満足しています"])
@pytest.mark.parametrize("variables", ["--font: Verdana", "--font: Arial Black",
                                       "--heading-size: 160px"])
def test_number_fits_whatever_its_characters(browser, tmp_path, themed, value, variables):
    """Verdana is about as wide as fonts get, and its % is nearly twice as wide as its digits."""
    draw(browser, tmp_path, "number", {"value": value, "count": True}, theme=themed(variables))


def test_a_label_that_is_too_long_stops_with_an_error(browser, tmp_path):
    with pytest.raises(ComponentError, match="'number'.*doesn't fit"):
        draw(browser, tmp_path, "number", {"value": "5", "label": LONG * 6})


@pytest.mark.parametrize("name,settings", [
    ("bullets", {"heading": "Recap", "items": ["One", "Two"]}),
    ("number", {"value": "50", "label": "files", "count": True})])
def test_slides_take_every_color_from_the_card(at, themed, name, settings):
    """A light theme may leave --text white, for its captions."""
    slide = at(name, settings, theme=themed(
        "--text: #fff; --card-background: #fff; --heading-color: #111; --subtitle-color: #222"))
    colors = slide(4, """[...document.querySelectorAll('h1, li, p, .value div')]
        .map(x => getComputedStyle(x).color)""")
    assert set(colors) == {"rgb(17, 17, 17)", "rgb(34, 34, 34)"}
