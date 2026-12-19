"""Figures: a picture built for one idea, as one full-frame SVG with named parts that a chapter speaks to.

A figure is a cast member whose drawing is the whole frame (DESIGN.md, "Figures"). Its drawing is
`cast/<id>.svg` in the film's folder: 1920x1080, colours by the film's names, type in Geist or Geist
Mono, parts named by `id`, some hidden at first (`data-hidden`), some lines drawn along their length
(`data-draw`), and places a part can go to (`data-place`). A chapter's `>` lines say what happens to the
parts; every coordinate stays in the drawing. This module reads a drawing, reads a figure's `>` lines,
and keeps the state a figure is in after each sentence, so the parser can refuse what would be wrong at
the end of one. The pictures' module `pictures/figure.py` puts the same changes on the clock.

What this module does not measure, it refuses: every element and attribute a drawing may hold is listed
below (ALLOWED), and anything else is sent back with what to write instead.
"""
from __future__ import annotations

import difflib
import math
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, NoReturn, assert_never, overload
from xml.parsers import expat

from . import cast, direction, icons, screens, story
from .direction import (
    Colour,
    DiagramId,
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
    PlaceName,
    Pose,
    SceneCue,
    Show,
    Tint,
    Type,
    Write,
)

if TYPE_CHECKING:
    from .scene import Scene

W, H = 1920, 1080
VERBS = ("show", "hide", "quiet", "look", "draw", "move", "tint", "write")
SLOW = "slowly"  # the one pace word: the stage doubles the change's time
LOOK_MOST = 3  # parts a look holds at full strength. The three invented figures look at two at most; at rest
               # they show 13 parts at once at full strength, so no number limits a figure that is not looking
FONTS = {"Geist": "Geist-SemiBold.otf", "Geist Mono": "GeistMono-Regular.otf"}  # all the rasteriser has
ASCENT, DESCENT = 0.72, 0.22  # of a font's size, a line of type's box above and below its baseline: Geist's
                              # capitals reach 0.70, its descenders 0.20
SLACK = 2.0  # px: a text this close to the frame's edge or another text's still clears it
BIG = 10_000  # px: a number further out than this is a mistake
MOST_ELEMENTS, MOST_DEPTH = 400, 24  # the invented figures hold 40 to 70 elements, 4 deep; 391 (a grid of labelled
                                     # cells) cost 1.7 s to parse, 1.4 s a state check (one a sentence) and 0.12 s a
                                     # frame's SVG, at load 50: a chapter is checked in about 15 s
CARD_FONT = 80  # px of a card's one line, Geist SemiBold: twice the value pills, read at a glance
CARD_WIDTH = 0.88 * W  # the safe width (stage.SAFE): a card's line fits inside it, or is refused
CARD_WORDS = 8  # a card is a heading, not a sentence: read in two seconds without a voice
META_FLOOR = 28  # px at 1080p for secondary/muted annotations in modern 48 px figures (restores ~2x hierarchy)
UI_META_FLOOR = 20  # px at 1080p for quiet metadata/eyebrows on calibrated matte UI surfaces
UI_LABEL_FLOOR = 26  # px at 1080p for row/body labels on calibrated matte UI surfaces (hero >= 44 px)
CONTACT_SOUNDS = frozenset({"click", "enter", "slide", "lock", "stamp", "sever", "sweep", "fault", "anomaly"})
CONTACT_EMPHASES = frozenset({"subtle", "normal", "strong"})


def _valid_contact_sound(raw: str | None) -> bool:
    if raw is None:
        return False
    kind, sep, emph = raw.partition(":")
    return kind in CONTACT_SOUNDS and (not sep or emph in CONTACT_EMPHASES)

# Every element a drawing may hold, and every attribute on it. Shapes take the presentation attributes the
# rasteriser draws and the measure reads; a text takes only what its box is measured from; a group above a
# text takes what a text inherits and the measure reads.
SHAPE = {"id", "fill", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap", "stroke-linejoin",
         "stroke-miterlimit", "fill-opacity", "stroke-opacity", "opacity", "fill-rule", "transform", "marker-start",
         "marker-mid", "marker-end", "clip-path", "mask", "data-hidden", "data-quiet", "data-draw", "data-place",
         "data-sound"}
TEXTS = {"id", "x", "y", "font-family", "font-size", "font-weight", "text-anchor", "fill", "opacity", "transform",
         "data-hidden", "data-quiet", "data-role", "data-sound"}
GROUP = SHAPE - {"data-draw", "data-place"} | {"font-family", "font-size", "font-weight", "text-anchor", "data-app"}
ALLOWED = {
    "svg": {"xmlns", "xmlns:xlink", "viewBox", "width", "height", "version"},
    "g": GROUP, "text": TEXTS, "title": set(), "desc": set(), "defs": {"id"},
    "rect": SHAPE | {"x", "y", "width", "height", "rx", "ry"}, "circle": SHAPE | {"cx", "cy", "r"},
    "ellipse": SHAPE | {"cx", "cy", "rx", "ry"}, "line": SHAPE | {"x1", "y1", "x2", "y2"},
    "polyline": SHAPE | {"points"}, "polygon": SHAPE | {"points"}, "path": SHAPE | {"d"},
    "marker": {"id", "viewBox", "refX", "refY", "markerWidth", "markerHeight", "orient", "markerUnits"},
    "clipPath": {"id", "clipPathUnits"},
    "mask": {"id", "maskUnits", "maskContentUnits", "x", "y", "width", "height"},
}
SHAPES = {"rect", "circle", "ellipse", "line", "polyline", "polygon", "path"}
DEFS = {"defs", "marker", "clipPath", "mask"}
_SATURATED_TOKENS = frozenset({"accent", "warn", "positive", "caution", *cast.HUE_NAMES})
_SLOP_SEPARATOR_RE = re.compile(r"\s\u00b7|\u00b7\s|\u2014")
TAG_WHY = {"image": "an <image> brings a file from outside the drawing; draw it",
           "script": "a script can make the same drawing give other frames",
           "style": "a style sheet can bring fonts and files from outside; write each attribute on its element",
           "use": "<use> draws a copy the runtime cannot measure or speak to; draw the element again",
           "tspan": "a <tspan> cannot be measured or written to; one <text> is one line of one style (Geist has the "
                    "Unicode subscripts and superscripts: H₂O, x²)",
           "svg": "an <svg> inside the drawing is clipped by rules the measure does not read; use a <g>",
           "linearGradient": "gradients and glows are disallowed; use flat stepped surface tokens (surface, surface2, surface3) and a 1px ring stroke instead",
           "radialGradient": "gradients and glows are disallowed; use flat stepped surface tokens (surface, surface2, surface3) and a 1px ring stroke instead",
           "stop": "gradients and glows are disallowed; use flat stepped surface tokens (surface, surface2, surface3) and a 1px ring stroke instead",
           "filter": "filters and glows are disallowed; use flat stepped surface tokens (surface, surface2, surface3) and a 1px ring stroke instead",
           **dict.fromkeys(("animate", "animateTransform", "animateMotion", "set"), "motion is the chapter's: say it with a '>' line")}
WHY = {"style": "write each property as its own attribute (fill=\"ink\")", "class": "write each property as its own attribute",
       "letter-spacing": "set the words as they are; spaced letters are not measured",
       "word-spacing": "set the words with single spaces", "xml:space": "write the words with single spaces",
       "dx": "put the offset into x", "dy": "put the offset into y", "rotate": "set the words level",
       "textLength": "set the words at their own width", "lengthAdjust": "set the words at their own width",
       "writing-mode": "set the words level, left to right", "direction": "set the words left to right",
       "font-style": "Geist has no italic", "font-variant": "write the capitals you want",
       "stroke": "a text is filled, not outlined", "display": "use data-hidden, and show it by name",
       "visibility": "use data-hidden, and show it by name", "clip-path": "a text is shown whole, never clipped",
       "mask": "a text is shown whole, never masked", "filter": "filters differ by renderer; draw the effect"}
BASELINE = {"middle": 0.36, "central": 0.36, "hanging": 0.72, "text-before-edge": 0.72, "text-top": 0.72,
            "mathematical": 0.36, "alphabetic": 0.0, "auto": 0.0}  # how far below y a baseline lies, in ems
TRANSFORM = re.compile(r"\s*(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)\s*,?")
NUMBER = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?(?:px)?$")
type Matrix = tuple[float, float, float, float, float, float]
type Point = tuple[float, float]
type Box = tuple[float, float, float, float]
type Ring = tuple[list[Point], bool]
type Placement = tuple[float, float, float]

I: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mul(m: Matrix, n: Matrix) -> Matrix:
    """m after n, as SVG's matrix(a b c d e f)."""
    a, b, c, d, e, f = m
    return (a * n[0] + c * n[1], b * n[0] + d * n[1], a * n[2] + c * n[3], b * n[2] + d * n[3],
            a * n[4] + c * n[5] + e, b * n[4] + d * n[5] + f)


def at(m: Matrix, x: float, y: float) -> Point:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def inverse(m: Matrix) -> Matrix:
    a, b, c, d, e, f = m
    det = a * d - b * c
    return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


def scale_of(m: Matrix) -> float:
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))


def fit(part_box: Box, place_box: Box) -> Placement:
    """(x, y, s): a part's box centred in a place's, as large as the place holds."""
    bx, by, bw, bh = part_box
    px, py, pw, ph = place_box
    return (px + pw / 2, py + ph / 2, min(pw / max(bw, 1e-9), ph / max(bh, 1e-9)))


def overlap(p: Box, q: Box, slack: float = SLACK) -> bool:
    return p[0] + slack < q[0] + q[2] and q[0] + slack < p[0] + p[2] and p[1] + slack < q[1] + q[3] and q[1] + slack < p[1] + p[3]


@dataclass(eq=False)
class Node:
    tag: str
    attrs: dict[str, str]
    line: int
    parent: Node | None = None
    children: list[Node] = field(default_factory=list)
    text: str = ""

    @overload
    def get(self, k: str, default: str) -> str: ...
    @overload
    def get(self, k: str, default: None = None) -> str | None: ...
    def get(self, k: str, default: str | None = None) -> str | None:
        return self.attrs.get(k, default)

    @overload
    def inherited(self, k: str, default: str) -> str: ...
    @overload
    def inherited(self, k: str, default: None = None) -> str | None: ...
    def inherited(self, k: str, default: str | None = None) -> str | None:
        n: Node | None = self
        while n is not None:
            if k in n.attrs:
                return n.attrs[k]
            n = n.parent
        return default

    def ancestors(self) -> Iterator[Node]:
        n = self.parent
        while n is not None:
            yield n
            n = n.parent

    def walk(self) -> Iterator[Node]:
        stack: list[Node] = [self]
        while stack:
            n = stack.pop()
            yield n
            stack.extend(reversed(n.children))


