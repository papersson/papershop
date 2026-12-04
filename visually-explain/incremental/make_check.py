#!/usr/bin/env python3
"""Offline `make` -> `render` consistency and first-cut latency checker.

Runs inside any target checkout by spawning its Python environment with ONLY
`writers.{warm,plan,chapter,ask}` faked (the way `tests/test_make.py` does) while
running real Kokoro voice, stage, frames, sound, and delivery.

Checks:
  (a) The film `make` delivers equals an isolated clean `render` of the text it saved
      (per-frame SVG hashes, sound samples, decoded video/audio, film.json, sfx.wav, mp4 bytes).
  (b) A `render` immediately after `make` rebuilds nothing (steps, wrappers, outputs, cache).
  (c) The same on `fixtures/five-chapter-screen` with a 40-character value in chapter 4
      growing the shared `W map` window (reports/02-consistency.md, Run B2).
  (d) Records wall time from start to chapter 1's file (`ch1_file_seconds`) and to the
      finished film (`film_seconds`) with fake writer/drawer delays read from a real
      `times.jsonl`; with `--against <checkout>`, fails if either time is more than
      5% AND 0.5 s slower than the other checkout's.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check  # noqa: E402

SCREEN_FIXTURE = check.FIXTURES / "five-chapter-screen"
DEFAULT_DELAYS = SCREEN_FIXTURE / "make_times.jsonl"

GROWN_OLD = "> map.figures (pictures/figure.py) @adds"
GROWN_NEW = "> map.figures (VISUALLY-EXPLAIN/FILM/PICTURES/FIGURE.PY) @adds"


@dataclass
class MakeCaseResult:
    name: str
    make_equals_clean: bool
    make_vs_clean_diff: str
    render_after_make_minimal: bool
    render_after_make_reason: str
    ch1_file_seconds: float
    film_seconds: float
    loadavg: tuple[float, float, float]
    notes: list[str] = field(default_factory=list)


@dataclass
class MakeCheckReport:
    tool: str
    against: str | None
    passed: bool
    summary: str
    cases: list[MakeCaseResult]
    against_cases: list[MakeCaseResult] = field(default_factory=list)
    regression_ok: bool = True
    regression_detail: str = "n/a"


def load_delays_from_times_jsonl(path: Path) -> dict[str, tuple[float, float]]:
    """Read (start, end) timings for plan, chN write, and draw <id> from a real times.jsonl."""
    delays: dict[str, tuple[float, float]] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        rec = json.loads(line)
        step = rec.get("step", "")
        if step == "plan" or step.endswith(" write") or step.startswith("draw "):
            delays[step] = (float(rec["start"]), float(rec["end"]))
    return delays


def check_timing_regression(
    tool_ch1: float,
    tool_film: float,
    against_ch1: float,
    against_film: float,
    rel_limit: float = 0.05,
    abs_limit: float = 0.5,
) -> tuple[bool, str]:
    """Fail if either ch1_file or film time is >5% AND >0.5s slower than --against."""
    failures: list[str] = []
    for label, t_new, t_old in (
        ("ch1_file", tool_ch1, against_ch1),
        ("film", tool_film, against_film),
    ):
        delta = t_new - t_old
        rel = (delta / t_old) if t_old > 0 else 0.0
        if delta > abs_limit and rel > rel_limit:
            failures.append(
                f"{label} slower by +{delta:.2f}s (+{rel * 100:.1f}%): {t_new:.2f}s vs {t_old:.2f}s"
            )
    if failures:
        return False, "; ".join(failures)
    return True, (
        f"ch1={tool_ch1:.2f}s vs {against_ch1:.2f}s, "
        f"film={tool_film:.2f}s vs {against_film:.2f}s"
    )


def _copy_saved_texts_only(src: Path, dst: Path) -> None:
    """Copy only the text files saved by `make` (no .cache, no mp4, no times.jsonl)."""
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for name in ("plan.txt", "request.txt", "audience.txt", "source.txt", "voice.txt"):
        p = src / name
        if p.is_file():
            shutil.copy2(p, dst / name)
    for p in sorted(src.glob("ch*.txt")):
        shutil.copy2(p, dst / p.name)
    if (src / "cast").is_dir():
        shutil.copytree(src / "cast", dst / "cast")


_MAKE_WORKER_SCRIPT = r"""
import asyncio
import json
import sys
import time
from pathlib import Path

