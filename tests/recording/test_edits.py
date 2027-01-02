import json
import random
import subprocess

import pytest
from PIL import Image

from showrunner import cli, paths
from showrunner.recording import edits, runner, saved
from showrunner.recording.edits import EditsError, apply, load
from showrunner.recording.saved import Line, Recording
from showrunner.recording.timeline import describe
from showrunner.video.callouts import Callout, Element, Steps
from showrunner.video.marks import Spotlight
from showrunner.video.overlays import FADE, Slide
from showrunner.video.render import View, Zoom

IN = View(0, 0, 960)


def slide(heading, start, end):
    return Slide("title", {"heading": heading, "subtitle": ""}, start, end)


def made(**changes):
    """An opening card, line a (2 zooms), a silent card, line b, and a card that speaks line c."""
    values = dict(
        raw=None, trim_start=1.0, end=14.0,
        lines=[Line("a", "Alpha.", 3.0, 2.0), Line("b", "Beta.", 8.0, 2.0),
               Line("c", "Gamma.", 11.001, 2.0)],
        slides=[slide("Open", 1.0, 2.9), slide("Middle", 6.0, 7.9), slide("Spoken", 11.0, 13.5)],
        zooms=[Zoom(3.5, 0.7, IN), Zoom(5.0, 0.5, View(960, 540, 960)),
               Zoom(6.0 + FADE, 0.0, View()), Zoom(9.0, 0.7, IN), Zoom(11.0 + FADE, 0.0, View())])
    return Recording(**{**values, **changes})


def edit(tmp_path, **content):
    path = tmp_path / "shown.edits.json"
    path.write_text(json.dumps(content))
    return load(path)


def refs(recording, kind):
    return {x.ref: x.item for x in apply(recording, edits.Edits(None)).parts
            if isinstance(x.item, kind)}


def test_references_count_from_the_line_before():
    recording = made()
    assert {ref: x.settings["heading"] for ref, x in refs(recording, Slide).items()} == {
        "(start)/slide1": "Open", "a/slide1": "Middle", "c/slide1": "Spoken"}
    # the camera going back to the whole page behind a slide isn't a zoom of its own
    assert refs(recording, Zoom) == {"a/zoom1": recording.zooms[0], "a/zoom2": recording.zooms[1],
                                     "b/zoom1": recording.zooms[3]}
    assert apply(recording, edits.Edits(None)).recording == recording


def test_changes_only_what_is_asked(tmp_path):
    recording = made()
    result = apply(recording, edit(
        tmp_path, captions={"b": "Better."},
        slides={"a/slide1": {"component": "title", "settings": {"heading": "New"}}}))
    assert not result.skipped
    assert [x.text for x in result.recording.lines] == ["Alpha.", "Better.", "Gamma."]
    assert [x.start for x in result.recording.lines] == [3.0, 8.0, 11.001]
    assert [x.settings["heading"] for x in result.recording.slides] == ["Open", "New", "Spoken"]
    assert result.recording.slides[1].settings["subtitle"] == ""
    assert result.recording.zooms == recording.zooms
    assert recording == made()


def test_new_narration_changes_the_caption_unless_that_has_its_own_edit(tmp_path):
    result = apply(made(), edit(tmp_path, narration={"a": "New.", "b": "Newer."},
                                captions={"b": "Shown."}))
    assert [x.text for x in result.recording.lines] == ["New.", "Shown.", "Gamma."]
    assert result.narration == {"a": "New.", "b": "Newer."} and not result.skipped


def test_zooms_can_be_added_removed_moved_and_retimed(tmp_path):
    result = apply(made(), edit(
        tmp_path,
        zooms={"a/zoom1": {"remove": True}, "a/zoom2": {"offset": 0.5, "seconds": 0.25},
               "b/zoom1": {"scale": 4, "x": 1900}},
        add_zooms=[{"line": "b", "offset": 2, "scale": 1},
                   {"line": "a", "offset": 2, "scale": 2, "x": 960, "y": 540, "seconds": 0.1}]))
    assert not result.skipped
    assert result.recording.zooms == [
        Zoom(3.5, 0.25, View(960, 540, 960)),
        Zoom(5.0, 0.1, View(480, 270, 960)),
        Zoom(6.0 + FADE, 0.0, View()),
        Zoom(9.0, 0.7, View(1440, 0, 480)),  # kept on the page, and still at the top of it
        Zoom(10.0, 0.7, View())]  # so the last slide has nothing to put back


