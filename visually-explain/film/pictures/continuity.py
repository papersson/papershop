"""Shared text across layouts. Match only a unique, already visible value.

The caller supplies two settled pictures and a clock interval. No narration, new
identity, or reveal time is inferred here. Repeated values are deliberately ambiguous.
"""
from __future__ import annotations

import difflib
import functools
import math
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from xml.sax.saxutils import escape

import uharfbuzz as hb

from .. import figure, screens, story
from . import stage

ET.register_namespace("", "http://www.w3.org/2000/svg")


def _length(n: ET.Element | figure.Node, key: str, default: str = "0") -> float:
    node = n if isinstance(n, figure.Node) else figure.Node(n.tag, dict(n.attrib), 0)
    return figure._float("frame", node, key, n.get(key, default))


@dataclass(frozen=True)
class Text:
    words: str
    x: float
    y: float
    size: float
    family: str
    weight: str
    colour: str
    key: str = ""
    parts: frozenset[str] = frozenset()
    matrix: figure.Matrix = figure.I
    background: tuple[tuple[str, float], ...] = ()
    runs: tuple[tuple[int, int, str], ...] = ()
    opacity: float = 1.0
    offset: int = 0  # start of the matched token in the original line
    turned: bool = False
    width: float = 0.
    origins: tuple[float, ...] = field(default=(), hash=False)
    ink: tuple[tuple[int, stage.Box], ...] = field(default=(), hash=False)  # character index and visible glyph


