#!/usr/bin/env python3
"""Frozen incremental-computation harness for visually-explain.

Drives `visually-explain/bin/film` purely from outside as a subprocess (importing
nothing from `film/`), so the exact same harness can judge any revision of the
tool and compare two checkouts via `--against`.
"""
from __future__ import annotations

import argparse
import bisect
import dataclasses
import difflib
import hashlib
import json
import math
import os
import random
import re
import resource
import secrets
import shlex
import shutil
import signal
import socketserver
import stat
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import tokenize
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_TOOL = HERE.parents[1]
FIXTURES = HERE / "fixtures"
DEFAULT_ELEVEN_CACHE = Path.home() / "drafts" / "studio-rewrite" / "build" / "eleven" / "dns" / "elevenlabs_cache"

GLUE_STEPS = re.compile(r"^ch\d+ (?:write|cast)$")
BUILD_STEP = re.compile(r"^(?:ch\d+ (?:stage|frames|audio|file)|film)$")
COSTLY_STEP = re.compile(r"^(?:ch\d+ (?:speak|frames|audio|file)|film)$")
CHEAP_STEP = re.compile(r"^(?:ch\d+ stage|draw [a-z][a-z0-9_]*|plan|look|parse)$")
DEFAULT_UNIT_FRAMES = 60
MAX_UNIT_FRAMES = 120
# Cheap bookkeeping files permitted under .cache/ or .cache/<bucket>/ (named in README.md)
BOOKKEEPING_CACHE_NAMES = frozenset({
    "index.json",
    "lru.json",
    "manifest.json",
    "meta.json",
    "stats.json",
    "access.json",
    "state.json",
})
BOOKKEEPING_CACHE_BUCKETS = frozenset({
    "voice",
    "drawings",
    "chapters",
    "frames",
    "segments",
    "sound",
    "audio",
    "film",
})
BOOKKEEPING_MAX_BYTES = 1024 * 1024  # 1 MiB cap so media cannot masquerade as bookkeeping
VOICE_INDEX_SUFFIXES = (".json", ".idx", ".index")
# CPU upper bound for scenarios where nothing costly is permitted:
# noop_cpu_ref + max(NOOP_CPU_MARGIN, noop_cpu_ref * NOOP_CPU_REL_MARGIN), capped by NOOP_CPU_ABS_CAP
NOOP_CPU_MARGIN = 3.0
NOOP_CPU_REL_MARGIN = 0.5
NOOP_CPU_ABS_CAP = 15.0
DEFAULT_BUDGET_BY_UNIT: dict[str, dict[str, float]] = {
    "chapter": {"nothing": 1.0, "one_word": 6.5, "pose": 5.0},
    "sentence": {"nothing": 1.0, "one_word": 4.0, "pose": 3.0},
}
DEFAULT_BUDGET = dict(DEFAULT_BUDGET_BY_UNIT["sentence"])
BUDGETED_SCENARIO_IDS = frozenset({"a", "d", "g", "i", "l", "r", "w"})
LOAD_GATE = 8.0
LOAD_WAIT_POLL_SECONDS = 5.0
LOAD_WAIT_MAX_SECONDS = 600.0
LOAD_WAIT_LOG_SECONDS = 30.0

# Duration-matched word swaps measured with local Kokoro-82M (all <= 25 ms delta, < 1 frame at 30 fps):
#   five-chapter: makes->forms (0.0ms), wrong->bad (0.0ms), round->trial (0.1ms ch1, 4.8ms ch3),
#                 holds->keeps (6.9ms), stays->holds (9.5ms)
#   five-chapter-screen: plain->pure (1.2ms), starts->leads (7.9ms), first->prime (18.0ms)
#   figure: gives->brings (8.5ms), holds->saves (18.7ms)
SAME_LENGTH_SWAPS = {
    "makes": "forms",
    "wrong": "bad",
    "round": "trial",
    "holds": "keeps",
    "stays": "holds",
    "plain": "pure",
    "starts": "leads",
    "first": "prime",
    "gives": "brings",
}

LONGER_EXPANSIONS = {
    "small": "small and carefully measured",
    "change": "carefully chosen single change",
    "keeps": "reliably keeps and preserves",
    "moves": "slowly and steadily moves",
    "shows": "clearly and directly shows",
    "starts": "quietly and cleanly starts",
    "stays": "firmly and safely stays",
    "first": "very first and earliest",
    "later": "subsequent and much later",
    "finds": "carefully checks and finds",
    "plain": "completely plain and simple",
    "gives": "clearly and reliably gives",
    "makes": "deliberately creates and makes",
    "takes": "carefully selects and takes",
    "value": "measured numerical output value",
    "count": "recorded and checked count",
    "every": "each and every single",
    "waits": "patiently and quietly waits",
    "drops": "clearly and noticeably drops",
    "holds": "strictly and firmly holds",
    "round": "single careful testing round",
    "clean": "completely spotless and clean",
    "fresh": "brand new and independent",
    "whole": "complete and unbroken whole",
    "still": "quietly and firmly still",
    "short": "compact and focused short",
    "right": "verified and strictly right",
    "wrong": "clearly and visibly wrong",
}


@dataclass(frozen=True)
class Expectation:
    """What SHOULD run for a scenario, stated both as step sets and in plain words."""
    chapter_words: str
    sentence_words: str
    chapter_steps: frozenset[str]
    sentence_checks: dict = field(default_factory=dict)
    expect_mp4_untouched: bool = False
    expect_differs_from_base: bool = True


@dataclass(frozen=True)
class DerivedPermission:
    """Necessary work derived from base vs clean outputs and start_from vs clean files."""
    spoken_sentences: dict[int, list[int]]
    chapter_sentence_counts: dict[int, int]
    necessary_frames: dict[int, list[int]]
    frame_runs: dict[int, list[tuple[int, int]]]
    chapter_total_frames: dict[int, int]
    frame_diff_source: dict[int, str]
    sound_changed: list[int]
    file_changed: list[int]
    film_changed: bool
    permitted_costly: frozenset[str]
    permitted_cheap: frozenset[str]
    summary: str
    chapter_audio_packets: dict[int, int] = field(default_factory=dict)
    film_mp4_changed: bool = False
    film_json_changed: bool = False
    sfx_wav_changed: bool = False


@dataclass(frozen=True)
class WrapperSummary:
    """Observed invocations of verifier-owned ffmpeg and film-raster PATH wrappers."""
    raster_invocations: int = 0
    video_encode_invocations: int = 0
    video_encoded_frames: int = 0
    audio_encode_invocations: int = 0
    audio_encoded_packets: int = 0
    file_join_invocations: int = 0
    segment_mux_invocations: int = 0
    audio_copy_extract_invocations: int = 0
    total_ffmpeg_invocations: int = 0
    seam_blocked: bool = False
    unclassifiable_calls: tuple[str, ...] = ()
    unmeasured_encodes: tuple[str, ...] = ()
    parse_errors: tuple[str, ...] = ()


@dataclass
class RenderEvidence:
    """All verifier-collected evidence from one render subprocess execution."""
    wall_seconds: float
    cpu_seconds: float
    start_load1: float
    pgid: int
    stray_procs: list[tuple[int, str]]
    immediate_out_snap: dict[str, tuple[str, int, int, int]]
    proc: subprocess.CompletedProcess
    records: list[dict]
    times_append_ok: bool
    before_full_snap: dict[str, tuple[str, int, int, int]]
    after_full_snap: dict[str, tuple[str, int, int, int]]
    wrapper: WrapperSummary


@dataclass
class ScenarioResult:
    id: str
    name: str
    fixture: str
    variant: str
    expectation: Expectation
    derived: DerivedPermission
    ran_steps: list[str]
    ran_build_steps: list[str]
    duplicate_steps: list[str]
    unexpected_steps: list[str]
    missing_steps: list[str]
    unobservable: list[str]
    chapter_minimal: bool
    sentence_minimal: bool
    sentence_reason: str
    consistent: bool
    first_diff: str
    mp4_untouched: bool | None
    differs_from_base: bool | None
    inspect_supported: bool
    wall_seconds: float
    all_wall_seconds: list[float]
    loadavg: tuple[float, float, float]
    critical_path: str
    cpu_seconds: float = 0.0
    all_cpu_seconds: list[float] = field(default_factory=list)
    start_loads: list[float] = field(default_factory=list)
    budget_seconds: float | None = None
    time_ok: bool = True
    time_status: str = "ok"
    wrapper_summary: dict = field(default_factory=dict)
    evidence_failures: list[str] = field(default_factory=list)
    unavailable: str | None = None
    build_order: str = "inc-first"
    notes: list[str] = field(default_factory=list)


class _KeyedLock:
    """Per-key lock map so parallel scenario workers build each fixture base cache at most once."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: dict[tuple, threading.Lock] = {}

    def for_key(self, key: tuple) -> threading.Lock:
        with self._guard:
            lk = self._locks.get(key)
            if lk is None:
                lk = threading.Lock()
                self._locks[key] = lk
            return lk


def _communicate_with_rusage(p: subprocess.Popen, timeout: float) -> tuple[str, str, float]:
    """Read stdout/stderr without deadlock and reap `p` with os.wait4 for isolated per-child CPU seconds."""
    out_buf: list[str] = []
    err_buf: list[str] = []

    def _drain(stream, dest: list[str]) -> None:
        if stream is None:
            return
        try:
            dest.append(stream.read())
        finally:
            try:
                stream.close()
            except OSError:
                pass

    t_out = threading.Thread(target=_drain, args=(p.stdout, out_buf), daemon=True)
    t_err = threading.Thread(target=_drain, args=(p.stderr, err_buf), daemon=True)
    t_out.start()
    t_err.start()

    deadline = time.monotonic() + timeout
    while True:
        pid, wstatus, rusage = os.wait4(p.pid, os.WNOHANG)
        if pid == p.pid:
            break
        if time.monotonic() >= deadline:
            raise subprocess.TimeoutExpired(p.args, timeout)
        time.sleep(0.002)

    p.returncode = os.waitstatus_to_exitcode(wstatus)
    t_out.join(timeout=10.0)
    t_err.join(timeout=10.0)
    cpu_secs = max(0.0, float(rusage.ru_utime + rusage.ru_stime))
    return ("".join(out_buf), "".join(err_buf), cpu_secs)


def _wait_for_self_cooldown(
    load_gate: float,
    max_wait: float = LOAD_WAIT_MAX_SECONDS,
    *,
    poll_interval: float = LOAD_WAIT_POLL_SECONDS,
    warn_after: float = LOAD_WAIT_LOG_SECONDS,
    label: str = "",
) -> float:
    """Wait until the 1-minute load average is at or under `load_gate`, polling every 5 s up to 600 s.

    Returns the 1-minute load average observed when the wait finishes (or immediately if no wait was needed).
    Prints one line to stderr when a wait exceeds `warn_after` seconds.
    """
    load = os.getloadavg()[0]
    if load_gate <= 0.0 or load <= load_gate:
        return load
    start_load = load
    t0 = time.monotonic()
    while load > load_gate:
        elapsed = time.monotonic() - t0
        remaining = max_wait - elapsed
        if remaining <= 0.0:
            break
        time.sleep(min(poll_interval, remaining))
        load = os.getloadavg()[0]
    waited = time.monotonic() - t0
    if waited > warn_after:
        tag = f" ({label})" if label else ""
        status = "timed out" if load > load_gate else "ready"
        print(
            f"[load gate{tag}] waited {waited:.1f}s for 1m load <= {load_gate:.2f}: "
            f"{status} (load {start_load:.2f} -> {load:.2f})",
            file=sys.stderr,
            flush=True,
        )
    return load


def _loadavg() -> tuple[float, float, float]:
    return tuple(round(x, 2) for x in os.getloadavg())


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _dir_manifest(path: Path) -> dict[str, str]:
    if not path.is_dir():
        return {}
    return {
        str(p.relative_to(path)): _sha256_file(p)
        for p in sorted(path.rglob("*"))
        if p.is_file()
    }


def _delivered_outputs_snapshot(film_dir: Path) -> dict[str, tuple[str, int, int, int]]:
    """Immediate snapshot of all delivered files (ch*.mp4, film.mp4, film.json, sfx.wav)."""
    if not film_dir.is_dir():
        return {}
    snap: dict[str, tuple[str, int, int, int]] = {}
    for p in sorted(film_dir.iterdir()):
        if not p.is_file() or p.is_symlink():
            continue
        if p.name in ("film.mp4", "film.json", "sfx.wav") or re.fullmatch(r"ch\d+\.mp4", p.name):
            st = p.stat()
            snap[p.name] = (_sha256_file(p), st.st_ino, st.st_mtime_ns, st.st_size)
    return snap


def _stray_pgrp_processes(pgid: int) -> list[tuple[int, str]]:
    """Return any surviving non-zombie processes in process group `pgid` other than the declared voice pool."""
    strays: list[tuple[int, str]] = []
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return strays
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            stat_txt = (entry / "stat").read_text()
            rparen = stat_txt.rindex(")")
            fields = stat_txt[rparen + 2:].split()
            state = fields[0]
            pgrp = int(fields[2])
        except (OSError, ValueError, IndexError):
            continue
        if state == "Z" or pgrp != pgid:
            continue
        try:
            raw_cmd = (entry / "cmdline").read_bytes()
            cmdline = raw_cmd.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
        except OSError:
            cmdline = ""
        # Declared warm voice pool is permitted
        if "film.words" in cmdline:
            continue
        strays.append((pid, cmdline or f"pid={pid}"))
    return strays


def _parse_budget(raw: str | None, unit: str = "sentence") -> dict[str, float]:
    """Parse --budget table (e.g. 'nothing=1.0,one_word=4.0,pose=3.0')."""
    if unit not in DEFAULT_BUDGET_BY_UNIT:
        raise ValueError(f"unknown unit {unit!r}: expected 'chapter' or 'sentence'")
    out = dict(DEFAULT_BUDGET_BY_UNIT[unit])
    if not raw:
        return out
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise ValueError(f"invalid --budget item {part!r}: expected key=seconds")
        k, v = part.split("=", 1)
        k = k.strip()
        if k not in out:
            raise ValueError(f"unknown --budget key {k!r}: expected one of {sorted(out)}")
        out[k] = float(v.strip())
    return out


def _budget_for_scenario(
    sc_id: str,
    derived: DerivedPermission,
    budget: dict[str, float],
    expect_refusal: bool = False,
) -> float | None:
    """Return the wall-time budget in seconds for a scenario, or None if unbudgeted."""
    if expect_refusal or not derived.permitted_costly:
        return budget["nothing"]
    if sc_id == "a":
        return budget["one_word"]
    if sc_id == "d":
        return budget["pose"]
    return None


def _evaluate_time_budget(
    sc_id: str,
    chapters: int,
    derived: DerivedPermission,
    wall_seconds: float,
    start_loads: list[float],
    base_noop_wall: float,
    budget: dict[str, float],
    load_gate: float = LOAD_GATE,
    expect_refusal: bool = False,
) -> tuple[bool, str, float | None]:
    """Judge wall time against the --budget table and load-average gate.

    Refuses to judge time ('not timed: load N', counted as not passed) when the 1-minute load
    is above `load_gate` at the start of any timed run of a budgeted scenario.
    """
    limit = _budget_for_scenario(sc_id, derived, budget, expect_refusal=expect_refusal)
    if limit is None:
        return True, "untimed", None
    max_load = max(start_loads) if start_loads else 0.0
    if max_load > load_gate:
        return False, f"not timed: load {max_load:.2f}", limit
    if wall_seconds > limit:
        return False, f"over budget: {wall_seconds:.2f}s > {limit:.2f}s", limit
    return True, "ok", limit


def _full_folder_snapshot(film_dir: Path) -> dict[str, tuple[str, int, int, int]]:
    """Snapshot every regular file under film_dir (including .cache): rel -> (sha256, ino, mtime_ns, size)."""
    if not film_dir.is_dir():
        return {}
    snap: dict[str, tuple[str, int, int, int]] = {}
    for p in sorted(film_dir.rglob("*")):
        if p.is_file() and not p.is_symlink():
            st = p.stat()
            snap[p.relative_to(film_dir).as_posix()] = (_sha256_file(p), st.st_ino, st.st_mtime_ns, st.st_size)
    return snap


def _times_jsonl_prefix(film_dir: Path) -> tuple[int, str]:
    """Return (byte_size, sha256) of times.jsonl before a render run."""
    p = film_dir / "times.jsonl"
    if not p.is_file():
        return 0, ""
    data = p.read_bytes()
    return len(data), hashlib.sha256(data).hexdigest()


def _check_times_append_only(film_dir: Path, before_size: int, before_sha: str) -> tuple[bool, list[dict]]:
    """Verify times.jsonl was strictly appended-only and parse newly appended JSON lines."""
    p = film_dir / "times.jsonl"
    if before_size == 0:
        if not p.is_file():
            return True, []
        data = p.read_bytes()
        tail = data.decode("utf-8", errors="replace")
        try:
            return True, _parse_jsonl_lines(tail)
        except ValueError:
            return False, []
    if not p.is_file():
        return False, []
    data = p.read_bytes()
    if len(data) < before_size:
        return False, []
    if hashlib.sha256(data[:before_size]).hexdigest() != before_sha:
        return False, []
    tail = data[before_size:].decode("utf-8", errors="replace")
    try:
        return True, _parse_jsonl_lines(tail)
    except ValueError:
        return False, []


def _parse_jsonl_lines(text: str) -> list[dict]:
    records = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            records.append(json.loads(line))
    return records


def _is_bookkeeping_cache_path(
    rel: str,
    after_entry: tuple[str, int, int, int] | None,
) -> bool:
    """Return True if `rel` is an allowed cheap bookkeeping file under .cache/ (sized <= 1 MiB)."""
    parts = rel.split("/")
    if not parts or parts[0] != ".cache":
        return False
    if after_entry is not None and after_entry[3] > BOOKKEEPING_MAX_BYTES:
        return False
    if len(parts) == 2 and parts[1] in BOOKKEEPING_CACHE_NAMES:
        return True
    if len(parts) == 3 and parts[1] in BOOKKEEPING_CACHE_BUCKETS and parts[2] in BOOKKEEPING_CACHE_NAMES:
        return True
    return False


def _is_voice_index_file(rel: str, after_entry: tuple[str, int, int, int] | None) -> bool:
    """Return True if a .cache/voice/ file is a small index/metadata file beside spoken audio."""
    if not rel.startswith(".cache/voice/"):
        return False
    if after_entry is not None and after_entry[3] > BOOKKEEPING_MAX_BYTES:
        return False
    name = rel.rsplit("/", 1)[-1]
    return name in BOOKKEEPING_CACHE_NAMES or name.endswith(VOICE_INDEX_SUFFIXES)


def _check_folder_mutations(
    before_snap: dict[str, tuple[str, int, int, int]],
    after_snap: dict[str, tuple[str, int, int, int]],
    derived: DerivedPermission,
    chapters: int,
    offline_eleven: bool = False,
    max_multiplier: int = 1,
) -> list[str]:
    """Verify every new, modified, or deleted file under film_dir (including .cache) is explained by permitted work."""
    errs: list[str] = []
    changed_paths = sorted(
        k for k in (set(before_snap) | set(after_snap))
        if before_snap.get(k) != after_snap.get(k)
    )
    voice_audio_writes: list[str] = []
    voice_index_writes: list[str] = []
    permitted_voice_count = sum(len(v) for v in derived.spoken_sentences.values())
    has_draw_perm = any(s.startswith("draw ") for s in derived.permitted_cheap)
    has_any_perm = bool(derived.permitted_costly or derived.permitted_cheap)
    any_film_artifact_changed = (
        derived.film_mp4_changed or derived.film_json_changed or derived.sfx_wav_changed
    )

    for rel in changed_paths:
        if rel == "times.jsonl":
            continue
        if rel.startswith("elevenlabs_cache/"):
            errs.append(f"modified kept ElevenLabs cache: {rel}")
            continue
        m_ch_mp4 = re.fullmatch(r"ch(\d+)\.mp4", rel)
        if m_ch_mp4:
            cn = int(m_ch_mp4.group(1))
            if cn not in derived.file_changed:
                errs.append(f"rewrote unchanged output {rel}")
            continue
        if rel == "film.mp4":
            if not derived.film_mp4_changed:
                errs.append("rewrote unchanged output film.mp4")
            continue
        if rel == "film.json":
            if not derived.film_json_changed:
                errs.append("rewrote unchanged output film.json")
            continue
        if rel == "sfx.wav":
            if not derived.sfx_wav_changed:
                errs.append("rewrote unchanged output sfx.wav")
            continue
        if rel.startswith(".cache/"):
            after_entry = after_snap.get(rel)
            if _is_bookkeeping_cache_path(rel, after_entry):
                continue
            if rel.startswith(".cache/voice/"):
                if _is_voice_index_file(rel, after_entry):
                    voice_index_writes.append(rel)
                else:
                    voice_audio_writes.append(rel)
                continue
            if rel.startswith(".cache/drawings/"):
                if not has_draw_perm:
                    errs.append(f"unpermitted drawing cache mutation: {rel}")
                continue
            m_from = re.fullmatch(r"\.cache/ch(\d+)\.from", rel)
            if m_from:
                cn = int(m_from.group(1))
                if cn not in derived.file_changed and cn not in derived.necessary_frames and cn not in derived.sound_changed:
                    errs.append(f"unpermitted chapter pointer mutation: {rel}")
                continue
            if rel == ".cache/film.from" or rel.startswith(".cache/film/"):
                if not any_film_artifact_changed:
                    errs.append(f"unpermitted film cache mutation: {rel}")
                continue
            if rel.startswith((".cache/segments/", ".cache/frames/")):
                if not derived.necessary_frames:
                    errs.append(f"unpermitted frame cache mutation: {rel}")
                continue
            if rel.startswith((".cache/audio/", ".cache/sound/")):
                if not derived.sound_changed:
                    errs.append(f"unpermitted audio cache mutation: {rel}")
                continue
            if rel.startswith(".cache/chapters/") or rel.endswith((".mp4", ".ts", ".m4a", ".npy", ".aac")):
                if not derived.necessary_frames and not derived.sound_changed:
                    errs.append(f"unpermitted chapter/media cache mutation: {rel}")
                continue
            if not has_any_perm:
                errs.append(f"unpermitted cache mutation on no-op: {rel}")
            continue
        # Any other file mutation outside .cache and outputs (e.g. source texts, unexpected files)
        if offline_eleven or True:
            errs.append(f"unexpected file mutation: {rel}")

    if voice_audio_writes:
        if permitted_voice_count == 0:
            errs.append(f"unpermitted voice cache write(s): {voice_audio_writes[:4]}")
        elif len(voice_audio_writes) > permitted_voice_count * max_multiplier:
            errs.append(
                f"voice cache wrote {len(voice_audio_writes)} entries > permitted {permitted_voice_count * max_multiplier} spoken sentences"
            )
    if voice_index_writes:
        if permitted_voice_count == 0:
            errs.append(f"unpermitted voice cache index write(s): {voice_index_writes[:4]}")
        elif len(voice_index_writes) > max(1, permitted_voice_count) * max_multiplier:
            errs.append(
                f"voice cache wrote {len(voice_index_writes)} index files > permitted {max(1, permitted_voice_count) * max_multiplier}"
            )
    return errs


def _create_tool_wrappers(
    wrapper_dir: Path,
    real_ffmpeg: str,
    real_ffprobe: str,
    real_raster: str,
    real_uv: str | None = None,
) -> Path:
    """Create verifier-owned PATH wrappers for ffmpeg and film-raster that log argv/time/frames and exec the real binary."""
    wrapper_dir.mkdir(parents=True, exist_ok=True)
    # Symlink ffprobe and uv so bin/film's `command -v` checks pass without invoking nix develop
    for name, target in (("ffprobe", real_ffprobe), ("uv", real_uv)):
        if target:
            link = wrapper_dir / name
            if not link.exists():
                os.symlink(target, link)

    raster_script = wrapper_dir / "film-raster"
    raster_script.write_text(
        "#!/usr/bin/env bash\n"
        f"REAL={shlex.quote(real_raster)}\n"
        'if [ -n "${VE_WRAPPER_LOG:-}" ]; then\n'
        '  ts="$(date +%s.%N)"\n'
        '  joined=""\n'
        '  for a in "$@"; do\n'
        '    if [ -n "$joined" ]; then joined="${joined}\x1f${a}"; else joined="$a"; fi\n'
        '  done\n'
        '  printf \'%s\\tfilm-raster\\t-\\t-\\t%s\\n\' "$ts" "$joined" >> "$VE_WRAPPER_LOG"\n'
        'fi\n'
        'exec "$REAL" "$@"\n'
    )
    raster_script.chmod(0o755)

    ffmpeg_script = wrapper_dir / "ffmpeg"
    ffmpeg_script.write_text(
        "#!/usr/bin/env bash\n"
        f"REAL={shlex.quote(real_ffmpeg)}\n"
        f"PROBE={shlex.quote(real_ffprobe)}\n"
        'if [ -z "${VE_WRAPPER_LOG:-}" ]; then\n'
        '  exec "$REAL" "$@"\n'
        'fi\n'
        'has_all_copy=0\n'
        'has_non_copy_codec=0\n'
        'prev=""\n'
        'last=""\n'
        'for a in "$@"; do\n'
        '  case "$prev" in\n'
        '    -c|-codec)\n'
        '      if [ "$a" = "copy" ]; then has_all_copy=1; else has_non_copy_codec=1; fi\n'
        '      ;;\n'
        '    -c:*|-codec:*|-vcodec|-acodec)\n'
        '      if [ "$a" != "copy" ]; then has_non_copy_codec=1; fi\n'
        '      ;;\n'
        '  esac\n'
        '  prev="$a"\n'
        '  last="$a"\n'
        'done\n'
        'if [ "$has_all_copy" -eq 1 ] && [ "$has_non_copy_codec" -eq 0 ]; then\n'
        '  ts="$(date +%s.%N)"\n'
        '  joined=""\n'
        '  for a in "$@"; do\n'
        '    if [ -n "$joined" ]; then joined="${joined}\x1f${a}"; else joined="$a"; fi\n'
        '  done\n'
        '  printf \'%s\\tffmpeg\\t-\\t-\\t%s\\n\' "$ts" "$joined" >> "$VE_WRAPPER_LOG"\n'
        '  exec "$REAL" "$@"\n'
        'fi\n'
        'ts="$(date +%s.%N)"\n'
        'tmpout=""\n'
        'if [ "$last" = "-" ] || [[ "$last" == pipe:* ]]; then\n'
        '  tmpout="$(mktemp)"\n'
        '  "$REAL" "$@" | tee "$tmpout"\n'
        '  rc="${PIPESTATUS[0]}"\n'
        '  probe_target="$tmpout"\n'
        'else\n'
        '  "$REAL" "$@"\n'
        '  rc=$?\n'
        '  probe_target="$last"\n'
        'fi\n'
        'nframes="-"\n'
        'apackets="-"\n'
        'if [ "$rc" -eq 0 ] && [ -f "$probe_target" ]; then\n'
        '  while IFS=, read -r stype pkts; do\n'
        '    pkts="${pkts//[^0-9]/}"\n'
        '    if [ "$stype" = "video" ] && [ "$nframes" = "-" ] && [ -n "$pkts" ]; then\n'
        '      nframes="$pkts"\n'
        '    elif [ "$stype" = "audio" ] && [ "$apackets" = "-" ] && [ -n "$pkts" ]; then\n'
        '      apackets="$pkts"\n'
        '    fi\n'
        '  done < <("$PROBE" -v error -count_packets -show_entries stream=codec_type,nb_read_packets -of csv=p=0 "$probe_target" 2>/dev/null)\n'
        'fi\n'
        'if [ -n "$tmpout" ]; then command rm -f "$tmpout"; fi\n'
        'joined=""\n'
        'for a in "$@"; do\n'
        '  if [ -n "$joined" ]; then joined="${joined}\x1f${a}"; else joined="$a"; fi\n'
        'done\n'
        'printf \'%s\\tffmpeg\\t%s\\t%s\\t%s\\n\' "$ts" "$nframes" "$apackets" "$joined" >> "$VE_WRAPPER_LOG"\n'
        'exit $rc\n'
    )
    ffmpeg_script.chmod(0o755)
    return wrapper_dir


_AUDIO_ONLY_FORMATS = frozenset({
    "adts", "aac", "wav", "mp3", "flac", "f32le", "s16le", "s24le", "s32le", "opus", "ogg", "m4a",
})
_VIDEO_ONLY_FORMATS = frozenset({"rawvideo", "image2", "h264", "hevc"})
_CODEC_OPT_RE = re.compile(r"^-(?:c|codec)(?::([vasd])(?::\d+)?)?$")
_CODEC_STREAM_IDX_RE = re.compile(r"^-(?:c|codec):\d+$")


def _classify_ffmpeg_argv(argv: list[str]) -> dict:
    """Classify an ffmpeg command line fail-closed.

    Recognises -vcodec, -acodec, -c/-codec with stream specifiers, implicit encoders,
    plain concat joins, segment muxes, audio copy extracts, and pipes.
    Returns dict with keys: kind ('encode'|'file_join'|'segment_mux'|'audio_copy_extract'|'unknown'),
    is_v, is_a, out_is_adts, reason.
    """
    if not argv:
        return {"kind": "unknown", "is_v": False, "is_a": False, "out_is_adts": False, "reason": "empty argv"}

    # Locate last -i to separate input options from output options
    last_i = -1
    inputs: list[str] = []
    in_formats: list[str] = []
    out_formats: list[str] = []
    maps: list[str] = []
    global_codec: str | None = None
    v_codecs: list[str] = []
    a_codecs: list[str] = []
    unknown_stream_codecs: list[str] = []
    has_vn = False
    has_an = False
    has_filter = False
    has_null_out = False

    for idx, tok in enumerate(argv):
        if tok == "-i" and idx + 1 < len(argv):
            last_i = idx + 1
            inputs.append(argv[idx + 1])

    if not inputs:
        return {"kind": "unknown", "is_v": False, "is_a": False, "out_is_adts": False, "reason": "no -i input"}

    i = 0
    while i < len(argv):
        tok = argv[i]
        nxt = argv[i + 1] if i + 1 < len(argv) else ""
        is_output_side = i > last_i
        if tok == "-f" and i + 1 < len(argv):
            if is_output_side:
                out_formats.append(nxt.lower())
                if nxt.lower() in ("null", "framemd5", "md5", "hash"):
                    has_null_out = True
            else:
                in_formats.append(nxt.lower())
            i += 2
            continue
        if tok == "-map" and i + 1 < len(argv):
            maps.append(nxt)
            i += 2
            continue
        if tok == "-vn":
            has_vn = True
            i += 1
            continue
        if tok == "-an":
            has_an = True
            i += 1
            continue
        if tok in ("-vf", "-af", "-filter_complex", "-filter:v", "-filter:a"):
            has_filter = True
            i += 2
            continue
        if tok == "-vcodec" and i + 1 < len(argv):
            if is_output_side:
                v_codecs.append(nxt.lower())
            i += 2
            continue
        if tok == "-acodec" and i + 1 < len(argv):
            if is_output_side:
                a_codecs.append(nxt.lower())
            i += 2
            continue
        m_c = _CODEC_OPT_RE.match(tok)
        if m_c and i + 1 < len(argv):
            if is_output_side:
                stype = m_c.group(1)
                val = nxt.lower()
                if stype is None:
                    global_codec = val
                elif stype == "v":
                    v_codecs.append(val)
                elif stype == "a":
                    a_codecs.append(val)
            i += 2
            continue
        if _CODEC_STREAM_IDX_RE.match(tok) and i + 1 < len(argv):
            if is_output_side and nxt.lower() != "copy":
                unknown_stream_codecs.append(f"{tok}={nxt}")
            i += 2
            continue
        i += 1

    if has_null_out or has_filter:
        return {
            "kind": "unknown", "is_v": False, "is_a": False, "out_is_adts": False,
            "reason": "unrecognized filter or null/hash output in render",
        }

    out_target = argv[-1]
    out_ext = Path(out_target).suffix.lower().lstrip(".") if out_target not in ("-", "") and not out_target.startswith("pipe:") else ""
    out_is_adts = ("adts" in out_formats) or (out_ext == "aac")

    # Determine whether inputs / maps / output format restrict to audio-only or video-only
    all_in_audio_only = bool(in_formats) and all(
        f in _AUDIO_ONLY_FORMATS or (f == "lavfi" and any("anullsrc" in inp or "sine" in inp for inp in inputs))
        for f in in_formats
    )
    all_in_video_only = bool(in_formats) and all(f in _VIDEO_ONLY_FORMATS for f in in_formats)
    out_audio_only = bool(out_formats) and all(f in _AUDIO_ONLY_FORMATS for f in out_formats)
    if not out_formats and out_ext in _AUDIO_ONLY_FORMATS:
        out_audio_only = True
    out_video_only = bool(out_formats) and all(f in _VIDEO_ONLY_FORMATS for f in out_formats)
    maps_only_v = bool(maps) and all(":v" in m for m in maps)
    maps_only_a = bool(maps) and all(":a" in m for m in maps)

    # Video encoding detection (explicit or implicit)
    if v_codecs:
        is_v = any(c != "copy" for c in v_codecs)
    elif global_codec is not None:
        is_v = (global_codec != "copy") and not (has_vn or all_in_audio_only or out_audio_only or maps_only_a)
    else:
        is_v = not (has_vn or all_in_audio_only or out_audio_only or maps_only_a)

    # Audio encoding detection (explicit or implicit)
    if a_codecs:
        is_a = any(c != "copy" for c in a_codecs)
    elif global_codec is not None:
        is_a = (global_codec != "copy") and not (has_an or all_in_video_only or out_video_only or maps_only_v)
    else:
        is_a = not (has_an or all_in_video_only or out_video_only or maps_only_v)

    if unknown_stream_codecs:
        # Non-copy codec on numeric stream specifier (e.g. -c:0 libx264): cannot be sure if v or a -> fail closed
        return {
            "kind": "unknown", "is_v": False, "is_a": False, "out_is_adts": out_is_adts,
            "reason": f"ambiguous stream codec specifier {unknown_stream_codecs}",
        }

    if is_v or is_a:
        return {"kind": "encode", "is_v": is_v, "is_a": is_a, "out_is_adts": out_is_adts, "reason": "ok"}

    # Stream-copy operations: classify into segment_mux, file_join, or audio_copy_extract
    has_concat_fmt = "concat" in in_formats
    has_concat_proto = any(inp.startswith("concat:") for inp in inputs)
    if has_concat_proto and ("mpegts" in in_formats) and maps_only_v and len(inputs) == 1:
        return {"kind": "segment_mux", "is_v": False, "is_a": False, "out_is_adts": False, "reason": "ok"}
    if has_concat_fmt or has_concat_proto or len(inputs) >= 2:
        return {"kind": "file_join", "is_v": False, "is_a": False, "out_is_adts": False, "reason": "ok"}
    if len(inputs) == 1 and (maps_only_a or out_is_adts):
        return {"kind": "audio_copy_extract", "is_v": False, "is_a": False, "out_is_adts": out_is_adts, "reason": "ok"}
    return {
        "kind": "unknown", "is_v": False, "is_a": False, "out_is_adts": False,
        "reason": f"unclassifiable stream-copy ffmpeg call: {' '.join(argv[:12])}",
    }


def _parse_wrapper_log(log_path: Path, seam_blocked: bool = False) -> WrapperSummary:
    """Summarize logged invocations from verifier-owned ffmpeg and film-raster wrappers (fail closed)."""
    if not log_path.is_file():
        return WrapperSummary(
            seam_blocked=seam_blocked,
            parse_errors=(f"missing wrapper log: {log_path}",),
        )
    raster = 0
    v_enc = 0
    v_frames = 0
    a_enc = 0
    a_packets = 0
    f_join = 0
    seg_mux = 0
    aud_ext = 0
    tot_ffmpeg = 0
    unclassifiable: list[str] = []
    unmeasured: list[str] = []
    parse_errors: list[str] = []

    for lineno, line in enumerate(log_path.read_text(errors="replace").splitlines(), 1):
        if not line:
            continue
        parts = line.split("\t", 4)
        if len(parts) != 5:
            parse_errors.append(f"malformed wrapper log line {lineno}: expected 5 fields")
            continue
        ts_str, tool, frames_str, apackets_str, raw_argv = parts
        try:
            float(ts_str)
        except ValueError:
            parse_errors.append(f"malformed wrapper log line {lineno}: invalid timestamp {ts_str!r}")
            continue
        argv = raw_argv.split("\x1f") if raw_argv else []
        if tool == "film-raster":
            raster += 1
            continue
        if tool != "ffmpeg":
            parse_errors.append(f"malformed wrapper log line {lineno}: unknown tool {tool!r}")
            continue
        tot_ffmpeg += 1
        cls = _classify_ffmpeg_argv(argv)
        kind = cls["kind"]
        if kind == "unknown":
            unclassifiable.append(cls["reason"])
            continue
        if kind == "encode":
            if cls["is_v"]:
                v_enc += 1
                if frames_str.isdigit():
                    v_frames += int(frames_str)
                else:
                    unmeasured.append(f"unmeasured video encode (line {lineno}): {' '.join(argv[:10])}")
            if cls["is_a"]:
                a_enc += 1
                if apackets_str.isdigit():
                    raw_pkts = int(apackets_str)
                    overhead = 2 if cls["out_is_adts"] else 1
                    a_packets += max(1, raw_pkts - overhead)
                else:
                    unmeasured.append(f"unmeasured audio encode (line {lineno}): {' '.join(argv[:10])}")
        elif kind == "segment_mux":
            seg_mux += 1
        elif kind == "file_join":
            f_join += 1
        elif kind == "audio_copy_extract":
            aud_ext += 1

    return WrapperSummary(
        raster_invocations=raster,
        video_encode_invocations=v_enc,
        video_encoded_frames=v_frames,
        audio_encode_invocations=a_enc,
        audio_encoded_packets=a_packets,
        file_join_invocations=f_join,
        segment_mux_invocations=seg_mux,
        audio_copy_extract_invocations=aud_ext,
        total_ffmpeg_invocations=tot_ffmpeg,
        seam_blocked=seam_blocked,
        unclassifiable_calls=tuple(unclassifiable),
        unmeasured_encodes=tuple(unmeasured),
        parse_errors=tuple(parse_errors),
    )


def _combine_wrapper_summaries(a: WrapperSummary, b: WrapperSummary) -> WrapperSummary:
    """Combine wrapper summaries from two concurrent render processes."""
    return WrapperSummary(
        raster_invocations=a.raster_invocations + b.raster_invocations,
        video_encode_invocations=a.video_encode_invocations + b.video_encode_invocations,
        video_encoded_frames=a.video_encoded_frames + b.video_encoded_frames,
        audio_encode_invocations=a.audio_encode_invocations + b.audio_encode_invocations,
        audio_encoded_packets=a.audio_encoded_packets + b.audio_encoded_packets,
        file_join_invocations=a.file_join_invocations + b.file_join_invocations,
        segment_mux_invocations=a.segment_mux_invocations + b.segment_mux_invocations,
        audio_copy_extract_invocations=a.audio_copy_extract_invocations + b.audio_copy_extract_invocations,
        total_ffmpeg_invocations=a.total_ffmpeg_invocations + b.total_ffmpeg_invocations,
        seam_blocked=a.seam_blocked or b.seam_blocked,
        unclassifiable_calls=a.unclassifiable_calls + b.unclassifiable_calls,
        unmeasured_encodes=a.unmeasured_encodes + b.unmeasured_encodes,
        parse_errors=a.parse_errors + b.parse_errors,
    )


def _check_wrapper_evidence(
    ws: WrapperSummary,
    derived: DerivedPermission,
    records: list[dict],
    max_multiplier: int = 1,
) -> tuple[list[str], list[str], list[str]]:
    """Compare observed ffmpeg/film-raster wrapper counts against derived permission and logged steps.

    Returns (shared_errs, chapter_only_errs, sentence_errs).
    """
    ch_errs: list[str] = []
    ch_only_errs: list[str] = []
    s_errs: list[str] = []
    if ws.seam_blocked:
        ch_errs.append("checkout .cache/tools shadows PATH wrappers (bin/film:11 seam)")
    for pe in ws.parse_errors:
        ch_errs.append(f"wrapper log error: {pe}")
    for uc in ws.unclassifiable_calls:
        ch_errs.append(f"unclassifiable ffmpeg call: {uc}")
    for um in ws.unmeasured_encodes:
        ch_errs.append(f"unmeasured ffmpeg encode: {um}")

    non_cached_steps = {
        r.get("step", "") for r in records
        if r.get("step") and r.get("cached") is not True
    }
    has_frames_step = any(s.endswith(" frames") for s in non_cached_steps)
    has_audio_step = any(s.endswith(" audio") for s in non_cached_steps)
    has_join_step = any(s.endswith(" file") or s == "film" for s in non_cached_steps)

    if not derived.necessary_frames:
        if ws.raster_invocations > 0:
            ch_errs.append(f"film-raster invoked {ws.raster_invocations} times when 0 frames permitted")
        if ws.video_encode_invocations > 0:
            ch_errs.append(f"ffmpeg video encode invoked {ws.video_encode_invocations} times when 0 frames permitted")
        if ws.segment_mux_invocations > 0:
            ch_errs.append(f"ffmpeg segment mux invoked {ws.segment_mux_invocations} times when 0 frames permitted")
    else:
        if (ws.raster_invocations > 0 or ws.video_encode_invocations > 0 or ws.segment_mux_invocations > 0) and not has_frames_step:
            ch_errs.append("hidden frame raster/encode occurred without non-cached chN frames record")
        ch_max_frames = sum(derived.chapter_total_frames.get(n, 0) for n in derived.necessary_frames) * max_multiplier
        ch_max_rasters = sum(1 + (derived.chapter_total_frames.get(n, 0) // 60) for n in derived.necessary_frames) * max_multiplier
        sent_max_frames = 0
        sent_max_rasters = 0
        reported_frames = 0
        have_reported = False
        by_step_list: dict[str, list[dict]] = {}
        for r in records:
            st = r.get("step", "")
            if st and r.get("cached") is not True:
                by_step_list.setdefault(st, []).append(r)
        for n, nec in derived.necessary_frames.items():
            recs_n = by_step_list.get(f"ch{n} frames", [])
            n_ranges_per_run = max(1, len(derived.frame_runs.get(n, [])))
            valid_recs = 0
            for rec in recs_n:
                raw_r = rec.get("frame_ranges")
                if raw_r is None:
                    raw_r = rec.get("segments")
                parsed_r, err = _validate_frame_ranges_record(raw_r, derived.chapter_total_frames.get(n, 0))
                if err is None and parsed_r is not None:
                    reported_frames += sum(hi - lo for lo, hi in parsed_r)
                    n_ranges_per_run = max(n_ranges_per_run, len(parsed_r)) if valid_recs else len(parsed_r)
                    valid_recs += 1
                    have_reported = True
            total = derived.chapter_total_frames.get(n, 0)
            sent_max_frames += min(total, len(nec) + (MAX_UNIT_FRAMES - 1) * n_ranges_per_run) * max_multiplier
            sent_max_rasters += (n_ranges_per_run + (len(nec) // 60)) * max_multiplier
        if ws.raster_invocations > ch_max_rasters:
            ch_only_errs.append(
                f"film-raster invoked {ws.raster_invocations} times > chapter max {ch_max_rasters}"
            )
        if ws.raster_invocations > sent_max_rasters:
            s_errs.append(
                f"film-raster invoked {ws.raster_invocations} times > permitted {sent_max_rasters}"
            )
        if ws.video_encoded_frames > ch_max_frames:
            ch_errs.append(
                f"ffmpeg encoded {ws.video_encoded_frames} frames > chapter max {ch_max_frames}"
            )
        if ws.video_encoded_frames > sent_max_frames:
            s_errs.append(
                f"ffmpeg encoded {ws.video_encoded_frames} frames > permitted {sent_max_frames}"
            )
        if have_reported and ws.video_encoded_frames > reported_frames:
            s_errs.append(
                f"ffmpeg encoded {ws.video_encoded_frames} frames > reported frame_ranges {reported_frames}"
            )
        if ws.segment_mux_invocations > len(derived.necessary_frames) * max_multiplier:
            ch_errs.append(
                f"ffmpeg segment mux invoked {ws.segment_mux_invocations} times > permitted {len(derived.necessary_frames) * max_multiplier}"
            )

    if not derived.sound_changed:
        if ws.audio_encode_invocations > 0 or ws.audio_encoded_packets > 0:
            ch_errs.append(
                f"ffmpeg audio encode invoked {ws.audio_encode_invocations} times "
                f"({ws.audio_encoded_packets} packets) when 0 chapters permitted"
            )
    else:
        permitted_audio_packets = sum(
            derived.chapter_audio_packets.get(n, 0) for n in derived.sound_changed
        ) * max_multiplier
        if permitted_audio_packets > 0 and ws.audio_encoded_packets > permitted_audio_packets:
            ch_errs.append(
                f"ffmpeg encoded {ws.audio_encoded_packets} audio packets > permitted {permitted_audio_packets}"
            )
    if ws.audio_encode_invocations > 0 and not has_audio_step:
        ch_errs.append("hidden audio encode occurred without non-cached chN audio record")

    max_joins = (len(derived.file_changed) + (1 if derived.film_mp4_changed else 0)) * max_multiplier
    if ws.file_join_invocations > max_joins:
        ch_errs.append(
            f"ffmpeg join invoked {ws.file_join_invocations} times > permitted {max_joins}"
        )
    if ws.file_join_invocations > 0 and not has_join_step:
        ch_errs.append("hidden mp4 join occurred without non-cached chN file/film record")
    if ws.audio_copy_extract_invocations > 0:
        if max_joins == 0:
            ch_errs.append(
                f"ffmpeg audio copy extract invoked {ws.audio_copy_extract_invocations} times when 0 joins permitted"
            )
        elif not has_join_step:
            ch_errs.append("hidden audio copy extract occurred without non-cached chN file/film record")
    return ch_errs, ch_only_errs, s_errs


def _apply_evidence_errors(
    r_ch_min: bool,
    r_sent_min: bool,
    r_sent_reason: str,
    shared_errs: list[str],
    ch_only_errs: list[str],
    s_errs: list[str],
) -> tuple[bool, bool, list[str], list[str]]:
    """Apply shared, chapter-only, and sentence-only evidence errors to minimality verdicts.

    Returns (ch_min, sent_min, new_ev_fails, sent_reason_bits).
    """
    new_ev_fails: list[str] = []
    if shared_errs:
        r_ch_min = False
        r_sent_min = False
        new_ev_fails.extend(shared_errs)
    if ch_only_errs:
        r_ch_min = False
        new_ev_fails.extend(ch_only_errs)
    if s_errs:
        r_sent_min = False
        new_ev_fails.extend(s_errs)
    sent_bits: list[str] = []
    if not r_sent_min:
        if r_sent_reason and r_sent_reason != "ok":
            sent_bits.append(r_sent_reason)
        sent_bits.extend(shared_errs)
        sent_bits.extend(s_errs)
    return r_ch_min, r_sent_min, new_ev_fails, sent_bits


def _first_byte_diff(a: Path, b: Path) -> str | None:
    ba, bb = a.read_bytes(), b.read_bytes()
    if ba == bb:
        return None
    limit = min(len(ba), len(bb))
    for i in range(limit):
        if ba[i] != bb[i]:
            return f"byte {i}: inc=0x{ba[i]:02x} != clean=0x{bb[i]:02x} (sizes {len(ba)} vs {len(bb)})"
    return f"length mismatch: inc={len(ba)} != clean={len(bb)}"


KOKORO_MODEL_DIRS = (
    "models--hexgrad--Kokoro-82M",
    "models--onnx-community--Kokoro-82M-v1.0-ONNX-timestamped",
)


def _host_hf_hub_dir() -> Path:
    """Locate the host's HuggingFace hub cache containing read-only Kokoro model weights."""
    if raw := os.environ.get("HF_HUB_CACHE"):
        return Path(raw)
    if raw := os.environ.get("HF_HOME"):
        return Path(raw) / "hub"
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return base / "huggingface" / "hub"


