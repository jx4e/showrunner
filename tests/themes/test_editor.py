import json
import urllib.error
import urllib.request

import pytest
from playwright.sync_api import expect, sync_playwright

from showrunner import cli, paths
from showrunner.app.server import serve_app
from showrunner.components.component import find_component
from showrunner.themes.editor import DEFAULTS, SAMPLES, read_variables, set_variable
from showrunner.themes.theme import create_theme


@pytest.fixture
def css(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "THEMES_DIR", tmp_path / "themes")
    return create_theme("acme")


@pytest.fixture
def url(css):
    with serve_app() as url:
        yield url


@pytest.fixture
def page(url):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url + "#themes/acme")
        expect(page.get_by_test_id("status")).to_have_text("Up to date")
        yield page
        browser.close()
    assert errors == []


def test_set_variable_changes_only_the_value():
    css = ("/* :root { --text: no; } */\r\n@media print { :root { --text: print; } }\r\n"
           ":root { --text: #fff ; /* ; */ --font: \"a;b}\", serif }\r\n.card { --text: card; }")
    assert read_variables(css) == {"--text": "#fff", "--font": '"a;b}", serif'}
    assert set_variable(css, "--text", "red") == css.replace("#fff", "red")
    assert set_variable(css, "--font", "serif") == css.replace('"a;b}", serif', "serif")


def test_set_variable_adds_what_is_missing():
    css = set_variable(":root { --text: red }", "--accent", "blue")
    assert read_variables(css) == {"--text": "red", "--accent": "blue"}
    css = set_variable('@import "x.css";', "--accent", "blue")
    assert css.startswith("@import") and read_variables(css) == {"--accent": "blue"}


@pytest.mark.parametrize("value", ["", "red; x: y", "red } body {", "/* red", '"open', "rgb(1", "a\nb"])
def test_set_variable_refuses_values_that_spill(value):
    with pytest.raises(ValueError):
        set_variable(":root { --text: red; }", "--text", value)


def test_starter_matches_defaults(css):
    starter = read_variables(css.read_text())
    assert "--font" in starter and starter.items() <= DEFAULTS.items()


def post(url, body, **headers):
    req = urllib.request.Request(url + "theme/acme/save", json.dumps(body).encode(), headers)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_only_the_page_itself_may_save(url, css):
    before = css.read_bytes()
    body = {"values": {"--text": "red"}, "version": ""}
    assert post(url, body) == 403
    assert post(url, body, Origin="https://evil.example") == 403
    assert post(url, body, Origin=url.rstrip("/"), Host="evil.example") == 403
    assert post(url, {"values": {"--other": "red"}, "version": ""}, Origin=url.rstrip("/")) == 400
    assert css.read_bytes() == before
    assert post(url, body, Origin=url.rstrip("/")) == 200
    assert read_variables(css.read_text())["--text"] == "red"


def test_files_outside_the_theme_are_not_served(url, css):
    (css.parent.parent / "secret.txt").write_text("x")
    other = create_theme("other")
    (other.parent / "logo.svg").write_text("x")
    (css.parent / "link.svg").symlink_to(other.parent / "logo.svg")
    for path in ("theme/acme/v/0/..%2fsecret.txt", "theme/acme/v/0/%2e%2e/secret.txt",
                 "theme/acme/v/0/link.svg", "theme/acme/v/0/../other/logo.svg",
                 "theme/..%2f/v/0/secret.txt", "theme/%2e%2e/frame", "theme/default/frame",
                 "theme/nope/picture", "secret.txt"):
        with pytest.raises(urllib.error.HTTPError, match="404"):
            urllib.request.urlopen(url + path)


def click_on(page, selector):
    """Click the middle of something in the (scaled) preview."""
    page.frame_locator("iframe").locator(selector).click(force=True)


def slider(page, name):
    return page.get_by_role("slider", name=name, exact=True)


def saved(page, css):
    expect(page.get_by_test_id("status")).to_have_text("Saved")
    return read_variables(css.read_text())


def test_css_is_hidden_until_advanced(page, css):
    expect(page.get_by_label("Theme CSS")).to_have_count(0)
    expect(page.get_by_text("theme.css")).to_have_count(0)
    page.get_by_role("button", name="Advanced").click()
    expect(page.get_by_label("Theme CSS")).to_have_value(css.read_text())


@pytest.mark.parametrize("selector,title", [
    ("#heading", "Heading"), ("#subtitle", "Subtitle"), ("#caption", "Caption"),
    ("#ring", "Highlight"), ("#pulse", "Click"), ("table", "Everything")])
def test_clicking_a_part_selects_it(page, selector, title):
    click_on(page, selector)
    expect(page.get_by_role("heading", level=2)).to_have_text(title)


def test_empty_card_area_selects_the_card(page):
    page.frame_locator("iframe").locator(".card").click(position={"x": 60, "y": 60}, force=True)
    expect(page.get_by_role("heading", level=2)).to_have_text("Title card")


