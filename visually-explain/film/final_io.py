"""Low-level subprocess, file-staging, and markdown card helpers for `film/final.py`."""
from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
REFERENCE_DOCS = (
    PACKAGE_ROOT / "DESIGN.md",
    PACKAGE_ROOT / "GLOSSARY.md",
    PACKAGE_ROOT / "TASTE.md",
)
EXAMPLE_FIGURES_DIR = PACKAGE_ROOT / "tests" / "fixtures" / "figures"
SLOTS: tuple[str, str, str] = ("a", "b", "c")
TEXT_EXTS: frozenset[str] = frozenset({".txt", ".svg", ".md"})
SKIP_DIRS: frozenset[str] = frozenset({".cache", "kokoro_cache", "elevenlabs_cache"})
EARLY_SPINE_NOTE = " (written for an earlier spine)"
TOOL_TIMEOUT = 30 * 60
MEDIA_TIMEOUT = 2 * 60
_SAY_LOCK = threading.Lock()


@dataclass(frozen=True)
class PremiseCard:
    """Structured fields of `DIR/premise.md`."""
    subject: str
    audience: str
    takeaway: str
    length: str
    keep: str
    notes: str


@dataclass(frozen=True)
class SketchResult:
    """Outcome of running one sketch slot across its family fallback chain."""
    slot: str
    spine: str
    family: str | None
    film: Path | None
    seconds: float | None
    repairs: int
    failures: tuple[str, ...]


def one_line(text: str) -> str:
    """Keep control characters in paths from splitting a terminal message."""
    return re.sub(r"[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]", lambda m: ascii(m[0])[1:-1], text)


def say(line: str) -> None:
    """Print one progress line thread-safely and flush immediately."""
    with _SAY_LOCK:
        print(one_line(line), flush=True)


def words(text: str) -> set[str]:
    """Return lowercase 4+-letter words in `text` for topic-overlap checks."""
    return set(re.findall(r"[a-z]{4,}", text.lower()))


def run_proc(
    argv: Sequence[str],
    timeout: int,
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    stdin_text: str | None = None,
    log_path: Path | None = None,
) -> tuple[int, str, str, bool]:
    """Run `argv` in a new session, killing its entire process group on timeout."""
    stdin_mode = subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL
    log = log_path.open("a", encoding="utf-8") if log_path is not None else None
    try:
        out_mode = log if log is not None else subprocess.PIPE
        err_mode = subprocess.STDOUT if log is not None else subprocess.PIPE
        proc = subprocess.Popen(
            list(argv),
            stdin=stdin_mode,
            stdout=out_mode,
            stderr=err_mode,
            text=True,
            cwd=cwd,
            env=env,
            start_new_session=True,
        )
        try:
            out, err = proc.communicate(input=stdin_text, timeout=timeout)
            return int(proc.returncode), str(out or ""), str(err or ""), False
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            proc.communicate()
            return 124, "", "", True
    finally:
        if log is not None:
            log.close()


def run_media(argv: Sequence[str], timeout: int, label: str) -> tuple[int, str]:
    """Run `ffmpeg` or `ffprobe` with `timeout`, reporting timeouts cleanly."""
    try:
        code, out, _, timed_out = run_proc(argv, timeout)
    except OSError:
        return 1, ""
    if timed_out:
        say(f"{label}: timed out after {timeout} s")
        return 124, ""
    return code, out.strip()


def tool(name: str, folder: Path, *extra: str) -> tuple[int, str]:
    """Run `python -m film.make <name> <folder>` with `TOOL_TIMEOUT`."""
    env = dict(os.environ)
    pp = env.get("PYTHONPATH")
    if pp is not None and pp:
        env["PYTHONPATH"] = f"{PACKAGE_ROOT}:{pp}"
    else:
        env["PYTHONPATH"] = str(PACKAGE_ROOT)
    argv = [sys.executable, "-m", "film.make", name, str(folder), *extra]
    code, out, err, timed_out = run_proc(argv, TOOL_TIMEOUT, env=env)
    if timed_out:
        msg = f"film {name}: timed out after {TOOL_TIMEOUT} s"
        say(msg)
        return 2, msg
    parts = [s for s in (out.strip(), err.strip()) if s]
    return code, "\n".join(parts)


def is_real_dir(path: Path) -> bool:
    """Return True iff `path` exists as a real directory (not a symlink)."""
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except OSError:
        return False


