"""screens: the W record, its notation, its layout as a drawing, and what the stage does with it."""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Sequence
from pathlib import Path
from typing import assert_never

import numpy as np
import pytest

from film import cast, direction, screens, story, words
from film.direction import (
    Dim,
    Direction,
    Draw,
    Exit,
    Hide,
    Hold,
    InstanceName,
    Light,
    LightInDiagram,
    Link,
    Mark,
    MemberId,
    Move,
    MoveInDiagram,
    PartName,
    Pose,
    PoseName,
    Show,
    Tint,
    Type,
    Write,
)
from film.pictures import stage


def _light(who: str, part: str, value: str = "", cue: direction.Cue = None) -> Light:
    return Light(InstanceName(MemberId(who)), PartName(part), value, cue=cue)


def _pose(who: str, pose: str, value: str = "", cue: direction.Cue = None) -> Pose:
    return Pose(InstanceName(MemberId(who)), PoseName(pose), value, cue=cue)


def _lights(changes: Sequence[Direction]) -> list[Light]:
    out: list[Light] = []
    for d in changes:
        match d:
            case Light():
                out.append(d)
            case (Pose() | Move() | Link() | Exit() | Type() | Mark() | Hold()
                  | Show() | Hide() | Dim() | LightInDiagram() | Draw()
                  | MoveInDiagram() | Tint() | Write()):
                pass
            case _ as never:
                assert_never(never)
    return out

PLAN = """T How a library loan is recorded
R The desk types the book's barcode into the loan screen, and the catalogue marks it out.
X barcode 31234000567 for patron 2207; due 2026-12-15
L paper
W desk | the loan screen at the front desk | windows
 title Library / Loans
 menu File, Edit, Patrons, Items, Help
 select branch | Central Library
 heading New loan
 tabs Loan, Return, Renew
 column
 field patron | Patron | | 2207
 field barcode | Item barcode
 field due | Due date | readonly
 column Notes
 grid holds | Holds | Title, Patron
W catalogue | the catalogue page in a browser | browser
 title Catalogue
 url catalogue.example.org/items/31234000567
 sidebar Search, *Items, Patrons
 buttons Edit, Check in
 heading The C Programming Language
 tabs *Details, History
 column
 message note | Cataloguer | Second edition / Shelf 005.13
 column Status
 prop status | Status | Available
H 1 Typing the barcode lends the book. | barcode | opens: the loan screen | closes: the catalogue showing it out
"""


def plan():
    return story.parse_plan(PLAN, 1)


def test_a_screen_is_a_cast_member_whose_parts_are_its_fields():
    p = plan()
    assert p.cast["desk"].size == "screen" and p.cast["desk"].poses == ("shown",)
    assert p.cast["desk"].parts == ("branch", "patron", "barcode", "due", "holds")
    assert p.cast["catalogue"].parts == ("url", "edit", "check_in", "note", "status")  # a browser's address bar too


def test_the_plan_writes_its_screens_back_as_it_read_them():
    p = plan()
    again = story.parse_plan(story.plan_text(p), 1)
    assert again.screens == p.screens and again.cast == p.cast


@pytest.mark.parametrize("line, why", [
    (" window x | y", "not a screen line"),
    (" field Bad | Label", "lower_snake"),
    (" field patron | Again", "named twice"),
    (" field odd | Odd | sparkly", "flags"),
])
def test_a_screen_line_that_is_not_the_notation_is_refused_with_its_reason(line, why):
    text = PLAN.replace(" field due | Due date | readonly\n", f" field due | Due date | readonly\n{line}\n")
    with pytest.raises(story.Refusal, match=why):
        story.parse_plan(text, 1)


def test_an_unknown_application_is_refused():
    with pytest.raises(story.Refusal, match="windows, browser, excel"):
        story.parse_plan(PLAN.replace("| windows", "| amiga"), 1)


def test_a_value_typed_into_a_screen_may_be_longer_than_a_drawn_members():
    p = plan()
    ch = "B a\nS We type the barcode.\n> desk.barcode (31234000567 for the second edition) @barcode\n"
    with pytest.raises(story.Refusal) as r:
        story.parse_chapter(ch, p, 1)
    assert "characters" not in str(r.value)  # refused for its length as a chapter, never for the value


def test_the_drawing_has_one_box_a_part_inside_the_window():
    p = plan()
    d = screens.drawing(p.screens["desk"])
    assert set(d.pivots) == {"", *p.cast["desk"].parts} and d.screen is p.screens["desk"]
    for part in p.cast["desk"].parts:
        x, y, w, h = stage._extent(d, part)
        assert 0 <= x and x + w <= d.box[2] and 0 <= y and y + h <= d.box[3]


def test_the_window_shows_its_real_labels_and_what_was_typed():
    s = plan().screens["desk"]
    plain = screens.svg(s, {})
    for label in ("Library / Loans", "Patrons", "Central Library", "New loan", "Item barcode", "Holds", "2207"):
        assert label in plain
    typed = screens.svg(s, {"barcode": ("31234000567", 1.0)}, lit="barcode", rest=0.5)
    assert "31234000567" in typed and 'opacity="0.500"' in typed
    half = screens.svg(s, {"barcode": ("31234000567", 0.5)})
    assert "312340" in half and "31234000567" not in half  # typed as it is said, not dropped in whole


def test_a_text_too_long_for_its_field_is_cut_with_an_ellipsis():
    cut = screens.fit("a" * 200, 100, 20)
    assert cut.endswith("…") and screens.advance(cut, 20) <= 100 < screens.advance(cut[:-1] + "a…", 20)
    assert screens.fit("short", 400, 20) == "short"
    assert screens.advance("W", 1000) == 991 and screens.advance("東", 10) == 10  # Geist's own advance; one it lacks, an em


def test_the_stage_keeps_what_was_typed_and_takes_the_camera_close_to_the_field():
    p = plan()
    drawings = {i: screens.drawing(s) for i, s in p.screens.items()}
    sent = lambda text, beat, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), beat)
    ch = story.Chapter(1, ("a", "b"), (
        sent("The desk opens a new loan.", 0, _light("desk", "patron", cue=1)),
        sent("We type the barcode in.", 0, _light("desk", "barcode", "31234000567", cue=3)),
        sent("The catalogue now shows it out.", 1, _light("catalogue", "status", "On loan", cue=3)),
    ))

    def speak(s):
        t, a, b = 0.0, [], []
        for w in s.words:
            a.append(t)
            t += 0.3
            b.append(t)
        return words.Spoken(np.zeros(int(t * words.RATE), np.float32), tuple(a), tuple(b))

    tl = stage.stage(ch, p, drawings, [speak(s) for s in ch.sentences], cast.look(p))
    desk = next(a for a in tl.tracks if a.id == "desk")
    assert [(part, v) for _, part, v in desk.fills] == [("barcode", "31234000567")]
    assert all(v == "" for *_, v in desk.points)  # a screen's value is typed in its field, never on a pill
    assert max(z for _, (_, _, z) in tl.camera) > stage.CLOSE  # a field is read close up
    end = stage.frame(tl, drawings, int((tl.sentences[1][1] + 0.5) * stage.FPS))
    assert "31234000567" in end


