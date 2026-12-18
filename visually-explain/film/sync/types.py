"""Shared types, rule id sets, and thresholds for word-picture sync checks."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from ..lint import FindingDict


type SyncRule = Literal[
    "unshown_value",
    "wordless_label",
    "lost_value",
    "small_subject",
]

SYNC_IDS: frozenset[str] = frozenset({
    "unshown_value",
    "wordless_label",
    "lost_value",
    "small_subject",
})

LINT_ONLY_SYNC_IDS: dict[str, str] = {
    "small_subject": "The lit subject is narrower than the width floor and lower than the height floor across one or more consecutive sentences.",
}

# Stays lint-only while existing multi-chapter fixtures (tests/fixtures/raft) fire;
# flip to False to enforce `lost_value` as a refusal in `redo` and `film lint`.
LOST_VALUE_LINT_ONLY: bool = False

VIS_FLOOR = 0.05  # opacity above which a member, part, or figure text counts as visible

@dataclass(frozen=True, order=True)
class SyncFinding:
    """One word-picture disagreement, numbered film-wide as `sheet` and `film lint` number sentences."""
    chapter: int
    sentence: int  # 1-based across the film
    seconds: float  # seconds from start of film
    rule: SyncRule
    who: str
    says: str
    fix: str = ""
    lint_only: bool = False

    def as_dict(self) -> FindingDict:
        return {
            "sentence": self.sentence,
            "seconds": round(self.seconds, 2),
            "chapter": self.chapter,
            "rule": self.rule,
            "who": self.who,
            "says": self.says,
            "fix": self.fix,
        }

class TextSourceDict(TypedDict):
    """One visible text on screen and where the renderer produced it."""
    text: str
    source: str

class SentenceTextsDict(TypedDict):
    """All texts visibly shown on screen during one sentence, with source attribution."""
    chapter: int
    sentence: int
    seconds: float
    text: str
    texts: list[str]
    sources: list[TextSourceDict]

_NUMBERED_PART_RE = re.compile(r"^([A-Za-z]+?)_?(\d+)$")