from film import make, story, writers

cfg = json.loads(Path(sys.argv[1]).read_text())
src = Path(cfg["src"])
out_dir = Path(cfg["out"])
delays = cfg["delays"]
scale = float(cfg["delay_scale"])

plan_text = (src / "plan.txt").read_text()
n_chapters = sum(line.startswith("H ") for line in plan_text.splitlines())
request = (src / "request.txt").read_text().strip()
source = (src / "source.txt").read_text() if (src / "source.txt").exists() else None
audience = (src / "audience.txt").read_text().strip() if (src / "audience.txt").exists() else None

def _sleep(sec: float) -> None:
    if sec > 0:
        time.sleep(sec)

def fake_warm(*args, **kwargs):
    return None

def fake_plan(req, minutes, src_text=None, log=print, on_line=None, audience=None, warn=""):
    t_plan0 = time.monotonic()
    plan_s, plan_e = delays.get("plan", (0.0, 0.0))
    plan_dur = max(0.0, (plan_e - plan_s) * scale)
    lines = plan_text.splitlines()
    for line in lines:
        if scale > 0 and line.startswith("C "):
            cid = line[2:].split("|", 1)[0].strip()
            draw_s = delays.get(f"draw {cid}", (plan_e, plan_e))[0]
            target = max(0.0, (draw_s - plan_s) * scale)
            _sleep(target - (time.monotonic() - t_plan0))
        if on_line:
            on_line(line)
    if scale > 0:
        _sleep(plan_dur - (time.monotonic() - t_plan0))
    return story.parse_plan(plan_text, minutes), plan_text

def fake_chapter(plan, n, log=print, on_line=None, request="", audience=None, pace=1.0, warn=""):
    text = (src / f"ch{n}.txt").read_text()
    ch_s, ch_e = delays.get(f"ch{n} write", (0.0, 0.0))
    ch_dur = max(0.0, (ch_e - ch_s) * scale)
    lines = text.splitlines()
    per_line = (ch_dur / max(1, len(lines))) if scale > 0 else 0.0
    for line in lines:
        _sleep(per_line)
        if on_line:
            on_line(line)
    return story.parse_chapter(text, plan, n, request, on_disk=True), text

def fake_ask(prompt, model="sonnet", on_line=None):
    who = prompt.rsplit("Brief: ", 1)[1].split(":")[0]
    d_s, d_e = delays.get(f"draw {who}", (0.0, 0.0))
    _sleep(max(0.0, (d_e - d_s) * scale))
    raw = (src / "cast" / f"{who}.txt").read_text()
    lines = raw.splitlines(keepends=True)
    if lines and lines[0].startswith("# drawn for: "):
        raw = "".join(lines[1:])
    return raw

writers.warm = fake_warm
writers.plan = fake_plan
writers.chapter = fake_chapter
writers.ask = fake_ask

