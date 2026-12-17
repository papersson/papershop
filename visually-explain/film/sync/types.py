"""Shared types, rule id sets, and thresholds for word-picture sync checks."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from ..lint import FindingDict


type SyncRule = Literal[
    "unshown_value",
    "named_offscreen",
    "shown_unnamed",
    "wordless_part",
    "wordless_label",
    "lost_value",
    "bare_sentence",
    "exit_only",
    "unchanged_picture",
    "held_picture",
    "unshown_arithmetic",
    "absent_member",
    "step_without_motion",
    "loose_step_word",
    "unlit_numbered_part",
    "small_subject",
    "spoken_letter",
]

STATED_IDS: tuple[SyncRule, ...] = (
    "bare_sentence",
    "exit_only",
    "unchanged_picture",
    "held_picture",
    "unshown_arithmetic",
    "absent_member",
    "step_without_motion",
    "loose_step_word",
    "unlit_numbered_part",
)

# Stated-step checks enforced as refusals in `chapter_refusals` (the writer's repair loop).
# Empty: every stated-step check stays lint-only (its findings include "(lint only)") after
# false hits found on 9 Dec; add an id here to enforce it as a refusal.
STATED_REFUSALS: frozenset[str] = frozenset()

SYNC_IDS: frozenset[str] = frozenset({
    "unshown_value",
    "named_offscreen",
    "shown_unnamed",
    "wordless_part",
    "wordless_label",
    "lost_value",
    "small_subject",
    "spoken_letter",
    *STATED_IDS,
})

_STATED_LINT_DESCS: dict[str, str] = {
    "bare_sentence": "A sentence states a number, quoted phrase, or action while holding, reverting to a resting pose, or repeating the previous sentence's direction with no value.",
    "exit_only": "A sentence's only direction is an exit while the narration is not describing a departure, clearing, or single negated action over another visible member.",
    "unchanged_picture": "A sentence after sentence 1 authors a non-hold direction whose staged frame state does not change at all.",
    "held_picture": "A sentence of six or more words keeps the exact same staged frame state while holding the picture or opening a chapter.",
    "unshown_arithmetic": "A sentence states an arithmetic calculation with two or more numbers while missing an operand on screen or showing bare operands with no operator or result.",
    "absent_member": "A sentence refers to a declared member by short standing name, cast id, or role phrase while neither the member nor its words appear on screen.",
    "step_without_motion": "A sentence uses an explicit one-at-a-time sequential-iteration phrase while making fewer than two distinct visual changes.",
    "loose_step_word": "A sentence uses a loose sequence word or static each-noun phrase while making fewer than two distinct visual changes.",
    "unlit_numbered_part": "A sentence names a declared numbered part (such as a slot or bucket number) while no direction on that sentence targets, nests inside, or uniquely accents or lifts that part.",
}

LINT_ONLY_SYNC_IDS: dict[str, str] = {
    "shown_unnamed": "A named member, value-carrying part, or value appears on screen before the narration names it.",
    "wordless_part": "A visible drawing or diagram part shaped to hold words never holds words or a value.",
    "small_subject": "The lit subject is narrower than the width floor and lower than the height floor across one or more consecutive sentences.",
    "spoken_letter": "A sentence narrates a bare 'a' as a letter or variable, which the voice says as 'uh'.",
    **{rid: desc for rid, desc in _STATED_LINT_DESCS.items() if rid not in STATED_REFUSALS},
}

# Stays lint-only while existing multi-chapter fixtures (tests/fixtures/raft) fire;
# flip to False to enforce `lost_value` as a refusal in `redo` and `film lint`.
LOST_VALUE_LINT_ONLY: bool = False

VIS_FLOOR = 0.05  # opacity above which a member, part, or figure text counts as visible

VALUE_BEAT_LEAD = 1  # sentences by which a displayed value may lead its first mention within the same beat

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
