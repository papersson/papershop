"""Figures: a picture drawn for one idea, its '>' lines, what the parser refuses, and its frames.

Three figures invented on the fixture films' topics (tests/fixtures/figures/): a key going through a hash
function into its slot, a log entry copied from a leader to its followers, and TCP's handshake drawn as
arrows between two lines. Each refusal has a test that fires it and a near miss that passes.
"""
from __future__ import annotations

import dataclasses
import hashlib
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import assert_never

import numpy as np
import pytest

from film import cast, figure, story, words
from film.direction import (
    DiagramId,
    Dim,
    Draw,
    Hide,
    Home,
    LightInDiagram,
    MoveInDiagram,
    PartName,
    PlaceName,
    Show,
    Tint,
    Write,
)
from film.pictures import figure as runtime
from film.pictures import frames, stage

FIXTURES = Path(__file__).parent / "fixtures"
FIGURES = FIXTURES / "figures"
SVG = {f.stem: f.read_text() for f in sorted(FIGURES.glob("*.svg"))}
HASH_48_SVG = (
    SVG["hashing"]
    .replace('y="535" font-family="Geist Mono" font-size="76"', 'y="548" font-family="Geist Mono" font-size="110"')
    .replace('id="func_label" x="960" y="432" font-size="40"', 'id="func_label" x="960" y="432" font-size="48"')
    .replace('id="func_name" data-hidden="" x="960" y="770" font-size="44"', 'id="func_name" data-hidden="" x="960" y="770" font-size="48"')
    .replace('id="slots_label" x="1650" y="950" font-size="40"', 'id="slots_label" x="1650" y="950" font-size="48"')
)
CARD = (FIXTURES / "hash" / "cast" / "card.txt").read_text()

HASH_PLAN = """\
T Where a key goes in a hash table
R A hash function adds up a key's letters, and the remainder after dividing by the number of slots picks its slot.
X five slots; owl: o=15, w=23, l=12, 15+23+12=50; 50 mod 5 = 0, so slot 0
L paper
C card | one entry, a key word with its value | key_word, value_tag | in_hand, filed, matched | small
F hashing | a key's trip through the hash function into its slot
H 1 A key's letters add up to one number, and the remainder picks its slot. | hash function, remainder | opens: a card in hand | closes: owl resting in slot 0
"""

HASH = """\
T Where does owl go?
B A key needs a home.
S Here is a card with one key on it, the word owl.
> card.in_hand (owl) @owl
S We want to file it in a table of five slots, and find it again later on.
> card.filed @file
S Five slots means five places where a key could end up.
> hold
B The letters become one number.
S Owl goes into a *hash function*, which turns a word into a number.
> hashing.draw in_arrow @goes
> hashing.show func_name @hash
S It adds each letter's place in the alphabet: fifteen, twenty-three and twelve.
> hashing.show sum @adds
> hashing.look func, key @fifteen
S Added up, those three make fifty.
> hashing.write sum (50) @fifty
S The same word always makes the same number, every single time.
> hashing.look sum
B The remainder picks the slot.
S Now divide fifty by five, the number of slots, and keep the *remainder*.
> hashing.show mod @remainder
S Fifty leaves nothing over, so the remainder is zero.
> hashing.look mod @nothing
> hashing.write title (owl goes to slot 0) @zero
S So owl travels along the road to slot zero, and rests there.
> hashing.draw out_arrow @travels
> hashing.move key -> in_slot0 @rests
> hashing.tint slot0 accent @rests
T Same key, same slot
B Finding it again takes the same road.
S To find owl later, we add its letters again and get fifty again.
> card.matched (owl) @find
S Fifty leaves remainder zero again, so we look in slot zero first.
> card.in_hand (slot 0) @zero
S And there it is, waiting, with no search through the other slots.
> card.matched @there
"""


RAFT_PLAN = """\
T How a leader copies a log entry
R The leader appends an entry to its log, sends a copy to every follower, and once a majority holds it the entry is committed.
X three servers; the leader S1 appends entry 4, x = 9; S2 and S3 store it; 2 of 3 is a majority, so the commit index goes from 3 to 4
L paper
C card | one server, its name and what it holds | key_word, value_tag | in_hand, filed, matched | small
F replication | a log entry copied from the leader to its followers
H 1 An entry is safe once a majority of servers hold it. | majority, committed | opens: the leader alone | closes: entry four committed on two of three
"""

RAFT = """\
B A leader keeps the log.
S Server one leads, and every change starts in its log.
> card.in_hand (S1) @leads
S Three entries are already there, copied to everyone and safe.
> card.filed @three
S Now a client asks the leader to set x to nine.
> card.matched (x to 9) @nine
B The entry travels to the followers.
S The leader adds entry four to the end of its own log first.
> replication.show l4 @adds
> replication.look leader_log @adds
S Then it sends a copy of the entry down to each follower.
> replication.draw to_f2, to_f3 @sends
> replication.show copy2, copy3 @copy
S Server two stores its copy in the same place in its log.
> replication.move copy2 -> in_f2 @stores
S Server three does the same, a moment later.
> replication.move copy3 -> in_f3 slowly @same
B Two copies are enough.
S Two of the three servers now hold entry four, which is a *majority*.
> replication.show majority @majority
> replication.look l4, copy2 @two
S So the leader marks the entry *committed*, and it can never be lost.
> replication.show committed @committed
> replication.tint l4 accent @committed
S Its commit index moves from three to four.
> replication.write commit (commit index: 4) @four
T Two of three
B Every follower learns it.
S With the next heartbeat, the followers hear that entry four is committed too.
> card.in_hand (S2) @followers
S Each one applies it, and x becomes nine on every server.
> card.matched (x is 9) @nine
S A server that was away catches up the same way, one entry at a time.
> card.filed @catches
"""

TCP_PLAN = """\
T How TCP opens a connection
R Before any data, the client and the server trade three messages, SYN, SYN-ACK and ACK, each confirming the other's sequence number.
X client seq 100; server seq 300; SYN seq=100; SYN-ACK seq=300 ack=101; ACK ack=301
L paper
C card | the page the browser asked for | key_word, value_tag | in_hand, filed, matched | small
F handshake | the three messages between client and server, drawn down two lines
H 1 Three messages open a connection: each side confirms the other's number. | handshake, sequence number | opens: a browser asking for a page | closes: both sides connected
"""

TCP = """\
B A browser wants a page.
S Your browser wants a page from example.com, so first it has to open a connection.
> handshake.look browser @browser
S On one side is the client, on the other side the server, and time runs down the page.
> handshake.look client, server @client
B Three messages open it.
S The client sends SYN, carrying its *sequence number*, which is one hundred.
> handshake.draw syn @sends
> handshake.show syn_label, packet @SYN
> handshake.move packet -> at_server @hundred
S The server answers with SYN-ACK: its own number, three hundred, and one hundred one.
> handshake.draw synack @answers
> handshake.show synack_label @answers
> handshake.hide packet @answers
S That second number says it got one hundred, and expects one hundred one next.
> handshake.look synack_label @expects
S The client confirms with ACK and three hundred one, and counts on to one hundred one.
> handshake.draw ack @confirms
> handshake.show ack_label @ACK
> handshake.write next (next=101) @counts
B Both sides know both numbers.
S Each side has now heard the other one confirm its own number.
> card.in_hand (100, 300) @number
S Nothing else is sent until both numbers are known on both sides.
> card.filed @both
S A lost message is simply sent again, with the very same number.
> card.matched @again
B Connected.
S That trade of three messages is called the *handshake*.
> handshake.show name @handshake
S Both sides are now connected, and the page itself can finally start to flow.
> handshake.write client_state (connected) @connected
> handshake.write server_state (connected) @connected
"""


def plan_of(text: str, **svgs) -> story.Plan:
    return story.parse_plan(text, 1, {**SVG, **svgs})


def speak(s: story.Sentence) -> words.Spoken:
    """Word times about as Kokoro says them, and a quiet tone under them, without the voice."""
    t, starts, ends = 0.0, [], []
    for w in s.words:
        starts.append(t)
        t += 0.1 + 0.055 * len(w)
        ends.append(t)
        t += 0.05
    n = int(t * words.RATE)
    return words.Spoken((0.1 * np.sin(np.arange(n) * 0.05)).astype(np.float32), tuple(starts), tuple(ends))


def drawings_for(plan: story.Plan) -> dict[str, cast.Drawing]:
    return {m: cast.parse_drawing(CARD, plan.cast[m]) for m in plan.cast}


def staged(plan_text: str, chapter_text: str, **svgs):
    plan = plan_of(plan_text, **svgs)
    ch = story.parse_chapter(chapter_text, plan, 1)
    spoken = [speak(s) for s in ch.sentences]
    look = cast.look(plan)
    return plan, ch, spoken, stage.stage(ch, plan, drawings_for(plan), spoken, look)


def swap(text: str, old: str, new: str) -> str:
    assert old in text, old
    return text.replace(old, new, 1)


def drawing_refused(svg: str, match: str, name="hashing", plan=HASH_PLAN):
    with pytest.raises(story.Refusal, match=match) as e:
        story.parse_plan(plan, 1, {**SVG, name: svg})
    return e.value


def chapter_refused(text: str, match: str, plan_text=HASH_PLAN, **svgs):
    with pytest.raises(story.Refusal, match=match) as e:
        story.parse_chapter(text, plan_of(plan_text, **svgs), 1)
    return e.value


def passes(text: str, plan_text=HASH_PLAN, **svgs) -> story.Chapter:
    return story.parse_chapter(text, plan_of(plan_text, **svgs), 1)


# The three figures and their chapters ----------------------------------------------------------------

@pytest.mark.parametrize("name", ["hash", "raft", "tcp"])
def test_each_invented_figure_and_its_chapter_parse(name):
    plan_text, text = globals()[name.upper() + "_PLAN"], globals()[name.upper()]
    ch = passes(text, plan_text)
    fid = next(f for f in ch.figures if f)
    fig = plan_of(plan_text).figures[fid]
    assert 45 <= len(fig.source.splitlines()) <= 120 and len(fig.parts) >= 15  # near the spike's size
    assert story.plan_text(plan_of(plan_text)).count(f"F {fid} | ") == 1
    assert any(figure._in_diagram(c) for s in ch.sentences for c in s.changes)


