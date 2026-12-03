"""A figure on the clock: its beats' changes timed by the words, its frames drawn, and a card of type.

The stage knows nothing of this module except one line at its end, `stage, frame, standing = figure.seam(…)`
(DESIGN.md, "Figures"). A chapter with no figure beat and no card goes to the stage as it is and comes back
untouched. Otherwise the stage is given the chapter with its figure beats' lines read as holds, and each card
as a beat of its own holding one silent sentence, so the stage's own rests come before and after it; its
timeline comes back with the real sentences' times and the figures' and cards' own tracks, and `frame` draws
them over the stage. A picture comes and goes through the paper: the one that leaves fades to the ground in
the rest after its beat, then the one that comes fades in before the next voice.
"""
from __future__ import annotations

import dataclasses
import difflib
import math
import re
from dataclasses import dataclass
from xml.sax.saxutils import escape

import numpy as np

from .. import cast, figure as notation, screens, story, words
from . import stage
from .stage import FPS, HEIGHT, WIDTH

WRITE = 0.9  # s a text takes to be written again: what goes fades, the rest close up, what comes fades in
SLOW = 2.0  # "slowly": twice a change's time
CARD_HOLD = 2.0  # s a card is wholly in: a heading read twice over, without a voice
CARD_SILENCE = CARD_HOLD - stage.REST + stage.EXIT  # the card's silent sentence: with the rest after it, until
                                                    # it goes to the paper, it holds CARD_HOLD
TIME = {"show": stage.ENTER, "hide": stage.EXIT, "quiet": stage.FOCUS, "look": stage.FOCUS, "draw": stage.LINK,
        "move": stage.MOVE, "tint": stage.POSE, "write": WRITE}
GONE = 1 - 0.4  # of a write: what goes has faded by 0.4, the rest slide from 0.3, what comes from 0.6
SEEN = 0.3  # opacity from which two texts are both read, for findings


@dataclass(frozen=True)
class Overlay:
    kind: str  # "figure" or "card"
    what: str  # the figure's id, or the card's line
    t0: float  # starts coming in, over the paper
    fade_in: float
    t1: float  # starts going, to the paper (inf: held to the end)
    fade_out: float
    hold: float = math.inf  # after a stage beat: the stage holds as its last sentence left it from here until covered

    def alpha(self, t: float) -> float:
        if t < self.t0 or t >= self.t1 + self.fade_out:
            return 0.0
        a = 1.0 if self.fade_in <= 0 else stage.ease((t - self.t0) / self.fade_in)
        return a * (1.0 if t < self.t1 else stage.ease(1 - (t - self.t1) / self.fade_out))

    def veil(self, t: float) -> float:
        """How much of the stage the paper covers for this picture: wholly before it comes, and after it has gone
        until the stage's members have left and the next ones come (the breath before the next voice)."""
        lift = self.t1 + self.fade_out + stage.EXIT
        if t < self.t0 - stage.EXIT or t >= lift + stage.BREATH:
            return 0.0
        a = stage.ease((t - self.t0 + stage.EXIT) / stage.EXIT)
        return a * (1.0 if t < lift else stage.ease(1 - (t - lift) / stage.BREATH))


@dataclass(frozen=True)
class Event:
    t0: float
    t1: float
    figure: str
    verb: str
    parts: tuple[str, ...]
    value: str
    sentence: int


@dataclass(frozen=True)
class Timeline(stage.Timeline):
    """The stage's timeline with what a figure or card adds; `frame` draws both."""
    overlays: tuple = ()  # Overlay, in the order they come in
    events: tuple = ()  # Event, in time order
    figures: tuple = ()  # (id, notation.Figure) of the figures it shows
    tracks_of: tuple = ()  # (id, Tracks)

    def stopped(self, stop: float, b: float, i: int) -> "Timeline":
        """As the stage's (stage.still), and so are the figures and cards: none comes or changes from `stop` on,
        none goes, and the look of the sentence that ends at `b` stays on."""
        base = super().stopped(stop, b, i)
        events = tuple(dataclasses.replace(e, t1=math.inf) if e.verb == "look" and e.t1 > b else e
                       for e in self.events if e.t0 < stop - 1e-6)
        overlays = tuple(dataclasses.replace(o, t1=o.t1 if o.t1 < stop - 1e-6 else math.inf)
                         for o in self.overlays if o.t0 < stop - 1e-6)
        quiet = self.look.quiet
        return dataclasses.replace(base, events=events, overlays=overlays,
                                   tracks_of=tuple((f, tracks(fig, events, quiet)) for f, fig in self.figures))


# Time ---------------------------------------------------------------------------------------------

_figure_of = lambda chapter, b: chapter.figures[b] if chapter.figures else ""  # noqa: E731


