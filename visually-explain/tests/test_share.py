"""Tests for `film/share.py`, `script/measure-share`, `sync.small_subject`, and `sync.spoken_letter`."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import shutil
import sys
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

from film import cast, lint, make, share, story, sync, words
from film.direction import (
    Direction,
    InstanceName,
    Light,
    MemberId,
    PartName,
    Pose,
    PoseName,
)
from film.pictures import stage
from test_polish import voice  # noqa: F401  (synthetic voice fixture for CLI/fixture tests)

FIXTURES = Path(__file__).parent / "fixtures"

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

CARD_DRAWING = """\
part body pivot 100 100
 rect 20 30 160 140 r8 f=accent2
end
pose idle
pose lit | body f=accent
"""

WIDE_BOARD_DRAWING = """\
part frame pivot 160 80
 rect 10 10 300 140 r6 f=accent2
 part tiny_dot pivot 36 34
  rect 24 22 24 20 r4 f=paper
 end
 part wide_band pivot 160 110
  rect 20 84 280 52 r4 f=paper
 end
end
pose idle
pose active | frame f=accent
"""

BOARD_FIGURE_SVG = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">
  <g id="small_dot">
    <rect x="100" y="100" width="240" height="180" fill="accent2" stroke="ink" stroke-width="4"/>
  </g>
  <g id="small_dot_b">
    <rect x="420" y="100" width="220" height="160" fill="accent2" stroke="ink" stroke-width="4"/>
  </g>
  <g id="wide_bar">
    <rect x="100" y="340" width="1000" height="120" fill="accent2" stroke="ink" stroke-width="4"/>
  </g>
  <g id="tall_col">
    <rect x="1300" y="100" width="180" height="600" fill="accent2" stroke="ink" stroke-width="4"/>
  </g>
  <g id="big_box">
    <rect x="200" y="520" width="900" height="460" fill="accent2" stroke="ink" stroke-width="4"/>
  </g>
</svg>
"""

BOARD_PLAN_TEXT = """\
T Small and large subjects in a figure
R A subject reads clearly on a phone when it takes at least forty percent of the frame's width or height.
X small_dot is 240x180, wide_bar is 1000x120, tall_col is 180x600, big_box is 900x460
L paper
C card | a single card | body | idle, lit | small
F board | a diagram with small and large parts
H 1 Lit parts vary from small dots to full panels. | frame share | opens: a lone card | closes: the board figure
"""

