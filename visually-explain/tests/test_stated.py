"""Tests for the narrowed stated-step checks (`film/sync.py`), `STATED_REFUSALS`, and `script/measure-stated`.

Covers:
1. Registration & refusal contract: all 9 `STATED_IDS` (`bare_sentence`, `exit_only`,
   `unchanged_picture`, `held_picture`, `unshown_arithmetic`, `absent_member`,
   `step_without_motion`, `loose_step_word`, `unlit_numbered_part`) are in `SYNC_IDS`;
   ids in `STATED_REFUSALS` (`frozenset()`, empty) are in `story.REFUSAL_IDS`, excluded from
   `LINT_ONLY_SYNC_IDS`, enforced by `sync.chapter_refusals` with an example direction, and
   reported without `(lint only)`; all 9 stated ids currently stay lint-only.
2. Narrowed hit, non-hit, split, and P5 section 5 false-hit unit tests for all 9 checks:
   - `bare_sentence` (lint only)
   - `exit_only` (single-clause negated-action excuse over another visible member)
   - `unchanged_picture` + `held_picture` split (authored non-hold no-op vs hold/opening,
     including `chapter_texts` recovery of `story._still`-dropped silent repeats)
   - `unshown_arithmetic` (binary `minus`/`plus` only, ratio `<N> times in|out of <M>` excuse,
     P5 §5.1 false-hit non-hits, lint-only)
   - `absent_member` (Pass C bare-noun visible-text match, ch1 s1 excuse, indefinite `a`/`an`
     excuse, P5 §5.3 false-hit non-hits, lint-only)
   - `step_without_motion` + `loose_step_word` split (explicit one-at-a-time phrases vs loose
     sequence/each words)
   - `unlit_numbered_part` (nested child targeting and pose unique accent/lift non-hits from P5 §5.7, lint-only)
3. Existing clean fixtures (`tests/fixtures/*` and `incremental/fixtures/*`) trigger zero
   `STATED_REFUSALS` refusals and match their recorded lint findings for `unshown_arithmetic`,
   `absent_member`, and `unlit_numbered_part` (plus the pinned `test_figure.HASH` stand-in).
4. Cut-down fixtures for real `taste-in/films-5` and `films-6` examples.
5. `script/measure-stated` 7-column TSV (`kind` column), `--header`, `--summary`, and
   never stopping on unstageable folders (one line to stderr and continue).
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import shutil
import sys
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

from film import cast, lint, make, story, sync, words
from film.direction import (
    Direction,
    Exit,
    Hold,
    InstanceName,
    Light,
    MemberId,
    Move,
    PartName,
    Pose,
    PoseName,
    Target,
)
from film.pictures import stage
from test_polish import voice  # noqa: F401  (synthetic voice fixture for CLI tests)

FIXTURES = Path(__file__).parent / "fixtures"
INC_FIXTURES = Path(__file__).resolve().parent.parent / "incremental" / "fixtures"

CLEAN_FIXTURES: tuple[Path, ...] = (
    FIXTURES / "chain",
    FIXTURES / "closure",
    FIXTURES / "fridge",
    FIXTURES / "hash",
    FIXTURES / "loan",
    FIXTURES / "mrna",
    FIXTURES / "raft",
    FIXTURES / "tcp",
    INC_FIXTURES / "figure",
    INC_FIXTURES / "five-chapter",
    INC_FIXTURES / "five-chapter-screen",
)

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

KEY_DRAWING = """\
part card pivot 100 100
 rect 16 40 168 120 r8 f=accent2
 part label pivot 100 100
  rect 24 56 152 88 r4 f=paper
  label 28 60 144 80
 end
end
pose plain
pose lit | card f=accent | label y=-8
"""

LIST_DRAWING = """\
part board pivot 100 100
 rect 12 20 176 160 r6 f=accent2
 part entry_1 pivot 100 66
  rect 24 40 152 52 r4 f=paper
 end
 part entry_2 pivot 100 132
  rect 24 106 152 52 r4 f=paper
 end
end
pose waiting
pose scanning | board f=accent | entry_1 y=-6
"""

HASH_FN_DRAWING = """\
part machine pivot 100 100
 rect 16 24 168 152 r8 f=accent2
 part input pivot 58 100
  rect 24 64 68 72 r4 f=paper
 end
 part result pivot 142 100
  rect 108 64 68 72 r4 f=paper
 end
end
pose idle
pose computing | machine f=muted | input y=-10
pose answered | machine f=accent | result y=-10
"""

TABLE_DRAWING = """\
part row pivot 160 80
 rect 10 20 300 120 r6 f=accent2
 part slot_0 pivot 66 80
  rect 24 36 84 88 r4 f=paper
 end
 part slot_4 pivot 160 80
  rect 118 36 84 88 r4 f=paper
 end
 part slot_6 pivot 254 80
  rect 212 36 84 88 r4 f=paper
 end
end
pose empty
pose filled | row f=muted
pose slot_lit | row f=accent | slot_4 y=-10
"""

BUCKET_TABLE_DRAWING = """\
part row pivot 160 80
 rect 10 20 300 120 r6 f=accent2
 part bucket_0 pivot 90 80
  rect 24 36 124 88 r4 f=paper
  part entry_cat pivot 90 80
   rect 36 52 100 56 r4 f=accent2
  end
 end
 part bucket_2 pivot 230 80
  rect 172 36 124 88 r4 f=paper
 end
end
pose empty
pose chained | bucket_2 y=-8 s=1.1 | bucket_0 o=0.35
pose all_lifted | bucket_0 y=-10 | bucket_2 y=-10
"""

PLANE_DRAWING = """\
part grid pivot 160 80
 rect 14 14 292 132 r6 f=accent2
 part x_axis pivot 160 126
  line 28 126 292 126 s=ink
 end
 part y_axis pivot 36 80
  line 36 26 36 134 s=ink
 end
 part query_point pivot 120 60
  circle 120 60 8 f=accent
 end
 part tube_point pivot 180 54
  circle 180 54 8 f=accent
 end
 part recipe_point pivot 250 100
  circle 250 100 8 f=muted
 end
end
pose empty
pose plotted | grid f=accent | query_point y=-8 | tube_point y=-8
"""

SCORES_DRAWING = """\
part panel pivot 100 100
 rect 16 12 168 176 r6 f=accent2
 label 28 18 144 26
 part tube_score pivot 100 78
  rect 28 52 144 50 r4 f=paper
 end
 part recipe_score pivot 100 144
  rect 28 118 144 50 r4 f=paper
 end