def _plain(chapter: story.Chapter):
    """The chapter as the stage sees it: a figure beat's sentences change nothing on the stage, and a card is a
    beat of one silent sentence. With, per beat of it, (kind, what, the chapter's beat or None), and the index of
    each of the chapter's sentences in it."""
    cards, beats, sentences, kinds, where = dict(chapter.cards), [], [], [], []
    for b in range(len(chapter.beats) + 1):
        if b in cards:
            kinds.append(("card", cards[b], None))
            sentences.append(story.Sentence("", (), (), (story.Change("hold"),), len(beats)))
            beats.append("card")
        if b < len(chapter.beats):
            f = _figure_of(chapter, b)
            kinds.append(("figure" if f else "stage", f, b))
            for k, s in enumerate(chapter.sentences):
                if s.beat == b:
                    where.append(len(sentences))
                    sentences.append(dataclasses.replace(s, beat=len(beats), changes=(story.Change("hold"),) if f else s.changes))
            beats.append(chapter.beats[b])
    return dataclasses.replace(chapter, beats=tuple(beats), sentences=tuple(sentences), figures=(), cards=()), kinds, where


def _said(plain, where, spoken) -> list[words.Spoken]:
    """The plain chapter's sentences spoken: the chapter's own, and a card's silence."""
    said = [words.Spoken(np.zeros(round(CARD_SILENCE * words.RATE), np.float32), (), ())] * len(plain.sentences)
    return [spoken[where.index(j)] if j in where else s for j, s in enumerate(said)]


def _overlays(plain: story.Chapter, kinds, spans) -> tuple[Overlay, ...]:
    """When each figure and card comes and goes: in the breath before its beat's first voice, out in the rest after
    its last, as the stage's members do; beats of one figure in a row are one picture."""
    nb = len(plain.beats)
    starts = [min(s for (s, _), x in zip(spans, plain.sentences) if x.beat == b) for b in range(nb)]
    ends = [max(e for (_, e), x in zip(spans, plain.sentences) if x.beat == b) for b in range(nb)]
    out, b = [], 0
    while b < nb:
        kind, what, _ = kinds[b]
        if kind == "stage":
            b += 1
            continue
        e = b
        while kind == "figure" and e + 1 < nb and kinds[e + 1][:2] == (kind, what):
            e += 1
        t1 = math.inf if e + 1 >= nb else ends[e] + stage.REST - stage.EXIT  # gone before the stage moves under it
        hold = ends[b - 1] + stage.POSE if b and kinds[b - 1][0] == "stage" else math.inf  # its last change has landed
        out.append(Overlay(kind, what, max(0.0, starts[b] - stage.BREATH), min(stage.BREATH, starts[b]), t1, stage.EXIT, hold))
        b = e + 1
    return tuple(out)


def _events(chapter: story.Chapter, spans, spoken) -> tuple[Event, ...]:
    out = []
    for k, s in enumerate(chapter.sentences):
        if not _figure_of(chapter, s.beat):
            continue
        for c in s.changes:
            if not c.verb.startswith("f."):
                continue
            verb, start = c.verb[2:], spans[k][0]
            t = start + (spoken[k].starts[c.word] if c.word is not None else 0.0)
            d = TIME[verb] * (SLOW if c.slow else 1.0)
            if verb == "move":  # it arrives on its word, as a member's journey does
                t0, t1 = min(max(t - d, start - stage.LEAD), t - min(d, stage.MOVE_MIN)), t
            elif verb == "look":  # held while its sentence lasts
                t0, t1 = t, spans[k][1] + stage.FADE
            else:
                t0, t1 = t, t + d
            parts = tuple(c.what.split(">")[0].split(","))
            out.append(Event(t0, t1, c.who, verb, parts, c.what.split(">")[1] if verb == "move" else c.value, k))
    return tuple(sorted(out, key=lambda e: e.t0))


# What a figure shows at a moment ------------------------------------------------------------------

@dataclass(frozen=True)
class Tracks:
    """(t0, t1, from, to) per (property, part), in order, with each `from` where the last one had got to."""
    tracks: dict
    looks: tuple  # (t0, t1, parts)
    written: frozenset  # the texts some sentence writes: set letter by letter all chapter long


def _settled(entries, init, t):
    """A discrete value (a colour's name, a text) at t: the last change's end once it is half done."""
    v = init
    for t0, t1, frm, to in entries:
        if t < t0:
            break
        v = to if t >= t0 + (t1 - t0) / 2 else frm
    return v


def _fold(entries, init, t, mix):
    v = init
    for t0, t1, frm, to in entries:
        if t < t0:
            break
        v = mix(frm, to, 1.0 if t >= t1 else stage.ease((t - t0) / (t1 - t0)))
    return v


def _lerp(a, b, u):
    return a + (b - a) * u