t0 = time.monotonic()
asyncio.run(make.make(request, n_chapters, out_dir, source=source, audience=audience))
elapsed = time.monotonic() - t0
print(f"MAKE_ELAPSED={elapsed:.6f}", flush=True)
"""


def _run_offline_make(
    runner: check.ToolRunner,
    src_fixture: Path,
    made_dir: Path,
    delays: dict[str, tuple[float, float]],
    delay_scale: float,
    work_root: Path,
) -> tuple[float, float]:
    """Run offline `make.make()` inside `runner.checkout`'s venv, returning (ch1_file_secs, film_secs)."""
    cfg_path = check._opaque_dir(work_root) / "cfg.json"
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps({
        "src": str(src_fixture.resolve()),
        "out": str(made_dir.resolve()),
        "delays": delays,
        "delay_scale": delay_scale,
    }))
    worker_py = cfg_path.parent / "worker.py"
    worker_py.write_text(_MAKE_WORKER_SCRIPT)

    uv_bin = shutil.which("uv") or "uv"
    ve_dir = runner.checkout / "visually-explain"
    cmd = [uv_bin, "run", "--quiet", "--frozen", "--project", str(ve_dir), "python", str(worker_py), str(cfg_path)]
    env = runner._env({"PYTHONPATH": str(ve_dir)}, use_wrappers=False)

    ch1_seen_at: list[float] = []
    t0 = time.monotonic()

    proc = subprocess.Popen(
        cmd,
        cwd=str(runner.checkout),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )

    stdout_lines: list[str] = []

    def _read_stdout() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            stdout_lines.append(line)
            if line.startswith("first ") and not ch1_seen_at:
                ch1_seen_at.append(time.monotonic() - t0)

    reader = threading.Thread(target=_read_stdout, daemon=True)
    reader.start()
    try:
        stderr_txt = proc.stderr.read() if proc.stderr is not None else ""
        proc.wait(timeout=600)
        reader.join(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=10)
        raise
    film_secs = time.monotonic() - t0
    if proc.returncode != 0:
        raise RuntimeError(
            f"offline make failed ({proc.returncode}) in {runner.checkout}:\n"
            f"stdout: {''.join(stdout_lines)[-800:]}\nstderr: {stderr_txt[-800:]}"
        )
    if ch1_seen_at:
        ch1_secs = ch1_seen_at[0]
    else:
        # Fallback to ch1 file end timestamp from times.jsonl
        ch1_secs = film_secs
        tp = made_dir / "times.jsonl"
        if tp.is_file():
            for ln in tp.read_text().splitlines():
                if ln.strip():
                    rec = json.loads(ln)
                    if rec.get("step") == "ch1 file":
                        ch1_secs = float(rec.get("end", film_secs))
                        break
    return round(ch1_secs, 3), round(film_secs, 3)


def _run_case_for_checkout(
    case_name: str,
    src_fixture: Path,
    inc_runner: check.ToolRunner,
    clean_runner: check.ToolRunner,
    delays: dict[str, tuple[float, float]],
    delay_scale: float,
    work_root: Path,
    require_inspect: bool = True,
) -> tuple[MakeCaseResult, Path]:
    meta = check._parse_plan_meta(src_fixture)
    chapters = meta["chapters"]

    made_dir = check._opaque_dir(work_root)
    ch1_secs, film_secs = _run_offline_make(inc_runner, src_fixture, made_dir, delays, delay_scale, work_root)
    la = check._loadavg()

    # Copy saved texts into a brand-new folder and run isolated clean render
    clean_dir = check._opaque_dir(work_root)
    _copy_saved_texts_only(made_dir, clean_dir)
    clean_runner.render(clean_dir)

    # Check (a): `make` output equals isolated clean `render` (frames, sound, decoded MP4, raw MP4 bytes)
    eq_clean, diff_clean, _insp_ok, _ = check._compare_outputs(
        inc_runner, made_dir, clean_runner, clean_dir, chapters,
        same_toolchain=True, require_inspect_a=require_inspect, require_inspect_b=require_inspect,
    )

    # Check (b): immediate `render` right after `make` rebuilds nothing
    after_dir = check._opaque_dir(work_root)
    shutil.copytree(made_dir, after_dir)
    before_mp4_snap = check._mp4_snapshot(after_dir, chapters)
    wlog = check._opaque_dir(work_root) / "w.log"
    ev = inc_runner.render_observed(after_dir, wrapper_log=wlog)
    after_mp4_snap = check._mp4_snapshot(after_dir, chapters)

    # Nothing should rebuild on render right after make
    empty_derived = check.DerivedPermission(
        spoken_sentences={},
        chapter_sentence_counts={n: len(check._parse_chapter_sentences(after_dir / f"ch{n}.txt")) for n in range(1, chapters + 1)},
        necessary_frames={},
        frame_runs={},
        chapter_total_frames={n: 0 for n in range(1, chapters + 1)},
        frame_diff_source={},
        sound_changed=[],
        file_changed=[],
        film_changed=False,
        permitted_costly=frozenset(),
        permitted_cheap=frozenset(),
        summary="none (render immediately after make)",
    )
    _, _, dups, unexp, _, _, ch_min, s_min, s_reason = check._evaluate_minimality(
        ev.records, empty_derived, before_mp4_snap, after_mp4_snap, chapters,
    )
    reasons: list[str] = []
    if not ch_min or not s_min:
        reasons.append(s_reason)
    if not ev.times_append_ok:
        reasons.append("times.jsonl not append-only")
    mut_errs = check._check_folder_mutations(ev.before_full_snap, ev.after_full_snap, empty_derived, chapters)
    reasons.extend(mut_errs)
    w_ch_errs, w_s_errs = check._check_wrapper_evidence(ev.wrapper, empty_derived, ev.records)
    reasons.extend(w_ch_errs)
    reasons.extend(w_s_errs)
    render_after_ok = (not reasons)

    res = MakeCaseResult(
        name=case_name,
        make_equals_clean=eq_clean,
        make_vs_clean_diff=diff_clean,
        render_after_make_minimal=render_after_ok,
        render_after_make_reason="ok" if render_after_ok else "; ".join(dict.fromkeys(reasons)),
        ch1_file_seconds=ch1_secs,
        film_seconds=film_secs,
        loadavg=la,
    )
    return res, made_dir


