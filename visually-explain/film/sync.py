"""Word-picture agreement checks decided from the staged timeline.

Four checks verify that what the narration says and what the picture shows agree, using the
same staged timelines and renderer helpers (`stage.presence`, `stage._rendered_opacity`,
`stage._label_words`, `stage._part_words`, `pictures.figure.moment`) that the visibility
refusals use:

- `unshown_value`: a spoken written figure (decimal, sign, unit, or 2+ digits) or spelled-out
  decimal not visibly on screen during its sentence is refused in `make` and `redo`; number
  words and single unsigned unitless non-decimal digits stay lint-only.
- `named_offscreen`: a cast member's standing name is spoken while neither that member nor its
  name appears visibly on screen during the sentence; refused in `make` and `redo`.
- `lit_empty_label` (widened here): lighting a visible drawing part shaped as an empty text
  container (bracket, pill, rounded box, or tag) with no words yet is refused in `make` and
  `redo` and reported in `film lint`.
- `shown_unnamed`: a standing-named member, a value-carrying hidden part, or a displayed value
  becomes visible before the narration first names it (lint-only).
- `wordless_part`: a drawing (`cast/*.txt`) or figure (`cast/*.svg`) part shaped to hold words
  is visible at some point in the film yet never holds words or a value (lint-only).
- `wordless_label`: a drawing member declaring a `label` is visible in a chapter while its label
  shows no words in every sentence of that chapter in which the member is visible (refused in
  `make` and `redo`), or is empty for a whole sentence before a value arrives later in the chapter
  (lint only). Windows and code blocks are never findings.
- `lost_value`: for chapter N > 1 when chapter N-1 exists, a part of a drawing member that held a
  value in chapter N-1's last sentence showing that member is empty when chapter N first shows the
  member while writing a value to at least one other part of it (controlled by `LOST_VALUE_LINT_ONLY`).
- Stated-step checks (`STATED_IDS`, controlled by `STATED_REFUSALS` for refusal vs lint-only):
  currently all lint-only (`STATED_REFUSALS` is empty) — `bare_sentence`, `exit_only`,
  `unchanged_picture`, `held_picture`, `unshown_arithmetic`, `absent_member`,
  `step_without_motion`, `loose_step_word`, and `unlit_numbered_part`.
- Additional lint-only checks: `small_subject` (lit subject narrower than `share.WIDTH_FLOOR`
  and lower than `share.HEIGHT_FLOOR` across consecutive sentences) and `spoken_letter`
  (narrated standalone single letters in a letter list or after `letter`/`letters`/`spelled`/`spell`).

These checks live in their own module outside `film/pictures/stage.py` (which is part of
`folder.FRAMES_CODE` and invalidates render caches).
"""
from __future__ import annotations

import bisect
import math
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Literal, TypedDict, assert_never

from . import cast, figure as notation, screens, story
from .direction import (
    Dim,
    Direction,
    Draw,
    Exit,
    Hide,
    Hold,
    Home,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    Pose,
    Show,
    Target,
    Tint,
    Type,
    Write,
)
from .pictures import figure as runtime
from .pictures import stage

if TYPE_CHECKING:
    from . import words
    from .lint import FindingDict, Seen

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


# Number normalisation and value-vs-count classification -----------------------------------------

@dataclass(frozen=True)
class SpokenNumber:
    """One concrete number parsed from narration text."""
    value: Decimal
    raw: str
    start: int
    end: int
    is_digit: bool
    is_decimal: bool
    has_sign: bool
    unit: str = ""
    dotted: str = ""  # e.g. "192.0.2.7" for "192 dot 0 dot 2 dot 7", "2.1" for "2 dot 1"
    is_scaled: bool = False  # e.g. "1k", "2.5M"


@dataclass(frozen=True)
class Quantity:
    """One numeric quantity extracted from on-screen text (value + canonical unit)."""
    value: Decimal
    unit: str = ""
    approx_frac: bool = False  # True for non-terminating fractions like 1/3, 2/3


_UNITS: dict[str, int] = {
    "zero": 0,
    "nought": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
}

_TEENS: dict[str, int] = {
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}

_TENS: dict[str, int] = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_DIGIT_WORD: dict[str, str] = {
    "zero": "0",
    "oh": "0",
    "nought": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
}

_SCALES: dict[str, int] = {
    "hundred": 100,
    "thousand": 1000,
    "million": 1_000_000,
}

_SIGN_WORDS: frozenset[str] = frozenset({"minus", "negative"})

# Ordering labels where a following small integer orders structure rather than stating subject data.
_ORDER_LABELS: frozenset[str] = frozenset({
    "step",
    "chapter",
    "part",
    "beat",
    "stage",
    "phase",
    "round",
    "pass",
    "attempt",
    "case",
    "level",
    "tier",
    "layer",
    "version",
    "example",
    "option",
    "figure",
    "diagram",
    "section",
    "rule",
    "check",
    "turn",
    "line",
    "row",
    "column",
})

# Prefix words after which an immediately following unitless number is a label/identifier/rank
# (never refused; may still be reported lint-only when in the plan's X line).
_NON_QUANTITY_PREFIX_WORDS: frozenset[str] = _ORDER_LABELS | frozenset({
    "base",
    "port",
    "http",
    "https",
    "error",
    "code",
    "status",
    "page",
    "top",
    "ver",
    "release",
})

# Unified unit table for attached and separated units, including full-word aliases:
# alias (casefolded) -> (canonical_unit, dimension, scale_to_base).
_UNIT_SPECS: dict[str, tuple[str, str, Decimal]] = {
    "%": ("percent", "percent", Decimal("1")),
    "percent": ("percent", "percent", Decimal("1")),
    "pct": ("percent", "percent", Decimal("1")),
    "°": ("degrees", "degrees", Decimal("1")),
    "°c": ("degrees", "degrees", Decimal("1")),
    "°f": ("degrees", "degrees", Decimal("1")),
    "deg": ("degrees", "degrees", Decimal("1")),
    "degs": ("degrees", "degrees", Decimal("1")),
    "degree": ("degrees", "degrees", Decimal("1")),
    "degrees": ("degrees", "degrees", Decimal("1")),
    "ns": ("ns", "time", Decimal("1e-9")),
    "nanosecond": ("ns", "time", Decimal("1e-9")),
    "nanoseconds": ("ns", "time", Decimal("1e-9")),
    "us": ("us", "time", Decimal("1e-6")),
    "µs": ("us", "time", Decimal("1e-6")),
    "μs": ("us", "time", Decimal("1e-6")),
    "microsecond": ("us", "time", Decimal("1e-6")),
    "microseconds": ("us", "time", Decimal("1e-6")),
    "ms": ("ms", "time", Decimal("1e-3")),
    "millisecond": ("ms", "time", Decimal("1e-3")),
    "milliseconds": ("ms", "time", Decimal("1e-3")),
    "s": ("s", "time", Decimal("1")),
    "sec": ("s", "time", Decimal("1")),
    "secs": ("s", "time", Decimal("1")),
    "second": ("s", "time", Decimal("1")),
    "seconds": ("s", "time", Decimal("1")),
    "min": ("min", "time", Decimal("60")),
    "mins": ("min", "time", Decimal("60")),
    "minute": ("min", "time", Decimal("60")),
    "minutes": ("min", "time", Decimal("60")),
    "hr": ("hr", "time", Decimal("3600")),
    "hrs": ("hr", "time", Decimal("3600")),
    "hour": ("hr", "time", Decimal("3600")),
    "hours": ("hr", "time", Decimal("3600")),
    "px": ("px", "px", Decimal("1")),
    "pixel": ("px", "px", Decimal("1")),
    "pixels": ("px", "px", Decimal("1")),
    "pt": ("pt", "pt", Decimal("1")),
    "pts": ("pt", "pt", Decimal("1")),
    "em": ("em", "em", Decimal("1")),
    "hz": ("hz", "freq", Decimal("1")),
    "hertz": ("hz", "freq", Decimal("1")),
    "khz": ("khz", "freq", Decimal("1e3")),
    "kilohertz": ("khz", "freq", Decimal("1e3")),
    "mhz": ("mhz", "freq", Decimal("1e6")),
    "megahertz": ("mhz", "freq", Decimal("1e6")),
    "ghz": ("ghz", "freq", Decimal("1e9")),
    "gigahertz": ("ghz", "freq", Decimal("1e9")),
    "bit": ("bit", "bit", Decimal("1")),
    "bits": ("bit", "bit", Decimal("1")),
    "byte": ("byte", "byte", Decimal("1")),
    "bytes": ("byte", "byte", Decimal("1")),
    "kb": ("kb", "byte", Decimal("1e3")),
    "kilobyte": ("kb", "byte", Decimal("1e3")),
    "kilobytes": ("kb", "byte", Decimal("1e3")),
    "mb": ("mb", "byte", Decimal("1e6")),
    "megabyte": ("mb", "byte", Decimal("1e6")),
    "megabytes": ("mb", "byte", Decimal("1e6")),
    "gb": ("gb", "byte", Decimal("1e9")),
    "gigabyte": ("gb", "byte", Decimal("1e9")),
    "gigabytes": ("gb", "byte", Decimal("1e9")),
    "tb": ("tb", "byte", Decimal("1e12")),
    "terabyte": ("tb", "byte", Decimal("1e12")),
    "terabytes": ("tb", "byte", Decimal("1e12")),
    "nm": ("nm", "length", Decimal("1e-9")),
    "nanometer": ("nm", "length", Decimal("1e-9")),
    "nanometers": ("nm", "length", Decimal("1e-9")),
    "nanometre": ("nm", "length", Decimal("1e-9")),
    "nanometres": ("nm", "length", Decimal("1e-9")),
    "um": ("um", "length", Decimal("1e-6")),
    "µm": ("um", "length", Decimal("1e-6")),
    "μm": ("um", "length", Decimal("1e-6")),
    "micrometer": ("um", "length", Decimal("1e-6")),
    "micrometers": ("um", "length", Decimal("1e-6")),
    "micrometre": ("um", "length", Decimal("1e-6")),
    "micrometres": ("um", "length", Decimal("1e-6")),
    "mm": ("mm", "length", Decimal("1e-3")),
    "millimeter": ("mm", "length", Decimal("1e-3")),
    "millimeters": ("mm", "length", Decimal("1e-3")),
    "millimetre": ("mm", "length", Decimal("1e-3")),
    "millimetres": ("mm", "length", Decimal("1e-3")),
    "cm": ("cm", "length", Decimal("1e-2")),
    "centimeter": ("cm", "length", Decimal("1e-2")),
    "centimeters": ("cm", "length", Decimal("1e-2")),
    "centimetre": ("cm", "length", Decimal("1e-2")),
    "centimetres": ("cm", "length", Decimal("1e-2")),
    "m": ("m", "length", Decimal("1")),
    "meter": ("m", "length", Decimal("1")),
    "meters": ("m", "length", Decimal("1")),
    "metre": ("m", "length", Decimal("1")),
    "metres": ("m", "length", Decimal("1")),
    "km": ("km", "length", Decimal("1e3")),
    "kilometer": ("km", "length", Decimal("1e3")),
    "kilometers": ("km", "length", Decimal("1e3")),
    "kilometre": ("km", "length", Decimal("1e3")),
    "kilometres": ("km", "length", Decimal("1e3")),
    "mg": ("mg", "mass", Decimal("1e-3")),
    "milligram": ("mg", "mass", Decimal("1e-3")),
    "milligrams": ("mg", "mass", Decimal("1e-3")),
    "g": ("g", "mass", Decimal("1")),
    "gram": ("g", "mass", Decimal("1")),
    "grams": ("g", "mass", Decimal("1")),
    "kg": ("kg", "mass", Decimal("1e3")),
    "kilogram": ("kg", "mass", Decimal("1e3")),
    "kilograms": ("kg", "mass", Decimal("1e3")),
    "bar": ("bar", "pressure", Decimal("1")),
    "bars": ("bar", "pressure", Decimal("1")),
    "v": ("v", "voltage", Decimal("1")),
    "volt": ("v", "voltage", Decimal("1")),
    "volts": ("v", "voltage", Decimal("1")),
    "w": ("w", "power", Decimal("1")),
    "watt": ("w", "power", Decimal("1")),
    "watts": ("w", "power", Decimal("1")),
    "amp": ("amp", "current", Decimal("1")),
    "amps": ("amp", "current", Decimal("1")),
    "ampere": ("amp", "current", Decimal("1")),
    "amperes": ("amp", "current", Decimal("1")),
    "ohm": ("ohm", "resistance", Decimal("1")),
    "ohms": ("ohm", "resistance", Decimal("1")),
    "ω": ("ohm", "resistance", Decimal("1")),
    "rad": ("rad", "angle", Decimal("1")),
    "radian": ("rad", "angle", Decimal("1")),
    "radians": ("rad", "angle", Decimal("1")),
    "dollar": ("dollar", "dollar", Decimal("1")),
    "dollars": ("dollar", "dollar", Decimal("1")),
    "euro": ("euro", "euro", Decimal("1")),
    "euros": ("euro", "euro", Decimal("1")),
    "pound": ("pound", "pound", Decimal("1")),
    "pounds": ("pound", "pound", Decimal("1")),
}

_UNIT_WORDS: frozenset[str] = frozenset(_UNIT_SPECS) | frozenset({"cent"})

_BINARY_BYTE_SCALES: dict[str, Decimal] = {
    "byte": Decimal("1"),
    "kb": Decimal("1024"),
    "mb": Decimal(1024 ** 2),
    "gb": Decimal(1024 ** 3),
    "tb": Decimal(1024 ** 4),
}

_SCALE_SUFFIXES: dict[str, Decimal] = {
    "k": Decimal("1000"),
    "K": Decimal("1000"),
    "M": Decimal("1000000"),
    "B": Decimal("1000000000"),
}

_VULGAR_FRACTIONS: dict[str, tuple[Decimal, bool]] = {
    "½": (Decimal("0.5"), False),
    "¼": (Decimal("0.25"), False),
    "¾": (Decimal("0.75"), False),
    "⅕": (Decimal("0.2"), False),
    "⅖": (Decimal("0.4"), False),
    "⅗": (Decimal("0.6"), False),
    "⅘": (Decimal("0.8"), False),
    "⅛": (Decimal("0.125"), False),
    "⅜": (Decimal("0.375"), False),
    "⅝": (Decimal("0.625"), False),
    "⅞": (Decimal("0.875"), False),
    "⅓": (Decimal(1) / Decimal(3), True),
    "⅔": (Decimal(2) / Decimal(3), True),
    "⅙": (Decimal(1) / Decimal(6), True),
    "⅚": (Decimal(5) / Decimal(6), True),
}

# Words that never follow a counted noun (verbs, prepositions, conjunctions, adverbs, operators).
_NON_NOUN_AFTER: frozenset[str] = frozenset({
    "and",
    "or",
    "nor",
    "but",
    "so",
    "yet",
    "for",
    "if",
    "then",
    "than",
    "as",
    "at",
    "by",
    "from",
    "in",
    "into",
    "of",
    "off",
    "on",
    "onto",
    "out",
    "over",
    "per",
    "through",
    "to",
    "under",
    "up",
    "vs",
    "versus",
    "with",
    "without",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "has",
    "have",
    "had",
    "does",
    "do",
    "did",
    "can",
    "could",
    "will",
    "would",
    "shall",
    "should",
    "may",
    "might",
    "must",
    "holds",
    "hold",
    "held",
    "contains",
    "contain",
    "includes",
    "include",
    "receives",
    "receive",
    "produces",
    "produce",
    "represents",
    "represent",
    "compares",
    "compare",
    "computes",
    "compute",
    "calculates",
    "calculate",
    "multiplies",
    "multiply",
    "divides",
    "divide",
    "subtracts",
    "subtract",
    "yields",
    "yield",
    "keeps",
    "keep",
    "takes",
    "take",
    "carries",
    "carry",
    "sits",
    "sit",
    "waits",
    "wait",
    "stays",
    "stay",
    "enters",
    "enter",
    "arrives",
    "arrive",
    "departs",
    "depart",
    "vanishes",
    "vanish",
    "disappears",
    "disappear",
    "appears",
    "appear",
    "happens",
    "happen",
    "seems",
    "seem",
    "belongs",
    "belong",
    "depends",
    "depend",
    "differs",
    "differ",
    "agrees",
    "agree",
    "disagrees",
    "disagree",
    "survives",
    "survive",
    "exists",
    "exist",
    "remains",
    "remain",
    "continues",
    "continue",
    "finishes",
    "finish",
    "begins",
    "begin",
    "follows",
    "follow",
    "replaces",
    "replace",
    "overwrites",
    "overwrite",
    "grows",
    "grow",
    "shrinks",
    "shrink",
    "fades",
    "fade",
    "opens",
    "open",
    "closes",
    "close",
    "shuts",
    "shut",
    "exceeds",
    "exceed",
    "hangs",
    "hang",
    "wants",
    "want",
    "fails",
    "fail",
    "sends",
    "send",
    "gives",
    "give",
    "gave",
    "adds",
    "add",
    "added",
    "becomes",
    "become",
    "equals",
    "equal",
    "means",
    "mean",
    "comes",
    "come",
    "goes",
    "go",
    "gets",
    "get",
    "makes",
    "make",
    "shows",
    "show",
    "lands",
    "land",
    "points",
    "point",
    "plus",
    "minus",
    "times",
    "multiplied",
    "divided",
    "modulo",
    "mod",
    "here",
    "there",
    "now",
    "still",
    "only",
    "just",
    "already",
    "again",
    "away",
    "back",
    "down",
    "apart",
    "above",
    "below",
    "instead",
    "though",
    "while",
    "when",
    "where",
    "because",
    "since",
    "which",
    "that",
    "who",
    "not",
    "never",
    "always",
    "both",
    "all",
    "each",
    "every",
    "too",
    "also",
    "either",
    "neither",
})

# Pronominal triggers right before "one" ("this one", "that one", "each one", "the closest one").
_PRONOUN_ONE_BEFORE: frozenset[str] = frozenset({
    "this",
    "that",
    "each",
    "every",
    "any",
    "no",
    "another",
    "other",
    "which",
    "either",
    "neither",
    "such",
    "some",
    "next",
    "last",
    "first",
    "second",
    "third",
    "only",
    "same",
    "new",
    "old",
    "right",
    "wrong",
    "good",
    "bad",
    "best",
    "worst",
    "closest",
    "nearest",
    "farthest",
    "highest",
    "lowest",
    "largest",
    "smallest",
    "big",
    "bigger",
    "biggest",
    "small",
    "smaller",
    "real",
    "main",
    "single",
    "whole",
    "extra",
    "missing",
    "remaining",
    "correct",
    "winning",
    "losing",
    "left",
    "top",
    "bottom",
})

_PRONOUN_ONE_AFTER: frozenset[str] = frozenset({
    "of",
    "another",
    "more",
    "less",
    "else",
    "too",
    "again",
})

def _build_attached_unit_pattern() -> str:
    """Build a longest-first regex alternation for every unit in `_UNIT_SPECS`.

    Single-letter `m` is kept case-sensitive so uppercase `M` resolves as the million scale suffix.
    """
    parts: list[str] = []
    for key in sorted(_UNIT_SPECS, key=lambda k: (-len(k), k)):
        if key == "m":
            parts.append("m")
        elif key == "ω":
            parts.append("[Ωω]")
        elif key == "µs":
            parts.append("[µμ][sS]")
        elif key == "μs":
            continue
        elif key == "µm":
            parts.append("[µμ][mM]")
        elif key == "μm":
            continue
        else:
            parts.append(f"(?i:{re.escape(key)})")
    return "|".join(parts)


_ATTACHED_UNIT_PAT: str = _build_attached_unit_pattern()

# Tokens scanned left-to-right for spoken number parsing.
# Digits inside a word or glued to letters ("UTF-8", "1.23abc", "v2", "S2", "k22", "H2O", "1st",
# "1990s", "1.2.3") are consumed whole as non-figure tokens; a figure must be bounded by whitespace
# or punctuation on both sides, allowing scientific notation (`1e-3`), leading `+`/`-`/`−`, scale
# suffixes (`k`/`K`/`M`/`B`), and any attached unit from `_UNIT_SPECS`.
_SPOKEN_TOKEN_RE = re.compile(
    r"(?P<decade>(?:19|20)\d0s)(?![A-Za-z0-9_])"
    r"|(?P<hyphen_ident>[A-Za-z][A-Za-z0-9_]*(?:-[A-Za-z0-9_]*\d(?:\.\d+)?[A-Za-z0-9_]*)+)(?![A-Za-z0-9_])"
    r"|(?P<version>\d+(?:\.\d+){2,}[A-Za-z0-9_]*)"
    r"|(?P<alnum>[A-Za-z_][A-Za-z0-9_]*\d[A-Za-z0-9_]*(?:\.\d+[A-Za-z0-9_]*)*)"
    rf"|(?<![A-Za-z0-9_])(?<![A-Za-z][+\-−])(?P<num>[+\-−]?(?:(?:\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+)?)(?:(?P<attached_unit>{_ATTACHED_UNIT_PAT})|(?P<scale>[kKMB]))?(?![A-Za-z0-9_]|\.\d)"
    r"|(?P<bad_num>[+\-−]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+)?[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<word>[A-Za-z]+(?:'[A-Za-z]+)?)"
    r"|(?P<unit_sym>[%°Ω]|[µμ][sSmM])"
    r"|(?P<punct>[,;:.!?()\[\]])"
)

# Screen number extraction (whole runs of digits & decimals for `extract_screen_numbers`):
# - multi-dot sequences like "192.0.2.7" or "1.2.3" (each dot-separated run of digits is extracted);
# - single integers, decimals, or scientific notation with optional sign, thousands commas, and
#   optional trailing unit, matching whole runs in "11 of 12", "12:30", "12/15", "0.6, 0.8",
#   "[0.6, 0.8]" while rejecting alphanumeric identifiers like slot2, k22, 1st, UTF-8, 1.23abc.
_SCREEN_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?<!\d\.)(?P<dotted>\d+(?:\.\d+){2,})(?![A-Za-z0-9_]|\.\d)"
    rf"|(?<![A-Za-z0-9_])(?<![A-Za-z][+\-−])(?<!\d\.)(?P<num>[+\-−]?(?:(?:\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+)?)"
    r"(?!\.\d)"
    rf"(?:(?=(?:{_ATTACHED_UNIT_PAT})(?![A-Za-z0-9_]))|(?P<scale>[kKMB])(?=$|[^A-Za-z0-9_])|(?=$|[^A-Za-z0-9_]))"
)

# Screen quantity extraction (fractions, vulgar fractions, scale suffixes, scientific notation, and units).
_SCREEN_QUANT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?<!\d\.)(?P<dotted>\d+(?:\.\d+){2,})(?![A-Za-z0-9_]|\.\d)"
    rf"|(?<![A-Za-z0-9_])(?P<vsign>[+\-−])?(?:(?P<vwhole>\d+)\s*)?(?P<vfrac>[½⅓⅔¼¾⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞])(?:\s*(?P<vunit>{_ATTACHED_UNIT_PAT})(?![A-Za-z0-9_]))?"
    rf"|(?<![A-Za-z0-9_./])(?P<fnum>[+\-−]?\d+)\s*/\s*(?P<fden>\d+)(?![A-Za-z0-9_./])(?:\s*(?P<funit>{_ATTACHED_UNIT_PAT})(?![A-Za-z0-9_]))?"
    rf"|(?<![A-Za-z0-9_])(?<![A-Za-z][+\-−])(?<!\d\.)(?P<num>[+\-−]?(?:(?:\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+)?)(?:(?P<attached_unit>{_ATTACHED_UNIT_PAT})|(?P<scale>[kKMB]))?(?![A-Za-z0-9_]|\.\d)"
)

_SEP_UNIT_AFTER_RE = re.compile(
    rf"^\s+(?:(?P<per_cent>(?i:per\s+cent))|(?P<deg_cf>(?i:degrees?\s+(?:celsius|fahrenheit))|°\s*[CFcf])|(?P<unit>{_ATTACHED_UNIT_PAT}))(?![A-Za-z0-9_])"
)

_SCREEN_WORD_FRAC_RE = re.compile(
    r"\b(?:(?P<three_q>three[\s-]+quarters?)|(?P<two_t>two[\s-]+thirds?)|(?P<half>(?:(?:a|one)\s+)?half)|(?P<quarter>(?:(?:a|one)\s+)?quarter)|(?P<third>(?:a|one)\s+third))\b",
    re.IGNORECASE,
)

_WORD_RE = re.compile(r"[a-z0-9]+")

type _SpokenTok = tuple[str, int, int, str, str, str]  # (text, start, end, kind, attached_unit, scale)


def _lookup_unit(raw: str, *, attached: bool) -> str:
    """Resolve an attached or separated unit token via the single `_UNIT_SPECS` table."""
    if not raw:
        return ""
    if raw == "M":  # uppercase M is million scale suffix, never meters
        return ""
    if not attached and raw in ("S", "G"):  # single-letter SI s/g are lowercase when separated
        return ""
    spec = _UNIT_SPECS.get(raw.casefold())
    return spec[0] if spec is not None else ""


def _canon(d: Decimal) -> Decimal:
    """Canonical Decimal value: normalises -0 and 0.00 to Decimal(0)."""
    return Decimal(0) if d == 0 else d


def _parse_digit_token(tok: str) -> tuple[Decimal, bool, bool] | None:
    """Parse a digit token like '-0.8', '−0.8', '+5', '1,000', '.6', '1e-3' -> (value, is_decimal, has_sign)."""
    has_sign = tok.startswith(("+", "-", "−"))
    neg = tok.startswith(("-", "−"))
    body = tok[1:] if has_sign else tok
    clean = body.replace(",", "").replace("−", "-")
    try:
        val = Decimal(("-" if neg else "") + clean)
    except InvalidOperation:
        return None
    is_dec = ("." in clean) or ("e" in clean.lower())
    return _canon(val), is_dec, has_sign


def _unit_after(tokens: Sequence[_SpokenTok], idx: int) -> tuple[str, int]:
    """Read an optional separated unit at `idx` using the unified `_UNIT_SPECS` table."""
    if idx >= len(tokens):
        return "", idx
    tok, _, end, kind, _, _ = tokens[idx]
    if kind not in ("word", "unit_sym"):
        return "", idx
    low = tok.casefold()
    if tok == "°":
        # Consume optional C/F right after ° (e.g., "20 °C").
        if idx + 1 < len(tokens) and tokens[idx + 1][0] in ("C", "F", "c", "f") and tokens[idx + 1][1] == end:
            return "degrees", idx + 2
        return "degrees", idx + 1
    if low in ("degree", "degrees"):
        if (
            idx + 1 < len(tokens)
            and tokens[idx + 1][3] == "word"
            and tokens[idx + 1][0].casefold() in ("celsius", "fahrenheit")
        ):
            return "degrees", idx + 2
        return "degrees", idx + 1
    if low == "per" and idx + 1 < len(tokens) and tokens[idx + 1][3] == "word" and tokens[idx + 1][0].casefold() == "cent":
        return "percent", idx + 2
    unit = _lookup_unit(tok, attached=False)
    if unit:
        return unit, idx + 1
    return "", idx


def _parse_word_int(tokens: Sequence[_SpokenTok], idx: int) -> tuple[int, int] | None:
    """Parse an English integer word phrase starting at `idx`, returning (value, next_idx)."""
    n = len(tokens)
    if idx >= n or tokens[idx][3] != "word":
        return None
    first = tokens[idx][0].casefold()
    if first not in _UNITS and first not in _TEENS and first not in _TENS:
        return None

    total = 0
    current = 0
    i = idx
    consumed_any = False

    while i < n and tokens[i][3] == "word":
        w = tokens[i][0].casefold()
        if w in _UNITS:
            if consumed_any and not (current % 10 == 0 and (current == 0 or current >= 20)):
                break
            current += _UNITS[w]
            consumed_any = True
            i += 1
        elif w in _TEENS:
            if consumed_any and current % 100 != 0:
                break
            current += _TEENS[w]
            consumed_any = True
            i += 1
        elif w in _TENS:
            if consumed_any and current % 100 != 0:
                break
            current += _TENS[w]
            consumed_any = True
            i += 1
        elif w == "hundred" and consumed_any and 0 < current < 100:
            current *= 100
            i += 1
        elif w in ("thousand", "million") and consumed_any and current > 0:
            scale = _SCALES[w]
            total += current * scale
            current = 0
            i += 1
        elif w == "and" and consumed_any and (total > 0 or (current >= 100 and current % 100 == 0)):
            if i + 1 < n and tokens[i + 1][3] == "word":
                nxt = tokens[i + 1][0].casefold()
                if nxt in _UNITS or nxt in _TEENS or nxt in _TENS:
                    i += 1
                    continue
            break
        else:
            break

    if not consumed_any:
        return None
    return total + current, i


