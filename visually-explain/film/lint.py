"""What a viewer would see wrong in a film, in motion, sentence by sentence (DESIGN.md, "Polishing: the levers").

A still shows where things are; these rules are about when: a field lit for a tenth of a second, a close shot
left before its sentence ends, the camera zooming out and straight back in, the camera flying toward a window
that has not come yet. Each rule is a function of one chapter's timeline (`Seen`) that returns `Finding`s,
and is written once: `bin/film lint` runs them all on a film's folder, and the tests run them on invented
scenes and the fixture films. Measurements are taken from the frames' SVG, which is what is drawn, or from
the timeline the frames are a pure function of.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import TypedDict, assert_never

from . import cast, folder, moments, screens, story, words
from .direction import (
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
    Pose,
    SceneCue,
    Show,
    Tint,
    Type,
    Write,
)
from .pictures import stage
from .pictures.stage import FPS, HEIGHT, WIDTH

HOME = (WIDTH / 2, HEIGHT / 2, 1.0)
# The checks' own numbers, not read from the stage, so a stage that drifts from its targets is caught.
LEAST_TEXT = 34  # px of font size at 1080p for legacy films without floor.txt (48 px for films with floor.txt)
LEAST_LINE = 3.0  # px at 1080p: a third of it is one phone pixel, the least a line survives being shown at
LEAST_MEMBER = 0.24  # of the frame's height, a member at its own place on its longer side: 260 px, about a quarter of
                     # the frame, so a phone shows it at 87 px, larger than an app icon; less is a thing not seen
LEAST_SCREEN = 18  # px of a window's body type while a sentence points at it: read in its close shot (~50 px)
SHARE = (0.7, 0.5)  # the group reaches this share of the frame on its longer side; with a wide member, which can go
                    # under or beside the rest, this on the other (a line of round members cannot be taller without
                    # being smaller). A lone member keeps room under it for its value, so 0.7, not the safe area's 0.84
BUSY = 0.3  # of a chapter's spoken frames, at most, in which something moves; see `busy`
BACK = stage.CAMERA + stage.READ  # a shot left and taken again within this is the camera going out and straight back
SWERVE = 0.1  # s: camera keys closer than this are one movement; the eased camera has hardly set off (ease < 0.2 %)
LATE = stage.ENTER  # s: the camera sets off toward a member that begins to come in later than this: a third of its
                    # way (ease(0.45 / 1.1) = 0.33) is flown over empty paper


@dataclass(frozen=True, order=True)
class Finding:
    """One thing a viewer would see wrong, where it is (sentence, from 0 in its chapter, and seconds into the
    chapter), which rule, what it is about, what is wrong in a writer's words, and what would fix it if known."""
    sentence: int
    t: float
    rule: str
    who: str
    says: str
    fix: str = ""


type Affine = tuple[float, float, float, float, float, float]
type TextEntry = tuple[str, float, float, float, float, float, float]
type RingEntry = tuple[stage.Box, float, stage.Box]


class FindingDict(TypedDict):
    sentence: int
    seconds: float
    chapter: int
    rule: str
    who: str
    says: str
    fix: str


# Reading a frame: every piece of type, every line and every ring, where it is on the 1080p frame ----------------

def _affine(text: str | None) -> Affine:
    """A transform attribute as (a, b, c, d, e, f): x' = a x + c y + e, y' = b x + d y + f."""
    m: Affine = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for op, args in re.findall(r"(\w+)\(([^)]*)\)", text or ""):
        v = [float(x) for x in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", args)]
        if op == "translate":
            n: Affine = (1.0, 0.0, 0.0, 1.0, v[0], v[1] if len(v) > 1 else 0.0)
        elif op == "scale":
            n = (v[0], 0.0, 0.0, v[1] if len(v) > 1 else v[0], 0.0, 0.0)
        elif op == "rotate":
            a = math.radians(v[0])
            c, s = math.cos(a), math.sin(a)
            n = (c, s, -s, c, 0.0, 0.0)
            if len(v) == 3:  # about a point: there, turn, and back
                n = _mul(_mul((1.0, 0.0, 0.0, 1.0, v[1], v[2]), n), (1.0, 0.0, 0.0, 1.0, -v[1], -v[2]))
        else:  # matrix
            n = (v[0], v[1], v[2], v[3], v[4], v[5])
        m = _mul(m, n)
    return m


def _mul(m: Affine, n: Affine) -> Affine:
    a, b, c, d, e, f = m
    return (a * n[0] + c * n[1], b * n[0] + d * n[1], a * n[2] + c * n[3], b * n[2] + d * n[3],
            a * n[4] + c * n[5] + e, b * n[4] + d * n[5] + f)


HELD = 0.25  # under `strong`, a text drawn weaker than this is held back (stage.STRONG_TEXT), there to be seen, not read


def _walk(svg: str, accent: set[str] | None = None) -> tuple[list[TextEntry], list[float], list[RingEntry]]:
    """(texts, strokes, rings). A text is (words, x, y, w, h, font px, opacity), counted when drawn stronger than 0.05:
    its box from Geist Mono's advance, cap height and a little below; a stroke is a stroked shape's line width; a ring is a line in one of the ring
    colours (`accent`: the look's accent and its `field`) round a part
    pointed at, as (box with its line, opacity, the view it is drawn in: the whole frame or one half)."""
    texts: list[TextEntry] = []
    strokes: list[float] = []
    rings: list[RingEntry] = []
    frame: stage.Box = (0.0, 0.0, float(WIDTH), float(HEIGHT))

    def visible_text(el: ET.Element, fill: str) -> tuple[str, int, int, int]:
        # Transparent spans still advance the pen and count towards the anchor.
        parts: list[str] = []
        first = last = pen = 0

        def add(text: str | None, visible: bool) -> None:
            nonlocal first, last, pen
            if text is not None and text != "":
                if visible:
                    if not parts:
                        first = pen
                    parts.append(text)
                    last = pen + len(text)
                pen += len(text)

        def visit(node: ET.Element, inherited: str) -> None:
            own = node.get("fill-opacity", inherited)
            visible = float(own.removesuffix("%")) > 0
            add(node.text, visible)
            for child in node:
                visit(child, own)
                add(child.tail, visible)

        visit(el, fill)
        return "".join(parts), first, last, pen

    def walk(el: ET.Element, m: Affine, sw: float, stroke: str | None, op: float, view: stage.Box | None,
             fill: str = "1") -> None:
        vb = el.get("viewBox")
        if vb is not None and vb:  # the frame, or one half of a split: its own view of the stage
            x, y, w, h = (float(el.get(a, "0")) for a in ("x", "y", "width", "height"))
            vx, vy, vw, vh = map(float, vb.split())
            m = _mul(m, (w / vw, 0.0, 0.0, h / vh, x - vx * w / vw, y - vy * h / vh))
            view = (x, y, w, h) if view is not None else frame
        m = _mul(m, _affine(el.get("transform")))
        sw_attr = el.get("stroke-width")
        sw = float(sw_attr) if sw_attr is not None else sw
        stroke = el.get("stroke", stroke)
        op *= float(el.get("opacity", "1"))
        tag = el.tag.rpartition("}")[2]
        k = math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
        if tag == "text":
            content, first, last, count = visible_text(el, fill)
            if not content:
                return
            f = float(el.get("font-size", "16")) * k
            x, y = float(el.get("x", "0")), float(el.get("y", "0"))
            x, y = m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]
            anchor = {"middle": .5, "end": 1.}.get(el.get("text-anchor", "start"), 0.)
            x += (first - anchor * count) * 0.6 * f
            w = (last - first) * 0.6 * f
            if op > 0.05:
                texts.append((content, x, y - 0.72 * f, w, 0.8 * f, f, op))
            return
        if tag in ("rect", "ellipse", "path", "polygon", "polyline", "line", "circle") and stroke not in (None, "none") \
                and op > 0.05 and float(el.get("stroke-opacity", "1")) > 0.5:
            strokes.append(sw * k)
        if tag == "rect" and accent is not None and el.get("stroke") in accent and el.get("fill") == "none" \
                and el.get("rx") in (str(stage.SCREEN_RING), str(2.5 * stage.RING)):
            x, y = float(el.get("x") or "0"), float(el.get("y") or "0")
            x, y, half = m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5], sw * k / 2
            rings.append(((x - half, y - half, float(el.get("width") or "0") * k + 2 * half, float(el.get("height") or "0") * k + 2 * half),
                          op, view if view is not None else frame))
        for c in el:
            walk(c, m, sw, stroke, op, view, el.get("fill-opacity", fill))

    walk(ET.fromstring(svg), (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), 1.0, None, 1.0, None)
    return texts, strokes, rings


def read(svg: str) -> tuple[list[tuple[str, float, float, float, float, float]], list[float]]:
    """(texts, strokes) of a frame's SVG: see `_walk`."""
    texts, strokes, _ = _walk(svg)
    return [(x[0], x[1], x[2], x[3], x[4], x[5]) for x in texts], strokes  # as before the ways: words, box and size, not how strongly drawn


def views(tl: stage.Timeline, t: float) -> list[tuple[stage.Box, float]]:
    """The views at t, each (the stage it shows, its zoom)."""
    aim = stage.camera(tl, t)
    vs: tuple[stage.View, ...] = aim if len(aim) == 2 else (aim,)
    tall = HEIGHT / len(vs)
    return [((cx - WIDTH / (2 * z), cy - tall / (2 * z), WIDTH / z, tall / z), z) for cx, cy, z in vs]


def view(tl: stage.Timeline, t: float, box: stage.Box) -> stage.Box:
    """A stage box as the camera shows it on the frame; in a split, in the half that shows its middle."""
    aim = stage.camera(tl, t)
    vs: tuple[stage.View, ...] = aim if len(aim) == 2 else (aim,)
    tall = HEIGHT / 2 if len(aim) == 2 else HEIGHT
    j = next((j for j, (_, cy, z) in enumerate(vs) if abs(box[1] + box[3] / 2 - cy) * z <= tall / 2), 0)
    cx, cy, z = vs[j]
    return (WIDTH / 2 + (box[0] - cx) * z, j * tall + tall / 2 + (box[1] - cy) * z, box[2] * z, box[3] * z)


def overlap(p: stage.Box, q: stage.Box) -> float:
    return max(0.0, min(p[0] + p[2], q[0] + q[2]) - max(p[0], q[0])) * max(0.0, min(p[1] + p[3], q[1] + q[3]) - max(p[1], q[1]))


def inside(p: stage.Box, q: stage.Box, slack: float = 2) -> bool:
    return p[0] >= q[0] - slack and p[1] >= q[1] - slack and p[0] + p[2] <= q[0] + q[2] + slack \
        and p[1] + p[3] <= q[1] + q[3] + slack


def part_box(d: cast.Drawing, part: str, box: stage.Box) -> stage.Box:
    x, y, w, h = stage._extent(d, part)
    k = box[2] / d.box[2]
    return (box[0] + (x - d.box[0]) * k, box[1] + (y - d.box[1]) * k, w * k, h * k)


# One chapter, staged ----------------------------------------------------------------------------------------

def _flat_aim(v: stage.Aim) -> tuple[float, ...]:
    if len(v) == 3:
        return v
    return v[0] + v[1]


class Seen:
    """A chapter's timeline with its frames read at most once each."""

    def __init__(
        self,
        plan: story.Plan,
        chapter: story.Chapter,
        timeline: stage.Timeline,
        drawings: dict[str, cast.Drawing],
        start: float = 0.0,
        spoken: list[words.Spoken] | None = None,
        voice: words.VoiceConfig | None = None,
        text_min: int | None = None,
    ) -> None:
        self.plan, self.ch, self.tl, self.drawings = plan, chapter, timeline, drawings
        self.start = start  # where the chapter begins in the film: times in what a finding says are the film's
        self.spoken = spoken  # the sentences as voiced, for word times; None: guessed where needed
        self.voice = voice  # the film's VoiceConfig when read from disk; None for synthetic unit scenes
        self.text_min = timeline.text_min if text_min is None else text_min
        self.byid: dict[str, stage.Actor] = {a.id: a for a in timeline.tracks}
        self.keys: list[tuple[float, stage.Aim]] = list(timeline.camera)
        self._read: dict[int, tuple[list[TextEntry], list[float], list[RingEntry]]] = {}

    def covered(self, t: float) -> bool:
        """Whether a figure or a card covers the whole frame at t: the stage is not drawn, and nothing on it is seen."""
        from .pictures import figure as runtime
        return isinstance(self.tl, runtime.Timeline) and any(o.alpha(t) >= 0.999 for o in self.tl.overlays)

    def frame(self, i: int) -> tuple[list[TextEntry], list[float], list[RingEntry]]:
        if i not in self._read:  # the stage's own frame: a figure or card drawn over it has its own rules (others)
            draw = getattr(stage.frame, "__wrapped__", stage.frame)
            col = self.tl.look.colours  # a ring is known by its role: the accent on the ground, `field` on a window
            self._read[i] = _walk(str(draw(self.tl, self.drawings, i)), {col["accent"], col.get("field", col["accent"])})
        return self._read[i]

    def screen(self, who: MemberId | InstanceName | str) -> bool:
        match who:
            case InstanceName(member=m):
                member: str = m
            case str():
                member = who
            case _ as never:
                assert_never(never)
        return getattr(self.drawings.get(member), "screen", None) is not None

    def sentence_at(self, t: float) -> int:
        """The sentence spoken at t; in a pause, the one that comes next; after the last, the last."""
        return next((k for k, (_, s1) in enumerate(self.tl.sentences) if t <= s1), len(self.tl.sentences) - 1)

    def moving(self, i: int) -> bool:
        """Whether the camera's view changes between frame i - 1 and frame i."""
        a, b = stage.camera(self.tl, (i - 1) / FPS), stage.camera(self.tl, i / FPS)
        return len(a) != len(b) or max(abs(x - y) for x, y in zip(_flat_aim(a), _flat_aim(b))) > 1e-3

    def when(self, t: float) -> str:
        return f"{self.start + t:.2f} s"

    def word(self, k: int, c: Direction) -> str:
        return self.ch.sentences[k].words[c.cue] if c.cue is not None else self.ch.sentences[k].words[0]