def test_a_beat_shows_at_most_two_screens():
    p = plan()
    p = story.parse_plan(PLAN.replace("H 1 Typing", """W third | a third window | excel
 title Book.xlsx
 row cell | Cell | | 1
H 1 Typing"""), 1)
    ch = ("B a\nS We open the desk.\n> desk.patron\nS Then the catalogue.\n> catalogue.status\n"
          "S Then the sheet.\n> third.cell\n")
    with pytest.raises(story.Refusal, match="at most 2"):
        story.parse_chapter(ch, p, 1)


def test_a_message_is_not_written_twice_when_a_sentence_types_what_it_already_says():
    s = plan().screens["catalogue"]
    assert screens.svg(s, {"note": ("Shelf 005.13", 1.0)}).count("Shelf 005.13") == 1
    assert "Reshelved today" in screens.svg(s, {"note": ("Reshelved today", 1.0)})


def _staged(*sentences):
    p = plan()
    drawings = {i: screens.drawing(s) for i, s in p.screens.items()}

    def speak(s):
        t, a, b = 0.0, [], []
        for w in s.words:
            a.append(t)
            t += 0.3
            b.append(t)
        return words.Spoken(np.zeros(int(t * words.RATE), np.float32), tuple(a), tuple(b))

    ch = story.Chapter(1, ("a",), tuple(sentences))
    return stage.stage(ch, p, drawings, [speak(s) for s in ch.sentences], cast.look(p)), drawings


def test_two_fields_pointed_at_in_one_sentence_are_both_ringed():
    sent = lambda text, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), 0)
    tl, drawings = _staged(sent("Both the patron and the barcode are needed here.",
                                _light("desk", "patron", cue=1), _light("desk", "barcode", cue=4)),
                           sent("Then the loan is made.", _pose("desk", "shown")))
    svg = stage.frame(tl, drawings, int((tl.sentences[0][1] - 0.1) * stage.FPS))
    assert svg.count(f'stroke-width="{stage.SCREEN_RING}"') == 2


def test_a_close_shot_on_a_field_shows_no_paper_past_the_windows_edge():
    sent = lambda text, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), 0)
    tl, _ = _staged(sent("The patron is already filled in.", _light("desk", "patron", cue=1)),
                    sent("The holds list is on the right.", _light("desk", "holds", cue=1)),
                    sent("Then the loan is made.", _pose("desk", "shown")))
    desk = next(a for a in tl.tracks if a.id == "desk")
    x, y, w, h = desk.home
    for _, (cx, cy, z) in tl.camera:
        vx, vy = stage.WIDTH / (2 * z), stage.HEIGHT / (2 * z)
        if z > 1.0 and 2 * vx < w:
            assert x - 0.5 <= cx - vx and cx + vx <= x + w + 0.5
        if z > 1.0 and 2 * vy < h:
            assert y - 0.5 <= cy - vy and cy + vy <= y + h + 0.5


def test_a_value_going_from_one_window_to_another_shows_both_fields_close():
    sent = lambda text, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), 0)
    tl, drawings = _staged(sent("The desk opens a new loan.", _light("desk", "patron", cue=1)),
                           sent("The catalogue shows the item.", _light("catalogue", "status", cue=1)),
                           sent("The barcode goes from the catalogue into the desk.",
                                _light("catalogue", "status", cue=1), _light("desk", "barcode", cue=6)),
                           sent("Then the loan is made.", _pose("desk", "shown")))
    pairs = [(t, aim) for t, aim in tl.camera if len(aim) == 2]
    assert len(pairs) == 1
    t0, (a, b) = pairs[0]
    assert tl.sentences[2][0] <= t0 and a[2] > 1.5 and b[2] > 1.5  # each field close, not the whole window
    svg = stage.frame(tl, drawings, int((tl.sentences[2][1] - 0.2) * stage.FPS))
    assert svg.count("<svg") == 3  # the frame and its two halves
    assert stage.frame(tl, drawings, int((tl.sentences[0][1] - 0.1) * stage.FPS)).count("<svg") == 1


def test_a_plain_column_of_fields_is_as_wide_as_it_needs_and_a_real_window_keeps_its_width():
    s = plan().screens["desk"]  # a grid beside its fields: kept at the application's width
    assert screens.drawing(s).box[2] == screens.W
    plain = dataclasses.replace(s, columns=(("", tuple(i for _, items in s.columns for i in items if i.kind == "field")),),
                                select=None)
    d = screens.drawing(plain)
    assert d.box[2] < screens.W * 0.7
    assert d.box[3] < 560  # no empty band under the last field
    for part in ("patron", "barcode", "due"):  # every field still inside the narrower window
        x, y, w, h = stage._extent(d, part)
        assert 0 <= x and x + w <= d.box[2]
    assert "2207" in screens.svg(plain, {}) and "Item barcode" in screens.svg(plain, {})


# The camera on screens: every field a sentence points at is read, and nothing is lit or shown where it cannot be seen.
# The scenes are the breakers' (~/drafts/studio-rewrite/build/break-polish), on the library-loan plan above.

def _speak(s):
    t, a, b = 0.0, [], []
    for w in s.words:
        a.append(t)
        t += 0.3
        b.append(t)
    return words.Spoken(np.zeros(int(t * words.RATE), np.float32), tuple(a), tuple(b))


def _film(text, plan_text=PLAN, cast_dir=None):
    """A chapter as a writer writes it (B, S and > lines; the chapter-level counts are not checked), staged at
    0.3 s a word: (chapter, timeline, drawings)."""
    p = story.parse_plan(plan_text, 1)
    beats, ss = [], []

    def fail(id_, why):
        raise story.Refusal(0, why, id_)
    for line in text.strip().splitlines():
        tag, body = line[0], line[2:]
        if tag == "B":
            beats.append(body)
        elif tag == "S":
            ss.append((body, story.split_words(body), [], len(beats) - 1))
        else:
            ss[-1][2].append(story._change(body, p, ss[-1][1], fail))
    ch = story.Chapter(1, tuple(beats), tuple(story.Sentence(t, w, (), tuple(c), b) for t, w, c, b in ss))
    drawings = {i: screens.drawing(s) for i, s in p.screens.items()}
    drawings.update({m: cast.parse_drawing((cast_dir / f"{m}.txt").read_text(), p.cast[m]) for m in p.cast if m not in p.screens}
                    if cast_dir else {})
    return ch, stage.stage(ch, p, drawings, [_speak(s) for s in ch.sentences], cast.look(p)), drawings


