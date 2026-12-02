"""Figures: a picture built for one idea, as one full-frame SVG with named parts that a chapter speaks to.

A figure is a cast member whose drawing is the whole frame (DESIGN.md, "Figures"). Its drawing is
`cast/<id>.svg` in the film's folder: 1920x1080, colours by the film's names, type in Geist or Geist
Mono, parts named by `id`, some hidden at first (`data-hidden`), some lines drawn along their length
(`data-draw`), and places a part can go to (`data-place`). A chapter's `>` lines say what happens to the
parts; every coordinate stays in the drawing. This module reads a drawing, reads a figure's `>` lines,
and keeps the state a figure is in after each sentence, so the parser can refuse what would be wrong at
the end of one. The pictures' module `pictures/figure.py` puts the same changes on the clock.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from xml.parsers import expat

from . import cast, screens, story

W, H = 1920, 1080
VERBS = ("show", "hide", "quiet", "look", "draw", "move", "tint", "write")
SLOW = "slowly"  # the one pace word: the stage doubles the change's time
LOOK_MOST = 3  # parts a look holds at full strength. The three invented figures look at two at most; at rest
               # they show 13 parts at once at full strength, so no number limits a figure that is not looking
FONTS = ("Geist", "Geist Mono")  # all the rasteriser has
ASCENT, DESCENT = 0.72, 0.22  # of a font's size, a line of type's box above and below its baseline: Geist's
                              # capitals reach 0.70, its descenders 0.20
SLACK = 2.0  # px: a text this close to a box's edge, the frame's or another text's, still clears it
CARD_FONT = 80  # px of a card's one line, Geist SemiBold: twice the value pills, read at a glance
CARD_WIDTH = 0.88 * W  # the safe width (stage.SAFE): a card's line fits inside it, or is refused
CARD_WORDS = 8  # a card is a heading, not a sentence: read in two seconds without a voice

# Elements a drawing may hold. Anything else is refused with its reason: what makes the same text give other
# frames (a file, a script, a style sheet, a font), what the runtime cannot measure, and motion of its own.
TAGS = {"svg", "g", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text", "defs", "marker",
        "linearGradient", "radialGradient", "stop", "clipPath", "mask", "title", "desc"}
SHAPES = {"rect", "circle", "ellipse", "line", "polyline", "polygon", "path"}
REFUSED = {
    "image": "an <image> brings a file from outside the drawing; draw it",
    "script": "a script can make the same drawing give other frames",
    "style": "a style sheet can bring fonts and files from outside; write each attribute on its element",
    "foreignObject": "foreign content is drawn by no one here",
    "use": "<use> draws a copy the runtime cannot measure or speak to; draw the element again",
    "a": "a link has no place in a frame", "iframe": "an iframe brings a page from outside",
    "tspan": "a <tspan> cannot be measured or written to; one <text> is one line of one style",
    "textPath": "text along a path cannot be measured; set it on a straight line",
    "font": "fonts are Geist and Geist Mono, which the rasteriser has", "font-face": "fonts are Geist and Geist Mono",
    "filter": "filters are slow and differ by renderer; draw the effect", "switch": "a <switch> picks by the viewer",
    "animate": "motion is the chapter's: say it with a '>' line", "animateTransform": "motion is the chapter's",
    "animateMotion": "motion is the chapter's", "set": "motion is the chapter's", "video": "a video is a file outside",
    "audio": "sound is the chapter's",
}
DATA = {"data-hidden", "data-draw", "data-place", "data-app"}
COLOURS = ("fill", "stroke", "stop-color", "color", "flood-color", "lighting-color")
TRANSFORM = re.compile(r"\s*(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)\s*,?")
NUMBER = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?(?:px)?$")
I = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mul(m, n):
    """m after n, as SVG's matrix(a b c d e f)."""
    a, b, c, d, e, f = m
    return (a * n[0] + c * n[1], b * n[0] + d * n[1], a * n[2] + c * n[3], b * n[2] + d * n[3],
            a * n[4] + c * n[5] + e, b * n[4] + d * n[5] + f)


