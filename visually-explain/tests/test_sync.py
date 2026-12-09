"""Tests for word-picture agreement refusals and lint checks (`film/sync.py`), widened `lit_empty_label`,
and `film lint` (`--only`, `--texts`, `(lint only)`).

Covers:
1. `story.REFUSAL_IDS` registration for every check id.
2. Number normaliser, value-vs-count classifier, and refusal-class classifier (`is_refusal_value`).
3. Each refusal (`unshown_value`, `named_offscreen`, widened `lit_empty_label`):
   - refused on first answer in `make` (and `redo`) with the required message;
   - repaired answer accepted and rendered;
   - stated non-findings not refused (copy names `k22`, number words/single digits, standing name
     written on a visible part, lit container given words, non-container shapes);
   - `film lint` reports the same findings on a folder.
4. Lint-only checks (`shown_unnamed` including `hash` s2 copy-attribution regression, shape-only
   `wordless_part`, number-word `unshown_value`): marked `"(lint only)"`, no `trial:` prefix,
   exit 0 when alone, never refused.
5. Offline Part 4 fixture (`tests/fixtures/sync/part4/`): refusal-class `unshown_value`,
   `named_offscreen`, widened `lit_empty_label` on `query.word_flat` and `doc_b.word_flat`,
   plus lint-only `wordless_part` and `shown_unnamed`.
6. `film lint <folder> --texts` and `sync.sentence_texts`.
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest

from film import cast, lint, make, screens, sound, story, sync, words, writers
from film.direction import (
    DiagramId,
    Direction,
    Exit,
    InstanceName,
    Light,
    LightInDiagram,
    MemberId,
    Move,
    PartName,
    Pose,
    PoseName,
    Target,
)
from film.pictures import frames, stage
from test_polish import voice  # noqa: F401  (synthetic voice fixture for CLI tests)
from test_writers import Fake

FIXTURES = Path(__file__).parent / "fixtures"
INC_FIXTURES = Path(__file__).parent.parent / "incremental" / "fixtures"
PART4 = FIXTURES / "sync" / "part4"

LOOK = cast.Look(
    colours={
        "paper": "#F2EEE6",
        "ink": "#23272E",
        "accent": "#D9482B",
        "accent2": "#E3DDD0",
        "muted": "#77715F",
    },
    stroke=1.9,
    seed=7,
)


# Synthetic-film helpers (pattern of tests/test_defaults.py) -------------------------------------

CARD_DRAWING = """\
part card pivot 100 100
 rect 16 40 168 120 r8 f=accent2
 part face pivot 100 100
  rect 24 56 152 88 r4 f=paper
  label 28 60 144 80
 end
end
pose plain
pose lit | card f=accent | face y=-10
"""

PILL_CARD_DRAWING = """\
part card pivot 100 100
 rect 16 40 168 120 r8 f=accent2
 label 28 48 144 56
 part word_tag pivot 100 128 hidden
  rect 50 116 100 24 r8 f=paper
 end
end
pose plain
pose tagged | word_tag o=1
"""

BRACKET_CARD_DRAWING = """\
part card pivot 100 100
 rect 16 40 168 120 r8 f=accent2
 label 28 54 144 50
 part note_mark pivot 100 130
  pline 70 122 70 130 130 130 130 122
  line 100 130 100 136 s=muted
 end
end
pose plain
pose quiet | note_mark o=0 | card y=-8
"""

TAG_CARD_DRAWING = """\
part card pivot 100 100
 rect 16 32 168 136 r8 f=accent2
 label 28 42 144 50
 part price_tag pivot 100 132
  poly 40 116 142 116 160 132 142 148 40 148 f=paper
  circle 142 132 4 f=ink
 end
end
pose plain
pose lit | card f=accent | price_tag y=-6
"""

NON_CONTAINER_DRAWING = """\
part box pivot 100 100
 rect 16 20 168 160 r8 f=accent2
 label 28 30 144 44
 part flag_tag pivot 46 112
  poly 24 112 56 96 56 128 f=accent
 end
 part reason_tag pivot 100 112
  rect 74 96 52 32 r3 f=paper
  line 84 104 116 120 s=warn
  line 116 104 84 120 s=warn
 end
 part ballot_box pivot 154 112
  rect 136 96 36 32 r2 f=paper
  poly 138 96 144 86 166 86 172 96 f=accent2
  rect 148 92 12 4 f=ink
  line 138 112 170 112 s=muted
 end
 part plain_bar pivot 100 154
  rect 40 142 120 26 r4 f=paper
 end
end
pose idle
pose active | box f=accent | plain_bar y=-6
"""

DOCK_HOST_DRAWING = """\
part host pivot 100 100
 rect 14 20 172 160 r8 f=accent2
 label 30 34 140 44
 part input_slot pivot 100 126
  rect 44 100 112 52 r6 f=paper
 end
end
pose idle
pose busy | input_slot s=1.05 | host y=-6
"""

ARROWS_DRAWING = """\
part space pivot 160 80
 rect 14 12 292 136 r8 f=accent2
 part origin pivot 60 80
  circle 60 80 6 f=ink
 end
 part arrow_a pivot 102 36 hidden
  poly 54 74 96 28 106 36 64 82 f=ink
  poly 106 20 104 42 88 28 f=ink
 end
 part arrow_b pivot 102 124 hidden
  poly 54 86 96 132 106 124 64 78 f=ink
  poly 106 140 104 118 88 132 f=ink
 end
end
pose empty
pose filled | arrow_a o=1 | arrow_b o=1
"""

SPACE_RECT_DRAWING = """\
part space pivot 160 80
 rect 14 14 292 132 r6 f=accent2
 part origin pivot 40 120
  circle 40 120 8 f=ink
 end
 part query_arrow pivot 120 72 hidden
  rect 60 58 120 26 r4 f=paper
 end
 part coffee_arrow pivot 220 106 hidden
  rect 160 92 120 26 r4 f=paper
 end
end
pose empty
pose filled | query_arrow o=1 | coffee_arrow o=1
"""

METER_DRAWING = """\
part meter pivot 100 100
 rect 20 30 160 140 r8 f=accent2
 part readout pivot 100 100
  rect 34 64 132 72 r6 f=paper
  label 38 68 124 64
 end