def _parse_point_frac(tokens: Sequence[_SpokenTok], idx: int) -> tuple[str, int] | None:
    """Parse digit words after `point` (e.g. `point six` -> `'6'`, `point zero six` -> `'06'`)."""
    digits: list[str] = []
    i = idx
    while i < len(tokens):
        tok, _, _, kind, attached, scale = tokens[i]
        w = tok.casefold()
        if kind == "word" and w in _DIGIT_WORD:
            digits.append(_DIGIT_WORD[w])
            i += 1
        elif kind == "num" and not attached and not scale and tok.isdigit():
            digits.append(tok)
            i += 1
        else:
            break
    if not digits:
        return None
    return "".join(digits), i


def _parse_dot_rest(tokens: Sequence[_SpokenTok], idx: int) -> tuple[list[str], int] | None:
    """Parse one or more `dot <integer>` segments starting at `idx`, returning `(segments, next_idx)`."""
    segs: list[str] = []
    i = idx
    n = len(tokens)
    while i + 1 < n and tokens[i][3] == "word" and tokens[i][0].casefold() == "dot":
        nxt_tok, _, _, nxt_kind, nxt_att, nxt_scale = tokens[i + 1]
        if nxt_kind == "num" and not nxt_att and not nxt_scale and nxt_tok.isdigit():
            segs.append(nxt_tok)
            i += 2
        elif nxt_kind == "word":
            w_int = _parse_word_int(tokens, i + 1)
            if w_int is None:
                break
            segs.append(str(w_int[0]))
            i = w_int[1]
        else:
            break
    if not segs:
        return None
    return segs, i


def parse_spoken_numbers(text: str) -> list[SpokenNumber]:
    """Extract every concrete number spoken in `text` (digits, scientific notation, dotted numbers, or number words)."""
    # Replace hyphen inside compound number words like "twenty-one" with space (keep offset length 1:1).
    scan = re.sub(
        r"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)-(one|two|three|four|five|six|seven|eight|nine)\b",
        r"\1 \2",
        text,
        flags=re.IGNORECASE,
    )
    tokens: list[_SpokenTok] = []
    for m in _SPOKEN_TOKEN_RE.finditer(scan):
        raw_num: object = m.group("num")
        if isinstance(raw_num, str):
            raw_unit: object = m.group("attached_unit")
            attached = raw_unit if isinstance(raw_unit, str) else ""
            raw_scale: object = m.group("scale")
            scale = raw_scale if isinstance(raw_scale, str) else ""
            tokens.append((raw_num, m.start(), m.end(), "num", attached, scale))
        else:
            kind = m.lastgroup if m.lastgroup is not None else ""
            tokens.append((str(m.group(0)), m.start(), m.end(), kind, "", ""))
    out: list[SpokenNumber] = []
    n = len(tokens)
    i = 0

    while i < n:
        tok, start, end, kind, _, _ = tokens[i]
        low = tok.casefold()

        # Check for unary sign word: "minus" or "negative".
        # "minus" directly following a number with no separating punctuation is binary subtraction ("0.8 minus 0.6").
        sign_neg = False
        sign_start = start
        j = i
        if kind == "word" and low in _SIGN_WORDS and i + 1 < n:
            prev_is_num = bool(out) and out[-1].end == tokens[i - 1][2] if i > 0 else False
            binary_minus = low == "minus" and prev_is_num and text[tokens[i - 1][2]:start].strip() == ""
            if not binary_minus:
                nxt_tok, _, _, nxt_kind, _, _ = tokens[i + 1]
                nxt_low = nxt_tok.casefold()
                if (
                    (nxt_kind == "num" and not nxt_tok.startswith(("+", "-", "−")))
                    or (
                        nxt_kind == "word"
                        and (
                            nxt_low in _UNITS
                            or nxt_low in _TEENS
                            or nxt_low in _TENS
                            or (
                                nxt_low == "point"
                                and i + 2 < n
                                and tokens[i + 2][3] == "word"
                                and tokens[i + 2][0].casefold() in _DIGIT_WORD
                            )
                        )
                    )
                ):
                    sign_neg = True
                    sign_start = start
                    j = i + 1

        cur_tok, cur_start, cur_end, cur_kind, cur_attached, cur_scale = tokens[j]
        cur_low = cur_tok.casefold()

        # Case 1: digit token (e.g., "0.8", "-0.8", "−0.8", "+5", "1,000", "1k", "1e-3", "16%", "5ms"),
        # plus spoken dotted numbers ("192 dot 0 dot 2 dot 7", "version 2 dot 1") and "3 point 5".
        if cur_kind == "num":
            parsed = _parse_digit_token(cur_tok)
            if parsed is not None:
                val, is_dec, tok_sign = parsed
                # 1a: "N dot N (dot N)..." (e.g. "192 dot 0 dot 2 dot 7", "2 dot 1").
                if not sign_neg and not tok_sign and not is_dec and not cur_attached and not cur_scale and cur_tok.isdigit():
                    dot_rest = _parse_dot_rest(tokens, j + 1)
                    if dot_rest is not None:
                        rest_segs, after_dot = dot_rest
                        dotted_str = ".".join([cur_tok, *rest_segs])
                        span_end = tokens[after_dot - 1][2]
                        out.append(SpokenNumber(
                            value=val,
                            raw=text[cur_start:span_end],
                            start=cur_start,
                            end=span_end,
                            is_digit=True,
                            is_decimal=False,
                            has_sign=False,
                            unit="",
                            dotted=dotted_str,
                        ))
                        i = after_dot
                        continue
                # 1b: "<digits> point <digits/words>" (e.g. "3 point 5", "minus 3 point 5").
                if (
                    not is_dec
                    and not cur_attached
                    and not cur_scale
                    and cur_tok.lstrip("+-−").isdigit()
                    and j + 1 < n
                    and tokens[j + 1][3] == "word"
                    and tokens[j + 1][0].casefold() == "point"
                ):
                    frac = _parse_point_frac(tokens, j + 2)
                    if frac is not None:
                        frac_s, after_frac = frac
                        has_sign = sign_neg or tok_sign
                        neg_val = sign_neg or cur_tok.startswith(("-", "−"))
                        int_digits = cur_tok.lstrip("+-−")
                        val = _canon(Decimal(f"{'-' if neg_val else ''}{int_digits}.{frac_s}"))
                        unit, nxt_i = _unit_after(tokens, after_frac)
                        span_start = sign_start if sign_neg else cur_start
                        span_end = tokens[nxt_i - 1][2]
                        out.append(SpokenNumber(
                            value=val,
                            raw=text[span_start:span_end],
                            start=span_start,
                            end=span_end,
                            is_digit=True,
                            is_decimal=True,
                            has_sign=has_sign,
                            unit=unit,
                        ))
                        i = nxt_i
                        continue
                # 1c: standard digit token (with optional scale suffix and attached or separated unit).
                is_scaled = bool(cur_scale)
                if cur_scale:
                    val = _canon(val * _SCALE_SUFFIXES[cur_scale])
                if sign_neg and not tok_sign:
                    val = _canon(-val)
                has_sign = sign_neg or tok_sign
                if cur_attached:
                    unit = _lookup_unit(cur_attached, attached=True)
                    nxt_i = j + 1
                    span_end = cur_end
                else:
                    unit, nxt_i = _unit_after(tokens, j + 1)
                    span_end = tokens[nxt_i - 1][2] if nxt_i > j + 1 else cur_end
                span_start = sign_start if sign_neg else cur_start
                out.append(SpokenNumber(
                    value=val,
                    raw=text[span_start:span_end],
                    start=span_start,
                    end=span_end,
                    is_digit=True,
                    is_decimal=is_dec,
                    has_sign=has_sign,
                    unit=unit,
                    is_scaled=is_scaled,
                ))
                i = nxt_i
                continue

        # Case 2: leading "point <digits>" (e.g., "point six", "minus point zero six").
        if cur_kind == "word" and cur_low == "point" and j + 1 < n:
            frac = _parse_point_frac(tokens, j + 1)
            if frac is not None:
                frac_s, after_frac = frac
                val = _canon(Decimal(f"{'-' if sign_neg else ''}0.{frac_s}"))
                unit, nxt_i = _unit_after(tokens, after_frac)
                span_start = sign_start if sign_neg else cur_start
                span_end = tokens[nxt_i - 1][2]
                out.append(SpokenNumber(
                    value=val,
                    raw=text[span_start:span_end],
                    start=span_start,
                    end=span_end,
                    is_digit=False,
                    is_decimal=True,
                    has_sign=sign_neg,
                    unit=unit,
                ))
                i = nxt_i
                continue

        # Case 3: English number words (with optional "dot <int>..." or "point <digits>").
        word_int = _parse_word_int(tokens, j)
        if word_int is not None:
            int_val, after_int = word_int
            if not sign_neg:
                dot_rest = _parse_dot_rest(tokens, after_int)
                if dot_rest is not None:
                    rest_segs, after_dot = dot_rest
                    dotted_str = ".".join([str(int_val), *rest_segs])
                    span_end = tokens[after_dot - 1][2]
                    out.append(SpokenNumber(
                        value=_canon(Decimal(int_val)),
                        raw=text[cur_start:span_end],
                        start=cur_start,
                        end=span_end,
                        is_digit=False,
                        is_decimal=False,
                        has_sign=False,
                        unit="",
                        dotted=dotted_str,
                    ))
                    i = after_dot
                    continue
            is_dec = False
            val_str = str(int_val)
            end_tok = after_int
            if after_int < n and tokens[after_int][3] == "word" and tokens[after_int][0].casefold() == "point":
                frac = _parse_point_frac(tokens, after_int + 1)
                if frac is not None:
                    frac_s, end_tok = frac
                    val_str = f"{int_val}.{frac_s}"
                    is_dec = True
            val = _canon(Decimal(("-" if sign_neg else "") + val_str))
            unit, nxt_i = _unit_after(tokens, end_tok)
            span_start = sign_start if sign_neg else cur_start
            span_end = tokens[nxt_i - 1][2]
            out.append(SpokenNumber(
                value=val,
                raw=text[span_start:span_end],
                start=span_start,
                end=span_end,
                is_digit=False,
                is_decimal=is_dec,
                has_sign=sign_neg,
                unit=unit,
            ))
            i = nxt_i
            continue

        i += 1

    return out


def extract_screen_numbers(text: str) -> list[Decimal]:
    """Extract every number shown in a piece of on-screen text, in left-to-right order."""
    out: list[Decimal] = []
    for m in _SCREEN_NUM_RE.finditer(text):
        raw_dotted: object = m.group("dotted")
        if isinstance(raw_dotted, str):
            for seg in raw_dotted.split("."):
                out.append(_canon(Decimal(seg)))
            continue
        raw_num: object = m.group("num")
        if isinstance(raw_num, str):
            parsed = _parse_digit_token(raw_num)
            if parsed is not None:
                val = parsed[0]
                raw_scale: object = m.group("scale")
                if isinstance(raw_scale, str):
                    val = _canon(val * _SCALE_SUFFIXES[raw_scale])
                out.append(val)
    return out


def _is_terminating_fraction(num: int, den: int) -> bool:
    """Whether `num / den` has an exact finite decimal expansion."""
    if den <= 0:
        return False
    g = math.gcd(abs(num), den)
    d = den // g
    while d % 2 == 0:
        d //= 2
    while d % 5 == 0:
        d //= 5
    return d == 1


def _peek_sep_unit(text: str, pos: int) -> str:
    """Check for a separated unit immediately following character offset `pos` on screen."""
    m = _SEP_UNIT_AFTER_RE.match(text[pos:])
    if m is None:
        return ""
    if m.group("per_cent") is not None:
        return "percent"
    if m.group("deg_cf") is not None:
        return "degrees"
    raw_u: object = m.group("unit")
    if isinstance(raw_u, str):
        return _lookup_unit(raw_u, attached=False)
    return ""


def extract_screen_quantities(text: str) -> list[Quantity]:
    """Extract every numeric quantity shown on screen (digits, scale suffixes, scientific notation,
    fractions, vulgar fractions, fraction words, and number words) with canonical units."""
    out: list[Quantity] = []
    for m in _SCREEN_QUANT_RE.finditer(text):
        raw_dotted: object = m.group("dotted")
        if isinstance(raw_dotted, str):
            for seg in raw_dotted.split("."):
                out.append(Quantity(_canon(Decimal(seg))))
            continue

        raw_vfrac: object = m.group("vfrac")
        if isinstance(raw_vfrac, str):
            frac_val, approx_f = _VULGAR_FRACTIONS[raw_vfrac]
            raw_vwhole: object = m.group("vwhole")
            whole_val = Decimal(raw_vwhole) if isinstance(raw_vwhole, str) else Decimal(0)
            total_v = whole_val + frac_val
            raw_vsign: object = m.group("vsign")
            if isinstance(raw_vsign, str) and raw_vsign in ("-", "−"):
                total_v = -total_v
            raw_vunit: object = m.group("vunit")
            unit_v = _lookup_unit(raw_vunit, attached=False) if isinstance(raw_vunit, str) else _peek_sep_unit(text, m.end())
            out.append(Quantity(_canon(total_v), unit_v, approx_frac=approx_f))
            continue

        raw_fnum: object = m.group("fnum")
        raw_fden: object = m.group("fden")
        if isinstance(raw_fnum, str) and isinstance(raw_fden, str):
            fnum_clean = raw_fnum.replace("−", "-")
            den_i = int(raw_fden)
            num_i = int(fnum_clean)
            if den_i != 0:
                raw_funit: object = m.group("funit")
                unit_f = _lookup_unit(raw_funit, attached=False) if isinstance(raw_funit, str) else _peek_sep_unit(text, m.end())
                approx_f = not _is_terminating_fraction(num_i, den_i)
                out.append(Quantity(_canon(Decimal(num_i) / Decimal(den_i)), unit_f, approx_frac=approx_f))
                if num_i >= 0 and not raw_fnum.startswith(("+", "-", "−")):
                    out.append(Quantity(_canon(Decimal(num_i))))
                    out.append(Quantity(_canon(Decimal(den_i))))
            continue

        raw_num: object = m.group("num")
        if isinstance(raw_num, str):
            parsed = _parse_digit_token(raw_num)
            if parsed is not None:
                val = parsed[0]
                raw_scale: object = m.group("scale")
                if isinstance(raw_scale, str):
                    val = _canon(val * _SCALE_SUFFIXES[raw_scale])
                raw_att: object = m.group("attached_unit")
                if isinstance(raw_att, str):
                    unit = _lookup_unit(raw_att, attached=True)
                else:
                    unit = _peek_sep_unit(text, m.end())
                out.append(Quantity(val, unit))

    # Fraction words on screen ("half", "a quarter", "three quarters", "one third", "two thirds").
    word_frac_spans: list[tuple[int, int]] = []
    for fm in _SCREEN_WORD_FRAC_RE.finditer(text):
        word_frac_spans.append((fm.start(), fm.end()))
        after_pos = fm.end()
        # Allow optional "a" / "an" before a unit ("half a second").
        a_m = re.match(r"\s+(?:a|an)\b", text[after_pos:], re.IGNORECASE)
        unit_pos = after_pos + a_m.end() if a_m is not None else after_pos
        unit_w = _peek_sep_unit(text, unit_pos)
        if fm.group("half") is not None:
            out.append(Quantity(Decimal("0.5"), unit_w))
        elif fm.group("quarter") is not None:
            out.append(Quantity(Decimal("0.25"), unit_w))
        elif fm.group("three_q") is not None:
            out.append(Quantity(Decimal("0.75"), unit_w))
        elif fm.group("third") is not None:
            out.append(Quantity(Decimal(1) / Decimal(3), unit_w, approx_frac=True))
        elif fm.group("two_t") is not None:
            out.append(Quantity(Decimal(2) / Decimal(3), unit_w, approx_frac=True))

    # Number words on screen ("five milliseconds", "twelve", "fifty percent", "one thousand", "zero").
    for sn in parse_spoken_numbers(text):
        if not sn.is_digit and not sn.dotted and not _overlaps_any(sn.start, sn.end, word_frac_spans):
            out.append(Quantity(sn.value, sn.unit))

    return out


# Non-refusal spans (Finding 1) & approximate narration / quantity matching (Finding 2) ---------

_APPROX_INTRO_RE = re.compile(
    r"\b(?:about|around|roughly|nearly|almost|close\s+to|some|approximately|approx\.?)\s+$",
    re.IGNORECASE,
)

_QUOTE_OR_TERM_SPAN_RE = re.compile(
    r'"[^"\n]+"|“[^”\n]+”|(?<![A-Za-z0-9])\'[^\'\n]+\'(?![A-Za-z0-9])|‘[^’\n]+’|\*[^*\n]+\*'
)

_CLOCK_SPAN_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?:\s*(?:a\.?m\.?|p\.?m\.?))?(?![A-Za-z0-9_])",
    re.IGNORECASE,
)

_SLASHED_SPAN_RE = re.compile(r"(?<![A-Za-z0-9_])\d+/\d+(?:/\d+)*(?![A-Za-z0-9_])")

_VERSION_SPAN_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[vV]\d+(?:\.\d+)*|\d+(?:\.\d+){2,})(?![A-Za-z0-9_])"
    r"|(?i:\b(?:version|ver\.?|release)\s+#?(?:\d+(?:\.\d+)*(?:\s+dot\s+\d+)*|(?:zero|one|two|three|four|five|six|seven|eight|nine|ten)(?:\s+dot\s+(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|\d+))+))(?![A-Za-z0-9_])"
)

_PHONE_SPAN_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"(?:\+\d{1,3}[\s.-])?(?:\(\d{2,4}\)\s*\d{3,4}[\s.-]\d{3,4}|\d{1,3}-\d{3}-\d{3}-\d{4}|\d{3}-\d{3}-\d{4}|\d{3}-\d{4})"
    r"|\+\d{1,3}(?:[\s.-]\d{2,4}){2,3}"
    r")(?![A-Za-z0-9_])"
)

_ODDS_NUM_PAT = (
    r"(?:\d{1,3}(?:,\d{3})+|\d+"
    r"|one|two|three|four|five|six|seven|eight|nine|ten"
    r"|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen"
    r"|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
)
_ODDS_DENOM_PAT = (
    r"(?:\d{1,3}(?:,\d{3})+|\d+"
    r"|two|three|four|five|six|seven|eight|nine|ten"
    r"|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen"
    r"|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion)"
)
_ODDS_SPAN_RE = re.compile(
    rf"(?<![A-Za-z0-9_]){_ODDS_NUM_PAT}\s+in\s+(?:a\s+)?{_ODDS_DENOM_PAT}(?![A-Za-z0-9_])",
    re.IGNORECASE,
)