def at(m, x, y):
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def inverse(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


def scale_of(m) -> float:
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))


def fit(part_box, place_box):
    """The absolute map that puts a part's box in a place's, centred, as large as the place holds."""
    bx, by, bw, bh = part_box
    px, py, pw, ph = place_box
    s = min(pw / max(bw, 1e-9), ph / max(bh, 1e-9))
    return (px + pw / 2, py + ph / 2, s)


@dataclass(eq=False)
class Node:
    tag: str
    attrs: dict
    line: int
    parent: "Node | None" = None
    children: list = field(default_factory=list)
    text: str = ""

    def get(self, k, default=None):
        return self.attrs.get(k, default)

    def inherited(self, k, default=None):
        n = self
        while n is not None:
            if k in n.attrs:
                return n.attrs[k]
            n = n.parent
        return default

    def ancestors(self):
        n = self.parent
        while n is not None:
            yield n
            n = n.parent

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


@dataclass(eq=False)
class Figure:
    id: str
    stands_for: str
    source: str  # the drawing as written: what the cache key holds
    root: Node
    parts: dict  # id -> Node, in the drawing's order
    places: dict  # id -> (x, y, w, h), absolute
    drawn: dict  # id -> the line's length in its own units, for the lines drawn along their length
    hidden: tuple  # parts that start hidden
    texts: tuple  # every <text> Node outside defs, in order
    rects: tuple  # every drawn <rect> Node outside defs: the boxes a text can start in
    matrix: dict = field(default_factory=dict)  # Node -> its absolute matrix as drawn

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self.parts)

    def part_of(self, node: Node) -> list[str]:
        """The parts a node is in, itself first if it is one."""
        return [n.get("id") for n in [node, *node.ancestors()] if n.get("id") in self.parts]


def refuse(fid: str, line: int, why: str):
    raise story.Refusal(line, f"cast/{fid}.svg: {why}")


def _tree(text: str, fid: str) -> Node:
    if m := re.search(r"<!DOCTYPE|<!ENTITY", text):
        refuse(fid, text[:m.start()].count("\n") + 1, "no DOCTYPE or ENTITY: an entity can bring a file from outside")
    p = expat.ParserCreate()
    stack, top = [], []

    def start(tag, attrs):
        n = Node(tag, dict(attrs), p.CurrentLineNumber, stack[-1] if stack else None)
        (stack[-1].children if stack else top).append(n)
        stack.append(n)

    def data(s):
        if stack:
            stack[-1].text += s

    def pi(target, data_):
        refuse(fid, p.CurrentLineNumber, f"a processing instruction <?{target} …?> can bring a style sheet from outside")

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, lambda tag: stack.pop(), data
    p.ProcessingInstructionHandler = pi
    try:
        p.Parse(text, True)
    except expat.ExpatError as e:
        refuse(fid, e.lineno, f"not well-formed XML: {expat.ErrorString(e.code)}")
    return top[0]


def _num(fid, n: Node, k: str, default=None) -> float:
    v = n.get(k)
    if v is None:
        if default is None:
            refuse(fid, n.line, f"<{n.tag}> needs {k}")
        return default
    if not NUMBER.match(v.strip()):
        refuse(fid, n.line, f"{k}={v!r}: a number of pixels in the 1920x1080 frame")
    return float(v.strip().removesuffix("px"))


def _transform(fid, n: Node):
    s = n.get("transform", "")
    if TRANSFORM.sub("", s).strip():
        refuse(fid, n.line, f"transform={s!r}: matrix, translate, scale, rotate, skewX or skewY only")
    m = I
    for name, args in TRANSFORM.findall(s):
        try:
            v = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        except ValueError:
            refuse(fid, n.line, f"transform={s!r}: its arguments are numbers")
        k = {"matrix": (6,), "translate": (1, 2), "scale": (1, 2), "rotate": (1, 3), "skewX": (1,), "skewY": (1,)}[name]
        if len(v) not in k:
            refuse(fid, n.line, f"{name} takes {' or '.join(map(str, k))} numbers")
        if name == "matrix":
            t = tuple(v)
        elif name == "translate":
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale":
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate":
            a = math.radians(v[0])
            cx, cy = (v[1], v[2]) if len(v) == 3 else (0, 0)
            t = mul((1, 0, 0, 1, cx, cy), mul((math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0), (1, 0, 0, 1, -cx, -cy)))
        else:
            k_ = math.tan(math.radians(v[0]))
            t = (1, 0, k_, 1, 0, 0) if name == "skewX" else (1, k_, 0, 1, 0, 0)
        m = mul(m, t)
    if abs(m[0] * m[3] - m[1] * m[2]) < 1e-9:
        refuse(fid, n.line, f"transform={s!r} flattens what it holds to nothing")
    return m