def run_make_check(
    tool: Path = check.DEFAULT_TOOL,
    against: Path | None = None,
    delays_path: Path = DEFAULT_DELAYS,
    delay_scale: float = 1.0,
) -> MakeCheckReport:
    delays = load_delays_from_times_jsonl(delays_path)
    cases_a: list[MakeCaseResult] = []
    cases_b: list[MakeCaseResult] = []
    regression_ok = True
    regression_detail = "n/a"

    with tempfile.TemporaryDirectory(prefix="ve-make-chk-") as td:
        work_root = Path(td)
        env_roots: list[Path] = []
        try:
            # Prepare the 40-char grown screen fixture (02-consistency.md Run B2)
            grown_src = check._opaque_dir(work_root)
            shutil.copytree(SCREEN_FIXTURE, grown_src)
            ch4_path = grown_src / "ch4.txt"
            ch4_txt = ch4_path.read_text()
            assert GROWN_OLD in ch4_txt, f"expected {GROWN_OLD!r} in {ch4_path}"
            ch4_path.write_text(ch4_txt.replace(GROWN_OLD, GROWN_NEW, 1))

            case_specs = [
                ("unmod_screen", SCREEN_FIXTURE, delay_scale),
                ("grown_ch4_40char", grown_src, 0.0),
            ]

            ei_a = work_root / "ei_a"
            ec_a = work_root / "ec_a"
            env_roots.extend([ei_a, ec_a])
            inc_a = check.ToolRunner(tool, env_override=check._make_isolated_env(ei_a), wrapper_dir=work_root / "w_ia")
            cln_a = check.ToolRunner(tool, env_override=check._make_isolated_env(ec_a), wrapper_dir=work_root / "w_ca")

            inc_b = cln_b = None
            if against is not None:
                ei_b = work_root / "ei_b"
                ec_b = work_root / "ec_b"
                env_roots.extend([ei_b, ec_b])
                inc_b = check.ToolRunner(against, env_override=check._make_isolated_env(ei_b), wrapper_dir=work_root / "w_ib")
                cln_b = check.ToolRunner(against, env_override=check._make_isolated_env(ec_b), wrapper_dir=work_root / "w_cb")

            for cname, fsrc, dscale in case_specs:
                ra, _ = _run_case_for_checkout(
                    cname, fsrc, inc_a, cln_a, delays, dscale, work_root / "a", require_inspect=True,
                )
                cases_a.append(ra)
                print(
                    f"[make_check:{cname}] make==clean={ra.make_equals_clean} "
                    f"render_after_noop={ra.render_after_make_minimal} "
                    f"ch1={ra.ch1_file_seconds:.2f}s film={ra.film_seconds:.2f}s",
                    file=sys.stderr,
                    flush=True,
                )
                if inc_b is not None and cln_b is not None:
                    rb, _ = _run_case_for_checkout(
                        cname, fsrc, inc_b, cln_b, delays, dscale, work_root / "b", require_inspect=False,
                    )
                    cases_b.append(rb)
                    print(
                        f"[make_check:{cname} against] make==clean={rb.make_equals_clean} "
                        f"render_after_noop={rb.render_after_make_minimal} "
                        f"ch1={rb.ch1_file_seconds:.2f}s film={rb.film_seconds:.2f}s",
                        file=sys.stderr,
                        flush=True,
                    )
        finally:
            for er in env_roots:
                check._cleanup_isolated_env(er)

    if cases_b:
        # Compare timed case (index 0: unmod_screen with real times.jsonl delays)
        regression_ok, regression_detail = check_timing_regression(
            cases_a[0].ch1_file_seconds,
            cases_a[0].film_seconds,
            cases_b[0].ch1_file_seconds,
            cases_b[0].film_seconds,
        )

    all_eq = all(c.make_equals_clean for c in cases_a)
    all_noop = all(c.render_after_make_minimal for c in cases_a)
    passed = all_eq and all_noop and regression_ok
    t_ch1 = cases_a[0].ch1_file_seconds
    t_film = cases_a[0].film_seconds
    n_eq = sum(1 for c in cases_a if c.make_equals_clean)
    n_noop = sum(1 for c in cases_a if c.render_after_make_minimal)
    n_tot = len(cases_a)
    summary = (
        f"{'PASS' if passed else 'FAIL'} "
        f"(eq={n_eq}/{n_tot}, noop={n_noop}/{n_tot}, ch1={t_ch1:.2f}s, film={t_film:.2f}s"
        + (f", reg={'PASS' if regression_ok else 'FAIL'}" if cases_b else "")
        + ")"
    )
    return MakeCheckReport(
        tool=str(tool.resolve()),
        against=str(against.resolve()) if against else None,
        passed=passed,
        summary=summary,
        cases=cases_a,
        against_cases=cases_b,
        regression_ok=regression_ok,
        regression_detail=regression_detail,
    )


