import base64
import json
import urllib.error
import urllib.request

import pytest
from playwright.sync_api import expect, sync_playwright

from showrunner import cli, paths
from showrunner.app.server import serve_app
from showrunner.components.component import find_component
from showrunner.themes.editor import (DEFAULTS, MAX_UPLOAD, SAMPLES, Editor, add_font_rule,
                                     read_fonts, read_variables, set_variable)
from showrunner.themes.theme import create_theme, find_theme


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
    ("#ring", "Highlight"), ("#pulse", "Click"), (".callout", "Callout"),
    (".marker", "Step number"), (".spotlight", "Spotlight"), ("table", "Everything")])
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
    expect(frame.locator(".ring")).to_have_css("border-top-color", "rgb(255, 61, 113)")
    page.wait_for_timeout(600)
    values = saved(page, css)
    assert values["--heading-size"] == "200px" and values["--heading-color"] == "#ff0000"
    assert values["--click-color"] == "#0000ff" and values["--accent"] == DEFAULTS["--accent"]


def test_click_keeps_pulsing_in_the_preview(page):
    pulse = page.frame_locator("iframe").locator(".pulse")
    state = "e => e.getAnimations()[0].playState"
    for wanted in ("finished", "running", "finished", "running"):
        for _ in range(300):
            if pulse.evaluate(state) == wanted:
                break
            page.wait_for_timeout(10)
        assert pulse.evaluate(state) == wanted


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


FIGTREE = {weight: (paths.UI_DIR / "assets" / f"figtree-latin-{weight}-normal.woff2").read_bytes()
           for weight in (400, 700)}
LOGO = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
        b'<rect width="200" height="100" fill="#00ff00"/>'
        b'<script>document.documentElement.id = "ran"</script></svg>')
FONT_FILES = [{"name": f"Acme-{style}.woff2", "mimeType": "font/woff2", "buffer": FIGTREE[weight]}
              for style, weight in (("Regular", 400), ("Bold", 700))]


def pick(page, label, files):
    """Choose files as the picker behind a control would."""
    page.locator(".control").filter(has=page.get_by_text(label, exact=True)).locator(
        "input[type=file]").set_input_files(files)


def svg(name="logo.svg", data=LOGO):
    return {"name": name, "mimeType": "image/svg+xml", "buffer": data}


def sent(name, data):
    return {"name": name, "data": base64.b64encode(data).decode()}


def test_font_rules_go_where_they_work():
    css = '@import "x.css";\n/* :root {} */\n:root { --text: red; }\n'
    one = add_font_rule(css, '@font-face { font-family: "A"; }')
    assert one == css.replace(":root { -", '@font-face { font-family: "A"; }\n\n:root { -')
    two = add_font_rule(one, "@font-face { font-family: B }")
    assert two == one.replace('"A"; }\n', '"A"; }\n@font-face { font-family: B }\n')
    assert add_font_rule(two, "@font-face { font-family: B }") == two
    assert read_fonts(two + "/* @font-face { font-family: C } */") == ["A", "B"]
    assert add_font_rule("", "@font-face {}") == "@font-face {}\n"


@pytest.mark.parametrize("selector", ["html:root", "html, :root", "html,\n:root", "html /* x */ :root"])
def test_a_font_rule_goes_above_the_whole_selector(selector):
    before, root = '@import "x.css";\n/* mine */\n.card { top: 0 }\n', f"{selector} {{ --text: red }}"
    assert add_font_rule(before + root, "@font-face {}") == f"{before}@font-face {{}}\n\n{root}"
    assert add_font_rule(root, "@font-face {}") == f"@font-face {{}}\n\n{root}"


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_adding_an_earlier_font_file_again_uses_it(css, newline):
    css.write_bytes(f":root {{{newline}  --text: red;{newline}}}{newline}".encode())
    editor = Editor(find_theme("acme"))
    add = lambda weight: editor.upload("--font", [sent("Acme.woff2", FIGTREE[weight])])["css"]
    first, second = add(400), add(700)
    assert second.index('"Acme.woff2"') < second.index('"Acme-2.woff2"')
    again = add(400)
    assert again.index('"Acme-2.woff2"') < again.index('"Acme.woff2"')  # the last one wins
    assert again.count("@font-face") == 2 and len(again) == len(second)
    assert add(400) == again
    assert add(700) == second
    assert editor.undo()["css"] == again