def test_each_part_is_edited_on_its_own(page, css):
    frame = page.frame_locator("iframe")
    click_on(page, "#heading")
    slider(page, "Size").press("End")
    page.get_by_label("Text color", exact=True).fill("#ff0000")
    expect(frame.locator("h1")).to_have_css("font-size", "200px")
    expect(frame.locator("h1")).to_have_css("color", "rgb(255, 0, 0)")
    expect(frame.locator(".caption")).to_have_css("color", "rgb(255, 255, 255)")
    click_on(page, "#pulse")
    page.get_by_label("Color", exact=True).fill("#0000ff")
    expect(frame.locator(".__showrunner_ring")).to_have_css("border-top-color", "rgb(255, 61, 113)")
    page.wait_for_timeout(600)
    values = saved(page, css)
    assert values["--heading-size"] == "200px" and values["--heading-color"] == "#ff0000"
    assert values["--click-color"] == "#0000ff" and values["--accent"] == DEFAULTS["--accent"]


def test_background_controls(page, css):
    page.get_by_role("button", name="Title card").click()
    expect(page.get_by_role("radio", name="Gradient")).to_be_checked()
    page.get_by_label("Background second color").fill("#00ff00")
    page.wait_for_timeout(600)
    assert saved(page, css)["--card-background"] == "linear-gradient(135deg, #151a26, #00ff00)"
    page.get_by_role("button", name="Caption", exact=True).click()
    slider(page, "Opacity").press("Home")
    page.wait_for_timeout(600)
    assert saved(page, css)["--caption-background"] == "rgba(12, 15, 22, 0)"


def test_weight_and_alignment(page, css):
    click_on(page, "#heading")
    page.get_by_role("combobox", name="Weight").click()
    page.get_by_role("option", name="Light").click()
    page.get_by_role("button", name="Title card").click()
    page.get_by_role("radio", name="Left").click()
    expect(page.frame_locator("iframe").locator(".card")).to_have_css("text-align", "left")
    page.wait_for_timeout(600)
    values = saved(page, css)
    assert values["--heading-weight"] == "300" and values["--card-align"] == "left"


def test_font_by_name(page, css):
    page.get_by_label("Font", exact=True).fill("No Such Font")
    # in the panel: screen readers get a second, hidden copy a moment later
    expect(page.locator(".panel").get_by_text("isn't installed here")).to_be_visible()
    page.wait_for_timeout(600)
    assert saved(page, css)["--font"] == '"No Such Font", sans-serif'


def test_undo_steps_back(page, css):
    before = css.read_bytes()
    undo = page.get_by_role("button", name="Undo")
    expect(undo).to_be_disabled()
    click_on(page, "#caption")
    slider(page, "Corner rounding").press("Home")
    expect(undo).to_be_enabled()
    slider(page, "Size").press("End")
    page.wait_for_timeout(600)
    undo.click()
    caption = page.frame_locator("iframe").locator(".caption")
    expect(caption).to_have_css("font-size", "38px")
    expect(caption).to_have_css("border-top-left-radius", "0px")
    undo.click()
    expect(undo).to_be_disabled()
    assert css.read_bytes() == before
    expect(slider(page, "Corner rounding")).to_have_attribute("aria-valuenow", "12")


def test_advanced_css_is_live_and_simple_controls_say_when_it_wins(page, css):
    page.get_by_role("button", name="Advanced").click()
    page.get_by_label("Theme CSS").fill(".caption { border-radius: 3px; }")
    caption = page.frame_locator("iframe").locator(".caption")
    expect(caption).to_have_css("border-top-left-radius", "3px")
    assert css.read_text() == ".caption { border-radius: 3px; }"
    click_on(page, "#caption")
    expect(page.get_by_label("Theme CSS")).to_have_count(0)
    expect(slider(page, "Corner rounding")).to_be_disabled()
    expect(slider(page, "Size")).to_be_enabled()


def test_advanced_css_never_overwrites_an_outside_edit(css):
    with serve_app() as url:
        css.write_text("/* from my text editor */")
        req = urllib.request.Request(url + "theme/acme/save", json.dumps({"css": "x", "version": "old"}).encode(),
                                     {"Origin": url.rstrip("/")})
        with urllib.request.urlopen(req) as r:
            assert json.load(r)["conflict"] is True
    assert css.read_text() == "/* from my text editor */"


def test_page_follows_the_file_and_reports_missing_assets(page, css):
    click_on(page, "#heading")
    page.get_by_label("Sample text").fill("My heading")
    css.write_text(':root { --text: #123456; }\n.card { border-top: 9px solid red; }\n'
                   '.card::before { content: url("logo.svg"); }')
    frame = page.frame_locator("iframe")
    expect(frame.locator(".card")).to_have_css("border-top-width", "9px")
    expect(frame.locator("h1")).to_have_text("My heading")
    expect(page.get_by_label("Text color", exact=True)).to_have_value("#123456")
    expect(page.get_by_text("Not found in the theme's folder: logo.svg")).to_be_visible()
    (css.parent / "logo.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>')
    expect(page.get_by_text("Not found in the theme's folder")).to_have_count(0)


def test_default_theme_cannot_be_edited(capsys):
    assert cli.main(["theme", "edit", "default", "--no-open"]) == 2
    err = capsys.readouterr().err
    assert "built-in" in err and "Traceback" not in err


def test_preview_has_the_same_card_as_a_video(page):
    shown = page.frame_locator("iframe").locator(".card").evaluate("""card => {
        for (const x of card.children) x.removeAttribute('id');
        return card.outerHTML;
    }""")
    title = find_component("title")
    text = {name: SAMPLES[name] for name in title.settings}
    assert shown == title.fill(page, text).strip()
