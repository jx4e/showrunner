"""Apart from test_marks.py, as `record` can't start a browser while a fixture has one open."""
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image, ImageChops

from showrunner.recording import runner, saved


def frames(video):
    """Every decoded frame."""
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(video), "-f", "rawvideo",
                                   "-pix_fmt", "rgb24", "-"])
    size = 1920 * 1080 * 3
    return [Image.frombytes("RGB", (1920, 1080), raw[i:i + size]) for i in range(0, len(raw), size)]


def first(shown, seen):
    return next(i for i, f in enumerate(shown) if seen(f))


def test_marks_are_on_time_with_the_footage(tmp_path, site_url):
    """The page changes color at the moment each mark starts, which is when `highlight` and
    `click` begin to wait. Both changes are found in the finished video."""
    script = tmp_path / "timed.py"
    script.write_text(f"""
NARRATION = []
DEMO = {{"base_url": {site_url!r}}}
def setup(demo): demo.page.goto("/index.html")
def run(demo):
    page, wait, colors = demo.page, demo.page.wait_for_timeout, ["#00ff00", "#0000ff"]
    def change_color_and_wait(ms):
        if colors:
            page.evaluate("c => {{ document.body.style.background = c }}", colors.pop(0))
        wait(ms)
    demo.first_cue_at = demo.capture_elapsed()
    wait(500)
    page.wait_for_timeout = change_color_and_wait
    demo.highlight(page.locator("h2"), ms=600)
    demo.click(page.locator("#inc"))
    wait(500)
""")
    shown = frames(runner.record(script, tmp_path / "out", dry_run=True))
    marks = saved.load(tmp_path / "out" / "recording.dry").marks
    assert [m.kind for m in marks] == ["ring", "pulse"]
    empty = (1000, 900)
    green = first(shown, lambda f: f.getpixel(empty)[0] < 90)
    ring = first(shown, lambda f: f.getpixel((200, 36))[0] > 200 and f.getpixel((200, 36))[1] < 120)
    assert abs(ring - green) <= 2

    blue = first(shown, lambda f: f.getpixel(empty)[2] > 200 and f.getpixel(empty)[1] < 90)
    x, y = round(marks[1].x), round(marks[1].y)
    spot = lambda f: f.crop((x - 12, y - 6, x + 8, y - 1))  # noqa: E731  inside the button
    before = spot(shown[blue - 4])  # the cursor has all but arrived
    pulse = blue - 4 + first(shown[blue - 4:], lambda f: max(
        high for _, high in ImageChops.difference(spot(f), before).getextrema()) > 25)
    assert abs(pulse - blue) <= 2


@pytest.fixture
def slow_site():
    """/one is white. /two is green at once, but takes 2.2 s to finish loading."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/slow.js":
                time.sleep(2.2)
            color = "#00ff00" if self.path == "/two" else "#ffffff"
            script = "<script type=module src=/slow.js></script>" if self.path == "/two" else ""
            self.send_response(200)
            self.send_header("Content-Type",
                             "text/javascript" if self.path == "/slow.js" else "text/html")
            self.end_headers()
            if self.path != "/slow.js":
                self.wfile.write(f"""<!doctype html><body style="background:{color}">
<h1 style="position:absolute;left:200px;top:200px;width:300px;height:80px;margin:0">Title</h1>
{script}""".encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_a_ring_belongs_to_its_page_however_slowly_the_next_one_loads(tmp_path, slow_site):
    """The first ring goes when its page does, though the next page is still loading. The second
    is on that page, and isn't cut short when it finishes loading."""
    script = tmp_path / "slow.py"
    script.write_text(f"""
NARRATION = []
DEMO = {{"base_url": {slow_site!r}}}
def setup(demo): demo.page.goto("/one")
def run(demo):
    title = demo.page.locator("h1")
    demo.first_cue_at = demo.capture_elapsed()
    demo.page.evaluate("setTimeout(() => location.href = '/two', 500)")
    demo.highlight(title, ms=1500)
    demo.highlight(title, ms=1500)
    demo.pause(0.3)
""")
    shown = frames(runner.record(script, tmp_path / "out", dry_run=True))
    left, stayed = saved.load(tmp_path / "out" / "recording.dry").marks
    assert 0.4 < left.end - left.start < 1.2
    assert stayed.end - stayed.start == pytest.approx(1.5)

    green = first(shown, lambda f: f.getpixel((1000, 900))[0] < 90)
    plain = shown[green + 2].crop((170, 170, 530, 310))
    ringed = [max(high for _, high in ImageChops.difference(
        f.crop((170, 170, 530, 310)), plain).getextrema()) > 60 for f in shown[green:]]
    ring = ringed.index(True)
    assert ring >= 15  # none on the new page until its own
    assert 40 <= sum(ringed[ring:]) <= 46  # 1.5 s, less the faintest frames of its fades
