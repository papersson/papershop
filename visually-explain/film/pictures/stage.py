"""The stage: who is on screen, where, in which pose, at every moment of a chapter.

This is where the standards live as defaults (DESIGN.md, "What the stage decides"). `stage` turns a
chapter and its spoken sentences into a timeline of tracks; `frame` draws one moment of it as SVG.
Read top to bottom: the numbers, time, who, where, motion, the moment, the frame.
"""
from __future__ import annotations

import bisect
import dataclasses
import functools
import math
import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import assert_never
from xml.sax.saxutils import escape

from .. import cast, direction, screens, story, words

FPS = 30
WIDTH, HEIGHT = 1920, 1080

# The numbers. Seconds, and pixels of the 1920x1080 frame.
LEAD_IN = 0.6       # quiet before the first word: the seam needs 0.05 s, the first picture a moment to arrive
GAP = 0.55          # between sentences of a beat: a natural sentence pause, all of it ours, since the voice
                    # comes trimmed of its own silence
REST = 1.6          # stillness after a beat: segmenting studies paused 2 s; old Studio settled 1.5-3 s
BREATH = 0.45       # after a beat's exits, before the next voice: the stage is clear before new words
HOLD = 2.0          # the last picture, held still: a consequence needs about a second to be seen
ENTER = 0.45        # an entrance, done as its change begins: old Studio's onsets took 0.3-0.6 s
EXIT = 0.45         # an exit: as calm as an entrance
RISE = 14           # an entrance rises this far into place: arrival without a whoosh
MOVE = 0.9          # a journey: old Studio's travels took 0.7-1.2 s
CAMERA = 1.1        # a camera move: slower than a member's journey, so the eye is carried, not pulled
LAND = 0.3          # the camera sets off this long after the change it frames has landed: one motion at a time
CLOSE = 1.8         # the closest the camera comes: a part held large, the stage around it still sensed
NEAR = 1.3          # a close shot brings its subject at least this much closer, or it is motion for nothing
SETTLE = 0.15       # after an arrival, the stage is framed again only if what is left would grow this much
MOVE_MIN = 0.5      # a journey squeezed by an early word still reads as carried, not thrown
LEAD = 0.35         # a move may set off this long before its sentence, inside the gap (< GAP)
ARC = 0.12          # a move bows upward by this fraction of its length: carried, not slid
POSE = 0.5          # a pose change, starting on its word
FADE = 0.35         # a value, a point, a mark or a line number comes and goes over this
LINK = 0.6          # a line grows from one member to the other, starting on its word
FOCUS = 0.35        # light and quiet change over this, ending as the sentence's first change begins
POINTED = 0.42      # the rest of a member while one of its parts is pointed at: "a little quiet"
STRONG_TEXT = 0.17  # `strong` (a film's E line): held-back words (code lines, labels, numbers, values) at a sixth. The
                    # owner said OK to a list's text rows at about 15 % and no to 35; at 390 px wide a sixth still shows a
                    # line of code is there and where its words run, and no word of it pulls the eye from the lit one
STRONG_FILL = 0.33  # a window on a dark ground under `strong`: its body veiled to a third, its pointed field on its own
                    # body (he picked that). Drawings are not held back by `strong` at all: in every pair of a drawing he
                    # picked the stage's own way (its quiet and its close ring), so a hard fade is for words only; a
                    # figure, a drawing with its words in it, is drawn under every way as without
UNDERLINE = 0.35    # `underline`: the line under a pointed text draws itself left to right over this, as the point fades in
TYPE_PACE = 0.12    # most seconds per character: a person typing code, about 8 characters a second
TYPE_JITTER = 0.35  # each interval varies by up to this fraction, drawn from the look's seed
TYPE_PAUSE = 2.2    # after punctuation and at a line's end a typist stops this many times longer
TYPE_SPACE = 0.6    # a space is quicker than a character, and silent: it changes no pixel
TYPE_SLACK = 0.15   # typing finishes this long before its sentence ends
SAFE = (0.88, 0.84)  # share of the frame's width and height an arrangement fills: large on a phone, clear of edges
FILL = (0.7, 0.5)   # a group reaches this share of the frame on its longer side, and with a wide member (which
                    # can go under or beside the rest) this on the other: margins are room to breathe, not paper
                    # round a small drawing
GUTTER = 0.22       # between members, in units of a small member's size
REL = {"small": 1.0, "medium": 1.4, "wide": 3.6, "screen": 5.0}  # longest side (a wide member's width), relative: size is
                    # importance; a screen is read, so it takes most of the row
SCREEN_CLOSE = 2.6  # the closest the camera comes to a screen: its type at about 50 px, a field and its neighbours in view
SCREEN_CONTEXT = (90, 120)  # screen units kept around a pointed part, across and down: the field with the ones beside it
SCREEN_RING = 3.0   # px before the camera's zoom: the least line (LINE_MIN), about 7 px seen close
PATCH = 10          # window units round a field pointed at on a dark ground under `strong`: the room a window gives a
                    # row round its words (screens' rows sit 6 out), so the lit body does not start at the first letter
READ = 0.5          # s a field a sentence points at is lit in view, at the least: long enough to find it
SCREEN_TYPE = 18    # px of a screen's body type, at the least, while a sentence is about it: a laptop shows the film
                    # near its own size, where 18 px reads comfortably; a phone reads a field in the close shot
SCREEN_SCALE = SCREEN_TYPE / screens.FONT  # px a screen's unit is shown at, at the least, while it is read
TYPE_FIELD = 0.6    # s a value takes to be typed into a screen's field
VALUE_ROOM = 0.28   # kept under each row member for its value, relative like REL
DOCK_FILL = 0.85    # a member arriving in a part takes this share of the part's size
MEMBER_MIN = 260    # px on its longer side, a member at its own place: about a quarter of the frame's height, so a phone
                    # shows it at 87 px, larger than an app icon. When the frame cannot hold everyone at this and
                    # their words' sizes, whoever the sentences do not name steps out: fewer things, not smaller
DOCK_MIN = 180      # px, and never less: a phone shows it at about 60 px, an app icon's size, so a drop in a pipe is seen
SEAT_GAP = 0.1      # between members resting in one part, side by side in order of arrival: a share of their size
LINE = 2.0          # the film's one line width on screen, in pixels per unit of the look's stroke
LINE_MIN = 3.0      # px, and never less, a thin line too: a phone shows a third of it, one pixel, the least that survives
VALUE_FONT = 40     # a value in Geist Mono, as a pill: above TEXT_MIN, so a number said is the first thing read
TEXT_MIN = 34       # px of font size at 1080p, the least any words are shown at: a phone shows the frame at about a
                    # third, 11 px, the smallest type a phone's own interface sets (cap height about 24 px here)
NUMBER_FONT = 40    # a numbered part's digit, under the member: read on a phone
CODE_LINE = 1.55    # line height in ems: code read while it is spoken needs air
CODE_PAD = 1.2      # the panel's margin, in ems: the panel keeps its shape at any size, so it can glide and grow
CODE_GUTTER = 3.0   # the line numbers' column, in ems
CODE_SHARE = 0.5    # of the width, at most, a code panel takes beside drawings: the other half is theirs; alone it
                    # fills the frame. Its type is never under TEXT_MIN
CODE_SEEN = 3.0     # a token's colour against the panel, at the least (WCAG large text, which code at 34 px is);
                    # a look whose second accent is a pale body colour sets its numbers in ink
MONO = 0.6          # Geist Mono's advance, in ems
MARK = 0.24         # opacity of a marked line's band
VEIL_QUIET, VEIL_POINTED = cast.VEIL_QUIET, cast.VEIL_POINTED  # a window set back on a dark ground (cast, beside its ring)
RING = 6            # the line around a pointed part, in pixels; it sits this far again outside the part
CUT = 14            # px of ground around a flat member resting in another: the gap of a paper cut-out
LINK_WIDTH, LINK_CLEAR = 6, 22  # a link's line, and how far short of each member's box it stops


type Box = tuple[float, float, float, float]
type PosePoint = tuple[float, float, float]  # centre x, centre y, width
type View = tuple[float, float, float]  # centre x, centre y, zoom
type Aim = View | tuple[View, View]  # single view, or two halves of a split
type Rest = tuple[float, float, float, tuple[float, str]]  # (landed, begun, started, (when, what))
type Mark = tuple[float, int] | tuple[float, int, float]
type Standing = tuple[str, float, float, Box, Box | None, Box | None]


@dataclass(frozen=True)
class Timeline:
    """A chapter with every time filled in. `frame(i)` is a pure function of this and nothing else."""
    seconds: float
    sentences: tuple[tuple[float, float], ...]  # when each sentence's speech starts and ends
    keys: tuple[float, ...]  # when each typed character appears and is heard
    look: cast.Look
    tracks: tuple[Actor, ...]  # Actor per member on stage, code block or link
    camera: tuple[tuple[float, Aim], ...] = ()  # (from, (centre x, centre y, zoom) or two, a half each): where it heads; none: the whole stage
    # per sentence (landed, begun, started, (when, what)): when all its own changes have landed, when it first changes
    # anything, when the last of its own changes sets off, and which change the text wrote lands last; for stills and
    # lint, and nothing a frame is drawn from (so not in its repr)
    rests: tuple[Rest, ...] = dataclasses.field(default=(), repr=False)

    def stopped(self, stop: float, b: float, i: int) -> Timeline:
        """As if the film stopped at `stop`, for a still at frame i (`still`); a timeline that shows more stops
        that too."""
        return _stopped(self, stop, b, i)


@dataclass(frozen=True)
class Move:
    t0: float
    t1: float
    a: PosePoint  # centre x, centre y, width
    b: PosePoint
    dock: str = ""  # "table.slot2" while resting in a part after this move; "" at home
    dock_to: direction.Target | None = dataclasses.field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class Actor:
    id: str  # "tag:guy", a code block's id, or "a--b" for a link
    member: str  # the drawing or code block it shows
    kind: str  # "drawing", "code" or "link"
    home: Box  # x, y, w, h on screen
    enter: float  # fades in from here, for ENTER
    leave: float  # gone at this time, faded out over the EXIT before it
    moves: tuple[Move, ...] = ()
    poses: tuple[tuple[float, str, str], ...] = ()  # (starts, from, to)
    values: tuple[tuple[float, float, str], ...] = ()  # (starts, ends, text)
    points: tuple[tuple[float, float, str, str], ...] = ()  # (starts, ends, part, value)
    light: tuple[tuple[float, float], ...] = ()  # (reached at, level); starts lit
    typed: tuple[tuple[int, ...], ...] = ()  # code: per line, the frame each character first shows on
    marks: tuple[Mark, ...] = ()  # code: (starts, line index[, ends])
    ends: tuple[str, str] | tuple[()] = ()  # link: from, to
    lines: tuple[str, ...] = ()  # code: its text
    fills: tuple[tuple[float, str, str], ...] = ()  # screen: (starts, part, value) typed into a field, kept there
    away: tuple[tuple[float, float], ...] = ()  # (from, until): stepped out while the stage is too crowded for it
    name: str | None = dataclasses.field(default=None, repr=False, compare=False)  # instance name ("guy" for "tag:guy")


@dataclass
class _Track:
    moves: list[Move] = dataclasses.field(default_factory=list)
    poses: list[tuple[float, str, str]] = dataclasses.field(default_factory=list)
    values: list[tuple[float, float, str]] = dataclasses.field(default_factory=list)
    points: list[tuple[float, float, str, str]] = dataclasses.field(default_factory=list)
    typed: tuple[tuple[int, ...], ...] | None = None
    marks: list[Mark] = dataclasses.field(default_factory=list)
    fills: list[tuple[float, str, str]] = dataclasses.field(default_factory=list)


def _thin(value: str) -> str:
    """A number and its unit (a symbol, or up to three letters: °C, %, bar, ms) are one thing: a thin
    space between them, as a full mono space reads as two. "2 keys" is a count and keeps its space."""
    return re.sub(r"(?<=\d) (?=(?:[^\w\s]\w{0,2}|[A-Za-zµ]{1,3})(?!\w))", "\u2009", value or "")


EPS = 1e-9  # float-noise guard at exact frame boundaries (1e-9 s << 1 audio sample = 4.2e-5 s)


def ease(u: float) -> float:
    """Smootherstep: no speed and no acceleration at either end, so nothing jolts or bounces."""
    if u <= EPS:
        return 0.0
    if u >= 1.0 - EPS:
        return 1.0
    return u * u * u * (u * (6 * u - 15) + 10)


def _window(t: float, t0: float, t1: float) -> float:
    """1 between t0 and t1, easing in and out over FADE at each end."""
    return ease((t - t0) / FADE) * ease((t1 - t) / FADE)


# Time ---------------------------------------------------------------------------------------------

def _snap(t: float) -> float:
    """Snap a time to the nearest whole frame boundary (multiple of 1/FPS), rounding halves up
    so snapping is strictly translation-invariant across whole-frame shifts."""
    return math.floor(t * FPS + 0.5 + EPS) / FPS


def _times(chapter: story.Chapter, spoken: list[words.Spoken]) -> tuple[list[tuple[float, float]], dict[int, float], float]:
    """Each sentence's speech (start, end), when each beat's stage is cleared, and the chapter's length.
    Every sentence starts on a whole frame (rounded to the nearest frame; the gap prevents overlap)."""
    from . import frames  # frames imports this module; ALIGN is its business
    spans: list[tuple[float, float]] = []
    beat_out: dict[int, float] = {}
    t, ss = LEAD_IN, chapter.sentences
    for k, (s, sp) in enumerate(zip(ss, spoken)):
        t = _snap(t)
        assert not spans or t >= spans[-1][1], f"sentence {k} start {t} overlaps previous end {spans[-1][1]}"
        spans.append((t, t + sp.seconds))
        same = k + 1 < len(ss) and ss[k + 1].beat == s.beat
        t_next = spans[-1][1] + (GAP if same else REST + EXIT + BREATH)
        if not same:  # a beat's members are gone when its rest is over
            if k + 1 < len(ss):
                t_next = _snap(t_next)
                beat_out[s.beat] = t_next - BREATH
            else:
                beat_out[s.beat] = math.inf
        t = t_next
    n = math.ceil((spans[-1][1] + HOLD) * FPS / frames.ALIGN) * frames.ALIGN  # the held end grows to fill the seam
    return spans, beat_out, n / FPS


# Who ----------------------------------------------------------------------------------------------

def _named_instances(c: direction.Direction) -> list[direction.InstanceName]:
    """The stage instances a direction names: its subject, where it goes, what it links to."""
    match c:
        case (
            direction.Pose(who=who)
            | direction.Light(who=who)
            | direction.Exit(who=who)
            | direction.Type(who=who)
            | direction.Mark(who=who)
        ):
            return [who]
        case direction.Move(who=who, to=to):
            match to:
                case direction.Home():
                    return [who]
                case direction.Target(host=host):
                    return [who, host]
                case _ as never:
                    assert_never(never)
        case direction.Link(who=who, other=other):
            return [who, other]
        case (
            direction.Hold()
            | direction.Show()
            | direction.Hide()
            | direction.Dim()
            | direction.LightInDiagram()
            | direction.Draw()
            | direction.MoveInDiagram()
            | direction.Tint()
            | direction.Write()
        ):
            return []
        case _ as never:
            assert_never(never)


