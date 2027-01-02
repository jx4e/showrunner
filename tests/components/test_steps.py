import json
import shutil
import subprocess

import pytest
from playwright.sync_api import sync_playwright

from showrunner import cli, paths
from showrunner.components import component
from showrunner.components.component import ComponentError, find_component
from showrunner.components.steps import READ, check_set_times, fit, speech_over, step_times
from showrunner.recording import saved
from showrunner.recording.saved import Line, Recording
from showrunner.video.overlays import Slide

# One green box per item, side by side, each appearing at its step.
BOXES = {
    "settings.toml": 'items = { type = "a list" }\n',
    "component.html": """<div id="o" class="card boxes">${items.map((item, i) => html`
      <b style="left: ${i * 300}px; animation-delay: ${step(i)}s">${item}</b>`)}</div>""",
    "component.css": """
@keyframes appear { from { opacity: 0 } }
.boxes { background: #000; }
.boxes b { position: absolute; top: 0; width: 200px; height: 200px; color: transparent;
           background: #0f0; animation: appear .01s both; }
""",
}


@pytest.fixture
def boxes(tmp_path, monkeypatch):
    """One more component than the built-in ones, in an empty home."""
    monkeypatch.setattr(component, "COMPONENTS_DIR",
                        shutil.copytree(component.COMPONENTS_DIR, tmp_path / "components"))
    for name in ("DEMOS_DIR", "THEMES_DIR", "MEDIA_DIR"):
        monkeypatch.setattr(paths, name, tmp_path / name)
    paths.DEMOS_DIR.mkdir()
    folder = tmp_path / "components" / "boxes"
    folder.mkdir()
    for name, text in BOXES.items():
        (folder / name).write_text(text)
    return folder


@pytest.fixture
def page():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        yield browser.new_page()
        browser.close()


@pytest.mark.parametrize("count,given,length,speech,expected", [
    (0, [], 5, (0, 5), []),
    (1, [], 5, (0, 5), [0]),
    (3, [], 6.25, (0, 6), [0, 2, 4]),  # equal parts of the speech, not of the pad after it
    (3, [], 12.25, (0, 12), [0, 4, 8]),
    (3, [], 6, (1, 4), [1, 2, 3]),
    (5, [], 2.5, (0, 2.5), [0, 0.375, 0.75, 1.125, 1.5]),  # leaves time to read the last
    (3, [], 0.5, (0, 0.5), [0, 0, 0]),
    (3, [None, 4], 6.25, (0, 6), [0, 4, 5]),
    (5, [0.5, None, None, 3.5], 6.5, (0, 6.5), [0.5, 1.5, 2.5, 3.5, 5]),
    (3, [None, None, 3], 6, (1, 6), [1, 2, 3]),
    (2, [None, 0.5], 6, (1, 6), [0.5, 0.5]),  # set before the voice starts
    (3, [4], 9, (0, 3), [4, 5.667, 7.333]),  # set after it stops
    (3, [5.5], 6, (0, 6), [5.5, 5.5, 5.5]),
    (2, [1, 1], 6, (0, 6), [1, 1]),
])
def test_when_steps_happen(count, given, length, speech, expected):
    times = step_times(count, given, length, speech)
    assert times == expected == sorted(times)
    if not any(given) and count:
        assert times[-1] <= max(0, length - READ)


@pytest.mark.parametrize("given,message", [
    ("12", "must be a list"), ({1: 2}, "must be a list"), (3, "must be a list"),
    ([0, -1], "number 2 must be seconds .* 0 or more.* got -1"), (["1"], "got '1'"),
    ([True], "got True"), ([float("nan")], "got nan"), ([float("inf")], "got inf"),
    ([2, None, 1], "number 3 is set to 1 s, before an earlier step at 2 s"),
])
def test_wrong_set_times(given, message):
    with pytest.raises(ComponentError, match=message):
        check_set_times(given)


def test_set_times_that_do_not_fit_the_slide():
    assert fit([0, None, 4.5], 5, 3) == ([0, None, 4.5], [])
    assert fit([0, 9], 5) == ([0, None], ["step 2 is set to 9 s, but the slide lasts 5.00 s"])
    assert fit([5], 5)[1]  # it would never be seen
    assert fit([0, 1, 2], 5, 1) == ([0], ["steps is a list of 3, but the slide has 1 step"])
    assert fit([0], 5, 0) == ([], ["steps is a list of 1, but the slide has no steps"])


def test_speech_over_a_slide():
    assert speech_over(10, 13.25, [(2, 8), (10.5, 2), (14, 3)]) == (0.5, 2.5)
    assert speech_over(10, 14, [(2, 3), (14, 3)]) == (0, 4)  # nobody speaks
    assert speech_over(10, 14, [(2, 8.5)]) == (0, 4)  # only the end of the line before
    assert speech_over(10, 14, [(9, 4)]) == (0, 3)  # a slide shown part way through its line
    assert speech_over(10, 14, [(9, 8)]) == (0, 4)


@pytest.mark.parametrize("duration", [1.5, 2.9, 3.1])
def test_speech_over_a_slide_opened_in_a_voiceover_block(duration):
    """The line starts just before the slide, and may be much shorter than it."""
    assert speech_over(10, 16, [(9.999, duration)]) == pytest.approx((0, duration - 0.001))
    assert speech_over(10, 16, [(5, 4), (9.999, duration)])[1] == pytest.approx(duration - 0.001)


