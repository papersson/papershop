"""The story: the plan and the chapters, as text a model writes and this parser checks.

The formats and every refusal are in DESIGN.md. Nothing here knows about pixels, sound or time:
a change names the word it lands on, and the voice says later when that word is.
"""
from __future__ import annotations

import re
import string
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NoReturn, assert_never

from . import direction
from .direction import (
    Dim,
    Direction,
    Draw,
    Exit,
    Hide,
    Hold,
    Home,
    InstanceName,
    Light,
    LightInDiagram,
    Link,
    Mark,
    MemberId,
    Move,
    MoveInDiagram,
    PartName,
    Pose,
    PoseName,
    SceneCue,
    Show,
    Target,
    Tint,
    Type,
    Write,
)

if TYPE_CHECKING:
    from .cast import Drawing
    from .figure import Figure, State as FigureState
    from .screens import Screen


# Concept-budget-driven runtime profiles (--depth quick|mechanism|deep; --minutes stays optional ceiling).
# Each entry: (default_minutes, min_minutes, max_minutes, description)
DEPTH_SPECS: dict[str, tuple[int, int, int, str]] = {
    "quick": (3, 2, 4, "1 core mechanism (~2-4 min)"),
    "mechanism": (5, 4, 7, "2-3 core mechanisms (~4-7 min)"),
    "deep": (9, 7, 11, "full tradeoffs & multi-engine comparisons (~7-11 min)"),
}
VALID_DEPTHS: tuple[str, ...] = ("quick", "mechanism", "deep")
DEFAULT_DEPTH: str = "mechanism"
WORDS_PER_MECHANISM_MIN: int = 180
WORDS_PER_MECHANISM_MAX: int = 240
MINUTES_PER_MECHANISM_MIN: float = 1.5
MINUTES_PER_MECHANISM_MAX: float = 2.2


@dataclass(frozen=True)
class ConceptBudget:
    """Intrinsic conceptual-load runtime budget (~180-240 words / ~1.5-2.2 min per distinct mechanism)."""

    mechanisms: int
    cases: int
    cures: int
    depth: str
    min_minutes: float
    max_minutes: float
    recommended_minutes: int
    advisory: str | None = None


def minutes_for_depth(depth: str | None = None, minutes: float | None = None) -> float:
    """Resolve target minutes from `--depth` (`quick|mechanism|deep`) with optional `--minutes` override."""
    if minutes is not None:
        if minutes <= 0:
            raise ValueError(f"minutes must be > 0, got {minutes}")
        return float(minutes)
    chosen = DEFAULT_DEPTH if depth is None else depth
    if chosen not in DEPTH_SPECS:
        raise ValueError(f"depth must be one of {', '.join(VALID_DEPTHS)}, got {chosen!r}")
    return float(DEPTH_SPECS[chosen][0])


def estimate_concept_budget(
    mechanisms: int,
    *,
    cases: int = 0,
    cures: int = 0,
    depth: str | None = None,
) -> ConceptBudget:
    """Size runtime to intrinsic conceptual load (~1.5-2.2 min per mechanism, anti-padding for 1 mechanism,
    split-or-deep advisory when > 3 heavy mechanisms are packed into one film)."""
    if mechanisms < 1:
        raise ValueError(f"mechanisms must be >= 1, got {mechanisms}")
    if cases < 0 or cures < 0:
        raise ValueError("cases and cures must be >= 0")
    effective_units = mechanisms + 0.35 * cases + 0.45 * cures
    min_m = round(max(2.0, effective_units * MINUTES_PER_MECHANISM_MIN), 1)
    max_m = round(max(min_m + 1.0, effective_units * MINUTES_PER_MECHANISM_MAX), 1)
    rec = max(2, round((min_m + max_m) * 0.5))

    if depth is not None and depth not in DEPTH_SPECS:
        raise ValueError(f"depth must be one of {', '.join(VALID_DEPTHS)}, got {depth!r}")
    if depth is None:
        if mechanisms == 1 and effective_units <= 1.8:
            chosen = "quick"
        elif mechanisms <= 3 and effective_units <= 3.8:
            chosen = "mechanism"
        else:
            chosen = "deep"
    else:
        chosen = depth

    advisory: str | None = None
    if mechanisms > 3 and chosen != "deep":
        advisory = (
            f"{mechanisms} distinct mechanisms exceed a single {chosen} budget; "
            "either run --depth deep (8-10 min) or split into a two-part series"
        )
    elif mechanisms == 1 and chosen != "quick":
        advisory = (
            "1 core mechanism fits tightly in 3-4 min (--depth quick); "
            "do not pad with invented detours to fill a longer runtime"
        )
    return ConceptBudget(
        mechanisms=mechanisms,
        cases=cases,
        cures=cures,
        depth=chosen,
        min_minutes=min_m,
        max_minutes=max_m,
        recommended_minutes=rec,
        advisory=advisory,
    )


@dataclass(frozen=True)
class Member:
    id: str
    stands_for: str
    parts: tuple[str, ...]  # each can move on its own, and is a place another member can go
    poses: tuple[str, ...]
    size: str  # "small", "medium" or "wide"


_QUOTED = re.compile(r'"[^"]*"|“[^”]*”')

WORDS_PARTS: frozenset[str] = frozenset({"words", "text", "title", "caption", "key"})


def words_part(part: str) -> bool:
    """Whether a C-line part id names a part meant to hold the member's own words.

    Matches an exact head noun from `WORDS_PARTS` or an underscore-prefixed form ending in one
    (e.g. `words`, `key_text`, `doc_title`), so modifier-prefix parts whose head noun is a physical
    object or slot (`key_chute`, `text_slot`, `value_tag`, `name_tag`) do not match.
    """
    return part in WORDS_PARTS or any(part.endswith(f"_{w}") for w in WORDS_PARTS)


def _quoted_phrases(stands_for: str) -> tuple[str, ...]:
    """Every non-empty quoted phrase in a cast member's description."""
    return tuple(
        phrase
        for m in _QUOTED.finditer(stands_for)
        if (phrase := str(m.group(0))[1:-1].strip())
    )


def standing_name(member: Member) -> str:
    """The first quoted phrase in a cast member's description, or '' when it quotes nothing."""
    phrases = _quoted_phrases(member.stands_for)
    return phrases[0] if phrases else ""


def redundant_value(value: str, displayed_name: str) -> bool:
    """Whether `value` is an exact repetition of `displayed_name` (whitespace and case aside)."""
    v = " ".join(value.split()).casefold()
    n = " ".join(displayed_name.split()).casefold()
    return bool(v) and v == n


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
    screens: dict[str, Screen] = field(default_factory=dict)  # id -> screens.Screen; each is also in cast, of size "screen"
    figures: dict[str, Figure] = field(default_factory=dict)  # id -> figure.Figure: a drawing that is the whole frame
    ways: tuple[str, ...] = ()  # the E line: the ways this film leads the eye (WAYS); none is the stage as it always was


@dataclass(frozen=True)
class Sentence:
    text: str  # as spoken, term marks removed
    words: tuple[str, ...]  # text split into the words a change can land on; the voice times these
    introduces: tuple[str, ...]
    changes: tuple[Direction, ...]  # one or two
    beat: int  # index into Chapter.beats


@dataclass(frozen=True)
class Chapter:
    n: int
    beats: tuple[str, ...]
    sentences: tuple[Sentence, ...]
    figures: tuple[str, ...] = ()  # per beat, the figure it shows, "" for the stage; () when none does
    cards: tuple[tuple[int, str], ...] = ()  # (the beat it comes before, len(beats) for the end; its line of type)
    continues: tuple[str, ...] = ()  # figure ids continuing their closing state from the previous chapter


