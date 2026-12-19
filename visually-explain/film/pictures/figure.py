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
import functools
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, assert_never, override
from xml.sax.saxutils import escape

import numpy as np

from .. import cast, figure as notation, scene as scene_mod, screens, story, words
from ..direction import (
    Dim,
    Direction,
    Draw,
    Exit,
    Hide,
    Hold,
    Home,
    InDiagram,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    PartName,
    Pose,
    SceneCue,
    Show,
    Tint,
    Type,
    Write,
)
from . import stage
from . import continuity
from .stage import FPS, HEIGHT, WIDTH

WRITE = 0.9  # s a text takes to be written again: what goes fades, the rest close up, what comes fades in
SLOW = 2.0  # "slowly": twice a change's time
CARD_HOLD = 2.0  # s a card is wholly in: a heading read twice over, without a voice
CARD_SUB_FONT = 54  # px of a two-line missing-chapter card's second line (the chapter's head line; >= stage.FLOOR)
CARD_SILENCE = CARD_HOLD - stage.REST + stage.EXIT  # the card's silent sentence: with the rest after it, until
                                                    # it goes to the paper, it holds CARD_HOLD
GONE = 1 - 0.4  # of a write: what goes has faded by 0.4, the rest slide from 0.3, what comes from 0.6
SEEN = 0.3  # opacity from which two texts are both read, for findings
STAGGER = 0.42  # seconds between peers, in top-to-bottom, left-to-right reading order


ENTER_SCALE = 0.965  # optical-center entrance scale (TASTE 5.15: never scale(0), zero overshoot)
FIGURE_QUIET = 0.18  # single-spotlight quiet ground (0.16–0.20): inactive context recedes without competing for gaze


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
        if t < self.t0 - stage.EPS or t >= self.t1 + self.fade_out - stage.EPS:
            return 0.0
        a = 1.0 if self.fade_in <= 0 else stage.ease((t - self.t0) / self.fade_in)
        return a * (1.0 if t < self.t1 - stage.EPS else stage.ease(1 - (t - self.t1) / self.fade_out))

    def veil(self, t: float) -> float:
        """How much of the stage the paper covers for this picture: wholly before it comes, and after it has gone
        until the stage's members have left and the next ones come (the breath before the next voice)."""
        lift = self.t1 + self.fade_out + stage.EXIT
        if t < self.t0 - stage.EXIT - stage.EPS or t >= lift + stage.BREATH - stage.EPS:
            return 0.0
        a = stage.ease((t - self.t0 + stage.EXIT) / stage.EXIT)
        return a * (1.0 if t < lift - stage.EPS else stage.ease(1 - (t - lift) / stage.BREATH))


@dataclass(frozen=True)
class Event:
    t0: float
    t1: float
    direction: InDiagram
    sentence: int
    reveal_only: bool = False  # a blocked show must not retry at fade speed
    fade_end: float | None = None  # ordinary end before stretching a show for travel


def event_parts(d: InDiagram) -> tuple[PartName, ...]:
    """The diagram parts named by a diagram direction."""
    match d:
        case Show(parts=parts) | Hide(parts=parts) | Dim(parts=parts) | LightInDiagram(parts=parts) | Draw(parts=parts):
            return parts
        case MoveInDiagram(part=part, peers=peers):
            return (part, *(p for p, _ in peers))
        case Tint(part=part) | Write(part=part):
            return (part,)
        case SceneCue(names=names):
            return names
        case _ as never:
            assert_never(never)


def _extend_light(e: Event, b: float) -> Event:
    match e.direction:
        case LightInDiagram():
            return dataclasses.replace(e, t1=math.inf) if e.t1 > b else e
        case Show() | Hide() | Dim() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue():
            return e
        case _ as never:
            assert_never(never)


def _event_done(e: Event) -> float:
    match e.direction:
        case LightInDiagram():
            return e.t0 + stage.FOCUS
        case Show() | Hide() | Dim() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue():
            return e.t1
        case _ as never:
            assert_never(never)


def diagram_landing(c: InDiagram, t_cue: float) -> float:
    """Landing time in seconds for a diagram direction cued at `t_cue` (matches `_events` + `_event_done`)."""
    match c:
        case Show(slow=slow):
            return t_cue + stage.ENTER * (SLOW if slow else 1.0)
        case Hide(slow=slow):
            return t_cue + stage.EXIT * (SLOW if slow else 1.0)
        case Dim(slow=slow):
            return t_cue + stage.FOCUS * (SLOW if slow else 1.0)
        case LightInDiagram():
            return t_cue + stage.FOCUS
        case Draw(slow=slow):
            return t_cue + stage.LINK * (SLOW if slow else 1.0)
        case MoveInDiagram():
            return t_cue
        case Tint(slow=slow):
            return t_cue + stage.POSE * (SLOW if slow else 1.0)
        case Write(slow=slow):
            return t_cue + WRITE * (SLOW if slow else 1.0)
        case SceneCue():
            return t_cue
        case _ as never:
            assert_never(never)


def _event_label(e: Event) -> str:
    match e.direction:
        case Show(diagram=fig, parts=parts):
            return f"{fig}.show {','.join(parts)}"
        case Hide(diagram=fig, parts=parts):
            return f"{fig}.hide {','.join(parts)}"
        case Dim(diagram=fig, parts=parts):
            return f"{fig}.quiet {','.join(parts)}"
        case LightInDiagram(diagram=fig, parts=parts):
            return f"{fig}.look {','.join(parts)}"
        case Draw(diagram=fig, parts=parts):
            return f"{fig}.draw {','.join(parts)}"
        case MoveInDiagram(diagram=fig, part=part, to=to):
            match to:
                case Home():
                    dest = "home"
                case str():
                    dest = to
                case _ as never:
                    assert_never(never)
            return f"{fig}.move {part} ({dest})"
        case Tint(diagram=fig, part=part, colour=colour):
            return f"{fig}.tint {part} ({colour})"
        case Write(diagram=fig, part=part, text=text):
            return f"{fig}.write {part} ({text})"
        case SceneCue(diagram=fig, names=names):
            return f"{fig}.cue {','.join(names)}"
        case _ as never:
            assert_never(never)


@dataclass(frozen=True)
class Timeline(stage.Timeline):
    """The stage's timeline with what a figure or card adds; `frame` draws both."""
    overlays: tuple[Overlay, ...] = ()  # Overlay, in the order they come in
    events: tuple[Event, ...] = ()  # Event, in time order
    figures: tuple[tuple[str, notation.Figure], ...] = ()  # (id, notation.Figure) of the figures it shows
    tracks_of: tuple[tuple[str, Tracks], ...] = ()  # (id, Tracks)
    initial_states: tuple[tuple[str, notation.State], ...] = ()  # carried incoming state per figure id
    scene_cues: tuple[tuple[str, tuple[tuple[str, float], ...]], ...] = ()  # procedural scene cue tables

    @override
    def stopped(self, stop: float, b: float, i: int) -> Timeline:
        """As the stage's (stage.still), and so are the figures and cards: none comes or changes from `stop` on,
        none goes, and the look of the sentence that ends at `b` stays on."""
        base = super().stopped(stop, b, i)
        events = tuple(_extend_light(e, b) for e in self.events if e.t0 < stop - 1e-6)
        overlays = tuple(dataclasses.replace(o, t1=o.t1 if o.t1 < stop - 1e-6 else math.inf)
                         for o in self.overlays if o.t0 < stop - 1e-6)
        quiet = self.look.quiet
        init_map = dict(self.initial_states)
        return Timeline(
            seconds=base.seconds,
            sentences=base.sentences,
            keys=base.keys,
            look=base.look,
            tracks=base.tracks,
            camera=base.camera,
            rests=base.rests,
            text_min=base.text_min,
            shortfalls=base.shortfalls,
            cues=self.cues,
            fps=base.fps,
            enters=base.enters,
            clicks=base.clicks,
            contacts=base.contacts,
            overlays=overlays,
            events=events,
            figures=self.figures,
            tracks_of=tuple((f, tracks(fig, events, quiet, initial=init_map.get(f))) for f, fig in self.figures),
            initial_states=self.initial_states,
            scene_cues=self.scene_cues,
        )


# Time ---------------------------------------------------------------------------------------------

def _figure_of(chapter: story.Chapter, b: int) -> str:
    return chapter.figures[b] if chapter.figures else ""


