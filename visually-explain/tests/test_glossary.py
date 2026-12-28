"""Tests for visually-explain/glossary.toml, GLOSSARY.md, script/glossary, and prompt vocabulary."""
from __future__ import annotations

import asyncio
import dataclasses
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from film import cast, direction, final, folder, make, qc, story, taste, writers
from film.pictures import stage

ROOT: Path = Path(__file__).resolve().parent.parent
GLOSSARY_TOML: Path = ROOT / "glossary.toml"
GLOSSARY_MD: Path = ROOT / "GLOSSARY.md"
GLOSSARY_SCRIPT: Path = ROOT / "script" / "glossary"
PROMPTS_DIR: Path = ROOT / "film" / "prompts"

PROMPT_NAMES: tuple[str, ...] = (
    "plan",
    "chapter",
    "sentences",
    "drawing",
    "figure",
    "qc",
    "premise",
    "spines",
    "sketch",
    "repair",
    "judge",
    "detail",
    "teachback",
    "chronology",
)

# Literal tokens of the notation, output schema, or SVG syntax that code reads directly,
# scoped to the specific prompt(s) where each token is justified.
# Every entry MUST match an exact token form (never a bare retired word) and name the code that reads it.
ALLOW_NOTATION_TOKENS: dict[str, dict[str, str]] = {
    "plan": {
        r"\bone of paper, night, cut or words\b": "L-line look tokens ('paper', 'words') read by film/cast.py:444-477 (DIRECTIONS, LOOKS) and film/story.py:411-415",
        r"^- paper:": "L-line look token 'paper' read by film/cast.py:452,477 (DIRECTIONS, LOOKS) and film/story.py:411-415",
        r"^- words:": "L-line look token 'words' read by film/cast.py:445,477 (DIRECTIONS, LOOKS) and film/story.py:411-415",
        r"^L words \|": "L-line look token 'words' in sample plan, read by film/cast.py:445,477 and film/story.py:411-415",
        r"\bon paper\b": "request trigger phrase for the 'paper' look matched by film/cast.py:553 (ASKED)",
        r"\bcut paper\b": "request trigger phrase for the 'cut' look matched by film/cast.py:555 (ASKED)",
    },
    "chapter": {
        r"\.quiet a;": "diagram dim direction verb '.quiet' in writers.figure_lines, parsed by film/figure.py:52,1015,1027 (VERBS, change)",
        r"\.look a, b\b": "diagram light direction verb '.look' in writers.figure_lines, parsed by film/figure.py:52,1015,1029 (VERBS, change)",
    },
    "sentences": {
        r"\.quiet a;": "diagram dim direction verb '.quiet' in writers.figure_lines, parsed by film/figure.py:52,1015,1027 (VERBS, change)",
        r"\.look a, b\b": "diagram light direction verb '.look' in writers.figure_lines, parsed by film/figure.py:52,1015,1029 (VERBS, change)",
    },
    "drawing": {
        r"\bink, paper, accent, accent2, muted, warn\b": "drawing colour token list ('paper') read by film/cast.py:63-64,196,244",
        r"\bpaper is the ground\b": "definition of the literal drawing colour token 'paper' read by film/cast.py:63,220,437",
        r"\b[fs]=paper\b": "drawing fill/stroke colour token 'f=paper' / 's=paper' read by film/cast.py:63,194-196,244",
        r"\bLook: words \|": "L-line look token 'words' forwarded into cast.brief by film/cast.py:445,477,942",
    },
    "figure": {
        r"\bink, paper, accent, accent2, muted, warn\b": "diagram colour token list ('paper') read by film/figure.py:407,594,612",
        r"\.write name \(words\)": "diagram write-direction syntax example read by film/figure.py:1054",
        r"\bfill by name\b": "SVG 'fill' presentation attribute on <text> read by film/figure.py:74,406",
        r"\bid, fill, stroke\b": "SVG 'fill' attribute on shapes read by film/figure.py:71,406 (SHAPE)",
        r"\bfill-opacity\b": "SVG 'fill-opacity' attribute on shapes read by film/figure.py:71,414 (SHAPE)",
        r"\btext-anchor, fill, transform\b": "SVG 'fill' attribute on <text> read by film/figure.py:74,406 (TEXTS)",
        r'\bfill="[^"]*"': "SVG 'fill' attribute inside the existing diagram {figure} read by film/figure.py:71,74,406",
    },
    "qc": {
        r'"clean":': "QC JSON output key 'clean' parsed by film/qc.py:388,392 (parse_answer)",
        r"`clean`": "QC JSON output key 'clean' documented in qc.md, parsed by film/qc.py:388,392 (parse_answer)",
    },
    "premise": {
        r"^Length:": "premise card field 'Length:' parsed by film/final.py (read_premise)",
    },
    "spines": {
        r"^Length:": "premise card field 'Length:' included via {premise} in spines.md, parsed by film/final.py (read_premise)",
    },
    "sketch": {
        r"^Length:": "premise card field 'Length:' included via {premise} in sketch.md, parsed by film/final.py (read_premise)",
        r"\bink, paper, accent, accent2, muted, warn\b": "diagram colour token list ('paper') read by film/figure.py:407,594,612",
        r"`\.look`": "diagram light direction verb '.look' parsed by film/figure.py:52,1015,1029",
        r"`\.quiet`": "diagram dim direction verb '.quiet' parsed by film/figure.py:52,1015,1027",
    },
    "repair": {},
    "judge": {
        r"^Length:": "premise card field 'Length:' included via {premise} in judge.md, parsed by film/final.py (read_premise)",
    },
    "detail": {
        r"^Length:": "premise card field 'Length:' included via {premise} in detail.md, parsed by film/final.py (read_premise)",
    },
    "chronology": {
        r"`GAP:": "silent chronology gap prefix parsed by film/final.py (parse_teachback)",
    },
    "teachback": {
        r"`GAP:": "grounded retelling prefix 'GAP:' parsed by film/final.py (parse_teachback)",
    },
}