MUTED = SVG["hashing"].replace('text-anchor="middle" fill="ink">add the letters', 'text-anchor="middle" fill="muted">add the letters')


@pytest.mark.parametrize("name", ["hash", "raft", "tcp"])
def test_each_invented_figure_and_its_chapter_parse_in_every_look(name, monkeypatch):
    """A figure is written once and does not break when the film's look changes: each invented figure and its
    chapter, held to the floors as drawn and at every sentence's end, pass in every look and every extreme of a
    film's variation (test_cast.every_look), the words looks among them. A label on a card (accent2) is written in
    ink to read in every look: cut has no outlines, so its card is a tone the ground can see, and muted on it is
    not read (the hashing figure's "add the letters" is in ink; in muted it is refused there, test below)."""
    import test_cast
    plan_text, text = globals()[name.upper() + "_PLAN"], globals()[name.upper()]
    for which, lk in test_cast.every_look("paired"):
        monkeypatch.setattr(cast, "look", lambda plan, direction=None, lk=lk: lk)
        try:
            passes(text, plan_text)
        except story.Refusal as r:
            pytest.fail(f"{which}: {r}")


def test_a_figure_plan_round_trips_and_its_drawing_is_needed():
    plan = plan_of(HASH_PLAN)
    again = story.parse_plan(story.plan_text(plan), 1, SVG)
    assert again.figures["hashing"].source == plan.figures["hashing"].source
    with pytest.raises(story.Refusal, match="has no drawing: write it as cast/hashing.svg"):
        story.parse_plan(HASH_PLAN, 1)
    with pytest.raises(story.Refusal, match="F id \\| what it stands for"):
        story.parse_plan(swap(HASH_PLAN, "F hashing | a key's trip through the hash function into its slot", "F hashing"), 1, SVG)


def test_the_verbs_reach_the_state_a_sentence_ends_in():
    plan = plan_of(HASH_PLAN)
    ch = passes(HASH)
    fig, st = plan.figures["hashing"], figure.initial(plan.figures["hashing"])
    assert st.shown["sum"] == 0.0 and st.drawn["in_arrow"] == 0.0
    for s in ch.sentences:
        for c in s.changes:
            if figure._in_diagram(c):
                st = figure.apply(fig, st, c)
    assert st.shown["sum"] == st.shown["mod"] == st.shown["func_name"] == 1.0
    assert st.drawn == {"in_arrow": 1.0, "out_arrow": 1.0}
    assert st.text["sum"] == "50" and st.text["title"] == "owl goes to slot 0"
    assert st.at == {"key": "in_slot0"} and st.tint == {"slot0": "accent"}
    assert ch.figures == ("", "hashing", "hashing", "")
    assert ch.cards == ((0, "Where does owl go?"), (3, "Same key, same slot"))


def test_slowly_and_home_and_quiet_are_read():
    text = swap(HASH, "> hashing.move key -> in_slot0 @rests", "> hashing.move key -> in_slot0 slowly @rests")
    text = swap(text, "> hashing.look sum\n", "> hashing.quiet func_label\n")
    ch = passes(text)
    assert any(
        c == MoveInDiagram(DiagramId("hashing"), PartName("key"), PlaceName("in_slot0"), cue=c.cue, slow=True)
        for s in ch.sentences for c in s.changes
    )
    assert any(
        c == Dim(DiagramId("hashing"), (PartName("func_label"),), cue=c.cue)
        for s in ch.sentences for c in s.changes
    )
    home = swap(text, "> hashing.tint slot0 accent @rests", "> hashing.move key -> home")
    ch_home = passes(home)
    assert any(
        c == MoveInDiagram(DiagramId("hashing"), PartName("key"), Home(), cue=c.cue)
        for s in ch_home.sentences for c in s.changes
    )


# What the parser refuses: the chapter ------------------------------------------------------------------

def test_refuses_a_part_place_or_verb_the_figure_does_not_have():
    chapter_refused(swap(HASH, "> hashing.show sum @adds", "> hashing.show total @adds"), "hashing has no part 'total'")
    chapter_refused(swap(HASH, "-> in_slot0", "-> in_slot9"), "hashing has no place 'in_slot9'")
    chapter_refused(swap(HASH, "> hashing.show sum @adds", "> hashing.spin sum @adds"), "hashing is a figure; its verbs are")
    chapter_refused(swap(HASH, "> hashing.draw out_arrow", "> hashing.draw sum"), "draws a line marked data-draw")
    chapter_refused(swap(HASH, "> hashing.write sum (50)", "> hashing.write func (50)"), "func is not a <text>")
    chapter_refused(swap(HASH, "> hashing.tint slot0 accent", "> hashing.tint slot0 crimson"), "a colour of the film by name")
    passes(swap(HASH, "> hashing.show sum @adds", "> hashing.show sum, func_label @adds"))  # near miss: both are parts


def test_refuses_an_at_word_not_in_its_sentence():
    chapter_refused(swap(HASH, "> hashing.show sum @adds", "> hashing.show sum @sums"), "@sums: the sentence has no words 'sums'")
    passes(swap(HASH, "> hashing.show sum @adds", "> hashing.show sum @letter's"))


def test_refuses_more_lines_in_a_figure_sentence_than_an_honest_figure_needs():
    four = swap(HASH, "> hashing.tint slot0 accent @rests", "> hashing.tint slot0 accent @rests\n> hashing.look table")
    chapter_refused(four, "a fourth change in one sentence; at most 3 in a figure beat")
    assert story.FIGURE_CHANGES == 3
    passes(HASH)  # near miss: that sentence with three


def test_the_limit_of_lines_is_what_the_invented_figures_need():
    sizes = [len(s.changes) for name in ("hash", "raft", "tcp")
             for ch in [passes(globals()[name.upper()], globals()[name.upper() + "_PLAN"])]
             for s in ch.sentences if ch.figures[s.beat]]
    assert len(sizes) == 22 and sizes.count(3) == 4 and max(sizes) == story.FIGURE_CHANGES


def test_refuses_a_look_at_more_parts_than_it_can_hold():
    chapter_refused(swap(HASH, "> hashing.look func, key @fifteen", "> hashing.look func, key, table, title @fifteen"),
                    "a look at 4 parts; it holds at most 3")
    passes(swap(HASH, "> hashing.look func, key @fifteen", "> hashing.look func, key, table @fifteen"))


def test_a_figure_beat_shows_the_figure_and_nothing_else():
    mixed = swap(HASH, "> hashing.show sum @adds", "> card.filed @adds")
    chapter_refused(mixed, "this beat shows the figure hashing: a beat that names a figure shows the figure and nothing else")
    other = swap(HASH, "> card.filed @file", "> hashing.show sum @file")
    chapter_refused(other, "this beat shows the stage")
    passes(swap(HASH, "> hashing.look sum\n", "> hold\n"))  # near miss: a hold is allowed in a figure beat


def test_refuses_a_term_written_in_the_figure_before_the_sentence_that_introduces_it():
    shown = SVG["hashing"].replace('<text id="func_name" data-hidden=""', '<text id="func_name"')
    r = chapter_refused(HASH, "shows the term 'hash function' as the beat begins", hashing=shown)
    assert r.line == HASH.splitlines().index("B The letters become one number.") + 1
    later = swap(HASH, "> hashing.show func_name @hash\n", "")
    later = swap(later, "> hashing.show sum @adds", "> hashing.show sum, func_name @adds")
    assert passes(later)  # near miss: shown on a sentence after the one that introduces it
    written = swap(HASH, "> hashing.write sum (50) @fifty", "> hashing.write sum (the remainder) @fifty")
    chapter_refused(written, "shows the term 'remainder' in this sentence, before the sentence that introduces it")
    passes(swap(HASH, "> hashing.write title (owl goes to slot 0) @zero", "> hashing.write title (the remainder is 0) @zero"))


def test_refuses_two_texts_that_overlap_at_the_end_of_a_sentence():
    svg = SVG["hashing"].replace('<rect id="in_slot0"', '<rect id="on_sum" data-place="" x="860" y="440" width="200" height="120"/>\n  <rect id="in_slot0"')
    over = swap(HASH, "> hashing.move key -> in_slot0 @rests", "> hashing.move key -> on_sum @rests")
    chapter_refused(over, "the <rect> on line 13 lies over sum .*\n.*sum .* and the text on line 14 .* overlap while both can be read",
                    hashing=svg)
    hidden = swap(over, "> hashing.tint slot0 accent @rests", "> hashing.hide sum @rests")
    passes(hidden, hashing=svg)  # near miss: the number it would cover has gone


def test_refuses_type_shrunk_under_the_floor_by_a_move():
    svg = SVG["hashing"].replace('<rect id="in_slot0"', '<rect id="tiny" data-place="" x="1515" y="262" width="200" height="60"/>\n  <rect id="in_slot0"')
    chapter_refused(swap(HASH, "-> in_slot0", "-> tiny"), r"\('owl'\) is shown at 25.3 px; words on screen are at least 34 px",
                    hashing=svg)
    passes(HASH)  # near miss: in_slot0 shows it at 36 px


def test_refuses_a_written_text_that_runs_out_of_its_box_or_the_frame():
    chapter_refused(swap(HASH, "(50)", "(15 + 23 + 12 = 50 in all)"), "sum .* lies across the edge of the <rect> on line 22")
    chapter_refused(swap(HASH, "(owl goes to slot 0)", "(owl goes to slot 0 " + "and stays there for ever and ever " * 2 + ")"),
                    "title .* runs out of the frame")
    passes(swap(HASH, "(50)", "(50 in all)"))  # near miss: still inside


def test_refuses_a_card_too_wide_twice_in_a_row_or_with_a_term_too_soon():
    chapter_refused(swap(HASH, "T Same key, same slot", "T Same key, same slot, every single time you look"),
                    "a card of 9 words; a card is a heading of at most 8")
    chapter_refused(swap(HASH, "T Same key, same slot", "T Unmistakably identical keys, unmistakably identical slots, "
                                                       "everywhere, forevermore"), "the card is .* px wide at 80 px")
    chapter_refused(swap(HASH, "T Same key, same slot", "T Same key\nT same slot"), "a second card in a row")
    chapter_refused(swap(HASH, "T Where does owl go?", "T Where does the remainder go?"),
                    "the card shows 'remainder' before the sentence that introduces it")
    chapter_refused(swap(HASH, "T Same key, same slot\nB Finding it again takes the same road.\n", "T Same key, same slot\n"),
                    "a sentence comes after its B line \\(a card stands between beats\\)")
    passes(swap(HASH, "T Same key, same slot", "T The remainder picks it"))  # near miss: after its sentence


