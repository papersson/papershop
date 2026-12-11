"""Legibility: the words are on their things, the picture fills the frame, the quiet stays readable.

Properties of whole timelines made from real films' text and drawings (tests/fixtures/<film>/, public
questions), measured on the SVG a frame is drawn from, so they hold whatever the stage does inside.
The voice is replaced by a steady synthetic one: the rules are about places and words, not timing.
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from functools import cache
from pathlib import Path
from typing import assert_never

import numpy as np
import pytest

from film import cast, lint, story, words
from film.direction import (
    Dim,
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
from film.lint import LEAST_LINE, LEAST_TEXT, inside, overlap, part_box, read, view  # noqa: F401  (the frame's reading)
from film.pictures import continuity, stage
from film.pictures.stage import FPS, HEIGHT, WIDTH

FIXTURES = Path(__file__).parent / "fixtures"
FILMS = ("hash", "mrna", "tcp", "fridge", "chain", "closure", "tcp2")  # chain: a key hung on another key in a bucket;
# closure: a code panel beside drawings; tcp2: an envelope with two numbered fields resting in a server (judged runs)
LEAST_QUIET = 4.5  # contrast of a quiet member's ink against the paper: WCAG AA for text, so its words read


def speak(s: story.Sentence) -> words.Spoken:
    t, starts, ends = 0.0, [], []
    for w in s.words:
        starts.append(t)
        t += 0.1 + 0.05 * len(w)
        ends.append(t)
        t += 0.04
    return words.Spoken(np.zeros(int(ends[-1] * words.RATE), np.float32), tuple(starts), tuple(ends))


def _drawing(text, member):
    try:
        return cast.parse_drawing(text, member)
    except story.Refusal as r:  # a weak pose is accepted by the film too (folder.Folder.drawing)
        return r.drawing


@cache
def film(name, n=1):
    root = FIXTURES / name
    text = (root / "plan.txt").read_text()
    plan = story.parse_plan(text, sum(l.startswith("H ") for l in text.splitlines()))
    ch = story.parse_chapter((root / f"ch{n}.txt").read_text(), plan, n)
    drawings = {m: _drawing((root / f"cast/{m}.txt").read_text(), plan.cast[m]) for m in plan.cast}
    tl = stage.stage(ch, plan, drawings, [speak(s) for s in ch.sentences], cast.look(plan))
    return plan, ch, drawings, tl


# Reading a frame's SVG: every shape and every piece of type, where it is on the 1080p frame ----------

def seen(name, n=1):
    """The film's chapter as the lint reads it (film/lint.py, which holds the frame's reading and the rules)."""
    plan, ch, drawings, tl = film(name, n)
    return lint.Seen(plan, ch, tl, drawings)


def near(p, q, gap):
    return overlap((p[0] - gap, p[1] - gap, p[2] + 2 * gap, p[3] + 2 * gap), q) > 0


def frames_of(tl, step=3):
    return range(0, round(tl.seconds * FPS), step)


# The words belong on the things ----------------------------------------------------------------------

def expected_name(a, t):
    """An instance's name; a member without one shows the latest words the direction gave it."""
    return a.id.partition(":")[2] or next((v for s, _, v in reversed(a.values) if s <= t), "")


