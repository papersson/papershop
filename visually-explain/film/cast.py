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
from dataclasses import dataclass

import numpy as np

from . import story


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


TOKENS = ("ink", "paper", "accent", "accent2", "muted")
CANVAS = {"small": (200, 200), "medium": (200, 200), "wide": (320, 160)}  # wide: a row of slots, 2:1
EDGE = 4  # a pose keeps this far inside its canvas, so a round line end is never cut
CELL = 2  # change is counted on 2-unit cells: 100x100 on a square canvas, as the spike's posediff
WEAK = 0.015  # spike: 19% of pose changes altered under 1.5% of the canvas, unseen at thumbnail size
BEHIND = re.compile(r"glow|halo|highlight|shadow|backdrop|background|^bg|aura|shine|underlay")
DROP = {"text", "tspan", "style", "filter", "gradient", "font", "image", "use"}  # forbidden: dropped, not refused
PLACE = re.compile(r'<g data-part="([^"]*)"/>')  # where a nested part sits in its holder's fragment
NUM = re.compile(r"-?\d*\.?\d+(?:e[-+]?\d+)?")
STYLE = re.compile(r"\w+=\S+|thin|thick|dash")


def _f(v: float) -> str:
    v = round(float(v), 2)
    return str(int(v)) if v == int(v) else str(v)


# The notation -------------------------------------------------------------------------------------

def _catmull(p, closed):
    n, d = len(p), f"M{_f(p[0][0])} {_f(p[0][1])}"
    at = (lambda i: p[i % n]) if closed else (lambda i: p[max(0, min(n - 1, i))])
    for i in range(n if closed else n - 1):
        a, b, c, e = at(i - 1), at(i), at(i + 1), at(i + 2)
        d += " C" + " ".join(map(_f, (b[0] + (c[0] - a[0]) / 6, b[1] + (c[1] - a[1]) / 6,
                                      c[0] - (e[0] - b[0]) / 6, c[1] - (e[1] - b[1]) / 6, c[0], c[1])))
    return d + (" Z" if closed else "")


def _flatten(d: str) -> list:
    """Raw path data to polylines through its points and control points: near enough to measure."""
    out, pts, cur, start = [], [], np.zeros(2), np.zeros(2)
    for cmd, args in re.findall(r"([A-Za-z])([^A-Za-z]*)", d):
        a, up, rel = [float(v) for v in NUM.findall(args)], cmd.upper(), cmd.islower()
        if up == "Z":
            out, pts, cur = out + [(np.array(pts or [cur]), True)], [], start
            continue
        if up in "HV":
            a = [v for h in a for v in ((h, 0 if rel else cur[1]) if up == "H" else (0 if rel else cur[0], h))]
        if up == "A":
            a = [v for i in range(0, len(a) - 6, 7) for v in a[i + 5:i + 7]]
        g = {"C": 3, "S": 2, "Q": 2}.get(up, 1)  # a relative curve's points all count from where it starts
        for i in range(0, len(a) - 2 * g + 1, 2 * g):
            group = [np.array(a[i + j:i + j + 2]) + (cur if rel else 0) for j in range(0, 2 * g, 2)]
            if up == "M" and i == 0:
                out, pts, start = out + ([(np.array(pts), False)] if len(pts) > 1 else []), [], group[0]
            pts += group
            cur = group[-1]
    return out + ([(np.array(pts), False)] if len(pts) > 1 else [])