# What the parser refuses: the drawing ---------------------------------------------------------------

@pytest.mark.parametrize("bad, match", [
    ('<image href="owl.png" x="0" y="0" width="10" height="10"/>', "an <image> brings a file"),
    ('<rect x="0" y="0" width="10" height="10" fill="url(https://e.com/p.svg)"/>', "only url\\(#id\\)"),
    ('<rect x="0" y="0" width="10" height="10" xlink:href="#x"/>', "xlink:href on <rect> is not measured, so it is not drawn here: it brings something from outside"),
    ('<script>alert(1)</script>', "a script can make"),
    ('<style>text { font-family: Comic Sans }</style>', "a style sheet"),
    ('<rect x="0" y="0" width="10" height="10" style="fill: red"/>', "style on <rect> .*write each property as its own attribute"),
    ('<rect x="0" y="0" width="10" height="10" onclick="go()"/>', "onclick on <rect> .*it is a script"),
    ('<text x="100" y="1000" font-size="40" font-family="Arial">hi</text>', "Geist or Geist Mono"),
    ('<rect x="0" y="0" width="10" height="10" fill="#ff0000"/>', "colours are the film's, by name"),
    ('<rect x="0" y="0" width="10" height="10" fill="bar"/>', "colours are the film's, by name"),
    ('<text x="100" y="1000" font-size="33">small</text>', "is set at 33 px; words on screen are at least 34 px"),
    ('<text x="1800" y="1000" font-size="40">past the edge</text>', "runs out of the frame"),
    ('<text x="100" y="1000" font-size="40"><tspan>a</tspan></text>', "a <tspan> cannot be measured"),
    ('<rect id="glow" data-draw="" x="0" y="0" width="10" height="10"/>', "data-draw is on a <line>"),
    ('<path id="bent" data-draw="" d="M 0 0 W 5 5"/>', "cannot be read"),
    ('<rect x="0" y="0" width="10" height="10" data-glow=""/>', "data-glow on <rect> .*the drawing's marks are"),
    ('<animate attributeName="x" to="5"/>', "motion is the chapter's"),
    ('<text x="50%" y="1000" font-size="40">half</text>', "a number of pixels"),
    ('<rect x="0" y="0" width="10" height="10" opacity="50%"/>', "a number from 0 to 1"),
    ('<text x="100" y="1000" font-size="40" font-weight="bolder">heavy</text>', "100 to 900 in hundreds, normal or bold"),
])
def test_refuses_what_makes_the_drawing_unmeasurable_or_not_the_same_every_time(bad, match):
    svg = SVG["hashing"].replace("</svg>", bad + "\n</svg>").replace("<svg ", '<svg xmlns:xlink="http://www.w3.org/1999/xlink" ', 1)
    drawing_refused(svg, match)


@pytest.mark.parametrize("good", [
    '<text x="100" y="1000" font-size="34" font-family="Geist Mono">floor</text>',  # at the floor, in the other font
    '<g data-app="windows"><rect x="0" y="960" width="300" height="100" fill="bar" stroke="frame"/></g>',  # its own colours
    '<path id="curve" data-draw="" d="M 100 1000 Q 200 900 300 1000" stroke="ink" fill="none"/>',  # a curve, flattened
    '<rect x="0" y="0" width="10" height="10" fill="url(#head)"/>',  # a reference inside the drawing
])
def test_near_misses_the_drawing_passes(good):
    plan = story.parse_plan(HASH_PLAN, 1, {**SVG, "hashing": SVG["hashing"].replace("</svg>", good + "\n</svg>")})
    assert "hashing" in plan.figures


def test_refuses_a_doctype_a_wrong_canvas_and_texts_over_each_other_as_first_seen():
    drawing_refused('<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>\n' + SVG["hashing"], "no DOCTYPE or ENTITY")
    drawing_refused(SVG["hashing"].replace('viewBox="0 0 1920 1080"', 'viewBox="0 0 1280 720"'), "a figure is the whole frame")
    drawing_refused(SVG["hashing"].replace("</svg>", '<text x="130" y="150" font-size="40">over the title</text>\n</svg>'),
                    "as the figure is first seen, .* overlap while both can be read")
    drawing_refused(SVG["hashing"].replace('width="300" height="180" rx="18"', 'width="200" height="180" rx="18"'),
                    "as the figure is first seen, the text on line 14 .* lies across the edge of the <rect> on line 13")
    story.parse_plan(HASH_PLAN, 1, {**SVG, "hashing": SVG["hashing"].replace(  # near miss: hidden, so not read at once
        "</svg>", '<text id="later" data-hidden="" x="130" y="150" font-size="40">over the title</text>\n</svg>')})


def test_the_length_of_a_curve_is_measured_flattened():
    plan = plan_of(HASH_PLAN)
    fig = plan.figures["hashing"]
    assert abs(fig.drawn["in_arrow"] - 256) < 0.5
    assert 330 < fig.drawn["out_arrow"] < 350  # its chord is 330; the S-curve is a little longer


# On the clock ---------------------------------------------------------------------------------------

# Every fixture's chapter 1 (its drawings and a steady voice): timeline repr,
# every SVG and hash's encoded chapter. Re-pinned for distance pacing and matching
# stage text; figures still leave films without figures on the stage alone.
AT_BASE = {"hash": "851385b43a667ca9", "mrna": "e0edf855a9a4749f", "tcp": "894ffea852e8583a", "fridge": "2a5c454a737b9fe0",
           "chain": "34301075c7764124", "closure": "28cd7eee0547f41b", "tcp2": "2a34b37fc7130f70", "raft": "c9e806ca28e4d89c"}
HASH_MP4_AT_BASE = "0844a16539e9f714"


@pytest.mark.parametrize("name", sorted(AT_BASE))
def test_a_film_without_a_figure_stages_and_draws_as_it_did_before(name):
    import test_legible
    plan, ch, drawings, tl = test_legible.film(name)
    assert type(tl) is stage.Timeline and not ch.figures and not ch.cards
    # Keep the original five-colour comparison, now pinned with motion defaults.
    old = {k: v for k, v in tl.look.colours.items() if k in ("paper", "ink", "muted", "accent", "accent2")}
    h = hashlib.sha256(repr(dataclasses.replace(tl, look=dataclasses.replace(tl.look, colours=old))).encode())
    for i in range(frames.frame_count(tl)):
        h.update(stage.frame(tl, drawings, i).encode())
    assert h.hexdigest()[:16] == AT_BASE[name]


def test_a_film_without_a_figure_renders_the_same_file_as_before(tmp_path):
    import test_legible
    plan, ch, drawings, tl = test_legible.film("hash")
    frames.render(tl, drawings, tmp_path / "hash.mp4")
    assert hashlib.sha256((tmp_path / "hash.mp4").read_bytes()).hexdigest()[:16] == HASH_MP4_AT_BASE


DIGEST = """
import hashlib, sys
sys.path[:0] = ["tests"]
import test_figure as T
from film.pictures import frames, stage
for name in ("hash", "raft", "tcp"):
    plan, ch, spoken, tl = T.staged(getattr(T, name.upper() + "_PLAN"), getattr(T, name.upper()))
    d = T.drawings_for(plan)
    h = hashlib.sha256(repr(tl.sentences).encode())
    for i in range(frames.frame_count(tl)):
        h.update(stage.frame(tl, d, i).encode())
    print(name, h.hexdigest())
"""