def _seen(svg, accent):
    """What a frame shows, in frame pixels: rings (box, opacity, view) and words (x, y, px, opacity, view, text);
    a view is the part of the frame something is drawn in, the whole frame or one half of a split."""
    import re
    import xml.etree.ElementTree as ET
    rings, texts = [], []

    def walk(el, m, op, view):
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "svg" and view:  # a half: its own view of the stage
            x, y, w, h = (float(el.get(k)) for k in ("x", "y", "width", "height"))
            vx, vy, vw, _ = map(float, el.get("viewBox").split())
            m, view = (w / vw, x - vx * w / vw, y - vy * w / vw), (x, y, w, h)
        for f, args in re.findall(r"(translate|scale)\(([^)]*)\)", el.get("transform", "")):
            v = [float(a) for a in args.split()]
            m = (m[0] * v[0], m[1], m[2]) if f == "scale" else (m[0], m[1] + m[0] * v[0], m[2] + m[0] * v[1])
        op *= float(el.get("opacity", 1))
        at = lambda a, b: (m[1] + m[0] * float(el.get(a, 0)), m[2] + m[0] * float(el.get(b, 0)))
        if tag == "rect" and el.get("stroke") == accent and el.get("rx") == str(stage.SCREEN_RING):
            sw = m[0] * stage.SCREEN_RING / 2
            x, y = at("x", "y")
            rings.append(((x - sw, y - sw, m[0] * float(el.get("width")) + 2 * sw, m[0] * float(el.get("height")) + 2 * sw), op, view))
        if tag == "text":
            texts.append((*at("x", "y"), m[0] * float(el.get("font-size")), op, view, "".join(el.itertext())))
        for c in el:
            walk(c, m, op, view or (0.0, 0.0, float(stage.WIDTH), float(stage.HEIGHT)))
    walk(ET.fromstring(svg), (1.0, 0.0, 0.0), 1.0, None)
    return rings, texts


def _inside(b, v, tol=1.0):
    return v[0] - tol <= b[0] and b[0] + b[2] <= v[0] + v[2] + tol and v[1] - tol <= b[1] and b[1] + b[3] <= v[1] + v[3] + tol


def _read(tl, drawings, t):
    """The rings lit at t that are wholly in their view, each with the type size of the words inside it."""
    rings, texts = _seen(stage.frame(tl, drawings, round(t * stage.FPS)), tl.look.colours["accent"])
    return [(b, min((px for x, y, px, op, v, _ in texts if v == view and _inside((x, y - 1, 1, 1), b)), default=0.0))
            for b, op, view in rings if op > 0.5 and _inside(b, view)]


TWO_WINDOWS = """B one
S The desk opens a new loan here.
> desk.patron @loan
S The catalogue shows the item status.
> catalogue.status @status
S The barcode goes from the catalogue into the desk.
> catalogue.status @barcode
> desk.barcode (31234000567) @desk
S Then the loan is made today.
> desk.shown
"""
SCENES = {
    "base": TWO_WINDOWS,
    # the catalogue arrives in the sentence that copies from it, while the desk makes room
    "arrive": """B one
S The desk opens a new loan here.
> desk.patron @loan
S We copy the status from the catalogue into the barcode.
> desk.barcode (31234000567) @copy
> catalogue.status @catalogue
S Then the loan is made today.
> desk.shown
""",
    # two sentences in a row from one window to the other
    "twice": TWO_WINDOWS.replace("S Then", """S And the note goes into the due date.
> catalogue.note @note
> desk.due (2026-12-15) @due
S Then"""),
    # two fields of one window, far apart
    "far": """B The desk opens a loan.
S The desk shows the loan screen now.
> desk.patron @desk
S Both the patron here and the holds list matter.
> desk.patron @patron
> desk.holds @holds
S Then the loan is made today.
> desk.due @loan
B rest
S The catalogue shows the item now.
> catalogue.status @item
""",
    # fields at the window's edges, one after another, and the other window in the same beat
    "edges": """B The desk.
S The branch is chosen up here first of all.
> desk.branch @chosen
S The holds list sits on the right side.
> desk.holds @list
S The catalogue has its status over here.
> catalogue.status @status
S And the due date is read only here.
> desk.due @read
S That is all for now here.
> desk.shown
""",
}


@pytest.mark.parametrize("name", sorted(SCENES))
def test_no_ring_is_lit_where_the_picture_does_not_show_it(name):
    _, tl, drawings = _film(SCENES[name])
    for i in range(0, round(tl.seconds * stage.FPS), 2):
        rings, _ = _seen(stage.frame(tl, drawings, i), tl.look.colours["accent"])
        cut = [(round(i / stage.FPS, 2), b, v) for b, op, v in rings if op > 0.05 and not _inside(b, v)]
        assert not cut, cut[:2]


@pytest.mark.parametrize("name", sorted(SCENES))
def test_every_field_a_sentence_points_at_is_read_close_while_it_is_said(name):
    ch, tl, drawings = _film(SCENES[name])
    for k, s in enumerate(ch.sentences[:-1]):
        (s0, s1), points = tl.sentences[k], _lights(s.changes)
        for c in points if len(points) == len(s.changes) else ():
            assert c.cue is not None
            onset = s0 + c.cue * 0.3
            a = next(a for a in tl.tracks if a.id == str(c.who))
            x, y, w, h = stage._extent(drawings[a.member], c.part)
            # read from when it is lit until the sentence ends, at some moment: its ring in view, its type readable;
            # one frame of start tolerance: step 1 passed on a single frame (250) only because banker's rounding
            # sampled half a frame before the ring's fade-in completed, and whole-frame starts move each of two
            # anchors by up to half a frame
            start = math.floor((onset + stage.FADE) * stage.FPS + stage.EPS) - 1
            end = math.ceil((s1 + stage.FADE) * stage.FPS - stage.EPS)
            ts = [i / stage.FPS for i in range(start, end)]
            assert any(any(px >= stage.SCREEN_TYPE for _, px in _read(tl, drawings, t)) for t in ts), (s.text, c.part)


def test_two_fields_of_one_window_near_each_other_are_both_in_view():
    _, tl, drawings = _film("""B one
S Both the patron and the barcode are needed here.
> desk.patron @patron
> desk.barcode @barcode
S Then the loan is made today.
> desk.shown
""")
    seen = _read(tl, drawings, tl.sentences[0][1] - 0.1)
    assert len(seen) == 2 and all(px >= stage.SCREEN_TYPE for _, px in seen)


def _halves(tl, drawings, t):
    return stage.frame(tl, drawings, round(t * stage.FPS)).count("<svg") - 1


def test_a_split_begins_when_both_windows_rest_and_ends_with_its_sentence():
    for name in ("base", "arrive"):
        ch, tl, drawings = _film(SCENES[name])
        k = next(k for k, s in enumerate(ch.sentences) if len({w for c in s.changes for w in story._who(c)}) == 2)
        s0, s1 = tl.sentences[k]
        split = [i / stage.FPS for i in range(round(tl.seconds * stage.FPS)) if _halves(tl, drawings, i / stage.FPS)]
        assert split and s0 - stage.GAP <= split[0] and split[-1] <= s1 + 0.1, name  # with its sentence, no longer
        for a in tl.tracks:  # every window at rest, wholly arrived, while it is shown in a half
            assert stage.place(a, split[0]) == stage.place(a, split[-1]) and stage.presence(a, split[0]) == 1.0, name


def test_a_split_never_shows_one_window_twice_or_at_two_scales():
    _, tl, drawings = _film(SCENES["base"])
    for i in range(0, round(tl.seconds * stage.FPS)):
        svg = stage.frame(tl, drawings, i)
        assert svg.count(">Library / Loans<") <= 1 and svg.count(">Catalogue<") <= 1, i / stage.FPS


def test_two_split_sentences_in_a_row_stay_split():
    ch, tl, drawings = _film(SCENES["twice"])
    s0, s1 = tl.sentences[2][1] - 0.2, tl.sentences[3][1] - 0.2  # from the end of the first through the second
    for j in range(round((s1 - s0) * stage.FPS)):
        svg = stage.frame(tl, drawings, round(s0 * stage.FPS) + j)
        assert svg.count("<svg") == 3 and svg.count(">Library / Loans<") == 1, s0 + j / stage.FPS  # only the halves