def _plain(chapter: story.Chapter) -> tuple[story.Chapter, list[tuple[str, str, int | None]], list[int]]:
    """The chapter as the stage sees it: a figure beat's sentences change nothing on the stage, and a card is a
    beat of one silent sentence. With, per beat of it, (kind, what, the chapter's beat or None), and the index of
    each of the chapter's sentences in it."""
    cards = dict(chapter.cards)
    beats: list[str] = []
    sentences: list[story.Sentence] = []
    kinds: list[tuple[str, str, int | None]] = []
    where: list[int] = []
    for b in range(len(chapter.beats) + 1):
        if b in cards:
            kinds.append(("card", cards[b], None))
            sentences.append(story.Sentence("", (), (), (Hold(),), len(beats)))
            beats.append("card")
        if b < len(chapter.beats):
            f = _figure_of(chapter, b)
            kinds.append(("figure" if f else "stage", f, b))
            for k, s in enumerate(chapter.sentences):
                if s.beat == b:
                    where.append(len(sentences))
                    sentences.append(dataclasses.replace(s, beat=len(beats), changes=(Hold(),) if f else s.changes))
            beats.append(chapter.beats[b])
    return dataclasses.replace(chapter, beats=tuple(beats), sentences=tuple(sentences), figures=(), cards=()), kinds, where


def _said(plain: story.Chapter, where: list[int], spoken: list[words.Spoken]) -> list[words.Spoken]:
    """The plain chapter's sentences spoken: the chapter's own, and a card's silence."""
    said = [words.Spoken(np.zeros(round(CARD_SILENCE * words.RATE), np.float32), (), ())] * len(plain.sentences)
    return [spoken[where.index(j)] if j in where else s for j, s in enumerate(said)]


def _overlays(
    plain: story.Chapter,
    kinds: list[tuple[str, str, int | None]],
    spans: Sequence[tuple[float, float]],
) -> tuple[Overlay, ...]:
    """When each figure and card comes and goes: in the breath before its beat's first voice, out in the rest after
    its last, as the stage's members do; beats of one figure in a row are one picture."""
    nb = len(plain.beats)
    starts = [min(s for (s, _), x in zip(spans, plain.sentences) if x.beat == b) for b in range(nb)]
    ends = [max(e for (_, e), x in zip(spans, plain.sentences) if x.beat == b) for b in range(nb)]
    out: list[Overlay] = []
    b = 0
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


def _events(
    chapter: story.Chapter,
    spans: tuple[tuple[float, float], ...],
    spoken: list[words.Spoken],
    figures: dict[str, notation.Figure] | None = None,
    look: cast.Look | None = None,
    *,
    combined: bool = False,
    initial_states: Mapping[str, notation.State] | None = None,
) -> tuple[Event, ...]:
    out: list[Event] = []
    for k, s in enumerate(chapter.sentences):
        if not _figure_of(chapter, s.beat):
            continue
        start = spans[k][0]
        for c in s.changes:
            t = start + (spoken[k].starts[c.cue] if c.cue is not None else 0.0)
            match c:
                case Show(slow=slow):
                    d = stage.ENTER * (SLOW if slow else 1.0)
                    t0, t1 = t, t + d
                case Hide(slow=slow):
                    d = stage.EXIT * (SLOW if slow else 1.0)
                    t0, t1 = t, t + d
                case Dim(slow=slow):
                    d = stage.FOCUS * (SLOW if slow else 1.0)
                    t0, t1 = t, t + d
                case LightInDiagram():  # held while its sentence lasts
                    t0, t1 = t, spans[k][1] + stage.FADE
                case Draw(slow=slow):
                    d = stage.LINK * (SLOW if slow else 1.0)
                    t0, t1 = t, t + d
                case MoveInDiagram(slow=slow):  # it arrives on its word, as a member's journey does
                    d = stage.MOVE * (SLOW if slow else 1.0)
                    t0, t1 = min(max(t - d, start - stage.LEAD), t - min(d, stage.MOVE_MIN)), t
                case Tint(slow=slow):
                    d = stage.POSE * (SLOW if slow else 1.0)
                    t0, t1 = t, t + d
                case Write(slow=slow):
                    d = WRITE * (SLOW if slow else 1.0)
                    t0, t1 = t, t + d
                case SceneCue():
                    t0, t1 = t, t
                case Pose() | Light() | Move() | Link() | Exit() | Type() | Mark() | Hold():
                    continue
                case _ as never:
                    assert_never(never)
            match c:
                case MoveInDiagram(part=part, to=to, peers=peers):
                    out.extend(Event(t0, t1, dataclasses.replace(c, part=p, to=dest, peers=()), k)
                               for p, dest in ((part, to), *peers))
                case Show() | Hide() | Dim() | LightInDiagram() | Draw() | Tint() | Write() | SceneCue():
                    out.append(Event(t0, t1, c, k))
                case _ as never:
                    assert_never(never)
    if figures is not None:
        init_map = dict(initial_states) if initial_states is not None else {}
        revised: list[Event] = []
        move_ends: dict[tuple[str, str], float] = {}
        for e in out:
            fig = figures[e.direction.diagram]
            fig_init = init_map.get(fig.id)
            match e.direction:
                case Show(parts=parts) if len(parts) > 1:
                    prior = tracks(fig, tuple(revised), 1.0, initial=fig_init)
                    current = notation.matrices(fig, _moves(fig, prior.tracks, e.t0))
                    boxes = {p: notation.box_of(fig, list(fig.parts[p].walk()), current) for p in parts}
                    ordered = sorted(parts, key=lambda p: (boxes[p][1], boxes[p][0]))
                    e = dataclasses.replace(e, t1=max(e.t0, min(e.t1, spans[e.sentence][1])))
                    spacing = min(STAGGER, max(0.0, spans[e.sentence][1] - e.t1) / (len(parts) - 1))
                    revised.extend(dataclasses.replace(e, t0=e.t0 + j * spacing, t1=e.t1 + j * spacing,
                                                       direction=dataclasses.replace(e.direction, parts=(p,)))
                                   for j, p in enumerate(ordered))
                case MoveInDiagram(part=p, to=to, slow=slow):
                    prior = tracks(fig, tuple(revised), 1.0, initial=fig_init)
                    previous_end = move_ends.get((fig.id, p), 0.0)
                    matrices = notation.matrices(fig, _moves(fig, prior.tracks, max(e.t0, previous_end)))
                    x, y, w, h = notation.box_of(fig, list(fig.parts[p].walk()), matrices)
                    match to:
                        case Home():
                            dest = _home(fig, p)
                        case str():
                            dest = notation.fit((x, y, w, h), notation.box_of(fig, [fig.places[to]], matrices))
                        case _ as never:
                            assert_never(never)
                    distance = math.hypot(dest[0] - x - w / 2, dest[1] - y - h / 2)
                    # Previously revealed parts may travel during the preceding gap. Hidden parts
                    # stay hidden: moving never grants presence.
                    t0 = stage.travel_start(e.t1, max(spans[e.sentence][0] - stage.LEAD, previous_end), distance, slow)
                    revised.append(dataclasses.replace(e, t0=t0))
                    move_ends[(fig.id, p)] = e.t1
                case Show() | Hide() | Dim() | LightInDiagram() | Draw() | Tint() | Write() | SceneCue():
                    revised.append(e)
                case _ as never:
                    assert_never(never)
        out = revised
        paced: list[Event] = []
        original = sorted(out, key=lambda e: e.t0)
        palette = look or cast.Look(dict.fromkeys(("ink", "paper", "accent", "accent2", "muted"), "#ffffff"), 4, 0)
        for e in original:
            match e.direction:
                case Show(parts=parts):
                    fig = figures[e.direction.diagram]
                    fig_init = init_map.get(fig.id)
                    prior = tracks(fig, tuple(paced), 1.0, initial=fig_init)
                    before = draw(fig, prior, palette, e.t0, carry=False)
                    following = tracks(fig, (*paced, e), 1.0, initial=fig_init)
                    after = draw(fig, following, palette, e.t1, carry=False)
                    matched = continuity.candidates(before, after, frozenset(f"{fig.id}-{p}" for p in parts))
                    lengths = [math.hypot(b.x - a.x, b.y - a.y) for a, b in matched]
                    if lengths:
                        end = min(spans[e.sentence][1], e.t0 + stage.travel_time(max(lengths)))
                        if end > e.t1:
                            e = dataclasses.replace(e, t1=end, fade_end=e.t1)
                case Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue():
                    pass
                case _ as never:
                    assert_never(never)
            paced.append(e)
        # A seam may hide an obstacle. Keep all proposals until the combined
        # check in plan_flights. Standalone drawings need a local decision.
        for fid in {e.direction.diagram for e in paced if e.fade_end is not None and not combined}:
            fig = figures[fid]
            trial = tracks(fig, tuple(paced), palette.quiet, initial=init_map.get(fid))
            clear = _show_plan(fig, trial, palette)
            paced = [_reveal(e, clear) if e.direction.diagram == fid else e for e in paced]
        out = paced
    return tuple(sorted(out, key=lambda e: e.t0))