REFUSAL_IDS: dict[str, str] = {
    "beat_too_long": "A beat has more spoken words than the limit.",
    "chapter_out_of_order": "A chapter plan line is numbered out of sequence.",
    "clashing_colour": "A diagram uses a subject hue and a role colour that look alike in the film's look.",
    "copies_out_of_range": "A rep or ring copy count is not a whole number within the copy limit.",
    "cue_not_in_sentence": "A direction's cue word does not appear in its sentence.",
    "disallowed_svg": "A diagram SVG uses a disallowed XML construct, element, attribute, or external reference.",
    "duplicate_declaration": "A plan line, member, part, label, or way is declared more than once.",
    "duplicate_term": "A term is assigned to more than one chapter or introduced more than once.",
    "early_new_part": "An added diagram part starts visible instead of hidden until its sentence.",
    "early_term": "A term is used or shown before the sentence that introduces it.",
    "empty_beat": "A beat or chapter contains no sentences.",
    "empty_declaration": "A declared member, code block, window, or diagram lacks required lines, parts, or poses.",
    "empty_text": "A diagram text element or write direction has no words.",
    "frozen": "Two consecutive sentences hold with no visual change.",
    "hidden_target": "A direction moves or links to a drawing part or member that is hidden or absent at that moment.",
    "hold_not_alone": "A hold direction is combined with another direction on the same sentence.",
    "invisible_new_part": "An added diagram part has opacity under 1 or draws nothing visible.",
    "kept_lost": "A redo dropped or moved directions or title cards from unchanged sentences.",
    "line_out_of_range": "A type or mark direction names code line numbers outside the code block.",
    "lit_empty_label": "A direction lights a label part or an empty text container (bracket, pill, rounded box, or tag) that has no words at that moment.",
    "lit_hidden_part": "A direction lights a drawing part that is hidden at that moment.",
    "lost_value": "A member's part that held a value when the previous chapter ended is empty when the next chapter first shows the member while writing other parts of it.",
    "malformed_geometry": "A diagram shape's points or path data cannot be parsed or has zero length.",
    "malformed_name": "A declared identifier is not lower_snake or uses a reserved word.",
    "malformed_number": "A numeric coordinate or attribute is not a finite number within bounds.",
    "malformed_xml": "A diagram SVG is not well-formed XML.",
    "misplaced_line": "A title card, sentence, or direction appears in the wrong structural position.",
    "missing_attribute": "A diagram SVG element is missing a required attribute.",
    "missing_diagram_file": "A diagram declared in the plan has no SVG file in cast/.",
    "missing_direction": "A sentence has no direction line after it.",
    "missing_glyph": "Text contains a character the film's font cannot draw.",
    "missing_part": "A drawing or grown diagram is missing a required part or place.",
    "missing_plan_line": "The plan is missing a required T, R, X, or L line.",
    "missing_pose": "A drawing is missing a declared pose.",
    "missing_request_words": "The narration does not include enough words from the viewer's request.",
    "mixed_beat": "A beat mixes a diagram with stage members or another diagram.",
    "move_into_itself": "A move direction sends an instance or part into itself or a place it carries.",
    "nested_term": "One declared term appears inside another declared term.",
    "new_finding": "A redo introduced a lint finding that the previous version did not have.",
    "no_form": "A line does not fit any valid form of the notation.",
    "outside_canvas": "A drawing shape, label, or diagram text extends outside its canvas or frame.",
    "overfull": "A beat, window, drawing, diagram, or light direction exceeds its item or density limit.",
    "part_pose_clash": "A cast member declares the same name as both a part and a pose.",
    "sentence_too_long": "A sentence exceeds the maximum word count.",
    "title_card_too_long": "A title card exceeds the word or pixel width limit.",
    "too_few_members": "The plan declares fewer cast members than the minimum.",
    "too_many_directions": "A sentence has more directions than the maximum allowed.",
    "too_many_members": "The plan declares more drawn cast members, code blocks, or windows than the maximum.",
    "too_many_new_parts": "A redo asks for more new diagram parts than the limit.",
    "too_many_quotes": "A cast line quotes more than one phrase in its description.",
    "unasked_new_part": "A diagram addition includes an element or id that was not asked for.",
    "unchanged_answer": "A scoped note answer repeats the same narration words and directions (ignoring cue words) and changes nothing on screen.",
    "unknown_application": "A window or diagram names an unsupported application type.",
    "unknown_colour": "A diagram element or tint direction names an unknown colour.",
    "unknown_flag": "A window field or row uses an unknown flag.",
    "unknown_font": "A diagram text names a font family other than Geist or Geist Mono.",
    "unknown_icon": "A diagram element references a data-icon name not in the curated icon pack.",
    "unknown_look": "The plan's look line names an unknown look.",
    "unknown_member": "A direction names a member or diagram not declared in the plan.",
    "unknown_part": "A direction names a part the member or diagram does not have.",
    "unknown_place": "A diagram move direction names a place the diagram does not have.",
    "unknown_pose": "A direction names a pose or part the member does not have.",
    "unknown_signal_choice": "The plan names a way of leading the eye that does not exist.",
    "unknown_size": "A cast member declares a size other than small, medium, or wide.",
    "unmarked_term": "A chapter never marks a term it owns with *term*.",
    "unmatched_star": "A sentence contains an unmatched asterisk instead of a *term* pair.",
    "unquoted_words": "A cast line declares a words-holding part without quoting any words in its description.",
    "unreadable_text": "Text in a diagram or on stage is too small, overlapped, on an edge or gradient, or lacks contrast.",
    "unsayable": "A sentence contains notation or a long number the voice cannot say cleanly.",
    "unshown_new_part": "A chapter names a new diagram part without showing it on any sentence.",
    "unshown_term": "A sentence that introduces a term makes no visual change on screen.",
    "unshown_value": "A sentence speaks a written figure or spelled-out decimal that is not visibly on screen during that sentence.",
    "unsupported_text_style": "A diagram text specifies an unsupported font weight or text anchor.",
    "unsupported_transform": "A diagram transform uses an unsupported operation, wrong argument count, or collapses geometry.",
    "unused_member": "A member, code block, or diagram declared in the plan is never used by any chapter.",
    "unworked_example": "The plan's worked example contains no concrete numbers.",
    "value_too_long": "A value is missing brackets or exceeds the character or width limit.",
    "weak_pose": "Two consecutive poses of a drawing differ by too little of the canvas to see.",
    "wordless_label": "A member whose drawing declares a label is visible in a chapter while the label shows no words in any sentence.",
    "wrong_arguments": "A direction supplies the wrong kind or number of arguments for its verb.",
    "wrong_beat_count": "A chapter has fewer or more beats than allowed.",
    "wrong_canvas_size": "A diagram's root <svg> does not declare the 1920x1080 frame.",
    "wrong_chapter_count": "The plan does not have one chapter plan line per chapter.",
    "wrong_element_kind": "A diagram mark or added part uses the wrong SVG element kind or lacks an id.",
    "wrong_target_kind": "A direction applies a verb to a member or part of the wrong kind.",
    "wrong_term_mark": "A sentence marks a word with *term* that does not belong to this chapter.",
    "wrong_word_count": "A chapter's spoken word count falls outside its allowed range.",
}


class Refusal(ValueError):
    """What the parser will not accept: a line number and a reason a writer can act on."""

    def __init__(self, line: int, reason: str, id: str) -> None:
        if id not in REFUSAL_IDS:
            raise ValueError(f"unknown refusal id: {id!r}")
        super().__init__(f"line {line}: {reason}")
        self.line: int = line
        self.reason: str = reason
        self.id: str = id
        self.items: tuple[Refusal, ...] = (self,)
        self.text: str = ""
        self.repeated: str = ""
        self.drawing: Drawing | None = None

    @classmethod
    def combine(cls, refusals: list[Refusal]) -> Refusal:
        first = refusals[0]
        reason = "".join([first.reason, *(f"\nline {r.line}: {r.reason}" for r in refusals[1:])])
        out = cls(first.line, reason, first.id)
        out.items = tuple(sub for r in refusals for sub in r.items)
        return out


SIZES = ("small", "medium", "wide")
CAST_SIZE = (2, 6)  # members, code blocks counted: fewer is a slide, more is no longer one place to look
MOST_WINDOWS = 6  # screens, counted apart: a beat shows at most MOST_SCREENS, so they never crowd one place to look
MOST_WORDS = 24  # in a sentence: longer than one breath, and too long for one picture to follow
MOST_CHANGES = 2  # in a sentence: one place to look, two at most
FIGURE_CHANGES = 3  # in a sentence of a figure beat: something arrives, a line is drawn to it, and a look at it.
                    # Of the invented figures' 22 figure sentences (tests/test_figure.py), 4 need three, the rest one
                    # or two; a fourth is a second idea, and gets a sentence of its own