# Exact ordinary-English phrases where a retired word appears in an unrelated sense,
# scoped to the specific prompt(s) where each phrase actually occurs.
# Never allow-list a bare retired word here.
ALLOW_ORDINARY_ENGLISH: dict[str, dict[str, str]] = {
    "plan": {
        r"\bat arm's length\b": "ordinary idiom in plan.md's sample H line ('holds them at arm's length')",
        r"\bback every general claim\b": "ordinary verb in taste.toml 6.6 ('Back every general claim')",
        r"\beach card of a row\b": "drawn physical card example in plan.md",
        r"\bclean boxes\b": "ordinary adjective in taste.toml 6.2 ('clean boxes')",
        r"\bclean beats busy\b": "ordinary adjective in taste.toml 7.1 ('Clean beats busy')",
        r"\bfigure of speech\b": "ordinary idiom in plan.md ('a figure of speech')",
        r"\ba pointing hand\b": "literal human hand example in taste.toml 5.7 (plan)",
        r"\bheld apart\b": "ordinary verb in plan.md ('molecules held apart')",
        r"\bwarm paper\b": "physical textbook paper in plan.md ('ink line on warm paper')",
        r"\bcoloured paper\b": "physical cut-out paper in plan.md ('cut from coloured paper')",
        r"\bone point per chapter\b": "chapter plan's point (matches glossary.toml 'chapter plan')",
        r"\bthe chapter's one point\b": "chapter plan's point in plan.md H line (matches glossary.toml 'chapter plan')",
        r"\bread nothing\b": "ordinary verb in plan.md ('You have read nothing')",
        r"\bcan be read\b": "ordinary verb in plan.md ('so they can be read')",
        r"\bcan read it\b": "ordinary verb in taste.toml 6.1",
        r"\bnearly empty screen\b": "viewer's display in plan.md opening instruction",
        r"\bon a dark screen\b": "physical dark display simile in plan.md night look description",
        r"\bstanding for\b": "ordinary participle in plan.md and taste.toml 5.7 ('standing for')",
        r"\bstanding words\b": "member's standing-name words in plan.md",
        r"\bstrong blue\b": "ordinary colour adjective in plan.md ('no strong blue, red or green')",
        r"\bthe way a lecturer\b": "ordinary noun in taste.toml 5.7 (plan)",
        r"\bown words\b": "ordinary noun in plan.md ('asker's / source's own words')",
        r"\bshows words\b": "ordinary noun in plan.md",
        r"\bthose words\b": "ordinary noun in plan.md and taste.toml 5.7 (plan)",
        r"\bon-screen words\b": "ordinary noun in plan.md",
        r"\bexact words\b": "ordinary noun in plan.md ('quotes its exact words')",
        r"\bits words\b": "ordinary noun in plan.md",
        r"\bshort words\b": "ordinary noun in plan.md",
        r"\blonger words\b": "ordinary noun in plan.md",
        r"\beveryday words\b": "ordinary noun in plan.md",
        r"\btwo or three words\b": "ordinary noun in plan.md",
        r"\bmood words\b": "ordinary noun in plan.md",
        r"\bthe words they use\b": "ordinary noun in writers.watching audience instruction",
    },
    "chapter": {
        r"\bgoes back\b": "ordinary adverb in chapter.md ('goes back to its own place')",
        r"\bcoming back\b": "ordinary adverb in taste.toml 5.6 ('reply coming back')",
        r"\bcard:22\b": "drawn physical card instance example in chapter.md",
        r"\bstays clean\b": "ordinary adjective in taste.toml 6.8 ('picture stays clean')",
        r"\bclose on the picture\b": "ordinary verb in chapter.md ('close on the picture')",
        r"\bwarm close\b": "ordinary noun in taste.toml 3.5 ('a warm close')",
        r"\bnothing else moves\b": "ordinary verb in chapter.md",
        r"\bmember moves into\b": "ordinary verb in chapter.md",
        r"\bthe thing moves on\b": "ordinary verb in writers.chapter opening instruction",
        r"\bmakes exactly one point\b": "chapter plan's point in chapter.md (matches glossary.toml 'chapter plan')",
        r"\bread a long number aloud\b": "ordinary verb in chapter.md",
        r"\bare read\b": "ordinary verb in chapter.md ('are read correctly')",
        r"\bwindow is read\b": "ordinary verb in chapter.md ('A window is read')",
        r"\bshould read there\b": "ordinary verb in chapter.md",
        r"\blists read aloud\b": "ordinary verb in taste.toml 3.1",
        r"\bgive the rest\b": "ordinary noun in chapter.md ('give the rest a sentence')",
        r"\bon[- ]screen\b": "viewer's display phrase used in glossary.toml ('on screen' / 'on-screen')",
        r"\bnearly empty screen\b": "viewer's display in writers.chapter opening instruction",
        r"\bwe've seen\b": "ordinary past participle in taste.toml 3.1",
        r"\bstanding words\b": "member's standing-name words in chapter.md, FLOOR_48_CHAPTER, and _member_line",
        r"\bstanding for words\b": "ordinary noun in taste.toml 7.7",
        r"\banother way\b": "ordinary noun in chapter.md ('say it another way')",
        r"\bthe same way\b": "ordinary noun in chapter.md ('hash \"guy\" the same way')",
        r"\bown words\b": "ordinary noun in chapter.md ('request's own words')",
        r"\bon-screen words\b": "ordinary noun in taste.toml 7.7",
        r"\bshort words\b": "ordinary noun in writers.FLOOR_48_CHAPTER",
        r"\blonger words\b": "ordinary noun in writers.FLOOR_48_CHAPTER",
        r"\bspoken words\b": "ordinary noun in chapter.md",
        r"\b24 words\b": "ordinary noun in chapter.md",
        r"\bwords, never an arrow\b": "ordinary noun in chapter.md",
        r"\bplain words\b": "ordinary noun in chapter.md and taste.toml 3.2",
        r"\bfollows the words\b": "ordinary noun in chapter.md",
        r"\bquoted words\b": "ordinary noun in chapter.md",
        r"\bits words\b": "ordinary noun in chapter.md ('shows its words')",
        r"\bgiving it words\b": "ordinary noun in chapter.md",
        r"\bin words\b": "ordinary noun in taste.toml 7.7",
        r"\bthe words they use\b": "ordinary noun in writers.watching audience instruction",
        r"\bthese words from it\b": "ordinary noun in writers.chapter request-word instruction",
    },
    "sentences": {
        r"\bgoes back\b": "ordinary adverb in chapter.md direction rules reused by sentences.md ('goes back to its own place')",
        r"\bcoming back\b": "ordinary adverb in taste.toml 5.6 ('reply coming back')",
        r"\bcard:22\b": "drawn physical card instance example in chapter.md direction rules reused by sentences.md",
        r"\bstays clean\b": "ordinary adjective in taste.toml 6.8 ('picture stays clean')",
        r"\bwarm close\b": "ordinary noun in taste.toml 3.5 ('a warm close')",
        r"\bmember moves into\b": "ordinary verb in chapter.md direction rules reused by sentences.md",
        r"\bwindow is read\b": "ordinary verb in chapter.md direction rules reused by sentences.md ('A window is read')",
        r"\bshould read there\b": "ordinary verb in chapter.md direction rules reused by sentences.md",
        r"\blists read aloud\b": "ordinary verb in taste.toml 3.1",
        r"\bon[- ]screen\b": "viewer's display phrase used in glossary.toml ('on screen' / 'on-screen')",
        r"\bwe've seen\b": "ordinary past participle in taste.toml 3.1",
        r"\bstanding words\b": "member's standing-name words in chapter.md direction rules, FLOOR_48_CHAPTER, and _member_line",
        r"\bstanding for words\b": "ordinary noun in taste.toml 7.7",
        r"\bon-screen words\b": "ordinary noun in taste.toml 7.7",
        r"\bshort words\b": "ordinary noun in writers.FLOOR_48_CHAPTER",
        r"\blonger words\b": "ordinary noun in writers.FLOOR_48_CHAPTER",
        r"\bplain words\b": "ordinary noun in taste.toml 3.2",
        r"\bquoted words\b": "ordinary noun in chapter.md direction rules reused by sentences.md",
        r"\bits words\b": "ordinary noun in chapter.md direction rules reused by sentences.md ('shows its words')",
        r"\bgiving it words\b": "ordinary noun in chapter.md direction rules reused by sentences.md",
        r"\bin words\b": "ordinary noun in taste.toml 7.7",
        r"\bthe words they use\b": "ordinary noun in writers.watching audience instruction",
    },
    "drawing": {
        r"\bback to front\b": "ordinary drawing order phrase in drawing.md ('Draw back to front')",
        r"\bclean vector\b": "ordinary adjective in taste.toml 5.7 (drawing)",
        r"\bclose it with:": "ordinary verb in drawing.md ('close it with: end')",
        r"\bfaded with o=0\b": "exit opacity instruction in drawing.md ('faded with o=0')",
        r"\bwhat to fill\b": "ordinary verb in drawing.md ('what to fill')",
        r"\(fill\)": "gloss of f=TOKEN in drawing.md ('f=TOKEN (fill)')",
        r"\bone moves to\b": "ordinary verb in drawing.md",
        r"\bmoves on its own\b": "ordinary verb in drawing.md",
        r"\bcoloured paper\b": "physical cut-out paper in cast.MANNERS['cut'] ('cut from coloured paper')",
        r"\bthe point it rotates and scales about\b": "geometric pivot point in drawing.md (matches glossary.toml 'pivot')",
        r"\benough to read\b": "ordinary verb in drawing.md ('large enough to read')",
        r"\brest in it\b": "ordinary verb in drawing.md ('would rest in it')",
        r"\bon[- ]screen\b": "viewer's display phrase in taste.toml 7.5 and make.DRAWING_FLOOR_48",
        r"\bstanding for\b": "ordinary participle in drawing.md ('standing for')",
        r"\bthe way a lecturer\b": "ordinary noun in taste.toml 5.7 (drawing)",
        r"\bwords in type\b": "ordinary noun in drawing.md",
        r"\bwords quoted\b": "ordinary noun in drawing.md",
        r"\bquotes words\b": "ordinary noun in drawing.md",
        r"\bno words\b": "ordinary noun in drawing.md",
        r"\bwords part\b": "ordinary noun in drawing.md",
        r"\bhold words\b": "ordinary noun in drawing.md",
        r"\bgives it words\b": "ordinary noun in drawing.md",
        r"\bstyle words\b": "ordinary noun in drawing.md",
    },
    "figure": {
        r"\bclean vector\b": "ordinary adjective in taste.toml 5.7 (figure)",
        r"\balong its length\b": "ordinary noun in figure.md and make.KINDS['line'] ('drawn along its length')",
        r"\bengineering paper\b": "physical graph paper in taste.toml 7.3 ('decorative engineering paper')",
        r"\bstanding beside\b": "ordinary participle in taste.toml 5.7 (figure, 'standing beside the idea')",
        r"\bthe way a lecturer\b": "ordinary noun in taste.toml 5.7 (figure)",
        r"\bits words\b": "ordinary noun in figure.md",
        r"\bother words\b": "ordinary noun in figure.md",
        r"\bany words\b": "ordinary noun in figure.md",
    },
    "qc": {
        r"\bto read on a phone\b": "ordinary verb in qc.md",
        r"\bon[- ]screen\b": "viewer's display phrase in qc.md",
        r"\bseen or heard\b": "ordinary past participle in qc.md",
        r"\bin a way someone\b": "ordinary noun in qc.md ('in a way someone could spot')",
        r"\bown words\b": "ordinary noun in qc.md ('film's own words')",
        r"\bhold words\b": "ordinary noun in qc.md",
        r"\bfor the words\b": "ordinary noun in qc.md",
        r"\bquery's words\b": "ordinary noun in qc.md",
    },
    "premise": {
        r"\bpremise card\b": "premise card document name in premise.md",
    },
    "spines": {
        r"\bpremise card\b": "premise card document name in spines.md",
    },
    "sketch": {
        r"\bpremise card\b": "premise card document name in sketch.md",
        r"\bon[- ]screen\b": "viewer's display phrase in sketch.md",
        r"\bspoken words\b": "ordinary noun in sketch.md",
        r"\b8 words\b": "ordinary noun in sketch.md ('at most 8 words each')",
    },
    "repair": {},
    "judge": {
        r"\bpremise card\b": "premise card document name in judge.md",
    },
    "detail": {
        r"\bpremise card\b": "premise card document name in detail.md",
    },
    "teachback": {},
    "chronology": {},
}