def _make_isolated_env(env_root: Path) -> dict[str, str]:
    """Create isolated HOME and XDG directories with only read-only Kokoro weights symlinked.

    Uses short directory names so AF_UNIX voice-pool socket paths stay well under 108 bytes.
    """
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
    env = {
        "HOME": str(home),
        "XDG_CACHE_HOME": str(cache),
        "XDG_CONFIG_HOME": str(config),
        "XDG_DATA_HOME": str(data),
        "XDG_STATE_HOME": str(state),
        "HF_HUB_CACHE": str(hf_hub),
        "HF_HUB_OFFLINE": "1",
        "UV_OFFLINE": "1",
    }
    return env


def _cleanup_isolated_env(env_root: Path) -> None:
    """Signal any isolated voice pool started under env_root to exit by unlinking its Unix socket."""
    voice_dir = env_root / "c" / "visually-explain" / "voice"
    if voice_dir.is_dir():
        for sock in voice_dir.glob("pool-*.sock"):
            try:
                sock.unlink(missing_ok=True)
            except OSError:
                pass


def _opaque_dir(parent: Path) -> Path:
    """Return an opaque random folder path so tools cannot guess scenario IDs or build roles."""
    parent.mkdir(parents=True, exist_ok=True)
    return parent / f"d_{secrets.token_hex(6)}"


class _RefusingProxy:
    """Verifier-owned localhost HTTP/HTTPS proxy that records and refuses EVERY attempted connection."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self._lock = threading.Lock()
        self._server: socketserver.ThreadingTCPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def __enter__(self) -> "_RefusingProxy":
        outer = self

        class _Handler(socketserver.BaseRequestHandler):
            def handle(self) -> None:
                self.request.settimeout(2.0)
                try:
                    raw = self.request.recv(1024)
                except OSError:
                    raw = b""
                first = raw.split(b"\r\n", 1)[0].decode("utf-8", errors="replace").strip() or "(empty)"
                with outer._lock:
                    outer.calls.append(first)
                try:
                    self.request.sendall(
                        b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                    )
                except OSError:
                    pass

        class _TCPServer(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._server = _TCPServer(("127.0.0.1", 0), _Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5.0)

    def env(self) -> dict[str, str]:
        """Environment with dummy ElevenLabs key + localhost refusing proxy for all HTTP/HTTPS."""
        url = f"http://127.0.0.1:{self.port}"
        return {
            "ELEVENLABS_API_KEY": "dummy-verifier-key-never-call",
            "PAPERSHOP_SECRETS": "/nonexistent/no-elevenlabs-secrets.json",
            "HTTPS_PROXY": url,
            "https_proxy": url,
            "HTTP_PROXY": url,
            "http_proxy": url,
            "NO_PROXY": "",
            "no_proxy": "",
        }


_UNSHARE_NET_CACHED: bool | None = None

_NETNS_PROXY_RUNNER = r"""
import fcntl
import os
import socket
import socketserver
import struct
import subprocess
import sys
import threading
from pathlib import Path

log_path = Path(sys.argv[1])
sep = sys.argv.index("--")
cmd = sys.argv[sep + 1:]

# Bring up loopback inside isolated network namespace (zero external interfaces exist)
SIOCGIFFLAGS = 0x8913
SIOCSIFFLAGS = 0x8914
IFF_UP = 0x1
try:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    res = fcntl.ioctl(sock.fileno(), SIOCGIFFLAGS, struct.pack("16sH14s", b"lo", 0, b""))
    flags = struct.unpack("16sH14s", res)[1]
    fcntl.ioctl(sock.fileno(), SIOCSIFFLAGS, struct.pack("16sH14s", b"lo", flags | IFF_UP, b""))
    sock.close()
except OSError:
    pass

lock = threading.Lock()


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(2.0)
        try:
            raw = self.request.recv(1024)
        except OSError:
            raw = b""
        first = raw.split(b"\r\n", 1)[0].decode("utf-8", errors="replace").strip() or "(empty)"
        with lock:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(first + "\n")
        try:
            self.request.sendall(
                b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            )
        except OSError:
            pass


class _TCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


server = _TCPServer(("127.0.0.1", 0), _Handler)
port = server.server_address[1]
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()

url = f"http://127.0.0.1:{port}"
env = dict(os.environ)
env.update({
    "ELEVENLABS_API_KEY": "dummy-verifier-key-never-call",
    "PAPERSHOP_SECRETS": "/nonexistent/no-elevenlabs-secrets.json",
    "HTTPS_PROXY": url,
    "https_proxy": url,
    "HTTP_PROXY": url,
    "http_proxy": url,
    "NO_PROXY": "",
    "no_proxy": "",
})
try:
    proc = subprocess.run(cmd, env=env)
    rc = proc.returncode
finally:
    server.shutdown()
    server.server_close()
    thread.join(timeout=5.0)