def _points(fid, n: Node) -> list[tuple[float, float]]:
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
        try:
            v = [float(x) for x in re.split(r"[\s,]+", n.get("points", "").strip()) if x]
        except ValueError:
            v = []
        if len(v) < 4 or len(v) % 2:
            refuse(fid, n.line, f"<{t}> points are pairs of numbers, two pairs at least")
        return list(zip(v[0::2], v[1::2]))
    if t == "path":
        got = cast._path(n.get("d", ""), n.line)
        if got is None:
            refuse(fid, n.line, f"path d={n.get('d', '')[:40]!r} cannot be read; M L H V C S Q T A Z and numbers")
        return [tuple(p) for line, _ in got[1] for p in line]
    return []


def length(fid, n: Node) -> float:
    """A line's length in its own units, curves flattened: how far `draw` has to go."""
    if n.tag == "path":
        got = cast._path(n.get("d", ""), n.line)
        lines = got[1] if got else []
    else:
        pts = _points(fid, n)
        lines = [(pts, n.tag == "polygon")]
    total = 0.0
    for pts, closed in lines:
        pts = [tuple(p) for p in pts] + ([tuple(pts[0])] if closed else [])
        total += sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    return total


def content(n: Node) -> str:
    return " ".join(n.text.split())


def font_of(n: Node) -> tuple[str, float, float, str]:
    """A text's family, size, weight and anchor, as it inherits them."""
    family = n.inherited("font-family", "Geist").strip().strip("'\"")
    size = float(n.inherited("font-size", "16").strip().removesuffix("px"))
    weight = n.inherited("font-weight", "400").strip()
    weight = {"normal": 400, "bold": 700}.get(weight, None) or float(weight)
    return family, size, weight, n.inherited("text-anchor", "start").strip()


ANCHOR = {"start": 0.0, "middle": 0.5, "end": 1.0}


def text_box(n: Node, m, text: str | None = None) -> tuple[tuple[float, float, float, float], float]:
    """A text's box in the frame under the matrix m, measured by Geist's own advances (screens.advance), and
    its size there in px."""
    family, size, _, anchor = font_of(n)
    text = content(n) if text is None else text
    w = screens.advance(text, size, "Geist Mono" if family == "Geist Mono" else "Geist")
    x, y = float(n.get("x", "0").removesuffix("px")), float(n.get("y", "0").removesuffix("px"))
    x0 = x - ANCHOR.get(anchor, 0.0) * w
    corners = [at(m, cx, cy) for cx, cy in ((x0, y - ASCENT * size), (x0 + w, y - ASCENT * size),
                                            (x0 + w, y + DESCENT * size), (x0, y + DESCENT * size))]
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)), size * scale_of(m)


def box_of(fid, nodes, matrix) -> tuple[float, float, float, float]:
    pts = []
    for n in nodes:
        m = matrix[n]
        if n.tag == "text":
            (x, y, w, h), _ = text_box(n, m)
            pts += [(x, y), (x + w, y + h)]
        elif n.tag in SHAPES:
            pts += [at(m, *p) for p in _points(fid, n)]
    if not pts:
        return (0.0, 0.0, 1.0, 1.0)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(max(xs) - min(xs), 1.0), max(max(ys) - min(ys), 1.0))


def _in_defs(n: Node) -> bool:
    return any(a.tag in ("defs", "marker", "clipPath", "mask", "linearGradient", "radialGradient") for a in [n, *n.ancestors()])


