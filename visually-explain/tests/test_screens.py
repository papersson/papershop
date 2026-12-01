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
    assert screens.fit("a" * 200, 100, 20).endswith("…") and len(screens.fit("a" * 200, 100, 20)) == 10
    assert screens.fit("short", 400, 20) == "short"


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
    assert len(tl.pairs) == 1
    t0, t1, a, b = tl.pairs[0]
    assert tl.sentences[2][0] <= t0 < t1 and a[2] > 1.5 and b[2] > 1.5  # each field close, not the whole window
    svg = stage.frame(tl, drawings, int((t1 - 0.2) * stage.FPS))
    assert svg.count("<svg") == 3  # the frame and its two halves
    assert stage.frame(tl, drawings, int((tl.sentences[0][1] - 0.1) * stage.FPS)).count("<svg") == 1


def test_a_plain_column_of_fields_is_as_wide_as_it_needs_and_a_real_window_keeps_its_width():
    s = plan().screens["desk"]  # a grid beside its fields: kept at the application's width
    assert screens.width(s) == screens.W and screens.drawing(s).box[2] == screens.W
    plain = dataclasses.replace(s, columns=(("", tuple(i for _, items in s.columns for i in items if i.kind == "field")),),
                                select=None)
    d = screens.drawing(plain)
    assert screens.width(plain) < screens.W * 0.7 and d.box[2] == screens.width(plain)
    assert d.box[3] < 560  # no empty band under the last field
    for part in ("patron", "barcode", "due"):  # every field still inside the narrower window
        x, y, w, h = stage._extent(d, part)
        assert 0 <= x and x + w <= d.box[2]
    assert "2207" in screens.svg(plain, {}) and "Item barcode" in screens.svg(plain, {})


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
