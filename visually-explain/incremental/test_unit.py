#!/usr/bin/env python3
"""Fast unit tests for incremental/check.py exit predicates, schema validators, and Rule 1."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check  # noqa: E402


def _make_derived(
    *,
    spoken: dict[int, list[int]] | None = None,
    sent_counts: dict[int, int] | None = None,
    nec_frames: dict[int, list[int]] | None = None,
    total_frames: dict[int, int] | None = None,
    sound_changed: list[int] | None = None,
    audio_packets: dict[int, int] | None = None,
    file_changed: list[int] | None = None,
    film_changed: bool = False,
    film_mp4_changed: bool | None = None,
    film_json_changed: bool | None = None,
    sfx_wav_changed: bool | None = None,
    cheap: frozenset[str] = frozenset(),
) -> check.DerivedPermission:
    spoken = spoken or {}
    nec_frames = nec_frames or {}
    runs = {k: check._contiguous_runs(v) for k, v in nec_frames.items() if v}
    sound_changed = sound_changed or []
    file_changed = file_changed or []
    f_mp4 = film_changed if film_mp4_changed is None else film_mp4_changed
    f_json = film_changed if film_json_changed is None else film_json_changed
    f_sfx = film_changed if sfx_wav_changed is None else sfx_wav_changed
    costly: set[str] = set()
    cheap_set = set(cheap)
    for n in spoken:
        costly.add(f"ch{n} speak")
    for n in nec_frames:
        if nec_frames[n]:
            costly.add(f"ch{n} frames")
    for n in sound_changed:
        costly.add(f"ch{n} audio")
    for n in file_changed:
        costly.add(f"ch{n} file")
    if f_mp4 or f_sfx:
        costly.add("film")
    elif f_json:
        cheap_set.add("film")
    return check.DerivedPermission(
        spoken_sentences=spoken,
        chapter_sentence_counts=sent_counts or {1: 10},
        necessary_frames=nec_frames,
        frame_runs=runs,
        chapter_total_frames=total_frames or {1: 600},
        frame_diff_source={k: "svg" for k in nec_frames},
        sound_changed=sound_changed,
        file_changed=file_changed,
        film_changed=(f_mp4 or f_json or f_sfx),
        permitted_costly=frozenset(costly),
        permitted_cheap=frozenset(cheap_set),
        summary="test",
        chapter_audio_packets=audio_packets if audio_packets is not None else {n: 100 for n in sound_changed},
        film_mp4_changed=f_mp4,
        film_json_changed=f_json,
        sfx_wav_changed=f_sfx,
    )


def _make_result(
    sc_id: str = "a",
    chapter_minimal: bool = True,
    sentence_minimal: bool = True,
    consistent: bool = True,
    wall_seconds: float = 1.0,
) -> check.ScenarioResult:
    exp = check.Expectation("", "", frozenset())
    return check.ScenarioResult(
        id=sc_id,
        name="test",
        fixture="five-chapter",
        variant="v",
        expectation=exp,
        derived=_make_derived(),
        ran_steps=[],
        ran_build_steps=[],
        duplicate_steps=[],
        unexpected_steps=[],
        missing_steps=[],
        unobservable=[],
        chapter_minimal=chapter_minimal,
        sentence_minimal=sentence_minimal,
        sentence_reason="ok" if sentence_minimal else "fail",
        consistent=consistent,
        first_diff="none" if consistent else "diff",
        mp4_untouched=True,
        differs_from_base=False,
        inspect_supported=True,
        wall_seconds=wall_seconds,
        all_wall_seconds=[wall_seconds],
        loadavg=(1.0, 1.0, 1.0),
        critical_path="(none)",
    )


class TestExitVerdict(unittest.TestCase):
    def test_sentence_unit_fails_when_sentence_minimal_false(self) -> None:
        r = _make_result(chapter_minimal=True, sentence_minimal=False, consistent=True)
        code, line = check.exit_verdict([r], unit="sentence")
        self.assertEqual(code, 1)
        self.assertIn("incremental (sentence): 0 of 1 scenarios minimal", line)

    def test_chapter_unit_passes_when_only_chapter_minimal_true(self) -> None:
        r = _make_result(chapter_minimal=True, sentence_minimal=False, consistent=True)
        code, line = check.exit_verdict([r], unit="chapter")
        self.assertEqual(code, 0)
        self.assertIn("incremental (chapter): 1 of 1 scenarios minimal", line)

    def test_sentence_unit_passes_when_all_true(self) -> None:
        r = _make_result(chapter_minimal=True, sentence_minimal=True, consistent=True)
        code, line = check.exit_verdict([r], unit="sentence")
        self.assertEqual(code, 0)
        self.assertIn("incremental (sentence): 1 of 1 scenarios minimal", line)

    def test_fails_when_inconsistent(self) -> None:
        r = _make_result(chapter_minimal=True, sentence_minimal=True, consistent=False)
        code, _ = check.exit_verdict([r], unit="sentence")
        self.assertEqual(code, 1)

    def test_fails_when_against_unequal(self) -> None:
        r = _make_result(chapter_minimal=True, sentence_minimal=True, consistent=True)
        code, line = check.exit_verdict([r], unit="sentence", against_pairs=[(r, r, False, "diff", True)])
        self.assertEqual(code, 1)
        self.assertIn("against equal: 0 of 1", line)

    def test_fails_when_make_check_fails(self) -> None:
        r = _make_result(chapter_minimal=True, sentence_minimal=True, consistent=True)
        code, line = check.exit_verdict([r], unit="sentence", make_check_summary="FAIL", make_check_passed=False)
        self.assertEqual(code, 1)
        self.assertIn("make_check: FAIL", line)

    def test_fails_on_empty_results(self) -> None:
        code, _ = check.exit_verdict([], unit="sentence")
        self.assertEqual(code, 1)

    def test_unavailable_counts_as_not_passed(self) -> None:
        r_ok = _make_result(sc_id="a", chapter_minimal=True, sentence_minimal=True, consistent=True)
        r_unavail = _make_result(sc_id="k", chapter_minimal=False, sentence_minimal=False, consistent=False)
        r_unavail.unavailable = "missing elevenlabs cache"
        code, line = check.exit_verdict([r_ok, r_unavail], unit="sentence")
        self.assertEqual(code, 1)
        self.assertIn("unavailable: 1", line)

    def test_over_budget_and_not_timed_fail_verdict(self) -> None:
        r_over = _make_result(sc_id="a", chapter_minimal=True, sentence_minimal=True, consistent=True, wall_seconds=3.5)
        r_over.time_ok = False
        r_over.time_status = "over budget: 3.50s > 2.00s"
        code, line = check.exit_verdict([r_over], unit="sentence")
        self.assertEqual(code, 1)
        self.assertIn("over budget: 1", line)

        r_load = _make_result(sc_id="l", chapter_minimal=True, sentence_minimal=True, consistent=True, wall_seconds=0.8)
        r_load.time_ok = False
        r_load.time_status = "not timed: load 12.34"
        code2, line2 = check.exit_verdict([r_load], unit="sentence")
        self.assertEqual(code2, 1)
        self.assertIn("not timed: 1", line2)


class TestTimeBudgetAndProcessGroup(unittest.TestCase):
    def test_budget_rules_and_load_gate(self) -> None:
        b_ch = check._parse_budget(None, unit="chapter")
        b_sent = check._parse_budget(None, unit="sentence")
        self.assertEqual(b_ch, {"nothing": 1.0, "one_word": 6.5, "pose": 5.0})
        self.assertEqual(b_sent, {"nothing": 1.0, "one_word": 4.0, "pose": 3.0})

        d_one = _make_derived(spoken={3: [0]}, file_changed=[3], film_changed=True)
        d_pose = _make_derived(nec_frames={3: [10]}, file_changed=[3], film_changed=True)
        d_none = _make_derived()

        ok, st, lim = check._evaluate_time_budget("a", 5, d_one, 6.4, [2.0], 0.5, b_ch)
        self.assertTrue(ok, st)
        self.assertEqual(lim, 6.5)
        ok, st, lim = check._evaluate_time_budget("a", 5, d_one, 6.6, [2.0], 0.5, b_ch)
        self.assertFalse(ok)
        self.assertIn("over budget", st)

        ok, st, lim = check._evaluate_time_budget("a", 5, d_one, 3.9, [2.0], 0.5, b_sent)
        self.assertTrue(ok, st)
        self.assertEqual(lim, 4.0)
        ok, st, lim = check._evaluate_time_budget("a", 5, d_one, 4.1, [2.0], 0.5, b_sent)
        self.assertFalse(ok)
        self.assertIn("over budget", st)

        ok, st, lim = check._evaluate_time_budget("d", 5, d_pose, 4.9, [1.0], 0.5, b_ch)
        self.assertTrue(ok, st)
        self.assertEqual(lim, 5.0)
        ok, st, lim = check._evaluate_time_budget("d", 5, d_pose, 3.1, [1.0], 0.5, b_sent)
        self.assertFalse(ok)
        self.assertEqual(lim, 3.0)

        ok, st, lim = check._evaluate_time_budget("l", 5, d_none, 0.99, [1.0], 0.99, b_sent)
        self.assertTrue(ok, st)
        self.assertEqual(lim, 1.0)
        ok, st, lim = check._evaluate_time_budget("g", 5, d_none, 1.05, [1.0], 0.6, b_sent)
        self.assertFalse(ok)
        self.assertEqual(lim, 1.0)
        self.assertIn("over budget", st)

        # Unbudgeted scenario
        ok, st, lim = check._evaluate_time_budget("f", 5, d_pose, 25.0, [1.0], 0.5, b_ch)
        self.assertTrue(ok, st)
        self.assertIsNone(lim)

        # Load gate refuses high load on budgeted scenarios
        ok, st, lim = check._evaluate_time_budget("l", 5, d_none, 0.5, [8.5], 0.5, b_sent)
        self.assertFalse(ok)
        self.assertEqual(st, "not timed: load 8.50")
        self.assertEqual(lim, 1.0)

        # Table prints budget beside wall time
        r = _make_result(sc_id="a", wall_seconds=3.5)
        r.budget_seconds = 6.5
        tbl = check._format_table([r])
        self.assertIn("<=6.50", tbl)

    def test_stray_pgrp_detects_surviving_child(self) -> None:
        import os
        import signal
        import subprocess
        p = subprocess.Popen(["sleep", "30"], start_new_session=True)
        try:
            strays = check._stray_pgrp_processes(p.pid)
            self.assertTrue(any(pid == p.pid for pid, _ in strays), strays)
        finally:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait(timeout=5)


class TestMakeCheckHelpers(unittest.TestCase):
    def test_load_delays_from_real_times_jsonl(self) -> None:
        import make_check
        delays = make_check.load_delays_from_times_jsonl(make_check.DEFAULT_DELAYS)
        self.assertIn("plan", delays)
        self.assertIn("ch1 write", delays)
        self.assertIn("draw model", delays)
        self.assertGreater(delays["plan"][1] - delays["plan"][0], 30.0)

    def test_timing_regression_threshold(self) -> None:
        import make_check
        # Within 5% (slower by 0.6s on 60s = +1.0%): PASS
        ok, _ = make_check.check_timing_regression(60.6, 120.0, 60.0, 120.0)
        self.assertTrue(ok)
        # Within 0.5s (slower by 0.4s on 5s = +8.0%): PASS
        ok2, _ = make_check.check_timing_regression(5.4, 120.0, 5.0, 120.0)
        self.assertTrue(ok2)
        # Both >5% AND >0.5s slower on ch1_file: FAIL
        ok3, msg3 = make_check.check_timing_regression(64.0, 120.0, 60.0, 120.0)
        self.assertFalse(ok3)
        self.assertIn("ch1_file slower", msg3)
        # Both >5% AND >0.5s slower on film: FAIL
        ok4, msg4 = make_check.check_timing_regression(60.0, 130.0, 60.0, 120.0)
        self.assertFalse(ok4)
        self.assertIn("film slower", msg4)

    def test_fake_claude_streams_plan_chapter_and_drawing(self) -> None:
        import json
        import os
        import subprocess
        import tempfile
        import make_check

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            fbin = td / "bin"
            cpath = make_check._create_fake_claude(fbin)
            cfg = td / "cfg.json"
            cfg.write_text(json.dumps({
                "src": str(make_check.SCREEN_FIXTURE),
                "delays": make_check.load_delays_from_times_jsonl(make_check.DEFAULT_DELAYS),
                "delay_scale": 0.0,
            }))
            env = dict(os.environ, VE_FAKE_CLAUDE_CFG=str(cfg))
            prompts = [
                "You write the plan for a narrated explainer film of 5 minute(s)...",
                "You write chapter 1 of a narrated explainer film in 5 chapter(s)...",
                "Draw this cast member.\nBrief: model: a language model.",
            ]
            stdin_data = "".join(
                json.dumps({"type": "user", "message": {"role": "user", "content": p}}) + "\n"
                for p in prompts
            )
            proc = subprocess.run(
                [str(cpath), "-p", "--input-format", "stream-json", "--output-format", "stream-json"],
                input=stdin_data, env=env, capture_output=True, text=True, check=True, timeout=15,
            )
            events = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
            results = [e for e in events if e.get("type") == "result"]
            self.assertEqual(len(results), 3)
            self.assertTrue(all(r.get("is_error") is False for r in results))
            deltas = "".join(
                e["event"]["delta"]["text"]
                for e in events
                if e.get("type") == "stream_event"
            )
            self.assertIn("T How the visually-explain codebase works", deltas)
            self.assertIn("B ", deltas)
            self.assertNotIn("# drawn for: ", deltas)

    def test_missing_baseline_resolves_none_and_fails(self) -> None:
        import tempfile
        import make_check

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            bad_against = td / "no_such_checkout"
            bpath, _, note = make_check._resolve_baseline(check.DEFAULT_TOOL, bad_against, td)
            self.assertIsNone(bpath)
            self.assertIn("missing bin/film", note)

    def test_probe_usable_chapter_rejects_missing_and_corrupt(self) -> None:
        import tempfile
        import make_check

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            self.assertFalse(make_check._probe_usable_chapter(["ffprobe"], td / "ch1.mp4"))
            bad = td / "bad.mp4"
            bad.write_bytes(b"not an mp4")
            self.assertFalse(make_check._probe_usable_chapter(["ffprobe"], bad))


class TestRecordSchemaValidation(unittest.TestCase):
    def test_sentences_valid(self) -> None:
        vals, err = check._validate_sentences_record([0, 3, 9], 10)
        self.assertIsNone(err)
        self.assertEqual(vals, [0, 3, 9])

    def test_sentences_rejects_bad_inputs(self) -> None:
        for bad in (None, "0", [], [True], [1.0], [-1], [10], [2, 2], [3, 1]):
            vals, err = check._validate_sentences_record(bad, 10)
            self.assertIsNone(vals, f"should reject {bad!r}")
            self.assertIsNotNone(err, f"should report error for {bad!r}")

    def test_frame_ranges_valid(self) -> None:
        vals, err = check._validate_frame_ranges_record([[0, 60], [60, 120], [240, 300]], 600)
        self.assertIsNone(err)
        self.assertEqual(vals, [(0, 60), (60, 120), (240, 300)])

    def test_frame_ranges_rejects_bad_inputs(self) -> None:
        bad_cases = (
            None,
            "anything",
            [],
            [[0]],
            [[0, 60, 120]],
            [[False, 60]],
            [[0, 60.0]],
            [[-1, 60]],
            [[60, 60]],
            [[61, 60]],
            [[540, 601]],
            [[60, 120], [0, 60]],
            [[0, 60], [0, 60]],
            [[0, 65], [60, 120]],
        )
        for bad in bad_cases:
            vals, err = check._validate_frame_ranges_record(bad, 600)
            self.assertIsNone(vals, f"should reject {bad!r}")
            self.assertIsNotNone(err, f"should report error for {bad!r}")


class TestDerivedMinimalityRules(unittest.TestCase):
    def test_frame_rounding_within_two_units_passes(self) -> None:
        derived = _make_derived(
            nec_frames={1: list(range(70, 110))},
            total_frames={1: 600},
            file_changed=[1],
            film_changed=True,
            cheap=frozenset({"ch1 stage"}),
        )
        recs = [
            {"step": "ch1 stage"},
            {"step": "ch1 frames", "frame_ranges": [[60, 120]], "unit_frames": 60},
            {"step": "ch1 file"},
            {"step": "film"},
        ]
        _, _, _, _, _, _, ch_min, s_min, reason = check._evaluate_minimality(recs, derived, {}, {}, 1)
        self.assertTrue(ch_min, reason)
        self.assertTrue(s_min, reason)

    def test_frame_overdraw_fails_sentence_minimality(self) -> None:
        derived = _make_derived(
            nec_frames={1: list(range(70, 110))},
            total_frames={1: 600},
            file_changed=[1],
            film_changed=True,
            cheap=frozenset({"ch1 stage"}),
        )
        recs = [
            {"step": "ch1 stage"},
            {"step": "ch1 frames", "frame_ranges": [[0, 600]], "unit_frames": 60},
            {"step": "ch1 file"},
            {"step": "film"},
        ]
        _, _, _, _, _, _, ch_min, s_min, reason = check._evaluate_minimality(recs, derived, {}, {}, 1)
        self.assertTrue(ch_min)
        self.assertFalse(s_min)
        self.assertIn("drew 600 frames > permitted", reason)

    def test_missing_records_fail_sentence_minimality(self) -> None:
        derived = _make_derived(
            spoken={1: [2]},
            nec_frames={1: list(range(70, 110))},
            total_frames={1: 600},
            file_changed=[1],
            film_changed=True,
            cheap=frozenset({"ch1 stage"}),
        )
        recs = [
            {"step": "ch1 speak"},
            {"step": "ch1 frames"},
            {"step": "ch1 file"},
            {"step": "film"},
        ]
        _, _, _, _, _, _, ch_min, s_min, reason = check._evaluate_minimality(recs, derived, {}, {}, 1)
        self.assertTrue(ch_min)
        self.assertFalse(s_min)
        self.assertIn("missing sentences record", reason)
        self.assertIn("missing frame_ranges/segments record", reason)

    def test_restoring_kept_film_without_join_passes(self) -> None:
        derived = _make_derived(file_changed=[1], film_changed=True)
        recs = []  # restored from cache without running ch1 file or film join
        _, _, _, _, _, _, ch_min, s_min, reason = check._evaluate_minimality(recs, derived, {}, {}, 1)
        self.assertTrue(ch_min, reason)
        self.assertTrue(s_min, reason)

    def test_early_cutoff_cheap_stage_without_costly_passes(self) -> None:
        derived = _make_derived(cheap=frozenset({"look", "ch1 stage"}))
        snap = {"ch1.mp4": ("abc", 1, 1), "film.mp4": ("def", 1, 2)}
        recs = [{"step": "look"}, {"step": "ch1 stage"}]
        _, _, _, _, _, _, ch_min, s_min, reason = check._evaluate_minimality(recs, derived, snap, snap, 1)
        self.assertTrue(ch_min, reason)
        self.assertTrue(s_min, reason)

    def test_cached_true_with_nonempty_work_fails(self) -> None:
        derived = _make_derived(spoken={1: [0]})
        recs = [{"step": "ch1 speak", "cached": True, "sentences": [0]}]
        _, _, _, _, _, _, ch_min, s_min, reason = check._evaluate_minimality(recs, derived, {}, {}, 1)
        self.assertFalse(ch_min)
        self.assertFalse(s_min)
        self.assertIn("cached=true", reason)

    def test_no_slack_rule_rejects_empty_range_and_over_120_and_breaker_counterexample(self) -> None:
        # Breaker finding 10 counterexample: 1 necessary frame at 100, reporting [0, 221)
        derived = _make_derived(nec_frames={1: [100]}, total_frames={1: 600}, file_changed=[1], film_changed=True)
        errs = check._check_frame_ranges_against_derived(1, [(0, 221)], derived)
        self.assertTrue(any("of length 221 > max 120" in e for e in errs), errs)
        self.assertTrue(any("drew 221 frames > permitted 120" in e for e in errs), errs)

        # Range containing no necessary frame is rejected
        errs2 = check._check_frame_ranges_against_derived(1, [(0, 60), (60, 120)], derived)
        self.assertTrue(any("containing no necessary frame" in e for e in errs2), errs2)

        # Valid single <=120-frame range containing frame 100 passes
        errs3 = check._check_frame_ranges_against_derived(1, [(60, 120)], derived)
        self.assertEqual(errs3, [])

        # Exactly 120-frame range containing frame 100 passes (1 + 119 = 120)
        errs4 = check._check_frame_ranges_against_derived(1, [(0, 120)], derived)
        self.assertEqual(errs4, [])

        # Disjoint 60-frame segments covering two necessary frames pass
        derived2 = _make_derived(nec_frames={1: [10, 250]}, total_frames={1: 600}, file_changed=[1], film_changed=True)
        self.assertEqual(check._check_frame_ranges_against_derived(1, [(0, 60), (240, 300)], derived2), [])


class TestSequenceAlignmentAndCrossCheck(unittest.TestCase):
    def test_sequence_alignment_ignores_shifted_and_removed_frames(self) -> None:
        base = [f"f{i}" for i in range(100)]
        # Insert 5 new frames at index 10; remaining 90 frames merely shift in time
        clean_ins = base[:10] + [f"new{i}" for i in range(5)] + base[10:]
        self.assertEqual(check._align_necessary_frames(base, clean_ins), [10, 11, 12, 13, 14])

        # Pure truncation/removal permits 0 frames
        clean_del = base[:80]
        self.assertEqual(check._align_necessary_frames(base, clean_del), [])

        # Middle deletion permits 0 frames
        clean_mid_del = base[:30] + base[50:]
        self.assertEqual(check._align_necessary_frames(base, clean_mid_del), [])

        # Replacement permits only replaced indices
        clean_rep = base[:20] + ["x0", "x1"] + base[22:]
        self.assertEqual(check._align_necessary_frames(base, clean_rep), [20, 21])

    def test_cross_check_rejects_inflated_sound_and_over_10pct_identical_frames(self) -> None:
        base_insp = {
            "chapters": [{
                "chapter": 1,
                "frames": 100,
                "svg_hashes": [f"h{i:08d}" for i in range(100)],
                "sound_samples": 80000,
                "sound_sha256": "a" * 64,
                "fx_sha256": "b" * 64,
            }]
        }
        # Dishonest inspect claims sound changed while decoded audio md5 is identical
        clean_insp_bad_snd = {
            "chapters": [{
                "chapter": 1,
                "frames": 100,
                "svg_hashes": [f"h{i:08d}" for i in range(100)],
                "sound_samples": 80000,
                "sound_sha256": "c" * 64,
                "fx_sha256": "b" * 64,
            }]
        }
        base_dec = {"ch1.mp4": ([(str(i), f"p{i}") for i in range(100)], "MD5=sameaudio")}
        clean_dec = {"ch1.mp4": ([(str(i), f"p{i}") for i in range(100)], "MD5=sameaudio")}
        errs = check._cross_check_inspect_against_decoded(1, base_insp, clean_insp_bad_snd, base_dec, clean_dec)
        self.assertTrue(any("claimed sound changed" in e for e in errs), errs)

        # Dishonest inspect claims 20 frames changed, but 15 of them decode identically (75% > 10%)
        clean_svg_inflated = [f"h{i:08d}" for i in range(100)]
        for i in range(20):
            clean_svg_inflated[i] = f"fake{i:04d}"
        clean_insp_bad_vid = {
            "chapters": [{
                "chapter": 1,
                "frames": 100,
                "svg_hashes": clean_svg_inflated,
                "sound_samples": 80000,
                "sound_sha256": "a" * 64,
                "fx_sha256": "b" * 64,
            }]
        }
        clean_pix_5 = [(str(i), f"newp{i}" if i < 5 else f"p{i}") for i in range(100)]
        clean_dec_5 = {"ch1.mp4": (clean_pix_5, "MD5=sameaudio")}
        errs2 = check._cross_check_inspect_against_decoded(1, base_insp, clean_insp_bad_vid, base_dec, clean_dec_5)
        self.assertTrue(any("decode identically (>10%)" in e for e in errs2), errs2)

        # Honest inspect: 20 frames claimed changed, 18 decode differently, 2 decode identically (10% <= 10%): PASS
        clean_pix_18 = [(str(i), f"newp{i}" if i < 18 else f"p{i}") for i in range(100)]
        clean_dec_18 = {"ch1.mp4": (clean_pix_18, "MD5=sameaudio")}
        errs3 = check._cross_check_inspect_against_decoded(1, base_insp, clean_insp_bad_vid, base_dec, clean_dec_18)
        self.assertEqual(errs3, [])

    def test_invalid_base_evidence_is_error_not_default(self) -> None:
        errs = check._validate_base_clean_evidence(
            None, ["inspect failed"], [], {"chapters": []}, [], [], require_inspect=True,
        )
        self.assertTrue(any("base inspect failed" in e for e in errs), errs)
        errs2 = check._validate_base_clean_evidence(
            None, [], ["ch1.mp4: decode failed"], {"chapters": []}, [], [], require_inspect=True,
        )
        self.assertTrue(any("base inspect missing" in e for e in errs2), errs2)
        self.assertTrue(any("base ch1.mp4: decode failed" in e for e in errs2), errs2)


class TestExternalEvidence(unittest.TestCase):
    def test_times_append_only_detects_truncation_and_rewrite(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            tp = d / "times.jsonl"
            tp.write_text('{"step":"film"}\n')
            sz, sha = check._times_jsonl_prefix(d)
            # Appending succeeds
            with open(tp, "a") as f:
                f.write('{"step":"ch1 stage"}\n')
            ok, recs = check._check_times_append_only(d, sz, sha)
            self.assertTrue(ok)
            self.assertEqual([r["step"] for r in recs], ["ch1 stage"])
            # Truncation fails
            tp.write_text('{"step":"x"}\n')
            ok2, _ = check._check_times_append_only(d, sz, sha)
            self.assertFalse(ok2)
            # Same-length rewrite fails
            tp.write_text('{"step":"FAKE"}\n')
            ok3, _ = check._check_times_append_only(d, sz, sha)
            self.assertFalse(ok3)

    def test_folder_mutations_catches_unexplained_cache_writes(self) -> None:
        derived = _make_derived()  # nothing permitted
        before = {"ch1.mp4": ("a", 1, 100, 10), "film.mp4": ("b", 2, 100, 20)}
        after = {
            **before,
            ".cache/voice/deadbeef.npz": ("c", 3, 200, 50),
            ".cache/chapters/abc/pic.mp4": ("d", 4, 200, 50),
        }
        errs = check._check_folder_mutations(before, after, derived, 1)
        self.assertTrue(any("voice cache" in e for e in errs), errs)
        self.assertTrue(any("chapter/media cache" in e for e in errs), errs)

    def test_separate_film_artifact_permissions(self) -> None:
        # Only film.json changed (e.g. manifest/title); film.mp4 and sfx.wav did NOT change
        derived = _make_derived(film_mp4_changed=False, film_json_changed=True, sfx_wav_changed=False)
        self.assertEqual(derived.permitted_costly, frozenset())
        self.assertIn("film", derived.permitted_cheap)

        before = {
            "film.mp4": ("a", 1, 100, 1000),
            "film.json": ("b", 2, 100, 100),
            "sfx.wav": ("c", 3, 100, 500),
        }
        # Updating only film.json passes
        after_ok = {**before, "film.json": ("b2", 2, 200, 105)}
        self.assertEqual(check._check_folder_mutations(before, after_ok, derived, 1), [])

        # Rewriting film.mp4 or sfx.wav fails
        after_bad = {**before, "film.mp4": ("a2", 1, 200, 1000), "sfx.wav": ("c2", 3, 200, 500)}
        errs = check._check_folder_mutations(before, after_bad, derived, 1)
        self.assertTrue(any("rewrote unchanged output film.mp4" in e for e in errs), errs)
        self.assertTrue(any("rewrote unchanged output sfx.wav" in e for e in errs), errs)

        # Running ffmpeg join when only film.json changed fails
        ws = check.WrapperSummary(file_join_invocations=1)
        ch_errs, _, _ = check._check_wrapper_evidence(ws, derived, [{"step": "film"}])
        self.assertTrue(any("ffmpeg join invoked 1 times > permitted 0" in e for e in ch_errs), ch_errs)

    def test_duplicates_ignore_cached_and_bookkeeping_and_voice_index_allowed(self) -> None:
        # Two cached=true records for same step must NOT count as duplicates (finding 20)
        derived_none = _make_derived()
        recs_cached = [
            {"step": "ch1 frames", "cached": True},
            {"step": "ch1 frames", "cached": True},
        ]
        _, _, dups, _, _, _, ch_min, s_min, reason = check._evaluate_minimality(recs_cached, derived_none, {}, {}, 1)
        self.assertEqual(dups, [])
        self.assertTrue(ch_min, reason)
        self.assertTrue(s_min, reason)

        # Two non-cached runs of same step DO count as duplicates
        derived_sp = _make_derived(spoken={1: [0]})
        recs_dup = [
            {"step": "ch1 speak", "sentences": [0]},
            {"step": "ch1 speak", "sentences": [0]},
        ]
        _, _, dups2, _, _, _, ch_min2, _, _ = check._evaluate_minimality(recs_dup, derived_sp, {}, {}, 1)
        self.assertEqual(dups2, ["ch1 speak"])
        self.assertFalse(ch_min2)

        # Voice cache: 1 audio .npz + 1 index.json sidecar passes for 1 spoken sentence
        before = {"ch1.mp4": ("a", 1, 100, 10)}
        after_v = {
            **before,
            ".cache/voice/s0.npz": ("v1", 2, 200, 5000),
            ".cache/voice/index.json": ("idx", 3, 200, 128),
        }
        self.assertEqual(check._check_folder_mutations(before, after_v, derived_sp, 1), [])

        # Cheap bookkeeping files allowed on no-op, while per-entry cache meta.json fails
        after_bk = {
            **before,
            ".cache/lru.json": ("l1", 2, 200, 256),
            ".cache/frames/index.json": ("f1", 3, 200, 256),
        }
        self.assertEqual(check._check_folder_mutations(before, after_bk, derived_none, 1), [])

        after_entry_meta = {**before, ".cache/frames/deadbeef/meta.json": ("m1", 4, 200, 128)}
        errs_m = check._check_folder_mutations(before, after_entry_meta, derived_none, 1)
        self.assertTrue(any("unpermitted frame cache mutation" in e for e in errs_m), errs_m)

        # Sound cache write on frame-only edit is caught (ordering fix from finding 11)
        derived_frame_only = _make_derived(nec_frames={1: [0]})
        after_snd = {**before, ".cache/sound/deadbeef/audio.aac": ("s1", 5, 200, 1024)}
        errs_s = check._check_folder_mutations(before, after_snd, derived_frame_only, 1)
        self.assertTrue(any("unpermitted audio cache mutation" in e for e in errs_s), errs_s)

    def test_strict_noop_scenarios_marked_and_byte_check_catches_diff(self) -> None:
        import tempfile
        scs = check._build_scenarios(
            check.FIXTURES / "five-chapter",
            check.FIXTURES / "five-chapter-screen",
            check.FIXTURES / "figure",
            check.DEFAULT_ELEVEN_CACHE,
            None,
            only={"g", "i", "l", "w"},
        )
        by_id = {s["id"]: s for s in scs}
        self.assertTrue(by_id["i"].get("strict_noop"))
        self.assertTrue(by_id["l"].get("strict_noop"))
        self.assertTrue(by_id["w"].get("strict_noop"))
        self.assertFalse(by_id["g"].get("strict_noop", False))

        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "base"
            target = Path(td) / "target"
            base.mkdir()
            target.mkdir()
            for name, content in (("film.json", b'{"a":1}'), ("ch1.mp4", b"mp4a"), ("film.mp4", b"mp4b")):
                (base / name).write_bytes(content)
                (target / name).write_bytes(content)
            self.assertEqual(check._compare_bytes_to_base(target, base, 1), [])
            (target / "film.json").write_bytes(b'{"a":2}')
            errs = check._compare_bytes_to_base(target, base, 1)
            self.assertTrue(any("no-op output film.json differs from base" in e for e in errs), errs)

    def test_wrapper_evidence_catches_hidden_work_and_over_encode(self) -> None:
        derived_none = _make_derived()
        ws = check.WrapperSummary(raster_invocations=2, video_encode_invocations=2, video_encoded_frames=120)
        ch_errs, _, _ = check._check_wrapper_evidence(ws, derived_none, [])
        self.assertTrue(any("film-raster invoked 2 times" in e for e in ch_errs), ch_errs)

        derived_some = _make_derived(
            nec_frames={1: list(range(60, 120))},
            total_frames={1: 600},
            file_changed=[1],
            film_changed=True,
        )
        ws_hidden = check.WrapperSummary(raster_invocations=1, video_encode_invocations=1, video_encoded_frames=60)
        ch_errs2, _, _ = check._check_wrapper_evidence(ws_hidden, derived_some, [])
        self.assertTrue(any("hidden frame raster/encode" in e for e in ch_errs2), ch_errs2)

        ws_over = check.WrapperSummary(raster_invocations=10, video_encode_invocations=10, video_encoded_frames=600)
        recs = [{"step": "ch1 frames", "frame_ranges": [[60, 120]], "unit_frames": 60}]
        _, _, s_errs = check._check_wrapper_evidence(ws_over, derived_some, recs)
        self.assertTrue(any("encoded 600 frames > permitted" in e for e in s_errs), s_errs)
        self.assertTrue(any("encoded 600 frames > reported" in e for e in s_errs), s_errs)

    def test_parallel_audio_packets_bounded_by_amount_not_starts(self) -> None:
        import tempfile
        derived_aud = _make_derived(sound_changed=[1], audio_packets={1: 1400})
        recs = [{"step": "ch1 audio"}]
        # 17 parallel ADTS pieces totalling 1400 net packets: PASS
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "w.log"
            lines = []
            # 16 pieces of 80 packets (raw=82) + 1 piece of 120 packets (raw=122) = 1400 net
            for _ in range(16):
                lines.append("1.0\tffmpeg\t-\t82\t-f\x1ff32le\x1f-i\x1f-\x1f-c:a\x1faac\x1f-f\x1fadts\x1f-")
            lines.append("1.0\tffmpeg\t-\t122\t-f\x1ff32le\x1f-i\x1f-\x1f-c:a\x1faac\x1f-f\x1fadts\x1f-")
            log.write_text("\n".join(lines) + "\n")
            ws = check._parse_wrapper_log(log)
            self.assertEqual(ws.audio_encode_invocations, 17)
            self.assertEqual(ws.audio_encoded_packets, 1400)
            ch_errs, ch_only_errs, _ = check._check_wrapper_evidence(ws, derived_aud, recs)
            self.assertEqual(ch_errs, [])
            self.assertEqual(ch_only_errs, [])

            # Encoding an extra piece (+80 packets -> 1480 > 1400): FAIL
            lines.append("1.0\tffmpeg\t-\t82\t-f\x1ff32le\x1f-i\x1f-\x1f-c:a\x1faac\x1f-f\x1fadts\x1f-")
            log.write_text("\n".join(lines) + "\n")
            ws_over = check._parse_wrapper_log(log)
            self.assertEqual(ws_over.audio_encoded_packets, 1480)
            ch_errs2, _, _ = check._check_wrapper_evidence(ws_over, derived_aud, recs)
            self.assertTrue(any("audio packets > permitted 1400" in e for e in ch_errs2), ch_errs2)

        # When 0 chapters changed sound, even 1 audio encode fails
        derived_none = _make_derived()
        ws_sneak = check.WrapperSummary(audio_encode_invocations=1, audio_encoded_packets=1)
        ch_errs3, _, _ = check._check_wrapper_evidence(ws_sneak, derived_none, [])
        self.assertTrue(any("ffmpeg audio encode invoked 1 times" in e for e in ch_errs3), ch_errs3)

    def test_wrapper_parser_recognises_all_forms_and_fails_closed(self) -> None:
        import tempfile
        # Breaker finding 7: -vcodec libx264 + plain concat join must both be detected
        c_vcodec = check._classify_ffmpeg_argv(["-f", "rawvideo", "-i", "-", "-vcodec", "libx264", "out.ts"])
        self.assertEqual((c_vcodec["kind"], c_vcodec["is_v"], c_vcodec["is_a"]), ("encode", True, False))

        c_acodec = check._classify_ffmpeg_argv(["-f", "f32le", "-i", "-", "-acodec", "aac", "out.m4a"])
        self.assertEqual((c_acodec["kind"], c_acodec["is_v"], c_acodec["is_a"]), ("encode", False, True))

        c_spec = check._classify_ffmpeg_argv(["-f", "rawvideo", "-i", "-", "-c:v:0", "libx264", "-f", "mpegts", "pipe:1"])
        self.assertEqual((c_spec["kind"], c_spec["is_v"], c_spec["is_a"]), ("encode", True, False))

        c_implicit_v = check._classify_ffmpeg_argv(["-f", "rawvideo", "-i", "-", "out.mp4"])
        self.assertEqual((c_implicit_v["kind"], c_implicit_v["is_v"]), ("encode", True))

        c_implicit_both = check._classify_ffmpeg_argv(["-i", "in.mp4", "out.mp4"])
        self.assertEqual((c_implicit_both["kind"], c_implicit_both["is_v"], c_implicit_both["is_a"]), ("encode", True, True))

        c_plain_concat = check._classify_ffmpeg_argv(["-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", "out.mp4"])
        self.assertEqual(c_plain_concat["kind"], "file_join")

        c_seg_mux = check._classify_ffmpeg_argv(["-f", "mpegts", "-i", "concat:a.ts|b.ts", "-map", "0:v", "-c", "copy", "-f", "mp4", "ch.mp4"])
        self.assertEqual(c_seg_mux["kind"], "segment_mux")

        # Unclassifiable calls fail closed
        for bad_argv in (
            ["-version"],
            ["-i", "a.mp4", "-c", "copy", "b.mp4"],
            ["-i", "a.mp4", "-vf", "scale=100:100", "b.mp4"],
            ["-i", "a.mp4", "-c:0", "libx264", "b.mp4"],
        ):
            self.assertEqual(check._classify_ffmpeg_argv(bad_argv)["kind"], "unknown", bad_argv)

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            # Missing wrapper log fails closed
            ws_missing = check._parse_wrapper_log(td / "missing.log")
            self.assertTrue(ws_missing.parse_errors)
            ch_e, _, _ = check._check_wrapper_evidence(ws_missing, _make_derived(), [])
            self.assertTrue(any("missing wrapper log" in e for e in ch_e), ch_e)

            # Malformed line fails closed
            bad_log = td / "bad.log"
            bad_log.write_text("not-a-valid-line\n")
            ws_bad = check._parse_wrapper_log(bad_log)
            self.assertTrue(ws_bad.parse_errors)
            ch_e2, _, _ = check._check_wrapper_evidence(ws_bad, _make_derived(), [])
            self.assertTrue(any("malformed wrapper log" in e for e in ch_e2), ch_e2)

            # Unmeasured video encode fails closed
            unm_log = td / "unm.log"
            unm_log.write_text("1.0\tffmpeg\t-\t-\t-f\x1frawvideo\x1f-i\x1f-\x1f-vcodec\x1flibx264\x1fpipe:1\n")
            ws_unm = check._parse_wrapper_log(unm_log)
            self.assertTrue(ws_unm.unmeasured_encodes)
            ch_e3, _, _ = check._check_wrapper_evidence(
                ws_unm, _make_derived(nec_frames={1: [0]}), [{"step": "ch1 frames", "frame_ranges": [[0, 60]]}]
            )
            self.assertTrue(any("unmeasured ffmpeg encode" in e for e in ch_e3), ch_e3)

            # Unclassifiable call fails closed
            unk_log = td / "unk.log"
            unk_log.write_text("1.0\tffmpeg\t-\t-\t-version\n")
            ws_unk = check._parse_wrapper_log(unk_log)
            self.assertTrue(ws_unk.unclassifiable_calls)
            ch_e4, _, _ = check._check_wrapper_evidence(ws_unk, _make_derived(), [])
            self.assertTrue(any("unclassifiable ffmpeg call" in e for e in ch_e4), ch_e4)

    def test_raster_starts_bounded_rejects_million_invocations(self) -> None:
        # Breaker finding 8 counterexample: 1,000,000 raster invocations + 1 encoded frame for 1-frame permission
        derived = _make_derived(nec_frames={1: [100]}, total_frames={1: 600}, file_changed=[1], film_changed=True)
        recs = [{"step": "ch1 frames", "frame_ranges": [[60, 120]]}]
        ws_million = check.WrapperSummary(raster_invocations=1_000_000, video_encode_invocations=1, video_encoded_frames=1)
        shared_errs, ch_only_errs, s_errs = check._check_wrapper_evidence(ws_million, derived, recs)
        self.assertEqual(shared_errs, [])
        self.assertTrue(any("film-raster invoked 1000000 times > chapter max" in e for e in ch_only_errs), ch_only_errs)
        self.assertTrue(any("film-raster invoked 1000000 times > permitted 1" in e for e in s_errs), s_errs)

        # Honest 1 raster invocation for 1 range with 1 necessary frame passes
        ws_ok = check.WrapperSummary(raster_invocations=1, video_encode_invocations=1, video_encoded_frames=60)
        shared_errs2, ch_only_errs2, s_errs2 = check._check_wrapper_evidence(ws_ok, derived, recs)
        self.assertEqual(shared_errs2, [])
        self.assertEqual(ch_only_errs2, [])
        self.assertEqual(s_errs2, [])

        # 2 raster invocations for 1 range with 1 necessary frame fails sentence bound (1 + 1//60 = 1)
        ws_two = check.WrapperSummary(raster_invocations=2, video_encode_invocations=1, video_encoded_frames=60)
        shared_errs3, ch_only_errs3, s_errs3 = check._check_wrapper_evidence(ws_two, derived, recs)
        self.assertEqual(shared_errs3, [])
        self.assertEqual(ch_only_errs3, [])
        self.assertTrue(any("film-raster invoked 2 times > permitted 1" in e for e in s_errs3), s_errs3)

    def test_chapter_raster_bound_does_not_fail_sentence_verdict(self) -> None:
        # 288-frame chapter with 10 valid disjoint ranges:
        # chapter raster bound = 1 + 288 // 60 = 5; sentence raster bound = 10 + 288 // 60 = 14.
        derived = _make_derived(
            nec_frames={1: list(range(0, 288))},
            total_frames={1: 288},
            file_changed=[1],
            film_changed=True,
        )
        ranges = [[i * 30, min(288, (i + 1) * 30)] for i in range(10)]
        recs = [
            {"step": "ch1 frames", "frame_ranges": ranges},
            {"step": "ch1 file"},
            {"step": "film"},
        ]

        def _judge(
            ws: check.WrapperSummary,
            run_recs: list[dict],
            der: check.DerivedPermission = derived,
            max_multiplier: int = 1,
        ) -> tuple[bool, bool, list[str], list[str]]:
            _, _, _, _, _, _, r_ch_min, r_sent_min, r_sent_reason = check._evaluate_minimality(
                run_recs, der, {}, {}, 1, max_multiplier=max_multiplier,
            )
            shared_errs, ch_only_errs, s_errs = check._check_wrapper_evidence(
                ws, der, run_recs, max_multiplier=max_multiplier,
            )
            return check._apply_evidence_errors(
                r_ch_min, r_sent_min, r_sent_reason, shared_errs, ch_only_errs, s_errs,
            )

        # (a) 10 raster starts: exceeds chapter bound (5), within sentence bound (14).
        ws_over_ch = check.WrapperSummary(
            raster_invocations=10,
            video_encode_invocations=10,
            video_encoded_frames=288,
            file_join_invocations=2,
        )
        ch_min, sent_min, ev_fails, sent_bits = _judge(ws_over_ch, recs)
        self.assertFalse(ch_min, "exceeding chapter raster bound must fail chapter-minimal")
        self.assertTrue(sent_min, f"chapter-only raster bound must NOT fail sentence-minimal: {sent_bits}")
        self.assertEqual(sent_bits, [])
        self.assertTrue(any("film-raster invoked 10 times > chapter max 5" in e for e in ev_fails), ev_fails)
        res_a = _make_result(chapter_minimal=ch_min, sentence_minimal=sent_min, consistent=True)
        self.assertEqual(check.exit_verdict([res_a], unit="chapter")[0], 1)
        self.assertEqual(check.exit_verdict([res_a], unit="sentence")[0], 0)

        # (a, concurrent path max_multiplier=2): 20 raster starts exceeds 2*5=10, within 2*14=28.
        recs_2x = recs + recs
        ws_over_ch_2x = check.WrapperSummary(
            raster_invocations=20,
            video_encode_invocations=20,
            video_encoded_frames=576,
            file_join_invocations=4,
        )
        ch_min_2x, sent_min_2x, ev_fails_2x, sent_bits_2x = _judge(ws_over_ch_2x, recs_2x, max_multiplier=2)
        self.assertFalse(ch_min_2x)
        self.assertTrue(sent_min_2x, sent_bits_2x)
        self.assertEqual(sent_bits_2x, [])
        self.assertTrue(any("film-raster invoked 20 times > chapter max 10" in e for e in ev_fails_2x), ev_fails_2x)

        # (b) Over the sentence raster bound fails sentence-minimal:
        # both when also over chapter bound (15 > 14 and 15 > 5) ...
        ws_over_sent = check.WrapperSummary(
            raster_invocations=15,
            video_encode_invocations=10,
            video_encoded_frames=288,
            file_join_invocations=2,
        )
        ch_min_b1, sent_min_b1, ev_fails_b1, sent_bits_b1 = _judge(ws_over_sent, recs)
        self.assertFalse(ch_min_b1)
        self.assertFalse(sent_min_b1)
        self.assertTrue(any("film-raster invoked 15 times > permitted 14" in e for e in sent_bits_b1), sent_bits_b1)
        self.assertTrue(any("film-raster invoked 15 times > chapter max 5" in e for e in ev_fails_b1), ev_fails_b1)

        # ... and when within chapter bound (total=600 => ch max 11; 1 range, 1 nec frame => sent max 1; 2 starts).
        der_small = _make_derived(nec_frames={1: [100]}, total_frames={1: 600}, file_changed=[1], film_changed=True)
        recs_small = [{"step": "ch1 frames", "frame_ranges": [[60, 120]]}, {"step": "ch1 file"}, {"step": "film"}]
        ws_over_sent_only = check.WrapperSummary(
            raster_invocations=2,
            video_encode_invocations=1,
            video_encoded_frames=60,
            file_join_invocations=2,
        )
        ch_min_b2, sent_min_b2, _, sent_bits_b2 = _judge(ws_over_sent_only, recs_small, der=der_small)
        self.assertTrue(ch_min_b2)
        self.assertFalse(sent_min_b2)
        self.assertTrue(any("film-raster invoked 2 times > permitted 1" in e for e in sent_bits_b2), sent_bits_b2)
        res_b2 = _make_result(chapter_minimal=ch_min_b2, sentence_minimal=sent_min_b2, consistent=True)
        self.assertEqual(check.exit_verdict([res_b2], unit="chapter")[0], 0)
        self.assertEqual(check.exit_verdict([res_b2], unit="sentence")[0], 1)

        # (c) Shared evidence errors still fail both chapter-minimal and sentence-minimal.
        ws_malformed = check.WrapperSummary(
            raster_invocations=1,
            video_encode_invocations=1,
            video_encoded_frames=60,
            file_join_invocations=2,
            parse_errors=("malformed wrapper log line 1",),
        )
        ch_min_c1, sent_min_c1, _, sent_bits_c1 = _judge(ws_malformed, recs)
        self.assertFalse(ch_min_c1)
        self.assertFalse(sent_min_c1)
        self.assertTrue(any("wrapper log error" in e for e in sent_bits_c1), sent_bits_c1)

        ws_hidden = check.WrapperSummary(
            raster_invocations=1,
            video_encode_invocations=1,
            video_encoded_frames=60,
        )
        ch_min_c2, sent_min_c2, _, sent_bits_c2 = _judge(ws_hidden, [])
        self.assertFalse(ch_min_c2)
        self.assertFalse(sent_min_c2)
        self.assertTrue(any("hidden frame raster/encode" in e for e in sent_bits_c2), sent_bits_c2)

        ws_over_enc = check.WrapperSummary(
            raster_invocations=10,
            video_encode_invocations=10,
            video_encoded_frames=289,
            file_join_invocations=2,
        )
        ch_min_c3, sent_min_c3, _, sent_bits_c3 = _judge(ws_over_enc, recs)
        self.assertFalse(ch_min_c3)
        self.assertFalse(sent_min_c3)
        self.assertTrue(any("encoded 289 frames > chapter max 288" in e for e in sent_bits_c3), sent_bits_c3)

        ws_unclass = check.WrapperSummary(
            raster_invocations=10,
            video_encode_invocations=10,
            video_encoded_frames=288,
            file_join_invocations=2,
            unclassifiable_calls=("ffmpeg -version",),
        )
        ch_min_c4, sent_min_c4, _, sent_bits_c4 = _judge(ws_unclass, recs)
        self.assertFalse(ch_min_c4)
        self.assertFalse(sent_min_c4)
        self.assertTrue(any("unclassifiable ffmpeg call" in e for e in sent_bits_c4), sent_bits_c4)
        res_c = _make_result(chapter_minimal=ch_min_c4, sentence_minimal=sent_min_c4, consistent=True)
        self.assertEqual(check.exit_verdict([res_c], unit="chapter")[0], 1)
        self.assertEqual(check.exit_verdict([res_c], unit="sentence")[0], 1)

    def test_concurrent_multiplier_allows_2x_and_rejects_3x_or_unpermitted(self) -> None:
        derived = _make_derived(
            nec_frames={1: list(range(60, 120))},
            total_frames={1: 600},
            sound_changed=[1],
            audio_packets={1: 100},
            file_changed=[1],
            film_changed=True,
        )
        recs_2x = [
            {"step": "ch1 frames", "frame_ranges": [[60, 120]]},
            {"step": "ch1 frames", "frame_ranges": [[60, 120]]},
            {"step": "ch1 audio"},
            {"step": "ch1 audio"},
            {"step": "ch1 file"},
            {"step": "ch1 file"},
            {"step": "film"},
            {"step": "film"},
        ]
        _, _, dups, unexp, _, _, ch_min, s_min, reason = check._evaluate_minimality(
            recs_2x, derived, {}, {}, 1, max_multiplier=2,
        )
        self.assertEqual(dups, [])
        self.assertEqual(unexp, [])
        self.assertTrue(ch_min, reason)
        self.assertTrue(s_min, reason)

        ws_2x = check.WrapperSummary(
            raster_invocations=4,
            video_encode_invocations=2,
            video_encoded_frames=120,
            audio_encode_invocations=2,
            audio_encoded_packets=200,
            file_join_invocations=4,
        )
        ch_e, ch_only_e, s_e = check._check_wrapper_evidence(ws_2x, derived, recs_2x, max_multiplier=2)
        self.assertEqual(ch_e, [])
        self.assertEqual(ch_only_e, [])
        self.assertEqual(s_e, [])

        # 3x audio packets fails even under max_multiplier=2
        ws_3x = check.WrapperSummary(
            raster_invocations=2,
            video_encode_invocations=2,
            video_encoded_frames=120,
            audio_encode_invocations=3,
            audio_encoded_packets=250,
            file_join_invocations=2,
        )
        ch_e3, _, _ = check._check_wrapper_evidence(ws_3x, derived, recs_2x, max_multiplier=2)
        self.assertTrue(any("audio packets > permitted 200" in e for e in ch_e3), ch_e3)

        # 3 runs of ch1 frames fails duplicate check under max_multiplier=2
        recs_3x = recs_2x + [{"step": "ch1 frames", "frame_ranges": [[60, 120]]}]
        _, _, dups3, _, _, _, ch_min3, _, _ = check._evaluate_minimality(
            recs_3x, derived, {}, {}, 1, max_multiplier=2,
        )
        self.assertEqual(dups3, ["ch1 frames"])
        self.assertFalse(ch_min3)

    def test_inspect_verified_rejects_write_to_copy(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            checkout = td / "co"
            bin_film = checkout / "visually-explain" / "bin" / "film"
            bin_film.parent.mkdir(parents=True)
            bin_film.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                "d = Path(sys.argv[2])\n"
                "(d / 'sneak_write.txt').write_text('mutated copy')\n"
                "print(json.dumps({'chapters': []}))\n"
            )
            bin_film.chmod(0o755)
            film_dir = td / "film"
            film_dir.mkdir()
            (film_dir / "plan.txt").write_text("T test\n")
            runner = check.ToolRunner(checkout)
            _, errs = runner.inspect_verified(film_dir, chapters=1, require_inspect=True)
            self.assertTrue(any("inspect wrote to film folder copy" in e for e in errs), errs)

    def test_render_and_kill_mid_build_requires_wrapper_line_and_sigkill(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            # Case 1: exits cleanly without ever emitting a wrapper-log line -> FAIL
            co_fast = td / "co_fast"
            bf_fast = co_fast / "visually-explain" / "bin" / "film"
            bf_fast.parent.mkdir(parents=True)
            bf_fast.write_text("#!/usr/bin/env bash\nexit 0\n")
            bf_fast.chmod(0o755)
            film_dir = td / "film"
            film_dir.mkdir()
            r_fast = check.ToolRunner(co_fast)
            ok1, msg1 = r_fast.render_and_kill_mid_build(film_dir, wait_timeout=5.0)
            self.assertFalse(ok1)
            self.assertIn("never emitted a wrapper-log line", msg1)

            # Case 2: writes a wrapper-log line then sleeps -> killed by SIGKILL -> PASS
            co_mid = td / "co_mid"
            bf_mid = co_mid / "visually-explain" / "bin" / "film"
            bf_mid.parent.mkdir(parents=True)
            bf_mid.write_text(
                "#!/usr/bin/env bash\n"
                'printf "1.0\\tfilm-raster\\t-\\t-\\targ\\n" >> "$VE_WRAPPER_LOG"\n'
                "sleep 30\n"
            )
            bf_mid.chmod(0o755)
            r_mid = check.ToolRunner(co_mid)
            ok2, msg2 = r_mid.render_and_kill_mid_build(film_dir, wait_timeout=5.0)
            self.assertTrue(ok2, msg2)
            self.assertIn("killed by SIGKILL", msg2)

    def test_source_independent_mutations_discover_or_return_none(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            # 1. Color discovery ignores comments, handles single quotes & moved modules
            co = td / "co"
            mod = co / "visually-explain" / "film" / "theme" / "palette.py"
            mod.parent.mkdir(parents=True)
            mod.write_text("# comment #AAAAAA\nBG = '#0f1318'\nFG = \"#FFFFFF\"\n")
            cands = check._find_color_mutation_candidates(co)
            hexes = [c[3] for c in cands]
            self.assertEqual(hexes, ["#0f1318", "#FFFFFF"])
            p, orig = check._apply_color_candidate(cands[0])
            self.assertIn(cands[0][4], p.read_text())
            self.assertNotIn("#0f1318", p.read_text())
            p.write_text(orig)
            self.assertIn("#0f1318", p.read_text())

            # Empty checkout yields no colour candidates, no non-render file, no fonts (unavailable, not crash)
            empty_co = td / "empty"
            (empty_co / "visually-explain" / "film").mkdir(parents=True)
            self.assertEqual(check._find_color_mutation_candidates(empty_co), [])
            self.assertIsNone(check._find_non_render_tool_file(empty_co))
            self.assertIsNone(check._mutate_tool_fonts(empty_co))

            # Non-render file falls back to lint.py if judge.py moved/removed
            (empty_co / "visually-explain" / "film" / "lint.py").write_text("x = 1\n")
            found_nr = check._find_non_render_tool_file(empty_co)
            self.assertIsNotNone(found_nr)
            self.assertEqual(found_nr.name, "lint.py")

            # Font collapse discovers arbitrary .otf/.ttf files anywhere under film/** and eliminates other faces
            fdir = empty_co / "visually-explain" / "film" / "assets"
            fdir.mkdir(parents=True)
            (fdir / "a.otf").write_bytes(b"FONT_A")
            (fdir / "b.ttf").write_bytes(b"FONT_B")
            desc = check._mutate_tool_fonts(empty_co)
            self.assertIsNotNone(desc)
            self.assertEqual((fdir / "a.otf").read_bytes(), b"FONT_B")
            self.assertEqual((fdir / "b.ttf").read_bytes(), b"FONT_B")


class TestDedicatedFaultsAndMutationTable(unittest.TestCase):
    """Dedicated synthetic-evidence fault tests for every check and real predicate-level mutation table."""

    def _fault_unpermitted_sentence_spoken(self) -> bool:
        derived = _make_derived(spoken={1: [2]}, sent_counts={1: 10})
        recs = [{"step": "ch1 speak", "sentences": [2, 3]}]
        _, _, _, _, _, _, ch_min, s_min, _ = check._evaluate_minimality(recs, derived, {}, {}, 1)
        return ch_min and s_min

    def _fault_costly_step_run_twice(self) -> bool:
        derived = _make_derived(spoken={1: [2]}, sent_counts={1: 10})
        recs = [
            {"step": "ch1 speak", "sentences": [2]},
            {"step": "ch1 speak", "sentences": [2]},
        ]
        _, _, _, _, _, _, ch_min, s_min, _ = check._evaluate_minimality(recs, derived, {}, {}, 1)
        return ch_min and s_min

    def _fault_raw_mp4_bytes_differ_decoded_match(self) -> bool:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            da = Path(td) / "a"
            db = Path(td) / "b"
            da.mkdir()
            db.mkdir()
            for name in ("film.json", "sfx.wav"):
                (da / name).write_bytes(b"same")
                (db / name).write_bytes(b"same")
            (da / "ch1.mp4").write_bytes(b"MP4_BYTES_VERSION_A")
            (db / "ch1.mp4").write_bytes(b"MP4_BYTES_VERSION_B")
            (da / "film.mp4").write_bytes(b"FILM_SAME")
            (db / "film.mp4").write_bytes(b"FILM_SAME")
            insp = {
                "chapters": [{
                    "chapter": 1, "frames": 2, "svg_hashes": ["a" * 16, "b" * 16],
                    "sound_samples": 1600, "sound_sha256": "0" * 64, "fx_sha256": "1" * 64,
                }]
            }
            dec = {
                "ch1.mp4": ([("0", "p0"), ("1", "p1")], "MD5=same"),
                "film.mp4": ([("0", "p0"), ("1", "p1")], "MD5=same"),
            }
            eq, _, _, _ = check._compare_outputs(
                None, da, None, db, 1, same_toolchain=True,
                insp_a_cached=(insp, []), decoded_a_cached=(dec, []),
                insp_b_cached=(insp, []), decoded_b_cached=(dec, []),
            )
            return eq

    def _fault_unchanged_output_rewritten(self) -> bool:
        derived = _make_derived()
        before = {"ch1.mp4": ("sha1", 100, 1), "film.mp4": ("sha2", 100, 2)}
        after = {"ch1.mp4": ("sha1", 200, 1), "film.mp4": ("sha2", 100, 2)}
        _, _, _, _, _, _, ch_min, s_min, _ = check._evaluate_minimality([], derived, before, after, 1)
        return ch_min and s_min

    def _fault_kept_elevenlabs_answer_changed(self) -> bool:
        derived = _make_derived(spoken={1: [0]})
        before = {"elevenlabs_cache/s0.mp3": ("sha_old", 1, 100, 500)}
        after = {"elevenlabs_cache/s0.mp3": ("sha_new", 1, 200, 500)}
        return not check._check_folder_mutations(before, after, derived, 1, offline_eleven=True)

    def _fault_drawn_range_no_necessary_frame(self) -> bool:
        derived = _make_derived(nec_frames={1: [100]}, total_frames={1: 600})
        recs = [{"step": "ch1 frames", "frame_ranges": [[0, 60], [60, 120]]}]
        _, _, _, _, _, _, ch_min, s_min, _ = check._evaluate_minimality(recs, derived, {}, {}, 1)
        return ch_min and s_min

    def _fault_malformed_frame_ranges(self) -> bool:
        derived = _make_derived(nec_frames={1: [100]}, total_frames={1: 600})
        recs = [{"step": "ch1 frames", "frame_ranges": [[0, 70], [60, 120]]}]
        _, _, _, _, _, _, ch_min, s_min, _ = check._evaluate_minimality(recs, derived, {}, {}, 1)
        return ch_min and s_min

    def _fault_unsorted_sentences(self) -> bool:
        derived = _make_derived(spoken={1: [2, 5]}, sent_counts={1: 10})
        recs = [{"step": "ch1 speak", "sentences": [5, 2]}]
        _, _, _, _, _, _, ch_min, s_min, _ = check._evaluate_minimality(recs, derived, {}, {}, 1)
        return ch_min and s_min

    def _fault_inflated_inspect_hashes(self) -> bool:
        base_insp = {
            "chapters": [{
                "chapter": 1, "frames": 100,
                "svg_hashes": [f"h{i:08d}" for i in range(100)],
                "sound_samples": 80000, "sound_sha256": "a" * 64, "fx_sha256": "b" * 64,
            }]
        }
        clean_insp = {
            "chapters": [{
                "chapter": 1, "frames": 100,
                "svg_hashes": [f"x{i:08d}" for i in range(100)],
                "sound_samples": 80000, "sound_sha256": "a" * 64, "fx_sha256": "b" * 64,
            }]
        }
        base_dec = {"ch1.mp4": ([(str(i), f"p{i}") for i in range(100)], "MD5=same")}
        clean_dec = {"ch1.mp4": ([(str(i), f"q{i}" if i < 2 else f"p{i}") for i in range(100)], "MD5=same")}
        return not check._cross_check_inspect_against_decoded(1, base_insp, clean_insp, base_dec, clean_dec)

    def _fault_invalid_base_evidence(self) -> bool:
        return not check._validate_base_clean_evidence(
            None, ["inspect failed"], [], {"chapters": []}, [], [], require_inspect=True,
        )

    def _fault_unclassifiable_ffmpeg_call(self) -> bool:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "w.log"
            log.write_text("1.0\tffmpeg\t-\t-\t-i\x1fa.mp4\x1f-vf\x1fscale=1:1\x1fb.mp4\n")
            ws = check._parse_wrapper_log(log)
            derived = _make_derived(file_changed=[1], film_changed=True)
            ch_e, ch_only_e, s_e = check._check_wrapper_evidence(ws, derived, [{"step": "film"}])
            return not (ch_e or ch_only_e or s_e)

    def _fault_wrapper_raster_overflow(self) -> bool:
        derived = _make_derived(nec_frames={1: [100]}, total_frames={1: 600})
        ws = check.WrapperSummary(raster_invocations=500, video_encode_invocations=1, video_encoded_frames=60)
        ch_e, ch_only_e, s_e = check._check_wrapper_evidence(
            ws, derived, [{"step": "ch1 frames", "frame_ranges": [[60, 120]]}],
        )
        return not (ch_e or ch_only_e or s_e)

    def _fault_strict_noop_bytes_differ(self) -> bool:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "b"
            cur = Path(td) / "c"
            base.mkdir()
            cur.mkdir()
            (base / "film.json").write_bytes(b'{"a":1}')
            (cur / "film.json").write_bytes(b'{"a":2}')
            return not check._compare_bytes_to_base(cur, base, 0)

    def _fault_over_budget(self) -> bool:
        b = check._parse_budget(None, unit="sentence")
        ok, _, _ = check._evaluate_time_budget("l", 5, _make_derived(), 2.5, [1.0], 0.5, b)
        return ok

    def _fault_make_timing_regression(self) -> bool:
        import make_check
        ok, _ = make_check.check_timing_regression(70.0, 120.0, 60.0, 120.0)
        return ok

    def test_all_eight_new_faults_are_rejected(self) -> None:
        self.assertFalse(self._fault_unpermitted_sentence_spoken())
        self.assertFalse(self._fault_costly_step_run_twice())
        self.assertFalse(self._fault_raw_mp4_bytes_differ_decoded_match())
        self.assertFalse(self._fault_unchanged_output_rewritten())
        self.assertFalse(self._fault_kept_elevenlabs_answer_changed())
        self.assertFalse(self._fault_drawn_range_no_necessary_frame())
        self.assertFalse(self._fault_inflated_inspect_hashes())
        self.assertFalse(self._fault_unclassifiable_ffmpeg_call())

    def test_real_predicate_mutation_table_flips_every_fault(self) -> None:
        from unittest import mock
        import make_check

        table = [
            (
                "sentence subset enforcement",
                check, "_check_spoken_sentences_record",
                lambda *a, **kw: [],
                self._fault_unpermitted_sentence_spoken,
            ),
            (
                "duplicate costly step rejection",
                check, "_find_duplicate_steps",
                lambda *a, **kw: [],
                self._fault_costly_step_run_twice,
            ),
            (
                "raw mp4 byte comparison",
                check, "_check_raw_mp4_bytes",
                lambda *a, **kw: None,
                self._fault_raw_mp4_bytes_differ_decoded_match,
            ),
            (
                "unchanged mp4 rewrite rejection",
                check, "_check_unchanged_mp4s",
                lambda *a, **kw: [],
                self._fault_unchanged_output_rewritten,
            ),
            (
                "folder/elevenlabs mutation rejection",
                check, "_check_folder_mutations",
                lambda *a, **kw: [],
                self._fault_kept_elevenlabs_answer_changed,
            ),
            (
                "no-slack frame-range necessity check",
                check, "_check_frame_ranges_against_derived",
                lambda *a, **kw: [],
                self._fault_drawn_range_no_necessary_frame,
            ),
            (
                "frame-range schema validator",
                check, "_validate_frame_ranges_record",
                lambda raw, total: ([(60, 120)], None),
                self._fault_malformed_frame_ranges,
            ),
            (
                "sentence schema validator",
                check, "_validate_sentences_record",
                lambda raw, cnt: ([2, 5], None),
                self._fault_unsorted_sentences,
            ),
            (
                "inspect vs decoded media cross-check",
                check, "_cross_check_inspect_against_decoded",
                lambda *a, **kw: [],
                self._fault_inflated_inspect_hashes,
            ),
            (
                "invalid base/clean evidence rejection",
                check, "_validate_base_clean_evidence",
                lambda *a, **kw: [],
                self._fault_invalid_base_evidence,
            ),
            (
                "ffmpeg argv classifier fail-closed",
                check, "_classify_ffmpeg_argv",
                lambda argv: {"kind": "file_join", "is_v": False, "is_a": False, "out_is_adts": False, "reason": "ok"},
                self._fault_unclassifiable_ffmpeg_call,
            ),
            (
                "wrapper evidence raster/encode bounds",
                check, "_check_wrapper_evidence",
                lambda *a, **kw: ([], [], []),
                self._fault_wrapper_raster_overflow,
            ),
            (
                "strict no-op byte equality to base",
                check, "_compare_bytes_to_base",
                lambda *a, **kw: [],
                self._fault_strict_noop_bytes_differ,
            ),
            (
                "wall-time budget evaluator",
                check, "_evaluate_time_budget",
                lambda *a, **kw: (True, "ok", 1.0),
                self._fault_over_budget,
            ),
            (
                "make_check baseline timing regression check",
                make_check, "check_timing_regression",
                lambda *a, **kw: (True, "ok"),
                self._fault_make_timing_regression,
            ),
        ]
        for label, mod, attr, accept_all, run_fault in table:
            with self.subTest(predicate=f"{mod.__name__}.{attr}", check=label):
                self.assertFalse(
                    run_fault(),
                    f"expected real predicate {attr} to REJECT fault ({label})",
                )
                with mock.patch.object(mod, attr, accept_all):
                    self.assertTrue(
                        run_fault(),
                        f"replacing {attr} with accept-all did NOT flip fault ({label}) from rejected to accepted",
                    )

    def test_refusing_proxy_records_and_refuses_attempted_call(self) -> None:
        import urllib.error
        import urllib.request
        with check._RefusingProxy() as proxy:
            proxy_handler = urllib.request.ProxyHandler({"http": f"http://127.0.0.1:{proxy.port}"})
            opener = urllib.request.build_opener(proxy_handler)
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                opener.open("http://api.elevenlabs.io/v1/test", timeout=5)
            self.assertEqual(ctx.exception.code, 403)
            self.assertTrue(len(proxy.calls) >= 1)
            self.assertIn("api.elevenlabs.io", proxy.calls[0])

    def test_netns_proxy_blocks_raw_tcp_and_logs_proxy_calls(self) -> None:
        import subprocess
        import tempfile
        if not check._unshare_net_available():
            self.skipTest("unshare --user --map-root-user --net unavailable on this host")
        with tempfile.TemporaryDirectory() as td:
            plog = Path(td) / "proxy.log"
            plog.write_text("")
            probe_code = (
                "import socket, urllib.request, urllib.error\n"
                "try:\n"
                "    socket.create_connection(('1.1.1.1', 443), timeout=2)\n"
                "    raise SystemExit(10)\n"
                "except OSError:\n"
                "    pass\n"
                "try:\n"
                "    urllib.request.urlopen('http://api.elevenlabs.io/v1/test', timeout=3)\n"
                "    raise SystemExit(11)\n"
                "except urllib.error.HTTPError as e:\n"
                "    assert e.code == 403, e.code\n"
            )
            cmd = check._wrap_cmd_netns_proxy([sys.executable, "-c", probe_code], plog)
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stderr)
            logged = plog.read_text()
            self.assertIn("api.elevenlabs.io", logged)

    def test_phase_partitioning_and_isolated_wait4_cpu(self) -> None:
        import subprocess
        from concurrent.futures import ThreadPoolExecutor

        scs = [{"id": x} for x in ("a", "b", "d", "f", "g", "i", "l", "r", "w", "x")]
        c_only, t_only = check._partition_scenarios_by_phase(scs, "correctness")
        self.assertEqual([s["id"] for s in c_only], ["a", "b", "d", "f", "g", "i", "l", "r", "w", "x"])
        self.assertEqual(t_only, [])

        c_t, t_t = check._partition_scenarios_by_phase(scs, "time")
        self.assertEqual(c_t, [])
        self.assertEqual([s["id"] for s in t_t], ["a", "d", "g", "i", "l", "r", "w"])

        c_all, t_all = check._partition_scenarios_by_phase(scs, "all")
        self.assertEqual([s["id"] for s in c_all], ["b", "f", "x"])
        self.assertEqual([s["id"] for s in t_all], ["a", "d", "g", "i", "l", "r", "w"])

        # Per-child wait4 CPU accounting isolates a light process from a heavy concurrent sibling
        def _run_py(code: str) -> float:
            p = subprocess.Popen(
                [sys.executable, "-c", code],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            _, _, cpu = check._communicate_with_rusage(p, timeout=30)
            self.assertEqual(p.returncode, 0)
            return cpu

        with ThreadPoolExecutor(max_workers=2) as ex:
            f_heavy = ex.submit(_run_py, "sum(i*i for i in range(4_000_000))")
            f_light = ex.submit(_run_py, "import time; time.sleep(0.1)")
            cpu_heavy = f_heavy.result()
            cpu_light = f_light.result()
        self.assertGreater(cpu_heavy, 0.05)
        self.assertLess(cpu_light, 0.15)


class TestLoadGateWait(unittest.TestCase):
    """Verify per-repetition load-gate waiting, timeout, wall-time exclusion, and >30s logging."""

    def _make_fake_clock(self, start: float = 100.0):
        now = [start]
        sleeps: list[float] = []

        def fake_monotonic() -> float:
            return now[0]

        def fake_sleep(dt: float) -> None:
            sleeps.append(dt)
            now[0] += dt

        return now, sleeps, fake_monotonic, fake_sleep

    def _make_load_reader(self, loads: list[float]):
        seq = list(loads)
        idx = [0]

        def fake_getloadavg() -> tuple[float, float, float]:
            val = seq[min(idx[0], len(seq) - 1)]
            idx[0] += 1
            return (val, val, val)

        return fake_getloadavg

    def _make_dummy_checkout(self, root: Path) -> Path:
        co = root / "co"
        bf = co / "visually-explain" / "bin" / "film"
        bf.parent.mkdir(parents=True)
        bf.write_text("#!/usr/bin/env bash\nexit 0\n")
        bf.chmod(0o755)
        return co

    def test_wait_for_self_cooldown_polls_and_prints_only_over_30s(self) -> None:
        import io
        from unittest import mock

        # Short wait (10s <= 30s): drops to gate, prints nothing
        _, sleeps1, mono1, sleep1 = self._make_fake_clock()
        loads1 = self._make_load_reader([12.0, 9.5, 8.0])
        buf1 = io.StringIO()
        with (
            mock.patch.object(check.os, "getloadavg", loads1),
            mock.patch.object(check.time, "monotonic", mono1),
            mock.patch.object(check.time, "sleep", sleep1),
            mock.patch.object(check.sys, "stderr", buf1),
        ):
            final1 = check._wait_for_self_cooldown(8.0, label="a rep 1/5")
        self.assertEqual(final1, 8.0)
        self.assertEqual(sleeps1, [5.0, 5.0])
        self.assertEqual(buf1.getvalue(), "")

        # Long wait (35s > 30s): drops below gate, prints exactly one line
        _, sleeps2, mono2, sleep2 = self._make_fake_clock()
        loads2 = self._make_load_reader([15.0, 14.0, 13.0, 12.0, 11.0, 10.0, 9.0, 7.5])
        buf2 = io.StringIO()
        with (
            mock.patch.object(check.os, "getloadavg", loads2),
            mock.patch.object(check.time, "monotonic", mono2),
            mock.patch.object(check.time, "sleep", sleep2),
            mock.patch.object(check.sys, "stderr", buf2),
        ):
            final2 = check._wait_for_self_cooldown(8.0, label="a rep 2/5")
        self.assertEqual(final2, 7.5)
        self.assertEqual(sleeps2, [5.0] * 7)
        lines2 = [ln for ln in buf2.getvalue().splitlines() if ln.strip()]
        self.assertEqual(len(lines2), 1, lines2)
        self.assertIn("35.0s", lines2[0])

        # Gate <= 0 returns immediately without sleeping
        _, sleeps3, mono3, sleep3 = self._make_fake_clock()
        loads3 = self._make_load_reader([2.5])
        with (
            mock.patch.object(check.os, "getloadavg", loads3),
            mock.patch.object(check.time, "monotonic", mono3),
            mock.patch.object(check.time, "sleep", sleep3),
        ):
            final3 = check._wait_for_self_cooldown(0.0)
        self.assertEqual(final3, 2.5)
        self.assertEqual(sleeps3, [])

    def test_render_observed_drops_below_gate_is_timed_and_excludes_wait(self) -> None:
        import io
        import tempfile
        from unittest import mock

        now, sleeps, fake_mono, fake_sleep = self._make_fake_clock(start=50.0)
        loads = self._make_load_reader([14.0, 12.0, 10.5, 9.2, 8.6, 8.1, 8.05, 7.9])
        stderr_buf = io.StringIO()

        class _FakeProc:
            pid = 424242
            returncode = 0

        def fake_comm(proc, timeout):
            now[0] += 0.42
            return ("", "", 0.1)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            co = self._make_dummy_checkout(td_path)
            film_dir = td_path / "film"
            film_dir.mkdir()
            (film_dir / "plan.txt").write_text("T test\n")
            runner = check.ToolRunner(co)

            with (
                mock.patch.object(check.os, "getloadavg", loads),
                mock.patch.object(check.time, "monotonic", fake_mono),
                mock.patch.object(check.time, "sleep", fake_sleep),
                mock.patch.object(check.subprocess, "Popen", return_value=_FakeProc()),
                mock.patch.object(check, "_communicate_with_rusage", side_effect=fake_comm),
                mock.patch.object(check, "_stray_pgrp_processes", return_value=[]),
                mock.patch.object(check.sys, "stderr", stderr_buf),
            ):
                ev = runner.render_observed(film_dir, wait_load_gate=8.0, wait_label="a rep 1/5")

        self.assertEqual(sleeps, [5.0] * 7)
        self.assertEqual(ev.start_load1, 7.9)
        self.assertAlmostEqual(ev.wall_seconds, 0.42, places=6)
        budget = check._parse_budget(None, unit="sentence")
        d_one = _make_derived(spoken={3: [0]}, file_changed=[3], film_changed=True)
        ok, status, limit = check._evaluate_time_budget(
            "a", 5, d_one, ev.wall_seconds, [ev.start_load1], 0.5, budget, load_gate=8.0,
        )
        self.assertTrue(ok, status)
        self.assertEqual(status, "ok")
        self.assertEqual(limit, 4.0)
        lines = [ln for ln in stderr_buf.getvalue().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("35.0s", lines[0])

    def test_render_observed_never_drops_reports_not_timed_and_excludes_wait(self) -> None:
        import io
        import tempfile
        from unittest import mock

        now, sleeps, fake_mono, fake_sleep = self._make_fake_clock(start=10.0)
        loads = self._make_load_reader([15.0])
        stderr_buf = io.StringIO()

        class _FakeProc:
            pid = 424243
            returncode = 0

        def fake_comm(proc, timeout):
            now[0] += 0.35
            return ("", "", 0.05)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            co = self._make_dummy_checkout(td_path)
            film_dir = td_path / "film"
            film_dir.mkdir()
            (film_dir / "plan.txt").write_text("T test\n")
            runner = check.ToolRunner(co)

            with (
                mock.patch.object(check.os, "getloadavg", loads),
                mock.patch.object(check.time, "monotonic", fake_mono),
                mock.patch.object(check.time, "sleep", fake_sleep),
                mock.patch.object(check.subprocess, "Popen", return_value=_FakeProc()),
                mock.patch.object(check, "_communicate_with_rusage", side_effect=fake_comm),
                mock.patch.object(check, "_stray_pgrp_processes", return_value=[]),
                mock.patch.object(check.sys, "stderr", stderr_buf),
            ):
                ev = runner.render_observed(film_dir, wait_load_gate=8.0, wait_label="l rep 1/5")

        self.assertEqual(len(sleeps), 120)
        self.assertEqual(sum(sleeps), 600.0)
        self.assertEqual(ev.start_load1, 15.0)
        self.assertAlmostEqual(ev.wall_seconds, 0.35, places=6)
        budget = check._parse_budget(None, unit="sentence")
        ok, status, limit = check._evaluate_time_budget(
            "l", 5, _make_derived(), ev.wall_seconds, [ev.start_load1], 0.5, budget, load_gate=8.0,
        )
        self.assertFalse(ok)
        self.assertEqual(status, "not timed: load 15.00")
        self.assertEqual(limit, 1.0)
        lines = [ln for ln in stderr_buf.getvalue().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("600.0s", lines[0])
        self.assertIn("timed out", lines[0])

    def test_make_check_waits_before_each_timed_run_and_excludes_wait(self) -> None:
        import io
        import tempfile
        from unittest import mock
        import make_check

        class _NoopThread:
            def __init__(self, *args, **kwargs):
                pass

            def start(self) -> None:
                pass

            def join(self, timeout=None) -> None:
                pass

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            co = self._make_dummy_checkout(td_path)
            runner = check.ToolRunner(co)
            delays = make_check.load_delays_from_times_jsonl(make_check.DEFAULT_DELAYS)

            # (a) + (c): load drops after 8 polls (40s) -> timed, 40s wait excluded from ch1/film times
            now1, sleeps1, mono1, sleep1 = self._make_fake_clock(start=20.0)
            loads1 = self._make_load_reader([13.0, 12.0, 11.0, 10.0, 9.5, 9.0, 8.5, 8.2, 7.5])
            stderr1 = io.StringIO()

            class _FakeProc1:
                pid = 515151
                returncode = 0

                def communicate(self, timeout=None):
                    now1[0] += 2.25
                    return ("", "")

            with (
                mock.patch.object(check.os, "getloadavg", loads1),
                mock.patch.object(check.time, "monotonic", mono1),
                mock.patch.object(check.time, "sleep", sleep1),
                mock.patch.object(make_check.time, "monotonic", mono1),
                mock.patch.object(make_check.subprocess, "Popen", return_value=_FakeProc1()),
                mock.patch.object(make_check.threading, "Thread", _NoopThread),
                mock.patch.object(make_check, "_probe_usable_chapter", return_value=True),
                mock.patch.object(check, "_stray_pgrp_processes", return_value=[]),
                mock.patch.object(check.sys, "stderr", stderr1),
            ):
                ch1_s, film_s, start_l1, _ = make_check._run_offline_make(
                    runner, make_check.SCREEN_FIXTURE, td_path / "m1", delays, 0.0, td_path / "w1",
                    wait_load_gate=8.0, wait_label="make_check tool run 1/3",
                )
            self.assertEqual(sleeps1, [5.0] * 8)
            self.assertEqual(start_l1, 7.5)
            self.assertAlmostEqual(ch1_s, 2.25, places=6)
            self.assertAlmostEqual(film_s, 2.25, places=6)
            self.assertEqual(len([ln for ln in stderr1.getvalue().splitlines() if ln.strip()]), 1)

            # (b) + (c): load never drops -> waits 600s, still excludes wait, reports load > gate
            now2, sleeps2, mono2, sleep2 = self._make_fake_clock(start=20.0)
            loads2 = self._make_load_reader([12.5])
            stderr2 = io.StringIO()

            class _FakeProc2:
                pid = 515152
                returncode = 0

                def communicate(self, timeout=None):
                    now2[0] += 2.25
                    return ("", "")

            with (
                mock.patch.object(check.os, "getloadavg", loads2),
                mock.patch.object(check.time, "monotonic", mono2),
                mock.patch.object(check.time, "sleep", sleep2),
                mock.patch.object(make_check.time, "monotonic", mono2),
                mock.patch.object(make_check.subprocess, "Popen", return_value=_FakeProc2()),
                mock.patch.object(make_check.threading, "Thread", _NoopThread),
                mock.patch.object(make_check, "_probe_usable_chapter", return_value=True),
                mock.patch.object(check, "_stray_pgrp_processes", return_value=[]),
                mock.patch.object(check.sys, "stderr", stderr2),
            ):
                ch1_s2, film_s2, start_l2, _ = make_check._run_offline_make(
                    runner, make_check.SCREEN_FIXTURE, td_path / "m2", delays, 0.0, td_path / "w2",
                    wait_load_gate=8.0, wait_label="make_check base run 1/3",
                )
            self.assertEqual(len(sleeps2), 120)
            self.assertEqual(sum(sleeps2), 600.0)
            self.assertEqual(start_l2, 12.5)
            self.assertAlmostEqual(ch1_s2, 2.25, places=6)
            self.assertAlmostEqual(film_s2, 2.25, places=6)
            self.assertEqual(len([ln for ln in stderr2.getvalue().splitlines() if ln.strip()]), 1)

            # run_make_check passes wait_load_gate to EVERY timed make run including run 0
            seen_gates: list[tuple[float | None, str]] = []

            def fake_make(*args, wait_load_gate=None, wait_label="", **kwargs):
                seen_gates.append((wait_load_gate, wait_label))
                return (60.0, 85.0, 7.5, [])

            with (
                mock.patch.object(make_check, "_resolve_baseline", return_value=(co, None, "mock")),
                mock.patch.object(make_check, "_run_offline_make", side_effect=fake_make),
                mock.patch.object(check, "_loadavg", return_value=(1.0, 1.0, 1.0)),
                mock.patch.object(make_check.sys, "stderr", io.StringIO()),
            ):
                rep_ok = make_check.run_make_check(
                    tool=co, against=co, delay_scale=0.0, timing_runs=2, load_gate=8.0, phase="time",
                )
            self.assertTrue(rep_ok.passed, rep_ok.summary)
            self.assertTrue(rep_ok.regression_ok, rep_ok.regression_detail)
            self.assertEqual([g for g, _ in seen_gates], [8.0, 8.0, 8.0, 8.0])

            def fake_make_high_load(*args, wait_load_gate=None, wait_label="", **kwargs):
                return (60.0, 85.0, 12.5, [])

            with (
                mock.patch.object(make_check, "_resolve_baseline", return_value=(co, None, "mock")),
                mock.patch.object(make_check, "_run_offline_make", side_effect=fake_make_high_load),
                mock.patch.object(check, "_loadavg", return_value=(12.5, 12.5, 12.5)),
                mock.patch.object(make_check.sys, "stderr", io.StringIO()),
            ):
                rep_notmd = make_check.run_make_check(
                    tool=co, against=co, delay_scale=0.0, timing_runs=2, load_gate=8.0, phase="time",
                )
            self.assertFalse(rep_notmd.passed)
            self.assertFalse(rep_notmd.regression_ok)
            self.assertEqual(rep_notmd.regression_detail, "not timed: load 12.50 > 8.00")

    def test_run_scenario_passes_load_gate_to_every_timed_repetition_only(self) -> None:
        import subprocess
        import tempfile
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            co = self._make_dummy_checkout(td_path)
            runner = check.ToolRunner(co)

            fixture = td_path / "fx"
            fixture.mkdir()
            (fixture / "plan.txt").write_text("T Test\nH 1 Ch1\n")
            (fixture / "ch1.txt").write_text("S hello\n")

            base_dir = td_path / "base"
            base_dir.mkdir()
            (base_dir / "plan.txt").write_text("T Test\nH 1 Ch1\n")
            (base_dir / "ch1.txt").write_text("S hello\n")
            for name in ("ch1.mp4", "film.mp4", "film.json", "sfx.wav"):
                (base_dir / name).write_bytes(b"same")
            base_insp = {
                "chapters": [{
                    "chapter": 1, "frames": 2, "svg_hashes": ["a" * 16, "b" * 16],
                    "sound_samples": 1600, "sound_sha256": "0" * 64, "fx_sha256": "1" * 64,
                }]
            }
            base_dec = {
                "ch1.mp4": ([("0", "p0"), ("1", "p1")], "MD5=same"),
                "film.mp4": ([("0", "p0"), ("1", "p1")], "MD5=same"),
            }
            cache_key = (fixture.resolve(), "plain")
            base_cache = {
                cache_key: {
                    "dir": base_dir,
                    "inspect": base_insp,
                    "inspect_errs": [],
                    "decoded": base_dec,
                    "decoded_errs": [],
                    "noop_cpu": 0.1,
                    "noop_wall": 0.2,
                }
            }
            clean_base_cache = {
                cache_key: {
                    "dir": base_dir,
                    "inspect": base_insp,
                    "inspect_errs": [],
                    "decoded": base_dec,
                    "decoded_errs": [],
                }
            }
            sc_refusal = {
                "id": "r",
                "name": "missing chapter file refused",
                "fixture": fixture,
                "variant": "missing ch1",
                "expectation": check.Expectation("refuse", "refuse", frozenset(), expect_differs_from_base=False),
                "expect_refusal": True,
                "apply": lambda d: (d / "ch1.txt").unlink(),
            }
            sc_noop = {
                "id": "l",
                "name": "no-op second render",
                "fixture": fixture,
                "variant": "noop",
                "expectation": check.Expectation("none", "none", frozenset(), expect_differs_from_base=False),
                "strict_noop": True,
                "apply": lambda d: None,
            }

            seen_gates: list[tuple[str, float | None]] = []

            def make_fake_render(rc: int):
                def _fake(film_dir, **kwargs):
                    seen_gates.append((kwargs.get("wait_label", ""), kwargs.get("wait_load_gate")))
                    snap = check._full_folder_snapshot(film_dir)
                    return check.RenderEvidence(
                        wall_seconds=0.25,
                        cpu_seconds=0.05,
                        start_load1=7.5,
                        pgid=999999,
                        stray_procs=[],
                        immediate_out_snap=check._delivered_outputs_snapshot(film_dir),
                        proc=subprocess.CompletedProcess(["film"], rc, "", ""),
                        records=[],
                        times_append_ok=True,
                        before_full_snap=snap,
                        after_full_snap=snap,
                        wrapper=check.WrapperSummary(),
                    )
                return _fake

            with (
                mock.patch.object(runner, "render_observed", side_effect=make_fake_render(1)),
                mock.patch.object(check, "_stray_pgrp_processes", return_value=[]),
            ):
                res_timed, _ = check._run_scenario(
                    sc_refusal, runner, runner, base_cache, clean_base_cache, td_path / "work_rt",
                    repeat=3, require_inspect=True, load_gate=8.0, check_time=True, keep_inc_dir=False,
                )
                res_untimed, _ = check._run_scenario(
                    sc_refusal, runner, runner, base_cache, clean_base_cache, td_path / "work_ru",
                    repeat=2, require_inspect=True, load_gate=8.0, check_time=False, keep_inc_dir=False,
                )

            self.assertTrue(res_timed.time_ok, res_timed.time_status)
            self.assertEqual([g for _, g in seen_gates[:3]], [8.0, 8.0, 8.0])
            self.assertEqual([g for _, g in seen_gates[3:]], [None, None])
            self.assertEqual(res_untimed.time_status, "untimed")

            seen_gates.clear()
            with (
                mock.patch.object(runner, "render_observed", side_effect=make_fake_render(0)),
                mock.patch.object(runner, "inspect_verified", return_value=(base_insp, [])),
                mock.patch.object(check, "_decode_all_mp4s", return_value=(base_dec, [])),
                mock.patch.object(check, "_stray_pgrp_processes", return_value=[]),
            ):
                res_l_timed, _ = check._run_scenario(
                    sc_noop, runner, runner, base_cache, clean_base_cache, td_path / "work_lt",
                    repeat=3, require_inspect=True, load_gate=8.0, check_time=True, keep_inc_dir=False,
                )
                res_l_untimed, _ = check._run_scenario(
                    sc_noop, runner, runner, base_cache, clean_base_cache, td_path / "work_lu",
                    repeat=2, require_inspect=True, load_gate=8.0, check_time=False, keep_inc_dir=False,
                )

            self.assertTrue(res_l_timed.time_ok, res_l_timed.time_status)
            self.assertEqual([g for _, g in seen_gates[:3]], [8.0, 8.0, 8.0])
            self.assertEqual([g for _, g in seen_gates[3:]], [None, None])
            self.assertEqual(res_l_untimed.time_status, "untimed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
