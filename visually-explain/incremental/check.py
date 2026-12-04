#!/usr/bin/env python3
"""Frozen incremental-computation harness for visually-explain.

Drives `visually-explain/bin/film` purely from outside as a subprocess (importing
nothing from `film/`), so the exact same harness can judge any revision of the
tool and compare two checkouts via `--against`.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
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

SAME_LENGTH_SWAPS = {
    "small": "brief",
    "change": "update",
    "keeps": "holds",
    "moves": "steps",
    "shows": "marks",
    "starts": "begins",
    "stays": "rests",
    "first": "early",
    "later": "after",
    "finds": "spots",
    "plain": "clear",
    "gives": "sends",
    "makes": "forms",
    "takes": "grabs",
    "value": "entry",
    "count": "total",
    "every": "whole",
    "works": "ticks",
    "waits": "stays",
    "looks": "reads",
    "drops": "falls",
    "holds": "keeps",
    "names": "calls",
    "turns": "spins",
    "lines": "items",
    "words": "lines",
    "frame": "image",
    "check": "audit",
    "saved": "fixed",
    "front": "start",
    "lower": "below",
    "above": "over",
    "alone": "solo",
    "whole": "full",
    "still": "quiet",
    "close": "tight",
    "short": "brief",
    "right": "exact",
    "wrong": "false",
    "clean": "clear",
    "fresh": "novel",
    "quick": "rapid",
    "piece": "chunk",
    "place": "point",
    "point": "place",
    "story": "tale",
    "watch": "study",
    "build": "craft",
    "write": "draft",
    "stage": "phase",
    "round": "cycle",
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
    notes: list[str] = field(default_factory=list)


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


def _first_byte_diff(a: Path, b: Path) -> str | None:
    ba, bb = a.read_bytes(), b.read_bytes()
    if ba == bb:
        return None
    limit = min(len(ba), len(bb))
    for i in range(limit):
        if ba[i] != bb[i]:
            return f"byte {i}: inc=0x{ba[i]:02x} != clean=0x{bb[i]:02x} (sizes {len(ba)} vs {len(bb)})"
    return f"length mismatch: inc={len(ba)} != clean={len(bb)}"


def _copy_tool_checkout(src_checkout: Path, dst_checkout: Path) -> Path:
    """Create a throwaway copy of the tool checkout without touching the original."""
    src_ve = src_checkout / "visually-explain"
    dst_ve = dst_checkout / "visually-explain"
    dst_checkout.mkdir(parents=True, exist_ok=True)
    for top_file in ("flake.nix", "flake.lock"):
        p = src_checkout / top_file
        if p.is_file():
            shutil.copy2(p, dst_checkout / top_file)
    shutil.copytree(
        src_ve,
        dst_ve,
        ignore=shutil.ignore_patterns(".venv", ".cache", "__pycache__", "*.pyc", "incremental"),
    )
    orig_venv = src_ve / ".venv"
    if orig_venv.exists():
        os.symlink(orig_venv.resolve(), dst_ve / ".venv")
    orig_tools = src_checkout / ".cache" / "tools"
    if orig_tools.exists():
        (dst_checkout / ".cache").mkdir(parents=True, exist_ok=True)
        os.symlink(orig_tools.resolve(), dst_checkout / ".cache" / "tools")
    return dst_checkout


class ToolRunner:
    """Invokes `visually-explain/bin/film` and `ffmpeg` for a given checkout."""

    def __init__(self, checkout: Path, env_override: dict[str, str] | None = None,
                 env_unset: set[str] | None = None):
        self.checkout = checkout.resolve()
        self.bin_film = self.checkout / "visually-explain" / "bin" / "film"
        if not self.bin_film.is_file():
            raise FileNotFoundError(f"no film binary at {self.bin_film}")
        self.env_override = dict(env_override or {})
        own_venv = self.checkout / "visually-explain" / ".venv"
        fallback_venv = DEFAULT_TOOL / "visually-explain" / ".venv"
        if not own_venv.exists() and fallback_venv.exists() and "UV_PROJECT_ENVIRONMENT" not in self.env_override:
            self.env_override["UV_PROJECT_ENVIRONMENT"] = str(fallback_venv.resolve())
            self.env_override.setdefault("UV_OFFLINE", "1")
        self.env_unset = set(env_unset or ())
        self._ffmpeg = self._find_tool("ffmpeg")
        self._inspect_ok: bool | None = None

    def _find_tool(self, name: str) -> list[str]:
        found = shutil.which(name)
        if found:
            return [found]
        local = self.checkout / ".cache" / "tools" / f"{name}-bin" / "bin" / name
        if local.is_file():
            return [str(local)]
        return ["nix", "--extra-experimental-features", "nix-command flakes",
                "develop", f"{self.checkout}#visually-explain", "-c", name]

    def _env(self, extra: dict[str, str] | None = None,
             unset: set[str] | None = None) -> dict[str, str]:
        env = dict(os.environ)
        for k in self.env_unset | set(unset or ()):
            env.pop(k, None)
        env.update(self.env_override)
        if extra:
            env.update(extra)
        return env

    def render(self, film_dir: Path, extra_args: list[str] | None = None,
               extra_env: dict[str, str] | None = None,
               unset_env: set[str] | None = None,
               timeout: int = 600) -> tuple[float, subprocess.CompletedProcess, list[dict]]:
        times_path = film_dir / "times.jsonl"
        before_size = times_path.stat().st_size if times_path.is_file() else 0
        cmd = [str(self.bin_film), "render", str(film_dir), *(extra_args or [])]
        t0 = time.monotonic()
        proc = subprocess.run(
            cmd,
            cwd=str(self.checkout),
            env=self._env(extra_env, unset_env),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        elapsed = time.monotonic() - t0
        if proc.returncode != 0:
            raise RuntimeError(
                f"render failed ({proc.returncode}) for {film_dir}:\n"
                f"stdout: {proc.stdout[-800:]}\nstderr: {proc.stderr[-800:]}"
            )
        new_records = []
        if times_path.is_file():
            with open(times_path, "rb") as f:
                f.seek(before_size)
                tail = f.read().decode("utf-8", errors="replace")
            for line in tail.splitlines():
                line = line.strip()
                if line:
                    new_records.append(json.loads(line))
        return elapsed, proc, new_records

    def inspect(self, film_dir: Path, chapter: int | None = None,
                extra_env: dict[str, str] | None = None,
                unset_env: set[str] | None = None,
                timeout: int = 300) -> dict | None:
        if self._inspect_ok is False:
            return None
        cmd = [str(self.bin_film), "inspect", str(film_dir)]
        if chapter is not None:
            cmd += ["--chapter", str(chapter)]
        proc = subprocess.run(
            cmd,
            cwd=str(self.checkout),
            env=self._env(extra_env, unset_env),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc.returncode != 0:
            if "invalid choice: 'inspect'" in proc.stderr or "invalid choice: \"inspect\"" in proc.stderr:
                self._inspect_ok = False
                return None
            raise RuntimeError(f"inspect failed ({proc.returncode}): {proc.stderr[-500:]}")
        self._inspect_ok = True
        return json.loads(proc.stdout)

    def framemd5(self, mp4: Path, stream: str) -> list[tuple[str, str]]:
        """Decoded per-frame (or per-packet) MD5s via ffmpeg's framemd5 muxer."""
        cmd = [*self._ffmpeg, "-v", "error", "-i", str(mp4), "-map", f"0:{stream}", "-f", "framemd5", "-"]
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
    frame_diff_source: dict[int, str] = {}
    sound_changed: list[int] = []
    file_changed: list[int] = []

    clean_is_already_cached = (clean_dir == base_dir)

    for n in range(1, chapters + 1):
        base_mp4 = base_dir / f"ch{n}.mp4"
        start_mp4 = start_from / f"ch{n}.mp4"
        clean_mp4 = clean_dir / f"ch{n}.mp4"

        b_ch = base_by_ch.get(n)
        c_ch = clean_by_ch.get(n)

        if clean_is_already_cached:
            if c_ch is not None:
                chapter_total_frames[n] = int(c_ch["frames"])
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
            diffs = [i for i in range(min(len(bh), len(ch_h))) if bh[i] != ch_h[i]]
            if len(bh) != len(ch_h):
                first_d = diffs[0] if diffs else min(len(bh), len(ch_h))
                nec = list(range(first_d, len(ch_h)))
                if not nec and len(ch_h) > 0:
                    nec = [len(ch_h) - 1]
            else:
                nec = diffs
            src = "svg"
            snd_diff = (
                b_ch["sound_sha256"] != c_ch["sound_sha256"]
                or b_ch["fx_sha256"] != c_ch["fx_sha256"]
                or b_ch["sound_samples"] != c_ch["sound_samples"]
            )
            # If SVGs/sound samples match but rendered MP4 media differs (e.g. font/raster change), use decoded media
            if not nec and base_mp4.is_file() and clean_mp4.is_file():
                if _sha256_file(base_mp4) != _sha256_file(clean_mp4):
                    va = runner.framemd5(base_mp4, "v")
                    vb = runner.framemd5(clean_mp4, "v")
                    v_diffs = [i for i in range(min(len(va), len(vb))) if va[i] != vb[i]]
                    if len(va) != len(vb):
                        first_v = v_diffs[0] if v_diffs else min(len(va), len(vb))
                        nec = list(range(first_v, len(vb)))
                    else:
                        nec = v_diffs
                    if nec:
                        src = "framemd5"
            if not snd_diff and base_mp4.is_file() and clean_mp4.is_file():
                if _sha256_file(base_mp4) != _sha256_file(clean_mp4):
                    if runner.audio_md5(base_mp4) != runner.audio_md5(clean_mp4):
                        snd_diff = True
        else:
            # Fallback when inspect is not available (e.g. --against an older checkout)
            va = runner.framemd5(base_mp4, "v") if base_mp4.is_file() else []
            vb = runner.framemd5(clean_mp4, "v") if clean_mp4.is_file() else []
            chapter_total_frames[n] = len(vb)
            v_diffs = [i for i in range(min(len(va), len(vb))) if va[i] != vb[i]]
            if len(va) != len(vb):
                first_v = v_diffs[0] if v_diffs else min(len(va), len(vb))
                nec = list(range(first_v, len(vb)))
            else:
                nec = v_diffs
            src = "framemd5"
            snd_diff = (
                (not base_mp4.is_file())
                or (not clean_mp4.is_file())
                or (runner.audio_md5(base_mp4) != runner.audio_md5(clean_mp4))
            )

        if nec:
            necessary_frames[n] = nec
            frame_runs[n] = _contiguous_runs(nec)
            frame_diff_source[n] = src
        if snd_diff:
            sound_changed.append(n)

        if not start_mp4.is_file() or not clean_mp4.is_file() or _sha256_file(start_mp4) != _sha256_file(clean_mp4):
            file_changed.append(n)

    film_changed = False
    for name in ("film.mp4", "film.json", "sfx.wav"):
        ps, pc = start_from / name, clean_dir / name
        if ps.is_file() != pc.is_file():
            film_changed = True
            break
        if ps.is_file() and _sha256_file(ps) != _sha256_file(pc):
            film_changed = True
            break

    permitted_costly: set[str] = set()
    for n in spoken_sentences:
        permitted_costly.add(f"ch{n} speak")
    for n in necessary_frames:
        permitted_costly.add(f"ch{n} frames")
    for n in sound_changed:
        permitted_costly.add(f"ch{n} audio")
    for n in file_changed:
        permitted_costly.add(f"ch{n} file")
    if film_changed:
        permitted_costly.add("film")

    # Cheap work is permitted when its inputs changed (allowing early cutoff)
    tool_render_changed = bool(tool_mutated and (necessary_frames or sound_changed or file_changed or film_changed))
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
    if film_changed:
        parts.append("film=yes")
    if not parts:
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
    )


