"""Apart from test_marks.py, as `record` can't start a browser while a fixture has one open."""
import subprocess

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