@pytest.mark.parametrize("name", FILMS)
def test_a_labelled_member_shows_its_name_inside_itself_large_enough_to_read(name):
    plan, ch, drawings, tl = film(name)
    faults = []
    for i in frames_of(tl):
        t = i / FPS
        svg = stage.frame(tl, drawings, i)
        texts = read(svg)[0]
        for a, box, op in stage.scene(tl, t):
            d = drawings.get(a.member)
            want = expected_name(a, t) if a.kind == "drawing" and d.label else ""
            if not want or op <= 0.06:  # fading in or out: the reader drops type at 0.05
                continue
            seen = view(tl, t, box)
            hits = [x for x in texts if x[0] == stage._thin(want) and inside(x[1:5], seen, 0.05 * seen[2] + stage.RISE)]
            if not hits and any(s <= t < s + stage.FADE and any(p < s for p, _, _ in a.values)
                   for s, _, _ in a.values):
                root = ET.fromstring(svg)
                parents = {child: parent for parent in root.iter() for child in parent}
                def belongs(node):
                    while node in parents:
                        node = parents[node]
                        if node.get('data-replacement') == stage._thin(want):
                            return True
                    return False
                glyphs = [value for node, value in continuity._texts(root, .05, visible=False) if belongs(node)]
                assert glyphs, (name, i, a.id, 'replacement lost its glyphs')
                for glyph in glyphs:
                    width = len(glyph.words) * .6 * glyph.size
                    assert inside((glyph.x, glyph.y - .72 * glyph.size, width, .8 * glyph.size), seen,
                                  .05 * seen[2] + stage.RISE), (name, i, a.id, glyph, seen)
                    assert glyph.size >= LEAST_TEXT - .5, (name, i, a.id, glyph)
                hits += [(want, 0, 0, 0, 0, min(g.size for g in glyphs))]
            if not hits:
                faults.append((round(t, 2), a.id, "not written on it"))
            elif max(x[5] for x in hits) < LEAST_TEXT - 0.5:
                faults.append((round(t, 2), a.id, f"{max(x[5] for x in hits):.0f} px"))
    assert faults == [], faults[:12]


@pytest.mark.parametrize("name", FILMS)
def test_members_at_rest_never_pile_up(name):
    """Any two members resting in others, in one host or in two, apart; one resting in the other aside."""
    assert lint.piled(seen(name)) == []


@pytest.mark.xfail(strict=True, reason="a pointer comes from one side only, as drawn; turning it to the side with room is not built")
def test_a_pointer_lies_across_no_other_member():
    assert lint.piled(seen("hash"), pointers=True) == []


@pytest.mark.parametrize("name", FILMS)
def test_a_pointer_touches_its_target_and_keeps_off_its_words(name):
    plan, ch, drawings, tl = film(name)
    byid, faults = {a.id: a for a in tl.tracks}, []
    for i in frames_of(tl):
        t = i / FPS
        boxes = {a.id: b for a, b, _ in stage.scene(tl, t)}
        for a, box, _ in stage.scene(tl, t):
            dock = stage.docked(a, t)
            host = dock.split(".")[0]
            if not dock or host not in boxes or not drawings[byid[host].member].label or not stage.docked(byid[host], t) or \
                    any(m.t0 <= t < m.t1 for m in a.moves + byid[host].moves):  # a pointer: on something itself resting
                continue
            d, hd, part = drawings[a.member], drawings[byid[host].member], dock.split(".", 1)[1]
            tip = plan.cast[a.member].parts[0]  # the part the plan named: what does the pointing
            body = [part_box(d, p, box) for p in d.nesting if p != tip and not stage._under(d, p, tip) and p not in plan.cast[a.member].parts]
            label, k = hd.label, boxes[host][2] / hd.box[2]
            lb = (boxes[host][0] + (label[1] - hd.box[0]) * k, boxes[host][1] + (label[2] - hd.box[1]) * k, label[3] * k, label[4] * k)
            if any(overlap(b, lb) > 4 for b in body):
                faults.append((round(t, 2), a.id, "covers the words"))
            if not near(part_box(d, tip, box), part_box(hd, part, boxes[host]), 12):
                faults.append((round(t, 2), a.id, "does not touch"))
    assert faults == [], faults[:12]


# The picture fills the frame ----------------------------------------------------------------------------

@pytest.mark.parametrize("name", FILMS)
def test_no_member_and_no_words_are_too_small_to_read(name):
    assert lint.too_small(seen(name)) == []


@pytest.mark.parametrize("name", FILMS)
def test_the_group_on_stage_fills_the_frame_on_every_sentence(name):
    assert lint.unfilled(seen(name)) == []  # a close shot is framed by the camera's own rule (test_stage), on its part


# The quiet stays readable ---------------------------------------------------------------------------------