SCENE_CHANGES = 6  # named cue timestamps in one sentence of a procedural Python scene beat (`cast/<id>.py`)
MOST_VALUE = 14  # characters a member can show and still be read at a glance
LONG_NUMBER = 7  # digits in one number (separators aside) that a voice takes seconds to read: the picture shows it
MOST_SCREENS = 2  # in a beat: a screen is read, and three side by side are too small to read
MOST_BESIDE = 4  # drawn members and code blocks a beat names beside a screen: with five, a screen read is under 18 px
SCREEN_VALUE = 40  # characters typed into a screen's field: a name or an address, read where it is typed
BEATS = (3, 5)  # in a chapter: each beat ends in a rest, so a minute with fewer than three has too few
MOST_BEAT = 70  # spoken words in a beat: about 22 s with its gaps, so a 2.5 s rest comes about every half
                # minute, the pacing segmenting research and room to breathe ask for; whole chapters
                # written as one beat ran 50 s without one
WORDS = (140, 185)  # spoken words a chapter, which is a minute: the prompt asks 150-165; under 140 the
                    # film falls short of the length the person asked for, over 185 it overruns by a third
PROMPT_WORDS = (150, 165)  # the target range written in prompts/chapter.md for the local voice
MIN_WORDS = 115  # never under checked.WORDS_PER_MINUTE (115 words a planned minute)
DISK_WORDS = (MIN_WORDS, WORDS[1])  # voice-independent range accepted when reading chapters from disk


def word_limits(pace: float = 1.0) -> tuple[tuple[int, int], tuple[int, int], int]:
    """((min_words, max_words), (prompt_lo, prompt_hi), most_beat) scaled by a voice's pace relative to local.
    At pace 1.0 (the local voice), returns the exact unmodified defaults."""
    if pace == 1.0:
        return WORDS, PROMPT_WORDS, MOST_BEAT
    lo = max(MIN_WORDS, round(WORDS[0] * pace))
    hi = max(lo, round(WORDS[1] * pace))
    p_lo = max(lo + 3, round(PROMPT_WORDS[0] * pace))
    p_hi = min(hi, max(round(PROMPT_WORDS[1] * pace), p_lo + 10))
    return (lo, hi), (p_lo, p_hi), round(MOST_BEAT * pace)
WAYS = ("strong", "underline")  # a film's choice, never a default: the rest held back hard; a line under the text pointed at
RESERVED = {"exit", "type", "mark", "hold", "home"}  # verbs, so never a pose or part name
NAME = r"[a-z][a-z0-9_]*"
WHO = rf"{NAME}(?::[\w-]+)?"  # "tag", or "tag:guy" for a second instance
PUNCT = string.punctuation + "“”‘’—–…"
# Forms the voice drops or says wrongly, read from the phonemes its own G2P makes (misaki, as words.Voice
# runs it; ~/drafts/studio-rewrite/build/writer-faults/phonemes.py): (form, what it says, write instead).
# Said right, so allowed: 20°, ±, ×, ÷, ≈, ≤, ≥, −10 (a real minus), 50%, $4.99, O(1), x = 3, 3.12, 1,000,000.
UNSAID = {
    r"°\s?[CF]\b|[℃℉]": ('"°C"', '"degrees C", or nothing for ℃', '"degrees Celsius"'),
    r"(?<![\w.])-\d|\b[a-z]\s?-\s?\d": ('"-10"', 'nothing for "to -10", "x one" for "x-1"', '"minus ten"'),
    r"\d\s?[-–]\s?\d": ('"1-3"', '"one-three"', '"one to three" or "five minus three"'),
    r"~": ('"~"', '"tilde"', '"about"'), r"<|>|→": ('"<", ">", "->" or "→"', 'nothing, or "right arrow"', 'the words'),
    r"[µμ]": ('"µ"', '"micro-em" or "mewm"', '"micrometres", "microseconds"'),
    r"\^": ('"^"', 'nothing: "x^2" is "x two"', '"x squared", "two to the tenth"'),
    r"\d\s?/\s?\d": ('"1/2"', '"one two", or "slash"', '"half", "six divided by three"'),
    r"!=": ('"!="', '"equals"', '"is not equal to"'),
    r"(?<!\d)%": ('"% 8"', '"percent eight"', '"the remainder after dividing by eight"'),
    r"\b\d+\s?x\b": ('"3x"', '"three ex"', '"three times"'),
    r"\d+(?:\.\d+){2,}": ('"192.168.1.10"', 'the digits without "dot"', '"192 dot 168 dot 1 dot 10"'),
    r"\d\s?(?:[mn]s|[mck]m|nm|[mk]g|m[lL])\b": ('"ms", "km"', 'the letters', 'the unit\'s name'),
    r"\d:\d": ('"3:1"', '"three, one"', '"three to one"'),
}


def _said_digits(num: str) -> int:
    """The digits a voice reads one by one or as many words: a quantity grouped in thousands is said as a
    quantity, so its round zeros cost nothing ("1,000,000" is "one million"); an address is UNSAID's."""
    whole, _, frac = num.partition(".")
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+", whole):
        return len(whole.replace(",", "").rstrip("0")) + len(frac)
    return sum(ch.isdigit() for ch in num)


def unmarked(body: str) -> str:
    """An S line's sentence as it is spoken: its term marks taken off."""
    return re.sub(r"\*([^*]+)\*", r"\1", body)


def split_words(text: str) -> tuple[str, ...]:
    """The words a change can land on: split at spaces, punctuation stripped from each end, empty
    pieces dropped. "twenty-two" and "hash("cat")" stay one word each; the voice aligns to these."""
    return tuple(w for w in (p.strip(PUNCT) for p in text.split()) if w)


def _same(word: str, name: str) -> bool:
    """@name lands on word: case and a possessive aside."""
    w, n = word.lower(), name.lower().strip(PUNCT)
    return w == n or w in (n + "'s", n + "’s")


def _uses(text: str, term: str) -> bool:
    """A term is used when its words appear in order as whole words, a hyphen as good as a space ("SYN-ACK"
    says SYN and ACK); a plural counts."""
    words = re.split(r"[\s-]+", term.lower())
    text = re.sub(r"[­​-‍⁠﻿]", "", text)  # a soft hyphen or an invisible space hides nothing
    text = re.sub(r"[‐-―−]", "-", text).replace(" ", " ").replace(" ", " ")
    return re.search(r"(?<!\w)" + r"[\s-]+".join(map(re.escape, words)) + r"(?:s|es)?(?!\w)", text.lower()) is not None


def _list(field: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in field.split(",") if x.strip())


# What a request is about: its words of three letters or more, less these. English function words, which
# carry no subject, and the words a person asks with ("how does X work", "explain X", "a short video on X").
FUNCTION = set("""the and but for nor not with from into onto about over under through than then that this these those
there here what which who whom whose when where are was were been being has have had does did can could will would
should may might must its our your their his her him she they them you
explain show how why work works short video film""".split())
SPOKEN = {"json": "jason", "sql": "sequel", "syn": "sin"}  # the voice's spell-outs: the written and the spoken form count alike
ABOUT = 2  # of the request's words the narration says: one would let a film on something else through on a stray word


def _plain(text: str) -> list[str]:
    """Lower-case words, a hyphen read as a space, numbers and possessives dropped."""
    text = re.sub(r"\d+(?:[.,^]\d+)*|['’]s\b", " ", text.lower().replace("-", " "))
    return [m.group(0) for m in re.finditer(r"[a-z]+", text)]


def _stem(word: str) -> str:
    """Five letters are enough to match "handshake" with "handshakes"; a shorter word must match whole."""
    return SPOKEN.get(word, word)[:5]


def request_words(request: str) -> tuple[str, ...]:
    """The words a request is about: its words of three letters or more, less FUNCTION words."""
    return tuple(sorted({w for w in _plain(request) if len(w) >= 3 and w not in FUNCTION}))


def check_request(request: str, chapters: list[Chapter]) -> None:
    """The film's narration, all chapters together, says at least ABOUT of the request's words (one, when the
    request has only one or two), or a Refusal naming them: whoever asks about a thing should hear it named."""
    wanted = request_words(request)
    need = 0 if not wanted else 1 if len(wanted) <= 2 else ABOUT
    said = {_stem(w) for ch in chapters for s in ch.sentences for w in _plain(s.text)}
    found = [w for w in wanted if _stem(w) in said]
    if len(found) < need:
        raise Refusal(0, f"the narration, all of it, says {len(found)} of the words the viewer asked with "
                         f"({', '.join(wanted)}); say at least {need} of them anywhere in it (a word counts by its "
                         "first five letters, so 'handshakes' says 'handshake'), best in a plain statement about the "
                         "mechanism early on, so the film is heard to be about them", "missing_request_words")