@pytest.mark.parametrize("variant", ["tall message", "two small windows", "last sentence"])
def test_a_split_is_taken_only_where_a_close_shot_would_be(variant):
    plan_text, text = PLAN, TWO_WINDOWS
    if variant == "tall message":  # a half would be under the close shot's floors
        long = " / ".join(f"Line {i} of the cataloguer's long note about this copy and its condition" for i in range(1, 15))
        plan_text, text = PLAN.replace("Second edition / Shelf 005.13", long), text.replace("catalogue.status @barcode", "catalogue.note @barcode")
    if variant == "two small windows":  # both fitted windows are readable on the whole stage
        plan_text = PLAN.split("W desk")[0] + """W desk | the loan form | windows
 title Loan
 field patron | Patron | | 2207
 field barcode | Barcode
W catalogue | the item form | windows
 title Item
 field status | Code | | 31234000567
 field note | State | | In
H 1 Typing the barcode lends the book. | barcode | opens: the loan screen | closes: the catalogue showing it out
"""
    if variant == "last sentence":
        text = text.split("S Then")[0]
    ch, tl, drawings = _film(text, plan_text)
    for k, s in enumerate(ch.sentences):
        for t in (tl.sentences[k][1] - 0.15,):
            if _halves(tl, drawings, t):
                assert variant != "last sentence"
                seen, svg = _read(tl, drawings, t), stage.frame(tl, drawings, round(t * stage.FPS))
                assert len(seen) == 2 and all(px >= stage.SCREEN_TYPE for _, px in seen), variant
                assert svg.count(">Loan<") <= 1 and svg.count(">Item<") <= 1, variant  # no window seen twice
                import re
                for w, vw in re.findall(r'<svg x="0" y="[\d.]+" width="(\d+)" height="[\d.]+" viewBox="[-\d.]+ [-\d.]+ ([\d.]+)', svg):
                    assert float(w) / float(vw) >= stage.NEAR, variant  # each half at least as close as a close shot


@pytest.mark.parametrize("form", ["W form | the patron's card form | windows\n title Patron card\n heading Patron\n field name | Name\n field card | Card number\n",
                                  "W form | the patron's card form | windows\n title Card\n field name | Name\n field card | No\n"])
def test_the_window_being_read_never_has_smaller_type_than_one_that_is_not_also_with_values_typed_into_it(form):
    ch, tl, drawings = _film("""B one
S The desk opens a new loan for the patron.
> desk.patron @patron
S The patron's card says her name.
> form.name (Margaret Hamilton-Featherstonehaugh, Esq) @name
S We type the barcode in at the desk.
> desk.barcode (31234000567) @barcode
S Both screens agree.
> desk.shown
> form.shown
B two
S The card number goes from the card into the desk.
> form.card (2207) @card
> desk.patron @desk
S And the name is on the card.
> form.name @name
S Done.
> desk.shown
""", PLAN.replace("H 1 Typing", form + "H 1 Typing"))
    for k, s in enumerate(ch.sentences):  # values typed into the quiet window, and the chapter's last sentence too
        about = {str(w) for c in s.changes for w in story._who(c)}
        if len(about) != 1:
            continue
        t = tl.sentences[k][1] - 0.1
        size = {a.id: screens.FONT * b[2] / drawings[a.member].box[2] for a, b, op in stage.scene(tl, t) if op > 0.05 and drawings[a.member].screen}
        assert all(size[w] >= v - 0.01 for w in about for v in size.values()), (s.text, size)


# A window that is one plain column of fields is as wide as everything it draws needs (breaker 2's windows).

NAME = "Margaret Hamilton-Featherstonehaugh, Esq"  # story.SCREEN_VALUE characters, as a person's name is typed
WINDOWS = {
    "one field": [" title Loans", " field a | Name"],
    "a list field": [" title Loans", " field a | Kind | list"],
    "chrome": [" title Library / Loans", " menu File, Edit, Patrons, Items, Reports, Window, Help", " select branch | Central Library",
               " buttons Save, Save and close, Print receipt", " tabs Loan, Return, Renew, Reservations", " field a | Name"],
    "words": [" title Loans", " heading New loan for a patron", " line A loan of up to four weeks, renewable twice if nobody waits",
              " note The patron has two items overdue since last month", " column Who borrows the item and until when",
              " section Borrower and the item that is being lent", " field a | Name"],
    "property": [" title Loans", " prop a | Status | Checked out to patron 2207 until 15 December", " field b | Name"],
    "capitals": [" title LIBRARY LOANS AND RETURNS AT THE CENTRAL DESK", " field a | NAME OF THE BORROWER"],
    "not latin": [" title 図書館", " heading 東京都千代田区丸の内一丁目九番二号グラン", " field a | 氏名"],
    "message": [" title Loans", " message a | Cataloguer | Second edition / Shelf 005.13", " field b | Name"],
}


def _window(lines):
    return screens.parse("w", "windows", lines)


@pytest.mark.parametrize("name", sorted(WINDOWS))
def test_everything_a_fitted_window_draws_is_inside_it(name):
    import re
    s = _window(WINDOWS[name])
    d = screens.drawing(s)
    lay = screens.laid(s)
    width = d.box[2]
    typed = {p: (NAME, 1.0) for p in s.parts if p != "branch"}
    svg = screens.svg(s, typed)
    for x, size, anchor, text in re.findall(r'<text x="([\d.-]+)" y="[\d.-]+" font-family="[^"]+" font-size="(\d+)" '
                                            r'font-weight="\d+" fill="[^"]+" text-anchor="(\w+)">([^<]*)</text>', svg):
        from html import unescape
        w = screens.advance(unescape(text), float(size))
        end = float(x) + (w / 2 if anchor == "middle" else w)
        assert end <= width - screens.PAD / 2, (name, text, end, width)
    for x, w in re.findall(r'<rect x="([\d.-]+)" y="[\d.-]+" width="([\d.]+)"', svg):
        assert float(x) + float(w) <= width + 0.05, (name, x, w, width)
    for p, (x, y, w, size, _) in lay.slots.items():  # a typed value of SCREEN_VALUE characters fits its field whole
        assert screens.advance(screens.fit(NAME, w, size), size) <= w and (p == "branch" or screens.fit(NAME, w, size) == NAME), (name, p)


def test_a_window_at_the_cap_is_written_in_whole_numbers_and_has_no_step_in_height():
    at_cap = _window([" title Loans", " field a | " + "A very long label " * 6])
    svg = screens.svg(at_cap, {})
    assert screens.drawing(at_cap).box[2] == screens.W  # the frame and the window's buttons as 045eb0d wrote them
    assert '<rect x="0" y="0" width="1600" height' in svg and 'x1="1470" y1="22"' in svg
    heights = []
    for n in range(1, 60):  # labels growing a character at a time, past the cap
        d = screens.drawing(_window([" title Loans", " field a | " + "x" * n, " field b | Due"]))
        heights.append((d.box[2], d.box[3]))
    assert heights[-1][0] == screens.W and heights[0][0] < screens.W
    assert all(abs(h1 - h0) < 12 for (_, h0), (_, h1) in zip(heights, heights[1:])), heights


