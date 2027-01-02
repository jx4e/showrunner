"""The chart slide, measured in the browser at the moments a video would show it."""
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

import showrunner
from showrunner.components.component import ComponentError, find_component
from showrunner.components.steps import step_times
from showrunner.themes.theme import Theme, show
from showrunner.video.animation import SEEK, stopped_page
from showrunner.video.overlays import Caption, Slide, render_overlays

FIGTREE = Path(showrunner.__file__).parent / "ui/assets/figtree-latin-600-normal.woff2"
LIGHT = ("--font: Figtree; --card-background: #fff; --heading-color: #111; --subtitle-color: #222; "
         "--accent: #2456e6")
MONTHS = {"Jan": 42, "Feb": 45, "Mar": 39, "Apr": 48, "May": 55, "Jun": 61, "Jul": 58, "Aug": 66,
          "Sep": 71, "Oct": 69, "Nov": 80, "Dec": 77}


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
    """Open a chart of some length, and get a function that runs JavaScript at a moment of it."""
    page = stopped_page(browser.new_context())
    chart = find_component("chart")

    def open_chart(kind, values, length=6.0, theme=Theme(), set_times=(), heading=""):
        settings = {"type": kind, "values": values, "heading": heading}
        times = step_times(chart.count_steps(page, settings), set_times, length, (0, length))
        show(page, tmp_path, theme, chart.fill(page, settings, times, length), chart.css)

        def at(seconds, script):
            page.evaluate(SEEK, seconds * 1000)
            return page.evaluate(script)
        at(0, "0")
        return at

    yield open_chart
    page.context.close()


def draw(browser, work, kind, values, length=4, theme=Theme(), captions=(), heading=""):
    settings = {"type": kind, "values": values, "heading": heading}
    return render_overlays(browser, work, [Slide("chart", settings, 0, length)], list(captions),
                           99, theme)


def refused(browser, kind, values):
    page = browser.new_page()
    try:
        with pytest.raises(ComponentError) as e:
            find_component("chart").fill(page, {"type": kind, "values": values})
        return str(e.value)
    finally:
        page.close()


# left and right of each track's bar, or None for a zero, from the zero line
BARS = """(() => {
    const zero = document.querySelector('.zero').getBoundingClientRect().left;
    return [...document.querySelectorAll('.track')].map(x => {
        const r = x.querySelector('.bar')?.getBoundingClientRect();
        return r ? [r.left - zero, r.right - zero] : null }) })()"""
SHOWN = """[...document.querySelectorAll('.value:not(.room)')].map(
    x => +getComputedStyle(x).opacity)"""
TEXTS = "[...document.querySelectorAll('.value:not(.room)')].map(x => x.textContent)"
BOXES = """[...document.querySelectorAll('h1, .name, .value:not(.room)')].map(x => {
    const range = document.createRange(); range.selectNodeContents(x);
    const r = range.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom] })"""
# the percentage of the line that is still covered, from the right
COVERED = "parseFloat(getComputedStyle(document.querySelector('svg')).clipPath.split(' ')[1])"
# where on the screen the line turns
POINTS = """(() => {
    const line = document.querySelector('polyline'), to = line.getScreenCTM();
    return [...line.points].map(p => p.matrixTransform(to)).map(({ x, y }) => [x, y]) })()"""
DOTS = """[...document.querySelectorAll('.dot')].map(x => {
    const r = x.getBoundingClientRect();
    return [(r.left + r.right) / 2, (r.top + r.bottom) / 2] })"""


def overlapping(boxes):
    return [(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1:]
            if min(a[2], b[2]) - max(a[0], b[0]) > 1 and min(a[3], b[3]) - max(a[1], b[1]) > 1]


