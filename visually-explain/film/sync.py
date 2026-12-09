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

These checks live in their own module outside `film/pictures/stage.py` (which is part of
`folder.FRAMES_CODE` and invalidates render caches).
"""
from __future__ import annotations

import bisect
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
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

type SyncRule = Literal["unshown_value", "named_offscreen", "shown_unnamed", "wordless_part"]

SYNC_IDS: frozenset[str] = frozenset({
    "unshown_value",
    "named_offscreen",
    "shown_unnamed",
    "wordless_part",
})
TRIAL_IDS: frozenset[str] = SYNC_IDS

VIS_FLOOR = 0.05  # opacity above which a member, part, or figure text counts as visible
VALUE_BEAT_LEAD = 1  # sentences by which a displayed value may lead its first mention within the same beat


@dataclass(frozen=True, order=True)
class TrialFinding:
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


SyncFinding = TrialFinding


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

# Ordering labels where a following small number orders structure rather than stating subject data.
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

# Prepositions / cues that introduce a calendar year (1900..2099).
_YEAR_CUES: frozenset[str] = frozenset({
    "in",
    "since",
    "from",
    "by",
    "until",
    "before",
    "after",
    "year",
    "years",
    "circa",
    "around",
    "during",
    "between",
    "through",
    "throughout",
})

# Measurement units: a number followed by one of these is a quantity/value, not a count of objects.
_UNIT_WORDS: frozenset[str] = frozenset({
    "degree",
    "degrees",
    "percent",
    "cent",
    "pixel",
    "pixels",
    "px",
    "s",
    "ms",
    "millisecond",
    "milliseconds",
    "microsecond",
    "microseconds",
    "nanosecond",
    "nanoseconds",
    "hz",
    "khz",
    "mhz",
    "ghz",
    "bit",
    "bits",
    "byte",
    "bytes",
    "kb",
    "mb",
    "gb",
    "tb",
    "volt",
    "volts",
    "watt",
    "watts",
    "amp",
    "amps",
    "ohm",
    "ohms",
    "meter",
    "meters",
    "metre",
    "metres",
    "km",
    "cm",
    "mm",
    "kg",
    "gram",
    "grams",
    "dollar",
    "dollars",
    "euro",
    "euros",
    "pound",
    "pounds",
    "radian",
    "radians",
})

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

# Tokens scanned left-to-right for spoken number parsing.
# Digits inside a word or glued to letters ("UTF-8", "1.23abc", "v2", "S2", "k22", "H2O", "1st",
# "1990s", "1.2.3") are consumed whole as non-figure tokens; a figure must be bounded by whitespace
# or punctuation on both sides, allowing a directly attached unit (%, °, °C/°F, ms, s, px).
_SPOKEN_TOKEN_RE = re.compile(
    r"(?P<decade>(?:19|20)\d0s)(?![A-Za-z0-9_])"
    r"|(?P<hyphen_ident>[A-Za-z][A-Za-z0-9_]*(?:-[A-Za-z0-9_]*\d(?:\.\d+)?[A-Za-z0-9_]*)+)(?![A-Za-z0-9_])"
    r"|(?P<version>\d+(?:\.\d+){2,}[A-Za-z0-9_]*)"
    r"|(?P<bad_num>[-−]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?!(?:%|°[CF]?|ms|px|s)(?![A-Za-z0-9_]))[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<alnum>[A-Za-z_][A-Za-z0-9_]*\d[A-Za-z0-9_]*(?:\.\d+[A-Za-z0-9_]*)*)"
    r"|(?<![A-Za-z0-9_])(?<![A-Za-z][-−])(?P<num>[-−]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+))(?P<attached_unit>%|°[CF]?|ms|px|s)?(?![A-Za-z0-9_]|\.\d)"
    r"|(?P<word>[A-Za-z]+(?:'[A-Za-z]+)?)"
    r"|(?P<unit_sym>[%°])"
    r"|(?P<punct>[,;:.!?()\[\]])"
)

# Screen number extraction:
# - multi-dot sequences like "192.0.2.7" or "1.2.3" (each dot-separated run of digits is extracted);
# - single integers or decimals with optional sign, thousands commas, and optional trailing unit
#   (such as %, °, °C, ms, px, deg, s), matching whole runs in "11 of 12", "12:30", "12/15",
#   "0.6, 0.8", "[0.6, 0.8]" while rejecting alphanumeric identifiers like slot2, k22, 1st, UTF-8
#   and never matching substrings like 12 in 120 or 0.12, or 0.6 in 10.6.
_SCREEN_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?<!\d\.)(?P<dotted>\d+(?:\.\d+){2,})(?![A-Za-z0-9_]|\.\d)"
    r"|(?<![A-Za-z0-9_])(?<![A-Za-z][-−])(?<!\d\.)(?P<num>[-−]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+))"
    r"(?!\.\d)"
    r"(?=(?:$|[^A-Za-z0-9_])|(?:deg|ms|us|µs|ns|px|em|pt|hz|khz|mhz|ghz|kb|mb|gb|tb|bar|rad|s|m|cm|mm|km|g|kg|v|w|a)(?![A-Za-z0-9_]))",
    re.IGNORECASE,
)

_WORD_RE = re.compile(r"[a-z0-9]+")

type _SpokenTok = tuple[str, int, int, str, str]  # (text, start, end, kind, attached_unit)


def _attached_unit_name(raw_unit: str) -> str:
    if not raw_unit:
        return ""
    if raw_unit == "%":
        return "percent"
    if raw_unit.startswith("°"):
        return "degrees"
    return raw_unit


def _canon(d: Decimal) -> Decimal:
    """Canonical Decimal value: normalises -0 and 0.00 to Decimal(0)."""
    return Decimal(0) if d == 0 else d


def _parse_digit_token(tok: str) -> tuple[Decimal, bool, bool] | None:
    """Parse a digit token like '-0.8', '−0.8', '1,000', '.6' -> (value, is_decimal, has_sign)."""
    has_sign = tok.startswith(("-", "−"))
    body = tok[1:] if has_sign else tok
    clean = body.replace(",", "")
    try:
        val = Decimal("-" + clean if has_sign else clean)
    except InvalidOperation:
        return None
    return _canon(val), "." in clean, has_sign


def _unit_after(tokens: Sequence[_SpokenTok], idx: int) -> tuple[str, int]:
    """Read an optional trailing unit (`%`, `°`, `degree(s)`, `percent`, `per cent`) at `idx`."""
    if idx >= len(tokens):
        return "", idx
    tok, _, end, kind, _ = tokens[idx]
    if kind not in ("word", "unit_sym"):
        return "", idx
    low = tok.casefold()
    if tok == "%" or low == "percent":
        return "percent", idx + 1
    if tok == "°":
        # Consume optional C/F right after ° (e.g., "20 °C").
        if idx + 1 < len(tokens) and tokens[idx + 1][0] in ("C", "F") and tokens[idx + 1][1] == end:
            return "degrees", idx + 2
        return "degrees", idx + 1
    if low in ("degree", "degrees"):
        return "degrees", idx + 1
    if low == "per" and idx + 1 < len(tokens) and tokens[idx + 1][3] == "word" and tokens[idx + 1][0].casefold() == "cent":
        return "percent", idx + 2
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
        tok, _, _, kind, attached = tokens[i]
        w = tok.casefold()
        if kind == "word" and w in _DIGIT_WORD:
            digits.append(_DIGIT_WORD[w])
            i += 1
        elif kind == "num" and not attached and tok.isdigit():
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
        nxt_tok, _, _, nxt_kind, nxt_att = tokens[i + 1]
        if nxt_kind == "num" and not nxt_att and nxt_tok.isdigit():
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
    """Extract every concrete number spoken in `text` (digits, dotted numbers, or number words)."""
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
            tokens.append((raw_num, m.start(), m.end(), "num", attached))
        else:
            kind = m.lastgroup or ""
            tokens.append((str(m.group(0)), m.start(), m.end(), kind, ""))
    out: list[SpokenNumber] = []
    n = len(tokens)
    i = 0

    while i < n:
        tok, start, end, kind, _ = tokens[i]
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
                nxt_tok, _, _, nxt_kind, _ = tokens[i + 1]
                nxt_low = nxt_tok.casefold()
                if (
                    (nxt_kind == "num" and not nxt_tok.startswith(("-", "−")))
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

        cur_tok, cur_start, cur_end, cur_kind, cur_attached = tokens[j]
        cur_low = cur_tok.casefold()

        # Case 1: digit token (e.g., "0.8", "-0.8", "−0.8", "1,000", "90", ".6", "16%", "100ms"),
        # plus spoken dotted numbers ("192 dot 0 dot 2 dot 7", "version 2 dot 1") and "3 point 5".
        if cur_kind == "num":
            parsed = _parse_digit_token(cur_tok)
            if parsed is not None:
                val, is_dec, tok_sign = parsed
                # 1a: "N dot N (dot N)..." (e.g. "192 dot 0 dot 2 dot 7", "2 dot 1").
                if not sign_neg and not tok_sign and not is_dec and not cur_attached and cur_tok.isdigit():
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
                    and cur_tok.lstrip("-−").isdigit()
                    and j + 1 < n
                    and tokens[j + 1][3] == "word"
                    and tokens[j + 1][0].casefold() == "point"
                ):
                    frac = _parse_point_frac(tokens, j + 2)
                    if frac is not None:
                        frac_s, after_frac = frac
                        has_sign = sign_neg or tok_sign
                        int_digits = cur_tok.lstrip("-−")
                        val = _canon(Decimal(f"{'-' if has_sign else ''}{int_digits}.{frac_s}"))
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
                # 1c: standard digit token.
                if sign_neg and not tok_sign:
                    val = _canon(-val)
                has_sign = sign_neg or tok_sign
                if cur_attached:
                    unit = _attached_unit_name(cur_attached)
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
                out.append(parsed[0])
    return out


def _screen_shows_spoken(
    sn: SpokenNumber,
    vis_texts: Sequence[str],
    on_screen_nums: set[Decimal] | frozenset[Decimal],
) -> bool:
    """Whether `sn` is visibly shown on screen across `vis_texts` / `on_screen_nums`.

    - A dotted number (`192 dot 0 dot 2 dot 7`, `version 2 dot 1`) is shown if its dotted text
      (`192.0.2.7`, `2.1`) appears bounded by non-digits on screen or its first run (`192`, `2`)
      appears as a whole run of digits.
    - Any other integer or decimal matches via `extract_screen_numbers` (whole runs of digits for
      integers; decimal-as-decimal for decimals).
    """
    if sn.dotted:
        if sn.value in on_screen_nums:
            return True
        pat = re.compile(rf"(?<!\d){re.escape(sn.dotted)}(?!\d)")
        return any(pat.search(txt) is not None for txt in vis_texts)
    return sn.value in on_screen_nums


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


def _is_year(text: str, sn: SpokenNumber, film_data_numbers: frozenset[Decimal]) -> bool:
    """Whether `sn` is a calendar year (1900..2099) rather than subject data."""
    if not sn.is_digit or sn.is_decimal or sn.has_sign or sn.unit or sn.dotted or "," in sn.raw:
        return False
    if not (Decimal(1900) <= sn.value <= Decimal(2099)):
        return False
    if sn.value in film_data_numbers:
        return False
    prev = _prev_word(text, sn.start)
    return prev in _YEAR_CUES


def _is_ordering_label(text: str, sn: SpokenNumber) -> bool:
    """Whether `sn` is an ordering number like `step 2`, `chapter 1`, `part 4`."""
    if sn.is_decimal or sn.has_sign or sn.unit or sn.dotted:
        return False
    if sn.value < 0 or sn.value > 99:
        return False
    return _prev_word(text, sn.start) in _ORDER_LABELS


def _counts_following_noun(text: str, sn: SpokenNumber) -> bool:
    """Whether a small non-decimal, unsigned, unitless number counts an immediately following noun."""
    if sn.is_decimal or sn.has_sign or sn.unit or sn.dotted:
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
) -> bool:
    """Decide whether `sn` in `text` is a data value to show on screen, vs a count or ordinal.

    Value rule (DESIGN.md):
      (a) any number with a decimal point, a dotted number (`192 dot 0 dot 2 dot 7`, `2 dot 1`),
          a sign, a percent or degree;
      (b) any number that also appears in the plan's X line (as data, not a count) or in any
          direction value/write/fill of the film;
      (c) any number of two or more digits spoken as a figure.
    Excluded: pronoun `one`, ordinals, ordering labels (`step 2`), calendar years (unless (b)),
    and small counting words/digits counting an immediately following noun (`two dimensions`,
    `one axis`, `three documents`).
    """
    if _is_pronoun_one(text, sn):
        return False
    if _is_ordering_label(text, sn):
        return False
    if _is_year(text, sn, film_data_numbers):
        return False
    if sn.is_decimal or sn.has_sign or bool(sn.unit) or bool(sn.dotted):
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
) -> bool:
    """Whether `sn` belongs to the refusal class of `unshown_value`.

    Refused in `make` and `redo`:
      - any written figure (`is_digit`) with a decimal point, a sign, a unit (`%`/`°`/degrees/percent),
        or two or more digits;
      - any spelled-out decimal (`point six`, `zero point four eight`, `3 point 5`) or dotted number
        (`192 dot 0 dot 2 dot 7`, `version 2 dot 1`).
    Number words and single unsigned unitless non-decimal digits stay lint-only.
    """
    if not is_spoken_value(text, sn, film_data_numbers):
        return False
    if sn.is_decimal or bool(sn.dotted):
        return True
    if sn.is_digit:
        return sn.has_sign or bool(sn.unit) or _digit_count(sn.raw) >= 2
    return False


def spoken_values(text: str, film_data_numbers: frozenset[Decimal]) -> list[SpokenNumber]:
    """Every concrete data value spoken in `text`, filtered by the value-vs-count rule."""
    return [sn for sn in parse_spoken_numbers(text) if is_spoken_value(text, sn, film_data_numbers)]


def refusal_values(text: str, film_data_numbers: frozenset[Decimal]) -> list[SpokenNumber]:
    """Every refusal-class spoken figure or spelled-out decimal in `text`."""
    return [sn for sn in parse_spoken_numbers(text) if is_refusal_value(text, sn, film_data_numbers)]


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


def film_data_values(seens: Sequence[Seen]) -> frozenset[Decimal]:
    """Concrete subject data numbers from the plan's X line and every direction value in the film."""
    nums: set[Decimal] = set()
    if not seens:
        return frozenset()
    plan = seens[0].plan

    # From the plan's worked example (X line): skip small counts like "2 dimensions" and ordering labels.
    ex = plan.example
    for sn in parse_spoken_numbers(ex):
        if _is_pronoun_one(ex, sn) or _is_ordering_label(ex, sn):
            continue
        if not (sn.is_decimal or sn.has_sign or bool(sn.unit)) and _counts_following_noun(ex, sn):
            continue
        nums.add(sn.value)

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
    """Deterministic sample times spanning [t0, t1], including cues and fade-landing points."""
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
    if ref.seen.spoken is not None and ref.local_k < len(ref.seen.spoken):
        sen = ref.seen.ch.sentences[ref.local_k]
        sp = ref.seen.spoken[ref.local_k]
        for c in sen.changes:
            if c.cue is not None and c.cue < len(sp.starts):
                tc = t0 + sp.starts[c.cue]
                pts.add(min(t1, max(t0, tc + 0.02)))
                pts.add(min(t1, max(t0, tc + stage.FADE + 0.02)))
    return sorted(pts)


