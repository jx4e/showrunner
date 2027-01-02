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
from playwright.sync_api import expect, sync_playwright

from showrunner import paths
from showrunner.app.server import serve_app
from showrunner.app.theme_library import ThemeLibrary
from showrunner.themes.editor import read_variables
from showrunner.themes.theme import ThemeError, create_theme, find_theme


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    for name in ("DEMOS_DIR", "MEDIA_DIR", "THEMES_DIR"):
        monkeypatch.setattr(paths, name, tmp_path / name.lower())
    return paths.THEMES_DIR


@pytest.fixture
def url(folders):
    with serve_app() as url:
        yield url


@pytest.fixture
def context():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        errors = []
        context.on("weberror", lambda e: errors.append(str(e.error)))
        yield context
        browser.close()
    assert errors == []


@pytest.fixture
def page(context):
    return context.new_page()


def ask(url, body=None):
    request = urllib.request.Request(url, body and json.dumps(body).encode(),
                                     {"Origin": "/".join(url.split("/")[:3])})
    try:
        with urllib.request.urlopen(request) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def status(page):
    return page.get_by_test_id("status")


def open_editor(page, url, name):
    page.goto(f"{url}#themes/{name}")
    expect(page.get_by_role("heading", level=1)).to_have_text(name)
    expect(status(page)).to_have_text("Up to date")


def card(page, name):
    return page.get_by_role("listitem").filter(has=page.get_by_role("heading", name=name, exact=True))


def variable(css, name="--text"):
    return read_variables(css.read_text())[name]


def test_navigation_is_in_the_address(page, url):
    create_theme("acme")
    page.goto(url)
    expect(page.get_by_role("heading", name="No videos yet")).to_be_visible()
    page.get_by_role("link", name="Themes").click()
    expect(page).to_have_title("Themes - showrunner")
    page.get_by_role("link", name="Edit acme").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("acme")
    assert page.url == url + "#themes/acme"
    page.reload()
    expect(page.get_by_role("heading", level=1)).to_have_text("acme")
    page.go_back()
    expect(page.get_by_role("heading", level=1)).to_have_text("Themes")
    page.go_back()
    expect(page.get_by_role("heading", name="No videos yet")).to_be_visible()


def test_create_a_theme_from_the_built_in_one(page, url, folders):
    page.goto(url + "#themes")
    expect(page.get_by_role("listitem")).to_have_count(1)
    expect(card(page, "default").get_by_role("link")).to_have_count(0)
    card(page, "default").get_by_role("button", name="Create a theme").click()
    name = page.get_by_role("textbox", name="New theme")
    expect(name).to_be_focused()
    name.fill("../evil")
    name.press("Enter")
    expect(page.get_by_text("The theme wasn't created: bad theme name '../evil'")).to_be_visible()
    assert not folders.exists() and not (folders.parent / "evil").exists()
    name.fill("acme")
    name.press("Enter")
    expect(status(page)).to_have_text("Up to date")
    assert (folders / "acme" / "theme.css").is_file()
    page.goto(url + "#themes/default")
    expect(page.get_by_role("main").get_by_text("It is the built-in look.")).to_be_visible()


def test_pictures_show_the_theme_and_follow_its_file(page, url):
    css = create_theme("acme")
    css.write_text("""@keyframes in { from { opacity: 0 } } @keyframes spin { to { rotate: 360deg } }
        .card { background: #00ff00 } .card h1 { animation: in 60s both }
        .caption { background: #0000ff; animation: spin 1s infinite }""")
    page.goto(url + "#themes")
    frame = card(page, "acme").frame_locator("iframe")
    expect(frame.locator(".card")).to_have_css("background-color", "rgb(0, 255, 0)")
    expect(frame.locator(".caption")).to_have_css("background-color", "rgb(0, 0, 255)")
    expect(frame.locator("h1")).to_have_css("opacity", "1")
    assert frame.locator("body").evaluate(
        "() => document.getAnimations().every((a) => a.playState !== 'running')")
    css.write_text(".card { background: #ff0000 }")
    expect(frame.locator(".card")).to_have_css("background-color", "rgb(255, 0, 0)")