def _reveal(e: Event, clear: Sequence[continuity.Flight]) -> Event:
    if e.fade_end is None or any(f.diagram == e.direction.diagram and f.cue == e.t0 and f.end == e.t1 and
                                 any(f"{f.diagram}-{p}" in f.dest.parts for p in event_parts(e.direction)) for f in clear):
        return e
    return dataclasses.replace(e, t1=e.fade_end, fade_end=None, reveal_only=True)


# What a figure shows at a moment ------------------------------------------------------------------

type Matrix = tuple[float, float, float, float, float, float]
type TrackVal = float | str | None
type TrackEntry = tuple[float, float, TrackVal, TrackVal]


@dataclass(frozen=True)
class Tracks:
    """(t0, t1, from, to) per (property, part), in order, with each `from` where the last one had got to."""
    tracks: dict[tuple[str, str], tuple[TrackEntry, ...]]
    looks: tuple[tuple[float, float, tuple[PartName, ...]], ...]  # (t0, t1, parts)
    written: frozenset[str]  # the texts some sentence writes: set letter by letter all chapter long
    reveal_only: frozenset[tuple[float, str]] = frozenset()
    initial: notation.State | None = None


def _settled(entries: Sequence[TrackEntry], init: str | None, t: float) -> str | None:
    """A discrete value (a colour's name, a text) at t: the last change's end once it is half done."""
    v: str | None = init
    for t0, t1, frm, to in entries:
        if t < t0 - stage.EPS:
            break
        chosen = to if t >= t0 + (t1 - t0) / 2 - stage.EPS else frm
        assert chosen is None or isinstance(chosen, str)
        v = chosen
    return v


def _fold(
    entries: Sequence[TrackEntry],
    init: float,
    t: float,
    mix: Callable[[float, float, float], float],
    curve: Callable[[float], float] = stage.ease_in_out_cubic,
) -> float:
    v = init
    for t0, t1, frm, to in entries:
        if t < t0 - stage.EPS:
            break
        assert isinstance(frm, (int, float)) and isinstance(to, (int, float))
        v = mix(float(frm), float(to), 1.0 if t >= t1 - stage.EPS else curve((t - t0) / (t1 - t0)))
    return v


def _entering(entries: Sequence[TrackEntry], t: float) -> bool:
    """True while `t` lies inside an active reveal (`frm < to`) of a `"shown"` track."""
    active = False
    for t0, t1, frm, to in entries:
        if t < t0 - stage.EPS:
            break
        assert isinstance(frm, (int, float)) and isinstance(to, (int, float))
        active = float(to) > float(frm) and t < t1 - stage.EPS
    return active


def _lerp(a: float, b: float, u: float) -> float:
    return a + (b - a) * u


def _arc(a: stage.PosePoint, b: stage.PosePoint, u: float) -> stage.PosePoint:
    """A move: along an arc bowed upward, as a member's journey; its scale eased between."""
    (ax, ay, asz), (bx, by, bs) = a, b
    mx, my = (ax + bx) / 2, min(ay, by) - stage.ARC * math.hypot(bx - ax, by - ay)
    return ((1 - u) ** 2 * ax + 2 * u * (1 - u) * mx + u * u * bx,
            (1 - u) ** 2 * ay + 2 * u * (1 - u) * my + u * u * by, _lerp(asz, bs, u))


def _home(fig: notation.Figure, part: str) -> stage.PosePoint:
    x, y, w, h = notation.box_of(fig, list(fig.parts[part].walk()), fig.matrix)
    return (x + w / 2, y + h / 2, 1.0)


def _moves(fig: notation.Figure, T: dict[tuple[str, str], tuple[TrackEntry, ...]], t: float) -> dict[str, Matrix]:
    """Each moved part's absolute map at t, on its way between two places or resting in one, each place where its
    holder is at t: what has arrived goes with the place's holder until it is moved again."""
    where = {p: _discrete_str(es, "home", t, stage.ease) for (prop, p), es in T.items() if prop == "at" and es[0][0] <= t + stage.EPS}
    moves: dict[str, Matrix] = {}
    for _ in range(2):  # holders first, then again with them
        m = notation.matrices(fig, moves)
        def pos(p: str, s: str) -> stage.PosePoint:
            return _home(fig, p) if s == "home" else notation.fit(
                notation.box_of(fig, list(fig.parts[p].walk()), fig.matrix), notation.box_of(fig, [fig.places[s]], m))
        def destination(p: str, f: str, g: str, u: float) -> stage.PosePoint | notation.Box:
            if not notation.container(fig, p):
                return _arc(pos(p, f), pos(p, g), u)
            home = notation.box_of(fig, list(fig.parts[p].walk()), fig.matrix)
            a = home if f == "home" else notation.box_of(fig, [fig.places[f]], m)
            b = home if g == "home" else notation.box_of(fig, [fig.places[g]], m)
            def fitted(box: notation.Box) -> notation.Box:
                if box[2] >= home[2] and box[3] >= home[3]:
                    return box
                cx, cy, scale = notation.fit(home, box)
                w, h = home[2] * scale, home[3] * scale
                return cx - w / 2, cy - h / 2, w, h
            a, b = fitted(a), fitted(b)
            cx, cy, _ = _arc((a[0] + a[2] / 2, a[1] + a[3] / 2, 1),
                            (b[0] + b[2] / 2, b[1] + b[3] / 2, 1), u)
            w, h = _lerp(a[2], b[2], u), _lerp(a[3], b[3], u)
            return cx - w / 2, cy - h / 2, w, h
        moves = {p: notation.moved(fig, p, destination(p, f, g, u), {q: v for q, v in moves.items() if q != p})
                 for p, (f, g, u) in sorted(where.items(), key=lambda kv: notation.depth(fig, kv[0]))}
    return moves


def tracks(
    fig: notation.Figure,
    events: tuple[Event, ...],
    quiet: float,
    *,
    initial: notation.State | None = None,
) -> Tracks:
    init = initial if initial is not None else notation.initial(fig)
    out: dict[tuple[str, str], list[TrackEntry]] = {
        ("level", p): [(-1e9, -1e9, quiet, quiet)] for p in init.quiet
    }  # drawn quiet (data-quiet) or carried dimmed from an earlier chapter
    for p, colour in init.tint.items():
        out[("tint", p)] = [(-1e9, -1e9, colour, colour)]
    for idx, (p, place) in enumerate(init.at.items()):
        if place:
            t_seed = -1e9 + idx
            out[("at", p)] = [(t_seed, t_seed, place, place)]

    def add_num(
        key: tuple[str, str],
        t0: float,
        t1: float,
        to: float,
        start: float,
        curve: Callable[[float], float] = stage.ease_out_expo,
    ) -> None:
        entries = out.setdefault(key, [])
        frm = _fold(entries, start, t0, _lerp, curve)
        entries.append((t0, t1, frm, to))

    def add_val(key: tuple[str, str], t0: float, t1: float, to: str | None, start: str | None) -> None:
        entries = out.setdefault(key, [])
        frm = _settled(entries, start, t0)
        entries.append((t0, t1, frm, to))

    looks: list[tuple[float, float, tuple[PartName, ...]]] = []
    written: set[str] = {
        p for p, val in init.text.items()
        if p in fig.parts and fig.parts[p].tag == "text" and val != notation.content(fig.parts[p])
    }
    for e in events:
        if e.direction.diagram != fig.id:
            continue
        match e.direction:
            case Show(parts=parts):
                for p in parts:
                    add_num(("shown", p), e.t0, e.t1, 1.0, init.shown[p])
                    add_num(("level", p), e.t0, e.t1, 1.0, 1.0)
            case Hide(parts=parts):
                for p in parts:
                    add_num(("shown", p), e.t0, e.t1, 0.0, init.shown[p])
            case Dim(parts=parts):
                for p in parts:
                    add_num(("shown", p), e.t0, e.t1, 1.0, init.shown[p])
                    add_num(("level", p), e.t0, e.t1, quiet, 1.0)
            case Draw(parts=parts):
                for p in parts:
                    add_num(("shown", p), e.t0, e.t1, 1.0, init.shown[p])
                    add_num(("drawn", p), e.t0, e.t1, 1.0, init.drawn[p], stage.ease_in_out_cubic)
            case MoveInDiagram(part=p, to=to):  # by the place's name: where it is is worked out at each moment (_moves)
                match to:
                    case Home():
                        dest = "home"
                    case str():
                        dest = to
                    case _ as never:
                        assert_never(never)
                add_val(("at", p), e.t0, e.t1, dest, init.at.get(p) or "home")
            case Tint(part=p, colour=colour):
                add_val(("tint", p), e.t0, e.t1, colour, init.tint.get(p))
            case Write(part=p, text=text):
                add_val(("text", p), e.t0, e.t1, text, init.text[p])
                written.add(p)
            case LightInDiagram(parts=parts):  # what it names, and only that, with or without the ways (a figure is drawn as without)
                looks.append((e.t0, e.t1, parts))
            case SceneCue():
                pass
            case _ as never:
                assert_never(never)
    declined = frozenset((e.t0, p) for e in events if e.reveal_only and e.direction.diagram == fig.id
                         for p in event_parts(e.direction))
    return Tracks({k: tuple(v) for k, v in out.items()}, tuple(looks), frozenset(written), declined, initial=initial)