def _check_frame_ranges_against_derived(
    ch_n: int,
    ranges: list[tuple[int, int]],
    derived: DerivedPermission,
    unit_frames: int,
) -> list[str]:
    """Check drawn half-open frame ranges [lo, hi) against derived necessary runs + 2*unit per run."""
    errs: list[str] = []
    nec = derived.necessary_frames.get(ch_n, [])
    runs = derived.frame_runs.get(ch_n, [])
    total = derived.chapter_total_frames.get(ch_n, 0)
    if not nec:
        if ranges:
            errs.append(f"ch{ch_n} drew frames {ranges} when 0 frames changed")
        return errs
    drawn_count = sum(hi - lo for lo, hi in ranges)
    max_allowed = min(total, len(nec) + 2 * unit_frames * len(runs))
    if drawn_count > max_allowed:
        errs.append(
            f"ch{ch_n} drew {drawn_count} frames > permitted {max_allowed} "
            f"(necessary={len(nec)}, runs={len(runs)}, unit={unit_frames})"
        )
    allowed_windows = [(max(0, lo - unit_frames), min(total, hi + unit_frames)) for lo, hi in runs]
    for lo, hi in ranges:
        # Every drawn frame must lie inside at least one expanded run window
        for f in range(lo, hi):
            if not any(wlo <= f < whi for wlo, whi in allowed_windows):
                errs.append(
                    f"ch{ch_n} drew frame {f} outside permitted windows {allowed_windows}"
                )
                break
        if errs:
            break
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