def parse(fid: str, stands_for: str, text: str) -> Figure:
    """A figure's drawing, read and checked, or a story.Refusal naming its line."""
    root = _tree(text, fid)
    if root.tag != "svg":
        refuse(fid, root.line, "a figure's drawing is one <svg> element")
    vb = " ".join(root.get("viewBox", "").replace(",", " ").split())
    size = (root.get("width", "").removesuffix("px"), root.get("height", "").removesuffix("px"))
    if vb not in ("", "0 0 1920 1080") or not vb and size != ("1920", "1080"):
        refuse(fid, root.line, f'a figure is the whole frame: viewBox="0 0 {W} {H}", width="{W}" height="{H}"')
    ids, parts, places, drawn, hidden, texts, rects, matrix = {}, {}, {}, {}, [], [], [], {}
    for n in root.walk():
        if n.tag in REFUSED:
            refuse(fid, n.line, REFUSED[n.tag])
        if n.tag not in TAGS:
            refuse(fid, n.line, f"<{n.tag}> is not drawn here; a figure is made of {', '.join(sorted(TAGS - {'svg'}))}")
        for k, v in n.attrs.items():
            if k == "style":
                refuse(fid, n.line, "no style attribute: write each property as its own attribute (fill=\"ink\")")
            if k.endswith("href") or k in ("src", "font"):
                refuse(fid, n.line, f"{k}= brings something from outside the drawing")
            if k.startswith("on"):
                refuse(fid, n.line, f"{k}= is a script")
            if k.startswith("data-") and k not in DATA:
                refuse(fid, n.line, f"{k}: the drawing's marks are {', '.join(sorted(DATA))}")
            if "url(" in v and not re.fullmatch(r"\s*url\(#[\w-]+\)\s*", v):
                refuse(fid, n.line, f"{k}={v!r}: only url(#id), a reference inside the drawing")
            if k == "font-family":
                fam = [x.strip().strip("'\"") for x in v.split(",")]
                if len(fam) != 1 or fam[0] not in FONTS:
                    refuse(fid, n.line, f"font-family={v!r}: type is Geist or Geist Mono, the only fonts the frames have")
            if k in COLOURS:
                app = next((a.get("data-app") for a in [n, *n.ancestors()] if a.get("data-app")), None)
                ok = v in cast.TOKENS or v in ("none", "currentColor") or v.startswith("url(#") or \
                    app is not None and v in screens.PALETTES[app] and isinstance(screens.PALETTES[app][v], str)
                if not ok:
                    own = f", or inside this {app} window its own colours ({', '.join(k_ for k_, c in screens.PALETTES[app].items() if isinstance(c, str))})" if app else ""
                    refuse(fid, n.line, f"{k}={v!r}: colours are the film's, by name: {', '.join(cast.TOKENS)} or none{own}")
            if k == "font-weight" and not re.fullmatch(r"normal|bold|[1-9]00", v.strip()):
                refuse(fid, n.line, f"font-weight={v!r}: 400, 500 or 600 (normal, bold)")
            if k in ("opacity", "fill-opacity", "stroke-opacity") and not NUMBER.match(v.strip()):
                refuse(fid, n.line, f"{k}={v!r}: a number from 0 to 1")
            if k == "data-app" and v not in screens.APPS:
                refuse(fid, n.line, f"data-app={v!r}: an application is one of {', '.join(screens.APPS)}")
        if n.tag == "text":
            if n.children:
                refuse(fid, n.line, REFUSED["tspan"])
            for k in ("x", "y"):
                if len(n.get(k, "0").replace(",", " ").split()) != 1:
                    refuse(fid, n.line, f"a text has one {k}: one line, placed once")
                _num(fid, n, k, 0.0)
            if not NUMBER.match(n.inherited("font-size", "16").strip()):
                refuse(fid, n.line, "font-size is a number of pixels")
            fam, fs, _, anchor = font_of(n)
            if anchor not in ANCHOR:
                refuse(fid, n.line, f"text-anchor={anchor!r}: start, middle or end")
            if fam not in FONTS:
                refuse(fid, n.line, f"font-family={fam!r}: type is Geist or Geist Mono")
            if not content(n):
                refuse(fid, n.line, "an empty text: write its words, or leave it out")
        matrix[n] = mul(matrix[n.parent], _transform(fid, n)) if n.parent is not None else _transform(fid, n)
        pid = n.get("id")
        if pid is not None:
            if pid in ids:
                refuse(fid, n.line, f"id {pid!r} is also on line {ids[pid]}; each part has its own name")
            ids[pid] = n.line
        if _in_defs(n):
            continue
        if "data-place" in n.attrs:
            if n.tag != "rect" or not pid:
                refuse(fid, n.line, "a place is a <rect> with an id: where a part can go, and how large it is there")
            if pid in story.RESERVED or pid in VERBS or not re.fullmatch(story.NAME, pid):
                refuse(fid, n.line, f"place {pid!r}: a name is lower_snake and not a verb")
            places[pid] = n
            continue
        if any("data-place" in a.attrs for a in n.ancestors()):
            continue
        if pid is not None and n is not root:
            if not re.fullmatch(story.NAME, pid) or pid in story.RESERVED or pid in VERBS or pid == SLOW:
                refuse(fid, n.line, f"part {pid!r}: a part's name is lower_snake and not {', '.join(sorted({*VERBS, *story.RESERVED, SLOW}))}")
            parts[pid] = n
        if "data-hidden" in n.attrs:
            if pid is None or n is root:
                refuse(fid, n.line, "data-hidden is on a part with an id: something hidden is shown by name")
            hidden.append(pid)
        if n.tag in SHAPES:
            _points(fid, n)  # every shape can be measured, or its line is sent back
        if "data-draw" in n.attrs:
            if n.tag not in ("line", "polyline", "polygon", "path") or not pid:
                refuse(fid, n.line, "data-draw is on a <line>, <polyline>, <polygon> or <path> with an id: a line drawn along its length")
            if (L := length(fid, n)) < 1:
                refuse(fid, n.line, f"{pid} has no length to draw")
            drawn[pid] = L
        if n.tag == "text":
            texts.append(n)
        if n.tag == "rect":
            rects.append(n)
    if not parts:
        refuse(fid, root.line, "no parts: give the things a chapter speaks to an id")
    fig = Figure(fid, stands_for, text, root, parts, {}, drawn, tuple(hidden), tuple(texts), tuple(rects), matrix)
    fig.places.update({p: box_of(fid, [n], matrix) for p, n in places.items()})
    for n in texts:  # wherever a text ends up, it is drawn at its own size or larger, in the frame
        (x, y, w, h), px = text_box(n, matrix[n])
        if px < _floor() - 1e-6:
            refuse(fid, n.line, f"{content(n)[:30]!r} is set at {px:.0f} px; words on screen are at least {_floor()} px "
                                "(stage.TEXT_MIN: a phone shows the frame at a third)")
        if x < -SLACK or y < -SLACK or x + w > W + SLACK or y + h > H + SLACK:
            refuse(fid, n.line, f"{content(n)[:30]!r} runs out of the frame ({x:.0f}, {y:.0f}, {w:.0f} x {h:.0f} by Geist's advances)")
    if first := problems(fig, initial(fig)):
        refuse(fig.id, 0, f"as the figure is first seen, {first[0]}")
    return fig