def _shape(kind: str, args: str) -> tuple[str, list] | None:
    """One notation line to (its element, polylines), or None when it does not parse."""
    words = args.split()
    nums = [float(w) for w in words if NUM.fullmatch(w)]
    try:
        if kind == "rect":
            x, y, w, h = nums[:4]
            r = next((min(float(v[1:]), w / 2, h / 2) for v in words if re.fullmatch("r" + NUM.pattern, v)), 0)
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
            lines = [(p, closed)]  # a smooth curve passes through its points: they measure it
        elif kind == "path":
            d = " ".join(w for w in words if not STYLE.fullmatch(w))
            el, lines = f'<path d="{d}"', _flatten(d)
            if not lines:
                return None
        elif kind == "arc":
            cx, cy, r, a0, a1 = nums[:5]
            a = np.radians(np.linspace(a0, a1, 24))
            p = np.c_[cx + r * np.cos(a), cy + r * np.sin(a)]
            el = (f'<path d="M{_f(p[0][0])} {_f(p[0][1])} A{_f(r)} {_f(r)} 0 {int(abs(a1 - a0) % 360 > 180)} '
                  f'{int(a1 > a0)} {_f(p[-1][0])} {_f(p[-1][1])}"')
            lines = [(p, False)]
        else:
            return None
    except (ValueError, IndexError):
        return None
    for w in words:  # style: tokens only; anything else a drawer wrote is repaired or dropped
        k, _, v = w.partition("=")
        if k in ("f", "fill", "s", "stroke"):
            name = "fill" if k[0] == "f" else "stroke"
            el += f' {name}="{v if v in TOKENS or v == "none" else ("muted" if name == "fill" else "ink")}"'
        elif w in ("thin", "thick"):
            el += f' class="{w}"'
        elif w == "dash":
            el += ' stroke-dasharray="6 6"'
    return el, lines


def _samples(el: str, lines: list, m: np.ndarray) -> list[tuple[np.ndarray, str]]:
    """Points along a shape's line, in its stroke's token, and inside it, in its fill's: what a pose shows."""
    fill, stroke = re.search(r'fill="(\w+)"', el), re.search(r'stroke="(\w+)"', el)
    out, edge = [], []
    for p, closed in lines:
        p = np.vstack([p, p[:1]]) if closed else p
        edge += [a + (b - a) * np.linspace(0, 1, max(2, int(np.hypot(*(b - a)) / 1.5)))[:, None] for a, b in zip(p, p[1:])]
    if fill and fill[1] != "none" and any(c for _, c in lines):
        every = np.vstack([p for p, _ in lines])
        gx, gy = np.meshgrid(*(np.arange(lo, hi, CELL) for lo, hi in zip(every.min(0), every.max(0))))
        g, inside = np.c_[gx.ravel(), gy.ravel()], np.zeros(gx.size, bool)
        for p, closed in [(p, c) for p, c in lines if c]:  # even-odd, over every closed outline
            for (x0, y0), (x1, y1) in zip(p, np.roll(p, -1, 0)):
                inside ^= ((y0 > g[:, 1]) != (y1 > g[:, 1])) & (g[:, 0] < x0 + (g[:, 1] - y0) * (x1 - x0) / ((y1 - y0) or 1e-9))
        out.append((g[inside], fill[1]))
    if edge and not (stroke and stroke[1] == "none"):
        out.append((np.vstack(edge), stroke[1] if stroke else "ink"))
    return [(p @ m[:2, :2].T + m[:2, 2], t) for p, t in out if len(p)]


def _matrix(s: Shift, pivot) -> np.ndarray:
    (px, py), a = pivot, math.radians(s.turn)
    c, n = math.cos(a) * s.scale, math.sin(a) * s.scale
    return np.array([[c, -n, s.x + px - c * px + n * py], [n, c, s.y + py - n * px - c * py], [0, 0, 1]])