def _as_light(d: Direction) -> Light | None:
    match d:
        case Light():
            return d
        case (
            Pose() | Move() | Link() | Exit() | Type() | Mark() | Hold()
            | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue()
        ):
            return None
        case _ as never:
            assert_never(never)


def _close(aim: stage.Aim) -> bool:
    return len(aim) == 2 or abs(aim[2] - 1.0) > 1e-3


# 1. Every field a sentence points at is read: ringed, wholly in view, at full strength, for READ ---------------

def unread(s: Seen, excuse_late: bool = False, screens_only: bool = False) -> list[Finding]:
    """Every part a sentence points at is ringed, wholly in its view, at full strength (0.9) for stage.READ
    before its sentence's own shot is left (from its word to the next sentence's start, the ring's own end).
    The tests' older form (`excuse_late`, `screens_only`) skipped a word said too late to be read, and
    sentences that point at anything but fields of windows."""
    tl = s.tl
    out: list[Finding] = []
    for k, (s0, s1) in enumerate(tl.sentences):
        cs = s.ch.sentences[k].changes
        lights = [p for c in cs if (p := _as_light(c)) is not None]
        if screens_only and (not cs or len(lights) != len(cs) or any(not s.screen(c.who.member) for c in lights)):
            continue
        points = [c for c in lights if str(c.who) in s.byid]
        for c in points:
            who = str(c.who)
            a, d = s.byid[who], s.drawings[s.byid[who].member]
            onset = next((p[0] for p in a.points if p[2] == c.part and abs(p[1] - s1 - stage.FADE) < 1e-6), None)
            if onset is None or excuse_late and onset > s1 - stage.READ - stage.FADE:
                continue
            lit = _lit(s, a, d, c.part, onset, s1 + stage.GAP)
            if lit >= stage.READ - 1e-9:
                continue
            words, kind = s.ch.sentences[k].words, "field" if d.screen is not None else "part"
            said = f'"{s.word(k, c)}"'
            if c.cue is not None and c.cue == len(words) - 1:
                why, fix = f"because {said} is the sentence's last word", "say it earlier in the sentence"
            elif onset > s1 - stage.READ - stage.FADE:
                why, fix = f"because the sentence ends {s1 - onset:.2f} s after {said}", \
                    "say it earlier in the sentence, or give the sentence more words after it"
            elif sum(p.who == c.who for p in points) > 2:
                why, fix = f"one of {sum(p.who == c.who for p in points)} parts of {who} in one sentence", \
                    "point at two at most in a sentence"
            else:
                why, fix = "the camera does not show it whole that long", ""
            out.append(Finding(k, onset, "read", f"{who}.{c.part}",
                               f"the {kind} {who}.{c.part} is lit in view for {lit:.2f} s of the {stage.READ} s it needs, {why}", fix))
    return out


def _lit(s: Seen, a: stage.Actor, d: cast.Drawing, part: str, t0: float, t1: float) -> float:
    """Seconds between t0 and t1 the part's ring is drawn at 0.9 or more, wholly inside its view, where it should
    be, on every second frame."""
    x, y, w, h = stage._extent(d, part)
    pad, line = (stage.SCREEN_RING, stage.SCREEN_RING) if d.screen is not None else (2 * stage.RING, stage.RING)
    lit = 0
    for i in range(round(t0 * FPS), round(t1 * FPS), 2):
        t, box = i / FPS, stage.place(a, i / FPS)
        q = box[2] / d.box[2]
        ox, oy = (box[0], box[1]) if d.screen is not None else (box[0] - d.box[0] * q, box[1] - d.box[1] * q)
        ring = (ox + x * q - pad, oy + y * q - pad, w * q + 2 * pad, h * q + 2 * pad)
        if lit * 2 / FPS >= stage.READ - 1e-9:
            break  # read: how much longer it is lit does not matter
        if "underline" in s.tl.look.ways and f'data-mark="{a.id}.{part}"' in \
                getattr(stage.frame, "__wrapped__", stage.frame)(s.tl, s.drawings, i):  # pointed text, underlined: the
            # underline is the light, read while its point is at full strength with where its ring would be in view;
            # a part that is not text keeps its ring, and is read as before the ways
            u = max((stage._window(t, p0, p1) for p0, p1, p, _ in a.points if p == part), default=0.0) * stage.presence(a, t)
            lit += u >= 0.9 and any(inside(((ring[0] - vx) * z, (ring[1] - vy) * z, ring[2] * z, ring[3] * z),
                                           (0.0, 0.0, vw * z, vh * z), 1.0) for (vx, vy, vw, vh), z in views(s.tl, t))
            continue
        rings = s.frame(i)[2]
        lit += any(op >= 0.9 and inside(b, v, 1.0) and abs(b[0] - v[0] - want[0]) < 3 and abs(b[1] - v[1] - want[1]) < 3
                   and abs(b[2] - want[2]) < 3
                   for (vx, vy, _, _), z in views(s.tl, t)
                   for want in [((ring[0] - vx) * z - z * line / 2, (ring[1] - vy) * z - z * line / 2, ring[2] * z + z * line)]
                   for b, op, v in rings)
    return lit * 2 / FPS


# 2, 3. The camera: a close shot kept to its sentence's end, one movement a sentence, never out and back --------

def _about(s: Seen, k: int, aim: stage.Aim, t: float) -> bool:
    """Whether a camera aim shows what sentence k is about: the whole stage, or a view whose middle is on a
    member the sentence names."""
    if not _close(aim):
        return True
    named = {a for c in s.ch.sentences[k].changes for a in stage._named(c)}
    vs: tuple[stage.View, ...] = aim if len(aim) == 2 else (aim,)
    for cx, cy, _ in vs:
        if not any(b[0] <= cx <= b[0] + b[2] and b[1] <= cy <= b[1] + b[3] for a in named if a in s.byid
                   for b in [stage.place(s.byid[a], t)]):
            return False
    return True


def left_early(s: Seen) -> list[Finding]:
    """A close shot is not left before its sentence ends: no camera movement sets off inside a sentence away
    from a close view, unless the sentence points at more than one part (each read in turn) and the camera
    goes to another of them."""
    out: list[Finding] = []
    for t, aim in s.keys:
        k = s.sentence_at(t)
        s0, s1 = s.tl.sentences[k]
        turn = sum(_as_light(c) is not None for c in s.ch.sentences[k].changes) > 1 and _about(s, k, aim, t + stage.CAMERA)
        if s0 < t < s1 - 1 / FPS and _close(stage.camera(s.tl, t)) and not _same(stage.camera(s.tl, t), aim) and not turn:
            out.append(Finding(k, t, "close", "camera", f"the camera leaves its close shot at {s.when(t)}, "
                               f"{s1 - t:.2f} s before the sentence ends" + _cause(s, k, t), _cause_fix(s, k, t)))
    return out


def _cause(s: Seen, k: int, t: float) -> str:
    who = _newcomer(s, k)
    return f", to make room for {who}, who first comes in the next sentence" if who else ""


def _cause_fix(s: Seen, k: int, t: float) -> str:
    who = _newcomer(s, k)
    if not who:
        return ""
    nxt = s.ch.sentences[k + 1]
    c = next(c for c in nxt.changes if who in stage._named(c))
    return (f"give that change an @word later in the next sentence, so {who} comes in under its own words"
            if c.cue is None or c.cue == 0 else f"name {who} later in the next sentence")


def _newcomer(s: Seen, k: int) -> str:
    """A member first named in sentence k + 1 that comes in, or makes the others move, before sentence k ends."""
    if k + 1 >= len(s.ch.sentences):
        return ""
    s1 = s.tl.sentences[k][1]
    seen = {a for o in s.ch.sentences[:k + 1] for c in o.changes for a in stage._named(c)}
    for c in s.ch.sentences[k + 1].changes:
        for a in stage._named(c):
            if a not in seen and a in s.byid and (s.byid[a].enter < s1 or any(
                    m.t0 < s1 for o in s.tl.tracks for m in o.moves if s.tl.sentences[k][0] < m.t0)):
                return a
    return ""


def restless(s: Seen, every: bool = True) -> list[Finding]:
    """The camera moves at most once a sentence (counted from the previous sentence's end to its own, a cut into
    a split not counted), twice when the sentence points at two fields of one window, each read in turn.
    Unless `every` is False (the tests' older form), it also never sets off for one place and turns away before
    arriving, and never goes out and straight back to the shot it left."""
    out: list[Finding] = []
    tl = s.tl
    for k, (s0, s1) in enumerate(tl.sentences):
        start = tl.sentences[k - 1][1] if k else 0.0
        moves = sorted({round(t, 3) for t, aim in s.keys if start < t <= s1 and len(aim) == 3})
        if every:  # keys a few frames apart are one movement: the camera has hardly set off before it turns
            moves = [m for j, m in enumerate(moves) if not j or m - moves[j - 1] >= SWERVE]
        pts = s.ch.sentences[k].changes
        lights = [p for c in pts if (p := _as_light(c)) is not None]
        two = len(pts) == 2 and len(lights) == 2 and all(s.screen(c.who.member) for c in lights) and len({c.who for c in lights}) == 1
        if len(moves) > 1 + two:
            out.append(Finding(k, moves[1], "moves", "camera", f"the camera moves {len(moves)} times for this sentence "
                               f"(at {', '.join(f'{s.start + m:.2f}' for m in moves)} s)", _restless_fix(s, k, moves)))
    if not every:
        return out
    for j in range(1, len(s.keys)):
        (t0, a0), (t1, a1) = s.keys[j - 1], s.keys[j]
        if SWERVE <= t1 - t0 < stage.CAMERA - 1e-6 and len(a0) == 3 and len(a1) == 3 and a1 != a0 \
                and not _same(stage.camera(tl, t0 - 1e-6), a0) and not (j >= 2 and _same(s.keys[j - 2][1], a1)):
            out.append(Finding(s.sentence_at(t1), t1, "swerve", "camera", f"the camera sets off at {s.when(t0)} and "
                               f"turns away at {s.when(t1)}, {t1 - t0:.2f} s later, before it arrives"))
        if j >= 2 and _same(s.keys[j - 2][1], a1) and not _same(a0, a1) and _close(a1) and t1 - t0 < BACK:
            out.append(Finding(s.sentence_at(t1), t1, "back", "camera", f"the camera goes out at {s.when(t0)} and "
                               f"straight back to the same shot at {s.when(t1)}", _back_fix(s, t0, t1)))
    return out


def _same(a: stage.Aim, b: stage.Aim) -> bool:
    return len(a) == len(b) and max(abs(x - y) for x, y in zip(_flat_aim(a), _flat_aim(b))) < 1.0


def _back_fix(s: Seen, t0: float, t1: float) -> str:
    k0, k1 = s.sentence_at(t0), s.sentence_at(t1)
    if k0 == k1 and k1 and s.ch.sentences[k1].beat != s.ch.sentences[k1 - 1].beat:
        return "the beat ends on the whole stage and the next opens on the same shot: join the two beats, or open the new one on something else"
    return ""


def _restless_fix(s: Seen, k: int, moves: Sequence[float]) -> str:
    if k and s.ch.sentences[k].beat != s.ch.sentences[k - 1].beat:
        return "the new beat goes to the whole stage and then close again: join the two beats, or open the new one on the whole stage"
    return ""


# 4. Nothing arrives under a moving camera, and the camera never flies toward what is not there yet -------------

def early(s: Seen) -> list[Finding]:
    """The camera never sets off toward a member that begins to come in more than LATE later, and no member
    comes in or lands in another while the camera moves; one coming in where the camera is headed is the stage
    showing it to us, and is judged by when the camera set off."""
    out: list[Finding] = []
    tl = s.tl
    for j, (t, aim) in enumerate(s.keys):
        if not _close(aim):
            continue
        sights = [v for v, _ in views(replace(tl, camera=((t, aim),)), t + stage.CAMERA)]  # where it is headed
        until = s.keys[j + 1][0] if j + 1 < len(s.keys) else tl.seconds  # while it is headed or held there
        for a in tl.tracks:
            if a.kind == "link" or not t + LATE < a.enter < until:
                continue
            box = stage.place(a, max(a.enter, t + stage.CAMERA))
            if any(stage._overlaps(box, v) for v in sights):
                out.append(Finding(s.sentence_at(t), t, "early", a.id, f"the camera sets off toward {a.id} at {s.when(t)}, "
                                   f"{a.enter - t:.2f} s before it begins to come in",
                                   f"name {a.id} earlier, so it is there before the camera goes to it"))
    n = round(tl.seconds * FPS)
    moving = [False] + [s.moving(i) for i in range(1, n)]
    for a in tl.tracks:
        if a.kind == "link":
            continue
        arrivals = [("comes in", a.enter, a.enter + stage.ENTER)] if a.enter > 0 else []
        last = ""
        for m in a.moves:
            if m.dock and m.dock != last:
                arrivals.append((f"lands in {m.dock}", m.t0, m.t1))
            last = m.dock
        for what, t0, t1 in arrivals:
            hit = [i for i in range(max(1, math.ceil(t0 * FPS)), min(n, math.floor(t1 * FPS) + 1))
                   if moving[i] and not (what == "comes in" and _toward(s, a, i / FPS))]
            if hit:
                k = s.sentence_at(t1)
                change = next((c for c in s.ch.sentences[k].changes if a.id in stage._named(c)), None)
                fix = "give its change an @word, so it comes on its own word after the camera has stopped" \
                    if change is not None and change.cue is None else ""
                out.append(Finding(k, t0, "arrives", a.id, f"{a.id} {what} at {s.when(t0)} to {s.when(t1)} while the camera "
                                   f"moves", fix))
    return out