def parse_plan(
    text: str,
    chapters: int,
    drawings: dict[str, str] | None = None,
    *,
    scenes: dict[str, str] | None = None,
    text_min: int | None = None,
    on_disk: bool = False,
    strict_craft: bool = True,
) -> Plan:
    """The plan for a film of this many chapters, or a Refusal. `drawings`: a figure's id -> its SVG text
    (cast/<id>.svg in the film's folder, which Folder.plan reads); `scenes`: a procedural scene's id ->
    its Python source (cast/<id>.py); an F line without either is refused.
    `on_disk=True` skips `unquoted_words` and `too_many_quotes` so existing plans already on disk keep loading."""
    one, cast, code, heads, owner, screens, figures = {}, {}, {}, [], {}, {}, {}
    c_refusals: list[Refusal] = []
    lines = text.splitlines()

    def word_id(k: int, mid: str) -> None:
        """A member named like a word of the changes could not be told from it: `x -> home` sends x back to its
        place, so a member called home would never count as used, and `> hold` is no member's change."""
        if mid in RESERVED:
            raise Refusal(k, f"{mid!r} is a word of the changes ({', '.join(sorted(RESERVED))}), so a chapter could "
                             f"not name the member: call it another way, like {mid}_{'page' if mid == 'home' else 'card'}", "malformed_name")
    i = 0
    while i < len(lines):
        k, line = i + 1, lines[i].rstrip()
        i += 1
        if not line.strip():
            continue
        tag, body = line[0], line[2:].strip()
        if line[1:2] != " " or tag not in "TRXLECKWHF" or not body:
            raise Refusal(k, "every line is a tag (T R X L E C K W F H), a space and its content", "no_form")
        if tag == "E":
            if "E" in one:
                raise Refusal(k, "a second E line; the plan has one", "duplicate_declaration")
            one["E"] = _list(body)
            if bad := [w for w in one["E"] if w not in WAYS]:
                raise Refusal(k, f"{', '.join(map(repr, bad))}: no such way of leading the eye; the ways are {', '.join(WAYS)}", "unknown_signal_choice")
            if twice := sorted({w for w in one["E"] if one["E"].count(w) > 1}):
                raise Refusal(k, f"{', '.join(map(repr, twice))} named twice; name each way once", "duplicate_declaration")
        elif tag in "TRXL":
            if tag in one:
                raise Refusal(k, f"a second {tag} line; the plan has one", "duplicate_declaration")
            if tag == "X" and not re.search(r"\d", body):
                raise Refusal(k, "the example has no values; work its numbers out on the X line", "unworked_example")
            if tag == "L":
                from . import cast as cast_  # a look line in the bar form names a look, or nothing can read it
                if why := cast_.unknown(body):
                    raise Refusal(k, why, "unknown_look")
            one[tag] = body
        elif tag == "C":
            f = [x.strip() for x in body.split("|")]
            if len(f) != 5:
                raise Refusal(k, "a cast line is: id | what it stands for | parts | poses | size", "no_form")
            cid, parts, poses = f[0], _list(f[2]), _list(f[3])
            if not re.fullmatch(NAME, cid):
                raise Refusal(k, f"cast id {cid!r} must be lower_snake", "malformed_name")
            word_id(k, cid)
            if cid in cast or cid in code:
                raise Refusal(k, f"{cid!r} is declared twice", "duplicate_declaration")
            if not parts or not poses:
                raise Refusal(k, f"{cid} needs at least one part and one pose", "empty_declaration")
            for name in parts + poses:
                if not re.fullmatch(NAME, name) or name in RESERVED:
                    raise Refusal(k, f"{name!r}: parts and poses are lower_snake and not {sorted(RESERVED)}", "malformed_name")
            if set(parts) & set(poses):
                raise Refusal(k, f"{sorted(set(parts) & set(poses))} is both a part and a pose of {cid}", "part_pose_clash")
            if f[4] not in SIZES:
                raise Refusal(k, f"size {f[4]!r} is not one of {', '.join(SIZES)}", "unknown_size")
            member_cand = Member(cid, f[1], parts, poses, f[4])
            phrases = _quoted_phrases(f[1])
            if not on_disk and len(phrases) > 1:
                c_refusals.append(
                    Refusal(
                        k,
                        f"`{cid}` quotes {len(phrases)} phrases: quote only the words the member itself always "
                        f"shows (its name or text); what its parts hold is written by the chapters as values, "
                        f"e.g. `> {cid}.{parts[0]} ({phrases[0]})`, and belongs in the X line.",
                        "too_many_quotes",
                    )
                )
            elif text_min is not None:
                from .pictures import stage as stage_
                if text_min > stage_.TEXT_MIN and phrases:
                    standing = phrases[0]
                    raised = stage_.size_for_words(f[4], standing, text_min)
                    if raised is None:
                        max_chars = stage_.max_standing_chars(text_min)
                        raise Refusal(
                            k,
                            f"{cid}'s standing words {standing!r} ({len(standing)} characters) are too long "
                            f"to fit at {text_min} px in any size class: at most {max_chars} characters",
                            "unreadable_text",
                        )
                    member_cand = Member(cid, f[1], parts, poses, raised)
            if not on_disk and not phrases:
                if (wpart := next((p for p in parts if words_part(p)), None)) is not None:
                    c_refusals.append(
                        Refusal(
                            k,
                            f'`{cid}` has a part `{wpart}` and quotes no words: write them in its description, '
                            f'e.g. `the {cid} "fix flat tyre"`, or rename the part if it holds none.',
                            "unquoted_words",
                        )
                    )
            cast[cid] = member_cand
        elif tag == "K":
            m = re.fullmatch(rf"({NAME}) (\S+)", body)
            if not m:
                raise Refusal(k, "a code line is: K id language, then the code, each line indented by one space", "no_form")
            word_id(k, m[1])
            if m[1] in cast or m[1] in code:
                raise Refusal(k, f"{m[1]!r} is declared twice", "duplicate_declaration")
            body_lines = []
            while i < len(lines) and (lines[i].startswith(" ") or not lines[i].strip()  # a blank line inside code
                                      and i + 1 < len(lines) and lines[i + 1].startswith(" ")):
                body_lines.append(lines[i][1:].rstrip())
                i += 1
            while body_lines and not body_lines[-1].strip():
                body_lines.pop()
            if not body_lines:
                raise Refusal(k, f"code block {m[1]} has no lines; indent each by one space", "empty_declaration")
            code[m[1]] = Code(m[1], m[2], tuple(body_lines))
        elif tag == "W":
            from . import screens as screens_
            f = [x.strip() for x in body.split("|")]
            if len(f) != 3:
                raise Refusal(k, "a screen line is: W id | what it stands for | windows, browser or excel, "
                                 "then its lines, each indented by one space", "no_form")
            if not re.fullmatch(NAME, f[0]):
                raise Refusal(k, f"screen id {f[0]!r} must be lower_snake", "malformed_name")
            word_id(k, f[0])
            if f[0] in cast or f[0] in code:
                raise Refusal(k, f"{f[0]!r} is declared twice", "duplicate_declaration")
            body_lines = []
            while i < len(lines) and lines[i].startswith(" "):
                if lines[i].strip():
                    body_lines.append(lines[i].strip())
                i += 1
            screen = screens_.parse(f[0], f[2], body_lines, k)
            screens[f[0]] = screen
            cast[f[0]] = Member(f[0], f[1], screen.parts, ("shown",), "screen")
        elif tag == "F":
            from . import figure, scene as scene_mod
            f = [x.strip() for x in body.split("|")]
            if len(f) != 2 or not f[1]:
                raise Refusal(k, "a figure line is: F id | what it stands for; its drawing is cast/<id>.svg or cast/<id>.py", "no_form")
            if not re.fullmatch(NAME, f[0]):
                raise Refusal(k, f"figure id {f[0]!r} must be lower_snake", "malformed_name")
            word_id(k, f[0])
            if f[0] in cast or f[0] in code or f[0] in figures:
                raise Refusal(k, f"{f[0]!r} is declared twice", "duplicate_declaration")
            drawing_map = drawings or {}
            scene_map = scenes or {}
            in_svg = f[0] in drawing_map
            in_py = f[0] in scene_map
            if in_svg and in_py:
                raise Refusal(
                    k,
                    f"figure {f[0]} has both cast/{f[0]}.svg and cast/{f[0]}.py; keep one",
                    "duplicate_declaration",
                )
            if not in_svg and not in_py:
                raise Refusal(k, f"figure {f[0]} has no drawing: write it as cast/{f[0]}.svg in the film's folder", "missing_diagram_file")
            from . import cast as cast_  # the film's look, when the plan has said it, so colours are read in it
            look = cast_.look(Plan(one["T"], "", "", one["L"], {}, {}, ())) if "T" in one and "L" in one else None
            if in_py:
                figures[f[0]] = figure.from_scene(scene_mod.parse(f[0], f[1], scene_map[f[0]], look))
            else:
                figures[f[0]] = figure.parse(
                    f[0], f[1], drawing_map[f[0]], look, text_min=text_min, strict_craft=strict_craft,
                )
        else:
            m = re.fullmatch(r"(\d+) (.*)", body)
            f = [x.strip() for x in m[2].split("|")] if m is not None else []
            if m is None or len(f) != 4 or not f[2].startswith("opens:") or not f[3].startswith("closes:"):
                raise Refusal(k, "a chapter line is: H n point | terms | opens: … | closes: …", "no_form")
            if int(m[1]) != len(heads) + 1:
                raise Refusal(k, f"chapter {m[1]} is out of order; expected {len(heads) + 1}", "chapter_out_of_order")
            terms = _list(f[1])
            for t in terms:
                if t.lower() in owner:
                    raise Refusal(k, f"term {t!r} already belongs to chapter {owner[t.lower()]}; a term has one chapter", "duplicate_term")
                owner[t.lower()] = len(heads) + 1
            heads.append(Head(len(heads) + 1, f[0], terms, f[2][6:].strip(), f[3][7:].strip()))
    for tag, what in zip("TRXL", ("title", "rule", "example", "look")):
        if tag not in one:
            raise Refusal(len(lines), f"no {tag} line: the plan needs its {what}", "missing_plan_line")
    drawn = len(cast) - len(screens) + len(code)
    has_procedural = any(fig.scene is not None for fig in figures.values())
    min_cast = 1 if has_procedural else CAST_SIZE[0]
    if len(cast) + len(code) + len(figures) < min_cast:
        raise Refusal(len(lines), f"{len(cast) + len(code) + len(figures)} cast members, code blocks"
                                  f"{', screens and figures' if figures else ' and screens'} in all; "
                                  f"a film has at least {min_cast}", "too_few_members")
    if drawn > CAST_SIZE[1]:
        raise Refusal(len(lines), f"{drawn} drawn cast members and code blocks (its {len(screens)} screens counted "
                                  f"apart); a film has at most {CAST_SIZE[1]}", "too_many_members")
    if len(screens) > MOST_WINDOWS:
        raise Refusal(len(lines), f"{len(screens)} screens; a film has at most {MOST_WINDOWS}", "too_many_members")
    terms = [t for h in heads for t in h.terms]
    for a in terms:
        for b in terms:
            if a != b and _uses(b, a):
                raise Refusal(len(lines), f"term {a!r} is inside term {b!r}: a chapter saying {b!r} would use "
                                          f"{a!r} too; keep one, or name one another way", "nested_term")
    if len(heads) != chapters:
        raise Refusal(len(lines), f"{len(heads)} H lines; this film has {chapters} chapter(s), one H line each", "wrong_chapter_count")
    if c_refusals:
        raise Refusal.combine(c_refusals)
    return Plan(one["T"], one["R"], one["X"], one["L"], cast, code, tuple(heads), screens, figures, tuple(one.get("E", ())))


