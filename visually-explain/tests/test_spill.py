"""Tests for `script/measure-spill` (on-screen state spilling outside a scoped chapter edit).

Covers:
1. Two-beat chapter: writing a value in sentence 1 that stays through sentence 3 lists sentence 3's
   (and 4's) `value` difference, prints `--summary` counts, and never writes into `BEFORE_FOLDER`;
   writing and clearing the value within the scope lists nothing.
2. Scope sentence-count shifts (`+1` and `-1` sentences inside scope): outside-scope sentences map
   by identical `S` lines, report the after sentence number, and ignore pure timing shifts.
3. `pose`, `visible`, and start-of-sentence `lit` spills.
4. Ignored camera/timing differences and exit-0 behavior on unstageable inputs or bad scopes.
"""
from __future__ import annotations

import asyncio
import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from film import make, spill
from test_polish import _scoped_env, run
from test_polish import voice  # noqa: F401  (synthetic voice fixture for fast offline staging)

PLAN_TEXT = """\
T How a hash function maps a key
R A hash function turns each key into a slot number.
X kiwi hashes to 4, plum hashes to 6.
L paper
C key | a small card for the active key | face | plain, lit | small
C hash_fn | the hash function box | input, result | idle, computing, answered | medium
H 1 Map kiwi then plum through the hash function. | | opens: key and hash_fn | closes: hash_fn with plum's result
"""

KEY_DRAWING = """\
part card pivot 100 100
 rect 20 40 160 120 r8 f=accent2 s=ink
 part face pivot 100 100
  rect 32 56 136 88 r4 f=paper s=ink
 end
end
pose plain
pose lit | card f=accent | face y=-10
"""

HASH_FN_DRAWING = """\
part machine pivot 100 100
 rect 16 24 168 152 r8 f=accent2 s=ink
 part input pivot 58 100
  rect 24 64 68 72 r4 f=paper s=ink
 end
 part result pivot 142 100
  rect 108 64 68 72 r4 f=paper s=ink
 end
end
pose idle
pose computing | machine f=muted | input y=-10
pose answered | machine f=accent | result y=-10
"""

BEFORE_TWO_BEAT = """\
B Beat one introduces the hash function on kiwi.
S First the hash function waits for a key to arrive.
> hash_fn.idle
S A plain card sits beside it ready for the next lookup.
> key.plain
B Beat two works out plum's slot number.
S Now plum goes through the hash function and yields six.
> hash_fn.answered
> hash_fn.result (6)
S The card lights up while the result stays visible.
> key.lit
"""