def is_real_file(path: Path) -> bool:
    """Return True iff `path` exists as a regular file (not a symlink)."""
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        return False


def read_utf8(path: Path, *, newline: str | None = None) -> str:
    """Keep the filename on read and decoding failures."""
    try:
        with path.open(encoding="utf-8", newline=newline) as stream:
            return stream.read()
    except (OSError, UnicodeError) as exc:
        raise OSError(f"cannot read {one_line(str(path))}: {exc}") from None


def _mode(path: Path) -> int:
    """Only absence is safe to ignore during recovery."""
    try:
        return path.lstat().st_mode
    except FileNotFoundError:
        return 0
    except OSError as exc:
        raise OSError(f"cannot inspect {one_line(str(path))}: {exc}") from None


def check_path(path: Path, *, directory: bool = False) -> bool:
    mode = _mode(path)
    if not mode:
        return False
    if not (stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode)):
        kind = "directory" if directory else "file"
        raise SystemExit(f"film: expected a real {kind} at {path}")
    return True


def check_run(out_dir: Path) -> list[tuple[int, Path]]:
    """Validate shared run paths before writing, archiving or staging any files."""
    final = out_dir / "final"
    exists = check_path(final, directory=True)
    for folder in (out_dir / ".failed", out_dir / ".keep", final / "teach-back"):
        check_path(folder, directory=True)
    for name in ("premise.md", "pick.md", "his-notes.md"):
        path = out_dir / name
        if check_path(path):
            read_utf8(path)
    for name in ("rounds.md", "final.txt", "teach-back.md", "pending-note.md"):
        check_path(final / name)
    folders = round_paths(final) if exists else []
    for _, folder in folders:
        check_path(folder, directory=True)
    return folders


def check_sketch(out_dir: Path, pick: str) -> None:
    sketch = out_dir / f"sketch-{pick}"
    check_path(sketch, directory=True)
    check_path(sketch / "film", directory=True)
    check_path(out_dir / f"sheet-{pick}.png")


def remove_path(path: Path) -> None:
    """Remove `path` safely: unlink a symlink or file, or delete a real directory."""
    if path.is_symlink():
        path.unlink()
    elif is_real_dir(path):
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def film_seconds(film_dir: Path) -> float | None:
    """Return film length in seconds by probing `film.mp4` with `ffprobe`."""
    try:
        video = film_dir / "film.mp4"
        if not is_real_dir(film_dir) or not is_real_file(video):
            return None
        argv = [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(video),
        ]
        code, out = run_media(argv, MEDIA_TIMEOUT, "ffprobe")
        if code == 0 and re.fullmatch(r"\d+(?:\.\d+)?", out) is not None:
            seconds = float(out)
            return seconds if math.isfinite(seconds) else None
    except Exception:
        # A failed duration probe must never prevent marking a completed render.
        return None
    return None


def make_sheet(film_dir: Path, out: Path) -> bool:
    """Build one 4x4 frame sheet (16 frames, 480 px wide each) atomically with ffmpeg."""
    video = film_dir / "film.mp4"
    if not is_real_dir(film_dir) or not is_real_file(video):
        remove_path(out)
        return False
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.stem}.tmp.{os.getpid()}{out.suffix}")
    remove_path(tmp)
    secs = film_seconds(film_dir)
    span = max(secs if secs is not None else 60.0, 0.5)
    vf = f"fps=16/{span:.3f},scale=480:-1,tile=4x4"
    argv = [
        "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(video),
        "-vf", vf, "-frames:v", "1", str(tmp),
    ]
    code, _ = run_media(argv, MEDIA_TIMEOUT, "ffmpeg")
    if code == 0 and is_real_file(tmp):
        if is_real_dir(out):
            remove_path(out)
        os.replace(tmp, out)
        return True
    remove_path(tmp)
    remove_path(out)
    return False


def archive_path(out_dir: Path, src: Path, prefix: str) -> Path:
    """Move `src` to the next free `DIR/.failed/<prefix>-<n>` without deleting anything."""
    failed = out_dir / ".failed"
    failed.mkdir(parents=True, exist_ok=True)
    index = 1
    while (failed / f"{prefix}-{index}").exists() or (failed / f"{prefix}-{index}").is_symlink():
        index += 1
    dest = failed / f"{prefix}-{index}"
    shutil.move(str(src), str(dest))
    return dest