end
pose idle
pose active | meter f=accent | readout y=-6
"""


def _inst(member: str, name: str | None = None) -> InstanceName:
    return InstanceName(MemberId(member), name)


def _sent(text: str, beat: int, *changes: Direction) -> story.Sentence:
    ws = story.split_words(text)
    return story.Sentence(text, ws, (), tuple(changes), beat)


def _speak(s: story.Sentence) -> words.Spoken:
    t, starts, ends = 0.0, [], []
    for w in s.words:
        starts.append(t)
        t += 0.12 + 0.05 * len(w)
        ends.append(t)
        t += 0.04
    return words.Spoken(np.zeros(int(ends[-1] * words.RATE), np.float32), tuple(starts), tuple(ends))


def _fake_speak(text: str, ws: tuple[str, ...], keep: Path) -> words.Spoken:
    starts = tuple(0.05 + 0.1 * i for i in range(len(ws)))
    ends = tuple(s + 0.08 for s in starts)
    return words.Spoken(np.zeros(max(2400, int((ends[-1] + 0.1) * words.RATE)), np.float32), starts, ends)


def _stage_film(
    plan: story.Plan,
    chapters: list[story.Chapter],
    drawings: dict[str, cast.Drawing],
    *,
    text_min: int = stage.TEXT_MIN,
    look: cast.Look = LOOK,
    allow_shortfall: bool = False,
) -> list[lint.Seen]:
    seens: list[lint.Seen] = []
    start = 0.0
    for ch in chapters:
        sp = [_speak(s) for s in ch.sentences]
        tl = stage.stage(ch, plan, drawings, sp, look, text_min=text_min, allow_shortfall=allow_shortfall)
        seens.append(lint.Seen(plan, ch, tl, drawings, start, sp, text_min=text_min))
        start += tl.seconds
    return seens


def _stage_folder(root: Path) -> tuple[story.Plan, list[tuple[story.Chapter, str]], dict[str, cast.Drawing], list[lint.Seen]]:
    floor = make.folder_floor(root)
    f = make.Folder(root)
    plan, chapters_map, drawn_txt = make.from_disk(f, compile_drawings=False, text_min=floor)
    chapters_with_text = [chapters_map[n] for n in sorted(chapters_map)]
    drawings: dict[str, cast.Drawing] = {}
    for cid, member in plan.cast.items():
        if cid in plan.screens:
            drawings[cid] = screens.drawing(plan.screens[cid])
        elif cid in drawn_txt:
            drawings[cid] = f.drawing(drawn_txt[cid], member, cache=False)
    lk = cast.look(plan)
    seens = _stage_film(
        plan,
        [ch for ch, _ in chapters_with_text],
        drawings,
        text_min=floor,
        look=lk,
        allow_shortfall=True,
    )
    return plan, chapters_with_text, drawings, seens


def _stage_part4() -> list[lint.Seen]:
    return _stage_folder(PART4)[3]


def _lint_cli(argv: list[object], capsys: pytest.CaptureFixture[str]) -> tuple[object, str, str]:
    with pytest.raises(SystemExit) as e:
        make.main(["lint", *map(str, argv)])
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


def _patch_make_runtime(
    monkeypatch: pytest.MonkeyPatch,
    plan_text: str,
    drawings_by_id: dict[str, str],
    scripts: list[list[str]],
) -> None:
    def _draw_ask(prompt: str, model: str = "sonnet") -> tuple[str, writers.Timing]:
        for cid, raw in drawings_by_id.items():
            if f"Brief: {cid}:" in prompt:
                return raw, {"first_text": 0.0, "first_line": 0.0, "done": 0.01, "tokens": 10}
        raise AssertionError(f"unexpected drawing prompt: {prompt[:120]}")

    monkeypatch.setattr(writers, "start", lambda model: Fake(scripts.pop(0), 0.0))
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (story.parse_plan(plan_text, 1, text_min=stage.FLOOR), plan_text))
    monkeypatch.setattr(writers, "ask_timed", _draw_ask)
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(words, "speak", _fake_speak)
    monkeypatch.setattr(frames, "render", lambda tl, d, out: out.write_bytes(b"pic"))
    monkeypatch.setattr(frames, "encode_audio", lambda s, out: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"mp4"))
    monkeypatch.setattr(sound, "track", lambda tl, spoken: (np.zeros(frames.frame_count(tl) * 800, np.float32),) * 2)


# 0. REFUSAL_IDS registration --------------------------------------------------------------------

def test_all_sync_and_lit_empty_label_ids_are_in_refusal_ids() -> None:
    for rid in sync.SYNC_IDS | {"lit_empty_label"}:
        assert rid in story.REFUSAL_IDS
        assert story.REFUSAL_IDS[rid].endswith(".")
    assert list(story.REFUSAL_IDS) == sorted(story.REFUSAL_IDS)


# 1. Number normaliser & refusal-class classifier tests ------------------------------------------

@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("minus 0.8", [Decimal("-0.8")]),
        ("negative 0.8", [Decimal("-0.8")]),
        ("-0.8", [Decimal("-0.8")]),
        ("−0.8", [Decimal("-0.8")]),
        ("Zero.", [Decimal("0")]),
        ("point six", [Decimal("0.6")]),
        ("point zero six", [Decimal("0.06")]),
        ("zero point eight", [Decimal("0.8")]),
        ("minus zero point eight", [Decimal("-0.8")]),
        ("negative point eight", [Decimal("-0.8")]),
        ("90 degrees", [Decimal("90")]),
        ("16 percent", [Decimal("16")]),
        ("16 per cent", [Decimal("16")]),
        ("16%", [Decimal("16")]),
        ("90°", [Decimal("90")]),
        ("1,000", [Decimal("1000")]),
        ("one thousand and one", [Decimal("1001")]),
        ("one hundred twelve", [Decimal("112")]),
        ("twenty", [Decimal("20")]),
        ("twenty-one", [Decimal("21")]),
        ("0.6, minus 0.8", [Decimal("0.6"), Decimal("-0.8")]),
        ("0.8 minus 0.6 gives 0.2", [Decimal("0.8"), Decimal("0.6"), Decimal("0.2")]),
        ("half the vectors", []),
        ("hundreds of dimensions", []),
        ("a few examples", []),
        ("first and second", []),
        ("1st, 2nd, 3rd, 4th", []),
        ("since the 1990s", []),
        ("UTF-8 and 1.23abc", []),
        ("v2, S2, k22, and H2O", []),
        ("SHA-256 and 1.2.3 and 100msx", []),
        ("100ms, 5s, 48px, 0.5s", [Decimal("100"), Decimal("5"), Decimal("48"), Decimal("0.5")]),
        ("192 dot 0 dot 2 dot 7", [Decimal("192")]),
        ("3 point 5", [Decimal("3.5")]),
        ("minus 3 point 5", [Decimal("-3.5")]),
        ("version 2 dot 1", [Decimal("2")]),
        ("two dot one", [Decimal("2")]),
    ],
)
def test_spoken_number_normaliser(text: str, expected: list[Decimal]) -> None:
    got = [sn.value for sn in sync.parse_spoken_numbers(text)]
    assert got == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("-0.8", [Decimal("-0.8")]),
        ("−0.8", [Decimal("-0.8")]),
        ("0.00", [Decimal("0")]),
        ("0.0", [Decimal("0")]),
        ("0", [Decimal("0")]),
        ("90°", [Decimal("90")]),
        ("90°C", [Decimal("90")]),
        ("16%", [Decimal("16")]),
        ("1,000", [Decimal("1000")]),
        ("0.8, 0.6", [Decimal("0.8"), Decimal("0.6")]),
        ("[0.8, 0.6]", [Decimal("0.8"), Decimal("0.6")]),
        ("(0.6, -0.8)", [Decimal("0.6"), Decimal("-0.8")]),
        ("0.48 - 0.48", [Decimal("0.48"), Decimal("0.48")]),
        ("0.96 vs 0.00", [Decimal("0.96"), Decimal("0")]),
        ("100ms", [Decimal("100")]),
        ("50px", [Decimal("50")]),
        ("16deg", [Decimal("16")]),
        ("100\u2009ms", [Decimal("100")]),
        ("0.8² + 0.6² = 1", [Decimal("0.8"), Decimal("0.6"), Decimal("1")]),
        ("192.0.2.7", [Decimal("192"), Decimal("0"), Decimal("2"), Decimal("7")]),
        ("IP: 192.0.2.7.", [Decimal("192"), Decimal("0"), Decimal("2"), Decimal("7")]),
        ("11 of 12", [Decimal("11"), Decimal("12")]),
        ("12:30", [Decimal("12"), Decimal("30")]),
        ("12/15", [Decimal("12"), Decimal("15")]),
        ("120", [Decimal("120")]),
        ("0.12", [Decimal("0.12")]),
        ("10.6", [Decimal("10.6")]),
        ("slot2", []),
        ("k22", []),
        ("k8", []),
        ("UTF-8", []),
        ("1st", []),
        ("1.23abc", []),
    ],
)
def test_screen_number_normaliser(text: str, expected: list[Decimal]) -> None:
    assert sync.extract_screen_numbers(text) == expected


@pytest.mark.parametrize(
    ("sentence", "film_data", "expected_all", "expected_refusal"),
    [
        # Counts, ordinals, vague words, pronouns, years, ordering labels -> neither lint nor refusal
        ("We draw two dimensions and one axis here.", frozenset({Decimal("1")}), [], []),
        ("Three documents arrive in step 2.", frozenset(), [], []),
        ("In 2024 models use hundreds of dimensions.", frozenset(), [], []),
        ("The closest one wins, cutting the work in half.", frozenset({Decimal("1")}), [], []),
        ("We draw two here, though real models use hundreds.", frozenset({Decimal("1")}), [], []),
        ("On 12 picks the judge agrees.", frozenset({Decimal("12")}), [], []),
        # Number words and single unsigned unitless non-decimal digits -> lint-only, NEVER refusal
        ("Every vector here has length one, so multiply.", frozenset({Decimal("1")}), [Decimal("1")], []),
        ("Zero.", frozenset({Decimal("0")}), [Decimal("0")], []),
        ("Bucket three holds 5.", frozenset({Decimal("3"), Decimal("5")}), [Decimal("3"), Decimal("5")], []),
        ("Bucket three holds 5.", frozenset({Decimal("5")}), [Decimal("5")], []),
        # Written figures (decimal, sign, unit, 2+ digits), spelled-out decimals, and dotted numbers -> refusal class
        (
            "0.8 times 0.6 gives 0.48.",
            frozenset(),
            [Decimal("0.8"), Decimal("0.6"), Decimal("0.48")],
            [Decimal("0.8"), Decimal("0.6"), Decimal("0.48")],
        ),
        (
            "It sits at minus 0.8 and 9 degrees.",
            frozenset(),
            [Decimal("-0.8"), Decimal("9")],
            [Decimal("-0.8"), Decimal("9")],
        ),
        (
            "A gain of 16 percent reaches 1,000.",
            frozenset(),
            [Decimal("16"), Decimal("1000")],
            [Decimal("16"), Decimal("1000")],
        ),
        ("The hash lands on 42.", frozenset(), [Decimal("42")], [Decimal("42")]),
        ("Point six equals zero point four eight.", frozenset(), [Decimal("0.6"), Decimal("0.48")], [Decimal("0.6"), Decimal("0.48")]),
        ("It drops to -5 now.", frozenset(), [Decimal("-5")], [Decimal("-5")]),
        ("It answers: 192 dot 0 dot 2 dot 7.", frozenset(), [Decimal("192")], [Decimal("192")]),
        ("Use version 2 dot 1 now.", frozenset(), [Decimal("2")], [Decimal("2")]),
        ("It weighs 3 point 5 kilograms.", frozenset(), [Decimal("3.5")], [Decimal("3.5")]),
    ],
)
def test_value_vs_count_and_refusal_classifier(
    sentence: str,
    film_data: frozenset[Decimal],
    expected_all: list[Decimal],
    expected_refusal: list[Decimal],
) -> None:
    assert [sn.value for sn in sync.spoken_values(sentence, film_data)] == expected_all
    assert [sn.value for sn in sync.refusal_values(sentence, film_data)] == expected_refusal


# 2. Check 1: unshown_value ----------------------------------------------------------------------

UNLABELLED_CARD_DRAWING = """\
part card pivot 100 100
 rect 16 40 168 120 r8 f=accent2
 part face pivot 100 100
  rect 24 56 152 88 r4 f=paper
 end