def parse_drawing(text: str, member: story.Member) -> Drawing:
    """A drawer's answer for this member, with what code enforces applied, or a story.Refusal.
    A refusal for a pose that changes too little carries the compiled drawing as `.drawing`, so a
    second answer that still does it can be used."""
    W, H = CANVAS.get(member.size, CANVAS["medium"])
    items, pivots, nesting, hidden, raw, stack = {"": []}, {"": (W / 2, H / 2)}, {}, set(), {}, [""]
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        head, _, args = line.partition(" ")
        if not line or line.startswith(("```", "#", "<")) or line.endswith(":") or head in DROP:
            continue
        if head == "pose":
            segs = [s.split() for s in args.split("|")]
            change = raw.setdefault(segs[0][0] if segs[0] else "", {})
            for part, *kvs in [s for s in segs[1:] if s]:
                for k, _, v in (kv.partition("=") for kv in kvs):
                    if k in ("f", "s") and v in TOKENS:  # a recolour, by fill or by stroke
                        change.setdefault(part, {})["fill"] = v
                    elif k in ("x", "y", "r", "s", "o") and NUM.fullmatch(v):
                        change.setdefault(part, {})[k] = float(v)
        elif head == "part":
            w = args.split()
            try:
                pid, pivot = w[0], (float(w[w.index("pivot") + 1]), float(w[w.index("pivot") + 2]))
            except (IndexError, ValueError):
                raise story.Refusal(n, f"a part needs an id and a pivot: part ID pivot X Y; got {line!r}")
            if pid not in items:  # a part opened again goes on where it was left
                items[stack[-1]].append(("part", pid))
                items[pid], pivots[pid], nesting[pid] = [], pivot, stack[-1]
            hidden |= {pid} if "hidden" in w else set()
            stack.append(pid)
        elif head == "end":
            stack = stack[:-1] or [""]
        else:
            copies = [np.eye(3)]
            while m := re.match(r"(rep|ring)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*(.*)", line):
                try:
                    k, a, b = int(m[2]), float(m[3]), float(m[4])
                except ValueError:
                    raise story.Refusal(n, f"{m[1]} N A B <command>: N whole, A and B numbers; got {line!r}")
                line, head, args = f"{m[5]} {m[6]}", m[5], m[6]
                copies = [c @ _matrix(Shift(x=i * a, y=i * b) if m[1] == "rep" else Shift(turn=360 * i / k), (a, b))
                          for c in copies for i in range(max(1, min(k, 72)))]
            shape = _shape(head, args)
            if shape is None and not re.search(r"\d", line):
                continue  # a sentence of prose among the commands: nothing to draw, nothing lost
            if shape is None:
                raise story.Refusal(n, f"cannot read {line!r}: see the drawing format")
            for c in copies:
                t = "" if (c == np.eye(3)).all() else ' transform="matrix(%s)"' % " ".join(
                    _f(v) for v in (c[0, 0], c[1, 0], c[0, 1], c[1, 1], c[0, 2], c[1, 2]))
                items[stack[-1]].append((f"{shape[0]}{t}/>", _samples(shape[0], shape[1], c)))
    for what, have, how in (("parts", items, "part ID pivot X Y ... end"), ("poses", raw, "pose NAME | PART ...")):
        missing = [p for p in getattr(member, what) if p not in have]
        if missing:
            raise story.Refusal(0, f"{what} {', '.join(missing)} missing: write each as {how}")
    for pid in [p for p in items if p and BEHIND.search(p)]:  # backgrounds, highlights, glows: behind
        holder = items[nesting[pid]]
        holder.insert(0, holder.pop(holder.index(("part", pid))))
    poses, grids, lo, hi = {}, {}, np.array([W, H], float), np.zeros(2)
    for name in member.poses:
        given = {p: c for p, c in raw[name].items() if p in items}
        poses[name] = {p: Shift(c.get("x", 0.0), c.get("y", 0.0), c.get("r", 0.0), c.get("s", 1.0),
                                c.get("o", 0.0 if p in hidden else 1.0), c.get("fill")) for p, c in given.items()}
        poses[name].update({p: Shift(opacity=0.0) for p in hidden if p not in given})
        _clamp(poses[name], items, pivots, W, H)
        pts, toks = _paint(items, pivots, poses[name], "")
        grids[name] = _grid(pts, toks, W, H)
        lo, hi = (np.minimum(lo, pts.min(0)), np.maximum(hi, pts.max(0))) if len(pts) else (lo, hi)
    pad = 3  # half the thickest line a look draws, so the box holds the stroke too
    box = tuple(float(v) for v in (lo[0] - pad, lo[1] - pad, max(1, hi[0] - lo[0]) + 2 * pad, max(1, hi[1] - lo[1]) + 2 * pad))
    frags = {p: "".join(f'<g data-part="{i[1]}"/>' if i[0] == "part" else i[0] for i in its) for p, its in items.items()}
    drawing = Drawing(member.id, box, frags, pivots, nesting, poses)
    weak = [f"{b} changes {np.mean(grids[a] != grids[b]):.1%} of the canvas from {a}"
            for a, b in zip(member.poses, member.poses[1:]) if np.mean(grids[a] != grids[b]) < WEAK]
    if weak:
        refusal = story.Refusal(0, "; ".join(weak) + ": make each pose's change visible at thumbnail size")
        refusal.drawing = drawing
        raise refusal
    return drawing