def _screen_texts_at(a: stage.Actor, sc: screens.Screen, t: float) -> list[tuple[str, str]]:
    """Every `(text, source)` visible on a window `sc` at time `t`."""
    fills_now: dict[str, str] = {}
    for s_t, part, text in a.fills:
        if t >= s_t - stage.EPS:
            fills_now[part] = text
    win_src = f"window {a.id}"
    out: list[tuple[str, str]] = []
    if sc.title:
        out.append((sc.title, win_src))
    url = fills_now.get("url", sc.url)
    if url:
        out.append((url, f"window {a.id}.url" if "url" in fills_now else win_src))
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
        sel_id, sel_val = sc.select
        used_fills.add(sel_id)
        cur_sel = fills_now.get(sel_id, sel_val)
        if cur_sel:
            out.append((cur_sel, f"window {a.id}.{sel_id}"))
    for col_title, items in sc.columns:
        if col_title:
            out.append((col_title, win_src))
        for it in items:
            used_fills.add(it.id)
            if it.label:
                out.append((it.label, win_src))
            val = fills_now.get(it.id, it.value)
            if val:
                out.append((val, f"window {a.id}.{it.id}"))
            for ex in it.extra:
                if ex:
                    out.append((ex, win_src))
    for part, val in fills_now.items():
        if val and part not in used_fills:
            out.append((val, f"window {a.id}.{part}"))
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
                        # During a write transition that has begun, include the incoming text once started
                        # and the outgoing text until faded out.
                        if u < 0.6 and frm:
                            out.append((frm, fig_src))
                        if to:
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
        # under-member value pills (only when `d.label is None`), part value pills, and numbered-part digits.
        if d.label is not None:
            lbl_part = d.label[0]
            if stage._rendered_opacity(a, t, d, lbl_part) > VIS_FLOOR:
                lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d)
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
        for part, val, u in stage._part_words(a, t, d):
            if val and u > 0.0:
                out.append((val, f"{a.id}.{part} value"))
        numbered = [p for p in d.nesting if (m := stage.PIECE.match(p)) is not None and m[2].isdigit()]
        if len(numbered) > 1:
            for p in numbered:
                if stage._rendered_opacity(a, t, d, p) > VIS_FLOOR:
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


