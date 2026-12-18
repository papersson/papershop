"""Stage constants, timing/easing primitives, and core timeline/actor data models."""
from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from ... import cast, direction, screens, story, words


FPS = 30
VALID_FPS: tuple[int, ...] = (30, 60)
FPS_FILE = "fps.txt"

def read_fps(root: Path) -> int:
    """The film folder's frame rate read from `fps.txt`, or FPS (30) when absent."""
    path = root / FPS_FILE
    if not path.is_file():
        return FPS
    raw = path.read_text(encoding="utf-8").strip()
    try:
        val = int(raw)
    except ValueError:
        raise ValueError(f"{path}: expected 30 or 60 fps, got {raw!r}") from None
    if val not in VALID_FPS:
        raise ValueError(f"{path}: fps {val} is not supported (expected one of {VALID_FPS})")
    return val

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
    fps: int = dataclasses.field(default=FPS, repr=False, compare=False)
    enters: tuple[float, ...] = dataclasses.field(default=(), repr=False, compare=False)  # curated CC0 Enter key moments
    clicks: tuple[float, ...] = dataclasses.field(default=(), repr=False, compare=False)  # curated CC0 mechanical click moments
    contacts: tuple[tuple[str, float], ...] = dataclasses.field(default=(), repr=False, compare=False)  # damped studio CC0 contacts (slide/lock/stamp/sever/sweep)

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

def _cubic_bezier(x1: float, y1: float, x2: float, y2: float) -> Callable[[float], float]:
    """Exact cubic-bezier(x1, y1, x2, y2) evaluator solved via Newton-Raphson (zero overshoot when y1,y2 in [0,1])."""
    ax = 3.0 * x1 - 3.0 * x2 + 1.0
    bx = 3.0 * x2 - 6.0 * x1
    cx = 3.0 * x1
    ay = 3.0 * y1 - 3.0 * y2 + 1.0
    by = 3.0 * y2 - 6.0 * y1
    cy = 3.0 * y1

    def eval_curve(u: float) -> float:
        if u <= EPS:
            return 0.0
        if u >= 1.0 - EPS:
            return 1.0
        s = u
        for _ in range(6):
            xs = ((ax * s + bx) * s + cx) * s - u
            dx = (3.0 * ax * s + 2.0 * bx) * s + cx
            if abs(dx) < 1e-6:
                break
            s = max(0.0, min(1.0, s - xs / dx))
        return ((ay * s + by) * s + cy) * s

    return eval_curve

# Motion grammar curves (TASTE 5.15: responsive ease-out-expo for enters/exits, smooth ease-in-out-cubic for moves/morphs).
ease_out_expo = _cubic_bezier(0.19, 1.0, 0.22, 1.0)
ease_in_out_cubic = _cubic_bezier(0.645, 0.045, 0.355, 1.0)
ease_drawer = _cubic_bezier(0.25, 1.0, 0.5, 1.0)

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
    from .. import frames  # frames imports this module; ALIGN is its business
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

def _stopped(tl: Timeline, stop: float, b: float, i: int) -> Timeline:
    """The timeline as if the film stopped at `stop`: nothing that would start then or later starts, nothing
    that would end then or later ends, no light reached after `b` changes, and the rings of the sentence that
    ends at `b` stay lit. Typing that runs past `stop` is the sentence's own, finished by frame `i`."""
    on = lambda t: t < stop - 1e-6
    never = lambda t: t if on(t) else math.inf
    i_30 = math.floor(i * FPS / tl.fps + EPS) if tl.fps != FPS else i
    f = max(math.ceil(stop * FPS - 1e-6), i_30 + 1) if stop < math.inf else math.inf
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