def _discrete_opt(
    entries: Sequence[TrackEntry],
    init: str | None,
    t: float,
    curve: Callable[[float], float] = stage.ease_in_out_cubic,
) -> tuple[str | None, str | None, float]:
    """(from, to, how far) of a colour's name at t."""
    frm: str | None = init
    to: str | None = init
    u = 1.0
    for t0, t1, f, g in entries:
        if t < t0 - stage.EPS:
            break
        assert (f is None or isinstance(f, str)) and (g is None or isinstance(g, str))
        frm, to, u = f, g, 1.0 if t >= t1 - stage.EPS else curve((t - t0) / (t1 - t0))
    return frm, to, u


def _discrete_str(
    entries: Sequence[TrackEntry],
    init: str,
    t: float,
    curve: Callable[[float], float] = stage.ease_in_out_cubic,
) -> tuple[str, str, float]:
    """(from, to, how far) of a place name or text at t."""
    frm, to, u = _discrete_opt(entries, init, t, curve)
    assert frm is not None and to is not None
    return frm, to, u


@dataclass
class Moment:
    shown: dict[str, float]  # part -> presence 0..1
    level: dict[str, float]  # part -> its quiet level, 1 at full strength
    drawn: dict[str, float]  # line -> 0..1
    moves: dict[str, Matrix]  # part -> absolute map
    tint: dict[str, tuple[str | None, str | None, float]]  # part -> (from name or None, to name, u)
    text: dict[str, tuple[str, str, float]]  # text part -> (from, to, u)
    lit: tuple[PartName, ...]  # parts a look holds at full strength
    look: float  # how far that look is in
    order: list[str] = dataclasses.field(default_factory=list)  # the moved parts, the one moved last last
    entering: frozenset[str] = dataclasses.field(default_factory=frozenset)  # parts mid-.show reveal


def moment(fig: notation.Figure, tr: Tracks, t: float) -> Moment:
    init, T = (tr.initial if tr.initial is not None else notation.initial(fig)), tr.tracks
    shown = {p: _fold(T.get(("shown", p), ()), init.shown[p], t, _lerp, stage.ease_out_expo) for p in fig.parts}
    level = {p: _fold(T.get(("level", p), ()), 1.0, t, _lerp, stage.ease_out_expo) for p in fig.parts}
    drawn = {p: _fold(T.get(("drawn", p), ()), init.drawn[p], t, _lerp, stage.ease_in_out_cubic) for p in fig.drawn}
    entering = frozenset(
        p for p in fig.parts
        if p not in fig.drawn and 0.002 < shown[p] < 0.999 and _entering(T.get(("shown", p), ()), t)
    )
    tint = {p: _discrete_opt(e, None, t) for (prop, p), e in T.items() if prop == "tint" and t >= e[0][0] - stage.EPS}
    text = {p: _discrete_str(T.get(("text", p), ()), init.text[p], t) for p in tr.written}
    lit: tuple[PartName, ...] = ()
    look = 0.0
    for t0, t1, parts in tr.looks:
        u = stage.ease_out_expo((t - t0) / stage.FOCUS) * stage.ease_out_expo((t1 - t) / stage.FOCUS) if t0 - stage.EPS <= t <= t1 + stage.EPS else 0.0
        if u > 0:
            lit, look = parts, u
    last = {p: max(e[0] for e in es if e[0] <= t + stage.EPS) for (prop, p), es in T.items() if prop == "at" and es[0][0] <= t + stage.EPS}
    at = {p: _discrete_str(T[("at", p)], "home", t)[1] for p in sorted(last, key=lambda p: (last[p], p))}
    return Moment(shown, level, drawn, _moves(fig, T, t), tint, text, lit, look, notation.ranked(fig, at), entering)


def colours(
    fig: notation.Figure,
    mo: Moment,
    look: cast.Look,
    m: dict[notation.Node, Matrix],
    seen: dict[notation.Node, float],
) -> tuple[dict[notation.Node, tuple[str, str]], dict[notation.Node, str], dict[notation.Node, float]]:
    """Each shape's (fill, stroke) and each text's colour at this moment, a tint eased in: a text on the paper in the
    look's colour for its role (notation.role), on a shape the writer's, which the parser has held to the floor; and
    each text's least strength gone quiet, against what it is drawn on as drawn (notation.need)."""
    before = {p: v[0] for p, v in mo.tint.items() if v[0] is not None}
    after = {p: v[1] for p, v in mo.tint.items() if v[1] is not None}
    how = lambda n: next((mo.tint[a.get("id")][2] for a in [n, *n.ancestors()] if a.get("id") in mo.tint), 1.0)

    def eased(n: notation.Node, key: str) -> str:
        a, b = notation.paint(n, key, look, before), notation.paint(n, key, look, after)
        return b if a == b or not (a.startswith("#") and b.startswith("#")) else cast._mix(a, b, how(n))

    paints = {n: (eased(n, "fill"), eased(n, "stroke")) for n in fig.painted}
    ink = {n: notation.role_of(paints[n][0], look) if n in fig.on_paper else paints[n][0] for n in fig.texts}
    ground = _grounds(fig, look)
    return paints, ink, {n: notation.need(ink[n], ground[n]) for n in fig.texts}


_GROUNDS: dict[tuple[int, str], tuple[notation.Figure, dict[notation.Node, str]]] = {}


def _grounds(fig: notation.Figure, look: cast.Look) -> dict[notation.Node, str]:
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


def _matrix(m: Matrix) -> str:
    return "matrix(" + " ".join(f"{0.0 if abs(v) < 0.000005 else v:.5f}".rstrip("0").rstrip(".") for v in m) + ")"


def _attrs(at: dict[str, str]) -> str:
    return "".join(f' {k}="{escape(v, {chr(34): "&quot;"})}"' for k, v in at.items())


def draw(fig: notation.Figure, tr: Tracks, look: cast.Look, t: float, *, carry: bool = True,
         boxes: list[stage.Box] | None = None, deep_quiet: bool = False) -> str:
    """The figure at t as SVG elements for a 1920x1080 frame, its ground included."""
    mo = moment(fig, tr, t)
    m = notation.matrices(fig, mo.moves)
    seen = {n: notation.visible(fig, n, {p: mo.shown[p] * mo.level[p] for p in fig.parts}) for n in fig.painted}
    # Compare absolute transforms, including rectangles carried by a moving slot.
    if boxes is not None and mo.moves:
        neighbours = [notation.matrices(fig, _moves(fig, tr.tracks, t + dt)) for dt in (-1 / FPS, 1 / FPS)]
        boxes.extend(notation.box_of(fig, [n], m) for n in fig.painted if n.tag == "rect" and n in fig.local
                     and seen[n] > 0 and any(other[n] != m[n] for other in neighbours))
    paints, ink, needs = colours(fig, mo, look, m, seen)
    deep = deep_quiet or look.manner == "matte"
    quiet_target = FIGURE_QUIET if deep else look.quiet
    hold = 1 - (1 - quiet_target) * mo.look  # what a look leaves at less than full strength is at this
    lit, under = set(mo.lit), _holds(fig)
    least = (lambda _: 0.0) if deep else (lambda n: max([needs[x] for x in under[n][1]], default=0.0))

    def _dim_level(lvl: float) -> float:
        if not deep or lvl >= 1.0 - stage.EPS or look.quiet >= 1.0 - stage.EPS:
            return lvl
        u = max(0.0, min(1.0, (lvl - look.quiet) / (1.0 - look.quiet)))
        return FIGURE_QUIET + (1.0 - FIGURE_QUIET) * u

    def ref(v: str) -> str:
        return re.sub(r"url\(#([\w-]+)\)", lambda u: f"url(#{fig.id}-{u[1]})", v)

    def node(n: notation.Node, quieted: bool) -> str:
        if "data-place" in n.attrs or n.tag in ("title", "desc"):
            return ""
        pid = n.get("id") if n.get("id") in fig.parts else None
        op = float(n.get("opacity", "1"))
        if pid is not None:
            op *= mo.shown[pid] * max(_dim_level(mo.level[pid]), least(n))
        if not quieted and mo.look > 0 and lit:
            if pid in lit:  # at full strength, and all it holds
                quieted = True
            elif not (under[n][0] & lit):
                op, quieted = op * max(hold, least(n)), True
        if pid in mo.drawn and mo.drawn[pid] <= 0 or op <= 0.002:
            return ""
        at = {k: ref(f"{fig.id}-{v}" if k == "id" else v) for k, v in n.attrs.items()
              if not k.startswith("data-") and k not in ("opacity", "transform", "fill", "stroke")}
        if n.tag == "text":  # each shape and text says its own colours: a group's are its children's
            at["fill"], at["stroke"] = ink[n], "none"
            fam, sz, _, _ = notation.font_of(n)
            tr_px = notation.tracking_for(fam, sz)
            if abs(tr_px) > 0.05:
                at["letter-spacing"] = _num(tr_px)
            if "id" not in at:
                # The output path changes as siblings appear or the figure fades.
                at = {"data-text-key": f"@{fig.id}/{fig.texts.index(n)}", **at}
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
        if pid in mo.entering and n.tag != "text":
            bx, by, bw, bh = notation.box_of(fig, list(n.walk()), m)
            if bw > 0 and bh > 0:
                s = ENTER_SCALE + (1.0 - ENTER_SCALE) * mo.shown[pid]
                cx, cy = bx + bw / 2.0, by + bh / 2.0
                scale_m: Matrix = (s, 0.0, 0.0, s, cx * (1.0 - s), cy * (1.0 - s))
                parent_cur = m[n.parent] if n.parent is not None else notation.I
                local_s = notation.mul(notation.inverse(parent_cur), notation.mul(scale_m, parent_cur))
                tf = (_matrix(local_s) + " " + tf).strip()
        if tf:
            at["transform"] = tf
        if n.tag == "text" and mo.moves:
            # `matrices` compensates container growth on text. Express that absolute map
            # in the current parent's coordinates, so drawing and measurements agree.
            parent = m[n.parent] if n.parent is not None else notation.I
            at["transform"] = _matrix(notation.mul(notation.inverse(parent), m[n]))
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
        inner = "".join(node(c, quieted) for c in kids)
        return mask + f"<{n.tag}{_attrs(at)}>{inner}</{n.tag}>" if inner or n.tag not in ("g", "defs") else ""

    rank = {p: i for i, p in enumerate(mo.order)}
    body = "".join(node(c, False) for c in sorted(fig.root.children, key=lambda c: rank.get(c.get("id"), -1)))
    result = (f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{look.colours["paper"]}"/>'
              f'<g fill="{look.colours["ink"]}" font-family="Geist">{body}</g>')
    return _paint(result, _show_plan(fig, tr, look), look, t, fig.id) if carry else result


