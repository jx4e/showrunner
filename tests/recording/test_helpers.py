import pytest
from playwright.sync_api import sync_playwright

from showrunner.recording.capture import Capture
from showrunner.recording.demo import Demo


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


def test_highlight_ring_appears_and_goes(demo):
    page = demo.page
    seen = []
    # Count ring elements from a background poll via a MutationObserver flag.
    page.evaluate("""() => { window.__ringSeen = false;
        new MutationObserver(() => { if (document.querySelector('.__showrunner_ring')) window.__ringSeen = true; })
          .observe(document.documentElement, {childList: true, subtree: true}); }""")
    demo.highlight(page.locator("#inc"), ms=600)
    assert page.evaluate("window.__ringSeen") is True
    page.wait_for_timeout(500)
    assert page.locator(".__showrunner_ring").count() == 0