@dataclass(eq=False)
class Figure:
    id: str
    stands_for: str
    source: str  # the drawing as written: what the cache key holds
    root: Node
    parts: dict[str, Node]  # id -> Node, in the drawing's order
    places: dict[str, Node]  # id -> its <rect> Node
    drawn: dict[str, float]  # id -> the line's length in its own units, for the lines drawn along their length
    hidden: tuple[str, ...]  # parts that start hidden
    texts: tuple[Node, ...]  # every <text> Node, in order
    painted: tuple[Node, ...]  # every shape and text, in the order they are drawn
    matrix: dict[Node, Matrix] = field(default_factory=dict)  # Node -> its absolute matrix as drawn
    local: dict[Node, list[Point]] = field(default_factory=dict)  # shape Node -> its outline's points in its own units
    rings: dict[Node, list[Ring]] = field(default_factory=dict)  # shape Node -> its outlines, (points, closed), in its own units
    quiet: tuple[str, ...] = ()  # parts that start quiet
    on_paper: frozenset[Node] = frozenset()  # texts drawn on no shape: set in the look's colour for their role
    stand_ins: frozenset[str] = frozenset()  # parts not drawn yet (stubbed): never named to a writer as the figure's
    sounds: dict[str, str] = field(default_factory=dict)  # part id -> "click" | "enter" (curated CC0 contact sound)
    scene: Scene | None = None  # procedural Python scene (`cast/<id>.py`), when backed by code instead of static SVG

    def part_of(self, node: Node) -> str | None:
        """The innermost part a node is in, itself if it is one."""
        return next((pid for n in [node, *node.ancestors()] if (pid := n.get("id")) is not None and pid in self.parts), None)


def from_scene(sc: Scene) -> Figure:
    """Wrap a validated procedural Python `scene.Scene` as a `Figure` for plan, chapter, and stage integration."""
    root = Node("svg", {"viewBox": f"0 0 {W} {H}", "width": str(W), "height": str(H)}, 1)
    return Figure(
        id=sc.id,
        stands_for=sc.stands_for,
        source=sc.source,
        root=root,
        parts={},
        places={},
        drawn={},
        hidden=(),
        texts=(),
        painted=(),
        scene=sc,
    )


def refuse(fid: str, line: int, id: str, why: str) -> NoReturn:
    raise story.Refusal(line, f"cast/{fid}.svg: {why}", id)


def _tree(text: str, fid: str) -> Node:
    if m := re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        refuse(fid, text[:m.start()].count("\n") + 1, "disallowed_svg", "no DOCTYPE or ENTITY: an entity can bring a file from outside")
    p = expat.ParserCreate()
    stack: list[Node] = []
    top: list[Node] = []
    count = [0]

    def start(tag: str, attrs: dict[str, str]) -> None:
        count[0] += 1
        if count[0] > MOST_ELEMENTS or len(stack) >= MOST_DEPTH:
            refuse(fid, p.CurrentLineNumber, "overfull", f"more than {MOST_ELEMENTS} elements or {MOST_DEPTH} levels deep: a figure is "
                                             "a picture for one idea; draw fewer, flatter groups")
        n = Node(tag, dict(attrs), p.CurrentLineNumber, stack[-1] if stack else None)
        (stack[-1].children if stack else top).append(n)
        stack.append(n)

    def data(s: str) -> None:
        if stack:
            stack[-1].text += s

    def pi(target: str, data_: str) -> None:
        refuse(fid, p.CurrentLineNumber, "disallowed_svg", f"a processing instruction <?{target} …?> can bring a style sheet from outside")

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, lambda tag: stack.pop(), data
    p.ProcessingInstructionHandler = pi
    try:
        p.Parse(text, True)
    except expat.ExpatError as e:
        refuse(fid, e.lineno, "malformed_xml", f"not well-formed XML: {expat.ErrorString(e.code)}")
    return top[0]


def _float(fid: str, n: Node, what: str, v: str) -> float:
    """The one way a drawing's number is read: finite, within BIG, or its line is sent back."""
    if not NUMBER.match(v.strip()) or not abs(x := float(v.strip().removesuffix("px"))) <= BIG:
        refuse(fid, n.line, "malformed_number", f"{what}={v!r}: a number of pixels in the 1920x1080 frame")
    return x


def _num(fid: str, n: Node, k: str, default: float | None = None) -> float:
    v = n.get(k)
    if v is None:
        if default is None:
            refuse(fid, n.line, "missing_attribute", f"<{n.tag}> needs {k}")
        return default
    return _float(fid, n, k, v)


def _transform(fid: str, n: Node) -> Matrix:
    s = n.get("transform", "")
    if TRANSFORM.sub("", s).strip():
        refuse(fid, n.line, "unsupported_transform", f"transform={s!r}: matrix, translate, scale, rotate, skewX or skewY only")
    m = I
    for name, args in TRANSFORM.findall(s):
        v = [_float(fid, n, name, x) for x in re.split(r"[\s,]+", args.strip()) if x]
        k = {"matrix": (6,), "translate": (1, 2), "scale": (1, 2), "rotate": (1, 3), "skewX": (1,), "skewY": (1,)}[name]
        if len(v) not in k:
            refuse(fid, n.line, "unsupported_transform", f"{name} takes {' or '.join(map(str, k))} numbers")
        if name == "matrix":
            t: Matrix = (v[0], v[1], v[2], v[3], v[4], v[5])
        elif name == "translate":
            t = (1.0, 0.0, 0.0, 1.0, v[0], v[1] if len(v) > 1 else 0.0)
        elif name == "scale":
            t = (v[0], 0.0, 0.0, v[1] if len(v) > 1 else v[0], 0.0, 0.0)
        elif name == "rotate":
            a = math.radians(v[0])
            cx, cy = (v[1], v[2]) if len(v) == 3 else (0.0, 0.0)
            t = mul((1.0, 0.0, 0.0, 1.0, cx, cy), mul((math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0.0, 0.0), (1.0, 0.0, 0.0, 1.0, -cx, -cy)))
        else:
            k_ = math.tan(math.radians(v[0]))
            t = (1.0, 0.0, k_, 1.0, 0.0, 0.0) if name == "skewX" else (1.0, k_, 0.0, 1.0, 0.0, 0.0)
        m = mul(m, t)
    if abs(m[0] * m[3] - m[1] * m[2]) < 1e-9:
        refuse(fid, n.line, "unsupported_transform", f"transform={s!r} flattens what it holds to nothing")
    return m


def _rings(fid: str, n: Node) -> list[Ring]:
    """A shape's outlines in its own units, (points, closed): what its area, its line and its length are."""
    if n.tag == "path":
        _points(fid, n)
        parsed = cast._path(n.get("d", ""), n.line)
        assert parsed is not None
        return [([(float(p[0]), float(p[1])) for p in pts], bool(closed)) for pts, closed in parsed[1]]
    return [(_points(fid, n), n.tag not in ("line", "polyline"))]


def _points(fid: str, n: Node) -> list[Point]:
    """A shape's outline as points in its own units: what a box, a length and a place are measured from."""
    t = n.tag
    if t == "rect":
        x, y, w, h = (_num(fid, n, k, 0.0 if k in "xy" else None) for k in ("x", "y", "width", "height"))
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    if t in ("circle", "ellipse"):
        cx, cy = _num(fid, n, "cx", 0.0), _num(fid, n, "cy", 0.0)
        rx = _num(fid, n, "r" if t == "circle" else "rx")
        ry = rx if t == "circle" else _num(fid, n, "ry")
        return [(cx + rx * math.cos(a), cy + ry * math.sin(a)) for a in (i * math.pi / 18 for i in range(36))]
    if t == "line":
        return [(_num(fid, n, "x1", 0.0), _num(fid, n, "y1", 0.0)), (_num(fid, n, "x2", 0.0), _num(fid, n, "y2", 0.0))]
    if t in ("polyline", "polygon"):
        v = [_float(fid, n, "points", x) for x in re.split(r"[\s,]+", n.get("points", "").strip()) if x]
        if len(v) < 4 or len(v) % 2:
            refuse(fid, n.line, "malformed_geometry", f"<{t}> points are pairs of numbers, two pairs at least")
        return list(zip(v[0::2], v[1::2]))
    got = cast._path(n.get("d", ""), n.line) if t == "path" else None
    if got is None:
        refuse(fid, n.line, "malformed_geometry", f"path d={n.get('d', '')[:40]!r} cannot be read; M L H V C S Q T A Z and numbers")
    return [(float(p[0]), float(p[1])) for line, _ in got[1] for p in line]


def length(fid: str, n: Node) -> float:
    """A line's length in its own units, curves flattened: how far `draw` has to go."""
    total = 0.0
    for pts, closed in _rings(fid, n):
        pts = [tuple(p) for p in pts] + ([tuple(pts[0])] if closed else [])
        total += sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    return total


def content(n: Node) -> str:
    return " ".join(n.text.split())


def font_of(n: Node) -> tuple[str, float, int, str]:
    """A text's family, size, weight and anchor, as it inherits them."""
    family = n.inherited("font-family", "Geist").strip().strip("'\"").strip()
    size = float(n.inherited("font-size", "16").strip().removesuffix("px"))
    weight = n.inherited("font-weight", "400").strip()
    return family, size, {"normal": 400, "bold": 700}.get(weight) or int(weight), n.inherited("text-anchor", "start").strip()


ANCHOR = {"start": 0.0, "middle": 0.5, "end": 1.0}


def tracking_for(family: str, size: float) -> float:
    """Size-graded negative tracking (px) for Geist display type; 0 for Geist Mono."""
    if family != "Geist":
        return 0.0
    if size >= 44.0:
        return round(-size * 0.028, 2)
    if size >= 28.0:
        return round(-size * 0.018, 2)
    if size >= 22.0:
        return round(-size * 0.010, 2)
    return 0.0


def text_box(n: Node, m: Matrix, text: str | None = None) -> tuple[Box, float]:
    """A text's box in the frame under the matrix m, measured by Geist's own advances (screens.advance)
    with automatic display tracking (`tracking_for`), and its size there in px."""
    family, size, _, anchor = font_of(n)
    text = content(n) if text is None else text
    tr = tracking_for(family, size)
    w = max(0.0, screens.advance(text, size, family) + max(0, len(text) - 1) * tr)
    x, y = float(n.get("x", "0").removesuffix("px")), float(n.get("y", "0").removesuffix("px"))
    x0 = x - ANCHOR.get(anchor, 0.0) * w
    corners = [at(m, cx, cy) for cx, cy in ((x0, y - ASCENT * size), (x0 + w, y - ASCENT * size),
                                            (x0 + w, y + DESCENT * size), (x0, y + DESCENT * size))]
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)), size * scale_of(m)