def _evaluate_minimality(
    records: list[dict],
    derived: DerivedPermission,
    before_mp4_snap: dict[str, tuple[str, int, int]],
    after_mp4_snap: dict[str, tuple[str, int, int]],
    chapters: int,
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
    duplicates = sorted(s for s, c in all_counts.items() if c > 1)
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
    touched_unchanged_mp4s: list[str] = []
    for n in range(1, chapters + 1):
        name = f"ch{n}.mp4"
        if n not in derived.file_changed and name in before_mp4_snap:
            if before_mp4_snap.get(name) != after_mp4_snap.get(name):
                touched_unchanged_mp4s.append(name)
    if not derived.film_changed and "film.mp4" in before_mp4_snap:
        if before_mp4_snap.get("film.mp4") != after_mp4_snap.get("film.mp4"):
            touched_unchanged_mp4s.append("film.mp4")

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
            step_recs = by_step.get(step_name, [])
            if step_recs:
                rec = step_recs[0]
                raw_sents = rec.get("sentences")
                sent_count = derived.chapter_sentence_counts.get(n, 0)
                parsed_sents, err = _validate_sentences_record(raw_sents, sent_count)
                if err is not None:
                    reasons.append(f"{step_name}: {err}")
                else:
                    allowed = set(derived.spoken_sentences.get(n, []))
                    extra_s = sorted(set(parsed_sents) - allowed)
                    if extra_s:
                        reasons.append(
                            f"{step_name}: spoke unpermitted sentences {extra_s} (permitted {sorted(allowed)})"
                        )
        # Check every chapter that ran frames
        for n in range(1, chapters + 1):
            step_name = f"ch{n} frames"
            step_recs = by_step.get(step_name, [])
            if step_recs:
                rec = step_recs[0]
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
    for name in ("film.json", "sfx.wav", *(f"ch{n}.mp4" for n in range(1, chapters + 1)), "film.mp4"):
        pa, pb = dir_a / name, dir_b / name
        if pa.is_file() != pb.is_file():
            return False
        if pa.is_file() and _sha256_file(pa) != _sha256_file(pb):
            return False
    return True


def _compare_outputs(
    runner_a: ToolRunner,
    dir_a: Path,
    runner_b: ToolRunner,
    dir_b: Path,
    chapters: int,
    same_toolchain: bool,
    extra_env: dict[str, str] | None = None,
    unset_env: set[str] | None = None,
    inspect_chapter: int | None = None,
) -> tuple[bool, str, bool]:
    """Compare rendered outputs of dir_a (incremental) vs dir_b (clean or --against)."""
    diffs = []
    differing_mp4s = []

    for name in ("film.json", "sfx.wav"):
        pa, pb = dir_a / name, dir_b / name
        if pa.is_file() != pb.is_file():
            diffs.append(f"{name}: presence mismatch ({pa.is_file()} vs {pb.is_file()})")
        elif pa.is_file() and _sha256_file(pa) != _sha256_file(pb):
            d = _first_byte_diff(pa, pb)
            if d:
                diffs.append(f"{name} {d}")

    mp4s = [*(f"ch{n}.mp4" for n in range(1, chapters + 1)), "film.mp4"]
    for name in mp4s:
        pa, pb = dir_a / name, dir_b / name
        if not pa.is_file() or not pb.is_file():
            diffs.append(f"{name}: missing ({pa.is_file()} vs {pb.is_file()})")
            continue
        if _sha256_file(pa) != _sha256_file(pb):
            differing_mp4s.append(name)

    ch_arg = None if (differing_mp4s or not same_toolchain) else (inspect_chapter or 1)
    insp_a = runner_a.inspect(dir_a, chapter=ch_arg, extra_env=extra_env, unset_env=unset_env)
    insp_b = runner_b.inspect(dir_b, chapter=ch_arg, extra_env=extra_env, unset_env=unset_env)
    inspect_supported = (insp_a is not None) and (insp_b is not None)
    if inspect_supported:
        chs_a = insp_a["chapters"]
        chs_b = insp_b["chapters"]
        if len(chs_a) != len(chs_b):
            diffs.append(f"inspect chapter count: {len(chs_a)} != {len(chs_b)}")
        else:
            for ca, cb in zip(chs_a, chs_b):
                cn = ca["chapter"]
                if ca["frames"] != cb["frames"]:
                    diffs.append(f"ch{cn} SVG frame count: {ca['frames']} != {cb['frames']}")
                else:
                    for idx, (ha, hb) in enumerate(zip(ca["svg_hashes"], cb["svg_hashes"])):
                        if ha != hb:
                            diffs.append(f"ch{cn} SVG frame {idx}: {ha} != {hb}")
                            break
                if ca["sound_sha256"] != cb["sound_sha256"]:
                    diffs.append(
                        f"ch{cn} sound samples: {ca['sound_sha256'][:12]} != {cb['sound_sha256'][:12]}"
                    )
                if ca["fx_sha256"] != cb["fx_sha256"]:
                    diffs.append(f"ch{cn} fx samples: {ca['fx_sha256'][:12]} != {cb['fx_sha256'][:12]}")

    for name in differing_mp4s:
        pa, pb = dir_a / name, dir_b / name
        va = runner_a.framemd5(pa, "v")
        vb = runner_b.framemd5(pb, "v")
        if len(va) != len(vb):
            diffs.append(f"{name} video frame count: {len(va)} != {len(vb)}")
        else:
            for idx, (fa, fb) in enumerate(zip(va, vb)):
                if fa != fb:
                    diffs.append(f"{name} video frame {idx} (pts={fa[0]}): {fa[1][:12]} != {fb[1][:12]}")
                    break
        aa = runner_a.audio_md5(pa)
        ab = runner_b.audio_md5(pb)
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
            d = _first_byte_diff(pa, pb)
            if d:
                diffs.append(f"{name} raw mp4 {d}")

    return (not diffs), (diffs[0] if diffs else "none"), inspect_supported


def _mp4_snapshot(film_dir: Path, chapters: int) -> dict[str, tuple[str, int, int]]:
    snap = {}
    for name in [*(f"ch{n}.mp4" for n in range(1, chapters + 1)), "film.mp4"]:
        p = film_dir / name
        if p.is_file():
            st = p.stat()
            snap[name] = (_sha256_file(p), st.st_mtime_ns, st.st_ino)
    return snap


def _build_scenarios(
    primary_fixture: Path,
    figure_fixture: Path,
    eleven_cache_src: Path,
    seed: int | None,
    only: set[str] | None = None,
) -> list[dict]:
    meta = _parse_plan_meta(primary_fixture)
    fig_meta = _parse_plan_meta(figure_fixture)
    rng = random.Random(seed) if seed is not None else None
    n_ch = meta["chapters"]
    want = lambda sid: (only is None) or (sid in only)
    scenarios = []

    edits_a = _find_safe_word_edits(primary_fixture, meta, SAME_LENGTH_SWAPS) if any(want(x) for x in ("a", "h", "m")) else []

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

    # i. a tool file that cannot affect a film (film/judge.py gets a comment) on a throwaway copy
    if want("i"):
        comment_tag = f"seed-{rng.randint(1, 99999)}" if rng is not None else "canonical"

        def mutate_tool_i(tool_copy: Path, tag: str = comment_tag) -> None:
            jp = tool_copy / "visually-explain" / "film" / "judge.py"
            jp.write_text(jp.read_text() + f"\n# harmless comment ({tag})\n")

        scenarios.append({
            "id": "i",
            "name": "non-render tool file comment",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": f"film/judge.py comment ({comment_tag})",
            "apply": lambda d: None,
            "mutate_tool": mutate_tool_i,
            "expectation": Expectation(
                chapter_words="nothing rebuilt; chN.mp4 and film.mp4 bytes and mtimes untouched",
                sentence_words="nothing rebuilt; chN.mp4 and film.mp4 bytes and mtimes untouched",
                chapter_steps=frozenset(),
                sentence_checks={},
                expect_mp4_untouched=True,
                expect_differs_from_base=False,
            ),
        })

    # j. a font file changed (throwaway tool copy; output MUST rebuild and MUST differ from base)
    if want("j"):
        def mutate_tool_j(tool_copy: Path) -> None:
            fonts = tool_copy / "visually-explain" / "film" / "fonts"
            semi = (fonts / "Geist-SemiBold.otf").read_bytes()
            mreg = (fonts / "GeistMono-Regular.otf").read_bytes()
            (fonts / "Geist-Regular.otf").write_bytes(semi)
            (fonts / "Geist-Medium.otf").write_bytes(semi)
            (fonts / "GeistMono-Medium.otf").write_bytes(mreg)

        fig_chs = fig_meta["chapters"]
        steps_j = {"film"}
        for k in range(1, fig_chs + 1):
            steps_j |= {f"ch{k} stage", f"ch{k} frames", f"ch{k} file"}
        scenarios.append({
            "id": "j",
            "name": "font file changed",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": "replace Geist Regular/Medium with SemiBold & Mono Medium with Regular",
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
            if not src.is_dir():
                raise RuntimeError(f"kept ElevenLabs cache not found at {src}")
            shutil.copytree(src, d / "elevenlabs_cache")
            if rev:
                (d / "voice.txt").write_text(eleven_line)

        def apply_k(d: Path, rev: bool = reverse_k) -> None:
            (d / "voice.txt").write_text("local\n" if rev else eleven_line)

        scenarios.append({
            "id": "k",
            "name": "voice.txt switch (offline)",
            "fixture": figure_fixture,
            "inspect_chapter": 1,
            "variant": "elevenlabs -> local" if reverse_k else "local -> elevenlabs (kept cache)",
            "setup_base": setup_k,
            "apply": apply_k,
            "offline_eleven": True,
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

    return scenarios


def _run_scenario(
    sc: dict,
    runner: ToolRunner,
    base_cache: dict[tuple, tuple[Path, dict | None]],
    work_root: Path,
    repeat: int,
) -> tuple[ScenarioResult, Path]:
    fixture = sc["fixture"].resolve()
    meta = _parse_plan_meta(fixture)
    chapters = meta["chapters"]
    exp: Expectation = sc["expectation"]

    extra_env: dict[str, str] | None = None
    unset_env: set[str] | None = None
    if sc.get("offline_eleven"):
        extra_env = {"PAPERSHOP_SECRETS": "/nonexistent/no-elevenlabs-secrets.json"}
        unset_env = {"ELEVENLABS_API_KEY"}

    # Scenarios i and j mutate a throwaway copy of the tool checkout, never the real checkout
    tool_mutated = "mutate_tool" in sc
    if tool_mutated:
        tool_copy = _copy_tool_checkout(runner.checkout, work_root / f"tool_{sc['id']}")
        active_runner = ToolRunner(tool_copy, runner.env_override, runner.env_unset)
        base_dir = work_root / f"sc_{sc['id']}_base"
        shutil.copytree(fixture, base_dir)
        active_runner.render(base_dir, extra_env=extra_env, unset_env=unset_env)
        base_inspect = active_runner.inspect(base_dir, chapter=None, extra_env=extra_env, unset_env=unset_env)
        sc["mutate_tool"](tool_copy)
    else:
        active_runner = runner
        cache_key = (fixture, sc["id"] if "setup_base" in sc else "plain")
        if cache_key not in base_cache:
            base_dir = work_root / f"base_{fixture.name}_{cache_key[1]}"
            shutil.copytree(fixture, base_dir)
            if "setup_base" in sc:
                sc["setup_base"](base_dir)
            active_runner.render(base_dir, extra_env=extra_env, unset_env=unset_env)
            base_inspect = active_runner.inspect(base_dir, chapter=None, extra_env=extra_env, unset_env=unset_env)
            base_cache[cache_key] = (base_dir, base_inspect)
        base_dir, base_inspect = base_cache[cache_key]

    notes: list[str] = []

    # Undo scenario m: first render the changed state once, then time reverting to base
    prior_dirs = [base_dir]
    if sc.get("undo_revert"):
        mid_dir = work_root / f"sc_{sc['id']}_mid"
        shutil.copytree(base_dir, mid_dir)
        sc["apply"](mid_dir)
        active_runner.render(mid_dir, extra_env=extra_env, unset_env=unset_env)
        start_from = mid_dir
        prior_dirs.append(mid_dir)
    else:
        start_from = base_dir

    wall_times = []
    last_records = []
    last_stderr = ""
    last_stdout = ""
    last_inc_dir = None
    last_before_snap: dict[str, tuple[str, int, int]] = {}
    last_after_snap: dict[str, tuple[str, int, int]] = {}
    mp4_untouched = None
    eleven_before = _dir_manifest(start_from / "elevenlabs_cache") if sc.get("offline_eleven") else {}

    for rep in range(repeat):
        inc_dir = work_root / f"sc_{sc['id']}_inc_{rep}"
        shutil.copytree(start_from, inc_dir)
        before_snap = _mp4_snapshot(inc_dir, chapters)
        if sc.get("undo_revert"):
            for p in fixture.rglob("*"):
                if p.is_file():
                    rel = p.relative_to(fixture)
                    shutil.copy2(p, inc_dir / rel)
        else:
            sc["apply"](inc_dir)
        dt, proc, records = active_runner.render(inc_dir, extra_env=extra_env, unset_env=unset_env)
        after_snap = _mp4_snapshot(inc_dir, chapters)
        wall_times.append(dt)
        last_records = records
        last_stderr = proc.stderr
        last_stdout = proc.stdout
        last_inc_dir = inc_dir
        last_before_snap = before_snap
        last_after_snap = after_snap
        if rep == 0:
            mp4_untouched = (before_snap == after_snap)

    if sc.get("offline_eleven"):
        eleven_after = _dir_manifest(last_inc_dir / "elevenlabs_cache")
        if eleven_after != eleven_before:
            notes.append("elevenlabs_cache was modified during offline render")
        if "elevenlabs characters newly paid for:" in last_stdout and "newly paid for: 0" not in last_stdout:
            notes.append(f"unexpected paid ElevenLabs output: {last_stdout.strip()}")

    # Clean build of changed text in a brand-new empty-cache folder
    if sc["id"] in ("l", "m"):
        clean_dir = base_dir
        clean_inspect = base_inspect
    else:
        clean_dir = work_root / f"sc_{sc['id']}_clean"
        shutil.copytree(fixture, clean_dir)
        if "setup_base" in sc:
            sc["setup_base"](clean_dir)
        sc["apply"](clean_dir)
        active_runner.render(clean_dir, extra_env=extra_env, unset_env=unset_env)
        clean_inspect = active_runner.inspect(clean_dir, chapter=None, extra_env=extra_env, unset_env=unset_env)

    derived = _derive_permission(
        base_dir=base_dir,
        start_from=start_from,
        clean_dir=clean_dir,
        prior_dirs=prior_dirs,
        chapters=chapters,
        base_inspect=base_inspect,
        clean_inspect=clean_inspect,
        runner=active_runner,
        tool_mutated=tool_mutated,
    )

    # Note any disagreement between legacy hand-written expectations and derived permission
    hand_costly = frozenset(s for s in exp.chapter_steps if COSTLY_STEP.match(s))
    if hand_costly != derived.permitted_costly:
        notes.append(
            f"note: hand-written costly {sorted(hand_costly)} != derived {sorted(derived.permitted_costly)}"
        )

    consistent, first_diff, inspect_ok = _compare_outputs(
        active_runner, last_inc_dir, active_runner, clean_dir, chapters,
        same_toolchain=True, extra_env=extra_env, unset_env=unset_env,
        inspect_chapter=sc.get("inspect_chapter"),
    )

    differs_from_base = not _outputs_byte_equal(last_inc_dir, base_dir, chapters)
    clean_differs_from_base = not _outputs_byte_equal(clean_dir, base_dir, chapters)
    if exp.expect_differs_from_base and not clean_differs_from_base:
        notes.append("clean output did not differ from base build (edit had no observable effect)")
        consistent = False
        if first_diff == "none":
            first_diff = "clean output equals base build (expected change did not take effect)"
    if (exp.expect_differs_from_base or clean_differs_from_base) and not differs_from_base:
        notes.append("incremental output did not differ from base build")
        consistent = False
        if first_diff == "none":
            first_diff = "output equals base build (expected change did not take effect)"
    if not derived.film_changed and not derived.file_changed and not mp4_untouched:
        notes.append("mp4 file(s) were rewritten on no-op/early-cutoff render")

    (
        ran_steps,
        ran_build_steps,
        duplicates,
        unexpected,
        missing,
        unobservable,
        ch_min,
        sent_min,
        sent_reason,
    ) = _evaluate_minimality(last_records, derived, last_before_snap, last_after_snap, chapters)

    res = ScenarioResult(
        id=sc["id"],
        name=sc["name"],
        fixture=fixture.name,
        variant=sc["variant"],
        expectation=exp,
        derived=derived,
        ran_steps=ran_steps,
        ran_build_steps=ran_build_steps,
        duplicate_steps=duplicates,
        unexpected_steps=unexpected,
        missing_steps=missing,
        unobservable=unobservable,
        chapter_minimal=ch_min,
        sentence_minimal=sent_min,
        sentence_reason=sent_reason,
        consistent=consistent,
        first_diff=first_diff,
        mp4_untouched=mp4_untouched,
        differs_from_base=differs_from_base,
        inspect_supported=inspect_ok,
        wall_seconds=round(statistics.median(wall_times), 3),
        all_wall_seconds=[round(t, 3) for t in wall_times],
        loadavg=_loadavg(),
        critical_path=_critical_path(last_stderr),
        notes=notes,
    )
    return res, last_inc_dir


def _format_table(results: list[ScenarioResult]) -> str:
    header = (
        f"{'id':<3} {'scenario':<30} {'ch-min':<6} {'s-min':<6} {'consist':<7} "
        f"{'wall(s)':>7} {'load':<15} {'detail'}"
    )
    lines = [header, "-" * len(header)]
    for r in results:
        load_str = f"{r.loadavg[0]:.2f}/{r.loadavg[1]:.2f}/{r.loadavg[2]:.2f}"
        detail_parts = []
        if not r.consistent:
            detail_parts.append(f"diff={r.first_diff}")
        if r.unexpected_steps:
            detail_parts.append(f"extra={','.join(r.unexpected_steps[:4])}" +
                                ("…" if len(r.unexpected_steps) > 4 else ""))
        if r.duplicate_steps:
            detail_parts.append(f"dup={','.join(r.duplicate_steps)}")
        if not detail_parts and not r.sentence_minimal:
            detail_parts.append(r.sentence_reason)
        if not detail_parts:
            detail_parts.append("ok")
        lines.append(
            f"{r.id:<3} {r.name:<30} "
            f"{'PASS' if r.chapter_minimal else 'FAIL':<6} "
            f"{'PASS' if r.sentence_minimal else 'FAIL':<6} "
            f"{'PASS' if r.consistent else 'FAIL':<7} "
            f"{r.wall_seconds:>7.2f} {load_str:<15} {'; '.join(detail_parts)}"
        )
    lines.append("")
    lines.append("derived necessary sets:")
    for r in results:
        extra_notes = [n for n in r.notes if n.startswith("note:")]
        suffix = f" | {'; '.join(extra_notes)}" if extra_notes else ""
        lines.append(f"  {r.id:<3} [{r.fixture}] {r.derived.summary}{suffix}")
    return "\n".join(lines)


def _format_against_table(pairs: list[tuple[ScenarioResult, ScenarioResult, bool, str, bool]]) -> str:
    header = (
        f"{'id':<3} {'scenario':<30} "
        f"{'tool(ch/s/c/wall)':<21} {'against(ch/s/c/wall)':<21} {'equal':<6} {'detail'}"
    )
    lines = [header, "-" * len(header)]
    for ra, rb, eq, diff, insp_both in pairs:
        ta = (
            f"{'P' if ra.chapter_minimal else 'F'}/{'P' if ra.sentence_minimal else 'F'}/"
            f"{'P' if ra.consistent else 'F'}/{ra.wall_seconds:>6.2f}s"
        )
        tb = (
            f"{'P' if rb.chapter_minimal else 'F'}/{'P' if rb.sentence_minimal else 'F'}/"
            f"{'P' if rb.consistent else 'F'}/{rb.wall_seconds:>6.2f}s"
        )
        mode = "svg+mp4" if insp_both else "framemd5+md5"
        detail = f"{mode}" if eq else f"{mode}; diff={diff}"
        lines.append(
            f"{ra.id:<3} {ra.name:<30} {ta:<21} {tb:<21} {'YES' if eq else 'NO':<6} {detail}"
        )
    return "\n".join(lines)


def exit_verdict(
    results: list[ScenarioResult],
    unit: str = "sentence",
    against_pairs: list[tuple[ScenarioResult, ScenarioResult, bool, str, bool]] | None = None,
    make_check_summary: str | None = None,
    make_check_passed: bool | None = None,
) -> tuple[int, str]:
    """Compute final exit code (0/1) and summary line strictly following the chosen unit."""
    if unit not in ("sentence", "chapter"):
        raise ValueError(f"unknown unit {unit!r}: expected 'sentence' or 'chapter'")
    n_tot = len(results)
    if unit == "sentence":
        n_min = sum(1 for r in results if r.sentence_minimal)
    else:
        n_min = sum(1 for r in results if r.chapter_minimal)
    n_cons = sum(1 for r in results if r.consistent)
    one_word = next((f"{r.wall_seconds:.2f}" for r in results if r.id == "a"), "n/a")
    summary = (
        f"incremental ({unit}): {n_min} of {n_tot} scenarios minimal, "
        f"{n_cons} of {n_tot} consistent, one word changed: {one_word} s"
    )
    all_eq = True
    if against_pairs:
        n_eq = sum(1 for _, _, eq, _, _ in against_pairs if eq)
        all_eq = (n_eq == len(against_pairs))
        summary += f", against equal: {n_eq} of {len(against_pairs)}"
    if make_check_summary is not None:
        summary += f", make_check: {make_check_summary}"
    ok = (
        n_tot > 0
        and n_min == n_tot
        and n_cons == n_tot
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
    p.add_argument("--seed", type=int, default=None, help="Random seed for picking chapter/sentence/word variants")
    p.add_argument("--only", help="Comma-separated scenario IDs to run (e.g. a,g,l)")
    p.add_argument("--film", type=Path, help="Override primary film folder (defaults to fixtures/five-chapter)")
    p.add_argument("--json", type=Path, dest="json_out", help="Write full structured report as JSON")
    p.add_argument("--repeat", type=int, default=3, help="Repeats of incremental render for median wall time (default: 3)")
    args = p.parse_args(argv)

    primary_fixture = (args.film or (FIXTURES / "five-chapter")).resolve()
    figure_fixture = (FIXTURES / "figure").resolve()
    wanted = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None
    scenarios = _build_scenarios(primary_fixture, figure_fixture, DEFAULT_ELEVEN_CACHE, args.seed, only=wanted)
    if not scenarios:
        print(f"check.py: no scenarios match --only {args.only!r}", file=sys.stderr)
        return 2

    runner_a = ToolRunner(args.tool)
    runner_b = ToolRunner(args.against) if args.against else None
    results: list[ScenarioResult] = []
    against_pairs: list[tuple[ScenarioResult, ScenarioResult, bool, str, bool]] = []

    with tempfile.TemporaryDirectory(prefix="ve-inc-check-") as td:
        work_root = Path(td)
        base_cache_a: dict[tuple, tuple[Path, dict | None]] = {}
        base_cache_b: dict[tuple, tuple[Path, dict | None]] = {}
        for sc in scenarios:
            res_a, inc_a = _run_scenario(sc, runner_a, base_cache_a, work_root / "tool_a", max(1, args.repeat))
            results.append(res_a)
            if runner_b is not None:
                res_b, inc_b = _run_scenario(sc, runner_b, base_cache_b, work_root / "tool_b", max(1, args.repeat))
                meta = _parse_plan_meta(sc["fixture"].resolve())
                extra_env = {"PAPERSHOP_SECRETS": "/nonexistent/no-elevenlabs-secrets.json"} if sc.get("offline_eleven") else None
                unset_env = {"ELEVENLABS_API_KEY"} if sc.get("offline_eleven") else None
                eq, diff, insp_both = _compare_outputs(
                    runner_a, inc_a, runner_b, inc_b, meta["chapters"],
                    same_toolchain=False, extra_env=extra_env, unset_env=unset_env,
                    inspect_chapter=sc.get("inspect_chapter"),
                )
                against_pairs.append((res_a, res_b, eq, diff, insp_both))
                print(
                    f"[{res_a.id}] {res_a.name}: tool={res_a.wall_seconds:.2f}s "
                    f"against={res_b.wall_seconds:.2f}s equal={eq}",
                    file=sys.stderr,
                    flush=True,
                )
            else:
                print(
                    f"[{res_a.id}] {res_a.name}: ch-min={res_a.chapter_minimal} s-min={res_a.sentence_minimal} "
                    f"consist={res_a.consistent} wall={res_a.wall_seconds:.2f}s",
                    file=sys.stderr,
                    flush=True,
                )

    if runner_b is not None:
        print(_format_against_table(against_pairs))
    else:
        print(_format_table(results))

    code, summary = exit_verdict(results, unit=args.unit, against_pairs=against_pairs if runner_b is not None else None)
    print(summary)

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
            "seed": args.seed,
            "repeat": args.repeat,
            "summary": summary,
            "exit_code": code,
            "scenarios": [_serialize(r) for r in results],
        }
        if runner_b is not None:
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
