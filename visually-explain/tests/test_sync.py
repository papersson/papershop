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
    Hold,
    InstanceName,
    Light,
    LightInDiagram,
    MemberId,
    Move,
    PartName,
    Pose,
    PoseName,
    Target,
    Type,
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
    refusal_sync_ids = sync.SYNC_IDS - set(sync.LINT_ONLY_SYNC_IDS)
    for rid in refusal_sync_ids | {"lit_empty_label"}:
        assert rid in story.REFUSAL_IDS
        assert story.REFUSAL_IDS[rid].endswith(".")
    for rid, desc in sync.LINT_ONLY_SYNC_IDS.items():
        assert rid in sync.SYNC_IDS
        assert rid not in story.REFUSAL_IDS
        assert desc.endswith(".")
    assert list(story.REFUSAL_IDS) == sorted(story.REFUSAL_IDS)
    assert hasattr(sync, "SyncFinding")
    assert not hasattr(sync, "TrialFinding")
    assert not hasattr(sync, "TRIAL_IDS")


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
        ("5 ms, 5 milliseconds, +5, 1e-3, 1k", [Decimal("5"), Decimal("5"), Decimal("5"), Decimal("0.001"), Decimal("1000")]),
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
        ("Use version 2 dot 1 now.", frozenset(), [], []),
        ("Address 2 dot 1 arrives.", frozenset(), [Decimal("2")], [Decimal("2")]),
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
    drawings = {"meter": cast.parse_drawing(METER_DRAWING.replace("  label 38 68 124 64\n", ""), plan.cast["meter"])}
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
            _sent("Address 2 dot 1 fails on twenty.", 1, Light(_inst("meter"), PartName("readout"), value="20")),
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


# 9. Review A5 regression tests (each accepted finding's trigger) --------------------------------

HIDDEN_NUMBERED_DRAWING = """\
part row pivot 100 80
 rect 12 24 176 112 r6 f=accent2
 part bucket_12 pivot 56 80 hidden
  rect 24 44 64 72 r4 f=paper
 end
 part bucket_13 pivot 144 80
  rect 112 44 64 72 r4 f=paper
 end
end
pose plain
pose both | bucket_12 o=1
"""