def box_of(fig: Figure, nodes: Sequence[Node], matrix: dict[Node, Matrix]) -> Box:
    pts: list[Point] = []
    for n in nodes:
        if n.tag == "text":
            (x, y, w, h), _ = text_box(n, matrix[n])
            pts += [(x, y), (x + w, y + h)]
        elif n in fig.local:
            pts += [at(matrix[n], *p) for p in fig.local[n]]
    if not pts:
        return (0.0, 0.0, 1.0, 1.0)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(max(xs) - min(xs), 1.0), max(max(ys) - min(ys), 1.0))


def missing(text: str, family: str) -> str:
    """The characters of a text the font it is set in cannot draw."""
    have = screens._advances(FONTS.get(family, FONTS["Geist"]))
    return "".join(dict.fromkeys(ch for ch in text if ord(ch) not in have and not ch.isspace()))


def _attrs(fid: str, n: Node, app: str | None, holds_text: bool) -> None:
    """Each attribute of n is one the measure reads, or it is refused with what to write instead."""
    allowed = ALLOWED[n.tag] - ({"clip-path", "mask"} if holds_text else set())
    for k, v in n.attrs.items():
        if k == "dominant-baseline" and n.tag == "text" and v.strip() in BASELINE:
            y = _num(fid, n, "y", 0.0) + BASELINE[v.strip()] * font_of(n)[1]
            refuse(fid, n.line, "disallowed_svg", f"dominant-baseline is not measured: drop it and set y=\"{y:.0f}\", where its baseline is")
        if k not in allowed:
            why = "it is a script" if k.startswith("on") else "it brings something from outside" if k.endswith("href") \
                else "the drawing's marks are data-hidden, data-quiet, data-draw, data-place, data-app and data-icon" if k.startswith("data-") \
                else WHY.get(k, "drop it")
            refuse(fid, n.line, "disallowed_svg", f"{k} on <{n.tag}> is not measured, so it is not drawn here: {why}")
        if k in ("fill", "stroke", "stop-color"):
            paint = v in cast.TOKENS or v == "none" or app is not None and isinstance(screens.PALETTES[app].get(v), str)
            if "url(" in v.lower() and not re.fullmatch(r"url\(#[\w-]+\)", v):
                refuse(fid, n.line, "disallowed_svg", f"{k}={v!r}: only url(#id), a reference inside the drawing")
            if not paint and not (re.fullmatch(r"url\(#[\w-]+\)", v) and n.tag != "text"):
                own = f", or inside this {app} window its own ({', '.join(c for c, x in screens.PALETTES[app].items() if isinstance(x, str))})" if app is not None and app else ""
                refuse(fid, n.line, "unknown_colour", f"{k}={v!r}: colours are the film's, by name: {', '.join(cast.TOKENS)} or none{own}"
                                    + ("; a text's colour is a name, so its contrast can be measured" if n.tag == "text" else ""))
        elif k in ("opacity", "fill-opacity", "stroke-opacity", "stop-opacity"):
            if not (NUMBER.match(v.strip()) and 0 <= float(v) <= 1):
                refuse(fid, n.line, "malformed_number", f"{k}={v!r}: a number from 0 to 1")
            if n.tag == "text" or holds_text and k == "opacity" and float(v) < 1:
                refuse(fid, n.line, "disallowed_svg", f"{k}={v!r} over a text: a text is shown whole or hidden (data-hidden), and goes quiet by name")
        elif k == "font-family" and v.strip().strip("'\"").strip() not in FONTS:
            refuse(fid, n.line, "unknown_font", f"font-family={v!r}: type is Geist or Geist Mono, the only fonts the frames have")
        elif k == "font-weight" and not re.fullmatch(r"normal|bold|[1-9]00", v.strip()):
            refuse(fid, n.line, "unsupported_text_style", f"font-weight={v!r}: 100 to 900 in hundreds, normal or bold; the frames draw 400, 500 and "
                                "600, and the nearest of them for the rest")
        elif k == "font-size":
            _float(fid, n, k, v)
        elif k == "text-anchor" and v.strip() not in ANCHOR:
            refuse(fid, n.line, "unsupported_text_style", f"text-anchor={v!r}: start, middle or end")
        elif k == "data-app" and v not in screens.APPS:
            refuse(fid, n.line, "unknown_application", f"data-app={v!r}: an application is one of {', '.join(screens.APPS)}")
        elif k.startswith("url") or "url(" in v.lower() and not re.fullmatch(r"\s*url\(#[\w-]+\)\s*", v):
            refuse(fid, n.line, "disallowed_svg", f"{k}={v!r}: only url(#id), a reference inside the drawing")


def _expand_icons(root: Node, fid: str, faults: list[story.Refusal]) -> None:
    """Expand declarative `<g data-icon="..."/>` elements into standard allowed SVG geometry at parse time.

    After this pass, no `data-icon`, `data-x`, `data-y`, or `data-size` attribute remains on valid
    icon groups, so `_node`, hit-testing, dimming, tinting, and `film-raster` need zero special cases.
    """
    nodes = list(root.walk())
    total = len(nodes)
    for n in nodes:
        if "data-icon" not in n.attrs:
            continue
        try:
            if any(a.tag in DEFS for a in [n, *n.ancestors()]):
                refuse(fid, n.line, "disallowed_svg", "data-icon is drawn in the picture, not inside <defs>")
            if n.tag != "g":
                refuse(fid, n.line, "wrong_element_kind", f"data-icon goes on a <g>, not <{n.tag}>")
            icon_name = n.attrs["data-icon"].strip()
            spec = icons.get(icon_name)
            if spec is None:
                refuse(fid, n.line, "unknown_icon",
                       f"unknown icon {icon_name!r}; available icons are {', '.join(icons.NAMES)}")
            x = _num(fid, n, "data-x", 0.0)
            y = _num(fid, n, "data-y", 0.0)
            size = _num(fid, n, "data-size", icons.DEFAULT_SIZE)
            if size <= 0:
                refuse(fid, n.line, "malformed_number", f"data-size={n.attrs['data-size']!r}: must be a positive number of pixels")
            added = 1 + len(spec.shapes)
            depth_here = sum(1 for _ in n.ancestors()) + 1
            if total + added > MOST_ELEMENTS or depth_here + 2 > MOST_DEPTH:
                refuse(fid, n.line, "overfull",
                       f"more than {MOST_ELEMENTS} elements or {MOST_DEPTH} levels deep after expanding icon {icon_name!r}")
            total += added
            for k in ("data-icon", "data-x", "data-y", "data-size"):
                n.attrs.pop(k, None)
            scale = size / icons.VIEWBOX
            tf = f"translate({x:g} {y:g}) scale({scale:.6g})"
            wrapper = Node("g", {"transform": tf}, n.line, parent=n)
            for shape in spec.shapes:
                wrapper.children.append(Node(shape.tag, dict(shape.attrs), n.line, parent=wrapper))
            n.children.insert(0, wrapper)
        except story.Refusal as r:
            faults.append(r)


def _text_floor(n: Node, floor: int, *, matte: bool = False) -> int:
    """Text floor per role:
    - On `matte` at 48 px floor: precision UI scale (`UI_META_FLOOR = 20` for muted/meta, `UI_LABEL_FLOOR = 26` for primary labels).
    - On other looks at 48 px floor: `META_FLOOR = 28` for muted/meta, `floor` (48) for primary text.
    - Below 48 px floor (legacy 34 px): uniform `floor`.
    """
    from .pictures import stage
    if floor >= stage.FLOOR:
        is_meta = n.inherited("fill", "ink") == "muted" or n.get("data-role") == "meta"
        if matte:
            return UI_META_FLOOR if is_meta else UI_LABEL_FLOOR
        if is_meta:
            return META_FLOOR
    return floor


def parse(
    fid: str,
    stands_for: str,
    text: str,
    look: cast.Look | None = None,
    *,
    text_min: int | None = None,
    strict_craft: bool = True,
) -> Figure:
    """A figure's drawing, read and checked, or a story.Refusal naming every line at fault at once."""
    from .pictures import stage
    root = _tree(text, fid)
    faults: list[story.Refusal] = []
    vb = " ".join(root.get("viewBox", "").replace(",", " ").split())
    size = (root.get("width", "").removesuffix("px"), root.get("height", "").removesuffix("px"))
    if root.tag != "svg" or vb not in ("", "0 0 1920 1080") or not vb and size != ("1920", "1080"):
        refuse(fid, root.line, "wrong_canvas_size", f'a figure is the whole frame: <svg viewBox="0 0 {W} {H}" width="{W}" height="{H}">')
    _expand_icons(root, fid, faults)
    _fail(faults)
    holds: dict[Node, bool] = {}  # node -> it is a text or holds one
    for n in reversed(list(root.walk())):
        holds[n] = n.tag == "text" or any(holds[c] for c in n.children)
    ids: dict[str, int] = {}
    parts: dict[str, Node] = {}
    places: dict[str, Node] = {}
    drawn: dict[str, float] = {}
    hidden: list[str] = []
    texts: list[Node] = []
    painted: list[Node] = []
    matrix: dict[Node, Matrix] = {}
    local: dict[Node, list[Point]] = {}
    rings: dict[Node, list[Ring]] = {}
    for n in root.walk():
        matrix[n] = matrix[n.parent] if n.parent is not None else I
        try:
            _node(
                fid, n, root, holds, matrix, ids, parts, places, drawn, hidden, texts, painted, local, rings,
                strict_craft=strict_craft,
            )
        except story.Refusal as r:
            faults.append(r)  # its fault is noted; what it holds is still read
    _fail(faults)
    if not parts:
        refuse(fid, root.line, "empty_declaration", "no parts: give the things a chapter speaks to an id")
    fig = Figure(fid, stands_for, text, root, parts, places, drawn, tuple(hidden), tuple(texts), tuple(painted), matrix, local,
                 rings, tuple(p for p, n in parts.items() if "data-quiet" in n.attrs),
                 sounds={p: str(n.get("data-sound")) for p, n in parts.items() if _valid_contact_sound(n.get("data-sound"))})
    order, (cm, words, seen) = paint_order(fig), view(fig, initial(fig))
    fig.on_paper = frozenset(n for n in texts if not any(  # on no shape as drawn, whatever later shows it
        s.tag != "text" and filled(s) and _cover(fig, s, fig.matrix, ink_box(n, fig.matrix[n])) for s in order[:order.index(n)]))
    floor = stage.TEXT_MIN if text_min is None else text_min
    is_matte = look is not None and look.manner == "matte"
    for n in texts:  # wherever a text ends up, it is drawn at its own size or larger, in the frame
        (x, y, w, h), px = text_box(n, matrix[n])
        n_floor = _text_floor(n, floor, matte=is_matte)
        if px < n_floor - 1e-6:
            tail = ", and read well from 48" if n_floor < 48 and floor < 48 else ""
            faults.append(story.Refusal(n.line, f"cast/{fid}.svg: {content(n)[:30]!r} is set at {_px(px)} px; words on "
                                                f"screen are at least {n_floor} px (stage.TEXT_MIN){tail}", "unreadable_text"))
        elif x < -SLACK or y < -SLACK or x + w > W + SLACK or y + h > H + SLACK:
            faults.append(story.Refusal(n.line, f"cast/{fid}.svg: {content(n)[:30]!r} runs out of the frame ({x:.0f}, {y:.0f}, "
                                                f"{w:.0f} x {h:.0f} by Geist's advances)", "outside_canvas"))
    faults += [story.Refusal(0, f"cast/{fid}.svg: as the figure is first seen, {p}", rid)
               for rid, p in _type_problems(fig, cm, words, seen, look, text_min=floor) if not any(f.line == 0 for f in faults)]
    faults += [story.Refusal(0, f"cast/{fid}.svg: {why}", "clashing_colour") for why in (confused(names(fig), look) if look else [])]
    if strict_craft:
        _check_left_accent_strips(fig, fid, faults)
    _fail(faults)
    return fig