def _named(c: direction.Direction) -> list[str]:
    """The actors a direction names: its subject, where it goes, what it links to."""
    return [str(inst) for inst in _named_instances(c)]


def _beats(chapter: story.Chapter) -> tuple[list[str], dict[str, set[int]]]:
    """Actors in order of first naming, and the beats that name each. A member resting in another is
    named whenever its host is, and the host whenever it is: they leave together."""
    order: list[str] = []
    beats: dict[str, set[int]] = {}
    dock: dict[str, str] = {}
    for s in chapter.sentences:
        for c in s.changes:
            for a in _named(c):
                order += [] if a in beats else [a]
                beats.setdefault(a, set()).add(s.beat)
            match c:
                case direction.Move(who=who, to=to):
                    match to:
                        case direction.Home():
                            dock[str(who)] = ""
                        case direction.Target(host=host):
                            dock[str(who)] = str(host)
                        case _ as never:
                            assert_never(never)
                case (
                    direction.Pose()
                    | direction.Light()
                    | direction.Link()
                    | direction.Exit()
                    | direction.Type()
                    | direction.Mark()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                ):
                    pass
                case _ as never:
                    assert_never(never)
    for a, host in dock.items():
        if host:
            beats[a] = beats[host] = beats[a] | beats[host]
    return order, beats


# Where --------------------------------------------------------------------------------------------