def _floor() -> float:
    from .pictures import stage  # the stage's own floor for words on screen
    return stage.TEXT_MIN


# A figure's state after each sentence ------------------------------------------------------------

@dataclass(frozen=True)
class State:
    shown: dict  # part -> 1.0 shown or 0.0 hidden
    quiet: frozenset  # parts gone quiet
    at: dict  # part -> place it rests in ("" where it was drawn)
    drawn: dict  # line -> 0.0 or 1.0
    tint: dict  # part -> colour name
    text: dict  # text part -> what it reads
    lit: tuple = ()  # the parts a look puts at full strength, until its sentence ends


def initial(fig: Figure) -> State:
    return State({p: 0.0 if p in fig.hidden else 1.0 for p in fig.parts}, frozenset(), {}, {p: 0.0 for p in fig.drawn},
                 {}, {p: content(n) for p, n in fig.parts.items() if n.tag == "text"})


def apply(fig: Figure, st: State, c: story.Change) -> State:
    """The state after one change."""
    verb, parts = c.verb[2:], [p.strip() for p in c.what.split(",")]
    if verb in ("show", "quiet"):
        return replace(st, shown={**st.shown, **{p: 1.0 for p in parts}},
                       quiet=st.quiet | set(parts) if verb == "quiet" else st.quiet - set(parts))
    if verb == "hide":
        return replace(st, shown={**st.shown, **{p: 0.0 for p in parts}})
    if verb == "look":
        return replace(st, lit=tuple(parts))
    if verb == "draw":
        return replace(st, drawn={**st.drawn, **{p: 1.0 for p in parts}}, shown={**st.shown, **{p: 1.0 for p in parts}})
    if verb == "move":
        part, _, place = c.what.partition(">")
        return replace(st, at={**st.at, part: "" if place == "home" else place})
    if verb == "tint":
        return replace(st, tint={**st.tint, parts[0]: c.value})
    if verb == "write":
        return replace(st, text={**st.text, parts[0]: c.value})
    return st


