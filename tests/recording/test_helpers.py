import pytest
from playwright.sync_api import sync_playwright

from showrunner.recording.capture import Capture
from showrunner.recording.demo import Demo
from showrunner.video.callouts import CalloutError


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def demo(browser, site_url, tmp_path):
    cap, _ctx, page = Capture.new_context(browser, tmp_path, None, base_url=site_url)
    page.goto("/index.html")
    d = Demo(page, cap, {}, site_url)
    yield d
    cap.finish()


def _cursor_box(page):
    return page.evaluate("""() => {
        const r = document.getElementById('__showrunner_cursor').getBoundingClientRect();
        return {x: r.left, y: r.top};
    }""")


def test_click_moves_cursor_and_clicks(demo):
    page = demo.page
    demo.click(page.locator("#inc"), glide_ms=300)
    assert page.locator("#count").inner_text() == "1"
    box = page.locator("#inc").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    c = _cursor_box(page)
    assert abs(c["x"] - cx) <= 3 and abs(c["y"] - cy) <= 3


def test_cursor_survives_navigation(demo):
    page = demo.page
    demo.click(page.locator("#next"), glide_ms=300)
    page.wait_for_url("**/next.html")
    page.wait_for_selector("#__showrunner_cursor", state="attached")
    assert page.locator("#__showrunner_cursor").is_visible()


def test_cursor_does_not_block_clicks(demo):
    page = demo.page
    box = page.locator("#inc").bounding_box()
    page.evaluate("([x, y]) => window.__showrunner.moveTo(x, y, 0)",
                  [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2])
    page.locator("#inc").click()
    assert page.locator("#count").inner_text() == "1"


def test_type_types(demo):
    demo.type(demo.page.locator("#name"), "Ada", delay_ms=10)
    assert demo.page.locator("#name").input_value() == "Ada"


def test_click_and_highlight_are_kept_as_marks_and_not_drawn_in_the_page(demo):
    page, button = demo.page, demo.page.locator("#inc")
    elements = "document.querySelectorAll('*').length"
    before, box = page.evaluate(elements), button.bounding_box()
    start = demo.capture_elapsed()
    demo.highlight(button, ms=300)
    demo.click(button, glide_ms=100)
    ring, pulse = demo.marks
    assert (ring.kind, ring.x, ring.y, ring.width, ring.height) == ("ring", *box.values())
    assert start <= ring.start < start + 0.2 and ring.end - ring.start == pytest.approx(0.3)
    cursor = _cursor_box(page)
    assert (pulse.kind, pulse.width, pulse.height) == ("pulse", 0, 0)
    assert abs(pulse.x - cursor["x"]) < 1 and abs(pulse.y - cursor["y"]) < 1
    assert ring.end <= pulse.start < demo.capture_elapsed() - 0.1
    assert page.evaluate(elements) == before


def test_ring_ends_when_the_page_is_left_but_not_on_a_change_of_address(demo):
    page = demo.page
    page.evaluate("setTimeout(() => history.pushState(null, '', '#there'), 100)")
    demo.highlight(page.locator("#inc"), ms=300)
    page.evaluate("setTimeout(() => location.href = 'next.html', 300)")
    demo.highlight(page.locator("#inc"), ms=1500)
    assert page.url.endswith("next.html")
    stayed, left = (m.end - m.start for m in demo.marks)
    assert stayed == pytest.approx(0.3) and 0.2 < left < 1.2


def test_steps_takes_a_list_and_says_so_when_given_one_locator(browser):
    page = browser.new_page()
    demo = Demo(page, None, {}, "")
    with pytest.raises(CalloutError, match=r"a list of elements, .* locator\.all\(\)"):
        demo.steps(page.locator("button"), seconds=1)
    page.close()