def test_a_component_asks_for_its_times(boxes, page):
    (boxes / "component.html").write_text("${items.map((x, i) => `${x}${step(i) + 0.5} `)}")
    found, given = find_component("boxes"), {"items": ["a", "b"]}
    assert found.count_steps(page, given) == 2
    assert found.fill(page, given, [0, 1.25]) == "a0.5 b1.75 "
    (boxes / "component.html").write_text("${step('1')}")
    with pytest.raises(ComponentError, match=r"step\(1\): steps are numbered 0, 1, 2"):
        found.count_steps(page, given)


def appear(video):
    """When each box is first there, in seconds, from every decoded frame."""
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(video), "-vf",
                                   "scale=192:108", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    size, times = 192 * 108 * 3, {}
    for n in range(len(raw) // size):
        for box in range(3):
            r, g, b = raw[n * size + (10 * 192 + box * 30 + 10) * 3:][:3]
            if g > 200 and r < 60 and b < 60:
                times.setdefault(box, n / 30)
    return [times.get(box) for box in range(3)]


def keep(tmp_path, speech, **changes):
    """Keep a dry recording, half a second in, of one slide with a line over it."""
    raw = tmp_path / "work.mp4"
    end = 0.5 + speech + 0.25
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"color=gray:size=3840x2160:rate=30:duration={end}", str(raw)], check=True)
    slide = Slide("boxes", {"items": ["a", "b", "c"]}, 0.5, end, **changes)
    folder = paths.MEDIA_DIR / "demos" / "shown" / "recording.dry"
    saved.save(Recording(raw, 0.5, end, [Line("a", "One, two, three.", 0.5, speech)], [slide],
                         captions=False), folder)
    return folder


def render(capsys):
    assert cli.main(["render", "shown", "--dry-run"]) == 0
    out, err = capsys.readouterr()
    return appear(out.strip()), err


def near(*times):
    return pytest.approx(list(times), abs=0.05)  # the .01 s animation, then the next frame


def test_steps_follow_the_line_as_it_gets_longer(boxes, tmp_path, capsys):
    folder = keep(tmp_path, 3)
    assert "1.0" not in (folder / saved.DATA).read_text()  # no result is stored
    assert render(capsys) == (near(0, 1, 2), "")
    keep(tmp_path, 6)
    assert render(capsys) == (near(0, 2, 4), "")


def test_set_times_in_the_video_and_in_edits(boxes, tmp_path, capsys):
    folder = keep(tmp_path, 3, steps=[None, 2.2])
    kept = (folder / saved.DATA).read_bytes()
    assert render(capsys) == (near(0, 2.2, 2.225), "")

    def edit(**change):
        (paths.DEMOS_DIR / "shown.edits.json").write_text(json.dumps(
            {"slides": {"a/slide1": {"component": "boxes", **change}}}))
        return render(capsys)

    assert edit(steps=[0.5, None, 1.5]) == (near(0.5, 1, 1.5), "")
    assert edit(steps=[]) == (near(0, 1, 2), "")
    # only the built slide can show that these are too many: the video is made without the extra
    times, err = edit(settings={"items": ["a"]})
    assert times[:1] == near(0) and times[1:] == [None, None]
    assert "slide 1 of the video ('boxes'): steps is a list of 2, but the slide has 1 step" in err
    times, err = edit(steps=[1, 9])
    assert times == near(0, 2.2, 2.225) and "step 2 is set to 9 s" in err  # left as recorded
    assert (folder / saved.DATA).read_bytes() == kept


def test_a_recorded_time_the_slide_no_longer_reaches_is_reported(boxes, tmp_path, capsys):
    keep(tmp_path, 3, steps=[None, None, 5])
    times, err = render(capsys)
    assert times == near(0, 1, 2) and "step 3 is set to 5 s, but the slide lasts 3.25 s" in err


def test_recordings_from_before_steps_still_load(boxes, tmp_path):
    folder = keep(tmp_path, 1, steps=[None, 0.5])
    assert saved.load(folder).slides[0].steps == [None, 0.5]
    data = json.loads((folder / saved.DATA).read_text())
    del data["slides"][0]["steps"]
    (folder / saved.DATA).write_text(json.dumps(data))
    assert saved.load(folder).slides[0].steps == []


SCRIPT = """
NARRATION = [("a", "One two three four five six seven eight.")]
DEMO = {{"base_url": {url!r}, "captions": False}}
def setup(demo):
    # like an app that forbids eval
    demo.page.goto("/index.html")
    demo.page.set_content('''<meta http-equiv="Content-Security-Policy"
                                   content="script-src 'self'">''')
def run(demo):
    demo.slide("boxes", key="a", items=["a", "b", "c"], steps={steps})
    print("went on")
"""


def test_a_demo_sets_times_and_stops_at_a_wrong_one(boxes, site_url, capsys):
    script = paths.DEMOS_DIR / "shown.py"
    script.write_text(SCRIPT.format(url=site_url, steps="(None, 1.2)"))
    assert cli.main(["record", "shown", "--dry-run"]) == 0
    video = paths.MEDIA_DIR / "demos" / "shown" / "shown.dry.mp4"
    speech = 8 / 2.6
    assert appear(video) == near(0, 1.2, 1.2 + (speech - 1.2) / 2)
    capsys.readouterr()
    for steps, message in (("[0, 1, 2, 3]", "'boxes' slide: steps is a list of 4"),
                           ("[9]", "step 1 is set to 9 s, but the slide lasts 3.33 s")):
        script.write_text(SCRIPT.format(url=site_url, steps=steps))
        assert cli.main(["record", "shown", "--dry-run"]) == 2
        out, err = capsys.readouterr()
        assert message in err and "Traceback" not in err and "went on" not in out