def moved(fig: Figure, part: str, where) -> tuple:
    """The absolute map that puts a part at `where`: a place's name, "" for where it was drawn, or (x, y, s),
    the part's centre and its scale there."""
    nodes = list(fig.parts[part].walk())
    bx, by, bw, bh = box_of(fig.id, nodes, fig.matrix)
    if where == "":
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    x, y, s = fit((bx, by, bw, bh), fig.places[where]) if isinstance(where, str) else where
    cx, cy = bx + bw / 2, by + bh / 2
    return (s, 0.0, 0.0, s, x - s * cx, y - s * cy)


def matrices(fig: Figure, moves: dict) -> dict:
    """Each node's matrix with the parts moved: `moves` is part -> an absolute map, applied to the part as drawn
    and to everything in it."""
    if not moves:
        return fig.matrix
    out = {}
    for n in fig.root.walk():
        m = fig.matrix[n]
        for a in [n, *n.ancestors()]:  # a moved ancestor carries it
            if (pid := a.get("id")) in moves and pid in fig.parts:
                m = mul(moves[pid], m)
        out[n] = m
    return out


def visible(fig: Figure, n: Node, shown: dict) -> float:
    """How much of a node shows: the product of its parts' presence, nothing for a place or a definition."""
    v = 0.0 if n.get("opacity") is not None and float(n.get("opacity")) <= 0 else 1.0
    for a in [n, *n.ancestors()]:
        if (pid := a.get("id")) in shown:
            v *= shown[pid]
    return v


def view(fig: Figure, st: State) -> tuple[dict, dict, dict]:
    """What a state shows: each node's matrix, each text's words, and how much each text shows."""
    m = matrices(fig, {p: moved(fig, p, w) for p, w in st.at.items() if w})
    words = {n: st.text.get(n.get("id"), content(n)) for n in fig.texts}
    seen = {n: visible(fig, n, st.shown) for n in fig.texts}
    return m, words, seen