_PAREN_NOTE_RE: re.Pattern[str] = re.compile(r"\s*\([^)]*\)$")


def _load_retired_words(toml_path: Path = GLOSSARY_TOML) -> dict[str, tuple[str, ...]]:
    """Return {retired_phrase_lower: (replacement_terms...)} from glossary.toml.

    Words that remain active glossary terms in their primary sense (such as 'look', 'voice',
    'term', 'still', 'breath', 'check', 'host') are excluded so they are not banned globally.
    """
    with toml_path.open("rb") as fh:
        data = tomllib.load(fh)
    entries = data.get("entry")
    assert isinstance(entries, list)

    active_terms: set[str] = {str(e["term"]).strip().lower() for e in entries}
    retired: dict[str, set[str]] = {}
    for entry in entries:
        replacement = str(entry["term"])
        raw_retires = entry.get("retires", [])
        if not isinstance(raw_retires, list):
            continue
        for raw in raw_retires:
            phrase = _PAREN_NOTE_RE.sub("", str(raw)).strip()
            key = phrase.lower()
            if not key or key in active_terms:
                continue
            retired.setdefault(key, set()).add(replacement)

    return {k: tuple(sorted(v)) for k, v in sorted(retired.items())}


def _load_active_multiword_terms(toml_path: Path = GLOSSARY_TOML) -> tuple[str, ...]:
    """Return multi-word or hyphenated active terms from glossary.toml (longest first).

    Prevents active compound glossary terms (such as 'worked example', 'language model',
    'standing name', 'title card') from triggering a retired word contained inside them.
    """
    with toml_path.open("rb") as fh:
        data = tomllib.load(fh)
    entries = data.get("entry")
    assert isinstance(entries, list)

    terms: set[str] = set()
    for entry in entries:
        term = str(entry["term"]).strip().lower()
        if " " in term or "-" in term:
            terms.add(term)
    return tuple(sorted(terms, key=len, reverse=True))