end
pose hidden
pose shown | panel f=muted
pose ranked | panel f=accent | tube_score y=-6
"""

DOC_CARD_DRAWING = """\
part card pivot 100 100
 rect 16 40 168 120 r8 f=accent2
 part words pivot 100 100
  rect 24 56 152 88 r4 f=paper
  label 28 60 144 80
 end
end
pose plain
pose embedded | card f=accent | words y=-8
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


def _stage_film(
    plan: story.Plan,
    chapters: list[story.Chapter],
    drawings: dict[str, cast.Drawing],
) -> list[lint.Seen]:
    seens: list[lint.Seen] = []
    start = 0.0
    for ch in chapters:
        sp = [_speak(s) for s in ch.sentences]
        tl = stage.stage(ch, plan, drawings, sp, LOOK, allow_shortfall=True)
        seens.append(lint.Seen(plan, ch, tl, drawings, start, sp))
        start += tl.seconds
    return seens


def _lint_cli(argv: list[object], capsys: pytest.CaptureFixture[str]) -> tuple[object, str, str]:
    with pytest.raises(SystemExit) as e:
        make.main(["lint", *map(str, argv)])
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


def _load_measure_stated() -> ModuleType:
    script = Path(__file__).resolve().parent.parent / "script" / "measure-stated"
    loader = importlib.machinery.SourceFileLoader("measure_stated", str(script))
    spec = importlib.util.spec_from_loader("measure_stated", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["measure_stated"] = mod
    loader.exec_module(mod)
    return mod


def _hash_plan_and_drawings() -> tuple[story.Plan, dict[str, cast.Drawing]]:
    plan = story.Plan(
        "How a hash table finds a key",
        "A hash table turns a key into a slot index.",
        "kiwi = 52, 52 mod 8 = 4, slot 4; fig = 22, slot 6.",
        "paper",
        {
            "key": story.Member("key", 'a plain box holding "kiwi"', ("label",), ("plain", "lit"), "small"),
            "list": story.Member(
                "list",
                "the slow way, a row of plain boxes holding pear, fig, plum, kiwi",
                ("entry_1", "entry_2"),
                ("waiting", "scanning"),
                "medium",
            ),
            "hash_fn": story.Member(
                "hash_fn",
                "the hash function, a plain labelled box",
                ("input", "result"),
                ("idle", "computing", "answered"),
                "medium",
            ),
            "table": story.Member(
                "table",
                "the hash table, a row of eight plain boxes",
                ("slot_0", "slot_4", "slot_6"),
                ("empty", "filled", "slot_lit"),
                "wide",
            ),
        },
        {},
        (story.Head(1, "Hash lookup.", (), "key", "table"),),
    )
    drawings = {
        "key": cast.parse_drawing(KEY_DRAWING, plan.cast["key"]),
        "list": cast.parse_drawing(LIST_DRAWING, plan.cast["list"]),
        "hash_fn": cast.parse_drawing(HASH_FN_DRAWING, plan.cast["hash_fn"]),
        "table": cast.parse_drawing(TABLE_DRAWING, plan.cast["table"]),
    }
    return plan, drawings


def _vector_plan_and_drawings() -> tuple[story.Plan, dict[str, cast.Drawing]]:
    plan = story.Plan(
        "Search by meaning",
        "An embedding model turns each text into a vector and compares angles.",
        'query "fix flat tyre" = (0.6, 0.8), tube "patch a bike tube" = (0.8, 0.6), recipe "flat white recipe" = (-0.6, 0.8).',
        "paper",
        {
            "query": story.Member(
                "query",
                'the search query, a plain labelled box holding "fix flat tyre"',
                ("words",),
                ("plain", "embedded"),
                "medium",
            ),
            "doc_tube": story.Member(
                "doc_tube",
                'a document, a plain labelled box holding "patch a bike tube"',
                ("words",),
                ("plain", "embedded"),
                "medium",
            ),
            "doc_recipe": story.Member(
                "doc_recipe",
                'a document, a plain labelled box holding "flat white recipe"',
                ("words",),
                ("plain", "embedded"),
                "medium",
            ),
            "plane": story.Member(
                "plane",
                "a 2-dimension plane drawn as two axes",
                ("x_axis", "y_axis", "query_point", "tube_point", "recipe_point"),
                ("empty", "plotted"),
                "wide",
            ),
            "scores": story.Member(
                "scores",
                'a row of two plain boxes titled "similarity"',
                ("tube_score", "recipe_score"),
                ("hidden", "shown", "ranked"),
                "medium",
            ),
        },
        {},
        (story.Head(1, "Dot product.", (), "plane", "scores"),),
    )
    drawings = {
        "query": cast.parse_drawing(DOC_CARD_DRAWING, plan.cast["query"]),
        "doc_tube": cast.parse_drawing(DOC_CARD_DRAWING, plan.cast["doc_tube"]),
        "doc_recipe": cast.parse_drawing(DOC_CARD_DRAWING, plan.cast["doc_recipe"]),
        "plane": cast.parse_drawing(PLANE_DRAWING, plan.cast["plane"]),
        "scores": cast.parse_drawing(SCORES_DRAWING, plan.cast["scores"]),
    }
    return plan, drawings


# 1. Registration & refusal contract -------------------------------------------------------------

def test_stated_ids_registration_and_refusal_contract() -> None:
    expected: set[str] = {
        "bare_sentence",
        "exit_only",
        "unchanged_picture",
        "held_picture",
        "unshown_arithmetic",
        "absent_member",
        "step_without_motion",
        "loose_step_word",
        "unlit_numbered_part",
    }
    assert set(sync.STATED_IDS) == expected
    assert sync.STATED_REFUSALS == frozenset()
    for rid in sync.STATED_IDS:
        assert rid in sync.SYNC_IDS
        if rid in sync.STATED_REFUSALS:
            assert rid in story.REFUSAL_IDS
            assert story.REFUSAL_IDS[rid].endswith(".")
            assert rid not in sync.LINT_ONLY_SYNC_IDS
        else:
            assert rid in sync.LINT_ONLY_SYNC_IDS
            assert sync.LINT_ONLY_SYNC_IDS[rid].endswith(".")
            assert rid not in story.REFUSAL_IDS

    plan, drawings = _hash_plan_and_drawings()
    ch = story.Chapter(
        1,
        ("Trigger all nine stated checks.",),
        (
            _sent("We start with the key.", 0, Pose(_inst("key"), PoseName("lit"))),
            _sent("The slow way checks entries one at a time.", 0, Pose(_inst("key"), PoseName("plain"))),
            _sent("This lookup scans every single entry across the whole list.", 0, Hold()),
            _sent("Then the function keeps checking each entry right here.", 0, Pose(_inst("hash_fn"), PoseName("computing"))),
            _sent("Divide 52 by eight and take the remainder: four.", 0, Light(_inst("hash_fn"), PartName("result"), value="4")),
            _sent("We go straight to slot six now.", 0, Pose(_inst("table"), PoseName("slot_lit"))),
            _sent("This next pose repeats the exact same pose on screen.", 0, Pose(_inst("table"), PoseName("slot_lit"))),
            _sent("Real tables hold millions of keys.", 0, Exit(_inst("key"))),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.check_film(seens, rules=frozenset(sync.STATED_IDS))
    assert {f.rule for f in found} == expected
    for f in found:
        if f.rule in sync.STATED_REFUSALS:
            assert not f.lint_only
            assert "(lint only)" not in f.says
            assert "> " in f.fix
        else:
            assert f.lint_only
            assert "(lint only)" in f.says

    refusals = sync.chapter_refusals(seens[0].tl, ch, plan, drawings, seens[0].spoken)
    stated_refusals = [r for r in refusals if r.id in expected]
    assert {r.id for r in stated_refusals} == sync.STATED_REFUSALS
    assert all("> " in r.reason for r in stated_refusals)


# 2. Individual narrowed checks (hit, non-hit, split, and P5 false hits) -------------------------

def test_bare_sentence_hit_and_non_hit() -> None:
    plan, drawings = _hash_plan_and_drawings()
    ch = story.Chapter(
        1,
        ("Bare sentence checks.",),
        (
            # s1: non-hit — first-time entrance in poses[0] (`plain`).
            _sent("The key enters here.", 0, Pose(_inst("key"), PoseName("plain"))),
            # s2: non-hit — real pose change to `lit`.
            _sent("The key lights up.", 0, Pose(_inst("key"), PoseName("lit"))),
            # s3: HIT — bare revert to resting pose `plain` while stating a doing verb.
            _sent("The engine scans entries carefully.", 0, Pose(_inst("key"), PoseName("plain"))),
            # s4/s5: non-hit — resting revert excused when sentence says it rests.
            _sent("The key rests here.", 0, Pose(_inst("key"), PoseName("lit"))),
            _sent("The key rests now.", 0, Pose(_inst("key"), PoseName("plain"))),
            # s6: HIT — Hold while stating a doing verb.
            _sent("Hashing computes the bucket index.", 0, Hold()),
            # s7/s8: HIT on s8 — repeats previous sentence's Pose with no value while stating a number.
            _sent(
                "The machine answers with four.",
                0,
                Pose(_inst("hash_fn"), PoseName("answered")),
                Light(_inst("hash_fn"), PartName("result"), value="4"),
            ),
            _sent("That's four.", 0, Pose(_inst("hash_fn"), PoseName("answered"))),
            # s9: non-hit — Hold on pure framing sentence with no number, quote, or doing verb.
            _sent("That is why.", 0, Hold()),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.bare_sentence(seens)
    assert [f.sentence for f in found] == [3, 6, 8]
    assert all(f.lint_only and "(lint only)" in f.says for f in found)


def test_exit_only_hit_and_non_hit() -> None:
    plan, drawings = _hash_plan_and_drawings()
    ch = story.Chapter(
        1,
        ("Exit-only checks.", "Multi-clause negated exit.", "Blank-screen negated exit."),
        (
            _sent("The key appears.", 0, Pose(_inst("key"), PoseName("lit"))),
            # s2: HIT — exit-only while stating a positive claim unrelated to departing.
            _sent("Real tables hold millions of keys.", 0, Exit(_inst("key"))),
            _sent("The hash machine appears.", 0, Pose(_inst("hash_fn"), PoseName("computing"))),
            # s4: non-hit — narration explicitly describes leaving/clearing.
            _sent("Now the hash machine leaves the stage.", 0, Exit(_inst("hash_fn"))),
            _sent("The list appears.", 0, Pose(_inst("list"), PoseName("scanning"))),
            # s6: non-hit — exit paired with a substantive direction.
            _sent("We switch from the list to the table.", 0, Exit(_inst("list")), Pose(_inst("table"), PoseName("filled"))),
            # s7-s8: non-hit (P5 §5.4 false hit from `sync/films/hash-table` ch1 s13) —
            # single-clause negated-action sentence while `table` remains visibly on screen.
            _sent("The hash machine computes the slot.", 0, Pose(_inst("hash_fn"), PoseName("answered"))),
            _sent("The lookup doesn't scan the row.", 0, Exit(_inst("hash_fn"))),
            # s9-s10 (beat 1): HIT — multi-clause negated sentence is NOT excused even with `table` visible.
            _sent("Both key and table stand on stage.", 1, Pose(_inst("key"), PoseName("lit")), Pose(_inst("table"), PoseName("filled"))),
            _sent("The lookup doesn't scan the row, so it jumps straight to the answer.", 1, Exit(_inst("key"))),
            # s11-s12 (beat 2): HIT — single-clause negated sentence exiting to a blank screen is NOT excused.
            _sent("Only the key stands on stage.", 2, Pose(_inst("key"), PoseName("lit"))),
            _sent("The lookup doesn't scan the row.", 2, Exit(_inst("key"))),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.exit_only(seens)
    assert [(f.sentence, f.who) for f in found] == [(2, "key"), (10, "key"), (12, "key")]
    assert all(f.lint_only and "(lint only)" in f.says for f in found)


def test_unchanged_picture_and_held_picture_split() -> None:
    plan, drawings = _hash_plan_and_drawings()
    ch = story.Chapter(
        1,
        ("Unchanged vs held picture checks.",),
        (
            # s1: non-hit — actor enters and poses `plain -> lit`.
            _sent("The key arrives cleanly on the stage right now.", 0, Pose(_inst("key"), PoseName("lit"))),
            # s2: HIT `held_picture` only — 9 spoken words with `Hold()`.
            _sent("Nothing at all changes on this frame right now.", 0, Hold()),
            # s3: HIT `unchanged_picture` only — authored non-hold repeat after s1 with zero frame change.
            _sent("The key repeats the exact same pose on screen now.", 0, Pose(_inst("key"), PoseName("lit"))),
            # s4: non-hit — 6+ spoken words with a real visual change.
            _sent("Now the hash table enters and fills every slot.", 0, Pose(_inst("table"), PoseName("filled"))),
            # s5: non-hit — short sentence (< 6 words) with `Hold()`.
            _sent("Look closely here.", 0, Hold()),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    assert [f.sentence for f in sync.unchanged_picture(seens)] == [3]
    assert [f.sentence for f in sync.held_picture(seens)] == [2]
    assert all(f.lint_only and "(lint only)" in f.says for f in sync.held_picture(seens))

    # Sentence-1 hold lands in `held_picture`, never in `unchanged_picture`.
    open_ch = story.Chapter(
        1,
        ("Opening hold.",),
        (
            _sent("An opening sentence holds an empty stage right here.", 0, Hold()),
            _sent("The key arrives.", 0, Pose(_inst("key"), PoseName("lit"))),
        ),
    )
    open_seens = _stage_film(plan, [open_ch], drawings)
    assert sync.unchanged_picture(open_seens) == []
    assert [f.sentence for f in sync.held_picture(open_seens)] == [1]

    # When `story._still` drops an authored repeat pose into `(Hold(),)`, passing `chapter_texts`
    # classifies it under `unchanged_picture` rather than `held_picture`.
    raw_ch = (
        "B Key check.\n"
        "S The key lights up brightly on the stage.\n"
        "> key.lit @key\n"
        "S The key repeats that exact same pose again.\n"
        "> key.lit @key\n"
    )
    parsed_ch = story.parse_chapter(raw_ch, plan, 1, idle=False, on_disk=True, lenient=True)
    assert parsed_ch.sentences[1].changes == (Hold(),)
    still_seens = _stage_film(plan, [parsed_ch], drawings)
    assert [f.sentence for f in sync.unchanged_picture(still_seens, chapter_texts={1: raw_ch})] == [2]
    assert sync.held_picture(still_seens, chapter_texts={1: raw_ch}) == []
    assert sync.unchanged_picture(still_seens) == []
    assert [f.sentence for f in sync.held_picture(still_seens)] == [2]


def test_unshown_arithmetic_hit_non_hit_and_p5_false_hits() -> None:
    plan, drawings = _vector_plan_and_drawings()
    ch = story.Chapter(
        1,
        ("Arithmetic checks.",),
        (
            # s1: HIT (branch a — missing operands `50` and `eight`).
            _sent("50 divided by eight leaves two.", 0, Light(_inst("scores"), PartName("tube_score"), value="2")),
            # s2: HIT (branch b — bare coordinates, explicit binary op, no operator or computed result).
            _sent(
                "Multiply 0.6 by 0.8, then 0.8 by 0.6, and add.",
                0,
                Light(_inst("plane"), PartName("query_point"), value="(0.6, 0.8)"),
                Light(_inst("plane"), PartName("tube_point"), value="(0.8, 0.6)"),
            ),
            # s3: HIT (binary `minus` preceded by operand `0.9`, off-screen from s2's `(0.6, 0.8)`).
            _sent("0.9 minus 0.4 leaves 0.5.", 0, Light(_inst("scores"), PartName("tube_score"), value="0.5")),
            # s4: HIT (binary `plus` preceded by number word `Five`).
            _sent("Five plus two gives seven.", 0, Light(_inst("scores"), PartName("tube_score"), value="7")),
            # s5: non-hit (P5 §5.1 false hit, `taste-in/films-3/vector-search` ch1 s9 — unary `minus` after `at`).
            _sent(
                "The coffee text lands at minus 0.8, 0.6, far off to the left.",
                0,
                Light(_inst("plane"), PartName("recipe_point"), value="(-0.8, 0.6)"),
            ),
            # s6: non-hit (P5 §5.1 false hit, `tests/fixtures/sync/part4` ch1 s11 — unary `minus` after comma).
            _sent(
                "Flat white lands at 0.6, minus 0.8, pointing down and away.",
                0,
                Light(_inst("plane"), PartName("recipe_point"), value="(0.6, -0.8)"),
            ),
            # s7: non-hit (P5 §5.1 false hit, `incremental/fixtures/five-chapter` ch4 s59 — `<N> times in <M>`).
            _sent(
                "A judge right two times in three would do that with a chance of 0.8 percent.",
                0,
                Light(_inst("scores"), PartName("tube_score"), value="0.8 %"),
            ),
            # s8: non-hit (`<N> times out of <M>` ratio idiom).
            _sent(
                "The probe hits three times out of five at 0.6.",
                0,
                Light(_inst("scores"), PartName("tube_score"), value="0.6"),
            ),
            # s9: non-hit — operator shown on screen alongside operands.
            _sent(
                "Multiply 0.6 by 0.8, then 0.8 by 0.6, and add.",
                0,
                Light(_inst("scores"), PartName("tube_score"), value="0.6 × 0.8 + 0.8 × 0.6"),
            ),
            # s10: non-hit — operands plus computed result shown on screen.
            _sent(
                "Multiply 0.6 by 0.8 to get the first term.",
                0,
                Light(_inst("plane"), PartName("query_point"), value="(0.6, 0.8)"),
                Light(_inst("scores"), PartName("tube_score"), value="0.48"),
            ),
            # s11: non-hit — ordinary count, no arithmetic.
            _sent("Two vectors sit side by side on the plane.", 0, Pose(_inst("plane"), PoseName("plotted"))),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.unshown_arithmetic(seens)
    assert [f.sentence for f in found] == [1, 2, 3, 4]
    assert all(f.lint_only and "(lint only)" in f.says and "> " in f.fix for f in found)

    # Lint-only (not in `STATED_REFUSALS`): `chapter_refusals` never refuses `unshown_arithmetic`.
    assert "unshown_arithmetic" not in sync.STATED_REFUSALS
    refs = sync.chapter_refusals(seens[0].tl, ch, plan, drawings, seens[0].spoken)
    assert [r for r in refs if r.id == "unshown_arithmetic"] == []


def test_absent_member_hit_non_hit_p5_false_hits_and_refusal() -> None:
    plan, drawings = _vector_plan_and_drawings()
    ch = story.Chapter(
        1,
        ("Absent member checks.",),
        (
            # s1: non-hit (P5 §5.3 excuse — ch1 s1 foreshadowing before a member has entered).
            _sent("A query starts here, and the plane will plot it next.", 0, Pose(_inst("query"), PoseName("plain"))),
            # s2: HIT — short standing-name tokens `tube` (`doc_tube`) and `recipe` (`doc_recipe`) off screen.
            _sent("The tube document beats the recipe.", 0, Pose(_inst("scores"), PoseName("ranked"))),
            # s3: HIT — definite cast-id `the plane` off screen.
            _sent("The plane shows every vector clearly.", 0, Light(_inst("scores"), PartName("tube_score"), value="0.96")),
            # s4: non-hit — `doc_tube` is visibly on screen.
            _sent("The tube document is right here.", 0, Pose(_inst("doc_tube"), PoseName("embedded"))),
            # s5: non-hit — absence clause excuses `doc_recipe`.
            _sent("Without the recipe on screen, only the winner remains.", 0, Light(_inst("doc_tube"), PartName("words"))),
            # s6: non-hit for `absent_member` — full standing name is already handled by `named_offscreen`.
            _sent("Flat white recipe stays behind.", 0, Light(_inst("scores"), PartName("recipe_score"), value="0.28")),
            # s7: exit `query` and `doc_tube` so neither actor is on screen in s8.
            _sent("The cards leave the stage.", 0, Exit(_inst("query")), Exit(_inst("doc_tube"))),
            # s8: non-hit (P5 §5.3 false hit cut from `taste-in/films-4/5/6/vector-search` ch1 s12) —
            # bare noun `query` (without `the`) and `tube` appear visibly in `plane`'s labels.
            _sent(
                "The point for the query sits at the top, near the tube.",
                0,
                Light(_inst("plane"), PartName("query_point"), value="query"),
                Light(_inst("plane"), PartName("tube_point"), value="tube"),
            ),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.absent_member(seens)
    got = {(f.sentence, f.who) for f in found}
    assert got == {(2, "doc_tube"), (2, "doc_recipe"), (3, "plane")}
    assert all(f.lint_only and "(lint only)" in f.says and "> " in f.fix for f in found)

    # Lint-only (not in `STATED_REFUSALS`): `chapter_refusals` never refuses `absent_member`.
    assert "absent_member" not in sync.STATED_REFUSALS
    refs = sync.chapter_refusals(seens[0].tl, ch, plan, drawings, seens[0].spoken)
    assert [r for r in refs if r.id == "absent_member"] == []


def test_step_without_motion_and_loose_step_word_split() -> None:
    plan, drawings = _hash_plan_and_drawings()
    ch = story.Chapter(
        1,
        ("Step without motion vs loose step word checks.",),
        (
            # s1: HIT `step_without_motion` only — explicit `one at a time` with 1 change.
            _sent("It checks entries one at a time.", 0, Pose(_inst("list"), PoseName("scanning"))),
            # s2: HIT `step_without_motion` only — explicit `one <word> at a time` with 1 change.
            _sent("They arrive one item at a time in order.", 0, Pose(_inst("list"), PoseName("scanning"))),
            # s3: HIT `step_without_motion` only — explicit `same steps` / `for each <x>` with 1 change.
            _sent("It runs the same steps for each key.", 0, Pose(_inst("hash_fn"), PoseName("computing"))),
            # s4: non-hit — explicit phrase with 2 distinct substantive changes.
            _sent(
                "It checks entries one at a time.",
                0,
                Light(_inst("list"), PartName("entry_1"), value="pear"),
                Light(_inst("list"), PartName("entry_2"), value="fig"),
            ),
            # s5: HIT `loose_step_word` only — static `each bucket` (broad remainder, lint only).
            _sent("Each bucket holds a list of entries.", 0, Pose(_inst("table"), PoseName("filled"))),
            # s6: HIT `loose_step_word` only — sequence word `then` in 6+ word sentence with 1 change.
            _sent("Then the function checks the remaining entries.", 0, Pose(_inst("hash_fn"), PoseName("computing"))),
            # s7: non-hit — short sentence (< 6 words) with `then`.
            _sent("Then it stops.", 0, Pose(_inst("hash_fn"), PoseName("idle"))),
            # s8: non-hit — non-sequential idiom `in one step`.
            _sent("A hash table jumps straight there in one step.", 0, Pose(_inst("table"), PoseName("filled"))),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    narrow = sync.step_without_motion(seens)
    loose = sync.loose_step_word(seens)
    assert [f.sentence for f in narrow] == [1, 2, 3]
    assert [f.sentence for f in loose] == [5, 6]
    assert all(f.lint_only and "(lint only)" in f.says for f in narrow)
    assert all(f.lint_only and "(lint only)" in f.says for f in loose)


def test_unlit_numbered_part_hit_and_non_hit() -> None:
    plan, drawings = _hash_plan_and_drawings()
    ch = story.Chapter(
        1,
        ("Numbered slot checks.",),
        (
            # s1: non-hit (P5 §5.7 false hit, `films-5/6/hash-table` ch1 s13) —
            # `table.slot_lit` uniquely lifts `slot_4` (`slot_4 y=-10`).
            _sent("We skip pear and fig and go straight to slot four.", 0, Pose(_inst("table"), PoseName("slot_lit"))),
            # s2: HIT — names `slot 6`, while `table.slot_lit` only lifts `slot_4`.
            _sent("That lands in slot 6 right away.", 0, Pose(_inst("table"), PoseName("slot_lit"))),
            # s3: HIT — names `slot 6`, while `table.filled` does not lift or accent `slot_6`.
            _sent("Look inside slot 6 right now.", 0, Pose(_inst("table"), PoseName("filled"))),
            # s4: non-hit — explicitly lights `table.slot_4`.
            _sent("Kiwi sits inside slot four.", 0, Light(_inst("table"), PartName("slot_4"), value="kiwi")),
            # s5: non-hit — explicitly moves `key` to `table.slot_6`.
            _sent("The key moves to slot 6.", 0, Move(_inst("key"), Target(_inst("table"), PartName("slot_6")))),
            # s6: non-hit — negated mention (`not in slot 6`) and undeclared stem (`step 2`).
            _sent("In step 2 it is not in slot 6.", 0, Pose(_inst("table"), PoseName("filled"))),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    found = sync.unlit_numbered_part(seens)
    assert [(f.sentence, f.who) for f in found] == [(2, "table.slot_6"), (3, "table.slot_6")]
    assert all(f.lint_only and "(lint only)" in f.says and "> " in f.fix for f in found)

    # Lint-only (not in `STATED_REFUSALS`): `chapter_refusals` never refuses `unlit_numbered_part`.
    assert "unlit_numbered_part" not in sync.STATED_REFUSALS
    refs = sync.chapter_refusals(seens[0].tl, ch, plan, drawings, seens[0].spoken)
    assert [r for r in refs if r.id == "unlit_numbered_part"] == []

    # Nested child targeting (`sync/films/hash-table` ch1 s15) and unique vs uniform sibling lift.
    b_plan = story.Plan(
        "Chained buckets",
        "Buckets hold nested entries.",
        "cat -> bucket 0; owl -> bucket 2.",
        "paper",
        {
            "table": story.Member(
                "table",
                "the hash table",
                ("bucket_0", "entry_cat", "bucket_2"),
                ("empty", "chained", "all_lifted"),
                "wide",
            ),
        },
        {},
        (story.Head(1, "Buckets.", (), "table", "table"),),
    )
    b_drawings = {"table": cast.parse_drawing(BUCKET_TABLE_DRAWING, b_plan.cast["table"])}
    b_ch = story.Chapter(
        1,
        ("Nested and pose-lifted buckets.",),
        (
            # s1: non-hit — `entry_cat` is nested inside `bucket_0`.
            _sent(
                "Cat is sitting in bucket zero, and that bucket stays closed.",
                0,
                Light(_inst("table"), PartName("entry_cat"), value="cat"),
            ),
            # s2: non-hit — `chained` uniquely lifts and scales `bucket_2` (`y=-8 s=1.1`).
            _sent("Bucket 2 doesn't hold just one entry.", 0, Pose(_inst("table"), PoseName("chained"))),
            # s3: HIT — `all_lifted` shifts both `bucket_0` and `bucket_2` identically (not unique to `bucket_2`).
            _sent("Check bucket 2 now.", 0, Pose(_inst("table"), PoseName("all_lifted"))),
        ),
    )
    b_seens = _stage_film(b_plan, [b_ch], b_drawings)
    b_found = sync.unlit_numbered_part(b_seens)
    assert [(f.sentence, f.who) for f in b_found] == [(3, "table.bucket_2")]
    assert all(f.lint_only and "(lint only)" in f.says for f in b_found)


# 3. Existing fixtures non-refusal check ---------------------------------------------------------

def test_existing_clean_fixtures_have_no_stated_refusals(
    tmp_path: Path,
    voice: object,
) -> None:
    """Every fixture under `tests/fixtures/*` and `incremental/fixtures/*` triggers zero
    `STATED_REFUSALS` refusals, and matches its recorded lint-only `unshown_arithmetic`,
    `absent_member`, and `unlit_numbered_part` hits (including legacy pre-check faults and
    reported false hits)."""
    lint_rules = frozenset({"unshown_arithmetic", "absent_member", "unlit_numbered_part"})
    expected_lint_hits: dict[tuple[str, int], list[tuple[int, str]]] = {
        ("chain", 1): [
            (11, "unshown_arithmetic"),  # real pre-check fault: missing 12, 5
            (16, "unshown_arithmetic"),  # false hit, reported: "The remainder is two, so it drops into bucket two."
            (23, "unshown_arithmetic"),  # real pre-check fault: missing 5
            (40, "unshown_arithmetic"),  # real pre-check fault: missing 8, 5
            (43, "unshown_arithmetic"),  # false hit, reported: "Its remainder is three, so it sits alone in bucket three."
        ],
        ("hash", 1): [
            (13, "unshown_arithmetic"),  # real pre-check fault: missing 15, 23, 12
            (16, "unshown_arithmetic"),  # real pre-check fault: missing 5
            (21, "unshown_arithmetic"),  # real pre-check fault: missing 26, 5
            (23, "unshown_arithmetic"),  # real pre-check fault: missing 5
        ],
    }
    for src in CLEAN_FIXTURES:
        dst = tmp_path / src.parent.name / src.name
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".cache"))
        seens = lint.seen(dst)
        for s in seens:
            ch_text = (dst / f"ch{s.ch.n}.txt").read_text(encoding="utf-8")
            refs = sync.chapter_refusals(s.tl, s.ch, s.plan, s.drawings, s.spoken, text=ch_text)
            stated_refs = [(r.line, r.id) for r in refs if r.id in sync.STATED_REFUSALS]
            assert stated_refs == [], f"{src.name} ch{s.ch.n} unexpected stated refusals: {stated_refs}"
            sent_lines = sync._sentence_lines(ch_text)
            lint_findings = sync.check_film([s], rules=lint_rules)
            assert all(f.lint_only and "(lint only)" in f.says for f in lint_findings)
            got_lint = [(sent_lines.get(f.sentence - 1, f.sentence), f.rule) for f in lint_findings]
            want = expected_lint_hits.get((src.name, s.ch.n), [])
            assert got_lint == want, f"{src.name} ch{s.ch.n} lint hits differed: {got_lint} != {want}"

    # Legacy sync fixture (`tests/fixtures/sync/hash-table-lost-value` ch1): zero stated refusals,
    # real lint-only absent_member hit on `list` (line 4).
    lost_src = FIXTURES / "sync" / "hash-table-lost-value"
    lost_dst = tmp_path / "sync" / "hash-table-lost-value"
    shutil.copytree(lost_src, lost_dst, ignore=shutil.ignore_patterns(".cache"))
    lost_seen_ch1 = lint.seen(lost_dst)[0]
    lost_ch1_text = (lost_dst / "ch1.txt").read_text(encoding="utf-8")
    lost_refs = [
        (r.line, r.id)
        for r in sync.chapter_refusals(
            lost_seen_ch1.tl, lost_seen_ch1.ch, lost_seen_ch1.plan, lost_seen_ch1.drawings,
            lost_seen_ch1.spoken, text=lost_ch1_text,
        )
        if r.id in sync.STATED_REFUSALS
    ]
    assert lost_refs == []
    lost_lines = sync._sentence_lines(lost_ch1_text)
    lost_lint = sync.check_film([lost_seen_ch1], rules=lint_rules)
    assert all(f.lint_only and "(lint only)" in f.says for f in lost_lint)
    assert [(lost_lines.get(f.sentence - 1, f.sentence), f.rule) for f in lost_lint] == [(4, "absent_member")]


def test_figure_hash_stand_in_unlit_numbered_part_is_lint_only() -> None:
    """Stand-in `test_figure.HASH` (pinned digests in `test_stage.py` and `test_ways.py`) hits
    `unlit_numbered_part` on beat 4's stage recap (`slot zero` over `> card.in_hand (slot 0) @zero`):
    false hit because `"slot 0"` is on screen on the card and targeting `hashing.slot0` is illegal
    in a stage beat (`mixed_beat`), so `unlit_numbered_part` stays lint only."""
    import test_figure

    plan, ch, spoken, tl = test_figure.staged(test_figure.HASH_PLAN, test_figure.HASH)
    drawings = test_figure.drawings_for(plan)
    seen = lint.Seen(plan, ch, tl, drawings, 0.0, spoken)
    found = sync.unlit_numbered_part([seen])
    assert [(f.sentence, f.who) for f in found] == [
        (12, "hashing.slot0"),  # false hit, reported: "Fifty leaves remainder zero again, so we look in slot zero first."
    ]
    assert all(f.lint_only and "(lint only)" in f.says for f in found)
    refs = sync.chapter_refusals(tl, ch, plan, drawings, spoken, text=test_figure.HASH)
    assert [r for r in refs if r.id in sync.STATED_IDS] == []


# 4. Cut-down fixtures for real films-5/6 examples -----------------------------------------------

def test_fixture_slow_way_one_at_a_time_films5_and_6_hash_table() -> None:
    """Real example (`taste-in/films-5/hash-table` & `films-6/hash-table` ch1 s1-s2):
    `"The slow way checks entries one at a time, and that gets painful as they pile up."`
    over `> key.plain` alone hits `bare_sentence`, `absent_member` (`list`, lint only), and
    `step_without_motion`.
    """
    plan, drawings = _hash_plan_and_drawings()
    bad_ch = story.Chapter(
        1,
        ("Kiwi sits alone while we find it without checking every entry.",),
        (
            _sent("We want to find this key, kiwi, without looking at every entry.", 0, Pose(_inst("key"), PoseName("lit"))),
            _sent("The slow way checks entries one at a time, and that gets painful as they pile up.", 0, Pose(_inst("key"), PoseName("plain"))),
        ),
    )
    seens = _stage_film(plan, [bad_ch], drawings)
    s2_rules = {f.rule for f in sync.check_film(seens, rules=frozenset(sync.STATED_IDS)) if f.sentence == 2}
    assert {"bare_sentence", "absent_member", "step_without_motion"} <= s2_rules

    # Fixed version brings `list` on screen and steps across two entries -> clears all three checks.
    good_ch = story.Chapter(
        1,
        ("Kiwi sits alone while we find it without checking every entry.",),
        (
            _sent("We want to find this key, kiwi, without looking at every entry.", 0, Pose(_inst("key"), PoseName("lit"))),
            _sent(
                "The slow way checks entries one at a time, and that gets painful as they pile up.",
                0,
                Light(_inst("list"), PartName("entry_1"), value="pear"),
                Light(_inst("list"), PartName("entry_2"), value="fig"),
            ),
        ),
    )
    good_seens = _stage_film(plan, [good_ch], drawings)
    good_s2 = {f.rule for f in sync.check_film(good_seens, rules=frozenset(sync.STATED_IDS)) if f.sentence == 2}
    assert not ({"bare_sentence", "absent_member", "step_without_motion"} & good_s2)


def test_fixture_dot_product_films6_vector_search() -> None:
    """Real example (`taste-in/films-6/vector-search` ch2 s20, s22, s28):
    `"Multiply 0.6 by 0.8, then 0.8 by 0.6, and add."` over bare coordinates hits `unshown_arithmetic`;
    the hold on s22 hits `bare_sentence` and `held_picture` (not `unchanged_picture`); s28 hits
    `absent_member` (lint only) for both docs.
    """
    plan, drawings = _vector_plan_and_drawings()
    bad_ch = story.Chapter(
        1,
        ("The dot product turns two vectors into that score.",),
        (
            _sent(
                "Multiply 0.6 by 0.8, then 0.8 by 0.6, and add.",
                0,
                Light(_inst("plane"), PartName("query_point"), value="(0.6, 0.8)"),
                Light(_inst("plane"), PartName("tube_point"), value="(0.8, 0.6)"),
            ),
            _sent("The plane holds both vectors in view.", 0, Pose(_inst("plane"), PoseName("plotted"))),
            _sent("All our vectors have length one, so the dot product is the cosine similarity itself.", 0, Hold()),
            _sent(
                "The tube document comes first at 0.96, with the recipe behind at 0.28.",
                0,
                Light(_inst("scores"), PartName("tube_score"), value="0.96"),
                Light(_inst("scores"), PartName("recipe_score"), value="0.28"),
            ),
        ),
    )
    seens = _stage_film(plan, [bad_ch], drawings)
    found = sync.check_film(seens, rules=frozenset(sync.STATED_IDS))
    by_sent: dict[int, set[str]] = {}
    for f in found:
        by_sent.setdefault(f.sentence, set()).add(f.rule)
    assert "unshown_arithmetic" in by_sent.get(1, set())
    assert {"bare_sentence", "held_picture"} <= by_sent.get(3, set())
    assert "unchanged_picture" not in by_sent.get(3, set())
    assert "absent_member" in by_sent.get(4, set())
    absent_s4 = [f for f in found if f.sentence == 4 and f.rule == "absent_member"]
    assert {f.who for f in absent_s4} == {"doc_tube", "doc_recipe"}
    assert all(f.lint_only and "(lint only)" in f.says for f in absent_s4)

    # Writing the explicit multiplication clears `unshown_arithmetic` on s1.
    fixed_ch = story.Chapter(
        1,
        ("The dot product turns two vectors into that score.",),
        (
            _sent(
                "Multiply 0.6 by 0.8, then 0.8 by 0.6, and add.",
                0,
                Light(_inst("scores"), PartName("tube_score"), value="0.6 × 0.8 + 0.8 × 0.6"),
            ),
        ),
    )
    assert sync.unshown_arithmetic(_stage_film(plan, [fixed_ch], drawings)) == []


def test_fixture_hash_table_kiwi_remainder_and_slot6_films5_and_6() -> None:
    """Real `taste-in/films-6` / `films-5/hash-table` rows:
    - `"Kiwi's letters add up to 52."` with `hash_fn.result (52)` writes `52` -> non-hit.
    - `"That's four."` repeating `hash_fn.answered` hits `bare_sentence`.
    - `"The remainder after dividing by eight is 6."` with `hash_fn.result (6)` hits `unshown_arithmetic`.
    - `"That's slot six, where fig already lives."` with `table.slot_lit` hits `unlit_numbered_part`.
    """
    plan, drawings = _hash_plan_and_drawings()
    ch = story.Chapter(
        1,
        ("Hash table calculation and slot lookup.",),
        (
            _sent(
                "Kiwi's letters add up to 52.",
                0,
                Pose(_inst("hash_fn"), PoseName("answered")),
                Light(_inst("hash_fn"), PartName("result"), value="52"),
            ),
            _sent(
                "Then mod keeps the remainder after dividing by eight.",
                0,
                Pose(_inst("hash_fn"), PoseName("answered")),
                Light(_inst("hash_fn"), PartName("result"), value="4"),
            ),
            _sent("That's four.", 0, Pose(_inst("hash_fn"), PoseName("answered"))),
            _sent("The remainder after dividing by eight is 6.", 0, Light(_inst("hash_fn"), PartName("result"), value="6")),
            _sent("That's slot six, where fig already lives.", 0, Pose(_inst("table"), PoseName("slot_lit"))),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    assert not any(f.sentence == 1 for f in sync.unshown_arithmetic(seens))
    assert any(f.sentence == 3 for f in sync.bare_sentence(seens))
    assert any(f.sentence == 4 and "eight" in f.who for f in sync.unshown_arithmetic(seens))
    assert any(f.sentence == 5 and f.who == "table.slot_6" for f in sync.unlit_numbered_part(seens))


# 5. `script/measure-stated` and `film lint --only` CLI ------------------------------------------

def test_measure_stated_script_and_cli_only(
    tmp_path: Path,
    voice: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    film = tmp_path / "set" / "batch" / "tcp"
    shutil.copytree(FIXTURES / "tcp", film, ignore=shutil.ignore_patterns(".cache"))
    ch1 = film / "ch1.txt"
    before = ch1.read_text()
    # Sentence 12 (`Sending them apart would cost a fourth message.`) introduces no `*term*`,
    # follows a wide-shot Pose (s11), and uses doing verb `Sending` with 8 words.
    after = before.replace("> segment.syn_ack (ack 1001)\n", "> hold\n", 1)
    assert after != before
    ch1.write_text(after)

    # `film lint --only bare_sentence,held_picture` exits 0 and marks every finding `(lint only)`.
    code, out, err = _lint_cli([film, "--only", "bare_sentence,held_picture"], capsys)
    assert code == 0 and err == ""
    cli_lines = out.splitlines()
    assert any(ln.startswith("bare_sentence ch1 s12 ") and "(lint only)" in ln for ln in cli_lines)
    assert any(ln.startswith("held_picture ch1 s12 ") and "(lint only)" in ln for ln in cli_lines)

    # Two unstageable folders: one missing `plan.txt` (`SystemExit`), one broken chapter (`Exception`).
    missing_plan = tmp_path / "set" / "batch" / "no-plan"
    missing_plan.mkdir(parents=True)
    bad_stage = tmp_path / "set" / "batch" / "bad-stage"
    shutil.copytree(FIXTURES / "tcp", bad_stage, ignore=shutil.ignore_patterns(".cache"))
    (bad_stage / "ch1.txt").write_text("not a valid chapter line\n", encoding="utf-8")

    # `script/measure-stated` never stops at an unstageable folder: prints one line to stderr per
    # skipped folder and continues; default TSV has 7 columns including `kind` (`refusal` or `lint`).
    mod = _load_measure_stated()
    rc = mod.main(["--header", str(missing_plan), str(bad_stage), str(film)])
    cap = capsys.readouterr()
    assert rc == 0
    err_lines = [ln for ln in cap.err.splitlines() if ln]
    assert len(err_lines) == 2
    assert err_lines[0].startswith("measure-stated: set/batch/no-plan skipped: ")
    assert err_lines[1].startswith("measure-stated: set/batch/bad-stage skipped: ")

    out_lines = [ln.split("\t") for ln in cap.out.splitlines() if ln]
    assert out_lines[0] == ["film", "chapter", "sentence", "id", "kind", "sentence_text", "says"]
    rows = out_lines[1:]
    assert rows and all(len(r) == 7 for r in rows)
    assert all(r[0] == "set/batch/tcp" for r in rows)
    assert all(r[4] == ("refusal" if r[3] in sync.STATED_REFUSALS else "lint") for r in rows)
    got_triples = {(int(r[2]), r[3], r[4]) for r in rows}
    assert (12, "bare_sentence", "lint") in got_triples
    assert (12, "held_picture", "lint") in got_triples

    # `--summary` prints header with `kind` column + one row per stated id matching default counts.
    rc_sum = mod.main(["--summary", str(missing_plan), str(film)])
    cap_sum = capsys.readouterr()
    assert rc_sum == 0
    assert len([ln for ln in cap_sum.err.splitlines() if ln]) == 1
    sum_lines = [ln.split("\t") for ln in cap_sum.out.splitlines() if ln]
    assert sum_lines[0] == ["id", "kind", "set/batch/tcp", "total"]
    assert [r[0] for r in sum_lines[1:]] == list(sync.STATED_IDS)
    expected_counts: dict[str, int] = {rid: 0 for rid in sync.STATED_IDS}
    for r in rows:
        expected_counts[r[3]] += 1
    for r in sum_lines[1:]:
        expected_kind = "refusal" if r[0] in sync.STATED_REFUSALS else "lint"
        assert r[1] == expected_kind
        assert int(r[2]) == expected_counts[r[0]] == int(r[3])
