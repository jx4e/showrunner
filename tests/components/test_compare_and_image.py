"""The slides with two sides and with one image, measured in the browser."""
import pytest
from PIL import Image

from showrunner.components.component import ComponentError, find_component
from showrunner.themes.theme import Theme

OPACITY = "[...document.querySelectorAll('.side, .sides > i')].map(x => +getComputedStyle(x).opacity)"
IMAGES = """[...document.querySelectorAll('img')].map(x => {
    const r = x.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom] })"""
TEXTS = "[...document.querySelectorAll('.name, .value')].map(x => x.textContent)"
LONG = "Download every file, rename it and paste it into the shared folder by hand"


def sizes(boxes):
    return [(right - left, bottom - top) for left, top, right, bottom in boxes]


# ---- Before and after

def test_the_second_side_is_a_step_of_its_own(at):
    slide = at("compare", {"values": ["12 min", "40 s"]}, length=6)
    assert [slide(t, OPACITY) for t in (0, 2.9, 4)] == [[0, 0, 0], [1, 0, 0], [1, 1, 1]]
    assert slide(4, TEXTS) == ["Before", "12 min", "After", "40 s"]


def test_two_images_have_the_same_place_on_their_sides(at, picture):
    files = [picture("old.png", (1440, 900)), picture("new.png", (1440, 900))]
    slide = at("compare", {"images": ["old.png", "new.png"], "labels": ["Old", "New"]}, images=files)
    (a, b), (size, other) = slide(6, IMAGES), sizes(slide(6, IMAGES))
    assert size == other == pytest.approx((750, 750 * 900 / 1440), abs=1)
    assert a[1] == b[1] and a[0] + b[2] == pytest.approx(1920, abs=1)
    assert slide(1, IMAGES)[0] == a  # it doesn't move to make room
    assert slide(6, TEXTS) == ["Old", "New"]


@pytest.mark.parametrize("settings,message", [
    ({}, "needs two values or two images, the one before and then the one after, got 0"),
    ({"values": ["1"]}, "got 1"), ({"values": ["1", "2", "3"]}, "got 3"),
    ({"images": ["a.png"]}, "got 1"),
    ({"values": ["12 min"], "images": ["new.png"]}, "two values or two images, not both"),
    ({"values": ["1", "2"], "labels": ["Old"]}, "labels needs two, one for each side, got 1")])
def test_what_cannot_be_compared_is_refused(slide_browser, settings, message):
    page = slide_browser.new_page()
    with pytest.raises(ComponentError, match=f"'compare' slide: .*{message}"):
        find_component("compare").fill(page, settings)
    page.close()


@pytest.mark.parametrize("values", [["$1,234,567.00", "1%"], [LONG, "One click"], ["WWWWWWWW", "a"]])
@pytest.mark.parametrize("variables", [None, "", "--font: Verdana; --heading-size: 130px"])
def test_values_stay_on_their_side(at, draw, acme, values, variables):
    theme = Theme() if variables is None else acme(variables)
    settings = {"values": values, "heading": "Exporting 50 clients", "labels": [LONG, "After"]}
    _, caption = draw("compare", settings, theme)  # or it raises
    boxes = at("compare", settings, theme=theme)(6, """[...document.querySelectorAll('.value')]
        .map(x => { const range = document.createRange(); range.selectNodeContents(x);
                    const r = range.getBoundingClientRect(); return [r.left, r.right, r.bottom] })""")
    assert 139 <= boxes[0][0] and boxes[0][1] <= 891 and 1029 <= boxes[1][0]
    assert boxes[1][1] <= 1781 and max(boxes[0][2], boxes[1][2]) < caption


@pytest.mark.parametrize("settings", [
    {"values": ["x" * 60, "y"]}, {"values": ["1", "2"], "labels": ["x" * 60, "y"]},
    {"values": [LONG * 9, "y"]}])