def _compile_word_pattern(phrase: str) -> re.Pattern[str]:
    """Build a case-insensitive whole-word regex for a retired word or phrase."""
    body = r"\s+".join(re.escape(part) for part in phrase.split())
    if phrase[0].isalnum() or phrase[0] == "_":
        prefix = r"\b"
    elif phrase[0] == ".":
        prefix = r"(?<!\w)"
    else:
        prefix = r"(?<!\S)"
    suffix = r"\b" if (phrase[-1].isalnum() or phrase[-1] == "_") else r"(?!\S)"
    return re.compile(f"{prefix}{body}{suffix}", re.IGNORECASE)


def _compiled_allow_patterns(
    prompt_name: str,
    toml_path: Path = GLOSSARY_TOML,
) -> tuple[re.Pattern[str], ...]:
    active_multiword = tuple(_compile_word_pattern(t) for t in _load_active_multiword_terms(toml_path))
    notation = tuple(re.compile(pat, re.IGNORECASE) for pat in ALLOW_NOTATION_TOKENS[prompt_name])
    ordinary = tuple(re.compile(pat, re.IGNORECASE) for pat in ALLOW_ORDINARY_ENGLISH[prompt_name])
    return (*active_multiword, *notation, *ordinary)


def _allowed_spans(line: str, allow_patterns: tuple[re.Pattern[str], ...]) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for pat in allow_patterns for m in pat.finditer(line)]


