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

GLUE_STEPS = re.compile(r"^ch\d+ (?:write|cast)$")
BUILD_STEP = re.compile(r"^(?:ch\d+ (?:stage|frames|audio|file)|film)$")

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


@dataclass(frozen=True)
class Expectation:
    """What SHOULD run for a scenario, stated both as step sets and in plain words."""
    chapter_words: str
    sentence_words: str
    chapter_steps: frozenset[str]
    sentence_checks: dict = field(default_factory=dict)
    expect_mp4_untouched: bool = False
    expect_differs_from_base: bool = True


@dataclass
class ScenarioResult:
    id: str
    name: str
    fixture: str
    variant: str
    expectation: Expectation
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


def _first_byte_diff(a: Path, b: Path) -> str | None:
    ba, bb = a.read_bytes(), b.read_bytes()
    if ba == bb:
        return None
    limit = min(len(ba), len(bb))
    for i in range(limit):
        if ba[i] != bb[i]:
            return f"byte {i}: inc=0x{ba[i]:02x} != clean=0x{bb[i]:02x} (sizes {len(ba)} vs {len(bb)})"
    return f"length mismatch: inc={len(ba)} != clean={len(bb)}"


class ToolRunner:
    """Invokes `visually-explain/bin/film` and `ffmpeg` for a given checkout."""

    def __init__(self, checkout: Path, env_override: dict[str, str] | None = None):
        self.checkout = checkout.resolve()
        self.bin_film = self.checkout / "visually-explain" / "bin" / "film"
        if not self.bin_film.is_file():
            raise FileNotFoundError(f"no film binary at {self.bin_film}")
        self.env_override = dict(env_override or {})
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

    def _env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env.update(self.env_override)
        if extra:
            env.update(extra)
        return env

    def render(self, film_dir: Path, extra_args: list[str] | None = None,
               extra_env: dict[str, str] | None = None,
               timeout: int = 600) -> tuple[float, subprocess.CompletedProcess, list[dict]]:
        times_path = film_dir / "times.jsonl"
        before_size = times_path.stat().st_size if times_path.is_file() else 0
        cmd = [str(self.bin_film), "render", str(film_dir), *(extra_args or [])]
        t0 = time.monotonic()
        proc = subprocess.run(
            cmd,
            cwd=str(self.checkout),
            env=self._env(extra_env),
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
                timeout: int = 300) -> dict | None:
        if self._inspect_ok is False:
            return None
        cmd = [str(self.bin_film), "inspect", str(film_dir)]
        if chapter is not None:
            cmd += ["--chapter", str(chapter)]
        proc = subprocess.run(
            cmd,
            cwd=str(self.checkout),
            env=self._env(extra_env),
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
                out.append((parts[2], parts[5]))  # (pts, md5)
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
    cast_members = {}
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
                cast_members[cid] = poses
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
    return {
        "title": title,
        "look": look,
        "chapters": len(heads),
        "cast_poses": cast_members,
        "screens": screens,
        "figures": figures,
        "terms": terms,
        "request_words": req_words,
    }


def _night_accent_bucket(title: str) -> int:
    """Reproduces cast.look's accent index for `L | ...` (one-ground night) without importing film/."""
    rnd = random.Random(f"vary\n{title}")
    rnd.uniform(-20, 30)
    which = rnd.random()
    return min(int(which * 4), 3)


def _find_safe_word_edits(film_dir: Path, meta: dict) -> list[tuple[int, int, str, str]]:
    """Find (chapter_n, line_idx, old_word, new_word) same-length edits safe for story.parse_chapter."""
    term_words = {w for t in meta["terms"] for w in re.findall(r"[a-z]+", t)}
    avoid = term_words | meta["request_words"]
    candidates = []
    for n in range(1, meta["chapters"] + 1):
        lines = (film_dir / f"ch{n}.txt").read_text().splitlines()
        for idx, line in enumerate(lines):
            if not line.startswith("S "):
                continue
            anchors = set()
            j = idx + 1
            while j < len(lines) and lines[j].startswith("> "):
                for m in re.finditer(r"@([^\s#]+)", lines[j]):
                    anchors.add(m.group(1).lower().strip(".,;:!?\"'"))
                j += 1
            body = line[2:]
            marked_spans = [m.span() for m in re.finditer(r"\*[^*]+\*", body)]
            for m in re.finditer(r"\b([a-z]{4,})\b", body):
                word = m.group(1)
                if any(a <= m.start() < b for a, b in marked_spans):
                    continue
                if word in anchors or word in avoid:
                    continue
                if word in SAME_LENGTH_SWAPS:
                    repl = SAME_LENGTH_SWAPS[word]
                    if repl not in avoid and repl != word:
                        candidates.append((n, idx, word, repl))
    return candidates


def _apply_word_swap(film_dir: Path, ch_n: int, line_idx: int, old_word: str, new_word: str) -> None:
    p = film_dir / f"ch{ch_n}.txt"
    lines = p.read_text().splitlines()
    body = lines[line_idx][2:]
    updated = re.sub(rf"\b{re.escape(old_word)}\b", new_word, body, count=1)
    assert updated != body, f"word {old_word!r} not found in ch{ch_n} line {line_idx + 1}"
    lines[line_idx] = "S " + updated
    p.write_text("\n".join(lines) + "\n")


def _chapter_sentence_index(film_dir: Path, ch_n: int, line_idx: int) -> int:
    lines = (film_dir / f"ch{ch_n}.txt").read_text().splitlines()
    return sum(1 for l in lines[:line_idx] if l.startswith("S "))


def _evaluate_minimality(
    records: list[dict],
    exp: Expectation,
    mp4_untouched: bool | None,
) -> tuple[list[str], list[str], list[str], list[str], list[str], list[str], bool, bool, str]:
    counts: dict[str, int] = {}
    by_step: dict[str, list[dict]] = {}
    for rec in records:
        step = rec.get("step", "")
        if not step or GLUE_STEPS.match(step):
            continue
        if rec.get("cached") is True:
            continue
        counts[step] = counts.get(step, 0) + 1
        by_step.setdefault(step, []).append(rec)

    ran_steps = sorted(counts)
    ran_build_steps = sorted(s for s in counts if BUILD_STEP.match(s))
    duplicates = sorted(s for s, c in counts.items() if c > 1)
    ran_set = set(ran_steps)
    unexpected = sorted(ran_set - exp.chapter_steps)
    missing = sorted(exp.chapter_steps - ran_set)

    unobservable = []
    if any(r.get("step", "").endswith(" speak") and "sentences" not in r and "spoken" not in r for r in records):
        unobservable.append("which sentences were spoken vs cached")
    if any(r.get("step", "").startswith("draw ") and "cached" not in r for r in records):
        unobservable.append("which drawings were compiled vs cached")
    if any(r.get("step", "").endswith(" frames") and "segments" not in r and "frames_drawn" not in r for r in records):
        unobservable.append("which frame segments were drawn")
    if records and not any("reason" in r or "why" in r for r in records):
        unobservable.append("why each step ran")

    mp4_ok = True if not exp.expect_mp4_untouched else bool(mp4_untouched)
    chapter_minimal = (not unexpected) and (not missing) and (not duplicates) and mp4_ok

    if not chapter_minimal:
        sentence_minimal = False
        sentence_reason = "failed chapter-level minimality"
    elif not exp.sentence_checks:
        sentence_minimal = True
        sentence_reason = "matches expected empty/whole-film work"
    else:
        reasons = []
        if "spoken_sentences" in exp.sentence_checks:
            want_ch, want_sents = exp.sentence_checks["spoken_sentences"]
            step_recs = by_step.get(f"ch{want_ch} speak", [])
            got = step_recs[0].get("sentences") if step_recs else None
            if got is None:
                reasons.append("times.jsonl lacks per-sentence speak record")
            elif sorted(got) != sorted(want_sents):
                reasons.append(f"spoke sentences {got} != expected {want_sents}")
        if "frame_scope" in exp.sentence_checks:
            want_ch, scope = exp.sentence_checks["frame_scope"]
            step_recs = by_step.get(f"ch{want_ch} frames", [])
            got_segs = step_recs[0].get("segments") if step_recs else None
            if got_segs is None:
                reasons.append(f"times.jsonl lacks per-segment frame record ({scope})")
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
    inspect_chapter: int | None = None,
) -> tuple[bool, str, bool]:
    """Compare rendered outputs of dir_a (incremental) vs dir_b (clean or --against).

    Short-circuits ffmpeg H.264 decoding on byte-identical mp4 files (identical bytes
    guarantee identical decoded video frames and decoded audio samples) while always
    decoding any differing mp4 to pinpoint the exact first differing frame/packet.
    """
    diffs = []
    differing_mp4s = []

    # 1. Manifest and sfx.wav
    for name in ("film.json", "sfx.wav"):
        pa, pb = dir_a / name, dir_b / name
        if pa.is_file() != pb.is_file():
            diffs.append(f"{name}: presence mismatch ({pa.is_file()} vs {pb.is_file()})")
        elif pa.is_file() and _sha256_file(pa) != _sha256_file(pb):
            d = _first_byte_diff(pa, pb)
            if d:
                diffs.append(f"{name} {d}")

    # 2. Check mp4 hashes first; only decode with ffmpeg when bytes differ
    mp4s = [*(f"ch{n}.mp4" for n in range(1, chapters + 1)), "film.mp4"]
    for name in mp4s:
        pa, pb = dir_a / name, dir_b / name
        if not pa.is_file() or not pb.is_file():
            diffs.append(f"{name}: missing ({pa.is_file()} vs {pb.is_file()})")
            continue
        if _sha256_file(pa) != _sha256_file(pb):
            differing_mp4s.append(name)

    # 3. Read-only SVG and raw sound sample inspection (when supported by both checkouts)
    # Run full inspect whenever outputs differ or comparing across revisions; otherwise spot-check one chapter.
    ch_arg = None if (differing_mp4s or not same_toolchain) else (inspect_chapter or 1)
    insp_a = runner_a.inspect(dir_a, chapter=ch_arg, extra_env=extra_env)
    insp_b = runner_b.inspect(dir_b, chapter=ch_arg, extra_env=extra_env)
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

    # 4. Decode any differing mp4 via ffmpeg framemd5 and audio md5 to report the exact first difference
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
    fixture_dir: Path,
    seed: int | None,
) -> list[dict]:
    meta = _parse_plan_meta(fixture_dir)
    rng = random.Random(seed) if seed is not None else None
    n_ch = meta["chapters"]

    # Scenario a: one word in one sentence, same length
    edits = _find_safe_word_edits(fixture_dir, meta)
    if not edits:
        raise RuntimeError(f"no safe same-length word edit found in {fixture_dir}")
    if rng is not None:
        ch_a, line_a, old_a, new_a = rng.choice(edits)
    else:
        ch3_edits = [e for e in edits if e[0] == min(3, n_ch)]
        ch_a, line_a, old_a, new_a = (ch3_edits or edits)[0]
    sent_a = _chapter_sentence_index(fixture_dir, ch_a, line_a)

    exp_a = Expectation(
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
    )

    # Scenario g: the plan's title alone (keeping identical effective cast.look palette -> early cutoff)
    old_title = meta["title"]
    look_line = meta["look"]
    has_bar = "|" in look_line
    head_before_bar = look_line.partition("|")[0].strip() if has_bar else ""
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

    def apply_g(d: Path) -> None:
        p = d / "plan.txt"
        lines = p.read_text().splitlines()
        assert lines[0].startswith("T "), "expected T line first in plan.txt"
        lines[0] = f"T {new_title}"
        p.write_text("\n".join(lines) + "\n")

    exp_g = Expectation(
        chapter_words="nothing visual rebuilds, nothing spoken, no mp4 rewritten (early cutoff after look)",
        sentence_words="nothing visual rebuilds, nothing spoken, no mp4 rewritten (early cutoff after look)",
        chapter_steps=frozenset(),
        sentence_checks={},
        expect_mp4_untouched=True,
        expect_differs_from_base=False,
    )

    # Scenario l: render twice with no change
    exp_l = Expectation(
        chapter_words="nothing rebuilt; chN.mp4 and film.mp4 bytes and mtimes untouched",
        sentence_words="nothing rebuilt; chN.mp4 and film.mp4 bytes and mtimes untouched",
        chapter_steps=frozenset(),
        sentence_checks={},
        expect_mp4_untouched=True,
        expect_differs_from_base=False,
    )

    return [
        {
            "id": "a",
            "name": "one word changed, same length",
            "fixture": fixture_dir,
            "inspect_chapter": ch_a,
            "variant": f"ch{ch_a} s{sent_a}: {old_a!r} -> {new_a!r}",
            "apply": lambda d, c=ch_a, li=line_a, o=old_a, nw=new_a: _apply_word_swap(d, c, li, o, nw),
            "expectation": exp_a,
        },
        {
            "id": "g",
            "name": "plan title alone",
            "fixture": fixture_dir,
            "variant": f"T -> {new_title!r}",
            "apply": apply_g,
            "expectation": exp_g,
        },
        {
            "id": "l",
            "name": "no-op second render",
            "fixture": fixture_dir,
            "variant": "unchanged",
            "apply": lambda d: None,
            "expectation": exp_l,
        },
    ]


