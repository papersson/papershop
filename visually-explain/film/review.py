"""Prepare owner-only film reviews and import their notes without running a language model.

The published files are an allowlist derived from rendered source, never review findings.
Cut numbers are explicit editions; rebuilding one edition replaces it. Sentence ids are hashes
of normalized words, not positions. Changed words fall back to exact quote matching on import.
"""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib
from typing import cast

from . import figure as notation, lint, share
from .final_io import append_his_note, numbered_notes, read_final_cut
from .pictures import figure as runtime, stage

from .review_types import (
    Anchor, Beat, Chapter, Cut, Glossary, Note, Notes, Part, Sentence, Timeline, Word,
)

ROOT = Path(__file__).resolve().parent.parent
LIMIT = 18 * 1024 * 1024
DEFAULT_LEDGER = Path.home() / ".local" / "state" / "visually-explain" / "eval-verdicts.jsonl"
MAX_DIRECTOR_AUDIT_NOTES = 5
_AUDIT_ROUND_RE = re.compile(r"^round([1-9]\d{0,5})$")
_AUDIT_STAMP_RE = re.compile(r"(\d{1,4}):([0-5]\d(?:\.\d+)?)")
_AUDIT_CITE_RE = re.compile(r"\[\s*(TASTE\s+[^\]\s]+|GLOSSARY\s+[^\]\s]+|Premise|His\s+note)\s*\]", re.I)


def normalized(text: str) -> str:
    """Normalize whitespace and case, retaining punctuation to avoid fuzzy placement."""
    return " ".join(text.casefold().split())


def glossary(path: Path = ROOT / "glossary.toml") -> Glossary:
    """Export only the glossary's public vocabulary fields."""
    source = tomllib.loads(path.read_text())
    fields = ("id", "term", "kind", "section", "is", "is_not", "retires")
    return cast(Glossary, {"sections": source["section"], "entries": [
        {key: entry.get(key, [] if key == "retires" else "") for key in fields}
        for entry in source["entry"]
    ]})


def term_aliases(data: Glossary) -> dict[str, str]:
    """Resolve retired ids and words as well as current ids and words."""
    aliases = {}
    for entry in data["entries"]:
        for name in [entry["term"], *entry["retires"], entry["id"]]:
            aliases[normalized(name)] = entry["id"]
    return aliases


def part_boxes(seen: lint.Seen, index: int, measured: tuple[str, ...]) -> list[Part]:
    """Use share's sentence-end still, visibility, node geometry and camera projection."""
    tl, frame = stage.still(seen.tl, index)
    t = max(0, frame) / stage.FPS
    boxes: dict[str, list[stage.Box]] = {pid: [] for pid in measured}
    labels: dict[str, str] = {}
    if isinstance(tl, runtime.Timeline):
        if "card" in measured:
            card = next((o for o in tl.overlays if o.kind == "card" and o.alpha(t) > .99), None)
            if card is not None:
                width, height, _, _ = share._measure_card(card.what)
                boxes["card"] = [((1 - width) * 960, (1 - height) * 540,
                                  width * 1920, height * 1080)]
                labels["card"] = card.what
        for fid, fig in tl.figures:
            if not any(pid.startswith(fid + ".") or pid == fid for pid in measured):
                continue
            mo = runtime.moment(fig, dict(tl.tracks_of)[fid], t)
            matrices = notation.matrices(fig, mo.moves)
            shown = {p: mo.shown[p] for p in fig.parts}
            for pid in measured:
                part = pid.removeprefix(fid + ".")
                node = fig.parts.get(part)
                nodes = list(node.walk()) if node is not None else fig.painted
                labels[pid] = " ".join(
                    notation.content(n) for n in nodes if n.tag == "text"
                ) or part.replace("_", " ")
                for n in nodes:
                    if (n in fig.painted
                            and share._figure_node_visible(fig, n, shown, mo.drawn)
                            and share._figure_node_level(n, mo.level) > share._lit_floor(tl.look)):
                        box = share._figure_node_box(fig, n, matrices, mo)
                        if box is not None:
                            boxes[pid].append(box)
    for actor, box, _ in stage.scene(tl, t):
        for pid in measured:
            target = box if pid == actor.id else None
            prefix = actor.id + "."
            if pid.startswith(prefix) and actor.member in seen.drawings:
                target = stage._part_screen_box(
                    seen.drawings[actor.member], pid[len(prefix):], box
                )
            if target is not None:
                projected = share._project_stage_box(tl, t, target)
                if projected is not None:
                    boxes[pid].append(projected)
    result: list[Part] = []
    for pid, pieces in boxes.items():
        union = share._union_boxes(pieces)
        clipped = share._clip_box(union, (0, 0, 1920, 1080)) if union else None
        if clipped:
            result.append({"id": pid, "name": labels.get(pid, pid.replace("_", " ")),
                           "box": list(clipped)})
    return result