def _paint(canvas: str, plan: Sequence[continuity.Flight], look: cast.Look, t: float, diagram: str | None = None) -> str:
    for f in plan:
        # Park above both fading pictures, then let the show own the copy.
        layer = None if f.parked is not None and t < f.cue else f.diagram
        if layer == diagram and f.start <= t < f.end + 1 / FPS:
            if t >= f.end and any(continuity.handoff(f, other) for other in plan):
                continue  # the departing leg draws the shared registration frame
            canvas = continuity.carry("", "", canvas, f.progress(t), look.colours["ink"], copy=diagram is not None,
                                      paper=look.colours["paper"], duration=f.end - f.cue, planned=f)
    return canvas


def _started(tr: Tracks, cutoff: float) -> Tracks:
    """Freeze identity at the cue. Later events still participate in collision checks."""
    return dataclasses.replace(tr, tracks={key: tuple(e for e in es if e[0] <= cutoff)
                                           for key, es in tr.tracks.items() if es and es[0][0] <= cutoff})


def _shows(fig: notation.Figure, tr: Tracks, look: cast.Look) -> list[continuity.Flight]:
    intervals: dict[tuple[float, float], set[str]] = {}
    for (prop, p), es in tr.tracks.items():
        if prop == "shown":
            for t0, t1, frm, to in es:
                if frm == 0 and to == 1 and t1 - t0 >= 1 / FPS and (t0, p) not in tr.reveal_only:
                    intervals.setdefault((t0, t1), set()).add(f"{fig.id}-{p}")
    flights = []
    for (t0, t1), parts in sorted(intervals.items()):
        before = draw(fig, tr, look, t0 - stage.EPS * 2, carry=False)
        after = draw(fig, _started(tr, t0), look, t1, carry=False)
        flights.extend(continuity.Flight(a, b, t0, t0, t1, fig.id)
                       for a, b in continuity.candidates(before, after, frozenset(parts)))
    return flights


@dataclass(frozen=True)
class _Plan:
    flights: list[continuity.Flight]
    display: Timeline | None = None


# Retain the objects alongside their ids, so an id cannot be reused while cached.
_PLANS: dict[tuple[int, ...], tuple[tuple[object, ...], _Plan]] = {}


def _plan(objects: tuple[object, ...], build: Callable[[], _Plan]) -> _Plan:
    key = tuple(map(id, objects))
    if key not in _PLANS:
        if len(_PLANS) >= 64:
            _PLANS.clear()
        _PLANS[key] = objects, build()
    return _PLANS[key][1]


def _show_plan(fig: notation.Figure, tr: Tracks, look: cast.Look) -> list[continuity.Flight]:
    def picture(i: int) -> tuple[str, list[stage.Box]]:
        boxes: list[stage.Box] = []
        svg = draw(fig, tr, look, i / FPS, carry=False, boxes=boxes)
        return svg, boxes
    return _plan((fig, tr, look), lambda: _Plan(continuity.clear_flights(_shows(fig, tr, look), picture))).flights


_HOLDS: dict[int, tuple[notation.Figure, dict[notation.Node, tuple[frozenset[str], frozenset[notation.Node]]]]] = {}


def _holds(fig: notation.Figure) -> dict[notation.Node, tuple[frozenset[str], frozenset[notation.Node]]]:
    """Each node -> (the parts in it, itself among them; the texts in it)."""
    if id(fig) not in _HOLDS or _HOLDS[id(fig)][0] is not fig:
        out: dict[notation.Node, tuple[frozenset[str], frozenset[notation.Node]]] = {}
        for n in reversed(list(fig.root.walk())):
            nid = n.get("id")
            parts: set[str] = {nid} if nid is not None and nid in fig.parts else set()
            texts: set[notation.Node] = {n} if n.tag == "text" else set()
            for c in n.children:
                parts |= out[c][0]
                texts |= out[c][1]
            out[n] = (frozenset(parts), frozenset(texts))
        _HOLDS[id(fig)] = (fig, out)
    return _HOLDS[id(fig)][1]


def _written(n: notation.Node, at: dict[str, str], text: tuple[str, str, float]) -> str:
    """A text some sentence writes, letter by letter, in the family, size, weight and anchor it inherits: the
    letters both words share slide from where they stood to where they stand, so the rest closes up; what goes
    fades first, what comes fades in last."""
    frm, to, u = text
    family, size, weight, anchor = notation.font_of(n)
    x, y = float(n.get("x", "0").removesuffix("px")), float(n.get("y", "0").removesuffix("px"))
    adv = lambda ch: screens.advance(ch, size, family, weight)

    def laid(s: str) -> list[float]:
        xs: list[float] = []
        cur = 0.0
        for ch in s:
            xs.append(cur)
            cur += adv(ch)
        return [x - notation.ANCHOR.get(anchor, 0.0) * cur + v for v in xs]

    a, b = laid(frm), laid(to)
    if u >= 1 or frm == to:
        letters = [(ch, b[i], 1.0) for i, ch in enumerate(to)]
    else:
        letters, slide = [], stage.ease_in_out_cubic((u - 0.3) / 0.7)
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, frm, to, autojunk=False).get_opcodes():
            if op == "equal":
                letters += [(to[j1 + d], _lerp(a[i1 + d], b[j1 + d], slide), 1.0) for d in range(i2 - i1)]
            else:
                letters += [(frm[i], a[i], 1 - stage.ease_out_expo(u / (1 - GONE))) for i in range(i1, i2)]
                letters += [(to[j], b[j], stage.ease_out_expo((u - GONE) / (1 - GONE))) for j in range(j1, j2)]
    keep = {k: v for k, v in at.items() if k not in ("x", "y", "text-anchor", "id")} | {
        "font-family": family, "font-size": _num(size), "font-weight": str(weight), "text-anchor": "start"}
    if u >= 1 or frm == to or u <= 0:
        keep["data-value"] = to if u >= 1 or frm == to else frm
    if "id" in at:
        keep["id"] = at["id"]
    out = "".join(f'<text x="{_num(cx)}" y="{_num(y)}"' + (f' opacity="{o:.3f}"' if o < 0.999 else "") +
                  f'>{escape(ch)}</text>' for ch, cx, o in letters if ch != " " and o > 0.002)
    return f"<g{_attrs(keep)}>{out}</g>"


