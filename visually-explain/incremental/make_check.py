#!/usr/bin/env python3
"""Offline `make` -> `render` consistency and first-cut latency checker.

Drives the real `visually-explain/bin/film make` CLI as a subprocess from outside,
replacing only the `claude` binary on PATH with a verifier-owned streaming fake
that answers with fixture texts on the delays recorded in `make_times.jsonl`.

Checks:
  (a) The film `make` delivers equals an isolated clean `render` of the text it saved
      (per-frame SVG hashes, sound samples, decoded video/audio, film.json, sfx.wav, mp4 bytes).
  (b) An immediate `render` in the SAME folder right after `make` satisfies all ordinary
      strict no-op rules (steps, wrappers, folder/cache mutations, stray procs, post-exit stability, CPU).
  (c) The same on `fixtures/five-chapter-screen` with a 40-character value in chapter 4
      growing the shared `W map` window (timed streaming schedule so ch1 finishes before ch4 grows).
  (d) Verifier-owned timestamping of `ch1.mp4` when it exists and `ffprobe` reads valid streams,
      compared against a pinned baseline (commit c4b8edd worktree or `--against`) over 3 interleaved
      runs each under `--load-gate`; slower by >5% AND >0.5s on the median fails; no baseline fails.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import shutil
import signal
import statistics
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
PINNED_BASELINE_COMMIT = "c4b8edd"
DEFAULT_BASELINE_WORKTREE = (
    Path.home() / "drafts" / "studio-rewrite" / "incremental" / "films" / "worktree-c4b8edd"
)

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
    all_ch1_seconds: list[float] = field(default_factory=list)
    all_film_seconds: list[float] = field(default_factory=list)
    start_loads: list[float] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class MakeCheckReport:
    tool: str
    against: str | None
    passed: bool
    summary: str
    cases: list[MakeCaseResult]
    against_cases: list[MakeCaseResult] = field(default_factory=list)
    regression_ok: bool = False
    regression_detail: str = "no baseline"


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
    """Fail if either ch1_file or film median time is >5% AND >0.5s slower than baseline."""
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


_FAKE_CLAUDE_SCRIPT = r"""#!/usr/bin/env python3
import json
import os
import re
import sys
import time
from pathlib import Path

cfg_path = os.environ.get("VE_FAKE_CLAUDE_CFG", "")
if not cfg_path or not Path(cfg_path).is_file():
    sys.stderr.write("fake claude: missing VE_FAKE_CLAUDE_CFG\n")
    sys.exit(2)

cfg = json.loads(Path(cfg_path).read_text())
src = Path(cfg["src"])
delays = cfg["delays"]
scale = float(cfg["delay_scale"])


def _emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _stream_text(text: str, total_sec: float, plan_mode: bool = False) -> None:
    t0 = time.monotonic()
    plan_s, plan_e = delays.get("plan", (0.0, 0.0))
    lines = text.splitlines(keepends=True)
    if not lines:
        return
    if plan_mode and scale > 0:
        for ln in lines:
            if ln.startswith("C "):
                cid = ln[2:].split("|", 1)[0].strip()
                draw_s = delays.get(f"draw {cid}", (plan_e, plan_e))[0]
                target = max(0.0, (draw_s - plan_s) * scale)
                rem = target - (time.monotonic() - t0)
                if rem > 0:
                    time.sleep(rem)
            _emit({"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": ln}}})
        rem = total_sec - (time.monotonic() - t0)
        if rem > 0:
            time.sleep(rem)
    else:
        per = (total_sec / len(lines)) if (scale > 0 and total_sec > 0) else 0.0
        for ln in lines:
            if per > 0:
                time.sleep(per)
            _emit({"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": ln}}})


