"""The diagram slide, measured in the browser at the moments a video would show it."""
import random

import pytest

from showrunner.components.component import ComponentError, find_component
from showrunner.themes.theme import Theme

BOXES = """Object.fromEntries([...document.querySelectorAll('.box')].map(x => {
    const r = x.getBoundingClientRect(); return [x.textContent, [r.left, r.top, r.right, r.bottom]]
}))"""
# points along each arrow, as they are on the screen
ARROWS = """[...document.querySelectorAll('path')].map(x => {
    const to = x.getScreenCTM(), length = x.getTotalLength();
    return Array.from({length: 201}, (_, i) => {
        const p = x.getPointAtLength(length * i / 200).matrixTransform(to); return [p.x, p.y] }) })"""
SHOWN = """[...document.querySelectorAll('%s')].map(x => +getComputedStyle(x).opacity)"""

BRANCHES = ["Browser -> API -> Queue -> Worker -> Email", "API -> Database", "Worker -> Database"]
LONG = ["Customer uploads a spreadsheet -> Validation service checks every row -> Authentication -> "
        "Background reconciliation worker -> Monthly report", "Customer uploads a spreadsheet -> "
        "Background reconciliation worker"]


def arrows_in(flow):
    """(from, to) in the order the slide draws them: by the box they lead to."""
    names, into = [], {}
    for line in flow:
        found = [x.strip() for x in line.split("->")]
        for name in found:
            if name not in names:
                names.append(name)
        for a, b in zip(found, found[1:]):
            if a not in into.setdefault(b, []):
                into[b].append(a)
    return [(a, b) for b in names for a in into.get(b, [])]


def check_layout(slide, flow):
    """Each arrow joins its two boxes from left to right, and nothing lies on a box."""
    boxes, lines = slide(6, BOXES), slide(6, ARROWS)
    wanted = arrows_in(flow)
    assert len(lines) == len(wanted)
    for (a, b), line in zip(wanted, lines):
        (_, top, right, bottom), (left, top2, _, bottom2) = boxes[a], boxes[b]
        assert line[0] == pytest.approx([right, (top + bottom) / 2], abs=1.5), (a, b)
        assert line[-1][1] == pytest.approx((top2 + bottom2) / 2, abs=1.5), (a, b)
        assert 0 < left - line[-1][0] < 20, (a, b)
        for l, t, r, bt in boxes.values():
            assert not any(l + 2 < x < r - 2 and t - 4 < y < bt + 4 for x, y in line), (a, b)
    placed = list(boxes.values())
    for i, (l, t, r, b) in enumerate(placed):
        for l2, t2, r2, b2 in placed[i + 1:]:
            assert min(r, r2) <= max(l, l2) or min(b, b2) <= max(t, t2)
    return boxes


@pytest.mark.parametrize("flow", [
    ["Browser -> API"], ["A -> B -> C -> D -> E"], BRANCHES, LONG,
    ["Upload -> Size", "Upload -> Type", "Upload -> Scan", "Upload -> Owner", "Size -> Done",
     "Type -> Done", "Scan -> Done", "Owner -> Done"],
    ["A -> B -> C -> D", "A -> C", "A -> D", "B -> D"], ["A -> B", "C -> D"],
    ["A -> X", "A -> Y", "B -> X", "B -> Y"]])
@pytest.mark.parametrize("light", [False, True])
def test_arrows_join_their_boxes_and_cross_none(at, acme, flow, light):
    check_layout(at("diagram", {"flow": flow, "heading": "How it works"},
                    theme=acme() if light else Theme()), flow)


def test_any_description_is_laid_out_cleanly_or_refused(at):
    pick, drawn = random.Random(14), 0
    for _ in range(60):
        names = "ABCDEFGH"[:pick.randint(2, 8)]
        flow = [f"{a} -> {b}" for i, a in enumerate(names) for b in names[i + 1:]
                if pick.random() < 0.3]
        if not flow:
            continue
        try:
            slide = at("diagram", {"flow": flow})
        except ComponentError as e:
            assert "too many to read" in str(e) or "4 is the most" in str(e)
            continue
        check_layout(slide, flow)
        drawn += 1
    assert drawn > 30


def test_a_chain_is_a_straight_row_and_a_branch_spreads(at):
    chain = at("diagram", {"flow": ["A -> B -> C"]})(6, BOXES)
    assert len({tuple(x[1::2]) for x in chain.values()}) == 1
    boxes = at("diagram", {"flow": ["A -> B", "A -> C"]})(6, BOXES)
    assert boxes["B"][3] < boxes["C"][1] and boxes["B"][0] == boxes["C"][0]
    middle = [(y + y2) / 2 for _, y, _, y2 in (boxes[x] for x in "BAC")]
    assert middle[1] == pytest.approx((middle[0] + middle[2]) / 2, abs=1)