def _run_scenario(
    sc: dict,
    runner: ToolRunner,
    base_cache: dict[Path, Path],
    work_root: Path,
    repeat: int,
) -> tuple[ScenarioResult, Path]:
    fixture = sc["fixture"].resolve()
    meta = _parse_plan_meta(fixture)
    chapters = meta["chapters"]

    if fixture not in base_cache:
        base_dir = work_root / f"base_{fixture.name}"
        shutil.copytree(fixture, base_dir)
        runner.render(base_dir)
        base_cache[fixture] = base_dir
    base_dir = base_cache[fixture]

    # Run incremental build `repeat` times from fresh copies of the clean base build
    wall_times = []
    last_records = []
    last_stderr = ""
    last_inc_dir = None
    mp4_untouched = None

    for rep in range(repeat):
        inc_dir = work_root / f"sc_{sc['id']}_inc_{rep}"
        shutil.copytree(base_dir, inc_dir)
        before_snap = _mp4_snapshot(inc_dir, chapters)
        sc["apply"](inc_dir)
        dt, proc, records = runner.render(inc_dir)
        after_snap = _mp4_snapshot(inc_dir, chapters)
        wall_times.append(dt)
        last_records = records
        last_stderr = proc.stderr
        last_inc_dir = inc_dir
        if rep == 0:
            mp4_untouched = (before_snap == after_snap)

    # Clean build of changed text in a separate fresh folder (no cache)
    if sc["id"] == "l":
        clean_dir = base_dir
    else:
        clean_dir = work_root / f"sc_{sc['id']}_clean"
        shutil.copytree(fixture, clean_dir)
        sc["apply"](clean_dir)
        runner.render(clean_dir)

    exp: Expectation = sc["expectation"]
    consistent, first_diff, inspect_ok = _compare_outputs(
        runner, last_inc_dir, runner, clean_dir, chapters, same_toolchain=True,
        inspect_chapter=sc.get("inspect_chapter"),
    )

    # Check whether output differs from base build when expected (fast byte hash check)
    differs_from_base = not _outputs_byte_equal(last_inc_dir, base_dir, chapters)
    notes = []
    if exp.expect_differs_from_base and not differs_from_base:
        notes.append("output did not differ from base build")
    if exp.expect_mp4_untouched and not mp4_untouched:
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
    ) = _evaluate_minimality(last_records, exp, mp4_untouched)

    res = ScenarioResult(
        id=sc["id"],
        name=sc["name"],
        fixture=fixture.name,
        variant=sc["variant"],
        expectation=exp,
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
        if r.unexpected_steps:
            detail_parts.append(f"extra={','.join(r.unexpected_steps[:5])}" +
                                ("…" if len(r.unexpected_steps) > 5 else ""))
        if r.missing_steps:
            detail_parts.append(f"missing={','.join(r.missing_steps[:5])}")
        if r.duplicate_steps:
            detail_parts.append(f"dup={','.join(r.duplicate_steps)}")
        if not r.consistent:
            detail_parts.append(f"diff={r.first_diff}")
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
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Check incremental computation in visually-explain.")
    p.add_argument("--tool", type=Path, default=DEFAULT_TOOL, help="Checkout containing visually-explain/bin/film")
    p.add_argument("--against", type=Path, help="Second checkout to compare outputs and timings against")
    p.add_argument("--seed", type=int, default=None, help="Random seed for picking chapter/sentence/word variants")
    p.add_argument("--only", help="Comma-separated scenario IDs to run (e.g. a,g,l)")
    p.add_argument("--film", type=Path, help="Override primary film folder (defaults to fixtures/five-chapter)")
    p.add_argument("--json", type=Path, dest="json_out", help="Write full structured report as JSON")
    p.add_argument("--repeat", type=int, default=3, help="Repeats of incremental render for median wall time (default: 3)")
    args = p.parse_args(argv)

    primary_fixture = (args.film or (FIXTURES / "five-chapter")).resolve()
    scenarios = _build_scenarios(primary_fixture, args.seed)
    if args.only:
        wanted = {s.strip() for s in args.only.split(",") if s.strip()}
        scenarios = [s for s in scenarios if s["id"] in wanted]
        if not scenarios:
            print(f"check.py: no scenarios match --only {args.only!r}", file=sys.stderr)
            return 2

    runner = ToolRunner(args.tool)
    results: list[ScenarioResult] = []
    with tempfile.TemporaryDirectory(prefix="ve-inc-check-") as td:
        work_root = Path(td)
        base_cache: dict[Path, Path] = {}
        for sc in scenarios:
            res, _ = _run_scenario(sc, runner, base_cache, work_root, max(1, args.repeat))
            results.append(res)
            print(
                f"[{res.id}] {res.name}: ch-min={res.chapter_minimal} consist={res.consistent} "
                f"wall={res.wall_seconds:.2f}s",
                file=sys.stderr,
                flush=True,
            )

    print(_format_table(results))
    n_min = sum(1 for r in results if r.chapter_minimal)
    n_cons = sum(1 for r in results if r.consistent)
    n_tot = len(results)
    one_word = next((f"{r.wall_seconds:.2f}" for r in results if r.id == "a"), "n/a")
    summary = f"incremental: {n_min} of {n_tot} scenarios minimal, {n_cons} of {n_tot} consistent, one word changed: {one_word} s"
    print(summary)

    if args.json_out:
        payload = {
            "tool": str(args.tool.resolve()),
            "seed": args.seed,
            "repeat": args.repeat,
            "summary": summary,
            "scenarios": [dataclasses.asdict(r) for r in results],
        }
        # Convert frozenset to sorted list for JSON
        for s in payload["scenarios"]:
            s["expectation"]["chapter_steps"] = sorted(s["expectation"]["chapter_steps"])
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(payload, indent=2) + "\n")

    return 0 if (n_min == n_tot and n_cons == n_tot) else 1


if __name__ == "__main__":
    sys.exit(main())