def type_problems(fig: Figure, m: dict, words: dict, seen: dict, rects_seen=None) -> list[str]:
    """What is wrong with the type a figure shows, in one view: words under the floor, out of the frame, run
    out of the box they start in, or over other words."""
    out, boxes = [], {}
    for n in fig.texts:
        if seen[n] <= 0.01:
            continue
        (x, y, w, h), px = text_box(n, m[n], words[n])
        boxes[n] = (x, y, w, h)
        name = _name(n, words[n])
        if px < _floor() - 1e-6:
            out.append(f"{name} is shown at {px:.0f} px; words on screen are at least {_floor()} px: give its place more room")
        if x < -SLACK or y < -SLACK or x + w > W + SLACK or y + h > H + SLACK:
            out.append(f"{name} runs out of the frame")
        anchor = font_of(n)[3]
        start =(x if anchor == "start" else x + w / 2 if anchor == "middle" else x + w, y + h / 2)
        for r in fig.rects:
            if rects_seen is not None and rects_seen.get(r, 1.0) <= 0.01:
                continue
            rx, ry, rw, rh = box_of(fig.id, [r], m)
            inside = rx <= start[0] <= rx + rw and ry <= start[1] <= ry + rh
            if inside and (x < rx - SLACK or y < ry - SLACK or x + w > rx + rw + SLACK or y + h > ry + rh + SLACK):
                over = max(rx - x, ry - y, x + w - rx - rw, y + h - ry - rh)
                out.append(f"{name} starts inside the box on line {r.line}{' (' + r.get('id') + ')' if r.get('id') else ''} "
                           f"and runs {over:.0f} px out of it: shorten it, set it smaller or make the box larger")
    order = list(boxes)
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            p, q = boxes[a], boxes[b]
            if words[a] == words[b] and all(abs(u - v) < 1 for u, v in zip(p, q)):
                continue  # a copy lying on what it copies reads as one: it has not left yet
            if p[0] + SLACK < q[0] + q[2] and q[0] + SLACK < p[0] + p[2] and p[1] + SLACK < q[1] + q[3] and q[1] + SLACK < p[1] + p[3]:
                out.append(f"{_name(a, words[a])} and {_name(b, words[b])} overlap while both can be read: hide one, or move it")
    return out


def _name(n: Node, words: str) -> str:
    return f"{n.get('id') or 'the text on line ' + str(n.line)} ({words[:24]!r})"


def problems(fig: Figure, st: State) -> list[str]:
    """What is wrong with the type a state shows: at the end of a sentence, or as the figure is first seen."""
    m, words, seen = view(fig, st)
    return type_problems(fig, m, words, seen, {r: visible(fig, r, st.shown) for r in fig.rects})


def terms_shown(fig: Figure, st: State, terms) -> list[tuple[str, str]]:
    """(term, the text that shows it) for each of `terms` written in a text the state shows."""
    _, words, seen = view(fig, st)
    return [(t, _name(n, words[n])) for n in fig.texts if seen[n] > 0.01 for t in terms if story._uses(words[n], t)]


# A figure's '>' lines ----------------------------------------------------------------------------

