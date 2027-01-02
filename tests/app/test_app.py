import json
import os
import shutil
import signal
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from showrunner import paths
from showrunner.app.server import serve_app
from showrunner.recording import runner
from showrunner.recording.demo import DevServerDown

ERROR = """Traceback (most recent call last):
  File "invoices.py", line 9, in run
playwright._impl._errors.TimeoutError: Page.click: Timeout 30000ms exceeded.
"""


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    """Long and noisy enough that the browser doesn't simply load all of it before a seek."""
    path = tmp_path_factory.mktemp("clip") / "clip.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi",
                    "-i", "testsrc2=size=1280x720:rate=30:duration=60,noise=alls=40:allf=t",
                    "-f", "lavfi", "-i", "sine=duration=60", "-c:v", "libx264", "-preset",
                    "ultrafast", "-pix_fmt", "yuv420p", "-b:v", "20M", str(path)], check=True)
    return path


@pytest.fixture
def demos(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DEMOS_DIR", tmp_path / "demos")
    monkeypatch.setattr(paths, "MEDIA_DIR", tmp_path / "media")
    (tmp_path / "demos").mkdir()
    return tmp_path / "media" / "demos"


@pytest.fixture
def add(demos, clip):
    def add(name, kind="", date=None):
        path = demos / name / f"{name}{kind}.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        shutil.copyfile(clip, part)
        if date:
            os.utime(part, (date, date))
        part.rename(path)
        return path
    return add


@pytest.fixture
def url(demos):
    with serve_app() as url:
        yield url


@pytest.fixture
def page(url):
    with sync_playwright() as pw:
        # A video with sound waits for the speakers, which can be off while a laptop is closed.
        browser = pw.chromium.launch(args=["--disable-audio-output"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        yield page
        browser.close()
    assert errors == []


def rows(page):
    return page.locator("aside").get_by_role("link")


def row(page, name):
    return page.get_by_role("link", name=name)


def title(page):
    return page.get_by_role("main").get_by_role("heading", level=2)


def test_empty_until_something_is_recorded(page, url, add):
    page.goto(url)
    expect(page.get_by_role("heading", name="No videos yet")).to_be_visible()
    expect(page.get_by_text("showrunner selftest", exact=True)).to_be_visible()
    add("first")  # shows up without a reload
    expect(title(page)).to_have_text("first")
    expect(page.locator("video")).to_be_visible()


def test_browse_play_and_seek(page, url, add):
    add("clients", date=2_000_000_000)
    add("bulk & export?", ".dry", date=1_000_000_000)
    page.goto(url)
    expect(rows(page)).to_have_count(2)
    expect(rows(page).first).to_contain_text("clients")
    expect(row(page, "clients")).to_contain_text("Real run")
    expect(row(page, "clients")).to_contain_text("1:00")
    expect(row(page, "bulk")).to_contain_text("Dry run")
    page.wait_for_function("[...document.querySelectorAll('aside img')]"
                           ".filter((i) => i.naturalWidth > 0).length === 2")
    assert page.locator("video").evaluate("(v) => v.paused")

    row(page, "bulk").click()
    expect(title(page)).to_have_text("bulk & export?")
    page.wait_for_function("document.querySelector('video').currentTime > 0.2")  # it plays
    at = page.locator("video").evaluate("""(v) => new Promise((done) => {
        v.pause(); v.onseeked = () => done(v.currentTime); v.currentTime = 50; })""")
    assert at == pytest.approx(50, abs=0.1)
    page.reload()
    expect(title(page)).to_have_text("bulk & export?")
    page.go_back()
    expect(title(page)).to_have_text("clients")


def play(page):
    page.locator("video").evaluate("(v) => { v.muted = true; return v.play(); }")
    page.wait_for_function("document.querySelector('video').currentTime > 0.2")


def assert_still_playing(page, src):
    video = page.locator("video")
    assert video.get_attribute("src") == src
    assert video.evaluate("(v) => !v.paused && v.currentTime > 0.2")


def test_a_newer_demo_does_not_replace_the_one_playing(page, url, add, demos):
    add("clients", date=1000)
    page.goto(url)
    play(page)
    src = page.locator("video").get_attribute("src")
    add("newer", date=2000)
    expect(rows(page).first).to_contain_text("newer")
    expect(title(page)).to_have_text("clients")
    assert_still_playing(page, src)
    shutil.rmtree(demos / "clients")  # only then does it move on
    expect(title(page)).to_have_text("newer")


def test_a_real_run_does_not_replace_the_first_dry_run_playing(page, url, add):
    (paths.DEMOS_DIR / "clients.py").write_text("")
    page.goto(url + "#videos/clients")
    expect(page.get_by_role("heading", name="No video yet")).to_be_visible()
    add("clients", ".dry", date=1000)
    expect(page.locator("video")).to_be_visible()
    play(page)
    src = page.locator("video").get_attribute("src")
    assert "/dry?" in src
    add("clients", date=2000)
    expect(row(page, "clients")).to_contain_text("Real run")
    assert_still_playing(page, src)


def test_switch_between_real_and_dry(page, url, add):
    add("clients", date=2000)
    add("clients", ".dry", date=1000)
    page.goto(url)
    video = page.locator("video")
    assert "/real?" in video.get_attribute("src")
    page.get_by_role("radio", name="Dry run").click()
    assert "/dry?" in video.get_attribute("src")


def test_shows_the_last_failure_until_it_is_fixed(page, url, demos):
    folder = demos / "invoices"
    folder.mkdir(parents=True)
    Image.new("RGB", (32, 18), "red").save(folder / "error.png")
    (folder / "error.txt").write_text(ERROR)
    page.goto(url)
    expect(row(page, "invoices")).to_contain_text("Failed")
    expect(page.get_by_text("TimeoutError: Page.click: Timeout 30000ms exceeded.",
                            exact=True)).to_be_visible()
    expect(page.get_by_text('File "invoices.py", line 9')).to_be_visible()
    page.wait_for_function("document.querySelector('.failure img').naturalWidth === 32")
    (paths.DEMOS_DIR / "invoices.py").write_text("")
    (folder / "error.txt").unlink()
    expect(page.get_by_text("showrunner record invoices --dry-run", exact=True)).to_be_visible()
    expect(page.get_by_text("TimeoutError")).to_have_count(0)


def test_shows_a_run_that_failed_before_the_browser_started(page, url, add, demos):
    add("invoices", ".dry")
    page.goto(url)
    expect(page.locator("video")).to_be_visible()
    script = paths.DEMOS_DIR / "invoices.py"
    script.write_text('NARRATION = []\nDEMO = {"base_url": "http://127.0.0.1:9"}\n'
                      'def run(demo):\n    pass\n')
    with pytest.raises(DevServerDown):
        runner.record(script, demos / "invoices", dry_run=True)
    expect(row(page, "invoices")).to_contain_text("Failed")
    expect(page.get_by_text("DevServerDown: http://127.0.0.1:9 is not reachable").first) \
        .to_be_visible()


def test_a_replaced_video_is_loaded_again(page, url, add):
    path = add("clients")
    page.goto(url)
    video = page.locator("video")
    expect(video).to_be_visible()
    before = video.get_attribute("src")
    path.write_bytes(b"still being written")
    expect(page.get_by_text("This video can't be played")).to_be_visible()
    add("clients")
    expect(video).to_be_visible()
    assert video.get_attribute("src") != before
    path.unlink()
    expect(page.get_by_role("heading", name="No videos yet")).to_be_visible()


def test_says_when_the_server_has_stopped(demos, add):
    add("clients")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        with serve_app() as url:
            page.goto(url)
            expect(title(page)).to_have_text("clients")
        expect(page.get_by_text("The app has stopped")).to_be_visible()
        browser.close()


def test_only_demo_videos_are_served(url, demos, add, tmp_path):
    add("clients")
    (tmp_path / "media" / "media.mp4").write_bytes(b"x")
    (demos / "clients" / "notes.txt").write_text("x")
    for path in ("video/..%2f../real", "video/../real", "video/%2e%2e/real", "video/clients/raw",
                 "video/clients/real/..", "video/clients/..%2fnotes.txt", "error/clients",
                 "thumbnail/%2e%2e/real", "thumbnail/nope/real", "demos/clients/notes.txt", "x"):
        with pytest.raises(urllib.error.HTTPError, match="404"):
            urllib.request.urlopen(url + path)


def test_app_command(tmp_path):
    env = os.environ | {"SHOWRUNNER_HOME": str(tmp_path)}
    app = subprocess.Popen([sys.executable, "-m", "showrunner.cli", "app", "--no-open"],
                           env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                           cwd=Path(__file__).parents[2])
    try:
        url = app.stdout.readline().split(" at ")[1].split()[0]
        with urllib.request.urlopen(url + "demos") as r:
            assert json.load(r) == []
        taken = url.rstrip("/").rpartition(":")[2]
        second = subprocess.run([sys.executable, "-m", "showrunner.cli", "app", "--no-open",
                                 "--port", taken], env=env, capture_output=True, text=True)
        assert second.returncode == 2
        assert "--port" in second.stderr and "Traceback" not in second.stderr
        app.send_signal(signal.SIGINT)
        assert app.wait(10) == 0
        assert app.stderr.read() == ""
    finally:
        app.kill()
        app.communicate()