def left_accent_strips(fig: Figure) -> list[Node]:
    """Return narrow vertical saturated rects aligned to the left edge of a card rect."""
    rects: list[tuple[Node, Box, str]] = []
    for n in fig.painted:
        if n.tag != "rect" or n not in fig.local:
            continue
        box = box_of(fig, [n], fig.matrix)
        fill = n.inherited("fill", "ink")
        rects.append((n, box, fill))
    hits: list[Node] = []
    for strip, (sx, sy, sw, sh), sfill in rects:
        if sfill not in _SATURATED_TOKENS:
            continue
        if sw > 8.0 or sh < 24.0 or sh < 4.0 * max(sw, 0.5):
            continue
        for card, (cx, cy, cw, ch), _ in rects:
            if card is strip or cw < 80.0 or ch < 40.0:
                continue
            if abs(sx - cx) <= 6.0 and sy >= cy - 4.0 and sy + sh <= cy + ch + 4.0:
                hits.append(strip)
                break
    return hits


def slop_separator_texts(fig: Figure) -> list[Node]:
    """Return text nodes using a spaced middot (` · `) or em-dash (`—`) UI separator."""
    return [n for n in fig.texts if _SLOP_SEPARATOR_RE.search(content(n)) is not None]


def _check_left_accent_strips(fig: Figure, fid: str, faults: list[story.Refusal]) -> None:
    """Refuse narrow vertical saturated accent strips aligned to the left edge of a card rect."""
    for strip in left_accent_strips(fig):
        faults.append(story.Refusal(
            strip.line,
            f"cast/{fid}.svg: narrow vertical accent strip on line {strip.line} along a card's left edge; "
            f"remove it and separate cards with flat surface tokens (surface, surface2) and a 1px ring",
            "disallowed_svg",
        ))


def _fail(faults: list[story.Refusal]) -> None:
    if faults:
        faults.sort(key=lambda r: r.line)
        raise story.Refusal.combine(faults)


def _node(
    fid: str,
    n: Node,
    root: Node,
    holds: dict[Node, bool],
    matrix: dict[Node, Matrix],
    ids: dict[str, int],
    parts: dict[str, Node],
    places: dict[str, Node],
    drawn: dict[str, float],
    hidden: list[str],
    texts: list[Node],
    painted: list[Node],
    local: dict[Node, list[Point]],
    rings: dict[Node, list[Ring]],
    *,
    strict_craft: bool = True,
) -> Node:
    """One element of a drawing read into what the figure keeps, or a Refusal naming its line."""
    if n.tag not in ALLOWED or n.tag == "svg" and n is not root:
        refuse(fid, n.line, "disallowed_svg", TAG_WHY.get(n.tag, f"<{n.tag}> is not drawn here; a figure is made of "
                                               f"{', '.join(sorted(set(ALLOWED) - {'svg'}))}"))
    defs = any(a.tag in DEFS for a in [n, *n.ancestors()])
    app = next((v for a in [n, *n.ancestors()] if (v := a.get("data-app")) is not None and v), None)
    _attrs(fid, n, app, holds[n])
    matrix[n] = mul(matrix[n.parent], _transform(fid, n)) if n.parent is not None else _transform(fid, n)
    if (pid := n.get("id")) is not None:
        if pid in ids:
            refuse(fid, n.line, "duplicate_declaration", f"id {pid!r} is also on line {ids[pid]}; each part has its own name")
        ids[pid] = n.line
    if n.tag == "text":
        if defs:
            refuse(fid, n.line, "disallowed_svg", "a text inside a definition (a marker, a mask) is never measured; set it in the picture")
        m, fam = matrix[n], font_of(n)[0]
        level = abs(m[1]) < 1e-6 and abs(m[2]) < 1e-6 and abs(m[0] - m[3]) < 1e-6 and m[0] > 0
        upright = abs(m[0]) < 1e-6 and abs(m[3]) < 1e-6 and abs(m[1] + m[2]) < 1e-6  # a quarter turn: an axis label
        if not (level or upright):
            refuse(fid, n.line, "unsupported_transform", "a text is moved and scaled evenly, level or turned a quarter, never skewed or stretched")
        if n.children:
            refuse(fid, n.line, "disallowed_svg", TAG_WHY["tspan"])
        for k in ("x", "y"):
            if len(n.get(k, "0").replace(",", " ").split()) != 1:
                refuse(fid, n.line, "disallowed_svg", f"a text has one {k}: one line, placed once")
            _num(fid, n, k, 0.0)
        if not content(n):
            refuse(fid, n.line, "empty_text", "an empty text: write its words, or leave it out")
        if strict_craft and _SLOP_SEPARATOR_RE.search(content(n)) is not None:
            refuse(fid, n.line, "disallowed_svg",
                   f"{content(n)[:40]!r} uses a middot or em-dash UI separator; "
                   f"separate labels with whitespace, column alignment, or commas instead")
        if gone := missing(content(n), fam):
            refuse(fid, n.line, "missing_glyph", f"{gone!r} is not in {fam}, so it would be drawn as a box: write it in letters")
    if defs:
        return n
    if "data-place" in n.attrs:
        if n.tag != "rect" or pid is None or not pid:
            refuse(fid, n.line, "wrong_element_kind", "a place is a <rect> with an id: where a part can go, and how large it is there")
        if pid in story.RESERVED or pid in VERBS or pid == SLOW or not re.fullmatch(story.NAME, pid):
            refuse(fid, n.line, "malformed_name", f"place {pid!r}: a name is lower_snake and not a verb")
        places[pid], local[n] = n, _points(fid, n)
        return n
    if pid is not None and n is not root:
        if not re.fullmatch(story.NAME, pid) or pid in story.RESERVED or pid in VERBS or pid == SLOW:
            refuse(fid, n.line, "malformed_name", f"part {pid!r}: a part's name is lower_snake and not {', '.join(sorted({*VERBS, *story.RESERVED, SLOW}))}")
        parts[pid] = n
    for mark in ("data-hidden", "data-quiet", "data-sound"):
        if mark in n.attrs and (pid is None or n is root):
            refuse(fid, n.line, "wrong_element_kind", f"{mark} is on a part with an id: it is shown, or lit, by name")
    if (snd := n.get("data-sound")) is not None and not _valid_contact_sound(snd):
        refuse(fid, n.line, "disallowed_svg", f"data-sound={snd!r} is not supported; use click/enter/slide/lock/stamp/sever/sweep (optional :subtle or :strong)")
    if (role := n.get("data-role")) is not None and role != "meta":
        refuse(fid, n.line, "disallowed_svg", f"data-role={role!r} is not supported; use 'meta' for secondary annotations")
    if "data-hidden" in n.attrs and pid is not None:
        hidden.append(pid)
    if n.tag in SHAPES:
        local[n], rings[n] = _points(fid, n), _rings(fid, n)  # every shape can be measured, or its line is sent back
        painted.append(n)
    if "data-draw" in n.attrs:
        if n.tag not in ("line", "polyline", "polygon", "path") or pid is None or not pid:
            refuse(fid, n.line, "wrong_element_kind", "data-draw is on a <line>, <polyline>, <polygon> or <path> with an id: a line drawn along its length")
        if (L := length(fid, n)) < 1:
            refuse(fid, n.line, "malformed_geometry", f"{pid} has no length to draw")
        drawn[pid] = L
    if n.tag == "text":
        texts.append(n)
        painted.append(n)
    return n


def _px(v: float) -> str:
    """A size as a message shows it: never rounded onto the floor it misses."""
    return f"{math.floor(v * 10) / 10:g}"


# Colour: what a text is drawn in, against what it is drawn on --------------------------------------

def paint(n: Node, key: str, look: cast.Look, tint: dict[str, str] | None = None) -> str:
    """A shape's or text's fill or stroke as a colour of the film: its own, or a tint on its part."""
    tint = tint or {}
    v = n.inherited(key, "ink" if key == "fill" else "none")
    t = next((tint[pid] for a in [n, *n.ancestors()] if (pid := a.get("id")) is not None and pid in tint), None)
    if t is not None and t and n.tag == "text":  # a tint leaves the words inside a part alone, unless the part is the text
        v = t if key == "fill" and n.get("id") in tint else v
    elif t is not None and t:  # a mass takes it as its fill, a bare or paper-filled shape as its line, as the cast's poses do
        mass = n.tag not in ("line", "polyline") and n.inherited("fill", "ink") not in ("none", "paper")
        v = t if (key == "fill") == mass and v != "none" else v
    app = next((val for a in [n, *n.ancestors()] if (val := a.get("data-app")) is not None and val), None)
    from_look = look.colours.get(v)
    if from_look is not None and from_look:
        return from_look
    if app is not None:
        from_app = screens.PALETTES[app].get(v)
        if isinstance(from_app, str):
            return from_app
    return "none"


def role_of(c: str, look: cast.Look) -> str:
    """A text's colour on the paper: its name drawn as the stage draws that role in this look, a fixed table and no
    geometry. Ink and paper are themselves; muted is the stage's quiet ink where muted itself would not keep
    QUIET_INK on this paper; an accent that would not keep CODE_SEEN there is the ink."""
    from .pictures import stage
    paper = look.colours["paper"]
    if c in (look.colours["ink"], paper) or not c.startswith("#"):
        return c
    if c == look.colours["muted"] and cast._contrast(c, paper) < cast.QUIET_INK:
        return cast._mix(paper, look.colours["ink"], look.quiet)
    return c if cast._contrast(c, paper) >= stage.CODE_SEEN else look.colours["ink"]


def need(fg: str, ground: str) -> float:
    """The least strength at which a text, gone quiet, still reads on its ground at the stage's floor."""
    from .pictures import stage
    floor = stage.CODE_SEEN
    return next((a / 100 for a in range(20, 101) if cast._contrast(cast._mix(ground, fg, a / 100), ground) >= floor), 1.0)


def filled(s: Node) -> bool:
    return s.tag not in ("line", "text") and s.inherited("fill", "ink") != "none" and float(s.inherited("fill-opacity", "1")) > 0


