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
from dataclasses import dataclass, replace
from xml.sax.saxutils import escape

from .. import figure, screens
from . import stage

ET.register_namespace("", "http://www.w3.org/2000/svg")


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


@dataclass(frozen=True)
class Surface:
    order: int
    bounds: tuple[float, float, float, float]
    node: figure.Node
    matrix: figure.Matrix
    colour: str
    alpha: float
    clips: tuple[tuple[float, float, float, float], ...]

    def overlaps(self, bounds: tuple[float, float, float, float]) -> bool:
        return (min(bounds[2], self.bounds[2]) > max(bounds[0], self.bounds[0]) and
                min(bounds[3], self.bounds[3]) > max(bounds[1], self.bounds[1]))

    def contains(self, bounds: tuple[float, float, float, float]) -> bool:
        """Prove a flat surface under the entire label, not just its centre."""
        if any(bounds[0] < c[0] or bounds[1] < c[1] or bounds[2] > c[2] or bounds[3] > c[3] for c in self.clips):
            return False
        n = self.node
        corners = [figure.at(figure.inverse(self.matrix), x, y) for x, y in
                   ((bounds[0], bounds[1]), (bounds[2], bounds[1]), (bounds[2], bounds[3]), (bounds[0], bounds[3]))]
        if n.tag in ("circle", "ellipse"):
            cx, cy = float(n.get("cx", "0")), float(n.get("cy", "0"))
            rx = float(n.get("r" if n.tag == "circle" else "rx", "0"))
            ry = rx if n.tag == "circle" else float(n.get("ry", "0"))
            return rx > 0 and ry > 0 and all(((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1 for x, y in corners)
        if n.tag == "rect":
            x, y, w, h = (float(n.get(k, "0")) for k in ("x", "y", "width", "height"))
            rx = min(w / 2, float(n.get("rx", n.get("ry", "0"))))
            ry = min(h / 2, float(n.get("ry", n.get("rx", "0"))))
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
    out: list[tuple[ET.Element, Text]] = []
    definitions = {n.get("id"): n for n in root.iter() if n.get("id") is not None}
    order = {n: i for i, n in enumerate(root.iter())}
    surfaces: list[Surface] = []

    def box(matrix: figure.Matrix, x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
        points = [figure.at(matrix, px, py) for px, py in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]
        return min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points)

    def walk(n: ET.Element, matrix: figure.Matrix, style: dict[str, str], opacity: float, key: str = "",
             parts: frozenset[str] = frozenset(), clips: tuple[tuple[float, float, float, float], ...] = ()) -> None:
        key = n.get("id", key)
        if (nid := n.get("id")) is not None:
            parts = parts | {nid}
        style = style | {k: v for k, v in n.attrib.items() if k in
                         ("font-family", "font-size", "font-weight", "fill", "fill-opacity", "text-anchor", "filter", "mask", "fill-rule")}
        opacity *= float(n.get("opacity", "1"))
        matrix = figure.mul(matrix, figure._transform("frame", figure.Node("g", dict(n.attrib), 0)))
        tag = n.tag.rsplit("}", 1)[-1]
        if tag in ("defs", "mask", "clipPath"):
            return
        if visible and (n.get("display") == "none" or n.get("visibility") == "hidden"):
            return
        if visible and (style.get("mask", "none") != "none" or style.get("filter", "none") != "none"):
            surfaces.append(Surface(order[n], (-math.inf, -math.inf, math.inf, math.inf),
                                    figure.Node(tag, dict(n.attrib), 0), matrix, "unknown", opacity, ()))
            return
        if tag == "svg":
            x, y = float(n.get("x", "0")), float(n.get("y", "0"))
            vb = [float(v) for v in n.get("viewBox", "0 0 1920 1080").replace(",", " ").split()]
            w, h = float(n.get("width", str(vb[2]))), float(n.get("height", str(vb[3])))
            clips += (box(matrix, x, y, w, h),)
            sx, sy = w / vb[2], h / vb[3]
            if n.get("preserveAspectRatio", "xMidYMid meet") != "none":
                sx = sy = max(sx, sy) if "slice" in n.get("preserveAspectRatio", "") else min(sx, sy)
            matrix = figure.mul(matrix, (sx, 0, 0, sy, x - vb[0] * sx + (w - vb[2] * sx) / 2,
                                         y - vb[1] * sy + (h - vb[3] * sy) / 2))
        if visible and n.get("clip-path", "none") != "none":
            clip = definitions.get(n.get("clip-path", "")[5:-1])
            if clip is None or len(clip) != 1 or clip[0].tag.rsplit("}", 1)[-1] != "rect":
                surfaces.append(Surface(order[n], (-math.inf, -math.inf, math.inf, math.inf),
                                        figure.Node(tag, dict(n.attrib), 0), matrix, "unknown", opacity, ()))
                return  # unknown clipping cannot establish a wholly visible source
            r = clip[0]
            clips += (box(matrix, *(float(r.get(k, "0")) for k in ("x", "y", "width", "height"))),)
        if (tag in figure.SHAPES and tag != "line" and style.get("fill", "black") != "none") or tag in ("image", "use", "foreignObject"):
            node = figure.Node(tag, style | dict(n.attrib), 0)
            unknown = (tag not in figure.SHAPES or style.get("filter", "none") != "none" or style.get("mask", "none") != "none" or
                       (tag == "path" and re.search(r"[CcSsQqTtAa]", n.get("d", "")) is not None))
            if unknown:
                bounds = (-math.inf, -math.inf, math.inf, math.inf)
            elif tag in ("circle", "ellipse"):
                cx, cy = figure.at(matrix, float(n.get("cx", "0")), float(n.get("cy", "0")))
                rx = float(n.get("r" if tag == "circle" else "rx", "0"))
                ry = rx if tag == "circle" else float(n.get("ry", "0"))
                dx, dy = math.hypot(matrix[0] * rx, matrix[2] * ry), math.hypot(matrix[1] * rx, matrix[3] * ry)
                bounds = cx - dx, cy - dy, cx + dx, cy + dy
            else:
                points = [figure.at(matrix, *p) for p in figure._points("frame", node)]
                bounds = min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points)
            for clip in clips:
                bounds = max(bounds[0], clip[0]), max(bounds[1], clip[1]), min(bounds[2], clip[2]), min(bounds[3], clip[3])
            alpha = opacity * float(style.get("fill-opacity", "1"))
            surfaces.append(Surface(order[n], bounds, node, matrix, "unknown" if unknown else style.get("fill", "black"), alpha, clips))
        if tag == "text" or "data-value" in n.attrib:
            if opacity * float(style.get("fill-opacity", "1")) < min_opacity:
                return
            words = n.get("data-value", "".join(n.itertext()))
            if not words or abs(matrix[1]) + abs(matrix[2]) > 1e-6:
                return  # rotated labels are not travelling values
            family, size, normal_weight, _ = figure.font_of(figure.Node("text", {"font-size": "48"} | style, 0))
            weight = str(normal_weight)
            width = screens.advance(words, size, family, int(weight))
            anchor = n[0] if "data-value" in n.attrib and len(n) else n
            x = float(anchor.get("x", "0")) - figure.ANCHOR.get(style.get("text-anchor", "start"), 0) * width
            x, y = figure.at(matrix, x, float(anchor.get("y", "0")))
            size *= abs(matrix[0])
            bounds = (x, y - size, x + width * abs(matrix[0]), y + size * .25)
            if visible and any(bounds[0] < c[0] or bounds[1] < c[1] or bounds[2] > c[2] or bounds[3] > c[3] for c in clips):
                return
            behind = [s for s in surfaces if s.alpha > 0 and s.overlaps(bounds)]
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
                                background, tuple(runs), opacity * float(style.get("fill-opacity", "1")))))
            return
        for i, child in enumerate(n):
            walk(child, matrix, style, opacity, f"{key}/{i}", parts, clips)

    walk(root, figure.I, {}, 1.0)
    if visible:
        out = [(n, v) for n, v in out if not any(s.order > order[n] and s.alpha > 0 and
               s.overlaps((v.x, v.y - .72 * v.size, v.x + screens.advance(v.words, v.size, v.family, int(v.weight)), v.y))
               for s in surfaces)]
    return out