def _non_refusal_spans(
    text: str,
    extra_terms: Sequence[str] = (),
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Return `(hard_spans, odds_spans)` in `text` whose numbers must not be refused.

    - `hard_spans`: quoted text, `*terms*`, introduced terms (`extra_terms`), clock times (`12:30`),
      slashed forms (`24/7`, `12/15`), versions (`version 2.1`, `v2.1`, `2.1.3`), and phone-like strings.
    - `odds_spans`: `"one in 100"` / `"N in M"` odds (applied to unitless numbers so `"in 100 ms"` is untouched).
    """
    hard: list[tuple[int, int]] = []
    for pat in (_QUOTE_OR_TERM_SPAN_RE, _CLOCK_SPAN_RE, _SLASHED_SPAN_RE, _VERSION_SPAN_RE, _PHONE_SPAN_RE):
        for m in pat.finditer(text):
            hard.append((m.start(), m.end()))
    for term in extra_terms:
        t = term.strip()
        if t:
            tpat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(t)}(?![A-Za-z0-9_])", re.IGNORECASE)
            for m in tpat.finditer(text):
                hard.append((m.start(), m.end()))
    odds: list[tuple[int, int]] = [(m.start(), m.end()) for m in _ODDS_SPAN_RE.finditer(text)]
    return hard, odds


def _overlaps_any(start: int, end: int, spans: Sequence[tuple[int, int]]) -> bool:
    return any(start < se and end > ss for ss, se in spans)


def _is_bare_year(sn: SpokenNumber) -> bool:
    """Any four-digit integer from 1000 to 2100 with no unit, comma, sign, decimal, or scale."""
    if not sn.is_digit or sn.is_decimal or sn.has_sign or sn.unit or sn.dotted or sn.is_scaled:
        return False
    if "," in sn.raw:
        return False
    return Decimal(1000) <= sn.value <= Decimal(2100)


def _prev_raw_word(text: str, pos: int) -> str:
    """The word immediately before `pos` (preserving case), allowing optional `#` or whitespace."""
    before = text[:pos]
    m = re.search(r"([A-Za-z]+(?:'[A-Za-z]+)?)\s*#?\s*$", before)
    return str(m.group(1)) if m is not None else ""


def _is_prefixed_non_quantity(text: str, sn: SpokenNumber) -> bool:
    """A unitless number directly after an all-capitals word (`HTTP 404`) or label word (`base 10`, `port 8080`, `top 10`)."""
    if sn.unit:
        return False
    prev_raw = _prev_raw_word(text, sn.start)
    if not prev_raw:
        return False
    if len(prev_raw) >= 2 and prev_raw.isalpha() and prev_raw.isupper():
        return True
    return prev_raw.casefold() in _NON_QUANTITY_PREFIX_WORDS


def _is_set_aside(
    text: str,
    sn: SpokenNumber,
    hard_spans: Sequence[tuple[int, int]],
    odds_spans: Sequence[tuple[int, int]],
) -> bool:
    """Whether `sn` falls inside a non-quantity span that must never trigger a hard refusal."""
    if _overlaps_any(sn.start, sn.end, hard_spans):
        return True
    if not sn.unit and _overlaps_any(sn.start, sn.end, odds_spans):
        return True
    if _is_bare_year(sn):
        return True
    if _is_prefixed_non_quantity(text, sn):
        return True
    return False


def _is_approx_intro(text: str, sn: SpokenNumber) -> bool:
    """Whether `sn` is introduced by an approximation word (`about`, `around`, `roughly`, `nearly`, `almost`, `close to`, `some`)."""
    return _APPROX_INTRO_RE.search(text[:sn.start]) is not None


def _approx_quantum(sn: SpokenNumber) -> Decimal:
    """The rounding step at `sn`'s spoken precision (e.g. `0.1` for `0.5`, `1` for `16`, `10` for `50`/`100`)."""
    if sn.is_decimal:
        if sn.value == 0:
            dot_m = re.search(r"\.(\d+)", sn.raw)
            if dot_m is not None:
                return Decimal(10) ** (-len(str(dot_m.group(1))))
            return Decimal("0.1")
        exp = sn.value.as_tuple().exponent
        if isinstance(exp, int):
            return Decimal(10) ** exp
        return Decimal("0.1")
    if sn.value == 0:
        return Decimal("1")
    n_int = abs(int(sn.value))
    s_int = str(n_int)
    z = len(s_int) - len(s_int.rstrip("0"))
    if z == 0:
        return Decimal("1")
    if n_int == 10 ** z:
        return Decimal(10) ** max(0, z - 1)
    return Decimal(10) ** z


def _binary_byte_match(v_sp: Decimal, u_sp: str, v_sc: Decimal, u_sc: str) -> bool:
    s_sp = _BINARY_BYTE_SCALES.get(u_sp)
    s_sc = _BINARY_BYTE_SCALES.get(u_sc)
    if s_sp is None or s_sc is None:
        return False
    return v_sp * s_sp == v_sc * s_sc


def _val_matches(
    v_sp: Decimal,
    v_sc: Decimal,
    quantum: Decimal | None,
    sn: SpokenNumber,
    approx_frac: bool,
) -> bool:
    if v_sp == v_sc:
        return True
    if quantum is not None:
        return abs(v_sc - v_sp) <= quantum / Decimal(2)
    if approx_frac and sn.is_decimal:
        exp = sn.value.as_tuple().exponent
        if isinstance(exp, int) and exp < 0:
            fq = Decimal(10) ** exp
            return abs(v_sc - v_sp) <= fq / Decimal(2)
    return False


type _MatchResult = Literal["match", "ambiguous", "miss"]


def _match_spoken_to_screen(
    sn: SpokenNumber,
    vis_texts: Sequence[str],
    screen_quants: Sequence[Quantity],
    *,
    is_approx: bool = False,
) -> _MatchResult:
    """Compare spoken quantity `sn` against all visible on-screen quantities.

    Returns:
      - `"match"`: satisfied by an equivalent screen quantity (or rounding under explicit approximation).
      - `"ambiguous"`: plausible but ambiguous equivalence (e.g. binary 1024 vs decimal 1 KB) -> lint only.
      - `"miss"`: not shown on screen.
    """
    if sn.dotted:
        if any(sq.unit == "" and sq.value == sn.value for sq in screen_quants):
            return "match"
        pat = re.compile(rf"(?<!\d){re.escape(sn.dotted)}(?!\d)")
        return "match" if any(pat.search(txt) is not None for txt in vis_texts) else "miss"

    sp_unit = sn.unit
    sp_spec = _UNIT_SPECS.get(sp_unit) if sp_unit else None
    q = _approx_quantum(sn) if is_approx else None
    found_ambiguous = False

    for sq in screen_quants:
        sc_unit = sq.unit
        sc_spec = _UNIT_SPECS.get(sc_unit) if sc_unit else None

        # 1. Both sides carry a unit: must belong to the same physical dimension.
        if sp_spec is not None and sc_spec is not None:
            if sp_spec[1] == sc_spec[1]:
                v_sp = sn.value * sp_spec[2]
                v_sc = sq.value * sc_spec[2]
                bq = (q * sp_spec[2]) if q is not None else None
                if _val_matches(v_sp, v_sc, bq, sn, sq.approx_frac):
                    return "match"
                if sp_spec[1] == "byte" and _binary_byte_match(sn.value, sp_unit, sq.value, sc_unit):
                    found_ambiguous = True
            continue

        # 2. Percent <-> dimensionless ratio equivalence ("50%" <-> "0.5", "1/2", "½", "half").
        if sp_unit == "percent" and sc_unit == "":
            if _val_matches(sn.value, sq.value, q, sn, sq.approx_frac):
                return "match"
            ratio_q = (q / Decimal(100)) if q is not None else None
            if _val_matches(sn.value / Decimal(100), sq.value, ratio_q, sn, sq.approx_frac):
                return "match"
            continue
        if sp_unit == "" and sc_unit == "percent":
            if _val_matches(sn.value, sq.value, q, sn, sq.approx_frac):
                return "match"
            if _val_matches(sn.value, sq.value / Decimal(100), q, sn, sq.approx_frac):
                return "match"
            continue

        # 3. One or both sides unitless (non-percent).
        if _val_matches(sn.value, sq.value, q, sn, sq.approx_frac):
            return "match"
        if is_approx and not sn.is_decimal and sn.value != 0:
            if abs(sq.value - sn.value) <= abs(sn.value) * Decimal("0.1"):
                found_ambiguous = True

    return "ambiguous" if found_ambiguous else "miss"


def _screen_shows_spoken(
    sn: SpokenNumber,
    vis_texts: Sequence[str],
    on_screen_nums: set[Decimal] | frozenset[Decimal],
) -> bool:
    """Whether `sn` is visibly shown on screen across `vis_texts` / `on_screen_nums`."""
    quants = [Quantity(v) for v in on_screen_nums]
    for txt in vis_texts:
        quants.extend(extract_screen_quantities(txt))
    return _match_spoken_to_screen(sn, vis_texts, quants) == "match"


def _prev_word(text: str, pos: int) -> str:
    """The word immediately preceding character offset `pos` (only if separated by whitespace/hyphens)."""
    before = text[:pos]
    m = re.search(r"([A-Za-z]+(?:'[A-Za-z]+)?)\s*$", before)
    return str(m.group(1)).casefold() if m is not None else ""


def _next_word(text: str, pos: int) -> str:
    """The word immediately following character offset `pos` (only if separated by whitespace/hyphens)."""
    after = text[pos:]
    m = re.match(r"\s*[-–]?\s*([A-Za-z]+)", after)
    return str(m.group(1)).casefold() if m is not None else ""


def _is_pronoun_one(text: str, sn: SpokenNumber) -> bool:
    """Whether a word token `one` is acting as an English pronoun (`the closest one`, `one of`)."""
    if sn.is_digit or sn.is_decimal or sn.has_sign or sn.unit or sn.dotted or sn.value != 1:
        return False
    if sn.raw.casefold() != "one":
        return False
    prev = _prev_word(text, sn.start)
    nxt = _next_word(text, sn.end)
    if prev in _PRONOUN_ONE_BEFORE or nxt in _PRONOUN_ONE_AFTER:
        return True
    # "the <word> one" (e.g. "the closest one", "the other one")
    if re.search(r"\bthe\s+[A-Za-z]+\s+$", text[:sn.start], re.IGNORECASE) is not None:
        return True
    # "one by one"
    if re.match(r"\s+by\s+one\b", text[sn.end:], re.IGNORECASE) is not None:
        return True
    if re.search(r"\bone\s+by\s+$", text[:sn.start], re.IGNORECASE) is not None:
        return True
    return False


def _is_ordering_label(text: str, sn: SpokenNumber) -> bool:
    """Whether `sn` is a structural ordering integer like `step 2`, `chapter 1`, `part 4`."""
    if sn.is_decimal or sn.has_sign or sn.unit or sn.dotted or sn.is_scaled:
        return False
    if sn.value < 0 or sn.value > 99:
        return False
    return _prev_word(text, sn.start) in _ORDER_LABELS


def _counts_following_noun(text: str, sn: SpokenNumber) -> bool:
    """Whether a small non-decimal, unsigned, unitless number counts an immediately following noun."""
    if sn.is_decimal or sn.has_sign or sn.unit or sn.dotted or sn.is_scaled:
        return False
    if sn.value < 1 or sn.value > 20:
        return False
    # Only when separated from the following word by spaces or a hyphen (not comma/colon/period).
    after = text[sn.end:]
    m = re.match(r"(?:\s+|-)([A-Za-z]+)", after)
    if m is None:
        return False
    nxt = str(m.group(1)).casefold()
    if nxt in _NON_NOUN_AFTER or nxt in _UNIT_WORDS:
        return False
    # "one" counts a singular noun ("one dimension", "one axis"); 2..20 count a plural noun
    # or compound modifier ("two dimensions", "three-way handshake", "two shared words").
    if sn.value == 1:
        return not sn.is_digit
    if after.startswith("-"):
        return True
    if nxt.endswith("s") and not nxt.endswith("ss"):
        return True
    # "<count> <adj> <plural-noun>" e.g. "two shared words", "two matching vectors"
    m2 = re.match(r"\s+[A-Za-z]+\s+([A-Za-z]+)", after)
    if m2 is not None:
        w2 = str(m2.group(1)).casefold()
        if w2 not in _NON_NOUN_AFTER and w2 not in _UNIT_WORDS and w2.endswith("s") and not w2.endswith("ss"):
            return True
    return False


def _digit_count(raw: str) -> int:
    return sum(1 for ch in raw if ch.isdigit())


def is_spoken_value(
    text: str,
    sn: SpokenNumber,
    film_data_numbers: frozenset[Decimal],
    *,
    x_line_numbers: frozenset[Decimal] | None = None,
    extra_terms: Sequence[str] = (),
) -> bool:
    """Decide whether `sn` in `text` is a data value to check on screen, vs a count, ordinal, or non-quantity.

    Non-quantity spans (quoted text, `*terms*`, clock times, slashed forms, versions, numbers after
    all-capitals or identifier/rank words like `HTTP 404`/`base 10`/`port 8080`/`top 10`, phone-like
    strings, bare 4-digit years 1000..2100, and `"N in M"` odds) are never refused, and are only
    reported lint-only when the number appears in the plan's X line (`x_line_numbers`).
    """
    if _is_pronoun_one(text, sn):
        return False
    if _is_ordering_label(text, sn):
        return False
    hard_spans, odds_spans = _non_refusal_spans(text, extra_terms)
    if _is_set_aside(text, sn, hard_spans, odds_spans):
        x_nums = film_data_numbers if x_line_numbers is None else x_line_numbers
        return sn.value in x_nums
    if sn.is_decimal or sn.has_sign or bool(sn.unit) or bool(sn.dotted) or sn.is_scaled:
        return True
    if _counts_following_noun(text, sn):
        return False
    if sn.value in film_data_numbers:
        return True
    if sn.is_digit and _digit_count(sn.raw) >= 2:
        return True
    return False


def is_refusal_value(
    text: str,
    sn: SpokenNumber,
    film_data_numbers: frozenset[Decimal],
    *,
    x_line_numbers: frozenset[Decimal] | None = None,
    extra_terms: Sequence[str] = (),
) -> bool:
    """Whether `sn` belongs to the refusal class of `unshown_value`.

    Nothing inside a non-quantity set-aside span is ever refused. Outside those spans:
      - any written figure (`is_digit`) with a decimal point, scientific notation, scale suffix,
        sign (`+`/`-`/`−`), unit (attached or separated, from `_UNIT_SPECS`), or two or more digits;
      - any spelled-out decimal (`point six`, `zero point four eight`, `3 point 5`) or non-version
        dotted number (`192 dot 0 dot 2 dot 7`).
    Number words and single unsigned unitless non-decimal digits stay lint-only.
    """
    if _is_pronoun_one(text, sn) or _is_ordering_label(text, sn):
        return False
    hard_spans, odds_spans = _non_refusal_spans(text, extra_terms)
    if _is_set_aside(text, sn, hard_spans, odds_spans):
        return False
    if not is_spoken_value(
        text, sn, film_data_numbers, x_line_numbers=x_line_numbers, extra_terms=extra_terms
    ):
        return False
    if sn.is_decimal or bool(sn.dotted):
        return True
    if sn.is_digit:
        return sn.has_sign or bool(sn.unit) or sn.is_scaled or _digit_count(sn.raw) >= 2
    return False


def spoken_values(
    text: str,
    film_data_numbers: frozenset[Decimal],
    *,
    x_line_numbers: frozenset[Decimal] | None = None,
    extra_terms: Sequence[str] = (),
) -> list[SpokenNumber]:
    """Every concrete data value spoken in `text`, filtered by the value-vs-count rule."""
    return [
        sn
        for sn in parse_spoken_numbers(text)
        if is_spoken_value(
            text, sn, film_data_numbers, x_line_numbers=x_line_numbers, extra_terms=extra_terms
        )
    ]


def refusal_values(
    text: str,
    film_data_numbers: frozenset[Decimal],
    *,
    x_line_numbers: frozenset[Decimal] | None = None,
    extra_terms: Sequence[str] = (),
) -> list[SpokenNumber]:
    """Every refusal-class spoken figure or spelled-out decimal in `text`."""
    return [
        sn
        for sn in parse_spoken_numbers(text)
        if is_refusal_value(
            text, sn, film_data_numbers, x_line_numbers=x_line_numbers, extra_terms=extra_terms
        )
    ]


def _direction_texts(d: Direction) -> list[str]:
    """All value/write strings attached to a single direction."""
    match d:
        case Pose(value=value) | Light(value=value):
            return [value] if value else []
        case Write(text=text):
            return [text] if text else []
        case (
            Move()
            | Link()
            | Exit()
            | Type()
            | Mark()
            | Hold()
            | Show()
            | Hide()
            | Dim()
            | LightInDiagram()
            | Draw()
            | MoveInDiagram()
            | Tint()
        ):
            return []
        case _ as never:
            assert_never(never)


def plan_x_numbers(plan: story.Plan) -> frozenset[Decimal]:
    """Concrete numbers appearing in the plan's X line (`plan.example`), skipping small counts and ordering labels."""
    nums: set[Decimal] = set()
    ex = plan.example
    for sn in parse_spoken_numbers(ex):
        if _is_pronoun_one(ex, sn) or _is_ordering_label(ex, sn):
            continue
        if not (sn.is_decimal or sn.has_sign or bool(sn.unit) or sn.is_scaled) and _counts_following_noun(ex, sn):
            continue
        nums.add(sn.value)
    return frozenset(nums)


def film_data_values(seens: Sequence[Seen]) -> frozenset[Decimal]:
    """Concrete subject data numbers from the plan's X line and every direction value in the film."""
    if not seens:
        return frozenset()
    plan = seens[0].plan
    nums: set[Decimal] = set(plan_x_numbers(plan))

    # From every direction value / write across all chapters.
    for s in seens:
        for sen in s.ch.sentences:
            for c in sen.changes:
                for txt in _direction_texts(c):
                    nums.update(extract_screen_numbers(txt))

    # From figure texts and screen initial values/fills.
    for fig in plan.figures.values():
        for tn in fig.texts:
            nums.update(extract_screen_numbers(notation.content(tn)))
    for sc in plan.screens.values():
        for _, items in sc.columns:
            for it in items:
                nums.update(extract_screen_numbers(it.value))
                for ex_s in it.extra:
                    nums.update(extract_screen_numbers(ex_s))

    return frozenset(nums)


# Timeline sampling & visible screen state -------------------------------------------------------

@dataclass(frozen=True)
class _SentRef:
    """One sentence in the film with its global 0-based index, chapter number, beat key, and span."""
    seen: Seen
    chapter_n: int
    local_k: int
    global_idx: int
    beat_key: tuple[int, int]  # (chapter_n, beat_idx)
    t0: float
    t1: float
    film_t0: float
    text: str


def _film_sentences(seens: Sequence[Seen]) -> list[_SentRef]:
    out: list[_SentRef] = []
    g = 0
    for s in seens:
        for k, sen in enumerate(s.ch.sentences):
            if k >= len(s.tl.sentences):
                break
            t0, t1 = s.tl.sentences[k]
            out.append(_SentRef(
                seen=s,
                chapter_n=s.ch.n,
                local_k=k,
                global_idx=g,
                beat_key=(s.ch.n, sen.beat),
                t0=t0,
                t1=t1,
                film_t0=s.start + t0,
                text=sen.text,
            ))
            g += 1
    return out


def _sentence_samples(ref: _SentRef) -> list[float]:
    """Deterministic sample times spanning [t0, t1], including cues and transition-landing points."""
    t0, t1 = ref.t0, ref.t1
    pts: set[float] = {t0, t1}
    if t1 > t0:
        steps = 10
        for step in range(1, steps):
            pts.add(t0 + (t1 - t0) * step / steps)
        pts.add(min(t1, t0 + 0.05))
        pts.add(max(t0, t1 - 0.05))
    tl = ref.seen.tl
    if ref.local_k < len(tl.cues):
        for tc in tl.cues[ref.local_k]:
            if t0 - stage.EPS <= tc <= t1 + stage.EPS:
                pts.add(min(t1, max(t0, tc + 0.02)))
                pts.add(min(t1, max(t0, tc + stage.FADE + 0.02)))
                pts.add(min(t1, max(t0, tc + stage.TYPE_FIELD + 0.02)))
                pts.add(min(t1, max(t0, tc + runtime.WRITE + 0.02)))
    if ref.seen.spoken is not None and ref.local_k < len(ref.seen.spoken):
        sen = ref.seen.ch.sentences[ref.local_k]
        sp = ref.seen.spoken[ref.local_k]
        for c in sen.changes:
            if c.cue is not None and c.cue < len(sp.starts):
                tc = t0 + sp.starts[c.cue]
                pts.add(min(t1, max(t0, tc + 0.02)))
                pts.add(min(t1, max(t0, tc + stage.FADE + 0.02)))
                pts.add(min(t1, max(t0, tc + stage.TYPE_FIELD + 0.02)))
                pts.add(min(t1, max(t0, tc + runtime.WRITE + 0.02)))
    return sorted(pts)


def _screen_texts_at(a: stage.Actor, sc: screens.Screen, t: float) -> list[tuple[str, str]]:
    """Every `(text, source)` visible on a window `sc` at time `t`, after `screens.fit()`/`_wrap()`
    clipping and `stage.TYPE_FIELD` typing progress (single source of truth with `screens.svg`)."""
    values: dict[str, tuple[str, float]] = {}
    for s_t, part, text in a.fills:
        if t >= s_t - stage.EPS:
            # Matches `stage._screen`: initial entry types over TYPE_FIELD; replacements are whole.
            values[part] = (text, 1.0 if part in values else min(1.0, max(0.0, (t - s_t) / stage.TYPE_FIELD)))
    lay = screens.laid(sc)
    rendered = screens.slot_lines(sc, values)
    win_src = f"window {a.id}"
    out: list[tuple[str, str]] = []
    if sc.title:
        out.append((sc.title, win_src))
    if sc.address:
        if "url" in rendered:
            out.append((" ".join(rendered["url"]), f"window {a.id}.url" if "url" in values else win_src))
    elif sc.url:
        out.append((screens.fit(sc.url, lay.width - 200, screens.SMALL), win_src))
    for raw in (sc.banner, sc.heading, sc.line, sc.note):
        if raw:
            out.append((raw, win_src))
    out.extend((x, win_src) for x in sc.menu if x)
    out.extend((s.lstrip("*").strip(), win_src) for s in sc.sidebar if s.lstrip("*").strip())
    out.extend((x, win_src) for x in sc.buttons if x)
    out.extend((s.lstrip("*").strip(), win_src) for s in sc.tabs if s.lstrip("*").strip())
    out.extend((x, win_src) for x in sc.sheets if x)
    used_fills: set[str] = {"url"}
    if sc.select is not None:
        sel_id, _ = sc.select
        used_fills.add(sel_id)
        if sel_id in rendered:
            out.append((" ".join(rendered[sel_id]), f"window {a.id}.{sel_id}"))
    for col_title, items in sc.columns:
        if col_title:
            out.append((col_title, win_src))
        for it in items:
            used_fills.add(it.id)
            if it.label:
                out.append((it.label, win_src))
            if it.id in rendered:
                out.append((" ".join(rendered[it.id]), f"window {a.id}.{it.id}"))
            for ex in it.extra:
                if ex:
                    out.append((ex, win_src))
    for part, (val, u) in values.items():
        if part not in used_fills and val:
            if part in rendered:
                out.append((" ".join(rendered[part]), f"window {a.id}.{part}"))
            elif part not in lay.slots:
                shown = val[:math.ceil(len(val) * u)]
                if shown:
                    out.append((shown, f"window {a.id}.{part}"))
    return out


def _visible_text_entries_at(s: Seen, t: float) -> list[tuple[str, str]]:
    """All `(text, source)` pairs visibly rendered on screen at chapter time `t`.

    Mirrors what `stage.frame` (`_member`, `_label_words`, `cast._words`, `_part_words`, numbered
    parts, `_screen`, `_code`) and `pictures.figure` actually draw as `<text>` elements.
    """
    out: list[tuple[str, str]] = []
    covered = False
    tl = s.tl
    if isinstance(tl, runtime.Timeline):
        figs = dict(tl.figures)
        trs = dict(tl.tracks_of)
        for ov in tl.overlays:
            alpha = ov.alpha(t)
            if alpha >= 0.999:
                covered = True
            if alpha <= VIS_FLOOR:
                continue
            if ov.kind == "card":
                out.append((ov.what, "card"))
            elif ov.kind == "figure" and ov.what in figs and ov.what in trs:
                fig = figs[ov.what]
                tr = trs[ov.what]
                mo = runtime.moment(fig, tr, t)
                shown_map = {p: mo.shown[p] * mo.level[p] for p in fig.parts}
                for tn in fig.texts:
                    if notation.visible(fig, tn, shown_map) <= VIS_FLOOR:
                        continue
                    tid = tn.get("id")
                    fig_src = f"figure {ov.what}.{tid}" if tid is not None and tid != "" else f"figure {ov.what}"
                    if tid is not None and tid in mo.text:
                        frm, to, u = mo.text[tid]
                        if u >= 1.0 or frm == to:
                            if to:
                                out.append((to, fig_src))
                        else:
                            # Matches `pictures/figure.py` `_written`: outgoing letters fade over [0, 1 - GONE],
                            # incoming letters fade in over [GONE, 1].
                            if frm and (1.0 - stage.ease(u / (1.0 - runtime.GONE))) > VIS_FLOOR:
                                out.append((frm, fig_src))
                            if to and stage.ease((u - runtime.GONE) / (1.0 - runtime.GONE)) > VIS_FLOOR:
                                out.append((to, fig_src))
                    else:
                        txt = notation.content(tn)
                        if txt:
                            out.append((txt, fig_src))

    if covered:
        return out

    frame_i = round(t * stage.FPS)
    for a in tl.tracks:
        if a.kind == "link":
            continue
        if stage.presence(a, t) <= VIS_FLOOR:
            continue
        if a.kind == "code":
            for r, line_text in enumerate(a.lines):
                if r < len(a.typed):
                    shown_chars = bisect.bisect_right(a.typed[r], frame_i)
                    if shown_chars > 0:
                        out.append((line_text[:shown_chars], f"{a.id} code"))
            continue
        d = s.drawings.get(a.member)
        if d is None:
            continue
        if isinstance(d.screen, screens.Screen):
            out.extend(_screen_texts_at(a, d.screen, t))
            continue
        # Drawing: label box words (standing name, copy instance name when `d.label` exists, or value),
        # under-member value pills (only when `d.label is None`), part values (inside a box or beside), and numbered-part digits.
        if d.label is not None:
            lbl_part = d.label[0]
            if stage._rendered_opacity(a, t, d, lbl_part) > VIS_FLOOR:
                lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d, text_min=s.text_min)
                if a.name is not None:
                    name_src = (
                        f"{a.id}.{lbl_part} copy label"
                        if ":" in a.id
                        else f"{a.id}.{lbl_part} standing"
                    )
                    if lbl_name:
                        out.append((lbl_name, name_src))
                    if lbl_val and lbl_u > 0.5:
                        out.append((lbl_val, f"{a.id}.{lbl_part} value"))
                else:
                    if lbl_name:
                        out.append((lbl_name, f"{a.id}.{lbl_part} value"))
        else:
            for s_t, e_t, val in a.values:
                if val and s_t - stage.FADE < t < e_t + stage.FADE and stage._window(t, s_t, e_t) > VIS_FLOOR:
                    out.append((val, f"{a.id} value"))
        for pl in stage._part_value_placements(a, t, d, stage.place(a, t), s.text_min):
            if pl.text and pl.u > 0.0:
                if pl.inside and stage._rendered_opacity(a, t, d, pl.part) <= VIS_FLOOR:
                    continue
                out.append((pl.text, f"{a.id}.{pl.part} value"))
        actor_box = stage.place(a, t)
        k_act = actor_box[2] / d.box[2] if d.box[2] > 0.0 else 0.0
        for p in stage._shown_numbered_parts(d, k_act, s.text_min):
            # Matches `stage._member`: the renderer draws every shown numbered part's digit whenever
            # the actor is visible, without checking individual part opacity.
            num_m = re.search(r"\d+$", p)
            if num_m is not None:
                out.append((str(num_m.group(0)), f"{a.id}.{p} drawing"))
    return out


def _visible_texts_at(s: Seen, t: float) -> list[str]:
    """All text visibly shown on screen at chapter time `t` (stage drawings, windows, code, figures, cards)."""
    return [txt for txt, _ in _visible_text_entries_at(s, t)]


def sentence_texts(seens: Sequence[Seen], only: int | None = None) -> list[SentenceTextsDict]:
    """Every text visibly on screen during each sentence with its source, for `film lint --texts`."""
    rows: list[SentenceTextsDict] = []
    for ref in _film_sentences(seens):
        if only is not None and ref.chapter_n != only:
            continue
        shown_texts: list[str] = []
        seen_t: set[str] = set()
        shown_sources: list[TextSourceDict] = []
        seen_pairs: set[tuple[str, str]] = set()
        for t in _sentence_samples(ref):
            for txt, src in _visible_text_entries_at(ref.seen, t):
                if txt not in seen_t:
                    seen_t.add(txt)
                    shown_texts.append(txt)
                if (txt, src) not in seen_pairs:
                    seen_pairs.add((txt, src))
                    shown_sources.append({"text": txt, "source": src})
        rows.append({
            "chapter": ref.chapter_n,
            "sentence": ref.global_idx + 1,
            "seconds": round(ref.film_t0, 2),
            "text": ref.text,
            "texts": shown_texts,
            "sources": shown_sources,
        })
    return rows


def _member_visible_at(s: Seen, member_id: str, t: float) -> bool:
    """Whether any non-link actor of `member_id` is visibly on screen at time `t`."""
    if s.covered(t):
        return False
    for a in s.tl.tracks:
        if a.kind != "link" and a.member == member_id and stage.presence(a, t) > VIS_FLOOR:
            return True
    return False


def _part_visible_at(s: Seen, member_id: str, part: str, t: float) -> bool:
    """Whether `part` on any actor of `member_id` is visibly drawn at time `t`."""
    if s.covered(t):
        return False
    d = s.drawings.get(member_id)
    if d is None or d.screen is not None:
        return False
    for a in s.tl.tracks:
        if a.kind == "drawing" and a.member == member_id and stage.presence(a, t) > VIS_FLOOR:
            if stage._rendered_opacity(a, t, d, part) > VIS_FLOOR:
                return True
    return False


def _member_exited_before(s: Seen, member_id: str, t0: float) -> bool:
    """Whether an actor of `member_id` existed in this chapter and exited at or before `t0`."""
    return any(
        a.kind != "link" and a.member == member_id and a.leave <= t0 + stage.EPS
        for a in s.tl.tracks
    )


# Check 1: unshown_value -------------------------------------------------------------------------

def _figure_as_digits(sn: SpokenNumber) -> str:
    """Format `sn` as digits for an example direction value (e.g. `point eight` -> `0.8`, `192 dot 0 dot 2 dot 7` -> `192.0.2.7`)."""
    if sn.dotted:
        return sn.dotted
    num_s = format(sn.value, "f")
    if sn.raw.startswith("+") and not num_s.startswith(("+", "-")):
        num_s = f"+{num_s}"
    if sn.unit == "percent":
        return f"{num_s}%"
    if sn.unit == "degrees":
        return f"{num_s}°"
    if sn.unit:
        return f"{num_s} {sn.unit}"
    return num_s


def _cue_for_span(text: str, start: int, end: int) -> str:
    """A valid `@word` cue (without `@`) for the word of `text` that `[start, end)` ends on."""
    words_with_spans: list[tuple[int, int, str]] = []
    for m in re.finditer(r"\S+", text):
        w = str(m.group(0)).strip(story.PUNCT)
        if w:
            words_with_spans.append((m.start(), m.end(), w))
    chosen_idx: int | None = None
    for idx, (ws, we, _) in enumerate(words_with_spans):
        if ws < end and we > start:
            chosen_idx = idx
    if chosen_idx is None:
        for idx, (ws, _, _) in enumerate(words_with_spans):
            if ws <= end:
                chosen_idx = idx
    if chosen_idx is not None:
        word = words_with_spans[chosen_idx][2]
        nth = sum(1 for _, _, prev_w in words_with_spans[:chosen_idx + 1] if story._same(prev_w, word))
        return f"{word}#{nth}" if nth > 1 else word
    parts = text[start:end].split()
    last = parts[-1] if parts else text[start:end]
    return last.strip(story.PUNCT) or last


def _visible_part_for_actor(
    s: Seen,
    a: stage.Actor,
    d: cast.Drawing,
    samples: Sequence[float],
    preferred_parts: Sequence[str] = (),
) -> str | None:
    """Pick a visible part on drawing actor `a` during `samples`, preferring `preferred_parts` then its label."""
    member = s.plan.cast.get(a.member)
    cands: list[str] = []
    for p in preferred_parts:
        if p in d.parts and p not in cands:
            cands.append(p)
    if d.label is not None and d.label[0] in d.parts and d.label[0] not in cands:
        cands.append(d.label[0])
    if member is not None:
        for p in member.parts:
            if p in d.parts and p not in cands:
                cands.append(p)
    for p in d.parts:
        if p and p not in cands:
            cands.append(p)
    for p in cands:
        if any(
            not s.covered(t) and stage.presence(a, t) > VIS_FLOOR and stage._rendered_opacity(a, t, d, p) > VIS_FLOOR
            for t in samples
        ):
            return p
    return None


def _example_target(ref: _SentRef, samples: Sequence[float]) -> tuple[str, bool]:
    """Pick a real visible `(target, is_figure)` for the example direction in `unshown_value`.

    Prefers a visible drawing member and part named in this sentence's own changes, then any other
    visible drawing member and part, then a visible figure text part, falling back to `member.part`.
    """
    s = ref.seen
    sen = s.ch.sentences[ref.local_k]
    lit_parts_by_actor: dict[str, list[str]] = {}
    named_order: list[str] = []
    for c in sen.changes:
        for aid in stage._named(c):
            if aid not in named_order:
                named_order.append(aid)
        match c:
            case Light(who=who, part=part):
                aid = str(who)
                lit_parts_by_actor.setdefault(aid, []).append(str(part))
            case (
                Pose()
                | Move()
                | Link()
                | Exit()
                | Type()
                | Mark()
                | Hold()
                | Show()
                | Hide()
                | Dim()
                | LightInDiagram()
                | Draw()
                | MoveInDiagram()
                | Tint()
                | Write()
            ):
                pass
            case _ as never:
                assert_never(never)

    by_id: dict[str, stage.Actor] = {a.id: a for a in s.tl.tracks if a.kind == "drawing"}

    # 1. Prefer a visible drawing actor named in this sentence's own changes.
    for aid in named_order:
        a = by_id.get(aid)
        if a is None:
            continue
        d = s.drawings.get(a.member)
        if d is None or d.screen is not None:
            continue
        part = _visible_part_for_actor(s, a, d, samples, lit_parts_by_actor.get(aid, ()))
        if part is not None:
            return f"{a.id}.{part}", False

    # 2. Otherwise pick the first visible drawing actor on screen during this sentence.
    for a in s.tl.tracks:
        if a.kind != "drawing":
            continue
        d = s.drawings.get(a.member)
        if d is None or d.screen is not None:
            continue
        part = _visible_part_for_actor(s, a, d, samples)
        if part is not None:
            return f"{a.id}.{part}", False

    # 3. Otherwise, if a figure overlay is visible, pick a visible `<text id="...">` part of it.
    tl = s.tl
    if isinstance(tl, runtime.Timeline):
        figs = dict(tl.figures)
        trs = dict(tl.tracks_of)
        for t in samples:
            for ov in tl.overlays:
                if ov.kind != "figure" or ov.alpha(t) <= VIS_FLOOR or ov.what not in figs or ov.what not in trs:
                    continue
                fig = figs[ov.what]
                tr = trs[ov.what]
                mo = runtime.moment(fig, tr, t)
                shown_map = {p: mo.shown[p] * mo.level[p] for p in fig.parts}
                for tn in fig.texts:
                    tid = tn.get("id")
                    if tid is not None and tid != "" and notation.visible(fig, tn, shown_map) > VIS_FLOOR:
                        return f"{ov.what} {tid}", True

    return "member.part", False