@pytest.mark.parametrize("target,width,expected", [
    ((85, 120), 960, View(0, 0, 480)),  # all four corners, each with something close to it
    ((1835, 120), 960, View(1440, 0, 480)),
    ((85, 960), 960, View(0, 810, 480)),
    ((1835, 960), 960, View(1440, 810, 480)),
    ((1835, 540), 1100, View(1440, 405, 480)),  # only one edge
    ((700, 500), 960, View(460, 365, 480)),  # no edge
    ((960, 540), 1920, View(720, 405, 480)),  # the whole page, so every edge
])
def test_a_new_scale_keeps_what_the_zoom_was_showing(tmp_path, target, width, expected):
    recording = made(zooms=[Zoom(3.5, 0.7, View.around(*target, width))])
    result = apply(recording, edit(tmp_path, zooms={"a/zoom1": {"scale": 4}}))
    assert result.recording.zooms[0].view == expected
    assert expected.x <= target[0] <= expected.x + expected.width
    assert expected.y <= target[1] <= expected.y + expected.height


def test_moving_a_zoom_to_another_line(tmp_path):
    result = apply(made(), edit(tmp_path, zooms={"a/zoom1": {"line": "b", "offset": 1.5},
                                                 "b/zoom1": {"line": "a"}}))
    assert result.recording.zooms == [
        Zoom(3.0, 0.7, IN), Zoom(5.0, 0.5, View(960, 540, 960)), Zoom(6.0 + FADE, 0.0, View()),
        Zoom(9.5, 0.7, IN), Zoom(11.0 + FADE, 0.0, View())]


def test_a_zoom_takes_over_from_one_that_is_still_moving(tmp_path):
    result = apply(made(zooms=[]), edit(tmp_path, add_zooms=[
        {"line": "b", "offset": 1, "scale": 2, "x": 0, "y": 0, "seconds": 1},
        {"line": "b", "offset": 1.5, "scale": 2, "x": 1920, "y": 1080, "seconds": 1}]))
    assert result.recording.zooms == [
        Zoom(9.0, 0.5, View(0, 0, 1440)),  # half way there
        Zoom(9.5, 1, View(960, 540, 960)),
        Zoom(11.0 + FADE, 0.0, View())]


def test_a_zoom_that_runs_into_a_slide_is_reset_behind_it(tmp_path):
    result = apply(made(zooms=[]), edit(tmp_path, add_zooms=[
        {"line": "a", "offset": 2.8, "scale": 2, "x": 0, "y": 0, "seconds": 1}]))
    first, reset = result.recording.zooms
    assert first.start == pytest.approx(5.8) and first.duration == pytest.approx(0.5)
    assert first.view.width == pytest.approx(1440) and reset == Zoom(6.0 + FADE, 0.0, View())


def test_any_edits_leave_zooms_that_can_be_played(tmp_path):
    rng = random.Random(5)
    for _ in range(300):
        zooms = [{"line": rng.choice("abc"), "offset": rng.choice([0, 0.5, rng.uniform(0, 4)]),
                  "seconds": rng.choice([0, 0.7, rng.uniform(0, 3)]),
                  "scale": rng.uniform(1, 10), "x": rng.uniform(0, 1920),
                  "y": rng.uniform(0, 1080)} for _ in range(6)]
        recording = apply(made(), edit(tmp_path, zooms={"a/zoom2": zooms.pop()},
                                       add_zooms=zooms)).recording
        for a, b in zip(recording.zooms, recording.zooms[1:]):
            assert a.start + a.duration <= b.start + 1e-9
        for z in recording.zooms:
            assert z.view.x >= 0 and z.view.y >= 0 and z.duration >= 0
            assert z.view.x + z.view.width <= 1920 + 1e-6
            assert z.view.y + z.view.height <= 1080 + 1e-6
        for s in recording.slides:
            before = [z for z in recording.zooms if z.start <= s.start + FADE]
            assert not before or before[-1].view == View()
            assert not [z for z in recording.zooms if s.start + FADE < z.start < s.end]


