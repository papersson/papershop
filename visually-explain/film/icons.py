"""Curated technical SVG icon library for full-frame figures.

Fifteen crisp, phone-legible vector icons on a uniform 48x48 optical grid using only
geometric SVG primitives permitted by `figure.ALLOWED` and semantic colour roles from
`cast.DRAWN` (`accent2`, `ink`, `paper`, `muted`). Figures reference icons declaratively
on a `<g data-icon="<name>" data-x="..." data-y="..." data-size="..."/>` element, which
`figure.parse` expands into standard geometric nodes at parse time.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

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