def _change(body: str, plan: Plan, words: tuple[str, ...], fail: Callable[[str, str], NoReturn]) -> Direction:
    cue: direction.Cue = None
    m = re.search(r"\s@(\S+?)(?:#(\d+))?$", body)
    if m:
        body = body[:m.start()].rstrip()
        hits = [j for j, w in enumerate(words) if _same(w, m[1])]
        nth = int(m[2] or 1)
        nth = 1 if nth > 1 and len(hits) == 1 else nth  # #2 of a word said once can only mean that once
        if not 1 <= nth <= len(hits):
            fail("cue_not_in_sentence", f"@{m[1]}{'#' + m[2] if m[2] else ''}: the sentence has {len(hits) or 'no'} "
                 f"word{'s' if len(hits) != 1 else ''} {m[1]!r}; name one of its words")
        cue = hits[nth - 1]
    if body == "hold":
        return Hold(cue=cue)
    if body.split(".", 1)[0] in plan.figures:
        from . import figure
        return figure.change(body, plan.figures[body.split(".", 1)[0]], cue, fail)

    def member(who: str) -> InstanceName:
        """who as declared. A writer shortens key_tag to tag: an unknown id is read as the one member whose id
        it begins or ends (between underscores), and refused when none or several are."""
        base, sep, name = who.partition(":")
        ids = [*plan.cast, *plan.code]
        hit = [base] if base in ids else [i for i in ids if base in (i.split("_")[0], i.split("_")[-1])]
        if len(hit) != 1:
            fail("unknown_member", f"{base!r} is not in the plan; the cast is {', '.join(ids + list(plan.figures))}")
        return InstanceName(MemberId(hit[0]), name if sep else None)

    if m := re.fullmatch(rf"({WHO}) -> (home|{WHO}(?:\.{NAME})?)", body):
        who = member(m[1])
        raw_to = m[2]
        to: Target | Home
        if raw_to == "home":
            to = Home()
        else:
            host_raw, _, part_raw = raw_to.partition(".")
            host = member(host_raw)
            if host == who:
                fail("move_into_itself", f"{who} cannot move into itself")
            parts = plan.cast[host.member].parts if host.member in plan.cast else ()
            if part_raw and part_raw not in parts:
                fail("unknown_part", f"{host.member} has no part {part_raw!r}; its parts are {', '.join(parts) or 'none'}")
            to = Target(host, PartName(part_raw) if part_raw else None)
        return Move(who, to, cue=cue)
    if m := re.fullmatch(rf"({WHO}) -- ({WHO})", body):
        return Link(member(m[1]), member(m[2]), cue=cue)
    m = re.fullmatch(rf"({WHO})\.({NAME})(?: (\d+(?:-\d+)?))?(?: \((.*)\))?", body)
    if not m:
        fail("no_form", "a change is: id.pose, id.pose (value), id -> other.part, id -> home, a -- b, id.exit, "
             "code.type 1-3, code.mark 2 or hold, then optionally @word")
    who, verb = member(m[1]), m[2]
    base = who.member
    if verb in ("exit", "type", "mark") and m[4] is not None or verb == "exit" and m[3]:
        fail("wrong_arguments", f"{base}.{verb} takes {'nothing after it' if verb == 'exit' else 'line numbers only'}")
    if verb == "exit":
        return Exit(who, cue=cue)
    if verb in ("type", "mark"):
        if base not in plan.code:
            fail("wrong_target_kind", f"{base} is not a code block; only K blocks {verb}")
        span = m[3] or ""
        a, _, b = span.partition("-")
        n = len(plan.code[base].lines)
        if not a or (verb == "mark" and b) or not 1 <= int(a) <= int(b or a) <= n:
            fail("line_out_of_range", f"{base}.{verb} needs {'a line range like 1-3' if verb == 'type' else 'one line number'} within 1-{n}")
        first, last = int(a), int(b or a)
        if verb == "type":
            return Type(who, first, last, span, cue=cue)
        return Mark(who, first, span, cue=cue)
    if base in plan.code:
        fail("wrong_target_kind", f"{base} is a code block: it can type, mark, exit, move or link, and has no poses")
    member_ = plan.cast[base]
    if verb not in member_.poses and verb not in member_.parts:
        fail("unknown_pose", f"{base} has no pose or part {verb!r}; its poses are {', '.join(member_.poses)}, "
             f"its parts {', '.join(member_.parts)}")
    value, most = m[4] or "", SCREEN_VALUE if base in plan.screens else MOST_VALUE
    if (
        value
        and base not in plan.screens
        and who.name is None
        and redundant_value(value, standing_name(member_))
    ):
        if verb in member_.poses:
            value = ""
        else:
            value = " ".join(value.split())
    if m[3] or len(value) > most:  # a long value on a drawing, even one the plan wrote: say what to do instead
        fail("value_too_long", f"the value ({value or m[3]}) must be in brackets and at most {most} characters" + (
            "" if m[3] else f", even where the plan writes it longer: show a shorter form of it on {base}" +
            (f", and the whole of it typed into a part of {', '.join(plan.screens)} (up to {SCREEN_VALUE})"
             if plan.screens and base not in plan.screens else "")))
    if verb in member_.poses:
        return Pose(who, PoseName(verb), value, cue=cue)
    return Light(who, PartName(verb), value, cue=cue)