def _extent(d: cast.Drawing, part: str) -> tuple[float, float, float, float]:
    """A part's box in drawing units, nested parts and rep/ring copies included: to size an arrival
    and place a number, never drawn."""
    pts: list[tuple[float, float]] = []

    def walk(pid: str, m: tuple[float, float, float, float, float, float]) -> None:
        for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", d.parts[pid]):
            at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
            if "data-part" in at:
                walk(at["data-part"], m)
                continue
            n = [float(v) for v in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", at.get("transform", ""))]
            mm = _mul(m, (n[0], n[1], n[2], n[3], n[4], n[5])) if len(n) == 6 else m
            f = lambda k: float(at.get(k, 0))
            if tag == "rect":
                xy = [(f("x"), f("y")), (f("x") + f("width"), f("y") + f("height"))]
            elif tag == "ellipse":
                xy = [(f("cx") - f("rx"), f("cy") - f("ry")), (f("cx") + f("rx"), f("cy") + f("ry"))]
            else:
                v = [float(x) for x in re.findall(r"-?\d*\.?\d+", at.get("points", "") + " " +
                                                  re.sub(r"[Aa][^A-Za-z]*", " ", at.get("d", "")).translate(
                                                      str.maketrans("MLCQSTZHVmlcqstzhv", " " * 18)))]
                xy = list(zip(v[0::2], v[1::2]))
            pts.extend((mm[0] * x + mm[2] * y + mm[4], mm[1] * x + mm[3] * y + mm[5]) for x, y in xy)

    walk(part, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    if not pts:
        px, py = d.pivots[part]
        return (px - 10, py - 10, 20, 20)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(max(xs) - min(xs), 1.0), max(max(ys) - min(ys), 1.0))


def _mul(
    m: tuple[float, float, float, float, float, float],
    n: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float, float, float, float]:
    a, b, c, d, e, f = m
    return (a * n[0] + c * n[1], b * n[0] + d * n[1], a * n[2] + c * n[3], b * n[2] + d * n[3],
            a * n[4] + c * n[5] + e, b * n[4] + d * n[5] + f)


def _seats(d: cast.Drawing, part: str, guests: Sequence[tuple[float, float]], k: float) -> list[Box]:
    """Boxes, in the host's drawing units, of the members resting in one part, in order of arrival: side by
    side along the part's longer side, centred on its pivot, each as large as its share of the part allows
    and never under its own least size. `guests` are (least width in px, height / width); k is px a unit."""
    _, _, pw, ph = _extent(d, part) if part else (0.0, 0.0, d.box[2] / 2, d.box[3] / 2)
    px, py = d.pivots[part] if part else (d.box[0] + d.box[2] / 2, d.box[1] + d.box[3] / 2)
    n, col = len(guests), ph > pw
    sizes = [(w := max(DOCK_FILL * (min(pw, ph / n / r) if col else min(pw / n, ph / r)), least / k), w * r)
             for least, r in guests]
    along = [h if col else w for w, h in sizes]
    gap = SEAT_GAP * sum(along) / n
    at = (py if col else px) - (sum(along) + gap * (n - 1)) / 2
    out: list[Box] = []
    for (w, h), a in zip(sizes, along):
        out.append((px - w / 2, at, w, h) if col else (at, py - h / 2, w, h))
        at += a + gap
    return out


def _said(d: cast.Drawing, part: str, text: str, k: float, flip: bool = False) -> Box:
    """Where a part's words sit, in the host's drawing units: a pill touching the part on the side away
    from the member's middle, so the words of neighbouring parts alternate rather than collide; on the
    other side when other words are already there (`flip`)."""
    x, y, w, h = _extent(d, part)
    pw, ph = len(text) * MONO * VALUE_FONT / k + VALUE_FONT / k, 1.5 * VALUE_FONT / k
    below = (y + h / 2 > d.box[1] + d.box[3] / 2) != flip
    return (x + w / 2 - pw / 2, y + h + 8 / k if below else y - 8 / k - ph, pw, ph)


type _SeatedGuest = tuple[str, float, float, cast.Drawing, dict[str, str]]


def _least(d: cast.Drawing, seated: dict[str, list[_SeatedGuest]], said: dict[str, str]) -> float:
    """The least width in px a host is shown at so that what rests in its parts, each at its own least
    size, and its parts' words and theirs all sit apart: scaling the host is the first way to make room.
    `seated`: part -> guests as (id, least px, height / width, its drawing, its parts' words)."""
    k = 0.2
    while k < 50:  # one member resting in two parts is there at two times: it never meets itself
        # guests apart from guests, words from words; words are drawn over whatever rests in a part
        placed = [(g[0], b, g) for part, guests in seated.items() for g, b in zip(guests, _seats(d, part, [(g[1], g[2]) for g in guests], k))]
        word_boxes: list[tuple[str | None, Box]] = [(None, _said(d, part, text, k)) for part, text in said.items()]
        for _, (bx, by, bw, _), (_, _, _, gd, gsaid) in placed:  # a guest's own words, where it rests
            kg = bw * k / gd.box[2]
            word_boxes += [(None, (bx + (x - gd.box[0]) * kg / k, by + (y - gd.box[1]) * kg / k, w * kg / k, h * kg / k))
                           for x, y, w, h in (_said(gd, p, text, kg) for p, text in gsaid.items())]
        all_boxes: list[tuple[str | None, Box]] = [(g_id, b) for g_id, b, _ in placed] + word_boxes
        if not any(_overlaps(p, q) and (g is None) == (h is None) and (g is None or g != h)
                   for i, (g, p) in enumerate(all_boxes) for h, q in all_boxes[i + 1:]):
            break
        k *= 1.04
    return k * d.box[2]


def _code_size(code: story.Code, w: float, h: float) -> tuple[float, float]:
    """A code panel as large as the room w x h lets its type be, and never set under TEXT_MIN."""
    ew, eh = (max((len(l) for l in code.lines), default=1) + CODE_GUTTER) * MONO + 2 * CODE_PAD, len(code.lines) * CODE_LINE + 2 * CODE_PAD
    fs = max(TEXT_MIN, min(w / ew, h / eh))
    return ew * fs, eh * fs


def _arrange(
    row: list[str],
    wide: list[str],
    nat: dict[str, tuple[float, float]],
    under: float,
    mode: str,
) -> tuple[dict[str, Box], float, float]:
    """Cells in relative units, and the arrangement's width and height: the row in order of arrival, as
    a line above the band of wide members ("under"), a line beside it ("beside"), or a column beside it
    ("column"). A row member keeps `under` below it for its value."""
    n, col, side = len(row), mode == "column", mode != "under"
    ws, hs = [nat[a][0] for a in row], [nat[a][1] + under for a in row]
    rw, rh = (max(ws, default=0.0), sum(hs) + GUTTER * max(0, n - 1)) if col else \
        (sum(ws) + GUTTER * max(0, n - 1), max(hs, default=0.0))
    bw, bh = max((nat[a][0] for a in wide), default=0.0), sum(nat[a][1] for a in wide) + GUTTER * max(0, len(wide) - 1)
    gap = GUTTER if row and wide else 0.0
    aw, ah = (rw + gap + bw, max(rh, bh)) if side else (max(rw, bw), rh + gap + bh)
    cells: dict[str, Box] = {}
    at = 0.0
    rx, ry = (0.0, (ah - rh) / 2) if side else ((aw - rw) / 2, 0.0)
    for a, w, h in zip(row, ws, hs):
        cells[a] = (rx + (rw - w) / 2, ry + at, nat[a][0], nat[a][1]) if col else (rx + at, ry + (rh - h) / 2, nat[a][0], nat[a][1])
        at += (h if col else w) + GUTTER
    y = (ah - bh) / 2 if side else rh + gap
    for a in wide:
        cells[a] = (rw + gap if side else (aw - nat[a][0]) / 2, y, nat[a][0], nat[a][1])
        y += nat[a][1] + GUTTER
    return cells, aw, ah


def _layout(
    group: list[str],
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    need: dict[str, float],
    waits: dict[str, direction.Target],
    home_time: dict[str, tuple[float, float]],
    valued: frozenset[str] | set[str] = frozenset(),
    crowded: list[bool] | None = None,
    instances: dict[str, direction.InstanceName] | None = None,
) -> dict[str, Box] | None:
    """Places for actors that share the stage. Code takes the right half; wide members a band under or
    beside a row of the rest in order of arrival, whichever lets the group be larger. The arrangement is
    scaled and centred to fill the safe area, so one member alone is large and in the middle; a member
    that needs more room (`need`, px wide: its words, or what rests in it) is grown inside it. A member
    that enters only to go into another waits above its destination instead of holding a cell, when there is room.
    Whoever is still short of its need is added to `crowded`."""
    if any(str(t.host) not in group or str(t.host) in waits for t in waits.values()):
        return None  # a member waits above a host that is on stage, or not at all

    def member_of(a: str) -> str:
        return str(instances[a].member) if instances is not None and a in instances else a

    code = [a for a in group if a in plan.code]

    def size(a: str) -> str:
        return plan.cast[member_of(a)].size

    wide = [a for a in group if a not in code and size(a) == "wide"]
    row = [a for a in group if a not in code and a not in wide and a not in waits]
    nat: dict[str, tuple[float, float]] = {}
    for a in wide + row:
        _, _, bw, bh = drawings[member_of(a)].box
        # screens share one scale, their own units: a narrow window is never shown in larger type than a wide one
        k = REL[size(a)] / (screens.W if size(a) == "screen" else bw if size(a) == "wide" else max(bw, bh))
        nat[a] = (bw * k, bh * k)
    places: dict[str, Box] = {}
    W, H = WIDTH * SAFE[0], HEIGHT * SAFE[1]
    x0, y0 = (WIDTH - W) / 2, (HEIGHT - H) / 2
    if code:  # one code block takes the side; a second goes under it
        share = 1.0 if len(code) == len(group) else CODE_SHARE
        sizes = [_code_size(plan.code[a], W * share, H / len(code)) for a in code]
        cw, y = max(w for w, _ in sizes), (HEIGHT - sum(h for _, h in sizes)) / 2
        cx = x0 + W - cw if len(code) < len(group) else (WIDTH - cw) / 2
        for a, (_, h) in zip(code, sizes):
            places[a], y = (cx, y, cw, h), y + h
        W = cx - x0 - 60  # px between the code and the drawings
    need = {a: min(v, W, H * nat[a][0] / nat[a][1]) if a in nat else v for a, v in need.items()}  # never more than the frame holds
    under = VALUE_ROOM if any(a in valued and not drawings[member_of(a)].label for a in row) else 0.0  # a labelled member's value is on it
    best: tuple[tuple[bool, bool, float], dict[str, Box], float, float, float] | None = None
    for mode in ("under", "beside", "column") if row and wide else ("under", "column"):  # wide windows stack
        g = dict(nat)
        cells: dict[str, Box] = {}
        aw, ah, s = 0.0, 0.0, 1.0
        short: dict[str, float] = {}
        for _ in range(40):  # grow whoever is short of its need until it is met, or the arrangement can give no more
            cells, aw, ah = _arrange(row, wide, g, under, mode)
            s = min(W / aw, H / ah) if aw > 0 else 1.0
            short = {a: need[a] / (g[a][0] * s) for a in g if need.get(a, 0.0) > g[a][0] * s + 0.01}
            if not short:
                break
            g = {a: (g[a][0] * short[a] * 1.01, g[a][1] * short[a] * 1.01) if a in short else g[a] for a in g}
        fills = sorted((aw * s / WIDTH, ah * s / HEIGHT), reverse=True) >= [FILL[0], FILL[1]] or len(cells) < 2
        score = (not short, fills, sum(w * h for _, _, w, h in cells.values()) * s * s)  # needs met, the frame filled, the most drawn
        if best is None or score > best[0]:
            best = (score, cells, aw, ah, s)
    if best and best[2] > 0:
        _, cells, aw, ah, s = best
        if crowded is not None and not best[0][0]:
            crowded.append(True)
        left, top = x0 + (W - aw * s) / 2, y0 + (H - ah * s) / 2
        for a, (x, y, w, h) in cells.items():
            places[a] = (left + x * s, top + y * s, w * s, h * s)
        for a, target in waits.items():  # above the part it will go into, at the size it will rest at
            host = str(target.host)
            part = target.part
            if host not in places or part is None:
                return None
            d, md, (hx, hy, hw, hh) = drawings[target.host.member], drawings[member_of(a)], places[host]
            w = max(DOCK_MIN, need.get(a, 0.0))
            h = w * md.box[3] / md.box[2]
            px = hx + (d.pivots[part][0] - d.box[0]) * hw / d.box[2]
            places[a] = (px - w / 2, hy - GUTTER * s / 2 - h, w, h)
            if places[a][1] < 0 or places[a][0] < 0 or places[a][0] + w > WIDTH:
                return None
    for i, a in enumerate(group):
        for b in group[i + 1:]:
            ta, tb = home_time[a], home_time[b]
            if ta[0] < tb[1] and tb[0] < ta[1] and _overlaps(places[a], places[b]):
                if a in waits or b in waits:
                    return None  # no room to wait there: the caller gives it a cell
                raise ValueError(f"stage: {a} and {b} overlap at {places[a]} and {places[b]}")
    return places


def _overlaps(p: Box, q: Box) -> bool:
    return p[0] < q[0] + q[2] and q[0] < p[0] + p[2] and p[1] < q[1] + q[3] and q[1] < p[1] + p[3]


# Motion: building the tracks ----------------------------------------------------------------------

def _grow(changes: Sequence[direction.Direction], plan: story.Plan, drawings: dict[str, cast.Drawing]) -> None:
    """Each window laid out to show whole every text a sentence points at or types (screens.grown), from the
    changes of the whole film where the caller has them, so a window keeps one shape across its chapters: its
    drawing in `drawings` is replaced, so the frames drawn from them show it too. Kept when all fit."""
    by_screen: dict[str, dict[str, list[str]]] = {}
    for c in changes:
        match c:
            case direction.Light(who=who, part=part, value=value):
                sid = str(who.member)
                if sid in plan.screens and sid in drawings:
                    by_screen.setdefault(sid, {}).setdefault(str(part), []).append(value)
            case (
                direction.Pose()
                | direction.Move()
                | direction.Link()
                | direction.Exit()
                | direction.Type()
                | direction.Mark()
                | direction.Hold()
                | direction.Show()
                | direction.Hide()
                | direction.Dim()
                | direction.LightInDiagram()
                | direction.Draw()
                | direction.MoveInDiagram()
                | direction.Tint()
                | direction.Write()
            ):
                pass
            case _ as never:
                assert_never(never)
    for sid, pointed in by_screen.items():
        if (g := screens.grown(plan.screens[sid], pointed)) != drawings[sid].screen:
            drawings[sid] = screens.drawing(g)


def _stage_base(
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: list[words.Spoken],
    look: cast.Look,
    film: Sequence[direction.Direction] = (),
) -> Timeline:
    """`film`: the changes of every chapter, where the caller has them all, so windows are laid out once."""
    if len(spoken) != len(chapter.sentences):
        raise ValueError(f"stage: {len(chapter.sentences)} sentences but {len(spoken)} spoken")
    spans, beat_out, seconds = _times(chapter, spoken)
    order, beats = _beats(chapter)
    changes: list[tuple[int, direction.Direction]] = [(k, c) for k, s in enumerate(chapter.sentences) for c in s.changes]
    _grow([c for _, c in changes] + list(film), plan, drawings)

    # When each change begins and lands, and when each actor arrives, leaves, and stops being at home.
    onset: dict[int, tuple[float, float]] = {}
    enter: dict[str, float] = {}
    first_move: dict[str, tuple[int, direction.Target | direction.Home, float]] = {}
    instances: dict[str, direction.InstanceName] = {}
    for k, c in changes:
        t = spans[k][0] + (spoken[k].starts[c.cue] if c.cue is not None else 0.0)
        match c:
            case direction.Move(who=who, to=to):
                t0 = min(max(t - MOVE, spans[k][0] - LEAD), t - MOVE_MIN)
                first_move.setdefault(str(who), (k, to, t0))
            case (
                direction.Pose()
                | direction.Light()
                | direction.Link()
                | direction.Exit()
                | direction.Type()
                | direction.Mark()
                | direction.Hold()
                | direction.Show()
                | direction.Hide()
                | direction.Dim()
                | direction.LightInDiagram()
                | direction.Draw()
                | direction.MoveInDiagram()
                | direction.Tint()
                | direction.Write()
            ):
                t0 = t
            case _ as never:
                assert_never(never)
        onset[id(c)] = (t0, t)  # a move arrives on its word, so it sets off earlier
        for inst in _named_instances(c):
            a = str(inst)
            instances.setdefault(a, inst)
            enter[a] = min(enter.get(a, math.inf), t0 - ENTER)  # there before anything lands in it
    # Who rests where, in order of arrival, and the least size each member is shown at. A member going to a
    # part of something that itself rests in another touches it instead (a finger on a card in a slot).
    # One going to a part of its own kind that rests somewhere joins it there, after it: a chain.
    seats: dict[direction.Target, list[str]] = {}
    touch: set[tuple[str, direction.Target]] = set()
    at: dict[str, direction.Target | None] = {}
    came: dict[tuple[str, direction.Target], float] = {}
    chain: dict[int, direction.Target] = {}
    valued: set[str] = set()  # who shows a value under it
    for _, c in changes:
        match c:
            case direction.Move(who=who, to=to):
                who_id = str(who)
                match to:
                    case direction.Home():
                        at[who_id] = None
                    case direction.Target(host=host) as to_dock:
                        target_id = str(host)
                        host_dock = at.get(target_id)
                        if host_dock is not None and host.member == who.member:
                            chain[id(c)] = host_dock
                        dock = chain.get(id(c), to_dock)
                        if host_dock is not None and id(c) not in chain:
                            touch.add((who_id, to_dock))
                        elif who_id not in seats.setdefault(dock, []):
                            seats[dock].append(who_id)
                            came[who_id, dock] = onset[id(c)][0]
                        at[who_id] = dock
                    case _ as never:
                        assert_never(never)
            case direction.Pose(who=who, value=value):
                if value:
                    valued.add(str(who))
            case (
                direction.Light()
                | direction.Link()
                | direction.Exit()
                | direction.Type()
                | direction.Mark()
                | direction.Hold()
                | direction.Show()
                | direction.Hide()
                | direction.Dim()
                | direction.LightInDiagram()
                | direction.Draw()
                | direction.MoveInDiagram()
                | direction.Tint()
                | direction.Write()
            ):
                pass
            case _ as never:
                assert_never(never)
    # Old bug kept on purpose: base filtered `"--" not in a`, leaving `tag:a--b` out of drawn and actors.
    drawn = [
        a for a in order
        if "--" not in (instances[a].name or "")
        and instances[a].member not in plan.code
    ]

    def said(a: str, until: float = math.inf) -> dict[str, str]:
        """The words sentences put on a member's parts by `until`, the longest each part is given."""
        d = drawings[instances[a].member]
        out: dict[str, str] = {}
        if d.screen is not None:  # a screen's values are typed into its own fields
            return out
        for _, c in changes:
            match c:
                case direction.Light(who=who, part=part, value=value):
                    if str(who) == a and value and not _in_label(d, part) and onset[id(c)][0] < until:
                        out[str(part)] = max(out.get(str(part), ""), _thin(value), key=len)
                case (
                    direction.Pose()
                    | direction.Move()
                    | direction.Link()
                    | direction.Exit()
                    | direction.Type()
                    | direction.Mark()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                ):
                    pass
                case _ as never:
                    assert_never(never)
        return out

    # Never under an icon, its label's words at TEXT_MIN, and its parts' words apart wherever it goes
    need: dict[str, float] = {
        a: max(DOCK_MIN, _legible(drawings[instances[a].member], instances[a], changes),
               _least(drawings[instances[a].member], {}, said(a)) if said(a) else 0.0)
        for a in drawn
    }

    def guest(a: str) -> tuple[float, float]:
        d = drawings[instances[a].member]
        return (max(DOCK_MIN, need[a]), d.box[3] / d.box[2])

    def needs(until: float, focus: set[str]) -> dict[str, float]:
        """Each member's least width while a layout lasts: its own words, and, for a host, what has come to
        rest in it by then and its parts' words, all apart. Growing the host is the first way to make room.
        A screen is read at SCREEN_TYPE while the sentences are about it; the other screen waits small."""
        out = dict(need)
        for a in drawn:
            _, _, bw, bh = drawings[instances[a].member].box
            out[a] = max(out[a], MEMBER_MIN * bw / max(bw, bh))
        for a in focus & set(drawn):
            if (d := drawings[instances[a].member]).screen is not None:
                out[a] = SCREEN_SCALE * d.box[2]
        for a in drawn:
            d, part_words = drawings[instances[a].member], said(a, until)
            seated: dict[str, list[_SeatedGuest]] = {
                str(dock.part) if dock.part is not None else "": [
                    (g, *guest(g), drawings[instances[g].member], said(g, until))
                    for g in gs if came[g, dock] < until
                ]
                for dock, gs in seats.items() if str(dock.host) == a
            }
            if any(seated.values()) or part_words:
                out[a] = max(out[a], _least(d, {p: g for p, g in seated.items() if g}, part_words))
        return out

    def rest(who: str, dock: direction.Target, hp: PosePoint) -> PosePoint:
        """Where a member rests in a part of a host whose centre and width are hp: its seat there, or touching it."""
        part = str(dock.part) if dock.part is not None else ""
        d, md = drawings[dock.host.member], drawings[instances[who].member]
        k = hp[2] / d.box[2]
        x0, y0 = hp[0] - hp[2] / 2, hp[1] - d.box[3] * k / 2
        if (who, dock) in touch:
            return _touch(d, part, md, plan.cast[instances[who].member].parts[0], x0, y0, k, guest(who)[0])
        bx, by, bw, bh = _seats(d, part, [guest(g) for g in seats[dock]], k)[seats[dock].index(who)]
        return _framed(x0 + (bx + bw / 2 - d.box[0]) * k, y0 + (by + bh / 2 - d.box[1]) * k, bw * k, bh / bw)

    leave = {a: min(max(beat_out[b] for b in beats[a]), seconds + EXIT) for a in order}
    comes_home: set[tuple[str, int]] = set()
    ever_home: set[str] = set()
    docks: set[int] = set()
    move_end: dict[int, float] = {}
    for k, c in changes:
        match c:
            case direction.Exit(who=who):
                leave[str(who)] = onset[id(c)][0] + EXIT
            case direction.Move(who=who, to=to):
                move_end[k] = max(move_end.get(k, -math.inf), onset[id(c)][1])
                match to:
                    case direction.Home():
                        who_id = str(who)
                        comes_home.add((who_id, chapter.sentences[k].beat))
                        ever_home.add(who_id)
                    case direction.Target(part=part):
                        if part is not None:
                            docks.add(k)
                    case _ as never:
                        assert_never(never)
            case (
                direction.Pose()
                | direction.Light()
                | direction.Link()
                | direction.Type()
                | direction.Mark()
                | direction.Hold()
                | direction.Show()
                | direction.Hide()
                | direction.Dim()
                | direction.LightInDiagram()
                | direction.Draw()
                | direction.MoveInDiagram()
                | direction.Tint()
                | direction.Write()
            ):
                pass
            case _ as never:
                assert_never(never)
    for a in order:  # a window comes in the pause before the sentence that first names it, as room is made for it
        k = next(k for k, s in enumerate(chapter.sentences) for c in s.changes if a in _named(c))
        if a in plan.screens and k and chapter.sentences[k - 1].beat == chapter.sentences[k].beat:
            enter[a] = min(enter[a], spans[k][0] - GAP + 0.05 + ENTER / 2)
    # Never an empty screen under speech: when a sentence starts on an empty stage, the first member it
    # names is already there as its first word is said; its change still lands on its own word.
    for k, sen in enumerate(chapter.sentences):
        t, named = spans[k][0], [a for c in sen.changes for a in _named(c)]
        if named and not any(enter[a] + ENTER <= t < leave[a] for a in order):
            enter[named[0]] = min(enter[named[0]], t - ENTER)
    actors = [a for a in order if "--" not in (instances[a].name or "")]
    home_time = {a: (enter[a], first_move[a][2] if a in first_move else leave[a]) for a in actors}
    first_said: dict[str, int] = {}
    for k, c in changes:
        for a in _named(c):
            first_said.setdefault(a, k)
    first_beat = {a: chapter.sentences[first_said[a]].beat for a in actors}  # its own, not its host's
    # For stills: when each sentence first changes anything (its changes, its newcomers, the room made for it,
    # its light), and when all its own changes have landed.
    begun, landed, started = [math.inf] * len(spans), [a for a, _ in spans], [a for a, _ in spans]
    last_change: list[tuple[float, str]] = [(0.0, "")] * len(spans)  # (when, what): the sentence's own change that lands last
    for k, c in changes:
        begun[k] = min(begun[k], onset[id(c)][0])
        started[k] = max(started[k], onset[id(c)][0])
    for a in actors:
        begun[first_said[a]] = min(begun[first_said[a]], enter[a])
    waits: dict[str, direction.Target] = {}
    for a, (k, target_to, _) in first_move.items():
        match target_to:
            case direction.Target(part=part) as target_dock:
                if (
                    part is not None
                    and a not in plan.code
                    and plan.cast[instances[a].member].size != "wide"
                    and chapter.sentences[k].beat == first_beat[a]
                    and a not in ever_home
                ):
                    waits[a] = target_dock
            case direction.Home():
                pass
            case _ as never:
                assert_never(never)

    # A term's word is written no earlier than the sentence that introduces it: a value holding one waits.
    said_at = {t.lower(): math.inf for h in plan.heads if h.n > chapter.n for t in h.terms}
    for k, sen in enumerate(chapter.sentences):
        for term in sen.introduces:
            said_at.setdefault(term.lower(), spans[k][0])

    def wait(text: str, t: float) -> float:
        return max([t] + [said_at.get(w, said_at.get(w[:-1], -1.0)) for w in re.findall(r"[\w'-]+", text.lower())])

    # Places are solved for each beat from who is on stage in it, and kept through the beat. In the
    # reset after a beat's rest, a member that stays glides to its new place, and what rests in it goes along.
    homes: dict[str, Box] = {}
    first_home: dict[str, Box] = {}
    pos: dict[str, tuple[float, float, float, direction.Target | None]] = {}
    tr: dict[str, _Track] = {a: _Track() for a in actors}
    lights: dict[str, list[tuple[float, float]]] = {a: [] for a in actors}
    links: dict[str, tuple[float, float, tuple[str, str]]] = {}
    keys: list[float] = []
    away: dict[str, list[tuple[float, float]]] = {a: [] for a in actors}

    def carry(a: str, old: PosePoint, new: PosePoint, t0: float, t1: float) -> None:
        """What rests in a member goes along when it moves, and what rests in that."""
        for o, q in list(pos.items()):
            q_dock = q[3]
            if q_dock is not None and str(q_dock.host) == a:
                nq = rest(o, q_dock, new)
                tr[o].moves.append(Move(t0, t1, (q[0], q[1], q[2]), nq, str(q_dock), q_dock))
                pos[o] = (nq[0], nq[1], nq[2], q_dock)
                carry(o, (q[0], q[1], q[2]), nq, t0, t1)

    def reframe(
        b: int,
        start: float,
        until: float,
        t0: float,
        t1: float,
        focus: set[str],
        named: set[str],
        settle: bool = False,
    ) -> None:
        # Who shares this beat's stage: not one already arriving for the next beat in this one's rest.
        here = [a for a in actors if enter[a] < until and leave[a] > start and chapter.sentences[first_said[a]].beat <= b
                and (not (a in pos and pos[a][3] is not None) or (a, b) in comes_home)]
        w = {a: d_target for a, d_target in waits.items() if a in here and first_beat[a] == b}
        places: dict[str, Box] = {}
        for _ in range(2):
            crowded: list[bool] = []
            while (solved := _layout(here, plan, drawings, needs(beat_out[b], focus), w, home_time, valued, crowded, instances)) is None:
                w.pop(next(iter(w)))  # the first that cannot wait above its destination gets a cell of its own
            places = solved
            out_actors = [a for a in here if crowded and a not in named and a not in plan.code and a not in w
                          and not any(q[3] is not None and str(q[3].host) == a for q in pos.values())
                          and not (a in pos and pos[a][3] is not None)]
            if not out_actors:
                break
            for a in out_actors:  # the frame cannot hold everyone readable: who these sentences do not name steps out
                away[a].append((t0, until + MOVE_MIN))  # back after the next layout has made it room
            here = [a for a in here if a not in out_actors]
        if settle and all(abs(p[2] / homes[a][2] - 1) < SETTLE and abs(p[0] + p[2] / 2 - homes[a][0] - homes[a][2] / 2)
                          < SETTLE * WIDTH / 4 for a, p in places.items() if a in homes):
            return  # neither larger nor nearer the middle: moving would be motion for nothing
        for a, p in places.items():
            new = (p[0] + p[2] / 2, p[1] + p[3] / 2, p[2])
            if a in pos and pos[a][3] is not None:  # resting in another, home later in this beat: a cell is kept to come back to
                homes[a] = p
                continue
            if a in pos and homes[a] != p:
                prev_pos = (pos[a][0], pos[a][1], pos[a][2])
                tr[a].moves.append(Move(t0, t1, prev_pos, new))
                carry(a, prev_pos, new, t0, t1)
            if a not in pos or homes[a] != p:
                pos[a] = (new[0], new[1], new[2], None)
            homes[a] = p
            first_home.setdefault(a, p)

    # A beat is framed for who is on stage so far, and framed again when a sentence brings someone new:
    # what is there first is large while it is alone, and makes room as the others arrive.
    shown = [{a for c in s.changes for a in _named(c) if a in drawn and drawings[instances[a].member].screen is not None}
             for s in chapter.sentences]  # the screens each sentence is about: the one read takes the room
    news = [k for k, s in enumerate(chapter.sentences) if k == 0 or s.beat != chapter.sentences[k - 1].beat
            or any(first_said.get(a) == k for c in s.changes for a in _named(c) if a in tr) or k - 1 in docks
            or shown[k] and shown[k] != shown[k - 1]]
    for k, s in enumerate(chapter.sentences):
        if k in news:
            later = [j for j in news if j > k and chapter.sentences[j].beat == s.beat]
            until = min([enter[a] for a in actors if first_said.get(a) == later[0]],
                        default=spans[later[0]][0]) if later else beat_out[s.beat]
            end = later[0] if later else max(j for j, o in enumerate(chapter.sentences) if o.beat == s.beat) + 1
            focus: set[str] = {x for s_ in shown[k:end] for x in s_}
            named_here = {a for o in chapter.sentences[k:end] for c in o.changes for a in _named(c)}
            if k == 0 or s.beat != chapter.sentences[k - 1].beat:
                t0 = spans[k][0] - BREATH - EXIT
                reframe(s.beat, spans[k][0], until, t0, spans[k][0] - 0.1, focus, named_here)
            elif any(first_said.get(a) == k for a in actors):  # the others make room in the pause before, begun
                arrive = min(enter[a] for a in actors if first_said.get(a) == k)  # before the newcomer shows,
                t0 = min(spans[k][0] - GAP + 0.05, arrive - ENTER / 2)  # so it never fades in over one of them
                reframe(s.beat, arrive, until, t0, max(t0 + MOVE_MIN, arrive + ENTER), focus, named_here)
            elif k - 1 not in docks:  # the sentence is about another screen: it takes the room in the pause before
                t0 = spans[k][0] - GAP + 0.05
                reframe(s.beat, spans[k][0], until, t0, t0 + CAMERA, focus, named_here)  # with the camera, as one movement
            else:  # something went into another and left its place: what is left grows into the room as soon
                # as it has landed, so the pair is large for the rest of the sentence that put it there
                t0 = move_end[k - 1] + LAND
                reframe(s.beat, spans[k][0], until, t0, t0 + MOVE, focus, named_here, settle=True)
                landed[k - 1], started[k - 1] = max(landed[k - 1], t0 + MOVE), max(started[k - 1], t0)
                t0 = math.inf  # the sentence before's, not this one's
            begun[k] = min(begun[k], t0)
        now: set[str] = set()
        beat_end = beat_out[s.beat]
        for c in s.changes:
            t0, t1 = onset[id(c)]
            now.update(_named(c))
            val = ""
            match c:
                case direction.Pose(who=who, pose=pose, value=value):
                    who_id = str(who)
                    me = tr[who_id]
                    last_pose = me.poses[-1][2] if me.poses else None
                    if last_pose is None and enter[who_id] + ENTER >= t0 - 1e-9:  # it arrives with this change, in this pose
                        me.poses.append((-1.0, str(pose), str(pose)))
                    else:  # it was there already, in its plan's first pose: the change happens on its word
                        me.poses.append((t0, last_pose or plan.cast[who.member].poses[0], str(pose)))
                    if value:  # a value lasts its beat, unless a later one replaces it
                        vs = me.values
                        if vs and vs[-1][1] > t0:
                            vs[-1] = (vs[-1][0], t0, vs[-1][2])
                        if wait(value, t0) < beat_end:
                            vs.append((wait(value, t0), beat_end, _thin(value)))
                    done = t1 + POSE
                    val = value
                    label = f"{who_id}.{pose}" + (f" ({value})" if value else "")
                case direction.Light(who=who, part=part, value=value):
                    who_id = str(who)
                    me = tr[who_id]
                    typeset = drawings[who.member].screen is not None
                    if typeset and value:  # typed into the field, and it stays there
                        me.fills.append((wait(value, t0), str(part), value))
                    early = bool(value) and not typeset and wait(value, t0) > t0
                    me.points.append((t0, spans[k][1] + FADE, str(part), "" if typeset or early else _thin(value)))
                    if early:  # the words alone, later: a point that never lights
                        me.points.append((wait(value, t0), -math.inf, str(part), _thin(value)))
                    done = t1 + FADE
                    val = value
                    label = f"{who_id}.{part}" + (f" ({value})" if value else "")
                case direction.Move(who=who, to=to):
                    who_id = str(who)
                    me = tr[who_id]
                    hx, hy, hw, hh = homes[who_id]
                    cur_pos = (pos[who_id][0], pos[who_id][1], pos[who_id][2])
                    match to:
                        case direction.Home():
                            b = (hx + hw / 2, hy + hh / 2, hw)
                            me.moves.append(Move(t0, t1, cur_pos, b))
                            pos[who_id] = (b[0], b[1], b[2], None)
                            label = f"{who_id}.home"
                        case direction.Target() as to_dock:
                            dock = chain.get(id(c), to_dock)
                            host = str(dock.host)
                            hp = (
                                (pos[host][0], pos[host][1], pos[host][2])
                                if host in pos
                                else (homes[host][0] + homes[host][2] / 2, homes[host][1] + homes[host][3] / 2, homes[host][2])
                            )
                            b = rest(who_id, dock, hp)
                            me.moves.append(Move(t0, t1, cur_pos, b, str(dock), dock))
                            pos[who_id] = (b[0], b[1], b[2], dock)
                            label = f"{who_id}.{to_dock}"
                        case _ as never:
                            assert_never(never)
                    done = t1
                case direction.Link(who=who, other=other):
                    who_id, other_id = str(who), str(other)
                    lid = f"{who_id}--{other_id}"
                    links[lid] = (t0, min(leave[who_id], leave[other_id]), (who_id, other_id))
                    lights[lid] = []
                    now.add(lid)
                    done = t1 + LINK
                    label = f"{who_id}.{other_id}"
                case direction.Exit(who=who):
                    who_id = str(who)
                    done = t0 + EXIT
                    label = f"{who_id}.exit"
                case direction.Type(who=who, first=first_line, last=last_line, written=written, cue=cue):
                    who_id = str(who)
                    me = tr[who_id]
                    rel_t0 = spoken[k].starts[cue] if cue is not None else 0.0
                    typed_now = _type(plan.code[who.member], first_line, last_line, round(spans[k][0] * FPS), rel_t0,
                                      spoken[k].seconds - TYPE_SLACK, me.typed,
                                      random.Random(f"{look.seed}:{who_id}:{k}"), keys)
                    me.typed = typed_now
                    # the last of its characters shows on this frame, however far past its sentence
                    done = (max(typed_now[r][-1] for r in range(first_line - 1, last_line) if typed_now[r]) + 1) / FPS
                    label = f"{who_id}.type {written}"
                case direction.Mark(who=who, line=line_num, written=written):
                    who_id = str(who)
                    me = tr[who_id]
                    # with the ways, a mark ends with its sentence, as a point does: what an earlier sentence marked is not lit
                    if look.ways:
                        me.marks.append((t0, line_num - 1, spans[k][1] + FADE))
                    else:
                        me.marks.append((t0, line_num - 1))
                    done = t1 + FADE
                    label = f"{who_id}.{written}"
                case direction.Hold():
                    done = t1
                    label = "."
                case (
                    direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                ):
                    done = t1
                    label = ""
                case _ as never:
                    assert_never(never)
            if val and wait(val, t0) <= spans[k][1]:
                done = max(done, wait(val, t0) + max(FADE, TYPE_FIELD))
            landed[k] = max(landed[k], done)
            if done > last_change[k][0]:  # what the sentence wrote that lands last, for lint's `late`
                last_change[k] = (done, label)
            if val and wait(val, t0) <= spans[k][1]:  # one waiting for a later sentence's term is that one's
                started[k] = max(started[k], wait(val, t0))
        last = k + 1 == len(chapter.sentences) or chapter.sentences[k + 1].beat != s.beat
        if last and k in docks:  # the beat's last arrival left a place: what is left grows into it for the rest
            t0 = move_end[k] + LAND
            reframe(s.beat, spans[k][1], beat_out[s.beat], t0, t0 + MOVE, set(), set(actors), settle=True)
            landed[k], started[k] = max(landed[k], t0 + MOVE), max(started[k], t0)
        if not now and "strong" in look.ways:  # a sentence that singles nothing out (a hold, a summing-up) holds
            for a, ev in lights.items():  # nothing back: the whole picture, at full strength
                if (ev[-1][1] if ev else 1.0) != 1.0:
                    ev.append((spans[k][0], 1.0))
        if now:  # this sentence's changes are lit, with whatever rests in them; the rest go quiet
            lit = now | {a for a, p in pos.items() if p[3] is not None and str(p[3].host) in now}
            if "strong" in look.ways:  # each member by whether the sentence is about it: named, or resting in the
                pointed: set[direction.Target] = set()  # very part pointed at
                for c in s.changes:
                    match c:
                        case direction.Light(who=who, part=part):
                            pointed.add(direction.Target(who, part))
                        case (
                            direction.Pose()
                            | direction.Move()
                            | direction.Link()
                            | direction.Exit()
                            | direction.Type()
                            | direction.Mark()
                            | direction.Hold()
                            | direction.Show()
                            | direction.Hide()
                            | direction.Dim()
                            | direction.LightInDiagram()
                            | direction.Draw()
                            | direction.MoveInDiagram()
                            | direction.Tint()
                            | direction.Write()
                        ):
                            pass
                        case _ as never:
                            assert_never(never)
                lit = now | {a for a, p in pos.items() if p[3] in pointed}
            focus_at = min(onset[id(c)][0] for c in s.changes)
            begun[k] = min(begun[k], focus_at - FOCUS)
            for a, ev in lights.items():
                level = 1.0 if a in lit else look.quiet
                if (ev[-1][1] if ev else 1.0) != level:
                    ev.append((focus_at, level))

    out: list[Actor] = []
    for a in actors:
        me = tr[a]
        inst = instances[a]
        member = str(inst.member)
        if member in plan.code:
            lines = plan.code[member].lines
            typed_rows = me.typed if me.typed is not None else tuple(() for _ in lines)
            typed = tuple(f if f else (0,) * len(lines[r])  # lines nobody types are there from the start
                          for r, f in enumerate(typed_rows))
            out.append(Actor(a, member, "code", first_home[a], enter[a], leave[a], tuple(me.moves), light=tuple(lights[a]),
                             typed=typed, marks=tuple(me.marks), lines=lines, name=inst.name))
        else:
            first = plan.cast[member].poses[0]
            out.append(Actor(a, member, "drawing", first_home[a], enter[a], leave[a], tuple(me.moves),
                             tuple(me.poses) or ((-1.0, first, first),), tuple(me.values),
                             tuple(me.points), tuple(lights[a]), fills=tuple(me.fills), away=tuple(away[a]), name=inst.name))
    out += [Actor(lid, lid, "link", (0, 0, 0, 0), t0, t1, light=tuple(lights[lid]), ends=ends)
            for lid, (t0, t1, ends) in links.items()]
    wide = {a for a in actors if a not in plan.code and plan.cast[instances[a].member].size == "wide"}
    return Timeline(seconds, tuple(spans), tuple(sorted(set(keys))), look, tuple(out),
                    _camera(chapter, spans, onset, out, drawings, wide, look), tuple(zip(landed, begun, started, last_change)))


def _union(p: Box, q: Box) -> Box:
    x0, y0 = min(p[0], q[0]), min(p[1], q[1])
    return (x0, y0, max(p[0] + p[2], q[0] + q[2]) - x0, max(p[1] + p[3], q[1] + q[3]) - y0)


def _reach(a: Actor, t: float, box: Box, d: cast.Drawing, boxes: dict[str, Box] | None = None) -> Box:
    """A member's box with the words it shows at t beside its parts and under it: what a view must hold."""
    k = box[2] / d.box[2]
    for part, text, _ in _part_words(a, t, d):
        x, y, w, h = _said(d, part, text, k)
        box = _union(box, (box[0] + (x - d.box[0]) * k, box[1] + (y - d.box[1]) * k, w * k, h * k))
    for s, e, text in () if d.label else a.values:
        if s - FADE < t < e + FADE:
            pw = len(text) * MONO * VALUE_FONT + VALUE_FONT
            box = _union(box, (box[0] + box[2] / 2 - pw / 2, box[1] + box[3] + 14, pw, VALUE_FONT * 1.5))
    return box


def _cut(b: Box, cx: float, cy: float, vx: float, vy: float) -> bool:
    """True where the view centred at (cx, cy), vx by vy each side, takes some of box b and not all of it."""
    return not (b[0] + b[2] <= cx - vx or b[0] >= cx + vx or b[1] + b[3] <= cy - vy or b[1] >= cy + vy) \
        and not (b[0] >= cx - vx and b[0] + b[2] <= cx + vx and b[1] >= cy - vy and b[1] + b[3] <= cy + vy)


SHOT_STEP = 1.02  # a window's close shot steps out by this, from the closest: fine enough to keep it close
SHOT_TRIES = 9    # centres tried on each axis at each step, the pointed parts' own first, then shifted


def _read_close(
    z: float,
    least: float,
    tall: float,
    hb: Box,
    core: Box,
    word_boxes: list[Box],
    others: list[Box],
) -> View | None:
    """The closest view of a window read close, from zoom z down to `least`, that keeps `core` (the pointed parts and
    their labels) whole, every other member wholly in or out, and cuts none of the window's `words`: at each step the
    centre on the parts first, then shifted as far as the parts and the window's edges allow. Where none cuts no word,
    the view that cuts the fewest (never the parts' own); None where the parts fit no view."""
    def spots(c: float, size: float, half: float, lo: float, span: float) -> list[float]:
        if 2 * half >= span:
            return [lo + span / 2]
        a, b = max(c + size - half, lo + half), min(c + half, lo + span - half)
        if a > b + 1e-6:
            return []
        mid = min(max(c + size / 2, a), b)
        return [mid] + [a + (b - a) * i / (SHOT_TRIES - 1) for i in range(SHOT_TRIES)]
    best: tuple[int, View] | None = None
    while z >= least:
        vx, vy = WIDTH / (2 * z), tall / (2 * z)
        xs, ys = spots(core[0], core[2], vx, hb[0], hb[2]), spots(core[1], core[3], vy, hb[1], hb[3])
        for cx, cy in sorted(((x, y) for x in xs for y in ys), key=lambda p: abs(p[0] - xs[0]) / vx + abs(p[1] - ys[0]) / vy):
            if any(_cut(o, cx, cy, vx, vy) for o in others):
                continue
            n = sum(_cut(w, cx, cy, vx, vy) for w in word_boxes)
            if n == 0:
                return cx, cy, z
            if best is None or n < best[0]:
                best = (n, (cx, cy, z))
        z /= SHOT_STEP
    return best[1] if best else None


def _ends_with_light(changes: tuple[direction.Direction, ...]) -> bool:
    """Whether the last Light or Move in `changes` is a Light."""
    last_is_light = False
    for c in changes:
        match c:
            case direction.Light():
                last_is_light = True
            case direction.Move():
                last_is_light = False
            case (
                direction.Pose()
                | direction.Link()
                | direction.Exit()
                | direction.Type()
                | direction.Mark()
                | direction.Hold()
                | direction.Show()
                | direction.Hide()
                | direction.Dim()
                | direction.LightInDiagram()
                | direction.Draw()
                | direction.MoveInDiagram()
                | direction.Tint()
                | direction.Write()
            ):
                pass
            case _ as never:
                assert_never(never)
    return last_is_light


def _camera(
    chapter: story.Chapter,
    spans: list[tuple[float, float]],
    onset: dict[int, tuple[float, float]],
    tracks: list[Actor],
    drawings: dict[str, cast.Drawing],
    wide: set[str],
    look_style: cast.Look,
) -> tuple[tuple[float, Aim], ...]:
    """Close shots, so a phone reads what a sentence is about: from where a beat points at a part or puts
    something in one, sentence by sentence, back to the whole stage for a newcomer, anything else, and the
    beat's rest. A shot frames its host (a wide one: the part and its neighbours; a screen: its fields, inside
    the window), every other member wholly in view or out, or is not taken. Fields of two windows are two such
    shots, a half of the frame each. The film ends on the whole stage: the last picture is the mechanism."""
    byid = {a.id: a for a in tracks}
    keys: list[tuple[float, Aim]] = []
    home: View = (WIDTH / 2, HEIGHT / 2, 1.0)
    look_tl = Timeline(0.0, (), (), look_style, tuple(tracks))

    # a view's centre on one axis, slid to stay inside [lo, lo + size]; centred when it is wider
    def within(c: float, half: float, lo: float, size: float) -> float:
        return lo + size / 2 if 2 * half >= size else min(max(c, lo + half), lo + size - half)

    def aim(t: float, host: str, parts: list[str], tall: float = HEIGHT) -> View | None:
        a = byid.get(host)
        if a is None:
            return None
        d = drawings.get(a.member)
        if d is None:
            return None
        seen = {o.id: (o, ob) for o, ob, _ in scene(look_tl, t)}
        boxes = {i: ob for i, (_, ob) in seen.items()}
        hb = boxes.get(host) or place(a, t)
        box, k, part = hb, hb[2] / d.box[2], parts[-1]
        close, least = CLOSE, NEAR
        core: Box | None = None
        if isinstance(d.screen, screens.Screen) and part in d.pivots:  # a screen is read: the fields and those around them, close
            x, y, w, h = functools.reduce(_union, (_extent(d, p) for p in parts))
            cxm, cym = SCREEN_CONTEXT
            box, close = (hb[0] + (x - cxm) * k, hb[1] + (y - cym) * k, (w + 2 * cxm) * k, (h + 2 * cym) * k), SCREEN_CLOSE
            ring = 3 * SCREEN_RING  # the ring round a part, its pad and its line, with room to spare
            core = (hb[0] + x * k - ring, hb[1] + y * k - ring, w * k + 2 * ring, h * k + 2 * ring)  # what must be whole: the pointed parts, labels, rings
            least = max(NEAR, SCREEN_SCALE / k)
        elif host in wide and part in d.pivots:  # the part with a neighbour each side, the host's whole height
            sib = sorted((p for p in d.nesting if d.nesting[p] == d.nesting.get(part, "")), key=lambda p: d.pivots[p][0])
            i = sib.index(part) if part in sib else 0
            ext = [_extent(d, p) for p in sib[max(0, i - 1):i + 2]] or [_extent(d, part)]
            x0, x1 = min(e[0] for e in ext), max(e[0] + e[2] for e in ext)
            box = (hb[0] + (x0 - d.box[0]) * k, hb[1], (x1 - x0) * k, hb[3])
        inside = {host}
        for i, (o, ob) in seen.items():  # what rests in it is part of the shot
            dock_to = _docked_to(o, t)
            if dock_to is not None and str(dock_to.host) == host and (host not in wide or str(dock_to) == f"{host}.{part}"):
                box = _union(box, _reach(o, t, ob, drawings[o.member], boxes))
                inside.add(i)
                if core is not None:
                    core = _union(core, _reach(o, t, ob, drawings[o.member], boxes))
        if host not in wide and d.screen is None:
            box = _union(box, _reach(a, t, hb, d, boxes))
        cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
        z = min(close, WIDTH * SAFE[0] / box[2], tall * SAFE[1] / box[3])  # framed as the stage frames its arrangement
        others = [ob for i, (o, ob) in seen.items() if i not in inside and o.kind != "link"]
        if isinstance(d.screen, screens.Screen) and core is not None and tall == HEIGHT:  # a half of a split frames as before
            word_boxes = [(hb[0] + (x - d.box[0]) * k, hb[1] + (y - d.box[1]) * k, w * k, h * k)
                          for x, y, w, h in screens.texts(d.screen, {p: v for s, p, v in a.fills if s <= t or p in parts})]
            return _read_close(z, least, tall, hb, core, word_boxes, others)
        while z >= least:
            vx, vy = WIDTH / (2 * z), tall / (2 * z)
            if d.screen is not None:  # a window seen close fills the view: no paper past its edge while it goes on
                cx, cy = within(cx, vx, hb[0], hb[2]), within(cy, vy, hb[1], hb[3])
            if not any(_cut(ob, cx, cy, vx, vy) for ob in others):
                return cx, cy, z
            z /= 1.04  # a wider view, until whoever was cut is wholly in it
        return None

    def is_screen(h: str) -> bool:
        a = byid.get(h)
        if a is None:
            return False
        d = drawings.get(a.member)
        return d is not None and isinstance(d.screen, screens.Screen)

    def hit(k: int) -> dict[str, tuple[tuple[float, str], ...]] | None:
        """{host: ((when, part), ...)} for a sentence about one host's part (a drawing's last; a screen's every
        field) or an arrival in one, with that host's poses, or about fields of two windows; else None."""
        cs = chapter.sentences[k].changes
        hs: list[tuple[float, str, str]] = []
        all_light = True
        movers: set[str] = set()
        for c in cs:
            match c:
                case direction.Light(who=who, part=part):
                    hs.append((onset[id(c)][1], str(who), str(part)))
                case direction.Move(who=who, to=to):
                    all_light = False
                    movers.add(str(who))
                    match to:
                        case direction.Target(host=host, part=part):
                            if part is not None:
                                hs.append((onset[id(c)][1], str(host), str(part)))
                        case direction.Home():
                            pass
                        case _ as never:
                            assert_never(never)
                case (
                    direction.Pose()
                    | direction.Link()
                    | direction.Exit()
                    | direction.Type()
                    | direction.Mark()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                ):
                    all_light = False
                case _ as never:
                    assert_never(never)
        if not hs or k == len(chapter.sentences) - 1:
            return None
        out = {h: tuple((t, p) for t, o, p in hs if o == h) for _, h, _ in hs}
        if len(out) == 2 and all(is_screen(h) for h in out) and all_light:
            return out
        last_host = hs[-1][1]
        ok = True
        for c in cs:
            match c:
                case direction.Light(who=who):
                    if str(who) != last_host:
                        ok = False
                case direction.Move(to=to):
                    match to:
                        case direction.Target(host=host):
                            if str(host) != last_host:
                                ok = False
                        case direction.Home():
                            ok = False
                        case _ as never:
                            assert_never(never)
                case direction.Pose(who=who):
                    if str(who) != last_host and str(who) not in movers:
                        ok = False
                case (
                    direction.Link()
                    | direction.Exit()
                    | direction.Type()
                    | direction.Mark()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                ):
                    ok = False
                case _ as never:
                    assert_never(never)
        on_screen = is_screen(last_host)  # an arrival in a window is seen on the whole stage
        if not ok or (on_screen and movers):
            return None
        return out if on_screen else {last_host: ((hs[-1][0], hs[-1][2]),)}

    def shots(
        k: int,
        about: dict[str, tuple[tuple[float, str], ...]],
        last: tuple[float, Aim] | None,
    ) -> list[tuple[float, Aim | None]]:
        """A drawing's shot sets off once its change has landed. A screen's moves in the pause before its sentence
        with whatever glides there, to where that ends: both fields if they fit, else each in turn lit for READ,
        else none. A split is cut to once both windows rest (from the whole stage, if something glides first)."""
        (host, fields), *_ = about.items()
        if not is_screen(host):
            return [(fields[-1][0] + LAND, aim(fields[-1][0] + CAMERA, host, [fields[-1][1]]))]  # after it lands
        ps = max(spans[k][0] - GAP + 0.05, last[0] if last else 0.0)
        glide = [m for a in tracks for m in a.moves if m.t1 > ps - 0.05 and m.t0 < spans[k][1]]
        travel = 0.0 if len(about) == 2 else CAMERA
        t = max([ps] + [m.t1 - travel for m in glide] + [byid[h].enter + ENTER - travel for h in about])
        pre: list[tuple[float, Aim | None]] = [(ps, home)] if last and last[1] != home and any(m.t0 < t - 1e-6 for m in glide) else []
        if len(about) == 2:
            raw_halves = [(place(byid[h], t)[1], aim(t, h, [p for _, p in fs], HEIGHT / 2)) for h, fs in about.items()]
            if t + CAMERA < spans[k][1] and all(v is not None for _, v in raw_halves):
                valid = sorted((y, v) for y, v in raw_halves if v is not None)
                return [*pre, (t, (valid[0][1], valid[1][1]))]
            return []
        if both := aim(t + CAMERA, host, [p for _, p in fields]):
            return [*pre, (t, both)]
        (t1, p1), (t2, p2) = fields[0], fields[-1]
        later = max(t2 - CAMERA, max(t1 + FADE, t + CAMERA) + READ)  # the second, once the first has been read
        one, two = aim(t + CAMERA, host, [p1]), aim(later + CAMERA, host, [p2])
        held = p1 != p2 and spans[k][1] - max(t2 + FADE, later + CAMERA) >= READ
        return [*pre, (t, one), (later, two)] if one is not None and two is not None and held else []

    ss = chapter.sentences
    first = {a: k for k in reversed(range(len(ss))) for c in ss[k].changes for a in _named(c)}
    for b in range(len(chapter.beats)):
        ks = [k for k, s in enumerate(ss) if s.beat == b]
        hits: dict[int, dict[str, tuple[tuple[float, str], ...]]] = {k: h for k in ks if (h := hit(k)) is not None}
        if not hits:
            continue
        k0 = next((k for k in hits if _ends_with_light(ss[k].changes)), min(hits))
        out: list[tuple[float, Aim]] = []
        on: dict[str, tuple[tuple[float, str], ...]] | None = None
        ended = False
        host: set[str] = set(hits[k0])  # the beat's keys; the shot's hosts, while there is one
        for k in ks[ks.index(k0):]:
            h = hits.get(k)
            home_: list[tuple[float, Aim]] = [(max(spans[k][0] - GAP + 0.05, out[-1][0] if out else 0.0), home)]
            sc = h is not None and all(is_screen(x) for x in h)
            new = k != k0 and any(first[a] == k for c in ss[k].changes for a in _named(c) if a in first)
            stop = new or (k != k0 and set(h or ()) != host and (bool(ss[k].changes) or k == len(ss) - 1))
            if on is not None and new:  # a newcomer needs the whole stage to arrive on
                out = out + home_
                on = None
            ended = ended or stop  # and after that only a screen's fields are read close again in this beat
            mine: list[tuple[float, Aim]] = (
                [(t, a) for t, a in shots(k, h, out[-1] if out else None) if a is not None]
                if h is not None and (sc or not ended)
                else []
            )
            if on is not None and (stop or len(on) == 2 or (sc and not mine)) and not (mine and sc and all(is_screen(x) for x in on)):
                out = out + home_
                on = None  # anything else is about the whole stage again; a split ends with its sentence
            if mine:
                assert h is not None
                out = out + mine
                on, host = h, set(h)
        if on is not None:  # the end is held on the whole stage
            out.append((spans[ks[-1]][1] + (0.05 if len(on) == 2 or b + 1 == len(chapter.beats) else REST * 0.6), home))
        keys += out
    return tuple(sorted(keys, key=lambda e: e[0]))


def camera(timeline: Timeline, t: float) -> Aim:
    """The camera at time t: centre and zoom, eased from where it was toward each new aim over CAMERA; or two
    of them, a half of the frame each. Into two halves it cuts, and out of them to the whole stage, moving on from
    there: no type is seen at two sizes at once."""
    at: Aim = (WIDTH / 2, HEIGHT / 2, 1.0)
    frm: Aim | None = None
    to: Aim | None = None
    start = 0.0
    for when, aim in timeline.camera:
        if when > t + EPS:
            break
        if to is not None and frm is not None:  # a new aim before the last was reached starts from where the camera is
            at = _toward(frm, to, ease((when - start) / CAMERA))
        frm = at if len(at) == len(aim) else aim if len(aim) == 2 else (WIDTH / 2, HEIGHT / 2, 1.0)
        to, start = aim, when
    return at if to is None or frm is None else _toward(frm, to, ease((t - start) / CAMERA))


def _toward_view(p: View, q: View, u: float) -> View:
    return (p[0] + (q[0] - p[0]) * u, p[1] + (q[1] - p[1]) * u, p[2] + (q[2] - p[2]) * u)


def _toward(p: Aim, q: Aim, u: float) -> Aim:
    if len(p) == 2 and len(q) == 2:
        return (_toward_view(p[0], q[0], u), _toward_view(p[1], q[1], u))
    assert len(p) == 3 and len(q) == 3
    return _toward_view(p, q, u)


def _touch(d: cast.Drawing, part: str, md: cast.Drawing, tip: str, x0: float, y0: float, k: float, size: float) -> PosePoint:
    """A pointer on a part: the far end of its tip (the part its plan names) on the part's near edge, its
    body outside the part, at its least size. It points up, down, left or right, as it is drawn."""
    px, py, pw, ph = _extent(d, part) if part else d.box
    tx, ty, tw, th = _extent(md, tip) if tip in md.pivots else md.box
    cx, cy = md.box[0] + md.box[2] / 2, md.box[1] + md.box[3] / 2
    ends = [((tx + tw / 2, ty), (0, -1)), ((tx + tw / 2, ty + th), (0, 1)), ((tx, ty + th / 2), (-1, 0)), ((tx + tw, ty + th / 2), (1, 0))]
    (ex, ey), (ux, uy) = max(ends, key=lambda e: math.hypot(e[0][0] - cx, e[0][1] - cy))
    gx = x0 + (px + pw / 2 * (1 - ux) - d.box[0]) * k  # the part's edge facing the pointer, in px
    gy = y0 + (py + ph / 2 * (1 - uy) - d.box[1]) * k
    mk = size / md.box[2]
    return _framed(gx - (ex - cx) * mk, gy - (ey - cy) * mk, size, md.box[3] / md.box[2])


def _framed(x: float, y: float, w: float, aspect: float) -> PosePoint:
    """A resting place nudged wholly into the frame: one at the floor's size in a part at its host's
    edge would otherwise hang out of the picture."""
    h = w * aspect
    return (min(max(x, w / 2), WIDTH - w / 2), min(max(y, h / 2), HEIGHT - h / 2), w)


def _type(
    code: story.Code,
    first: int,
    last: int,
    start_frame: int,
    rel_t0: float,
    rel_t1: float,
    typed: tuple[tuple[int, ...], ...] | None,
    rnd: random.Random,
    keys: list[float],
) -> tuple[tuple[int, ...], ...]:
    """Frames on which each character of the lines appears: a person's rhythm from a seed, sped up
    only as much as the sentence needs, computed relative to `start_frame` so shifts by whole frames
    never change the rhythm. Each shown character is one key, on a frame of its own."""
    rows = range(first - 1, last)
    typed_buf: list[list[int]] = [list(r) for r in typed] if typed is not None and typed else [[] for _ in code.lines]
    steps: list[tuple[int, float, bool]] = []  # (row, weight, is a key)
    for r in rows:
        text, typed_buf[r] = code.lines[r], []
        indent = len(text) - len(text.lstrip())
        for i, ch in enumerate(text):
            if i < indent or ch == " ":  # indentation comes with the first character; a space is silent
                steps.append((r, 0.0 if i < indent else TYPE_SPACE, False))
            else:
                pause = TYPE_PAUSE if i == len(text) - 1 or ch in ",:;.)" else 1.0
                steps.append((r, rnd.uniform(1 - TYPE_JITTER, 1 + TYPE_JITTER) * pause, True))
    pace = min(TYPE_PACE, (rel_t1 - rel_t0) / max(1e-9, sum(w for _, w, _ in steps)))
    t, last_frame = rel_t0, math.ceil(rel_t0 * FPS - EPS) - 1
    waiting: list[int] = []
    for r, w, key in steps:
        waiting.append(r)
        if key:
            last_frame = max(last_frame + 1, math.ceil(t * FPS - EPS))
            frame_idx = start_frame + last_frame
            keys.append(frame_idx / FPS)
            for rr in waiting:
                typed_buf[rr].append(frame_idx)
            waiting = []
        t += w * pace
    for rr in waiting:
        typed_buf[rr].append(start_frame + last_frame)
    return tuple(tuple(r) for r in typed_buf)


# The moment: an actor's state at a time -----------------------------------------------------------

def presence(a: Actor, t: float) -> float:
    return ease((t - a.enter) / ENTER) * ease((a.leave - t) / EXIT) * \
        math.prod(1 - ease((t - t0) / EXIT) * ease((t1 - t) / ENTER) for t0, t1 in a.away)


def light(a: Actor, t: float) -> float:
    level = 1.0
    for at, to in a.light:
        if t >= at - EPS:
            level = to
        else:
            if t > at - FOCUS + EPS:
                level += (to - level) * ease((t - at + FOCUS) / FOCUS)
            break
    return level


def place(a: Actor, t: float) -> tuple[float, float, float, float]:
    """The actor's box on screen at time t: home, travelling on an arc, or resting where it went."""
    x, y, w, h = a.home
    cx, cy, cw = x + w / 2, y + h / 2, w
    for i, m in enumerate(a.moves):
        if t < m.t0 - EPS:
            break
        u = ease((t - m.t0) / (m.t1 - m.t0))
        (ax, ay, aw), (bx, by, bw) = m.a, m.b
        if i and a.moves[i - 1].t1 > m.t0:  # set off before the last journey ended: from where it is, not a jump
            px, py, pw, ph = place(dataclasses.replace(a, moves=a.moves[:i]), m.t0)
            ax, ay, aw = px + pw / 2, py + ph / 2, pw
        mx, my = (ax + bx) / 2, min(ay, by) - ARC * math.hypot(bx - ax, by - ay)
        cx = (1 - u) ** 2 * ax + 2 * u * (1 - u) * mx + u * u * bx
        cy = (1 - u) ** 2 * ay + 2 * u * (1 - u) * my + u * u * by
        cw = aw + (bw - aw) * u
    ch = cw * h / w  # an arc bows up, never out of the picture
    cx, cy = min(max(cx, cw / 2), WIDTH - cw / 2), min(max(cy, ch / 2), HEIGHT - ch / 2)
    return cx - cw / 2, cy - ch / 2, cw, ch


def docked(a: Actor, t: float) -> str:
    return next((m.dock for m in reversed(a.moves) if t >= m.t0 - EPS), "")


def docked_to(a: Actor, t: float) -> direction.Target | None:
    return next((m.dock_to for m in reversed(a.moves) if t >= m.t0 - EPS), None)


_docked_to = docked_to


def shifts(a: Actor, t: float, d: cast.Drawing) -> dict[str, cast.Shift]:
    """The parts' shifts at time t, eased between the pose before and the pose after. A piece that comes one
    at a time (a part some pose hides, that a sentence names) shows from its sentence on, whatever the pose
    says, and never before: a chain grows by the bead the narrator names."""
    _, frm, to = a.poses[0]
    u = 1.0
    for start, f, g in a.poses:
        if t < start - EPS:
            break
        frm, to, u = f, g, ease((t - start) / POSE)
    pa, pb = d.poses.get(frm, {}), d.poses.get(to, {})
    mix = lambda p, q: p + (q - p) * u
    out = {p: cast.Shift(mix(s.x, e.x), mix(s.y, e.y), mix(s.turn, e.turn), mix(s.scale, e.scale),
                         mix(s.opacity, e.opacity), e.fill if u >= 0.5 else s.fill)
           for p in sorted(set(pa) | set(pb)) for s, e in [(pa.get(p, cast.Shift()), pb.get(p, cast.Shift()))]}
    for p, s in _pieces(a, d).items():  # until it is named, and then until the member next changes pose
        after = next((start for start, _, _ in a.poses if start > s), math.inf)
        if t < after - EPS:
            out[p] = dataclasses.replace(out.get(p, cast.Shift()), opacity=ease((t - s) / FADE))
    return out


PIECE = re.compile(r"^(.*)_(\d+|one|two|three|four|five|six|seven|eight|nine|ten)$")


def _pieces(a: Actor, d: cast.Drawing) -> dict[str, float]:
    """The pieces that come one at a time, and when each is first named: numbered parts with numbered
    siblings (bead_one, bead_two) that some pose hides. Any other part shows as its pose says."""
    stems = [m[1] for p in d.nesting if (m := PIECE.match(p))]
    out = {}
    for s, _, p, _ in a.points:
        m = PIECE.match(p)
        if p not in out and m and stems.count(m[1]) > 1 and any(q.get(p, cast.Shift()).opacity == 0 for q in d.poses.values()):
            out[p] = s
    return out


def scene(timeline: Timeline, t: float) -> list[tuple[Actor, Box, float]]:
    """Everyone visible at time t: (actor, box, opacity), back to front. What `frame` draws and tests measure."""
    byid = {a.id: a for a in timeline.tracks}
    out: list[tuple[Actor, Box, float]] = []
    for a in timeline.tracks:
        p = presence(a, t) if a.kind != "link" else 0.0
        if p > 0:
            target = _docked_to(a, t)
            host = byid.get(str(target.host)) if target is not None else None
            out.append((a, place(a, t), p * max(light(a, t), light(host, t) if host else 0.0)))
    return sorted(out, key=lambda e: _docked_to(e[0], t) is not None)  # members resting in another are drawn over it


OUTLINE = 36  # grey levels a window's outline must stand off the paper to be declared: the test sees a step of more
              # than 24 on its limited-range grey copy (219 levels for our 255), with room for the encoder's noise
INSET = 8  # px a declared window keeps inside the frame, and inside its half of a split (verifier/INTERFACE.md)


STRAIGHT = 4.0  # px, at the most, a loose entry's straight line puts any point of the window that can be seen from where
             # it is drawn, on any frame the entry covers: "a few pixels". The camera's eased zoom curves the most (a
             # label at the view's edge travels 1300 px in 1.1 s), so there a piece is a frame or two; at 2 px a minute
             # with two windows (the loan fixture) took 344 entries, at 4 px 218
SEEN = 0.0  # a window drawn at more than this opacity is declared: the test's reader (tesseract, which sets its own
            # threshold on each frame) read 16 of the loan desk's label words at 0.0115, one frame into its fade


def _round_box(b: Box) -> Box:
    return (round(b[0], 1), round(b[1], 1), round(b[2], 1), round(b[3], 1))


def _standing_base(timeline: Timeline, drawings: dict[str, cast.Drawing]) -> list[Standing]:
    """A window (a screen) declared for all the time any of it can be read on screen (verifier/INTERFACE.md and
    the close-shot interface): (id, from, to, box, view, box at `to` or None), shown from `from` up to but not at
    `to`, each box its outline on the 1920x1080 frame as drawn, rising into place included, as if the frame had no
    edge. Whole: still for a tenth of a second or more, INSET inside its view (the whole frame, view None, or one
    half of a split), its outline strong enough to be seen. Loose, anything else (a close shot, the window or the
    camera moving, the window coming, going or quiet): pieces in which the box goes in a straight line, each as
    long as keeps that line within STRAIGHT px of the drawn box, its view the part of the frame (or of its half) the
    window covers over the piece."""
    if not any(getattr(drawings.get(a.member), "screen", None) is not None for a in timeline.tracks if a.kind == "drawing"):
        return []  # nothing to declare, and nothing more to do for a film without a window
    seen: dict[tuple[str, int, int], dict[int, tuple[Box, bool]]] = {}  # (id, half, halves) -> {frame: (box, whole)}
    for i in range(round(timeline.seconds * FPS)):
        t = i / FPS
        aim = camera(timeline, t)
        views: tuple[View, ...] = aim if len(aim) == 2 else (aim,)
        tall = HEIGHT / len(views)
        for a, box, op in scene(timeline, t):
            d = drawings.get(a.member)
            if a.kind != "drawing" or d is None or not isinstance(d.screen, screens.Screen) or op <= SEEN:
                continue
            level = max((_window(t, s, e) for s, e, _, _ in a.points if s - FADE < t < e + FADE), default=0.0)
            strong = outline_step(timeline.look, d.screen.app, a, t, op, level) >= OUTLINE
            rise = RISE * (1 - ease((t - a.enter) / ENTER))
            for j, (cx, cy, z) in enumerate(views):
                b = (WIDTH / 2 + (box[0] - cx) * z, j * tall + tall / 2 + (box[1] + rise - cy) * z, box[2] * z, box[3] * z)
                if not _overlaps(b, (0.0, j * tall, float(WIDTH), tall)):
                    continue
                whole = strong and b[0] >= INSET and b[0] + b[2] <= WIDTH - INSET and b[1] >= j * tall + INSET \
                    and b[1] + b[3] <= (j + 1) * tall - INSET
                seen.setdefault((a.id, j, len(views)), {})[i] = (b, whole)
    out: list[Standing] = []
    for (who, j, n), frames_ in seen.items():
        half: Box = (0.0, j * HEIGHT / n, float(WIDTH), HEIGHT / n)
        view: Box | None = half if n == 2 else None
        idx = sorted(frames_)
        k = 0
        while k < len(idx):  # runs of consecutive frames
            e = k
            while e + 1 < len(idx) and idx[e + 1] == idx[e] + 1:
                e += 1
            run = idx[k:e + 1]

            def box_at(frame_i: int) -> Box:
                return frames_[frame_i][0] if frame_i in frames_ else _ahead(frames_, frame_i)

            loose: list[int] = []
            m = 0
            while m < len(run):  # whole stretches: still, whole and strong for a tenth of a second or more
                q = m
                while q + 1 < len(run) and frames_[run[m]][1] and frames_[run[q + 1]][1] and \
                        max(abs(p - r) for p, r in zip(box_at(run[m]), box_at(run[q + 1]))) <= 1.0:
                    q += 1
                if frames_[run[m]][1] and q - m + 1 >= 3:
                    out.append((who, run[m] / FPS, (run[q] + 1) / FPS, _round_box(box_at(run[m])), view, None))
                else:
                    loose += run[m:q + 1]
                m = q + 1
            for piece in _lines(loose, box_at, half):
                a_f, b_f = piece[0], piece[-1] + 1
                frm, to = box_at(a_f), box_at(b_f)
                still = max(abs(p - r) for p, r in zip(frm, to)) <= 0.05
                x0, y0 = max(min(frm[0], to[0]), half[0]), max(min(frm[1], to[1]), half[1])
                x1 = min(max(frm[0] + frm[2], to[0] + to[2]), half[0] + half[2])
                y1 = min(max(frm[1] + frm[3], to[1] + to[3]), half[1] + half[3])
                out.append((who, a_f / FPS, b_f / FPS, _round_box(frm),
                            _round_box((x0, y0, x1 - x0, y1 - y0)), None if still else _round_box(to)))
            k = e + 1
    return sorted(out, key=lambda e: (e[1], e[0]))


def _luma(c: str) -> float:
    return 0.299 * int(c[1:3], 16) + 0.587 * int(c[3:5], 16) + 0.114 * int(c[5:7], 16)


def outline_step(look: cast.Look, app: str, a: Actor, t: float, op: float, level: float) -> float:
    """Grey levels between the ground and a window's frame as drawn at t (its frame line is the least of what
    stands off the ground at its edge; the body inside it stands off more): faded on a light ground, under its
    veil on a dark one. The ground keeps the look's own colour through every shot."""
    frame = screens.PALETTES[app]["frame"]
    assert isinstance(frame, str)
    if dark(look):  # the frame line, veiled with the window, against the ground
        shown, over_rest, over_all = veils(a, t, op, level, look)
        grey = cast.veil(look.colours["paper"])
        line = cast._mix(cast._mix(frame, grey, over_rest), grey, over_all)
        return shown * abs(_luma(look.colours["paper"]) - _luma(line))
    return op * (1 - (1 - _pointed(look)) * level) * abs(_luma(look.colours["paper"]) - _luma(frame))


def _ahead(frames_: dict[int, tuple[Box, bool]], i: int) -> Box:
    """The box one frame past the last one drawn: where the line it was on puts it."""
    last, before = frames_[i - 1][0], frames_.get(i - 2, frames_[i - 1])[0]
    return (2 * last[0] - before[0], 2 * last[1] - before[1], 2 * last[2] - before[2], 2 * last[3] - before[3])


def _lines(frames_: list[int], box: Callable[[int], Box], half: Box) -> list[list[int]]:
    """Consecutive frames cut into pieces, each as long as a straight line from its first box to the box just past
    its last puts every point of the window seen on a frame of it within STRAIGHT px of where it is drawn."""
    out: list[list[int]] = []
    k = 0
    while k < len(frames_):
        e = k
        while e + 1 < len(frames_) and frames_[e + 1] == frames_[e] + 1 and _straight(frames_[k:e + 2], box, half):
            e += 1
        out.append(frames_[k:e + 1])
        k = e + 1
    return out


def _straight(piece: list[int], box: Callable[[int], Box], half: Box) -> bool:
    a, b = piece[0], piece[-1] + 1
    frm, to = box(a), box(b)
    return all(
        _off(
            (
                frm[0] + (to[0] - frm[0]) * (i - a) / (b - a),
                frm[1] + (to[1] - frm[1]) * (i - a) / (b - a),
                frm[2] + (to[2] - frm[2]) * (i - a) / (b - a),
                frm[3] + (to[3] - frm[3]) * (i - a) / (b - a),
            ),
            box(i),
            half,
        ) <= STRAIGHT
        for i in piece
    )


def _off(said: Box, drawn: Box, half: Box) -> float:
    """How far, in px, a point of the window that can be seen (inside `half`) is put by the declared box from where
    the drawn box has it: what a label read on screen is checked against. A zoom moves the box's edges far past the
    frame much faster than anything that can be read."""
    worst = 0.0
    for k in (0, 1):  # across, then down
        x, w, lo, hi = drawn[k], drawn[k + 2], half[k], half[k] + half[k + 2]
        for edge in (max(x, lo), min(x + w, hi)):  # the seen part's ends, as shares of the drawn box
            u = (edge - x) / w if w else 0.0
            worst = max(worst, abs(said[k] + u * said[k + 2] - edge))
    return worst


# The frame ----------------------------------------------------------------------------------------

def still(timeline: Timeline, k: int) -> tuple[Timeline, int]:
    """Sentence k's still, as (timeline, frame) for `frame`: the picture the sentence leaves behind, at its last
    word or once its own changes have landed if that is later, with its rings still lit and nothing of a later
    sentence begun. Where the film gets there before the next sentence sets off, this is the film's own frame
    but for the rings; where it does not, the frame is drawn from the timeline stopped where the next begins."""
    b, n = timeline.sentences[k][1], round(timeline.seconds * FPS)
    landed, _, started = timeline.rests[k][:3] if timeline.rests else (b, b, b)
    # A later sentence may set off before this one's last change does (its light, a newcomer's entrance, the
    # room made for it): its light is told apart by when it is reached, after these words; the rest by time.
    stop = max(min((r[1] for r in timeline.rests[k + 1:]), default=math.inf), started + 1e-3)
    i = min(max(math.floor(b * FPS + EPS), math.ceil(landed * FPS - 1e-6)), n - 1)
    return timeline.stopped(stop, b, i), i


def _stopped(tl: Timeline, stop: float, b: float, i: int) -> Timeline:
    """The timeline as if the film stopped at `stop`: nothing that would start then or later starts, nothing
    that would end then or later ends, no light reached after `b` changes, and the rings of the sentence that
    ends at `b` stay lit. Typing that runs past `stop` is the sentence's own, finished by frame `i`."""
    on = lambda t: t < stop - 1e-6
    never = lambda t: t if on(t) else math.inf
    f = max(math.ceil(stop * FPS - 1e-6), i + 1) if stop < math.inf else math.inf
    tracks = tuple(dataclasses.replace(
        a, leave=a.leave if on(a.leave - EXIT) else math.inf, moves=tuple(m for m in a.moves if on(m.t0)),
        poses=tuple(p for p in a.poses if on(p[0])) or a.poses[:1],
        values=tuple((s, never(e), v) for s, e, v in a.values if on(s)),
        points=tuple((s, math.inf if e > b else e, p, v) for s, e, p, v in a.points if on(s)),
        light=tuple(x for x in a.light if x[0] <= b and on(x[0] - FOCUS)),
        marks=tuple(x if len(x) == 2 else (x[0], x[1], math.inf if x[2] > b else x[2]) for x in a.marks if on(x[0])),
        typed=tuple(tuple(x if x < f else 10 ** 9 for x in r) for r in a.typed),
        fills=tuple(x for x in a.fills if on(x[0])), away=tuple((s, never(u)) for s, u in a.away if on(s)))
        for a in tl.tracks if on(a.enter))
    return dataclasses.replace(tl, tracks=tracks, camera=tuple(c for c in tl.camera if on(c[0])))


def _frame_base(timeline: Timeline, drawings: dict[str, cast.Drawing], i: int) -> str:
    """Frame i as an SVG document of WIDTH x HEIGHT: the stage through the camera, or through its two
    views, one above the other, each drawing only what it shows."""
    t, look = i / FPS, timeline.look
    seen, aim = scene(timeline, t), camera(timeline, t)
    views: tuple[View, ...] = aim if len(aim) == 2 else (aim,)
    out: list[str] = []
    for j, (cx, cy, z) in enumerate(views):
        tall = HEIGHT / len(views)
        sight = (cx - WIDTH / (2 * z), cy - tall / (2 * z), WIDTH / z, tall / z)  # the stage this view shows
        here = [e for e in seen if len(views) == 1 or _overlaps(e[1], sight)]
        boxes = {a.id: b for a, b, _ in here}
        body = [_link(a, t, boxes[a.ends[0]], boxes[a.ends[1]], look.colours) for a in timeline.tracks
                if a.kind == "link" and len(a.ends) == 2 and a.ends[0] in boxes and a.ends[1] in boxes]  # under what they join
        top: list[str] = []
        taken: list[Box] = []  # values: over everything, so what comes to rest in a member never covers its words;
        for a, box, op in here:  # taken: where parts' words already are, so others step round them
            body.append(_code(a, t, i, box, op, look.colours, look) if a.kind == "code" else
                        _member(a, t, box, op, drawings[a.member], look, boxes, top, sight, taken))
        if len(views) == 2:
            out.append(f'<svg x="0" y="{j * tall:.0f}" width="{WIDTH}" height="{tall:.0f}" viewBox="{sight[0]:.2f} '
                       f'{sight[1]:.2f} {sight[2]:.2f} {sight[3]:.2f}">{"".join(body + top)}</svg>')
        else:
            view = (f'<g transform="translate({WIDTH / 2} {HEIGHT / 2}) scale({z:.4f}) translate({-cx:.2f} {-cy:.2f})">', "</g>") \
                if abs(z - 1) > 1e-4 else ("", "")
            out.append(view[0] + "".join(body + top) + view[1])
    if len(views) == 2:  # the line between the halves
        out.append(f'<rect x="0" y="{HEIGHT / 2 - LINE_MIN:.1f}" width="{WIDTH}" height="{2 * LINE_MIN:.1f}" fill="{look.colours["ink"]}"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
            f'viewBox="0 0 {WIDTH} {HEIGHT}"><rect width="{WIDTH}" height="{HEIGHT}" fill="{look.colours["paper"]}"/>'
            + "".join(out) + "</svg>")


def _member(
    a: Actor,
    t: float,
    box: Box,
    op: float,
    d: cast.Drawing,
    look: cast.Look,
    boxes: dict[str, Box] | None = None,
    top: list[str] | None = None,
    sight: Box | None = None,
    taken: list[Box] | None = None,
) -> str:
    """A drawing placed in its box at the film's one line width, with what it points at, its numbered
    parts, its words in its label, its parts' words beside them, and a value under a member with no label."""
    k = box[2] / d.box[2]
    if d.screen is not None:
        return _screen(a, t, box, op, d, look, k, sight)
    px = max(look.stroke * LINE, LINE_MIN / cast.THIN / (1 - 0.3 * look.wobble))  # scale the drawing, not its line; a thin line too stays visible
    small = min([1.0] + [q.scale for pose in d.poses.values() for q in pose.values()])  # a pose that shrinks a part thins its line
    look = dataclasses.replace(look, stroke=math.ceil(px / k / small / 0.05) * 0.05)
    sh = shifts(a, t, d)
    at = f'translate({box[0]:.2f} {box[1] + RISE * (1 - ease((t - a.enter) / ENTER)):.2f}) scale({k:.4f}) ' \
         f'translate({-d.box[0]:.2f} {-d.box[1]:.2f})'
    point = next(((p, _window(t, s, e)) for s, e, p, v in a.points if s - FADE < t < e + FADE), None)
    rest = op * (1 - (1 - _pointed(look)) * point[1]) if point else op
    words, taken = _label_words(a, t, d) if d.label else None, [] if taken is None else taken
    cut = ""
    if look.fill == "flat" and docked(a, t):  # flat shapes on flat shapes merge: a gap of ground cuts it out
        ground = dataclasses.replace(look, stroke=CUT / k, colours={c: look.colours["paper"] for c in look.colours})
        cut = cast.svg(d, sh, ground).replace('stroke="none"', f'stroke="{look.colours["paper"]}"')
    shown = presence(a, t)
    held = lambda svg, o: _held(svg, o / shown if shown > 0 else 1.0, look)
    out = [f'<g opacity="{rest:.3f}" transform="{at}">{held(cut + cast.svg(d, sh, look, words if words and words[0] else None), rest)}</g>']
    col, under = look.colours, "underline" in look.ways
    if point:
        part, u = point
        family = {part} | {p for p in d.nesting if _under(d, p, part)}
        alone = dataclasses.replace(d, parts={p: f if p in family else "".join(
            f'<g data-part="{c}"/>' for c in cast.PLACE.findall(f)) for p, f in d.parts.items()})  # its shapes only
        x, y, w, h = _extent(d, part)
        lit_words = words if words and words[0] and d.label is not None and d.label[0] in family else None  # the words it covers come with it
        # with the ways the part is drawn whole from the first frame of its pointing, so its words never dip
        # with the rest of the member going quiet under them; without, it eases in as it always did
        ring = (f'<rect x="{box[0] + (x - d.box[0]) * k - 2 * RING:.1f}" y="{box[1] + (y - d.box[1]) * k - 2 * RING:.1f}" '
                f'width="{w * k + 4 * RING:.1f}" height="{h * k + 4 * RING:.1f}" rx="{2.5 * RING}" fill="none" '
                f'stroke="{col["accent"]}" stroke-width="{RING}"/>')
        if not (under and lit_words):  # not the label's words: the stage's own close ring, as without the ways (a
            # value said of the part is underlined on its pill, below, as well)
            if op * u > 0:
                out.append(f'<g opacity="{op * u:.3f}"><g transform="{at}">{cast.svg(alone, sh, look, lit_words)}</g>{ring}</g>')
        else:  # text: the part whole from the first frame of its pointing, so its words never dip, and underlined
            out.append(f'<g opacity="{op:.3f}" transform="{at}">{cast.svg(alone, sh, look, lit_words)}</g>')
            if op * u > 0:
                out.append(f'<g opacity="{op * u:.3f}">{_label_line(a, t, d, box, k, look, f"{a.id}.{part}")}</g>')
    for part, text, u in _part_words(a, t, d):  # over everything, so what comes to rest never covers them
        px = lambda b: (box[0] + (b[0] - d.box[0]) * k, box[1] + (b[1] - d.box[1]) * k, b[2] * k, b[3] * k)
        x, y, w, h = _said(d, part, text, k, any(_overlaps(px(_said(d, part, text, k)), q) for q in taken))
        taken.append(px((x, y, w, h)))
        cx, cy = box[0] + (x + w / 2 - d.box[0]) * k, box[1] + (y - d.box[1]) * k
        pu = max((_window(t, s, e) for s, e, p, _ in a.points if p == part and s - FADE < t < e + FADE), default=0.0)
        o = rest if "strong" in look.ways and point and pu <= 0 else op  # words of a part not pointed at: held back
        pill = held(_pill(cx, cy, text, o * u, col), o) if o * u > 0 else ""
        if under and pu > 0:  # the value said of a part pointed at: underlined
            tw = len(text) * MONO * VALUE_FONT
            pill += _underline(cx - tw / 2, cy + VALUE_FONT * 1.25, tw, LINE_MIN * 2, _seen_accent(look), op * pu,
                               _drawn(a.points, part, t), f"{a.id}.{part}")
        if pill:
            (out if top is None else top).append(pill)
    numbered = [p for p in d.nesting if (m := PIECE.match(p)) and m[2].isdigit()]  # bucket_3, not line_to_s3
    for p in numbered if len(numbered) > 1 else ():  # "bucket three" can be seen to be bucket three
        x, y, w, h = _extent(d, p)
        lit = point is not None and (point[0] == p or bool(look.ways) and any(  # with the ways: every part pointed at
            q == p and s - FADE < t < e + FADE for s, e, q, _ in a.points))
        o = rest if "strong" in look.ways and point and not lit else op  # under strong, held back with the other parts
        num_m = re.search(r"\d+$", p)
        assert num_m is not None
        out.append(held(f'<text x="{box[0] + (x - d.box[0] + w / 2) * k:.1f}" y="{box[1] + (d.box[3] - cast.PAD) * k + NUMBER_FONT:.1f}" '
                   f'font-family="Geist" font-weight="500" font-size="{NUMBER_FONT}" text-anchor="middle" '
                   f'fill="{col["accent"] if lit else col["ink"]}" opacity="{o:.3f}">{num_m[0]}</text>', o))
    for s, e, text in () if d.label else a.values:  # it rides under the member wherever it goes
        if s - FADE < t < e + FADE:
            w = op * _window(t, s, e)
            if w > 0:
                out.append(_pill(box[0] + box[2] / 2, box[1] + box[3] + 14, text, w, col))
    return "".join(out)


def dark(look: cast.Look) -> bool:
    """A ground darker than its ink: a window on it is set back by a veil, not faded (VEIL_QUIET)."""
    return cast.dark(look.colours)


def veils(a: Actor, t: float, op: float, level: float, look: cast.Look) -> tuple[float, float, float]:
    """A window on a dark ground at t: (its opacity, which is only its coming and going; the veil over the rest
    of it while `level` of a field is read; the veil over all of it while it is quiet). `op` is what the scene
    gives it, its presence times its light."""
    shown, strong = presence(a, t), "strong" in look.ways  # strong: veiled to a third of the window's own strength
    quiet = 0.0 if shown <= 0 else min(1.0, max(0.0, (1 - op / shown) / max(1e-6, 1 - look.quiet)))
    return shown, (1 - STRONG_FILL if strong else VEIL_POINTED) * level, (1 - STRONG_FILL if strong else VEIL_QUIET) * quiet


def _pointed(look: cast.Look) -> float:
    """The rest of a member, or of a window, while one of its parts is pointed at: a little quiet (with or without
    the ways: `strong` holds back words, not drawings)."""
    return max(POINTED, look.quiet)


HELD = re.compile(r'<text\b.*?</text>')


def _held(svg: str, g: float, look: cast.Look) -> str:
    """Under `strong`, what is drawn at `g` of its strength (the look's quiet, or the rest of a pointed member): its
    words taken on down to STRONG_TEXT; its drawing stays exactly as without the way. Otherwise as it is."""
    if "strong" not in look.ways or g >= 0.999 or g <= 0:
        return svg
    b = min(1.0, (1 - g) / (1 - _pointed(look)))  # how far it is held back
    m = (1 - b * (1 - STRONG_TEXT)) / g
    return HELD.sub(lambda x: f'<g opacity="{min(1.0, m):.3f}">{x[0]}</g>', svg)


def _drawn(points: Sequence[tuple[float, float, str, str]], part: str, t: float) -> float:
    """How far the underline under a part pointed at has drawn itself at t: from the point's start, over UNDERLINE."""
    return max((ease((t - s) / UNDERLINE) for s, _, p, _ in points if p == part and s <= t + EPS), default=0.0)


def _underline(x: float, y: float, w: float, width: float, colour: str, op: float, u: float, mark: str = "") -> str:
    """`underline`: a thin line in the accent under a text, drawn left to right to u of its length. `mark` names
    what it marks (`who.part`), so lint can tell the point was really marked."""
    if u <= 0 or op <= 0.002 or w <= 0:
        return ""
    return (f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + w * u:.1f}" y2="{y:.1f}" stroke="{colour}" '
            f'stroke-width="{width:.1f}" stroke-linecap="round" opacity="{op:.3f}"' + (f' data-mark="{mark}"' if mark else "") + '/>')


