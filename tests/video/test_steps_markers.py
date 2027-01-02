"""The numbered markers of steps: where they go, and when each appears."""
import subprocess

import pytest
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from showrunner.recording.capture import LAUNCH_ARGS
from showrunner.themes.theme import Theme
from showrunner.video import callouts
from showrunner.video.callouts import (Callout, CalloutError, Element, Marker, Steps,
                                       render_callouts)
from showrunner.video.clock import Clock
from showrunner.video.placement import Box
from showrunner.video.render import View, mux

CAPTIONS = Box(340, 890, 1580, 1080)
SIZE = (46, 46)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=LAUNCH_ARGS)
        yield b
        b.close()


@pytest.fixture(scope="module")
def raw(tmp_path_factory):
    """4 s of white."""
    path = tmp_path_factory.mktemp("footage") / "raw.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=white:size=3840x2160:rate=30:duration=4", "-pix_fmt", "yuv420p",
                    str(path)], check=True)
    return path


def theme(tmp_path, css):
    (tmp_path / "theme.css").write_text(css)
    return Theme("plain", tmp_path / "theme.css")


def red_boxes(video):
    """What is clearly red in every frame, as the corners of one box around it."""
    data = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(video), "-f", "rawvideo",
                                    "-pix_fmt", "rgb24", "-"])
    size = 1920 * 1080 * 3
    for i in range(0, len(data), size):
        red, green, _ = Image.frombytes("RGB", (1920, 1080), data[i:i + size]).split()
        yield ImageChops.subtract(red, green).point(lambda v: 255 * (v > 110)).getbbox()


def arrange(boxes, views=None, captions=CAPTIONS, others=()):
    """Where the markers on boxes (x, y, width, height) are in every view, after `others`."""
    views = dict(enumerate(views or [View(), View()]))
    items = [*others, *(Marker(*box, str(i)) for i, box in enumerate(boxes, start=1))]
    sizes = [*[(200, 70)] * len(others), *[SIZE] * len(boxes)]
    return callouts._arrange(items, [range(len(views))] * len(items), views, sizes, captions)


def still(boxes, **given):
    return [plan[0][0].label for plan in arrange(boxes, **given)]


def check(labels):
    for i, label in enumerate(labels):
        assert label.left >= 10 and label.top >= 10 and label.right <= 1910 and label.bottom <= 1070
        assert not label.near(CAPTIONS)
        assert not any(label.near(x) for x in labels[:i])


@pytest.mark.parametrize("boxes,side", [
    ([(300, 200 + 48 * i, 900, 48) for i in range(6)], "left"),     # rows of a table
    ([(300 + 90 * i, 200, 80, 36) for i in range(5)], "above"),     # buttons side by side
    ([(300 + 90 * i, 10, 80, 36) for i in range(5)], "below"),      # the same along the top
    ([(0, 200 + 50 * i, 220, 44) for i in range(4)], "right"),      # a menu along the left
    ([(300 + 36 * i, 10, 32, 32) for i in range(6)], "below"),      # closer than markers can be
])
def test_markers_are_on_one_side_and_cover_nothing_marked(boxes, side):
    labels = still(boxes)
    check(labels)
    for label, (x, y, w, h) in zip(labels, boxes):
        assert not any(label.near(Box(a, b, a + c, b + d)) for a, b, c, d in boxes)
        assert {"left": label.right <= x, "right": label.left >= x + w, "above": label.bottom <= y,
                "below": label.top >= y + h}[side]
        middle = ((label.top + label.bottom) / 2 - y - h / 2 if side in ("left", "right")
                  else (label.left + label.right) / 2 - x - w / 2)
        assert abs(middle) <= w / 2  # beside its own, not the next one's