def test_the_same_figure_gives_the_same_frames_twice_and_under_another_hash_seed():
    here = Path(__file__).parent.parent
    runs = [subprocess.run([sys.executable, "-c", DIGEST], cwd=here, capture_output=True, text=True, check=True,
                           env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": str(here)}).stdout
            for seed in ("0", "1", "4242")]
    assert runs[0] == runs[1] == runs[2] and runs[0].count("\n") == 3


def test_a_card_is_a_beat_of_silence_between_the_stages_own_rests():
    plan, ch, spoken, tl = staged(HASH_PLAN, HASH)
    assert isinstance(tl, runtime.Timeline)
    spans, rest = tl.sentences, stage.REST + stage.EXIT + stage.BREATH
    first = [k for k, s in enumerate(ch.sentences) if s.beat == 3][0]  # after the card between beats
    card_start = stage._snap(spans[first - 1][1] + rest)
    assert abs(spans[first][0] - stage._snap(card_start + runtime.CARD_SILENCE + rest)) < 1e-6
    assert abs(spans[0][0] - stage._snap(stage._snap(stage.LEAD_IN) + runtime.CARD_SILENCE + rest)) < 1e-6  # the card at the start
    assert all(abs((e - s) - sp.seconds) < 1e-3 for (s, e), sp in zip(spans, spoken))
    assert round(tl.seconds * stage.FPS) % frames.ALIGN == 0
    card = next(o for o in tl.overlays if o.kind == "card" and o.t0 > 0)
    assert abs(card.t1 - card.t0 - card.fade_in - runtime.CARD_HOLD) < 1e-3  # wholly in for two seconds


def _closure_with_cards():
    """Breaker 2's case: the closure fixture with a card before each of its first two beats, and the first
    sentence after each with a change that names no word: a code block typed, a member's pose."""
    import test_legible
    root = FIXTURES / "closure"
    plan = story.parse_plan((root / "plan.txt").read_text(), 1)
    text = "T Two functions\n" + swap((root / "ch1.txt").read_text(), "> counter_code.type 1-7 @code", "> counter_code.type 1-7")
    text = swap(text, "\nB The first call builds", "\nT The first call\nB The first call builds")
    ch = story.parse_chapter(text, plan, 1)
    assert ch.cards == ((0, "Two functions"), (1, "The first call"))
    drawings = {m: test_legible._drawing((root / f"cast/{m}.txt").read_text(), plan.cast[m]) for m in plan.cast}
    spoken = [speak(s) for s in ch.sentences]
    return plan, ch, spoken, drawings, stage.stage(ch, plan, drawings, spoken, cast.look(plan))


def test_nothing_happens_under_a_card():
    """No change, key, camera move or entrance begins while a card is on screen, and its sound is silence: a
    sentence starts when its voice starts, wherever a card came before it (breaker 2, finding 1)."""
    from film import sound
    for plan, ch, spoken, tl in [_closure_with_cards()[:3] + (_closure_with_cards()[4],), staged(HASH_PLAN, HASH)]:
        mix, _ = sound.track(tl, spoken)
        begins = [*tl.keys, *(when for when, _ in tl.camera), *(e.t0 for e in tl.events)]
        for a in tl.tracks:
            begins += [a.enter, *(m.t0 for m in a.moves), *(p[0] for p in a.poses if p[0] >= 0),
                       *(v[0] for v in a.values), *(p[0] for p in a.points), *(m[0] for m in a.marks)]
            begins += [f for row in a.typed for f in (x / stage.FPS for x in row) if f > 0]
        for card in (o for o in tl.overlays if o.kind == "card"):
            on = (card.t0, min(card.t1 + card.fade_out, tl.seconds))
            assert not [t for t in begins if on[0] < t < on[1]], (card, sorted(t for t in begins if on[0] < t < on[1])[:5])
            assert not mix[int(on[0] * words.RATE):int(on[1] * words.RATE)].any()
        first = [min(k for k, s in enumerate(ch.sentences) if s.beat == b) for b, _ in ch.cards if b < len(ch.beats)]
        for k in first:  # the voice starts where its sentence is said to
            assert np.abs(mix[int(tl.sentences[k][0] * words.RATE):][:2400]).max() > 0


def test_a_figure_comes_and_goes_in_the_rest_between_beats_without_a_jump():
    for name in ("hash", "raft", "tcp"):
        plan, ch, spoken, tl = staged(globals()[name.upper() + "_PLAN"], globals()[name.upper()])
        ends = {b: max(e for (s, e), x in zip(tl.sentences, ch.sentences) if x.beat == b) for b in range(len(ch.beats))}
        starts = {b: min(s for (s, e), x in zip(tl.sentences, ch.sentences) if x.beat == b) for b in range(len(ch.beats))}
        for o in tl.overlays:
            for i in range(round(tl.seconds * stage.FPS)):  # eased over a dozen frames
                t, u = i / stage.FPS, (i + 1) / stage.FPS
                assert abs(o.alpha(u) - o.alpha(t)) < 0.25 and abs(o.veil(u) - o.veil(t)) < 0.25, (name, o, i)
            for b in range(len(ch.beats)):  # never coming or going while a sentence is said
                for t in (o.t0, o.t0 + o.fade_in, o.t1, o.t1 + o.fade_out):
                    assert not starts[b] < t < ends[b] or math.isinf(t), (name, o, b)
        for i in range(round(tl.seconds * stage.FPS)):  # through the paper: never two readable pictures at once
            t = i / stage.FPS
            live = [o.alpha(t) for o in tl.overlays if o.alpha(t) > 0]
            veil = max(o.veil(t) for o in tl.overlays)
            assert len(live) <= 1 and (not live or veil >= 0.999 or t < stage.LEAD_IN), (name, t, live, veil)
        if ch.figures[0]:
            assert tl.overlays[0].t0 < stage.LEAD_IN  # a chapter may begin on a figure
        if ch.figures[-1]:
            assert math.isinf(tl.overlays[-1].t1)  # and end on one


def test_a_moment_wholly_in_a_figure_does_not_draw_the_stage():
    plan, ch, spoken, tl = staged(HASH_PLAN, HASH)
    d = drawings_for(plan)
    svg = stage.frame(tl, d, round(40 * stage.FPS))
    assert ">five slots<" in svg and 'data-part' not in svg and svg.count("<svg") == 1
    fig = next(o for o in tl.overlays if o.kind == "figure")
    middle = stage.frame(tl, d, round((fig.t0 + 0.2) * stage.FPS))
    assert 'data-part' not in middle and ">five slots<" in middle and '<g opacity="' in middle  # coming in over paper
    going = stage.frame(tl, d, round((fig.t0 - stage.EXIT / 2) * stage.FPS))  # the stage going to the paper first
    assert ">five slots<" not in going and '<rect width="1920" height="1080" fill="#F2EEE6" opacity="' in going


def _find_move(events: tuple[runtime.Event, ...]) -> runtime.Event:
    for e in events:
        match e.direction:
            case MoveInDiagram():
                return e
            case Show() | Hide() | Dim() | LightInDiagram() | Draw() | Tint() | Write():
                pass
            case _ as never:
                assert_never(never)
    raise AssertionError("no MoveInDiagram event")


def _find_draw(events: tuple[runtime.Event, ...], part: str) -> runtime.Event:
    for e in events:
        match e.direction:
            case Draw(parts=parts):
                if parts == (part,):
                    return e
            case Show() | Hide() | Dim() | LightInDiagram() | MoveInDiagram() | Tint() | Write():
                pass
            case _ as never:
                assert_never(never)
    raise AssertionError(f"no Draw event for {part}")


def _find_write(events: tuple[runtime.Event, ...], part: str) -> runtime.Event:
    for e in events:
        match e.direction:
            case Write(part=written_part):
                if written_part == part:
                    return e
            case Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint():
                pass
            case _ as never:
                assert_never(never)
    raise AssertionError(f"no Write event for {part}")


def test_what_a_figure_looks_like_at_its_moments(tmp_path):
    """Pixels: the key's card fill lands in slot 0 when the sentence says it rests there, the arrow is drawn
    along its length, and a look leaves the rest quiet but readable."""
    plan, ch, spoken, tl = staged(HASH_PLAN, HASH)
    d, look = drawings_for(plan), cast.look(plan)
    move = _find_move(tl.events)
    draw = _find_draw(tl.events, "out_arrow")

    def at(t):
        frames.still(tl, d, t, tmp_path / "s.png")
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(tmp_path / "s.png"), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           capture_output=True, check=True)
        return np.frombuffer(r.stdout, np.uint8).reshape(1080, 1920, 3).astype(int)

    hexrgb = lambda h: np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)])
    before, after = at(move.t0 - 0.1), at(move.t1 + 0.5)
    slot = (slice(285, 295), slice(1585, 1595))  # inside slot 0, where the key's card rests, left of its word
    assert np.abs(before[slot] - hexrgb(look.colours["paper"])).max() < 6
    assert np.abs(after[slot] - hexrgb(look.colours["accent2"])).max() < 6
    home = (slice(440, 450), slice(140, 160))  # where the key was drawn
    assert np.abs(after[home] - hexrgb(look.colours["paper"])).max() < 6
    half = at(draw.t0 + (draw.t1 - draw.t0) * 0.5)
    ink = hexrgb(look.colours["ink"])
    near = lambda img, y, x: np.abs(img[y - 4:y + 4, x - 4:x + 4] - ink).sum(axis=2).min() < 40
    assert near(half, 510, 1240) and not near(half, 310, 1470)  # its start is drawn, its end not yet


def test_findings_name_what_is_wrong_only_for_a_moment():
    plan = plan_of(TCP_PLAN)
    ch = story.parse_chapter(TCP, plan, 1)
    found = runtime.findings(ch, plan, [speak(s) for s in ch.sentences])
    assert (3, "figure handshake: synack_label arrives while packet leaves") in [(k, w) for k, _, w in found]
    rplan = plan_of(RAFT_PLAN)
    rch = story.parse_chapter(RAFT, rplan, 1)
    rfound = runtime.findings(rch, rplan)  # no voice: word times guessed
    crossing = {k for k, _, w in rfound if "overlap while both can be read" in w or " lies over " in w}
    assert {5, 6} <= crossing <= {4, 5, 6}  # the copies leaving the leader (the first sets off in the gap before 5)
    assert all(isinstance(k, int) and isinstance(t, float) and isinstance(w, str) for k, t, w in found + rfound)
    hplan = plan_of(HASH_PLAN)
    hfound = runtime.findings(story.parse_chapter(HASH, hplan, 1), hplan)
    # This continuous-time finding is bounded below by the dense geometry test;
    # it falls between video frames, while the key passes toward its slot.
    assert len(hfound) == 1 and hfound[0][0] == 9
    assert "lies over func_label" in hfound[0][2]
    calm = story.parse_chapter(swap(TCP, "> handshake.show synack_label @answers", "> handshake.show synack_label @own"), plan, 1)
    assert not any("leaves" in w for _, _, w in runtime.findings(calm, plan, [speak(s) for s in calm.sentences]))
    assert runtime.findings(story.parse_chapter((FIXTURES / "hash" / "ch1.txt").read_text(), story.parse_plan(
        (FIXTURES / "hash" / "plan.txt").read_text(), 1), 1), story.parse_plan((FIXTURES / "hash" / "plan.txt").read_text(), 1)) == []


def test_hash_key_func_label_crossing_is_bounded_between_video_frames():
    plan = plan_of(HASH_PLAN)
    chapter = story.parse_chapter(HASH, plan, 1)
    spoken = [runtime._guess(s) for s in chapter.sentences]
    plain, kinds, where = runtime._plain(chapter)
    raw, _, seconds = stage._times(plain, runtime._said(plain, where, spoken))
    look = cast.look(plan)
    events = runtime._events(chapter, tuple(raw[j] for j in where), spoken, plan.figures, look)
    fig = plan.figures['hashing']
    tracks = runtime.tracks(fig, events, look.quiet)
    # All actual video frames, plus 300 Hz throughout every move. The only
    # permitted pair is key's rect / func_label, at subframes 16153..16156
    # (video-frame interval 1615..1616), at most 4/300 s. It is transient
    # because the key passes through on its way to the slot; neither rests here.
    samples = set(range(0, round(seconds * 300), 10))
    for event in events:
        if isinstance(event.direction, MoveInDiagram):
            samples.update(range(math.floor(event.t0 * 300), math.ceil(event.t1 * 300) + 1))
    hits = []
    for i in sorted(samples):
        mo = runtime.moment(fig, tracks, i / 300)
        matrices = figure.matrices(fig, mo.moves)
        text = {n: (mo.text[n.get('id')][1 if mo.text[n.get('id')][2] >= .5 else 0]
                    if n.get('id') in mo.text else figure.content(n)) for n in fig.texts}
        shown = {**mo.shown, **{p: 0. for p, d in mo.drawn.items() if d <= 0}}
        visible = {n: float(figure.visible(fig, n, shown) >= runtime.SEEN) for n in fig.painted}
        for problem in figure.type_problems(fig, matrices, text, visible, None, None, mo.order):
            if 'lies over func_label' in problem:
                assert 'the <rect> on line 13' in problem
                hits.append(i)
    assert hits == [16153, 16154, 16155, 16156]
    assert len(hits) / 300 <= 4 / 300
    assert not any(i % 10 == 0 for i in hits)  # no encoded 30 Hz frame overlaps