def _toward(s: Seen, a: stage.Actor, t: float) -> bool:
    """Whether the camera, at t, is on its way to a close shot of a: the stage's own reveal of a newcomer, whose
    timing `early` judges."""
    key = next(((k, aim) for k, aim in reversed(s.keys) if k <= t), None)
    if key is None or not _close(key[1]):
        return False
    box = stage.place(a, key[0] + stage.CAMERA)
    return any(stage._overlaps(box, v) for v, _ in views(replace(s.tl, camera=(key,)), key[0] + stage.CAMERA))


# 5. No view is held while what is under it moves --------------------------------------------------------------

def held(s: Seen, every: bool = True) -> list[Finding]:
    """No close view is held while members move (from its arrival, or a split's cut, to the next key). Unless
    `every` is False (the tests' older form), no member in a close view sets off on a glide while a sentence is
    spoken, whether the view is held or still on its way."""
    out: list[Finding] = []
    tl = s.tl
    told: set[tuple[str, stage.Move]] = set()
    for j, (t0, aim) in enumerate(s.keys):
        t1 = s.keys[j + 1][0] if j + 1 < len(s.keys) else tl.seconds
        hold = t0 if len(aim) == 2 else t0 + stage.CAMERA
        if not _close(aim) or hold >= t1:
            continue
        for a in tl.tracks:
            for m in a.moves:
                if m.t0 < t1 - 1e-6 and m.t1 > hold + 1e-6:
                    told.add((a.id, m))
                    out.append(Finding(s.sentence_at(max(m.t0, hold)), max(m.t0, hold), "held", a.id,
                                       f"the camera holds a close view from {s.when(hold)} while {a.id} moves under it "
                                       f"({s.when(m.t0)} to {s.when(m.t1)})"))
    if every:
        for a in tl.tracks:
            for m in a.moves:
                if (a.id, m) in told:
                    continue  # already said: it moves under a held view
                k = s.sentence_at(m.t0)
                s0, s1 = tl.sentences[k]
                aim = stage.camera(tl, m.t0)
                if s0 + 0.01 < m.t0 < s1 - 0.01 and _close(aim) and any(
                        stage._overlaps(stage.place(a, m.t0), v) for v, _ in views(tl, m.t0)) and \
                        not any(m.t0 - 1e-6 <= t <= m.t0 + 1e-6 and not _close(x) for t, x in s.keys):
                    out.append(Finding(k, m.t0, "glide", a.id, f"{a.id} glides at {s.when(m.t0)} to {s.when(m.t1)} under the "
                                       f"close shot, {s1 - m.t0:.2f} s before the sentence ends" + _cause(s, k, m.t0),
                                       _cause_fix(s, k, m.t0)))
    return out


# 6. Legible: a window read at its floor, words and members large enough, nothing piled up, the frame filled -----

def small_screen(s: Seen, excuse_two: bool = False) -> list[Finding]:
    """While a sentence points at a window, its type on the frame is at least LEAST_SCREEN, by the sentence's end
    (and at 60 % through it, unless the camera is on its way then). `excuse_two`: the tests' older form, which
    let two windows a sentence is about share the frame."""
    out: list[Finding] = []
    tl = s.tl
    for k, (s0, s1) in enumerate(tl.sentences):
        about = {
            str(p.who)
            for c in s.ch.sentences[k].changes
            if (p := _as_light(c)) is not None and s.screen(p.who.member) and str(p.who) in s.byid
        }
        if not about or excuse_two and len(about) > 1:
            continue
        for who in sorted(about):
            a, d = s.byid[who], s.drawings[s.byid[who].member]
            px = []
            for t in (s0 + 0.6 * (s1 - s0), s1 - 0.1):
                box = stage.place(a, t)
                cam = stage.camera(tl, t)
                fallback_z = cam[2] if len(cam) == 3 else max(cam[0][2], cam[1][2])
                zs = [z for v, z in views(tl, t) if stage._overlaps(box, v)] or [fallback_z]
                px.append(screens.FONT * box[2] / d.box[2] * max(zs))
            if min(px) < LEAST_SCREEN - 0.05:
                crowd = sorted(o.id for o, _, _ in stage.scene(tl, s1 - 0.1) if o.kind != "link" and o.id != who)
                out.append(Finding(k, s1 - 0.1, "small", who, f"{who}'s type is {min(px):.1f} px on the frame while this "
                                   f"sentence points at it; it needs {LEAST_SCREEN} px",
                                   f"give {who}'s sentences a beat without {', '.join(crowd)}" if crowd else ""))
    return out


def too_small(s: Seen, step: int = 6) -> list[Finding]:
    """No member at its own place is under LEAST_MEMBER of the frame's height, and no words under LEAST_TEXT;
    a window's own type has its floor in `small_screen`."""
    out: list[Finding] = []
    tl = s.tl
    seen: set[tuple[str, str]] = set()
    for i in range(0, round(tl.seconds * FPS), step):
        t = i / FPS
        if s.covered(t):
            continue
        cam = stage.camera(tl, t)
        z = cam[2] if len(cam) == 3 else 1.0
        windows = [view(tl, t, b) for a, b, _ in stage.scene(tl, t) if a.kind == "drawing" and s.screen(a.member)]
        for a, box, _ in stage.scene(tl, t):
            if a.kind == "drawing" and not stage.docked(a, t) and stage.presence(a, t) > 0.99 and \
                    max(box[2], box[3]) * z < LEAST_MEMBER * HEIGHT - 0.5 and not any(m.t0 <= t < m.t1 for m in a.moves) \
                    and (a.id, "small") not in seen:
                seen.add((a.id, "small"))
                out.append(Finding(s.sentence_at(t), t, "tiny", a.id, f"{a.id} is {max(box[2], box[3]) * z:.0f} px on its "
                                   f"longer side; a member needs {LEAST_MEMBER * HEIGHT:.0f} px"))
        for x in s.frame(i)[0]:  # under `strong`, words held back (under HELD) are there to be seen, not read
            if "strong" in tl.look.ways and x[6] < HELD:
                continue
            if x[5] < s.text_min - 0.5 and (x[0], "words") not in seen and not any(inside(x[1:5], w, 4) for w in windows):
                seen.add((x[0], "words"))
                out.append(Finding(s.sentence_at(t), t, "tiny", x[0], f'the words "{x[0]}" are set at {x[5]:.0f} px; '
                                   f"words need {s.text_min} px"))
    return out


def piled(s: Seen, pointers: bool = False, step: int = 3) -> list[Finding]:
    """Any two members resting in others, in one host or in two, apart (a sliver of 3 % of the smaller allowed);
    one resting in the other aside. With `pointers`, only pairs where one is a pointer (resting on something
    itself at rest); without, pointers are left out."""
    out: list[Finding] = []
    tl = s.tl
    seen: set[tuple[str, str]] = set()
    for i in range(0, round(tl.seconds * FPS), step):
        t = i / FPS
        rest = [
            (a, b, d)
            for a, b, _ in stage.scene(tl, t)
            if (d := stage.docked_to(a, t)) is not None and not any(m.t0 <= t < m.t1 for m in a.moves)
        ]
        points = {a.id for a, _, d in rest if stage.docked_to(s.byid[str(d.host)], t) is not None}
        rest = [(a, b, d) for a, b, d in rest if (a.id in points) == pointers or a.id not in points]
        for j, (a, p, da) in enumerate(rest):
            for b, q, db in rest[j + 1:]:
                if b.id != str(da.host) and a.id != str(db.host) and \
                        overlap(p, q) > 0.03 * min(p[2] * p[3], q[2] * q[3]) and \
                        (not pointers or a.id in points or b.id in points) and (a.id, b.id) not in seen:
                    seen.add((a.id, b.id))
                    out.append(Finding(s.sentence_at(t), t, "piled", f"{a.id}, {b.id}",
                                       f"{a.id} and {b.id} rest on top of each other"))
    return out


def unfilled(s: Seen) -> list[Finding]:
    """On the whole stage, near each sentence's end, the group reaches SHARE of the frame on its longer side and,
    with a wide member beside others, on the other."""
    out: list[Finding] = []
    tl = s.tl
    for k, (s0, e) in enumerate(tl.sentences):
        t = max(s0, e - 0.15)
        aim = stage.camera(tl, t)
        if len(aim) == 2 or aim[2] > 1:
            continue  # a close shot is framed by the camera's own rule
        texts = s.frame(round(t * FPS))[0]
        boxes = [view(tl, t, b) for a, b, op in stage.scene(tl, t) if a.kind != "link"] + [x[1:5] for x in texts]
        boxes = [(max(0, x), max(0, y), min(WIDTH, x + w) - max(0, x), min(HEIGHT, y + h) - max(0, y)) for x, y, w, h in boxes]
        if not boxes:
            continue
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        w, h = max(b[0] + b[2] for b in boxes) - x0, max(b[1] + b[3] for b in boxes) - y0
        here = [a for a, _, _ in stage.scene(tl, t) if a.kind != "link" and not stage.docked(a, t)]
        band = len(here) > 1 and any(a.kind == "drawing" and s.plan.cast[a.member].size == "wide" for a in here)
        long, other = sorted((w / WIDTH, h / HEIGHT), reverse=True)
        if long < SHARE[0] or (other < SHARE[1] and band):
            out.append(Finding(k, t, "fill", "stage", f"the picture fills {w / WIDTH:.0%} x {h / HEIGHT:.0%} of the frame; "
                               f"it needs {SHARE[0]:.0%} on its longer side" + (f" and {SHARE[1]:.0%} on the other" if band else "")))
    return out


# 7. Mostly still ----------------------------------------------------------------------------------------------

def busy(s: Seen) -> list[Finding]:
    """Something moves (a member, or the camera) in at most BUSY of a chapter's spoken frames: a picture that
    keeps moving under the words is not looked at. Measured with a steady synthetic voice: the fixture films
    (drawings and code) move in 2 to 17 % of their spoken frames, the scenes of windows the camera tests use
    in 2 to 28 % (a field's close shot is a movement a drawing's sentence does not have), and the breakers'
    restless scenes in 32 to 49 %."""
    share, worst = movement(s)
    if share <= BUSY:
        return []
    k = max(worst, key=lambda idx: worst[idx])
    return [Finding(k, s.tl.sentences[k][0], "busy", "chapter", f"something moves in {100 * share:.1f} % of this "
                    f"chapter's spoken frames, more than {100 * BUSY:.0f} %; this sentence moves the most, in "
                    f"{100 * worst[k]:.0f} % of its frames", "fewer changes of place or of shot in a row: stay with one "
                    "thing for two sentences before turning to the next")]


def movement(s: Seen) -> tuple[float, dict[int, float]]:
    """The share of spoken frames in which a member moves or the camera's view changes, and each sentence's."""
    tl, total, moved = s.tl, 0, 0
    per: dict[int, float] = {}
    for k, (s0, s1) in enumerate(tl.sentences):
        here = [i for i in range(math.ceil(s0 * FPS), math.floor(s1 * FPS) + 1) if not s.covered(i / FPS)]
        hit = sum(1 for i in here if any(m.t0 < i / FPS < m.t1 for a in tl.tracks for m in a.moves)
                  or (i > math.ceil(s0 * FPS) and s.moving(i)))
        total, moved, per[k] = total + len(here), moved + hit, hit / max(1, len(here))
    return moved / max(1, total), per


# 8. A change is done while its sentence is heard -----------------------------------------------------------------

def late(s: Seen) -> list[Finding]:
    """Every change a sentence writes (typing, a value, a move, a figure's write) is finished in the film before
    the next sentence begins. Its still (stage.still) shows it finished; the viewer sees that only later. The
    stage's own rearranging after an arrival is not a change the text wrote, and is not counted."""
    out: list[Finding] = []
    ss = s.tl.sentences
    for k, r in enumerate(s.tl.rests[:len(ss) - 1]):
        done, what = r[3]
        if what and done > ss[k + 1][0] + 0.5 / FPS:
            fix = "type fewer lines in this sentence, or give it more words" if ".type" in what else \
                "say its word earlier in the sentence, or give the sentence more words after it"
            out.append(Finding(k, round(done, 2), "overrun", what.split(" ")[0],
                               f"{what} is finished {done - ss[k + 1][0]:.2f} s into the next sentence: its still shows it "
                               "done, the film only once the next sentence is heard", fix))
    return out


def manner(s: Seen) -> list[Finding]:
    """A drawing made for an outlined look shown in a flat one, or the other way (its first line says what it was
    drawn for: cast.drawn_for), as DESIGN.md says: an outlined drawing (paper, night, plain) in cut or a flat words
    hand loses every outline, its bare lines and knocked-out faces with it; a cut drawing in an outlined look gets
    outlines round masses meant to be flat. Between paper and night a drawing stays right and is not named. No colour
    fixes it; drawing it again does. A drawing from before the mark is not judged."""
    out: list[Finding] = []
    seen: set[str] = set()
    want = s.tl.look.manner or "plain"
    flat = s.tl.look.fill == "flat"  # paper and night both outline every shape: between them a drawing stays right
    for a in s.tl.tracks:
        d = s.drawings.get(a.member)
        if a.kind != "drawing" or d is None or d.screen is not None or a.member in seen or not d.manner \
                or (d.manner == "cut") == flat:
            continue
        seen.add(a.member)
        k = next((i for i, (b, _) in enumerate(s.tl.sentences) if b >= a.enter), 0)
        out.append(Finding(k, round(a.enter, 2), "manner", a.member,
                           f"{a.member} was drawn for the {d.manner} look, and this film's look is {want}",
                           f"draw it again for this look (delete cast/{a.member}.txt and redo), or go back to the {d.manner} look"))
    return out