@functools.lru_cache(maxsize=256)
def _accent_on(accent: str, behind: str) -> str:
    """The accent, its lightness moved away from what it is drawn on until it keeps CODE_SEEN (3:1) there."""
    if cast._contrast(accent, behind) >= CODE_SEEN:
        return accent
    l, c, h = cast._lch(accent)
    return cast._nudge(l, c, h, lambda x: cast._contrast(x, behind) >= CODE_SEEN, 1 if cast._lch(behind)[0] < 0.5 else -1)


def _seen_accent(look: cast.Look, behind: str | None = None) -> str:
    return _accent_on(look.colours["accent"], behind or look.colours["paper"])


def _label_line(a: Actor, t: float, d: cast.Drawing, box: Box, k: float, look: cast.Look, mark: str) -> str:
    """The underline under a member's label words, when its pointed part holds the label: under the words the
    sentence said of it where the label shows them ("owl" of "owl 7"), else under all of them, as set."""
    assert d.label is not None
    label = d.label
    name, value, _ = _label_words(a, t, d)
    _, lx, ly, lw, lh = label
    f = _label_font(label, name, value)
    shown = f"{name} {value}".strip()
    part, said = next(((p, v) for s, _, p, v in reversed(a.points) if _in_label(d, p) and s <= t + EPS), (label[0], ""))
    at = re.search(rf"(?<!\S){re.escape(said)}(?!\S)", shown) if said else None
    i0, n = (at.start(), len(said)) if at else (0, len(shown))
    adv = min(cast.MONO * f, cast.FIT * lw / max(1, len(shown)))
    x = box[0] + (lx + lw / 2 - adv * len(shown) / 2 + adv * i0 - d.box[0]) * k
    y = box[1] + (ly + lh / 2 + 0.55 * f - d.box[1]) * k
    behind = re.search(r'fill="(\w+)"', d.parts[label[0]])
    return _underline(x, y, adv * n * k, LINE_MIN * 2, _seen_accent(look, look.colours.get(behind[1]) if behind else None),
                      1.0, _drawn(a.points, part, t), mark)