def _with_windows(n_screens, n_drawn):
    extra = "".join(f"W shelf{i} | a shelf list | windows\n title Shelf {i}\n column\n field row | Row\n" for i in range(n_screens - 2))
    drawn = "".join(f"C cart{i} | a book cart | cart | idle | small\n" for i in range(n_drawn))
    return PLAN.replace("H 1 ", extra + drawn + "H 1 ")


def test_screens_are_counted_apart_from_the_drawn_cast():
    p = story.parse_plan(_with_windows(4, 2), 1)
    assert len(p.screens) == 4 and len(p.cast) == 6
    story.parse_plan(_with_windows(6, 2), 1)  # eight members, two of them drawn
    with pytest.raises(story.Refusal, match="7 drawn cast members and code blocks \\(its 2 screens counted apart\\)"):
        story.parse_plan(_with_windows(2, 7), 1)
    with pytest.raises(story.Refusal, match="at most 6"):
        story.parse_plan(_with_windows(7, 0), 1)


# Claim 4, narrowed, measured by the rasteriser the frames are drawn with (resvg, its own shaping), not by
# screens.advance: ordinary text of SCREEN_VALUE characters fits whole; anything wider is cut and stays inside.

def _ink(svg_text, width=1920):
    """The rightmost column the rasteriser inks for one <text> element drawn alone, at the screen's own size."""
    import shutil
    import subprocess
    if not shutil.which("film-raster"):
        pytest.skip("film-raster is not on PATH: run inside the flake's visually-explain shell")
    from film.pictures import frames
    doc = (f'<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">{svg_text}</svg>').encode()
    out = subprocess.run(["film-raster", str(frames.FONTS), "--rgba"], input=len(doc).to_bytes(4, "little") + doc,
                         capture_output=True, check=True).stdout
    alpha = np.frombuffer(out, np.uint8).reshape(1080, 1920, 4)[:, :, 3]
    cols = np.nonzero(alpha.max(axis=0) > 40)[0]
    return int(cols.max()) + 1 if len(cols) else 0


def _element(svg, text):
    import re
    from html import escape
    return re.search(rf'<text [^>]*>{re.escape(escape(text))}</text>', svg)[0]


@pytest.mark.parametrize("value", [NAME, "Ingrid Bergström-Lindqvist, Malmö 211 18",
                                   "MOHAMMED ABDULWAHAB AL-MAMOUN WOODWARD M", "+1 111 111 1111 1111 1111 1111 1111 11",
                                   "1111111111111111111111111111111111111111", "from -> to <- back <-> again --> now",
                                   "東京都千代田区丸の内一丁目九番二号グラントウキョウノースタワー"])
def test_a_value_of_ordinary_text_fits_whole_and_a_wider_one_is_cut_by_its_true_measure(value):
    for lines in (WINDOWS["one field"], WINDOWS["a list field"], [" title Loans", " select a | Central", " field b | Name"]):
        s = _window(lines)
        lay = screens.laid(s)
        for part, (x, y, w, size, _) in lay.slots.items():
            shown = screens.fit(value, w, size, screens.family(value))
            assert len(shown) <= len(value) and (part == "a" and s.select or shown == value or value != NAME)
            ink = _ink(_element(screens.svg(s, {part: (value, 1.0)}), shown))
            assert ink <= x + w + 1, (part, value, shown, ink, x + w)


def test_no_text_a_window_draws_runs_past_its_box_as_the_rasteriser_draws_it():
    import re
    s = _window([" title Loans", " field n | 1234567890123456789012345678", " field b | Name"])
    lay, svg = screens.laid(s), screens.svg(s, {})
    label = next(t for t in re.findall(r'<text [^>]*>([^<]*)</text>', svg) if t.startswith("1234"))
    assert _ink(_element(svg, label)) <= lay.slots["n"][0] - 10  # a label of digits, in Geist, ends before its input
    for url in ("https://library.example.org/circulation/loans/2207/renewals/history/2024",
                "https://library.example.org/" + "circulation/" * 20):
        s = _window([" title Mail", f" message m | Ann | See {url} for the history"])
        d, svg = screens.drawing(s), screens.svg(s, {})
        for row in re.findall(r'<text [^>]*font-size="20"[^>]*>([^<]*)</text>', svg):  # the message's lines
            assert _ink(_element(svg, row)) <= d.box[2] - screens.PAD / 2, (row, d.box[2])


def test_fit_never_returns_more_than_it_was_given_and_measures_in_the_family_it_draws():
    for text in ("11111111", "+1 111 111 1111", "W", "Loans"):
        for width in (1, 30, 60, 90):
            font = screens.family(text)
            cut = screens.fit(text, width, 21, font)
            assert len(cut) <= len(text) and (cut == text or screens.advance(cut, 21, font) <= width or len(cut) == 1)


def test_a_font_that_cannot_be_read_is_named_in_a_clear_message(tmp_path, monkeypatch):
    (tmp_path / "Geist-SemiBold.otf").write_bytes(b"OTTO" + bytes(200))
    monkeypatch.setattr(screens, "FONTS", tmp_path)
    screens._advances.cache_clear()
    try:
        with pytest.raises(ValueError, match="cannot be measured"):
            screens._advances()
    finally:
        screens._advances.cache_clear()


def test_a_film_of_windows_alone_has_the_same_least_count_and_the_message_says_what_was_counted():
    one = "".join(l + "\n" for l in PLAN.split("W catalogue")[0].splitlines()) + PLAN[PLAN.index("H 1 "):]
    with pytest.raises(story.Refusal, match="1 cast members, code blocks and screens in all; a film has at least 2"):
        story.parse_plan(one, 1)
    assert len(story.parse_plan(PLAN, 1).screens) == 2  # two windows and nothing drawn: a film


FRIDGE = Path(__file__).parent / "fixtures" / "fridge"


def _beside(n):
    """A beat that names n of the fridge's drawings and reads two windows: (plan text, chapter text)."""
    base = (FRIDGE / "plan.txt").read_text().split("\nH ")[0]
    plan = base + "\n" + "".join(f"W win{i} | window {i} | windows\n title W{i}\n field f{i} | Field {i}\n" for i in range(2)) + \
        "H 1 The refrigerant boils and the loop goes round. | refrigerant | opens: a box | closes: the loop\n"
    p = story.parse_plan(plan, 1)
    ids = [m for m in p.cast if m not in p.screens][:n]
    text = "B one\n" + "".join(f"S This one is here now.\n> {m}.{p.cast[m].poses[-1]}\n" for m in ids) + \
        "S The first window shows a field.\n> win0.f0 (2207) @window\nS And the second window shows another.\n> win1.f1 @window\n" + \
        "".join(f"S This one changes again.\n> {m}.{p.cast[m].poses[0]}\n" for m in ids) + \
        "".join(f"B {b}\nS And so it goes on.\n> {ids[0]}.{p.cast[ids[0]].poses[j]}\n" for j, b in enumerate(("two", "three")))
    return plan, text


