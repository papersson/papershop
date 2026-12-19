"""Curated technical SVG icon library for full-frame figures.

Fifteen crisp, phone-legible vector icons on a uniform 48x48 optical grid using only
geometric SVG primitives permitted by `figure.ALLOWED` and semantic colour roles from
`cast.DRAWN` (`accent2`, `ink`, `paper`, `muted`). Figures reference icons declaratively
on a `<g data-icon="<name>" data-x="..." data-y="..." data-size="..."/>` element, which
`figure.parse` expands into standard geometric nodes at parse time.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from xml.sax.saxutils import escape

type IconTag = Literal["rect", "circle", "ellipse", "line", "polyline", "polygon", "path"]

VIEWBOX: float = 48.0
DEFAULT_SIZE: float = 64.0


@dataclass(frozen=True)
class IconShape:
    """One pure geometric SVG primitive belonging to an icon."""

    tag: IconTag
    attrs: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class IconSpec:
    """A self-contained technical vector icon on the 48x48 optical grid."""

    name: str
    description: str
    shapes: tuple[IconShape, ...]


_STROKE: tuple[tuple[str, str], ...] = (
    ("stroke", "ink"),
    ("stroke-linecap", "round"),
    ("stroke-linejoin", "round"),
)


def _shape(tag: IconTag, fill: str, stroke_width: str, **geom: str) -> IconShape:
    attrs: list[tuple[str, str]] = list(geom.items())
    attrs.append(("fill", fill))
    attrs.extend(_STROKE)
    attrs.append(("stroke-width", stroke_width))
    return IconShape(tag=tag, attrs=tuple(attrs))


def _gear_points(
    cx: float = 24.0,
    cy: float = 24.0,
    teeth: int = 8,
    r_inner: float = 13.5,
    r_outer: float = 18.5,
) -> str:
    """Closed symmetric polygon vertices for an 8-tooth technical cogwheel."""
    pts: list[str] = []
    step = 2.0 * math.pi / teeth
    for i in range(teeth):
        base = i * step
        for offset, radius in (
            (-0.26 * step, r_inner),
            (-0.16 * step, r_outer),
            (0.16 * step, r_outer),
            (0.26 * step, r_inner),
        ):
            angle = base + offset
            px = cx + radius * math.cos(angle)
            py = cy + radius * math.sin(angle)
            pts.append(f"{px:.2f},{py:.2f}")
    return " ".join(pts)


_SPECS: tuple[IconSpec, ...] = (
    IconSpec(
        name="database",
        description="Three-dimensional storage cylinder with stacked bands.",
        shapes=(
            _shape(
                "path",
                fill="accent2",
                stroke_width="2.8",
                d="M 8 24 L 8 36 A 16 6 0 0 0 40 36 L 40 24 A 16 6 0 0 1 8 24 Z",
            ),
            _shape(
                "path",
                fill="accent2",
                stroke_width="2.8",
                d="M 8 12 L 8 24 A 16 6 0 0 0 40 24 L 40 12 A 16 6 0 0 1 8 12 Z",
            ),
            _shape("ellipse", fill="accent2", stroke_width="2.8", cx="24", cy="12", rx="16", ry="6"),
        ),
    ),
    IconSpec(
        name="server",
        description="Two-unit rack server chassis with slots and status indicators.",
        shapes=(
            _shape("rect", fill="accent2", stroke_width="2.8", x="6", y="7", width="36", height="14", rx="3"),
            _shape("rect", fill="paper", stroke_width="1.8", x="11", y="12", width="14", height="4", rx="1.5"),
            _shape("circle", fill="paper", stroke_width="2", cx="35", cy="14", r="2.2"),
            _shape("rect", fill="accent2", stroke_width="2.8", x="6", y="27", width="36", height="14", rx="3"),
            _shape("rect", fill="paper", stroke_width="1.8", x="11", y="32", width="14", height="4", rx="1.5"),
            _shape("circle", fill="paper", stroke_width="2", cx="35", cy="34", r="2.2"),
        ),
    ),
    IconSpec(
        name="browser",
        description="Web browser window with title bar, controls, and viewport.",
        shapes=(
            _shape("rect", fill="accent2", stroke_width="2.8", x="5", y="8", width="38", height="32", rx="4"),
            _shape("rect", fill="paper", stroke_width="2.2", x="8", y="18", width="32", height="19", rx="1.5"),
            _shape("circle", fill="paper", stroke_width="1.8", cx="11", cy="13", r="1.8"),
            _shape("circle", fill="paper", stroke_width="1.8", cx="17", cy="13", r="1.8"),
            _shape("circle", fill="paper", stroke_width="1.8", cx="23", cy="13", r="1.8"),
        ),
    ),
    IconSpec(
        name="queue",
        description="Ordered message queue channel with buffered items and exit direction.",
        shapes=(
            _shape("rect", fill="paper", stroke_width="2.8", x="5", y="12", width="31", height="24", rx="3"),
            _shape("rect", fill="accent2", stroke_width="2.2", x="8.5", y="16", width="6", height="16", rx="1.5"),
            _shape("rect", fill="accent2", stroke_width="2.2", x="17.5", y="16", width="6", height="16", rx="1.5"),
            _shape("rect", fill="accent2", stroke_width="2.2", x="26.5", y="16", width="6", height="16", rx="1.5"),
            _shape("polygon", fill="accent2", stroke_width="2.4", points="38,18 44,24 38,30"),
        ),
    ),
    IconSpec(
        name="lock",
        description="Security padlock with shackle, body, and keyhole.",
        shapes=(
            _shape("path", fill="none", stroke_width="3.2", d="M 16 21 L 16 14 A 8 8 0 0 1 32 14 L 32 21"),
            _shape("rect", fill="accent2", stroke_width="2.8", x="10", y="21", width="28", height="20", rx="4"),
            _shape("circle", fill="paper", stroke_width="2", cx="24", cy="29", r="3"),
            _shape("rect", fill="paper", stroke_width="1.8", x="22.4", y="31", width="3.2", height="5.5", rx="1"),
        ),
    ),
    IconSpec(
        name="cloud",
        description="Cloud infrastructure silhouette.",
        shapes=(
            _shape(
                "path",
                fill="accent2",
                stroke_width="2.8",
                d="M 13 36 L 35 36 A 8 8 0 0 0 36 20 A 11 11 0 0 0 15 17 A 9.6 9.6 0 0 0 13 36 Z",
            ),
        ),
    ),
    IconSpec(
        name="cache",
        description="Fast in-memory cache chip with lightning bolt.",
        shapes=(
            _shape("rect", fill="accent2", stroke_width="2.8", x="7", y="7", width="34", height="34", rx="7"),
            _shape("polygon", fill="paper", stroke_width="2.4", points="26,11 16,26 23,26 21,37 32,22 25,22"),
        ),
    ),
    IconSpec(
        name="file",
        description="Document sheet with folded corner and text lines.",
        shapes=(
            _shape("polygon", fill="accent2", stroke_width="2.8", points="11,6 29,6 37,14 37,42 11,42"),
            _shape("polygon", fill="paper", stroke_width="2.4", points="29,6 29,14 37,14"),
            _shape("rect", fill="paper", stroke_width="1.6", x="16", y="21", width="16", height="3.2", rx="1.2"),
            _shape("rect", fill="paper", stroke_width="1.6", x="16", y="29", width="12", height="3.2", rx="1.2"),
        ),
    ),
    IconSpec(
        name="terminal",
        description="Command-line terminal window with prompt chevron and cursor.",
        shapes=(
            _shape("rect", fill="accent2", stroke_width="2.8", x="5", y="8", width="38", height="32", rx="4"),
            _shape("rect", fill="paper", stroke_width="2.2", x="8", y="13", width="32", height="24", rx="2"),
            _shape("polyline", fill="none", stroke_width="3", points="13,20 19,25 13,30"),
            _shape("line", fill="none", stroke_width="3", x1="22", y1="30", x2="33", y2="30"),
        ),
    ),
    IconSpec(
        name="user",
        description="Person or client actor silhouette.",
        shapes=(
            _shape("path", fill="accent2", stroke_width="2.8", d="M 9 41 C 9 31 15 26 24 26 C 33 26 39 31 39 41 Z"),
            _shape("circle", fill="accent2", stroke_width="2.8", cx="24", cy="15", r="7.5"),
        ),
    ),
    IconSpec(
        name="key",
        description="Cryptographic or authentication key.",
        shapes=(
            _shape(
                "path",
                fill="accent2",
                stroke_width="2.6",
                d="M 22 21 L 43 21 L 43 27 L 39 27 L 39 32 L 34 32 L 34 27 L 31 27 L 31 31 L 27 31 L 27 27 L 22 27 Z",
            ),
            _shape("circle", fill="accent2", stroke_width="2.8", cx="15", cy="24", r="9"),
            _shape("circle", fill="paper", stroke_width="2.2", cx="15", cy="24", r="3.2"),
        ),
    ),
    IconSpec(
        name="network",
        description="Three-node connected network graph.",
        shapes=(
            _shape("line", fill="none", stroke_width="2.8", x1="24", y1="12", x2="12", y2="34"),
            _shape("line", fill="none", stroke_width="2.8", x1="24", y1="12", x2="36", y2="34"),
            _shape("line", fill="none", stroke_width="2.8", x1="12", y1="34", x2="36", y2="34"),
            _shape("circle", fill="accent2", stroke_width="2.8", cx="24", cy="12", r="6"),
            _shape("circle", fill="accent2", stroke_width="2.8", cx="12", cy="34", r="6"),
            _shape("circle", fill="accent2", stroke_width="2.8", cx="36", cy="34", r="6"),
        ),
    ),
    IconSpec(
        name="clock",
        description="Timer or scheduler clock face.",
        shapes=(
            _shape("circle", fill="accent2", stroke_width="2.8", cx="24", cy="24", r="18"),
            _shape("circle", fill="paper", stroke_width="2.2", cx="24", cy="24", r="13.5"),
            _shape("polyline", fill="none", stroke_width="2.8", points="24,14 24,24 32,27"),
            _shape("circle", fill="accent2", stroke_width="2", cx="24", cy="24", r="2"),
        ),
    ),
    IconSpec(
        name="gear",
        description="Eight-tooth configuration or worker cogwheel.",
        shapes=(
            _shape("polygon", fill="accent2", stroke_width="2.6", points=_gear_points()),
            _shape("circle", fill="paper", stroke_width="2.6", cx="24", cy="24", r="6.5"),
        ),
    ),
    IconSpec(
        name="mail",
        description="Message or notification envelope.",
        shapes=(
            _shape("rect", fill="accent2", stroke_width="2.8", x="5", y="11", width="38", height="26", rx="3.5"),
            _shape("polygon", fill="paper", stroke_width="2.6", points="6,12 24,26 42,12"),
        ),
    ),
)

ICONS: dict[str, IconSpec] = {spec.name: spec for spec in _SPECS}
NAMES: tuple[str, ...] = tuple(spec.name for spec in _SPECS)


def get(name: str) -> IconSpec | None:
    """Look up a technical icon by exact lowercase name, or `None` if unknown."""
    return ICONS.get(name)


# --- Prototype H Procedural Hardware & Recessed Shelf Primitives (0.14.0) ---

_FONT_SANS: str = "Geist, sans-serif"
_FONT_MONO: str = "Geist Mono, monospace"


def _fmt(v: float) -> str:
    return f"{v:.2f}"


def _esc_attr(v: str) -> str:
    return escape(v, {'"': "&quot;"})


def server_tower_glyph(
    x: float,
    y: float,
    name: str,
    host: str = "",
    color: str = "#5E9EFF",
    *,
    active: bool = True,
    opacity: float = 1.0,
    surface_1: str = "#131316",
    surface_2: str = "#19191D",
    ring_default: str = "rgba(255,255,255,0.12)",
    ink_tertiary: str = "#8A8F98",
    ink_dimmed: str = "#3C4049",
) -> str:
    """Prototype H physical 3-bay server chassis silhouette (88x104 + caption) for app workers."""
    if opacity <= 0.005:
        return ""
    col = _esc_attr(color)
    ring = col if active else _esc_attr(ring_default)
    s1 = _esc_attr(surface_1)
    s2 = _esc_attr(surface_2)
    out = [
        f'<g opacity="{opacity:.3f}">',
        f'<rect x="{_fmt(x)}" y="{_fmt(y)}" width="88" height="104" rx="8" fill="{s2}" stroke="{ring}" stroke-width="1.5"/>',
    ]
    for k in range(3):
        by = y + 15.0 + k * 28.0
        led = col if k == 0 else _esc_attr(ink_dimmed)
        out.append(
            f'<rect x="{_fmt(x + 11.0)}" y="{_fmt(by)}" width="66" height="18" rx="3" '
            f'fill="{s1}" stroke="{_esc_attr(ring_default)}" stroke-width="1"/>'
        )
        out.append(f'<circle cx="{_fmt(x + 21.0)}" cy="{_fmt(by + 9.0)}" r="2.5" fill="{led}"/>')
        out.append(
            f'<line x1="{_fmt(x + 32.0)}" y1="{_fmt(by + 9.0)}" x2="{_fmt(x + 67.0)}" y2="{_fmt(by + 9.0)}" '
            f'stroke="rgba(255,255,255,0.14)" stroke-width="1.5" stroke-linecap="round"/>'
        )
    if name:
        out.append(
            f'<text x="{_fmt(x + 44.0)}" y="{_fmt(y + 132.0)}" text-anchor="middle" '
            f'font-family="{_FONT_SANS}" font-size="18.00" font-weight="600" fill="{col}">{escape(name)}</text>'
        )
    if host:
        out.append(
            f'<text x="{_fmt(x + 44.0)}" y="{_fmt(y + 152.0)}" text-anchor="middle" '
            f'font-family="{_FONT_MONO}" font-size="12.50" font-weight="500" fill="{_esc_attr(ink_tertiary)}">{escape(host)}</text>'
        )
    out.append("</g>")
    return "\n".join(out)


def pgsql_cylinder(
    cx: float,
    top_y: float,
    rx: float = 82.0,
    ry: float = 20.0,
    h: float = 128.0,
    label: str = "PGSQL",
    *,
    ring_col: str = "rgba(255,255,255,0.26)",
    rings: int = 2,
    opacity: float = 1.0,
    surface_1: str = "#131316",
    surface_2: str = "#19191D",
    ink_primary: str = "#EDEDEF",
) -> str:
    """Prototype H sculptural 3D stacked-platter database cylinder in flat matte tones."""
    if opacity <= 0.005:
        return ""
    rc = _esc_attr(ring_col)
    s1 = _esc_attr(surface_1)
    s2 = _esc_attr(surface_2)
    out = [
        f'<g opacity="{opacity:.3f}">',
        f'<path d="M {_fmt(cx - rx)} {_fmt(top_y)} L {_fmt(cx - rx)} {_fmt(top_y + h)} '
        f'A {_fmt(rx)} {_fmt(ry)} 0 0 0 {_fmt(cx + rx)} {_fmt(top_y + h)} '
        f'L {_fmt(cx + rx)} {_fmt(top_y)} Z" fill="{s1}" stroke="{rc}" stroke-width="1.35"/>',
    ]
    for k in range(1, rings + 1):
        py = top_y + h * (k / (rings + 1))
        out.append(
            f'<path d="M {_fmt(cx - rx)} {_fmt(py)} A {_fmt(rx)} {_fmt(ry)} 0 0 0 {_fmt(cx + rx)} {_fmt(py)}" '
            f'fill="none" stroke="rgba(255,255,255,0.08)" stroke-width="1.0"/>'
        )
    out.append(
        f'<ellipse cx="{_fmt(cx)}" cy="{_fmt(top_y)}" rx="{_fmt(rx)}" ry="{_fmt(ry)}" '
        f'fill="{s2}" stroke="{rc}" stroke-width="1.35"/>'
    )
    out.append(
        f'<ellipse cx="{_fmt(cx)}" cy="{_fmt(top_y)}" rx="{_fmt(rx * 0.80)}" ry="{_fmt(ry * 0.72)}" '
        f'fill="none" stroke="rgba(255,255,255,0.06)" stroke-width="1"/>'
    )
    if label:
        out.append(
            f'<text x="{_fmt(cx)}" y="{_fmt(top_y + h * 0.54)}" text-anchor="middle" '
            f'font-family="{_FONT_MONO}" font-size="14.50" font-weight="600" letter-spacing="1.20" '
            f'fill="{_esc_attr(ink_primary)}">{escape(label)}</text>'
        )
    out.append("</g>")
    return "\n".join(out)


def recessed_shelf(
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    dividers: Sequence[float] = (),
    rx: float = 12.0,
    fill: str = "#131316",
    hairline: str = "rgba(255,255,255,0.08)",
    pad_y: float = 24.0,
    opacity: float = 1.0,
    body: str = "",
) -> str:
    """Prototype H full-width recessed matte storage shelf (zero outer border) with Swiss hairline dividers."""
    if opacity <= 0.005:
        return ""
    out = [
        f'<g opacity="{opacity:.3f}">',
        f'<rect x="{_fmt(x)}" y="{_fmt(y)}" width="{_fmt(w)}" height="{_fmt(h)}" rx="{_fmt(rx)}" fill="{_esc_attr(fill)}"/>',
    ]
    hl = _esc_attr(hairline)
    for dx in dividers:
        out.append(
            f'<line x1="{_fmt(dx)}" y1="{_fmt(y + pad_y)}" x2="{_fmt(dx)}" y2="{_fmt(y + h - pad_y)}" '
            f'stroke="{hl}" stroke-width="1"/>'
        )
    if body:
        out.append(body)
    out.append("</g>")
    return "\n".join(out)


def compact_db_shelf(
    y: float = 720.0,
    *,
    x: float = 140.0,
    w: float = 1640.0,
    h: float = 128.0,
    label: str = "PGSQL",
    subtitle: str = "SHARED DATABASE / PERSISTENT DISK",
    ring_col: str = "rgba(255,255,255,0.26)",
    fill: str = "#131316",
    hairline: str = "rgba(255,255,255,0.08)",
    ink_secondary: str = "#8A8F98",
    opacity: float = 1.0,
    body: str = "",
) -> str:
    """Compact recessed Prototype H database cylinder strip for timeline scenes."""
    if opacity <= 0.005:
        return ""
    div_x = x + 138.0
    inner = [
        pgsql_cylinder(x + 68.0, y + 34.0, rx=38.0, ry=9.5, h=58.0, label=label, ring_col=ring_col, rings=1),
    ]
    if subtitle:
        inner.append(
            f'<text x="{_fmt(div_x + 30.0)}" y="{_fmt(y + 26.0)}" text-anchor="start" '
            f'font-family="{_FONT_MONO}" font-size="12.00" font-weight="600" letter-spacing="1.20" '
            f'fill="{_esc_attr(ink_secondary)}">{escape(subtitle)}</text>'
        )
    if body:
        inner.append(body)
    return recessed_shelf(x, y, w, h, dividers=(div_x,), fill=fill, hairline=hairline, opacity=opacity, body="\n".join(inner))


def ram_chip_glyph(
    cx: float,
    cy: float,
    color: str = "#5E9EFF",
    *,
    fill: str = "#19191D",
    scale: float = 1.0,
    opacity: float = 1.0,
) -> str:
    """Minimalist process RAM register glyph contrasting volatile app memory from persistent storage."""
    if opacity <= 0.005:
        return ""
    col = _esc_attr(color)
    return (
        f'<g transform="translate({_fmt(cx)},{_fmt(cy)}) scale({scale:.3f})" opacity="{opacity:.3f}">'
        f'<rect x="-9" y="-7" width="18" height="14" rx="2.5" fill="{_esc_attr(fill)}" stroke="{col}" stroke-width="1.5"/>'
        f'<line x1="-5" y1="-11" x2="-5" y2="-7" stroke="{col}" stroke-width="1.4" stroke-linecap="round"/>'
        f'<line x1="0" y1="-11" x2="0" y2="-7" stroke="{col}" stroke-width="1.4" stroke-linecap="round"/>'
        f'<line x1="5" y1="-11" x2="5" y2="-7" stroke="{col}" stroke-width="1.4" stroke-linecap="round"/>'
        f'<line x1="-5" y1="7" x2="-5" y2="11" stroke="{col}" stroke-width="1.4" stroke-linecap="round"/>'
        f'<line x1="0" y1="7" x2="0" y2="11" stroke="{col}" stroke-width="1.4" stroke-linecap="round"/>'
        f'<line x1="5" y1="7" x2="5" y2="11" stroke="{col}" stroke-width="1.4" stroke-linecap="round"/>'
        f"</g>"
    )


def caution_mark(
    cx: float,
    cy: float,
    color: str = "#D9A45B",
    *,
    fill: str = "#241E14",
    r: float = 12.5,
    opacity: float = 1.0,
) -> str:
    """Triangular vector caution mark distinct in silhouette and hue from circular check/cross marks."""
    if opacity <= 0.005:
        return ""
    s = r / 12.0
    col = _esc_attr(color)
    d = (
        f"M {_fmt(cx)} {_fmt(cy - 11.5 * s)} "
        f"L {_fmt(cx + 12.2 * s)} {_fmt(cy + 9.5 * s)} "
        f"L {_fmt(cx - 12.2 * s)} {_fmt(cy + 9.5 * s)} Z"
    )
    return (
        f'<g opacity="{opacity:.3f}">'
        f'<path d="{d}" fill="{_esc_attr(fill)}" stroke="{col}" stroke-width="1.6" stroke-linejoin="round"/>'
        f'<line x1="{_fmt(cx)}" y1="{_fmt(cy - 4.2 * s)}" x2="{_fmt(cx)}" y2="{_fmt(cy + 2.2 * s)}" '
        f'stroke="{col}" stroke-width="{_fmt(2.1 * s)}" stroke-linecap="round"/>'
        f'<circle cx="{_fmt(cx)}" cy="{_fmt(cy + 5.8 * s)}" r="{_fmt(1.35 * s)}" fill="{col}"/>'
        f"</g>"
    )


def shield_glyph(
    cx: float,
    cy: float,
    color: str = "#E56B6F",
    *,
    fill: str = "#201315",
    scale: float = 1.0,
    opacity: float = 1.0,
    mode: str = "cross",
) -> str:
    """Vector guard/serialization shield (`mode='cross'` for abort/reject or `mode='check'` for safe guard)."""
    if opacity <= 0.005:
        return ""
    s = scale
    col = _esc_attr(color)
    d = (
        f"M {_fmt(cx)} {_fmt(cy - 14.0 * s)} "
        f"L {_fmt(cx + 12.0 * s)} {_fmt(cy - 9.0 * s)} "
        f"L {_fmt(cx + 12.0 * s)} {_fmt(cy + 1.0 * s)} "
        f"C {_fmt(cx + 12.0 * s)} {_fmt(cy + 8.5 * s)} {_fmt(cx + 5.0 * s)} {_fmt(cy + 12.5 * s)} {_fmt(cx)} {_fmt(cy + 15.0 * s)} "
        f"C {_fmt(cx - 5.0 * s)} {_fmt(cy + 12.5 * s)} {_fmt(cx - 12.0 * s)} {_fmt(cy + 8.5 * s)} {_fmt(cx - 12.0 * s)} {_fmt(cy + 1.0 * s)} "
        f"L {_fmt(cx - 12.0 * s)} {_fmt(cy - 9.0 * s)} Z"
    )
    if mode == "check":
        inner = (
            f'<path d="M {_fmt(cx - 4.5 * s)} {_fmt(cy + 0.5 * s)} L {_fmt(cx - 1.2 * s)} {_fmt(cy + 3.8 * s)} '
            f'L {_fmt(cx + 5.0 * s)} {_fmt(cy - 3.2 * s)}" fill="none" stroke="{col}" '
            f'stroke-width="{_fmt(2.0 * s)}" stroke-linecap="round" stroke-linejoin="round"/>'
        )
    else:
        ex = 3.2 * s
        inner = (
            f'<line x1="{_fmt(cx - ex)}" y1="{_fmt(cy - ex + 1.0 * s)}" x2="{_fmt(cx + ex)}" y2="{_fmt(cy + ex + 1.0 * s)}" '
            f'stroke="{col}" stroke-width="{_fmt(1.8 * s)}" stroke-linecap="round"/>'
            f'<line x1="{_fmt(cx - ex)}" y1="{_fmt(cy + ex + 1.0 * s)}" x2="{_fmt(cx + ex)}" y2="{_fmt(cy - ex + 1.0 * s)}" '
            f'stroke="{col}" stroke-width="{_fmt(1.8 * s)}" stroke-linecap="round"/>'
        )
    return (
        f'<g opacity="{opacity:.3f}">'
        f'<path d="{d}" fill="{_esc_attr(fill)}" stroke="{col}" stroke-width="{_fmt(1.7 * s)}" stroke-linejoin="round"/>'
        f"{inner}"
        f"</g>"
    )
