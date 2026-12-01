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

import numpy as np
import pytest

from film import cast, story, words
from film.pictures import stage
from film.pictures.stage import FPS, HEIGHT, WIDTH

FIXTURES = Path(__file__).parent / "fixtures"
FILMS = ("hash", "mrna", "tcp", "fridge", "chain", "closure", "tcp2")  # chain: a key hung on another key in a bucket;
# closure: a code panel beside drawings; tcp2: an envelope with two numbered fields resting in a server (judged runs)
LEAST_TEXT = 34  # px of font size at 1080p: a phone shows the frame at about a third, so 11 px, the smallest
                 # type a phone's own interface sets (iOS: 11 pt); cap height about 24 px
LEAST_LINE = 3.0  # px at 1080p: a third of it is one phone pixel, the least a line survives being shown at
LEAST_QUIET = 4.5  # contrast of a quiet member's ink against the paper: WCAG AA for text, so its words read
SHARE = (0.7, 0.5)  # the group reaches this share of the frame on its longer side; with a wide member, which can go
                    # under or beside the rest, this on the other (a line of round members cannot be taller without
                    # being smaller). A lone member keeps room under it for its value, so 0.7, not the safe area's 0.84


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

def _affine(text):
    m = np.eye(3)
    for op, args in re.findall(r"(\w+)\(([^)]*)\)", text or ""):
        v = [float(x) for x in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", args)]
        if op == "translate":
            n = np.array([[1, 0, v[0]], [0, 1, v[1] if len(v) > 1 else 0], [0, 0, 1]])
        elif op == "scale":
            n = np.diag([v[0], v[1] if len(v) > 1 else v[0], 1])
        elif op == "rotate":
            a = math.radians(v[0])
            c, s = math.cos(a), math.sin(a)
            r = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
            if len(v) == 3:
                t = np.array([[1, 0, v[1]], [0, 1, v[2]], [0, 0, 1]])
                r = t @ r @ np.linalg.inv(t)
            n = r
        else:  # matrix
            n = np.array([[v[0], v[2], v[4]], [v[1], v[3], v[5]], [0, 0, 1]])
        m = m @ n
    return m


def read(svg):
    """(texts, strokes): each text as (words, x, y, w, h, font size) in frame px, its box from Geist Mono's advance;
    each stroked shape's line width in frame px."""
    texts, strokes = [], []

    def walk(el, m, sw, stroke, op):
        if el.get("viewBox"):  # the frame, or one half of a split: its own view of the stage
            x, y, w, h = (float(el.get(a, 0)) for a in ("x", "y", "width", "height"))
            vx, vy, vw, vh = map(float, el.get("viewBox").split())
            m = m @ np.array([[w / vw, 0, x - vx * w / vw], [0, h / vh, y - vy * h / vh], [0, 0, 1]])
        m = m @ _affine(el.get("transform"))
        sw = float(el.get("stroke-width", sw))
        stroke = el.get("stroke", stroke)
        op *= float(el.get("opacity", 1))
        tag = el.tag.split("}")[-1]
        k = math.sqrt(abs(np.linalg.det(m[:2, :2])))
        if tag == "text":
            content = "".join(el.itertext())
            f = float(el.get("font-size", 16)) * k
            x, y = (m @ [float(el.get("x", 0)), float(el.get("y", 0)), 1])[:2]
            w = len(content) * 0.6 * f
            x0 = x - w / 2 if el.get("text-anchor") == "middle" else x
            if op > 0.05:  # its box: cap height and a little below, where two lines' type would touch
                texts.append((content, x0, y - 0.72 * f, w, 0.8 * f, f))
            return
        if tag in ("rect", "ellipse", "path", "polygon", "polyline", "line", "circle") and stroke not in (None, "none") \
                and op > 0.05 and float(el.get("stroke-opacity", 1)) > 0.5:
            strokes.append(sw * k)
        for c in el:
            walk(c, m, sw, stroke, op)

    walk(ET.fromstring(svg), np.eye(3), 1.0, None, 1.0)
    return texts, strokes


def view(tl, t, box):
    """A stage box as the camera shows it on the frame; in a split, in the half that shows its middle."""
    aim = stage.camera(tl, t)
    vs, tall = (aim, HEIGHT / 2) if len(aim) == 2 else ((aim,), HEIGHT)
    j = next((j for j, (_, cy, z) in enumerate(vs) if abs(box[1] + box[3] / 2 - cy) * z <= tall / 2), 0)
    cx, cy, z = vs[j]
    return (WIDTH / 2 + (box[0] - cx) * z, j * tall + tall / 2 + (box[1] - cy) * z, box[2] * z, box[3] * z)


def overlap(p, q):
    return max(0, min(p[0] + p[2], q[0] + q[2]) - max(p[0], q[0])) * max(0, min(p[1] + p[3], q[1] + q[3]) - max(p[1], q[1]))


def inside(p, q, slack=2):
    return p[0] >= q[0] - slack and p[1] >= q[1] - slack and p[0] + p[2] <= q[0] + q[2] + slack \
        and p[1] + p[3] <= q[1] + q[3] + slack


def near(p, q, gap):
    return overlap((p[0] - gap, p[1] - gap, p[2] + 2 * gap, p[3] + 2 * gap), q) > 0


def part_box(d, part, box):
    x, y, w, h = stage._extent(d, part)
    k = box[2] / d.box[2]
    return (box[0] + (x - d.box[0]) * k, box[1] + (y - d.box[1]) * k, w * k, h * k)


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
        texts = read(stage.frame(tl, drawings, i))[0]
        for a, box, op in stage.scene(tl, t):
            d = drawings.get(a.member)
            want = expected_name(a, t) if a.kind == "drawing" and d.label else ""
            if not want or op <= 0.06:  # fading in or out: the reader drops type at 0.05
                continue
            seen = view(tl, t, box)
            hits = [x for x in texts if x[0] == stage._thin(want) and inside(x[1:5], seen, 0.05 * seen[2] + stage.RISE)]
            if not hits:
                faults.append((round(t, 2), a.id, "not written on it"))
            elif max(x[5] for x in hits) < LEAST_TEXT - 0.5:
                faults.append((round(t, 2), a.id, f"{max(x[5] for x in hits):.0f} px"))
    assert faults == [], faults[:12]


@pytest.mark.parametrize("name", FILMS)
def test_members_at_rest_never_pile_up(name):
    """Any two members resting in others, in one host or in two, apart; one resting in the other aside."""
    assert _resting_overlaps(name, pointers=False) == []


@pytest.mark.xfail(strict=True, reason="a pointer comes from one side only, as drawn; turning it to the side with room is not built")
def test_a_pointer_lies_across_no_other_member():
    assert _resting_overlaps("hash", pointers=True) == []


def _resting_overlaps(name, pointers):
    """Pairs of members at rest that overlap; a pointer (resting on something itself at rest) only when asked."""
    plan, ch, drawings, tl = film(name)
    byid, faults = {a.id: a for a in tl.tracks}, []
    for i in frames_of(tl):
        t = i / FPS
        rest = [(a, b) for a, b, _ in stage.scene(tl, t) if stage.docked(a, t) and not any(m.t0 <= t < m.t1 for m in a.moves)]
        points = {a.id for a, _ in rest if stage.docked(byid[stage.docked(a, t).split(".")[0]], t)}
        rest = [(a, b) for a, b in rest if (a.id in points) == pointers or a.id not in points]
        for j, (a, p) in enumerate(rest):
            for b, q in rest[j + 1:]:
                if b.id != stage.docked(a, t).split(".")[0] and a.id != stage.docked(b, t).split(".")[0] and \
                        overlap(p, q) > 0.03 * min(p[2] * p[3], q[2] * q[3]):  # a sliver: 3 % of the smaller
                    if not pointers or a.id in points or b.id in points:
                        faults.append((round(t, 2), a.id, b.id))
    return faults[:12]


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

LEAST_MEMBER = 0.24  # of the frame's height, a member at its own place on its longer side: 260 px, about a quarter of
                     # the frame, so a phone shows it at 87 px, larger than an app icon; less is a thing not seen


@pytest.mark.parametrize("name", FILMS)
def test_no_member_and_no_words_are_too_small_to_read(name):
    plan, ch, drawings, tl = film(name)
    faults = set()
    for i in frames_of(tl, 6):
        t = i / FPS
        z = stage.camera(tl, t)[2]
        for a, box, _ in stage.scene(tl, t):
            if a.kind == "drawing" and not stage.docked(a, t) and stage.presence(a, t) > 0.99 and \
                    max(box[2], box[3]) * z < LEAST_MEMBER * HEIGHT - 0.5 and not any(m.t0 <= t < m.t1 for m in a.moves):
                faults.add((a.id, "small"))
        faults |= {(x[0], "words") for x in read(stage.frame(tl, drawings, i))[0] if x[5] < LEAST_TEXT - 0.5}
    assert faults == set(), sorted(faults)[:12]


@pytest.mark.parametrize("name", FILMS)
def test_the_group_on_stage_fills_the_frame_on_every_sentence(name):
    plan, ch, drawings, tl = film(name)
    faults = []
    for k, (s, e) in enumerate(tl.sentences):
        t = max(s, e - 0.15)
        if stage.camera(tl, t)[2] > 1:
            continue  # a close shot is framed by the camera's own rule (test_stage), on its part
        texts = read(stage.frame(tl, drawings, round(t * FPS)))[0]
        boxes = [view(tl, t, b) for a, b, op in stage.scene(tl, t) if a.kind != "link"]
        boxes += [x[1:5] for x in texts]
        boxes = [(max(0, x), max(0, y), min(WIDTH, x + w) - max(0, x), min(HEIGHT, y + h) - max(0, y)) for x, y, w, h in boxes]
        if not boxes:
            continue
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        w, h = max(b[0] + b[2] for b in boxes) - x0, max(b[1] + b[3] for b in boxes) - y0
        here = [a for a, _, _ in stage.scene(tl, t) if a.kind != "link" and not stage.docked(a, t)]
        band = len(here) > 1 and any(a.kind == "drawing" and plan.cast[a.member].size == "wide" for a in here)
        long, other = sorted((w / WIDTH, h / HEIGHT), reverse=True)
        if long < SHARE[0] or (other < SHARE[1] and band):
            faults.append((k + 1, f"{w / WIDTH:.0%} x {h / HEIGHT:.0%}"))
    assert faults == [], faults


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
    C = story.Change
    sent = lambda text, beat, *c: story.Sentence(text, tuple(text.split()), (), tuple(c), beat)
    ch = story.Chapter(1, ("a", "b"), (  # built directly: the parser asks for a minute of words
        sent("The desk opens a new loan for the patron.", 0, C("point", "desk", "patron", word=4)),
        sent("We type the barcode in.", 0, C("point", "desk", "barcode", "31234000567", word=3)),
        sent("The catalogue has the same book.", 0, C("point", "catalogue", "note", word=1)),
        sent("It now shows the book out.", 1, C("point", "catalogue", "status", "On loan", word=5)),
        sent("Both screens agree.", 1, C("pose", "desk", "shown", word=0), C("pose", "catalogue", "shown", word=1)),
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
def test_no_two_pieces_of_type_overlap(name):
    plan, ch, drawings, tl = film(name)
    faults = set()
    for i in frames_of(tl, 6):
        texts = list({tuple(round(v) if isinstance(v, float) else v for v in x) for x in read(stage.frame(tl, drawings, i))[0]
                      if x[0].strip()})  # a word drawn twice in one place (lit over itself) is one word
        for j, p in enumerate(texts):
            for q in texts[j + 1:]:
                if overlap(p[1:5], q[1:5]) > 0.1 * min(p[3] * p[4], q[3] * q[4]):
                    faults.add((p[0], q[0]))
    assert faults == set(), sorted(faults)[:12]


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
        about = {c.who for c in ch.sentences[k].changes if c.verb in ("pose", "point")}
        z = stage.camera(tl, t)[2]
        for a, box, _ in stage.scene(tl, t):
            d = drawings.get(a.member)
            if a.id in about and stage.docked(a, t) and a.kind == "drawing" and d.screen is None:
                small = min([1.0] + [q.scale for p in d.poses.values() for part, q in p.items() if not d.nesting.get(part)])
                if max(box[2], box[3]) * small * z < stage.MEMBER_MIN - 1:
                    faults.append((k + 1, a.id, round(max(box[2], box[3]) * small * z)))
    assert faults == [], faults