BOARD_CHAPTER_TEXT = """\
B A lone card opens the chapter.
S A single card sits large and clear in the frame.
> card.idle

B The figure compares small and large lit parts.
S One *frame share* starts small on the first dot.
> board.look small_dot
S A second sentence stays small on the second dot.
> board.look small_dot_b
S A wide horizontal bar spans more than half the frame.
> board.look wide_bar
S A tall vertical column reaches more than half the height.
> board.look tall_col
S A full panel fills plenty of both width and height.
> board.look big_box

B The closing beat returns to the first dot.
S Returning to the first dot reads small again.
> board.look small_dot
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


def _load_measure_share() -> ModuleType:
    script = Path(__file__).resolve().parent.parent / "script" / "measure-share"
    loader = importlib.machinery.SourceFileLoader("measure_share", str(script))
    spec = importlib.util.spec_from_loader("measure_share", loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["measure_share"] = mod
    spec.loader.exec_module(mod)
    return mod


# 1. Registration & lint-only contract -----------------------------------------------------------

def test_small_subject_and_spoken_letter_are_lint_only() -> None:
    for rid in ("small_subject", "spoken_letter"):
        assert rid in sync.SYNC_IDS
        assert rid in sync.LINT_ONLY_SYNC_IDS
        assert sync.LINT_ONLY_SYNC_IDS[rid].endswith(".")
        assert rid not in story.REFUSAL_IDS
        assert rid not in sync.STATED_IDS
    assert share.WIDTH_FLOOR == pytest.approx(0.40)
    assert share.HEIGHT_FLOOR == pytest.approx(0.40)
    assert share.CANDIDATE_THRESHOLDS == (0.25, 0.33, 0.40, 0.50)


# 2. `small_subject` on a figure beat (small vs wide vs tall vs large lit parts) -----------------

def test_small_subject_on_figure_small_vs_large_lit_part() -> None:
    plan = story.parse_plan(BOARD_PLAN_TEXT, 1, {"board": BOARD_FIGURE_SVG})
    ch = story.parse_chapter(BOARD_CHAPTER_TEXT, plan, 1, on_disk=True)
    drawings = {"card": cast.parse_drawing(CARD_DRAWING, plan.cast["card"])}
    seens = _stage_film(plan, [ch], drawings)

    rows = share.measure_film(seens)
    assert len(rows) == 7
    # s2 & s3: small both ways
    assert rows[1].measured == ("board.small_dot",)
    assert rows[1].width_share < share.WIDTH_FLOOR and rows[1].height_share < share.HEIGHT_FLOOR
    assert rows[2].measured == ("board.small_dot_b",)
    assert rows[2].width_share < share.WIDTH_FLOOR and rows[2].height_share < share.HEIGHT_FLOOR
    # s4: wide bar (>= 40% width, < 40% height) -> not small both ways
    assert rows[3].measured == ("board.wide_bar",)
    assert rows[3].width_share >= share.WIDTH_FLOOR and rows[3].height_share < share.HEIGHT_FLOOR
    # s5: tall column (< 40% width, >= 40% height) -> not small both ways
    assert rows[4].measured == ("board.tall_col",)
    assert rows[4].width_share < share.WIDTH_FLOOR and rows[4].height_share >= share.HEIGHT_FLOOR
    # s6: large both ways
    assert rows[5].measured == ("board.big_box",)
    assert rows[5].width_share >= share.WIDTH_FLOOR and rows[5].height_share >= share.HEIGHT_FLOOR
    # s7: small again
    assert rows[6].measured == ("board.small_dot",)
    assert rows[6].width_share < share.WIDTH_FLOOR and rows[6].height_share < share.HEIGHT_FLOOR

    found = sync.small_subject(seens)
    assert len(found) == 2
    assert all(f.rule == "small_subject" and f.lint_only and "(lint only)" in f.says for f in found)

    run1, run2 = found
    assert run1.sentence == 2
    assert run1.who == "board.small_dot, board.small_dot_b"
    assert "from sentence 2 to 3" in run1.says
    assert "it reads small on a phone (lint only)" in run1.says

    assert run2.sentence == 7
    assert run2.who == "board.small_dot"
    assert "at sentence 7" in run2.says
    assert "it reads small on a phone (lint only)" in run2.says

    # Never a refusal.
    refusals = sync.chapter_refusals(seens[0].tl, ch, plan, drawings, seens[0].spoken)
    assert not any(r.id == "small_subject" for r in refusals)


# 3. `small_subject` on a stage beat (small lit part vs large lit member) ------------------------

def test_small_subject_on_stage_lit_part_and_large_member() -> None:
    plan = story.Plan(
        title="Stage share check",
        rule="A tiny lit part reads small; a full wide board reads large.",
        example="board is 300x140 with a 24x20 tiny_dot",
        look="paper",
        cast={
            "board": story.Member(
                "board",
                "the board",
                ("frame", "tiny_dot", "wide_band"),
                ("idle", "active"),
                "wide",
            ),
            "card": story.Member("card", "a helper card", ("body",), ("idle", "lit"), "small"),
        },
        code={},
        heads=(story.Head(1, "Compare a tiny lit part and a whole member.", (), "board", "board"),),
    )
    drawings = {
        "board": cast.parse_drawing(WIDE_BOARD_DRAWING, plan.cast["board"]),
        "card": cast.parse_drawing(CARD_DRAWING, plan.cast["card"]),
    }
    ch = story.Chapter(
        n=1,
        beats=("Board and card stand together while we inspect a tiny dot.",),
        sentences=(
            _sent(
                "First the board and card appear side by side.",
                0,
                Pose(_inst("board"), PoseName("idle")),
                Pose(_inst("card"), PoseName("idle")),
            ),
            _sent(
                "Now we point at the tiny dot in the corner.",
                0,
                Light(_inst("board"), PartName("tiny_dot")),
            ),
            _sent(
                "We keep pointing at that same tiny dot for another moment.",
                0,
                Light(_inst("board"), PartName("tiny_dot")),
            ),
            _sent(
                "Then the whole board lights up wide across the frame.",
                0,
                Pose(_inst("board"), PoseName("active")),
            ),
        ),
    )
    seens = _stage_film(plan, [ch], drawings)
    rows = share.measure_film(seens)
    assert len(rows) == 4
    assert rows[1].measured == ("board.tiny_dot",)
    assert rows[2].measured == ("board.tiny_dot",)
    assert rows[1].width_share < share.WIDTH_FLOOR and rows[1].height_share < share.HEIGHT_FLOOR
    assert rows[2].width_share < share.WIDTH_FLOOR and rows[2].height_share < share.HEIGHT_FLOOR
    assert rows[3].measured == ("board",)
    assert rows[3].width_share >= share.WIDTH_FLOOR

    found = sync.small_subject(seens)
    assert len(found) == 1
    assert found[0].sentence == 2
    assert found[0].who == "board.tiny_dot"
    assert "from sentence 2 to 3" in found[0].says
    assert found[0].lint_only


# 4. Window fixture measurement (`tests/fixtures/loan`) ------------------------------------------

def test_measure_share_on_window_fixture_loan(voice: object) -> None:
    seens = lint.seen(FIXTURES / "loan")
    rows = share.measure_film(seens)
    total_sentences = sum(len(s.ch.sentences) for s in seens)
    assert len(rows) == total_sentences and total_sentences > 0
    for r in rows:
        assert 0.0 <= r.width_share <= 1.0
        assert 0.0 <= r.height_share <= 1.0
        assert 0.0 <= r.area_share <= 1.0
    # Window sentences lighting a field measure that specific `window.field` part.
    assert any(any(m.startswith("desk.") for m in r.measured) for r in rows)


def test_split_view_measures_all_intersecting_views_and_unions() -> None:
    """Review 9: a box in the second split view (or both views) is measured in every view it hits."""
    split_cam: tuple[stage.View, stage.View] = ((100.0, 100.0, 1.0), (3000.0, 100.0, 1.0))
    tl = stage.Timeline(
        seconds=5.0,
        sentences=((0.0, 4.0),),
        keys=(),
        look=LOOK,
        tracks=(),
        camera=((0.0, split_cam),),
    )
    # Visible only in view 1 (second half): cx=3000, cy=100, z=1 -> x=[860..1060], y=[760..860].
    second = share._project_stage_box(tl, 2.0, (2900.0, 50.0, 200.0, 100.0))
    assert second == pytest.approx((860.0, 760.0, 200.0, 100.0))

    # Visible in BOTH halves when both views cover the same stage box: union spans top and bottom.
    same_cam: tuple[stage.View, stage.View] = ((100.0, 100.0, 1.0), (100.0, 100.0, 1.0))
    tl_both = stage.Timeline(
        seconds=5.0,
        sentences=((0.0, 4.0),),
        keys=(),
        look=LOOK,
        tracks=(),
        camera=((0.0, same_cam),),
    )
    both = share._project_stage_box(tl_both, 2.0, (0.0, 50.0, 200.0, 100.0))
    assert both == pytest.approx((860.0, 220.0, 200.0, 640.0))


def test_figure_quiet_children_excluded_and_all_quiet_not_flagged() -> None:
    """Review 10: a looked-at group's quiet child is not lit; all-quiet figure measures nothing."""
    svg = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">
  <g id="group">
    <rect id="quiet_panel" data-quiet="" x="100" y="100" width="1400" height="800" fill="accent2" stroke="ink" stroke-width="4"/>
    <rect id="tiny_lit" x="120" y="120" width="200" height="140" fill="accent" stroke="ink" stroke-width="4"/>
  </g>