def _screen(a: Actor, t: float, box: Box, op: float, d: cast.Drawing, look: cast.Look, k: float, sight: Box | None = None) -> str:
    """A screen in its box: the values typed into it so far, the parts pointed at full strength with a
    ring round each, the rest of the window a little quiet. A ring is lit only wholly inside the view."""
    sc = d.screen
    assert isinstance(sc, screens.Screen)
    values: dict[str, tuple[str, float]] = {}
    for s, part, text in a.fills:
        if t >= s - EPS:
            values[part] = (text, min(1.0, max(0.0, (t - s) / TYPE_FIELD)))
    # every part a sentence points at is lit at once: "these two" shows both
    points: dict[str, float] = {}
    for s, e, p, _ in a.points:
        if s - FADE < t < e + FADE:
            points[p] = max(points.get(p, 0.0), _window(t, s, e))
    level = max(points.values(), default=0.0)
    rest = 1 - (1 - _pointed(look)) * level
    at = f'translate({box[0]:.2f} {box[1] + RISE * (1 - ease((t - a.enter) / ENTER)):.2f}) scale({k:.4f})'
    if dark(look):  # set back under a veil of the ground, never faded into it
        op, over_rest, over_all = veils(a, t, op, level, look)
        patch = tuple((x - PATCH, y - PATCH, w + 2 * PATCH, h + 2 * PATCH, u) for p, u in points.items()
                      if u > 0 for x, y, w, h in [_extent(d, p)]) if "strong" in look.ways else ()
        window = screens.svg(sc, values, tuple(points), veil=(cast.veil(look.colours["paper"]), over_rest, over_all), patch=patch)
    else:
        window = screens.svg(sc, values, tuple(points), rest)
    out = [f'<g opacity="{op:.3f}" transform="{at}">{window}</g>']
    view_sight = sight if sight is not None else (0.0, 0.0, float(WIDTH), float(HEIGHT))
    for part, u in points.items():
        x, y, w, h = _extent(d, part)
        r = SCREEN_RING  # the camera comes close to a screen: a drawing's ring would cover the neighbouring rows
        x, y, w, h = box[0] + x * k - r, box[1] + y * k - r, w * k + 2 * r, h * k + 2 * r
        u *= ease(min(x - view_sight[0], y - view_sight[1], view_sight[0] + view_sight[2] - x - w, view_sight[1] + view_sight[3] - y - h) / (4 * r))  # gone over 4 lines' width
        if "underline" in look.ways:  # under the words the field shows now, in place of the ring; a part with no
            body_col = screens.PALETTES[sc.app]["body"]
            assert isinstance(body_col, str)
            ink = _accent_on(look.colours.get("field", look.colours["accent"]), body_col)
            said = screens.words_at(sc, values, part)
            if said is not None:  # a part with no words of its own (a grid, a note) keeps its ring, as without the way
                wx, wy, ww, size = said
                out.append(_underline(box[0] + wx * k, box[1] + (wy + 0.22 * size) * k, ww * k, r, ink, op * u,
                                      _drawn(a.points, part, t), f"{a.id}.{part}"))
                continue
        if op * u > 0:
            out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" fill="none" '
                       f'stroke="{look.colours.get("field", look.colours["accent"])}" stroke-width="{r}" opacity="{op * u:.3f}"/>')  # on the window, not the ground
    return "".join(out)