def clear_or_archive(out_dir: Path, path: Path, prefix: str) -> None:
    """Unlink a symlink at `path`, or archive any existing file/folder under `.failed/`."""
    if path.is_symlink():
        path.unlink()
    elif path.exists():
        archive_path(out_dir, path, prefix)


def copy_regular_file(src: Path, dst: Path) -> bool:
    """Copy `src` to `dst` only when `src` is a regular file, replacing any symlink at `dst`."""
    if not is_real_file(src):
        return False
    remove_path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def copy_dir_regular(src: Path, dst: Path) -> None:
    """Copy real subdirectories and regular files from `src` to `dst`, skipping all symlinks."""
    remove_path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    if not is_real_dir(src):
        return
    for item in sorted(src.iterdir()):
        if item.is_symlink():
            continue
        if is_real_dir(item):
            copy_dir_regular(item, dst / item.name)
        elif is_real_file(item):
            shutil.copy2(item, dst / item.name)


def save_rollback(work_dir: Path, keep_dir: Path) -> None:
    """Save `work_dir/film` and `work_dir/treatment.md` under `keep_dir`, skipping symlinks."""
    remove_path(keep_dir)
    keep_dir.mkdir(parents=True, exist_ok=True)
    copy_dir_regular(work_dir / "film", keep_dir / "film")
    copy_regular_file(work_dir / "treatment.md", keep_dir / "treatment.md")


def restore_rollback(work_dir: Path, keep_dir: Path) -> None:
    """Restore `film/` and `treatment.md` from `keep_dir`, removing any symlinks first."""
    copy_dir_regular(keep_dir / "film", work_dir / "film")
    copy_regular_file(keep_dir / "treatment.md", work_dir / "treatment.md")


def copy_tree(src: Path, dst: Path, *, include_video: bool = False) -> None:
    """Copy regular text/SVG files (plus optional `film.mp4`), skipping all symlinks."""
    if not is_real_dir(src):
        return
    if dst.is_symlink():
        dst.unlink()
    dst.mkdir(parents=True, exist_ok=True)
    for item in sorted(src.iterdir()):
        if item.is_symlink() or item.name in SKIP_DIRS or item.name.startswith("."):
            continue
        if is_real_dir(item):
            copy_tree(item, dst / item.name, include_video=include_video)
        elif is_real_file(item):
            wanted = item.suffix.lower() in TEXT_EXTS
            if wanted or (include_video and item.name == "film.mp4"):
                copy_regular_file(item, dst / item.name)


def copy_reference(folder: Path, subject: str, examples: Sequence[Path]) -> tuple[str, str]:
    """Copy docs and off-topic examples into `folder/reference/`, returning markdown lists."""
    ref_dir = folder / "reference"
    remove_path(ref_dir)
    ref_dir.mkdir(parents=True, exist_ok=True)
    docs: list[str] = []
    for doc in REFERENCE_DOCS:
        if copy_regular_file(doc, ref_dir / doc.name):
            docs.append(f"- reference/{doc.name}")
    ex_lines: list[str] = []
    for ex_dir in examples:
        if is_real_dir(ex_dir):
            copy_tree(ex_dir, ref_dir / "examples" / ex_dir.name)
            ex_lines.append(f"- reference/examples/{ex_dir.name}")
    if is_real_dir(EXAMPLE_FIGURES_DIR):
        sub_words = words(subject)
        figs_dst = ref_dir / "examples" / "figures"
        for svg in sorted(EXAMPLE_FIGURES_DIR.glob("*.svg")):
            if is_real_file(svg) and not (sub_words & words(svg.stem)):
                if copy_regular_file(svg, figs_dst / svg.name):
                    ex_lines.append(f"- reference/examples/figures/{svg.name}")
    return "\n".join(docs), "\n".join(ex_lines) if ex_lines else "- (none)"


def prepare_film_dir(film_dir: Path, card: PremiseCard) -> None:
    """Enforce 48 px floor, local voice, and request/audience files before lint or render."""
    if not is_real_dir(film_dir):
        return
    # Remove any model-written voice.txt so lint and render use the local voice (no paid service).
    remove_path(film_dir / "voice.txt")
    floor_path = film_dir / "floor.txt"
    remove_path(floor_path)
    floor_path.write_text("48\n", encoding="utf-8")
    for name, val in (("request.txt", card.subject), ("audience.txt", card.audience)):
        target = film_dir / name
        if not is_real_file(target):
            remove_path(target)
            if val:
                target.write_text(val + "\n", encoding="utf-8")