def test_a_beat_that_reads_a_window_names_few_enough_drawings_beside_it_for_the_window_to_be_read():
    plan, text = _beside(story.MOST_BESIDE + 1)
    with pytest.raises(story.Refusal) as r:
        story.parse_chapter(text, story.parse_plan(plan, 1), 1)
    assert f"beside 5 drawn members and code blocks" in str(r.value) and f"names at most {story.MOST_BESIDE}" in str(r.value)
    plan, text = _beside(story.MOST_BESIDE)  # the most it allows, and the windows are read at 18 px
    ch, tl, drawings = _film(text, plan, cast_dir=FRIDGE / "cast")
    for k, s in enumerate(ch.sentences):
        who = story._who(s.changes[0])
        if who and str(who[0]).startswith("win"):
            t = tl.sentences[k][1] - 0.1
            aim = stage.camera(tl, t)
            a, b = next((a, b) for a, b, _ in stage.scene(tl, t) if a.id == str(who[0]))
            z = aim[2] if len(aim) == 3 else min(v[2] for v in aim)
            assert screens.FONT * b[2] / drawings[a.member].box[2] * z >= stage.SCREEN_TYPE - 0.05, s.text


@pytest.mark.parametrize("look", ["night | calm", "cut | calm", "words | ice", "paper | calm", "paper"])
def test_a_close_shot_of_a_window_keeps_the_looks_own_ground(look):
    """A dark film stays dark: closing in on a window, the ground is the look's own paper on every frame, in every
    look (the coordinator's decision: the ground is not turned light for the frozen test's reader, whose mid-zoom
    reading is reported to its writer). The film has close shots of its windows, and still declares them."""
    import re
    from test_legible import speak
    root = Path(__file__).parent / "fixtures" / "loan"
    p = story.parse_plan((root / "plan.txt").read_text().replace("L paper\n", f"L {look}\n"), 1)
    ch = story.parse_chapter((root / "ch1.txt").read_text(), p, 1)
    d = {i: screens.drawing(p.screens[i]) for i in p.screens}
    tl = stage.stage(ch, p, d, [speak(s) for s in ch.sentences], cast.look(p))
    paper, closes = tl.look.colours["paper"], 0
    for i in range(0, round(tl.seconds * stage.FPS), 5):
        aim = stage.camera(tl, i / stage.FPS)
        svg = stage.frame(tl, d, i)
        assert re.search(r'<rect width="1920" height="1080" fill="(#\w+)"/>', svg)[1] == paper, (look, i)
        assert "#ECEEF0" not in svg  # the desk it once turned to
        closes += len(aim) == 3 and aim[2] > 1.15
    assert closes > 0 and stage.standing(tl, d)


def test_every_new_look_keeps_a_windows_outline_30_grey_levels_off_its_ground():
    """Breaker 1, round two: the paper browser's outline stepped 24.5 grey levels off the darkest tinted paper, as the
    frozen test reads a frame (limited range, 219 of 255 levels), against its 24. In every look a plan names now, every
    corner of its variation and every application, read or quiet, the step is 30 or more. The old paper (a plan from
    before) keeps its 25.6."""
    import test_cast
    a = stage.Actor("w", "w", "drawing", (0, 0, 1, 1), -10.0, 100.0)
    for name, lk in test_cast.every_look("paired"):
        for app in screens.APPS:
            for op, level in ((1.0, 1.0), (lk.quiet, 0.0)):
                step = stage.outline_step(lk, app, a, 1.0, op, level) * 219 / 255
                assert step >= (25.5 if name == "paper" else 30), (name, app, op, level, round(step, 1))


def test_a_window_on_a_dark_ground_is_set_back_under_a_veil_and_keeps_its_outline():
    """On a dark ground a window keeps its own light interior: quiet, or beside a field being read, it is drawn
    whole under a veil of the ground's lightness, never faded into the ground (which made a grey slab). Its frame
    stands off the ground by more than stage.OUTLINE grey levels, read or quiet, in every dark look and extreme;
    a light ground fades it as before."""
    import test_cast
    a = stage.Actor("desk", "desk", "drawing", (0, 0, 100, 60), -10.0, 100.0)
    for name, lk in test_cast.every_look("paired"):
        if not stage.dark(lk):
            assert name.startswith("paper")
            continue
        assert stage.veils(a, 1.0, 1.0, 1.0, lk) == (1.0, stage.VEIL_POINTED, 0.0)  # read: the rest a little set back
        assert stage.veils(a, 1.0, lk.quiet, 0.0, lk) == pytest.approx((1.0, 0.0, stage.VEIL_QUIET))  # quiet: whole, veiled
        for app in screens.APPS:
            for op, level in ((1.0, 1.0), (lk.quiet, 0.0)):
                assert stage.outline_step(lk, app, a, 1.0, op, level) >= stage.OUTLINE, (name, app, op, level)
    p, s = plan(), plan().screens["desk"]
    night = cast.look(p, "night")
    quiet = screens.svg(s, {}, veil=("#010203", 0.0, stage.VEIL_QUIET))
    assert "<g opacity" not in quiet and quiet.endswith(f'fill="#010203" opacity="{stage.VEIL_QUIET:.3f}"/>')
    assert quiet.startswith(screens.svg(s, {}))  # the window whole, as the application has it, then the veil
    assert stage.dark(night) and not stage.dark(cast.look(p, "paper"))


# Close, and whole: the text a sentence is about is never cut, by its field or by the frame.

TALK = " column Talk\n message chat | Desk | Ask at the counter\n"  # a third column: each field narrower, so a value wraps


@pytest.mark.parametrize("value, more", [("12", ""), ("2026-12-15 at noon", ""), (NAME, ""), (NAME, TALK)])
def test_a_pointed_fields_text_is_whole_inside_its_field_and_the_frame_at_its_sentence(value, more):
    """A short field (room for a day) given a short, a medium and a long value, and a long one in a narrow
    column: the field grows to it or sets it on more lines, and the still shows every character of it inside
    the ringed field, inside the view, at no less than the least type, with no ellipsis."""
    p = story.parse_plan(PLAN.replace(" field due | Due date | readonly\n", " field due | Due date | short\n")
                         .replace(" column Notes\n", more + " column Notes\n"), 1)
    drawings = {i: screens.drawing(s) for i, s in p.screens.items()}
    sent = lambda text, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), 0)
    ch = story.Chapter(1, ("a",), (sent("The due date is typed in here.", _light("desk", "due", value, cue=1)),
                                   sent("Then the loan is made.", _pose("desk", "shown"))))
    tl = stage.stage(ch, p, drawings, [_speak(s) for s in ch.sentences], cast.look(p))
    at, i = stage.still(tl, 0)
    rings, texts = _seen(stage.frame(at, drawings, i), tl.look.colours["accent"])
    ring, _, view = next(r for r in rings if r[1] > 0.5)
    lines = [(x, y, px, t) for x, y, px, op, v, t in texts if v == view and _inside((x, y - 1, 1, 1), ring)
             and t.replace(" ", "") in value.replace(" ", "")]
    assert "".join(t for *_, t in lines).replace(" ", "") == value.replace(" ", "")
    for x, y, px, t in lines:
        box = (x, y - 0.75 * px, screens.advance(t, px, screens.family(t)), px)
        assert "…" not in t and _inside(box, ring) and _inside(box, view) and px >= stage.SCREEN_TYPE - 0.01, (t, box, ring, px)
    if more:
        assert len(lines) > 1  # set on more lines in a narrow column, never cut
    if value == "12":
        assert drawings["desk"].screen is p.screens["desk"]  # it fits: the very window it was


