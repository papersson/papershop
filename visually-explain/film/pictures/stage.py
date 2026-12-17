"""The stage: who is on screen, where, in which pose, at every moment of a chapter.

This is where the standards live as defaults (DESIGN.md, "What the stage decides"). `stage` turns a
chapter and its spoken sentences into a timeline of tracks; `frame` draws one moment of it as SVG.
Read top to bottom: the numbers, time, who, where, motion, the moment, the frame.
"""
from __future__ import annotations

import bisect
import dataclasses
import functools
import itertools
import math
import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, assert_never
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
TIGHT_MARGIN = (28.0, 18.0)  # px kept from frame edges when a crowded 48 px beat uses spare margins
TIGHT_GAP = 20.0    # px between cells in a crowded 48 px layout (one row or two rows)
TIGHT_GROW_H = 0.92  # share of frame height a crowded 48 px layout grows short bands into (43 px margins)
REL = {"small": 1.0, "medium": 1.4, "wide": 3.6, "screen": 5.0}  # longest side (a wide member's width), relative: size is
                    # importance; a screen is read, so it takes most of the row
SCREEN_CLOSE = 2.6  # the closest the camera comes to a screen: its type at about 50 px, a field and its neighbours in view
SCREEN_CONTEXT = (90, 120)  # screen units kept around a pointed part, across and down: the field with the ones beside it
SCREEN_RING = 3.0   # px before the camera's zoom: the least line (LINE_MIN), about 7 px seen close
PATCH = 10          # window units round a field pointed at on a dark ground under `strong`: the room a window gives a
                    # row round its words (screens' rows sit 6 out), so the lit body does not start at the first letter
READ = 0.5          # s a field a sentence points at is lit in view, at the least: long enough to find it
SCREEN_TYPE = 18    # px of a screen's body type, at the least: a window's own text is read in its close shot (~50 px)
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
VALUE_FONT = 40     # legacy value pill font size for pre-8 December 2026 films without floor.txt (48 px for new films)
TEXT_MIN = 34       # legacy floor (px at 1080p) kept only so films made before 8 December 2026 render as they did
NUMBER_FONT = 40    # legacy numbered-part digit size for pre-8 December 2026 films without floor.txt (48 px for new films)
FLOOR = 48          # px of font size at 1080p for films made from 8 December 2026 onward (recorded in floor.txt)
FLOOR_FILE = "floor.txt"


def read_floor(root: Path) -> int:
    """The film folder's type floor (px at 1080p) read from `floor.txt`, or TEXT_MIN (34) when absent."""
    path = root / FLOOR_FILE
    if not path.is_file():
        return TEXT_MIN
    raw = path.read_text(encoding="utf-8").strip()
    try:
        val = int(raw)
    except ValueError:
        raise ValueError(f"{path}: expected an integer pixel floor, got {raw!r}") from None
    if val < TEXT_MIN:
        raise ValueError(f"{path}: floor {val} is below the legacy minimum {TEXT_MIN}")
    return val


def _value_font(text_min: int) -> int:
    return max(VALUE_FONT, text_min)


def _number_font(text_min: int) -> int:
    return max(NUMBER_FONT, text_min)


LABEL_SHARE = 2.0 / 3.0  # prompts/drawing.md: label width is at least two thirds of the subject's width
DRAW_MARGIN = 10.0       # cast.brief: subject stays inside 10..W-10 across and 10..H-10 down
_SIZE_ORDER = ("small", "medium", "wide")


def _class_char_limit(size: str, text_min: int) -> int:
    """Max standing-word characters a member of `size` fits at `text_min` px, from layout geometry."""
    cw, ch = cast.CANVAS[size]
    sw = cw - 2.0 * DRAW_MARGIN
    bw = sw + 2.0 * cast.PAD
    bh = ch - 2.0 * DRAW_MARGIN + 2.0 * cast.PAD
    lw = LABEL_SHARE * sw
    px_per_char = (text_min * cast.MONO / cast.FIT) * (bw / lw)
    safe_w, safe_h = WIDTH * SAFE[0], HEIGHT * SAFE[1]
    if size == "small":
        avail_w = safe_w / (3.0 * REL["small"] + 2.0 * GUTTER)
    else:
        avail_w = min(safe_w, safe_h * (bw / bh))
    return int(avail_w // px_per_char)


def max_standing_chars(text_min: int = FLOOR) -> int:
    """Longest standing words any size class can fit at `text_min` px."""
    return _class_char_limit("wide", text_min)


def size_for_words(size: str, words_text: str, text_min: int = FLOOR) -> str | None:
    """Smallest size class >= `size` that fits `words_text` at `text_min` px, or None if no class fits."""
    if size not in _SIZE_ORDER or not words_text or text_min <= TEXT_MIN:
        return size
    n = len(words_text)
    start = _SIZE_ORDER.index(size)
    for candidate in _SIZE_ORDER[start:]:
        if n <= _class_char_limit(candidate, text_min):
            return candidate
    return None


def _effective_size(member: story.Member, need_w: float, text_min: int) -> str:
    """Effective size class for `member` in a `text_min` film: raises too-small classes for standing words."""
    s = member.size
    if text_min <= TEXT_MIN or s not in _SIZE_ORDER:
        return s
    if standing := story.standing_name(member):
        raised = size_for_words(s, standing, text_min)
        if raised is not None:
            s = raised
    if s == "small" and need_w > WIDTH * SAFE[0] / (3.0 * REL["small"] + 2.0 * GUTTER):
        s = "medium"
    return s


CODE_LINE = 1.55    # line height in ems: code read while it is spoken needs air
CODE_PAD = 1.2      # the panel's margin, in ems: the panel keeps its shape at any size, so it can glide and grow
CODE_GUTTER = 3.0   # the line numbers' column, in ems
CODE_SHARE = 0.5    # of the width, at most, a code panel takes beside drawings: the other half is theirs; alone it
                    # fills the frame. Its type is never under TEXT_MIN
CODE_SEEN = 3.0     # a token's colour against the panel, at the least (WCAG large text, which code at 48 px is);
                    # a look whose second accent is a pale body colour sets its numbers in ink
MONO = 0.6          # Geist Mono's advance, in ems
MARK = 0.24         # opacity of a marked line's band
VEIL_QUIET, VEIL_POINTED = cast.VEIL_QUIET, cast.VEIL_POINTED  # a window set back on a dark ground (cast, beside its ring)
RING = 6            # the line around a pointed part, in pixels; it sits this far again outside the part
CUT = 14            # px of ground around a flat member resting in another: the gap of a paper cut-out
LINK_WIDTH, LINK_CLEAR = 6, 22  # a link's line, and how far short of each member's box it stops


type Box = tuple[float, float, float, float]
type _Pt = tuple[float, float]
type _Seg = tuple[_Pt, _Pt]
type PosePoint = tuple[float, float, float]  # centre x, centre y, width
type View = tuple[float, float, float]  # centre x, centre y, zoom
type Aim = View | tuple[View, View]  # single view, or two halves of a split
type Rest = tuple[float, float, float, tuple[float, str]]  # (landed, begun, started, (when, what))
type Mark = tuple[float, int] | tuple[float, int, float]
type Standing = tuple[str, float, float, Box, Box | None, Box | None]


@dataclass(frozen=True, order=True)
class Shortfall:
    """One 48 px layout shortfall accepted in a beat: words laid out between TEXT_MIN (34) and text_min (48)."""
    beat: int
    member: str
    size: int
    reason: str


def shortfall_refusals(shortfalls: Sequence[Shortfall]) -> tuple[story.Refusal, ...]:
    """Convert accepted layout shortfalls into `unreadable_text` refusals for `attempts.jsonl`."""
    return tuple(story.Refusal(sf.beat, sf.reason, "unreadable_text") for sf in shortfalls)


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
    text_min: int = dataclasses.field(default=TEXT_MIN, repr=False)
    shortfalls: tuple[Shortfall, ...] = dataclasses.field(default=(), repr=False, compare=False)
    cues: tuple[tuple[float, ...], ...] = dataclasses.field(default=(), repr=False, compare=False)
    hold_spans: tuple[tuple[float, float], ...] = dataclasses.field(default=(), repr=False, compare=False)  # `hold` sentences (nothing held back)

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
    row_outside: frozenset[str] = dataclasses.field(default=frozenset(), repr=False, compare=False)
    is_screen: bool = dataclasses.field(default=False, repr=False, compare=False)
    grow_slack: tuple[float, float, float, float] | None = dataclasses.field(default=None, repr=False, compare=False)
    code_cols: int | None = dataclasses.field(default=None, repr=False, compare=False)  # code: wrap column width when wrapped
    value_ends: tuple[tuple[float, float], ...] = dataclasses.field(default=(), repr=False, compare=False)  # (value start, writing sentence end + FADE)


@dataclass
class _Track:
    moves: list[Move] = dataclasses.field(default_factory=list)
    poses: list[tuple[float, str, str]] = dataclasses.field(default_factory=list)
    values: list[tuple[float, float, str]] = dataclasses.field(default_factory=list)
    points: list[tuple[float, float, str, str]] = dataclasses.field(default_factory=list)
    typed: tuple[tuple[int, ...], ...] | None = None
    marks: list[Mark] = dataclasses.field(default_factory=list)
    fills: list[tuple[float, str, str]] = dataclasses.field(default_factory=list)
    value_ends: list[tuple[float, float]] = dataclasses.field(default_factory=list)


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


def travel_time(distance: float) -> float:
    """Seconds for a distance in 1080p pixels; equal distance ratios add equal time.

    The two observed boundaries are 120 px / .45 s and 1000 px / 1.8 s.
    Clamp outside them rather than extrapolating a taste we have not tested.
    """
    return 0.45 + 1.35 * math.log(max(120.0, min(1000.0, distance)) / 120.0) / math.log(1000 / 120)


def travel_start(cue: float, available: float, distance: float, slow: bool = False) -> float:
    """An arrival deadline wins over preferred duration; never borrow unrevealed time."""
    return min(cue, max(available, cue - travel_time(distance) * (2 if slow else 1)))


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


@dataclass(frozen=True)
class _PartBox:
    """An empty closed box inside a drawing part that can hold a value centred inside it."""
    box: Box
    shape_idx: int
    fill: str
    is_sole: bool
    is_rect: bool = False


@dataclass(frozen=True)
class _BoxedPlacement:
    """Placement decision for one active part value on a drawing."""
    part: str
    text: str
    u: float
    box: _PartBox | None
    inside: bool
    font_local: float
    grown: bool = False
    unfit: bool = False
    extra_overrides: tuple[tuple[str, int, Box], ...] = ()


def _point_in_poly(px: float, py: float, pts: Sequence[tuple[float, float]]) -> bool:
    inside = False
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        if (y0 > py) != (y1 > py):
            denom = y1 - y0
            if denom != 0.0 and px < x0 + (py - y0) * (x1 - x0) / denom:
                inside = not inside
    return inside


def _sample_arc_py(
    x0: float,
    y0: float,
    rx: float,
    ry: float,
    phi_deg: float,
    large: bool,
    sweep: bool,
    x1: float,
    y1: float,
    steps: int = 8,
) -> list[tuple[float, float]]:
    if rx == 0.0 or ry == 0.0 or (x0 == x1 and y0 == y1):
        return [(x1, y1)]
    phi = math.radians(phi_deg)
    cp, sp = math.cos(phi), math.sin(phi)
    dx2, dy2 = (x0 - x1) / 2.0, (y0 - y1) / 2.0
    x1p = cp * dx2 + sp * dy2
    y1p = -sp * dx2 + cp * dy2
    rx, ry = abs(rx), abs(ry)
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1.0:
        s_lam = math.sqrt(lam)
        rx *= s_lam
        ry *= s_lam
    rx2, ry2 = rx * rx, ry * ry
    x1p2, y1p2 = x1p * x1p, y1p * y1p
    num = max(0.0, rx2 * ry2 - rx2 * y1p2 - ry2 * x1p2)
    den = rx2 * y1p2 + ry2 * x1p2
    coef = math.sqrt(num / den) if den > 0.0 else 0.0
    if large == sweep:
        coef = -coef
    cxp = coef * rx * y1p / ry
    cyp = -coef * ry * x1p / rx
    mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    cx = cp * cxp - sp * cyp + mx
    cy = sp * cxp + cp * cyp + my
    t0 = math.atan2((y1p - cyp) / ry, (x1p - cxp) / rx)
    t1 = math.atan2((-y1p - cyp) / ry, (-x1p - cxp) / rx)
    dt = (t1 - t0) % (2.0 * math.pi)
    if not sweep:
        dt = -((t0 - t1) % (2.0 * math.pi))
    out: list[tuple[float, float]] = []
    for k in range(1, steps + 1):
        ang = t0 + dt * (k / steps)
        ca, sa = math.cos(ang), math.sin(ang)
        out.append((cx + cp * rx * ca - sp * ry * sa, cy + sp * rx * ca + cp * ry * sa))
    return out


def _closed_box_path(d_attr: str) -> Box | None:
    """Bounding box of a single closed pill/rounded-box SVG path, or None if not a closed box path."""
    s = d_attr.strip()
    if not s or s[0] not in "Mm" or s[-1] not in "Zz":
        return None
    if len(re.findall(r"[Mm]", s)) != 1 or len(re.findall(r"[Zz]", s)) != 1:
        return None
    toks = cast.PATH.findall(s)
    if not toks:
        return None
    heads = [i for i, tok in enumerate(toks) if tok.isalpha()]
    pts: list[tuple[float, float]] = []
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0
    ctrl_x, ctrl_y = 0.0, 0.0
    prev_cmd = ""
    for i, j in zip(heads, [*heads[1:], len(toks)]):
        cmd = toks[i]
        up = cmd.upper()
        arity = cast.ARITY.get(up, -1)
        if arity < 0:
            return None
        try:
            vals = [float(v) for v in toks[i + 1:j]]
        except ValueError:
            return None
        if arity == 0:
            if vals:
                return None
            if up == "Z":
                cx, cy = sx, sy
                prev_cmd = up
            continue
        if not vals or len(vals) % arity != 0:
            return None
        rel = cmd.islower()
        for g in range(0, len(vals), arity):
            ox, oy = (cx, cy) if rel else (0.0, 0.0)
            if up == "M":
                nx, ny = ox + vals[g], oy + vals[g + 1]
                if g == 0:
                    sx, sy = nx, ny
                pts.append((nx, ny))
                cx, cy = nx, ny
            elif up == "L":
                nx, ny = ox + vals[g], oy + vals[g + 1]
                pts.append((nx, ny))
                cx, cy = nx, ny
            elif up == "H":
                nx = ox + vals[g]
                pts.append((nx, cy))
                cx = nx
            elif up == "V":
                ny = oy + vals[g]
                pts.append((cx, ny))
                cy = ny
            elif up == "Q":
                qx, qy = ox + vals[g], oy + vals[g + 1]
                nx, ny = ox + vals[g + 2], oy + vals[g + 3]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * cx + 2.0 * u * step * qx + step * step * nx,
                        u * u * cy + 2.0 * u * step * qy + step * step * ny,
                    ))
                ctrl_x, ctrl_y = qx, qy
                cx, cy = nx, ny
            elif up == "T":
                qx, qy = (2.0 * cx - ctrl_x, 2.0 * cy - ctrl_y) if prev_cmd in ("Q", "T") else (cx, cy)
                nx, ny = ox + vals[g], oy + vals[g + 1]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * cx + 2.0 * u * step * qx + step * step * nx,
                        u * u * cy + 2.0 * u * step * qy + step * step * ny,
                    ))
                ctrl_x, ctrl_y = qx, qy
                cx, cy = nx, ny
            elif up == "C":
                c1x, c1y = ox + vals[g], oy + vals[g + 1]
                c2x, c2y = ox + vals[g + 2], oy + vals[g + 3]
                nx, ny = ox + vals[g + 4], oy + vals[g + 5]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * u * cx + 3.0 * u * u * step * c1x + 3.0 * u * step * step * c2x + step * step * step * nx,
                        u * u * u * cy + 3.0 * u * u * step * c1y + 3.0 * u * step * step * c2y + step * step * step * ny,
                    ))
                ctrl_x, ctrl_y = c2x, c2y
                cx, cy = nx, ny
            elif up == "S":
                c1x, c1y = (2.0 * cx - ctrl_x, 2.0 * cy - ctrl_y) if prev_cmd in ("C", "S") else (cx, cy)
                c2x, c2y = ox + vals[g], oy + vals[g + 1]
                nx, ny = ox + vals[g + 2], oy + vals[g + 3]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * u * cx + 3.0 * u * u * step * c1x + 3.0 * u * step * step * c2x + step * step * step * nx,
                        u * u * u * cy + 3.0 * u * u * step * c1y + 3.0 * u * step * step * c2y + step * step * step * ny,
                    ))
                ctrl_x, ctrl_y = c2x, c2y
                cx, cy = nx, ny
            elif up == "A":
                rx, ry, phi_deg, flg_l, flg_s = vals[g], vals[g + 1], vals[g + 2], vals[g + 3], vals[g + 4]
                nx, ny = ox + vals[g + 5], oy + vals[g + 6]
                pts.extend(_sample_arc_py(cx, cy, rx, ry, phi_deg, bool(flg_l), bool(flg_s), nx, ny))
                cx, cy = nx, ny
            prev_cmd = up
    if len(pts) < 3:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    w, h = max_x - min_x, max_y - min_y
    if w <= 0.0 or h <= 0.0:
        return None
    area2 = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        area2 += x0 * y1 - x1 * y0
    if abs(area2) * 0.5 / (w * h) < 0.76:
        return None
    # Verify the inner 70% box corners lie inside the closed contour (rejects concave/notched shapes).
    for ix, iy in (
        (min_x + 0.15 * w, min_y + 0.15 * h),
        (max_x - 0.15 * w, min_y + 0.15 * h),
        (max_x - 0.15 * w, max_y - 0.15 * h),
        (min_x + 0.15 * w, max_y - 0.15 * h),
    ):
        if not _point_in_poly(ix, iy, pts):
            return None
    return (min_x, min_y, w, h)


