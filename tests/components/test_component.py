import subprocess

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright

from showrunner.components import component
from showrunner.components.component import ComponentError, find_component
from showrunner.themes.theme import Theme
from showrunner.video.overlays import Slide, render_overlays

# What the planned slides need: a list, steps in order, and a drawing worked out from data.
STEPS = {
    "settings.toml": """
bars = { type = "a dict" }
items = { type = "a list", default = [] }
gap = { type = "number", default = 0.5 }
""",
    "component.html": """<div id="o" class="card steps">
  ${items.map((item, i) => html`
    <b style="left: ${i * 300}px; animation-delay: ${i * gap}s">${item}</b>`)}
  <svg viewBox="0 0 1920 1080">${Object.entries(bars).map(([name, value], i) => html`
    <rect x="${1000 + i * 200}" y="${1000 - value}" width="100" height="${value}">
      <title>${name}</title></rect>`)}
  </svg>
</div>
""",
    "component.css": """
@keyframes appear { from { opacity: 0 } }
.steps { background: #000; }
.steps b { position: absolute; top: 0; width: 100px; height: 100px; color: transparent;
           background: #0f0; animation: appear .01s both; }
.steps svg { position: absolute; inset: 0; fill: #f00; }
""",
}


@pytest.fixture
def steps(tmp_path, monkeypatch):
    """A component that isn't built in, made of nothing but its folder."""
    monkeypatch.setattr(component, "COMPONENTS_DIR", tmp_path / "components")
    folder = tmp_path / "components" / "steps"
    folder.mkdir(parents=True)
    for name, text in STEPS.items():
        (folder / name).write_text(text)
    return folder


@pytest.fixture
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


def draw(browser, work, *settings, theme=Theme()):
    work.mkdir()
    return render_overlays(browser, work, [Slide("steps", x, 0, 2) for x in settings], [], 9, theme)


def test_lists_steps_and_drawings_need_only_a_folder(steps, browser, tmp_path):
    [slide] = draw(browser, tmp_path / "work",
                   {"items": ["a", "b", "c"], "bars": {"x": 50, "y": 400}})
    assert slide.animated
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(slide.path), str(tmp_path / "%03d.png")],
                   check=True)
    shots = [Image.open(p).convert("RGB") for p in sorted(tmp_path.glob("*.png"))]

    def shown(shot):
        return [shot.getpixel((x, 50)) == (0, 255, 0) for x in (50, 350, 650)]

    assert [shown(shots[i]) for i in (5, 20, 31)] == [
        [True, False, False], [True, True, False], [True, True, True]]
    assert [shots[-1].getpixel((x, 700))[0] for x in (1050, 1250)] == [0, 255]  # the tall bar
    assert shots[-1].getpixel((1050, 975))[0] == 255


def test_theme_restyles_a_component(steps, browser, tmp_path):
    css = tmp_path / "theme.css"
    css.write_text(".steps { background: #00f; }")
    plain, themed = (draw(browser, tmp_path / name, {"bars": {}}, theme=theme)[0]
                     for name, theme in (("a", Theme()), ("b", Theme("acme", css))))
    assert Image.open(plain.path).convert("RGB").getpixel((5, 5)) == (0, 0, 0)
    assert Image.open(themed.path).convert("RGB").getpixel((5, 5)) == (0, 0, 255)


def test_values_are_escaped_wherever_they_go(steps, browser):
    nasty = """</b><script>x</script>" onclick='y' ${1 + 1} `&amp;"""
    (steps / "component.html").write_text(
        """<p title="${items[0]}">${items.map((x) => html`<b>${x}</b>`)}</p>"""
        """<i>\\n ${0}${false}${null}</i>""")
    page = browser.new_page()
    page.set_content(find_component("steps").fill(page, {"items": [nasty], "bars": {}}))
    assert page.locator("p").get_attribute("title") == nasty
    assert page.locator("b").evaluate("b => [b.textContent, b.children.length]") == [nasty, 0]
    assert page.locator("script, [onclick]").count() == 0
    assert page.locator("i").text_content() == "\\n 0"  # the rest of the HTML is left as written