def test_a_settled_close_shot_cuts_no_word_of_its_window_at_the_frames_edge():
    """Once the camera has come to rest on a field, every word of the window is wholly in the frame or wholly
    out of it, the pointed field's own label among those in it."""
    sent = lambda text, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), 0)
    tl, drawings = _staged(sent("The patron is already filled in here, as it was before the loan was opened.",
                                _light("desk", "patron", cue=1)),
                           sent("Then the loan is made.", _pose("desk", "shown")))
    t, aim = next((t, aim) for t, aim in tl.camera if aim[2] > 1.0)
    _, texts = _seen(stage.frame(tl, drawings, round((t + stage.CAMERA + 0.1) * stage.FPS)), tl.look.colours["accent"])
    view = (0.0, 0.0, float(stage.WIDTH), float(stage.HEIGHT))
    shown = [(x, y - 0.75 * px, screens.advance(w, px), px, w) for x, y, px, op, v, w in texts if op > 0.05 and w.strip()]
    assert any(w == "Patron" for *_, w in shown)
    for x, y, w, h, word in shown:
        out = x + w <= 0 or x >= view[2] or y + h <= 0 or y >= view[3]
        assert out or _inside((x, y, w, h), view, tol=2.0), word


def _uncut(tl, drawings, t):
    """The words of a frame the frame's edge cuts, as the frame draws them."""
    _, texts = _seen(stage.frame(tl, drawings, round(t * stage.FPS)), tl.look.colours["accent"])
    out = []
    for x, y, px, op, v, w in texts:
        b = (x, y - 0.75 * px, screens.advance(w, px), px)
        if op > 0.05 and w.strip() and not (b[0] + b[2] <= 0 or b[0] >= stage.WIDTH or b[1] + b[3] <= 0 or b[1] >= stage.HEIGHT) \
                and not _inside(b, (0.0, 0.0, float(stage.WIDTH), float(stage.HEIGHT)), tol=2.0):
            out.append(w)
    return out


def test_a_settled_shot_of_a_wrapped_value_cuts_none_of_its_lines():
    p = story.parse_plan(PLAN.replace(" column Notes\n", TALK + " column Notes\n")
                         .replace(" field due | Due date | readonly\n", " field due | Due date | short\n"), 1)
    drawings = {i: screens.drawing(s) for i, s in p.screens.items()}
    sent = lambda text, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), 0)
    ch = story.Chapter(1, ("a",), (sent("The due date is typed in here, all of it, slowly and with care, as said.",
                                        _light("desk", "due", NAME, cue=1)),
                                   sent("Then the loan is made.", _pose("desk", "shown"))))
    tl = stage.stage(ch, p, drawings, [_speak(s) for s in ch.sentences], cast.look(p))
    assert len(dict(drawings["desk"].screen.holds)) == 1 and drawings["desk"].screen != p.screens["desk"]
    t, aim = next((t, aim) for t, aim in tl.camera if len(aim) == 3 and aim[2] > 1.0)
    assert _uncut(tl, drawings, t + stage.CAMERA + 0.05) == []


def test_the_closest_clean_view_is_found_by_shifting_where_widening_alone_fails():
    """A word straddles the left edge of the view centred on the field; at this zoom, the least, a view shifted
    right still holds the whole field and cuts nothing, and it is the one taken."""
    hb, core, word = (0.0, 0.0, 4000.0, 2000.0), (1800.0, 900.0, 200.0, 60.0), (1350.0, 900.0, 100.0, 30.0)
    cx, cy, z = stage._read_close(2.0, 2.0, stage.HEIGHT, hb, core, [word, (1810.0, 910.0, 150.0, 30.0)], [])
    vx, vy = stage.WIDTH / 4, stage.HEIGHT / 4
    assert z == 2.0 and not stage._cut(word, cx, cy, vx, vy) and cx - vx <= core[0] and core[0] + core[2] <= cx + vx
    assert stage._read_close(2.0, 2.0, stage.HEIGHT, hb, (0.0, 0.0, 3000.0, 60.0), [], []) is None  # the field fits no view


def test_a_value_wider_than_any_window_is_refused_with_its_length_and_what_fits():
    long = "x" * 150
    with pytest.raises(story.Refusal, match=r"150 characters, longer than one line across the window holds: the first 116 of them fit"):
        story.parse_plan(PLAN.replace(" field patron | Patron | | 2207", f" field patron | Patron | | {long}"), 1)
    n = screens.fits(long, screens.FONT, screens.LONGEST)
    assert screens.advance(long[:n], screens.FONT) <= screens.LONGEST < screens.advance(long[:n + 1], screens.FONT)
    assert screens.fits("W" * story.SCREEN_VALUE, screens.FONT, screens.LONGEST) == story.SCREEN_VALUE  # a typed value always fits


def test_a_part_is_laid_out_for_its_widest_value_by_measure_the_plans_own_among_them():
    p = story.parse_plan(PLAN.replace(" field patron | Patron | | 2207", " field patron | Patron | short | " + "red fox " * 6)
                         .replace(" field due | Due date | readonly\n", " field due | Due date | short\n"), 1)
    d = {"desk": screens.drawing(p.screens["desk"])}
    stage._grow([_light("desk", "patron"), _light("desk", "patron", "x")], p, d)
    assert dict(d["desk"].screen.holds) == {"patron": ("red fox " * 6).strip()}
    d = {"desk": screens.drawing(p.screens["desk"])}
    stage._grow([_light("desk", "due", "i" * 36), _light("desk", "due", "W" * 18)], p, d)
    assert dict(d["desk"].screen.holds) == {"due": "W" * 18}


def test_every_line_a_held_part_draws_is_inside_its_own_box_and_the_window():
    """Long values pointed at in every kind of part, in a narrow column and a wide one: each line of each
    held part's value lies inside that part's box and inside the window. A grid's cell and the select are not
    held: they cut as before, inside their own room."""
    import re
    from xml.sax.saxutils import unescape
    p = story.parse_plan(PLAN.replace(" column Notes\n", TALK + " column Notes\n").replace(
        " field due | Due date | readonly\n", " field due | Due date | short\n prop shelf | Shelf | 005.13\n"), 1)
    long = {"patron": NAME, "due": "W" * 30, "chat": "note " * 12, "shelf": "a" * 60, "holds": NAME, "branch": NAME}
    s = screens.grown(p.screens["desk"], {k: [v] for k, v in long.items()})
    assert set(dict(s.holds)) == {"patron", "due", "chat", "shelf"}
    lay = screens.laid(s)
    for part, v in dict(s.holds).items():
        svg = screens.svg(s, {part: (v, 1.0)})
        lines = [(float(x), float(y), float(z), unescape(t)) for x, y, z, t in re.findall(
            r'<text x="([\d.]+)" y="([\d.]+)" font-family="[^"]+" font-size="([\d.]+)" font-weight="500"[^>]*>([^<]*)</text>', svg) if t.replace(" ", "") in v.replace(" ", "")]
        assert lines and "".join(t for *_, t in lines).replace(" ", "") == v.replace(" ", ""), part
        for x, y, size, t in lines:
            box = (x, y - 0.75 * size, screens.advance(t, size, screens.family(t)), size)
            assert _inside(box, lay.boxes[part]) and _inside(box, (0, 0, lay.width, lay.height)), (part, t, box, lay.boxes[part])