def _card(text: str, look: cast.Look) -> str:
    bg = f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{look.colours["paper"]}"/>'
    card_tr = notation.tracking_for("Geist", notation.CARD_FONT)
    card_ls = f' letter-spacing="{_num(card_tr)}"' if abs(card_tr) > 0.05 else ""
    if "\n" not in text:
        return (f'{bg}<text x="{WIDTH / 2}" y="{_num(HEIGHT / 2 + 0.36 * notation.CARD_FONT)}" text-anchor="middle" '
                f'font-family="Geist" font-weight="600" font-size="{notation.CARD_FONT}"{card_ls} fill="{look.colours["ink"]}">'
                f'{escape(text)}</text>')
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return bg
    sizes = [notation.CARD_FONT, *(CARD_SUB_FONT for _ in lines[1:])]
    gap = 44.0
    total_h = sum(sizes) + gap * (len(sizes) - 1)
    y_cur = (HEIGHT - total_h) / 2.0
    parts = [bg]
    for line, sz in zip(lines, sizes):
        cy = y_cur + sz / 2.0
        tr = notation.tracking_for("Geist", sz)
        ls = f' letter-spacing="{_num(tr)}"' if abs(tr) > 0.05 else ""
        parts.append(
            f'<text x="{WIDTH / 2}" y="{_num(cy + 0.36 * sz)}" text-anchor="middle" '
            f'font-family="Geist" font-weight="600" font-size="{sz}"{ls} fill="{look.colours["ink"]}">'
            f'{escape(line)}</text>'
        )
        y_cur += sz + gap
    return "".join(parts)


def whole(fig: notation.Figure, look: cast.Look, out: Path) -> None:
    """The drawing seen whole, as a PNG at `out`, before a chapter uses it: every part shown, every line drawn,
    each place's outline dashed in the accent. The cheapest look at a figure; a command can call it with the plan's
    figure and cast.look(plan)."""
    from . import frames
    full: tuple[TrackEntry, ...] = ((0.0, 0.0, 1.0, 1.0),)
    tr = Tracks({**{("shown", p): full for p in fig.parts}, **{("drawn", p): full for p in fig.drawn}}, (), frozenset())
    places = "".join(f'<rect x="{_num(x)}" y="{_num(y)}" width="{_num(w)}" height="{_num(h)}" fill="none" stroke="'
                     f'{look.colours["accent"]}" stroke-width="3" stroke-dasharray="10 8"/>'
                     for x, y, w, h in (notation.box_of(fig, [n], fig.matrix) for n in fig.places.values()))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">'
           f'{draw(fig, tr, look, 1.0)}{places}</svg>')
    frames.still(stage.Timeline(1.0, (), (), look, ()), {}, 0.0, out, frame=lambda *_: svg)


# The seam -----------------------------------------------------------------------------------------

class _StageFn(Protocol):
    def __call__(
        self,
        chapter: story.Chapter,
        plan: story.Plan,
        drawings: dict[str, cast.Drawing],
        spoken: list[words.Spoken],
        look: cast.Look,
        film: Sequence[Direction] = (),
        *,
        text_min: int = stage.TEXT_MIN,
        allow_shortfall: bool = False,
    ) -> stage.Timeline: ...


class _SeamStageFn(Protocol):
    def __call__(
        self,
        chapter: story.Chapter,
        plan: story.Plan,
        drawings: dict[str, cast.Drawing],
        spoken: list[words.Spoken],
        look: cast.Look,
        film: Sequence[Direction] = (),
        *,
        text_min: int = stage.TEXT_MIN,
        allow_shortfall: bool = False,
        figure_states: Mapping[str, notation.State] | None = None,
    ) -> stage.Timeline: ...


class _BaseFrameFn(Protocol):
    def __call__(self, timeline: stage.Timeline, drawings: dict[str, cast.Drawing], i: int, *, keyed: bool = False) -> str: ...


class _FrameFn(Protocol):
    def __call__(self, timeline: stage.Timeline, drawings: dict[str, cast.Drawing], i: int) -> str: ...


class _StandingFn(Protocol):
    def __call__(self, timeline: stage.Timeline, drawings: dict[str, cast.Drawing]) -> list[stage.Standing]: ...