def unshown_value(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag each spoken concrete data value not visibly present on screen during its sentence.

    Written figures (decimal, scientific notation, scale suffix, sign, unit, or 2+ digits),
    spelled-out decimals, and non-version spoken dotted numbers outside set-aside non-quantity spans
    are refusal-class (`lint_only=False`); number words, single unsigned unitless non-decimal digits,
    numbers in set-aside spans that appear in the plan's X line, and ambiguous quantity conversions
    stay lint-only (`lint_only=True`, marked `"(lint only)"`).
    """
    if not seens:
        return []
    data_nums = film_data_values(seens)
    x_nums = plan_x_numbers(seens[0].plan)
    refs = _film_sentences(seens)
    out: list[SyncFinding] = []

    for ref in refs:
        sen = ref.seen.ch.sentences[ref.local_k]
        vals = spoken_values(
            ref.text, data_nums, x_line_numbers=x_nums, extra_terms=sen.introduces
        )
        if not vals:
            continue
        samples = _sentence_samples(ref)
        vis_texts: list[str] = []
        seen_txt: set[str] = set()
        screen_quants: list[Quantity] = []
        for t in samples:
            for txt, _ in _visible_text_entries_at(ref.seen, t):
                if txt not in seen_txt:
                    seen_txt.add(txt)
                    vis_texts.append(txt)
                    screen_quants.extend(extract_screen_quantities(txt))

        reported: set[tuple[Decimal | str, str]] = set()
        example_target: tuple[str, bool] | None = None
        for sn in vals:
            dedup_key: tuple[Decimal | str, str] = (sn.dotted if sn.dotted else sn.value, sn.unit)
            if dedup_key in reported:
                continue
            status = _match_spoken_to_screen(
                sn, vis_texts, screen_quants, is_approx=_is_approx_intro(ref.text, sn)
            )
            if status == "match":
                continue
            reported.add(dedup_key)
            refusal = (
                status == "miss"
                and is_refusal_value(
                    ref.text, sn, data_nums, x_line_numbers=x_nums, extra_terms=sen.introduces
                )
            )
            if refusal:
                if example_target is None:
                    example_target = _example_target(ref, samples)
                target, is_fig = example_target
                fig_digits = _figure_as_digits(sn)
                cue_w = _cue_for_span(ref.text, sn.start, sn.end)
                if is_fig:
                    fid, _, tid = target.partition(" ")
                    example = f"> {fid}.write {tid} ({fig_digits}) @{cue_w}"
                else:
                    example = f"> {target} ({fig_digits}) @{cue_w}"
                says = f'"{ref.text}" says {sn.raw}, which is not shown on screen during this sentence'
                fix = (
                    f"put {fig_digits} on a visible member or part with a value "
                    f"(e.g. `{example}`), or drop the figure from the narration"
                )
            else:
                says = f'"{sn.raw}" is spoken here but not shown on screen during this sentence (lint only)'
                fix = (
                    f"add a value showing {sn.raw} on a visible member or part during this sentence, "
                    f"or drop the figure from the narration"
                )
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="unshown_value",
                who=sn.raw,
                says=says,
                fix=fix,
                lint_only=not refusal,
            ))
    return out


# Check 2: named_offscreen -----------------------------------------------------------------------

_ABSENCE_RE = re.compile(
    r"\b(?:"
    r"absent|gone|missing|missed|misses|omitted|excluded|dropped|removed|vanished|vanishes|"
    r"disappears?|disappeared|leaves|leaving|exits?|exited|departs?|departed|"
    r"never\s+(?:shows?\s+up|appears?|arrives?)|"
    r"not\s+(?:here|present|shown|visible|found|on\s+screen)|"
    r"no\s+longer\s+(?:here|present|shown|visible|on\s+screen)|"
    r"off[\s-]screen"
    r")\b",
    re.IGNORECASE,
)

_CLAUSE_SPLIT_RE = re.compile(
    r"[,;:—–()\[\]]|\b(?:while|whereas|although|though|but|yet|however)\b",
    re.IGNORECASE,
)

_NAME_TOK_RE = re.compile(r"[A-Za-z0-9]+(?:['’]s)?")

# Common single-word English nouns, adjectives, verbs, and generic diagram words:
# a one-word standing name in this set is ambiguous in prose and reported lint-only, never refused.
_COMMON_ONE_WORD_NAMES: frozenset[str] = frozenset({
    "flat", "white", "black", "red", "blue", "green", "yellow", "orange", "grey", "gray",
    "key", "card", "box", "table", "slot", "row", "line", "bar", "tag", "word", "text",
    "code", "data", "file", "page", "note", "list", "map", "set", "tree", "node", "root",
    "leaf", "link", "edge", "path", "step", "turn", "beat", "part", "mark", "ring", "gate",
    "pipe", "lock", "flag", "host", "port", "user", "item", "unit", "pair", "head", "tail",
    "left", "right", "top", "back", "side", "base", "core", "main", "open", "close", "read",
    "write", "send", "load", "save", "push", "pull", "call", "wait", "hold", "move", "drop",
    "copy", "pass", "fail", "true", "false", "high", "low", "long", "short", "wide", "full",
    "empty", "plain", "clean", "clear", "fast", "slow", "hot", "cold", "warm", "cool", "dark",
    "light", "new", "old", "same", "next", "last", "first", "second", "third", "good", "bad",
    "real", "half", "zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
    "nine", "ten", "check", "match", "order", "point", "score", "count", "value", "level",
    "index", "query", "search", "model", "space", "gauge", "meter", "frame", "panel", "clock",
    "timer", "cache", "queue", "stack", "array", "graph", "chart", "label", "title", "input",
    "output", "state", "event", "error", "reply", "split", "merge", "shift", "scale", "slice",
    "chunk", "block", "batch", "token", "layer", "stage", "phase", "round", "group", "class",
    "field", "entry", "arrow", "curve", "angle", "plane", "chain", "store", "proxy", "route",
    "build", "patch", "watch", "serve", "print", "parse", "fetch", "share", "limit", "range",
    "bound", "drift", "noise", "pulse", "spark", "flash", "focus", "brush", "paint", "paper",
    "stone", "glass", "metal", "water", "earth", "plant", "bread", "fruit", "sweet", "fresh",
    "sharp", "rough", "small", "large", "great", "minor", "major", "extra", "inner", "outer",
    "upper", "lower", "front", "under", "above", "below", "still", "total", "final", "local",
    "quick", "brief", "exact", "simple", "single", "double", "triple", "normal", "common",
    "custom", "active", "static", "global", "public", "shared", "hidden", "silent", "broken",
    "closed", "locked", "packed", "sorted", "ranked", "scored", "cached", "queued", "linked",
    "nested", "hashed", "parsed", "signed", "sealed", "coffee", "tyre", "tire", "bike", "door",
    "wall", "room", "book", "desk", "hand", "face", "eye", "body", "wing", "foot", "road",
    "lane", "track", "train", "ship", "boat", "cart", "lamp", "bell", "coin", "dice", "ball",
    "cube", "cone", "disk", "disc", "wire", "cord", "tape", "film", "lens", "grid", "mesh",
    "hole", "plug", "jack", "knob", "dial", "gear", "pump", "tank", "tube", "coil", "cell",
    "atom", "ion", "wave", "beam", "ray", "arc", "dot", "bit", "byte", "char", "sign", "pin",
    "tab", "pad", "cap", "lid", "lip", "rim", "tip", "hub", "arm", "leg", "jaw", "fin", "pod",
    "bin", "bag", "cup", "jar", "pot", "pan", "can", "tin", "jug", "mug", "hat", "tie", "bow",
    "web", "net", "pen", "ink", "dye", "oil", "gas", "ice", "air", "sun", "sky", "sea", "bay",
    "log", "cat", "dog", "owl", "ant", "bee", "fox", "bat", "rat", "pig", "cow", "hen", "bug",
    "fly", "elk", "ram", "ape", "guy", "man", "boy", "kid", "son", "dad", "mom", "age", "day",
    "end", "way", "job", "law", "tax", "fee", "pay", "sum", "add", "sub", "mul", "div", "mod",
    "min", "max", "avg", "std", "var", "err", "res", "req", "ack", "syn", "fin", "rst", "get",
    "put", "run", "use", "try", "ask", "say", "see", "cut", "fit", "hit", "mix", "fix", "let",
    "win", "won", "aid", "aim", "act", "art", "encoder", "decoder", "server", "client",
    "worker", "leader", "router", "switch", "bridge", "broker", "driver", "parser", "reader",
    "writer", "sender", "master", "player", "viewer", "helper", "filter", "sensor", "buffer",
    "stream", "socket", "packet", "signal", "beacon", "cursor", "anchor", "marker", "banner",
    "button", "window", "screen", "canvas", "border", "margin", "header", "footer", "column",
    "widget", "drawer", "folder", "bucket", "record", "object", "vector", "matrix", "tensor",
    "scalar", "number", "string", "symbol", "letter", "phrase", "clause", "source", "target",
    "result", "answer", "metric", "weight", "radius", "height", "length", "volume", "energy",
    "charge", "spring", "piston", "handle", "funnel", "needle", "magnet", "mirror", "prism",
    "engine", "boiler", "fridge", "heater", "cooler", "runner", "walker", "keeper", "judge",
    "puncture",
})


@dataclass(frozen=True)
class _NameToken:
    raw: str
    low: str
    start: int
    end: int
    possessive: bool


@dataclass(frozen=True)
class _NameMatch:
    mid: str
    member: story.Member
    standing: str
    tok_start: int
    tok_end: int
    char_start: int
    char_end: int
    lint_only: bool


def _words_of(text: str) -> tuple[str, ...]:
    return tuple(str(m.group(0)) for m in _WORD_RE.finditer(text.casefold()))


def _phrase_in_words(needle: tuple[str, ...], haystack: tuple[str, ...]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    m = len(needle)
    for i in range(len(haystack) - m + 1):
        if haystack[i:i + m] == needle:
            return True
    return False


def _says_name(standing: str, text: str) -> bool:
    """Whole-word, case- and punctuation-insensitive check that `text` speaks `standing`."""
    return _phrase_in_words(_words_of(standing), _words_of(text))


def _name_tokens(text: str) -> list[_NameToken]:
    out: list[_NameToken] = []
    for m in _NAME_TOK_RE.finditer(text):
        raw = str(m.group(0))
        if raw.endswith(("'s", "’s")):
            base = raw[:-2].casefold()
            out.append(_NameToken(raw=raw, low=base, start=m.start(), end=m.end(), possessive=True))
        else:
            out.append(_NameToken(raw=raw, low=raw.casefold(), start=m.start(), end=m.end(), possessive=False))
    return out


def _is_plural_of(tok_low: str, word_low: str) -> bool:
    if len(word_low) < 2:
        return False
    if tok_low == word_low + "s":
        return True
    if tok_low == word_low + "es" and word_low.endswith(("s", "x", "z", "ch", "sh")):
        return True
    if word_low.endswith("y") and len(word_low) >= 3 and word_low[-2] not in "aeiou":
        if tok_low == word_low[:-1] + "ies":
            return True
    return False


def _clause_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    pos = 0
    for m in _CLAUSE_SPLIT_RE.finditer(text):
        if m.start() > pos:
            spans.append((pos, m.start()))
        pos = m.end()
    if pos < len(text):
        spans.append((pos, len(text)))
    return spans


def _exempt_match_indices(text: str, matches: Sequence[_NameMatch]) -> set[int]:
    """Return indices of `_NameMatch`es governed by an absence word in the same clause."""
    exempt: set[int] = set()
    for c_start, c_end in _clause_spans(text):
        clause = text[c_start:c_end]
        abs_matches = list(_ABSENCE_RE.finditer(clause))
        if not abs_matches:
            continue
        in_clause = [
            idx for idx, nm in enumerate(matches)
            if nm.char_start >= c_start and nm.char_end <= c_end
        ]
        if not in_clause:
            continue
        for am in abs_matches:
            a_start = c_start + am.start()
            a_end = c_start + am.end()

            def _dist(idx: int) -> int:
                nm = matches[idx]
                if nm.char_end <= a_start:
                    return a_start - nm.char_end
                if nm.char_start >= a_end:
                    return nm.char_start - a_end
                return 0

            def _between_abs(idx: int) -> str:
                nm = matches[idx]
                if nm.char_end <= a_start:
                    return text[nm.char_end:a_start]
                if nm.char_start >= a_end:
                    return text[a_end:nm.char_start]
                return ""

            direct = [
                idx for idx in in_clause
                if re.search(r"\b(?:and|or)\b", _between_abs(idx), re.IGNORECASE) is None
            ]
            cands = direct if direct else in_clause
            nearest = min(cands, key=_dist)
            exempt.add(nearest)
            nearest_nm = matches[nearest]
            if nearest_nm.char_end <= a_start:
                for other_idx in in_clause:
                    if other_idx == nearest:
                        continue
                    other_nm = matches[other_idx]
                    if other_nm.char_end <= nearest_nm.char_start:
                        between = text[other_nm.char_end:nearest_nm.char_start].strip().casefold()
                        if between in ("and", "or", "&"):
                            exempt.add(other_idx)
            elif nearest_nm.char_start >= a_end:
                for other_idx in in_clause:
                    if other_idx == nearest:
                        continue
                    other_nm = matches[other_idx]
                    if other_nm.char_start >= nearest_nm.char_end:
                        between = text[nearest_nm.char_end:other_nm.char_start].strip().casefold()
                        if between in ("and", "or", "&"):
                            exempt.add(other_idx)
    return exempt


def _resolve_name_matches(
    text: str,
    sorted_members: Sequence[tuple[str, story.Member, str, tuple[str, ...]]],
    other_name_words: dict[str, set[str]],
    duplicate_names: frozenset[tuple[str, ...]],
    x_quoted_words: frozenset[str],
) -> list[_NameMatch]:
    """Resolve declared standing names in `text` longest-first, classifying ambiguous one-word names as lint-only,
    and matching possessives/plurals only after exact longest-first resolution."""
    toks = _name_tokens(text)
    if not toks:
        return []
    claimed: list[bool] = [False] * len(toks)
    sent_quotes: list[tuple[int, int, tuple[str, ...]]] = [
        (qm.start(), qm.end(), _words_of(str(qm.group(0))[1:-1]))
        for qm in story._QUOTED.finditer(text)
    ]

    def _is_lint_only(mid: str, name_words: tuple[str, ...], tok_idx: int) -> bool:
        if len(name_words) >= 2:
            return name_words in duplicate_names
        w = name_words[0]
        if w in other_name_words[mid]:
            return True
        if w in x_quoted_words:
            return True
        if w in _COMMON_ONE_WORD_NAMES:
            return True
        tok = toks[tok_idx]
        raw_base = tok.raw[:-2] if tok.possessive else tok.raw
        if raw_base.islower() and raw_base.isalpha():
            for qs, qe, qwords in sent_quotes:
                if qs <= tok.start and tok.end <= qe and qwords != name_words:
                    return True
        return False

    matches: list[_NameMatch] = []

    # Pass 1: exact matches, longest declared name first.
    for mid, member, standing, name_words in sorted_members:
        m_len = len(name_words)
        if m_len == 0 or m_len > len(toks):
            continue
        for i in range(len(toks) - m_len + 1):
            if any(claimed[i:i + m_len]):
                continue
            if all(not toks[i + k].possessive and toks[i + k].low == name_words[k] for k in range(m_len)):
                for k in range(m_len):
                    claimed[i + k] = True
                matches.append(_NameMatch(
                    mid=mid,
                    member=member,
                    standing=standing,
                    tok_start=i,
                    tok_end=i + m_len,
                    char_start=toks[i].start,
                    char_end=toks[i + m_len - 1].end,
                    lint_only=_is_lint_only(mid, name_words, i),
                ))

    # Pass 2: possessives and plurals on remaining unclaimed tokens, longest declared name first.
    for mid, member, standing, name_words in sorted_members:
        m_len = len(name_words)
        if m_len == 0 or m_len > len(toks):
            continue
        last_w = name_words[-1]
        for i in range(len(toks) - m_len + 1):
            if any(claimed[i:i + m_len]):
                continue
            if not all(not toks[i + k].possessive and toks[i + k].low == name_words[k] for k in range(m_len - 1)):
                continue
            last_tok = toks[i + m_len - 1]
            if last_tok.possessive:
                ok = last_tok.low == last_w or _is_plural_of(last_tok.low, last_w)
            else:
                ok = _is_plural_of(last_tok.low, last_w)
            if ok:
                for k in range(m_len):
                    claimed[i + k] = True
                matches.append(_NameMatch(
                    mid=mid,
                    member=member,
                    standing=standing,
                    tok_start=i,
                    tok_end=i + m_len,
                    char_start=toks[i].start,
                    char_end=last_tok.end,
                    lint_only=_is_lint_only(mid, name_words, i),
                ))

    matches.sort(key=lambda nm: nm.char_start)
    return matches


def named_offscreen(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag each sentence that speaks a member's standing name while neither the member nor its
    standing name's words appear visibly on screen during the sentence.

    Resolves longest declared name first; refuses only unambiguous references (2+ word standing
    names, or 1-word names that are not common words, not part of another member's standing name or
    X-line quoted phrase, and not lower-case words inside another quoted phrase in the sentence).
    An absence word exempts only the member it governs in the same clause.
    """
    if not seens:
        return []
    plan = seens[0].plan
    named_members: list[tuple[str, story.Member, str, tuple[str, ...]]] = []
    for mid, member in plan.cast.items():
        standing = story.standing_name(member)
        if standing:
            nwords = _words_of(standing)
            if nwords:
                named_members.append((mid, member, standing, nwords))
    if not named_members:
        return []

    sorted_members = sorted(named_members, key=lambda item: (-len(item[3]), item[0]))
    other_name_words: dict[str, set[str]] = {}
    name_counts: dict[tuple[str, ...], int] = {}
    for mid, _, _, nwords in named_members:
        name_counts[nwords] = name_counts.get(nwords, 0) + 1
    duplicate_names = frozenset(nw for nw, cnt in name_counts.items() if cnt > 1)
    for mid, _, _, _ in named_members:
        words_set: set[str] = set()
        for other_mid, _, _, other_nw in named_members:
            if other_mid != mid:
                words_set.update(other_nw)
        other_name_words[mid] = words_set

    x_quoted_set: set[str] = set()
    for qm in story._QUOTED.finditer(plan.example):
        qwords = _words_of(str(qm.group(0))[1:-1])
        if len(qwords) >= 2:
            x_quoted_set.update(qwords)
    x_quoted_words = frozenset(x_quoted_set)

    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        matches = _resolve_name_matches(
            ref.text, sorted_members, other_name_words, duplicate_names, x_quoted_words
        )
        if not matches:
            continue
        exempt = _exempt_match_indices(ref.text, matches)
        active = [nm for idx, nm in enumerate(matches) if idx not in exempt]
        if not active:
            continue

        # Collapse multiple active mentions of the same member in one sentence:
        # refusal if any active mention is unambiguous, else lint-only.
        by_mid: dict[str, tuple[story.Member, str, bool]] = {}
        for nm in active:
            prev = by_mid.get(nm.mid)
            if prev is None:
                by_mid[nm.mid] = (nm.member, nm.standing, nm.lint_only)
            else:
                by_mid[nm.mid] = (prev[0], prev[1], prev[2] and nm.lint_only)

        samples = _sentence_samples(ref)
        vis_texts: list[str] | None = None
        for mid, (member, standing, is_lint_only) in by_mid.items():
            if any(_member_visible_at(ref.seen, mid, t) for t in samples):
                continue
            if vis_texts is None:
                seen_t: set[str] = set()
                vis_texts = []
                for t in samples:
                    for txt in _visible_texts_at(ref.seen, t):
                        if txt not in seen_t:
                            seen_t.add(txt)
                            vis_texts.append(txt)
            if any(_says_name(standing, txt) for txt in vis_texts):
                continue
            if _member_exited_before(ref.seen, mid, ref.t0):
                keep_repair = f"keep `{mid}` on screen (remove or move `> {mid}.exit` after this sentence, or bring it back)"
            elif member.poses:
                keep_repair = f"keep `{mid}` on screen (pose `> {mid}.{member.poses[0]}` before naming it)"
            else:
                keep_repair = f"keep `{mid}` on screen (bring it on before naming it)"
            fix = (
                f'{keep_repair}, write "{standing}" on the visible part that stands for it '
                f'(e.g. `> member.part ({standing})`), or drop "{standing}" from the sentence'
            )
            suffix = " (lint only)" if is_lint_only else ""
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="named_offscreen",
                who=mid,
                says=(
                    f'"{ref.text}" names `{mid}` ("{standing}"), but neither `{mid}` nor "{standing}" '
                    f"is visibly on screen during this sentence{suffix}"
                ),
                fix=fix,
                lint_only=is_lint_only,
            ))
    return out


# Check 3: shown_unnamed -------------------------------------------------------------------------

_STOP_WORDS: frozenset[str] = frozenset({
    "a",
    "an",
    "the",
    "of",
    "to",
    "in",
    "on",
    "at",
    "by",
    "for",
    "is",
    "it",
    "vs",
    "and",
    "or",
})

_COMPOUND_EXPR_RE = re.compile(r"\bvs\b|\+|\s[-−]\s", re.IGNORECASE)


def _subsequence_in(needle: Sequence[Decimal], haystack: Sequence[Decimal]) -> bool:
    """Whether `needle` appears as a contiguous ordered subsequence of `haystack`."""
    m = len(needle)
    if m == 0 or m > len(haystack):
        return False
    for i in range(len(haystack) - m + 1):
        if list(haystack[i:i + m]) == list(needle):
            return True
    return False


def _word_matches(word: str, sentence_words: frozenset[str]) -> bool:
    if word in sentence_words:
        return True
    if word + "s" in sentence_words or word + "es" in sentence_words:
        return True
    if len(word) > 3 and word.endswith("s") and word[:-1] in sentence_words:
        return True
    return False


def _first_spoken_index(
    val: str,
    sent_words: Sequence[frozenset[str]],
    sent_nums: Sequence[tuple[Decimal, ...]],
) -> int | None:
    """Earliest global sentence index where `val` is named by the narration, or None if never spoken."""
    nums = extract_screen_numbers(val)
    if nums:
        if len(nums) == 1:
            target = nums[0]
            for g, snums in enumerate(sent_nums):
                if target in snums:
                    return g
            return None
        # Compound expression / comparison ("0.48 + 0.48", "0.48 - 0.48", "0.96 vs 0.00"):
        # satisfied once every constituent number has been spoken in the film.
        if _COMPOUND_EXPR_RE.search(val) is not None:
            needed = set(nums)
            seen_so_far: set[Decimal] = set()
            for g, snums in enumerate(sent_nums):
                seen_so_far.update(snums)
                if needed <= seen_so_far:
                    return g
            return None
        # Coordinate / ordered multi-number value like "(0.8, 0.6)" or "SYN-ACK 5000, ack 1001":
        # require ordered contiguous match in one sentence so "(0.6, 0.8)" does not satisfy "(0.8, 0.6)".
        for g, snums in enumerate(sent_nums):
            if _subsequence_in(nums, snums):
                return g
        return None

    # Pure-word value (e.g. "cosine", "multiply, add"): match all content words in one sentence.
    cwords = [w for w in _words_of(val) if len(w) >= 2 and w not in _STOP_WORDS]
    if not cwords:
        return None
    for g, sw in enumerate(sent_words):
        if all(_word_matches(w, sw) for w in cwords):
            return g
    return None


def _allow_early(
    first_shown: int,
    first_named: int,
    refs: Sequence[_SentRef],
    *,
    allow_same_beat_lead: bool,
) -> bool:
    """Whether showing at `first_shown` before naming at `first_named` is within the allowed lead."""
    if first_shown >= first_named:
        return True
    same_beat = refs[first_shown].beat_key == refs[first_named].beat_key
    if first_shown == 0 and same_beat:
        return True
    if allow_same_beat_lead and same_beat and first_named - first_shown <= VALUE_BEAT_LEAD:
        return True
    return False


def _part_shows_value_in(ref: _SentRef, member_id: str, part: str, val: str, samples: Sequence[float]) -> bool:
    """Whether `member_id.part` displays `val` at some sample time during `ref`."""
    d = ref.seen.drawings.get(member_id)
    if d is None or d.screen is not None:
        return False
    want_nums = extract_screen_numbers(val)
    for t in samples:
        if ref.seen.covered(t):
            continue
        for a in ref.seen.tl.tracks:
            if a.kind != "drawing" or a.member != member_id or stage.presence(a, t) <= VIS_FLOOR:
                continue
            for pl in stage._part_value_placements(a, t, d, stage.place(a, t), ref.seen.text_min):
                if pl.part == part and pl.u > 0.0:
                    if pl.inside and stage._rendered_opacity(a, t, d, part) <= VIS_FLOOR:
                        continue
                    if pl.text == val or (want_nums and extract_screen_numbers(pl.text) == want_nums):
                        return True
    return False


type _OwnerKind = Literal["actor", "part", "diagram"]


def _owner_texts_at(
    s: Seen,
    owner_kind: _OwnerKind,
    actor_id: str,
    part: str,
    t: float,
) -> list[str]:
    """Visible value texts currently displayed on the specific owner (`actor`, `actor.part`, or `diagram.part`)."""
    if owner_kind == "diagram":
        tl = s.tl
        if not isinstance(tl, runtime.Timeline):
            return []
        figs = dict(tl.figures)
        trs = dict(tl.tracks_of)
        out_fig: list[str] = []
        for ov in tl.overlays:
            if ov.kind != "figure" or ov.what != actor_id or ov.alpha(t) <= VIS_FLOOR:
                continue
            if actor_id not in figs or actor_id not in trs:
                continue
            fig = figs[actor_id]
            tr = trs[actor_id]
            mo = runtime.moment(fig, tr, t)
            shown_map = {p: mo.shown[p] * mo.level[p] for p in fig.parts}
            for tn in fig.texts:
                if tn.get("id") != part:
                    continue
                if notation.visible(fig, tn, shown_map) <= VIS_FLOOR:
                    continue
                if part in mo.text:
                    frm, to, u = mo.text[part]
                    if u < 0.6 and frm:
                        out_fig.append(frm)
                    if to:
                        out_fig.append(to)
                else:
                    txt = notation.content(tn)
                    if txt:
                        out_fig.append(txt)
        return out_fig

    if s.covered(t):
        return []

    out: list[str] = []
    for a in s.tl.tracks:
        if a.kind != "drawing" or a.id != actor_id or stage.presence(a, t) <= VIS_FLOOR:
            continue
        d = s.drawings.get(a.member)
        if d is None or d.screen is not None:
            continue
        if owner_kind == "actor":
            if d.label is not None:
                if stage._rendered_opacity(a, t, d, d.label[0]) > VIS_FLOOR:
                    lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d, text_min=s.text_min)
                    if lbl_val and lbl_u > 0.5:
                        out.append(lbl_val)
                    elif lbl_name and a.name is None:
                        out.append(lbl_name)
            else:
                for s_t, e_t, val in a.values:
                    if val and s_t - stage.FADE < t < e_t + stage.FADE and stage._window(t, s_t, e_t) > VIS_FLOOR:
                        out.append(val)
        else:  # owner_kind == "part"
            if stage._in_label_value(d, part, s.text_min):
                if d.label is not None and stage._rendered_opacity(a, t, d, d.label[0]) > VIS_FLOOR:
                    lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d, text_min=s.text_min)
                    if lbl_val and lbl_u > 0.5:
                        out.append(lbl_val)
                    elif lbl_name and a.name is None:
                        out.append(lbl_name)
            else:
                for pl in stage._part_value_placements(a, t, d, stage.place(a, t), s.text_min):
                    if pl.part == part and pl.text and pl.u > 0.0:
                        if pl.inside and stage._rendered_opacity(a, t, d, part) <= VIS_FLOOR:
                            continue
                        out.append(pl.text)
    return out


def _owner_shows_value_in(
    ref: _SentRef,
    owner_kind: _OwnerKind,
    actor_id: str,
    part: str,
    val: str,
    samples: Sequence[float],
) -> bool:
    """Whether the specific owner visibly displays `val` at some sample time during `ref`."""
    want_nums = extract_screen_numbers(val)
    want_words = _words_of(val)
    # Strip leading copy name (e.g. `ant 3` on `card:ant` is rendered as `3` beside `ant`).
    copy_name = actor_id.partition(":")[2] if ":" in actor_id else ""
    stripped = stage._strip(copy_name, val) if copy_name else val
    stripped_words = _words_of(stripped)
    for t in samples:
        for vt in _owner_texts_at(ref.seen, owner_kind, actor_id, part, t):
            if vt == val or vt == stripped:
                return True
            if want_nums:
                vt_nums = extract_screen_numbers(vt)
                if _subsequence_in(want_nums, vt_nums):
                    # If `val` also carries non-numeric words (beyond the copy name), check them too.
                    non_num_words = [w for w in stripped_words if not w.isdigit()]
                    if not non_num_words or all(w in _words_of(vt) for w in non_num_words):
                        return True
            elif want_words and _phrase_in_words(want_words, _words_of(vt)):
                return True
    return False


def _spoken_num_seq(text: str) -> tuple[Decimal, ...]:
    """Sequence of spoken numbers in `text`, expanding dotted numbers into their digit runs."""
    seq: list[Decimal] = []
    for sn in parse_spoken_numbers(text):
        if sn.dotted:
            seq.extend(_canon(Decimal(seg)) for seg in sn.dotted.split("."))
        else:
            seq.append(sn.value)
    return tuple(seq)


