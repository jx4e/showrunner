import subprocess

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright

from showrunner.recording.capture import Capture


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


def _duration(path) -> float:
    return float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)]))


def _frame(video, at, dest):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{at:.3f}", "-i", str(video),
                    "-frames:v", "1", str(dest)], check=True)
    return Image.open(dest).convert("RGB")


def test_capture_duration_matches_elapsed(browser, site_url, tmp_path):
    cap, ctx, page = Capture.new_context(browser, tmp_path, None, base_url=site_url)
    page.goto("/index.html")
    page.wait_for_timeout(2000)
    t = cap.elapsed()
    video = cap.finish()
    assert video.exists()
    assert abs(_duration(video) - t) < 0.3
    assert not (tmp_path / "frames").exists()


def test_capture_frame_shows_page(browser, site_url, tmp_path):
    cap, ctx, page = Capture.new_context(browser, tmp_path, None, base_url=site_url)
    page.goto("/index.html")
    page.wait_for_timeout(800)
    box = page.locator("#count").bounding_box()
    t1 = cap.elapsed()
    page.click("#inc")
    page.wait_for_timeout(1000)
    video = cap.finish()
    before = _frame(video, t1 - 0.2, tmp_path / "before.png")
    after = _frame(video, t1 + 0.5, tmp_path / "after.png")
    assert after.size == (1920, 1080)
    # not blank: the page has dark text on a white background
    assert after.convert("L").getextrema()[0] < 100
    # the #count digit changed between before and after the click
    crop = (int(box["x"]), int(box["y"]), int(box["x"] + box["width"]), int(box["y"] + box["height"]))
    assert before.crop(crop).tobytes() != after.crop(crop).tobytes()


def test_on_frame_ignores_closed_session(tmp_path):
    from playwright.sync_api import Error

    class ClosedCdp:
        def send(self, *a, **k):
            raise Error("Session closed. Most likely the page has been closed.")

    cap = object.__new__(Capture)
    cap._frames_dir = tmp_path
    cap._timestamps = []
    cap._cdp = ClosedCdp()
    cap._on_frame({"data": "AAAA", "sessionId": 1, "metadata": {"timestamp": 1.0}})
    assert len(cap._timestamps) == 1