for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    try:
        msg = json.loads(raw)
        prompt = msg["message"]["content"]
    except Exception as exc:
        _emit({"type": "result", "is_error": True, "result": f"bad stdin json: {exc}"})
        continue

    if prompt.startswith("You write the plan for a narrated explainer film"):
        text = (src / "plan.txt").read_text()
        s, e = delays.get("plan", (0.0, 0.0))
        _stream_text(text, max(0.0, (e - s) * scale), plan_mode=True)
    elif (m := re.match(r"^You write chapter (\d+) of a narrated explainer film", prompt)):
        n = int(m.group(1))
        text = (src / f"ch{n}.txt").read_text()
        s, e = delays.get(f"ch{n} write", (0.0, 0.0))
        _stream_text(text, max(0.0, (e - s) * scale), plan_mode=False)
    elif "Brief: " in prompt:
        who = prompt.rsplit("Brief: ", 1)[1].split(":", 1)[0].strip()
        text = (src / "cast" / f"{who}.txt").read_text()
        lines = text.splitlines(keepends=True)
        if lines and lines[0].startswith("# drawn for: "):
            text = "".join(lines[1:])
        s, e = delays.get(f"draw {who}", (0.0, 0.0))
        _stream_text(text, max(0.0, (e - s) * scale), plan_mode=False)
    else:
        _emit({"type": "result", "is_error": True, "result": "unexpected prompt: " + prompt[:160]})
        continue

    _emit({"type": "result", "is_error": False, "usage": {"output_tokens": max(1, len(text) // 4)}})
"""


def _create_fake_claude(bin_dir: Path) -> Path:
    """Install verifier-owned streaming fake `claude` CLI in `bin_dir`."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    cpath = bin_dir / "claude"
    cpath.write_text(_FAKE_CLAUDE_SCRIPT)
    cpath.chmod(0o755)
    return cpath


def _probe_usable_chapter(ffprobe_cmd: list[str], mp4_path: Path) -> bool:
    """Return True iff `mp4_path` exists and `ffprobe` reads both valid video and audio streams."""
    if not mp4_path.is_file():
        return False
    try:
        if mp4_path.stat().st_size <= 0:
            return False
        proc = subprocess.run(
            [*ffprobe_cmd, "-v", "error", "-show_streams", "-of", "json", str(mp4_path)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode != 0:
            return False
        data = json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    has_v = False
    has_a = False
    for st in data.get("streams", []):
        ctype = st.get("codec_type")
        nf = st.get("nb_frames")
        ok_n = nf is not None and str(nf).isdigit() and int(nf) > 0
        if ctype == "video" and ok_n:
            has_v = True
        elif ctype == "audio" and ok_n:
            has_a = True
    return has_v and has_a


def _run_offline_make(
    runner: check.ToolRunner,
    src_fixture: Path,
    made_dir: Path,
    delays: dict[str, tuple[float, float]],
    delay_scale: float,
    work_root: Path,
    *,
    wait_load_gate: float | None = None,
    wait_label: str = "",
) -> tuple[float, float, float, list[tuple[int, str]]]:
    """Run real `bin/film make` subprocess with verifier-owned fake `claude` first on PATH.

    Independently timestamps `ch1.mp4` the moment it exists and `ffprobe` reads valid streams.
    Returns (ch1_file_secs, film_secs, start_load1, stray_procs).
    """
    cfg_dir = check._opaque_dir(work_root)
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = cfg_dir / "claude_cfg.json"
    cfg_path.write_text(json.dumps({
        "src": str(src_fixture.resolve()),
        "delays": delays,
        "delay_scale": delay_scale,
    }))
    fake_bin = cfg_dir / "bin"
    _create_fake_claude(fake_bin)

    shadow = runner.checkout / ".cache" / "tools" / "bin" / "claude"
    if shadow.exists():
        raise RuntimeError(f"checkout shadows fake claude at {shadow}")

    plan_text = (src_fixture / "plan.txt").read_text()
    n_chapters = sum(line.startswith("H ") for line in plan_text.splitlines())
    request = (src_fixture / "request.txt").read_text().strip()

    cmd = [
        str(runner.bin_film),
        "make",
        "--request", request,
        "--minutes", str(n_chapters),
        "--out", str(made_dir.resolve()),
    ]
    if (src_fixture / "source.txt").is_file():
        cmd += ["--source", str((src_fixture / "source.txt").resolve())]
    if (src_fixture / "audience.txt").is_file():
        cmd += ["--audience", (src_fixture / "audience.txt").read_text().strip()]

    env = runner._env({"VE_FAKE_CLAUDE_CFG": str(cfg_path)}, unset={"VE_WRAPPER_LOG"}, use_wrappers=True)
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"

    ch1_path = made_dir / "ch1.mp4"
    ch1_seen_at: list[float] = []
    stop_watch = threading.Event()
    if wait_load_gate is not None:
        start_load1 = check._wait_for_self_cooldown(wait_load_gate, label=wait_label)
    else:
        start_load1 = os.getloadavg()[0]
    t0 = time.monotonic()

    def _watch_ch1() -> None:
        while not stop_watch.is_set():
            if _probe_usable_chapter(runner._ffprobe, ch1_path):
                ch1_seen_at.append(time.monotonic() - t0)
                return
            stop_watch.wait(0.025)

    watcher = threading.Thread(target=_watch_ch1, daemon=True)
    watcher.start()

    proc = subprocess.Popen(
        cmd,
        cwd=str(runner.checkout),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout_txt, stderr_txt = proc.communicate(timeout=600)
    except subprocess.TimeoutExpired:
        stop_watch.set()
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        watcher.join(timeout=5)
        raise
    film_secs = time.monotonic() - t0
    stop_watch.set()
    watcher.join(timeout=5)

    strays = check._stray_pgrp_processes(proc.pid)
    for spid, _ in strays:
        try:
            os.kill(spid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    if proc.returncode != 0:
        raise RuntimeError(
            f"offline `bin/film make` failed ({proc.returncode}) in {runner.checkout}:\n"
            f"stdout: {stdout_txt[-800:]}\nstderr: {stderr_txt[-800:]}"
        )

    if ch1_seen_at:
        ch1_secs = ch1_seen_at[0]
    elif _probe_usable_chapter(runner._ffprobe, ch1_path):
        ch1_secs = film_secs
    else:
        raise RuntimeError(f"make exited 0 but {ch1_path} is missing or unreadable by ffprobe")

    return round(ch1_secs, 3), round(film_secs, 3), round(start_load1, 2), strays


def _evaluate_render_after_make_noop(
    inc_runner: check.ToolRunner,
    made_dir: Path,
    chapters: int,
    work_root: Path,
    *,
    budget_nothing: float | None = None,
    load_gate: float = check.LOAD_GATE,
) -> tuple[bool, str]:
    """Run `bin/film render` immediately in the SAME `made_dir` and judge by ordinary strict no-op rules."""
    before_mp4_snap = check._mp4_snapshot(made_dir, chapters)
    wlog = check._opaque_dir(work_root) / "w.log"
    ev = inc_runner.render_observed(
        made_dir,
        wrapper_log=wlog,
        wait_load_gate=(load_gate if budget_nothing is not None else None),
        wait_label="make_check render-after-make",
    )
    after_mp4_snap = check._mp4_snapshot(made_dir, chapters)

    empty_derived = check.DerivedPermission(
        spoken_sentences={},
        chapter_sentence_counts={
            n: len(check._parse_chapter_sentences(made_dir / f"ch{n}.txt"))
            for n in range(1, chapters + 1)
        },
        necessary_frames={},
        frame_runs={},
        chapter_total_frames={n: 0 for n in range(1, chapters + 1)},
        frame_diff_source={},
        sound_changed=[],
        file_changed=[],
        film_changed=False,
        permitted_costly=frozenset(),
        permitted_cheap=frozenset(),
        summary="none (strict no-op render immediately after make)",
        film_mp4_changed=False,
        film_json_changed=False,
        sfx_wav_changed=False,
    )
    _, _, dups, unexp, _, _, ch_min, s_min, s_reason = check._evaluate_minimality(
        ev.records, empty_derived, before_mp4_snap, after_mp4_snap, chapters,
    )
    reasons: list[str] = []
    if not ch_min or not s_min:
        reasons.append(s_reason)
    if not ev.times_append_ok:
        reasons.append("times.jsonl not append-only")

    late_strays = check._stray_pgrp_processes(ev.pgid)
    all_strays = ev.stray_procs + [s for s in late_strays if s[0] not in {x[0] for x in ev.stray_procs}]
    if all_strays:
        reasons.append(f"stray process(es) after render-after-make: {all_strays[:3]}")
        for spid, _ in all_strays:
            try:
                os.kill(spid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    if ev.immediate_out_snap != check._delivered_outputs_snapshot(made_dir):
        reasons.append("delivered outputs changed after render-after-make exited")

    mut_errs = check._check_folder_mutations(ev.before_full_snap, ev.after_full_snap, empty_derived, chapters)
    reasons.extend(mut_errs)
    w_ch_errs, w_ch_only_errs, w_s_errs = check._check_wrapper_evidence(ev.wrapper, empty_derived, ev.records)
    reasons.extend(w_ch_errs)
    reasons.extend(w_ch_only_errs)
    reasons.extend(w_s_errs)

    if ev.cpu_seconds > check.NOOP_CPU_ABS_CAP:
        reasons.append(f"render-after-make cpu {ev.cpu_seconds:.2f}s > cap {check.NOOP_CPU_ABS_CAP:.2f}s")

    if budget_nothing is not None:
        if ev.start_load1 > load_gate:
            reasons.append(f"render-after-make not timed: load {ev.start_load1:.2f}")
        elif ev.wall_seconds > budget_nothing:
            reasons.append(
                f"render-after-make over budget: {ev.wall_seconds:.2f}s > {budget_nothing:.2f}s"
            )

    ok = not reasons
    return ok, ("ok" if ok else "; ".join(dict.fromkeys(reasons)))


def _resolve_baseline(
    tool: Path,
    against: Path | None,
    work_root: Path,
) -> tuple[Path | None, Path | None, str]:
    """Locate or create a baseline checkout for first-cut latency comparison.

    Returns (baseline_path, temp_worktree_to_remove, note).
    """
    if against is not None:
        p = against.resolve()
        if (p / "visually-explain" / "bin" / "film").is_file():
            return p, None, f"--against {p}"
        return None, None, f"--against path missing bin/film: {p}"

    if (DEFAULT_BASELINE_WORKTREE / "visually-explain" / "bin" / "film").is_file():
        return DEFAULT_BASELINE_WORKTREE.resolve(), None, f"pinned {PINNED_BASELINE_COMMIT} ({DEFAULT_BASELINE_WORKTREE})"

    # Attempt to create a temporary detached worktree of pinned commit c4b8edd
    repo_candidates = [check.DEFAULT_TOOL.resolve(), tool.resolve()]
    for repo in repo_candidates:
        try:
            chk = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "--verify", f"{PINNED_BASELINE_COMMIT}^{{commit}}"],
                capture_output=True, text=True, timeout=15,
            )
            if chk.returncode != 0:
                continue
            wt_dir = work_root / f"wt_{PINNED_BASELINE_COMMIT}"
            add = subprocess.run(
                ["git", "-C", str(repo), "worktree", "add", "--detach", str(wt_dir), PINNED_BASELINE_COMMIT],
                capture_output=True, text=True, timeout=60,
            )
            if add.returncode == 0 and (wt_dir / "visually-explain" / "bin" / "film").is_file():
                return wt_dir, repo, f"temp worktree {PINNED_BASELINE_COMMIT}"
        except (OSError, subprocess.SubprocessError):
            continue
    return None, None, f"no baseline available (pinned {PINNED_BASELINE_COMMIT} not found and --against not given)"


def _run_correctness_case(
    case_name: str,
    src_fixture: Path,
    inc_runner: check.ToolRunner,
    clean_runner: check.ToolRunner,
    delays: dict[str, tuple[float, float]],
    delay_scale: float,
    work_root: Path,
    require_inspect: bool = True,
    *,
    wait_load_gate: float | None = None,
    wait_label: str = "",
) -> MakeCaseResult:
    """Run one `make`, immediately run no-op `render` in the SAME folder, then verify against isolated clean render."""
    meta = check._parse_plan_meta(src_fixture)
    chapters = meta["chapters"]

    made_dir = check._opaque_dir(work_root)
    clean_dir = check._opaque_dir(work_root)
    try:
        ch1_secs, film_secs, start_l1, make_strays = _run_offline_make(
            inc_runner, src_fixture, made_dir, delays, delay_scale, work_root,
            wait_load_gate=wait_load_gate,
            wait_label=wait_label,
        )
        la = check._loadavg()

        # Check (b) FIRST: immediate `render` in the SAME folder right after `make` (ordinary no-op rules)
        render_after_ok, render_after_reason = _evaluate_render_after_make_noop(
            inc_runner, made_dir, chapters, work_root,
        )
        if make_strays:
            render_after_ok = False
            msg = f"stray process(es) left by make: {make_strays[:3]}"
            render_after_reason = msg if render_after_reason == "ok" else f"{msg}; {render_after_reason}"

        # Check (a): copy saved texts into a brand-new folder, run isolated clean render, compare
        _copy_saved_texts_only(made_dir, clean_dir)
        clean_runner.render(clean_dir)

        eq_clean, diff_clean, _insp_ok, _ = check._compare_outputs(
            inc_runner, made_dir, clean_runner, clean_dir, chapters,
            same_toolchain=True, require_inspect_a=require_inspect, require_inspect_b=require_inspect,
        )
    finally:
        shutil.rmtree(made_dir, ignore_errors=True)
        shutil.rmtree(clean_dir, ignore_errors=True)

    return MakeCaseResult(
        name=case_name,
        make_equals_clean=eq_clean,
        make_vs_clean_diff=diff_clean,
        render_after_make_minimal=render_after_ok,
        render_after_make_reason=render_after_reason,
        ch1_file_seconds=ch1_secs,
        film_seconds=film_secs,
        loadavg=la,
        all_ch1_seconds=[ch1_secs],
        all_film_seconds=[film_secs],
        start_loads=[start_l1],
    )


def run_make_check(
    tool: Path = check.DEFAULT_TOOL,
    against: Path | None = None,
    delays_path: Path = DEFAULT_DELAYS,
    delay_scale: float = 1.0,
    timing_runs: int = 3,
    load_gate: float = check.LOAD_GATE,
    phase: str = "all",
) -> MakeCheckReport:
    """Run make correctness and/or interleaved baseline latency checks."""
    delays = load_delays_from_times_jsonl(delays_path)
    cases_a: list[MakeCaseResult] = []
    cases_b: list[MakeCaseResult] = []
    regression_ok = False
    regression_detail = "no baseline"
    baseline_resolved: Path | None = None

    do_correctness = phase in ("all", "correctness")
    do_timing = phase in ("all", "time")

    with tempfile.TemporaryDirectory(prefix="ve-make-chk-") as td:
        work_root = Path(td)
        env_roots: list[Path] = []
        wt_repo: Path | None = None
        wt_path: Path | None = None
        try:
            # Prepare the 40-char grown screen fixture (02-consistency.md Run B2)
            grown_src = check._opaque_dir(work_root)
            shutil.copytree(SCREEN_FIXTURE, grown_src)
            ch4_path = grown_src / "ch4.txt"
            ch4_txt = ch4_path.read_text()
            assert GROWN_OLD in ch4_txt, f"expected {GROWN_OLD!r} in {ch4_path}"
            ch4_path.write_text(ch4_txt.replace(GROWN_OLD, GROWN_NEW, 1))

            ei_a = work_root / "ei_a"
            ec_a = work_root / "ec_a"
            env_roots.extend([ei_a, ec_a])
            inc_a = check.ToolRunner(tool, env_override=check._make_isolated_env(ei_a), wrapper_dir=work_root / "w_ia")
            cln_a = check.ToolRunner(tool, env_override=check._make_isolated_env(ec_a), wrapper_dir=work_root / "w_ca")

            inc_b = None
            if do_timing:
                baseline_resolved, wt_repo, base_note = _resolve_baseline(tool, against, work_root)
                if wt_repo is not None:
                    wt_path = baseline_resolved
                if baseline_resolved is not None:
                    ei_b = work_root / "ei_b"
                    env_roots.append(ei_b)
                    inc_b = check.ToolRunner(
                        baseline_resolved, env_override=check._make_isolated_env(ei_b), wrapper_dir=work_root / "w_ib",
                    )
                else:
                    regression_ok = False
                    regression_detail = base_note

            if do_timing and inc_b is not None:
                # Three interleaved runs each (A0, B0, A1, B1, A2, B2) on unmod_screen under load gate
                a_ch1s: list[float] = []
                a_films: list[float] = []
                a_loads: list[float] = []
                b_ch1s: list[float] = []
                b_films: list[float] = []
                b_loads: list[float] = []
                first_unmod_res: MakeCaseResult | None = None

                n_runs = max(1, timing_runs)
                for idx in range(n_runs):
                    tool_label = f"make_check tool run {idx + 1}/{n_runs}"
                    base_label = f"make_check base run {idx + 1}/{n_runs}"
                    if idx == 0 and do_correctness:
                        ra0 = _run_correctness_case(
                            "unmod_screen", SCREEN_FIXTURE, inc_a, cln_a, delays, delay_scale, work_root / "a0",
                            require_inspect=True,
                            wait_load_gate=load_gate,
                            wait_label=tool_label,
                        )
                        first_unmod_res = ra0
                        a_ch1s.append(ra0.ch1_file_seconds)
                        a_films.append(ra0.film_seconds)
                        a_loads.extend(ra0.start_loads)
                    else:
                        ta_root = work_root / f"ta_{idx}"
                        md_a = check._opaque_dir(ta_root)
                        try:
                            c1, fm, l1, st_a = _run_offline_make(
                                inc_a, SCREEN_FIXTURE, md_a, delays, delay_scale, ta_root,
                                wait_load_gate=load_gate,
                                wait_label=tool_label,
                            )
                        finally:
                            shutil.rmtree(ta_root, ignore_errors=True)
                        a_ch1s.append(c1)
                        a_films.append(fm)
                        a_loads.append(l1)
                        if st_a and first_unmod_res is not None:
                            first_unmod_res.render_after_make_minimal = False
                            first_unmod_res.render_after_make_reason += f"; run{idx} stray procs"

                    tb_root = work_root / f"tb_{idx}"
                    md_b = check._opaque_dir(tb_root)
                    try:
                        bc1, bfm, bl1, _ = _run_offline_make(
                            inc_b, SCREEN_FIXTURE, md_b, delays, delay_scale, tb_root,
                            wait_load_gate=load_gate,
                            wait_label=base_label,
                        )
                    finally:
                        shutil.rmtree(tb_root, ignore_errors=True)
                    b_ch1s.append(bc1)
                    b_films.append(bfm)
                    b_loads.append(bl1)
                    print(
                        f"[make_check:unmod_screen run {idx + 1}/{n_runs}] "
                        f"tool(ch1={a_ch1s[-1]:.2f}s film={a_films[-1]:.2f}s load={a_loads[-1]:.2f}) "
                        f"base(ch1={bc1:.2f}s film={bfm:.2f}s load={bl1:.2f})",
                        file=sys.stderr, flush=True,
                    )

                med_a_ch1 = round(statistics.median(a_ch1s), 3)
                med_a_film = round(statistics.median(a_films), 3)
                med_b_ch1 = round(statistics.median(b_ch1s), 3)
                med_b_film = round(statistics.median(b_films), 3)

                if first_unmod_res is not None:
                    first_unmod_res.ch1_file_seconds = med_a_ch1
                    first_unmod_res.film_seconds = med_a_film
                    first_unmod_res.all_ch1_seconds = a_ch1s
                    first_unmod_res.all_film_seconds = a_films
                    first_unmod_res.start_loads = a_loads
                    cases_a.append(first_unmod_res)
                else:
                    cases_a.append(MakeCaseResult(
                        name="unmod_screen",
                        make_equals_clean=True,
                        make_vs_clean_diff="untimed-only",
                        render_after_make_minimal=True,
                        render_after_make_reason="ok",
                        ch1_file_seconds=med_a_ch1,
                        film_seconds=med_a_film,
                        loadavg=check._loadavg(),
                        all_ch1_seconds=a_ch1s,
                        all_film_seconds=a_films,
                        start_loads=a_loads,
                    ))

                cases_b.append(MakeCaseResult(
                    name="unmod_screen",
                    make_equals_clean=True,
                    make_vs_clean_diff="baseline",
                    render_after_make_minimal=True,
                    render_after_make_reason="baseline",
                    ch1_file_seconds=med_b_ch1,
                    film_seconds=med_b_film,
                    loadavg=check._loadavg(),
                    all_ch1_seconds=b_ch1s,
                    all_film_seconds=b_films,
                    start_loads=b_loads,
                ))

                max_load = max(a_loads + b_loads)
                if max_load > load_gate:
                    regression_ok = False
                    regression_detail = f"not timed: load {max_load:.2f} > {load_gate:.2f}"
                else:
                    regression_ok, regression_detail = check_timing_regression(
                        med_a_ch1, med_a_film, med_b_ch1, med_b_film,
                    )
            elif do_correctness:
                # Correctness-only (or missing baseline): still run unmod_screen once for correctness
                unmod_scale = min(delay_scale, 0.15) if (not do_timing and delay_scale > 0) else delay_scale
                ra0 = _run_correctness_case(
                    "unmod_screen", SCREEN_FIXTURE, inc_a, cln_a, delays, unmod_scale, work_root / "a0",
                    require_inspect=True,
                )
                cases_a.append(ra0)
                print(
                    f"[make_check:unmod_screen] make==clean={ra0.make_equals_clean} "
                    f"render_after_noop={ra0.render_after_make_minimal} "
                    f"ch1={ra0.ch1_file_seconds:.2f}s film={ra0.film_seconds:.2f}s",
                    file=sys.stderr, flush=True,
                )

            if do_correctness:
                # Grown-window case runs with a real timed streaming schedule (not zero delays)
                grown_scale = min(delay_scale, 0.15) if delay_scale > 0 else 0.15
                ra_g = _run_correctness_case(
                    "grown_ch4_40char", grown_src, inc_a, cln_a, delays, grown_scale, work_root / "ag",
                    require_inspect=True,
                )
                cases_a.append(ra_g)
                print(
                    f"[make_check:grown_ch4_40char] make==clean={ra_g.make_equals_clean} "
                    f"render_after_noop={ra_g.render_after_make_minimal} "
                    f"ch1={ra_g.ch1_file_seconds:.2f}s film={ra_g.film_seconds:.2f}s",
                    file=sys.stderr, flush=True,
                )
        finally:
            for er in env_roots:
                check._cleanup_isolated_env(er)
            if wt_repo is not None and wt_path is not None and wt_path.exists():
                subprocess.run(
                    ["git", "-C", str(wt_repo), "worktree", "remove", "--force", str(wt_path)],
                    capture_output=True, timeout=30,
                )

    all_eq = all(c.make_equals_clean for c in cases_a)
    all_noop = all(c.render_after_make_minimal for c in cases_a)
    if do_timing:
        passed = bool(cases_a) and all_eq and all_noop and regression_ok
    else:
        regression_ok = True
        regression_detail = "skipped (--phase correctness)"
        passed = bool(cases_a) and all_eq and all_noop

    t_ch1 = cases_a[0].ch1_file_seconds if cases_a else 0.0
    t_film = cases_a[0].film_seconds if cases_a else 0.0
    n_eq = sum(1 for c in cases_a if c.make_equals_clean)
    n_noop = sum(1 for c in cases_a if c.render_after_make_minimal)
    n_tot = len(cases_a)
    reg_tag = (
        f", reg={'PASS' if regression_ok else 'FAIL'} ({regression_detail})"
        if do_timing
        else ", reg=skipped"
    )
    summary = (
        f"{'PASS' if passed else 'FAIL'} "
        f"(eq={n_eq}/{n_tot}, noop={n_noop}/{n_tot}, ch1={t_ch1:.2f}s, film={t_film:.2f}s{reg_tag})"
    )
    return MakeCheckReport(
        tool=str(tool.resolve()),
        against=str(baseline_resolved) if baseline_resolved else (str(against.resolve()) if against else None),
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
            det.append(f"after={c.render_after_make_reason[:100]}")
        lines.append(
            f"{c.name:<18} {'PASS' if c.make_equals_clean else 'FAIL':<12} "
            f"{'PASS' if c.render_after_make_minimal else 'FAIL':<11} "
            f"{c.ch1_file_seconds:>7.2f} {c.film_seconds:>8.2f} {load_str:<15} "
            f"{'; '.join(det) if det else 'ok'}"
        )
    lines.append(f"timing vs baseline ({rep.against or 'none'}): {'PASS' if rep.regression_ok else 'FAIL'} ({rep.regression_detail})")
    lines.append(f"make_check: {rep.summary}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Check `make` -> `render` consistency and first-cut latency.")
    p.add_argument("--tool", type=Path, default=check.DEFAULT_TOOL, help="Tool checkout to test")
    p.add_argument("--against", type=Path, help="Baseline checkout for first-cut latency (defaults to pinned c4b8edd)")
    p.add_argument("--delays", type=Path, default=DEFAULT_DELAYS, help="Real times.jsonl for fixed writer/drawer delays")
    p.add_argument("--delay-scale", type=float, default=1.0, help="Scale factor for writer/drawer delays (default: 1.0)")
    p.add_argument("--timing-runs", type=int, default=3, help="Interleaved runs per checkout for timing comparison (default: 3)")
    p.add_argument("--load-gate", type=float, default=check.LOAD_GATE, help=f"Load gate for timing runs (default: {check.LOAD_GATE})")
    p.add_argument("--phase", choices=("correctness", "time", "all"), default="all", help="Phase to run (default: all)")
    p.add_argument("--json", type=Path, dest="json_out", help="Write JSON report")
    args = p.parse_args(argv)

    rep = run_make_check(
        tool=args.tool,
        against=args.against,
        delays_path=args.delays,
        delay_scale=args.delay_scale,
        timing_runs=args.timing_runs,
        load_gate=args.load_gate,
        phase=args.phase,
    )
    print(_format_report(rep))
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(dataclasses.asdict(rep), indent=2) + "\n")
    return 0 if rep.passed else 1


if __name__ == "__main__":
    sys.exit(main())