def _arc(a, b, u):
    """A move: along an arc bowed upward, as a member's journey; its scale eased between."""
    (ax, ay, asz), (bx, by, bs) = a, b
    mx, my = (ax + bx) / 2, min(ay, by) - stage.ARC * math.hypot(bx - ax, by - ay)
    return ((1 - u) ** 2 * ax + 2 * u * (1 - u) * mx + u * u * bx,
            (1 - u) ** 2 * ay + 2 * u * (1 - u) * my + u * u * by, _lerp(asz, bs, u))


def _home(fig: notation.Figure, part: str):
    x, y, w, h = notation.box_of(fig, list(fig.parts[part].walk()), fig.matrix)
    return (x + w / 2, y + h / 2, 1.0)


def _moves(fig: notation.Figure, T: dict, t: float) -> dict:
    """Each moved part's absolute map at t, on its way between two places or resting in one, each place where its
    holder is at t: what has arrived goes with the place's holder until it is moved again."""
    where = {p: _discrete(es, "home", t) for (prop, p), es in T.items() if prop == "at" and es[0][0] <= t}
    moves = {}
    for _ in range(2):  # holders first, then again with them
        m = notation.matrices(fig, moves)
        pos = lambda p, s: _home(fig, p) if s == "home" else notation.fit(
            notation.box_of(fig, list(fig.parts[p].walk()), fig.matrix), notation.box_of(fig, [fig.places[s]], m))
        moves = {p: notation.moved(fig, p, _arc(pos(p, f), pos(p, g), u), {q: v for q, v in moves.items() if q != p})
                 for p, (f, g, u) in sorted(where.items(), key=lambda kv: notation.depth(fig, kv[0]))}
    return moves


def tracks(fig: notation.Figure, events, quiet: float) -> Tracks:
    init = notation.initial(fig)
    out: dict = {("level", p): [(-1e9, -1e9, quiet, quiet)] for p in fig.quiet}  # drawn quiet (data-quiet)

    def add(key, t0, t1, to, start, mix=None):
        entries = out.setdefault(key, [])
        frm = _fold(entries, start, t0, mix) if mix else _settled(entries, start, t0)
        entries.append((t0, t1, frm, to))

    looks, written = [], set()
    for e in events:
        if e.figure != fig.id:
            continue
        for p in e.parts:
            if e.verb in ("show", "hide", "quiet", "draw"):
                add(("shown", p), e.t0, e.t1, 0.0 if e.verb == "hide" else 1.0, init.shown[p], _lerp)
            if e.verb in ("show", "quiet"):
                add(("level", p), e.t0, e.t1, quiet if e.verb == "quiet" else 1.0, 1.0, _lerp)
            if e.verb == "draw":
                add(("drawn", p), e.t0, e.t1, 1.0, 0.0, _lerp)
            if e.verb == "move":  # by the place's name: where it is is worked out at each moment (_moves)
                add(("at", p), e.t0, e.t1, e.value, "home")
            if e.verb == "tint":
                add(("tint", p), e.t0, e.t1, e.value, None)
            if e.verb == "write":
                add(("text", p), e.t0, e.t1, e.value, init.text[p])
                written.add(p)
        if e.verb == "look":  # what it names, and only that, with or without the ways (a figure is drawn as without)
            looks.append((e.t0, e.t1, e.parts))
    return Tracks({k: tuple(v) for k, v in out.items()}, tuple(looks), frozenset(written))


def _discrete(entries, init, t):
    """(from, to, how far) of a colour's name or a text at t."""
    frm, to, u = init, init, 1.0
    for t0, t1, f, g in entries:
        if t < t0:
            break
        frm, to, u = f, g, 1.0 if t >= t1 else stage.ease((t - t0) / (t1 - t0))
    return frm, to, u


@dataclass
class Moment:
    shown: dict  # part -> presence 0..1
    level: dict  # part -> its quiet level, 1 at full strength
    drawn: dict  # line -> 0..1
    moves: dict  # part -> absolute map
    tint: dict  # part -> (from name or None, to name, u)
    text: dict  # text part -> (from, to, u)
    lit: tuple  # parts a look holds at full strength
    look: float  # how far that look is in
    order: list = dataclasses.field(default_factory=list)  # the moved parts, the one moved last last


