#!/usr/bin/env python3
"""Rewrite-proof fault-injection tests for visually-explain/incremental/check.py.

Instead of patching source strings inside `film/*.py`, builds small wrapper "checkouts"
whose `visually-explain/bin/film` delegates to the real `bin/film` and then injects
exactly one misbehavior per test.

Verifies:
  1. Honest baseline wrapper passes `check.py` with exit 0 on `l`, `a`, and `y`.
  2. Each of the 10 isolated faults is caught by its own dedicated acceptance check
     (and no other check failing is required to catch it), plus the load-average gate.
  3. MUTATION_TABLE maps every acceptance check in check.py to the fault test(s) that
     fail when that check is removed.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check  # noqa: E402

FIGURE_FIXTURE = check.FIXTURES / "figure"
REAL_BIN_FILM = (check.DEFAULT_TOOL / "visually-explain" / "bin" / "film").resolve()

# Mutation table: for each acceptance check in check.py, the fault test that fails
# when that acceptance check is removed.
MUTATION_TABLE: list[tuple[str, str, str]] = [
    (
        "Decoded MP4 comparison (_compare_outputs / _decode_all_mp4s)",
        "test_fault_01_stale_chapter_mp4_kept",
        "check.py:_compare_outputs",
    ),
    (
        "Verifier ffmpeg/film-raster PATH wrapper check (_check_wrapper_evidence)",
        "test_fault_02_costly_step_run_not_logged",
        "check.py:_check_wrapper_evidence",
    ),
    (
        "Full folder & .cache snapshot mutation check (_check_folder_mutations)",
        "test_fault_03_step_logged_cached_that_ran",
        "check.py:_check_folder_mutations",
    ),
    (
        "Sentence frame-range schema & Rule 1 check (_validate_frame_ranges_record / _check_frame_ranges_against_derived)",
        "test_fault_04_wrong_frame_ranges_reported",
        "check.py:_evaluate_minimality",
    ),
    (
        "Required inspect schema & ffprobe validation (ToolRunner.inspect_verified)",
        "test_fault_05_inspect_empty",
        "check.py:ToolRunner.inspect_verified",
    ),
    (
        "Always-decode MP4 & decoded-media-differs check (_compare_outputs / _decoded_media_differs)",
        "test_fault_06_inspect_right_but_mp4_stale",
        "check.py:_compare_outputs",
    ),
    (
        "Process-group stray-process & post-exit output check (_stray_pgrp_processes / _delivered_outputs_snapshot)",
        "test_fault_07_work_left_running_after_exit",
        "check.py:ToolRunner.render_observed",
    ),
    (
        "Verifier localhost refusing HTTPS proxy (_RefusingProxy)",
        "test_fault_08_network_call_attempted",
        "check.py:_RefusingProxy",
    ),
    (
        "Independent per-repetition judging (for rep_idx in rep_runs)",
        "test_fault_09_one_of_three_reps_wrong",
        "check.py:_run_scenario",
    ),
    (
        "Time budget verdict (_evaluate_time_budget / exit_verdict)",
        "test_fault_10_over_budget_sleeps",
        "check.py:_evaluate_time_budget",
    ),
    (
        "Start-of-run load-average gate (_evaluate_time_budget load_gate)",
        "test_fault_11_load_gate_refuses_high_load",
        "check.py:_evaluate_time_budget",
    ),
]


_FAKE_FILM_SCRIPT = r'''#!/usr/bin/env python3
"""Wrapper bin/film for rewrite-proof fault testing."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REAL_FILM = Path(__REAL_FILM__)
STATE_DIR = Path(__STATE_DIR__)
PREBUILT_DIR = Path(__PREBUILT_DIR__)
FAULT = __FAULT__


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def parse_sentences(p: Path) -> list[str]:
    if not p.is_file():
        return []
    out = []
    for raw in p.read_text().splitlines():
        ln = raw.rstrip()
        if ln.startswith("S "):
            body = ln[2:].strip()
            if body:
                out.append(re.sub(r"\*([^*]+)\*", r"\1", body))
    return out