@pytest.mark.parametrize("content,name,missing", [
    (dict(captions={"gone": "x"}), "caption 'gone'", "no narration line 'gone'"),
    (dict(narration={"gone": "x"}), "narration 'gone'", "no narration line 'gone'"),
    (dict(slides={"b/slide1": {"component": "title", "settings": {"heading": "x"}}}),
     "slide 'b/slide1'", "'b' has no slide1"),
    (dict(zooms={"gone/zoom1": {"remove": True}}), "zoom 'gone/zoom1'",
     "no narration line 'gone'"),
    (dict(zooms={"a/zoom3": {"remove": True}}), "zoom 'a/zoom3'", "'a' has no zoom3"),
    (dict(zooms={"a/zoom1": {"line": "gone"}}), "zoom 'a/zoom1'", "no narration line 'gone'"),
    (dict(zooms={"a/zoom1": {"offset": 9}}), "zoom 'a/zoom1'",
     "'a' and what follows it last 5.00 s"),
    (dict(add_zooms=[{"line": "a", "scale": 1, "offset": 3.5}]), "add_zooms number 1",
     "a slide covers the app"),
    (dict(add_zooms=[{"line": "c", "scale": 2, "offset": 3}]), "add_zooms number 1", "too late"),
])
def test_reports_an_edit_with_nothing_to_act_on(tmp_path, capsys, content, name, missing):
    found = edit(tmp_path, **content)
    assert edits.edited(made(), found).recording == made()
    err = capsys.readouterr().err
    assert name in err and missing in err and str(found.path) in err and err.count("\n") == 1


def test_set_times_of_steps_can_be_changed_and_cleared(tmp_path):
    timed = Slide("title", {"heading": "Middle", "subtitle": ""}, 6.0, 7.9, [0, 1])
    recording = made(slides=[timed])

    def steps(**change):
        result = apply(recording, edit(
            tmp_path, slides={"a/slide1": {"component": "title", **change}}))
        shown = [x for x in describe(recording, result).splitlines() if "a/slide1" in x]
        return result.recording.slides[0].steps, shown[0].split("1.90 s")[1], result.skipped

    assert steps(settings={"heading": "New"}) == ([0, 1], ", steps [0, 1] [edited]", [])
    assert steps(steps=[None, 1.5]) == ([None, 1.5], ", steps [null, 1.5] [edited]", [])
    assert steps(steps=[]) == ([], " [edited]", [])
    assert steps(steps=[0, 5]) == ([0, 1], ", steps [0, 1]", [
        "slide 'a/slide1': step 2 is set to 5 s, but the slide lasts 1.90 s"])


def test_reports_a_position_for_a_zoom_that_shows_the_whole_page(tmp_path):
    recording = made(zooms=[Zoom(3.5, 0.7, IN), Zoom(5.0, 0.5, View())])
    result = apply(recording, edit(tmp_path, zooms={"a/zoom2": {"x": 300}}))
    assert "zoom 'a/zoom2': x and y do nothing here" in result.skipped[0]
    assert result.recording == recording and not any(x.change for x in result.parts)
    result = apply(recording, edit(tmp_path, zooms={"a/zoom2": {"x": 600, "scale": 2}}))
    assert not result.skipped and result.recording.zooms[1].view == View(120, 270, 960)


def test_reports_edits_that_no_longer_fit_the_demo(tmp_path):
    found = edit(tmp_path, captions={"a": "x"},
                 slides={"a/slide1": {"component": "title", "settings": {"heading": "x"}}})
    other = Slide("chart", {}, 6.0, 7.9)
    result = apply(made(captions=False, slides=[slide("Open", 1.0, 2.9), other]), found)
    assert "captions turned off" in result.skipped[0]
    assert "it is a 'chart' slide, not 'title'" in result.skipped[1]
    assert result.recording.slides[1] == other


TITLE = '"component": "title"'