def moment(fig: notation.Figure, tr: Tracks, t: float) -> Moment:
    init, T = notation.initial(fig), tr.tracks
    shown = {p: _fold(T.get(("shown", p), ()), init.shown[p], t, _lerp) for p in fig.parts}
    level = {p: _fold(T.get(("level", p), ()), 1.0, t, _lerp) for p in fig.parts}
    drawn = {p: _fold(T.get(("drawn", p), ()), 0.0, t, _lerp) for p in fig.drawn}
    tint = {p: _discrete(e, None, t) for (prop, p), e in T.items() if prop == "tint" and t >= e[0][0]}
    text = {p: _discrete(T.get(("text", p), ()), init.text[p], t) for p in tr.written}
    lit, look = (), 0.0
    for t0, t1, parts in tr.looks:
        u = stage.ease((t - t0) / stage.FOCUS) * stage.ease((t1 - t) / stage.FOCUS) if t0 <= t <= t1 else 0.0
        if u > 0:
            lit, look = parts, u
    last = {p: max(e[0] for e in es if e[0] <= t) for (prop, p), es in T.items() if prop == "at" and es[0][0] <= t}
    at = {p: _discrete(T[("at", p)], "home", t)[1] for p in sorted(last, key=lambda p: (last[p], p))}
    return Moment(shown, level, drawn, _moves(fig, T, t), tint, text, lit, look, notation.ranked(fig, at))


def colours(fig: notation.Figure, mo: Moment, look: cast.Look, m: dict, seen: dict) -> tuple[dict, dict, dict]:
    """Each shape's (fill, stroke) and each text's colour at this moment, a tint eased in: a text on the paper in the
    look's colour for its role (notation.role), on a shape the writer's, which the parser has held to the floor; and
    each text's least strength gone quiet, against what it is drawn on as drawn (notation.need)."""
    before = {p: v[0] for p, v in mo.tint.items() if v[0]}
    after = {p: v[1] for p, v in mo.tint.items()}
    how = lambda n: next((mo.tint[a.get("id")][2] for a in [n, *n.ancestors()] if a.get("id") in mo.tint), 1.0)

    def eased(n, key):
        a, b = notation.paint(n, key, look, before), notation.paint(n, key, look, after)
        return b if a == b or not (a.startswith("#") and b.startswith("#")) else cast._mix(a, b, how(n))

    paints = {n: (eased(n, "fill"), eased(n, "stroke")) for n in fig.painted}
    ink = {n: notation.role_of(paints[n][0], look) if n in fig.on_paper else paints[n][0] for n in fig.texts}
    ground = _grounds(fig, look)
    return paints, ink, {n: notation.need(ink[n], ground[n]) for n in fig.texts}


_GROUNDS: dict = {}


def _grounds(fig: notation.Figure, look: cast.Look) -> dict:
    """Each text -> what it is drawn on as drawn, everything shown: for how strong it stays gone quiet."""
    key = (id(fig), repr(look))
    if key not in _GROUNDS or _GROUNDS[key][0] is not fig:
        order = notation.paint_order(fig)
        _GROUNDS[key] = (fig, {n: notation.ground_of(fig, order[:order.index(n)], fig.matrix,
                                                     notation.ink_box(n, fig.matrix[n]), look)[0] for n in fig.texts})
    return _GROUNDS[key][1]


# Drawing it -----------------------------------------------------------------------------------------