def read_premise(path: Path) -> PremiseCard:
    """Parse `premise.md` into a `PremiseCard`."""
    keys = ("Subject", "Audience", "Takeaway", "Length", "Keep", "Notes")
    vals: dict[str, list[str]] = {k: [] for k in keys}
    cur: str | None = None
    for raw in read_utf8(path).splitlines():
        hit = next((k for k in keys if raw.startswith(f"{k}:")), None)
        if hit is not None:
            cur = hit
            vals[cur].append(raw[len(hit) + 1:].strip())
        elif cur is not None and raw.strip():
            vals[cur].append(raw.rstrip())
    g = {k: "\n".join(x for x in v if x).strip() for k, v in vals.items()}
    return PremiseCard(
        subject=g["Subject"],
        audience=g["Audience"],
        takeaway=g["Takeaway"],
        length=g["Length"],
        keep=g["Keep"] or "nothing",
        notes=g["Notes"] or "none",
    )


def write_premise(path: Path, card: PremiseCard) -> None:
    """Write `card` to `premise.md`."""
    if card.notes.lower() == "none":
        notes = "Notes: none"
    else:
        notes = f"Notes:\n{card.notes}"
    text = (
        f"# Premise card\n\n"
        f"Subject: {card.subject}\n"
        f"Audience: {card.audience}\n"
        f"Length: {card.length}\n"
        f"Takeaway: {card.takeaway}\n"
        f"Keep: {card.keep}\n"
        f"{notes}\n"
    )
    path.write_text(text, encoding="utf-8")


def parse_spines(text: str, slots: Sequence[str] = SLOTS) -> dict[str, str]:
    """Parse `a:`, `b:`, `c:` under `## Chosen` in `spines.md`."""
    sec = re.search(r"(?ims)^##\s+Chosen\s*$(.*?)(?=^##\s|\Z)", text)
    if sec is None:
        raise ValueError("missing `## Chosen` heading")
    chosen: dict[str, str] = {}
    for raw in str(sec.group(1)).splitlines():
        m = re.match(r"^(?:[-*]\s*)?([abc])\s*:\s*(.+)$", raw.strip(), re.IGNORECASE)
        if m is None:
            continue
        slot = str(m.group(1)).lower()
        if slot in chosen:
            raise ValueError(f"duplicate chosen spine for {slot}")
        chosen[slot] = str(m.group(2)).strip()
    missing = [s for s in slots if s not in chosen or not chosen[s]]
    if missing:
        raise ValueError(f"missing chosen spine(s): {', '.join(missing)}")
    if len({chosen[s].lower() for s in slots}) < len(slots):
        raise ValueError("chosen spines must be three different lines")
    return chosen


def write_summary(out_dir: Path, results: Sequence[SketchResult]) -> None:
    """Write `DIR/sketches.md` with per-slot details and no judge prediction."""
    blocks: list[str] = []
    for r in results:
        fam_s = r.family if r.family is not None else "none"
        film_s = str(r.film) if r.film is not None else "none"
        len_s = f"{r.seconds:.1f} s" if r.seconds is not None else "none"
        fail_s = "; ".join(r.failures) if r.failures else "none"
        blocks.append(
            f"## Sketch {r.slot}\n- Spine: {r.spine}\n- Family: {fam_s}\n- Film: {film_s}\n"
            f"- Length: {len_s}\n- Repair turns: {r.repairs}\n- Failures: {fail_s}\n"
        )
    (out_dir / "sketches.md").write_text("# Sketches\n\n" + "\n".join(blocks), encoding="utf-8")