def test_each_box_appears_in_turn_with_the_arrows_to_those_before_it(at):
    slide = at("diagram", {"flow": ["A -> B -> D", "A -> C -> D"]}, length=8)  # A, B, D, C
    shown = [(slide(t, SHOWN % ".box"), slide(t, SHOWN % "path"), slide(t, SHOWN % ".map i"))
             for t in (1, 3, 5, 7)]
    assert [x[0] for x in shown] == [[1, 0, 0, 0], [1, 1, 0, 0], [1, 1, 1, 0], [1, 1, 1, 1]]
    # A-B, B-D, C-D, A-C
    assert [x[1] for x in shown] == [[0, 0, 0, 0], [1, 0, 0, 0], [1, 1, 0, 0], [1, 1, 1, 1]]
    assert [x[2] for x in shown] == [x[1] for x in shown]
    assert slide(1, BOXES) == slide(7, BOXES)  # nothing moves to make room


def test_the_same_arrow_twice_and_other_ways_to_write_it_are_one(at):
    slide = at("diagram", {"flow": ["A -> B", "A-->B->C", " A  →  B "]})
    assert list(slide(6, BOXES)) == ["A", "B", "C"] and len(slide(6, ARROWS)) == 2


@pytest.mark.parametrize("flow,message", [
    ([], "at least one line"), (["Browser"], '"Browser" has no arrow; write what leads to what'),
    (["A -> "], "no name on one side"), (["A -> -> B"], "no name on one side"),
    (["A <- B"], "write every arrow as ->"), (["A => B"], "write every arrow as ->"),
    (["A -> B -> A"], "leads back to itself"), (["A -> A"], "leads back to itself"),
    (["API -> Queue", "Api -> Email"], '"API" and "Api" would be two boxes'),
    (["A -> B -> C -> D -> E -> F"], "6 boxes one after the other are too many to read, 5 is"),
    (["A -> " + x for x in "BCDEF"], "5 boxes, or arrows that pass them, would be above")])
def test_what_cannot_be_drawn_says_why(slide_browser, flow, message):
    page = slide_browser.new_page()
    with pytest.raises(ComponentError) as e:
        find_component("diagram").fill(page, {"flow": flow})
    page.close()
    assert "'diagram' slide: " in str(e.value) and message in str(e.value)


@pytest.mark.parametrize("flow", [BRANCHES, LONG])
@pytest.mark.parametrize("variables", [None, "", "--font: Verdana; --subtitle-size: 60px",
                                       "--heading-size: 130px; --card-align: left"])
def test_it_stays_inside_the_slide_and_clear_of_the_caption(at, draw, acme, flow, variables):
    theme = Theme() if variables is None else acme(variables)
    settings = {"flow": flow, "heading": "How an export works"}
    _, caption = draw("diagram", settings, theme)  # or it raises
    boxes = at("diagram", settings, theme=theme)(6, BOXES).values()
    assert all(139 <= left and right <= 1781 and top > 90 and bottom < caption
               for left, top, right, bottom in boxes)


@pytest.mark.parametrize("settings", [
    {"flow": ["A -> " + "x" * 60, "A -> B -> C -> D -> E"]},  # a word wider than its box
    {"flow": ["A -> " + "far too many words " * 9, *(f"A -> {x}" for x in "BCD")]},  # too high
    {"flow": ["A -> B"], "heading": "A heading that goes on and on " * 12}])
def test_text_that_does_not_fit_stops_with_an_error(draw, settings):
    with pytest.raises(ComponentError, match="'diagram'.*doesn't fit on the slide.*shorten it"):
        draw("diagram", settings)


def test_colors_follow_the_theme(at, acme):
    colors = """[getComputedStyle(document.querySelector('path')).stroke,
        getComputedStyle(document.querySelector('.map i')).backgroundColor,
        getComputedStyle(document.querySelector('.box')).borderColor,
        getComputedStyle(document.querySelector('.box')).color]"""
    blue, green = "rgb(36, 86, 230)", "rgb(0, 136, 0)"
    flow = {"flow": ["A -> B"]}
    assert at("diagram", flow, theme=acme())(6, colors) == [blue] * 3 + ["rgb(17, 17, 17)"]
    assert at("diagram", flow, theme=acme("--diagram-color: #080"))(6, colors)[:3] == [green] * 3


@pytest.mark.parametrize("align", ["left", "center", "right"])
def test_a_small_diagram_follows_the_card_align(at, acme, align):
    boxes = at("diagram", {"flow": ["A -> B"]}, theme=acme(f"--card-align: {align}"))(6, BOXES)
    left, right = boxes["A"][0], boxes["B"][2]
    assert {"left": left == pytest.approx(140, abs=1), "right": right == pytest.approx(1780, abs=1),
            "center": left + right == pytest.approx(1920, abs=1)}[align]