def change(body: str, fig: Figure, word, fail) -> story.Change:
    """One '>' line for a figure (its @word already read), or fail(reason)."""
    slow = body.endswith(" " + SLOW)
    body = body.removesuffix(" " + SLOW).strip()
    m = re.fullmatch(rf"{re.escape(fig.id)}\.(\w+)(?: (.*))?", body)
    verb, rest = (m[1], (m[2] or "").strip()) if m else ("", "")
    form = {"show": "fig.show a, b", "hide": "fig.hide a", "quiet": "fig.quiet a", "look": "fig.look a, b",
            "draw": "fig.draw line", "move": "fig.move part -> place (or -> home)", "tint": "fig.tint part accent",
            "write": "fig.write text (its new words)"}
    if verb not in VERBS:
        fail(f"{fig.id} is a figure; its verbs are {', '.join(VERBS)} ({'; '.join(f.replace('fig', fig.id) for f in form.values())}), "
             f"then optionally {SLOW} and @word")
    parts_of = lambda s: [p.strip() for p in s.split(",") if p.strip()]

    def known(p):
        if p in fig.parts:
            return p
        near = [q for q in fig.parts if q.startswith(p) or p.startswith(q)][:4]
        fail(f"{fig.id} has no part {p!r}" + (f" (did you mean {', '.join(near)}?)" if near else "") +
             f"; its parts are {', '.join(list(fig.parts)[:24])}{'…' if len(fig.parts) > 24 else ''}")

    if verb in ("show", "hide", "quiet", "look"):
        ps = [known(p) for p in parts_of(rest)]
        if not ps or len(set(ps)) != len(ps):
            fail(f"{fig.id}.{verb} names one or more parts, each once: {form[verb].replace('fig', fig.id)}")
        if verb == "look" and len(ps) > LOOK_MOST:
            fail(f"a look at {len(ps)} parts; it holds at most {LOOK_MOST} at full strength, or it points at nothing: "
                 "look at the group that holds them, or at fewer")
        return story.Change("f." + verb, fig.id, ",".join(ps), word=word, slow=slow)
    if verb == "draw":
        ps = [known(p) for p in parts_of(rest)]
        bad = [p for p in ps if p not in fig.drawn]
        if not ps or bad:
            fail(f"{', '.join(bad) or 'nothing'}: {fig.id}.draw draws a line marked data-draw; "
                 f"its lines are {', '.join(fig.drawn) or 'none (mark a <line>, <polyline> or <path> data-draw)'}")
        return story.Change("f.draw", fig.id, ",".join(ps), word=word, slow=slow)
    if verb == "move":
        mm = re.fullmatch(rf"({story.NAME}) -> ({story.NAME})", rest)
        if not mm:
            fail(f"a move is {form['move'].replace('fig', fig.id)}")
        known(mm[1])
        if mm[2] != "home" and mm[2] not in fig.places:
            fail(f"{fig.id} has no place {mm[2]!r}; its places are {', '.join(fig.places) or 'none (a <rect data-place id=…>)'}, or home")
        return story.Change("f.move", fig.id, f"{mm[1]}>{mm[2]}", word=word, slow=slow)
    if verb == "tint":
        mm = re.fullmatch(rf"({story.NAME}) (\w+)", rest)
        if not mm or mm[2] not in cast.TOKENS:
            fail(f"a tint is {form['tint'].replace('fig', fig.id)}, a colour of the film by name: {', '.join(cast.TOKENS)}")
        known(mm[1])
        return story.Change("f.tint", fig.id, mm[1], mm[2], word=word, slow=slow)
    mm = re.fullmatch(rf"({story.NAME}) \((.*)\)", rest)
    if not mm:
        fail(f"a write is {form['write'].replace('fig', fig.id)}")
    known(mm[1])
    if fig.parts[mm[1]].tag != "text":
        fail(f"{mm[1]} is not a <text>; only a text is written")
    if not mm[2].strip():
        fail(f"{fig.id}.write gives the text new words; to take it away, hide it")
    return story.Change("f.write", fig.id, mm[1], " ".join(mm[2].split()), word=word, slow=slow)


def check_chapter(plan, beats_fig, sentences, lines, beat_lines, intro_at, later) -> list[story.Refusal]:
    """Each figure beat's state at its start and after each sentence: what is wrong there, refused at the line
    that made it so. `lines`: sentence index -> its '>' lines' numbers (or its S line's); `intro_at`: this
    chapter's term -> the sentence that introduces it; `later`: terms of later chapters, never shown here."""
    out, states, said = [], {}, set()

    def report(line, why):
        if why not in said:
            said.add(why)
            out.append(story.Refusal(line, why))

    for b, fid in enumerate(beats_fig):
        if not fid:
            continue
        fig = plan.figures[fid]
        st = states.get(fid) or initial(fig)
        ks = [k for k, s in enumerate(sentences) if s.beat == b]
        if not ks:
            continue
        for t, name in terms_shown(fig, st, [*later, *(t for t, k in intro_at.items() if k >= ks[0])]):
            report(beat_lines[b], f"figure {fid}: {name} shows the term {t!r} as the beat begins, before the sentence that "
                                  "introduces it; mark it data-hidden and show it on that sentence")
        for why in problems(fig, st):
            report(beat_lines[b], f"figure {fid}, as the beat begins: {why}")
        for k in ks:
            for c in sentences[k].changes:
                if c.verb.startswith("f."):
                    st = apply(fig, st, c)
            line = lines[k][-1]
            for t, name in terms_shown(fig, st, [*later, *(t for t, j in intro_at.items() if j > k)]):
                report(line, f"figure {fid}: {name} shows the term {t!r} before the sentence that introduces it; "
                             "show it on that sentence")
            for why in problems(fig, st):
                report(line, f"figure {fid}, at the end of this sentence: {why}")
            st = replace(st, lit=())
        states[fid] = st
    return out