def unshown_value(seens: Sequence[Seen]) -> list[TrialFinding]:
    """Flag each spoken concrete data value not visibly present on screen during its sentence.

    Written figures (decimal, sign, unit, or 2+ digits), spelled-out decimals, and spoken dotted
    numbers are refusal-class (`lint_only=False`); number words and single unsigned unitless
    non-decimal digits stay lint-only (`lint_only=True`, marked `"(lint only)"`).
    """
    if not seens:
        return []
    data_nums = film_data_values(seens)
    refs = _film_sentences(seens)
    out: list[TrialFinding] = []

    for ref in refs:
        vals = spoken_values(ref.text, data_nums)
        if not vals:
            continue
        samples = _sentence_samples(ref)
        vis_texts: list[str] = []
        seen_txt: set[str] = set()
        on_screen: set[Decimal] = set()
        for t in samples:
            for txt, _ in _visible_text_entries_at(ref.seen, t):
                if txt not in seen_txt:
                    seen_txt.add(txt)
                    vis_texts.append(txt)
                    on_screen.update(extract_screen_numbers(txt))

        reported: set[Decimal | str] = set()
        example_target: tuple[str, bool] | None = None
        for sn in vals:
            dedup_key: Decimal | str = sn.dotted if sn.dotted else sn.value
            if dedup_key in reported or _screen_shows_spoken(sn, vis_texts, on_screen):
                continue
            reported.add(dedup_key)
            refusal = is_refusal_value(ref.text, sn, data_nums)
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
            out.append(TrialFinding(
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


def named_offscreen(seens: Sequence[Seen]) -> list[TrialFinding]:
    """Flag each sentence that speaks a member's standing name while neither the member nor its
    standing name's words appear visibly on screen during the sentence."""
    if not seens:
        return []
    plan = seens[0].plan
    named_members: list[tuple[str, story.Member, str]] = []
    for mid, member in plan.cast.items():
        standing = story.standing_name(member)
        if standing:
            named_members.append((mid, member, standing))
    if not named_members:
        return []

    out: list[TrialFinding] = []
    for ref in _film_sentences(seens):
        if _ABSENCE_RE.search(ref.text) is not None:
            continue
        mentioned = [(mid, member, standing) for mid, member, standing in named_members if _says_name(standing, ref.text)]
        if not mentioned:
            continue
        samples = _sentence_samples(ref)
        vis_texts: list[str] | None = None
        for mid, member, standing in mentioned:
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
            out.append(TrialFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="named_offscreen",
                who=mid,
                says=f'"{ref.text}" names `{mid}` ("{standing}"), but neither `{mid}` nor "{standing}" is visibly on screen during this sentence',
                fix=fix,
                lint_only=False,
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
            for p, pval, u in stage._part_words(a, t, d):
                if p == part and u > 0.0:
                    if pval == val or (want_nums and extract_screen_numbers(pval) == want_nums):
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
                    lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d)
                    if lbl_val and lbl_u > 0.5:
                        out.append(lbl_val)
                    elif lbl_name and a.name is None:
                        out.append(lbl_name)
            else:
                for s_t, e_t, val in a.values:
                    if val and s_t - stage.FADE < t < e_t + stage.FADE and stage._window(t, s_t, e_t) > VIS_FLOOR:
                        out.append(val)
        else:  # owner_kind == "part"
            if stage._in_label(d, part):
                if d.label is not None and stage._rendered_opacity(a, t, d, d.label[0]) > VIS_FLOOR:
                    lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d)
                    if lbl_val and lbl_u > 0.5:
                        out.append(lbl_val)
                    elif lbl_name and a.name is None:
                        out.append(lbl_name)
            else:
                for p, pval, u in stage._part_words(a, t, d):
                    if p == part and pval and u > 0.0:
                        out.append(pval)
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


def shown_unnamed(seens: Sequence[Seen]) -> list[TrialFinding]:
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

    out: list[TrialFinding] = []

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
            out.append(TrialFinding(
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
            out.append(TrialFinding(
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
            out.append(TrialFinding(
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
                    if any(p == part_s and pval and u > 0.0 for p, pval, u in stage._part_words(actor, t_show, d)):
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
        is_lbl = stage._in_label(d, part)
        for t in all_samples[g]:
            if ref.seen.covered(t):
                continue
            for a in ref.seen.tl.tracks:
                if a.kind != "drawing" or a.member != member_id or stage.presence(a, t) <= VIS_FLOOR:
                    continue
                if is_lbl:
                    lbl_name, lbl_val, _ = stage._label_words(a, t, d)
                    if lbl_name or lbl_val:
                        return True
                else:
                    for p, pval, u in stage._part_words(a, t, d):
                        if p == part and pval and u > 0.0:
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


def wordless_part(seens: Sequence[Seen]) -> list[TrialFinding]:
    """Flag each visible drawing or figure part shaped to hold words that never holds words or a value (lint only)."""
    if not seens:
        return []
    plan = seens[0].plan
    refs = _film_sentences(seens)
    if not refs:
        return []
    all_samples: list[list[float]] = [_sentence_samples(ref) for ref in refs]
    docked = _docking_targets(seens)
    out: list[TrialFinding] = []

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
            out.append(TrialFinding(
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
            out.append(TrialFinding(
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
) -> list[story.Refusal]:
    """Return every word-picture refusal on a single staged chapter (`unshown_value`, `named_offscreen`,
    and empty-container `lit_empty_label`), sorted by line number."""
    from .lint import Seen as _Seen

    s = _Seen(plan, chapter, timeline, drawings, 0.0, list(spoken) if spoken is not None else None)
    sent_lines = _sentence_lines(text) if text is not None else {}
    refusals: list[story.Refusal] = []

    for f in unshown_value([s]):
        if f.lint_only:
            continue
        line = sent_lines.get(f.sentence - 1, f.sentence)
        reason = f"{f.says}; {f.fix}" if f.fix else f.says
        refusals.append(story.Refusal(line, reason, "unshown_value"))

    for f in named_offscreen([s]):
        line = sent_lines.get(f.sentence - 1, f.sentence)
        reason = f"{f.says}; {f.fix}" if f.fix else f.says
        refusals.append(story.Refusal(line, reason, "named_offscreen"))

    for _, line, _, _, reason in lit_empty_container_faults(timeline, chapter, plan, drawings, spoken, text=text):
        refusals.append(story.Refusal(line, reason, "lit_empty_label"))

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
) -> None:
    """Refuse a staged chapter that fails any word-picture refusal check."""
    refusals = chapter_refusals(timeline, chapter, plan, drawings, spoken, text=text)
    if refusals:
        raise story.Refusal.combine(refusals)


def check_film(
    seens: Sequence[Seen],
    *,
    chapter: int | None = None,
    rules: frozenset[str] | None = None,
) -> list[TrialFinding]:
    """Run selected (or all four) word-picture checks over a whole staged film, optionally filtered to one chapter."""
    want = SYNC_IDS if rules is None else (rules & SYNC_IDS)
    found: list[TrialFinding] = []
    if "unshown_value" in want:
        found.extend(unshown_value(seens))
    if "named_offscreen" in want:
        found.extend(named_offscreen(seens))
    if "shown_unnamed" in want:
        found.extend(shown_unnamed(seens))
    if "wordless_part" in want:
        found.extend(wordless_part(seens))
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
