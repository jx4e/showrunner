"""The edit page, in a browser: every control, and whether its preview is what gets rendered."""
import io
import json
import re
import subprocess
import sys

import pytest
from PIL import Image, ImageChops
from playwright.sync_api import expect, sync_playwright

from showrunner import paths
from showrunner.app.server import serve_app
from showrunner.recording import saved
from showrunner.recording.saved import Line
from showrunner.themes.theme import create_theme
from showrunner.video.callouts import Callout, Element, Steps
from showrunner.video.marks import Spotlight

FPS = 30
ZERO = 0.51  # as in conftest.py
VOICE = ("test-voice", "test-model")


@pytest.fixture
def url(home):
    with serve_app() as url:
        yield url


@pytest.fixture
def file(home):
    return paths.DEMOS_DIR / "shown.edits.json"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required",
                                          "--disable-audio-output"])
        yield browser
        browser.close()


@pytest.fixture
def context(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    errors = []
    context.on("weberror", lambda e: errors.append(str(e.error)))
    yield context
    context.close()
    assert errors == []


@pytest.fixture
def page(context, url, keep):
    keep()
    page = context.new_page()
    open_editor(page, url)
    return page


def open_editor(page, url, kind="dry"):
    page.goto(f"{url}#videos/shown/edit/{kind}")
    ready(page)


def ready(page):
    page.locator(".playback[data-ready=true]").wait_for()


def item(page, name):
    return page.get_by_role("region", name="Timeline").get_by_role(
        "button", name=re.compile(f"^{name}"))


def press(page, name):
    page.get_by_role("button", name=name, exact=True).click()


def is_saved(page):
    expect(page.get_by_test_id("status")).to_have_text("Saved")


def read(file):
    return json.loads(file.read_text())


def go(page, at):
    """Show a moment of the recording, as dragging the timeline does."""
    page.evaluate("""at => {
        const ruler = document.querySelector('.ruler'), box = ruler.getBoundingClientRect();
        ruler.setPointerCapture = () => {};
        ruler.dispatchEvent(new PointerEvent('pointerdown', {
            clientX: box.left + box.width * at / +ruler.getAttribute('aria-valuemax'),
            bubbles: true, buttons: 1}));
    }""", at)
    ready(page)


# ---- What can be changed

def test_the_videos_page_leads_to_it_and_says_when_it_cannot(context, url, keep):
    out_dir = keep()
    for name in ("shown.dry.mp4", "shown.mp4"):
        (out_dir / name).write_bytes((out_dir / "recording.dry" / saved.RAW).read_bytes())
    page = context.new_page()
    page.goto(url + "#videos/shown")
    page.get_by_text("This video can't be edited").wait_for()
    page.get_by_text("Its recording wasn't kept").wait_for()
    page.get_by_text("Dry run", exact=True).last.click()
    page.get_by_role("link", name="Edit").click()
    expect(page).to_have_url(re.compile("#videos/shown/edit/dry$"))
    ready(page)
    page.goto(url + "#videos/shown/edit/real")
    page.get_by_role("heading", name="shown can't be edited").wait_for()


def test_slide_text(page, file):
    item(page, "Slide at 0:11.0").click()
    page.get_by_label("Item 2").fill("Second")
    page.get_by_label("Heading").fill("Things")
    is_saved(page)
    assert read(file)["slides"] == {"c/slide1": {"component": "bullets", "settings": {
        "items": ["One", "Second"], "heading": "Things"}}}
    frame = next(f for f in page.frames if f.url.endswith("/bullets"))
    expect(frame.locator("li").nth(1)).to_have_text("Second")
    press(page, "Reset heading")
    press(page, "Reset items")
    expect(page.get_by_label("Item 2")).to_have_value("Two")
    is_saved(page)
    assert not file.exists()


def test_text_that_does_not_fit_is_said_before_rendering(page):
    item(page, "Slide at 0:11.0").click()
    page.get_by_label("Item 1").fill("Far too long for any slide " * 60)
    page.get_by_text("The video can't be made like this: its text doesn't fit").wait_for()
    page.get_by_label("Item 1").fill("Short")
    expect(page.get_by_text("The video can't be made like this")).to_have_count(0)


def test_caption_wording(page, file):
    item(page, "Caption at 0:02.5").click()
    page.get_by_label("Words on screen").fill("Alpha <b>first</b>")
    is_saved(page)
    assert read(file) == {"captions": {"a": "Alpha <b>first</b>"}}
    page.get_by_text("The voice still says: Alpha is the first line of all.").wait_for()
    expect(page.frame_locator(".playback iframe").nth(0).locator("body")).to_be_attached()
    shown = [f.locator("body").inner_text() for f in page.frames if f.url.endswith("/-")]
    assert "Alpha <b>first</b>" in shown
    press(page, "Use what is said")
    is_saved(page)
    assert not file.exists()


def test_zoom_amount_and_place(page, file):
    item(page, "Zoom at 0:04.0").click()
    amount = page.get_by_role("slider", name="Amount")
    amount.focus()
    for _ in range(5):
        amount.press("ArrowRight")
    picker = page.get_by_test_id("picker")
    box = picker.bounding_box()
    picker.click(position={"x": box["width"] * 0.7, "y": box["height"] * 0.6})
    is_saved(page)
    zoom = read(file)["zooms"]["a/zoom1"]
    assert zoom["scale"] == 2.5
    assert zoom["x"] == pytest.approx(1920 * 0.7, abs=12)
    assert zoom["y"] == pytest.approx(1080 * 0.6, abs=12)
    press(page, "Remove this zoom")
    page.get_by_text("This zoom is removed.").wait_for()
    assert read(file) == {"zooms": {"a/zoom1": {"remove": True}}}
    press(page, "Bring it back")
    page.get_by_role("slider", name="Amount").wait_for()
    assert not file.exists()


def test_adding_a_zoom_and_changing_it(page, file):
    go(page, 9.5)
    press(page, "Add a zoom")
    amount = page.get_by_role("slider", name="Amount")
    amount.press("ArrowRight")
    amount.press("ArrowRight")
    is_saved(page)
    [zoom] = read(file)["add_zooms"]
    assert zoom["line"] == "b" and zoom["scale"] == 2.2
    assert zoom["offset"] == pytest.approx(0.5, abs=0.05)
    press(page, "Remove this zoom")
    page.get_by_text("Whole video").wait_for()
    assert not file.exists()


def test_cuts(page, file):
    item(page, "Quiet wait at 0:05.0").click()
    press(page, "Cut this wait")
    start = page.get_by_label("From")
    start.wait_for()
    assert read(file) == {"cuts": [{"from": 5.5, "to": 8.5}]}
    expect(page.locator(".time")).to_contain_text("of 0:11.1")
    start.fill("6")
    start.press("Tab")
    expect(page.locator(".time")).to_contain_text("of 0:11.6")
    assert read(file) == {"cuts": [{"from": 6, "to": 8.5}]}
    start = page.get_by_label("From")
    start.fill("3")  # a is still being said
    start.press("Tab")
    page.get_by_text("chop through the narration").wait_for()
    assert read(file) == {"cuts": [{"from": 6, "to": 8.5}]}
    press(page, "Remove this cut")
    page.get_by_text("Whole video").wait_for()
    assert not file.exists()


@pytest.mark.parametrize("at,cut", [
    (6.0, (6, 7)), (8.4, (8.4, 9)),  # only up to the next line
    (10.9, (10.9, 11)), (3.5, (2.5, 5)), (2.51, (2.5, 5)), (4.99, (4.99, 5.99)),
    (13.8, (13.8, 14.09))])
def test_a_cut_can_be_added_anywhere(page, file, at, cut):
    go(page, at)
    press(page, "Add a cut")
    page.get_by_label("From").wait_for()
    [added] = read(file)["cuts"]
    assert (added["from"], added["to"]) == pytest.approx(cut, abs=0.03)


def test_theme(page, file, url):
    create_theme("acme")
    page.reload()
    ready(page)
    page.get_by_role("combobox", name="Theme").click()
    page.get_by_role("option", name="acme").click()
    is_saved(page)
    assert read(file) == {"theme": "acme"}
    page.wait_for_function("() => [...document.querySelectorAll('iframe')]"
                           ".some(f => f.src.includes('/overlay/acme/'))")
    page.get_by_role("combobox", name="Theme").click()
    page.get_by_role("option", name="default (as recorded)").click()
    page.wait_for_function("() => ![...document.querySelectorAll('iframe')]"
                           ".some(f => f.src.includes('/acme/'))")
    assert not file.exists()


def test_says_that_callouts_are_not_in_the_preview(context, url, keep):
    keep(callouts=[Callout("One", 700, 400, 300, 200, ZERO + 5, ZERO + 7)])
    page = context.new_page()
    open_editor(page, url)
    page.get_by_text("A callout isn't in the preview").wait_for()


# ---- What is said

LONG = "one two three four five six seven eight nine ten"  # 48 characters, which take 3.85 s


@pytest.fixture
def real(context, url, keep, voice):
    """The editor of a real recording, in which every sound that is played is noted."""
    keep(dry_run=False, voice=VOICE)
    page = context.new_page()
    page.add_init_script("""
        window.played = [];
        const play = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = function () {
            if (!this.src.includes('/raw')) played.push(new URL(this.src).pathname);
            return play.call(this); };""")
    open_editor(page, url, "real")
    return page


def dialog(page):
    return page.get_by_role("alertdialog")


def test_a_line_is_reworded_heard_and_rendered_with_its_cost_first(real, file, voice):
    voice.tell(seconds={"Alpha.": 1.6, "Beta comes second.": 1.8}, left=9_932)
    item(real, "Line at 0:02.5").click()
    words = real.get_by_label("Words to say")
    words.fill("Alpha.")
    is_saved(real)
    assert read(file) == {"narration": {"a": "Alpha."}}
    length = real.get_by_test_id("length")
    expect(length).to_have_text("About 1.0 s, estimated from the words. It was 2.5 s.")
    real.get_by_text("They take 6 characters").wait_for()
    real.get_by_text("New narration isn't generated yet").wait_for()
    expect(item(real, "Caption at 0:02.5: Alpha[.]")).to_be_visible()

    press(real, "Generate and listen")
    expect(dialog(real)).to_contain_text("Spend ElevenLabs credits on 6 characters?")
    expect(dialog(real)).to_contain_text("Rendering will need 18 more")
    expect(dialog(real)).to_contain_text("You have 9,932 characters left.")
    press(real, "Cancel")
    press(real, "Render")
    expect(dialog(real)).to_contain_text("on 24 characters?")
    expect(dialog(real)).to_contain_text("New words: a 6. Spoken again")
    press(real, "Cancel")
    assert voice.said == ["(credits)"] * 2 and real.evaluate("played") == []
    assert real.get_by_role("progressbar").count() == 0

    press(real, "Generate and listen")
    press(real, "Generate 6 characters")
    real.wait_for_function("() => played.length")
    assert real.evaluate("played")[0].startswith("/voice/") and voice.said[-1] == "Alpha."
    expect(length).to_have_text("1.6 s. It was 2.5 s.")
    expect(real.get_by_role("button", name="Listen", exact=True)).to_be_visible(timeout=10_000)
    press(real, "Listen")
    press(real, "Stop")
    assert voice.said.count("Alpha.") == 1

    press(real, "Render")
    press(real, "Generate 18 characters")
    real.get_by_text("The video is ready").wait_for(timeout=90_000)
    assert voice.said == [*["(credits)"] * 3, "Alpha.", "(credits)", "Beta comes second."]
    press(real, "Render")  # all is paid for, so there is nothing to ask
    real.get_by_role("progressbar").wait_for()
    press(real, "Use the recorded words")
    is_saved(real)
    assert not file.exists() and len(voice.said) == 6


def test_the_balance_and_errors_are_in_plain_words_and_block_nothing(real, voice):
    voice.tell(fails={"(credits)": "network", "Alpha.": [401, {"detail": {
        "status": "quota_exceeded", "message": "You have 3 credits remaining."}}]})
    item(real, "Line at 0:02.5").click()
    real.get_by_label("Words to say").fill("Alpha.")
    press(real, "Generate and listen")
    expect(dialog(real)).to_contain_text("can't be shown. ElevenLabs couldn't be reached")
    press(real, "Generate 6 characters")
    real.get_by_text("You have 3 credits remaining").wait_for()
    expect(real.get_by_role("button", name="Generate and listen")).to_be_enabled()
    voice.tell(left=3)
    press(real, "Generate and listen")
    expect(dialog(real)).to_contain_text("You have 3 characters left. That may not be enough.")
    for text in (real.content(), real.url):
        assert voice.KEY not in text


def test_typing_is_saved_while_a_line_is_generated(real, file):
    item(real, "Line at 0:02.5").click()
    real.get_by_label("Words to say").fill("Alpha.")
    is_saved(real)
    waiting = []
    real.route("**/speak", lambda route: waiting.append(route))
    press(real, "Generate and listen")
    press(real, "Generate 6 characters")
    expect(real.get_by_role("button", name="Generating")).to_be_disabled()
    real.get_by_label("Words to say").fill("Alpha is it.")
    is_saved(real)
    assert read(file) == {"narration": {"a": "Alpha is it."}}
    waiting[0].continue_()
    expect(real.get_by_role("button", name="Generate and listen")).to_be_enabled()
    assert real.evaluate("played") == []  # those aren't the words any more


def test_says_what_the_video_does_and_when_to_record_again(real, file):
    item(real, "Line at 0:11.0").click()
    real.get_by_label("Words to say").fill("Gamma.")
    real.get_by_text("of the pause it leaves are taken out").wait_for()
    expect(real.locator(".timeline .pause")).to_have_count(1)
    real.get_by_label("Words to say").fill(LONG)
    real.get_by_text("The slide stays for").wait_for()
    item(real, "Line at 0:09.0").click()
    real.get_by_label("Words to say").fill(LONG)
    real.get_by_text("It would be better to record this again").wait_for()
    expect(real.locator(".timeline .hold")).to_have_count(2)


def test_a_dry_run_has_nothing_to_listen_to_or_pay_for(page, voice):
    item(page, "Line at 0:02.5").click()
    page.get_by_label("Words to say").fill("Alpha.")
    is_saved(page)
    page.get_by_text("A dry run has no sound and never spends credits").wait_for()
    assert page.get_by_role("button", name=re.compile("[Ll]isten")).count() == 0
    press(page, "Render")
    page.get_by_role("progressbar").wait_for()
    assert dialog(page).count() == 0 and voice.said == []


def test_plays_a_held_picture_while_the_line_goes_on(real, file):
    file.write_text(json.dumps({"narration": {"b": LONG}}))
    expect(real.locator(".timeline .hold")).to_have_count(1)
    real.evaluate("""() => { window.seen = []; const watch = () => {
        const text = document.querySelector('.transport').innerText;
        seen.push([performance.now(), +document.querySelector('.ruler')
            .getAttribute('aria-valuenow'), text.includes('held here'),
            document.querySelector('.playback video').currentTime]);
        requestAnimationFrame(watch); }; watch(); }""")
    go(real, 10.3)
    press(real, "Play")
    real.wait_for_function("() => seen.at(-1)[1] > 11.4", timeout=20_000)
    press(real, "Pause")
    held = [x for x in real.evaluate("seen") if x[2]]
    assert (held[-1][0] - held[0][0]) / 1000 == pytest.approx(2.1, abs=0.3)
    assert len({x[3] for x in held[3:]}) == 1  # the same frame all along
    assert not [x for x in real.evaluate("played") if x.endswith("/1")]  # not the old words


def test_lines_that_share_a_file_are_all_heard(context, url, file, keep, voice):
    """The same words between the same words are only generated once."""
    texts = [("a", 2.5), ("b", 4.5), ("c", 6.5), ("d", 8.5)]
    keep(dry_run=False, voice=VOICE, slides=[], zooms=[], marks=[],
         lines=[Line(key, "As it was.", ZERO + at, 1.5) for key, at in texts])
    voice.tell(seconds={"Go on.": 1.5})
    file.write_text(json.dumps({"narration": {key: "Go on." for key, _ in texts}}))
    subprocess.run([sys.executable, "-m", "showrunner.cli", "render", "shown", "--generate", "99"],
                   check=True)
    page = context.new_page()
    page.add_init_script("""
        window.made = [];
        window.Audio = class extends Audio {
            constructor(url) { super(url); made.push(this); } };""")
    open_editor(page, url, "real")
    b, c = page.evaluate("""async () => (await (await fetch('/edit/shown/real/state')).json())
                            .plan.sounds.slice(1, 3)""")
    assert b["url"] == c["url"]
    go(page, b["start"] + 0.1)
    press(page, "Play")
    page.wait_for_function("""end => made.some(x => !x.paused && x.currentTime > 0.5)
        && +document.querySelector('.ruler').getAttribute('aria-valuenow') < end""",
                           arg=b["end"], timeout=5_000)


def test_says_that_spotlights_and_steps_are_not_in_the_preview(context, url, keep):
    at = (ZERO + 5, ZERO + 7)
    keep(spotlights=[Spotlight(700, 400, 300, 200, *at)] * 2,
         steps=[Steps([Element(0, 0, 10, 10)] * 2, *at)])
    page = context.new_page()
    open_editor(page, url)
    page.get_by_text("2 spotlights and a set of steps aren't in the preview").wait_for()
    keep(callouts=[Callout("One", 700, 400, 300, 200, *at)],
         spotlights=[Spotlight(700, 400, 300, 200, *at)],
         steps=[Steps([Element(0, 0, 10, 10)] * 2, *at)])
    page.reload()
    page.get_by_text("A callout, a spotlight, and a set of steps aren't in the preview").wait_for()


# ---- Undo, and a file that others change

def test_undo_redo_and_starting_over(page, file):
    item(page, "Caption at 0:02.5").click()
    page.get_by_label("Words on screen").fill("Changed")
    is_saved(page)
    press(page, "Undo")
    expect(page.get_by_label("Words on screen")).to_have_value("Alpha is the first line of all.")
    press(page, "Redo")
    expect(page.get_by_label("Words on screen")).to_have_value("Changed")
    press(page, "Back to the original recording")
    press(page, "Cancel")
    assert file.exists()
    press(page, "Back to the original recording")
    press(page, "Remove my changes")
    expect(item(page, "Caption at 0:02.5: Alpha")).to_be_visible()
    assert not file.exists()
    page.keyboard.press("ControlOrMeta+z")
    expect(item(page, "Caption at 0:02.5: Changed")).to_be_visible()
    assert read(file) == {"captions": {"a": "Changed"}}


def test_follows_the_file(page, file):
    file.write_text('{"captions": {"a": "By hand"}}')
    item(page, "Caption at 0:02.5: By hand").wait_for()
    expect(page.get_by_test_id("status")).to_have_text("Updated from the file")
    file.write_text('{"captions": {"a": 3}}')
    page.get_by_text("captions: 'a' must be text, got 3").wait_for()
    expect(page.get_by_role("button", name="Render", exact=True)).to_be_disabled()
    file.write_text('{"captions": {"gone": "x"}}')
    page.get_by_text("there is no narration line 'gone'").wait_for()


@pytest.mark.parametrize("keep_mine", [True, False])
def test_never_overwrites_a_change_made_elsewhere(page, file, keep_mine):
    item(page, "Caption at 0:02.5").click()
    page.route("**/state", lambda route: None)  # it hasn't heard of the change yet
    page.wait_for_timeout(800)
    theirs = '{"captions": {"a": "Theirs", "b": "Also theirs"}}'
    file.write_text(theirs)
    page.get_by_label("Words on screen").fill("Mine")
    page.get_by_text("Your change isn't saved yet").wait_for()
    assert file.read_text() == theirs
    expect(page.get_by_label("Words on screen")).to_have_value("Mine")
    if keep_mine:
        press(page, "Keep mine")
        is_saved(page)
        assert read(file) == {"captions": {"a": "Mine", "b": "Also theirs"}}
    else:
        press(page, "Undo")
        expect(page.get_by_label("Words on screen")).to_have_value("Theirs")
        assert file.read_text() == theirs


def test_says_which_run_it_is_and_what_the_other_makes_of_it(page, url, file, keep):
    expect(page.locator("header")).to_contain_text("Dry run")
    page.get_by_text("A dry run has no sound").wait_for()
    item(page, "Quiet wait").first.click()
    page.get_by_text("It is best to cut after recording with real audio").wait_for()
    keep(dry_run=False)
    page.get_by_text("This also cuts the real run's video").wait_for()
    page.get_by_role("link", name="Edit the real run").click()
    ready(page)
    expect(page.locator("header")).to_contain_text("Real run")


# ---- Playing and rendering

def test_plays_over_a_cut_with_sound(context, url, file, keep):
    keep(dry_run=False)
    file.write_text('{"cuts": [{"from": 5.5, "to": 8.5}]}')
    page = context.new_page()
    page.add_init_script("""
        window.played = []; window.seen = [];
        const play = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = function () {
            if (this.src.includes('/sound/')) played.push(this.src.match(/sound\\/(\\d+)/)[1]);
            return play.call(this); };""")
    open_editor(page, url, "real")
    go(page, 5.0)
    page.evaluate("""() => { const watch = () => {
        seen.push(+document.querySelector('.ruler').getAttribute('aria-valuenow'));
        requestAnimationFrame(watch); }; watch(); }""")
    press(page, "Play")
    page.wait_for_function("() => seen.at(-1) > 9.3", timeout=15000)
    press(page, "Pause")
    seen = page.evaluate("seen")
    assert not [x for x in seen if 5.6 < x < 8.45]
    assert "1" in page.evaluate("played")  # b, which starts at 9


def test_rendering_from_the_page(page, file, url):
    out_dir = paths.MEDIA_DIR / "demos" / "shown"
    press(page, "Render")
    page.get_by_role("progressbar").wait_for()
    press(page, "Cancel")
    page.get_by_text(re.compile("cancelled|stopped", re.I)).first.wait_for()
    assert not (out_dir / "shown.dry.mp4").exists()
    press(page, "Render")
    page.get_by_text("The video is ready").wait_for(timeout=90_000)
    assert (out_dir / "shown.dry.mp4").exists()
    item(page, "Caption at 0:02.5").click()
    page.get_by_label("Words on screen").fill("Newer")
    page.get_by_text("You have changed things since").wait_for()


def picture(page):
    clip = {"x": 0, "y": 0, "width": 1920, "height": 1080}
    return Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB")


def frames(page, url, wanted):
    """Frames of the video as the browser shows it, which treats its colours as the preview's."""
    found = {}
    html = f"<body style='margin:0'><video muted src='{url}' style='width:1920px'>"
    page.route("**/player", lambda route: route.fulfill(body=html, content_type="text/html"))
    page.goto(url + "/player")  # an address of the app's, which may use its files
    page.wait_for_function("() => document.querySelector('video').readyState >= 2")
    for n in wanted:
        page.evaluate("""at => new Promise(done => { const video = document.querySelector('video');
            video.onseeked = () => requestAnimationFrame(() => requestAnimationFrame(done));
            video.currentTime = at; })""", (n + 0.5) / FPS)
        found[n] = picture(page)
    return found


def difference(a, b):
    """The most that any small part of them differs, from 0 to 255. Text may sit a pixel off."""
    small = ImageChops.difference(*(x.resize((64, 36), Image.Resampling.BOX) for x in (a, b)))
    return max(high for _, high in small.getextrema())


def full_size(context, url, kind):
    """The editor with its picture in the size of the video."""
    page = context.new_page()
    page.set_viewport_size({"width": 2400, "height": 1500})
    open_editor(page, url, kind)
    page.add_style_tag(content="""
        .viewer > div { position: fixed; z-index: 9; inset: 0 auto auto 0; width: 1920px !important;
                        height: 1080px !important; }
        .viewer > div > div { transform: none !important; }""")
    return page


def test_the_video_is_what_the_preview_showed(context, url, file, keep):
    """Every kind of change at once, at moments where each of them shows."""
    keep()
    css = create_theme("acme")
    css.write_text(":root { --card-background: #0b5; --accent: #06f;"
                   " --caption-background: #063; }")
    file.write_text(json.dumps({
        "theme": "acme", "captions": {"a": "A caption in other words", "b": ""},
        "slides": {"(start)/slide1": {"component": "title", "settings": {"heading": "New title"}}},
        "zooms": {"a/zoom1": {"scale": 3, "x": 1300, "y": 700}},
        "add_zooms": [{"line": "b", "offset": 1.0, "scale": 1.5, "x": 700, "y": 500}],
        "cuts": [{"from": 6.0, "to": 7.5}]}))
    subprocess.run([sys.executable, "-m", "showrunner.cli", "render", "shown", "--dry-run"],
                   check=True)
    page = full_size(context, url, "dry")
    # by when it is in the recording: title, its fade, caption, zooming, zoomed in with the ring,
    # either side of the cut, zooming out after it, no caption and a pulse, the added zoom, slide
    moments = [0.2, 2.4, 3.5, 4.3, 5.2, 5.95, 7.55, 8.3, 9.6, 10.2, 10.8, 11.1, 12.5, 13.9]
    numbers = [round((at - (1.5 if at > 6 else 0)) * FPS) for at in moments]
    other = context.new_page()
    other.set_viewport_size({"width": 1920, "height": 1080})
    made = frames(other, url + "video/shown/dry", numbers)
    shown = {}
    for at, n in zip(moments, numbers):
        go(page, at + 0.5 / FPS)
        page.wait_for_timeout(200)
        ready(page)
        shown[n] = picture(page)
    far = {at: difference(shown[n], made[n]) for at, n in zip(moments, numbers)}
    wrong = {(a, b): difference(shown[a], made[b]) for a in numbers for b in numbers if a != b}
    # strong colours on a slide look a little different inside a video
    assert max(far.values()) < 30, far
    assert min(wrong.values()) > 30, wrong  # so they were told apart


def test_slides_with_images_and_diagrams(context, url, file, keep, pictured):
    """They look as they will in the video, in a theme of their own, and their text can change."""
    keep(slides=pictured)
    css = create_theme("acme")
    css.write_text(":root { --card-background: #fff; --heading-color: #111; --accent: #06f; }")
    file.write_text('{"theme": "acme"}')
    page = context.new_page()
    page.set_viewport_size({"width": 2400, "height": 1500})
    open_editor(page, url)
    item(page, "Slide at 0:11.0").click()
    page.get_by_label("Caption", exact=True).fill("Acme Ltd")
    page.get_by_text("Images are copied into the recording").wait_for()
    item(page, "Slide at 0:00.0").click()
    expect(page.get_by_text("Images are copied")).to_have_count(0)
    page.get_by_label("Flow 1").fill("Browser")
    page.get_by_text("\"Browser\" has no arrow").wait_for()
    page.get_by_label("Flow 1").fill("Browser -> Server")
    page.get_by_text("\"Browser -> Server\"").wait_for(state="detached")
    page.get_by_label("Flow 2").fill("Server -> Email")
    is_saved(page)
    subprocess.run([sys.executable, "-m", "showrunner.cli", "render", "shown", "--dry-run"],
                   check=True)
    page.add_style_tag(content="""
        .viewer > div { position: fixed; z-index: 9; inset: 0 auto auto 0; width: 1920px !important;
                        height: 1080px !important; }
        .viewer > div > div { transform: none !important; }""")
    moments = [0.6, 2.1, 5.8, 7.5, 12.5]
    numbers = [round(at * FPS) for at in moments]
    other = context.new_page()
    other.set_viewport_size({"width": 1920, "height": 1080})
    made = frames(other, url + "video/shown/dry", numbers)
    shown = {}
    for at, n in zip(moments, numbers):
        go(page, at + 0.5 / FPS)
        page.wait_for_timeout(200)
        ready(page)
        shown[n] = picture(page)
    far = {at: difference(shown[n], made[n]) for at, n in zip(moments, numbers)}
    wrong = {(a, b): difference(shown[a], made[b]) for a in numbers for b in numbers if a != b}
    assert max(far.values()) < 30, far
    assert min(wrong.values()) > 30, wrong


@pytest.fixture(scope="session")
def pausing(raw, tmp_path_factory):
    """`raw`, but its picture stands still from 3.4 to 4.95 s in the video, and from 10 s on."""
    path = tmp_path_factory.mktemp("pausing") / "raw.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(raw), "-vf",
                    f"select='not(between(t,{ZERO + 3.4},{ZERO + 4.95})"
                    f"+between(t,{ZERO + 10},14.9))',fps=30", "-c:v", "libx264", "-preset",
                    "ultrafast", "-crf", "18", str(path)],
                   check=True)
    return path