end
pose plain
pose lit | card f=accent | face y=-10
"""


def test_unshown_value_flags_missing_figures_rejects_copy_name_digits_and_marks_words_lint_only() -> None:
    plan = story.Plan(
        "Dot product",
        "Multiply coordinates and add.",
        "0.8 * 0.6 = 0.48; angle 90 degrees; zero; minus 0.8; 16 percent; length 1; key 22",
        "paper",
        {
            "meter": story.Member("meter", "the score meter", ("readout",), ("idle", "active"), "medium"),
            "key_card": story.Member("key_card", "a key card", ("face",), ("plain", "lit"), "small"),
        },
        {},
        (story.Head(1, "Scores.", (), "meter", "meter"),),
    )
    drawings = {
        "meter": cast.parse_drawing(METER_DRAWING, plan.cast["meter"]),
        "key_card": cast.parse_drawing(CARD_DRAWING, plan.cast["key_card"]),
    }
    ch = story.Chapter(
        1,
        ("one",),
        (
            # Refusal finding: 0.8 and 0.6 spoken as written figures, only 0.48 on screen.
            _sent(
                "0.8 times 0.6 gives 0.48.",
                0,
                Pose(_inst("meter"), PoseName("active"), value="0.48"),
            ),
            # Lint-only finding: number word "one" (not refused!).
            _sent(
                "Every vector here has length one.",
                0,
                Pose(_inst("meter"), PoseName("idle")),
            ),
            # Non-finding: both numbers in one bracketed text "[0.8, 0.6]".
            _sent(
                "The pair is 0.8, 0.6.",
                0,
                Light(_inst("meter"), PartName("readout"), value="[0.8, 0.6]"),
            ),
            # Non-finding: cross-form matches ("Zero." vs "0.00", "minus 0.8" vs "−0.8", "90 degrees" vs "90°", "16 percent" vs "16%").
            _sent(
                "Zero and minus 0.8 at 90 degrees and 16 percent.",
                0,
                Light(_inst("meter"), PartName("readout"), value="0.00, −0.8, 90°, 16%"),
            ),
            # Refusal finding: copy name `k22` is an alphanumeric identifier, NOT the standalone number 22.
            _sent(
                "Now 22 arrives.",
                0,
                Pose(_inst("key_card", "k22"), PoseName("plain")),
            ),
            # Non-finding: giving the copy an explicit value (22) shows 22 on screen.
            _sent(
                "Key 22 is now stamped.",
                0,
                Pose(_inst("key_card", "k22"), PoseName("lit"), value="22"),
            ),
            # Non-finding: counts, half, step 2, year 2024, hundreds.
            _sent(
                "Two vectors in step 2 take half the time in 2024, though models use hundreds.",
                0,
                Pose(_inst("meter"), PoseName("idle")),
            ),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.unshown_value(seens)
    assert [(f.chapter, f.sentence, f.who, f.lint_only) for f in found] == [
        (1, 1, "0.8", False),
        (1, 1, "0.6", False),
        (1, 2, "one", True),
        (1, 5, "22", False),
    ]
    assert "(lint only)" not in found[0].says
    assert "0.8 times 0.6 gives 0.48." in found[0].says
    assert "(lint only)" in found[2].says

    # Single-chapter refusal check refuses only the written figures, never the number word.
    refs = sync.chapter_refusals(seens[0].tl, ch, plan, drawings, seens[0].spoken)
    assert [(r.id, r.line) for r in refs] == [
        ("unshown_value", 1),
        ("unshown_value", 1),
        ("unshown_value", 5),
    ]


def test_unshown_value_dotted_and_joined_numbers_and_figure_fixture() -> None:
    """Whole-run matching (192 in 192.0.2.7; 12 in 11 of 12, 12:30, 12/15, not 120 or 0.12),
    decimal matching (0.6 in 0.6, 0.8 and [0.6, 0.8], not 10.6), and spoken dotted/point phrases."""
    plan = story.Plan(
        "Dotted and joined numbers",
        "Match whole runs and decimals accurately.",
        "192.0.2.7; 12; 0.6; 3.5; 2.1",
        "paper",
        {
            "meter": story.Member("meter", "the readout", ("readout",), ("idle", "active"), "medium"),
        },
        {},
        (story.Head(1, "Numbers.", (), "meter", "meter"),),
    )
    drawings = {"meter": cast.parse_drawing(METER_DRAWING, plan.cast["meter"])}
    ch = story.Chapter(
        1,
        ("match", "miss"),
        (
            # Non-findings: whole runs & decimals present in joined/dotted/bracketed texts.
            _sent("It answers: 192 dot 0 dot 2 dot 7.", 0, Light(_inst("meter"), PartName("readout"), value="192.0.2.7")),
            _sent("The prefix is 192.", 0, Light(_inst("meter"), PartName("readout"), value="192.0.2.7")),
            _sent("Count 12 here.", 0, Light(_inst("meter"), PartName("readout"), value="11 of 12")),
            _sent("At 12 now.", 0, Light(_inst("meter"), PartName("readout"), value="12:30")),
            _sent("Ratio 12 holds.", 0, Light(_inst("meter"), PartName("readout"), value="12/15")),
            _sent("Coordinate 0.6 sits first.", 0, Light(_inst("meter"), PartName("readout"), value="[0.6, 0.8]")),
            _sent("Value 3 point 5 matches.", 0, Light(_inst("meter"), PartName("readout"), value="3.5")),
            _sent("Use version 2 dot 1.", 0, Light(_inst("meter"), PartName("readout"), value="2.1")),
            _sent("Or version 2 dot 1 major.", 0, Light(_inst("meter"), PartName("readout"), value="2")),
            # True findings: substring digits and non-matching decimals must NOT match.
            _sent("Count 12 fails on one hundred twenty.", 1, Light(_inst("meter"), PartName("readout"), value="120")),
            _sent("Count 12 fails on decimal.", 1, Light(_inst("meter"), PartName("readout"), value="0.12")),
            _sent("Decimal 0.6 fails on ten point six.", 1, Light(_inst("meter"), PartName("readout"), value="10.6")),
            _sent("Decimal 3 point 5 fails on three.", 1, Light(_inst("meter"), PartName("readout"), value="3")),
            _sent("Version 2 dot 1 fails on twenty.", 1, Light(_inst("meter"), PartName("readout"), value="20")),
            _sent("Address 192 dot 0 dot 2 dot 7 fails.", 1, Light(_inst("meter"), PartName("readout"), value="1920")),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.unshown_value(seens)
    assert [(f.sentence, f.who, f.lint_only) for f in found] == [
        (10, "12", False),
        (11, "12", False),
        (12, "0.6", False),
        (13, "3 point 5", False),
        (14, "2 dot 1", False),
        (15, "192 dot 0 dot 2 dot 7", False),
    ]

    # Real fixture `incremental/fixtures/figure`: 192.0.2.7 is on `figure dns.note`, so ZERO findings.
    _, _, _, fig_seens = _stage_folder(INC_FIXTURES / "figure")
    assert sync.unshown_value(fig_seens) == []
    fig_rows = sync.sentence_texts(fig_seens)
    assert any(e["source"].startswith("window ") for e in fig_rows[0]["sources"])
    assert any(
        e["text"] == "192.0.2.7" and e["source"] == "figure dns.note"
        for e in fig_rows[9]["sources"]
    )


def test_chain_fixture_copy_names_and_unshown_values() -> None:
    """In `tests/fixtures/chain`, `key_card` declares a `label`, so the renderer (`stage._label_words`
    + `cast._words`) literally draws `k22` and `k8` on the cards; however, `k22`/`k8` are copy
    identifiers rather than standalone numbers, so 12, 22 and 8 are reported as unshown."""
    _, _, drawings, seens = _stage_folder(FIXTURES / "chain")
    # Confirm against the actual rendered SVG frame at s17 that `k22` and `k8` are drawn by the renderer.
    s17_mid = sum(seens[0].tl.sentences[16]) / 2.0
    svg_texts = [t for t, *_ in lint.read(stage.frame(seens[0].tl, drawings, round(s17_mid * stage.FPS)))[0]]
    assert "k22" in svg_texts and "k8" in svg_texts and "2" in svg_texts

    rows = sync.sentence_texts(seens)
    s17_sources = {(e["text"], e["source"]) for e in rows[16]["sources"]}
    assert ("k22", "key_card:k22.number copy label") in s17_sources
    assert ("k8", "key_card:k8.number copy label") in s17_sources
    assert ("2", "key_card.number value") in s17_sources
    assert ("2", "key_card:k22.number value") in s17_sources
    assert ("0", "bucket_row.bucket_0 drawing") in s17_sources

    found = sync.unshown_value(seens)
    got = {(f.sentence, f.who, f.lint_only) for f in found}
    assert (7, "22", False) in got
    assert (9, "12", False) in got
    assert (14, "8", True) in got
    assert (17, "12", False) in got
    assert (17, "22", False) in got
    assert (17, "8", True) in got


def test_copy_without_label_renders_no_copy_name_in_frame_or_texts() -> None:
    """When a copy's drawing has no `label`, the renderer draws no text for the copy name,
    `sentence_texts` omits it, and `unshown_value` flags the spoken number."""
    plan = story.Plan(
        "Unlabelled copy",
        "An unlabelled copy shows only its values.",
        "key 22",
        "paper",
        {
            "key_card": story.Member("key_card", "a plain card", ("face",), ("plain", "lit"), "small"),
        },
        {},
        (story.Head(1, "Copy.", (), "key_card", "key_card"),),
    )
    drawings = {"key_card": cast.parse_drawing(UNLABELLED_CARD_DRAWING, plan.cast["key_card"])}
    ch = story.Chapter(
        1,
        ("one",),
        (_sent("Now 22 arrives.", 0, Pose(_inst("key_card", "22"), PoseName("plain"))),),
    )
    seens = _stage_film(plan, [ch], drawings)
    mid = sum(seens[0].tl.sentences[0]) / 2.0
    svg_texts = [t for t, *_ in lint.read(stage.frame(seens[0].tl, drawings, round(mid * stage.FPS)))[0]]
    assert svg_texts == []
    rows = sync.sentence_texts(seens)
    assert rows[0]["texts"] == [] and rows[0]["sources"] == []
    found = sync.unshown_value(seens)
    assert [(f.sentence, f.who, f.lint_only) for f in found] == [(1, "22", False)]


def test_unshown_value_example_uses_digits_end_cue_and_visible_member_part() -> None:
    """Refusal examples format spoken figures as digits, cue on the word the figure ends on,
    and name a real visible member and part of that sentence."""
    plan = story.Plan(
        "Dot product",
        "Show spoken figures in digits.",
        "0.8 * 0.6 = 0.48; 3.5; 31 degrees; 192.0.2.7",
        "paper",
        {
            "doc_tube": story.Member("doc_tube", 'document "patch a tube"', ("score",), ("plain", "lit"), "medium"),
        },
        {},
        (story.Head(1, "Scores.", (), "doc_tube", "doc_tube"),),
    )
    score_card = CARD_DRAWING.replace("part face", "part score").replace("face y=-10", "score y=-10")
    drawings = {"doc_tube": cast.parse_drawing(score_card, plan.cast["doc_tube"])}
    ch = story.Chapter(
        1,
        ("one",),
        (
            _sent(
                'For "patch a tube", point eight times point six gives point four eight.',
                0,
                Light(_inst("doc_tube"), PartName("score"), value="0.48 + 0.48"),
            ),
            _sent(
                "It weighs 3 point 5 and heats to 31 degrees.",
                0,
                Pose(_inst("doc_tube"), PoseName("lit")),
            ),
            _sent(
                "It answers: 192 dot 0 dot 2 dot 7.",
                0,
                Pose(_inst("doc_tube"), PoseName("plain")),
            ),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.unshown_value(seens)
    by_who = {(f.sentence, f.who): f for f in found}
    assert (1, "point eight") in by_who and (1, "point six") in by_who
    assert "`> doc_tube.score (0.8) @eight`" in by_who[(1, "point eight")].fix
    assert "`> doc_tube.score (0.6) @six`" in by_who[(1, "point six")].fix
    assert "member.part" not in by_who[(1, "point eight")].fix
    assert "(point eight)" not in by_who[(1, "point eight")].fix
    assert "`> doc_tube.score (3.5) @5`" in by_who[(2, "3 point 5")].fix
    assert "`> doc_tube.score (31°) @degrees`" in by_who[(2, "31 degrees")].fix
    assert "`> doc_tube.score (192.0.2.7) @7`" in by_who[(3, "192 dot 0 dot 2 dot 7")].fix


# 3. Check 2: named_offscreen --------------------------------------------------------------------

def test_named_offscreen_true_finding_widened_on_screen_name_and_non_findings() -> None:
    plan = story.Plan(
        "Offscreen names",
        "Named members or their name text stay visible when named.",
        "score 0.5",
        "paper",
        {
            "doc_a": story.Member("doc_a", 'document A "bike puncture"', ("face",), ("plain", "lit"), "small"),
            "doc_b": story.Member("doc_b", 'document B "flat white"', ("face",), ("plain", "lit"), "small"),
            "space": story.Member("space", "the space", ("origin", "query_arrow", "coffee_arrow"), ("empty", "filled"), "wide"),
        },
        {},
        (story.Head(1, "Names.", (), "doc_a", "space"),),
    )
    drawings = {
        "doc_a": cast.parse_drawing(CARD_DRAWING, plan.cast["doc_a"]),
        "doc_b": cast.parse_drawing(CARD_DRAWING, plan.cast["doc_b"]),
        "space": cast.parse_drawing(SPACE_RECT_DRAWING, plan.cast["space"]),
    }
    ch = story.Chapter(
        1,
        ("one", "two"),
        (
            # Non-finding: doc_a is visible.
            _sent("Bike puncture arrives first.", 0, Pose(_inst("doc_a"), PoseName("plain"))),
            # Non-finding: doc_b enters and is visible.
            _sent("Flat white arrives beside it.", 0, Pose(_inst("doc_b"), PoseName("plain"))),
            # Non-finding: doc_b exits during this sentence (visible for part of the sentence).
            _sent("Flat white steps off stage now.", 0, Exit(_inst("doc_b"), cue=2)),
            # True finding: doc_b is off screen and "flat white" is nowhere on screen.
            _sent("Flat white goes through the model.", 0, Pose(_inst("space"), PoseName("filled"))),
            # Non-finding (widened rule!): doc_b is still off screen, but "flat white" appears on a visible part!
            _sent(
                "Flat white points along the lower arrow.",
                0,
                Light(_inst("space"), PartName("coffee_arrow"), value="flat white"),
            ),
            # Non-finding: sentence explicitly says flat white is absent/gone.
            _sent("Flat white is gone from the screen.", 1, Pose(_inst("doc_a"), PoseName("plain"))),
            # Non-finding: sentence says missed.
            _sent("Keyword search missed flat white completely.", 1, Pose(_inst("doc_a"), PoseName("lit"))),
            # Non-finding: whole-word guard (does not match substring).
            _sent("We inflate the vector here.", 1, Light(_inst("doc_a"), PartName("face"))),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.named_offscreen(seens)
    assert [(f.chapter, f.sentence, f.who, f.lint_only) for f in found] == [(1, 4, "doc_b", False)]
    assert "Flat white goes through the model." in found[0].says
    assert "doc_b.exit" in found[0].fix
    assert "flat white" in found[0].fix
    assert "drop" in found[0].fix


# 4. Check 3: shown_unnamed (lint-only + hash s2 regression) -------------------------------------

def test_shown_unnamed_cross_chapter_member_and_allowances() -> None:
    plan = story.Plan(
        "Intro order",
        "Introduce members and values before showing them.",
        "value 1001, value 99",
        "paper",
        {
            "lead": story.Member("lead", 'opening card "alpha card"', ("face",), ("plain", "lit"), "small"),
            "late": story.Member("late", 'later card "beta card"', ("face",), ("plain", "lit"), "small"),
            "backdrop": story.Member("backdrop", 'a quiet box "silent engine"', ("face",), ("plain", "lit"), "small"),
        },
        {},
        (
            story.Head(1, "Part one.", (), "lead", "late"),
            story.Head(2, "Part two.", (), "late", "late"),
        ),
    )
    drawings = {
        "lead": cast.parse_drawing(CARD_DRAWING, plan.cast["lead"]),
        "late": cast.parse_drawing(CARD_DRAWING, plan.cast["late"]),
        "backdrop": cast.parse_drawing(CARD_DRAWING, plan.cast["backdrop"]),
    }
    ch1 = story.Chapter(
        1,
        ("opening", "middle"),
        (
            # Opening-sentence allowance: `lead` visible at film s1 (g=0), named in s2 of the same beat.
            _sent("First we set up the picture.", 0, Pose(_inst("lead"), PoseName("plain"))),
            # `backdrop` never named anywhere -> backdrop allowance (not a finding).
            _sent("The alpha card sits beside a box.", 0, Pose(_inst("backdrop"), PoseName("plain"))),
            # Cross-chapter lint-only finding: `late` ("beta card") and value 99 shown in ch1 beat 1, named in ch2.
            _sent("Another card joins with a preview.", 1, Pose(_inst("late"), PoseName("plain"), value="99")),
            # 1-sentence same-beat value lead allowance: value 1001 shown in s4 and spoken in s5.
            _sent("An answer waits on the card.", 1, Light(_inst("lead"), PartName("face"), value="1001")),
            _sent("The answer is 1001.", 1, Pose(_inst("lead"), PoseName("lit"))),
        ),
    )
    ch2 = story.Chapter(
        2,
        ("payoff",),
        (
            _sent("Now beta card finally speaks with 99.", 0, Pose(_inst("late"), PoseName("lit"))),
        ),
    )
    seens = _stage_film(plan, [ch1, ch2], drawings)
    found = sync.shown_unnamed(seens)
    got = {(f.chapter, f.sentence, f.who) for f in found}
    assert (1, 3, "late") in got
    assert all(f.lint_only and "(lint only)" in f.says for f in found)
    assert not any(f.who == "lead" for f in found)
    assert not any(f.who == "backdrop" for f in found)
    assert not any("1001" in f.says for f in found)
    # Never a refusal in check_chapter.
    assert not any(r.id == "shown_unnamed" for r in sync.chapter_refusals(seens[0].tl, ch1, plan, drawings, seens[0].spoken))


def test_shown_unnamed_hidden_value_part_revealed_naked() -> None:
    plan = story.Plan(
        "Arrows",
        "Reveal each arrow when named.",
        "(0.6, 0.8), (0.8, 0.6)",
        "paper",
        {
            "space": story.Member("space", "the plane", ("origin", "arrow_a", "arrow_b"), ("empty", "filled"), "wide"),
        },
        {},
        (story.Head(1, "Arrows.", (), "space", "space"),),
    )
    drawings = {"space": cast.parse_drawing(ARROWS_DRAWING, plan.cast["space"])}
    ch = story.Chapter(
        1,
        ("plane", "second"),
        (
            _sent("Here is an empty plane.", 0, Pose(_inst("space"), PoseName("empty"))),
            # `filled` reveals BOTH arrow_a and arrow_b, but only arrow_a (0.6, 0.8) is named here;
            # arrow_b carries (0.8, 0.6) (different order!) and is not named until s3 in the next beat.
            _sent(
                "First arrow lands at 0.6, 0.8.",
                0,
                Pose(_inst("space"), PoseName("filled")),
                Light(_inst("space"), PartName("arrow_a"), value="0.6, 0.8"),
            ),
            _sent(
                "Second arrow lands at 0.8, 0.6.",
                1,
                Light(_inst("space"), PartName("arrow_b"), value="0.8, 0.6"),
            ),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.shown_unnamed(seens)
    assert [(f.chapter, f.sentence, f.who, f.lint_only) for f in found] == [(1, 2, "space.arrow_b", True)]
    assert "(lint only)" in found[0].says


def test_shown_unnamed_hash_fixture_does_not_misattribute_copy_values_at_s2() -> None:
    """In `tests/fixtures/hash`, `table.bucket_3` shows `3` at s2 while `card:ant` enters at s8:
    `shown_unnamed` must not blame `card` for `3` or `ant 3` at s2."""
    _, _, _, seens = _stage_folder(FIXTURES / "hash")
    found = sync.shown_unnamed(seens)
    assert not any(f.sentence == 2 and f.who.startswith("card") for f in found), found


# 5. Check 4: widened lit_empty_label & shape-only wordless_part ---------------------------------

def test_wordless_part_shape_only_catches_containers_and_ignores_name_only_objects() -> None:
    plan = story.Plan(
        "Containers",
        "Every visible word container holds words.",
        "value 10",
        "paper",
        {
            "pill_empty": story.Member("pill_empty", 'card "alpha"', ("word_tag",), ("plain", "tagged"), "small"),
            "pill_full": story.Member("pill_full", 'card "beta"', ("word_tag",), ("plain", "tagged"), "small"),
            "pill_hidden": story.Member("pill_hidden", 'card "gamma"', ("word_tag",), ("plain", "tagged"), "small"),
            "bracket_empty": story.Member("bracket_empty", 'card "delta"', ("note_mark",), ("plain", "quiet"), "small"),
            "tag_empty": story.Member("tag_empty", 'card "omega"', ("price_tag",), ("plain", "lit"), "small"),
            "non_cont": story.Member(
                "non_cont",
                'box "props"',
                ("flag_tag", "reason_tag", "ballot_box", "plain_bar"),
                ("idle", "active"),
                "medium",
            ),
            "host": story.Member("host", 'machine "encoder"', ("input_slot",), ("idle", "busy"), "medium"),
        },
        {},
        (story.Head(1, "Parts.", (), "pill_empty", "host"),),
    )
    drawings = {
        "pill_empty": cast.parse_drawing(PILL_CARD_DRAWING, plan.cast["pill_empty"]),
        "pill_full": cast.parse_drawing(PILL_CARD_DRAWING, plan.cast["pill_full"]),
        "pill_hidden": cast.parse_drawing(PILL_CARD_DRAWING, plan.cast["pill_hidden"]),
        "bracket_empty": cast.parse_drawing(BRACKET_CARD_DRAWING, plan.cast["bracket_empty"]),
        "tag_empty": cast.parse_drawing(TAG_CARD_DRAWING, plan.cast["tag_empty"]),
        "non_cont": cast.parse_drawing(NON_CONTAINER_DRAWING, plan.cast["non_cont"]),
        "host": cast.parse_drawing(DOCK_HOST_DRAWING, plan.cast["host"]),
    }
    ch = story.Chapter(
        1,
        ("a", "b"),
        (
            # pill_empty shows word_tag with no value (unlit) -> lint-only wordless_part, NOT lit_empty_label.
            _sent("Alpha shows a pill.", 0, Pose(_inst("pill_empty"), PoseName("tagged"))),
            # pill_full lights word_tag WITH a value -> NON-FINDING for both wordless_part and lit_empty_label.
            _sent(
                "Beta fills its pill with ok.",
                0,
                Pose(_inst("pill_full"), PoseName("tagged")),
                Light(_inst("pill_full"), PartName("word_tag"), value="ok"),
            ),
            # pill_hidden stays in `plain` where word_tag is hidden -> NON-FINDING.
            _sent("Gamma keeps its pill hidden.", 0, Pose(_inst("pill_hidden"), PoseName("plain"))),
            # bracket_empty lights note_mark with NO value -> BOTH wordless_part (lint only) AND lit_empty_label (refusal)!
            _sent("Delta lights an empty bracket.", 1, Light(_inst("bracket_empty"), PartName("note_mark"))),
            # tag_empty shows an empty pointed tag -> lint-only wordless_part.
            _sent("Omega shows an empty tag.", 1, Pose(_inst("tag_empty"), PoseName("plain"))),
            # non_cont lights flag_tag (3-vertex pennant), reason_tag (rect with X), ballot_box, plain_bar -> ALL NON-FINDINGS!
            _sent(
                "Props light their non-container shapes.",
                1,
                Light(_inst("non_cont"), PartName("flag_tag")),
                Light(_inst("non_cont"), PartName("plain_bar")),
            ),
            _sent(
                "Props light the other non-container shapes.",
                1,
                Light(_inst("non_cont"), PartName("reason_tag")),
                Light(_inst("non_cont"), PartName("ballot_box")),
            ),
            # host.input_slot is a docking target for Move -> NON-FINDING.
            _sent(
                "Encoder receives gamma in its slot.",
                1,
                Pose(_inst("host"), PoseName("busy")),
                Move(_inst("pill_hidden"), Target(_inst("host"), PartName("input_slot"))),
            ),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.wordless_part(seens)
    assert {(f.chapter, f.sentence, f.who) for f in found} == {
        (1, 1, "pill_empty.word_tag"),
        (1, 4, "bracket_empty.note_mark"),
        (1, 5, "tag_empty.price_tag"),
    }
    assert all(f.lint_only and "(lint only)" in f.says for f in found)

    # Widened lit_empty_label refuses ONLY the lit empty bracket, NOT unlit pills/tags and NOT non-containers!
    lit_faults = sync.lit_empty_container_faults(seens[0].tl, ch, plan, drawings, seens[0].spoken)
    assert [(k, who) for k, _, _, who, _ in lit_faults] == [(3, "bracket_empty.note_mark")]
    assert "bracket" in lit_faults[0][4]
    assert "(text)" in lit_faults[0][4]

    # lint.hidden_or_empty reports the same lit_empty_label finding.
    lint_lit = [f for f in lint.hidden_or_empty(seens[0]) if f.rule == "lit_empty_label"]
    assert [(f.sentence, f.who) for f in lint_lit] == [(3, "bracket_empty.note_mark")]


def test_wordless_part_figure_svg_empty_vs_filled_pill() -> None:
    empty_svg = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">
  <g id="card">
    <rect x="200" y="300" width="500" height="300" rx="16" fill="accent2" stroke="ink" stroke-width="4"/>
    <text id="card_title" x="450" y="460" font-family="Geist" font-size="48" text-anchor="middle" fill="ink">demo</text>
  </g>
  <rect id="empty_pill" x="1000" y="400" width="320" height="80" rx="20" fill="accent2" stroke="ink" stroke-width="4"/>
</svg>
"""
    filled_svg = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">
  <g id="card">
    <rect x="200" y="300" width="500" height="300" rx="16" fill="accent2" stroke="ink" stroke-width="4"/>
    <text id="card_title" x="450" y="460" font-family="Geist" font-size="48" text-anchor="middle" fill="ink">demo</text>
  </g>
  <g id="full_pill">
    <rect x="1000" y="400" width="320" height="80" rx="20" fill="accent2" stroke="ink" stroke-width="4"/>
    <text x="1160" y="454" font-family="Geist" font-size="48" text-anchor="middle" fill="ink">ready</text>
  </g>