# Words: what is written on a member ---------------------------------------------------------------

def _in_label(d: cast.Drawing, part: str) -> bool:
    return bool(d.label) and (part == d.label[0] or _under(d, d.label[0], part))


def _strip(name: str, value: str) -> str:
    """A value less the name it repeats: "ant 3" on the card called ant says 3."""
    if value == name or value in name.split():
        return ""
    return value[len(name) + 1:] if value.startswith(name + " ") else value


def _label_words(a: Actor, t: float, d: cast.Drawing) -> tuple[str, str, float]:
    """What a labelled member's label says at t: (name, value, how far the value is in). An instance's
    name stays on it, with its latest value beside; a member without one shows its latest value. Words
    on a member stay as long as it does, until a later value replaces them."""
    s, v = 0.0, ""
    for s1, v1 in sorted([(s, v) for s, _, v in a.values] + [(s, v) for s, _, p, v in a.points if v and _in_label(d, p)]):
        if s1 <= t + EPS and not set(v1.split()) <= set(v.split()):  # words it already shows are not news
            s, v = s1, v1
    name = a.name or ""
    return (name, _strip(name, v), ease((t - s) / FADE)) if name else (v, "", 0.0)


def _part_words(a: Actor, t: float, d: cast.Drawing) -> list[tuple[str, str, float]]:
    """The words a sentence put on a part, (part, words, how far in): there from that sentence on, while
    the member is, until a later value on the same part replaces them."""
    out = {}
    for s, _, p, v in a.points:
        if v and s - FADE < t and not _in_label(d, p):
            out[p] = (p, v, ease((t - s) / FADE))
    return list(out.values())