def test_bars_grow_one_at_a_time_to_their_exact_length(at):
    slide = at("bar", {"a": 100, "b": 50, "c": 25}, length=6)
    lengths = [[right - left for left, right in slide(t, BARS)] for t in (0, 0.2, 1, 2.2, 3, 5)]
    full = lengths[-1][0]
    assert lengths[0] == [0, 0, 0] and 0 < lengths[1][0] < full
    assert lengths[2] == [full, 0, 0] and 0 < lengths[3][1] < full / 2
    assert lengths[4] == pytest.approx([full, full / 2, 0], abs=0.1)
    assert lengths[5] == pytest.approx([full, full / 2, full / 4], abs=0.1)
    assert [slide(t, SHOWN) for t in (0, 1, 3, 5)] == [[0, 0, 0], [1, 0, 0], [1, 1, 0], [1, 1, 1]]


def test_bars_start_at_zero_whichever_way_they_go(at):
    bars = at("bar", {"up": "10%", "down": "-20%", "none": "0%", "same": "+10%"})(6, BARS)
    assert bars[2] is None and bars[0] == bars[3]
    assert [bars[0][0], bars[1][1]] == pytest.approx([0, 0], abs=0.1)
    assert -bars[1][0] == pytest.approx(2 * bars[0][1], abs=0.1)


@pytest.mark.parametrize("values,negative", [
    (["CHF-500", "CHF-200"], [True, True]), (["CHF−500", "CHF 200"], [True, False]),
    (["USD-$500", "USD$200"], [True, False]), (["pre-tax -$500", "pre-tax $200"], [True, False])])
def test_a_minus_after_letters_is_a_minus(at, values, negative):
    bars = at("bar", dict(zip("ab", values)))(6, BARS)
    assert [left < -1 for left, _ in bars] == negative
    assert (bars[0][1] - bars[0][0]) / (bars[1][1] - bars[1][0]) == pytest.approx(2.5, abs=0.01)


def test_a_tiny_bar_can_be_seen_but_a_zero_has_none(at):
    bars = at("bar", {"a": 10_000_000, "b": 1, "c": 0})(6, BARS)
    assert bars[1] == [0, 4] and bars[2] is None
    assert at("bar", {"a": 0, "b": 0})(6, BARS) == [None, None]


@pytest.mark.parametrize("values,lengths", [
    (["$1,234.50", "$617.25"], [2, 1]), (["1.234,50 €", "617,25 €"], [2, 1]),
    (["1 200 MB", "300 MB"], [4, 1]), (["1,000", "250"], [4, 1]), (["1,5", "3"], [1, 2]),
    (["12,34,568", "6,17,284"], [2, 1]), (["$.50", "$1"], [1, 2]), (["0.125", "0.25"], [1, 2]),
    (["Rs.500", "Rs.250"], [2, 1]), ([" 5%", "10% "], [1, 2]), (["1.000,0", "2.000"], [1, 2]),
    ([1.5, 3], [1, 2]), ([2.0, "4"], [1, 2])])
def test_values_are_drawn_to_scale_and_shown_as_written(at, values, lengths):
    slide = at("bar", dict(zip("ab", values)))
    (_, a), (_, b) = slide(6, BARS)
    assert a / b == pytest.approx(lengths[0] / lengths[1], abs=0.01)
    assert slide(6, TEXTS) == [{1.5: "1.5", 3: "3", 2.0: "2"}.get(x) or x.strip() for x in values]


@pytest.mark.parametrize("values,message", [
    ({"a": "$1.2M", "b": "$900K"}, '"$1.2M" and "$900K" are written differently'),
    ({"a": "$5", "b": 5}, '"$5" and "5" are written differently'),
    ({"a": "3 in 4", "b": "1"}, '"a" must be one number'),
    ({"a": "1", "b": "($500)"}, '"b" must be one number'),
    ({"a": "1", "b": "5-"}, '"b" must be one number'),
    ({"a": 1, "b": None}, '"b" must be one number, such as 1234 or "$1,234.50", got null'),
    ({"a": 1, "b": True}, '"b" must be one number'),
    ({"a": {"x": 1}, "b": {"x": 2}}, '"a" must be one number'),
    ({"a": "1.234", "b": "980"}, '"1.234" could mean thousands or decimals'),
    ({"a": "1,234.5", "b": "1.234,5"}, "not all written the same way"),
    ({"a": "1.2.3", "b": "2"}, "not all written the same way"),
    ({"a": "3 hours", "b": "1 hour"}, 'put the unit in the heading, such as "Hours per export"'),
    ({"a": "1" * 30, "b": "2"}, "too long to read"),
    ({"a": "$1,234,567,890.12 US", "b": "$2 US"}, 'shorten it, such as "$1.2M"'),
    ({"a": 50, "b": 100 / 3}, 'round it and write it as text, such as "33.3"'),
    ({"a" * 60: 1, "b": 2}, "a word that is too long"),
    ({"a": 1}, 'use the "number" slide'), ({}, "at least two")])
