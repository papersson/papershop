"""What the frozen test's measured checks would object to, as `bin/film lint` reports it (film/checked.py): the two faults a
first polishing pass made without lint saying a word (an empty screen under speech, a rushed stretch of short words),
each against a near miss that is clean."""
from __future__ import annotations

from pathlib import Path

import numpy as np

import test_figure as F
import test_legible as L
from film import cast, checked, lint, story, words
from film.pictures import stage

HASH = Path(__file__).parent / "fixtures" / "hash"


def _figure(change: str) -> lint.Seen:
    """The invented hash figure chapter with every part of its figure hidden, so nothing is drawn until the figure
    beat's first sentence shows the key, as `change` says."""
    svg = F.SVG["hashing"]
    for part in ("title", "key", "func", "table"):
        svg = svg.replace(f'id="{part}"', f'id="{part}" data-hidden=""', 1)
    plan = F.plan_of(F.HASH_PLAN, hashing=svg)
    ch = story.parse_chapter(F.HASH.replace("> hashing.draw in_arrow @goes\n> hashing.show func_name @hash\n", change), plan, 1)
    spoken, d = [F.speak(s) for s in ch.sentences], F.drawings_for(plan)
    return lint.Seen(plan, ch, stage.stage(ch, plan, d, spoken, cast.look(plan)), d, spoken=spoken)


def test_a_figure_shown_only_late_in_its_first_sentence_leaves_the_screen_empty_under_speech():
    """The case of the polished sky film: one figure gone, the next one's parts all hidden, its first show on a late
    word, and the voice speaks over bare paper."""
    (k, t, rule, who, says, fix), = checked.empty([_figure("> hashing.show key @number\n")])
    assert rule == "empty" and k == 3 and "while the narrator speaks" in says
    assert fix.startswith("show one part of the figure hashing from the sentence's start (a show without @word)")
    assert checked.empty([_figure("> hashing.show key\n")]) == []  # shown from the sentence's first word


def _quick(s: story.Sentence) -> words.Spoken:
    """A quick voice: 0.09 s a word and 0.06 s a letter, 0.03 s of silence between words, sound only inside a word."""
    t, a, b = 0.0, [], []
    for w in s.words:
        a.append(t)
        t += 0.09 + 0.06 * len(w)
        b.append(t)
        t += 0.03
    x = np.zeros(int(t * words.RATE), np.float32)
    for p, q in zip(a, b):
        n = np.arange(int(p * words.RATE), int(q * words.RATE))
        x[n] = 0.1 * np.sin(n * 0.05)
    return words.Spoken(x, tuple(a), tuple(b))


def _hash(sentence: str) -> lint.Seen:
    """The hash fixture with one sentence written again."""
    plan = story.parse_plan((HASH / "plan.txt").read_text(), 1)
    old = "S It adds the letters' places in the alphabet: 15, 23, 12, which makes 50."
    ch = story.parse_chapter((HASH / "ch1.txt").read_text().replace(old, "S " + sentence), plan, 1)
    d = {m: L._drawing((HASH / f"cast/{m}.txt").read_text(), plan.cast[m]) for m in plan.cast}
    spoken = [_quick(s) for s in ch.sentences]
    return lint.Seen(plan, ch, stage.stage(ch, plan, d, spoken, cast.look(plan)), d, spoken=spoken)


def test_a_run_of_short_words_is_a_rushed_stretch():
    """The case of the polished secret film: nobody sped the voice up, but a run of short words is said faster
    than the test allows, measured as the test measures it (each word snapped to its voiced audio)."""
    (k, t, rule, who, says, fix), = checked.rate([_hash("It reads a, b, c, d, e, f, g, h, i, j, k, l, m, n, o and p as one key.")])
    assert rule == "stretch" and k == 4 and "words a minute" in says and fix.startswith("add a rest")
    assert checked.rate([_hash("It reads a, be, c, de, e, ef, g, ha, i, jo, k, la, m, no, o and pa as one key.")]) == []


def _hash_figure(text: str) -> lint.Seen:
    plan, ch, spoken, tl = F.staged(F.HASH_PLAN, text)
    return lint.Seen(plan, ch, tl, F.drawings_for(plan), spoken=spoken)


def test_a_change_on_its_sentences_last_word_is_reported_and_one_tied_to_an_earlier_word_is_not():
    """The judges look at a frame from 30 % to 95 % of a sentence: a write on its last word is caught before it."""
    late = [f for f in checked.late([_hash_figure(F.HASH)]) if f[0] == 8]
    (k, t, rule, who, says, fix), = late
    assert who == "hashing" and 'write on "zero"' in says and fix.startswith("tie it to an earlier word")
    early = F.HASH.replace("> hashing.write title (owl goes to slot 0) @zero", "> hashing.write title (owl goes to slot 0) @Fifty")
    assert [f for f in checked.late([_hash_figure(early)]) if f[0] == 8] == []