def ink_box(n: Node, m: Matrix, text: str | None = None) -> list[Point]:
    """Where a text's letters are, as points: from its capitals' tops to its baseline, the room under it left out,
    SLACK in from each edge (a shape that grazes an edge by less covers no letter)."""
    family, size, _, anchor = font_of(n)
    w = screens.advance(content(n) if text is None else text, size, family)
    x, y = float(n.get("x", "0").removesuffix("px")), float(n.get("y", "0").removesuffix("px"))
    x0, top, s = x - ANCHOR.get(anchor, 0.0) * w, ASCENT * size, SLACK / scale_of(m)
    return [at(m, x0 + s + (w - 2 * s) * i / 8, y - s - (top - 2 * s) * j / 2) for i in range(9) for j in range(3)]


def _inside(rings: Sequence[Sequence[Point]], x: float, y: float) -> bool:
    """Even-odd over every outline, an open one closed as SVG fills it."""
    hit = False
    for pts in rings:
        for (x0, y0), (x1, y1) in zip(pts, [*pts[1:], *pts[:1]]):
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                hit = not hit
    return hit


def _cover(fig: Figure, s: Node, m: dict[Node, Matrix], pts: list[Point]) -> float:
    """The share of a text's letter points under a shape's filled area, as drawn."""
    rings = [[at(m[s], *p) for p in pts_] for pts_, _ in fig.rings[s]]
    return sum(_inside(rings, x, y) for x, y in pts) / len(pts)


def _band(fig: Figure, s: Node, m: dict[Node, Matrix], pts: list[Point]) -> bool:
    """A shape's line, its markers with it, crosses a text's letters."""
    scale = scale_of(m[s])
    w = _float(fig.id, s, "stroke-width", s.inherited("stroke-width", "1")) * scale / 2
    if s.inherited("stroke", "none") == "none" or float(s.inherited("stroke-opacity", "1")) <= 0:
        w = 0.0
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    box = (min(xs) - w, min(ys) - w, max(xs) - min(xs) + 2 * w, max(ys) - min(ys) + 2 * w)
    ends: list[tuple[Point, float]] = []
    for pts_, closed in fig.rings[s]:
        line = [at(m[s], *p) for p in pts_] + ([at(m[s], *pts_[0])] if closed else [])
        for k in ("marker-start", "marker-end"):  # an arrowhead covers its markerWidth in user pixels or strokes
            if ref := re.fullmatch(r"url\(#([\w-]+)\)", s.inherited(k, "")):
                mk = next((x for x in fig.root.walk() if x.get("id") == ref[1]), None)
                mw = float((mk.get("markerWidth", "3") if mk is not None else "3").strip().removesuffix("px"))
                units = mk.get("markerUnits", "strokeWidth").strip() if mk is not None else "strokeWidth"
                radius = mw * scale if units == "userSpaceOnUse" else mw * 2 * w
                ends.append((line[0 if k == "marker-start" else -1], radius))
        for (x0, y0), (x1, y1) in zip(line, line[1:]) if w else ():
            if (max(x0, x1) < box[0] or min(x0, x1) > box[0] + box[2] or max(y0, y1) < box[1]
                    or min(y0, y1) > box[1] + box[3]):
                continue  # every point stepped along it lies in its own box, which misses this one: the same answer, at once
            steps = max(1, int(math.hypot(x1 - x0, y1 - y0) / 2))
            if any(box[0] <= x0 + (x1 - x0) * i / steps <= box[0] + box[2] and box[1] <= y0 + (y1 - y0) * i / steps <= box[1] + box[3]
                   for i in range(steps + 1)):
                return True
    return any(min(xs) - r <= x <= max(xs) + r and min(ys) - r <= y <= max(ys) + r for (x, y), r in ends)


def ranked(fig: Figure, at: dict[str, str]) -> list[str]:
    """The moved parts (`at`, part -> place, in the order they were last moved) in the order they are drawn: the one
    moved last over the others, and one resting in a place over the part that holds the place."""
    order = list(at)
    for p, w in at.items():
        holders = [i for i, q in enumerate(order) if w in fig.places and fig.parts[q] in list(fig.places[w].ancestors())]
        if holders and order.index(p) < max(holders):
            order.insert(max(holders), order.pop(order.index(p)))
    return order


def paint_order(fig: Figure, moved: Sequence[str] = ()) -> list[Node]:
    """Shapes and texts in the order they are drawn: a part that has moved is drawn after what its group holds,
    in the order `ranked` gives."""
    rank = {p: i for i, p in enumerate(moved)}

    def walk(n: Node) -> list[Node]:
        if n.tag in DEFS or "data-place" in n.attrs:
            return []
        kids = sorted(n.children, key=lambda c: rank.get(c.get("id") or "", -1))
        return ([n] if n.tag in SHAPES or n.tag == "text" else []) + [x for c in kids for x in walk(c)]
    return walk(fig.root)


# A figure's state after each sentence ------------------------------------------------------------

@dataclass(frozen=True)
class State:
    shown: dict[str, float]  # part -> 1.0 shown or 0.0 hidden
    quiet: frozenset[str]  # parts gone quiet
    at: dict[str, str]  # part -> place it rests in ("" where it was drawn)
    drawn: dict[str, float]  # line -> 0.0 or 1.0
    tint: dict[str, str]  # part -> colour name
    text: dict[str, str]  # text part -> what it reads
    lit: tuple[str, ...] = ()  # the parts a look puts at full strength, until its sentence ends


def initial(fig: Figure) -> State:
    return State({p: 0.0 if p in fig.hidden else 1.0 for p in fig.parts}, frozenset(fig.quiet), {}, {p: 0.0 for p in fig.drawn},
                 {}, {p: content(n) for p, n in fig.parts.items() if n.tag == "text"})


def apply(fig: Figure, st: State, d: Direction) -> State:
    """The state after one direction."""
    match d:
        case Show(parts=parts):
            return replace(st, shown={**st.shown, **{p: 1.0 for p in parts}}, quiet=st.quiet - set(parts))
        case Dim(parts=parts):
            return replace(st, shown={**st.shown, **{p: 1.0 for p in parts}}, quiet=st.quiet | set(parts))
        case Hide(parts=parts):
            return replace(st, shown={**st.shown, **{p: 0.0 for p in parts}})
        case LightInDiagram(parts=parts):
            return replace(st, lit=tuple(parts))
        case Draw(parts=parts):
            return replace(st, drawn={**st.drawn, **{p: 1.0 for p in parts}}, shown={**st.shown, **{p: 1.0 for p in parts}})
        case MoveInDiagram(part=part, to=to, peers=peers):
            if peers:
                for p, dest in ((part, to), *peers):
                    st = apply(fig, st, replace(d, part=p, to=dest, peers=()))
                return st
            match to:
                case Home():
                    place = ""
                case str():
                    place = to
                case _ as never:
                    assert_never(never)
            # the last moved last: it is drawn over the others
            return replace(st, at={**{p: w for p, w in st.at.items() if p != part}, part: place})
        case Tint(part=part, colour=colour):
            return replace(st, tint={**st.tint, part: colour})
        case Write(part=part, text=text):
            return replace(st, text={**st.text, part: text})
        case SceneCue():
            return st
        case Pose() | Light() | Move() | Link() | Exit() | Type() | Mark() | Hold():
            return st
        case _ as never:
            assert_never(never)


def container(fig: Figure, part: str) -> bool:
    """A plain box with its own words is a container, rather than a scalable illustration."""
    shapes = [n for n in fig.parts[part].walk() if n.tag in SHAPES and "data-place" not in n.attrs]
    return len(shapes) == 1 and shapes[0].tag == "rect"


def moved(fig: Figure, part: str, where: str | Placement | Box, moves: dict[str, Matrix]) -> Matrix:
    """The absolute map that puts a part at `where` (a place's name, "" for where it was drawn, or (x, y, s): its
    centre and scale there), given the maps of the parts already moved: a place goes where its part goes."""
    if where == "":
        return I
    m = matrices(fig, moves)
    bx, by, bw, bh = box_of(fig, list(fig.parts[part].walk()), fig.matrix)
    if isinstance(where, str):
        target = box_of(fig, [fig.places[where]], m)
        where = target if container(fig, part) and target[2] >= bw and target[3] >= bh else fit((bx, by, bw, bh), target)
    if len(where) == 4:
        x, y, w, h = where
        sx, sy = w / max(bw, 1e-9), h / max(bh, 1e-9)
        want: Matrix = (sx, 0.0, 0.0, sy, x - sx * bx, y - sy * by)
    else:
        x, y, s = where
        want = (s, 0.0, 0.0, s, x - s * (bx + bw / 2), y - s * (by + bh / 2))
    above = I
    for a in fig.parts[part].ancestors():  # what moves its holders already does, it does not do again
        if (pid := a.get("id")) is not None and pid in moves:
            above = mul(moves[pid], above)
    return mul(inverse(above), want)


def depth(fig: Figure, part: str) -> int:
    return sum(1 for _ in fig.parts[part].ancestors())


def matrices(fig: Figure, moves: dict[str, Matrix]) -> dict[Node, Matrix]:
    """Each node's matrix with the parts moved: `moves` is part -> an absolute map, applied to the part as drawn
    and to everything in it."""
    if not moves:
        return fig.matrix
    out: dict[Node, Matrix] = {}
    for n in fig.root.walk():
        m = fig.matrix[n]
        for a in [n, *n.ancestors()]:  # a moved ancestor carries it
            if (pid := a.get("id")) is not None and pid in moves and pid in fig.parts:
                m = mul(moves[pid], m)
        if n.tag == "text" and any(a.get("id") in moves and container(fig, a.get("id", ""))
                                   and scale_of(moves[a.get("id", "")]) > 1 + 1e-6 for a in n.ancestors()):
            # Move the baseline's anchor with the box, but retain the drawn glyph metrics.
            x, y = float(n.get("x", "0")), float(n.get("y", "0"))
            px, py = at(m, x, y)
            base = fig.matrix[n]
            m = (*base[:4], px - base[0] * x - base[2] * y, py - base[1] * x - base[3] * y)
        out[n] = m
    return out


def visible(fig: Figure, n: Node, shown: dict[str, float]) -> float:
    """How much of a node shows: the product of its parts' presence."""
    v = 1.0
    for a in [n, *n.ancestors()]:
        v *= float(a.get("opacity", "1"))
        if (pid := a.get("id")) is not None and pid in shown:
            v *= shown[pid]
    return v


def view(fig: Figure, st: State) -> tuple[dict[Node, Matrix], dict[Node, str], dict[Node, float]]:
    """What a state shows: each node's matrix, each text's words, and how much each node shows."""
    moves = settle(fig, {p: w for p, w in st.at.items() if w})
    words = {n: st.text.get(n.get("id") or "", content(n)) for n in fig.texts}
    undrawn = {p: 0.0 for p, d in st.drawn.items() if d < 1}  # a line not yet drawn covers nothing
    return matrices(fig, moves), words, {n: visible(fig, n, {**st.shown, **undrawn}) for n in fig.painted}


