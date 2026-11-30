"""The cast: each member's drawing, compiled from the notation a drawer writes (prompts/drawing.md).

A member is one drawing made of named parts with pivots. A pose is those parts moved, turned,
scaled, faded or recoloured, so easing between poses is arithmetic on a few numbers a part.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import story


@dataclass(frozen=True)
class Look:
    """What a film's pictures share: set once from the plan's look line, never by a drawer."""
    colours: dict[str, str]  # ink, paper, accent, accent2, muted -> hex
    stroke: float  # the one line width, in drawing units
    seed: int  # steers the hand of the line; the same plan gives the same look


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
    parts: dict[str, str]  # part id -> its shapes as an SVG fragment in tokens, back to front
    pivots: dict[str, tuple[float, float]]  # part id -> the point it turns about, and where arrivals land
    nesting: dict[str, str]  # part id -> the part that holds it
    poses: dict[str, dict[str, Shift]]  # pose -> part -> shift


def look(plan: story.Plan) -> Look:
    raise NotImplementedError


def parse_drawing(text: str, member: story.Member) -> Drawing:
    """A drawer's answer for this member, with what code enforces applied, or a story.Refusal."""
    raise NotImplementedError


def svg(drawing: Drawing, shifts: dict[str, Shift], look: Look) -> str:
    """The member as an SVG group with each part shifted as given (a pose, or a point between two)."""
    raise NotImplementedError
