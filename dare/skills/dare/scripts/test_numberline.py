#!/usr/bin/env python3
"""Tests for numberline.py: dots land on the right ticks, ratios read right, bad input stops."""
import os
import subprocess
import sys
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "numberline.py")


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)


class NumberLine(unittest.TestCase):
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

    def test_unknown_unit_stops_with_a_message(self):
        r = run("today=3 parsecs")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unknown unit", r.stderr)


if __name__ == "__main__":
    unittest.main()
