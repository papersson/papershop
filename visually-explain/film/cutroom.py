"""Cutroom: darkroom dailies review, diffing, and decision web app for `visually-explain`.

Architecture: functional core (typed domain models, shoot discovery across standalone Python,
sketch/final, and standard DSL folders, SRT/timeline parsing into half-open intervals, change
diffing, and deterministic `his-notes.md` derivation) wrapped in a thin imperative shell
(atomic file persistence with optimistic concurrency, ffmpeg/numpy frame compositing, threaded
HTTP server with `206 Partial Content` Range streaming, static export, and CLI subcommands).
"""
from __future__ import annotations

import argparse
import base64
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import difflib
from email.utils import formatdate
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import mimetypes
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
import zipfile
import zlib
from typing import Literal, TypeAlias, override

import numpy as np
import numpy.typing as npt

from . import cutroom_rpc

PACKAGE_ROOT: Path = Path(__file__).resolve().parent.parent
FONTS_DIR: Path = Path(__file__).resolve().parent / "fonts"
APP_ICONS_DIR: Path = Path(__file__).resolve().parent / "app-icons"
HTML_PATH: Path = Path(__file__).resolve().parent / "cutroom.html"

RoundStatus: TypeAlias = Literal[
    "agent_editing",
    "needs_review",
    "feedback_ready",
    "on_hold",
    "approved",
]

ShootShape: TypeAlias = Literal["standalone", "sketch_final", "dsl", "minimal"]
DiffKind: TypeAlias = Literal["added", "changed", "retimed"]
DecisionSource: TypeAlias = Literal["agent", "sketches"]

VALID_STATUSES: tuple[RoundStatus, ...] = (
    "agent_editing",
    "needs_review",
    "feedback_ready",
    "on_hold",
    "approved",
)

STATUS_LABELS: dict[RoundStatus, str] = {
    "agent_editing": "Agent editing",
    "needs_review": "Needs review",
    "feedback_ready": "Feedback ready",
    "on_hold": "On hold",
    "approved": "Approved",
}

STATUS_SORT_ORDER: dict[RoundStatus, int] = {
    "needs_review": 0,
    "feedback_ready": 1,
    "agent_editing": 2,
    "on_hold": 3,
    "approved": 4,
}

SKIP_FLEET_DIRS: frozenset[str] = frozenset({
    "__pycache__",
    ".git",
    ".cache",
    "audits",
    "evals",
    "evals-research",
    "figures-probe",
    "status-probe",
    "walkthrough-probe",
    "cutroom-ref",
})

MEDIA_TIMEOUT_S: int = 90
MAX_BODY_BYTES: int = 24 * 1024 * 1024
HEX_COLOR_RE: re.Pattern[str] = re.compile(r"^#[0-9a-fA-F]{6}$")
ROUND_DIR_RE: re.Pattern[str] = re.compile(r"^round([1-9]\d*)$")
VERSION_FILE_RE: re.Pattern[str] = re.compile(r"^v([1-9]\d*)(?:[_-].*)?\.mp4$", re.IGNORECASE)
SRT_TIME_RE: re.Pattern[str] = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)
SKETCH_HEADING_RE: re.Pattern[str] = re.compile(r"^##\s+Sketch\s+([a-zA-Z0-9_-]+)\s*$", re.IGNORECASE)


class CutroomError(Exception):
    """Domain error with an HTTP status code."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


class RevisionConflictError(CutroomError):
    """Raised when optimistic concurrency check detects a newer state on disk."""

    def __init__(self, expected: int, actual: int) -> None:
        super().__init__(
            f"State changed on disk (expected revision {expected}, actual {actual}); refresh to sync.",
            status=409,
        )
        self.expected = expected
        self.actual = actual


# ---------------------------------------------------------------------------
# Typed Domain Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FreehandStroke:
    kind: Literal["freehand"]
    color: str
    width: float
    points: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class BoxRegion:
    kind: Literal["box"]
    color: str
    width: float
    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class LineShape:
    kind: Literal["line"]
    color: str
    width: float
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass(frozen=True)
class ArrowShape:
    kind: Literal["arrow"]
    color: str
    width: float
    x1: float
    y1: float
    x2: float
    y2: float


AnnotationShape: TypeAlias = FreehandStroke | BoxRegion | LineShape | ArrowShape


@dataclass(frozen=True)
class NoteReply:
    id: str
    author: str
    body: str
    created_at: str


@dataclass(frozen=True)
class ReviewNote:
    id: str
    version: int
    time_s: float
    end_s: float | None
    quote: str
    body: str
    author: str
    shapes: tuple[AnnotationShape, ...]
    drawing_path: str | None
    resolved: bool
    replies: tuple[NoteReply, ...]
    created_at: str


@dataclass(frozen=True)
class DecisionOption:
    id: str
    label: str
    summary: str
    clip_path: str
    duration_s: float | None
    recommended: bool


@dataclass(frozen=True)
class DecisionCard:
    id: str
    title: str
    question: str
    options: tuple[DecisionOption, ...]
    allow_merge: bool
    picked: tuple[str, ...]
    guidance: str
    source: DecisionSource
    created_at: str


@dataclass(frozen=True)
class CutroomState:
    schema: int
    revision: int
    status: RoundStatus
    active_version: int
    notes: tuple[ReviewNote, ...]
    decisions: tuple[DecisionCard, ...]
    updated_at: str
    last_handoff_at: str | None
    handoff_count: int


@dataclass(frozen=True)
class VideoMeta:
    duration_s: float
    width: int
    height: int
    fps: float
    codec: str
    size_bytes: int


@dataclass(frozen=True)
class FilmVersion:
    version: int
    label: str
    rel_path: str
    abs_path: Path
    duration_s: float
    width: int
    height: int
    fps: float
    codec: str
    size_bytes: int
    mtime: float
    transcript_path: Path | None


@dataclass(frozen=True)
class TranscriptChapter:
    id: str
    title: str
    start_s: float
    end_s: float


@dataclass(frozen=True)
class TranscriptCue:
    id: str
    index: int
    chapter_id: str
    start_s: float
    end_s: float
    text: str


@dataclass(frozen=True)
class DiffSpan:
    id: str
    start_s: float
    end_s: float
    kind: DiffKind
    summary: str


@dataclass(frozen=True)
class DeliveryAsset:
    kind: str
    label: str
    detail: str
    rel_path: str
    url: str
    size_bytes: int


@dataclass(frozen=True)
class DiscoveredFilm:
    slug: str
    title: str
    root: Path
    shape: ShootShape
    versions: tuple[FilmVersion, ...]
    srt_path: Path | None
    walkthrough_path: Path | None
    styleframes: tuple[Path, ...]


# ---------------------------------------------------------------------------
# Helpers: Time, Parsing, Normalization (Parse, Don't Validate)
# ---------------------------------------------------------------------------


def now_iso() -> str:
    """Return current UTC instant as ISO-8601 string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def format_timecode(seconds: float) -> str:
    """Format seconds as tabular `MM:SS.ff` (centiseconds)."""
    clamped = max(0.0, float(seconds))
    total_cs = int(round(clamped * 100.0))
    cs = total_cs % 100
    total_s = total_cs // 100
    mins = total_s // 60
    secs = total_s % 60
    return f"{mins:02d}:{secs:02d}.{cs:02d}"


