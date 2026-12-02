"""A figure on the clock: its beats' changes timed by the words, its frames drawn, and a card of type.

The stage knows nothing of this module except one line at its end, `stage, frame = figure.seam(stage, frame)`
(DESIGN.md, "Figures"). A chapter with no figure beat and no card goes to the stage as it is and comes back
untouched. Otherwise the stage is given the chapter with its figure beats' lines read as holds, and with a
card's seconds as silence before (or after) the sentence it stands next to; its timeline comes back with the
true speech times and the figures' and cards' own tracks, and `frame` draws them over the stage, which is
covered while a figure or card is wholly in.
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
CARD_FADE = stage.EXIT  # a card comes and goes as calmly as a member
TIME = {"show": stage.ENTER, "hide": stage.EXIT, "quiet": stage.FOCUS, "look": stage.FOCUS, "draw": stage.LINK,
        "move": stage.MOVE, "tint": stage.POSE, "write": WRITE}
# The seconds a card adds to its chapter: silence the stage is given before the next sentence (or after the last),
# so that the card comes in the rest after a beat, holds, goes, and a breath passes before the voice.
PAD_START = 2 * CARD_FADE + CARD_HOLD + stage.BREATH - stage.LEAD_IN
PAD_BETWEEN = 2 * CARD_FADE + CARD_HOLD - stage.EXIT
PAD_END = stage.REST + CARD_FADE + CARD_HOLD - stage.HOLD
GONE = 1 - 0.4  # of a write: what goes has faded by 0.4, the rest slide from 0.3, what comes from 0.6
SEEN = 0.3  # opacity from which two texts are both read, for findings


@dataclass(frozen=True)
class Overlay:
    kind: str  # "figure" or "card"
    what: str  # the figure's id, or the card's line
    t0: float  # starts coming in
    fade_in: float
    t1: float  # starts going (inf: held to the end)
    fade_out: float

    def alpha(self, t: float) -> float:
        if t < self.t0 or t >= self.t1 + self.fade_out:
            return 0.0
        a = 1.0 if self.fade_in <= 0 else stage.ease((t - self.t0) / self.fade_in)
        return a * (1.0 if t < self.t1 else stage.ease(1 - (t - self.t1) / self.fade_out))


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
    overlays: tuple = ()  # Overlay, in the order they come in: a later one is drawn over an earlier one
    events: tuple = ()  # Event, in time order
    figures: tuple = ()  # (id, notation.Figure) of the figures it shows
    tracks_of: tuple = ()  # (id, Tracks)


# Time ---------------------------------------------------------------------------------------------

def _pads(chapter: story.Chapter) -> list[list[float]]:
    pads = [[0.0, 0.0] for _ in chapter.sentences]
    for b, _ in chapter.cards:
        if b == 0:
            pads[0][0] += PAD_START
        elif b >= len(chapter.beats):
            pads[-1][1] += PAD_END
        else:
            pads[next(k for k, s in enumerate(chapter.sentences) if s.beat == b)][0] += PAD_BETWEEN
    return pads


def _padded(sp: words.Spoken, before: float, after: float) -> tuple[words.Spoken, float, float]:
    pre, post = np.zeros(round(before * words.RATE), np.float32), np.zeros(round(after * words.RATE), np.float32)
    b, a = len(pre) / words.RATE, len(post) / words.RATE
    return words.Spoken(np.concatenate([pre, sp.samples, post]).astype(np.float32), tuple(s + b for s in sp.starts),
                        tuple(e + b for e in sp.ends)), b, a


def _plain(chapter: story.Chapter) -> story.Chapter:
    """The chapter as the stage sees it: a figure beat's sentences change nothing on the stage."""
    fig = chapter.figures or ("",) * len(chapter.beats)
    return dataclasses.replace(chapter, sentences=tuple(
        dataclasses.replace(s, changes=(story.Change("hold"),)) if fig[s.beat] else s for s in chapter.sentences))


def _figure_of(chapter, b) -> str:
    return chapter.figures[b] if chapter.figures else ""