</svg>
"""
    plan_txt = """\
T Figure container check
R Every pill drawn in a figure holds words.
X demo score 10
L paper
C dummy | a card | face | plain, lit | small
F demo | a diagram with a pill
H 1 Show the diagram. | | opens: demo | closes: demo
"""
    for svg_src, expect in ((empty_svg, [(1, 1, "demo.empty_pill", True)]), (filled_svg, [])):
        plan = story.parse_plan(plan_txt, 1, {"demo": svg_src})
        drawings = {"dummy": cast.parse_drawing(CARD_DRAWING, plan.cast["dummy"])}
        ch = story.Chapter(
            1,
            ("show",),
            (_sent("Look at the diagram here.", 0, LightInDiagram(DiagramId("demo"), (PartName("card"),))),),
            figures=("demo",),
        )
        seens = _stage_film(plan, [ch], drawings)
        found = sync.wordless_part(seens)
        assert [(f.chapter, f.sentence, f.who, f.lint_only) for f in found] == expect


# 6. End-to-end make & redo refusal + repair tests -----------------------------------------------

_MAKE_PLAN = """\
T Vector search matches meaning
R Meaning turns into arrows whose angle measures closeness.
X query score 0.48
L paper
C query | the search query "fix flat tyre" | face | plain, lit | medium
C doc_b | the coffee document "flat white" | word_tag | plain, tagged | medium
C space | a coordinate space | origin, query_arrow, coffee_arrow | empty, filled | wide
H 1 Meaning turns into arrows. | | opens: query | closes: space
"""

_MAKE_BASE_CH = """\
B First idea.
S Vector search starts with the query card and the coordinate space waiting clearly on the stage.
> query.plain
> space.filled
S The plain card holds its standing words so the viewer always knows which phrase is active.
> query.face
S The encoder maps that phrase into a single arrow pointing out across the bright coordinate space.
> space.query_arrow
B Second idea.
S Now the second document enters beside the coordinate space so we can compare both phrases directly.
> doc_b.plain
S The model turns the second phrase into its own arrow pointing downward from the shared origin.
> space.coffee_arrow
S The card then steps off stage while the coordinate space keeps both arrows clearly in view.
> doc_b.exit
B Third idea.
S Comparing the two arrows gives a clear score right beside the coordinate space on the stage.
> space.query_arrow (0.48) @score
S Both arrows stay readable from start to finish without hiding any part or crowding the frame.
> space.origin
S That leaves vector search and its matching arrows clear together on the final frame of film.
> query.plain
"""


def test_make_and_redo_refuse_unshown_value_and_accept_repaired_answer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_ch = _MAKE_BASE_CH.replace(
        "S Comparing the two arrows gives a clear score right beside the coordinate space on the stage.\n"
        "> space.query_arrow (0.48) @score\n",
        "S Multiplying the two matching coordinates gives 0.48 right beside the coordinate space on the stage.\n"
        "> space.query_arrow @stage\n",
    )
    good_ch = bad_ch.replace("> space.query_arrow @stage\n", "> space.query_arrow (0.48) @0.48\n")
    drawings_by_id = {"query": CARD_DRAWING, "doc_b": PILL_CARD_DRAWING, "space": SPACE_RECT_DRAWING}

    # 1. `make` refuses the first answer with `unshown_value`, then accepts the repaired answer.
    out = tmp_path / "make_unshown"
    _patch_make_runtime(monkeypatch, _MAKE_PLAN, drawings_by_id, [[bad_ch, good_ch]])
    asyncio.run(make.make("Vector search", 1, out))
    assert (out / "film.mp4").is_file()
    rows = [
        json.loads(ln)
        for ln in (out / "attempts.jsonl").read_text().splitlines()
        if json.loads(ln)["for"] == "chapter"
    ]
    assert len(rows) == 2
    assert rows[0]["accepted"] is False and rows[0]["repair"] is False
    assert rows[0]["refusals"][0]["id"] == "unshown_value"
    assert "0.48" in rows[0]["refusals"][0]["reason"]
    assert "Multiplying the two matching coordinates gives 0.48" in rows[0]["refusals"][0]["reason"]
    assert rows[1]["accepted"] is True and rows[1]["repair"] is True

    # 2. `redo` also refuses `unshown_value` on its first answer and accepts the repair.
    _patch_make_runtime(monkeypatch, _MAKE_PLAN, drawings_by_id, [[bad_ch, good_ch]])
    asyncio.run(make.redo(out, 1, "keep 0.48 shown"))
    redo_rows = [
        json.loads(ln)
        for ln in (out / "attempts.jsonl").read_text().splitlines()
        if json.loads(ln)["command"] == "redo" and json.loads(ln)["for"] == "chapter"
    ]
    assert len(redo_rows) == 2
    assert redo_rows[0]["accepted"] is False and redo_rows[0]["refusals"][0]["id"] == "unshown_value"
    assert redo_rows[1]["accepted"] is True and redo_rows[1]["repair"] is True


def test_make_refuses_named_offscreen_and_accepts_name_written_on_visible_part(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_ch = _MAKE_BASE_CH.replace(
        "S Comparing the two arrows gives a clear score right beside the coordinate space on the stage.\n"
        "> space.query_arrow (0.48) @score\n",
        "S Flat white points along the lower arrow right beside the coordinate space on the stage.\n"
        "> space.coffee_arrow @arrow\n",
    )
    good_ch = bad_ch.replace("> space.coffee_arrow @arrow\n", "> space.coffee_arrow (flat white) @white\n")
    drawings_by_id = {"query": CARD_DRAWING, "doc_b": PILL_CARD_DRAWING, "space": SPACE_RECT_DRAWING}

    out = tmp_path / "make_offscreen"
    _patch_make_runtime(monkeypatch, _MAKE_PLAN, drawings_by_id, [[bad_ch, good_ch]])
    asyncio.run(make.make("Vector search", 1, out))
    assert (out / "film.mp4").is_file()
    rows = [
        json.loads(ln)
        for ln in (out / "attempts.jsonl").read_text().splitlines()
        if json.loads(ln)["for"] == "chapter"
    ]
    assert len(rows) == 2
    assert rows[0]["accepted"] is False and rows[0]["refusals"][0]["id"] == "named_offscreen"
    reason = rows[0]["refusals"][0]["reason"]
    assert "Flat white points along the lower arrow" in reason
    assert "flat white" in reason and "doc_b.exit" in reason and "drop" in reason
    assert rows[1]["accepted"] is True and rows[1]["repair"] is True


def test_make_refuses_lit_empty_container_under_lit_empty_label_and_accepts_words(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_ch = (
        _MAKE_BASE_CH
        .replace("> doc_b.plain\n", "> doc_b.tagged\n", 1)
        .replace("> space.coffee_arrow\n", "> doc_b.word_tag @phrase\n", 1)
    )
    good_ch = bad_ch.replace("> doc_b.word_tag @phrase\n", "> doc_b.word_tag (flat) @phrase\n")
    drawings_by_id = {"query": CARD_DRAWING, "doc_b": PILL_CARD_DRAWING, "space": SPACE_RECT_DRAWING}

    out = tmp_path / "make_empty_pill"
    _patch_make_runtime(monkeypatch, _MAKE_PLAN, drawings_by_id, [[bad_ch, good_ch]])
    asyncio.run(make.make("Vector search", 1, out))
    assert (out / "film.mp4").is_file()
    rows = [
        json.loads(ln)
        for ln in (out / "attempts.jsonl").read_text().splitlines()
        if json.loads(ln)["for"] == "chapter"
    ]
    assert len(rows) == 2
    assert rows[0]["accepted"] is False and rows[0]["refusals"][0]["id"] == "lit_empty_label"
    reason = rows[0]["refusals"][0]["reason"]
    assert "doc_b.word_tag" in reason and "pill" in reason and "(text)" in reason
    assert rows[1]["accepted"] is True and rows[1]["repair"] is True


# 7. Part 4 offline fixture (tests/fixtures/sync/part4/) -----------------------------------------

def test_part4_fixture_refusals_and_lint_only_checks() -> None:
    plan, chapters_with_text, drawings, seens = _stage_folder(PART4)
    ch1, ch1_text = chapters_with_text[0]
    ch2, ch2_text = chapters_with_text[1]

    # Chapter 1 refusals: `lit_empty_label` on query.word_flat (s2) and doc_b.word_flat (s3),
    # and `named_offscreen` on "Flat white goes through the very same model." (s8).
    ch1_refs = sync.chapter_refusals(seens[0].tl, ch1, plan, drawings, seens[0].spoken, text=ch1_text)
    ch1_lit = [r for r in ch1_refs if r.id == "lit_empty_label"]
    assert any("query.word_flat" in r.reason and "bracket" in r.reason for r in ch1_lit), ch1_lit
    assert any("doc_b.word_flat" in r.reason and "pill" in r.reason for r in ch1_lit), ch1_lit
    ch1_off = [r for r in ch1_refs if r.id == "named_offscreen"]
    assert any("Flat white goes through the very same model" in r.reason for r in ch1_off), ch1_off

    # Chapter 2 refusals: `unshown_value` on "0.8 times 0.6 gives 0.48" and "Then 0.6 times 0.8 adds another 0.48",
    # and NOT on "length one" (lint-only).
    ch2_refs = sync.chapter_refusals(seens[1].tl, ch2, plan, drawings, seens[1].spoken, text=ch2_text)
    ch2_unshown = [r for r in ch2_refs if r.id == "unshown_value"]
    assert any("0.8 times 0.6 gives 0.48" in r.reason for r in ch2_unshown), ch2_unshown
    assert any("Then 0.6 times 0.8 adds another 0.48" in r.reason for r in ch2_unshown), ch2_unshown
    assert not any("length one" in r.reason for r in ch2_unshown), ch2_unshown

    # Hard lint reports widened `lit_empty_label` on query.word_flat (s2) and doc_b.word_flat (s3).
    part4_hard_lit = [(f.sentence + 1, f.who) for f in lint.hidden_or_empty(seens[0]) if f.rule == "lit_empty_label"]
    assert (2, "query.word_flat") in part4_hard_lit
    assert (3, "doc_b.word_flat") in part4_hard_lit

    # Check 4 (lint-only): empty bracket on query.word_flat (ch1 s1) and empty pill on doc_b.word_flat (ch1 s3).
    wordless = sync.wordless_part(seens)
    assert [(f.chapter, f.sentence, f.who, f.lint_only) for f in wordless] == [
        (1, 1, "query.word_flat", True),
        (1, 3, "doc_b.word_flat", True),
    ]

    # Check 1 (whole film): `one` at s19 is lint-only; `0.8`/`0.6` at s20 and `0.6`/`0.8` at s21 are refusal-class.
    unshown = sync.unshown_value(seens)
    unshown_triples = {(f.chapter, f.sentence, f.who, f.lint_only) for f in unshown}
    assert {
        (2, 19, "one", True),
        (2, 20, "0.8", False),
        (2, 20, "0.6", False),
        (2, 21, "0.6", False),
        (2, 21, "0.8", False),
    } <= unshown_triples
    assert not any(f.sentence in (9, 10, 11, 12, 18, 22, 23, 24, 25, 26) for f in unshown)

    # Check 2 (whole film): named_offscreen catches doc_b after early exit (ch1 s8) and off-screen names.
    offscreen = sync.named_offscreen(seens)
    offscreen_pairs = {(f.chapter, f.sentence, f.who, f.lint_only) for f in offscreen}
    assert {
        (1, 8, "doc_b", False),
        (1, 10, "doc_a", False),
        (1, 11, "doc_b", False),
        (1, 13, "doc_a", False),
        (1, 15, "doc_b", False),
    } <= offscreen_pairs

    # Check 3 (lint-only): shown_unnamed catches coffee_arrow and query_arrow drawn at ch1 s10.
    early = sync.shown_unnamed(seens)
    early_pairs = {(f.chapter, f.sentence, f.who, f.lint_only) for f in early}
    assert {
        (1, 10, "space.coffee_arrow", True),
        (1, 10, "space.query_arrow", True),
    } <= early_pairs
    assert not any(f.who == "encoder" for f in early)
    assert not any(f.who == "space.puncture_arrow" for f in early)


# 8. CLI: no `trial:` prefix, `(lint only)`, exit codes, `--only`, and `--texts` -----------------

def test_cli_lint_refusal_vs_lint_only_and_texts(
    tmp_path: Path,
    voice: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    film = tmp_path / "part4"
    shutil.copytree(PART4, film, ignore=shutil.ignore_patterns(".cache"))

    # `--only wordless_part` is lint-only -> exits 0, carries `(lint only)`, no `trial:` prefix.
    code, out, err = _lint_cli([film, "--only", "wordless_part"], capsys)
    assert code == 0 and err == ""
    lines = out.splitlines()
    assert len(lines) == 2
    line_re = re.compile(r"^wordless_part ch1 s[13] \d+\.\ds: .+\(lint only\)")
    assert all(line_re.match(ln) for ln in lines)
    assert "query.word_flat" in lines[0]
    assert "doc_b.word_flat" in lines[1]

    # `--only unshown_value,named_offscreen,lit_empty_label --json` has refusal-class findings -> exits 1.
    code, out, err = _lint_cli([film, "--only", "unshown_value,named_offscreen,lit_empty_label", "--json"], capsys)
    assert code == 1 and err == ""
    items = json.loads(out)
    assert {x["rule"] for x in items} == {"unshown_value", "named_offscreen", "lit_empty_label"}

    # Plain `film lint` prints no `trial:` prefix; lint-only items carry `(lint only)`.
    code, plain_out, _ = _lint_cli([film], capsys)
    assert code == 1
    plain_lines = plain_out.splitlines()
    assert not any(ln.startswith("trial:") for ln in plain_lines)
    assert any(ln.startswith("wordless_part ch1 s1 ") and "(lint only)" in ln for ln in plain_lines)
    assert any(ln.startswith("unshown_value ch2 s20 ") and "(lint only)" not in ln for ln in plain_lines)
    assert any(ln.startswith("named_offscreen ch1 s8 ") and "(lint only)" not in ln for ln in plain_lines)
    assert any(ln.startswith("shown_unnamed ch1 s10 ") and "(lint only)" in ln for ln in plain_lines)

    # `--texts` prints every visible text on screen with its source per sentence and exits 0 (plain and JSON).
    code, texts_out, err = _lint_cli([film, "--texts", "--chapter", "2"], capsys)
    assert code == 0 and err == ""
    assert "ch2 s20 " in texts_out and "'0.48' (gauge.score_readout value)" in texts_out
    code, texts_ch1, err = _lint_cli([film, "--texts", "--chapter", "1"], capsys)
    assert code == 0 and err == ""
    assert "'fix flat tyre' (query.card_face standing)" in texts_ch1
    code, texts_json, err = _lint_cli([film, "--texts", "--chapter", "2", "--json"], capsys)
    assert code == 0 and err == ""
    rows = json.loads(texts_json)
    s20 = next(r for r in rows if r["sentence"] == 20)
    assert "0.48" in s20["texts"]
    assert "0.8" not in s20["texts"]
    assert {"text": "0.48", "source": "gauge.score_readout value"} in s20["sources"]

    # Unknown rule in `--only` exits 2 with a message on stderr.
    code, out, err = _lint_cli([film, "--only", "not_a_real_rule"], capsys)
    assert code == 2 and out == "" and "not_a_real_rule" in err


def test_cli_film_with_only_lint_only_findings_exits_0(
    tmp_path: Path,
    voice: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A clean film with an added empty pill still exits 0 in `film lint` with `(lint only)` and no `trial:`."""
    film = tmp_path / "tcp"
    shutil.copytree(FIXTURES / "tcp", film, ignore=shutil.ignore_patterns(".cache"))
    client_path = film / "cast" / "client.txt"
    src = client_path.read_text()
    pill = " part extra_pill pivot 100 187\n  rect 70 182 60 10 r4\n end\n"
    idx = src.rfind("\nend\n")
    assert idx != -1
    client_path.write_text(src[:idx] + "\n" + pill + src[idx + 1:])

    code, out, err = _lint_cli([film], capsys)
    assert code == 0 and err == ""
    lines = out.splitlines()
    assert lines and all("(lint only)" in ln and not ln.startswith("trial:") for ln in lines)
    assert any("wordless_part" in ln and "client.extra_pill" in ln for ln in lines)
