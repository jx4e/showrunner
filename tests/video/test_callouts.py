"""Callouts as they are in finished videos, and where they are placed."""
import subprocess

import pytest
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from showrunner.recording.capture import LAUNCH_ARGS
from showrunner.themes.theme import Theme
from showrunner.video import callouts
from showrunner.video.animation import stopped_page
from showrunner.video.callouts import Box, Callout, CalloutError, check_text, render_callouts
from showrunner.video.clock import FPS, Clock
from showrunner.video.overlays import Caption, Slide, render_overlays
from showrunner.video.render import View, Zoom, mux

CAPTIONS = Box(340, 890, 1580, 1080)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=LAUNCH_ARGS)
        yield b
        b.close()


@pytest.fixture(scope="module")
def raw(tmp_path_factory):
    """4 s of white with a green element at 600, 400, which is 300 by 100."""
    path = tmp_path_factory.mktemp("footage") / "raw.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=white:size=3840x2160:rate=30:duration=4,"
                    "drawbox=x=1200:y=800:w=600:h=200:c=0x00ff00:t=fill",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def theme(tmp_path, css):
    (tmp_path / "theme.css").write_text(css)
    return Theme("plain", tmp_path / "theme.css")


@pytest.fixture
def red_arrow(tmp_path):
    return theme(tmp_path, ":root { --accent: #f00; } .callout { visibility: hidden; }"
                 ".callout-arrow { filter: none; } .callout-arrow path:first-child { stroke: none; }")


def frames(video):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(video), "-f", "rawvideo",
                                   "-pix_fmt", "rgb24", "-"])
    size = 1920 * 1080 * 3
    return [Image.frombytes("RGB", (1920, 1080), raw[i:i + size]) for i in range(0, len(raw), size)]


def bounds(image, more, less):
    channels = image.split()
    return ImageChops.subtract(channels[more], channels[less]).point(
        lambda v: 255 * (v > 110)).getbbox()


@pytest.mark.parametrize("trim,cut,hold", [
    (0, None, None), (0.517, None, None), (0.51, (1.0, 1.3), None), (0.51, (1.0, 1.3), (1.5, 0.5))])
def test_arrow_stays_on_its_element_through_a_zoom_in_and_out(browser, raw, tmp_path, red_arrow,
                                                              trim, cut, hold):
    """In every frame, wherever the video starts, and when a cut goes through the glide or the
    picture is held still between the two."""
    zooms = [Zoom(1.2, 0.7, View.around(700, 430, 800)), Zoom(2.4, 0.7, View())]
    clock = Clock(((trim + cut[0], trim + cut[1]),) if cut else (),
                  ((trim + hold[0], hold[1]),) if hold else ())
    drawn = render_callouts(browser, tmp_path, [Callout("One click", 600, 400, 300, 100, 0.7, 3.5)],
                            [], zooms, trim, 4, red_arrow, clock)
    shown = frames(mux(raw, [], tmp_path / "out.mp4", trim_start=trim, zooms=zooms,
                       overlays=drawn, clock=clock))
    widths, seen = set(), [bounds(f, 0, 1) for f in shown]
    first, last = round((0.7 - trim) * FPS), round((clock.at(3.5) - trim) * FPS)
    assert not any(seen[:first]) and not any(seen[last:])
    for frame, arrow in zip(shown[first + 4:last - 4], seen[first + 4:last - 4]):
        element = bounds(frame, 1, 0)
        assert abs((arrow[0] + arrow[2]) / 2 - (element[0] + element[2]) / 2) <= 4
        assert -1 <= arrow[3] - element[1] <= 9  # its point is just inside the top edge
        widths.add(element[2] - element[0])
    assert min(widths) == 300 and max(widths) == 720 and len(widths) > 10


def arrange(items, views=None, captions=CAPTIONS, size=(200, 70), same_time=True):
    """Places for elements given as (x, y, width, height), in every view."""
    views = dict(enumerate(views or [View(), View()]))
    found = [Callout(f"Number {i}", *box, 0, 1) for i, box in enumerate(items)]
    return callouts._arrange(found, [range(len(views))] * len(items), views, [size] * len(items),
                             captions)