def _overlays(chapter: story.Chapter, spans) -> tuple[Overlay, ...]:
    """When each figure and card comes and goes. Each comes in the rest after the beat before it, over what is
    there, which stays until it is wholly in; a figure beat after one of the same figure, with no card between,
    goes on as one picture."""
    nb, ss = len(chapter.beats), chapter.sentences
    ends = [max(spans[k][1] for k, s in enumerate(ss) if s.beat == b) for b in range(nb)]
    cards = dict(chapter.cards)
    out, card_in = [], {}
    for b, text in sorted(cards.items()):
        t0 = 0.0 if b == 0 else ends[b - 1] + stage.REST
        card_in[b] = t0
        nxt = b < nb and _figure_of(chapter, b)  # a figure comes in over it: it stays until then
        t1 = math.inf if b >= nb else t0 + CARD_FADE + CARD_HOLD
        out.append(Overlay("card", text, t0, CARD_FADE, t1 + (CARD_FADE if nxt else 0.0), 0.0 if nxt else CARD_FADE))
    b = 0
    while b < nb:
        f = _figure_of(chapter, b)
        if not f:
            b += 1
            continue
        e = b
        while e + 1 < nb and _figure_of(chapter, e + 1) == f and e + 1 not in cards:
            e += 1
        if b in cards:  # over the card as it would begin to go
            t0, fade = card_in[b] + CARD_FADE + CARD_HOLD, CARD_FADE
        elif b == 0:
            t0, fade = 0.0, stage.ENTER
        else:
            t0, fade = ends[b - 1] + stage.REST, stage.EXIT
        if e + 1 in cards:  # a card comes over it: it stays until the card is in
            t1, out_fade = card_in[e + 1] + CARD_FADE, 0.0
        elif e + 1 >= nb:
            t1, out_fade = math.inf, 0.0
        elif _figure_of(chapter, e + 1):  # another figure comes over it
            t1, out_fade = ends[e] + stage.REST + stage.EXIT, 0.0
        else:  # it goes as the stage's members do, before the next voice
            t1, out_fade = ends[e] + stage.REST, stage.EXIT
        out.append(Overlay("figure", f, t0, fade, t1, out_fade))
        b = e + 1
    return tuple(sorted(out, key=lambda o: o.t0))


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
            parts = tuple(c.what.split(">")[0].split(",")) if verb != "move" else (c.what.split(">")[0],)
            value = c.what.split(">")[1] if verb == "move" else c.value
            out.append(Event(t0, t1, c.who, verb, parts, value, k))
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
    x, y, w, h = notation.box_of(fig.id, list(fig.parts[part].walk()), fig.matrix)
    return (x + w / 2, y + h / 2, 1.0)


def _where(fig, part, place):
    if place == "home":
        return _home(fig, part)
    return notation.fit(notation.box_of(fig.id, list(fig.parts[part].walk()), fig.matrix), fig.places[place])


def tracks(fig: notation.Figure, events, quiet: float) -> Tracks:
    init = notation.initial(fig)
    out: dict = {}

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
            if e.verb == "move":
                add(("at", p), e.t0, e.t1, _where(fig, p, e.value), _home(fig, p), _arc)
            if e.verb == "tint":
                add(("tint", p), e.t0, e.t1, e.value, None)
            if e.verb == "write":
                add(("text", p), e.t0, e.t1, e.value, init.text[p])
                written.add(p)
        if e.verb == "look":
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
    shown: dict  # part -> presence 0..1, its quiet level folded in
    drawn: dict  # line -> 0..1
    moves: dict  # part -> absolute map
    tint: dict  # part -> (from name or None, to name, u)
    text: dict  # text part -> (from, to, u)
    lit: tuple  # parts a look holds at full strength
    look: float  # how far that look is in