def _num(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _matrix(m) -> str:
    return "matrix(" + " ".join(f"{v:.5f}".rstrip("0").rstrip(".") for v in m) + ")"


def _attrs(at: dict) -> str:
    return "".join(f' {k}="{escape(v, {chr(34): "&quot;"})}"' for k, v in at.items())


def draw(fig: notation.Figure, tr: Tracks, look: cast.Look, t: float) -> str:
    """The figure at t as SVG elements for a 1920x1080 frame, its ground included."""
    mo = moment(fig, tr, t)
    m = notation.matrices(fig, mo.moves)
    shows = {n: notation.visible(fig, n, {p: mo.shown[p] * mo.level[p] for p in fig.parts}) for n in fig.painted}
    paints, ink, needs = colours(fig, mo, look, m, shows)
    hold = 1 - (1 - look.quiet) * mo.look  # what a look leaves at less than full strength is at this
    lit, under = set(mo.lit), _holds(fig)
    least = lambda n: max([needs[x] for x in under[n][1]], default=0.0)  # its words still read, quiet
    lines = []  # a figure is drawn exactly as without the ways (`strong` holds back nothing in it): `underline` only
    # adds a line under the text looked at

    def ref(v):
        return re.sub(r"url\(#([\w-]+)\)", lambda u: f"url(#{fig.id}-{u[1]})", v)

    def node(n: notation.Node, quieted: bool, shone: bool = False, around: float = 1.0) -> str:
        """`around`: how strongly the groups round n are drawn, for an underline as strong as the words over it."""
        if "data-place" in n.attrs or n.tag in ("title", "desc"):
            return ""
        pid = n.get("id") if n.get("id") in fig.parts else None
        op = float(n.get("opacity", "1"))
        if pid:
            op *= mo.shown[pid] * max(mo.level[pid], least(n))
        if not quieted and mo.look > 0 and lit:
            if pid in lit:  # at full strength, and all it holds; its one text shown, if it has one, underlined
                quieted, shone = True, len([x for x in under[n][1] if notation.visible(fig, x, mo.shown) > 0.002]) == 1
            elif not (under[n][0] & lit):
                op, quieted = op * max(hold, least(n)), True
        if shone and n.tag == "text" and "underline" in look.ways and op * around > 0.002:  # the text the look is at
            lines.extend(_underlines(n, m.get(n, fig.matrix[n]), mo.text.get(pid), op * around, mo.look, pid, look))
        if pid in mo.drawn and mo.drawn[pid] <= 0 or op <= 0.002:
            return ""
        at = {k: ref(f"{fig.id}-{v}" if k == "id" else v) for k, v in n.attrs.items()
              if not k.startswith("data-") and k not in ("opacity", "transform", "fill", "stroke")}
        if n.tag == "text":  # each shape and text says its own colours: a group's are its children's
            at["fill"], at["stroke"] = ink[n], "none"
        elif n.tag in notation.SHAPES:
            for k, v in zip(("fill", "stroke"), paints[n] if n in paints else (notation.paint(n, "fill", look), notation.paint(n, "stroke", look))):
                own = n.inherited(k, "")
                at[k] = ref(own) if own.startswith("url(") else v  # a reference inside the drawing stays one
        elif n.tag == "stop":
            at["stop-color"] = notation.paint(n, "stop-color", look)
        if op < 0.999:
            at["opacity"] = f"{op:.3f}"
        tf = n.get("transform", "")
        if pid in mo.moves:
            parent = fig.matrix[n.parent] if n.parent is not None else notation.I
            local = notation.mul(notation.inverse(parent), notation.mul(mo.moves[pid], parent))
            tf = (_matrix(local) + " " + tf).strip()
        if tf:
            at["transform"] = tf
        mask = ""
        if pid in mo.drawn and mo.drawn[pid] < 0.999:
            d = fig.drawn[pid] * 1.02 + 2
            reveal = {"stroke-dasharray": f"{_num(d)} {_num(d)}", "stroke-dashoffset": _num(d * (1 - mo.drawn[pid]))}
            for k in ("marker-end", "marker-mid"):  # an arrowhead comes with the line's tip, not before it
                at.pop(k, None)
            if "stroke-dasharray" in at:  # a dashed line keeps its dashes: it is revealed through a mask
                shape = {k: v for k, v in at.items() if k not in ("id", "opacity", "stroke-dasharray", "marker-start")}
                mid = f"{fig.id}-{pid}-reveal"
                mask = (f'<mask id="{mid}" maskUnits="userSpaceOnUse" x="-2000" y="-2000" width="6000" height="6000">'
                        f'<{n.tag}{_attrs(shape | reveal | {"fill": "none", "stroke": "#FFFFFF"})}/></mask>')
                at["mask"] = f"url(#{mid})"
            else:
                at |= reveal
        if n.tag == "text":
            if pid in mo.text:
                return _written(n, at, mo.text[pid])
            return f"<text{_attrs(at)}>{escape(notation.content(n))}</text>"
        kids = sorted(n.children, key=lambda c: rank.get(c.get("id"), -1))  # what has gone somewhere is drawn over
        inner = "".join(node(c, quieted, shone, around * op) for c in kids)
        return mask + f"<{n.tag}{_attrs(at)}>{inner}</{n.tag}>" if inner or n.tag not in ("g", "defs") else ""

    rank = {p: i for i, p in enumerate(mo.order)}
    body = "".join(node(c, False) for c in sorted(fig.root.children, key=lambda c: rank.get(c.get("id"), -1)))
    return (f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{look.colours["paper"]}"/>'
            f'<g fill="{look.colours["ink"]}" font-family="Geist">{body}</g>' + "".join(lines))


INK_DESCENT = 0.17  # of a font's size: how far Geist's and Geist Mono's deepest tails (g, j, p, q, y) reach under
                    # the baseline, as the frames draw them
UNDER_GAP = 4       # px between those tails and an underline's top edge: clear of them, still the word's own line


def _underlines(n: notation.Node, m, written, strength: float, drawn: float, mark, look: cast.Look) -> list[str]:
    """`underline` under a figure's text looked at: under exactly its ink (pair kerned, as the frames set a whole
    text; a text written letter by letter, unkerned, as `_written` sets it), the same distance under every word, as
    strong as the words. While a write changes it, the line goes with the old word and comes with the new one, at
    each one's width, as their letters do. None under a text turned off the horizontal."""
    family, size, weight, anchor = notation.font_of(n)
    x, y = float(n.get("x", "0").removesuffix("px")), float(n.get("y", "0").removesuffix("px"))
    if abs(m[1]) > 1e-6 or abs(m[2]) > 1e-6 or m[0] <= 0 or m[3] <= 0:
        return []
    if written is None:
        words = [(notation.content(n), 1.0, True)]
    else:
        frm, to, u = written
        words = [(to, 1.0, False)] if u >= 1 or frm == to else [
            (frm, 1 - stage.ease(u / (1 - GONE)), False), (to, stage.ease((u - GONE) / (1 - GONE)), False)]
    out = []
    for text, f, kerned in words:
        if not text.strip() or strength * f <= 0.002:
            continue
        x0 = x - notation.ANCHOR.get(anchor, 0.0) * screens.advance(text, size, family, weight)
        lead = len(text) - len(text.lstrip())
        left, right = screens.ink_span(text, size, family, weight, kerned)
        left += screens.advance(text[:lead], size, family, weight)
        right += screens.advance(text[:lead], size, family, weight)
        (ax, ay), (bx, _) = notation.at(m, x0 + left, y), notation.at(m, x0 + right, y)
        k = notation.scale_of(m)
        width = stage.LINE_MIN * 2
        out.append(stage._underline(ax, ay + INK_DESCENT * size * k + UNDER_GAP + width / 2, bx - ax, width,
                                    stage._seen_accent(look), strength * f, drawn, mark))
    return out


_HOLDS: dict = {}


def _holds(fig: notation.Figure) -> dict:
    """Each node -> (the parts in it, itself among them; the texts in it)."""
    if id(fig) not in _HOLDS or _HOLDS[id(fig)][0] is not fig:
        out = {}
        for n in reversed(list(fig.root.walk())):
            parts = {n.get("id")} if n.get("id") in fig.parts else set()
            texts = {n} if n.tag == "text" else set()
            for c in n.children:
                parts |= out[c][0]
                texts |= out[c][1]
            out[n] = (frozenset(parts), frozenset(texts))
        _HOLDS[id(fig)] = (fig, out)
    return _HOLDS[id(fig)][1]


def _written(n: notation.Node, at: dict, text) -> str:
    """A text some sentence writes, letter by letter, in the family, size, weight and anchor it inherits: the
    letters both words share slide from where they stood to where they stand, so the rest closes up; what goes
    fades first, what comes fades in last."""
    frm, to, u = text
    family, size, weight, anchor = notation.font_of(n)
    x, y = float(n.get("x", "0").removesuffix("px")), float(n.get("y", "0").removesuffix("px"))
    adv = lambda ch: screens.advance(ch, size, family, weight)

    def laid(s):
        xs, cur = [], 0.0
        for ch in s:
            xs.append(cur)
            cur += adv(ch)
        return [x - notation.ANCHOR.get(anchor, 0.0) * cur + v for v in xs]

    a, b = laid(frm), laid(to)
    if u >= 1 or frm == to:
        letters = [(ch, b[i], 1.0) for i, ch in enumerate(to)]
    else:
        letters, slide = [], stage.ease((u - 0.3) / 0.7)
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, frm, to, autojunk=False).get_opcodes():
            if op == "equal":
                letters += [(to[j1 + d], _lerp(a[i1 + d], b[j1 + d], slide), 1.0) for d in range(i2 - i1)]
            else:
                letters += [(frm[i], a[i], 1 - stage.ease(u / (1 - GONE))) for i in range(i1, i2)]
                letters += [(to[j], b[j], stage.ease((u - GONE) / (1 - GONE))) for j in range(j1, j2)]
    keep = {k: v for k, v in at.items() if k not in ("x", "y", "text-anchor", "id")} | {
        "font-family": family, "font-size": _num(size), "font-weight": str(weight), "text-anchor": "start"}
    out = "".join(f'<text x="{_num(cx)}" y="{_num(y)}"' + (f' opacity="{o:.3f}"' if o < 0.999 else "") +
                  f'>{escape(ch)}</text>' for ch, cx, o in letters if ch != " " and o > 0.002)
    return f"<g{_attrs(keep)}>{out}</g>"