def check(place, element, captions=CAPTIONS):
    label = place.label
    assert label.left >= 24 and label.top >= 24 and label.right <= 1896 and label.bottom <= 1056
    assert not label.near(element) and not (captions and label.near(captions))
    (x, y) = place.tip
    assert element.left <= x <= element.right and element.top <= y <= element.bottom
    (x, y) = place.start
    assert label.left <= x <= label.right and label.top <= y <= label.bottom


@pytest.mark.parametrize("x", [0, 12, 400, 900, 1500, 1812])
@pytest.mark.parametrize("y", [0, 12, 500, 850, 960, 1036])
@pytest.mark.parametrize("size", [(200, 70), (440, 160)])
def test_label_is_clear_of_everything_wherever_the_element_is(x, y, size):
    """All through a zoom onto the element, as far in as it goes by itself and then further."""
    width, height = 96, 40
    for scale in (2, 5):
        to = View.around(x + width / 2, y + height / 2, 1920 / scale)
        views = [View(to.x * p, to.y * p, 1920 + (to.width - 1920) * p)
                 for p in [0, *(i / 20 for i in range(21)), 1]]
        [plan] = arrange([(x, y, width, height)], views, size=size)
        for found, view in zip(plan, views):
            if found is None:
                assert 0 < view.x + view.y and view.width != to.width  # only while it moves
                continue
            k = 1920 / view.width
            check(found[0], Box(max(0, (x - view.x) * k), max(0, (y - view.y) * k),
                                min(1920, (x + width - view.x) * k),
                                min(1080, (y + height - view.y) * k)))


def test_label_keeps_to_one_side_if_it_can_and_fades_to_another_if_not():
    below, above = (900, 20, 100, 40), (900, 500, 100, 40)
    for box in (below, above):
        [plan] = arrange([box], [View()] * 30)
        assert len({x for x, _ in plan}) == 1
    # an element that is pushed from the bottom of the frame to the top needs two
    views = [View(480, 540 * i / 59, 960) for i in range(60)]
    [plan] = arrange([(700, 540, 520, 40)], views, size=(440, 300))
    sides = [found and ("above" if found[0].label.bottom < found[0].tip[1] else "below")
             for found in plan]
    change = sides.index("below")
    assert set(sides[:change]) <= {"above", None} and set(sides[change:]) == {"below"}
    shown = [found[1] if found else 0 for found in plan]
    assert max(shown[change - 1:change + 1]) < 0.2 and shown[change + 8] == 1


def test_callouts_at_once_do_not_cover_each_other_or_what_the_others_point_at():
    # two buttons side by side, and two rows of a list, one under the other
    for items in ([(900, 470, 110, 40), (1030, 470, 120, 40)],
                  [(300, 400, 500, 40), (300, 445, 500, 40)]):
        places = [plan[0][0] for plan in arrange(items)]
        elements = [Box(x, y, x + w, y + h) for x, y, w, h in items]
        for place, element, other in zip(places, elements, reversed(elements)):
            check(place, element)
            assert not place.label.near(other)
        a, b = places
        assert not any(p.near(q) for p in (a.label, a.arrow) for q in (b.label, b.arrow))


def test_refuses_what_there_is_no_room_for():
    with pytest.raises(CalloutError, match="'Number 0': there is no room .* something smaller"):
        arrange([(0, 0, 1920, 1080)])
    crowd = [(900, 500, 100, 40)] * 9
    with pytest.raises(CalloutError, match="clear of 'Number 0'.*showing too.*one after the other"):
        arrange(crowd)


def test_too_long_or_empty_text_is_refused():
    assert check_text("x" * 60)
    with pytest.raises(CalloutError, match="61 characters, and at most 60"):
        check_text("x" * 61)
    for text in ("", "  ", None, 5):
        with pytest.raises(CalloutError, match="needs some text"):
            check_text(text)


def label_size(browser, tmp_path, text, **kwargs):
    context = browser.new_context()
    try:
        [size], area = callouts._sizes(context.new_page(), tmp_path, kwargs.get("theme", Theme()),
                                       [Callout(text, 0, 0, 1, 1, 0, 1)],
                                       kwargs.get("captions", []))
        return size, area
    finally:
        context.close()