@pytest.mark.parametrize("text,message", [
    ("{", "can't read"),
    ("[]", "the file must be an object"),
    ('{"caption": {}}', "can't have 'caption'; choose from: captions, slides, zooms, add_zooms"),
    ('{"captions": {"a": 5}}', "'a' must be text"),
    ('{"captions": {"a": "x", "a": "y"}}', "'a' is there twice"),
    (r'{"captions": {"a": "bad \ud83d here"}}', r"'\ud83d' is only half of a character"),
    (f'{{"slides": {{"a/slide1": {{{TITLE}, "settings": {{"heading": "\\ude00"}}}}}}}}',
     "only half of a character"),
    (r'{"captions": {"\ud83d": "x"}}', "only half of a character"),
    ('{"slides": {"slide1": {}}}', "'slide1' isn't a slide"),
    ('{"slides": {"a/zoom1": {}}}', "'a/zoom1' isn't a slide"),
    ('{"slides": {"a/slide1": {"settings": {"heading": "x"}}}}', "needs 'component'"),
    (f'{{"slides": {{"a/slide1": {{{TITLE}}}}}}}', "needs 'settings' or 'steps'"),
    (f'{{"slides": {{"a/slide1": {{{TITLE}, "steps": 2}}}}}}', "steps must be a list"),
    (f'{{"slides": {{"a/slide1": {{{TITLE}, "steps": [null, -1]}}}}}}', "number 2 must be seconds"),
    (f'{{"slides": {{"a/slide1": {{{TITLE}, "settings": {{"headng": "x"}}}}}}}}',
     "no setting 'headng'"),
    (f'{{"slides": {{"a/slide1": {{{TITLE}, "settings": {{"heading": 5}}}}}}}}',
     "heading must be text"),
    ('{"slides": {"a/slide1": {"component": "nope", "settings": {"x": 1}}}}',
     "no slide component 'nope'"),
    ('{"zooms": {"a/zoom0": {"remove": true}}}', "isn't a zoom"),
    ('{"zooms": {"a/zoom1": {}}}', "doesn't say what to change"),
    ('{"zooms": {"a/zoom1": {"remove": false}}}', "to remove it"),
    ('{"zooms": {"a/zoom1": {"remove": true, "offset": 1}}}', "to remove it"),
    ('{"zooms": {"a/zoom1": {"start": 1}}}', "can't have 'start'"),
    ('{"zooms": {"a/zoom1": {"offset": "1"}}}', "offset must be a number"),
    ('{"zooms": {"a/zoom1": {"offset": -1}}}', "offset must be a number from 0"),
    ('{"zooms": {"a/zoom1": {"scale": true}}}', "scale must be a number"),
    ('{"zooms": {"a/zoom1": {"scale": 0.5}}}', "scale must be a number from 1 to 10"),
    ('{"zooms": {"a/zoom1": {"x": NaN}}}', "x must be a number"),
    ('{"zooms": {"a/zoom1": {"scale": 1, "x": 300}}}', "x and y do nothing at scale 1"),
    ('{"add_zooms": [{"line": "a", "scale": 1.0, "y": 0}]}', "x and y do nothing at scale 1"),
    ('{"zooms": {"a/zoom1": {"line": 1}}}', "line must be a narration key"),
    ('{"add_zooms": {}}', "add_zooms must be a list"),
    ('{"add_zooms": [{"line": "a"}]}', "add_zooms number 1 needs 'scale'"),
    ('{"add_zooms": [{"line": "a", "scale": 2}, {"scale": 2}]}', "number 2 needs 'line'"),
    ('{"add_zooms": [{"line": "a", "scale": 2, "remove": true}]}', "can't have 'remove'"),
    ('{"callouts": {"a/zoom1": {"remove": true}}}', "'a/zoom1' isn't a callout"),
    ('{"callouts": {"a/callout1": {}}}', 'write {"text": "New words"} or {"remove": true}'),
    ('{"callouts": {"a/callout1": {"text": "x", "remove": true}}}', 'write {"text"'),
    ('{"callouts": {"a/callout1": {"remove": false}}}', 'write {"text"'),
    ('{"callouts": {"a/callout1": {"text": 5}}}', "needs some text"),
    ('{"callouts": {"a/callout1": {"text": "' + "x" * 61 + '"}}}', "at most 60"),
    ('{"spotlights": {"a/spotlight1": {}}}', 'to remove it, write {"remove": true}'),
    ('{"spotlights": {"a/spotlight1": {"seconds": 2}}}', "can't have 'seconds'"),
    ('{"spotlights": {"a/steps1": {"remove": true}}}', "'a/steps1' isn't a spotlight"),
    ('{"steps": {"a/step1": {"remove": true}}}', "'a/step1' isn't steps; write it like 'intro/"),
    ('{"steps": {"a/steps1": {}}}', 'write {"steps": [0, null, 4]} or {"remove": true}'),
    ('{"steps": {"a/steps1": {"steps": [2, 1]}}}', "'a/steps1': steps: number 2 is set to 1 s"),
    ('{"cuts": {"from": 1, "to": 2}}', "cuts must be a list"),
    ('{"cuts": [[1, 2]]}', "cuts number 1 must be an object"),
    ('{"cuts": [{"from": 1}]}', "cuts number 1 needs 'to'"),
    ('{"cuts": [{"from": 1, "to": 2, "line": "a"}]}', "can't have 'line'; choose from: from, to"),
    ('{"cuts": [{"from": -1, "to": 2}]}', "from must be a number from 0"),
    ('{"cuts": [{"from": 0, "to": "2"}]}', "to must be a number"),
    ('{"cuts": [{"from": 3, "to": 2}]}', "number 1 is backwards: it goes from 3 to 2"),
    ('{"cuts": [{"from": 2, "to": 2.01}]}', "shorter than a frame"),
    ('{"cuts": [{"from": 5, "to": 9}, {"from": 1, "to": 2}, {"from": 3, "to": 6}]}',
     "cuts number 3 and 1 overlap; write them as one, from 3 to 9"),
    ('{"narration": {"a": 5}}', "narration: 'a' must be the words to say"),
    ('{"narration": {"a": " "}}', "to remove a line, cut it"),
])
def test_refuses_a_file_with_a_mistake_in_it(tmp_path, text, message):
    path = tmp_path / "shown.edits.json"
    path.write_text(text)
    with pytest.raises(EditsError) as e:
        load(path)
    assert message in str(e.value) and str(path) in str(e.value)