def shown_unnamed(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag standing-named members, value-bearing hidden parts, and values shown before narration names them (lint only)."""
    if not seens:
        return []
    plan = seens[0].plan
    refs = _film_sentences(seens)
    if not refs:
        return []

    all_samples: list[list[float]] = [_sentence_samples(ref) for ref in refs]
    sent_words: list[frozenset[str]] = [frozenset(_words_of(ref.text)) for ref in refs]
    sent_nums: list[tuple[Decimal, ...]] = [_spoken_num_seq(ref.text) for ref in refs]

    out: list[SyncFinding] = []

    # 1. Standing-named members.
    for mid, member in plan.cast.items():
        standing = story.standing_name(member)
        if not standing:
            continue
        first_named = next((g for g, ref in enumerate(refs) if _says_name(standing, ref.text)), None)
        if first_named is None:
            continue  # backdrop: never spoken anywhere in the film
        first_shown = next(
            (g for g, ref in enumerate(refs) if any(_member_visible_at(ref.seen, mid, t) for t in all_samples[g])),
            None,
        )
        if first_shown is None:
            continue
        if not _allow_early(first_shown, first_named, refs, allow_same_beat_lead=False):
            ref = refs[first_shown]
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="shown_unnamed",
                who=mid,
                says=(
                    f'`{mid}` ("{standing}") becomes visible here before the narration names it '
                    f"in sentence {first_named + 1} (lint only)"
                ),
                fix=f"delay bringing `{mid}` on screen until sentence {first_named + 1}, or name \"{standing}\" here",
                lint_only=True,
            ))

    # Collect every value assigned to drawing parts (and all direction values) across the film,
    # preserving full instance ids (`card:ant`, not `card`).
    part_values: dict[tuple[str, str], list[str]] = {}
    directed_values: list[tuple[_OwnerKind, str, str, str, str]] = []  # (kind, actor_id, part, owner, val)
    seen_directed: set[tuple[_OwnerKind, str, str, str]] = set()
    for s in seens:
        for sen in s.ch.sentences:
            for c in sen.changes:
                match c:
                    case Light(who=who, part=part, value=value):
                        if value:
                            key = (str(who.member), str(part))
                            vals = part_values.setdefault(key, [])
                            if value not in vals:
                                vals.append(value)
                            who_id = str(who)
                            part_s = str(part)
                            dkey: tuple[_OwnerKind, str, str, str] = ("part", who_id, part_s, value)
                            if dkey not in seen_directed:
                                seen_directed.add(dkey)
                                directed_values.append(("part", who_id, part_s, f"{who_id}.{part_s}", value))
                    case Pose(who=who, value=value):
                        if value:
                            who_id = str(who)
                            dkey = ("actor", who_id, "", value)
                            if dkey not in seen_directed:
                                seen_directed.add(dkey)
                                directed_values.append(("actor", who_id, "", who_id, value))
                    case Write(diagram=diagram, part=part, text=text):
                        if text:
                            diag_s = str(diagram)
                            part_s = str(part)
                            dkey = ("diagram", diag_s, part_s, text)
                            if dkey not in seen_directed:
                                seen_directed.add(dkey)
                                directed_values.append(("diagram", diag_s, part_s, f"{diag_s}.{part_s}", text))
                    case (
                        Move()
                        | Link()
                        | Exit()
                        | Type()
                        | Mark()
                        | Hold()
                        | Show()
                        | Hide()
                        | Dim()
                        | LightInDiagram()
                        | Draw()
                        | MoveInDiagram()
                        | Tint()
                    ):
                        pass
                    case _ as never:
                        assert_never(never)

    # 2. Hidden drawing parts carrying a single distinct value (e.g. arrows in a vector plane).
    # If such a part becomes visible naked (without its value) before the narration first names
    # its value, flag it with zero lead allowance.
    flagged_vals: set[tuple[str, str]] = set()
    drawings_all: dict[str, cast.Drawing] = {}
    for s in seens:
        for mid, drw in s.drawings.items():
            drawings_all.setdefault(mid, drw)

    for (mid, part), vals in part_values.items():
        if len(vals) != 1:
            continue
        member = plan.cast.get(mid)
        d = drawings_all.get(mid)
        if member is None or d is None or d.screen is not None or part not in d.parts:
            continue
        if stage._in_label(d, part):
            continue
        # Only parts that are hidden in at least one pose (newly-revealed elements, not permanent body parts).
        if not any(stage._part_opacity(d, p, part) <= 1e-6 for p in member.poses):
            continue
        val = vals[0]
        first_named = _first_spoken_index(val, sent_words, sent_nums)
        if first_named is None:
            continue
        first_part_vis = next(
            (g for g, ref in enumerate(refs) if any(_part_visible_at(ref.seen, mid, part, t) for t in all_samples[g])),
            None,
        )
        if first_part_vis is None:
            continue
        has_val_already = _part_shows_value_in(refs[first_part_vis], mid, part, val, all_samples[first_part_vis])
        if not _allow_early(first_part_vis, first_named, refs, allow_same_beat_lead=has_val_already):
            ref = refs[first_part_vis]
            flagged_vals.add((f"{mid}.{part}", val))
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="shown_unnamed",
                who=f"{mid}.{part}",
                says=(
                    f"`{mid}.{part}` (carrying `{val}`) becomes visible here before the narration "
                    f"names it in sentence {first_named + 1} (lint only)"
                ),
                fix=(
                    f"keep `{part}` hidden in the pose used here and reveal `{mid}.{part}` in "
                    f"sentence {first_named + 1}, or introduce `{val}` here"
                ),
                lint_only=True,
            ))

    # 3. Values displayed on screen (from Pose, Light, Write) before narration names them,
    # checked strictly on the owner that displays the value.
    for owner_kind, actor_id, part, owner, val in directed_values:
        base_mid = actor_id.partition(":")[0]
        if (f"{base_mid}.{part}" if part else base_mid, val) in flagged_vals or (owner, val) in flagged_vals:
            continue
        # Skip a value that simply repeats its member's standing name (covered by category 1).
        base_member = plan.cast.get(base_mid)
        if base_member is not None:
            st_name = story.standing_name(base_member)
            if st_name and story.redundant_value(val, st_name):
                continue
        first_named = _first_spoken_index(val, sent_words, sent_nums)
        if first_named is None:
            continue
        first_vis = next(
            (
                g
                for g, ref in enumerate(refs)
                if _owner_shows_value_in(ref, owner_kind, actor_id, part, val, all_samples[g])
            ),
            None,
        )
        if first_vis is None:
            continue
        if not _allow_early(first_vis, first_named, refs, allow_same_beat_lead=True):
            ref = refs[first_vis]
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="shown_unnamed",
                who=owner,
                says=(
                    f"value `{val}` on `{owner}` appears on screen here before the narration "
                    f"names it in sentence {first_named + 1} (lint only)"
                ),
                fix=(
                    f"move the value `({val})` on `{owner}` to sentence {first_named + 1} "
                    f"(or at most one sentence earlier in the same beat)"
                ),
                lint_only=True,
            ))

    return out


# Check 4: wordless_part & lit empty containers --------------------------------------------------

_NUMBERED_PART_RE = re.compile(r"^(.+?)(?:_)?(\d+)$")


def _is_numbered_sibling(part: str, all_parts: Iterable[str]) -> bool:
    """Whether `part` belongs to a numbered sibling series (e.g. `slot_1..slot_4`, `slot0..slot4`)."""
    m = stage.PIECE.match(part)
    if m is not None:
        stem = m[1]
        return sum(1 for p in all_parts if (mp := stage.PIECE.match(p)) is not None and mp[1] == stem) > 1
    m2 = _NUMBERED_PART_RE.match(part)
    if m2 is not None:
        stem2 = m2[1]
        return sum(1 for p in all_parts if (mp2 := _NUMBERED_PART_RE.match(p)) is not None and mp2[1] == stem2) > 1
    return False


def _parse_points(pts_attr: str) -> list[tuple[float, float]]:
    nums = [float(x) for x in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", pts_attr)]
    return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]


def _is_axis_aligned(p0: tuple[float, float], p1: tuple[float, float], eps: float = 0.5) -> str:
    """Return 'h' (horizontal), 'v' (vertical), or '' for segment p0->p1."""
    dx = abs(p1[0] - p0[0])
    dy = abs(p1[1] - p0[1])
    if dy <= eps and dx > eps:
        return "h"
    if dx <= eps and dy > eps:
        return "v"
    return ""


def _is_u_bracket(pts: Sequence[tuple[float, float]]) -> bool:
    """Whether a 4-vertex polyline forms an orthogonal 3-sided U/C bracket (open on one side)."""
    if len(pts) != 4:
        return False
    a0 = _is_axis_aligned(pts[0], pts[1])
    a1 = _is_axis_aligned(pts[1], pts[2])
    a2 = _is_axis_aligned(pts[2], pts[3])
    if not (a0 and a1 and a2) or a0 != a2 or a0 == a1:
        return False
    if a0 == "v":
        # Vertical arms going opposite ways (U opening up or down) with a wide horizontal bar.
        dy0 = pts[1][1] - pts[0][1]
        dy2 = pts[3][1] - pts[2][1]
        span = abs(pts[2][0] - pts[1][0])
        return dy0 * dy2 < 0 and span >= 16.0
    # Horizontal arms going opposite ways (C opening left or right) with a vertical bar.
    dx0 = pts[1][0] - pts[0][0]
    dx2 = pts[3][0] - pts[2][0]
    span = abs(pts[2][1] - pts[1][1])
    return dx0 * dx2 < 0 and span >= 16.0


def _is_axis_stem(pts: Sequence[tuple[float, float]]) -> bool:
    return len(pts) == 2 and bool(_is_axis_aligned(pts[0], pts[1]))


type _RectInfo = tuple[float, float, float, float, float, str]  # x, y, w, h, rx, fill


def _is_inside_rect(inner: _RectInfo, outer: _RectInfo) -> bool:
    ix, iy, iw, ih, _, _ = inner
    ox, oy, ow, oh, _, _ = outer
    return (
        iw > 0.0
        and ih > 0.0
        and ix > ox + 0.5
        and iy > oy + 0.5
        and ix + iw < ox + ow - 0.5
        and iy + ih < oy + oh - 0.5
    )


def _rect_container_kind(
    rects: Sequence[_RectInfo],
    *,
    min_w: float,
    min_h: float,
    min_aspect: float,
) -> str:
    """Classify 1–2 `<rect>` shapes as a text container (`'pill'` or `'rounded box'`), or `''`.

    Matches:
      - a capsule/pill (`rx >= 0.25 * h`),
      - a single unfilled rounded outline box (`fill` absent or `'none'`, `rx > 0`),
      - a framed double text box (two concentric rects, both wide enough to hold text).
    Excludes plain filled low-radius rectangles (like thick bars or arrow shafts).
    """
    if not rects or len(rects) > 2:
        return ""
    for _, _, w, h, rx, _ in rects:
        if rx > 0.0 and w >= min_w and h >= min_h and (w / max(h, 1e-6)) >= min_aspect and rx >= 0.25 * h:
            return "pill"
    if len(rects) == 1:
        _, _, w, h, rx, fill = rects[0]
        if fill in ("", "none") and rx > 0.0 and w >= min_w and h >= min_h and (w / max(h, 1e-6)) >= min_aspect:
            return "rounded box"
        return ""
    r0, r1 = rects[0], rects[1]
    if _is_inside_rect(r1, r0):
        outer, inner = r0, r1
    elif _is_inside_rect(r0, r1):
        outer, inner = r1, r0
    else:
        return ""
    _, _, ow, oh, _, _ = outer
    _, _, iw, ih, _, _ = inner
    if ow >= min_w and oh >= min_h and (ow / max(oh, 1e-6)) >= min_aspect and (iw / max(ih, 1e-6)) >= min_aspect:
        return "rounded box"
    return ""


def _is_pointed_tag_polygon(
    pts: Sequence[tuple[float, float]],
    *,
    min_w: float,
    min_h: float,
) -> bool:
    """Whether a 5-vertex polygon forms a horizontal pointed luggage/price tag."""
    if len(pts) != 5:
        return False
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    w = max_x - min_x
    h = max_y - min_y
    if w < min_w or h < min_h or (w / max(h, 1e-6)) < 1.3:
        return False
    tol = max(1.5, 0.03 * max(w, h))
    top = [p for p in pts if abs(p[1] - min_y) <= tol]
    bot = [p for p in pts if abs(p[1] - max_y) <= tol]
    mid = [p for p in pts if abs(p[1] - min_y) > tol and abs(p[1] - max_y) > tol]
    if len(top) != 2 or len(bot) != 2 or len(mid) != 1:
        return False
    tip = mid[0]
    if not (min_y + 0.15 * h <= tip[1] <= max_y - 0.15 * h):
        return False
    if abs(tip[0] - max_x) > tol and abs(tip[0] - min_x) > tol:
        return False
    top_xs = sorted(p[0] for p in top)
    bot_xs = sorted(p[0] for p in bot)
    return abs(top_xs[0] - bot_xs[0]) <= tol and abs(top_xs[1] - bot_xs[1]) <= tol


def _tag_container_kind(
    rects: Sequence[_RectInfo],
    polys: Sequence[list[tuple[float, float]]],
    eyelets: Sequence[float],
    strings: Sequence[list[tuple[float, float]]],
    other_count: int,
    *,
    min_w: float,
    min_h: float,
    max_eyelet_r: float,
) -> str:
    """Classify an empty luggage/price tag shape (1 body + optional eyelet + optional string), or `''`."""
    if other_count > 0 or len(eyelets) > 1 or len(strings) > 1:
        return ""
    if any(r > max_eyelet_r for r in eyelets):
        return ""
    if any(len(s) != 2 for s in strings):
        return ""
    pointed_polys = [pts for pts in polys if _is_pointed_tag_polygon(pts, min_w=min_w, min_h=min_h)]
    if len(pointed_polys) == 1 and len(polys) == 1 and not rects:
        return "tag"
    if len(rects) == 1 and not polys and (len(eyelets) + len(strings)) >= 1:
        _, _, w, h, rx, fill = rects[0]
        if w >= min_w and h >= min_h and (w / max(h, 1e-6)) >= 1.3:
            if (rx > 0.0 and rx >= 0.25 * h) or (rx > 0.0 and fill in ("", "none")):
                return "tag"
    return ""


def _drawing_part_container_kind(d: cast.Drawing, part: str) -> str:
    """Describe why a leaf drawing part looks like a text container by shape, or `''` if it does not."""
    frag = d.parts.get(part, "")
    if not frag:
        return ""
    if d.label is not None and part == d.label[0]:
        return "label box"
    # Skip wrapper parts that contain nested child parts.
    if cast.PLACE.search(frag) is not None:
        return ""

    try:
        root = ET.fromstring(f"<g>{frag}</g>")
    except ET.ParseError:
        return ""

    shapes = [el for el in root if el.tag in ("rect", "ellipse", "circle", "polygon", "polyline", "line", "path")]
    if not shapes:
        return ""

    # 1. Pill, unfilled rounded outline box, or concentric double text box (1–2 rects).
    if all(el.tag == "rect" for el in shapes) and len(shapes) <= 2:
        rects: list[_RectInfo] = [
            (
                float(el.get("x", "0") or "0"),
                float(el.get("y", "0") or "0"),
                float(el.get("width", "0") or "0"),
                float(el.get("height", "0") or "0"),
                float(el.get("rx", "0") or "0"),
                (el.get("fill") or "").strip().casefold(),
            )
            for el in shapes
        ]
        kind = _rect_container_kind(rects, min_w=24.0, min_h=6.0, min_aspect=1.5)
        if kind:
            return kind

    # 2. Orthogonal U/C-bracket polyline with optional perpendicular stem (e.g. query.word_flat).
    if all(el.tag in ("polyline", "line") for el in shapes) and len(shapes) <= 2:
        pts_list: list[list[tuple[float, float]]] = []
        for el in shapes:
            if el.tag == "polyline":
                pts_list.append(_parse_points(el.get("points", "")))
            else:
                pts_list.append([
                    (float(el.get("x1", "0") or "0"), float(el.get("y1", "0") or "0")),
                    (float(el.get("x2", "0") or "0"), float(el.get("y2", "0") or "0")),
                ])
        brackets = [pts for pts in pts_list if _is_u_bracket(pts)]
        others = [pts for pts in pts_list if not _is_u_bracket(pts)]
        if len(brackets) == 1 and all(_is_axis_stem(pts) for pts in others):
            return "bracket"

    # 3. Empty tag (5-vertex pointed tag or pill/outline rect + eyelet/string, no interior marks).
    if len(shapes) <= 3:
        t_rects: list[_RectInfo] = []
        t_polys: list[list[tuple[float, float]]] = []
        t_eyelets: list[float] = []
        t_strings: list[list[tuple[float, float]]] = []
        t_other = 0
        for el in shapes:
            if el.tag == "rect":
                t_rects.append((
                    float(el.get("x", "0") or "0"),
                    float(el.get("y", "0") or "0"),
                    float(el.get("width", "0") or "0"),
                    float(el.get("height", "0") or "0"),
                    float(el.get("rx", "0") or "0"),
                    (el.get("fill") or "").strip().casefold(),
                ))
            elif el.tag == "polygon":
                t_polys.append(_parse_points(el.get("points", "")))
            elif el.tag == "circle":
                t_eyelets.append(float(el.get("r", "0") or "0"))
            elif el.tag == "ellipse":
                t_eyelets.append(max(float(el.get("rx", "0") or "0"), float(el.get("ry", "0") or "0")))
            elif el.tag == "polyline":
                t_strings.append(_parse_points(el.get("points", "")))
            elif el.tag == "line":
                t_strings.append([
                    (float(el.get("x1", "0") or "0"), float(el.get("y1", "0") or "0")),
                    (float(el.get("x2", "0") or "0"), float(el.get("y2", "0") or "0")),
                ])
            else:
                t_other += 1
        tag_kind = _tag_container_kind(
            t_rects, t_polys, t_eyelets, t_strings, t_other,
            min_w=24.0, min_h=6.0, max_eyelet_r=6.0,
        )
        if tag_kind:
            return tag_kind

    return ""


def _figure_part_container_kind(fig: notation.Figure, pid: str) -> str:
    """Describe why a figure part (`cast/*.svg`) looks like an empty text container by shape, or `''`."""
    node = fig.parts[pid]
    if node.tag == "text" or pid in fig.drawn or pid in fig.places or "data-place" in node.attrs:
        return ""
    # Skip groups that hold any text or any nested named part.
    for desc in node.walk():
        if desc is node:
            continue
        if desc.tag == "text":
            return ""
        did = desc.get("id")
        if did is not None and did in fig.parts:
            return ""

    shapes = [n for n in node.walk() if n.tag in notation.SHAPES]
    if not shapes:
        return ""

    def _px(val: str) -> float:
        return float(val.removesuffix("px") or "0")

    # 1. Pill, unfilled rounded outline box, or concentric double text box.
    if all(n.tag == "rect" for n in shapes) and len(shapes) <= 2:
        rects: list[_RectInfo] = [
            (
                _px(n.get("x", "0")),
                _px(n.get("y", "0")),
                _px(n.get("width", "0")),
                _px(n.get("height", "0")),
                _px(n.get("rx", "0")),
                n.get("fill", "").strip().casefold(),
            )
            for n in shapes
        ]
        kind = _rect_container_kind(rects, min_w=40.0, min_h=16.0, min_aspect=1.2)
        if kind:
            return kind

    # 2. Orthogonal U/C-bracket + optional stem.
    if all(n.tag in ("polyline", "line") for n in shapes) and len(shapes) <= 2:
        pts_list: list[list[tuple[float, float]]] = []
        for n in shapes:
            if n.tag == "polyline":
                pts_list.append(_parse_points(n.get("points", "")))
            else:
                pts_list.append([
                    (_px(n.get("x1", "0")), _px(n.get("y1", "0"))),
                    (_px(n.get("x2", "0")), _px(n.get("y2", "0"))),
                ])
        brackets = [pts for pts in pts_list if _is_u_bracket(pts)]
        others = [pts for pts in pts_list if not _is_u_bracket(pts)]
        if len(brackets) == 1 and all(_is_axis_stem(pts) for pts in others):
            return "bracket"

    # 3. Empty tag.
    if len(shapes) <= 3:
        t_rects: list[_RectInfo] = []
        t_polys: list[list[tuple[float, float]]] = []
        t_eyelets: list[float] = []
        t_strings: list[list[tuple[float, float]]] = []
        t_other = 0
        for n in shapes:
            if n.tag == "rect":
                t_rects.append((
                    _px(n.get("x", "0")),
                    _px(n.get("y", "0")),
                    _px(n.get("width", "0")),
                    _px(n.get("height", "0")),
                    _px(n.get("rx", "0")),
                    n.get("fill", "").strip().casefold(),
                ))
            elif n.tag == "polygon":
                t_polys.append(_parse_points(n.get("points", "")))
            elif n.tag == "circle":
                t_eyelets.append(_px(n.get("r", "0")))
            elif n.tag == "ellipse":
                t_eyelets.append(max(_px(n.get("rx", "0")), _px(n.get("ry", "0"))))
            elif n.tag == "polyline":
                t_strings.append(_parse_points(n.get("points", "")))
            elif n.tag == "line":
                t_strings.append([
                    (_px(n.get("x1", "0")), _px(n.get("y1", "0"))),
                    (_px(n.get("x2", "0")), _px(n.get("y2", "0"))),
                ])
            else:
                t_other += 1
        tag_kind = _tag_container_kind(
            t_rects, t_polys, t_eyelets, t_strings, t_other,
            min_w=40.0, min_h=16.0, max_eyelet_r=14.0,
        )
        if tag_kind:
            return tag_kind

    return ""


def _docking_targets_of(sentences: Iterable[story.Sentence]) -> set[tuple[str, str]]:
    """Every `(member_id, part)` targeted by a `Move` direction in `sentences`."""
    targets: set[tuple[str, str]] = set()
    for sen in sentences:
        for c in sen.changes:
            match c:
                case Move(to=to):
                    match to:
                        case Target(host=host, part=part):
                            if part is not None:
                                targets.add((str(host.member), str(part)))
                        case Home():
                            pass
                        case _ as never:
                            assert_never(never)
                case (
                    Pose()
                    | Light()
                    | Link()
                    | Exit()
                    | Type()
                    | Mark()
                    | Hold()
                    | Show()
                    | Hide()
                    | Dim()
                    | LightInDiagram()
                    | Draw()
                    | MoveInDiagram()
                    | Tint()
                    | Write()
                ):
                    pass
                case _ as never:
                    assert_never(never)
    return targets


def _docking_targets(seens: Sequence[Seen]) -> set[tuple[str, str]]:
    """Every `(member_id, part)` targeted by a `Move` direction anywhere in the film."""
    return _docking_targets_of(sen for s in seens for sen in s.ch.sentences)


def lit_empty_container_faults(
    timeline: stage.Timeline,
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: Sequence[words.Spoken] | None = None,
    *,
    text: str | None = None,
) -> list[tuple[int, int, float, str, str]]:
    """Find `Light` directions that light a visible non-label drawing part shaped as an empty text
    container (bracket, pill, rounded box, or tag) with no words on it at that moment.

    Returns `(sentence_idx, line_no, t_rep, who, reason)` for `lit_empty_label`.
    Label boxes themselves are already checked by `stage.timeline_faults`.
    """
    change_lines, _, change_raw = stage._chapter_lines(text) if text is not None else ({}, {}, {})
    byid: dict[str, stage.Actor] = {a.id: a for a in timeline.tracks}
    docked = _docking_targets_of(chapter.sentences)
    faults: list[tuple[int, int, float, str, str]] = []
    used_points: dict[tuple[str, int, str], int] = {}

    for k, sen in enumerate(chapter.sentences):
        if k >= len(timeline.sentences):
            break
        s0, s1 = timeline.sentences[k]
        sp = spoken[k] if spoken is not None and k < len(spoken) else None

        for chg_idx, c in enumerate(sen.changes):
            match c:
                case Light(who=who, part=part, value=value, cue=cue):
                    who_id = str(who)
                    part_s = str(part)
                    actor = byid.get(who_id)
                    member = plan.cast.get(who.member)
                    d = drawings.get(who.member)
                    if actor is None or member is None or d is None or d.screen is not None:
                        continue
                    if stage._in_label(d, part_s):
                        continue
                    if (who.member, part_s) in docked:
                        continue
                    all_part_names = [p for p in d.parts if p]
                    if _is_numbered_sibling(part_s, all_part_names):
                        continue
                    kind = _drawing_part_container_kind(d, part_s)
                    if not kind:
                        continue
                    if sp is not None:
                        t0 = s0 + (sp.starts[cue] if cue is not None and cue < len(sp.starts) else 0.0)
                    else:
                        pts = [p[0] for p in actor.points if p[2] == part_s and abs(p[1] - (s1 + stage.FADE)) < 1e-6]
                        idx = used_points.get((who_id, k, part_s), 0)
                        t0 = pts[idx] if idx < len(pts) else s0
                        used_points[(who_id, k, part_s)] = idx + 1
                    t_show = t0 + stage.FADE
                    t_rep = min(t_show, s1)
                    if stage.presence(actor, t_show) <= 1e-6 or stage._rendered_opacity(actor, t_show, d, part_s) <= 1e-6:
                        continue
                    placements = stage._part_value_placements(actor, t_show, d, stage.place(actor, t_show), timeline.text_min)
                    if any(pl.part == part_s and pl.text and pl.u > 0.0 for pl in placements):
                        continue
                    line = change_lines.get((k, chg_idx), k + 1)
                    raw_line = change_raw.get((k, chg_idx))
                    offending = stage._direction_line(c, sen, raw_line)
                    cue_sfx = stage._cue_suffix(c, sen, raw_line)
                    extra = (
                        " (a value naming a later chapter's term is withheld until that chapter)"
                        if value
                        else ""
                    )
                    fix_line = f"> {who}.{part_s} (text){cue_sfx}"
                    reason = (
                        f"`{who}.{part_s}` is drawn as an empty {kind} with no words yet{extra}: "
                        f"give it words (`{fix_line}`) or light `{who}` itself instead of `{offending}`."
                    )
                    faults.append((k, line, t_rep, f"{who}.{part_s}", reason))
                case (
                    Pose()
                    | Move()
                    | Link()
                    | Exit()
                    | Type()
                    | Mark()
                    | Hold()
                    | Show()
                    | Hide()
                    | Dim()
                    | LightInDiagram()
                    | Draw()
                    | MoveInDiagram()
                    | Tint()
                    | Write()
                ):
                    pass
                case _ as never:
                    assert_never(never)

    return faults


def _drawing_part_ever_holds_words(
    seens: Sequence[Seen],
    refs: Sequence[_SentRef],
    all_samples: Sequence[Sequence[float]],
    member_id: str,
    part: str,
) -> bool:
    """Whether `member_id.part` ever carries visible words or a value at any point in the film."""
    for g, ref in enumerate(refs):
        d = ref.seen.drawings.get(member_id)
        if d is None or d.screen is not None:
            continue
        is_lbl = stage._in_label_value(d, part, ref.seen.text_min)
        for t in all_samples[g]:
            if ref.seen.covered(t):
                continue
            for a in ref.seen.tl.tracks:
                if a.kind != "drawing" or a.member != member_id or stage.presence(a, t) <= VIS_FLOOR:
                    continue
                if is_lbl:
                    lbl_name, lbl_val, _ = stage._label_words(a, t, d, text_min=ref.seen.text_min)
                    if lbl_name or lbl_val:
                        return True
                else:
                    for pl in stage._part_value_placements(a, t, d, stage.place(a, t), ref.seen.text_min):
                        if pl.part == part and pl.text and pl.u > 0.0:
                            if pl.inside and stage._rendered_opacity(a, t, d, part) <= VIS_FLOOR:
                                continue
                            return True
    # Also respect a `Light(who, part, value)` with non-empty value on that part.
    for s in seens:
        for sen in s.ch.sentences:
            for c in sen.changes:
                match c:
                    case Light(who=who, part=p, value=value):
                        if str(who.member) == member_id and str(p) == part and value:
                            return True
                    case (
                        Pose()
                        | Move()
                        | Link()
                        | Exit()
                        | Type()
                        | Mark()
                        | Hold()
                        | Show()
                        | Hide()
                        | Dim()
                        | LightInDiagram()
                        | Draw()
                        | MoveInDiagram()
                        | Tint()
                        | Write()
                    ):
                        pass
                    case _ as never:
                        assert_never(never)
    return False


def wordless_part(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag each visible drawing or figure part shaped to hold words that never holds words or a value (lint only)."""
    if not seens:
        return []
    plan = seens[0].plan
    refs = _film_sentences(seens)
    if not refs:
        return []
    all_samples: list[list[float]] = [_sentence_samples(ref) for ref in refs]
    docked = _docking_targets(seens)
    out: list[SyncFinding] = []

    # 1. Stage drawings (`cast/*.txt`).
    drawings_all: dict[str, cast.Drawing] = {}
    for s in seens:
        for mid, drw in s.drawings.items():
            drawings_all.setdefault(mid, drw)

    for mid, d in drawings_all.items():
        if d.screen is not None:
            continue
        all_part_names = [p for p in d.parts if p]
        for part in all_part_names:
            if (mid, part) in docked:
                continue
            if _is_numbered_sibling(part, all_part_names):
                continue
            kind = _drawing_part_container_kind(d, part)
            if not kind:
                continue
            # Find the first sentence where this part is actually visible on screen.
            first_vis = next(
                (g for g, ref in enumerate(refs) if any(_part_visible_at(ref.seen, mid, part, t) for t in all_samples[g])),
                None,
            )
            if first_vis is None:
                continue
            if _drawing_part_ever_holds_words(seens, refs, all_samples, mid, part):
                continue
            ref = refs[first_vis]
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="wordless_part",
                who=f"{mid}.{part}",
                says=(
                    f"`{mid}.{part}` is drawn as a {kind} and becomes visible here, "
                    f"but never holds words or a value anywhere in the film (lint only)"
                ),
                fix=(
                    f"give `{mid}.{part}` a value (`> {mid}.{part} (text)`), declare a `label` for it, "
                    f"or remove the empty {kind} from `cast/{mid}.txt`"
                ),
                lint_only=True,
            ))

    # 2. Writer-drawn figures (`cast/*.svg`).
    for fid, fig in plan.figures.items():
        all_fig_parts = list(fig.parts.keys())
        place_boxes = [
            notation.box_of(fig, [pl], fig.matrix) for pl in fig.places.values()
        ]
        text_boxes = [
            notation.text_box(tn, fig.matrix[tn], notation.content(tn))[0] for tn in fig.texts
        ]
        for pid in all_fig_parts:
            if _is_numbered_sibling(pid, all_fig_parts):
                continue
            kind = _figure_part_container_kind(fig, pid)
            if not kind:
                continue
            pbox = notation.box_of(fig, list(fig.parts[pid].walk()), fig.matrix)
            # Skip slots/containers that hold a move destination (`data-place`) or have a sibling `<text>` over them.
            if any(notation.overlap(pbox, pb, slack=0.0) for pb in place_boxes):
                continue
            if any(notation.overlap(pbox, tb, slack=0.0) for tb in text_boxes):
                continue
            # Check if `pid` is ever visible in any figure beat of the film.
            fig_first_vis: int | None = None
            for g, ref in enumerate(refs):
                tl = ref.seen.tl
                if not isinstance(tl, runtime.Timeline):
                    continue
                figs = dict(tl.figures)
                trs = dict(tl.tracks_of)
                if fid not in figs or fid not in trs:
                    continue
                fig_obj = figs[fid]
                tr_obj = trs[fid]
                for t in all_samples[g]:
                    if not any(ov.kind == "figure" and ov.what == fid and ov.alpha(t) > VIS_FLOOR for ov in tl.overlays):
                        continue
                    mo = runtime.moment(fig_obj, tr_obj, t)
                    shown_map = {p: mo.shown[p] * mo.level[p] for p in fig_obj.parts}
                    if notation.visible(fig_obj, fig_obj.parts[pid], shown_map) > VIS_FLOOR:
                        fig_first_vis = g
                        break
                if fig_first_vis is not None:
                    break
            if fig_first_vis is None:
                continue
            ref = refs[fig_first_vis]
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="wordless_part",
                who=f"{fid}.{pid}",
                says=(
                    f"`{fid}.{pid}` is drawn as a {kind} in `cast/{fid}.svg` and becomes visible here, "
                    f"but holds no `<text>` element anywhere in the film (lint only)"
                ),
                fix=f"add a `<text>` element inside `{pid}` or remove the empty {kind} from `cast/{fid}.svg`",
                lint_only=True,
            ))

    return out


