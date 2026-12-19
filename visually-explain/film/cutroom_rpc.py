"""Self-describing local control RPC and bounded media inspection for Cutroom.

Design principles:
- Self-describing without MCP schema bloat: agents discover the exact API on demand via
  `commands.list` and `types.list`, and run multi-step updates atomically via `batch`.
- Bounded inspection: `media.levels` returns a bounded `(peak, rms)` audio envelope over
  `[from_ns, to_ns]` (`1..10_000` points), and `frame.grab` extracts a single exact PNG
  frame at `at_ns` without rendering full sheets or MP4s.
- Local-only token discipline: `server.json` (mode `0600`) publishes `{pid, host, port,
  url, rpc_url, token, roots, started_at}`; `/api/rpc` checks `Authorization: Bearer <token>`
  in constant time.
- Clean dependency boundary: this module never imports `film.cutroom`; the server wires a
  small handler registry into `dispatch_rpc`.
"""
from __future__ import annotations

import json
import math
import os
import secrets
import struct
import subprocess
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import numpy as np

RPC_VERSION: str = "1.0"
MEDIA_TIMEOUT_S: int = 90
LEVELS_SAMPLE_RATE: int = 16000
MAX_LEVEL_POINTS: int = 10_000
DEFAULT_LEVEL_POINTS: int = 1000
MIN_FRAME_WIDTH: int = 64
MAX_FRAME_WIDTH: int = 3840
DEFAULT_FRAME_WIDTH: int = 1920
MAX_BATCH_COMMANDS: int = 64
SEC_NS: int = 1_000_000_000

type RpcErrorCode = Literal[
    "bad_params",
    "not_found",
    "conflict",
    "not_allowed",
    "failed",
    "unknown_method",
    "bad_json",
    "unauthorized",
]

ERROR_CODE_MAP: dict[str, RpcErrorCode] = {
    "bad_params": "bad_params",
    "not_found": "not_found",
    "conflict": "conflict",
    "not_allowed": "not_allowed",
    "failed": "failed",
    "unknown_method": "unknown_method",
    "bad_json": "bad_json",
    "unauthorized": "unauthorized",
}

ERROR_HTTP_STATUS: dict[RpcErrorCode, int] = {
    "bad_params": 400,
    "bad_json": 400,
    "unauthorized": 401,
    "not_allowed": 403,
    "not_found": 404,
    "unknown_method": 404,
    "conflict": 409,
    "failed": 500,
}