def _who(d: Direction) -> tuple[InstanceName, ...]:
    """The stage instances a direction names (none for a hold or a diagram's direction)."""
    match d:
        case Pose(who=who) | Light(who=who) | Exit(who=who) | Type(who=who) | Mark(who=who):
            return (who,)
        case Move(who=who, to=to):
            match to:
                case Home():
                    return (who,)
                case Target(host=host):
                    return (who, host)
                case _ as never:
                    assert_never(never)
        case Link(who=who, other=other):
            return (who, other)
        case (Hold() | Show() | Hide() | Dim() | LightInDiagram() | Draw()
              | MoveInDiagram() | Tint() | Write() | SceneCue()):
            return ()
        case _ as never:
            assert_never(never)


def _is_hold(d: Direction) -> bool:
    """Whether a direction is a hold."""
    match d:
        case Hold():
            return True
        case (Pose() | Light() | Move() | Link() | Exit() | Type() | Mark()
              | Show() | Hide() | Dim() | LightInDiagram() | Draw()
              | MoveInDiagram() | Tint() | Write() | SceneCue()):
            return False
        case _ as never:
            assert_never(never)


def _beat_owner(d: Direction) -> tuple[str, str] | None:
    """(beat kind, subject name) for a non-hold direction: ("stage", member) or (diagram, diagram); None for Hold."""
    match d:
        case (Pose(who=who) | Light(who=who) | Move(who=who) | Link(who=who)
              | Exit(who=who) | Type(who=who) | Mark(who=who)):
            return ("stage", who.member)
        case Hold():
            return None
        case (Show(diagram=diagram) | Hide(diagram=diagram) | Dim(diagram=diagram)
              | LightInDiagram(diagram=diagram) | Draw(diagram=diagram)
              | MoveInDiagram(diagram=diagram) | Tint(diagram=diagram) | Write(diagram=diagram)
              | SceneCue(diagram=diagram)):
            return (diagram, diagram)
        case _ as never:
            assert_never(never)


def _named_in(d: Direction) -> tuple[str, ...]:
    """The declared member, code block or diagram ids a direction names."""
    match d:
        case Pose(who=who) | Light(who=who) | Exit(who=who) | Type(who=who) | Mark(who=who):
            return (who.member,)
        case Move(who=who, to=to):
            match to:
                case Home():
                    return (who.member,)
                case Target(host=host):
                    return (who.member, host.member)
                case _ as never:
                    assert_never(never)
        case Link(who=who, other=other):
            return (who.member, other.member)
        case Hold():
            return ()
        case (Show(diagram=diagram) | Hide(diagram=diagram) | Dim(diagram=diagram)
              | LightInDiagram(diagram=diagram) | Draw(diagram=diagram)
              | MoveInDiagram(diagram=diagram) | Tint(diagram=diagram) | Write(diagram=diagram)
              | SceneCue(diagram=diagram)):
            return (diagram,)
        case _ as never:
            assert_never(never)


def _still(
    d: Direction,
    plan: Plan,
    shown: dict[InstanceName, tuple[PoseName, str]],
    lit: set[InstanceName],
) -> bool:
    """True for a pose the member already shows while the last sentence already lit it: nothing on screen
    would move, so the change is dropped (and a sentence left with none is a hold). After another member
    was lit, the same pose still moves the light. A member comes on in its plan's first pose unless a pose
    brings it on."""
    match d:
        case Exit(who=who):
            shown.pop(who, None)
            return False
        case Pose(who=who, pose=pose, value=value):
            if shown.get(who) == (pose, value) and who in lit:
                return True
            shown[who] = (pose, value)
        case (Light() | Move() | Link() | Type() | Mark() | Hold()
              | Show() | Hide() | Dim() | LightInDiagram() | Draw()
              | MoveInDiagram() | Tint() | Write() | SceneCue()):
            pass
        case _ as never:
            assert_never(never)
    for who in _who(d):
        if who.member in plan.cast:
            shown.setdefault(who, (PoseName(plan.cast[who.member].poses[0]), ""))
    return False


@dataclass
class _Pending:
    """A sentence being read inside `parse_chapter`, with its directions and line numbers."""
    line: int
    text: str
    words: tuple[str, ...]
    introduces: tuple[str, ...]
    changes: list[Direction]
    seen: int = 0
    dropped: int = 0
    where: list[int] = field(default_factory=list)