def seam(
    stage_fn: _StageFn,
    frame_fn: _BaseFrameFn,
    standing_fn: _StandingFn,
) -> tuple[_SeamStageFn, _FrameFn, _StandingFn]:
    """The stage's `stage`, `frame` and `standing`, taught figures and cards. A chapter with neither is the stage's
    alone."""

    @functools.wraps(stage_fn)
    def staged(
        chapter: story.Chapter,
        plan: story.Plan,
        drawings: dict[str, cast.Drawing],
        spoken: list[words.Spoken],
        look: cast.Look,
        film: Sequence[Direction] = (),
        *,
        text_min: int = stage.TEXT_MIN,
        allow_shortfall: bool = False,
        figure_states: Mapping[str, notation.State] | None = None,
    ) -> stage.Timeline:
        if not chapter.figures and not chapter.cards:
            return stage_fn(
                chapter, plan, drawings, spoken, look, film,
                text_min=text_min, allow_shortfall=allow_shortfall,
            )
        if len(spoken) != len(chapter.sentences):
            raise ValueError(f"stage: {len(chapter.sentences)} sentences but {len(spoken)} spoken")
        plain, kinds, where = _plain(chapter)
        base = stage_fn(
            plain, plan, drawings, _said(plain, where, spoken), look, film,
            text_min=text_min, allow_shortfall=allow_shortfall,
        )
        return _timeline(base, chapter, plan, plain, kinds, where, spoken, look, figure_states=figure_states)

    def canvas(timeline: Timeline, drawings: dict[str, cast.Drawing], i: int, boxes: list[stage.Box] | None = None,
               plan: Sequence[continuity.Flight] = ()) -> str:
        fps = timeline.fps
        t, look = i / fps, timeline.look
        live = [(o, a) for o in timeline.overlays if (a := o.alpha(t)) > 0]
        veil = max((o.veil(t) for o in timeline.overlays), default=0.0)
        held = next((round(o.hold * fps) for o in timeline.overlays if o.hold - stage.EPS <= t < o.t0 - stage.EPS), i)  # still until covered
        if boxes is not None and veil < .999:
            at = held / fps
            aim = stage.camera(timeline, at)
            views: tuple[stage.View, ...] = aim if len(aim) == 2 else (aim,)
            tall = HEIGHT / len(views)
            for actor, (x, y, w, h), _ in stage.scene(timeline, at):
                if not any(move.t0 <= at <= move.t1 for move in actor.moves):
                    continue
                if actor.kind == "drawing":
                    y += stage.RISE * (1 - stage.ease((at - actor.enter) / stage.ENTER))
                for j, (cx, cy, z) in enumerate(views):
                    top = (j + .5) * tall + (y - cy) * z
                    bottom = min(top + h * z, (j + 1) * tall)
                    top = max(top, j * tall)
                    if top < bottom:
                        boxes.append((WIDTH / 2 + (x - cx) * z, top, w * z, bottom - top))
        doc = frame_fn(timeline, drawings, held, keyed=bool(timeline.figures)) if veil < 0.999 else (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}"></svg>')
        figs, trs = dict(timeline.figures), dict(timeline.tracks_of)
        cues_by_fig = {fid: dict(pairs) for fid, pairs in timeline.scene_cues}
        body = [f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{look.colours["paper"]}"'
                + (f' opacity="{veil:.3f}"/>' if veil < 0.999 else "/>")] if veil > 0 else []
        deep_quiet = timeline.text_min >= stage.FLOOR or look.manner == "matte"
        for o, a in live:  # over the paper: the stage under it, and at most one picture coming or going
            if o.kind == "card":
                inner = _card(o.what, look)
            elif figs[o.what].scene is not None:
                sc = figs[o.what].scene
                assert sc is not None
                inner = scene_mod.render_body(sc, t, cues_by_fig.get(o.what, {}), look)
            else:
                inner = draw(figs[o.what], trs[o.what], look, t, carry=False, boxes=boxes, deep_quiet=deep_quiet)
                inner = _paint(inner, plan, look, t, o.what)
            body.append(inner if a >= 0.999 else f'<g opacity="{a:.3f}">{inner}</g>')
        return doc[:-len("</svg>")] + "".join(body) + "</svg>"

    def plan_flights(timeline: Timeline, drawings: dict[str, cast.Drawing]) -> _Plan:
        orig_fps = timeline.fps
        if orig_fps != FPS:
            timeline = dataclasses.replace(timeline, fps=FPS)
        figs, trs, look = dict(timeline.figures), dict(timeline.tracks_of), timeline.look
        flights = [f for name, fig in figs.items() if fig.scene is None for f in _shows(fig, trs[name], look)]
        for j, incoming in enumerate(timeline.overlays):
            if incoming.kind != "figure" or figs[incoming.what].scene is not None:
                continue
            previous = timeline.overlays[j - 1] if j else None
            start = incoming.hold if math.isfinite(incoming.hold) else previous.t1 if previous is not None else math.inf
            if not math.isfinite(start) or start >= incoming.t1:
                continue
            if math.isfinite(incoming.hold):
                before = frame_fn(timeline, drawings, round(incoming.hold * FPS), keyed=True)
            elif previous is not None and previous.kind == "figure" and figs[previous.what].scene is None:
                before = draw(figs[previous.what], trs[previous.what], look, start, carry=False)
            else:
                continue
            # Keep the already visible source parked through the gap. A reveal
            # during the incoming fade lends a destination only on its own cue;
            # no motion toward that destination begins earlier.
            tr = trs[incoming.what]
            cutoff = incoming.t0 + incoming.fade_in
            started = _started(tr, cutoff)
            after = draw(figs[incoming.what], started, look, cutoff + 2, carry=False)
            matched = continuity.candidates(before, after)
            for a, b in matched:
                cue = max([incoming.t0] + [e[0] for (prop, p), es in started.tracks.items()
                          if prop == "shown" and f"{incoming.what}-{p}" in b.parts
                          for e in es if e[2] == 0 and e[3] == 1])
                end = max(cue, min(incoming.t1, cue + stage.travel_time(math.hypot(b.x - a.x, b.y - a.y))))
                # A retained source can also start a show inside the new picture.
                # Let that show own the journey and restore the retained source.
                for k, f in enumerate(flights):
                    if (f.diagram == incoming.what and f.dest.key == b.key and f.dest.words == b.words
                            and abs(f.cue - cue) < stage.EPS and math.hypot(f.source.x - a.x, f.source.y - a.y) < 1):
                        flights[k] = dataclasses.replace(f, start=start, parked=a)
                        break
                else:
                    flights.append(continuity.Flight(a, b, start, cue, end))
        for j, outgoing in enumerate(timeline.overlays):
            if outgoing.kind != "figure" or figs[outgoing.what].scene is not None or not math.isfinite(outgoing.t1):
                continue
            end = next((s for s, _ in timeline.sentences if s >= outgoing.t1 + outgoing.fade_out - stage.EPS), math.inf)
            following = timeline.overlays[j + 1] if j + 1 < len(timeline.overlays) else None
            # A following figure is handled above; a card deliberately breaks identity.
            if following is not None and following.t0 <= end:
                continue
            start = outgoing.t1
            if not math.isfinite(end) or start >= (following.t0 if following is not None else timeline.seconds):
                continue
            before = draw(figs[outgoing.what], trs[outgoing.what], look, start, carry=False)
            after = frame_fn(timeline, drawings, math.ceil((end + stage.FADE) * FPS), keyed=True)
            matched = continuity.candidates(before, after)
            for a, b in matched:
                reveals = [(s, v) for actor in timeline.tracks for s, v in
                           [*((s, v) for s, _, v in actor.values), *((s, v) for s, _, _, v in actor.points),
                            *((s, v) for s, _, v in actor.fills)]]
                cue = max([end] + [s for s, v in reveals if end <= s <= end + stage.FADE and v and v in b.words])
                duration = max(0., min(following.t0 if following is not None else timeline.seconds,
                                      cue + stage.travel_time(math.hypot(b.x - a.x, b.y - a.y))) - cue)
                flights.append(continuity.Flight(a, b, start, cue, cue + duration))

        def picture(i: int) -> tuple[str, list[stage.Box]]:
            boxes: list[stage.Box] = []
            return canvas(timeline, drawings, i, boxes), boxes
        # A seam can still veto a locally clear show. Rebuild the display tracks
        # at the original pace, then recheck survivors against the earlier ink.
        while True:
            flights = continuity.clear_flights(flights, picture)
            events = tuple(_reveal(e, flights) for e in timeline.events)
            if events == timeline.events:
                display = dataclasses.replace(timeline, fps=orig_fps) if orig_fps != FPS else timeline
                return _Plan(flights, display)
            init_map = dict(timeline.initial_states)
            revised = tuple((name, tracks(fig, events, look.quiet, initial=init_map.get(name))) for name, fig in figs.items())
            timeline = dataclasses.replace(timeline, events=events, tracks_of=revised)

    @functools.wraps(frame_fn)
    def framed(timeline: stage.Timeline, drawings: dict[str, cast.Drawing], i: int) -> str:
        if not isinstance(timeline, Timeline):
            return frame_fn(timeline, drawings, i)
        plan = _plan((timeline, *drawings.values()), lambda: plan_flights(timeline, drawings))
        doc = canvas(plan.display or timeline, drawings, i, plan=plan.flights)
        painted = _paint(doc, plan.flights, timeline.look, i / timeline.fps)
        # Keep the temporary keys out of the encoded SVG.
        return re.sub(r'<(text|g) data-text-key="[^"]*"', r'<\1', painted)

    @functools.wraps(standing_fn)
    def standing(timeline: stage.Timeline, drawings: dict[str, cast.Drawing]) -> list[stage.Standing]:
        """The windows standing_fn declares, none while the paper covers the frame for a figure or a card, and each
        as the frame holds it while the stage holds before one."""
        out = standing_fn(timeline, drawings)
        if not isinstance(timeline, Timeline):
            return out
        cuts = [(min(o.hold, o.t0 - stage.EXIT), o.t1 + o.fade_out + stage.EXIT + stage.BREATH, o) for o in timeline.overlays]
        res: list[stage.Standing] = []
        for who, a, b, box, view, to in out:
            def when(t: float, _box: stage.Box = box, _to: stage.Box | None = to, _a: float = a, _b: float = b) -> stage.Box:
                if _to is None:
                    return _box
                u = (t - _a) / (_b - _a)
                return (
                    _box[0] + (_to[0] - _box[0]) * u,
                    _box[1] + (_to[1] - _box[1]) * u,
                    _box[2] + (_to[2] - _box[2]) * u,
                    _box[3] + (_to[3] - _box[3]) * u,
                )
            pieces = [(a, b)]
            for c0, c1, o in cuts:
                pieces = [(x, y) for p0, p1 in pieces for x, y in ((p0, min(p1, c0)), (max(p0, c1), p1)) if y - x > 1e-6]
                if a <= o.hold < b and o.hold < o.t0 - stage.EXIT:  # held still as the stage stood then
                    hb = when(o.hold)
                    res.append((who, o.hold, o.t0 - stage.EXIT, (round(hb[0], 1), round(hb[1], 1), round(hb[2], 1), round(hb[3], 1)), view, None))
            res += [(who, x, y, when(x), view, None if to is None else when(y)) for x, y in pieces]
        return sorted(res, key=lambda e: (e[1], e[0]))

    return staged, framed, standing


def _contact_sounds(
    figs: Sequence[tuple[str, notation.Figure]],
    events: Sequence[Event],
) -> tuple[tuple[float, ...], tuple[float, ...], tuple[tuple[str, float], ...]]:
    """Collect opt-in CC0 physical-contact timestamps (`enters`, `clicks`, `contacts`) from parts tagged `data-sound`."""
    sound_of = {(fid, p): kind for fid, fig in figs for p, kind in fig.sounds.items()}
    if not sound_of:
        return (), (), ()
    enters: list[float] = []
    clicks: list[float] = []
    contacts: list[tuple[str, float]] = []

    def _record(kind: str | None, t_at: float) -> None:
        if kind == "enter":
            enters.append(t_at)
        elif kind == "click":
            clicks.append(t_at)
        elif kind is not None:
            contacts.append((kind, t_at))

    for e in events:
        match e.direction:
            case Show(diagram=fid, parts=parts) | Draw(diagram=fid, parts=parts):
                for p in parts:
                    _record(sound_of.get((fid, p)), e.t0)
            case Write(diagram=fid, part=part):
                _record(sound_of.get((fid, part)), e.t0)
            case Hide() | Dim() | LightInDiagram() | MoveInDiagram() | Tint() | SceneCue():
                pass
            case _ as never:
                assert_never(never)
    contacts.sort(key=lambda pair: (pair[1], pair[0]))
    return tuple(sorted(enters)), tuple(sorted(clicks)), tuple(contacts)