def test_values_that_would_mislead_are_refused(browser, values, message):
    for kind in ("bar", "line"):
        assert message in refused(browser, kind, values)


def test_too_many_values_or_an_unknown_type_are_refused(browser):
    many = {str(i): i for i in range(61)}
    assert "a bar chart can show 8 values at most, got 61" in refused(browser, "bar", many)
    assert "a line chart can show 60 values at most, got 61" in refused(browser, "line", many)
    assert refused(browser, "pie", {"a": 1, "b": 2}) == (
        """'chart' slide: type must be "bar" or "line", got "pie\"""")


def test_a_line_is_drawn_from_point_to_point(at):
    slide = at("line", {"a": 1, "b": 3, "c": 2}, length=6)
    points = [x for x, _ in slide(0, POINTS)]
    left, width = slide(0, """(() => { const r = document.querySelector('.plot')
        .getBoundingClientRect(); return [r.left, r.width] })()""")

    def pen(seconds):
        return left + width * (1 - slide(seconds, COVERED) / 100)
    assert pen(1) < points[0] and pen(2) == pytest.approx(points[0], abs=0.1)
    assert pen(2.3) == pytest.approx((points[0] + points[1]) / 2, abs=0.1)
    assert pen(3.9) == pytest.approx(points[1], abs=0.1)
    assert pen(4.7) > points[2]  # nothing is left covered, its round end included
    assert [slide(t, SHOWN) for t in (0.1, 2.5, 3, 5)] == [
        [1, 0, 0], [1, 0, 0], [1, 1, 0], [1, 1, 1]]
    assert slide(5, DOTS) == [pytest.approx(x, abs=0.1) for x in slide(5, POINTS)]


@pytest.mark.parametrize("values,heights", [
    ([50, 100, 75], [.5, 1, .75]), ([5, 5, 5], [1, 1, 1]), ([0, 0], [0, 0]),
    (["-$5", "$5", "$0"], [0, 1, .5]), ([-4, -1], [0, .75])])
def test_a_line_has_zero_on_its_scale(at, values, heights):
    slide = at("line", {str(i): x for i, x in enumerate(values)})
    top, height, zero = slide(6, """(() => {
        const r = document.querySelector('.plot').getBoundingClientRect();
        return [r.top, r.height, document.querySelector('.zero').getBoundingClientRect().bottom]
    })()""")
    assert [1 - (y - top) / height for _, y in slide(6, POINTS)] == pytest.approx(heights)
    low = min(0, *(float(str(x).replace("$", "")) for x in values))
    span = max(0, *(float(str(x).replace("$", "")) for x in values)) - low or 1
    assert zero == pytest.approx(top + height * (1 + low / span), abs=0.1)


def test_a_long_line_names_its_ends_and_its_extremes(at):
    slide = at("line", MONTHS)
    assert slide(6, "document.querySelector('polyline').getAttribute('points')").count(",") == 12
    assert sorted(slide(6, TEXTS)) == ["39", "42", "77", "80"]


@pytest.mark.parametrize("values,named", [
    ([10, 95, 12, 14, 13, 15, 11], ["10", "11", "95"]),
    # where there isn't room beside the peak or the dip, the end goes without
    ([5] * 58 + [90, 7], ["5", "90"]), ([50, -90] + [60] * 58, ["-90", "60"]),
    ([5] * 50 + [90] * 10, ["5", "90"])])
def test_the_highest_and_lowest_of_a_long_line_are_named_first(at, values, named):
    assert sorted(at("line", {str(i): x for i, x in enumerate(values)})(6, TEXTS)) == named