# Check 5: wordless_label ------------------------------------------------------------------------

def _first_label_value_in(s: Seen, member_id: str, actor_id: str) -> str:
    """Earliest non-empty label words shown on `actor_id` (or any actor of `member_id`) in `s`, or `''`."""
    d = s.drawings.get(member_id)
    if d is None or d.screen is not None or d.label is None:
        return ""
    cands = [a for a in s.tl.tracks if a.kind == "drawing" and a.id == actor_id]
    if not cands:
        cands = [a for a in s.tl.tracks if a.kind == "drawing" and a.member == member_id]
    for a in cands:
        vals = sorted(
            [(st, v) for st, _, v in a.values if v]
            + [(st, v) for st, _, p, v in a.points if v and stage._in_label_value(d, p, s.text_min)]
        )
        if vals:
            return vals[0][1]
        if a.name is not None and a.name != "":
            return a.name
    return ""


def wordless_label(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag each drawing member with a declared `label` whose label shows no words.

    Two cases are distinguished in code:
    - Whole-chapter (`lint_only=False`, refused in `make`/`redo`): the member's C line quotes words
      or declares a words-holding part (the same test `unquoted_words` uses), the member is visible
      in the chapter, and its label shows no words (no standing name, no value) in every sentence
      of that chapter in which the member is visible.
    - Lint only (`lint_only=True`): either the member's C line quotes no words and declares no
      words-holding part (e.g. a container whose drawing declared an unused label), or the label is
      empty for at least one whole sentence before receiving words later in the same chapter (a
      slot waiting for its value).

    Not a finding: a label hidden in the pose shown; a member not yet entered or already gone;
    windows and code blocks.
    """
    if not seens:
        return []
    refs = _film_sentences(seens)
    if not refs:
        return []

    by_chapter: dict[int, list[_SentRef]] = {}
    for ref in refs:
        by_chapter.setdefault(ref.chapter_n, []).append(ref)

    out: list[SyncFinding] = []
    for chapter_n, ch_refs in by_chapter.items():
        s = ch_refs[0].seen
        uncovered: list[tuple[_SentRef, list[float]]] = []
        for ref in ch_refs:
            samples = _sentence_samples(ref)
            if samples and not any(s.covered(t) for t in samples):
                uncovered.append((ref, samples))
        if not uncovered:
            continue

        seen_actors: set[str] = set()
        for a in s.tl.tracks:
            if a.kind != "drawing" or a.id in seen_actors:
                continue
            seen_actors.add(a.id)
            d = s.drawings.get(a.member)
            if d is None or d.screen is not None or d.label is None:
                continue
            lbl_part = d.label[0]

            first_empty_ref: _SentRef | None = None
            ever_has_words = False
            for ref, samples in uncovered:
                sent_has_words = False
                for t in samples:
                    if stage.presence(a, t) > VIS_FLOOR and stage._rendered_opacity(a, t, d, lbl_part) > VIS_FLOOR:
                        lw = stage._label_words(a, t, d, text_min=s.text_min)
                        if lw[0] or lw[1]:
                            sent_has_words = True
                            ever_has_words = True
                            break
                if sent_has_words:
                    continue
                if (
                    first_empty_ref is None
                    and all(stage.presence(a, t) > VIS_FLOOR for t in samples)
                    and all(stage._rendered_opacity(a, t, d, lbl_part) > VIS_FLOOR for t in samples)
                ):
                    first_empty_ref = ref

            if first_empty_ref is None:
                continue

            member = s.plan.cast.get(a.member)
            wpart = next((p for p in member.parts if story.words_part(p)), None) if member is not None else None
            has_own_words = member is not None and (bool(story.standing_name(member)) or wpart is not None)
            whole_chapter = not ever_has_words
            is_lint_only = not (whole_chapter and has_own_words)

            prev_val = ""
            for prev_s in seens:
                if prev_s.ch.n < chapter_n:
                    pv = _first_label_value_in(prev_s, a.member, a.id)
                    if pv:
                        prev_val = pv

            sample_val = prev_val or "text"
            member_parts = set(member.parts) if member is not None else set()
            valid_lbl_part = lbl_part if lbl_part and lbl_part in member_parts else ""
            example_part = valid_lbl_part or (wpart or "")

            if whole_chapter:
                says = (
                    f"`{a.id}` is visible in this chapter with its declared label showing no words in any sentence"
                    if not is_lint_only
                    else f"`{a.id}` is visible in this chapter with its declared label showing no words in any sentence (lint only)"
                )
            else:
                says = (
                    f"`{a.id}` is visible for the whole sentence with its declared label showing no words "
                    f"before a value arrives (lint only)"
                )
            if example_part:
                cmd = f"> {a.id}.{example_part} ({sample_val})"
                fix = (
                    f"write its words at its first sentence, e.g. `{cmd}`; "
                    f"a chapter does not inherit the last chapter's values "
                    f"(or quote `{a.member}`'s words in the plan's cast line)"
                )
            elif not has_own_words:
                fix = (
                    f"remove the unused label from `{a.member}`'s drawing "
                    f"(or quote `{a.member}`'s words in the plan's cast line)"
                )
            else:
                fix = (
                    f"write its words at its first sentence; "
                    f"a chapter does not inherit the last chapter's values "
                    f"(or quote `{a.member}`'s words in the plan's cast line)"
                )
            out.append(SyncFinding(
                chapter=chapter_n,
                sentence=first_empty_ref.global_idx + 1,
                seconds=first_empty_ref.film_t0,
                rule="wordless_label",
                who=a.id,
                says=says,
                fix=fix,
                lint_only=is_lint_only,
            ))

    return out


# Check 6: lost_value ----------------------------------------------------------------------------

def _part_values_in_sentence(
    s: Seen,
    a: stage.Actor,
    d: cast.Drawing,
    samples: Sequence[float],
) -> dict[str, str]:
    """Part values visibly held on drawing actor `a` by the end of `samples` (blank clears)."""
    held: dict[str, str] = {}
    for t in samples:
        if s.covered(t) or stage.presence(a, t) <= VIS_FLOOR:
            continue
        for pl in stage._part_value_placements(a, t, d, stage.place(a, t), s.text_min):
            if pl.u <= 0.0:
                continue
            if pl.inside and stage._rendered_opacity(a, t, d, pl.part) <= VIS_FLOOR:
                continue
            val = pl.text.replace("\u2009", " ")
            if val.strip():
                held[pl.part] = val
            else:
                held.pop(pl.part, None)
        if d.label is not None and stage._rendered_opacity(a, t, d, d.label[0]) > VIS_FLOOR:
            lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d, text_min=s.text_min)
            shown_lbl = (lbl_val if lbl_u > 0.0 else "") if a.name is not None else lbl_name
            for p_t, _, p_part, p_val in a.points:
                if p_val and p_t <= t + stage.EPS and stage._in_label_value(d, p_part, s.text_min):
                    val = p_val.replace("\u2009", " ")
                    if val.strip() and shown_lbl.strip():
                        held[p_part] = val
                    else:
                        held.pop(p_part, None)
    return held


def _written_parts_in_sentence(sen: story.Sentence, actor_id: str) -> list[str]:
    """Distinct part names of `actor_id` written with a non-empty value in `sen`, in order."""
    out: list[str] = []
    for c in sen.changes:
        match c:
            case Light(who=who, part=part, value=value):
                if str(who) == actor_id and value.strip():
                    part_s = str(part)
                    if part_s not in out:
                        out.append(part_s)
            case (
                Pose()
                | Move()
                | Link()
                | Exit()
                | Type()
                | Mark()
                | Hold()
                | Show()
                | Hide()
                | Dim()
                | LightInDiagram()
                | Draw()
                | MoveInDiagram()
                | Tint()
                | Write()
            ):
                pass
            case _ as never:
                assert_never(never)
    return out


def lost_value(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag each part P of drawing member M that held a value when chapter N-1 ended (in M's last
    visible sentence), is empty when chapter N first shows M, and has at least one other part of M
    written there (or before it, extending across consecutive restoring sentences in the same beat so
    members with more than two parts can be restored under `MOST_CHANGES = 2`).
    """
    if len(seens) < 2:
        return []
    refs = _film_sentences(seens)
    if not refs:
        return []

    by_chapter: dict[int, list[_SentRef]] = {}
    for ref in refs:
        by_chapter.setdefault(ref.chapter_n, []).append(ref)

    out: list[SyncFinding] = []
    is_lint_only = LOST_VALUE_LINT_ONLY
    suffix = " (lint only)" if is_lint_only else ""

    for chapter_n in sorted(by_chapter):
        if chapter_n <= 1 or (chapter_n - 1) not in by_chapter:
            continue
        prev_refs = by_chapter[chapter_n - 1]
        cur_refs = by_chapter[chapter_n]
        prev_s = prev_refs[0].seen
        cur_s = cur_refs[0].seen
        prev_samples = [_sentence_samples(r) for r in prev_refs]
        cur_samples = [_sentence_samples(r) for r in cur_refs]

        cur_actors: dict[str, stage.Actor] = {}
        for a in cur_s.tl.tracks:
            if a.kind == "drawing" and a.id not in cur_actors:
                cur_actors[a.id] = a

        seen_prev: set[str] = set()
        for a_prev in prev_s.tl.tracks:
            if a_prev.kind != "drawing" or a_prev.id in seen_prev:
                continue
            seen_prev.add(a_prev.id)
            d_prev = prev_s.drawings.get(a_prev.member)
            if d_prev is None or d_prev.screen is not None:
                continue
            a_cur = cur_actors.get(a_prev.id)
            if a_cur is None:
                continue
            d_cur = cur_s.drawings.get(a_cur.member)
            if d_cur is None or d_cur.screen is not None:
                continue

            last_idx: int | None = None
            for idx, samples in enumerate(prev_samples):
                if any(not prev_s.covered(t) and stage.presence(a_prev, t) > VIS_FLOOR for t in samples):
                    last_idx = idx
            if last_idx is None:
                continue

            held_prev = _part_values_in_sentence(prev_s, a_prev, d_prev, prev_samples[last_idx])
            if not held_prev:
                continue

            first_idx: int | None = None
            for idx, samples in enumerate(cur_samples):
                if any(not cur_s.covered(t) and stage.presence(a_cur, t) > VIS_FLOOR for t in samples):
                    first_idx = idx
                    break
            if first_idx is None:
                continue

            written_init: list[str] = []
            for j in range(first_idx + 1):
                for p in _written_parts_in_sentence(cur_s.ch.sentences[cur_refs[j].local_k], a_cur.id):
                    if p not in written_init:
                        written_init.append(p)
            if not written_init:
                continue

            # Allow restoring 3+ parts across consecutive sentences in the opening beat (`MOST_CHANGES = 2`).
            beat0 = cur_refs[first_idx].beat_key
            win_end = first_idx
            written_win = list(written_init)
            for j in range(first_idx + 1, len(cur_refs)):
                if cur_refs[j].beat_key != beat0:
                    break
                wp = _written_parts_in_sentence(cur_s.ch.sentences[cur_refs[j].local_k], a_cur.id)
                if not wp:
                    break
                win_end = j
                for p in wp:
                    if p not in written_win:
                        written_win.append(p)

            shown_cur: set[str] = set(written_win)
            for j in range(first_idx, win_end + 1):
                shown_cur.update(_part_values_in_sentence(cur_s, a_cur, d_cur, cur_samples[j]))

            first_ref = cur_refs[first_idx]
            for part, val in held_prev.items():
                if part in shown_cur:
                    continue
                other_written = [p for p in written_win if p != part]
                if not other_written:
                    continue
                if part in d_cur.parts and not any(
                    not cur_s.covered(t)
                    and stage.presence(a_cur, t) > VIS_FLOOR
                    and stage._rendered_opacity(a_cur, t, d_cur, part) > VIS_FLOOR
                    for j in range(first_idx, win_end + 1)
                    for t in cur_samples[j]
                ):
                    continue
                others_str = ", ".join(f"`{a_cur.id}.{p}`" for p in other_written)
                be = "is" if len(other_written) == 1 else "are"
                pron = "it" if len(other_written) == 1 else "them"
                says = (
                    f"`{a_cur.id}.{part}` held `{val}` when chapter {chapter_n - 1} ended and is empty "
                    f"when chapter {chapter_n} first shows `{a_cur.id}`, while {others_str} {be} written there: "
                    f"write `> {a_cur.id}.{part} ({val})` with {pron}, or write none of them.{suffix}"
                )
                out.append(SyncFinding(
                    chapter=chapter_n,
                    sentence=first_ref.global_idx + 1,
                    seconds=first_ref.film_t0,
                    rule="lost_value",
                    who=f"{a_cur.id}.{part}",
                    says=says,
                    fix="",
                    lint_only=is_lint_only,
                ))

    return out


# Stated-step checks (`STATED_IDS`; refusal vs lint-only controlled by `STATED_REFUSALS`) --------

_STATED_MIN_WORDS = 6
_UNCHANGED_LEAD = 0.12  # s before t0: < GAP - FADE (0.20) so prior Light fade ends, < FOCUS/ENTER so uncued entrances/focus shifts show

_DOING_VERB_RE = re.compile(
    r"\b(?:"
    r"add(?:s|ed|ing)?|build(?:s|ing)?|built|calculat(?:e|es|ed|ing)|check(?:s|ed|ing)?|"
    r"compar(?:e|es|ed|ing)|comput(?:e|es|ed|ing)|count(?:s|ed|ing)?|divid(?:e|es|ed|ing)|"
    r"enter(?:s|ed|ing)?|feed(?:s|ing)?|fed|find(?:s|ing)?|found|grow(?:s|ing)?|"
    r"hash(?:es|ed|ing)?|hunt(?:s|ed|ing)?|jump(?:s|ed|ing)?|keep(?:s|ing)?|kept|"
    r"land(?:s|ed|ing)?|learn(?:s|ed|ing)?|link(?:s|ed|ing)?|look(?:s|ed|ing)?|lookup|"
    r"map(?:s|ped|ping)?|match(?:es|ed|ing)?|measur(?:e|es|ed|ing)|mov(?:e|es|ed|ing)|"
    r"multipl(?:y|ies|ied|ying)|open(?:s|ed|ing)?|overwrit(?:e|es|ing)|pack(?:s|ed|ing)?|"
    r"pil(?:e|es|ed|ing)|plac(?:e|es|ed|ing)|plot(?:s|ted|ting)?|point(?:s|ed|ing)?|"
    r"promis(?:e|es|ed|ing)|pull(?:s|ed|ing)?|push(?:es|ed|ing)?|put(?:s|ting)?|"
    r"rank(?:s|ed|ing)?|read(?:s|ing)?|return(?:s|ed|ing)?|run(?:s|ning)?|"
    r"scan(?:s|ned|ning)?|scor(?:e|es|ed|ing)|search(?:es|ed|ing)?|send(?:s|ing)?|sent|"
    r"shar(?:e|es|ed|ing)|shift(?:s|ed|ing)?|show(?:s|ed|ing|n)?|sort(?:s|ed|ing)?|"
    r"split(?:s|ting)?|stor(?:e|es|ed|ing)|subtract(?:s|ed|ing)?|sum(?:s|med|ming)?|"
    r"swap(?:s|ped|ping)?|tak(?:e|es|ing)|took|tell(?:s|ing)?|turn(?:s|ed|ing)?|"
    r"walk(?:s|ed|ing)?|writ(?:e|es|ing)|wrote"
    r")\b",
    re.IGNORECASE,
)

_REST_VERB_RE = re.compile(
    r"\b(?:rest(?:s|ed|ing)?|idl(?:e|es|ed|ing)|reset(?:s|ting)?|stop(?:s|ped|ping)?|"
    r"finish(?:es|ed|ing)?|clear(?:s|ed|ing)?|wait(?:s|ed|ing)?|calm(?:s|ed|ing)?|"
    r"settl(?:e|es|ed|ing)|done)\b",
    re.IGNORECASE,
)

_EXIT_EXCUSE_RE = re.compile(
    r"\b(?:leav(?:e|es|ing)|left\s+the|exit(?:s|ed|ing)?|disappear(?:s|ed|ing)?|"
    r"vanish(?:es|ed|ing)?|clear(?:s|ed|ing)?|go(?:es)?\s+away|step(?:s|ped|ping)?\s+aside|"
    r"drop(?:s|ped|ping)?\s+out|out\s+of\s+the\s+way|mov(?:e|es|ed|ing)\s+aside|"
    r"fad(?:e|es|ed|ing)\s+out|remov(?:e|es|ed|ing)|gone)\b",
    re.IGNORECASE,
)

_SINGLE_NEGATED_ACTION_RE = re.compile(
    r"\b(?:does(?:n['’]t|\s+not)|do(?:n['’]t|\s+not)|never)\s+[A-Za-z]+\b",
    re.IGNORECASE,
)

_MULTI_CLAUSE_RE = re.compile(
    r"[,;:—–]|\b(?:and|but|or|so|yet|while|whereas|although|though|because|since|then)\b",
    re.IGNORECASE,
)

_ARITH_BINARY_OP_RE = re.compile(
    r"\b(?:times|multipl(?:y|ies|ied|ying)|plus|minus|"
    r"divid(?:e|es|ed|ing)|mod|modulo|remainder|subtract(?:s|ed|ing)?)\b",
    re.IGNORECASE,
)

_ARITH_OP_RE = re.compile(
    r"\b(?:times|multipl(?:y|ies|ied|ying)|plus|minus|"
    r"divid(?:e|es|ed|ing)|mod|modulo|remainder|subtract(?:s|ed|ing)?|"
    r"add(?:s|ed|ing)?|sum(?:s|med|ming)?|total(?:s|led|ling)?|equals?|products?|quotients?)\b",
    re.IGNORECASE,
)

_NUM_WORD_SET: frozenset[str] = (
    frozenset(_UNITS) | frozenset(_TEENS) | frozenset(_TENS) | frozenset(_SCALES)
)

_NUM_ATOM_PAT: str = (
    r"(?:\d+(?:\.\d+)?|"
    + "|".join(sorted(_NUM_WORD_SET, key=len, reverse=True))
    + r")"
)

_RATIO_TIMES_RE = re.compile(
    rf"\b{_NUM_ATOM_PAT}\s+times\s+(?:in|out\s+of)\s+{_NUM_ATOM_PAT}\b",
    re.IGNORECASE,
)

_SCREEN_ARITH_OP_RE = re.compile(
    r"[+×*÷=·]|(?:\d\s*[-−/]\s*\d)|\bmod\b|\bremainder\b",
    re.IGNORECASE,
)

_COORD_PAIR_RE = re.compile(
    r"^\s*[\(\[]\s*[+\-−]?\d+(?:\.\d+)?(?:\s*,\s*[+\-−]?\d+(?:\.\d+)?)+\s*[\)\]]\s*$"
)

_EXPLICIT_STEP_RE = re.compile(
    r"\b(?:"
    r"one\s+(?:[A-Za-z]+\s+)?at\s+a\s+time|"
    r"one\s+by\s+one|"
    r"step\s+by\s+step|"
    r"in\s+turn|"
    r"one\s+behind\s+the\s+other|"
    r"one\s+after\s+(?:the\s+other|another)|"
    r"same\s+steps?|"
    r"for\s+each\s+[A-Za-z]+"
    r")\b",
    re.IGNORECASE,
)

_EACH_NOUN_STEP_RE = re.compile(
    r"\beach\s+(?:letter|entry|entries|key|word|number|item|document|slot|bucket|one|text|dimension|arrow|vector|step|pair)\b",
    re.IGNORECASE,
)

_SEQUENCE_STEP_RE = re.compile(r"\b(?:then|first|next|steps?)\b", re.IGNORECASE)

_SEQUENCE_IDIOM_RE = re.compile(
    r"\b(?:next\s+to|at\s+first|first\s+(?:time|place|of\s+all)|(?:in\s+)?(?:a\s+)?(?:one|single)\s+step)\b",
    re.IGNORECASE,
)

_ABSENT_CLAUSE_RE = re.compile(
    r"\b(?:"
    r"absent|gone|missing|missed|misses|omitted|excluded|dropped|removed|vanished|vanishes|"
    r"disappears?|disappeared|leaves|leaving|exits?|exited|departs?|departed|"
    r"never\s+(?:shows?\s+up|appears?|arrives?|opened|touched|checked|visited|looked|used)|"
    r"not\s+(?:here|present|shown|visible|found|on\s+screen)|"
    r"no\s+longer\s+(?:here|present|shown|visible|on\s+screen)|"
    r"off[\s-]screen|without"
    r")\b",
    re.IGNORECASE,
)

_ABSENT_STOP_WORDS: frozenset[str] = frozenset({
    "the", "and", "for", "with", "from", "into", "onto", "over", "under", "that", "this",
    "these", "those", "here", "there", "where", "when", "what", "which", "while", "about",
    "plain", "small", "wide", "medium", "tall", "short", "long", "simple", "empty", "full",
    "holding", "titled", "labelled", "labeled", "drawn", "showing", "shows", "stands",
    "document", "documents", "entry", "entries", "card", "cards", "note", "notes",
    "text", "texts", "file", "files", "item", "items", "word", "words", "line", "lines",
    "box", "boxes", "row", "rows", "pair", "pairs", "group", "groups", "part", "parts",
    "member", "members", "label", "labels", "shape", "shapes", "thing", "things",
})

_GENERIC_ID_WORDS: frozenset[str] = frozenset({
    "card", "box", "doc", "item", "text", "word", "node", "part", "step", "line", "row",
    "data", "code", "note", "file", "page", "pair", "unit", "mark", "ring", "link", "edge",
    "path", "side", "base", "core", "main", "form", "view", "case", "type", "kind", "name",
    "size", "rate", "time", "band", "zone", "area", "spot", "key", "keys", "tag", "tags",
    "film", "model",
})

_LEADING_SHAPE_WORDS: frozenset[str] = frozenset({
    "plain", "small", "medium", "wide", "tall", "short", "long", "simple", "clean",
    "vertical", "horizontal", "row", "pair", "group", "set", "box", "boxes", "labelled",
    "labeled", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "2", "3", "4", "8", "single", "double", "second", "first", "document", "card",
})

_ID_TOKEN_EXPAND: dict[str, str] = {
    "fn": "function",
    "func": "function",
    "tbl": "table",
    "doc": "document",
    "idx": "index",
    "val": "value",
    "num": "number",
}

_REFERRING_DET: frozenset[str] = frozenset({"the", "this", "that", "our", "its", "each"})

_REFERRING_HEAD: frozenset[str] = frozenset({
    "document", "documents", "card", "cards", "note", "notes", "entry", "entries",
    "vector", "vectors", "arrow", "arrows", "point", "points", "box", "boxes",
    "tag", "tags", "key", "keys", "fix", "tip", "query", "score",
})

_NUMBERED_PART_RE = re.compile(r"^([A-Za-z]+?)_?(\d+)$")

_SMALL_NUM_WORDS: dict[str, int] = {
    **_UNITS,
    **_TEENS,
    "twenty": 20,
}

_SMALL_NUM_PAT = "|".join(sorted(_SMALL_NUM_WORDS, key=len, reverse=True))
_SPOKEN_PART_NUM_RE = re.compile(
    rf"\b(?P<stem>[A-Za-z]{{3,}})\s+(?P<num>\d+|{_SMALL_NUM_PAT})\b",
    re.IGNORECASE,
)


def _is_card_covered(ref: _SentRef) -> bool:
    """Whether `ref` is covered throughout by a non-figure overlay (a title/summary card)."""
    s = ref.seen
    sen = s.ch.sentences[ref.local_k]
    is_fig = bool(s.ch.figures and sen.beat < len(s.ch.figures) and s.ch.figures[sen.beat])
    return not is_fig and s.covered(ref.t0) and s.covered(ref.t1)


def _actor_visible_before(s: Seen, actor_id: str, ref: _SentRef) -> bool:
    """Whether `actor_id` was already visibly on screen before `ref`'s entrance window and remains visible at `t0`."""
    if ref.local_k == 0 or s.covered(ref.t0):
        return False
    t_before = max(0.0, ref.t0 - stage.ENTER)
    for a in s.tl.tracks:
        if (
            a.kind != "link"
            and a.id == actor_id
            and stage.presence(a, ref.t0) > VIS_FLOOR
            and stage.presence(a, t_before) > VIS_FLOOR
        ):
            return True
    return False


def _member_or_figure_visible_at(s: Seen, member_id: str, t: float) -> bool:
    """Whether `member_id` is visibly on screen as a stage actor or as a figure overlay at `t`."""
    if _member_visible_at(s, member_id, t):
        return True
    tl = s.tl
    if isinstance(tl, runtime.Timeline):
        for ov in tl.overlays:
            if ov.kind == "figure" and ov.what == member_id and ov.alpha(t) > VIS_FLOOR:
                return True
    return False


def _is_hold_dir(c: Direction) -> bool:
    """Whether `c` is a `Hold` direction."""
    match c:
        case Hold():
            return True
        case (
            Pose()
            | Light()
            | Move()
            | Link()
            | Exit()
            | Type()
            | Mark()
            | Show()
            | Hide()
            | Dim()
            | LightInDiagram()
            | Draw()
            | MoveInDiagram()
            | Tint()
            | Write()
        ):
            return False
        case _ as never:
            assert_never(never)


def _exit_who(c: Direction) -> str | None:
    """If `c` is an `Exit` direction, return `str(c.who)`; otherwise `None`."""
    match c:
        case Exit(who=who):
            return str(who)
        case (
            Pose()
            | Light()
            | Move()
            | Link()
            | Type()
            | Mark()
            | Hold()
            | Show()
            | Hide()
            | Dim()
            | LightInDiagram()
            | Draw()
            | MoveInDiagram()
            | Tint()
            | Write()
        ):
            return None
        case _ as never:
            assert_never(never)


def _resting_revert_who(c: Direction, s: Seen, ref: _SentRef) -> str | None:
    """If `c` is a value-less `Pose` reverting an already-visible actor to `member.poses[0]`, return `who.pose`."""
    match c:
        case Pose(who=who, pose=pose, value=value):
            if value:
                return None
            member = s.plan.cast.get(str(who.member))
            if member is None or not member.poses:
                return None
            if str(pose) == member.poses[0] and _actor_visible_before(s, str(who), ref):
                return f"{who}.{pose}"
            return None
        case (
            Light()
            | Move()
            | Link()
            | Exit()
            | Type()
            | Mark()
            | Hold()
            | Show()
            | Hide()
            | Dim()
            | LightInDiagram()
            | Draw()
            | MoveInDiagram()
            | Tint()
            | Write()
        ):
            return None
        case _ as never:
            assert_never(never)


def _is_resting_revert(c: Direction, s: Seen, ref: _SentRef) -> bool:
    """Whether `c` is a value-less `Pose` reverting an already-visible actor to `member.poses[0]`."""
    return _resting_revert_who(c, s, ref) is not None


def _pose_light_key(c: Direction) -> tuple[str, str, str, bool] | None:
    """For `Pose` or `Light`, return `(kind, actor_id, target_name, has_value)`; else `None`."""
    match c:
        case Pose(who=who, pose=pose, value=value):
            return ("pose", str(who), str(pose), bool(value))
        case Light(who=who, part=part, value=value):
            return ("light", str(who), str(part), bool(value))
        case (
            Move()
            | Link()
            | Exit()
            | Type()
            | Mark()
            | Hold()
            | Show()
            | Hide()
            | Dim()
            | LightInDiagram()
            | Draw()
            | MoveInDiagram()
            | Tint()
            | Write()
        ):
            return None
        case _ as never:
            assert_never(never)


def _direction_change_key(c: Direction, s: Seen, ref: _SentRef) -> tuple[object, ...] | None:
    """Canonical key for one substantive visual change, or `None` for `Hold` / resting revert."""
    if _is_resting_revert(c, s, ref):
        return None
    match c:
        case Hold():
            return None
        case Pose(who=who, pose=pose, value=value):
            return ("pose", str(who), str(pose), value)
        case Light(who=who, part=part, value=value):
            return ("light", str(who), str(part), value)
        case Move(who=who, to=to):
            return ("move", str(who), str(to))
        case Link(who=who, other=other):
            return ("link", str(who), str(other))
        case Exit(who=who):
            return ("exit", str(who))
        case Type(who=who, first=first, last=last):
            return ("type", str(who), first, last)
        case Mark(who=who, line=line):
            return ("mark", str(who), line)
        case Show(diagram=d, parts=parts):
            return ("show", str(d), parts)
        case Hide(diagram=d, parts=parts):
            return ("hide", str(d), parts)
        case Dim(diagram=d, parts=parts):
            return ("dim", str(d), parts)
        case LightInDiagram(diagram=d, parts=parts):
            return ("look", str(d), parts)
        case Draw(diagram=d, parts=parts):
            return ("draw", str(d), parts)
        case MoveInDiagram(diagram=d, part=part, to=to, peers=peers):
            return ("move_d", str(d), str(part), str(to), peers)
        case Tint(diagram=d, part=part, colour=colour):
            return ("tint", str(d), str(part), str(colour))
        case Write(diagram=d, part=part, text=text):
            return ("write", str(d), str(part), text)
        case _ as never:
            assert_never(never)


def _has_stated_content(text: str) -> bool:
    """Whether `text` states a concrete number (excluding pronoun `one`), a quoted phrase, or a doing verb."""
    if story._QUOTED.search(text) is not None:
        return True
    if _DOING_VERB_RE.search(text) is not None:
        return True
    for sn in parse_spoken_numbers(text):
        if not _is_pronoun_one(text, sn) and not _is_ordering_label(text, sn):
            return True
    return False


def bare_sentence(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences that state a number, quoted phrase, or action while making no substantive visual change.

    Catches:
    - empty directions or `Hold`-only sentences (including repeat poses dropped by `story._still`);
    - value-less `Pose` directions that only revert an already-visible actor to its resting pose (`poses[0]`);
    - value-less `Pose`/`Light` directions that repeat targets already posed/lit in the immediately preceding
      sentence of the same chapter while those actors are already visible.

    Excuses:
    - card-covered sentences;
    - sentences with no concrete number (excluding pronoun `one`), no quoted phrase, and no doing verb;
    - first-time entrances into `poses[0]` (actor not yet visible at sentence start);
    - resting/resetting narration (`rest`, `idle`, `reset`, `stop`, `clear`, `finish`, `wait`) on a revert to `poses[0]`;
    - any sentence containing a value write, move, link, type, mark, or diagram direction.
    """
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        if not _has_stated_content(ref.text):
            continue
        s = ref.seen
        sen = s.ch.sentences[ref.local_k]
        changes = sen.changes

        reason: str | None = None
        who = "stage"

        if not changes or all(_is_hold_dir(c) for c in changes):
            reason = "holds the picture still"
        else:
            revert_whos = [_resting_revert_who(c, s, ref) for c in changes]
            if all(rw is not None for rw in revert_whos):
                if _REST_VERB_RE.search(ref.text) is None:
                    first_rw = revert_whos[0]
                    assert first_rw is not None
                    who = first_rw
                    reason = f"only reverts visible `{who}` to its resting pose with no value"
            elif ref.local_k > 0:
                prev_changes = s.ch.sentences[ref.local_k - 1].changes
                prev_keys: set[tuple[str, str, str]] = set()
                for pc in prev_changes:
                    pk = _pose_light_key(pc)
                    if pk is not None:
                        prev_keys.add((pk[0], pk[1], pk[2]))
                cur_keys = [_pose_light_key(c) for c in changes]
                if (
                    prev_keys
                    and all(k is not None and not k[3] for k in cur_keys)
                    and all(
                        k is not None
                        and (k[0], k[1], k[2]) in prev_keys
                        and _actor_visible_before(s, k[1], ref)
                        for k in cur_keys
                    )
                ):
                    first_k = cur_keys[0]
                    assert first_k is not None
                    who = f"{first_k[1]}.{first_k[2]}"
                    reason = f"repeats `{who}` from the previous sentence with no value"

        if reason is not None:
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="bare_sentence",
                who=who,
                says=f'"{ref.text}" {reason} while stating an action or value (lint only)',
                fix="give this sentence a new pose, lit part, move, or value that shows what it says",
                lint_only=True,
            ))
    return out


def _example_direction(ref: _SentRef, samples: Sequence[float], val: str, cue_w: str) -> str:
    """Format a concrete example direction targeting a visible member/part (or figure text) on `ref`."""
    target, is_fig = _example_target(ref, samples)
    if is_fig:
        fid, _, tid = target.partition(" ")
        return f"> {fid}.write {tid} ({val}) @{cue_w}" if val else f"> {fid}.look {tid} @{cue_w}"
    return f"> {target} ({val}) @{cue_w}" if val else f"> {target} @{cue_w}"


def exit_only(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences whose only direction(s) are `Exit`.

    Catches any sentence with one or more directions where every direction is `Exit`.

    Excuses:
    - card-covered sentences;
    - sentences whose narration describes leaving, clearing, disappearing, or stepping aside;
    - single-clause negated-action sentences (`doesn't`/`don't`/`never` + verb, with no positive
      clause) while at least one other cast member remains visibly on screen during `[t0, t1]`.
    """
    is_refusal = "exit_only" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        sen = ref.seen.ch.sentences[ref.local_k]
        exits: list[str] = []
        for c in sen.changes:
            ew = _exit_who(c)
            if ew is None:
                exits = []
                break
            exits.append(ew)
        if not exits:
            continue
        if _EXIT_EXCUSE_RE.search(ref.text) is not None:
            continue
        samples = _sentence_samples(ref)
        if (
            _MULTI_CLAUSE_RE.search(ref.text) is None
            and _SINGLE_NEGATED_ACTION_RE.search(ref.text) is not None
        ):
            exit_set = set(exits)
            quiet_floor = ref.seen.tl.look.quiet - 1e-6
            other_lit = bool(samples) and any(
                a.kind != "link"
                and a.id not in exit_set
                and all(
                    not ref.seen.covered(t)
                    and stage.presence(a, t) > VIS_FLOOR
                    and stage.light(a, t) >= quiet_floor
                    for t in samples
                )
                for a in ref.seen.tl.tracks
            )
            if other_lit:
                continue
        who = ", ".join(exits)
        cue_w = _cue_for_span(ref.text, 0, 1)
        example = _example_direction(ref, samples, "", cue_w)
        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="exit_only",
            who=who,
            says=f'"{ref.text}" only exits `{who}` and shows nothing new for what it says{suffix}',
            fix=f"pair the exit with a direction that shows what this sentence explains (e.g. `{example}`)",
            lint_only=not is_refusal,
        ))
    return out