class RpcError(Exception):
    """Structured RPC error with a closed error-code union and HTTP status."""

    def __init__(self, code: RpcErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: RpcErrorCode = code
        self.message: str = message
        self.status: int = ERROR_HTTP_STATUS[code]

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


# ---------------------------------------------------------------------------
# Strict boundary parsers
# ---------------------------------------------------------------------------


def req_str(params: Mapping[str, object], key: str, *, allow_empty: bool = False) -> str:
    if key not in params:
        raise RpcError("bad_params", f"Missing required parameter `{key}`")
    val = params[key]
    if not isinstance(val, str):
        raise RpcError("bad_params", f"Parameter `{key}` must be a string")
    if not allow_empty and not val.strip():
        raise RpcError("bad_params", f"Parameter `{key}` must be non-empty")
    return val


def opt_str(params: Mapping[str, object], key: str) -> str | None:
    if key not in params or params[key] is None:
        return None
    val = params[key]
    if not isinstance(val, str):
        raise RpcError("bad_params", f"Parameter `{key}` must be a string")
    return val


def req_int(params: Mapping[str, object], key: str) -> int:
    if key not in params:
        raise RpcError("bad_params", f"Missing required parameter `{key}`")
    val = params[key]
    if isinstance(val, bool) or not isinstance(val, int):
        raise RpcError("bad_params", f"Parameter `{key}` must be an integer")
    return val


def opt_int(params: Mapping[str, object], key: str) -> int | None:
    if key not in params or params[key] is None:
        return None
    val = params[key]
    if isinstance(val, bool) or not isinstance(val, int):
        raise RpcError("bad_params", f"Parameter `{key}` must be an integer")
    return val


def opt_float(params: Mapping[str, object], key: str) -> float | None:
    if key not in params or params[key] is None:
        return None
    val = params[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise RpcError("bad_params", f"Parameter `{key}` must be a number")
    out = float(val)
    if not math.isfinite(out):
        raise RpcError("bad_params", f"Parameter `{key}` must be finite")
    return out


def opt_bool(params: Mapping[str, object], key: str) -> bool | None:
    if key not in params or params[key] is None:
        return None
    val = params[key]
    if not isinstance(val, bool):
        raise RpcError("bad_params", f"Parameter `{key}` must be a boolean")
    return val


def opt_list(params: Mapping[str, object], key: str) -> list[object] | None:
    if key not in params or params[key] is None:
        return None
    val = params[key]
    if not isinstance(val, list):
        raise RpcError("bad_params", f"Parameter `{key}` must be an array")
    return list(val)


# ---------------------------------------------------------------------------
# Bounded Media Inspection: `media.levels` & `frame.grab`
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MediaLevels:
    from_ns: int
    to_ns: int
    duration_ns: int
    sample_rate: int
    has_audio: bool
    max_peak: float
    mean_rms: float
    peak: tuple[float, ...]
    rms: tuple[float, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "from_ns": self.from_ns,
            "to_ns": self.to_ns,
            "duration_ns": self.duration_ns,
            "sample_rate": self.sample_rate,
            "has_audio": self.has_audio,
            "points": len(self.peak),
            "max_peak": self.max_peak,
            "mean_rms": self.mean_rms,
            "peak": list(self.peak),
            "rms": list(self.rms),
        }


@dataclass(frozen=True)
class GrabbedFrame:
    path: Path
    at_ns: int
    actual_time_s: float
    width: int
    height: int
    size_bytes: int
    cached: bool

    def to_dict(self, *, rel_path: str | None = None, url: str | None = None, version: int | None = None) -> dict[str, object]:
        out: dict[str, object] = {
            "path": str(self.path),
            "at_ns": self.at_ns,
            "actual_time_s": self.actual_time_s,
            "width": self.width,
            "height": self.height,
            "size_bytes": self.size_bytes,
            "cached": self.cached,
        }
        if version is not None:
            out["version"] = version
        if rel_path is not None:
            out["rel_path"] = rel_path
        if url is not None:
            out["url"] = url
        return out


def _probe_media_duration_and_audio(media_path: Path) -> tuple[float, bool]:
    """Return `(duration_s, has_audio_stream)` for `media_path` via ffprobe."""
    if not media_path.is_file():
        raise RpcError("not_found", f"Media file not found: {media_path}")
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type",
                "-of",
                "json",
                str(media_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RpcError("failed", f"ffprobe failed for {media_path.name}: {exc}") from exc

    if res.returncode != 0:
        detail = res.stderr.strip() or f"exit {res.returncode}"
        raise RpcError("failed", f"ffprobe failed for {media_path.name}: {detail}")

    try:
        parsed: object = json.loads(res.stdout or "{}")
    except ValueError as exc:
        raise RpcError("failed", f"Invalid ffprobe JSON for {media_path.name}") from exc

    duration_s = 0.0
    has_audio = False
    if isinstance(parsed, dict):
        fmt = parsed.get("format")
        if isinstance(fmt, dict):
            dur_raw = fmt.get("duration")
            if isinstance(dur_raw, str):
                try:
                    duration_s = max(0.0, float(dur_raw))
                except ValueError:
                    duration_s = 0.0
        streams = parsed.get("streams")
        if isinstance(streams, list):
            for st in streams:
                if isinstance(st, dict) and st.get("codec_type") == "audio":
                    has_audio = True
                    break
    return duration_s, has_audio


def extract_media_levels(
    media_path: Path,
    *,
    from_ns: int = 0,
    to_ns: int | None = None,
    points: int = DEFAULT_LEVEL_POINTS,
    sample_rate: int = LEVELS_SAMPLE_RATE,
) -> MediaLevels:
    """Compute bounded normalized `(peak, rms)` audio envelope over `[from_ns, to_ns]`."""
    if points < 1 or points > MAX_LEVEL_POINTS:
        raise RpcError("bad_params", f"`points` must be between 1 and {MAX_LEVEL_POINTS} (got {points})")
    if from_ns < 0:
        raise RpcError("bad_params", f"`from_ns` must be >= 0 (got {from_ns})")
    if sample_rate < 1000 or sample_rate > 96000:
        raise RpcError("bad_params", f"`sample_rate` out of range: {sample_rate}")

    duration_s, has_audio = _probe_media_duration_and_audio(media_path)
    duration_ns = round(duration_s * SEC_NS)
    eff_to_ns = duration_ns if to_ns is None else min(to_ns, duration_ns) if duration_ns > 0 else to_ns
    if to_ns is not None and to_ns <= from_ns:
        raise RpcError("bad_params", f"`to_ns` ({to_ns}) must be greater than `from_ns` ({from_ns})")
    if duration_ns > 0 and from_ns >= duration_ns:
        raise RpcError("bad_params", f"`from_ns` ({from_ns}) is at or past media duration ({duration_ns})")
    if eff_to_ns <= from_ns:
        return MediaLevels(
            from_ns=from_ns,
            to_ns=eff_to_ns,
            duration_ns=duration_ns,
            sample_rate=sample_rate,
            has_audio=has_audio,
            max_peak=0.0,
            mean_rms=0.0,
            peak=(),
            rms=(),
        )
    if not has_audio:
        return MediaLevels(
            from_ns=from_ns,
            to_ns=eff_to_ns,
            duration_ns=duration_ns,
            sample_rate=sample_rate,
            has_audio=False,
            max_peak=0.0,
            mean_rms=0.0,
            peak=(),
            rms=(),
        )

    span_s = (eff_to_ns - from_ns) / float(SEC_NS)
    start_s = from_ns / float(SEC_NS)
    try:
        res = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                f"{start_s:.6f}",
                "-t",
                f"{span_s:.6f}",
                "-i",
                str(media_path),
                "-vn",
                "-sn",
                "-dn",
                "-ac",
                "1",
                "-ar",
                str(sample_rate),
                "-f",
                "f32le",
                "pipe:1",
            ],
            capture_output=True,
            timeout=MEDIA_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RpcError("failed", f"ffmpeg audio decode failed: {exc}") from exc

    if res.returncode != 0:
        detail = res.stderr.decode("utf-8", errors="replace").strip() or f"exit {res.returncode}"
        raise RpcError("failed", f"ffmpeg audio decode failed: {detail}")

    raw_bytes = res.stdout
    usable_len = len(raw_bytes) - (len(raw_bytes) % 4)
    if usable_len == 0:
        return MediaLevels(
            from_ns=from_ns,
            to_ns=eff_to_ns,
            duration_ns=duration_ns,
            sample_rate=sample_rate,
            has_audio=True,
            max_peak=0.0,
            mean_rms=0.0,
            peak=(),
            rms=(),
        )

    samples = np.frombuffer(raw_bytes[:usable_len], dtype="<f4")
    samples = np.nan_to_num(samples, nan=0.0, posinf=1.0, neginf=-1.0)
    abs_samples = np.clip(np.abs(samples), 0.0, 1.0)
    sq_samples = abs_samples.astype(np.float64) ** 2
    n = int(abs_samples.shape[0])
    actual_points = min(points, n)

    peaks: list[float] = []
    rmss: list[float] = []
    for i in range(actual_points):
        lo = (i * n) // actual_points
        hi = max(lo + 1, ((i + 1) * n) // actual_points)
        hi = min(hi, n)
        pk = float(abs_samples[lo:hi].max())
        rm = float(math.sqrt(float(sq_samples[lo:hi].mean())))
        peaks.append(round(pk, 4))
        rmss.append(round(rm, 4))

    max_peak = round(float(abs_samples.max()), 4)
    mean_rms = round(float(math.sqrt(float(sq_samples.mean()))), 4)
    return MediaLevels(
        from_ns=from_ns,
        to_ns=eff_to_ns,
        duration_ns=duration_ns,
        sample_rate=sample_rate,
        has_audio=True,
        max_peak=max_peak,
        mean_rms=mean_rms,
        peak=tuple(peaks),
        rms=tuple(rmss),
    )


def _read_png_dimensions(path: Path) -> tuple[int, int]:
    """Read `(width, height)` from a PNG's 24-byte signature + IHDR header."""
    with path.open("rb") as fh:
        hdr = fh.read(24)
    if len(hdr) < 24 or hdr[:8] != b"\x89PNG\r\n\x1a\n" or hdr[12:16] != b"IHDR":
        raise RpcError("failed", f"Invalid PNG output: {path.name}")
    width, height = struct.unpack(">II", hdr[16:24])
    return int(width), int(height)


def grab_frame_png(
    video_path: Path,
    *,
    at_ns: int,
    out_path: Path,
    max_width: int = DEFAULT_FRAME_WIDTH,
    duration_s: float | None = None,
    cache_mtime: float | None = None,
) -> GrabbedFrame:
    """Extract one exact PNG frame at `at_ns` into `out_path` atomically."""
    if at_ns < 0:
        raise RpcError("bad_params", f"`at_ns` must be >= 0 (got {at_ns})")
    if max_width < MIN_FRAME_WIDTH or max_width > MAX_FRAME_WIDTH:
        raise RpcError(
            "bad_params",
            f"`max_width` must be between {MIN_FRAME_WIDTH} and {MAX_FRAME_WIDTH} (got {max_width})",
        )
    if not video_path.is_file():
        raise RpcError("not_found", f"Video file not found: {video_path}")

    if duration_s is None:
        duration_s, _ = _probe_media_duration_and_audio(video_path)

    requested_s = at_ns / float(SEC_NS)
    if duration_s > 0.0:
        seek_s = max(0.0, min(requested_s, max(0.0, duration_s - 0.017)))
    else:
        seek_s = max(0.0, requested_s)

    if (
        cache_mtime is not None
        and out_path.is_file()
        and out_path.stat().st_mtime >= cache_mtime
        and out_path.stat().st_size > 24
    ):
        w, h = _read_png_dimensions(out_path)
        return GrabbedFrame(
            path=out_path,
            at_ns=at_ns,
            actual_time_s=round(seek_s, 6),
            width=w,
            height=h,
            size_bytes=out_path.stat().st_size,
            cached=True,
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".frame-", suffix=".png", dir=str(out_path.parent))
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
                f"{seek_s:.6f}",
                "-i",
                str(video_path),
                "-vf",
                f"scale='min({max_width},iw)':-2",
                "-frames:v",
                "1",
                str(tmp_path),
            ],
            capture_output=True,
            timeout=MEDIA_TIMEOUT_S,
            check=False,
        )
        if res.returncode != 0 or not tmp_path.is_file() or tmp_path.stat().st_size <= 24:
            detail = res.stderr.decode("utf-8", errors="replace").strip() or f"exit {res.returncode}"
            raise RpcError("failed", f"ffmpeg frame grab failed at {seek_s:.3f}s: {detail}")
        w, h = _read_png_dimensions(tmp_path)
        os.replace(tmp_path, out_path)
        return GrabbedFrame(
            path=out_path,
            at_ns=at_ns,
            actual_time_s=round(seek_s, 6),
            width=w,
            height=h,
            size_bytes=out_path.stat().st_size,
            cached=False,
        )
    finally:
        tmp_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Self-describing Schema Catalog (`commands.list` & `types.list`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RpcParamSpec:
    name: str
    type: str
    required: bool
    description: str

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "type": self.type,
            "required": self.required,
            "description": self.description,
        }


@dataclass(frozen=True)
class RpcCommandSpec:
    name: str
    description: str
    parameters: tuple[RpcParamSpec, ...]
    returns: str
    mutates: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": [p.to_dict() for p in self.parameters],
            "returns": self.returns,
            "mutates": self.mutates,
        }