def test_reads_a_character_written_as_two_escapes(tmp_path):
    path = tmp_path / "shown.edits.json"
    path.write_text(r'{"captions": {"a": "\ud83d\ude00"}}')
    assert load(path).captions == {"a": "\U0001f600"}


def test_timeline_shows_references_times_and_edits(tmp_path):
    result = apply(made(), edit(
        tmp_path, captions={"b": "Better."}, zooms={"a/zoom1": {"remove": True},
                                                   "a/zoom2": {"line": "b", "offset": 0.5}},
        slides={"c/slide1": {"component": "title", "settings": {"heading": "New"}}},
        add_zooms=[{"line": "b", "offset": 2, "scale": 1}]))
    assert describe(made(), result).splitlines() == [
        '   0.00  (start)',
        '         +0.00  (start)/slide1: title {"heading": "Open", "subtitle": ""}, 1.90 s',
        '   2.00  a: "Alpha.", 2.00 s',
        '         +0.50  a/zoom1: scale 2, x 480, y 270, seconds 0.7 [removed]',
        '         +3.00  a/slide1: title {"heading": "Middle", "subtitle": ""}, 1.90 s',
        '   7.00  b: "Beta.", 2.00 s',
        '         caption: "Better." [edited]',
        '         +0.50  a/zoom2: scale 2, x 1440, y 810, seconds 0.5 [edited]',
        '         +1.00  b/zoom1: scale 2, x 480, y 270, seconds 0.7',
        '         +2.00  zoom: scale 1, x 960, y 540, seconds 0.7 [added]',
        '  10.00  c: "Gamma.", 2.00 s',
        '         +0.00  c/slide1: title {"heading": "New", "subtitle": ""}, 2.50 s [edited]',
        '  13.00  (end)']


def test_callouts_are_listed_reworded_and_removed(tmp_path):
    shown = [Callout("One", 10, 20, 30, 40, 3.5, 5.0), Callout("Two", 1, 2, 3, 4, 4.0, 5.0),
             Callout("Three", 1, 2, 3, 4, 8.0, 11.0)]
    recording = made(callouts=shown)
    result = apply(recording, edit(tmp_path, cuts=[{"from": 9, "to": 10}], callouts={
        "a/callout1": {"text": "Uno"}, "a/callout2": {"remove": True}, "b/callout2": {"text": "x"}}))
    assert result.recording.callouts == [Callout("Uno", 10, 20, 30, 40, 3.5, 5.0), shown[2]]
    assert result.skipped == ["callout 'b/callout2': 'b' has no callout2"]
    assert result.recording.zooms == recording.zooms
    assert [x.strip() for x in describe(recording, result).splitlines() if "/callout" in x] == [
        '+0.50  a/callout1: "Uno", 1.50 s [edited]', '+1.00  a/callout2: "Two", 1.00 s [removed]',
        '+0.00  b/callout1: "Three", 3.00 s [2.00 s left]']