def settle(fig: Figure, where: dict[str, str]) -> dict[str, Matrix]:
    """Each moved part's map, holders first, then again with them: what has arrived in a place goes where the
    place's holder has gone, until it is moved again."""
    moves: dict[str, Matrix] = {}
    for _ in range(2):
        moves = {p: moved(fig, p, w, {q: v for q, v in moves.items() if q != p})
                 for p, w in sorted(where.items(), key=lambda kv: depth(fig, kv[0]))}
    return moves


def _type_problems(
    fig: Figure,
    m: dict[Node, Matrix],
    words: dict[Node, str],
    seen: dict[Node, float],
    look: cast.Look | None = None,
    tint: dict[str, str] | None = None,
    moved: Sequence[str] = (),
    *,
    text_min: int | None = None,
) -> list[tuple[str, str]]:
    """(refusal id, reason) for what is wrong with the type a figure shows, in one view."""
    from .pictures import stage
    text_floor = stage.TEXT_MIN if text_min is None else text_min
    out: list[tuple[str, str]] = []
    boxes: dict[Node, Box] = {}
    order = [s for s in paint_order(fig, moved) if seen[s] > 0.01]
    texts = [n for n in order if n.tag == "text"]
    is_matte = look is not None and look.manner == "matte"
    for n in texts:
        (x, y, w, h), px = text_box(n, m[n], words[n])
        boxes[n], pts, name = (x, y, w, h), ink_box(n, m[n], words[n]), _name(n, words[n])
        n_floor = _text_floor(n, text_floor, matte=is_matte)
        if px < n_floor - 1e-6:
            out.append(("unreadable_text", f"{name} is shown at {_px(px)} px; words on screen are at least {n_floor} px: give its place more room"))
        if x < -SLACK or y < -SLACK or x + w > W + SLACK or y + h > H + SLACK:
            out.append(("outside_canvas", f"{name} runs out of the frame"))
        ground, on, edges = ground_of(fig, order[:order.index(n)], m, pts, look, tint)
        out += [("unreadable_text", f"{name} {e}") for e in edges]
        for s in order[order.index(n) + 1:]:  # nothing drawn later lies over it
            if s.tag == "text" or not (filled(s) and _cover(fig, s, m, pts) > 0 or _band(fig, s, m, pts)):
                continue
            part = fig.parts.get(fig.part_of(s) or "")
            if part is not None and any(c.tag == "text" and words.get(c) == words[n] and all(abs(u - v) < 1 for u, v in zip(
                    text_box(c, m[c], words[c])[0], boxes[n])) for c in part.walk()):
                continue  # a copy lying on what it copies carries the same words
            out.append(("unreadable_text", f"{_what(s)} lies over {name}: move one, hide it, or draw the text after it"))
        if look is not None and ground is not None:  # the colour it is drawn in holds the floor against what it is on, or is refused with what to use
            ink, floor = paint(n, "fill", look, tint), stage.CODE_SEEN
            hue = next((h for h in cast.HUE_NAMES if look.colours.get(h) == ink), None)
            ink = role_of(ink, look) if n in fig.on_paper and hue is None else ink  # a hue is itself, or refused
            if hue is not None and cast._contrast(ink, ground) < floor:  # no shade of it is both itself and readable here
                out.append(("unreadable_text", f"{name} in {hue} cannot be read on {_what(on) if on else 'the paper'} in this film's look "
                           f"({cast._contrast(ink, ground):.1f}:1, at least {floor}), and a shade that would is no longer "
                           f"{hue}: draw the {hue} as a filled shape outlined in ink with the words in ink beside it, or "
                           "set it on a card it reads on"))
            elif cast._contrast(ink, ground) < floor:
                fix = [t for t in ("ink", "paper", "accent", "muted", "accent2") if cast._contrast(look.colours[t], ground) >= floor]
                out.append(("unreadable_text", f"{name} cannot be read on {_what(on) if on else 'the paper'} ({cast._contrast(ink, ground):.1f}:1, "
                           f"at least {floor}): " + (f"on {on.inherited('fill') if on else 'paper'} use {fix[0]}" if fix else "set it elsewhere")))
    for i, a in enumerate(texts):
        for b in texts[i + 1:]:
            p, q = boxes[a], boxes[b]
            if words[a] == words[b] and all(abs(u - v) < 1 for u, v in zip(p, q)):
                continue  # a copy lying on what it copies reads as one: it has not left yet
            if overlap(p, q):
                out.append(("unreadable_text", f"{_name(a, words[a])} and {_name(b, words[b])} overlap while both can be read: hide one, or move it"))
    return out


def type_problems(
    fig: Figure,
    m: dict[Node, Matrix],
    words: dict[Node, str],
    seen: dict[Node, float],
    look: cast.Look | None = None,
    tint: dict[str, str] | None = None,
    moved: Sequence[str] = (),
    *,
    text_min: int | None = None,
) -> list[str]:
    """What is wrong with the type a figure shows, in one view: words under the floor, out of the frame, run out
    of the box they start in, over other words, under something drawn after them, or unreadable on their ground."""
    return [why for _, why in _type_problems(fig, m, words, seen, look, tint, moved, text_min=text_min)]


@overload
def ground_of(
    fig: Figure,
    under: list[Node],
    m: dict[Node, Matrix],
    pts: list[Point],
    look: cast.Look,
    tint: dict[str, str] | None = None,
) -> tuple[str, Node | None, list[str]]: ...
@overload
def ground_of(
    fig: Figure,
    under: list[Node],
    m: dict[Node, Matrix],
    pts: list[Point],
    look: cast.Look | None,
    tint: dict[str, str] | None = None,
) -> tuple[str | None, Node | None, list[str]]: ...


def ground_of(
    fig: Figure,
    under: list[Node],
    m: dict[Node, Matrix],
    pts: list[Point],
    look: cast.Look | None,
    tint: dict[str, str] | None = None,
) -> tuple[str | None, Node | None, list[str]]:
    """What a text's letters (pts) are drawn on, from what is drawn before it: (its colour, the shape, what is
    wrong): wholly on one solid ground, a wash blended as it is, or across an edge or on a gradient, refused."""
    ground: str | None = look.colours["paper"] if look is not None else None
    on: Node | None = None
    edges: list[str] = []
    for s in (s for s in under if s.tag != "text"):
        share = _cover(fig, s, m, pts) if filled(s) else 0.0
        if 0 < share < 1 or _band(fig, s, m, pts):
            edges.append(f"lies across the edge of {_what(s)}: set it wholly on the shape or wholly off it")
        elif share == 1 and "url(" in s.inherited("fill", ""):
            edges.append("lies on a gradient, which has no one colour to read against: set it on a plain shape")
        elif share == 1 and look is not None and ground is not None:
            alpha = float(s.inherited("fill-opacity", "1")) * visible(fig, s, {})
            ground, on = cast._mix(ground, paint(s, "fill", look, tint), alpha), s
    return ground, on, edges


def _name(n: Node, words: str) -> str:
    return f"{n.get('id') or 'the text on line ' + str(n.line)} ({words[:24]!r})"


def _what(n: Node) -> str:
    nid = n.get("id")
    return f"the <{n.tag}> on line {n.line}" + (f" ({nid})" if nid is not None and nid else "")


def problem_details(
    fig: Figure,
    st: State,
    look: cast.Look | None = None,
    *,
    text_min: int | None = None,
) -> list[tuple[str, str]]:
    """(refusal id, reason) for what is wrong with the type a state shows: at the end of a sentence, or first seen."""
    m, words, seen = view(fig, st)
    return _type_problems(fig, m, words, seen, look, st.tint, ranked(fig, st.at), text_min=text_min)


def problems(
    fig: Figure,
    st: State,
    look: cast.Look | None = None,
    *,
    text_min: int | None = None,
) -> list[str]:
    """What is wrong with the type a state shows: at the end of a sentence, or as the figure is first seen."""
    return [why for _, why in problem_details(fig, st, look, text_min=text_min)]


def terms_shown(fig: Figure, st: State, terms: Iterable[str]) -> list[tuple[str, str]]:
    """(term, the text that shows it) for each of `terms` written where the state shows it: in one text, in a
    part's texts read in order, or in all the texts shown read in order (a label set on two lines)."""
    _, words, seen = view(fig, st)
    shown = [n for n in fig.texts if seen[n] > 0.01]
    reads = [(words[n], _name(n, words[n])) for n in shown]
    reads += [(" ".join(words[n] for n in shown if n in set(p.walk())), f"part {pid}") for pid, p in fig.parts.items()]
    reads.append((" ".join(words[n] for n in shown), "the texts read in order"))
    out: list[tuple[str, str]] = []
    for text, name in reads:
        for t in terms:
            if story._uses(text, t) and t not in [x for x, _ in out]:
                out.append((t, name))
    return out


# A figure's '>' lines ----------------------------------------------------------------------------