def _legible(d: cast.Drawing, inst: direction.InstanceName, changes: Sequence[tuple[int, direction.Direction]]) -> float:
    """The least width in px at which a labelled member's words are set at TEXT_MIN: 0 for one with none."""
    said: list[str] = []
    for _, c in changes:
        match c:
            case direction.Pose(who=who, value=value):
                if who == inst and value:
                    said.append(_thin(value))
            case direction.Light(who=who, part=part, value=value):
                if who == inst and value and _in_label(d, part):
                    said.append(_thin(value))
            case (
                direction.Move()
                | direction.Link()
                | direction.Exit()
                | direction.Type()
                | direction.Mark()
                | direction.Hold()
                | direction.Show()
                | direction.Hide()
                | direction.Dim()
                | direction.LightInDiagram()
                | direction.Draw()
                | direction.MoveInDiagram()
                | direction.Tint()
                | direction.Write()
            ):
                pass
            case _ as never:
                assert_never(never)
    name = inst.name or ""
    if d.label is None or not (name or said):
        return 0.0
    label = d.label
    grown = min((math.prod(q.get(p, cast.Shift()).scale for p in [label[0]] + [p for p in d.nesting if _under(d, label[0], p)])
                 for q in d.poses.values()), default=1.0)  # a pose that shrinks the label shrinks its type
    shown = [(name, _strip(name, v)) for v in ["", *said]] if name else [(v, "") for v in said]
    return TEXT_MIN / grown / min(_label_font(label, *w) for w in shown) * d.box[2]