def _format_report(rep: MakeCheckReport) -> str:
    header = f"{'case':<18} {'make==clean':<12} {'after-noop':<11} {'ch1(s)':>7} {'film(s)':>8} {'load':<15} {'detail'}"
    lines = [header, "-" * len(header)]
    for c in rep.cases:
        load_str = f"{c.loadavg[0]:.2f}/{c.loadavg[1]:.2f}/{c.loadavg[2]:.2f}"
        det = []
        if not c.make_equals_clean:
            det.append(f"diff={c.make_vs_clean_diff}")
        if not c.render_after_make_minimal:
            det.append(f"after={c.render_after_make_reason[:80]}")
        lines.append(
            f"{c.name:<18} {'PASS' if c.make_equals_clean else 'FAIL':<12} "
            f"{'PASS' if c.render_after_make_minimal else 'FAIL':<11} "
            f"{c.ch1_file_seconds:>7.2f} {c.film_seconds:>8.2f} {load_str:<15} "
            f"{'; '.join(det) if det else 'ok'}"
        )
    if rep.against:
        lines.append(f"timing vs against: {'PASS' if rep.regression_ok else 'FAIL'} ({rep.regression_detail})")
    lines.append(f"make_check: {rep.summary}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Check `make` -> `render` consistency and first-cut latency.")
    p.add_argument("--tool", type=Path, default=check.DEFAULT_TOOL, help="Tool checkout to test")
    p.add_argument("--against", type=Path, help="Second checkout for first-cut / film latency regression check")
    p.add_argument("--delays", type=Path, default=DEFAULT_DELAYS, help="Real times.jsonl for fixed writer/drawer delays")
    p.add_argument("--delay-scale", type=float, default=1.0, help="Scale factor for writer/drawer delays (default: 1.0)")
    p.add_argument("--json", type=Path, dest="json_out", help="Write JSON report")
    args = p.parse_args(argv)

    rep = run_make_check(
        tool=args.tool,
        against=args.against,
        delays_path=args.delays,
        delay_scale=args.delay_scale,
    )
    print(_format_report(rep))
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(dataclasses.asdict(rep), indent=2) + "\n")
    return 0 if rep.passed else 1


if __name__ == "__main__":
    sys.exit(main())
