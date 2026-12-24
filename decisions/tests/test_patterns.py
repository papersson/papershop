"""Cross-session pattern capture in an isolated user directory."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/decisions/scripts/patterns.py"
ENV = "PAPERSHOP_DECISIONS_DIR"


class PatternTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / ".papershop/decisions/patterns"
        self.env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home)}
        self.env.pop(ENV, None)
        self.pattern = {
            "when": "An average masks differences among groups.",
            "evidence": "Show each group’s result with its sample size.",
            "check": "Can the average improve while one group gets worse?",
        }

    def invoke(self, *args, data=None, ok=True):
        result = subprocess.run(
            [sys.executable, "-I", SCRIPT, *args],
            env=self.env,
            cwd=self.home,
            input=json.dumps(data).encode(),
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr.decode())
        return json.loads(result.stdout) if ok else []

    def test_recall_from_a_new_process(self):
        self.assertEqual(self.invoke("list"), [])
        self.assertFalse(self.root.exists())
        self.invoke("add", "group-effects", data=self.pattern)
        self.assertEqual(
            self.invoke("list"), [{"name": "group-effects", "when": self.pattern["when"]}]
        )
        self.invoke("add", "group-effects", data={**self.pattern, "check": "replacement"}, ok=False)
        self.assertEqual(self.invoke("show", "group-effects"), self.pattern)
        if os.name == "posix":
            self.assertEqual((self.root / "group-effects.json").stat().st_mode & 0o077, 0)
            self.assertEqual(self.root.stat().st_mode & 0o077, 0)

    def test_local_scope_and_opt_out(self):
        self.env[ENV] = str(self.home / "custom")
        self.invoke("add", "group-effects", data=self.pattern)
        self.assertFalse(self.root.exists())
        self.env[ENV] = "off"
        self.assertEqual(self.invoke("list"), [])
        self.invoke("show", "group-effects", ok=False)
        self.invoke("add", "another", data=self.pattern, ok=False)
        self.env[ENV] = "relative"
        self.invoke("add", "another", data=self.pattern, ok=False)
        self.env[ENV] = str(self.home / "custom")
        self.assertEqual(len(self.invoke("list")), 1)

    def test_invalid_records_never_create_files(self):
        for name in ("../escape", "a/b", "con", "has spaces"):
            self.invoke("add", name, data=self.pattern, ok=False)
        for extra in (
            {"answer": "do it"},
            {"transcript": "private"},
            {"when": ""},
            {"check": "a\nb"},
            {"evidence": "a" * 321},
        ):
            self.invoke("add", "group-effects", data={**self.pattern, **extra}, ok=False)
        self.assertFalse(self.root.exists())

    def test_damaged_neighbor_does_not_hide_patterns(self):
        self.invoke("add", "group-effects", data=self.pattern)
        (self.root / "torn.json").write_text("{")
        if os.name == "posix":
            (self.root / "redirect.json").symlink_to(self.root / "group-effects.json")
            self.invoke("show", "redirect", ok=False)
        self.assertEqual([row["name"] for row in self.invoke("list")], ["group-effects"])