def _label_font(label: tuple[str, float, float, float, float], name: str, value: str) -> float:
    """The smallest type cast._words sets in a label, in drawing units: its sizing, read back."""
    _, _, _, w, h = label
    n1, n2 = max(len(name), 1), len(value)
    def fit(n: int) -> float:
        return cast.FIT * w / (cast.MONO * n)
    if not value:
        return min(0.72 * h, fit(n1))
    side, stack = min(0.72 * h, fit(n1 + 1 + n2)), min(0.5 * h, fit(n1))
    return side if side >= stack else min(0.34 * h, fit(n2), stack)


def _under(d: cast.Drawing, p: str, ancestor: str) -> bool:
    while p:
        p = d.nesting.get(p, "")
        if p == ancestor:
            return True
    return False


def _pill(x: float, y: float, text: str, op: float, col: dict[str, str], above: bool = False, side: bool = False) -> str:
    """A value on a knockout in the ground's own colour, no border: centred under (or over, or beside) a point."""
    w, h = len(text) * MONO * VALUE_FONT + VALUE_FONT, VALUE_FONT * 1.5
    x, y = (x, y - h / 2) if side else (x - w / 2, y - h if above else y)
    return (f'<g opacity="{op:.3f}"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h / 2:.1f}" '
            f'fill="{col["paper"]}"/><text x="{x + w / 2:.1f}" y="{y + h * 0.68:.1f}" font-family="Geist Mono" '
            f'font-weight="500" font-size="{VALUE_FONT}" fill="{col["ink"]}" text-anchor="middle">{escape(text)}</text></g>')


def _link(a: Actor, t: float, p: Box, q: Box, col: dict[str, str]) -> str:
    (ax, ay), (bx, by) = (p[0] + p[2] / 2, p[1] + p[3] / 2), (q[0] + q[2] / 2, q[1] + q[3] / 2)
    dx, dy = bx - ax, by - ay
    n = math.hypot(dx, dy) or 1.0
    clear = lambda b: min((b[2] / 2 + LINK_CLEAR) / abs(dx) if dx else math.inf,
                          (b[3] / 2 + LINK_CLEAR) / abs(dy) if dy else math.inf) * n
    s0, s1 = clear(p), n - clear(q)
    if s1 <= s0:
        return ""
    e = s0 + (s1 - s0) * ease((t - a.enter) / LINK)
    return (f'<line x1="{ax + dx / n * s0:.1f}" y1="{ay + dy / n * s0:.1f}" x2="{ax + dx / n * e:.1f}" '
            f'y2="{ay + dy / n * e:.1f}" stroke="{col["ink"]}" stroke-width="{LINK_WIDTH}" stroke-linecap="round" '
            f'opacity="{ease((a.leave - t) / EXIT) * light(a, t):.3f}"/>')


KEYWORDS = set("def return if elif else for while in not and or class import from as with try except "
               "let const var function fn pub match struct int void None True False null true false".split())
TOKEN = re.compile(r"(#.*|//.*)|(\"[^\"]*\"?|'[^']*'?)|(\b\d+\b)|([A-Za-z_]\w*)|(\s+)|(.)")


def _code(a: Actor, t: float, i: int, box: Box, op: float, col: dict[str, str], look: cast.Look | None = None) -> str:
    """A quiet editor panel: line numbers, the typed part of each line, and a marked line's band.
    Keywords in the accent, strings and numbers in the second accent, comments muted: each in ink when
    its colour would not be seen on the panel. A film's ways: `strong` holds the other lines back while a line is
    marked; `underline` marks the line with a line under its text in place of the band (a line is the least of
    code a sentence can point at)."""
    ways = look.ways if look else ()
    fs = box[3] / (len(a.lines) * CODE_LINE + 2 * CODE_PAD)
    lh, (x, y), pad = fs * CODE_LINE, box[:2], CODE_PAD * fs
    panel = cast._mix(col["paper"], col["ink"], 0.05)
    seen = {k: v if cast._contrast(v, panel) >= CODE_SEEN else col["ink"] for k, v in col.items()}
    out = [f'<g opacity="{op:.3f}"><rect x="{x:.1f}" y="{y:.1f}" width="{box[2]:.1f}" height="{box[3]:.1f}" rx="18" '
           f'fill="{col["ink"]}" fill-opacity="0.05" stroke="{col["muted"]}" stroke-opacity="0.6" stroke-width="{LINE_MIN}"/>']
    marked = None
    for s, r, *end in [m for m in a.marks if m[0] <= t + EPS][-1:]:  # the latest mark; a new one replaces it
        gone = ease((end[0] - t) / FADE) if end else 1.0  # with the ways, it leaves as its sentence ends
        marked = (r, ease((t - s) / FADE) * gone)
        if marked[1] <= 0.001 and end:  # its sentence is over: nothing of it is drawn
            marked = None
            continue
        if "underline" in ways and look is not None:  # under the line's typed text, from its first letter to its last
            text = a.lines[r][:bisect.bisect_right(a.typed[r], i)] if a.typed else a.lines[r]
            lead = len(text) - len(text.lstrip())
            out.append(_underline(x + pad + (CODE_GUTTER + lead) * MONO * fs, y + pad + (r + 1) * lh - 0.12 * lh,
                                  len(text.strip()) * MONO * fs, LINE_MIN * 2, _seen_accent(look), gone, ease((t - s) / UNDERLINE),
                                  f"{a.id}.{r + 1}"))
            continue
        out.append(f'<rect x="{x + 10:.1f}" y="{y + pad + r * lh:.1f}" width="{box[2] - 20:.1f}" height="{lh:.1f}" '
                   f'rx="8" fill="{col["accent"]}" opacity="{MARK * marked[1]:.3f}"/>')
    for r, frames_of in enumerate(a.typed):
        n = bisect.bisect_right(frames_of, i)
        if not n:
            continue
        spans = []
        for m in TOKEN.finditer(a.lines[r][:n]):
            c = (seen["muted"] if m[1] else seen["accent2"] if m[2] or m[3] else
                 seen["accent"] if m[4] in KEYWORDS else col["ink"])
            spans.append(f'<tspan fill="{c}">{escape(m[0])}</tspan>')
        base = y + pad + r * lh + lh * 0.7
        line = (f'<text x="{x + pad:.1f}" y="{base:.1f}" font-family="Geist Mono" font-size="{fs:.1f}" '
                f'fill="{seen["muted"]}">{r + 1}</text><text x="{x + pad + CODE_GUTTER * MONO * fs:.1f}" '
                f'y="{base:.1f}" font-family="Geist Mono" font-size="{fs:.1f}" xml:space="preserve">{"".join(spans)}</text>')
        if "strong" in ways and marked and marked[0] != r:  # the lines around the marked one, held back
            line = f'<g opacity="{1 - marked[1] * (1 - STRONG_TEXT):.3f}">{line}</g>'
        out.append(line)
    if "strong" in ways and look:  # a quiet panel: its words on down to STRONG_TEXT, the panel as without the way
        return _held("".join(out) + "</g>", op / max(presence(a, t), 1e-6), look)
    return "".join(out) + "</g>"


# The seam: figures and cards (pictures/figure.py) draw over the stage, and a chapter without either is the
# stage's alone. The only place the stage knows of them.
from . import figure as _figure
stage, frame, standing = _figure.seam(_stage_base, _frame_base, _standing_base)