# All of them ---------------------------------------------------------------------------------------------------

def unsaid(s: Seen) -> list[Finding]:
    """Under `strong` only: a sentence's words name something on screen that is held back while it is spoken (a
    member by its id or instance name, or a value it shows), so its directions do not say what it is about. Names
    are matched as whole words, a plural counting, as the story parser matches terms."""
    if "strong" not in s.tl.look.ways:
        return []
    out = []
    for k, (s0, s1) in enumerate(s.tl.sentences):
        t, text = s0 + 0.75 * (s1 - s0), s.ch.sentences[k].text
        for a, _, op in stage.scene(s.tl, t):
            if a.kind == "link" or stage.presence(a, t) < 0.99 or stage.light(a, t) > 0.99:
                continue
            names = {a.name or a.member.replace("_", " ")}
            shown = [v for s_, e, v in a.values if s_ <= t] + [v for s_, _, _, v in a.points if v and s_ <= t] \
                if a.kind != "code" else []
            names |= {v for v in shown} | {w for v in shown for w in v.split() if w.isalpha() and len(w) > 2}
            said = sorted(n for n in names if n.strip() and story._uses(text, n))
            if said:
                out.append(Finding(k, t, "unsaid", a.id, f"the sentence says {', '.join(map(repr, said))}, and {a.id} is held "
                                   "back while it is spoken", f"name {a.id} in the sentence's changes, or say it another way"))
    return out


def hidden_or_empty(s: Seen) -> list[Finding]:
    """A chapter on disk that points at a hidden/absent part, moves or links to a hidden/absent target,
    or points at an empty label or empty text container, decided from the staged timeline via the
    renderer's own functions."""
    from . import sync

    out: list[Finding] = []
    for k, _, t_rep, kind, who, reason in stage.timeline_faults(s.tl, s.ch, s.plan, s.drawings, s.spoken):
        if kind == "lit_hidden_part":
            out.append(Finding(k, t_rep, "lit_hidden_part", who, reason))
        elif kind == "hidden_target":
            out.append(Finding(k, t_rep, "hidden_target", who, reason))
        elif kind == "lit_empty_label":
            out.append(Finding(k, t_rep, "lit_empty_label", who, reason))
        else:
            assert_never(kind)
    for k, _, t_rep, who, reason in sync.lit_empty_container_faults(s.tl, s.ch, s.plan, s.drawings, s.spoken):
        out.append(Finding(k, t_rep, "lit_empty_label", who, reason))
    return out


def shortfalls(s: Seen) -> list[Finding]:
    """Layout shortfalls accepted under the film's 48 px floor (between 34 and 48 px)."""
    if not s.tl.shortfalls:
        return []
    out: list[Finding] = []
    for sf in s.tl.shortfalls:
        beat_idx = sf.beat - 1
        k = next((idx for idx, sen in enumerate(s.ch.sentences) if sen.beat == beat_idx), 0)
        t = s.tl.sentences[k][0] if k < len(s.tl.sentences) else 0.0
        out.append(Finding(
            k,
            t,
            "unreadable_text",
            sf.member,
            f"`{sf.member}` in beat {sf.beat} came out at {sf.size} px (under {s.text_min} px)",
            f"put fewer members on screen in beat {sf.beat} or use shorter words on `{sf.member}`",
        ))
    return out


RULES = (unread, left_early, restless, early, held, small_screen, too_small, piled, unfilled, busy, manner, unsaid, hidden_or_empty, shortfalls)


def chapter_words(s: Seen) -> list[Finding]:
    """A chapter whose spoken words lie outside the range of the film's own voice (after switching voices or a hand edit)."""
    if s.voice is None:
        return []
    (lo, hi), _, _ = story.word_limits(s.voice.pace)
    count = sum(len(x.words) for x in s.ch.sentences)
    if lo <= count <= hi:
        return []
    way, verb = ("short", "add") if count < lo else ("long", "cut")
    return [Finding(0, 0.0, "words", f"chapter {s.ch.n}",
                    f"chapter {s.ch.n} has {count} spoken words; this voice holds {lo} to {hi}, so it will run {way} of its minute",
                    f"{verb} a sentence or two (aim for {lo} to {hi} words)")]


def check(s: Seen) -> list[Finding]:
    """Every rule on one chapter, in the order a viewer meets them. What the stage's rules find while a figure or
    a card covers the frame is not seen, and is not said; `overrun` and `words` are always said."""
    if not s.ch.sentences:
        return []
    found = [f for rule in RULES for f in rule(s) if not s.covered(f.t)]
    found += late(s) + others(s) + chapter_words(s)
    return sorted(set(found))


def others(s: Seen) -> list[Finding]:
    """Findings that other modules make about their own kinds of cast member join the list here: each such
    module exposes a function of the staged chapter, and is called from this one. A figure's: what it gets wrong
    only for a moment (pictures/figure.findings), with the voice's word times where the film has them."""
    from .pictures import figure
    out: list[Finding] = []
    for k, t, msg in figure.findings(s.ch, s.plan, s.spoken, s.tl.look, text_min=s.text_min):
        head = msg.partition(":")[0]
        who = head.removeprefix("figure ") if msg.startswith("figure ") else "figure"
        out.append(Finding(k, t, "figure", who, msg))
    return out


# The command ---------------------------------------------------------------------------------------------------

def refused_findings(root: Path, seens: Sequence[Seen], only: int | None = None) -> list[FindingDict]:
    """Standing build-time refusals (and placeholder title cards) recorded in `<film>/refused.json`."""
    refused = folder.read_refused(root)
    if not refused:
        return []
    offsets: dict[int, int] = {}
    acc = 0
    for idx, s in enumerate(seens, 1):
        offsets[idx] = acc
        acc += len(s.ch.sentences)
    out: list[FindingDict] = []
    for ch_n in sorted(refused):
        if only is not None and ch_n != only:
            continue
        rc = refused[ch_n]
        base = offsets.get(ch_n, 0)
        ch_start = round(seens[ch_n - 1].start, 2) if 1 <= ch_n <= len(seens) else 0.0
        fix = f"run: film redo --film {root} --chapter {ch_n}"
        if rc.kind == "placeholder_card":
            card_desc = rc.card if rc.card is not None and rc.card else f"Chapter {ch_n}"
            out.append({
                "sentence": base + 1,
                "seconds": ch_start,
                "chapter": ch_n,
                "rule": "unstageable",
                "who": f"chapter {ch_n}",
                "says": f'chapter {ch_n} stands refused (placeholder title card "{card_desc}"); no attempt could be staged',
                "fix": fix,
            })
        for rec in rc.refusals:
            if rec.sentence is not None and rec.sentence > 0:
                sent_film = base + rec.sentence
                if 1 <= ch_n <= len(seens) and rec.sentence <= len(seens[ch_n - 1].tl.sentences):
                    sec = round(seens[ch_n - 1].start + seens[ch_n - 1].tl.sentences[rec.sentence - 1][0], 2)
                else:
                    sec = ch_start
            else:
                sent_film = base + 1
                sec = ch_start
            out.append({
                "sentence": sent_film,
                "seconds": sec,
                "chapter": ch_n,
                "rule": rec.id,
                "who": f"chapter {ch_n}",
                "says": f"chapter {ch_n} stands refused ({rec.id}): {rec.reason}",
                "fix": fix,
            })
    return out


def lint(root: Path, only: int | None = None) -> list[FindingDict]:
    """Every finding in the film as its folder's text stands now, numbered as `sheet` numbers sentences (from 1
    across the film) and timed in seconds into the film."""
    seens = seen(root, only)
    out = findings(seens, only) + refused_findings(root, seens, only)
    return sorted(out, key=lambda f: (f["sentence"], f["seconds"], f["rule"]))


def seen(root: Path, only: int | None = None, *, strict_craft: bool = True) -> list[Seen]:
    """Every chapter of the film staged as its folder's text stands now, each at its start in the film."""
    from . import make
    if not (root / "plan.txt").is_file():
        raise SystemExit(f"film: {root / 'plan.txt'} is missing")
    voice = make.folder_voice(root)
    floor = make.folder_floor(root)
    plan, _, _ = make.from_disk(make.Folder(root), text_min=floor, strict_craft=strict_craft)
    if only is not None and not 1 <= only <= len(plan.heads):
        raise SystemExit(f"film: the film has chapters 1 to {len(plan.heads)}, not {only}")
    seens: list[Seen] = []
    start = 0.0
    for ch, tl, d, spoken in make.staged(root, voices=True, strict_craft=strict_craft):
        seens.append(Seen(plan, ch, tl, d, start, spoken, voice, text_min=floor))
        start += tl.seconds
    return seens


def early_quiet(seens: Sequence[Seen], only: int | None = None) -> list[FindingDict]:
    """Flag diagram parts that start dimmed (`data-quiet`) before the narration reaches them.

    Parts carried over from an earlier beat or chapter (already shown in an earlier diagram, or
    whose spoken texts were all already spoken in earlier sentences) are allowed under TASTE 1.1;
    unintroduced parts that start dimmed violate TASTE 1.9 and must use `data-hidden=""`.
    """
    if not seens:
        return []
    from . import figure as notation
    from . import sync

    sent_words: list[frozenset[str]] = [
        frozenset(sync._words_of(sen.text))
        for s in seens
        for sen in s.ch.sentences
    ]
    sent_nums = [
        sync._spoken_num_seq(sen.text)
        for s in seens
        for sen in s.ch.sentences
    ]

    out: list[FindingDict] = []
    seen_figs: set[str] = set()
    prior_shown: set[str] = set()
    g = 0
    for ch_n, s in enumerate(seens, 1):
        for k, sen in enumerate(s.ch.sentences):
            fid = s.ch.figures[sen.beat] if s.ch.figures and sen.beat < len(s.ch.figures) else ""
            if fid:
                fig = s.plan.figures.get(fid)
                if fig is not None:
                    first_visit = fid not in seen_figs
                    if first_visit:
                        seen_figs.add(fid)
                        init_st = notation.initial(fig)
                        if fig.quiet:
                            early_parts: list[str] = []
                            for p in fig.quiet:
                                node = fig.parts.get(p)
                                if node is None or notation.visible(fig, node, init_st.shown) <= 0.05:
                                    continue
                                if g == 0:
                                    carryover = False
                                else:
                                    p_texts = [
                                        notation.content(n).strip()
                                        for n in node.walk()
                                        if n.tag == "text" and notation.content(n).strip()
                                    ]
                                    spoken_idxs = [
                                        idx
                                        for txt in p_texts
                                        if (idx := sync._first_spoken_index(txt, sent_words, sent_nums)) is not None
                                    ]
                                    if spoken_idxs:
                                        carryover = all(idx < g for idx in spoken_idxs)
                                    else:
                                        carryover = p in prior_shown
                                if not carryover:
                                    early_parts.append(p)
                            if early_parts and (only is None or ch_n == only):
                                t0 = s.start + (s.tl.sentences[k][0] if k < len(s.tl.sentences) else 0.0)
                                out.append({
                                    "sentence": g + 1,
                                    "seconds": round(t0, 2),
                                    "chapter": ch_n,
                                    "rule": "figure",
                                    "who": fid,
                                    "says": (
                                        f"figure {fid}: {', '.join(early_parts)} start dimmed (data-quiet) "
                                        "before the narration reaches them"
                                    ),
                                    "fix": 'mark upcoming parts data-hidden="" and show each on the sentence that reaches it',
                                })
                        for p, node in fig.parts.items():
                            if p not in fig.quiet and notation.visible(fig, node, init_st.shown) > 0.05:
                                prior_shown.add(p)
                    for c in sen.changes:
                        match c:
                            case Show(diagram=d_id, parts=parts) | Draw(diagram=d_id, parts=parts):
                                if str(d_id) == fid:
                                    prior_shown.update(str(p) for p in parts)
                            case Write(diagram=d_id, part=part):
                                if str(d_id) == fid:
                                    prior_shown.add(str(part))
                            case (
                                Pose()
                                | Light()
                                | Move()
                                | Link()
                                | Exit()
                                | Type()
                                | Mark()
                                | Hold()
                                | Hide()
                                | Dim()
                                | LightInDiagram()
                                | MoveInDiagram()
                                | Tint()
                                | SceneCue()
                            ):
                                pass
                            case _ as never:
                                assert_never(never)
            g += 1
    return out


_TOFU_MONO_RE = re.compile(r"[✓✔✗✘]")
_SVG_TRANSFORM_OP_RE = re.compile(r"(translate|scale)\(\s*([+-]?[0-9.]+)(?:[\s,]+([+-]?[0-9.]+))?\s*\)")


def _apply_svg_transform(
    tx: float,
    ty: float,
    sx: float,
    sy: float,
    tr: str,
) -> tuple[float, float, float, float]:
    """Compose an SVG transform list left-to-right onto `(tx, ty, sx, sy)`."""
    if not tr:
        return tx, ty, sx, sy
    for op, a_s, b_s in _SVG_TRANSFORM_OP_RE.findall(tr):
        a = float(a_s)
        if op == "translate":
            b = float(b_s) if b_s else 0.0
            tx += sx * a
            ty += sy * b
        elif op == "scale":
            b = float(b_s) if b_s else a
            sx *= a
            sy *= b
    return tx, ty, sx, sy