def test_what_earlier_sentences_built_left_at_full_strength_is_a_crowded_frame_and_a_quiet_clears_it(monkeypatch):
    """The invented hash figure is small (three parts start hidden), so the bar is lowered to it: in its last
    sentence the sum, the remainder and the function's name, which earlier sentences showed, are all at full
    strength while the sentence is about the key's road. Quieting two of them in the sentence before clears it."""
    monkeypatch.setattr(checked, "CROWD_PARTS", 3)
    monkeypatch.setattr(checked, "CROWD_WORDS", 10)
    (k, t, rule, who, says, fix), = checked.crowded([_hash_figure(F.HASH)])
    assert k == 9 and who == "hashing" and says.startswith("3 parts earlier sentences showed")
    assert fix.startswith("hide what is finished (`hashing.hide") and "own picture" in fix
    calm = F.HASH.replace("> hashing.look mod @nothing\n", "> hashing.look mod @nothing\n> hashing.quiet sum, func_name @nothing\n")
    assert checked.crowded([_hash_figure(calm)]) == []


def _closure(change: str) -> lint.Seen:
    root = Path(__file__).parent / "fixtures" / "closure"
    plan = story.parse_plan((root / "plan.txt").read_text(), 1)
    ch = story.parse_chapter((root / "ch1.txt").read_text().replace("> counter_code.type 1-7 @code", change), plan, 1)
    d = {m: L._drawing((root / f"cast/{m}.txt").read_text(), plan.cast[m]) for m in plan.cast}
    spoken = [L.speak(x) for x in ch.sentences]
    return lint.Seen(plan, ch, stage.stage(ch, plan, d, spoken, cast.look(plan)), d, spoken=spoken)


def test_code_still_being_typed_through_its_sentence_is_late_and_a_short_line_typed_is_not():
    """The closure film's first sentence: seven lines typed from "code", the last key after the words end, so the
    whole sentence is heard over half-typed code. Typing lands with its last character."""
    late = [f for f in checked.late([_closure("> counter_code.type 1-7 @code")]) if f[0] == 0]
    (k, t, rule, who, says, fix), = late
    assert who == "counter_code" and 'typing on "code"' in says and fix.startswith("type fewer lines")
    assert [f for f in checked.late([_closure("> counter_code.type 6-7")]) if f[0] == 0] == []  # "};" and "}"


def _loan(text_change=None) -> lint.Seen:
    root = Path(__file__).parent / "fixtures" / "loan"
    plan = story.parse_plan((root / "plan.txt").read_text(), 1)
    text = (root / "ch1.txt").read_text()
    ch = story.parse_chapter(text.replace(*text_change) if text_change else text, plan, 1)
    from film import screens
    d = {i: screens.drawing(sc) for i, sc in plan.screens.items()}
    spoken = [L.speak(x) for x in ch.sentences]
    return lint.Seen(plan, ch, stage.stage(ch, plan, d, spoken, cast.look(plan)), d, spoken=spoken)


CLOSE_FIRST = ("> desk.shown\n", "> desk.patron @library\n")  # the desk's first whole shot made a close shot


def test_a_windows_label_is_a_term_shown_early_when_and_only_when_the_films_declarations_do_not_excuse_it(monkeypatch):
    """"Item barcode" is on the desk from the first sentence; "barcode" is introduced in the fifth. The film declares
    the desk whole later, so its loose entries excuse the label wherever the desk is: lint is quiet, as the test is.
    With no window ever whole (no window then fits inside the frame by the test's margin), nothing is declared and
    the label is a term shown early, and each window is named once."""
    s = _loan(CLOSE_FIRST)
    assert checked.unseen([s]) == [] and [f for f in checked.terms([s]) if f[3] == "barcode"] == []
    from film import folder
    assert any(e["window"] == "desk" and folder.whole(e) for e in checked.declared([s]))
    monkeypatch.setattr(stage, "INSET", 5000)  # nothing is ever whole
    s = _loan(CLOSE_FIRST)
    assert [(f[0], f[3]) for f in checked.unseen([s])] == [(0, "desk"), (5, "catalogue")]
    assert "show this window whole once" in checked.unseen([s])[0][5]
    (k, t, rule, who, says, fix), = [f for f in checked.terms([s]) if f[3] == "barcode"]
    assert k < 4 and rule == "term"


def test_the_measured_checks_say_nothing_about_an_honest_fixture():
    plan, ch, d, tl = L.film("tcp")
    s = lint.Seen(plan, ch, tl, d, spoken=[L.speak(x) for x in ch.sentences])
    assert checked.film([s]) == []


def test_late_warning_names_first_matching_diagram_direction_cue():
    """Two diagram directions with the same kind, diagram and parts: late warning names the first one's cue."""
    svg = F.SVG["hashing"].replace('id="key"', 'id="key" data-hidden=""', 1)
    plan = F.plan_of(F.HASH_PLAN, hashing=svg)
    text = F.HASH.replace(
        "S Owl goes into a *hash function*, which turns a word into a number.\n"
        "> hashing.draw in_arrow @goes\n> hashing.show func_name @hash\n",
        "S Early late *hash function*.\n> hashing.show key @Early\n> hashing.show key @late\n",
    )
    ch = story.parse_chapter(text, plan, 1)
    spoken = [F.speak(s) for s in ch.sentences]
    spoken[3] = words.Spoken(
        np.zeros(int(5.0 * words.RATE), np.float32),
        (0.0, 4.0, 4.3, 4.6),
        (0.5, 4.3, 4.6, 5.0),
    )
    d = F.drawings_for(plan)
    s = lint.Seen(plan, ch, stage.stage(ch, plan, d, spoken, cast.look(plan)), d, spoken=spoken)
    late_hits = [f for f in checked.late([s]) if f[0] == 3]
    assert len(late_hits) == 1
    assert 'show on "Early"' in late_hits[0][4]
