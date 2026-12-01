"""screens: the W record, its notation, its layout as a drawing, and what the stage does with it."""
from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from film import cast, screens, story, words
from film.pictures import stage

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
    assert p.cast["catalogue"].parts == ("edit", "check_in", "note", "status")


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
    C = story.Change
    sent = lambda text, beat, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), beat)
    ch = story.Chapter(1, ("a", "b"), (
        sent("The desk opens a new loan.", 0, C("point", "desk", "patron", word=1)),
        sent("We type the barcode in.", 0, C("point", "desk", "barcode", "31234000567", word=3)),
        sent("The catalogue now shows it out.", 1, C("point", "catalogue", "status", "On loan", word=3)),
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
    C = story.Change
    sent = lambda text, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), 0)
    tl, drawings = _staged(sent("Both the patron and the barcode are needed here.",
                                C("point", "desk", "patron", word=1), C("point", "desk", "barcode", word=4)),
                           sent("Then the loan is made.", C("pose", "desk", "shown")))
    svg = stage.frame(tl, drawings, int((tl.sentences[0][1] - 0.1) * stage.FPS))
    assert svg.count(f'stroke-width="{stage.SCREEN_RING}"') == 2


def test_a_close_shot_on_a_field_shows_no_paper_past_the_windows_edge():
    C = story.Change
    sent = lambda text, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), 0)
    tl, _ = _staged(sent("The patron is already filled in.", C("point", "desk", "patron", word=1)),
                    sent("The holds list is on the right.", C("point", "desk", "holds", word=1)),
                    sent("Then the loan is made.", C("pose", "desk", "shown")))
    desk = next(a for a in tl.tracks if a.id == "desk")
    x, y, w, h = desk.home
    for _, (cx, cy, z) in tl.camera:
        vx, vy = stage.WIDTH / (2 * z), stage.HEIGHT / (2 * z)
        if z > 1.0 and 2 * vx < w:
            assert x - 0.5 <= cx - vx and cx + vx <= x + w + 0.5
        if z > 1.0 and 2 * vy < h:
            assert y - 0.5 <= cy - vy and cy + vy <= y + h + 0.5


def test_a_value_going_from_one_window_to_another_shows_both_fields_close():
    C = story.Change
    sent = lambda text, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), 0)
    tl, drawings = _staged(sent("The desk opens a new loan.", C("point", "desk", "patron", word=1)),
                           sent("The catalogue shows the item.", C("point", "catalogue", "status", word=1)),
                           sent("The barcode goes from the catalogue into the desk.",
                                C("point", "catalogue", "status", word=1), C("point", "desk", "barcode", word=6)),
                           sent("Then the loan is made.", C("pose", "desk", "shown")))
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


def _film(text, plan_text=PLAN):
    """A chapter as a writer writes it (B, S and > lines; the chapter-level counts are not checked), staged at
    0.3 s a word: (chapter, timeline, drawings)."""
    p = story.parse_plan(plan_text, 1)
    beats, ss = [], []

    def fail(why):
        raise story.Refusal(0, why)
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
        (s0, s1), points = tl.sentences[k], [c for c in s.changes if c.verb == "point"]
        for c in points if len(points) == len(s.changes) else ():
            onset = s0 + c.word * 0.3
            a = next(a for a in tl.tracks if a.id == c.who)
            x, y, w, h = stage._extent(drawings[a.member], c.what)
            # read from when it is lit until the sentence ends, at some moment: its ring in view, its type readable
            ts = [onset + stage.FADE + j / stage.FPS for j in range(0, round((s1 - onset) * stage.FPS), 3)]
            assert any(any(px >= stage.SCREEN_TYPE for _, px in _read(tl, drawings, t)) for t in ts), (s.text, c.what)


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
        k = next(k for k, s in enumerate(ch.sentences) if len({c.who for c in s.changes}) == 2)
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


def test_the_window_being_read_never_has_smaller_type_than_one_that_is_not():
    form = """W form | the patron's card form | windows
 title Patron card
 heading Patron
 field name | Name
 field card | Card number
"""
    ch, tl, drawings = _film("""B one
S The desk opens a new loan for the patron.
> desk.patron @patron
S The patron's card says her name.
> form.name @name
S We type the barcode in at the desk.
> desk.barcode (31234000567) @barcode
S Then the loan is made today.
> desk.shown
""", PLAN.replace("H 1 Typing", form + "H 1 Typing"))
    for k, s in enumerate(ch.sentences[:-1]):
        t = tl.sentences[k][1] - 0.1
        about = s.changes[0].who
        size = {a.id: screens.FONT * b[2] / drawings[a.member].box[2] for a, b, op in stage.scene(tl, t) if op > 0.05 and drawings[a.member].screen}
        assert all(size[about] >= v - 0.01 for v in size.values()), (s.text, size)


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
    with pytest.raises(story.Refusal, match="screens not counted"):
        story.parse_plan(_with_windows(2, 7), 1)
    with pytest.raises(story.Refusal, match="at most 6"):
        story.parse_plan(_with_windows(7, 0), 1)
