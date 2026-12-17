"""Unit and integration tests for the visually-explain Starter Eval Blueprint (Phases 1-3)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from types import ModuleType

import pytest

from film import final, final_io, review

ROOT = Path(__file__).resolve().parent.parent


def _load_script(name: str) -> ModuleType:
    script_path = ROOT / "script" / name
    loader = importlib.machinery.SourceFileLoader(f"script_{name.replace('-', '_')}", str(script_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# Phase 1: eval-rollup & judge calibration
# ---------------------------------------------------------------------------


def test_eval_rollup_calibration_math_and_bootstrap() -> None:
    rollup = _load_script("eval-rollup")

    # 20 human-pass (18 judge-pass, 2 false alarms) + 10 human-fail (9 caught, 1 missed)
    pairs = (
        [(True, True)] * 18
        + [(True, False)] * 2
        + [(False, False)] * 9
        + [(False, True)] * 1
    )
    cal = rollup.calibrate_judge("director", pairs, draws=1000, seed=42)
    assert cal.n_pairs == 30
    assert (cal.tp, cal.fn, cal.tn, cal.fp) == (18, 2, 9, 1)
    assert cal.tpr == pytest.approx(0.9)
    assert cal.tnr == pytest.approx(0.9)
    assert cal.raw_pass_rate == pytest.approx(19 / 30)
    # Rogan-Gladen: (19/30 + 0.9 - 1) / (0.9 + 0.9 - 1) = (16/30) / 0.8 = 2/3
    assert cal.rogan_gladen == pytest.approx(2 / 3)
    assert cal.rogan_gladen_note == "ok"
    assert cal.kappa is not None and cal.kappa > 0.75
    assert not cal.small_sample_warning
    assert cal.rogan_gladen_ci.low is not None and cal.rogan_gladen_ci.high is not None
    assert cal.rogan_gladen_ci.low <= cal.rogan_gladen <= cal.rogan_gladen_ci.high

    # Deterministic given fixed seed
    cal2 = rollup.calibrate_judge("director", pairs, draws=1000, seed=42)
    assert cal == cal2


def test_eval_rollup_calibration_edge_cases() -> None:
    rollup = _load_script("eval-rollup")

    # Empty sample
    empty = rollup.calibrate_judge("qc", [], draws=100, seed=1)
    assert empty.tpr is None and empty.tnr is None and empty.rogan_gladen is None and empty.kappa is None

    # Degenerate Rogan-Gladen when TPR + TNR <= 1.0 (worse than random)
    bad = [(True, False)] * 5 + [(False, True)] * 5
    cal_bad = rollup.calibrate_judge("qc", bad, draws=200, seed=1)
    assert cal_bad.tpr == pytest.approx(0.0)
    assert cal_bad.tnr == pytest.approx(0.0)
    assert cal_bad.rogan_gladen is None
    assert "degenerate" in cal_bad.rogan_gladen_note
    assert cal_bad.small_sample_warning

    # Zero-variance class (all pass, perfect agreement) -> p_e == 1.0 handled without div-by-zero
    all_pass = [(True, True)] * 5
    cal_zv = rollup.calibrate_judge("qc", all_pass, draws=100, seed=1)
    assert cal_zv.kappa == pytest.approx(1.0)
    assert "zero-variance" in cal_zv.kappa_note


def test_eval_rollup_end_to_end_pareto_overlap_and_ledger(tmp_path: Path) -> None:
    rollup = _load_script("eval-rollup")

    # Build 3 synthetic film runs so `weak_pose` hits the 3-film promotion threshold
    for i in range(1, 4):
        fdir = tmp_path / f"film-{i}"
        (fdir / "final" / "round1").mkdir(parents=True)
        (fdir / "review").mkdir(parents=True)
        attempts = [
            {"attempt": 1, "accepted": False, "refusals": [{"id": "weak_pose"}, {"id": "rare_bug" if i == 1 else "weak_pose"}]},
            {"attempt": 2, "accepted": True, "repair": True, "refusals": []},
        ]
        (fdir / "attempts.jsonl").write_text(
            "\n".join(json.dumps(r) for r in attempts) + "\n{malformed json\n",
            encoding="utf-8",
        )
        (fdir / "polish.jsonl").write_text(json.dumps({"kept": i != 3, "refusals": []}) + "\n", encoding="utf-8")
        (fdir / "qc.jsonl").write_text(
            json.dumps({
                "chapter": 1, "round": 1, "kept": True,
                "clean": [1, 2],
                "faults": [{"chapter": 1, "sentence": 3, "time": 12.0, "category": "unshown", "sure": True, "what": "Missing value"}],
            }) + "\n",
            encoding="utf-8",
        )
        (fdir / "final" / "rounds.md").write_text(
            "# Rounds\n\n| Round | Whose notes | Notes | Cut length | Time (UTC) |\n|---|---|---|---|---|\n"
            "| 1 | director | 1 | 60.0 s | 2026-12-17T00:00:00Z |\n",
            encoding="utf-8",
        )
        (fdir / "pick.md").write_text(
            f"Pick: b\nNote: none\nTime: 2026-12-17T00:00:00Z\nWriter: gpt\n"
            f"Predicted: {'b' if i <= 2 else 'none'}\nMatched: {'yes' if i <= 2 else 'no'}\n",
            encoding="utf-8",
        )
        (fdir / "prediction.md").write_text(
            f"Prediction: b\nJudge: {'gemini' if i == 1 else 'gpt'}\nReason.\n",
            encoding="utf-8",
        )
        (fdir / "final" / "teach-back.md").write_text(
            f"# Teach-back\nFilm: film.mp4\nStatus: {'pass' if i != 3 else 'gap'}\n\n"
            f"## Premise takeaway\nTakeaway.\n\n## Retelling\n"
            f"{'Worked example retelling.' if i != 3 else 'GAP: 00:12 Missing arrow.'}\n",
            encoding="utf-8",
        )
        (fdir / "final" / "round1" / "notes.md").write_text(
            "Notes: 2\n\n"
            "1. [TASTE 1.9] [blocker] 00:11.5 — Missing label on box.\n"
            "2. [GLOSSARY crowded] [minor] 00:40.0 — Extra border.\n",
            encoding="utf-8",
        )
        (fdir / "review" / "timeline.json").write_text(json.dumps({
            "schema": 1, "current": 1, "cuts": [{
                "id": 1, "duration": 60.0, "title": f"Film {i}", "fps": 30, "chapters": [], "beats": [],
                "sentences": [
                    {"id": "s1", "number": 1, "text": "One.", "start": 0.0, "end": 5.0, "chapter": "ch1", "beat": "b1", "words": [], "parts": []},
                    {"id": "s2", "number": 2, "text": "Two.", "start": 5.0, "end": 10.0, "chapter": "ch1", "beat": "b1", "words": [], "parts": []},
                    {"id": "s3", "number": 3, "text": "Three.", "start": 10.0, "end": 15.0, "chapter": "ch1", "beat": "b1", "words": [], "parts": []},
                    {"id": "s4", "number": 4, "text": "Four.", "start": 38.0, "end": 44.0, "chapter": "ch1", "beat": "b1", "words": [], "parts": []},
                ],
            }],
        }), encoding="utf-8")
        (fdir / "final" / "his-notes.json").write_text(json.dumps({
            "schema": 1,
            "notes": [
                {"id": "v1", "type": "note", "intent": "verdict", "scope": "film",
                 "text": "I would send it" if i <= 2 else "I would not send it", "term_ids": []},
                {"id": "ab1", "type": "note", "intent": "ab", "scope": "film", "text": "Better", "term_ids": []},
                {"id": "f1", "type": "note", "intent": "fix", "scope": "sentence",
                 "text": "Label missing", "term_ids": ["unshown_value"],
                 "anchor": {"cut": 1, "sentence_ids": ["s3"], "start": 11.0, "end": 13.0}},
            ],
        }), encoding="utf-8")

    out_md = tmp_path / "rollup.md"
    out_jsonl = tmp_path / "rollup.jsonl"
    out_cal = tmp_path / "cal.jsonl"
    rc = rollup.main([str(tmp_path), "--out-md", str(out_md), "--out-jsonl", str(out_jsonl), "--calibration-jsonl", str(out_cal), "--seed", "7"])
    assert rc == 0

    md = out_md.read_text(encoding="utf-8")
    assert "Discovered film runs: **3**" in md
    assert "Malformed JSON/JSONL lines skipped: **3**" in md
    assert '**2/3** (66.7%)' in md  # North-star "I would send it"
    assert "| `weak_pose` | 5 | 3 | **PROMOTE -> lint.py** |" in md
    assert "| `rare_bug` | 1 | 1 | watch |" in md
    assert "2/2 matched (100.0%) across 3 picks (1 had `Predicted: none`)" in md
    assert "(2 pass, 1 gap, 0 legacy; 1 `GAP:` lines)" in md
    assert "**3/3** (100.0%) across 3 film(s)" in md  # Overlap-Recall for both director and qc
    assert "Rogan–Gladen calibrated true pass rate" in md
    assert "Cohen's kappa" in md

    jsonl_rows = [json.loads(line) for line in out_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(jsonl_rows) == 3
    cal_rows = [json.loads(line) for line in out_cal.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(cal_rows) == 6  # 3 films x 2 judges


# ---------------------------------------------------------------------------
# Phase 2: dev6 suite, eval-suite CLI, final.py fixes, grounded teach-back
# ---------------------------------------------------------------------------


def test_dev6_topics_are_complete_and_include_audience() -> None:
    suite = _load_script("eval-suite")
    specs = suite.load_topics(ROOT / "evals" / "dev6")
    names = [s.name for s in specs]
    assert names == [
        "binary-search",
        "btree-for-frontend",
        "fridge",
        "git-commit",
        "raft-election",
        "shared-secret",
    ]
    by_name = {s.name: s for s in specs}
    assert by_name["binary-search"].typing is True
    assert by_name["binary-search"].source is not None and by_name["binary-search"].source.is_file()
    assert by_name["raft-election"].source is not None and by_name["raft-election"].source.is_file()
    assert by_name["btree-for-frontend"].audience is not None
    assert len(by_name["btree-for-frontend"].audience) <= 300


def _make_executable(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def test_eval_suite_runs_check_never_claim_and_diffs_baseline(tmp_path: Path) -> None:
    suite = _load_script("eval-suite")

    # Fake maker + score CLI
    maker_log = tmp_path / "maker.log"
    fake_maker = _make_executable(tmp_path / "fake-film", f"""#!{sys.executable}