@pytest.mark.parametrize("kind", ["bar", "line"])
@pytest.mark.parametrize("values", [
    {"Before": "-$1,234,567.89", "After": "$1,234,567.89"},
    {str(i): "$1,234,567" for i in range(6)}, {str(i): i * 1000 % 7000 for i in range(8)}])
def test_values_are_never_smaller_than_the_captions(at, kind, values):
    sizes = at(kind, values)(6, """[...document.querySelectorAll('.value')].map(
        x => parseFloat(getComputedStyle(x).fontSize))""")
    assert min(sizes) >= 38


@pytest.mark.parametrize("kind,names", [
    ("line", ["Sales", "Support", "Manufacturing", "Design", "Legal", "People"]),
    ("line", ["Retail", "Pharmaceuticals", "Energy", "Transport", "Media"]),
    ("line", [f"{x} 2026" for x in ("July", "August", "September", "October", "November",
                                    "December")]),
    ("bar", ["Telecommunications", "Pharmaceuticals"])])
@pytest.mark.parametrize("variables", ["", "--subtitle-size: 60px", "--font: Verdana"])
def test_a_word_in_a_name_is_not_split(at, themed, kind, names, variables):
    slide = at(kind, {x: 2 + i for i, x in enumerate(names)}, theme=themed(variables))
    lines = slide(6, """[...document.querySelectorAll('.name')].flatMap(x => {
        const text = x.firstChild, range = document.createRange();
        return [...text.data.matchAll(/[^ ]+/g)].map(word => {
            range.setStart(text, word.index); range.setEnd(text, word.index + word[0].length);
            return range.getClientRects().length }) })""")
    assert lines and set(lines) == {1}
    assert not overlapping(slide(6, BOXES))


def test_a_long_word_leaves_room_for_the_bars(browser, tmp_path):
    with pytest.raises(ComponentError, match="doesn't fit"):
        draw(browser, tmp_path, "bar", {"a" * 32: "$1,234,567.89", "b": "-$1,234,567.89"})


@pytest.mark.parametrize("kind,values", [
    ("bar", {"Before": "50", "After": "1"}),
    ("bar", {f"Team {i}": 10 ** i for i in range(8)}),
    ("bar", {"A practice with a rather long name": "$1,234,567.89", "B": "-$1,234,567.89"}),
    ("line", MONTHS), ("line", {str(i): i * 37 % 23 - 9 for i in range(60)}),
    ("line", {"Q1 2026": "$1,234,567.89", "Q2 2026": "$234,567.89", "Q3 2026": "$934,567.89",
              "Q4 2026": "$2,234,567.89"}),
    ("line", {"a": 0, "b": 100, "c": 0, "d": 100, "e": 3, "f": 100}),
    ("line", {"a": -50, "b": 100, "c": -5, "d": -100, "e": 20, "f": -3})])
@pytest.mark.parametrize("variables", ["", LIGHT + "; --heading-size: 150px; --card-align: right",
                                       "--font: Verdana"])
def test_text_stays_apart_and_clear_of_the_caption(browser, at, themed, tmp_path, kind, values,
                                                   variables):
    theme, heading = themed(variables), "Over the year"
    _, caption = draw(browser, tmp_path, kind, values, theme=theme, heading=heading,
                      captions=[Caption("word " * 16, 0, 4)])
    boxes = at(kind, values, theme=theme, heading=heading)(6, BOXES)
    top = 1080 - caption.bottom - Image.open(caption.path).height + 40  # 40 is a clear margin
    assert all(199 <= left and right <= 1721 and bottom < top and y >= 80
               for left, y, right, bottom in boxes)
    assert not overlapping(boxes)


@pytest.mark.parametrize("values", [
    MONTHS, {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5, "f": 6}, {"a": 9, "b": 2, "c": 8, "d": 1},
    {str(i): i * 37 % 23 for i in range(60)}, {"a": 5, "b": -3, "c": 4, "d": -6}])
def test_a_line_does_not_cross_its_own_values(at, values):
    slide = at("line", values)
    points = slide(6, POINTS)
    boxes = slide(6, BOXES)
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        for step in range(101):
            x, y = x1 + (x2 - x1) * step / 100, y1 + (y2 - y1) * step / 100
            assert not any(l < x < r and t < y < b for l, t, r, b in boxes)