def _scene_cues_and_sounds(
    figs: Sequence[tuple[str, notation.Figure]],
    events: Sequence[Event],
    overlays: Sequence[Overlay],
    spans: Sequence[tuple[float, float]],
    seconds: float,
    look: cast.Look,
) -> tuple[
    tuple[tuple[str, tuple[tuple[str, float], ...]], ...],
    tuple[float, ...],
    tuple[float, ...],
    tuple[float, ...],
    tuple[tuple[str, float], ...],
]:
    """Build per-scene cue tables and collect optional `(keys, enters, clicks, contacts)` from procedural scenes."""
    cue_tables: list[tuple[str, tuple[tuple[str, float], ...]]] = []
    keys_all: list[float] = []
    enters_all: list[float] = []
    clicks_all: list[float] = []
    contacts_all: list[tuple[str, float]] = []
    for fid, fig in figs:
        sc = fig.scene
        if sc is None:
            continue
        ov_for = [o for o in overlays if o.kind == "figure" and o.what == fid]
        cmap: dict[str, float] = {
            "duration": float(seconds),
            "t_start": float(ov_for[0].t0) if ov_for else 0.0,
            "t_end": float(ov_for[-1].t1 if math.isfinite(ov_for[-1].t1) else seconds) if ov_for else float(seconds),
        }
        for k, (sa, sb) in enumerate(spans, 1):
            cmap[f"s{k}_start"] = float(sa)
            cmap[f"s{k}_end"] = float(sb)
        for e in events:
            match e.direction:
                case SceneCue(diagram=efid, names=names) if efid == fid:
                    for name in names:
                        cmap.setdefault(str(name), float(e.t0))
                case (Show() | Hide() | Dim() | LightInDiagram() | Draw()
                      | MoveInDiagram() | Tint() | Write() | SceneCue()):
                    pass
                case _ as never:
                    assert_never(never)
        cue_tables.append((fid, tuple(sorted(cmap.items()))))
        sk, se, sck, sct = scene_mod.sounds(sc, cmap, look)
        keys_all.extend(sk)
        enters_all.extend(se)
        clicks_all.extend(sck)
        contacts_all.extend(sct)
    contacts_all.sort(key=lambda pair: (pair[1], pair[0]))
    return (
        tuple(cue_tables),
        tuple(sorted(keys_all)),
        tuple(sorted(enters_all)),
        tuple(sorted(clicks_all)),
        tuple(contacts_all),
    )


def _timeline(
    base: stage.Timeline,
    chapter: story.Chapter,
    plan: story.Plan,
    plain: story.Chapter,
    kinds: list[tuple[str, str, int | None]],
    where: list[int],
    spoken: list[words.Spoken],
    look: cast.Look,
    *,
    figure_states: Mapping[str, notation.State] | None = None,
) -> Timeline:
    spans = tuple(base.sentences[j] for j in where)  # the chapter's own sentences; a card's silence is not one
    used = sorted({f for f in (chapter.figures or ()) if f})
    init_map = {f: figure_states[f] for f in used if figure_states is not None and f in figure_states}
    events = _events(chapter, spans, spoken, plan.figures, look, combined=True, initial_states=init_map)
    figs = tuple((f, plan.figures[f]) for f in used)
    trs = tuple((f, tracks(plan.figures[f], events, look.quiet, initial=init_map.get(f))) for f in used)
    rests: list[stage.Rest] = []  # each sentence's, as the stills read them (stage.still), with its figure's changes in them
    cues_list: list[tuple[float, ...]] = []
    for k, j in enumerate(where):
        landed, begun, started, last = base.rests[j] if base.rests else (spans[k][1], spans[k][1], spans[k][1], (0.0, ""))
        sent_cues = list(base.cues[j]) if base.cues and j < len(base.cues) else []
        for e in events:
            if e.sentence == k:
                done = _event_done(e)
                sent_cues.append(done)
                landed, begun, started = max(landed, done), min(begun, e.t0), max(started, e.t0)
                if done > last[0]:  # what the sentence wrote that lands last, for lint's `late`
                    last = (done, _event_label(e))
        for o in _overlays(plain, kinds, base.sentences):  # a figure or card coming in for this sentence's beat
            if base.sentences[j][0] - stage.BREATH - 1e-6 <= o.t0 <= base.sentences[j][0]:
                begun = min(begun, o.t0)
        rests.append((landed, begun, started, last))
        cues_list.append(tuple(sent_cues))
    mapped_shortfalls: list[stage.Shortfall] = []
    for sf in base.shortfalls:
        idx_b = sf.beat - 1
        orig_b = kinds[idx_b][2] if 0 <= idx_b < len(kinds) else None
        if orig_b is not None:
            beat_num = orig_b + 1
            reason = re.sub(r"^beat \d+\b", f"beat {beat_num}", sf.reason)
            mapped_shortfalls.append(stage.Shortfall(beat_num, sf.member, sf.size, reason))
        else:
            mapped_shortfalls.append(sf)
    overlays = _overlays(plain, kinds, base.sentences)
    fig_enters, fig_clicks, fig_contacts = _contact_sounds(figs, events)
    scene_cues, sc_keys, sc_enters, sc_clicks, sc_contacts = _scene_cues_and_sounds(
        figs, events, overlays, spans, base.seconds, look,
    )
    all_keys = tuple(sorted((*base.keys, *sc_keys))) if sc_keys else base.keys
    all_enters = tuple(sorted((*base.enters, *fig_enters, *sc_enters))) if (fig_enters or sc_enters) else base.enters
    all_clicks = tuple(sorted((*base.clicks, *fig_clicks, *sc_clicks))) if (fig_clicks or sc_clicks) else base.clicks
    all_contacts = (
        tuple(sorted((*base.contacts, *fig_contacts, *sc_contacts), key=lambda pair: (pair[1], pair[0])))
        if (fig_contacts or sc_contacts)
        else base.contacts
    )
    return Timeline(
        seconds=base.seconds,
        sentences=spans,
        keys=all_keys,
        look=base.look,
        tracks=base.tracks,
        camera=base.camera,
        rests=tuple(rests),
        text_min=base.text_min,
        shortfalls=tuple(mapped_shortfalls),
        cues=tuple(cues_list),
        fps=base.fps,
        enters=all_enters,
        clicks=all_clicks,
        contacts=all_contacts,
        overlays=overlays,
        events=events,
        figures=figs,
        tracks_of=trs,
        initial_states=tuple((f, init_map[f]) for f in used if f in init_map),
        scene_cues=scene_cues,
    )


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
             look: cast.Look | None = None, step: float = 0.1,
             *, text_min: int | None = None,
             figure_states: Mapping[str, notation.State] | None = None) -> list[tuple[int, float, str]]:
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
    events = _events(chapter, spans, spoken, plan.figures, look, initial_states=figure_states)
    sentence_at = lambda t: max([k for k, (s, _) in enumerate(spans) if s <= t + 1e-9] or [0])
    out: list[tuple[int, float, str]] = []
    seen: set[tuple[int, str]] = set()

    def note(t: float, msg: str, k: int | None = None) -> None:
        k = sentence_at(t) if k is None else k
        if (k, re.sub(r"\d+ px", "", msg)) not in seen:  # once a sentence, however far it runs out
            seen.add((k, re.sub(r"\d+ px", "", msg)))
            out.append((k, round(t, 2), msg))

    for e in events:  # a part arriving while another leaves
        match e.direction:
            case Show(diagram=e_fig, parts=e_parts):
                for o in events:
                    match o.direction:
                        case Hide(diagram=o_fig, parts=o_parts):
                            if o_fig == e_fig and e.t0 < o.t1 and o.t0 < e.t1:
                                note(max(e.t0, o.t0), f"figure {e_fig}: {', '.join(e_parts)} arrives while {', '.join(o_parts)} leaves",
                                     e.sentence)
                        case Show() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue():
                            pass
                        case _ as never:
                            assert_never(never)
            case Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue():
                pass
            case _ as never:
                assert_never(never)
    for o in _overlays(plain, kinds, raw):
        if o.kind != "figure":
            continue
        fig = plan.figures[o.what]
        if fig.scene is not None:
            continue
        tr = tracks(fig, events, look.quiet, initial=figure_states.get(fig.id) if figure_states is not None else None)
        t = o.t0
        while t < min(o.t1, seconds):
            if o.alpha(t) >= 0.999:
                mo = moment(fig, tr, t)
                m = notation.matrices(fig, mo.moves)
                text = {
                    n: (
                        (lambda v: v[1] if v[2] >= 0.5 else v[0])(mo.text[nid])
                        if (nid := n.get("id")) is not None and nid in mo.text
                        else notation.content(n)
                    )
                    for n in fig.texts
                }
                shown = {**mo.shown, **{p: 0.0 for p, d in mo.drawn.items() if d <= 0}}  # a line not drawn covers nothing
                read = {n: 1.0 if notation.visible(fig, n, shown) >= SEEN else 0.0 for n in fig.painted}
                for problem in notation.type_problems(fig, m, text, read, None, None, mo.order, text_min=text_min):
                    if "across the edge" not in problem:  # a part on its way crosses the edges of where it goes: not wrong
                        note(t, f"figure {fig.id}: {problem.split(':')[0]}")
            t += step
    return sorted(out, key=lambda f: (f[1], f[0]))