def parse_chapter(text: str, plan: Plan, n: int, request: str = "", idle: bool = True,
                  excuse: frozenset[str] = frozenset(), pace: float = 1.0, on_disk: bool = False,
                  *, text_min: int | None = None, lenient: bool = False,
                  check_word_count: bool = True,
                  figure_states: Mapping[str, FigureState] | None = None) -> Chapter:
    """Chapter n checked against its plan, or a Refusal naming every line refused, for one repair. With the
    request, a one-chapter film must name it (check_request); a longer film is checked once all are in. A
    one-chapter film uses every member (check_cast); `idle=False` leaves that to the writer's caller, which
    leaves the idle members out of the plan instead (trimmed). `excuse`: names of figure parts not drawn yet
    (figure.stubbed); what a figure shows is checked without the faults that name them, which are checked once
    they are drawn, and every other fault is the chapter's. `pace`: voice speed relative to the local voice
    when writing; `on_disk`: read a chapter already on disk without refusing on chapter or beat word counts
    (`lint.chapter_words` reports out-of-range counts); `check_word_count`: when False (scoped note path),
    skip `wrong_word_count` and `beat_too_long` while keeping all other checks; `lenient`: accept a
    syntactically valid, stageable refused chapter without raising soft editorial refusals."""
    (lo_words, hi_words), (prompt_lo, prompt_hi), beat_limit = (
        (DISK_WORDS, DISK_WORDS, MOST_BEAT) if on_disk else word_limits(pace)
    )
    head = plan.heads[n - 1]
    mine = {t.lower(): t for t in head.terms}
    later = {t.lower(): h.n for h in plan.heads[n:] for t in h.terms}
    beats: list[str] = []
    sentences: list[Sentence] = []
    marked: dict[str, int] = {}
    refusals: list[Refusal] = []
    beat_lines: list[int] = []
    shown: dict[InstanceName, tuple[PoseName, str]] = {}  # instance -> (pose, value) it shows now, once it is on screen in this chapter
    pending: _Pending | None = None
    skip = False  # that sentence was refused, so its changes are not read
    figs: list[str] = []  # per beat its figure
    cards: list[tuple[int, str, int]] = []  # (beat, text, line)
    continues: list[str] = []  # figure ids continued from earlier chapters via `F <id> continue`
    continue_lines: dict[str, int] = {}
    carded = False
    said_at: list[list[int]] = []  # per sentence its lines
    lines = text.splitlines()

    def close() -> None:
        if pending:
            said_at.append(pending.where or [pending.line])
            if not pending.seen:
                if lenient:
                    pending.changes.append(Hold())
                else:
                    refusals.append(Refusal(pending.line, "a sentence needs a '>' line after it; write '> hold' if nothing changes", "missing_direction"))
            elif not pending.changes and pending.dropped == pending.seen:  # every change was one the picture already showed
                pending.changes.append(Hold())
                if pending.introduces and not lenient:
                    refusals.append(Refusal(pending.line, f"the sentence that introduces {pending.introduces[0]!r} changes nothing on screen: "
                                                          "its member already shows that; give it another pose or value, or point at a part", "unshown_term"))
            sentences.append(Sentence(pending.text, pending.words, pending.introduces, tuple(pending.changes), len(beats) - 1))
            if not lenient and len(sentences) > 1 and all(s.changes and _is_hold(s.changes[0]) for s in sentences[-2:]):
                refusals.append(Refusal(pending.line, "a second hold in a row leaves the picture still under two sentences; "
                                                      "change something on screen", "frozen"))

    def long_beat() -> None:
        here = [s for s in sentences if s.beat == len(beats) - 1]
        instances = {w for s in here for c in s.changes for w in _who(c)}
        shown_screens = {w.member for w in instances if w.member in plan.screens}
        drawn = sorted(str(w) for w in instances if w.member not in plan.screens)
        if beats and shown_screens and len(drawn) > MOST_BESIDE:
            refusals.append(Refusal(beat_lines[-1], f"this beat shows {', '.join(sorted(shown_screens))} beside {len(drawn)} drawn "
                                                    f"members and code blocks ({', '.join(drawn)}); beside a screen a beat "
                                                    f"names at most {MOST_BESIDE}, so the screen can be read: give the "
                                                    "others a beat of their own", "overfull"))
        if beats and len(shown_screens) > MOST_SCREENS:
            refusals.append(Refusal(beat_lines[-1], f"this beat shows {len(shown_screens)} screens ({', '.join(sorted(shown_screens))}); "
                                                    f"a beat shows at most {MOST_SCREENS}, so each can be read: "
                                                    "split it, one screen's work to a beat", "overfull"))
        said = sum(len(s.words) for s in here)
        if beats and said > beat_limit and check_word_count and not on_disk:
            refusals.append(Refusal(beat_lines[-1], f"this beat says {said} words; a beat has at most {beat_limit}: "
                                                    "split it with a new B line", "beat_too_long"))

    def card_problem(body: str, k: int) -> None:
        from . import figure, screens
        if len(body.split()) > figure.CARD_WORDS:
            raise Refusal(k, f"a card of {len(body.split())} words; a card is a heading of at most {figure.CARD_WORDS}, "
                             "read in two seconds without a voice", "title_card_too_long")
        if gone := figure.missing(body, "Geist"):
            raise Refusal(k, f"{gone!r} is not in Geist, so the card would show a box: write it in letters", "missing_glyph")
        if (w := screens.advance(body, figure.CARD_FONT)) > figure.CARD_WIDTH:
            raise Refusal(k, f"the card is {w:.0f} px wide at {figure.CARD_FONT} px; one line fits in "
                             f"{figure.CARD_WIDTH:.0f}: shorten it", "title_card_too_long")

    for k, raw in enumerate(lines, 1):
        line = raw.rstrip()
        if not line.strip() or skip and line.startswith(">"):
            continue
        tag, body = line[0], line[2:].strip()

        def fail(id: str, why: str) -> NoReturn:
            raise Refusal(k, why, id)

        try:
            if line[1:2] != " " or tag not in "BS>TF" or not body:
                fail("no_form", "every line is B, S, >, T or F then a space and its content")
            if tag == "F":
                if beats or cards or pending:
                    fail("misplaced_line", "F <id> continue comes at the top of a chapter, before any beat or card")
                m_cont = re.fullmatch(rf"({NAME})\s+continue", body)
                if not m_cont:
                    fail("no_form", "a chapter figure continuity line is: F <id> continue")
                fid_cont = m_cont[1]
                if fid_cont not in plan.figures:
                    fail("unknown_member", f"{fid_cont!r} is not a figure in the plan; the figures are {', '.join(plan.figures) or 'none'}")
                if n == 1:
                    fail("misplaced_line", f"chapter 1 has no previous chapter to continue figure {fid_cont!r} from")
                if fid_cont in continues:
                    fail("duplicate_declaration", f"figure {fid_cont!r} is already continued in this chapter")
                continues.append(fid_cont)
                continue_lines[fid_cont] = k
            elif tag == "T":
                close()
                pending, skip, carded = None, False, True
                if beats and (not sentences or sentences[-1].beat != len(beats) - 1):
                    fail("misplaced_line", "a card comes after a beat's sentences, or before the first beat")
                if cards and cards[-1][0] == len(beats):
                    fail("misplaced_line", "a second card in a row; one card stands between two beats")
                cards.append((len(beats), body, k))
                if not lenient:
                    card_problem(body, k)
            elif tag == "B":
                close()
                long_beat()
                pending, skip, carded = None, False, False
                if beats and (not sentences or sentences[-1].beat != len(beats) - 1):
                    fail("empty_beat", "the beat before this one has no sentences")
                beats.append(body)
                beat_lines.append(k)
                m_bf = re.search(rf"\|\s*F\s+({NAME})\s*$", body)
                b_fig = m_bf[1] if (m_bf and m_bf[1] in plan.figures and plan.figures[m_bf[1]].scene is not None) else ""
                figs.append(b_fig)
            elif tag == "S":
                close()
                pending, skip = None, True
                if not beats or carded:
                    fail("misplaced_line", "a sentence comes after its B line" + (" (a card stands between beats)" if carded else ""))
                intro: list[str] = []
                for t in re.findall(r"\*([^*]+)\*", body):
                    low = t.lower()
                    term = mine.get(low) or mine.get(low.removesuffix("es")) or mine.get(low.removesuffix("s"))
                    if term is None:
                        if lenient:
                            continue
                        other = next((h.n for h in plan.heads for x in h.terms if x.lower() == low), None)
                        fail("wrong_term_mark", (f"*{t}* belongs to chapter {other}" if other is not None else f"*{t}* is not a term of the plan") +
                             f"; chapter {n} introduces only {', '.join(head.terms) or 'nothing'}: unmark it")
                    if term.lower() in marked:
                        if lenient:
                            continue
                        fail("duplicate_term", f"*{t}* was already introduced on line {marked[term.lower()]}")
                    marked[term.lower()] = k
                    intro.append(term)
                said = unmarked(body)
                if "*" in said:
                    if lenient:
                        said = said.replace("*", "")
                    else:
                        fail("unmatched_star", "a term mark is *term*, with a star on each side")
                words = split_words(said)
                if not lenient:
                    rest = said  # what the voice rules below read: a long number gets its own reason, and only that one
                    for num in re.findall(r"\d[\d\s.,:/-]*\d", said):
                        if not re.fullmatch(r"\d+(?:\.\d+){2,}", num.strip()) and _said_digits(num.strip()) >= LONG_NUMBER:
                            fail("unsayable", f"{num.strip()!r} is a long number, and reading it aloud takes seconds: name what it is "
                                 "(the order number, the account) and let the picture show the digits")
                            rest = rest.replace(num, " ")
                    if len(words) > MOST_WORDS:
                        fail("sentence_too_long", f"{len(words)} words; a sentence has at most {MOST_WORDS}: split it")
                    if bad := [f"the voice cannot say {f} (it says {s}): write {w}" for p, (f, s, w) in UNSAID.items()
                               if re.search(p, rest)]:
                        fail("unsayable", "; ".join(bad))
                    for t in [*mine, *later]:
                        if _uses(said, t) and t not in marked:
                            fail("early_term", f"{t!r} belongs to chapter {later[t]}; say it another way here" if t in later else
                                 f"{t!r} is used before it is introduced; mark the sentence that introduces it as *{mine[t]}*")
                pending, skip = _Pending(k, said, words, tuple(intro), []), False
            else:
                if not pending:
                    fail("misplaced_line", "a '>' line comes after its sentence")
                pending.seen += 1
                fid = body.split(".", 1)[0] if body.split(".", 1)[0] in plan.figures else ""
                active_fid = fid or (figs[-1] if figs[-1] in plan.figures else "")
                is_proc = bool(active_fid and plan.figures[active_fid].scene is not None)
                most = SCENE_CHANGES if is_proc else (FIGURE_CHANGES if fid or figs[-1] not in ("", "stage") else MOST_CHANGES)
                if not lenient and len(pending.changes) == most:
                    fail("too_many_directions", f"a {'fourth' if most == 3 else 'third' if most == 2 else str(most + 1) + 'th'} change in one sentence; at most {most}"
                         f"{' in a figure beat' if most != MOST_CHANGES else ''}: give it a sentence of its own")
                c = _change(body, plan, pending.words, fail)
                if (owner := _beat_owner(c)) is not None:
                    kind, subject = owner
                    if figs[-1] and figs[-1] != kind:
                        fail("mixed_beat", f"this beat shows {'the figure ' + figs[-1] if figs[-1] != 'stage' else 'the stage'}: a "
                             "beat that names a figure shows the figure and nothing else; give "
                             f"{subject} a beat of its own")
                    figs[-1] = kind
                pending.where.append(k)
                if _still(c, plan, shown, {w for x in (sentences[-1].changes if sentences else ()) for w in _who(x)}):
                    pending.dropped += 1
                    continue
                if _is_hold(c) and pending.changes or pending.changes and _is_hold(pending.changes[0]):
                    if lenient:
                        if _is_hold(c):
                            continue
                        pending.changes = [x for x in pending.changes if not _is_hold(x)]
                    else:
                        fail("hold_not_alone", "hold means nothing changes; it stands alone")
                if not lenient and _is_hold(c) and pending.introduces:
                    fail("unshown_term", f"the sentence that introduces {pending.introduces[0]!r} shows nothing; the picture shows a term as it is said")
                pending.changes.append(c)
        except Refusal as r:
            if lenient:
                raise
            refusals.append(r)
    close()
    long_beat()
    end = len(lines)
    if not sentences:
        raise Refusal(end, "the chapter has no sentences", "empty_beat")
    if lenient:
        beat_figs_lenient = tuple("" if f == "stage" else f for f in figs)
        return Chapter(
            n,
            tuple(beats),
            tuple(sentences),
            beat_figs_lenient if any(beat_figs_lenient) else (),
            tuple((b, t) for b, t, _ in cards),
            tuple(continues),
        )
    if not BEATS[0] <= len(beats) <= BEATS[1]:
        refusals.append(Refusal(1, f"{len(beats)} beats; a chapter has {BEATS[0]} to {BEATS[1]}, each one idea "
                                   "ending in a rest: start each with its own B line", "wrong_beat_count"))
    if sentences[-1].beat != len(beats) - 1:
        refusals.append(Refusal(end, "the last beat has no sentences", "empty_beat"))
    for t in mine:
        if t not in marked:
            refusals.append(Refusal(end, f"chapter {n} introduces {mine[t]!r} but no sentence marks it as *{mine[t]}*", "unmarked_term"))
    count = sum(len(s.words) for s in sentences)
    if check_word_count and not on_disk and not lo_words <= count <= hi_words:
        refusals.append(Refusal(end, f"{count} spoken words; a chapter is a minute, {prompt_lo} to {prompt_hi} words: "
                                     f"{'add' if count < lo_words else 'cut'} a sentence or two", "wrong_word_count"))
    beat_figs = tuple("" if f == "stage" else f for f in figs)
    intro_at = {t.lower(): k for k, s in enumerate(sentences) for t in s.introduces}
    for b, text_, k in cards:  # a card is on screen before the sentences of the beat it comes before
        first = next((j for j, s in enumerate(sentences) if s.beat >= b), len(sentences))
        for t in [*later, *(t for t, j in intro_at.items() if j >= first)]:
            if _uses(text_, t):
                refusals.append(Refusal(k, f"the card shows {t!r} before the sentence that introduces it; say it "
                                           "another way, or put the card after that sentence's beat", "early_term"))
    for fid_cont in continues:
        if fid_cont not in beat_figs:
            refusals.append(Refusal(
                continue_lines[fid_cont],
                f"figure {fid_cont!r} is continued in this chapter but no beat uses it",
                "unused_member",
            ))
    if any(beat_figs) and not refusals:
        from . import figure
        skip_figs = frozenset(continues) if (on_disk and figure_states is None and continues) else frozenset()
        refusals += [
            r for r in figure.check_chapter(
                plan, beat_figs, sentences, said_at, beat_lines, intro_at, set(later),
                text_min=text_min, initial_states=figure_states, skip_figures=skip_figs,
            )
            if not any(re.search(rf"\b{re.escape(x)}\b", r.reason) for x in excuse)
        ]
    chapter = Chapter(n, tuple(beats), tuple(sentences), beat_figs if any(beat_figs) else (),
                      tuple((b, t) for b, t, _ in cards), tuple(continues))
    if len(plan.heads) == 1:  # with more chapters, the film is checked once all are in (check_cast)
        try:
            if idle:
                check_cast(plan, [named(chapter)])
        except Refusal as r:
            refusals.append(Refusal(end, r.reason, r.id))
        try:
            check_request(request, [chapter])
        except Refusal as r:
            refusals.append(Refusal(1, r.reason, r.id))
    if refusals:
        refusals.sort(key=lambda r: r.line)
        raise Refusal.combine(refusals)
    return chapter