def format_duration_short(seconds: float) -> str:
    """Format duration cleanly as `M:SS` or `H:MM:SS`."""
    total_s = max(0, int(round(seconds)))
    hours, rem = divmod(total_s, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def _clamp01(value: float) -> float:
    if math.isnan(value) or math.isinf(value):
        return 0.0
    return max(0.0, min(1.0, value))


def _sanitize_color(raw: object, default: str = "#F59E0B") -> str:
    if isinstance(raw, str) and HEX_COLOR_RE.match(raw.strip()):
        return raw.strip().upper()
    return default


def _as_dict(raw: object, ctx: str) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise CutroomError(f"{ctx}: expected JSON object")
    out: dict[str, object] = {}
    for k, v in raw.items():
        if not isinstance(k, str):
            raise CutroomError(f"{ctx}: expected string keys")
        out[k] = v
    return out


def _as_list(raw: object, ctx: str) -> list[object]:
    if not isinstance(raw, list):
        raise CutroomError(f"{ctx}: expected JSON array")
    return list(raw)


def _as_str(raw: object, ctx: str, *, allow_empty: bool = True) -> str:
    if not isinstance(raw, str):
        raise CutroomError(f"{ctx}: expected string")
    if not allow_empty and not raw.strip():
        raise CutroomError(f"{ctx}: must not be empty")
    return raw


def _as_float(raw: object, ctx: str) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise CutroomError(f"{ctx}: expected number")
    val = float(raw)
    if math.isnan(val) or math.isinf(val):
        raise CutroomError(f"{ctx}: number must be finite")
    return val


def _as_int(raw: object, ctx: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise CutroomError(f"{ctx}: expected integer")
    return raw


def _as_bool(raw: object, ctx: str) -> bool:
    if not isinstance(raw, bool):
        raise CutroomError(f"{ctx}: expected boolean")
    return raw


def parse_status(raw: object, ctx: str = "status") -> RoundStatus:
    text = _as_str(raw, ctx, allow_empty=False).strip().lower()
    if text == "agent_editing":
        return "agent_editing"
    if text == "needs_review":
        return "needs_review"
    if text == "feedback_ready":
        return "feedback_ready"
    if text == "on_hold":
        return "on_hold"
    if text == "approved":
        return "approved"
    raise CutroomError(f"{ctx}: unknown status {text!r}; expected one of {', '.join(VALID_STATUSES)}")


def parse_shape(raw: object, ctx: str = "shape") -> AnnotationShape:
    obj = _as_dict(raw, ctx)
    kind = _as_str(obj.get("kind"), f"{ctx}.kind", allow_empty=False)
    color = _sanitize_color(obj.get("color"))
    width_raw = obj.get("width", 0.005)
    width = max(0.001, min(0.05, _as_float(width_raw, f"{ctx}.width")))
    if kind == "freehand":
        pts_raw = _as_list(obj.get("points"), f"{ctx}.points")
        if len(pts_raw) < 2:
            raise CutroomError(f"{ctx}.points: freehand stroke needs at least 2 points")
        points: list[tuple[float, float]] = []
        for idx, pt in enumerate(pts_raw[:2000]):
            pair = _as_list(pt, f"{ctx}.points[{idx}]")
            if len(pair) < 2:
                raise CutroomError(f"{ctx}.points[{idx}]: expected [x, y]")
            px = _clamp01(_as_float(pair[0], f"{ctx}.points[{idx}][0]"))
            py = _clamp01(_as_float(pair[1], f"{ctx}.points[{idx}][1]"))
            points.append((px, py))
        return FreehandStroke(kind="freehand", color=color, width=width, points=tuple(points))
    if kind == "box":
        x = _clamp01(_as_float(obj.get("x"), f"{ctx}.x"))
        y = _clamp01(_as_float(obj.get("y"), f"{ctx}.y"))
        w = _clamp01(_as_float(obj.get("w"), f"{ctx}.w"))
        h = _clamp01(_as_float(obj.get("h"), f"{ctx}.h"))
        if w <= 0.001 or h <= 0.001:
            raise CutroomError(f"{ctx}: box width and height must be positive")
        return BoxRegion(kind="box", color=color, width=width, x=x, y=y, w=min(w, 1.0 - x), h=min(h, 1.0 - y))
    if kind in ("line", "arrow"):
        x1 = _clamp01(_as_float(obj.get("x1"), f"{ctx}.x1"))
        y1 = _clamp01(_as_float(obj.get("y1"), f"{ctx}.y1"))
        x2 = _clamp01(_as_float(obj.get("x2"), f"{ctx}.x2"))
        y2 = _clamp01(_as_float(obj.get("y2"), f"{ctx}.y2"))
        if math.hypot(x2 - x1, y2 - y1) <= 0.002:
            raise CutroomError(f"{ctx}: {kind} length must be positive")
        if kind == "arrow":
            return ArrowShape(kind="arrow", color=color, width=width, x1=x1, y1=y1, x2=x2, y2=y2)
        return LineShape(kind="line", color=color, width=width, x1=x1, y1=y1, x2=x2, y2=y2)
    raise CutroomError(f"{ctx}.kind: unsupported shape kind {kind!r}")


def shape_to_dict(shape: AnnotationShape) -> dict[str, object]:
    if isinstance(shape, FreehandStroke):
        return {
            "kind": "freehand",
            "color": shape.color,
            "width": round(shape.width, 5),
            "points": [[round(x, 5), round(y, 5)] for x, y in shape.points],
        }
    if isinstance(shape, BoxRegion):
        return {
            "kind": "box",
            "color": shape.color,
            "width": round(shape.width, 5),
            "x": round(shape.x, 5),
            "y": round(shape.y, 5),
            "w": round(shape.w, 5),
            "h": round(shape.h, 5),
        }
    return {
        "kind": shape.kind,
        "color": shape.color,
        "width": round(shape.width, 5),
        "x1": round(shape.x1, 5),
        "y1": round(shape.y1, 5),
        "x2": round(shape.x2, 5),
        "y2": round(shape.y2, 5),
    }


def parse_reply(raw: object, ctx: str = "reply") -> NoteReply:
    obj = _as_dict(raw, ctx)
    return NoteReply(
        id=_as_str(obj.get("id"), f"{ctx}.id", allow_empty=False),
        author=_as_str(obj.get("author", "Patrik"), f"{ctx}.author"),
        body=_as_str(obj.get("body"), f"{ctx}.body", allow_empty=False),
        created_at=_as_str(obj.get("created_at", now_iso()), f"{ctx}.created_at"),
    )


def reply_to_dict(reply: NoteReply) -> dict[str, object]:
    return {
        "id": reply.id,
        "author": reply.author,
        "body": reply.body,
        "created_at": reply.created_at,
    }


def parse_note(raw: object, ctx: str = "note") -> ReviewNote:
    obj = _as_dict(raw, ctx)
    end_raw = obj.get("end_s")
    end_s = None if end_raw is None else max(0.0, _as_float(end_raw, f"{ctx}.end_s"))
    shapes_raw = _as_list(obj.get("shapes", []), f"{ctx}.shapes")
    shapes = tuple(parse_shape(item, f"{ctx}.shapes[{i}]") for i, item in enumerate(shapes_raw))
    replies_raw = _as_list(obj.get("replies", []), f"{ctx}.replies")
    replies = tuple(parse_reply(item, f"{ctx}.replies[{i}]") for i, item in enumerate(replies_raw))
    dp_raw = obj.get("drawing_path")
    drawing_path = None if dp_raw is None else _as_str(dp_raw, f"{ctx}.drawing_path")
    return ReviewNote(
        id=_as_str(obj.get("id"), f"{ctx}.id", allow_empty=False),
        version=max(1, _as_int(obj.get("version", 1), f"{ctx}.version")),
        time_s=max(0.0, _as_float(obj.get("time_s", 0.0), f"{ctx}.time_s")),
        end_s=end_s,
        quote=_as_str(obj.get("quote", ""), f"{ctx}.quote"),
        body=_as_str(obj.get("body", ""), f"{ctx}.body"),
        author=_as_str(obj.get("author", "Patrik"), f"{ctx}.author"),
        shapes=shapes,
        drawing_path=drawing_path,
        resolved=_as_bool(obj.get("resolved", False), f"{ctx}.resolved"),
        replies=replies,
        created_at=_as_str(obj.get("created_at", now_iso()), f"{ctx}.created_at"),
    )


def note_to_dict(note: ReviewNote, slug: str | None = None) -> dict[str, object]:
    drawing_url: str | None = None
    if note.drawing_path is not None and note.drawing_path != "":
        if slug is not None:
            drawing_url = f"/media/{urllib.parse.quote(slug)}/{urllib.parse.quote(note.drawing_path)}"
        else:
            drawing_url = note.drawing_path
    return {
        "id": note.id,
        "version": note.version,
        "time_s": round(note.time_s, 3),
        "end_s": None if note.end_s is None else round(note.end_s, 3),
        "quote": note.quote,
        "body": note.body,
        "author": note.author,
        "shapes": [shape_to_dict(s) for s in note.shapes],
        "drawing_path": note.drawing_path,
        "drawing_url": drawing_url,
        "resolved": note.resolved,
        "replies": [reply_to_dict(r) for r in note.replies],
        "created_at": note.created_at,
    }


def parse_decision_option(raw: object, ctx: str = "option") -> DecisionOption:
    obj = _as_dict(raw, ctx)
    dur_raw = obj.get("duration_s")
    duration_s = None if dur_raw is None else max(0.0, _as_float(dur_raw, f"{ctx}.duration_s"))
    return DecisionOption(
        id=_as_str(obj.get("id"), f"{ctx}.id", allow_empty=False),
        label=_as_str(obj.get("label"), f"{ctx}.label", allow_empty=False),
        summary=_as_str(obj.get("summary", ""), f"{ctx}.summary"),
        clip_path=_as_str(obj.get("clip_path", ""), f"{ctx}.clip_path"),
        duration_s=duration_s,
        recommended=_as_bool(obj.get("recommended", False), f"{ctx}.recommended"),
    )


def parse_decision(raw: object, ctx: str = "decision") -> DecisionCard:
    obj = _as_dict(raw, ctx)
    opts_raw = _as_list(obj.get("options", []), f"{ctx}.options")
    options = tuple(parse_decision_option(o, f"{ctx}.options[{i}]") for i, o in enumerate(opts_raw))
    picked_raw = _as_list(obj.get("picked", []), f"{ctx}.picked")
    picked = tuple(_as_str(p, f"{ctx}.picked[{i}]", allow_empty=False) for i, p in enumerate(picked_raw))
    src_raw = _as_str(obj.get("source", "agent"), f"{ctx}.source")
    source: DecisionSource = "sketches" if src_raw == "sketches" else "agent"
    return DecisionCard(
        id=_as_str(obj.get("id"), f"{ctx}.id", allow_empty=False),
        title=_as_str(obj.get("title"), f"{ctx}.title", allow_empty=False),
        question=_as_str(obj.get("question", ""), f"{ctx}.question"),
        options=options,
        allow_merge=_as_bool(obj.get("allow_merge", True), f"{ctx}.allow_merge"),
        picked=picked,
        guidance=_as_str(obj.get("guidance", ""), f"{ctx}.guidance"),
        source=source,
        created_at=_as_str(obj.get("created_at", now_iso()), f"{ctx}.created_at"),
    )


def decision_to_dict(card: DecisionCard, slug: str | None = None) -> dict[str, object]:
    opts: list[dict[str, object]] = []
    for opt in card.options:
        clip_url = ""
        if opt.clip_path:
            if slug is not None:
                clip_url = f"/media/{urllib.parse.quote(slug)}/{urllib.parse.quote(opt.clip_path)}"
            else:
                clip_url = opt.clip_path
        opts.append({
            "id": opt.id,
            "label": opt.label,
            "summary": opt.summary,
            "clip_path": opt.clip_path,
            "clip_url": clip_url,
            "duration_s": None if opt.duration_s is None else round(opt.duration_s, 3),
            "recommended": opt.recommended,
        })
    return {
        "id": card.id,
        "title": card.title,
        "question": card.question,
        "options": opts,
        "allow_merge": card.allow_merge,
        "picked": list(card.picked),
        "guidance": card.guidance,
        "source": card.source,
        "created_at": card.created_at,
    }


def parse_state(raw: object, default_version: int = 1) -> CutroomState:
    obj = _as_dict(raw, "state")
    notes_raw = _as_list(obj.get("notes", []), "state.notes")
    decisions_raw = _as_list(obj.get("decisions", []), "state.decisions")
    handoff_raw = obj.get("last_handoff_at")
    last_handoff = None if handoff_raw is None else _as_str(handoff_raw, "state.last_handoff_at")
    return CutroomState(
        schema=_as_int(obj.get("schema", 1), "state.schema"),
        revision=max(0, _as_int(obj.get("revision", 0), "state.revision")),
        status=parse_status(obj.get("status", "needs_review"), "state.status"),
        active_version=max(1, _as_int(obj.get("active_version", default_version), "state.active_version")),
        notes=tuple(parse_note(n, f"state.notes[{i}]") for i, n in enumerate(notes_raw)),
        decisions=tuple(parse_decision(d, f"state.decisions[{i}]") for i, d in enumerate(decisions_raw)),
        updated_at=_as_str(obj.get("updated_at", now_iso()), "state.updated_at"),
        last_handoff_at=last_handoff,
        handoff_count=max(0, _as_int(obj.get("handoff_count", 0), "state.handoff_count")),
    )


def state_to_dict(state: CutroomState, slug: str | None = None) -> dict[str, object]:
    return {
        "schema": state.schema,
        "revision": state.revision,
        "status": state.status,
        "status_label": STATUS_LABELS[state.status],
        "active_version": state.active_version,
        "notes": [note_to_dict(n, slug) for n in sorted(state.notes, key=lambda x: (x.time_s, x.created_at))],
        "decisions": [decision_to_dict(d, slug) for d in state.decisions],
        "updated_at": state.updated_at,
        "last_handoff_at": state.last_handoff_at,
        "handoff_count": state.handoff_count,
    }


# ---------------------------------------------------------------------------
# Pure Transcript & Metadata Parsers (Half-Open Intervals [start_s, end_s))
# ---------------------------------------------------------------------------


def parse_srt(text: str) -> tuple[TranscriptCue, ...]:
    """Parse SubRip `.srt` captions into half-open `[start_s, end_s)` cues."""
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    cues: list[TranscriptCue] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        time_idx = -1
        match: re.Match[str] | None = None
        for idx, line in enumerate(lines[:2]):
            m = SRT_TIME_RE.search(line)
            if m is not None:
                time_idx = idx
                match = m
                break
        if match is None:
            continue
        sh, sm, ss, sms, eh, em, es, ems = (int(g) for g in match.groups())
        start_s = sh * 3600.0 + sm * 60.0 + ss + sms / 1000.0
        end_s = eh * 3600.0 + em * 60.0 + es + ems / 1000.0
        if end_s <= start_s:
            end_s = start_s + 0.1
        body = " ".join(lines[time_idx + 1 :]).strip()
        if not body:
            continue
        cue_index = len(cues) + 1
        cues.append(
            TranscriptCue(
                id=f"srt-{cue_index}",
                index=cue_index,
                chapter_id="ch1",
                start_s=round(start_s, 3),
                end_s=round(end_s, 3),
                text=body,
            )
        )
    return tuple(cues)


def parse_transcript_json(data: dict[str, object]) -> tuple[tuple[TranscriptChapter, ...], tuple[TranscriptCue, ...]]:
    """Parse `timeline.json` (standalone) or `film.json` (DSL) into chapters and half-open cues."""
    chapters: list[TranscriptChapter] = []
    raw_chapters = data.get("chapters")
    if isinstance(raw_chapters, list):
        for idx, item in enumerate(raw_chapters):
            if not isinstance(item, dict):
                continue
            title_v = item.get("title")
            start_v = item.get("start")
            end_v = item.get("end")
            if isinstance(start_v, (int, float)) and not isinstance(start_v, bool):
                start_f = max(0.0, float(start_v))
                end_f = float(end_v) if isinstance(end_v, (int, float)) and not isinstance(end_v, bool) else start_f
                title = title_v.strip() if isinstance(title_v, str) and title_v.strip() else f"Chapter {idx + 1}"
                chapters.append(
                    TranscriptChapter(
                        id=f"ch{idx + 1}",
                        title=title,
                        start_s=round(start_f, 3),
                        end_s=round(max(end_f, start_f), 3),
                    )
                )

    cues: list[TranscriptCue] = []
    raw_sentences = data.get("sentences")
    if isinstance(raw_sentences, list):
        for idx, item in enumerate(raw_sentences):
            if not isinstance(item, dict):
                continue
            text_v = item.get("text")
            start_v = item.get("start")
            end_v = item.get("end")
            if not isinstance(text_v, str) or not text_v.strip():
                continue
            if not isinstance(start_v, (int, float)) or isinstance(start_v, bool):
                continue
            start_f = max(0.0, float(start_v))
            end_f = (
                float(end_v)
                if isinstance(end_v, (int, float)) and not isinstance(end_v, bool)
                else start_f + 1.0
            )
            if end_f <= start_f:
                end_f = start_f + 0.1
            ch_raw = item.get("chapter")
            if isinstance(ch_raw, int) and not isinstance(ch_raw, bool):
                chapter_id = f"ch{ch_raw + 1}"
            elif isinstance(ch_raw, str) and ch_raw.strip():
                chapter_id = ch_raw.strip()
            else:
                chapter_id = "ch1"
            raw_id = item.get("id")
            cue_id = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else f"s{idx + 1}"
            cues.append(
                TranscriptCue(
                    id=cue_id,
                    index=len(cues) + 1,
                    chapter_id=chapter_id,
                    start_s=round(start_f, 3),
                    end_s=round(end_f, 3),
                    text=text_v.strip(),
                )
            )
    if not chapters and cues:
        chapters.append(
            TranscriptChapter(
                id="ch1",
                title="Script",
                start_s=cues[0].start_s,
                end_s=cues[-1].end_s,
            )
        )
    return tuple(chapters), tuple(cues)


def parse_plan_title(plan_path: Path) -> str | None:
    """Extract `T <title>` from a DSL `plan.txt` file."""
    if not plan_path.is_file():
        return None
    try:
        for line in plan_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("T "):
                title = line[2:].strip()
                if title:
                    return title
    except OSError:
        return None
    return None


def parse_sketches_md(path: Path) -> dict[str, tuple[str, float | None]]:
    """Extract `{slot: (spine_summary, length_s)}` from `sketches.md`."""
    if not path.is_file():
        return {}
    out: dict[str, tuple[str, float | None]] = {}
    current_slot: str | None = None
    spine = ""
    length_s: float | None = None
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    for line in lines:
        m = SKETCH_HEADING_RE.match(line.strip())
        if m is not None:
            if current_slot is not None:
                out[current_slot] = (spine, length_s)
            slot_raw = m.group(1)
            assert isinstance(slot_raw, str)
            current_slot = slot_raw.lower()
            spine = ""
            length_s = None
            continue
        if current_slot is None:
            continue
        stripped = line.strip()
        if stripped.startswith("- Spine:"):
            spine = stripped.removeprefix("- Spine:").strip()
        elif stripped.startswith("- Length:"):
            raw_len = stripped.removeprefix("- Length:").strip().removesuffix("s").strip()
            try:
                length_s = float(raw_len)
            except ValueError:
                length_s = None
    if current_slot is not None:
        out[current_slot] = (spine, length_s)
    return out


def humanize_slug(slug: str) -> str:
    """Turn `ddia-dirty-reads` or `mvcc-lecture-frontier` into a clean sentence-case title."""
    acronyms = {"mvcc": "MVCC", "ddia": "DDIA", "wal": "WAL", "sql": "SQL", "ui": "UI", "3d": "3D"}
    parts = [p for p in re.split(r"[-_]+", slug.strip()) if p]
    if not parts:
        return "Untitled film"
    words: list[str] = []
    for idx, part in enumerate(parts):
        low = part.lower()
        if low in acronyms:
            words.append(acronyms[low])
        elif idx == 0:
            words.append(part.capitalize())
        else:
            words.append(low)
    return " ".join(words)


# ---------------------------------------------------------------------------
# Pure Change-Diff & Markdown Projection
# ---------------------------------------------------------------------------


def _normalize_words(text: str) -> str:
    return " ".join(m.group(0) for m in re.finditer(r"[a-z0-9]+", text.lower()))


def diff_transcript_cues(
    prev_cues: Sequence[TranscriptCue],
    curr_cues: Sequence[TranscriptCue],
) -> tuple[DiffSpan, ...]:
    """Compute changed, added, or retimed half-open spans between two transcripts."""
    if not prev_cues or not curr_cues:
        return ()
    prev_keys = [_normalize_words(c.text) for c in prev_cues]
    curr_keys = [_normalize_words(c.text) for c in curr_cues]
    matcher = difflib.SequenceMatcher(a=prev_keys, b=curr_keys, autojunk=False)
    spans: list[DiffSpan] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for pi, cj in zip(range(i1, i2), range(j1, j2), strict=True):
                p_dur = prev_cues[pi].end_s - prev_cues[pi].start_s
                c_dur = curr_cues[cj].end_s - curr_cues[cj].start_s
                delta = c_dur - p_dur
                if abs(delta) >= 0.75:
                    sign = "+" if delta > 0 else ""
                    snippet = curr_cues[cj].text[:64].rstrip()
                    spans.append(
                        DiffSpan(
                            id=f"d{len(spans) + 1}",
                            start_s=curr_cues[cj].start_s,
                            end_s=curr_cues[cj].end_s,
                            kind="retimed",
                            summary=f"{sign}{delta:.1f}s timing shift: {snippet}",
                        )
                    )
        elif tag == "insert" and j2 > j1:
            start_s = curr_cues[j1].start_s
            end_s = curr_cues[j2 - 1].end_s
            snippet = curr_cues[j1].text[:72].rstrip()
            spans.append(
                DiffSpan(
                    id=f"d{len(spans) + 1}",
                    start_s=start_s,
                    end_s=end_s,
                    kind="added",
                    summary=f"Added ({end_s - start_s:.1f}s): {snippet}",
                )
            )
        elif tag == "replace" and j2 > j1:
            start_s = curr_cues[j1].start_s
            end_s = curr_cues[j2 - 1].end_s
            snippet = curr_cues[j1].text[:72].rstrip()
            spans.append(
                DiffSpan(
                    id=f"d{len(spans) + 1}",
                    start_s=start_s,
                    end_s=end_s,
                    kind="changed",
                    summary=f"Revised: {snippet}",
                )
            )
    return tuple(spans)


def _cue_summary_for_span(start_s: float, end_s: float, cues: Sequence[TranscriptCue]) -> str | None:
    best: TranscriptCue | None = None
    best_overlap = 0.0
    for cue in cues:
        overlap = min(end_s, cue.end_s) - max(start_s, cue.start_s)
        if overlap > best_overlap:
            best_overlap = overlap
            best = cue
    if best is None:
        return None
    snippet = best.text.strip()
    return snippet if len(snippet) <= 78 else snippet[:75].rstrip() + "…"


def render_his_notes_markdown(
    film_title: str,
    state: CutroomState,
    versions: Sequence[FilmVersion],
) -> str:
    """Deterministically derive `his-notes.md` from `CutroomState` (single source of truth)."""
    date_str = state.updated_at[:10] if len(state.updated_at) >= 10 else now_iso()[:10]
    active_ver = next((v for v in versions if v.version == state.active_version), None)
    ver_label = f"v{state.active_version}" + (f" ({active_ver.rel_path})" if active_ver else "")

    lines: list[str] = [
        "# His notes",
        "",
        f"## {date_str} — {film_title} ({ver_label})",
        f"- Status: {STATUS_LABELS[state.status]}",
        f"- Round handoff: #{max(1, state.handoff_count)}",
        "",
    ]

    answered_decisions = [d for d in state.decisions if d.picked or d.guidance.strip()]
    if answered_decisions:
        lines.append("## Decisions")
        lines.append("")
        for card in answered_decisions:
            pick_str = "+".join(card.picked) if card.picked else "none"
            lines.append(f"### {card.title}")
            lines.append(f"- Pick: `{pick_str}`")
            if card.picked:
                by_id = {o.id: o for o in card.options}
                labels = [by_id[pid].label for pid in card.picked if pid in by_id]
                if labels:
                    lines.append(f"- Selected: {', '.join(labels)}")
            if card.guidance.strip():
                lines.append(f"- Guidance: {card.guidance.strip()}")
            lines.append("")

    open_notes = sorted(
        (n for n in state.notes if not n.resolved),
        key=lambda n: (n.time_s, n.created_at),
    )
    resolved_notes = sorted(
        (n for n in state.notes if n.resolved),
        key=lambda n: (n.time_s, n.created_at),
    )

    lines.append("## Frame notes")
    lines.append("")
    if not open_notes:
        lines.append("No open frame notes.")
        lines.append("")
    else:
        for idx, note in enumerate(open_notes, start=1):
            tc = format_timecode(note.time_s)
            if note.end_s is not None and note.end_s > note.time_s:
                tc = f"{tc}..{format_timecode(note.end_s)}"
            header = f"{idx}. `[{tc}]` (v{note.version}) {note.body.strip() or '(visual annotation)'}"
            lines.append(header)
            if note.quote.strip():
                lines.append(f"   - Transcript: \"{note.quote.strip()}\"")
            if note.drawing_path is not None and note.drawing_path != "":
                shape_word = "shape" if len(note.shapes) == 1 else "shapes"
                lines.append(
                    f"   - Drawing ({len(note.shapes)} {shape_word}): `{note.drawing_path}`"
                )
            for reply in note.replies:
                lines.append(f"   - Reply ({reply.author}): {reply.body.strip()}")
        lines.append("")

    if resolved_notes:
        lines.append("## Resolved")
        lines.append("")
        for note in resolved_notes:
            tc = format_timecode(note.time_s)
            lines.append(f"- [x] `[{tc}]` {note.body.strip() or '(visual annotation)'}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Imperative Shell: Safe Paths, Atomic Writes, Probing, Compositing, Diffing
# ---------------------------------------------------------------------------


def _safe_resolve(root: Path, rel_path: str) -> Path:
    """Resolve `rel_path` strictly inside `root`, refusing traversal and symlink escapes."""
    clean = rel_path.lstrip("/").replace("\\", "/")
    if not clean or ".." in Path(clean).parts:
        raise CutroomError("Invalid path", status=400)
    resolved_root = root.resolve()
    candidate = (resolved_root / clean).resolve()
    if not candidate.is_relative_to(resolved_root):
        raise CutroomError("Path resolves outside root", status=403)
    return candidate


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write bytes to a sibling temp file, fsync, and atomically replace `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


_PROBE_CACHE: dict[tuple[str, int, int], VideoMeta] = {}
_PROBE_LOCK = threading.Lock()


def probe_video(path: Path) -> VideoMeta:
    """Probe MP4 metadata via `ffprobe`, cached by `(resolved_path, mtime_ns, size)`."""
    stat = path.stat()
    key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    with _PROBE_LOCK:
        cached = _PROBE_CACHE.get(key)
        if cached is not None:
            return cached

    duration_s = 0.0
    width = 1920
    height = 1080
    fps = 30.0
    codec = "h264"
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,r_frame_rate,codec_name:format=duration",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            parsed: object = json.loads(res.stdout)
            if isinstance(parsed, dict):
                fmt = parsed.get("format")
                if isinstance(fmt, dict):
                    dur_raw = fmt.get("duration")
                    if isinstance(dur_raw, str):
                        try:
                            duration_s = max(0.0, float(dur_raw))
                        except ValueError:
                            pass
                streams = parsed.get("streams")
                if isinstance(streams, list) and streams and isinstance(streams[0], dict):
                    st0 = streams[0]
                    w_val = st0.get("width")
                    h_val = st0.get("height")
                    if isinstance(w_val, int) and w_val > 0:
                        width = w_val
                    if isinstance(h_val, int) and h_val > 0:
                        height = h_val
                    c_val = st0.get("codec_name")
                    if isinstance(c_val, str) and c_val:
                        codec = c_val
                    rate_val = st0.get("r_frame_rate")
                    if isinstance(rate_val, str) and "/" in rate_val:
                        num_s, den_s = rate_val.split("/", 1)
                        try:
                            num_f = float(num_s)
                            den_f = float(den_s)
                            if den_f > 0 and num_f > 0:
                                fps = round(num_f / den_f, 3)
                        except ValueError:
                            pass
    except (OSError, subprocess.SubprocessError, ValueError):
        pass

    meta = VideoMeta(
        duration_s=round(duration_s, 3),
        width=width,
        height=height,
        fps=fps,
        codec=codec,
        size_bytes=stat.st_size,
    )
    with _PROBE_LOCK:
        _PROBE_CACHE[key] = meta
    return meta


def _encode_png_rgb(rgb: npt.NDArray[np.uint8]) -> bytes:
    """Encode an `(H, W, 3)` uint8 RGB numpy array as a valid lossless PNG without PIL."""
    height = int(rgb.shape[0])
    width = int(rgb.shape[1])
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)  # filter type 0 (None)
        raw_rows.extend(rgb[y].tobytes())
    compressed = zlib.compress(bytes(raw_rows), level=6)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack("!I", len(payload)) + tag + payload + struct.pack("!I", crc)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", compressed)
        + chunk(b"IEND", b"")
    )


def _hex_to_rgb(color: str) -> tuple[float, float, float]:
    clean = color.lstrip("#")
    return (
        float(int(clean[0:2], 16)),
        float(int(clean[2:4], 16)),
        float(int(clean[4:6], 16)),
    )


def _draw_segment_aa(
    canvas: npt.NDArray[np.float32],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    radius: float,
    rgb: tuple[float, float, float],
) -> None:
    """Anti-aliased capsule segment rasterizer into a float32 RGB canvas."""
    h, w, _ = canvas.shape
    pad = radius + 2.0
    min_x = max(0, int(math.floor(min(x0, x1) - pad)))
    max_x = min(w - 1, int(math.ceil(max(x0, x1) + pad)))
    min_y = max(0, int(math.floor(min(y0, y1) - pad)))
    max_y = min(h - 1, int(math.ceil(max(y0, y1) + pad)))
    if min_x > max_x or min_y > max_y:
        return
    ys = np.arange(min_y, max_y + 1, dtype=np.float32)[:, None]
    xs = np.arange(min_x, max_x + 1, dtype=np.float32)[None, :]
    dx = x1 - x0
    dy = y1 - y0
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq < 1e-6:
        dist = np.hypot(xs - x0, ys - y0)
    else:
        t = np.clip(((xs - x0) * dx + (ys - y0) * dy) / seg_len_sq, 0.0, 1.0)
        proj_x = x0 + t * dx
        proj_y = y0 + t * dy
        dist = np.hypot(xs - proj_x, ys - proj_y)
    alpha = np.clip(radius + 0.75 - dist, 0.0, 1.0) * 0.96
    alpha3 = alpha[:, :, None]
    patch = canvas[min_y : max_y + 1, min_x : max_x + 1]
    color_arr = np.array(rgb, dtype=np.float32).reshape((1, 1, 3))
    canvas[min_y : max_y + 1, min_x : max_x + 1] = patch * (1.0 - alpha3) + color_arr * alpha3


def _rasterize_shapes_on_rgb(
    rgb: npt.NDArray[np.uint8],
    shapes: Sequence[AnnotationShape],
) -> npt.NDArray[np.uint8]:
    """Composite normalized vector shapes cleanly onto an RGB image."""
    h, w, _ = rgb.shape
    canvas = rgb.astype(np.float32)
    diag = math.hypot(float(w), float(h))
    for shape in shapes:
        col = _hex_to_rgb(shape.color)
        radius = max(2.0, shape.width * diag * 0.5)
        if isinstance(shape, FreehandStroke):
            pts = [(px * w, py * h) for px, py in shape.points]
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                _draw_segment_aa(canvas, ax, ay, bx, by, radius, col)
        elif isinstance(shape, BoxRegion):
            x0 = shape.x * w
            y0 = shape.y * h
            x1 = (shape.x + shape.w) * w
            y1 = (shape.y + shape.h) * h
            # Subtle translucent highlight inside box
            ix0 = max(0, int(round(x0)))
            iy0 = max(0, int(round(y0)))
            ix1 = min(w, int(round(x1)))
            iy1 = min(h, int(round(y1)))
            if ix1 > ix0 and iy1 > iy0:
                color_arr = np.array(col, dtype=np.float32).reshape((1, 1, 3))
                canvas[iy0:iy1, ix0:ix1] = canvas[iy0:iy1, ix0:ix1] * 0.92 + color_arr * 0.08
            _draw_segment_aa(canvas, x0, y0, x1, y0, radius, col)
            _draw_segment_aa(canvas, x1, y0, x1, y1, radius, col)
            _draw_segment_aa(canvas, x1, y1, x0, y1, radius, col)
            _draw_segment_aa(canvas, x0, y1, x0, y0, radius, col)
        else:
            ax = shape.x1 * w
            ay = shape.y1 * h
            bx = shape.x2 * w
            by = shape.y2 * h
            _draw_segment_aa(canvas, ax, ay, bx, by, radius, col)
            if isinstance(shape, ArrowShape):
                angle = math.atan2(by - ay, bx - ax)
                head_len = max(14.0, min(32.0, math.hypot(bx - ax, by - ay) * 0.28))
                for spread in (2.55, -2.55):
                    hx = bx + math.cos(angle + spread) * head_len
                    hy = by + math.sin(angle + spread) * head_len
                    _draw_segment_aa(canvas, bx, by, hx, hy, radius, col)
    return np.clip(canvas, 0.0, 255.0).astype(np.uint8)


def composite_annotated_frame(
    video_path: Path,
    time_s: float,
    shapes: Sequence[AnnotationShape],
    out_png: Path,
    *,
    overlay_png_bytes: bytes | None = None,
) -> Path:
    """Extract frame at `time_s` and composite annotations into `out_png` atomically."""
    meta = probe_video(video_path)
    seek_s = max(0.0, min(time_s, max(0.0, meta.duration_s - 0.04))) if meta.duration_s > 0 else max(0.0, time_s)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_out_name = tempfile.mkstemp(prefix=".draw-", suffix=".png", dir=str(out_png.parent))
    os.close(fd)
    tmp_out = Path(tmp_out_name)

    try:
        if overlay_png_bytes is not None and len(overlay_png_bytes) > 8:
            fd_ov, ov_name = tempfile.mkstemp(prefix=".ov-", suffix=".png", dir=str(out_png.parent))
            os.close(fd_ov)
            ov_path = Path(ov_name)
            try:
                ov_path.write_bytes(overlay_png_bytes)
                res = subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-y",
                        "-ss",
                        f"{seek_s:.3f}",
                        "-i",
                        str(video_path),
                        "-i",
                        str(ov_path),
                        "-filter_complex",
                        "[1:v][0:v]scale2ref=flags=lanczos[ov][base];[base][ov]overlay=0:0:shortest=1",
                        "-frames:v",
                        "1",
                        str(tmp_out),
                    ],
                    capture_output=True,
                    timeout=MEDIA_TIMEOUT_S,
                    check=False,
                )
                if res.returncode == 0 and tmp_out.is_file() and tmp_out.stat().st_size > 0:
                    os.replace(tmp_out, out_png)
                    return out_png
            finally:
                ov_path.unlink(missing_ok=True)

        # Pure server-side fallback (also used by API/tests without browser canvas PNG)
        target_w = min(meta.width, 1280) if meta.width > 0 else 1280
        target_h = max(2, int(round(target_w * meta.height / meta.width)) & ~1) if meta.width > 0 else 720
        raw_res = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                f"{seek_s:.3f}",
                "-i",
                str(video_path),
                "-vf",
                f"scale={target_w}:{target_h}",
                "-frames:v",
                "1",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "pipe:1",
            ],
            capture_output=True,
            timeout=MEDIA_TIMEOUT_S,
            check=False,
        )
        expected_bytes = target_w * target_h * 3
        if raw_res.returncode == 0 and len(raw_res.stdout) >= expected_bytes:
            frame = np.frombuffer(raw_res.stdout[:expected_bytes], dtype=np.uint8).reshape((target_h, target_w, 3))
        else:
            frame = np.full((target_h, target_w, 3), 18, dtype=np.uint8)
        composited = _rasterize_shapes_on_rgb(frame, shapes)
        atomic_write_bytes(out_png, _encode_png_rgb(composited))
        return out_png
    finally:
        tmp_out.unlink(missing_ok=True)


def compute_visual_diff(
    prev_version: FilmVersion,
    curr_version: FilmVersion,
    cache_path: Path,
    curr_cues: Sequence[TranscriptCue],
    prev_cues: Sequence[TranscriptCue],
) -> tuple[DiffSpan, ...]:
    """Compute cached change-diff spans between `prev_version` and `curr_version`."""
    sig = {
        "prev_path": prev_version.rel_path,
        "prev_size": prev_version.size_bytes,
        "prev_mtime": round(prev_version.mtime, 3),
        "curr_path": curr_version.rel_path,
        "curr_size": curr_version.size_bytes,
        "curr_mtime": round(curr_version.mtime, 3),
    }
    if cache_path.is_file():
        try:
            raw: object = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("sig") == sig and isinstance(raw.get("spans"), list):
                loaded: list[DiffSpan] = []
                for idx, item in enumerate(raw["spans"]):
                    if isinstance(item, dict):
                        s_v = item.get("start_s")
                        e_v = item.get("end_s")
                        k_v = item.get("kind")
                        m_v = item.get("summary")
                        if (
                            isinstance(s_v, (int, float))
                            and isinstance(e_v, (int, float))
                            and isinstance(m_v, str)
                        ):
                            kind: DiffKind = (
                                "added"
                                if k_v == "added"
                                else "retimed"
                                if k_v == "retimed"
                                else "changed"
                            )
                            loaded.append(
                                DiffSpan(
                                    id=f"d{idx + 1}",
                                    start_s=round(float(s_v), 3),
                                    end_s=round(float(e_v), 3),
                                    kind=kind,
                                    summary=m_v,
                                )
                            )
                return tuple(loaded)
        except (OSError, ValueError):
            pass

    # 1. Start with transcript diff if both sides have transcripts
    text_spans = list(diff_transcript_cues(prev_cues, curr_cues))

    # 2. Compute fast 2fps grayscale visual frame diff
    sample_fps = 2.0
    sample_w, sample_h = 160, 90
    frame_size = sample_w * sample_h
    visual_spans: list[DiffSpan] = []

    def sample_gray(path: Path) -> npt.NDArray[np.uint8] | None:
        res = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(path),
                "-vf",
                f"fps={sample_fps},scale={sample_w}:{sample_h},format=gray",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "pipe:1",
            ],
            capture_output=True,
            timeout=MEDIA_TIMEOUT_S,
            check=False,
        )
        if res.returncode != 0 or len(res.stdout) < frame_size:
            return None
        count = len(res.stdout) // frame_size
        return np.frombuffer(res.stdout[: count * frame_size], dtype=np.uint8).reshape((count, frame_size))

    prev_frames = sample_gray(prev_version.abs_path)
    curr_frames = sample_gray(curr_version.abs_path)

    if prev_frames is not None and curr_frames is not None:
        n_prev = int(prev_frames.shape[0])
        n_curr = int(curr_frames.shape[0])
        n_common = min(n_prev, n_curr)
        changed_flags: list[DiffKind | None] = []
        if n_common > 0:
            diffs = np.mean(
                np.abs(
                    curr_frames[:n_common].astype(np.float32)
                    - prev_frames[:n_common].astype(np.float32)
                ),
                axis=1,
            )
            for val in diffs:
                changed_flags.append("changed" if float(val) > 5.5 else None)
        for _ in range(n_common, n_curr):
            changed_flags.append("added")

        # Merge contiguous regions (allowing 0.5s gap bridge)
        idx = 0
        while idx < len(changed_flags):
            flag = changed_flags[idx]
            if flag is None:
                idx += 1
                continue
            start_i = idx
            kind = flag
            while idx < len(changed_flags):
                if changed_flags[idx] is not None:
                    if changed_flags[idx] == "added":
                        kind = "added"
                    idx += 1
                elif idx + 1 < len(changed_flags) and changed_flags[idx + 1] is not None:
                    idx += 1
                else:
                    break
            end_i = idx
            start_s = round(start_i / sample_fps, 3)
            end_s = round(min(curr_version.duration_s or (end_i / sample_fps), end_i / sample_fps), 3)
            if end_s <= start_s:
                end_s = round(start_s + (1.0 / sample_fps), 3)
            cue_text = _cue_summary_for_span(start_s, end_s, curr_cues)
            dur_s = end_s - start_s
            if kind == "added":
                summary = f"Added +{dur_s:.1f}s" + (
                    f": {cue_text}" if (cue_text is not None and cue_text != "") else ""
                )
            else:
                summary = f"Visual update ({dur_s:.1f}s)" + (
                    f": {cue_text}" if (cue_text is not None and cue_text != "") else ""
                )
            visual_spans.append(
                DiffSpan(
                    id=f"v{len(visual_spans) + 1}",
                    start_s=start_s,
                    end_s=end_s,
                    kind=kind,
                    summary=summary,
                )
            )

    # Combine visual spans with non-overlapping text spans
    merged: list[DiffSpan] = list(visual_spans)
    for tspan in text_spans:
        overlaps = any(
            min(tspan.end_s, v.end_s) - max(tspan.start_s, v.start_s) > 0.25 for v in merged
        )
        if not overlaps:
            merged.append(tspan)
    merged.sort(key=lambda s: (s.start_s, s.end_s))
    final_spans = tuple(
        replace(span, id=f"d{idx + 1}") for idx, span in enumerate(merged)
    )

    payload = {
        "sig": sig,
        "spans": [
            {
                "id": s.id,
                "start_s": s.start_s,
                "end_s": s.end_s,
                "kind": s.kind,
                "summary": s.summary,
            }
            for s in final_spans
        ],
    }
    try:
        atomic_write_text(cache_path, json.dumps(payload, indent=2) + "\n")
    except OSError:
        pass
    return final_spans


# ---------------------------------------------------------------------------
# Shoot Discovery Across All Three Shapes
# ---------------------------------------------------------------------------


def _find_transcript_for_dir(folder: Path) -> Path | None:
    for name in ("timeline.json", "film.json"):
        p = folder / name
        if p.is_file():
            return p
    srts = sorted(folder.glob("*.srt"))
    if srts:
        return srts[0]
    return None


def _load_transcript_from_path(path: Path | None) -> tuple[tuple[TranscriptChapter, ...], tuple[TranscriptCue, ...]]:
    if path is None or not path.is_file():
        return (), ()
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return (), ()
    if path.suffix.lower() == ".srt":
        cues = parse_srt(text)
        chapters = (
            (TranscriptChapter(id="ch1", title="Captions", start_s=cues[0].start_s, end_s=cues[-1].end_s),)
            if cues
            else ()
        )
        return chapters, cues
    try:
        parsed: object = json.loads(text)
    except ValueError:
        return (), ()
    if isinstance(parsed, dict):
        return parse_transcript_json({str(k): v for k, v in parsed.items()})
    return (), ()


def _load_best_transcript(
    film_dir: Path,
    version: FilmVersion | None,
) -> tuple[tuple[TranscriptChapter, ...], tuple[TranscriptCue, ...]]:
    candidates: list[Path] = []
    if version is not None and version.transcript_path is not None:
        candidates.append(version.transcript_path)
    if version is not None:
        v_dir = version.abs_path.parent
        for name in ("timeline.json", "film.json"):
            p = v_dir / name
            if p.is_file() and p not in candidates:
                candidates.append(p)
        for srt in sorted(v_dir.glob("*.srt")):
            if srt not in candidates:
                candidates.append(srt)
    for name in ("timeline.json", "film.json"):
        p = film_dir / name
        if p.is_file() and p not in candidates:
            candidates.append(p)
    for srt in sorted(film_dir.glob("*.srt")):
        if srt not in candidates:
            candidates.append(srt)
    for cand in candidates:
        chapters, cues = _load_transcript_from_path(cand)
        if cues:
            return chapters, cues
    return (), ()


def _primary_top_mp4(folder: Path) -> Path | None:
    mp4s = [
        p
        for p in sorted(folder.glob("*.mp4"))
        if p.is_file()
        and not re.match(r"^[abc]-(opening|turn)\.mp4$", p.name, re.IGNORECASE)
        and not re.match(r"^ch\d+\.mp4$", p.name, re.IGNORECASE)
    ]
    if not mp4s:
        return None
    non_animatic = [p for p in mp4s if p.name.lower() != "animatic.mp4"]
    pool = non_animatic if non_animatic else mp4s
    for p in pool:
        if p.name.endswith("-60fps.mp4"):
            return p
    for p in pool:
        if p.name == "film.mp4":
            return p
    return max(pool, key=lambda p: (p.stat().st_size, p.stat().st_mtime))


def _make_version(film_dir: Path, version_num: int, label: str, mp4_path: Path) -> FilmVersion:
    meta = probe_video(mp4_path)
    rel = mp4_path.resolve().relative_to(film_dir.resolve()).as_posix()
    transcript = _find_transcript_for_dir(mp4_path.parent)
    if transcript is None:
        sidecar_srt = mp4_path.with_suffix(".srt")
        if sidecar_srt.is_file():
            transcript = sidecar_srt
    return FilmVersion(
        version=version_num,
        label=label,
        rel_path=rel,
        abs_path=mp4_path.resolve(),
        duration_s=meta.duration_s,
        width=meta.width,
        height=meta.height,
        fps=meta.fps,
        codec=meta.codec,
        size_bytes=meta.size_bytes,
        mtime=mp4_path.stat().st_mtime,
        transcript_path=transcript,
    )


def discover_film_versions(film_dir: Path) -> tuple[ShootShape, tuple[FilmVersion, ...]]:
    """Discover ordered versions across standalone, sketch/final, DSL, and minimal shoots."""
    resolved_dir = film_dir.resolve()
    candidates: list[tuple[str, Path]] = []
    seen_resolved: set[Path] = set()

    def add_candidate(label: str, path: Path) -> None:
        if not path.is_file():
            return
        rp = path.resolve()
        if rp in seen_resolved:
            return
        seen_resolved.add(rp)
        candidates.append((label, rp))

    # 1. Explicit archived versions under cutroom/versions/v*.mp4
    versions_dir = resolved_dir / "cutroom" / "versions"
    if versions_dir.is_dir():
        numbered: list[tuple[int, Path]] = []
        for p in versions_dir.glob("*.mp4"):
            m = VERSION_FILE_RE.match(p.name)
            if m is not None:
                numbered.append((int(m.group(1)), p))
        for num, p in sorted(numbered, key=lambda pair: pair[0]):
            add_candidate(f"v{num}", p)

    # 2. Sketch/final multi-round layout
    final_dir = resolved_dir / "final"
    has_sketches = any((resolved_dir / f"sketch-{s}").is_dir() for s in ("a", "b", "c"))
    round_entries: list[tuple[int, Path]] = []
    if final_dir.is_dir():
        for child in final_dir.iterdir():
            if not child.is_dir():
                continue
            m = ROUND_DIR_RE.match(child.name)
            if m is not None:
                mp4 = child / "film" / "film.mp4"
                if mp4.is_file():
                    round_entries.append((int(m.group(1)), mp4))
        for rnum, mp4 in sorted(round_entries, key=lambda pair: pair[0]):
            prev_mp4 = mp4.parent.parent / "previous" / "film.mp4"
            if rnum == 1 and prev_mp4.is_file():
                add_candidate("Previous", prev_mp4)
            add_candidate(f"Round {rnum}", mp4)

    # 3. Check build/ or animatic.mp4 as earlier draft alongside standalone flagship
    animatic = resolved_dir / "animatic.mp4"
    top_mp4 = _primary_top_mp4(resolved_dir)
    if animatic.is_file() and top_mp4 is not None and animatic.resolve() != top_mp4.resolve():
        add_candidate("Animatic", animatic)

    build_dir = resolved_dir / "build"
    if build_dir.is_dir():
        for p in sorted(build_dir.glob("*.mp4"), key=lambda x: x.stat().st_mtime):
            if top_mp4 is None or p.resolve() != top_mp4.resolve():
                add_candidate(p.stem, p)

    # 4. Primary top-level MP4 (standalone flagship, DSL film.mp4, or minimal)
    if top_mp4 is not None:
        add_candidate("Latest", top_mp4)

    # 5. If only sketch-*/film/film.mp4 exist (before any final round), use the first playable sketch
    if not candidates and has_sketches:
        for slot in ("a", "b", "c"):
            sk_mp4 = resolved_dir / f"sketch-{slot}" / "film" / "film.mp4"
            if sk_mp4.is_file():
                add_candidate(f"Sketch {slot}", sk_mp4)
                break
        if not candidates:
            for slot in ("a", "b", "c"):
                for suffix in ("opening", "turn"):
                    clip = resolved_dir / f"{slot}-{suffix}.mp4"
                    if clip.is_file():
                        add_candidate(f"Sketch {slot} {suffix}", clip)
                        break
                if candidates:
                    break

    # Determine shoot shape
    if has_sketches or round_entries or (final_dir / "final.txt").is_file():
        shape: ShootShape = "sketch_final"
    elif (resolved_dir / "plan.txt").is_file() or (resolved_dir / "film.json").is_file():
        shape = "dsl"
    elif (resolved_dir / "timeline.json").is_file() or (resolved_dir / "walkthrough.html").is_file():
        shape = "standalone"
    else:
        shape = "minimal"

    versions: list[FilmVersion] = []
    for idx, (label, mp4_path) in enumerate(candidates, start=1):
        nice_label = f"v{idx}" if label in ("Latest", f"v{idx}") else f"v{idx} ({label})"
        versions.append(_make_version(resolved_dir, idx, nice_label, mp4_path))
    return shape, tuple(versions)


def _discover_styleframes(film_dir: Path) -> tuple[Path, ...]:
    candidates: list[Path] = []
    for sub in (film_dir / "styleframes", film_dir / "polish-run-01" / "final"):
        if sub.is_dir():
            imgs = sorted(
                p
                for p in sub.glob("*.png")
                if p.is_file()
                and not p.name.endswith("_sheet.png")
                and not p.name.endswith("_grayscale.png")
                and "sandbox_" not in p.name
                and "showcase" not in p.name
                and "strip_" not in p.name
            )
            if imgs:
                candidates.extend(imgs)
                break
    return tuple(candidates)


def discover_sketch_decision(film_dir: Path) -> DecisionCard | None:
    """Auto-import a 3-sketch decision card when `sketch-{a,b,c}` clips exist on disk."""
    resolved = film_dir.resolve()
    sketches_info = parse_sketches_md(resolved / "sketches.md")
    options: list[DecisionOption] = []
    for slot in ("a", "b", "c"):
        clip: Path | None = None
        for cand in (
            resolved / f"sketch-{slot}" / "film" / "film.mp4",
            resolved / f"{slot}-turn.mp4",
            resolved / f"{slot}-opening.mp4",
        ):
            if cand.is_file():
                clip = cand
                break
        if clip is None:
            continue
        rel = clip.resolve().relative_to(resolved).as_posix()
        spine, md_len = sketches_info.get(slot, ("", None))
        duration_s = md_len if md_len is not None else probe_video(clip).duration_s
        options.append(
            DecisionOption(
                id=slot,
                label=f"Sketch {slot.upper()}",
                summary=spine or f"Visual direction {slot.upper()}",
                clip_path=rel,
                duration_s=duration_s,
                recommended=(slot == "b" and len(sketches_info) >= 2),
            )
        )
    if len(options) < 2:
        return None
    return DecisionCard(
        id="sketches-direction",
        title="Visual direction from sketches",
        question="Pick one sketch to take to final, or select multiple (such as B+C) to combine elements.",
        options=tuple(options),
        allow_merge=True,
        picked=(),
        guidance="",
        source="sketches",
        created_at=now_iso(),
    )


def discover_single_film(film_dir: Path, slug: str | None = None) -> DiscoveredFilm | None:
    """Inspect one directory and return a `DiscoveredFilm` if it holds at least one video."""
    resolved = film_dir.resolve()
    if not resolved.is_dir():
        return None
    shape, versions = discover_film_versions(resolved)
    if not versions:
        return None
    film_slug = slug if slug is not None else resolved.name
    title = (
        parse_plan_title(resolved / "plan.txt")
        or parse_plan_title(versions[-1].abs_path.parent / "plan.txt")
        or humanize_slug(resolved.name)
    )
    srts = sorted(resolved.glob("*.srt"))
    srt_path = srts[0].resolve() if srts else None
    wt = resolved / "walkthrough.html"
    walkthrough_path = wt.resolve() if wt.is_file() else None
    styleframes = _discover_styleframes(resolved)
    return DiscoveredFilm(
        slug=film_slug,
        title=title,
        root=resolved,
        shape=shape,
        versions=versions,
        srt_path=srt_path,
        walkthrough_path=walkthrough_path,
        styleframes=styleframes,
    )


def discover_fleet(roots: Sequence[Path]) -> tuple[DiscoveredFilm, ...]:
    """Discover all films across one or more roots (single film dirs or fleet parent dirs)."""
    films: list[DiscoveredFilm] = []
    used_slugs: set[str] = set()

    def register(film: DiscoveredFilm) -> None:
        base_slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", film.slug).strip("-") or "film"
        slug = base_slug
        suffix = 2
        while slug in used_slugs:
            slug = f"{base_slug}-{suffix}"
            suffix += 1
        used_slugs.add(slug)
        films.append(replace(film, slug=slug))

    for raw_root in roots:
        root = raw_root.resolve()
        if not root.is_dir():
            continue
        direct = discover_single_film(root)
        if direct is not None:
            register(direct)
            continue
        for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir() or child.name.startswith(".") or child.name in SKIP_FLEET_DIRS:
                continue
            found = discover_single_film(child)
            if found is not None:
                register(found)
    return tuple(films)


# ---------------------------------------------------------------------------
# State Persistence & Thumbnail Generation
# ---------------------------------------------------------------------------


def state_file_path(film_dir: Path) -> Path:
    return film_dir / "cutroom" / "state.json"


def handoff_file_path(film_dir: Path) -> Path:
    return film_dir / "cutroom" / "handoff.json"


def hook_file_path(film_dir: Path) -> Path:
    return film_dir / "cutroom" / "hook.json"


def load_film_hook(film_dir: Path) -> str | None:
    """Read optional per-film `on_ready` shell command from `cutroom/hook.json`."""
    path = hook_file_path(film_dir)
    if not path.is_file():
        return None
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(raw, dict):
        cmd_raw: object = raw.get("cmd")
        if isinstance(cmd_raw, str):
            stripped = cmd_raw.strip()
            if stripped != "":
                return stripped
    return None


def set_film_hook(film_dir: Path, cmd: str | None) -> Path | None:
    """Register or clear the per-film agent wake-up command (`cutroom/hook.json`)."""
    path = hook_file_path(film_dir)
    if cmd is None or not cmd.strip():
        path.unlink(missing_ok=True)
        return None
    atomic_write_text(
        path,
        json.dumps({"cmd": cmd.strip(), "updated_at": now_iso()}, ensure_ascii=False, indent=2) + "\n",
    )
    return path


def _default_state(film: DiscoveredFilm) -> CutroomState:
    decisions: list[DecisionCard] = []
    sketch_card = discover_sketch_decision(film.root)
    if sketch_card is not None:
        decisions.append(sketch_card)
    latest_v = film.versions[-1].version if film.versions else 1
    return CutroomState(
        schema=1,
        revision=0,
        status="needs_review",
        active_version=latest_v,
        notes=(),
        decisions=tuple(decisions),
        updated_at=now_iso(),
        last_handoff_at=None,
        handoff_count=0,
    )


def load_state(film: DiscoveredFilm) -> CutroomState:
    """Load `cutroom/state.json`, or synthesize initial state (with auto-imported sketches)."""
    path = state_file_path(film.root)
    latest_v = film.versions[-1].version if film.versions else 1
    if not path.is_file():
        return _default_state(film)
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
        state = parse_state(raw, default_version=latest_v)
    except (OSError, ValueError, CutroomError):
        return _default_state(film)

    # Auto-import sketches decision if sketches exist on disk and not yet in state
    if not any(d.source == "sketches" for d in state.decisions):
        sketch_card = discover_sketch_decision(film.root)
        if sketch_card is not None:
            state = replace(state, decisions=(sketch_card, *state.decisions))

    # Clamp active_version to available versions
    valid_nums = {v.version for v in film.versions}
    if valid_nums and state.active_version not in valid_nums:
        state = replace(state, active_version=latest_v)
    return state


_STATE_LOCKS: dict[str, threading.Lock] = {}
_STATE_LOCKS_GUARD = threading.Lock()


def _film_lock(film_dir: Path) -> threading.Lock:
    key = str(film_dir.resolve())
    with _STATE_LOCKS_GUARD:
        lock = _STATE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _STATE_LOCKS[key] = lock
        return lock


def update_state(
    film: DiscoveredFilm,
    mutator: Callable[[CutroomState], CutroomState],
    *,
    expected_revision: int | None = None,
) -> CutroomState:
    """Atomically read-modify-write `cutroom/state.json` with optimistic concurrency check."""
    with _film_lock(film.root):
        current = load_state(film)
        if expected_revision is not None and current.revision != expected_revision:
            raise RevisionConflictError(expected_revision, current.revision)
        updated = mutator(current)
        next_state = replace(
            updated,
            revision=current.revision + 1,
            updated_at=now_iso(),
        )
        atomic_write_text(
            state_file_path(film.root),
            json.dumps(state_to_dict(next_state), ensure_ascii=False, indent=2) + "\n",
        )
        return next_state


def perform_handoff(
    film: DiscoveredFilm,
    state: CutroomState,
    *,
    on_ready_cmd: str | None = None,
) -> tuple[Path, bool]:
    """Atomically write `his-notes.md` and `cutroom/handoff.json`, running per-film & server hooks."""
    md = render_his_notes_markdown(film.title, state, film.versions)
    notes_path = film.root / "his-notes.md"
    atomic_write_text(notes_path, md)
    handoff_payload = {
        "revision": state.revision,
        "handoff_count": state.handoff_count,
        "status": state.status,
        "his_notes": "his-notes.md",
        "updated_at": state.updated_at,
    }
    atomic_write_text(
        handoff_file_path(film.root),
        json.dumps(handoff_payload, indent=2) + "\n",
    )

    commands: list[str] = []
    film_hook = load_film_hook(film.root)
    if film_hook is not None and film_hook != "":
        commands.append(film_hook)
    if on_ready_cmd is not None and on_ready_cmd != "" and on_ready_cmd not in commands:
        commands.append(on_ready_cmd)

    if commands:
        env = os.environ.copy()
        env["CUTROOM_FILM_DIR"] = str(film.root)
        env["CUTROOM_FILM_SLUG"] = film.slug
        env["CUTROOM_NOTES_PATH"] = str(notes_path)
        env["CUTROOM_STATUS"] = state.status
        log_path = film.root / "cutroom" / "hook.log"

        def _run_hooks() -> None:
            for cmd in commands:
                try:
                    res = subprocess.run(
                        ["/bin/sh", "-c", cmd],
                        cwd=str(film.root),
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=300,
                        check=False,
                    )
                    entry = (
                        f"[{now_iso()}] exit={res.returncode} cmd={cmd}\n"
                        + (f"stdout: {res.stdout.strip()}\n" if res.stdout.strip() else "")
                        + (f"stderr: {res.stderr.strip()}\n" if res.stderr.strip() else "")
                    )
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    with log_path.open("a", encoding="utf-8") as lh:
                        lh.write(entry)
                except (OSError, subprocess.SubprocessError):
                    pass

        threading.Thread(target=_run_hooks, daemon=True).start()
    return notes_path, len(commands) > 0


def ensure_thumbnail(film: DiscoveredFilm, kind: str) -> Path:
    """Return path to cached PNG thumbnail (`poster`, `hero-1`, `hero-2`, `hero-3`)."""
    thumbs_dir = film.root / "cutroom" / "thumbs"
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    safe_kind = kind if kind in ("poster", "hero-1", "hero-2", "hero-3") else "poster"
    target = thumbs_dir / f"{safe_kind}.png"

    latest = film.versions[-1]
    if target.is_file() and target.stat().st_mtime >= latest.mtime and target.stat().st_size > 0:
        return target

    # Prefer curated styleframes when present
    if film.styleframes:
        n = len(film.styleframes)
        idx_map = {
            "poster": min(n - 1, max(0, n // 4)),
            "hero-1": 0,
            "hero-2": n // 2,
            "hero-3": max(0, n - 1),
        }
        chosen = film.styleframes[idx_map[safe_kind]]
        if chosen.is_file():
            atomic_write_bytes(target, chosen.read_bytes())
            return target

    frac_map = {
        "poster": 0.22,
        "hero-1": 0.16,
        "hero-2": 0.50,
        "hero-3": 0.82,
    }
    seek_s = max(0.0, latest.duration_s * frac_map[safe_kind])
    fd, tmp_name = tempfile.mkstemp(prefix=f".{safe_kind}-", suffix=".png", dir=str(thumbs_dir))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        res = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-ss",
                f"{seek_s:.3f}",
                "-i",
                str(latest.abs_path),
                "-vf",
                "scale='min(1280,iw)':-2",
                "-frames:v",
                "1",
                str(tmp_path),
            ],
            capture_output=True,
            timeout=MEDIA_TIMEOUT_S,
            check=False,
        )
        if res.returncode == 0 and tmp_path.is_file() and tmp_path.stat().st_size > 0:
            os.replace(tmp_path, target)
            return target
    finally:
        tmp_path.unlink(missing_ok=True)

    # Fallback dark placeholder PNG if ffmpeg couldn't decode
    placeholder = np.full((360, 640, 3), 19, dtype=np.uint8)
    atomic_write_bytes(target, _encode_png_rgb(placeholder))
    return target


SPRITE_COLS: int = 10
SPRITE_ROWS: int = 5
SPRITE_CELL_W: int = 160
SPRITE_CELL_H: int = 90


def ensure_scrubber_sprite(film: DiscoveredFilm, version: FilmVersion) -> Path:
    """Generate and cache a 10x5 (50-frame) 160x90 JPEG sprite sheet for 60fps hover scrubbing."""
    thumbs_dir = film.root / "cutroom" / "thumbs"
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    target = thumbs_dir / f"sprite_v{version.version}.jpg"
    if target.is_file() and target.stat().st_mtime >= version.mtime and target.stat().st_size > 0:
        return target

    count = SPRITE_COLS * SPRITE_ROWS
    dur = max(0.5, version.duration_s)
    sample_fps = count / dur
    vf = (
        f"fps={sample_fps:.6f},"
        f"scale={SPRITE_CELL_W}:{SPRITE_CELL_H}:force_original_aspect_ratio=decrease,"
        f"pad={SPRITE_CELL_W}:{SPRITE_CELL_H}:(ow-iw)/2:(oh-ih)/2:color=#050507,"
        f"tile={SPRITE_COLS}x{SPRITE_ROWS}"
    )
    fd, tmp_name = tempfile.mkstemp(prefix=".sprite-", suffix=".jpg", dir=str(thumbs_dir))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        res = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(version.abs_path),
                "-vf",
                vf,
                "-frames:v",
                "1",
                "-q:v",
                "5",
                str(tmp_path),
            ],
            capture_output=True,
            timeout=MEDIA_TIMEOUT_S,
            check=False,
        )
        if res.returncode == 0 and tmp_path.is_file() and tmp_path.stat().st_size > 0:
            os.replace(tmp_path, target)
            return target
    finally:
        tmp_path.unlink(missing_ok=True)

    # Fallback single-frame dark placeholder
    placeholder = np.full((SPRITE_CELL_H * SPRITE_ROWS, SPRITE_CELL_W * SPRITE_COLS, 3), 18, dtype=np.uint8)
    fallback_png = target.with_suffix(".png")
    atomic_write_bytes(fallback_png, _encode_png_rgb(placeholder))
    return fallback_png


def ensure_delivery_zip(film: DiscoveredFilm) -> Path:
    """Build and cache the Approved delivery ZIP (master MP4, .srt, walkthrough, 3 hero PNGs)."""
    latest = film.versions[-1]
    out_dir = film.root / "cutroom"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{film.slug}-v{latest.version}-delivery.zip"
    if target.is_file() and target.stat().st_mtime >= latest.mtime and target.stat().st_size > 0:
        return target

    fd, tmp_name = tempfile.mkstemp(prefix=".delivery-", suffix=".zip", dir=str(out_dir))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, "w") as zf:
            zf.write(latest.abs_path, arcname=latest.abs_path.name, compress_type=zipfile.ZIP_STORED)
            if film.srt_path is not None and film.srt_path.is_file():
                zf.write(film.srt_path, arcname=film.srt_path.name, compress_type=zipfile.ZIP_DEFLATED)
            if film.walkthrough_path is not None and film.walkthrough_path.is_file():
                zf.write(film.walkthrough_path, arcname=film.walkthrough_path.name, compress_type=zipfile.ZIP_DEFLATED)
            for kind in ("hero-1", "hero-2", "hero-3"):
                thumb = ensure_thumbnail(film, kind)
                if thumb.is_file():
                    zf.write(thumb, arcname=f"thumbnails/{film.slug}-{kind}.png", compress_type=zipfile.ZIP_STORED)
        os.replace(tmp_path, target)
        return target
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def build_delivery_assets(film: DiscoveredFilm, *, static_prefix: str | None = None) -> list[dict[str, object]]:
    """Build the Approved delivery package (master MP4, .srt, walkthrough.html, 3 hero PNGs)."""
    latest = film.versions[-1]
    slug_q = urllib.parse.quote(film.slug)
    assets: list[dict[str, object]] = []

    def media_url(rel: str) -> str:
        if static_prefix is not None:
            return f"{static_prefix}{rel}"
        return f"/media/{slug_q}/{urllib.parse.quote(rel)}"

    assets.append({
        "kind": "video",
        "label": "Master video",
        "detail": f"{latest.codec.upper()}  {latest.width}×{latest.height}  {latest.fps:g} fps",
        "filename": latest.abs_path.name,
        "rel_path": latest.rel_path,
        "url": media_url(latest.rel_path),
        "size_bytes": latest.size_bytes,
    })

    if film.srt_path is not None and film.srt_path.is_file():
        rel_srt = film.srt_path.resolve().relative_to(film.root).as_posix()
        assets.append({
            "kind": "captions",
            "label": "Captions",
            "detail": "SubRip SRT",
            "filename": film.srt_path.name,
            "rel_path": rel_srt,
            "url": media_url(rel_srt),
            "size_bytes": film.srt_path.stat().st_size,
        })

    if film.walkthrough_path is not None and film.walkthrough_path.is_file():
        rel_wt = film.walkthrough_path.resolve().relative_to(film.root).as_posix()
        assets.append({
            "kind": "walkthrough",
            "label": "Interactive walkthrough",
            "detail": "HTML click-through companion",
            "filename": film.walkthrough_path.name,
            "rel_path": rel_wt,
            "url": media_url(rel_wt),
            "size_bytes": film.walkthrough_path.stat().st_size,
        })

    heroes: list[dict[str, object]] = []
    for idx, kind in enumerate(("hero-1", "hero-2", "hero-3"), start=1):
        thumb_path = ensure_thumbnail(film, kind)
        thumb_url = (
            f"{static_prefix}thumbs/{kind}.png"
            if static_prefix is not None
            else f"/thumb/{slug_q}/{kind}"
        )
        heroes.append({
            "kind": "thumbnail",
            "label": f"Hero frame {idx}",
            "detail": "PNG still",
            "filename": f"{film.slug}-{kind}.png",
            "url": thumb_url,
            "size_bytes": thumb_path.stat().st_size if thumb_path.is_file() else 0,
        })

    return [*assets, *heroes]


def build_fleet_item(film: DiscoveredFilm) -> dict[str, object]:
    """Serialize one film card for the fleet overview."""
    state = load_state(film)
    latest = film.versions[-1]
    open_notes = sum(1 for n in state.notes if not n.resolved)
    pending_decisions = sum(1 for d in state.decisions if not d.picked)
    return {
        "slug": film.slug,
        "title": film.title,
        "shape": film.shape,
        "status": state.status,
        "status_label": STATUS_LABELS[state.status],
        "active_version": state.active_version,
        "latest_version": latest.version,
        "version_count": len(film.versions),
        "duration_s": latest.duration_s,
        "duration_label": format_duration_short(latest.duration_s),
        "width": latest.width,
        "height": latest.height,
        "fps": latest.fps,
        "note_count": len(state.notes),
        "open_note_count": open_notes,
        "decision_count": len(state.decisions),
        "pending_decision_count": pending_decisions,
        "thumbnail_url": f"/thumb/{urllib.parse.quote(film.slug)}/poster",
        "updated_at": state.updated_at,
        "mtime": latest.mtime,
    }


def build_film_room_payload(
    film: DiscoveredFilm,
    *,
    version_num: int | None = None,
    compare_from: int | None = None,
    static_mode: bool = False,
) -> dict[str, object]:
    """Serialize the complete room payload for one film."""
    state = load_state(film)
    latest = film.versions[-1]
    selected_num = version_num if version_num is not None else state.active_version
    selected = next((v for v in film.versions if v.version == selected_num), latest)

    prev_version: FilmVersion | None = None
    if len(film.versions) >= 2:
        if compare_from is not None:
            prev_version = next((v for v in film.versions if v.version == compare_from), None)
        if prev_version is None:
            older = [v for v in film.versions if v.version < selected.version]
            prev_version = older[-1] if older else film.versions[-2]
            if prev_version.version == selected.version:
                prev_version = None

    chapters, cues = _load_best_transcript(film.root, selected)
    prev_cues: tuple[TranscriptCue, ...] = ()
    if prev_version is not None:
        _, prev_cues = _load_best_transcript(film.root, prev_version)

    diff_spans: tuple[DiffSpan, ...] = ()
    if prev_version is not None:
        cache_path = film.root / "cutroom" / "diffs" / f"v{prev_version.version}_v{selected.version}.json"
        diff_spans = compute_visual_diff(prev_version, selected, cache_path, cues, prev_cues)

    slug_q = urllib.parse.quote(film.slug)
    versions_json: list[dict[str, object]] = []
    for v in film.versions:
        v_url = f"media/{v.rel_path}" if static_mode else f"/media/{slug_q}/{urllib.parse.quote(v.rel_path)}"
        versions_json.append({
            "version": v.version,
            "label": v.label,
            "rel_path": v.rel_path,
            "url": v_url,
            "duration_s": v.duration_s,
            "duration_label": format_duration_short(v.duration_s),
            "width": v.width,
            "height": v.height,
            "fps": v.fps,
            "codec": v.codec,
            "size_bytes": v.size_bytes,
            "is_latest": v.version == latest.version,
        })

    delivery: list[dict[str, object]] = []
    if state.status == "approved" or static_mode:
        delivery = build_delivery_assets(film, static_prefix="media/" if static_mode else None)

    return {
        "slug": film.slug,
        "title": film.title,
        "shape": film.shape,
        "root": str(film.root),
        "static_mode": static_mode,
        "selected_version": selected.version,
        "compare_from": prev_version.version if prev_version is not None else None,
        "versions": versions_json,
        "diff_spans": [
            {
                "id": s.id,
                "start_s": s.start_s,
                "end_s": s.end_s,
                "kind": s.kind,
                "summary": s.summary,
            }
            for s in diff_spans
        ],
        "transcript": {
            "chapters": [
                {
                    "id": c.id,
                    "title": c.title,
                    "start_s": c.start_s,
                    "end_s": c.end_s,
                }
                for c in chapters
            ],
            "cues": [
                {
                    "id": cue.id,
                    "index": cue.index,
                    "chapter_id": cue.chapter_id,
                    "start_s": cue.start_s,
                    "end_s": cue.end_s,
                    "text": cue.text,
                }
                for cue in cues
            ],
        },
        "state": state_to_dict(state, slug=None if static_mode else film.slug),
        "delivery": delivery,
        "delivery_zip_url": None if static_mode else f"/api/films/{slug_q}/delivery.zip",
        "sprite": None if static_mode else {
            "url": f"/thumb/{slug_q}/sprite?version={selected.version}",
            "cols": SPRITE_COLS,
            "rows": SPRITE_ROWS,
            "count": SPRITE_COLS * SPRITE_ROWS,
            "frame_w": SPRITE_CELL_W,
            "frame_h": SPRITE_CELL_H,
            "duration_s": selected.duration_s,
        },
        "his_notes_exists": (film.root / "his-notes.md").is_file(),
        "hook_registered": load_film_hook(film.root) is not None,
    }


# ---------------------------------------------------------------------------
# Threaded HTTP Server with 206 Partial Content Range Streaming
# ---------------------------------------------------------------------------


class CutroomServer(ThreadingHTTPServer):
    allow_reuse_address: bool = True
    daemon_threads: bool = True
    request_queue_size: int = 128

    def __init__(
        self,
        server_address: tuple[str, int],
        roots: Sequence[Path],
        *,
        on_ready_cmd: str | None = None,
        watch_interval_s: float = 1.0,
        rpc_token: str | None = None,
        control_file: Path | None = None,
    ) -> None:
        self.roots: tuple[Path, ...] = tuple(p.resolve() for p in roots)
        self.on_ready_cmd: str | None = on_ready_cmd
        self.rpc_token: str = (
            rpc_token
            if (rpc_token is not None and rpc_token.strip() != "")
            else secrets.token_hex(32)
        )
        self.control_file: Path | None = (
            control_file.expanduser().resolve() if control_file is not None else None
        )
        self._fleet_lock = threading.Lock()
        self._films: tuple[DiscoveredFilm, ...] = discover_fleet(self.roots)
        self._single_film_mode: bool = (
            len(self.roots) == 1 and discover_single_film(self.roots[0]) is not None
        )
        self._sse_lock = threading.Lock()
        self._sse_subscribers: list[queue.Queue[str]] = []
        self._stop_event = threading.Event()
        self._watch_interval_s: float = max(0.2, watch_interval_s)
        self._last_sig: dict[str, tuple[int, int, float]] = self._compute_fleet_sig(self._films)
        super().__init__(server_address, CutroomHandler)
        if self.control_file is not None:
            info = cutroom_rpc.make_control_info(
                host=str(self.server_address[0]),
                port=int(self.server_address[1]),
                token=self.rpc_token,
                roots=self.roots,
            )
            cutroom_rpc.write_control_file(self.control_file, info)
        self._watcher = threading.Thread(target=self._watch_loop, daemon=True)
        self._watcher.start()

    @override
    def server_close(self) -> None:
        self._stop_event.set()
        if self.control_file is not None:
            cutroom_rpc.remove_control_file(self.control_file, expected_token=self.rpc_token)
        with self._sse_lock:
            for q in self._sse_subscribers:
                try:
                    q.put_nowait("")
                except queue.Full:
                    pass
        super().server_close()

    def _compute_fleet_sig(self, films: Sequence[DiscoveredFilm]) -> dict[str, tuple[int, int, float]]:
        sig: dict[str, tuple[int, int, float]] = {}
        for film in films:
            st_path = state_file_path(film.root)
            st_mtime = st_path.stat().st_mtime_ns if st_path.is_file() else 0
            latest_mtime = film.versions[-1].mtime if film.versions else 0.0
            sig[film.slug] = (len(film.versions), st_mtime, round(latest_mtime, 3))
        return sig

    def _watch_loop(self) -> None:
        while not self._stop_event.wait(self._watch_interval_s):
            try:
                films = self.refresh_fleet()
                next_sig = self._compute_fleet_sig(films)
                if next_sig != self._last_sig:
                    changed: list[str] = []
                    all_slugs = set(self._last_sig) | set(next_sig)
                    for slug in sorted(all_slugs):
                        if self._last_sig.get(slug) != next_sig.get(slug):
                            changed.append(slug)
                    self._last_sig = next_sig
                    if changed:
                        self.broadcast_update(changed)
            except Exception:
                continue

    def subscribe_events(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=32)
        with self._sse_lock:
            self._sse_subscribers.append(q)
        return q

    def unsubscribe_events(self, q: queue.Queue[str]) -> None:
        with self._sse_lock:
            if q in self._sse_subscribers:
                self._sse_subscribers.remove(q)

    def broadcast_update(self, changed_slugs: Sequence[str]) -> None:
        payload = json.dumps({"changed": list(changed_slugs), "ts": now_iso()})
        msg = f"event: update\ndata: {payload}\n\n"
        with self._sse_lock:
            subscribers = list(self._sse_subscribers)
        for q in subscribers:
            try:
                q.put_nowait(msg)
            except queue.Full:
                try:
                    _ = q.get_nowait()
                    q.put_nowait(msg)
                except (queue.Empty, queue.Full):
                    pass

    def notify_change(self, slug: str) -> None:
        films = self.refresh_fleet()
        self._last_sig = self._compute_fleet_sig(films)
        self.broadcast_update([slug])

    def refresh_fleet(self) -> tuple[DiscoveredFilm, ...]:
        with self._fleet_lock:
            self._films = discover_fleet(self.roots)
            return self._films

    def get_film(self, slug: str) -> DiscoveredFilm:
        films = self.refresh_fleet()
        for film in films:
            if film.slug == slug:
                return film
        raise CutroomError(f"Film not found: {slug}", status=404)

    def resolve_version(self, film: DiscoveredFilm, version_num: int | None) -> FilmVersion:
        if version_num is None:
            return film.versions[-1]
        for ver in film.versions:
            if ver.version == version_num:
                return ver
        raise CutroomError(f"Version v{version_num} not found for film {film.slug}", status=404)

    def list_fleet_items(
        self,
        *,
        status_filter: RoundStatus | None = None,
        brief: bool = False,
    ) -> list[dict[str, object]]:
        films = self.refresh_fleet()
        items = [build_fleet_item(f) for f in films]
        if status_filter is not None:
            items = [item for item in items if item.get("status") == status_filter]
        items.sort(
            key=lambda item: (
                STATUS_SORT_ORDER.get(parse_status(item["status"]), 9),
                -float(item["mtime"]) if isinstance(item["mtime"], (int, float)) else 0.0,
            )
        )
        if brief:
            return [
                {
                    "slug": item["slug"],
                    "title": item["title"],
                    "status": item["status"],
                    "latest_version": item["latest_version"],
                    "duration_s": item["duration_s"],
                    "open_note_count": item["open_note_count"],
                    "pending_decision_count": item["pending_decision_count"],
                }
                for item in items
            ]
        return items

    def compute_diff_payload(
        self,
        film: DiscoveredFilm,
        from_version: int,
        to_version: int,
    ) -> dict[str, object]:
        v_from = self.resolve_version(film, from_version)
        v_to = self.resolve_version(film, to_version)
        _, prev_cues = _load_best_transcript(film.root, v_from)
        _, curr_cues = _load_best_transcript(film.root, v_to)
        cache_path = film.root / "cutroom" / "diffs" / f"v{v_from.version}_v{v_to.version}.json"
        spans = compute_visual_diff(v_from, v_to, cache_path, curr_cues, prev_cues)
        return {
            "slug": film.slug,
            "from": v_from.version,
            "to": v_to.version,
            "spans": [
                {
                    "id": s.id,
                    "start_s": s.start_s,
                    "end_s": s.end_s,
                    "kind": s.kind,
                    "summary": s.summary,
                }
                for s in spans
            ],
        }

    def add_note_op(self, film: DiscoveredFilm, body: Mapping[str, object]) -> dict[str, object]:
        expected_rev_raw = body.get("expected_revision")
        expected_rev = (
            _as_int(expected_rev_raw, "expected_revision")
            if expected_rev_raw is not None
            else None
        )
        note_body = _as_str(body.get("body", ""), "body").strip()
        shapes_raw = _as_list(body.get("shapes", []), "shapes")
        shapes = tuple(parse_shape(s, f"shapes[{i}]") for i, s in enumerate(shapes_raw))
        if not note_body and not shapes:
            raise CutroomError("Note requires text or at least one drawn shape", status=400)
        at_ns_raw = body.get("at_ns")
        if at_ns_raw is not None:
            at_ns = _as_int(at_ns_raw, "at_ns")
            if at_ns < 0:
                raise CutroomError("at_ns must be >= 0", status=400)
            time_s = at_ns / float(cutroom_rpc.SEC_NS)
        else:
            time_s = max(0.0, _as_float(body.get("time_s", 0.0), "time_s"))
        end_raw = body.get("end_s")
        end_s = None if end_raw is None else max(time_s, _as_float(end_raw, "end_s"))
        quote = _as_str(body.get("quote", ""), "quote").strip()
        author = _as_str(body.get("author", "Patrik"), "author").strip() or "Patrik"
        ver_raw = body.get("version")
        version_num = (
            _as_int(ver_raw, "version")
            if ver_raw is not None
            else film.versions[-1].version
        )
        ver_obj = next((v for v in film.versions if v.version == version_num), film.versions[-1])

        note_id = f"n_{secrets.token_hex(4)}"
        drawing_rel: str | None = None
        if shapes:
            overlay_bytes: bytes | None = None
            ov_b64 = body.get("overlay_png_b64")
            if isinstance(ov_b64, str) and ov_b64.strip():
                raw_b64 = ov_b64.split(",", 1)[-1]
                try:
                    overlay_bytes = base64.b64decode(raw_b64, validate=True)
                except ValueError as exc:
                    raise CutroomError("Invalid overlay_png_b64", status=400) from exc
            drawing_rel = f"cutroom/drawings/{note_id}.png"
            composite_annotated_frame(
                ver_obj.abs_path,
                time_s,
                shapes,
                film.root / drawing_rel,
                overlay_png_bytes=overlay_bytes,
            )

        new_note = ReviewNote(
            id=note_id,
            version=ver_obj.version,
            time_s=round(time_s, 3),
            end_s=None if end_s is None else round(end_s, 3),
            quote=quote,
            body=note_body,
            author=author,
            shapes=shapes,
            drawing_path=drawing_rel,
            resolved=False,
            replies=(),
            created_at=now_iso(),
        )

        def _add_note(st: CutroomState) -> CutroomState:
            return replace(st, notes=(*st.notes, new_note))

        next_state = update_state(film, _add_note, expected_revision=expected_rev)
        self.notify_change(film.slug)
        return {
            "note": note_to_dict(new_note, film.slug),
            "state": state_to_dict(next_state, film.slug),
        }

    def update_note_op(
        self,
        film: DiscoveredFilm,
        note_id: str,
        body: Mapping[str, object],
    ) -> dict[str, object]:
        expected_rev_raw = body.get("expected_revision")
        expected_rev = (
            _as_int(expected_rev_raw, "expected_revision")
            if expected_rev_raw is not None
            else None
        )

        def _patch_note(st: CutroomState) -> CutroomState:
            found = False
            updated_notes: list[ReviewNote] = []
            for note in st.notes:
                if note.id != note_id:
                    updated_notes.append(note)
                    continue
                found = True
                next_note = note
                if "resolved" in body and body["resolved"] is not None:
                    next_note = replace(next_note, resolved=_as_bool(body["resolved"], "resolved"))
                if "body" in body and body["body"] is not None:
                    next_note = replace(next_note, body=_as_str(body["body"], "body").strip())
                if "reply_body" in body and body["reply_body"] is not None:
                    r_body = _as_str(body["reply_body"], "reply_body", allow_empty=False).strip()
                    r_author = _as_str(body.get("reply_author", "Patrik"), "reply_author").strip() or "Patrik"
                    reply = NoteReply(
                        id=f"r_{secrets.token_hex(4)}",
                        author=r_author,
                        body=r_body,
                        created_at=now_iso(),
                    )
                    next_note = replace(next_note, replies=(*next_note.replies, reply))
                updated_notes.append(next_note)
            if not found:
                raise CutroomError(f"Note not found: {note_id}", status=404)
            return replace(st, notes=tuple(updated_notes))

        next_state = update_state(film, _patch_note, expected_revision=expected_rev)
        self.notify_change(film.slug)
        return {"state": state_to_dict(next_state, film.slug)}

    def delete_note_op(self, film: DiscoveredFilm, note_id: str) -> dict[str, object]:
        removed_drawing: list[str] = []

        def _delete_note(st: CutroomState) -> CutroomState:
            kept: list[ReviewNote] = []
            found = False
            for note in st.notes:
                if note.id == note_id:
                    found = True
                    if note.drawing_path is not None and note.drawing_path != "":
                        removed_drawing.append(note.drawing_path)
                else:
                    kept.append(note)
            if not found:
                raise CutroomError(f"Note not found: {note_id}", status=404)
            return replace(st, notes=tuple(kept))

        next_state = update_state(film, _delete_note)
        for rel in removed_drawing:
            try:
                _safe_resolve(film.root, rel).unlink(missing_ok=True)
            except (CutroomError, OSError):
                pass
        self.notify_change(film.slug)
        return {"state": state_to_dict(next_state, film.slug)}

    def pick_decision_op(
        self,
        film: DiscoveredFilm,
        decision_id: str,
        body: Mapping[str, object],
    ) -> dict[str, object]:
        expected_rev_raw = body.get("expected_revision")
        expected_rev = (
            _as_int(expected_rev_raw, "expected_revision")
            if expected_rev_raw is not None
            else None
        )
        picked_raw = _as_list(body.get("picked", []), "picked")
        picked = tuple(
            dict.fromkeys(_as_str(p, f"picked[{i}]", allow_empty=False) for i, p in enumerate(picked_raw))
        )
        guidance = _as_str(body.get("guidance", ""), "guidance").strip()

        def _pick_decision(st: CutroomState) -> CutroomState:
            found = False
            updated_cards: list[DecisionCard] = []
            for card in st.decisions:
                if card.id == decision_id:
                    found = True
                    valid_ids = {o.id for o in card.options}
                    for pid in picked:
                        if pid not in valid_ids:
                            raise CutroomError(f"Unknown option id {pid!r}", status=400)
                    if not card.allow_merge and len(picked) > 1:
                        raise CutroomError("This decision allows only one pick", status=400)
                    updated_cards.append(replace(card, picked=picked, guidance=guidance))
                else:
                    updated_cards.append(card)
            if not found:
                raise CutroomError(f"Decision not found: {decision_id}", status=404)
            return replace(st, decisions=tuple(updated_cards))

        next_state = update_state(film, _pick_decision, expected_revision=expected_rev)
        self.notify_change(film.slug)
        return {"state": state_to_dict(next_state, film.slug)}

    def set_status_op(
        self,
        film: DiscoveredFilm,
        body: Mapping[str, object],
    ) -> dict[str, object]:
        expected_rev_raw = body.get("expected_revision")
        expected_rev = (
            _as_int(expected_rev_raw, "expected_revision")
            if expected_rev_raw is not None
            else None
        )
        target_status = parse_status(body.get("status"), "status")

        def _set_status(st: CutroomState) -> CutroomState:
            if target_status == "feedback_ready":
                return replace(
                    st,
                    status=target_status,
                    last_handoff_at=now_iso(),
                    handoff_count=st.handoff_count + 1,
                )
            return replace(st, status=target_status)

        next_state = update_state(film, _set_status, expected_revision=expected_rev)
        notes_written: str | None = None
        hook_triggered = False
        delivery: list[dict[str, object]] = []
        if target_status == "feedback_ready":
            written, hook_triggered = perform_handoff(film, next_state, on_ready_cmd=self.on_ready_cmd)
            notes_written = str(written)
        elif target_status == "approved":
            delivery = build_delivery_assets(film)
        self.notify_change(film.slug)
        return {
            "state": state_to_dict(next_state, film.slug),
            "his_notes_path": notes_written,
            "hook_triggered": hook_triggered,
            "delivery": delivery,
        }

    def grab_film_frame(
        self,
        film: DiscoveredFilm,
        *,
        at_ns: int,
        version_num: int | None = None,
        max_width: int = cutroom_rpc.DEFAULT_FRAME_WIDTH,
    ) -> dict[str, object]:
        ver = self.resolve_version(film, version_num)
        rel_path = f"cutroom/frames/v{ver.version}_{at_ns}ns_w{max_width}.png"
        out_path = _safe_resolve(film.root, rel_path)
        grabbed = cutroom_rpc.grab_frame_png(
            ver.abs_path,
            at_ns=at_ns,
            out_path=out_path,
            max_width=max_width,
            duration_s=ver.duration_s,
            cache_mtime=ver.mtime,
        )
        slug_q = urllib.parse.quote(film.slug)
        url = f"/media/{slug_q}/{urllib.parse.quote(rel_path)}"
        res = grabbed.to_dict(rel_path=rel_path, url=url, version=ver.version)
        res["slug"] = film.slug
        return res

    def film_media_levels(
        self,
        film: DiscoveredFilm,
        *,
        version_num: int | None = None,
        from_ns: int = 0,
        to_ns: int | None = None,
        points: int = cutroom_rpc.DEFAULT_LEVEL_POINTS,
    ) -> dict[str, object]:
        ver = self.resolve_version(film, version_num)
        levels = cutroom_rpc.extract_media_levels(
            ver.abs_path,
            from_ns=from_ns,
            to_ns=to_ns,
            points=points,
        )
        res = levels.to_dict()
        res["slug"] = film.slug
        res["version"] = ver.version
        return res

    def _rpc_handlers(self) -> dict[str, cutroom_rpc.RpcHandler]:
        def _app_info(_params: Mapping[str, object]) -> object:
            films = self.refresh_fleet()
            return {
                "rpc_version": cutroom_rpc.RPC_VERSION,
                "pid": os.getpid(),
                "roots": [str(r) for r in self.roots],
                "film_count": len(films),
                "single_film_mode": self._single_film_mode,
            }

        def _films_list(params: Mapping[str, object]) -> object:
            st_raw = cutroom_rpc.opt_str(params, "status")
            st_filter = parse_status(st_raw, "status") if st_raw is not None else None
            brief = bool(cutroom_rpc.opt_bool(params, "brief"))
            return self.list_fleet_items(status_filter=st_filter, brief=brief)

        def _fleet_refresh(_params: Mapping[str, object]) -> object:
            films = self.refresh_fleet()
            next_sig = self._compute_fleet_sig(films)
            if next_sig != self._last_sig:
                all_slugs = set(self._last_sig) | set(next_sig)
                changed = [s for s in sorted(all_slugs) if self._last_sig.get(s) != next_sig.get(s)]
                self._last_sig = next_sig
                if changed:
                    self.broadcast_update(changed)
            return self.list_fleet_items()

        def _film_get(params: Mapping[str, object]) -> object:
            slug = cutroom_rpc.req_str(params, "slug")
            film = self.get_film(slug)
            ver = cutroom_rpc.opt_int(params, "version")
            cmp_from = cutroom_rpc.opt_int(params, "compare_from")
            return build_film_room_payload(film, version_num=ver, compare_from=cmp_from)

        def _film_diff(params: Mapping[str, object]) -> object:
            slug = cutroom_rpc.req_str(params, "slug")
            film = self.get_film(slug)
            v_from = cutroom_rpc.req_int(params, "from_version")
            v_to = cutroom_rpc.req_int(params, "to_version")
            return self.compute_diff_payload(film, v_from, v_to)

        def _media_levels(params: Mapping[str, object]) -> object:
            slug = cutroom_rpc.req_str(params, "slug")
            film = self.get_film(slug)
            ver = cutroom_rpc.opt_int(params, "version")
            from_ns_val = cutroom_rpc.opt_int(params, "from_ns")
            to_ns_val = cutroom_rpc.opt_int(params, "to_ns")
            points_val = cutroom_rpc.opt_int(params, "points")
            return self.film_media_levels(
                film,
                version_num=ver,
                from_ns=0 if from_ns_val is None else from_ns_val,
                to_ns=to_ns_val,
                points=cutroom_rpc.DEFAULT_LEVEL_POINTS if points_val is None else points_val,
            )

        def _frame_grab(params: Mapping[str, object]) -> object:
            slug = cutroom_rpc.req_str(params, "slug")
            film = self.get_film(slug)
            at_ns_val = cutroom_rpc.opt_int(params, "at_ns")
            time_s_val = cutroom_rpc.opt_float(params, "time_s")
            if at_ns_val is None and time_s_val is None:
                raise cutroom_rpc.RpcError("bad_params", "`frame.grab` requires `at_ns` or `time_s`")
            if at_ns_val is not None:
                at_ns = at_ns_val
            else:
                assert time_s_val is not None
                if time_s_val < 0.0:
                    raise cutroom_rpc.RpcError("bad_params", "`time_s` must be >= 0")
                at_ns = round(time_s_val * cutroom_rpc.SEC_NS)
            ver = cutroom_rpc.opt_int(params, "version")
            max_w_val = cutroom_rpc.opt_int(params, "max_width")
            return self.grab_film_frame(
                film,
                at_ns=at_ns,
                version_num=ver,
                max_width=cutroom_rpc.DEFAULT_FRAME_WIDTH if max_w_val is None else max_w_val,
            )

        def _notes_list(params: Mapping[str, object]) -> object:
            slug = cutroom_rpc.req_str(params, "slug")
            film = self.get_film(slug)
            state = load_state(film)
            ver = cutroom_rpc.opt_int(params, "version")
            resolved = cutroom_rpc.opt_bool(params, "resolved")
            from_ns = cutroom_rpc.opt_int(params, "from_ns")
            to_ns = cutroom_rpc.opt_int(params, "to_ns")
            brief = bool(cutroom_rpc.opt_bool(params, "brief"))
            out: list[dict[str, object]] = []
            for note in state.notes:
                if ver is not None and note.version != ver:
                    continue
                if resolved is not None and note.resolved != resolved:
                    continue
                note_ns = round(note.time_s * cutroom_rpc.SEC_NS)
                if from_ns is not None and note_ns < from_ns:
                    continue
                if to_ns is not None and note_ns >= to_ns:
                    continue
                if brief:
                    out.append({
                        "id": note.id,
                        "version": note.version,
                        "time_s": note.time_s,
                        "resolved": note.resolved,
                        "author": note.author,
                        "body": note.body,
                    })
                else:
                    out.append(note_to_dict(note, film.slug))
            return out

        def _note_add(params: Mapping[str, object]) -> object:
            slug = cutroom_rpc.req_str(params, "slug")
            film = self.get_film(slug)
            return self.add_note_op(film, params)

        def _note_update(params: Mapping[str, object]) -> object:
            slug = cutroom_rpc.req_str(params, "slug")
            note_id = cutroom_rpc.req_str(params, "note_id")
            film = self.get_film(slug)
            return self.update_note_op(film, note_id, params)

        def _note_delete(params: Mapping[str, object]) -> object:
            slug = cutroom_rpc.req_str(params, "slug")
            note_id = cutroom_rpc.req_str(params, "note_id")
            film = self.get_film(slug)
            return self.delete_note_op(film, note_id)

        def _status_set(params: Mapping[str, object]) -> object:
            slug = cutroom_rpc.req_str(params, "slug")
            film = self.get_film(slug)
            return self.set_status_op(film, params)

        def _decision_pick(params: Mapping[str, object]) -> object:
            slug = cutroom_rpc.req_str(params, "slug")
            decision_id = cutroom_rpc.req_str(params, "decision_id")
            film = self.get_film(slug)
            return self.pick_decision_op(film, decision_id, params)

        return {
            "app.info": _app_info,
            "films.list": _films_list,
            "fleet.refresh": _fleet_refresh,
            "film.get": _film_get,
            "film.diff": _film_diff,
            "media.levels": _media_levels,
            "frame.grab": _frame_grab,
            "notes.list": _notes_list,
            "note.add": _note_add,
            "note.update": _note_update,
            "note.delete": _note_delete,
            "status.set": _status_set,
            "decision.pick": _decision_pick,
        }

    def dispatch_rpc(self, method: str, params: Mapping[str, object]) -> object:
        def _wrap(fn: cutroom_rpc.RpcHandler) -> cutroom_rpc.RpcHandler:
            def _wrapped(p: Mapping[str, object]) -> object:
                try:
                    return fn(p)
                except cutroom_rpc.RpcError:
                    raise
                except RevisionConflictError as exc:
                    raise cutroom_rpc.RpcError("conflict", str(exc)) from exc
                except CutroomError as exc:
                    code: cutroom_rpc.RpcErrorCode
                    if exc.status == 404:
                        code = "not_found"
                    elif exc.status == 403:
                        code = "not_allowed"
                    elif exc.status == 409:
                        code = "conflict"
                    elif exc.status == 400:
                        code = "bad_params"
                    else:
                        code = "failed"
                    raise cutroom_rpc.RpcError(code, str(exc)) from exc

            return _wrapped

        wrapped_handlers = {name: _wrap(fn) for name, fn in self._rpc_handlers().items()}
        return cutroom_rpc.dispatch_rpc(method, params, wrapped_handlers)


def _parse_range_header(range_header: str, file_size: int) -> tuple[int, int] | None:
    """Parse HTTP `Range: bytes=start-end` into inclusive `(start, end)` bounds."""
    if not range_header.startswith("bytes="):
        return None
    spec = range_header[6:].split(",", 1)[0].strip()
    if "-" not in spec:
        return None
    start_s, end_s = spec.split("-", 1)
    if start_s == "" and end_s == "":
        return None
    try:
        if start_s == "":
            suffix = int(end_s)
            if suffix <= 0:
                return None
            start = max(0, file_size - suffix)
            end = file_size - 1
        else:
            start = int(start_s)
            end = file_size - 1 if end_s == "" else int(end_s)
    except ValueError:
        return None
    if start < 0 or start >= file_size or end < start:
        return None
    return start, min(end, file_size - 1)


class CutroomHandler(BaseHTTPRequestHandler):
    protocol_version: str = "HTTP/1.1"

    @override
    def handle(self) -> None:
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            return

    @override
    def log_message(self, format: str, *args: object) -> None:
        # Keep terminal quiet during interactive & test runs.
        return

    def _app(self) -> CutroomServer:
        assert isinstance(self.server, CutroomServer)
        return self.server

    def _send_bytes(
        self,
        status: int,
        content_type: str,
        body: bytes,
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers is not None:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status: int, data: object) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_bytes(
            status,
            "application/json; charset=utf-8",
            body,
            extra_headers={"Cache-Control": "no-store"},
        )

    def _read_json_body(self) -> dict[str, object]:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise CutroomError("Invalid Content-Length", status=400) from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise CutroomError("Request body too large", status=413)
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            parsed: object = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise CutroomError("Malformed JSON body", status=400) from exc
        return _as_dict(parsed, "body")

    def _serve_file_with_ranges(self, path: Path, *, cache_control: str = "no-cache") -> None:
        if not path.is_file():
            self._send_json(404, {"error": "File not found"})
            return
        stat = path.stat()
        file_size = stat.st_size
        ctype, _ = mimetypes.guess_type(path.name)
        if path.suffix.lower() == ".otf":
            ctype = "font/otf"
        elif path.suffix.lower() == ".mp4":
            ctype = "video/mp4"
        elif path.suffix.lower() == ".srt":
            ctype = "text/plain; charset=utf-8"
        elif path.suffix.lower() == ".webmanifest":
            ctype = "application/manifest+json"
        elif ctype is None:
            ctype = "application/octet-stream"

        etag = f'"{stat.st_mtime_ns:x}-{file_size:x}"'
        last_mod = formatdate(stat.st_mtime, usegmt=True)
        range_hdr = self.headers.get("Range")

        if range_hdr is not None:
            parsed_range = _parse_range_header(range_hdr, file_size)
            if parsed_range is None:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{file_size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, end = parsed_range
            chunk_len = end - start + 1
            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header("Content-Length", str(chunk_len))
            self.send_header("ETag", etag)
            self.send_header("Last-Modified", last_mod)
            self.send_header("Cache-Control", cache_control)
            self.end_headers()
            if self.command != "HEAD":
                with path.open("rb") as fh:
                    fh.seek(start)
                    remaining = chunk_len
                    while remaining > 0:
                        buf = fh.read(min(256 * 1024, remaining))
                        if not buf:
                            break
                        self.wfile.write(buf)
                        remaining -= len(buf)
            return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(file_size))
        self.send_header("ETag", etag)
        self.send_header("Last-Modified", last_mod)
        self.send_header("Cache-Control", cache_control)
        self.end_headers()
        if self.command != "HEAD":
            with path.open("rb") as fh:
                while True:
                    buf = fh.read(256 * 1024)
                    if not buf:
                        break
                    self.wfile.write(buf)

    def _serve_spa(self) -> None:
        html_bytes = HTML_PATH.read_bytes()
        self._send_bytes(
            200,
            "text/html; charset=utf-8",
            html_bytes,
            extra_headers={"Cache-Control": "no-store"},
        )

    def _serve_sse(self) -> None:
        app = self._app()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        if self.command == "HEAD":
            return
        q = app.subscribe_events()
        try:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while not app._stop_event.is_set():
                try:
                    msg = q.get(timeout=20.0)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                if not msg:
                    break
                self.wfile.write(msg.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return
        finally:
            app.unsubscribe_events(q)

    def _require_rpc_auth(self) -> None:
        if not cutroom_rpc.verify_bearer_token(self.headers.get("Authorization"), self._app().rpc_token):
            raise cutroom_rpc.RpcError("unauthorized", "Missing or invalid Bearer token")

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        try:
            self._handle_get()
        except cutroom_rpc.RpcError as exc:
            self._send_json(exc.status, {"error": exc.to_dict()})
        except CutroomError as exc:
            self._send_json(exc.status, {"error": str(exc)})
        except BrokenPipeError:
            return
        except Exception as exc:
            self._send_json(500, {"error": f"Internal error: {exc}"})

    def do_POST(self) -> None:
        try:
            self._handle_post()
        except cutroom_rpc.RpcError as exc:
            self._send_json(exc.status, {"error": exc.to_dict()})
        except CutroomError as exc:
            self._send_json(exc.status, {"error": str(exc)})
        except BrokenPipeError:
            return
        except Exception as exc:
            self._send_json(500, {"error": f"Internal error: {exc}"})

    def do_PATCH(self) -> None:
        try:
            self._handle_patch()
        except CutroomError as exc:
            self._send_json(exc.status, {"error": str(exc)})
        except BrokenPipeError:
            return
        except Exception as exc:
            self._send_json(500, {"error": f"Internal error: {exc}"})

    def do_DELETE(self) -> None:
        try:
            self._handle_delete()
        except CutroomError as exc:
            self._send_json(exc.status, {"error": str(exc)})
        except BrokenPipeError:
            return
        except Exception as exc:
            self._send_json(500, {"error": f"Internal error: {exc}"})

    def _handle_get(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        app = self._app()

        if path == "/" or path == "/index.html" or path.startswith("/film/"):
            self._serve_spa()
            return

        if path == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path.startswith("/app-icons/"):
            name = urllib.parse.unquote(path.removeprefix("/app-icons/"))
            self._serve_file_with_ranges(_safe_resolve(APP_ICONS_DIR, name))
            return

        if path.startswith("/fonts/"):
            name = urllib.parse.unquote(path.removeprefix("/fonts/"))
            font_path = _safe_resolve(FONTS_DIR, name)
            self._serve_file_with_ranges(font_path, cache_control="public, max-age=31536000, immutable")
            return

        if path == "/api/events":
            self._serve_sse()
            return

        if path == "/api/rpc/commands":
            self._require_rpc_auth()
            prefix_vals = query.get("prefix", [])
            prefix = prefix_vals[0] if len(prefix_vals) > 0 else None
            self._send_json(200, {"result": cutroom_rpc.list_commands(prefix)})
            return

        if path == "/api/rpc/types":
            self._require_rpc_auth()
            name_vals = query.get("name", [])
            type_name = name_vals[0] if len(name_vals) > 0 else None
            self._send_json(200, {"result": cutroom_rpc.list_types(type_name)})
            return

        if path == "/api/fleet":
            films = app.refresh_fleet()
            items = app.list_fleet_items()
            self._send_json(
                200,
                {
                    "single_film_slug": films[0].slug if (app._single_film_mode and len(films) == 1) else None,
                    "films": items,
                },
            )
            return

        if path.startswith("/api/films/"):
            rest = path.removeprefix("/api/films/").strip("/")
            parts = [urllib.parse.unquote(p) for p in rest.split("/") if p]
            if len(parts) == 1:
                film = app.get_film(parts[0])
                ver_vals = query.get("version", [])
                cmp_vals = query.get("compare_from", [])
                ver_q = ver_vals[0] if len(ver_vals) > 0 else None
                cmp_q = cmp_vals[0] if len(cmp_vals) > 0 else None
                ver_num = int(ver_q) if (ver_q is not None and ver_q.isdigit()) else None
                cmp_num = int(cmp_q) if (cmp_q is not None and cmp_q.isdigit()) else None
                self._send_json(
                    200,
                    build_film_room_payload(film, version_num=ver_num, compare_from=cmp_num),
                )
                return
            if len(parts) == 2 and parts[1] == "delivery.zip":
                film = app.get_film(parts[0])
                zip_path = ensure_delivery_zip(film)
                stat = zip_path.stat()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(stat.st_size))
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="{zip_path.name}"',
                )
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                if self.command != "HEAD":
                    with zip_path.open("rb") as fh:
                        while True:
                            buf = fh.read(256 * 1024)
                            if not buf:
                                break
                            self.wfile.write(buf)
                return
            if len(parts) == 2 and parts[1] == "diff":
                film = app.get_film(parts[0])
                from_vals = query.get("from", [])
                to_vals = query.get("to", [])
                from_q = from_vals[0] if len(from_vals) > 0 else None
                to_q = to_vals[0] if len(to_vals) > 0 else None
                if from_q is None or to_q is None or not from_q.isdigit() or not to_q.isdigit():
                    raise CutroomError("diff requires integer `from` and `to` query params", status=400)
                v_from = next((v for v in film.versions if v.version == int(from_q)), None)
                v_to = next((v for v in film.versions if v.version == int(to_q)), None)
                if v_from is None or v_to is None:
                    raise CutroomError("Requested version not found", status=404)
                _, prev_cues = _load_best_transcript(film.root, v_from)
                _, curr_cues = _load_best_transcript(film.root, v_to)
                cache_path = film.root / "cutroom" / "diffs" / f"v{v_from.version}_v{v_to.version}.json"
                spans = compute_visual_diff(v_from, v_to, cache_path, curr_cues, prev_cues)
                self._send_json(
                    200,
                    {
                        "from": v_from.version,
                        "to": v_to.version,
                        "spans": [
                            {
                                "id": s.id,
                                "start_s": s.start_s,
                                "end_s": s.end_s,
                                "kind": s.kind,
                                "summary": s.summary,
                            }
                            for s in spans
                        ],
                    },
                )
                return

        if path.startswith("/media/"):
            rest = path.removeprefix("/media/")
            if "/" not in rest:
                raise CutroomError("Missing media path", status=404)
            slug_raw, rel_raw = rest.split("/", 1)
            film = app.get_film(urllib.parse.unquote(slug_raw))
            target = _safe_resolve(film.root, urllib.parse.unquote(rel_raw))
            self._serve_file_with_ranges(target)
            return

        if path.startswith("/thumb/"):
            rest = path.removeprefix("/thumb/").strip("/")
            parts = [urllib.parse.unquote(p) for p in rest.split("/") if p]
            if len(parts) != 2:
                raise CutroomError("Invalid thumbnail route", status=404)
            film = app.get_film(parts[0])
            if parts[1] == "sprite":
                ver_vals = query.get("version", [])
                ver_q = ver_vals[0] if len(ver_vals) > 0 else None
                ver_num = int(ver_q) if (ver_q is not None and ver_q.isdigit()) else film.versions[-1].version
                ver_obj = next((v for v in film.versions if v.version == ver_num), film.versions[-1])
                sprite = ensure_scrubber_sprite(film, ver_obj)
                self._serve_file_with_ranges(sprite, cache_control="public, max-age=3600")
                return
            thumb = ensure_thumbnail(film, parts[1])
            self._serve_file_with_ranges(thumb, cache_control="no-cache")
            return

        self._send_json(404, {"error": "Not found"})

    def _handle_post(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        app = self._app()

        if path == "/api/rpc":
            self._require_rpc_auth()
            try:
                body = self._read_json_body()
            except CutroomError as exc:
                raise cutroom_rpc.RpcError("bad_json", str(exc)) from exc
            method = cutroom_rpc.req_str(body, "method")
            raw_params = body.get("params", {})
            if raw_params is None:
                raw_params = {}
            if not isinstance(raw_params, dict):
                raise cutroom_rpc.RpcError("bad_params", "`params` must be a JSON object")
            result = app.dispatch_rpc(method, raw_params)
            self._send_json(200, {"result": result})
            return

        if not path.startswith("/api/films/"):
            raise CutroomError("Not found", status=404)
        rest = path.removeprefix("/api/films/").strip("/")
        parts = [urllib.parse.unquote(p) for p in rest.split("/") if p]
        if len(parts) < 2:
            raise CutroomError("Not found", status=404)

        film = app.get_film(parts[0])
        body = self._read_json_body()

        # POST /api/films/<slug>/notes
        if len(parts) == 2 and parts[1] == "notes":
            self._send_json(201, app.add_note_op(film, body))
            return

        # POST /api/films/<slug>/decisions/<decision_id>
        if len(parts) == 3 and parts[1] == "decisions":
            self._send_json(200, app.pick_decision_op(film, parts[2], body))
            return

        # POST /api/films/<slug>/status
        if len(parts) == 2 and parts[1] == "status":
            self._send_json(200, app.set_status_op(film, body))
            return

        raise CutroomError("Not found", status=404)

    def _handle_patch(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        app = self._app()
        if not path.startswith("/api/films/"):
            raise CutroomError("Not found", status=404)
        rest = path.removeprefix("/api/films/").strip("/")
        parts = [urllib.parse.unquote(p) for p in rest.split("/") if p]
        if len(parts) != 3 or parts[1] != "notes":
            raise CutroomError("Not found", status=404)

        film = app.get_film(parts[0])
        note_id = parts[2]
        body = self._read_json_body()
        self._send_json(200, app.update_note_op(film, note_id, body))

    def _handle_delete(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        app = self._app()
        if not path.startswith("/api/films/"):
            raise CutroomError("Not found", status=404)
        rest = path.removeprefix("/api/films/").strip("/")
        parts = [urllib.parse.unquote(p) for p in rest.split("/") if p]
        if len(parts) != 3 or parts[1] != "notes":
            raise CutroomError("Not found", status=404)

        film = app.get_film(parts[0])
        note_id = parts[2]
        self._send_json(200, app.delete_note_op(film, note_id))


# ---------------------------------------------------------------------------
# Static Bundle Export (`film cutroom export`)
# ---------------------------------------------------------------------------


def export_static_bundle(film_dir: Path, out_dir: Path) -> Path:
    """Export a self-contained static Cutroom bundle for offline viewing or sharing."""
    film = discover_single_film(film_dir)
    if film is None:
        raise CutroomError(f"No video found in {film_dir}", status=404)

    out = out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    media_out = out / "media"
    fonts_out = out / "fonts"
    media_out.mkdir(parents=True, exist_ok=True)
    fonts_out.mkdir(parents=True, exist_ok=True)
    shutil.copytree(APP_ICONS_DIR, out / "app-icons", dirs_exist_ok=True)

    # Copy bundled Geist & Geist Mono fonts
    if FONTS_DIR.is_dir():
        for font_file in FONTS_DIR.glob("*.otf"):
            shutil.copy2(font_file, fonts_out / font_file.name)

    def copy_rel(rel: str) -> None:
        src = _safe_resolve(film.root, rel)
        if not src.is_file():
            return
        dst = media_out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    for v in film.versions:
        copy_rel(v.rel_path)

    state = load_state(film)
    for note in state.notes:
        if note.drawing_path is not None and note.drawing_path != "":
            copy_rel(note.drawing_path)
    for card in state.decisions:
        for opt in card.options:
            if opt.clip_path:
                copy_rel(opt.clip_path)

    if film.srt_path is not None and film.srt_path.is_file():
        copy_rel(film.srt_path.resolve().relative_to(film.root).as_posix())
    if film.walkthrough_path is not None and film.walkthrough_path.is_file():
        copy_rel(film.walkthrough_path.resolve().relative_to(film.root).as_posix())

    thumbs_out = media_out / "thumbs"
    thumbs_out.mkdir(parents=True, exist_ok=True)
    for kind in ("poster", "hero-1", "hero-2", "hero-3"):
        thumb = ensure_thumbnail(film, kind)
        shutil.copy2(thumb, thumbs_out / f"{kind}.png")

    payload = build_film_room_payload(film, static_mode=True)
    # Prefix drawing/clip paths in static state with media/
    raw_state = payload["state"]
    if isinstance(raw_state, dict):
        raw_notes = raw_state.get("notes")
        if isinstance(raw_notes, list):
            for n in raw_notes:
                if isinstance(n, dict) and isinstance(n.get("drawing_path"), str):
                    n["drawing_url"] = f"media/{n['drawing_path']}"
        raw_decs = raw_state.get("decisions")
        if isinstance(raw_decs, list):
            for d in raw_decs:
                if isinstance(d, dict) and isinstance(d.get("options"), list):
                    for o in d["options"]:
                        if isinstance(o, dict) and isinstance(o.get("clip_path"), str) and o["clip_path"]:
                            o["clip_url"] = f"media/{o['clip_path']}"

    atomic_write_text(out / "data.json", json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

    html_src = HTML_PATH.read_text(encoding="utf-8")
    # Keep exported pages self-contained even under a nested URL.
    html_static = html_src.replace("url('/fonts/", "url('fonts/")
    html_static = html_static.replace('href="/app-icons/', 'href="app-icons/')
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    bootstrap = f"<script>window.__CUTROOM_STATIC__ = {safe_json};</script>\n"
    html_static = html_static.replace("</head>", bootstrap + "</head>", 1)
    atomic_write_text(out / "index.html", html_static)
    return out / "index.html"


# ---------------------------------------------------------------------------
# CLI Commands: serve, decide, wait, status, snapshot, export
# ---------------------------------------------------------------------------


def _parse_option_spec(spec: str, film_dir: Path, recommended_id: str | None) -> DecisionOption:
    """Parse `id:label:relpath[:summary]` into a `DecisionOption`."""
    parts = spec.split(":", 3)
    if len(parts) < 3:
        raise CutroomError(
            f"Invalid --option {spec!r}; expected `id:label:path` or `id:label:path:summary`"
        )
    opt_id = parts[0].strip()
    label = parts[1].strip()
    raw_path = parts[2].strip()
    summary = parts[3].strip() if len(parts) == 4 else ""
    if not opt_id or not label or not raw_path:
        raise CutroomError(f"Invalid --option {spec!r}: id, label, and path are required")

    candidate = Path(raw_path)
    if candidate.is_absolute():
        resolved_clip = candidate.resolve()
        resolved_root = film_dir.resolve()
        if not resolved_clip.is_relative_to(resolved_root):
            raise CutroomError(f"Option clip {raw_path!r} must live inside {film_dir}")
        rel_path = resolved_clip.relative_to(resolved_root).as_posix()
    else:
        resolved_clip = _safe_resolve(film_dir, raw_path)
        rel_path = resolved_clip.relative_to(film_dir.resolve()).as_posix()

    if not resolved_clip.is_file():
        raise CutroomError(f"Option clip not found: {resolved_clip}")

    dur_s: float | None = None
    if resolved_clip.suffix.lower() == ".mp4":
        dur_s = probe_video(resolved_clip).duration_s

    return DecisionOption(
        id=opt_id,
        label=label,
        summary=summary,
        clip_path=rel_path,
        duration_s=dur_s,
        recommended=(recommended_id is not None and opt_id == recommended_id),
    )


def post_decision(
    film_dir: Path,
    *,
    title: str,
    question: str,
    option_specs: Sequence[str],
    recommend: str | None = None,
    allow_merge: bool = True,
    decision_id: str | None = None,
) -> DecisionCard:
    """Create or update a Decision card in `film_dir/cutroom/state.json`."""
    film = discover_single_film(film_dir)
    if film is None:
        raise CutroomError(f"No video found in {film_dir}", status=404)
    options = tuple(_parse_option_spec(spec, film.root, recommend) for spec in option_specs)
    if len(options) < 2:
        raise CutroomError("A decision requires at least 2 options")
    cid = decision_id or f"dec_{secrets.token_hex(4)}"
    card = DecisionCard(
        id=cid,
        title=title.strip(),
        question=question.strip(),
        options=options,
        allow_merge=allow_merge,
        picked=(),
        guidance="",
        source="agent",
        created_at=now_iso(),
    )

    def _upsert(st: CutroomState) -> CutroomState:
        replaced = False
        cards: list[DecisionCard] = []
        for existing in st.decisions:
            if existing.id == cid:
                cards.append(card)
                replaced = True
            else:
                cards.append(existing)
        if not replaced:
            cards.append(card)
        next_status: RoundStatus = "needs_review" if st.status == "agent_editing" else st.status
        return replace(st, decisions=tuple(cards), status=next_status)

    update_state(film, _upsert)
    return card


def snapshot_version(film_dir: Path, *, label: str = "") -> Path:
    """Archive the current primary `.mp4` (and sidecar `.srt`) into `cutroom/versions/vN.mp4`."""
    film = discover_single_film(film_dir)
    if film is None:
        raise CutroomError(f"No video found in {film_dir}", status=404)
    latest = film.versions[-1]
    versions_dir = film.root / "cutroom" / "versions"
    versions_dir.mkdir(parents=True, exist_ok=True)
    existing_nums = [
        int(m.group(1))
        for p in versions_dir.glob("*.mp4")
        if (m := VERSION_FILE_RE.match(p.name)) is not None
    ]
    next_n = (max(existing_nums) + 1) if existing_nums else 1
    safe_label = re.sub(r"[^a-zA-Z0-9_-]+", "-", label.strip()).strip("-")
    filename = f"v{next_n}_{safe_label}.mp4" if safe_label else f"v{next_n}.mp4"
    dst = versions_dir / filename
    shutil.copy2(latest.abs_path, dst)
    if film.srt_path is not None and film.srt_path.is_file():
        shutil.copy2(film.srt_path, dst.with_suffix(".srt"))
    return dst


def wait_for_handoff(
    film_dir: Path,
    *,
    timeout_s: float | None = None,
    poll_s: float = 0.5,
    accept_existing: bool = False,
) -> CutroomState:
    """Block until `film_dir` reaches `feedback_ready` or `approved` (newer handoff)."""
    film = discover_single_film(film_dir)
    if film is None:
        raise CutroomError(f"No video found in {film_dir}", status=404)

    initial = load_state(film)
    baseline_handoff = initial.handoff_count
    baseline_status = initial.status
    if accept_existing and initial.status in ("feedback_ready", "approved"):
        return initial

    deadline = (time.monotonic() + timeout_s) if timeout_s is not None else None
    while True:
        current = load_state(film)
        if current.status == "feedback_ready" and current.handoff_count > baseline_handoff:
            return current
        if current.status == "approved" and baseline_status != "approved":
            return current
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError(f"Timed out waiting for feedback on {film_dir}")
        time.sleep(max(0.05, poll_s))


def _tailscale_or_lan_host() -> str | None:
    try:
        res = subprocess.run(
            ["tailscale", "ip", "-4"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip().splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("1.1.1.1", 80))
            ip_val = sock.getsockname()[0]
            if isinstance(ip_val, str) and ip_val:
                return ip_val
        finally:
            sock.close()
    except OSError:
        return None
    return None


def _cmd_serve(args: argparse.Namespace) -> int:
    if args.dirs:
        raw_dirs: list[str] = list(args.dirs)
    else:
        env_roots = os.environ.get("CUTROOM_ROOTS", "")
        raw_dirs = [p.strip() for p in env_roots.split(":") if p.strip()] or ["."]
    roots = [Path(d).expanduser().resolve() for d in raw_dirs]
    host = str(args.host)
    port = int(args.port)
    on_ready_raw = args.on_ready if args.on_ready is not None else os.environ.get("CUTROOM_ON_READY")
    on_ready: str | None = str(on_ready_raw) if (on_ready_raw is not None and str(on_ready_raw).strip() != "") else None
    control_file: Path | None
    if bool(args.no_control_file):
        control_file = None
    elif args.control_file is not None and str(args.control_file).strip() != "":
        control_file = Path(str(args.control_file)).expanduser().resolve()
    else:
        control_file = cutroom_rpc.default_control_file_path()

    server = CutroomServer((host, port), roots, on_ready_cmd=on_ready, control_file=control_file)
    actual_port = int(server.server_address[1])
    films = server.refresh_fleet()

    local_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    local_url = f"http://{local_host}:{actual_port}/"
    print(f"Cutroom serving {len(films)} film(s) at {local_url}", flush=True)
    if control_file is not None:
        print(f"Control RPC: {local_url}api/rpc (discovery: {control_file})", flush=True)
    if host in ("0.0.0.0", "::"):
        lan = _tailscale_or_lan_host()
        if lan is not None and lan != "":
            print(f"Network / Tailscale: http://{lan}:{actual_port}/", flush=True)
    if on_ready is not None and on_ready != "":
        print(f"On feedback ready: {on_ready}", flush=True)
    if bool(args.open):
        webbrowser.open(local_url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nCutroom stopped.", flush=True)
    finally:
        server.server_close()
    return 0


def _cmd_decide(args: argparse.Namespace) -> int:
    film_dir = Path(str(args.dir)).expanduser().resolve()
    card = post_decision(
        film_dir,
        title=str(args.title),
        question=str(args.question or ""),
        option_specs=list(args.option),
        recommend=str(args.recommend) if args.recommend else None,
        allow_merge=not bool(args.no_merge),
        decision_id=str(args.id) if args.id else None,
    )
    print(json.dumps(decision_to_dict(card), indent=2))
    return 0


def _cmd_wait(args: argparse.Namespace) -> int:
    film_dir = Path(str(args.dir)).expanduser().resolve()
    timeout_s: float | None = float(args.timeout) if args.timeout is not None else None
    try:
        state = wait_for_handoff(
            film_dir,
            timeout_s=timeout_s,
            poll_s=float(args.poll),
            accept_existing=bool(args.accept_existing),
        )
    except TimeoutError as exc:
        print(str(exc), file=sys.stderr)
        return 124
    notes_path = film_dir / "his-notes.md"
    if bool(args.json):
        print(
            json.dumps(
                {
                    "status": state.status,
                    "revision": state.revision,
                    "handoff_count": state.handoff_count,
                    "his_notes": str(notes_path) if notes_path.is_file() else None,
                },
                indent=2,
            )
        )
    else:
        print(f"{STATUS_LABELS[state.status]} (rev {state.revision}): {notes_path}")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    target = Path(str(args.dir)).expanduser().resolve()
    set_val: str | None = str(args.set_status) if args.set_status else None
    if set_val is not None:
        film = discover_single_film(target)
        if film is None:
            raise CutroomError(f"No video found in {target}", status=404)
        new_status = parse_status(set_val, "--set")

        def _apply(st: CutroomState) -> CutroomState:
            if new_status == "feedback_ready":
                return replace(
                    st,
                    status=new_status,
                    last_handoff_at=now_iso(),
                    handoff_count=st.handoff_count + 1,
                )
            return replace(st, status=new_status)

        next_state = update_state(film, _apply)
        if new_status == "feedback_ready":
            perform_handoff(film, next_state)
        print(f"{film.slug}: {STATUS_LABELS[next_state.status]} (v{next_state.active_version})")
        return 0

    films = discover_fleet([target])
    if bool(args.json):
        print(json.dumps([build_fleet_item(f) for f in films], indent=2))
        return 0
    for film in films:
        item = build_fleet_item(film)
        print(
            f"{film.slug:30s}  v{item['latest_version']}  {item['status_label']:15s}  "
            f"{item['open_note_count']} notes  {item['pending_decision_count']} decisions  {item['duration_label']}"
        )
    return 0


def _cmd_snapshot(args: argparse.Namespace) -> int:
    film_dir = Path(str(args.dir)).expanduser().resolve()
    dst = snapshot_version(film_dir, label=str(args.label or ""))
    print(f"Snapshotted {dst}")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    film_dir = Path(str(args.dir)).expanduser().resolve()
    out_dir = Path(str(args.out)).expanduser().resolve()
    index_path = export_static_bundle(film_dir, out_dir)
    print(f"Exported Cutroom bundle to {index_path}")
    return 0


def _cmd_hook(args: argparse.Namespace) -> int:
    film_dir = Path(str(args.dir)).expanduser().resolve()
    film = discover_single_film(film_dir)
    if film is None:
        raise CutroomError(f"No video found in {film_dir}", status=404)
    if bool(args.clear):
        set_film_hook(film.root, None)
        print(f"Cleared hook for {film.slug}")
        return 0
    cmd_val: str | None = str(args.cmd) if args.cmd is not None else None
    if cmd_val is not None and cmd_val.strip() != "":
        set_film_hook(film.root, cmd_val)
        print(f"Registered hook for {film.slug}: {cmd_val.strip()}")
        return 0
    existing = load_film_hook(film.root)
    if existing is None:
        print(f"No hook registered for {film.slug}")
    else:
        print(existing)
    return 0


def _resolve_target_media(target: Path, version: int | None) -> tuple[Path, DiscoveredFilm | None, FilmVersion | None]:
    resolved = target.expanduser().resolve()
    if resolved.is_file():
        return resolved, None, None
    film = discover_single_film(resolved)
    if film is None:
        raise CutroomError(f"No video found in {resolved}", status=404)
    if version is None:
        ver = film.versions[-1]
    else:
        matched = next((v for v in film.versions if v.version == version), None)
        if matched is None:
            raise CutroomError(f"Version v{version} not found in {resolved}", status=404)
        ver = matched
    return ver.abs_path, film, ver


def _parse_kv_value(raw: str) -> object:
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _cmd_rpc(args: argparse.Namespace) -> int:
    control_path = (
        Path(str(args.control_file)).expanduser().resolve()
        if args.control_file is not None
        else None
    )
    params: dict[str, object] = {}
    if args.params is not None:
        try:
            parsed: object = json.loads(str(args.params))
        except ValueError as exc:
            raise CutroomError(f"Invalid --params JSON: {exc}", status=400) from exc
        params.update(_as_dict(parsed, "--params"))
    for pair in list(args.param or []):
        spec = str(pair)
        if "=" not in spec:
            raise CutroomError(f"Invalid --param {spec!r}; expected key=value", status=400)
        k, v = spec.split("=", 1)
        params[k.strip()] = _parse_kv_value(v)
    client = cutroom_rpc.CutroomClient.from_control_file(control_path)
    result = client.call(str(args.method), params)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _cmd_levels(args: argparse.Namespace) -> int:
    target = Path(str(args.target))
    ver_arg: int | None = int(args.version) if args.version is not None else None
    media_path, film, ver = _resolve_target_media(target, ver_arg)
    from_ns = round(float(args.from_s) * cutroom_rpc.SEC_NS) if args.from_s is not None else 0
    to_ns = round(float(args.to_s) * cutroom_rpc.SEC_NS) if args.to_s is not None else None
    levels = cutroom_rpc.extract_media_levels(
        media_path,
        from_ns=from_ns,
        to_ns=to_ns,
        points=int(args.points),
    )
    payload = levels.to_dict()
    if film is not None and ver is not None:
        payload["slug"] = film.slug
        payload["version"] = ver.version
    else:
        payload["path"] = str(media_path)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _cmd_frame(args: argparse.Namespace) -> int:
    target = Path(str(args.target))
    ver_arg: int | None = int(args.version) if args.version is not None else None
    media_path, film, ver = _resolve_target_media(target, ver_arg)
    at_s = float(args.at)
    if at_s < 0.0:
        raise CutroomError("--at must be >= 0", status=400)
    at_ns = round(at_s * cutroom_rpc.SEC_NS)
    max_w = int(args.max_width)
    if args.out is not None:
        out_path = Path(str(args.out)).expanduser().resolve()
        cache_mtime = None
    elif film is not None and ver is not None:
        out_path = film.root / "cutroom" / "frames" / f"v{ver.version}_{at_ns}ns_w{max_w}.png"
        cache_mtime = ver.mtime
    else:
        out_path = media_path.parent / f"{media_path.stem}_frame_{at_ns}ns.png"
        cache_mtime = None
    grabbed = cutroom_rpc.grab_frame_png(
        media_path,
        at_ns=at_ns,
        out_path=out_path,
        max_width=max_w,
        duration_s=ver.duration_s if ver is not None else None,
        cache_mtime=cache_mtime,
    )
    payload = grabbed.to_dict(version=ver.version if ver is not None else None)
    if film is not None:
        payload["slug"] = film.slug
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="film cutroom",
        description="Cutroom darkroom review, diffing, and decision web app for visually-explain.",
    )
    sub = parser.add_subparsers(dest="subcmd")

    p_serve = sub.add_parser("serve", help="Run the live Cutroom server for one film or a fleet.")
    p_serve.add_argument("dirs", nargs="*", help="Film directory or fleet root directories (default: .)")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (use 0.0.0.0 for Tailscale/phone)")
    p_serve.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    p_serve.add_argument("--on-ready", dest="on_ready", default=None, help="Shell command invoked on Feedback ready")
    p_serve.add_argument("--control-file", dest="control_file", default=None, help="Path to write server.json RPC discovery file")
    p_serve.add_argument("--no-control-file", dest="no_control_file", action="store_true", help="Do not write server.json discovery file")
    p_serve.add_argument("--open", action="store_true", help="Open Cutroom in the default browser")

    p_rpc = sub.add_parser("rpc", help="Invoke a self-describing Cutroom RPC command against a running server.")
    p_rpc.add_argument("method", help="RPC method name (e.g. commands.list, types.list, films.list, media.levels, frame.grab, batch)")
    p_rpc.add_argument("--params", default=None, help="JSON object of parameters")
    p_rpc.add_argument("--param", action="append", default=None, help="Single key=value parameter (JSON-decoded if valid; repeatable)")
    p_rpc.add_argument("--control-file", dest="control_file", default=None, help="Path to Cutroom server.json")

    p_levels = sub.add_parser("levels", help="Extract bounded (peak, rms) audio envelope from a film or media file.")
    p_levels.add_argument("target", help="Film directory or media file path")
    p_levels.add_argument("--version", type=int, default=None, help="Film version number (default: latest)")
    p_levels.add_argument("--from-s", dest="from_s", type=float, default=None, help="Window start in seconds (default: 0)")
    p_levels.add_argument("--to-s", dest="to_s", type=float, default=None, help="Window end in seconds (default: end)")
    p_levels.add_argument("--points", type=int, default=cutroom_rpc.DEFAULT_LEVEL_POINTS, help="Envelope bucket count (1..10000)")

    p_frame = sub.add_parser("frame", help="Extract one exact PNG frame at a timestamp from a film or video file.")
    p_frame.add_argument("target", help="Film directory or video file path")
    p_frame.add_argument("--at", type=float, required=True, help="Timestamp in seconds")
    p_frame.add_argument("--version", type=int, default=None, help="Film version number (default: latest)")
    p_frame.add_argument("--max-width", dest="max_width", type=int, default=cutroom_rpc.DEFAULT_FRAME_WIDTH, help="Maximum PNG width in pixels")
    p_frame.add_argument("--out", default=None, help="Explicit output PNG path")

    p_decide = sub.add_parser("decide", help="Post an A/B or multi-option decision card to a film.")
    p_decide.add_argument("dir", help="Film directory")
    p_decide.add_argument("--title", required=True, help="Decision card title")
    p_decide.add_argument("--question", default="", help="Prompt shown above options")
    p_decide.add_argument(
        "--option",
        action="append",
        required=True,
        help="Option spec `id:label:rel_path[:summary]` (repeat 2+ times)",
    )
    p_decide.add_argument("--recommend", default=None, help="Option id recommended by the editor")
    p_decide.add_argument("--no-merge", action="store_true", help="Restrict to single selection")
    p_decide.add_argument("--id", default=None, help="Explicit decision id (updates if existing)")

    p_wait = sub.add_parser("wait", help="Wait until the reviewer marks Feedback ready or Approved.")
    p_wait.add_argument("dir", help="Film directory")
    p_wait.add_argument("--timeout", type=float, default=None, help="Max wait seconds")
    p_wait.add_argument("--poll", type=float, default=0.5, help="Poll interval seconds")
    p_wait.add_argument("--accept-existing", action="store_true", help="Return immediately if already ready/approved")
    p_wait.add_argument("--json", action="store_true", help="Emit JSON summary")

    p_status = sub.add_parser("status", help="Show or update Cutroom status for a film or fleet.")
    p_status.add_argument("dir", nargs="?", default=".", help="Film directory or fleet root")
    p_status.add_argument("--set", dest="set_status", default=None, help="Set film status")
    p_status.add_argument("--json", action="store_true", help="Emit JSON output")

    p_snap = sub.add_parser("snapshot", help="Archive the current MP4 as cutroom/versions/vN.mp4.")
    p_snap.add_argument("dir", help="Film directory")
    p_snap.add_argument("--label", default="", help="Optional version label")

    p_exp = sub.add_parser("export", help="Export a self-contained static Cutroom HTML bundle.")
    p_exp.add_argument("dir", help="Film directory")
    p_exp.add_argument("--out", required=True, help="Output directory for static bundle")

    p_hook = sub.add_parser("hook", help="Register, show, or clear a per-film Feedback ready callback command.")
    p_hook.add_argument("dir", help="Film directory")
    p_hook.add_argument("--cmd", default=None, help="Shell command run when Feedback ready is clicked")
    p_hook.add_argument("--clear", action="store_true", help="Remove the registered hook")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    # Strip leading `cutroom` when dispatched via `bin/film cutroom ...`
    if raw_args and raw_args[0] == "cutroom":
        raw_args = raw_args[1:]

    subcommands = {"serve", "decide", "wait", "status", "snapshot", "export", "hook", "rpc", "levels", "frame"}
    if not raw_args or (raw_args[0] not in subcommands and raw_args[0] not in ("-h", "--help")):
        raw_args = ["serve", *raw_args]

    parser = build_parser()
    args = parser.parse_args(raw_args)
    try:
        if args.subcmd == "serve":
            return _cmd_serve(args)
        if args.subcmd == "decide":
            return _cmd_decide(args)
        if args.subcmd == "wait":
            return _cmd_wait(args)
        if args.subcmd == "status":
            return _cmd_status(args)
        if args.subcmd == "snapshot":
            return _cmd_snapshot(args)
        if args.subcmd == "export":
            return _cmd_export(args)
        if args.subcmd == "hook":
            return _cmd_hook(args)
        if args.subcmd == "rpc":
            return _cmd_rpc(args)
        if args.subcmd == "levels":
            return _cmd_levels(args)
        if args.subcmd == "frame":
            return _cmd_frame(args)
        parser.print_help()
        return 0
    except (CutroomError, cutroom_rpc.RpcError) as exc:
        print(f"cutroom: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