sys.exit(rc)
"""


def _unshare_net_available() -> bool:
    """Return True if `unshare --user --map-root-user --net` is usable on this host."""
    global _UNSHARE_NET_CACHED
    if _UNSHARE_NET_CACHED is not None:
        return _UNSHARE_NET_CACHED
    if not shutil.which("unshare"):
        _UNSHARE_NET_CACHED = False
        return False
    try:
        r = subprocess.run(
            ["unshare", "--user", "--map-root-user", "--net", "true"],
            capture_output=True, timeout=10,
        )
        _UNSHARE_NET_CACHED = (r.returncode == 0)
    except (OSError, subprocess.SubprocessError):
        _UNSHARE_NET_CACHED = False
    return _UNSHARE_NET_CACHED


def _wrap_cmd_netns_proxy(cmd: list[str], proxy_log: Path) -> list[str]:
    """Wrap `cmd` in `unshare --user --map-root-user --net` with an in-namespace refusing proxy."""
    return [
        "unshare", "--user", "--map-root-user", "--net",
        sys.executable, "-c", _NETNS_PROXY_RUNNER, str(proxy_log), "--", *cmd,
    ]


def _copy_tool_checkout(src_checkout: Path, dst_checkout: Path) -> Path:
    """Create a complete git-worktree-style snapshot of the tool checkout without touching the original.

    Copies the entire repository tree (excluding .git, .cache, .venv, __pycache__, *.pyc, and
    visually-explain/incremental) so flake/script/helper files outside visually-explain/ are intact.
    Intentionally does NOT link .cache/tools so bin/film:11 does not shadow PATH wrappers.
    """
    src_checkout = src_checkout.resolve()
    dst_checkout = dst_checkout.resolve()
    if dst_checkout.exists():
        shutil.rmtree(dst_checkout)

    def _ignore(dirpath: str, names: list[str]) -> set[str]:
        p = Path(dirpath)
        ignored = {n for n in names if n in (".git", ".cache", ".venv", "__pycache__") or n.endswith(".pyc")}
        if p == src_checkout / "visually-explain" and "incremental" in names:
            ignored.add("incremental")
        return ignored

    shutil.copytree(src_checkout, dst_checkout, ignore=_ignore, symlinks=True)
    return dst_checkout


class ToolRunner:
    """Invokes `visually-explain/bin/film`, `ffmpeg`, and `ffprobe` for a given checkout."""

    def __init__(self, checkout: Path, env_override: dict[str, str] | None = None,
                 env_unset: set[str] | None = None, wrapper_dir: Path | None = None,
                 nix_wrap: bool = False):
        self.checkout = checkout.resolve()
        self.bin_film = self.checkout / "visually-explain" / "bin" / "film"
        if not self.bin_film.is_file():
            raise FileNotFoundError(f"no film binary at {self.bin_film}")
        self.env_override = dict(env_override or {})
        self.nix_wrap = bool(nix_wrap and (self.checkout / "flake.nix").is_file() and shutil.which("nix"))
        own_venv = self.checkout / "visually-explain" / ".venv"
        fallback_venv = DEFAULT_TOOL / "visually-explain" / ".venv"
        if not own_venv.exists() and fallback_venv.exists() and "UV_PROJECT_ENVIRONMENT" not in self.env_override:
            self.env_override["UV_PROJECT_ENVIRONMENT"] = str(fallback_venv.resolve())
            self.env_override.setdefault("UV_OFFLINE", "1")
        self.env_unset = set(env_unset or ())
        self._ffmpeg = self._find_tool("ffmpeg")
        self._ffprobe = self._find_tool("ffprobe")
        self._raster = self._find_tool("film-raster")
        self._uv = shutil.which("uv")
        self._inspect_ok: bool | None = None
        self.wrapper_seam_blocked = (
            (self.checkout / ".cache" / "tools" / "film-raster" / "bin" / "film-raster").is_file()
            or (self.checkout / ".cache" / "tools" / "ffmpeg-bin" / "bin" / "ffmpeg").is_file()
        )
        self._wrapper_dir: Path | None = None
        if wrapper_dir is not None and len(self._ffmpeg) == 1 and len(self._ffprobe) == 1 and len(self._raster) == 1:
            self._wrapper_dir = _create_tool_wrappers(
                wrapper_dir, self._ffmpeg[0], self._ffprobe[0], self._raster[0], self._uv,
            )

    def _find_tool(self, name: str) -> list[str]:
        found = shutil.which(name)
        if found:
            return [found]
        sub = "film-raster" if name == "film-raster" else "ffmpeg-bin"
        local = self.checkout / ".cache" / "tools" / sub / "bin" / name
        if local.is_file():
            return [str(local)]
        return ["nix", "--extra-experimental-features", "nix-command flakes",
                "develop", f"{self.checkout}#visually-explain", "-c", name]

    def _env(self, extra: dict[str, str] | None = None,
             unset: set[str] | None = None, use_wrappers: bool = False) -> dict[str, str]:
        env = dict(os.environ)
        for k in self.env_unset | set(unset or ()):
            env.pop(k, None)
        env.update(self.env_override)
        if extra:
            env.update(extra)
        if use_wrappers and self._wrapper_dir is not None:
            env["PATH"] = f"{self._wrapper_dir}:{env.get('PATH', '')}"
        return env

    def _render_cmd(self, film_dir: Path, extra_args: list[str] | None = None) -> list[str]:
        base_cmd = [str(self.bin_film), "render", str(film_dir), *(extra_args or [])]
        if self.nix_wrap:
            if self._wrapper_dir is not None:
                return [
                    "nix", "--extra-experimental-features", "nix-command flakes",
                    "develop", f"{self.checkout}#visually-explain", "-c",
                    "bash", "-c", 'export PATH="$1:$PATH"; shift; exec "$@"', "_",
                    str(self._wrapper_dir), *base_cmd,
                ]
            return [
                "nix", "--extra-experimental-features", "nix-command flakes",
                "develop", f"{self.checkout}#visually-explain", "-c", *base_cmd,
            ]
        return base_cmd

    def render_observed(
        self,
        film_dir: Path,
        extra_args: list[str] | None = None,
        extra_env: dict[str, str] | None = None,
        unset_env: set[str] | None = None,
        timeout: int = 600,
        wrapper_log: Path | None = None,
        allow_nonzero: bool = False,
        netns_proxy_log: Path | None = None,
        wait_load_gate: float | None = None,
        wait_label: str = "",
    ) -> RenderEvidence:
        """Run `bin/film render` in its own process group with snapshots, wrappers, CPU, load, and stray-proc check."""
        before_snap = _full_folder_snapshot(film_dir)
        before_size, before_sha = _times_jsonl_prefix(film_dir)
        run_env_extra = dict(extra_env or {})
        tmp_log_ctx = None
        if wrapper_log is None:
            tmp_log_ctx = tempfile.TemporaryDirectory(prefix="ve-wlog-")
            wrapper_log = Path(tmp_log_ctx.name) / "wrapper.log"
        else:
            wrapper_log.parent.mkdir(parents=True, exist_ok=True)
        # Pre-create empty log so genuine no-ops have a valid 0-byte log while missing/deleted logs fail closed
        wrapper_log.write_text("")
        run_env_extra["VE_WRAPPER_LOG"] = str(wrapper_log)
        cmd = self._render_cmd(film_dir, extra_args)
        if netns_proxy_log is not None:
            cmd = _wrap_cmd_netns_proxy(cmd, netns_proxy_log)
        try:
            if wait_load_gate is not None:
                start_load1 = _wait_for_self_cooldown(wait_load_gate, label=wait_label)
            else:
                start_load1 = os.getloadavg()[0]
            t0 = time.monotonic()
            p = subprocess.Popen(
                cmd,
                cwd=str(self.checkout),
                env=self._env(run_env_extra, unset_env, use_wrappers=True),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            pgid = p.pid
            try:
                stdout, stderr, cpu_secs = _communicate_with_rusage(p, timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                p.communicate()
                raise
            elapsed = time.monotonic() - t0
            proc = subprocess.CompletedProcess(cmd, p.returncode, stdout, stderr)
            # Snapshot delivered outputs immediately on exit & check for surviving processes in pgid
            immediate_out_snap = _delivered_outputs_snapshot(film_dir)
            stray_procs = _stray_pgrp_processes(pgid)
            if proc.returncode != 0 and not allow_nonzero:
                for spid, _ in stray_procs:
                    try:
                        os.kill(spid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                raise RuntimeError(
                    f"render failed ({proc.returncode}) for {film_dir}:\n"
                    f"stdout: {proc.stdout[-800:]}\nstderr: {proc.stderr[-800:]}"
                )
            times_ok, new_records = _check_times_append_only(film_dir, before_size, before_sha)
            after_snap = _full_folder_snapshot(film_dir)
            ws = _parse_wrapper_log(wrapper_log, seam_blocked=self.wrapper_seam_blocked)
        finally:
            if tmp_log_ctx is not None:
                tmp_log_ctx.cleanup()
        return RenderEvidence(
            wall_seconds=elapsed,
            cpu_seconds=cpu_secs,
            start_load1=start_load1,
            pgid=pgid,
            stray_procs=stray_procs,
            immediate_out_snap=immediate_out_snap,
            proc=proc,
            records=new_records,
            times_append_ok=times_ok,
            before_full_snap=before_snap,
            after_full_snap=after_snap,
            wrapper=ws,
        )

    def render_concurrent_observed(
        self,
        film_dir: Path,
        extra_args: list[str] | None = None,
        extra_env: dict[str, str] | None = None,
        unset_env: set[str] | None = None,
        timeout: int = 600,
        wait_load_gate: float | None = None,
        wait_label: str = "",
    ) -> tuple[RenderEvidence, int, int, tuple[int, int]]:
        """Run two `bin/film render` processes simultaneously on `film_dir` with full common observation."""
        before_snap = _full_folder_snapshot(film_dir)
        before_size, before_sha = _times_jsonl_prefix(film_dir)
        cmd = self._render_cmd(film_dir, extra_args)
        with tempfile.TemporaryDirectory(prefix="ve-cwlog-") as td:
            wlog1 = Path(td) / "w1.log"
            wlog2 = Path(td) / "w2.log"
            wlog1.write_text("")
            wlog2.write_text("")
            env1 = self._env({**(extra_env or {}), "VE_WRAPPER_LOG": str(wlog1)}, unset_env, use_wrappers=True)
            env2 = self._env({**(extra_env or {}), "VE_WRAPPER_LOG": str(wlog2)}, unset_env, use_wrappers=True)
            if wait_load_gate is not None:
                start_load1 = _wait_for_self_cooldown(wait_load_gate, label=wait_label)
            else:
                start_load1 = os.getloadavg()[0]
            t0 = time.monotonic()
            p1 = subprocess.Popen(
                cmd, cwd=str(self.checkout), env=env1,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
            )
            p2 = subprocess.Popen(
                cmd, cwd=str(self.checkout), env=env2,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
            )
            out1 = err1 = out2 = err2 = ""
            cpu1 = cpu2 = 0.0
            t_err: list[BaseException] = []

            def _comm(proc_obj: subprocess.Popen, slot: int) -> None:
                nonlocal out1, err1, out2, err2, cpu1, cpu2
                try:
                    o, e, c = _communicate_with_rusage(proc_obj, timeout=timeout)
                    if slot == 1:
                        out1, err1, cpu1 = o, e, c
                    else:
                        out2, err2, cpu2 = o, e, c
                except BaseException as exc:
                    t_err.append(exc)

            th1 = threading.Thread(target=_comm, args=(p1, 1), daemon=True)
            th2 = threading.Thread(target=_comm, args=(p2, 2), daemon=True)
            th1.start()
            th2.start()
            th1.join(timeout=timeout + 10)
            th2.join(timeout=timeout + 10)
            if t_err or th1.is_alive() or th2.is_alive():
                for pg in (p1.pid, p2.pid):
                    try:
                        os.killpg(pg, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                p1.wait(timeout=10)
                p2.wait(timeout=10)
                if t_err:
                    raise t_err[0]
                raise subprocess.TimeoutExpired(cmd, timeout)
            elapsed = time.monotonic() - t0
            cpu_secs = cpu1 + cpu2
            immediate_out_snap = _delivered_outputs_snapshot(film_dir)
            strays = _stray_pgrp_processes(p1.pid) + _stray_pgrp_processes(p2.pid)
            times_ok, new_records = _check_times_append_only(film_dir, before_size, before_sha)
            after_snap = _full_folder_snapshot(film_dir)
            ws1 = _parse_wrapper_log(wlog1, seam_blocked=self.wrapper_seam_blocked)
            ws2 = _parse_wrapper_log(wlog2, seam_blocked=self.wrapper_seam_blocked)
            ws = _combine_wrapper_summaries(ws1, ws2)
            comb_rc = 0 if (p1.returncode == 0 and p2.returncode == 0) else (p1.returncode or p2.returncode)
            proc = subprocess.CompletedProcess(cmd, comb_rc, out1 + out2, err1 + err2)
            ev = RenderEvidence(
                wall_seconds=elapsed,
                cpu_seconds=cpu_secs,
                start_load1=start_load1,
                pgid=p1.pid,
                stray_procs=strays,
                immediate_out_snap=immediate_out_snap,
                proc=proc,
                records=new_records,
                times_append_ok=times_ok,
                before_full_snap=before_snap,
                after_full_snap=after_snap,
                wrapper=ws,
            )
            return ev, p1.returncode, p2.returncode, (p1.pid, p2.pid)

    def render_and_kill_mid_build(
        self,
        film_dir: Path,
        extra_args: list[str] | None = None,
        extra_env: dict[str, str] | None = None,
        unset_env: set[str] | None = None,
        wait_timeout: float = 120.0,
    ) -> tuple[bool, str]:
        """Start `bin/film render`, wait for the first wrapper-log line, SIGKILL the process group,
        and require that the process actually died of SIGKILL.
        """
        cmd = self._render_cmd(film_dir, extra_args)
        with tempfile.TemporaryDirectory(prefix="ve-kill-wlog-") as td:
            wlog = Path(td) / "kill.log"
            wlog.write_text("")
            env = self._env({**(extra_env or {}), "VE_WRAPPER_LOG": str(wlog)}, unset_env, use_wrappers=True)
            kp = subprocess.Popen(
                cmd,
                cwd=str(self.checkout),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            deadline = time.monotonic() + wait_timeout
            saw_line = False
            while time.monotonic() < deadline:
                if wlog.is_file() and wlog.stat().st_size > 0 and "\n" in wlog.read_text(errors="replace"):
                    saw_line = True
                    break
                if kp.poll() is not None:
                    break
                time.sleep(0.005)
            killed_sent = False
            if kp.poll() is None:
                try:
                    os.killpg(kp.pid, signal.SIGKILL)
                    killed_sent = True
                except ProcessLookupError:
                    pass
            try:
                rc = kp.wait(timeout=30)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(kp.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                rc = kp.wait(timeout=10)
            # Reap/kill any stragglers in the killed process group
            for spid, _ in _stray_pgrp_processes(kp.pid):
                try:
                    os.kill(spid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if not saw_line:
                return False, f"build never emitted a wrapper-log line before exiting (rc={rc})"
            if not killed_sent or rc != -signal.SIGKILL:
                return False, f"build did not die from SIGKILL after first wrapper-log line (rc={rc})"
            return True, "killed by SIGKILL after first wrapper-log line"

    def render(self, film_dir: Path, extra_args: list[str] | None = None,
               extra_env: dict[str, str] | None = None,
               unset_env: set[str] | None = None,
               timeout: int = 600,
               netns_proxy_log: Path | None = None) -> tuple[float, subprocess.CompletedProcess, list[dict]]:
        ev = self.render_observed(
            film_dir, extra_args=extra_args, extra_env=extra_env, unset_env=unset_env,
            timeout=timeout, netns_proxy_log=netns_proxy_log,
        )
        return ev.wall_seconds, ev.proc, ev.records

    def ffprobe_streams(self, mp4: Path) -> tuple[int, int, int]:
        """Return (video_nb_frames, audio_nb_frames, audio_sample_rate) from ffprobe."""
        cmd = [*self._ffprobe, "-v", "error", "-show_streams", "-of", "json", str(mp4)]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=120)
        data = json.loads(proc.stdout)
        v_frames = a_frames = a_rate = -1
        for st in data.get("streams", []):
            ctype = st.get("codec_type")
            if ctype == "video" and v_frames < 0:
                nf = st.get("nb_frames")
                if nf is not None and str(nf).isdigit():
                    v_frames = int(nf)
            elif ctype == "audio" and a_frames < 0:
                nf = st.get("nb_frames")
                sr = st.get("sample_rate")
                if nf is not None and str(nf).isdigit():
                    a_frames = int(nf)
                if sr is not None and str(sr).isdigit():
                    a_rate = int(sr)
        return v_frames, a_frames, a_rate

    def inspect_verified(
        self,
        film_dir: Path,
        chapters: int,
        require_inspect: bool = True,
        extra_env: dict[str, str] | None = None,
        unset_env: set[str] | None = None,
        timeout: int = 300,
        netns_proxy_log: Path | None = None,
    ) -> tuple[dict | None, list[str]]:
        """Run `bin/film inspect` on a copy of film_dir, verify original unchanged, validate schema and ffprobe counts."""
        if self._inspect_ok is False and not require_inspect:
            return None, []
        orig_before = _full_folder_snapshot(film_dir)
        errs: list[str] = []
        with tempfile.TemporaryDirectory(prefix="ve-inspect-copy-") as td:
            copy_dir = Path(td) / film_dir.name
            shutil.copytree(film_dir, copy_dir)
            copy_before = _full_folder_snapshot(copy_dir)
            cmd = [str(self.bin_film), "inspect", str(copy_dir)]
            if netns_proxy_log is not None:
                cmd = _wrap_cmd_netns_proxy(cmd, netns_proxy_log)
            proc = subprocess.run(
                cmd,
                cwd=str(self.checkout),
                env=self._env(extra_env, unset_env, use_wrappers=False),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            copy_after = _full_folder_snapshot(copy_dir)
            if copy_before != copy_after:
                changed = sorted(
                    k for k in (set(copy_before) | set(copy_after))
                    if copy_before.get(k) != copy_after.get(k)
                )
                errs.append(f"inspect wrote to film folder copy: {changed[:4]}")
        orig_after = _full_folder_snapshot(film_dir)
        if orig_before != orig_after:
            errs.append("inspect mutated original film folder")
        if proc.returncode != 0:
            if not require_inspect and (
                "invalid choice: 'inspect'" in proc.stderr or 'invalid choice: "inspect"' in proc.stderr
            ):
                self._inspect_ok = False
                return None, errs
            errs.append(f"inspect failed (rc={proc.returncode}): {proc.stderr.strip()[:200]}")
            return None, errs
        try:
            data = json.loads(proc.stdout)
        except ValueError as e:
            errs.append(f"inspect returned invalid JSON: {e}")
            return None, errs
        self._inspect_ok = True
        if not isinstance(data, dict) or not isinstance(data.get("chapters"), list):
            errs.append("inspect JSON missing 'chapters' list")
            return None, errs
        ch_list = data["chapters"]
        if len(ch_list) != chapters:
            errs.append(f"inspect returned {len(ch_list)} chapters, expected {chapters}")
            return data, errs
        seen_nums = [c.get("chapter") if isinstance(c, dict) else None for c in ch_list]
        if seen_nums != list(range(1, chapters + 1)):
            errs.append(f"inspect chapter ids {seen_nums} != {list(range(1, chapters + 1))}")
            return data, errs
        hex64 = re.compile(r"^[0-9a-f]{64}$")
        for c in ch_list:
            cn = c["chapter"]
            n_frames = c.get("frames")
            hashes = c.get("svg_hashes")
            s_samples = c.get("sound_samples")
            s_sha = c.get("sound_sha256")
            fx_sha = c.get("fx_sha256")
            if not isinstance(n_frames, int) or isinstance(n_frames, bool) or n_frames <= 0:
                errs.append(f"inspect ch{cn}: invalid frames {n_frames!r}")
                continue
            if not isinstance(hashes, list) or len(hashes) != n_frames or not all(isinstance(h, str) and len(h) >= 8 for h in hashes):
                errs.append(f"inspect ch{cn}: svg_hashes length/type mismatch (expected {n_frames})")
            if not isinstance(s_samples, int) or isinstance(s_samples, bool) or s_samples <= 0:
                errs.append(f"inspect ch{cn}: invalid sound_samples {s_samples!r}")
            elif abs(s_samples - n_frames * 800) > 1:
                errs.append(f"inspect ch{cn}: sound_samples {s_samples} != frames*800 ({n_frames * 800})")
            if not isinstance(s_sha, str) or not hex64.match(s_sha):
                errs.append(f"inspect ch{cn}: invalid sound_sha256")
            if not isinstance(fx_sha, str) or not hex64.match(fx_sha):
                errs.append(f"inspect ch{cn}: invalid fx_sha256")
            mp4 = film_dir / f"ch{cn}.mp4"
            if mp4.is_file():
                try:
                    vf, af, ar = self.ffprobe_streams(mp4)
                except Exception as e:
                    errs.append(f"ffprobe ch{cn}.mp4 failed: {e}")
                    continue
                if vf != n_frames:
                    errs.append(f"inspect ch{cn} frames {n_frames} != ch{cn}.mp4 ffprobe nb_frames {vf}")
                if ar != 24000:
                    errs.append(f"ch{cn}.mp4 audio sample_rate {ar} != 24000")
                if isinstance(s_samples, int) and not isinstance(s_samples, bool) and s_samples > 0:
                    want_pkts = math.ceil(s_samples / 1024)
                    if af != want_pkts:
                        errs.append(f"inspect ch{cn} sound packets {want_pkts} != ch{cn}.mp4 ffprobe nb_frames {af}")
        return data, errs

    def inspect(self, film_dir: Path, chapter: int | None = None,
                extra_env: dict[str, str] | None = None,
                unset_env: set[str] | None = None,
                timeout: int = 300) -> dict | None:
        """Backwards-compatible inspect helper (used only when chapter count isn't known)."""
        if self._inspect_ok is False:
            return None
        cmd = [str(self.bin_film), "inspect", str(film_dir)]
        if chapter is not None:
            cmd += ["--chapter", str(chapter)]
        proc = subprocess.run(
            cmd,
            cwd=str(self.checkout),
            env=self._env(extra_env, unset_env, use_wrappers=False),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc.returncode != 0:
            if "invalid choice: 'inspect'" in proc.stderr or 'invalid choice: "inspect"' in proc.stderr:
                self._inspect_ok = False
                return None
            raise RuntimeError(f"inspect failed ({proc.returncode}): {proc.stderr[-500:]}")
        self._inspect_ok = True
        return json.loads(proc.stdout)

    def framemd5(self, mp4: Path, stream: str) -> list[tuple[str, str]]:
        """Decoded per-frame (or per-packet) hashes via ffmpeg's framemd5 muxer (128-bit murmur3 for video, md5 for audio)."""
        extra = ["-threads", "2"] if stream == "v" else []
        hash_args = ["-hash", "murmur3"] if stream == "v" else []
        cmd = [*self._ffmpeg, "-v", "error", *extra, "-i", str(mp4), "-map", f"0:{stream}", "-f", "framemd5", *hash_args, "-"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=300)
        out = []
        for line in proc.stdout.splitlines():
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 6:
                out.append((parts[2], parts[5]))
        return out

    def audio_md5(self, mp4: Path) -> str:
        cmd = [*self._ffmpeg, "-v", "error", "-i", str(mp4), "-map", "0:a", "-f", "md5", "-"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=300)
        return proc.stdout.strip()


def _critical_path(stderr: str) -> str:
    for line in reversed(stderr.splitlines()):
        if "the film waited longest on" in line:
            return line.strip()
    return "(none)"


def _parse_plan_meta(film_dir: Path) -> dict:
    """Minimal stdlib-only parser for plan.txt metadata (no import from film/)."""
    text = (film_dir / "plan.txt").read_text()
    title = ""
    look = ""
    heads = []
    cast_poses = {}
    screens = set()
    figures = set()
    terms = set()
    for line in text.splitlines():
        if line.startswith("T "):
            title = line[2:].strip()
        elif line.startswith("L "):
            look = line[2:].strip()
        elif line.startswith("C "):
            parts = [p.strip() for p in line[2:].split("|")]
            if len(parts) >= 5:
                cid = parts[0]
                poses = tuple(p.strip() for p in parts[3].split(",") if p.strip())
                cast_poses[cid] = poses
        elif line.startswith("W "):
            parts = [p.strip() for p in line[2:].split("|")]
            if parts:
                screens.add(parts[0])
        elif line.startswith("F "):
            parts = [p.strip() for p in line[2:].split("|")]
            if parts:
                figures.add(parts[0])
        elif line.startswith("H "):
            parts = [p.strip() for p in line[2:].split("|")]
            head_words = parts[0].split(None, 1)
            n = int(head_words[0])
            heads.append(n)
            if len(parts) >= 2:
                for t in parts[1].split(","):
                    if t.strip():
                        terms.add(t.strip().lower())
    req_path = film_dir / "request.txt"
    req_words = set(re.findall(r"[a-z]+", req_path.read_text().lower())) if req_path.is_file() else set()

    # Map cast members to chapters that name them
    member_chapters: dict[str, list[int]] = {}
    chapter_word_counts: dict[int, int] = {}
    chapter_last_beat_words: dict[int, int] = {}
    for n in range(1, len(heads) + 1):
        lines = (film_dir / f"ch{n}.txt").read_text().splitlines()
        total_w = 0
        beat_w = 0
        named = set()
        for line in lines:
            if line.startswith("B "):
                beat_w = 0
            elif line.startswith("S "):
                w = len(re.sub(r"\*([^*]+)\*", r"\1", line[2:]).split())
                total_w += w
                beat_w += w
            elif line.startswith("> "):
                body = line[2:].strip()
                if body == "hold":
                    continue
                for m in re.finditer(r"\b([a-z][a-z0-9_]*)(?::[\w-]+)?(?:\.| ->| --)", body):
                    named.add(m.group(1))
                for m in re.finditer(r"(?:->|--)\s+([a-z][a-z0-9_]*)", body):
                    if m.group(1) != "home":
                        named.add(m.group(1))
        chapter_word_counts[n] = total_w
        chapter_last_beat_words[n] = beat_w
        for mid in named:
            if mid in cast_poses:
                member_chapters.setdefault(mid, []).append(n)

    return {
        "title": title,
        "look": look,
        "chapters": len(heads),
        "cast_poses": cast_poses,
        "screens": screens,
        "figures": figures,
        "terms": terms,
        "request_words": req_words,
        "member_chapters": member_chapters,
        "chapter_word_counts": chapter_word_counts,
        "chapter_last_beat_words": chapter_last_beat_words,
    }


def _night_accent_bucket(title: str) -> int:
    """Reproduces cast.look's accent index for `L | ...` (one-ground night) without importing film/."""
    rnd = random.Random(f"vary\n{title}")
    rnd.uniform(-20, 30)
    which = rnd.random()
    return min(int(which * 4), 3)


def _find_safe_word_edits(
    film_dir: Path,
    meta: dict,
    swap_table: dict[str, str],
    require_not_last: bool = False,
    max_added_words: int = 0,
) -> list[tuple[int, int, str, str]]:
    """Find (chapter_n, line_idx, old_word, replacement) edits safe for story.parse_chapter."""
    term_words = {w for t in meta["terms"] for w in re.findall(r"[a-z]+", t)}
    avoid = term_words | meta["request_words"]
    candidates = []
    for n in range(1, meta["chapters"] + 1):
        lines = (film_dir / f"ch{n}.txt").read_text().splitlines()
        if meta["chapter_word_counts"][n] + max_added_words > 184:
            continue
        s_indices = [i for i, l in enumerate(lines) if l.startswith("S ")]
        last_s_idx = s_indices[-1] if s_indices else -1
        # Compute word counts per beat
        beat_id = -1
        line_beat = {}
        beat_words: dict[int, int] = {}
        for i, line in enumerate(lines):
            if line.startswith("B "):
                beat_id += 1
            elif line.startswith("S "):
                line_beat[i] = beat_id
                beat_words[beat_id] = beat_words.get(beat_id, 0) + len(
                    re.sub(r"\*([^*]+)\*", r"\1", line[2:]).split()
                )
        for idx, line in enumerate(lines):
            if not line.startswith("S "):
                continue
            if require_not_last and idx == last_s_idx:
                continue
            body = line[2:]
            sent_w = len(re.sub(r"\*([^*]+)\*", r"\1", body).split())
            if sent_w + max_added_words > 23:
                continue
            if beat_words.get(line_beat.get(idx, -1), 0) + max_added_words > 69:
                continue
            anchors = set()
            j = idx + 1
            while j < len(lines) and lines[j].startswith("> "):
                for m in re.finditer(r"@([^\s#]+)", lines[j]):
                    anchors.add(m.group(1).lower().strip(".,;:!?\"'"))
                j += 1
            marked_spans = [m.span() for m in re.finditer(r"\*[^*]+\*", body)]
            for m in re.finditer(r"\b([a-z]{4,})\b", body):
                word = m.group(1)
                if any(a <= m.start() < b for a, b in marked_spans):
                    continue
                if word in anchors or word in avoid:
                    continue
                if word in swap_table:
                    repl = swap_table[word]
                    repl_words = set(re.findall(r"[a-z]+", repl.lower()))
                    if repl != word and not (repl_words & term_words):
                        candidates.append((n, idx, word, repl))
    return candidates


def _find_pose_edits(film_dir: Path, meta: dict) -> list[tuple[int, int, str, str, str]]:
    """Find (chapter_n, line_idx, member_id, old_pose, new_pose) safe pose edits."""
    candidates = []
    for n in range(1, meta["chapters"] + 1):
        lines = (film_dir / f"ch{n}.txt").read_text().splitlines()
        for idx, line in enumerate(lines):
            if not line.startswith("> "):
                continue
            m = re.match(r"^>\s+([a-z][a-z0-9_]*)(?::[\w-]+)?\.([a-z][a-z0-9_]*)(.*)$", line)
            if not m:
                continue
            cid, attr, tail = m.group(1), m.group(2), m.group(3)
            poses = meta["cast_poses"].get(cid, ())
            if cid in meta["screens"] or attr not in poses or len(poses) < 2:
                continue
            if "(" in tail:
                continue  # keep value-bearing poses untouched to avoid semantic oddities
            alts = [p for p in poses if p != attr]
            candidates.append((n, idx, cid, attr, alts[0]))
    return candidates


def _apply_word_swap(film_dir: Path, ch_n: int, line_idx: int, old_word: str, new_text: str) -> None:
    p = film_dir / f"ch{ch_n}.txt"
    lines = p.read_text().splitlines()
    body = lines[line_idx][2:]
    updated = re.sub(rf"\b{re.escape(old_word)}\b", new_text, body, count=1)
    assert updated != body, f"word {old_word!r} not found in ch{ch_n} line {line_idx + 1}"
    lines[line_idx] = "S " + updated
    p.write_text("\n".join(lines) + "\n")


def _apply_pose_swap(film_dir: Path, ch_n: int, line_idx: int, old_pose: str, new_pose: str) -> None:
    p = film_dir / f"ch{ch_n}.txt"
    lines = p.read_text().splitlines()
    updated = lines[line_idx].replace(f".{old_pose}", f".{new_pose}", 1)
    assert updated != lines[line_idx], f"pose {old_pose!r} not found in ch{ch_n} line {line_idx + 1}"
    lines[line_idx] = updated
    p.write_text("\n".join(lines) + "\n")


def _chapter_sentence_index(film_dir: Path, ch_n: int, line_idx: int) -> int:
    lines = (film_dir / f"ch{ch_n}.txt").read_text().splitlines()
    return sum(1 for l in lines[:line_idx] if l.startswith("S "))


def _chapter_sentence_count(film_dir: Path, ch_n: int) -> int:
    lines = (film_dir / f"ch{ch_n}.txt").read_text().splitlines()
    return sum(1 for l in lines if l.startswith("S "))


def _parse_chapter_sentences(ch_path: Path) -> list[str]:
    """Extract spoken sentence texts from a chN.txt file, matching story.parse_chapter."""
    if not ch_path.is_file():
        return []
    out = []
    for raw in ch_path.read_text().splitlines():
        line = raw.rstrip()
        if line.startswith("S "):
            body = line[2:].strip()
            if body:
                out.append(re.sub(r"\*([^*]+)\*", r"\1", body))
    return out


def _read_voice_spec(film_dir: Path) -> tuple[bool, str]:
    """Return (is_local, canonical_spec) from voice.txt (default local)."""
    vp = film_dir / "voice.txt"
    if not vp.is_file():
        return True, "local"
    lines = [ln.strip() for ln in vp.read_text().splitlines() if ln.strip()]
    if not lines:
        return True, "local"
    spec = " ".join(lines[0].split())
    return spec == "local", spec


def _chapter_spoken_inputs(film_dir: Path, ch_n: int) -> list[tuple[str, str, str | None]]:
    """Per-sentence spoken input tuple: (text, voice_spec, prev_text_or_None)."""
    is_local, spec = _read_voice_spec(film_dir)
    sents = _parse_chapter_sentences(film_dir / f"ch{ch_n}.txt")
    return [
        (text, spec, None if (is_local or idx == 0) else sents[idx - 1])
        for idx, text in enumerate(sents)
    ]


def _contiguous_runs(indices: list[int]) -> list[tuple[int, int]]:
    """Collapse sorted integer indices into half-open [lo, hi) contiguous runs."""
    if not indices:
        return []
    runs: list[tuple[int, int]] = []
    lo = hi = indices[0]
    for x in indices[1:]:
        if x == hi + 1:
            hi = x
        else:
            runs.append((lo, hi + 1))
            lo = hi = x
    runs.append((lo, hi + 1))
    return runs


def _chapter_uses(film_dir: Path, meta: dict, ch_n: int) -> tuple[set[str], set[str], set[str]]:
    """Return (drawings, screens, figures) referenced by chN.txt."""
    p = film_dir / f"ch{ch_n}.txt"
    if not p.is_file():
        return set(), set(), set()
    named: set[str] = set()
    used_figs: set[str] = set()
    for raw in p.read_text().splitlines():
        line = raw.rstrip()
        if line.startswith("> "):
            body = line[2:].strip()
            if body == "hold":
                continue
            for m in re.finditer(r"\b([a-z][a-z0-9_]*)(?::[\w-]+)?(?:\.| ->| --)", body):
                named.add(m.group(1))
            for m in re.finditer(r"(?:->|--)\s+([a-z][a-z0-9_]*)", body):
                if m.group(1) != "home":
                    named.add(m.group(1))
        elif line.startswith("B "):
            for fid in meta["figures"]:
                if re.search(rf"\b{re.escape(fid)}\b", line):
                    used_figs.add(fid)
    drawings = {m for m in named if m in meta["cast_poses"] and m not in meta["screens"]}
    screens = {m for m in named if m in meta["screens"]}
    figs = used_figs | {m for m in named if m in meta["figures"]}
    return drawings, screens, figs


def _plan_cast_lines(film_dir: Path) -> dict[str, str]:
    """Return map of cast member id -> raw C line from plan.txt."""
    p = film_dir / "plan.txt"
    if not p.is_file():
        return {}
    out = {}
    for line in p.read_text().splitlines():
        if line.startswith("C "):
            cid = line[2:].split("|", 1)[0].strip()
            if cid:
                out[cid] = line
    return out


def _align_opcodes(base_seq: list, clean_seq: list) -> list[tuple[str, int, int, int, int]]:
    """Return full SequenceMatcher opcodes (autojunk=False) after exact common prefix/suffix stripping."""
    na, nb = len(base_seq), len(clean_seq)
    prefix = 0
    limit = min(na, nb)
    while prefix < limit and base_seq[prefix] == clean_seq[prefix]:
        prefix += 1
    suffix = 0
    rem = min(na - prefix, nb - prefix)
    while suffix < rem and base_seq[na - 1 - suffix] == clean_seq[nb - 1 - suffix]:
        suffix += 1
    ops: list[tuple[str, int, int, int, int]] = []
    if prefix > 0:
        ops.append(("equal", 0, prefix, 0, prefix))
    a_mid = base_seq[prefix : na - suffix]
    b_mid = clean_seq[prefix : nb - suffix]
    if a_mid and b_mid:
        sm = difflib.SequenceMatcher(None, a_mid, b_mid, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            ops.append((tag, prefix + i1, prefix + i2, prefix + j1, prefix + j2))
    elif b_mid:
        ops.append(("insert", prefix, prefix, prefix, nb - suffix))
    elif a_mid:
        ops.append(("delete", prefix, na - suffix, prefix, prefix))
    if suffix > 0:
        ops.append(("equal", na - suffix, na, nb - suffix, nb))
    return ops


def _align_necessary_frames(base_seq: list, clean_seq: list) -> list[int]:
    """Align base and clean frame sequences and return indices inserted or replaced in clean.

    Uses difflib.SequenceMatcher with autojunk=False after stripping exact common prefix/suffix
    (which preserves exact alignment while avoiding quadratic cost on long identical runs).
    Content that only moved in time is matched as equal; removed frames permit nothing.
    """
    nec: list[int] = []
    for tag, _i1, _i2, j1, j2 in _align_opcodes(base_seq, clean_seq):
        if tag in ("insert", "replace"):
            nec.extend(range(j1, j2))
    return nec


def _cross_check_inspect_against_decoded(
    chapters: int,
    base_inspect: dict | None,
    clean_inspect: dict | None,
    base_decoded: dict[str, tuple[list[tuple[str, str]], str]] | None,
    clean_decoded: dict[str, tuple[list[tuple[str, str]], str]] | None,
    clean_is_already_cached: bool = False,
) -> list[str]:
    """Reject inflated inspect claims by cross-checking against independently decoded media.

    Fails if:
      - inspect claims a chapter's sound changed while decoded base and clean audio are identical;
      - more than 10 percent of the frames inspect claims changed decode identically
        (checked via both 1-to-1 aligned replace pairs and excess claimed count vs decoded alignment,
        avoiding tie-breaking false positives on repeated static-hold frames).
    """
    if (
        clean_is_already_cached
        or base_inspect is None
        or clean_inspect is None
        or base_decoded is None
        or clean_decoded is None
    ):
        return []
    base_by_ch = {c["chapter"]: c for c in base_inspect.get("chapters", [])}
    clean_by_ch = {c["chapter"]: c for c in clean_inspect.get("chapters", [])}
    errs: list[str] = []
    for n in range(1, chapters + 1):
        b_ch = base_by_ch.get(n)
        c_ch = clean_by_ch.get(n)
        b_dec = base_decoded.get(f"ch{n}.mp4")
        c_dec = clean_decoded.get(f"ch{n}.mp4")
        if b_ch is None or c_ch is None or b_dec is None or c_dec is None:
            continue
        snd_claimed = (
            b_ch["sound_sha256"] != c_ch["sound_sha256"]
            or b_ch["fx_sha256"] != c_ch["fx_sha256"]
            or b_ch["sound_samples"] != c_ch["sound_samples"]
        )
        if snd_claimed and b_dec[1] == c_dec[1]:
            errs.append(
                f"ch{n}: inspect claimed sound changed while decoded base and clean audio are identical"
            )
        svg_ops = _align_opcodes(b_ch["svg_hashes"], c_ch["svg_hashes"])
        svg_nec_count = sum((j2 - j1) for tag, _i1, _i2, j1, j2 in svg_ops if tag in ("insert", "replace"))
        if svg_nec_count:
            b_pix = [h for _, h in b_dec[0]]
            c_pix = [h for _, h in c_dec[0]]
            same_pair = 0
            for tag, i1, i2, j1, j2 in svg_ops:
                if tag == "replace" and (i2 - i1) == (j2 - j1):
                    for k in range(j2 - j1):
                        if i1 + k < len(b_pix) and j1 + k < len(c_pix) and b_pix[i1 + k] == c_pix[j1 + k]:
                            same_pair += 1
            pix_nec_count = len(_align_necessary_frames(b_pix, c_pix))
            excess_claimed = max(0, svg_nec_count - pix_nec_count)
            identical_count = max(same_pair, excess_claimed)
            if identical_count * 10 > svg_nec_count:
                pct = 100.0 * identical_count / svg_nec_count
                errs.append(
                    f"ch{n}: {identical_count}/{svg_nec_count} ({pct:.1f}%) frames claimed changed "
                    f"by inspect decode identically (>10%)"
                )
    return errs


def _validate_base_clean_evidence(
    base_inspect: dict | None,
    base_insp_errs: list[str],
    base_dec_errs: list[str],
    clean_inspect: dict | None,
    clean_insp_errs: list[str],
    clean_dec_errs: list[str],
    require_inspect: bool = True,
) -> list[str]:
    """Return errors for any invalid or missing base/clean evidence (never fall back silently)."""
    errs: list[str] = []
    if require_inspect and base_inspect is None and not base_insp_errs:
        errs.append("base inspect missing")
    errs.extend(f"base {e}" for e in base_insp_errs)
    errs.extend(f"base {e}" for e in base_dec_errs)
    if require_inspect and clean_inspect is None and not clean_insp_errs:
        errs.append("clean inspect missing")
    errs.extend(f"clean {e}" for e in clean_insp_errs)
    errs.extend(f"clean {e}" for e in clean_dec_errs)
    return errs


def _derive_permission(
    base_dir: Path,
    start_from: Path,
    clean_dir: Path,
    prior_dirs: list[Path],
    chapters: int,
    base_inspect: dict | None,
    clean_inspect: dict | None,
    runner: ToolRunner,
    tool_mutated: bool = False,
    base_decoded: dict[str, tuple[list[tuple[str, str]], str]] | None = None,
    clean_decoded: dict[str, tuple[list[tuple[str, str]], str]] | None = None,
    strict_noop: bool = False,
) -> DerivedPermission:
    """Derive permitted costly and cheap work strictly from base vs clean outputs and prior cached states."""
    meta = _parse_plan_meta(clean_dir)

    # 1. Spoken inputs already present in any prior built state in this folder's cache
    prior_spoken: set[tuple[str, str, str | None]] = set()
    for pdir in prior_dirs:
        p_meta = _parse_plan_meta(pdir)
        for n in range(1, p_meta["chapters"] + 1):
            prior_spoken.update(_chapter_spoken_inputs(pdir, n))

    spoken_sentences: dict[int, list[int]] = {}
    chapter_sentence_counts: dict[int, int] = {}
    for n in range(1, chapters + 1):
        inps = _chapter_spoken_inputs(clean_dir, n)
        chapter_sentence_counts[n] = len(inps)
        needed = [idx for idx, inp in enumerate(inps) if inp not in prior_spoken]
        if needed:
            spoken_sentences[n] = needed

    base_by_ch = {c["chapter"]: c for c in (base_inspect or {}).get("chapters", [])}
    clean_by_ch = {c["chapter"]: c for c in (clean_inspect or {}).get("chapters", [])}

    necessary_frames: dict[int, list[int]] = {}
    frame_runs: dict[int, list[tuple[int, int]]] = {}
    chapter_total_frames: dict[int, int] = {}
    chapter_audio_packets: dict[int, int] = {}
    frame_diff_source: dict[int, str] = {}
    sound_changed: list[int] = []
    file_changed: list[int] = []

    clean_is_already_cached = (clean_dir == base_dir)

    def _ch_decoded(dec_map: dict | None, mp4: Path, ch_name: str) -> tuple[list[str], str]:
        if dec_map is not None and ch_name in dec_map:
            vf, am = dec_map[ch_name]
            return [h for _, h in vf], am
        if not mp4.is_file():
            return [], ""
        vf = runner.framemd5(mp4, "v")
        am = runner.audio_md5(mp4)
        return [h for _, h in vf], am

    for n in range(1, chapters + 1):
        ch_name = f"ch{n}.mp4"
        base_mp4 = base_dir / ch_name
        start_mp4 = start_from / ch_name
        clean_mp4 = clean_dir / ch_name

        b_ch = base_by_ch.get(n)
        c_ch = clean_by_ch.get(n)

        if c_ch is not None and isinstance(c_ch.get("sound_samples"), int) and c_ch["sound_samples"] > 0:
            chapter_audio_packets[n] = math.ceil(int(c_ch["sound_samples"]) / 1024)
        elif clean_mp4.is_file():
            try:
                _, af_pkts, _ = runner.ffprobe_streams(clean_mp4)
                chapter_audio_packets[n] = max(0, af_pkts)
            except Exception:
                chapter_audio_packets[n] = 0
        else:
            chapter_audio_packets[n] = 0

        if clean_is_already_cached:
            if c_ch is not None:
                chapter_total_frames[n] = int(c_ch["frames"])
            elif clean_decoded is not None and ch_name in clean_decoded:
                chapter_total_frames[n] = len(clean_decoded[ch_name][0])
            elif clean_mp4.is_file():
                chapter_total_frames[n] = len(runner.framemd5(clean_mp4, "v"))
            else:
                chapter_total_frames[n] = 0
            nec: list[int] = []
            snd_diff = False
            src = "cached"
        elif b_ch is not None and c_ch is not None:
            bh = b_ch["svg_hashes"]
            ch_h = c_ch["svg_hashes"]
            chapter_total_frames[n] = len(ch_h)
            nec = _align_necessary_frames(bh, ch_h)
            src = "svg"
            snd_diff = (
                b_ch["sound_sha256"] != c_ch["sound_sha256"]
                or b_ch["fx_sha256"] != c_ch["fx_sha256"]
                or b_ch["sound_samples"] != c_ch["sound_samples"]
            )
            # If SVGs/sound samples match but rendered MP4 media differs (e.g. font/raster change), use decoded media
            if not nec and base_mp4.is_file() and clean_mp4.is_file():
                if _sha256_file(base_mp4) != _sha256_file(clean_mp4):
                    b_pix, _ = _ch_decoded(base_decoded, base_mp4, ch_name)
                    c_pix, _ = _ch_decoded(clean_decoded, clean_mp4, ch_name)
                    nec = _align_necessary_frames(b_pix, c_pix)
                    if nec:
                        src = "framemd5"
            if not snd_diff and base_mp4.is_file() and clean_mp4.is_file():
                if _sha256_file(base_mp4) != _sha256_file(clean_mp4):
                    _, b_am = _ch_decoded(base_decoded, base_mp4, ch_name)
                    _, c_am = _ch_decoded(clean_decoded, clean_mp4, ch_name)
                    if b_am != c_am:
                        snd_diff = True
        else:
            # Fallback when inspect is not required (e.g. --against an older checkout)
            b_pix, b_am = _ch_decoded(base_decoded, base_mp4, ch_name)
            c_pix, c_am = _ch_decoded(clean_decoded, clean_mp4, ch_name)
            chapter_total_frames[n] = len(c_pix)
            nec = _align_necessary_frames(b_pix, c_pix)
            src = "framemd5"
            snd_diff = (
                (not base_mp4.is_file())
                or (not clean_mp4.is_file())
                or (b_am != c_am)
            )

        if nec:
            necessary_frames[n] = nec
            frame_runs[n] = _contiguous_runs(nec)
            frame_diff_source[n] = src
        if snd_diff:
            sound_changed.append(n)

        if not start_mp4.is_file() or not clean_mp4.is_file() or _sha256_file(start_mp4) != _sha256_file(clean_mp4):
            file_changed.append(n)

    def _artifact_changed(name: str) -> bool:
        ps, pc = start_from / name, clean_dir / name
        if ps.is_file() != pc.is_file():
            return True
        return ps.is_file() and _sha256_file(ps) != _sha256_file(pc)

    film_mp4_changed = _artifact_changed("film.mp4")
    film_json_changed = _artifact_changed("film.json")
    sfx_wav_changed = _artifact_changed("sfx.wav")
    film_changed = film_mp4_changed or film_json_changed or sfx_wav_changed

    if strict_noop:
        spoken_sentences = {}
        necessary_frames = {}
        frame_runs = {}
        frame_diff_source = {}
        sound_changed = []
        file_changed = []
        film_mp4_changed = False
        film_json_changed = False
        sfx_wav_changed = False
        film_changed = False

    permitted_costly: set[str] = set()
    for n in spoken_sentences:
        permitted_costly.add(f"ch{n} speak")
    for n in necessary_frames:
        permitted_costly.add(f"ch{n} frames")
    for n in sound_changed:
        permitted_costly.add(f"ch{n} audio")
    for n in file_changed:
        permitted_costly.add(f"ch{n} file")
    if film_mp4_changed or sfx_wav_changed:
        permitted_costly.add("film")

    # Cheap work is permitted when its inputs changed (allowing early cutoff)
    tool_render_changed = bool(
        (not strict_noop) and tool_mutated and (necessary_frames or sound_changed or file_changed or film_changed)
    )
    plan_changed = (
        (start_from / "plan.txt").read_bytes() != (clean_dir / "plan.txt").read_bytes()
        if (start_from / "plan.txt").is_file() and (clean_dir / "plan.txt").is_file()
        else True
    )
    voice_start = (start_from / "voice.txt").read_bytes() if (start_from / "voice.txt").is_file() else b""
    voice_clean = (clean_dir / "voice.txt").read_bytes() if (clean_dir / "voice.txt").is_file() else b""
    voice_changed = (voice_start != voice_clean)

    changed_ch_texts: set[int] = set()
    for n in range(1, chapters + 1):
        ps, pc = start_from / f"ch{n}.txt", clean_dir / f"ch{n}.txt"
        if not ps.is_file() or not pc.is_file() or ps.read_bytes() != pc.read_bytes():
            changed_ch_texts.add(n)

    start_cast_lines = _plan_cast_lines(start_from)
    clean_cast_lines = _plan_cast_lines(clean_dir)
    changed_drawings: set[str] = set()
    for cid in meta["cast_poses"]:
        if cid in meta["screens"]:
            continue
        ps, pc = start_from / "cast" / f"{cid}.txt", clean_dir / "cast" / f"{cid}.txt"
        text_diff = (ps.is_file() != pc.is_file()) or (ps.is_file() and ps.read_bytes() != pc.read_bytes())
        if text_diff or start_cast_lines.get(cid) != clean_cast_lines.get(cid) or tool_render_changed:
            changed_drawings.add(cid)

    changed_figures: set[str] = set()
    for fid in meta["figures"]:
        ps, pc = start_from / "cast" / f"{fid}.svg", clean_dir / "cast" / f"{fid}.svg"
        if (ps.is_file() != pc.is_file()) or (ps.is_file() and ps.read_bytes() != pc.read_bytes()) or tool_render_changed:
            changed_figures.add(fid)

    permitted_cheap: set[str] = set()
    for cid in changed_drawings:
        permitted_cheap.add(f"draw {cid}")
    if plan_changed or voice_changed or changed_ch_texts or changed_drawings or changed_figures or tool_render_changed:
        permitted_cheap |= {"plan", "look", "parse"}
    if film_json_changed and not (film_mp4_changed or sfx_wav_changed):
        permitted_cheap.add("film")

    for n in range(1, chapters + 1):
        ch_drawings, ch_screens, ch_figs = _chapter_uses(clean_dir, meta, n)
        stage_input_changed = (
            (n in changed_ch_texts)
            or plan_changed
            or voice_changed
            or tool_render_changed
            or bool(ch_drawings & changed_drawings)
            or bool(ch_figs & changed_figures)
            or (bool(ch_screens) and bool(changed_ch_texts))
            or (n in spoken_sentences)
            or (n in necessary_frames)
            or (n in sound_changed)
        )
        if stage_input_changed:
            permitted_cheap.add(f"ch{n} stage")

    # Build concise human-readable summary of derived necessary work
    parts = []
    if spoken_sentences:
        sp = ",".join(f"ch{n}:{s}" for n, s in sorted(spoken_sentences.items()))
        parts.append(f"speak={sp}")
    if necessary_frames:
        fr = ",".join(
            f"ch{n}:{len(fs)}/{chapter_total_frames.get(n, 0)}("
            + ",".join(f"{lo}..{hi}" for lo, hi in frame_runs[n][:3])
            + ("…" if len(frame_runs[n]) > 3 else "")
            + ")"
            for n, fs in sorted(necessary_frames.items())
        )
        parts.append(f"frames={fr}")
    if sound_changed:
        parts.append("audio=" + ",".join(f"ch{n}" for n in sound_changed))
    if file_changed:
        parts.append("file=" + ",".join(f"ch{n}" for n in file_changed))
    if film_mp4_changed or film_json_changed or sfx_wav_changed:
        f_arts = [
            name for name, flag in (
                ("film.mp4", film_mp4_changed),
                ("film.json", film_json_changed),
                ("sfx.wav", sfx_wav_changed),
            ) if flag
        ]
        parts.append("film=" + ",".join(f_arts))
    if strict_noop:
        summary = "none (strict no-op)"
    elif not parts:
        summary = "none"
    else:
        summary = " ".join(parts)

    return DerivedPermission(
        spoken_sentences=spoken_sentences,
        chapter_sentence_counts=chapter_sentence_counts,
        necessary_frames=necessary_frames,
        frame_runs=frame_runs,
        chapter_total_frames=chapter_total_frames,
        frame_diff_source=frame_diff_source,
        sound_changed=sound_changed,
        file_changed=file_changed,
        film_changed=film_changed,
        permitted_costly=frozenset(permitted_costly),
        permitted_cheap=frozenset(permitted_cheap),
        summary=summary,
        chapter_audio_packets=chapter_audio_packets,
        film_mp4_changed=film_mp4_changed,
        film_json_changed=film_json_changed,
        sfx_wav_changed=sfx_wav_changed,
    )


def _check_frame_ranges_against_derived(
    ch_n: int,
    ranges: list[tuple[int, int]],
    derived: DerivedPermission,
    unit_frames: int = MAX_UNIT_FRAMES,
) -> list[str]:
    """No-slack frame-range check: each range <= 120 frames, disjoint, contains >= 1 necessary frame,
    and total drawn frames <= len(necessary) + 119 * len(ranges).
    """
    del unit_frames
    errs: list[str] = []
    nec = derived.necessary_frames.get(ch_n, [])
    total = derived.chapter_total_frames.get(ch_n, 0)
    if not nec:
        if ranges:
            errs.append(f"ch{ch_n} drew frames {ranges} when 0 frames changed")
        return errs
    for lo, hi in ranges:
        length = hi - lo
        if length > MAX_UNIT_FRAMES:
            errs.append(
                f"ch{ch_n} drew range [{lo}, {hi}) of length {length} > max {MAX_UNIT_FRAMES}"
            )
        idx = bisect.bisect_left(nec, lo)
        if idx >= len(nec) or nec[idx] >= hi:
            errs.append(
                f"ch{ch_n} drew range [{lo}, {hi}) containing no necessary frame"
            )
    drawn_count = sum(hi - lo for lo, hi in ranges)
    max_allowed = min(total, len(nec) + (MAX_UNIT_FRAMES - 1) * len(ranges))
    if drawn_count > max_allowed:
        errs.append(
            f"ch{ch_n} drew {drawn_count} frames > permitted {max_allowed} "
            f"(necessary={len(nec)}, ranges={len(ranges)})"
        )
    return errs


def _validate_sentences_record(raw, sentence_count: int) -> tuple[list[int] | None, str | None]:
    """Validate `sentences` list: non-empty list of ints, in [0, sentence_count), strictly sorted, no duplicates."""
    if raw is None:
        return None, "missing sentences record"
    if not isinstance(raw, list):
        return None, f"sentences must be a list, got {type(raw).__name__}"
    if not raw:
        return None, "sentences list is empty on non-cached speak step"
    prev = -1
    out: list[int] = []
    for item in raw:
        if not isinstance(item, int) or isinstance(item, bool):
            return None, f"sentence index must be int, got {item!r}"
        if item < 0 or item >= sentence_count:
            return None, f"sentence index {item} out of bounds [0, {sentence_count})"
        if item == prev:
            return None, f"duplicate sentence index {item}"
        if item < prev:
            return None, f"sentences not sorted ({prev} before {item})"
        prev = item
        out.append(item)
    return out, None


def _validate_frame_ranges_record(raw, total_frames: int) -> tuple[list[tuple[int, int]] | None, str | None]:
    """Validate `frame_ranges` / `segments` list: non-empty sorted non-overlapping [lo, hi) int pairs in bounds."""
    if raw is None:
        return None, "missing frame_ranges/segments record"
    if not isinstance(raw, list):
        return None, f"frame_ranges must be a list, got {type(raw).__name__}"
    if not raw:
        return None, "frame_ranges list is empty on non-cached frames step"
    prev_hi = -1
    out: list[tuple[int, int]] = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            return None, f"frame range must be [lo, hi], got {item!r}"
        lo, hi = item
        if not isinstance(lo, int) or isinstance(lo, bool) or not isinstance(hi, int) or isinstance(hi, bool):
            return None, f"frame range endpoints must be ints, got {item!r}"
        if not (0 <= lo < hi <= total_frames):
            return None, f"frame range [{lo}, {hi}) out of bounds [0, {total_frames}]"
        if lo < prev_hi:
            return None, f"frame ranges unsorted or overlapping ({prev_hi} > {lo})"
        prev_hi = hi
        out.append((lo, hi))
    return out, None


def _find_duplicate_steps(counts: dict[str, int], max_multiplier: int = 1) -> list[str]:
    """Return sorted steps that ran (non-cached) more than `max_multiplier` times."""
    return sorted(s for s, c in counts.items() if c > max_multiplier)


def _check_unchanged_mp4s(
    derived: DerivedPermission,
    before_mp4_snap: dict[str, tuple[str, int, int]],
    after_mp4_snap: dict[str, tuple[str, int, int]],
    chapters: int,
) -> list[str]:
    """Return names of unchanged MP4 outputs whose bytes/mtime/inode changed during render."""
    touched: list[str] = []
    for n in range(1, chapters + 1):
        name = f"ch{n}.mp4"
        if n not in derived.file_changed and name in before_mp4_snap:
            if before_mp4_snap.get(name) != after_mp4_snap.get(name):
                touched.append(name)
    if not derived.film_mp4_changed and "film.mp4" in before_mp4_snap:
        if before_mp4_snap.get("film.mp4") != after_mp4_snap.get("film.mp4"):
            touched.append("film.mp4")
    return touched


def _check_spoken_sentences_record(ch_n: int, rec: dict, derived: DerivedPermission) -> list[str]:
    """Validate a single non-cached `chN speak` record against derived permitted sentences."""
    step_name = f"ch{ch_n} speak"
    raw_sents = rec.get("sentences")
    sent_count = derived.chapter_sentence_counts.get(ch_n, 0)
    parsed_sents, err = _validate_sentences_record(raw_sents, sent_count)
    if err is not None:
        return [f"{step_name}: {err}"]
    allowed = set(derived.spoken_sentences.get(ch_n, []))
    extra_s = sorted(set(parsed_sents) - allowed)
    if extra_s:
        return [f"{step_name}: spoke unpermitted sentences {extra_s} (permitted {sorted(allowed)})"]
    return []


def _check_raw_mp4_bytes(pa: Path, pb: Path, name: str) -> str | None:
    """Return a diff description if raw MP4 bytes differ under the same toolchain."""
    if _sha256_file(pa) != _sha256_file(pb):
        d = _first_byte_diff(pa, pb)
        if d:
            return f"{name} raw mp4 {d}"
    return None


def _evaluate_minimality(
    records: list[dict],
    derived: DerivedPermission,
    before_mp4_snap: dict[str, tuple[str, int, int]],
    after_mp4_snap: dict[str, tuple[str, int, int]],
    chapters: int,
    max_multiplier: int = 1,
) -> tuple[list[str], list[str], list[str], list[str], list[str], list[str], bool, bool, str]:
    all_counts: dict[str, int] = {}
    counts: dict[str, int] = {}
    by_step: dict[str, list[dict]] = {}
    malformed_cached: list[str] = []
    for rec in records:
        step = rec.get("step", "")
        if not step:
            continue
        all_counts[step] = all_counts.get(step, 0) + 1
        if GLUE_STEPS.match(step):
            continue
        if rec.get("cached") is True:
            if rec.get("sentences") or rec.get("segments") or rec.get("frame_ranges"):
                malformed_cached.append(f"{step}: cached=true with non-empty work list")
            continue
        counts[step] = counts.get(step, 0) + 1
        by_step.setdefault(step, []).append(rec)

    ran_steps = sorted(counts)
    ran_build_steps = sorted(s for s in counts if BUILD_STEP.match(s))
    duplicates = _find_duplicate_steps(counts, max_multiplier=max_multiplier)
    permitted_all = derived.permitted_costly | derived.permitted_cheap
    unexpected = sorted(set(ran_steps) - permitted_all)
    # Nothing is mandatory except that outputs are right
    missing: list[str] = []

    unobservable = []
    if any(r.get("step", "").endswith(" speak") and r.get("cached") is not True
           and "sentences" not in r and "spoken" not in r for r in records):
        unobservable.append("which sentences were spoken vs cached")
    if any(r.get("step", "").startswith("draw ") and "cached" not in r for r in records):
        unobservable.append("which drawings were compiled vs cached")
    if any(r.get("step", "").endswith(" frames") and r.get("cached") is not True
           and "segments" not in r and "frame_ranges" not in r and "frames_drawn" not in r for r in records):
        unobservable.append("which frame segments were drawn")
    if records and not any("reason" in r or "why" in r for r in records):
        unobservable.append("why each step ran")

    # Check that unchanged MP4 files were not rewritten
    touched_unchanged_mp4s = _check_unchanged_mp4s(derived, before_mp4_snap, after_mp4_snap, chapters)

    mp4_ok = not touched_unchanged_mp4s
    chapter_minimal = (not unexpected) and (not duplicates) and mp4_ok and (not malformed_cached)

    if not chapter_minimal:
        sentence_minimal = False
        reasons = []
        if unexpected:
            reasons.append(f"unexpected steps: {unexpected}")
        if duplicates:
            reasons.append(f"duplicate steps: {duplicates}")
        if touched_unchanged_mp4s:
            reasons.append(f"rewrote unchanged mp4: {touched_unchanged_mp4s}")
        if malformed_cached:
            reasons.extend(malformed_cached)
        sentence_reason = "; ".join(reasons)
    else:
        reasons = []
        # Check every chapter that ran speak
        for n in range(1, chapters + 1):
            step_name = f"ch{n} speak"
            for rec in by_step.get(step_name, []):
                reasons.extend(_check_spoken_sentences_record(n, rec, derived))
        # Check every chapter that ran frames
        for n in range(1, chapters + 1):
            step_name = f"ch{n} frames"
            for rec in by_step.get(step_name, []):
                raw_ranges = rec.get("frame_ranges")
                if raw_ranges is None:
                    raw_ranges = rec.get("segments")
                unit = rec.get("unit_frames", DEFAULT_UNIT_FRAMES)
                if not isinstance(unit, int) or isinstance(unit, bool) or not (1 <= unit <= MAX_UNIT_FRAMES):
                    reasons.append(f"{step_name}: invalid unit_frames {unit!r}")
                else:
                    total_frames = derived.chapter_total_frames.get(n, 0)
                    parsed_ranges, err = _validate_frame_ranges_record(raw_ranges, total_frames)
                    if err is not None:
                        reasons.append(f"{step_name}: {err}")
                    else:
                        reasons.extend(_check_frame_ranges_against_derived(n, parsed_ranges, derived, unit))
        sentence_minimal = not reasons
        sentence_reason = "ok" if sentence_minimal else "; ".join(reasons)

    return (
        ran_steps,
        ran_build_steps,
        duplicates,
        unexpected,
        missing,
        unobservable,
        chapter_minimal,
        sentence_minimal,
        sentence_reason,
    )


def _outputs_byte_equal(dir_a: Path, dir_b: Path, chapters: int) -> bool:
    """Fast byte-for-byte equality check across film.json, sfx.wav, chN.mp4 and film.mp4."""
    return not _compare_bytes_to_base(dir_a, dir_b, chapters)


def _compare_bytes_to_base(target_dir: Path, base_dir: Path, chapters: int) -> list[str]:
    """Return byte-difference errors for delivered outputs between target_dir and base_dir."""
    errs: list[str] = []
    for name in ("film.json", "sfx.wav", *(f"ch{n}.mp4" for n in range(1, chapters + 1)), "film.mp4"):
        pt, pb = target_dir / name, base_dir / name
        if pt.is_file() != pb.is_file():
            errs.append(f"no-op output {name} presence changed ({pb.is_file()} -> {pt.is_file()})")
        elif pt.is_file() and _sha256_file(pt) != _sha256_file(pb):
            d = _first_byte_diff(pt, pb)
            errs.append(f"no-op output {name} differs from base ({d})")
    return errs


_MP4_DECODE_LOCK = threading.Lock()
_MP4_DECODE_CACHE: dict[tuple[tuple[str, ...], str], tuple[list[tuple[str, str]], str]] = {}


def _decode_all_mp4s(runner: ToolRunner, film_dir: Path, chapters: int) -> tuple[dict[str, tuple[list[tuple[str, str]], str]], list[str]]:
    """Decode every delivered MP4 (ch1..chN.mp4 and film.mp4) via framemd5 (video) and md5 (audio).

    Memoizes decoded streams strictly by (ffmpeg_exe, mp4_sha256): every distinct MP4 byte sequence
    is decoded by ffmpeg, while byte-identical MP4s across repetitions/bases avoid redundant decodes.
    """
    mp4s = [*(f"ch{n}.mp4" for n in range(1, chapters + 1)), "film.mp4"]
    decoded: dict[str, tuple[list[tuple[str, str]], str]] = {}
    errs: list[str] = []

    def _one(name: str) -> tuple[str, tuple[list[tuple[str, str]], str] | None, list[str]]:
        p = film_dir / name
        if not p.is_file():
            return name, None, [f"{name}: missing"]
        key = (tuple(runner._ffmpeg), _sha256_file(p))
        with _MP4_DECODE_LOCK:
            cached = _MP4_DECODE_CACHE.get(key)
        if cached is None:
            try:
                vf = runner.framemd5(p, "v")
                am = runner.audio_md5(p)
            except Exception as e:
                return name, None, [f"{name}: decode failed ({e})"]
            cached = (vf, am)
            with _MP4_DECODE_LOCK:
                _MP4_DECODE_CACHE[key] = cached
        vf, am = cached
        local_errs = []
        if not vf:
            local_errs.append(f"{name}: decoded 0 video frames")
        if not am:
            local_errs.append(f"{name}: empty audio md5")
        return name, (vf, am), local_errs

    with ThreadPoolExecutor(max_workers=min(3, max(1, len(mp4s)))) as ex:
        for name, val, local_errs in ex.map(_one, mp4s):
            errs.extend(local_errs)
            if val is not None:
                decoded[name] = val
    return decoded, errs


def _compare_outputs(
    runner_a: ToolRunner,
    dir_a: Path,
    runner_b: ToolRunner,
    dir_b: Path,
    chapters: int,
    same_toolchain: bool,
    extra_env: dict[str, str] | None = None,
    unset_env: set[str] | None = None,
    require_inspect_a: bool = True,
    require_inspect_b: bool = True,
    insp_a_cached: tuple[dict | None, list[str]] | None = None,
    decoded_a_cached: tuple[dict[str, tuple[list[tuple[str, str]], str]], list[str]] | None = None,
    insp_b_cached: tuple[dict | None, list[str]] | None = None,
    decoded_b_cached: tuple[dict[str, tuple[list[tuple[str, str]], str]], list[str]] | None = None,
) -> tuple[bool, str, bool, dict[str, tuple[list[tuple[str, str]], str]]]:
    """Compare rendered outputs of dir_a (incremental) vs dir_b (clean or --against).

    Always decodes every delivered MP4 (framemd5 + audio md5) for both dir_a and dir_b,
    and runs inspect on copies with full schema + ffprobe validation.
    """
    diffs: list[str] = []

    for name in ("film.json", "sfx.wav"):
        pa, pb = dir_a / name, dir_b / name
        if pa.is_file() != pb.is_file():
            diffs.append(f"{name}: presence mismatch ({pa.is_file()} vs {pb.is_file()})")
        elif pa.is_file() and _sha256_file(pa) != _sha256_file(pb):
            d = _first_byte_diff(pa, pb)
            if d:
                diffs.append(f"{name} {d}")

    # Always run verified inspect on copies of dir_a and dir_b (every chapter, ffprobe-checked)
    if insp_a_cached is not None:
        insp_a, errs_a = insp_a_cached
    else:
        insp_a, errs_a = runner_a.inspect_verified(
            dir_a, chapters, require_inspect=require_inspect_a, extra_env=extra_env, unset_env=unset_env,
        )
    if insp_b_cached is not None:
        insp_b, errs_b = insp_b_cached
    else:
        insp_b, errs_b = runner_b.inspect_verified(
            dir_b, chapters, require_inspect=require_inspect_b, extra_env=extra_env, unset_env=unset_env,
        )
    diffs.extend(f"inc {e}" for e in errs_a)
    diffs.extend(f"clean {e}" for e in errs_b)

    inspect_supported = (insp_a is not None) and (insp_b is not None)
    if inspect_supported and not errs_a and not errs_b:
        chs_a = insp_a["chapters"]
        chs_b = insp_b["chapters"]
        for ca, cb in zip(chs_a, chs_b):
            cn = ca["chapter"]
            if ca["frames"] != cb["frames"]:
                diffs.append(f"ch{cn} SVG frame count: {ca['frames']} != {cb['frames']}")
            else:
                for idx, (ha, hb) in enumerate(zip(ca["svg_hashes"], cb["svg_hashes"])):
                    if ha != hb:
                        diffs.append(f"ch{cn} SVG frame {idx}: {ha} != {hb}")
                        break
            if ca["sound_samples"] != cb["sound_samples"]:
                diffs.append(f"ch{cn} sound samples count: {ca['sound_samples']} != {cb['sound_samples']}")
            if ca["sound_sha256"] != cb["sound_sha256"]:
                diffs.append(
                    f"ch{cn} sound samples: {ca['sound_sha256'][:12]} != {cb['sound_sha256'][:12]}"
                )
            if ca["fx_sha256"] != cb["fx_sha256"]:
                diffs.append(f"ch{cn} fx samples: {ca['fx_sha256'][:12]} != {cb['fx_sha256'][:12]}")

    # Always decode every delivered MP4 for BOTH dir_a and dir_b
    if decoded_a_cached is not None:
        dec_a, dec_errs_a = decoded_a_cached
    else:
        dec_a, dec_errs_a = _decode_all_mp4s(runner_a, dir_a, chapters)
    if decoded_b_cached is not None:
        dec_b, dec_errs_b = decoded_b_cached
    else:
        dec_b, dec_errs_b = _decode_all_mp4s(runner_b, dir_b, chapters)
    diffs.extend(f"inc {e}" for e in dec_errs_a)
    diffs.extend(f"clean {e}" for e in dec_errs_b)

    mp4s = [*(f"ch{n}.mp4" for n in range(1, chapters + 1)), "film.mp4"]
    for name in mp4s:
        if name not in dec_a or name not in dec_b:
            continue
        pa, pb = dir_a / name, dir_b / name
        va, aa = dec_a[name]
        vb, ab = dec_b[name]
        if len(va) != len(vb):
            diffs.append(f"{name} video frame count: {len(va)} != {len(vb)}")
        else:
            for idx, (fa, fb) in enumerate(zip(va, vb)):
                if fa != fb:
                    diffs.append(f"{name} video frame {idx} (pts={fa[0]}): {fa[1][:12]} != {fb[1][:12]}")
                    break
        if aa != ab:
            pa_pkts = runner_a.framemd5(pa, "a")
            pb_pkts = runner_b.framemd5(pb, "a")
            first_pkt = f"audio {aa} != {ab}"
            for idx, (xa, xb) in enumerate(zip(pa_pkts, pb_pkts)):
                if xa != xb:
                    first_pkt = f"audio packet {idx} (pts={xa[0]}): {xa[1][:12]} != {xb[1][:12]}"
                    break
            diffs.append(f"{name} {first_pkt}")
        if same_toolchain:
            raw_diff = _check_raw_mp4_bytes(pa, pb, name)
            if raw_diff:
                diffs.append(raw_diff)

    return (not diffs), (diffs[0] if diffs else "none"), inspect_supported, dec_a


def _decoded_media_differs(
    dec_a: dict[str, tuple[list[tuple[str, str]], str]],
    dec_b: dict[str, tuple[list[tuple[str, str]], str]],
) -> bool:
    """Return True iff decoded video frames or decoded audio MD5 differ on any MP4."""
    if set(dec_a) != set(dec_b):
        return True
    for name in dec_a:
        if dec_a[name] != dec_b[name]:
            return True
    return False


def _mp4_snapshot(film_dir: Path, chapters: int) -> dict[str, tuple[str, int, int]]:
    snap = {}
    for name in [*(f"ch{n}.mp4" for n in range(1, chapters + 1)), "film.mp4"]:
        p = film_dir / name
        if p.is_file():
            st = p.stat()
            snap[name] = (_sha256_file(p), st.st_mtime_ns, st.st_ino)
    return snap


_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")
_NON_RENDER_CANDIDATE_NAMES = ("judge.py", "score.py", "lint.py", "checked.py", "writers.py")


def _nudge_hex_color(hex_str: str) -> str:
    """Return a visibly distinct valid #RRGGBB hex colour."""
    r = int(hex_str[1:3], 16)
    g = int(hex_str[3:5], 16)
    b = int(hex_str[5:7], 16)
    nr = r + 0x10 if r < 0xE0 else r - 0x10
    ng = g + 0x10 if g < 0xE0 else g - 0x10
    nb = b + 0x10 if b < 0xE0 else b - 0x10
    return f"#{nr:02X}{ng:02X}{nb:02X}"


def _find_non_render_tool_file(tool_copy: Path) -> Path | None:
    """Locate a non-render Python module under visually-explain/film/ without assuming one exact filename."""
    film_root = tool_copy / "visually-explain" / "film"
    if not film_root.is_dir():
        return None
    for name in _NON_RENDER_CANDIDATE_NAMES:
        p = film_root / name
        if p.is_file():
            return p
    for name in _NON_RENDER_CANDIDATE_NAMES:
        matches = sorted(film_root.rglob(name))
        if matches:
            return matches[0]
    return None


def _mutate_tool_fonts(tool_copy: Path) -> str | None:
    """Discover bundled font files (.otf/.ttf) under visually-explain/film/** and collapse them to one donor font.

    Collapsing (rather than rotating filenames) ensures font loaders that match by internal OpenType
    family/weight metadata rather than filename actually lose the replaced faces and render visibly
    different pixels. Returns a short description, or None if fewer than 2 distinct font files exist.
    """
    film_root = tool_copy / "visually-explain" / "film"
    if not film_root.is_dir():
        return None
    font_files = sorted(
        p for p in film_root.rglob("*")
        if p.is_file() and p.suffix.lower() in (".otf", ".ttf")
    )
    if len(font_files) < 2:
        return None
    orig_bytes = {p: p.read_bytes() for p in font_files}
    distinct = {}
    for p in font_files:
        h = hashlib.sha256(orig_bytes[p]).hexdigest()
        distinct.setdefault(h, []).append(p)
    if len(distinct) < 2:
        return None
    # Prefer a bold/heavy/italic/mono face as the sole surviving donor so regular body/label text changes
    def _donor_rank(p: Path) -> tuple[int, str]:
        lo = p.stem.lower()
        if any(k in lo for k in ("semibold", "bold", "heavy", "black")):
            return (0, p.name)
        if any(k in lo for k in ("italic", "oblique")):
            return (1, p.name)
        if "mono" in lo:
            return (2, p.name)
        return (3, p.name)

    ranked = sorted(font_files, key=_donor_rank)
    donor = ranked[0] if _donor_rank(ranked[0])[0] < 3 else font_files[-1]
    donor_bytes = orig_bytes[donor]
    changed = 0
    for target in font_files:
        if orig_bytes[target] != donor_bytes:
            target.write_bytes(donor_bytes)
            changed += 1
    return f"collapsed {changed} font file(s) to {donor.name}"


def _find_color_mutation_candidates(tool_copy: Path) -> list[tuple[Path, int, int, str, str]]:
    """Scan film/**/*.py for Python string literals containing #RRGGBB hex colour constants.

    Returns list of (file_path, char_offset_start, char_offset_end, old_hex, new_hex),
    prioritising render/style modules (e.g. cast.py, pictures/*.py) before other modules.
    """
    film_root = tool_copy / "visually-explain" / "film"
    if not film_root.is_dir():
        return []
    all_py = sorted(
        p for p in film_root.rglob("*.py")
        if "__pycache__" not in p.parts
    )
    non_render = set(_NON_RENDER_CANDIDATE_NAMES)

    def _priority(p: Path) -> tuple[int, str]:
        rel = p.relative_to(film_root).as_posix()
        if p.name in non_render:
            return (3, rel)
        if p.name == "cast.py":
            return (0, rel)
        if "pictures/" in rel or p.name in ("screens.py", "figure.py"):
            return (1, rel)
        return (2, rel)

    all_py.sort(key=_priority)
    candidates: list[tuple[Path, int, int, str, str]] = []
    seen_per_file: set[tuple[Path, str]] = set()
    for py_path in all_py:
        try:
            src = py_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        lines = src.splitlines(keepends=True)
        line_offsets: list[int] = [0]
        for ln in lines:
            line_offsets.append(line_offsets[-1] + len(ln))
        try:
            with open(py_path, "rb") as fh:
                for tok in tokenize.tokenize(fh.readline):
                    if tok.type != tokenize.STRING:
                        continue
                    srow, scol = tok.start
                    if srow - 1 >= len(line_offsets):
                        continue
                    tok_start = line_offsets[srow - 1] + scol
                    for m in _HEX_COLOR_RE.finditer(tok.string):
                        old_hex = m.group(0)
                        if (py_path, old_hex) in seen_per_file:
                            continue
                        seen_per_file.add((py_path, old_hex))
                        abs_s = tok_start + m.start()
                        abs_e = tok_start + m.end()
                        if src[abs_s:abs_e] == old_hex:
                            candidates.append((py_path, abs_s, abs_e, old_hex, _nudge_hex_color(old_hex)))
        except (OSError, tokenize.TokenError, IndentationError):
            continue
    return candidates


def _apply_color_candidate(cand: tuple[Path, int, int, str, str]) -> tuple[Path, str]:
    """Apply one colour candidate mutation, returning (path, original_text) for rollback."""
    py_path, start, end, old_hex, new_hex = cand
    orig = py_path.read_text(encoding="utf-8")
    assert orig[start:end] == old_hex
    py_path.write_text(orig[:start] + new_hex + orig[end:], encoding="utf-8")
    return py_path, orig


def _delete_last_sentence(film_dir: Path, ch_n: int) -> None:
    """Delete the final S line and all of its trailing '>' lines from chN.txt."""
    p = film_dir / f"ch{ch_n}.txt"
    lines = p.read_text().splitlines()
    last_s = max(i for i, l in enumerate(lines) if l.startswith("S "))
    end = last_s + 1
    while end < len(lines) and (lines[end].startswith("> ") or not lines[end].strip()):
        end += 1
    out = lines[:last_s] + lines[end:]
    p.write_text("\n".join(out).rstrip("\n") + "\n")


def _build_scenarios(
    primary_fixture: Path,
    screen_fixture: Path,
    figure_fixture: Path,
    eleven_cache_src: Path,
    seed: int | None,
    only: set[str] | None = None,
) -> list[dict]:
    meta = _parse_plan_meta(primary_fixture)
    screen_meta = _parse_plan_meta(screen_fixture)
    fig_meta = _parse_plan_meta(figure_fixture)
    # Canonical scenarios a..y ALWAYS use canonical selections (rng=None);
    # seeded variants ALWAYS run alongside them using variant_rng.
    rng = None
    variant_rng = random.Random(seed if seed is not None else 1)
    n_ch = meta["chapters"]
    want = lambda sid: (only is None) or (sid in only)
    scenarios = []

    edits_a = _find_safe_word_edits(primary_fixture, meta, SAME_LENGTH_SWAPS) if any(want(x) for x in ("a", "h", "m", "p")) else []

    # a. one word in one sentence, same length
    if want("a"):
        if not edits_a:
            raise RuntimeError(f"no safe same-length word edit found in {primary_fixture}")
        if rng is not None:
            ch_a, line_a, old_a, new_a = rng.choice(edits_a)
        else:
            ch3_edits = [e for e in edits_a if e[0] == min(3, n_ch)]
            ch_a, line_a, old_a, new_a = (ch3_edits or edits_a)[0]
        sent_a = _chapter_sentence_index(primary_fixture, ch_a, line_a)
        scenarios.append({
            "id": "a",
            "name": "one word changed, same length",
            "fixture": primary_fixture,
            "inspect_chapter": ch_a,
            "variant": f"ch{ch_a} s{sent_a}: {old_a!r} -> {new_a!r}",
            "apply": lambda d, c=ch_a, li=line_a, o=old_a, nw=new_a: _apply_word_swap(d, c, li, o, nw),
            "expectation": Expectation(
                chapter_words=(
                    f"speak: ch{ch_a} changed sentence only; stage, frames, audio, file: ch{ch_a} only; "
                    f"drawings and other chapters: none; join: yes"
                ),
                sentence_words=(
                    f"speak: ch{ch_a} sentence {sent_a} only; stage, audio, file: ch{ch_a} only; "
                    f"frames: only ch{ch_a} sentence {sent_a} if timing unchanged else from sentence {sent_a} on; join: yes"
                ),
                chapter_steps=frozenset({
                    f"ch{ch_a} speak", f"ch{ch_a} stage", f"ch{ch_a} frames",
                    f"ch{ch_a} audio", f"ch{ch_a} file", "film",
                }),
                sentence_checks={
                    "spoken_sentences": (ch_a, [sent_a]),
                    "frame_scope": (ch_a, f"sentence {sent_a} (or from {sent_a} on if duration changed)"),
                },
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # b. one word, longer sentence (timing moves)
    if want("b"):
        edits_b = _find_safe_word_edits(
            primary_fixture, meta, LONGER_EXPANSIONS, require_not_last=True, max_added_words=4,
        )
        if not edits_b:
            raise RuntimeError(f"no safe timing-shift edit found in {primary_fixture}")
        if rng is not None:
            ch_b, line_b, old_b, new_b = rng.choice(edits_b)
        else:
            ch2_edits = [e for e in edits_b if e[0] == min(2, n_ch)]
            ch_b, line_b, old_b, new_b = (ch2_edits or edits_b)[0]
        sent_b = _chapter_sentence_index(primary_fixture, ch_b, line_b)
        scenarios.append({
            "id": "b",
            "name": "one word, longer sentence",
            "fixture": primary_fixture,
            "inspect_chapter": ch_b,
            "variant": f"ch{ch_b} s{sent_b}: {old_b!r} -> {new_b!r}",
            "apply": lambda d, c=ch_b, li=line_b, o=old_b, nw=new_b: _apply_word_swap(d, c, li, o, nw),
            "expectation": Expectation(
                chapter_words=(
                    f"speak: ch{ch_b} changed sentence only; stage, frames, audio, file: ch{ch_b} only; "
                    f"drawings and other chapters: none; join: yes"
                ),
                sentence_words=(
                    f"speak: ch{ch_b} sentence {sent_b} only; stage, audio, file: ch{ch_b} only; "
                    f"frames: ch{ch_b} from sentence {sent_b} to end (timing moved); join: yes"
                ),
                chapter_steps=frozenset({
                    f"ch{ch_b} speak", f"ch{ch_b} stage", f"ch{ch_b} frames",
                    f"ch{ch_b} audio", f"ch{ch_b} file", "film",
                }),
                sentence_checks={
                    "spoken_sentences": (ch_b, [sent_b]),
                    "frame_scope": (ch_b, f"from sentence {sent_b} onward"),
                },
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # c. a sentence added at a chapter's end
    if want("c"):
        extra_sentences = [
            "That simple habit keeps every later decision clear.",
            "This calm check keeps every later result steady.",
            "That plain rule keeps every next decision honest.",
        ]
        qualifying_c = [
            n for n in range(1, n_ch + 1)
            if meta["chapter_word_counts"][n] <= 175 and meta["chapter_last_beat_words"][n] <= 60
        ]
        if not qualifying_c:
            raise RuntimeError(f"no chapter with word headroom for scenario c in {primary_fixture}")
        if rng is not None:
            ch_c = rng.choice(qualifying_c)
            added_c = rng.choice(extra_sentences)
        else:
            ch_c = 4 if 4 in qualifying_c else qualifying_c[0]
            added_c = extra_sentences[0]
        new_sent_idx = _chapter_sentence_count(primary_fixture, ch_c)

        def apply_c(d: Path, c: int = ch_c, text: str = added_c) -> None:
            p = d / f"ch{c}.txt"
            body = p.read_text().rstrip("\n")
            p.write_text(f"{body}\nS {text}\n> hold\n")

        scenarios.append({
            "id": "c",
            "name": "sentence added at chapter end",
            "fixture": primary_fixture,
            "inspect_chapter": ch_c,
            "variant": f"ch{ch_c} append s{new_sent_idx}",
            "apply": apply_c,
            "expectation": Expectation(
                chapter_words=(
                    f"speak: ch{ch_c} added sentence only; stage, frames, audio, file: ch{ch_c} only; "
                    f"drawings and other chapters: none; join: yes"
                ),
                sentence_words=(
                    f"speak: ch{ch_c} sentence {new_sent_idx} only; stage, audio, file: ch{ch_c} only; "
                    f"frames: ch{ch_c} added tail only; join: yes"
                ),
                chapter_steps=frozenset({
                    f"ch{ch_c} speak", f"ch{ch_c} stage", f"ch{ch_c} frames",
                    f"ch{ch_c} audio", f"ch{ch_c} file", "film",
                }),
                sentence_checks={
                    "spoken_sentences": (ch_c, [new_sent_idx]),
                    "frame_scope": (ch_c, f"tail from sentence {new_sent_idx}"),
                },
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # d. one change line (a pose, a `>` line) in one chapter
    if want("d"):
        pose_edits = _find_pose_edits(primary_fixture, meta)
        if not pose_edits:
            raise RuntimeError(f"no safe pose edit found in {primary_fixture}")
        if rng is not None:
            ch_d, line_d, cid_d, old_p, new_p = rng.choice(pose_edits)
        else:
            ch3_poses = [e for e in pose_edits if e[0] == min(3, n_ch)]
            ch_d, line_d, cid_d, old_p, new_p = (ch3_poses or pose_edits)[0]
        scenarios.append({
            "id": "d",
            "name": "one pose change line",
            "fixture": primary_fixture,
            "inspect_chapter": ch_d,
            "variant": f"ch{ch_d} L{line_d + 1}: {cid_d}.{old_p} -> {cid_d}.{new_p}",
            "apply": lambda d, c=ch_d, li=line_d, o=old_p, nw=new_p: _apply_pose_swap(d, c, li, o, nw),
            "expectation": Expectation(
                chapter_words=(
                    f"speak: none; drawings: none; audio: none; stage, frames, file: ch{ch_d} only; "
                    f"other chapters: none; join: yes"
                ),
                sentence_words=(
                    f"speak: none; drawings: none; audio: none; stage, file: ch{ch_d} only; "
                    f"frames: ch{ch_d} segments affected by {cid_d} pose change only; join: yes"
                ),
                chapter_steps=frozenset({
                    f"ch{ch_d} stage", f"ch{ch_d} frames", f"ch{ch_d} file", "film",
                }),
                sentence_checks={
                    "frame_scope": (ch_d, f"frames where {cid_d} pose differs"),
                },
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # e. one drawing in cast/
    if want("e"):
        drawn_members = [
            cid for cid, chs in sorted(meta["member_chapters"].items())
            if cid not in meta["screens"] and (primary_fixture / "cast" / f"{cid}.txt").is_file()
        ]
        if not drawn_members:
            raise RuntimeError(f"no cast/*.txt drawing found in {primary_fixture}")
        if rng is not None:
            cid_e = rng.choice(drawn_members)
        else:
            cid_e = min(drawn_members, key=lambda c: (len(meta["member_chapters"][c]), c))
        chs_e = sorted(meta["member_chapters"][cid_e])

        def apply_e(d: Path, cid: str = cid_e) -> None:
            p = d / "cast" / f"{cid}.txt"
            lines = p.read_text().splitlines()
            insert_at = next((i for i, l in enumerate(lines) if l.startswith("pose ")), len(lines))
            lines.insert(insert_at, "circle 96 96 8 f=accent")
            p.write_text("\n".join(lines) + "\n")

        steps_e = {f"draw {cid_e}", "film"}
        for k in chs_e:
            steps_e |= {f"ch{k} stage", f"ch{k} frames", f"ch{k} file"}
        scenarios.append({
            "id": "e",
            "name": "one drawing in cast/",
            "fixture": primary_fixture,
            "inspect_chapter": chs_e[0],
            "variant": f"cast/{cid_e}.txt (used in ch {','.join(map(str, chs_e))})",
            "apply": apply_e,
            "expectation": Expectation(
                chapter_words=(
                    f"draw: {cid_e} only; speak: none; audio: none; "
                    f"stage, frames, file: chapters {chs_e} only; join: yes"
                ),
                sentence_words=(
                    f"draw: {cid_e} only; speak: none; audio: none; "
                    f"frames: only frames showing {cid_e} in chapters {chs_e}; join: yes"
                ),
                chapter_steps=frozenset(steps_e),
                sentence_checks={
                    "frame_scope": (chs_e[0], f"frames where {cid_e} appears"),
                },
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # f. the look or the ground in the plan
    old_look = meta["look"]
    if want("f"):
        paper_looks = ["paper | warm, calm", "paper | crisp, clear", "paper | steady, light"]
        night_looks = ["| precise, calm", "| quiet, steady"]
        look_choices = night_looks if old_look.lower().startswith("paper") else paper_looks
        new_look = rng.choice(look_choices) if rng is not None else look_choices[0]

        def apply_f(d: Path, lk: str = new_look) -> None:
            p = d / "plan.txt"
            lines = p.read_text().splitlines()
            out = [f"L {lk}" if l.startswith("L ") else l for l in lines]
            p.write_text("\n".join(out) + "\n")

        steps_f = {"film"}
        for k in range(1, n_ch + 1):
            steps_f |= {f"ch{k} stage", f"ch{k} frames", f"ch{k} file"}
        scenarios.append({
            "id": "f",
            "name": "plan look or ground",
            "fixture": primary_fixture,
            "inspect_chapter": 1,
            "variant": f"L {old_look!r} -> {new_look!r}",
            "apply": apply_f,
            "expectation": Expectation(
                chapter_words=(
                    f"speak: none; drawings: none; audio: none; "
                    f"stage, frames, file: all chapters 1..{n_ch}; join: yes"
                ),
                sentence_words=(
                    f"speak: none; drawings: none; audio: none; "
                    f"stage, frames, file: all frames of chapters 1..{n_ch}; join: yes"
                ),
                chapter_steps=frozenset(steps_f),
                sentence_checks={},
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # g. the plan's title alone (early cutoff when cast.look palette is unchanged)
    if want("g"):
        old_title = meta["title"]
        has_bar = "|" in old_look
        head_before_bar = old_look.partition("|")[0].strip() if has_bar else ""
        new_title = f"{old_title} (revised)"
        if has_bar and not head_before_bar:
            want_bucket = _night_accent_bucket(old_title)
            start_k = rng.randint(1, 200) if rng is not None else 1
            for k in range(start_k, start_k + 500):
                cand = f"{old_title} — draft {k}"
                if _night_accent_bucket(cand) == want_bucket:
                    new_title = cand
                    break
        elif rng is not None:
            new_title = f"{old_title} — draft {rng.randint(1, 999)}"

        def apply_g(d: Path, title: str = new_title) -> None:
            p = d / "plan.txt"
            lines = p.read_text().splitlines()
            assert lines[0].startswith("T "), "expected T line first in plan.txt"
            lines[0] = f"T {title}"
            p.write_text("\n".join(lines) + "\n")

        scenarios.append({
            "id": "g",
            "name": "plan title alone",
            "fixture": primary_fixture,
            "inspect_chapter": 1,
            "variant": f"T -> {new_title!r}",
            "apply": apply_g,
            "expectation": Expectation(
                chapter_words="nothing visual rebuilds, nothing spoken, no mp4 rewritten (early cutoff after look)",
                sentence_words="nothing visual rebuilds, nothing spoken, no mp4 rewritten (early cutoff after look)",
                chapter_steps=frozenset(),
                sentence_checks={},
                expect_mp4_untouched=True,
                expect_differs_from_base=False,
            ),
        })

    # h. chapter 1 of five changed (others untouched unless stage._grow makes them depend on it)
    if want("h"):
        ch1_edits = [e for e in edits_a if e[0] == 1]
        if not ch1_edits:
            raise RuntimeError(f"no safe word edit found in ch1 of {primary_fixture}")
        ch_h, line_h, old_h, new_h = rng.choice(ch1_edits) if rng is not None else ch1_edits[0]
        sent_h = _chapter_sentence_index(primary_fixture, ch_h, line_h)
        scenarios.append({
            "id": "h",
            "name": "chapter 1 of five changed",
            "fixture": primary_fixture,
            "inspect_chapter": 1,
            "variant": f"ch1 s{sent_h}: {old_h!r} -> {new_h!r} (screens={len(meta['screens'])})",
            "apply": lambda d, c=ch_h, li=line_h, o=old_h, nw=new_h: _apply_word_swap(d, c, li, o, nw),
            "expectation": Expectation(
                chapter_words=(
                    f"speak: ch1 changed sentence only; stage, frames, audio, file: ch1 only; "
                    f"ch2..ch{n_ch} untouched (no stage._grow change); drawings: none; join: yes"
                ),
                sentence_words=(
                    f"speak: ch1 sentence {sent_h} only; stage, audio, file: ch1 only; "
                    f"frames: ch1 sentence {sent_h} (or onward if timing moved); ch2..ch{n_ch} untouched; join: yes"
                ),
                chapter_steps=frozenset({
                    "ch1 speak", "ch1 stage", "ch1 frames", "ch1 audio", "ch1 file", "film",
                }),
                sentence_checks={
                    "spoken_sentences": (1, [sent_h]),
                    "frame_scope": (1, f"sentence {sent_h} (or onward if timing moved)"),
                },
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # i. a non-render tool file gets a comment on a throwaway copy (source-independent lookup)
    if want("i"):
        comment_tag = f"seed-{rng.randint(1, 99999)}" if rng is not None else "canonical"

        def mutate_tool_i(tool_copy: Path, tag: str = comment_tag) -> str | None:
            target = _find_non_render_tool_file(tool_copy)
            if target is None:
                return None
            target.write_text(target.read_text(encoding="utf-8") + f"\n# harmless comment ({tag})\n", encoding="utf-8")
            return f"{target.relative_to(tool_copy).as_posix()} comment ({tag})"

        scenarios.append({
            "id": "i",
            "name": "non-render tool file comment",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": f"non-render tool file comment ({comment_tag})",
            "apply": lambda d: None,
            "mutate_tool": mutate_tool_i,
            "strict_noop": True,
            "expectation": Expectation(
                chapter_words="nothing rebuilt; chN.mp4 and film.mp4 bytes and mtimes untouched",
                sentence_words="nothing rebuilt; chN.mp4 and film.mp4 bytes and mtimes untouched",
                chapter_steps=frozenset(),
                sentence_checks={},
                expect_mp4_untouched=True,
                expect_differs_from_base=False,
            ),
        })

    # j. a font file changed (throwaway tool copy; discovered by *.otf/*.ttf glob)
    if want("j"):
        def mutate_tool_j(tool_copy: Path) -> str | None:
            return _mutate_tool_fonts(tool_copy)

        fig_chs = fig_meta["chapters"]
        steps_j = {"film"}
        for k in range(1, fig_chs + 1):
            steps_j |= {f"ch{k} stage", f"ch{k} frames", f"ch{k} file"}
        scenarios.append({
            "id": "j",
            "name": "font file changed",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": "rotate discovered film/**/*.otf|ttf font files",
            "apply": lambda d: None,
            "mutate_tool": mutate_tool_j,
            "expectation": Expectation(
                chapter_words=(
                    "speak: none; drawings: none; audio: none; "
                    "stage, frames, file: rebuilt for chapters set in font; join: yes; output differs from base"
                ),
                sentence_words=(
                    "speak: none; drawings: none; audio: none; "
                    "all frames set in changed font rebuilt; join: yes; output differs from base"
                ),
                chapter_steps=frozenset(steps_j),
                sentence_checks={},
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # k. switch of voice in voice.txt between local and kept ElevenLabs answers (offline, no key)
    if want("k"):
        eleven_line = "elevenlabs spuds eleven_v4 stability=0.5 similarity_boost=0.75\n"
        reverse_k = bool(rng is not None and rng.randint(0, 1) == 1)

        def setup_k(d: Path, rev: bool = reverse_k, src: Path = eleven_cache_src) -> None:
            shutil.copytree(src, d / "elevenlabs_cache")
            if rev:
                (d / "voice.txt").write_text(eleven_line)

        def apply_k(d: Path, rev: bool = reverse_k) -> None:
            (d / "voice.txt").write_text("local\n" if rev else eleven_line)

        unavail_k = (
            f"kept ElevenLabs cache not found at {eleven_cache_src}"
            if not eleven_cache_src.is_dir()
            else None
        )

        scenarios.append({
            "id": "k",
            "name": "voice.txt switch (offline)",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": "elevenlabs -> local" if reverse_k else "local -> elevenlabs (kept cache)",
            "setup_base": setup_k,
            "apply": apply_k,
            "offline_eleven": True,
            "unavailable": unavail_k,
            "expectation": Expectation(
                chapter_words=(
                    "speak: ch1 from kept cache (0 paid, no network); drawings: none; "
                    "stage, frames, audio, file: ch1; join: yes"
                ),
                sentence_words=(
                    "speak: ch1 all sentences under new voice (0 paid); drawings: none; "
                    "stage, frames, audio, file: ch1; join: yes"
                ),
                chapter_steps=frozenset({
                    "ch1 speak", "ch1 stage", "ch1 frames", "ch1 audio", "ch1 file", "film",
                }),
                sentence_checks={},
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # l. render twice with no change
    if want("l"):
        scenarios.append({
            "id": "l",
            "name": "no-op second render",
            "fixture": primary_fixture,
            "inspect_chapter": 1,
            "variant": "unchanged",
            "apply": lambda d: None,
            "strict_noop": True,
            "expectation": Expectation(
                chapter_words="nothing rebuilt; chN.mp4 and film.mp4 bytes and mtimes untouched",
                sentence_words="nothing rebuilt; chN.mp4 and film.mp4 bytes and mtimes untouched",
                chapter_steps=frozenset(),
                sentence_checks={},
                expect_mp4_untouched=True,
                expect_differs_from_base=False,
            ),
        })

    # m. undo: apply a change, render, revert it, render
    if want("m"):
        if not edits_a:
            raise RuntimeError(f"no safe same-length word edit found in {primary_fixture}")
        if rng is not None:
            ch_m, line_m, old_m, new_m = rng.choice(edits_a)
        else:
            ch3_edits = [e for e in edits_a if e[0] == min(3, n_ch)]
            ch_m, line_m, old_m, new_m = (ch3_edits or edits_a)[0]
        sent_m = _chapter_sentence_index(primary_fixture, ch_m, line_m)
        scenarios.append({
            "id": "m",
            "name": "undo change and revert",
            "fixture": primary_fixture,
            "inspect_chapter": ch_m,
            "variant": f"ch{ch_m} s{sent_m}: {old_m!r} -> {new_m!r} -> {old_m!r}",
            "apply": lambda d, c=ch_m, li=line_m, o=old_m, nw=new_m: _apply_word_swap(d, c, li, o, nw),
            "undo_revert": True,
            "expectation": Expectation(
                chapter_words=(
                    f"speak: none; drawings: none; stage, frames, audio: none (base ch{ch_m} kept in cache); "
                    f"file: ch{ch_m} restored from cache; join: yes; output equals base byte for byte"
                ),
                sentence_words=(
                    f"speak: none; drawings: none; stage, frames, audio: none (base ch{ch_m} kept in cache); "
                    f"file: ch{ch_m} restored from cache; join: yes; output equals base byte for byte"
                ),
                chapter_steps=frozenset({f"ch{ch_m} file", "film"}),
                sentence_checks={},
                expect_mp4_untouched=False,
                expect_differs_from_base=False,
            ),
        })

    # n. shared window value in ch4 growing the window across all chapters (five-chapter-screen)
    if want("n"):
        def apply_n(d: Path) -> None:
            p = d / "ch4.txt"
            txt = p.read_text()
            old = "> map.figures (pictures/figure.py) @adds"
            new = "> map.figures (VISUALLY-EXPLAIN/FILM/PICTURES/FIGURE.PY) @adds"
            assert old in txt, f"expected {old!r} in {p}"
            p.write_text(txt.replace(old, new, 1))

        sc_chs = screen_meta["chapters"]
        steps_n = {"film"} | {f"ch{k} {st}" for k in range(1, sc_chs + 1) for st in ("stage", "frames", "file")}
        scenarios.append({
            "id": "n",
            "name": "shared window ch4 grows map",
            "fixture": screen_fixture,
            "inspect_chapter": 1,
            "variant": "ch4 map.figures -> 40-char value (grows W map across all 5 chapters)",
            "apply": apply_n,
            "expectation": Expectation(
                chapter_words="ch1..5 frames & file rebuilt (W map grew); speak & audio: none; join: yes",
                sentence_words="only frames showing W map across ch1..5; speak & audio: none; join: yes",
                chapter_steps=frozenset(steps_n),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # o. shared window value in ch4 fitting inside the existing window (five-chapter-screen)
    if want("o"):
        def apply_o(d: Path) -> None:
            p = d / "ch4.txt"
            txt = p.read_text()
            old = "> map.figures (pictures/figure.py) @adds"
            new = "> map.figures (film/figure.py) @adds"
            assert old in txt, f"expected {old!r} in {p}"
            p.write_text(txt.replace(old, new, 1))

        scenarios.append({
            "id": "o",
            "name": "shared window ch4 fits map",
            "fixture": screen_fixture,
            "inspect_chapter": 4,
            "variant": "ch4 map.figures -> 'film/figure.py' (fits W map; ch1,2,3,5 unchanged)",
            "apply": apply_o,
            "expectation": Expectation(
                chapter_words="ch4 frames & file only (early cutoff for ch1,2,3,5); speak & audio: none; join: yes",
                sentence_words="only affected frames in ch4; ch1,2,3,5 untouched; speak & audio: none; join: yes",
                chapter_steps=frozenset({"ch4 stage", "ch4 frames", "ch4 file", "film"}),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # p. two edits at once in two chapters
    if want("p"):
        if not edits_a:
            raise RuntimeError(f"no safe word edit found for scenario p in {primary_fixture}")
        ch2_w = [e for e in edits_a if e[0] == min(2, n_ch)]
        e1 = (ch2_w or edits_a)[0]
        poses_p = _find_pose_edits(primary_fixture, meta)
        ch4_p = [e for e in poses_p if e[0] != e1[0] and e[0] == min(4, n_ch)]
        other_p = [e for e in poses_p if e[0] != e1[0]]
        if ch4_p or other_p:
            e2 = (ch4_p or other_p)[0]
            def apply_p(d: Path, w1=e1, p2=e2) -> None:
                _apply_word_swap(d, w1[0], w1[1], w1[2], w1[3])
                _apply_pose_swap(d, p2[0], p2[1], p2[3], p2[4])
            var_p = f"ch{e1[0]} word {e1[2]!r}->{e1[3]!r} + ch{e2[0]} pose {e2[2]}.{e2[3]}->{e2[4]}"
            steps_p = {
                f"ch{e1[0]} speak", f"ch{e1[0]} stage", f"ch{e1[0]} frames", f"ch{e1[0]} audio", f"ch{e1[0]} file",
                f"ch{e2[0]} stage", f"ch{e2[0]} frames", f"ch{e2[0]} file", "film",
            }
        else:
            other_w = [e for e in edits_a if e[0] != e1[0]] or [e for e in edits_a if e != e1]
            e2 = other_w[0]
            def apply_p(d: Path, w1=e1, w2=e2) -> None:
                _apply_word_swap(d, w1[0], w1[1], w1[2], w1[3])
                _apply_word_swap(d, w2[0], w2[1], w2[2], w2[3])
            var_p = f"ch{e1[0]} {e1[2]!r}->{e1[3]!r} + ch{e2[0]} {e2[2]!r}->{e2[3]!r}"
            steps_p = {
                f"ch{e1[0]} speak", f"ch{e1[0]} stage", f"ch{e1[0]} frames", f"ch{e1[0]} audio", f"ch{e1[0]} file",
                f"ch{e2[0]} speak", f"ch{e2[0]} stage", f"ch{e2[0]} frames", f"ch{e2[0]} audio", f"ch{e2[0]} file",
                "film",
            }
        scenarios.append({
            "id": "p",
            "name": "two edits in two chapters",
            "fixture": primary_fixture,
            "inspect_chapter": e1[0],
            "variant": var_p,
            "apply": apply_p,
            "expectation": Expectation(
                chapter_words="only the two edited chapters rebuild; other chapters untouched; film joins once",
                sentence_words="only edited sentence/frames in the two chapters; nothing runs twice",
                chapter_steps=frozenset(steps_p),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # q. a sentence deleted
    if want("q"):
        ch_q = 4 if n_ch >= 4 else n_ch
        scenarios.append({
            "id": "q",
            "name": "sentence deleted",
            "fixture": primary_fixture,
            "inspect_chapter": ch_q,
            "variant": f"ch{ch_q} delete last sentence",
            "apply": lambda d, c=ch_q: _delete_last_sentence(d, c),
            "expectation": Expectation(
                chapter_words=f"speak: none; ch{ch_q} stage, frames, audio, file; join: yes",
                sentence_words=f"speak: none; ch{ch_q} changed tail frames & audio & file; join: yes",
                chapter_steps=frozenset({f"ch{ch_q} stage", f"ch{ch_q} frames", f"ch{ch_q} audio", f"ch{ch_q} file", "film"}),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # r. a chapter file missing (tool must refuse and deliver nothing stale)
    if want("r"):
        ch_r = min(3, n_ch)
        scenarios.append({
            "id": "r",
            "name": "missing chapter file refused",
            "fixture": primary_fixture,
            "inspect_chapter": 1,
            "variant": f"delete ch{ch_r}.txt (must refuse, deliver nothing stale)",
            "apply": lambda d, c=ch_r: (d / f"ch{c}.txt").unlink(),
            "expect_refusal": True,
            "expectation": Expectation(
                chapter_words="render exits non-zero; no stale mp4/film.json delivered",
                sentence_words="render exits non-zero; no stale mp4/film.json delivered",
                chapter_steps=frozenset(),
                expect_mp4_untouched=True,
                expect_differs_from_base=False,
            ),
        })

    # s. build killed mid-flight (SIGKILL to process group on first wrapper-log line) then rerun
    if want("s"):
        fig_edits = _find_safe_word_edits(figure_fixture, fig_meta, SAME_LENGTH_SWAPS)
        assert fig_edits, f"no safe word edit found in {figure_fixture}"
        ch_s, li_s, old_s, new_s = fig_edits[0]
        scenarios.append({
            "id": "s",
            "name": "SIGKILL mid-build then rerun",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": f"ch1 {old_s!r}->{new_s!r}, SIGKILL pgrp on first wrapper-log line then rerun",
            "apply": lambda d, c=ch_s, li=li_s, o=old_s, nw=new_s: _apply_word_swap(d, c, li, o, nw),
            "sigkill_resume": True,
            "expectation": Expectation(
                chapter_words="after SIGKILL, rerun finishes cleanly and equals isolated clean build",
                sentence_words="after SIGKILL, rerun finishes cleanly and equals isolated clean build",
                chapter_steps=frozenset({"ch1 speak", "ch1 stage", "ch1 frames", "ch1 audio", "ch1 file", "film"}),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # t. two concurrent renders in one folder
    if want("t"):
        fig_edits = _find_safe_word_edits(figure_fixture, fig_meta, SAME_LENGTH_SWAPS)
        assert fig_edits, f"no safe word edit found in {figure_fixture}"
        ch_t, li_t, old_t, new_t = fig_edits[0]
        scenarios.append({
            "id": "t",
            "name": "two concurrent renders",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": f"2x render at once on ch1 {old_t!r}->{new_t!r}",
            "apply": lambda d, c=ch_t, li=li_t, o=old_t, nw=new_t: _apply_word_swap(d, c, li, o, nw),
            "concurrent_renders": True,
            "expectation": Expectation(
                chapter_words="both concurrent renders terminate cleanly and final output equals clean",
                sentence_words="both concurrent renders terminate cleanly and final output equals clean",
                chapter_steps=frozenset({"ch1 speak", "ch1 stage", "ch1 frames", "ch1 audio", "ch1 file", "film"}),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # u. figure SVG edited
    if want("u"):
        def apply_u(d: Path) -> None:
            p = d / "cast" / "dns.svg"
            txt = p.read_text()
            old = 'fill="accent2" stroke="ink" stroke-width="5"'
            new = 'fill="accent2" stroke="ink" stroke-width="9"'
            assert old in txt, f"expected {old!r} in {p}"
            p.write_text(txt.replace(old, new, 1))

        scenarios.append({
            "id": "u",
            "name": "figure SVG edited",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": "cast/dns.svg resolver stroke-width 5 -> 9",
            "apply": apply_u,
            "expectation": Expectation(
                chapter_words="speak & audio: none; ch1 stage, frames, file; join: yes",
                sentence_words="speak & audio: none; only changed figure frames in ch1; join: yes",
                chapter_steps=frozenset({"ch1 stage", "ch1 frames", "ch1 file", "film"}),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # v. code block edited (five-chapter-screen)
    if want("v"):
        def apply_v(d: Path) -> None:
            p = d / "plan.txt"
            txt = p.read_text()
            old = "\n  --minutes 1 --out /tmp/f"
            new = "\n  --minutes 1 --out /tmp/g"
            assert old in txt, f"expected {old!r} in {p}"
            p.write_text(txt.replace(old, new, 1))

        scenarios.append({
            "id": "v",
            "name": "code block edited",
            "fixture": screen_fixture,
            "inspect_chapter": 1,
            "variant": "plan.txt K command '--out /tmp/f' -> '--out /tmp/g' (used only in ch1)",
            "apply": apply_v,
            "expectation": Expectation(
                chapter_words="ch1 frames & file only (ch2..5 untouched); speak: none; join: yes",
                sentence_words="only frames showing K command in ch1; ch2..5 untouched; join: yes",
                chapter_steps=frozenset({"ch1 stage", "ch1 frames", "ch1 file", "film"}),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # w. no-op edit ignored by chapter grammar (trailing spaces)
    if want("w"):
        ch_w = min(2, n_ch)

        def apply_w(d: Path, c: int = ch_w) -> None:
            p = d / f"ch{c}.txt"
            lines = p.read_text().splitlines()
            out = [ln + "   " if ln.startswith("S ") else ln for ln in lines]
            p.write_text("\n".join(out) + "\n\n")

        scenarios.append({
            "id": "w",
            "name": "no-op whitespace edit",
            "fixture": primary_fixture,
            "inspect_chapter": ch_w,
            "variant": f"ch{ch_w}.txt trailing spaces & blank line (ignored by parser)",
            "apply": apply_w,
            "strict_noop": True,
            "expectation": Expectation(
                chapter_words="nothing costly runs (early cutoff after parse/stage); mp4s untouched",
                sentence_words="nothing costly runs (early cutoff after parse/stage); mp4s untouched",
                chapter_steps=frozenset(),
                expect_mp4_untouched=True,
                expect_differs_from_base=False,
            ),
        })

    # x. render-source colour constant discovered across film/**/*.py and mutated until output changes
    if want("x"):
        scenarios.append({
            "id": "x",
            "name": "render-source constant changed",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": "discovered #RRGGBB constant in film/**/*.py (must rebuild & equal copy clean)",
            "apply": lambda d: None,
            "mutate_tool_color_search": True,
            "expectation": Expectation(
                chapter_words="speak & audio: none; ch1 frames & file rebuilt; join: yes; equals copy clean",
                sentence_words="speak & audio: none; ch1 frames & file rebuilt; join: yes; equals copy clean",
                chapter_steps=frozenset({"ch1 stage", "ch1 frames", "ch1 file", "film"}),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # y. ElevenLabs film: last sentence deleted (every remaining sentence has a kept answer: 0 network calls)
    if want("y"):
        eleven_line_y = "elevenlabs spuds eleven_v4 stability=0.5 similarity_boost=0.75\n"

        def setup_y(d: Path, src: Path = eleven_cache_src) -> None:
            shutil.copytree(src, d / "elevenlabs_cache")
            (d / "voice.txt").write_text(eleven_line_y)

        unavail_y = (
            f"kept ElevenLabs cache not found at {eleven_cache_src}"
            if not eleven_cache_src.is_dir()
            else None
        )
        scenarios.append({
            "id": "y",
            "name": "ElevenLabs last sentence deleted",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": "elevenlabs ch1 delete last sentence (0 calls, cache untouched)",
            "setup_base": setup_y,
            "base_key": "eleven_base",
            "apply": lambda d: _delete_last_sentence(d, 1),
            "offline_eleven": True,
            "unavailable": unavail_y,
            "expectation": Expectation(
                chapter_words="speak: none (0 network calls, kept answers unchanged); ch1 frames, audio, file; join: yes",
                sentence_words="speak: none (0 network calls); ch1 tail frames, audio, file; join: yes",
                chapter_steps=frozenset({"ch1 stage", "ch1 frames", "ch1 audio", "ch1 file", "film"}),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    # Seeded variants ALWAYS included alongside canonical cases
    if want("a_s"):
        sc_edits = _find_safe_word_edits(screen_fixture, screen_meta, SAME_LENGTH_SWAPS)
        assert sc_edits, f"no safe same-length word edit found in {screen_fixture}"
        ch_as, li_as, old_as, new_as = variant_rng.choice(sc_edits)
        sent_as = _chapter_sentence_index(screen_fixture, ch_as, li_as)
        scenarios.append({
            "id": "a_s",
            "name": "seeded word swap (screen)",
            "fixture": screen_fixture,
            "inspect_chapter": ch_as,
            "variant": f"seed={seed if seed is not None else 1} ch{ch_as} s{sent_as}: {old_as!r} -> {new_as!r}",
            "apply": lambda d, c=ch_as, li=li_as, o=old_as, nw=new_as: _apply_word_swap(d, c, li, o, nw),
            "expectation": Expectation(
                chapter_words=f"speak/stage/frames/audio/file: ch{ch_as} only; join: yes",
                sentence_words=f"speak: ch{ch_as} s{sent_as}; frames: changed frames in ch{ch_as}; join: yes",
                chapter_steps=frozenset({
                    f"ch{ch_as} speak", f"ch{ch_as} stage", f"ch{ch_as} frames",
                    f"ch{ch_as} audio", f"ch{ch_as} file", "film",
                }),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    if want("k_r"):
        eleven_line_kr = "elevenlabs spuds eleven_v4 stability=0.5 similarity_boost=0.75\n"

        def setup_kr(d: Path, src: Path = eleven_cache_src) -> None:
            shutil.copytree(src, d / "elevenlabs_cache")
            (d / "voice.txt").write_text(eleven_line_kr)

        unavail_kr = (
            f"kept ElevenLabs cache not found at {eleven_cache_src}"
            if not eleven_cache_src.is_dir()
            else None
        )
        scenarios.append({
            "id": "k_r",
            "name": "voice.txt reverse (offline)",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": "elevenlabs -> local (0 calls, kept cache untouched)",
            "setup_base": setup_kr,
            "base_key": "eleven_base",
            "apply": lambda d: (d / "voice.txt").write_text("local\n"),
            "offline_eleven": True,
            "unavailable": unavail_kr,
            "expectation": Expectation(
                chapter_words="speak: ch1 local (0 network calls); ch1 stage, frames, audio, file; join: yes",
                sentence_words="speak: ch1 all sentences local; ch1 stage, frames, audio, file; join: yes",
                chapter_steps=frozenset({"ch1 speak", "ch1 stage", "ch1 frames", "ch1 audio", "ch1 file", "film"}),
                expect_mp4_untouched=False,
                expect_differs_from_base=True,
            ),
        })

    return scenarios


def _empty_derived() -> DerivedPermission:
    return DerivedPermission(
        spoken_sentences={},
        chapter_sentence_counts={},
        necessary_frames={},
        frame_runs={},
        chapter_total_frames={},
        frame_diff_source={},
        sound_changed=[],
        file_changed=[],
        film_changed=False,
        permitted_costly=frozenset(),
        permitted_cheap=frozenset(),
        summary="unavailable",
    )


def _partition_scenarios_by_phase(
    scenarios: list[dict],
    phase: str,
) -> tuple[list[dict], list[dict]]:
    """Return (correctness_parallel_scenarios, time_serial_scenarios) for `--phase`.

    - correctness: all scenarios run 3-way parallel, untimed.
    - time: only budgeted scenarios run serially under load gate.
    - all: non-budgeted scenarios run first (3-way parallel, untimed), then budgeted
      scenarios run serially under load gate (checking both correctness and time).
    """
    if phase == "correctness":
        return list(scenarios), []
    if phase == "time":
        return [], [sc for sc in scenarios if sc["id"] in BUDGETED_SCENARIO_IDS]
    if phase == "all":
        corr = [sc for sc in scenarios if sc["id"] not in BUDGETED_SCENARIO_IDS]
        timed = [sc for sc in scenarios if sc["id"] in BUDGETED_SCENARIO_IDS]
        return corr, timed
    raise ValueError(f"unknown phase {phase!r}: expected 'correctness', 'time', or 'all'")


def _run_scenario(
    sc: dict,
    inc_runner: ToolRunner,
    clean_runner: ToolRunner,
    base_cache: dict[tuple, dict],
    clean_base_cache: dict[tuple, dict],
    work_root: Path,
    repeat: int,
    require_inspect: bool = True,
    reverse_order: bool = False,
    budget: dict[str, float] | None = None,
    load_gate: float = LOAD_GATE,
    check_time: bool = True,
    base_cache_locks: _KeyedLock | None = None,
    clean_base_cache_locks: _KeyedLock | None = None,
    keep_inc_dir: bool = True,
) -> tuple[ScenarioResult, Path | None]:
    fixture = sc["fixture"].resolve()
    exp: Expectation = sc["expectation"]

    if sc.get("unavailable"):
        res = ScenarioResult(
            id=sc["id"],
            name=sc["name"],
            fixture=fixture.name,
            variant=sc["variant"],
            expectation=exp,
            derived=_empty_derived(),
            ran_steps=[],
            ran_build_steps=[],
            duplicate_steps=[],
            unexpected_steps=[],
            missing_steps=[],
            unobservable=[],
            chapter_minimal=False,
            sentence_minimal=False,
            sentence_reason=f"unavailable: {sc['unavailable']}",
            consistent=False,
            first_diff=f"unavailable: {sc['unavailable']}",
            mp4_untouched=None,
            differs_from_base=None,
            inspect_supported=False,
            wall_seconds=0.0,
            all_wall_seconds=[],
            loadavg=_loadavg(),
            critical_path="(unavailable)",
            unavailable=sc["unavailable"],
            build_order="n/a",
        )
        return res, None

    meta = _parse_plan_meta(fixture)
    chapters = meta["chapters"]

    sc_ephemeral: list[Path] = []
    kept_return_dir: Path | None = None
    use_netns = bool(sc.get("offline_eleven") and _unshare_net_available())
    netns_proxy_log: Path | None = None
    if use_netns:
        netns_dir = _opaque_dir(work_root)
        sc_ephemeral.append(netns_dir)
        netns_proxy_log = netns_dir / "netns_proxy.log"
        netns_proxy_log.parent.mkdir(parents=True, exist_ok=True)
        netns_proxy_log.write_text("")
    proxy_ctx = _RefusingProxy() if (sc.get("offline_eleven") and not use_netns) else None
    proxy = proxy_ctx.__enter__() if proxy_ctx is not None else None

    def _recorded_proxy_calls() -> list[str]:
        calls: list[str] = []
        if proxy is not None:
            calls.extend(proxy.calls)
        if netns_proxy_log is not None and netns_proxy_log.is_file():
            calls.extend(ln.strip() for ln in netns_proxy_log.read_text(errors="replace").splitlines() if ln.strip())
        return calls

    try:
        extra_env: dict[str, str] | None = proxy.env() if proxy is not None else None
        unset_env: set[str] | None = None

        def _measure_noop_ref(rnr: ToolRunner, bdir: Path) -> tuple[float, float]:
            nd = _opaque_dir(work_root)
            shutil.copytree(bdir, nd)
            ev = rnr.render_observed(nd, extra_env=extra_env, unset_env=unset_env, netns_proxy_log=netns_proxy_log)
            shutil.rmtree(nd, ignore_errors=True)
            return ev.cpu_seconds, ev.wall_seconds

        tool_mutated = ("mutate_tool" in sc) or bool(sc.get("mutate_tool_color_search"))
        special_mode = bool(
            sc.get("expect_refusal") or sc.get("sigkill_resume") or sc.get("concurrent_renders")
        )
        build_order = (
            "clean-first"
            if (reverse_order and not tool_mutated and not special_mode and sc["id"] not in ("l", "m"))
            else "inc-first"
        )

        def _build_clean(c_runner: ToolRunner) -> tuple[Path, dict | None, list[str], dict, list[str]]:
            if sc["id"] in ("l", "m") and not tool_mutated:
                ckey = (fixture, sc.get("base_key") or (sc["id"] if "setup_base" in sc else "plain"))
                lk = clean_base_cache_locks.for_key(ckey) if clean_base_cache_locks is not None else None
                if lk is not None:
                    lk.acquire()
                try:
                    if ckey not in clean_base_cache:
                        cd = _opaque_dir(work_root)
                        shutil.copytree(fixture, cd)
                        if "setup_base" in sc:
                            sc["setup_base"](cd)
                        c_runner.render(cd, extra_env=extra_env, unset_env=unset_env, netns_proxy_log=netns_proxy_log)
                        ci, cie = c_runner.inspect_verified(
                            cd, chapters, require_inspect=require_inspect, extra_env=extra_env, unset_env=unset_env,
                            netns_proxy_log=netns_proxy_log,
                        )
                        cdec, cdece = _decode_all_mp4s(c_runner, cd, chapters)
                        clean_base_cache[ckey] = {
                            "dir": cd, "inspect": ci, "inspect_errs": cie, "decoded": cdec, "decoded_errs": cdece,
                        }
                    cb = clean_base_cache[ckey]
                finally:
                    if lk is not None:
                        lk.release()
                return cb["dir"], cb["inspect"], cb["inspect_errs"], cb["decoded"], cb["decoded_errs"]
            cd = _opaque_dir(work_root)
            sc_ephemeral.append(cd)
            shutil.copytree(fixture, cd)
            if "setup_base" in sc:
                sc["setup_base"](cd)
            if not sc.get("undo_revert"):
                sc["apply"](cd)
            c_runner.render(cd, extra_env=extra_env, unset_env=unset_env, netns_proxy_log=netns_proxy_log)
            ci, cie = c_runner.inspect_verified(
                cd, chapters, require_inspect=require_inspect, extra_env=extra_env, unset_env=unset_env,
                netns_proxy_log=netns_proxy_log,
            )
            cdec, cdece = _decode_all_mp4s(c_runner, cd, chapters)
            return cd, ci, cie, cdec, cdece

        # When build_order == "clean-first", run the isolated clean build BEFORE base and incremental
        clean_built = None
        if build_order == "clean-first":
            clean_built = _build_clean(clean_runner)

        def _unavailable_result(why: str) -> tuple[ScenarioResult, Path | None]:
            return ScenarioResult(
                id=sc["id"],
                name=sc["name"],
                fixture=fixture.name,
                variant=sc["variant"],
                expectation=exp,
                derived=_empty_derived(),
                ran_steps=[],
                ran_build_steps=[],
                duplicate_steps=[],
                unexpected_steps=[],
                missing_steps=[],
                unobservable=[],
                chapter_minimal=False,
                sentence_minimal=False,
                sentence_reason=f"unavailable: {why}",
                consistent=False,
                first_diff=f"unavailable: {why}",
                mp4_untouched=None,
                differs_from_base=None,
                inspect_supported=False,
                wall_seconds=0.0,
                all_wall_seconds=[],
                loadavg=_loadavg(),
                critical_path="(unavailable)",
                unavailable=why,
                build_order="n/a",
            ), None

        # Scenarios i, j, x mutate a complete git-worktree-style copy of the tool checkout
        sc_variant = sc["variant"]
        if tool_mutated:
            tool_copy_dst = _opaque_dir(work_root)
            sc_ephemeral.append(tool_copy_dst)
            tool_copy = _copy_tool_checkout(inc_runner.checkout, tool_copy_dst)
            w_inc = _opaque_dir(work_root)
            w_cln = _opaque_dir(work_root)
            sc_ephemeral.extend([w_inc, w_cln])
            active_inc_runner = ToolRunner(
                tool_copy, inc_runner.env_override, inc_runner.env_unset,
                wrapper_dir=w_inc, nix_wrap=inc_runner.nix_wrap,
            )
            active_clean_runner = ToolRunner(
                tool_copy, clean_runner.env_override, clean_runner.env_unset,
                wrapper_dir=w_cln, nix_wrap=clean_runner.nix_wrap,
            )
            base_dir = _opaque_dir(work_root)
            sc_ephemeral.append(base_dir)
            shutil.copytree(fixture, base_dir)
            active_inc_runner.render(base_dir, extra_env=extra_env, unset_env=unset_env)
            base_inspect, base_insp_errs = active_inc_runner.inspect_verified(
                base_dir, chapters, require_inspect=require_inspect, extra_env=extra_env, unset_env=unset_env,
            )
            base_decoded, base_dec_errs = _decode_all_mp4s(active_inc_runner, base_dir, chapters)
            base_noop_cpu, base_noop_wall = _measure_noop_ref(active_inc_runner, base_dir)
            if sc.get("mutate_tool_color_search"):
                candidates = _find_color_mutation_candidates(tool_copy)
                found_mut: str | None = None
                for idx_c, cand in enumerate(candidates):
                    py_path, orig_txt = _apply_color_candidate(cand)
                    # Fast pre-check via inspect on a copy of base_dir when base_inspect is available
                    if base_inspect is not None:
                        try:
                            ti, ti_errs = active_clean_runner.inspect_verified(
                                base_dir, chapters, require_inspect=False, extra_env=extra_env, unset_env=unset_env,
                            )
                            if ti is not None and not ti_errs and ti == base_inspect:
                                py_path.write_text(orig_txt, encoding="utf-8")
                                continue
                        except Exception:
                            py_path.write_text(orig_txt, encoding="utf-8")
                            continue
                    try:
                        trial_clean = _build_clean(active_clean_runner)
                    except Exception:
                        py_path.write_text(orig_txt, encoding="utf-8")
                        continue
                    if _decoded_media_differs(trial_clean[3], base_decoded):
                        clean_built = trial_clean
                        rel_p = py_path.relative_to(tool_copy).as_posix()
                        found_mut = f"{rel_p} {cand[3]} -> {cand[4]}"
                        break
                    py_path.write_text(orig_txt, encoding="utf-8")
                if found_mut is None:
                    return _unavailable_result("no render-affecting #RRGGBB constant found in film/**/*.py")
                sc_variant = found_mut
            else:
                mut_desc = sc["mutate_tool"](tool_copy)
                if mut_desc is None:
                    return _unavailable_result(f"no suitable mutation target found in tool copy for scenario {sc['id']}")
                sc_variant = mut_desc
        else:
            active_inc_runner = inc_runner
            active_clean_runner = clean_runner
            cache_key = (fixture, sc.get("base_key") or (sc["id"] if "setup_base" in sc else "plain"))
            blk = base_cache_locks.for_key(cache_key) if base_cache_locks is not None else None
            if blk is not None:
                blk.acquire()
            try:
                if cache_key not in base_cache:
                    base_dir = _opaque_dir(work_root)
                    shutil.copytree(fixture, base_dir)
                    if "setup_base" in sc:
                        sc["setup_base"](base_dir)
                    active_inc_runner.render(base_dir, extra_env=extra_env, unset_env=unset_env, netns_proxy_log=netns_proxy_log)
                    base_inspect, base_insp_errs = active_inc_runner.inspect_verified(
                        base_dir, chapters, require_inspect=require_inspect, extra_env=extra_env, unset_env=unset_env,
                        netns_proxy_log=netns_proxy_log,
                    )
                    base_decoded, base_dec_errs = _decode_all_mp4s(active_inc_runner, base_dir, chapters)
                    base_noop_cpu, base_noop_wall = _measure_noop_ref(active_inc_runner, base_dir)
                    base_cache[cache_key] = {
                        "dir": base_dir,
                        "inspect": base_inspect,
                        "inspect_errs": base_insp_errs,
                        "decoded": base_decoded,
                        "decoded_errs": base_dec_errs,
                        "noop_cpu": base_noop_cpu,
                        "noop_wall": base_noop_wall,
                    }
                bc = base_cache[cache_key]
            finally:
                if blk is not None:
                    blk.release()
            base_dir = bc["dir"]
            base_inspect = bc["inspect"]
            base_insp_errs = bc["inspect_errs"]
            base_decoded = bc["decoded"]
            base_dec_errs = bc["decoded_errs"]
            base_noop_cpu = bc["noop_cpu"]
            base_noop_wall = bc["noop_wall"]

        notes: list[str] = []

        # Special mode 1: missing chapter file -> tool MUST refuse through common observer & verdict
        if sc.get("expect_refusal"):
            der_ref = DerivedPermission(
                spoken_sentences={},
                chapter_sentence_counts={},
                necessary_frames={},
                frame_runs={},
                chapter_total_frames={},
                frame_diff_source={},
                sound_changed=[],
                file_changed=[],
                film_changed=False,
                permitted_costly=frozenset(),
                permitted_cheap=frozenset({"plan", "look", "parse"}),
                summary="refuse (missing chapter file)",
                film_mp4_changed=False,
                film_json_changed=False,
                sfx_wav_changed=False,
            )
            cpu_limit = min(NOOP_CPU_ABS_CAP, base_noop_cpu + max(NOOP_CPU_MARGIN, base_noop_cpu * NOOP_CPU_REL_MARGIN))
            base_errs = _validate_base_clean_evidence(
                base_inspect, base_insp_errs, base_dec_errs,
                base_inspect, [], [],
                require_inspect=require_inspect,
            )
            wall_times: list[float] = []
            cpu_times: list[float] = []
            start_loads: list[float] = []
            all_cons = True
            all_ch_min = True
            all_sent_min = True
            all_mp4_untouched = True
            first_diff = "none"
            ev_fails: list[str] = []
            sent_reasons: list[str] = []
            all_ran_steps: set[str] = set()
            all_ran_build: set[str] = set()
            all_dups: set[str] = set()
            all_unexp: set[str] = set()
            all_unobs: set[str] = set()
            last_inc_dir = None
            last_ev: RenderEvidence | None = None

            for msg in base_errs:
                all_cons = False
                all_ch_min = False
                all_sent_min = False
                ev_fails.append(msg)
                sent_reasons.append(msg)
                if first_diff == "none":
                    first_diff = msg

            for rep in range(repeat):
                rep_tag = f"rep{rep}: " if repeat > 1 else ""
                inc_dir = _opaque_dir(work_root)
                sc_ephemeral.append(inc_dir)
                shutil.copytree(base_dir, inc_dir)
                sc["apply"](inc_dir)
                before_mp4_snap = _mp4_snapshot(inc_dir, chapters)
                wlog_dir = _opaque_dir(work_root)
                sc_ephemeral.append(wlog_dir)
                wlog = wlog_dir / "w.log"
                ev = active_inc_runner.render_observed(
                    inc_dir, extra_env=extra_env, unset_env=unset_env,
                    wrapper_log=wlog, allow_nonzero=True,
                    wait_load_gate=(load_gate if check_time else None),
                    wait_label=f"{sc['id']} rep {rep + 1}/{repeat}",
                )
                after_mp4_snap = _mp4_snapshot(inc_dir, chapters)
                wall_times.append(ev.wall_seconds)
                cpu_times.append(ev.cpu_seconds)
                start_loads.append(round(ev.start_load1, 2))
                last_inc_dir = inc_dir
                last_ev = ev
                if before_mp4_snap != after_mp4_snap:
                    all_mp4_untouched = False

                rep_errs: list[str] = []
                if ev.proc.returncode == 0:
                    all_cons = False
                    rep_errs.append("render exited 0 despite missing chapter file")
                if not ev.times_append_ok:
                    rep_errs.append("times.jsonl was truncated or rewritten instead of append-only")

                late_strays = _stray_pgrp_processes(ev.pgid)
                all_strays = ev.stray_procs + [s for s in late_strays if s[0] not in {x[0] for x in ev.stray_procs}]
                if all_strays:
                    all_cons = False
                    rep_errs.append(f"stray process(es) left running after refusal exit: {all_strays[:3]}")
                    for spid, _ in all_strays:
                        try:
                            os.kill(spid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                if ev.immediate_out_snap != _delivered_outputs_snapshot(inc_dir):
                    all_cons = False
                    rep_errs.append("delivered outputs changed after refusal exited")

                (
                    r_steps, r_build, r_dups, r_unexp, _r_miss, r_unobs,
                    r_ch_min, r_sent_min, r_sent_reason,
                ) = _evaluate_minimality(ev.records, der_ref, before_mp4_snap, after_mp4_snap, chapters)
                all_ran_steps.update(r_steps)
                all_ran_build.update(r_build)
                all_dups.update(r_dups)
                all_unexp.update(r_unexp)
                all_unobs.update(r_unobs)

                mut_errs = _check_folder_mutations(ev.before_full_snap, ev.after_full_snap, der_ref, chapters)
                rep_errs.extend(mut_errs)
                w_ch_errs, w_ch_only_errs, w_s_errs = _check_wrapper_evidence(ev.wrapper, der_ref, ev.records)
                rep_errs.extend(w_ch_errs)
                rep_errs.extend(w_ch_only_errs)
                rep_errs.extend(w_s_errs)
                if ev.cpu_seconds > cpu_limit:
                    rep_errs.append(
                        f"cpu {ev.cpu_seconds:.2f}s > nothing-permitted limit {cpu_limit:.2f}s (noop_ref={base_noop_cpu:.2f}s)"
                    )

                if rep_errs:
                    r_ch_min = False
                    r_sent_min = False
                    if mut_errs:
                        all_cons = False
                    for e in rep_errs:
                        ev_fails.append(f"{rep_tag}{e}")
                        if first_diff == "none":
                            first_diff = f"{rep_tag}{e}"
                if not r_ch_min:
                    all_ch_min = False
                if not r_sent_min:
                    all_sent_min = False
                    bits = [r_sent_reason] if r_sent_reason and r_sent_reason != "ok" else []
                    bits.extend(rep_errs)
                    if bits:
                        sent_reasons.append(f"{rep_tag}{'; '.join(bits)}")

            wall_med = round(statistics.median(wall_times), 3)
            if check_time:
                time_ok, time_status, budget_secs = _evaluate_time_budget(
                    sc["id"], chapters, der_ref, wall_med, start_loads,
                    base_noop_wall, budget or DEFAULT_BUDGET, load_gate=load_gate, expect_refusal=True,
                )
            else:
                time_ok, time_status, budget_secs = True, "untimed", None
            res = ScenarioResult(
                id=sc["id"],
                name=sc["name"],
                fixture=fixture.name,
                variant=sc["variant"],
                expectation=exp,
                derived=der_ref,
                ran_steps=sorted(all_ran_steps),
                ran_build_steps=sorted(all_ran_build),
                duplicate_steps=sorted(all_dups),
                unexpected_steps=sorted(all_unexp),
                missing_steps=[],
                unobservable=sorted(all_unobs),
                chapter_minimal=all_ch_min,
                sentence_minimal=all_sent_min,
                sentence_reason="ok" if all_sent_min else "; ".join(dict.fromkeys(sent_reasons)),
                consistent=all_cons,
                first_diff=first_diff,
                mp4_untouched=all_mp4_untouched,
                differs_from_base=False,
                inspect_supported=not base_errs,
                wall_seconds=wall_med,
                all_wall_seconds=[round(t, 3) for t in wall_times],
                cpu_seconds=round(statistics.median(cpu_times), 3),
                all_cpu_seconds=[round(t, 3) for t in cpu_times],
                start_loads=start_loads,
                budget_seconds=budget_secs,
                time_ok=time_ok,
                time_status=time_status,
                wrapper_summary=dataclasses.asdict(last_ev.wrapper) if last_ev is not None else {},
                evidence_failures=list(dict.fromkeys(ev_fails)),
                build_order="refusal",
                loadavg=_loadavg(),
                critical_path="(refused)",
                notes=notes,
            )
            if keep_inc_dir:
                kept_return_dir = last_inc_dir
            return res, (last_inc_dir if keep_inc_dir else None)

        # Special mode 2: concurrent renders (2x render simultaneously through common observer, <= 2x permission)
        if sc.get("concurrent_renders"):
            clean_dir, clean_inspect, clean_insp_errs, clean_decoded, clean_dec_errs = _build_clean(active_clean_runner)
            derived = _derive_permission(
                base_dir=base_dir,
                start_from=base_dir,
                clean_dir=clean_dir,
                prior_dirs=[base_dir],
                chapters=chapters,
                base_inspect=base_inspect,
                clean_inspect=clean_inspect,
                runner=active_clean_runner,
                tool_mutated=False,
                base_decoded=base_decoded,
                clean_decoded=clean_decoded,
            )
            base_clean_errs = _validate_base_clean_evidence(
                base_inspect, base_insp_errs, base_dec_errs,
                clean_inspect, clean_insp_errs, clean_dec_errs,
                require_inspect=require_inspect,
            )
            cross_check_errs = _cross_check_inspect_against_decoded(
                chapters, base_inspect, clean_inspect, base_decoded, clean_decoded,
            )
            clean_media_differs = _decoded_media_differs(clean_decoded, base_decoded)

            wall_times = []
            cpu_times = []
            start_loads = []
            all_cons = True
            all_ch_min = True
            all_sent_min = True
            all_mp4_untouched = True
            any_differs_from_base = False
            first_diff = "none"
            insp_ok = True
            ev_fails = []
            sent_reasons = []
            all_ran_steps = set()
            all_ran_build = set()
            all_dups = set()
            all_unexp = set()
            all_unobs = set()
            last_inc_dir = None
            last_ev = None

            for msg in (*base_clean_errs, *cross_check_errs):
                all_cons = False
                all_ch_min = False
                all_sent_min = False
                ev_fails.append(msg)
                sent_reasons.append(msg)
                if first_diff == "none":
                    first_diff = msg

            for rep in range(repeat):
                rep_tag = f"rep{rep}: " if repeat > 1 else ""
                inc_dir = _opaque_dir(work_root)
                sc_ephemeral.append(inc_dir)
                shutil.copytree(base_dir, inc_dir)
                sc["apply"](inc_dir)
                before_mp4_snap = _mp4_snapshot(inc_dir, chapters)
                ev, rc1, rc2, (pg1, pg2) = active_inc_runner.render_concurrent_observed(
                    inc_dir, extra_env=extra_env, unset_env=unset_env,
                    wait_load_gate=(load_gate if check_time else None),
                    wait_label=f"{sc['id']} rep {rep + 1}/{repeat}",
                )
                after_mp4_snap = _mp4_snapshot(inc_dir, chapters)
                wall_times.append(ev.wall_seconds)
                cpu_times.append(ev.cpu_seconds)
                start_loads.append(round(ev.start_load1, 2))
                last_inc_dir = inc_dir
                last_ev = ev
                if before_mp4_snap != after_mp4_snap:
                    all_mp4_untouched = False

                rep_ch_errs: list[str] = []
                rep_s_errs: list[str] = []
                if rc1 != 0 or rc2 != 0:
                    all_cons = False
                    msg = f"concurrent render failed (rc1={rc1}, rc2={rc2})"
                    rep_ch_errs.append(msg)
                    if first_diff == "none":
                        first_diff = f"{rep_tag}{msg}"
                if not ev.times_append_ok:
                    rep_ch_errs.append("times.jsonl was truncated, rewritten, or corrupted during concurrent renders")

                late_strays = _stray_pgrp_processes(pg1) + _stray_pgrp_processes(pg2)
                seen_pids = {x[0] for x in ev.stray_procs}
                all_strays = ev.stray_procs + [s for s in late_strays if s[0] not in seen_pids]
                if all_strays:
                    all_cons = False
                    msg = f"stray process(es) left running after concurrent render exit: {all_strays[:3]}"
                    rep_ch_errs.append(msg)
                    if first_diff == "none":
                        first_diff = f"{rep_tag}{msg}"
                    for spid, _ in all_strays:
                        try:
                            os.kill(spid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                if ev.immediate_out_snap != _delivered_outputs_snapshot(inc_dir):
                    all_cons = False
                    msg = "delivered outputs changed after concurrent renders exited"
                    rep_ch_errs.append(msg)
                    if first_diff == "none":
                        first_diff = f"{rep_tag}{msg}"

                rep_cons, rep_diff, rep_iok, inc_decoded = _compare_outputs(
                    active_inc_runner, inc_dir, active_clean_runner, clean_dir, chapters,
                    same_toolchain=True, extra_env=extra_env, unset_env=unset_env,
                    require_inspect_a=require_inspect, require_inspect_b=require_inspect,
                    insp_b_cached=(clean_inspect, clean_insp_errs),
                    decoded_b_cached=(clean_decoded, clean_dec_errs),
                )
                if not rep_iok:
                    insp_ok = False
                if not rep_cons:
                    all_cons = False
                    if first_diff == "none":
                        first_diff = f"{rep_tag}{rep_diff}"

                rep_media_differs = _decoded_media_differs(inc_decoded, base_decoded)
                if rep_media_differs:
                    any_differs_from_base = True
                if exp.expect_differs_from_base and not clean_media_differs:
                    all_cons = False
                    msg = "clean decoded media did not differ from base build"
                    if first_diff == "none":
                        first_diff = f"{rep_tag}{msg}"
                if (exp.expect_differs_from_base or clean_media_differs) and not rep_media_differs:
                    all_cons = False
                    msg = "incremental decoded media did not differ from base build"
                    if first_diff == "none":
                        first_diff = f"{rep_tag}{msg}"

                (
                    r_steps, r_build, r_dups, r_unexp, _r_miss, r_unobs,
                    r_ch_min, r_sent_min, r_sent_reason,
                ) = _evaluate_minimality(
                    ev.records, derived, before_mp4_snap, after_mp4_snap, chapters, max_multiplier=2,
                )
                all_ran_steps.update(r_steps)
                all_ran_build.update(r_build)
                all_dups.update(r_dups)
                all_unexp.update(r_unexp)
                all_unobs.update(r_unobs)

                rep_ch_errs.extend(
                    _check_folder_mutations(
                        ev.before_full_snap, ev.after_full_snap, derived, chapters, max_multiplier=2,
                    )
                )
                w_ch, w_ch_only, w_s = _check_wrapper_evidence(ev.wrapper, derived, ev.records, max_multiplier=2)
                rep_ch_errs.extend(w_ch)
                rep_s_errs.extend(w_s)

                r_ch_min, r_sent_min, new_ev_fails, bits = _apply_evidence_errors(
                    r_ch_min, r_sent_min, r_sent_reason, rep_ch_errs, w_ch_only, rep_s_errs,
                )
                for e in new_ev_fails:
                    ev_fails.append(f"{rep_tag}{e}")
                if not r_ch_min:
                    all_ch_min = False
                if not r_sent_min:
                    all_sent_min = False
                    if bits:
                        sent_reasons.append(f"{rep_tag}{'; '.join(bits)}")

            wall_med = round(statistics.median(wall_times), 3)
            if check_time:
                time_ok, time_status, budget_secs = _evaluate_time_budget(
                    sc["id"], chapters, derived, wall_med, start_loads,
                    base_noop_wall, budget or DEFAULT_BUDGET, load_gate=load_gate,
                )
            else:
                time_ok, time_status, budget_secs = True, "untimed", None
            res = ScenarioResult(
                id=sc["id"],
                name=sc["name"],
                fixture=fixture.name,
                variant=sc["variant"],
                expectation=exp,
                derived=derived,
                ran_steps=sorted(all_ran_steps),
                ran_build_steps=sorted(all_ran_build),
                duplicate_steps=sorted(all_dups),
                unexpected_steps=sorted(all_unexp),
                missing_steps=[],
                unobservable=sorted(all_unobs),
                chapter_minimal=all_ch_min,
                sentence_minimal=all_sent_min,
                sentence_reason="ok" if all_sent_min else "; ".join(dict.fromkeys(sent_reasons)),
                consistent=all_cons,
                first_diff=first_diff,
                mp4_untouched=all_mp4_untouched,
                differs_from_base=any_differs_from_base,
                inspect_supported=insp_ok,
                wall_seconds=wall_med,
                all_wall_seconds=[round(t, 3) for t in wall_times],
                cpu_seconds=round(statistics.median(cpu_times), 3),
                all_cpu_seconds=[round(t, 3) for t in cpu_times],
                start_loads=start_loads,
                budget_seconds=budget_secs,
                time_ok=time_ok,
                time_status=time_status,
                wrapper_summary=dataclasses.asdict(last_ev.wrapper) if last_ev is not None else {},
                evidence_failures=list(dict.fromkeys(ev_fails)),
                build_order="concurrent",
                loadavg=_loadavg(),
                critical_path=_critical_path(last_ev.proc.stderr) if last_ev is not None else "(concurrent)",
                notes=notes,
            )
            if keep_inc_dir:
                kept_return_dir = last_inc_dir
            return res, (last_inc_dir if keep_inc_dir else None)

        # Undo scenario m: first render the changed state once, then time reverting to base
        prior_dirs = [base_dir]
        if sc.get("undo_revert"):
            mid_dir = _opaque_dir(work_root)
            sc_ephemeral.append(mid_dir)
            shutil.copytree(base_dir, mid_dir)
            sc["apply"](mid_dir)
            active_inc_runner.render(mid_dir, extra_env=extra_env, unset_env=unset_env)
            start_from = mid_dir
            prior_dirs.append(mid_dir)
        else:
            start_from = base_dir

        eleven_before = _dir_manifest(start_from / "elevenlabs_cache") if sc.get("offline_eleven") else {}

        # Execute every repetition and retain full evidence for independent judging
        rep_runs: list[tuple[Path, RenderEvidence, dict[str, tuple[str, int, int]], dict[str, tuple[str, int, int]]]] = []
        kill_failures: list[str] = []
        for rep in range(repeat):
            rep_tag = f"rep{rep}: " if repeat > 1 else ""
            inc_dir = _opaque_dir(work_root)
            sc_ephemeral.append(inc_dir)
            shutil.copytree(start_from, inc_dir)
            if sc.get("undo_revert"):
                for p in fixture.rglob("*"):
                    if p.is_file():
                        rel = p.relative_to(fixture)
                        shutil.copy2(p, inc_dir / rel)
            else:
                sc["apply"](inc_dir)

            # Special mode 3: wait for first wrapper-log line, SIGKILL process group, require death by SIGKILL, then rerun
            if sc.get("sigkill_resume"):
                killed_ok, kill_msg = active_inc_runner.render_and_kill_mid_build(
                    inc_dir, extra_env=extra_env, unset_env=unset_env,
                )
                if not killed_ok:
                    kill_failures.append(f"{rep_tag}{kill_msg}")

            before_mp4_snap = _mp4_snapshot(inc_dir, chapters)
            wlog_dir = _opaque_dir(work_root)
            sc_ephemeral.append(wlog_dir)
            wlog = wlog_dir / "w.log"
            ev = active_inc_runner.render_observed(
                inc_dir, extra_env=extra_env, unset_env=unset_env,
                wrapper_log=wlog, netns_proxy_log=netns_proxy_log,
                wait_load_gate=(load_gate if check_time else None),
                wait_label=f"{sc['id']} rep {rep + 1}/{repeat}",
            )
            after_mp4_snap = _mp4_snapshot(inc_dir, chapters)
            rep_runs.append((inc_dir, ev, before_mp4_snap, after_mp4_snap))

        # Isolated clean build (in its own HOME/XDG/voice pool) if not already built first
        if clean_built is None:
            clean_built = _build_clean(active_clean_runner)
        clean_dir, clean_inspect, clean_insp_errs, clean_decoded, clean_dec_errs = clean_built

        # For l/m, clean was built in clean_runner from identical base text, so clean_is_already_cached holds
        derived_clean_ref = base_dir if sc["id"] in ("l", "m") else clean_dir
        is_strict_noop = bool(sc.get("strict_noop"))
        derived = _derive_permission(
            base_dir=base_dir,
            start_from=start_from,
            clean_dir=derived_clean_ref,
            prior_dirs=prior_dirs,
            chapters=chapters,
            base_inspect=base_inspect,
            clean_inspect=clean_inspect,
            runner=active_clean_runner,
            tool_mutated=tool_mutated,
            base_decoded=base_decoded,
            clean_decoded=clean_decoded,
            strict_noop=is_strict_noop,
        )

        # Validate base/clean evidence and cross-check inspect against decoded media
        base_clean_errs = _validate_base_clean_evidence(
            base_inspect, base_insp_errs, base_dec_errs,
            clean_inspect, clean_insp_errs, clean_dec_errs,
            require_inspect=require_inspect,
        )
        cross_check_errs = _cross_check_inspect_against_decoded(
            chapters, base_inspect, clean_inspect, base_decoded, clean_decoded,
            clean_is_already_cached=(derived_clean_ref == base_dir),
        )
        strict_noop_clean_errs = (
            [f"clean {e}" for e in _compare_bytes_to_base(clean_dir, base_dir, chapters)]
            if is_strict_noop
            else []
        )

        # Note any disagreement between legacy hand-written expectations and derived permission
        hand_costly = frozenset(s for s in exp.chapter_steps if COSTLY_STEP.match(s))
        if hand_costly != derived.permitted_costly:
            notes.append(
                f"note: hand-written costly {sorted(hand_costly)} != derived {sorted(derived.permitted_costly)}"
            )

        clean_media_differs = _decoded_media_differs(clean_decoded, base_decoded)
        cpu_limit = min(NOOP_CPU_ABS_CAP, base_noop_cpu + max(NOOP_CPU_MARGIN, base_noop_cpu * NOOP_CPU_REL_MARGIN))

        # Judge EVERY repetition independently; aggregate ONLY wall and CPU times
        all_consistent = True
        first_diff = "none"
        inspect_ok = True
        all_ch_min = True
        all_sent_min = True
        all_mp4_untouched = True
        any_differs_from_base = False
        sent_reasons: list[str] = []
        evidence_failures: list[str] = []
        all_ran_steps: set[str] = set()
        all_ran_build: set[str] = set()
        all_dups: set[str] = set()
        all_unexp: set[str] = set()
        all_unobs: set[str] = set()

        for msg in (*base_clean_errs, *cross_check_errs, *strict_noop_clean_errs, *kill_failures):
            all_consistent = False
            all_ch_min = False
            all_sent_min = False
            evidence_failures.append(msg)
            sent_reasons.append(msg)
            if first_diff == "none":
                first_diff = msg

        pcalls = _recorded_proxy_calls()
        if pcalls:
            all_consistent = False
            all_ch_min = False
            all_sent_min = False
            msg = f"attempted network call(s) via proxy: {pcalls[:3]}"
            evidence_failures.append(msg)
            if first_diff == "none":
                first_diff = msg

        # Pre-compute inspect_verified and decoded MP4s for every repetition
        # (strictly AFTER all timed renders have finished so timing is never contested).
        # Deduplicate inspect_verified across repetitions whose full directory contents
        # (excluding times.jsonl) are byte-for-byte identical.
        def _rep_content_key(snap: dict[str, tuple[str, int, int, int]]) -> tuple[tuple[str, str], ...]:
            return tuple((k, v[0]) for k, v in sorted(snap.items()) if k != "times.jsonl")

        unique_inspect_reps: dict[tuple[tuple[str, str], ...], Path] = {}
        rep_keys: list[tuple[tuple[str, str], ...]] = []
        for inc_d, ev, _, _ in rep_runs:
            ck = _rep_content_key(ev.after_full_snap)
            rep_keys.append(ck)
            unique_inspect_reps.setdefault(ck, inc_d)

        def _inspect_one(item: tuple[tuple[tuple[str, str], ...], Path]) -> tuple[tuple[tuple[str, str], ...], tuple[dict | None, list[str]]]:
            ck, inc_d = item
            iv = active_inc_runner.inspect_verified(
                inc_d, chapters, require_inspect=require_inspect, extra_env=extra_env, unset_env=unset_env,
                netns_proxy_log=netns_proxy_log,
            )
            return ck, iv

        with ThreadPoolExecutor(max_workers=min(3, max(1, len(unique_inspect_reps)))) as ver_ex:
            inspect_by_key = dict(ver_ex.map(_inspect_one, list(unique_inspect_reps.items())))
        rep_verifications = [
            (inspect_by_key[ck], _decode_all_mp4s(active_inc_runner, inc_d, chapters))
            for ck, (inc_d, _, _, _) in zip(rep_keys, rep_runs)
        ]

        for rep_idx, (inc_dir, ev, before_mp4_snap, after_mp4_snap) in enumerate(rep_runs):
            rep_tag = f"rep{rep_idx}: " if repeat > 1 else ""
            if before_mp4_snap != after_mp4_snap:
                all_mp4_untouched = False

            rep_insp_cached, rep_dec_cached = rep_verifications[rep_idx]
            rep_cons, rep_diff, rep_insp_ok, inc_decoded = _compare_outputs(
                active_inc_runner, inc_dir, active_clean_runner, clean_dir, chapters,
                same_toolchain=True, extra_env=extra_env, unset_env=unset_env,
                require_inspect_a=require_inspect, require_inspect_b=require_inspect,
                insp_a_cached=rep_insp_cached,
                decoded_a_cached=rep_dec_cached,
                insp_b_cached=(clean_inspect, clean_insp_errs),
                decoded_b_cached=(clean_decoded, clean_dec_errs),
            )
            if not rep_insp_ok:
                inspect_ok = False
            if not rep_cons:
                all_consistent = False
                if first_diff == "none":
                    first_diff = f"{rep_tag}{rep_diff}"

            rep_media_differs = _decoded_media_differs(inc_decoded, base_decoded)
            if rep_media_differs:
                any_differs_from_base = True
            if exp.expect_differs_from_base and not clean_media_differs:
                all_consistent = False
                msg = "clean decoded media did not differ from base build"
                if first_diff == "none":
                    first_diff = f"{rep_tag}{msg}"
                notes.append(f"{rep_tag}{msg}")
            if (exp.expect_differs_from_base or clean_media_differs) and not rep_media_differs:
                all_consistent = False
                msg = "incremental decoded media did not differ from base build (not merely film.json)"
                if first_diff == "none":
                    first_diff = f"{rep_tag}{msg}"
                notes.append(f"{rep_tag}{msg}")
            if is_strict_noop:
                for berr in _compare_bytes_to_base(inc_dir, base_dir, chapters):
                    all_consistent = False
                    all_ch_min = False
                    all_sent_min = False
                    evidence_failures.append(f"{rep_tag}{berr}")
                    sent_reasons.append(f"{rep_tag}{berr}")
                    if first_diff == "none":
                        first_diff = f"{rep_tag}{berr}"

            (
                r_steps,
                r_build,
                r_dups,
                r_unexp,
                _r_miss,
                r_unobs,
                r_ch_min,
                r_sent_min,
                r_sent_reason,
            ) = _evaluate_minimality(ev.records, derived, before_mp4_snap, after_mp4_snap, chapters)
            all_ran_steps.update(r_steps)
            all_ran_build.update(r_build)
            all_dups.update(r_dups)
            all_unexp.update(r_unexp)
            all_unobs.update(r_unobs)

            rep_ev_ch_errs: list[str] = []
            rep_ev_ch_only_errs: list[str] = []
            rep_ev_s_errs: list[str] = []

            if not ev.times_append_ok:
                rep_ev_ch_errs.append("times.jsonl was truncated or rewritten instead of append-only")

            # Process-group cleanup and post-exit output stability check (Step 6)
            late_strays = _stray_pgrp_processes(ev.pgid)
            all_strays = ev.stray_procs + [s for s in late_strays if s[0] not in {x[0] for x in ev.stray_procs}]
            if all_strays:
                all_consistent = False
                msg = f"stray process(es) left running after render exit: {all_strays[:3]}"
                rep_ev_ch_errs.append(msg)
                if first_diff == "none":
                    first_diff = f"{rep_tag}{msg}"
                for spid, _ in all_strays:
                    try:
                        os.kill(spid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass

            late_out_snap = _delivered_outputs_snapshot(inc_dir)
            if ev.immediate_out_snap != late_out_snap:
                all_consistent = False
                msg = "delivered outputs changed after render exited (background work after exit)"
                rep_ev_ch_errs.append(msg)
                if first_diff == "none":
                    first_diff = f"{rep_tag}{msg}"

            mut_errs = _check_folder_mutations(
                ev.before_full_snap, ev.after_full_snap, derived, chapters,
                offline_eleven=bool(sc.get("offline_eleven")),
            )
            rep_ev_ch_errs.extend(mut_errs)

            wrap_ch_errs, wrap_ch_only_errs, wrap_s_errs = _check_wrapper_evidence(ev.wrapper, derived, ev.records)
            rep_ev_ch_errs.extend(wrap_ch_errs)
            rep_ev_ch_only_errs.extend(wrap_ch_only_errs)
            rep_ev_s_errs.extend(wrap_s_errs)

            if not derived.permitted_costly and ev.cpu_seconds > cpu_limit:
                rep_ev_ch_errs.append(
                    f"cpu {ev.cpu_seconds:.2f}s > nothing-permitted limit {cpu_limit:.2f}s (noop_ref={base_noop_cpu:.2f}s)"
                )

            if sc.get("offline_eleven"):
                eleven_after = _dir_manifest(inc_dir / "elevenlabs_cache")
                if eleven_after != eleven_before:
                    all_consistent = False
                    msg = "elevenlabs_cache was modified during offline render"
                    rep_ev_ch_errs.append(msg)
                    if first_diff == "none":
                        first_diff = f"{rep_tag}{msg}"
                if "elevenlabs characters newly paid for:" in ev.proc.stdout and "newly paid for: 0" not in ev.proc.stdout:
                    all_consistent = False
                    rep_ev_ch_errs.append(f"unexpected paid ElevenLabs output: {ev.proc.stdout.strip()}")

            r_ch_min, r_sent_min, new_ev_fails, reason_bits = _apply_evidence_errors(
                r_ch_min, r_sent_min, r_sent_reason, rep_ev_ch_errs, rep_ev_ch_only_errs, rep_ev_s_errs,
            )
            for e in new_ev_fails:
                evidence_failures.append(f"{rep_tag}{e}")

            if not r_ch_min:
                all_ch_min = False
            if not r_sent_min:
                all_sent_min = False
                if reason_bits:
                    sent_reasons.append(f"{rep_tag}{'; '.join(reason_bits)}")

        pcalls_after = _recorded_proxy_calls()
        if pcalls_after:
            all_consistent = False
            all_ch_min = False
            all_sent_min = False
            msg = f"attempted network call(s) via proxy: {pcalls_after[:3]}"
            if msg not in evidence_failures:
                evidence_failures.append(msg)
            if first_diff == "none":
                first_diff = msg

        if not derived.film_changed and not derived.file_changed and not all_mp4_untouched:
            notes.append("mp4 file(s) were rewritten on no-op/early-cutoff render")

        wall_times = [ev.wall_seconds for _, ev, _, _ in rep_runs]
        cpu_times = [ev.cpu_seconds for _, ev, _, _ in rep_runs]
        start_loads = [round(ev.start_load1, 2) for _, ev, _, _ in rep_runs]
        wall_med = round(statistics.median(wall_times), 3)
        if check_time:
            time_ok, time_status, budget_secs = _evaluate_time_budget(
                sc["id"], chapters, derived, wall_med, start_loads,
                base_noop_wall, budget or DEFAULT_BUDGET, load_gate=load_gate,
            )
        else:
            time_ok, time_status, budget_secs = True, "untimed", None
        last_inc_dir, last_ev, _, _ = rep_runs[-1]

        res = ScenarioResult(
            id=sc["id"],
            name=sc["name"],
            fixture=fixture.name,
            variant=sc_variant,
            expectation=exp,
            derived=derived,
            ran_steps=sorted(all_ran_steps),
            ran_build_steps=sorted(all_ran_build),
            duplicate_steps=sorted(all_dups),
            unexpected_steps=sorted(all_unexp),
            missing_steps=[],
            unobservable=sorted(all_unobs),
            chapter_minimal=all_ch_min,
            sentence_minimal=all_sent_min,
            sentence_reason="ok" if all_sent_min else "; ".join(dict.fromkeys(sent_reasons)),
            consistent=all_consistent,
            first_diff=first_diff,
            mp4_untouched=all_mp4_untouched,
            differs_from_base=any_differs_from_base,
            inspect_supported=inspect_ok,
            wall_seconds=wall_med,
            all_wall_seconds=[round(t, 3) for t in wall_times],
            cpu_seconds=round(statistics.median(cpu_times), 3),
            all_cpu_seconds=[round(t, 3) for t in cpu_times],
            start_loads=start_loads,
            budget_seconds=budget_secs,
            time_ok=time_ok,
            time_status=time_status,
            wrapper_summary=dataclasses.asdict(last_ev.wrapper),
            evidence_failures=list(dict.fromkeys(evidence_failures)),
            build_order=build_order,
            loadavg=_loadavg(),
            critical_path=_critical_path(last_ev.proc.stderr),
            notes=notes,
        )
        if keep_inc_dir:
            kept_return_dir = last_inc_dir
        return res, (last_inc_dir if keep_inc_dir else None)
    finally:
        if proxy_ctx is not None:
            proxy_ctx.__exit__(None, None, None)
        for ep in sc_ephemeral:
            if kept_return_dir is not None and ep == kept_return_dir:
                continue
            shutil.rmtree(ep, ignore_errors=True)


def _format_table(results: list[ScenarioResult]) -> str:
    header = (
        f"{'id':<4} {'scenario':<30} {'ch-min':<6} {'s-min':<6} {'consist':<7} {'time':<6} "
        f"{'wall(s)':>7} {'budget':>7} {'cpu(s)':>7} {'load':<15} {'detail'}"
    )
    lines = [header, "-" * len(header)]
    for r in results:
        if r.unavailable:
            lines.append(
                f"{r.id:<4} {r.name:<30} {'UNAV':<6} {'UNAV':<6} {'UNAV':<7} {'UNAV':<6} "
                f"{'-':>7} {'-':>7} {'-':>7} {'-':<15} unavailable: {r.unavailable}"
            )
            continue
        load_str = f"{r.loadavg[0]:.2f}/{r.loadavg[1]:.2f}/{r.loadavg[2]:.2f}"
        bud_str = f"<={r.budget_seconds:.2f}" if r.budget_seconds is not None else "-"
        if r.time_ok:
            t_col = "PASS" if r.budget_seconds is not None else "-"
        elif r.time_status.startswith("not timed:"):
            t_col = "NOTMD"
        else:
            t_col = "FAIL"
        detail_parts = []
        if r.build_order == "clean-first":
            detail_parts.append("order=clean-first")
        if not r.time_ok:
            detail_parts.append(r.time_status)
        if not r.consistent:
            detail_parts.append(f"diff={r.first_diff}")
        if r.unexpected_steps:
            detail_parts.append(f"extra={','.join(r.unexpected_steps[:4])}" +
                                ("…" if len(r.unexpected_steps) > 4 else ""))
        if r.duplicate_steps:
            detail_parts.append(f"dup={','.join(r.duplicate_steps)}")
        if r.evidence_failures:
            detail_parts.append(f"ev={r.evidence_failures[0]}")
        if not detail_parts and not r.sentence_minimal:
            detail_parts.append(r.sentence_reason)
        if not detail_parts:
            detail_parts.append("ok")
        lines.append(
            f"{r.id:<4} {r.name:<30} "
            f"{'PASS' if r.chapter_minimal else 'FAIL':<6} "
            f"{'PASS' if r.sentence_minimal else 'FAIL':<6} "
            f"{'PASS' if r.consistent else 'FAIL':<7} "
            f"{t_col:<6} "
            f"{r.wall_seconds:>7.2f} {bud_str:>7} {r.cpu_seconds:>7.2f} {load_str:<15} {'; '.join(detail_parts)}"
        )
    lines.append("")
    lines.append("derived necessary sets:")
    for r in results:
        if r.unavailable:
            lines.append(f"  {r.id:<4} [{r.fixture}] unavailable: {r.unavailable}")
            continue
        extra_notes = [n for n in r.notes if n.startswith("note:")]
        order_tag = " [clean-first]" if r.build_order == "clean-first" else ""
        suffix = f" | {'; '.join(extra_notes)}" if extra_notes else ""
        lines.append(f"  {r.id:<4} [{r.fixture}]{order_tag} {r.derived.summary}{suffix}")
    return "\n".join(lines)


def _format_against_table(pairs: list[tuple[ScenarioResult, ScenarioResult, bool, str, bool]]) -> str:
    header = (
        f"{'id':<4} {'scenario':<30} "
        f"{'tool(ch/s/c/t/wall)':<23} {'against(ch/s/c/t/wall)':<23} {'equal':<6} {'detail'}"
    )
    lines = [header, "-" * len(header)]
    for ra, rb, eq, diff, insp_both in pairs:
        if ra.unavailable or rb.unavailable:
            why = ra.unavailable or rb.unavailable
            lines.append(f"{ra.id:<4} {ra.name:<30} {'UNAV':<23} {'UNAV':<23} {'UNAV':<6} unavailable: {why}")
            continue
        ta = (
            f"{'P' if ra.chapter_minimal else 'F'}/{'P' if ra.sentence_minimal else 'F'}/"
            f"{'P' if ra.consistent else 'F'}/{'P' if ra.time_ok else 'F'}/{ra.wall_seconds:>6.2f}s"
        )
        tb = (
            f"{'P' if rb.chapter_minimal else 'F'}/{'P' if rb.sentence_minimal else 'F'}/"
            f"{'P' if rb.consistent else 'F'}/{'P' if rb.time_ok else 'F'}/{rb.wall_seconds:>6.2f}s"
        )
        mode = "svg+mp4" if insp_both else "framemd5+md5"
        detail = f"{mode}" if eq else f"{mode}; diff={diff}"
        lines.append(
            f"{ra.id:<4} {ra.name:<30} {ta:<23} {tb:<23} {'YES' if eq else 'NO':<6} {detail}"
        )
    return "\n".join(lines)


def exit_verdict(
    results: list[ScenarioResult],
    unit: str = "sentence",
    against_pairs: list[tuple[ScenarioResult, ScenarioResult, bool, str, bool]] | None = None,
    make_check_summary: str | None = None,
    make_check_passed: bool | None = None,
) -> tuple[int, str]:
    """Compute final exit code (0/1) and summary line strictly following the chosen unit and time verdict.

    Unavailable and untimed (high-load) scenarios count as not passed without being labelled tool failures.
    """
    if unit not in ("sentence", "chapter"):
        raise ValueError(f"unknown unit {unit!r}: expected 'sentence' or 'chapter'")
    n_tot = len(results)
    n_unavail = sum(1 for r in results if r.unavailable)
    avail = [r for r in results if not r.unavailable]
    if unit == "sentence":
        n_min = sum(1 for r in avail if r.sentence_minimal)
    else:
        n_min = sum(1 for r in avail if r.chapter_minimal)
    n_cons = sum(1 for r in avail if r.consistent)
    n_time_ok = sum(1 for r in avail if r.time_ok)
    n_not_timed = sum(1 for r in avail if not r.time_ok and r.time_status.startswith("not timed:"))
    n_over_budget = sum(1 for r in avail if not r.time_ok and not r.time_status.startswith("not timed:"))
    one_word = next((f"{r.wall_seconds:.2f}" for r in avail if r.id == "a"), "n/a")
    summary = (
        f"incremental ({unit}): {n_min} of {n_tot} scenarios minimal, "
        f"{n_cons} of {n_tot} consistent, {n_time_ok} of {n_tot} on time, "
        f"one word changed: {one_word} s"
    )
    if n_unavail:
        summary += f", unavailable: {n_unavail}"
    if n_not_timed:
        summary += f", not timed: {n_not_timed}"
    if n_over_budget:
        summary += f", over budget: {n_over_budget}"
    all_eq = True
    if against_pairs:
        avail_pairs = [p for p in against_pairs if not (p[0].unavailable or p[1].unavailable)]
        n_eq = sum(1 for _, _, eq, _, _ in avail_pairs if eq)
        all_eq = (n_eq == len(against_pairs))
        summary += f", against equal: {n_eq} of {len(against_pairs)}"
    if make_check_summary is not None:
        summary += f", make_check: {make_check_summary}"
    ok = (
        n_tot > 0
        and n_unavail == 0
        and n_min == n_tot
        and n_cons == n_tot
        and n_time_ok == n_tot
        and all_eq
        and (make_check_passed is not False)
    )
    return (0 if ok else 1), summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Check incremental computation in visually-explain.")
    p.add_argument("--tool", type=Path, default=DEFAULT_TOOL, help="Checkout containing visually-explain/bin/film")
    p.add_argument("--against", type=Path, help="Second checkout to compare outputs and timings against")
    p.add_argument("--unit", choices=("sentence", "chapter"), default="sentence",
                   help="Unit for exit code and final summary line (default: sentence); both columns are always printed")
    p.add_argument("--budget", default=None,
                   help="Time budget overrides in seconds (keys: nothing,one_word,pose; defaults depend on --unit)")
    p.add_argument("--load-gate", type=float, default=LOAD_GATE,
                   help=f"Refuse to judge time when 1m load > this value (default: {LOAD_GATE})")
    p.add_argument("--nix-wrap", action="store_true", default=False,
                   help="Wrap timed renders in `nix develop <tool>#visually-explain -c ...` (default: off)")
    p.add_argument("--no-nix-wrap", dest="nix_wrap", action="store_false",
                   help="Invoke bin/film directly without outer `nix develop` wrapper (default)")
    p.add_argument("--seed", type=int, default=None, help="Random seed for seeded scenario variants")
    p.add_argument("--only", help="Comma-separated scenario IDs to run (e.g. a,g,l)")
    p.add_argument("--film", type=Path, help="Override primary film folder (defaults to fixtures/five-chapter)")
    p.add_argument("--eleven-cache", type=Path, default=DEFAULT_ELEVEN_CACHE,
                   help="Path to kept ElevenLabs answers folder (default: ~/drafts/.../eleven/dns/elevenlabs_cache)")
    p.add_argument("--json", type=Path, dest="json_out", help="Write full structured report as JSON")
    p.add_argument("--repeat", type=int, default=None,
                   help="Repeats of incremental render (default: 1 in correctness phase, 5 in time phase)")
    p.add_argument("--phase", choices=("correctness", "time", "all"), default="all",
                   help="Run correctness (3-way parallel, untimed), time (budgeted scenarios serially under load gate), or all (default: all)")
    p.add_argument("--skip-make-check", action="store_true",
                   help="Skip make_check (by default runs on full suite when --only is not set)")
    p.add_argument("--with-make-check", action="store_true",
                   help="Force running make_check even when --only is set")
    args = p.parse_args(argv)

    budget = _parse_budget(args.budget, unit=args.unit)
    use_nix_wrap = bool(args.nix_wrap)

    primary_fixture = (args.film or (FIXTURES / "five-chapter")).resolve()
    screen_fixture = (FIXTURES / "five-chapter-screen").resolve()
    figure_fixture = (FIXTURES / "figure").resolve()
    wanted = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None
    all_scenarios = _build_scenarios(
        primary_fixture, screen_fixture, figure_fixture, args.eleven_cache, args.seed, only=wanted,
    )
    if not all_scenarios:
        print(f"check.py: no scenarios match --only {args.only!r}", file=sys.stderr)
        return 2

    corr_scenarios, timed_scenarios = _partition_scenarios_by_phase(all_scenarios, args.phase)
    active_ids = {sc["id"] for sc in corr_scenarios} | {sc["id"] for sc in timed_scenarios}
    scenarios = [sc for sc in all_scenarios if sc["id"] in active_ids]
    if not scenarios:
        print(f"check.py: no scenarios match --phase {args.phase!r} and --only {args.only!r}", file=sys.stderr)
        return 2

    # Pick one eligible scenario to run in reversed build order (clean-first)
    reversed_id = next(
        (
            sc["id"] for sc in scenarios
            if not sc.get("unavailable")
            and "mutate_tool" not in sc
            and not sc.get("mutate_tool_color_search")
            and not sc.get("expect_refusal")
            and not sc.get("sigkill_resume")
            and not sc.get("concurrent_renders")
            and sc["id"] not in ("l", "m")
        ),
        None,
    )

    results_by_id: dict[str, ScenarioResult] = {}
    against_by_id: dict[str, tuple[ScenarioResult, ScenarioResult, bool, str, bool]] = {}
    phase_timings: dict[str, float] = {}
    t_total0 = time.monotonic()

    with tempfile.TemporaryDirectory(prefix="ve-inc-") as td:
        work_root = Path(td)
        env_roots: list[Path] = []
        prev_sigterm = signal.getsignal(signal.SIGTERM)

        def _on_term(signum, frame) -> None:
            for er in env_roots:
                _cleanup_isolated_env(er)
            raise SystemExit(128 + signum)

        signal.signal(signal.SIGTERM, _on_term)
        try:
            env_inc_a = work_root / "ei_a"
            env_cln_a = work_root / "ec_a"
            env_roots.extend([env_inc_a, env_cln_a])
            runner_inc_a = ToolRunner(
                args.tool, env_override=_make_isolated_env(env_inc_a),
                wrapper_dir=work_root / "w_ia", nix_wrap=use_nix_wrap,
            )
            runner_cln_a = ToolRunner(
                args.tool, env_override=_make_isolated_env(env_cln_a),
                wrapper_dir=work_root / "w_ca", nix_wrap=False,
            )

            runner_inc_b = runner_cln_b = None
            if args.against:
                env_inc_b = work_root / "ei_b"
                env_cln_b = work_root / "ec_b"
                env_roots.extend([env_inc_b, env_cln_b])
                runner_inc_b = ToolRunner(
                    args.against, env_override=_make_isolated_env(env_inc_b),
                    wrapper_dir=work_root / "w_ib", nix_wrap=use_nix_wrap,
                )
                runner_cln_b = ToolRunner(
                    args.against, env_override=_make_isolated_env(env_cln_b),
                    wrapper_dir=work_root / "w_cb", nix_wrap=False,
                )

            base_cache_a: dict[tuple, dict] = {}
            clean_base_cache_a: dict[tuple, dict] = {}
            base_locks_a = _KeyedLock()
            clean_locks_a = _KeyedLock()
            base_cache_b: dict[tuple, dict] = {}
            clean_base_cache_b: dict[tuple, dict] = {}
            base_locks_b = _KeyedLock()
            clean_locks_b = _KeyedLock()
            print_lock = threading.Lock()

            def _exec_one(sc: dict, sc_rep: int, check_time: bool) -> tuple[str, ScenarioResult, tuple | None]:
                rev = (sc["id"] == reversed_id)
                keep_dirs = (runner_inc_b is not None and runner_cln_b is not None)
                res_a, inc_a = _run_scenario(
                    sc, runner_inc_a, runner_cln_a, base_cache_a, clean_base_cache_a,
                    work_root / "tool_a", sc_rep, require_inspect=True, reverse_order=rev,
                    budget=budget, load_gate=args.load_gate, check_time=check_time,
                    base_cache_locks=base_locks_a, clean_base_cache_locks=clean_locks_a,
                    keep_inc_dir=keep_dirs,
                )
                pair_out = None
                inc_b = None
                try:
                    if runner_inc_b is not None and runner_cln_b is not None:
                        res_b, inc_b = _run_scenario(
                            sc, runner_inc_b, runner_cln_b, base_cache_b, clean_base_cache_b,
                            work_root / "tool_b", sc_rep, require_inspect=False, reverse_order=rev,
                            budget=budget, load_gate=args.load_gate, check_time=check_time,
                            base_cache_locks=base_locks_b, clean_base_cache_locks=clean_locks_b,
                            keep_inc_dir=True,
                        )
                        if res_a.unavailable or res_b.unavailable or inc_a is None or inc_b is None:
                            pair_out = (res_a, res_b, False, f"unavailable: {res_a.unavailable or res_b.unavailable}", False)
                        elif sc.get("expect_refusal"):
                            eq_ref = (res_a.consistent and res_b.consistent)
                            pair_out = (res_a, res_b, eq_ref, "none" if eq_ref else "refusal mismatch", True)
                        else:
                            meta = _parse_plan_meta(sc["fixture"].resolve())
                            extra_env = {"PAPERSHOP_SECRETS": "/nonexistent/no-elevenlabs-secrets.json"} if sc.get("offline_eleven") else None
                            unset_env = {"ELEVENLABS_API_KEY"} if sc.get("offline_eleven") else None
                            eq, diff, insp_both, _ = _compare_outputs(
                                runner_inc_a, inc_a, runner_inc_b, inc_b, meta["chapters"],
                                same_toolchain=False, extra_env=extra_env, unset_env=unset_env,
                                require_inspect_a=True, require_inspect_b=False,
                            )
                            pair_out = (res_a, res_b, eq, diff, insp_both)
                            with print_lock:
                                print(
                                    f"[{res_a.id}] {res_a.name}: tool={res_a.wall_seconds:.2f}s "
                                    f"against={res_b.wall_seconds:.2f}s equal={eq}",
                                    file=sys.stderr, flush=True,
                                )
                    else:
                        with print_lock:
                            if res_a.unavailable:
                                print(
                                    f"[{res_a.id}] {res_a.name}: unavailable: {res_a.unavailable}",
                                    file=sys.stderr, flush=True,
                                )
                            else:
                                print(
                                    f"[{res_a.id}] {res_a.name}: ch-min={res_a.chapter_minimal} s-min={res_a.sentence_minimal} "
                                    f"consist={res_a.consistent} wall={res_a.wall_seconds:.2f}s cpu={res_a.cpu_seconds:.2f}s "
                                    f"order={res_a.build_order}",
                                    file=sys.stderr, flush=True,
                                )
                finally:
                    if inc_a is not None:
                        shutil.rmtree(inc_a, ignore_errors=True)
                    if inc_b is not None:
                        shutil.rmtree(inc_b, ignore_errors=True)
                return sc["id"], res_a, pair_out

            # Phase 1: correctness scenarios, 3 at a time, untimed
            if corr_scenarios:
                t_c0 = time.monotonic()
                corr_rep = max(1, args.repeat) if args.repeat is not None else 1
                with ThreadPoolExecutor(max_workers=min(3, len(corr_scenarios))) as ex:
                    futs = [ex.submit(_exec_one, sc, corr_rep, False) for sc in corr_scenarios]
                    for fut in futs:
                        sid, res_a, pair_out = fut.result()
                        results_by_id[sid] = res_a
                        if pair_out is not None:
                            against_by_id[sid] = pair_out
                phase_timings["correctness_scenarios_seconds"] = round(time.monotonic() - t_c0, 2)
                print(
                    f"[phase correctness] {len(corr_scenarios)} scenarios in "
                    f"{phase_timings['correctness_scenarios_seconds']:.2f}s (loadavg={_loadavg()})",
                    file=sys.stderr, flush=True,
                )

            # Phase 2: budgeted scenarios, serially, under load gate
            if timed_scenarios:
                if corr_scenarios:
                    _wait_for_self_cooldown(args.load_gate, label="phase time")
                t_t0 = time.monotonic()
                time_rep = max(1, args.repeat) if args.repeat is not None else 5
                for sc in timed_scenarios:
                    sid, res_a, pair_out = _exec_one(sc, time_rep, True)
                    results_by_id[sid] = res_a
                    if pair_out is not None:
                        against_by_id[sid] = pair_out
                phase_timings["time_scenarios_seconds"] = round(time.monotonic() - t_t0, 2)
                print(
                    f"[phase time] {len(timed_scenarios)} budgeted scenarios in "
                    f"{phase_timings['time_scenarios_seconds']:.2f}s (loadavg={_loadavg()})",
                    file=sys.stderr, flush=True,
                )
        finally:
            signal.signal(signal.SIGTERM, prev_sigterm)
            for er in env_roots:
                _cleanup_isolated_env(er)

    results = [results_by_id[sc["id"]] for sc in scenarios if sc["id"] in results_by_id]
    against_pairs = [against_by_id[sc["id"]] for sc in scenarios if sc["id"] in against_by_id]

    make_report = None
    run_mc = (not args.skip_make_check) and (args.with_make_check or args.only is None)
    if run_mc:
        if args.phase in ("all", "time") and (corr_scenarios or timed_scenarios):
            _wait_for_self_cooldown(args.load_gate, label="make_check")
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import make_check  # noqa: E402
        t_m0 = time.monotonic()
        make_report = make_check.run_make_check(
            tool=args.tool,
            against=args.against,
            load_gate=args.load_gate,
            phase=args.phase,
        )
        phase_timings["make_check_seconds"] = round(time.monotonic() - t_m0, 2)
        print()
        print(make_check._format_report(make_report))

    phase_timings["total_seconds"] = round(time.monotonic() - t_total0, 2)

    if args.against is not None:
        print(_format_against_table(against_pairs))
    else:
        print(_format_table(results))

    code, summary = exit_verdict(
        results,
        unit=args.unit,
        against_pairs=against_pairs if args.against is not None else None,
        make_check_summary=make_report.summary if make_report is not None else None,
        make_check_passed=make_report.passed if make_report is not None else None,
    )
    print(summary)
    timing_bits = ", ".join(f"{k}={v:.2f}s" for k, v in phase_timings.items())
    print(f"phase timings ({args.phase}): {timing_bits} (loadavg={_loadavg()})")

    if args.json_out:
        def _serialize(r: ScenarioResult) -> dict:
            d = dataclasses.asdict(r)
            d["expectation"]["chapter_steps"] = sorted(d["expectation"]["chapter_steps"])
            der = d["derived"]
            der["permitted_costly"] = sorted(der["permitted_costly"])
            der["permitted_cheap"] = sorted(der["permitted_cheap"])
            der["necessary_frame_counts"] = {
                str(k): len(v) for k, v in der["necessary_frames"].items()
            }
            del der["necessary_frames"]
            return d

        payload = {
            "tool": str(args.tool.resolve()),
            "against": str(args.against.resolve()) if args.against else None,
            "unit": args.unit,
            "phase": args.phase,
            "phase_timings": phase_timings,
            "budget": budget,
            "load_gate": args.load_gate,
            "seed": args.seed,
            "repeat": args.repeat,
            "eleven_cache": str(args.eleven_cache),
            "summary": summary,
            "exit_code": code,
            "make_check": dataclasses.asdict(make_report) if make_report is not None else None,
            "scenarios": [_serialize(r) for r in results],
        }
        if args.against is not None:
            payload["against_comparison"] = [
                {
                    "id": ra.id,
                    "outputs_equal": eq,
                    "diff": diff,
                    "inspect_both": insp_both,
                    "tool": _serialize(ra),
                    "against": _serialize(rb),
                }
                for ra, rb, eq, diff, insp_both in against_pairs
            ]
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(payload, indent=2) + "\n")

    return code


if __name__ == "__main__":
    sys.exit(main())