@pytest.mark.parametrize("x", [0, 900, 1824])
@pytest.mark.parametrize("y", [0, 500, 960, 1040])
def test_a_marker_is_in_the_frame_and_clear_of_captions_wherever_the_element_is(x, y):
    """All through a zoom onto it, as far in as it goes by itself and then further."""
    for scale in (2, 5):
        to = View.around(x + 48, y + 20, 1920 / scale)
        views = [View(to.x * p, to.y * p, 1920 + (to.width - 1920) * p)
                 for p in [0, *(i / 20 for i in range(21)), 1]]
        for found in arrange([(x, y, 96, 40), (950, 700, 50, 30)], views)[0]:
            assert found
            check([found[0].label])


def test_something_that_fills_the_view_is_marked_in_its_corner():
    [whole, inner] = still([(0, 0, 1920, 1080), (500, 500, 100, 40)])
    assert (whole.left, whole.top) == (10, 10) and inner.right == 490


def test_a_callout_and_markers_keep_clear_of_each_other():
    callout = Callout("Hi", 900, 500, 100, 40, 0, 1)
    [label, *markers] = still([(900, 300, 100, 40), (900, 420, 100, 40)], others=[callout])
    check(markers)
    element = Box(900, 500, 1000, 540)
    for marker in markers:
        assert not marker.near(label) and not marker.near(element)
    for box in ((900, 300, 1000, 340), (900, 420, 1000, 460)):
        assert not label.near(Box(*box))


def test_says_if_there_is_no_room():
    with pytest.raises(CalloutError, match="steps: there is no room for marker .* zoom in"):
        arrange([(900, 500, 4, 4)] * 20)
    with pytest.raises(CalloutError, match="'Hi': there is no room .* clear of marker 1"):
        arrange([(0, 0, 1900, 1000), (5, 5, 1900, 1000)],
                others=[Callout("Hi", 0, 0, 1920, 1080, 0, 1)])


def dots(shown, tmp_path, browser, raw, **given):
    """How many red markers each frame has, going by how wide they are together."""
    look = theme(tmp_path, ".marker { background: #f00; color: #f00; border-color: #f00;"
                 " box-shadow: none; }")
    drawn = render_callouts(browser, tmp_path, [], [], [], 0, 4, look, steps=[shown], **given)
    return [round((x[2] - x[0] + 54) / 100) if x else 0
            for x in red_boxes(mux(raw, [], tmp_path / "out.mp4", overlays=drawn))]


THREE = [Element(600 + 100 * i, 400, 60, 100) for i in range(3)]


def test_each_appears_with_the_narration_and_all_stay(tmp_path, browser, raw):
    """Spread over the line, of which a third goes by before the second one."""
    count = dots(Steps(THREE, 0.5, 3.5), tmp_path, browser, raw, spoken=[(0.5, 2.1)])
    assert count[:15] == [0] * 15 and count == [*sorted(count[:100]), *count[100:]]
    first = [count.index(n) for n in (1, 2, 3)]
    assert first == pytest.approx([15 + 3, 36 + 3, 50 + 3], abs=8)
    assert count[95] == 3 and count[106] == 0


def test_set_times_move_with_a_cut_and_one_that_does_not_fit_is_reported(
        tmp_path, browser, raw, capsys):
    cut = Clock(((1.0, 1.5),))
    count = dots(Steps(THREE, 0.5, 3.5, [0, 1.5, 2.0]), tmp_path, browser, raw, clock=cut)
    assert [count.index(n) for n in (1, 2, 3)] == pytest.approx([18, 48, 63], abs=3)
    assert capsys.readouterr().err == ""
    dots(Steps(THREE, 0.5, 1.5, [0, None, 2.0]), tmp_path, browser, raw)
    assert "steps on 3 elements: step 3 is set to 2 s, but the set lasts" in capsys.readouterr().err


def test_a_marker_has_one_size_at_any_zoom_and_grows_with_its_text(tmp_path, browser):
    def size(look):
        context = browser.new_context()
        try:
            return callouts._sizes(context.new_page(), tmp_path, look,
                                   [Marker(0, 0, 1, 1, "6")], [])[0][0]
        finally:
            context.close()
    width, height = size(Theme())
    assert width == height and 44 <= width <= 48
    assert size(theme(tmp_path, ":root { --marker-size: 40px; }")) == [70, 70]