def _parse_svg_num(raw: str | None, default: float = 0.0) -> float:
    if raw is None:
        return default
    cleaned = raw.removesuffix("px").strip()
    if not cleaned:
        return default
    try:
        return float(cleaned)
    except ValueError:
        return default


def _est_svg_text_bbox(
    el: ET.Element,
    tx: float,
    ty: float,
    sx: float,
    sy: float,
) -> tuple[float, float, float, float]:
    """Estimate rendered 1920x1080 bounding box `(x0, y0, x1, y1)` of a procedural `<text>` element."""
    text = "".join(el.itertext())
    x = _parse_svg_num(el.attrib.get("x"), 0.0) * sx + tx
    y = _parse_svg_num(el.attrib.get("y"), 0.0) * sy + ty
    fs = _parse_svg_num(el.attrib.get("font-size"), 16.0) * max(abs(sx), abs(sy))
    ff = el.attrib.get("font-family", "")
    anchor = el.attrib.get("text-anchor", "start")
    char_w = fs * (0.60 if "mono" in ff.lower() else 0.52)
    w = max(char_w, len(text) * char_w)
    if anchor == "middle":
        x0, x1 = x - w * 0.5, x + w * 0.5
    elif anchor == "end":
        x0, x1 = x - w, x
    else:
        x0, x1 = x, x + w
    return x0, y - fs * 0.78, x1, y + fs * 0.16


def _check_procedural_svg_frame(
    fid: str,
    svg_str: str,
    t_sec: float,
    is_matte: bool,
    seen_issues: set[str],
    issues: list[tuple[str, str]],
) -> None:
    """Fast deterministic SVG geometry, overlap, zoomed-rest bounds (`TASTE 8.4`), tofu-glyph, and matte-craft check."""
    from . import figure as notation

    try:
        root = ET.fromstring(svg_str)
    except ET.ParseError:
        return

    texts: list[tuple[str, float, tuple[float, float, float, float], str]] = []
    cam_zoomed = False
    cam_moving = False

    def _add(key: str, msg: str, fix: str) -> None:
        if key not in seen_issues:
            seen_issues.add(key)
            issues.append((msg, fix))

    def _walk(
        el: ET.Element,
        tx: float,
        ty: float,
        sx: float,
        sy: float,
        op: float,
        moment_grp: str,
        moment_kind: str,
    ) -> None:
        nonlocal cam_zoomed, cam_moving
        etag = el.tag.split("}", 1)[-1]
        if etag in ("defs", "clipPath", "mask"):
            return
        cur_op = op * _parse_svg_num(el.attrib.get("opacity"), 1.0)
        if cur_op <= 0.15:
            return
        if el.attrib.get("data-camera") == "1":
            cam_zoomed = True
            if el.attrib.get("data-camera-moving") == "1":
                cam_moving = True

        cur_tx, cur_ty, cur_sx, cur_sy = _apply_svg_transform(tx, ty, sx, sy, el.attrib.get("transform", ""))
        dm = el.attrib.get("data-moment", "")
        cur_mgrp = f"{dm}:{id(el)}" if dm in ("odometer", "morph_pill") else moment_grp
        cur_mkind = dm or moment_kind

        if etag == "text":
            txt = "".join(el.itertext()).strip()
            if txt:
                if notation._SLOP_SEPARATOR_RE.search(txt) is not None:
                    key = f"sep:{txt[:40]}"
                    _add(
                        key,
                        f"figure {fid}: {txt[:40]!r} uses a middot or em-dash UI separator",
                        "separate labels with whitespace, column alignment, or commas instead",
                    )
                ff = el.attrib.get("font-family", "")
                if "mono" in ff.lower() and _TOFU_MONO_RE.search(txt) is not None:
                    key = f"tofu:{txt[:40]}"
                    _add(
                        key,
                        f"figure {fid}: {txt[:40]!r} uses a checkmark/cross glyph in monospace font (renders as tofu under film-raster)",
                        "replace raw ✓/✗ text with vector `ui.check_mark()` or `ui.cross_mark()` paths",
                    )
                text_op = cur_op * _parse_svg_num(el.attrib.get("fill-opacity"), 1.0)
                if text_op >= 0.30:
                    bbox = _est_svg_text_bbox(el, cur_tx, cur_ty, cur_sx, cur_sy)
                    texts.append((txt, text_op, bbox, cur_mgrp))
            return

        if is_matte and etag == "circle" and cur_mkind not in ("stroke_check", "stroke_cross"):
            rv = _parse_svg_num(el.attrib.get("r"), 0.0)
            if 7.5 < rv <= 16.0:
                key = f"dot:{rv:g}"
                _add(
                    key,
                    f"figure {fid}: status dot radius {rv:g}px exceeds delicate matte range (4–5px)",
                    "use crisp 4–5px status dots (`ui.status_dot(..., r=4.5)`)",
                )
        elif is_matte and etag in ("line", "rect"):
            swv = _parse_svg_num(el.attrib.get("stroke-width"), 0.0)
            if swv > 3.0:
                key = f"sw:{swv:g}"
                _add(
                    key,
                    f"figure {fid}: stroke-width={swv:g}px is chunky for matte UI geometry",
                    "use 1px rings/dividers and 1.5–2px lines/arrows on matte",
                )

        for child in el:
            _walk(child, cur_tx, cur_ty, cur_sx, cur_sy, cur_op, cur_mgrp, cur_mkind)

    _walk(root, 0.0, 0.0, 1.0, 1.0, 1.0, "", "")

    # Frame-bounds check: wide shots require all visible text inside [0..W, 0..H];
    # zoomed camera rests (`data-camera="1"` & `data-camera-moving="0"`) enforce `TASTE 8.4`:
    # every active text (`opacity >= 0.35`) must be wholly inside or wholly outside the frame.
    for txt, text_op, (x0, y0, x1, y1), _ in texts:
        if not cam_zoomed:
            if x0 < -4.0 or x1 > WIDTH + 4.0 or y0 < -4.0 or y1 > HEIGHT + 4.0:
                key = f"oob:{txt[:32]}"
                _add(
                    key,
                    f"figure {fid}: text {txt[:32]!r} clips off-canvas at t={t_sec:.2f}s ({x0:.0f},{y0:.0f})-({x1:.0f},{y1:.0f})",
                    "keep all visible text inside the 1920x1080 frame with clean outer margins",
                )
        elif not cam_moving and text_op >= 0.35:
            wholly_in = x0 >= -2.0 and x1 <= WIDTH + 2.0 and y0 >= -2.0 and y1 <= HEIGHT + 2.0
            wholly_out = x1 <= 2.0 or x0 >= WIDTH - 2.0 or y1 <= 2.0 or y0 >= HEIGHT - 2.0
            if not (wholly_in or wholly_out):
                key = f"zclip:{txt[:32]}"
                _add(
                    key,
                    f"figure {fid}: clipped active text in zoomed shot at t={t_sec:.2f}s {txt[:32]!r} ({x0:.0f},{y0:.0f})-({x1:.0f},{y1:.0f})",
                    "re-center or back off the camera zoom (and fade top headers via `ui.header_opacity(z)`) so active text sits wholly inside or wholly outside the 1920x1080 frame",
                )

    # Pairwise visible `<text>` bbox overlap check (skipping paired rolling texts inside one odometer/morph_pill slot)
    for i in range(len(texts)):
        t1, _, (ax0, ay0, ax1, ay1), mg1 = texts[i]
        for j in range(i + 1, len(texts)):
            t2, _, (bx0, by0, bx1, by1), mg2 = texts[j]
            if mg1 and mg1 == mg2:
                continue
            ox = min(ax1, bx1) - max(ax0, bx0)
            oy = min(ay1, by1) - max(ay0, by0)
            if ox > 6.0 and oy > 6.0:
                pair_key = f"ov:{min(t1[:28], t2[:28])}|{max(t1[:28], t2[:28])}"
                _add(
                    pair_key,
                    f"figure {fid}: overlapping text at t={t_sec:.2f}s ({ox:.0f}x{oy:.0f}px): {t1[:28]!r} vs {t2[:28]!r}",
                    "separate labels with clear vertical/horizontal spacing or finish exiting the previous card before expanding the next",
                )


def _procedural_sample_times(s: Seen, fid: str) -> list[float]:
    """Sentence stills + 0.10 s transition strips around cues/beats + 3.5 s sweep for procedural SVG verification."""
    from .pictures import figure as pic_figure

    times: set[float] = set()
    fps = getattr(s.tl, "fps", FPS)
    active_a: float | None = None
    active_b: float | None = None
    for sk, ssen in enumerate(s.ch.sentences):
        sfid = s.ch.figures[ssen.beat] if s.ch.figures and ssen.beat < len(s.ch.figures) else ""
        if sfid != fid or sk >= len(s.tl.sentences):
            continue
        sa, sb = s.tl.sentences[sk]
        active_a = sa if active_a is None else min(active_a, sa)
        active_b = sb if active_b is None else max(active_b, sb)
        _, fi = stage.still(s.tl, sk)
        times.add(round(fi / fps, 3))
        # 0.10 s transition strip at beat / sentence entry (catches sub-second opaque morph overlaps)
        if sk == 0 or s.ch.sentences[sk - 1].beat != ssen.beat:
            for dt in (0.05, 0.15, 0.25, 0.35):
                if sa + dt <= s.tl.seconds:
                    times.add(round(sa + dt, 3))
    if isinstance(s.tl, pic_figure.Timeline):
        cues = dict(dict(s.tl.scene_cues).get(fid, ()))
        for name, ct in cues.items():
            if name in ("duration", "t_start", "t_end") or name.endswith(("_start", "_end")):
                continue
            for dt in (0.05, 0.15, 0.25, 0.35):
                if 0.0 <= ct + dt <= s.tl.seconds:
                    times.add(round(ct + dt, 3))
    if active_a is not None and active_b is not None:
        t_cur = active_a + 0.5
        while t_cur < active_b:
            times.add(round(t_cur, 3))
            t_cur += 1.0
    return sorted(times)


