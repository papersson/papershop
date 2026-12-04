#!/usr/bin/env python3
"""Fault-injection tests proving visually-explain/incremental/check.py is not vacuous.

Plants three faults in throwaway copies of the tool (never touching the real checkout):
1. A cache key that leaves out a real input (chapter text), giving a stale film.
2. A cache key with an input too many (monotonic timestamp), causing unnecessary rebuilds.
3. A step that reruns needlessly (unconditional chN.mp4 remux on a no-op render, plus a
   duplicate step execution).

Verifies that check.py catches each fault with the expected failure mode and diagnostic.
"""
from __future__ import annotations

import json
import os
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


def _run_check(tool_dir: Path, only: str, json_out: Path) -> tuple[int, dict, str, str]:
    cmd = [
        sys.executable,
        str(HERE / "check.py"),
        "--tool",
        str(tool_dir),
        "--film",
        str(FIGURE_FIXTURE),
        "--only",
        only,
        "--repeat",
        "1",
        "--json",
        str(json_out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if not json_out.is_file():
        raise AssertionError(
            f"check.py did not write {json_out} (rc={proc.returncode}):\n"
            f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
        )
    data = json.loads(json_out.read_text())
    return proc.returncode, data, proc.stdout, proc.stderr


def _patch_file(path: Path, target: str, replacement: str) -> None:
    text = path.read_text()
    if target not in text:
        raise AssertionError(f"patch target not found in {path}: {target!r}")
    path.write_text(text.replace(target, replacement, 1))


class TestCheckNotVacuous(unittest.TestCase):
    """Each test compares a baseline throwaway copy against a fault-injected throwaway copy."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="ve-test-check-")
        cls.work = Path(cls._tmp.name)
        cls.base_tool = check._copy_tool_checkout(check.DEFAULT_TOOL, cls.work / "tool_base")
        cls.base_a_code, cls.base_a, _, _ = _run_check(
            cls.base_tool, "a", cls.work / "base_a.json",
        )
        cls.base_l_code, cls.base_l, _, _ = _run_check(
            cls.base_tool, "l", cls.work / "base_l.json",
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_fault_1_missing_input_in_key_gives_stale_film(self) -> None:
        """Leaving chapter `text` out of the chapter cache key serves a stale film; check.py catches it."""
        base_sc = self.base_a["scenarios"][0]
        self.assertTrue(base_sc["consistent"], f"baseline scenario a should be consistent: {base_sc}")

        faulty_tool = check._copy_tool_checkout(check.DEFAULT_TOOL, self.work / "tool_fault1")
        make_py = faulty_tool / "visually-explain" / "film" / "make.py"
        _patch_file(
            make_py,
            "k = folder.key(story.plan_text(film.plan), str(n), text,",
            "k = folder.key(story.plan_text(film.plan), str(n),",
        )

        code, data, _, _ = _run_check(faulty_tool, "a", self.work / "fault1_a.json")
        sc = data["scenarios"][0]
        self.assertNotEqual(code, 0)
        self.assertFalse(sc["consistent"], "expected consistency failure on stale chapter cache")
        self.assertNotEqual(sc["first_diff"], "none")
        self.assertFalse(sc["differs_from_base"], "stale cache should match old base film instead of changed text")

    def test_fault_2_extra_input_in_key_rebuilds_unchanged_chapter(self) -> None:
        """Adding an extraneous input (`time.time_ns()`) to the chapter cache key breaks minimality on no-op."""
        base_sc = self.base_l["scenarios"][0]
        self.assertEqual(
            base_sc["ran_build_steps"],
            ["film"],
            f"baseline no-op should not rebuild ch1 stages: {base_sc['ran_build_steps']}",
        )

        faulty_tool = check._copy_tool_checkout(check.DEFAULT_TOOL, self.work / "tool_fault2")
        make_py = faulty_tool / "visually-explain" / "film" / "make.py"
        _patch_file(
            make_py,
            "k = folder.key(story.plan_text(film.plan), str(n), text,",
            "k = folder.key(story.plan_text(film.plan), str(n), text, str(time.time_ns()),",
        )

        code, data, _, _ = _run_check(faulty_tool, "l", self.work / "fault2_l.json")
        sc = data["scenarios"][0]
        self.assertNotEqual(code, 0)
        self.assertFalse(sc["chapter_minimal"])
        rebuilt = {"ch1 stage", "ch1 frames", "ch1 audio", "ch1 file"}
        self.assertTrue(
            rebuilt <= set(sc["unexpected_steps"]),
            f"expected {rebuilt} in unexpected_steps, got {sc['unexpected_steps']}",
        )

    def test_fault_3_step_reruns_needlessly_and_duplicate_step(self) -> None:
        """Bypassing the chN.mp4 freshness check (and running chN file twice) is caught by minimality."""
        base_sc = self.base_l["scenarios"][0]
        self.assertNotIn("ch1 file", base_sc["ran_build_steps"])

        faulty_tool = check._copy_tool_checkout(check.DEFAULT_TOOL, self.work / "tool_fault3")
        make_py = faulty_tool / "visually-explain" / "film" / "make.py"
        _patch_file(
            make_py,
            "    if fresh or entry != film.f.made_from(n):  # a chapter whose text was edited is made again, even when kept\n"
            "        film.f.made(n, None)  # no record while the file is being replaced: a run killed now is repaired by the next\n"
            "        await film.step(f\"ch{n} file\", asyncio.to_thread(frames.join, [entry / \"pic.mp4\"], [entry / \"sound.m4a\"],\n"
            "                                                         film.f / f\"ch{n}.mp4\"), [f\"ch{n} frames\", f\"ch{n} audio\"])\n"
            "        film.f.made(n, entry)",
            "    if True:\n"
            "        film.f.made(n, None)\n"
            "        for _dup in range(2):\n"
            "            await film.step(f\"ch{n} file\", asyncio.to_thread(frames.join, [entry / \"pic.mp4\"], [entry / \"sound.m4a\"],\n"
            "                                                             film.f / f\"ch{n}.mp4\"), [f\"ch{n} frames\", f\"ch{n} audio\"])\n"
            "        film.f.made(n, entry)",
        )

        code, data, _, _ = _run_check(faulty_tool, "l", self.work / "fault3_l.json")
        sc = data["scenarios"][0]
        self.assertNotEqual(code, 0)
        self.assertFalse(sc["chapter_minimal"])
        self.assertIn("ch1 file", sc["unexpected_steps"])
        self.assertIn("ch1 file", sc["duplicate_steps"])


if __name__ == "__main__":
    t0 = time.monotonic()
    runner = unittest.TextTestRunner(verbosity=2)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestCheckNotVacuous)
    res = runner.run(suite)
    print(f"elapsed={time.monotonic() - t0:.2f}s loadavg={tuple(round(x, 2) for x in os.getloadavg())}")
    sys.exit(0 if res.wasSuccessful() else 1)