@functools.lru_cache(maxsize=128)
def texts(svg: str) -> tuple[Text, ...]:
    return tuple(t for _, t in _texts(_root(svg)))


@functools.lru_cache(maxsize=256)
def pairs(before: str, after: str, destinations: frozenset[str] | None = None) -> list[tuple[Text, Text]]:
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
        prefix = source.words[:offset]
        x = source.x + screens.advance(prefix, source.size, source.family, int(source.weight))
        colour = next((c for start, end, c in source.runs if start <= offset < end), source.colour)
        if not _flat(colour):
            continue
        out.append((replace(source, words=dest.words, x=x, colour=colour), dest))
    return out


def carry(before: str, after: str, canvas: str, u: float, ink: str, *, copy: bool = True,
          destinations: frozenset[str] | None = None, paper: str = "#ffffff", duration: float = 1.8) -> str:
    """Draw each new unambiguous value once, travelling above the current picture."""
    if duration <= 0:
        return canvas  # no flight: the ordinary reveal has already landed
    matched = pairs(before, after, destinations)
    if not matched:
        return canvas
    # Keep one encoded frame of the settled copy, then hand over unchanged.
    # This preserves the cue-time landing even when the cue falls between frames.
    if u >= 1 + 1 / (stage.FPS * max(duration, .001)):
        return canvas
    # A cue between frame boundaries still gets one exactly registered source frame.
    if 0 <= u < min(1., 1 / (stage.FPS * max(duration, .001))):
        u = 0.
    root = _root(canvas)
    q = stage.ease(u)
    def placement(a: Text, b: Text) -> tuple[float, float, float]:
        return (a.x + (b.x - a.x) * q,
                (1 - q) ** 2 * a.y + 2 * q * (1 - q) * (min(a.y, b.y) - stage.ARC * math.hypot(b.x - a.x, b.y - a.y)) + q * q * b.y,
                a.size + (b.size - a.size) * q)

    for node, text in _texts(root, min_opacity=0.001, visible=False):
        if any(text.words == b.words and ((b.key and text.key == b.key) or math.hypot(text.x - b.x, text.y - b.y) < 1)
               for _, b in matched):
            node.set("opacity", "0")
        for source, dest in matched:
            x, y, size = placement(source, dest)
            width = screens.advance(dest.words, size, source.family, int(source.weight))
            source_width = screens.advance(source.words, source.size, source.family, int(source.weight))
            touching = (x - 3 < source.x + source_width and x + width + 3 > source.x and
                        y - size < source.y + source.size * .25 and y + size * .25 > source.y - source.size)
            if copy and not touching:
                continue  # restore a retained source once the departing plate clears it
            if text.key != source.key:
                continue
            if source.words not in text.words or abs(text.y - source.y) > 1:
                continue
            if text.words == source.words:
                node.set("opacity", "0")
                continue
            for piece in list(node.iter()):
                if piece.text is not None and source.words in piece.text:
                    prefix, suffix = piece.text.split(source.words, 1)
                    piece.text = prefix
                    hidden = ET.Element("tspan", {"opacity": "0"})
                    hidden.text, hidden.tail = source.words, suffix
                    piece.insert(0, hidden)
    # Hidden incoming text may not be in _texts yet. Suppress it by its exact content;
    # an already visible source remains a source (copying a value does not delete it).
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "text" and node.get("opacity") != "0":
            value = "".join(node.itertext())
            if any(value == b.words for _, b in matched):
                current = next((t for n, t in _texts(root) if n is node), None)
                if current is None:
                    node.set("opacity", "0")
    overlay = []
    for a, b in matched:
        x, y, size = placement(a, b)
        family = a.family if q < .8 else b.family
        weight = str(round(int(a.weight) + (int(b.weight) - int(a.weight)) * q))
        background, colour, alpha = _look(a, b, u, duration, ink, paper)
        width = screens.advance(b.words, size, family, int(weight))
        overlay.append(f'<rect data-carry-plate="" x="{x - 3:.3f}" y="{y - size:.3f}" width="{width + 6:.3f}" '
                       f'height="{size * 1.25:.3f}" fill="{background}"/>')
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
    old = tuple(t for _, t in _texts(_root(before), min_opacity=0.001, visible=False))
    root = _root(canvas if canvas is not None else after)
    targets = {t.key: t for _, t in _texts(_root(after), min_opacity=0.001, visible=False)}
    changed = False
    for node, current in _texts(root, min_opacity=0.001, visible=False):
        b = targets.get(current.key, current)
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
