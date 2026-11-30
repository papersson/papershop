"""The stage: who is on screen, where, in which pose, at every moment of a chapter.

This is where the standards live as defaults (DESIGN.md, "What the stage decides"). Everything
here is data and arithmetic; no pixels are made.
"""
from __future__ import annotations

from dataclasses import dataclass

from .. import cast, story, words

FPS = 30
WIDTH, HEIGHT = 1920, 1080


@dataclass(frozen=True)
class Timeline:
    """A chapter with every time filled in. `frame(i)` is a pure function of this and nothing else."""
    seconds: float
    sentences: tuple[tuple[float, float], ...]  # when each sentence's speech starts and ends
    keys: tuple[float, ...]  # when each typed character appears and is heard
    look: cast.Look
    tracks: tuple  # per actor, its keyframes; the stage's own business


def stage(chapter: story.Chapter, plan: story.Plan, drawings: dict[str, cast.Drawing],
          spoken: list[words.Spoken], look: cast.Look) -> Timeline:
    raise NotImplementedError


def frame(timeline: Timeline, drawings: dict[str, cast.Drawing], i: int) -> str:
    """Frame i as an SVG document of WIDTH x HEIGHT."""
    raise NotImplementedError