def _is_covered(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(a <= start and end <= b for a, b in spans)


def _find_retired_hits(
    text: str,
    label: str,
    retired_patterns: list[tuple[str, re.Pattern[str], tuple[str, ...]]],
    allow_patterns: tuple[re.Pattern[str], ...],
) -> list[str]:
    hits: list[str] = []
    for line_no, line in enumerate(text.splitlines(), 1):
        spans = _allowed_spans(line, allow_patterns)
        for phrase, pat, replacements in retired_patterns:
            if any(not _is_covered(m.start(), m.end(), spans) for m in pat.finditer(line)):
                became = ", ".join(replacements)
                hits.append(f"{label}:{line_no}: {phrase!r} -> {became}")
    return hits


_FLOW_SVG_WITH_QUIET: str = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">\n'
    '  <rect id="box" x="100" y="100" width="300" height="160" fill="accent2" stroke="ink" stroke-width="5"/>\n'
    '  <path id="arrow" data-draw="" d="M 420 180 L 760 180" stroke="ink" stroke-width="5" fill="none"/>\n'
    '  <text id="note" data-hidden="" x="140" y="190" font-size="48" fill="ink">alpha</text>\n'
    '  <g id="slot" data-quiet="">\n'
    '    <rect x="800" y="100" width="300" height="160" fill="accent2" stroke="ink" stroke-width="5"/>\n'
    '  </g>\n'
    '  <rect id="target" data-place="" x="840" y="120" width="220" height="120"/>\n'
    '</svg>\n'
)

_FLOW_SVG_FOR_GROW: str = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">\n'
    '  <rect id="box" x="100" y="100" width="300" height="160" fill="accent2" stroke="ink" stroke-width="5"/>\n'
    '  <path id="arrow" data-draw="" d="M 420 180 L 760 180" stroke="ink" stroke-width="5" fill="none"/>\n'
    '  <text id="note" data-hidden="" x="140" y="190" font-size="48" fill="ink">alpha</text>\n'
    '  <rect id="target" data-place="" x="840" y="120" width="220" height="120"/>\n'
    '</svg>\n'
)

_SYNTHETIC_PLAN_TEXT: str = (
    "T How a binary heap stays ordered\n"
    "R Each item sifts upward until its parent is smaller.\n"
    "X values 3, 8, 5; inserting 2 swaps 2 with 8 and then with 3\n"
    "L night | crisp, technical\n"
    'C bucket | the search item "fix tyre" | body, badge | idle, active | medium\n'
    "C probe | a search key | tip | idle, active | small\n"
    "C row | a row of slots | slot_a | idle, active | wide\n"
    "K lookup python\n"
    " def find(items, target):\n"
    "     return items.index(target)\n"
    "W desk | a library form | windows\n"
    " title Loans\n"
    " field barcode | Item code | | 1042\n"
    "F flow | a key moving into its slot\n"
    "H 1 An inserted item bubbles upward to its parent. | binary heap | opens: a lone bucket | closes: bucket and probe beside lookup\n"
    "H 2 Swapping two nodes restores the heap order. | sift | opens: bucket and probe beside lookup | closes: the ordered heap\n"
)

_BUCKET_DRAWING: str = (
    "part body pivot 100 100\n"
    " rect 30 30 140 140 r6 f=accent2\n"
    " label 35 75 130 85\n"
    " part badge pivot 145 48 hidden\n"
    "  rect 130 35 30 25 f=muted\n"
    " end\n"
    "end\n"
    "pose idle\n"
    "pose active | badge o=1 | body f=accent\n"
)

_PROBE_DRAWING: str = (
    "part tip pivot 60 60\n"
    " rect 35 35 50 50 r4 f=accent2\n"
    "end\n"
    "pose idle\n"
    "pose active | tip f=accent\n"
)

_ROW_DRAWING: str = (
    "part slot_a pivot 160 80\n"
    " rect 30 30 260 100 r6 f=accent2\n"
    "end\n"
    "pose idle\n"
    "pose active | slot_a f=accent\n"
)


class _StopAfterCapture(Exception):
    """Sentinel to stop make.grow immediately after capturing the exact sent prompt."""


