"""Tests for visually-explain/glossary.toml, GLOSSARY.md, script/glossary, and prompt vocabulary."""
from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

from film import taste

ROOT: Path = Path(__file__).resolve().parent.parent
GLOSSARY_TOML: Path = ROOT / "glossary.toml"
GLOSSARY_MD: Path = ROOT / "GLOSSARY.md"
GLOSSARY_SCRIPT: Path = ROOT / "script" / "glossary"
PROMPTS_DIR: Path = ROOT / "film" / "prompts"

# Literal tokens of the notation, output schema, or template placeholders that code reads directly.
# Every entry MUST match an exact token form (never a bare retired word) and name the code that reads it.
ALLOW_NOTATION_TOKENS: dict[str, str] = {
    r"\bone of paper, night, cut or words\b": "L-line look tokens ('paper', 'words') read by film/cast.py:444-477 (DIRECTIONS, LOOKS) and film/story.py:411-415",
    r"^- paper:": "L-line look token 'paper' read by film/cast.py:452,477 (DIRECTIONS, LOOKS) and film/story.py:411-415",
    r"^- words:": "L-line look token 'words' read by film/cast.py:445,477 (DIRECTIONS, LOOKS) and film/story.py:411-415",
    r"^L words \|": "L-line look token 'words' in sample plan, read by film/cast.py:445,477 and film/story.py:411-415",
    r"\bon paper\b": "request trigger phrase for the 'paper' look matched by film/cast.py:553 (ASKED)",
    r"\bcut paper\b": "request trigger phrase for the 'cut' look matched by film/cast.py:555 (ASKED)",
    r"\bink, paper, accent, accent2, muted, warn\b": "drawing/diagram colour token list ('paper') read by film/cast.py:63-64,196,244 and film/figure.py:407,594,612",
    r"\bpaper is the ground\b": "definition of the literal drawing colour token 'paper' read by film/cast.py:63,220,437",
    r"\b[fs]=paper\b": "drawing fill/stroke colour token 'f=paper' / 's=paper' read by film/cast.py:63,194-196,244",
    r"\{figure\}": "prompt template placeholder substituted by film/make.py:2639 (grow)",
    r"\{point\}": "prompt template placeholder substituted by film/writers.py:801 (chapter)",
    r"\{words\}": "prompt template placeholder substituted by film/writers.py:782 (chapter)",
    r"\.write name \(words\)": "diagram write-direction syntax example read by film/figure.py:1054",
    r"\bfill by name\b": "SVG 'fill' presentation attribute on <text> read by film/figure.py:74,406",
    r"\bid, fill, stroke\b": "SVG 'fill' attribute on shapes read by film/figure.py:71,406 (SHAPE)",
    r"\bfill-opacity\b": "SVG 'fill-opacity' attribute on shapes read by film/figure.py:71,414 (SHAPE)",
    r"\btext-anchor, fill, transform\b": "SVG 'fill' attribute on <text> read by film/figure.py:74,406 (TEXTS)",
    r'"clean":': "QC JSON output key 'clean' parsed by film/qc.py:388,392 (parse_answer)",
    r"`clean`": "QC JSON output key 'clean' documented in qc.md, parsed by film/qc.py:388,392 (parse_answer)",
}