@dataclass(frozen=True)
class Surface:
    order: int
    bounds: tuple[float, float, float, float]
    node: figure.Node
    matrix: figure.Matrix
    colour: str
    alpha: float
    clips: tuple[tuple[float, float, float, float], ...]
    groups: tuple[int, ...] = ()
    stroke_pad: float = 0.0
    segment: tuple[figure.Point, figure.Point] | None = None

    def overlaps(self, bounds: tuple[float, float, float, float]) -> bool:
        if self.stroke_pad and self.node.tag in ("rect", "circle", "ellipse"):
            p = self.stroke_pad + 1e-6
            expanded = bounds[0] - p, bounds[1] - p, bounds[2] + p, bounds[3] + p
            if replace(self, clips=()).contains(expanded):
                return False  # safely inside a border, with no stroke touching the letters
        if (min(bounds[2], self.bounds[2]) < max(bounds[0], self.bounds[0]) or
                min(bounds[3], self.bounds[3]) < max(bounds[1], self.bounds[1])):
            return False
        return self.segment is None or _segment_touches(self.segment, bounds, self.stroke_pad)

    def contains(self, bounds: tuple[float, float, float, float]) -> bool:
        """Prove a flat surface under the entire label, not just its centre."""
        if any(bounds[0] < c[0] or bounds[1] < c[1] or bounds[2] > c[2] or bounds[3] > c[3] for c in self.clips):
            return False
        n = self.node
        corners = [figure.at(figure.inverse(self.matrix), x, y) for x, y in
                   ((bounds[0], bounds[1]), (bounds[2], bounds[1]), (bounds[2], bounds[3]), (bounds[0], bounds[3]))]
        if n.tag in ("circle", "ellipse"):
            cx, cy = _length(n, "cx"), _length(n, "cy")
            rx = _length(n, "r" if n.tag == "circle" else "rx")
            ry = rx if n.tag == "circle" else _length(n, "ry")
            return rx > 0 and ry > 0 and all(((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1 for x, y in corners)
        if n.tag == "rect":
            x, y, w, h = (_length(n, k) for k in ("x", "y", "width", "height"))
            rx = min(w / 2, _length(n, "rx", n.get("ry", "0")))
            ry = min(h / 2, _length(n, "ry", n.get("rx", "0")))
            return all(x <= px <= x + w and y <= py <= y + h and
                       (rx <= 0 or ry <= 0 or
                        ((px - min(max(px, x + rx), x + w - rx)) / rx) ** 2 +
                        ((py - min(max(py, y + ry), y + h - ry)) / ry) ** 2 <= 1)
                       for px, py in corners)
        if n.tag not in ("polygon", "polyline", "path") or (n.tag == "path" and re.search(r"[CcSsQqTtAa]", n.get("d", ""))):
            return False  # flattened curves cannot prove exact coverage
        rings = figure._rings("frame", n)
        # A boundary through the label means more than one backdrop. This also
        # catches holes and concavities whose corners alone would look covered.
        for pts, _ in rings:
            for a, b in zip(pts, pts[1:] + pts[:1]):
                ax, ay = figure.at(self.matrix, *a)
                bx, by = figure.at(self.matrix, *b)
                if min(ax, bx) < bounds[2] and max(ax, bx) > bounds[0] and min(ay, by) < bounds[3] and max(ay, by) > bounds[1]:
                    return False
        def winding(px: float, py: float) -> int:
            count = 0
            for pts, _ in rings:
                for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
                    cross = (bx - ax) * (py - ay) - (px - ax) * (by - ay)
                    if ay <= py < by and cross > 0:
                        count += 1
                    elif by <= py < ay and cross < 0:
                        count -= 1
            return count
        return all((winding(x, y) % 2 != 0 if n.get("fill-rule") == "evenodd" else winding(x, y) != 0) for x, y in corners)


def _segment_touches(segment: tuple[figure.Point, figure.Point], bounds: tuple[float, float, float, float], pad: float) -> bool:
    """Clip a stroke centreline against the label widened by the stroke bound."""
    a, b = segment
    lo, hi = 0., 1.
    for axis in (0, 1):
        start, end = bounds[axis] - pad, bounds[axis + 2] + pad
        delta = b[axis] - a[axis]
        if delta == 0:
            if not start <= a[axis] <= end:
                return False
        else:
            u, v = sorted(((start - a[axis]) / delta, (end - a[axis]) / delta))
            lo, hi = max(lo, u), min(hi, v)
    return lo <= hi


def _curve(n: figure.Node) -> list[figure.Point] | None:
    """One explicit quadratic/cubic segment: its control hull is an exact enclosure."""
    tokens = re.findall(r"[A-Za-z]|-?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?", n.get("d", ""))
    if len(tokens) not in (8, 10) or tokens[0] != "M" or tokens[3] != ("Q" if len(tokens) == 8 else "C"):
        return None
    # Validate the entire path with the figure reader before using its controls.
    figure._points("frame", n)
    values = [figure._float("frame", n, "d", v) for v in tokens[:3][1:] + tokens[4:]]
    return list(zip(values[::2], values[1::2]))


def _curve_hulls(points: list[figure.Point], depth: int = 4) -> list[list[figure.Point]]:
    if depth == 0:
        return [points]
    levels = [points]
    while len(levels[-1]) > 1:
        levels.append([((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(levels[-1], levels[-1][1:])])
    return (_curve_hulls([row[0] for row in levels], depth - 1) +
            _curve_hulls([row[-1] for row in reversed(levels)], depth - 1))


def _strokes(n: figure.Node, matrix: figure.Matrix, order: int, bounds: tuple[float, float, float, float],
             opacity: float, clips: tuple[tuple[float, float, float, float], ...], groups: tuple[int, ...],
             definitions: dict[str | None, ET.Element]) -> list[Surface]:
    """Overestimate the stroke, retaining the empty interior of ordinary box borders."""
    width = _length(n, "stroke-width", "1") / 2
    alpha = opacity * _length(n, "stroke-opacity", "1")
    if width <= 0 or alpha <= 0:
        return []
    # Each transformed disk is contained by this square; a miter can reach
    # miterlimit times the half-width. Dashes and caps only reduce this bound.
    scale = max(math.hypot(matrix[0], matrix[2]), math.hypot(matrix[1], matrix[3]))
    join = max(1., _length(n, "stroke-miterlimit", "4")) if n.get("stroke-linejoin", "miter") == "miter" else 1.
    pad = width * scale * (max(math.sqrt(2), join) if n.tag not in ("circle", "ellipse", "line") else math.sqrt(2))
    if n.tag == "rect":
        # A rectangle's right-angle miters fit inside its locally widened box.
        pad = width * max(abs(matrix[0]) + abs(matrix[2]), abs(matrix[1]) + abs(matrix[3]))
    curved = n.tag == "path" and re.search(r"[CcSsQqTtAa]", n.get("d", "")) is not None
    controls = _curve(n) if curved else None
    unknown = curved and controls is None
    segments: list[tuple[figure.Point, figure.Point] | None] = []
    if unknown:
        boxes = [(-math.inf, -math.inf, math.inf, math.inf)]
    elif controls is not None:
        pad = width * scale * math.sqrt(2)
        boxes = []
        for hull in _curve_hulls(controls):
            pts = [figure.at(matrix, *p) for p in hull]
            boxes.append((min(p[0] for p in pts) - pad, min(p[1] for p in pts) - pad,
                          max(p[0] for p in pts) + pad, max(p[1] for p in pts) + pad))
    elif n.tag in ("rect", "circle", "ellipse"):
        boxes = [(bounds[0] - pad, bounds[1] - pad, bounds[2] + pad, bounds[3] + pad)]
    else:
        boxes = []
        for points, closed in figure._rings("frame", n):
            pts = [figure.at(matrix, *p) for p in points]
            for a, b in zip(pts, pts[1:] + (pts[:1] if closed else [])):
                boxes.append((min(a[0], b[0]) - pad, min(a[1], b[1]) - pad,
                              max(a[0], b[0]) + pad, max(a[1], b[1]) + pad))
                segments.append((a, b))
    if not segments:
        segments = [None] * len(boxes)
    boxes.extend(_marker_boxes(n, matrix, definitions))
    segments.extend([None] * (len(boxes) - len(segments)))
    result = []
    for box, segment in zip(boxes, segments):
        for c in clips:
            box = max(box[0], c[0]), max(box[1], c[1]), min(box[2], c[2]), min(box[3], c[3])
        result.append(Surface(order, box, n, matrix, "unknown", alpha, clips, groups, 0. if unknown else pad, segment))
    return result


def _marker_boxes(n: figure.Node, matrix: figure.Matrix, definitions: dict[str | None, ET.Element]) -> list[tuple[float, float, float, float]]:
    """The marker viewport bounds its ink; rotate that viewport with each straight endpoint."""
    boxes = []
    for key in ("marker-start", "marker-mid", "marker-end"):
        ref = n.get(key, "none")
        if ref == "none":
            continue
        marker = definitions.get(ref[5:-1])
        curved = n.tag == "path" and re.search(r"[CcSsQqTtAa]", n.get("d", "")) is not None
        controls = _curve(n) if curved else None
        if marker is None or key == "marker-mid" or curved and controls is None:
            raise ValueError("unresolved marker")
        w, h = _length(marker, "markerWidth", "3"), _length(marker, "markerHeight", "3")
        rx, ry = _length(marker, "refX"), _length(marker, "refY")
        if marker.get("viewBox") is not None:
            vb = [figure._float("frame", n, "viewBox", v) for v in marker.get("viewBox", "").replace(',', ' ').split()]
            if len(vb) != 4:
                raise ValueError("unresolved marker viewport")
            scale = min(w / vb[2], h / vb[3])
            rx, ry = (rx - vb[0]) * scale + (w - vb[2] * scale) / 2, (ry - vb[1]) * scale + (h - vb[3] * scale) / 2
        unit = marker.get("markerUnits", "strokeWidth")
        if unit not in ("strokeWidth", "userSpaceOnUse"):
            raise ValueError("unresolved marker units")
        size = _length(n, "stroke-width", "1") if unit == "strokeWidth" else 1.
        for pts, closed in ([(controls, False)] if controls is not None else figure._rings("frame", n)):
            if closed:
                pts += pts[:1]
            if len(pts) < 2:
                raise ValueError("unresolved marker direction")
            a, b = (pts[0], pts[1]) if key == "marker-start" else (pts[-2], pts[-1])
            if a == b:
                raise ValueError("unresolved marker tangent")
            x, y = a if key == "marker-start" else b
            orient = marker.get("orient", "0")
            angle = math.atan2(b[1] - a[1], b[0] - a[0]) if orient == "auto" else math.radians(_length(marker, "orient"))
            c, s = math.cos(angle) * size, math.sin(angle) * size
            m = figure.mul(matrix, (c, s, -s, c, x, y))
            corners = [figure.at(m, px - rx, py - ry) for px, py in ((0, 0), (w, 0), (w, h), (0, h))]
            boxes.append((min(p[0] for p in corners), min(p[1] for p in corners), max(p[0] for p in corners), max(p[1] for p in corners)))
    return boxes


def _flat(colour: str) -> bool:
    return colour in ("black", "white") or re.fullmatch(r"#(?:[\da-fA-F]{3}|[\da-fA-F]{6})", colour) is not None


def _rgb(colour: str) -> tuple[float, ...]:
    colour = {"white": "#ffffff", "black": "#000000"}.get(colour, colour)
    if len(colour) == 4:
        colour = "#" + "".join(c * 2 for c in colour[1:])
    return tuple(int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _mix(a: str, b: str, q: float) -> str:
    if q <= 0 or a == b:
        return a
    if q >= 1:
        return b
    return "#" + "".join(f"{round(255 * (x + (y - x) * q)):02x}" for x, y in zip(_rgb(a), _rgb(b)))


def _luminance(colour: str) -> float:
    return sum(w * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)
               for w, v in zip((.2126, .7152, .0722), _rgb(colour)))


def _colour_mix(a: str, b: str, q: float) -> str:
    """Linear-light colour interpolation preserves same-polarity contrast ratios."""
    if q <= 0 or a == b:
        return a
    if q >= 1:
        return b
    channels = []
    for x, y in zip(_rgb(a), _rgb(b)):
        x, y = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in (x, y))
        v = x + (y - x) * q
        v = 12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055
        channels.append(round(255 * v))
    return '#' + ''.join(f'{v:02x}' for v in channels)


def contrast(a: str, b: str) -> float:
    x, y = sorted((_luminance(a), _luminance(b)))
    return (y + .05) / (x + .05)


def _background(text: Text, paper: str) -> str:
    for colour, alpha in text.background:
        paper = _mix(paper, colour, alpha)
    return paper


def _look(a: Text, b: Text, u: float, duration: float, ink: str, paper: str) -> tuple[str, str, float]:
    """Endpoint colours share the position clock; polarity flips fade through in <=150 ms."""
    q = stage.ease(u)
    endpoint = a if q < .5 else b
    plate = _background(endpoint, paper)
    opposite = (_luminance(endpoint.colour) > _luminance(plate)) != (_luminance(ink) > _luminance(paper))
    # ease(.32) < .2: even the longest fade stays inside the first/last fifth.
    # Quantize down: five sampled fade frames would occupy 1/6 s at 30 Hz.
    fade_time = math.floor(.15 * stage.FPS) / stage.FPS
    window = min(fade_time / max(duration, .001), .32)
    edge = stage.ease(window) if opposite else .2
    p = min(1., (q if q < .5 else 1 - q) / edge)
    background = _colour_mix(plate, paper, p)
    if opposite:
        colour = endpoint.colour if p < .5 else ink
        alpha = abs(2 * p - 1)
    else:
        colour, alpha = _colour_mix(endpoint.colour, ink, p), 1.
        if contrast(colour, background) < 3:
            colour = max((endpoint.colour, ink), key=lambda c: contrast(c, background))
    return background, colour, alpha * (endpoint.opacity + (1 - endpoint.opacity) * p)


def is_value(words: str, family: str) -> bool:
    """Code-styled values and literals, rather than repeated prose category labels."""
    if re.search(r"\s", words.strip()) and re.search(r"[.!?]$", words.strip()):
        return False
    return family == "Geist Mono" or (not re.search(r"\s", words.strip()) and
                                     bool(re.search(r"[\d@=./]", words)))


def token_offsets(source: Text, value: str) -> list[int]:
    """Identifiers and decimal numbers stay whole; punctuation such as % bounds them."""
    if len(value.strip()) < 2 or not is_value(source.words, source.family):
        return []
    return [m.start() for m in re.finditer(r"(?<![\w.])" + re.escape(value) + r"(?![\w.])", source.words)]


def _root(svg: str) -> ET.Element:
    return ET.fromstring(svg if svg.lstrip().startswith("<svg") else f"<svg>{svg}</svg>")


def _texts(root: ET.Element, min_opacity: float = 0.3, *, visible: bool = True) -> list[tuple[ET.Element, Text]]:
    try:
        return _read_texts(root, min_opacity, visible=visible)
    except (story.Refusal, ValueError, ZeroDivisionError, OverflowError):
        return []  # unresolved lengths or geometry cannot establish a visible value


def _read_texts(root: ET.Element, min_opacity: float, *, visible: bool) -> list[tuple[ET.Element, Text]]:
    out: list[tuple[ET.Element, Text]] = []
    definitions = {n.get("id"): n for n in root.iter() if n.get("id") is not None}
    order = {n: i for i, n in enumerate(root.iter())}
    surfaces: list[Surface] = []

    def box(matrix: figure.Matrix, x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
        if matrix[1] == matrix[2] == 0 and matrix[0] > 0 and matrix[3] > 0:
            left, top = figure.at(matrix, x, y)
            return left, top, left + w * matrix[0], top + h * matrix[3]
        points = [figure.at(matrix, px, py) for px, py in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]
        return min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points)

    def clip_box(n: ET.Element, matrix: figure.Matrix) -> tuple[float, float, float, float]:
        clip = definitions.get(n.get("clip-path", "")[5:-1])
        if (clip is None or len(clip) != 1 or clip[0].tag.rsplit("}", 1)[-1] != "rect" or
                clip.get("clipPathUnits", "userSpaceOnUse") != "userSpaceOnUse"):
            raise ValueError("unresolved clip")
        r = clip[0]
        cm = figure.mul(matrix, figure._transform("frame", figure.Node("g", dict(clip.attrib), 0)))
        cm = figure.mul(cm, figure._transform("frame", figure.Node("rect", dict(r.attrib), 0)))
        if abs(cm[1]) + abs(cm[2]) > 1e-6 or _length(r, "rx") or _length(r, "ry") or r.get("clip-path", "none") != "none":
            raise ValueError("clip is not an axis-aligned rectangle")
        return box(cm, *(_length(r, k) for k in ("x", "y", "width", "height")))

    def walk(n: ET.Element, matrix: figure.Matrix, style: dict[str, str], opacity: float, key: str = "",
             parts: frozenset[str] = frozenset(), clips: tuple[tuple[float, float, float, float], ...] = (),
             groups: tuple[int, ...] = ()) -> None:
        key = n.get("data-text-key", n.get("id", key))
        if (nid := n.get("id")) is not None:
            parts = parts | {nid}
        style = style | {k: v for k, v in n.attrib.items() if k in
                         ("font-family", "font-size", "font-weight", "fill", "fill-opacity", "text-anchor", "filter", "mask", "fill-rule",
                          "stroke", "stroke-width", "stroke-opacity", "stroke-linejoin", "stroke-miterlimit", "marker-start", "marker-mid", "marker-end")}
        own_opacity = _length(n, "opacity", "1")
        opacity *= own_opacity
        matrix = figure.mul(matrix, figure._transform("frame", figure.Node("g", dict(n.attrib), 0)))
        tag = n.tag.rsplit("}", 1)[-1]
        if tag in ("g", "svg") and own_opacity < 1:
            groups += (order[n],)
        if tag in ("defs", "mask", "clipPath"):
            return
        if n.get("display") == "none" or n.get("visibility") == "hidden":
            return
        if visible and (style.get("mask", "none") != "none" or style.get("filter", "none") != "none"):
            surfaces.append(Surface(order[n], (-math.inf, -math.inf, math.inf, math.inf),
                                    figure.Node(tag, dict(n.attrib), 0), matrix, "unknown", opacity, ()))
            return
        if tag == "svg":
            x, y = _length(n, "x"), _length(n, "y")
            vb = [figure._float("frame", figure.Node("svg", {}, 0), "viewBox", v)
                  for v in n.get("viewBox", "0 0 1920 1080").replace(",", " ").split()]
            if len(vb) != 4:
                return
            w, h = _length(n, "width", str(vb[2])), _length(n, "height", str(vb[3]))
            clips += (box(matrix, x, y, w, h),)
            sx, sy = w / vb[2], h / vb[3]
            if n.get("preserveAspectRatio", "xMidYMid meet") != "none":
                sx = sy = max(sx, sy) if "slice" in n.get("preserveAspectRatio", "") else min(sx, sy)
            matrix = figure.mul(matrix, (sx, 0, 0, sy, x - vb[0] * sx + (w - vb[2] * sx) / 2,
                                         y - vb[1] * sy + (h - vb[3] * sy) / 2))
        if n.get("clip-path", "none") != "none":
            try:
                clips += (clip_box(n, matrix),)
            except ValueError:
                if visible:
                    raise  # decline unknown endpoints, keep their ink as an obstacle
        if tag == "line" and "data-mark" in n.attrib:
            return  # the stage's underline belongs to the text, not its backdrop
        if visible and (tag in figure.SHAPES or tag in ("image", "use", "foreignObject")):
            node = figure.Node(tag, style | dict(n.attrib), 0)
            unknown = (tag not in figure.SHAPES or style.get("filter", "none") != "none" or style.get("mask", "none") != "none" or
                       (tag == "path" and re.search(r"[CcSsQqTtAa]", n.get("d", "")) is not None))
            if unknown:
                bounds = (-math.inf, -math.inf, math.inf, math.inf)
            elif tag in ("circle", "ellipse"):
                cx, cy = figure.at(matrix, _length(n, "cx"), _length(n, "cy"))
                rx = _length(n, "r" if tag == "circle" else "rx")
                ry = rx if tag == "circle" else _length(n, "ry")
                dx, dy = math.hypot(matrix[0] * rx, matrix[2] * ry), math.hypot(matrix[1] * rx, matrix[3] * ry)
                bounds = cx - dx, cy - dy, cx + dx, cy + dy
            else:
                points = [figure.at(matrix, *p) for p in figure._points("frame", node)]
                bounds = min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points)
            def clipped(bounds: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
                for c in clips:
                    bounds = max(bounds[0], c[0]), max(bounds[1], c[1]), min(bounds[2], c[2]), min(bounds[3], c[3])
                return bounds
            if tag != "line" and style.get("fill", "black") != "none":
                alpha = opacity * _length(node, "fill-opacity", "1")
                surfaces.append(Surface(order[n], clipped(bounds), node, matrix, "unknown" if unknown else style.get("fill", "black"), alpha, clips, groups))
            if style.get("stroke", "none") != "none":
                surfaces.extend(_strokes(node, matrix, order[n], bounds, opacity, clips, groups, definitions))
        if tag == "text" or "data-value" in n.attrib:
            text_node = figure.Node("text", {"font-size": "48"} | style, 0)
            if opacity * _length(text_node, "fill-opacity", "1") < min_opacity:
                return
            words = n.get("data-value", "".join(n.itertext()))
            rotated = abs(matrix[1]) + abs(matrix[2]) > 1e-6
            if not words or (rotated and visible):
                return  # rotated labels are not travelling values
            family, _, normal_weight, _ = figure.font_of(text_node)
            size = _length(text_node, "font-size")
            weight = str(normal_weight)
            if "data-value" in n.attrib and len(n):
                anchor = n[0]
                layout = _written_layout(n, words, family, normal_weight, size)
            else:
                anchor = n
                layout = _shape(words, family, normal_weight)
            width = layout.width * size
            x = _length(anchor, "x") + _length(anchor, "dx") - figure.ANCHOR.get(style.get("text-anchor", "start"), 0) * width
            y = _length(anchor, "y") + _length(anchor, "dy")
            # Clip individual glyphs to the nested SVG viewports. A partially
            # visible line still protects the ink inside its own camera view.
            ink = []
            for index, (dx, dy, w, h) in layout.ink:
                left, top, right, bottom = box(matrix, x + dx * size, y + dy * size, w * size, h * size)
                for l, t, r, b in clips:
                    left, top, right, bottom = max(l, left), max(t, top), min(r, right), min(b, bottom)
                if left < right and top < bottom:
                    ink.append((index, (left, top, right - left, bottom - top)))
            x, y = figure.at(matrix, x, y)
            size *= abs(matrix[0])
            origins = tuple(x + dx * size for dx in layout.origins)
            bounds = (x, y - size, x + width * abs(matrix[0]), y + size * .25)
            if visible and any(bounds[0] < c[0] or bounds[1] < c[1] or bounds[2] > c[2] or bounds[3] > c[3] for c in clips):
                return
            behind = [s for s in surfaces if s.alpha > 0 and s.overlaps(bounds)]
            if visible and any(sum(g in s.groups for s in behind) > 1 for s in behind for g in s.groups):
                return  # group opacity applies once to its composited children, never to each surface
            if visible and (any(not _flat(s.colour) or not s.contains(bounds) for s in behind) or
                            not _flat(style.get("fill", "#ffffff")) or style.get("filter", "none") != "none"):
                return
            background = tuple((s.colour, s.alpha) for s in behind)
            runs = []
            offset = 0
            def spans(piece: ET.Element, colour: str) -> None:
                nonlocal offset
                colour = piece.get("fill", colour)
                if piece.text is not None:
                    runs.append((offset, offset + len(piece.text), colour))
                    offset += len(piece.text)
                for child in piece:
                    spans(child, colour)
                    if child.tail is not None:
                        runs.append((offset, offset + len(child.tail), colour))
                        offset += len(child.tail)
            spans(n, style.get("fill", "#ffffff"))
            out.append((n, Text(words, x, y, size, family, weight, style.get("fill", "#ffffff"), key, parts, matrix,
                                background, tuple(runs), opacity * _length(text_node, "fill-opacity", "1"),
                                turned=rotated, width=width * abs(matrix[0]), origins=origins, ink=tuple(ink))))
            return
        for i, child in enumerate(n):
            walk(child, matrix, style, opacity, f"{key}/{i}", parts, clips, groups)

    walk(root, figure.I, {}, 1.0)
    if visible:
        out = [(n, v) for n, v in out if not any(s.order > order[n] and s.alpha > 0 and
               s.overlaps((v.x, v.y - figure.ASCENT * v.size, v.x + v.width, v.y + figure.DESCENT * v.size))
               for s in surfaces)]
    return out


@functools.lru_cache(maxsize=128)
def texts(svg: str) -> tuple[Text, ...]:
    return tuple(t for _, t in _texts(_root(svg)))


def _placement(a: Text, b: Text, q: float) -> tuple[float, float, float]:
    # Leaving over a prefix for a lower row: clear the line vertically before
    # crossing, then straighten out again to enter the destination from above.
    if a.offset and b.x < a.x and b.y - a.y >= 3 * max(a.size, b.size):
        return (a.x + (b.x - a.x) * stage.ease((q - .2) / .6),
                a.y + (b.y - a.y) * q, a.size + (b.size - a.size) * q)
    control = min(a.y, b.y) - stage.ARC * math.hypot(b.x - a.x, b.y - a.y)
    return (a.x + (b.x - a.x) * q,
            (1 - q) ** 2 * a.y + 2 * q * (1 - q) * control + q * q * b.y,
            a.size + (b.size - a.size) * q)


def _plate(a: Text, b: Text, q: float) -> stage.Box:
    x, y, size = _placement(a, b, q)
    family = a.family if q < .8 else b.family
    weight = round(int(a.weight) + (int(b.weight) - int(a.weight)) * q)
    return x - 3, y - size, _shape(b.words, family, weight).width * size + 6, 1.25 * size


@functools.cache
def _font(name: str) -> hb.Font:
    return hb.Font(hb.Face((screens.FONTS / name).read_bytes()))


@dataclass(frozen=True)
class _Layout:
    width: float
    origins: tuple[float, ...]
    ink: tuple[tuple[int, stage.Box], ...]


@functools.lru_cache(maxsize=4096)
def _shape(words: str, family: str, weight: int) -> _Layout:
    """Use one shaping pass for the anchor, token positions and glyph ink, in ems."""
    weights = screens.WEIGHTS if family == "Geist" else {400: "GeistMono-Regular.otf", 500: "GeistMono-Medium.otf"}
    font = _font(weights[min(weights, key=lambda w: abs(w - weight))])
    buf = hb.Buffer()
    buf.add_str(words)
    buf.guess_segment_properties()
    hb.shape(font, buf)
    em = font.face.upem
    pen = 0
    origins: dict[int, float] = {}
    ink = []
    for glyph, pos in zip(buf.glyph_infos, buf.glyph_positions):
        origins.setdefault(glyph.cluster, pen / em)
        ext = font.get_glyph_extents(glyph.codepoint)
        if ext and ext.width and ext.height:
            x = pen + pos.x_offset + ext.x_bearing
            y = -pos.y_offset - ext.y_bearing
            ink.append((glyph.cluster, (x / em, y / em, ext.width / em, -ext.height / em)))
        pen += pos.x_advance
    # Ligatures share the origin of their cluster.
    offsets = []
    origin = 0.
    for i in range(len(words)):
        origin = origins.get(i, origin)
        offsets.append(origin)
    return _Layout(pen / em, tuple(offsets), tuple(ink))


def _written_layout(node: ET.Element, words: str, family: str, weight: int, size: float) -> _Layout:
    """_written places each non-space explicitly, even before its first write."""
    first = _length(node[0], "x")
    children = iter(node)
    origins = []
    ink = []
    pen = 0.
    for i, ch in enumerate(words):
        glyph = _shape(ch, family, weight)
        if ch != " ":
            child = next(children, None)
            if child is None:
                raise ValueError("missing written letter")
            pen = (_length(child, "x") - first) / size
            if _length(child, "opacity", "1") > 0:
                ink.extend((i, (pen + x, y, w, h)) for _, (x, y, w, h) in glyph.ink)
        origins.append(pen)
        pen += glyph.width
    return _Layout(pen, tuple(origins), tuple(ink))


def _covers(plate: stage.Box, label: Text) -> bool:
    return any(stage._overlaps(plate, box) for _, box in label.ink)


def _source(label: Text, a: Text) -> bool:
    if label.key != a.key or label.turned or abs(label.y - a.y) > 1 or not label.words.startswith(a.words, a.offset):
        return False
    return abs(label.origins[a.offset] - a.x) <= 1


def _destination(label: Text, b: Text) -> bool:
    return not label.turned and label.words == b.words and label.key == b.key


def _progress(u: float, duration: float) -> float:
    # Register exactly one source frame even for cues between frame boundaries.
    return 0. if u < min(1., 1 / (stage.FPS * max(duration, .001))) else u


@dataclass(frozen=True)
class Flight:
    source: Text
    dest: Text
    start: float  # a seam parks the source here until cue
    cue: float
    end: float
    diagram: str | None = None  # None for a seam, drawn over both pictures
    parked: Text | None = None  # previous picture's source before a retained copy

    def progress(self, t: float) -> float:
        return max(0., (t - self.cue) / (self.end - self.cue)) if self.end > self.cue else 1.


def handoff(first: Flight, second: Flight) -> bool:
    return (abs(first.end - second.start) < stage.EPS and first.dest.key == second.source.key
            and first.dest.words == second.source.words and abs(first.dest.x - second.source.x) < 1
            and abs(first.dest.y - second.source.y) < 1)


def obstacles(svg: str) -> list[Text]:
    # Even fading labels and labels on nonuniform backgrounds can be covered.
    return [t for _, t in _texts(_root(svg), min_opacity=.001, visible=False) if t.ink]


def clear_flights(flights: list[Flight], picture: Callable[[int], tuple[str, list[stage.Box]]]) -> list[Flight]:
    """Plan once on the encoded clock. A rejected flight reveals its destination
    normally, so check the newly exposed words before accepting the others."""
    frames: dict[int, dict[Flight, stage.Box]] = {}
    blocked: set[Flight] = set()

    # Inspect the complete backdrop only at landing. On the way even a
    # partly visible label on an uneven ground counts as an obstacle.
    scene = functools.cache(picture)
    labels_in = functools.cache(obstacles)

    # The cue selects the element. A later move (including its holder's move)
    # determines where that element will be on the actual landing frame.
    landed = []
    for f in flights:
        duration = f.end - f.cue
        if duration < 1 / stage.FPS:
            landed.append(f)
            continue
        last = math.ceil(f.end * stage.FPS)
        target = next((t for t in texts(scene(last)[0]) if _destination(t, f.dest)), None)
        if target is None:
            continue  # hidden, rewritten or no longer a safe endpoint
        f = replace(f, dest=target)
        landed.append(f)
        for i in range(math.ceil(f.start * stage.FPS), last + 1):
            u = _progress(f.progress(i / stage.FPS), duration)
            source = f.parked if f.parked is not None and i / stage.FPS < f.cue else f.source
            plate = _plate(source, f.dest, stage.ease(u))
            x, y, w, h = plate
            if x < 0 or y < 0 or x + w > stage.WIDTH or y + h > stage.HEIGHT:
                blocked.add(f)
                break
            frames.setdefault(i, {})[f] = plate
    # The ordinary drawing includes incoming values that the overlay hides.
    # A second trip cannot borrow one until its registration frame.
    for f in landed:
        if any(other is not f and other.start <= f.start < other.end - stage.EPS
               and other.end - other.cue >= 1 / stage.FPS and other.dest.key == f.source.key
               for other in landed):
            blocked.add(f)
    while True:
        rejected: set[Flight] = set()
        for i, plates in frames.items():
            active = [f for f in plates if f not in blocked]
            if not active:
                continue
            svg, boxes = scene(i)
            occupied = list(boxes)
            for label in labels_in(svg):
                if any(_destination(label, f.dest) for f in active):
                    continue
                hidden = [(a.offset, a.offset + len(a.words)) for f in active
                          for a in (f.source, f.parked if i / stage.FPS < f.cue else None)
                          if a is not None and _source(label, a)
                          and (f.diagram is None or i / stage.FPS < f.cue or _covers(plates[f], a))]
                occupied.extend(box for index, box in label.ink if not any(lo <= index < hi for lo, hi in hidden))
            for j, f in enumerate(active):
                if any(stage._overlaps(plates[f], box) for box in occupied):
                    rejected.add(f)
                for other in active[:j]:
                    if stage._overlaps(plates[f], plates[other]) and not (handoff(f, other) or handoff(other, f)):
                        rejected.update((f, other))
        if not rejected:
            return [f for f in landed if f not in blocked]
        blocked.update(rejected)


@functools.lru_cache(maxsize=256)
def candidates(before: str, after: str, destinations: frozenset[str] | None = None) -> list[tuple[Text, Text]]:
    old, new = texts(before), texts(after)
    out: list[tuple[Text, Text]] = []
    arriving = [b for b in new if not any(a.words == b.words and math.hypot(a.x - b.x, a.y - b.y) < 1 for a in old)]
    for dest in arriving:
        if len(dest.words.strip()) < 2 or sum(t.words == dest.words for t in arriving) != 1:
            continue
        if not is_value(dest.words, dest.family) or (destinations is not None and dest.key not in destinations and not dest.parts & destinations):
            continue
        sources = [(t, offset) for t in old for offset in token_offsets(t, dest.words)]
        if len(sources) != 1:
            continue
        source, offset = sources[0]
        x = source.origins[offset]
        ink = tuple((i - offset, box) for i, box in source.ink if offset <= i < offset + len(dest.words))
        colour = next((c for start, end, c in source.runs if start <= offset < end), source.colour)
        if not _flat(colour):
            continue
        out.append((replace(source, words=dest.words, x=x, colour=colour, offset=offset, ink=ink), dest))
    return out


@functools.lru_cache(maxsize=256)
def pairs(before: str, after: str, destinations: frozenset[str] | None = None, *, duration: float = 1.8) -> list[tuple[Text, Text]]:
    flights = [Flight(a, b, 0, 0, duration, "") for a, b in candidates(before, after, destinations)]
    return [(f.source, f.dest) for f in clear_flights(flights, lambda i: (after, []))]


def _hide(node: ET.Element, label: Text, source: Text) -> None:
    """Hide a range without changing advances, including syntax spans and their tails."""
    if label.words == source.words:
        node.set("opacity", "0")
        return
    start, end = source.offset, source.offset + len(source.words)
    if "data-value" in node.attrib:  # _written omits spaces and positions each glyph
        for child, i in zip(node, (i for i, ch in enumerate(label.words) if ch != " ")):
            if start <= i < end:
                child.set("opacity", "0")
        return

    offset = 0

    def visit(parent: ET.Element) -> None:
        nonlocal offset
        children = list(parent)
        for previous in [None, *children]:
            if previous is not None:
                visit(previous)
            words = (parent.text if previous is None else previous.tail) or ""
            lo, hi = max(0, start - offset), min(len(words), end - offset)
            offset += len(words)
            if lo >= hi:
                continue
            # resvg ignores plain opacity on tspans.
            hidden = ET.Element("tspan", {"fill-opacity": "0"})
            hidden.text, hidden.tail = words[lo:hi], words[hi:]
            if previous is None:
                parent.text = words[:lo]
                parent.insert(0, hidden)
            else:
                previous.tail = words[:lo]
                parent.insert(list(parent).index(previous) + 1, hidden)
    visit(node)


def carry(before: str, after: str, canvas: str, u: float, ink: str, *, copy: bool = True,
          destinations: frozenset[str] | None = None, paper: str = "#ffffff", duration: float = 1.8,
          planned: Flight | None = None) -> str:
    """Draw each new unambiguous value once, travelling above the current picture."""
    if duration < 1 / stage.FPS:
        return canvas  # no flight: the ordinary reveal has already landed
    matched = [(planned.source, planned.dest)] if planned else pairs(before, after, destinations, duration=duration)
    if not matched:
        return canvas
    # Keep one encoded frame of the settled copy, then hand over unchanged.
    # This preserves the cue-time landing even when the cue falls between frames.
    if u >= 1 + 1 / (stage.FPS * max(duration, .001)):
        return canvas
    u = _progress(u, duration)
    root = _root(canvas)
    q = stage.ease(u)
    for node, text in _texts(root, min_opacity=.001, visible=False):
        if any(_destination(text, b) for _, b in matched):
            node.set("opacity", "0")
        for a, b in matched:
            if _source(text, a) and (not copy or _covers(_plate(a, b, q), a)):
                _hide(node, text, a)
        if planned and planned.parked and not copy and _source(text, planned.parked):
            _hide(node, text, planned.parked)
    if planned and planned.parked and not copy:
        matched = [(planned.parked, planned.dest)]
    overlay = []
    for a, b in matched:
        x, y, size = _placement(a, b, q)
        family = a.family if q < .8 else b.family
        weight = str(round(int(a.weight) + (int(b.weight) - int(a.weight)) * q))
        background, colour, alpha = _look(a, b, u, duration, ink, paper)
        left, top, width, height = _plate(a, b, q)
        overlay.append(f'<rect data-carry-plate="" x="{left:.3f}" y="{top:.3f}" width="{width:.3f}" '
                       f'height="{height:.3f}" fill="{background}"/>')
        opacity = f' opacity="{alpha:.6f}"' if alpha < 1 else ''
        overlay.append(f'<text data-carry="" x="{x:.3f}" y="{y:.3f}" font-family="{escape(family)}" '
                       f'font-size="{size:.3f}" font-weight="{weight}" fill="{colour}"{opacity}>{escape(b.words)}</text>')
    body = "".join(ET.tostring(child, encoding="unicode") for child in root) + "".join(overlay)
    if not canvas.lstrip().startswith("<svg"):
        return body
    attrs = " ".join(f'{k}="{escape(v)}"' for k, v in root.attrib.items())
    return f'<svg xmlns="http://www.w3.org/2000/svg" {attrs}>{body}</svg>'


def rewrite(before: str, after: str, u: float, canvas: str | None = None) -> str:
    """Keep matching glyphs when an existing stage label or field is replaced."""
    old = tuple(t for _, t in _texts(_root(before), min_opacity=0.001, visible=False) if not t.turned)
    root = _root(canvas if canvas is not None else after)
    targets = {t.key: t for _, t in _texts(_root(after), min_opacity=0.001, visible=False)}
    changed = False
    for node, current in _texts(root, min_opacity=0.001, visible=False):
        b = targets.get(current.key, current)
        if b.turned or current.turned:
            continue
        candidates = [a for a in old if a.key == b.key and a.family == b.family and abs(a.y - b.y) < 1
                      and abs(a.size - b.size) < 1 and abs(a.x - b.x) < max(a.size * len(a.words), b.size * len(b.words)) / 2]
        if len(candidates) != 1 or candidates[0].words == b.words:
            continue
        a = candidates[0]
        changed = True
        letters: list[tuple[str, float, float]] = []
        xa = [a.x + screens.advance(a.words[:i], a.size, a.family, int(a.weight)) for i in range(len(a.words))]
        xb = [b.x + screens.advance(b.words[:i], b.size, b.family, int(b.weight)) for i in range(len(b.words))]
        for op, i, j, k, l in difflib.SequenceMatcher(None, a.words, b.words, autojunk=False).get_opcodes():
            if op == "equal":
                letters.extend((b.words[k + d], xa[i + d] + (xb[k + d] - xa[i + d]) * stage.ease(u), 1.0) for d in range(j - i))
            else:
                letters.extend((a.words[d], xa[d], 1 - stage.ease(u / .45)) for d in range(i, j))
                letters.extend((b.words[d], xb[d], stage.ease((u - .55) / .45)) for d in range(k, l))
        node.tag = "g"
        node.text = None
        node[:] = []
        node.attrib.pop("data-value", None)
        node.set("data-replacement", b.words)
        node.set("text-anchor", "start")
        for ch, x, alpha in letters:
            if ch.isspace() or alpha <= .002:
                continue
            x, y = figure.at(figure.inverse(b.matrix), x, b.y)
            child = ET.SubElement(node, "text", {"x": f"{x:.3f}", "y": f"{y:.3f}", "font-size": str(b.size / abs(b.matrix[0])),
                                  "font-family": b.family, "font-weight": b.weight, "fill": b.colour,
                                  "opacity": f"{alpha:.3f}", "data-match": ""})
            child.text = ch
    return ET.tostring(root, encoding="unicode") if changed else (canvas if canvas is not None else after)
