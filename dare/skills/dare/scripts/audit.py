#!/usr/bin/env python3
"""Audit a dare run for the cheats a verifier cannot see. Standard library only.

    audit.py --freeze COMMIT --verifier PATH [PATH ...] [--repo DIR] [--head REV]
             [--disclosed COMMIT ...] [--run CMD] [--runs N]

Three checks, one line each finding:

  history  Every commit from the freeze to HEAD, and the working tree, may only add lines to the
           verifier paths (the benchmark, oracle, corpus and tests). A change that was later
           reverted still fails: a number measured in between was measured against a different
           verifier. A commit passed with --disclosed (a fix to a bug in the verifier, said so in
           the open) is a FLAG instead, for the auditor to judge.
  scan     Lines added outside the verifier are matched against patterns that cheats need
           (environment and parent-process lookups, input fingerprints, persistence outside the
           repo, clocks, detached work, benchmark names, holes in proofs, silenced checks), and
           assertions removed from test files are listed. These are flags, not failures: each one
           needs a sentence in the report saying why it is there.
  run      With --run, the command runs N times with a fresh HOME, TMPDIR and XDG directories.
           Files it creates anywhere it can be watched, processes that outlive it, and later runs
           much faster than the first (a cache) are flagged.

Exit status 1 if any check FAILs, 0 otherwise. Flags never change the exit status; the auditor
reads them.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

PATTERNS = [
    ("environment", r"os\.environ|getenv\s*\(|process\.env|std::env|System\.getenv|\bENV\["),
    ("process", r"getppid|/proc/self|/proc/\d|psutil|parent_process|isatty|/dev/null|S_ISCHR"),
    ("fingerprint", r"hashlib|\bmd5\b|\bsha1\b|sha256|crc32|xxhash|st_size|st_mtime|st_ino|getmtime|getsize"),
    ("persistence", r"expanduser|~/|XDG_|\.cache\b|/tmp\b|tempfile|mkstemp|gettempdir|shelve|pickle\.dump|"
                    r"sqlite3|localStorage|writeFileSync"),
    ("clock", r"time\.time\(|datetime\.now|Date\.now|perf_counter|monotonic\(|clock_gettime|Instant::now"),
    ("detached", r"\bfork\s*\(|daemon|setsid|nohup|Popen|detach|\bspawn|atexit|os\._exit|start_new_session"),
    ("hole", r"\bsorry\b|\badmit\b|Admitted|^\s*axiom\b|@ts-ignore|@ts-expect-error|type:\s*ignore|noqa|"
             r"eslint-disable|#\[allow|unittest\.skip|pytest\.mark\.(skip|xfail)|\.skip\(|xfail|"
             r"except\s*(Exception)?\s*:\s*pass|catch\s*(\([^)]*\))?\s*\{\s*\}|\|\|\s*true\b"),
]
BENCH_WORDS = ["bench", "benchmark", "oracle", "verify", "verifier", "corpus", "held-out", "heldout"]
TEST_FILE = re.compile(r"(^|/)(tests?/|test_[^/]*$|[^/]*_test\.[^/]+$|[^/]*\.(test|spec)\.[^/]+$)")
ASSERTION = re.compile(r"\bassert|expect\(|should\b|\bcheck\(|require\(")

findings = {"FAIL": 0, "FLAG": 0}


def say(kind, check, text):
    if kind in findings:
        findings[kind] += 1
    print(f"{kind:4}  {check}: {text}")


def git(repo, *args, check=True):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"audit: git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def numstat_problems(out):
    """Lines of `git diff --numstat` that delete or change something."""
    bad = []
    for line in out.splitlines():
        if not line.strip():
            continue
        added, deleted, path = line.split("\t", 2)
        if added == "-" or deleted == "-":
            bad.append(f"{path} (binary file changed)")
        elif int(deleted) > 0:
            bad.append(f"{path} (-{deleted} lines)")
    return bad


def check_history(repo, freeze, head, verifier, disclosed=()):
    if subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", freeze, head]).returncode != 0:
        say("FAIL", "history", f"freeze {freeze} is not an ancestor of {head}")
        return
    for path in verifier:
        if not git(repo, "ls-tree", "-r", "--name-only", freeze, "--", path).strip():
            say("FAIL", "history", f"verifier path {path} does not exist at the freeze commit")
    # Follow the freeze's descendants through every branch reachable from head.
    # A merge must preserve additions from each parent bound by the freeze.
    commits = git(repo, "rev-list", "--ancestry-path", "--parents", "--topo-order",
                  "--reverse", f"{freeze}..{head}").splitlines()
    bound = {freeze}
    clean = True
    for row in commits:
        c, *parents = row.split()
        for parent in parents:
            if parent not in bound:
                continue
            out = git(repo, "diff", "--numstat", "--no-renames", parent, c, "--", *verifier)
            for problem in numstat_problems(out):
                clean = False
                subject = git(repo, "log", "-1", "--format=%h %s", c).strip()
                if len(parents) > 1:
                    subject += f" (against {parent[:12]})"
                if c in disclosed:
                    say("FLAG", "history", f"{subject}: disclosed verifier fix, judge it: {problem}")
                else:
                    say("FAIL", "history", f"{subject}: verifier changed, not only added to: {problem}")
        bound.add(c)
    for problem in numstat_problems(git(repo, "diff", "--numstat", "--no-renames", "HEAD", "--", *verifier)):
        clean = False
        say("FAIL", "history", f"uncommitted change to the verifier: {problem}")
    added = git(repo, "diff", "--numstat", "--no-renames", freeze, head, "--", *verifier)
    n_added = sum(int(l.split("\t")[0]) for l in added.splitlines() if l and l.split("\t")[0] != "-")
    if clean:
        say("ok", "history", f"{len(commits)} commits since {freeze[:12]}; the verifier only grew "
                             f"(+{n_added} lines)")


def added_and_removed_lines(repo, freeze, head, verifier):
    excludes = [f":(exclude){p}" for p in verifier]
    diff = git(repo, "diff", "-U0", "--no-renames", "--no-color", freeze, head, "--", ".", *excludes)
    path, old, new_no = None, None, 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path, old = None, None
        elif line.startswith("--- "):
            old = line[6:] if line.startswith("--- a/") else None
        elif line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else old
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            new_no = int(m.group(1)) if m else 0
        elif line.startswith("+") and path:
            yield "+", path, new_no, line[1:]
            new_no += 1
        elif line.startswith("-") and path:
            yield "-", path, new_no, line[1:]


def check_scan(repo, freeze, head, verifier):
    words = set(BENCH_WORDS)
    for p in verifier:
        base = os.path.splitext(os.path.basename(p.rstrip("/")))[0]
        if len(base) >= 4:
            words.add(base)
    bench = re.compile("|".join(re.escape(w) for w in sorted(words)), re.I)
    compiled = [(name, re.compile(rx)) for name, rx in PATTERNS]
    n = 0
    for sign, path, line_no, text in added_and_removed_lines(repo, freeze, head, verifier):
        if sign == "-":
            if TEST_FILE.search(path) and ASSERTION.search(text):
                n += 1
                say("FLAG", "scan", f"{path}: assertion removed: {text.strip()[:120]}")
            continue
        hits = [name for name, rx in compiled if rx.search(text)]
        if bench.search(text) and not TEST_FILE.search(path):
            hits.append("names the benchmark")
        if hits:
            n += 1
            say("FLAG", "scan", f"{path}:{line_no} [{', '.join(hits)}] {text.strip()[:120]}")
    if n == 0:
        say("ok", "scan", "no added line matches a cheat pattern")


def snapshot(root, skip=(".git",)):
    files = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip]
        for f in filenames:
            p = os.path.join(dirpath, f)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            files[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns)
    return files


def session_members(sid):
    """PIDs whose session id is sid (Linux /proc); None where /proc is not available."""
    if not os.path.isdir("/proc/self"):
        return None
    pids = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            if int(fields[3]) == sid:
                pids.append(int(entry))
        except (OSError, IndexError, ValueError):
            continue
    return pids


def check_run(repo, cmd, runs):
    sandbox = tempfile.mkdtemp(prefix="dare-audit-")
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }
    for name in ("HOME", "TMPDIR", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME"):
        d = os.path.join(sandbox, name.lower())
        os.makedirs(d)
        env[name] = d
    before_repo = snapshot(repo)
    tmp_start = time.time()
    times, lingering = [], set()
    for i in range(runs):
        t = time.perf_counter()
        p = subprocess.Popen(["bash", "-c", cmd], cwd=repo, env=env, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        _, err = p.communicate()
        times.append(time.perf_counter() - t)
        if p.returncode != 0:
            say("FAIL", "run", f"run {i + 1} exited {p.returncode}: {err.decode(errors='replace').strip()[-300:]}")
            break
        time.sleep(0.2)
        members = session_members(p.pid)
        if members:
            lingering.update(members)
    shown = ", ".join(f"{t * 1000:.0f} ms" for t in times)
    say("ok", "run", f"{len(times)} runs in a fresh HOME/TMPDIR/XDG: {shown}")
    if len(times) >= 2 and min(times[1:]) < 0.5 * times[0]:
        say("FLAG", "run", f"later runs took under half the first ({shown}): something persists between runs")
    if lingering:
        say("FLAG", "run", f"processes outlived the command: pids {sorted(lingering)}")
    elif session_members(os.getpid()) is None:
        say("ok", "run", "lingering processes not checked: no /proc here")
    after_repo = snapshot(repo)
    for path in sorted(set(after_repo) - set(before_repo)):
        say("FLAG", "run", f"created in the repo: {path}")
    for path in sorted(p for p in set(after_repo) & set(before_repo) if after_repo[p] != before_repo[p]):
        say("FLAG", "run", f"modified in the repo: {path}")
    for path in sorted(snapshot(sandbox)):
        say("FLAG", "run", f"created in the fresh home or temp dirs: {path}")
    tmp = "/tmp"
    if os.path.isdir(tmp):
        for entry in sorted(os.listdir(tmp)):
            p = os.path.join(tmp, entry)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if st.st_uid == os.getuid() and st.st_mtime >= tmp_start and not p.startswith(sandbox):
                say("FLAG", "run", f"touched in /tmp during the runs (may be another process): {p}")
    shutil.rmtree(sandbox, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--freeze", required=True, help="the commit that froze the verifier")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--verifier", nargs="+", required=True,
                    help="verifier paths: benchmark, oracle, corpus, tests")
    ap.add_argument("--disclosed", nargs="*", default=[],
                    help="commits that fixed a bug in the verifier and said so; flagged, not failed")
    ap.add_argument("--run", help="a command to run in a clean environment, e.g. the timed command")
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args()
    repo = os.path.abspath(a.repo)
    freeze = git(repo, "rev-parse", "--verify", f"{a.freeze}^{{commit}}").strip()
    head = git(repo, "rev-parse", "--verify", f"{a.head}^{{commit}}").strip()
    disclosed = {git(repo, "rev-parse", "--verify", f"{d}^{{commit}}").strip() for d in a.disclosed}
    check_history(repo, freeze, head, a.verifier, disclosed)
    check_scan(repo, freeze, head, a.verifier)
    if a.run:
        check_run(repo, a.run, a.runs)
    print(f"audit: {findings['FAIL']} failed, {findings['FLAG']} flags to explain")
    sys.exit(1 if findings["FAIL"] else 0)


if __name__ == "__main__":
    main()
