"""The cast: each member's drawing, compiled from the notation a drawer writes (prompts/drawing.md).

A member is one drawing made of named parts with pivots. A pose is those parts moved, turned,
scaled, faded or recoloured, so easing between poses is arithmetic on a few numbers a part.
What drawers were asked and did not always do (~/drafts/studio-rewrite/spikes/cast.md) is enforced
here: colour tokens only, no text or styles, poses inside the canvas, backgrounds behind, and a pose
that hardly changes anything sent back. The look, set by code, is what makes two films differ.
"""
from __future__ import annotations

import hashlib
import math
import random
import re
from collections.abc import Callable
from dataclasses import astuple, dataclass, field, replace
from functools import lru_cache
from typing import NotRequired, TypedDict

import numpy as np

from . import screens, story


@dataclass(frozen=True)
class Look:
    """What a film's pictures share: set once from the plan's look line, never by a drawer."""
    colours: dict[str, str]  # ink, paper, accent, accent2, muted -> hex
    stroke: float  # the one line width, in drawing units
    seed: int  # steers the hand of the line; the same plan gives the same look
    fill: str = "solid"  # the hand: "solid" masses outlined in ink, "flat" cut paper, "line" tinted linework
    corner: float = 1.0  # how round a rectangle's corners are, times what the drawer wrote
    wobble: float = 0.0  # how uneven the line is: 0 ruled, 1 by hand (from 0.6 a sketcher's second pass)
    shadow: float = 0.0  # a printed offset plate under each mass, in drawing units; 0 for none
    tint: float = 0.22  # in the "line" hand, how much of its colour a mass keeps as fill
    manner: str = ""  # how the drawer is told to draw in this look (MANNERS); "" for the plain rules
    quiet: float = 0.38  # opacity of a member the sentence is not about; thin dark line on light paper needs more
    ways: tuple[str, ...] = field(default=(), repr=False)  # the plan's E line (story.WAYS): how this film leads the eye
    # beyond the stage's own; out of the repr, so a film without one is what it was, timeline and caches alike


@dataclass(frozen=True)
class Shift:
    """How one part differs from the base drawing in a pose."""
    x: float = 0.0
    y: float = 0.0
    turn: float = 0.0  # degrees, about the part's pivot
    scale: float = 1.0
    opacity: float = 1.0
    fill: str | None = None  # a colour token


@dataclass(frozen=True)
class Drawing:
    member: str
    box: tuple[float, float, float, float]  # x, y, width, height of everything, over all poses
    parts: dict[str, str]  # part id -> its shapes as an SVG fragment in tokens, back to front; "" is the root
    pivots: dict[str, tuple[float, float]]  # part id -> the point it turns about, and where arrivals land
    nesting: dict[str, str]  # part id -> the part that holds it ("" for the root)
    poses: dict[str, dict[str, Shift]]  # pose -> part -> shift; a part absent is Shift()
    label: tuple[str, float, float, float, float] | None = None  # part, x, y, w, h: where its name is set in type
    screen: object = None  # a screens.Screen when code typesets this member instead of a drawer drawing it
    manner: str = ""  # the manner it was drawn in (its first line, `# drawn for: paper`); "" for one made before


DRAWN = ("ink", "paper", "accent", "accent2", "muted", "warn")  # the colours a drawer writes
SURFACE_TOKENS = (
    "surface", "surface2", "surface3", "ring",
    "positive", "caution",
    "accent_fill", "positive_fill", "caution_fill", "warn_fill",
)  # flat stepped surfaces, 1px hairline ring, calm semantic marks & solid low-L tints
TOKENS = DRAWN + SURFACE_TOKENS + ("red", "orange", "yellow", "green", "blue", "violet")  # and a figure's (HUE_NAMES), the table it reads
THIN = 0.8  # a thin line's share of the film's line: still a distinct weight, and never under the stage's least line
QUIET_INK = 4.5  # a quiet member's ink keeps this contrast with the paper (WCAG AA for text): its words still read.
                 # A film whose E line says `strong` gives this up on its own choice: what is held back goes further
                 # (stage.STRONG_TEXT, STRONG_FILL), still there to be seen, no longer meant to be read
CANVAS = {"small": (200, 200), "medium": (200, 200), "wide": (320, 160)}  # wide: a row of slots, 2:1
EDGE = 4  # a pose's geometry keeps this far inside its canvas
PAD = 9  # a look's reach past the geometry: half its thickest line (6 x 1.6 x 1.3 / 2), jitter at 3 x 0.8; a shadow's 4 is inside it
BIG = 2000  # ten canvases: a number further out is a mistake, and refusing it keeps every allocation small
COPIES, DENSE, PARTS = 72, 200_000, 60  # copies in a line; sample points, parts in a drawing (busiest spike: 32k, 21)
CELL = 2  # change is counted on 2-unit cells: 100x100 on a square canvas, as the spike's posediff
WEAK = 0.015  # spike: 19% of pose changes altered under 1.5% of the canvas, unseen at thumbnail size
BEHIND = re.compile(r"glow|halo|highlight|shadow|backdrop|background|^bg|aura|shine|underlay")
DROP = {"text", "tspan", "style", "filter", "gradient", "font", "image", "use"}  # forbidden: dropped, not refused
PLACE = re.compile(r'<g data-part="([^"]*)"/>')  # where a nested part sits in its holder's fragment
NUM = re.compile(r"-?\d*\.?\d+(?:e[-+]?\d+)?")
PATH = re.compile(r"[A-Za-z]|" + NUM.pattern)  # path data is commands and numbers, and nothing else
ARITY = {"M": 2, "L": 2, "T": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "A": 7, "Z": 0}
STYLE = re.compile(r"\w+=\S+|thin|thick|dash")


def _f(v: float) -> str:
    v = round(float(v), 2)
    return str(int(v)) if v == int(v) else str(v)


def _num(v: str, n: int) -> float:
    """The one way a drawing's number is read: finite and within BIG, or its line is sent back."""
    if not abs(x := float(v) if NUM.fullmatch(v) else math.nan) <= BIG:
        raise story.Refusal(n, f"{v!r} is not a number between -{BIG} and {BIG}", "malformed_number")
    return x


# The notation -------------------------------------------------------------------------------------

type _Polyline = tuple[np.ndarray, bool]
type _SampleData = tuple[str, str | None, np.ndarray, np.ndarray]


@dataclass(frozen=True)
class _PartEntry:
    pid: str


@dataclass(frozen=True)
class _ShapeEntry:
    svg: str
    sample: _SampleData
    mat: np.ndarray


type _DrawItem = _PartEntry | _ShapeEntry


class _RawShift(TypedDict, total=False):
    x: float
    y: float
    r: float
    s: float
    o: float
    fill: str


class DirectionSpec(TypedDict, total=False):
    colours: dict[str, str]
    stroke: float
    fill: str
    corner: float
    manner: str
    quiet: float


class DirectionPreset(TypedDict):
    colours: dict[str, str]
    stroke: float
    fill: str
    corner: float
    manner: str
    quiet: NotRequired[float]


class VarySpec(TypedDict):
    ground: tuple[float, float]
    chroma: tuple[float, float] | None
    light: tuple[float, float]
    accents: tuple[int, ...]


def _arc(p0: np.ndarray, rx: float, ry: float, phi: float, large: float, sweep: float, p1: np.ndarray) -> np.ndarray:
    """Points along an SVG arc, found from its centre (SVG 1.1, appendix F.6.5)."""
    c, s = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    x, y = np.array([[c, s], [-s, c]]) @ ((p0 - p1) / 2)
    if not rx or not ry or not (x or y):
        return p1[None]
    rx, ry = abs(rx) * max(1.0, math.hypot(x / rx, y / ry)), abs(ry) * max(1.0, math.hypot(x / rx, y / ry))
    k = math.sqrt(max(0.0, ((rx * ry) ** 2 - (rx * y) ** 2 - (ry * x) ** 2) / ((rx * y) ** 2 + (ry * x) ** 2)))
    cx, cy = (-k if bool(large) == bool(sweep) else k) * np.array([rx * y / ry, -ry * x / rx])
    t0, t1 = math.atan2((y - cy) / ry, (x - cx) / rx), math.atan2((-y - cy) / ry, (-x - cx) / rx)
    t = t0 + ((t1 - t0) % (2 * math.pi) if sweep else -((t0 - t1) % (2 * math.pi))) * np.linspace(0, 1, 25)[1:]
    return np.c_[cx + rx * np.cos(t), cy + ry * np.sin(t)] @ np.array([[c, s], [-s, c]]) + (p0 + p1) / 2


def _path(d: str, n: int) -> tuple[str, list[_Polyline]] | None:
    """Path data read and written again, with polylines along the curves and arcs it draws; None if it is not path data."""
    toks = PATH.findall(d)
    if PATH.sub("", d).strip(" ,") or not toks or toks[0] not in "Mm":
        return None
    out: list[str] = []
    lines: list[_Polyline] = []
    pts: list[np.ndarray] = []
    cur, start, ctrl, prev = np.zeros(2), np.zeros(2), np.zeros(2), ""
    bezier = lambda c, t=np.linspace(0, 1, 13)[1:, None]: sum(  # Bernstein form, 12 points past the start
        math.comb(len(c) - 1, i) * (1 - t) ** (len(c) - 1 - i) * t ** i * q for i, q in enumerate(c))
    for i, j in zip(heads := [i for i, t in enumerate(toks) if t.isalpha()], heads[1:] + [len(toks)]):
        cmd, a = toks[i], [_num(v, n) for v in toks[i + 1:j]]
        up, k = cmd.upper(), ARITY.get(cmd.upper(), -1)
        if k < 0 or (len(a) % k or not a if k else a):
            return None
        out.append(cmd + " ".join(map(_f, a)))
        if up == "Z":
            lines, pts, cur, prev = lines + [(np.vstack(pts), True)], [start[None]], start, up
        for g in range(0, len(a), k or 1):
            v, o, axis = np.array(a[g:g + k]), (cur if cmd.islower() else np.zeros(2)), "HV".find(up)
            q = (o + (v[5:] if up == "A" else v).reshape(-1, 2) if axis < 0 else  # H and V keep the other axis
                 np.where(np.arange(2) == axis, v[0] + o, cur)[None])
            p = q[-1]
            if up == "M" and g == 0:
                lines, pts, start = lines + ([(np.vstack(pts), False)] if len(pts) > 1 else []), [p[None]], p
            elif up in "CS":
                c1 = q[0] if up == "C" else 2 * cur - ctrl if prev in "CS" else cur
                pts, ctrl = pts + [bezier([cur, c1, q[-2], p])], q[-2]
            elif up in "QT":
                c1 = q[0] if up == "Q" else 2 * cur - ctrl if prev in "QT" else cur
                pts, ctrl = pts + [bezier([cur, c1, p])], c1
            else:
                pts += [_arc(cur, *v[:5], p) if up == "A" else p[None]]
            cur, prev = p, up
    lines += [(np.vstack(pts), False)] if len(pts) > 1 else []
    return (" ".join(out), lines) if lines else None