def _contrast(a, b):
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("direction", [d for d in cast.DIRECTIONS if cast.DIRECTIONS[d]])
def test_a_quiet_member_keeps_its_ink_readable(direction):
    plan = film("hash")[0]
    lk = cast.look(plan, direction)
    paper, ink = lk.colours["paper"], lk.colours["ink"]
    assert _contrast(cast._mix(paper, ink, lk.quiet), paper) >= LEAST_QUIET


@pytest.mark.parametrize("name", FILMS)
def test_no_line_is_thinner_than_a_phone_pixel(name):
    plan, ch, drawings, tl = film(name)
    thin = []
    for i in frames_of(tl, 30):
        thin += [w for w in read(stage.frame(tl, drawings, i))[1] if w < LEAST_LINE - 0.05]
    assert thin == [], sorted(thin)[:8]


# What a sentence names is what the picture shows (the mRNA film) -------------------------------------------

def test_pieces_arrive_one_at_a_time_each_with_its_word():
    plan, ch, drawings, tl = film("mrna")
    chain, d = next(a for a in tl.tracks if a.id == "chain"), drawings["chain"]
    beads = ["bead_one", "bead_two", "bead_three", "bead_four"]
    named = {"bead_one": "methionine", "bead_two": "phenylalanine", "bead_three": "valine", "bead_four": "phenylalanine"}
    for k, n in ((7, 1), (10, 2), (12, 3), (14, 4)):
        t = tl.sentences[k - 1][1] - 0.15
        sh = stage.shifts(chain, t, d)
        shown = [b for b in beads if sh.get(b, cast.Shift()).opacity > 0.5]
        assert shown == beads[:n], (k, shown)
        box = next(b for a, b, _ in stage.scene(tl, t) if a.id == "chain")
        texts = read(stage.frame(tl, drawings, round(t * FPS)))[0]
        for b in shown:
            pb = view(tl, t, part_box(d, b, box))
            assert any(x[0] == named[b] and near(x[1:5], pb, 24) for x in texts), (k, b)  # the pill touches, its type is inset


def test_a_summing_up_sentence_shows_the_whole_stage():
    plan, ch, drawings, tl = film("mrna")
    s, e = tl.sentences[15]
    for t in np.linspace(s, e, 6):
        for a, box, op in stage.scene(tl, t):
            if a.id in ("strand", "ribosome", "chain"):
                assert inside(view(tl, t, box), (0, 0, WIDTH, HEIGHT)), (round(t, 2), a.id)


# Screens: a window's own type is read where it stands -------------------------------------------------

LEAST_SCREEN = 18  # px of a screen's body type in a wide shot: a laptop shows the film near its own size, where 18 px
                   # is comfortable reading; a phone reads a field in the camera's close shot (stage.SCREEN_CLOSE)


@cache
def loan():
    import test_screens
    from film import screens
    p = test_screens.plan()
    desk, catalogue = InstanceName(MemberId("desk")), InstanceName(MemberId("catalogue"))
    sent = lambda text, beat, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), beat)
    ch = story.Chapter(1, ("a", "b"), (  # built directly: the parser asks for a minute of words
        sent("The desk opens a new loan for the patron.", 0, Light(desk, PartName("patron"), cue=4)),
        sent("We type the barcode in.", 0, Light(desk, PartName("barcode"), "31234000567", cue=3)),
        sent("The catalogue has the same book.", 0, Light(catalogue, PartName("note"), cue=1)),
        sent("It now shows the book out.", 1, Light(catalogue, PartName("status"), "On loan", cue=5)),
        sent("Both screens agree.", 1, Pose(desk, PoseName("shown"), cue=0), Pose(catalogue, PoseName("shown"), cue=1)),
    ))
    drawings = {i: screens.drawing(s) for i, s in p.screens.items()}
    return p, ch, drawings, stage.stage(ch, p, drawings, [speak(s) for s in ch.sentences], cast.look(p))