</svg>
"""
    plan_text = """\
T Quiet child inside a looked-at group
R Only lit children count toward subject size; an all-quiet frame is not flagged as small.
X quiet_panel is 1400x800, tiny_lit is 200x140
L paper
C card | a single card | body | idle, lit | small
F board | a diagram with a quiet panel and a tiny lit child
H 1 Quiet parts never inflate subject size. | | opens: card | closes: board
"""
    chapter_text = """\
B Open on the card.
S A single card opens cleanly.
> card.idle

B Look at the group holding a quiet panel and a tiny bright box.
S Looking at the group still lights only the tiny bright box.
> board.look group

B Dim the tiny box too so nothing in the diagram is lit.
S Now every part of the diagram is dimmed.
> board.quiet tiny_lit
"""
    plan = story.parse_plan(plan_text, 1, {"board": svg})
    ch = story.parse_chapter(chapter_text, plan, 1, on_disk=True)
    drawings = {"card": cast.parse_drawing(CARD_DRAWING, plan.cast["card"])}
    seens = _stage_film(plan, [ch], drawings)
    rows = share.measure_film(seens)
    assert len(rows) == 3

    # Sentence 2: only tiny_lit (~204/1920 x ~144/1080) is measured, not the 1400x800 quiet_panel.
    assert rows[1].measured == ("board.group",)
    assert rows[1].width_share < 0.20 and rows[1].height_share < 0.20

    # Sentence 3: nothing is lit -> measured is empty and small_subject does not flag it.
    assert rows[2].measured == ()
    assert rows[2].width_share == 0.0 and rows[2].height_share == 0.0

    found = sync.small_subject(seens)
    assert len(found) == 1
    assert found[0].sentence == 2
    assert found[0].who == "board.group"


# 5. `spoken_letter` hits and non-hits -----------------------------------------------------------

def test_spoken_letter_hits_and_non_hits() -> None:
    plan = story.Plan(
        title="Spoken letters check",
        rule="Name a bare 'a' another way so the local voice does not say 'uh'.",
        example="p, a, and y uses a bare letter a",
        look="paper",
        cast={
            "card": story.Member("card", "a key card", ("body",), ("idle", "lit"), "small"),
            "other": story.Member("other", "a second card", ("body",), ("idle", "lit"), "small"),
        },
        code={},
        heads=(story.Head(1, "Check spoken bare a.", (), "card", "card"),),
    )
    drawings = {
        "card": cast.parse_drawing(CARD_DRAWING, plan.cast["card"]),
        "other": cast.parse_drawing(CARD_DRAWING, plan.cast["other"]),
    }

    cases: list[tuple[str, bool]] = [
        # Hits: bare 'a' as a letter or variable
        ("We hash p, a, and y into a slot.", True),
        ("The key is spelled c, a, t.", True),
        ("Start with the letter a.", True),
        ("The letter a is first in the alphabet.", True),
        ("The letter a represents area.", True),
        ("The letter a follows z.", True),
        ("It is spelled a in this notation.", True),
        ("Let a be the input.", True),
        ("Here a equals five.", True),
        ("Suppose a is 3.", True),
        ("Suppose a is five.", True),
        ("Compute two times a.", True),
        ("Take two times a plus one.", True),
        ("We add b plus a.", True),
        ("That gives the square of a.", True),
        # Non-hits: article, I, x and y, other letters, labels, codons
        ("Compare x and y on the grid.", False),
        ("Kiwi is made of the letters k, i, w, i.", False),
        ("We spell d, o, g one step at a time.", False),
        ("The letter b represents base.", False),
        ("The letter I was writing arrived.", False),
        ("The letter I sent arrived late.", False),
        ("We put a key in a bucket.", False),
        ("I check the table and I read the value.", False),
        ("Owl lands in slot A.", False),
        ("Slot A is 3.", False),
        ("In slot A, a key sits and I see a label.", False),
        ("Compare A and B on the chart.", False),
        ("I and a friend check a cat and a dog.", False),
        ("The letters add up to fifty-two.", False),
        ("It runs three times a second.", False),
        ("Each packet carries data plus a header.", False),
        ("The codon A U G starts translation.", False),
        ("Look at the x-axis and the y-axis at 9 a.m.", False),
        ("That gives the value of a key.", False),
    ]

    ch = story.Chapter(
        n=1,
        beats=("Spoken letter test sentences.",),
        sentences=tuple(_sent(txt, 0, Pose(_inst("card"), PoseName("idle"))) for txt, _ in cases),
    )
    seens = _stage_film(plan, [ch], drawings)

    found = sync.spoken_letter(seens)
    by_sentence = {f.sentence: f for f in found}
    expected_hits = {idx + 1 for idx, (_, want) in enumerate(cases) if want}
    assert set(by_sentence) == expected_hits

    for s_num in expected_hits:
        f = by_sentence[s_num]
        assert f.rule == "spoken_letter"
        assert f.lint_only is True
        assert f.who == "a"
        assert "(lint only)" in f.says
        assert f.fix == "the voice says a bare 'a' as 'uh': name it another way"

    # Never a refusal.
    refusals = sync.chapter_refusals(seens[0].tl, ch, plan, drawings, seens[0].spoken)
    assert not any(r.id == "spoken_letter" for r in refusals)


# 6. `script/measure-share` CLI and `film lint --only` -------------------------------------------

def test_measure_share_script_summary_and_lint_cli(
    tmp_path: Path,
    voice: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    film_dir = tmp_path / "set" / "batch" / "tcp"
    shutil.copytree(FIXTURES / "tcp", film_dir, ignore=shutil.ignore_patterns(".cache"))
    ch1 = film_dir / "ch1.txt"
    before = ch1.read_text(encoding="utf-8")
    # Inject one spoken-letter sentence to verify `film lint --only spoken_letter` exits 0.
    after = before.replace("S Two jobs, one trip.", "S Two jobs, one trip, spelled p, a, and y.", 1)
    assert after != before
    ch1.write_text(after, encoding="utf-8")

    code, out, err = _lint_cli([film_dir, "--only", "small_subject,spoken_letter"], capsys)
    assert code == 0 and err == ""
    cli_lines = out.splitlines()
    assert any(ln.startswith("spoken_letter ch1 ") and "(lint only)" in ln for ln in cli_lines)

    # Two unstageable folders must be skipped with one notice to stderr each without stopping.
    missing_plan = tmp_path / "set" / "batch" / "no-plan"
    missing_plan.mkdir(parents=True)
    bad_stage = tmp_path / "set" / "batch" / "bad-stage"
    shutil.copytree(FIXTURES / "tcp", bad_stage, ignore=shutil.ignore_patterns(".cache"))
    (bad_stage / "ch1.txt").write_text("not a valid chapter line\n", encoding="utf-8")

    mod = _load_measure_share()
    rc = mod.main(["--header", str(missing_plan), str(bad_stage), str(FIXTURES / "tcp")])
    cap = capsys.readouterr()
    assert rc == 0
    err_lines = [ln for ln in cap.err.splitlines() if ln]
    assert len(err_lines) == 2
    assert err_lines[0].startswith("measure-share: set/batch/no-plan skipped: ")
    assert err_lines[1].startswith("measure-share: set/batch/bad-stage skipped: ")

    out_rows = [ln.split("\t") for ln in cap.out.splitlines() if ln]
    assert out_rows[0] == [
        "folder",
        "chapter",
        "sentence",
        "width_share",
        "height_share",
        "area_share",
        "measured",
        "sentence_text",
    ]
    data_rows = out_rows[1:]
    assert data_rows and all(len(r) == 8 for r in data_rows)
    for r in data_rows:
        w_s, h_s, a_s = float(r[3]), float(r[4]), float(r[5])
        assert 0.0 <= w_s <= 1.0 and 0.0 <= h_s <= 1.0 and 0.0 <= a_s <= 1.0

    # `--summary` prints median & lowest quartile of width and area shares plus candidate counts.
    rc_sum = mod.main(["--summary", str(missing_plan), str(FIXTURES / "tcp")])
    cap_sum = capsys.readouterr()
    assert rc_sum == 0
    assert len([ln for ln in cap_sum.err.splitlines() if ln]) == 1
    sum_rows = [ln.split("\t") for ln in cap_sum.out.splitlines() if ln]
    assert sum_rows[0] == [
        "folder",
        "sentences",
        "median_width",
        "q1_width",
        "median_area",
        "q1_area",
        "lt_0.25",
        "lt_0.33",
        "lt_0.40",
        "lt_0.50",
    ]
    assert len(sum_rows) == 2
    sr = sum_rows[1]
    n_sent = int(sr[1])
    assert n_sent == len(data_rows)
    med_w, q1_w, med_a, q1_a = float(sr[2]), float(sr[3]), float(sr[4]), float(sr[5])
    assert 0.0 <= q1_w <= med_w <= 1.0
    assert 0.0 <= q1_a <= med_a <= 1.0
    c25, c33, c40, c50 = int(sr[6]), int(sr[7]), int(sr[8]), int(sr[9])
    assert 0 <= c25 <= c33 <= c40 <= c50 <= n_sent
