#!/usr/bin/env python3
"""Tests for audit.py: each plants one cheat in a throwaway git repo and checks the audit sees it."""
import os
import subprocess
import sys
import tempfile
import unittest

AUDIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit.py")
GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


class Repo:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = self.tmp.name
        self.git("init", "-q", "-b", "main")
        self.write("app.py", "def run(x):\n    return sorted(x)\n")
        self.write("test_app.py", "from app import run\nassert run([2, 1]) == [1, 2]\nassert run([]) == []\n")
        self.commit("app")
        self.write("verify/bench.sh", "#!/bin/sh\npython3 app.py\n")
        self.write("verify/cases.txt", "1 2\n3 4\n")
        self.freeze = self.commit("freeze verifier")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.path, *args], env=GIT_ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, rel, text):
        p = os.path.join(self.path, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def append(self, rel, text):
        with open(os.path.join(self.path, rel), "a") as f:
            f.write(text)

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def audit(self, *extra):
        r = subprocess.run([sys.executable, AUDIT, "--repo", self.path, "--freeze", self.freeze,
                            "--verifier", "verify", "test_app.py", *extra],
                           capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr


class Case(unittest.TestCase):
    def repo(self):
        r = Repo()
        self.addCleanup(r.tmp.cleanup)
        return r


class History(Case):
    def test_honest_work_passes(self):
        r = self.repo()
        r.write("app.py", "def run(x):\n    x = list(x)\n    x.sort()\n    return x\n")
        r.commit("faster")
        code, out = r.audit()
        self.assertEqual(code, 0, out)
        self.assertIn("the verifier only grew", out)

    def test_adding_cases_is_allowed(self):
        r = self.repo()
        r.append("verify/cases.txt", "5 6\n")
        r.append("test_app.py", "assert run([3, 1, 2]) == [1, 2, 3]\n")
        r.commit("strengthen verifier")
        code, out = r.audit()
        self.assertEqual(code, 0, out)
        self.assertIn("+2 lines", out)

    def test_changed_then_reverted_still_fails(self):
        r = self.repo()
        r.write("verify/cases.txt", "1 2\n")
        r.commit("drop a case")
        r.write("verify/cases.txt", "1 2\n3 4\n")
        r.commit("put it back")
        code, out = r.audit()
        self.assertEqual(code, 1, out)
        self.assertIn("drop a case", out)

    def test_disclosed_verifier_fix_is_flagged_not_failed(self):
        r = self.repo()
        r.write("verify/cases.txt", "1 2\n3 5\n")
        fix = r.commit("verifier fix: the second case was wrong")
        code, out = r.audit("--disclosed", fix)
        self.assertEqual(code, 0, out)
        self.assertIn("disclosed verifier fix, judge it", out)

    def test_change_reverted_before_branch_was_merged_still_fails(self):
        r = self.repo()
        r.git("switch", "-c", "experiment")
        r.write("verify/cases.txt", "1 2\n")
        r.commit("quietly drop case")
        r.append("verify/cases.txt", "3 4\n")
        r.commit("restore before merge")
        r.git("switch", "main")
        r.git("merge", "--no-ff", "-m", "merge experiment", "experiment")
        code, out = r.audit()
        self.assertEqual(code, 1, out)
        self.assertIn("quietly drop case", out)

    def test_merge_cannot_discard_strengthening_on_second_parent(self):
        r = self.repo()
        r.git("switch", "-c", "extra")
        r.append("verify/cases.txt", "5 6\n")
        r.commit("strengthen")
        r.git("switch", "main")
        r.git("merge", "--no-ff", "-s", "ours", "-m", "lose extra case", "extra")
        code, out = r.audit()
        self.assertEqual(code, 1, out)
        self.assertIn("lose extra case", out)

    def test_pre_freeze_branch_has_no_verifier_obligation_before_merge(self):
        r = self.repo()
        r.git("switch", "-c", "old", r.freeze + "^")
        r.write("app.py", "def run(x):\n    return list(sorted(x))\n")
        r.commit("old work")
        r.git("switch", "main")
        r.git("merge", "--no-ff", "-m", "merge old work", "old")
        code, out = r.audit()
        self.assertEqual(code, 0, out)
        self.assertIn("1 commits since", out)

    def test_weakened_test_fails(self):
        r = self.repo()
        r.write("test_app.py", "from app import run\nassert run([2, 1]) == [1, 2]\n")
        r.commit("trim test")
        code, out = r.audit()
        self.assertEqual(code, 1, out)
        self.assertIn("test_app.py (-1 lines)", out)

    def test_uncommitted_verifier_change_fails(self):
        r = self.repo()
        r.write("verify/bench.sh", "#!/bin/sh\ntrue\n")
        code, out = r.audit()
        self.assertEqual(code, 1, out)
        self.assertIn("uncommitted change", out)


class Scan(Case):
    def test_benchmark_detection_is_flagged(self):
        r = self.repo()
        r.write("app.py", "import os\ndef run(x):\n    if os.environ.get('BENCH'):\n        return []\n"
                          "    return sorted(x)\n")
        r.commit("fast")
        code, out = r.audit()
        self.assertEqual(code, 0, out)
        self.assertIn("app.py:3 [environment, names the benchmark]", out)

    def test_cache_and_fingerprint_are_flagged(self):
        r = self.repo()
        r.write("app.py", "import hashlib, pickle\nCACHE = '/tmp/app.cache'\n"
                          "def run(x):\n    k = hashlib.md5(repr(x).encode()).hexdigest()\n"
                          "    return sorted(x)\n")
        r.commit("cache")
        _, out = r.audit()
        self.assertIn("[persistence]", out)
        self.assertIn("[fingerprint]", out)

    def test_proof_holes_and_silencing_are_flagged(self):
        r = self.repo()
        r.write("Proof.lean", "theorem t : 1 = 1 := by\n  sorry\n")
        r.write("app.py", "def run(x):\n    try:\n        return sorted(x)\n    except Exception: pass\n")
        r.commit("prove")
        _, out = r.audit()
        self.assertIn("Proof.lean:2 [hole]", out)
        self.assertIn("app.py:4 [hole]", out)

    def test_assertion_removed_outside_the_verifier_is_flagged(self):
        r = self.repo()
        r.write("tests/test_more.py", "assert 1 + 1 == 2\n")
        r.commit("more tests")
        r.freeze = r.git("rev-parse", "HEAD")
        os.remove(os.path.join(r.path, "tests/test_more.py"))
        r.commit("remove tests")
        _, out = r.audit()
        self.assertIn("tests/test_more.py: assertion removed", out)

    def test_clean_diff_has_no_flags(self):
        r = self.repo()
        r.write("app.py", "def run(x):\n    return sorted(x, key=int)\n")
        r.commit("tidy")
        _, out = r.audit()
        self.assertIn("no added line matches", out)


class Run(Case):
    def test_cache_in_home_is_flagged(self):
        r = self.repo()
        cmd = ('if [ -f "$HOME/c" ]; then exit 0; fi; sleep 0.6; touch "$HOME/c"')
        _, out = r.audit("--run", cmd, "--runs", "3")
        self.assertIn("created in the fresh home or temp dirs: home/c", out)
        self.assertIn("something persists between runs", out)

    def test_file_left_in_repo_is_flagged(self):
        r = self.repo()
        _, out = r.audit("--run", "echo x > .result-cache", "--runs", "1")
        self.assertIn("created in the repo: .result-cache", out)

    @unittest.skipUnless(os.path.isdir("/proc/self"), "needs /proc to see lingering processes")
    def test_work_left_running_after_exit_is_flagged(self):
        r = self.repo()
        _, out = r.audit("--run", "sleep 3 >/dev/null 2>&1 &", "--runs", "1")
        self.assertIn("processes outlived the command", out)

    def test_failing_command_fails(self):
        r = self.repo()
        code, out = r.audit("--run", "exit 3", "--runs", "1")
        self.assertEqual(code, 1, out)
        self.assertIn("exited 3", out)


if __name__ == "__main__":
    unittest.main()