def sketch_section(
    out_dir: Path, slot: str, valid_families: Collection[str]
) -> tuple[str | None, str]:
    """Read `(family_or_none, spine)` for `slot` from `sketches.md`, if present."""
    summary_path = out_dir / "sketches.md"
    if not is_real_file(summary_path):
        return None, ""
    sec = re.search(
        rf"(?ims)^##\s+Sketch\s+{slot}\b(.*?)(?=^##\s|\Z)",
        read_utf8(summary_path),
    )
    if sec is None:
        return None, ""
    body = str(sec.group(1))
    fam: str | None = None
    fm = re.search(r"(?m)^-\s*Family:\s*(\S+)", body)
    if fm is not None and str(fm.group(1)) in valid_families:
        fam = str(fm.group(1))
    sm = re.search(r"(?m)^-\s*Spine:\s*(.+)$", body)
    spine = str(sm.group(1)).strip() if sm is not None else ""
    if spine.endswith(EARLY_SPINE_NOTE):
        spine = spine[: -len(EARLY_SPINE_NOTE)].rstrip()
    return fam, spine


def record_pick(out_dir: Path, pick: str, note: str | None, stamp: str, writer: str) -> None:
    """Append one pick block with the writer and prediction match to `DIR/pick.md`."""
    predicted = "none"
    pred_path = out_dir / "prediction.md"
    if is_real_file(pred_path):
        lines = read_utf8(pred_path).splitlines()
        if lines:
            m = re.match(r"^\s*Prediction:\s*([abc])\b", lines[0], re.IGNORECASE)
            if m is not None:
                predicted = str(m.group(1)).lower()
    matched = "yes" if predicted == pick else "no"
    note_text = note.strip() if note is not None and note.strip() else "none"
    note_text = "\n  ".join(note_text.splitlines())
    block = (
        f"Pick: {pick}\nNote: {note_text}\nTime: {stamp}\n"
        f"Writer: {writer}\nPredicted: {predicted}\nMatched: {matched}\n"
    )
    _append_entry(out_dir / "pick.md", "", block, blank_line=True)


def parse_comparison(text: str) -> str:
    """Require one exact verdict and a brief explanation."""
    lines = text.splitlines()
    verdict = re.fullmatch(r"Better: (1|2|same)", lines[0]) if lines else None
    if not verdict:
        raise ValueError("line 1 must be Better: 1, Better: 2 or Better: same")
    reason = "\n".join(lines[1:]).strip()
    if not reason or len(reason) > 600 or re.search(r"^\s*better\s*:", reason, re.I | re.M):
        raise ValueError("give one reason of up to 600 characters without another verdict")
    return str(verdict[1])


def parse_notes(text: str) -> int:
    """Count validated director notes (zero means pass)."""
    return len(numbered_notes(text))


def numbered_notes(text: str) -> list[str]:
    """Read each numbered note with its indented continuations."""
    if not text.strip():
        raise ValueError("notes file is empty")
    lines = text.splitlines()
    head = re.fullmatch(r"Notes:\s*(\d+)\s*", lines[0])
    if head is None:
        raise ValueError(f"first line must be 'Notes: N' (got {lines[0]!r})")
    declared = int(head.group(1))
    rest = lines[1:]
    non_empty = [ln for ln in rest if ln.strip()]
    if declared == 0:
        if non_empty:
            raise ValueError("Notes: 0 must not be followed by additional text")
        return []
    if not non_empty:
        raise ValueError(f"end of file: declared Notes: {declared} but found no notes")
    if lines[1].strip():
        raise ValueError(f"line 2 must be blank after 'Notes: {declared}' (got {lines[1]!r})")
    items: list[str] = []
    for lineno, line in enumerate(lines[2:], start=3):
        if not line.strip():
            continue
        if line[0] in (" ", "\t"):
            if not items:
                raise ValueError(
                    f"line {lineno}: unexpected indented line before item 1 ({line!r})"
                )
            items[-1] += " " + line.strip()
            continue
        expected = len(items) + 1
        match = re.match(r"^(\d+)\.\s+\S", line)
        if match is None:
            if expected > declared:
                raise ValueError(
                    f"line {lineno}: unexpected line after item {declared} ({line!r})"
                )
            raise ValueError(
                f"line {lineno}: expected '{expected}. ...' or indented continuation (got {line!r})"
            )
        if expected > declared:
            raise ValueError(
                f"line {lineno}: unexpected item {match.group(1)}. beyond Notes: {declared} "
                f"({line!r})"
            )
        if match.group(1) != str(expected):
            raise ValueError(f"line {lineno}: expected item '{expected}.' (got {line!r})")
        items.append(line.partition(".")[2].lstrip())
    found = len(items)
    if found != declared:
        raise ValueError(
            f"end of file: declared Notes: {declared} but found {found} numbered note(s)"
        )
    return items