@dataclass(frozen=True)
class RpcTypeField:
    name: str
    type: str

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "type": self.type}


@dataclass(frozen=True)
class RpcTypeSpec:
    name: str
    kind: Literal["object", "enum"]
    fields: tuple[RpcTypeField, ...] = ()
    values: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        out: dict[str, object] = {"name": self.name, "kind": self.kind}
        if self.kind == "object":
            out["fields"] = [f.to_dict() for f in self.fields]
        else:
            out["values"] = list(self.values)
        return out


COMMANDS: tuple[RpcCommandSpec, ...] = (
    RpcCommandSpec(
        name="ping",
        description="Liveness check. Replies with \"pong\".",
        parameters=(),
        returns="string",
        mutates=False,
    ),
    RpcCommandSpec(
        name="app.info",
        description="Return Cutroom server version, PID, roots, film count, and RPC protocol version.",
        parameters=(),
        returns="AppInfo",
        mutates=False,
    ),
    RpcCommandSpec(
        name="commands.list",
        description="Return self-describing command specifications (optionally filtered by prefix).",
        parameters=(
            RpcParamSpec("prefix", "string", False, "Only return commands whose name starts with this prefix."),
        ),
        returns="[]Command",
        mutates=False,
    ),
    RpcCommandSpec(
        name="types.list",
        description="Return reply object and enum schemas referenced by commands.list.",
        parameters=(
            RpcParamSpec("name", "string", False, "Only return the type with this exact name."),
        ),
        returns="[]Type",
        mutates=False,
    ),
    RpcCommandSpec(
        name="batch",
        description=(
            f"Run 1..{MAX_BATCH_COMMANDS} commands sequentially; stops at the first error. "
            "Nested `batch` calls are rejected."
        ),
        parameters=(
            RpcParamSpec("commands", "[]BatchCall", True, "Ordered list of {method, params?} calls."),
        ),
        returns="BatchResult",
        mutates=True,
    ),
    RpcCommandSpec(
        name="films.list",
        description="List discovered films in Cutroom's roots, sorted by review priority.",
        parameters=(
            RpcParamSpec("status", "RoundStatus", False, "Filter to films with this exact status."),
            RpcParamSpec("brief", "boolean", False, "If true, return compact {slug, title, status, latest_version, duration_s} items."),
        ),
        returns="[]FleetFilm",
        mutates=False,
    ),
    RpcCommandSpec(
        name="fleet.refresh",
        description="Force an immediate rescan of film roots and broadcast SSE updates if anything changed.",
        parameters=(),
        returns="[]FleetFilm",
        mutates=False,
    ),
    RpcCommandSpec(
        name="film.get",
        description="Return full room payload for one film (versions, transcript, diff spans, notes, decisions).",
        parameters=(
            RpcParamSpec("slug", "string", True, "Film slug from films.list."),
            RpcParamSpec("version", "integer", False, "Version number to inspect (default: latest)."),
            RpcParamSpec("compare_from", "integer", False, "Baseline version for diff spans."),
        ),
        returns="object",
        mutates=False,
    ),
    RpcCommandSpec(
        name="film.diff",
        description="Compute or load cached visual/transcript diff spans between two versions of a film.",
        parameters=(
            RpcParamSpec("slug", "string", True, "Film slug."),
            RpcParamSpec("from_version", "integer", True, "Baseline version number."),
            RpcParamSpec("to_version", "integer", True, "Target version number."),
        ),
        returns="FilmDiff",
        mutates=False,
    ),
    RpcCommandSpec(
        name="media.levels",
        description=(
            f"Return bounded normalized (peak, rms) audio envelope over [from_ns, to_ns] "
            f"(1..{MAX_LEVEL_POINTS} points, default {DEFAULT_LEVEL_POINTS}) for verifying speech valleys and foley."
        ),
        parameters=(
            RpcParamSpec("slug", "string", True, "Film slug."),
            RpcParamSpec("version", "integer", False, "Version number (default: latest)."),
            RpcParamSpec("from_ns", "integer", False, "Window start in nanoseconds (default: 0)."),
            RpcParamSpec("to_ns", "integer", False, "Window end in nanoseconds (default: media end)."),
            RpcParamSpec("points", "integer", False, f"Number of buckets in 1..{MAX_LEVEL_POINTS} (default: {DEFAULT_LEVEL_POINTS})."),
        ),
        returns="MediaLevels",
        mutates=False,
    ),
    RpcCommandSpec(
        name="frame.grab",
        description="Extract and cache one exact PNG frame at `at_ns` (or `time_s`) without building a full sheet or MP4.",
        parameters=(
            RpcParamSpec("slug", "string", True, "Film slug."),
            RpcParamSpec("at_ns", "integer", False, "Timestamp in nanoseconds (supply at_ns or time_s)."),
            RpcParamSpec("time_s", "number", False, "Timestamp in seconds (convenience alias for at_ns)."),
            RpcParamSpec("version", "integer", False, "Version number (default: latest)."),
            RpcParamSpec("max_width", "integer", False, f"Maximum width in pixels ({MIN_FRAME_WIDTH}..{MAX_FRAME_WIDTH}, default: {DEFAULT_FRAME_WIDTH})."),
        ),
        returns="GrabbedFrame",
        mutates=False,
    ),
    RpcCommandSpec(
        name="notes.list",
        description="List review notes for a film, with optional version, resolved, time-window, and brief filters.",
        parameters=(
            RpcParamSpec("slug", "string", True, "Film slug."),
            RpcParamSpec("version", "integer", False, "Filter to notes pinned to this version."),
            RpcParamSpec("resolved", "boolean", False, "Filter by resolved state."),
            RpcParamSpec("from_ns", "integer", False, "Include notes at or after this nanosecond timestamp."),
            RpcParamSpec("to_ns", "integer", False, "Include notes before this nanosecond timestamp."),
            RpcParamSpec("brief", "boolean", False, "If true, return compact {id, version, time_s, resolved, author, body} items."),
        ),
        returns="[]ReviewNote",
        mutates=False,
    ),
    RpcCommandSpec(
        name="note.add",
        description="Add a timestamped review note (with optional drawn shapes) and broadcast live SSE update.",
        parameters=(
            RpcParamSpec("slug", "string", True, "Film slug."),
            RpcParamSpec("body", "string", False, "Note text (required unless shapes are provided)."),
            RpcParamSpec("time_s", "number", False, "Timestamp in seconds (default: 0.0; alternative: at_ns)."),
            RpcParamSpec("at_ns", "integer", False, "Timestamp in nanoseconds."),
            RpcParamSpec("end_s", "number", False, "Optional range end in seconds."),
            RpcParamSpec("quote", "string", False, "Optional transcript quote."),
            RpcParamSpec("author", "string", False, "Author label (default: Patrik)."),
            RpcParamSpec("version", "integer", False, "Version number (default: latest)."),
            RpcParamSpec("shapes", "array", False, "Optional vector annotation shapes (freehand/box/line/arrow)."),
            RpcParamSpec("expected_revision", "integer", False, "Optimistic concurrency revision guard."),
        ),
        returns="NoteMutation",
        mutates=True,
    ),
    RpcCommandSpec(
        name="note.update",
        description="Update a note's resolved flag, body, or append a reply.",
        parameters=(
            RpcParamSpec("slug", "string", True, "Film slug."),
            RpcParamSpec("note_id", "string", True, "Note identifier."),
            RpcParamSpec("resolved", "boolean", False, "Set resolved state."),
            RpcParamSpec("body", "string", False, "Replace note body."),
            RpcParamSpec("reply_body", "string", False, "Append a reply message."),
            RpcParamSpec("reply_author", "string", False, "Author for appended reply (default: Patrik)."),
            RpcParamSpec("expected_revision", "integer", False, "Optimistic concurrency revision guard."),
        ),
        returns="StateMutation",
        mutates=True,
    ),
    RpcCommandSpec(
        name="note.delete",
        description="Delete a note and any associated composited drawing PNG.",
        parameters=(
            RpcParamSpec("slug", "string", True, "Film slug."),
            RpcParamSpec("note_id", "string", True, "Note identifier."),
        ),
        returns="StateMutation",
        mutates=True,
    ),
    RpcCommandSpec(
        name="status.set",
        description="Set a film's review status (writes his-notes.md & fires hooks on `feedback_ready`, builds delivery assets on `approved`).",
        parameters=(
            RpcParamSpec("slug", "string", True, "Film slug."),
            RpcParamSpec("status", "RoundStatus", True, "New status."),
            RpcParamSpec("expected_revision", "integer", False, "Optimistic concurrency revision guard."),
        ),
        returns="StatusMutation",
        mutates=True,
    ),
    RpcCommandSpec(
        name="decision.pick",
        description="Record one or more picked options (and optional guidance) on a decision card.",
        parameters=(
            RpcParamSpec("slug", "string", True, "Film slug."),
            RpcParamSpec("decision_id", "string", True, "Decision card id."),
            RpcParamSpec("picked", "[]string", True, "Option id(s) selected."),
            RpcParamSpec("guidance", "string", False, "Optional guidance note."),
            RpcParamSpec("expected_revision", "integer", False, "Optimistic concurrency revision guard."),
        ),
        returns="StateMutation",
        mutates=True,
    ),
)