def test_the_video_is_what_the_preview_showed_with_shorter_and_longer_lines(
        context, url, file, keep, voice, pausing, tmp_path):
    copy = tmp_path / "pausing.mp4"
    copy.write_bytes(pausing.read_bytes())
    keep(dry_run=False, voice=VOICE, raw=copy)
    words = {"a": "Alpha.", "b": "Beta goes on for longer", "c": "Gamma is longer as well"}
    voice.tell(seconds=dict(zip(words.values(), (0.9, 4.0, 4.5))))
    file.write_text(json.dumps({"narration": words, "cuts": [{"from": 6.0, "to": 7.5}]}))
    subprocess.run([sys.executable, "-m", "showrunner.cli", "render", "shown", "--generate", "99"],
                   check=True)
    page = full_size(context, url, "real")
    page.wait_for_function("""async () => !(await (await fetch('/edit/shown/real/state')).json())
                           .working""")
    page.wait_for_timeout(1000)  # until the page has asked too
    plan = page.evaluate("async () => (await (await fetch('/edit/shown/real/state')).json()).plan")
    on_page, on_slide = plan["holds"]
    assert 10 < on_page["at"] < 11 < on_slide["at"] and len(plan["keep"]) > 4

    def in_video(at):
        part = next(x for x in plan["keep"] if at < x["to"])
        return part["at"] + max(0, at - part["from"])

    # by when it is in the recording: title, short line, zooming after its pause, either side of
    # the cut, zooming out, the long line, its held picture, the slide and that held
    shown, numbers = {}, {}
    for at in (0.2, 3.1, 4.5, 5.95, 7.55, 8.3, 9.7, on_page, 11.1, on_slide):
        is_held = isinstance(at, dict)
        moment = at["at"] - 1 / FPS if is_held else round(at * FPS) / FPS
        go(page, moment + 0.5 / FPS)
        n = round(in_video(moment) * FPS)
        if is_held:
            page.get_by_role("slider", name="Moment").press("Shift+ArrowRight")
            page.get_by_text("The picture is held here").wait_for(state="attached")
            n += 30
        page.wait_for_timeout(200)
        ready(page)
        numbers[n], shown[n] = moment, picture(page)
    other = context.new_page()
    other.set_viewport_size({"width": 1920, "height": 1080})
    made = frames(other, url + "video/shown/real", numbers)
    assert other.evaluate("document.querySelector('video').duration") == pytest.approx(
        plan["duration"] + 0.4, abs=0.05)  # this footage goes on for that long after the end
    far = {at: difference(shown[n], made[n]) for n, at in numbers.items()}
    wrong = {(a, b): difference(shown[a], made[b]) for a in numbers for b in numbers if a != b}
    assert max(far.values()) < 30, far
    assert min(wrong.values()) > 30, wrong