def read_his_notes(out_dir: Path) -> str:
    """Read `DIR/his-notes.md` (oldest first) if present as a regular file, else empty string."""
    path = out_dir / "his-notes.md"
    if not is_real_file(path):
        return ""
    return read_utf8(path).strip()


def _append_entry(path: Path, header: str, entry: str, *, blank_line: bool = False) -> None:
    previous = read_utf8(path, newline="") if check_path(path) else ""
    prefix = header
    if previous:
        prefix = "" if previous.endswith("\n") else "\n"
        if blank_line:
            prefix += "\n"
    atomic_write_text(path, previous + prefix + entry)


def append_his_note(out_dir: Path, text: str, date_str: str) -> Path:
    """Append `text` verbatim with `date_str` to `DIR/his-notes.md`."""
    path = out_dir / "his-notes.md"
    suffix = "" if text.endswith("\n") else "\n"
    entry = f"## {date_str}\n\n{text}{suffix}"
    _append_entry(path, "# His notes\n\n", entry, blank_line=True)
    return path


def read_last_pick(out_dir: Path) -> str | None:
    """Return the last picked slot recorded in `DIR/pick.md`, or None if absent/invalid."""
    pick_path = out_dir / "pick.md"
    if not is_real_file(pick_path):
        return None
    last: str | None = None
    for line in read_utf8(pick_path).splitlines():
        m = re.match(r"^Pick:\s*([abc])\s*$", line, re.IGNORECASE)
        if m is not None:
            last = str(m.group(1)).lower()
    return last


def round_paths(final_dir: Path) -> list[tuple[int, Path]]:
    """List numbered entries, newest first, including stale links that block a retry."""
    rounds: list[tuple[int, Path]] = []
    for item in final_dir.iterdir():
        match = re.fullmatch(r"round([1-9][0-9]{0,5})", item.name)
        if match:
            rounds.append((int(match.group(1)), item))
    return sorted(rounds, reverse=True)