# Exact ordinary-English phrases where a retired word appears in an unrelated sense.
# Never allow-list a bare retired word here.
ALLOW_ORDINARY_ENGLISH: dict[str, str] = {
    # length (retired only as fault id -> wrong_length)
    r"\bat arm's length\b": "ordinary idiom in plan.md's sample H line ('holds them at arm's length')",
    # back (retired only as fault id -> out_and_back)
    r"\bgoes back\b": "ordinary adverb in chapter.md ('goes back to its own place')",
    r"\bback to front\b": "ordinary drawing order phrase in drawing.md ('Draw back to front')",
    r"\bcoming back\b": "ordinary adverb in taste.toml 5.6 ('reply coming back')",
    r"\bback every general claim\b": "ordinary verb in taste.toml 6.6 ('Back every general claim')",
    # card (retired for beat divider -> title card and scorecard)
    r"\beach card of a row\b": "drawn physical card example in plan.md",
    r"\bcard:22\b": "drawn physical card instance example in chapter.md",
    r"\ba card or box\b": "drawn physical card example in chapter.md",
    # clean (retired as principle name -> coherence)
    r"\bclean vector\b": "ordinary adjective in taste.toml 5.7 ('clean vector')",
    r"\bclean boxes\b": "ordinary adjective in taste.toml 6.2 ('clean boxes')",
    r"\bstays clean\b": "ordinary adjective in taste.toml 6.8 ('picture stays clean')",
    r"\bclean beats busy\b": "ordinary adjective in taste.toml 7.1 ('Clean beats busy')",
    # close (retired only as fault id -> cut_short)
    r"\bclose on the picture\b": "ordinary verb in chapter.md ('close on the picture')",
    r"\bclose it with:": "ordinary verb in drawing.md ('close it with: end')",
    r"\bwarm close\b": "ordinary noun in taste.toml 3.5 ('a warm close')",
    # faded (retired as dimmed state -> dimmed)
    r"\bfaded with o=0\b": "exit opacity instruction in drawing.md ('faded with o=0')",
    # figure (retired for full-frame diagram -> diagram and fault id -> diagram_clash)
    r"\bfigure of speech\b": "ordinary idiom in plan.md ('a figure of speech')",
    # fill (retired only as fault id -> unfilled)
    r"\bwhat to fill\b": "ordinary verb in drawing.md ('what to fill')",
    r"\(fill\)": "gloss of f=TOKEN in drawing.md ('f=TOKEN (fill)')",
    # hand (retired for drawing style -> look)
    r"\ba pointing hand\b": "literal human hand example in taste.toml 5.7",
    # held (retired only as fault id -> moving_under_close)
    r"\bheld apart\b": "ordinary verb in plan.md ('molecules held apart')",
    # length (retired only as fault id -> wrong_length)
    r"\balong its length\b": "ordinary noun in figure.md ('drawn along its length')",
    # moves (retired only as fault id -> double_move)
    r"\bnothing else moves\b": "ordinary verb in chapter.md",
    r"\bmember moves into\b": "ordinary verb in chapter.md",
    r"\bone moves to\b": "ordinary verb in drawing.md",
    r"\bmoves on its own\b": "ordinary verb in drawing.md",
    # paper (retired as background colour token -> ground)
    r"\bwarm paper\b": "physical textbook paper in plan.md ('ink line on warm paper')",
    r"\bcoloured paper\b": "physical cut-out paper in plan.md ('cut from coloured paper')",
    r"\bengineering paper\b": "physical graph paper in taste.toml 7.3 ('decorative engineering paper')",
    # point (retired as verb -> light)
    r"\bone point per chapter\b": "chapter plan's point (matches glossary.toml 'chapter plan')",
    r"\bthe chapter's one point\b": "chapter plan's point in plan.md H line (matches glossary.toml 'chapter plan')",
    r"\bmakes exactly one point\b": "chapter plan's point in chapter.md (matches glossary.toml 'chapter plan')",
    r"\bthe point it rotates and scales about\b": "geometric pivot point in drawing.md (matches glossary.toml 'pivot')",
    # read (retired only as fault id -> unread)
    r"\bread nothing\b": "ordinary verb in plan.md ('You have read nothing')",
    r"\bcan be read\b": "ordinary verb in plan.md ('so they can be read')",
    r"\bread a long number aloud\b": "ordinary verb in chapter.md",
    r"\bare read\b": "ordinary verb in chapter.md ('are read correctly')",
    r"\bwindow is read\b": "ordinary verb in chapter.md ('A window is read')",
    r"\bshould read there\b": "ordinary verb in chapter.md",
    r"\benough to read\b": "ordinary verb in drawing.md ('large enough to read')",
    r"\bto read on a phone\b": "ordinary verb in qc.md",
    r"\blists read aloud\b": "ordinary verb in taste.toml 3.1",
    r"\bcan read it\b": "ordinary verb in taste.toml 6.1",
    # rest (retired for silence -> pause)
    r"\bgive the rest\b": "ordinary noun in chapter.md ('give the rest a sentence')",
    r"\brest in it\b": "ordinary verb in drawing.md ('would rest in it')",
    # screen (retired for application window -> window; glossary defines 'frame' as 1/30 s picture and uses 'on screen')
    r"\bon[- ]screen\b": "viewer's display phrase used in glossary.toml ('on screen' / 'on-screen')",
    r"\bnearly empty screen\b": "viewer's display in plan.md opening instruction",
    r"\bon a dark screen\b": "physical dark display simile in plan.md night look description",
    # seen (retired as Seen class -> timeline)
    r"\bseen or heard\b": "ordinary past participle in qc.md",
    r"\bwe've seen\b": "ordinary past participle in taste.toml 3.1",
    # standing (retired for instance -> instance)
    r"\bstanding for\b": "ordinary participle in plan.md/drawing.md ('standing for')",
    r"\bstanding words\b": "member's standing-name words in plan.md/chapter.md",
    r"\bstanding beside\b": "ordinary participle in taste.toml 5.7 ('standing beside the idea')",
    # strong (retired as signal option -> signal)
    r"\bstrong blue\b": "ordinary colour adjective in plan.md ('no strong blue, red or green')",
    # way (retired as signal option -> signal)
    r"\banother way\b": "ordinary noun in chapter.md ('say it another way')",
    r"\bthe same way\b": "ordinary noun in chapter.md ('hash \"guy\" the same way')",
    r"\bin a way someone\b": "ordinary noun in qc.md ('in a way someone could spot')",
    r"\bthe way a lecturer\b": "ordinary noun in taste.toml 5.7",
    r"\bthe slow way\b": "ordinary noun in taste.toml 6.5",
    # words (retired as speech module -> voice and fault id -> wrong_word_count)
    r"\bown words\b": "ordinary noun ('asker's / source's / request's / film's own words')",
    r"\bshows words\b": "ordinary noun in plan.md",
    r"\bthose words\b": "ordinary noun in plan.md",
    r"\bon-screen words\b": "ordinary noun in plan.md and taste.toml 7.7",
    r"\bits words\b": "ordinary noun in plan.md, figure.md, and taste.toml 5.7",
    r"\bshort words\b": "ordinary noun in plan.md",
    r"\blonger words\b": "ordinary noun in plan.md",
    r"\beveryday words\b": "ordinary noun in plan.md",
    r"\btwo or three words\b": "ordinary noun in plan.md",
    r"\bmood words\b": "ordinary noun in plan.md",
    r"\bspoken words\b": "ordinary noun in chapter.md",
    r"\b24 words\b": "ordinary noun in chapter.md",
    r"\bwords, never an arrow\b": "ordinary noun in chapter.md",
    r"\bplain words\b": "ordinary noun in chapter.md and taste.toml 3.2",
    r"\bfollows the words\b": "ordinary noun in chapter.md",
    r"\bquoted words\b": "ordinary noun in chapter.md",
    r"\bgiving it words\b": "ordinary noun in chapter.md",
    r"\bwords in type\b": "ordinary noun in drawing.md",
    r"\bwords quoted\b": "ordinary noun in drawing.md",
    r"\bquotes words\b": "ordinary noun in drawing.md",
    r"\bhold words\b": "ordinary noun in drawing.md and qc.md",
    r"\bgives it words\b": "ordinary noun in drawing.md",
    r"\bstyle words\b": "ordinary noun in drawing.md",
    r"\bother words\b": "ordinary noun in figure.md",
    r"\bany words\b": "ordinary noun in figure.md",
    r"\bfor the words\b": "ordinary noun in qc.md",
    r"\bquery's words\b": "ordinary noun in qc.md",
    r"\bstanding for words\b": "ordinary noun in taste.toml 7.7",
    r"\bin words\b": "ordinary noun in taste.toml 7.7",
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


def _compiled_allow_patterns(toml_path: Path = GLOSSARY_TOML) -> tuple[re.Pattern[str], ...]:
    active_multiword = tuple(_compile_word_pattern(t) for t in _load_active_multiword_terms(toml_path))
    notation = tuple(re.compile(pat, re.IGNORECASE) for pat in ALLOW_NOTATION_TOKENS)
    ordinary = tuple(re.compile(pat, re.IGNORECASE) for pat in ALLOW_ORDINARY_ENGLISH)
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


def test_no_retired_words_in_prompts() -> None:
    """(b) No retired word from glossary.toml appears in any prompt as sent (with taste rules filled in)."""
    prompt_files = sorted(PROMPTS_DIR.glob("*.md"))
    assert prompt_files, f"no prompt files found in {PROMPTS_DIR}"

    retired = _load_retired_words(GLOSSARY_TOML)
    assert retired, "expected retired words in glossary.toml"

    # Never allow-list a bare retired word in either explicit table.
    for table_name, table in (
        ("ALLOW_NOTATION_TOKENS", ALLOW_NOTATION_TOKENS),
        ("ALLOW_ORDINARY_ENGLISH", ALLOW_ORDINARY_ENGLISH),
    ):
        for raw_pat in table:
            compiled = re.compile(raw_pat, re.IGNORECASE)
            for phrase in retired:
                assert compiled.fullmatch(phrase) is None, (
                    f"{table_name} entry {raw_pat!r} matches bare retired word {phrase!r}"
                )

    retired_patterns: list[tuple[str, re.Pattern[str], tuple[str, ...]]] = [
        (phrase, _compile_word_pattern(phrase), replacements)
        for phrase, replacements in retired.items()
    ]
    allow_patterns = _compiled_allow_patterns(GLOSSARY_TOML)
    prompt_homes: dict[str, taste.PromptName] = {name: name for name in taste.PROMPT_HOMES}

    hits: list[str] = []
    for prompt in prompt_files:
        raw_text = prompt.read_text(encoding="utf-8")
        prompt_name = prompt_homes.get(prompt.stem)
        if prompt_name is not None:
            as_sent = taste.fill_prompt(raw_text, prompt_name)
            assert taste.PLACEHOLDER not in as_sent
        else:
            as_sent = raw_text
        hits.extend(
            _find_retired_hits(as_sent, f"film/prompts/{prompt.name}", retired_patterns, allow_patterns)
        )

    assert not hits, (
        f"retired words found in prompts as sent ({len(hits)} hits):\n" + "\n".join(hits)
    )


def test_retired_word_guard_catches_bare_uses_and_taste_regressions(tmp_path: Path) -> None:
    """Bare retired words in prose or taste.toml 'say' texts are caught while exact tokens pass."""
    retired = _load_retired_words(GLOSSARY_TOML)
    retired_patterns = [
        (phrase, _compile_word_pattern(phrase), replacements)
        for phrase, replacements in retired.items()
    ]
    allow_patterns = _compiled_allow_patterns(GLOSSARY_TOML)

    for bad_line in (
        "Use the screen member for the app.",
        "Fill with the paper colour.",
        "Add a change under each sentence.",
        "Point at the part the sentence names.",
        "Write the example line with digits.",
    ):
        assert _find_retired_hits(bad_line, "synthetic", retired_patterns, allow_patterns), (
            f"expected retired hit in {bad_line!r}"
        )

    for good_line in (
        "curve 70 100 66 122 63 142 f=paper s=paper",
        "Write chapter {n}: {point}",
        "{figure}",
        "Show the plan's worked example and a language model.",
    ):
        assert not _find_retired_hits(good_line, "synthetic", retired_patterns, allow_patterns), (
            f"unexpected retired hit in {good_line!r}"
        )

    bad_taste = tmp_path / "taste.toml"
    bad_taste.write_text(
        '[[rule]]\nid = "1.4"\nprinciple = "Lead"\nrule = "Focus."\nhome = "plan"\n'
        'say = "Keep the screen member simple."\n',
        encoding="utf-8",
    )
    expanded = taste.fill_prompt("Taste:\n{taste}\n", "plan", path=bad_taste)
    taste_hits = _find_retired_hits(expanded, "taste-regression", retired_patterns, allow_patterns)
    assert any("'screen'" in h for h in taste_hits)
