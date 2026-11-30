"""The story: the plan and the chapters, as text a model writes and this parser checks.

The formats and every refusal are in DESIGN.md. Nothing here knows about pixels, sound or time:
a change names the word it lands on, and the voice says later when that word is.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Member:
    id: str
    stands_for: str
    parts: tuple[str, ...]  # each can move on its own, and is a place another member can go
    poses: tuple[str, ...]
    size: str  # "small", "medium" or "wide"


@dataclass(frozen=True)
class Code:
    id: str
    language: str
    lines: tuple[str, ...]


@dataclass(frozen=True)
class Head:
    """What the plan fixes for one chapter before anyone writes it."""
    n: int  # 1-based
    point: str
    terms: tuple[str, ...]  # the terms this chapter, and no other, introduces
    opens: str
    closes: str


@dataclass(frozen=True)
class Plan:
    title: str
    rule: str  # the mechanism as one sentence
    example: str  # the one example, values worked out
    look: str  # two or three words that steer palette, line and drawers
    cast: dict[str, Member]
    code: dict[str, Code]
    heads: tuple[Head, ...]


@dataclass(frozen=True)
class Change:
    verb: str  # "pose", "move", "link", "exit", "type", "mark" or "hold"
    who: str = ""  # "tag", or "tag:guy" for a named second instance; empty for hold
    what: str = ""  # pose name | "table.slot2" or "home" | the other member | "1-3" | "2"
    value: str = ""  # a short text the member shows with its pose
    word: int | None = None  # index into Sentence.words it lands on; None starts with the sentence


@dataclass(frozen=True)
class Sentence:
    text: str  # as spoken, term marks removed
    words: tuple[str, ...]  # text split into the words a change can land on; the voice times these
    introduces: tuple[str, ...]
    changes: tuple[Change, ...]  # one or two
    beat: int  # index into Chapter.beats


@dataclass(frozen=True)
class Chapter:
    n: int
    beats: tuple[str, ...]
    sentences: tuple[Sentence, ...]


class Refusal(ValueError):
    """What the parser will not accept: a line number and a reason a writer can act on."""

    def __init__(self, line: int, reason: str):
        super().__init__(f"line {line}: {reason}")
        self.line, self.reason = line, reason


def parse_plan(text: str, chapters: int) -> Plan:
    """The plan for a film of this many chapters, or a Refusal."""
    raise NotImplementedError


def parse_chapter(text: str, plan: Plan, n: int) -> Chapter:
    """Chapter n checked against its plan, or a Refusal."""
    raise NotImplementedError