def moment(fig: notation.Figure, tr: Tracks, t: float) -> Moment:
    init = notation.initial(fig)
    T = tr.tracks
    shown = {p: _fold(T.get(("shown", p), ()), init.shown[p], t, _lerp) * _fold(T.get(("level", p), ()), 1.0, t, _lerp)
             for p in fig.parts}
    drawn = {p: _fold(T.get(("drawn", p), ()), 0.0, t, _lerp) for p in fig.drawn}
    moves = {}
    for (prop, p), entries in T.items():
        if prop == "at" and entries and t >= entries[0][0]:
            moves[p] = notation.moved(fig, p, _fold(entries, _home(fig, p), t, _arc))
    tint = {p: _discrete(e, None, t) for (prop, p), e in T.items() if prop == "tint" and t >= e[0][0]}
    text = {p: _discrete(T.get(("text", p), ()), init.text[p], t) for p in tr.written}
    lit, look = (), 0.0
    for t0, t1, parts in tr.looks:
        u = stage.ease((t - t0) / stage.FOCUS) * stage.ease((t1 - t) / stage.FOCUS) if t0 <= t <= t1 else 0.0
        if u > 0:
            lit, look = parts, u
    return Moment(shown, drawn, moves, tint, text, lit, look)


# Drawing it -----------------------------------------------------------------------------------------

def _colour(v: str, look: cast.Look, app: str | None) -> str:
    if v in look.colours:
        return look.colours[v]
    if app and v in screens.PALETTES[app]:
        return screens.PALETTES[app][v]
    return v