def _catmull(p: np.ndarray, closed: bool) -> str:
    n, d = len(p), f"M{_f(p[0][0])} {_f(p[0][1])}"
    at = (lambda i: p[i % n]) if closed else (lambda i: p[max(0, min(n - 1, i))])
    for i in range(n if closed else n - 1):
        a, b, c, e = at(i - 1), at(i), at(i + 1), at(i + 2)
        d += " C" + " ".join(map(_f, (b[0] + (c[0] - a[0]) / 6, b[1] + (c[1] - a[1]) / 6,
                                      c[0] - (e[0] - b[0]) / 6, c[1] - (e[1] - b[1]) / 6, c[0], c[1])))
    return d + (" Z" if closed else "")


def _shape(kind: str, args: str, n: int) -> tuple[str, list[_Polyline]] | None:
    """Notation line n to (its element, polylines), or None when it does not parse."""
    words = args.split()
    nums = [_num(w, n) for w in words if NUM.fullmatch(w)]
    if len(nums) < {"rect": 4, "circle": 3, "ellipse": 4, "arc": 5}.get(kind, 0):
        return None
    lines: list[_Polyline]
    if kind == "rect":
        x, y, w, h = nums[:4]
        r = next((min(_num(v[1:], n), w / 2, h / 2) for v in words if re.fullmatch("r" + NUM.pattern, v)), 0)
        el = f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}"' + (f' rx="{_f(r)}"' if r else "")
        lines = [(np.array([(x, y), (x + w, y), (x + w, y + h), (x, y + h)]), True)]
    elif kind in ("circle", "ellipse"):
        cx, cy, rx = nums[:3]
        ry, a = (nums[3] if kind == "ellipse" else rx), np.linspace(0, 2 * math.pi, 36, endpoint=False)
        el = f'<ellipse cx="{_f(cx)}" cy="{_f(cy)}" rx="{_f(rx)}" ry="{_f(ry)}"'
        lines = [(np.c_[cx + rx * np.cos(a), cy + ry * np.sin(a)], True)]
    elif kind in ("line", "pline", "poly", "curve", "blob"):
        p = np.array(nums[: len(nums) // 2 * 2]).reshape(-1, 2)
        if len(p) < 2 or (kind == "line" and len(p) != 2):
            return None
        closed = kind in ("poly", "blob")
        el = (f'<path d="{_catmull(p, closed)}"' if kind in ("curve", "blob") else
              f'<{"polygon" if closed else "polyline"} points="' + " ".join(f"{_f(a)},{_f(b)}" for a, b in p) + '"')
        if kind in ("curve", "blob"):
            parsed = _path(_catmull(p, closed), n)
            if parsed is None:
                return None
            lines = parsed[1]
        else:
            lines = [(p, closed)]
    elif kind == "path" and (got := _path(" ".join(w for w in words if not STYLE.fullmatch(w)), n)) is not None:
        el, lines = f'<path d="{got[0]}"', got[1]
    elif kind == "arc":
        cx, cy, r, a0, a1 = nums[:5]
        p = np.c_[cx + r * np.cos(a := np.radians(np.linspace(a0, a1, 24))), cy + r * np.sin(a)]
        el = (f'<path d="M{_f(p[0][0])} {_f(p[0][1])} A{_f(r)} {_f(r)} 0 {int(abs(a1 - a0) % 360 > 180)} '
              f'{int(a1 > a0)} {_f(p[-1][0])} {_f(p[-1][1])}"')
        lines = [(p, False)]
    else:
        return None
    for w in words:  # style: tokens only; anything else a drawer wrote is repaired or dropped
        k, _, v = w.partition("=")
        name = {"f": "fill", "fill": "fill", "s": "stroke", "stroke": "stroke"}.get(k)
        el += (f' {name}="{v if v in DRAWN or v == "none" else ("muted" if name == "fill" else "ink")}"' if name is not None else
               {"thin": ' class="thin"', "thick": ' class="thick"', "dash": ' stroke-dasharray="6 6"'}.get(w, ""))
    return el, lines


def _samples(el: str, lines: list[_Polyline]) -> _SampleData:
    """A shape as its fill's token, its stroke's, points inside it (its outline among them) and points
    along its line: what a pose shows and how far it reaches. Copies of a shape share them."""
    m_fill = re.search(r'fill="(\w+)"', el)
    m_stroke = re.search(r'stroke="(\w+)"', el)
    f = m_fill[1] if m_fill is not None else "none"
    s = m_stroke[1] if m_stroke is not None else None
    edge = np.vstack([a + (b - a) * np.linspace(0, 1, max(2, min(400, int(np.hypot(*(b - a)) / 1.5))))[:, None]
                      for p in (np.vstack([p, p[:1]]) if c else p for p, c in lines) for a, b in zip(p, p[1:])])
    if f != "none":
        every = np.vstack([p for p, _ in lines])
        step = max(CELL, (every.max(0) - every.min(0)).max() / 160)  # never more than 160x160 points for one shape
        gx, gy = np.meshgrid(*(np.arange(lo, hi, step) for lo, hi in zip(every.min(0), every.max(0))))
        g, inside = np.c_[gx.ravel(), gy.ravel()], np.zeros(gx.size, bool)
        for p, _ in lines:  # even-odd over every outline, an open one closed as SVG fills it
            for (x0, y0), (x1, y1) in zip(p, np.roll(p, -1, 0)):
                inside ^= ((y0 > g[:, 1]) != (y1 > g[:, 1])) & (g[:, 0] < x0 + (g[:, 1] - y0) * (x1 - x0) / ((y1 - y0) or 1e-9))
        filled = np.vstack([g[inside], edge])
    else:
        filled = edge[:0]
    return f, s, filled, edge


def _recolour(f: str, s: str | None, fill: str | None) -> tuple[str, str | None]:
    """A pose's colour on one shape: a mass takes it as its fill, a bare line as its stroke; paper stays."""
    return (f, s) if fill is None or fill == "" else (fill, s) if f not in ("none", "paper") else (f, fill if f == "none" and s != "paper" else s)


def _matrix(s: Shift, pivot: tuple[float, float]) -> np.ndarray:
    (px, py), a = pivot, math.radians(s.turn)
    c, n = math.cos(a) * s.scale, math.sin(a) * s.scale
    return np.array([[c, -n, s.x + px - c * px + n * py], [n, c, s.y + py - n * px - c * py], [0, 0, 1]])


def parse_drawing(text: str, member: story.Member) -> Drawing:
    """A drawer's answer for this member, with what code enforces applied, or a story.Refusal; one for a pose
    that changes too little carries the compiled drawing as `.drawing`, for when a second answer still does it."""
    W, H = CANVAS.get(member.size, CANVAS["medium"])
    items: dict[str, list[_DrawItem]] = {"": []}
    pivots: dict[str, tuple[float, float]] = {"": (W / 2, H / 2)}
    nesting: dict[str, str] = {}
    hidden: set[str] = set()
    raw: dict[str, dict[str, _RawShift]] = {}
    stack: list[str] = [""]
    dense = 0
    label: tuple[str, float, float, float, float] | None = None
    for n, line in enumerate(text.splitlines(), 1):
        head, _, args = (line := line.strip()).partition(" ")
        if not line or line.startswith(("```", "#", "<")) or line.endswith(":") or head in DROP:
            continue
        if head == "pose":
            segs = [s.split() for s in args.split("|")]
            change = raw.setdefault(segs[0][0] if segs[0] else "", {})
            for part, *kvs in [s for s in segs[1:] if s]:
                for k, _, v in (kv.partition("=") for kv in kvs):
                    if k in ("f", "s") and v in DRAWN:  # a recolour, by fill or by stroke
                        change.setdefault(part, {})["fill"] = v
                    elif k == "x" and NUM.fullmatch(v):
                        change.setdefault(part, {})["x"] = _num(v, n)
                    elif k == "y" and NUM.fullmatch(v):
                        change.setdefault(part, {})["y"] = _num(v, n)
                    elif k == "r" and NUM.fullmatch(v):
                        change.setdefault(part, {})["r"] = _num(v, n)
                    elif k == "s" and NUM.fullmatch(v):
                        change.setdefault(part, {})["s"] = _num(v, n)
                    elif k == "o" and NUM.fullmatch(v):
                        change.setdefault(part, {})["o"] = _num(v, n)
        elif head == "part":
            w = args.split()
            try:
                m_pid = re.fullmatch(r"[\w-]+", w[0])
                if m_pid is None:
                    raise ValueError("bad part id")
                pid, pivot = m_pid[0], (_num(w[w.index("pivot") + 1], n), _num(w[w.index("pivot") + 2], n))
            except (IndexError, ValueError, TypeError):
                raise story.Refusal(n, f"a part needs an id and a pivot: part ID pivot X Y; got {line!r}", "no_form")
            if len(items) > PARTS:
                raise story.Refusal(n, f"more than {PARTS} parts: draw fewer", "overfull")
            if pid not in items:  # a part opened again goes on where it was left
                items[stack[-1]].append(_PartEntry(pid))
                items[pid], pivots[pid], nesting[pid] = [], pivot, stack[-1]
            hidden |= {pid} if "hidden" in w else set()
            stack.append(pid)
        elif head == "end":
            stack = stack[:-1] or [""]
        elif head == "label":
            w = args.split()
            if len(w) != 4:
                raise story.Refusal(n, f"label X Y W H: four numbers, a clear area for the name; got {line!r}", "no_form")
            x, y, lw, lh = (_num(v, n) for v in w)  # the one way a drawing's number is read
            if label:
                raise story.Refusal(n, "a second label: a member's name is set in one place", "duplicate_declaration")
            if lw <= 0 or lh <= 0 or x < 0 or y < 0 or x + lw > W or y + lh > H:
                raise story.Refusal(n, f"{line!r}: the label must have a width and height and lie inside the canvas {W}x{H}", "outside_canvas")
            label = (stack[-1], x, y, lw, lh)
        else:
            copies = [np.eye(3)]
            while m := re.match(r"(rep|ring)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*(.*)", line):
                k, a, b = _num(m[2], n), _num(m[3], n), _num(m[4], n)
                if k != int(k) or not 1 <= k * len(copies) <= COPIES:
                    raise story.Refusal(n, f"{m[1]} N A B <command>: N whole, {COPIES} copies at most in all; got {line!r}", "copies_out_of_range")
                line, head, args = f"{m[5]} {m[6]}", m[5], m[6]
                copies = [c @ _matrix(Shift(x=i * a, y=i * b) if m[1] == "rep" else Shift(turn=360 * i / k), (a, b))
                          for c in copies for i in range(int(k))]
            shape = _shape(head, args, n)
            if shape is None and re.search(r"\d", line):  # prose among the commands has no numbers: skipped
                raise story.Refusal(n, f"cannot read {line!r}: see the drawing format", "no_form")
            if shape is not None:
                smp = _samples(*shape)
                dense += len(copies) * sum(map(len, smp[2:]))
                if dense > DENSE:
                    raise story.Refusal(n, "the drawing is too dense by here: draw fewer or smaller shapes", "overfull")
                for c in copies:
                    t = "" if (c == np.eye(3)).all() else ' transform="matrix(%s)"' % " ".join(
                        _f(v) for v in (c[0, 0], c[1, 0], c[0, 1], c[1, 1], c[0, 2], c[1, 2]))
                    items[stack[-1]].append(_ShapeEntry(f"{shape[0]}{t}/>", smp, c))
                    if stack[-1] == "" and not (((e := smp[3] @ c[:2, :2].T + c[:2, 2]) >= 0) & (e <= (W, H))).all():  # no pose moves the root
                        raise story.Refusal(n, f"{line!r} reaches outside the canvas {W}x{H}; keep it inside, or put it in a part", "outside_canvas")
    for what, have, how in (("parts", items, "part ID pivot X Y ... end"), ("poses", raw, "pose NAME | PART ...")):
        missing = [p for p in getattr(member, what) if p not in have]
        if missing:
            raise story.Refusal(0, f"{what} {', '.join(missing)} missing: write each as {how}", "missing_part" if what == "parts" else "missing_pose")
    if label is None and (standing := story.standing_name(member)):
        raise story.Refusal(
            0,
            f"member `{member.id}` quotes standing words {standing!r} in its C line, so its drawing needs a `label X Y W H` command inside the part that carries those words",
            "missing_part",
        )
    for pid in [p for p in items if p and BEHIND.search(p)]:  # backgrounds, highlights, glows: behind
        holder = items[nesting[pid]]
        holder.insert(0, holder.pop(holder.index(_PartEntry(pid))))
    # The accent marks where the story lands: a part lit in it by several poses keeps it only in the last;
    # the earlier ones keep their movement and lose the colour (drawers lit every stamp and every check
    # in the look pass, so nothing stood out when the match came).
    for part in {q for c in raw.values() for q, v in c.items() if v.get("fill") == "accent"}:
        hot = [p for p in member.poses if raw.get(p, {}).get(part, {}).get("fill") == "accent"]
        for name in hot[:-1]:
            del raw[name][part]["fill"]
    poses: dict[str, dict[str, Shift]] = {}
    grids: dict[str, np.ndarray] = {}
    for name in member.poses:
        given = {p: c for p, c in raw[name].items() if p in items}
        poses[name] = {p: Shift(c.get("x", 0.0), c.get("y", 0.0), c.get("r", 0.0), c.get("s", 1.0),
                                c.get("o", 0.0 if p in hidden else 1.0), c.get("fill")) for p, c in given.items()}
        poses[name].update({p: Shift(opacity=0.0) for p in hidden if p not in given})
        _clamp(poses[name], items, pivots, nesting, W, H)
        grids[name] = _grid(*_paint(items, pivots, poses[name], ""), W, H)
    # The box: every pose, faint or not, and the way between two that turn a part differently (a turn swings
    # wide; a move or a scale stays between its ends), with the look's reach around it.
    mix = lambda a, b, t: {p: Shift(*(u + (v - u) * t for u, v in zip(astuple(a.get(p, Shift()))[:5], astuple(b.get(p, Shift()))[:5]))) for p in {*a, *b}}
    turns = lambda a, b: any(a.get(p, Shift()).turn != b.get(p, Shift()).turn for p in {*a, *b})
    pts = np.vstack([_paint(items, pivots, mix(poses[a], poses[b], t), "", seen=1e-6)[0] for a in member.poses for b in member.poses
                     if a == b or a < b and turns(poses[a], poses[b]) for t in ((0,) if a == b else (0.25, 0.5, 0.75))])
    lo, hi = (pts.min(0), pts.max(0)) if len(pts) else (np.array([W / 2, H / 2]),) * 2
    lo_p = lo - PAD
    sz = np.maximum(hi - lo, 1) + 2 * PAD
    box: tuple[float, float, float, float] = (float(lo_p[0]), float(lo_p[1]), float(sz[0]), float(sz[1]))
    frags = {
        p: "".join(f'<g data-part="{i.pid}"/>' if isinstance(i, _PartEntry) else i.svg for i in its)
        for p, its in items.items()
    }
    mark = re.match(r"# drawn for: (\w+)", text)
    drawing = Drawing(member.id, box, frags, pivots, nesting, poses, label, manner=mark[1] if mark else "")
    weak = [f"{b} changes {np.mean(grids[a] != grids[b]):.1%} of the canvas from {a}"
            for a, b in zip(member.poses, member.poses[1:]) if np.mean(grids[a] != grids[b]) < WEAK]
    if weak:
        refusal = story.Refusal(0, "; ".join(weak) + ": make each pose's change visible at thumbnail size", "weak_pose")
        refusal.drawing = drawing
        raise refusal
    return drawing


def _paint(
    items: dict[str, list[_DrawItem]],
    pivots: dict[str, tuple[float, float]],
    shifts: dict[str, Shift],
    pid: str,
    m: np.ndarray = np.eye(3),
    opacity: float = 1.0,
    fill: str | None = None,
    seen: float = 0.5,
) -> tuple[np.ndarray, np.ndarray]:
    """The samples of a part and what it holds under a pose, back to front, as (points, token numbers).
    A shape counts from opacity `seen`: half for what a pose shows, any for how far it reaches."""
    s = shifts.get(pid, Shift()) if pid else Shift()
    m, opacity, fill = m @ _matrix(s, pivots[pid]), opacity * s.opacity, s.fill or fill
    pts, toks = [np.zeros((0, 2))], [np.zeros(0, int)]
    for it in items[pid]:
        if isinstance(it, _PartEntry):
            p, t = _paint(items, pivots, shifts, it.pid, m, opacity, fill, seen)
            pts.append(p)
            toks.append(t)
        elif opacity >= seen:
            (f, st, inner, edge), mc = it.sample, m @ it.mat
            f, st = _recolour(f, st, fill)
            for p, tok in ((inner, f), (edge, st or "ink")):
                if tok != "none":
                    pts.append(p @ mc[:2, :2].T + mc[:2, 2])
                    toks.append(np.full(len(p), TOKENS.index(tok) + 1))
    return np.vstack(pts), np.concatenate(toks)


def _grid(pts: np.ndarray, toks: np.ndarray, W: int, H: int) -> np.ndarray:
    g = np.zeros((H // CELL + 1, W // CELL + 1), int)
    ok = (pts[:, 0] >= 0) & (pts[:, 1] >= 0) & (pts[:, 0] <= W) & (pts[:, 1] <= H)
    iy, ix = (pts[ok, 1] // CELL).astype(int), (pts[ok, 0] // CELL).astype(int)
    for dy, dx in ((0, 0), (0, 1), (1, 0), (1, 1)):  # a sample covers 2x2 cells, as a line about 4 wide does
        g[np.minimum(iy + dy, g.shape[0] - 1), np.minimum(ix + dx, g.shape[1] - 1)] = toks[ok]  # later paint over
    return g


def _clamp(
    shifts: dict[str, Shift],
    items: dict[str, list[_DrawItem]],
    pivots: dict[str, tuple[float, float]],
    nesting: dict[str, str],
    W: int,
    H: int,
) -> None:
    """Each part, outermost first, moved or not, faint or not, nudged (and shrunk if it must) into the canvas.
    A nudge is in the part's own frame, so a part inside a turned one may take a second try."""
    for pid in [p for p in items if p]:
        frame, up = np.eye(3), nesting[pid]
        while up:  # where its holders, already nudged, put it
            frame, up = _matrix(shifts.get(up, Shift()), pivots[up]) @ frame, nesting[up]
        for _ in range(3):
            s, (pts, _) = shifts.get(pid, Shift()), _paint(items, pivots, shifts, pid, frame, seen=0)
            lo, hi = (pts.min(0), pts.max(0)) if len(pts) else (np.full(2, float(EDGE)),) * 2
            k = min(1.0, *(np.array([W - 2 * EDGE, H - 2 * EDGE]) / np.maximum(hi - lo, 1e-9)))
            d = np.maximum(0, EDGE - lo) - np.maximum(0, hi - (W - EDGE, H - EDGE))
            if k >= 1 and (abs(d) < 0.01).all():
                break
            shifts[pid] = Shift(float(s.x + d[0]), float(s.y + d[1]), s.turn, float(s.scale * k), s.opacity, s.fill)


# The look -----------------------------------------------------------------------------------------

# Words of a plan's look line; for hue and fill the first match in the line's own order wins. Hues are
# OKLCH degrees; the old Studio's accents sit at 70 (hot), 235 (cold), 150 (good), 305 (key), 30 (bad).
HUES = [(("warm", "sun", "amber", "honey", "cosy", "cozy", "autumn", "gold"), 70), (("fire", "hot", "red", "urgent"), 30),
        (("earth", "rust", "clay", "wood", "paper", "craft"), 50), (("green", "organic", "bio", "leaf", "forest", "natur", "cell"), 150),
        (("cool", "calm", "cold", "ocean", "water", "ice", "blueprint", "technical", "digital", "network"), 235),
        (("night", "space", "dream", "violet", "myst", "cosmic"), 300), (("rose", "pink", "candy", "playful", "sweet"), 355),
        (("mechanical", "industrial", "metal", "steel", "machine"), 85)]
FILL = [(("flat", "block", "chunky", "toy", "cut", "poster", "bold", "graphic"), "flat"),
        (("line", "blueprint", "technical", "fine", "precise", "wire", "sketch", "chalk", "pencil", "ink"), "line"),
        (("warm", "soft", "friendly", "round", "solid", "hand", "organic", "drawn", "watercolo"), "solid")]
THIN_WORDS, THICK = ("fine", "thin", "precise", "delicate", "technical", "blueprint", "detail"), ("bold", "chunky", "heavy", "toy", "thick", "poster")
SHARP, ROUND = ("geometric", "precise", "technical", "mechanical", "sharp", "blueprint", "industrial"), ("soft", "round", "toy", "friendly", "bubbl", "playful")
HAND, RULED = ("hand", "sketch", "chalk", "crayon", "organic", "loose", "scribbl", "pencil", "warm"), ("precise", "technical", "clean", "geometric", "mechanical", "blueprint")
PRINT = ("print", "retro", "poster", "toy", "chunky", "riso", "layer", "bold", "paper", "craft")


def _oklch(l: float, c: float, h: float) -> str:
    """OKLCH to sRGB hex, chroma eased down until it fits the gamut."""
    for _ in range(40):
        a, b = c * math.cos(math.radians(h)), c * math.sin(math.radians(h))
        L, M, S = ((l + 0.3963377774 * a + 0.2158037573 * b) ** 3, (l - 0.1055613458 * a - 0.0638541728 * b) ** 3,
                   (l - 0.0894841775 * a - 1.2914855480 * b) ** 3)
        rgb = (4.0767416621 * L - 3.3077115913 * M + 0.2309699292 * S, -1.2684380046 * L + 2.6097574011 * M - 0.3413193965 * S,
               -0.0041960863 * L - 0.7034186147 * M + 1.7076147010 * S)
        if all(-1e-4 <= v <= 1.0001 for v in rgb):
            break
        c *= 0.93
    enc = lambda v: 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055
    return "#" + "".join(f"{round(255 * min(1, max(0, enc(v)))):02X}" for v in rgb)


def _lch(c: str) -> tuple[float, float, float]:
    """sRGB hex to OKLCH (lightness, chroma, hue in degrees): _oklch's inverse."""
    lin = [(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for v in (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))]
    lms = [math.copysign(abs(v) ** (1 / 3), v) for v in (
        sum(w * v for w, v in zip(row, lin)) for row in ((0.4122214708, 0.5363325363, 0.0514459929),
                                                         (0.2119034982, 0.6806995451, 0.1073969566),
                                                         (0.0883024619, 0.2817188376, 0.6299787005)))]
    l = 0.2104542553 * lms[0] + 0.7936177850 * lms[1] - 0.0040720468 * lms[2]
    a = 1.9779984951 * lms[0] - 2.4285922050 * lms[1] + 0.4505937099 * lms[2]
    b = 0.0259040371 * lms[0] + 0.7827717662 * lms[1] - 0.8086757660 * lms[2]
    return l, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360


def _mix(a: str, b: str, u: float) -> str:
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * (1 - u) + int(b[i:i + 2], 16) * u):02X}" for i in (1, 3, 5))


# Directions: a whole look decided together, palette, line and the drawer's manner, so the parts agree.
# A token is a role: ink the line and the type, paper the ground, accent the one colour that means
# "this one", accent2 the body a mass is filled with, muted what is secondary.
DIRECTION = "paper"  # the look of a plan that names none: every film made before plans named their look was made
                     # in it, so an old film keeps it (a new plan always names one: writers.plan, `named`)
# warn is the one colour that means "wrong, danger, error": warm on every ground, never the accent of a varied
# film, so a warning stays a warning in every look (a red arrow drawn in accent came out blue on night); it reads on
# the paper and on a card (WARN_ON), and it is not `red` (SHADES): paper's is a burnt orange, cut's a pale coral.
DIRECTIONS: dict[str, DirectionSpec] = {
    "words": {},  # steered by the plan's look words (the look of the first chapters)
    # True neutral matte charcoal (zero blue cast, zero title hue drift): Linear/Stripe dark editorial grammar.
    "matte": {
        "colours": {"paper": "#0B0B0D", "ink": "#EDEDEF", "muted": "#8A8F98", "accent": "#5E9EFF",
                    "accent2": "#131316", "warn": "#E56B6F"},
        "stroke": 1.5, "fill": "solid", "corner": 1.3, "manner": "matte",
    },
    # The old Studio's theme (studio/engines/live/src/theme.css): blue-black, soft white, one cold accent.
    # accent2 is its raised panel (--bg3), so a mass reads as a body without a second colour.
    # muted lifted from #56606B so a quiet label reads on a card (accent2), as a figure's labels do in every look.
    "night": {
        "colours": {"paper": "#0F1318", "ink": "#D4DCE4", "muted": "#6B7681", "accent": "#8FD3FF",
                    "accent2": "#1A222C", "warn": "#FF8A66"},
        "stroke": 1.5, "fill": "solid", "corner": 1.3, "manner": "night",
    },
    # A textbook figure: warm paper, ink line, a pale wash for bodies, one vermilion.
    "paper": {
        "colours": {"paper": "#F2EEE6", "ink": "#23272E", "muted": "#77715F", "accent": "#D9482B",
                    "accent2": "#E3DDD0", "warn": "#B7600F"},
        "stroke": 1.9, "fill": "solid", "corner": 1.1, "manner": "paper", "quiet": 0.55,
    },
    # Flat cut paper on deep indigo: no outlines, two tones of the ground's hue, cream type, saffron. With no outline
    # a body is seen only by its own tone: accent2 stands off the ground at 3.4:1 (BODY_SEEN), so a quiet label on a
    # card is written in ink here (muted on accent2 is 1.7:1). warn is a pale coral that reads on the card (3.1:1):
    # on a mid-toned card nothing of a deeper red does, and a wrong value on a card must be markable.
    "cut": {
        "colours": {"paper": "#161D35", "ink": "#F2EADB", "muted": "#3A4C7E", "accent": "#F5B53F",
                    "accent2": "#5770A9", "warn": "#FDBEC1"},
        "stroke": 2.4, "fill": "flat", "corner": 1.6, "manner": "cut",
    },
}
# A body (accent2) against the ground, at the least: in a look that outlines every shape in ink (paper, night) the
# outline carries the body and its fill is a shade off the ground; with no outlines (cut, and words, whose hand may
# be flat) the fill alone must be seen on a phone, as cut's was before (3.4:1).
BODY_SEEN = {"matte": 1.05, "paper": 1.1, "night": 1.1, "cut": 3.0, "words": 2.5}
# A colour that is itself the subject (red and blue light, a green leaf): six names a figure may write, for nothing
# else. Each is its true shade (OKLCH lightness, chroma, hue), its lightness moved at most HUE_SHIFT toward reading
# on the look's paper; where that is not enough (yellow on light paper), it stays itself and a text in it there is
# refused with the way out (figure.type_problems), never handed back as mustard. red is apart from every look's warn
# (0.12 or more in OKLab); orange is not, on night and words, and a figure uses one or the other (figure.confused).
SHADES = {"red": (0.55, 0.21, 24), "orange": (0.70, 0.17, 55), "yellow": (0.86, 0.17, 98),
          "green": (0.62, 0.17, 145), "blue": (0.55, 0.19, 260), "violet": (0.55, 0.19, 302)}
HUE_NAMES = {name: h for name, (_, _, h) in SHADES.items()}
HUE_SHIFT = 0.10    # OKLCH lightness a hue name may move from its true shade, and no further
WARN_ON = 3.0       # warn against the paper and a card, at the least: a wrong value is marked on either
CONFUSE = 0.10      # OKLab distance under which a viewer may take a hue name for a role (accent, warn): not both in one figure
LOOKS = ("paper", "night", "matte", "cut", "words")  # the grounds a plan's look line names first (prompts/plan.md)
# Within its look a film moves a little, by its title: the ground's hue turns by up to these degrees and takes the
# body and secondary colours (accent2, muted) with it, at their own chroma and lightness (moved only as far as keeps
# their contrast with the ink); the accent takes one of these hues, at least ACCENT_APART from a hued ground's and
# outside the warn's warm band, its lightness moved until it keeps VARIED_SEEN, and at least the old accent's
# contrast with the paper up to 4.5. Paper's accents leave out its old vermilion, which is now its warn.
# paper and night, whose grounds are near grey, also take a tint (the ground's OKLCH chroma within `chroma`, its
# lightness moved within `light`) inside their own family: paper from sand (hue 65) through cream to a yellowed
# ivory (97), its chroma from a warm grey (0.006) to cream (0.022), a little lighter than the old paper (OKLCH
# lightness 0.975 to 0.99: the paper browser's outline, a light grey, must step 30 grey levels or more off it as the
# frozen test reads a frame, quiet or read; on the old paper it steps 25.6); night from a cool blue-black (hue 234) through indigo-black
# (284), from a cool charcoal (0.004) to a blue-black (0.03). Films in one look differ by that tint, its lightness
# and the accent; two may lie closer than a glance tells (four grounds and their tints are the variety).
VARY: dict[str, VarySpec] = {
    "paper": {"ground": (-20, 12), "chroma": (0.006, 0.022), "light": (0.025, 0.04), "accents": (255, 150, 200, 320)},
    "night": {"ground": (-20, 30), "chroma": (0.004, 0.03), "light": (-0.03, 0.03), "accents": (238, 185, 150, 295)},
    "cut": {"ground": (-75, 45), "chroma": None, "light": (0.0, 0.0), "accents": (100, 160, 215)},
}  # a lavender was 0.12 from the pale coral warn
WORDS_WARN = "#FF8A5C"  # the words look's warn: its grounds are all dark (OKLCH lightness 0.19)
ACCENT_APART = 60   # degrees between the accent's hue and the ground's: "this one" is another colour than the ground,
GROUND_HUED = 0.018  # where the ground has a hue at all (OKLCH chroma from this)
WARN_APART = 60     # degrees between any varied or words accent and the look's warn: "this one" is never "wrong"
WARN_SEEN = 0.15    # and OKLab distance between them, at the least (a just noticeable difference is about 0.02)
VARIED_SEEN = 3.0   # a varied accent against the code panel and the paper, at the least (stage.CODE_SEEN, WCAG large text)
RING_SEEN = 3.0     # a ring on a window against what it is drawn on, at the least: WCAG's floor for a graphic's edge
VEIL_QUIET = 0.35   # on a dark ground a quiet window keeps its light interior, under a veil this strong of the ground's
                    # own lightness without its hue (a hued ground, cut's teal, would tint the application): set back,
                    # still the application; faded instead, a light window on a dark ground is a grey slab
VEIL_POINTED = 0.2  # and the rest of a window while one of its fields is read: the field and its ring stand out
MANNERS = {
    "": "Default is stroke ink, unfilled. Keep the main masses filled with a token; keep it to two or three colours.",
    "matte": "Drawing look: flat, crisp neutral matte charcoal surfaces (#0B0B0D ground) with zero glows, gradients, or blue cast. "
             "Step raised panels cleanly with surface, surface2, or surface3 tones (or f=accent2 on cast drawings) and a single "
             "1px s=ring hairline; use accent_fill, positive_fill, caution_fill, or warn_fill for solid low-luminance semantic highlights. "
             "Use four restrained semantic tokens cleanly: accent (reader/focus), positive (committed/valid), caution (in-progress/pending), warn (aborted/error). "
             "Exact, rounded geometry with derived nested corners (inner radius smaller than outer); "
             "no texture, hatching, pill badges, left-edge accent bars, or decoration.",
    "night": "Drawing look: flat, crisp neutral dark surfaces on a dark ground, with zero glows or gradients. "
             "Step raised panels cleanly with f=accent2 (or surface, surface2, surface3 in diagrams) and a single "
             "1px s=ring (or s=muted on secondary lines); avoid heavy wireframe outlines or colored borders on panels. "
             "Never use accent, muted or ink for container tones. accent is the film's one colour, and it marks the moment the idea lands: "
             "use it in one pose only, the last one that needs it (found, matched, chosen), on the one detail that pose is about; "
             "never in the base drawing, and never in a pose leading up to it (stamped, checking), which changes by moving, turning or showing in ink. "
             "Exact, rounded geometry with derived nested corners (inner radius smaller than outer); "
             "no texture, hatching, pill badges, left-edge accent bars, or decoration.",
    "paper": "Drawing look: a calm, exact ink drawing, like a diagram in a good textbook. Every shape is outlined in ink. "
             "Keep the main masses filled with f=accent2, a pale wash a shade off the ground; leave everything else unfilled. "
             "Secondary lines (strings, rails, hinges) take s=muted. accent is the film's one colour, and it marks the moment the idea lands: use it in one pose only, the last one that needs it (found, matched, chosen), on the one detail that pose is about; never in the base drawing, and never in a pose leading up to it (stamped, checking), which changes by moving, turning or showing in ink. "
             "Exact geometry, few details, no "
             "texture or hatching.",
    "cut": "Drawing look: flat shapes cut from coloured paper, with no outlines at all, like a mid-century poster. Build the "
           "subject from filled masses: main masses f=accent2, a second, darker tone for inner pieces and overlapping "
           "planes f=muted, holes and small details f=paper (knocked out) or f=ink. Never draw a mass as an outline and "
           "never give a filled shape a stroke. Use a line only where the thing really is a thin line (a string, a "
           "wire). accent is the film's one colour, and it marks the moment the idea lands: use it in one pose only, the last one that needs it (found, matched, chosen), on the one detail that pose is about; never in the base drawing, and never in a pose leading up to it (stamped, checking), which changes by moving, turning or showing in ink. Bold, simple "
           "silhouettes; depth from overlapping planes; few pieces.",
}


def named(line: str) -> str | None:
    """The look a plan's look line names by its first word, or None."""
    words = [m.group(0) for m in re.finditer(r"[a-z]+", line.lower())]
    return words[0] if words and words[0] in DIRECTIONS else None


GROUND = "night"  # the one ground of a film whose request asks for no look: his rule "one ground for all your films:
                  # flat, dark and neutral". Kept as a bar line with nothing before the bar (`L | quiet, precise`): its
                  # ground is night's own for every title, and only its accent moves with the title (vary, ground=False).


FILLER = ("the", "a", "an", "look", "ground")  # words a writer may set before the look's name


def read_head(head: str) -> str | None:
    """The look the part of a look line before its bar names, read as a writer's slips write it: `**night**`,
    `night.`, `night:`, `the night`, `night-time`, `paper/night` (the first) all name one; None for none."""
    words = [m.group(0) for m in re.finditer(r"[a-z]+", head.lower()) if m.group(0) not in FILLER]
    return words[0] if words and words[0] in DIRECTIONS else None


# A ground other than GROUND is a writer's to name only when the request asks for it: by one of these phrases about
# the film's look, each a whole-word pattern. A bare word (`paper`, `page`, `light`, `white`, `cut`, `colour`) is
# no ask: "Why does light bend in water?" and "how to cut a mango" say nothing about the look. Otherwise the film
# is on the one ground, whatever the writer chose.
_LOOK = r"(?:look|looks|style|styled|ground|background|backdrop|theme|mode|film|video)"
_SEP = r"[\s-]+"
ASKED = {"matte": (rf"matte{_SEP}{_LOOK}", rf"neutral{_SEP}dark", r"charcoal"),
         "paper": (r"on paper", rf"paper{_SEP}{_LOOK}", rf"(?:light|white|pale|bright){_SEP}{_LOOK}",
                   rf"textbook{_SEP}(?:look|style)", r"like a textbook"),
         "cut": (r"cut-?outs?", r"collages?", r"paper-?cuts?", rf"cut{_SEP}paper", rf"cut{_SEP}(?:look|style)",
                 rf"poster{_SEP}(?:look|style)"),
         "words": (r"in colou?rs?", r"full colou?r", rf"colou?r(?:ful|ed)?{_SEP}{_LOOK}", rf"words{_SEP}{_LOOK}")}


def asked(request: str) -> set[str]:
    """The grounds other than GROUND a request asks for, by a phrase about the look (ASKED)."""
    said = " ".join(request.lower().split())
    return {g for g, phrases in ASKED.items() if any(re.search(rf"\b{p}\b", said) for p in phrases)}


def look_line(title: str, line: str, request: str | None = None) -> str:
    """A new plan's look line as it is kept: `<look> | <mood words>` where the writer named paper, cut or words
    (read through a slip: read_head), and `| <mood words>`, the one ground (GROUND), where it named night, none or
    one that does not exist, or, given the `request`, one it does not ask for (`asked`). Never refused: a slip costs the writer no turn and the drawings no second round. The bar
    marks a plan written since looks were named, so a plan from before keeps exactly the look it was made in; a
    `night | ...` line from before keeps its ground varied by its title, as it was made."""
    head, bar, rest = (x.strip() for x in line.partition("|"))
    if not bar and (name := named(line)) is not None:  # a look named first, in the old form: kept in the new
        head, rest = name, re.sub(rf"^\W*{name}\W*", "", line.strip(), flags=re.I)
    elif not bar:
        head, rest = "", line.strip()
    name = read_head(head)
    if request is not None and name not in asked(request):  # a new film's writer chose a look nobody asked for
        name = None
    return f"{name if name is not None and name != GROUND else ''} | {rest}".strip()


def unknown(line: str) -> str:
    """Why a look line in the bar form names a look that does not exist before its bar (for a plan.txt edited by
    hand: the polisher fixes the typo), or "" when it names one, nothing, or is not in that form."""
    head, bar, _ = (x.strip() for x in line.partition("|"))
    if not bar or not re.search(r"[a-z]", head.lower()) or read_head(head) is not None:  # nothing before the bar: the title picks
        return ""
    return (f"the look line names {head!r} before its bar; name one of {', '.join(LOOKS)} there, as in "
            f"L paper | warm, calm, or nothing, and the film is on the one ground, {GROUND}")


def _preset(name: str) -> DirectionPreset | None:
    spec = DIRECTIONS[name]
    colours = spec.get("colours")
    stroke = spec.get("stroke")
    fill = spec.get("fill")
    corner = spec.get("corner")
    manner = spec.get("manner")
    if colours is None or stroke is None or fill is None or corner is None or manner is None:
        return None
    out: DirectionPreset = {
        "colours": colours,
        "stroke": stroke,
        "fill": fill,
        "corner": corner,
        "manner": manner,
    }
    if "quiet" in spec:
        out["quiet"] = spec["quiet"]
    return out


def look(plan: story.Plan, direction: str | None = None) -> Look:
    """The film's palette and hand: the direction given, else the one the plan's look line starts with,
    else DIRECTION. A line in the form `<look> | <mood words>` (every plan written since looks were named,
    look_line) moves its look a little by the film's title (`vary`); one with nothing named before its bar is on
    GROUND, its ground the same for every title and only its accent moved; a plan from before keeps its look as it
    was. "words" steers it by the look words, with a seed from the title for what they leave
    open: ground, ink and muted keep the old Studio's calm dark theme (#0F1318, #E6EBF0), tinted toward
    the film's hue; the two accents and the hand are the film's own."""
    line = plan.look
    head, bar, rest = (x.strip() for x in line.partition("|"))
    one = bool(bar) and read_head(head) is None  # nothing named before the bar: the one ground, GROUND
    if bar:  # `**Night** | cool` is night, varied as it was made; `| calm` (or a name that is none) the one ground
        line = f"{read_head(head) or GROUND} | {rest}".strip()
    words = [m.group(0) for m in re.finditer(r"[a-z]+", line.lower())]
    seed = int(hashlib.sha256(f"{plan.title}\n{line}".encode()).hexdigest()[:8], 16)
    chosen = named(line) if bar else None
    direction = direction or chosen or named(line) or DIRECTION
    preset = _preset(direction)
    if preset is not None:
        colours = dict(preset["colours"])
        if bar and chosen == direction and direction in VARY:
            rnd = random.Random(f"vary\n{plan.title}")
            colours = vary(
                direction,
                rnd.uniform(*VARY[direction]["ground"]),
                rnd.random(),
                rnd.random(),
                rnd.random(),
                ground=not one,
            )
        return _readable(Look(
            colours=colours,
            stroke=preset["stroke"],
            seed=seed,
            fill=preset["fill"],
            corner=preset["corner"],
            manner=preset["manner"],
            quiet=preset.get("quiet", 0.38),
            ways=getattr(plan, "ways", ()),
        ))
    rnd = random.Random(seed)
    has = lambda stems: any(w.startswith(stems) for w in words)
    first = lambda table, other: next((v for w in words for stems, v in table if w.startswith(stems)), other)
    hue = first(HUES, rnd.choice((70, 235, 150, 305, 30))) + rnd.uniform(-14, 14)
    hue2 = hue + rnd.choice((-150, -110, 110, 150, 180))  # far enough round the wheel to mean something else
    # accent2 is a card's body in the second hue, seen on the ground by its own tone (BODY_SEEN: this look's hand may
    # be flat, with no outlines) and dark enough that ink reads on it (it was a saturated second accent, under which
    # ink read at 2:1). Its old lightness is still drawn, so the rest of the look is what it was. The accent keeps
    # WARN_APART from the warn: a warm film's "this one" turns to the nearer side (gold for amber, rose for fire).
    warn, ahue = _lch(WORDS_WARN)[2], hue
    if _apart(hue, warn) < WARN_APART:
        ahue = warn + (WARN_APART if (hue - warn) % 360 < 180 else -WARN_APART)
    accent, _ = _oklch(rnd.uniform(0.76, 0.84), 0.15, ahue), rnd.uniform(0.70, 0.78)
    colours = {"paper": _oklch(0.19, 0.018, hue), "ink": _oklch(0.94, 0.012, hue), "muted": _oklch(0.62, 0.035, hue),
               "accent": accent, "warn": WORDS_WARN}
    colours["accent2"] = _nudge(0.42, 0.08, hue2, lambda x: _contrast(x, colours["paper"]) >= BODY_SEEN["words"], 1)
    return _readable(Look(colours=colours, stroke=2.2 if has(THIN_WORDS) else 6.0 if has(THICK) else round(rnd.uniform(3.2, 4.6), 1),
                seed=seed, ways=getattr(plan, "ways", ()), fill=first(FILL, rnd.choice(("solid", "flat", "line"))),
                corner=0.3 if has(SHARP) else 2.2 if has(ROUND) else round(rnd.uniform(0.7, 1.4), 2),
                wobble=0.0 if has(RULED) else 1.0 if has(HAND) else round(rnd.uniform(0, 0.35), 2),
                shadow=4.0 if has(PRINT) else (3.0 if rnd.random() < 0.25 else 0.0)))


def _contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two hex colours."""
    def lum(h: str) -> float:
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(w * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for w, v in zip((0.2126, 0.7152, 0.0722), c))
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _apart(a: float, b: float) -> float:
    """Degrees between two hues, round the shorter way."""
    return 180 - abs(abs(a - b) % 360 - 180)


def _lab(c: str) -> tuple[float, float, float]:
    l, ch, h = _lch(c)
    return l, ch * math.cos(math.radians(h)), ch * math.sin(math.radians(h))


def distance(a: str, b: str) -> float:
    """OKLab distance of two colours: about 0.02 is the least a person sees."""
    return math.dist(_lab(a), _lab(b))


def vary(name: str, turn: float, which: float, tint: float = 0.5, light: float = 0.5, ground: bool = True) -> dict[str, str]:
    """A look's colours moved for one film (VARY): its ground's hue turned by `turn` degrees and, in paper and night,
    its chroma and lightness set by `tint` and `light` (0..1 across VARY's ranges), taking accent2 and muted with it
    (their chroma in proportion, each nudged to keep its contrast with the ink and BODY_SEEN); its accent the hue
    `which` (0..1) picks among the look's accents that keep ACCENT_APART from a hued ground and WARN_APART from the
    warn, at the old accent's chroma and lightness, that lightness moved away from the paper until the accent keeps
    VARIED_SEEN on the paper and on the code panel. Ink and warn stay. With `ground` False the ground, accent2 and
    muted stay the look's own (the one ground, GROUND) and only the accent moves."""
    preset = _preset(name)
    if preset is None:
        raise KeyError(name)
    base, v = preset["colours"], VARY[name]
    out, dark = dict(base), _lch(base["paper"])[0] < 0.5
    l, c, h = _lch(base["paper"])
    grown = 1.0
    chroma = v["chroma"]
    if chroma is not None:
        c2 = chroma[0] + tint * (chroma[1] - chroma[0])
        grown, c = c2 / c, c2
    l += v["light"][0] + light * (v["light"][1] - v["light"][0])
    out["paper"] = _oklch(l, c, h + turn) if ground else base["paper"]
    for k in ("muted", "accent2") if ground else ():  # each keeps the contrast with the ink it had, so words set on it read as well
        l, c, h = _lch(base[k])
        least = _contrast(base[k], base["ink"]) - 0.005
        body = BODY_SEEN[name] if k == "accent2" else 1.0
        out[k] = _nudge(l, min(c * grown, 0.06), h + turn,
                        lambda x: _contrast(x, base["ink"]) >= least and _contrast(x, out["paper"]) >= body, -1 if dark else 1)
    l, c, ground_hue = _lch(out["paper"])
    warn = _lch(base["warn"])[2]
    hues = [h for h in v["accents"] if (c < GROUND_HUED or _apart(h, ground_hue) >= ACCENT_APART) and _apart(h, warn) >= WARN_APART]
    hue, (l, c, _) = hues[min(int(which * len(hues)), len(hues) - 1)], _lch(base["accent"])
    panel, least = _mix(out["paper"], out["ink"], 0.05), max(VARIED_SEEN, min(4.5, _contrast(base["accent"], base["paper"])))
    out["accent"] = _nudge(l, c, hue, lambda x: _contrast(x, panel) >= VARIED_SEEN and _contrast(x, out["paper"]) >= least,
                           1 if dark else -1)
    return out


def _nudge(l: float, c: float, h: float, ok: Callable[[str], bool], step: int) -> str:
    """The colour at (l, c, h), its lightness moved a hundredth at a time in `step`'s direction until `ok`."""
    x = _oklch(l, c, h)
    while not ok(x) and 0.02 < l < 0.98:
        l += 0.01 * step
        x = _oklch(l, c, h)
    return x


def veil(paper: str) -> str:
    """What a window on a dark ground is veiled toward: the ground's lightness without its hue."""
    return _oklch(_lch(paper)[0], 0.0, 0.0)


def dark(colours: dict[str, str]) -> bool:
    """A ground darker than its ink: a window on it is set back by a veil, not faded (VEIL_QUIET)."""
    return _contrast(colours["paper"], "#000000") < _contrast(colours["paper"], "#FFFFFF")


def ring_grounds(colours: dict[str, str]) -> list[str]:
    """What a ring round a window's field is drawn on: the rest of the window while the field is read, in every
    application. On a dark ground that is the body under its VEIL_POINTED; on a light one the body faded toward
    the paper, which lies between the body and the paper."""
    bodies = [p["body"] for p in screens.PALETTES.values()]
    if dark(colours):
        return [_mix(b, veil(colours["paper"]), VEIL_POINTED) for b in bodies]
    return bodies + [colours["paper"]]


def _field(colours: dict[str, str]) -> str:
    """The ring round a window's field: the accent, darkened in OKLCH until it keeps RING_SEEN on everything it is
    drawn on (ring_grounds): it is on the window, not on the film's ground."""
    l, c, h = _lch(colours["accent"])
    ring = colours["accent"]
    while min(_contrast(ring, g) for g in ring_grounds(colours)) < RING_SEEN and l > 0.05:
        l -= 0.01
        ring = _oklch(l, c, h)
    return ring


def _surfaces(colours: dict[str, str]) -> dict[str, str]:
    """Neutral tonal surface steps (`surface`, `surface2`, `surface3`), 1px hairline `ring`,
    calm editorial `positive` green and `caution` ochre, and solid low-luminance semantic tint fills."""
    paper = colours["paper"]
    l, c, h = _lch(paper)
    low_c = min(c, 0.008)
    if dark(colours):
        if paper == "#0B0B0D":
            surface, surface2, surface3 = "#131316", "#19191D", "#222228"
            positive, caution = "#4CC38A", "#D9A45B"
        else:
            surface = _oklch(min(0.95, l + 0.035), low_c, h)
            surface2 = _oklch(min(0.95, l + 0.065), low_c, h)
            surface3 = _oklch(min(0.95, l + 0.105), low_c, h)
            positive = _nudge(0.74, 0.13, 155, lambda x: _contrast(x, paper) >= 4.5, 1)
            caution = _nudge(0.75, 0.12, 78, lambda x: _contrast(x, paper) >= 4.5, 1)
        return {
            "surface": surface,
            "surface2": surface2,
            "surface3": surface3,
            "ring": _mix(paper, "#FFFFFF", 0.12),
            "positive": positive,
            "caution": caution,
            "accent_fill": _mix(paper, colours["accent"], 0.13),
            "positive_fill": _mix(paper, positive, 0.13),
            "caution_fill": _mix(paper, caution, 0.13),
            "warn_fill": _mix(paper, colours["warn"], 0.13),
        }
    positive = _nudge(0.46, 0.13, 155, lambda x: _contrast(x, paper) >= 4.5, -1)
    caution = _nudge(0.48, 0.13, 72, lambda x: _contrast(x, paper) >= 4.5, -1)
    return {
        "surface": _oklch(max(0.05, l - 0.03), low_c, h),
        "surface2": _oklch(max(0.05, l - 0.06), low_c, h),
        "surface3": _oklch(max(0.05, l - 0.09), low_c, h),
        "ring": _mix(paper, "#000000", 0.12),
        "positive": positive,
        "caution": caution,
        "accent_fill": _mix(paper, colours["accent"], 0.12),
        "positive_fill": _mix(paper, positive, 0.12),
        "caution_fill": _mix(paper, caution, 0.12),
        "warn_fill": _mix(paper, colours["warn"], 0.12),
    }


def _readable(lk: Look) -> Look:
    """The look with its quiet raised, if it must be, until a quiet member's ink keeps QUIET_INK on the paper;
    and the colour of a ring on a window's field (`field`, not a token: no drawer or figure writes it)."""
    q, (paper, ink) = lk.quiet, (lk.colours["paper"], lk.colours["ink"])
    while q < 1 and _contrast(_mix(paper, ink, q), paper) < QUIET_INK:
        q = round(q + 0.01, 2)
    colours = {**lk.colours, "warn": _warn(lk.colours)}
    return replace(lk, quiet=q, colours={**colours, "field": _field(colours), **_surfaces(colours), **_hues(colours)})


def _warn(colours: dict[str, str]) -> str:
    """The look's warn, its lightness moved away from the paper (as far as it must, no further) until it keeps
    WARN_ON on the paper and on a card: a varied ground or card may sit closer to it than the look's own."""
    ok = lambda x: min(_contrast(x, colours["paper"]), _contrast(x, colours["accent2"])) >= WARN_ON
    if ok(colours["warn"]):
        return colours["warn"]
    l, c, h = _lch(colours["warn"])
    return _nudge(l, c, h, ok, 1 if _lch(colours["paper"])[0] < 0.5 else -1)


def _hues(colours: dict[str, str]) -> dict[str, str]:
    """SHADES in this look: each its true shade, its lightness moved away from the paper, at most HUE_SHIFT, until it
    keeps RING_SEEN on the paper; where that is not reached it stays at the last step, still its hue, and a text in
    it on the paper is refused by the figure's parser with the way out."""
    out: dict[str, str] = {}
    toward = 1 if _lch(colours["paper"])[0] < 0.5 else -1
    for name, (l, c, h) in SHADES.items():
        x, k = _oklch(l, c, h), 0
        while _contrast(x, colours["paper"]) < RING_SEEN and k < round(HUE_SHIFT / 0.01):
            k += 1
            x = _oklch(l + toward * 0.01 * k, c, h)
        out[name] = x
    return out


# Drawing it ---------------------------------------------------------------------------------------

_HANDED: dict[object, str] = {}


def _hand(
    drawing: Drawing,
    pid: str,
    look: Look,
    fill: str | None,
    skip_shapes: frozenset[int] = frozenset(),
    box_overrides: tuple[tuple[int, tuple[float, float, float, float]], ...] = (),
) -> str:
    """A part's own shapes in the film's colours and hand. The same all film long, so made once."""
    key = (
        (drawing.member, pid, drawing.parts[pid], repr(look), fill, skip_shapes, box_overrides)
        if skip_shapes or box_overrides
        else (drawing.member, pid, drawing.parts[pid], repr(look), fill)
    )
    if key in _HANDED:
        return _HANDED[key]
    col, rnd, out = look.colours, random.Random(f"{look.seed}:{drawing.member}:{pid}"), []
    jig = lambda m: _f(float(m[0]) + rnd.gauss(0, 0.8 * look.wobble))  # a hand's unevenness; arc flags left alone
    shake = lambda a: {k: NUM.sub(jig, v) if k in ("points", "d") and not re.search(r"[Aa]", v) else v for k, v in a.items()}
    el = lambda tag, at: f"<{tag} " + " ".join(f'{k}="{v}"' for k, v in at.items()) + "/>"
    shape_idx = 0
    for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", drawing.parts[pid]):
        at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
        if "data-part" in at:
            out.append(el(tag, at))
            continue
        cur_idx = shape_idx
        shape_idx += 1
        if cur_idx in skip_shapes:
            continue
        if box_overrides and tag == "rect":
            for ov_idx, (ov_x, ov_y, ov_w, ov_h) in box_overrides:
                if ov_idx == cur_idx:
                    at["x"], at["y"], at["width"], at["height"] = _f(ov_x), _f(ov_y), _f(ov_w), _f(ov_h)
                    break
        f, s = _recolour(at.get("fill", "none"), at.get("stroke"), fill)
        if fill is not None and fill != "" and look.fill == "solid" and look.manner and at.get("fill") == "accent2":
            f, s = "accent2", fill  # a body keeps its quiet panel; a pose's colour goes to its outline
        mass = f not in ("none", "paper")
        if look.fill == "flat" and mass and s is None:
            s = "none"
        elif look.fill == "line" and mass:
            at["fill-opacity"], s = _f(look.tint), s or f
        at["fill"], cls = col.get(f, "none"), at.pop("class", "")
        at.update({"stroke": col.get(s, "none")} if s is not None and s != "" else {})
        width = look.stroke * {"thin": THIN, "thick": 1.6}.get(cls, 1.0) * (1 + look.wobble * rnd.uniform(-0.3, 0.3))
        at.update({"stroke-width": _f(width)} if cls or look.wobble else {})
        if tag == "rect":
            w, h = float(at["width"]), float(at["height"])
            at["rx"] = _f(min(w / 2, h / 2, float(at.get("rx", 0)) * look.corner + max(0, look.corner - 1) * 3))
            if look.wobble:  # set down a touch off true, about its own centre
                at["transform"] = (at.get("transform", "") + f" rotate({_f(rnd.gauss(0, 0.8 * look.wobble))} "
                                   f"{_f(float(at['x']) + w / 2)} {_f(float(at['y']) + h / 2)})").strip()
        at = shake(at) if look.wobble else at
        if look.shadow and mass:
            plate = {k: v for k, v in at.items() if k not in ("fill-opacity", "stroke")}
            out.append(el(tag, plate | {"fill": _mix(col["paper"], col["muted"], 0.55), "stroke": "none", "transform":
                       f"translate({_f(look.shadow)} {_f(look.shadow)}) {at.get('transform', '')}".strip()}))
        out.append(el(tag, at))
        if look.wobble >= 0.6 and at.get("stroke") != "none":  # a sketcher's second pass, a little off the first
            again = shake(at | {"fill": "none", "stroke-width": _f(width * 0.5), "stroke-opacity": "0.6"})
            if tag in ("rect", "ellipse"):
                again["transform"] = f"{again.get('transform', '')} translate({_f(rnd.gauss(0, 1.2))} {_f(rnd.gauss(0, 1.2))})".strip()
            out.append(el(tag, again))
    _HANDED[key] = "".join(out)
    return _HANDED[key]


MONO = 0.6  # Geist Mono's advance, in ems
FIT = 0.9  # of the label's width the type may take
LABEL_FONT = "Geist Mono"

type _Mat2 = tuple[float, float, float, float, float, float]
_I2: _Mat2 = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


@dataclass(frozen=True)
class _RectGeom:
    x: float
    y: float
    w: float
    h: float
    mat: _Mat2 | None = None


@dataclass(frozen=True)
class _EllipseGeom:
    cx: float
    cy: float
    rx: float
    ry: float
    mat: _Mat2 | None = None


@dataclass(frozen=True)
class _PolyGeom:
    rings: tuple[tuple[tuple[float, float], ...], ...]
    mat: _Mat2 | None = None


type _ShapeGeom = _RectGeom | _EllipseGeom | _PolyGeom


@dataclass(frozen=True)
class _PartRef:
    pid: str


@dataclass(frozen=True)
class _ShapeItem:
    idx: int
    orig_fill: str
    geom: _ShapeGeom | None


def _mul_mat(m: _Mat2, n: _Mat2) -> _Mat2:
    a, b, c, d, e, f = m
    return (
        a * n[0] + c * n[1],
        b * n[0] + d * n[1],
        a * n[2] + c * n[3],
        b * n[2] + d * n[3],
        a * n[4] + c * n[5] + e,
        b * n[4] + d * n[5] + f,
    )


def _invert_mat(m: _Mat2) -> _Mat2 | None:
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        return None
    inv = 1.0 / det
    return (
        d * inv,
        -b * inv,
        -c * inv,
        a * inv,
        (c * f - d * e) * inv,
        (b * e - a * f) * inv,
    )


def _shift_mat(s: Shift, pivot: tuple[float, float]) -> _Mat2:
    if (s.x, s.y, s.turn, s.scale) == (0.0, 0.0, 0.0, 1.0):
        return _I2
    px, py = pivot
    ang = math.radians(s.turn)
    c, n = math.cos(ang) * s.scale, math.sin(ang) * s.scale
    return (c, n, -n, c, s.x + px - c * px + n * py, s.y + py - n * px - c * py)


def _apply_mat(m: _Mat2, x: float, y: float) -> tuple[float, float]:
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def _shape_fill(orig_fill: str, look: Look, fill: str | None) -> str:
    """The fill token `_hand` paints a shape with under a pose colour `fill`."""
    f, _ = _recolour(orig_fill, None, fill)
    if fill is not None and fill != "" and look.fill == "solid" and look.manner and orig_fill == "accent2":
        return "accent2"
    return f


def _paint_bg(bg: str, fill_tok: str, look: Look, op: float = 1.0) -> str:
    """Composite a shape painted with `fill_tok` at group opacity `op` over `bg`."""
    if fill_tok == "none" or op <= 0.0:
        return bg
    col = look.colours.get(fill_tok)
    if col is None:
        return bg
    alpha = op * (look.tint if look.fill == "line" and fill_tok != "paper" else 1.0)
    return col if alpha >= 0.999 else _mix(bg, col, alpha)


def _word_colours(bg: str, look: Look) -> tuple[str, str]:
    """The (name, value) colour tokens that read on `bg` at the film's contrast floor."""
    c = look.colours
    if _contrast(c["ink"], bg) >= _contrast(c["paper"], bg):
        hot = "accent" if _contrast(c["accent"], bg) >= VARIED_SEEN else "ink"
        return "ink", hot
    return "paper", "paper"


def _contains_pt(geom: _ShapeGeom, x: float, y: float, mat: _Mat2) -> bool:
    total = _mul_mat(mat, geom.mat) if geom.mat is not None else mat
    if total == _I2:
        px, py = x, y
    else:
        inv = _invert_mat(total)
        if inv is None:
            return False
        px, py = _apply_mat(inv, x, y)
    if isinstance(geom, _RectGeom):
        return geom.x <= px <= geom.x + geom.w and geom.y <= py <= geom.y + geom.h
    if isinstance(geom, _EllipseGeom):
        return geom.rx > 0.0 and geom.ry > 0.0 and ((px - geom.cx) / geom.rx) ** 2 + ((py - geom.cy) / geom.ry) ** 2 <= 1.0
    inside = False
    for ring in geom.rings:
        n_pts = len(ring)
        for i in range(n_pts):
            x0, y0 = ring[i]
            x1, y1 = ring[(i + 1) % n_pts]
            if (y0 > py) != (y1 > py) and px < x0 + (py - y0) * (x1 - x0) / (y1 - y0):
                inside = not inside
    return inside


@lru_cache(maxsize=1024)
def _part_items(frag: str) -> tuple[_PartRef | _ShapeItem, ...]:
    items: list[_PartRef | _ShapeItem] = []
    shape_idx = 0
    for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", frag):
        at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
        if "data-part" in at:
            items.append(_PartRef(at["data-part"]))
            continue
        cur_idx = shape_idx
        shape_idx += 1
        orig_fill = at.get("fill", "none")
        if orig_fill == "none":
            continue
        mat: _Mat2 | None = None
        if "transform" in at:
            vals = [float(v) for v in NUM.findall(at["transform"])]
            if len(vals) == 6:
                mat = (vals[0], vals[1], vals[2], vals[3], vals[4], vals[5])
        geom: _ShapeGeom | None = None
        if tag == "rect":
            geom = _RectGeom(
                float(at.get("x", "0")),
                float(at.get("y", "0")),
                float(at.get("width", "0")),
                float(at.get("height", "0")),
                mat,
            )
        elif tag == "ellipse":
            geom = _EllipseGeom(
                float(at.get("cx", "0")),
                float(at.get("cy", "0")),
                float(at.get("rx", "0")),
                float(at.get("ry", "0")),
                mat,
            )
        elif tag in ("polygon", "polyline"):
            vals = [float(v) for v in NUM.findall(at.get("points", ""))]
            pts = tuple((vals[i], vals[i + 1]) for i in range(0, len(vals) - 1, 2))
            if len(pts) >= 3:
                geom = _PolyGeom((pts,), mat)
        elif tag == "path":
            parsed = _path(at.get("d", ""), 0)
            if parsed is not None:
                rings = tuple(
                    tuple((float(p[0]), float(p[1])) for p in line)
                    for line, _ in parsed[1]
                    if len(line) >= 3
                )
                if rings:
                    geom = _PolyGeom(rings, mat)
        items.append(_ShapeItem(cur_idx, orig_fill, geom))
    return tuple(items)


def _label_bg(
    drawing: Drawing,
    shifts: dict[str, Shift],
    look: Look,
    hide_shapes: dict[str, frozenset[int]] | None = None,
) -> str:
    """The rendered hex fill colour directly beneath `drawing.label`'s centre."""
    assert drawing.label is not None
    label_pid, lx, ly, lw, lh = drawing.label
    ancestors: list[str] = []
    cur = label_pid
    while cur:
        ancestors.append(cur)
        cur = drawing.nesting[cur]
    ancestors.append("")
    ancestors.reverse()
    anc_set = frozenset(ancestors)

    label_mat = _I2
    for p in ancestors:
        if p:
            label_mat = _mul_mat(label_mat, _shift_mat(shifts.get(p, Shift()), drawing.pivots[p]))
    rx, ry = _apply_mat(label_mat, lx + lw / 2.0, ly + lh / 2.0)

    bg = look.colours["paper"]

    def walk(pid: str, p_fill: str | None, p_op: float, mat: _Mat2) -> bool:
        nonlocal bg
        s = shifts.get(pid, Shift()) if pid else Shift()
        eff_fill = s.fill or p_fill
        eff_op = p_op if pid in anc_set else p_op * max(0.0, s.opacity)
        if eff_op <= 0.05:
            return False
        eff_mat = _mul_mat(mat, _shift_mat(s, drawing.pivots[pid])) if pid else mat
        skip = hide_shapes.get(pid, frozenset()) if hide_shapes is not None else frozenset()
        for item in _part_items(drawing.parts[pid]):
            if isinstance(item, _PartRef):
                if walk(item.pid, eff_fill, eff_op, eff_mat):
                    return True
            elif item.idx not in skip and item.geom is not None:
                f = _shape_fill(item.orig_fill, look, eff_fill)
                if f != "none" and _contains_pt(item.geom, rx, ry, eff_mat):
                    bg = _paint_bg(bg, f, look, eff_op)
        return pid == label_pid

    walk("", None, 1.0, _I2)
    return bg


def _words(
    label: tuple[str, float, float, float, float],
    name: str,
    value: str,
    u: float,
    look: Look,
    on: str | None = None,
    name_scale: float = 1.0,
    val_scale: float = 1.0,
) -> str:
    """The name, and a value beside or under it, set as large as the label holds. The name eases between
    where it sits alone and where it sits with the value, so a value coming or going never makes it jump."""
    _, x, y, w, h = label
    cx, n1, n2 = x + w / 2, max(len(name), 1), len(value)
    alone = min(0.72 * h, FIT * w / (MONO * n1))
    if value:
        side = min(0.72 * h, FIT * w / (MONO * (n1 + 1 + n2)))
        stack = min(0.5 * h, FIT * w / (MONO * n1))
        if side >= stack:  # one line: name, a space, the value
            x0 = cx - MONO * side * (n1 + 1 + n2) / 2
            a = (x0 + MONO * side * n1 / 2, y + h / 2 + 0.36 * side, side)
            b = (x0 + MONO * side * (n1 + 1 + n2 / 2), a[1], side)
        else:  # two lines: the value under the name, smaller
            small = min(0.34 * h, FIT * w / (MONO * n2), stack)
            top = y + (h - stack - small * 1.15) / 2
            a, b = (cx, top + 0.76 * stack, stack), (cx, top + stack + 0.95 * small, small)
    else:
        a, b, u = (cx, 0, 0), None, 0.0
    lone = (cx, y + h / 2 + 0.36 * alone, alone)
    nx, ny, nf = (p + (q - p) * min(1.0, 2 * u) for p, q in zip(lone, a))  # the name makes room, then the value shows
    u = max(0.0, 2 * u - 1)
    t = lambda x_, y_, f_, text, col, op=1.0: (
        f'<text x="{_f(x_)}" y="{_f(y_)}" font-family="{LABEL_FONT}" font-weight="500" font-size="{_f(f_)}" '
        f'text-anchor="middle" fill="{look.colours[col]}" stroke="none"' + (f' opacity="{op:.3f}"' if op < 1 else "")
        + f'>{text.replace("&", "&amp;").replace("<", "&lt;")}</text>')
    bg = on if on is not None and on.startswith("#") else _paint_bg(look.colours["paper"], on if on is not None and on != "" else "paper", look)
    ink, hot = _word_colours(bg, look)
    return t(nx, ny, nf, name, ink, name_scale) + (t(*b, value, hot, u * val_scale) if b and u > 0 else "")  # on a recoloured mass: knocked out


def _box_words(
    box: tuple[float, float, float, float],
    text: str,
    op: float,
    look: Look,
    bfill: str,
    fill: str | None = None,
) -> str:
    """A part's value set centred inside its own closed box, with the same inner margin as `_words`."""
    if not text or op <= 0.0:
        return ""
    bx, by, bw, bh = box
    f_sz = min(0.72 * bh, FIT * bw / (MONO * max(len(text), 1)))
    rf = _shape_fill(bfill, look, fill)
    col, _ = _word_colours(_paint_bg(look.colours["paper"], rf, look), look)
    op_s = f' opacity="{op:.3f}"' if op < 1.0 else ""
    esc = text.replace("&", "&amp;").replace("<", "&lt;")
    return (
        f'<text x="{_f(bx + bw / 2)}" y="{_f(by + bh / 2 + 0.36 * f_sz)}" '
        f'font-family="{LABEL_FONT}" font-weight="500" font-size="{_f(f_sz)}" '
        f'text-anchor="middle" fill="{look.colours[col]}" stroke="none"{op_s}>{esc}</text>'
    )


def svg(
    drawing: Drawing,
    shifts: dict[str, Shift],
    look: Look,
    words: tuple[str, str, float] | tuple[str, str, float, float, float] | None = None,
    part_texts: dict[str, tuple[float, float, float, float, str, float, str]] | None = None,
    hide_shapes: dict[str, frozenset[int]] | None = None,
    box_overrides: dict[str, tuple[tuple[int, tuple[float, float, float, float]], ...]] | None = None,
) -> str:
    """The member as an SVG group with each part shifted as given (a pose, or a point between two), and
    `words` (name, value, how far the value is in) set in its label. Coordinates are the drawing's own;
    the caller places `drawing.box`."""
    def part(pid: str, fill: str | None) -> str:
        s = shifts.get(pid, Shift()) if pid else Shift()
        fill, (px, py) = s.fill or fill, drawing.pivots[pid]
        skip = hide_shapes.get(pid, frozenset()) if hide_shapes is not None else frozenset()
        ov = box_overrides.get(pid, ()) if box_overrides is not None else ()
        body = PLACE.sub(lambda m: part(m[1], fill), _hand(drawing, pid, look, fill, skip, ov))
        if words and drawing.label and drawing.label[0] == pid:
            w_name, w_val, w_u = words[0], words[1], words[2]
            w_ns, w_vs = (words[3], words[4]) if len(words) == 5 else (1.0, 1.0)
            body += _words(drawing.label, w_name, w_val, w_u, look, _label_bg(drawing, shifts, look, hide_shapes), w_ns, w_vs)
        if part_texts is not None and pid in part_texts:
            bx, by, bw, bh, ptext, pop, bfill = part_texts[pid]
            body += _box_words((bx, by, bw, bh), ptext, pop, look, bfill, fill)
        t = "" if (s.x, s.y, s.turn, s.scale) == (0, 0, 0, 1) else (
            f' transform="translate({_f(s.x + px)} {_f(s.y + py)}) rotate({_f(s.turn)}) scale({s.scale:.4f}) '
            f'translate({_f(-px)} {_f(-py)})"')
        o = "" if s.opacity >= 1 else f' opacity="{max(0.0, s.opacity):.3f}"'
        return f"<g{t}{o}>{body}</g>" if pid else body
    return (f'<g fill="none" stroke="{look.colours["ink"]}" stroke-width="{_f(look.stroke)}" stroke-linejoin="round" '
            f'stroke-linecap="round">{part("", None)}</g>')


def drawn_for(lk: Look) -> str:
    """The first line of a drawing's text, saying the manner it was drawn in (a comment to the notation)."""
    return f"# drawn for: {lk.manner or 'plain'}\n"


def brief(member: story.Member, plan: story.Plan, lk: Look | None = None) -> str:
    """The message that goes with prompts/drawing.md for one member, in the film's manner."""
    W, H = CANVAS.get(member.size, CANVAS["medium"])
    lk = lk or look(plan)
    size = {"small": "small: it is shown small beside the others, so draw it plain, with few bold details",
            "wide": "wide: it spans the stage, a long row"}.get(member.size, "medium")
    others = [f"{m.id} ({m.stands_for})" for m in plan.cast.values() if m.id != member.id]
    seen = "" if lk.manner else f" Look: {plan.look}."  # a direction's manner speaks for itself
    return (f"Film: {plan.title}.{seen}\nWhat the film shows: {plan.rule} Worked example: {plan.example}\n"
            f"Canvas {W}x{H}, size {size}. Keep everything inside 10..{W - 10} across and 10..{H - 10} down.\n"
            f"Brief: {member.id}: {member.stands_for}.\nParts: {', '.join(member.parts)}.\nPoses: {'; '.join(member.poses)}.\n"
            + (f"The other members, which may land in your parts: {'; '.join(others)}.\n" if others else "")
            + MANNERS[lk.manner] + "\n")