TYPES: tuple[RpcTypeSpec, ...] = (
    RpcTypeSpec(
        name="RoundStatus",
        kind="enum",
        values=("agent_editing", "needs_review", "feedback_ready", "on_hold", "approved"),
    ),
    RpcTypeSpec(
        name="RpcErrorCode",
        kind="enum",
        values=(
            "bad_params",
            "not_found",
            "conflict",
            "not_allowed",
            "failed",
            "unknown_method",
            "bad_json",
            "unauthorized",
        ),
    ),
    RpcTypeSpec(
        name="AppInfo",
        kind="object",
        fields=(
            RpcTypeField("rpc_version", "string"),
            RpcTypeField("pid", "integer"),
            RpcTypeField("roots", "[]string"),
            RpcTypeField("film_count", "integer"),
            RpcTypeField("single_film_mode", "boolean"),
        ),
    ),
    RpcTypeSpec(
        name="Parameter",
        kind="object",
        fields=(
            RpcTypeField("name", "string"),
            RpcTypeField("type", "string"),
            RpcTypeField("required", "boolean"),
            RpcTypeField("description", "string"),
        ),
    ),
    RpcTypeSpec(
        name="Command",
        kind="object",
        fields=(
            RpcTypeField("name", "string"),
            RpcTypeField("description", "string"),
            RpcTypeField("parameters", "[]Parameter"),
            RpcTypeField("returns", "string"),
            RpcTypeField("mutates", "boolean"),
        ),
    ),
    RpcTypeSpec(
        name="TypeField",
        kind="object",
        fields=(
            RpcTypeField("name", "string"),
            RpcTypeField("type", "string"),
        ),
    ),
    RpcTypeSpec(
        name="Type",
        kind="object",
        fields=(
            RpcTypeField("name", "string"),
            RpcTypeField("kind", "string"),
            RpcTypeField("fields", "[]TypeField"),
            RpcTypeField("values", "[]string"),
        ),
    ),
    RpcTypeSpec(
        name="BatchCall",
        kind="object",
        fields=(
            RpcTypeField("method", "string"),
            RpcTypeField("params", "object"),
        ),
    ),
    RpcTypeSpec(
        name="BatchResult",
        kind="object",
        fields=(
            RpcTypeField("ok", "boolean"),
            RpcTypeField("completed", "integer"),
            RpcTypeField("results", "[]object"),
        ),
    ),
    RpcTypeSpec(
        name="FleetFilm",
        kind="object",
        fields=(
            RpcTypeField("slug", "string"),
            RpcTypeField("title", "string"),
            RpcTypeField("status", "RoundStatus"),
            RpcTypeField("latest_version", "integer"),
            RpcTypeField("duration_s", "number"),
            RpcTypeField("open_note_count", "integer"),
            RpcTypeField("pending_decision_count", "integer"),
        ),
    ),
    RpcTypeSpec(
        name="DiffSpan",
        kind="object",
        fields=(
            RpcTypeField("id", "string"),
            RpcTypeField("start_s", "number"),
            RpcTypeField("end_s", "number"),
            RpcTypeField("kind", "string"),
            RpcTypeField("summary", "string"),
        ),
    ),
    RpcTypeSpec(
        name="FilmDiff",
        kind="object",
        fields=(
            RpcTypeField("slug", "string"),
            RpcTypeField("from", "integer"),
            RpcTypeField("to", "integer"),
            RpcTypeField("spans", "[]DiffSpan"),
        ),
    ),
    RpcTypeSpec(
        name="MediaLevels",
        kind="object",
        fields=(
            RpcTypeField("slug", "string"),
            RpcTypeField("version", "integer"),
            RpcTypeField("from_ns", "integer"),
            RpcTypeField("to_ns", "integer"),
            RpcTypeField("duration_ns", "integer"),
            RpcTypeField("sample_rate", "integer"),
            RpcTypeField("has_audio", "boolean"),
            RpcTypeField("points", "integer"),
            RpcTypeField("max_peak", "number"),
            RpcTypeField("mean_rms", "number"),
            RpcTypeField("peak", "[]number"),
            RpcTypeField("rms", "[]number"),
        ),
    ),
    RpcTypeSpec(
        name="GrabbedFrame",
        kind="object",
        fields=(
            RpcTypeField("slug", "string"),
            RpcTypeField("version", "integer"),
            RpcTypeField("path", "string"),
            RpcTypeField("rel_path", "string"),
            RpcTypeField("url", "string"),
            RpcTypeField("at_ns", "integer"),
            RpcTypeField("actual_time_s", "number"),
            RpcTypeField("width", "integer"),
            RpcTypeField("height", "integer"),
            RpcTypeField("size_bytes", "integer"),
            RpcTypeField("cached", "boolean"),
        ),
    ),
    RpcTypeSpec(
        name="ReviewNote",
        kind="object",
        fields=(
            RpcTypeField("id", "string"),
            RpcTypeField("version", "integer"),
            RpcTypeField("time_s", "number"),
            RpcTypeField("end_s", "number"),
            RpcTypeField("quote", "string"),
            RpcTypeField("body", "string"),
            RpcTypeField("author", "string"),
            RpcTypeField("resolved", "boolean"),
            RpcTypeField("drawing_path", "string"),
            RpcTypeField("created_at", "string"),
        ),
    ),
    RpcTypeSpec(
        name="NoteMutation",
        kind="object",
        fields=(
            RpcTypeField("note", "ReviewNote"),
            RpcTypeField("state", "object"),
        ),
    ),
    RpcTypeSpec(
        name="StateMutation",
        kind="object",
        fields=(RpcTypeField("state", "object"),),
    ),
    RpcTypeSpec(
        name="StatusMutation",
        kind="object",
        fields=(
            RpcTypeField("state", "object"),
            RpcTypeField("his_notes_path", "string"),
            RpcTypeField("hook_triggered", "boolean"),
            RpcTypeField("delivery", "[]object"),
        ),
    ),
)