def test_compared_text_that_does_not_fit_stops_with_an_error(draw, settings):
    with pytest.raises(ComponentError, match="'compare'.*doesn't fit on the slide"):
        draw("compare", settings)


def test_a_heading_that_leaves_images_no_room_stops_with_an_error(draw, picture):
    files = [picture("a.png"), picture("b.png")]
    with pytest.raises(ComponentError, match="'compare'.*doesn't fit on the slide"):
        draw("compare", {"images": ["a.png", "b.png"], "heading": LONG * 4}, images=files)


# ---- One image

@pytest.mark.parametrize("name,size,shown", [
    ("small.png", (200, 100), (200, 100)),  # never enlarged, as it would be blurred
    ("wide.webp", (3280, 400), (1640, 200)), ("tall.jpg", (500, 2000), None),
    ("huge.png", (4000, 4000), None), ("wide.svg", (40, 10), (1200, 300)),
    ("square.svg", (10, 10), None)])
@pytest.mark.parametrize("caption", ["", "Word " * 20])
@pytest.mark.parametrize("panel", [False, True])
def test_an_image_is_shown_whole(at, draw, picture, name, size, shown, caption, panel):
    file = picture(name, size)
    settings = {"file": name, "caption": caption, "panel": panel}
    drawn, narration = draw("image", settings, images=[file])
    red = Image.open(drawn.path).convert("RGB")
    dots = [(x, y) for y in range(0, 1080, 4) for x in range(0, 1920, 4)
            if (c := red.getpixel((x, y)))[0] > 240 and max(c[1:]) < 20]
    left, top = min(x for x, _ in dots), min(y for _, y in dots)
    right, bottom = max(x for x, _ in dots) + 4, max(y for _, y in dots) + 4
    assert (right - left) / (bottom - top) == pytest.approx(size[0] / size[1], rel=0.05)
    if shown and not panel:
        assert (right - left, bottom - top) == pytest.approx(shown, abs=8)
    elif not shown:
        assert bottom - top > 400  # it uses the height there is
    text = at("image", settings, images=[file])(0, "document.querySelector('p')"
                                                "?.getBoundingClientRect().top ?? 1080")
    assert 88 <= top and bottom <= min(narration, text) and 136 <= left and right <= 1784


def test_a_panel_has_the_color_that_text_has_on_the_card(draw, acme, tmp_path):
    """So that a dark logo on a dark card, or a light one on a light card, can be seen."""
    clear = tmp_path / "clear.png"
    Image.new("RGBA", (400, 300)).save(clear)

    def middle(panel, theme):
        drawn, _ = draw("image", {"file": "clear.png", "panel": panel}, theme, [clear])
        return Image.open(drawn.path).convert("RGB").getpixel((960, 440))
    assert max(middle(False, Theme())) < 80 and middle(True, Theme()) == (255, 255, 255)
    assert middle(False, acme()) == (255, 255, 255) and middle(True, acme()) == (17, 17, 17)
    assert middle(True, acme("--image-panel: #0f0")) == (0, 255, 0)


def test_a_long_caption_stops_with_an_error(draw, picture):
    with pytest.raises(ComponentError, match="'image'.*doesn't fit on the slide"):
        draw("image", {"file": "a.png", "caption": LONG * 5}, images=[picture("a.png", (900, 900))])


@pytest.mark.parametrize("name,settings", [
    ("compare", {"heading": "H", "values": ["1", "2"]}), ("image", {"file": "a.png", "caption": "C"})])
def test_text_takes_the_colors_for_the_card(at, acme, picture, name, settings):
    """A light theme may leave --text white, for its captions."""
    slide = at(name, settings, theme=acme("--text: #fff"), images=[picture("a.png")])
    colors = slide(6, "[...document.querySelectorAll('h1, p')].map(x => getComputedStyle(x).color)")
    assert set(colors) <= {"rgb(17, 17, 17)", "rgb(34, 34, 34)"} and colors