@pytest.mark.parametrize("plan_file, chapter_file", [("loan/plan.txt", "loan/ch1.txt"), ("windows/run1-plan.txt", "windows/run1-ch1.txt"),
                                                     ("windows/run3-plan.txt", "windows/run3-ch1.txt")])
def test_a_fixture_whose_pointed_texts_fit_keeps_the_very_same_windows(plan_file, chapter_file):
    """Every window in the fixtures shows its pointed texts whole already, so the stage keeps each drawing as
    it was: the same Screen, laid out the same, so every frame is the same frame."""
    root = Path(__file__).parent / "fixtures"
    p = story.parse_plan((root / plan_file).read_text(), 1)
    changes, words_ = [], ()
    for line in (root / chapter_file).read_text().splitlines():
        if line.startswith("S "):
            words_ = story.split_words(line[2:])
        elif line.startswith("> "):
            changes.append(story._change(line[2:], p, words_, lambda id_, why: pytest.fail(why)))
    drawings = {i: screens.drawing(s) for i, s in p.screens.items()}
    kept = dict(drawings)
    stage._grow(changes, p, drawings)
    assert any(c.who.member in p.screens for c in _lights(changes))
    assert all(drawings[i] is kept[i] for i in kept)


def _strip_zero_opacity(svg: str) -> str:
    """Delete ONLY elements whose own `opacity` attribute is zero, preserving order and all other bytes."""
    import re
    tag_re = re.compile(r"<(/?)([A-Za-z_][\w:.-]*)([^>]*?)(/?)>")
    op_re = re.compile(r'(?<![\w-])opacity="([^"]+)"')
    out, pos, skip = [], 0, 0
    for m in tag_re.finditer(svg):
        closing, attrs, self_closing = m.group(1), m.group(3), m.group(4)
        if skip > 0:
            if closing:
                skip -= 1
                if skip == 0:
                    pos = m.end()
            elif not self_closing:
                skip += 1
            continue
        if not closing and (om := op_re.search(attrs)) is not None:
            try:
                if float(om.group(1)) == 0.0:
                    out.append(svg[pos:m.start()])
                    if self_closing:
                        pos = m.end()
                    else:
                        skip = 1
            except ValueError:
                pass
    if skip == 0:
        out.append(svg[pos:])
    return "".join(out)


def _step1_screen(a: stage.Actor, t: float, box, op: float, d: cast.Drawing, look: cast.Look, k: float, sight) -> str:
    """Verbatim step-1 (248b121) stage._screen for regression comparison of zero-weight point layering."""
    values = {}
    for s, part, text in a.fills:
        if t >= s:
            values[part] = (text, min(1.0, (t - s) / stage.TYPE_FIELD))
    points = {}
    for s, e, p, _ in a.points:
        if s - stage.FADE < t < e + stage.FADE:
            points[p] = max(points.get(p, 0.0), stage._window(t, s, e))
    level = max(points.values(), default=0.0)
    rest = 1 - (1 - stage._pointed(look)) * level
    at = f'translate({box[0]:.2f} {box[1] + stage.RISE * (1 - stage.ease((t - a.enter) / stage.ENTER)):.2f}) scale({k:.4f})'
    if stage.dark(look):
        op, over_rest, over_all = stage.veils(a, t, op, level, look)
        patch = tuple((x - stage.PATCH, y - stage.PATCH, w + 2 * stage.PATCH, h + 2 * stage.PATCH, u) for p, u in points.items()
                      for x, y, w, h in [stage._extent(d, p)]) if "strong" in look.ways else ()
        window = screens.svg(d.screen, values, tuple(points), veil=(cast.veil(look.colours["paper"]), over_rest, over_all),
                             **({"patch": patch} if patch else {}))
    else:
        window = screens.svg(d.screen, values, tuple(points), rest)
    out = [f'<g opacity="{op:.3f}" transform="{at}">{window}</g>']
    for part, u in points.items():
        x, y, w, h = stage._extent(d, part)
        r = stage.SCREEN_RING
        x, y, w, h = box[0] + x * k - r, box[1] + y * k - r, w * k + 2 * r, h * k + 2 * r
        u *= stage.ease(min(x - sight[0], y - sight[1], sight[0] + sight[2] - x - w, sight[1] + sight[3] - y - h) / (4 * r))
        if "underline" in look.ways:
            ink = stage._accent_on(look.colours.get("field", look.colours["accent"]), screens.PALETTES[d.screen.app]["body"])
            said = screens.words_at(d.screen, values, part)
            if said is not None:
                wx, wy, ww, size = said
                out.append(stage._underline(box[0] + wx * k, box[1] + (wy + 0.22 * size) * k, ww * k, r, ink, op * u,
                                            stage._drawn(a.points, part, t), f"{a.id}.{part}"))
                continue
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" fill="none" '
                   f'stroke="{look.colours.get("field", look.colours["accent"])}" stroke-width="{r}" opacity="{op * u:.3f}"/>')
    return "".join(out)


@pytest.mark.parametrize("case", ["desk_pre_fade", "desk_expired_with_active", "excel_row_order"])
@pytest.mark.parametrize("ways", [(), ("strong",)])
def test_screen_zero_weight_points_preserve_step1_layering_and_dimming(case, ways):
    """Brief 27 #5 (review 26 finding 1): zero-weight screen points inside (s-FADE, e+FADE) keep step 1's
    `lit` membership, DOM layering, and dimming escape; only zero-opacity rings/patches may be omitted."""
    if case == "excel_row_order":
        p = story.parse_plan(
            PLAN.replace("L paper", "L night | calm").replace(
                "H 1 Typing",
                "W sheet | a spreadsheet | excel\n title Book.xlsx\n row r1 | Alpha | | 10\n row r2 | Beta | | 20\nH 1 Typing",
            ),
            1,
        )
        member = "sheet"
        pts = ((2.0, 3.0, "r1", ""),)
        t = 1.8
    else:
        p = story.parse_plan(PLAN.replace("L paper", "L night | calm"), 1)
        member = "desk"
        if case == "desk_pre_fade":
            pts = ((2.0, 3.0, "branch", ""),)
            t = 1.8
        else:
            pts = ((2.0, 3.0, "branch", ""), (3.0, 4.0, "barcode", ""))
            t = 3.2
    look = dataclasses.replace(cast.look(p), ways=ways)
    d = screens.drawing(p.screens[member])
    box = (160.0, 120.0, 1600.0, 1600.0 * d.box[3] / d.box[2])
    k = box[2] / d.box[2]
    sight = (0.0, 0.0, float(stage.WIDTH), float(stage.HEIGHT))
    actor = stage.Actor(
        id=member,
        member=member,
        kind="screen",
        enter=0.0,
        leave=10.0,
        home=box,
        poses=((0.0, "shown", "shown"),),
        moves=(),
        points=pts,
        values=(),
        light=(),
        fills=(),
    )
    want = _strip_zero_opacity(_step1_screen(actor, t, box, 1.0, d, look, k, sight))
    got = stage._screen(actor, t, box, 1.0, d, look, k, sight)
    assert got == want