COMMAND_NAMES: frozenset[str] = frozenset(c.name for c in COMMANDS)

type RpcHandler = Callable[[Mapping[str, object]], object]


def list_commands(prefix: str | None = None) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for spec in COMMANDS:
        if prefix is not None and not spec.name.startswith(prefix):
            continue
        out.append(spec.to_dict())
    return out


def list_types(name: str | None = None) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for spec in TYPES:
        if name is not None and spec.name != name:
            continue
        out.append(spec.to_dict())
    return out


def dispatch_rpc(
    method: str,
    params: Mapping[str, object],
    handlers: Mapping[str, RpcHandler],
    *,
    allow_batch: bool = True,
) -> object:
    """Dispatch one RPC command (including built-in introspection and `batch`)."""
    if method == "ping":
        return "pong"
    if method == "commands.list":
        return list_commands(opt_str(params, "prefix"))
    if method == "types.list":
        return list_types(opt_str(params, "name"))
    if method == "batch":
        if not allow_batch:
            raise RpcError("bad_params", "Nested `batch` calls are not allowed")
        raw_cmds = opt_list(params, "commands")
        if raw_cmds is None or len(raw_cmds) == 0:
            raise RpcError("bad_params", "`batch` requires a non-empty `commands` array")
        if len(raw_cmds) > MAX_BATCH_COMMANDS:
            raise RpcError("bad_params", f"`batch` accepts at most {MAX_BATCH_COMMANDS} commands")
        results: list[dict[str, object]] = []
        completed = 0
        for idx, item in enumerate(raw_cmds):
            if not isinstance(item, dict):
                raise RpcError("bad_params", f"commands[{idx}] must be an object with `method`")
            sub_method = item.get("method")
            if not isinstance(sub_method, str) or not sub_method.strip():
                raise RpcError("bad_params", f"commands[{idx}].method must be a non-empty string")
            sub_params_raw = item.get("params", {})
            if sub_params_raw is None:
                sub_params_raw = {}
            if not isinstance(sub_params_raw, dict):
                raise RpcError("bad_params", f"commands[{idx}].params must be an object")
            try:
                res = dispatch_rpc(sub_method, sub_params_raw, handlers, allow_batch=False)
                results.append({"method": sub_method, "result": res})
                completed += 1
            except RpcError as exc:
                results.append({"method": sub_method, "error": exc.to_dict()})
                return {"ok": False, "completed": completed, "results": results}
        return {"ok": True, "completed": completed, "results": results}

    handler = handlers.get(method)
    if handler is None:
        raise RpcError("unknown_method", f"Unknown RPC method: {method!r}")
    return handler(params)