def make_cut(folder: Path, number: int) -> Cut:
    """Stage existing render timing; do not run lint checks or consult director files."""
    seens = lint.seen(folder)
    sentences: list[Sentence] = []
    chapters: list[Chapter] = []
    beats: list[Beat] = []
    counts: Counter[str] = Counter()
    for seen in seens:
        chapter_id = f"ch{seen.ch.n}"
        chapters.append({"id": chapter_id, "title": seen.plan.heads[seen.ch.n - 1].point,
                         "start": seen.start, "end": seen.start + seen.tl.seconds})
        rows = share.measure_chapter(seen)
        for k, (sentence, times, row) in enumerate(zip(
                seen.ch.sentences, seen.tl.sentences, rows, strict=True)):
            digest = hashlib.sha256(normalized(sentence.text).encode()).hexdigest()[:16]
            counts[digest] += 1
            sid = f"s{digest}-{counts[digest]}"
            start, end = (seen.start + time for time in times)
            words: list[Word] = []
            if seen.spoken is not None:
                spoken = seen.spoken[k]
                words = [{"text": word, "start": start + a, "end": start + b}
                         for word, a, b in zip(sentence.words, spoken.starts, spoken.ends)]
            beat_id = f"{chapter_id}-b{sentence.beat}"
            if not any(b["id"] == beat_id for b in beats):
                beats.append({"id": beat_id, "chapter": chapter_id, "start": start,
                              "text": seen.ch.beats[sentence.beat]})
            sentences.append({"id": sid, "number": len(sentences) + 1,
                              "text": sentence.text, "start": start, "end": end,
                              "chapter": chapter_id, "beat": beat_id, "words": words,
                              "parts": part_boxes(seen, k, row.measured)})
    return {"id": number, "duration": max(c["end"] for c in chapters),
            "title": seens[0].plan.title, "chapters": chapters, "beats": beats,
            "sentences": sentences, "fps": stage.FPS}