def test_spotlights_and_steps_are_listed_retimed_and_removed(tmp_path):
    lit = [Spotlight(10, 20, 30, 40, 3.5, 5.0), Spotlight(1, 2, 3, 4, 8.0, 9.0)]
    marked = [Element(1, 2, 3, 4)] * 3
    sets = [Steps(marked, 3.6, 5.0), Steps(marked, 8.0, 10.0, [0, 1]), Steps(marked, 8.5, 10.0)]
    recording = made(spotlights=lit, steps=sets)
    result = apply(recording, edit(
        tmp_path, spotlights={"a/spotlight1": {"remove": True}, "a/spotlight2": {"remove": True}},
        steps={"a/steps1": {"steps": [None, 1]}, "b/steps1": {"steps": [0, 7]},
               "b/steps2": {"remove": True}}))
    assert result.recording.spotlights == lit[1:]
    assert result.recording.steps == [Steps(marked, 3.6, 5.0, [None, 1]), sets[1]]
    assert result.skipped == ["spotlight 'a/spotlight2': 'a' has no spotlight2",
                              "steps 'b/steps1': step 2 is set to 7 s, but the set lasts 2.00 s"]
    assert [x.strip() for x in describe(recording, result).splitlines()
            if "/spotlight" in x or "/steps" in x] == [
        "+0.50  a/spotlight1: x 25, y 40, 1.50 s [removed]",
        "+0.60  a/steps1: 3 markers, 1.40 s, steps [null, 1] [edited]",
        "+0.00  b/spotlight1: x 2, y 4, 1.00 s",
        "+0.00  b/steps1: 3 markers, 2.00 s, steps [0, 1]",
        "+0.50  b/steps2: 3 markers, 1.50 s [removed]"]


def cut_up(tmp_path, *cuts, **changes):
    recording = made(**changes)
    return recording, apply(recording, edit(
        tmp_path, cuts=[{"from": a, "to": b} for a, b in cuts]))


def test_cuts_are_in_the_times_of_the_recording_whatever_else_is_cut(tmp_path):
    recording, result = cut_up(tmp_path, (9, 10), (0, 1), (4, 7), (12, 13))
    assert not result.skipped and result.recording == recording
    at = [result.clock.at(x.start) - recording.trim_start for x in recording.lines]
    assert at == pytest.approx([1, 3, 5.001])
    assert result.clock.at(recording.end) - recording.trim_start == pytest.approx(7)


@pytest.mark.parametrize("cut,message", [
    # line a is spoken from 2 to 4, b from 7 to 9 and c from 10 to 12
    ((3, 6), "the narration of 'a' (spoken from 2.00 to 4.00). To keep it, cut 4.00 to 6.00; "
             "to remove it, cut 2.00 to 6.00"),
    ((5, 8), "To keep it, cut 5.00 to 7.00; to remove it, cut 5.00 to 9.00"),
    ((3, 8), "'a' (spoken from 2.00 to 4.00) and 'b' (spoken from 7.00 to 9.00). To keep them, "
             "cut 4.00 to 7.00; to remove them, cut 2.00 to 9.00"),
    ((2.5, 3), "To keep it, end the cut by 2.00 or start it at 4.00; to remove it, "
               "cut 2.00 to 4.00"),
    ((3, 4), "To keep it, end the cut by 2.00 or start it at 4.00; to remove it, cut 2.00 to 4.00"),
    ((3, 4.01), "To keep it, end the cut by 2.00 or start it at 4.00"),
    ((2, 3), "To keep it, end the cut by 2.00 or start it at 4.00; to remove it, cut 2.00 to 4.00"),
    ((12, 13.5), "the recording ends at 13.00"),
    ((20, 30), "the recording ends at 13.00"),
    ((0, 13), "it would leave nothing of the video"),
])
def test_a_cut_that_cannot_be_made_is_left_out(tmp_path, cut, message):
    recording, result = cut_up(tmp_path, cut)
    assert len(result.skipped) == 1 and message in result.skipped[0]
    assert result.skipped[0].startswith(f"cuts number 1 ({cut[0]} to {cut[1]}): ")
    assert not result.cuts and not result.clock.cuts
    for a, b in [(4, 7), (2, 9)]:  # what the messages say does work
        assert not cut_up(tmp_path, (a, b))[1].skipped


def test_keeping_two_lines_with_no_gap_between_them(tmp_path):
    lines = [Line("a", "Alpha.", 3.0, 2.0), Line("b", "Beta.", 5.0, 2.0)]
    _, result = cut_up(tmp_path, (3, 5), lines=lines)
    assert "To keep them, end the cut by 2.00 or start it at 6.00" in result.skipped[0]