def test_the_screen_a_sentence_is_about_is_read_at_its_least_size():
    from film import screens
    p, ch, drawings, tl = loan()
    faults = []
    for k, (s, e) in enumerate(tl.sentences):
        for t in (s + 0.6 * (e - s), e - 0.1):
            named = {w for c in ch.sentences[k].changes for w in stage._named(c)}
            if len(named & set(drawings)) > 1:
                continue  # about both: they share the frame, each as large as the pair allows (17 px here)
            z = stage.camera(tl, t)[2]
            for a, box, op in stage.scene(tl, t):
                px = screens.FONT * box[2] / drawings[a.member].box[2] * z
                if a.id in named and px < LEAST_SCREEN - 0.05:
                    faults.append((k + 1, a.id, f"{px:.1f} px"))
    assert faults == [], faults


# Code and type --------------------------------------------------------------------------------------------

LEAST_CODE = 3.0  # contrast of a typed character against its panel: code is set at 34 px or more, WCAG's large text


def test_no_member_lies_on_the_code_panel():
    plan, ch, drawings, tl = film("closure")
    faults = set()
    for i in frames_of(tl):
        t = i / FPS
        seen = stage.scene(tl, t)
        for c, cb, _ in seen:
            if c.kind == "code" and not any(m.t0 <= t < m.t1 for m in c.moves):  # gliding aside as one arrives: not at rest
                faults |= {(a.id, round(t)) for a, b, _ in seen if a.kind == "drawing" and overlap(b, cb) > 0}
    assert faults == set(), sorted(faults)[:12]


@pytest.mark.parametrize("direction", [d for d in cast.DIRECTIONS if cast.DIRECTIONS[d]] + ["words"])
def test_every_typed_character_can_be_seen_on_its_panel(direction):
    plan, ch, drawings, tl = film("closure")
    lk = cast.look(plan, direction)
    tl = stage.stage(ch, plan, drawings, [speak(s) for s in ch.sentences], lk)
    panel = cast._mix(lk.colours["paper"], lk.colours["ink"], 0.05)
    code = next(a for a in tl.tracks if a.kind == "code")
    svg = stage._code(code, tl.seconds, round(tl.seconds * FPS), code.home, 1.0, lk.colours)
    spans = re.findall(r'<tspan fill="(#[0-9A-Fa-f]{6})">([^<]*)</tspan>', svg)
    assert "".join(t for _, t in spans).count("0") >= 1  # the digits are there
    faint = {(c, t) for c, t in spans if t.strip() and _contrast(c, panel) < LEAST_CODE}
    assert faint == set(), faint


@pytest.mark.parametrize("name", FILMS)
def test_type_has_only_the_known_transient_route_overlaps(name):
    plan, ch, drawings, tl = film(name)
    faults = {}
    for i in frames_of(tl, 1):
        texts = list({tuple(round(v) if isinstance(v, float) else v for v in x) for x in read(stage.frame(tl, drawings, i))[0]
                      if x[0].strip()})  # a word drawn twice in one place (lit over itself) is one word
        for j, p in enumerate(texts):
            for q in texts[j + 1:]:
                if overlap(p[1:5], q[1:5]) > 0.1 * min(p[3] * p[4], q[3] * q[4]):
                    faults.setdefault(frozenset((p[0], q[0])), set()).add(i)
    # The moving ant crosses owl while passing toward its slot. Only these two
    # frames of the retained arc are allowed: 2 / 30 s, never a resting overlap.
    allowed = {frozenset(("owl 7", "ant")): (1314, 1315, 2 / FPS),
               frozenset(("owl 7", "3")): (1314, 1315, 2 / FPS)} if name == "hash" else {}
    assert set(faults) == set(allowed), faults
    for pair, frames in faults.items():
        first, last, duration = allowed[pair]
        assert min(frames) >= first and max(frames) <= last, (pair, frames)
        assert len(frames) / FPS <= duration, (pair, frames)


# A pose decides what is shown (the Raft film) ---------------------------------------------------------------