def _load_measure_spill() -> ModuleType:
    script = Path(__file__).resolve().parent.parent / "script" / "measure-spill"
    loader = importlib.machinery.SourceFileLoader("measure_spill", str(script))
    spec = importlib.util.spec_from_loader("measure_spill", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["measure_spill"] = mod
    loader.exec_module(mod)
    return mod


def _make_film(root: Path, ch1_text: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "plan.txt").write_text(PLAN_TEXT, encoding="utf-8")
    (root / "floor.txt").write_text("48\n", encoding="utf-8")
    (root / "ch1.txt").write_text(ch1_text, encoding="utf-8")
    cast_dir = root / "cast"
    cast_dir.mkdir(exist_ok=True)
    (cast_dir / "key.txt").write_text(KEY_DRAWING, encoding="utf-8")
    (cast_dir / "hash_fn.txt").write_text(HASH_FN_DRAWING, encoding="utf-8")
    return root


def _tree_snapshot(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


def test_two_beat_value_spill_and_clear_within_scope(
    tmp_path: Path,
    voice: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Writing a value in sentence 1 that persists through sentence 3 lists sentence 3's value
    difference; writing and clearing it within the scope lists nothing."""
    del voice
    film = _make_film(tmp_path / "film", BEFORE_TWO_BEAT)
    before_tree = _tree_snapshot(film)
    mod = _load_measure_spill()

    after_spill_path = tmp_path / "ch1_spill.txt"
    after_spill_path.write_text(
        """\
B Beat one introduces the hash function on kiwi.
S First the hash function takes kiwi as its input.
> hash_fn.idle
> hash_fn.input (kiwi)
S A plain card sits beside it ready for the next lookup.
> key.plain
B Beat two works out plum's slot number.
S Now plum goes through the hash function and yields six.
> hash_fn.answered
> hash_fn.result (6)
S The card lights up while the result stays visible.
> key.lit
""",
        encoding="utf-8",
    )

    rc = mod.main([str(film), str(after_spill_path), "--chapter", "1", "--sentences", "1-2"])
    cap = capsys.readouterr()
    assert rc == 0
    assert cap.err == ""
    rows = [ln.split("\t") for ln in cap.out.splitlines() if ln]
    assert rows == [
        [
            "1",
            "3",
            "Now plum goes through the hash function and yields six.",
            "hash_fn.input",
            "value",
            "(none)",
            "kiwi",
        ],
        [
            "1",
            "4",
            "The card lights up while the result stays visible.",
            "hash_fn.input",
            "value",
            "(none)",
            "kiwi",
        ],
    ]
    # BEFORE_FOLDER is never written into (not even .cache).
    assert _tree_snapshot(film) == before_tree

    # --summary prints row count and distinct sentence count.
    rc_sum = mod.main(
        [str(film), str(after_spill_path), "--chapter", "1", "--sentences", "1-2", "--summary"]
    )
    cap_sum = capsys.readouterr()
    assert rc_sum == 0
    assert cap_sum.err == ""
    assert cap_sum.out.splitlines() == ["rows\tsentences", "2\t2"]

    # Clearing the value within the scope (sentences 1-2) leaves nothing spilled to sentences 3-4.
    after_cleared_path = tmp_path / "ch1_cleared.txt"
    after_cleared_path.write_text(
        """\
B Beat one introduces the hash function on kiwi.
S First the hash function takes kiwi as its input.
> hash_fn.idle
> hash_fn.input (kiwi)
S A plain card sits beside it as the input clears.
> key.plain
> hash_fn.input ( )
B Beat two works out plum's slot number.
S Now plum goes through the hash function and yields six.
> hash_fn.answered
> hash_fn.result (6)
S The card lights up while the result stays visible.
> key.lit
""",
        encoding="utf-8",
    )

    rc_clr = mod.main([str(film), str(after_cleared_path), "--chapter", "1", "--sentences", "1-2"])
    cap_clr = capsys.readouterr()
    assert rc_clr == 0
    assert cap_clr.err == ""
    assert cap_clr.out == ""

    rc_clr_sum = mod.main(
        [str(film), str(after_cleared_path), "--chapter", "1", "--sentences", "1-2", "--summary"]
    )
    cap_clr_sum = capsys.readouterr()
    assert rc_clr_sum == 0
    assert cap_clr_sum.err == ""
    assert cap_clr_sum.out.splitlines() == ["rows\tsentences", "0\t0"]


def test_maps_outside_sentences_across_scope_count_changes_and_ignores_timing(
    tmp_path: Path,
    voice: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When the scope gains or loses a sentence, outside sentences map by identical S lines,
    report their after sentence numbers, and ignore pure timing shifts."""
    del voice
    film = _make_film(tmp_path / "film_shift", BEFORE_TWO_BEAT)
    mod = _load_measure_spill()

    # +1 sentence inside scope 1-2: old sentence 3 becomes after sentence 4.
    after_plus = tmp_path / "ch1_plus.txt"
    after_plus.write_text(
        """\
B Beat one introduces the hash function on kiwi.
S First the hash function takes kiwi as its input.
> hash_fn.idle
> hash_fn.input (kiwi)
S Next the machine runs its hash calculation step.
> hash_fn.computing
S A plain card sits beside it ready for the next lookup.
> key.plain
B Beat two works out plum's slot number.
S Now plum goes through the hash function and yields six.
> hash_fn.answered
> hash_fn.result (6)
S The card lights up while the result stays visible.
> key.lit
""",
        encoding="utf-8",
    )

    rc_plus = mod.main([str(film), str(after_plus), "--chapter", "1", "--sentences", "1-2"])
    cap_plus = capsys.readouterr()
    assert rc_plus == 0
    assert cap_plus.err == ""
    rows_plus = [ln.split("\t") for ln in cap_plus.out.splitlines() if ln]
    assert [(int(r[1]), r[3], r[4], r[5], r[6]) for r in rows_plus] == [
        (4, "hash_fn.input", "value", "(none)", "kiwi"),
        (5, "hash_fn.input", "value", "(none)", "kiwi"),
    ]

    # -1 sentence inside scope 1-2 with no state spill: pure timing shift lists nothing.
    after_minus = tmp_path / "ch1_minus.txt"
    after_minus.write_text(
        """\
B Beat one introduces the hash function on kiwi.
S First the hash function and a plain card wait together for the next lookup.
> hash_fn.idle
> key.plain
B Beat two works out plum's slot number.
S Now plum goes through the hash function and yields six.
> hash_fn.answered
> hash_fn.result (6)
S The card lights up while the result stays visible.
> key.lit
""",
        encoding="utf-8",
    )

    rc_minus = mod.main([str(film), str(after_minus), "--chapter", "1", "--sentences", "1-2"])
    cap_minus = capsys.readouterr()
    assert rc_minus == 0
    assert cap_minus.err == ""
    assert cap_minus.out == ""


def test_pose_lit_and_visible_spills_including_sentence_start(
    tmp_path: Path,
    voice: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Detects pose, visibility, and start-of-sentence lighting spills on untouched sentences."""
    del voice
    before_ch = """\
B Beat one sets up the hash function and card.
S First the hash function waits for a key to arrive.
> hash_fn.idle
S A plain card enters and then leaves before the next sentence.
> key.plain
> key.exit
S Now plum finishes and shows six on the result slot.
> hash_fn.result (6) @six
B Beat two finishes the hash function cleanly.
S The hash function shows its answered state.
> hash_fn.answered
"""
    after_ch = """\
B Beat one sets up the hash function and card.
S First the hash function waits for a key to arrive.
> hash_fn.idle
S A plain card stays on stage while the hash function computes.
> key.plain
> hash_fn.computing
S Now plum finishes and shows six on the result slot.
> hash_fn.result (6) @six
B Beat two finishes the hash function cleanly.
S The hash function shows its answered state.
> hash_fn.answered
"""
    film = _make_film(tmp_path / "film_kinds", before_ch)
    after_path = tmp_path / "ch1_kinds.txt"
    after_path.write_text(after_ch, encoding="utf-8")
    mod = _load_measure_spill()

    rc = mod.main([str(film), str(after_path), "--chapter", "1", "--sentences", "1-2"])
    cap = capsys.readouterr()
    assert rc == 0
    assert cap.err == ""
    rows = [ln.split("\t") for ln in cap.out.splitlines() if ln]
    got = {(int(r[1]), r[3], r[4], r[5], r[6]) for r in rows}
    assert (3, "hash_fn", "pose", "idle", "computing") in got
    assert (3, "hash_fn", "lit", "no", "yes") in got
    assert (3, "key", "visible", "no", "yes") in got
    # Sentence 4 poses hash_fn to answered in both and key has left at the beat boundary: no spill there.
    assert not any(int(r[1]) == 4 for r in rows)


def test_ignores_camera_and_always_exits_zero_on_errors(
    tmp_path: Path,
    voice: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Ignores pure camera/timing changes and exits 0 even on unstageable inputs."""
    del voice
    film = _make_film(tmp_path / "film_cam", BEFORE_TWO_BEAT)
    mod = _load_measure_spill()

    # Pointing at hash_fn.input without a value in sentence 1 triggers a close shot in beat 1 and
    # longer narration shifts beat 2's clock time, but beat 2's visible state is unchanged.
    after_cam = tmp_path / "ch1_cam.txt"
    after_cam.write_text(
        """\
B Beat one introduces the hash function on kiwi.
S First the hash function waits patiently with an empty input slot ready for a key.
> hash_fn.idle
> hash_fn.input
S A plain card sits beside it ready for the next lookup.
> key.plain
B Beat two works out plum's slot number.
S Now plum goes through the hash function and yields six.
> hash_fn.answered
> hash_fn.result (6)
S The card lights up while the result stays visible.
> key.lit
""",
        encoding="utf-8",
    )

    rc_cam = mod.main([str(film), str(after_cam), "--chapter", "1", "--sentences", "1-2"])
    cap_cam = capsys.readouterr()
    assert rc_cam == 0
    assert cap_cam.err == ""
    assert cap_cam.out == ""

    # Unstageable after text still prints summary and exits 0.
    bad_after = tmp_path / "bad.txt"
    bad_after.write_text("not a valid chapter line\n", encoding="utf-8")
    rc_bad = mod.main([str(film), str(bad_after), "--chapter", "1", "--sentences", "1-2", "--summary"])
    cap_bad = capsys.readouterr()
    assert rc_bad == 0
    assert cap_bad.err.startswith("measure-spill: ")
    assert cap_bad.out.splitlines() == ["rows\tsentences", "0\t0"]

    # Missing folder and bad range also exit 0 with a stderr notice.
    rc_miss = mod.main(
        [str(tmp_path / "missing"), str(after_cam), "--chapter", "1", "--sentences", "1-2"]
    )
    cap_miss = capsys.readouterr()
    assert rc_miss == 0
    assert cap_miss.err.startswith("measure-spill: ")
    assert cap_miss.out == ""

    rc_scope = mod.main([str(film), str(after_cam), "--chapter", "1", "--sentences", "5-2"])
    cap_scope = capsys.readouterr()
    assert rc_scope == 0
    assert cap_scope.err.startswith("measure-spill: ")
    assert cap_scope.out == ""


BEFORE_THREE_BEAT = """\
B Beat one introduces the hash function on kiwi.
S First the hash function waits for a key to arrive.
> hash_fn.idle
S A plain card sits beside it ready for the next lookup.
> key.plain
B Beat two works out plum's slot number.
S Now plum goes through the hash function and yields six.
> hash_fn.answered
> hash_fn.result (6)
S The card lights up while the result stays visible.
> key.lit
B Beat three wraps up the hash lookup cleanly.
S The hash function maps each key and returns to idle.
> hash_fn.idle
"""


def test_scoped_redo_prints_spill_lines_records_polish_jsonl_and_keeps_both(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Scoped redo with a stand-in writer whose answer leaves a value on screen through later
    sentences prints the spill lines (after beat lines and before word-count lines) and records
    `spill` in `polish.jsonl`; one that clears the value prints the 'nothing' line and records
    `[]`. Both notes are kept; if computing spill raises, one fallback line prints and the note
    is still kept."""
    _, scripts, _ = _scoped_env(monkeypatch)

    # 1. Answer leaves `hash_fn.input (kiwi)` on screen through sentences 3-5.
    film_spill = _make_film(tmp_path / "redo_spill", BEFORE_THREE_BEAT)
    run(make.render(film_spill), capsys)

    answer_spill = (
        "S First the hash function takes kiwi as its input.\n"
        "> hash_fn.idle\n"
        "> hash_fn.input (kiwi)\n"
        "S A plain card sits beside it ready for the next lookup.\n"
        "> key.plain"
    )
    scripts.append(([answer_spill], 0.0))
    res_spill = asyncio.run(
        make.redo_sentences(film_spill, 1, (1, 2), "Show kiwi in the hash function input.", qc=False)
    )
    out_spill = capsys.readouterr().out.splitlines()

    assert res_spill.kept is True
    assert res_spill.changed is True
    assert [(d.sentence, d.target, d.what, d.before, d.after) for d in res_spill.spill] == [
        (3, "hash_fn.input", "value", "", "kiwi"),
        (4, "hash_fn.input", "value", "", "kiwi"),
        (5, "hash_fn.input", "value", "", "kiwi"),
    ]
    header_line = "film: outside sentences 1-2 the screen changed in 3 sentence(s):"
    run_line = "  sentences 3-5: hash_fn.input value (none) -> kiwi"
    assert header_line in out_spill
    assert run_line in out_spill
    beat_indices = [i for i, ln in enumerate(out_spill) if ln.startswith("beat ")]
    lint_indices = [i for i, ln in enumerate(out_spill) if "lint only for a scoped note" in ln]
    assert beat_indices and lint_indices
    assert max(beat_indices) < out_spill.index(header_line) < out_spill.index(run_line) < min(lint_indices)

    spill_rows = [
        json.loads(ln)
        for ln in (film_spill / "polish.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len(spill_rows) == 1
    assert spill_rows[0]["kept"] is True
    assert [
        (r["sentence"], r["target"], r["what"], r["before"], r["after"])
        for r in spill_rows[0]["spill"]
    ] == [
        (3, "hash_fn.input", "value", "", "kiwi"),
        (4, "hash_fn.input", "value", "", "kiwi"),
        (5, "hash_fn.input", "value", "", "kiwi"),
    ]

    # 2. Answer clears `hash_fn.input` inside the scope -> prints 'nothing' line, records `spill: []`, kept.
    film_clear = _make_film(tmp_path / "redo_clear", BEFORE_THREE_BEAT)
    run(make.render(film_clear), capsys)

    answer_clear = (
        "S First the hash function takes kiwi as its input.\n"
        "> hash_fn.idle\n"
        "> hash_fn.input (kiwi)\n"
        "S A plain card sits beside it as the input clears.\n"
        "> key.plain\n"
        "> hash_fn.input ( )"
    )
    scripts.append(([answer_clear], 0.0))
    res_clear = asyncio.run(
        make.redo_sentences(
            film_clear, 1, (1, 2), "Show kiwi in the input then clear it before beat two.", qc=False
        )
    )
    out_clear = capsys.readouterr().out.splitlines()

    assert res_clear.kept is True
    assert res_clear.changed is True
    assert res_clear.spill == ()
    nothing_line = "film: outside sentences 1-2 nothing on screen changed"
    assert nothing_line in out_clear
    beat_indices_c = [i for i, ln in enumerate(out_clear) if ln.startswith("beat ")]
    lint_indices_c = [i for i, ln in enumerate(out_clear) if "lint only for a scoped note" in ln]
    assert beat_indices_c and lint_indices_c
    assert max(beat_indices_c) < out_clear.index(nothing_line) < min(lint_indices_c)

    clear_rows = [
        json.loads(ln)
        for ln in (film_clear / "polish.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len(clear_rows) == 1
    assert clear_rows[0]["kept"] is True
    assert clear_rows[0]["spill"] == []

    # 3. If computing spill raises, one fallback line prints and the note is still kept.
    film_err = _make_film(tmp_path / "redo_err", BEFORE_THREE_BEAT)
    run(make.render(film_err), capsys)
    monkeypatch.setattr(
        spill,
        "differences",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom in spill")),
    )
    scripts.append(([answer_spill], 0.0))
    res_err = asyncio.run(
        make.redo_sentences(film_err, 1, (1, 2), "Show kiwi despite spill error.", qc=False)
    )
    out_err = capsys.readouterr().out.splitlines()

    assert res_err.kept is True
    assert res_err.changed is True
    assert "film: spill list not available: boom in spill" in out_err
    err_rows = [
        json.loads(ln)
        for ln in (film_err / "polish.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len(err_rows) == 1
    assert err_rows[0]["kept"] is True
    assert err_rows[0]["spill"] == []


def test_format_lines_groups_consecutive_and_non_consecutive_runs() -> None:
    """`spill.format_lines` collapses consecutive sentences sharing a difference into one run line."""
    diffs = [
        spill.Difference(1, 4, "s4", "hash_fn.input", "value", "", "kiwi"),
        spill.Difference(1, 5, "s5", "hash_fn.input", "value", "", "kiwi"),
        spill.Difference(1, 6, "s6", "hash_fn.input", "value", "", "kiwi"),
        spill.Difference(1, 8, "s8", "hash_fn.input", "value", "", "kiwi"),
    ]
    assert spill.format_lines(diffs, (1, 2)) == [
        "film: outside sentences 1-2 the screen changed in 4 sentence(s):",
        "  sentences 4-6: hash_fn.input value (none) -> kiwi",
        "  sentence 8: hash_fn.input value (none) -> kiwi",
    ]
    assert spill.format_lines([], (3, 3)) == [
        "film: outside sentence 3 nothing on screen changed",
    ]