def _sentence_authored_non_hold(text: str) -> dict[int, bool]:
    """Map 0-based sentence index in raw chapter text to whether it authored any non-`hold` `>` line."""
    out: dict[int, bool] = {}
    sent_idx = -1
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("S "):
            sent_idx += 1
            out[sent_idx] = False
        elif line.startswith("> ") and sent_idx >= 0:
            body = re.sub(r"\s@\S+$", "", line[2:].strip()).strip()
            if body and body != "hold":
                out[sent_idx] = True
    return out


def _has_authored_non_hold(ref: _SentRef, authored_by_ch: Mapping[int, dict[int, bool]]) -> bool:
    """Whether `ref` authored at least one non-`Hold` direction (using raw chapter text when supplied)."""
    ch_map = authored_by_ch.get(ref.chapter_n)
    if ch_map is not None and ref.local_k in ch_map:
        return ch_map[ref.local_k]
    changes = ref.seen.ch.sentences[ref.local_k].changes
    return bool(changes) and not all(_is_hold_dir(c) for c in changes)


def _frame_is_unchanged(ref: _SentRef, step: int) -> bool:
    """Whether `checked._state` is identical across `ref`'s full sentence span."""
    from . import checked

    s = ref.seen
    if ref.t1 <= ref.t0 or _is_card_covered(ref):
        return False
    n = round(s.tl.seconds * stage.FPS)
    if n <= 0:
        return False
    t_start = max(0.0, ref.t0 - _UNCHANGED_LEAD)
    i0 = min(max(round(t_start * stage.FPS), 0), n - 1)
    next_begun = min((r[1] for r in s.tl.rests[ref.local_k + 1:]), default=math.inf)
    started_k = s.tl.rests[ref.local_k][2] if ref.local_k < len(s.tl.rests) else ref.t0
    cap = max(next_begun, started_k + 2.0 / stage.FPS)
    if cap < ref.t1:
        i1 = min(max(math.floor((cap - 1e-6) * stage.FPS), 0), n - 1)
    else:
        i1 = min(max(round(ref.t1 * stage.FPS), 0), n - 1)
    if i1 <= i0:
        return False
    st0 = checked._state(s, i0)
    if checked._state(s, i1) != st0:
        return False
    first_mid = ((i0 // step) + 1) * step
    mids = list(range(first_mid, i1, step))
    if not mids and i1 - i0 >= 2:
        mids = [(i0 + i1) // 2]
    return all(checked._state(s, i) == st0 for i in mids)


def unchanged_picture(
    seens: Sequence[Seen],
    *,
    chapter_texts: Mapping[int, str] | None = None,
) -> list[SyncFinding]:
    """Flag sentences after sentence 1 with authored non-`Hold` directions whose staged frame state never changes.

    Catches explicit directions that silently produce zero frame change (acting on an exited actor
    or repeating an already-active pose). General `> hold` sentences and chapter-opening sentence 1
    are reported separately under lint-only `held_picture`.
    """
    from . import checked

    is_refusal = "unchanged_picture" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"
    authored_by_ch: dict[int, dict[int, bool]] = (
        {ch_n: _sentence_authored_non_hold(txt) for ch_n, txt in chapter_texts.items()}
        if chapter_texts is not None
        else {}
    )
    out: list[SyncFinding] = []
    step = checked.STEP
    for ref in _film_sentences(seens):
        sen = ref.seen.ch.sentences[ref.local_k]
        if len(sen.words) < _STATED_MIN_WORDS or ref.local_k == 0:
            continue
        if not _has_authored_non_hold(ref, authored_by_ch):
            continue
        if not _frame_is_unchanged(ref, step):
            continue
        samples = _sentence_samples(ref)
        cue_w = _cue_for_span(ref.text, 0, 1)
        example = _example_direction(ref, samples, "", cue_w)
        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="unchanged_picture",
            who="picture",
            says=(
                f'"{ref.text}" authors a direction that leaves the picture unchanged from '
                f"{ref.film_t0:.2f} s to {ref.film_t0 + (ref.t1 - ref.t0):.2f} s{suffix}"
            ),
            fix=(
                f"replace the no-op direction with a new pose, lit part, or value on a visible member "
                f"(e.g. `{example}`), or use `> hold` if the picture should stay still"
            ),
            lint_only=not is_refusal,
        ))
    return out


def held_picture(
    seens: Sequence[Seen],
    *,
    chapter_texts: Mapping[int, str] | None = None,
) -> list[SyncFinding]:
    """Flag 6+ word sentences whose staged frame state never changes while holding or opening a chapter (lint only).

    Broad lint-only remainder of `unchanged_picture`: covers intentional `> hold` sentences and
    sentence-1 establishing shots whose frame state stays constant across the sentence.
    """
    from . import checked

    authored_by_ch: dict[int, dict[int, bool]] = (
        {ch_n: _sentence_authored_non_hold(txt) for ch_n, txt in chapter_texts.items()}
        if chapter_texts is not None
        else {}
    )
    out: list[SyncFinding] = []
    step = checked.STEP
    for ref in _film_sentences(seens):
        sen = ref.seen.ch.sentences[ref.local_k]
        if len(sen.words) < _STATED_MIN_WORDS:
            continue
        if ref.local_k > 0 and _has_authored_non_hold(ref, authored_by_ch):
            continue
        if not _frame_is_unchanged(ref, step):
            continue
        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="held_picture",
            who="picture",
            says=(
                f'"{ref.text}" holds an unchanged picture from '
                f"{ref.film_t0:.2f} s to {ref.film_t0 + (ref.t1 - ref.t0):.2f} s (lint only)"
            ),
            fix="change something visible on screen during this sentence if it introduces a new point",
            lint_only=True,
        ))
    return out


def _is_binary_sign_op(text: str, op_start: int) -> bool:
    """Whether `minus`/`plus` at `op_start` is preceded by a number/operand token (not a preposition, comma, or clause start)."""
    before = text[:op_start]
    if not before or not before[-1].isspace():
        return False
    trimmed = before.rstrip()
    if not trimmed:
        return False
    if trimmed[-1] == ")" or trimmed[-1].isdigit():
        return True
    m = re.search(r"([A-Za-z]+(?:-[A-Za-z]+)?)$", trimmed)
    if m is None:
        return False
    last_w = str(m.group(1)).casefold()
    parts = last_w.split("-")
    if all(p in _NUM_WORD_SET for p in parts):
        return True
    if last_w in _UNIT_WORDS:
        head = trimmed[:m.start()].rstrip()
        if head and head[-1].isdigit():
            return True
        hm = re.search(r"([A-Za-z]+(?:-[A-Za-z]+)?)$", head)
        if hm is not None and all(p in _NUM_WORD_SET for p in str(hm.group(1)).casefold().split("-")):
            return True
    return False


def _has_arith_op(text: str, *, binary_only: bool) -> bool:
    """Whether `text` contains an arithmetic operator word (excluding unary `minus`/`plus` and `<N> times in|out of <M>`)."""
    ratio_spans = [(m.start(), m.end()) for m in _RATIO_TIMES_RE.finditer(text)]
    pat = _ARITH_BINARY_OP_RE if binary_only else _ARITH_OP_RE
    for m in pat.finditer(text):
        word = str(m.group(0)).casefold()
        if word == "times" and any(rs <= m.start() and m.end() <= re_ for rs, re_ in ratio_spans):
            continue
        if word in ("minus", "plus") and not _is_binary_sign_op(text, m.start()):
            continue
        return True
    return False


def _arith_example_expr(text: str, nums: Sequence[SpokenNumber]) -> str:
    """Build a short (<= `story.MOST_VALUE`) example calculation value for refusal messages."""
    low = text.casefold()
    d0 = _figure_as_digits(nums[0])
    d1 = _figure_as_digits(nums[1]) if len(nums) >= 2 else ""
    op = "+"
    if "mod" in low or "remainder" in low:
        op = "mod"
    elif "divid" in low or "quotient" in low:
        op = "÷"
    elif "times" in low or "multipl" in low or "product" in low:
        op = "×"
    elif "minus" in low or "subtract" in low:
        op = "-"
    cand = f"{d0} {op} {d1}" if d1 else d0
    return cand if len(cand) <= story.MOST_VALUE else d0


def unshown_arithmetic(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences stating an arithmetic calculation whose operands or working are missing on screen.

    Catches sentences containing an arithmetic operation word (requiring binary `minus`/`plus`
    preceded by a number/operand, and excluding `<N> times (in|out of) <M>`) and at least two
    concrete spoken numbers when either:
    - at least one distinct spoken number is not visibly shown on screen during the sentence; or
    - the sentence uses an explicit binary operator, all spoken numbers come from at most two
      distinct operand values, no visible text carries an arithmetic operator symbol, and no value
      written by this sentence's directions shows a computed number distinct from those operands.
    """
    if not seens:
        return []
    is_refusal = "unshown_arithmetic" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        if not _has_arith_op(ref.text, binary_only=False):
            continue
        sen = ref.seen.ch.sentences[ref.local_k]
        hard_spans, odds_spans = _non_refusal_spans(ref.text, sen.introduces)
        ratio_spans = [(m.start(), m.end()) for m in _RATIO_TIMES_RE.finditer(ref.text)]
        arith_nums: list[SpokenNumber] = []
        for sn in parse_spoken_numbers(ref.text):
            if any(rs <= sn.start and sn.end <= re_ for rs, re_ in ratio_spans):
                continue
            if _is_pronoun_one(ref.text, sn) or _is_ordering_label(ref.text, sn):
                continue
            if _is_set_aside(ref.text, sn, hard_spans, odds_spans):
                continue
            if not (sn.is_decimal or sn.has_sign or bool(sn.unit) or bool(sn.dotted) or sn.is_scaled):
                if _counts_following_noun(ref.text, sn):
                    continue
            arith_nums.append(sn)
        if len(arith_nums) < 2:
            continue

        samples = _sentence_samples(ref)
        vis_texts: list[str] = []
        txt_quants: dict[str, list[Quantity]] = {}
        screen_quants: list[Quantity] = []
        for t in samples:
            for txt, _ in _visible_text_entries_at(ref.seen, t):
                quants = txt_quants.get(txt)
                if quants is None:
                    quants = extract_screen_quantities(txt)
                    txt_quants[txt] = quants
                    vis_texts.append(txt)
                    screen_quants.extend(quants)

        missing: list[SpokenNumber] = []
        seen_missing: set[Decimal] = set()
        for sn in arith_nums:
            if sn.value in seen_missing:
                continue
            status = _match_spoken_to_screen(
                sn, vis_texts, screen_quants, is_approx=_is_approx_intro(ref.text, sn)
            )
            if status != "match":
                seen_missing.add(sn.value)
                missing.append(sn)

        if missing:
            miss_s = ", ".join(sn.raw for sn in missing)
            miss_digits = ", ".join(_figure_as_digits(sn) for sn in missing)
            ex_val = _arith_example_expr(ref.text, arith_nums)
            cue_w = _cue_for_span(ref.text, missing[0].start, missing[0].end)
            example = _example_direction(ref, samples, ex_val, cue_w)
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="unshown_arithmetic",
                who=miss_s,
                says=(
                    f'"{ref.text}" states arithmetic whose number(s) ({miss_s}) are not shown '
                    f"on screen during this sentence{suffix}"
                ),
                fix=(
                    f"write the calculation or missing number(s) ({miss_digits}) on a visible member or part "
                    f"(e.g. `{example}`), or drop the unshown numbers from the narration"
                ),
                lint_only=not is_refusal,
            ))
            continue

        if _has_arith_op(ref.text, binary_only=True):
            spoken_vals = {sn.value for sn in arith_nums}
            has_op = any(_SCREEN_ARITH_OP_RE.search(txt) is not None for txt in vis_texts)
            written_vals: set[Decimal] = set()
            for c in sen.changes:
                for dtxt in _direction_texts(c):
                    if _COORD_PAIR_RE.match(dtxt) is None:
                        for sq in extract_screen_quantities(dtxt):
                            written_vals.add(sq.value)
            has_result_val = bool(written_vals - spoken_vals)
            if len(spoken_vals) <= 2 and not has_op and not has_result_val:
                ops_s = ", ".join(dict.fromkeys(sn.raw for sn in arith_nums))
                ex_val = _arith_example_expr(ref.text, arith_nums)
                cue_w = _cue_for_span(ref.text, arith_nums[0].start, arith_nums[0].end)
                example = _example_direction(ref, samples, ex_val, cue_w)
                out.append(SyncFinding(
                    chapter=ref.chapter_n,
                    sentence=ref.global_idx + 1,
                    seconds=ref.film_t0,
                    rule="unshown_arithmetic",
                    who=ops_s,
                    says=(
                        f'"{ref.text}" states a calculation over ({ops_s}) but only bare operands appear '
                        f"on screen with no operator or result{suffix}"
                    ),
                    fix=(
                        f"write the operation or its computed result on a visible member or part "
                        f"(e.g. `{example}`), or drop the calculation from the narration"
                    ),
                    lint_only=not is_refusal,
                ))
    return out


def _leading_role_phrase(stands_for: str) -> tuple[str, ...]:
    """Extract a short leading noun phrase (2-4 words) before the first clause break in `stands_for`."""
    head = re.split(r"[,;:.—–(]", stands_for, maxsplit=1)[0].strip()
    ws = list(_words_of(head))
    while ws and ws[0] in ("a", "an", "the"):
        ws.pop(0)
    if not (2 <= len(ws) <= 4):
        return ()
    if ws[0] in _LEADING_SHAPE_WORDS:
        return ()
    return tuple(ws)


def _member_numbered_stems(plan: story.Plan, drawings: dict[str, cast.Drawing], mid: str) -> set[str]:
    """Distinct alphabetical stems of numbered parts (e.g. `slot` from `slot_4`) owned by `mid`."""
    stems: set[str] = set()
    parts: set[str] = set()
    member = plan.cast.get(mid)
    if member is not None:
        parts.update(member.parts)
    d = drawings.get(mid)
    if d is not None:
        parts.update(d.parts)
    for p in parts:
        m = _NUMBERED_PART_RE.match(p)
        if m is not None and len(m.group(1)) >= 3:
            stems.add(str(m.group(1)).casefold())
    return stems


def _absent_exempt_span(text: str, start: int, end: int) -> bool:
    """Whether `[start, end)` lies in a clause containing an absence/negation phrase."""
    for cs, ce in _clause_spans(text):
        if cs <= start and end <= ce:
            return _ABSENT_CLAUSE_RE.search(text[cs:ce]) is not None
    return False


def absent_member(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences that refer to an off-screen cast member by short standing name, cast id, or role phrase.

    Complements `named_offscreen` (which checks full quoted standing names) by catching:
    - distinctive single-word tokens (length >= 4, unique to one member) from a multi-word standing name
      when used in a referring noun phrase (`the tube document`, `the recipe`) or when non-common;
    - unique multi-word role phrases from an unquoted member's `C` line (`the slow way`, `hash function`,
      `hash table`) or expanded cast id (`hash_fn` -> `hash function`), excluding indefinite `a`/`an` definitions;
    - unique single-word cast ids (`the query`, `the table`, `the list`, `the plane`) and unique
      numbered-part stems (`the bucket`, `the slot`) used with a definite referring determiner.

    Excuses:
    - chapter 1 sentence 1 (opening foreshadowing before a member has entered);
    - any `(sentence, member)` already reported by `named_offscreen`;
    - card-covered sentences and absence/negation clauses (`without`, `gone`, `never opened`);
    - members visibly on screen (stage actor or figure overlay) or whose standing name or bare
      matched noun (without its leading determiner in Pass C) appears visibly in on-screen text.
    """
    if not seens:
        return []
    plan = seens[0].plan
    if not plan.cast:
        return []

    is_refusal = "absent_member" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"

    already_named: set[tuple[int, str]] = {
        (f.sentence, f.who) for f in named_offscreen(seens)
    }

    # Gather all standing-name words and cast-id words per member for uniqueness filtering.
    standing_by_mid: dict[str, tuple[str, tuple[str, ...]]] = {}
    all_member_tokens: dict[str, set[str]] = {}
    for mid, member in plan.cast.items():
        st = story.standing_name(member)
        st_words = _words_of(st) if st else ()
        standing_by_mid[mid] = (st, st_words)
        toks_set = set(st_words) | set(_words_of(mid.replace("_", " ")))
        all_member_tokens[mid] = toks_set

    # 1. Distinctive short standing-name tokens (from multi-word standing names).
    # Maps token -> mid only when unique across all members.
    short_token_owners: dict[str, set[str]] = {}
    for mid, (_, st_words) in standing_by_mid.items():
        if len(st_words) < 2:
            continue
        for w in st_words:
            if len(w) < 4 or w in _ABSENT_STOP_WORDS or w.isdigit():
                continue
            if any(w in other_toks for other_mid, other_toks in all_member_tokens.items() if other_mid != mid):
                continue
            short_token_owners.setdefault(w, set()).add(mid)
    unique_short_tokens: dict[str, str] = {
        w: next(iter(mids)) for w, mids in short_token_owners.items() if len(mids) == 1
    }

    # 2. Multi-word phrases for unquoted members (leading C-line phrase + expanded cast id).
    phrase_owners: dict[tuple[str, ...], set[str]] = {}
    for mid, member in plan.cast.items():
        st, _ = standing_by_mid[mid]
        if st:
            continue
        lead = _leading_role_phrase(member.stands_for)
        if lead:
            phrase_owners.setdefault(lead, set()).add(mid)
        id_parts = [p.casefold() for p in mid.split("_") if p]
        expanded = tuple(_ID_TOKEN_EXPAND.get(p, p) for p in id_parts)
        if len(expanded) >= 2:
            phrase_owners.setdefault(expanded, set()).add(mid)
        if len(id_parts) >= 2:
            phrase_owners.setdefault(tuple(id_parts), set()).add(mid)
    unique_phrases: list[tuple[tuple[str, ...], str]] = sorted(
        [(ph, next(iter(mids))) for ph, mids in phrase_owners.items() if len(mids) == 1],
        key=lambda item: (-len(item[0]), item[1]),
    )

    # 3. Single-word cast ids and unique numbered-part stems (definite determiner required).
    def_word_owners: dict[str, set[str]] = {}
    drawings = seens[0].drawings
    for mid in plan.cast:
        st, _ = standing_by_mid[mid]
        if "_" not in mid and len(mid) >= 4:
            low_id = mid.casefold()
            if low_id not in _GENERIC_ID_WORDS and low_id not in _ABSENT_STOP_WORDS:
                def_word_owners.setdefault(low_id, set()).add(mid)
        if not st:
            for stem in _member_numbered_stems(plan, drawings, mid):
                if stem not in _GENERIC_ID_WORDS and stem not in _ABSENT_STOP_WORDS:
                    def_word_owners.setdefault(stem, set()).add(mid)
    unique_def_words: dict[str, str] = {
        w: next(iter(mids)) for w, mids in def_word_owners.items() if len(mids) == 1
    }

    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if ref.chapter_n == 1 and ref.local_k == 0:
            continue
        if _is_card_covered(ref):
            continue
        toks = _name_tokens(ref.text)
        if not toks:
            continue

        # Collect candidate mid -> (matched_label, check_label, char_start, char_end) hits.
        hits: dict[str, tuple[str, str, int, int]] = {}
        claimed: list[bool] = [False] * len(toks)

        # Pass A: unique multi-word role / cast-id phrases for unquoted members.
        for phrase, mid in unique_phrases:
            m_len = len(phrase)
            if m_len > len(toks):
                continue
            for i in range(len(toks) - m_len + 1):
                if any(claimed[i:i + m_len]):
                    continue
                if all(toks[i + k].low == phrase[k] for k in range(m_len - 1)):
                    last_tok = toks[i + m_len - 1]
                    if last_tok.low == phrase[-1] or _is_plural_of(last_tok.low, phrase[-1]):
                        prev_adj = i > 0 and ref.text[toks[i - 1].end:toks[i].start].strip() == ""
                        prev_low = toks[i - 1].low if prev_adj else ""
                        if prev_low in ("a", "an"):
                            continue
                        for k in range(m_len):
                            claimed[i + k] = True
                        if mid not in hits:
                            ph_text = " ".join(phrase)
                            hits[mid] = (ph_text, ph_text, toks[i].start, last_tok.end)

        # Pass B: unique short standing-name tokens (with referring NP guard for common words).
        for i, tok in enumerate(toks):
            if claimed[i]:
                continue
            mid = unique_short_tokens.get(tok.low)
            if mid is None or mid in hits:
                continue
            prev_adj = i > 0 and ref.text[toks[i - 1].end:tok.start].strip() == ""
            prev2_adj = i > 1 and re.search(r"[,;:.!?—–()]", ref.text[toks[i - 2].end:tok.start]) is None
            next_adj = i + 1 < len(toks) and ref.text[tok.end:toks[i + 1].start].strip() == ""
            prev_low = toks[i - 1].low if prev_adj else ""
            prev2_low = toks[i - 2].low if prev2_adj else ""
            next_low = toks[i + 1].low if next_adj else ""
            is_referring = (
                tok.possessive
                or prev_low in _REFERRING_DET
                or prev2_low in _REFERRING_DET
                or prev_low == "for"
                or next_low in _REFERRING_HEAD
                or tok.low not in _COMMON_ONE_WORD_NAMES
            )
            if is_referring:
                claimed[i] = True
                hits[mid] = (tok.raw, tok.raw, tok.start, tok.end)

        # Pass C: unique single-word cast id or numbered-part stem with definite determiner.
        # Match bare noun (`tok.raw`, without determiner) against visible on-screen text.
        for i, tok in enumerate(toks):
            if claimed[i] or tok.possessive:
                continue
            mid = unique_def_words.get(tok.low)
            if mid is None or mid in hits:
                continue
            prev_adj = i > 0 and ref.text[toks[i - 1].end:tok.start].strip() == ""
            prev_low = toks[i - 1].low if prev_adj else ""
            if prev_low in _REFERRING_DET:
                claimed[i] = True
                hits[mid] = (f"{toks[i - 1].raw} {tok.raw}", tok.raw, toks[i - 1].start, tok.end)

        if not hits:
            continue

        samples = _sentence_samples(ref)
        vis_texts: list[str] | None = None
        sent_num = ref.global_idx + 1

        for mid, (matched_label, check_label, c_start, c_end) in hits.items():
            if (sent_num, mid) in already_named:
                continue
            if _absent_exempt_span(ref.text, c_start, c_end):
                continue
            if any(_member_or_figure_visible_at(ref.seen, mid, t) for t in samples):
                continue
            if vis_texts is None:
                vis_texts = [
                    txt for t in samples for txt in _visible_texts_at(ref.seen, t)
                ]
            st, _ = standing_by_mid[mid]
            if st and any(_says_name(st, txt) for txt in vis_texts):
                continue
            if any(_says_name(check_label, txt) for txt in vis_texts):
                continue
            member_obj = plan.cast.get(mid)
            cue_w = _cue_for_span(ref.text, c_start, c_end)
            if _member_exited_before(ref.seen, mid, ref.t0):
                bring_back = (
                    f"pose `> {mid}.{member_obj.poses[0]} @{cue_w}`"
                    if member_obj is not None and member_obj.poses
                    else f"bring `{mid}` back on screen"
                )
                keep_repair = (
                    f"keep `{mid}` on screen (remove or move `> {mid}.exit` after this sentence, or {bring_back})"
                )
            elif member_obj is not None and member_obj.poses:
                keep_repair = f"bring `{mid}` onto the stage (e.g. `> {mid}.{member_obj.poses[0]} @{cue_w}`)"
            else:
                keep_repair = f"bring `{mid}` onto the stage"
            target, is_fig = _example_target(ref, samples)
            label_val = st if (st and (is_fig or len(st) <= story.MOST_VALUE)) else check_label
            if is_fig:
                fid, _, tid = target.partition(" ")
                write_ex = f"> {fid}.write {tid} ({label_val}) @{cue_w}"
            else:
                write_ex = f"> {target} ({label_val}) @{cue_w}"
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=sent_num,
                seconds=ref.film_t0,
                rule="absent_member",
                who=mid,
                says=(
                    f'"{ref.text}" refers to `{mid}` ("{matched_label}") while neither `{mid}` '
                    f"nor its words appear on screen during this sentence{suffix}"
                ),
                fix=(
                    f'{keep_repair}, write "{label_val}" on a visible part (e.g. `{write_ex}`), '
                    f"or refer only to what is on screen"
                ),
                lint_only=not is_refusal,
            ))
    return out