def test_add_font_files(page, css):
    before = css.read_text()
    frame = page.frame_locator("iframe")
    pick(page, "Font", FONT_FILES)
    expect(page.get_by_label("Font", exact=True)).to_have_value("Acme")
    values = saved(page, css)
    assert values["--font"] == '"Acme", sans-serif'
    assert read_fonts(css.read_text()) == ["Acme"]
    assert [(css.parent / f"Acme-{x}.woff2").read_bytes() for x in ("Regular", "Bold")] == [*FIGTREE.values()]
    # the heading uses the bold file and the subtitle the regular one
    page.wait_for_function("""() => [...document.querySelector('iframe').contentDocument.fonts]
        .filter((f) => f.status === 'loaded').map((f) => f.weight).sort().join() === '400,700'""")
    expect(page.locator(".panel").get_by_text("isn't installed here")).to_have_count(0)

    click_on(page, "#caption")  # and now it is in the list for one part
    assert page.locator("#fonts option").first.get_attribute("value") == "Acme"
    page.get_by_role("button", name="Undo").click()
    expect(page.get_by_role("button", name="Undo")).to_be_disabled()  # one step for it all
    assert css.read_text() == before
    pick(page, "Font", FONT_FILES[:1])
    expect(frame.locator(".caption")).to_have_css("font-family", "Acme, sans-serif")
    values = saved(page, css)
    assert values["--caption-font"] == '"Acme", sans-serif' and values["--font"] == DEFAULTS["--font"]
    assert len(list(css.parent.glob("*.woff2"))) == 2  # the same file isn't kept twice


def test_a_font_that_cannot_be_used_says_so(page, css):
    before = css.read_bytes()
    damaged = FIGTREE[400][:300] + bytes(len(FIGTREE[400]) - 300)  # only a browser can tell
    pick(page, "Font", {"name": "Acme.woff2", "mimeType": "", "buffer": damaged})
    problem = page.locator(".panel").get_by_text("Acme.woff2 can't be used: it is damaged")
    expect(problem).to_be_visible()
    page.wait_for_timeout(1200)
    expect(problem).to_be_visible()  # not swept away by following the file
    assert css.read_bytes() == before and len(list(css.parent.iterdir())) == 1
    pick(page, "Font", FONT_FILES[:1])
    expect(problem).to_have_count(0)
    (css.parent / "Acme-Regular.woff2").write_bytes(damaged)  # by hand, later
    expect(page.locator(".panel").get_by_text("recording will fail")).to_be_visible()


def test_the_server_says_why_files_are_refused(page, css, monkeypatch):
    monkeypatch.setattr("showrunner.themes.editor.read_font", lambda name, data: int("no such font"))
    pick(page, "Font", FONT_FILES)
    expect(page.locator(".panel").get_by_text("no such font")).to_be_visible()
    page.wait_for_timeout(1200)
    expect(page.locator(".panel").get_by_text("no such font")).to_be_visible()


def test_add_move_and_remove_a_logo(page, css):
    frame, before = page.frame_locator("iframe"), css.read_text()
    look = lambda: frame.locator(".card").evaluate("""card => {
        const s = getComputedStyle(card, '::before');
        return [s.content, s.position, s.height, s.backgroundPosition, s.backgroundImage.split('/').pop()];
    }""")
    page.get_by_role("button", name="Title card").click()
    expect(page.get_by_text("Logo height")).to_have_count(0)
    assert look()[0] == "none"
    pick(page, "Logo", svg())
    expect(slider(page, "Logo height")).to_have_attribute("aria-valuenow", "120")
    assert look() == ['""', "static", "120px", "50% 50%", 'logo.svg")']
    expect(page.locator(".panel").get_by_text("logo.svg")).to_be_visible()
    assert css.read_text() == set_variable(before, "--logo", 'url("logo.svg")')

    slider(page, "Logo height").press("End")
    page.get_by_role("combobox", name="Logo position").click()
    page.get_by_role("option", name="Top right").click()
    page.wait_for_timeout(600)
    values = saved(page, css)
    assert values["--logo-size"] == "400px" and values["--logo-position"] == "top right"
    assert look()[1:4] == ["absolute", "400px", "100% 0%"]

    page.get_by_role("button", name="Remove Logo").click()
    expect(page.get_by_text("Logo height")).to_have_count(0)
    page.wait_for_timeout(600)
    assert saved(page, css)["--logo"] == "none" and look()[0] == "none"
    page.get_by_role("button", name="Undo").click()
    expect(slider(page, "Logo height")).to_be_visible()
    assert look()[4] == 'logo.svg")'