def write_json(path: Path, data: object) -> None:
    """Replace a JSON file atomically within its directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def encode(source: Path, target: Path) -> dict[str, str | int | bool]:
    """Keep full source resolution; refuse instead of silently exceeding the upload budget."""
    for crf in (20, 22, 24):
        subprocess.run([
            "ffmpeg", "-v", "error", "-y", "-i", str(source), "-c:v", "libx264",
            "-preset", "slow", "-tune", "animation", "-crf", str(crf), "-g", "60",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-ac", "1",
            "-movflags", "+faststart", str(target),
        ], check=True)
        if target.stat().st_size < LIMIT:
            return {"file": target.name, "bytes": target.stat().st_size, "crf": crf,
                    "video": "H.264, slow, animation, original resolution, yuv420p, GOP 60",
                    "audio": "AAC 64 kbit/s mono", "faststart": True}
    target.unlink()
    raise ValueError("review: film cannot fit under 18 MiB at CRF 24; shorten the cut")


def safe_path(folder: Path, path: Path) -> Path:
    """Resolve film paths before use, including ancestors above the film root."""
    root, resolved = folder.resolve(), path.resolve()
    for parent in (resolved if resolved.is_dir() else resolved.parent, *resolved.parents):
        if (parent / "PRIVATE").exists():
            raise ValueError("review: PRIVATE film refused; private publishing is not supported")
    if not resolved.is_relative_to(root):
        raise ValueError("review: path resolves outside the film folder")
    return resolved


def check_tree(folder: Path, path: Path, seen: set[Path] | None = None) -> None:
    """Preflight existing inputs and output symlinks before readers or encoders run."""
    resolved = safe_path(folder, path)
    seen = set() if seen is None else seen
    if resolved in seen or not resolved.is_dir():
        return
    seen.add(resolved)
    for child in resolved.iterdir():
        check_tree(folder, child, seen)


def source_folder(folder: Path) -> Path:
    """Accept a rendered film or a director-loop root."""
    safe_path(folder, folder / "final" / "final.txt")
    if (folder / "final" / "final.txt").is_file():
        source, _ = read_final_cut(folder / "final")
        if source is None:
            raise ValueError("review: final cut is missing")
        return safe_path(folder, source)
    return folder


def write_page(out: Path, title: str = "Film review", *, director_audit: bool = False) -> None:
    """Inline the existing glossary frames; the published page needs no script dependencies."""
    page = Path(__file__).with_name("review.html").read_text()
    title = "Review: " + title
    title = title if len(title) <= 40 else title[:39].rstrip() + "…"
    page = re.sub(r"<title>.*?</title>", lambda _: f"<title>{html.escape(title)}</title>", page)
    if director_audit:
        page = page.replace('data-director-audit="0"', 'data-director-audit="1"', 1)
    frames = Path(__file__).with_name("review_frames.html").read_text()
    (out / "index.html").write_text(page.replace("<!-- GLOSSARY_FRAMES -->", frames))


def _existing_fix_spans(folder: Path) -> list[tuple[float, float]]:
    """Read `(start, end)` timestamp spans of prior human `fix` notes in `final/his-notes.json`."""
    path = folder / "final" / "his-notes.json"
    if not path.is_file():
        return []
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, dict):
        return []
    notes_raw = raw.get("notes")
    if not isinstance(notes_raw, list):
        return []
    spans: list[tuple[float, float]] = []
    for entry in notes_raw:
        if not isinstance(entry, dict) or entry.get("type") == "round":
            continue
        intent = entry.get("intent", "fix")
        if intent != "fix":
            continue
        anchor = entry.get("placement") or entry.get("anchor")
        if not isinstance(anchor, dict):
            continue
        start = anchor.get("start")
        end = anchor.get("end", start)
        if isinstance(start, (int, float)) and not isinstance(start, bool):
            end_f = float(end) if isinstance(end, (int, float)) and not isinstance(end, bool) else float(start)
            spans.append((float(start), max(float(start), end_f)))
    return spans


def director_audit_items(folder: Path, cut_id: int) -> list[dict[str, object]]:
    """Extract up to 5 unmatched director notes for opt-in post-watch calibration."""
    candidates: list[tuple[int, Path]] = []
    final_dir = folder / "final"
    if final_dir.is_dir():
        for child in final_dir.iterdir():
            m = _AUDIT_ROUND_RE.match(child.name)
            if m is not None and child.is_dir() and (child / "notes.md").is_file():
                candidates.append((int(m.group(1)), child / "notes.md"))
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    if not candidates and (folder / "notes.md").is_file():
        candidates.append((0, folder / "notes.md"))

    raw_items: list[tuple[int, int, str]] = []
    for round_num, path in candidates:
        safe_path(folder, path)
        try:
            text = path.read_text(encoding="utf-8")
            parsed = numbered_notes(text)
        except (OSError, ValueError):
            continue
        if parsed:
            raw_items = [(round_num, idx, item) for idx, item in enumerate(parsed, start=1)]
            break

    if not raw_items:
        return []

    fix_spans = _existing_fix_spans(folder)
    out: list[dict[str, object]] = []
    for round_num, idx, item in raw_items:
        sm = _AUDIT_STAMP_RE.search(item)
        start_sec: float | None = None
        time_label = ""
        if sm is not None:
            start_sec = 60 * int(sm.group(1)) + float(sm.group(2))
            time_label = f"{sm.group(1)}:{sm.group(2)}"
            if any((a - 2.0) <= start_sec <= (b + 2.0) for a, b in fix_spans):
                continue
        cm = _AUDIT_CITE_RE.search(item)
        citation = " ".join(cm.group(1).split()) if cm is not None else ""
        out.append({
            "id": f"c{cut_id}-r{round_num}-{idx}",
            "round": round_num,
            "citation": citation,
            "time": time_label,
            "start": start_sec,
            "text": item,
        })
        if len(out) >= MAX_DIRECTOR_AUDIT_NOTES:
            break
    return out


def build(folder: Path, cut: int | None = None, *, with_director_audit: bool = False) -> Path:
    """Prepare a publish directory, preserving older cuts for A/B."""
    check_tree(folder, folder)
    source = source_folder(folder)
    safe_path(folder, source / "film.mp4")
    out = safe_path(folder, folder / "review")
    old: Timeline = {"schema": 1, "cuts": [], "current": 1}
    if (out / "timeline.json").exists():
        old = cast(Timeline, json.loads((out / "timeline.json").read_text()))
    number = cut if cut is not None else old["current"]
    if number < 1:
        raise ValueError("review: cut must be positive")
    current = make_cut(source, number)
    out.mkdir(parents=True, exist_ok=True)
    encoding = encode(source / "film.mp4", out / f"cut-{number}.mp4")
    cuts = sorted([c for c in old["cuts"] if c["id"] != number] + [current],
                  key=lambda c: c["id"])
    write_json(out / "timeline.json", {"schema": 1, "current": number, "cuts": cuts})
    write_json(out / "glossary.json", glossary())
    write_json(out / f"encoding-{number}.json", encoding)
    if not (out / "cuts.json").exists():
        write_json(out / "cuts.json", {"cuts": {}})
    audit_path = out / "director-audit.json"
    audit_enabled = False
    if with_director_audit:
        audit_notes = director_audit_items(folder, number)
        write_json(audit_path, {"schema": 1, "cut": number, "notes": audit_notes})
        audit_enabled = True
    elif audit_path.exists():
        audit_path.unlink()
    write_page(out, current["title"], director_audit=audit_enabled)
    return out


def reanchor(note: Note, cut: Cut, source: Cut | None = None) -> Anchor:
    """Place unique words by id/quote; repeated words require unique neighbour context."""
    if note.get("scope") == "film" or note.get("type") == "round":
        return {"cut": cut["id"], "orphaned": False}
    anchor = note.get("anchor", {})
    sentences = cut["sentences"]
    ids = anchor.get("sentence_ids", [anchor.get("sentence_id")])
    found = [s for s in sentences if s["id"] in ids]
    source_counts = Counter(normalized(s["text"]) for s in (source or {}).get("sentences", []))
    dest_counts = Counter(normalized(s["text"]) for s in sentences)
    originals = [s for s in (source or {}).get("sentences", []) if s["id"] in ids]
    repeated = any(max(source_counts[normalized(s["text"])],
                       dest_counts[normalized(s["text"])]) > 1 for s in originals + found)
    positions = [i for i, s in enumerate(sentences) if s["id"] in ids]
    ordered = [s["id"] for s in found] == ids
    contiguous = bool(positions) and positions == list(range(positions[0], positions[-1] + 1))
    if repeated or not ordered or not contiguous:
        found = []
        quote = normalized(anchor.get("quote", ""))
        matches = []
        if quote:
            for i in range(len(sentences)):
                for j in range(i + 1, len(sentences) + 1):
                    text = normalized(" ".join(s["text"] for s in sentences[i:j]))
                    if text == quote:
                        matches.append((i, j))
        if repeated or len(matches) > 1:
            matches = [(i, j) for i, j in matches if (
                (bool(anchor.get("prefix")) and i > 0
                 and normalized(sentences[i - 1]["text"]) == normalized(anchor["prefix"]))
                or (bool(anchor.get("suffix")) and j < len(sentences)
                    and normalized(sentences[j]["text"]) == normalized(anchor["suffix"]))
            )]
        if len(matches) == 1:
            i, j = matches[0]
            found = sentences[i:j]
    if not found:
        return {"cut": cut["id"], "orphaned": True}
    part = anchor.get("part_id")
    if part is not None and not any(p["id"] == part for s in found for p in s.get("parts", [])):
        return {"cut": cut["id"], "orphaned": True}
    return {"cut": cut["id"], "sentence_ids": [s["id"] for s in found],
            "start": found[0]["start"], "end": found[-1]["end"], "part_id": part,
            "orphaned": False}


def documents(payload: object) -> list[Note]:
    """Accept ArtifactData list's documents, or its extracted array of id/data rows."""
    if isinstance(payload, dict):
        if payload.get("next_cursor") or payload.get("has_more"):
            raise ValueError("notes: fetch all ArtifactData pages before importing")
        payload = payload.get("documents", payload.get(
            "items", payload.get("entries", payload.get("notes"))
        ))
    if not isinstance(payload, list):
        raise ValueError("notes: expected a list or {documents: [{id, data}]}")
    rows: list[Note] = []
    for item in payload:
        if not isinstance(item, dict):
            raise ValueError("notes: each document must be an object")
        body = dict(item.get("data", item))
        ident = item.get("id", item.get("path", body.get("id", ""))).split("/")[-1]
        if not re.fullmatch(r"[A-Za-z0-9_~-]+", ident):
            raise ValueError("notes: missing or invalid document id")
        body["id"] = ident
        if body.get("schema", 1) != 1:
            raise ValueError("notes: unsupported schema")
        rows.append(cast(Note, body))
    return rows