def _raft_sentence(k):
    """The film's sentence k (from 1, across chapters) as (chapter, index in it)."""
    for n in range(1, 6):
        count = len(film("raft", n)[1].sentences)
        if k <= count:
            return n, k - 1
        k -= count


def _crowned(n, t):
    plan, ch, drawings, tl = film("raft", n)
    return {a.id for a, _, op in stage.scene(tl, t) if a.id in ("s1", "s2", "s3")
            and stage.shifts(a, t, drawings[a.member]).get("crown", cast.Shift()).opacity > 0.5}


@pytest.mark.parametrize("k, crowned", [(1, {"s1"}), (9, {"s1"}), (18, {"s1"}), (89, {"s2"})])
def test_the_crowns_on_screen_are_the_ones_the_poses_show(k, crowned):
    n, j = _raft_sentence(k)
    tl = film("raft", n)[3]
    for t in (tl.sentences[j][0] + 0.05, tl.sentences[j][1] - 0.15):
        assert _crowned(n, t) == crowned & {a.id for a, _, _ in stage.scene(tl, t)}, (k, round(t, 2))


def test_a_new_term_replaces_the_old_on_the_badge():
    n, j = _raft_sentence(48)
    plan, ch, drawings, tl = film("raft", n)
    t = tl.sentences[j][1] - 0.15
    s2 = next(a for a in tl.tracks if a.id == "s2")
    assert stage._label_words(s2, t, drawings["s2"])[:2] in (("5", ""), ("", "5"))


# A term is shown no earlier than said ------------------------------------------------------------------------

def _terms_too_early(name, n=1):
    plan, ch, drawings, tl = film(name, n)
    when = {t.lower(): math.inf for h in plan.heads if h.n > n for t in h.terms}
    for k, s in enumerate(ch.sentences):
        for t in s.introduces:
            when.setdefault(t.lower(), tl.sentences[k][0])
    faults = set()
    for i in frames_of(tl, 6):
        for x in read(stage.frame(tl, drawings, i))[0]:
            for w in re.findall(r"[\w'-]+", x[0].lower()):
                for term in (w, w[:-1] if w.endswith("s") else w):
                    if i / FPS < when.get(term, -1) - 0.05:
                        faults.add((x[0], term))
    return sorted(faults)


@pytest.mark.parametrize("name, n", [(f, 1) for f in FILMS] + [("raft", n) for n in range(1, 6)])
def test_no_term_is_written_before_the_sentence_that_introduces_it(name, n):
    assert _terms_too_early(name, n) == []


@pytest.mark.parametrize("name", [pytest.param(f, marks=pytest.mark.xfail(strict=True, reason=(
    "growing a resting subject to a member's size overfills hosts that hold several (the chain film); the camera "
    "or a host-aware rule is the next step"))) if f in ("mrna", "fridge", "chain", "closure") else f for f in FILMS])
def test_a_resting_member_a_sentence_is_about_is_large(name):
    """Named by a pose or a point while it rests in another: as large as a member at its own place, as drawn
    in its smallest pose, on the frame as the camera shows it."""
    plan, ch, drawings, tl = film(name)
    faults = []
    for k, (s, e) in enumerate(tl.sentences):
        t = e - 0.15
        about: set[str] = set()
        for c in ch.sentences[k].changes:
            match c:
                case Pose(who=who) | Light(who=who):
                    about.add(str(who))
                case (
                    Move() | Link() | Exit() | Type() | Mark() | Hold()
                    | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write()
                ):
                    pass
                case _ as never:
                    assert_never(never)
        z = stage.camera(tl, t)[2]
        for a, box, _ in stage.scene(tl, t):
            d = drawings.get(a.member)
            if a.id in about and stage.docked(a, t) and a.kind == "drawing" and d.screen is None:
                small = min([1.0] + [q.scale for p in d.poses.values() for part, q in p.items() if not d.nesting.get(part)])
                if max(box[2], box[3]) * small * z < stage.MEMBER_MIN - 1:
                    faults.append((k + 1, a.id, round(max(box[2], box[3]) * small * z)))
    assert faults == [], faults