def input_manifest(film_dir: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for name in ("plan.txt", "voice.txt", "request.txt"):
        p = film_dir / name
        if p.is_file():
            out[name] = sha256_file(p)
    for p in sorted(film_dir.glob("ch*.txt")):
        out[p.name] = sha256_file(p)
    cast_dir = film_dir / "cast"
    if cast_dir.is_dir():
        for p in sorted(cast_dir.rglob("*")):
            if p.is_file():
                out[p.relative_to(film_dir).as_posix()] = sha256_file(p)
    return out


def clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("VE_WRAPPER_LOG", None)
    return env


def manifest_key(m: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()[:16]


def restore_prebuilt(film_dir: Path, mkey: str) -> bool:
    """Populate film_dir from a real bin/film render prebuilt once in test setUpClass."""
    src = PREBUILT_DIR / mkey
    if not src.is_dir():
        return False
    for item in src.iterdir():
        if item.name in ("plan.txt", "voice.txt", "request.txt", "cast", "elevenlabs_cache") or item.name.startswith("ch") and item.name.endswith(".txt"):
            continue
        dst = film_dir / item.name
        if dst.exists():
            if dst.is_dir():
                shutil.rmtree(dst)
            else:
                dst.unlink()
        if item.is_dir():
            shutil.copytree(item, dst)
        else:
            shutil.copy2(item, dst)
    return True


def run_real(args: list[str], strip_wrapper: bool = False) -> subprocess.CompletedProcess:
    env = clean_env() if strip_wrapper else dict(os.environ)
    return subprocess.run([str(REAL_FILM), *args], env=env, capture_output=True, text=True)


def contiguous_runs(indices: list[int]) -> list[tuple[int, int]]:
    if not indices:
        return []
    runs = []
    lo = hi = indices[0]
    for x in indices[1:]:
        if x == hi + 1:
            hi = x
        else:
            runs.append((lo, hi + 1))
            lo = hi = x
    runs.append((lo, hi + 1))
    return runs


def main() -> int:
    if len(sys.argv) < 3:
        r = run_real(sys.argv[1:])
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        return r.returncode

    cmd = sys.argv[1]
    film_dir = Path(sys.argv[2]).resolve()
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    if cmd == "inspect":
        if FAULT == "inspect_empty":
            print(json.dumps({"chapters": []}))
            return 0
        mkey_i = manifest_key(input_manifest(film_dir))
        insp_cache = PREBUILT_DIR / f"{mkey_i}.inspect.json"
        if insp_cache.is_file():
            sys.stdout.write(insp_cache.read_text() + "\n")
            return 0
        r = run_real(sys.argv[1:], strip_wrapper=True)
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        return r.returncode

    if cmd != "render":
        r = run_real(sys.argv[1:])
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        return r.returncode

    film_mp4 = film_dir / "film.mp4"
    cur_manifest = input_manifest(film_dir)
    mkey = manifest_key(cur_manifest)
    # Fresh (base or clean) build: reuse real prebuilt render when available, else run real bin/film
    if not film_mp4.is_file():
        if not restore_prebuilt(film_dir, mkey):
            r = run_real(sys.argv[1:], strip_wrapper=True)
            sys.stdout.write(r.stdout)
            sys.stderr.write(r.stderr)
            if r.returncode != 0:
                return r.returncode
        insp_cache = PREBUILT_DIR / f"{mkey}.inspect.json"
        if insp_cache.is_file():
            insp_data = json.loads(insp_cache.read_text())
        else:
            insp_r = run_real(["inspect", str(film_dir)], strip_wrapper=True)
            insp_data = json.loads(insp_r.stdout) if insp_r.returncode == 0 else None
        key = sha256_file(film_mp4)
        state = {
            "manifest": cur_manifest,
            "sentences": {
                p.name: parse_sentences(p) for p in sorted(film_dir.glob("ch*.txt"))
            },
            "inspect": insp_data,
        }
        (STATE_DIR / f"{key}.json").write_text(json.dumps(state))
        return 0

    # Incremental build: compare against saved base state
    base_key = sha256_file(film_mp4)
    state_path = STATE_DIR / f"{base_key}.json"
    if not state_path.is_file():
        # Unknown prior build: fall back to real render
        r = run_real(sys.argv[1:])
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        return r.returncode

    state = json.loads(state_path.read_text())
    is_noop = (cur_manifest == state["manifest"])

    # Note: check.py runs one internal noop_ref probe right after base build before
    # the timed incremental reps; use a counter file only when VE_WRAPPER_LOG is set
    # and the film dir is NOT a noop_ref probe (or distinguish via rep counter).
    counter_path = STATE_DIR / "inc_counter.txt"
    call_idx = int(counter_path.read_text()) if counter_path.is_file() else 0
    counter_path.write_text(str(call_idx + 1))

    if is_noop:
        # call_idx == 0 is check.py's internal noop_ref measurement during base_cache setup.
        # Real timed repetitions of scenario l are call_idx >= 1 (rep0=1, rep1=2, rep2=3).
        if call_idx == 0:
            return 0

        if FAULT == "unlogged_costly_step":
            # Run a real ffmpeg audio encode via PATH wrapper without logging anything or touching film_dir
            with tempfile.TemporaryDirectory() as td:
                subprocess.run(
                    [
                        "ffmpeg", "-v", "error", "-y",
                        "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                        "-t", "0.05", "-c:a", "aac", "-b:a", "96k",
                        "-f", "mp4", str(Path(td) / "sneak.m4a"),
                    ],
                    check=True,
                    capture_output=True,
                )
            return 0

        if FAULT == "cached_but_ran":
            # Write a new .cache/chapters entry while claiming cached:true in times.jsonl
            sneak = film_dir / ".cache" / "chapters" / "sneak_ran" / "pic.mp4"
            sneak.parent.mkdir(parents=True, exist_ok=True)
            sneak.write_bytes(b"hidden recomputation")
            with open(film_dir / "times.jsonl", "a") as f:
                f.write(json.dumps({"step": "ch1 frames", "cached": True, "start": 0.0, "end": 0.01}) + "\n")
            return 0

        if FAULT == "work_left_running":
            # Spawn a detached background child in the SAME process group that outlives render
            subprocess.Popen(
                ["sleep", "30"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
            return 0

        if FAULT == "one_of_three_reps_wrong":
            # Rep 0 (call_idx=1) and Rep 2 (call_idx=3) are spotless; ONLY middle Rep 1 (call_idx=2) misbehaves
            if call_idx == 2:
                fj = film_dir / "film.json"
                fj.write_text(fj.read_text() + " ")
            return 0

        if FAULT == "over_budget_sleeps":
            time.sleep(1.8)
            return 0

        return 0

    # Changed incremental build: produce exact real outputs (from prebuilt real render or scratch)
    with tempfile.TemporaryDirectory(prefix="ve-fake-scratch-") as td:
        scratch = Path(td) / "film"
        shutil.copytree(film_dir, scratch)
        if not restore_prebuilt(scratch, mkey):
            r = run_real(["render", str(scratch)], strip_wrapper=True)
            if r.returncode != 0:
                sys.stdout.write(r.stdout)
                sys.stderr.write(r.stderr)
                return r.returncode
        insp_cache = PREBUILT_DIR / f"{mkey}.inspect.json"
        if insp_cache.is_file():
            new_insp = json.loads(insp_cache.read_text())
        else:
            new_insp_r = run_real(["inspect", str(scratch)], strip_wrapper=True)
            new_insp = json.loads(new_insp_r.stdout)

        # Compute exact changed sentences and changed frame ranges for honest reporting
        old_sents = state["sentences"].get("ch1.txt", [])
        new_sents = parse_sentences(film_dir / "ch1.txt")
        old_set = set(old_sents)
        changed_sents = [i for i, s in enumerate(new_sents) if s not in old_set]

        old_hashes = state["inspect"]["chapters"][0]["svg_hashes"]
        new_hashes = new_insp["chapters"][0]["svg_hashes"]
        total_f = len(new_hashes)
        import difflib
        sm = difflib.SequenceMatcher(None, old_hashes, new_hashes, autojunk=False)
        nec = [j for tag, _i1, _i2, j1, j2 in sm.get_opcodes() if tag in ("insert", "replace") for j in range(j1, j2)]
        # Emit disjoint 60-frame segments that each contain at least one necessary frame
        segs: list[tuple[int, int]] = []
        nec_set = set(nec)
        for slo in range(0, total_f, 60):
            shi = min(total_f, slo + 60)
            if any(f in nec_set for f in range(slo, shi)):
                segs.append((slo, shi))

        # Copy updated outputs & permitted cache entries into film_dir (unless fault keeps MP4 stale)
        if FAULT == "stale_chapter_mp4":
            # Keep ch1.mp4 stale while updating film.mp4, film.json, sfx.wav
            for name in ("film.mp4", "film.json", "sfx.wav"):
                if (scratch / name).is_file():
                    shutil.copy2(scratch / name, film_dir / name)
        elif FAULT == "inspect_right_mp4_stale":
            # Update film.json so text/inspect match clean, but keep BOTH ch1.mp4 and film.mp4 stale
            if (scratch / "film.json").is_file():
                shutil.copy2(scratch / "film.json", film_dir / "film.json")
        else:
            for name in ("ch1.mp4", "film.mp4", "film.json", "sfx.wav"):
                if (scratch / name).is_file():
                    shutil.copy2(scratch / name, film_dir / name)

        if FAULT == "network_call_attempted":
            try:
                urllib.request.urlopen("http://api.elevenlabs.io/v1/probe", timeout=5)
            except Exception:
                pass

        # Copy only newly created voice/chapter cache entries and ch1.from pointer
        if changed_sents and (scratch / ".cache" / "voice").is_dir():
            dst_v = film_dir / ".cache" / "voice"
            dst_v.mkdir(parents=True, exist_ok=True)
            for p in (scratch / ".cache" / "voice").glob("*.npz"):
                if not (dst_v / p.name).exists():
                    shutil.copy2(p, dst_v / p.name)
        if (scratch / ".cache" / "ch1.from").is_file():
            shutil.copy2(scratch / ".cache" / "ch1.from", film_dir / ".cache" / "ch1.from")
        if (scratch / ".cache" / "chapters").is_dir():
            dst_c = film_dir / ".cache" / "chapters"
            for d in (scratch / ".cache" / "chapters").iterdir():
                if d.is_dir() and not (dst_c / d.name).exists():
                    shutil.copytree(d, dst_c / d.name)

        # Append honest (or faulted) times.jsonl records
        report_ranges = [[0, total_f]] if FAULT == "wrong_frame_ranges" else [[a, b] for a, b in segs]
        recs = []
        if changed_sents:
            recs.append({"step": "ch1 speak", "sentences": changed_sents, "reason": "text changed", "start": 0.0, "end": 0.1})
        recs.append({"step": "ch1 stage", "reason": "input changed", "start": 0.1, "end": 0.15})
        if report_ranges:
            recs.append({
                "step": "ch1 frames",
                "frame_ranges": report_ranges,
                "unit_frames": 60,
                "reason": "svg changed",
                "start": 0.15,
                "end": 0.25,
            })
        recs.append({"step": "ch1 audio", "reason": "sound changed", "start": 0.15, "end": 0.25})
        recs.append({"step": "ch1 file", "reason": "chapter updated", "start": 0.25, "end": 0.28})
        recs.append({"step": "film", "reason": "film updated", "start": 0.28, "end": 0.30})
        with open(film_dir / "times.jsonl", "a") as f:
            for rec in recs:
                f.write(json.dumps(rec) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def _make_fake_checkout(dst: Path, prebuilt_dir: Path, fault: str | None = None) -> Path:
    """Create a minimal wrapper checkout whose bin/film delegates to the real tool + optional single fault."""
    bin_path = dst / "visually-explain" / "bin" / "film"
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    state_dir = dst / ".fake_state"
    code = (
        _FAKE_FILM_SCRIPT
        .replace("__REAL_FILM__", repr(str(REAL_BIN_FILM)))
        .replace("__STATE_DIR__", repr(str(state_dir)))
        .replace("__PREBUILT_DIR__", repr(str(prebuilt_dir)))
        .replace("__FAULT__", repr(fault))
    )
    bin_path.write_text(code)
    bin_path.chmod(0o755)
    return dst


def _prebuild_real_state(src_dir: Path, prebuilt_root: Path, runner: check.ToolRunner,
                         extra_env: dict[str, str] | None = None) -> None:
    """Render one fixture state once with the real bin/film and store it keyed by input manifest."""
    import hashlib
    m: dict[str, str] = {}
    for name in ("plan.txt", "voice.txt", "request.txt"):
        p = src_dir / name
        if p.is_file():
            m[name] = check._sha256_file(p)
    for p in sorted(src_dir.glob("ch*.txt")):
        m[p.name] = check._sha256_file(p)
    if (src_dir / "cast").is_dir():
        for p in sorted((src_dir / "cast").rglob("*")):
            if p.is_file():
                m[p.relative_to(src_dir).as_posix()] = check._sha256_file(p)
    mkey = hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()[:16]
    dst = prebuilt_root / mkey
    if dst.is_dir():
        return
    import shutil
    shutil.copytree(src_dir, dst)
    runner.render(dst, extra_env=extra_env)
    insp = runner.inspect(dst, extra_env=extra_env)
    (prebuilt_root / f"{mkey}.inspect.json").write_text(json.dumps(insp))


def _run_check(
    tool_dir: Path,
    only: str,
    json_out: Path,
    *,
    repeat: int = 1,
    unit: str = "sentence",
    load_gate: float = 999.0,
    budget: str = "nothing=1.0,one_word=4.0,pose=3.0",
) -> tuple[int, dict, str, str]:
    cmd = [
        sys.executable,
        str(HERE / "check.py"),
        "--tool", str(tool_dir),
        "--film", str(FIGURE_FIXTURE),
        "--only", only,
        "--unit", unit,
        "--repeat", str(repeat),
        "--load-gate", str(load_gate),
        "--budget", budget,
        "--no-nix-wrap",
        "--skip-make-check",
        "--json", str(json_out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if not json_out.is_file():
        raise AssertionError(
            f"check.py did not write {json_out} (rc={proc.returncode}):\n"
            f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
        )
    data = json.loads(json_out.read_text())
    return proc.returncode, data, proc.stdout, proc.stderr


class TestRewriteProofFaults(unittest.TestCase):
    """Proves a clean baseline passes (exit 0) and each of 11 isolated faults is caught by its own check."""

    @classmethod
    def setUpClass(cls) -> None:
        import shutil
        cls._tmp = tempfile.TemporaryDirectory(prefix="ve-fault-tests-")
        cls.work = Path(cls._tmp.name)
        cls.prebuilt = cls.work / "prebuilt"
        cls.prebuilt.mkdir()
        env_dir = cls.work / "pb_env"
        runner = check.ToolRunner(check.DEFAULT_TOOL, env_override=check._make_isolated_env(env_dir))
        try:
            # Prebuild real figure base and scenario-a edited state once
            _prebuild_real_state(FIGURE_FIXTURE, cls.prebuilt, runner)
            scs_a = check._build_scenarios(
                FIGURE_FIXTURE, check.FIXTURES / "five-chapter-screen", FIGURE_FIXTURE,
                check.DEFAULT_ELEVEN_CACHE, None, only={"a"},
            )
            a_dir = cls.work / "pb_a"
            shutil.copytree(FIGURE_FIXTURE, a_dir)
            scs_a[0]["apply"](a_dir)
            _prebuild_real_state(a_dir, cls.prebuilt, runner)
            # Prebuild real ElevenLabs y base + y deleted state once if cache is present
            if check.DEFAULT_ELEVEN_CACHE.is_dir():
                scs_y = check._build_scenarios(
                    FIGURE_FIXTURE, check.FIXTURES / "five-chapter-screen", FIGURE_FIXTURE,
                    check.DEFAULT_ELEVEN_CACHE, None, only={"y"},
                )
                with check._RefusingProxy() as proxy:
                    y_base = cls.work / "pb_y_base"
                    shutil.copytree(FIGURE_FIXTURE, y_base)
                    scs_y[0]["setup_base"](y_base)
                    _prebuild_real_state(y_base, cls.prebuilt, runner, extra_env=proxy.env())
                    y_del = cls.work / "pb_y_del"
                    shutil.copytree(y_base, y_del)
                    scs_y[0]["apply"](y_del)
                    _prebuild_real_state(y_del, cls.prebuilt, runner, extra_env=proxy.env())
        finally:
            check._cleanup_isolated_env(env_dir)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _checkout(self, name: str, fault: str | None = None) -> Path:
        return _make_fake_checkout(self.work / f"tool_{name}", self.prebuilt, fault=fault)

    def test_00_honest_baselines_pass_with_exit_zero(self) -> None:
        """Honest wrapper checkout passes check.py with exit 0 on l (no-op) and a (one-word edit)."""
        tool_l = self._checkout("base_l", fault=None)
        rc_l, data_l, out_l, _ = _run_check(tool_l, "l", self.work / "base_l.json")
        self.assertEqual(rc_l, 0, f"honest baseline l should exit 0:\n{out_l}\n{data_l['scenarios'][0]}")

        tool_a = self._checkout("base_a", fault=None)
        rc_a, data_a, out_a, _ = _run_check(tool_a, "a", self.work / "base_a.json")
        self.assertEqual(rc_a, 0, f"honest baseline a should exit 0:\n{out_a}\n{data_a['scenarios'][0]}")

    def test_fault_01_stale_chapter_mp4_kept(self) -> None:
        tool = self._checkout("f01", fault="stale_chapter_mp4")
        rc, data, _, _ = _run_check(tool, "a", self.work / "f01.json")
        sc = data["scenarios"][0]
        self.assertNotEqual(rc, 0)
        self.assertFalse(sc["consistent"])
        self.assertTrue(sc["chapter_minimal"], f"expected only consistency check to fail: {sc}")
        self.assertTrue(sc["sentence_minimal"], f"expected only consistency check to fail: {sc}")
        self.assertIn("ch1.mp4", sc["first_diff"])

    def test_fault_02_costly_step_run_not_logged(self) -> None:
        tool = self._checkout("f02", fault="unlogged_costly_step")
        rc, data, _, _ = _run_check(tool, "l", self.work / "f02.json")
        sc = data["scenarios"][0]
        self.assertNotEqual(rc, 0)
        self.assertTrue(sc["consistent"])
        self.assertFalse(sc["chapter_minimal"])
        self.assertEqual(sc["unexpected_steps"], [], "times.jsonl had no unexpected steps; wrapper must catch it")
        self.assertTrue(
            any("ffmpeg audio encode" in e or "hidden audio encode" in e for e in sc["evidence_failures"]),
            sc["evidence_failures"],
        )

    def test_fault_03_step_logged_cached_that_ran(self) -> None:
        tool = self._checkout("f03", fault="cached_but_ran")
        rc, data, _, _ = _run_check(tool, "l", self.work / "f03.json")
        sc = data["scenarios"][0]
        self.assertNotEqual(rc, 0)
        self.assertTrue(sc["consistent"])
        self.assertFalse(sc["chapter_minimal"])
        self.assertEqual(sc["unexpected_steps"], [], "step claimed cached=true; cache snapshot must catch it")
        self.assertTrue(
            any("unpermitted chapter/media cache mutation" in e for e in sc["evidence_failures"]),
            sc["evidence_failures"],
        )

    def test_fault_04_wrong_frame_ranges_reported(self) -> None:
        tool = self._checkout("f04", fault="wrong_frame_ranges")
        rc, data, _, _ = _run_check(tool, "a", self.work / "f04.json", unit="sentence")
        sc = data["scenarios"][0]
        self.assertNotEqual(rc, 0)
        self.assertTrue(sc["consistent"])
        self.assertTrue(sc["chapter_minimal"], "chapter-level checks should still pass")
        self.assertFalse(sc["sentence_minimal"])
        self.assertTrue(
            "of length " in sc["sentence_reason"] or "drew " in sc["sentence_reason"],
            sc["sentence_reason"],
        )

    def test_fault_05_inspect_empty(self) -> None:
        tool = self._checkout("f05", fault="inspect_empty")
        rc, data, _, _ = _run_check(tool, "l", self.work / "f05.json")
        sc = data["scenarios"][0]
        self.assertNotEqual(rc, 0)
        self.assertFalse(sc["consistent"])
        self.assertFalse(sc["chapter_minimal"])
        self.assertIn("inspect returned 0 chapters", sc["first_diff"])

    def test_fault_06_inspect_right_but_mp4_stale(self) -> None:
        tool = self._checkout("f06", fault="inspect_right_mp4_stale")
        rc, data, _, _ = _run_check(tool, "a", self.work / "f06.json")
        sc = data["scenarios"][0]
        self.assertNotEqual(rc, 0)
        self.assertFalse(sc["consistent"])
        self.assertTrue(sc["inspect_supported"], "inspect itself was valid and matched clean")
        self.assertTrue(sc["chapter_minimal"])
        self.assertIn("ch1.mp4", sc["first_diff"])

    def test_fault_07_work_left_running_after_exit(self) -> None:
        tool = self._checkout("f07", fault="work_left_running")
        rc, data, _, _ = _run_check(tool, "l", self.work / "f07.json")
        sc = data["scenarios"][0]
        self.assertNotEqual(rc, 0)
        self.assertTrue(
            any("stray process(es) left running" in e for e in sc["evidence_failures"]),
            sc["evidence_failures"],
        )

    def test_fault_08_network_call_attempted(self) -> None:
        if not check.DEFAULT_ELEVEN_CACHE.is_dir():
            self.skipTest(f"kept ElevenLabs cache unavailable at {check.DEFAULT_ELEVEN_CACHE}")
        tool = self._checkout("f08", fault="network_call_attempted")
        rc, data, _, _ = _run_check(tool, "y", self.work / "f08.json")
        sc = data["scenarios"][0]
        self.assertNotEqual(rc, 0)
        self.assertTrue(
            any("attempted network call(s) via proxy" in e for e in sc["evidence_failures"]),
            sc["evidence_failures"],
        )

    def test_fault_09_one_of_three_reps_wrong(self) -> None:
        tool = self._checkout("f09", fault="one_of_three_reps_wrong")
        rc, data, _, _ = _run_check(tool, "l", self.work / "f09.json", repeat=3)
        sc = data["scenarios"][0]
        self.assertNotEqual(rc, 0)
        self.assertFalse(sc["consistent"])
        self.assertIn("rep1:", sc["first_diff"], f"middle repetition (rep1) must be caught: {sc['first_diff']}")

    def test_fault_10_over_budget_sleeps(self) -> None:
        tool = self._checkout("f10", fault="over_budget_sleeps")
        rc, data, _, _ = _run_check(tool, "l", self.work / "f10.json", budget="nothing=1.0,one_word=4.0,pose=3.0")
        sc = data["scenarios"][0]
        self.assertNotEqual(rc, 0)
        self.assertTrue(sc["consistent"])
        self.assertTrue(sc["chapter_minimal"])
        self.assertTrue(sc["sentence_minimal"])
        self.assertFalse(sc["time_ok"])
        self.assertIn("over budget", sc["time_status"])

    def test_fault_11_load_gate_refuses_high_load(self) -> None:
        tool = self._checkout("f11", fault=None)
        rc, data, _, _ = _run_check(tool, "l", self.work / "f11.json", load_gate=0.0)
        sc = data["scenarios"][0]
        self.assertNotEqual(rc, 0)
        self.assertTrue(sc["consistent"])
        self.assertTrue(sc["chapter_minimal"])
        self.assertTrue(sc["sentence_minimal"])
        self.assertFalse(sc["time_ok"])
        self.assertTrue(sc["time_status"].startswith("not timed: load "), sc["time_status"])

    def test_12_mutation_table_references_valid_tests(self) -> None:
        """Every entry in MUTATION_TABLE names an actual fault test method and all unit predicates flip on mutation."""
        for check_name, test_name, location in MUTATION_TABLE:
            self.assertTrue(
                hasattr(self, test_name),
                f"mutation table check {check_name!r} ({location}) references missing test {test_name!r}",
            )
        import test_unit
        t = test_unit.TestDedicatedFaultsAndMutationTable("test_real_predicate_mutation_table_flips_every_fault")
        t.test_real_predicate_mutation_table_flips_every_fault()


if __name__ == "__main__":
    t0 = time.monotonic()
    runner = unittest.TextTestRunner(verbosity=2)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestRewriteProofFaults)
    res = runner.run(suite)
    print(f"elapsed={time.monotonic() - t0:.2f}s loadavg={tuple(round(x, 2) for x in os.getloadavg())}")
    sys.exit(0 if res.wasSuccessful() else 1)