def _paint(items, pivots, shifts, pid, m=np.eye(3), opacity=1.0, fill=None, only=None, keep=True):
    """The samples of a part and what it holds (or only of `only` within it) under a pose, back to
    front, as (points, token numbers)."""
    s = shifts.get(pid, Shift()) if pid else Shift()
    m, opacity, fill = m @ _matrix(s, pivots[pid]), opacity * s.opacity, s.fill or fill
    pts, toks = [np.zeros((0, 2))], [np.zeros(0, int)]
    for it in items[pid]:
        if it[0] == "part":
            p, t = _paint(items, pivots, shifts, it[1], m, opacity, fill, only, keep or it[1] == only)
            pts.append(p), toks.append(t)
        elif opacity >= 0.5 and keep:
            for p, tok in it[1]:
                tok = fill if fill and tok not in ("paper", "none") else tok
                pts.append(p @ m[:2, :2].T + m[:2, 2]), toks.append(np.full(len(p), TOKENS.index(tok) + 1 if tok in TOKENS else 0))
    return np.vstack(pts), np.concatenate(toks)


def _grid(pts, toks, W, H):
    g = np.zeros((H // CELL + 1, W // CELL + 1), int)
    ok = (pts[:, 0] >= 0) & (pts[:, 1] >= 0) & (pts[:, 0] <= W) & (pts[:, 1] <= H)
    iy, ix = (pts[ok, 1] // CELL).astype(int), (pts[ok, 0] // CELL).astype(int)
    for dy, dx in ((0, 0), (0, 1), (1, 0), (1, 1)):  # a sample covers 2x2 cells, as a line about 4 wide does
        g[np.minimum(iy + dy, g.shape[0] - 1), np.minimum(ix + dx, g.shape[1] - 1)] = toks[ok]  # later paint over
    return g


def _clamp(shifts, items, pivots, W, H):
    """Each moved part, outermost first, nudged (and shrunk if it must) until its pose sits inside the
    canvas. A nudge is in the part's own frame, so a part inside a turned one may take a second try."""
    room = np.array([W - 2 * EDGE, H - 2 * EDGE])
    for pid in [p for p in items if p in shifts]:
        for _ in range(3):
            s = shifts[pid]
            pts, _ = _paint(items, pivots, shifts, "", only=pid, keep=False)
            if (s.x, s.y, s.turn, s.scale) == (0, 0, 0, 1) or not len(pts):
                break
            lo, hi = pts.min(0), pts.max(0)
            k = min(1.0, *(room / np.maximum(hi - lo, 1e-9)))
            dx = max(0, EDGE - lo[0]) - max(0, hi[0] - (W - EDGE))
            dy = max(0, EDGE - lo[1]) - max(0, hi[1] - (H - EDGE))
            if k >= 1 and abs(dx) < 0.01 and abs(dy) < 0.01:
                break
            shifts[pid] = Shift(float(s.x + dx), float(s.y + dy), s.turn, float(s.scale * k), s.opacity, s.fill)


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
THIN, THICK = ("fine", "thin", "precise", "delicate", "technical", "blueprint", "detail"), ("bold", "chunky", "heavy", "toy", "thick", "poster")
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


def _mix(a: str, b: str, u: float) -> str:
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * (1 - u) + int(b[i:i + 2], 16) * u):02X}" for i in (1, 3, 5))


def look(plan: story.Plan) -> Look:
    """The film's palette and hand from its look words, with a seed from the title for what the words
    leave open. Ground, ink and muted keep the old Studio's calm dark theme (#0F1318, #E6EBF0), tinted
    toward the film's hue; the two accents and the hand are the film's own."""
    words = re.findall(r"[a-z]+", plan.look.lower())
    seed = int(hashlib.sha256(f"{plan.title}\n{plan.look}".encode()).hexdigest()[:8], 16)
    rnd = random.Random(seed)
    has = lambda stems: any(w.startswith(stems) for w in words)
    first = lambda table, other: next((v for w in words for stems, v in table if w.startswith(stems)), other)
    hue = first(HUES, rnd.choice((70, 235, 150, 305, 30))) + rnd.uniform(-14, 14)
    hue2 = hue + rnd.choice((-150, -110, 110, 150, 180))  # far enough round the wheel to mean something else
    colours = {"paper": _oklch(0.19, 0.018, hue), "ink": _oklch(0.94, 0.012, hue), "muted": _oklch(0.52, 0.035, hue),
               "accent": _oklch(rnd.uniform(0.76, 0.84), 0.15, hue), "accent2": _oklch(rnd.uniform(0.70, 0.78), 0.13, hue2)}
    return Look(colours=colours, stroke=2.2 if has(THIN) else 6.0 if has(THICK) else round(rnd.uniform(3.2, 4.6), 1),
                seed=seed, fill=first(FILL, rnd.choice(("solid", "flat", "line"))),
                corner=0.3 if has(SHARP) else 2.2 if has(ROUND) else round(rnd.uniform(0.7, 1.4), 2),
                wobble=0.0 if has(RULED) else 1.0 if has(HAND) else round(rnd.uniform(0, 0.35), 2),
                shadow=4.0 if has(PRINT) else (3.0 if rnd.random() < 0.25 else 0.0))


# Drawing it ---------------------------------------------------------------------------------------

_HANDED: dict = {}


def _hand(drawing: Drawing, pid: str, look: Look, fill: str | None) -> str:
    """A part's own shapes in the film's colours and hand. The same all film long, so made once."""
    key = (drawing.member, pid, drawing.parts[pid], repr(look), fill)
    if key in _HANDED:
        return _HANDED[key]
    col, rnd, out = look.colours, random.Random(f"{look.seed}:{drawing.member}:{pid}"), []
    jig = lambda m: _f(float(m[0]) + rnd.gauss(0, 0.8 * look.wobble))
    el = lambda tag, at: f"<{tag} " + " ".join(f'{k}="{v}"' for k, v in at.items()) + "/>"
    for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", drawing.parts[pid]):
        at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
        if "data-part" in at:
            out.append(el(tag, at))
            continue
        f, s = at.get("fill", "none"), at.get("stroke")
        f, s = (fill, s) if fill and f not in ("none", "paper") else (f, fill if fill and f == "none" and s != "paper" else s)
        mass = f not in ("none", "paper")
        if look.fill == "flat" and mass and s is None:
            s = "none"
        elif look.fill == "line" and mass:
            at["fill-opacity"], s = "0.22", s or f
        at["fill"], cls = col.get(f, "none"), at.pop("class", "")
        at.update({"stroke": col.get(s, "none")} if s else {})
        width = look.stroke * {"thin": 0.55, "thick": 1.6}.get(cls, 1.0) * (1 + look.wobble * rnd.uniform(-0.3, 0.3))
        at.update({"stroke-width": _f(width)} if cls or look.wobble else {})
        if tag == "rect":
            w, h = float(at["width"]), float(at["height"])
            at["rx"] = _f(min(w / 2, h / 2, float(at.get("rx", 0)) * look.corner + max(0, look.corner - 1) * 3))
            if look.wobble:  # set down a touch off true, about its own centre
                at["transform"] = (at.get("transform", "") + f" rotate({_f(rnd.gauss(0, 0.8 * look.wobble))} "
                                   f"{_f(float(at['x']) + w / 2)} {_f(float(at['y']) + h / 2)})").strip()
        for k in ("points", "d") if look.wobble else ():  # a hand's unevenness (arc flags are left alone)
            if k in at and not re.search(r"[Aa]", at[k]):
                at[k] = NUM.sub(jig, at[k])
        if look.shadow and mass:
            plate = {k: v for k, v in at.items() if k not in ("fill-opacity", "stroke")}
            out.append(el(tag, plate | {"fill": _mix(col["paper"], col["muted"], 0.55), "stroke": "none", "transform":
                       f"translate({_f(look.shadow)} {_f(look.shadow)}) {at.get('transform', '')}".strip()}))
        out.append(el(tag, at))
        if look.wobble >= 0.6 and at.get("stroke") != "none":  # a sketcher's second pass, a little off the first
            again = at | {"fill": "none", "stroke-width": _f(width * 0.5), "stroke-opacity": "0.6"}
            for k in ("points", "d"):
                if k in again and not re.search(r"[Aa]", again[k]):
                    again[k] = NUM.sub(jig, again[k])
            if tag in ("rect", "ellipse"):
                again["transform"] = f"{again.get('transform', '')} translate({_f(rnd.gauss(0, 1.2))} {_f(rnd.gauss(0, 1.2))})".strip()
            out.append(el(tag, again))
    _HANDED[key] = "".join(out)
    return _HANDED[key]


def svg(drawing: Drawing, shifts: dict[str, Shift], look: Look) -> str:
    """The member as an SVG group with each part shifted as given (a pose, or a point between two).
    Coordinates are the drawing's own; the caller places `drawing.box`."""
    def part(pid: str, fill: str | None) -> str:
        s = shifts.get(pid, Shift()) if pid else Shift()
        fill, (px, py) = s.fill or fill, drawing.pivots[pid]
        body = PLACE.sub(lambda m: part(m[1], fill), _hand(drawing, pid, look, fill))
        t = "" if (s.x, s.y, s.turn, s.scale) == (0, 0, 0, 1) else (
            f' transform="translate({_f(s.x + px)} {_f(s.y + py)}) rotate({_f(s.turn)}) scale({s.scale:.4f}) '
            f'translate({_f(-px)} {_f(-py)})"')
        o = "" if s.opacity >= 1 else f' opacity="{max(0.0, s.opacity):.3f}"'
        return f"<g{t}{o}>{body}</g>" if pid else body
    return (f'<g fill="none" stroke="{look.colours["ink"]}" stroke-width="{_f(look.stroke)}" stroke-linejoin="round" '
            f'stroke-linecap="round">{part("", None)}</g>')


def brief(member: story.Member, plan: story.Plan) -> str:
    """The message that goes with prompts/drawing.md for one member."""
    W, H = CANVAS.get(member.size, CANVAS["medium"])
    size = {"small": "small: it is shown small beside the others, so draw it plain, with few bold details",
            "wide": "wide: it spans the stage, a long row"}.get(member.size, "medium")
    others = [f"{m.id} ({m.stands_for})" for m in plan.cast.values() if m.id != member.id]
    return (f"Film: {plan.title}. Look: {plan.look}.\nWhat the film shows: {plan.rule} Example: {plan.example}\n"
            f"Canvas {W}x{H}, size {size}. Keep everything inside 10..{W - 10} across and 10..{H - 10} down.\n"
            f"Brief: {member.id}: {member.stands_for}.\nParts: {', '.join(member.parts)}.\nPoses: {'; '.join(member.poses)}.\n"
            + (f"The other members, which may come to rest in your parts: {'; '.join(others)}.\n" if others else ""))