def _frame_at(video: Path, t: float) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(1080, 1920, 3).astype(int)


def _still_at(tl, d, t: float, tmp: Path) -> np.ndarray:
    frames.still(tl, d, t, tmp / "x.png")
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(tmp / "x.png"), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(1080, 1920, 3).astype(int)


def test_make_and_redo_draw_a_figure(monkeypatch, tmp_path):
    """The real stage, frames, sound and join, with the writers, drawer and voice replaced: make writes the
    figure's drawing beside the cast's, and a redo reads it back and draws the chapter again with it."""
    import asyncio
    from film import make, writers
    texts = {"ch": HASH}
    monkeypatch.setattr(writers, "warm", lambda *a, **k: None)
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (plan_of(HASH_PLAN, hashing=HASH_48_SVG), HASH_PLAN))
    monkeypatch.setattr(writers, "chapter", lambda plan, n, **k: (story.parse_chapter(texts["ch"], plan, n), texts["ch"]))
    monkeypatch.setattr(writers, "ask", lambda prompt, model="sonnet", on_line=None: CARD)
    monkeypatch.setattr(words, "speak", lambda text, ws, keep: speak(story.Sentence(text, tuple(ws), (), (), 0)))
    film = tmp_path / "film"
    asyncio.run(make.make("where a key goes in a hash table, on paper", 1, film))  # paper asked for, so kept
    assert (film / "cast" / "hashing.svg").read_text() == HASH_48_SVG
    kept = (film / "plan.txt").read_text()  # the plan as make keeps it: its look named (writers.named_look)
    assert "\nL paper |" in kept
    plan, ch, spoken, tl = staged(kept, HASH, hashing=HASH_48_SVG)
    t = _find_move(tl.events).t1 + 0.5
    assert np.abs(_frame_at(film / "film.mp4", t) - _still_at(tl, drawings_for(plan), t, tmp_path)).mean() < 2.0
    texts["ch"] = swap(HASH, "(owl goes to slot 0)", "(owl lands in slot 0)")
    asyncio.run(make.redo(film, 1, "say lands"))
    plan, ch, spoken, tl = staged(kept, texts["ch"], hashing=HASH_48_SVG)
    seen, want = _frame_at(film / "film.mp4", t), _still_at(tl, drawings_for(plan), t, tmp_path)
    assert np.abs(seen - want).mean() < 2.0
    title = (slice(90, 170), slice(110, 700))
    assert np.abs(seen[title] - want[title]).mean() < 4.0


# The breakers' round one: what the parser does not measure, it refuses --------------------------------

def _with(body: str) -> str:
    """The hashing figure with `body` drawn last."""
    return SVG["hashing"].replace("</svg>", body + "\n</svg>")


def _hue_figure(hue: str, extra: str = "", on_card: bool = False) -> str:
    """A small figure: a line in `hue` and a word in it, on the paper or on an accent2 card, and `extra` drawn last."""
    card = '<rect id="card" x="100" y="600" width="1720" height="200" fill="accent2"/>' if on_card else ""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">' + card
            + f'<path id="wave" d="M 120 500 L 600 500" stroke="{hue}" stroke-width="8" fill="none"/>'
            + f'<text id="word" x="120" y="{720 if on_card else 420}" font-size="48" fill="{hue}">{hue} light</text>'
            + extra + "</svg>")


def test_a_colour_that_is_the_subject_is_drawn_true_and_a_word_in_it_is_refused_where_it_cannot_be_read(monkeypatch):
    """red, orange, yellow, green, blue and violet (cast.HUE_NAMES), for a subject whose own colours matter: each is
    its own hue (cast.SHADES, its lightness moved at most HUE_SHIFT toward reading on the paper). A line in it is
    always drawn. A word in it passes where it reads (3:1 on what it is on); where no shade is both that hue and
    readable (yellow on light paper, red on cut's card) the word is refused with the way out, never inked or turned
    into mustard."""
    import test_cast
    paper = cast.look(story.Plan("t", "", "", "paper", {}, {}, ()))
    for which, lk in test_cast.every_look("paired")[::3]:
        monkeypatch.setattr(cast, "look", lambda plan, direction=None, lk=lk: lk)
        for hue in cast.HUE_NAMES:
            for on_card in (False, True):
                ground = lk.colours["accent2" if on_card else "paper"]
                svg = _hue_figure(hue, on_card=on_card)
                if cast._contrast(lk.colours[hue], ground) >= stage.CODE_SEEN:
                    fig = plan_of(HASH_PLAN, hashing=svg).figures["hashing"]
                    assert figure.paint(fig.texts[0], "fill", lk) == lk.colours[hue]
                else:
                    drawing_refused(svg, rf"word \('{hue} light'\) in {hue} cannot be read on .* draw the {hue} as a filled "
                                         "shape outlined in ink")
    monkeypatch.setattr(cast, "look", lambda plan, direction=None: paper)
    drawing_refused(_hue_figure("yellow"), "in yellow cannot be read on the paper")  # no shade of yellow reads there
    plan_of(HASH_PLAN, hashing=_hue_figure("yellow").replace(
        '<text id="word" x="120" y="420" font-size="48" fill="yellow">yellow light</text>', ""))  # near miss: the line alone


def test_a_hue_name_and_a_role_that_look_alike_are_never_in_one_figure(monkeypatch):
    """Breaker 1, round two, A: `red` was `warn` in every paper and words film. red is now apart from every look's warn
    by construction (cast.CONFUSE); orange is not, on night and words. A figure that uses a hue name and a role that
    look alike in its film's look is refused with what to do, as drawn and when a sentence tints a part."""
    import test_cast
    warn = '<rect id="bad" x="900" y="300" width="200" height="100" fill="warn"/>'
    for which, lk in test_cast.every_look("paired"):
        assert cast.distance(lk.colours["red"], lk.colours["warn"]) >= cast.CONFUSE, which
    night = cast.look(story.Plan("t", "", "", "night", {}, {}, ()))
    assert cast.distance(night.colours["orange"], night.colours["warn"]) < cast.CONFUSE
    monkeypatch.setattr(cast, "look", lambda plan, direction=None: night)
    plan_of(HASH_PLAN, hashing=_hue_figure("red", warn))  # red and the warning: apart
    drawing_refused(_hue_figure("orange", warn), r"in this film orange and the warning colour \(warn\) look alike .*: mark "
                                                 "the wrong value another way")
    plan_of(HASH_PLAN, hashing=_hue_figure("orange"))  # near miss: orange alone


def _texts(svg: str) -> dict:
    """Each text element of a frame by its id: (its colour, the opacity it is drawn at, all its holders' too)."""
    import xml.etree.ElementTree as ET
    out = {}

    def walk(e, op):
        op *= float(e.get("opacity", "1"))
        tag = e.tag.split("}")[-1]
        if tag in ("text", "g") and e.get("id"):
            out[e.get("id")] = (e.get("fill"), op)
        for c in e:
            walk(c, op)
    walk(ET.fromstring(svg), 1.0)
    return out


def test_a_tint_colours_a_parts_shapes_and_leaves_its_words_alone():
    """Breaker 1, finding 1: `tint key accent` painted the word on the key in the key's own colour."""
    tinted = swap(HASH, "> hashing.tint slot0 accent @rests", "> hashing.tint key accent @rests")
    plan, ch, spoken, tl = staged(HASH_PLAN, tinted)
    svg = stage.frame(tl, drawings_for(plan), round((tl.sentences[9][1] + 0.3) * stage.FPS))
    look = cast.look(plan)
    assert f'fill="{look.colours["accent"]}" stroke="{look.colours["ink"]}"' in svg  # the card's mass
    owl = re.search(r'<text [^>]*>owl</text>', svg)[0]
    assert look.colours["accent"] not in owl and cast._contrast(re.search(r'fill="(#\w+)"', owl)[1], look.colours["accent"]) >= 3
    chapter_refused(swap(HASH, "> hashing.tint slot0 accent @rests", "> hashing.tint title paper @rests"),
                    r"title \('owl goes to slot 0'\) cannot be read on the paper \(1.0:1, at least 3.0\): on paper use ink")
    passes(swap(HASH, "> hashing.tint slot0 accent @rests", "> hashing.tint title accent @rests"))  # 3.9:1 on paper


@pytest.mark.parametrize("direction", ["paper", "night", "cut"])
def test_a_text_on_the_paper_is_drawn_in_its_roles_colour_and_on_a_shape_the_parser_holds_it(direction):
    """Breaker 1, round two, N1 and N2: the runtime no longer picks a colour by guessing what is under a text. On
    the paper a named colour is drawn as the stage draws that role in the look (muted as its quiet ink where
    muted would not keep QUIET_INK); on a shape the writer's colour is checked against the real ground, and refused
    with what to write. `muted` on the function's accent2 box reads on paper and night; on cut, whose card is a tone
    the ground can see, it is refused with "use ink"; on a box of its own colour it is refused in every look."""
    plan_text = HASH_PLAN.replace("L paper", f"L {direction}")
    if direction == "cut":
        chapter_refused(HASH, r"func_label \('add the letters'\) cannot be read on the <rect> on line \d+ \([\d.]+:1, at least 3.0\): "
                              "on accent2 use ink", plan_text=plan_text, hashing=MUTED)
    else:
        passes(HASH, plan_text, hashing=MUTED)  # muted on the card reads on paper and night
    plan, ch, spoken, tl = staged(plan_text, HASH)  # the fixture writes it in ink: it reads in every look
    box = re.search(r'<rect [^>]*fill="accent2"[^>]*/>\s*<text [^>]*fill="muted">add the letters', MUTED)
    assert box
    on_muted = MUTED.replace(box[0], box[0].replace('fill="accent2"', 'fill="muted"'), 1)
    drawing_refused(on_muted, r"func_label \('add the letters'\) cannot be read on the <rect> on line \d+ \(1.0:1, at least 3.0\)",
                    plan=plan_text)  # near miss: the same label on a box of its own colour
    look, fig = cast.look(plan), plan.figures["hashing"]
    on_paper = {n.get("id") or n.line for n in fig.on_paper}
    assert {"title", "func_name", "slots_label"} <= on_paper and not {"func_label", "sum", "mod"} & on_paper
    t = tl.sentences[9][1]
    drawn = _texts(stage.frame(tl, drawings_for(plan), round(t * stage.FPS)))
    slots = next(n for n in fig.texts if n.get("id") == "slots_label")  # muted on the paper
    want = figure.role_of(look.colours["muted"], look)
    assert drawn["hashing-slots_label"][0] == want and cast._contrast(want, look.colours["paper"]) >= cast.QUIET_INK
    if cast._contrast(look.colours["muted"], look.colours["paper"]) < cast.QUIET_INK:  # all three looks: 4.2, 2.9, 2.0
        assert want == cast._mix(look.colours["paper"], look.colours["ink"], look.quiet)
    assert figure.paint(slots, "fill", look) == look.colours["muted"]