def test_a_logo_drawn_by_hand_is_left_to_advanced(page, css):
    css.with_name("mine.svg").write_bytes(LOGO)
    css.write_text('.card::before { content: url("mine.svg"); }')
    card = page.frame_locator("iframe").locator(".card")
    page.get_by_role("button", name="Title card").click()
    expect(page.get_by_text("Set by a rule in Advanced")).to_have_count(1)
    expect(page.get_by_role("button", name="Add a logo")).to_be_disabled()
    style = card.evaluate("""card => { const s = getComputedStyle(card, '::before');
        return [s.position, s.marginBottom, s.backgroundImage, s.flexShrink]; }""")
    assert style == ["static", "0px", "none", "1"]


def test_a_logo_named_by_hand_may_have_a_percent_sign(page, css):
    css.with_name("50% mark.svg").write_bytes(LOGO)
    css.write_text(':root { --logo: url("50% mark.svg"); }')
    page.get_by_role("button", name="Title card").click()
    expect(page.locator(".panel").get_by_text("50% mark.svg")).to_be_visible()


def test_uploads_keep_the_rest_of_the_file(css):
    css.write_bytes(b"/* mine */\r\n:root {\r\n  --text: red;\r\n}\r\n.card { top: 0 }")
    editor = Editor(find_theme("acme"))
    state = editor.upload("--heading-font", [sent("Acme.woff2", FIGTREE[400])])
    assert state["fonts"] == ["Acme"]
    assert css.read_bytes().replace(b"\r\n", b"\n") == (
        b'/* mine */\n@font-face {\n  font-family: "Acme"; font-weight: 400; font-style: normal;\n'
        b'  src: url("Acme.woff2");\n}\n\n:root {\n  --heading-font: "Acme", sans-serif;\n  --text: red;\n}\n'
        b".card { top: 0 }")
    editor.upload("--logo", [sent("a.svg", LOGO)])  # straight after, but a step of its own
    editor.undo()
    assert read_variables(css.read_text())["--heading-font"] and "--logo" not in css.read_text()


@pytest.mark.parametrize("name,files", [
    ("--logo", [("a.svg", b"<html/>")]), ("--logo", []), ("--logo", [("a.svg", LOGO), ("b.svg", LOGO)]),
    ("--font", []), ("--font", [("a.woff2", FIGTREE[400]), ("b.woff2", b"nope")]), ("--text", [("a.svg", LOGO)]),
    ("--x-font", [("a.woff2", FIGTREE[400])])])
def test_refused_uploads_change_nothing(css, name, files):
    before = css.read_bytes()
    with pytest.raises(ValueError):
        Editor(find_theme("acme")).upload(name, [sent(*f) for f in files])
    assert css.read_bytes() == before and len(list(css.parent.iterdir())) == 1


def upload(url, body, **headers):
    request = urllib.request.Request(url + "theme/acme/upload", body, headers)
    try:
        with urllib.request.urlopen(request) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_uploads_are_checked_by_the_server(url, css):
    body = json.dumps({"name": "--logo", "files": [sent("a.svg", LOGO)]}).encode()
    origin = url.rstrip("/")
    assert upload(url, body)[0] == 403
    assert upload(url, body, Origin="https://evil.example")[0] == 403
    assert upload(url, body, Origin=origin, Host="evil.example")[0] == 403
    status, answer = upload(url, b"x" * (MAX_UPLOAD * 4 // 3 + 200_000), Origin=origin)
    assert status == 400 and "too big" in answer
    for bad in ({"name": "--logo"}, {"name": "--logo", "files": [{"name": "a.svg", "data": "!"}]},
                {"name": "--logo", "files": [{"name": 5, "data": ""}]}, {"name": [], "files": []}):
        assert upload(url, json.dumps(bad).encode(), Origin=origin)[0] == 400, bad
    assert len(list(css.parent.iterdir())) == 1
    assert upload(url, body, Origin=origin)[0] == 200
    assert (css.parent / "a.svg").read_bytes() == LOGO


def test_too_big_is_said_before_sending(page):
    pick(page, "Font", [{"name": "a.woff2", "mimeType": "", "buffer": bytes(MAX_UPLOAD + 1)}])
    expect(page.locator(".panel").get_by_text("Too big: the most is 15 MB.")).to_be_visible()


def test_an_svg_opened_by_itself_runs_no_scripts(page, url, css):
    css.with_name("logo.svg").write_bytes(LOGO)
    page.goto(css.with_name("logo.svg").as_uri())
    assert page.evaluate("document.documentElement.id") == "ran"
    page.goto(url + "theme/acme/v/0/logo.svg")
    assert page.evaluate("[document.documentElement.id, origin]") == ["", "null"]