def test_dicts_keep_their_order(steps, browser):
    """A chart's bars are drawn in this order, and JavaScript would put years first, sorted."""
    (steps / "component.html").write_text(
        "${Object.entries(bars).map(([k, v]) => `${k}=${v} `)}"
        "${items.map((x) => `${x.name}: ${Object.keys(x.by)}`)}")
    filled = find_component("steps").fill(browser.new_page(), {
        "bars": {"b": 0, 2024: 1, "2023": 2, "a": 3},
        "items": [{"name": "nested", "by": {"2": 0, "1": 0}}]})
    assert filled == "b=0 2024=1 2023=2 a=3 nested: 2,1"


def test_title_has_no_space_between_its_tags(browser):
    """It would show in a theme that takes the card out of its flex layout."""
    title, page = find_component("title"), browser.new_page()
    assert [title.fill(page, x).strip() for x in ({"heading": "A"}, {"heading": "A", "subtitle": "B"})
            ] == ['<div id="o" class="card"><h1>A</h1></div>',
                  '<div id="o" class="card"><h1>A</h1><p>B</p></div>']


def test_mistake_in_the_html_names_the_file(steps, browser):
    (steps / "component.html").write_text("<p>${itmes}</p>")
    with pytest.raises(ComponentError, match=r"steps/component.html.*itmes is not defined"):
        find_component("steps").fill(browser.new_page(), {"bars": {}})


def test_unknown_component_lists_the_choices():
    for name in ("titel", "../title", "__pycache__"):
        with pytest.raises(ComponentError, match="choose from: bullets, chart, compare, "
                                                 "diagram, image, number, title"):
            find_component(name)


@pytest.mark.parametrize("given,message", [
    ({"heading": "x", "subtile": "y"}, "no setting 'subtile'; choose from: heading, subtitle"),
    ({"subtitle": "y"}, "needs heading; its settings are: heading, subtitle"),
    ({"heading": 5}, "heading must be text, got 5"),
    ({"heading": None}, "heading must be text, got None"),
])
def test_title_settings_are_checked(given, message):
    with pytest.raises(ComponentError, match=message):
        find_component("title").check(given)


@pytest.mark.parametrize("wrong", [
    {"gap": True}, {"gap": "1"}, {"gap": float("nan")}, {"items": "abc"}, {"items": [object()]},
    {"bars": [1]}])
def test_other_types_are_checked(steps, wrong):
    with pytest.raises(ComponentError, match=f"{[*wrong][0]} must be"):
        find_component("steps").check({"bars": {}, **wrong})


@pytest.mark.parametrize("items", ["Pick clients", ["a", 1], [["a"]], [{"a": "b"}]])
def test_a_list_of_texts_holds_only_text(items):
    with pytest.raises(ComponentError, match="items must be a list of texts, got"):
        find_component("bullets").check({"items": items})


@pytest.mark.parametrize("marked,message", [("data-fits", "slide 1 .*'steps'.* doesn't fit"),
                                            ("", None)])
def test_marked_text_must_fit_inside_the_padding(steps, browser, tmp_path, marked, message):
    """Measured once it has all appeared, so a thing that flies in from outside is fine."""
    (steps / "component.html").write_text(
        f"""<div id="o" class="card"><p {marked} style="position: absolute; left: 1600px;
        white-space: nowrap; animation: fly 1s both">${{items[0]}}</p></div>""")
    (steps / "component.css").write_text("@keyframes fly { from { translate: 9000px } }")
    draw(browser, tmp_path / "fits", {"items": ["short"], "bars": {}})
    if message:
        with pytest.raises(ComponentError, match=message):
            draw(browser, tmp_path / "long", {"items": ["long " * 20], "bars": {}})
    else:
        draw(browser, tmp_path / "long", {"items": ["long " * 20], "bars": {}})


def test_settings_are_kept_as_plain_data(steps):
    """So that a video rebuilt from the kept recording gets exactly what the first one did."""
    bars = {2024: 1}
    checked = find_component("steps").check({"bars": bars, "items": ("a", "b")})
    bars[2025] = 2
    assert checked == {"bars": {"2024": 1}, "items": ["a", "b"]}