def test_a_wash_is_the_blend_it_is_and_a_gradient_or_an_edge_is_refused():
    wash = '<rect id="w" x="150" y="920" width="700" height="100" fill="ink" fill-opacity="0.12"/>'
    label = '<text id="label" x="200" y="990" font-size="56">letters add up</text>'
    plan_of(HASH_PLAN, hashing=_with(wash + label))  # ink on a faint ink wash: the blend, and it reads
    drawing_refused(_with(wash.replace('fill-opacity="0.12"', 'fill-opacity="0.9"') + label),
                    r"cannot be read on the <rect> on line 63 \(w\) \(1.\d:1, at least 3.0\): on ink use paper")
    drawing_refused(_with('<defs><linearGradient id="gr"><stop offset="0" stop-color="paper"/></linearGradient></defs>'
                          '<rect id="g" x="150" y="920" width="700" height="100" fill="url(#gr)"/>' + label), "gradients and glows are disallowed")
    drawing_refused(_with('<polygon id="tri" points="150,1040 850,1040 850,900" fill="ink"/>' + label), "lies across the edge of the <polygon>")
    plan_of(HASH_PLAN, hashing=_with('<polygon id="tri" points="700,1040 1000,1040 1000,900" fill="ink"/>' + label))  # beside it, in its box


@pytest.mark.parametrize("body, match", [
    ('<g id="token"><circle cx="300" cy="950" r="50" fill="ink"/></g><rect id="on_label" data-place="" x="860" y="720" width="200" height="70"/>',
     "the <circle> on line 6\\d lies over func_name"),  # breaker 1, finding 3: moved onto a label
])
def test_refuses_a_part_moved_over_a_label(body, match):
    moved = swap(HASH, "> hashing.tint slot0 accent @rests", "> hashing.move token -> on_label @rests")
    chapter_refused(moved, match, hashing=_with(body))
    passes(swap(HASH, "> hashing.tint slot0 accent @rests", "> hashing.move token -> on_label @rests"),  # near miss: beside it
           hashing=_with(body.replace('y="720"', 'y="820"')))


@pytest.mark.parametrize("cover, why", [
    ('<rect id="cover" x="300" y="940" width="400" height="80" fill="ink"/>', "lies over label"),
    ('<line id="slash" x1="250" y1="960" x2="750" y2="960" stroke="ink" stroke-width="30"/>', "lies over label"),
])
def test_refuses_a_shape_drawn_over_words(cover, why):
    label = '<text id="label" x="300" y="990" font-size="56">letters add up</text>'
    drawing_refused(_with(label + cover), "as the figure is first seen, the <(rect|line)> on line 6\\d .* " + why)
    plan_of(HASH_PLAN, hashing=_with(cover.replace('y1="960" ', 'y1="1030" ').replace('y2="960"', 'y2="1030"')
                                     .replace('x="300" y="940"', 'x="300" y="1000"') + label))  # under the baseline: fine


def test_cover_is_what_is_drawn_not_a_box():
    """Breaker 1, round two, N3, N4, N7, and lint's FALSE_COVER: a line covers where its stroke crosses the letters,
    a ring where its band does, a marker with its line; an unfilled shape covers nothing inside it; a line not yet
    drawn covers nothing; the room under a baseline is not the text."""
    label = '<text id="label" x="600" y="990" font-size="56">letters add up</text>'
    plan_of(HASH_PLAN, hashing=_with(label + '<line id="d" x1="300" y1="1060" x2="560" y2="900" stroke="ink" stroke-width="30"/>'))
    plan_of(HASH_PLAN, hashing=_with(label + '<circle id="ring" cx="800" cy="975" r="300" fill="none" stroke="ink" stroke-width="12"/>'))
    plan_of(HASH_PLAN, hashing=_with(label + '<rect id="z" x="560" y="930" width="500" height="80" fill="ink" fill-opacity="0"/>'))
    drawing_refused(_with(label + '<circle id="ring" cx="800" cy="975" r="150" fill="none" stroke="ink" stroke-width="12"/>'),
                    "the <circle> on line 63 \\(ring\\) lies over label")
    drawing_refused(_with(label + '<line id="a" x1="200" y1="975" x2="588" y2="975" stroke="ink" stroke-width="4" marker-end="url(#head)"/>'),
                    "the <line> on line 63 \\(a\\) lies over label")  # its line stops short; its head (5 strokes) does not
    plan_of(HASH_PLAN, hashing=_with(label + '<line id="a" x1="200" y1="975" x2="560" y2="975" stroke="ink" stroke-width="4" marker-end="url(#head)"/>'))
    plan_of(HASH_PLAN, hashing=_with(label + '<line id="dr" data-draw="" x1="550" y1="975" x2="1200" y2="975" stroke="ink" stroke-width="6"/>'))
    plan = plan_of(TCP_PLAN)  # the packet skims under "SYN seq=100": no finding of it any more
    ch = story.parse_chapter(TCP, plan, 1)
    assert not [w for _, _, w in runtime.findings(ch, plan, [speak(s) for s in ch.sentences]) if "syn_label" in w]


def test_marker_units_user_space_on_use_measures_pixels_not_strokes():
    """`markerUnits="userSpaceOnUse"` measures markerWidth in user-space pixels, not stroke widths;
    omitted `markerUnits` keeps SVG's `strokeWidth` default."""
    label = '<text id="label" x="600" y="990" font-size="56">letters add up</text>'
    px_defs = (
        '<defs><marker id="px_head" viewBox="0 0 18 14" refX="16" refY="7" '
        'markerWidth="18" markerHeight="14" markerUnits="userSpaceOnUse" orient="auto">'
        '<path d="M 0 0 L 18 7 L 0 14 Z" fill="ink"/></marker></defs>'
    )
    sw_defs = (
        '<defs><marker id="sw_head" viewBox="0 0 18 14" refX="16" refY="7" '
        'markerWidth="18" markerHeight="14" orient="auto">'
        '<path d="M 0 0 L 18 7 L 0 14 Z" fill="ink"/></marker></defs>'
    )
    # 18 px arrowhead on a 5 px stroke, ending 30 px left of the label: passes under userSpaceOnUse
    # (18 px < 32 px), refuses under default strokeWidth (18 * 5 = 90 px > 32 px).
    line_px_clear = '<line id="a" x1="200" y1="975" x2="570" y2="975" stroke="ink" stroke-width="5" marker-end="url(#px_head)"/>'
    line_px_hit = '<line id="a" x1="200" y1="975" x2="590" y2="975" stroke="ink" stroke-width="5" marker-end="url(#px_head)"/>'
    line_sw_hit = '<line id="a" x1="200" y1="975" x2="570" y2="975" stroke="ink" stroke-width="5" marker-end="url(#sw_head)"/>'
    line_sw_clear = '<line id="a" x1="200" y1="975" x2="500" y2="975" stroke="ink" stroke-width="5" marker-end="url(#sw_head)"/>'

    plan_of(HASH_PLAN, hashing=_with(px_defs + label + line_px_clear))
    drawing_refused(_with(px_defs + label + line_px_hit), r"the <line> on line \d+ \(a\) lies over label")
    drawing_refused(_with(sw_defs + label + line_sw_hit), r"the <line> on line \d+ \(a\) lies over label")
    plan_of(HASH_PLAN, hashing=_with(sw_defs + label + line_sw_clear))


@pytest.mark.parametrize("attr, why", [  # breaker 1, findings 6, 7, 9, 11: each names what to write instead
    ('letter-spacing="120"', "letter-spacing on <text> is not measured.*spaced letters are not measured"),
    ('word-spacing="1500"', "word-spacing .*single spaces"), ('dx="900"', "dx .*put the offset into x"),
    ('textLength="2400"', "textLength .*own width"), ('rotate="90"', "rotate on <text> .*level"),
    ('writing-mode="tb"', "writing-mode .*left to right"), ('baseline-shift="-300"', "baseline-shift on <text>"),
    ('dominant-baseline="middle"', 'dominant-baseline is not measured: drop it and set y="1010"'),
    ('display="none"', "display .*data-hidden"), ('visibility="hidden"', "visibility .*data-hidden"),
    ('opacity="0.03"', "a text is shown whole or hidden"), ('font-style="italic"', "Geist has no italic"),
    ('direction="rtl"', "left to right"), ('stroke="ink"', "a text is filled, not outlined"),
    ('xml:space="preserve"', "single spaces"), ('fill="currentColor"', "colours are the film's, by name"),
    ('fill="url(#head)"', "a text's colour is a name"), ('clip-path="url(#head)"', "never clipped"),
    ('transform="rotate(180 600 960)"', "level or turned a quarter, never skewed or stretched"),
    ('transform="translate(nan 0)"', "a number of pixels"), ('transform="scale(inf)"', "a number of pixels"),
])
def test_refuses_a_text_attribute_the_measure_does_not_read(attr, why):
    drawing_refused(_with(f'<text id="label" x="200" y="990" font-size="56" {attr}>letters add up</text>'), why)