def _num(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _matrix(m) -> str:
    return "matrix(" + " ".join(f"{v:.5f}".rstrip("0").rstrip(".") for v in m) + ")"


def draw(fig: notation.Figure, tr: Tracks, look: cast.Look, t: float) -> str:
    """The figure at t as SVG elements for a 1920x1080 frame, its ground included."""
    mo = moment(fig, tr, t)
    q = look.quiet
    hold = 1 - (1 - q) * mo.look  # what a look leaves at less than full strength is at this
    lit = set(mo.lit)
    under = _holds(fig)
    tinted = {}

    def ref(v):
        return re.sub(r"url\(#([\w-]+)\)", lambda m: f"url(#{fig.id}-{m[1]})", v)

    def node(n: notation.Node, app: str | None, quieted: bool, tint) -> str:
        if "data-place" in n.attrs or n.tag in ("title", "desc"):
            return ""
        pid = n.get("id") if n.get("id") in fig.parts else None
        app = n.get("data-app") or app
        tint = mo.tint.get(pid, tint) if pid else tint
        op = float(n.get("opacity", "1"))
        if pid:
            op *= mo.shown[pid]
        if not quieted and mo.look > 0 and lit:
            if pid in lit:
                quieted = True  # at full strength, and all it holds
            elif not (under[n] & lit):
                op, quieted = op * hold, True
        if pid in mo.drawn and mo.drawn[pid] <= 0 or op <= 0.002:
            return ""
        at = {}
        for k, v in n.attrs.items():
            if k.startswith("data-") or k in ("opacity", "transform"):
                continue
            if k == "id":
                v = f"{fig.id}-{v}"
            elif k in notation.COLOURS:
                v = _colour(v, look, app)
            at[k] = ref(v)
        if tint and n.tag in notation.SHAPES | {"text"}:
            frm, to, u = tint
            fill = n.inherited("fill", "ink")
            stroke = n.inherited("stroke", "none")
            key = "fill" if n.tag == "text" or fill not in ("none", "paper") else "stroke" if stroke not in ("none", "paper") else None
            if key:
                was = _colour(frm, look, None) if frm else _colour(n.inherited(key, "ink" if key == "fill" else "none"), look, app)
                at[key] = cast._mix(was, look.colours[to], u) if was.startswith("#") else look.colours[to]
        if op < 0.999:
            at["opacity"] = f"{op:.3f}"
        tf = n.get("transform", "")
        if pid in mo.moves:
            parent = fig.matrix[n.parent] if n.parent is not None else notation.I
            local = notation.mul(notation.inverse(parent), notation.mul(mo.moves[pid], parent))
            tf = (_matrix(local) + " " + tf).strip()
        if tf:
            at["transform"] = tf
        if pid in mo.drawn and mo.drawn[pid] < 0.999:
            d = fig.drawn[pid] * 1.02 + 2
            at["stroke-dasharray"] = f"{_num(d)} {_num(d)}"
            at["stroke-dashoffset"] = _num(d * (1 - mo.drawn[pid]))
            for k in ("marker-end", "marker-mid"):  # an arrowhead comes with the line's tip, not before it
                at.pop(k, None)
        attrs = "".join(f' {k}="{escape(v, {chr(34): "&quot;"})}"' for k, v in at.items())
        if n.tag == "text":
            if pid in mo.text:
                return _written(n, at, mo.text[pid])
            return f"<text{attrs}>{escape(notation.content(n))}</text>"
        # a part that has gone somewhere is drawn over what its group draws after it: it rests in a slot, not under it
        kids = sorted(n.children, key=lambda c: c.get("id") in mo.moves)
        inner = "".join(node(c, app, quieted, tint) for c in kids)
        return f"<{n.tag}{attrs}>{inner}</{n.tag}>" if inner or n.tag not in ("g", "defs") else ""

    body = "".join(node(c, None, False, None) for c in sorted(fig.root.children, key=lambda c: c.get("id") in mo.moves))
    return (f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{look.colours["paper"]}"/>'
            f'<g fill="{look.colours["ink"]}" font-family="Geist">{body}</g>')


_HOLDS: dict = {}


def _holds(fig: notation.Figure) -> dict:
    """Each node -> the parts in it, itself among them: whether a look's light is inside it."""
    if id(fig) not in _HOLDS or _HOLDS[id(fig)][0] is not fig:
        out = {}

        def walk(n):
            s = {n.get("id")} if n.get("id") in fig.parts else set()
            for c in n.children:
                s |= walk(c)
            out[n] = frozenset(s)
            return s
        walk(fig.root)
        _HOLDS[id(fig)] = (fig, out)
    return _HOLDS[id(fig)][1]


def _written(n: notation.Node, at: dict, text) -> str:
    """A text some sentence writes, letter by letter: the letters both words share slide from where they
    stood to where they stand, so the rest closes up; what goes fades first, what comes fades in last."""
    frm, to, u = text
    family, size, weight, anchor = notation.font_of(n)
    mono = family == "Geist Mono"
    x, y = float(n.get("x", "0").removesuffix("px")), float(n.get("y", "0").removesuffix("px"))
    adv = lambda ch: screens.advance(ch, size, "Geist Mono" if mono else "Geist", int(weight))

    def laid(s):
        xs, cur = [], 0.0
        for ch in s:
            xs.append(cur)
            cur += adv(ch)
        x0 = x - notation.ANCHOR.get(anchor, 0.0) * cur
        return [x0 + v for v in xs]

    a, b = laid(frm), laid(to)
    letters = []  # (char, x, opacity)
    if u >= 1 or frm == to:
        letters = [(ch, b[i], 1.0) for i, ch in enumerate(to)]
    else:
        slide = stage.ease((u - 0.3) / 0.7)
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, frm, to, autojunk=False).get_opcodes():
            if op == "equal":
                letters += [(to[j1 + d], _lerp(a[i1 + d], b[j1 + d], slide), 1.0) for d in range(i2 - i1)]
            else:
                letters += [(frm[i], a[i], 1 - stage.ease(u / (1 - GONE))) for i in range(i1, i2)]
                letters += [(to[j], b[j], stage.ease((u - GONE) / (1 - GONE))) for j in range(j1, j2)]
    keep = {k: v for k, v in at.items() if k not in ("x", "y", "text-anchor", "id")}
    group = "".join(f' {k}="{escape(v, {chr(34): "&quot;"})}"' for k, v in keep.items())
    out = "".join(f'<text x="{_num(cx)}" y="{_num(y)}"' + (f' opacity="{o:.3f}"' if o < 0.999 else "") +
                  f'>{escape(ch)}</text>' for ch, cx, o in letters if ch != " " and o > 0.002)
    return f"<g{group}>{out}</g>"


def _card(text: str, look: cast.Look) -> str:
    return (f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{look.colours["paper"]}"/>'
            f'<text x="{WIDTH / 2}" y="{_num(HEIGHT / 2 + 0.36 * notation.CARD_FONT)}" text-anchor="middle" '
            f'font-family="Geist" font-weight="600" font-size="{notation.CARD_FONT}" fill="{look.colours["ink"]}">'
            f'{escape(text)}</text>')