import json, sys
from pathlib import Path

args = sys.argv[1:]
with open({str(maker_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

cmd = args[0]
if cmd == "make":
    out = Path(args[args.index("--out") + 1])
    out.mkdir(parents=True, exist_ok=True)
    (out / "film.mp4").write_bytes(b"mp4-bytes")
    (out / "film.json").write_text('{{"sentences": []}}', encoding="utf-8")
    (out / "attempts.jsonl").write_text(
        json.dumps({{"attempt": 1, "accepted": False, "refusals": [{{"id": "weak_pose"}}]}}) + "\\n"
        + json.dumps({{"attempt": 2, "accepted": True, "repair": True, "refusals": []}}) + "\\n",
        encoding="utf-8",
    )
    sys.exit(0)
if cmd == "score":
    card = {{
        "dimensions": {{
            "eye": {{"hard": 0}},
            "sync": {{"hard": 0}},
            "picture": {{"hard": 0}},
        }}
    }}
    print(json.dumps(card))
    sys.exit(0)
sys.exit(1)
""")

    # Fake verifier CLI that records subcommand and fails on attempt-2 for btree to test pass@1 vs pass^2
    ver_log = tmp_path / "ver.log"
    fake_verifier = _make_executable(tmp_path / "fake-verifier", f"""#!{sys.executable}
import json, sys
from pathlib import Path

args = sys.argv[1:]
with open({str(ver_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

assert args[0] == "check", f"must call check, got {{args[0]}}"
film_dir = args[1]
if "btree-for-frontend" in film_dir and "attempt-2" in film_dir:
    print("clarity\\n  pass        check-a\\n  FAIL        check-b\\nverdict: FAIL, 1 of 2 results passed")
    sys.exit(1)
print("clarity\\n  pass        check-a\\n  pass        check-b\\nverdict: pass, 2 of 2 results passed")
sys.exit(0)
""")

    # Baseline run (1 attempt, both fail score hard=1 so current shows improvement)
    base_dir = tmp_path / "baseline"
    base_dir.mkdir()
    base_rows = [
        {
            "run_id": "20261216T000000Z-oldsha", "timestamp": "2026-12-16T00:00:00Z", "git_sha": "oldsha",
            "topic": "git-commit", "attempt": 1, "minutes": 1.0, "audience": "", "film_dir": "/tmp/g",
            "make_ok": True, "make_seconds": 12.0, "verifier_ok": False, "verifier_seconds": 3.0,
            "verifier_passed_checks": 1, "verifier_total_checks": 2, "verifier_failed_checks": ["check-b"],
            "verifier_verdict": "FAIL", "score_ok": True, "score_hard_total": 2,
            "score_dimensions": {"eye": 2, "sync": 0, "picture": 0},
            "attempts_total": 3, "attempts_retries": 2, "refusals": {}, "qc_ran": False,
            "qc_ok": None, "qc_faults_sure": None, "overall_pass": False,
        },
        {
            "run_id": "20261216T000000Z-oldsha", "timestamp": "2026-12-16T00:00:00Z", "git_sha": "oldsha",
            "topic": "btree-for-frontend", "attempt": 1, "minutes": 1.0, "audience": "frontend", "film_dir": "/tmp/b",
            "make_ok": True, "make_seconds": 10.0, "verifier_ok": True, "verifier_seconds": 2.0,
            "verifier_passed_checks": 2, "verifier_total_checks": 2, "verifier_failed_checks": [],
            "verifier_verdict": "pass", "score_ok": True, "score_hard_total": 0,
            "score_dimensions": {"eye": 0, "sync": 0, "picture": 0},
            "attempts_total": 1, "attempts_retries": 0, "refusals": {}, "qc_ran": False,
            "qc_ok": None, "qc_faults_sure": None, "overall_pass": True,
        },
    ]
    (base_dir / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in base_rows) + "\n", encoding="utf-8")

    out_dir = tmp_path / "run-new"
    rc = suite.main([
        "--suite", str(ROOT / "evals" / "dev6"),
        "--topics", "git-commit,btree-for-frontend",
        "--repeat", "2",
        "--out", str(out_dir),
        "--baseline", str(base_dir),
        "--no-judges",
        "--maker-cmd", str(fake_maker),
        "--verifier-cmd", str(fake_verifier),
    ])
    assert rc == 1  # btree attempt-2 failed -> flaky

    # Verify verifier was called ONLY with `check` (never `claim`) and --audience was passed for btree
    ver_calls = [json.loads(line) for line in ver_log.read_text(encoding="utf-8").splitlines()]
    assert len(ver_calls) == 4
    assert all(call[0] == "check" and "--no-judges" in call for call in ver_calls)
    maker_calls = [json.loads(line) for line in maker_log.read_text(encoding="utf-8").splitlines()]
    btree_makes = [c for c in maker_calls if c[0] == "make" and "B-tree" in " ".join(c)]
    assert len(btree_makes) == 2 and all("--audience" in c for c in btree_makes)

    runs = [json.loads(line) for line in (out_dir / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(runs) == 4
    report = (out_dir / "eval-report.md").read_text(encoding="utf-8")
    assert "`pass@1` = **75.0%**" in report  # (100% + 50%) / 2
    assert "`pass@2` = **100.0%**" in report
    assert "`pass^2` = **50.0%**" in report  # git-commit 100%, btree 0%
    assert "## Baseline Diff" in report
    assert "`git-commit`" in report and "FLAKY (1/2)" in report


def test_severity_aware_stopping_keeps_blocker_to_minor_improvement() -> None:
    b_untagged = final.Baseline.from_items(Path("/f/sketch"), ["[TASTE 1.9] 00:05 — Missing label."])
    assert b_untagged.blockers == 1 and b_untagged.minors == 0
    # Legacy untagged tie still rejects
    assert b_untagged.rejects(["[TASTE 1.9] 00:10 — Still missing."])
    assert b_untagged.reject_outcome(["[TASTE 1.9] 00:10 — Still missing."]) == "not better (1 notes vs 1)"

    # 1 blocker -> 1 minor MUST be accepted (not rejected)!
    b_blocker = final.Baseline.from_items(Path("/f/r1"), ["[TASTE 1.9] [blocker] 00:05 — Wrong value."])
    assert not b_blocker.rejects(["[TASTE 1.9] [minor] 00:10 — Slight padding nit."])

    # 2 blockers -> 1 blocker + 2 minors MUST be accepted!
    b_two = final.Baseline.from_items(
        Path("/f/r1"),
        ["[Premise] [blocker] 00:05 — A.", "[GLOSSARY unshown] [blocker] 00:20 — B."],
    )
    assert not b_two.rejects([
        "[Premise] [blocker] 00:05 — A.",
        "[TASTE 1.2] [minor] 00:12 — Nit 1.",
        "[TASTE 1.3] [minor] 00:18 — Nit 2.",
    ])

    # 1 minor -> 1 blocker MUST be rejected!
    b_minor = final.Baseline.from_items(Path("/f/r1"), ["[TASTE 1.2] [minor] 00:12 — Nit."])
    assert b_minor.rejects(["[Premise] [blocker] 00:05 — Broke it."])
    assert b_minor.reject_outcome(["[Premise] [blocker] 00:05 — Broke it."]) == "not better (1b/0m vs 0b/1m)"

    # 1 minor -> 1 minor tie MUST be rejected!
    assert b_minor.rejects(["[TASTE 1.3] [minor] 00:15 — Another nit."])

    # Misspoken local-voice regex still matches with severity tags
    assert final._TARGET.match("[GLOSSARY misspoken] [blocker] 00:25.1-00:25.5 — `live` wrong.") is not None
    assert final._TARGET.match("[blocker] [GLOSSARY misspoken] 00:25.1-00:25.5 — `live` wrong.") is not None


def test_run_judge_falls_back_to_gpt_and_records_family(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out_dir = tmp_path / "run"
    out_dir.mkdir()
    (out_dir / "premise.md").write_text("# Premise card\n\nSubject: Test\n", encoding="utf-8")
    sketch_mp4 = out_dir / "sketch-a" / "film" / "film.mp4"
    sketch_mp4.parent.mkdir(parents=True)
    sketch_mp4.write_bytes(b"video-a")
    rendered = [final_io.SketchResult("a", "spine a", "claude", sketch_mp4, 60.0, 0, ())]

    tried: list[str] = []

    def fake_write(family: final.Family, prompt: str, folder: Path, *, video: Path | None = None) -> None:
        del prompt, video
        tried.append(family.name)
        if family.name == "gemini":
            raise final.FamilyFailed("gemini", "quota exceeded")
        (folder / "prediction.md").write_text("Prediction: a\nClear worked example.\n", encoding="utf-8")

    monkeypatch.setattr(final, "write", fake_write)
    ok, err = final._run_judge(out_dir, "Subject: Test", rendered)
    assert ok and err == ""
    assert tried == ["gemini", "gpt"]
    pred = (out_dir / "prediction.md").read_text(encoding="utf-8")
    assert pred.splitlines()[0] == "Prediction: a"
    assert pred.splitlines()[1] == "Judge: gpt"


def test_grounded_teachback_prompt_and_parser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prompt_text = (ROOT / "film" / "prompts" / "teachback.md").read_text(encoding="utf-8")
    assert "no other context" in prompt_text
    assert "Do NOT supply missing logic" in prompt_text
    assert "GAP:" in prompt_text
    assert "Visual-only claim:" in prompt_text
    assert "Narration-only claim:" in prompt_text

    clean = final.parse_teachback(
        "The video walks Draft, Page, Undo, Redo, and Font.\n"
        "Visual-only claim: Draft lands in slot 2.\n"
        "Narration-only claim: Editor pauses during collection.\n"
    )
    assert clean.status == "pass"
    assert clean.gaps == ()
    assert "slot 2" in clean.visual_only
    assert "pauses" in clean.narration_only

    gappy = final.parse_teachback(
        "The video introduces Page and Font then cuts to black.\n"
        "GAP: 00:22 Visuals cut to black while sweeping is described.\n"
        "GAP: 00:35 Unclear how marks are cleared.\n"
        "Visual-only claim: none\n"
        "Narration-only claim: Freed slots are reused.\n"
    )
    assert gappy.status == "gap"
    assert len(gappy.gaps) == 2

    # End-to-end _run_teachback writes Status: gap
    final_dir = tmp_path / "final"
    final_dir.mkdir()
    video = tmp_path / "film.mp4"
    video.write_bytes(b"fake-video")

    def fake_tb(family: final.Family, prompt: str, folder: Path, *, video: Path | None = None) -> None:
        del family, prompt, video
        (folder / "retelling.txt").write_text(
            "Only slot 1 is shown.\nGAP: 00:15 Missing step.\nVisual-only claim: none\nNarration-only claim: Step 2.\n",
            encoding="utf-8",
        )

    monkeypatch.setattr(final, "write", fake_tb)
    tb_path = final._run_teachback(final_dir, video, "Premise takeaway.", final._family("gpt"))
    tb_text = tb_path.read_text(encoding="utf-8")
    assert tb_text.startswith(f"# Teach-back\nFilm: {video}\nStatus: gap\n")


# ---------------------------------------------------------------------------
# Phase 3: review.py ledger import + --with-director-audit + review.html UI
# ---------------------------------------------------------------------------


def test_review_with_director_audit_is_opt_in_and_filters_matched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_cut = {"id": 2, "sentences": [], "duration": 60, "title": "GC film", "chapters": [], "beats": [], "fps": 30}
    monkeypatch.setattr(review, "make_cut", lambda *args: fake_cut)
    monkeypatch.setattr(review, "encode", lambda source, target: {"bytes": 1})
    (tmp_path / "film.mp4").write_bytes(b"mp4")
    (tmp_path / "final" / "round2").mkdir(parents=True)
    (tmp_path / "final" / "round2" / "notes.md").write_text(
        "Notes: 7\n\n"
        "1. [TASTE 1.9] [blocker] 00:10 — Already matched by human.\n"
        "2. [TASTE 1.2] [minor] 00:20 — Unmatched 1.\n"
        "3. [GLOSSARY unshown] [blocker] 00:25 — Unmatched 2.\n"
        "4. [Premise] [blocker] 00:30 — Unmatched 3.\n"
        "5. [TASTE 1.4] [minor] 00:35 — Unmatched 4.\n"
        "6. [TASTE 1.5] [minor] 00:40 — Unmatched 5.\n"
        "7. [TASTE 1.6] [minor] 00:45 — Should be capped beyond 5.\n",
        encoding="utf-8",
    )
    review.write_json(tmp_path / "final" / "his-notes.json", {
        "schema": 1,
        "notes": [{
            "id": "h1", "type": "note", "intent": "fix", "scope": "sentence",
            "text": "Fix 10s", "term_ids": [], "anchor": {"cut": 2, "start": 10.5, "end": 11.0},
        }],
    })

    # Default build omits director-audit.json
    out_default = review.build(tmp_path, cut=2)
    assert not (out_default / "director-audit.json").exists()
    assert 'data-director-audit="0"' in (out_default / "index.html").read_text(encoding="utf-8")

    # Opt-in build includes up to 5 unmatched director notes
    out_audit = review.build(tmp_path, cut=2, with_director_audit=True)
    audit_file = out_audit / "director-audit.json"
    assert audit_file.is_file()
    assert 'data-director-audit="1"' in (out_audit / "index.html").read_text(encoding="utf-8")
    payload = json.loads(audit_file.read_text(encoding="utf-8"))
    assert payload["cut"] == 2
    assert len(payload["notes"]) == 5
    texts = [n["text"] for n in payload["notes"]]
    assert all("Already matched" not in t for t in texts)
    assert all("Should be capped" not in t for t in texts)


def test_review_import_appends_eval_verdicts_ledger_and_feeds_rollup(tmp_path: Path) -> None:
    rollup = _load_script("eval-rollup")
    film_dir = tmp_path / "gc-film"
    review.write_json(film_dir / "review" / "timeline.json", {
        "schema": 1, "current": 2,
        "cuts": [
            {"id": 1, "sentences": [{"id": "s1", "text": "Cut one.", "start": 0.0, "end": 5.0, "parts": []}]},
            {"id": 2, "sentences": [{"id": "s1", "text": "Cut two.", "start": 0.0, "end": 5.0, "parts": []}]},
        ],
    })
    export = tmp_path / "export.json"
    review.write_json(export, [
        {"schema": 1, "id": "f1", "type": "note", "status": "open", "scope": "sentence", "intent": "fix",
         "text": "Too crowded", "term_ids": ["crowded"],
         "anchor": {"cut": 2, "sentence_id": "s1", "quote": "Cut two.", "start": 0.0, "end": 5.0}},
        {"schema": 1, "id": "v1", "type": "note", "status": "open", "scope": "film", "intent": "verdict",
         "text": "I would send it", "term_ids": [], "anchor": {"cut": 2}},
        {"schema": 1, "id": "ab-cut-2", "type": "note", "status": "open", "scope": "film", "intent": "ab",
         "text": "Better", "term_ids": [], "anchor": {"cut": 2}},
        {"schema": 1, "id": "audit-c2-r2-1", "type": "note", "status": "open", "scope": "film",
         "intent": "director_audit", "text": "Real catch", "term_ids": [],
         "anchor": {"cut": 2, "quote": "[TASTE 1.9] 00:20 — Unmatched 1.", "start": 20.0, "end": 20.0}},
        {"schema": 1, "id": "audit-c2-r2-2", "type": "note", "status": "open", "scope": "film",
         "intent": "director_audit", "text": "False alarm", "term_ids": [],
         "anchor": {"cut": 2, "quote": "[TASTE 1.2] 00:35 — Nit.", "start": 35.0, "end": 35.0}},
    ])

    ledger = tmp_path / "eval-verdicts.jsonl"
    review.import_notes(film_dir, export, ledger=ledger)
    # Re-importing the exact same export is idempotent on the ledger
    review.import_notes(film_dir, export, ledger=ledger)

    rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 1
    row = rows[0]
    assert row["film"] == "gc-film"
    assert row["cut"] == 2
    assert row["git_sha"]
    assert row["send_verdict"] == "send"
    assert row["ab_vs_prev"] == "better"
    assert row["fix_count"] == 1
    assert row["term_ids"] == ["fault-crowded"]
    assert len(row["director_audit"]) == 2
    assert {a["verdict"] for a in row["director_audit"]} == {"real_catch", "false_alarm"}

    # CLI dispatch with --ledger updates the ledger when a verdict changes
    export_v2 = tmp_path / "export-v2.json"
    review.write_json(export_v2, [
        {"schema": 1, "id": "v1", "type": "note", "status": "open", "scope": "film", "intent": "verdict",
         "text": "I would not send it", "term_ids": [], "anchor": {"cut": 2}},
    ])
    review.main(["notes", "import", str(film_dir), str(export_v2), "--ledger", str(ledger)])
    rows_after = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows_after) == 2
    assert rows_after[-1]["send_verdict"] == "no_send"

    # Re-import original send verdict so rollup sees 1/1 send
    review.import_notes(film_dir, export, ledger=ledger)

    # ab and director_audit must NOT pollute his-notes.md rewrite directives
    prose = (film_dir / "his-notes.md").read_text(encoding="utf-8")
    assert "Too crowded" in prose
    assert "False alarm" not in prose
    assert "director_audit" not in prose

    # Rollup consumes the ledger seamlessly
    out_md = tmp_path / "ledger-rollup.md"
    assert rollup.main([str(tmp_path), "--ledger", str(ledger), "--out-md", str(out_md)]) == 0
    md = out_md.read_text(encoding="utf-8")
    assert '**1/1** (100.0%)' in md
    assert "Better 1 (100.0%)" in md


def test_review_html_ab_vote_and_blinded_director_audit_contract() -> None:
    html_src = (ROOT / "film" / "review.html").read_text(encoding="utf-8")
    assert 'id="abVote" hidden' in html_src
    for vote in ("Better", "Same", "Worse"):
        assert f'data-ab="{vote}"' in html_src
    assert 'id="audit" data-director-audit="0" hidden' in html_src
    for label in ("Real catch", "Minor nit", "False alarm"):
        assert f"'{label}'" in html_src
    # Must stay strictly inside #summary and hidden until closed === true
    assert html_src.index('id="summary"') < html_src.index('id="audit"') < html_src.index('id="reopen"')
    assert "if (!closed || !auditItems.length)" in html_src
    # Existing safety invariants still hold
    assert ".innerHTML" not in html_src
    assert "db.doc('notes/' + id)" in html_src


def test_review_browser_ab_vote_and_blinded_director_audit(tmp_path: Path, chromium: str) -> None:
    """Verify A/B cut vote and post-watch-only director audit in live headless Chromium."""
    import tempfile
    import time
    import urllib.request
    from review_browser import CDPClient, STUB, bundle_server, wait_for

    review.write_page(tmp_path, "Two-cut review", director_audit=True)
    review.write_json(tmp_path / "glossary.json", review.glossary())
    cut1 = {
        "id": 1, "title": "Two-cut review", "duration": 30, "fps": 30,
        "chapters": [{"id": "ch1", "start": 0}], "beats": [],
        "sentences": [{"id": "s1", "number": 1, "chapter": "ch1", "text": "Opening line.", "start": 0, "end": 30, "words": [], "parts": []}],
    }
    cut2 = {
        "id": 2, "title": "Two-cut review", "duration": 30, "fps": 30,
        "chapters": [{"id": "ch1", "start": 0}], "beats": [],
        "sentences": [{"id": "s1", "number": 1, "chapter": "ch1", "text": "Opening line.", "start": 0, "end": 30, "words": [], "parts": []}],
    }
    review.write_json(tmp_path / "timeline.json", {"schema": 1, "current": 2, "cuts": [cut1, cut2]})
    review.write_json(tmp_path / "director-audit.json", {
        "schema": 1, "cut": 2,
        "notes": [
            {"id": "c2-r1-1", "round": 1, "citation": "TASTE 1.9", "time": "00:12", "start": 12.0, "text": "[TASTE 1.9] 00:12 — Unmatched catch."},
            {"id": "c2-r1-2", "round": 1, "citation": "TASTE 1.2", "time": "00:25", "start": 25.0, "text": "[TASTE 1.2] 00:25 — Minor border nit."},
        ],
    })
    for name in ("cut-1.mp4", "cut-2.mp4"):
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            "color=c=0x141615:s=320x180:r=30:d=30", "-c:v", "libx264",
            "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(tmp_path / name),
        ], check=True)

    with bundle_server(tmp_path) as url, tempfile.TemporaryDirectory() as profile:
        proc = subprocess.Popen(
            [
                chromium, "--headless=new", "--no-sandbox", "--disable-gpu",
                "--remote-debugging-port=0", f"--user-data-dir={profile}", "about:blank",
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        )
        try:
            ws_url = ""
            for _ in range(100):
                assert proc.stderr is not None
                line = proc.stderr.readline()
                if "DevTools listening on " in line:
                    base = line.split("DevTools listening on ", 1)[1].strip()
                    host_port = base.removeprefix("ws://").split("/", 1)[0]
                    pages = json.loads(urllib.request.urlopen(f"http://{host_port}/json/list", timeout=5).read())
                    ws_url = next(p["webSocketDebuggerUrl"] for p in pages if p.get("type") == "page")
                    break
                time.sleep(0.05)
            assert ws_url
            client = CDPClient(ws_url)
            try:
                client.call("Page.enable")
                client.call("Runtime.enable")
                client.call("Log.enable")
                client.call("Page.addScriptToEvaluateOnNewDocument", {"source": STUB})
                client.call("Page.navigate", {"url": url})
                wait_for(client, "document.getElementById('abLabel')?.textContent === 'Compared to cut 1:'")
                assert client.eval("!document.getElementById('abVote').hidden") is True
                # Strictly hidden before Done for now (zero anchoring bias)
                assert client.eval("document.getElementById('audit').hidden") is True
                assert client.eval("document.querySelectorAll('.audit-item').length") == 0

                # Click Better A/B vote
                client.eval("document.querySelector('[data-ab=\"Better\"]').click()")
                wait_for(client, "window.reviewDB.read('ab-cut-2')?.text === 'Better'")
                assert client.eval("document.querySelector('[data-ab=\"Better\"]').getAttribute('aria-pressed')") == "true"

                # Tap Done for now -> director audit drawer reveals the 2 unmatched notes
                client.eval("document.getElementById('done').click()")
                wait_for(client, "!document.getElementById('audit').hidden && document.querySelectorAll('.audit-item').length === 2")
                client.eval("document.querySelector('.audit-item [data-audit-verdict=\"Real catch\"]').click()")
                wait_for(client, "window.reviewDB.read('audit-c2-r1-1')?.text === 'Real catch'")

                # Reopen hides audit drawer immediately
                client.eval("document.getElementById('reopen').click()")
                wait_for(client, "document.getElementById('audit').hidden")
                assert client.console_errors == []
            finally:
                client.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)