def test_refuses_what_hides_or_skews_a_text_from_above_it_and_a_text_where_it_is_never_measured():
    label = '<text id="label" x="40" y="5333" font-size="60">letters add up</text>'
    drawing_refused(_with(f'<g id="g1" transform="scale(6 0.18)">{label}</g>'), "never skewed or stretched")
    drawing_refused(_with(f'<g id="g1" transform="translate(300 940) skewX(80)"><text x="0" y="0" font-size="56">a</text></g>'),
                    "never skewed or stretched")
    plan_of(HASH_PLAN, hashing=_with('<text id="axis" x="60" y="1000" font-size="40" transform="rotate(-90 60 1000)">'
                                     'count</text>'))  # near miss: an axis label turned a quarter, measured as turned
    drawing_refused(_with('<defs><clipPath id="c"><rect width="10" height="10"/></clipPath></defs><g id="g1" clip-path="url(#c)">'
                          '<text x="200" y="990" font-size="56">cut</text></g>'), "clip-path on <g> .*never clipped")
    drawing_refused(_with('<g id="g1" opacity="0.5"><text x="200" y="990" font-size="56">faint</text></g>'), "shown whole or hidden")
    drawing_refused(_with('<defs><marker id="m2" markerWidth="30" markerHeight="30"><text x="0" y="60" font-size="20">left</text>'
                          '</marker></defs>'), "a text inside a definition")
    drawing_refused(_with('<svg x="0" y="0" width="100" height="100"><rect width="10" height="10"/></svg>'), "an <svg> inside")
    drawing_refused(_with('<rect x="0" y="0" width="10" height="10" fill="currentColor"/>'), "colours are the film's")
    drawing_refused(_with('<text x="200" y="990" font-size="56">ハッシュ 😀</text>'), "is not in Geist, so it would be drawn as a box")
    drawing_refused(_with("<g>" * 30 + "</g>" * 30), "levels deep")
    drawing_refused(_with('<rect x="0" y="0" width="1" height="1"/>' * 400), "more than 400 elements")
    plan_of(HASH_PLAN, hashing=_with('<g id="g1" transform="translate(100 900) scale(1.5)" font-size="40" text-anchor="start">'
                                     '<text x="0" y="40">even</text></g>'))  # near miss: moved and evenly scaled


def test_refuses_a_text_running_into_a_box_or_out_of_a_circle():
    """Breaker 1, finding 11: a text starting outside a rect and running into it, or out of a circle, passed."""
    label = '<text id="label" x="200" y="990" font-size="56">letters add up key value</text>'
    drawing_refused(_with('<rect id="r" x="600" y="900" width="400" height="150" fill="accent2"/>' + label),
                    "lies across the edge of the <rect> on line 63")
    drawing_refused(_with('<circle id="c" cx="500" cy="970" r="120" fill="accent2"/>'
                          '<text id="label" x="500" y="990" font-size="56" text-anchor="middle">letters add up key</text>'),
                    "lies across the edge of the <circle> on line 63")
    drawing_refused(_with('<path id="p" d="M 300 900 H 700 V 1040 H 300 Z" fill="accent2"/>'
                          '<text id="label" x="500" y="990" font-size="56" text-anchor="middle">letters add up key value</text>'),
                    "lies across the edge of the <path> on line 63")  # a path's outline too, now
    plan_of(HASH_PLAN, hashing=_with('<rect id="r" x="900" y="900" width="400" height="150" fill="accent2"/>' + label.replace(
        "letters add up key value", "letters add up")))  # near miss: it stops short of the box


def test_a_size_in_a_message_does_not_contradict_the_floor():
    """33.6 px is not "34 px" in a message that says the floor is 34."""
    drawing_refused(_with('<text x="200" y="990" font-size="33.6">small</text>'), "is set at 33.6 px; words on screen are at least 34 px")
    drawing_refused(_with('<g transform="scale(0.99)"><text x="200" y="990" font-size="34">small</text></g>'), "is set at 33.6 px")


def test_a_written_text_keeps_what_it_inherits():
    """Breaker 1, finding 4: a text whose anchor sits on its group read "slbtone" once written."""
    body = '<g id="gp" text-anchor="middle" font-size="60" font-weight="600"><text id="w" x="600" y="990">slot one</text></g>'
    text = swap(HASH, "> hashing.write sum (50) @fifty", "> hashing.write sum (50) @fifty\n> hashing.write w (slot two) @Added")
    plan = plan_of(HASH_PLAN, hashing=_with(body))
    ch = story.parse_chapter(text, plan, 1)
    spoken = [speak(s) for s in ch.sentences]
    tl = stage.stage(ch, plan, drawings_for(plan), spoken, cast.look(plan))
    ev = _find_write(tl.events, "w")
    svg = stage.frame(tl, drawings_for(plan), round((ev.t1 + 0.5) * stage.FPS))
    group = re.search(r'<g [^>]*font-size="60" font-weight="600" text-anchor="start"[^>]*>((?:<text [^>]*>.</text>)+)</g>', svg)
    xs = [float(x) for x in re.findall(r'x="([\d.]+)"', group[1])]
    from film import screens
    width = screens.advance("slot two", 60, "Geist", 600)
    assert abs(xs[0] - (600 - width / 2)) < 0.5 and len(xs) == len("slottwo")  # centred on x as its group says


def test_a_place_inside_a_part_goes_where_its_part_goes():
    """Breaker 1, finding 5: the table slid down, and the key went to where slot 0 had been drawn."""
    d = SVG["hashing"].replace('<rect id="in_slot0" data-place="" x="1515" y="262" width="270" height="86"/>', '').replace(
        '<rect x="1500" y="250" width="300" height="110" rx="12" fill="paper" stroke="ink" stroke-width="5"/>\n    </g>',
        '<rect x="1500" y="250" width="300" height="110" rx="12" fill="paper" stroke="ink" stroke-width="5"/>\n'
        '      <rect id="in_slot0" data-place="" x="1515" y="262" width="270" height="86"/>\n    </g>', 1).replace(
        "</svg>", '<rect id="lower" data-place="" x="1250" y="200" width="345" height="740"/>\n</svg>')
    text = swap(HASH, "> hashing.look mod @nothing", "> hashing.move table -> lower @nothing")
    plan = plan_of(HASH_PLAN, hashing=d)
    ch = story.parse_chapter(text, plan, 1)
    fig, st = plan.figures["hashing"], figure.initial(plan.figures["hashing"])
    for s in ch.sentences:
        for c in s.changes:
            st = figure.apply(fig, st, c) if figure._in_diagram(c) else st
    m, _, _ = figure.view(fig, st)
    key, slot = figure.box_of(fig, list(fig.parts["key"].walk()), m), figure.box_of(fig, [fig.places["in_slot0"]], m)
    assert abs(key[0] + key[2] / 2 - (slot[0] + slot[2] / 2)) < 1 and abs(key[1] + key[3] / 2 - (slot[1] + slot[3] / 2)) < 1
    tl = stage.stage(ch, plan, drawings_for(plan), [speak(s) for s in ch.sentences], cast.look(plan))
    mo = runtime.moment(fig, dict(tl.tracks_of)["hashing"], tl.sentences[9][1] + 1)
    mm = figure.matrices(fig, mo.moves)
    key2, slot2 = figure.box_of(fig, list(fig.parts["key"].walk()), mm), figure.box_of(fig, [fig.places["in_slot0"]], mm)
    assert abs(key2[1] + key2[3] / 2 - (slot2[1] + slot2[3] / 2)) < 1  # and the frame agrees with the parser
    chapter_refused(swap(HASH, "> hashing.look mod @nothing", "> hashing.move table -> in_slot0 @nothing"), "a part cannot go to a place it carries",
                    hashing=d)


@pytest.mark.parametrize("svg, text, match", [  # breaker 1, finding 8
    ('<text id="l1" x="300" y="900" font-size="48">hash</text><text id="l2" x="300" y="960" font-size="48">function</text>', HASH,
     "the texts read in order shows the term 'hash function' as the beat begins"),
    ('<text id="early" data-hidden="" x="200" y="990" font-size="48">the remainder</text>',
     swap(HASH, "> hashing.write sum (50) @fifty", "> hashing.write sum (50) @fifty\n> hashing.show early @Added\n> hashing.hide early @fifty"),
     "early .* shows the term 'remainder' in this sentence"),
    ('<text id="l1" x="200" y="990" font-size="48">hash​function</text>', HASH, "is not in Geist|shows the term 'hash function'"),
])
def test_refuses_a_term_shown_early_by_any_spelling_of_it(svg, text, match):
    chapter_refused(text, match, hashing=_with(svg))


def test_a_term_on_two_lines_shown_on_its_sentence_passes():
    svg = _with('<g id="name2" data-hidden=""><text x="300" y="900" font-size="48">hash</text>'
                '<text x="300" y="960" font-size="48">function</text></g>')
    passes(swap(HASH, "> hashing.show func_name @hash", "> hashing.show func_name, name2 @hash"), hashing=svg)
    chapter_refused(swap(HASH, "T Same key, same slot", "T Same key, same remain­der"),  # a soft hyphen on a card
                    "is not in Geist|the card shows 'remainder'")


def test_a_dashed_line_keeps_its_dashes_while_it_is_drawn():
    """Breaker 1, finding 10: the dashes popped in at the end of the draw."""
    body = '<line id="dash" data-draw="" x1="200" y1="990" x2="1300" y2="990" stroke="ink" stroke-width="6" stroke-dasharray="30 20"/>'
    text = swap(HASH, "> hashing.tint slot0 accent @rests", "> hashing.draw dash @rests")
    plan = plan_of(HASH_PLAN, hashing=_with(body))
    ch = story.parse_chapter(text, plan, 1)
    tl = stage.stage(ch, plan, drawings_for(plan), [speak(s) for s in ch.sentences], cast.look(plan))
    ev = _find_draw(tl.events, "dash")
    half = stage.frame(tl, drawings_for(plan), round((ev.t0 + ev.t1) / 2 * stage.FPS))
    line = re.search(r'<line [^>]*id="hashing-dash"[^>]*>', half)[0]
    assert 'stroke-dasharray="30 20"' in line and 'mask="url(#hashing-dash-reveal)"' in line and 'id="hashing-dash-reveal"' in half