# The seam -----------------------------------------------------------------------------------------

def seam(stage_fn, frame_fn):
    """The stage's `stage` and `frame`, taught figures and cards. A chapter with neither is the stage's alone."""

    def staged(chapter: story.Chapter, plan: story.Plan, drawings, spoken, look) -> stage.Timeline:
        if not chapter.figures and not chapter.cards:
            return stage_fn(chapter, plan, drawings, spoken, look)
        if len(spoken) != len(chapter.sentences):
            raise ValueError(f"stage: {len(chapter.sentences)} sentences but {len(spoken)} spoken")
        got = [_padded(sp, *pad) for sp, pad in zip(spoken, _pads(chapter))]
        base = stage_fn(_plain(chapter), plan, drawings, [g[0] for g in got], look)
        spans = tuple((s + b, e - a) for (s, e), (_, b, a) in zip(base.sentences, got))
        return _timeline(base, chapter, plan, spans, spoken, look)

    def framed(timeline: stage.Timeline, drawings, i: int) -> str:
        if not isinstance(timeline, Timeline):
            return frame_fn(timeline, drawings, i)
        t = i / FPS
        live = [(o, a) for o in timeline.overlays if (a := o.alpha(t)) > 0]
        full = max((j for j, (_, a) in enumerate(live) if a >= 0.999), default=None)
        look = timeline.look
        if full is None:
            doc = frame_fn(timeline, drawings, i)
        else:  # covered: the stage is not drawn
            live = live[full:]
            doc = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
                   f'viewBox="0 0 {WIDTH} {HEIGHT}"></svg>')
        figs, trs = dict(timeline.figures), dict(timeline.tracks_of)
        body = []
        for o, a in live:
            inner = _card(o.what, look) if o.kind == "card" else draw(figs[o.what], trs[o.what], look, t)
            body.append(inner if a >= 0.999 else f'<g opacity="{a:.3f}">{inner}</g>')
        return doc[:-len("</svg>")] + "".join(body) + "</svg>"

    staged.__wrapped__, framed.__wrapped__ = stage_fn, frame_fn
    staged.__doc__, framed.__doc__ = stage_fn.__doc__, frame_fn.__doc__
    return staged, framed


def _timeline(base, chapter, plan, spans, spoken, look) -> Timeline:
    events = _events(chapter, spans, spoken)
    used = sorted({f for f in (chapter.figures or ()) if f})
    figs = tuple((f, plan.figures[f]) for f in used)
    trs = tuple((f, tracks(plan.figures[f], events, look.quiet)) for f in used)
    fields = {f.name: getattr(base, f.name) for f in dataclasses.fields(stage.Timeline)}
    return Timeline(**(fields | {"sentences": spans}), overlays=_overlays(chapter, spans), events=events,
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
    crossing while both are read, words out of the frame or under the floor on the way somewhere, a part
    arriving while another leaves. What is wrong at the end of a sentence is the parser's, and refused there.
    Without word times, they are guessed from the words' lengths."""
    if not chapter.figures:
        return []
    spoken = spoken or [_guess(s) for s in chapter.sentences]
    look = look or cast.look(plan)
    got = [_padded(sp, *pad) for sp, pad in zip(spoken, _pads(chapter))]
    raw, _, seconds = stage._times(_plain(chapter), [g[0] for g in got])
    spans = tuple((s + b, e - a) for (s, e), (_, b, a) in zip(raw, got))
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
    for o in _overlays(chapter, spans):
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
                read = {n: notation.visible(fig, n, mo.shown) for n in fig.texts}
                for what in notation.type_problems(fig, m, text, {n: 1.0 if v >= SEEN else 0.0 for n, v in read.items()},
                                                   {r: notation.visible(fig, r, mo.shown) for r in fig.rects}):
                    note(t, f"figure {fig.id}: {what.split(':')[0]}")
            t += step
    return sorted(out, key=lambda f: (f[1], f[0]))
