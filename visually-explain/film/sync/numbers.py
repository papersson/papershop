"""Spoken figure parsing, screen quantity extraction, and numeric matching."""
from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal


# Number normalisation and refusal classification ------------------------------------------------

@dataclass(frozen=True)
class SpokenNumber:
    """One concrete figure, spelled-out decimal, or dotted number parsed from narration text."""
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

_SIGN_WORDS: frozenset[str] = frozenset({"minus", "negative"})

# Plural quantifiers/determiners before `<num>s` (e.g. "the two 0.48s", "both 0.48s")
# where trailing lowercase `s` is an English plural rather than seconds.
_PLURAL_BEFORE_S: frozenset[str] = frozenset({
    "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "both", "several", "many", "those", "these", "all",
})

# Prefix words after which an immediately following unitless number is a label/identifier/rank
# rather than a quantitative data value (never refused).
_NON_QUANTITY_PREFIX_WORDS: frozenset[str] = frozenset({
    "step", "chapter", "part", "beat", "stage", "phase", "round", "pass", "attempt",
    "case", "level", "tier", "layer", "version", "example", "option", "figure", "diagram",
    "section", "rule", "check", "turn", "line", "row", "column",
    "base", "port", "http", "https", "error", "code", "status", "page", "top", "ver", "release",
})

# Unified unit table for attached and separated units:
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

_SCREEN_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?<!\d\.)(?P<dotted>\d+(?:\.\d+){2,})(?![A-Za-z0-9_]|\.\d)"
    rf"|(?<![A-Za-z0-9_])(?<![A-Za-z][+\-−])(?<!\d\.)(?P<num>[+\-−]?(?:(?:\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+)?)"
    r"(?!\.\d)"
    rf"(?:(?=(?:{_ATTACHED_UNIT_PAT})(?![A-Za-z0-9_]))|(?P<scale>[kKMB])(?=$|[^A-Za-z0-9_])|(?=$|[^A-Za-z0-9_]))"
)

_SCREEN_QUANT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?<!\d\.)(?P<dotted>\d+(?:\.\d+){2,})(?![A-Za-z0-9_]|\.\d)"
    rf"|(?<![A-Za-z0-9_])(?P<vsign>[+\-−])?(?:(?P<vwhole>\d+)\s*)?(?P<vfrac>[½⅓⅔¼¾⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞])(?:\s*(?P<vunit>{_ATTACHED_UNIT_PAT})(?![A-Za-z0-9_]))?"
    rf"|(?<![A-Za-z0-9_./])(?P<fnum>[+\-−]?\d+)\s*/\s*(?P<fden>\d+)(?![A-Za-z0-9_./])(?:\s*(?P<funit>{_ATTACHED_UNIT_PAT})(?![A-Za-z0-9_]))?"
    rf"|(?<![A-Za-z0-9_])(?<![A-Za-z][+\-−])(?<!\d\.)(?P<num>[+\-−]?(?:(?:\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+)?)(?:(?P<attached_unit>{_ATTACHED_UNIT_PAT})|(?P<scale>[kKMB]))?(?![A-Za-z0-9_]|\.\d)"
)

_SPACED_MINUS_BEFORE_RE = re.compile(r"(?:^|\s)[-−]\s+$")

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

def _parse_point_frac(tokens: Sequence[_SpokenTok], idx: int) -> tuple[str, int] | None:
    """Parse digit words or digits after `point` (e.g. `point six` -> `'6'`, `point zero six` -> `'06'`)."""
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
    """Parse one or more `dot <digits>` segments starting at `idx`, returning `(segments, next_idx)`."""
    segs: list[str] = []
    i = idx
    n = len(tokens)
    while i + 1 < n and tokens[i][3] == "word" and tokens[i][0].casefold() == "dot":
        nxt_tok, _, _, nxt_kind, nxt_att, nxt_scale = tokens[i + 1]
        if nxt_kind == "num" and not nxt_att and not nxt_scale and nxt_tok.isdigit():
            segs.append(nxt_tok)
            i += 2
        else:
            break
    if not segs:
        return None
    return segs, i