def _card(text: str, look: cast.Look) -> str:
    return (f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{look.colours["paper"]}"/>'
            f'<text x="{WIDTH / 2}" y="{_num(HEIGHT / 2 + 0.36 * notation.CARD_FONT)}" text-anchor="middle" '
            f'font-family="Geist" font-weight="600" font-size="{notation.CARD_FONT}" fill="{look.colours["ink"]}">'
            f'{escape(text)}</text>')


def whole(fig: notation.Figure, look: cast.Look, out) -> None:
    """The drawing seen whole, as a PNG at `out`, before a chapter uses it: every part shown, every line drawn,
    each place's outline dashed in the accent. The cheapest look at a figure; a command can call it with the plan's
    figure and cast.look(plan)."""
    from . import frames
    full = ((0.0, 0.0, 1.0, 1.0),)
    tr = Tracks({**{("shown", p): full for p in fig.parts}, **{("drawn", p): full for p in fig.drawn}}, (), frozenset())
    places = "".join(f'<rect x="{_num(x)}" y="{_num(y)}" width="{_num(w)}" height="{_num(h)}" fill="none" stroke="'
                     f'{look.colours["accent"]}" stroke-width="3" stroke-dasharray="10 8"/>'
                     for x, y, w, h in (notation.box_of(fig, [n], fig.matrix) for n in fig.places.values()))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">'
           f'{draw(fig, tr, look, 1.0)}{places}</svg>')
    frames.still(stage.Timeline(1.0, (), (), look, ()), {}, 0.0, out, frame=lambda *_: svg)