def test_times_can_be_copied_from_the_timeline_although_it_rounds_them(tmp_path):
    lines = [Line("a", "Alpha.", 3.004, 2.004), Line("b", "Beta.", 7.996, 2.0)]
    _, result = cut_up(tmp_path, (0, 2), (4.01, 7), (8.99, 13.01), lines=lines, end=14.006)
    assert not result.skipped
    assert result.clock.at(14.006) - 1 == pytest.approx(4, abs=0.04)


def test_timeline_shows_cuts_both_clocks_and_quiet_waits(tmp_path):
    lines = [Line("a", "Alpha.", 3.0, 2.0), Line("b", "Beta.", 11.0, 2.0),
             Line("c", "Gamma.", 13.5, 1.0)]
    recording, result = cut_up(
        tmp_path, (0, 1.5), (5, 9), (12.25, 14), lines=lines, end=17.0,
        slides=[slide("Open", 1.0, 2.9)],
        zooms=[Zoom(3.5, 0.7, IN), Zoom(5.5, 1.0, View()), Zoom(7.0, 0.5, IN)])
    assert describe(recording, result).splitlines() == [
        '   0.00  (start)',
        '         +0.00  (start)/slide1: title {"heading": "Open", "subtitle": ""}, 1.90 s '
        '[0.40 s left]',
        '   0.00  cut until 1.50, 1.50 s',
        '   2.00  a: "Alpha.", 2.00 s [0.50 in the video]',
        '         +0.50  a/zoom1: scale 2, x 480, y 270, seconds 0.7',
        '   4.00  quiet until 10.00, 6.00 s [2.00 s left]',
        '         +2.50  a/zoom2: scale 1, x 960, y 540, seconds 1 [0.50 s left]',
        '   5.00  cut until 9.00, 4.00 s',
        '         +4.00  a/zoom3: scale 2, x 480, y 270, seconds 0.5 [cut]',
        '  10.00  b: "Beta.", 2.00 s [4.50 in the video]',
        '  12.25  cut until 14.00, 1.75 s',
        '  12.50  c: "Gamma.", 1.00 s [cut]',
        '  13.50  quiet until 16.00, 2.50 s [2.00 s left]',
        '  16.00  (end) [8.77 in the video]']


def test_a_silent_slide_is_not_a_quiet_wait():
    plain = apply(made(slides=[]), edits.Edits(None))
    assert "quiet until 7.00, 3.00 s" in describe(made(slides=[]), plain)
    assert "quiet" not in describe(made(), apply(made(), edits.Edits(None)))


@pytest.fixture
def home(tmp_path, monkeypatch):
    for name in ("DEMOS_DIR", "THEMES_DIR", "MEDIA_DIR"):
        monkeypatch.setattr(paths, name, tmp_path / name)
    paths.DEMOS_DIR.mkdir()
    theme = paths.THEMES_DIR / "boxes"
    theme.mkdir(parents=True)
    # a caption's width shows how long its text is
    (theme / "theme.css").write_text(".caption { background: #0f0; color: #0f0; }")
    return tmp_path


@pytest.mark.parametrize("command", ["record", "render", "timeline"])
def test_a_mistake_stops_every_command_before_it_starts(home, monkeypatch, capsys, command):
    (paths.DEMOS_DIR / "shown.py").write_text("raise SystemExit('the script was run')")
    (paths.DEMOS_DIR / "shown.edits.json").write_text('{"cut": []}')
    old = paths.MEDIA_DIR / "demos" / "shown" / "shown.dry.mp4"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    monkeypatch.setattr(runner, "sync_playwright", lambda: pytest.fail("browser launched"))
    assert cli.main([command, "shown", "--dry-run"]) == 2
    out, err = capsys.readouterr()
    assert not out and "can't have 'cut'" in err and "Traceback" not in err
    assert old.read_bytes() == b"old" and not (old.parent / "error.txt").exists()


SCRIPT = """
NARRATION = [("one", {first!r}), ("two", "Short."), ("three", "End.")]
DEMO = {{"base_url": {url!r}, "theme": "boxes"}}
def setup(demo):
    demo.page.goto("/index.html")
    demo.page.evaluate('''() => {{
        document.body.innerHTML =
            '<i id=dot style="position: absolute; left: 400px; top: 400px">.</i>';
        document.documentElement.style.background =
            'linear-gradient(90deg, red 50%, blue 50%)';
    }}''')
def run(demo):
    demo.title("Hello", seconds=1)
    for key in ("one", "two", "three"):
        with demo.voiceover(key):
            if key == "one":
                demo.zoom(demo.page.locator("#dot"), ms=300)
        demo.pause(0.5)
"""