def _capture_prompts_as_sent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[str, str, str]]:
    """Capture every prompt as actually sent by the real builder functions make uses.

    Covers:
    - plan (writers.plan with source, audience, text_min=48)
    - chapter (writers.chapter ch1 & ch2 with text_min=48, standing words + hidden parts,
      window W, code K, diagram F with drawn/hidden/dimmed/place parts, ways=('strong',),
      grow=True + previous, request, audience)
    - drawing (make.drawing with text_min=48 across all four looks: night, paper, cut, words,
      and small/medium/wide members via cast.brief)
    - figure (make.grow with all four KINDS: line, text, place, part)
    - qc (qc.build_prompt in silent-sheet and video modes)
    """
    captured: list[tuple[str, str, str]] = []

    # 1. plan prompt via writers.plan
    plan_seen: list[str] = []
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: plan_seen.append(prompt) or None)
    writers.plan(
        "How does a binary heap stay ordered?",
        2,
        source="def push(heap, item):\n    heap.append(item)\n",
        audience="computer science undergraduates",
        text_min=stage.FLOOR,
    )
    assert len(plan_seen) == 1
    captured.append(("plan", "writers.plan(48px+source+audience)", plan_seen[0]))

    # 2. chapter prompts via writers.chapter (n=1 and n=2, exercising every appended section)
    plan_with_fig = story.parse_plan(
        _SYNTHETIC_PLAN_TEXT,
        2,
        {"flow": _FLOW_SVG_WITH_QUIET},
        text_min=stage.FLOOR,
    )
    strong_plan = dataclasses.replace(plan_with_fig, ways=("strong",))
    drawings = {
        "bucket": cast.parse_drawing(_BUCKET_DRAWING, strong_plan.cast["bucket"]),
    }
    previous_ch = (
        "B One item arrives.\n"
        "S An item enters the binary heap.\n"
        "> flow.show note @item\n"
    )
    ch_seen: list[str] = []
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: ch_seen.append(prompt) or None)
    for ch_n in (1, 2):
        writers.chapter(
            strong_plan,
            ch_n,
            request="How does a binary heap stay ordered?",
            audience="computer science undergraduates",
            grow=True,
            previous=previous_ch,
            text_min=stage.FLOOR,
            drawings=drawings,
        )
    assert len(ch_seen) == 2
    captured.append(("chapter", "writers.chapter(ch1+48px+strong+window+code+diagram+grow)", ch_seen[0]))
    captured.append(("chapter", "writers.chapter(ch2+ending+48px+strong+window+code+diagram+grow)", ch_seen[1]))

    # 2b. scoped sentences prompt via writers.sentences (standard and --words-only)
    sent_seen: list[str] = []
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: sent_seen.append(prompt) or None)
    writers.sentences(
        strong_plan,
        1,
        previous_ch,
        1,
        1,
        "Clarify the opening sentence.",
        audience="computer science undergraduates",
        qc_notes="- s1 (1.0s, unshown, sure): show note on the first cue.",
        text_min=stage.FLOOR,
        drawings=drawings,
    )
    writers.sentences(
        strong_plan,
        1,
        previous_ch,
        1,
        1,
        "Tighten the opening narration.",
        audience="computer science undergraduates",
        text_min=stage.FLOOR,
        drawings=drawings,
        words_only=True,
    )
    assert len(sent_seen) == 2
    captured.append(("sentences", "writers.sentences(ch1+48px+strong+window+code+diagram+qc)", sent_seen[0]))
    captured.append(("sentences", "writers.sentences(ch1+48px+words_only)", sent_seen[1]))

    # 3. drawing prompts via make.drawing across all four looks and all three sizes
    draw_seen: list[str] = []
    current_drawing: list[str] = [_BUCKET_DRAWING]

    def fake_ask_timed_draw(prompt: str, model: str = "sonnet") -> tuple[str, writers.Timing]:
        draw_seen.append(prompt)
        return current_drawing[0], {"first_text": 0.0, "first_line": 0.0, "done": 0.01, "tokens": 10}

    monkeypatch.setattr(writers, "ask_timed", fake_ask_timed_draw)
    draw_cases = (
        ("night", "night | crisp, technical", "bucket", _BUCKET_DRAWING),
        ("paper", "paper | crisp, technical", "bucket", _BUCKET_DRAWING),
        ("cut", "cut | crisp, technical", "probe", _PROBE_DRAWING),
        ("words", "words | crisp, technical", "row", _ROW_DRAWING),
    )
    for look_tag, look_line, member_id, drawing_text in draw_cases:
        draw_seen.clear()
        current_drawing[0] = drawing_text
        look_plan = dataclasses.replace(plan_with_fig, look=look_line)
        asyncio.run(
            make.drawing(
                folder.Folder(tmp_path / f"draw_{look_tag}"),
                look_plan.cast[member_id],
                look_plan,
                text_min=stage.FLOOR,
            )
        )
        assert len(draw_seen) == 1
        captured.append(("drawing", f"make.drawing(48px+{look_tag}+{member_id})", draw_seen[0]))

    # 4. figure (diagram redo/grow) prompt via make.grow with all four part kinds
    grow_plan = story.parse_plan(
        _SYNTHETIC_PLAN_TEXT,
        2,
        {"flow": _FLOW_SVG_FOR_GROW},
        text_min=stage.FLOOR,
    )
    grow_chapter_text = (
        "B One item arrives.\n"
        "S An item draws its route to the new box.\n"
        "> flow.draw extra_line @route\n"
        "> flow.show extra_box @box\n"
        "S The label updates as the box shifts to its spot.\n"
        "> flow.write extra_label (done) @updates\n"
        "> flow.move extra_box -> extra_spot @spot\n"
    )
    fig_seen: list[str] = []

    def fake_ask_timed_grow(prompt: str, model: str = "sonnet") -> tuple[str, writers.Timing]:
        fig_seen.append(prompt)
        raise _StopAfterCapture()

    monkeypatch.setattr(writers, "ask_timed", fake_ask_timed_grow)
    with pytest.raises(_StopAfterCapture):
        make.grow(
            grow_plan,
            1,
            grow_chapter_text,
            {
                "flow": {
                    "extra_line": "line",
                    "extra_label": "text",
                    "extra_spot": "place",
                    "extra_box": "part",
                }
            },
            text_min=stage.FLOOR,
        )
    assert len(fig_seen) == 1
    captured.append(("figure", "make.grow(line+text+place+part)", fig_seen[0]))

    # 5. qc prompts via qc.build_prompt (silent sheets and video modes)
    qc_ch = story.Chapter(
        n=1,
        beats=("One item arrives.",),
        sentences=(
            story.Sentence(
                text="An item enters the binary heap.",
                words=("An", "item", "enters", "the", "binary", "heap"),
                introduces=(),
                changes=(
                    direction.Pose(
                        direction.InstanceName(direction.MemberId("bucket")),
                        direction.PoseName("active"),
                        cue=1,
                    ),
                ),
                beat=0,
            ),
        ),
    )
    qc_tl = stage.Timeline(
        seconds=4.0,
        sentences=((0.5, 2.5),),
        keys=(),
        look=cast.look(plan_with_fig),
        tracks=(),
    )
    qc_sheets = qc.build_prompt(
        qc_ch,
        qc_tl,
        request="How does a binary heap stay ordered?",
        audience="computer science undergraduates",
        sheet_labels=[("ch1-sheet-1.png", ["s1 0.5s start", "s1 1.2s cue"])],
    )
    qc_video = qc.build_prompt(
        qc_ch,
        qc_tl,
        request="How does a binary heap stay ordered?",
        audience="computer science undergraduates",
        video_name="ch1.mp4",
    )
    captured.append(("qc", "qc.build_prompt(sheets)", qc_sheets))
    captured.append(("qc", "qc.build_prompt(video)", qc_video))

    # 6. final-stage prompts via final._prompt
    sample_premise = (
        "# Premise card\n\n"
        "Subject: How does a binary heap stay ordered?\n"
        "Audience: computer science undergraduates\n"
        "Length: 2 minutes\n"
        "Takeaway: Each inserted item sifts upward until its parent is smaller.\n"
        "Keep: nothing\n"
        "Notes: none"
    )
    sample_spine = "An inserted item sifts upward on a binary tree until its parent is smaller."
    captured.append((
        "premise",
        "final._prompt(premise)",
        final._prompt(
            "premise",
            subject="How does a binary heap stay ordered?",
            audience="computer science undergraduates",
            length="2 minutes",
            output="takeaway.txt",
        ),
    ))
    captured.append((
        "spines",
        "final._prompt(spines)",
        final._prompt("spines", premise=sample_premise, output="spines.md"),
    ))
    captured.append((
        "sketch",
        "final._prompt(sketch)",
        final._prompt(
            "sketch",
            premise=sample_premise,
            spine=sample_spine,
            other_spines="- b: A flat array stores parent and child indices.\n- c: Removing the root sifts downward.",
            minutes="2",
            folder="/tmp/sketch-a",
            film_folder="/tmp/sketch-a/film",
            docs="- reference/DESIGN.md\n- reference/GLOSSARY.md\n- reference/TASTE.md",
            examples="- reference/examples/dns",
            extra="",
        ),
    ))
    captured.append((
        "repair",
        "final._prompt(repair)",
        final._prompt(
            "repair",
            folder="/tmp/sketch-a",
            film_folder="/tmp/sketch-a/film",
            spine=sample_spine,
            findings="ch1.txt: line 5: unknown member",
        ),
    ))
    captured.append((
        "judge",
        "final._prompt(judge)",
        final._prompt(
            "judge",
            premise=sample_premise,
            taste="TASTE.md",
            films="- a: a.mp4\n- b: b.mp4\n- c: c.mp4",
            output="prediction.md",
        ),
    ))
    captured.append((
        "detail",
        "final._prompt(detail)",
        final._prompt(
            "detail",
            his_notes="(none yet)",
            premise=sample_premise,
            spine=sample_spine,
            watch="Watch the whole cut with sound: previous/film/film.mp4",
            output="notes.md",
        ),
    ))
    captured.append((
        "chronology",
        "final._prompt(chronology)",
        final._prompt("chronology", video="film.mp4", output="chronology.txt"),
    ))
    captured.append((
        "teachback",
        "final._prompt(teachback)",
        final._prompt("teachback", video="film.mp4", output="retelling.txt"),
    ))

    return captured