def change(body: str, fig: Figure, word: direction.Cue, fail: Callable[[str, str], NoReturn]) -> InDiagram:
    """One '>' line for a figure (its @word already read), or fail(reason)."""
    slow = body.endswith(" " + SLOW)
    body = body.removesuffix(" " + SLOW).strip()
    m = re.fullmatch(rf"{re.escape(fig.id)}\.(\w+)(?: (.*))?", body)
    verb, rest = (m[1], (m[2] or "").strip()) if m else ("", "")
    diagram = DiagramId(fig.id)
    if fig.scene is not None:
        if verb != "cue" or slow:
            fail("no_form", f"{fig.id} is a procedural scene (cast/{fig.id}.py); emit cues with `{fig.id}.cue name [@word]`")
        raw_names = [p.strip() for p in rest.split(",") if p.strip()]
        if not raw_names or len(set(raw_names)) != len(raw_names):
            fail("wrong_arguments", f"{fig.id}.cue names one or more lower_snake cues, each once: `{fig.id}.cue wall_drop @wall`")
        for cname in raw_names:
            if not re.fullmatch(story.NAME, cname):
                fail("malformed_name", f"cue name {cname!r} must be lower_snake")
            if fig.scene.cues and cname not in fig.scene.cues:
                fail("unknown_part", f"{fig.id} has no cue {cname!r}; its cues are {', '.join(sorted(fig.scene.cues))}")
        return SceneCue(diagram, tuple(PartName(p) for p in raw_names), cue=word)
    form = {"show": "fig.show a, b", "hide": "fig.hide a", "quiet": "fig.quiet a", "look": "fig.look a, b",
            "draw": "fig.draw line", "move": "fig.move part -> place (or -> home)", "tint": "fig.tint part accent",
            "write": "fig.write text (its new words)"}
    if verb not in VERBS:
        fail("no_form", f"{fig.id} is a figure; its verbs are {', '.join(VERBS)} ({'; '.join(f.replace('fig', fig.id) for f in form.values())}), "
             f"then optionally {SLOW} and @word")
    def parts_of(s: str) -> list[str]:
        return [p.strip() for p in s.split(",") if p.strip()]

    def known(p: str) -> str:
        if p in fig.parts:
            return p
        old = [q for q in fig.parts if q not in fig.stand_ins]
        near = [q for q in old if q.startswith(p) or p.startswith(q)][:4]
        fail("unknown_part", f"{fig.id} has no part {p!r}" + (f" (did you mean {', '.join(near)}?)" if near else "") +
             f"; its parts are {', '.join(old[:24])}{'…' if len(old) > 24 else ''}")

    if verb in ("show", "hide", "quiet", "look"):
        ps = [known(p) for p in parts_of(rest)]
        if not ps or len(set(ps)) != len(ps):
            fail("wrong_arguments", f"{fig.id}.{verb} names one or more parts, each once: {form[verb].replace('fig', fig.id)}")
        if verb == "look" and len(ps) > LOOK_MOST:
            fail("overfull", f"a look at {len(ps)} parts; it holds at most {LOOK_MOST} at full strength, or it points at nothing: "
                 "look at the group that holds them, or at fewer")
        typed_parts = tuple(PartName(p) for p in ps)
        if verb == "show":
            return Show(diagram, typed_parts, cue=word, slow=slow)
        if verb == "hide":
            return Hide(diagram, typed_parts, cue=word, slow=slow)
        if verb == "quiet":
            return Dim(diagram, typed_parts, cue=word, slow=slow)
        return LightInDiagram(diagram, typed_parts, cue=word, slow=slow)
    if verb == "draw":
        ps = [known(p) for p in parts_of(rest)]
        bad = [p for p in ps if p not in fig.drawn]
        if not ps or bad:
            fail("wrong_target_kind", f"{', '.join(bad) or 'nothing'}: {fig.id}.draw draws a line marked data-draw; "
                 f"its lines are {', '.join(fig.drawn) or 'none (mark a <line>, <polyline> or <path> data-draw)'}")
        return Draw(diagram, tuple(PartName(p) for p in ps), cue=word, slow=slow)
    if verb == "move":
        if "," in rest:
            moves = [change(f"{fig.id}.move {item.strip()}", fig, word, fail) for item in rest.split(",")]
            assert all(isinstance(d, MoveInDiagram) for d in moves)
            first, *others = [d for d in moves if isinstance(d, MoveInDiagram)]
            if len({d.part for d in moves if isinstance(d, MoveInDiagram)}) != len(moves):
                fail("wrong_arguments", "a move names each moving part once")
            return replace(first, slow=slow, peers=tuple((d.part, d.to) for d in others))
        mm = re.fullmatch(rf"({story.NAME}) -> ({story.NAME})", rest)
        if not mm:
            fail("no_form", f"a move is {form['move'].replace('fig', fig.id)}")
        known(mm[1])
        if mm[2] != "home" and mm[2] not in fig.places:
            fail("unknown_place", f"{fig.id} has no place {mm[2]!r}; its places are {', '.join(fig.places) or 'none (a <rect data-place id=…>)'}, or home")
        if mm[2] != "home" and fig.parts[mm[1]] in list(fig.places[mm[2]].ancestors()):
            fail("move_into_itself", f"{mm[2]} is inside {mm[1]}: a part cannot go to a place it carries")
        to: PlaceName | Home = Home() if mm[2] == "home" else PlaceName(mm[2])
        return MoveInDiagram(diagram, PartName(mm[1]), to, cue=word, slow=slow)
    if verb == "tint":
        mm = re.fullmatch(rf"({story.NAME}) (\w+)", rest)
        if not mm or mm[2] not in cast.TOKENS:
            fail("unknown_colour", f"a tint is {form['tint'].replace('fig', fig.id)}, a colour of the film by name: {', '.join(cast.TOKENS)}")
        known(mm[1])
        return Tint(diagram, PartName(mm[1]), Colour(mm[2]), cue=word, slow=slow)
    mm = re.fullmatch(rf"({story.NAME}) \((.*)\)", rest)
    if not mm:
        fail("no_form", f"a write is {form['write'].replace('fig', fig.id)}")
    known(mm[1])
    if fig.parts[mm[1]].tag != "text":
        fail("wrong_target_kind", f"{mm[1]} is not a <text>; only a text is written")
    if not mm[2].strip():
        fail("empty_text", f"{fig.id}.write gives the text new words; to take it away, hide it")
    if gone := missing(mm[2], font_of(fig.parts[mm[1]])[0]):
        fail("missing_glyph", f"{gone!r} is not in {font_of(fig.parts[mm[1]])[0]}, so it would be drawn as a box: write it in letters")
    return Write(diagram, PartName(mm[1]), " ".join(mm[2].split()), cue=word, slow=slow)


def names(fig: Figure) -> set[str]:
    """The film's colours by name that a figure's drawing uses."""
    return {v for n in fig.root.walk() for k, v in n.attrs.items() if k in ("fill", "stroke", "stop-color")} & set(cast.TOKENS)


def confused(used: set[str], look: cast.Look) -> list[str]:
    """A hue name (red, blue: a colour of the subject) and a role (accent: "this one"; warn: "wrong") that look alike
    in this film's look (cast.CONFUSE), both in one figure: a viewer cannot tell which is meant. Each with what to do."""
    out = []
    for h in sorted(used & set(cast.HUE_NAMES)):
        for role in ("warn", "accent"):
            d = cast.distance(look.colours[h], look.colours[role])
            if role in used and d < cast.CONFUSE:
                what = "the warning colour" if role == "warn" else "the accent"
                fix = (f"mark the wrong value another way (crossed out in ink, or say it), or let the film take a look "
                       f"whose warning is not {h}") if role == "warn" else \
                      (f"point at the part with `look` instead of colouring it accent, or let the film take a look whose "
                       f"accent is not {h}")
                out.append(f"in this film {h} and {what} ({role}) look alike ({d:.2f} apart in OKLab, at least "
                           f"{cast.CONFUSE}): {fix}")
    return out


# A figure as a chapter's writer is told it, and the parts a note adds to it --------------------------

MOST_NEW = 6  # new parts one note may ask, across the chapter's figures: a note adds to a picture, it does not draw another
NEAR = 0.85  # a name this close to an old part's (sum_ for sum, to_roots for to_root) is a slip, not a new part


def inventory(fig: Figure) -> list[str]:
    """Each part and place of a figure, one line each, as a chapter's writer is told them: what it is, the words it
    holds, how it starts, so the writer names the part it means."""
    order = paint_order(fig)

    def on(n: Node) -> str:
        """The part a text lies on, as drawn: where its words are seen."""
        if n.tag != "text" or n in fig.on_paper:
            return ""
        pts = ink_box(n, fig.matrix[n])
        s = next((s for s in reversed(order[:order.index(n)]) if s.tag != "text" and filled(s)
                  and _cover(fig, s, fig.matrix, pts) == 1), None)
        p = fig.part_of(s) if s is not None else None
        return f", lying on {p}" if p is not None and p != n.get("id") else ""

    def what(n: Node) -> str:
        words = [content(t) for t in n.walk() if t.tag == "text"]
        kind = ("a text" if n.tag == "text" else "a line drawn along its stroke (draw it)" if n.get("id") in fig.drawn
                else "a group" if n.tag == "g" else f"a {n.tag}")
        said = (f' reading "{words[0]}"' if n.tag == "text" else
                f" holding {', '.join(repr(w) for w in words[:3])}" if words else "")
        start = ", hidden at first" if n.get("id") in fig.hidden else ", dimmed at first" if n.get("id") in fig.quiet else ""
        return f"{kind}{said}{on(n)}{start}"
    return ([f"{p}: {what(n)}" for p, n in fig.parts.items()] +
            [f"{p}: a place (move a part there)" for p in fig.places])


def asked(text: str, plan: story.Plan) -> dict[str, dict[str, str]]:
    """The names a chapter's '>' lines give each figure that it does not have: figure -> {name: kind}, the kind
    read from the verb that names it ("text" written, "line" drawn, "place" moved to, else "part")."""
    out: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        if not line.startswith("> "):
            continue
        body = re.sub(r"\s@\S+$", "", line[2:].strip())
        body = body.removesuffix(" " + SLOW).strip()
        m = re.fullmatch(r"(\w+)\.(\w+)(?: (.*))?", body)
        if not m or m[1] not in plan.figures or m[2] not in VERBS:
            continue
        fig, verb, rest = plan.figures[m[1]], m[2], (m[3] or "").strip()
        names = []
        if verb in ("show", "hide", "quiet", "look", "draw"):
            names = [(p.strip(), "line" if verb == "draw" else "part") for p in rest.split(",") if p.strip()]
        elif verb == "move" and (mm := re.fullmatch(r"(\w+) -> (\w+)", rest)):
            names = [(mm[1], "part")] + ([(mm[2], "place")] if mm[2] != "home" else [])
        elif verb in ("tint", "write") and (mm := re.match(r"(\w+)", rest)):
            names = [(mm[1], "text" if verb == "write" else "part")]
        taken = ids(fig) | set(plan.cast) | set(plan.code) | set(plan.figures)
        for name, kind in names:
            if (name in taken or not re.fullmatch(story.NAME, name) or name in VERBS or name in story.RESERVED
                    or difflib.get_close_matches(name, list(fig.parts) + list(fig.places), 1, NEAR)):
                continue  # a name it has in any role, or an old part's near name: the full parser's to refuse
            got = out.setdefault(fig.id, {})
            if got.get(name, "part") == "part":  # a write or a draw says more than a show
                got[name] = kind
    return out


STUB = {"line": '<path id="{0}" data-draw="" d="M 4 4 L 44 4" fill="none" stroke="none"/>',
        "part": '<path id="{0}" data-hidden="" d="M 4 4 L 44 4" fill="none" stroke="none"/>',
        "text": '<text id="{0}" data-hidden="" x="960" y="540" font-size="48" text-anchor="middle">new</text>',
        "place": '<rect id="{0}" data-place="" x="760" y="340" width="400" height="400"/>'}


def stubbed(
    fig: Figure,
    new: dict[str, str],
    look: cast.Look | None = None,
    *,
    text_min: int | None = None,
) -> Figure:
    """The figure with an unseen stand-in for each new name: what a chapter that names them is read against
    before the drawer has drawn them. What the stand-ins show is excused (story.parse_chapter's `excuse`), and
    no message lists them among the figure's parts (`stand_ins`)."""
    got = parse(fig.id, fig.stands_for, grown(fig.source, "\n".join(STUB[k].format(p) for p, k in new.items())), look, text_min=text_min)
    return replace(got, stand_ins=frozenset(new))