def test_long_text_wraps_and_markup_is_only_text(browser, tmp_path):
    (short, line), area = label_size(browser, tmp_path, "One click")
    assert short < 260 and line < 80 and area is None  # on one line
    for text in ("Every client in one file, ready to send to them all at once!", "W" * 60):
        (width, height), _ = label_size(browser, tmp_path, text)
        assert width <= 440 and height > line + 30
    (width, height), _ = label_size(browser, tmp_path, "Or a few at a time, if you like")
    assert width < 340 and height > line + 30  # no wider than its longer line
    (width, _), _ = label_size(browser, tmp_path, "<b>One</b>")
    assert width > label_size(browser, tmp_path, "One")[0][0] + 60


@pytest.mark.parametrize("css", [
    "@keyframes pop { from { transform: scale(.2); opacity: 0 } }"
    ".callout { animation: pop .3s ease-out both; }",
    "@keyframes grow { from { padding: 0; font-size: 10px } }"
    ".callout { animation: grow .3s both; }",
    "@keyframes pulse { from { scale: .5 } } .callout { animation: pulse 1s infinite; }",
    ".callout { transform: scale(.8); transition: transform 1s; }",
])
def test_a_label_the_theme_scales_or_animates_has_room_for_its_text(browser, tmp_path, css):
    def size(theme):
        context = browser.new_context()
        try:
            callout = Callout("One click", 0, 0, 10, 10, 0, 1)
            return callouts._sizes(stopped_page(context), tmp_path, theme, [callout], [])[0]
        finally:
            context.close()

    assert size(theme(tmp_path, css)) == size(Theme())


def test_room_for_captions_is_measured_in_the_theme(browser, tmp_path):
    shown = [Caption("Short.", 0, 1), Caption("word " * 16, 1, 2)]
    _, area = label_size(browser, tmp_path, "Hi", captions=shown)
    _, larger = label_size(browser, tmp_path, "Hi", captions=shown,
                           theme=theme(tmp_path, ":root { --caption-size: 60px; }"))
    assert area.right - area.left <= 1240 and 850 < area.top < 950
    assert larger.top < area.top - 40


def test_a_callout_is_gone_by_the_time_a_slide_covers_it(browser, raw, tmp_path):
    """It lies under the slide, so that it can't show on top of it while that fades in."""
    look = theme(tmp_path, ".callout, .callout * { background: #f00; color: #f00; }"
                 ".card, .card * { background: #00f; color: #00f; }")
    slide = Slide("title", {"heading": "Hi", "subtitle": ""}, 1.5, 3)
    under = render_callouts(browser, tmp_path, [Callout("Hi", 600, 400, 300, 100, 0.5, 1.8)], [],
                            [], 0, 4, look)
    over = render_overlays(browser, tmp_path, [slide], [], 4, look)
    shown = frames(mux(raw, [], tmp_path / "out.mp4", overlays=[*under, *over]))
    red = [f.getpixel((735, 300))[0] - f.getpixel((735, 300))[1] > 60 for f in shown]
    assert any(red[20:45]) and not any(red[54:])


def test_hidden_while_the_camera_is_elsewhere_and_says_if_it_never_shows(browser, tmp_path, capsys):
    away = View(960, 540, 960)
    zooms = [Zoom(0.5, 0.2, away), Zoom(1.5, 0.2, View())]
    callout = Callout("Hi", 100, 100, 100, 40, 0, 3)
    views = {n: away if 21 <= n < 45 else View() for n in range(90)}
    [plan] = callouts._arrange([callout], [range(90)], views, [(100, 70)], None)
    assert [x is None for x in plan] == [21 <= n < 45 for n in range(90)]
    assert render_callouts(browser, tmp_path, [callout], [], zooms, 0, 3)
    assert capsys.readouterr().err == ""
    assert render_callouts(browser, tmp_path, [callout], [], zooms, 0.8, 1.4) == []
    assert "callout 'Hi' isn't in the video" in capsys.readouterr().err