def render_marker(path: Path) -> str | None:
    """Return a pending id, "his" for a citation, an empty string for a plain render, or None for no valid marker."""
    if not stat.S_ISREG(_mode(path)):
        return None
    match = re.fullmatch(
        r"(?:[0-9]+(?:\.[0-9]+)? s|unknown) "
        r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)"
        r"(?: note:([a-f0-9]{32}|his))?\n?", read_utf8(path),
    )
    if not match:
        return None
    try:
        datetime.strptime(match[1], "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None
    return str(match[2] or "")


def readable_video(film: Path) -> bool:
    video = film / "film.mp4"
    if not stat.S_ISDIR(_mode(film)) or not stat.S_ISREG(_mode(video)):
        return False
    try:
        with video.open("rb") as stream:
            return bool(stream.read(1))
    except OSError as exc:
        raise OSError(f"cannot open {one_line(str(video))}: {exc}") from None


def comparison_source(folder: Path) -> Path:
    """Resolve the publication path recorded when staging the writer's snapshot."""
    path = folder / "previous/source.txt"
    name = read_utf8(path).strip() if check_path(path) else ""
    if not re.fullmatch(r"round[1-9]\d{0,5}|sketch-[abc]", name) or name == folder.name:
        raise SystemExit(f"film: missing or invalid source in {path}")
    root = folder.parent.parent if name.startswith("sketch-") else folder.parent
    return root / name / "film"


def film_digest(video: Path) -> str:
    with video.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class Comparison:
    winner: Path
    wins: int
    rewrite_digest: str


def comparison_choice(folder: Path) -> Comparison | None:
    """Verify a saved pair against the films before using either outcome."""
    path = folder / "comparison.txt"
    if not check_path(path):
        return None
    text = read_utf8(path)
    if "Keep:" not in text:
        return None
    match = re.fullmatch(
        r"Better: (1|2|same)\nBetter: (1|2|same)\n"
        r"Source SHA256: ([0-9a-f]{64})\nRewrite SHA256: ([0-9a-f]{64})\nKeep: (\S+)\n?", text,
    )
    if not match:
        raise SystemExit(f"film: invalid decision in {path}")
    wins = int(match[1] == "2") + int(match[2] == "1")
    previous = folder / "previous"
    check_path(previous, directory=True)
    source = comparison_source(folder)
    rewrite = folder / "film"
    winner = rewrite if wins == 2 else source
    if winner.parent.name != match[5]:
        raise SystemExit(f"film: inconsistent decision in {path}")
    for film, digest, required in (
        (source, match[3], winner == source),
        (previous / "film", match[3], winner == source),
        (rewrite, match[4], winner == rewrite),
    ):
        video = film / "film.mp4"
        check_path(film.parent, directory=True)
        check_path(film, directory=True)
        if not check_path(video) and not required:
            continue
        if not readable_video(film) or film_digest(video) != digest:
            raise SystemExit(f"film: cannot match {video} to {path}")
    return Comparison(winner, wins, match[4])


def active_render(folder: Path, published: Path | None) -> str | None:
    """Skip a rejected rewrite when its source is already published."""
    decision = comparison_choice(folder)
    if decision:
        return None if decision.winner == published else ""
    return render_marker(folder / "rendered.txt")


def newest_cut(
    out_dir: Path, pick: str, rounds: Sequence[tuple[int, Path]], published: Path | None,
) -> tuple[int, Path, Path, str | None, Comparison | None]:
    """Choose the newest completed writer round, including pre-marker publications."""
    unmarked_video = False
    for number, folder in rounds:
        film = folder / "film"
        # A complete decision identifies the render even if its marker was lost.
        decision = comparison_choice(folder)
        if decision:
            return number, film, folder / "sheet.png", "", decision
        note_id = render_marker(folder / "rendered.txt")
        if note_id is not None or film == published:
            if readable_video(film):
                return number, film, folder / "sheet.png", note_id, None
            if published is not None or note_id not in (None, ""):
                raise SystemExit(f"resume: missing or empty cut at {film / 'film.mp4'}")
        elif published is None and stat.S_ISDIR(_mode(film)) and stat.S_ISREG(_mode(film / "film.mp4")):
            unmarked_video = True
    if unmarked_video and not any(_mode(folder / "rendered.txt") for _, folder in rounds):
        raise SystemExit(
            "resume: this run predates render markers; add roundN/rendered.txt to finished rounds or move final/ away"
        )
    film = out_dir / f"sketch-{pick}/film"
    if not readable_video(film):
        raise SystemExit(f"resume: no rendered round or sketch at {film / 'film.mp4'}")
    return 0, film, out_dir / f"sheet-{pick}.png", None, None


def atomic_write_text(path: Path, text: str) -> None:
    """Sync the complete sibling, replace the file, then sync the directory entry."""
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    try:
        with tmp:
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise


def write_final_cut(final_dir: Path, video: Path) -> Path:
    """Record the resolved final `film.mp4` path in `DIR/final/final.txt`."""
    path = final_dir / "final.txt"
    atomic_write_text(path, f"{video.resolve()}\n")
    return path


def read_final_cut(final_dir: Path) -> tuple[Path | None, Path | None]:
    """Return `(film_dir, sheet_or_none)` named by `final_dir/final.txt`, or `(None, None)`."""
    path = final_dir / "final.txt"
    if not stat.S_ISDIR(_mode(final_dir)) or not stat.S_ISREG(_mode(path)):
        return None, None
    raw = read_utf8(path).strip()
    if not raw or "\x00" in raw:
        return None, None
    video = Path(raw)
    if not video.is_absolute():
        video = final_dir / video
    if video.name != "film.mp4" or not readable_video(video.parent):
        return None, None
    film_dir = video.parent
    sheet = film_dir.parent / "sheet.png"
    return film_dir, (sheet if is_real_file(sheet) else None)


def append_round_record(
    final_dir: Path,
    round_num: int,
    whose: str,
    note_count: int,
    seconds: float | None,
    stamp: str,
    *,
    outcome: str | None = None,
) -> Path:
    """Append one summary line for `round_num` to `DIR/final/rounds.md`."""
    path = final_dir / "rounds.md"
    if outcome is not None:
        len_s = outcome
    else:
        len_s = f"{seconds:.1f} s" if seconds is not None else "unknown"
    row = f"| {round_num} | {whose} | {note_count} | {len_s} | {stamp} |\n"
    header = (
        "# Rounds\n\n"
        "| Round | Whose notes | Notes | Cut length | Time (UTC) |\n"
        "|---|---|---|---|---|\n"
    )
    _append_entry(path, header, row)
    return path