def test_glossary_md_matches_script() -> None:
    """(a) GLOSSARY.md matches what visually-explain/script/glossary writes."""
    res = subprocess.run(
        [sys.executable, str(GLOSSARY_SCRIPT), "--check"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"script/glossary --check failed:\n{res.stdout}{res.stderr}"


def test_glossary_script_check_and_determinism(tmp_path: Path) -> None:
    """script/glossary writes deterministically and --check exits 1 when out of date."""
    out = tmp_path / "GLOSSARY.md"

    missing = subprocess.run(
        [sys.executable, str(GLOSSARY_SCRIPT), "--check", "--output", str(out)],
        capture_output=True,
        text=True,
    )
    assert missing.returncode == 1

    write1 = subprocess.run(
        [sys.executable, str(GLOSSARY_SCRIPT), "--output", str(out)],
        capture_output=True,
        text=True,
    )
    assert write1.returncode == 0, write1.stderr
    first_bytes = out.read_bytes()

    ok = subprocess.run(
        [sys.executable, str(GLOSSARY_SCRIPT), "--check", "--output", str(out)],
        capture_output=True,
        text=True,
    )
    assert ok.returncode == 0, ok.stderr

    write2 = subprocess.run(
        [sys.executable, str(GLOSSARY_SCRIPT), "--output", str(out)],
        capture_output=True,
        text=True,
    )
    assert write2.returncode == 0, write2.stderr
    assert out.read_bytes() == first_bytes

    out.write_text(out.read_text(encoding="utf-8") + "\nstale\n", encoding="utf-8")
    stale = subprocess.run(
        [sys.executable, str(GLOSSARY_SCRIPT), "--check", "--output", str(out)],
        capture_output=True,
        text=True,
    )
    assert stale.returncode == 1


def test_no_retired_words_in_prompts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """(b) No retired word from glossary.toml appears in any prompt as actually sent
    (through the real builder functions make uses, with taste rules and Python-held lines filled in)."""
    prompt_files = sorted(PROMPTS_DIR.glob("*.md"))
    assert prompt_files, f"no prompt files found in {PROMPTS_DIR}"
    assert {p.stem for p in prompt_files} == set(PROMPT_NAMES), (
        f"PROMPT_NAMES {PROMPT_NAMES!r} out of sync with {PROMPTS_DIR}"
    )
    assert set(ALLOW_NOTATION_TOKENS) == set(PROMPT_NAMES)
    assert set(ALLOW_ORDINARY_ENGLISH) == set(PROMPT_NAMES)

    retired = _load_retired_words(GLOSSARY_TOML)
    assert retired, "expected retired words in glossary.toml"

    # Never allow-list a bare retired word in either prompt-scoped explicit table.
    for table_name, table in (
        ("ALLOW_NOTATION_TOKENS", ALLOW_NOTATION_TOKENS),
        ("ALLOW_ORDINARY_ENGLISH", ALLOW_ORDINARY_ENGLISH),
    ):
        for prompt_name, entries in table.items():
            for raw_pat in entries:
                compiled = re.compile(raw_pat, re.IGNORECASE)
                for phrase in retired:
                    assert compiled.fullmatch(phrase) is None, (
                        f"{table_name}[{prompt_name!r}] entry {raw_pat!r} matches bare retired word {phrase!r}"
                    )

    retired_patterns: list[tuple[str, re.Pattern[str], tuple[str, ...]]] = [
        (phrase, _compile_word_pattern(phrase), replacements)
        for phrase, replacements in retired.items()
    ]

    captured = _capture_prompts_as_sent(tmp_path, monkeypatch)
    assert {name for name, _, _ in captured} == set(PROMPT_NAMES)

    by_prompt: dict[str, list[str]] = {name: [] for name in PROMPT_NAMES}
    hits: list[str] = []
    for prompt_name, label, as_sent in captured:
        assert taste.PLACEHOLDER not in as_sent, f"{label}: {taste.PLACEHOLDER} remained"
        by_prompt[prompt_name].append(as_sent)
        allow_patterns = _compiled_allow_patterns(prompt_name, GLOSSARY_TOML)
        hits.extend(_find_retired_hits(as_sent, label, retired_patterns, allow_patterns))

    assert not hits, (
        f"retired words found in prompts as sent ({len(hits)} hits):\n" + "\n".join(hits)
    )

    # Every allow-list entry must be justified by the specific prompt it is scoped to.
    for table_name, table in (
        ("ALLOW_NOTATION_TOKENS", ALLOW_NOTATION_TOKENS),
        ("ALLOW_ORDINARY_ENGLISH", ALLOW_ORDINARY_ENGLISH),
    ):
        for prompt_name, entries in table.items():
            combined = "\n".join(by_prompt[prompt_name])
            for raw_pat in entries:
                assert re.search(raw_pat, combined, re.IGNORECASE | re.MULTILINE) is not None, (
                    f"stale {table_name}[{prompt_name!r}] entry {raw_pat!r} does not match any sent {prompt_name!r} prompt"
                )


def test_retired_word_guard_catches_bare_uses_and_taste_regressions(tmp_path: Path) -> None:
    """Bare retired words in prose or taste.toml 'say' texts are caught, and allow-list entries are prompt-scoped."""
    retired = _load_retired_words(GLOSSARY_TOML)
    retired_patterns = [
        (phrase, _compile_word_pattern(phrase), replacements)
        for phrase, replacements in retired.items()
    ]

    for prompt_name in PROMPT_NAMES:
        allow_patterns = _compiled_allow_patterns(prompt_name, GLOSSARY_TOML)
        for bad_line in (
            "Use the screen member for the app.",
            "Fill with the paper colour.",
            "Add a change under each sentence.",
            "Point at the part the sentence names.",
            "Write the example line with digits.",
        ):
            assert _find_retired_hits(bad_line, f"synthetic-{prompt_name}", retired_patterns, allow_patterns), (
                f"expected retired hit in {bad_line!r} for {prompt_name!r}"
            )
        assert not _find_retired_hits(
            "Show the plan's worked example and a language model.",
            f"synthetic-{prompt_name}",
            retired_patterns,
            allow_patterns,
        )

    # Prompt scoping: `clean` JSON key is allowed ONLY in qc; f=paper ONLY in drawing; Clean beats busy ONLY in plan.
    assert not _find_retired_hits(
        "- `clean`: list of sentence numbers.",
        "qc-only",
        retired_patterns,
        _compiled_allow_patterns("qc", GLOSSARY_TOML),
    )
    for other in ("plan", "chapter", "sentences", "drawing", "figure"):
        other_hits = _find_retired_hits(
            "- `clean`: list of sentence numbers.",
            f"non-qc-{other}",
            retired_patterns,
            _compiled_allow_patterns(other, GLOSSARY_TOML),
        )
        assert any("'clean'" in h for h in other_hits), (other, other_hits)

    assert not _find_retired_hits(
        "curve 70 100 66 122 63 142 f=paper s=paper",
        "drawing-only",
        retired_patterns,
        _compiled_allow_patterns("drawing", GLOSSARY_TOML),
    )
    for other in ("plan", "chapter", "sentences", "figure", "qc"):
        other_hits = _find_retired_hits(
            "curve 70 100 66 122 63 142 f=paper s=paper",
            f"non-drawing-{other}",
            retired_patterns,
            _compiled_allow_patterns(other, GLOSSARY_TOML),
        )
        assert any("'paper'" in h for h in other_hits), (other, other_hits)

    assert not _find_retired_hits(
        "Clean beats busy.",
        "plan-only",
        retired_patterns,
        _compiled_allow_patterns("plan", GLOSSARY_TOML),
    )
    for other in ("chapter", "sentences", "drawing", "figure", "qc"):
        other_hits = _find_retired_hits(
            "Clean beats busy.",
            f"non-plan-{other}",
            retired_patterns,
            _compiled_allow_patterns(other, GLOSSARY_TOML),
        )
        assert any("'clean'" in h for h in other_hits), (other, other_hits)

    bad_taste = tmp_path / "taste.toml"
    bad_taste.write_text(
        '[[rule]]\nid = "1.4"\nprinciple = "Lead"\nrule = "Focus."\nhome = "plan"\n'
        'say = "Keep the screen member simple."\n',
        encoding="utf-8",
    )
    expanded = taste.fill_prompt("Taste:\n{taste}\n", "plan", path=bad_taste)
    taste_hits = _find_retired_hits(
        expanded,
        "taste-regression",
        retired_patterns,
        _compiled_allow_patterns("plan", GLOSSARY_TOML),
    )
    assert any("'screen'" in h for h in taste_hits)