def frame(video, at, tmp_path):
    png = tmp_path / "frame.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{at:.3f}", "-i", str(video),
                    "-frames:v", "1", str(png)], check=True)
    return Image.open(png).convert("RGB")


def seen(video, recording, tmp_path):
    """For each line, 0.8 s in: how wide its caption is, and the color on the left of the page."""
    found = {}
    for line in recording.lines:
        image = frame(video, line.start - recording.trim_start + 0.8, tmp_path)
        row = [image.getpixel((x, 1080 - 56 - 12)) for x in range(1920)]
        r, _, b = image.getpixel((300, 200))
        found[line.key] = (sum(g > 150 and r < 120 and b < 120 for r, g, b in row),
                           "red" if r > b else "blue")
    return found


def test_edits_land_on_the_same_line_after_recording_again(home, site_url, capsys):
    script, out_dir = paths.DEMOS_DIR / "shown.py", paths.MEDIA_DIR / "demos" / "shown"
    video = out_dir / "shown.dry.mp4"

    def record(first):
        script.write_text(SCRIPT.format(first=first, url=site_url))
        assert cli.main(["record", "shown", "--dry-run"]) == 0
        recording = saved.load(out_dir / "recording.dry")
        return recording, seen(video, recording, home)

    def brightest_on_card():
        return max(high for _, high in frame(video, 0.5, home).getextrema())

    before, plain = record("Start here.")
    assert brightest_on_card() > 200
    assert {color for _, color in plain.values()} == {"red"}
    assert plain["two"][0] < 300
    (paths.DEMOS_DIR / "shown.edits.json").write_text(json.dumps({
        "captions": {"two": "A good deal longer than it was before"},
        "slides": {"(start)/slide1": {"component": "title", "settings": {"heading": ""}}},
        "zooms": {"one/zoom1": {"line": "two", "offset": 0.1, "x": 1440, "y": 540}},
        "add_zooms": [{"line": "three", "scale": 1, "seconds": 0.3}]}))

    def check_edited(recording, found):
        assert found["one"][1] == found["three"][1] == "red" and found["three"][0] < 300
        assert found["two"][0] > 400 and found["two"][1] == "blue"
        assert brightest_on_card() < 100  # no heading on it
        assert recording.lines[1].text == "Short."  # kept as it was recorded
        assert recording.slides[0].settings["heading"] == "Hello"
        assert recording.zooms[0].start < recording.lines[1].start and len(recording.zooms) == 1

    assert cli.main(["render", "shown", "--dry-run"]) == 0
    check_edited(before, seen(video, before, home))
    after, found = record("Start here, and this time take quite a lot longer about saying it.")
    assert after.lines[1].start > before.lines[1].start + 2
    check_edited(after, found)
    assert "warning" not in capsys.readouterr().err

    script.write_text(script.read_text().replace('"two"', '"new"'))
    assert cli.main(["record", "shown", "--dry-run"]) == 0  # still builds the video
    err = capsys.readouterr().err
    assert err.count("no narration line 'two'") == 2 and video.exists()
    assert cli.main(["timeline", "shown", "--dry-run"]) == 0
    out, err = capsys.readouterr()
    assert "new: " in out and "zoom: scale 1" in out and "[added]" in out
    assert err.count("no narration line 'two'") == 2


def test_theme_is_read_and_checked(tmp_path):
    assert edit(tmp_path, theme="acme").theme == "acme"
    assert edit(tmp_path, cuts=[]).theme is None
    for wrong in ("../acme", "", 3):
        with pytest.raises(EditsError, match="theme must be the name of a theme"):
            edit(tmp_path, theme=wrong)


def test_says_where_in_the_file_each_skipped_edit_is(tmp_path):
    cut = {"from": 2.5, "to": 3.5}
    result = apply(made(), edit(tmp_path, captions={"gone": "x"}, zooms={"b/zoom9": {"scale": 3}},
                                cuts=[cut]))
    assert sorted(at for _, at in result.reasons) == [
        ("captions", "gone"), ("cuts", cut), ("zooms", "b/zoom9")]
    assert len(result.skipped) == 3
