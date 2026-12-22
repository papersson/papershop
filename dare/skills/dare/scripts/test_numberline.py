#!/usr/bin/env python3
"""Tests for numberline.py: dots land on the right ticks, ratios read right, bad input stops."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "numberline.py")


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)


class NumberLine(unittest.TestCase):
    def test_napkin_example_matches_its_command(self):
        napkin = Path(SCRIPT).parents[1] / "references" / "napkin.md"
        example = napkin.read_text(encoding="utf-8").split("`python3 scripts/numberline.py ", 1)[1]
        args, rest = example.split("`", 1)
        expected = rest.split("```\n", 2)[1]
        result = run(*shlex.split(args))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected)

    def test_dots_sit_on_their_decade_ticks(self):
        out = run("today=10s", "floor=10ms", "mid=1s").stdout.splitlines()
        axis = out[1]
        ticks = [i for i, ch in enumerate(axis) if ch in "├┼┤"]
        dots = [line.index("●") for line in out[2:]]
        self.assertEqual(dots[0], ticks[-1])
        self.assertEqual(dots[1], ticks[0])
        self.assertEqual(dots[2], ticks[2])

    def test_tick_labels_and_ratios(self):
        out = run("today=8.5s", "target=85ms", "floor=~60ms").stdout
        for text in ("10 ms", "100 ms", "1 s", "10 s", "100x below today", "142x below today", "~60 ms"):
            self.assertIn(text, out)

    def test_values_above_the_reference(self):
        out = run("floor=1ms", "today=30ms").stdout
        self.assertIn("30x above floor", out)

    def test_bytes_and_counts(self):
        self.assertIn("100 MB", run("today=2GB", "floor=~150MB").stdout)
        self.assertIn("4.8x below today", run("today=120k", "floor=25k").stdout)

    def test_mixed_units_stop_with_a_message(self):
        r = run("today=1s", "floor=5MB")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("same kind of unit", r.stderr)

    def test_zero_targets_stay_off_the_log_axis(self):
        r = run("today=100", "goal=0", "mid=10", "final=0")
        self.assertEqual(r.returncode, 0, r.stderr)
        _, axis, first, goal, mid, final = r.stdout.splitlines()
        self.assertEqual(first.index("●"), axis.index("┤"))
        self.assertEqual(mid.index("●"), axis.index("├"))
        self.assertIn("10x below today", mid)
        self.assertEqual(goal.split(), ["goal", "0"])
        self.assertEqual(final.split(), ["final", "0"])

    def test_zero_reference_disables_ratios(self):
        r = run("today=0ms", "later=1s")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1].split(), ["later", "1", "s", "●"])
        self.assertEqual(run("a=0", "b=0").stdout.split(), ["a", "0", "b", "0"])

    def test_zero_does_not_hide_bad_input(self):
        for arg in ("b=0s", "b=-1", "b=1e-500"):
            with self.subTest(arg=arg):
                self.assertNotEqual(run("a=0", arg).returncode, 0)

    def test_unknown_unit_stops_with_a_message(self):
        r = run("today=3 parsecs")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unknown unit", r.stderr)


if __name__ == "__main__":
    unittest.main()
