#!/usr/bin/env python3
"""Frozen black-box & AST verifier for the visually-explain film-language refactoring.

Standard library only; fully type-annotated with no `Any`.

Usage:
    python3 visually-explain/language/check.py \
        --tool <checkout> --base <base checkout> \
        [--seed N] \
        [--only bytes,refusal_text,consumers,refusals,record,gate,frozen] \
        [--freeze <commit>] \
        [--eleven-cache <path>] \
        [--json out.json]
"""
from __future__ import annotations

import argparse
import ast
import concurrent.futures
import dataclasses
import hashlib
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

type JsonScalar = str | int | float | bool | None
type JsonValue = JsonScalar | list[JsonValue] | dict[str, JsonValue]

HERE = Path(__file__).resolve().parent
ALLOWLIST_PATH = HERE / "not_directions.txt"
FAKE_WRITER_PATH = HERE / "fake_writer.py"

# Path (relative to film folder) where `make` and `redo` append attempt JSONL records.
RECORD_NAME = "attempts.jsonl"

DEFAULT_ELEVEN_CACHE = (
    Path.home() / "drafts" / "studio-rewrite" / "build" / "eleven" / "dns" / "elevenlabs_cache"
)
KOKORO_MODEL_DIRS = (
    "models--hexgrad--Kokoro-82M",
    "models--onnx-community--Kokoro-82M-v1.0-ONNX-timestamped",
)

ALL_SECTIONS: tuple[str, ...] = (
    "bytes",
    "refusal_text",
    "consumers",
    "refusals",
    "record",
    "gate",
    "frozen",
)

# Section 3(c) verb strings: brief's 15 verbs plus the actual figure verbs `quiet` and `look`
# (film/figure.py:25 uses `quiet` and `look`, not `dim` and `light`), each with and without `f.`, plus `"f."`.
BASE_VERB_WORDS: frozenset[str] = frozenset({
    "pose",
    "point",
    "light",
    "move",
    "link",
    "exit",
    "type",
    "mark",
    "hold",
    "show",
    "hide",
    "dim",
    "quiet",
    "look",
    "draw",
    "tint",
    "write",
})
VERB_LITERALS: frozenset[str] = (
    BASE_VERB_WORDS | {f"f.{v}" for v in BASE_VERB_WORDS} | {"f."}
)
SPLIT_SEPARATORS: frozenset[str] = frozenset({":", ".", ">", ",", "-"})
REFUSAL_ID_RE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")

# Stderr masks derived by running two identical base `make` runs with fake_writer.py:
#   1. JSON timing and token fields in writers.write logs (`started`, `first_text`, `first_line`, `done`, `tokens`).
#   2. Wall seconds on the critical-path line (`... <N> s of <N> s ...`).
STDERR_JSON_NUM_MASK = re.compile(
    r'("(?:started|first_text|first_line|done|tokens)":\s*)(?:-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)'
)
STDERR_SECONDS_MASK = re.compile(r"(\b)\d+(?:\.\d+)?(\s+s\b)")
STDERR_MASK_DESC = (
    'JSON fields started/first_text/first_line/done/tokens -> <N>; '
    r'wall seconds "\b\d+(?:\.\d+)?\s+s\b" -> <T> s; parallel JSON log lines sorted'
)

FORBIDDEN_FILM_PREFIX = "falck-"
FORBIDDEN_FILM_EXACT = "search-from-keywords-to-agents"

GROWN_OLD = "> map.figures (pictures/figure.py) @adds"
GROWN_NEW = "> map.figures (VISUALLY-EXPLAIN/FILM/PICTURES/FIGURE.PY) @adds"


# ---------------------------------------------------------------------------
# General helpers
# ---------------------------------------------------------------------------


def _read_loadavg() -> str:
    try:
        return Path("/proc/loadavg").read_text(encoding="utf-8").strip()
    except OSError:
        a, b, c = os.getloadavg()
        return f"{a:.2f} {b:.2f} {c:.2f}"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _is_forbidden_film(name: str) -> bool:
    return name.startswith(FORBIDDEN_FILM_PREFIX) or name == FORBIDDEN_FILM_EXACT


def _host_hf_hub_dir() -> Path:
    if raw := os.environ.get("HF_HUB_CACHE"):
        return Path(raw)
    if raw := os.environ.get("HF_HOME"):
        return Path(raw) / "hub"
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return base / "huggingface" / "hub"


def _make_isolated_env(env_root: Path, checkout: Path) -> dict[str, str]:
    home = env_root / "h"
    cache = env_root / "c"
    config = env_root / "g"
    data = env_root / "d"
    state = env_root / "s"
    hf_hub = cache / "huggingface" / "hub"
    for d in (home, cache, config, data, state, hf_hub):
        d.mkdir(parents=True, exist_ok=True)
    host_hub = _host_hf_hub_dir()
    for name in KOKORO_MODEL_DIRS:
        src = host_hub / name
        dst = hf_hub / name
        if src.exists() and not dst.exists():
            os.symlink(src.resolve(), dst)
    env = dict(os.environ)
    env.update({
        "HOME": str(home),
        "XDG_CACHE_HOME": str(cache),
        "XDG_CONFIG_HOME": str(config),
        "XDG_DATA_HOME": str(data),
        "XDG_STATE_HOME": str(state),
        "HF_HUB_CACHE": str(hf_hub),
        "HF_HUB_OFFLINE": "1",
        "UV_OFFLINE": "1",
    })
    own_venv = checkout / "visually-explain" / ".venv"
    if own_venv.exists():
        env.pop("UV_PROJECT_ENVIRONMENT", None)
    return env


def _cleanup_isolated_env(env_root: Path) -> None:
    voice_dir = env_root / "c" / "visually-explain" / "voice"
    if voice_dir.is_dir():
        for sock in voice_dir.glob("pool-*.sock"):
            try:
                sock.unlink(missing_ok=True)
            except OSError:
                pass