def _distinct_substantive_changes(sen: story.Sentence, s: Seen, ref: _SentRef) -> int:
    """Count distinct substantive directions on `sen` (excluding `Hold` and bare reverts to `poses[0]`)."""
    distinct_changes: set[tuple[object, ...]] = set()
    for c in sen.changes:
        ck = _direction_change_key(c, s, ref)
        if ck is not None:
            distinct_changes.add(ck)
    return len(distinct_changes)


def step_without_motion(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences using an explicit one-at-a-time sequential-iteration phrase with fewer than two distinct visual changes.

    Catches only explicit sequential-iteration phrases (`one [word] at a time`, `one by one`,
    `step by step`, `in turn`, `one behind the other`, `one after another`/`the other`,
    `same steps`, `for each <x>`). Broader `each <noun>` and loose sequence words (`then`, `first`,
    `next`, `step`) are reported separately under lint-only `loose_step_word`.
    """
    is_refusal = "step_without_motion" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        s = ref.seen
        sen = s.ch.sentences[ref.local_k]

        it_m = _EXPLICIT_STEP_RE.search(ref.text)
        if it_m is None:
            continue
        n_changes = _distinct_substantive_changes(sen, s, ref)
        if n_changes >= 2:
            continue

        cue_phrase = str(it_m.group(0))
        samples = _sentence_samples(ref)
        cue_w = _cue_for_span(ref.text, it_m.start(), it_m.end())
        example = _example_direction(ref, samples, "", cue_w)
        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="step_without_motion",
            who=cue_phrase,
            says=(
                f'"{ref.text}" narrates a multi-step sequence ("{cue_phrase}") with only '
                f"{n_changes} visual change(s){suffix}"
            ),
            fix=(
                f"show at least two distinct steps with two timed directions (e.g. add `{example}`), "
                f"or narrow the sentence to one step"
            ),
            lint_only=not is_refusal,
        ))
    return out


def loose_step_word(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences with static `each <noun>` or loose sequence words (`then`, `first`, `next`, `step`)
    and fewer than two distinct visual changes (lint only).

    Broad lint-only remainder of `step_without_motion`: skips any sentence already matched by
    `_EXPLICIT_STEP_RE` and excuses short (`< 6` word) sequence-word sentences and non-sequential
    idioms (`next to`, `at first`, `first time`, `one step`, etc.).
    """
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        if _EXPLICIT_STEP_RE.search(ref.text) is not None:
            continue
        s = ref.seen
        sen = s.ch.sentences[ref.local_k]

        cue_phrase: str | None = None
        each_m = _EACH_NOUN_STEP_RE.search(ref.text)
        if each_m is not None:
            cue_phrase = str(each_m.group(0))
        elif len(sen.words) >= _STATED_MIN_WORDS:
            scrubbed = _SEQUENCE_IDIOM_RE.sub(" ", ref.text)
            seq_m = _SEQUENCE_STEP_RE.search(scrubbed)
            if seq_m is not None:
                cue_phrase = str(seq_m.group(0))
        if cue_phrase is None:
            continue

        n_changes = _distinct_substantive_changes(sen, s, ref)
        if n_changes >= 2:
            continue

        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="loose_step_word",
            who=cue_phrase,
            says=(
                f'"{ref.text}" uses a sequence/iteration phrase ("{cue_phrase}") with only '
                f"{n_changes} visual change(s) (lint only)"
            ),
            fix="show at least two distinct steps (two timed directions) or narrow the sentence to one step",
            lint_only=True,
        ))
    return out


def _targeted_parts(changes: Sequence[Direction]) -> set[tuple[str, str]]:
    """Every `(owner_id, part_name)` explicitly targeted by a direction in `changes`."""
    out: set[tuple[str, str]] = set()
    for c in changes:
        match c:
            case Light(who=who, part=part):
                out.add((str(who.member), str(part)))
            case Move(to=to):
                match to:
                    case Target(host=host, part=part):
                        if part is not None:
                            out.add((str(host.member), str(part)))
                    case Home():
                        pass
                    case _ as never:
                        assert_never(never)
            case Show(diagram=d, parts=parts) | Hide(diagram=d, parts=parts) | Dim(diagram=d, parts=parts) | LightInDiagram(diagram=d, parts=parts) | Draw(diagram=d, parts=parts):
                for p in parts:
                    out.add((str(d), str(p)))
            case MoveInDiagram(diagram=d, part=part, to=to, peers=peers):
                for p, dest in ((part, to), *peers):
                    out.add((str(d), str(p)))
                    match dest:
                        case Home():
                            pass
                        case str():
                            out.add((str(d), str(dest)))
                        case _ as never:
                            assert_never(never)
            case Tint(diagram=d, part=part) | Write(diagram=d, part=part):
                out.add((str(d), str(part)))
            case Pose() | Link() | Exit() | Type() | Mark() | Hold():
                pass
            case _ as never:
                assert_never(never)
    return out


def _is_accent_or_lift(sh: cast.Shift) -> bool:
    """Whether a drawing pose shift gives a part a non-dimming accent colour or lift/scale transform."""
    if sh.opacity < 0.99:
        return False
    return (
        sh.fill == "accent"
        or abs(sh.x) > 1e-6
        or abs(sh.y) > 1e-6
        or abs(sh.scale - 1.0) > 1e-6
    )


def _targeted_parts_for_sentence(
    changes: Sequence[Direction],
    drawings: Mapping[str, cast.Drawing],
) -> set[tuple[str, str]]:
    """Every `(owner_id, part_name)` targeted by `changes`, including:
    - direct part targets (`Light`, `Move -> owner.part`, diagram part directions);
    - ancestor parts containing a targeted child part via `drawings[owner].nesting`;
    - numbered parts uniquely accented or lifted by a `Pose(owner, pose)` in `drawings[owner]`.
    """
    out = _targeted_parts(changes)

    # (a) Walk nesting upward so targeting a child part counts as targeting its containing part.
    ancestors: set[tuple[str, str]] = set()
    for owner, part in out:
        d = drawings.get(owner)
        if d is None:
            continue
        cur = d.nesting.get(part, "")
        visited: set[str] = {part}
        while cur and cur not in visited:
            visited.add(cur)
            ancestors.add((owner, cur))
            cur = d.nesting.get(cur, "")
    out.update(ancestors)

    # (b) Poses whose drawing definition uniquely accents/lifts a numbered part.
    for c in changes:
        match c:
            case Pose(who=who, pose=pose):
                owner = str(who.member)
                d = drawings.get(owner)
                if d is None:
                    continue
                pose_shifts = d.poses.get(str(pose), {})
                if not pose_shifts:
                    continue
                by_stem: dict[str, list[str]] = {}
                for p in d.parts:
                    m = _NUMBERED_PART_RE.match(p)
                    if m is not None and len(m.group(1)) >= 3:
                        by_stem.setdefault(str(m.group(1)).casefold(), []).append(p)
                default_shift = cast.Shift()
                for parts_in_stem in by_stem.values():
                    for p in parts_in_stem:
                        sh = pose_shifts.get(p, default_shift)
                        if not _is_accent_or_lift(sh):
                            continue
                        siblings = [other for other in parts_in_stem if other != p]
                        if not any(pose_shifts.get(other, default_shift) == sh for other in siblings):
                            out.add((owner, p))
            case (
                Light()
                | Move()
                | Link()
                | Exit()
                | Type()
                | Mark()
                | Hold()
                | Show()
                | Hide()
                | Dim()
                | LightInDiagram()
                | Draw()
                | MoveInDiagram()
                | Tint()
                | Write()
            ):
                pass
            case _ as never:
                assert_never(never)

    return out


def _is_excused_part_mention(text: str, start: int, end: int) -> bool:
    """Whether a spoken `<stem> <N>` mention is directly negated or explicitly skipped."""
    before = text[max(0, start - 32):start]
    after = text[end:min(len(text), end + 40)]
    if re.search(
        r"\b(?:not\s+(?:in|at)|instead\s+of|rather\s+than|other\s+than|"
        r"skip(?:s|ped|ping)?|never\s+(?:open(?:s|ed|ing)?|touch(?:es|ed|ing)?|check(?:s|ed|ing)?|visit(?:s|ed|ing)?))\s+$",
        before,
        re.IGNORECASE,
    ) is not None:
        return True
    if re.match(
        r"^\s+(?:is|are|stays?|remains?)?\s*(?:never\s+(?:opened|touched|checked|visited)|untouched|skipped|closed|ignored)\b",
        after,
        re.IGNORECASE,
    ) is not None:
        return True
    return False


def unlit_numbered_part(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences naming a declared numbered part (`slot 6`, `bucket two`) without targeting it.

    Matches `<stem> <N>` (digits or number words `zero`..`twenty`) against numbered parts
    (`<stem>_<N>` or `<stem><N>`) declared on any cast member, drawing, or figure in the film, and
    reports when no direction on that sentence lights, moves to, acts on, targets a nested child
    of, or sets a pose uniquely accenting/lifting that part.
    """
    if not seens:
        return []
    is_refusal = "unlit_numbered_part" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"
    plan = seens[0].plan
    declared: dict[tuple[str, int], set[tuple[str, str]]] = {}

    def _register(owner: str, part: str) -> None:
        m = _NUMBERED_PART_RE.match(part)
        if m is not None and len(m.group(1)) >= 3:
            declared.setdefault((str(m.group(1)).casefold(), int(m.group(2))), set()).add((owner, part))

    for mid, member in plan.cast.items():
        for p in member.parts:
            _register(mid, p)
    for s in seens:
        for mid, d in s.drawings.items():
            for p in d.parts:
                _register(mid, p)
    for fid, fig in plan.figures.items():
        for p in fig.parts:
            _register(fid, p)

    if not declared:
        return []

    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        sen = ref.seen.ch.sentences[ref.local_k]
        targets = _targeted_parts_for_sentence(sen.changes, ref.seen.drawings)
        reported: set[tuple[str, int]] = set()
        for m in _SPOKEN_PART_NUM_RE.finditer(ref.text):
            stem_low = str(m.group("stem")).casefold()
            raw_num = str(m.group("num")).casefold()
            n_val = int(raw_num) if raw_num.isdigit() else _SMALL_NUM_WORDS.get(raw_num, -1)
            if n_val < 0:
                continue
            key = (stem_low, n_val)
            if key in reported:
                continue
            owners = declared.get(key)
            if owners is None or not owners:
                continue
            if _is_excused_part_mention(ref.text, m.start(), m.end()):
                continue
            if owners & targets:
                continue
            reported.add(key)
            first_owner, first_part = sorted(owners)[0]
            who = f"{first_owner}.{first_part}"
            cue_w = _cue_for_span(ref.text, m.start(), m.end())
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="unlit_numbered_part",
                who=who,
                says=(
                    f'"{ref.text}" names "{m.group(0)}" (`{who}`) but no direction on this '
                    f"sentence targets `{who}`{suffix}"
                ),
                fix=f"light or move to `{who}` on this sentence (e.g. `> {who} @{cue_w}`)",
                lint_only=not is_refusal,
            ))
    return out


_LETTER_UNIT: str = r"""(?:['"‘“][A-Za-z]['"’”]|[A-Za-z])"""
_LETTER_BOUND_L: str = r"""(?<![A-Za-z0-9_'’\-])(?<![A-Za-z]\.)"""
_LETTER_BOUND_R: str = r"""(?![A-Za-z0-9_'’\-])(?!\.[A-Za-z])"""
_LETTER_SINGLE: str = rf"{_LETTER_BOUND_L}{_LETTER_UNIT}{_LETTER_BOUND_R}"
_LETTER_SEP: str = r"(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)"
_LETTER_INTRO_RE: re.Pattern[str] = re.compile(
    rf"\b(?:letters?|spelled|spell)\b(?:\s*:\s*|\s+){_LETTER_SINGLE}(?:{_LETTER_SEP}{_LETTER_SINGLE})*",
    re.IGNORECASE,
)
_LETTER_LIST_RE: re.Pattern[str] = re.compile(
    rf"{_LETTER_SINGLE}(?:{_LETTER_SEP}{_LETTER_SINGLE})+"
)
_LETTER_TOK_RE: re.Pattern[str] = re.compile(_LETTER_SINGLE)
_INTRO_HEAD_RE: re.Pattern[str] = re.compile(r"[A-Za-z]+")
_NEXT_WORD_RE: re.Pattern[str] = re.compile(r"\s+[A-Za-z]+")
_A_NON_ARTICLE_NEXT: frozenset[str] = frozenset({
    "is",
    "was",
    "are",
    "were",
    "be",
    "becomes",
    "equals",
    "gives",
    "makes",
    "counts",
    "maps",
    "means",
    "represents",
    "denotes",
    "sits",
    "stands",
    "goes",
    "comes",
    "turns",
    "adds",
    "gets",
    "has",
    "takes",
    "starts",
    "ends",
    "plus",
    "minus",
    "times",
    "divided",
    "over",
    "squared",
    "cubed",
    "and",
    "or",
    "to",
    "so",
    "then",
    "which",
    "that",
    "while",
    "when",
    "where",
    "if",
    "as",
    "than",
    "in",
    "on",
    "at",
    "for",
    "from",
    "by",
    "with",
    "into",
    "onto",
    "after",
    "before",
    "until",
    "without",
})
_SPOKEN_NUM_WORD: str = (
    r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
    r"hundred|thousand|million|half|quarter)\b"
)
_VAR_LET_A_RE: re.Pattern[str] = re.compile(r"\b[Ll]et\s+a\s+be\b")
_VAR_A_EQUALS_RE: re.Pattern[str] = re.compile(rf"(?:^A|{_LETTER_BOUND_L}a)\s+equals\b")
_VAR_A_IS_NUM_RE: re.Pattern[str] = re.compile(
    rf"(?:^A|{_LETTER_BOUND_L}a)\s+is\s+(?:(?:minus|negative)\s+)?(?:-?\d+(?:\.\d+)?|{_SPOKEN_NUM_WORD})"
)
_VAR_OP_A_RE: re.Pattern[str] = re.compile(rf"\b(?:[Tt]imes|[Pp]lus)\s+a{_LETTER_BOUND_R}")
_VAR_OF_A_RE: re.Pattern[str] = re.compile(r"\b[Oo]f\s+a\s*[.!?]+\s*$")


def _is_article_or_pronoun_tail(
    text: str,
    end_pos: int,
    letter: str,
    quoted: bool,
) -> bool:
    """Whether an unquoted trailing `a` or `I` is acting as an English article or pronoun."""
    if quoted:
        return False
    nm = _NEXT_WORD_RE.match(text, end_pos)
    if nm is None:
        return False
    nxt = nm.group(0).strip().casefold()
    if letter == "a" or letter == "I":
        return nxt not in _A_NON_ARTICLE_NEXT
    return False


def _extract_letter_tokens(seq_text: str, seq_offset: int) -> list[tuple[str, bool, int]]:
    """Extract `(letter, quoted, abs_end)` for each single-letter token in `seq_text`."""
    tokens: list[tuple[str, bool, int]] = []
    for tm in _LETTER_TOK_RE.finditer(seq_text):
        raw_tok = tm.group(0)
        quoted = len(raw_tok) == 3
        ch = raw_tok[1] if quoted else raw_tok
        tokens.append((ch, quoted, seq_offset + tm.end()))
    return tokens


def _speaks_bare_a(text: str) -> bool:
    """Whether `text` uses bare lowercase `a` as a spoken letter or variable."""
    # (b) right after `letter`/`letters`/`spelled`/`spell`, whatever follows
    for m in _LETTER_INTRO_RE.finditer(text):
        raw_m = m.group(0)
        head_m = _INTRO_HEAD_RE.match(raw_m)
        if head_m is None:
            continue
        seq_offset = m.start() + head_m.end()
        tokens = _extract_letter_tokens(raw_m[head_m.end():], seq_offset)
        if tokens and tokens[0][0] == "a":
            return True
        while tokens and _is_article_or_pronoun_tail(
            text, tokens[-1][2], tokens[-1][0], tokens[-1][1]
        ):
            tokens.pop()
        if len(tokens) >= 2 and any(ch == "a" for ch, _, _ in tokens):
            return True

    # (a) inside a list of single letters (`p, a, and y`)
    for m in _LETTER_LIST_RE.finditer(text):
        tokens = _extract_letter_tokens(m.group(0), m.start())
        while tokens and _is_article_or_pronoun_tail(
            text, tokens[-1][2], tokens[-1][0], tokens[-1][1]
        ):
            tokens.pop()
        if len(tokens) >= 2 and any(ch == "a" for ch, _, _ in tokens):
            return True

    # (c) as a variable: Let a be..., a equals..., a is <number>, times a, plus a, of a.
    if _VAR_LET_A_RE.search(text) is not None:
        return True
    if _VAR_A_EQUALS_RE.search(text) is not None:
        return True
    if _VAR_A_IS_NUM_RE.search(text) is not None:
        return True
    for m in _VAR_OP_A_RE.finditer(text):
        nm = _NEXT_WORD_RE.match(text, m.end())
        if nm is None or nm.group(0).strip().casefold() in _A_NON_ARTICLE_NEXT:
            return True
    if _VAR_OF_A_RE.search(text) is not None:
        return True
    return False


def spoken_letter(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag narrated bare `a` used as a letter or variable (lint only).

    The local voice says a bare `a` as `uh`. Never flags the article `a` before a noun or
    adjective, `I`, `x and y`, or any other letter. Never a refusal.
    """
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        text = ref.text
        if not _speaks_bare_a(text):
            continue
        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="spoken_letter",
            who="a",
            says=f'"{text}" speaks a bare `a` as a letter or variable (lint only)',
            fix="the voice says a bare 'a' as 'uh': name it another way",
            lint_only=True,
        ))
    return out


def small_subject(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag consecutive runs of sentences where the lit subject is narrower than `share.WIDTH_FLOOR`
    and lower than `share.HEIGHT_FLOOR` (lint only). Never a refusal."""
    from . import share

    rows = share.measure_film(seens)
    runs = share.small_subject_runs(rows)
    return [
        SyncFinding(
            chapter=run.chapter,
            sentence=run.start_sentence,
            seconds=run.seconds,
            rule="small_subject",
            who=run.who(),
            says=run.says(),
            fix=(
                "frame the lit subject larger (at least 40% of the frame's width or height) "
                "by widening the part, lighting a larger group, or moving closer"
            ),
            lint_only=True,
        )
        for run in runs
    ]


# Entry points -----------------------------------------------------------------------------------

def _sentence_lines(text: str) -> dict[int, int]:
    """Map 0-based sentence index in chapter text to 1-based line number of its `S ` line."""
    out: dict[int, int] = {}
    sent_idx = -1
    for line_no, raw in enumerate(text.splitlines(), 1):
        if raw.strip().startswith("S "):
            sent_idx += 1
            out[sent_idx] = line_no
    return out


def chapter_refusals(
    timeline: stage.Timeline,
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: Sequence[words.Spoken] | None = None,
    *,
    text: str | None = None,
    prev_seen: Seen | None = None,
) -> list[story.Refusal]:
    """Return every word-picture refusal on a single staged chapter (`unshown_value`, `named_offscreen`,
    empty-container `lit_empty_label`, whole-chapter `wordless_label`, `lost_value` when enabled and
    `prev_seen` is supplied, and any stated-step check enabled in `STATED_REFUSALS`), sorted by line number."""
    from .lint import Seen as _Seen

    s = _Seen(plan, chapter, timeline, drawings, 0.0, list(spoken) if spoken is not None else None)
    sent_lines = _sentence_lines(text) if text is not None else {}
    refusals: list[story.Refusal] = []

    uv_findings = unshown_value([s])
    for f in uv_findings:
        if f.lint_only:
            continue
        line = sent_lines.get(f.sentence - 1, f.sentence)
        reason = f"{f.says}; {f.fix}" if f.fix else f.says
        refusals.append(story.Refusal(line, reason, "unshown_value"))

    for f in named_offscreen([s]):
        if f.lint_only:
            continue
        line = sent_lines.get(f.sentence - 1, f.sentence)
        reason = f"{f.says}; {f.fix}" if f.fix else f.says
        refusals.append(story.Refusal(line, reason, "named_offscreen"))

    for _, line, _, _, reason in lit_empty_container_faults(timeline, chapter, plan, drawings, spoken, text=text):
        refusals.append(story.Refusal(line, reason, "lit_empty_label"))

    for f in wordless_label([s]):
        if f.lint_only:
            continue
        line = sent_lines.get(f.sentence - 1, f.sentence)
        reason = f"{f.says}; {f.fix}" if f.fix else f.says
        refusals.append(story.Refusal(line, reason, "wordless_label"))

    if prev_seen is not None and chapter.n == prev_seen.ch.n + 1:
        prev_offset = len(prev_seen.ch.sentences)
        for f in lost_value([prev_seen, s]):
            if f.lint_only:
                continue
            local_idx = f.sentence - 1 - prev_offset
            line = sent_lines.get(local_idx, local_idx + 1)
            reason = f"{f.says}; {f.fix}" if f.fix else f.says
            refusals.append(story.Refusal(line, reason, "lost_value"))

    if STATED_REFUSALS:
        ch_texts: dict[int, str] | None = {chapter.n: text} if text is not None else None
        stated_checks: tuple[tuple[SyncRule, Callable[[Sequence[Seen]], list[SyncFinding]]], ...] = (
            ("exit_only", exit_only),
            ("unchanged_picture", lambda ss: unchanged_picture(ss, chapter_texts=ch_texts)),
            ("unshown_arithmetic", unshown_arithmetic),
            ("absent_member", absent_member),
            ("step_without_motion", step_without_motion),
            ("unlit_numbered_part", unlit_numbered_part),
        )
        uv_by_sent: dict[int, set[Decimal]] = {}
        if "unshown_arithmetic" in STATED_REFUSALS:
            for uv in uv_findings:
                if not uv.lint_only:
                    for sn in parse_spoken_numbers(uv.who):
                        uv_by_sent.setdefault(uv.sentence, set()).add(sn.value)
        for rid, check_fn in stated_checks:
            if rid not in STATED_REFUSALS:
                continue
            for f in check_fn([s]):
                if f.lint_only:
                    continue
                if rid == "unshown_arithmetic" and "bare operands" not in f.says:
                    miss_vals = {sn.value for sn in parse_spoken_numbers(f.who)}
                    if miss_vals and miss_vals <= uv_by_sent.get(f.sentence, set()):
                        continue
                line = sent_lines.get(f.sentence - 1, f.sentence)
                reason = f"{f.says}; {f.fix}" if f.fix else f.says
                refusals.append(story.Refusal(line, reason, rid))

    refusals.sort(key=lambda r: (r.line, r.id))
    return refusals


def check_chapter(
    timeline: stage.Timeline,
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: Sequence[words.Spoken] | None = None,
    *,
    text: str | None = None,
    prev_seen: Seen | None = None,
) -> None:
    """Refuse a staged chapter that fails any word-picture refusal check."""
    refusals = chapter_refusals(timeline, chapter, plan, drawings, spoken, text=text, prev_seen=prev_seen)
    if refusals:
        raise story.Refusal.combine(refusals)


def check_film(
    seens: Sequence[Seen],
    *,
    chapter: int | None = None,
    rules: frozenset[str] | None = None,
    chapter_texts: Mapping[int, str] | None = None,
) -> list[SyncFinding]:
    """Run selected (or all) word-picture checks over a whole staged film, optionally filtered to one chapter."""
    want = SYNC_IDS if rules is None else (rules & SYNC_IDS)
    found: list[SyncFinding] = []
    if "unshown_value" in want:
        found.extend(unshown_value(seens))
    if "named_offscreen" in want:
        found.extend(named_offscreen(seens))
    if "shown_unnamed" in want:
        found.extend(shown_unnamed(seens))
    if "wordless_part" in want:
        found.extend(wordless_part(seens))
    if "wordless_label" in want:
        found.extend(wordless_label(seens))
    if "lost_value" in want:
        found.extend(lost_value(seens))
    if "bare_sentence" in want:
        found.extend(bare_sentence(seens))
    if "exit_only" in want:
        found.extend(exit_only(seens))
    if "unchanged_picture" in want:
        found.extend(unchanged_picture(seens, chapter_texts=chapter_texts))
    if "held_picture" in want:
        found.extend(held_picture(seens, chapter_texts=chapter_texts))
    if "unshown_arithmetic" in want:
        found.extend(unshown_arithmetic(seens))
    if "absent_member" in want:
        found.extend(absent_member(seens))
    if "step_without_motion" in want:
        found.extend(step_without_motion(seens))
    if "loose_step_word" in want:
        found.extend(loose_step_word(seens))
    if "unlit_numbered_part" in want:
        found.extend(unlit_numbered_part(seens))
    if "small_subject" in want:
        found.extend(small_subject(seens))
    if "spoken_letter" in want:
        found.extend(spoken_letter(seens))
    if chapter is not None:
        found = [f for f in found if f.chapter == chapter]
    return sorted(found)


def findings(
    seens: Sequence[Seen],
    only: int | None = None,
    rules: frozenset[str] | None = None,
) -> list[FindingDict]:
    """Word-picture findings as `lint.FindingDict`s, numbered film-wide like `lint.findings`."""
    return [f.as_dict() for f in check_film(seens, chapter=only, rules=rules)]