def _elem_bbox(tag: str, at: dict[str, str]) -> Box | None:
    """Axis-aligned bounding box of a single compiled drawing element in drawing units."""
    nums_tr = [float(v) for v in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", at.get("transform", ""))]
    m: _Affine = (
        (nums_tr[0], nums_tr[1], nums_tr[2], nums_tr[3], nums_tr[4], nums_tr[5])
        if len(nums_tr) == 6
        else (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    )
    f = lambda k: float(at.get(k, "0") or "0")
    if tag == "rect":
        x, y, w, h = f("x"), f("y"), f("width"), f("height")
        xy = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    elif tag == "ellipse":
        cx, cy, rx, ry = f("cx"), f("cy"), f("rx"), f("ry")
        xy = [(cx - rx, cy - ry), (cx + rx, cy - ry), (cx + rx, cy + ry), (cx - rx, cy + ry)]
    else:
        raw_coords = at.get("points", "") + " " + re.sub(r"[Aa][^A-Za-z]*", " ", at.get("d", "")).translate(
            str.maketrans("MLCQSTZHVmlcqstzhv", " " * 18)
        )
        v = [float(val) for val in re.findall(r"-?\d*\.?\d+", raw_coords)]
        xy = list(zip(v[0::2], v[1::2]))
    if not xy:
        return None
    tpts = [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x, y in xy]
    xs = [p[0] for p in tpts]
    ys = [p[1] for p in tpts]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


@functools.lru_cache(maxsize=512)
def _part_box_from_frag(frag: str) -> _PartBox | None:
    """Detect an empty closed box (a rect or closed pill path holding no other shape) in a leaf part fragment."""
    if not frag or cast.PLACE.search(frag) is not None:
        return None
    raw_elems = re.findall(r"<(\w+) ([^>]*?)/>", frag)
    if not raw_elems:
        return None
    bboxes: list[Box | None] = []
    cands: list[tuple[int, Box, str, bool]] = []
    for idx, (tag, attrs) in enumerate(raw_elems):
        at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
        bboxes.append(_elem_bbox(tag, at))
        if "transform" in at:
            continue
        if tag == "rect":
            bx = float(at.get("x", "0") or "0")
            by = float(at.get("y", "0") or "0")
            bw = float(at.get("width", "0") or "0")
            bh = float(at.get("height", "0") or "0")
            if bw > 0.0 and bh > 0.0:
                cands.append((idx, (bx, by, bw, bh), at.get("fill", "none"), True))
        elif tag == "path":
            pbox = _closed_box_path(at.get("d", ""))
            if pbox is not None:
                cands.append((idx, pbox, at.get("fill", "none"), False))
    if len(raw_elems) == 1:
        if len(cands) == 1:
            idx0, box0, fill0, is_rect0 = cands[0]
            if box0[2] >= 8.0 and box0[3] >= 6.0:
                return _PartBox(box=box0, shape_idx=idx0, fill=fill0, is_sole=True, is_rect=is_rect0)
        return None

    # Multi-shape leaf part (e.g. a chain entry card with an inner empty field box, or a result/output
    # box with a connector arrow pointing into it): look for a unique empty box with no other shape
    # overlapping its interior, either enclosed by an outer frame or forming the main body of the part.
    valid_bs = [b for b in bboxes if b is not None]
    if valid_bs:
        ux0 = min(b[0] for b in valid_bs)
        uy0 = min(b[1] for b in valid_bs)
        ux1 = max(b[0] + b[2] for b in valid_bs)
        uy1 = max(b[1] + b[3] for b in valid_bs)
        part_area = max((ux1 - ux0) * (uy1 - uy0), 1.0)
    else:
        part_area = 1.0
    qualifying: list[_PartBox] = []
    for idx, (bx, by, bw, bh), fill, is_rect in cands:
        if bw < 24.0 or bh < 12.0 or bw < bh:
            continue
        inner: Box = (bx + 0.5, by + 0.5, bw - 1.0, bh - 1.0)
        has_enclosing = False
        blocked = False
        for j, ob in enumerate(bboxes):
            if j == idx or ob is None:
                continue
            ox, oy, ow, oh = ob
            if ox <= bx - 0.5 and oy <= by - 0.5 and ox + ow >= bx + bw + 0.5 and oy + oh >= by + bh + 0.5:
                has_enclosing = True
                continue
            if _overlaps(inner, ob):
                blocked = True
                break
        if not blocked and (has_enclosing or bw * bh >= 0.35 * part_area):
            qualifying.append(_PartBox(box=(bx, by, bw, bh), shape_idx=idx, fill=fill, is_sole=False, is_rect=is_rect))
    return qualifying[0] if len(qualifying) == 1 else None


def _part_box(d: cast.Drawing, part: str) -> _PartBox | None:
    """Return the empty closed box drawn for `part` (holding no other shape and no label), or None."""
    if d.screen is not None or not part or part not in d.parts:
        return None
    if _in_label(d, part):
        return None
    return _part_box_from_frag(d.parts[part])


def _box_font_size(box: Box, text: str) -> float:
    """Font size in drawing units for `text` centred inside `box` with the stage's usual inner margin."""
    _, _, bw, bh = box
    return min(0.72 * bh, cast.FIT * bw / (cast.MONO * max(len(text), 1)))


def _part_pose_scale(d: cast.Drawing, sh: dict[str, cast.Shift], part: str) -> float:
    """Cumulative pose scale applied to `part` via its nesting chain."""
    sc = 1.0
    cur = part
    while cur:
        sc *= abs(sh.get(cur, cast.Shift()).scale)
        cur = d.nesting.get(cur, "")
    return sc


def _numbered_parts(d: cast.Drawing) -> list[str]:
    """Parts of `d` drawn with automatic index digits beneath them (two or more numeric-suffix parts)."""
    numbered = [p for p in d.nesting if (m := PIECE.match(p)) and m[2].isdigit()]
    return numbered if len(numbered) > 1 else []


def _shown_numbered_parts(d: cast.Drawing, k: float, text_min: int = TEXT_MIN) -> list[str]:
    """Numbered parts of `d` whose automatic digits are drawn at scale `k`.

    In legacy films (`text_min <= TEXT_MIN`), every numbered part (when there are two or more) gets
    its digit, byte-for-byte unchanged. In 48 px films (`text_min > TEXT_MIN`), when `d`'s own
    digits cannot all be set apart from each other at the floor size at scale `k`, none of `d`'s
    digits are drawn.
    """
    numbered = _numbered_parts(d)
    if not numbered:
        return []
    if text_min <= TEXT_MIN:
        return numbered
    if k <= 0.0:
        return []
    number_font = _number_font(text_min)
    spans: list[tuple[float, float]] = []
    for p in numbered:
        nx, _, nw, _ = _extent(d, p)
        num_m = re.search(r"\d+$", p)
        if num_m is None:
            continue
        cx = (nx + nw / 2.0) * k
        tw = len(num_m[0]) * MONO * number_font
        spans.append((cx - tw / 2.0, cx + tw / 2.0))
    spans.sort()
    for idx in range(len(spans) - 1):
        if spans[idx][1] + 2.0 > spans[idx + 1][0]:
            return []
    return numbered


def _number_digit_boxes(
    d: cast.Drawing,
    k: float,
    number_font: int,
    *,
    text_min: int = TEXT_MIN,
) -> list[tuple[str, Box]]:
    """Drawing-unit text boxes of automatic digits under numbered parts of `d` at scale `k`."""
    numbered = _shown_numbered_parts(d, k, text_min)
    if not numbered or k <= 0.0:
        return []
    out: list[tuple[str, Box]] = []
    dy = d.box[1] + (d.box[3] - cast.PAD) + 0.28 * number_font / k
    dh = 0.8 * number_font / k
    for p in numbered:
        nx, _, nw, _ = _extent(d, p)
        num_m = re.search(r"\d+$", p)
        if num_m is None:
            continue
        dw = len(num_m[0]) * MONO * number_font / k
        out.append((p, (nx + nw / 2.0 - dw / 2.0, dy, dw, dh)))
    return out


def _part_column_width(d: cast.Drawing, part: str, numbered: Sequence[str]) -> float:
    """Horizontal column span (drawing units) of numbered `part` among its horizontal siblings."""
    px, _, pw, _ = _extent(d, part)
    cx = px + pw / 2.0
    xs = sorted(e[0] + e[2] / 2.0 for p in numbered for e in [_extent(d, p)])
    lefts = [xv for xv in xs if xv < cx - 1e-3]
    rights = [xv for xv in xs if xv > cx + 1e-3]
    pitches: list[float] = []
    if lefts:
        pitches.append(cx - lefts[-1])
    if rights:
        pitches.append(rights[0] - cx)
    return min(pitches) if pitches else pw


def _inside_box_clear_of_digits(
    d: cast.Drawing,
    part: str,
    pb: _PartBox,
    f_local: float,
    text: str,
    box: Box | None,
    k: float,
    sh: dict[str, cast.Shift] | None,
    rise: float,
    number_font: int,
    *,
    text_min: int = TEXT_MIN,
) -> bool:
    """Whether inside-box text for `part` stays clear of every numbered-part digit on `d`."""
    digit_boxes_d = [db for _, db in _number_digit_boxes(d, k, number_font, text_min=text_min)]
    if not digit_boxes_d:
        return True
    bx_p, by_p, bw_p, bh_p = pb.box
    tw_pv = len(text) * cast.MONO * f_local
    lbox_pv: Box = (
        bx_p + bw_p / 2.0 - tw_pv / 2.0,
        by_p + bh_p / 2.0 + 0.36 * f_local - 0.72 * f_local,
        tw_pv,
        0.8 * f_local,
    )
    if box is None:
        return not any(_box_overlaps_pad(lbox_pv, db, 2.0 / k) for db in digit_boxes_d)
    chain_pv: list[str] = []
    cur_pv = part
    while cur_pv:
        chain_pv.append(cur_pv)
        cur_pv = d.nesting.get(cur_pv, "")
    chain_pv.reverse()
    m_pv: _Affine = (k, 0.0, 0.0, k, box[0] - d.box[0] * k, box[1] + rise - d.box[1] * k)
    sh_map = sh or {}
    for pid_pv in chain_pv:
        m_pv = _mul_affine(m_pv, _shift_matrix(sh_map.get(pid_pv, cast.Shift()), d.pivots[pid_pv]))
    sb_pv = _transform_box(m_pv, lbox_pv)
    return not any(
        _box_overlaps_pad(
            sb_pv,
            (box[0] + (db[0] - d.box[0]) * k, box[1] + (db[1] - d.box[1]) * k, db[2] * k, db[3] * k),
            2.0,
        )
        for db in digit_boxes_d
    )


@functools.lru_cache(maxsize=512)
def _part_rows_cached(
    parts_items: tuple[tuple[str, str], ...],
    nesting_items: tuple[tuple[str, str], ...],
    label_part: str | None,
) -> tuple[tuple[str, ...], ...]:
    """Horizontal rows of sibling parts (numbered or unnumbered boxes lined up in a row)."""
    parts_map = dict(parts_items)
    nesting_map = dict(nesting_items)
    d = cast.Drawing(
        "",
        (0.0, 0.0, 1.0, 1.0),
        parts_map,
        {p: (0.0, 0.0) for p in parts_map},
        nesting_map,
        {},
        (label_part, 0.0, 0.0, 1.0, 1.0) if label_part is not None else None,
    )
    numbered_set = frozenset(_numbered_parts(d))
    by_parent: dict[str, list[str]] = {}
    all_by_parent: dict[str, list[str]] = {}
    box_of: dict[str, Box] = {}
    for p, parent in nesting_map.items():
        if not p or p not in parts_map:
            continue
        all_by_parent.setdefault(parent, []).append(p)
        if _in_label(d, p):
            continue
        pb = _part_box_from_frag(parts_map[p])
        if p in numbered_set or pb is not None:
            by_parent.setdefault(parent, []).append(p)
            box_of[p] = pb.box if pb is not None else _extent(d, p)

    rows: list[tuple[str, ...]] = []
    for parent, cands in by_parent.items():
        if len(cands) < 2:
            continue

        def _aligned(pa: str, pb_id: str) -> bool:
            ba, bb = box_of[pa], box_of[pb_id]
            ov_y = min(ba[1] + ba[3], bb[1] + bb[3]) - max(ba[1], bb[1])
            if ov_y < 0.5 * min(ba[3], bb[3]):
                return False
            cya, cyb = ba[1] + ba[3] / 2.0, bb[1] + bb[3] / 2.0
            return abs(cya - cyb) <= 0.35 * max(ba[3], bb[3])

        visited: set[str] = set()
        for start in cands:
            if start in visited:
                continue
            comp: list[str] = []
            stack = [start]
            visited.add(start)
            while stack:
                cur = stack.pop()
                comp.append(cur)
                for nxt in cands:
                    if nxt not in visited and _aligned(cur, nxt):
                        visited.add(nxt)
                        stack.append(nxt)
            if len(comp) < 2:
                continue
            comp.sort(key=lambda pid: (box_of[pid][0] + box_of[pid][2] / 2.0, pid))
            ok_horiz = True
            for i in range(len(comp) - 1):
                ba, bb = box_of[comp[i]], box_of[comp[i + 1]]
                if min(ba[0] + ba[2], bb[0] + bb[2]) - max(ba[0], bb[0]) > 2.0:
                    ok_horiz = False
                    break
                if (bb[0] + bb[2] / 2.0) <= (ba[0] + ba[2] / 2.0) + 1e-3:
                    ok_horiz = False
                    break
            if not ok_horiz:
                continue
            comp_set = set(comp)
            non_row_sibs = [
                _extent(d, q)
                for q in all_by_parent.get(parent, ())
                if q not in comp_set
            ]
            seg: list[str] = [comp[0]]
            for i in range(len(comp) - 1):
                ba, bb = box_of[comp[i]], box_of[comp[i + 1]]
                split = False
                for eq in non_row_sibs:
                    q_cx = eq[0] + eq[2] / 2.0
                    if ba[0] + ba[2] - 1.0 < q_cx < bb[0] + 1.0:
                        if min(eq[1] + eq[3], max(ba[1] + ba[3], bb[1] + bb[3])) - max(eq[1], min(ba[1], bb[1])) > 0.0:
                            split = True
                            break
                if split:
                    if len(seg) >= 2:
                        rows.append(tuple(seg))
                    seg = [comp[i + 1]]
                else:
                    seg.append(comp[i + 1])
            if len(seg) >= 2:
                rows.append(tuple(seg))
    rows.sort(key=lambda r: (min(box_of[p][1] for p in r), r))
    return tuple(rows)


def _part_rows(d: cast.Drawing) -> tuple[tuple[str, ...], ...]:
    """Horizontal rows of sibling parts on `d` (numbered or unnumbered boxes in a line)."""
    if d.screen is not None or not d.nesting:
        return ()
    label_part = d.label[0] if d.label is not None else None
    return _part_rows_cached(tuple(sorted(d.parts.items())), tuple(sorted(d.nesting.items())), label_part)


def _part_row(d: cast.Drawing, part: str) -> tuple[str, ...]:
    """The horizontal sibling row containing `part`, or `()` if `part` is not in a row."""
    for row in _part_rows(d):
        if part in row:
            return row
    return ()


def _numbered_rows(d: cast.Drawing) -> tuple[tuple[str, ...], ...]:
    """Horizontal rows whose parts are all numbered parts (words-above-a-row-of-slots exception)."""
    numbered_set = frozenset(_numbered_parts(d))
    if not numbered_set:
        return ()
    return tuple(row for row in _part_rows(d) if all(p in numbered_set for p in row))


def _numbered_row(d: cast.Drawing, part: str) -> tuple[str, ...]:
    """The numbered-part horizontal row containing `part`, or `()` if none."""
    for row in _numbered_rows(d):
        if part in row:
            return row
    return ()


def _is_cell_part(d: cast.Drawing, part: str) -> bool:
    """Whether `part` is a box-like cell (not in a row of numbered parts) whose value must sit inside it."""
    return _part_box(d, part) is not None and not _numbered_row(d, part)


def _row_outside_parts(
    d: cast.Drawing,
    part_values: Sequence[tuple[str, str]],
    k: float,
    text_min: int,
    number_font: int,
    *,
    pose_scales: dict[str, float] | None = None,
    box: Box | None = None,
    sh: dict[str, cast.Shift] | None = None,
    rise: float = 0.0,
) -> frozenset[str]:
    """Numbered-row parts forced outside because at least one value written to that numbered row
    does not fit inside at `text_min`."""
    if text_min <= TEXT_MIN or d.screen is not None or k <= 0.0 or not part_values:
        return frozenset()
    rows = _numbered_rows(d)
    if not rows:
        return frozenset()
    numbered = _numbered_parts(d)
    out: set[str] = set()
    for row in rows:
        row_set = frozenset(row)
        vals = [(p, txt) for p, txt in part_values if txt and p in row_set]
        if not vals:
            continue
        any_outside = False
        for p, txt in vals:
            pb = _part_box(d, p)
            if pb is None:
                any_outside = True
                break
            f_loc = _box_font_size(pb.box, txt)
            p_sc = pose_scales.get(p, 1.0) if pose_scales is not None else 1.0
            if f_loc * k * p_sc < text_min - 1e-6:
                any_outside = True
                break
            if p in numbered and not _inside_box_clear_of_digits(
                d, p, pb, f_loc, txt, box, k, sh, rise, number_font, text_min=text_min,
            ):
                any_outside = True
                break
        if any_outside:
            out.update(row)
    return frozenset(out)


def _actor_row_outside(
    d: cast.Drawing,
    home: Box,
    moves: Sequence[Move],
    poses: Sequence[tuple[float, str, str]],
    points: Sequence[tuple[float, float, str, str]],
    text_min: int,
) -> frozenset[str]:
    """Chapter-wide numbered-row placement decision for an actor: if any value written to a row of
    numbered parts in the chapter cannot fit inside its box at any width/pose scale the actor holds
    while that value is active, all values on that numbered row go outside."""
    if text_min <= TEXT_MIN or d.screen is not None or d.box[2] <= 0.0:
        return frozenset()
    val_events = [(s, p, v) for s, _, p, v in points if v and not _in_label_value(d, p, text_min)]
    if not val_events or not _numbered_rows(d):
        return frozenset()

    def _width_at(t: float) -> float:
        w = home[2]
        for m in moves:
            if t < m.t0:
                break
            u = ease((t - m.t0) / (m.t1 - m.t0)) if m.t1 > m.t0 else 1.0
            w = m.a[2] + (m.b[2] - m.a[2]) * u
        return w

    first_val_t = min(s for s, _, _ in val_events)
    active_widths = [w for w in (_width_at(s) for s, _, _ in val_events) if w > 0.0]
    active_widths.extend(m.b[2] for m in moves if m.b[2] > 0.0 and m.t1 >= first_val_t - FADE)
    if not active_widths and home[2] > 0.0:
        active_widths.append(home[2])
    if not active_widths:
        return frozenset()
    min_k = min(active_widths) / d.box[2]
    pose_names: set[str] = set()
    for _, frm, to in poses:
        pose_names.add(frm)
        pose_names.add(to)
    all_vals = [(p, v) for _, p, v in val_events]
    min_scales: dict[str, float] = {}
    for p, _ in all_vals:
        if p in min_scales:
            continue
        scales = [
            _part_pose_scale(d, d.poses.get(pn, {}), p)
            for pn in pose_names
            if _part_opacity(d, pn, p) > 1e-6
        ]
        min_scales[p] = min(scales) if scales else 1.0
    return _row_outside_parts(
        d, all_vals, min_k, text_min, _number_font(text_min), pose_scales=min_scales,
    )


def _part_affine(d: cast.Drawing, part: str, sh: dict[str, cast.Shift] | None) -> _Affine:
    """Cumulative pose affine matrix of `part` in root drawing coordinates."""
    m: _Affine = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    if sh is None or not sh or not part:
        return m
    chain_p: list[str] = []
    cur = part
    while cur:
        chain_p.append(cur)
        cur = d.nesting.get(cur, "")
    chain_p.reverse()
    for pid in chain_p:
        m = _mul_affine(m, _shift_matrix(sh.get(pid, cast.Shift()), d.pivots[pid]))
    return m


def _part_pose_turn(d: cast.Drawing, sh: dict[str, cast.Shift] | None, part: str) -> float:
    """Sum of absolute pose rotations along `part`'s nesting chain."""
    if sh is None or not sh:
        return 0.0
    total = 0.0
    cur = part
    while cur:
        total += abs(sh.get(cur, cast.Shift()).turn)
        cur = d.nesting.get(cur, "")
    return total


def _grow_part_box(
    d: cast.Drawing,
    part: str,
    pb: _PartBox,
    text: str,
    k: float,
    p_scale: float,
    text_min: int,
    *,
    box: Box | None = None,
    sh: dict[str, cast.Shift] | None = None,
    rise: float = 0.0,
) -> Box | None:
    """Grow a non-row box-like rect part in drawing space to hold `text` at `text_min` px where there
    is room inside `d.box` (and any enclosing frame) without colliding with other shapes or labels."""
    if not pb.is_rect or k <= 0.0 or p_scale <= 0.0 or _part_pose_turn(d, sh, part) > 1e-3:
        return None
    bx, by, bw, bh = pb.box
    need_w = text_min * cast.MONO * max(len(text), 1) / (cast.FIT * k * p_scale) + 0.05
    need_h = text_min / (0.72 * k * p_scale) + 0.05
    want_w = max(bw, need_w)
    want_h = max(bh, need_h)

    m_part = _part_affine(d, part, sh)
    sc_x, sc_y, tx_p, ty_p = m_part[0], m_part[3], m_part[4], m_part[5]
    if abs(sc_x) <= 1e-6 or abs(sc_y) <= 1e-6:
        return None

    def _root_to_local(rb: Box) -> Box:
        x0 = (rb[0] - tx_p) / sc_x
        y0 = (rb[1] - ty_p) / sc_y
        x1 = (rb[0] + rb[2] - tx_p) / sc_x
        y1 = (rb[1] + rb[3] - ty_p) / sc_y
        lx, ly = min(x0, x1), min(y0, y1)
        return (lx, ly, abs(x1 - x0), abs(y1 - y0))

    dbox_loc = _root_to_local((d.box[0] + 1.0, d.box[1] + 1.0, max(d.box[2] - 2.0, 1.0), max(d.box[3] - 2.0, 1.0)))
    lim_x0 = min(bx, dbox_loc[0])
    lim_y0 = min(by, dbox_loc[1])
    lim_x1 = max(bx + bw, dbox_loc[0] + dbox_loc[2])
    lim_y1 = max(by + bh, dbox_loc[1] + dbox_loc[3])

    obstacles: list[Box] = []
    for pid, frag in d.parts.items():
        m_pid = _part_affine(d, pid, sh) if pid != part else m_part
        s_idx = 0
        for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", frag):
            at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
            if "data-part" in at:
                continue
            cur_idx = s_idx
            s_idx += 1
            if pid == part and cur_idx == pb.shape_idx:
                continue
            eb = _elem_bbox(tag, at)
            if eb is None:
                continue
            ob = eb if pid == part else _root_to_local(_transform_box(m_pid, eb))
            ox, oy, ow, oh = ob
            if ox <= bx - 0.5 and oy <= by - 0.5 and ox + ow >= bx + bw + 0.5 and oy + oh >= by + bh + 0.5:
                lim_x0 = max(lim_x0, min(bx, ox + 2.0))
                lim_y0 = max(lim_y0, min(by, oy + 2.0))
                lim_x1 = min(lim_x1, max(bx + bw, ox + ow - 2.0))
                lim_y1 = min(lim_y1, max(by + bh, oy + oh - 2.0))
            else:
                obstacles.append(ob)
    if d.label is not None:
        l_pid, lx, ly, lw, lh = d.label
        lbox_raw: Box = (lx, ly, lw, lh)
        lob = lbox_raw if l_pid == part else _root_to_local(_transform_box(_part_affine(d, l_pid, sh), lbox_raw))
        obstacles.append(lob)

    x_lo = max(lim_x0, bx + bw - want_w)
    x_hi = min(lim_x1 - want_w, bx)
    y_lo = max(lim_y0, by + bh - want_h)
    y_hi = min(lim_y1 - want_h, by)
    if x_lo > x_hi + 1e-6 or y_lo > y_hi + 1e-6:
        return None

    gx0 = min(max(bx + (bw - want_w) / 2.0, x_lo), x_hi)
    gy0 = min(max(by + (bh - want_h) / 2.0, y_lo), y_hi)
    xs_raw: list[float] = [gx0, bx, bx + bw - want_w, x_lo, x_hi]
    ys_raw: list[float] = [gy0, by, by + bh - want_h, y_lo, y_hi]
    for ox, oy, ow, oh in obstacles:
        xs_raw.extend((ox - want_w - 0.5, ox + ow + 0.5))
        ys_raw.extend((oy - want_h - 0.5, oy + oh + 0.5))
    xs = _dedup_coords(xs_raw, x_lo, x_hi)
    ys = _dedup_coords(ys_raw, y_lo, y_hi)

    obs_pads = [(ob, 0.0 if _box_overlaps_pad(pb.box, ob, 0.5) else 0.45) for ob in obstacles]
    orig_cx, orig_cy = bx + bw / 2.0, by + bh / 2.0
    m_screen = (
        _mul_affine((k, 0.0, 0.0, k, box[0] - d.box[0] * k, box[1] + rise - d.box[1] * k), m_part)
        if box is not None
        else None
    )

    for gx, gy in sorted(
        ((x, y) for x in xs for y in ys),
        key=lambda p: math.hypot((p[0] + want_w / 2.0) - orig_cx, (p[1] + want_h / 2.0) - orig_cy),
    ):
        cand: Box = (gx, gy, want_w, want_h)
        if any(_overlaps(cand, ob) if pad == 0.0 else _box_overlaps_pad(cand, ob, pad) for ob, pad in obs_pads):
            continue
        if m_screen is not None:
            sb = _transform_box(m_screen, cand)
            if sb[0] < 0.0 or sb[1] < 0.0 or sb[0] + sb[2] > WIDTH or sb[1] + sb[3] > HEIGHT:
                continue
        return cand
    return None


def _actor_screen_bounds(a: Actor, box: Box) -> Box:
    """Allowed screen-space box `(x0, y0, w, h)` for growing `a`'s cells and enclosing parent box."""
    if a.grow_slack is None:
        return (2.0, 2.0, float(WIDTH) - 4.0, float(HEIGHT) - 4.0)
    sl_l, sl_r, sl_t, sl_b = a.grow_slack
    x0 = max(2.0, box[0] - sl_l)
    y0 = max(2.0, box[1] - sl_t)
    x1 = min(float(WIDTH) - 2.0, box[0] + box[2] + sl_r)
    y1 = min(float(HEIGHT) - 2.0, box[1] + box[3] + sl_b)
    return (x0, y0, max(1.0, x1 - x0), max(1.0, y1 - y0))


def _actor_grow_slack(
    a: Actor,
    tracks: Sequence[Actor],
    d: cast.Drawing,
    text_min: int,
    seconds: float,
    sentences: Sequence[tuple[float, float]],
) -> tuple[float, float, float, float] | None:
    """Maximum `(left, right, top, bottom)` screen-pixel expansion around `a` clear of other visible
    members and frame edges while any box-like cell value on `a` is active."""
    if text_min <= TEXT_MIN or a.kind != "drawing" or a.is_screen:
        return None
    cell_times = [
        s for s, _, p, v in a.points
        if v and not _in_label_value(d, p, text_min) and _is_cell_part(d, p)
    ]
    if not cell_times:
        return None
    first_t = min(cell_times)
    end_t = min(a.leave, seconds)
    raw_times: list[float] = [s + FADE for s in cell_times]
    for s0, s1 in sentences:
        raw_times.extend((s0 + 0.1, (s0 + s1) / 2.0, max(s0, s1 - 0.05)))
    for tr_o in tracks:
        for mv in tr_o.moves:
            raw_times.append(mv.t1)
    samples = sorted({
        round(min(max(first_t, t), max(first_t, end_t - 0.01)), 3)
        for t in raw_times
        if math.isfinite(t) and first_t - EPS <= t <= end_t + EPS
    })
    if not samples:
        samples = [first_t]

    min_l, min_r, min_t, min_b = math.inf, math.inf, math.inf, math.inf
    seen_any = False
    for t in samples:
        if presence(a, t) <= 0.05:
            continue
        seen_any = True
        ab = place(a, t)
        ax0, ay0, aw, ah = ab
        ax1, ay1 = ax0 + aw, ay0 + ah
        cl_l = max(0.0, ax0 - 8.0)
        cl_r = max(0.0, float(WIDTH) - 8.0 - ax1)
        cl_t = max(0.0, ay0 - 8.0)
        cl_b = max(0.0, float(HEIGHT) - 8.0 - ay1)
        dt_a = _docked_to(a, t)
        for o in tracks:
            if o.id == a.id or o.kind == "link" or presence(o, t) <= 0.05:
                continue
            dt_o = _docked_to(o, t)
            if dt_o is not None and str(dt_o.host) == a.id:
                continue
            if dt_a is not None and str(dt_a.host) == o.id:
                continue
            ob = place(o, t)
            ox0, oy0, ow, oh = ob
            ox1, oy1 = ox0 + ow, oy0 + oh
            if oy0 < ay1 + 8.0 and oy1 > ay0 - 8.0:
                if ox1 <= ax0 + 1.0:
                    cl_l = min(cl_l, max(0.0, ax0 - ox1 - 8.0))
                if ox0 >= ax1 - 1.0:
                    cl_r = min(cl_r, max(0.0, ox0 - ax1 - 8.0))
            if ox0 < ax1 + 8.0 and ox1 > ax0 - 8.0:
                if oy1 <= ay0 + 1.0:
                    cl_t = min(cl_t, max(0.0, ay0 - oy1 - 8.0))
                if oy0 >= ay1 - 1.0:
                    cl_b = min(cl_b, max(0.0, oy0 - ay1 - 8.0))
        min_l = min(min_l, cl_l)
        min_r = min(min_r, cl_r)
        min_t = min(min_t, cl_t)
        min_b = min(min_b, cl_b)
    if not seen_any:
        return None
    return (min_l, min_r, min_t, min_b)


def _grow_row_and_parent(
    d: cast.Drawing,
    row: tuple[str, ...],
    texts_by_part: dict[str, str],
    k: float,
    text_min: int,
    *,
    box: Box | None = None,
    sh: dict[str, cast.Shift] | None = None,
    rise: float = 0.0,
    screen_bounds: Box | None = None,
) -> tuple[dict[str, Box], tuple[tuple[str, int, Box], ...]] | None:
    """Grow a box-like rect cell (or unnumbered horizontal row of cells) and its enclosing parent
    rect(s) in root drawing space to hold `texts_by_part` at `text_min` px where there is room
    clear of non-enclosing obstacles and inside `screen_bounds`.

    Returns `(local_cell_boxes, extra_parent_overrides)` or `None` when it cannot fit."""
    if not row or k <= 0.0:
        return None
    pb_of: dict[str, _PartBox] = {}
    m_of: dict[str, _Affine] = {}
    rb_of: dict[str, Box] = {}
    want_rw: dict[str, float] = {}
    want_rh: dict[str, float] = {}
    for p in row:
        pb = _part_box(d, p)
        if pb is None or not pb.is_rect or _part_pose_turn(d, sh, p) > 1e-3:
            return None
        m_p = _part_affine(d, p, sh)
        if abs(m_p[0]) <= 1e-6 or abs(m_p[3]) <= 1e-6:
            return None
        rb_p = _transform_box(m_p, pb.box)
        pb_of[p] = pb
        m_of[p] = m_p
        rb_of[p] = rb_p
        if p in texts_by_part:
            txt_p = texts_by_part[p]
            need_rw = text_min * cast.MONO * max(len(txt_p), 1) / (cast.FIT * k) + 0.05
            need_rh = text_min / (0.72 * k) + 0.05
            want_rw[p] = max(rb_p[2], need_rw)
            want_rh[p] = max(rb_p[3], need_rh)
        else:
            want_rw[p] = rb_p[2]
            want_rh[p] = rb_p[3]

    def _inv_box(m_a: _Affine, rb: Box) -> Box:
        sx, sy, tx_a, ty_a = m_a[0], m_a[3], m_a[4], m_a[5]
        x0 = (rb[0] - tx_a) / sx
        y0 = (rb[1] - ty_a) / sy
        x1 = (rb[0] + rb[2] - tx_a) / sx
        y1 = (rb[1] + rb[3] - ty_a) / sy
        lx, ly = min(x0, x1), min(y0, y1)
        return (lx, ly, abs(x1 - x0), abs(y1 - y0))

    ux0 = min(rb_of[p][0] for p in row)
    uy0 = min(rb_of[p][1] for p in row)
    ux1 = max(rb_of[p][0] + rb_of[p][2] for p in row)
    uy1 = max(rb_of[p][1] + rb_of[p][3] for p in row)
    orig_cx, orig_cy = (ux0 + ux1) / 2.0, (uy0 + uy1) / 2.0

    row_set = frozenset(row)
    enclosing_rects: list[tuple[str, int, Box, _Affine, tuple[float, float, float, float]]] = []
    hard_lim: list[Box] = []
    obstacles: list[Box] = []
    for pid, frag in d.parts.items():
        m_pid = _part_affine(d, pid, sh)
        s_idx = 0
        for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", frag):
            at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
            if "data-part" in at:
                continue
            cur_idx = s_idx
            s_idx += 1
            if pid in row_set and cur_idx == pb_of[pid].shape_idx:
                continue
            eb = _elem_bbox(tag, at)
            if eb is None:
                continue
            ob = _transform_box(m_pid, eb)
            ox, oy, ow, oh = ob
            if ox <= ux0 - 0.5 and oy <= uy0 - 0.5 and ox + ow >= ux1 + 0.5 and oy + oh >= uy1 + 0.5:
                if tag == "rect" and _part_pose_turn(d, sh, pid) <= 1e-3 and abs(m_pid[0]) > 1e-6 and abs(m_pid[3]) > 1e-6:
                    pad_l = min(max(ux0 - ox, 2.0), 12.0)
                    pad_r = min(max((ox + ow) - ux1, 2.0), 12.0)
                    pad_t = min(max(uy0 - oy, 2.0), 10.0)
                    pad_b = min(max((oy + oh) - uy1, 2.0), 10.0)
                    enclosing_rects.append((pid, cur_idx, ob, m_pid, (pad_l, pad_r, pad_t, pad_b)))
                else:
                    hard_lim.append((ox + 2.0, oy + 2.0, max(1.0, ow - 4.0), max(1.0, oh - 4.0)))
            else:
                obstacles.append(ob)
    if d.label is not None:
        l_pid, lx, ly, lw, lh = d.label
        obstacles.append(_transform_box(_part_affine(d, l_pid, sh), (lx, ly, lw, lh)))

    if box is not None:
        sb_lim = screen_bounds if screen_bounds is not None else (2.0, 2.0, float(WIDTH) - 4.0, float(HEIGHT) - 4.0)
        lim_x0 = d.box[0] + (sb_lim[0] - box[0]) / k
        lim_y0 = d.box[1] + (sb_lim[1] - (box[1] + rise)) / k
        lim_x1 = d.box[0] + (sb_lim[0] + sb_lim[2] - box[0]) / k
        lim_y1 = d.box[1] + (sb_lim[1] + sb_lim[3] - (box[1] + rise)) / k
    else:
        lim_x0 = d.box[0] - d.box[2]
        lim_y0 = d.box[1] - d.box[3]
        lim_x1 = d.box[0] + 2.0 * d.box[2]
        lim_y1 = d.box[1] + 2.0 * d.box[3]
    for hx, hy, hw, hh in hard_lim:
        lim_x0 = max(lim_x0, min(ux0, hx))
        lim_y0 = max(lim_y0, min(uy0, hy))
        lim_x1 = min(lim_x1, max(ux1, hx + hw))
        lim_y1 = min(lim_y1, max(uy1, hy + hh))

    max_pad_l = max((pds[0] for _, _, _, _, pds in enclosing_rects), default=0.0)
    max_pad_r = max((pds[1] for _, _, _, _, pds in enclosing_rects), default=0.0)
    max_pad_t = max((pds[2] for _, _, _, _, pds in enclosing_rects), default=0.0)
    max_pad_b = max((pds[3] for _, _, _, _, pds in enclosing_rects), default=0.0)
    row_lim_x0 = lim_x0 + max_pad_l
    row_lim_x1 = lim_x1 - max_pad_r
    row_lim_y0 = lim_y0 + max_pad_t
    row_lim_y1 = lim_y1 - max_pad_b

    gaps = [
        max(2.0, rb_of[row[i + 1]][0] - (rb_of[row[i]][0] + rb_of[row[i]][2]))
        for i in range(len(row) - 1)
    ]
    total_rw = sum(want_rw[p] for p in row) + sum(gaps)
    max_rh = max(want_rh[p] for p in row)
    if max_rh > (row_lim_y1 - row_lim_y0) + 1e-6:
        return None

    y_lo = max(row_lim_y0, min(uy0, uy1 - max_rh))
    y_hi = min(row_lim_y1 - max_rh, max(uy0, uy1 - max_rh))
    if y_lo > y_hi + 1e-6:
        return None
    ys_raw: list[float] = [orig_cy - max_rh / 2.0, uy0, uy1 - max_rh, y_lo, y_hi]
    for _, oy, _, oh in obstacles:
        ys_raw.extend((oy - max_rh - 0.5, oy + oh + 0.5))
    ys = _dedup_coords(ys_raw, y_lo, y_hi)

    candidates: list[tuple[float, dict[str, Box]]] = []
    if total_rw <= (row_lim_x1 - row_lim_x0) + 1e-6:
        x_lo = max(row_lim_x0, min(ux0, ux1 - total_rw))
        x_hi = min(row_lim_x1 - total_rw, max(ux0, ux1 - total_rw))
        if x_lo <= x_hi + 1e-6:
            xs_raw: list[float] = [orig_cx - total_rw / 2.0, ux0, ux1 - total_rw, x_lo, x_hi]
            for ox, _, ow, _ in obstacles:
                xs_raw.extend((ox - total_rw - 0.5, ox + ow + 0.5))
            xs = _dedup_coords(xs_raw, x_lo, x_hi)
            for rx0 in xs:
                for ry0 in ys:
                    cmap: dict[str, Box] = {}
                    cur_x = rx0
                    for idx_r, p in enumerate(row):
                        pw_p, ph_p = want_rw[p], want_rh[p]
                        cmap[p] = (cur_x, ry0 + (max_rh - ph_p) / 2.0, pw_p, ph_p)
                        cur_x += pw_p + (gaps[idx_r] if idx_r < len(gaps) else 0.0)
                    disp = math.hypot((rx0 + total_rw / 2.0) - orig_cx, (ry0 + max_rh / 2.0) - orig_cy)
                    candidates.append((disp, cmap))

    if len(row) == 2:
        p0, p1 = row
        b0_x = rb_of[p0][0] + rb_of[p0][2] - want_rw[p0]
        b1_x = rb_of[p1][0]
        if b0_x + want_rw[p0] <= b1_x + 1e-6:
            for ry0 in ys:
                cmap_out: dict[str, Box] = {
                    p0: (b0_x, ry0 + (max_rh - want_rh[p0]) / 2.0, want_rw[p0], want_rh[p0]),
                    p1: (b1_x, ry0 + (max_rh - want_rh[p1]) / 2.0, want_rw[p1], want_rh[p1]),
                }
                cx_o = (b0_x + b1_x + want_rw[p1]) / 2.0
                disp_o = math.hypot(cx_o - orig_cx, (ry0 + max_rh / 2.0) - orig_cy)
                candidates.append((disp_o, cmap_out))

    candidates.sort(key=lambda item: item[0])
    obs_pads_by_part: dict[str, list[tuple[Box, float]]] = {
        p: [(ob, 0.0 if _box_overlaps_pad(rb_of[p], ob, 0.5) else 0.45) for ob in obstacles]
        for p in row
    }

    for _, cmap in candidates:
        blocked = False
        for p, cb in cmap.items():
            if (
                cb[0] < lim_x0 - 1e-6
                or cb[1] < lim_y0 - 1e-6
                or cb[0] + cb[2] > lim_x1 + 1e-6
                or cb[1] + cb[3] > lim_y1 + 1e-6
            ):
                blocked = True
                break
            if any(
                _overlaps(cb, ob) if pad == 0.0 else _box_overlaps_pad(cb, ob, pad)
                for ob, pad in obs_pads_by_part[p]
            ):
                blocked = True
                break
        if blocked:
            continue
        nux0 = min(cb[0] for cb in cmap.values())
        nuy0 = min(cb[1] for cb in cmap.values())
        nux1 = max(cb[0] + cb[2] for cb in cmap.values())
        nuy1 = max(cb[1] + cb[3] for cb in cmap.values())
        enc_ovs: list[tuple[str, int, Box]] = []
        enc_ok = True
        for enc_pid, enc_idx, enc_ob, enc_m, (pl_m, pr_m, pt_m, pb_m) in enclosing_rects:
            need_enc: Box = (
                nux0 - pl_m,
                nuy0 - pt_m,
                (nux1 - nux0) + pl_m + pr_m,
                (nuy1 - nuy0) + pt_m + pb_m,
            )
            grown_enc = _union(enc_ob, need_enc)
            if (
                grown_enc[0] < lim_x0 - 1e-6
                or grown_enc[1] < lim_y0 - 1e-6
                or grown_enc[0] + grown_enc[2] > lim_x1 + 1e-6
                or grown_enc[1] + grown_enc[3] > lim_y1 + 1e-6
            ):
                enc_ok = False
                break
            enc_ovs.append((enc_pid, enc_idx, _inv_box(enc_m, grown_enc)))
        if not enc_ok:
            continue
        local_cells = {p: _inv_box(m_of[p], cb) for p, cb in cmap.items()}
        return (local_cells, tuple(enc_ovs))
    return None


def _fit_part_box_full(
    d: cast.Drawing,
    part: str,
    text: str,
    k: float,
    p_scale: float,
    text_min: int,
    *,
    box: Box | None = None,
    sh: dict[str, cast.Shift] | None = None,
    rise: float = 0.0,
    number_font: int = NUMBER_FONT,
    forced_outside: frozenset[str] = frozenset(),
    screen_bounds: Box | None = None,
) -> tuple[_PartBox | None, bool, float, bool, bool, tuple[tuple[str, int, Box], ...]]:
    """Shared inside-box decision for one part value: returns
    `(part_box, inside, font_local, grown, unfit, extra_overrides)`.

    In 48 px films, a box-like part (cell) not in a row of numbered parts is placed inside its box
    (growing the cell and its enclosing parent box where there is room) or marked `unfit=True`
    (never placed outside). Rows of numbered parts keep the words-above-row exception."""
    if text_min <= TEXT_MIN or d.screen is not None or k <= 0.0:
        return (None, False, 0.0, False, False, ())
    pb = _part_box(d, part)
    if pb is None:
        return (None, False, 0.0, False, False, ())
    in_num_row = bool(_numbered_row(d, part))
    if in_num_row and part in forced_outside:
        return (pb, False, 0.0, False, False, ())
    f_local = _box_font_size(pb.box, text)
    numbered = _numbered_parts(d)
    fits = f_local * k * p_scale >= text_min - 1e-6
    if fits and part in numbered:
        fits = _inside_box_clear_of_digits(d, part, pb, f_local, text, box, k, sh, rise, number_font, text_min=text_min)
    if fits:
        return (pb, True, f_local, False, False, ())
    if in_num_row:
        return (pb, False, 0.0, False, False, ())
    gbox = _grow_part_box(d, part, pb, text, k, p_scale, text_min, box=box, sh=sh, rise=rise)
    if gbox is not None:
        gpb = dataclasses.replace(pb, box=gbox)
        return (gpb, True, _box_font_size(gbox, text), True, False, ())
    sol = _grow_row_and_parent(
        d, (part,), {part: text}, k, text_min, box=box, sh=sh, rise=rise, screen_bounds=screen_bounds,
    )
    if sol is not None and part in sol[0]:
        gbox2 = sol[0][part]
        gpb2 = dataclasses.replace(pb, box=gbox2)
        return (gpb2, True, _box_font_size(gbox2, text), True, False, sol[1])
    return (pb, False, 0.0, False, True, ())


def _fit_part_box(
    d: cast.Drawing,
    part: str,
    text: str,
    k: float,
    p_scale: float,
    text_min: int,
    *,
    box: Box | None = None,
    sh: dict[str, cast.Shift] | None = None,
    rise: float = 0.0,
    number_font: int = NUMBER_FONT,
    forced_outside: frozenset[str] = frozenset(),
) -> tuple[_PartBox | None, bool, float, bool]:
    """Shared inside-box decision for one part value: returns `(part_box, inside, font_local, grown)`."""
    pb, inside, f_local, grown, _, _ = _fit_part_box_full(
        d, part, text, k, p_scale, text_min,
        box=box, sh=sh, rise=rise, number_font=number_font, forced_outside=forced_outside,
    )
    return (pb, inside, f_local, grown)


def _pill_text_box_screen(pill_s: Box, value_font: int) -> Box:
    """Screen-space text bbox corresponding to a pill knockout rect `pill_s`."""
    tw = max(0.0, pill_s[2] - value_font)
    return (pill_s[0] + 0.5 * value_font, pill_s[1] + 0.30 * value_font, tw, 0.8 * value_font)


def _actor_label_screen_boxes(
    a: Actor,
    t: float,
    d: cast.Drawing,
    box: Box,
    k: float,
    sh: dict[str, cast.Shift],
    *,
    text_min: int = TEXT_MIN,
) -> list[Box]:
    """Screen-space bounding boxes of `a`'s active label texts at `t` (empty if no label or no words)."""
    if d.label is None or d.screen is not None or box[2] <= 0.0:
        return []
    rise = RISE * (1.0 - ease((t - a.enter) / ENTER))
    chain_p: list[str] = []
    cur = d.label[0]
    while cur:
        chain_p.append(cur)
        cur = d.nesting.get(cur, "")
    chain_p.reverse()
    m: _Affine = (k, 0.0, 0.0, k, box[0] - d.box[0] * k, box[1] + rise - d.box[1] * k)
    part_op = 1.0
    for pid in chain_p:
        s_part = sh.get(pid, cast.Shift())
        m = _mul_affine(m, _shift_matrix(s_part, d.pivots[pid]))
        part_op *= max(0.0, s_part.opacity)
    lw_name, lw_val, lw_u = _label_words(a, t, d, text_min=text_min)
    if not lw_name or part_op <= 0.05:
        return []
    return [_transform_box(m, lbox) for lbox, _ in _label_local_boxes(d.label, lw_name, lw_val, lw_u)]


def _path_subpaths(d_attr: str) -> list[tuple[list[_Pt], bool]]:
    """Sample every subpath of an SVG path `d` attribute into `(points, closed)` lists."""
    toks = cast.PATH.findall(d_attr.strip())
    if not toks:
        return []
    heads = [i for i, tok in enumerate(toks) if tok.isalpha()]
    subpaths: list[tuple[list[_Pt], bool]] = []
    pts: list[_Pt] = []
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0
    ctrl_x, ctrl_y = 0.0, 0.0
    prev_cmd = ""
    for i, j in zip(heads, [*heads[1:], len(toks)]):
        cmd = toks[i]
        up = cmd.upper()
        arity = cast.ARITY.get(up, -1)
        if arity < 0:
            break
        try:
            vals = [float(v) for v in toks[i + 1:j]]
        except ValueError:
            break
        if arity == 0:
            if up == "Z":
                if pts:
                    subpaths.append((pts, True))
                    pts = []
                cx, cy = sx, sy
                prev_cmd = up
            continue
        if not vals or len(vals) % arity != 0:
            break
        rel = cmd.islower()
        for g in range(0, len(vals), arity):
            ox, oy = (cx, cy) if rel else (0.0, 0.0)
            if up == "M":
                nx, ny = ox + vals[g], oy + vals[g + 1]
                if g == 0:
                    if pts:
                        subpaths.append((pts, False))
                    pts = [(nx, ny)]
                    sx, sy = nx, ny
                else:
                    pts.append((nx, ny))
                cx, cy = nx, ny
            elif up == "L":
                nx, ny = ox + vals[g], oy + vals[g + 1]
                pts.append((nx, ny))
                cx, cy = nx, ny
            elif up == "H":
                nx = ox + vals[g]
                pts.append((nx, cy))
                cx = nx
            elif up == "V":
                ny = oy + vals[g]
                pts.append((cx, ny))
                cy = ny
            elif up == "Q":
                qx, qy = ox + vals[g], oy + vals[g + 1]
                nx, ny = ox + vals[g + 2], oy + vals[g + 3]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * cx + 2.0 * u * step * qx + step * step * nx,
                        u * u * cy + 2.0 * u * step * qy + step * step * ny,
                    ))
                ctrl_x, ctrl_y = qx, qy
                cx, cy = nx, ny
            elif up == "T":
                qx, qy = (2.0 * cx - ctrl_x, 2.0 * cy - ctrl_y) if prev_cmd in ("Q", "T") else (cx, cy)
                nx, ny = ox + vals[g], oy + vals[g + 1]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * cx + 2.0 * u * step * qx + step * step * nx,
                        u * u * cy + 2.0 * u * step * qy + step * step * ny,
                    ))
                ctrl_x, ctrl_y = qx, qy
                cx, cy = nx, ny
            elif up == "C":
                c1x, c1y = ox + vals[g], oy + vals[g + 1]
                c2x, c2y = ox + vals[g + 2], oy + vals[g + 3]
                nx, ny = ox + vals[g + 4], oy + vals[g + 5]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * u * cx + 3.0 * u * u * step * c1x + 3.0 * u * step * step * c2x + step * step * step * nx,
                        u * u * u * cy + 3.0 * u * u * step * c1y + 3.0 * u * step * step * c2y + step * step * step * ny,
                    ))
                ctrl_x, ctrl_y = c2x, c2y
                cx, cy = nx, ny
            elif up == "S":
                c1x, c1y = (2.0 * cx - ctrl_x, 2.0 * cy - ctrl_y) if prev_cmd in ("C", "S") else (cx, cy)
                c2x, c2y = ox + vals[g], oy + vals[g + 1]
                nx, ny = ox + vals[g + 2], oy + vals[g + 3]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * u * cx + 3.0 * u * u * step * c1x + 3.0 * u * step * step * c2x + step * step * step * nx,
                        u * u * u * cy + 3.0 * u * u * step * c1y + 3.0 * u * step * step * c2y + step * step * step * ny,
                    ))
                ctrl_x, ctrl_y = c2x, c2y
                cx, cy = nx, ny
            elif up == "A":
                rx, ry, phi_deg, flg_l, flg_s = vals[g], vals[g + 1], vals[g + 2], vals[g + 3], vals[g + 4]
                nx, ny = ox + vals[g + 5], oy + vals[g + 6]
                pts.extend(_sample_arc_py(cx, cy, rx, ry, phi_deg, bool(flg_l), bool(flg_s), nx, ny))
                cx, cy = nx, ny
            prev_cmd = up
    if pts:
        subpaths.append((pts, False))
    return subpaths