# Round two --------------------------------------------------------------------------------------------

def test_a_drawings_faults_are_reported_together():
    """Breaker 1, round two: a pasted drawing with five faults took five rounds; every fault comes in one."""
    bad = ('<g id="pipe" style="fill: ink"><text x="200" y="990" font-size="40" letter-spacing="2">a</text></g>'
           '<text x="600" y="990" font-size="40" dominant-baseline="middle">b</text><g id="g2" opacity="0.5">'
           '<text x="900" y="990" font-size="40">c</text></g><rect x="0" y="0" width="10" height="10" fill="currentColor"/>')
    r = drawing_refused(_with(bad), "style on <g>")
    for why in ("letter-spacing on <text>", "dominant-baseline is not measured", "shown whole or hidden", "colours are the film's"):
        assert why in str(r), why
    assert str(r).count("\nline ") == 4


def test_what_has_arrived_goes_with_its_places_holder():
    """Breaker 1, round two, finding 5 back: the key arrived in slot 0, then the table moved, and the key stayed."""
    d = SVG["hashing"].replace('<rect id="in_slot0" data-place="" x="1515" y="262" width="270" height="86"/>', '').replace(
        '<rect x="1500" y="250" width="300" height="110" rx="12" fill="paper" stroke="ink" stroke-width="5"/>\n    </g>',
        '<rect x="1500" y="250" width="300" height="110" rx="12" fill="paper" stroke="ink" stroke-width="5"/>\n'
        '      <rect id="in_slot0" data-place="" x="1515" y="262" width="270" height="86"/>\n    </g>', 1).replace(
        "</svg>", '<rect id="lower" data-place="" x="1250" y="200" width="345" height="740"/>\n</svg>')
    text = swap(HASH, "> card.matched (owl) @find", "> card.matched (owl) @find")
    text = swap(text, "B Finding it again takes the same road.", "B Finding it again takes the same road.")
    text = swap(text, "> hashing.tint slot0 accent @rests", "> hashing.move table -> lower")  # after the key has landed
    plan = plan_of(HASH_PLAN, hashing=d)
    ch = story.parse_chapter(text, plan, 1)
    fig = plan.figures["hashing"]
    st = figure.initial(fig)
    for s in ch.sentences:
        for c in s.changes:
            st = figure.apply(fig, st, c) if figure._in_diagram(c) else st
    m, _, _ = figure.view(fig, st)
    key, slot = figure.box_of(fig, list(fig.parts["key"].walk()), m), figure.box_of(fig, [fig.places["in_slot0"]], m)
    assert abs(key[1] + key[3] / 2 - (slot[1] + slot[3] / 2)) < 1 and abs(slot[1] - 262) > 10  # the slot moved; the key with it
    tl = stage.stage(ch, plan, drawings_for(plan), [speak(s) for s in ch.sentences], cast.look(plan))
    mo = runtime.moment(fig, dict(tl.tracks_of)["hashing"], tl.sentences[9][1] + 2)
    mm = figure.matrices(fig, mo.moves)
    key2, slot2 = figure.box_of(fig, list(fig.parts["key"].walk()), mm), figure.box_of(fig, [fig.places["in_slot0"]], mm)
    assert abs(key2[1] + key2[3] / 2 - (slot2[1] + slot2[3] / 2)) < 1 and abs(slot2[1] - slot[1]) < 1  # the frame agrees


def test_the_stage_holds_still_before_a_card_until_the_paper_covers_it():
    """Breaker 2, round two, B: before a card the camera pulled out and windows came back, unvoiced."""
    plan, ch, spoken, d, tl = _closure_with_cards()
    card = next(o for o in tl.overlays if o.kind == "card" and o.hold < math.inf)
    first = stage.frame.__wrapped__(tl, d, round(card.hold * stage.FPS))
    for t in (card.hold + 0.1, card.hold + 0.8, card.t0 - stage.EXIT / 2):  # the picture the last sentence left
        svg = stage.frame(tl, d, round(t * stage.FPS))
        assert svg.startswith(first[:-len("</svg>")])
    assert card.hold == max(e for (_, e), s in zip(tl.sentences, ch.sentences) if s.beat < 1) + stage.POSE


def test_no_window_is_declared_while_a_figure_or_a_card_covers_the_frame():
    """Breaker 2, round two, A: the loan fixture with a card, a figure beat and a closing card, as the breaker made it."""
    from film import screens
    root = FIXTURES / "loan"
    plan_text = (root / "plan.txt").read_text().replace("\nH 1", "\nF handshake | the desk's request crossing the network\nH 1")
    text = (root / "ch1.txt").read_text()
    for drop in ("S The holds list beside it is empty, so nobody else is waiting for this book.\n> desk.holds @holds\n",
                 "S The branch above it says where the book leaves from, the Central Library.\n> desk.branch @branch\n"):
        text = swap(text, drop, "")
    text = swap(text, "S The cataloguer's note says it is the second edition, kept on shelf 005.13.\n> catalogue.note @note\n",
                "T Across the network\nB The desk asks the server.\nS Saving the loan sends a message from the desk, the client, "
                "to the server.\n> handshake.look client, server @client\nS The server answers, and the two are connected for a "
                "moment.\n> handshake.draw syn @answers\n> handshake.write server_state (connected) @connected\n") + "T Both screens agree\n"
    plan = story.parse_plan(plan_text, 1, {"handshake": SVG["handshake"]})
    ch = story.parse_chapter(text, plan, 1)
    drawings = {m: screens.drawing(plan.screens[m]) for m in plan.screens}
    tl = stage.stage(ch, plan, drawings, [speak(s) for s in ch.sentences], cast.look(plan))
    declared = stage.standing(tl, drawings)
    covered = [(o.t0 - stage.EXIT, o.t1 + o.fade_out + stage.EXIT + stage.BREATH) for o in tl.overlays]
    assert declared and len(tl.overlays) == 3
    for who, a, b, *_ in declared:
        assert not any(a < c1 - 1e-6 and c0 < b - 1e-6 for c0, c1 in covered), (who, a, b, covered)
    assert any(a >= covered[1][1] - 1e-6 for _, a, *_ in declared)  # and they begin again once the paper is gone
    held = [e for e in declared if e[1] == tl.overlays[0].hold]
    assert held and all(e[5] is None for e in held)  # while the stage holds, each window stands where it stood


def test_the_small_figure_in_the_design_parses_and_its_beat_ends_clean(tmp_path):
    """DESIGN.md, "Figures", "A whole small one": what a first writer copies works as written."""
    design = (Path(__file__).parent.parent / "DESIGN.md").read_text()
    svg = re.search(r"```svg\n(.*?)```", design, re.S)[1]
    beat = re.search(r"```\n(B The key finds its slot\..*?)```", design, re.S)[1]
    look = cast.look(story.Plan("t", "", "", "paper", {}, {}, ()))
    fig = figure.parse("pipe", "a key's trip", svg, look)
    st = figure.initial(fig)
    for line in (l[2:] for l in beat.splitlines() if l.startswith("> ")):
        st = figure.apply(fig, st, figure.change(line.rsplit(" @", 1)[0], fig, None, lambda id_, why: pytest.fail(why)))
    assert figure.problems(fig, st, look) == [] and st.at == {"key": "in_slot"} and st.shown["name"] == 1.0
    runtime.whole(fig, look, tmp_path / "pipe.png")


def test_a_part_can_start_quiet_and_a_figure_can_be_seen_whole(tmp_path):
    svg = SVG["hashing"].replace('<g id="table">', '<g id="table" data-quiet="">')
    plan = plan_of(HASH_PLAN, hashing=svg)
    fig = plan.figures["hashing"]
    assert figure.initial(fig).quiet == {"table"}
    tl = stage.stage(*[story.parse_chapter(HASH, plan, 1)][:1], plan, drawings_for(plan),
                     [speak(s) for s in story.parse_chapter(HASH, plan, 1).sentences], cast.look(plan))
    svg_ = stage.frame(tl, drawings_for(plan), round((next(o for o in tl.overlays if o.kind == "figure").t0 + 1) * stage.FPS))
    assert re.search(r'<g id="hashing-table" opacity="0\.\d+"', svg_)
    runtime.whole(fig, cast.look(plan), tmp_path / "whole.png")
    assert (tmp_path / "whole.png").read_bytes()[:4] == b"\x89PNG"


def test_figure_sentences_start_on_whole_frames_and_later_sentences_are_shift_invariant():
    """Snapping sentence starts to whole frames makes later figure sentences byte-identical when an
    earlier sentence changes duration by a non-integer number of frames."""
    plan = plan_of(HASH_PLAN)
    ch = story.parse_chapter(HASH, plan, 1)
    drawings = drawings_for(plan)
    look = cast.look(plan)
    spoken_a = [speak(s) for s in ch.sentences]
    # Shift sentence 0's duration by a non-integer frame delta (0.143 s = 4.29 frames)
    s0 = spoken_a[0]
    pad = np.zeros(round(0.143 * words.RATE), np.float32)
    spoken_b = [dataclasses.replace(s0, samples=np.concatenate([s0.samples, pad])), *spoken_a[1:]]
    tl_a = stage.stage(ch, plan, drawings, spoken_a, look)
    tl_b = stage.stage(ch, plan, drawings, spoken_b, look)
    for spans in (tl_a.sentences, tl_b.sentences):
        for s_start, _ in spans:
            assert abs(s_start * stage.FPS - round(s_start * stage.FPS)) < 1e-6
    for k in range(1, len(ch.sentences)):
        a0, b0 = round(tl_a.sentences[k][0] * stage.FPS), round(tl_b.sentences[k][0] * stage.FPS)
        a1 = round(tl_a.sentences[k + 1][0] * stage.FPS) if k + 1 < len(ch.sentences) else frames.frame_count(tl_a)
        b1 = round(tl_b.sentences[k + 1][0] * stage.FPS) if k + 1 < len(ch.sentences) else frames.frame_count(tl_b)
        n = min(a1 - a0, b1 - b0)
        assert [stage.frame(tl_a, drawings, a0 + j) for j in range(n)] == [
            stage.frame(tl_b, drawings, b0 + j) for j in range(n)
        ], f"figure sentence {k} differed after earlier duration shift"