@pytest.mark.parametrize("align", ["left", "center", "right"])
def test_the_heading_follows_the_card_align(at, themed, align):
    left, _, right, _ = at("bar", {"a": 1, "b": 2}, heading="Hi",
                           theme=themed(f"--card-align: {align}"))(6, BOXES)[0]
    assert {"left": left == 200, "right": right == pytest.approx(1720, abs=3),
            "center": left + right == pytest.approx(1920, abs=3)}[align]


@pytest.mark.parametrize("kind", ["bar", "line"])
def test_text_that_does_not_fit_stops_with_an_error(browser, tmp_path, kind):
    for values, heading in (({"a": 1, "b": 2}, "A very long heading " * 20),
                            ({"far too much to say " * 30: 1, "b": 2}, "")):
        with pytest.raises(ComponentError, match="slide 1 of the video .'chart'.*doesn't fit"):
            draw(browser, tmp_path, kind, values, heading=heading)


@pytest.mark.parametrize("kind", ["bar", "line"])
def test_every_color_comes_from_the_card_and_the_accent(at, themed, kind):
    """A light theme may leave --text white, for its captions."""
    def colors(variables):
        return set(at(kind, {"a": 1, "b": 2}, heading="Hi", theme=themed(variables))(
            6, """(() => {
                const all = (x) => [...document.querySelectorAll(x)].map(x => getComputedStyle(x));
                return [...all('h1, .name, .value').map(x => x.color),
                        ...all('.bar, .dot, .zero').map(x => x.backgroundColor),
                        ...all('polyline').map(x => x.stroke)] })()"""))
    black, blue = {"rgb(17, 17, 17)", "rgb(34, 34, 34)"}, "rgb(36, 86, 230)"
    assert colors("--text: #fff; " + LIGHT) == black | {blue}
    assert colors(LIGHT + "; --chart-color: #0a0") == black | {"rgb(0, 170, 0)"}


@pytest.mark.parametrize("kind", ["bar", "line"])
@pytest.mark.parametrize("length,set_times", [(0.5, ()), (1.2, ()), (2.5, [0, 2.4]), (2.5, [2.49])])
def test_a_chart_is_finished_before_a_short_slide_ends(at, kind, length, set_times):
    last = (int(length * 30) - 1) / 30
    drawn = BARS if kind == "bar" else COVERED
    slide = at(kind, {"a": 3, "b": 2, "c": 1}, length, set_times=set_times)
    assert slide(last, SHOWN) == [1, 1, 1]
    assert slide(last, drawn) == slide(99, drawn)
    assert slide(99, drawn) == at(kind, {"a": 3, "b": 2, "c": 1}, 20)(99, drawn)


@pytest.mark.parametrize("kind", ["bar", "line"])
def test_the_film_is_the_same_every_time(browser, tmp_path, kind):
    films = []
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        [film] = draw(browser, tmp_path / name, kind, {"a": 3, "b": 1}, length=2, heading="Hi")
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(film.path),
                        str(tmp_path / name / "%03d.png")], check=True)
        films.append([Image.open(x) for x in sorted((tmp_path / name).glob("*.png"))])
    assert len(films[0]) == len(films[1]) > 30
    assert all(ImageChops.difference(a, b).getbbox(alpha_only=False) is None
               for a, b in zip(*films))


@pytest.mark.parametrize("kind", ["bar", "line"])
def test_a_short_film_ends_on_the_same_picture_as_a_long_one(browser, tmp_path, kind):
    shots = []
    for length in (0.5, 4):
        (tmp_path / str(length)).mkdir()
        [film] = draw(browser, tmp_path / str(length), kind, {"a": 3, "b": 1}, length=length)
        shot = tmp_path / f"{length}.png"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(film.path), "-update", "1", str(shot)],
                       check=True)
        shots.append(Image.open(shot))
    # text that faded in can be one level of 255 off, by rounding
    assert all(most <= 1 for _, most in ImageChops.difference(*shots).getextrema())