# ---- Keyboard, colours and sizes

def test_with_the_keyboard_alone(page, file):
    page.get_by_role("slider", name="Moment").focus()
    page.keyboard.press("End")
    page.keyboard.press("Home")
    page.keyboard.press("Shift+ArrowRight")
    expect(page.get_by_role("slider", name="Moment")).to_have_attribute("aria-valuenow", "1")
    for _ in range(3):  # past the lines and slides
        page.keyboard.press("Tab")
    page.keyboard.press("ArrowRight")
    expect(item(page, "Caption at 0:09.0")).to_be_focused()
    page.keyboard.press("Enter")
    page.get_by_label("Words on screen").focus()
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type("Typed")
    is_saved(page)
    assert read(file) == {"captions": {"b": "Typed"}}


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_fits_any_width_in_light_and_dark(page, width, scheme):
    page.emulate_media(color_scheme=scheme)
    page.set_viewport_size({"width": width, "height": 844})
    for name in ("Line at 0:02.5", "Slide at 0:11.0", "Zoom at 0:04.0", "Quiet wait"):
        item(page, name).first.click()
        assert page.evaluate("document.documentElement.scrollWidth") <= width
        picture = page.get_by_test_id("picture").bounding_box()
        assert picture["x"] >= 0 and picture["x"] + picture["width"] <= width
        assert picture["width"] > width * 0.5
    light = page.evaluate("""() => { const c = document.createElement('canvas').getContext('2d');
        c.fillStyle = getComputedStyle(document.querySelector('.edit > aside')).backgroundColor;
        c.fillRect(0, 0, 1, 1); return c.getImageData(0, 0, 1, 1).data[0]; }""")
    assert (light > 128) == (scheme == "light")


def test_the_times_on_the_ruler_stay_apart(context, url, keep):
    keep(end=ZERO + 13.9, slides=[], zooms=[], marks=[])
    page = context.new_page()
    open_editor(page, url)
    for width, count in ((1440, 14), (390, 7)):
        page.set_viewport_size({"width": width, "height": 844})
        expect(page.locator(".ruler span")).to_have_count(count)
        labels = [x.bounding_box() for x in page.locator(".ruler span").all()]
        assert all(a["x"] + a["width"] < b["x"] for a, b in zip(labels, labels[1:])), width