# The seam -----------------------------------------------------------------------------------------

def seam(stage_fn, frame_fn, standing_fn):
    """The stage's `stage`, `frame` and `standing`, taught figures and cards. A chapter with neither is the stage's
    alone."""

    def staged(chapter: story.Chapter, plan: story.Plan, drawings, spoken, look, film=()) -> stage.Timeline:
        if not chapter.figures and not chapter.cards:
            return stage_fn(chapter, plan, drawings, spoken, look, film)
        if len(spoken) != len(chapter.sentences):
            raise ValueError(f"stage: {len(chapter.sentences)} sentences but {len(spoken)} spoken")
        plain, kinds, where = _plain(chapter)
        base = stage_fn(plain, plan, drawings, _said(plain, where, spoken), look, film)
        return _timeline(base, chapter, plan, plain, kinds, where, spoken, look)

    def framed(timeline: stage.Timeline, drawings, i: int) -> str:
        if not isinstance(timeline, Timeline):
            return frame_fn(timeline, drawings, i)
        t, look = i / FPS, timeline.look
        live = [(o, a) for o in timeline.overlays if (a := o.alpha(t)) > 0]
        veil = max((o.veil(t) for o in timeline.overlays), default=0.0)
        held = next((round(o.hold * FPS) for o in timeline.overlays if o.hold <= t < o.t0), i)  # still until covered
        doc = frame_fn(timeline, drawings, held) if veil < 0.999 else (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}"></svg>')
        figs, trs = dict(timeline.figures), dict(timeline.tracks_of)
        body = [f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{look.colours["paper"]}"'
                + (f' opacity="{veil:.3f}"/>' if veil < 0.999 else "/>")] if veil > 0 else []
        for o, a in live:  # over the paper: the stage under it, and at most one picture coming or going
            inner = _card(o.what, look) if o.kind == "card" else draw(figs[o.what], trs[o.what], look, t)
            body.append(inner if a >= 0.999 else f'<g opacity="{a:.3f}">{inner}</g>')
        return doc[:-len("</svg>")] + "".join(body) + "</svg>"

    def standing(timeline: stage.Timeline, drawings) -> list[tuple]:
        """The windows standing_fn declares, none while the paper covers the frame for a figure or a card, and each
        as the frame holds it while the stage holds before one."""
        out = standing_fn(timeline, drawings)
        if not isinstance(timeline, Timeline):
            return out
        cuts = [(min(o.hold, o.t0 - stage.EXIT), o.t1 + o.fade_out + stage.EXIT + stage.BREATH, o) for o in timeline.overlays]
        res = []
        for who, a, b, box, view, to in out:
            when = lambda t: box if to is None else tuple(p + (q - p) * (t - a) / (b - a) for p, q in zip(box, to))
            pieces = [(a, b)]
            for c0, c1, o in cuts:
                pieces = [(x, y) for p0, p1 in pieces for x, y in ((p0, min(p1, c0)), (max(p0, c1), p1)) if y - x > 1e-6]
                if a <= o.hold < b and o.hold < o.t0 - stage.EXIT:  # held still as the stage stood then
                    res.append((who, o.hold, o.t0 - stage.EXIT, tuple(round(v, 1) for v in when(o.hold)), view, None))
            res += [(who, x, y, when(x), view, None if to is None else when(y)) for x, y in pieces]
        return sorted(res, key=lambda e: (e[1], e[0]))

    for f, g in ((staged, stage_fn), (framed, frame_fn), (standing, standing_fn)):
        f.__wrapped__, f.__doc__ = g, g.__doc__
    return staged, framed, standing