def figure_craft(seens: Sequence[Seen], only: int | None = None) -> list[FindingDict]:
    """Flag figure-level visual craft tells (pill-badge-itis, non-derived nested radii, and
    saturated borders on large dark containers) under the `figure` lint rule."""
    if not seens:
        return []
    from . import cast as _cast
    from . import figure as notation

    saturated = frozenset({"accent", "warn", "positive", "caution", *_cast.HUE_NAMES})
    container_fills = frozenset({
        "surface", "surface2", "surface3", "accent2", "paper",
        "accent_fill", "positive_fill", "caution_fill", "warn_fill",
    })
    out: list[FindingDict] = []
    checked_figs: set[str] = set()
    g = 0
    for ch_n, s in enumerate(seens, 1):
        if s.text_min < stage.FLOOR:
            g += len(s.ch.sentences)
            continue
        for k, sen in enumerate(s.ch.sentences):
            fid = s.ch.figures[sen.beat] if s.ch.figures and sen.beat < len(s.ch.figures) else ""
            if fid and fid not in checked_figs:
                fig = s.plan.figures.get(fid)
                if fig is not None:
                    checked_figs.add(fid)
                    if only is None or ch_n == only:
                        t0 = s.start + (s.tl.sentences[k][0] if k < len(s.tl.sentences) else 0.0)
                        is_matte = s.tl.look.manner == "matte"
                        issues: list[tuple[str, str]] = []
                        if fig.scene is not None:
                            # Sample sentence stills, 0.10 s cue/beat transition strips, and uniform timeline sweep.
                            seen_issues: set[str] = set()
                            fps = getattr(s.tl, "fps", FPS)
                            max_fi = max(0, round(s.tl.seconds * fps) - 1)
                            for t_sec in _procedural_sample_times(s, fid):
                                fi = min(max_fi, max(0, round(t_sec * fps)))
                                svg_str = stage.frame(s.tl, s.drawings, fi)
                                _check_procedural_svg_frame(fid, svg_str, t_sec, is_matte, seen_issues, issues)
                        else:
                            rects: list[tuple[notation.Node, notation.Box, float, str, str]] = []
                            for n in fig.painted:
                                if n.tag != "rect" or n not in fig.local:
                                    continue
                                box = notation.box_of(fig, [n], fig.matrix)
                                rx = float((n.get("rx") or n.get("ry") or "0").removesuffix("px") or "0")
                                fill = n.inherited("fill", "ink")
                                stroke = n.inherited("stroke", "none")
                                rects.append((n, box, rx, fill, stroke))

                            text_boxes = [
                                (tn, notation.text_box(tn, fig.matrix[tn])[0], notation.content(tn))
                                for tn in fig.texts
                            ]

                            # 1. Saturated container border on large filled containers (dashed hidden-state borders allowed)
                            for n, (_, _, rw, rh), _, fill, stroke in rects:
                                if (
                                    rw >= 120.0
                                    and rh >= 60.0
                                    and fill in container_fills
                                    and stroke in saturated
                                    and n.get("stroke-dasharray") is None
                                ):
                                    pid = fig.part_of(n) or f"line {n.line}"
                                    issues.append((
                                        f"figure {fid}: container {pid} uses saturated stroke={stroke!r}",
                                        'use flat stepped surface fills (surface, surface2) with a subtle 1px stroke="ring"',
                                    ))

                            # 2. Pill-badge-itis (small high-radius rect enclosing short status text)
                            for n, (rx0, ry0, rw, rh), rx, _, _ in rects:
                                if rw <= 280.0 and rh <= 64.0 and rh > 0.0 and rx >= rh / 3.0:
                                    for _, (tx, ty, tw, th), txt in text_boxes:
                                        if (
                                            len(txt) <= 24
                                            and tx >= rx0 - 2.0
                                            and ty >= ry0 - 2.0
                                            and tx + tw <= rx0 + rw + 2.0
                                            and ty + th <= ry0 + rh + 2.0
                                        ):
                                            pid = fig.part_of(n) or f"line {n.line}"
                                            issues.append((
                                                f"figure {fid}: {pid} wraps {txt!r} in a rounded pill badge",
                                                "replace pill capsules with an open sentence-case label and a small filled or hollow circle dot",
                                            ))
                                            break

                            # 3. Non-derived nested corner radii (inner_rx >= outer_rx)
                            for inner, (ix, iy, iw, ih), irx, _, _ in rects:
                                if irx <= 0.0:
                                    continue
                                for outer, (ox, oy, ow, oh), orx, _, _ in rects:
                                    if outer is inner or orx < 4.0:
                                        continue
                                    pad_l, pad_t = ix - ox, iy - oy
                                    pad_r, pad_b = (ox + ow) - (ix + iw), (oy + oh) - (iy + ih)
                                    if min(pad_l, pad_t, pad_r, pad_b) >= 4.0 and irx >= orx:
                                        pid = fig.part_of(inner) or f"line {inner.line}"
                                        issues.append((
                                            f"figure {fid}: nested rect {pid} has rx={irx:g} >= outer rx={orx:g}",
                                            "derive nested corner radius as inner_rx = max(2, outer_rx - padding)",
                                        ))
                                        break

                            # 4. Left-edge accent strips & middot/em-dash UI separators (reached when
                            #    scoring pre-0.5.0 folders with strict_craft=False)
                            for strip in notation.left_accent_strips(fig):
                                pid = fig.part_of(strip) or f"line {strip.line}"
                                issues.append((
                                    f"figure {fid}: {pid} has a narrow vertical accent strip along a card's left edge",
                                    'remove it and separate cards with flat surface tokens (surface, surface2) and a 1px ring',
                                ))
                            for tn in notation.slop_separator_texts(fig):
                                txt = notation.content(tn)
                                issues.append((
                                    f"figure {fid}: {txt[:40]!r} uses a middot or em-dash UI separator",
                                    "separate labels with whitespace, column alignment, or commas instead",
                                ))
                            for tn in fig.texts:
                                txt = notation.content(tn)
                                ff = tn.inherited("font-family", "")
                                if txt and "mono" in ff.lower() and _TOFU_MONO_RE.search(txt) is not None:
                                    issues.append((
                                        f"figure {fid}: {txt[:40]!r} uses a checkmark/cross glyph in monospace font (renders as tofu under film-raster)",
                                        "replace raw ✓/✗ text with vector `<path>` checkmark/cross geometry",
                                    ))

                            # 5. Matte UI hairline, dot, and multi-tier typography hierarchy checks
                            if is_matte:
                                for n in fig.painted:
                                    if n.tag in ("line", "rect"):
                                        sw_raw = (n.get("stroke-width") or "").removesuffix("px").strip()
                                        try:
                                            swv = float(sw_raw)
                                        except ValueError:
                                            swv = 0.0
                                        if swv > 3.0:
                                            pid = fig.part_of(n) or f"line {n.line}"
                                            issues.append((
                                                f"figure {fid}: {pid} uses chunky stroke-width={swv:g}px on matte",
                                                "use 1px rings/dividers and 1.5–2px lines/arrows on matte",
                                            ))
                                    elif n.tag == "circle":
                                        r_raw = (n.get("r") or "").removesuffix("px").strip()
                                        try:
                                            rv = float(r_raw)
                                        except ValueError:
                                            rv = 0.0
                                        if 7.5 < rv <= 16.0:
                                            pid = fig.part_of(n) or f"line {n.line}"
                                            issues.append((
                                                f"figure {fid}: {pid} uses oversized status dot r={rv:g}px on matte",
                                                "use crisp 4–5px status dots on matte",
                                            ))
                                sizes = [notation.text_box(tn, fig.matrix[tn])[1] for tn in fig.texts]
                                if len(sizes) >= 2 and min(sizes) < 40.0 and max(sizes) < 40.0 and max(sizes) / max(min(sizes), 1.0) < 1.5:
                                    issues.append((
                                        f"figure {fid}: matte text sizes ({min(sizes):.0f}–{max(sizes):.0f}px) lack hero hierarchy",
                                        "pair 20–32px metadata/labels with >= 44px hero values for a clear ~2x jump",
                                    ))

                        for says, fix in issues:
                            out.append({
                                "sentence": g + 1,
                                "seconds": round(t0, 2),
                                "chapter": ch_n,
                                "rule": "figure",
                                "who": fid,
                                "says": says,
                                "fix": fix,
                            })
            g += 1
    return out


_REDUNDANT_CHROME_RE = re.compile(
    r"^(?:act\s+(?:i|ii|iii|iv|v|[1-9])\b|part\s+[1-9]\b|time\s*→|←\s*time)$",
    re.IGNORECASE,
)
ATTENTION_WORDS_AVG_MAX = 55.0
ATTENTION_WORDS_PEAK_MAX = 80
ATTENTION_MOVING_PCT_MAX = 75.0
ATTENTION_MIN_AMBIENT_SECONDS = 8.0
ATTENTION_WIDE_MOTION_MAX = 4


class ChapterAttentionMetrics(TypedDict):
    chapter: int
    frames_sampled: int
    words_avg: float
    words_peak: int
    moving_pct: float
    calm_hold_pct: float
    wide_spread_motion_frames: int
    ambient_drift: bool
    chrome_hits: list[str]


class AttentionMetrics(TypedDict):
    chapters: list[ChapterAttentionMetrics]
    words_avg: float
    words_peak: int
    moving_pct: float
    calm_hold_pct: float
    wide_spread_motion_frames: int


def _element_zone(el: ET.Element, etag: str, tx: float, ty: float, sx: float, sy: float) -> tuple[int, int] | None:
    """Map an SVG element's anchor center into a 3x2 grid `(gx in 0..2, gy in 0..1)` over 1920x1080."""
    if etag == "rect":
        w = _parse_svg_num(el.attrib.get("width"), 0.0) * sx
        h = _parse_svg_num(el.attrib.get("height"), 0.0) * sy
        if w >= WIDTH * 0.95 and h >= HEIGHT * 0.95:
            return None  # full-canvas ground rect
        cx = (_parse_svg_num(el.attrib.get("x"), 0.0) * sx + tx) + w * 0.5
        cy = (_parse_svg_num(el.attrib.get("y"), 0.0) * sy + ty) + h * 0.5
    elif etag in ("circle", "ellipse"):
        cx = _parse_svg_num(el.attrib.get("cx"), 0.0) * sx + tx
        cy = _parse_svg_num(el.attrib.get("cy"), 0.0) * sy + ty
    elif etag == "line":
        x1 = _parse_svg_num(el.attrib.get("x1"), 0.0) * sx + tx
        y1 = _parse_svg_num(el.attrib.get("y1"), 0.0) * sy + ty
        x2 = _parse_svg_num(el.attrib.get("x2"), 0.0) * sx + tx
        y2 = _parse_svg_num(el.attrib.get("y2"), 0.0) * sy + ty
        cx, cy = (x1 + x2) * 0.5, (y1 + y2) * 0.5
    elif etag == "text":
        x0, y0, x1, y1 = _est_svg_text_bbox(el, tx, ty, sx, sy)
        cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    elif etag == "path":
        d = el.attrib.get("d", "")
        m = re.search(r"[ML]\s*([+-]?[0-9.]+)[\s,]+([+-]?[0-9.]+)", d)
        if m is None:
            return None
        cx = float(m.group(1)) * sx + tx
        cy = float(m.group(2)) * sy + ty
    else:
        return None
    gx = min(2, max(0, int(cx / (WIDTH / 3.0))))
    gy = min(1, max(0, int(cy / (HEIGHT / 2.0))))
    return gx, gy


_HERO_TACTILE_MOMENTS: frozenset[str] = frozenset({
    "odometer",
    "padlock",
    "stroke_check",
    "stroke_cross",
})
_PERIPHERAL_TACTILE_MOMENTS: frozenset[str] = frozenset({
    "morph_pill",
    "square_trace",
})


def _svg_tactile_audit(svg_str: str) -> tuple[list[str], list[str], list[str]]:
    """Audit one SVG frame for tactile & camera craft violations (`TASTE 5.20`, `TASTE 5.21`):
    returns `(oversized_square_traces, competing_tactile_pairs, camera_tactile_clashes)`."""
    try:
        root = ET.fromstring(svg_str)
    except ET.ParseError:
        return [], [], []

    oversized: list[str] = []
    active_moments: list[str] = []
    cam_moving = False

    def _walk(el: ET.Element, loc_sx: float, loc_sy: float, op: float, inside_moment: bool) -> None:
        nonlocal cam_moving
        etag = el.tag.split("}", 1)[-1]
        if etag in ("defs", "clipPath", "mask"):
            return
        cur_op = op * _parse_svg_num(el.attrib.get("opacity"), 1.0)
        if cur_op <= 0.15:
            return
        is_cam = el.attrib.get("data-camera") == "1"
        if is_cam and el.attrib.get("data-camera-moving") == "1":
            cam_moving = True

        # Measure square_trace compactness in scene space (excluding camera zoom scale)
        cur_sx, cur_sy = loc_sx, loc_sy
        if not is_cam:
            _, _, cur_sx, cur_sy = _apply_svg_transform(0.0, 0.0, loc_sx, loc_sy, el.attrib.get("transform", ""))

        moment = el.attrib.get("data-moment", "")
        if moment == "square_trace":
            w = _parse_svg_num(el.attrib.get("width"), 0.0) * cur_sx
            h = _parse_svg_num(el.attrib.get("height"), 0.0) * cur_sy
            if w > moments.SQUARE_TRACE_MAX_W or h > moments.SQUARE_TRACE_MAX_H:
                oversized.append(f"{w:.0f}x{h:.0f}")
        is_outer_moment = bool(moment) and not inside_moment
        if is_outer_moment and el.attrib.get("data-moment-active") == "1":
            active_moments.append(moment)

        next_inside = inside_moment or bool(moment)
        for child in el:
            _walk(child, cur_sx, cur_sy, cur_op, next_inside)

    _walk(root, 1.0, 1.0, 1.0, False)

    competing: list[str] = []
    active_heroes = sorted({m for m in active_moments if m in _HERO_TACTILE_MOMENTS})
    active_periph = sorted({m for m in active_moments if m in _PERIPHERAL_TACTILE_MOMENTS})
    if len(active_heroes) >= 2:
        competing.append(" + ".join(active_heroes))
    elif active_heroes and active_periph:
        competing.append(f"{active_heroes[0]} + {active_periph[0]}")
    clashes: list[str] = []
    if cam_moving and active_moments:
        clashes.append(", ".join(sorted(set(active_moments))))
    return oversized, competing, clashes


def _svg_attention_snapshot(svg_str: str) -> tuple[int, list[str], tuple[str, ...]]:
    """Return `(visible_word_count, redundant_chrome_texts, 6_zone_digests)` for one SVG frame."""
    try:
        root = ET.fromstring(svg_str)
    except ET.ParseError:
        return 0, [], ("", "", "", "", "", "")

    words_n = 0
    chrome: list[str] = []
    zone_items: list[list[str]] = [[] for _ in range(6)]

    def _walk(el: ET.Element, tx: float, ty: float, sx: float, sy: float, op: float) -> None:
        nonlocal words_n
        etag = el.tag.split("}", 1)[-1]
        if etag in ("defs", "clipPath", "mask"):
            return
        cur_op = op * _parse_svg_num(el.attrib.get("opacity"), 1.0)
        if cur_op <= 0.15:
            return
        cur_tx, cur_ty, cur_sx, cur_sy = _apply_svg_transform(tx, ty, sx, sy, el.attrib.get("transform", ""))

        if etag == "text":
            text_op = cur_op * _parse_svg_num(el.attrib.get("fill-opacity"), 1.0)
            if text_op >= 0.30:
                txt = " ".join("".join(el.itertext()).split())
                if txt:
                    words_n += len(txt.split())
                    if _REDUNDANT_CHROME_RE.match(txt) is not None:
                        chrome.append(txt)
                    z = _element_zone(el, etag, cur_tx, cur_ty, cur_sx, cur_sy)
                    if z is not None:
                        zone_items[z[1] * 3 + z[0]].append(
                            f"T|{txt}|{cur_tx:.1f}|{cur_ty:.1f}|{text_op:.2f}|{el.attrib.get('x', '')}|{el.attrib.get('y', '')}|{el.attrib.get('fill', '')}"
                        )
            return

        if etag in ("rect", "circle", "ellipse", "line", "path"):
            z = _element_zone(el, etag, cur_tx, cur_ty, cur_sx, cur_sy)
            if z is not None:
                attrs = "|".join(
                    f"{k}={el.attrib[k]}"
                    for k in ("x", "y", "width", "height", "cx", "cy", "r", "x1", "y1", "x2", "y2", "d", "fill", "stroke")
                    if k in el.attrib
                )
                zone_items[z[1] * 3 + z[0]].append(f"{etag}|{cur_tx:.1f}|{cur_ty:.1f}|{cur_sx:.3f}|{cur_sy:.3f}|{cur_op:.2f}|{attrs}")

        for child in el:
            _walk(child, cur_tx, cur_ty, cur_sx, cur_sy, cur_op)

    _walk(root, 0.0, 0.0, 1.0, 1.0, 1.0)
    digests = tuple(
        hashlib.sha256("\n".join(items).encode("utf-8")).hexdigest()[:12] if items else ""
        for items in zone_items
    )
    return words_n, chrome, digests