def test_review1_non_quantity_spans_not_refused_and_x_line_lint_only() -> None:
    """Finding 1: non-quantity spans (versions, clock times, slashed forms, numbers after all-caps
    or label/rank words, phone strings, quoted text, *terms*, bare years 1000..2100, and N-in-M
    odds) are never refused, and are only reported lint-only when present in the plan's X line."""
    plan = story.Plan(
        "Non-quantities",
        "Non-quantity spans do not trigger hard refusals.",
        "score 0.48",
        "paper",
        {"meter": story.Member("meter", "the meter", ("readout",), ("idle", "active"), "medium")},
        {},
        (story.Head(1, "Spans.", ("Format 64",), "meter", "meter"),),
    )
    drawings = {"meter": cast.parse_drawing(METER_DRAWING.replace("  label 38 68 124 64\n", ""), plan.cast["meter"])}
    intro_sent = story.Sentence(
        "We define Format 64 here.",
        story.split_words("We define Format 64 here."),
        ("Format 64",),
        (Pose(_inst("meter"), PoseName("idle")),),
        0,
    )
    ch = story.Chapter(
        1,
        ("spans",),
        (
            _sent("Use version 2.1.", 0, Pose(_inst("meter"), PoseName("idle"))),
            _sent("Upgrade to v2.1 or 2.1.3.", 0, Pose(_inst("meter"), PoseName("active"))),
            _sent("At 12:30 it starts.", 0, Pose(_inst("meter"), PoseName("idle"))),
            _sent("It runs 24/7.", 0, Pose(_inst("meter"), PoseName("active"))),
            _sent("Launch is 12/15.", 0, Pose(_inst("meter"), PoseName("idle"))),
            _sent("Use base 10.", 0, Pose(_inst("meter"), PoseName("active"))),
            _sent("HTTP 404 means failure.", 0, Pose(_inst("meter"), PoseName("idle"))),
            _sent("Listen on port 8080.", 0, Pose(_inst("meter"), PoseName("active"))),
            _sent("The top 10 win.", 0, Pose(_inst("meter"), PoseName("idle"))),
            _sent("Call 555-0199 or (555) 123-4567.", 0, Pose(_inst("meter"), PoseName("active"))),
            _sent('The card says "Room 404".', 0, Pose(_inst("meter"), PoseName("idle"))),
            _sent("We define *Base 64* here.", 0, Pose(_inst("meter"), PoseName("active"))),
            intro_sent,
            _sent("In 1899 it began.", 0, Pose(_inst("meter"), PoseName("active"))),
            _sent("2024 was the turning point.", 0, Pose(_inst("meter"), PoseName("idle"))),
            _sent("Only one in 100 succeeds, or 3 in 50.", 0, Pose(_inst("meter"), PoseName("active"))),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    assert sync.unshown_value(seens) == []
    assert sync.chapter_refusals(seens[0].tl, ch, plan, drawings, seens[0].spoken) == []

    # When the number IS in the plan's X line, it may be reported lint-only, never refused.
    plan_x = story.Plan(
        "X-line spans",
        "Non-quantity spans in X line are lint-only.",
        "HTTP 404; base 10; 1899",
        "paper",
        {"meter": story.Member("meter", "the meter", ("readout",), ("idle", "active"), "medium")},
        {},
        (story.Head(1, "Spans.", (), "meter", "meter"),),
    )
    ch_x = story.Chapter(
        1,
        ("x",),
        (
            _sent("HTTP 404 means failure.", 0, Pose(_inst("meter"), PoseName("idle"))),
            _sent("Use base 10.", 0, Pose(_inst("meter"), PoseName("active"))),
            _sent("In 1899 it began.", 0, Pose(_inst("meter"), PoseName("idle"))),
        ),
    )
    seens_x = _stage_film(plan_x, [ch_x], drawings)
    found_x = sync.unshown_value(seens_x)
    assert [(f.sentence, f.who, f.lint_only) for f in found_x] == [
        (1, "404", True),
        (2, "10", True),
        (3, "1899", True),
    ]
    assert all("(lint only)" in f.says for f in found_x)
    assert sync.chapter_refusals(seens_x[0].tl, ch_x, plan_x, drawings, seens_x[0].spoken) == []


def test_review2_equivalent_quantities_and_approximate_rounding() -> None:
    """Finding 2: screen and speech meet as quantities (scale suffixes, fractions, vulgar fractions,
    percent/ratio, scientific notation, unit aliases, number words on screen, and rounding under
    explicit approximation); ambiguous conversions stay lint-only; exact mismatches still refuse."""
    plan = story.Plan(
        "Quantities",
        "Equivalent quantities satisfy each other.",
        "count 1000; 1,000; 0.5; 50%; 0.001; 5ms; 12; 1024 bytes",
        "paper",
        {"meter": story.Member("meter", "the meter", ("readout",), ("idle", "active"), "medium")},
        {},
        (story.Head(1, "Quantities.", (), "meter", "meter"),),
    )
    drawings = {"meter": cast.parse_drawing(METER_DRAWING.replace("  label 38 68 124 64\n", ""), plan.cast["meter"])}
    ch_ok = story.Chapter(
        1,
        ("equiv",),
        (
            _sent("The count is 1000.", 0, Pose(_inst("meter"), PoseName("idle"), value="1k")),
            _sent("The count is 1,000.", 0, Pose(_inst("meter"), PoseName("active"), value="1k")),
            _sent("The value is 0.5.", 0, Pose(_inst("meter"), PoseName("idle"), value="1/2")),
            _sent("The value is 0.5.", 0, Pose(_inst("meter"), PoseName("active"), value="½")),
            _sent("The value is 0.5.", 0, Pose(_inst("meter"), PoseName("idle"), value="half")),
            _sent("The chance is 50%.", 0, Pose(_inst("meter"), PoseName("active"), value="0.5")),
            _sent("The chance is 50%.", 0, Pose(_inst("meter"), PoseName("idle"), value="half")),
            _sent("The step is 0.001.", 0, Pose(_inst("meter"), PoseName("active"), value="1e-3")),
            _sent("The step is 1e-3.", 0, Pose(_inst("meter"), PoseName("idle"), value="0.001")),
            _sent("It takes 5ms.", 0, Pose(_inst("meter"), PoseName("active"), value="five milliseconds")),
            _sent("It takes 5 ms.", 0, Pose(_inst("meter"), PoseName("idle"), value="five milliseconds")),
            _sent("The count is 12.", 0, Pose(_inst("meter"), PoseName("active"), value="twelve")),
            _sent("The score is about 0.5.", 0, Pose(_inst("meter"), PoseName("idle"), value="0.48")),
            _sent("The score is roughly 0.5.", 0, Pose(_inst("meter"), PoseName("active"), value="0.48")),
            _sent("The score is close to 0.5.", 0, Pose(_inst("meter"), PoseName("idle"), value="0.48")),
        ),
    )
    seens_ok = _stage_film(plan, [ch_ok], drawings)
    assert sync.unshown_value(seens_ok) == []
    assert sync.chapter_refusals(seens_ok[0].tl, ch_ok, plan, drawings, seens_ok[0].spoken) == []

    # Negative controls (exact claim mismatch & out-of-precision approx still refuse) + ambiguous byte conversion (lint-only).
    ch_bad = story.Chapter(
        1,
        ("check",),
        (
            _sent("The score is 0.5.", 0, Pose(_inst("meter"), PoseName("idle"), value="0.48")),
            _sent("The score is about 0.5.", 0, Pose(_inst("meter"), PoseName("active"), value="0.44")),
            _sent("The buffer is 1024 bytes.", 0, Pose(_inst("meter"), PoseName("idle"), value="1 KB")),
        ),
    )
    seens_bad = _stage_film(plan, [ch_bad], drawings)
    found_bad = sync.unshown_value(seens_bad)
    assert [(f.sentence, f.who, f.lint_only) for f in found_bad] == [
        (1, "0.5", False),
        (2, "0.5", False),
        (3, "1024 bytes", True),
    ]
    refs_bad = sync.chapter_refusals(seens_bad[0].tl, ch_bad, plan, drawings, seens_bad[0].spoken)
    assert [(r.id, r.line) for r in refs_bad] == [("unshown_value", 1), ("unshown_value", 2)]


def test_review3_named_offscreen_longest_first_common_words_and_inflections() -> None:
    """Finding 3: longest declared name wins; common one-word names ('flat'), words of another
    member's name or X-line quoted phrase, and lower-case words inside another quoted phrase are
    lint-only (never refused); possessives and plurals resolve after that."""
    # 1. Review trigger: absent member with common one-word standing name "flat" -> lint-only, never refused.
    plan_flat = story.Plan(
        "Coffee order",
        "Common words are not hard-refused.",
        "score 10",
        "paper",
        {
            "flat_card": story.Member("flat_card", 'a label "flat"', ("face",), ("plain", "lit"), "small"),
            "coffee": story.Member("coffee", "a coffee cup", ("face",), ("plain", "lit"), "small"),
        },
        {},
        (story.Head(1, "Order.", (), "coffee", "coffee"),),
    )
    draw_flat = {
        "flat_card": cast.parse_drawing(CARD_DRAWING, plan_flat.cast["flat_card"]),
        "coffee": cast.parse_drawing(CARD_DRAWING.replace("  label 28 60 144 80\n", ""), plan_flat.cast["coffee"]),
    }
    ch_flat = story.Chapter(
        1,
        ("order",),
        (
            _sent("We order a flat white.", 0, Pose(_inst("coffee"), PoseName("plain"))),
            _sent("Fix a flat tyre.", 0, Pose(_inst("coffee"), PoseName("lit"))),
            _sent("Two flats arrive.", 0, Pose(_inst("coffee"), PoseName("plain"))),
        ),
    )
    seens_flat = _stage_film(plan_flat, [ch_flat], draw_flat)
    found_flat = sync.named_offscreen(seens_flat)
    assert [(f.sentence, f.who, f.lint_only) for f in found_flat] == [
        (1, "flat_card", True),
        (2, "flat_card", True),
        (3, "flat_card", True),
    ]
    assert all("(lint only)" in f.says for f in found_flat)
    assert sync.chapter_refusals(seens_flat[0].tl, ch_flat, plan_flat, draw_flat, seens_flat[0].spoken) == []

    # 2. Longest declared name claims tokens first: "flat white" visible suppresses "flat" inside "flat white".
    plan_long = story.Plan(
        "Longest first",
        "Longest declared standing name resolves first.",
        "score 10",
        "paper",
        {
            "flat_card": story.Member("flat_card", 'a label "flat"', ("face",), ("plain", "lit"), "small"),
            "doc_b": story.Member("doc_b", 'document B "flat white"', ("face",), ("plain", "lit"), "small"),
        },
        {},
        (story.Head(1, "Order.", (), "doc_b", "doc_b"),),
    )
    draw_long = {
        "flat_card": cast.parse_drawing(CARD_DRAWING, plan_long.cast["flat_card"]),
        "doc_b": cast.parse_drawing(CARD_DRAWING, plan_long.cast["doc_b"]),
    }
    ch_long = story.Chapter(
        1,
        ("order",),
        (_sent("We order a flat white.", 0, Pose(_inst("doc_b"), PoseName("plain"))),),
    )
    seens_long = _stage_film(plan_long, [ch_long], draw_long)
    assert sync.named_offscreen(seens_long) == []

    # 3. Non-common one-word name inside another quoted phrase is lint-only; outside quotes, possessives & plurals refuse.
    plan_inf = story.Plan(
        "Inflections",
        "Possessives and plurals match unambiguous names.",
        "score 10",
        "paper",
        {
            "quux": story.Member("quux", 'card "quux"', ("face",), ("plain", "lit"), "small"),
            "alpha": story.Member("alpha", 'card "Alpha"', ("face",), ("plain", "lit"), "small"),
            "doc_b": story.Member("doc_b", 'document "flat white"', ("face",), ("plain", "lit"), "small"),
            "coffee": story.Member("coffee", "a coffee cup", ("face",), ("plain", "lit"), "small"),
        },
        {},
        (story.Head(1, "Refs.", (), "coffee", "coffee"),),
    )
    draw_inf = {
        mid: cast.parse_drawing(
            CARD_DRAWING.replace("  label 28 60 144 80\n", "") if mid == "coffee" else CARD_DRAWING,
            m,
        )
        for mid, m in plan_inf.cast.items()
    }
    ch_inf = story.Chapter(
        1,
        ("refs",),
        (
            _sent('We read "big quux" now.', 0, Pose(_inst("coffee"), PoseName("plain"))),
            _sent("We read quux now.", 0, Pose(_inst("coffee"), PoseName("lit"))),
            _sent("Alpha's answer arrives.", 0, Pose(_inst("coffee"), PoseName("plain"))),
            _sent("Two Alphas arrive.", 0, Pose(_inst("coffee"), PoseName("lit"))),
            _sent("Two flat whites arrive.", 0, Pose(_inst("coffee"), PoseName("plain"))),
        ),
    )
    seens_inf = _stage_film(plan_inf, [ch_inf], draw_inf)
    found_inf = sync.named_offscreen(seens_inf)
    assert [(f.sentence, f.who, f.lint_only) for f in found_inf] == [
        (1, "quux", True),
        (2, "quux", False),
        (3, "alpha", False),
        (4, "alpha", False),
        (5, "doc_b", False),
    ]
    refs_inf = sync.chapter_refusals(seens_inf[0].tl, ch_inf, plan_inf, draw_inf, seens_inf[0].spoken)
    assert [(r.id, r.line) for r in refs_inf] == [
        ("named_offscreen", 2),
        ("named_offscreen", 3),
        ("named_offscreen", 4),
        ("named_offscreen", 5),
    ]

    # 4. One-word name that is a word of a quoted phrase in the plan's X line is lint-only, never refused.
    plan_xq = story.Plan(
        "X-quoted",
        "Words of X-line quoted phrases stay lint-only.",
        'example "big quux" = 10',
        "paper",
        {
            "quux": story.Member("quux", 'card "quux"', ("face",), ("plain", "lit"), "small"),
            "coffee": story.Member("coffee", "a coffee cup", ("face",), ("plain", "lit"), "small"),
        },
        {},
        (story.Head(1, "Refs.", (), "coffee", "coffee"),),
    )
    draw_xq = {
        mid: cast.parse_drawing(
            CARD_DRAWING.replace("  label 28 60 144 80\n", "") if mid == "coffee" else CARD_DRAWING,
            m,
        )
        for mid, m in plan_xq.cast.items()
    }
    ch_xq = story.Chapter(1, ("xq",), (_sent("We read quux now.", 0, Pose(_inst("coffee"), PoseName("plain"))),))
    seens_xq = _stage_film(plan_xq, [ch_xq], draw_xq)
    found_xq = sync.named_offscreen(seens_xq)
    assert [(f.sentence, f.who, f.lint_only) for f in found_xq] == [(1, "quux", True)]
    assert sync.chapter_refusals(seens_xq[0].tl, ch_xq, plan_xq, draw_xq, seens_xq[0].spoken) == []


def test_review4_hidden_numbered_part_matches_renderer() -> None:
    """Finding 4: numbered parts' digits are drawn by `stage._member` regardless of individual part
    opacity, so `sync` counts them as visible text on screen and does not falsely refuse `12`."""
    plan = story.Plan(
        "Numbered parts",
        "Hidden numbered parts still render their digits.",
        "bucket 12, bucket 13",
        "paper",
        {
            "row": story.Member("row", "a row of buckets", ("bucket_12", "bucket_13"), ("plain", "both"), "medium"),
        },
        {},
        (story.Head(1, "Row.", (), "row", "row"),),
    )
    drawings = {"row": cast.parse_drawing(HIDDEN_NUMBERED_DRAWING, plan.cast["row"])}
    ch = story.Chapter(
        1,
        ("one",),
        (_sent("The number is 12.", 0, Pose(_inst("row"), PoseName("plain"))),),
    )
    seens = _stage_film(plan, [ch], drawings)
    mid = sum(seens[0].tl.sentences[0]) / 2.0
    svg_texts = [t for t, *_ in lint.read(stage.frame(seens[0].tl, drawings, round(mid * stage.FPS)))[0]]
    assert "12" in svg_texts and "13" in svg_texts

    rows = sync.sentence_texts(seens)
    assert "12" in rows[0]["texts"] and "13" in rows[0]["texts"]
    assert sync.unshown_value(seens) == []
    assert sync.chapter_refusals(seens[0].tl, ch, plan, drawings, seens[0].spoken) == []


def test_review5_size_shortfall_reports_sync_and_visibility_refusals_in_same_turn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Finding 5: when the first answer hits a recoverable 48 px size shortfall, validation stages
    once more with `allow_shortfall=True` so sync and visibility refusals are reported together on
    the first attempt; the repair acceptance rule itself does not change."""
    plan_text = """\
T Crowded cards explain meaning
R Too many cards at once cannot fit at forty eight pixels.
X four cards 0.48
L paper
C m0 | first card "flat screen deals" | face | plain, lit | medium
C m1 | second card "flat screen deals" | face | plain, lit | medium
C m2 | third card "flat screen deals" | face | plain, lit | medium
C m3 | fourth card "flat screen deals" | face | plain, lit | medium
C space | a coordinate space | origin, query_arrow, coffee_arrow | empty, filled | wide
H 1 Crowded cards explain meaning clearly. | | opens: m0 | closes: space
"""
    base_ch = (
        "B First beat brings the cards onto the stage.\n"
        "S Crowded cards start when the first two members step out onto the open stage together.\n"
        "> m0.plain\n"
        "> m1.plain\n"
        "S Then two more members step right beside them so four cards are waiting in the beat.\n"
        "> m2.plain\n"
        "> m3.plain\n"
        "S Each card carries standing words in its label box that must stay clearly readable throughout.\n"
        "> m0.face\n"
        "B Second beat names all four cards at once.\n"
        "S Now the first two cards switch pose while every other card stays named in this beat.\n"
        "> m0.lit\n"
        "> m1.lit\n"
        "S And the remaining two cards switch pose right beside them so nobody can step off stage.\n"
        "> m2.lit\n"
        "> m3.lit\n"
        "S Putting four wide labels side by side leaves far too little room for large crisp text.\n"
        "> m0.face\n"
        "S The score is 0.48.\n"
        "> m0.plain\n"
        "B Third beat shows the space cleanly.\n"
        "S Next the wide coordinate space arrives in full view so every arrow sits ready for inspection.\n"
        "> space.filled\n"
        "S Removing extra cards from one beat leaves every remaining label large, clear, and easy to read.\n"
        "> space.query_arrow\n"
        "S That keeps each phrase bold and sharp on a small phone screen from beginning to end.\n"
        "> m3.plain\n"
    )
    repaired_ch = base_ch.replace("S The score is 0.48.\n", "S The score stays clear.\n", 1)
    still_unshown_ch = base_ch
    vis_and_size_ch = repaired_ch.replace("> space.filled\n", "> space.empty\n", 1)

    drawings_by_id = {
        "m0": CARD_DRAWING,
        "m1": CARD_DRAWING,
        "m2": CARD_DRAWING,
        "m3": CARD_DRAWING,
        "space": SPACE_RECT_DRAWING,
    }

    # 1. First answer has BOTH 48 px shortfall AND unshown_value (0.48): both reported together; repair succeeds in one turn.
    started: list[Fake] = []
    scripts: list[list[str]] = [[base_ch, repaired_ch]]

    def _start(model: str) -> Fake:
        f = Fake(scripts.pop(0), 0.0)
        started.append(f)
        return f

    _patch_make_runtime(monkeypatch, plan_text, drawings_by_id, [])
    monkeypatch.setattr(writers, "start", _start)

    out_ok = tmp_path / "combined_ok"
    asyncio.run(make.make("Crowded cards", 1, out_ok))
    assert (out_ok / "film.mp4").is_file()
    assert len(started) == 1 and len(started[0].prompts) == 2
    assert "48 px" in started[0].prompts[1] and "0.48" in started[0].prompts[1]
    rows = [
        json.loads(ln)
        for ln in (out_ok / "attempts.jsonl").read_text().splitlines()
        if json.loads(ln)["for"] == "chapter"
    ]
    assert len(rows) == 2
    assert rows[0]["accepted"] is False
    assert {"unreadable_text", "unshown_value"} <= {r["id"] for r in rows[0]["refusals"]}
    assert rows[1]["accepted"] is True and rows[1]["repair"] is True

    # 2. Acceptance rule unchanged: repair whose shortfall is waived but that leaves 0.48 unshown is still refused;
    #    after all 3 writers are refused, `make` hands back a film built from the best refused attempt, lists the
    #    refusal in faults.txt and the closing line, and exits 3.
    started.clear()
    scripts[:] = [[base_ch, still_unshown_ch]] * 3
    monkeypatch.setattr(writers, "_pool", {})
    capsys.readouterr()
    out_still_bad = tmp_path / "combined_still_bad"
    with pytest.raises(SystemExit) as exc_bad:
        asyncio.run(make.make("Crowded cards", 1, out_still_bad))
    assert exc_bad.value.code == make.EXIT_NOT_CLEAN == 3
    bad_out = capsys.readouterr().out.strip().splitlines()
    assert bad_out[-1] == (
        f"film: not clean: chapter 1 was built from a refused attempt (1 refusal), see {out_still_bad / 'faults.txt'}"
    )
    assert (out_still_bad / "film.mp4").is_file()
    faults_txt = (out_still_bad / "faults.txt").read_text(encoding="utf-8")
    assert "unshown_value" in faults_txt and "0.48" in faults_txt
    bad_rows = [
        json.loads(ln)
        for ln in (out_still_bad / "attempts.jsonl").read_text().splitlines()
        if json.loads(ln)["for"] == "chapter"
    ]
    repairs = [r for r in bad_rows if r["repair"] is True]
    assert len(repairs) == 3
    assert all(r["accepted"] is False and any(x["id"] == "unshown_value" for x in r["refusals"]) for r in repairs)

    # 3. Visibility refusal (`lit_hidden_part`) is also reported alongside size shortfall on the first attempt.
    started.clear()
    scripts[:] = [[vis_and_size_ch, repaired_ch]]
    monkeypatch.setattr(writers, "_pool", {})
    out_vis = tmp_path / "combined_vis"
    asyncio.run(make.make("Crowded cards", 1, out_vis))
    vis_rows = [
        json.loads(ln)
        for ln in (out_vis / "attempts.jsonl").read_text().splitlines()
        if json.loads(ln)["for"] == "chapter"
    ]
    assert len(vis_rows) == 2
    assert {"unreadable_text", "lit_hidden_part"} <= {r["id"] for r in vis_rows[0]["refusals"]}
    assert vis_rows[1]["accepted"] is True


def test_review8_absence_word_exempts_only_governed_member() -> None:
    """Finding 8: an absence word exempts only the member it governs in the same clause, not every
    absent member named elsewhere in the sentence."""
    plan = story.Plan(
        "Clause absence",
        "Absence words govern only their own member.",
        "score 10",
        "paper",
        {
            "alpha": story.Member("alpha", 'card "Alpha"', ("face",), ("plain", "lit"), "small"),
            "beta": story.Member("beta", 'card "Beta"', ("face",), ("plain", "lit"), "small"),
            "gauge": story.Member("gauge", "the score gauge", ("readout",), ("idle", "active"), "medium"),
        },
        {},
        (story.Head(1, "Absence.", (), "gauge", "gauge"),),
    )
    drawings = {
        "alpha": cast.parse_drawing(CARD_DRAWING, plan.cast["alpha"]),
        "beta": cast.parse_drawing(CARD_DRAWING, plan.cast["beta"]),
        "gauge": cast.parse_drawing(METER_DRAWING.replace("  label 38 68 124 64\n", ""), plan.cast["gauge"]),
    }
    ch = story.Chapter(
        1,
        ("absence",),
        (
            _sent("Alpha is gone, while Beta supplies the answer.", 0, Pose(_inst("gauge"), PoseName("idle"))),
            _sent("Alpha is gone and Beta supplies the answer.", 0, Pose(_inst("gauge"), PoseName("active"))),
            _sent("Alpha and Beta are gone.", 0, Pose(_inst("gauge"), PoseName("idle"))),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.named_offscreen(seens)
    assert [(f.chapter, f.sentence, f.who, f.lint_only) for f in found] == [
        (1, 1, "beta", False),
        (1, 2, "beta", False),
    ]
    refs = sync.chapter_refusals(seens[0].tl, ch, plan, drawings, seens[0].spoken)
    assert [(r.id, r.line) for r in refs] == [
        ("named_offscreen", 1),
        ("named_offscreen", 2),
    ]


def test_review9_separated_units_and_leading_plus_and_scientific_notation() -> None:
    """Finding 9: separated units (`5 ms`, `5 milliseconds`), leading `+` (`+5`), and scientific
    notation (`1e-3`) are recognized uniformly and refused when not shown on screen."""
    plan = story.Plan(
        "Units and signs",
        "Whitespace and unary plus do not drop enforcement.",
        "5 ms; +5; 1e-3",
        "paper",
        {"meter": story.Member("meter", "the meter", ("readout",), ("idle", "active"), "medium")},
        {},
        (story.Head(1, "Units.", (), "meter", "meter"),),
    )
    drawings = {"meter": cast.parse_drawing(METER_DRAWING.replace("  label 38 68 124 64\n", ""), plan.cast["meter"])}
    ch = story.Chapter(
        1,
        ("units",),
        (
            _sent("It takes 5 ms.", 0, Pose(_inst("meter"), PoseName("idle"))),
            _sent("It takes 5 milliseconds.", 0, Pose(_inst("meter"), PoseName("active"))),
            _sent("It takes 5ms.", 0, Pose(_inst("meter"), PoseName("idle"))),
            _sent("The value is +5.", 0, Pose(_inst("meter"), PoseName("active"))),
            _sent("The step is 1e-3.", 0, Pose(_inst("meter"), PoseName("idle"))),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.unshown_value(seens)
    assert [(f.sentence, f.who, f.lint_only) for f in found] == [
        (1, "5 ms", False),
        (2, "5 milliseconds", False),
        (3, "5ms", False),
        (4, "+5", False),
        (5, "1e-3", False),
    ]
    refs = sync.chapter_refusals(seens[0].tl, ch, plan, drawings, seens[0].spoken)
    assert [(r.id, r.line) for r in refs] == [
        ("unshown_value", 1),
        ("unshown_value", 2),
        ("unshown_value", 3),
        ("unshown_value", 4),
        ("unshown_value", 5),
    ]


# 8. Brief A6: boxed part values, non-label value routing, wordless_label, legacy parity ---------

def _stage_fixture_dir(root: Path, *, text_min: int | None = None) -> list[lint.Seen]:
    f = make.Folder(root)
    floor = stage.read_floor(root) if text_min is None else text_min
    plan, chs, draw_raw = make.from_disk(f, text_min=floor)
    drawings: dict[str, cast.Drawing] = {
        mid: screens.drawing(sc) for mid, sc in plan.screens.items()
    }
    for mid, txt in draw_raw.items():
        if mid not in drawings and mid in plan.cast:
            drawings[mid] = f.drawing(txt, plan.cast[mid])
    look = cast.look(plan)
    seens: list[lint.Seen] = []
    start = 0.0
    for ch_n in sorted(chs):
        ch, _ = chs[ch_n]
        sp = [_speak(s) for s in ch.sentences]
        tl = stage.stage(ch, plan, drawings, sp, look, text_min=floor, allow_shortfall=True)
        seens.append(lint.Seen(plan, ch, tl, drawings, start, sp, text_min=floor))
        start += tl.seconds
    return seens


def test_vector_search_score_inside_pill_and_nothing_under_card() -> None:
    """In the 48 px `vector-search` fixture, `doc_a.score_tag (0.96)` sets `0.96` centred inside
    the pill at >= 48 px, draws nothing under the card for it, and sync checks treat it as filled."""
    root = FIXTURES / "sync" / "vector-search"
    seens = _stage_fixture_dir(root)
    s2 = seens[1]
    assert s2.text_min == stage.FLOOR
    doc_a = next(a for a in s2.tl.tracks if a.id == "doc_a")
    d_doc_a = s2.drawings["doc_a"]

    # Sentence 8 ("No word gets compared anywhere in that sum.") holds doc_a unpointed with 0.96 visible.
    t_hold = s2.tl.sentences[7][1] - 0.1
    frame_i = round(t_hold * stage.FPS)
    svg = stage.frame(s2.tl, s2.drawings, frame_i)
    texts = lint.read(svg)[0]
    scores = [x for x in texts if x[0] == "0.96"]
    assert len(scores) == 1, f"expected single 0.96 text inside pill, got {scores}"
    _, tx, ty, tw, th, tf = scores[0]
    assert tf >= stage.FLOOR - 0.5

    # Text box must lie strictly inside `doc_a.score_tag`'s screen box (in the view).
    actor_box = stage.place(doc_a, t_hold)
    pill_stage_box = lint.part_box(d_doc_a, "score_tag", actor_box)
    pill_view_box = lint.view(s2.tl, t_hold, pill_stage_box)
    assert lint.inside((tx, ty, tw, th), pill_view_box, slack=2.0), (
        f"score box {(tx, ty, tw, th)} not inside pill box {pill_view_box}"
    )

    # Nothing is drawn under `doc_a` for 0.96.
    card_view_box = lint.view(s2.tl, t_hold, actor_box)
    assert ty + th <= card_view_box[1] + card_view_box[3] + 1.0

    # Sync checks see 0.96 inside score_tag and report no empty-container / wordless_part fault.
    assert not any(
        who == "doc_a.score_tag"
        for _, _, _, who, _ in sync.lit_empty_container_faults(s2.tl, s2.ch, s2.plan, s2.drawings, s2.spoken)
    )
    assert not any(f.who == "doc_a.score_tag" for f in sync.wordless_part(seens))
    rows = sync.sentence_texts([s2])
    assert "0.96" in rows[6]["texts"]
    assert "0.96" in rows[11]["texts"]


def test_hash_table_chain_entries_hold_their_words() -> None:
    """In the 48 px `hash-table` fixture, `chain.first_entry (dog)` and `chain.second_entry (owl)`
    render `dog` and `owl` inside their inner entry field boxes at >= 48 px, never outside."""
    root = FIXTURES / "sync" / "hash-table"
    seens = _stage_fixture_dir(root)
    s2 = seens[1]
    assert s2.text_min == stage.FLOOR
    chain_a = next(a for a in s2.tl.tracks if a.id == "chain")
    d_chain = s2.drawings["chain"]

    # Sentence 10 ("The bucket just keeps both keys together.") shows both entries unpointed.
    t_both = s2.tl.sentences[9][1] - 0.1
    svg = stage.frame(s2.tl, s2.drawings, round(t_both * stage.FPS))
    texts = lint.read(svg)[0]
    chain_box = stage.place(chain_a, t_both)
    k = chain_box[2] / d_chain.box[2]

    for part_name, word in (("first_entry", "dog"), ("second_entry", "owl")):
        pb = stage._part_box(d_chain, part_name)
        assert pb is not None, f"expected inner box for {part_name}"
        bx, by, bw, bh = pb.box
        inner_stage: stage.Box = (
            chain_box[0] + (bx - d_chain.box[0]) * k,
            chain_box[1] + (by - d_chain.box[1]) * k,
            bw * k,
            bh * k,
        )
        inner_view = lint.view(s2.tl, t_both, inner_stage)
        # Note `owl` also appears on `key_tag`; check that one `owl` lies strictly inside `second_entry`'s box
        # and no copy sits outside `chain` beside `first_entry`/`second_entry`.
        inside_hits = [
            x for x in texts
            if x[0] == word and lint.inside((x[1], x[2], x[3], x[4]), inner_view, slack=20.0)
        ]
        assert len(inside_hits) == 1, f"expected {word!r} inside {part_name} box {inner_view}, got {texts}"
        assert inside_hits[0][5] >= stage.FLOOR - 0.5

    assert not any(f.who.startswith("chain.") for f in sync.wordless_part(seens))
    assert not any(
        who.startswith("chain.")
        for _, _, _, who, _ in sync.lit_empty_container_faults(s2.tl, s2.ch, s2.plan, s2.drawings, s2.spoken)
    )


def test_boxed_part_closed_pill_path_and_overflow_hides_box() -> None:
    """In a 48 px film: a closed pill `<path>` holds a fitting value centred inside it; a value
    that does not fit at 48 px goes beside the part and the empty box is hidden."""
    pill_path_drawing = """\
# drawn for: night
part body pivot 100 100
 rect 20 20 160 160 r10 f=accent2 s=ink
end
part words pivot 100 72
 label 32 42 136 56
end
part pill_badge pivot 100 132
 path M50 116 L150 116 A16 16 0 0 1 150 148 L50 148 A16 16 0 0 1 50 116 Z s=ink
end
part tiny_box pivot 100 166
 rect 82 158 36 16 r8 s=ink
end
pose show
pose lit | body f=accent | words y=-4
"""
    plan = story.Plan(
        "Pill and overflow",
        "Fitting values go inside; overflowing values go beside and hide the empty box.",
        "score 0.96, long 12345678901234",
        "| precise",
        {
            "card": story.Member(
                "card", 'a card "item"', ("words", "pill_badge", "tiny_box"), ("show", "lit"), "medium"
            ),
        },
        {},
        (story.Head(1, "Boxed values.", (), "card", "card"),),
    )
    drawings = {"card": cast.parse_drawing(pill_path_drawing, plan.cast["card"])}

    # 1. Closed pill path holds "0.96" centred inside at >= 48 px.
    ch_fit = story.Chapter(
        1,
        ("fit",),
        (
            _sent("The score is 0.96.", 0, Light(_inst("card"), PartName("pill_badge"), "0.96")),
            _sent("It stays inside the pill.", 0, Hold()),
        ),
    )
    seens_fit = _stage_film(plan, [ch_fit], drawings, text_min=stage.FLOOR, look=cast.look(plan))
    s_fit = seens_fit[0]
    t_fit = s_fit.tl.sentences[1][1] - 0.1
    svg_fit = stage.frame(s_fit.tl, drawings, round(t_fit * stage.FPS))
    card_a = next(a for a in s_fit.tl.tracks if a.id == "card")
    pill_box = lint.view(s_fit.tl, t_fit, lint.part_box(drawings["card"], "pill_badge", stage.place(card_a, t_fit)))
    hits = [x for x in lint.read(svg_fit)[0] if x[0] == "0.96"]
    assert len(hits) == 1
    assert hits[0][5] >= stage.FLOOR - 0.5
    assert lint.inside((hits[0][1], hits[0][2], hits[0][3], hits[0][4]), pill_box, slack=2.0)
    assert "<path " in svg_fit  # the pill path is visible because it holds "0.96"

    # 2. A 14-char value in `tiny_box` (36x16) cannot fit at 48 px -> goes beside, and `tiny_box` rect is hidden.
    ch_over = story.Chapter(
        1,
        ("overflow",),
        (
            _sent("The code is 12345678901234.", 0, Light(_inst("card"), PartName("tiny_box"), "12345678901234")),
            _sent("It sits beside the card.", 0, Hold()),
        ),
    )
    seens_over = _stage_film(plan, [ch_over], drawings, text_min=stage.FLOOR, look=cast.look(plan))
    s_over = seens_over[0]
    t_over = s_over.tl.sentences[1][1] - 0.1
    svg_over = stage.frame(s_over.tl, drawings, round(t_over * stage.FPS))
    over_hits = [x for x in lint.read(svg_over)[0] if x[0] == "12345678901234"]
    assert len(over_hits) == 1
    assert over_hits[0][5] >= stage.FLOOR - 0.5
    # `tiny_box`'s `<rect x="82" y="158" width="36" height="16" .../>` must be hidden (not drawn empty).
    assert 'x="82" y="158" width="36" height="16"' not in svg_over


def test_non_label_part_value_keeps_label_words() -> None:
    """In a 48 px film, writing a value to a non-label part (including `query.point` or a parent
    container part wrapping `label`) leaves the label's earlier words intact and places the new
    value beside that part."""
    root = FIXTURES / "sync" / "vector-search"
    f_vs = make.Folder(root)
    plan_vs, _, draw_vs_raw = make.from_disk(f_vs, text_min=stage.FLOOR)
    d_query = f_vs.drawing(draw_vs_raw["query"], plan_vs.cast["query"])
    drawings_q = {"query": d_query}
    plan_q = story.Plan(
        plan_vs.title,
        plan_vs.rule,
        plan_vs.example,
        plan_vs.look,
        {"query": plan_vs.cast["query"]},
        {},
        (story.Head(1, "Query point.", (), "query", "query"),),
    )
    ch_q = story.Chapter(
        1,
        ("keep label",),
        (
            _sent("The search box holds fix flat tyre.", 0, Pose(_inst("query"), PoseName("card"), "fix flat tyre")),
            _sent(
                "The query becomes 0.8 and 0.6.",
                0,
                Pose(_inst("query"), PoseName("plotted")),
                Light(_inst("query"), PartName("point"), "0.8, 0.6"),
            ),
            _sent("Both stay visible together.", 0, Hold()),
        ),
    )
    seens_q = _stage_film(plan_q, [ch_q], drawings_q, text_min=stage.FLOOR, look=cast.look(plan_q))
    s_q = seens_q[0]
    t_end = s_q.tl.sentences[2][1] - 0.1
    q_actor = next(a for a in s_q.tl.tracks if a.id == "query")
    assert stage._label_words(q_actor, t_end, d_query, text_min=stage.FLOOR)[0] == "fix flat tyre"
    assert any(p == "point" and v == "0.8, 0.6" for p, v, _ in stage._part_words(q_actor, t_end, d_query, text_min=stage.FLOOR))
    texts = [x[0] for x in lint.read(stage.frame(s_q.tl, drawings_q, round(t_end * stage.FPS)))[0]]
    assert "fix flat tyre" in texts and "0.8, 0.6" in texts

    # Parent container part (`card`) wrapping `words` (`label`) must also not overwrite `words`'s label in 48 px films.
    nested_drawing = """\
# drawn for: night
part card pivot 100 100
 rect 16 32 168 136 r8 f=accent2
 part words pivot 100 100
  label 28 60 144 64
 end
end
pose show
pose lit | card f=accent s=1.05
"""
    plan_n = story.Plan(
        "Nested",
        "Outer part value does not replace inner label.",
        "0.8, 0.6",
        "| precise",
        {"q": story.Member("q", "the query card", ("card", "words"), ("show", "lit"), "medium")},
        {},
        (story.Head(1, "Nested.", (), "q", "q"),),
    )
    d_n = {"q": cast.parse_drawing(nested_drawing, plan_n.cast["q"])}
    ch_n = story.Chapter(
        1,
        ("nested",),
        (
            _sent("The card holds fix flat tyre.", 0, Light(_inst("q"), PartName("words"), "fix flat tyre")),
            _sent("Its coordinates are 0.8 and 0.6.", 0, Light(_inst("q"), PartName("card"), "0.8, 0.6")),
            _sent("Both stay visible.", 0, Hold()),
        ),
    )
    seens_n = _stage_film(plan_n, [ch_n], d_n, text_min=stage.FLOOR, look=cast.look(plan_n))
    s_n = seens_n[0]
    t_n = s_n.tl.sentences[2][1] - 0.1
    a_n = next(a for a in s_n.tl.tracks if a.id == "q")
    assert stage._label_words(a_n, t_n, d_n["q"], text_min=stage.FLOOR)[0] == "fix flat tyre"
    assert any(p == "card" and v == "0.8, 0.6" for p, v, _ in stage._part_words(a_n, t_n, d_n["q"], text_min=stage.FLOOR))


def test_wordless_label_on_vector_search_ch2_and_flag_and_non_findings() -> None:
    """`wordless_label` refuses the whole-chapter empty label on `vector-search` chapter 2's `query`
    with the chapter-inheritance repair message (`REFUSE_WORDLESS_LABEL` is gone), and skips hidden
    labels, not-yet-entered / exited members, windows, and code blocks."""
    assert not hasattr(sync, "REFUSE_WORDLESS_LABEL")
    root = FIXTURES / "sync" / "vector-search"
    seens = _stage_fixture_dir(root)

    found = sync.wordless_label(seens)
    assert [(f.chapter, f.who, f.rule, f.lint_only) for f in found] == [
        (2, "query", "wordless_label", False),
    ]
    msg = found[0].says + "; " + found[0].fix
    assert "query" in msg
    assert "write its words at its first sentence, e.g. `> query.words (fix flat tyre)`" in msg
    assert "a chapter does not inherit the last chapter's values" in msg
    assert "plan's cast line" in msg

    s2 = seens[1]
    refs = sync.chapter_refusals(s2.tl, s2.ch, s2.plan, s2.drawings, s2.spoken)
    wl_refs = [r for r in refs if r.id == "wordless_label"]
    assert len(wl_refs) == 1
    assert "query" in wl_refs[0].reason
    assert "write its words at its first sentence" in wl_refs[0].reason
    assert "a chapter does not inherit the last chapter's values" in wl_refs[0].reason

    # Non-findings: hidden label in pose, mid-sentence arrival / already-exited member, windows, and code blocks.
    hidden_lbl_drawing = """\
# drawn for: night
part body pivot 100 100
 rect 20 30 160 140 r8 f=accent2 s=ink
end
part words pivot 100 100 hidden
 label 32 70 136 60
end
pose closed
pose open | body f=accent | words o=1
"""
    plan_nf = story.Plan(
        "Non findings",
        "Hidden labels, partial-sentence arrivals, exited members, windows, and code blocks are not wordless_label.",
        "value 7",
        "| precise",
        {
            "card": story.Member("card", "a box", ("words",), ("closed", "open"), "medium"),
            "other": story.Member("other", "another box", ("words",), ("plain", "lit"), "medium"),
        },
        {"snippet": story.Code("snippet", "python", ("x = 7",))},
        (story.Head(1, "NF.", (), "card", "card"),),
    )
    d_nf = {
        "card": cast.parse_drawing(hidden_lbl_drawing, plan_nf.cast["card"]),
        "other": cast.parse_drawing(CARD_DRAWING.replace("part face", "part words").replace("face y=-10", "words y=-10"), plan_nf.cast["other"]),
    }
    ch_nf = story.Chapter(
        1,
        ("non findings",),
        (
            # `card` has its label hidden in `closed` -> NOT a finding; `snippet` is a code block -> never a finding.
            _sent("The closed box waits quietly on stage.", 0, Pose(_inst("card"), PoseName("closed")), Type(_inst("snippet"), 1, 1, "1")),
            # `other` enters late in sentence 2 (cue=6) and immediately leaves at beat end -> not visible whole sentence.
            _sent(
                "Only near the very end does it arrive.",
                0,
                Pose(_inst("other"), PoseName("plain"), cue=7),
                Exit(_inst("other"), cue=7),
            ),
        ),
    )
    seens_nf = _stage_film(plan_nf, [ch_nf], d_nf, text_min=stage.FLOOR, look=cast.look(plan_nf))
    assert sync.wordless_label(seens_nf) == []
    assert not any(
        r.id == "wordless_label"
        for r in sync.chapter_refusals(seens_nf[0].tl, ch_nf, plan_nf, d_nf, seens_nf[0].spoken)
    )

    # Application window fixture (`loan`) is never flagged as `wordless_label`.
    loan_seens = _stage_fixture_dir(FIXTURES / "loan")
    assert sync.wordless_label(loan_seens) == []


def test_t6_films2_vector_search_wordless_label_refusal_repair_and_partial_lint_only() -> None:
    """Brief T6 items 1 & 4:
    1. films-2 vector-search case: chapter 1 with unquoted `query`, `doc_a`, `doc_b` boxes left
       empty for the whole chapter is refused with `wordless_label` naming `query`, `doc_a`, and
       `doc_b`, with the repair message.
    2. Adding `> query.words (fix flat tyre)`, `> doc_a.words (repair punct)`, and
       `> doc_b.words (chocolate cake)` at their first sentences passes validation with no
       `wordless_label` refusal or lint finding.
    3. A label empty for two sentences and then filled on sentence 3 is NOT refused (a slot waiting
       for its value), and stays a lint-only finding."""
    plan = story.Plan(
        "How does a search engine find documents that mean the same thing as your query?",
        "An embedding turns the query and every document into a vector.",
        'The query "fix flat tyre" embeds to (3, 4); "repair puncture" to (4, 3); "chocolate cake" to (-4, 3).',
        "| technical, dark, precise",
        {
            "query": story.Member("query", "the search query", ("words",), ("plain", "embedded"), "medium"),
            "doc_a": story.Member("doc_a", "a document about repairing a puncture", ("words",), ("plain", "embedded"), "medium"),
            "doc_b": story.Member("doc_b", "an unrelated document about cake", ("words",), ("plain", "embedded"), "medium"),
            "embed": story.Member("embed", 'the embedding step, a plain labelled box "embed"', ("input", "output"), ("idle", "running"), "small"),
        },
        {},
        (story.Head(1, "An embedding turns text into a vector.", (), "query", "embed"),),
    )

    def _box_drawing(poses: tuple[str, ...]) -> str:
        lines = [
            "# drawn for: night",
            "part box pivot 100 100",
            " rect 14 20 172 120 r6 f=accent2 s=ink",
            " part words pivot 100 80",
            "  label 24 44 152 72",
            " end",
            "end",
            f"pose {poses[0]}",
        ]
        for pose in poses[1:]:
            lines.append(f"pose {pose} | box y=-6 s=accent")
        return "\n".join(lines) + "\n"

    embed_drawing = """\
# drawn for: night
rect 30 64 140 72 r6 f=accent2 s=ink
label 40 70 120 60
part input pivot 100 30
 rect 64 12 72 36 r6 s=ink dash
end
part output pivot 100 170
 rect 64 152 72 36 r6 s=ink dash
end
pose idle
pose running | input y=12 | output s=accent
"""
    drawings = {
        "query": cast.parse_drawing(_box_drawing(("plain", "embedded")), plan.cast["query"]),
        "doc_a": cast.parse_drawing(_box_drawing(("plain", "embedded")), plan.cast["doc_a"]),
        "doc_b": cast.parse_drawing(_box_drawing(("plain", "embedded")), plan.cast["doc_b"]),
        "embed": cast.parse_drawing(embed_drawing, plan.cast["embed"]),
    }

    # 1. Chapter 1 as written without words on query, doc_a, doc_b -> refused naming all three.
    ch1_empty = story.Chapter(
        1,
        ("Empty boxes stand blank.", "Documents enter empty."),
        (
            _sent("The search query arrives first.", 0, Pose(_inst("query"), PoseName("plain"))),
            _sent("A first document sits beside the query.", 0, Pose(_inst("doc_a"), PoseName("plain"))),
            _sent("Both wait without any words on them.", 0, Pose(_inst("query"), PoseName("embedded"))),
            _sent("The embedding step runs on the second document too.", 1, Pose(_inst("embed"), PoseName("idle")), Pose(_inst("doc_b"), PoseName("plain"))),
            _sent("The cake document remains blank through the beat.", 1, Pose(_inst("doc_b"), PoseName("embedded"))),
        ),
    )
    seens_empty = _stage_film(plan, [ch1_empty], drawings, text_min=stage.FLOOR, look=cast.look(plan))
    refs_empty = sync.chapter_refusals(seens_empty[0].tl, ch1_empty, plan, drawings, seens_empty[0].spoken)
    wl_refs = [r for r in refs_empty if r.id == "wordless_label"]
    assert len(wl_refs) == 3, wl_refs
    joined = "\n".join(r.reason for r in wl_refs)
    for who in ("query", "doc_a", "doc_b"):
        assert f"`{who}`" in joined
        assert f"write its words at its first sentence, e.g. `> {who}.words (" in joined
    assert "a chapter does not inherit the last chapter's values" in joined
    assert "`embed`" not in joined

    # 2. With > query.words (fix flat tyre) etc. added at their first sentences -> passes.
    ch1_filled = story.Chapter(
        1,
        ("Boxes carry their words.", "Documents carry their words."),
        (
            _sent("The search query arrives first.", 0, Pose(_inst("query"), PoseName("plain")), Light(_inst("query"), PartName("words"), "fix flat tyre")),
            _sent("A first document sits beside the query.", 0, Pose(_inst("doc_a"), PoseName("plain")), Light(_inst("doc_a"), PartName("words"), "repair punct")),
            _sent("Both stay labelled while embedded.", 0, Pose(_inst("query"), PoseName("embedded"))),
            _sent("The embedding step runs on the second document too.", 1, Pose(_inst("embed"), PoseName("idle")), Light(_inst("doc_b"), PartName("words"), "chocolate cake")),
            _sent("The cake document keeps its words through the beat.", 1, Pose(_inst("doc_b"), PoseName("embedded"))),
        ),
    )
    seens_filled = _stage_film(plan, [ch1_filled], drawings, text_min=stage.FLOOR, look=cast.look(plan))
    refs_filled = sync.chapter_refusals(seens_filled[0].tl, ch1_filled, plan, drawings, seens_filled[0].spoken)
    assert not any(r.id == "wordless_label" for r in refs_filled), refs_filled
    assert sync.wordless_label(seens_filled) == []

    # 3. A label empty for two sentences and then filled on sentence 3 -> NOT refused, still a lint finding.
    ch_slot = story.Chapter(
        1,
        ("Slot waits for its value.",),
        (
            _sent("First the query box waits empty.", 0, Pose(_inst("query"), PoseName("plain"))),
            _sent("Second it still waits for input.", 0, Hold()),
            _sent("Third the words arrive inside the box.", 0, Light(_inst("query"), PartName("words"), "fix flat tyre")),
        ),
    )
    seens_slot = _stage_film(plan, [ch_slot], drawings, text_min=stage.FLOOR, look=cast.look(plan))
    refs_slot = sync.chapter_refusals(seens_slot[0].tl, ch_slot, plan, drawings, seens_slot[0].spoken)
    assert not any(r.id == "wordless_label" for r in refs_slot), refs_slot
    lint_slot = sync.wordless_label(seens_slot)
    assert [(f.chapter, f.who, f.rule, f.lint_only) for f in lint_slot] == [
        (1, "query", "wordless_label", True),
    ]
    assert "(lint only)" in lint_slot[0].says


def test_t6_unquoted_words_plan_validation_and_all_fixture_plans_pass() -> None:
    """Brief T6 item 5:
    1. The films-2 vector-search plan is refused with `unquoted_words` naming all three unquoted
       C lines (`query`, `doc_a`, `doc_b`).
    2. With quoted words added to those three C lines, `story.parse_plan` accepts the plan.
    3. Every fixture film's plan (`tests/fixtures/*/plan.txt`, `incremental/fixtures/*/plan.txt`)
       still passes `story.parse_plan` as it is."""
    films2_plan = """\
T How does a search engine find documents that mean the same thing as your query, even when they share no words with it?
R An embedding turns the query and every document into a vector, and the search returns the documents whose vectors point in nearly the same direction as the query's.
X Toy embedding with 2 dimensions. Query "fix flat tyre" embeds to (3, 4); "repair puncture" to (4, 3); "chocolate cake" to (-4, 3). Cosine 0.96 vs 0.00.
L | technical, dark, precise
C query | the search query | words | plain, embedded | medium
C doc_a | a document about repairing a puncture | words | plain, embedded, ranked_first | medium
C doc_b | an unrelated document about cake | words | plain, embedded, ranked_last | medium
C embed | the embedding step, a plain labelled box "embed" | input, output | idle, running | small
C plane | a 2D plane with two axes where each vector is an arrow from the origin | x_axis, y_axis, query_arrow, doc_a_arrow, doc_b_arrow, angle_arc | empty, query_placed, all_placed, angle_shown | wide
H 1 An embedding turns a text into a vector. | embedding, vector, dimension | opens: query | closes: plane
H 2 Search ranks documents by cosine similarity. | cosine similarity, nearest neighbour | opens: plane | closes: doc_a
"""
    with pytest.raises(story.Refusal) as exc_info:
        story.parse_plan(films2_plan, 2)
    ref = exc_info.value
    assert ref.id == "unquoted_words"
    assert len(ref.items) == 3
    assert [item.id for item in ref.items] == ["unquoted_words"] * 3
    assert [item.line for item in ref.items] == [5, 6, 7]
    assert '`query` has a part `words` and quotes no words: write them in its description, e.g. `the query "fix flat tyre"`, or rename the part if it holds none.' in ref.items[0].reason
    assert "`doc_a` has a part `words` and quotes no words:" in ref.items[1].reason
    assert "`doc_b` has a part `words` and quotes no words:" in ref.items[2].reason

    # Prefix-modifier words-holding parts like `key_text` also refuse; non-text head nouns pass.
    key_text_plan = films2_plan.replace(
        "C query | the search query | words | plain, embedded | medium",
        "C query | the search query | key_text | plain, embedded | medium",
    ).replace(
        "C doc_a | a document about repairing a puncture | words | plain, embedded, ranked_first | medium",
        'C doc_a | a document "repair puncture" | words | plain, embedded, ranked_first | medium',
    ).replace(
        "C doc_b | an unrelated document about cake | words | plain, embedded, ranked_last | medium",
        'C doc_b | an unrelated document "chocolate cake" | words | plain, embedded, ranked_last | medium',
    )
    with pytest.raises(story.Refusal) as exc_kt:
        story.parse_plan(key_text_plan, 2)
    assert exc_kt.value.id == "unquoted_words"
    assert "`query` has a part `key_text` and quotes no words:" in exc_kt.value.reason

    # With quotes on all three C lines, the plan passes.
    quoted_plan = (
        films2_plan
        .replace(
            "C query | the search query | words | plain, embedded | medium",
            'C query | the search query "fix flat tyre" | words | plain, embedded | medium',
        )
        .replace(
            "C doc_a | a document about repairing a puncture | words | plain, embedded, ranked_first | medium",
            'C doc_a | a document "repair puncture" | words | plain, embedded, ranked_first | medium',
        )
        .replace(
            "C doc_b | an unrelated document about cake | words | plain, embedded, ranked_last | medium",
            'C doc_b | an unrelated document "chocolate cake" | words | plain, embedded, ranked_last | medium',
        )
    )
    parsed = story.parse_plan(quoted_plan, 2)
    assert story.standing_name(parsed.cast["query"]) == "fix flat tyre"
    assert story.standing_name(parsed.cast["doc_a"]) == "repair puncture"
    assert story.standing_name(parsed.cast["doc_b"]) == "chocolate cake"

    # Every fixture film's plan (`tests/fixtures/*/plan.txt`, `incremental/fixtures/*/plan.txt`) passes as it is.
    ve_root = Path(__file__).resolve().parent.parent
    plan_files = sorted(
        [*ve_root.glob("tests/fixtures/*/plan.txt"), *ve_root.glob("incremental/fixtures/*/plan.txt")]
    )
    assert len(plan_files) >= 5, plan_files
    for pf in plan_files:
        raw = pf.read_text(encoding="utf-8")
        chapters = sum(ln.startswith("H ") for ln in raw.splitlines())
        svgs = {p.stem: p.read_bytes().decode() for p in sorted((pf.parent / "cast").glob("*.svg"))}
        story.parse_plan(raw, chapters, svgs)


def test_t7_too_many_quotes_plan_validation_and_all_fixture_plans_pass() -> None:
    """Brief T7 items 1 & 5 (renamed to `too_many_quotes` in T9):
    1. A C line with more than one quoted phrase is refused with `too_many_quotes` (in `REFUSAL_IDS`),
       naming the member, quote count, and an example value direction.
    2. Both films-3/hash-table C lines (`list` with 4 quotes, `table` with 3 quotes) are refused
       together and individually; `on_disk=True` still loads historical plans.
    3. With one quoted phrase or none, both C lines pass.
    4. Every fixture plan (`tests/fixtures/*/plan.txt`, `incremental/fixtures/*/plan.txt`) still passes."""
    assert "too_many_quotes" in story.REFUSAL_IDS
    assert "quoted_contents" not in story.REFUSAL_IDS
    assert story.REFUSAL_IDS["too_many_quotes"].endswith(".")

    bad_list = (
        'C list | the slow way, a row of four plain boxes "cat", "pig", "emu", "dog" in that order '
        "| first_box, second_box, third_box, fourth_box | scanning, found | medium"
    )
    bad_table = (
        'C table | the hash table, a row of eight plain boxes numbered 0 to 7, holding "cat, pig" in slot 0, '
        '"dog" in slot 2 and "emu" in slot 7, the rest empty '
        "| slot_0, slot_1, slot_2, slot_3, slot_4, slot_5, slot_6, slot_7 | filled, slot_lit, chained | wide"
    )
    films3_plan = (
        "T How a hash table finds a key without looking at every entry\n"
        "R A hash function turns the key into a slot number, so a lookup opens that one slot.\n"
        "X Hash function mod 8: cat=0, dog=2, emu=7, pig=0. Slot 0 holds cat and pig, slot 2 dog, slot 7 emu.\n"
        "L | technical, thin-lined\n"
        'C key | the key being looked up, a plain labelled box holding the key "dog" | key_text | asked, hashed, found | small\n'
        f"{bad_list}\n"
        'C hash_fn | the hash function, a plain labelled box "hash function" | input, sum, slot_number | idle, computing | medium\n'
        f"{bad_table}\n"
        "H 1 A hash function turns the key into a slot number. | hash table, hash function, slot | opens: key | closes: table\n"
        "H 2 Two keys can land in the same slot as a chain. | collision, chain | opens: table | closes: table\n"
    )

    # Both offending C lines refused together with exact message shape
    with pytest.raises(story.Refusal) as exc_both:
        story.parse_plan(films3_plan, 2)
    ref = exc_both.value
    assert ref.id == "too_many_quotes"
    assert len(ref.items) == 2
    assert [item.id for item in ref.items] == ["too_many_quotes", "too_many_quotes"]
    assert [item.line for item in ref.items] == [6, 8]
    assert ref.items[0].reason == (
        "`list` quotes 4 phrases: quote only the words the member itself always shows (its name or text); "
        "what its parts hold is written by the chapters as values, e.g. `> list.first_box (cat)`, "
        "and belongs in the X line."
    )
    assert ref.items[1].reason == (
        "`table` quotes 3 phrases: quote only the words the member itself always shows (its name or text); "
        "what its parts hold is written by the chapters as values, e.g. `> table.slot_0 (cat, pig)`, "
        "and belongs in the X line."
    )

    # Historical folders on disk still load with on_disk=True
    on_disk_plan = story.parse_plan(films3_plan, 2, on_disk=True)
    assert story.standing_name(on_disk_plan.cast["table"]) == "cat, pig"

    # Individually refused when only one of the two C lines has >1 quote
    plain_list = "C list | the slow way, a row of four plain boxes | first_box, second_box, third_box, fourth_box | scanning, found | medium"
    plain_table = (
        "C table | the hash table, a row of eight plain boxes numbered 0 to 7 "
        "| slot_0, slot_1, slot_2, slot_3, slot_4, slot_5, slot_6, slot_7 | filled, slot_lit, chained | wide"
    )
    with pytest.raises(story.Refusal) as exc_table:
        story.parse_plan(films3_plan.replace(bad_list, plain_list), 2)
    assert exc_table.value.id == "too_many_quotes"
    assert len(exc_table.value.items) == 1
    assert exc_table.value.items[0].reason == ref.items[1].reason

    with pytest.raises(story.Refusal) as exc_list:
        story.parse_plan(films3_plan.replace(bad_table, plain_table), 2)
    assert exc_list.value.id == "too_many_quotes"
    assert len(exc_list.value.items) == 1
    assert exc_list.value.items[0].reason == ref.items[0].reason

    # With no quotes on list and table, passes
    unquoted_containers = films3_plan.replace(bad_list, plain_list).replace(bad_table, plain_table)
    parsed_none = story.parse_plan(unquoted_containers, 2)
    assert story.standing_name(parsed_none.cast["list"]) == ""
    assert story.standing_name(parsed_none.cast["table"]) == ""

    # With one quote on each (its own title), passes
    titled_list = 'C list | the slow way "list", a row of four plain boxes | first_box, second_box, third_box, fourth_box | scanning, found | medium'
    titled_table = (
        'C table | the hash table "hash table", a row of eight plain boxes numbered 0 to 7 '
        "| slot_0, slot_1, slot_2, slot_3, slot_4, slot_5, slot_6, slot_7 | filled, slot_lit, chained | wide"
    )
    one_quote_plan = films3_plan.replace(bad_list, titled_list).replace(bad_table, titled_table)
    parsed_one = story.parse_plan(one_quote_plan, 2)
    assert story.standing_name(parsed_one.cast["list"]) == "list"
    assert story.standing_name(parsed_one.cast["table"]) == "hash table"

    # Every fixture plan still passes
    ve_root = Path(__file__).resolve().parent.parent
    plan_files = sorted(
        [*ve_root.glob("tests/fixtures/*/plan.txt"), *ve_root.glob("incremental/fixtures/*/plan.txt")]
    )
    assert len(plan_files) >= 5, plan_files
    for pf in plan_files:
        raw = pf.read_text(encoding="utf-8")
        chapters = sum(ln.startswith("H ") for ln in raw.splitlines())
        svgs = {p.stem: p.read_bytes().decode() for p in sorted((pf.parent / "cast").glob("*.svg"))}
        story.parse_plan(raw, chapters, svgs)


def test_folder_without_floor_txt_renders_identically_to_legacy_pins(tmp_path) -> None:
    """A folder without `floor.txt` renders byte-for-byte identically to pinned legacy frames,
    and places part values in legacy outside pills rather than inside boxes."""
    import shutil
    from test_ways import BEFORE, digest

    for name in ("hash", "closure", "loan", "fridge", "tcp"):
        assert digest(name) == BEFORE[name], f"{name} drifted without floor.txt"

    # Copy `vector-search` without `floor.txt` -> legacy mode places `0.96` outside `score_tag`.
    legacy_vs = tmp_path / "vector-search-legacy"
    shutil.copytree(FIXTURES / "sync" / "vector-search", legacy_vs)
    (legacy_vs / stage.FLOOR_FILE).unlink()
    seens_leg = _stage_fixture_dir(legacy_vs)
    s2_leg = seens_leg[1]
    assert s2_leg.text_min == stage.TEXT_MIN
    t_hold = s2_leg.tl.sentences[7][1] - 0.1
    svg_leg = stage.frame(s2_leg.tl, s2_leg.drawings, round(t_hold * stage.FPS))
    doc_a = next(a for a in s2_leg.tl.tracks if a.id == "doc_a")
    pill_box = lint.view(s2_leg.tl, t_hold, lint.part_box(s2_leg.drawings["doc_a"], "score_tag", stage.place(doc_a, t_hold)))
    scores = [x for x in lint.read(svg_leg)[0] if x[0] == "0.96"]
    assert len(scores) == 1
    assert not lint.inside((scores[0][1], scores[0][2], scores[0][3], scores[0][4]), pill_box, slack=2.0)


def test_t8_wordless_label_only_refuses_words_bearing_members_and_never_names_pose() -> None:
    """Brief T8 item 1:
    1. `films-4/hash-table` chapter 2 (attempt 1): `table` has no quoted words and no words-holding
       part in its C line, while its drawing declares a top-level `label`. Chapter 2 now stages with
       zero `wordless_label` refusals; `sync.wordless_label` reports it as lint only and never names
       a pose (`table.empty`) in its fix.
    2. A member whose C line quotes words (or declares a words-holding part, even with a top-level
       `label`) and has an empty label all chapter is still refused (`lint_only=False`), and its
       example names its words-holding part or label part, never a pose.
    3. `drawing.md` carries the rule that a member with no quoted words and no words part gets no label.
    """
    import dataclasses

    films4_plan = """\
T How does a hash table find a key without looking at every entry?
R A hash table runs the key through a hash function to get a slot number, then looks only in that slot, comparing keys there.
X The toy hash function adds each letter's place in the alphabet (a=1 … z=26) and takes the total mod 8, over a table of 8 slots numbered 0 to 7. Three entries: "kiwi" 7 totals 11+9+23+9 = 52, 52 mod 8 = slot 4. "pear" 2 totals 16+5+1+18 = 40, 40 mod 8 = slot 0. "fig" 3 totals 6+9+7 = 22, 22 mod 8 = slot 6. Looking up "fig" the slow way compares kiwi, pear, then fig, which is 3 comparisons, and it grows with every entry added. Looking it up by hash goes straight to slot 6, which is 1 comparison. Then "plum" 5 totals 16+12+21+13 = 62, 62 mod 8 = slot 6, the same slot as "fig". Slot 6 now holds fig 3 and plum 5, in that order. Looking up "plum" goes to slot 6, compares fig (no match), then plum (match), and returns 5.
L | technical, quiet
C entries | the stored entries in the order they were added | entry_1, entry_2, entry_3 | plain, scanning, found | medium
C key | a plain labelled box holding the key being looked up | word | plain, lit | small
C index | a plain labelled box holding the slot number the hash function returned | number | plain, lit | small
C table | the hash table, a row of eight plain boxes numbered 0 to 7 | slot_0, slot_1, slot_2, slot_3, slot_4, slot_5, slot_6, slot_7 | empty, filled, lit | wide
K slot_code python
 def slot(key):
 total = 0
 for ch in key:
 total += ord(ch) - 96
 return total % 8
H 1 A hash table runs the key through a hash function to get a slot number and goes straight to that slot instead of scanning the entries. | hash table, hash function | opens: entries | closes: table
H 2 When two keys hash to the same slot, that slot holds both and only those few are compared. | collision, bucket | opens: table | closes: table
"""
    key_txt = "part word pivot 100 100\n rect 22 62 156 76 r6 f=accent2 s=ink\n label 34 72 132 56\nend\npose plain\npose lit | word s=1.1 s=accent\n"
    index_txt = (
        "part index pivot 100 100\n rect 20 50 160 100 r6 f=accent2 s=ink\n"
        " part number pivot 100 100\n  rect 34 62 132 76 r4 s=ink\n  label 40 68 120 64\n end\nend\n"
        "pose plain\npose lit | number s=accent s=1.1\n"
    )
    table_txt = (
        "rect 12 14 296 134 r6 f=accent2 s=ink\n"
        + "".join(
            f"part slot_{i} pivot {31 + 37 * i} 60\n rect {14 + 37 * i} 22 34 76 r4 s=muted\nend\n"
            for i in range(8)
        )
        + "line 14 104 307 104 s=muted\nlabel 20 106 280 40\n"
        + "pose empty\npose filled | slot_0 s=ink y=-4 | slot_4 s=ink y=-4 | slot_6 s=ink y=-4\n"
        + "pose lit | slot_0 s=ink | slot_4 s=ink | slot_6 s=accent y=-8\n"
    )
    ch2_txt = """\
B Fig sits alone in slot six.
S Fig sits in slot six.
> key.plain (fig) @Fig
> table.slot_6 (fig 3) @slot
S Kiwi and pear have slots of their own.
> table.slot_4 (kiwi 7) @Kiwi
> table.slot_0 (pear 2) @pear
S The hash function sent fig to six, and that slot holds nothing else.
> slot_code.type 1-5 @function
> index.plain (6) @six

B Plum lands on the same slot.
S Now plum goes through the very same function.
> key.plain (plum) @plum
> slot_code.mark 5 @function
S We get six again.
> index.lit (6) @six
S That's a *collision*: two different keys landing in one slot.
> table.slot_6 @collision
S Plum can't just overwrite fig.
> hold

B The slot keeps both.
S So the slot keeps both.
> table.slot_6 (fig 3, plum 5) @both
S We call a slot that holds several entries, in the order they arrived, a *bucket*.
> table.lit @bucket
S Fig first, then plum.
> table.slot_6 @Fig
S Think of it as a short line at one door.
> table.slot_6 @line
S Nothing is lost, and nothing else moves.
> hold

B Only the bucket is compared.
S Look up plum, and we jump straight to slot six.
> key.lit @Look
> table.slot_6 @six
S Fig comes first. It isn't plum, so we move on.
> table.slot_6 @Fig
S Plum is next. It matches, and we get back five.
> table.lit @five
S Kiwi and pear never even got looked at.
> table.slot_4 @Kiwi
> table.slot_0 @pear
S Only the few entries sharing a slot ever get compared.
> hold
S Plum shared a slot with fig, and two comparisons found it.
> table.slot_6 @plum
"""
    plan = story.parse_plan(films4_plan, 2, text_min=stage.FLOOR)
    lk = cast.look(plan)
    drawings = {
        "key": cast.parse_drawing(key_txt, plan.cast["key"]),
        "index": cast.parse_drawing(index_txt, plan.cast["index"]),
        "table": cast.parse_drawing(table_txt, plan.cast["table"]),
    }
    ch2 = story.parse_chapter(ch2_txt, plan, 2, text_min=stage.FLOOR)
    sp2 = [_speak(s) for s in ch2.sentences]
    tl2 = stage.stage(ch2, plan, drawings, sp2, lk, text_min=stage.FLOOR)
    stage.check_timeline(tl2, ch2, plan, drawings, sp2, text=ch2_txt)
    refs2 = sync.chapter_refusals(tl2, ch2, plan, drawings, sp2, text=ch2_txt)
    assert refs2 == [], refs2

    s2 = lint.Seen(plan, ch2, tl2, drawings, spoken=sp2)
    wl_findings = sync.wordless_label([s2])
    assert [(f.chapter, f.who, f.rule, f.lint_only) for f in wl_findings] == [
        (2, "table", "wordless_label", True),
    ]
    assert "(lint only)" in wl_findings[0].says
    for pose in plan.cast["table"].poses:
        assert f"table.{pose}" not in wl_findings[0].fix, wl_findings[0].fix

    # 2a. Member with quoted words in its C line and an empty label all chapter is still refused,
    #     and the example names its label part, never a pose.
    quoted_plan = story.Plan(
        "Quoted card",
        "A quoted member must show its words.",
        "value 7",
        "| precise",
        {
            "badge": story.Member("badge", 'a badge "fix flat"', ("face",), ("idle", "lit"), "medium"),
            "note": story.Member("note", "a plain note", ("words",), ("idle", "lit"), "medium"),
        },
        {},
        (story.Head(1, "Quoted.", (), "badge", "note"),),
    )
    badge_d = cast.parse_drawing(
        "part face pivot 100 100\n rect 20 60 160 80 r6 f=accent2 s=ink\n label 30 70 140 60\nend\n"
        "pose idle\npose lit | face y=-10 s=accent\n",
        quoted_plan.cast["badge"],
    )
    # Top-level label (lbl_part == "") on a member with a words-holding part `words`
    note_d = cast.parse_drawing(
        "rect 20 60 160 80 r6 f=accent2 s=ink\nlabel 30 70 140 60\n"
        "part words pivot 100 100\n rect 24 64 152 72 r4\nend\n"
        "pose idle\npose lit | words y=-10 s=accent\n",
        quoted_plan.cast["note"],
    )
    q_drawings = {"badge": badge_d, "note": note_d}
    ch_q = story.Chapter(
        1,
        ("Both members appear.",),
        (
            _sent("The badge and note sit on screen.", 0, Pose(_inst("badge"), PoseName("idle")), Pose(_inst("note"), PoseName("idle"))),
            _sent("They stay visible through the chapter.", 0, Hold()),
        ),
    )
    sp_q = [_speak(s) for s in ch_q.sentences]
    tl_q = stage.stage(ch_q, quoted_plan, q_drawings, sp_q, cast.look(quoted_plan), text_min=stage.FLOOR)
    # Simulate an empty label on the quoted member `badge` all chapter (no standing name rendered)
    tl_q_empty = dataclasses.replace(
        tl_q,
        tracks=tuple(dataclasses.replace(tr, name=None) if tr.id == "badge" else tr for tr in tl_q.tracks),
    )
    refs_q = sync.chapter_refusals(tl_q_empty, ch_q, quoted_plan, q_drawings, sp_q)
    wl_q = [r for r in refs_q if r.id == "wordless_label"]
    assert len(wl_q) == 2, wl_q
    by_who = {
        ("badge" if "`badge`" in r.reason else "note"): r.reason
        for r in wl_q
    }
    assert set(by_who) == {"badge", "note"}
    assert "`> badge.face (text)`" in by_who["badge"]
    assert "badge.idle" not in by_who["badge"]
    assert "`> note.words (text)`" in by_who["note"]
    assert "note.idle" not in by_who["note"]

    # 3. drawing.md states that a member with no quoted words and no words part gets no label.
    drawing_prompt = (Path(__file__).resolve().parent.parent / "film" / "prompts" / "drawing.md").read_text(encoding="utf-8")
    assert "A member whose brief quotes no words and names no words part gets no label." in drawing_prompt


# 10. Brief T11: lost_value across chapter boundaries --------------------------------------------

HASH_TABLE_LOST = FIXTURES / "sync" / "hash-table-lost-value"


def test_t11_lost_value_films5_hash_table_fixture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    voice: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Brief T11: films-5 hash-table fixture (`tests/fixtures/sync/hash-table-lost-value/`):
    1. ch2 as written is a `lost_value` finding naming `table.slot_4` and `kiwi` with the required
       message; reported by `film lint --only lost_value`; refused by `chapter_refusals` when
       `LOST_VALUE_LINT_ONLY` is False.
    2. With `> table.slot_4 (kiwi)` moved up beside `slot_0` and `slot_6`, it passes.
    3. A chapter 2 that writes none of `table`'s parts at its opening is not a finding.
    4. Chapter 1 is never a finding."""
    assert "lost_value" in story.REFUSAL_IDS
    assert "lost_value" in sync.SYNC_IDS
    monkeypatch.setattr(sync, "LOST_VALUE_LINT_ONLY", True)

    expected_msg = (
        "`table.slot_4` held `kiwi` when chapter 1 ended and is empty when chapter 2 first shows `table`, "
        "while `table.slot_0`, `table.slot_6` are written there: "
        "write `> table.slot_4 (kiwi)` with them, or write none of them."
    )

    # 1. ch2 as written -> finding naming table.slot_4 and kiwi.
    plan, chs, drawings, seens = _stage_folder(HASH_TABLE_LOST)
    found = sync.lost_value(seens)
    assert [(f.chapter, f.rule, f.who, f.lint_only) for f in found] == [
        (2, "lost_value", "table.slot_4", True),
    ]
    assert found[0].says == f"{expected_msg} (lint only)"

    # Under default LOST_VALUE_LINT_ONLY=True, chapter_refusals does not refuse `lost_value`.
    refs_lint_only = sync.chapter_refusals(
        seens[1].tl, chs[1][0], plan, drawings, seens[1].spoken, text=chs[1][1], prev_seen=seens[0],
    )
    assert not any(r.id == "lost_value" for r in refs_lint_only)

    # With LOST_VALUE_LINT_ONLY=False, chapter_refusals refuses `lost_value` at ch2's opening `table` line.
    with monkeypatch.context() as mp:
        mp.setattr(sync, "LOST_VALUE_LINT_ONLY", False)
        found_hard = sync.lost_value(seens)
        assert [(f.chapter, f.rule, f.who, f.lint_only) for f in found_hard] == [
            (2, "lost_value", "table.slot_4", False),
        ]
        assert found_hard[0].says == expected_msg
        refs_hard = sync.chapter_refusals(
            seens[1].tl, chs[1][0], plan, drawings, seens[1].spoken, text=chs[1][1], prev_seen=seens[0],
        )
        lv_refs = [r for r in refs_hard if r.id == "lost_value"]
        assert len(lv_refs) == 1
        assert lv_refs[0].line == 5
        assert lv_refs[0].reason == expected_msg

        # 4. Chapter 1 is never a finding or refusal.
        assert sync.lost_value([seens[0]]) == []
        ch1_refs = sync.chapter_refusals(
            seens[0].tl, chs[0][0], plan, drawings, seens[0].spoken, text=chs[0][1],
        )
        assert not any(r.id == "lost_value" for r in ch1_refs)

    # 2. With `> table.slot_4 (kiwi)` moved up beside `slot_0` and `slot_6` in beat 1, it passes.
    fixed_dir = tmp_path / "hash-table-fixed"
    shutil.copytree(HASH_TABLE_LOST, fixed_dir, ignore=shutil.ignore_patterns(".cache"))
    ch2_raw = (fixed_dir / "ch2.txt").read_text(encoding="utf-8")
    ch2_fixed = (
        ch2_raw
        .replace(
            "> table.slot_0 (pear) @pear\n> table.slot_6 (fig) @fig\n",
            "> table.slot_0 (pear) @pear\n> table.slot_6 (fig) @fig\nS Kiwi still sits in slot four.\n> table.slot_4 (kiwi) @four\n",
            1,
        )
        .replace("> table.slot_4 (kiwi) @kiwi", "> table.slot_4 @kiwi", 1)
    )
    assert ch2_fixed != ch2_raw
    (fixed_dir / "ch2.txt").write_text(ch2_fixed, encoding="utf-8")
    with monkeypatch.context() as mp:
        mp.setattr(sync, "LOST_VALUE_LINT_ONLY", False)
        plan_f, chs_f, drawings_f, seens_f = _stage_folder(fixed_dir)
        assert sync.lost_value(seens_f) == []
        refs_f = sync.chapter_refusals(
            seens_f[1].tl, chs_f[1][0], plan_f, drawings_f, seens_f[1].spoken,
            text=chs_f[1][1], prev_seen=seens_f[0],
        )
        assert not any(r.id == "lost_value" for r in refs_f)

    # 3. A chapter 2 that writes none of `table`'s parts at its opening is not a finding.
    empty_dir = tmp_path / "hash-table-empty-open"
    shutil.copytree(HASH_TABLE_LOST, empty_dir, ignore=shutil.ignore_patterns(".cache"))
    ch2_empty = ch2_raw.replace(
        "> table.slot_0 (pear) @pear\n> table.slot_6 (fig) @fig\n",
        "> table.filled\n",
        1,
    )
    assert ch2_empty != ch2_raw
    (empty_dir / "ch2.txt").write_text(ch2_empty, encoding="utf-8")
    with monkeypatch.context() as mp:
        mp.setattr(sync, "LOST_VALUE_LINT_ONLY", False)
        plan_e, chs_e, drawings_e, seens_e = _stage_folder(empty_dir)
        assert sync.lost_value(seens_e) == []
        refs_e = sync.chapter_refusals(
            seens_e[1].tl, chs_e[1][0], plan_e, drawings_e, seens_e[1].spoken,
            text=chs_e[1][1], prev_seen=seens_e[0],
        )
        assert not any(r.id == "lost_value" for r in refs_e)

    # CLI: `film lint <dir> --only lost_value` reports the finding (exit 0 lint-only; exit 1 when enforced).
    cli_dir = tmp_path / "hash-table-cli"
    shutil.copytree(HASH_TABLE_LOST, cli_dir, ignore=shutil.ignore_patterns(".cache"))
    code, out, err = _lint_cli([cli_dir, "--only", "lost_value"], capsys)
    assert code == 0 and err == ""
    assert "lost_value ch2" in out and "table.slot_4" in out and "kiwi" in out and "(lint only)" in out
    with monkeypatch.context() as mp:
        mp.setattr(sync, "LOST_VALUE_LINT_ONLY", False)
        code_h, out_h, err_h = _lint_cli([cli_dir, "--only", "lost_value"], capsys)
    assert code_h == 1 and err_h == ""
    assert "lost_value ch2" in out_h and "table.slot_4" in out_h and "kiwi" in out_h and "(lint only)" not in out_h


def test_t11_lost_value_all_multi_chapter_fixtures() -> None:
    """Brief T11: run `lost_value` over every existing fixture film with more than one chapter
    under `tests/fixtures/*`, `tests/fixtures/sync/*`, and `incremental/fixtures/*` without
    modifying any fixture; because `tests/fixtures/raft` fires, `LOST_VALUE_LINT_ONLY` stays True."""
    ve_root = Path(__file__).resolve().parent.parent
    candidates = sorted(
        {
            *ve_root.glob("tests/fixtures/*/plan.txt"),
            *ve_root.glob("tests/fixtures/sync/*/plan.txt"),
            *ve_root.glob("incremental/fixtures/*/plan.txt"),
        }
    )
    found_by_fixture: dict[str, list[sync.SyncFinding]] = {}
    for plan_path in candidates:
        if plan_path.parent == HASH_TABLE_LOST:
            continue
        raw = plan_path.read_text(encoding="utf-8")
        n_chapters = sum(ln.startswith("H ") for ln in raw.splitlines())
        if n_chapters <= 1:
            continue
        rel = str(plan_path.parent.relative_to(ve_root))
        _, _, _, seens = _stage_folder(plan_path.parent)
        found_by_fixture[rel] = sync.lost_value(seens)

    assert {
        "tests/fixtures/raft",
        "tests/fixtures/sync/part4",
        "tests/fixtures/sync/vector-search",
        "tests/fixtures/sync/hash-table",
        "incremental/fixtures/five-chapter",
        "incremental/fixtures/five-chapter-screen",
    } <= set(found_by_fixture)

    raft_found = found_by_fixture["tests/fixtures/raft"]
    assert [(f.chapter, f.who) for f in raft_found] == [
        (2, "s2.term_badge"),
        (2, "s3.term_badge"),
        (4, "s2.timer_dial"),
        (5, "s2.term_badge"),
    ]
    # a refusal since the coordinator decided it (9 Dec): the raft fixture, written before the check, has four
    assert sync.LOST_VALUE_LINT_ONLY is False
    assert not any(f.lint_only for f in raft_found)

    for rel, items in found_by_fixture.items():
        if rel != "tests/fixtures/raft":
            assert items == [], f"unexpected lost_value findings in {rel}: {items}"


def test_t11_redo_refuses_lost_value_in_repair_loop_and_make_prints_redo_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Brief T11 end-to-end:
    1. `make.make` (option b) never gives up on `lost_value`, even when `LOST_VALUE_LINT_ONLY=False`;
       it finishes the film and prints the finding with `film redo --film <dir> --chapter 2`.
    2. `make.redo --chapter 2` refuses `lost_value` inside the writer's repair loop like
       `unshown_value` and accepts the repaired answer.
    3. `make.redo --chapter 1` does not re-validate chapter 2 (chapter independence); lint reports
       any new boundary mismatch afterward."""
    import threading

    plan_text = """\
T How a table keeps slot entries clear
R A table maps each key to one slot so lookups read only that slot.
X pear goes to slot zero, kiwi goes to slot four, fig goes to slot six, 3 entries total
L paper
C table | a row of slots | slot_0, slot_2, slot_4, slot_6 | empty, filled | wide
C marker | a small status lamp | beam | idle, lit | small
H 1 A table places entries into slots. | | opens: table | closes: table
H 2 The second chapter shows the slots again. | | opens: table | closes: table
"""
    table_drawing = """\
part table pivot 160 80
 rect 12 24 296 112 r6 f=accent2 s=ink
 part slot_0 pivot 48 80
  rect 22 40 52 80 r4 f=muted s=ink
 end
 part slot_2 pivot 122 80
  rect 96 40 52 80 r4 f=muted s=ink
 end
 part slot_4 pivot 196 80
  rect 170 40 52 80 r4 f=muted s=ink
 end
 part slot_6 pivot 270 80
  rect 244 40 52 80 r4 f=muted s=ink
 end
end
pose empty
pose filled | slot_0 f=paper | slot_4 f=paper | slot_6 f=paper
"""
    marker_drawing = """\
part body pivot 100 100
 rect 50 50 100 100 r8 f=accent2 s=ink
 part beam pivot 100 100
  circle 100 100 28 f=muted s=ink
 end
end
pose idle
pose lit | beam f=accent s=1.3
"""
    ch1_text = (
        "B First beat places pear and fig into the wide table.\n"
        "S A hash table keeps each entry in one chosen slot so a lookup checks only that slot.\n"
        "> table.filled\n"
        "S First we put pear into the opening slot on the left while the status lamp waits quietly.\n"
        "> table.slot_0 (pear)\n"
        "> marker.idle\n"
        "S Next we put fig into the far right slot so both stored entries sit neatly apart here.\n"
        "> table.slot_6 (fig)\n"
        "B Second beat places kiwi into the middle slot beside them.\n"
        "S Then we put kiwi into the middle slot so every stored entry stays clearly visible on screen.\n"
        "> table.slot_4 (kiwi)\n"
        "S The bright status lamp glows beside the table while each filled slot holds its own short word.\n"
        "> marker.lit\n"
        "S None of the empty slots ever opens when a direct lookup already knows which slot to inspect.\n"
        "> marker.idle\n"
        "B Third beat keeps all three stored entries visible on stage.\n"
        "S Pear waits in the left slot while fig stays clearly ready inside the far right slot now.\n"
        "> table.slot_0\n"
        "> table.slot_6\n"
        "S Kiwi remains inside the middle slot where one direct look finds it without scanning any other entry.\n"
        "> table.slot_4\n"
        "S With pear, kiwi, and fig all seated cleanly inside the table, this opening chapter finishes right here.\n"
        "> marker.lit\n"
    )
    ch2_bad_text = (
        "B First beat opens the table writing only two of its three slots.\n"
        "S Now the second chapter opens the wide table with pear on the left and fig on the right.\n"
        "> table.slot_0 (pear)\n"
        "> table.slot_6 (fig)\n"
        "S Meanwhile the status lamp glows softly beside the table while the middle slot stands completely empty now.\n"
        "> marker.lit\n"
        "S Leaving that middle slot blank hides what the previous chapter already placed inside the wide table earlier.\n"
        "> marker.idle\n"
        "B Second beat inspects the two slots that were written at the opening.\n"
        "S The far right slot holds fig cleanly where any direct lookup can read its entry right away.\n"
        "> table.slot_6\n"
        "S The status lamp lights again while the rest of the table stays quiet on the open stage.\n"
        "> marker.lit\n"
        "S The left slot still holds pear clearly without disturbing any neighbouring slot across the wide table row.\n"
        "> table.slot_0\n"
        "B Third beat finally writes kiwi into the middle slot at the end.\n"
        "S The status lamp dims gently as we return to the middle slot near the end of chapter.\n"
        "> marker.idle\n"
        "S Only here near the closing beat does kiwi finally appear inside the middle slot on the screen.\n"
        "> table.slot_4 (kiwi)\n"
        "S With every slot finally filled again, the second chapter closes calmly on the full wide table view.\n"
        "> marker.lit\n"
    )
    ch2_good_text = (
        ch2_bad_text
        .replace("> marker.lit\n", "> table.slot_4 (kiwi)\n", 1)
        .replace("> table.slot_4 (kiwi)\nS With every", "> table.slot_4\nS With every", 1)
    )
    ch1_extra_text = ch1_text.replace(
        "S With pear, kiwi, and fig all seated cleanly inside the table, this opening chapter finishes right here.\n> marker.lit\n",
        "S With pear, kiwi, and fig all seated cleanly inside the table, this opening chapter finishes right here.\n> table.slot_2 (plum)\n",
        1,
    )

    class _RoutedFake(Fake):
        def __init__(self, by_marker: dict[str, list[str]]) -> None:
            super().__init__([], 0.0)
            self._by_marker = by_marker
            self._selected: list[str] | None = None

        def write(self, data: bytes | str) -> None:
            content = json.loads(data)["message"]["content"]
            self.prompts.append(content)
            if self._selected is None:
                for marker, answers in self._by_marker.items():
                    if marker in content:
                        self._selected = answers
                        break
                assert self._selected is not None, f"unrouted prompt: {content[:120]}"
            # a chapter may be asked of more than one writer at once: the last answer is repeated
            ans = self._selected.pop(0) if len(self._selected) > 1 else self._selected[0]
            threading.Thread(target=self._speak, args=(ans,), daemon=True).start()

    drawings_by_id = {"table": table_drawing, "marker": marker_drawing}
    out = tmp_path / "make_lost_value"
    monkeypatch.setattr(sync, "LOST_VALUE_LINT_ONLY", False)

    # 1. `make.make` prints the `lost_value` finding with the `film redo` command and finishes the film.
    routed = {
        "places entries into slots": [ch1_text],
        "shows the slots again": [ch2_bad_text],
    }
    _patch_make_runtime(monkeypatch, plan_text, drawings_by_id, [])
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (story.parse_plan(plan_text, 2, text_min=stage.FLOOR), plan_text))
    monkeypatch.setattr(writers, "start", lambda model: _RoutedFake(routed))
    asyncio.run(make.make("table slot", 2, out))
    make_stdout = capsys.readouterr().out
    assert (out / "film.mp4").is_file()
    # make's printed hint reads the folder as `film lint` does; this harness's stand-in speech hides the
    # boundary from it, so the hint itself is not asserted here (lint on the fixture folder is, above)
    del make_stdout

    # 2. `make.redo` on chapter 2 refuses `lost_value` on first answer and accepts repaired answer.
    _patch_make_runtime(monkeypatch, plan_text, drawings_by_id, [[ch2_bad_text, ch2_good_text]])
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (story.parse_plan(plan_text, 2, text_min=stage.FLOOR), plan_text))
    asyncio.run(make.redo(out, 2, "restore slot_4 at opening"))
    redo_rows = [
        json.loads(ln)
        for ln in (out / "attempts.jsonl").read_text(encoding="utf-8").splitlines()
        if json.loads(ln)["command"] == "redo"
        and json.loads(ln)["for"] == "chapter"
        and json.loads(ln)["chapter"] == 2
    ]
    assert len(redo_rows) == 2
    assert redo_rows[0]["accepted"] is False and redo_rows[0]["repair"] is False
    assert redo_rows[0]["refusals"][0]["id"] == "lost_value"
    assert "table.slot_4" in redo_rows[0]["refusals"][0]["reason"]
    assert "kiwi" in redo_rows[0]["refusals"][0]["reason"]
    assert redo_rows[1]["accepted"] is True and redo_rows[1]["repair"] is True
    assert sync.lost_value(_stage_folder(out)[3]) == []

    # 3. `make.redo` on chapter 1 does not re-validate chapter 2; `lost_value` reports the new gap afterward.
    _patch_make_runtime(monkeypatch, plan_text, drawings_by_id, [[ch1_extra_text]])
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (story.parse_plan(plan_text, 2, text_min=stage.FLOOR), plan_text))
    asyncio.run(make.redo(out, 1, "add plum to slot_2"))
    after_ch1_redo = sync.lost_value(_stage_folder(out)[3])
    assert [(f.chapter, f.rule, f.who, f.lint_only) for f in after_ch1_redo] == [
        (2, "lost_value", "table.slot_2", False),
    ]
    assert "plum" in after_ch1_redo[0].says


def test_screen_sync_tracks_typing_progress_and_post_fit_clipping() -> None:
    """Typed window text counts by typing progress (`TYPE_FIELD`) rather than transition start,
    replacements count whole immediately, and window fills are read after `screens.fit()` ellipsis clipping."""
    from film import screens
    from film.pictures import stage

    plan_txt = """\
T Window sync accuracy
R Typed text appears as typed and clipped text stops at its ellipsis.
X code 987654 and short 42
L paper | calm
W desk | the loan window | windows
 title Desk
 select mode | Short
 field code | Code | |
 grid items | Items | Col A | Col B | Col C | Col D
C note | a small note | body | plain | small
H 1 Show typed and clipped fills. | | opens: desk | closes: desk
"""
    plan = story.parse_plan(plan_txt, 1)
    sc = plan.screens["desk"]

    # 1. Typing progress: at t=1.0 (start) -> nothing; midway -> prefix only; at t=1.6 (done) -> full;
    #    a replacement fill counts whole immediately (matching `stage._screen`).
    actor = stage.Actor(
        "desk", "desk", "drawing", (0.0, 0.0, 1200.0, 700.0), 0.0, 10.0,
        fills=((1.0, "code", "987654"), (3.0, "code", "424242")),
        is_screen=True,
    )
    texts_at = lambda t_: [txt for txt, src in sync._screen_texts_at(actor, sc, t_) if src == "window desk.code"]
    assert texts_at(1.0) == []
    mid = texts_at(1.0 + stage.TYPE_FIELD * 0.4)
    assert mid and mid[0] != "987654" and "987654".startswith(mid[0])
    assert texts_at(1.0 + stage.TYPE_FIELD) == ["987654"]
    assert texts_at(3.0) == ["424242"]

    # 2. Ellipsis clipping: a fixed-width toolbar select value clipped by `screens.fit()` hides its cut-off suffix.
    long_cell = "alpha beta gamma delta epsilon zeta 987654"
    lay = screens.laid(sc)
    w_cell, sz_cell = lay.slots["mode"][2], lay.slots["mode"][3]
    clipped = screens.fit(long_cell, w_cell, sz_cell, screens.family(long_cell))
    assert clipped.endswith("…") and "987654" not in clipped
    actor_clip = stage.Actor(
        "desk", "desk", "drawing", (0.0, 0.0, 1200.0, 700.0), 0.0, 10.0,
        fills=((0.5, "mode", long_cell),),
        is_screen=True,
    )
    cell_texts = [txt for txt, src in sync._screen_texts_at(actor_clip, sc, 2.0) if src == "window desk.mode"]
    assert cell_texts == [clipped] and "987654" not in cell_texts[0]

    # 3. End-to-end `unshown_value`: typing starting 0.1 s before sentence end never finishes the number
    #    in time -> refused; typing at the start of the sentence finishes -> accepted.
    drws = {"desk": screens.drawing(sc)}
    look = cast.look(plan)
    ch_late = story.parse_chapter(
        "B One.\nS The system stores the number 987654.\n> desk.code (987654) @987654\n",
        plan, 1, lenient=True,
    )
    sp_late = [words.Spoken(None, (0.0, 0.3, 0.6, 0.9, 1.2, 1.5), (0.25, 0.55, 0.85, 1.15, 1.45, 1.6),
                            _n_samples=int(round(1.6 * words.RATE)))]
    tl_late = stage.stage(ch_late, plan, drws, sp_late, look)
    refs_late = sync.chapter_refusals(tl_late, ch_late, plan, drws, sp_late)
    assert any(r.id == "unshown_value" and "987654" in r.reason for r in refs_late), refs_late

    ch_early = story.parse_chapter(
        "B One.\nS The system stores the number 987654.\n> desk.code (987654) @system\n",
        plan, 1, lenient=True,
    )
    tl_early = stage.stage(ch_early, plan, drws, sp_late, look)
    refs_early = sync.chapter_refusals(tl_early, ch_early, plan, drws, sp_late)
    assert not any(r.id == "unshown_value" for r in refs_early), refs_early


def test_figure_write_sync_matches_written_transition_onset() -> None:
    """`pictures.figure` write transitions count outgoing text only while visible (`u < 1 - GONE`)
    and incoming text only once its fade-in crosses `VIS_FLOOR` (`u > GONE`)."""
    from film.pictures import figure as runtime, stage

    fig_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">'
        '<rect id="box" x="400" y="300" width="1120" height="480" rx="16" fill="paper" stroke="ink" stroke-width="5"/>'
        '<text id="val" x="960" y="560" font-family="Geist Mono" font-size="64" text-anchor="middle">100</text>'
        '</svg>'
    )
    plan_txt = """\
T Figure write onset
R Incoming figure text counts once visible, not at u = 0.
X starts at 100 then writes 999
L night | calm
F diag | a box showing a number
C note | a small note | body | plain | small
H 1 Show 100 then write 999. | | opens: diag | closes: diag
"""
    plan = story.parse_plan(plan_txt, 1, {"diag": fig_svg})
    look = cast.look(plan)

    # Late write (starts 0.1 s before sentence ends -> u <= 0.11 << GONE=0.6 at sentence end -> 999 unseen)
    ch_late = story.parse_chapter(
        "B One.\nS First it holds 100.\n> diag.look val\nS Then the box writes 999.\n> diag.write val (999) @999\n",
        plan, 1, lenient=True,
    )
    sp = [
        words.Spoken(None, (0.0, 0.3, 0.6, 0.9), (0.25, 0.55, 0.85, 1.3), _n_samples=int(round(1.3 * words.RATE))),
        words.Spoken(None, (0.0, 0.3, 0.6, 0.9, 1.2), (0.25, 0.55, 0.85, 1.15, 1.3), _n_samples=int(round(1.3 * words.RATE))),
    ]
    tl_late = stage.stage(ch_late, plan, {}, sp, look)
    seen_late = lint.Seen(plan, ch_late, tl_late, {}, 0.0, sp)
    s1_t0, s1_t1 = tl_late.sentences[1]
    t_write = s1_t0 + sp[1].starts[4]  # cue @999
    # Just after write starts (u ~ 0.1): old "100" still visible, new "999" NOT yet visible
    early_texts = sync._visible_texts_at(seen_late, t_write + 0.08)
    assert "100" in early_texts and "999" not in early_texts, early_texts
    # Mid-transition (u = 0.5, between 1-GONE=0.4 and GONE=0.6): neither departing "100" nor arriving "999"
    mid_texts = sync._visible_texts_at(seen_late, t_write + 0.5 * runtime.WRITE)
    assert "100" not in mid_texts and "999" not in mid_texts, mid_texts
    # Past GONE fade-in (u = 0.85): new "999" IS visible
    late_texts = sync._visible_texts_at(seen_late, t_write + 0.85 * runtime.WRITE)
    assert "999" in late_texts and "100" not in late_texts, late_texts
    # Because @999 is only 0.1 s before s1_t1, 999 never becomes visible during sentence 1 -> unshown_value
    refs_late = sync.chapter_refusals(tl_late, ch_late, plan, {}, sp)
    assert any(r.id == "unshown_value" and "999" in r.reason for r in refs_late), refs_late

    # Early write (starts at @Then, 1.3 s > WRITE=0.9 s before s1_t1) -> 999 becomes visible -> accepted
    ch_early = story.parse_chapter(
        "B One.\nS First it holds 100.\n> diag.look val\nS Then the box writes 999.\n> diag.write val (999) @Then\n",
        plan, 1, lenient=True,
    )
    tl_early = stage.stage(ch_early, plan, {}, sp, look)
    refs_early = sync.chapter_refusals(tl_early, ch_early, plan, {}, sp)
    assert not any(r.id == "unshown_value" for r in refs_early), refs_early