def named(chapter: Chapter) -> set[str]:
    """The cast members, code blocks and diagrams a chapter's directions name."""
    return {m for s in chapter.sentences for d in s.changes for m in _named_in(d)}


def check_cast(plan: Plan, used: list[set[str]]) -> None:
    """Every declared member is used by some chapter (`named` of each), or a Refusal."""
    idle = [m for m in [*plan.cast, *plan.code, *plan.figures] if not any(m in u for u in used)]
    if idle:
        raise Refusal(0, f"no chapter uses {', '.join(idle)}; use each cast member or leave it out of the plan", "unused_member")


def trimmed(plan: Plan, used: list[set[str]], *, text_min: int | None = None) -> Plan:
    """The plan without the members no chapter uses (`named` of each), as plan.txt will read it back. A member
    the chapters told their story without costs a drawing nobody sees; sending the writer back to fit it in
    costs a turn and a sentence that serves the plan, not the film. When what is left is no plan (too few
    members), check_cast's Refusal, so the writer uses them after all."""
    idle = {m for m in [*plan.cast, *plan.code, *plan.figures] if not any(m in u for u in used)}
    if not idle:
        return plan
    pictured = " ".join(f"{h.point} {h.opens} {h.closes}" for h in plan.heads)
    if named_there := sorted(m for m in idle if re.search(rf"(?<!\w){re.escape(m)}(?!\w)", pictured)):
        # an H line names it by id (a closing picture holds it): left out, the plan would speak of what it no
        # longer declares, and a redo or a polisher would read that picture; so the writer uses it, as before
        raise Refusal(0, f"no chapter uses {', '.join(sorted(idle))}; use each cast member or leave it out of the plan "
                         f"(the plan's H line names {', '.join(named_there)}, so the film needs it)", "unused_member")
    keep = lambda d: {k: v for k, v in d.items() if k not in idle}
    left = Plan(plan.title, plan.rule, plan.example, plan.look, keep(plan.cast), keep(plan.code), plan.heads,
                keep(plan.screens), keep(plan.figures), plan.ways)
    try:
        return parse_plan(plan_text(left), len(plan.heads), {f.id: f.source for f in left.figures.values()}, text_min=text_min, on_disk=True)
    except Refusal:
        check_cast(plan, used)
        raise


def left_out(plan: Plan, left: Plan) -> list[str]:
    """The members, code blocks and figures `plan` declares and `left` (its trimmed form) does not."""
    ids = lambda p: set(p.cast) | set(p.code) | set(p.figures)
    return sorted(ids(plan) - ids(left))


def plan_text(plan: Plan) -> str:
    """The plan written back in its own format: what a chapter writer reads."""
    out = [f"T {plan.title}", f"R {plan.rule}", f"X {plan.example}", f"L {plan.look}"]
    out += [f"E {', '.join(plan.ways)}"] if plan.ways else []
    out += [f"C {m.id} | {m.stands_for} | {', '.join(m.parts)} | {', '.join(m.poses)} | {m.size}"
            for m in plan.cast.values() if m.id not in plan.screens]
    for sc in plan.screens.values():
        out += [f"W {sc.id} | {plan.cast[sc.id].stands_for} | {sc.app}", *(" " + x for x in sc.source)]
    for c in plan.code.values():
        out += [f"K {c.id} {c.language}", *(" " + x for x in c.lines)]
    out += [f"F {f.id} | {f.stands_for}" for f in plan.figures.values()]
    out += [f"H {h.n} {h.point} | {', '.join(h.terms)} | opens: {h.opens} | closes: {h.closes}" for h in plan.heads]
    return "\n".join(out) + "\n"