def attention_metrics(seens: Sequence[Seen], only: int | None = None, *, step_s: float = 0.5) -> AttentionMetrics:
    """Measure per-frame visible word count, calm-hold vs ambient-motion share, and distant
    multi-zone motion across staged chapters (inspired by `check_attention.py`)."""
    ch_rows: list[ChapterAttentionMetrics] = []
    all_words: list[int] = []
    total_moving = 0
    total_intervals = 0
    total_wide = 0

    for ch_n, s in enumerate(seens, 1):
        if only is not None and ch_n != only:
            continue
        fps = getattr(s.tl, "fps", FPS)
        dur = float(s.tl.seconds)
        max_fi = max(0, round(dur * fps) - 1)
        beat_cuts: list[float] = []
        for sk, ssen in enumerate(s.ch.sentences):
            if sk > 0 and s.ch.sentences[sk - 1].beat != ssen.beat and sk < len(s.tl.sentences):
                beat_cuts.append(float(s.tl.sentences[sk][0]))

        times: list[float] = []
        t_cur = 0.25
        while t_cur < max(0.5, dur - 0.1):
            times.append(round(t_cur, 3))
            t_cur += step_s
        if not times:
            times = [0.0]

        word_counts: list[int] = []
        chrome_seen: list[str] = []
        chrome_set: set[str] = set()
        prev_zones: tuple[str, ...] | None = None
        moving = 0
        wide = 0

        for t_sec in times:
            fi = min(max_fi, max(0, round(t_sec * fps)))
            svg_str = stage.frame(s.tl, s.drawings, fi)
            wc, ch_hits, zones = _svg_attention_snapshot(svg_str)
            word_counts.append(wc)
            for h in ch_hits:
                if h not in chrome_set:
                    chrome_set.add(h)
                    chrome_seen.append(h)
            if prev_zones is not None:
                changed_zones = sum(1 for a, b in zip(prev_zones, zones) if a != b)
                if changed_zones > 0:
                    moving += 1
                    near_beat_cut = any(abs(t_sec - bt) <= 0.65 for bt in beat_cuts)
                    if changed_zones >= 4 and not near_beat_cut:
                        wide += 1
            prev_zones = zones

        n_intervals = max(1, len(times) - 1)
        moving_pct = round(100.0 * moving / n_intervals, 1)
        calm_pct = round(100.0 - moving_pct, 1)
        w_avg = round(sum(word_counts) / max(1, len(word_counts)), 1)
        w_peak = max(word_counts) if word_counts else 0
        ambient = dur >= ATTENTION_MIN_AMBIENT_SECONDS and moving_pct > ATTENTION_MOVING_PCT_MAX

        ch_rows.append({
            "chapter": ch_n,
            "frames_sampled": len(times),
            "words_avg": w_avg,
            "words_peak": w_peak,
            "moving_pct": moving_pct,
            "calm_hold_pct": calm_pct,
            "wide_spread_motion_frames": wide,
            "ambient_drift": ambient,
            "chrome_hits": chrome_seen,
        })
        all_words.extend(word_counts)
        total_moving += moving
        total_intervals += max(0, len(times) - 1)
        total_wide += wide

    overall_moving = round(100.0 * total_moving / max(1, total_intervals), 1)
    return {
        "chapters": ch_rows,
        "words_avg": round(sum(all_words) / max(1, len(all_words)), 1) if all_words else 0.0,
        "words_peak": max(all_words) if all_words else 0,
        "moving_pct": overall_moving,
        "calm_hold_pct": round(100.0 - overall_moving, 1),
        "wide_spread_motion_frames": total_wide,
    }


def attention(seens: Sequence[Seen], only: int | None = None) -> list[FindingDict]:
    """Flag attention-budget violations on modern procedural scenes: excessive on-screen text density,
    redundant eyebrows / `TIME →` chrome, ambient background motion (drifting playheads/pulses), and
    simultaneous distant multi-zone motion."""
    if not seens:
        return []
    out: list[FindingDict] = []
    first = 0
    for ch_n, s in enumerate(seens, 1):
        n_sents = len(s.ch.sentences)
        if (only is not None and ch_n != only) or s.text_min < stage.FLOOR:
            first += n_sents
            continue
        proc_figs = [
            fid
            for fid in dict.fromkeys(f for f in (s.ch.figures or ()) if f)
            if (fig := s.plan.figures.get(fid)) is not None and fig.scene is not None
        ]
        if not proc_figs:
            first += n_sents
            continue
        who = proc_figs[0]
        m = attention_metrics([s]).get("chapters", [])
        if m:
            row = m[0]
            t0 = round(s.start + (s.tl.sentences[0][0] if s.tl.sentences else 0.0), 2)
            for hit in row["chrome_hits"]:
                out.append({
                    "sentence": first + 1,
                    "seconds": t0,
                    "chapter": ch_n,
                    "rule": "attention",
                    "who": who,
                    "says": f"figure {who}: redundant chrome {hit!r} steals attention without teaching",
                    "fix": "delete redundant eyebrows (ACT I/II/III), corner chrome, and TIME -> labels; keep only terse domain anchors",
                })
            if row["words_avg"] > ATTENTION_WORDS_AVG_MAX or row["words_peak"] > ATTENTION_WORDS_PEAK_MAX:
                out.append({
                    "sentence": first + 1,
                    "seconds": t0,
                    "chapter": ch_n,
                    "rule": "attention",
                    "who": who,
                    "says": (
                        f"figure {who}: high on-screen text density (avg {row['words_avg']:.1f}, "
                        f"peak {row['words_peak']} words; budget <= {ATTENTION_WORDS_AVG_MAX:.0f} avg / {ATTENTION_WORDS_PEAK_MAX} peak)"
                    ),
                    "fix": "subtract duplicate narration prose and chrome; keep only terse domain names, values, and minimal SQL/symbol anchors",
                })
            if row["ambient_drift"]:
                out.append({
                    "sentence": first + 1,
                    "seconds": t0,
                    "chapter": ch_n,
                    "rule": "attention",
                    "who": who,
                    "says": (
                        f"figure {who}: ambient/background motion on {row['moving_pct']:.1f}% of intervals "
                        f"(calm holds only {row['calm_hold_pct']:.1f}%)"
                    ),
                    "fix": "remove drifting playheads, progress hairlines, and ambient pulses; calm dead-still holds make the single purposeful move pop",
                })
            if row["wide_spread_motion_frames"] >= ATTENTION_WIDE_MOTION_MAX:
                out.append({
                    "sentence": first + 1,
                    "seconds": t0,
                    "chapter": ch_n,
                    "rule": "attention",
                    "who": who,
                    "says": (
                        f"figure {who}: simultaneous distant multi-zone motion on "
                        f"{row['wide_spread_motion_frames']} mid-beat intervals"
                    ),
                    "fix": "spotlight one referent at a time at 1.0 luminance while inactive context holds dead still at 0.16–0.20 opacity",
                })
        # Audit tactile micro-interaction restraint (`TASTE 5.20`): compact-only `square_trace`
        # and One-Move-Per-Beat (no simultaneous hero + peripheral morph/trace on the same frame).
        fps = getattr(s.tl, "fps", FPS)
        dur = float(s.tl.seconds)
        max_fi = max(0, round(dur * fps) - 1)
        probe_times: set[float] = set()
        t_cur = 0.25
        while t_cur < max(0.5, dur - 0.05):
            probe_times.add(round(t_cur, 3))
            t_cur += 0.30
        from .pictures import figure as pic_figure
        if isinstance(s.tl, pic_figure.Timeline):
            cues_by_fig = dict(s.tl.scene_cues)
            for fid in proc_figs:
                cue_map = dict(cues_by_fig.get(fid, ()))
                for ct in cue_map.values():
                    for off in (0.18, 0.34, 0.50):
                        pt = round(ct + off, 3)
                        if 0.0 <= pt <= dur:
                            probe_times.add(pt)
        oversized_seen: list[str] = []
        competing_seen: list[tuple[float, str]] = []
        clashes_seen: list[tuple[float, str]] = []
        for pt in sorted(probe_times):
            fi = min(max_fi, max(0, round(pt * fps)))
            svg_str = stage.frame(s.tl, s.drawings, fi)
            over_hits, comp_hits, clash_hits = _svg_tactile_audit(svg_str)
            for oh in over_hits:
                if oh not in oversized_seen:
                    oversized_seen.append(oh)
            for ch_hit in comp_hits:
                if not any(prev == ch_hit for _, prev in competing_seen):
                    competing_seen.append((round(s.start + pt, 2), ch_hit))
            for cl_hit in clash_hits:
                if not any(prev == cl_hit for _, prev in clashes_seen):
                    clashes_seen.append((round(s.start + pt, 2), cl_hit))
        t0 = round(s.start + (s.tl.sentences[0][0] if s.tl.sentences else 0.0), 2)
        for dim_str in oversized_seen:
            out.append({
                "sentence": first + 1,
                "seconds": t0,
                "chapter": ch_n,
                "rule": "attention",
                "who": who,
                "says": (
                    f"figure {who}: oversized square_trace ({dim_str} px; compact ceiling "
                    f"<= {moments.SQUARE_TRACE_MAX_W:.0f}x{moments.SQUARE_TRACE_MAX_H:.0f} px)"
                ),
                "fix": "restrict square_trace to compact focal chips or status badges, never full-width cards or large panels",
            })
        for ct_sec, pair in competing_seen:
            out.append({
                "sentence": first + 1,
                "seconds": ct_sec,
                "chapter": ch_n,
                "rule": "attention",
                "who": who,
                "says": f"figure {who}: simultaneous competing tactile moments ({pair}) break One-Move-Per-Beat restraint",
                "fix": "fire at most one hero tactile micro-interaction per spoken beat; let secondary badges settle quietly without a simultaneous pill morph or trace",
            })
        for ct_sec, active_desc in clashes_seen:
            out.append({
                "sentence": first + 1,
                "seconds": ct_sec,
                "chapter": ch_n,
                "rule": "attention",
                "who": who,
                "says": (
                    f"figure {who}: change-blindness violation — camera moving while tactile moment(s) "
                    f"active ({active_desc})"
                ),
                "fix": "settle the camera dead-still before firing tactile moments, and schedule camera moves strictly in quiet gaps between tactile beats",
            })
        first += n_sents
    return out


REFERENT_CHECK_OFFSET = 0.15  # s after spoken noun onset
REFERENT_MIN_LIT_OPACITY = 0.80
REFERENT_MAX_PEER_OPACITY = 0.30
REFERENT_DUAL_WINDOW = 1.20
REFERENT_LAG_PROBE_MAX = 1.80

_DEFAULT_ENTITY_RE = re.compile(
    r"^(?:worker [ab]|alice|bob|transaction \d+|tx \d+|account [12]|order \d+|"
    r"postgres|postgresql|mysql|innodb|mysql innodb|oracle|sql server|ibm db2|db2|"
    r"wal|write-ahead log|buffer pool|page cache|os page cache|table file|primary|replica|"
    r"outbox|outbox relay|web app|phone|audit job)$"
)
_ENTITY_CANON_MAP: dict[str, str] = {
    "postgres": "postgresql",
    "write-ahead log": "wal",
    "page cache": "os page cache",
    "db2": "ibm db2",
}


def _canonical_entity(phrase: str) -> str:
    p = phrase.lower().strip()
    p = re.sub(r"\btx\s+", "transaction ", p)
    p = re.sub(r"\bt(\d+)\b", r"transaction \1", p)
    p = re.sub(r"[^a-z0-9\s-]", " ", p)
    p = " ".join(p.split())
    return _ENTITY_CANON_MAP.get(p, p)


def _extract_svg_text_opacities(svg_str: str) -> list[tuple[str, float]]:
    """Return `(text, effective_inherited_opacity)` for every `<text>` node in `svg_str`."""
    try:
        root = ET.fromstring(svg_str)
    except ET.ParseError:
        return []
    out: list[tuple[str, float]] = []

    def _walk(el: ET.Element, op: float) -> None:
        etag = el.tag.split("}", 1)[-1]
        if etag in ("defs", "clipPath", "mask"):
            return
        cur = op * _parse_svg_num(el.attrib.get("opacity"), 1.0)
        if etag == "text":
            fo = _parse_svg_num(el.attrib.get("fill-opacity"), 1.0)
            txt = " ".join("".join(el.itertext()).split())
            if txt:
                out.append((txt, cur * fo))
            return
        for child in el:
            _walk(child, cur)

    _walk(root, 1.0)
    return out


def _label_matches_aliases(aliases: Sequence[str], label: str) -> bool:
    cl = _canonical_entity(label)
    for alias in aliases:
        cp = _canonical_entity(alias)
        if not cp:
            continue
        if cp == cl:
            return True
        if re.search(r"\b" + re.escape(cp) + r"\b", cl) is not None:
            return True
        if cp == "postgresql" and "postgres" in cl:
            return True
        if cp == "innodb" and "innodb" in cl:
            return True
    return False


