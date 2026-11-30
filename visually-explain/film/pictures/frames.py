"""Frames: a timeline to pixels to a chapter's video, on every core, with no browser."""
from __future__ import annotations

from pathlib import Path

from .. import cast
from .stage import Timeline


def render(timeline: Timeline, drawings: dict[str, cast.Drawing], out: Path) -> None:
    """Write the chapter's picture to `out` (H.264, 1920x1080, a constant 30 frames a second, no
    audio). Frames that repeat are drawn once. The same timeline gives the same file."""
    raise NotImplementedError


def still(timeline: Timeline, drawings: dict[str, cast.Drawing], seconds: float, out: Path) -> None:
    """One frame as a PNG, for anyone who needs to look."""
    raise NotImplementedError