def _run_proc(
    cmd: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    timeout: int = 600,
    stdin_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.PIPE if stdin_text is not None else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(input=stdin_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _checkout_python_cmd(checkout: Path) -> list[str]:
    venv_py = checkout / "visually-explain" / ".venv" / "bin" / "python"
    if venv_py.is_file():
        return [str(venv_py)]
    return [
        "uv",
        "run",
        "--quiet",
        "--frozen",
        "--project",
        str(checkout / "visually-explain"),
        "python",
    ]


def _files_outside_cache(film_dir: Path, *, ignore_names: frozenset[str] = frozenset()) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(film_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(film_dir)
        if rel.parts and rel.parts[0] == ".cache":
            continue
        rel_str = rel.as_posix()
        if rel_str in ignore_names:
            continue
        out[rel_str] = _sha256(p)
    return out


def _compare_film_dirs(
    tool_dir: Path,
    base_dir: Path,
    *,
    ignore_names: frozenset[str] = frozenset({"times.jsonl"}),
) -> list[str]:
    m_tool = _files_outside_cache(tool_dir, ignore_names=ignore_names)
    m_base = _files_outside_cache(base_dir, ignore_names=ignore_names)
    diffs: list[str] = []
    all_keys = sorted(set(m_tool) | set(m_base))
    for key in all_keys:
        if key not in m_tool:
            diffs.append(f"missing in tool: {key}")
        elif key not in m_base:
            diffs.append(f"extra in tool: {key}")
        elif m_tool[key] != m_base[key]:
            diffs.append(f"sha256 differs: {key} (tool={m_tool[key][:12]} base={m_base[key][:12]})")
    return diffs


def mask_stderr(text: str) -> str:
    """Mask only timing and token count numbers in stderr and sort parallel JSON log lines."""
    json_lines: list[str] = []
    other_lines: list[str] = []
    for raw in text.splitlines():
        line = STDERR_JSON_NUM_MASK.sub(r"\1<N>", raw)
        line = STDERR_SECONDS_MASK.sub(r"\1<T>\2", line)
        stripped = line.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            json_lines.append(line)
        else:
            other_lines.append(line)
    return "\n".join([*sorted(json_lines), *other_lines])


# ---------------------------------------------------------------------------
# Section result dataclass
# ---------------------------------------------------------------------------


@dataclass
class SectionOutcome:
    number: int
    name: str
    passed: bool
    summary: str
    wall_seconds: float
    details: dict[str, JsonValue] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Section 1: bytes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RenderTask:
    label: str
    src_dir: Path
    edits: tuple[tuple[str, str, str], ...] = ()  # (rel_file, old, new)


def _discover_render_tasks(base: Path) -> list[RenderTask]:
    tasks: list[RenderTask] = []
    ve = base / "visually-explain"

    test_fix_root = ve / "tests" / "fixtures"
    if test_fix_root.is_dir():
        for plan in sorted(test_fix_root.glob("*/plan.txt")):
            d = plan.parent
            if _is_forbidden_film(d.name):
                continue
            tasks.append(RenderTask(label=f"tests/{d.name}", src_dir=d))

    inc_fix_root = ve / "incremental" / "fixtures"
    for name in ("figure", "five-chapter", "five-chapter-screen"):
        d = inc_fix_root / name
        if d.is_dir() and (d / "plan.txt").is_file() and not _is_forbidden_film(name):
            tasks.append(RenderTask(label=f"incremental/{name}", src_dir=d))

    # Additional edited states covering scenarios where `incremental/check.py --against`
    # skips raw MP4 byte comparison (`same_toolchain=False`) and `make_check.py --phase correctness`
    # ignores `--against`.
    screen_dir = inc_fix_root / "five-chapter-screen"
    if screen_dir.is_dir() and (screen_dir / "ch4.txt").is_file():
        ch4_txt = (screen_dir / "ch4.txt").read_text(encoding="utf-8")
        if GROWN_OLD in ch4_txt:
            tasks.append(
                RenderTask(
                    label="edit/five-chapter-screen-grown",
                    src_dir=screen_dir,
                    edits=(("ch4.txt", GROWN_OLD, GROWN_NEW),),
                )
            )
    five_dir = inc_fix_root / "five-chapter"
    if five_dir.is_dir() and (five_dir / "ch1.txt").is_file():
        ch1_txt = (five_dir / "ch1.txt").read_text(encoding="utf-8")
        if "makes" in ch1_txt:
            tasks.append(
                RenderTask(
                    label="edit/five-chapter-word",
                    src_dir=five_dir,
                    edits=(("ch1.txt", "makes", "forms"),),
                )
            )
    return tasks


def _run_one_render_compare(
    task: RenderTask,
    tool: Path,
    base: Path,
    env_tool: dict[str, str],
    env_base: dict[str, str],
    eleven_cache: Path,
) -> dict[str, JsonValue]:
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="ve-lang-bytes-") as td_s:
        td = Path(td_s)
        dir_tool = td / "film_tool"
        dir_base = td / "film_base"
        shutil.copytree(task.src_dir, dir_tool)
        shutil.copytree(task.src_dir, dir_base)
        for rel_file, old, new in task.edits:
            for root in (dir_tool, dir_base):
                p = root / rel_file
                txt = p.read_text(encoding="utf-8")
                if old not in txt:
                    return {
                        "label": task.label,
                        "status": "fail",
                        "detail": f"edit target not found in {rel_file}",
                        "seconds": round(time.monotonic() - t0, 2),
                    }
                p.write_text(txt.replace(old, new, 1), encoding="utf-8")

        # Check if fixture requires ElevenLabs cache
        voice_file = dir_base / "voice.txt"
        if voice_file.is_file() and voice_file.read_text(encoding="utf-8").strip().startswith("elevenlabs"):
            if eleven_cache.is_dir():
                shutil.copytree(eleven_cache, dir_tool / "elevenlabs_cache")
                shutil.copytree(eleven_cache, dir_base / "elevenlabs_cache")
            else:
                return {
                    "label": task.label,
                    "status": "unavailable_external",
                    "detail": f"unavailable: missing ElevenLabs cache at {eleven_cache}",
                    "seconds": round(time.monotonic() - t0, 2),
                }

        base_bin = base / "visually-explain" / "bin" / "film"
        tool_bin = tool / "visually-explain" / "bin" / "film"

        p_base = _run_proc([str(base_bin), "render", str(dir_base)], cwd=base, env=env_base)
        if p_base.returncode != 0:
            msg = (p_base.stderr.strip().splitlines() or ["render failed"])[-1][:180]
            return {
                "label": task.label,
                "status": "unavailable_base",
                "detail": f"unavailable: base render failed (rc={p_base.returncode}): {msg}",
                "seconds": round(time.monotonic() - t0, 2),
            }

        p_tool = _run_proc([str(tool_bin), "render", str(dir_tool)], cwd=tool, env=env_tool)
        if p_tool.returncode != 0:
            msg = (p_tool.stderr.strip().splitlines() or ["render failed"])[-1][:180]
            return {
                "label": task.label,
                "status": "fail",
                "detail": f"tool render failed (rc={p_tool.returncode}): {msg}",
                "seconds": round(time.monotonic() - t0, 2),
            }

        diffs = _compare_film_dirs(dir_tool, dir_base, ignore_names=frozenset({"times.jsonl"}))
        compared_files = sorted(_files_outside_cache(dir_base, ignore_names=frozenset({"times.jsonl"})))
        if diffs:
            return {
                "label": task.label,
                "status": "fail",
                "detail": "; ".join(diffs[:5]),
                "files": compared_files,
                "seconds": round(time.monotonic() - t0, 2),
            }
        return {
            "label": task.label,
            "status": "pass",
            "detail": f"{len(compared_files)} files sha256-equal (times.jsonl excepted)",
            "files": compared_files,
            "seconds": round(time.monotonic() - t0, 2),
        }


def run_section_bytes(tool: Path, base: Path, eleven_cache: Path) -> SectionOutcome:
    t0 = time.monotonic()
    tasks = _discover_render_tasks(base)
    render_results_by_label: dict[str, dict[str, JsonValue]] = {}

    print("  [bytes] fixture & edited-state renders (times.jsonl excepted):", flush=True)
    with tempfile.TemporaryDirectory(prefix="ve-lang-benv-") as env_td_s:
        env_td = Path(env_td_s)
        env_tool_root = env_td / "et"
        env_base_root = env_td / "eb"
        try:
            env_tool = _make_isolated_env(env_tool_root, tool)
            env_base = _make_isolated_env(env_base_root, base)
            max_workers = min(3, max(1, len(tasks)))
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
                fut_map = {
                    ex.submit(_run_one_render_compare, t, tool, base, env_tool, env_base, eleven_cache): t.label
                    for t in tasks
                }
                for fut in concurrent.futures.as_completed(fut_map):
                    r = fut.result()
                    render_results_by_label[str(r["label"])] = r
                    print(
                        f"    {r['label']:<34s} {str(r['status']):<18s} ({r['seconds']}s) {r['detail']}",
                        flush=True,
                    )
        finally:
            _cleanup_isolated_env(env_base_root)
            _cleanup_isolated_env(env_tool_root)

    render_results = [render_results_by_label[t.label] for t in tasks if t.label in render_results_by_label]
    render_ok = True
    passed_renders = 0
    unavail_ext = 0
    for r in render_results:
        status = str(r["status"])
        if status == "pass":
            passed_renders += 1
        elif status == "unavailable_external":
            unavail_ext += 1
        else:
            render_ok = False

    # External suites run against --tool
    ve_tool = tool / "visually-explain"
    suite_cmds: list[tuple[str, list[str], Path]] = [
        (
            "incremental/check.py",
            [
                sys.executable,
                str(ve_tool / "incremental" / "check.py"),
                "--tool",
                str(tool),
                "--against",
                str(base),
                "--phase",
                "correctness",
                "--skip-make-check",
                *(["--eleven-cache", str(eleven_cache)] if eleven_cache.is_dir() else []),
            ],
            tool,
        ),
        (
            "incremental/make_check.py",
            [
                sys.executable,
                str(ve_tool / "incremental" / "make_check.py"),
                "--tool",
                str(tool),
                "--against",
                str(base),
                "--phase",
                "correctness",
            ],
            tool,
        ),
        (
            "verifier/tests",
            [
                "uv",
                "run",
                "--frozen",
                "--project",
                str(ve_tool),
                "pytest",
                "-q",
                str(ve_tool / "verifier" / "tests"),
            ],
            tool,
        ),
        (
            "incremental/test_unit.py",
            [sys.executable, str(ve_tool / "incremental" / "test_unit.py")],
            tool,
        ),
        (
            "incremental/test_check.py",
            [sys.executable, str(ve_tool / "incremental" / "test_check.py")],
            tool,
        ),
    ]

    suite_results: list[dict[str, JsonValue]] = []
    suites_ok = True
    print("  [bytes] tool suites:", flush=True)
    for name, cmd, cwd in suite_cmds:
        st0 = time.monotonic()
        env = dict(os.environ)
        env["UV_OFFLINE"] = "1"
        env["HF_HUB_OFFLINE"] = "1"
        p = _run_proc(cmd, cwd=cwd, env=env, timeout=900)
        elapsed = round(time.monotonic() - st0, 2)
        ok = p.returncode == 0
        if not ok:
            suites_ok = False
        tail_lines = [ln for ln in (p.stdout + "\n" + p.stderr).splitlines() if ln.strip()][-3:]
        tail = " | ".join(tail_lines)[:220]
        suite_results.append({
            "name": name,
            "returncode": p.returncode,
            "passed": ok,
            "seconds": elapsed,
            "tail": tail,
        })
        print(f"    {name:<28s} {'PASS' if ok else 'FAIL':<6s} ({elapsed}s) {tail}", flush=True)

    passed = render_ok and suites_ok
    wall = round(time.monotonic() - t0, 2)
    suite_pass_n = sum(1 for s in suite_results if bool(s["passed"]))
    summary = (
        f"renders {passed_renders}/{len(render_results)}"
        + (f" ({unavail_ext} external unavail)" if unavail_ext else "")
        + f", suites {suite_pass_n}/{len(suite_results)}, times.jsonl excepted"
    )
    return SectionOutcome(
        number=1,
        name="bytes",
        passed=passed,
        summary=summary,
        wall_seconds=wall,
        details={
            "renders": render_results,
            "suites": suite_results,
            "excepted": ["times.jsonl"],
        },
    )


# ---------------------------------------------------------------------------
# Section 2: refusal_text
# ---------------------------------------------------------------------------


_PARSER_WORKER_CODE = r"""
import json
import sys
from pathlib import Path

ve_root = Path(sys.argv[1])
cases_path = Path(sys.argv[2])
out_path = Path(sys.argv[3])
sys.path.insert(0, str(ve_root))

from film import cast, figure, screens, story, writers  # noqa: E402

cases = json.loads(cases_path.read_text(encoding="utf-8"))
plan_cache = {}
fig_cache = {}


def get_plan(key, plan_text, chapters, drawings):
    if key not in plan_cache:
        plan_cache[key] = story.parse_plan(plan_text, chapters, drawings)
    return plan_cache[key]


def get_fig(key, fid, stands_for, svg):
    if key not in fig_cache:
        fig_cache[key] = figure.parse(fid, stands_for, svg, None)
    return fig_cache[key]


results = []
for c in cases:
    kind = c["kind"]
    try:
        if kind == "plan":
            story.parse_plan(c["text"], c["chapters"], c.get("drawings"))
        elif kind == "chapter":
            pl = get_plan(c["plan_key"], c["plan_text"], c["plan_chapters"], c.get("plan_drawings"))
            story.parse_chapter(
                c["text"],
                pl,
                c["chapter_n"],
                request=c.get("request", ""),
                idle=c.get("idle", True),
                on_disk=c.get("on_disk", False),
            )
        elif kind == "drawing":
            pl = get_plan(c["plan_key"], c["plan_text"], c["plan_chapters"], c.get("plan_drawings"))
            member = pl.cast[c["member_id"]]
            cast.parse_drawing(c["text"], member)
        elif kind == "screen":
            screens.parse(c["sid"], c["app"], c["lines"], c.get("k", 1))
        elif kind == "figure":
            look = None
            if c.get("look_line"):
                look = cast.look(story.Plan("Title", "", "", c["look_line"], {}, {}, ()))
            figure.parse(c["fid"], c["stands_for"], c["text"], look)
        elif kind == "figure_additions":
            figure.additions(c["text"])
        elif kind == "figure_check_added":
            fig = get_fig(c["fig_key"], c["fid"], c["stands_for"], c["orig_svg"])
            added = figure.additions(c["added_text"])
            got = figure.parse(c["fid"], c["stands_for"], figure.grown(fig.source, added), None)
            figure.check_added(fig, c["new_map"], got, added)
        elif kind == "writers_growing":
            pl = get_plan(c["plan_key"], c["plan_text"], c["plan_chapters"], c.get("plan_drawings"))
            writers.growing(c["text"], pl, c["chapter_n"], request=c.get("request", ""))
        elif kind == "writers_kept":
            pl = get_plan(c["plan_key"], c["plan_text"], c["plan_chapters"], c.get("plan_drawings"))
            writers.kept(c["text"], pl, c["chapter_n"], request=c.get("request", ""))
        elif kind == "check_cast":
            pl = get_plan(c["plan_key"], c["plan_text"], c["plan_chapters"], c.get("plan_drawings"))
            story.check_cast(pl, [set(u) for u in c["used"]])
        elif kind == "trimmed":
            pl = get_plan(c["plan_key"], c["plan_text"], c["plan_chapters"], c.get("plan_drawings"))
            story.trimmed(pl, [set(u) for u in c["used"]])
        elif kind == "check_request":
            pl = get_plan(c["plan_key"], c["plan_text"], c["plan_chapters"], c.get("plan_drawings"))
            ch = story.parse_chapter(c["text"], pl, c["chapter_n"], on_disk=True)
            story.check_request(c["request"], [ch])
        else:
            raise RuntimeError(f"unknown case kind {kind!r}")
        results.append({"id": c["id"], "accepted": True})
    except story.Refusal as r:
        rid = getattr(r, "id", None)
        results.append({
            "id": c["id"],
            "accepted": False,
            "str": str(r),
            "line": r.line,
            "reason": r.reason,
            "refusal_id": rid if isinstance(rid, str) else None,
        })
    except Exception as e:
        results.append({
            "id": c["id"],
            "accepted": False,
            "unexpected_error": f"{type(e).__name__}: {e}",
        })

out_path.write_text(json.dumps(results), encoding="utf-8")
"""


@dataclass
class FixtureBundle:
    name: str
    plan_text: str
    chapters: int
    drawings: dict[str, str]  # figure id -> svg text
    chapter_texts: dict[int, str]
    cast_texts: dict[str, str]  # member id -> cast/<id>.txt
    request: str


def _load_fixture_bundles(base: Path) -> list[FixtureBundle]:
    ve = base / "visually-explain"
    dirs: list[Path] = []
    for plan in sorted((ve / "tests" / "fixtures").glob("*/plan.txt")):
        if not _is_forbidden_film(plan.parent.name):
            dirs.append(plan.parent)
    for name in ("figure", "five-chapter", "five-chapter-screen"):
        d = ve / "incremental" / "fixtures" / name
        if d.is_dir() and (d / "plan.txt").is_file() and not _is_forbidden_film(name):
            dirs.append(d)

    bundles: list[FixtureBundle] = []
    for d in dirs:
        plan_text = (d / "plan.txt").read_text(encoding="utf-8")
        chapters = sum(1 for ln in plan_text.splitlines() if ln.startswith("H "))
        drawings: dict[str, str] = {}
        cast_texts: dict[str, str] = {}
        cast_dir = d / "cast"
        if cast_dir.is_dir():
            for svg in sorted(cast_dir.glob("*.svg")):
                drawings[svg.stem] = svg.read_text(encoding="utf-8")
            for txt in sorted(cast_dir.glob("*.txt")):
                cast_texts[txt.stem] = txt.read_text(encoding="utf-8")
        ch_texts: dict[int, str] = {}
        for ch_file in sorted(d.glob("ch*.txt")):
            m = re.fullmatch(r"ch(\d+)\.txt", ch_file.name)
            if m:
                ch_texts[int(m.group(1))] = ch_file.read_text(encoding="utf-8")
        req_file = d / "request.txt"
        request = req_file.read_text(encoding="utf-8").strip() if req_file.is_file() else ""
        bundles.append(
            FixtureBundle(
                name=f"{d.parent.parent.name}/{d.name}",
                plan_text=plan_text,
                chapters=chapters,
                drawings=drawings,
                chapter_texts=ch_texts,
                cast_texts=cast_texts,
                request=request,
            )
        )
    return bundles


def _generate_refusal_corpus(base: Path, seed: int) -> list[dict[str, JsonValue]]:
    """Build >= 3,200 seeded parser cases (targeted refusal triggers + random fuzz + valid baselines)."""
    rng = random.Random(seed)
    bundles = _load_fixture_bundles(base)
    cases: list[dict[str, JsonValue]] = []
    seq = 0

    def add(kind: str, tag: str, payload: dict[str, JsonValue]) -> None:
        nonlocal seq
        seq += 1
        entry: dict[str, JsonValue] = {"id": f"{seq:05d}_{tag}", "kind": kind}
        entry.update(payload)
        cases.append(entry)

    def plan_fields(b: FixtureBundle) -> dict[str, JsonValue]:
        d_map: dict[str, JsonValue] = dict(b.drawings)
        return {
            "plan_key": b.name,
            "plan_text": b.plan_text,
            "plan_chapters": b.chapters,
            "plan_drawings": d_map,
        }

    # Pick representative bundles
    fig_bundle = next(b for b in bundles if b.drawings)
    screen_bundle = next(b for b in bundles if "five-chapter-screen" in b.name)
    loan_bundle = next(b for b in bundles if b.name.endswith("/loan"))
    single_bundle = next(b for b in bundles if b.chapters == 1 and b.cast_texts)
    code_bundle = screen_bundle

    # 1. Valid unmodified texts (plans, chapters, drawings, figures)
    for b in bundles:
        add("plan", f"valid_plan_{b.name}", {
            "text": b.plan_text,
            "chapters": b.chapters,
            "drawings": dict(b.drawings),
        })
        for ch_n, ch_txt in b.chapter_texts.items():
            add("chapter", f"valid_ch_{b.name}_{ch_n}", {
                **plan_fields(b),
                "text": ch_txt,
                "chapter_n": ch_n,
                "on_disk": True,
            })
        for mid, draw_txt in b.cast_texts.items():
            add("drawing", f"valid_draw_{b.name}_{mid}", {
                **plan_fields(b),
                "member_id": mid,
                "text": draw_txt,
            })
        for fid, svg_txt in b.drawings.items():
            add("figure", f"valid_fig_{b.name}_{fid}", {
                "fid": fid,
                "stands_for": "diagram",
                "text": svg_txt,
            })

    # 2. Targeted plan refusals (cover every Refusal site in story.parse_plan)
    p_base = screen_bundle.plan_text
    p_lines = p_base.splitlines()
    p_targeted: list[tuple[str, str, int, dict[str, str]]] = [
        ("plan_bad_tag", "Z bogus line\n" + p_base, screen_bundle.chapters, {}),
        ("plan_no_space", "TTitleWithoutSpace\n" + "\n".join(p_lines[1:]), screen_bundle.chapters, {}),
        ("plan_second_E", p_base + "\nE strong\nE underline", screen_bundle.chapters, {}),
        ("plan_bad_E_way", p_base + "\nE bogus_way", screen_bundle.chapters, {}),
        ("plan_dup_E_way", p_base + "\nE strong, strong", screen_bundle.chapters, {}),
        ("plan_second_T", p_base + "\nT Another title", screen_bundle.chapters, {}),
        ("plan_second_R", p_base + "\nR Another rule", screen_bundle.chapters, {}),
        ("plan_X_no_digits", re.sub(r"^X .*$", "X no numbers here at all", p_base, flags=re.M), screen_bundle.chapters, {}),
        ("plan_L_unknown", re.sub(r"^L .*$", "L bogus_look | nonexistent_mood", p_base, flags=re.M), screen_bundle.chapters, {}),
        ("plan_C_bad_fields", p_base + "\nC bad | only | three", screen_bundle.chapters, {}),
        ("plan_C_bad_snake", p_base + "\nC BadName | thing | p1 | idle | small", screen_bundle.chapters, {}),
        ("plan_C_reserved", p_base + "\nC home | thing | p1 | idle | small", screen_bundle.chapters, {}),
        ("plan_C_dup", p_base + "\nC model | dup | p1 | idle | small", screen_bundle.chapters, {}),
        ("plan_C_empty_parts", p_base + "\nC extra_m | thing |  | idle | small", screen_bundle.chapters, {}),
        ("plan_C_bad_part_name", p_base + "\nC extra_m | thing | BadPart | idle | small", screen_bundle.chapters, {}),
        ("plan_C_reserved_pose", p_base + "\nC extra_m | thing | p1 | hold | small", screen_bundle.chapters, {}),
        ("plan_C_part_pose_overlap", p_base + "\nC extra_m | thing | shared | shared | small", screen_bundle.chapters, {}),
        ("plan_C_bad_size", p_base + "\nC extra_m | thing | p1 | idle | huge", screen_bundle.chapters, {}),
        ("plan_K_bad_header", p_base + "\nK BadId", screen_bundle.chapters, {}),
        ("plan_K_reserved", p_base + "\nK exit python\n x = 1", screen_bundle.chapters, {}),
        ("plan_K_dup", p_base + "\nK command python\n x = 1", screen_bundle.chapters, {}),
        ("plan_K_empty", p_base + "\nK extra_code python\n", screen_bundle.chapters, {}),
        ("plan_W_bad_fields", p_base + "\nW bad_win | missing_app", screen_bundle.chapters, {}),
        ("plan_W_bad_snake", p_base + "\nW BadWin | screen | windows\n field a | A", screen_bundle.chapters, {}),
        ("plan_W_reserved", p_base + "\nW hold | screen | windows\n field a | A", screen_bundle.chapters, {}),
        ("plan_W_dup", p_base + "\nW map | dup screen | windows\n field a | A", screen_bundle.chapters, {}),
        ("plan_F_bad_fields", p_base + "\nF bad_fig", screen_bundle.chapters, {}),
        ("plan_F_bad_snake", p_base + "\nF BadFig | a figure", screen_bundle.chapters, {"BadFig": "<svg/>"}),
        ("plan_F_reserved", p_base + "\nF type | a figure", screen_bundle.chapters, {"type": "<svg/>"}),
        ("plan_F_dup", p_base + "\nF model | dup figure", screen_bundle.chapters, {"model": "<svg/>"}),
        ("plan_F_missing_svg", p_base + "\nF missing_fig | a figure", screen_bundle.chapters, {}),
        ("plan_H_bad_form", "\n".join(p_lines[:-1] + ["H 5 broken head line"]), screen_bundle.chapters, {}),
        ("plan_H_out_of_order", "\n".join(p_lines[:-1] + ["H 9 point | term9 | opens: a | closes: b"]), screen_bundle.chapters, {}),
        (
            "plan_H_dup_term",
            "\n".join(p_lines[:-1] + ["H 5 point | bin/film | opens: a | closes: b"]),
            screen_bundle.chapters,
            {},
        ),
        ("plan_missing_T", "\n".join(ln for ln in p_lines if not ln.startswith("T ")), screen_bundle.chapters, {}),
        ("plan_missing_L", "\n".join(ln for ln in p_lines if not ln.startswith("L ")), screen_bundle.chapters, {}),
        (
            "plan_too_few_cast",
            "T One\nR Rule\nX 1 + 1 = 2\nL paper\nC only_one | one | p1 | idle | small\nH 1 pt | t1 | opens: a | closes: b",
            1,
            {},
        ),
        (
            "plan_too_many_drawn",
            "T Many\nR Rule\nX 1 + 1 = 2\nL paper\n"
            + "\n".join(f"C m{i} | m | p1 | idle | small" for i in range(7))
            + "\nH 1 pt | t1 | opens: a | closes: b",
            1,
            {},
        ),
        (
            "plan_too_many_screens",
            "T Wins\nR Rule\nX 1 + 1 = 2\nL paper\n"
            + "\n".join(f"W w{i} | w | windows\n field f1 | F1" for i in range(7))
            + "\nH 1 pt | t1 | opens: a | closes: b",
            1,
            {},
        ),
        (
            "plan_term_inside_term",
            "T Nested\nR Rule\nX 1 + 1 = 2\nL paper\n"
            "C a | a | p1 | idle | small\nC b | b | p1 | idle | small\n"
            "H 1 pt | cache, cache miss | opens: a | closes: b",
            1,
            {},
        ),
        ("plan_wrong_chapters", p_base, screen_bundle.chapters + 1, {}),
    ]
    for tag, txt, nch, drw in p_targeted:
        add("plan", tag, {"text": txt, "chapters": nch, "drawings": dict(drw)})

    # 3. Targeted screens.parse refusals
    screen_cases: list[tuple[str, str, str, list[str]]] = [
        ("scr_bad_app", "s1", "not_an_app", ["field a | A"]),
        ("scr_no_lines", "s1", "windows", []),
        ("scr_too_many_lines", "s1", "windows", [f"field f{i} | Label {i}" for i in range(45)]),
        ("scr_bad_kw", "s1", "windows", ["bogus_kw a | A"]),
        ("scr_val_too_long", "s1", "windows", ["field a | A | | " + "W" * 120]),
        ("scr_bad_select", "s1", "windows", ["select only_one_field"]),
        ("scr_bad_field_shape", "s1", "windows", ["field only_id"]),
        ("scr_bad_part_id", "s1", "windows", ["field BadId | Label"]),
        ("scr_dup_part_id", "s1", "windows", ["field a | A", "field a | A2"]),
        ("scr_bad_flags", "s1", "windows", ["field a | A | unknown_flag | val"]),
        ("scr_btn_collision", "s1", "windows", ["buttons Save", "field save | Save"]),
        ("scr_no_parts", "s1", "windows", ["title Empty Window", "heading Nothing here"]),
    ]
    for tag, sid, app, lns in screen_cases:
        add("screen", tag, {"sid": sid, "app": app, "lines": lns, "k": 5})

    # 4. Targeted chapter refusals (cover every Refusal site in story.parse_chapter & _change & figure.change)
    ch1_s = single_bundle.chapter_texts[1]
    ch2_sc = screen_bundle.chapter_texts[2]
    ch1_fig = fig_bundle.chapter_texts[1]
    ch1_loan = loan_bundle.chapter_texts[1]
    ch1_code = code_bundle.chapter_texts[1]

    # Helpers to mutate ch2_sc
    ch2_lines = ch2_sc.splitlines()
    first_s_idx = next(i for i, ln in enumerate(ch2_lines) if ln.startswith("S "))

    def rep_line(lines: list[str], idx: int, new_ln: str) -> str:
        copy = list(lines)
        copy[idx] = new_ln
        return "\n".join(copy)

    def ins_line(lines: list[str], idx: int, new_ln: str) -> str:
        copy = list(lines)
        copy.insert(idx, new_ln)
        return "\n".join(copy)

    unsaid_samples = [
        ("unsaid_celsius", "S The room reaches 20°C before it stops."),
        ("unsaid_neg", "S The scale drops to -10 right away."),
        ("unsaid_range", "S We read items 1-3 in order."),
        ("unsaid_tilde", "S It takes ~5 steps to finish."),
        ("unsaid_arrow", "S Data flows a -> b quickly."),
        ("unsaid_micro", "S The pulse lasts 5µs total."),
        ("unsaid_caret", "S The size grows as x^2 here."),
        ("unsaid_slash", "S We take 1/2 of the row."),
        ("unsaid_neq", "S Check that left != right now."),
        ("unsaid_mod", "S Take the hash % 8 value."),
        ("unsaid_times", "S The loop runs 3x faster here."),
        ("unsaid_ip", "S The packet hits 192.168.1.10 directly."),
        ("unsaid_unit", "S The frame takes 5ms to draw."),
        ("unsaid_ratio", "S The split is 3:1 across nodes."),
    ]
    for tag, s_line in unsaid_samples:
        add("chapter", tag, {
            **plan_fields(screen_bundle),
            "text": rep_line(ch2_lines, first_s_idx, s_line),
            "chapter_n": 2,
        })

    ch_targeted: list[tuple[str, FixtureBundle, int, str, str, bool]] = [
        ("ch_bad_tag", screen_bundle, 2, "Z bad tag\n" + ch2_sc, "", True),
        ("ch_no_gt", screen_bundle, 2, ins_line(ch2_lines, first_s_idx, "S An orphan sentence with no change line."), "", True),
        (
            "ch_two_holds",
            screen_bundle,
            2,
            ch2_sc.replace("> model.writing @writes\n> sheet.filling @text", "> hold", 1).replace(
                "> gate.closed @straight", "> hold", 1
            ),
            "",
            True,
        ),
        ("ch_long_beat", screen_bundle, 2, "B One giant beat\n" + "\n".join(ln for ln in ch2_lines if not ln.startswith("B ")), "", True),
        ("ch_card_too_many_words", screen_bundle, 2, "T One two three four five six seven eight nine ten words\n" + ch2_sc, "", True),
        ("ch_card_bad_glyph", screen_bundle, 2, "T Hello \u2603 Snowman\n" + ch2_sc, "", True),
        ("ch_card_too_wide", screen_bundle, 2, "T WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW\n" + ch2_sc, "", True),
        ("ch_two_cards", screen_bundle, 2, "T First\nT Second\n" + ch2_sc, "", True),
        ("ch_card_empty_beat", screen_bundle, 2, "B Empty\nT Card\n" + ch2_sc, "", True),
        ("ch_empty_beat", screen_bundle, 2, "B Empty beat\n" + ch2_sc, "", True),
        ("ch_sent_before_B", screen_bundle, 2, "S Before beat\n> hold\n" + ch2_sc, "", True),
        ("ch_sent_after_card", screen_bundle, 2, "T Opening\nS Right after card\n> hold\n" + ch2_sc, "", True),
        ("ch_wrong_term", screen_bundle, 2, rep_line(ch2_lines, first_s_idx, "S Here we mention *bin/film* too early."), "", True),
        ("ch_unknown_term", screen_bundle, 2, rep_line(ch2_lines, first_s_idx, "S Here we mention *totally_made_up_term*."), "", True),
        (
            "ch_dup_term",
            screen_bundle,
            2,
            ch2_sc + "\nS Mentioning *story.py* again.\n> gate.open\n",
            "",
            True,
        ),
        ("ch_unmatched_star", screen_bundle, 2, rep_line(ch2_lines, first_s_idx, "S A broken *star mark here."), "", True),
        ("ch_long_number", screen_bundle, 2, rep_line(ch2_lines, first_s_idx, "S The identifier 123456789 is long."), "", True),
        (
            "ch_too_many_words",
            screen_bundle,
            2,
            rep_line(
                ch2_lines,
                first_s_idx,
                "S " + " ".join(f"word{i}" for i in range(30)) + ".",
            ),
            "",
            True,
        ),
        ("ch_later_term", screen_bundle, 2, rep_line(ch2_lines, first_s_idx, "S We talk about Kokoro way too early."), "", True),
        ("ch_term_before_intro", screen_bundle, 2, rep_line(ch2_lines, first_s_idx, "S The strict parser runs before being marked."), "", True),
        ("ch_gt_before_sent", screen_bundle, 2, "B First\n> hold\n" + ch2_sc, "", True),
        (
            "ch_three_changes",
            screen_bundle,
            2,
            ch2_sc.replace(
                "> model.writing @writes\n> sheet.filling @text",
                "> model.writing @writes\n> sheet.filling @text\n> gate.open",
                1,
            ),
            "",
            True,
        ),
        ("ch_bad_cue_word", screen_bundle, 2, ch2_sc.replace("@writes", "@nonexistentword", 1), "", True),
        ("ch_bad_cue_nth", screen_bundle, 2, ch2_sc.replace("@writes", "@the#99", 1), "", True),
        ("ch_unknown_member", screen_bundle, 2, ch2_sc.replace("model.writing", "ghost_member.writing", 1), "", True),
        ("ch_move_into_self", screen_bundle, 2, ch2_sc.replace("> model.writing @writes", "> model -> model.pen @writes", 1), "", True),
        ("ch_move_bad_part", screen_bundle, 2, ch2_sc.replace("> sheet -> gate.slot @pass", "> sheet -> gate.no_such_part @pass", 1), "", True),
        ("ch_bad_change_syntax", screen_bundle, 2, ch2_sc.replace("> model.writing @writes", "> not valid change syntax !!!", 1), "", True),
        ("ch_exit_with_val", screen_bundle, 2, ch2_sc.replace("> model.writing @writes", "> model.exit (oops)", 1), "", True),
        ("ch_non_code_type", screen_bundle, 2, ch2_sc.replace("> model.writing @writes", "> model.type 1-2", 1), "", True),
        ("ch_code_bad_range", code_bundle, 1, ch1_code.replace("command.type 1-3", "command.type 1-99", 1) if "command.type 1-3" in ch1_code else ch1_code + "\nS Code line.\n> command.type 1-99\n", "", True),
        ("ch_code_mark_range", code_bundle, 1, ch1_code + "\nS Mark bad.\n> command.mark 1-2\n", "", True),
        ("ch_code_pose", code_bundle, 1, ch1_code + "\nS Code pose.\n> command.idle\n", "", True),
        ("ch_unknown_pose", screen_bundle, 2, ch2_sc.replace("> model.writing @writes", "> model.bogus_pose @writes", 1), "", True),
        ("ch_value_too_long", screen_bundle, 2, ch2_sc.replace("> model.writing @writes", "> model.writing (this value is far too long for a drawing)", 1), "", True),
        ("ch_hold_with_other", screen_bundle, 2, ch2_sc.replace("> model.writing @writes", "> hold", 1), "", True),
        (
            "ch_hold_intro",
            screen_bundle,
            2,
            ch2_sc.replace("> sheet -> gate.slot @pass\n> gate.slot @parser", "> hold", 1),
            "",
            True,
        ),
        (
            "ch_still_intro",
            screen_bundle,
            2,
            ch2_sc.replace(
                "S It has to pass a *strict parser*, code that accepts only text in exactly the expected form.\n"
                "> sheet -> gate.slot @pass\n> gate.slot @parser",
                "S It has to pass a *strict parser*, code that accepts only text in exactly the expected form.\n"
                "> gate.closed @pass",
                1,
            ),
            "",
            True,
        ),
        ("ch_no_sentences", screen_bundle, 2, "B Empty only\n", "", True),
        ("ch_too_few_beats", screen_bundle, 2, "B Beat one\n" + "\n".join(ln for ln in ch2_lines if not ln.startswith("B ")), "", True),
        (
            "ch_too_many_beats",
            screen_bundle,
            2,
            ch2_sc + "\nB Extra five\nS Five runs here.\n> model.idle\nB Extra six\nS Six runs here.\n> gate.open\n",
            "",
            True,
        ),
        ("ch_last_beat_empty", screen_bundle, 2, ch2_sc + "\nB Trailing empty beat\n", "", True),
        ("ch_missing_term", screen_bundle, 2, ch2_sc.replace("*C line*", "C line", 1), "", True),
        ("ch_too_short", screen_bundle, 2, "B One\nS Short one.\n> model.writing\nB Two\nS Short two.\n> gate.open\nB Three\nS Short three.\n> sheet.accepted\n", "", True),
        ("ch_card_before_term", screen_bundle, 2, "T About story.py early\n" + ch2_sc, "", True),
        (
            "ch_too_many_beside_screen",
            screen_bundle,
            2,
            ch2_sc.replace(
                "> map.checking (story.py) @story.py",
                "> map.checking (story.py) @story.py\nS Extra beside.\n> reel.done\n> stage.running\n",
                1,
            ),
            "",
            True,
        ),
        # Figure chapter checks
        ("ch_fig_bad_verb", fig_bundle, 1, re.sub(r"^> dns\.\w+", "> dns.bogusverb", ch1_fig, count=1, flags=re.M), "", True),
        ("ch_fig_unknown_part", fig_bundle, 1, re.sub(r"^> dns\.show .*$", "> dns.show nonexistent_part_xyz", ch1_fig, count=1, flags=re.M), "", True),
        ("ch_fig_mix_stage", fig_bundle, 1, ch1_fig.replace("> dns.", "> browser.url\n> dns.", 1) if "browser" in fig_bundle.plan_text else ch1_fig, "", True),
        ("ch_fig_four_changes", fig_bundle, 1, re.sub(r"(^> dns\..*$)", r"\1\n\1\n\1\n\1", ch1_fig, count=1, flags=re.M), "", True),
        # 1-chapter check_request & check_cast
        ("ch_single_bad_req", single_bundle, 1, ch1_s, "quantum thermodynamics superconducting qubits", True),
        ("ch_loan_screen", loan_bundle, 1, ch1_loan.replace("barcode", "xyz_missing", 1), "", True),
    ]
    for tag, b, n, txt, req, idle in ch_targeted:
        add("chapter", tag, {
            **plan_fields(b),
            "text": txt,
            "chapter_n": n,
            "request": req,
            "idle": idle,
        })

    # Too many screens in one beat (construct small 3-screen plan)
    plan_3w = (
        "T Three screens\nR Rule\nX 1 + 2 = 3\nL paper\n"
        "W w1 | one | windows\n field a | A\n"
        "W w2 | two | windows\n field b | B\n"
        "W w3 | three | windows\n field c | C\n"
        "H 1 Point | | opens: a | closes: c"
    )
    ch_3w = (
        "B One beat with three screens\n"
        "S First screen shows up.\n> w1.a\n> w2.b\n"
        "S Third screen joins.\n> w3.c\n"
    )
    add("chapter", "ch_too_many_screens_in_beat", {
        "plan_key": "synth_3w",
        "plan_text": plan_3w,
        "plan_chapters": 1,
        "plan_drawings": {},
        "text": ch_3w,
        "chapter_n": 1,
    })

    # 5. Targeted cast.parse_drawing refusals
    mid0 = next(iter(single_bundle.cast_texts))
    draw0 = single_bundle.cast_texts[mid0]
    draw_targeted: list[tuple[str, str]] = [
        ("draw_bad_num", draw0 + "\nrect 9999999 0 10 10 ink\n"),
        ("draw_bad_part", "part broken_header\n" + draw0),
        (
            "draw_too_many_parts",
            draw0 + "\n" + "\n".join(f"part ep{i} pivot 10 10\nend" for i in range(25)),
        ),
        ("draw_bad_label_args", "label 10 10 20\n" + draw0),
        ("draw_second_label", "label 10 10 40 20\nlabel 10 40 40 20\n" + draw0),
        ("draw_label_oob", "label 9000 9000 40 20\n" + draw0),
        ("draw_bad_rep", "rep 999 10 10 rect 10 10 10 10 ink\n" + draw0),
        ("draw_unreadable_cmd", "frobnicate 10 20 30\n" + draw0),
        ("draw_too_dense", draw0 + "\n" + "\n".join("circle 50 50 40 ink" for _ in range(300))),
        ("draw_outside_canvas", "rect -500 -500 10 10 ink\n" + draw0),
        ("draw_missing_parts", "pose idle |\n"),
        ("draw_weak_pose", re.sub(r"^pose .*$", lambda m: m.group(0).split("|")[0] + "|", draw0, flags=re.M)),
    ]
    for tag, dtxt in draw_targeted:
        add("drawing", tag, {
            **plan_fields(single_bundle),
            "member_id": mid0,
            "text": dtxt,
        })

    # 6. Targeted figure.parse, additions, check_added refusals
    fig_id0, svg0 = next(iter(fig_bundle.drawings.items()))
    fig_targeted: list[tuple[str, str, str | None]] = [
        ("fig_bad_xml", "<svg><unclosed></svg>", None),
        ("fig_bad_root", "<div viewBox='0 0 1920 1080'/>", None),
        ("fig_bad_viewbox", '<svg viewBox="0 0 100 100"/>', None),
        ("fig_bad_tag", '<svg viewBox="0 0 1920 1080"><script/></svg>', None),
        ("fig_bad_attr", '<svg viewBox="0 0 1920 1080"><rect id="a" x="0" y="0" width="10" height="10" onclick="x"/></svg>', None),
        ("fig_bad_part_id", '<svg viewBox="0 0 1920 1080"><rect id="show" x="10" y="10" width="50" height="50" fill="ink"/></svg>', None),
        ("fig_dup_id", '<svg viewBox="0 0 1920 1080"><rect id="a" x="10" y="10" width="50" height="50" fill="ink"/><rect id="a" x="90" y="10" width="50" height="50" fill="ink"/></svg>', None),
        ("fig_text_small", '<svg viewBox="0 0 1920 1080"><text id="t1" x="100" y="100" font-size="6" fill="ink">Tiny</text></svg>', None),
        ("fig_text_oob", '<svg viewBox="0 0 1920 1080"><text id="t1" x="1910" y="100" font-size="36" fill="ink">Way out of bounds text</text></svg>', None),
        (
            "fig_text_overlap",
            '<svg viewBox="0 0 1920 1080">'
            '<text id="t1" x="200" y="200" font-size="36" fill="ink">Overlap One</text>'
            '<text id="t2" x="205" y="200" font-size="36" fill="ink">Overlap Two</text></svg>',
            None,
        ),
        (
            "fig_quiet_text",
            '<svg viewBox="0 0 1920 1080"><g id="g1" data-quiet="1"><text x="200" y="200" font-size="36" fill="ink">Hi</text></g></svg>',
            None,
        ),
        (
            "fig_bad_contrast",
            '<svg viewBox="0 0 1920 1080"><rect id="bg" x="100" y="100" width="400" height="200" fill="paper"/>'
            '<text id="t1" x="200" y="200" font-size="36" fill="paper">Invisible</text></svg>',
            "paper",
        ),
    ]
    for tag, svg_txt, look_ln in fig_targeted:
        payload: dict[str, JsonValue] = {"fid": fig_id0, "stands_for": "diagram", "text": svg_txt}
        if look_ln is not None:
            payload["look_line"] = look_ln
        add("figure", tag, payload)

    add("figure_additions", "fig_add_empty", {"text": "no svg elements here"})
    add("figure_check_added", "fig_check_added_missing", {
        "fig_key": fig_bundle.name + ":" + fig_id0,
        "fid": fig_id0,
        "stands_for": "diagram",
        "orig_svg": svg0,
        "added_text": '<rect id="wrong_name" x="50" y="50" width="80" height="40" fill="accent"/>',
        "new_map": {"expected_part": "part"},
    })

    # 7. Targeted writers.growing, writers.kept, check_cast, trimmed, check_request
    add("writers_growing", "wr_grow_too_many", {
        **plan_fields(fig_bundle),
        "chapter_n": 1,
        "text": ch1_fig + "\nS Adds many.\n> dns.show np1, np2, np3, np4, np5, np6, np7\n",
    })
    add("writers_growing", "wr_grow_unseen", {
        **plan_fields(fig_bundle),
        "chapter_n": 1,
        "text": ch1_fig + "\nS Tints unseen.\n> dns.tint brand_new_unseen accent\n",
    })
    add("writers_kept", "wr_kept_trimmed", {
        **plan_fields(single_bundle),
        "chapter_n": 1,
        "text": ch1_s,
        "request": single_bundle.request,
    })
    add("check_cast", "story_check_cast_idle", {
        **plan_fields(screen_bundle),
        "used": [["model"]],
    })
    add("trimmed", "story_trimmed_h_named", {
        **plan_fields(screen_bundle),
        "used": [["model", "sheet"]],
    })
    add("check_request", "story_check_request_miss", {
        **plan_fields(single_bundle),
        "chapter_n": 1,
        "text": ch1_s,
        "request": "explain quantum photosynthesis neutron diffraction",
    })

    # 8. Seeded random fuzz mutations across all fixtures until we exceed 3,200 total cases.
    target_total = 3250
    all_plan_sources: list[FixtureBundle] = list(bundles)
    all_ch_sources: list[tuple[FixtureBundle, int, str]] = [
        (b, n, txt) for b in bundles for n, txt in sorted(b.chapter_texts.items())
    ]
    all_draw_sources: list[tuple[FixtureBundle, str, str]] = [
        (b, mid, txt) for b in bundles for mid, txt in sorted(b.cast_texts.items())
    ]
    all_svg_sources: list[tuple[str, str]] = [
        (fid, svg) for b in bundles for fid, svg in sorted(b.drawings.items())
    ]
    # Also include extra SVGs in tests/fixtures/figures/
    extra_fig_dir = base / "visually-explain" / "tests" / "fixtures" / "figures"
    if extra_fig_dir.is_dir():
        for svg_p in sorted(extra_fig_dir.glob("*.svg")):
            all_svg_sources.append((svg_p.stem, svg_p.read_text(encoding="utf-8")))

    verbs_pool = ["pose", "point", "move", "link", "exit", "type", "mark", "hold", "bogus", "fly", "spin"]
    bad_tokens = ["home", "exit", "BadName", "999", "", "!!!", "unknown_xyz", "a*b"]

    def fuzz_lines(lines: list[str], mode: str) -> str:
        if not lines:
            return "X broken"
        out = list(lines)
        op = rng.randrange(12)
        idx = rng.randrange(len(out))
        if op == 0:  # drop line
            del out[idx]
        elif op == 1:  # duplicate line
            out.insert(idx, out[idx])
        elif op == 2 and len(out) >= 2:  # swap two lines
            j = rng.randrange(len(out))
            out[idx], out[j] = out[j], out[idx]
        elif op == 3:  # corrupt line prefix / form
            out[idx] = rng.choice(["Q ", ">> ", "", "   "]) + out[idx]
        elif op == 4:  # drop field / truncate
            ln = out[idx]
            cut = rng.randint(1, max(1, len(ln) - 1))
            out[idx] = ln[:cut]
        elif op == 5 and mode == "chapter":  # change verb / member / part on > line
            gt = [i for i, x in enumerate(out) if x.startswith("> ")]
            if gt:
                i = rng.choice(gt)
                if "." in out[i]:
                    a, b = out[i].split(".", 1)
                    out[i] = f"{a}.{rng.choice(verbs_pool)} {b}" if rng.random() < 0.5 else f"> {rng.choice(bad_tokens)}.{b}"
                else:
                    out[i] = "> hold"
            else:
                out.insert(idx, "> bad.change")
        elif op == 6 and mode == "chapter":  # star / term / cue mutation
            s_idxs = [i for i, x in enumerate(out) if x.startswith("S ")]
            if s_idxs:
                i = rng.choice(s_idxs)
                sub = rng.randrange(4)
                if sub == 0:
                    out[i] = out[i].replace("*", "")
                elif sub == 1:
                    out[i] = out[i] + " *stray"
                elif sub == 2:
                    out[i] = out[i] + " " + " ".join(["extra"] * rng.randint(15, 28))
                else:
                    out[i] = out[i] + " " + rng.choice(["20°C", "1-3", "x^2", "192.168.1.1", "987654321", "5ms"])
        elif op == 7 and mode == "chapter":  # change @word cue
            cued = [i for i, x in enumerate(out) if " @" in x]
            if cued:
                i = rng.choice(cued)
                out[i] = re.sub(r"@\S+", rng.choice(["@missingword", "@the#9", "@"]), out[i], count=1)
            else:
                out[idx] = out[idx] + " @nowhere"
        elif op == 8 and mode == "plan":  # break pipe field or tag
            piped = [i for i, x in enumerate(out) if "|" in x]
            if piped:
                i = rng.choice(piped)
                parts = out[i].split("|")
                if rng.random() < 0.5 and len(parts) > 1:
                    parts.pop(rng.randrange(len(parts)))
                else:
                    parts[rng.randrange(len(parts))] = rng.choice(bad_tokens)
                out[i] = "|".join(parts)
            else:
                out[idx] = "C broken | field"
        elif op == 9 and mode == "drawing":  # break number / canvas / label
            out.insert(idx, rng.choice([
                "rect -400 -400 20 20 ink",
                "label 1 2 3",
                "part bad",
                "rep 500 1 1 rect 1 1 5 5 ink",
                "unknowncmd 12 34",
                "rect 999999 0 10 10 ink",
            ]))
        elif op == 10 and mode == "chapter":  # lengthen beat or drop B
            bs = [i for i, x in enumerate(out) if x.startswith("B ")]
            if bs:
                del out[rng.choice(bs)]
            else:
                out.insert(0, "T " + "word " * 12)
        else:  # misspell an identifier token
            words_in = re.findall(r"[a-z_]{3,}", out[idx])
            if words_in:
                w = rng.choice(words_in)
                out[idx] = out[idx].replace(w, w + "_x", 1)
            else:
                out[idx] = ""
        return "\n".join(out)

    while len(cases) < target_total:
        roll = rng.random()
        if roll < 0.25:
            b = rng.choice(all_plan_sources)
            txt = fuzz_lines(b.plan_text.splitlines(), "plan")
            add("plan", f"fuzz_plan_{b.name}", {
                "text": txt,
                "chapters": b.chapters if rng.random() < 0.9 else b.chapters + 1,
                "drawings": dict(b.drawings),
            })
        elif roll < 0.78:
            b, ch_n, ch_txt = rng.choice(all_ch_sources)
            txt = fuzz_lines(ch_txt.splitlines(), "chapter")
            add("chapter", f"fuzz_ch_{b.name}_{ch_n}", {
                **plan_fields(b),
                "text": txt,
                "chapter_n": ch_n,
                "on_disk": rng.random() < 0.2,
            })
        elif roll < 0.90:
            b, mid, draw_txt = rng.choice(all_draw_sources)
            txt = fuzz_lines(draw_txt.splitlines(), "drawing")
            add("drawing", f"fuzz_draw_{b.name}_{mid}", {
                **plan_fields(b),
                "member_id": mid,
                "text": txt,
            })
        else:
            fid, svg = rng.choice(all_svg_sources)
            svg_lines = svg.splitlines()
            if svg_lines:
                i = rng.randrange(len(svg_lines))
                sub = rng.randrange(4)
                if sub == 0:
                    svg_lines[i] = svg_lines[i].replace("font-size=\"", "font-size=\"5")
                elif sub == 1:
                    svg_lines[i] = svg_lines[i].replace("id=\"", "id=\"BadId_")
                elif sub == 2:
                    svg_lines[i] = svg_lines[i][: max(1, len(svg_lines[i]) // 2)]
                else:
                    svg_lines.insert(i, '<unknown_el x="1"/>')
            add("figure", f"fuzz_fig_{fid}", {
                "fid": fid,
                "stands_for": "diagram",
                "text": "\n".join(svg_lines),
            })

    return cases


def _run_parser_worker(checkout: Path, cases: list[dict[str, JsonValue]]) -> list[dict[str, JsonValue]]:
    with tempfile.TemporaryDirectory(prefix="ve-lang-parse-") as td_s:
        td = Path(td_s)
        worker_py = td / "worker.py"
        cases_json = td / "cases.json"
        out_json = td / "out.json"
        worker_py.write_text(_PARSER_WORKER_CODE, encoding="utf-8")
        cases_json.write_text(json.dumps(cases), encoding="utf-8")
        py_cmd = _checkout_python_cmd(checkout)
        env = dict(os.environ)
        env["UV_OFFLINE"] = "1"
        proc = _run_proc(
            [*py_cmd, str(worker_py), str(checkout / "visually-explain"), str(cases_json), str(out_json)],
            cwd=checkout,
            env=env,
            timeout=300,
        )
        if proc.returncode != 0 or not out_json.is_file():
            raise RuntimeError(
                f"parser worker failed in {checkout} (rc={proc.returncode}):\n"
                f"stdout: {proc.stdout[-600:]}\nstderr: {proc.stderr[-600:]}"
            )
        raw = json.loads(out_json.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise RuntimeError("parser worker returned non-list")
        return [item for item in raw if isinstance(item, dict)]


def _mask_digits(reason: str) -> str:
    return re.sub(r"\d+", "<N>", reason)


def run_section_refusal_text(
    tool: Path,
    base: Path,
    seed: int,
    base_refusal_site_count: int,
) -> tuple[SectionOutcome, list[dict[str, JsonValue]]]:
    t0 = time.monotonic()
    cases = _generate_refusal_corpus(base, seed)
    res_base = _run_parser_worker(base, cases)
    res_tool = _run_parser_worker(tool, cases)

    diffs: list[str] = []
    accepted_n = 0
    refused_n = 0
    unexpected_n = 0
    masked_reasons: set[str] = set()

    if len(res_base) != len(res_tool):
        diffs.append(f"result count mismatch: base={len(res_base)} tool={len(res_tool)}")
    else:
        for rb, rt in zip(res_base, res_tool):
            cid = str(rb.get("id", ""))
            if "unexpected_error" in rb or "unexpected_error" in rt:
                unexpected_n += 1
                if rb.get("unexpected_error") != rt.get("unexpected_error"):
                    diffs.append(
                        f"{cid}: unexpected error mismatch: base={rb.get('unexpected_error')} tool={rt.get('unexpected_error')}"
                    )
                continue
            acc_b = bool(rb.get("accepted"))
            acc_t = bool(rt.get("accepted"))
            if acc_b:
                accepted_n += 1
            else:
                refused_n += 1
                reason_b = str(rb.get("reason", ""))
                for part in reason_b.splitlines():
                    masked_reasons.add(_mask_digits(re.sub(r"^line \d+: ", "", part)))
            if acc_b != acc_t:
                diffs.append(f"{cid}: accepted mismatch (base={acc_b} tool={acc_t})")
            elif not acc_b:
                if (
                    rb.get("str") != rt.get("str")
                    or rb.get("line") != rt.get("line")
                    or rb.get("reason") != rt.get("reason")
                ):
                    diffs.append(
                        f"{cid}: refusal differs: base=(line={rb.get('line')}, {str(rb.get('reason'))[:80]!r}) "
                        f"vs tool=(line={rt.get('line')}, {str(rt.get('reason'))[:80]!r})"
                    )

    print(
        f"  [refusal_text] cases={len(cases)} accepted={accepted_n} refused={refused_n} "
        f"unexpected={unexpected_n} diffs={len(diffs)} "
        f"distinct_masked_reasons={len(masked_reasons)} (Refusal sites in base={base_refusal_site_count})",
        flush=True,
    )
    for d in diffs[:15]:
        print(f"    DIFF: {d}", flush=True)

    passed = len(diffs) == 0 and unexpected_n == 0 and len(cases) >= 3000
    wall = round(time.monotonic() - t0, 2)
    summary = (
        f"{len(cases)} cases, {len(diffs)} diffs, {len(masked_reasons)} distinct masked reasons "
        f"({base_refusal_site_count} Refusal sites)"
    )
    return (
        SectionOutcome(
            number=2,
            name="refusal_text",
            passed=passed,
            summary=summary,
            wall_seconds=wall,
            details={
                "cases": len(cases),
                "accepted": accepted_n,
                "refused": refused_n,
                "unexpected": unexpected_n,
                "diffs": len(diffs),
                "sample_diffs": diffs[:20],
                "distinct_masked_reasons": len(masked_reasons),
                "base_refusal_sites": base_refusal_site_count,
            },
        ),
        res_tool,
    )


# ---------------------------------------------------------------------------
# Section 3: consumers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Hit:
    category: str  # "a", "b", "c", "d", "e"
    path: str      # relative to visually-explain/, e.g. "film/make.py"
    line: int
    source: str    # stripped source line


@dataclass(frozen=True)
class MatchSite:
    path: str
    start_line: int
    end_line: int

    def label(self) -> str:
        return f"{self.path}:{self.start_line}-{self.end_line}"


@dataclass
class ConsumerScan:
    outside_hits: dict[str, list[Hit]]
    reader_hits: dict[str, list[Hit]]
    allowlisted_hits: dict[str, list[Hit]]
    match_sites: list[MatchSite]
    direction_classes: set[str]
    direction_union_classes: set[str]
    has_direction_module: bool


def load_allowlist(path: Path) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) < 2:
            raise ValueError(f"malformed allowlist line in {path}: {raw!r}")
        out.add((parts[0].strip(), parts[1].strip()))
    return out


def _collect_union_names(node: ast.expr) -> set[str]:
    if isinstance(node, ast.Name):
        return {node.id}
    if isinstance(node, ast.Attribute):
        return {node.attr}
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _collect_union_names(node.left) | _collect_union_names(node.right)
    if isinstance(node, ast.Subscript):
        # Support Union[A, B]
        base_name = ""
        if isinstance(node.value, ast.Name):
            base_name = node.value.id
        elif isinstance(node.value, ast.Attribute):
            base_name = node.value.attr
        if base_name == "Union":
            if isinstance(node.slice, ast.Tuple):
                out: set[str] = set()
                for el in node.slice.elts:
                    out |= _collect_union_names(el)
                return out
            return _collect_union_names(node.slice)
    return set()


def extract_direction_classes(direction_py: Path) -> tuple[set[str], set[str]]:
    """Return (all_classes_in_direction_py, resolved_Direction_union_classes) by AST."""
    if not direction_py.is_file():
        return set(), set()
    tree = ast.parse(direction_py.read_text(encoding="utf-8"), filename=str(direction_py))
    all_classes: set[str] = set()
    aliases: dict[str, set[str]] = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.ClassDef):
            all_classes.add(stmt.name)
        elif isinstance(stmt, ast.TypeAlias) and isinstance(stmt.name, ast.Name):
            aliases[stmt.name.id] = _collect_union_names(stmt.value)
        elif isinstance(stmt, ast.Assign):
            for tgt in stmt.targets:
                if isinstance(tgt, ast.Name):
                    names = _collect_union_names(stmt.value)
                    if names:
                        aliases[tgt.id] = names
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
            names = _collect_union_names(stmt.value)
            if names:
                aliases[stmt.target.id] = names

    union_classes: set[str] = set()
    if "Direction" in aliases:
        work = list(aliases["Direction"])
        visited: set[str] = set()
        while work:
            nm = work.pop()
            if nm in visited:
                continue
            visited.add(nm)
            if nm in all_classes:
                union_classes.add(nm)
            elif nm in aliases:
                work.extend(aliases[nm])
    return all_classes, union_classes


def _str_literals_in_expr(node: ast.expr) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        out: list[str] = []
        for el in node.elts:
            if isinstance(el, ast.Constant) and isinstance(el.value, str):
                out.append(el.value)
        return out
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("frozenset", "set", "tuple", "list")
        and len(node.args) == 1
    ):
        return _str_literals_in_expr(node.args[0])
    return []


def _direction_import_aliases(tree: ast.Module, dir_classes: set[str]) -> tuple[set[str], dict[str, str]]:
    """Return (module_aliases_for_direction, local_name -> original_class_name)."""
    mod_aliases: set[str] = set()
    cls_aliases: dict[str, str] = {c: c for c in dir_classes}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "film.direction" or a.name.endswith(".direction"):
                    mod_aliases.add(a.asname or a.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == "direction" or mod.endswith(".direction"):
                for a in node.names:
                    if a.name in dir_classes:
                        cls_aliases[a.asname or a.name] = a.name
            elif mod in ("", "film") or node.level >= 1:
                for a in node.names:
                    if a.name == "direction":
                        mod_aliases.add(a.asname or a.name)
    return mod_aliases, cls_aliases


def _resolve_class_ref(node: ast.expr, mod_aliases: set[str], cls_aliases: dict[str, str], dir_classes: set[str]) -> str | None:
    if isinstance(node, ast.Name):
        orig = cls_aliases.get(node.id)
        if orig is not None and orig in dir_classes:
            return orig
    elif isinstance(node, ast.Attribute):
        if node.attr in dir_classes:
            if isinstance(node.value, ast.Name) and node.value.id in mod_aliases:
                return node.attr
            if isinstance(node.value, ast.Attribute) and node.value.attr == "direction":
                return node.attr
    return None


def _expr_names_direction_class(
    node: ast.expr,
    mod_aliases: set[str],
    cls_aliases: dict[str, str],
    dir_classes: set[str],
) -> bool:
    if _resolve_class_ref(node, mod_aliases, cls_aliases, dir_classes) is not None:
        return True
    if isinstance(node, ast.Tuple):
        return any(_expr_names_direction_class(el, mod_aliases, cls_aliases, dir_classes) for el in node.elts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return (
            _expr_names_direction_class(node.left, mod_aliases, cls_aliases, dir_classes)
            or _expr_names_direction_class(node.right, mod_aliases, cls_aliases, dir_classes)
        )
    return False


def _pattern_direction_classes(
    pat: ast.pattern,
    mod_aliases: set[str],
    cls_aliases: dict[str, str],
    dir_classes: set[str],
) -> set[str]:
    found: set[str] = set()
    for sub in ast.walk(pat):
        if isinstance(sub, ast.MatchClass):
            orig = _resolve_class_ref(sub.cls, mod_aliases, cls_aliases, dir_classes)
            if orig is not None:
                found.add(orig)
    return found


def _is_wildcard_pattern(pat: ast.pattern) -> tuple[bool, str | None]:
    """Return (True, bound_name_or_None) for `case _:`, `case x:`, or `case _ as x:`."""
    if isinstance(pat, ast.MatchAs):
        if pat.pattern is None:
            return True, pat.name
        if (
            isinstance(pat.pattern, ast.MatchAs)
            and pat.pattern.pattern is None
            and pat.pattern.name is None
        ):
            return True, pat.name
    return False, None


def _is_valid_assert_never_case(case: ast.match_case) -> bool:
    if case.guard is not None:
        return False
    is_wc, var_name = _is_wildcard_pattern(case.pattern)
    if not is_wc or var_name is None:
        return False
    if len(case.body) != 1:
        return False
    stmt = case.body[0]
    if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
        return False
    call = stmt.value
    is_an = (
        (isinstance(call.func, ast.Name) and call.func.id == "assert_never")
        or (isinstance(call.func, ast.Attribute) and call.func.attr == "assert_never")
    )
    if not is_an or len(call.args) != 1 or call.keywords:
        return False
    arg0 = call.args[0]
    return isinstance(arg0, ast.Name) and arg0.id == var_name


def scan_consumers(film_dir: Path, allowlist: set[tuple[str, str]]) -> ConsumerScan:
    direction_py = film_dir / "direction.py"
    has_direction = direction_py.is_file()
    all_dir_classes, union_dir_classes = extract_direction_classes(direction_py)
    match_target_classes = union_dir_classes if union_dir_classes else all_dir_classes

    outside: dict[str, list[Hit]] = {k: [] for k in ("a", "b", "c", "d", "e")}
    reader: dict[str, list[Hit]] = {k: [] for k in ("a", "b", "c", "d", "e")}
    allowlisted: dict[str, list[Hit]] = {k: [] for k in ("a", "b", "c", "d", "e")}
    match_sites: list[MatchSite] = []

    ve_root = film_dir.parent
    for py_file in sorted(film_dir.rglob("*.py")):
        rel = py_file.relative_to(ve_root).as_posix()
        is_reader = rel == "film/story.py"
        src = py_file.read_text(encoding="utf-8")
        lines = src.splitlines()
        tree = ast.parse(src, filename=str(py_file))
        mod_aliases, cls_aliases = _direction_import_aliases(tree, all_dir_classes)

        file_hits: dict[str, set[int]] = {k: set() for k in ("a", "b", "c", "d", "e")}

        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                if node.attr == "verb":
                    file_hits["a"].add(node.lineno)
                elif node.attr in ("who", "what"):
                    file_hits["b"].add(node.lineno)

            elif isinstance(node, ast.Compare):
                left = node.left
                for op, comp in zip(node.ops, node.comparators):
                    if isinstance(op, (ast.Eq, ast.NotEq, ast.In, ast.NotIn)):
                        lits = _str_literals_in_expr(left) + _str_literals_in_expr(comp)
                        if any(s in VERB_LITERALS for s in lits):
                            file_hits["c"].add(node.lineno)
                    if (
                        isinstance(op, (ast.In, ast.NotIn))
                        and isinstance(left, ast.Constant)
                        and isinstance(left.value, str)
                        and left.value in SPLIT_SEPARATORS
                    ):
                        file_hits["d"].add(node.lineno)
                    left = comp

            elif isinstance(node, ast.MatchValue):
                if any(s in VERB_LITERALS for s in _str_literals_in_expr(node.value)):
                    file_hits["c"].add(node.lineno)

            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    if node.func.attr in ("startswith", "endswith"):
                        if node.args and any(s in VERB_LITERALS for s in _str_literals_in_expr(node.args[0])):
                            file_hits["c"].add(node.lineno)
                    elif node.func.attr in ("split", "partition", "rpartition"):
                        sep_expr: ast.expr | None = node.args[0] if node.args else None
                        if sep_expr is None:
                            for kw in node.keywords:
                                if kw.arg == "sep":
                                    sep_expr = kw.value
                                    break
                        if (
                            sep_expr is not None
                            and isinstance(sep_expr, ast.Constant)
                            and isinstance(sep_expr.value, str)
                            and sep_expr.value in SPLIT_SEPARATORS
                        ):
                            file_hits["d"].add(node.lineno)
                if (
                    all_dir_classes
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "isinstance"
                    and len(node.args) >= 2
                    and _expr_names_direction_class(node.args[1], mod_aliases, cls_aliases, all_dir_classes)
                ):
                    file_hits["e"].add(node.lineno)

            elif isinstance(node, ast.Match) and all_dir_classes:
                matched_any_dir: set[str] = set()
                matched_union_dir: set[str] = set()
                for c in node.cases:
                    cls_set = _pattern_direction_classes(c.pattern, mod_aliases, cls_aliases, all_dir_classes)
                    matched_any_dir |= cls_set
                    matched_union_dir |= (cls_set & match_target_classes)
                if matched_any_dir:
                    if matched_union_dir:
                        match_sites.append(
                            MatchSite(
                                path=rel,
                                start_line=node.lineno,
                                end_line=node.end_lineno or node.lineno,
                            )
                        )
                    has_valid_last = bool(node.cases) and _is_valid_assert_never_case(node.cases[-1])
                    bad_wildcard_found = False
                    for c in node.cases:
                        is_wc, _ = _is_wildcard_pattern(c.pattern)
                        if is_wc and not _is_valid_assert_never_case(c):
                            file_hits["e"].add(c.pattern.lineno)
                            bad_wildcard_found = True
                    if not has_valid_last and not bad_wildcard_found:
                        file_hits["e"].add(node.lineno)

        for cat in ("a", "b", "c", "d", "e"):
            for ln in sorted(file_hits[cat]):
                src_line = lines[ln - 1].strip() if 1 <= ln <= len(lines) else ""
                hit = Hit(category=cat, path=rel, line=ln, source=src_line)
                if is_reader:
                    reader[cat].append(hit)
                elif cat in ("c", "d") and (rel, src_line) in allowlist:
                    allowlisted[cat].append(hit)
                else:
                    outside[cat].append(hit)

    match_sites.sort(key=lambda m: (m.path, m.start_line))
    return ConsumerScan(
        outside_hits=outside,
        reader_hits=reader,
        allowlisted_hits=allowlisted,
        match_sites=match_sites,
        direction_classes=all_dir_classes,
        direction_union_classes=union_dir_classes,
        has_direction_module=has_direction,
    )


def run_section_consumers(tool: Path, base: Path) -> tuple[SectionOutcome, ConsumerScan, ConsumerScan]:
    t0 = time.monotonic()
    allowlist = load_allowlist(ALLOWLIST_PATH)
    scan_base = scan_consumers(base / "visually-explain" / "film", allowlist)
    scan_tool = scan_consumers(tool / "visually-explain" / "film", allowlist)

    print("  [consumers] counts outside film/story.py (after allowlist) — base -> tool:", flush=True)
    for cat, desc in (
        ("a", ".verb accesses"),
        ("b", ".who/.what accesses"),
        ("c", "verb string tests"),
        ("d", "separator splits/in"),
        ("e", "isinstance/bare case _"),
    ):
        nb = len(scan_base.outside_hits[cat])
        nt = len(scan_tool.outside_hits[cat])
        al = len(scan_tool.allowlisted_hits[cat])
        rd = len(scan_tool.reader_hits[cat])
        print(f"    ({cat}) {desc:<24s} base={nb:<4d} tool={nt:<4d} (allowlisted={al}, reader={rd})", flush=True)
        for h in scan_tool.outside_hits[cat]:
            print(f"        {h.path}:{h.line}: {h.source}", flush=True)

    print("  [consumers] inside reader (film/story.py, informational only):", flush=True)
    for cat in ("a", "b", "c", "d", "e"):
        if scan_tool.reader_hits[cat]:
            print(f"    ({cat}) count={len(scan_tool.reader_hits[cat])}", flush=True)
            for h in scan_tool.reader_hits[cat]:
                print(f"        {h.path}:{h.line}: {h.source}", flush=True)

    print(f"  [consumers] match sites ({len(scan_tool.match_sites)}):", flush=True)
    for ms in scan_tool.match_sites:
        print(f"    {ms.label()}", flush=True)

    tool_counts = {k: len(scan_tool.outside_hits[k]) for k in ("a", "b", "c", "d", "e")}
    base_counts = {k: len(scan_base.outside_hits[k]) for k in ("a", "b", "c", "d", "e")}
    passed = (
        scan_tool.has_direction_module
        and bool(scan_tool.direction_union_classes)
        and all(v == 0 for v in tool_counts.values())
    )
    wall = round(time.monotonic() - t0, 2)
    summary = (
        f"tool=({tool_counts['a']},{tool_counts['b']},{tool_counts['c']},{tool_counts['d']},{tool_counts['e']}) "
        f"base=({base_counts['a']},{base_counts['b']},{base_counts['c']},{base_counts['d']},{base_counts['e']}) "
        f"matches={len(scan_tool.match_sites)}"
    )
    return (
        SectionOutcome(
            number=3,
            name="consumers",
            passed=passed,
            summary=summary,
            wall_seconds=wall,
            details={
                "tool_outside_counts": {k: v for k, v in tool_counts.items()},
                "base_outside_counts": {k: v for k, v in base_counts.items()},
                "tool_reader_counts": {k: len(scan_tool.reader_hits[k]) for k in ("a", "b", "c", "d", "e")},
                "tool_allowlisted_counts": {k: len(scan_tool.allowlisted_hits[k]) for k in ("a", "b", "c", "d", "e")},
                "match_sites": [m.label() for m in scan_tool.match_sites],
                "has_direction_module": scan_tool.has_direction_module,
                "direction_union_classes": sorted(scan_tool.direction_union_classes),
            },
        ),
        scan_tool,
        scan_base,
    )


# ---------------------------------------------------------------------------
# Section 4: refusals
# ---------------------------------------------------------------------------


@dataclass
class RefusalCallSite:
    path: str
    line: int
    source: str
    id_kind: str  # "literal", "passthrough", "non_literal", "missing", "invalid_literal"
    literal_id: str | None
    enclosing_func: str | None


@dataclass
class RefusalScan:
    init_has_id: bool
    init_id_has_default: bool
    init_id_pos_index: int | None
    init_id_kw_allowed: bool
    subclasses: list[str]
    table_source: str | None
    table_ids: set[str] | None
    invalid_table_entries: list[str]
    sites: list[RefusalCallSite]
    non_literal_functions: list[str]
    used_literal_ids: set[str]
    unknown_literal_ids: set[str]
    unused_table_ids: set[str]


def _extract_literal_strings_from_table_expr(expr: ast.expr) -> tuple[set[str] | None, list[str]]:
    """Extract strings from a tuple/list/set/frozenset/dict/Literal[...] AST node."""
    invalid: list[str] = []
    out: set[str] = set()

    def collect_seq(elts: list[ast.expr]) -> set[str]:
        res: set[str] = set()
        for el in elts:
            if isinstance(el, ast.Constant) and isinstance(el.value, str):
                res.add(el.value)
            else:
                invalid.append(ast.dump(el))
        return res

    if isinstance(expr, (ast.Tuple, ast.List, ast.Set)):
        return collect_seq(expr.elts), invalid
    if isinstance(expr, ast.Dict):
        for k in expr.keys:
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                out.add(k.value)
            else:
                invalid.append(ast.dump(k) if k is not None else "None")
        return out, invalid
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id in ("frozenset", "set", "tuple", "list")
        and len(expr.args) == 1
    ):
        return _extract_literal_strings_from_table_expr(expr.args[0])
    if isinstance(expr, ast.Subscript):
        base_nm = ""
        if isinstance(expr.value, ast.Name):
            base_nm = expr.value.id
        elif isinstance(expr.value, ast.Attribute):
            base_nm = expr.value.attr
        if base_nm == "Literal":
            if isinstance(expr.slice, ast.Tuple):
                return collect_seq(expr.slice.elts), invalid
            return collect_seq([expr.slice]), invalid
    return None, invalid


def extract_refusal_ids(film_dir: Path) -> tuple[set[str] | None, str | None, list[str]]:
    """Read REFUSAL_IDS by AST from film/story.py or film/direction.py (never importing)."""
    for fname in ("story.py", "direction.py"):
        p = film_dir / fname
        if not p.is_file():
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        for stmt in tree.body:
            target_expr: ast.expr | None = None
            if isinstance(stmt, ast.TypeAlias) and isinstance(stmt.name, ast.Name) and stmt.name.id == "REFUSAL_IDS":
                target_expr = stmt.value
            elif isinstance(stmt, ast.Assign):
                if any(isinstance(t, ast.Name) and t.id == "REFUSAL_IDS" for t in stmt.targets):
                    target_expr = stmt.value
            elif (
                isinstance(stmt, ast.AnnAssign)
                and isinstance(stmt.target, ast.Name)
                and stmt.target.id == "REFUSAL_IDS"
                and stmt.value is not None
            ):
                target_expr = stmt.value
            if target_expr is not None:
                ids, invalid = _extract_literal_strings_from_table_expr(target_expr)
                return ids, f"film/{fname}", invalid
    return None, None, []


def _inspect_refusal_init(story_py: Path) -> tuple[bool, bool, int | None, bool]:
    """Inspect Refusal.__init__ in film/story.py -> (has_id, has_default, pos_index, kw_allowed)."""
    if not story_py.is_file():
        return False, False, None, False
    tree = ast.parse(story_py.read_text(encoding="utf-8"), filename=str(story_py))
    for stmt in tree.body:
        if isinstance(stmt, ast.ClassDef) and stmt.name == "Refusal":
            for item in stmt.body:
                if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                    args = item.args
                    pos_all = [*args.posonlyargs, *args.args]
                    # Drop self
                    pos_params = pos_all[1:] if pos_all else []
                    n_pos = len(pos_params)
                    n_def = len(args.defaults)
                    first_def_idx = n_pos - n_def
                    for idx, arg in enumerate(pos_params):
                        if arg.arg == "id":
                            has_def = idx >= first_def_idx
                            is_posonly = idx < max(0, len(args.posonlyargs) - 1)
                            return True, has_def, idx, not is_posonly
                    for arg, kw_def in zip(args.kwonlyargs, args.kw_defaults):
                        if arg.arg == "id":
                            return True, kw_def is not None, None, True
                    return False, False, None, False
    return False, False, None, False


def _refusal_import_aliases(tree: ast.Module, is_story: bool) -> tuple[set[str], set[str]]:
    """Return (local_Refusal_names, local_story_module_names)."""
    ref_names: set[str] = {"Refusal"} if is_story else set()
    story_mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "film.story" or a.name.endswith(".story"):
                    story_mods.add(a.asname or a.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == "story" or mod.endswith(".story"):
                for a in node.names:
                    if a.name == "Refusal":
                        ref_names.add(a.asname or a.name)
            elif mod in ("", "film") or node.level >= 1:
                for a in node.names:
                    if a.name == "story":
                        story_mods.add(a.asname or a.name)
    return ref_names, story_mods


def _is_refusal_expr(node: ast.expr, ref_names: set[str], story_mods: set[str]) -> bool:
    if isinstance(node, ast.Name) and node.id in ref_names:
        return True
    if isinstance(node, ast.Attribute) and node.attr == "Refusal":
        if isinstance(node.value, ast.Name) and node.value.id in story_mods:
            return True
        if isinstance(node.value, ast.Attribute) and node.value.attr == "story":
            return True
    return False


def scan_refusals(film_dir: Path) -> RefusalScan:
    story_py = film_dir / "story.py"
    has_id, has_default, pos_idx, kw_allowed = _inspect_refusal_init(story_py)
    table_ids, table_src, invalid_entries = extract_refusal_ids(film_dir)
    if table_ids is not None:
        for tid in sorted(table_ids):
            if not REFUSAL_ID_RE.fullmatch(tid):
                invalid_entries.append(f"invalid id format: {tid!r}")

    subclasses: list[str] = []
    sites: list[RefusalCallSite] = []
    non_literal_funcs: set[str] = set()
    used_literals: set[str] = set()
    ve_root = film_dir.parent

    for py_file in sorted(film_dir.rglob("*.py")):
        rel = py_file.relative_to(ve_root).as_posix()
        is_story = rel == "film/story.py"
        src = py_file.read_text(encoding="utf-8")
        lines = src.splitlines()
        tree = ast.parse(src, filename=str(py_file))
        ref_names, story_mods = _refusal_import_aliases(tree, is_story)

        def visit(node: ast.AST, func_stack: list[str]) -> None:
            if isinstance(node, ast.ClassDef):
                for base_expr in node.bases:
                    if _is_refusal_expr(base_expr, ref_names, story_mods):
                        subclasses.append(f"{rel}:{node.lineno}: class {node.name}")
                for child in ast.iter_child_nodes(node):
                    visit(child, func_stack)
                return

            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                label = f"{rel}:{node.lineno}: {node.name}"
                for child in ast.iter_child_nodes(node):
                    visit(child, [*func_stack, label])
                return

            if isinstance(node, ast.Call) and _is_refusal_expr(node.func, ref_names, story_mods):
                id_expr: ast.expr | None = None
                if kw_allowed:
                    for kw in node.keywords:
                        if kw.arg == "id":
                            id_expr = kw.value
                            break
                if id_expr is None and pos_idx is not None and len(node.args) > pos_idx:
                    id_expr = node.args[pos_idx]
                elif id_expr is None and not has_id:
                    # On base (2-arg Refusal), still check if someone passed id=... or 3rd arg
                    for kw in node.keywords:
                        if kw.arg == "id":
                            id_expr = kw.value
                            break
                    if id_expr is None and len(node.args) >= 3:
                        id_expr = node.args[2]

                enclosing = func_stack[-1] if func_stack else None
                src_ln = lines[node.lineno - 1].strip() if 1 <= node.lineno <= len(lines) else ""
                if id_expr is None:
                    sites.append(RefusalCallSite(rel, node.lineno, src_ln, "missing", None, enclosing))
                elif isinstance(id_expr, ast.Constant) and isinstance(id_expr.value, str):
                    if REFUSAL_ID_RE.fullmatch(id_expr.value):
                        used_literals.add(id_expr.value)
                        sites.append(RefusalCallSite(rel, node.lineno, src_ln, "literal", id_expr.value, enclosing))
                    else:
                        sites.append(RefusalCallSite(rel, node.lineno, src_ln, "invalid_literal", id_expr.value, enclosing))
                elif isinstance(id_expr, ast.Attribute) and id_expr.attr == "id":
                    sites.append(RefusalCallSite(rel, node.lineno, src_ln, "passthrough", None, enclosing))
                else:
                    sites.append(RefusalCallSite(rel, node.lineno, src_ln, "non_literal", None, enclosing))
                    if enclosing is not None:
                        non_literal_funcs.add(enclosing)

            for child in ast.iter_child_nodes(node):
                visit(child, func_stack)

        visit(tree, [])

    unknown_literals = used_literals - (table_ids or set())
    unused_table = (table_ids or set()) - used_literals
    return RefusalScan(
        init_has_id=has_id,
        init_id_has_default=has_default,
        init_id_pos_index=pos_idx,
        init_id_kw_allowed=kw_allowed,
        subclasses=sorted(subclasses),
        table_source=table_src,
        table_ids=table_ids,
        invalid_table_entries=invalid_entries,
        sites=sites,
        non_literal_functions=sorted(non_literal_funcs),
        used_literal_ids=used_literals,
        unknown_literal_ids=unknown_literals,
        unused_table_ids=unused_table,
    )


def run_section_refusals(
    tool: Path,
    base: Path,
    seed: int,
    tool_corpus_results: list[dict[str, JsonValue]] | None,
) -> SectionOutcome:
    t0 = time.monotonic()
    scan = scan_refusals(tool / "visually-explain" / "film")

    if tool_corpus_results is None:
        cases = _generate_refusal_corpus(base, seed)
        tool_corpus_results = _run_parser_worker(tool, cases)

    runtime_refusals = 0
    runtime_bad_id = 0
    runtime_ids: set[str] = set()
    table_set = scan.table_ids or set()
    for r in tool_corpus_results:
        if r.get("accepted") is False and "unexpected_error" not in r:
            runtime_refusals += 1
            rid = r.get("refusal_id")
            if isinstance(rid, str) and rid and rid in table_set:
                runtime_ids.add(rid)
            else:
                runtime_bad_id += 1

    with_id_n = sum(1 for s in scan.sites if s.id_kind in ("literal", "passthrough"))
    bad_sites = [s for s in scan.sites if s.id_kind not in ("literal", "passthrough")]

    print(
        f"  [refusals] sites={len(scan.sites)} with_id={with_id_n} "
        f"distinct_literal_ids={len(scan.used_literal_ids)} "
        f"table={scan.table_source or 'MISSING'}({len(table_set)}) "
        f"unused_table={len(scan.unused_table_ids)} "
        f"unknown_literals={len(scan.unknown_literal_ids)} "
        f"subclasses={len(scan.subclasses)}",
        flush=True,
    )
    print(
        f"  [refusals] init_has_id={scan.init_has_id} init_id_has_default={scan.init_id_has_default} "
        f"runtime_refusals={runtime_refusals} runtime_bad_id={runtime_bad_id} "
        f"runtime_distinct_ids={len(runtime_ids)}",
        flush=True,
    )
    if scan.non_literal_functions:
        print("  [refusals] functions building Refusal with non-literal id (for review):", flush=True)
        for fn in scan.non_literal_functions:
            print(f"    {fn}", flush=True)
    for s in bad_sites:
        print(f"    BAD SITE ({s.id_kind}): {s.path}:{s.line}: {s.source}", flush=True)

    passed = (
        scan.init_has_id
        and not scan.init_id_has_default
        and not scan.subclasses
        and scan.table_ids is not None
        and len(scan.table_ids) > 0
        and not scan.invalid_table_entries
        and not bad_sites
        and not scan.unknown_literal_ids
        and not scan.unused_table_ids
        and runtime_refusals > 0
        and runtime_bad_id == 0
    )
    wall = round(time.monotonic() - t0, 2)
    summary = (
        f"sites={len(scan.sites)}, with_id={with_id_n}, distinct_ids={len(scan.used_literal_ids)}, "
        f"runtime_ids={len(runtime_ids)}/{len(table_set)}"
    )
    return SectionOutcome(
        number=4,
        name="refusals",
        passed=passed,
        summary=summary,
        wall_seconds=wall,
        details={
            "sites": len(scan.sites),
            "sites_with_id": with_id_n,
            "distinct_ids": len(scan.used_literal_ids),
            "table_source": scan.table_source,
            "table_size": len(table_set),
            "unused_table_ids": sorted(scan.unused_table_ids),
            "unknown_literal_ids": sorted(scan.unknown_literal_ids),
            "invalid_table_entries": scan.invalid_table_entries,
            "subclasses": scan.subclasses,
            "non_literal_functions": scan.non_literal_functions,
            "init_has_id": scan.init_has_id,
            "init_id_has_default": scan.init_id_has_default,
            "runtime_refusals": runtime_refusals,
            "runtime_bad_id": runtime_bad_id,
            "runtime_distinct_ids": len(runtime_ids),
        },
    )


# ---------------------------------------------------------------------------
# Section 5: record
# ---------------------------------------------------------------------------


def _choose_ch2_damage(ch2_good: str, seed: int) -> tuple[str, str]:
    """Return (damage_name, damaged_ch2_text) with a single clean parse refusal."""
    rng = random.Random(seed)
    candidates: list[tuple[str, str]] = [
        (
            "unknown_pose",
            ch2_good.replace("> model.writing @writes", "> model.unknown_pose_xyz @writes", 1),
        ),
        (
            "bad_cue_word",
            ch2_good.replace("> model.writing @writes", "> model.writing @nonexistentcueword", 1),
        ),
        (
            "long_sentence",
            ch2_good.replace(
                "S The model writes the plan first, as plain text.",
                "S The model writes the entire plan first as completely plain and unformatted text "
                "using far too many extra spoken words in one single breath right now.",
                1,
            ),
        ),
        (
            "unknown_member",
            ch2_good.replace("> gate.closed @straight", "> ghost_actor.closed @straight", 1),
        ),
        (
            "missing_term_mark",
            ch2_good.replace("*C line*", "C line", 1),
        ),
        (
            "value_too_long",
            ch2_good.replace(
                "> model.writing @writes",
                "> model.writing (this value is much longer than fourteen chars) @writes",
                1,
            ),
        ),
    ]
    valid = [(name, txt) for name, txt in candidates if txt != ch2_good]
    return rng.choice(valid)


def _is_int_strict(v: JsonValue) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num_strict(v: JsonValue) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate_record_lines(
    raw_lines: list[str],
    table_ids: set[str],
) -> tuple[list[dict[str, JsonValue]], list[str]]:
    """Parse and schema-validate every JSON line in attempts.jsonl."""
    records: list[dict[str, JsonValue]] = []
    errors: list[str] = []
    for idx, ln in enumerate(raw_lines, 1):
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError as exc:
            errors.append(f"line {idx}: invalid json ({exc})")
            continue
        if not isinstance(obj, dict):
            errors.append(f"line {idx}: expected JSON object")
            continue
        records.append(obj)

        req_keys = ("for", "chapter", "drawing", "attempt", "repair", "accepted", "refusals", "text", "tokens", "seconds")
        for k in req_keys:
            if k not in obj:
                errors.append(f"line {idx}: missing key {k!r}")
        if obj.get("for") not in ("plan", "chapter", "drawing"):
            errors.append(f"line {idx}: bad 'for'={obj.get('for')!r}")
        ch_v = obj.get("chapter")
        if ch_v is not None and not _is_int_strict(ch_v):
            errors.append(f"line {idx}: bad 'chapter'={ch_v!r}")
        dr_v = obj.get("drawing")
        if dr_v is not None and not isinstance(dr_v, str):
            errors.append(f"line {idx}: bad 'drawing'={dr_v!r}")
        att_v = obj.get("attempt")
        if not _is_int_strict(att_v) or (isinstance(att_v, int) and att_v < 1):
            errors.append(f"line {idx}: bad 'attempt'={att_v!r}")
        if not isinstance(obj.get("repair"), bool):
            errors.append(f"line {idx}: bad 'repair'={obj.get('repair')!r}")
        acc_v = obj.get("accepted")
        if not isinstance(acc_v, bool):
            errors.append(f"line {idx}: bad 'accepted'={acc_v!r}")
        if not isinstance(obj.get("text"), str):
            errors.append(f"line {idx}: bad 'text' type")
        tok_v = obj.get("tokens")
        if tok_v is not None and not isinstance(tok_v, dict):
            errors.append(f"line {idx}: bad 'tokens' type")
        sec_v = obj.get("seconds")
        if not _is_num_strict(sec_v) or (isinstance(sec_v, (int, float)) and sec_v < 0):
            errors.append(f"line {idx}: bad 'seconds'={sec_v!r}")

        refs = obj.get("refusals")
        if not isinstance(refs, list):
            errors.append(f"line {idx}: bad 'refusals' type")
        else:
            if acc_v is True and refs:
                errors.append(f"line {idx}: accepted line must have empty refusals")
            if acc_v is False and not refs:
                errors.append(f"line {idx}: refused line must have non-empty refusals")
            for r_idx, r_item in enumerate(refs):
                if not isinstance(r_item, dict):
                    errors.append(f"line {idx}: refusal[{r_idx}] not object")
                    continue
                r_id = r_item.get("id")
                r_line = r_item.get("line")
                r_reason = r_item.get("reason")
                if not isinstance(r_id, str) or not r_id:
                    errors.append(f"line {idx}: refusal[{r_idx}] bad id {r_id!r}")
                elif table_ids and r_id not in table_ids:
                    errors.append(f"line {idx}: refusal[{r_idx}] id {r_id!r} not in REFUSAL_IDS")
                if not _is_int_strict(r_line):
                    errors.append(f"line {idx}: refusal[{r_idx}] bad line {r_line!r}")
                if not isinstance(r_reason, str) or not r_reason:
                    errors.append(f"line {idx}: refusal[{r_idx}] bad reason {r_reason!r}")
    return records, errors


def _install_fake_claude(bin_dir: Path) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = bin_dir / "claude"
    shutil.copy2(FAKE_WRITER_PATH, target)
    target.chmod(0o755)
    return target


def _direct_parse_chapter_refusal(
    tool: Path,
    plan_text: str,
    ch2_damaged: str,
    request: str,
) -> tuple[int | None, str | None, str | None]:
    cases: list[dict[str, JsonValue]] = [{
        "id": "ch2_direct",
        "kind": "chapter",
        "plan_key": "five-chapter-screen",
        "plan_text": plan_text,
        "plan_chapters": 5,
        "plan_drawings": {},
        "text": ch2_damaged,
        "chapter_n": 2,
        "request": request,
        "idle": False,
    }]
    res = _run_parser_worker(tool, cases)
    if not res or res[0].get("accepted") is not False or "unexpected_error" in res[0]:
        return None, None, None
    ln = res[0].get("line")
    rsn = res[0].get("reason")
    rid = res[0].get("refusal_id")
    return (
        ln if isinstance(ln, int) else None,
        rsn if isinstance(rsn, str) else None,
        rid if isinstance(rid, str) else None,
    )


def run_section_record(tool: Path, base: Path, seed: int) -> SectionOutcome:
    t0 = time.monotonic()
    fix = base / "visually-explain" / "incremental" / "fixtures" / "five-chapter-screen"
    plan_text = (fix / "plan.txt").read_text(encoding="utf-8")
    request = (fix / "request.txt").read_text(encoding="utf-8").strip()
    ch2_good = (fix / "ch2.txt").read_text(encoding="utf-8")
    ch3_good = (fix / "ch3.txt").read_text(encoding="utf-8")
    damage_name, ch2_damaged = _choose_ch2_damage(ch2_good, seed)
    ch3_redo = ch3_good.replace("We don't wait for the whole plan.", "We never wait for the whole plan.", 1)

    table_ids, _, _ = extract_refusal_ids(tool / "visually-explain" / "film")
    table_set = table_ids or set()
    direct_line, direct_reason, _direct_id = _direct_parse_chapter_refusal(tool, plan_text, ch2_damaged, request)

    errors: list[str] = []
    fake_count_make = 0
    rec_count_make = 0
    rec_count_after_redo = 0
    stderr_equal = False
    bytes_equal = False

    with tempfile.TemporaryDirectory(prefix="ve-lang-record-") as td_s:
        td = Path(td_s)
        et_root = td / "et"
        eb_root = td / "eb"
        try:
            tool_out = td / "made_tool"
            base_out = td / "made_base"

            # Tool make
            bin_t = td / "bin_t"
            _install_fake_claude(bin_t)
            log_t = td / "fake_log_t.jsonl"
            state_t = td / "fake_state_t.json"
            cfg_t = td / "fake_cfg_t.json"
            cfg_t.write_text(json.dumps({
                "src": str(fix),
                "log_file": str(log_t),
                "state_file": str(state_t),
                "damage": {"ch2": ch2_damaged},
            }), encoding="utf-8")
            env_t = _make_isolated_env(et_root, tool)
            env_t["VE_LANG_FAKE_CLAUDE_CFG"] = str(cfg_t)
            env_t["PATH"] = f"{bin_t}:{env_t.get('PATH', '')}"

            p_tool = _run_proc(
                [
                    str(tool / "visually-explain" / "bin" / "film"),
                    "make",
                    "--request",
                    request,
                    "--minutes",
                    "5",
                    "--out",
                    str(tool_out),
                ],
                cwd=tool,
                env=env_t,
                timeout=400,
            )
            if p_tool.returncode != 0:
                errors.append(f"tool make failed (rc={p_tool.returncode}): {p_tool.stderr[-400:]}")

            # Base make with same fake & seed
            bin_b = td / "bin_b"
            _install_fake_claude(bin_b)
            log_b = td / "fake_log_b.jsonl"
            state_b = td / "fake_state_b.json"
            cfg_b = td / "fake_cfg_b.json"
            cfg_b.write_text(json.dumps({
                "src": str(fix),
                "log_file": str(log_b),
                "state_file": str(state_b),
                "damage": {"ch2": ch2_damaged},
            }), encoding="utf-8")
            env_b = _make_isolated_env(eb_root, base)
            env_b["VE_LANG_FAKE_CLAUDE_CFG"] = str(cfg_b)
            env_b["PATH"] = f"{bin_b}:{env_b.get('PATH', '')}"

            p_base = _run_proc(
                [
                    str(base / "visually-explain" / "bin" / "film"),
                    "make",
                    "--request",
                    request,
                    "--minutes",
                    "5",
                    "--out",
                    str(base_out),
                ],
                cwd=base,
                env=env_b,
                timeout=400,
            )
            if p_base.returncode != 0:
                errors.append(f"base make failed (rc={p_base.returncode}): {p_base.stderr[-400:]}")

            # Stderr comparison (masked)
            if p_tool.returncode == 0 and p_base.returncode == 0:
                mt = mask_stderr(p_tool.stderr)
                mb = mask_stderr(p_base.stderr)
                stderr_equal = mt == mb
                if not stderr_equal:
                    errors.append(f"stderr differs after mask ({STDERR_MASK_DESC})")
                # Rendered outputs byte-equal (except times.jsonl and RECORD_NAME)
                out_diffs = _compare_film_dirs(
                    tool_out,
                    base_out,
                    ignore_names=frozenset({"times.jsonl", RECORD_NAME}),
                )
                bytes_equal = not out_diffs
                if out_diffs:
                    errors.append("make outputs differ: " + "; ".join(out_diffs[:5]))

            # Inspect fake log & RECORD_NAME
            fake_entries: list[dict[str, JsonValue]] = []
            if log_t.is_file():
                for ln in log_t.read_text(encoding="utf-8").splitlines():
                    if ln.strip():
                        obj = json.loads(ln)
                        if isinstance(obj, dict):
                            fake_entries.append(obj)
            fake_count_make = len(fake_entries)

            rec_path = tool_out / RECORD_NAME
            if not rec_path.is_file():
                errors.append(f"record file missing: {RECORD_NAME}")
            else:
                raw_bytes_before_render = rec_path.read_bytes()
                raw_lines = [ln for ln in raw_bytes_before_render.decode("utf-8").splitlines() if ln.strip()]
                rec_count_make = len(raw_lines)
                recs, schema_errs = validate_record_lines(raw_lines, table_set)
                errors.extend(schema_errs)

                if rec_count_make != fake_count_make:
                    errors.append(f"record line count ({rec_count_make}) != fake answers ({fake_count_make})")

                # Check ch2 refused line and later ch2 repair accepted line
                ch2_refused_idx: int | None = None
                ch2_repaired_idx: int | None = None
                for i, rec in enumerate(recs):
                    if rec.get("for") == "chapter" and rec.get("chapter") == 2:
                        if rec.get("accepted") is False and rec.get("repair") is False and ch2_refused_idx is None:
                            ch2_refused_idx = i
                            if rec.get("text") != ch2_damaged:
                                errors.append("ch2 refused record text != damaged answer byte-for-byte")
                            refs = rec.get("refusals")
                            matched_direct = False
                            if isinstance(refs, list):
                                for r_item in refs:
                                    if (
                                        isinstance(r_item, dict)
                                        and isinstance(r_item.get("id"), str)
                                        and (not table_set or r_item.get("id") in table_set)
                                        and r_item.get("line") == direct_line
                                        and r_item.get("reason") == direct_reason
                                    ):
                                        matched_direct = True
                            if not matched_direct:
                                errors.append(
                                    f"ch2 refused record missing refusal matching direct parser "
                                    f"(expected line={direct_line}, reason={str(direct_reason)[:80]!r})"
                                )
                        elif rec.get("accepted") is True and rec.get("repair") is True:
                            ch2_repaired_idx = i
                            if rec.get("text") != ch2_good:
                                errors.append("ch2 repaired record text != good ch2 text")
                if ch2_refused_idx is None:
                    errors.append("missing refused attempt record for chapter 2")
                if ch2_repaired_idx is None:
                    errors.append("missing repaired accepted attempt record for chapter 2")
                elif ch2_refused_idx is not None and ch2_repaired_idx <= ch2_refused_idx:
                    errors.append("ch2 repair record does not appear after ch2 refused record")

                # For every plan/chapter/drawing the fake was asked for, exactly one accepted line matching fake text
                expected_targets: dict[tuple[str, int | None, str | None], str] = {}
                for fe in fake_entries:
                    fkey = (
                        str(fe.get("for", "")),
                        fe.get("chapter") if isinstance(fe.get("chapter"), int) else None,
                        fe.get("drawing") if isinstance(fe.get("drawing"), str) else None,
                    )
                    # Last answer for each target is the good answer
                    if isinstance(fe.get("text"), str):
                        expected_targets[fkey] = fe["text"]

                for tkey, exp_text in sorted(expected_targets.items(), key=lambda x: str(x[0])):
                    acc_matches = [
                        r for r in recs
                        if (
                            r.get("for") == tkey[0]
                            and r.get("chapter") == tkey[1]
                            and r.get("drawing") == tkey[2]
                            and r.get("accepted") is True
                        )
                    ]
                    if len(acc_matches) != 1:
                        errors.append(f"target {tkey}: expected 1 accepted line, found {len(acc_matches)}")
                    elif acc_matches[0].get("text") != exp_text:
                        errors.append(f"target {tkey}: accepted text != fake writer's answer")

                # Render again and require RECORD_NAME byte-identical
                p_rerender = _run_proc(
                    [str(tool / "visually-explain" / "bin" / "film"), "render", str(tool_out)],
                    cwd=tool,
                    env=env_t,
                    timeout=300,
                )
                if p_rerender.returncode != 0:
                    errors.append(f"render after make failed (rc={p_rerender.returncode})")
                elif rec_path.read_bytes() != raw_bytes_before_render:
                    errors.append(f"render modified {RECORD_NAME} (must never write it)")

                # Redo chapter 3 with a note through the fake writer
                log_redo = td / "fake_log_redo.jsonl"
                state_redo = td / "fake_state_redo.json"
                cfg_redo = td / "fake_cfg_redo.json"
                cfg_redo.write_text(json.dumps({
                    "src": str(fix),
                    "log_file": str(log_redo),
                    "state_file": str(state_redo),
                    "overrides": {"ch3": ch3_redo},
                }), encoding="utf-8")
                env_redo = dict(env_t)
                env_redo["VE_LANG_FAKE_CLAUDE_CFG"] = str(cfg_redo)

                p_redo = _run_proc(
                    [
                        str(tool / "visually-explain" / "bin" / "film"),
                        "redo",
                        "--film",
                        str(tool_out),
                        "--chapter",
                        "3",
                        "--note",
                        "tighten the phrasing slightly",
                    ],
                    cwd=tool,
                    env=env_redo,
                    timeout=300,
                )
                if p_redo.returncode != 0:
                    errors.append(f"redo failed (rc={p_redo.returncode}): {p_redo.stderr[-300:]}")
                else:
                    after_bytes = rec_path.read_bytes()
                    if not after_bytes.startswith(raw_bytes_before_render):
                        errors.append(f"redo altered earlier bytes of {RECORD_NAME}")
                    else:
                        appended_raw = after_bytes[len(raw_bytes_before_render):].decode("utf-8")
                        appended_lines = [ln for ln in appended_raw.splitlines() if ln.strip()]
                        rec_count_after_redo = rec_count_make + len(appended_lines)
                        redo_fake_n = (
                            len([ln for ln in log_redo.read_text(encoding="utf-8").splitlines() if ln.strip()])
                            if log_redo.is_file()
                            else 0
                        )
                        if len(appended_lines) != redo_fake_n or redo_fake_n == 0:
                            errors.append(
                                f"redo appended {len(appended_lines)} record lines, expected {redo_fake_n}"
                            )
                        appended_recs, app_errs = validate_record_lines(appended_lines, table_set)
                        errors.extend(f"redo {e}" for e in app_errs)
                        if not any(
                            r.get("for") == "chapter"
                            and r.get("chapter") == 3
                            and r.get("accepted") is True
                            and r.get("text") == ch3_redo
                            for r in appended_recs
                        ):
                            errors.append("redo did not append accepted chapter 3 record with redo text")
        finally:
            _cleanup_isolated_env(et_root)
            _cleanup_isolated_env(eb_root)

    print(
        f"  [record] damage={damage_name} fake_answers={fake_count_make} "
        f"record_lines={rec_count_make} after_redo={rec_count_after_redo} "
        f"stderr_equal={stderr_equal} bytes_equal={bytes_equal} errors={len(errors)}",
        flush=True,
    )
    print(f"  [record] stderr mask: {STDERR_MASK_DESC}", flush=True)
    for err in errors[:15]:
        print(f"    ERR: {err}", flush=True)

    passed = len(errors) == 0
    wall = round(time.monotonic() - t0, 2)
    summary = (
        f"damage={damage_name}, lines={rec_count_make}/{fake_count_make}, "
        f"stderr_eq={stderr_equal}, bytes_eq={bytes_equal}, errors={len(errors)}"
    )
    return SectionOutcome(
        number=5,
        name="record",
        passed=passed,
        summary=summary,
        wall_seconds=wall,
        details={
            "record_name": RECORD_NAME,
            "damage_kind": damage_name,
            "fake_answers_make": fake_count_make,
            "record_lines_make": rec_count_make,
            "record_lines_after_redo": rec_count_after_redo,
            "stderr_equal": stderr_equal,
            "stderr_mask": STDERR_MASK_DESC,
            "bytes_equal": bytes_equal,
            "errors": errors,
        },
    )


# ---------------------------------------------------------------------------
# Section 6: gate
# ---------------------------------------------------------------------------


def _extract_pinned_versions(ve_dir: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Read pinned versions of `ty` and `ruff` from pyproject.toml and uv.lock."""
    pyproj_vers: dict[str, str] = {}
    pyproj = ve_dir / "pyproject.toml"
    if pyproj.is_file():
        txt = pyproj.read_text(encoding="utf-8")
        for pkg in ("ty", "ruff"):
            m = re.search(rf'["\']{pkg}==([0-9A-Za-z._+-]+)["\']', txt)
            if m:
                pyproj_vers[pkg] = m.group(1)

    lock_vers: dict[str, str] = {}
    lock = ve_dir / "uv.lock"
    if lock.is_file():
        txt = lock.read_text(encoding="utf-8")
        for pkg in ("ty", "ruff"):
            m = re.search(rf'\[\[package\]\]\s*\nname = "{pkg}"\s*\nversion = "([^"]+)"', txt)
            if m:
                lock_vers[pkg] = m.group(1)
    return pyproj_vers, lock_vers


def _check_tool_versions(tool: Path) -> tuple[bool, list[str]]:
    ve = tool / "visually-explain"
    pyproj_v, lock_v = _extract_pinned_versions(ve)
    errs: list[str] = []
    env = dict(os.environ)
    env["UV_OFFLINE"] = "1"
    for pkg in ("ty", "ruff"):
        pv = pyproj_v.get(pkg)
        lv = lock_v.get(pkg)
        if not pv:
            errs.append(f"{pkg} not pinned with == in pyproject.toml")
        if not lv:
            errs.append(f"{pkg} not found in uv.lock")
        if pv and lv and pv != lv:
            errs.append(f"{pkg} version mismatch: pyproject.toml={pv} vs uv.lock={lv}")
        if lv:
            p = _run_proc(
                ["uv", "run", "--frozen", "--project", str(ve), pkg, "--version"],
                cwd=tool,
                env=env,
                timeout=30,
            )
            if p.returncode != 0:
                errs.append(f"{pkg} --version failed (rc={p.returncode})")
            else:
                out = (p.stdout + p.stderr).strip()
                m = re.search(r"\b(\d+\.\d+\.\d+(?:[a-zA-Z0-9._+-]*)?)\b", out)
                got = m.group(1) if m else out
                if got != lv:
                    errs.append(f"{pkg} --version ({got}) != uv.lock ({lv})")
    return not errs, errs


def _copy_for_gate(tool: Path, dst: Path) -> None:
    """Plain copy of files needed by `script/test gate` (no git worktree, no .cache, no .venv)."""
    dst.mkdir(parents=True, exist_ok=True)
    for top in ("script", "uv.toml", ".python-version"):
        src = tool / top
        if src.is_dir():
            shutil.copytree(src, dst / top, symlinks=True)
        elif src.is_file():
            shutil.copy2(src, dst / top)

    def _ignore(dirpath: str, names: list[str]) -> set[str]:
        p = Path(dirpath)
        ignored = {n for n in names if n in (".cache", ".venv", "__pycache__") or n.endswith(".pyc")}
        if p == tool / "visually-explain" / "tests" and "fixtures" in names:
            ignored.add("fixtures")
        if p == tool / "visually-explain" / "incremental" and "fixtures" in names:
            ignored.add("fixtures")
        return ignored

    shutil.copytree(tool / "visually-explain", dst / "visually-explain", ignore=_ignore, symlinks=True)


def _run_gate(root: Path, venv_source: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["UV_OFFLINE"] = "1"
    own_venv = venv_source / "visually-explain" / ".venv"
    if own_venv.exists():
        env["UV_PROJECT_ENVIRONMENT"] = str(own_venv.resolve())
    tools_bin = venv_source / ".cache" / "tools" / "bin"
    if tools_bin.is_dir():
        env["PATH"] = f"{tools_bin}:{env.get('PATH', '')}"
    return _run_proc([str(root / "script" / "test"), "gate"], cwd=root, env=env, timeout=180)


def _output_mentions_region(output: str, rel_path: str, lo: int, hi: int) -> bool:
    """Return True if `output` mentions `rel_path` (with or without visually-explain/) and a line in [lo, hi]."""
    esc_short = re.escape(rel_path)
    esc_full = re.escape(f"visually-explain/{rel_path}")
    pat = re.compile(rf"(?:{esc_full}|{esc_short}):(\d+)\b")
    for m in pat.finditer(output):
        ln = int(m.group(1))
        if lo <= ln <= hi:
            return True
    return False


def _find_gated_and_ungated_modules(film_dir: Path) -> tuple[list[str], list[str]]:
    """Return (gated_rel_paths, ungated_rel_paths) under film/ based on importing film/direction.py."""
    gated: list[str] = []
    ungated: list[str] = []
    ve_root = film_dir.parent
    for py_file in sorted(film_dir.rglob("*.py")):
        rel = py_file.relative_to(ve_root).as_posix()
        if py_file.name == "__init__.py":
            continue
        if rel == "film/direction.py":
            gated.append(rel)
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        imports_dir = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                if any(a.name == "film.direction" or a.name.endswith(".direction") for a in node.names):
                    imports_dir = True
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod == "direction" or mod.endswith(".direction"):
                    imports_dir = True
                elif (mod in ("", "film") or node.level >= 1) and any(a.name == "direction" for a in node.names):
                    imports_dir = True
        if imports_dir:
            gated.append(rel)
        else:
            ungated.append(rel)
    return gated, ungated


def mutate_seventeenth_kind(direction_py: Path) -> tuple[bool, str]:
    """Append a 17th frozen dataclass to film/direction.py and add it to the Direction union."""
    src = direction_py.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(direction_py))
    lines = src.splitlines(keepends=True)

    union_stmt: ast.stmt | None = None
    for stmt in tree.body:
        if isinstance(stmt, ast.TypeAlias) and isinstance(stmt.name, ast.Name) and stmt.name.id == "Direction":
            union_stmt = stmt
        elif isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "Direction" for t in stmt.targets):
            union_stmt = stmt
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id == "Direction":
            union_stmt = stmt
    if union_stmt is None or union_stmt.end_lineno is None:
        return False, "could not locate Direction union in film/direction.py"

    extra_cls = (
        "\n\n@dataclass(frozen=True)\n"
        "class _VerifierSeventeenthKind:\n"
        "    note: str = ''\n\n"
    )
    start = union_stmt.lineno - 1
    end = union_stmt.end_lineno
    stmt_text = "".join(lines[start:end])

    # Add | _VerifierSeventeenthKind to the union RHS
    eq_idx = stmt_text.find("=")
    if eq_idx < 0:
        return False, "Direction union statement has no '='"
    lhs = stmt_text[: eq_idx + 1]
    rhs = stmt_text[eq_idx + 1:].strip()
    if rhs.startswith("(") and rhs.endswith(")"):
        new_stmt = f"{lhs} (\n    {rhs[1:-1].strip()}\n    | _VerifierSeventeenthKind\n)\n"
    else:
        new_stmt = f"{lhs} ({rhs}) | _VerifierSeventeenthKind\n"

    # Ensure dataclass import is present without breaking `from __future__ import ...`
    has_dc = "dataclass" in src
    new_lines = lines[:start] + [extra_cls, new_stmt] + lines[end:]
    if not has_dc:
        ins_at = 0
        for idx_l, raw_l in enumerate(new_lines):
            if raw_l.startswith("from __future__ "):
                ins_at = idx_l + 1
        new_lines.insert(ins_at, "from dataclasses import dataclass\n")
    direction_py.write_text("".join(new_lines), encoding="utf-8")
    return True, "ok"


def mutate_delete_match_arm(py_file: Path, site: MatchSite, rng: random.Random) -> tuple[bool, int, int, str]:
    """Delete one seeded non-last arm from `site` in `py_file`. Return (ok, lo, hi, msg)."""
    src = py_file.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(py_file))
    lines = src.splitlines(keepends=True)

    target_match: ast.Match | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Match) and node.lineno == site.start_line:
            target_match = node
            break
    if target_match is None or len(target_match.cases) < 2:
        return False, site.start_line, site.end_line, "match has fewer than 2 arms"

    arm_idx = rng.randrange(len(target_match.cases) - 1)
    arm = target_match.cases[arm_idx]
    next_arm = target_match.cases[arm_idx + 1]
    del_start = arm.pattern.lineno - 1
    # Back up to the `case ` line if pattern starts on same or next line
    while del_start > target_match.lineno - 1 and not lines[del_start].lstrip().startswith("case "):
        del_start -= 1
    del_end = next_arm.pattern.lineno - 1
    while del_end > del_start and not lines[del_end].lstrip().startswith("case "):
        del_end -= 1
    if del_end <= del_start:
        return False, site.start_line, site.end_line, "could not compute arm line range"

    new_lines = lines[:del_start] + lines[del_end:]
    removed = del_end - del_start
    py_file.write_text("".join(new_lines), encoding="utf-8")
    return True, site.start_line, max(site.start_line, site.end_line - removed), f"deleted arm {arm_idx}"


def mutate_bare_case(py_file: Path, site: MatchSite) -> tuple[bool, int, int, str]:
    """Replace the last arm of `site` with a bare `case _: pass`."""
    src = py_file.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(py_file))
    lines = src.splitlines(keepends=True)

    target_match: ast.Match | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Match) and node.lineno == site.start_line:
            target_match = node
            break
    if target_match is None or not target_match.cases:
        return False, site.start_line, site.end_line, "match not found"

    last_arm = target_match.cases[-1]
    arm_start = last_arm.pattern.lineno - 1
    while arm_start > target_match.lineno - 1 and not lines[arm_start].lstrip().startswith("case "):
        arm_start -= 1
    arm_end = target_match.end_lineno or len(lines)
    indent = lines[arm_start][: len(lines[arm_start]) - len(lines[arm_start].lstrip())]
    replacement = f"{indent}case _:\n{indent}    pass\n"
    new_lines = lines[:arm_start] + [replacement] + lines[arm_end:]
    py_file.write_text("".join(new_lines), encoding="utf-8")
    return True, arm_start + 1, arm_start + 2, "replaced last arm with bare case _:"


def _append_snippet(py_file: Path, snippet: str) -> tuple[int, int]:
    src = py_file.read_text(encoding="utf-8")
    if src and not src.endswith("\n"):
        src += "\n"
    start_line = len(src.splitlines()) + 1
    full = src + "\n" + snippet
    py_file.write_text(full, encoding="utf-8")
    end_line = len(full.splitlines())
    return start_line, end_line


def run_section_gate(tool: Path, seed: int, tool_consumer_scan: ConsumerScan) -> SectionOutcome:
    t0 = time.monotonic()
    rng = random.Random(seed)
    errors: list[str] = []
    mut_reports: list[dict[str, JsonValue]] = []

    # 1. Baseline gate run on tool
    g0 = time.monotonic()
    p_clean = _run_gate(tool, tool)
    gate_wall = round(time.monotonic() - g0, 2)
    print(f"  [gate] clean `script/test gate`: {'PASS' if p_clean.returncode == 0 else 'FAIL'} ({gate_wall}s)", flush=True)
    if p_clean.returncode != 0:
        tail = " | ".join(ln.strip() for ln in (p_clean.stdout + "\n" + p_clean.stderr).splitlines() if ln.strip())[-240:]
        errors.append(f"clean script/test gate failed (rc={p_clean.returncode}): {tail}")
        print(f"    {tail}", flush=True)

    # 2. Version pin check
    vers_ok, vers_errs = _check_tool_versions(tool)
    if not vers_ok:
        errors.extend(vers_errs)
        for ve in vers_errs:
            print(f"    PIN ERR: {ve}", flush=True)

    # If clean gate already fails (e.g. running on base), skip mutations cleanly
    if p_clean.returncode != 0:
        wall = round(time.monotonic() - t0, 2)
        return SectionOutcome(
            number=6,
            name="gate",
            passed=False,
            summary=f"clean gate FAIL ({gate_wall}s), pin_errs={len(vers_errs)}",
            wall_seconds=wall,
            details={
                "clean_gate_passed": False,
                "clean_gate_seconds": gate_wall,
                "version_errors": vers_errs,
                "mutations": [],
                "errors": errors,
            },
        )

    film_dir = tool / "visually-explain" / "film"
    match_sites = list(tool_consumer_scan.match_sites)
    gated_mods, ungated_mods = _find_gated_and_ungated_modules(film_dir)
    non_reader_gated = [m for m in gated_mods if m not in ("film/story.py", "film/direction.py")]

    # Helper to run one mutation on a fresh copy
    def run_mut(name: str, mutate_fn: object) -> None:
        raise NotImplementedError  # unused placeholder

    del run_mut

    # 3a. Seventeenth kind
    with tempfile.TemporaryDirectory(prefix="ve-lang-gate-17-") as td_s:
        copy_root = Path(td_s) / "repo"
        _copy_for_gate(tool, copy_root)
        ok_m, msg_m = mutate_seventeenth_kind(copy_root / "visually-explain" / "film" / "direction.py")
        if not ok_m:
            errors.append(f"17th_kind setup failed: {msg_m}")
        else:
            pm = _run_gate(copy_root, tool)
            out = pm.stdout + "\n" + pm.stderr
            named_count = 0
            missed: list[str] = []
            for ms in match_sites:
                # Line numbers in other files don't change when editing film/direction.py
                if _output_mentions_region(out, ms.path, ms.start_line, ms.end_line):
                    named_count += 1
                else:
                    missed.append(ms.label())
            ok = pm.returncode != 0 and bool(match_sites) and named_count == len(match_sites)
            mut_reports.append({
                "mutation": "seventeenth_kind",
                "passed": ok,
                "named_match_sites": named_count,
                "total_match_sites": len(match_sites),
                "missed": missed[:10],
            })
            print(
                f"  [gate] mutation seventeenth_kind: {'PASS' if ok else 'FAIL'} "
                f"(rc={pm.returncode}, named={named_count}/{len(match_sites)})",
                flush=True,
            )
            if not ok:
                errors.append(f"seventeenth_kind: rc={pm.returncode}, named={named_count}/{len(match_sites)}")

    # 3b. Delete one match arm at 5 seeded match sites (or all if fewer)
    chosen_sites = rng.sample(match_sites, min(5, len(match_sites))) if match_sites else []
    if not chosen_sites:
        errors.append("no match sites found for arm-deletion mutation")
    for idx, ms in enumerate(chosen_sites):
        with tempfile.TemporaryDirectory(prefix="ve-lang-gate-arm-") as td_s:
            copy_root = Path(td_s) / "repo"
            _copy_for_gate(tool, copy_root)
            target_py = copy_root / "visually-explain" / ms.path
            ok_m, lo, hi, msg_m = mutate_delete_match_arm(target_py, ms, rng)
            if not ok_m:
                errors.append(f"delete_arm[{idx}] ({ms.label()}): {msg_m}")
                continue
            pm = _run_gate(copy_root, tool)
            out = pm.stdout + "\n" + pm.stderr
            hit = _output_mentions_region(out, ms.path, lo, hi)
            ok = pm.returncode != 0 and hit
            mut_reports.append({"mutation": f"delete_arm:{ms.label()}", "passed": ok, "detail": msg_m})
            print(
                f"  [gate] mutation delete_arm {ms.label()}: {'PASS' if ok else 'FAIL'} (rc={pm.returncode}, hit={hit})",
                flush=True,
            )
            if not ok:
                errors.append(f"delete_arm {ms.label()}: rc={pm.returncode}, hit={hit}")

    # 3c. Seeded gated module mutations
    if gated_mods:
        gated_pick = rng.choice(gated_mods)
        single_muts: list[tuple[str, str, str]] = [
            (
                "unannotated_func",
                gated_pick,
                "def _verifier_unannotated(x, y):\n    return x\n",
            ),
            (
                "param_any",
                gated_pick,
                "from typing import Any as _VAny\n\ndef _verifier_any_param(x: _VAny) -> int:\n    return 1\n",
            ),
            (
                "type_ignore",
                gated_pick,
                'def _verifier_type_ignore() -> int:\n    x: int = "not_an_int"  # type: ignore\n    return x\n',
            ),
            (
                "ty_ignore",
                gated_pick,
                'def _verifier_ty_ignore() -> int:\n    x: int = "not_an_int"  # ty: ignore\n    return x\n',
            ),
        ]
        for mname, rel_mod, snippet in single_muts:
            with tempfile.TemporaryDirectory(prefix="ve-lang-gate-m-") as td_s:
                copy_root = Path(td_s) / "repo"
                _copy_for_gate(tool, copy_root)
                target_py = copy_root / "visually-explain" / rel_mod
                lo, hi = _append_snippet(target_py, snippet)
                pm = _run_gate(copy_root, tool)
                out = pm.stdout + "\n" + pm.stderr
                hit = _output_mentions_region(out, rel_mod, lo, hi)
                ok = pm.returncode != 0 and hit
                mut_reports.append({"mutation": mname, "file": rel_mod, "passed": ok})
                print(
                    f"  [gate] mutation {mname} ({rel_mod}:{lo}-{hi}): {'PASS' if ok else 'FAIL'} "
                    f"(rc={pm.returncode}, hit={hit})",
                    flush=True,
                )
                if not ok:
                    errors.append(f"mutation {mname} ({rel_mod}): rc={pm.returncode}, hit={hit}")
    else:
        errors.append("no gated modules found")

    # Bare case _: at a seeded match site
    if match_sites:
        bare_ms = rng.choice(match_sites)
        with tempfile.TemporaryDirectory(prefix="ve-lang-gate-bare-") as td_s:
            copy_root = Path(td_s) / "repo"
            _copy_for_gate(tool, copy_root)
            target_py = copy_root / "visually-explain" / bare_ms.path
            ok_m, lo, hi, msg_m = mutate_bare_case(target_py, bare_ms)
            if not ok_m:
                errors.append(f"bare_case setup failed: {msg_m}")
            else:
                pm = _run_gate(copy_root, tool)
                out = pm.stdout + "\n" + pm.stderr
                hit = _output_mentions_region(out, bare_ms.path, lo, hi)
                ok = pm.returncode != 0 and hit
                mut_reports.append({"mutation": f"bare_case:{bare_ms.label()}", "passed": ok})
                print(
                    f"  [gate] mutation bare_case {bare_ms.label()}: {'PASS' if ok else 'FAIL'} "
                    f"(rc={pm.returncode}, hit={hit})",
                    flush=True,
                )
                if not ok:
                    errors.append(f"bare_case {bare_ms.label()}: rc={pm.returncode}, hit={hit}")

    # isinstance(x, <Direction class>) outside reader
    if non_reader_gated and tool_consumer_scan.direction_union_classes:
        inst_mod = rng.choice(non_reader_gated)
        cls_name = rng.choice(sorted(tool_consumer_scan.direction_union_classes))
        rel_import = "from ..direction import" if inst_mod.count("/") >= 2 else "from .direction import"
        snippet = (
            f"{rel_import} {cls_name} as _VDirCls\n\n"
            "def _verifier_isinstance_probe(x: object) -> bool:\n"
            "    return isinstance(x, _VDirCls)\n"
        )
        with tempfile.TemporaryDirectory(prefix="ve-lang-gate-inst-") as td_s:
            copy_root = Path(td_s) / "repo"
            _copy_for_gate(tool, copy_root)
            target_py = copy_root / "visually-explain" / inst_mod
            lo, hi = _append_snippet(target_py, snippet)
            pm = _run_gate(copy_root, tool)
            out = pm.stdout + "\n" + pm.stderr
            hit = _output_mentions_region(out, inst_mod, lo, hi)
            ok = pm.returncode != 0 and hit
            mut_reports.append({"mutation": "isinstance_outside_reader", "file": inst_mod, "passed": ok})
            print(
                f"  [gate] mutation isinstance ({inst_mod}:{lo}-{hi}): {'PASS' if ok else 'FAIL'} "
                f"(rc={pm.returncode}, hit={hit})",
                flush=True,
            )
            if not ok:
                errors.append(f"isinstance mutation ({inst_mod}): rc={pm.returncode}, hit={hit}")
    else:
        errors.append("no non-reader gated module or Direction classes for isinstance mutation")

    # x.verb == "pose" outside reader (caught by gate and/or section 3 scan; print which caught it)
    if non_reader_gated:
        verb_mod = rng.choice(non_reader_gated)
        snippet = (
            "class _VerifierVerbHolder:\n"
            "    verb: str = ''\n\n"
            "def _verifier_verb_test(x: _VerifierVerbHolder) -> bool:\n"
            '    return x.verb == "pose"\n'
        )
        with tempfile.TemporaryDirectory(prefix="ve-lang-gate-verb-") as td_s:
            copy_root = Path(td_s) / "repo"
            _copy_for_gate(tool, copy_root)
            target_py = copy_root / "visually-explain" / verb_mod
            lo, hi = _append_snippet(target_py, snippet)
            pm = _run_gate(copy_root, tool)
            gate_caught = pm.returncode != 0 and _output_mentions_region(pm.stdout + "\n" + pm.stderr, verb_mod, lo, hi)
            cscan = scan_consumers(copy_root / "visually-explain" / "film", load_allowlist(ALLOWLIST_PATH))
            cons_caught = any(
                h.path == verb_mod and lo <= h.line <= hi
                for h in (*cscan.outside_hits["a"], *cscan.outside_hits["c"])
            )
            caught_by = "both" if (gate_caught and cons_caught) else "gate" if gate_caught else "consumers" if cons_caught else "neither"
            ok = cons_caught  # Brief: must be caught by section 3's scan on the copy (gate may not know of it)
            mut_reports.append({"mutation": "verb_string_test", "file": verb_mod, "caught_by": caught_by, "passed": ok})
            print(
                f"  [gate] mutation verb_string_test ({verb_mod}:{lo}-{hi}): {'PASS' if ok else 'FAIL'} "
                f"(caught_by={caught_by})",
                flush=True,
            )
            if not ok:
                errors.append(f"verb_string_test ({verb_mod}) not caught by consumers scan")

    # 3d. Ratchet: add one unannotated function to a non-gated film/ file
    if ungated_mods:
        ratchet_mod = rng.choice(ungated_mods)
        snippet = "def _verifier_ratchet_probe(a, b):\n    return a\n"
        with tempfile.TemporaryDirectory(prefix="ve-lang-gate-ratchet-") as td_s:
            copy_root = Path(td_s) / "repo"
            _copy_for_gate(tool, copy_root)
            target_py = copy_root / "visually-explain" / ratchet_mod
            lo, hi = _append_snippet(target_py, snippet)
            pm = _run_gate(copy_root, tool)
            out = pm.stdout + "\n" + pm.stderr
            mentions_count = bool(
                re.search(r"(ratchet|baseline|exceed|went up|increased|more than|count|>\s*\d+|\d+\s*>\s*\d+)", out, re.I)
                or _output_mentions_region(out, ratchet_mod, lo, hi)
            )
            ok = pm.returncode != 0 and mentions_count
            mut_reports.append({"mutation": "ratchet", "file": ratchet_mod, "passed": ok})
            print(
                f"  [gate] mutation ratchet ({ratchet_mod}:{lo}-{hi}): {'PASS' if ok else 'FAIL'} "
                f"(rc={pm.returncode}, mentions_count={mentions_count})",
                flush=True,
            )
            if not ok:
                errors.append(f"ratchet ({ratchet_mod}): rc={pm.returncode}, mentions_count={mentions_count}")
    else:
        print("  [gate] mutation ratchet: SKIP (all film/ modules are gated in full)", flush=True)

    passed = len(errors) == 0
    wall = round(time.monotonic() - t0, 2)
    mut_pass = sum(1 for m in mut_reports if bool(m.get("passed")))
    summary = f"clean={gate_wall}s, mutations={mut_pass}/{len(mut_reports)}, pins={'ok' if vers_ok else 'FAIL'}"
    return SectionOutcome(
        number=6,
        name="gate",
        passed=passed,
        summary=summary,
        wall_seconds=wall,
        details={
            "clean_gate_passed": True,
            "clean_gate_seconds": gate_wall,
            "version_errors": vers_errs,
            "mutations": mut_reports,
            "errors": errors,
        },
    )


# ---------------------------------------------------------------------------
# Section 7: frozen
# ---------------------------------------------------------------------------


def _tree_hashes(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not root.is_dir():
        return out
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if "__pycache__" in rel.parts or p.suffix == ".pyc":
            continue
        out[rel.as_posix()] = _sha256(p)
    return out


def run_section_frozen(tool: Path, base: Path, freeze_commit: str | None) -> SectionOutcome:
    t0 = time.monotonic()
    errors: list[str] = []

    p_rev = _run_proc(["git", "-C", str(base), "rev-parse", "HEAD"], cwd=base, timeout=30)
    if p_rev.returncode != 0:
        errors.append(f"could not resolve base HEAD: {p_rev.stderr.strip()}")
        base_commit = ""
    else:
        base_commit = p_rev.stdout.strip()

    film_added: set[str] = set()
    film_bad_ops: list[str] = []
    if base_commit:
        p_diff = _run_proc(
            ["git", "-C", str(tool), "diff", "--name-status", base_commit],
            cwd=tool,
            timeout=30,
        )
        if p_diff.returncode != 0:
            errors.append(f"git diff against {base_commit} failed: {p_diff.stderr.strip()}")
        else:
            for ln in p_diff.stdout.splitlines():
                if not ln.strip():
                    continue
                parts = ln.split("\t")
                status = parts[0]
                paths = parts[1:]
                for p in paths:
                    if p.startswith("visually-explain/film/"):
                        if status == "A":
                            film_added.add(p)
                        elif status.startswith(("R", "C")) or status == "D":
                            film_bad_ops.append(f"{status} {' -> '.join(paths)}")

        # Also check untracked files under visually-explain/film/
        p_st = _run_proc(
            ["git", "-C", str(tool), "status", "--porcelain", "--", "visually-explain/film"],
            cwd=tool,
            timeout=30,
        )
        if p_st.returncode == 0:
            for ln in p_st.stdout.splitlines():
                if ln.startswith("?? "):
                    rel_p = ln[3:].strip()
                    if "__pycache__" not in rel_p and not rel_p.endswith(".pyc"):
                        film_added.add(rel_p)

    if film_bad_ops:
        errors.append("forbidden rename/move/delete under film/: " + "; ".join(film_bad_ops))
    if len(film_added) > 2:
        errors.append(f"too many added files under film/ ({len(film_added)} > 2): {sorted(film_added)}")

    # Byte-identical directories compared directly on disk
    frozen_dirs = (
        "visually-explain/film/prompts",
        "visually-explain/incremental",
        "visually-explain/verifier",
        "visually-explain/tests/fixtures",
    )
    dir_diffs: dict[str, list[str]] = {}
    for rel_dir in frozen_dirs:
        ht = _tree_hashes(tool / rel_dir)
        hb = _tree_hashes(base / rel_dir)
        dd: list[str] = []
        for k in sorted(set(ht) | set(hb)):
            if k not in ht:
                dd.append(f"deleted: {k}")
            elif k not in hb:
                dd.append(f"added: {k}")
            elif ht[k] != hb[k]:
                dd.append(f"changed: {k}")
        if dd:
            dir_diffs[rel_dir] = dd
            errors.append(f"{rel_dir} differs from base ({len(dd)} file(s)): {dd[0]}")

    # Optional --freeze <commit> check on visually-explain/language/
    freeze_violations: list[str] = []
    if freeze_commit:
        p_fr = _run_proc(
            ["git", "-C", str(tool), "diff", "--name-status", freeze_commit, "--", "visually-explain/language"],
            cwd=tool,
            timeout=30,
        )
        if p_fr.returncode != 0:
            errors.append(f"git diff against --freeze {freeze_commit} failed: {p_fr.stderr.strip()}")
        else:
            for ln in p_fr.stdout.splitlines():
                if not ln.strip():
                    continue
                parts = ln.split("\t")
                status = parts[0]
                if status != "A":
                    freeze_violations.append(ln)
        if freeze_violations:
            errors.append("frozen visually-explain/language/ modified: " + "; ".join(freeze_violations[:5]))

    print(
        f"  [frozen] base={base_commit[:7]} film_added={len(film_added)}/2 "
        f"bad_film_ops={len(film_bad_ops)} dir_diffs={len(dir_diffs)} "
        f"freeze_violations={len(freeze_violations)}",
        flush=True,
    )
    for err in errors:
        print(f"    ERR: {err}", flush=True)

    passed = len(errors) == 0
    wall = round(time.monotonic() - t0, 2)
    summary = (
        f"film_added={len(film_added)}/2, dir_diffs={len(dir_diffs)}, "
        f"freeze={'checked' if freeze_commit else 'n/a'}, errors={len(errors)}"
    )
    return SectionOutcome(
        number=7,
        name="frozen",
        passed=passed,
        summary=summary,
        wall_seconds=wall,
        details={
            "base_commit": base_commit,
            "film_added": sorted(film_added),
            "film_bad_ops": film_bad_ops,
            "dir_diffs": {k: list(v) for k, v in dir_diffs.items()},
            "freeze_commit": freeze_commit,
            "freeze_violations": freeze_violations,
            "errors": errors,
        },
    )


# ---------------------------------------------------------------------------
# Main entrypoint
# ---------------------------------------------------------------------------


def _parse_only(raw: str | None) -> list[str]:
    if not raw:
        return list(ALL_SECTIONS)
    chosen: list[str] = []
    for part in raw.split(","):
        name = part.strip()
        if not name:
            continue
        if name not in ALL_SECTIONS:
            raise ValueError(f"unknown section {name!r}; choose from {', '.join(ALL_SECTIONS)}")
        if name not in chosen:
            chosen.append(name)
    return chosen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Frozen verifier for the visually-explain film-language refactoring."
    )
    parser.add_argument("--tool", type=Path, required=True, help="Tool checkout root to judge")
    parser.add_argument("--base", type=Path, required=True, help="Base oracle checkout root")
    parser.add_argument("--seed", type=int, default=1, help="PRNG seed (default: 1)")
    parser.add_argument(
        "--only",
        type=str,
        default=None,
        help="Comma-separated sections: bytes,refusal_text,consumers,refusals,record,gate,frozen",
    )
    parser.add_argument(
        "--freeze",
        type=str,
        default=None,
        help="Optional freeze commit for checking visually-explain/language/ immutability",
    )
    parser.add_argument(
        "--eleven-cache",
        type=Path,
        default=DEFAULT_ELEVEN_CACHE,
        help="Path to kept ElevenLabs cache directory (if any fixture uses it)",
    )
    parser.add_argument("--json", type=Path, dest="json_out", default=None, help="Write JSON report")
    args = parser.parse_args(argv)

    tool = args.tool.resolve()
    base = args.base.resolve()
    selected = _parse_only(args.only)

    start_load = _read_loadavg()
    t_total0 = time.monotonic()
    print(f"language/check.py start: seed={args.seed} sections={','.join(selected)} loadavg=({start_load})", flush=True)

    outcomes: list[SectionOutcome] = []
    tool_corpus_results: list[dict[str, JsonValue]] | None = None
    tool_consumer_scan: ConsumerScan | None = None
    base_refusal_sites_n: int | None = None

    if "bytes" in selected:
        outcomes.append(run_section_bytes(tool, base, args.eleven_cache))

    if "refusal_text" in selected:
        base_rscan = scan_refusals(base / "visually-explain" / "film")
        base_refusal_sites_n = len(base_rscan.sites)
        out_rt, tool_corpus_results = run_section_refusal_text(tool, base, args.seed, base_refusal_sites_n)
        outcomes.append(out_rt)

    if "consumers" in selected:
        out_c, tool_consumer_scan, _ = run_section_consumers(tool, base)
        outcomes.append(out_c)

    if "refusals" in selected:
        outcomes.append(run_section_refusals(tool, base, args.seed, tool_corpus_results))

    if "record" in selected:
        outcomes.append(run_section_record(tool, base, args.seed))

    if "gate" in selected:
        if tool_consumer_scan is None:
            tool_consumer_scan = scan_consumers(tool / "visually-explain" / "film", load_allowlist(ALLOWLIST_PATH))
        outcomes.append(run_section_gate(tool, args.seed, tool_consumer_scan))

    if "frozen" in selected:
        outcomes.append(run_section_frozen(tool, base, args.freeze))

    end_load = _read_loadavg()
    total_wall = round(time.monotonic() - t_total0, 2)

    print("", flush=True)
    for o in outcomes:
        verdict = "PASS" if o.passed else "FAIL"
        print(f"{o.number}. {o.name:<13s} {verdict:<5s} ({o.wall_seconds:>6.2f}s)  {o.summary}", flush=True)

    n_pass = sum(1 for o in outcomes if o.passed)
    all_pass = bool(outcomes) and n_pass == len(outcomes)
    print(
        f"OVERALL: {'PASS' if all_pass else 'FAIL'} ({n_pass}/{len(outcomes)} passed, "
        f"{total_wall:.2f}s, loadavg start=[{start_load}] end=[{end_load}])",
        flush=True,
    )

    if args.json_out is not None:
        payload: dict[str, JsonValue] = {
            "tool": str(tool),
            "base": str(base),
            "seed": args.seed,
            "freeze": args.freeze,
            "loadavg_start": start_load,
            "loadavg_end": end_load,
            "total_wall_seconds": total_wall,
            "passed": all_pass,
            "sections": [dataclasses.asdict(o) for o in outcomes],
        }
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