def default_ledger() -> Path:
    """Return the global append-only `eval-verdicts.jsonl` path."""
    override = os.environ.get("VISUALLY_EXPLAIN_EVAL_LEDGER", "").strip()
    return Path(override) if override else DEFAULT_LEDGER


def _git_sha(repo_dir: Path = ROOT) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_dir), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except OSError:
        pass
    return "unknown"


def _norm_send_verdict(text: str) -> str | None:
    low = normalized(text)
    if low in ("send", "i would send it"):
        return "send"
    if low in ("no_send", "no-send", "i would not send it"):
        return "no_send"
    return None


def _norm_ab_vote(text: str) -> str | None:
    low = normalized(text)
    if low in ("better", "same", "worse"):
        return low
    return None


def _norm_audit_verdict(text: str) -> str | None:
    low = normalized(text)
    if low in ("real catch", "real_catch", "real"):
        return "real_catch"
    if low in ("minor nit", "minor_nit", "nit"):
        return "minor_nit"
    if low in ("false alarm", "false_alarm", "false"):
        return "false_alarm"
    return None


def verdict_ledger_row(
    folder: Path,
    cut_id: int,
    notes: Sequence[Note],
    *,
    git_sha: str | None = None,
    timestamp: str | None = None,
) -> dict[str, object]:
    """Summarize imported review notes into one `eval-verdicts.jsonl` row."""
    send_verdict: str | None = None
    ab_vs_prev: str | None = None
    fix_count = 0
    term_set: set[str] = set()
    director_audit: list[dict[str, str | float | None]] = []

    for item in notes:
        if item.get("type") == "round":
            continue
        intent = item.get("intent", "fix")
        text = item.get("text", "")
        if intent == "verdict":
            parsed_v = _norm_send_verdict(text)
            if parsed_v is not None:
                send_verdict = parsed_v
        elif intent == "ab":
            parsed_ab = _norm_ab_vote(text)
            if parsed_ab is not None:
                ab_vs_prev = parsed_ab
        elif intent == "director_audit":
            parsed_au = _norm_audit_verdict(text)
            if parsed_au is not None:
                anchor = item.get("anchor", {})
                start_val = anchor.get("start")
                director_audit.append({
                    "id": item.get("id", ""),
                    "verdict": parsed_au,
                    "quote": anchor.get("quote", ""),
                    "start": float(start_val) if isinstance(start_val, (int, float)) else None,
                })
        else:
            if intent == "fix":
                fix_count += 1
            for tid in item.get("term_ids", []):
                if tid:
                    term_set.add(tid)

    return {
        "film": folder.resolve().name,
        "cut": cut_id,
        "git_sha": git_sha if git_sha is not None else _git_sha(),
        "send_verdict": send_verdict,
        "ab_vs_prev": ab_vs_prev,
        "fix_count": fix_count,
        "term_ids": sorted(term_set),
        "director_audit": director_audit,
        "timestamp": timestamp if timestamp is not None else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _ledger_fingerprint(row: dict[str, object]) -> str:
    stable = {k: row.get(k) for k in ("film", "cut", "send_verdict", "ab_vs_prev", "fix_count", "term_ids", "director_audit")}
    return json.dumps(stable, sort_keys=True, ensure_ascii=False)


def append_verdict_ledger(ledger_path: Path, row: dict[str, object]) -> bool:
    """Append `row` to `eval-verdicts.jsonl` unless the latest entry for this film+cut is identical."""
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    new_fp = _ledger_fingerprint(row)
    if ledger_path.is_file():
        last_for_key: dict[str, object] | None = None
        for line in ledger_path.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                parsed: object = json.loads(stripped)
            except ValueError:
                continue
            if isinstance(parsed, dict) and parsed.get("film") == row["film"] and parsed.get("cut") == row["cut"]:
                last_for_key = {str(k): v for k, v in parsed.items()}
        if last_for_key is not None and _ledger_fingerprint(last_for_key) == new_fp:
            return False
    with ledger_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return True


def import_notes(folder: Path, path: Path, *, ledger: Path | None = None) -> Path:
    """Idempotent record and prose append; markers recover a crash between the two files."""
    check_tree(folder, folder)
    timeline = cast(Timeline, json.loads((folder / "review" / "timeline.json").read_text()))
    cut = next(c for c in timeline["cuts"] if c["id"] == timeline["current"])
    vocab = glossary()
    aliases = term_aliases(vocab)
    terms = {e["id"]: e["term"].replace("_", " ") for e in vocab["entries"]}
    target = folder / "final" / "his-notes.json"
    previous: Notes = (cast(Notes, json.loads(target.read_text())) if target.exists()
                       else {"schema": 1, "notes": []})
    notes = {n["id"]: n for n in previous["notes"]}
    # Exports may live outside the film; validate against their own explicit input root.
    export_root = path if path.is_dir() else path.parent
    check_tree(export_root, path)
    if path.is_dir():
        note_dir = path / "notes" if (path / "notes").is_dir() else path
        incoming_notes = []
        for file in sorted(note_dir.glob("*.json")):
            body = json.loads(file.read_text())
            incoming_notes.extend(documents([{"id": file.stem, "data": body}]))
    else:
        incoming_notes = documents(json.loads(path.read_text()))
    for incoming in incoming_notes:
        ident = incoming["id"]
        existing = notes.get(ident, {})
        status = existing.get("status", "open")
        proposed = incoming.get("status", "open")
        allowed = {"open": {"open", "taken", "done", "declined"},
                   "taken": {"taken", "done", "declined"},
                   "done": {"done"}, "declined": {"declined"}}
        if not existing or proposed in allowed.get(status, set()):
            status = proposed
        if status not in ("open", "taken", "done", "declined"):
            raise ValueError("notes: invalid status")
        if status == "done" and not bool((incoming.get("reply") or existing.get("reply"))):
            raise ValueError("notes: done needs a reply")
        if status == "declined" and not bool((incoming.get("reason") or existing.get("reason"))):
            raise ValueError("notes: declined needs a reason")
        note: Note = {**incoming, "status": status}
        for field in ("reply", "reason"):
            if field in existing and incoming.get(field) in (None, ""):
                note[field] = existing[field]
        note["term_ids"] = [aliases.get(normalized(t), t)
                            for t in note.get("term_ids", [])]
        notes[ident] = note
    # Omitted records remain untouched, including after a Markdown-only crash.
    for ident in dict.fromkeys(n["id"] for n in incoming_notes):
        note = notes[ident]
        if note["status"] == "open":
            source = next((c for c in timeline["cuts"]
                           if c["id"] == note.get("anchor", {}).get("cut")), None)
            note["placement"] = reanchor(note, cut, source)
        if note.get("type") == "round" or note.get("intent") in ("ab", "director_audit"):
            continue
        content = {key: note.get(key) for key in ("text", "term_ids", "scope", "intent", "anchor")}
        digest = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:12]
        marker = f"<!-- artifact-note:{note['id']}:{digest} -->"
        prose_path = folder / "his-notes.md"
        prose = prose_path.read_text() if prose_path.exists() else ""
        markers = re.findall(r"^<!-- artifact-note:([A-Za-z0-9_~-]+)(?::([a-f0-9]+))? -->$",
                             prose, re.MULTILINE)
        versions = [value for ident, value in markers if ident == note["id"]]
        if versions and versions[-1] == digest:
            continue
        changed = bool(versions)
        anchor = note.get("anchor", {})
        label = ", ".join(terms.get(t, t) for t in note.get("term_ids", []))
        text = (f"{note.get('intent', 'fix').capitalize()}: {note.get('scope', 'sentence')}"
                f"; cut {anchor.get('cut', '?')}; {anchor.get('quote', '')}"
                f"; part {anchor.get('part_id') or 'whole frame'}\n"
                f"Terms: {label or 'none'}.\n{note.get('text', '')}")
        text = text.replace("<!--", "&lt;!--")
        if changed:
            text = "Changed note (replaces the earlier note with the same mark):\n" + text
        text += "\n" + marker
        append_his_note(folder, text, datetime.now(timezone.utc).date().isoformat())
    all_notes = list(notes.values())
    write_json(target, {"schema": 1, "notes": all_notes})
    effective_ledger = ledger
    if effective_ledger is None and os.environ.get("VISUALLY_EXPLAIN_EVAL_LEDGER", "").strip():
        effective_ledger = default_ledger()
    if effective_ledger is not None:
        append_verdict_ledger(effective_ledger, verdict_ledger_row(folder, cut["id"], all_notes))
    return target


def main(argv: list[str] | None = None) -> None:
    """Dispatch independently of make.py."""
    parser = argparse.ArgumentParser(prog="film")
    commands = parser.add_subparsers(dest="command", required=True)
    review = commands.add_parser("review")
    review.add_argument("folder", type=Path)
    review.add_argument("--cut", type=int)
    review.add_argument(
        "--with-director-audit",
        action="store_true",
        help="Include up to 5 unmatched director notes revealed only after 'Done for now'.",
    )
    notes = commands.add_parser("notes").add_subparsers(dest="action", required=True)
    imp = notes.add_parser("import")
    imp.add_argument("folder", type=Path)
    imp.add_argument("json", type=Path)
    imp.add_argument(
        "--ledger",
        type=Path,
        default=None,
        help="Append-only eval-verdicts.jsonl path (default: ~/.local/state/visually-explain/eval-verdicts.jsonl).",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "review":
            result = build(args.folder, args.cut, with_director_audit=args.with_director_audit)
        else:
            ledger_path = args.ledger if args.ledger is not None else default_ledger()
            result = import_notes(args.folder, args.json, ledger=ledger_path)
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from None
    print(result)


if __name__ == "__main__":
    main()