# ---------------------------------------------------------------------------
# Local discovery file (`server.json`, mode 0600) & zero-dependency client
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ControlServerInfo:
    pid: int
    host: str
    port: int
    url: str
    rpc_url: str
    token: str
    roots: tuple[str, ...]
    started_at: str

    def to_dict(self) -> dict[str, object]:
        return {
            "pid": self.pid,
            "host": self.host,
            "port": self.port,
            "url": self.url,
            "rpc_url": self.rpc_url,
            "token": self.token,
            "roots": list(self.roots),
            "started_at": self.started_at,
        }


def default_control_file_path() -> Path:
    """Default per-user location for Cutroom's `server.json` discovery file."""
    override = os.environ.get("CUTROOM_CONTROL_FILE", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if runtime_dir:
        return Path(runtime_dir) / "cutroom" / "server.json"
    return Path(tempfile.gettempdir()) / f"cutroom-{os.getuid()}" / "server.json"


def write_control_file(path: Path, info: ControlServerInfo) -> Path:
    """Write `server.json` atomically with `0o600` permissions (owner-read/write only)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(info.to_dict(), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".server-", suffix=".json", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except OSError:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return path


def remove_control_file(path: Path, *, expected_token: str) -> None:
    """Remove `server.json` only if it still matches this server's token."""
    try:
        if not path.is_file():
            return
        parsed: object = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(parsed, dict) and parsed.get("token") == expected_token:
            path.unlink(missing_ok=True)
    except (OSError, ValueError):
        return


def read_control_file(path: Path | None = None) -> ControlServerInfo:
    """Load and validate Cutroom's `server.json` discovery file."""
    target = default_control_file_path() if path is None else path.expanduser().resolve()
    if not target.is_file():
        raise RpcError("not_found", f"Cutroom control file not found: {target} (is `film cutroom serve` running?)")
    try:
        parsed: object = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RpcError("bad_json", f"Invalid control file {target}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise RpcError("bad_json", f"Control file {target} must be a JSON object")

    pid = req_int(parsed, "pid")
    host = req_str(parsed, "host")
    port = req_int(parsed, "port")
    url = req_str(parsed, "url")
    rpc_url = req_str(parsed, "rpc_url")
    token = req_str(parsed, "token")
    started_at = req_str(parsed, "started_at")
    roots_raw = opt_list(parsed, "roots") or []
    roots = tuple(r for r in roots_raw if isinstance(r, str))
    return ControlServerInfo(
        pid=pid,
        host=host,
        port=port,
        url=url,
        rpc_url=rpc_url,
        token=token,
        roots=roots,
        started_at=started_at,
    )


def make_control_info(
    *,
    host: str,
    port: int,
    token: str,
    roots: Sequence[Path],
) -> ControlServerInfo:
    local_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    base_url = f"http://{local_host}:{port}"
    return ControlServerInfo(
        pid=os.getpid(),
        host=local_host,
        port=port,
        url=base_url,
        rpc_url=f"{base_url}/api/rpc",
        token=token,
        roots=tuple(str(p.resolve()) for p in roots),
        started_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


def verify_bearer_token(auth_header: str | None, expected_token: str) -> bool:
    """Verify `Authorization: Bearer <token>` using constant-time comparison."""
    prefix = "Bearer "
    if auth_header is None or not auth_header.startswith(prefix):
        return False
    supplied = auth_header[len(prefix) :].strip()
    if not supplied:
        return False
    return secrets.compare_digest(supplied, expected_token)


class CutroomClient:
    """Zero-dependency stdlib client for Cutroom's self-describing `/api/rpc` endpoint."""

    def __init__(self, rpc_url: str, token: str, *, timeout_s: float = 30.0) -> None:
        self.rpc_url: str = rpc_url
        self.token: str = token
        self.timeout_s: float = timeout_s

    @classmethod
    def from_control_file(cls, path: Path | None = None, *, timeout_s: float = 30.0) -> CutroomClient:
        info = read_control_file(path)
        return cls(info.rpc_url, info.token, timeout_s=timeout_s)

    def call(self, method: str, params: Mapping[str, object] | None = None) -> object:
        payload = json.dumps(
            {"method": method, "params": dict(params) if params is not None else {}},
            ensure_ascii=False,
        ).encode("utf-8")
        req = urllib.request.Request(
            self.rpc_url,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.token}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", errors="replace")
        except urllib.error.URLError as exc:
            raise RpcError("failed", f"Could not reach Cutroom RPC at {self.rpc_url}: {exc}") from exc

        try:
            parsed: object = json.loads(raw)
        except ValueError as exc:
            raise RpcError("bad_json", f"Invalid JSON response from Cutroom RPC: {raw[:200]}") from exc
        if not isinstance(parsed, dict):
            raise RpcError("bad_json", "Cutroom RPC reply must be a JSON object")
        err_obj = parsed.get("error")
        if isinstance(err_obj, dict):
            code_raw = err_obj.get("code", "failed")
            msg_raw = err_obj.get("message", "RPC call failed")
            code: RpcErrorCode = (
                ERROR_CODE_MAP.get(code_raw, "failed")
                if isinstance(code_raw, str)
                else "failed"
            )
            raise RpcError(code, str(msg_raw))
        return parsed.get("result")

    def batch(self, commands: Sequence[Mapping[str, object]]) -> object:
        return self.call("batch", {"commands": [dict(c) for c in commands]})
