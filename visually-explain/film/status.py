"""Lightweight `film status [ROOT...]` scanner, state classifier, table/JSON/HTML reporter.

Inspects real on-disk artifacts (`premise.md`, `sketches.md`, `pick.md`, `final/rounds.md`,
`final/final.txt`, `final/teach-back.md`, `final/his-notes.json`, `review/`, `film.mp4`,
`attempts.jsonl`) and derives each film's state without writing or trusting any separate
status database.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import stat
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, assert_never

from . import basis

FilmState = Literal[
    "sketching",
    "waiting_for_pick",
    "directing",
    "ready",
    "needs_notes",
    "failed",
]
TeachbackStatus = Literal["pass", "gap", "none"]

ALL_STATES: tuple[FilmState, ...] = (
    "failed",
    "waiting_for_pick",
    "needs_notes",
    "directing",
    "sketching",
    "ready",
)

_STATE_PRIORITY: dict[FilmState, int] = {state: idx for idx, state in enumerate(ALL_STATES)}

_SKIP_DIR_NAMES: frozenset[str] = frozenset({
    ".git",
    ".cache",
    ".failed",
    ".keep",
    ".basis_snapshot",
    ".venv",
    "__pycache__",
    "node_modules",
    "kokoro_cache",
    "elevenlabs_cache",
    "judging",
    "premise-work",
    "spines-work",
    "reference",
    "previous",
    "shots",
    "teach-back",
})

_MAX_SCAN_DEPTH = 4
_ROUND_DIR_RE = re.compile(r"^round([1-9][0-9]{0,5})$")
_ROUND_ROW_RE = re.compile(
    r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|$"
)
_CHAPTER_MP4_RE = re.compile(r"^ch([1-9][0-9]*)\.mp4$")
_REVIEW_CUT_RE = re.compile(r"^cut-([1-9][0-9]*)\.mp4$")
_SKETCH_SLOTS: tuple[str, str, str] = ("a", "b", "c")


@dataclass(frozen=True)
class RoundRow:
    """One parsed row from `final/rounds.md`."""
    round_num: int
    whose: str
    note_count: int
    outcome: str
    timestamp: str


@dataclass(frozen=True)
class TeachbackInfo:
    """Parsed grounded or legacy `final/teach-back.md` summary."""
    status: TeachbackStatus
    explicit_status: bool
    gaps: tuple[str, ...]
    film_ref: str | None


@dataclass(frozen=True)
class NotesInfo:
    """Parsed `final/his-notes.json` and pending-note summary."""
    open_count: int
    total_count: int
    has_file: bool
    has_pending_note: bool
    has_prose_notes: bool
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class AttemptsInfo:
    """Parsed `attempts.jsonl` and refusal summary."""
    total: int
    accepted: int
    refused: int
    has_faults: bool
    refused_chapters: int
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class FilmStatus:
    """Typed on-disk status snapshot of one film folder."""
    name: str
    title: str
    path: Path
    state: FilmState
    state_reason: str
    cut_count: int
    round_count: int
    teachback_status: TeachbackStatus
    teachback_gaps: tuple[str, ...]
    open_notes: int
    total_notes: int
    attempt_count: int
    refused_attempts: int
    last_updated: str
    last_updated_ts: float
    mp4_path: Path | None
    clips: tuple[Path, ...]
    review_page: Path | None
    basis_path: str | None
    basis_digest: str | None
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "title": self.title,
            "path": str(self.path),
            "state": self.state,
            "state_reason": self.state_reason,
            "cut_count": self.cut_count,
            "round_count": self.round_count,
            "teachback_status": self.teachback_status,
            "teachback_gaps": list(self.teachback_gaps),
            "open_notes": self.open_notes,
            "total_notes": self.total_notes,
            "attempt_count": self.attempt_count,
            "refused_attempts": self.refused_attempts,
            "last_updated": self.last_updated,
            "mp4_path": str(self.mp4_path) if self.mp4_path is not None else None,
            "clips": [str(p) for p in self.clips],
            "review_page": str(self.review_page) if self.review_page is not None else None,
            "basis_path": self.basis_path,
            "basis_digest": self.basis_digest,
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class StatusReport:
    """Aggregated report across one or more scanned roots."""
    roots: tuple[Path, ...]
    generated_at: str
    films: tuple[FilmStatus, ...]

    def counts(self) -> dict[FilmState, int]:
        out: dict[FilmState, int] = {state: 0 for state in ALL_STATES}
        for film in self.films:
            out[film.state] += 1
        return out

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": 1,
            "generated_at": self.generated_at,
            "roots": [str(r) for r in self.roots],
            "total": len(self.films),
            "counts": dict(self.counts()),
            "films": [f.to_dict() for f in self.films],
        }


def state_label(state: FilmState) -> str:
    """Human-readable short label for every closed `FilmState` variant."""
    match state:
        case "sketching":
            return "Sketching"
        case "waiting_for_pick":
            return "Waiting for pick"
        case "directing":
            return "Directing"
        case "ready":
            return "Ready"
        case "needs_notes":
            return "Needs notes"
        case "failed":
            return "Failed"
        case _ as never:
            assert_never(never)


def _is_reg(path: Path) -> bool:
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        return False


def _is_dir(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except OSError:
        return False


def _nonempty_file(path: Path) -> bool:
    try:
        st = path.lstat()
        return stat.S_ISREG(st.st_mode) and st.st_size > 0
    except OSError:
        return False


def _safe_read_text(path: Path, warnings: list[str]) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        warnings.append(f"unreadable {path.name}: {exc}")
        return None


def is_film_folder(directory: Path) -> bool:
    """Return True iff `directory` is a top-level director-loop or `film make` project folder."""
    if not _is_dir(directory):
        return False
    if _is_reg(directory / "premise.md") or _is_reg(directory / "sketches.md"):
        return True
    final_dir = directory / "final"
    if _is_dir(final_dir) and any(
        _is_reg(final_dir / name)
        for name in ("rounds.md", "final.txt", "teach-back.md", "his-notes.json", "pending-note.md")
    ):
        return True
    if _is_reg(directory / "plan.txt"):
        return True
    if _is_reg(directory / "request.txt") and (
        _is_reg(directory / "film.mp4")
        or _is_reg(directory / "attempts.jsonl")
        or _is_reg(directory / "faults.txt")
        or _is_reg(directory / "ch1.txt")
    ):
        return True
    if _is_reg(directory / "film.mp4") and directory.name != "teach-back":
        return True
    return False


def discover_films(roots: Sequence[Path], *, max_depth: int = _MAX_SCAN_DEPTH) -> tuple[Path, ...]:
    """Find film folders under `roots`, pruning descent inside any discovered film folder."""
    found: list[Path] = []
    seen: set[Path] = set()

    def walk(cur: Path, depth: int) -> None:
        if depth > max_depth or not _is_dir(cur):
            return
        resolved = cur.resolve()
        if resolved in seen:
            return
        if is_film_folder(cur):
            seen.add(resolved)
            found.append(cur)
            return
        if depth == max_depth:
            return
        try:
            children = sorted(cur.iterdir(), key=lambda p: p.name)
        except OSError:
            return
        for child in children:
            if child.name.startswith(".") or child.name in _SKIP_DIR_NAMES:
                continue
            if _is_dir(child):
                walk(child, depth + 1)

    for root in roots:
        if is_film_folder(root):
            res = root.resolve()
            if res not in seen:
                seen.add(res)
                found.append(root)
        else:
            walk(root, 0)
    return tuple(found)


def _parse_premise_subject(film_dir: Path, warnings: list[str]) -> str | None:
    premise = film_dir / "premise.md"
    if not _is_reg(premise):
        return None
    text = _safe_read_text(premise, warnings)
    if text is None:
        return None
    for line in text.splitlines():
        if line.startswith("Subject:"):
            val = line[len("Subject:"):].strip()
            if val:
                return val
    return None


def _parse_title(film_dir: Path, warnings: list[str]) -> str:
    subject = _parse_premise_subject(film_dir, warnings)
    if subject is not None:
        return subject
    plan = film_dir / "plan.txt"
    if _is_reg(plan):
        text = _safe_read_text(plan, warnings)
        if text is not None:
            for line in text.splitlines():
                if line.startswith("T "):
                    val = line[2:].strip()
                    if val:
                        return val
    req = film_dir / "request.txt"
    if _is_reg(req):
        text = _safe_read_text(req, warnings)
        if text is not None:
            first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
            if first:
                return first
    return film_dir.name


def _parse_pick(film_dir: Path, warnings: list[str]) -> str | None:
    pick_path = film_dir / "pick.md"
    if not _is_reg(pick_path):
        return None
    text = _safe_read_text(pick_path, warnings)
    if text is None:
        return None
    last: str | None = None
    for line in text.splitlines():
        m = re.match(r"^Pick:\s*([abc])\s*$", line.strip(), re.IGNORECASE)
        if m is not None:
            last = str(m.group(1)).lower()
    return last


def _parse_rounds_md(final_dir: Path, warnings: list[str]) -> tuple[RoundRow, ...]:
    path = final_dir / "rounds.md"
    if not _is_reg(path):
        return ()
    text = _safe_read_text(path, warnings)
    if text is None:
        return ()
    rows: list[RoundRow] = []
    for line in text.splitlines():
        m = _ROUND_ROW_RE.match(line.strip())
        if m is None:
            continue
        rows.append(
            RoundRow(
                round_num=int(m.group(1)),
                whose=m.group(2).strip(),
                note_count=int(m.group(3)),
                outcome=m.group(4).strip(),
                timestamp=m.group(5).strip(),
            )
        )
    return tuple(rows)


def _round_dirs(final_dir: Path) -> tuple[tuple[int, Path], ...]:
    if not _is_dir(final_dir):
        return ()
    items: list[tuple[int, Path]] = []
    try:
        entries = list(final_dir.iterdir())
    except OSError:
        return ()
    for item in entries:
        m = _ROUND_DIR_RE.fullmatch(item.name)
        if m is not None and _is_dir(item):
            items.append((int(m.group(1)), item))
    return tuple(sorted(items, key=lambda pair: pair[0]))


def _parse_final_txt(final_dir: Path, warnings: list[str]) -> tuple[bool, Path | None, bool]:
    """Return `(exists, resolved_mp4_path_or_none, target_is_valid)`."""
    path = final_dir / "final.txt"
    if not _is_reg(path):
        return False, None, False
    text = _safe_read_text(path, warnings)
    if text is None:
        return True, None, False
    raw = text.strip()
    if not raw or "\x00" in raw:
        warnings.append("final/final.txt is empty or invalid")
        return True, None, False
    video = Path(raw)
    if not video.is_absolute():
        video = (final_dir / video).resolve()
    valid = video.name == "film.mp4" and _nonempty_file(video)
    if not valid:
        warnings.append(f"final/final.txt target missing or empty: {video}")
    return True, video, valid


def parse_teachback_file(path: Path, warnings: list[str]) -> TeachbackInfo:
    """Parse `final/teach-back.md` for grounded `Status: pass | gap` and `GAP:` lines."""
    if not _is_reg(path):
        return TeachbackInfo(status="none", explicit_status=False, gaps=(), film_ref=None)
    text = _safe_read_text(path, warnings)
    if text is None or not text.strip():
        warnings.append("final/teach-back.md is empty or unreadable")
        return TeachbackInfo(status="none", explicit_status=False, gaps=(), film_ref=None)

    explicit: TeachbackStatus | None = None
    film_ref: str | None = None
    gaps: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if film_ref is None:
            fm = re.match(r"^Film:\s*(.+)$", line, re.IGNORECASE)
            if fm is not None:
                film_ref = str(fm.group(1)).strip()
                continue
        if explicit is None:
            sm = re.match(r"^Status:\s*(pass|gap)\b", line, re.IGNORECASE)
            if sm is not None:
                val = str(sm.group(1)).lower()
                explicit = "pass" if val == "pass" else "gap"
                continue
        gm = re.match(r"^GAP:\s*(.+)$", line, re.IGNORECASE)
        if gm is not None:
            body = str(gm.group(1)).strip()
            if body and body.lower() not in ("none", "n/a"):
                gaps.append(body)

    if explicit is not None:
        status: TeachbackStatus = explicit
        if gaps and status == "pass":
            status = "gap"
        return TeachbackInfo(status=status, explicit_status=True, gaps=tuple(gaps), film_ref=film_ref)

    inferred: TeachbackStatus = "gap" if gaps else "pass"
    return TeachbackInfo(status=inferred, explicit_status=False, gaps=tuple(gaps), film_ref=film_ref)


def _parse_notes(film_dir: Path) -> NotesInfo:
    warnings: list[str] = []
    notes_json = film_dir / "final" / "his-notes.json"
    pending_note = film_dir / "final" / "pending-note.md"
    prose_notes = film_dir / "his-notes.md"
    has_pending = _nonempty_file(pending_note)
    has_prose = _nonempty_file(prose_notes)

    if not _is_reg(notes_json):
        return NotesInfo(
            open_count=0,
            total_count=0,
            has_file=False,
            has_pending_note=has_pending,
            has_prose_notes=has_prose,
            warnings=tuple(warnings),
        )
    text = _safe_read_text(notes_json, warnings)
    if text is None:
        return NotesInfo(
            open_count=0,
            total_count=0,
            has_file=True,
            has_pending_note=has_pending,
            has_prose_notes=has_prose,
            warnings=tuple(warnings),
        )
    try:
        data: object = json.loads(text)
    except ValueError as exc:
        warnings.append(f"invalid final/his-notes.json: {exc}")
        return NotesInfo(
            open_count=0,
            total_count=0,
            has_file=True,
            has_pending_note=has_pending,
            has_prose_notes=has_prose,
            warnings=tuple(warnings),
        )
    if not isinstance(data, dict) or not isinstance(data.get("notes"), list):
        warnings.append("final/his-notes.json missing notes list")
        return NotesInfo(
            open_count=0,
            total_count=0,
            has_file=True,
            has_pending_note=has_pending,
            has_prose_notes=has_prose,
            warnings=tuple(warnings),
        )
    raw_notes = data["notes"]
    assert isinstance(raw_notes, list)
    open_count = 0
    total_count = 0
    for item in raw_notes:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "round" or item.get("intent") in ("ab", "director_audit"):
            continue
        total_count += 1
        st = item.get("status", "open")
        if st in ("open", "taken"):
            open_count += 1
    return NotesInfo(
        open_count=open_count,
        total_count=total_count,
        has_file=True,
        has_pending_note=has_pending,
        has_prose_notes=has_prose,
        warnings=tuple(warnings),
    )


def _parse_attempts(film_dir: Path) -> AttemptsInfo:
    warnings: list[str] = []
    total = 0
    accepted = 0
    refused = 0
    attempts_path = film_dir / "attempts.jsonl"
    if _is_reg(attempts_path):
        text = _safe_read_text(attempts_path, warnings)
        if text is not None:
            for lineno, raw in enumerate(text.splitlines(), 1):
                line = raw.strip()
                if not line:
                    continue
                try:
                    rec: object = json.loads(line)
                except ValueError:
                    warnings.append(f"attempts.jsonl line {lineno}: invalid JSON")
                    continue
                if not isinstance(rec, dict):
                    warnings.append(f"attempts.jsonl line {lineno}: expected JSON object")
                    continue
                total += 1
                if rec.get("accepted") is True:
                    accepted += 1
                elif rec.get("accepted") is False:
                    refused += 1

    has_faults = _nonempty_file(film_dir / "faults.txt")
    refused_chapters = 0
    refused_path = film_dir / "refused.json"
    if _is_reg(refused_path):
        text = _safe_read_text(refused_path, warnings)
        if text is not None:
            try:
                parsed: object = json.loads(text)
                if isinstance(parsed, dict):
                    ch_map = parsed.get("chapters", parsed)
                    if isinstance(ch_map, dict):
                        refused_chapters = len(ch_map)
            except ValueError as exc:
                warnings.append(f"invalid refused.json: {exc}")

    return AttemptsInfo(
        total=total,
        accepted=accepted,
        refused=refused,
        has_faults=has_faults,
        refused_chapters=refused_chapters,
        warnings=tuple(warnings),
    )


def _read_basis_info(film_dir: Path, warnings: list[str]) -> tuple[str | None, str | None]:
    basis_path: str | None = None
    basis_digest: str | None = None
    try:
        basis_path = basis.read_basis_marker(film_dir)
    except basis.BasisError as exc:
        warnings.append(str(exc))
    try:
        manifest = basis.read_snapshot_manifest(film_dir)
        if manifest is not None:
            dig = manifest.get("digest")
            if isinstance(dig, str):
                basis_digest = dig
            if basis_path is None:
                src = manifest.get("source_path")
                if isinstance(src, str) and src:
                    basis_path = src
    except basis.BasisError as exc:
        warnings.append(str(exc))
    return basis_path, basis_digest


def _collect_clips_and_cuts(
    film_dir: Path,
    round_dirs: Sequence[tuple[int, Path]],
) -> tuple[tuple[Path, ...], int]:
    """Return `(clips, cut_count)` across sketches, director rounds, review cuts, and chapters."""
    clips: list[Path] = []
    cut_paths: list[Path] = []

    for slot in _SKETCH_SLOTS:
        mp4 = film_dir / f"sketch-{slot}" / "film" / "film.mp4"
        if _nonempty_file(mp4):
            clips.append(mp4)
            cut_paths.append(mp4)

    for _, rdir in round_dirs:
        mp4 = rdir / "film" / "film.mp4"
        if _nonempty_file(mp4):
            clips.append(mp4)
            cut_paths.append(mp4)

    review_dir = film_dir / "review"
    review_cuts: list[tuple[int, Path]] = []
    if _is_dir(review_dir):
        try:
            for item in review_dir.iterdir():
                m = _REVIEW_CUT_RE.fullmatch(item.name)
                if m is not None and _nonempty_file(item):
                    review_cuts.append((int(m.group(1)), item))
        except OSError:
            pass
    review_cuts.sort(key=lambda pair: pair[0])

    chapter_clips: list[tuple[int, Path]] = []
    try:
        for item in film_dir.iterdir():
            m = _CHAPTER_MP4_RE.fullmatch(item.name)
            if m is not None and _nonempty_file(item):
                chapter_clips.append((int(m.group(1)), item))
    except OSError:
        pass
    chapter_clips.sort(key=lambda pair: pair[0])
    for _, ch_mp4 in chapter_clips:
        clips.append(ch_mp4)

    if cut_paths:
        cut_count = len(cut_paths)
    elif review_cuts:
        cut_count = len(review_cuts)
        for _, rcut in review_cuts:
            clips.append(rcut)
    elif _nonempty_file(film_dir / "film.mp4"):
        cut_count = 1
    else:
        cut_count = 0

    return tuple(clips), cut_count


def _latest_mtime(film_dir: Path, extra_paths: Sequence[Path]) -> float:
    candidates: list[Path] = [
        film_dir,
        film_dir / "premise.md",
        film_dir / "spines.md",
        film_dir / "sketches.md",
        film_dir / "pick.md",
        film_dir / "his-notes.md",
        film_dir / "plan.txt",
        film_dir / "request.txt",
        film_dir / "film.mp4",
        film_dir / "attempts.jsonl",
        film_dir / "faults.txt",
        film_dir / "refused.json",
        film_dir / "basis.txt",
        film_dir / "final" / "rounds.md",
        film_dir / "final" / "final.txt",
        film_dir / "final" / "teach-back.md",
        film_dir / "final" / "his-notes.json",
        film_dir / "final" / "pending-note.md",
        film_dir / "review" / "index.html",
        *extra_paths,
    ]
    latest = 0.0
    for p in candidates:
        try:
            st = p.lstat()
            if st.st_mtime > latest:
                latest = st.st_mtime
        except OSError:
            continue
    return latest


def _outcome_is_failure(outcome: str) -> bool:
    low = outcome.lower()
    return any(tok in low for tok in ("failed", "error", "refused", "aborted"))


def _classify_film(
    *,
    is_director_project: bool,
    has_sketches_md: bool,
    sketch_mp4s: Sequence[Path],
    pick: str | None,
    has_final_dir: bool,
    round_rows: Sequence[RoundRow],
    round_dirs: Sequence[tuple[int, Path]],
    final_txt_exists: bool,
    final_mp4_valid: bool,
    standalone_mp4: Path | None,
    teachback: TeachbackInfo,
    notes: NotesInfo,
    attempts: AttemptsInfo,
    review_page: Path | None,
    has_failed_dir: bool,
) -> tuple[FilmState, str]:
    """Total pure classifier mapping parsed on-disk signals into `(FilmState, reason)`."""
    # 1. Explicit broken publication or refused build -> failed.
    if final_txt_exists and not final_mp4_valid:
        return "failed", "final.txt points to missing or empty film.mp4"
    if attempts.refused_chapters > 0:
        noun = "chapter" if attempts.refused_chapters == 1 else "chapters"
        return "failed", f"{attempts.refused_chapters} refused {noun}"
    if attempts.has_faults and not final_mp4_valid and standalone_mp4 is None:
        return "failed", "faults.txt present without a clean cut"

    # 2. Director-loop project (`premise.md` / `sketches.md` / `final/`).
    if is_director_project:
        if final_txt_exists and final_mp4_valid:
            if teachback.status == "gap":
                n_gaps = len(teachback.gaps)
                gap_s = f" ({n_gaps})" if n_gaps else ""
                return "needs_notes", f"teach-back gap{gap_s}"
            if notes.has_pending_note:
                return "needs_notes", "pending note awaiting rerun"
            if notes.open_count > 0:
                noun = "note" if notes.open_count == 1 else "notes"
                return "needs_notes", f"{notes.open_count} open {noun}"
            if teachback.status == "none":
                return "directing", "published cut awaiting teach-back"
            if review_page is not None and not notes.has_file and not notes.has_prose_notes:
                return "needs_notes", "review page ready for notes"
            rounds_n = max(
                (r.round_num for r in round_rows),
                default=max((n for n, _ in round_dirs), default=0),
            )
            return "ready", f"teach-back pass ({rounds_n} rounds)" if rounds_n else "teach-back pass"

        if has_final_dir or pick is not None:
            latest_round_num = max((n for n, _ in round_dirs), default=0)
            latest_rendered = max(
                (n for n, rdir in round_dirs if _nonempty_file(rdir / "film" / "film.mp4")),
                default=0,
            )
            if round_rows:
                last_row = round_rows[-1]
                if _outcome_is_failure(last_row.outcome) and latest_rendered < last_row.round_num:
                    return "failed", f"round {last_row.round_num}: {last_row.outcome}"
            n_rounds = max(latest_round_num, max((r.round_num for r in round_rows), default=0))
            if n_rounds > 0:
                noun = "round" if n_rounds == 1 else "rounds"
                return "directing", f"{n_rounds} {noun} in progress"
            return "directing", f"picked sketch {pick}; starting rounds" if pick is not None else "directing"

        if has_sketches_md:
            if not sketch_mp4s:
                return "failed", "sketches.md recorded no rendered sketches"
            n_sk = len(sketch_mp4s)
            noun = "sketch" if n_sk == 1 else "sketches"
            return "waiting_for_pick", f"{n_sk} {noun} ready for pick"

        if has_failed_dir and not sketch_mp4s:
            return "failed", "failed attempt before sketches completed"

        n_sk = len(sketch_mp4s)
        if n_sk > 0:
            return "sketching", f"{n_sk} of 3 sketches rendered"
        return "sketching", "premise drafted; sketching in progress"

    # 3. Standalone `film make` project (`plan.txt` / `film.mp4` / `attempts.jsonl`).
    if standalone_mp4 is not None:
        if attempts.has_faults:
            return "failed", "rendered with standing faults"
        if notes.has_pending_note:
            return "needs_notes", "pending note awaiting rerun"
        if notes.open_count > 0:
            noun = "note" if notes.open_count == 1 else "notes"
            return "needs_notes", f"{notes.open_count} open {noun}"
        if review_page is not None and not notes.has_file and not notes.has_prose_notes:
            return "needs_notes", "review page ready for notes"
        return "ready", "rendered film.mp4"

    if attempts.total > 0 and attempts.accepted == 0 and attempts.refused > 0:
        return "failed", f"all {attempts.refused} attempts refused"
    if has_failed_dir:
        return "failed", "build failed before film.mp4"
    return "sketching", "plan drafted; awaiting render"


def inspect_film_dir(film_dir: Path, *, display_name: str | None = None) -> FilmStatus:
    """Inspect a single film folder on disk and return its typed `FilmStatus`."""
    warnings: list[str] = []
    final_dir = film_dir / "final"
    has_final_dir = _is_dir(final_dir)
    has_sketches_md = _is_reg(film_dir / "sketches.md")
    is_director_project = (
        _is_reg(film_dir / "premise.md")
        or has_sketches_md
        or has_final_dir
        or _is_reg(film_dir / "pick.md")
    )

    title = _parse_title(film_dir, warnings)
    pick = _parse_pick(film_dir, warnings)
    round_rows = _parse_rounds_md(final_dir, warnings) if has_final_dir else ()
    round_dirs = _round_dirs(final_dir) if has_final_dir else ()
    final_txt_exists, final_mp4, final_mp4_valid = (
        _parse_final_txt(final_dir, warnings) if has_final_dir else (False, None, False)
    )
    teachback = (
        parse_teachback_file(final_dir / "teach-back.md", warnings)
        if has_final_dir
        else TeachbackInfo(status="none", explicit_status=False, gaps=(), film_ref=None)
    )
    notes = _parse_notes(film_dir)
    warnings.extend(notes.warnings)
    attempts = _parse_attempts(film_dir)
    warnings.extend(attempts.warnings)
    basis_path, basis_digest = _read_basis_info(film_dir, warnings)

    review_index = film_dir / "review" / "index.html"
    review_page = review_index if _is_reg(review_index) else None

    sketch_mp4s = tuple(
        mp4
        for slot in _SKETCH_SLOTS
        if _nonempty_file(mp4 := film_dir / f"sketch-{slot}" / "film" / "film.mp4")
    )
    clips, cut_count = _collect_clips_and_cuts(film_dir, round_dirs)
    standalone_mp4 = film_dir / "film.mp4" if _nonempty_file(film_dir / "film.mp4") else None

    # Resolve primary watchable MP4 path.
    mp4_path: Path | None
    if final_mp4_valid and final_mp4 is not None:
        mp4_path = final_mp4
    elif standalone_mp4 is not None:
        mp4_path = standalone_mp4
    else:
        newest_round_mp4: Path | None = None
        for _, rdir in reversed(round_dirs):
            cand = rdir / "film" / "film.mp4"
            if _nonempty_file(cand):
                newest_round_mp4 = cand
                break
        if newest_round_mp4 is not None:
            mp4_path = newest_round_mp4
        elif pick is not None and _nonempty_file(picked_mp4 := film_dir / f"sketch-{pick}" / "film" / "film.mp4"):
            mp4_path = picked_mp4
        elif sketch_mp4s:
            mp4_path = sketch_mp4s[0]
        else:
            mp4_path = None

    round_count = max(
        (r.round_num for r in round_rows),
        default=max((n for n, _ in round_dirs), default=0),
    )
    round_count = max(round_count, max((n for n, _ in round_dirs), default=0))

    state, reason = _classify_film(
        is_director_project=is_director_project,
        has_sketches_md=has_sketches_md,
        sketch_mp4s=sketch_mp4s,
        pick=pick,
        has_final_dir=has_final_dir,
        round_rows=round_rows,
        round_dirs=round_dirs,
        final_txt_exists=final_txt_exists,
        final_mp4_valid=final_mp4_valid,
        standalone_mp4=standalone_mp4,
        teachback=teachback,
        notes=notes,
        attempts=attempts,
        review_page=review_page,
        has_failed_dir=_is_dir(film_dir / ".failed"),
    )

    extra_mtime = [*clips, *(p for p in (mp4_path, review_page) if p is not None)]
    latest_ts = _latest_mtime(film_dir, extra_mtime)
    last_updated = (
        datetime.fromtimestamp(latest_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if latest_ts > 0.0
        else ""
    )

    return FilmStatus(
        name=display_name or film_dir.name,
        title=title,
        path=film_dir.resolve(),
        state=state,
        state_reason=reason,
        cut_count=cut_count,
        round_count=round_count,
        teachback_status=teachback.status,
        teachback_gaps=teachback.gaps,
        open_notes=notes.open_count,
        total_notes=notes.total_count,
        attempt_count=attempts.total,
        refused_attempts=attempts.refused,
        last_updated=last_updated,
        last_updated_ts=latest_ts,
        mp4_path=mp4_path.resolve() if mp4_path is not None else None,
        clips=tuple(c.resolve() for c in clips),
        review_page=review_page.resolve() if review_page is not None else None,
        basis_path=basis_path,
        basis_digest=basis_digest,
        warnings=tuple(warnings),
    )


def _display_name_for(film_dir: Path, roots: Sequence[Path]) -> str:
    res = film_dir.resolve()
    multi = len(roots) > 1
    for root in roots:
        root_res = root.resolve()
        if res == root_res:
            return root_res.name
        try:
            rel = res.relative_to(root_res).as_posix()
            return f"{root_res.name}/{rel}" if multi else rel
        except ValueError:
            continue
    return film_dir.name


def scan_status(
    roots: Sequence[Path],
    *,
    now: datetime | None = None,
    state_filter: FilmState | None = None,
) -> StatusReport:
    """Discover and inspect every film under `roots`, ordered by attention priority then recency."""
    ts = now if now is not None else datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    generated_at = ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    discovered = discover_films(roots)
    films = [
        inspect_film_dir(d, display_name=_display_name_for(d, roots))
        for d in discovered
    ]
    if state_filter is not None:
        films = [f for f in films if f.state == state_filter]
    films.sort(key=lambda f: (_STATE_PRIORITY[f.state], -f.last_updated_ts, f.name))
    return StatusReport(
        roots=tuple(r.resolve() for r in roots),
        generated_at=generated_at,
        films=tuple(films),
    )


def _short_updated(iso_utc: str) -> str:
    if not iso_utc:
        return "-"
    return iso_utc[:16].replace("T", " ")


def _short_output(film: FilmStatus) -> str:
    if film.review_page is not None:
        return str(film.review_page)
    if film.mp4_path is not None:
        return str(film.mp4_path)
    return film.state_reason


def format_table(report: StatusReport) -> str:
    """Format `report` as a crisp, aligned plain-text terminal table."""
    if not report.films:
        roots_s = ", ".join(str(r) for r in report.roots)
        return f"No films found under {roots_s}\n"

    headers = ("FILM", "STATE", "CUTS", "ROUNDS", "TEACH-BACK", "UPDATED", "OUTPUT")
    rows: list[tuple[str, str, str, str, str, str, str]] = []
    for f in report.films:
        tb = "-" if f.teachback_status == "none" else f.teachback_status
        rds = str(f.round_count) if f.round_count > 0 else "-"
        rows.append((
            f.name,
            f.state,
            str(f.cut_count),
            rds,
            tb,
            _short_updated(f.last_updated),
            _short_output(f),
        ))

    widths = [
        max(len(headers[i]), *(len(r[i]) for r in rows))
        for i in range(len(headers))
    ]
    right_align = {2, 3}

    def fmt_row(cols: Sequence[str]) -> str:
        parts = [
            cols[i].rjust(widths[i]) if i in right_align else cols[i].ljust(widths[i])
            for i in range(len(cols))
        ]
        return "  ".join(parts).rstrip()

    lines = [
        fmt_row(headers),
        "  ".join("-" * w for w in widths),
        *(fmt_row(r) for r in rows),
    ]
    counts = report.counts()
    parts = [f"{counts[s]} {s}" for s in ALL_STATES if counts[s] > 0]
    noun = "film" if len(report.films) == 1 else "films"
    lines.append("")
    lines.append(f"{len(report.films)} {noun}: {', '.join(parts)}")
    return "\n".join(lines) + "\n"


def format_json(report: StatusReport) -> str:
    """Serialize `report` to deterministic indented JSON."""
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n"


# --- Typed HTML builder (no raw string interpolation of data) ---

_VOID_TAGS: frozenset[str] = frozenset({"meta", "link", "br", "hr"})


@dataclass(frozen=True)
class _RawText:
    """Trusted static CSS/JS payload (never used for user or filesystem data)."""
    content: str


@dataclass(frozen=True)
class _Element:
    tag: str
    attrs: tuple[tuple[str, str], ...] = ()
    children: tuple[_Element | _RawText | str, ...] = ()

    def render(self) -> str:
        attr_s = "".join(
            f' {k}="{html.escape(v, quote=True)}"'
            for k, v in self.attrs
        )
        if self.tag in _VOID_TAGS:
            return f"<{self.tag}{attr_s}>"
        inner_parts: list[str] = []
        for child in self.children:
            if isinstance(child, _Element):
                inner_parts.append(child.render())
            elif isinstance(child, _RawText):
                inner_parts.append(child.content)
            else:
                inner_parts.append(html.escape(child, quote=False))
        return f"<{self.tag}{attr_s}>{''.join(inner_parts)}</{self.tag}>"


def _el(
    tag: str,
    attrs: Mapping[str, str] | None = None,
    children: Sequence[_Element | _RawText | str] = (),
) -> _Element:
    return _Element(
        tag=tag,
        attrs=tuple(attrs.items()) if attrs is not None else (),
        children=tuple(children),
    )


def _link_href(target: Path, html_dir: Path | None) -> str:
    resolved = target.resolve()
    if html_dir is not None:
        try:
            rel = resolved.relative_to(html_dir.resolve())
            return rel.as_posix()
        except ValueError:
            pass
    return resolved.as_uri()


_DASHBOARD_CSS = """
:root {
  --bg: #faf9f6;
  --surface: #ffffff;
  --ink: #1c1917;
  --muted: #57534e;
  --line: #e7e5e4;
  --ready-fg: #166534; --ready-bg: #dcfce7;
  --pick-fg: #92400e; --pick-bg: #fef3c7;
  --notes-fg: #9a3412; --notes-bg: #ffedd5;
  --direct-fg: #1e40af; --direct-bg: #dbeafe;
  --sketch-fg: #5b21b6; --sketch-bg: #ede9fe;
  --fail-fg: #991b1b; --fail-bg: #fee2e2;
  --link-fg: #1c1917; --link-bg: #f5f5f4; --link-border: #d6d3d1;
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0;
  background: var(--bg); color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  line-height: 1.45;
  -webkit-text-size-adjust: 100%;
}
main {
  max-width: 960px;
  margin: 0 auto;
  padding: 20px 16px 40px;
}
header {
  display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between;
  gap: 8px 16px;
  margin-bottom: 14px;
}
h1 {
  margin: 0;
  font-size: 1.35rem; font-weight: 700; letter-spacing: -0.01em;
}
.updated {
  color: var(--muted); font-size: 0.85rem;
}
.filters {
  display: flex; flex-wrap: wrap; gap: 8px;
  margin-bottom: 16px;
}
.pill {
  appearance: none;
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--ink);
  border-radius: 999px;
  padding: 6px 12px;
  min-height: 36px;
  font-size: 0.85rem; font-weight: 600;
  cursor: pointer;
}
.pill[aria-pressed="true"] {
  background: var(--ink); color: var(--surface); border-color: var(--ink);
}
.list {
  display: flex; flex-direction: column; gap: 10px;
}
.card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 14px 16px;
  display: flex; flex-direction: column; gap: 8px;
}
.card.hidden { display: none; }
.top {
  display: flex; flex-wrap: nowrap; align-items: flex-start; justify-content: space-between;
  gap: 8px 12px;
}
.name-wrap { min-width: 0; flex: 1 1 auto; }
.film-name {
  font-size: 1rem; font-weight: 700; word-break: break-word;
}
.film-title {
  color: var(--muted); font-size: 0.88rem; margin-top: 2px; word-break: break-word;
}
.badge {
  display: inline-flex; align-items: center; flex-shrink: 0;
  padding: 3px 10px; border-radius: 999px;
  font-size: 0.8rem; font-weight: 700; white-space: nowrap;
}
.state-ready { color: var(--ready-fg); background: var(--ready-bg); }
.state-waiting_for_pick { color: var(--pick-fg); background: var(--pick-bg); }
.state-needs_notes { color: var(--notes-fg); background: var(--notes-bg); }
.state-directing { color: var(--direct-fg); background: var(--direct-bg); }
.state-sketching { color: var(--sketch-fg); background: var(--sketch-bg); }
.state-failed { color: var(--fail-fg); background: var(--fail-bg); }
.meta {
  display: flex; flex-wrap: wrap; align-items: center; gap: 6px 14px;
  font-size: 0.85rem; color: var(--muted);
}
.tb-pass { color: var(--ready-fg); font-weight: 600; }
.tb-gap { color: var(--fail-fg); font-weight: 700; }
.reason {
  font-size: 0.86rem; color: var(--ink);
}
.warn {
  font-size: 0.82rem; color: var(--fail-fg);
}
.actions {
  display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
  padding-top: 2px;
}
.btn {
  display: inline-flex; align-items: center;
  min-height: 36px; padding: 6px 12px;
  border-radius: 7px; border: 1px solid var(--link-border);
  background: var(--link-bg); color: var(--link-fg);
  text-decoration: none; font-size: 0.85rem; font-weight: 600;
}
.btn:hover { background: var(--line); }
details.clips {
  width: 100%; font-size: 0.84rem; color: var(--muted);
}
details.clips summary {
  cursor: pointer; list-style: disclosure-closed inside;
  padding: 4px 0; font-weight: 600; color: var(--muted);
}
details.clips[open] summary {
  list-style: disclosure-open inside; color: var(--ink);
}
details.clips ul {
  margin: 6px 0 0; padding-left: 18px;
  display: flex; flex-direction: column; gap: 4px;
}
details.clips a {
  color: var(--direct-fg); word-break: break-all;
}
.empty {
  padding: 28px 16px; text-align: center;
  background: var(--surface); border: 1px solid var(--line); border-radius: 10px;
  color: var(--muted);
}
@media (min-width: 720px) {
  main { padding: 28px 24px 48px; }
  .card { padding: 16px 20px; }
}
""".strip()

_FILTER_JS = """
(function () {
  var buttons = document.querySelectorAll('.pill[data-filter]');
  var cards = document.querySelectorAll('.card[data-state]');
  function apply(target) {
    buttons.forEach(function (btn) {
      btn.setAttribute('aria-pressed', btn.getAttribute('data-filter') === target ? 'true' : 'false');
    });
    cards.forEach(function (card) {
      var show = target === 'all' || card.getAttribute('data-state') === target;
      card.classList.toggle('hidden', !show);
    });
  }
  buttons.forEach(function (btn) {
    btn.addEventListener('click', function () { apply(btn.getAttribute('data-filter')); });
  });
})();
""".strip()


def render_html(report: StatusReport, *, out_path: Path | None = None) -> str:
    """Build a zero-server, mobile-friendly static HTML status dashboard."""
    html_dir = out_path.parent if out_path is not None else None
    counts = report.counts()

    filter_buttons: list[_Element] = [
        _el(
            "button",
            {"type": "button", "class": "pill", "data-filter": "all", "aria-pressed": "true"},
            [f"All ({len(report.films)})"],
        ),
    ]
    for st in ALL_STATES:
        if counts[st] > 0:
            filter_buttons.append(
                _el(
                    "button",
                    {"type": "button", "class": "pill", "data-filter": st, "aria-pressed": "false"},
                    [f"{state_label(st)} ({counts[st]})"],
                )
            )

    cards: list[_Element] = []
    for film in report.films:
        name_children: list[_Element | str] = [_el("div", {"class": "film-name"}, [film.name])]
        if film.title and film.title != film.name:
            name_children.append(_el("div", {"class": "film-title"}, [film.title]))

        top = _el(
            "div",
            {"class": "top"},
            [
                _el("div", {"class": "name-wrap"}, name_children),
                _el("span", {"class": f"badge state-{film.state}"}, [state_label(film.state)]),
            ],
        )

        meta_items: list[_Element | str] = [
            _el("span", None, [f"{film.cut_count} {'cut' if film.cut_count == 1 else 'cuts'}"]),
        ]
        if film.round_count > 0:
            meta_items.append(
                _el("span", None, [f"{film.round_count} {'round' if film.round_count == 1 else 'rounds'}"])
            )
        if film.teachback_status == "pass":
            meta_items.append(_el("span", {"class": "tb-pass"}, ["teach-back: pass"]))
        elif film.teachback_status == "gap":
            meta_items.append(_el("span", {"class": "tb-gap"}, ["teach-back: gap"]))
        if film.open_notes > 0:
            meta_items.append(
                _el("span", None, [f"{film.open_notes} open {'note' if film.open_notes == 1 else 'notes'}"])
            )
        if film.last_updated:
            meta_items.append(_el("span", None, [f"updated {_short_updated(film.last_updated)} UTC"]))

        card_children: list[_Element] = [top, _el("div", {"class": "meta"}, meta_items)]

        if film.state != "ready" or film.teachback_gaps:
            card_children.append(_el("div", {"class": "reason"}, [film.state_reason]))
        for gap in film.teachback_gaps[:2]:
            card_children.append(_el("div", {"class": "warn"}, [f"GAP: {gap}"]))
        for warn in film.warnings[:2]:
            card_children.append(_el("div", {"class": "warn"}, [f"Warning: {warn}"]))

        action_children: list[_Element] = []
        if film.mp4_path is not None:
            action_children.append(
                _el("a", {"class": "btn", "href": _link_href(film.mp4_path, html_dir)}, ["Watch MP4"])
            )
        if film.review_page is not None:
            action_children.append(
                _el("a", {"class": "btn", "href": _link_href(film.review_page, html_dir)}, ["Open review"])
            )
        if film.clips:
            clip_items: list[_Element] = []
            for clip in film.clips:
                try:
                    label = clip.relative_to(film.path).as_posix()
                except ValueError:
                    label = clip.name
                clip_items.append(
                    _el("li", None, [_el("a", {"href": _link_href(clip, html_dir)}, [label])])
                )
            action_children.append(
                _el(
                    "details",
                    {"class": "clips"},
                    [
                        _el("summary", None, [f"Clips ({len(film.clips)})"]),
                        _el("ul", None, clip_items),
                    ],
                )
            )
        if action_children:
            card_children.append(_el("div", {"class": "actions"}, action_children))

        cards.append(_el("article", {"class": "card", "data-state": film.state}, card_children))

    list_el = (
        _el("section", {"class": "list", "aria-label": "Films"}, cards)
        if cards
        else _el("div", {"class": "empty"}, ["No films found."])
    )

    body_children: list[_Element] = [
        _el(
            "main",
            None,
            [
                _el(
                    "header",
                    None,
                    [
                        _el("h1", None, ["Films"]),
                        _el("span", {"class": "updated"}, [f"Snapshot {_short_updated(report.generated_at)} UTC"]),
                    ],
                ),
                _el("nav", {"class": "filters", "aria-label": "Filter by state"}, filter_buttons),
                list_el,
            ],
        ),
        _el("script", None, [_RawText(_FILTER_JS)]),
    ]

    doc = _el(
        "html",
        {"lang": "en"},
        [
            _el(
                "head",
                None,
                [
                    _el("meta", {"charset": "utf-8"}),
                    _el("meta", {"name": "viewport", "content": "width=device-width, initial-scale=1"}),
                    _el("title", None, ["Film status"]),
                    _el("style", None, [_RawText(_DASHBOARD_CSS)]),
                ],
            ),
            _el("body", None, body_children),
        ],
    )
    return "<!doctype html>\n" + doc.render() + "\n"


def write_html(report: StatusReport, out_path: Path) -> Path:
    """Write the static HTML status dashboard atomically to `out_path`."""
    if out_path.is_dir():
        raise ValueError(f"--html {out_path} is a directory; pass a file path like {out_path / 'index.html'}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    content = render_html(report, out_path=out_path).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(dir=out_path.parent, prefix=f".{out_path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, out_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return out_path


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="film status",
        description="Inspect on-disk state of one or more film folders (table, JSON, or static HTML).",
    )
    p.add_argument(
        "roots",
        nargs="*",
        type=Path,
        help="film folder(s) or parent directories to scan (default: current directory)",
    )
    p.add_argument("--json", action="store_true", dest="as_json", help="emit structured JSON to stdout")
    p.add_argument("--html", type=Path, dest="html_out", help="write a zero-server mobile-friendly HTML dashboard to OUT")
    p.add_argument("--state", choices=ALL_STATES, help="filter output to a single state")
    return p


def run_status(
    roots: Sequence[Path],
    *,
    as_json: bool = False,
    html_out: Path | None = None,
    state_filter: FilmState | None = None,
) -> int:
    """Execute `film status` logic and return process exit code."""
    targets = tuple(roots) if roots else (Path.cwd(),)
    for root in targets:
        if not root.exists():
            print(f"film status: path not found: {root}", file=sys.stderr)
            return 2
        if not root.is_dir():
            print(f"film status: not a directory: {root}", file=sys.stderr)
            return 2
    report = scan_status(targets, state_filter=state_filter)
    if html_out is not None:
        try:
            written = write_html(report, html_out)
        except (OSError, ValueError) as exc:
            print(f"film status: {exc}", file=sys.stderr)
            return 2
        if not as_json:
            print(f"status html: {written}", file=sys.stderr)
    if as_json:
        sys.stdout.write(format_json(report))
    else:
        sys.stdout.write(format_table(report))
    return 0


def parse_state_filter(raw: object) -> FilmState | None:
    """Narrow an argparse/CLI state value into the closed `FilmState` literal."""
    if raw is None:
        return None
    for state in ALL_STATES:
        if raw == state:
            return state
    raise ValueError(f"invalid state filter: {raw!r}")


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] == "status":
        raw_argv = raw_argv[1:]
    args = _build_parser().parse_args(raw_argv)
    return run_status(
        args.roots,
        as_json=bool(args.as_json),
        html_out=args.html_out,
        state_filter=parse_state_filter(args.state),
    )


if __name__ == "__main__":
    raise SystemExit(main())