def parse_spoken_numbers(text: str) -> list[SpokenNumber]:
    """Extract written figures, dotted digit runs (`192 dot 0 dot 2 dot 7`), and spelled-out decimals (`point six`, `zero point eight`)."""
    tokens: list[_SpokenTok] = []
    for m in _SPOKEN_TOKEN_RE.finditer(text):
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
        tok, start, _, kind, _, _ = tokens[i]
        low = tok.casefold()

        # Unary sign word: "minus" or "negative".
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
                is_spelled_dec_after = (
                    nxt_kind == "word"
                    and (
                        (
                            nxt_low == "point"
                            and i + 2 < n
                            and tokens[i + 2][3] == "word"
                            and tokens[i + 2][0].casefold() in _DIGIT_WORD
                        )
                        or (
                            nxt_low in _DIGIT_WORD
                            and i + 3 < n
                            and tokens[i + 2][3] == "word"
                            and tokens[i + 2][0].casefold() == "point"
                            and tokens[i + 3][3] == "word"
                            and tokens[i + 3][0].casefold() in _DIGIT_WORD
                        )
                    )
                )
                if (nxt_kind == "num" and not nxt_tok.startswith(("+", "-", "−"))) or is_spelled_dec_after:
                    sign_neg = True
                    sign_start = start
                    j = i + 1

        cur_tok, cur_start, cur_end, cur_kind, cur_attached, cur_scale = tokens[j]
        cur_low = cur_tok.casefold()

        # Case 1: digit token (including "192 dot 0 dot 2 dot 7", "3 point 5", scale suffixes, units).
        if cur_kind == "num":
            parsed = _parse_digit_token(cur_tok)
            if parsed is not None:
                val, is_dec, tok_sign = parsed
                # 1a: "N dot N (dot N)..."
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
                # 1b: "<digits> point <digits/words>"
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
                    # Treat pluralized figures after a plural quantifier ("the two 0.48s", "both 0.48s")
                    # as unitless figures rather than seconds.
                    prev_word = tokens[j - 1][0].casefold() if j > 0 and tokens[j - 1][3] == "word" else ""
                    if cur_attached == "s" and prev_word in _PLURAL_BEFORE_S:
                        unit = ""
                    else:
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

        # Case 2: leading "point <digits>" (e.g., "point six", "negative point eight").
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

        # Case 3: single-digit word decimal "<digit_word> point <digits>" (e.g., "zero point eight", "minus zero point eight").
        if (
            cur_kind == "word"
            and cur_low in _DIGIT_WORD
            and j + 2 < n
            and tokens[j + 1][3] == "word"
            and tokens[j + 1][0].casefold() == "point"
        ):
            frac = _parse_point_frac(tokens, j + 2)
            if frac is not None:
                frac_s, after_frac = frac
                val = _canon(Decimal(f"{'-' if sign_neg else ''}{_DIGIT_WORD[cur_low]}.{frac_s}"))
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
    fractions, vulgar fractions, and fraction words) with canonical units."""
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
                val, _, has_sign = parsed
                raw_scale: object = m.group("scale")
                if isinstance(raw_scale, str):
                    val = _canon(val * _SCALE_SUFFIXES[raw_scale])
                raw_att: object = m.group("attached_unit")
                if isinstance(raw_att, str):
                    unit = _lookup_unit(raw_att, attached=True)
                else:
                    unit = _peek_sep_unit(text, m.end())
                out.append(Quantity(val, unit))
                # Spaced subtraction on screen ("0.64 - 0.36") satisfies both positive `0.36` and signed `-0.36`.
                if not has_sign and val > 0 and _SPACED_MINUS_BEFORE_RE.search(text[:m.start()]) is not None:
                    out.append(Quantity(_canon(-val), unit))

    # Fraction words on screen ("half", "a quarter", "three quarters", "one third", "two thirds").
    for fm in _SCREEN_WORD_FRAC_RE.finditer(text):
        after_pos = fm.end()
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

    return out

# Non-refusal spans & approximate narration / quantity matching ----------------------------------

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
    r"|(?i:\b(?:version|ver\.?|release)\s+#?\d+(?:\.\d+)*(?:\s+dot\s+\d+)*)(?![A-Za-z0-9_])"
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
    """Return `(hard_spans, odds_spans)` in `text` whose numbers must not be refused."""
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
    """Whether `sn` falls inside a non-quantity span that must never trigger a refusal."""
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

def _digit_count(raw: str) -> int:
    return sum(1 for ch in raw if ch.isdigit())

def is_refusal_value(
    text: str,
    sn: SpokenNumber,
    *,
    extra_terms: Sequence[str] = (),
) -> bool:
    """Whether `sn` belongs to the refusal class of `unshown_value`.

    Nothing inside a non-quantity set-aside span is ever refused. Outside those spans:
      - any written figure (`is_digit`) with a decimal point, scientific notation, scale suffix,
        sign (`+`/`-`/`−`), unit (attached or separated, from `_UNIT_SPECS`), or two or more digits;
      - any spelled-out decimal (`point six`, `zero point four eight`, `3 point 5`) or non-version
        dotted digit run (`192 dot 0 dot 2 dot 7`).
    Single unsigned unitless non-decimal digits are skipped.
    """
    hard_spans, odds_spans = _non_refusal_spans(text, extra_terms)
    if _is_set_aside(text, sn, hard_spans, odds_spans):
        return False
    if sn.is_decimal or bool(sn.dotted):
        return True
    if sn.is_digit:
        return sn.has_sign or bool(sn.unit) or sn.is_scaled or _digit_count(sn.raw) >= 2
    return False

def refusal_values(
    text: str,
    *,
    extra_terms: Sequence[str] = (),
) -> list[SpokenNumber]:
    """Every refusal-class spoken figure, dotted digit run, or spelled-out decimal in `text`."""
    return [
        sn
        for sn in parse_spoken_numbers(text)
        if is_refusal_value(text, sn, extra_terms=extra_terms)
    ]
