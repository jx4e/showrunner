"""One PNG of everything a theme changes: a title card above a sample app with the
ring, click pulse and a full-length caption. Uses the same drawing code as a recording."""
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

from ..recording.capture import LAUNCH_ARGS, cursor_script
from ..video.overlays import Caption, Card, render_overlays
from .theme import BASE_CSS, Theme, read_colors, show

CAPTION = "This is a caption at its full length, so you can see how two lines sit together."


def render_preview(theme: Theme, out: Path) -> Path:
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        work = Path(tmp)
        browser = pw.chromium.launch(headless=True, args=LAUNCH_ARGS)
        try:
            colors = read_colors(browser, work, theme)
            card, caption = render_overlays(
                browser, work, [Card("Bulk export", "50 clients, one file", 0, 1)],
                [Caption(CAPTION, 1, 2)], video_end=3, theme=theme)
            context = browser.new_context(viewport={"width": 1920, "height": 2160})
            context.add_init_script(script=cursor_script(*colors))
            page = context.new_page()
            show(page, work, Theme(), BASE_CSS.with_name("preview.html").read_text()
                 + f"<img class=shot style='top:0' src='{card.path.name}'>"
                   f"<img class=shot style='bottom:{caption.bottom}px' src='{caption.path.name}'>")
            page.evaluate("""async () => {
                const box = id => document.getElementById(id).getBoundingClientRect();
                Element.prototype.remove = () => {};  // hold the pulse for the screenshot
                const p = box('pulse'), sr = window.__showrunner;
                await sr.moveTo(p.x + p.width / 2, p.y + p.height / 2, 0);
                sr.ring(box('ring'), 60000);
                sr.pulse();
                for (const a of document.getAnimations()) { a.pause(); a.currentTime = 150; }
            }""")
            out.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(out), scale="css")
        finally:
            browser.close()
    return out