def _timeline(base, chapter, plan, plain, kinds, where, spoken, look) -> Timeline:
    spans = tuple(base.sentences[j] for j in where)  # the chapter's own sentences; a card's silence is not one
    events = _events(chapter, spans, spoken)
    used = sorted({f for f in (chapter.figures or ()) if f})
    figs = tuple((f, plan.figures[f]) for f in used)
    trs = tuple((f, tracks(plan.figures[f], events, look.quiet)) for f in used)
    fields = {f.name: getattr(base, f.name) for f in dataclasses.fields(stage.Timeline)}
    rests = []  # each sentence's, as the stills read them (stage.still), with its figure's changes in them
    for k, j in enumerate(where):
        landed, begun, started, last = base.rests[j] if base.rests else (*(spans[k][1],) * 3, (0.0, ""))
        for e in events:
            if e.sentence == k:
                done = e.t1 if e.verb != "look" else e.t0 + stage.FOCUS
                landed, begun, started = max(landed, done), min(begun, e.t0), max(started, e.t0)
                if done > last[0]:  # what the sentence wrote that lands last, for lint's `late`
                    last = (done, f"{e.figure}.{e.verb} {','.join(e.parts)}" + (f" ({e.value})" if e.value else ""))
        for o in _overlays(plain, kinds, base.sentences):  # a figure or card coming in for this sentence's beat
            if base.sentences[j][0] - stage.BREATH - 1e-6 <= o.t0 <= base.sentences[j][0]:
                begun = min(begun, o.t0)
        rests.append((landed, begun, started, last))
    return Timeline(**(fields | {"sentences": spans, "rests": tuple(rests)}), overlays=_overlays(plain, kinds, base.sentences), events=events,
                    figures=figs, tracks_of=trs)


# Findings: what is wrong only for a moment ----------------------------------------------------------

def _guess(s: story.Sentence) -> words.Spoken:
    """Word times when there is no voice: about as long as Kokoro says them."""
    t, starts, ends = 0.0, [], []
    for w in s.words:
        starts.append(t)
        t += 0.1 + 0.055 * len(w)
        ends.append(t)
        t += 0.05
    return words.Spoken(np.zeros(max(1, int(t * words.RATE)), np.float32), tuple(starts), tuple(ends))


def findings(chapter: story.Chapter, plan: story.Plan, spoken: list[words.Spoken] | None = None,
             look: cast.Look | None = None, step: float = 0.1) -> list[tuple[int, float, str]]:
    """(sentence, second into the chapter, what) for each thing a figure gets wrong only for a moment: two texts
    crossing while both are read, a shape passing over words, words out of the frame or under the floor on the
    way somewhere, a part arriving while another leaves. What is wrong at the end of a sentence is the parser's,
    and refused there. Without word times, they are guessed from the words' lengths."""
    if not chapter.figures:
        return []
    spoken = spoken or [_guess(s) for s in chapter.sentences]
    look = look or cast.look(plan)
    plain, kinds, where = _plain(chapter)
    raw, _, seconds = stage._times(plain, _said(plain, where, spoken))
    spans = tuple(raw[j] for j in where)
    events = _events(chapter, spans, spoken)
    sentence_at = lambda t: max([k for k, (s, _) in enumerate(spans) if s <= t + 1e-9] or [0])
    out, seen = [], set()

    def note(t, what, k=None):
        k = sentence_at(t) if k is None else k
        if (k, re.sub(r"\d+ px", "", what)) not in seen:  # once a sentence, however far it runs out
            seen.add((k, re.sub(r"\d+ px", "", what)))
            out.append((k, round(t, 2), what))

    for e in events:  # a part arriving while another leaves
        for o in events:
            if o.figure == e.figure and e.verb == "show" and o.verb == "hide" and e.t0 < o.t1 and o.t0 < e.t1:
                note(max(e.t0, o.t0), f"figure {e.figure}: {', '.join(e.parts)} arrives while {', '.join(o.parts)} leaves",
                     e.sentence)
    for o in _overlays(plain, kinds, raw):
        if o.kind != "figure":
            continue
        fig = plan.figures[o.what]
        tr = tracks(fig, events, look.quiet)
        t = o.t0
        while t < min(o.t1, seconds):
            if o.alpha(t) >= 0.999:
                mo = moment(fig, tr, t)
                m = notation.matrices(fig, mo.moves)
                text = {n: (lambda v: v[1] if v[2] >= 0.5 else v[0])(mo.text[n.get("id")]) if n.get("id") in mo.text
                        else notation.content(n) for n in fig.texts}
                shown = {**mo.shown, **{p: 0.0 for p, d in mo.drawn.items() if d <= 0}}  # a line not drawn covers nothing
                read = {n: 1.0 if notation.visible(fig, n, shown) >= SEEN else 0.0 for n in fig.painted}
                for what in notation.type_problems(fig, m, text, read, None, None, mo.order):
                    if "across the edge" not in what:  # a part on its way crosses the edges of where it goes: not wrong
                        note(t, f"figure {fig.id}: {what.split(':')[0]}")
            t += step
    return sorted(out, key=lambda f: (f[1], f[0]))