def _discover_default_entities(s: Seen) -> dict[str, tuple[str, ...]]:
    """Discover recognizable domain entity phrases from chapter sentences when `ENTITIES` is omitted."""
    found: dict[str, set[str]] = {}
    for sen in s.ch.sentences:
        toks = [words.normalize_token(w) for w in story.split_words(sen.text)]
        i = 0
        while i < len(toks):
            matched = False
            for n in (3, 2, 1):
                if i + n <= len(toks):
                    phrase = " ".join(toks[i:i + n])
                    if _DEFAULT_ENTITY_RE.match(phrase) is not None:
                        cid = _canonical_entity(phrase)
                        found.setdefault(cid, set()).add(phrase)
                        if cid.startswith("transaction "):
                            found[cid].add("tx " + cid.split(" ", 1)[1])
                        i += n
                        matched = True
                        break
            if not matched:
                i += 1
    return {k: tuple(sorted(v)) for k, v in sorted(found.items())}


def referent_sync(
    seens: Sequence[Seen],
    only: int | None = None,
    *,
    entities: Mapping[str, Sequence[str]] | None = None,
    exceptions: Sequence[object] = (),
) -> list[FindingDict]:
    """Deterministic anti-Goodhart referent-sync check (`TASTE 2.7`):

    For every spoken mention of an on-screen registered (or recognized) entity, evaluates effective
    inherited SVG opacity at `t_noun + 0.15 s` and fails if:
    1. The named entity has opacity `< 0.80` (probing ahead up to `+1.80 s` to report exact ms lag or `missed`).
    2. Competing peer entities on screen stay un-dimmed (`> 0.30`) outside explicit multi-entity
       clauses (`both`, `all`, `together`, `compare`, etc.) or co-mentioned dual-entity clauses (`<= 1.20 s`).

    Only typed, audited exceptions (`contrast`, `negation`, `offscreen_setup`) with non-empty notes are honored.
    """
    from . import scene as scene_mod

    if not seens:
        return []

    extra_exc: list[scene_mod.ReferentException] = []
    for item in exceptions:
        if not isinstance(item, scene_mod.ReferentException):
            raise TypeError(f"exceptions entries must be scene.ReferentException, got {type(item).__name__}")
        if item.reason not in scene_mod.REFERENT_EXCEPTION_REASONS or not item.note.strip():
            raise ValueError(f"invalid audited referent exception: {item!r}")
        extra_exc.append(item)

    out: list[FindingDict] = []
    first = 0
    for ch_n, s in enumerate(seens, 1):
        n_sents = len(s.ch.sentences)
        if (only is not None and ch_n != only) or s.text_min < stage.FLOOR or s.spoken is None or not s.spoken:
            first += n_sents
            continue
        proc_figs = [
            (fid, fig.scene)
            for fid in dict.fromkeys(f for f in (s.ch.figures or ()) if f)
            if (fig := s.plan.figures.get(fid)) is not None and fig.scene is not None
        ]
        if not proc_figs:
            first += n_sents
            continue

        who, sc = proc_figs[0]
        if entities is not None:
            ent_map: dict[str, tuple[str, ...]] = {
                eid: tuple(dict.fromkeys([eid, *als])) for eid, als in entities.items()
            }
        elif sc.entities:
            ent_map = {
                eid: tuple(dict.fromkeys([eid, *als])) for eid, als in sc.entities
            }
        else:
            ent_map = _discover_default_entities(s)

        if not ent_map:
            first += n_sents
            continue

        exc_keys: set[tuple[str, int]] = {
            (ex.entity_id, ex.sentence) for ex in (*sc.referent_exceptions, *extra_exc)
        }

        sent_entries: list[tuple[Sequence[str], words.Spoken, float]] = []
        for k, sen in enumerate(s.ch.sentences):
            if k >= len(s.tl.sentences) or k >= len(s.spoken):
                break
            sent_entries.append((story.split_words(sen.text), s.spoken[k], float(s.tl.sentences[k][0])))

        track = words.extract_entity_mentions(sent_entries, ent_map)
        fps = getattr(s.tl, "fps", FPS)
        dur = float(s.tl.seconds)
        max_fi = max(0, round(dur * fps) - 1)

        def _frame_ops(t_sec: float) -> list[tuple[str, float]]:
            fi = min(max_fi, max(0, round(t_sec * fps)))
            return _extract_svg_text_opacities(stage.frame(s.tl, s.drawings, fi))

        for m in track.intervals:
            sent_num_ch = m.sentence_idx + 1
            if (m.entity_id, sent_num_ch) in exc_keys:
                continue
            t_check = min(max(0.0, dur - 0.05), m.start + REFERENT_CHECK_OFFSET)
            items_now = _frame_ops(t_check)
            my_aliases = ent_map[m.entity_id]
            matched_ops = [op for txt, op in items_now if _label_matches_aliases(my_aliases, txt)]
            if not matched_ops:
                continue
            best_op = max(matched_ops)
            if best_op < REFERENT_MIN_LIT_OPACITY:
                lag_ms: int | None = None
                step_dt = 0.20
                while step_dt <= REFERENT_LAG_PROBE_MAX + 1e-6:
                    if m.start + step_dt >= dur:
                        break
                    later_ops = [
                        op for txt, op in _frame_ops(m.start + step_dt)
                        if _label_matches_aliases(my_aliases, txt)
                    ]
                    if later_ops and max(later_ops) >= REFERENT_MIN_LIT_OPACITY:
                        lag_ms = round(step_dt * 1000)
                        break
                    step_dt += 0.05
                detail = f"+{lag_ms} ms lag" if lag_ms is not None else "missed"
                out.append({
                    "sentence": first + sent_num_ch,
                    "seconds": round(s.start + m.start, 2),
                    "chapter": ch_n,
                    "rule": "referent_sync",
                    "who": who,
                    "says": (
                        f"figure {who}: spoken entity {m.phrase!r} ({m.entity_id}) is dimmed at +150 ms "
                        f"(op={best_op:.2f}, {detail})"
                    ),
                    "fix": "decouple actor spotlight from verb cues using `ui.mention_spotlight(t, track, entity_id)` (80 ms pre-lap on noun onset)",
                })
                continue

            # Anti-Goodhart invariant: outside explicit multi-entity or co-mentioned dual clauses,
            # competing peer entities rendered on screen must dim cleanly (<= 0.30).
            if not m.multi_entity_clause:
                co_mentioned = {
                    other.entity_id
                    for other in track.intervals
                    if other.sentence_idx == m.sentence_idx
                    and abs(other.start - m.start) <= REFERENT_DUAL_WINDOW
                }
                bright_peers: dict[str, float] = {}
                for peer_id, peer_aliases in ent_map.items():
                    if peer_id == m.entity_id or peer_id in co_mentioned:
                        continue
                    pops = [op for txt, op in items_now if _label_matches_aliases(peer_aliases, txt)]
                    if pops:
                        max_p = max(pops)
                        if max_p > REFERENT_MAX_PEER_OPACITY:
                            bright_peers[peer_id] = max_p
                if bright_peers:
                    peers_s = ", ".join(f"{pid}={op:.2f}" for pid, op in sorted(bright_peers.items()))
                    out.append({
                        "sentence": first + sent_num_ch,
                        "seconds": round(s.start + m.start, 2),
                        "chapter": ch_n,
                        "rule": "referent_sync",
                        "who": who,
                        "says": (
                            f"figure {who}: competing peer(s) stayed un-dimmed (> {REFERENT_MAX_PEER_OPACITY:.2f}) "
                            f"while {m.phrase!r} ({m.entity_id}) was spoken ({peers_s})"
                        ),
                        "fix": "dim inactive peer entities to 0.16–0.20 (`ui.DIM_GROUND`) during single-entity mentions so referent sync cannot be gamed",
                    })
        first += n_sents
    return out


def findings(seens: list[Seen], only: int | None = None) -> list[FindingDict]:
    """`lint` on chapters already staged."""
    out: list[FindingDict] = []
    first = 0
    for n, s in enumerate(seens, 1):
        if only is None or n == only:
            for f in check(s):
                out.append({
                    "sentence": first + f.sentence + 1,
                    "seconds": round(s.start + f.t, 2),
                    "chapter": n,
                    "rule": f.rule,
                    "who": f.who,
                    "says": f.says,
                    "fix": f.fix,
                })
        first += len(s.ch.sentences)
    out += early_quiet(seens, only)
    out += figure_craft(seens, only)
    out += attention(seens, only)
    out += referent_sync(seens, only)
    # A ring lit too briefly, or a change finished only in the next sentence, is one fault, said once.
    read = {f["sentence"] for f in out if f["rule"] in ("read", "overrun")}
    out += [f for f in measured(seens) if (only is None or f["chapter"] == only) and not (f["rule"] == "late" and f["sentence"] in read)]
    return sorted(out, key=lambda f: (f["sentence"], f["seconds"], f["rule"]))


def measured(seens: list[Seen]) -> list[FindingDict]:
    """What the frozen test's measured checks would object to (film/checked.py), over the whole film."""
    if not any(s.ch.sentences for s in seens):
        return []
    from . import checked
    ends = [s.start + s.tl.seconds for s in seens]
    return [{"sentence": k + 1, "seconds": round(t, 2), "chapter": next(c for c, e in enumerate(ends, 1) if t < e or c == len(ends)),
             "rule": rule, "who": who, "says": says, "fix": fix} for k, t, rule, who, says, fix in checked.film(seens)]


def trial_findings(
    seens: list[Seen],
    only: int | None = None,
    rules: frozenset[str] | None = None,
) -> list[FindingDict]:
    """Trial word-picture agreement findings (`film/sync.py`), numbered film-wide like `findings`."""
    from . import sync
    return sync.findings(seens, only, rules)


def line(f: Mapping[str, object]) -> str:
    sec = f["seconds"]
    sec_s = f"{sec:.1f}" if isinstance(sec, (int, float)) else str(sec)
    return f"sentence {f['sentence']} ({sec_s} s): {f['says']}" + (f"; {f['fix']}" if f["fix"] else "")


def only_line(f: Mapping[str, object]) -> str:
    """One finding per line as `<id> ch<N> s<N> <start>s: <message>` (for `--only` and sync output)."""
    sec = f["seconds"]
    sec_s = f"{sec:.1f}" if isinstance(sec, (int, float)) else str(sec)
    fix = f["fix"]
    tail = f"; {fix}" if isinstance(fix, str) and fix else ""
    return f"{f['rule']} ch{f['chapter']} s{f['sentence']} {sec_s}s: {f['says']}{tail}"


def main(
    root: Path,
    only: int | None,
    as_json: bool,
    only_rules: str | None = None,
    texts: bool = False,
) -> int:
    """0 with no refusal/hard findings, 1 with hard or refusal-class findings, 2 when the folder cannot
    be staged or `--only` names an unknown rule.

    Lint-only word-picture findings (`(lint only)` in the message) are printed without a `trial:`
    prefix and never change the exit status. With `texts=True` (`--texts`), prints every text visibly
    on screen during each sentence and exits 0.
    """
    from . import score, sync

    if texts:
        try:
            seens = seen(root, only)
            rows = sync.sentence_texts(seens, only)
        except SystemExit as e:
            print(e.code if isinstance(e.code, str) else f"film: {root} cannot be staged", file=sys.stderr)
            return 2
        except Exception as e:
            print(f"film: {root} cannot be staged: {e}", file=sys.stderr)
            return 2
        if as_json:
            print(json.dumps(rows, indent=1))
        else:
            for row in rows:
                sec_s = f"{row['seconds']:.1f}"
                entries = row["sources"]
                shown = ", ".join(f"{e['text']!r} ({e['source']})" for e in entries) if entries else "(none)"
                print(f"ch{row['chapter']} s{row['sentence']} {sec_s}s: {row['text']!r} -> [{shown}]")
        return 0

    want: frozenset[str] | None = None
    if only_rules is not None:
        raw_ids = [r.strip() for r in only_rules.split(",") if r.strip()]
        valid = set(score.RULES) | sync.SYNC_IDS
        bad = sorted(set(raw_ids) - valid)
        if not raw_ids or bad:
            detail = ", ".join(bad) if bad else "(empty)"
            print(f"film: unknown lint rule(s) in --only: {detail} (valid: {', '.join(sorted(valid))})", file=sys.stderr)
            return 2
        want = frozenset(raw_ids)

    try:
        seens = seen(root, only)
        ref_found = refused_findings(root, seens, only)
        if want is None:
            found = sorted(findings(seens, only) + ref_found, key=lambda f: (f["sentence"], f["seconds"], f["rule"]))
            sync_items = sync.check_film(seens, chapter=only)
        else:
            hard_want = want - sync.SYNC_IDS
            sync_want = want & sync.SYNC_IDS
            found = [f for f in findings(seens, only) if f["rule"] in hard_want] if hard_want else []
            found.extend(f for f in ref_found if f["rule"] in want)
            sync_items = sync.check_film(seens, chapter=only, rules=sync_want) if sync_want else []
    except SystemExit as e:
        print(e.code if isinstance(e.code, str) else f"film: {root} cannot be staged", file=sys.stderr)
        return 2
    except Exception as e:  # a text that stages to an error (two members overlapping, a voice that will not start)
        print(f"film: {root} cannot be staged: {e}", file=sys.stderr)
        return 2

    sync_dicts = [f.as_dict() for f in sync_items]
    hard_sync = [f.as_dict() for f in sync_items if not f.lint_only]

    if want is not None:
        merged = sorted(found + sync_dicts, key=lambda f: (f["chapter"], f["sentence"], f["seconds"], f["rule"]))
        if as_json:
            print(json.dumps(merged, indent=1))
        else:
            for f in merged:
                print(only_line(f))
        return 1 if (found or hard_sync) else 0

    if as_json:
        json_out = sorted(found + hard_sync, key=lambda f: (f["sentence"], f["seconds"], f["rule"]))
        print(json.dumps(json_out, indent=1))
    else:
        for f in found:
            print(line(f))
        for f in sync_dicts:
            print(only_line(f))
    return 1 if (found or hard_sync) else 0