def ids(fig: Figure) -> set[str]:
    """Every id in a drawing, in any role: a part, a place, a marker or a gradient in its defs."""
    return {nid for n in fig.root.walk() if (nid := n.get("id")) is not None and nid}


def end_of(source: str) -> int:
    """Where the root's end tag begins, read by the XML parser: `</svg >` and a comment after the root alike."""
    data, p, at, depth = source.encode(), expat.ParserCreate(), [], [0]

    def start(tag: str, attrs: dict[str, str]) -> None:
        depth[0] += 1

    def end(tag: str) -> None:
        depth[0] -= 1
        if depth[0] == 0:
            at.append(p.CurrentByteIndex)
    p.StartElementHandler, p.EndElementHandler = start, end
    p.Parse(data, True)
    return len(data[:at[0]].decode())


def grown(source: str, added: str) -> str:
    """The drawing with `added` drawn after everything it had: every character before the root's end tag stays
    as it was, and each added line ends as the drawing's own lines do (CRLF in a CRLF drawing)."""
    end, nl = end_of(source), "\r\n" if "\r\n" in source else "\n"
    lead = "" if not source[:end].strip(" \t") or source[:end].rstrip(" \t").endswith("\n") else nl
    return source[:end] + lead + "".join(f"  {x.strip()}{nl}" for x in added.strip().splitlines() if x.strip()) + source[end:]


def additions(answer: str) -> str:
    """A drawer's answer as the elements it adds: fences and a whole <svg> around them taken away."""
    text = re.sub(r"^```\w*\s*$", "", answer.strip(), flags=re.M).strip()
    if m := re.search(r"<svg\b[^>]*>(.*)</svg>", text, re.S):
        text = str(m[1]).strip()
    return text


def _paints(n: Node) -> bool:
    """A text, or a shape whose fill or stroke is drawn: as `paint`, `filled` and `_band` read them."""
    num = lambda k, d: float(n.inherited(k, d).strip().removesuffix("px"))
    if float(n.get("opacity", "1")) <= 0:
        return False
    if n.tag == "text":
        return True
    stroke = n.inherited("stroke", "none") != "none" and num("stroke-opacity", "1") > 0 and num("stroke-width", "1") > 0
    return bool(n.tag in SHAPES and (stroke or filled(n)))


def check_added(fig: Figure, new: dict[str, str], got: Figure, added: str = "") -> None:
    """The drawer added exactly the parts asked for: each new name is in the grown figure, as what its chapter uses
    it for, unseen until its sentence; every element it added is one of them or inside one; no other id. Or a
    Refusal saying what is not so."""
    top = _tree(f'<svg xmlns="http://www.w3.org/2000/svg">{added}</svg>', fig.id).children if added.strip() else []
    if stray := [n for n in top if n.get("id") not in new]:
        sid = stray[0].get("id")
        refuse(fig.id, 0, "unasked_new_part", f"a <{stray[0].tag}>{' id=' + repr(sid) if sid is not None and sid else ' with no id'} "
                          f"was not asked for: add only {', '.join(new)}, each one element (a <g> around several)")
    if extra := sorted(ids(got) - ids(fig) - set(new)):
        refuse(fig.id, 0, "unasked_new_part", f"{', '.join(extra)} was not asked for: add only {', '.join(new)}, and no other id")
    for p, kind in new.items():
        if kind == "place" and p not in got.places:
            refuse(fig.id, 0, "missing_part", f"{p} is a place: a <rect id=\"{p}\" data-place=\"\"/> the size a part has there")
        if kind != "place" and p not in got.parts:
            refuse(fig.id, 0, "missing_part", f"no part {p}: give the element that draws it id=\"{p}\"")
        if kind == "line" and p not in got.drawn:
            refuse(fig.id, got.parts[p].line, "wrong_element_kind", f"{p} is drawn along its length: a <line>, <polyline> or <path> with data-draw")
        if kind == "text" and got.parts[p].tag != "text":
            refuse(fig.id, got.parts[p].line, "wrong_element_kind", f"{p} is written: a <text id=\"{p}\">")
        if kind != "place" and float(got.parts[p].get("opacity", "1")) < 1:
            refuse(fig.id, got.parts[p].line, "invisible_new_part", f"{p} has opacity under 1, so shown it is never seen whole: drop the opacity")
        if kind != "place" and not any(_paints(x) for x in got.parts[p].walk()):
            refuse(fig.id, got.parts[p].line, "invisible_new_part", f"{p} draws nothing: no fill or stroke is seen (none, an opacity of 0 or a "
                                              "width of 0); give it the film's ink")
        if kind != "place" and p not in got.hidden and p not in got.drawn:
            refuse(fig.id, got.parts[p].line, "early_new_part", f"{p} would be seen before its sentence: mark it data-hidden=\"\"")


def _diagram_of(d: Direction) -> str | None:
    """The diagram id a direction targets, or None for stage directions."""
    match d:
        case (Show(diagram=diagram) | Hide(diagram=diagram) | Dim(diagram=diagram)
              | LightInDiagram(diagram=diagram) | Draw(diagram=diagram)
              | MoveInDiagram(diagram=diagram) | Tint(diagram=diagram) | Write(diagram=diagram)
              | SceneCue(diagram=diagram)):
            return diagram
        case Pose() | Light() | Move() | Link() | Exit() | Type() | Mark() | Hold():
            return None
        case _ as never:
            assert_never(never)


def closing_state(fig: Figure, chapter: story.Chapter, initial_state: State | None = None) -> State:
    """The figure's state after all directions targeting it in `chapter` (with transient `lit` cleared)."""
    st = initial_state if initial_state is not None else initial(fig)
    for s in chapter.sentences:
        changed = False
        for c in s.changes:
            if _diagram_of(c) == fig.id:
                st = apply(fig, st, c)
                changed = True
        if changed and st.lit:
            st = replace(st, lit=())
    return replace(st, lit=())


def carried_states(
    plan: story.Plan,
    chapters: Mapping[int, story.Chapter],
) -> dict[int, dict[str, State]]:
    """Map each chapter number `n` to the incoming `{figure_id: State}` it continues from earlier chapters.

    A chapter receives carried state for `fid` only when `fid in chapter.continues` and an earlier chapter
    has already used `fid`. Chapters that continue no figures map to `{}`.
    """
    latest: dict[str, State] = {}
    incoming: dict[int, dict[str, State]] = {}
    for n in sorted(chapters):
        ch = chapters[n]
        ch_in: dict[str, State] = {}
        for fid in ch.continues:
            if fid in latest:
                ch_in[fid] = latest[fid]
        incoming[n] = ch_in
        used_figs = {fid for fid in ch.figures if fid and fid in plan.figures}
        for fid in sorted(used_figs):
            fig = plan.figures[fid]
            latest[fid] = closing_state(fig, ch, ch_in.get(fid))
    return incoming


def state_payload(st: State) -> dict[str, object]:
    """Canonical JSON-serializable representation of a figure `State` for content-addressed cache keys.

    `shown`, `quiet`, `drawn`, `tint`, and `text` are sorted for order independence; `at` preserves
    move insertion order (which determines draw z-order in `ranked`) while omitting returned-home entries.
    """
    return {
        "shown": sorted((k, round(float(v), 6)) for k, v in st.shown.items()),
        "quiet": sorted(st.quiet),
        "at": [[k, v] for k, v in st.at.items() if v],
        "drawn": sorted((k, round(float(v), 6)) for k, v in st.drawn.items()),
        "tint": sorted(st.tint.items()),
        "text": sorted(st.text.items()),
    }


def _in_diagram(d: Direction) -> bool:
    """Whether a direction acts inside a diagram."""
    match d:
        case Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue():
            return True
        case Pose() | Light() | Move() | Link() | Exit() | Type() | Mark() | Hold():
            return False
        case _ as never:
            assert_never(never)


def _tinted_colour(d: Direction) -> Colour | None:
    """The colour a Tint direction introduces, or None for any other direction."""
    match d:
        case Tint(colour=colour):
            return colour
        case (Pose() | Light() | Move() | Link() | Exit() | Type() | Mark() | Hold()
              | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Write() | SceneCue()):
            return None
        case _ as never:
            assert_never(never)


def check_chapter(
    plan: story.Plan,
    beats_fig: Sequence[str],
    sentences: Sequence[story.Sentence],
    lines: Sequence[Sequence[int]],
    beat_lines: Sequence[int],
    intro_at: dict[str, int],
    later: set[str],
    look: cast.Look | None = None,
    *,
    text_min: int | None = None,
    initial_states: Mapping[str, State] | None = None,
    skip_figures: frozenset[str] = frozenset(),
) -> list[story.Refusal]:
    """Each figure beat's state at its start, after each change and after each sentence: what is wrong there,
    refused at the line that made it so. `lines`: sentence index -> its '>' lines' numbers (or its S line's);
    `intro_at`: this chapter's term -> the sentence that introduces it; `later`: terms of later chapters."""
    out: list[story.Refusal] = []
    states: dict[str, State] = dict(initial_states) if initial_states is not None else {}
    said: set[str] = set()
    active_look = look or cast.look(plan)

    def report(line: int, id: str, why: str) -> None:
        if why not in said:
            said.add(why)
            out.append(story.Refusal(line, why, id))

    def early(fig: Figure, st: State, line: int, before: int, when: str) -> None:
        for t, name in terms_shown(fig, st, [*later, *(t for t, j in intro_at.items() if j >= before)]):
            report(line, "early_term", f"figure {fig.id}: {name} shows the term {t!r} {when}, before the sentence that introduces it; "
                         "mark it data-hidden and show it on that sentence")

    for b, fid in enumerate(beats_fig):
        if not fid or fid in skip_figures:
            continue
        fig = plan.figures[fid]
        if fig.scene is not None:
            continue
        st = states.get(fid) or initial(fig)
        ks = [k for k, s in enumerate(sentences) if s.beat == b]
        if not ks:
            continue
        early(fig, st, beat_lines[b], ks[0], "as the beat begins")
        for rid, why in problem_details(fig, st, active_look, text_min=text_min):
            report(beat_lines[b], rid, f"figure {fid}, as the beat begins: {why}")
        for k in ks:
            ch = [c for c in sentences[k].changes if _in_diagram(c)]
            for c in ch:
                if (colour := _tinted_colour(c)) is not None:  # a tint brings its colour into the figure
                    for why in confused(names(fig) | {colour}, active_look):
                        report(lines[k][0], "clashing_colour", f"figure {fid}: {why}")
            for j, c in enumerate(ch):  # every moment of the sentence, not only its end
                st = apply(fig, st, c)
                early(fig, st, lines[k][min(j, len(lines[k]) - 1)], k + 1, "in this sentence")
            for rid, why in problem_details(fig, st, active_look, text_min=text_min):
                report(lines[k][-1], rid, f"figure {fid}, at the end of this sentence: {why}")
            st = replace(st, lit=())
        states[fid] = st
    return out