def _part_shapes_geom(d: cast.Drawing, part: str) -> tuple[tuple[_Pt, ...], tuple[_Seg, ...]]:
    """Sampled boundary points and line segments of `part`'s own shapes (nested parts included), never using pivots."""
    pts: list[_Pt] = []
    segs: list[_Seg] = []

    def _xform(m: tuple[float, float, float, float, float, float], x: float, y: float) -> _Pt:
        return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])

    def _add_poly(raw: Sequence[_Pt], m: tuple[float, float, float, float, float, float], closed: bool) -> None:
        if not raw:
            return
        tp = [_xform(m, x, y) for x, y in raw]
        pts.extend(tp)
        for idx in range(len(tp) - 1):
            segs.append((tp[idx], tp[idx + 1]))
        if closed and len(tp) >= 2:
            segs.append((tp[-1], tp[0]))

    def walk(pid: str, m: tuple[float, float, float, float, float, float]) -> None:
        frag = d.parts.get(pid, "")
        for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", frag):
            at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
            if "data-part" in at:
                walk(at["data-part"], m)
                continue
            nums_tr = [float(v) for v in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", at.get("transform", ""))]
            mm = _mul(m, (nums_tr[0], nums_tr[1], nums_tr[2], nums_tr[3], nums_tr[4], nums_tr[5])) if len(nums_tr) == 6 else m
            if tag == "rect":
                x = float(at.get("x", "0") or "0")
                y = float(at.get("y", "0") or "0")
                w = float(at.get("width", "0") or "0")
                h = float(at.get("height", "0") or "0")
                _add_poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], mm, True)
            elif tag == "ellipse":
                cx = float(at.get("cx", "0") or "0")
                cy = float(at.get("cy", "0") or "0")
                rx = float(at.get("rx", "0") or "0")
                ry = float(at.get("ry", "0") or "0")
                n_s = 32
                ring = [
                    (cx + rx * math.cos(2.0 * math.pi * k_s / n_s), cy + ry * math.sin(2.0 * math.pi * k_s / n_s))
                    for k_s in range(n_s)
                ]
                _add_poly(ring, mm, True)
            elif tag in ("polyline", "polygon"):
                v = [float(x) for x in re.findall(r"-?\d*\.?\d+", at.get("points", ""))]
                _add_poly(list(zip(v[0::2], v[1::2])), mm, tag == "polygon")
            elif tag == "path":
                for sp_pts, closed in _path_subpaths(at.get("d", "")):
                    _add_poly(sp_pts, mm, closed)

    walk(part, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    return (tuple(pts), tuple(segs))


def _point_seg_dist(px: float, py: float, a: _Pt, b: _Pt) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(px - ax, py - ay)
    u = min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return math.hypot(px - (ax + u * dx), py - (ay + u * dy))


def _point_part_dist(px: float, py: float, pts: Sequence[_Pt], segs: Sequence[_Seg]) -> float:
    if segs:
        return min(_point_seg_dist(px, py, a, b) for a, b in segs)
    if pts:
        return min(math.hypot(px - x, py - y) for x, y in pts)
    return math.inf


def _seg_intersect(a: _Pt, b: _Pt, c: _Pt, d_pt: _Pt) -> _Pt | None:
    if (
        max(a[0], b[0]) < min(c[0], d_pt[0]) - 1e-6
        or max(c[0], d_pt[0]) < min(a[0], b[0]) - 1e-6
        or max(a[1], b[1]) < min(c[1], d_pt[1]) - 1e-6
        or max(c[1], d_pt[1]) < min(a[1], b[1]) - 1e-6
    ):
        return None
    r_x, r_y = b[0] - a[0], b[1] - a[1]
    s_x, s_y = d_pt[0] - c[0], d_pt[1] - c[1]
    denom = r_x * s_y - r_y * s_x
    if abs(denom) <= 1e-12:
        return None
    qpx, qpy = c[0] - a[0], c[1] - a[1]
    t = (qpx * s_y - qpy * s_x) / denom
    u = (qpx * r_y - qpy * r_x) / denom
    if -1e-6 <= t <= 1.0 + 1e-6 and -1e-6 <= u <= 1.0 + 1e-6:
        tc = min(1.0, max(0.0, t))
        return (a[0] + tc * r_x, a[1] + tc * r_y)
    return None


def _parts_touch(
    pts_a: Sequence[_Pt],
    segs_a: Sequence[_Seg],
    pts_b: Sequence[_Pt],
    segs_b: Sequence[_Seg],
    tol: float = 1.0,
) -> bool:
    for sa, sb in segs_a:
        for sc, sd in segs_b:
            if _seg_intersect(sa, sb, sc, sd) is not None:
                return True
    if any(_point_part_dist(px, py, pts_b, segs_b) <= tol for px, py in pts_a):
        return True
    return any(_point_part_dist(px, py, pts_a, segs_a) <= tol for px, py in pts_b)


@functools.lru_cache(maxsize=512)
def _tip_anchor_cached(
    part: str,
    parts_items: tuple[tuple[str, str], ...],
    nesting_items: tuple[tuple[str, str], ...],
) -> tuple[float, float, float, float, float] | None:
    parts_map = dict(parts_items)
    nesting_map = dict(nesting_items)
    d = cast.Drawing("", (0.0, 0.0, 1.0, 1.0), parts_map, {p: (0.0, 0.0) for p in parts_map}, nesting_map, {})
    parent = nesting_map[part]
    sibs = [p for p in nesting_map if p != part and nesting_map[p] == parent and p in parts_map]
    if not sibs:
        return None
    eb = _extent(d, part)
    my_pts, my_segs = _part_shapes_geom(d, part)
    if not my_pts:
        return None
    my_is_box = _part_box_from_frag(parts_map[part]) is not None
    sib_geoms: list[tuple[tuple[_Pt, ...], tuple[_Seg, ...]]] = []
    for s in sibs:
        es = _extent(d, s)
        strict = _overlaps(eb, es)
        closed = (
            eb[0] <= es[0] + es[2] + 1e-3
            and es[0] <= eb[0] + eb[2] + 1e-3
            and eb[1] <= es[1] + es[3] + 1e-3
            and es[1] <= eb[1] + eb[3] + 1e-3
        )
        if not strict and not closed:
            continue
        s_pts, s_segs = _part_shapes_geom(d, s)
        if not s_pts:
            continue
        if strict:
            sib_geoms.append((s_pts, s_segs))
        elif not my_is_box and _part_box_from_frag(parts_map[s]) is None and _parts_touch(my_pts, my_segs, s_pts, s_segs, 1.0):
            sib_geoms.append((s_pts, s_segs))
    if not sib_geoms:
        return None

    seen_keys: set[tuple[int, int]] = set()
    cands: list[_Pt] = []

    def _add_cand(pt: _Pt) -> None:
        key = (round(pt[0] * 100.0), round(pt[1] * 100.0))
        if key not in seen_keys:
            seen_keys.add(key)
            cands.append(pt)

    for pt in my_pts:
        _add_cand(pt)
    for sa, sb in my_segs:
        for _, s_segs in sib_geoms:
            for sc, sd in s_segs:
                hit = _seg_intersect(sa, sb, sc, sd)
                if hit is not None:
                    _add_cand(hit)

    scored: list[tuple[int, float, _Pt]] = []
    for qx, qy in cands:
        dists = [_point_part_dist(qx, qy, s_pts, s_segs) for s_pts, s_segs in sib_geoms]
        touches = sum(1 for dist in dists if dist <= 2.0)
        scored.append((touches, sum(dists), (qx, qy)))
    best_touches = max(item[0] for item in scored)
    best_total = min(item[1] for item in scored if item[0] == best_touches)
    tied = [pt for touches, total, pt in scored if touches == best_touches and total <= best_total + 1e-2]
    ox = sum(pt[0] for pt in tied) / len(tied)
    oy = sum(pt[1] for pt in tied) / len(tied)

    max_d = max(math.hypot(x - ox, y - oy) for x, y in my_pts)
    if max_d <= 1e-6:
        return None
    far = [(x, y) for x, y in my_pts if math.hypot(x - ox, y - oy) >= max_d - 1e-2]
    tx = sum(pt[0] for pt in far) / len(far)
    ty = sum(pt[1] for pt in far) / len(far)
    dx, dy = tx - ox, ty - oy
    norm = math.hypot(dx, dy)
    if norm <= 1e-6:
        return None
    return (tx, ty, dx / norm, dy / norm, norm)


def _tip_anchor(d: cast.Drawing, part: str) -> tuple[float, float, float, float, float] | None:
    """When `part`'s box overlaps a sibling part's box, return `(tx, ty, ux, uy, tip_dist)`:
    its tip (the point of `part`'s own shapes farthest from the point the overlapping siblings
    share, computed purely from geometry and never from pivots) and the outward unit direction
    from that shared point to the tip. Returns `None` if `part` has no overlapping sibling."""
    if d.screen is not None or part not in d.nesting or part not in d.parts:
        return None
    return _tip_anchor_cached(part, tuple(sorted(d.parts.items())), tuple(sorted(d.nesting.items())))


def _part_pill_boxes(
    d: cast.Drawing,
    items: Sequence[tuple[str, str]],
    k: float,
    taken_screen: Sequence[Box],
    *,
    box: Box | None = None,
    label_screen_boxes: Sequence[Box] = (),
    value_font: int = VALUE_FONT,
    number_font: int = NUMBER_FONT,
    text_min: int = TEXT_MIN,
    max_nudge_steps: int = 80,
) -> dict[str, Box]:
    """Drawing-unit pill rects for all outside part values on `d` at scale `k` (shared by renderer,
    layout check, reach, and host sizing).

    For legacy films (`text_min <= TEXT_MIN`), delegates sequentially to `_part_pill_box` (`_said`)
    byte-for-byte identically. For 48 px films (`text_min > TEXT_MIN`), any part whose box overlaps
    a sibling part's box is anchored beyond its geometric tip along the outward ray from the shared
    origin; colliding tip-anchored pills are each nudged further outward along their own directions,
    never swapped toward another part or to the origin.
    """
    if not items:
        return {}
    if text_min <= TEXT_MIN or k <= 0.0:
        out_legacy: dict[str, Box] = {}
        local_taken = list(taken_screen)
        for part, text in items:
            b = _part_pill_box(
                d, part, text, k, local_taken, box=box, label_screen_boxes=label_screen_boxes,
                value_font=value_font, number_font=number_font, text_min=text_min,
            )
            out_legacy[part] = b
            if box is not None:
                local_taken.append((box[0] + (b[0] - d.box[0]) * k, box[1] + (b[1] - d.box[1]) * k, b[2] * k, b[3] * k))
            else:
                local_taken.append(b)
        return out_legacy

    numbered = _numbered_parts(d)
    out: dict[str, Box] = {}
    local_taken = list(taken_screen)
    tip_specs: list[tuple[str, float, float, float, float, float, float, float]] = []
    # Each entry: (part, tx, ty, ux, uy, tip_dist, pw, ph)
    for part, text in items:
        in_row = part in numbered or bool(_numbered_row(d, part))
        anchor = (
            _tip_anchor(d, part)
            if (not in_row or _part_box(d, part) is None)
            else None
        )
        if anchor is not None:
            tx, ty, ux, uy, tip_dist = anchor
            pw = (len(text) * MONO + 1.0) * value_font / k
            ph = 1.5 * value_font / k
            tip_specs.append((part, tx, ty, ux, uy, tip_dist, pw, ph))
        else:
            b = _part_pill_box(
                d, part, text, k, local_taken, box=box, label_screen_boxes=label_screen_boxes,
                value_font=value_font, number_font=number_font, text_min=text_min,
            )
            out[part] = b
            if box is not None:
                local_taken.append((box[0] + (b[0] - d.box[0]) * k, box[1] + (b[1] - d.box[1]) * k, b[2] * k, b[3] * k))
            else:
                local_taken.append(b)

    if not tip_specs:
        return out

    gap = 8.0 / k
    s_vals: list[float] = []
    for _, _, _, ux, uy, _, pw, ph in tip_specs:
        hw, hh = pw / 2.0, ph / 2.0
        sx_lim = (hw + gap) / abs(ux) if abs(ux) > 1e-6 else math.inf
        sy_lim = (hh + gap) / abs(uy) if abs(uy) > 1e-6 else math.inf
        s_vals.append(min(sx_lim, sy_lim))

    def _tip_rect(idx: int, s_dist: float) -> Box:
        _, tx, ty, ux, uy, _, pw, ph = tip_specs[idx]
        return (tx + s_dist * ux - pw / 2.0, ty + s_dist * uy - ph / 2.0, pw, ph)

    def _to_screen(b: Box) -> Box:
        assert box is not None
        return (box[0] + (b[0] - d.box[0]) * k, box[1] + (b[1] - d.box[1]) * k, b[2] * k, b[3] * k)

    def _in_frame(b: Box) -> bool:
        if box is None:
            return True
        tb = _pill_text_box_screen(_to_screen(b), value_font)
        return tb[0] >= 0.0 and tb[1] >= 0.0 and tb[0] + tb[2] <= WIDTH and tb[1] + tb[3] <= HEIGHT

    # External obstacles (already-placed pills and own label boxes)
    ext_obs: list[Box] = []
    if box is not None:
        ext_obs.extend(_pill_text_box_screen(q, value_font) for q in local_taken)
        ext_obs.extend(label_screen_boxes)
    else:
        ext_obs.extend(local_taken)
        if d.label is not None:
            _, lx, ly, lw, lh = d.label
            ext_obs.append((lx, ly, lw, lh))

    pad_d = 2.0 / k
    step = 6.0 / k

    def _pair_deficit(ra: Box, rb: Box) -> float:
        ox = min(ra[0] + ra[2], rb[0] + rb[2]) - max(ra[0], rb[0]) + pad_d
        oy = min(ra[1] + ra[3], rb[1] + rb[3]) - max(ra[1], rb[1]) + pad_d
        if ox <= 0.0 or oy <= 0.0:
            return 0.0
        return min(ox, oy)

    m = len(tip_specs)
    for _ in range(max_nudge_steps):
        rects = [_tip_rect(idx, s_vals[idx]) for idx in range(m)]
        to_nudge: set[int] = set()
        for ia in range(m):
            for ib in range(ia + 1, m):
                if _box_overlaps_pad(rects[ia], rects[ib], pad_d):
                    ux_a, uy_a, td_a = tip_specs[ia][3], tip_specs[ia][4], tip_specs[ia][5]
                    ux_b, uy_b, td_b = tip_specs[ib][3], tip_specs[ib][4], tip_specs[ib][5]
                    if ux_a * ux_b + uy_a * uy_b > 0.995:
                        to_nudge.add(ia if td_a > td_b else ib)
                    else:
                        ra_next = _tip_rect(ia, s_vals[ia] + step)
                        rb_next = _tip_rect(ib, s_vals[ib] + step)
                        ok_a = _in_frame(ra_next)
                        ok_b = _in_frame(rb_next)
                        options: list[tuple[float, int, tuple[int, ...]]] = []
                        if ok_a:
                            options.append((_pair_deficit(ra_next, rects[ib]), 1, (ia,)))
                        if ok_b:
                            options.append((_pair_deficit(rects[ia], rb_next), 1, (ib,)))
                        if ok_a and ok_b:
                            options.append((_pair_deficit(ra_next, rb_next), 2, (ia, ib)))
                        if options:
                            _, _, chosen = min(options, key=lambda item: (round(item[0], 6), item[1]))
                            to_nudge.update(chosen)
        if ext_obs:
            for ia in range(m):
                if box is not None:
                    tb_s = _pill_text_box_screen(_to_screen(rects[ia]), value_font)
                    if any(_box_overlaps_pad(tb_s, ob, 2.0) for ob in ext_obs):
                        to_nudge.add(ia)
                else:
                    if any(_box_overlaps_pad(rects[ia], ob, pad_d) for ob in ext_obs):
                        to_nudge.add(ia)
        if not to_nudge:
            break
        moved = False
        for ia in to_nudge:
            cand_s = s_vals[ia] + step
            if _in_frame(_tip_rect(ia, cand_s)):
                s_vals[ia] = cand_s
                moved = True
        if not moved:
            break

    for idx in range(m):
        out[tip_specs[idx][0]] = _tip_rect(idx, s_vals[idx])
    return out


def _part_pill_box(
    d: cast.Drawing,
    part: str,
    text: str,
    k: float,
    taken_screen: Sequence[Box],
    *,
    box: Box | None = None,
    label_screen_boxes: Sequence[Box] = (),
    value_font: int = VALUE_FONT,
    number_font: int = NUMBER_FONT,
    text_min: int = TEXT_MIN,
) -> Box:
    """Drawing-unit pill rect for an outside part value (shared by renderer, layout check, and reach).

    For legacy films (`text_min <= TEXT_MIN`) or non-numbered parts, preserves `_said` exactly.
    For 48 px films on a part overlapping a sibling part: anchors beyond its geometric tip.
    For 48 px films on a numbered part: avoids any drawn digit boxes underneath, prefers directly
    above the part (or above the member if the member's label occupies the space above the part),
    else directly below the digits' band; a value wider than its column starts above the row, moves
    below the row (under the digits' band) when it would collide with one already above, and
    alternates so on, leaving an overlap to be refused only when neither place is free.
    """
    numbered = _numbered_parts(d) if text_min > TEXT_MIN else []
    row_parts = _numbered_row(d, part) if text_min > TEXT_MIN else ()
    in_row = part in numbered or bool(row_parts)
    if text_min > TEXT_MIN and k > 0.0 and (not in_row or _part_box(d, part) is None) and _tip_anchor(d, part) is not None:
        return _part_pill_boxes(
            d, [(part, text)], k, taken_screen, box=box, label_screen_boxes=label_screen_boxes,
            value_font=value_font, number_font=number_font, text_min=text_min,
        )[part]
    if text_min <= TEXT_MIN or not in_row or k <= 0.0:
        b0 = _said(d, part, text, k, False, value_font=value_font)
        if box is not None:
            sb0: Box = (box[0] + (b0[0] - d.box[0]) * k, box[1] + (b0[1] - d.box[1]) * k, b0[2] * k, b0[3] * k)
            if any(_overlaps(sb0, q) for q in taken_screen):
                return _said(d, part, text, k, True, value_font=value_font)
        return b0

    peers: Sequence[str] = row_parts if row_parts else numbered
    x, y, w, _ = _extent(d, part)
    cx = x + w / 2.0
    pw = (len(text) * MONO + 1.0) * value_font / k
    ph = 1.5 * value_font / k
    tw = len(text) * MONO * value_font / k
    col_w = _part_column_width(d, part, peers)
    wide_val = tw + 4.0 / k > col_w
    digit_boxes_d = [db for _, db in _number_digit_boxes(d, k, number_font, text_min=text_min)] if part in numbered else []
    digit_bottom_d = (
        d.box[1] + (d.box[3] - cast.PAD) + 1.08 * number_font / k
        if digit_boxes_d
        else d.box[1] + (d.box[3] - cast.PAD)
    )
    row_top_d = min(_extent(d, p)[1] for p in peers)
    member_top_d = d.box[1] + cast.PAD
    taken_texts = (
        [_pill_text_box_screen(q, value_font) for q in taken_screen]
        if box is not None
        else [
            (q[0] + 0.5 * value_font / k, q[1] + 0.30 * value_font / k, max(0.0, q[2] - value_font / k), 0.8 * value_font / k)
            for q in taken_screen
        ]
    )

    def _to_screen_text(py_d: float) -> Box:
        if box is None:
            return (cx - tw / 2.0, py_d + 0.30 * value_font / k, tw, 0.8 * value_font / k)
        sx = box[0] + (cx - tw / 2.0 - d.box[0]) * k
        sy = box[1] + (py_d + 0.30 * value_font / k - d.box[1]) * k
        return (sx, sy, tw * k, 0.8 * value_font)

    def _fits(py_d: float, *, check_taken: bool) -> bool:
        tb_d: Box = (cx - tw / 2.0, py_d + 0.30 * value_font / k, tw, 0.8 * value_font / k)
        pad_d = 2.0 / k
        if any(_box_overlaps_pad(tb_d, db, pad_d) for db in digit_boxes_d):
            return False
        if box is not None:
            tb_s = _to_screen_text(py_d)
            if tb_s[1] < 0.0 or tb_s[1] + tb_s[3] > HEIGHT:
                return False
            if any(_box_overlaps_pad(tb_s, lb, 2.0) for lb in label_screen_boxes):
                return False
            if check_taken and any(_box_overlaps_pad(tb_s, q, 2.0) for q in taken_texts):
                return False
        else:
            if d.label is not None:
                _, lx, ly, lw, lh = d.label
                if _box_overlaps_pad(tb_d, (lx, ly, lw, lh), pad_d):
                    return False
            if check_taken and any(_box_overlaps_pad(tb_d, q, pad_d) for q in taken_texts):
                return False
        return True

    y_above_part = (row_top_d if wide_val else y) - 8.0 / k - ph
    y_above_member = min(row_top_d, member_top_d) - 8.0 / k - ph
    y_below_digit = digit_bottom_d + 8.0 / k

    if wide_val:
        if _fits(y_above_part, check_taken=False):
            y_above_wide = y_above_part
        elif abs(y_above_member - y_above_part) > 1e-3 and _fits(y_above_member, check_taken=False):
            y_above_wide = y_above_member
        else:
            y_above_wide = y_above_part
        wide_cands: list[float] = [y_above_wide, y_below_digit]
        for py_c in wide_cands:
            if _fits(py_c, check_taken=True):
                return (cx - pw / 2.0, py_c, pw, ph)
        for py_c in wide_cands:
            if _fits(py_c, check_taken=False):
                return (cx - pw / 2.0, py_c, pw, ph)
        return (cx - pw / 2.0, y_above_wide, pw, ph)

    cands: list[float] = [y_above_part]
    if abs(y_above_member - y_above_part) > 1e-3:
        cands.append(y_above_member)
    cands.append(y_below_digit)

    for py_c in cands:
        if _fits(py_c, check_taken=True):
            return (cx - pw / 2.0, py_c, pw, ph)
    for py_c in cands:
        if _fits(py_c, check_taken=False):
            return (cx - pw / 2.0, py_c, pw, ph)
    return (cx - pw / 2.0, y_above_part, pw, ph)


def _part_value_placements(
    a: Actor,
    t: float,
    d: cast.Drawing,
    box: Box,
    text_min: int,
    sh: dict[str, cast.Shift] | None = None,
) -> list[_BoxedPlacement]:
    """Placement decision for every active part value on `a` at `t` (shared by renderer, layout check, and sync)."""
    pws = _part_words(a, t, d, text_min=text_min)
    if text_min <= TEXT_MIN or d.screen is not None or box[2] <= 0.0:
        return [_BoxedPlacement(p, txt, u, None, False, 0.0) for p, txt, u in pws]
    k = box[2] / d.box[2]
    if sh is None:
        sh = shifts(a, t, d)
    rise = RISE * (1.0 - ease((t - a.enter) / ENTER))
    number_font = _number_font(text_min)
    all_vals = [(p, v) for _, _, p, v in a.points if v and not _in_label_value(d, p, text_min)]
    pose_scales = {p: _part_pose_scale(d, sh, p) for p, _ in all_vals}
    forced_outside = a.row_outside | _row_outside_parts(
        d, all_vals, k, text_min, number_font, pose_scales=pose_scales, box=box, sh=sh, rise=rise,
    )
    sb_lim = _actor_screen_bounds(a, box)

    row_solutions: dict[tuple[str, ...], tuple[dict[str, Box], tuple[tuple[str, int, Box], ...]] | None] = {}
    active_by_part: dict[str, str] = {p: txt for p, txt, _ in pws}
    for row in _part_rows(d):
        if _numbered_row(d, row[0]):
            continue
        row_texts = {p: active_by_part[p] for p in row if p in active_by_part}
        if not row_texts:
            continue
        needs_grow = False
        for p, txt in row_texts.items():
            pb_p = _part_box(d, p)
            if pb_p is None:
                continue
            p_sc = _part_pose_scale(d, sh, p)
            if _box_font_size(pb_p.box, txt) * k * p_sc < text_min - 1e-6:
                needs_grow = True
                break
        if needs_grow:
            row_solutions[row] = _grow_row_and_parent(
                d, row, row_texts, k, text_min, box=box, sh=sh, rise=rise, screen_bounds=sb_lim,
            )

    out: list[_BoxedPlacement] = []
    emitted_row_extras: set[tuple[str, ...]] = set()
    for p, txt, u in pws:
        p_scale = _part_pose_scale(d, sh, p)
        unnum_row = _part_row(d, p) if not _numbered_row(d, p) else ()
        if unnum_row and unnum_row in row_solutions:
            sol = row_solutions[unnum_row]
            pb_p = _part_box(d, p)
            if sol is not None and pb_p is not None and p in sol[0]:
                gbox = sol[0][p]
                gpb = dataclasses.replace(pb_p, box=gbox)
                extras: list[tuple[str, int, Box]] = []
                if unnum_row not in emitted_row_extras:
                    emitted_row_extras.add(unnum_row)
                    extras.extend(sol[1])
                    for sib in unnum_row:
                        if sib not in active_by_part and sib in sol[0]:
                            pb_sib = _part_box(d, sib)
                            if pb_sib is not None:
                                extras.append((sib, pb_sib.shape_idx, sol[0][sib]))
                is_grown = any(abs(a_c - b_c) > 1e-3 for a_c, b_c in zip(gbox, pb_p.box)) or bool(extras)
                out.append(_BoxedPlacement(p, txt, u, gpb, True, _box_font_size(gbox, txt), is_grown, False, tuple(extras)))
                continue
            if pb_p is not None:
                f_loc = _box_font_size(pb_p.box, txt)
                if f_loc * k * p_scale >= text_min - 1e-6:
                    out.append(_BoxedPlacement(p, txt, u, pb_p, True, f_loc, False, False))
                else:
                    out.append(_BoxedPlacement(p, txt, u, pb_p, False, 0.0, False, True))
                continue
        pb, fits, f_loc, grown, unfit, extras_single = _fit_part_box_full(
            d, p, txt, k, p_scale, text_min,
            box=box, sh=sh, rise=rise, number_font=number_font,
            forced_outside=forced_outside, screen_bounds=sb_lim,
        )
        out.append(_BoxedPlacement(p, txt, u, pb, fits, f_loc, grown, unfit, extras_single))
    return out


def _said(
    d: cast.Drawing,
    part: str,
    text: str,
    k: float,
    flip: bool = False,
    *,
    value_font: int = VALUE_FONT,
) -> Box:
    """Where a part's words sit, in the host's drawing units: a pill touching the part on the side away
    from the member's middle, so the words of neighbouring parts alternate rather than collide; on the
    other side when other words are already there (`flip`)."""
    x, y, w, h = _extent(d, part)
    pw, ph = len(text) * MONO * value_font / k + value_font / k, 1.5 * value_font / k
    below = (y + h / 2 > d.box[1] + d.box[3] / 2) != flip
    return (x + w / 2 - pw / 2, y + h + 8 / k if below else y - 8 / k - ph, pw, ph)


type _SeatedGuest = tuple[str, float, float, cast.Drawing, dict[str, str]]


def _least(
    d: cast.Drawing,
    seated: dict[str, list[_SeatedGuest]],
    said: dict[str, str],
    *,
    value_font: int = VALUE_FONT,
    text_min: int = TEXT_MIN,
    chapter_said: dict[str, str] | None = None,
) -> float:
    """The least width in px a host is shown at so that what rests in its parts, each at its own least
    size, and its parts' words and theirs all sit apart: scaling the host is the first way to make room.
    `seated`: part -> guests as (id, least px, height / width, its drawing, its parts' words)."""
    number_font = _number_font(text_min)

    def _part_word_boxes(
        drw: cast.Drawing,
        part_said: dict[str, str],
        scale_k: float,
        all_said: dict[str, str] | None = None,
    ) -> list[Box]:
        if not part_said:
            return []
        if text_min <= TEXT_MIN:
            return [_said(drw, p, txt, scale_k, value_font=value_font) for p, txt in part_said.items()]
        numbered_d = _numbered_parts(drw)
        row_src = all_said if all_said is not None else part_said
        forced_out = _row_outside_parts(drw, list(row_src.items()), scale_k, text_min, number_font)
        out_b: list[Box] = []
        outside_items: list[tuple[str, str]] = []
        for part_p, txt in part_said.items():
            pb, inside, _, _, unfit, _ = _fit_part_box_full(
                drw, part_p, txt, scale_k, 1.0, text_min,
                number_font=number_font, forced_outside=forced_out,
            )
            if (inside or unfit) and pb is not None:
                out_b.append(pb.box)
                continue
            outside_items.append((part_p, txt))
        if outside_items:
            pill_map = _part_pill_boxes(
                drw, outside_items, scale_k, [], box=None,
                value_font=value_font, number_font=number_font, text_min=text_min,
                max_nudge_steps=4,
            )
            for part_p, txt in outside_items:
                px_p, py_p, pw_p, ph_p = pill_map[part_p]
                in_row_p = part_p in numbered_d or bool(_numbered_row(drw, part_p))
                if in_row_p and (_part_box(drw, part_p) is not None or _tip_anchor(drw, part_p) is None):
                    tw_p = len(txt) * MONO * value_font / scale_k
                    cx_p = px_p + pw_p / 2.0
                    out_b.append((cx_p - tw_p / 2.0 - 2.0 / scale_k, py_p + 0.30 * value_font / scale_k, tw_p + 4.0 / scale_k, 0.8 * value_font / scale_k))
                else:
                    out_b.append((px_p, py_p, pw_p, ph_p))
        return out_b

    k = 0.2
    while k < 50:  # one member resting in two parts is there at two times: it never meets itself
        # guests apart from guests, words from words; words are drawn over whatever rests in a part
        placed = [(g[0], b, g) for part, guests in seated.items() for g, b in zip(guests, _seats(d, part, [(g[1], g[2]) for g in guests], k))]
        word_boxes: list[tuple[str | None, Box]] = [(None, wb) for wb in _part_word_boxes(d, said, k, chapter_said)]
        for _, (bx, by, bw, _), (_, _, _, gd, gsaid) in placed:  # a guest's own words, where it rests
            kg = bw * k / gd.box[2]
            word_boxes += [(None, (bx + (x - gd.box[0]) * kg / k, by + (y - gd.box[1]) * kg / k, w * kg / k, h * kg / k))
                           for x, y, w, h in _part_word_boxes(gd, gsaid, kg)]
        all_boxes: list[tuple[str | None, Box]] = [(g_id, b) for g_id, b, _ in placed] + word_boxes
        if not any(_overlaps(p, q) and (g is None) == (h is None) and (g is None or g != h)
                   for i, (g, p) in enumerate(all_boxes) for h, q in all_boxes[i + 1:]):
            break
        k *= 1.04
    return k * d.box[2]


@dataclass(frozen=True)
class _CodeRow:
    """One visual row of a code panel (unwrapped or auto-wrapped)."""
    line: int    # 0-based logical line index in Actor.lines
    start: int   # start char offset in Actor.lines[line] (inclusive)
    end: int     # end char offset in Actor.lines[line] (exclusive)
    indent: int  # synthetic continuation spaces prepended before Actor.lines[line][start:end]
    first: bool  # True on the first visual row of a logical line (shows line number)


_CODE_DELIMS = frozenset(",([{:;./=+-*")


def _code_max_cols(w: float, text_min: int) -> int:
    """Maximum characters per visual code row that fit inside width `w` at `text_min` px."""
    return max(1, math.floor((w / text_min - 2 * CODE_PAD) / MONO - CODE_GUTTER))


def _wrap_code_line(line_idx: int, text: str, max_cols: int) -> list[_CodeRow]:
    """Wrap one logical code line to at most `max_cols` columns with hanging continuation indent.

    Prefers whitespace boundaries, then code delimiter boundaries, and falls back to hard character
    breaks for unbreakable tokens. Lines already within `max_cols` return a single unchanged row.
    """
    if len(text) <= max_cols:
        return [_CodeRow(line_idx, 0, len(text), 0, True)]
    lead = len(text) - len(text.lstrip(" "))
    cont = min(lead + 2, max(0, max_cols - 8)) if max_cols > 8 else 0
    rows: list[_CodeRow] = []
    pos = 0
    first = True
    n = len(text)
    while pos < n:
        indent = 0 if first else cont
        avail = max(1, max_cols - indent)
        if n - pos <= avail:
            rows.append(_CodeRow(line_idx, pos, n, indent, first))
            break
        limit = pos + avail
        min_break = (lead + 1) if first and lead < limit else pos + 1
        pref_min = max(min_break, pos + max(1, avail // 3))
        end: int | None = None
        next_pos: int | None = None
        # 1. Prefer whitespace boundary (rightmost space in preferred window, then anywhere after min_break).
        for floor in (pref_min, min_break):
            for k in range(min(n - 1, limit), floor - 1, -1):
                if text[k] == " ":
                    end = k
                    nxt = k + 1
                    while nxt < n and text[nxt] == " ":
                        nxt += 1
                    next_pos = nxt
                    break
            if end is not None:
                break
        # 2. Fall back to breaking after a code delimiter.
        if end is None:
            for floor in (pref_min, min_break):
                for k in range(limit - 1, floor - 2, -1):
                    if k >= pos and text[k] in _CODE_DELIMS and k + 1 > pos:
                        end = k + 1
                        nxt = end
                        while nxt < n and text[nxt] == " ":
                            nxt += 1
                        next_pos = nxt
                        break
                if end is not None:
                    break
        # 3. Hard character break for unbreakable tokens.
        if end is None or end <= pos:
            end = limit
            next_pos = limit
        assert next_pos is not None
        rows.append(_CodeRow(line_idx, pos, end, indent, first))
        pos = next_pos
        first = False
    return rows or [_CodeRow(line_idx, 0, 0, 0, True)]


def _code_rows(lines: Sequence[str], max_cols: int | None = None) -> tuple[_CodeRow, ...]:
    """Visual rows for a code block's logical lines at `max_cols` (None = unwrapped)."""
    if max_cols is None:
        return tuple(_CodeRow(r, 0, len(line), 0, True) for r, line in enumerate(lines))
    return tuple(row for r, line in enumerate(lines) for row in _wrap_code_line(r, line, max_cols))


def _code_metrics(lines: Sequence[str], max_cols: int | None = None) -> tuple[int, int]:
    """(max visual row width in chars, visual row count) for `lines` wrapped to `max_cols`."""
    rows = _code_rows(lines, max_cols)
    max_w = max((r.indent + (r.end - r.start) for r in rows), default=1)
    return max(1, max_w), len(rows)


def _choose_code_cols(
    code: story.Code,
    *,
    shares_beat: bool,
    max_codes: int,
    text_min: int,
) -> int | None:
    """Pick one wrap column width for a code block in a `text_min` > `TEXT_MIN` film, or None if unwrapped."""
    if text_min <= TEXT_MIN:
        return None
    max_len = max((len(line) for line in code.lines), default=0)
    full_cols = _code_max_cols(WIDTH * SAFE[0], text_min)
    if not shares_beat:
        return full_cols if max_len > full_cols else None
    side_cols = _code_max_cols(WIDTH * SAFE[0] * CODE_SHARE, text_min)
    if max_len <= side_cols:
        return None
    max_rows = max(1, math.floor((HEIGHT * SAFE[1] / text_min / max(1, max_codes) - 2 * CODE_PAD) / CODE_LINE))
    cap = min(max_len, full_cols)
    for cols in range(side_cols, cap + 1):
        if len(_code_rows(code.lines, cols)) <= max_rows:
            return None if cols >= max_len else cols
    return full_cols if max_len > full_cols else None


def _code_size(
    code: story.Code,
    w: float,
    h: float,
    *,
    text_min: int = TEXT_MIN,
    max_cols: int | None = None,
) -> tuple[float, float]:
    """A code panel as large as the room w x h lets its type be, and never set under text_min."""
    max_w, n_rows = _code_metrics(code.lines, max_cols)
    ew, eh = (max_w + CODE_GUTTER) * MONO + 2 * CODE_PAD, n_rows * CODE_LINE + 2 * CODE_PAD
    fs = max(text_min, min(w / ew, h / eh))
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


def _pack_bands(
    bands: Sequence[Sequence[str]],
    min_w: dict[str, float],
    nat: dict[str, tuple[float, float]],
    vroom: dict[str, float],
    gap: float,
    x0: float,
    y0: float,
    avail_w: float,
    avail_h: float,
    safe_w: float,
    safe_h: float,
) -> tuple[dict[str, Box], float] | None:
    """Place horizontal bands of actors at pixel widths >= `min_w` inside `(x0, y0, avail_w, avail_h)`.
    Returns `(cells, drawn_area)` or `None` if the bands do not fit."""
    non_empty = [list(b) for b in bands if b]
    if not non_empty:
        return None
    w: dict[str, float] = {a: max(min_w[a], 1.0) for b in non_empty for a in b}
    r: dict[str, float] = {a: nat[a][1] / nat[a][0] for b in non_empty for a in b}
    h: dict[str, float] = {a: w[a] * r[a] for a in w}
    band_w = [sum(w[a] for a in b) + gap * (len(b) - 1) for b in non_empty]
    band_h = [max(h[a] + vroom[a] for a in b) for b in non_empty]
    req_w = max(band_w)
    req_h = sum(band_h) + gap * (len(non_empty) - 1)
    if req_w > avail_w + 0.01 or req_h > avail_h + 0.01:
        return None

    safe_w_c = min(safe_w, avail_w)
    safe_h_c = min(safe_h, avail_h)
    s_ref = max(w[a] / nat[a][0] for a in w)
    w_cap = min(avail_w, max(req_w, safe_w_c))
    h_cap = min(avail_h, max(req_h, HEIGHT * TIGHT_GROW_H))
    spare_h = max(0.0, h_cap - req_h)
    wants_h = [max(0.0, max(nat[a][1] * s_ref + vroom[a] for a in b) - band_h[i]) for i, b in enumerate(non_empty)]
    total_want_h = sum(wants_h)
    if spare_h > 0.5 and total_want_h > 0.5:
        h_budgets = [
            band_h[i] + min(wants_h[i], spare_h * wants_h[i] / total_want_h)
            for i in range(len(non_empty))
        ]
    else:
        h_budgets = list(band_h)

    for i, b in enumerate(non_empty):
        hb = h_budgets[i]
        desired_extra: dict[str, float] = {}
        for a in b:
            max_by_h = max(w[a], (hb - vroom[a]) / r[a])
            target_w = min(nat[a][0] * s_ref, max_by_h)
            desired_extra[a] = max(0.0, target_w - w[a])
        spare_w_i = max(0.0, w_cap - band_w[i])
        total_extra = sum(desired_extra.values())
        if spare_w_i > 0.5 and total_extra > 0.5:
            scale_extra = min(1.0, spare_w_i / total_extra)
            for a in b:
                w[a] += desired_extra[a] * scale_extra
                h[a] = w[a] * r[a]

    band_w = [sum(w[a] for a in b) + gap * (len(b) - 1) for b in non_empty]
    band_h = [max(h[a] + vroom[a] for a in b) for b in non_empty]
    req_w = max(band_w)
    req_h = sum(band_h) + gap * (len(non_empty) - 1)

    gap_u = gap
    if req_w < safe_w_c - 0.5 and req_h < safe_h_c - 0.5:
        u = max(1.0, min(safe_w_c / req_w, safe_h_c / req_h))
        if u > 1.001:
            for a in w:
                w[a] *= u
                h[a] *= u
            gap_u = gap * u
            band_w = [sum(w[a] for a in b) + gap_u * (len(b) - 1) for b in non_empty]
            band_h = [max(h[a] + vroom[a] for a in b) for b in non_empty]
            req_w = max(band_w)
            req_h = sum(band_h) + gap_u * (len(non_empty) - 1)

    left = x0 + (avail_w - req_w) / 2.0
    y = y0 + (avail_h - req_h) / 2.0
    cells: dict[str, Box] = {}
    for i, b in enumerate(non_empty):
        rx = left + (req_w - band_w[i]) / 2.0
        for a in b:
            ay = y + (band_h[i] - (h[a] + vroom[a])) / 2.0
            cells[a] = (rx, ay, w[a], h[a])
            rx += w[a] + gap_u
        y += band_h[i] + gap_u
    area = sum(bw_ * bh_ for _, _, bw_, bh_ in cells.values())
    return cells, area


def _pack_beside(
    left_bands: Sequence[Sequence[str]],
    right_bands: Sequence[Sequence[str]],
    min_w: dict[str, float],
    nat: dict[str, tuple[float, float]],
    vroom: dict[str, float],
    gap: float,
    x0: float,
    y0: float,
    avail_w: float,
    avail_h: float,
    safe_w: float,
    safe_h: float,
) -> tuple[dict[str, Box], float] | None:
    """Place `left_bands` beside `right_bands`, each packed in its own column of `(x0, y0, avail_w, avail_h)`."""
    l_bands = [list(b) for b in left_bands if b]
    r_bands = [list(b) for b in right_bands if b]
    if not l_bands or not r_bands:
        return None

    def min_dims(bs: list[list[str]]) -> tuple[float, float]:
        bw = max(sum(max(min_w[a], 1.0) for a in b) + gap * (len(b) - 1) for b in bs)
        bh = sum(
            max(max(min_w[a], 1.0) * (nat[a][1] / nat[a][0]) + vroom[a] for a in b)
            for b in bs
        ) + gap * (len(bs) - 1)
        return bw, bh

    lw_min, lh_min = min_dims(l_bands)
    rw_min, rh_min = min_dims(r_bands)
    req_w = lw_min + gap + rw_min
    req_h = max(lh_min, rh_min)
    if req_w > avail_w + 0.01 or req_h > avail_h + 0.01:
        return None

    safe_w_c = min(safe_w, avail_w)
    safe_h_c = min(safe_h, avail_h)
    w_cap = min(avail_w, max(req_w, safe_w_c))
    spare_w = max(0.0, w_cap - req_w)
    all_actors = [a for b in l_bands + r_bands for a in b]
    s_ref = max(max(min_w[a], 1.0) / nat[a][0] for a in all_actors)
    l_want = max(0.0, max(sum(nat[a][0] * s_ref for a in b) + gap * (len(b) - 1) for b in l_bands) - lw_min)
    r_want = max(0.0, max(sum(nat[a][0] * s_ref for a in b) + gap * (len(b) - 1) for b in r_bands) - rw_min)
    if spare_w > 0.5 and l_want + r_want > 0.5:
        add_l = min(l_want, spare_w * l_want / (l_want + r_want))
        add_r = min(r_want, spare_w * r_want / (l_want + r_want))
    else:
        add_l, add_r = 0.0, 0.0
    lw_bud = lw_min + add_l
    rw_bud = rw_min + add_r
    total_w = lw_bud + gap + rw_bud
    left_x = x0 + (avail_w - total_w) / 2.0
    l_res = _pack_bands(l_bands, min_w, nat, vroom, gap, left_x, y0, lw_bud, avail_h, lw_bud, safe_h_c)
    r_res = _pack_bands(r_bands, min_w, nat, vroom, gap, left_x + lw_bud + gap, y0, rw_bud, avail_h, rw_bud, safe_h_c)
    if l_res is None or r_res is None:
        return None
    cells = dict(l_res[0])
    cells.update(r_res[0])
    return cells, l_res[1] + r_res[1]


def _layout_tight(
    row: list[str],
    wide: list[str],
    nat: dict[str, tuple[float, float]],
    raw_need: dict[str, float],
    vroom: dict[str, float],
    x0: float,
    y0: float,
    avail_w: float,
    avail_h: float,
    safe_w: float,
    safe_h: float,
) -> dict[str, Box] | None:
    """Crowded 48 px layout: first use spare frame margins and tighter gaps in a single row
    (under / beside / column); if that still cannot meet every member's need, split across two rows."""
    gap = TIGHT_GAP
    min_w = {a: max(raw_need.get(a, 0.0), 1.0) for a in row + wide}

    # Preference 1: single row (or column) using unused margins and tighter gaps
    tier1: list[tuple[float, dict[str, Box]]] = []
    if row and wide:
        t1_cands: tuple[tuple[dict[str, Box], float] | None, ...] = (
            _pack_bands([row, *([a] for a in wide)], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
            _pack_beside([row], [[a] for a in wide], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
            _pack_beside([[a] for a in row], [[a] for a in wide], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
        )
        for res in t1_cands:
            if res is not None:
                tier1.append((res[1], res[0]))
    elif row:
        t1_row: tuple[tuple[dict[str, Box], float] | None, ...] = (
            _pack_bands([row], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
            _pack_bands([[a] for a in row], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
        )
        for res in t1_row:
            if res is not None:
                tier1.append((res[1], res[0]))
    elif wide:
        res_w = _pack_bands([[a] for a in wide], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h)
        if res_w is not None:
            tier1.append((res_w[1], res_w[0]))
    if tier1:
        return max(tier1, key=lambda item: item[0])[1]

    # Preference 2a: split `row` contiguously into two rows (with `wide` under or beside)
    if len(row) >= 2:
        tier2a: list[tuple[tuple[int, float], dict[str, Box]]] = []
        for k in range(1, len(row)):
            top_r, bot_r = row[:k], row[k:]
            balance = -abs(len(top_r) - len(bot_r))
            cands2a: tuple[tuple[dict[str, Box], float] | None, ...] = (
                (
                    _pack_bands([top_r, bot_r, *([a] for a in wide)], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
                    _pack_beside([top_r, bot_r], [[a] for a in wide], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
                )
                if wide
                else (_pack_bands([top_r, bot_r], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),)
            )
            for res in cands2a:
                if res is not None:
                    tier2a.append(((balance, res[1]), res[0]))
        if tier2a:
            return max(tier2a, key=lambda item: item[0])[1]

    # Preference 2b: contiguous two-row split of all non-code drawings (`row + wide`)
    all_items = row + wide
    if len(all_items) >= 2:
        tier2b: list[tuple[tuple[int, float], dict[str, Box]]] = []
        for k in range(1, len(all_items)):
            top_r, bot_r = all_items[:k], all_items[k:]
            res_2b = _pack_bands([top_r, bot_r], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h)
            if res_2b is not None:
                tier2b.append(((-abs(len(top_r) - len(bot_r)), res_2b[1]), res_2b[0]))
        if tier2b:
            return max(tier2b, key=lambda item: item[0])[1]

    # Preference 2c: order-preserving two-row partition when arrival order interleaves tall and short members
    n = len(all_items)
    if n >= 3:
        partitions: list[tuple[list[str], list[str]]] = []
        if n <= 8:
            for mask in range(1, 1 << (n - 1)):
                top_r = [all_items[i] for i in range(n) if i == 0 or not (mask & (1 << (i - 1)))]
                bot_r = [all_items[i] for i in range(1, n) if mask & (1 << (i - 1))]
                if top_r and bot_r:
                    partitions.append((top_r, bot_r))
        else:
            by_h = sorted(
                range(n),
                key=lambda i: min_w[all_items[i]] * (nat[all_items[i]][1] / nat[all_items[i]][0]),
                reverse=True,
            )
            for k in range(1, n):
                top_set = set(by_h[:k])
                partitions.append((
                    [all_items[i] for i in range(n) if i in top_set],
                    [all_items[i] for i in range(n) if i not in top_set],
                ))
        tier2c: list[tuple[tuple[int, float], dict[str, Box]]] = []
        for top_r, bot_r in partitions:
            res_2c = _pack_bands([top_r, bot_r], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h)
            if res_2c is not None:
                tier2c.append(((-abs(len(top_r) - len(bot_r)), res_2c[1]), res_2c[0]))
        if tier2c:
            return max(tier2c, key=lambda item: item[0])[1]

    return None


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
    *,
    text_min: int = TEXT_MIN,
    code_min: int | None = None,
    use_tight: bool | None = None,
    extra_vroom: dict[str, float] | None = None,
    code_wrap: dict[str, int | None] | None = None,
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

    eff_code_min = text_min if code_min is None else code_min
    tight_mode = (text_min > TEXT_MIN) if use_tight is None else use_tight
    code = [a for a in group if a in plan.code]
    raw_need_in = need

    def size(a: str) -> str:
        return _effective_size(plan.cast[member_of(a)], raw_need_in.get(a, 0.0), text_min)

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
    cx_code: float | None = None
    if code:  # one code block takes the side; a second goes under it
        share = 1.0 if len(code) == len(group) else CODE_SHARE
        cw_map = code_wrap or {}
        sizes = [_code_size(plan.code[a], W * share, H / len(code), text_min=eff_code_min, max_cols=cw_map.get(a)) for a in code]
        cw, y = max(w for w, _ in sizes), (HEIGHT - sum(h for _, h in sizes)) / 2
        cx = x0 + W - cw if len(code) < len(group) else (WIDTH - cw) / 2
        cx_code = cx
        for a, (_, h) in zip(code, sizes):
            places[a], y = (cx, y, cw, h), y + h
        W = cx - x0 - 60  # px between the code and the drawings
    if tight_mode and (wide or row or waits) and W <= 0:
        if waits:
            return None
        if crowded is not None:
            crowded.append(True)
        for a in wide + row:
            places[a] = (x0, y0, 0.0, 0.0)
        return places
    raw_need = need
    need = {a: min(v, W, H * nat[a][0] / nat[a][1]) if a in nat else v for a, v in raw_need.items()}  # never more than the frame holds
    clamped = tight_mode and any(a in nat and raw_need.get(a, 0.0) > need[a] + 0.01 for a in group)
    extra_v = extra_vroom or {}
    under = (
        VALUE_ROOM
        if any(
            (a in valued and not drawings[member_of(a)].label)
            or (text_min > TEXT_MIN and extra_v.get(a, 0.0) > 0.0)
            for a in row
        )
        else 0.0
    )  # a labelled member's value is on it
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
    tight_cells: dict[str, Box] | None = None
    if tight_mode and (wide or row) and (best is None or not best[0][0] or clamped):
        tx0, ty0 = TIGHT_MARGIN
        tw = (cx_code - tx0 - 60.0) if cx_code is not None else (WIDTH - 2.0 * tx0)
        th = HEIGHT - 2.0 * ty0
        if tw > 0.0 and th > 0.0:
            vroom_px = 14.0 + 1.5 * _value_font(text_min)
            vroom = {
                a: max(
                    vroom_px if a in valued and drawings[member_of(a)].label is None else 0.0,
                    extra_v.get(a, 0.0) if text_min > TEXT_MIN else 0.0,
                )
                for a in row + wide
            }
            tight_cells = _layout_tight(row, wide, nat, raw_need, vroom, tx0, ty0, tw, th, W, H)
    wait_gap = 0.0
    if tight_cells is not None:
        places.update(tight_cells)
        wait_gap = TIGHT_GAP / 2.0
    elif best is not None and best[2] > 0:
        _, cells, aw, ah, s = best
        if crowded is not None and (not best[0][0] or clamped):
            crowded.append(True)
        left, top = x0 + (W - aw * s) / 2, y0 + (H - ah * s) / 2
        for a, (x, y, w, h) in cells.items():
            places[a] = (left + x * s, top + y * s, w * s, h * s)
        wait_gap = GUTTER * s / 2.0
    if tight_cells is not None or (best is not None and best[2] > 0):
        for a, target in waits.items():  # above the part it will go into, at the size it will rest at
            host = str(target.host)
            part = target.part
            if host not in places or part is None:
                return None
            d, md, (hx, hy, hw, hh) = drawings[target.host.member], drawings[member_of(a)], places[host]
            w = max(DOCK_MIN, raw_need.get(a, 0.0))
            h = w * md.box[3] / md.box[2]
            px = hx + (d.pivots[part][0] - d.box[0]) * hw / d.box[2]
            places[a] = (px - w / 2, hy - wait_gap - h, w, h)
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


GUEST_PAD = 4.0  # px kept between a resting guest (and its words) and neighbouring members/texts in 48 px films
type _GuestError = tuple[str, str, str | None, int, bool]  # (guest_id, dest_s, blocker, size_px, tried_to_min)


@dataclass(frozen=True)
class _GuestSpec:
    id: str
    part: str
    part_box: Box
    tcx: float
    tcy: float
    gw: float
    gh: float
    rel_extras: tuple[Box, ...]


def _box_overlaps_pad(p: Box, q: Box, pad: float = 0.0) -> bool:
    return (
        p[0] < q[0] + q[2] + pad
        and q[0] < p[0] + p[2] + pad
        and p[1] < q[1] + q[3] + pad
        and q[1] < p[1] + p[3] + pad
    )


def _overlap_area(p: Box, q: Box) -> float:
    ox = min(p[0] + p[2], q[0] + q[2]) - max(p[0], q[0])
    oy = min(p[1] + p[3], q[1] + q[3]) - max(p[1], q[1])
    return max(0.0, ox) * max(0.0, oy)


def _part_screen_box(d: cast.Drawing, part: str, host_box: Box) -> Box:
    """Screen-space bounding box of `part` on a host rendered at `host_box`."""
    if not part or part not in d.parts:
        return host_box
    k = host_box[2] / d.box[2]
    px, py, pw, ph = _extent(d, part)
    return (host_box[0] + (px - d.box[0]) * k, host_box[1] + (py - d.box[1]) * k, pw * k, ph * k)


def _member_pill_boxes(
    d: cast.Drawing,
    box: Box,
    part_words: dict[str, str],
    values: Sequence[str],
    value_font: int,
    number_font: int,
    *,
    text_min: int = TEXT_MIN,
    forced_outside: frozenset[str] = frozenset(),
) -> list[Box]:
    """Screen-space boxes of pills and numbered-part digits drawn outside or over `d` at `box`."""
    if d.screen is not None or box[2] <= 0.0:
        return []
    k = box[2] / d.box[2]
    out: list[Box] = []
    taken: list[Box] = []
    label_sboxes: list[Box] = (
        [(box[0] + (d.label[1] - d.box[0]) * k, box[1] + (d.label[2] - d.box[1]) * k, d.label[3] * k, d.label[4] * k)]
        if d.label is not None
        else []
    )
    eff_outside = forced_outside | _row_outside_parts(
        d, list(part_words.items()), k, text_min, number_font, box=box,
    )
    outside_items: list[tuple[str, str]] = []
    for part, ptext in part_words.items():
        if not ptext or part not in d.parts:
            continue
        _, inside, _, _, unfit, _ = _fit_part_box_full(
            d, part, ptext, k, 1.0, text_min,
            box=box, number_font=number_font, forced_outside=eff_outside,
        )
        if inside or unfit:
            continue
        outside_items.append((part, ptext))
    pill_map = _part_pill_boxes(
        d, outside_items, k, taken, box=box, label_screen_boxes=label_sboxes,
        value_font=value_font, number_font=number_font, text_min=text_min,
    )
    for part, _ in outside_items:
        sx1, sy1, sw1, sh1 = pill_map[part]
        b1: Box = (box[0] + (sx1 - d.box[0]) * k, box[1] + (sy1 - d.box[1]) * k, sw1 * k, sh1 * k)
        taken.append(b1)
        out.append(b1)
    if d.label is None:
        for vtext in values:
            if not vtext:
                continue
            pw = (len(vtext) * MONO + 1.0) * value_font
            ph = 1.5 * value_font
            out.append((box[0] + box[2] / 2.0 - pw / 2.0, box[1] + box[3] + 14.0, pw, ph))
    for p in _shown_numbered_parts(d, k, text_min):
        nx_p, _, nw_p, _ = _extent(d, p)
        num_m = re.search(r"\d+$", p)
        if num_m is None:
            continue
        tx = box[0] + (nx_p - d.box[0] + nw_p / 2.0) * k
        ty = box[1] + (d.box[3] - cast.PAD) * k + number_font
        tw = len(num_m[0]) * MONO * number_font
        out.append((tx - tw / 2.0, ty - 0.72 * number_font, tw, 0.8 * number_font))
    return out


def _host_own_text_boxes(
    d: cast.Drawing,
    box: Box,
    has_label_words: bool,
    part_words: dict[str, str],
    values: Sequence[str],
    value_font: int,
    number_font: int,
    *,
    skip_label_parts: frozenset[str] = frozenset(),
    text_min: int = TEXT_MIN,
    forced_outside: frozenset[str] = frozenset(),
) -> list[Box]:
    """Screen-space boxes of a host's own texts (label, part pills, boxed part values, value pills, numbered-part digits)."""
    out = _member_pill_boxes(
        d, box, part_words, values, value_font, number_font,
        text_min=text_min, forced_outside=forced_outside,
    )
    if d.screen is None and box[2] > 0.0:
        k = box[2] / d.box[2]
        if text_min > TEXT_MIN:
            eff_outside = forced_outside | _row_outside_parts(
                d, list(part_words.items()), k, text_min, number_font, box=box,
            )
            for part, ptext in part_words.items():
                if not ptext or part not in d.parts or part in skip_label_parts:
                    continue
                pb, inside, _, _ = _fit_part_box(
                    d, part, ptext, k, 1.0, text_min,
                    box=box, number_font=number_font, forced_outside=eff_outside,
                )
                if inside and pb is not None:
                    bx, by, bw, bh = pb.box
                    out.append((box[0] + (bx - d.box[0]) * k, box[1] + (by - d.box[1]) * k, bw * k, bh * k))
        if (
            d.label is not None
            and has_label_words
            and d.label[0] not in skip_label_parts
        ):
            _, lx, ly, lw, lh = d.label
            out.append((box[0] + (lx - d.box[0]) * k, box[1] + (ly - d.box[1]) * k, lw * k, lh * k))
    return out


def _guest_bounds(
    host_box: Box,
    gw: float,
    gh: float,
    rel_extras: Sequence[Box],
    margin: tuple[float, float] = TIGHT_MARGIN,
) -> tuple[float, float, float, float] | None:
    """Allowed `(cx_min, cx_max, cy_min, cy_max)` keeping guest + extras inside the frame's
    margins (`TIGHT_MARGIN`) and over `host_box`."""
    mx, my = margin
    f_cx_lo = mx + gw / 2.0
    f_cx_hi = WIDTH - mx - gw / 2.0
    f_cy_lo = my + gh / 2.0
    f_cy_hi = HEIGHT - my - gh / 2.0
    for rx, ry, rw, rh in rel_extras:
        f_cx_lo = max(f_cx_lo, mx + gw / 2.0 - rx)
        f_cx_hi = min(f_cx_hi, WIDTH - mx + gw / 2.0 - (rx + rw))
        f_cy_lo = max(f_cy_lo, my + gh / 2.0 - ry)
        f_cy_hi = min(f_cy_hi, HEIGHT - my + gh / 2.0 - (ry + rh))
    if f_cx_lo > f_cx_hi + 1e-6 or f_cy_lo > f_cy_hi + 1e-6:
        return None
    hx, hy, hw, hh = host_box
    cx_lo = max(f_cx_lo, min(hx, f_cx_hi))
    cx_hi = min(f_cx_hi, max(hx + hw, f_cx_lo))
    cy_lo = max(f_cy_lo, min(hy, f_cy_hi))
    cy_hi = min(f_cy_hi, max(hy + hh, f_cy_lo))
    if cx_lo > cx_hi + 1e-6 or cy_lo > cy_hi + 1e-6:
        return None
    return cx_lo, cx_hi, cy_lo, cy_hi


def _in_frame_margin(box: Box, margin: tuple[float, float] = TIGHT_MARGIN) -> bool:
    mx, my = margin
    return (
        box[0] >= mx - 1e-6
        and box[1] >= my - 1e-6
        and box[0] + box[2] <= WIDTH - mx + 1e-6
        and box[1] + box[3] <= HEIGHT - my + 1e-6
    )


def _dedup_coords(vals: Sequence[float], lo: float, hi: float) -> list[float]:
    seen: set[int] = set()
    out: list[float] = []
    for v in vals:
        if v < lo - 1e-6 or v > hi + 1e-6:
            continue
        c = min(max(v, lo), hi)
        key = round(c * 10.0)
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def _guest_boxes_at(cx: float, cy: float, gw: float, gh: float, rel_extras: Sequence[Box]) -> list[Box]:
    gx, gy = cx - gw / 2.0, cy - gh / 2.0
    return [(gx, gy, gw, gh), *((gx + rx, gy + ry, rw, rh) for rx, ry, rw, rh in rel_extras)]


def _find_guest_spot(
    tcx: float,
    tcy: float,
    host_box: Box,
    gw: float,
    gh: float,
    rel_extras: Sequence[Box],
    obstacles: Sequence[tuple[str, Box]],
    pad: float = GUEST_PAD,
) -> tuple[float, float] | None:
    """Closest centre `(cx, cy)` to `(tcx, tcy)` inside frame margins and over `host_box` clear of `obstacles`."""
    bounds = _guest_bounds(host_box, gw, gh, rel_extras)
    if bounds is None:
        return None
    cx_lo, cx_hi, cy_lo, cy_hi = bounds
    all_rel: tuple[Box, ...] = ((0.0, 0.0, gw, gh), *rel_extras)

    def ok(cx: float, cy: float) -> bool:
        gbox: Box = (cx - gw / 2.0, cy - gh / 2.0, gw, gh)
        if not _overlaps(gbox, host_box):
            return False
        boxes = _guest_boxes_at(cx, cy, gw, gh, rel_extras)
        if not all(_in_frame_margin(b) for b in boxes):
            return False
        return not any(_box_overlaps_pad(b, ob, pad) for b in boxes for _, ob in obstacles)

    c0x = min(max(tcx, cx_lo), cx_hi)
    c0y = min(max(tcy, cy_lo), cy_hi)
    if ok(c0x, c0y):
        return (c0x, c0y)

    xs_raw: list[float] = [c0x, cx_lo, cx_hi, host_box[0] + host_box[2] / 2.0]
    ys_raw: list[float] = [c0y, cy_lo, cy_hi, host_box[1] + host_box[3] / 2.0]
    for _, (ox, oy, ow, oh) in obstacles:
        for rx, ry, rw, rh in all_rel:
            xs_raw.append(ox - pad - (rx + rw) + gw / 2.0)
            xs_raw.append(ox + ow + pad - rx + gw / 2.0)
            ys_raw.append(oy - pad - (ry + rh) + gh / 2.0)
            ys_raw.append(oy + oh + pad - ry + gh / 2.0)
    xs = _dedup_coords(xs_raw, cx_lo, cx_hi)
    ys = _dedup_coords(ys_raw, cy_lo, cy_hi)
    cands = sorted(((cx, cy) for cx in xs for cy in ys), key=lambda p: math.hypot(p[0] - tcx, p[1] - tcy))
    for cx, cy in cands:
        if ok(cx, cy):
            return (cx, cy)
    return None


def _first_guest_blocker(
    tcx: float,
    tcy: float,
    host_box: Box,
    gw: float,
    gh: float,
    rel_extras: Sequence[Box],
    obstacles: Sequence[tuple[str, Box]],
    host_id: str,
) -> str | None:
    """Identify the obstacle most blocking a guest at its ideal clamped position over `host_box`."""
    bounds = _guest_bounds(host_box, gw, gh, rel_extras)
    if bounds is not None:
        cx_lo, cx_hi, cy_lo, cy_hi = bounds
        cx = min(max(tcx, cx_lo), cx_hi)
        cy = min(max(tcy, cy_lo), cy_hi)
    else:
        mx, my = TIGHT_MARGIN
        cx = min(max(tcx, mx + gw / 2.0), WIDTH - mx - gw / 2.0)
        cy = min(max(tcy, my + gh / 2.0), HEIGHT - my - gh / 2.0)
    boxes = _guest_boxes_at(cx, cy, gw, gh, rel_extras)
    best_name: str | None = None
    best_score: tuple[int, float] = (-1, -1.0)
    for obs_name, ob in obstacles:
        area = sum(_overlap_area(b, ob) for b in boxes)
        if area <= 0.0:
            if any(_box_overlaps_pad(b, ob, GUEST_PAD) for b in boxes):
                area = 0.01
            else:
                continue
        non_host = 1 if obs_name != host_id else 0
        score = (non_host, area)
        if score > best_score:
            best_score = score
            best_name = obs_name
    return best_name


def _solve_host_guests_at_size(
    specs: Sequence[_GuestSpec],
    host_box: Box,
    obstacles: Sequence[tuple[str, Box]],
    pad: float,
) -> list[PosePoint] | None:
    """Place one or more guests on one host at fixed sizes, over `host_box`, in frame, apart from
    `obstacles` and from each other. Returns PosePoints in `specs` order, or None."""
    m = len(specs)
    if m == 0:
        return []
    if m == 1:
        sp = specs[0]
        spot = _find_guest_spot(sp.tcx, sp.tcy, host_box, sp.gw, sp.gh, sp.rel_extras, obstacles, pad)
        return [(spot[0], spot[1], sp.gw)] if spot is not None else None

    def try_sequential(order_idxs: Sequence[int], targets: dict[int, tuple[float, float]]) -> list[PosePoint] | None:
        placed: dict[int, PosePoint] = {}
        cur_obs = list(obstacles)
        for idx in order_idxs:
            sp = specs[idx]
            tx, ty = targets[idx]
            spot = _find_guest_spot(tx, ty, host_box, sp.gw, sp.gh, sp.rel_extras, cur_obs, pad)
            if spot is None:
                return None
            placed[idx] = (spot[0], spot[1], sp.gw)
            for b in _guest_boxes_at(spot[0], spot[1], sp.gw, sp.gh, sp.rel_extras):
                cur_obs.append((sp.id, b))
        return [placed[i] for i in range(m)]

    # 1. Group guests sharing a part symmetrically along that part's longer side, then place sequentially
    by_part: dict[str, list[int]] = {}
    for i, sp in enumerate(specs):
        by_part.setdefault(sp.part, []).append(i)
    if any(len(g_idxs) >= 2 for g_idxs in by_part.values()):
        sym_targets: dict[int, tuple[float, float]] = {i: (sp.tcx, sp.tcy) for i, sp in enumerate(specs)}
        for g_idxs in by_part.values():
            if len(g_idxs) < 2:
                continue
            pb = specs[g_idxs[0]].part_box
            col = pb[3] >= pb[2]
            if col:
                spans = [specs[i].gh for i in g_idxs]
                total = sum(spans) + pad * (len(g_idxs) - 1)
                at = specs[g_idxs[0]].tcy - total / 2.0
                for i, h_i in zip(g_idxs, spans):
                    sym_targets[i] = (specs[i].tcx, at + h_i / 2.0)
                    at += h_i + pad
            else:
                spans = [specs[i].gw for i in g_idxs]
                total = sum(spans) + pad * (len(g_idxs) - 1)
                at = specs[g_idxs[0]].tcx - total / 2.0
                for i, w_i in zip(g_idxs, spans):
                    sym_targets[i] = (at + w_i / 2.0, specs[i].tcy)
                    at += w_i + pad
        if (res := try_sequential(range(m), sym_targets)) is not None:
            return res

    # 2. Direct sequential placement around each guest's own part centre
    raw_targets = {i: (sp.tcx, sp.tcy) for i, sp in enumerate(specs)}
    if (res := try_sequential(range(m), raw_targets)) is not None:
        return res

    # 3. Stacked vertically over host (sorted top to bottom by target part centre)
    mx, my = TIGHT_MARGIN
    hx, hy, hw, hh = host_box
    v_order = sorted(range(m), key=lambda i: (specs[i].tcy, i))
    v_top_ov = [max((max(0.0, -ry) for _, ry, _, _ in specs[i].rel_extras), default=0.0) for i in v_order]
    v_bot_ov = [max((max(0.0, ry + rh - specs[i].gh) for _, ry, _, rh in specs[i].rel_extras), default=0.0) for i in v_order]
    v_slots = [v_top_ov[j] + specs[i].gh + v_bot_ov[j] for j, i in enumerate(v_order)]
    v_total = sum(v_slots) + pad * (m - 1)
    if v_total <= HEIGHT - 2.0 * my + 1e-6:
        offsets_y: list[float] = []
        acc = 0.0
        for j, i in enumerate(v_order):
            offsets_y.append(acc + v_top_ov[j] + specs[i].gh / 2.0)
            acc += v_slots[j] + pad
        cx_lo, cx_hi = mx, float(WIDTH) - mx
        for i in v_order:
            b_i = _guest_bounds(host_box, specs[i].gw, specs[i].gh, specs[i].rel_extras)
            if b_i is None:
                cx_lo, cx_hi = 1.0, 0.0
                break
            cx_lo = max(cx_lo, b_i[0])
            cx_hi = min(cx_hi, b_i[1])
        if cx_lo <= cx_hi + 1e-6:
            avg_tx = sum(specs[i].tcx for i in v_order) / m
            avg_ty = sum(specs[i].tcy for i in v_order) / m
            top0 = avg_ty - v_total / 2.0
            top_lo, top_hi = my, max(my, HEIGHT - my - v_total)
            xs_v_raw: list[float] = [avg_tx, cx_lo, cx_hi, hx + hw / 2.0]
            ts_v_raw: list[float] = [top0, top_lo, top_hi, hy + hh / 2.0 - v_total / 2.0]
            for _, (ox, oy, ow, oh) in obstacles:
                for j, i in enumerate(v_order):
                    sp = specs[i]
                    off_y = offsets_y[j]
                    for rx, ry, rw, rh in ((0.0, 0.0, sp.gw, sp.gh), *sp.rel_extras):
                        xs_v_raw.append(ox - pad - (rx + rw) + sp.gw / 2.0)
                        xs_v_raw.append(ox + ow + pad - rx + sp.gw / 2.0)
                        ts_v_raw.append(oy - pad - (ry + rh) + sp.gh / 2.0 - off_y)
                        ts_v_raw.append(oy + oh + pad - ry + sp.gh / 2.0 - off_y)
            xs_v = _dedup_coords(xs_v_raw, cx_lo, cx_hi)
            ts_v = _dedup_coords(ts_v_raw, top_lo, top_hi)
            for cx, top in sorted(((x, y) for x in xs_v for y in ts_v), key=lambda p: math.hypot(p[0] - avg_tx, p[1] - top0)):
                ok_v = True
                pos_v: dict[int, PosePoint] = {}
                for j, i in enumerate(v_order):
                    sp = specs[i]
                    cy = top + offsets_y[j]
                    gbox: Box = (cx - sp.gw / 2.0, cy - sp.gh / 2.0, sp.gw, sp.gh)
                    if not _overlaps(gbox, host_box):
                        ok_v = False
                        break
                    gboxes = _guest_boxes_at(cx, cy, sp.gw, sp.gh, sp.rel_extras)
                    if not all(_in_frame_margin(b) for b in gboxes):
                        ok_v = False
                        break
                    if any(_box_overlaps_pad(b, ob, pad) for b in gboxes for _, ob in obstacles):
                        ok_v = False
                        break
                    pos_v[i] = (cx, cy, sp.gw)
                if ok_v:
                    return [pos_v[i] for i in range(m)]

    # 4. Row horizontally over host (sorted left to right by target part centre)
    h_order = sorted(range(m), key=lambda i: (specs[i].tcx, i))
    h_left_ov = [max((max(0.0, -rx) for rx, _, _, _ in specs[i].rel_extras), default=0.0) for i in h_order]
    h_right_ov = [max((max(0.0, rx + rw - specs[i].gw) for rx, _, rw, _ in specs[i].rel_extras), default=0.0) for i in h_order]
    h_slots = [h_left_ov[j] + specs[i].gw + h_right_ov[j] for j, i in enumerate(h_order)]
    h_total = sum(h_slots) + pad * (m - 1)
    if h_total <= WIDTH - 2.0 * mx + 1e-6:
        offsets_x: list[float] = []
        acc_x = 0.0
        for j, i in enumerate(h_order):
            offsets_x.append(acc_x + h_left_ov[j] + specs[i].gw / 2.0)
            acc_x += h_slots[j] + pad
        cy_lo, cy_hi = my, float(HEIGHT) - my
        for i in h_order:
            b_i = _guest_bounds(host_box, specs[i].gw, specs[i].gh, specs[i].rel_extras)
            if b_i is None:
                cy_lo, cy_hi = 1.0, 0.0
                break
            cy_lo = max(cy_lo, b_i[2])
            cy_hi = min(cy_hi, b_i[3])
        if cy_lo <= cy_hi + 1e-6:
            avg_tx = sum(specs[i].tcx for i in h_order) / m
            avg_ty = sum(specs[i].tcy for i in h_order) / m
            left0 = avg_tx - h_total / 2.0
            left_lo, left_hi = mx, max(mx, WIDTH - mx - h_total)
            ls_h_raw: list[float] = [left0, left_lo, left_hi, hx + hw / 2.0 - h_total / 2.0]
            ys_h_raw: list[float] = [avg_ty, cy_lo, cy_hi, hy + hh / 2.0]
            for _, (ox, oy, ow, oh) in obstacles:
                for j, i in enumerate(h_order):
                    sp = specs[i]
                    off_x = offsets_x[j]
                    for rx, ry, rw, rh in ((0.0, 0.0, sp.gw, sp.gh), *sp.rel_extras):
                        ls_h_raw.append(ox - pad - (rx + rw) + sp.gw / 2.0 - off_x)
                        ls_h_raw.append(ox + ow + pad - rx + sp.gw / 2.0 - off_x)
                        ys_h_raw.append(oy - pad - (ry + rh) + sp.gh / 2.0)
                        ys_h_raw.append(oy + oh + pad - ry + sp.gh / 2.0)
            ls_h = _dedup_coords(ls_h_raw, left_lo, left_hi)
            ys_h = _dedup_coords(ys_h_raw, cy_lo, cy_hi)
            for left, cy in sorted(((x, y) for x in ls_h for y in ys_h), key=lambda p: math.hypot(p[0] - left0, p[1] - avg_ty)):
                ok_h = True
                pos_h: dict[int, PosePoint] = {}
                for j, i in enumerate(h_order):
                    sp = specs[i]
                    cx = left + offsets_x[j]
                    gbox = (cx - sp.gw / 2.0, cy - sp.gh / 2.0, sp.gw, sp.gh)
                    if not _overlaps(gbox, host_box):
                        ok_h = False
                        break
                    gboxes = _guest_boxes_at(cx, cy, sp.gw, sp.gh, sp.rel_extras)
                    if not all(_in_frame_margin(b) for b in gboxes):
                        ok_h = False
                        break
                    if any(_box_overlaps_pad(b, ob, pad) for b in gboxes for _, ob in obstacles):
                        ok_h = False
                        break
                    pos_h[i] = (cx, cy, sp.gw)
                if ok_h:
                    return [pos_h[i] for i in range(m)]

    # 5. Reverse arrival order fallback
    if (res := try_sequential(list(reversed(range(m))), raw_targets)) is not None:
        return res
    return None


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


def _chapter_lines(text: str) -> tuple[dict[tuple[int, int], int], dict[int, int], dict[tuple[int, int], str]]:
    """Map (sentence_idx, change_idx) -> 1-based line number, beat_idx -> line number, and raw `> ...` line."""
    change_lines: dict[tuple[int, int], int] = {}
    beat_lines: dict[int, int] = {}
    change_raw: dict[tuple[int, int], str] = {}
    beat_idx = -1
    sent_idx = -1
    chg_idx = 0
    for line_no, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("B "):
            beat_idx += 1
            beat_lines[beat_idx] = line_no
        elif s.startswith("S "):
            sent_idx += 1
            chg_idx = 0
        elif s.startswith("> ") and sent_idx >= 0:
            change_lines[(sent_idx, chg_idx)] = line_no
            change_raw[(sent_idx, chg_idx)] = s
            chg_idx += 1
    return change_lines, beat_lines, change_raw


def _part_opacity(d: cast.Drawing, pose_name: str, part: str) -> float:
    """Effective opacity of `part` in `pose_name`, multiplying through its nesting ancestors."""
    pose = d.poses.get(pose_name, {})
    op = 1.0
    p = part
    while p:
        op *= pose.get(p, cast.Shift()).opacity
        p = d.nesting.get(p, "")
    return op


def hidden_parts(member: story.Member, d: cast.Drawing) -> dict[str, tuple[str, ...]]:
    """Parts of `member` hidden in at least one pose, mapped to the poses that show them."""
    out: dict[str, tuple[str, ...]] = {}
    for part in member.parts:
        if part not in d.parts:
            continue
        showing = tuple(p for p in member.poses if _part_opacity(d, p, part) > 1e-6)
        if len(showing) < len(member.poses):
            out[part] = showing
    return out


def _cue_suffix(c: direction.Direction, sen: story.Sentence, raw: str | None) -> str:
    if raw is not None and (m := re.search(r"\s@\S+$", raw)):
        return m.group(0)
    cue = c.cue
    if cue is not None and 0 <= cue < len(sen.words):
        word = sen.words[cue]
        nth = sum(1 for w in sen.words[:cue + 1] if story._same(w, word))
        return f" @{word}#{nth}" if nth > 1 else f" @{word}"
    return ""


def _direction_line(c: direction.Direction, sen: story.Sentence, raw: str | None) -> str:
    if raw is not None:
        return raw
    return f"> {direction.written(c)}{_cue_suffix(c, sen, None)}"


def _rendered_opacity(a: Actor, t: float, d: cast.Drawing, part: str) -> float:
    """Effective opacity of `part` on `a` as `frame` draws it at `t`, via `shifts` and nesting."""
    sh = shifts(a, t, d)
    op = 1.0
    p = part
    while p:
        op *= max(0.0, sh.get(p, cast.Shift()).opacity)
        p = d.nesting.get(p, "")
    return op


def _rendered_pose(a: Actor, t: float) -> str:
    """The target pose `shifts` has reached or is easing toward on `a` at `t`."""
    _, _, to = a.poses[0]
    for start, _, g in a.poses:
        if t < start - EPS:
            break
        to = g
    return to


def _hidden_reason(
    who: direction.InstanceName,
    part: str,
    cur_pose: str,
    member: story.Member,
    d: cast.Drawing,
    offending: str,
    cue_sfx: str,
    *,
    before_only: bool = False,
) -> str:
    when = "before this cue" if before_only else "at or before this cue"
    showing = [p for p in member.poses if _part_opacity(d, p, part) > 1e-6]
    if len(showing) == 1:
        pose_line = f"> {who}.{showing[0]}" + ("" if before_only else cue_sfx)
        return (
            f"`{who}.{part}` is hidden until the pose `{showing[0]}`: "
            f"pose `{who}.{showing[0]}` first, {when}. "
            f"Replace `{offending}` with `{pose_line}` then `{offending}`."
        )
    if showing:
        listed = ", ".join(f"`{p}`" for p in showing)
        pose_line = f"> {who}.{showing[0]}" + ("" if before_only else cue_sfx)
        return (
            f"`{who}.{part}` is hidden in pose `{cur_pose}` (shown in {listed}): "
            f"pose `{who}.{showing[0]}` first, {when}. "
            f"Replace `{offending}` with `{pose_line}` then `{offending}`."
        )
    return (
        f"`{who}.{part}` is hidden in every pose of `{who.member}` (`{offending}`): "
        f"show it in a pose of `cast/{who.member}.txt` or target a visible part."
    )


type ChapterFaultKind = Literal["lit_hidden_part", "hidden_target", "lit_empty_label"]


def timeline_faults(
    timeline: Timeline,
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: Sequence[words.Spoken] | None = None,
    *,
    text: str | None = None,
) -> list[tuple[int, int, float, ChapterFaultKind, str, str]]:
    """Decide `lit_hidden_part`, `hidden_target` and `lit_empty_label` from the staged `timeline` using
    the renderer's own functions (`presence`, `shifts`, `_label_words`, `_pieces`, `FADE`, `LINK`).
    Returns `(sentence_idx, line_no, t_show, kind, who, reason)`."""
    change_lines, _, change_raw = _chapter_lines(text) if text is not None else ({}, {}, {})
    byid: dict[str, Actor] = {a.id: a for a in timeline.tracks}
    faults: list[tuple[int, int, float, ChapterFaultKind, str, str]] = []
    used_points: dict[tuple[str, int, str], int] = {}
    used_moves: dict[tuple[str, int], int] = {}

    for k, sen in enumerate(chapter.sentences):
        if k >= len(timeline.sentences):
            break
        s0, s1 = timeline.sentences[k]
        sp = spoken[k] if spoken is not None and k < len(spoken) else None

        for chg_idx, c in enumerate(sen.changes):
            line = change_lines.get((k, chg_idx), k + 1)
            raw_line = change_raw.get((k, chg_idx))
            offending = _direction_line(c, sen, raw_line)
            cue_sfx = _cue_suffix(c, sen, raw_line)
            match c:
                case direction.Light(who=who, part=part, value=value, cue=cue):
                    who_id = str(who)
                    part_s = str(part)
                    actor = byid.get(who_id)
                    member = plan.cast.get(who.member)
                    d = drawings.get(who.member)
                    if actor is None or member is None or d is None:
                        continue
                    if sp is not None:
                        t0 = s0 + (sp.starts[cue] if cue is not None and cue < len(sp.starts) else 0.0)
                    else:
                        pts = [p[0] for p in actor.points if p[2] == part_s and abs(p[1] - (s1 + FADE)) < 1e-6]
                        idx = used_points.get((who_id, k, part_s), 0)
                        t0 = pts[idx] if idx < len(pts) else s0
                        used_points[(who_id, k, part_s)] = idx + 1
                    t_show = t0 + FADE
                    t_rep = min(t_show, s1)
                    if presence(actor, t_show) <= 1e-6:
                        why = (
                            f"`{who}.{part_s}` is not on screen at this cue because `{who}` has already exited "
                            f"(`{offending}`): remove `> {who}.exit` or move it after this sentence."
                            if t_show >= actor.leave - EPS
                            else f"`{who}.{part_s}` is not on screen at this cue (`{offending}`): "
                            f"pose `> {who}.{member.poses[0]}` first, then `{offending}`."
                        )
                        faults.append((k, line, t_rep, "lit_hidden_part", f"{who}.{part_s}", why))
                        continue
                    if d.screen is None and _rendered_opacity(actor, t_show, d, part_s) <= 1e-6:
                        cur_pose = _rendered_pose(actor, t_show)
                        faults.append((
                            k,
                            line,
                            t_rep,
                            "lit_hidden_part",
                            f"{who}.{part_s}",
                            _hidden_reason(who, part_s, cur_pose, member, d, offending, cue_sfx),
                        ))
                    if d.screen is None and _in_label(d, part_s):
                        label_name, _, _ = _label_words(actor, t_show, d, text_min=timeline.text_min)
                        if not label_name:
                            extra = (
                                " (a value naming a later chapter's term is withheld until that chapter)"
                                if value
                                else ""
                            )
                            fix_line = f"> {who}.{part_s} (text){cue_sfx}"
                            faults.append((
                                k,
                                line,
                                t_rep,
                                "lit_empty_label",
                                f"{who}.{part_s}",
                                f"`{who}.{part_s}` is a label with no words yet{extra}: write a value in parentheses "
                                f"(`{who}.{part_s} (text)`), give `{who.member}` quoted words in its C line, "
                                f"or write a value on `{who}` first. Replace `{offending}` with `{fix_line}`.",
                            ))
                case direction.Move(who=who, to=to, cue=cue):
                    match to:
                        case direction.Home():
                            pass
                        case direction.Target(host=host, part=part):
                            host_id = str(host)
                            host_actor = byid.get(host_id)
                            member = plan.cast.get(host.member)
                            d = drawings.get(host.member)
                            if host_actor is None:
                                continue
                            if sp is not None:
                                t_show = s0 + (sp.starts[cue] if cue is not None and cue < len(sp.starts) else 0.0)
                            else:
                                mover = byid.get(str(who))
                                ms = [
                                    m.t1 for m in (mover.moves if mover is not None else ())
                                    if m.dock_to is not None and s0 - 1e-6 <= m.t1 <= s1 + 1e-6
                                ]
                                idx = used_moves.get((str(who), k), 0)
                                t_show = ms[idx] if idx < len(ms) else s0
                                used_moves[(str(who), k)] = idx + 1
                            t_rep = min(t_show, s1)
                            target_name = f"{host}.{part}" if part is not None else host_id
                            if presence(host_actor, t_show) <= 1e-6:
                                pose_intro = (
                                    f"pose `> {host}.{member.poses[0]}`"
                                    if member is not None
                                    else f"bring `{host}` on screen"
                                )
                                why = (
                                    f"`{target_name}` is not on screen at this cue because `{host}` has already exited "
                                    f"(`{offending}`): remove `> {host}.exit` or move it after this sentence."
                                    if t_show >= host_actor.leave - EPS
                                    else f"`{target_name}` is not on screen at this cue (`{offending}`): "
                                    f"{pose_intro} first, then `{offending}`."
                                )
                                faults.append((k, line, t_rep, "hidden_target", target_name, why))
                            elif part is not None and member is not None and d is not None and d.screen is None:
                                part_s = str(part)
                                if _rendered_opacity(host_actor, t_show, d, part_s) <= 1e-6:
                                    cur_pose = _rendered_pose(host_actor, t_show)
                                    if _part_opacity(d, cur_pose, part_s) > 1e-6 and part_s in _pieces(host_actor, d):
                                        why = (
                                            f"`{host}.{part_s}` is a piece hidden until it is first pointed at: "
                                            f"point at `{host}.{part_s}` before this cue. "
                                            f"Replace `{offending}` with `> {host}.{part_s}` then `{offending}`."
                                        )
                                    else:
                                        why = _hidden_reason(
                                            host, part_s, cur_pose, member, d, offending, cue_sfx, before_only=True
                                        )
                                    faults.append((k, line, t_rep, "hidden_target", f"{host}.{part_s}", why))
                        case _ as never:
                            assert_never(never)
                case direction.Link(who=who, other=other, cue=cue):
                    who_id, other_id = str(who), str(other)
                    a_who, a_other = byid.get(who_id), byid.get(other_id)
                    link_actor = byid.get(f"{who_id}--{other_id}")
                    if sp is not None:
                        t0 = s0 + (sp.starts[cue] if cue is not None and cue < len(sp.starts) else 0.0)
                    elif link_actor is not None:
                        t0 = link_actor.enter
                    else:
                        t0 = s0
                    t_show = t0 + LINK
                    t_rep = min(t_show, s1)
                    for endpoint, actor in ((who, a_who), (other, a_other)):
                        if actor is not None and presence(actor, t_show) <= 1e-6:
                            ep_id = str(endpoint)
                            ep_member = plan.cast.get(endpoint.member)
                            pose_intro = (
                                f"pose `> {ep_id}.{ep_member.poses[0]}`"
                                if ep_member is not None
                                else f"bring `{ep_id}` on screen"
                            )
                            why = (
                                f"`{ep_id}` is not on screen at this cue because `{ep_id}` has already exited "
                                f"(`{offending}`): remove `> {ep_id}.exit` or move it after this sentence."
                                if t_show >= actor.leave - EPS
                                else f"`{ep_id}` is not on screen at this cue (`{offending}`): "
                                f"{pose_intro} first, then `{offending}`."
                            )
                            faults.append((k, line, t_rep, "hidden_target", ep_id, why))
                case (
                    direction.Pose()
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

    return faults


def check_timeline(
    timeline: Timeline,
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: Sequence[words.Spoken] | None = None,
    *,
    text: str | None = None,
) -> None:
    """Refuse a staged chapter that lights a hidden/absent part, moves or links to a hidden/absent target,
    or lights a label that has no words at that moment."""
    faults: list[story.Refusal] = []
    for _, line, _, kind, _, reason in timeline_faults(timeline, chapter, plan, drawings, spoken, text=text):
        if kind == "lit_hidden_part":
            faults.append(story.Refusal(line, reason, "lit_hidden_part"))
        elif kind == "hidden_target":
            faults.append(story.Refusal(line, reason, "hidden_target"))
        elif kind == "lit_empty_label":
            faults.append(story.Refusal(line, reason, "lit_empty_label"))
        else:
            assert_never(kind)
    if faults:
        faults.sort(key=lambda r: r.line)
        raise story.Refusal.combine(faults)


type _Affine = tuple[float, float, float, float, float, float]
type _StageTextKind = Literal["label", "value", "part_value", "number", "code"]
type _StageText = tuple[_StageTextKind, str, Box, float]


def _shift_matrix(s: cast.Shift, pivot: tuple[float, float]) -> _Affine:
    px, py = pivot
    a = math.radians(s.turn)
    c, sn = math.cos(a) * s.scale, math.sin(a) * s.scale
    return (c, sn, -sn, c, s.x + px - c * px + sn * py, s.y + py - sn * px - c * py)


def _mul_affine(a: _Affine, b: _Affine) -> _Affine:
    return (
        a[0] * b[0] + a[2] * b[1],
        a[1] * b[0] + a[3] * b[1],
        a[0] * b[2] + a[2] * b[3],
        a[1] * b[2] + a[3] * b[3],
        a[0] * b[4] + a[2] * b[5] + a[4],
        a[1] * b[4] + a[3] * b[5] + a[5],
    )


def _transform_box(m: _Affine, b: Box) -> Box:
    x, y, w, h = b
    pts = (
        (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]),
        (m[0] * (x + w) + m[2] * y + m[4], m[1] * (x + w) + m[3] * y + m[5]),
        (m[0] * (x + w) + m[2] * (y + h) + m[4], m[1] * (x + w) + m[3] * (y + h) + m[5]),
        (m[0] * x + m[2] * (y + h) + m[4], m[1] * x + m[3] * (y + h) + m[5]),
    )
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def _label_local_boxes(
    label: tuple[str, float, float, float, float],
    name: str,
    value: str,
    u: float,
) -> list[tuple[Box, float]]:
    """Local (box, font_size) pairs for the label text(s) `cast._words` emits."""
    _, x, y, w, h = label
    cx, n1, n2 = x + w / 2, max(len(name), 1), len(value)
    alone = min(0.72 * h, cast.FIT * w / (cast.MONO * n1))
    b_spec: tuple[float, float, float] | None = None
    if value:
        side = min(0.72 * h, cast.FIT * w / (cast.MONO * (n1 + 1 + n2)))
        stack = min(0.5 * h, cast.FIT * w / (cast.MONO * n1))
        if side >= stack:
            x0 = cx - cast.MONO * side * (n1 + 1 + n2) / 2
            a_spec = (x0 + cast.MONO * side * n1 / 2, y + h / 2 + 0.36 * side, side)
            b_spec = (x0 + cast.MONO * side * (n1 + 1 + n2 / 2), a_spec[1], side)
        else:
            small = min(0.34 * h, cast.FIT * w / (cast.MONO * n2), stack)
            top = y + (h - stack - small * 1.15) / 2
            a_spec = (cx, top + 0.76 * stack, stack)
            b_spec = (cx, top + stack + 0.95 * small, small)
    else:
        a_spec = (cx, 0.0, 0.0)
        u = 0.0
    lone = (cx, y + h / 2 + 0.36 * alone, alone)
    s_u = min(1.0, 2.0 * u)
    nx = lone[0] + (a_spec[0] - lone[0]) * s_u
    ny = lone[1] + (a_spec[1] - lone[1]) * s_u
    nf = lone[2] + (a_spec[2] - lone[2]) * s_u
    val_u = max(0.0, 2.0 * u - 1.0)
    nw = len(name) * cast.MONO * nf
    out: list[tuple[Box, float]] = [((nx - nw / 2, ny - 0.72 * nf, nw, 0.8 * nf), nf)]
    if b_spec is not None and val_u > 0.05:
        bx, by, bf = b_spec
        bw = len(value) * cast.MONO * bf
        out.append(((bx - bw / 2, by - 0.72 * bf, bw, 0.8 * bf), bf))
    return out


def _check_48px_layout(tl: Timeline, drawings: dict[str, cast.Drawing]) -> None:
    """In a 48 px film, after pose, docking and camera transforms, every visible stage-set text
    (label, member value, part value, numbered-part number, code line) lies inside the frame and
    apart from other text, or the chapter is refused with `unreadable_text`."""
    n_frames = max(1, round(tl.seconds * FPS))
    times: list[float] = []
    for k_idx, (s0, s1) in enumerate(tl.sentences):
        times.extend((s0 + 0.1, (s0 + s1) / 2, max(s0, s1 - 0.05)))
        if k_idx < len(tl.rests):
            times.append(tl.rests[k_idx][0])
    for a in tl.tracks:
        for s_t, _, _ in a.values:
            times.append(s_t + FADE)
        for s_t, _, _, v in a.points:
            if v:
                times.append(s_t + FADE)
        for m in a.moves:
            times.append(m.t1)
    for ct, _ in tl.camera:
        times.append(ct + CAMERA)
    sample_frames = sorted({min(max(0, round(t * FPS)), n_frames - 1) for t in times if math.isfinite(t)})
    value_font = _value_font(tl.text_min)
    number_font = _number_font(tl.text_min)

    for i in sample_frames:
        t = i / FPS
        seen = scene(tl, t)
        aim = camera(tl, t)
        views: tuple[View, ...] = aim if len(aim) == 2 else (aim,)
        sent_line = next((idx + 1 for idx, (_, e_s) in enumerate(tl.sentences) if t <= e_s + GAP), max(1, len(tl.sentences)))
        moving_now = any(m.t0 - EPS < t < m.t1 - EPS for tr_a in tl.tracks for m in tr_a.moves)
        for j, (cx, cy, z) in enumerate(views):
            tall = HEIGHT / len(views)
            sight: Box = (cx - WIDTH / (2 * z), cy - tall / (2 * z), WIDTH / z, tall / z)
            whole_stage = len(views) == 1 and abs(z - 1.0) <= 1e-4
            here = [e for e in seen if len(views) == 1 or _overlaps(e[1], sight)]
            taken: list[Box] = []
            items: list[_StageText] = []
            vis_members: list[tuple[Actor, Box, direction.Target | None]] = []

            def add_text(
                kind: _StageTextKind,
                owner: str,
                actor_box: Box,
                sb: Box,
                f_stage: float,
            ) -> None:
                slack = 2.0
                if (
                    sb[0] < -slack
                    or sb[1] < -slack
                    or sb[0] + sb[2] > WIDTH + slack
                    or sb[1] + sb[3] > HEIGHT + slack
                ):
                    if kind in ("value", "part_value"):
                        msg = f"The value on `{owner}` cannot fit in the frame at {tl.text_min} px: shorten the value or remove it."
                    elif kind == "number":
                        msg = f"The number on `{owner}` cannot fit in the frame at {tl.text_min} px: remove numbered parts or put fewer members on screen at once."
                    elif kind == "code":
                        msg = f"Code block `{owner}` cannot fit in the frame at {tl.text_min} px: remove lines or shorten lines."
                    else:
                        msg = f"The label on `{owner}` cannot fit in the frame at {tl.text_min} px: use shorter words or put fewer members on screen at once."
                    raise story.Refusal(sent_line, msg, "unreadable_text")
                if whole_stage or _overlaps(sb, sight):
                    if f_stage * z < TEXT_MIN - 0.5:
                        raise story.Refusal(
                            sent_line,
                            f"Text on `{owner}` would be {f_stage * z:.0f} px (below the {TEXT_MIN} px floor): "
                            f"put fewer members on screen at once or use shorter words.",
                            "unreadable_text",
                        )
                    vb: Box = (
                        WIDTH / 2 + (sb[0] - cx) * z,
                        j * tall + tall / 2 + (sb[1] - cy) * z,
                        sb[2] * z,
                        sb[3] * z,
                    )
                    items.append((kind, owner, vb, f_stage * z))

            for a, box, op in here:
                if op <= 0.05:
                    continue
                if a.kind != "link":
                    vis_members.append((a, box, _docked_to(a, t)))
                if a.kind == "code":
                    rows = _code_rows(a.lines, a.code_cols)
                    fs = box[3] / (len(rows) * CODE_LINE + 2 * CODE_PAD)
                    lh, (x, y), pad = fs * CODE_LINE, box[:2], CODE_PAD * fs
                    for v_idx, row in enumerate(rows):
                        frames_of = a.typed[row.line]
                        n_ch = bisect.bisect_right(frames_of, i)
                        seg_n = max(0, min(n_ch, row.end) - row.start)
                        if seg_n or (row.first and n_ch > 0):
                            base = y + pad + v_idx * lh + lh * 0.7
                            lw = (CODE_GUTTER + row.indent + seg_n) * MONO * fs
                            add_text("code", a.id, box, (x + pad, base - 0.72 * fs, lw, 0.8 * fs), fs)
                    continue
                if a.kind != "drawing":
                    continue
                d = drawings.get(a.member)
                if d is None or d.screen is not None:
                    continue
                k = box[2] / d.box[2]
                rise = RISE * (1.0 - ease((t - a.enter) / ENTER))
                sh = shifts(a, t, d)
                point = next(((p, _window(t, s, e)) for s, e, p, _ in a.points if s - FADE < t < e + FADE), None)
                rest = op * (1.0 - (1.0 - _pointed(tl.look)) * point[1]) if point else op

                label_sboxes: list[Box] = []
                if d.label is not None:
                    chain_p: list[str] = []
                    cur = d.label[0]
                    while cur:
                        chain_p.append(cur)
                        cur = d.nesting.get(cur, "")
                    chain_p.reverse()
                    m: _Affine = (k, 0.0, 0.0, k, box[0] - d.box[0] * k, box[1] + rise - d.box[1] * k)
                    part_op = 1.0
                    for pid in chain_p:
                        s_part = sh.get(pid, cast.Shift())
                        m = _mul_affine(m, _shift_matrix(s_part, d.pivots[pid]))
                        part_op *= max(0.0, s_part.opacity)
                    lw_name, lw_val, lw_u = _label_words(a, t, d, text_min=tl.text_min)
                    if lw_name and op * part_op > 0.05:
                        scale_m = math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
                        for lbox, lf in _label_local_boxes(d.label, lw_name, lw_val, lw_u):
                            sb_lbl = _transform_box(m, lbox)
                            label_sboxes.append(sb_lbl)
                            add_text("label", a.id, box, sb_lbl, lf * scale_m)

                outside_pls: list[_BoxedPlacement] = []
                for pl in _part_value_placements(a, t, d, box, tl.text_min, sh):
                    part, ptext, pu_in = pl.part, pl.text, pl.u
                    pu = max((_window(t, s, e) for s, e, p, _ in a.points if p == part and s - FADE < t < e + FADE), default=0.0)
                    o = rest if "strong" in tl.look.ways and point and pu <= 0 else op
                    if pl.unfit:
                        part_op_u = 1.0
                        cur_u = part
                        while cur_u:
                            part_op_u *= max(0.0, sh.get(cur_u, cast.Shift()).opacity)
                            cur_u = d.nesting.get(cur_u, "")
                        if op * part_op_u * pu_in > 0.05:
                            raise story.Refusal(
                                sent_line,
                                f"The value `{ptext}` on `{a.id}.{part}` cannot fit inside its box at {tl.text_min} px: "
                                f"shorten the value (write the working one step at a time, each step short enough for the cell).",
                                "unreadable_text",
                            )
                        continue
                    if pl.inside and pl.box is not None:
                        chain_pv: list[str] = []
                        cur_pv = part
                        while cur_pv:
                            chain_pv.append(cur_pv)
                            cur_pv = d.nesting.get(cur_pv, "")
                        chain_pv.reverse()
                        m_pv: _Affine = (k, 0.0, 0.0, k, box[0] - d.box[0] * k, box[1] + rise - d.box[1] * k)
                        part_op_pv = 1.0
                        for pid_pv in chain_pv:
                            s_pv = sh.get(pid_pv, cast.Shift())
                            m_pv = _mul_affine(m_pv, _shift_matrix(s_pv, d.pivots[pid_pv]))
                            part_op_pv *= max(0.0, s_pv.opacity)
                        if o * part_op_pv * pu_in > 0.05:
                            bx_p, by_p, bw_p, bh_p = pl.box.box
                            f_pv = pl.font_local
                            tw_pv = len(ptext) * cast.MONO * f_pv
                            lbox_pv: Box = (
                                bx_p + bw_p / 2.0 - tw_pv / 2.0,
                                by_p + bh_p / 2.0 + 0.36 * f_pv - 0.72 * f_pv,
                                tw_pv,
                                0.8 * f_pv,
                            )
                            scale_pv = math.sqrt(abs(m_pv[0] * m_pv[3] - m_pv[1] * m_pv[2]))
                            add_text("part_value", f"{a.id}.{part}", box, _transform_box(m_pv, lbox_pv), f_pv * scale_pv)
                        continue
                    outside_pls.append(pl)

                if outside_pls:
                    pill_map_chk = _part_pill_boxes(
                        d, [(pl.part, pl.text) for pl in outside_pls], k, taken, box=box,
                        label_screen_boxes=label_sboxes, value_font=value_font,
                        number_font=number_font, text_min=tl.text_min,
                    )
                    for pl in outside_pls:
                        part, ptext, pu_in = pl.part, pl.text, pl.u
                        pu = max((_window(t, s, e) for s, e, p, _ in a.points if p == part and s - FADE < t < e + FADE), default=0.0)
                        o = rest if "strong" in tl.look.ways and point and pu <= 0 else op
                        sx, sy, sw, sh_b = pill_map_chk[part]
                        taken.append((box[0] + (sx - d.box[0]) * k, box[1] + (sy - d.box[1]) * k, sw * k, sh_b * k))
                        pcx = box[0] + (sx + sw / 2 - d.box[0]) * k
                        pcy = box[1] + (sy - d.box[1]) * k
                        if o * pu_in > 0.05:
                            ph = value_font * 1.5
                            tw = len(ptext) * MONO * value_font
                            ty = pcy + ph * 0.68
                            add_text("part_value", f"{a.id}.{part}", box, (pcx - tw / 2, ty - 0.72 * value_font, tw, 0.8 * value_font), float(value_font))

                for p in _shown_numbered_parts(d, k, tl.text_min):
                    nx_p, ny_p, nw_p, nh_p = _extent(d, p)
                    lit = point is not None and (point[0] == p or bool(tl.look.ways) and any(
                        q == p and s - FADE < t < e + FADE for s, e, q, _ in a.points))
                    o = rest if "strong" in tl.look.ways and point and not lit else op
                    if o > 0.05:
                        num_m = re.search(r"\d+$", p)
                        assert num_m is not None
                        tx = box[0] + (nx_p - d.box[0] + nw_p / 2) * k
                        ty = box[1] + (d.box[3] - cast.PAD) * k + number_font
                        tw = len(num_m[0]) * MONO * number_font
                        add_text("number", f"{a.id}.{p}", box, (tx - tw / 2, ty - 0.72 * number_font, tw, 0.8 * number_font), float(number_font))

                for s_t, e_t, vtext in () if d.label else a.values:
                    if s_t - FADE < t < e_t + FADE:
                        w_op = op * _window(t, s_t, e_t)
                        if w_op > 0.05:
                            ph = value_font * 1.5
                            tw = len(vtext) * MONO * value_font
                            tx = box[0] + box[2] / 2
                            ty = box[1] + box[3] + 14 + ph * 0.68
                            add_text("value", a.id, box, (tx - tw / 2, ty - 0.72 * value_font, tw, 0.8 * value_font), float(value_font))

            for idx_a, (ka, oa, ba, _) in enumerate(items):
                for kb, ob, bb, _ in items[idx_a + 1:]:
                    if (
                        ba[0] + 1.0 < bb[0] + bb[2]
                        and bb[0] + 1.0 < ba[0] + ba[2]
                        and ba[1] + 1.0 < bb[1] + bb[3]
                        and bb[1] + 1.0 < ba[1] + ba[3]
                    ):
                        if ka == "number" and kb == "number":
                            msg = (
                                f"The numbers on `{oa}` and `{ob}` overlap at {tl.text_min} px: "
                                f"remove numbered parts or give their numbers separate places."
                            )
                        elif ka == "part_value" and kb == "part_value":
                            target = ob if bb[2] >= ba[2] else oa
                            msg = (
                                f"Text on `{oa}` and `{ob}` overlap at {tl.text_min} px: "
                                f"shorten the value on `{target}` or write it to a separate member."
                            )
                        else:
                            msg = (
                                f"Text on `{oa}` and `{ob}` overlap at {tl.text_min} px: "
                                f"put fewer members on screen at once, use shorter words, or remove one of the values."
                            )
                        raise story.Refusal(sent_line, msg, "unreadable_text")

            if not moving_now and vis_members:
                dock_parent: dict[str, str] = {
                    ma.id: str(dt.host) for ma, _, dt in vis_members if dt is not None
                }

                def _is_ancestor(child_id: str, maybe_anc: str) -> bool:
                    cur_id = dock_parent.get(child_id)
                    hops = 0
                    while cur_id is not None and hops < 16:
                        if cur_id == maybe_anc:
                            return True
                        cur_id = dock_parent.get(cur_id)
                        hops += 1
                    return False

                def _is_touch_guest(a_id: str) -> bool:
                    p_id = dock_parent.get(a_id)
                    return p_id is not None and p_id in dock_parent

                for idx_m, (ma, ba_m, dta) in enumerate(vis_members):
                    for mb, bb_m, dtb in vis_members[idx_m + 1:]:
                        if dta is None and dtb is None:
                            continue
                        if _is_touch_guest(ma.id) or _is_touch_guest(mb.id):
                            continue
                        if _is_ancestor(ma.id, mb.id) or _is_ancestor(mb.id, ma.id):
                            continue
                        if (
                            ba_m[0] + 1.0 < bb_m[0] + bb_m[2]
                            and bb_m[0] + 1.0 < ba_m[0] + ba_m[2]
                            and ba_m[1] + 1.0 < bb_m[1] + bb_m[3]
                            and bb_m[1] + 1.0 < ba_m[1] + ba_m[3]
                        ):
                            guest_a, guest_dt, blocker = (ma, dta, mb) if dta is not None else (mb, dtb, ma)
                            assert guest_dt is not None
                            raise story.Refusal(
                                sent_line,
                                f"`{guest_a.id}` resting on `{guest_dt}` overlaps `{blocker.id}`: "
                                f"make `{blocker.id}` leave with `> {blocker.id}.exit` first.",
                                "unreadable_text",
                            )

                vis_view: list[tuple[Actor, Box, direction.Target | None]] = [
                    (
                        ma,
                        (
                            WIDTH / 2 + (mb_s[0] - cx) * z,
                            j * tall + tall / 2 + (mb_s[1] - cy) * z,
                            mb_s[2] * z,
                            mb_s[3] * z,
                        ),
                        dt,
                    )
                    for ma, mb_s, dt in vis_members
                ]
                for _, owner_t, tb_v, _ in items:
                    owner_id = owner_t.split(".", 1)[0]
                    owner_is_guest = owner_id in dock_parent and not _is_touch_guest(owner_id)
                    for ma, mb_v, dt_m in vis_view:
                        if ma.id == owner_id:
                            continue
                        if _is_touch_guest(ma.id):
                            continue
                        if not owner_is_guest and dt_m is None:
                            continue
                        if _is_ancestor(owner_id, ma.id) or _is_ancestor(ma.id, owner_id):
                            continue
                        if (
                            tb_v[0] + 1.0 < mb_v[0] + mb_v[2]
                            and mb_v[0] + 1.0 < tb_v[0] + tb_v[2]
                            and tb_v[1] + 1.0 < mb_v[1] + mb_v[3]
                            and mb_v[1] + 1.0 < tb_v[1] + tb_v[3]
                        ):
                            if owner_is_guest:
                                g_id, b_id = owner_id, ma.id
                            else:
                                g_id, b_id = ma.id, owner_id
                            raise story.Refusal(
                                sent_line,
                                f"`{g_id}` resting on `{dock_parent.get(g_id, '')}` overlaps text of `{b_id}`: "
                                f"make `{b_id}` leave with `> {b_id}.exit` first.",
                                "unreadable_text",
                            )


def direction_landing(
    c: direction.Direction,
    t0: float,
    t1: float,
    *,
    typed_done: float | None = None,
    val_wait: float | None = None,
    sent_end: float | None = None,
) -> float | None:
    """Landing time in seconds for a stage direction, shared by staging and QC cue framing.

    Returns None for `Hold` and diagram directions (which `pictures/figure.py` times).
    """
    done: float
    match c:
        case direction.Pose():
            done = t1 + POSE
        case direction.Light():
            done = t1 + FADE
        case direction.Move():
            done = t1
        case direction.Link():
            done = t1 + LINK
        case direction.Exit():
            done = t0 + EXIT
        case direction.Type():
            done = typed_done if typed_done is not None else t1 + POSE
        case direction.Mark():
            done = t1 + FADE
        case direction.Hold():
            return None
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
            return None
        case _ as never:
            assert_never(never)
    if val_wait is not None and (sent_end is None or val_wait <= sent_end):
        done = max(done, val_wait + max(FADE, TYPE_FIELD))
    return done


def _stage_base(
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: list[words.Spoken],
    look: cast.Look,
    film: Sequence[direction.Direction] = (),
    *,
    text_min: int = TEXT_MIN,
    allow_shortfall: bool = False,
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
                    if str(who) == a and value and not _in_label_value(d, str(part), text_min) and onset[id(c)][0] < until:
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

    # Never under an icon, its label's words at text_min, and its parts' words apart wherever it goes
    value_font = _value_font(text_min)
    number_font = _number_font(text_min)
    word_need: dict[str, float] = {
        a: (
            0.0
            if drawings[instances[a].member].screen is not None
            else _legible(
                drawings[instances[a].member],
                instances[a],
                changes,
                story.standing_name(plan.cast[instances[a].member]),
                text_min=text_min,
            )
        )
        for a in drawn
    }
    need: dict[str, float] = {
        a: max(
            DOCK_MIN,
            word_need[a],
            _least(drawings[instances[a].member], {}, said(a), value_font=value_font, text_min=text_min) if said(a) else 0.0,
        )
        for a in drawn
    }

    def guest(a: str) -> tuple[float, float]:
        d = drawings[instances[a].member]
        return (max(DOCK_MIN, need[a]), d.box[3] / d.box[2])

    def host_needs(until: float, *, skip_numbered_values: bool = False) -> dict[str, float]:
        """Each host's least width so its resting guests (at text_min) and its parts' words sit apart."""
        out: dict[str, float] = {}
        for a in drawn:
            d, part_words = drawings[instances[a].member], said(a, until)
            chapter_words = said(a) if text_min > TEXT_MIN else None
            if skip_numbered_values and text_min > TEXT_MIN:
                numbered_d = _numbered_parts(d)
                row_d = {p for r in _numbered_rows(d) for p in r}
                part_words = {
                    p: v for p, v in part_words.items()
                    if p not in numbered_d and p not in row_d and _tip_anchor(d, p) is None
                }
            seated: dict[str, list[_SeatedGuest]] = {
                str(dock.part) if dock.part is not None else "": [
                    (g, *guest(g), drawings[instances[g].member], said(g, until))
                    for g in gs if came[g, dock] < until
                ]
                for dock, gs in seats.items() if str(dock.host) == a
            }
            if any(seated.values()) or part_words:
                out[a] = _least(
                    d,
                    {p: g for p, g in seated.items() if g},
                    part_words,
                    value_font=value_font,
                    text_min=text_min,
                    chapter_said=chapter_words,
                )
        return out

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
        for a, hneed in host_needs(until).items():
            out[a] = max(out[a], hneed)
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
    cues_by_sent: list[list[float]] = [[] for _ in spans]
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

    beat_named_map: dict[int, set[str]] = {
        b_idx: {a for sen in chapter.sentences if sen.beat == b_idx for chg in sen.changes for a in _named(chg)}
        for b_idx in range(len(chapter.beats))
    }
    code_wrap: dict[str, int | None] = {}
    if text_min > TEXT_MIN and any(a in plan.code for a in actors):
        beat_here_list: list[list[str]] = []
        for b_idx in range(len(chapter.beats)):
            b_s = min((spans[k][0] for k, sen in enumerate(chapter.sentences) if sen.beat == b_idx), default=0.0)
            b_e = beat_out[b_idx]
            beat_here_list.append([
                a for a in actors
                if enter[a] < b_e and leave[a] > b_s and chapter.sentences[first_said[a]].beat <= b_idx
            ])
        for a in actors:
            if a in plan.code:
                a_beats = [bh for bh in beat_here_list if a in bh]
                shares_beat = any(any(o not in plan.code for o in bh) for bh in a_beats)
                max_codes = max((sum(1 for o in bh if o in plan.code) for bh in a_beats), default=1)
                code_wrap[a] = _choose_code_cols(
                    plan.code[a], shares_beat=shares_beat, max_codes=max_codes, text_min=text_min,
                )

    def _guests_of(host_id: str) -> set[str]:
        found: set[str] = set()
        stack = [host_id]
        while stack:
            cur = stack.pop()
            for o, q in pos.items():
                if q[3] is not None and str(q[3].host) == cur and o not in found:
                    found.add(o)
                    stack.append(o)
        return found

    def _mark_away(a: str, t_start: float, t_end: float) -> None:
        if away[a] and t_start <= away[a][-1][1]:
            away[a][-1] = (away[a][-1][0], max(away[a][-1][1], t_end))
        else:
            away[a].append((t_start, t_end))

    def _is_away(a: str, start_t: float, until_t: float) -> bool:
        return any(at0 <= start_t + EPS and until_t <= at1 + EPS for at0, at1 in away[a])

    def _is_away_at(a: str, t_at: float) -> bool:
        return any(at0 <= t_at + EPS and t_at < at1 - EPS for at0, at1 in away[a])

    def _pos_to_box(a: str, p: PosePoint) -> Box:
        if a in plan.code:
            hb = homes[a]
            h = hb[3] * (p[2] / hb[2]) if hb[2] > 0.0 else hb[3]
            return (p[0] - p[2] / 2.0, p[1] - h / 2.0, p[2], h)
        d_a = drawings[instances[a].member]
        h = p[2] * d_a.box[3] / d_a.box[2]
        return (p[0] - p[2] / 2.0, p[1] - h / 2.0, p[2], h)

    def _beat_values(a: str, b_idx: int, until_t: float = math.inf) -> list[str]:
        vals: list[str] = []
        for k_s, chg in changes:
            if chapter.sentences[k_s].beat != b_idx:
                continue
            if onset[id(chg)][0] >= until_t - EPS:
                continue
            match chg:
                case direction.Pose(who=who, value=val_s):
                    if str(who) == a and val_s:
                        vals.append(_thin(val_s))
                case (
                    direction.Light()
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
        return vals

    def _guest_snap_until(guest_ids: set[str], b_idx: int, t_at: float, default_until: float) -> float:
        """End of the resting interval starting at `t_at`: the next Move of any guest in `guest_ids`
        within beat `b_idx` that finishes after `t_at`, or `default_until`."""
        end_t = default_until
        for k_s, chg in changes:
            if chapter.sentences[k_s].beat != b_idx:
                continue
            match chg:
                case direction.Move(who=who):
                    if str(who) not in guest_ids:
                        continue
                    mv_t0, mv_t1 = onset[id(chg)]
                    if mv_t1 > t_at + EPS:
                        end_t = min(end_t, max(t_at + EPS, mv_t0))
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
        return end_t

    def _extra_vroom_for(until_t: float) -> dict[str, float]:
        out_v: dict[str, float] = {}
        for a in drawn:
            d_a = drawings[instances[a].member]
            if d_a.screen is not None:
                continue
            k_est = max(MEMBER_MIN, need.get(a, 0.0)) / d_a.box[2]
            ov = 0.0
            taken_est: list[Box] = []
            outside_est: list[tuple[str, str]] = []
            forced_est = _row_outside_parts(
                d_a, list(said(a).items()), k_est, text_min, number_font,
            )
            for part_p, ptext in said(a, until_t).items():
                if not ptext or part_p not in d_a.parts:
                    continue
                _, inside_p, _, _, unfit_p, _ = _fit_part_box_full(
                    d_a, part_p, ptext, k_est, 1.0, text_min,
                    number_font=number_font, forced_outside=forced_est,
                )
                if inside_p or unfit_p:
                    continue
                outside_est.append((part_p, ptext))
            pill_map_est = _part_pill_boxes(
                d_a, outside_est, k_est, taken_est, box=None,
                value_font=value_font, number_font=number_font, text_min=text_min,
            )
            for part_p, _ in outside_est:
                sx, sy, sw, sh = pill_map_est[part_p]
                taken_est.append((sx, sy, sw, sh))
                bot_ov = (sy + sh - (d_a.box[1] + d_a.box[3])) * k_est
                if bot_ov > 0.0:
                    ov = max(ov, bot_ov + 6.0)
            if _shown_numbered_parts(d_a, k_est, text_min):
                num_ov = number_font * 1.1 - cast.PAD * k_est
                if num_ov > 0.0:
                    ov = max(ov, num_ov + 4.0)
            if ov > 0.0:
                out_v[a] = ov
        return out_v

    def _active_guests_on(host_id: str, t_at: float) -> list[tuple[str, direction.Target]]:
        found: list[tuple[float, int, str, direction.Target]] = []
        for idx_a, o in enumerate(actors):
            q = pos.get(o)
            if q is None or q[3] is None:
                continue
            if str(q[3].host) != host_id or (o, q[3]) in touch:
                continue
            if leave[o] <= t_at + EPS or _is_away_at(o, t_at):
                continue
            found.append((came.get((o, q[3]), float(idx_a)), idx_a, o, q[3]))
        found.sort(key=lambda item: (item[0], item[1]))
        return [(o, dk) for _, _, o, dk in found]

    def _place_host_guests_48(
        host_id: str,
        host_box: Box,
        guests_list: Sequence[tuple[str, direction.Target]],
        boxes_map: dict[str, Box],
        b_idx: int,
        t_at: float,
        until_t: float,
        *,
        allow_sf: bool,
    ) -> tuple[
        dict[str, PosePoint] | None,
        list[tuple[str, int]],
        _GuestError | None,
    ]:
        """Place resting guests on `host_id` under the 48 px guest rule: centred on host part,
        then moved over host box away from non-host overlaps, then scaled down (never under 34 px),
        else return `(None, [], (guest_id, dest_str, blocker_name, size_px, tried_to_min))`.
        A guest may always overlap its own host and is never refused for that."""
        if not guests_list:
            return {}, [], None
        host_d = drawings[instances[host_id].member]
        guest_ids = {g for g, _ in guests_list}
        snap_until = _guest_snap_until(guest_ids, b_idx, t_at, until_t)

        hard_obstacles: list[tuple[str, Box]] = []
        for o, ob in boxes_map.items():
            if o == host_id or o in guest_ids:
                continue
            q_o = pos.get(o)
            if q_o is not None and q_o[3] is not None and (o, q_o[3]) in touch and str(q_o[3].host) in (guest_ids | {host_id}):
                continue
            if leave[o] <= t_at + EPS or _is_away_at(o, t_at):
                continue
            hard_obstacles.append((o, ob))
            if o in drawn:
                od = drawings[instances[o].member]
                if od.screen is None:
                    o_forced = _row_outside_parts(
                        od, list(said(o).items()), ob[2] / od.box[2] if od.box[2] > 0.0 else 0.0,
                        text_min, number_font, box=ob,
                    )
                    for tb in _member_pill_boxes(
                        od, ob, said(o, snap_until), _beat_values(o, b_idx, snap_until), value_font, number_font,
                        text_min=text_min, forced_outside=o_forced,
                    ):
                        hard_obstacles.append((o, tb))

        targeted_parts = frozenset(str(g_dk.part) for _, g_dk in guests_list if g_dk.part is not None)
        host_text_obstacles: list[tuple[str, Box]] = []
        if host_d.screen is None:
            h_forced = _row_outside_parts(
                host_d, list(said(host_id).items()), host_box[2] / host_d.box[2] if host_d.box[2] > 0.0 else 0.0,
                text_min, number_font, box=host_box,
            )
            for tb in _host_own_text_boxes(
                host_d,
                host_box,
                word_need.get(host_id, 0.0) > 0.0,
                said(host_id, snap_until),
                _beat_values(host_id, b_idx, snap_until),
                value_font,
                number_font,
                skip_label_parts=targeted_parts,
                text_min=text_min,
                forced_outside=h_forced,
            ):
                host_text_obstacles.append((host_id, tb))

        def make_specs(eff: int) -> list[_GuestSpec]:
            out_specs: list[_GuestSpec] = []
            scale = eff / text_min
            for g_id, g_dock in guests_list:
                gd = drawings[instances[g_id].member]
                ar = gd.box[3] / gd.box[2]
                part_s = str(g_dock.part) if g_dock.part is not None else ""
                pbox = _part_screen_box(host_d, part_s, host_box)
                tcx, tcy = pbox[0] + pbox[2] / 2.0, pbox[1] + pbox[3] / 2.0
                wn_g = word_need.get(g_id, 0.0)
                g_part_words = said(g_id, snap_until)
                g_vals = _beat_values(g_id, b_idx, snap_until)
                mx, my = TIGHT_MARGIN
                if wn_g > 0.0 or g_part_words:
                    w_full = max(DOCK_MIN, need.get(g_id, DOCK_MIN))
                else:
                    w_full = max(DOCK_MIN, DOCK_FILL * min(pbox[2], pbox[3] / ar))
                    w_full = min(w_full, float(WIDTH) - 2.0 * mx, (float(HEIGHT) - 2.0 * my) / ar)
                if eff >= text_min:
                    gw = w_full
                elif wn_g > 0.0:
                    gw = min(w_full, max(DOCK_MIN, wn_g * scale + 0.5))
                else:
                    gw = min(w_full, max(DOCK_MIN, w_full * scale))
                gh = gw * ar
                g_forced = _row_outside_parts(
                    gd, list(said(g_id).items()), gw / gd.box[2] if gd.box[2] > 0.0 else 0.0,
                    text_min, number_font, box=(0.0, 0.0, gw, gh),
                )
                rel_ex = tuple(_member_pill_boxes(
                    gd, (0.0, 0.0, gw, gh), g_part_words, g_vals, value_font, number_font,
                    text_min=text_min, forced_outside=g_forced,
                ))
                out_specs.append(_GuestSpec(g_id, part_s, pbox, tcx, tcy, gw, gh, rel_ex))
            return out_specs

        def try_solve(
            eff_seq: Sequence[int],
            obs: Sequence[tuple[str, Box]],
        ) -> tuple[dict[str, PosePoint], list[tuple[str, int]]] | None:
            for eff in eff_seq:
                specs = make_specs(eff)
                for pad_try in (GUEST_PAD, 1.5):
                    solved_g = _solve_host_guests_at_size(specs, host_box, obs, pad_try)
                    if solved_g is not None:
                        placed_map: dict[str, PosePoint] = {}
                        sfs: list[tuple[str, int]] = []
                        for sp, pp in zip(specs, solved_g):
                            placed_map[sp.id] = pp
                            wn_g = word_need.get(sp.id, 0.0)
                            if wn_g > 0.0:
                                actual_px = text_min * pp[2] / wn_g
                                if actual_px < text_min - 0.5:
                                    sfs.append((sp.id, max(TEXT_MIN, round(actual_px))))
                        return placed_map, sfs
            return None

        eff_list = list(range(text_min, TEXT_MIN - 1, -1)) if allow_sf else [text_min]
        if host_text_obstacles:
            if (solved_with_host := try_solve(eff_list, [*hard_obstacles, *host_text_obstacles])) is not None:
                return solved_with_host[0], solved_with_host[1], None
        if (solved_hard := try_solve(eff_list, hard_obstacles)) is not None:
            return solved_hard[0], solved_hard[1], None

        # Failed against non-host obstacles (or frame edge). Identify culprit guest and blocker,
        # and check whether scaling down to TEXT_MIN (34 px) would clear them or still fail.
        fit_eff: int | None = None
        if not allow_sf:
            for e_try in range(text_min - 1, TEXT_MIN - 1, -1):
                if try_solve([e_try], hard_obstacles) is not None:
                    fit_eff = e_try
                    break
        diag_eff = text_min if fit_eff is not None else TEXT_MIN
        diag_specs = make_specs(diag_eff)
        culprit_g = diag_specs[-1]
        cur_obs = list(hard_obstacles)
        blocker_name: str | None = None
        for sp in diag_specs:
            spot = _find_guest_spot(sp.tcx, sp.tcy, host_box, sp.gw, sp.gh, sp.rel_extras, cur_obs, 1.5)
            if spot is None:
                culprit_g = sp
                blocker_name = _first_guest_blocker(
                    sp.tcx, sp.tcy, host_box, sp.gw, sp.gh, sp.rel_extras, cur_obs, host_id,
                )
                break
            for b_ex in _guest_boxes_at(spot[0], spot[1], sp.gw, sp.gh, sp.rel_extras):
                cur_obs.append((sp.id, b_ex))
        dest_s = f"{host_id}.{culprit_g.part}" if culprit_g.part else host_id
        if fit_eff is not None:
            return None, [], (culprit_g.id, dest_s, blocker_name, fit_eff, False)
        return None, [], (culprit_g.id, dest_s, blocker_name, TEXT_MIN, True)

    def _guest_refusal(line_no: int, b_idx: int, err: _GuestError) -> story.Refusal:
        g_id, dest_s, blocker, size_px, tried_to_min = err
        beat_label = f'beat {b_idx + 1} ("{chapter.beats[b_idx]}")' if b_idx < len(chapter.beats) and chapter.beats[b_idx] else f"beat {b_idx + 1}"
        if blocker is not None and blocker != "":
            detail = (
                f"cannot fit clear even at {size_px} px"
                if tried_to_min
                else f"cannot fit clear at {text_min} px; would need {size_px} px"
            )
            msg = (
                f"{beat_label}: `{g_id}` resting on `{dest_s}` overlaps `{blocker}` "
                f"({detail}): make `{blocker}` leave with `> {blocker}.exit` first "
                f"(or move `{g_id}` to another beat)."
            )
        else:
            detail = f"even at {size_px} px" if tried_to_min else f"at {text_min} px (would need {size_px} px)"
            msg = (
                f"{beat_label}: `{g_id}` resting on `{dest_s}` cannot fit inside the frame {detail}: "
                f"put fewer members on screen at once (make another member leave with `.exit` first) or use shorter words."
            )
        return story.Refusal(line_no, msg, "unreadable_text")

    def _beat_host_guest_needs(b_idx: int, start_t: float, until_t: float) -> dict[str, float]:
        """Max guest word_need per host for guests resting on or moving to that host during [start_t, until_t]."""
        out_hn: dict[str, float] = {}
        for o, q in pos.items():
            if q[3] is not None and (o, q[3]) not in touch:
                h_id = str(q[3].host)
                out_hn[h_id] = max(out_hn.get(h_id, 0.0), word_need.get(o, 0.0))
        for k_s, chg in changes:
            if chapter.sentences[k_s].beat != b_idx:
                continue
            _, mv_t1 = onset[id(chg)]
            if mv_t1 < start_t - EPS or mv_t1 > until_t + EPS:
                continue
            match chg:
                case direction.Move(who=who, to=to):
                    match to:
                        case direction.Target() as to_dk:
                            dk = chain.get(id(chg), to_dk)
                            who_s = str(who)
                            if (who_s, dk) not in touch:
                                h_id = str(dk.host)
                                out_hn[h_id] = max(out_hn.get(h_id, 0.0), word_need.get(who_s, 0.0))
                        case direction.Home():
                            pass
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
        return out_hn

    def _guests_fit_in_layout(
        cand_places: dict[str, Box],
        b_idx: int,
        start_t: float,
        until_t: float,
        *,
        allow_sf: bool,
    ) -> _GuestError | None:
        """Simulate resting guest sets across [start_t, until_t] for `cand_places`; return first failure or None."""
        sim_dock: dict[str, direction.Target | None] = {
            o: q[3] for o, q in pos.items() if q[3] is not None and (o, q[3]) not in touch
        }

        def check_snapshot(t_check: float) -> _GuestError | None:
            by_host: dict[str, list[tuple[str, direction.Target]]] = {}
            docked_now: set[str] = set()
            for o in actors:
                dk = sim_dock.get(o)
                if dk is None:
                    continue
                if leave[o] <= t_check + EPS or _is_away_at(o, t_check):
                    continue
                h_id = str(dk.host)
                if h_id in cand_places:
                    by_host.setdefault(h_id, []).append((o, dk))
                    docked_now.add(o)
            if not by_host:
                return None
            boxes_snap = {
                o: ob for o, ob in cand_places.items()
                if o not in docked_now and leave[o] > t_check + EPS and not _is_away_at(o, t_check)
            }
            for h_id, g_list in by_host.items():
                placed_g, _, err_g = _place_host_guests_48(
                    h_id, cand_places[h_id], g_list, boxes_snap, b_idx, t_check, beat_out[b_idx], allow_sf=allow_sf,
                )
                if placed_g is None and err_g is not None:
                    return err_g
            return None

        # Gather moves in this beat within [start_t, until_t]
        beat_moves: list[tuple[float, direction.Move]] = []
        for k_s, chg in changes:
            if chapter.sentences[k_s].beat != b_idx:
                continue
            _, mv_t1 = onset[id(chg)]
            if mv_t1 < start_t - EPS or mv_t1 > until_t + EPS:
                continue
            match chg:
                case direction.Move() as mv:
                    beat_moves.append((mv_t1, mv))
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

        # Apply any -> home moves that land right at start_t before checking initial snapshot
        idx_mv = 0
        while idx_mv < len(beat_moves) and beat_moves[idx_mv][0] <= start_t + EPS:
            mv = beat_moves[idx_mv][1]
            match mv.to:
                case direction.Home():
                    sim_dock.pop(str(mv.who), None)
                case direction.Target() as to_dk:
                    dk = chain.get(id(mv), to_dk)
                    if (str(mv.who), dk) not in touch:
                        sim_dock[str(mv.who)] = dk
                case _ as never:
                    assert_never(never)
            idx_mv += 1
        if (err0 := check_snapshot(start_t)) is not None:
            return err0
        for mv_t1, mv in beat_moves[idx_mv:]:
            match mv.to:
                case direction.Home():
                    sim_dock.pop(str(mv.who), None)
                case direction.Target() as to_dk:
                    dk = chain.get(id(mv), to_dk)
                    if (str(mv.who), dk) not in touch:
                        sim_dock[str(mv.who)] = dk
                case _ as never:
                    assert_never(never)
            if (err_m := check_snapshot(mv_t1)) is not None:
                return err_m
        return None

    shortfalls_by_key: dict[tuple[int, str], Shortfall] = {}

    def _record_shortfall(beat_num: int, member_id: str, size_px: int, reason: str) -> None:
        key = (beat_num, member_id)
        prev = shortfalls_by_key.get(key)
        if prev is None or size_px < prev.size:
            shortfalls_by_key[key] = Shortfall(beat_num, member_id, size_px, reason)

    def _fit_problem(
        cand_here: list[str],
        cand_places: dict[str, Box],
        hneeds: dict[str, float],
        *,
        word_scale: float = 1.0,
        check_hosts: bool = True,
    ) -> tuple[str, str] | None:
        safe_w, safe_h = WIDTH * SAFE[0], HEIGHT * SAFE[1]
        code_here = [a for a in cand_here if a in plan.code]
        if code_here:
            total_code_h = sum(cand_places[a][3] for a in code_here)
            max_code_w = max(cand_places[a][2] for a in code_here)
            others = [a for a in cand_here if a not in plan.code]
            if max_code_w > safe_w + 0.5 or total_code_h > safe_h + 0.5:
                return ("code_overflow", code_here[0])
            if others and (safe_w - max_code_w - 60) <= 0:
                return ("code_no_room", code_here[0])
        for a in cand_here:
            if a in plan.code:
                continue
            d = drawings[instances[a].member]
            if d.screen is not None:
                continue
            pw = cand_places[a][2] if a in cand_places else 0.0
            wn = word_need.get(a, 0.0) * word_scale
            if wn > 0.0 and pw < wn - 0.5:
                return ("word", a)
            if check_hosts:
                hn = hneeds.get(a, 0.0)
                if hn > 0.0 and pw < hn - 0.5:
                    return ("host", a)
        return None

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
        here = [
            a for a in actors
            if enter[a] < until and leave[a] > start and chapter.sentences[first_said[a]].beat <= b
            and (text_min <= TEXT_MIN or not _is_away(a, start, until))
            and (not (a in pos and pos[a][3] is not None) or (a, b) in comes_home)
        ]
        w = {a: d_target for a, d_target in waits.items() if a in here and first_beat[a] == b}
        places: dict[str, Box] = {}
        hneeds = host_needs(beat_out[b]) if text_min > TEXT_MIN else {}
        hneeds_hard = host_needs(beat_out[b], skip_numbered_values=True) if text_min > TEXT_MIN else {}
        extra_v = _extra_vroom_for(beat_out[b]) if text_min > TEXT_MIN else None
        beat_named_b = beat_named_map.get(b, set())
        check_until = beat_out[b]
        for _ in range(2):
            crowded: list[bool] = []
            while (solved := _layout(here, plan, drawings, needs(beat_out[b], focus), w, home_time, valued, crowded, instances, text_min=text_min, extra_vroom=extra_v, code_wrap=code_wrap)) is None:
                w.pop(next(iter(w)))  # the first that cannot wait above its destination gets a cell of its own
            places = solved
            if text_min > TEXT_MIN:
                is_crowded = (
                    bool(crowded)
                    or _fit_problem(here, places, hneeds) is not None
                    or _guests_fit_in_layout(places, b, start, check_until, allow_sf=False) is not None
                )
                out_actors = [
                    a for a in here
                    if is_crowded and a not in beat_named_b and a not in w
                    and not (a in pos and pos[a][3] is not None)
                    and not (_guests_of(a) & beat_named_b)
                ]
                if len(out_actors) == len(here) and out_actors:
                    out_actors = out_actors[1:]
                if not out_actors:
                    break
                for a in out_actors:
                    end_away = beat_out[b] + MOVE_MIN
                    _mark_away(a, t0, end_away)
                    for g in _guests_of(a):
                        _mark_away(g, t0, end_away)
                here = [a for a in here if a not in out_actors]
            else:
                out_actors = [a for a in here if crowded and a not in named and a not in plan.code and a not in w
                              and not any(q[3] is not None and str(q[3].host) == a for q in pos.values())
                              and not (a in pos and pos[a][3] is not None)]
                if not out_actors:
                    break
                for a in out_actors:  # the frame cannot hold everyone readable: who these sentences do not name steps out
                    away[a].append((t0, until + MOVE_MIN))  # back after the next layout has made it room
                here = [a for a in here if a not in out_actors]
        if text_min > TEXT_MIN:
            # Never shrink text under text_min when strict; with allow_shortfall, lay out as near
            # to text_min as fits (down to TEXT_MIN = 34), never overlapping/clipping/out of frame.
            prob = _fit_problem(here, places, hneeds_hard)
            guest_prob = (
                _guests_fit_in_layout(places, b, start, check_until, allow_sf=allow_shortfall)
                if prob is None
                else None
            )
            if prob is None and guest_prob is not None:
                host_guest_needs_48 = _beat_host_guest_needs(b, start, check_until)
                if host_guest_needs_48:
                    boost_need: dict[str, float] = dict(needs(beat_out[b], focus))
                    for h_a, gn_a in host_guest_needs_48.items():
                        if gn_a > 0.0:
                            boost_need[h_a] = max(boost_need.get(h_a, 0.0), gn_a)
                    w_boost = dict(w)
                    c_boost: list[bool] = []
                    solved_boost: dict[str, Box] | None = None
                    while (
                        solved_boost := _layout(
                            here, plan, drawings, boost_need, w_boost, home_time, valued, c_boost,
                            instances, text_min=text_min, code_min=text_min, use_tight=True, extra_vroom=extra_v,
                            code_wrap=code_wrap,
                        )
                    ) is None:
                        if not w_boost:
                            break
                        w_boost.pop(next(iter(w_boost)))
                        c_boost.clear()
                    if (
                        solved_boost is not None
                        and _fit_problem(here, solved_boost, hneeds_hard) is None
                        and _guests_fit_in_layout(solved_boost, b, start, check_until, allow_sf=allow_shortfall) is None
                    ):
                        places = solved_boost
                        guest_prob = None
            if (prob is not None or guest_prob is not None) and allow_shortfall:
                host_guest_needs = _beat_host_guest_needs(b, start, check_until)
                last_guest_err: list[_GuestError] = []

                def _try_eff(
                    eff: int,
                    *,
                    include_hosts: bool,
                    boost_guests: bool = False,
                ) -> dict[str, Box] | None:
                    scale = eff / text_min
                    cand_need: dict[str, float] = {}
                    for a in drawn:
                        d_a = drawings[instances[a].member]
                        _, _, bw, bh = d_a.box
                        if d_a.screen is not None:
                            cand_need[a] = (
                                SCREEN_SCALE * bw
                                if a in focus
                                else max(DOCK_MIN, MEMBER_MIN * bw / max(bw, bh))
                            )
                        else:
                            wn_scaled = word_need[a] * scale
                            base_w = max(DOCK_MIN, wn_scaled, MEMBER_MIN * bw / max(bw, bh))
                            if include_hosts:
                                hn_a = hneeds_hard.get(a, 0.0)
                                if hn_a > 0.0:
                                    base_w = max(base_w, hn_a)
                            if boost_guests:
                                gn_a = host_guest_needs.get(a, 0.0)
                                if gn_a > 0.0:
                                    base_w = max(base_w, gn_a * scale)
                            cand_need[a] = base_w
                    w_try = dict(w)
                    c_flag: list[bool] = []
                    while (
                        solved_eff := _layout(
                            here, plan, drawings, cand_need, w_try, home_time, valued, c_flag,
                            instances, text_min=text_min, code_min=eff, use_tight=True, extra_vroom=extra_v,
                            code_wrap=code_wrap,
                        )
                    ) is None:
                        if not w_try:
                            return None
                        w_try.pop(next(iter(w_try)))
                        c_flag.clear()
                    if _fit_problem(here, solved_eff, hneeds_hard, word_scale=scale, check_hosts=include_hosts) is not None:
                        return None
                    for a in here:
                        if a in plan.code:
                            n_rows_c = len(_code_rows(plan.code[a].lines, code_wrap.get(a)))
                            fs_c = solved_eff[a][3] / (n_rows_c * CODE_LINE + 2 * CODE_PAD)
                            if fs_c < TEXT_MIN - 0.25:
                                return None
                        elif drawings[instances[a].member].screen is None:
                            wn_a = word_need.get(a, 0.0)
                            if wn_a > 0.0 and text_min * solved_eff[a][2] / wn_a < TEXT_MIN - 0.25:
                                return None
                    if (g_err := _guests_fit_in_layout(solved_eff, b, start, check_until, allow_sf=True)) is not None:
                        last_guest_err.append(g_err)
                        return None
                    return solved_eff

                fallback_places: dict[str, Box] | None = None
                for eff_try in range(text_min - 1, TEXT_MIN - 1, -1):
                    if (cand_p := _try_eff(eff_try, include_hosts=True)) is not None:
                        fallback_places = cand_p
                        break
                if fallback_places is None and (
                    any(hneeds_hard.get(a, 0.0) > 0.0 for a in here) or guest_prob is not None
                ):
                    for eff_try in range(text_min, TEXT_MIN - 1, -1):
                        if host_guest_needs and (
                            cand_p := _try_eff(eff_try, include_hosts=False, boost_guests=True)
                        ) is not None:
                            fallback_places = cand_p
                            break
                        if (cand_p := _try_eff(eff_try, include_hosts=False, boost_guests=False)) is not None:
                            fallback_places = cand_p
                            break
                if fallback_places is not None:
                    places = fallback_places
                    prob = None
                    guest_prob = None
                elif last_guest_err:
                    prob = None
                    guest_prob = last_guest_err[-1]
            if prob is not None:
                kind, culprit = prob
                beat_label = f'beat {b + 1} ("{chapter.beats[b]}")' if b < len(chapter.beats) and chapter.beats[b] else f"beat {b + 1}"
                safe_w, safe_h = WIDTH * SAFE[0], HEIGHT * SAFE[1]
                if kind == "code_overflow":
                    code_here = [a for a in here if a in plan.code]
                    total_code_h = sum(places[a][3] for a in code_here)
                    max_code_w = max(places[a][2] for a in code_here)
                    raise story.Refusal(
                        b + 1,
                        f"{beat_label}: code block `{culprit}` cannot fit at {text_min} px "
                        f"({max_code_w:.0f}x{total_code_h:.0f} px exceeds {safe_w:.0f}x{safe_h:.0f} px): "
                        f"remove lines or shorten lines in `{culprit}`.",
                        "unreadable_text",
                    )
                if kind == "code_no_room":
                    others = [a for a in here if a not in plan.code]
                    raise story.Refusal(
                        b + 1,
                        f"{beat_label} has {len(here)} members on screen ({', '.join(here)}), and code block "
                        f"`{culprit}` at {text_min} px leaves no room beside {', '.join(others)}. "
                        f"Put fewer members on screen at once or give `{culprit}` a beat of its own.",
                        "unreadable_text",
                    )
                if kind == "word":
                    pw = places[culprit][2] if culprit in places else 0.0
                    wn = word_need.get(culprit, 0.0)
                    actual_px = text_min * max(pw, 0.0) / wn
                    if len(here) == 1:
                        reason = (
                            f"{beat_label} has `{culprit}` alone on screen, and its words cannot fit at {text_min} px "
                            f"(would be {actual_px:.0f} px). Use shorter words on `{culprit}` or widen its label box "
                            f"in `cast/{instances[culprit].member}.txt`."
                        )
                    else:
                        ranked = sorted(here, key=lambda x: (x in plan.code, word_need.get(x, 0.0)))
                        fit_count = 0
                        for m_cnt in range(len(here) - 1, 0, -1):
                            keep_set = set(ranked[:m_cnt])
                            sub = [x for x in here if x in keep_set]
                            sub_w = {wk: wv for wk, wv in w.items() if wk in sub and str(wv.host) in sub}
                            sub_crowded: list[bool] = []
                            sub_places = _layout(
                                sub, plan, drawings, needs(beat_out[b], focus), sub_w, home_time,
                                valued, sub_crowded, instances, text_min=text_min, code_wrap=code_wrap,
                            )
                            if sub_places is not None and not sub_crowded and _fit_problem(sub, sub_places, hneeds_hard) is None:
                                fit_count = m_cnt
                                break
                        mention_count: dict[str, int] = {
                            x: sum(1 for sen in chapter.sentences if sen.beat == b for chg in sen.changes if x in _named(chg))
                            for x in here
                        }
                        not_in_beat = [x for x in here if x not in beat_named_b]
                        in_beat = sorted(
                            (x for x in here if x in beat_named_b),
                            key=lambda x: (mention_count[x], -word_need.get(x, 0.0)),
                        )
                        excess = max(1, len(here) - fit_count)
                        could_leave = (not_in_beat + in_beat)[:max(len(not_in_beat), excess)]
                        if fit_count == 0:
                            reason = (
                                f"{beat_label} has {len(here)} members on screen ({', '.join(here)}), and `{culprit}` "
                                f"cannot fit its words at {text_min} px even alone (would be {actual_px:.0f} px). "
                                f"Put fewer members on screen at once and use shorter words on `{culprit}`."
                            )
                        else:
                            leave_note = (
                                f"make {', '.join(could_leave)} leave with `.exit` (not named in this beat)"
                                if not_in_beat and len(not_in_beat) >= excess
                                else f"make {', '.join(could_leave)} leave with `.exit` (or move to another beat)"
                            )
                            reason = (
                                f"{beat_label} has {len(here)} members on screen ({', '.join(here)}), and only "
                                f"{fit_count} fit with their words at {text_min} px (`{culprit}` would be {actual_px:.0f} px). "
                                f"Put fewer members on screen at once: {leave_note}."
                            )
                    raise story.Refusal(b + 1, reason, "unreadable_text")
                pw = places[culprit][2] if culprit in places else 0.0
                hn = hneeds_hard.get(culprit, 0.0)
                raise story.Refusal(
                    b + 1,
                    f"{beat_label}: `{culprit}` cannot fit its parts' words and resting members apart at {text_min} px "
                    f"(needs {hn:.0f} px wide, has {pw:.0f} px): put fewer members or values on `{culprit}` at once, "
                    f"or use shorter words.",
                    "unreadable_text",
                )
            if guest_prob is not None:
                raise _guest_refusal(b + 1, b, guest_prob)
        if settle and all(abs(p[2] / homes[a][2] - 1) < SETTLE and abs(p[0] + p[2] / 2 - homes[a][0] - homes[a][2] / 2)
                          < SETTLE * WIDTH / 4 for a, p in places.items() if a in homes):
            return  # neither larger nor nearer the middle: moving would be motion for nothing
        if text_min > TEXT_MIN and allow_shortfall:
            beat_label = f'beat {b + 1} ("{chapter.beats[b]}")' if b < len(chapter.beats) and chapter.beats[b] else f"beat {b + 1}"
            for a in here:
                if a not in places:
                    continue
                if a in plan.code:
                    n_rows_a = len(_code_rows(plan.code[a].lines, code_wrap.get(a)))
                    fs_a = places[a][3] / (n_rows_a * CODE_LINE + 2 * CODE_PAD)
                    if fs_a < text_min - 0.5:
                        sz = max(TEXT_MIN, round(fs_a))
                        _record_shortfall(
                            b + 1,
                            a,
                            sz,
                            f"{beat_label}: `{a}` set at {sz} px (under {text_min} px)",
                        )
                elif drawings[instances[a].member].screen is None:
                    wn_a = word_need.get(a, 0.0)
                    if wn_a > 0.0:
                        actual_px = text_min * max(places[a][2], 0.0) / wn_a
                        if actual_px < text_min - 0.5:
                            sz = max(TEXT_MIN, round(actual_px))
                            _record_shortfall(
                                b + 1,
                                a,
                                sz,
                                f"{beat_label}: `{a}` words set at {sz} px (under {text_min} px)",
                            )
        if text_min <= TEXT_MIN:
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
        else:
            def _carry_touches(host_a: str, old_p: PosePoint, new_p: PosePoint) -> None:
                for o_t, q_t in list(pos.items()):
                    q_dk = q_t[3]
                    if q_dk is not None and str(q_dk.host) == host_a and (o_t, q_dk) in touch:
                        nq_t = rest(o_t, q_dk, new_p)
                        tr[o_t].moves.append(Move(t0, t1, (q_t[0], q_t[1], q_t[2]), nq_t, str(q_dk), q_dk))
                        pos[o_t] = (nq_t[0], nq_t[1], nq_t[2], q_dk)
                        _carry_touches(o_t, (q_t[0], q_t[1], q_t[2]), nq_t)

            moved_hosts: list[tuple[str, PosePoint, PosePoint]] = []
            for a, p in places.items():
                new = (p[0] + p[2] / 2, p[1] + p[3] / 2, p[2])
                if a in pos and pos[a][3] is not None:
                    homes[a] = p
                    continue
                if a in pos and homes[a] != p:
                    prev_pos = (pos[a][0], pos[a][1], pos[a][2])
                    tr[a].moves.append(Move(t0, t1, prev_pos, new))
                    moved_hosts.append((a, prev_pos, new))
                if a not in pos or homes[a] != p:
                    pos[a] = (new[0], new[1], new[2], None)
                homes[a] = p
                first_home.setdefault(a, p)

            for h_a, old_p, new_p in moved_hosts:
                _carry_touches(h_a, old_p, new_p)

            # Re-place any resting non-touch guests on hosts in `places` against the full updated stage.
            def _is_home_move_of(chg_m: direction.Direction, who_s: str) -> bool:
                match chg_m:
                    case direction.Move(who=w_m, to=to_m):
                        if str(w_m) != who_s:
                            return False
                        match to_m:
                            case direction.Home():
                                return True
                            case direction.Target():
                                return False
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
                        return False
                    case _ as never:
                        assert_never(never)

            beat_label_r = f'beat {b + 1} ("{chapter.beats[b]}")' if b < len(chapter.beats) and chapter.beats[b] else f"beat {b + 1}"
            for h_id in places:
                g_list = _active_guests_on(h_id, start)
                if not g_list:
                    continue
                # Skip guests that immediately return home at `start` (their -> home move is about to run)
                g_stay = [
                    (g_o, g_dk) for g_o, g_dk in g_list
                    if not any(
                        chapter.sentences[k_s].beat == b
                        and onset[id(chg)][1] <= start + EPS
                        and _is_home_move_of(chg, g_o)
                        for k_s, chg in changes
                    )
                ]
                if not g_stay:
                    continue
                cur_boxes: dict[str, Box] = {
                    o_b: _pos_to_box(o_b, (q_b[0], q_b[1], q_b[2]))
                    for o_b, q_b in pos.items()
                    if leave[o_b] > start + EPS and not _is_away_at(o_b, start)
                }
                cur_boxes[h_id] = places[h_id]
                placed_g, g_sfs, err_g = _place_host_guests_48(
                    h_id, places[h_id], g_stay, cur_boxes, b, start, beat_out[b], allow_sf=allow_shortfall,
                )
                if placed_g is None:
                    assert err_g is not None
                    raise _guest_refusal(b + 1, b, err_g)
                for g_sf_id, g_sf_sz in g_sfs:
                    _record_shortfall(
                        b + 1,
                        g_sf_id,
                        g_sf_sz,
                        f"{beat_label_r}: `{g_sf_id}` resting words set at {g_sf_sz} px (under {text_min} px)",
                    )
                for g_o, g_dk in g_stay:
                    new_gp = placed_g[g_o]
                    prev_gp = (pos[g_o][0], pos[g_o][1], pos[g_o][2])
                    if (
                        abs(prev_gp[0] - new_gp[0]) > 0.5
                        or abs(prev_gp[1] - new_gp[1]) > 0.5
                        or abs(prev_gp[2] - new_gp[2]) > 0.5
                    ):
                        tr[g_o].moves.append(Move(t0, t1, prev_gp, new_gp, str(g_dk), g_dk))
                    pos[g_o] = (new_gp[0], new_gp[1], new_gp[2], g_dk)
                    _carry_touches(g_o, prev_gp, new_gp)

    # A beat is framed for who is on stage so far, and framed again when a sentence brings someone new:
    # what is there first is large while it is alone, and makes room as the others arrive.
    shown = [{a for c in s.changes for a in _named(c) if a in drawn and drawings[instances[a].member].screen is not None}
             for s in chapter.sentences]  # the screens each sentence is about: the one read takes the room
    news = [k for k, s in enumerate(chapter.sentences) if k == 0 or s.beat != chapter.sentences[k - 1].beat
            or any(first_said.get(a) == k for c in s.changes for a in _named(c) if a in tr) or k - 1 in docks
            or shown[k] and shown[k] != shown[k - 1]]
    hold_spans: list[tuple[float, float]] = []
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
            val_typeset = False
            typed_done: float | None = None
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
                        v_start = wait(value, t0)
                        if v_start < beat_end:
                            vs.append((v_start, beat_end, _thin(value)))
                            v_sent_end = next((s1 for s0, s1 in spans if s0 - EPS <= v_start <= s1 + EPS), spans[k][1])
                            me.value_ends.append((v_start, v_sent_end + FADE))
                    done = t1 + POSE
                    val = value
                    label = f"{who_id}.{pose}" + (f" ({value})" if value else "")
                case direction.Light(who=who, part=part, value=value):
                    who_id = str(who)
                    me = tr[who_id]
                    typeset = drawings[who.member].screen is not None
                    val_typeset = typeset
                    if typeset and value:  # typed into the field, and it stays there
                        me.fills.append((wait(value, t0), str(part), value))
                    v_start = wait(value, t0) if value else t0
                    early = bool(value) and not typeset and v_start > t0
                    me.points.append((t0, spans[k][1] + FADE, str(part), "" if typeset or early else _thin(value)))
                    if early:  # the words alone, later: a point that never lights
                        me.points.append((v_start, -math.inf, str(part), _thin(value)))
                        v_sent_end = next((s1 for s0, s1 in spans if s0 - EPS <= v_start <= s1 + EPS), spans[k][1])
                        me.value_ends.append((v_start, v_sent_end + FADE))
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
                            prev_host_dk = pos[who_id][3]
                            b = (hx + hw / 2, hy + hh / 2, hw)
                            me.moves.append(Move(t0, t1, cur_pos, b))
                            pos[who_id] = (b[0], b[1], b[2], None)
                            if text_min > TEXT_MIN and prev_host_dk is not None and (who_id, prev_host_dk) not in touch:
                                prev_h = str(prev_host_dk.host)
                                rem_g = _active_guests_on(prev_h, t1)
                                if rem_g and prev_h in pos:
                                    hb_prev = _pos_to_box(prev_h, (pos[prev_h][0], pos[prev_h][1], pos[prev_h][2]))
                                    cur_boxes_h: dict[str, Box] = {
                                        o_b: _pos_to_box(o_b, (q_b[0], q_b[1], q_b[2]))
                                        for o_b, q_b in pos.items()
                                        if leave[o_b] > t1 + EPS and not _is_away_at(o_b, t1)
                                    }
                                    placed_rem, rem_sfs, _ = _place_host_guests_48(
                                        prev_h, hb_prev, rem_g, cur_boxes_h, s.beat, t1, beat_out[s.beat],
                                        allow_sf=allow_shortfall,
                                    )
                                    if placed_rem is not None:
                                        beat_label_h = f'beat {s.beat + 1} ("{chapter.beats[s.beat]}")' if s.beat < len(chapter.beats) and chapter.beats[s.beat] else f"beat {s.beat + 1}"
                                        for g_sf_id, g_sf_sz in rem_sfs:
                                            _record_shortfall(
                                                s.beat + 1,
                                                g_sf_id,
                                                g_sf_sz,
                                                f"{beat_label_h}: `{g_sf_id}` resting words set at {g_sf_sz} px (under {text_min} px)",
                                            )
                                        for g_o, g_dk in rem_g:
                                            new_gp = placed_rem[g_o]
                                            prev_gp = (pos[g_o][0], pos[g_o][1], pos[g_o][2])
                                            if (
                                                abs(prev_gp[0] - new_gp[0]) > 0.5
                                                or abs(prev_gp[1] - new_gp[1]) > 0.5
                                                or abs(prev_gp[2] - new_gp[2]) > 0.5
                                            ):
                                                tr[g_o].moves.append(Move(t0, t1, prev_gp, new_gp, str(g_dk), g_dk))
                                            pos[g_o] = (new_gp[0], new_gp[1], new_gp[2], g_dk)
                            label = f"{who_id}.home"
                        case direction.Target() as to_dock:
                            dock = chain.get(id(c), to_dock)
                            host = str(dock.host)
                            hp = (
                                (pos[host][0], pos[host][1], pos[host][2])
                                if host in pos
                                else (homes[host][0] + homes[host][2] / 2, homes[host][1] + homes[host][3] / 2, homes[host][2])
                            )
                            if text_min > TEXT_MIN and (who_id, dock) not in touch:
                                host_box_m = _pos_to_box(host, hp)
                                prev_guests = [
                                    (g_o, g_dk) for g_o, g_dk in _active_guests_on(host, t1) if g_o != who_id
                                ]
                                guests_now = [*prev_guests, (who_id, dock)]
                                cur_boxes_m: dict[str, Box] = {
                                    o_b: _pos_to_box(o_b, (q_b[0], q_b[1], q_b[2]))
                                    for o_b, q_b in pos.items()
                                    if o_b != who_id and leave[o_b] > t1 + EPS and not _is_away_at(o_b, t1)
                                }
                                cur_boxes_m[host] = host_box_m
                                placed_m, m_sfs, err_m = _place_host_guests_48(
                                    host, host_box_m, guests_now, cur_boxes_m, s.beat, t1, beat_out[s.beat],
                                    allow_sf=allow_shortfall,
                                )
                                if placed_m is None:
                                    assert err_m is not None
                                    raise _guest_refusal(k + 1, s.beat, err_m)
                                beat_label_m = f'beat {s.beat + 1} ("{chapter.beats[s.beat]}")' if s.beat < len(chapter.beats) and chapter.beats[s.beat] else f"beat {s.beat + 1}"
                                for g_sf_id, g_sf_sz in m_sfs:
                                    _record_shortfall(
                                        s.beat + 1,
                                        g_sf_id,
                                        g_sf_sz,
                                        f"{beat_label_m}: `{g_sf_id}` resting words set at {g_sf_sz} px (under {text_min} px)",
                                    )
                                b = placed_m[who_id]
                                me.moves.append(Move(t0, t1, cur_pos, b, str(dock), dock))
                                pos[who_id] = (b[0], b[1], b[2], dock)
                                for g_o, g_dk in prev_guests:
                                    new_gp = placed_m[g_o]
                                    prev_gp = (pos[g_o][0], pos[g_o][1], pos[g_o][2])
                                    if (
                                        abs(prev_gp[0] - new_gp[0]) > 0.5
                                        or abs(prev_gp[1] - new_gp[1]) > 0.5
                                        or abs(prev_gp[2] - new_gp[2]) > 0.5
                                    ):
                                        tr[g_o].moves.append(Move(t0, t1, prev_gp, new_gp, str(g_dk), g_dk))
                                    pos[g_o] = (new_gp[0], new_gp[1], new_gp[2], g_dk)
                                    for o_t, q_t in list(pos.items()):
                                        q_tdk = q_t[3]
                                        if q_tdk is not None and str(q_tdk.host) == g_o and (o_t, q_tdk) in touch:
                                            nq_t = rest(o_t, q_tdk, new_gp)
                                            tr[o_t].moves.append(Move(t0, t1, (q_t[0], q_t[1], q_t[2]), nq_t, str(q_tdk), q_tdk))
                                            pos[o_t] = (nq_t[0], nq_t[1], nq_t[2], q_tdk)
                            else:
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
                    typed_done = done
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
            val_w = wait(val, t0) if val else None
            if val_w is not None and val_w <= spans[k][1]:
                done = max(done, val_w + max(FADE, TYPE_FIELD))
            cue_done = direction_landing(
                c, t0, t1, typed_done=typed_done, val_wait=val_w, sent_end=spans[k][1],
            )
            if cue_done is not None:
                cues_by_sent[k].append(cue_done)
            if val_w is not None and spans[k][1] < val_w < beat_end:
                reveal_dur = TYPE_FIELD if val_typeset else FADE
                for j in range(k + 1, len(spans)):
                    if spans[j][0] - EPS <= val_w <= spans[j][1] + EPS:
                        cues_by_sent[j].append(val_w + reveal_dur)
                        break
            landed[k] = max(landed[k], done)
            if done > last_change[k][0]:  # what the sentence wrote that lands last, for lint's `late`
                last_change[k] = (done, label)
            if val_w is not None and val_w <= spans[k][1]:  # one waiting for a later sentence's term is that one's
                started[k] = max(started[k], val_w)
        last = k + 1 == len(chapter.sentences) or chapter.sentences[k + 1].beat != s.beat
        if last and k in docks:  # the beat's last arrival left a place: what is left grows into it for the rest
            t0 = move_end[k] + LAND
            settle_named = beat_named_map.get(s.beat, set()) if text_min > TEXT_MIN else set(actors)
            reframe(s.beat, spans[k][1], beat_out[s.beat], t0, t0 + MOVE, set(), settle_named, settle=True)
            landed[k], started[k] = max(landed[k], t0 + MOVE), max(started[k], t0)
        if not now and "strong" in look.ways:  # a sentence that singles nothing out (a hold, a summing-up) holds
            hold_spans.append((spans[k][0], spans[k + 1][0] if k + 1 < len(spans) else seconds))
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
        paced: list[Move] = []
        for move in me.moves:
            # Geometry is known only after layout. Keep every landing and every reveal;
            # shorten a long journey when narration leaves less room than it wants.
            sent_start = max((s for s, _ in spans if s <= move.t1 + EPS), default=0.0)
            available = max(enter[a] + ENTER, sent_start - LEAD,
                            paced[-1].t1 if paced else 0.0)
            if not any(s - EPS <= move.t1 <= e + EPS for s, e in spans):
                # Automatic layout changes in a rest already have a safe window
                # after the preceding card/beat. Do not expand it into that beat.
                available = max(available, move.t0)
            distance = math.hypot(move.b[0] - move.a[0], move.b[1] - move.a[1])
            paced.append(dataclasses.replace(move, t0=travel_start(move.t1, available, distance)))
        me.moves[:] = paced
        if member in plan.code:
            lines = plan.code[member].lines
            typed_rows = me.typed if me.typed is not None else tuple(() for _ in lines)
            typed = tuple(f if f else (0,) * len(lines[r])  # lines nobody types are there from the start
                          for r, f in enumerate(typed_rows))
            out.append(Actor(a, member, "code", first_home[a], enter[a], leave[a], tuple(me.moves), light=tuple(lights[a]),
                             typed=typed, marks=tuple(me.marks), lines=lines, away=tuple(away[a]), name=inst.name,
                             code_cols=code_wrap.get(a)))
        else:
            first = plan.cast[member].poses[0]
            d_a = drawings[member]
            is_sc = d_a.screen is not None
            poses_a = tuple(me.poses) or ((-1.0, first, first),)
            points_a = tuple(me.points)
            moves_a = tuple(me.moves)
            row_out = (
                _actor_row_outside(d_a, first_home[a], moves_a, poses_a, points_a, text_min)
                if text_min > TEXT_MIN and not is_sc
                else frozenset()
            )
            out.append(Actor(a, member, "drawing", first_home[a], enter[a], leave[a], moves_a,
                             poses_a, tuple(me.values),
                             points_a, tuple(lights[a]), fills=tuple(me.fills), away=tuple(away[a]),
                             name=_actor_name(inst, plan), row_outside=row_out, is_screen=is_sc,
                             value_ends=tuple(me.value_ends)))
    out += [Actor(lid, lid, "link", (0, 0, 0, 0), t0, t1, light=tuple(lights[lid]), ends=ends)
            for lid, (t0, t1, ends) in links.items()]
    if text_min > TEXT_MIN:
        out = [
            dataclasses.replace(
                a_o,
                grow_slack=_actor_grow_slack(a_o, out, drawings[a_o.member], text_min, seconds, spans),
            )
            if a_o.kind == "drawing" and not a_o.is_screen and a_o.member in drawings
            else a_o
            for a_o in out
        ]
    wide = {
        a for a in actors
        if a not in plan.code and _effective_size(plan.cast[instances[a].member], word_need.get(a, 0.0), text_min) == "wide"
    }
    tl = Timeline(
        seconds,
        tuple(spans),
        tuple(sorted(set(keys))),
        look,
        tuple(out),
        _camera(chapter, spans, onset, out, drawings, wide, look, value_font=value_font, text_min=text_min, seconds=seconds),
        tuple(zip(landed, begun, started, last_change)),
        text_min=text_min,
        shortfalls=tuple(sorted(shortfalls_by_key.values())),
        cues=tuple(tuple(cs) for cs in cues_by_sent),
        hold_spans=tuple(hold_spans),
    )
    if text_min > TEXT_MIN:
        _check_48px_layout(tl, drawings)
    return tl


def _union(p: Box, q: Box) -> Box:
    x0, y0 = min(p[0], q[0]), min(p[1], q[1])
    return (x0, y0, max(p[0] + p[2], q[0] + q[2]) - x0, max(p[1] + p[3], q[1] + q[3]) - y0)


def _reach(
    a: Actor,
    t: float,
    box: Box,
    d: cast.Drawing,
    boxes: dict[str, Box] | None = None,
    *,
    value_font: int = VALUE_FONT,
    text_min: int = TEXT_MIN,
) -> Box:
    """A member's box with the words it shows at t beside its parts and under it: what a view must hold."""
    k = box[2] / d.box[2]
    if text_min <= TEXT_MIN:
        number_font = _number_font(text_min)
        taken_r: list[Box] = []
        outside_r = [pl for pl in _part_value_placements(a, t, d, box, text_min, None) if not pl.inside]
        pill_map_r = _part_pill_boxes(
            d, [(pl.part, pl.text) for pl in outside_r], k, taken_r, box=box,
            label_screen_boxes=[], value_font=value_font,
            number_font=number_font, text_min=text_min,
        )
        for pl in outside_r:
            x, y, w, h = pill_map_r[pl.part]
            sb_r: Box = (box[0] + (x - d.box[0]) * k, box[1] + (y - d.box[1]) * k, w * k, h * k)
            taken_r.append(sb_r)
            box = _union(box, sb_r)
        for s, e, text in () if d.label else a.values:
            if s - FADE < t < e + FADE:
                pw = len(text) * MONO * value_font + value_font
                box = _union(box, (box[0] + box[2] / 2 - pw / 2, box[1] + box[3] + 14, pw, value_font * 1.5))
        return box

    orig = box
    reach = box
    sh = shifts(a, t, d) if d.screen is None else {}
    label_sboxes = _actor_label_screen_boxes(a, t, d, orig, k, sh, text_min=text_min)
    number_font = _number_font(text_min)
    taken_48: list[Box] = []
    all_pls = _part_value_placements(a, t, d, orig, text_min, sh or None)
    if d.screen is None:
        rise = RISE * (1.0 - ease((t - a.enter) / ENTER))
        base_m: _Affine = (k, 0.0, 0.0, k, orig[0] - d.box[0] * k, orig[1] + rise - d.box[1] * k)
        for pl in all_pls:
            if pl.inside and pl.grown and pl.box is not None:
                m_pv = _mul_affine(base_m, _part_affine(d, pl.part, sh))
                reach = _union(reach, _transform_box(m_pv, pl.box.box))
                for ov_part, _, ov_box in pl.extra_overrides:
                    m_ov = _mul_affine(base_m, _part_affine(d, ov_part, sh))
                    reach = _union(reach, _transform_box(m_ov, ov_box))
        for _, db in _number_digit_boxes(d, k, number_font, text_min=text_min):
            sb_d: Box = (orig[0] + (db[0] - d.box[0]) * k, orig[1] + (db[1] - d.box[1]) * k, db[2] * k, db[3] * k)
            reach = _union(reach, sb_d)
    outside_48 = [pl for pl in all_pls if not pl.inside and not pl.unfit]
    pill_map_48 = _part_pill_boxes(
        d, [(pl.part, pl.text) for pl in outside_48], k, taken_48, box=orig,
        label_screen_boxes=label_sboxes, value_font=value_font,
        number_font=number_font, text_min=text_min,
    )
    for pl in outside_48:
        x, y, w, h = pill_map_48[pl.part]
        sb_48: Box = (orig[0] + (x - d.box[0]) * k, orig[1] + (y - d.box[1]) * k, w * k, h * k)
        taken_48.append(sb_48)
        reach = _union(reach, _pill_text_box_screen(sb_48, value_font))
    for s, e, text in () if d.label else a.values:
        if s - FADE < t < e + FADE:
            ph = value_font * 1.5
            tw = len(text) * MONO * value_font
            ty = orig[1] + orig[3] + 14 + ph * 0.68
            reach = _union(reach, (orig[0] + orig[2] / 2 - tw / 2, ty - 0.72 * value_font, tw, 0.8 * value_font))
    return reach


def _cut(b: Box, cx: float, cy: float, vx: float, vy: float) -> bool:
    """True where the view centred at (cx, cy), vx by vy each side, takes some of box b and not all of it."""
    return not (b[0] + b[2] <= cx - vx or b[0] >= cx + vx or b[1] + b[3] <= cy - vy or b[1] >= cy + vy) \
        and not (b[0] >= cx - vx and b[0] + b[2] <= cx + vx and b[1] >= cy - vy and b[1] + b[3] <= cy + vy)


def _cut_slack(b: Box, cx: float, cy: float, vx: float, vy: float, slack: float = 0.0) -> bool:
    """True where the view centred at (cx, cy) with half-extents (vx, vy) cuts box `b` by more than `slack`."""
    left, right = cx - vx, cx + vx
    top, bottom = cy - vy, cy + vy
    x0, y0, x1, y1 = b[0], b[1], b[0] + b[2], b[1] + b[3]
    if x1 <= left + slack or x0 >= right - slack or y1 <= top + slack or y0 >= bottom - slack:
        return False
    if x0 >= left - slack and x1 <= right + slack and y0 >= top - slack and y1 <= bottom + slack:
        return False
    return True


def _camera_rest_intervals(
    camera_keys: Sequence[tuple[float, Aim]],
    seconds: float,
) -> list[tuple[int, float, float, Aim]]:
    """Every rest interval of the camera as `(key_index, start, end, aim)` (`key_index == -1` before the first key)."""
    home: Aim = (WIDTH / 2, HEIGHT / 2, 1.0)
    if seconds <= 0.0:
        return []
    if not camera_keys:
        return [(-1, 0.0, seconds, home)]
    out: list[tuple[int, float, float, Aim]] = []
    if camera_keys[0][0] > 1e-6:
        out.append((-1, 0.0, min(camera_keys[0][0], seconds), home))
    at: Aim = home
    frm: Aim | None = None
    to: Aim | None = None
    start = 0.0
    for idx, (when, aim_val) in enumerate(camera_keys):
        if to is not None and frm is not None:
            at = _toward(frm, to, ease((when - start) / CAMERA))
        frm = at if len(at) == len(aim_val) else aim_val if len(aim_val) == 2 else home
        to, start = aim_val, when
        next_when = camera_keys[idx + 1][0] if idx + 1 < len(camera_keys) else seconds
        r0 = when if frm == to else when + CAMERA
        r1 = min(next_when, seconds)
        if r0 <= r1 - 1e-6:
            out.append((idx, r0, r1, to))
    return out


def cut_at_rest(
    timeline: Timeline,
    drawings: dict[str, cast.Drawing] | None = None,
) -> list[tuple[float, str]]:
    """Return `(time, member)` for every shown member cut by the frame edge at any camera rest view.
    When `drawings` is given, also checks each non-screen drawing's full reach (part value pills,
    grown boxes, and numbered-part digits). Passing cuts during camera moves are ignored."""
    if timeline.seconds <= 0.0:
        return []
    n_frames = max(1, round(timeline.seconds * FPS))
    overlays = getattr(timeline, "overlays", ())
    value_font = _value_font(timeline.text_min)
    out: list[tuple[float, str]] = []
    for _, r0, r1, aim_val in _camera_rest_intervals(timeline.camera, timeline.seconds):
        views: tuple[View, ...] = aim_val if len(aim_val) == 2 else (aim_val,)
        tall = HEIGHT / len(views)
        f0 = max(0, math.ceil(r0 * FPS - 1e-6))
        f1 = min(n_frames - 1, math.floor(r1 * FPS + 1e-6))
        if f0 > f1:
            continue
        reported: set[str] = set()
        for fi in range(f0, f1 + 1):
            t = fi / FPS
            if overlays and any(ov.veil(t) >= 0.99 for ov in overlays):
                continue
            seen = scene(timeline, t)
            boxes = {a.id: b for a, b, _ in seen}
            for a, box, op in seen:
                if a.kind == "link" or op <= 0.05 or a.id in reported:
                    continue
                d = drawings.get(a.member) if drawings is not None and a.kind == "drawing" else None
                is_sc = a.is_screen or (d is not None and d.screen is not None)
                check_box = (
                    _reach(a, t, box, d, boxes, value_font=value_font, text_min=timeline.text_min)
                    if d is not None and d.screen is None
                    else box
                )
                for cx, cy, z in views:
                    if is_sc and z > 1.0 + 1e-4:
                        if box[0] <= cx <= box[0] + box[2] and box[1] <= cy <= box[1] + box[3]:
                            continue
                    vx, vy = WIDTH / (2.0 * z), tall / (2.0 * z)
                    if _cut_slack(check_box, cx, cy, vx, vy, 1.0 / z):
                        out.append((round(t, 2), a.id))
                        reported.add(a.id)
                        break
    out.sort(key=lambda item: (item[0], item[1]))
    return out


def _enforce_uncut_rests(
    keys: list[tuple[float, Aim]],
    seconds: float,
    tracks: Sequence[Actor],
    drawings: dict[str, cast.Drawing],
    look_style: cast.Look,
    *,
    value_font: int,
    text_min: int,
) -> list[tuple[float, Aim]]:
    """Ensure every non-home single-view camera rest holds all visible members wholly in or wholly out.
    Widens any rest view that cuts a member (using the smallest widening that clears all cuts across
    the rest interval) or returns to `home` if widening drops below `NEAR`."""
    home: View = (WIDTH / 2, HEIGHT / 2, 1.0)
    if not keys or seconds <= 0.0:
        return keys

    def _dedup(ks: list[tuple[float, Aim]]) -> list[tuple[float, Aim]]:
        clean: list[tuple[float, Aim]] = []
        prev: Aim = home
        for wt, am in ks:
            if am == prev:
                continue
            clean.append((wt, am))
            prev = am
        return clean

    cur = _dedup(keys)
    n_frames = max(1, round(seconds * FPS))
    look_tl = Timeline(seconds, (), (), look_style, tuple(tracks), text_min=text_min)

    for _ in range(len(cur) + 2):
        changed = False
        for key_idx, r0, r1, aim_val in _camera_rest_intervals(cur, seconds):
            if key_idx < 0 or len(aim_val) != 3:
                continue
            cx, cy, z = aim_val
            if abs(z - 1.0) <= 1e-4:
                continue
            f0 = max(0, math.ceil(r0 * FPS - 1e-6))
            f1 = min(n_frames - 1, math.floor(r1 * FPS + 1e-6))
            if f0 > f1:
                continue

            frame_boxes: list[list[Box]] = []
            any_cut = False
            vx0, vy0 = WIDTH / (2.0 * z), HEIGHT / (2.0 * z)
            for fi in range(f0, f1 + 1):
                t = fi / FPS
                seen = scene(look_tl, t)
                boxes = {a.id: b for a, b, _ in seen}
                row_b: list[Box] = []
                for a, box, op in seen:
                    if a.kind == "link" or op <= 0.05:
                        continue
                    d = drawings.get(a.member) if a.kind == "drawing" else None
                    is_sc = a.is_screen or (d is not None and d.screen is not None)
                    if is_sc and box[0] <= cx <= box[0] + box[2] and box[1] <= cy <= box[1] + box[3]:
                        continue
                    cb = (
                        _reach(a, t, box, d, boxes, value_font=value_font, text_min=text_min)
                        if d is not None and d.screen is None
                        else box
                    )
                    row_b.append(cb)
                    if not any_cut and _cut_slack(cb, cx, cy, vx0, vy0, 0.0):
                        any_cut = True
                frame_boxes.append(row_b)

            if not any_cut:
                continue

            framed: Box | None = None
            left0, right0 = cx - vx0, cx + vx0
            top0, bot0 = cy - vy0, cy + vy0
            for row_b in frame_boxes:
                for cb in row_b:
                    if not (cb[0] + cb[2] <= left0 or cb[0] >= right0 or cb[1] + cb[3] <= top0 or cb[1] >= bot0):
                        framed = cb if framed is None else _union(framed, cb)

            new_view: View = home
            if framed is not None:
                for _ in range(len(tracks) + 2):
                    ncx = framed[0] + framed[2] / 2.0
                    ncy = framed[1] + framed[3] / 2.0
                    nz = min(z, CLOSE, WIDTH * SAFE[0] / framed[2], HEIGHT * SAFE[1] / framed[3])
                    if nz < NEAR:
                        new_view = home
                        break
                    nvx, nvy = WIDTH / (2.0 * nz), HEIGHT / (2.0 * nz)
                    added = False
                    for row_b in frame_boxes:
                        for cb in row_b:
                            if _cut_slack(cb, ncx, ncy, nvx, nvy, 0.0):
                                framed = _union(framed, cb)
                                added = True
                    if not added:
                        new_view = (ncx, ncy, nz)
                        break

            cur[key_idx] = (cur[key_idx][0], new_view)
            changed = True
            break
        if not changed:
            break
        cur = _dedup(cur)
    return cur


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
    *,
    value_font: int = VALUE_FONT,
    text_min: int = TEXT_MIN,
    seconds: float | None = None,
) -> tuple[tuple[float, Aim], ...]:
    """Close shots, so a phone reads what a sentence is about: from where a beat points at a part or puts
    something in one, sentence by sentence, back to the whole stage for a newcomer, anything else, and the
    beat's rest. A shot frames its host (a wide one: the part and its neighbours; a screen: its fields, inside
    the window), every other member wholly in view or out, or is not taken. Fields of two windows are two such
    shots, a half of the frame each. The film ends on the whole stage: the last picture is the mechanism."""
    byid = {a.id: a for a in tracks}
    keys: list[tuple[float, Aim]] = []
    home: View = (WIDTH / 2, HEIGHT / 2, 1.0)
    look_tl = Timeline(0.0, (), (), look_style, tuple(tracks), text_min=text_min)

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
        elif text_min <= TEXT_MIN and host in wide and part in d.pivots:  # the part with a neighbour each side, the host's whole height
            sib = sorted((p for p in d.nesting if d.nesting[p] == d.nesting.get(part, "")), key=lambda p: d.pivots[p][0])
            i = sib.index(part) if part in sib else 0
            ext = [_extent(d, p) for p in sib[max(0, i - 1):i + 2]] or [_extent(d, part)]
            x0, x1 = min(e[0] for e in ext), max(e[0] + e[2] for e in ext)
            box = (hb[0] + (x0 - d.box[0]) * k, hb[1], (x1 - x0) * k, hb[3])
        inside = {host}
        for i, (o, ob) in seen.items():  # what rests in it is part of the shot
            dock_to = _docked_to(o, t)
            if dock_to is not None and str(dock_to.host) == host and (text_min > TEXT_MIN or host not in wide or str(dock_to) == f"{host}.{part}"):
                od = drawings.get(o.member) if o.kind == "drawing" else None
                oreach = _reach(o, t, ob, od, boxes, value_font=value_font, text_min=text_min) if od is not None else ob
                box = _union(box, oreach)
                inside.add(i)
                if core is not None:
                    core = _union(core, oreach)
        if (text_min > TEXT_MIN or host not in wide) and d.screen is None:
            box = _union(box, _reach(a, t, hb, d, boxes, value_font=value_font, text_min=text_min))
        if text_min > TEXT_MIN:
            others: list[Box] = []
            for i, (o, ob) in seen.items():
                if i in inside or o.kind == "link":
                    continue
                od = drawings.get(o.member) if o.kind == "drawing" else None
                others.append(
                    _reach(o, t, ob, od, boxes, value_font=value_font, text_min=text_min)
                    if od is not None and od.screen is None
                    else ob
                )
        else:
            others = [ob for i, (o, ob) in seen.items() if i not in inside and o.kind != "link"]
        if isinstance(d.screen, screens.Screen) and core is not None and tall == HEIGHT:  # a half of a split frames as before
            cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
            z = min(close, WIDTH * SAFE[0] / box[2], tall * SAFE[1] / box[3])
            word_boxes = [(hb[0] + (x - d.box[0]) * k, hb[1] + (y - d.box[1]) * k, w * k, h * k)
                          for x, y, w, h in screens.texts(d.screen, {p: v for s, p, v in a.fills if s <= t or p in parts})]
            return _read_close(z, least, tall, hb, core, word_boxes, others)
        if text_min > TEXT_MIN and d.screen is None:
            framed = box
            while True:
                cx, cy = framed[0] + framed[2] / 2.0, framed[1] + framed[3] / 2.0
                z = min(close, WIDTH * SAFE[0] / framed[2], tall * SAFE[1] / framed[3])
                if z < least:
                    return None
                vx, vy = WIDTH / (2.0 * z), tall / (2.0 * z)
                cut_obs = [ob for ob in others if _cut_slack(ob, cx, cy, vx, vy, 0.0)]
                if not cut_obs:
                    return cx, cy, z
                for ob in cut_obs:
                    framed = _union(framed, ob)
        cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
        z = min(close, WIDTH * SAFE[0] / box[2], tall * SAFE[1] / box[3])  # framed as the stage frames its arrangement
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
            t_aim = fields[-1][0] + LAND + CAMERA if text_min > TEXT_MIN else fields[-1][0] + CAMERA
            return [(fields[-1][0] + LAND, aim(t_aim, host, [fields[-1][1]]))]  # after it lands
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
    sorted_keys = sorted(keys, key=lambda e: e[0])
    if text_min > TEXT_MIN:
        eff_seconds = seconds if seconds is not None else max((e for _, e in spans), default=0.0) + REST
        sorted_keys = _enforce_uncut_rests(
            sorted_keys, eff_seconds, tracks, drawings, look_style,
            value_font=value_font, text_min=text_min,
        )
    return tuple(sorted_keys)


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
    offstage = x < 0 or y < 0 or x + w > WIDTH or y + h > HEIGHT
    for i, m in enumerate(a.moves):
        if t < m.t0 - EPS:
            break
        u = 1.0 if t >= m.t1 - EPS else ease((t - m.t0) / (m.t1 - m.t0))
        (ax, ay, aw), (bx, by, bw) = m.a, m.b
        if i and a.moves[i - 1].t1 > m.t0:  # set off before the last journey ended: from where it is, not a jump
            px, py, pw, ph = place(dataclasses.replace(a, moves=a.moves[:i]), m.t0)
            ax, ay, aw = px + pw / 2, py + ph / 2, pw
        mx, my = (ax + bx) / 2, min(ay, by) - ARC * math.hypot(bx - ax, by - ay)
        cx = (1 - u) ** 2 * ax + 2 * u * (1 - u) * mx + u * u * bx
        cy = (1 - u) ** 2 * ay + 2 * u * (1 - u) * my + u * u * by
        cw = aw + (bw - aw) * u
    ch = cw * h / w  # an arc bows up, never out of the picture
    if not offstage:  # an authored entrance keeps its full eased path through the frame edge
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


def _dock_depth(a: Actor, t: float, byid: dict[str, Actor]) -> int:
    """Nesting depth of `a`'s resting host chain at `t` (0 at home, 1 on a host, 2 on a guest, ...)."""
    depth = 0
    cur: Actor | None = a
    while cur is not None and depth < 16:
        target = _docked_to(cur, t)
        if target is not None:
            host_id = str(target.host)
        elif d_str := docked(cur, t):
            host_id = d_str.split(".", 1)[0]
        else:
            break
        depth += 1
        cur = byid.get(host_id)
    return depth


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
    if timeline.text_min > TEXT_MIN:
        return sorted(out, key=lambda e: _dock_depth(e[0], t, byid))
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
        # A longer journey toward a later cue may start inside this sentence's
        # rest. Its arrival belongs to that later sentence, not this still.
        a, leave=a.leave if on(a.leave - EXIT) else math.inf,
        moves=tuple(m for m in a.moves if on(m.t0) and m.t1 <= b + EPS),
        poses=tuple(p for p in a.poses if on(p[0])) or a.poses[:1],
        values=tuple((s, never(e), v) for s, e, v in a.values if on(s)),
        points=tuple((s, math.inf if e > b else e, p, v) for s, e, p, v in a.points if on(s)),
        value_ends=tuple((s, math.inf if e > b else e) for s, e in a.value_ends if on(s)),
        light=tuple(x for x in a.light if x[0] <= b and on(x[0] - FOCUS)),
        marks=tuple(x if len(x) == 2 else (x[0], x[1], math.inf if x[2] > b else x[2]) for x in a.marks if on(x[0])),
        typed=tuple(tuple(x if x < f else 10 ** 9 for x in r) for r in a.typed),
        fills=tuple(x for x in a.fills if on(x[0])), away=tuple((s, never(u)) for s, u in a.away if on(s)))
        for a in tl.tracks if on(a.enter))
    return dataclasses.replace(tl, tracks=tracks, camera=tuple(c for c in tl.camera if on(c[0])))


def _key_text(svg: str, prefix: str) -> str:
    indices = itertools.count()
    return re.sub(r"<text\b", lambda _: f'<text data-text-key="{prefix}/{next(indices)}"', svg)


def _frame_base(timeline: Timeline, drawings: dict[str, cast.Drawing], i: int, *,
                matching: bool = True, keyed: bool = False) -> str:
    """Frame i as an SVG document of WIDTH x HEIGHT: the stage through the camera, or through its two
    views, one above the other, each drawing only what it shows."""
    t, look = i / FPS, timeline.look
    if matching:
        from . import continuity
        active = [(a.id, s) for a in timeline.tracks for s in
                  [*(s for s, _, _ in a.values if any(p < s for p, _, _ in a.values)),
                   *(s for s, _, part, v in a.points if v and any(p < s and q == part and old for p, _, q, old in a.points)),
                   *(s for s, part, _ in a.fills if any(p < s and q == part for p, q, _ in a.fills))]
                  if s <= t < s + FADE]
        if active:
            canvas = _frame_base(timeline, drawings, i, matching=False, keyed=keyed)
            for who, start in sorted(set(active)):
                before = tuple(dataclasses.replace(a,
                    values=tuple(v for v in a.values if v[0] != start),
                    points=tuple((s, e, p, v if s != start else "") for s, e, p, v in a.points),
                    fills=tuple(v for v in a.fills if v[0] != start)) if a.id == who else a for a in timeline.tracks)
                after = tuple(dataclasses.replace(a,
                    values=tuple((s - FADE if s == start else s, e, v) for s, e, v in a.values),
                    points=tuple((s - FADE if s == start else s, e, p, v) for s, e, p, v in a.points),
                    fills=tuple((s - TYPE_FIELD if s == start else s, p, v) for s, p, v in a.fills)) if a.id == who else a for a in timeline.tracks)
                old = _frame_base(dataclasses.replace(timeline, tracks=before), drawings, i, matching=False, keyed=keyed)
                new = _frame_base(dataclasses.replace(timeline, tracks=after), drawings, i, matching=False, keyed=keyed)
                canvas = continuity.rewrite(old, new, (t - start) / FADE, canvas)
            return canvas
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
        value_font = _value_font(timeline.text_min)
        number_font = _number_font(timeline.text_min)
        is_hold = any(hs - EPS <= t <= he + EPS for hs, he in timeline.hold_spans)
        for a, box, op in here:  # taken: where parts' words already are, so others step round them
            first = len(top)
            svg = (_code(a, t, i, box, op, look.colours, look, text_min=timeline.text_min) if a.kind == "code" else
                   _member(a, t, box, op, drawings[a.member], look, boxes, top, sight, taken,
                           value_font=value_font, number_font=number_font, text_min=timeline.text_min,
                           is_hold=is_hold))
            if keyed:
                # The seam needs stable identities even when a sibling enters earlier in paint order.
                prefix = f"@stage/{j}/{escape(a.id)}"
                svg = _key_text(svg, prefix)
                for k in range(first, len(top)):
                    top[k] = _key_text(top[k], f"{prefix}/pill/{k - first}")
            body.append(svg)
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


_CLOSED_SHAPE = re.compile(r"<(rect|ellipse|polygon|path)\b([^>]*?)/>")


def _knockout_svg(svg: str, paper: str) -> str:
    """Make every closed shape in a paper-coloured silhouette opaque in `paper` so a host's
    outline underneath never bleeds through a resting guest (even when dimmed or unfilled)."""
    def _fill_closed(m: re.Match[str]) -> str:
        tag, attrs = m.group(1), m.group(2)
        if 'stroke-opacity="' in attrs:
            return m.group(0)
        if tag == "path":
            dm = re.search(r'\bd="([^"]*)"', attrs)
            if dm is None or not re.search(r"[Zz]", dm.group(1)):
                return m.group(0)
        if 'fill="none"' in attrs:
            attrs = attrs.replace('fill="none"', f'fill="{paper}"', 1)
        elif 'fill="' not in attrs:
            attrs = f'{attrs} fill="{paper}"'
        if 'stroke="none"' in attrs:
            attrs = attrs.replace('stroke="none"', f'stroke="{paper}"', 1)
        return f"<{tag}{attrs}/>"
    return _CLOSED_SHAPE.sub(_fill_closed, svg.replace('stroke="none"', f'stroke="{paper}"'))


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
    *,
    value_font: int = VALUE_FONT,
    number_font: int = NUMBER_FONT,
    text_min: int = TEXT_MIN,
    is_hold: bool = False,
) -> str:
    """A drawing placed in its box at the film's one line width, with what it points at, its numbered
    parts, its words in its label, its parts' words inside their boxes or beside them, and a value under a member with no label."""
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
    words, taken = _label_words(a, t, d, text_min=text_min) if d.label else None, [] if taken is None else taken
    numbered = _numbered_parts(d)
    numbered_set = frozenset(numbered)
    shown = presence(a, t)
    strong = "strong" in look.ways
    val_end_map = dict(a.value_ends) if strong else {}
    mem_g = rest / shown if shown > 0 else 1.0

    def _part_active(part_name: str) -> float:
        if is_hold:
            return 1.0
        best = 0.0
        for s_p, e_p, p_p, _ in a.points:
            if p_p != part_name:
                continue
            eff_e = e_p if e_p > 0 else val_end_map.get(s_p, math.inf)
            if s_p - FADE < t < eff_e + FADE:
                best = max(best, _window(t, s_p, eff_e))
        return best

    placements = _part_value_placements(a, t, d, box, text_min, sh)
    part_texts: dict[str, tuple[float, float, float, float, str, float, str]] = {
        pl.part: (
            pl.box.box[0],
            pl.box.box[1],
            pl.box.box[2],
            pl.box.box[3],
            pl.text,
            pl.u * (_strong_val_scale(_part_active(pl.part), mem_g, look) if strong else 1.0),
            pl.box.fill,
        )
        for pl in placements
        if pl.inside and pl.box is not None
    }
    hide_shapes: dict[str, frozenset[int]] = {
        pl.part: frozenset({pl.box.shape_idx})
        for pl in placements
        if not pl.inside and not pl.unfit and pl.box is not None and pl.part not in numbered_set
    }
    box_ov_lists: dict[str, dict[int, Box]] = {}
    for pl in placements:
        if pl.inside and pl.grown and pl.box is not None:
            box_ov_lists.setdefault(pl.part, {})[pl.box.shape_idx] = pl.box.box
            for ov_part, ov_idx, ov_box in pl.extra_overrides:
                box_ov_lists.setdefault(ov_part, {})[ov_idx] = ov_box
    box_overrides: dict[str, tuple[tuple[int, Box], ...]] = {
        pid: tuple(idx_map.items())
        for pid, idx_map in box_ov_lists.items()
    }
    def _draw_svg(
        drw: cast.Drawing,
        lk: cast.Look,
        w_arg: tuple[str, str, float] | tuple[str, str, float, float, float] | None = None,
        pt_arg: dict[str, tuple[float, float, float, float, str, float, str]] | None = None,
        hs_arg: dict[str, frozenset[int]] | None = None,
        bo_arg: dict[str, tuple[tuple[int, Box], ...]] | None = None,
    ) -> str:
        if bo_arg is not None and len(bo_arg) > 0:
            return cast.svg(drw, sh, lk, w_arg, pt_arg, hs_arg, bo_arg)
        if (pt_arg is not None and len(pt_arg) > 0) or (hs_arg is not None and len(hs_arg) > 0):
            return cast.svg(drw, sh, lk, w_arg, pt_arg, hs_arg)
        if w_arg is not None:
            return cast.svg(drw, sh, lk, w_arg)
        return cast.svg(drw, sh, lk)

    cut = ""
    held = lambda svg, o: _held(svg, o / shown if shown > 0 else 1.0, look)
    base_words: tuple[str, str, float] | tuple[str, str, float, float, float] | None = (
        words if words and words[0] else None
    )
    if base_words is not None and strong and not is_hold and d.label is not None:
        if a.name is not None and bool(base_words[1]):
            act_lbl = _label_value_active(a, t, d, val_end_map, text_min=text_min)
            scale_lbl = _strong_val_scale(act_lbl, mem_g, look)
            if scale_lbl < 0.999:
                base_words = (base_words[0], base_words[1], base_words[2], 1.0, scale_lbl)
    out: list[str] = []
    is_docked = bool(docked(a, t)) or _docked_to(a, t) is not None
    if text_min > TEXT_MIN and is_docked:
        ground = dataclasses.replace(
            look,
            fill="solid",
            shadow=0.0,
            stroke=CUT / k if look.fill == "flat" else look.stroke,
            colours={c: look.colours["paper"] for c in look.colours},
        )
        ko = _knockout_svg(_draw_svg(d, ground, hs_arg=hide_shapes or None, bo_arg=box_overrides or None), look.colours["paper"])
        if shown > 0.0:
            out.append(f'<g opacity="{shown:.3f}" transform="{at}">{ko}</g>')
    elif look.fill == "flat" and docked(a, t):  # flat shapes on flat shapes merge: a gap of ground cuts it out
        ground = dataclasses.replace(look, stroke=CUT / k, colours={c: look.colours["paper"] for c in look.colours})
        cut = _draw_svg(d, ground, hs_arg=hide_shapes or None, bo_arg=box_overrides or None).replace('stroke="none"', f'stroke="{look.colours["paper"]}"')
    out.append(f'<g opacity="{rest:.3f}" transform="{at}">{held(cut + _draw_svg(d, look, base_words, part_texts or None, hide_shapes or None, box_overrides or None), rest)}</g>')
    col, under = look.colours, "underline" in look.ways
    if point:
        part, u = point
        family = {part} | {p for p in d.nesting if _under(d, p, part)}
        alone = dataclasses.replace(d, parts={p: f if p in family else "".join(
            f'<g data-part="{c}"/>' for c in cast.PLACE.findall(f)) for p, f in d.parts.items()})  # its shapes only
        x, y, w, h = _extent(d, part)
        lit_words = words if words and words[0] and d.label is not None and d.label[0] in family else None  # the words it covers come with it
        lit_part_texts = {p: v for p, v in part_texts.items() if p in family} or None
        lit_hide = {p: v for p, v in hide_shapes.items() if p in family} or None
        lit_overrides = {p: v for p, v in box_overrides.items() if p in family} or None
        if lit_overrides is not None:
            pb_lit = _part_box(d, part)
            if part in lit_overrides and family == {part} and pb_lit is not None and pb_lit.is_sole:
                x, y, w, h = lit_overrides[part][0][1]
            else:
                for ovs in lit_overrides.values():
                    for _, ob in ovs:
                        x, y, w, h = _union((x, y, w, h), ob)
        # with the ways the part is drawn whole from the first frame of its pointing, so its words never dip
        # with the rest of the member going quiet under them; without, it eases in as it always did
        ring = (f'<rect x="{box[0] + (x - d.box[0]) * k - 2 * RING:.1f}" y="{box[1] + (y - d.box[1]) * k - 2 * RING:.1f}" '
                f'width="{w * k + 4 * RING:.1f}" height="{h * k + 4 * RING:.1f}" rx="{2.5 * RING}" fill="none" '
                f'stroke="{col["accent"]}" stroke-width="{RING}"/>')
        if not (under and lit_words):  # not the label's words: the stage's own close ring, as without the ways (a
            # value said of the part is underlined on its pill, below, as well)
            if op * u > 0:
                out.append(f'<g opacity="{op * u:.3f}"><g transform="{at}">{_draw_svg(alone, look, lit_words, lit_part_texts, lit_hide, lit_overrides)}</g>{ring}</g>')
        else:  # text: the part whole from the first frame of its pointing, so its words never dip, and underlined
            out.append(f'<g opacity="{op:.3f}" transform="{at}">{_draw_svg(alone, look, lit_words, lit_part_texts, lit_hide, lit_overrides)}</g>')
            if op * u > 0:
                out.append(f'<g opacity="{op * u:.3f}">{_label_line(a, t, d, box, k, look, f"{a.id}.{part}", text_min=text_min)}</g>')
    label_sboxes = _actor_label_screen_boxes(a, t, d, box, k, sh, text_min=text_min) if text_min > TEXT_MIN else []
    outside_mem = [pl for pl in placements if not pl.inside and not pl.unfit]
    pill_map_mem = _part_pill_boxes(
        d, [(pl.part, pl.text) for pl in outside_mem], k, taken, box=box,
        label_screen_boxes=label_sboxes, value_font=value_font,
        number_font=number_font, text_min=text_min,
    )
    for pl in outside_mem:  # over everything, so what comes to rest never covers them
        part, text, u = pl.part, pl.text, pl.u
        x, y, w, h = pill_map_mem[part]
        taken.append((box[0] + (x - d.box[0]) * k, box[1] + (y - d.box[1]) * k, w * k, h * k))
        cx, cy = box[0] + (x + w / 2 - d.box[0]) * k, box[1] + (y - d.box[1]) * k
        pu = max((_window(t, s, e) for s, e, p, _ in a.points if p == part and s - FADE < t < e + FADE), default=0.0)
        o = rest if strong and point and pu <= 0 else op  # words of a part not pointed at: held back
        pill = held(_pill(cx, cy, text, o * u, col, value_font=value_font), o) if o * u > 0 else ""
        if pill and strong and not is_hold:
            scale_p = _strong_val_scale(_part_active(part), o / shown if shown > 0 else 1.0, look)
            if scale_p < 0.999:
                pill = HELD.sub(lambda m: f'<g opacity="{scale_p:.3f}">{m[0]}</g>', pill)
        if under and pu > 0:  # the value said of a part pointed at: underlined
            tw = len(text) * MONO * value_font
            pill += _underline(cx - tw / 2, cy + value_font * 1.25, tw, LINE_MIN * 2, _seen_accent(look), op * pu,
                               _drawn(a.points, part, t), f"{a.id}.{part}")
        if pill:
            (out if top is None else top).append(pill)
    for p in _shown_numbered_parts(d, k, text_min):  # "bucket three" can be seen to be bucket three
        x, y, w, h = _extent(d, p)
        lit = point is not None and (point[0] == p or bool(look.ways) and any(  # with the ways: every part pointed at
            q == p and s - FADE < t < e + FADE for s, e, q, _ in a.points))
        o = rest if "strong" in look.ways and point and not lit else op  # under strong, held back with the other parts
        num_m = re.search(r"\d+$", p)
        assert num_m is not None
        out.append(held(f'<text x="{box[0] + (x - d.box[0] + w / 2) * k:.1f}" y="{box[1] + (d.box[3] - cast.PAD) * k + number_font:.1f}" '
                   f'font-family="Geist" font-weight="500" font-size="{number_font}" text-anchor="middle" '
                   f'fill="{col["accent"] if lit else col["ink"]}" opacity="{o:.3f}">{num_m[0]}</text>', o))
    for s, e, text in () if d.label else a.values:  # it rides under the member wherever it goes
        if s - FADE < t < e + FADE:
            w = op * _window(t, s, e)
            if w > 0:
                pill_v = _pill(box[0] + box[2] / 2, box[1] + box[3] + 14, text, w, col, value_font=value_font)
                if strong:
                    pill_v = held(pill_v, op)
                    if not is_hold:
                        sent_e = val_end_map.get(s, e)
                        act_v = _window(t, s, sent_e) if s - FADE < t < sent_e + FADE else 0.0
                        scale_v = _strong_val_scale(act_v, op / shown if shown > 0 else 1.0, look)
                        if scale_v < 0.999:
                            pill_v = HELD.sub(lambda m: f'<g opacity="{scale_v:.3f}">{m[0]}</g>', pill_v)
                out.append(pill_v)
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


def _strong_val_scale(act: float, member_g: float, look: cast.Look) -> float:
    """Extra text-opacity multiplier for a value written by an earlier sentence under `strong`, without
    double-dimming a member already held back by `member_g`."""
    if "strong" not in look.ways or act >= 0.999:
        return 1.0
    b_mem = min(1.0, max(0.0, (1.0 - member_g) / (1.0 - _pointed(look))))
    eff_mem = 1.0 - b_mem * (1.0 - STRONG_TEXT)
    desired = STRONG_TEXT + (1.0 - STRONG_TEXT) * max(0.0, act)
    return min(1.0, desired / max(eff_mem, 1e-6))


def _label_value_active(
    a: Actor,
    t: float,
    d: cast.Drawing,
    val_end_map: dict[float, float],
    *,
    text_min: int = TEXT_MIN,
) -> float:
    """Active factor (0..1) of the latest value shown on `a`'s label at time `t`."""
    s, v, end_s = 0.0, "", -math.inf
    name = a.name if a.name is not None else ""
    entries = sorted(
        [(sv, val_end_map.get(sv, ev), vv) for sv, ev, vv in a.values]
        + [
            (sp, ep if ep > 0 else val_end_map.get(sp, math.inf), vp)
            for sp, ep, pp, vp in a.points
            if vp and _in_label_value(d, pp, text_min)
        ],
        key=lambda item: (item[0], item[2]),
    )
    for s1, e1, v1 in entries:
        if s1 <= t + EPS and not (name != "" and story.redundant_value(v1, name)) and not set(v1.split()) <= set(v.split()):
            s, end_s, v = s1, e1, v1
    act = _window(t, s, end_s) if v and s - FADE < t < end_s + FADE else 0.0
    for sp, ep, pp, _ in a.points:
        if _in_label_value(d, pp, text_min) and ep > 0 and sp - FADE < t < ep + FADE:
            act = max(act, _window(t, sp, ep))
    return act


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


def _label_line(
    a: Actor,
    t: float,
    d: cast.Drawing,
    box: Box,
    k: float,
    look: cast.Look,
    mark: str,
    *,
    text_min: int = TEXT_MIN,
) -> str:
    """The underline under a member's label words, when its pointed part holds the label: under the words the
    sentence said of it where the label shows them ("owl" of "owl 7"), else under all of them, as set."""
    assert d.label is not None
    label = d.label
    name, value, _ = _label_words(a, t, d, text_min=text_min)
    _, lx, ly, lw, lh = label
    f = _label_font(label, name, value)
    shown = f"{name} {value}".strip()
    part, said = next(((p, v) for s, _, p, v in reversed(a.points) if _in_label_value(d, p, text_min) and s <= t + EPS), (label[0], ""))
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
            # Only initial entry types. Replacements use the matching-glyph frame
            # transition, then remain whole rather than resuming partial typing.
            values[part] = (text, 1.0 if part in values else min(1.0, max(0.0, (t - s) / TYPE_FIELD)))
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
    elif "strong" in look.ways:  # light ground under `strong`: hold non-lit window words down to STRONG_TEXT, body at rest/op
        shown_s = presence(a, t)
        g_all = op / shown_s if shown_s > 0 else 1.0
        if points and rest < 0.999:
            g_rest = g_all * rest
            window = screens.svg(sc, values, tuple(points), rest, hold_rest=lambda s_: _held(s_, g_rest, look))
        else:
            window = screens.svg(sc, values, tuple(points), rest)
            if g_all < 0.999:
                window = _held(window, g_all, look)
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


def _in_label_value(d: cast.Drawing, part: str, text_min: int = TEXT_MIN) -> bool:
    """Whether a value written to `part` belongs in `d.label` (in 48 px films, only `d.label[0]` itself)."""
    if d.label is None:
        return False
    if text_min > TEXT_MIN:
        return part == d.label[0]
    return part == d.label[0] or _under(d, d.label[0], part)


def _strip(name: str, value: str) -> str:
    """A value less the name it repeats: "ant 3" on the card called ant says 3."""
    if story.redundant_value(value, name):
        return ""
    return value[len(name) + 1:] if value.startswith(name + " ") else value


def _actor_name(inst: direction.InstanceName, plan: story.Plan) -> str | None:
    """An instance's own name (`id:name`), else its member's standing name from the plan's C line, else None."""
    if inst.name is not None:
        return inst.name
    member = plan.cast.get(inst.member)
    if member is None:
        return None
    return story.standing_name(member) or None


def _label_words(a: Actor, t: float, d: cast.Drawing, *, text_min: int = TEXT_MIN) -> tuple[str, str, float]:
    """What a labelled member's label says at t: (name, value, how far the value is in). An instance's
    name or a member's standing name (from quoted words in its C line) stays on it, with its latest value
    beside; a member without either shows its latest value. Words on a member stay as long as it does,
    until a later value replaces them."""
    s, v = 0.0, ""
    name = a.name if a.name is not None else ""
    for s1, v1 in sorted([(s, v) for s, _, v in a.values] + [(s, v) for s, _, p, v in a.points if v and _in_label_value(d, p, text_min)]):
        if s1 <= t + EPS and not (name != "" and story.redundant_value(v1, name)) and not set(v1.split()) <= set(v.split()):  # words it already shows are not news
            s, v = s1, v1
    return (name, _strip(name, v), ease((t - s) / FADE)) if name != "" else (v, "", 0.0)


def _part_words(a: Actor, t: float, d: cast.Drawing, *, text_min: int = TEXT_MIN) -> list[tuple[str, str, float]]:
    """The words a sentence put on a part, (part, words, how far in): there from that sentence on, while
    the member is, until a later value on the same part replaces them."""
    out = {}
    for s, _, p, v in a.points:
        if v and s - FADE < t and not _in_label_value(d, p, text_min):
            out[p] = (p, v, ease((t - s) / FADE))
    return list(out.values())


def _legible(
    d: cast.Drawing,
    inst: direction.InstanceName,
    changes: Sequence[tuple[int, direction.Direction]],
    standing: str = "",
    *,
    text_min: int = TEXT_MIN,
) -> float:
    """The least width in px at which a labelled member's words are set at text_min: 0 for one with none."""
    said: list[str] = []
    for _, c in changes:
        match c:
            case direction.Pose(who=who, value=value):
                if who == inst and value:
                    said.append(_thin(value))
            case direction.Light(who=who, part=part, value=value):
                if who == inst and value and _in_label_value(d, str(part), text_min):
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
    name = inst.name or standing
    if d.label is None or not (name or said):
        return 0.0
    label = d.label
    grown = min((math.prod(q.get(p, cast.Shift()).scale for p in [label[0]] + [p for p in d.nesting if _under(d, label[0], p)])
                 for q in d.poses.values()), default=1.0)  # a pose that shrinks the label shrinks its type
    shown = [(name, _strip(name, v)) for v in ["", *said]] if name else [(v, "") for v in said]
    return text_min / grown / min(_label_font(label, *w) for w in shown) * d.box[2]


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


def _pill(
    x: float,
    y: float,
    text: str,
    op: float,
    col: dict[str, str],
    above: bool = False,
    side: bool = False,
    *,
    value_font: int = VALUE_FONT,
) -> str:
    """A value on a knockout in the ground's own colour, no border: centred under (or over, or beside) a point."""
    w, h = len(text) * MONO * value_font + value_font, value_font * 1.5
    x, y = (x, y - h / 2) if side else (x - w / 2, y - h if above else y)
    return (f'<g opacity="{op:.3f}"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h / 2:.1f}" '
            f'fill="{col["paper"]}"/><text x="{x + w / 2:.1f}" y="{y + h * 0.68:.1f}" font-family="Geist Mono" '
            f'font-weight="500" font-size="{value_font}" fill="{col["ink"]}" text-anchor="middle">{escape(text)}</text></g>')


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


def _code(a: Actor, t: float, i: int, box: Box, op: float, col: dict[str, str], look: cast.Look | None = None,
          *, text_min: int = TEXT_MIN) -> str:
    """A quiet editor panel: line numbers, the typed part of each line, and the mark under a line.
    Keywords in the accent, strings and numbers in the second accent, comments muted: each in ink when
    its colour would not be seen on the panel. A film's ways: `strong` holds the other lines back while a line is
    marked. Legacy films without `underline` retain the panel-wide band."""
    ways = look.ways if look else ()
    rows = _code_rows(a.lines, a.code_cols)
    fs = box[3] / (len(rows) * CODE_LINE + 2 * CODE_PAD)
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
        n_r = bisect.bisect_right(a.typed[r], i) if a.typed else len(a.lines[r])
        text = a.lines[r][:n_r]
        r_rows = [(v_idx, row) for v_idx, row in enumerate(rows) if row.line == r]
        if look is not None and (text_min >= FLOOR or "underline" in ways) and text.strip():
            for v_idx, row in r_rows:
                seg = a.lines[r][row.start:min(n_r, row.end)]
                if seg.strip():
                    lead = row.indent + (len(seg) - len(seg.lstrip()))
                    out.append(_underline(x + pad + (CODE_GUTTER + lead) * MONO * fs, y + pad + (v_idx + 1) * lh - 0.12 * lh,
                                          len(seg.strip()) * MONO * fs, LINE_MIN * 2, _seen_accent(look), gone, ease((t - s) / UNDERLINE),
                                          f"{a.id}.{r + 1}"))
            continue
        if r_rows:
            v0, v1 = r_rows[0][0], r_rows[-1][0]
            out.append(f'<rect x="{x + 10:.1f}" y="{y + pad + v0 * lh:.1f}" width="{box[2] - 20:.1f}" height="{(v1 - v0 + 1) * lh:.1f}" '
                       f'rx="8" fill="{col["accent"]}" opacity="{MARK * marked[1]:.3f}"/>')
    line_tokens: dict[int, tuple[int, list[tuple[int, int, str]]]] = {}
    for r, frames_of in enumerate(a.typed):
        n = bisect.bisect_right(frames_of, i)
        if n:
            toks = [
                (m.start(), m.end(),
                 seen["muted"] if m[1] else seen["accent2"] if m[2] or m[3] else
                 seen["accent"] if m[4] in KEYWORDS else col["ink"])
                for m in TOKEN.finditer(a.lines[r][:n])
            ]
            line_tokens[r] = (n, toks)
    for v_idx, row in enumerate(rows):
        tok_entry = line_tokens.get(row.line)
        if tok_entry is None:
            continue
        n, toks = tok_entry
        seg_end = min(n, row.end)
        if not row.first and seg_end <= row.start:
            continue
        spans: list[str] = []
        if row.indent:
            spans.append(f'<tspan fill="{col["ink"]}">{" " * row.indent}</tspan>')
        for ts, te, c in toks:
            os_, oe = max(ts, row.start), min(te, seg_end)
            if os_ < oe:
                spans.append(f'<tspan fill="{c}">{escape(a.lines[row.line][os_:oe])}</tspan>')
        base = y + pad + v_idx * lh + lh * 0.7
        gutter = (
            f'<text x="{x + pad:.1f}" y="{base:.1f}" font-family="Geist Mono" font-size="{fs:.1f}" '
            f'fill="{seen["muted"]}">{row.line + 1}</text>'
            if row.first else ""
        )
        line = (f'{gutter}<text x="{x + pad + CODE_GUTTER * MONO * fs:.1f}" '
                f'y="{base:.1f}" font-family="Geist Mono" font-size="{fs:.1f}" xml:space="preserve">{"".join(spans)}</text>')
        if "strong" in ways and marked and marked[0] != row.line:  # the lines around the marked one, held back
            line = f'<g opacity="{1 - marked[1] * (1 - STRONG_TEXT):.3f}">{line}</g>'
        out.append(line)
    if "strong" in ways and look:  # a quiet panel: its words on down to STRONG_TEXT, the panel as without the way
        return _held("".join(out) + "</g>", op / max(presence(a, t), 1e-6), look)
    return "".join(out) + "</g>"


# The seam: figures and cards (pictures/figure.py) draw over the stage, and a chapter without either is the
# stage's alone. The only place the stage knows of them.
from . import figure as _figure
stage, frame, standing = _figure.seam(_stage_base, _frame_base, _standing_base)