def test_far_away_pictures_are_not_loaded(page, url):
    for i in range(150):
        create_theme(f"theme{i:03}")
    asked = []
    page.on("request", lambda r: asked.append(r.url))
    page.goto(url + "#themes")
    expect(card(page, "theme000").frame_locator("iframe").locator("h1")).to_be_visible()
    page.wait_for_timeout(500)
    assert sum(u.endswith("/picture") for u in asked) < 100
    card(page, "theme149").scroll_into_view_if_needed()
    expect(card(page, "theme149").frame_locator("iframe").locator("h1")).to_be_visible()


def test_choose_the_default(page, url, folders):
    create_theme("acme")
    page.goto(url + "#themes")
    expect(card(page, "default").get_by_text("Default", exact=True)).to_be_visible()
    page.get_by_role("button", name="Make acme the default").click()
    expect(card(page, "acme").get_by_text("Default", exact=True)).to_be_visible()
    assert find_theme().name == "acme"
    shutil.rmtree(folders / "acme")
    expect(page.get_by_text("no theme 'acme'")).to_be_visible()
    page.get_by_role("button", name="Make default the default").click()
    expect(page.get_by_text("no theme 'acme'")).to_have_count(0)
    assert find_theme().name == "default"


def test_says_when_the_setting_wins(page, url, monkeypatch):
    create_theme("acme")
    monkeypatch.setenv("SHOWRUNNER_THEME", "acme")
    page.goto(url + "#themes")
    expect(page.get_by_text("SHOWRUNNER_THEME is set to acme, and it wins")).to_be_visible()
    expect(card(page, "acme").get_by_text("Default", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Make")).to_have_count(0)


def test_leaving_saves_stops_polling_and_keeps_undo(page, url):
    css = create_theme("acme")
    asked = []
    page.on("request", lambda r: asked.append(r.url))
    open_editor(page, url, "acme")
    page.get_by_label("Text color", exact=True).fill("#ff0000")
    page.evaluate("location.hash = '#themes'")  # before the change is saved by itself
    expect(page.get_by_role("heading", level=1)).to_have_text("Themes")
    page.wait_for_timeout(1200)
    assert variable(css) == "#ff0000"
    asked.clear()
    page.wait_for_timeout(1200)
    assert asked and not any("/state" in u for u in asked)

    page.get_by_role("link", name="Edit acme").click()
    expect(page.get_by_label("Text color", exact=True)).to_have_value("#ff0000")
    page.get_by_role("button", name="Undo").click()
    expect(page.get_by_label("Text color", exact=True)).to_have_value("#ffffff")
    assert variable(css) == "#fff"
    css.write_text(":root { --text: #123456; }")  # following the file works again too
    expect(page.get_by_label("Text color", exact=True)).to_have_value("#123456")


@pytest.mark.parametrize("leave", [
    lambda page: page.goto("about:blank"), lambda page: page.reload(),
    lambda page: page.close(run_before_unload=True)])
def test_closing_the_page_saves_first(context, page, url, leave):
    css = create_theme("acme")
    other = context.new_page()  # to wait with, when the first has closed
    open_editor(page, url, "acme")
    page.get_by_role("button", name="Advanced").click()
    page.get_by_label("Theme CSS").fill(":root { --text: #ff0000; }")
    leave(page)
    for _ in range(50):
        if css.read_text() == ":root { --text: #ff0000; }":
            return
        other.wait_for_timeout(50)
    pytest.fail("the change was lost")


def test_a_change_that_cannot_be_saved_is_kept_and_reported(page, url):
    css = create_theme("acme")
    open_editor(page, url, "acme")
    away = css.with_name("away.css")
    css.rename(away)
    page.get_by_label("Text color", exact=True).fill("#ff0000")
    page.evaluate("location.hash = '#themes'")
    expect(page.get_by_text("Your last change to acme isn't saved yet")).to_be_visible()
    asked = []
    page.on("dialog", lambda d: (asked.append(d.type), d.dismiss()))
    page.get_by_role("heading", level=1).click()  # browsers only ask after a click
    page.close(run_before_unload=True)
    page.wait_for_timeout(300)
    assert asked == ["beforeunload"]
    away.rename(css)
    expect(page.get_by_text("isn't saved yet")).to_have_count(0)
    page.wait_for_timeout(300)
    assert variable(css) == "#ff0000"


def test_two_tabs_on_different_themes(context, url):
    files = {name: create_theme(name) for name in ("acme", "globex")}
    pages = {name: context.new_page() for name in files}
    for name, page in pages.items():
        open_editor(page, url, name)
    pages["acme"].get_by_label("Text color", exact=True).fill("#ff0000")
    pages["globex"].get_by_label("Text color", exact=True).fill("#00ff00")
    for page in pages.values():
        expect(status(page)).to_have_text("Saved")
    pages["acme"].get_by_role("button", name="Undo").click()
    expect(pages["acme"].get_by_role("button", name="Undo")).to_be_disabled()
    expect(pages["globex"].get_by_role("button", name="Undo")).to_be_enabled()
    assert variable(files["acme"]) == "#fff" and variable(files["globex"]) == "#00ff00"


def test_names_from_the_browser_are_checked(url, folders, tmp_path):
    before = create_theme("acme").read_text()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "theme.css").write_text("/* secret-css */")
    (tmp_path / "empty").mkdir()
    (folders / "linked").symlink_to(outside)
    (folders / "unfinished").symlink_to(tmp_path / "empty")
    (folders / "inner").mkdir()
    (folders / "inner" / "theme.css").symlink_to(outside / "theme.css")
    assert [t["name"] for t in ThemeLibrary().themes()["themes"]] == ["default", "acme"]
    for name in ("..", "../outside", "linked", "inner", "a/b", "", "nope", None, 5, ["acme"]):
        assert ask(url + "themes/default", {"name": name})[0] == 400, name
    for name in ("..", "../outside", "linked", "unfinished", "inner", "acme", "default", "", None):
        assert ask(url + "themes/new", {"name": name})[0] == 400, name
    for name in ("linked", "inner", "%2e%2e", "..%2foutside"):
        for what in ("state", "config", "frame", "picture", "v/0/theme.css"):
            code, body = ask(f"{url}theme/{name}/{what}")
            assert code in (400, 404) and b"secret-css" not in body, (name, what)
        assert ask(f"{url}theme/{name}/save", {"css": "x", "version": ""})[0] == 400
    assert (outside / "theme.css").read_text() == "/* secret-css */"
    assert list((tmp_path / "empty").iterdir()) == [] and not paths.SETTINGS_FILE.exists()
    assert (folders / "acme" / "theme.css").read_text() == before


def test_a_theme_replaced_by_a_link_is_no_longer_served(folders, tmp_path):
    create_theme("acme")
    library = ThemeLibrary()
    library.editor("acme")
    (folders / "acme").rename(tmp_path / "elsewhere")
    (folders / "acme").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(ThemeError, match="link"):
        library.editor("acme")


@pytest.mark.parametrize("path", ["themes/new", "themes/default", "theme/acme/save", "theme/acme/undo"])
def test_other_websites_cannot_change_themes(url, path):
    create_theme("acme")
    request = urllib.request.Request(url + path, b'{"name": "acme"}', {"Origin": "https://evil.example"})
    with pytest.raises(urllib.error.HTTPError, match="403"):
        urllib.request.urlopen(request)
    assert not paths.SETTINGS_FILE.exists()


def test_theme_edit_command_opens_the_app_on_the_theme(tmp_path):
    env = os.environ | {"SHOWRUNNER_HOME": str(tmp_path), "SHOWRUNNER_THEME": ""}
    css = tmp_path / "themes" / "acme" / "theme.css"
    css.parent.mkdir(parents=True)
    css.write_text("")
    (tmp_path / "settings.json").write_text('{"theme": "acme"}')
    run = [sys.executable, "-m", "showrunner.cli", "theme", "edit"]
    app = subprocess.Popen([*run, "--no-open"], env=env, stdout=subprocess.PIPE, text=True,
                           cwd=Path(__file__).parents[2])
    try:
        line = app.stdout.readline()
        assert line.startswith("editing at http://127.0.0.1:") and "/#themes/acme " in line
        app.send_signal(signal.SIGINT)
        assert app.wait(10) == 0
    finally:
        app.kill()
        app.communicate()
    missing = subprocess.run([*run, "nope", "--no-open"], env=env, capture_output=True, text=True,
                             cwd=Path(__file__).parents[2])
    assert missing.returncode == 2 and "showrunner theme new nope" in missing.stderr
