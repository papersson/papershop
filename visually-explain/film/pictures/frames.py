"""Frames: a timeline to pixels to a chapter's video, on every core, with no browser.

A chapter is cut only at sentence start frames (plus chapter lead-in and alignment tail) and every
two seconds (60 frames) counted from each sentence's start. Each piece is keyed on its frames' SVGs
(with fonts, tool identities, and encoder flags) and stored as a closed-GOP H.264 elementary stream
(`.h264`). Cache misses run in parallel through `film-raster` (resvg, fonts in memory) into x264
closed-GOP `.h264`, and the chapter's pieces concatenate as raw bytes and mux once with stream copy.
The measurements behind every choice: ~/drafts/studio-rewrite/spikes/raster.md.
"""
from __future__ import annotations

import contextvars
import fcntl
import hashlib
import io
import json
import math
import multiprocessing as mp
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
from collections.abc import Callable, Generator, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from multiprocessing.connection import Connection, wait
from pathlib import Path
from typing import TypedDict
from xml.sax.saxutils import escape

import numpy as np

from .. import cast, screens
from . import stage
from .stage import FPS, HEIGHT, WIDTH, Timeline

FONTS = screens.FONTS  # Geist and Geist Mono, 400 500 600 and 400 500: what a screen's text is measured by
# A segment's one raster thread is its bottleneck, so more, shorter segments than the spike's 20 x 90
# frames: on z840's 40 threads, 30 at a time of 60 frames made a minute in 2.8-3.0 s against 3.2-3.3 s
# (five minutes at once: 12.2-13.6 s either way, the machine is full). A keyframe every 2 s: +4 % bytes.
SEGMENT = 60
WORKERS = max(1, (os.cpu_count() or 4) * 3 // 4)
SR = 24000  # the voice's sample rate; chapter audio is encoded at it
AAC = 1024  # samples in an AAC packet, and the encoder's priming at the start of every file
SAMPLES_PER_FRAME = SR // FPS
ALIGN = AAC // math.gcd(AAC, SAMPLES_PER_FRAME)  # 32 frames: the shortest chapter whose audio fills whole packets
KEY_SAMPLES = int(0.26 * SR)  # longest bundled whole stroke, including its tail

FFMPEG = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
RAW = ["-f", "rawvideo", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS)]
# ultrafast: the fastest preset and, at crf 20, the most faithful to the frames (spike: 63 dB PSNR). The
# colour tags go to x264 itself: ffmpeg 8's -color_primaries and -color_trc do not reach a raw input's stream.
X264 = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-threads", "2",
        "-x264-params", "open-gop=0:colorprim=bt709:transfer=bt709:colormatrix=bt709:range=tv"]
TOOL_NAMES = ("ffmpeg", "film-raster", "ffprobe")


type FrameFn = Callable[[Timeline, dict[str, cast.Drawing], int], str]
type _HashItem = tuple[int, int, int]
type _HashResult = tuple[int, str, tuple[int, int], bool]
type _HashJob = tuple[Timeline, dict[str, cast.Drawing], FrameFn, Path, str, frozenset[str]]
type _EncodeItem = tuple[str, int, int]
type _EncodeJob = tuple[Timeline, dict[str, cast.Drawing], FrameFn, Path, str, str]


class PieceMeta(TypedDict):
    bytes: int
    frames: int


@dataclass(frozen=True)
class Tool:
    """One resolved external binary: its absolute path, cheap stable identity, and pinned stat."""
    name: str
    path: str | None
    identity: str
    stat: tuple[int, int, int, int] | None = None


class ToolChangedError(RuntimeError):
    """A pinned external tool binary changed on disk while a build was in progress."""


_PINNED_TOOLS: contextvars.ContextVar[dict[str, Tool] | None] = contextvars.ContextVar("pinned_tools", default=None)
_TOOL_HASHES: dict[tuple[str, int, int, int, int], str] = {}


def _stat_sig(path: str | Path) -> tuple[int, int, int, int]:
    st = os.stat(path)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def _resolve_tool(name: str) -> Tool:
    """Resolve `name` honouring PATH order to an absolute path and cheap stable identity.
    Never invokes the binary; caches non-Nix digests by (path, dev, ino, size, mtime_ns)."""
    found = shutil.which(name)
    if found is None or not found:
        return Tool(name, None, f"missing:{name}")
    resolved = Path(found).resolve()
    path = str(resolved)
    st = resolved.stat()
    stat_sig = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    if path.startswith("/nix/store/"):
        return Tool(name, path, path, stat_sig)
    sig = (path, *stat_sig)
    digest = _TOOL_HASHES.get(sig)
    if digest is None:
        digest = hashlib.sha256(resolved.read_bytes()).hexdigest()[:32]
        _TOOL_HASHES[sig] = digest
    return Tool(name, path, digest, stat_sig)


def resolve_tools(names: tuple[str, ...] = TOOL_NAMES) -> dict[str, Tool]:
    """Resolve all external tools once for a build."""
    return {name: _resolve_tool(name) for name in names}


def verify_pinned_tools() -> None:
    """Compare each pinned tool's current stat (dev, inode, size, mtime_ns) against what was pinned;
    on any difference, fail with a single clear line so nothing further is published."""
    pinned = _PINNED_TOOLS.get()
    if pinned is None or not pinned:
        return
    for tool in pinned.values():
        if tool.path is None or tool.stat is None:
            continue
        try:
            now = _stat_sig(tool.path)
        except OSError:
            raise ToolChangedError(
                f"tool {tool.name} at {tool.path} disappeared during the build; rerun to build cleanly"
            ) from None
        if now != tool.stat:
            raise ToolChangedError(
                f"tool {tool.name} at {tool.path} changed during the build; rerun to build cleanly"
            )


@contextmanager
def pin_tools(tools: dict[str, Tool] | None = None) -> Generator[dict[str, Tool] | None]:
    """Pin resolved external tool paths and identities for the duration of one build."""
    token = _PINNED_TOOLS.set(resolve_tools() if tools is None else dict(tools))
    try:
        yield _PINNED_TOOLS.get()
        verify_pinned_tools()
    finally:
        _PINNED_TOOLS.reset(token)


def clear_tool_cache() -> None:
    _TOOL_HASHES.clear()


def _tool(name: str) -> Tool:
    pinned = _PINNED_TOOLS.get()
    if pinned is not None and name in pinned:
        return pinned[name]
    return _resolve_tool(name)


def tool_path(name: str) -> str:
    """Absolute path of `name` (pinned for the active build), falling back to `name` if missing."""
    return _tool(name).path or name


def tool_id(name: str) -> str:
    """Stable identity of `name` (pinned for the active build), using the same resolved path as execution."""
    return _tool(name).identity


def _ffmpeg_cmd(ffmpeg_bin: str | None = None) -> list[str]:
    return [ffmpeg_bin or tool_path("ffmpeg"), "-v", "error", "-nostdin", "-y"]


def fps_of(timeline: Timeline) -> int:
    """Frame rate of `timeline` (30 or 60)."""
    return timeline.fps


def segment_frames(fps: int = FPS) -> int:
    """Two-second segment size in frames (60 at 30 fps, 120 at 60 fps)."""
    return 2 * fps


def samples_per_frame(fps: int = FPS) -> int:
    """Audio samples per video frame at `fps` (800 at 30 fps, 400 at 60 fps)."""
    return SR // fps


def align_frames(fps: int = FPS) -> int:
    """Smallest whole frame count whose audio fills whole AAC packets (32 at 30 fps, 64 at 60 fps)."""
    spf = samples_per_frame(fps)
    return AAC // math.gcd(AAC, spf)


def raw_args(fps: int = FPS) -> list[str]:
    """Rawvideo input arguments for `ffmpeg` at `fps`."""
    return ["-f", "rawvideo", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(fps)]


def frame_count(timeline: Timeline) -> int:
    return round(timeline.seconds * fps_of(timeline))


def piece_env_key(code_digest: str, fonts_digest: str, *, fps: int = FPS) -> str:
    """Environment digest for cached video pieces: frames/raster code, font bytes, film-raster and
    ffmpeg identities, and x264/rawvideo flags — never position or start time in the chapter."""
    raw = RAW if fps == FPS else raw_args(fps)
    payload = [
        code_digest,
        fonts_digest,
        tool_id("film-raster"),
        tool_id("ffmpeg"),
        X264,
        raw,
        fps,
        WIDTH,
        HEIGHT,
    ]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()[:32]


def _piece_key(env_key: str, svgs: list[str]) -> str:
    """Content key for one video piece from its environment key and length-prefixed frame SVGs."""
    h = hashlib.sha256()
    h.update(env_key.encode() + b"\0")
    for svg in svgs:
        b = svg.encode()
        h.update(len(b).to_bytes(4, "little"))
        h.update(b)
    return h.hexdigest()[:32]


def piece_ranges(timeline: Timeline) -> tuple[list[tuple[int, int]], tuple[int, int] | None]:
    """Content-determined video piece boundaries for `timeline`: (body_pieces, tail).

    Boundaries fall only at sentence start frames (plus chapter lead-in before the first sentence
    and the ALIGN padding tail after the last sentence's hold), and every two seconds (60 frames at
    30 fps, 120 at 60 fps) counted from each sentence's start. When the timeline has no sentences,
    falls back to fixed two-second chunks."""
    fps = fps_of(timeline)
    seg = SEGMENT if fps == FPS else segment_frames(fps)
    n = frame_count(timeline)
    if n < 1:
        raise ValueError(f"a chapter of {timeline.seconds} s has no frames")
    if not timeline.sentences:
        return [(lo, min(lo + seg, n)) for lo in range(0, n, seg)], None

    def cut(a: int, b: int) -> list[tuple[int, int]]:
        return [(lo, min(lo + seg, b)) for lo in range(a, b, seg)] if b > a else []

    starts = [max(0, min(n, round(a * fps))) for a, _ in timeline.sentences]
    body: list[tuple[int, int]] = []
    body.extend(cut(0, starts[0]))
    for k in range(len(starts) - 1):
        body.extend(cut(starts[k], starts[k + 1]))
    last_start = starts[-1]
    hold_end = max(last_start, min(n, math.ceil((timeline.sentences[-1][1] + stage.HOLD) * fps - stage.EPS)))
    body.extend(cut(last_start, hold_end))
    if hold_end < n and (n - hold_end) <= seg:
        return body, (hold_end, n)
    body.extend(cut(hold_end, n))
    return body, None


def _concat_quote(path: Path) -> str:
    return "file '" + str(Path(path).resolve()).replace("'", "'\\''") + "'\n"


def _concat_h264(paths: list[Path], out: Path) -> None:
    """Concatenate raw closed-GOP Annex-B H.264 piece files into one elementary stream."""
    cache: dict[Path, bytes] = {}
    with open(out, "wb") as dst:
        for p in paths:
            data = cache.get(p)
            if data is None:
                data = p.read_bytes()
                if len(data) <= 512 * 1024:  # cache small/repeated pieces (e.g. 1-frame statics) in memory
                    cache[p] = data
            dst.write(data)


def _pack_batches[T](items: list[T], size_fn: Callable[[T], int], max_workers: int) -> list[list[T]]:
    """Pack `items` into up to `max_workers` balanced batches (LPT scheduling)."""
    if not items:
        return []
    n_buckets = min(max_workers, len(items))
    buckets: list[list[T]] = [[] for _ in range(n_buckets)]
    loads = [0] * n_buckets
    for item in sorted(items, key=size_fn, reverse=True):
        best = min(range(n_buckets), key=loads.__getitem__)
        buckets[best].append(item)
        loads[best] += size_fn(item)
    return [b for b in buckets if b]


def _committed_segments(cache_dir: Path) -> frozenset[str]:
    """Piece keys already referenced by committed entries in sibling `frames/` (`index.json` or
    legacy `meta.json` dirs). Those pieces are kept by Folder.tidy and must not be touched."""
    frames_dir = cache_dir.parent / "frames"
    if not frames_dir.is_dir():
        return frozenset()
    refs: set[str] = set()
    idx_path = frames_dir / "index.json"
    if idx_path.is_file():
        try:
            data = json.loads(idx_path.read_text())
        except (OSError, ValueError):
            data = None
        entries = data.get("entries") if isinstance(data, dict) else None
        if isinstance(entries, dict):
            for meta in entries.values():
                pieces = meta.get("pieces") if isinstance(meta, dict) else None
                if isinstance(pieces, list):
                    refs.update(pk for pk in pieces if isinstance(pk, str))
    for p in frames_dir.iterdir():
        if not p.is_dir():
            continue
        try:
            meta = json.loads((p / "meta.json").read_text())
        except (OSError, ValueError):
            continue
        pieces = meta.get("pieces") if isinstance(meta, dict) else None
        if isinstance(pieces, list):
            refs.update(pk for pk in pieces if isinstance(pk, str))
    return frozenset(refs)


def render_pieces(
    timeline: Timeline,
    drawings: dict[str, cast.Drawing],
    cache_dir: Path,
    env_key: str,
    frame: FrameFn = stage.frame,
    *,
    referenced: frozenset[str] | set[str] | None = None,
) -> tuple[list[str], list[tuple[int, int]]]:
    """Ensure every video piece of `timeline` exists as a closed-GOP `.h264` in `cache_dir`,
    hashing every piece's frame SVGs in parallel and rendering only unique cache misses on the
    worker pool.

    Returns (piece_keys, rendered_ranges): `piece_keys` lists the content keys to concatenate in
    order; `rendered_ranges` lists the sorted disjoint `[lo, hi)` frame ranges actually rastered
    and encoded in this call (empty when every piece hit the cache)."""
    body, tail = piece_ranges(timeline)
    cache_dir.mkdir(parents=True, exist_ok=True)
    raster_bin, ffmpeg_bin = tool_path("film-raster"), tool_path("ffmpeg")
    ref_keys = _committed_segments(cache_dir) if referenced is None else frozenset(referenced)
    items = list(body)
    if tail is not None:
        items.append(tail)

    # Pass 1: hash all pieces in parallel across balanced worker batches and identify unique cache misses.
    indexed: list[_HashItem] = [(idx, lo, hi) for idx, (lo, hi) in enumerate(items)]
    hash_batches = _pack_batches(indexed, lambda x: x[2] - x[1], WORKERS)
    batch_results = _run_fork(hash_batches, _hash_batch_worker, (timeline, drawings, frame, cache_dir, env_key, ref_keys))
    hashed_by_idx: dict[int, tuple[str, tuple[int, int], bool]] = {}
    for batch_res in batch_results:
        if not isinstance(batch_res, list):
            raise RuntimeError("frames: unexpected hash worker result")
        for row in batch_res:
            idx, key, enc_range, is_cached = row
            hashed_by_idx[int(idx)] = (str(key), (int(enc_range[0]), int(enc_range[1])), bool(is_cached))

    piece_keys: list[str] = []
    seen_miss: set[str] = set()
    todo: list[_EncodeItem] = []
    for idx in range(len(items)):
        key, enc_range, is_cached = hashed_by_idx[idx]
        piece_keys.append(key)
        if not is_cached and key not in seen_miss:
            seen_miss.add(key)
            todo.append((key, enc_range[0], enc_range[1]))

    # Pass 2: raster and encode only unique uncached pieces in LPT-balanced batches (up to WORKERS
    # parallel processes; 1 piece per worker uses zero-copy pipe directly into ffmpeg).
    if todo:
        enc_batches = _pack_batches(todo, lambda x: x[2] - x[1], WORKERS)
        _run_fork(enc_batches, _encode_batch_worker, (timeline, drawings, frame, cache_dir, raster_bin, ffmpeg_bin))
    verify_pinned_tools()
    rendered_ranges = sorted((lo, hi) for _, lo, hi in todo)
    return piece_keys, rendered_ranges


def render(
    timeline: Timeline,
    drawings: dict[str, cast.Drawing],
    out: Path,
    frame: FrameFn = stage.frame,
    *,
    piece_cache: Path | None = None,
    piece_env: str = "",
) -> None:
    """Write the chapter's picture to `out` (H.264, 1920x1080, a constant 30 frames a second, no
    audio). Pieces are cut at sentence boundaries (at most 60 frames each), encoded closed-GOP as
    Annex-B H.264, concatenated as raw bytes, and muxed once with stream copy."""
    n = frame_count(timeline)
    if n < 1:
        raise ValueError(f"a chapter of {timeline.seconds} s has no frames")
    ffmpeg_bin = tool_path("ffmpeg")
    with _work(out) as work:
        cache_dir = piece_cache if piece_cache is not None else (work / "pieces")
        env_key = piece_env if piece_cache is not None else "standalone"
        piece_keys, _ = render_pieces(timeline, drawings, cache_dir, env_key, frame=frame)
        paths = [cache_dir / f"{k}.h264" for k in piece_keys]
        _concat_h264(paths, work / "video.h264")
        _ffmpeg(
            "-r", str(fps_of(timeline)), "-f", "h264", "-i", work / "video.h264",
            "-map", "0:v", "-c", "copy", "-movflags", "+faststart", "-f", "mp4", work / "chapter.mp4",
            ffmpeg_bin=ffmpeg_bin,
        )
        verify_pinned_tools()
        _replace_if_changed(work / "chapter.mp4", out)


def still(timeline: Timeline, drawings: dict[str, cast.Drawing], seconds: float, out: Path,
          frame: FrameFn = stage.frame) -> None:
    """One frame as a PNG, for anyone who needs to look."""
    fps = fps_of(timeline)
    _png(frame(timeline, drawings, min(max(round(seconds * fps), 0), frame_count(timeline) - 1)), out)


# A sheet is three rows of three stills, each a third of the frame: the size a phone shows a film at, which
# the stage keeps every word legible at (stage.TEXT_MIN), so a model reading the sheet reads what a viewer would.
ACROSS = 3
SHEET = ACROSS * ACROSS


def sheet(svgs: list[str], first: int, out: Path, *, grayscale: bool = False) -> None:
    """Up to SHEET frames as one PNG of a frame's size, in rows, each numbered from `first` in its corner."""
    w, h, tiles = WIDTH / ACROSS, HEIGHT / ACROSS, []
    for k, svg in enumerate(svgs):
        x, y, inner = k % ACROSS * w, k // ACROSS * h, svg[svg.index(">") + 1:]
        tiles.append(f'<svg x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" viewBox="0 0 {WIDTH} {HEIGHT}">{inner}'
                     f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="none" stroke="#000" stroke-width="2"/>'
                     f'<rect x="{x:.1f}" y="{y:.1f}" width="64" height="44" fill="#000"/>'
                     f'<text x="{x + 32:.1f}" y="{y + 32:.1f}" font-size="30" font-weight="600" fill="#fff" '
                     f'text-anchor="middle">{first + k}</text>')
    doc = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">'
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#fff"/>{"".join(tiles)}</svg>'
    )
    if grayscale:
        _png(doc, out, grayscale=True)
    else:
        _png(doc, out)


# A QC sheet holds at most six frames (3 by 2) on a 1920x1080 canvas: each frame is 640x360 px
# (exact 1/3 scale, so 48 px film text stays readable) with an unobstructed label bar above it.
QC_ACROSS: int = 3
QC_DOWN: int = 2
QC_SHEET: int = QC_ACROSS * QC_DOWN
QC_LABEL_BAR: float = 48.0


_TAG_RE = re.compile(r"<(?![!/])[^>]+>")
_STYLE_RE = re.compile(r"(<style\b[^>]*>)(.*?)(</style>)", re.IGNORECASE | re.DOTALL)
_ID_ATTR_RE = re.compile(r"(?<=\s)(id\s*=\s*)([\"'])([^\"']+)\2")
_URL_REF_RE = re.compile(r"(url\(\s*[\"']?#)([^\"')\s]+)([\"']?\s*\))", re.IGNORECASE)
_HREF_REF_RE = re.compile(r"(?<=\s)((?:[A-Za-z_][\w.-]*:)?href\s*=\s*)([\"'])#([^\"']+)\2")


def _isolate_svg_ids(inner: str, prefix: str) -> str:
    """Prefix every SVG `id` in `inner` with `prefix` and rewrite references (`url(#id)`, `href`, `*:href`)."""
    defined: set[str] = set()
    for tag in _TAG_RE.finditer(inner):
        for m in _ID_ATTR_RE.finditer(tag.group(0)):
            defined.add(m.group(3))
    if not defined:
        return inner

    def _rewrite_url(m: re.Match[str]) -> str:
        ident = m.group(2)
        return f"{m.group(1)}{prefix}{ident}{m.group(3)}" if ident in defined else m.group(0)

    def _rewrite_tag(tag_m: re.Match[str]) -> str:
        s = tag_m.group(0)
        s = _ID_ATTR_RE.sub(
            lambda m: f"{m.group(1)}{m.group(2)}{prefix}{m.group(3)}{m.group(2)}"
            if m.group(3) in defined
            else m.group(0),
            s,
        )
        s = _URL_REF_RE.sub(_rewrite_url, s)
        s = _HREF_REF_RE.sub(
            lambda m: f"{m.group(1)}{m.group(2)}#{prefix}{m.group(3)}{m.group(2)}"
            if m.group(3) in defined
            else m.group(0),
            s,
        )
        return s

    out = _TAG_RE.sub(_rewrite_tag, inner)
    if "<style" in out.lower():
        out = _STYLE_RE.sub(lambda m: f"{m.group(1)}{_URL_REF_RE.sub(_rewrite_url, m.group(2))}{m.group(3)}", out)
    return out


def labelled_sheet_svg(svgs: Sequence[str], labels: Sequence[str]) -> str:
    """Up to QC_SHEET frames laid out 3 by 2 on a 1920x1080 SVG, each 640x360 px with its label above it."""
    if len(svgs) != len(labels):
        raise ValueError(f"labelled_sheet: {len(svgs)} frames but {len(labels)} labels")
    if len(svgs) > QC_SHEET:
        raise ValueError(f"labelled_sheet: at most {QC_SHEET} frames per sheet, got {len(svgs)}")
    w = WIDTH / QC_ACROSS
    h = HEIGHT / QC_ACROSS
    row_h = HEIGHT / QC_DOWN
    pad_y = (row_h - (QC_LABEL_BAR + h)) / 2.0
    tiles: list[str] = []
    for k, (svg, label) in enumerate(zip(svgs, labels)):
        x = (k % QC_ACROSS) * w
        y_bar = (k // QC_ACROSS) * row_h + pad_y
        y_tile = y_bar + QC_LABEL_BAR
        inner = _isolate_svg_ids(svg[svg.index(">") + 1:], f"qc-{k}-")
        tiles.append(
            f'<rect x="{x:.1f}" y="{y_bar:.1f}" width="{w:.1f}" height="{QC_LABEL_BAR:.1f}" fill="#111"/>'
            f'<text x="{x + 14.0:.1f}" y="{y_bar + 33.0:.1f}" font-family="Geist Mono" font-size="26" '
            f'font-weight="600" fill="#fff">{escape(label)}</text>'
            f'<svg x="{x:.1f}" y="{y_tile:.1f}" width="{w:.1f}" height="{h:.1f}" '
            f'viewBox="0 0 {WIDTH} {HEIGHT}">{inner}'
            f'<rect x="{x:.1f}" y="{y_bar:.1f}" width="{w:.1f}" height="{QC_LABEL_BAR + h:.1f}" '
            f'fill="none" stroke="#000" stroke-width="2"/>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}"><rect width="{WIDTH}" height="{HEIGHT}" fill="#fff"/>'
        f'{"".join(tiles)}</svg>'
    )


def labelled_sheet(svgs: Sequence[str], labels: Sequence[str], out: Path) -> None:
    """Up to QC_SHEET frames as one 1920x1080 PNG, 3 by 2, each 640x360 px with its label above it."""
    _png(labelled_sheet_svg(svgs, labels), out)


def _png(svg: str, out: Path, *, grayscale: bool = False) -> None:
    vf = ("-vf", "format=gray") if grayscale else ()
    with _work(out) as work:
        _draw([svg], ["--rgba"], [*RAW, "-pix_fmt", "rgba", "-i", "-", *vf, "-frames:v", "1",
                                  "-c:v", "png", "-f", "image2", "-update", "1", work / "still"])
        _replace_if_changed(work / "still", out)


def audio_cuts(sentences: tuple[tuple[float, float], ...], keys: tuple[float, ...],
               n_samples: int) -> list[tuple[int, int]]:
    """Content-determined parallel audio encode pieces cut in silence between sentences on the
    AAC (1,024-sample) grid, ensuring at least AAC samples of silence from both adjacent sentences
    and that no key click lies within AAC samples of any cut."""
    if n_samples <= 0:
        return []
    key_spans = [(round(t * SR), round(t * SR) + KEY_SAMPLES) for t in keys]

    def clear_of_keys(c: int) -> bool:
        return all(c <= a - AAC or c >= b + AAC for a, b in key_spans)

    cuts = [0]
    for i in range(len(sentences) - 1):
        gap_lo = round(sentences[i][1] * SR) + AAC
        gap_hi = round(sentences[i + 1][0] * SR) - AAC
        lo = max(cuts[-1] + AAC, math.ceil(gap_lo / AAC) * AAC)
        hi = min(n_samples - AAC, (gap_hi // AAC) * AAC)
        if lo > hi:
            continue
        mid = round(((sentences[i][1] + sentences[i + 1][0]) / 2.0) * SR)
        candidates = range(lo, hi + 1, AAC)
        picked = min((c for c in candidates if clear_of_keys(c)), key=lambda c: (abs(c - mid), c), default=None)
        if picked is not None:
            cuts.append(picked)
    cuts.append(n_samples)
    return list(zip(cuts[:-1], cuts[1:]))


def _parse_adts(data: bytes) -> list[bytes]:
    """Split a raw ADTS byte stream into individual AAC packets."""
    packets: list[bytes] = []
    at = 0
    while at < len(data):
        if at + 7 > len(data):
            raise ValueError("truncated ADTS header")
        size = ((data[at + 3] & 3) << 11) | (data[at + 4] << 3) | (data[at + 5] >> 5)
        if size < 7 or at + size > len(data):
            raise ValueError("corrupt ADTS packet length")
        packets.append(data[at:at + size])
        at += size
    return packets


def _encode_adts_chunk(samples: np.ndarray, ffmpeg_bin: str | None = None) -> bytes:
    """Encode one mono 24 kHz float32 audio chunk into priming-stripped raw ADTS bytes."""
    need = math.ceil(len(samples) / AAC)
    if need == 0:
        return b""
    pad = need * AAC - len(samples) + AAC  # whole packets + 1 trailing zero packet to flush AAC MDCT
    padded = np.concatenate([np.ascontiguousarray(samples, dtype="<f4"), np.zeros(pad, dtype="<f4")])
    r = subprocess.run(
        [*_ffmpeg_cmd(ffmpeg_bin), "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-c:a", "aac", "-b:a", "96k",
         "-f", "adts", "-"],
        input=padded.tobytes(),
        capture_output=True,
        check=True,
    )
    packets = _parse_adts(r.stdout)
    if len(packets) < 1 + need:
        raise RuntimeError(f"frames: expected at least {1 + need} AAC packets, got {len(packets)}")
    return b"".join(packets[1 : 1 + need])


def encode_audio(samples: np.ndarray, out: Path, cuts: list[tuple[int, int]] | None = None) -> None:
    """A chapter's audio (float32, mono, 24 kHz, as long as the chapter) to AAC.
    Writes priming-stripped raw ADTS when `out` ends in `.aac` (encoding `cuts` in parallel),
    otherwise writes an `.m4a` container."""
    ffmpeg_bin = tool_path("ffmpeg")
    if out.suffix == ".aac":
        pieces = cuts if cuts is not None and cuts else [(0, len(samples))]
        if len(pieces) <= 1:
            a, b = pieces[0] if pieces else (0, 0)
            adts = _encode_adts_chunk(samples[a:b], ffmpeg_bin=ffmpeg_bin)
        else:
            with ThreadPoolExecutor(max_workers=min(16, len(pieces))) as ex:
                chunks = list(ex.map(lambda ab: _encode_adts_chunk(samples[ab[0]:ab[1]], ffmpeg_bin=ffmpeg_bin), pieces))
            adts = b"".join(chunks)
        with _work(out) as work:
            (work / "audio.aac").write_bytes(adts)
            verify_pinned_tools()
            _replace_if_changed(work / "audio.aac", out)
        return
    pcm = np.ascontiguousarray(samples, dtype="<f4").tobytes()
    with _work(out) as work:
        subprocess.run([*_ffmpeg_cmd(ffmpeg_bin), "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-c:a", "aac", "-b:a", "96k",
                        "-f", "mp4", str(work / "audio")], input=pcm, check=True)
        verify_pinned_tools()
        _replace_if_changed(work / "audio", out)


def _ffmeta_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("=", "\\=")
        .replace(";", "\\;")
        .replace("#", "\\#")
        .replace("\n", " ")
    )


def _write_ffmetadata(path: Path, chapter_marks: Sequence[tuple[str, float, float]]) -> None:
    """Write an FFMETADATA1 chapter file (1/1000 s timebase) for lossless MP4 chapter embedding."""
    lines = [";FFMETADATA1", ""]
    for title, start_s, end_s in chapter_marks:
        st_ms = max(0, int(round(start_s * 1000)))
        en_ms = max(st_ms + 1, int(round(end_s * 1000)))
        lines.extend([
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={st_ms}",
            f"END={en_ms}",
            f"title={_ffmeta_escape(title)}",
            "",
        ])
    path.write_text("\n".join(lines), encoding="utf-8")


def join(
    chapters: list[Path | list[Path]],
    audio: list[Path],
    out: Path,
    frame_counts: list[int] | None = None,
    *,
    fps: int = FPS,
    chapter_marks: Sequence[tuple[str, float, float]] | None = None,
) -> None:
    """The chapters end to end with their audio, as one mp4 with one video and one audio stream,
    nothing re-encoded. Each chapter entry may be a single video file or a list of closed-GOP pieces.
    When `chapter_marks` is given, embeds clickable MP4 chapters via FFMETADATA1 with stream copy.

    Every AAC file starts with one packet of encoder priming, and audio can only be cut between
    packets. Kept `.aac` files are already priming-stripped ADTS; `.m4a` inputs have their priming
    packet dropped here. Each chapter but the last must be a whole number of ALIGN frames so every
    chapter's sound starts on the sample its picture does."""
    align = align_frames(fps)
    spf = samples_per_frame(fps)
    sources = [list(c) if isinstance(c, (list, tuple)) else [c] for c in chapters]
    if len(sources) != len(audio) or not sources or any(not v for v in sources):
        raise ValueError(f"join needs one audio file per chapter: {len(sources)} chapters, {len(audio)} audio")
    if frame_counts is not None and len(frame_counts) != len(sources):
        raise ValueError(f"join needs one frame count per chapter: {len(sources)} chapters, {len(frame_counts)} counts")
    packets = []
    for k, (vids, sound) in enumerate(zip(sources, audio)):
        n_frames = frame_counts[k] if frame_counts is not None else sum(_frames_in(v) for v in vids)
        last = k == len(sources) - 1
        if not last and n_frames % align:
            raise ValueError(f"{vids[0].name} is {n_frames} frames; every chapter but the last must be a multiple of "
                             f"{align} frames, or its audio cannot join on the right sample")
        need = math.ceil(n_frames * spf / AAC)
        if sound.suffix == ".aac":
            raw = sound.read_bytes()
            have = _parse_adts(raw)
            if len(have) < need:
                raise ValueError(f"{sound.name} holds {len(have) * AAC / SR:.2f} s of sound for {n_frames / fps:.2f} s of picture")
            packets.append(raw if len(have) == need else b"".join(have[:need]))
        else:
            have = _adts(sound)[1:]
            if len(have) < need:
                raise ValueError(f"{sound.name} holds {len(have) * AAC / SR:.2f} s of sound for {n_frames / fps:.2f} s of picture")
            packets.append(b"".join(have[:need]))
    all_vids = [v for vids in sources for v in vids]
    all_h264 = all(v.suffix == ".h264" for v in all_vids)
    with _work(out) as work:
        (work / "audio.aac").write_bytes(b"".join(packets))
        meta_in: list[str | Path] = []
        meta_map: list[str] = []
        if chapter_marks is not None and len(chapter_marks) > 0:
            meta_file = work / "chapters.ffmeta"
            _write_ffmetadata(meta_file, chapter_marks)
            meta_in = ["-f", "ffmetadata", "-i", meta_file]
            meta_map = ["-map_chapters", "2"]
        if all_h264:
            _concat_h264(all_vids, work / "video.h264")
            _ffmpeg("-r", str(fps), "-f", "h264", "-i", work / "video.h264", "-f", "aac", "-i", work / "audio.aac",
                    *meta_in, "-map", "0:v", "-map", "1:a", *meta_map, "-c", "copy", "-movflags", "+faststart",
                    "-f", "mp4", work / "film.mp4")
        else:
            # The concat list quotes each path; a quote inside one closes, escapes and reopens it.
            (work / "list.txt").write_text("".join(_concat_quote(v) for v in all_vids))
            _ffmpeg("-f", "concat", "-safe", "0", "-i", work / "list.txt", "-f", "aac", "-i", work / "audio.aac",
                    *meta_in, "-map", "0:v", "-map", "1:a", *meta_map, "-c", "copy", "-movflags", "+faststart",
                    "-f", "mp4", work / "film.mp4")
        verify_pinned_tools()
        _replace_if_changed(work / "film.mp4", out)


def _run_fork[T: tuple[object, ...], J](
    items: list[list[T]],
    worker_fn: Callable[[list[T], J, Connection[object, object]], None],
    job: J,
) -> list[object]:
    """Run `worker_fn(item, job, report)` across `items`, WORKERS at a time, forked so workers
    inherit the timeline, drawings, and frame function without pickling them. Not a Pool or an
    executor: a Pool waits forever for a worker the kernel killed, and an executor's forked workers
    run the parent's exit hooks, which hang on a lock another render's thread held at the fork."""
    fork = mp.get_context("fork")
    todo = list(enumerate(items))
    running: dict[int, tuple[mp.process.BaseProcess, Connection[object, object], int, list[T]]] = {}
    results: list[object] = [None] * len(items)
    try:
        while todo or running:
            while todo and len(running) < WORKERS:
                idx, item = todo.pop(0)
                read, write = mp.Pipe(duplex=False)
                p = fork.Process(target=worker_fn, args=(item, job, write))
                p.start()
                write.close()
                running[p.sentinel] = (p, read, idx, item)
            for done in wait(list(running)):
                if not isinstance(done, int):
                    continue
                p, read, idx, item = running.pop(done)
                res: object = read.recv() if read.poll() else None
                read.close()
                p.join()
                if p.exitcode is not None and p.exitcode != 0:
                    if isinstance(res, tuple) and len(res) == 2 and res[0] == "ToolChangedError":
                        raise ToolChangedError(str(res[1]))
                    why = res if isinstance(res, str) else f"its process ended with {p.exitcode}"
                    first = item[0]
                    lo, hi = (first[1], first[2]) if len(first) == 3 else (first[0], first[1])
                    raise RuntimeError(f"frames {lo}-{int(hi) - 1 if isinstance(hi, int) else hi}: {why}")
                results[idx] = res
    finally:
        for p, read, _, _ in running.values():
            p.kill()
            read.close()
            p.join()
    return results


def piece_meta(cache_dir: Path, key: str, *, expected_frames: int | None = None) -> PieceMeta | None:
    """Validate a published piece `<key>.h264` against its sidecar `<key>.json` (positive byte
    length and frame count). Returns the parsed sidecar dict iff valid, else None."""
    meta_path = cache_dir / f"{key}.json"
    try:
        data: object = json.loads(meta_path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    n_bytes = data.get("bytes")
    n_frames = data.get("frames")
    if (
        not isinstance(n_bytes, int) or isinstance(n_bytes, bool) or n_bytes <= 0
        or not isinstance(n_frames, int) or isinstance(n_frames, bool) or n_frames <= 0
    ):
        return None
    if expected_frames is not None and n_frames != expected_frames:
        return None
    target = cache_dir / f"{key}.h264"
    try:
        st = target.stat()
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_size <= 0 or st.st_size != n_bytes:
        return None
    return {"bytes": n_bytes, "frames": n_frames}


def piece_valid(cache_dir: Path, key: str, *, expected_frames: int | None = None) -> bool:
    return piece_meta(cache_dir, key, expected_frames=expected_frames) is not None


@contextmanager
def _locked_temp_file(path: Path) -> Generator[Path]:
    """Create/open `path` and hold an exclusive flock on it while a worker writes and publishes it,
    so Folder.tidy never removes a live worker's temp file regardless of age."""
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o666)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield path
        finally:
            path.unlink(missing_ok=True)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _publish_piece(tmp: Path, target: Path, n_frames: int) -> None:
    """Atomically publish a completed piece `.h264` and its sidecar `.json` (byte length and frame
    count), preserving an existing valid target's inode/mtime and replacing any invalid target."""
    if not isinstance(n_frames, int) or isinstance(n_frames, bool) or n_frames <= 0:
        raise ValueError(f"frames: invalid piece frame count {n_frames!r}")
    try:
        size = tmp.stat().st_size
        if size <= 0:
            raise RuntimeError(f"frames: encoded piece {target.name} is empty")
        try:
            os.link(tmp, target)
        except FileExistsError:
            if piece_valid(target.parent, target.stem, expected_frames=n_frames):
                return
            os.replace(tmp, target)
        except OSError:
            os.replace(tmp, target)
        meta_path = target.with_suffix(".json")
        payload = json.dumps({"bytes": size, "frames": n_frames}, sort_keys=True).encode()
        meta_tmp = target.parent / f".segmeta.{target.stem}.{os.getpid()}.{threading.get_ident()}.tmp"
        with _locked_temp_file(meta_tmp):
            meta_tmp.write_bytes(payload)
            os.replace(meta_tmp, meta_path)
    finally:
        tmp.unlink(missing_ok=True)


FRAME_BYTES = WIDTH * HEIGHT * 3 // 2  # yuv420p bytes per 1920x1080 frame


def _hash_batch_worker(batch: list[_HashItem], job: _HashJob, report: Connection[object, object]) -> None:
    timeline, drawings, frame, cache_dir, env_key, referenced = job
    try:
        out: list[_HashResult] = []
        for idx, lo, hi in batch:
            svgs = [frame(timeline, drawings, i) for i in range(lo, hi)]
            key = _piece_key(env_key, svgs)
            cached = piece_valid(cache_dir, key, expected_frames=hi - lo)
            if cached and key not in referenced:
                try:
                    os.utime(cache_dir / f"{key}.h264")
                    os.utime(cache_dir / f"{key}.json")
                except OSError:
                    cached = False
            out.append((idx, key, (lo, hi), cached))
        report.send(out)
        report.close()
    except BaseException as e:
        try:
            report.send(f"{type(e).__name__}: {e}")
            report.close()
        except Exception:
            pass
        os._exit(1)
    os._exit(0)


def _draw_batch(
    batch: list[_EncodeItem],
    timeline: Timeline,
    drawings: dict[str, cast.Drawing],
    frame: FrameFn,
    cache_dir: Path,
    raster_bin: str,
    ffmpeg_bin: str,
) -> None:
    """Raster and encode a batch of pieces using one persistent `film-raster` process and one
    closed-GOP `ffmpeg` per piece, publishing each piece atomically."""
    raw = RAW if fps_of(timeline) == FPS else raw_args(fps_of(timeline))
    if len(batch) == 1:
        key, lo, hi = batch[0]
        target = cache_dir / f"{key}.h264"
        tmp = cache_dir / f".seg.{key}.{os.getpid()}.tmp"
        with _locked_temp_file(tmp):
            _draw(
                (frame(timeline, drawings, i) for i in range(lo, hi)),
                [],
                [*raw, "-pix_fmt", "yuv420p", "-i", "-", *X264, "-f", "h264", tmp],
                raster_bin=raster_bin,
                ffmpeg_bin=ffmpeg_bin,
            )
            verify_pinned_tools()
            _publish_piece(tmp, target, hi - lo)
        return

    raster = subprocess.Popen(
        [raster_bin, str(FONTS)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    r_stdin, r_stdout, r_stderr = raster.stdin, raster.stdout, raster.stderr
    if r_stdin is None or r_stdout is None or r_stderr is None:
        raster.kill()
        raster.wait()
        raise RuntimeError("frames: film-raster missing stdio pipes")
    feed_err: list[BaseException] = []

    def feed() -> None:
        try:
            for _, lo, hi in batch:
                for i in range(lo, hi):
                    b = frame(timeline, drawings, i).encode()
                    r_stdin.write(len(b).to_bytes(4, "little") + b)
        except BrokenPipeError:
            pass
        except BaseException as exc:
            feed_err.append(exc)
        finally:
            try:
                r_stdin.close()
            except BrokenPipeError:
                pass

    feeder = threading.Thread(target=feed, daemon=True)
    feeder.start()
    buf = bytearray(1 << 20)
    mv = memoryview(buf)
    try:
        for key, lo, hi in batch:
            target = cache_dir / f"{key}.h264"
            tmp = cache_dir / f".seg.{key}.{os.getpid()}.tmp"
            with _locked_temp_file(tmp):
                ffmpeg = subprocess.Popen(
                    [*_ffmpeg_cmd(ffmpeg_bin), *raw, "-pix_fmt", "yuv420p", "-i", "-", *X264, "-f", "h264", str(tmp)],
                    stdin=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                ff_stdin, ff_stderr = ffmpeg.stdin, ffmpeg.stderr
                if ff_stdin is None or ff_stderr is None:
                    ffmpeg.kill()
                    ffmpeg.wait()
                    raise RuntimeError("frames: ffmpeg missing stdio pipes")
                need = (hi - lo) * FRAME_BYTES
                try:
                    while need > 0:
                        if isinstance(r_stdout, io.BufferedIOBase):
                            n_read = r_stdout.readinto(mv[:min(need, len(buf))])
                            if not n_read:
                                raise RuntimeError("frames: film-raster ended early")
                            ff_stdin.write(mv[:n_read])
                            need -= n_read
                        else:
                            chunk = r_stdout.read(min(need, len(buf)))
                            if not chunk:
                                raise RuntimeError("frames: film-raster ended early")
                            ff_stdin.write(chunk)
                            need -= len(chunk)
                except BrokenPipeError:
                    pass
                finally:
                    try:
                        ff_stdin.close()
                    except BrokenPipeError:
                        pass
                    ff_err = ff_stderr.read().decode().strip()
                    ff_code = ffmpeg.wait()
                if ff_code != 0:
                    raise RuntimeError(f"frames: {ff_err or f'ffmpeg exited with {ff_code}'}")
                verify_pinned_tools()
                _publish_piece(tmp, target, hi - lo)
    except BaseException:
        try:
            raster.kill()
        except OSError:
            pass
        raise
    finally:
        try:
            r_stdout.close()
        except OSError:
            pass
        feeder.join(timeout=5)
        r_err = r_stderr.read().decode().strip()
        r_code = raster.wait()
    if feed_err:
        raise feed_err[0]
    if r_code != 0:
        raise RuntimeError(f"frames: {r_err or f'film-raster exited with {r_code}'}")


def _encode_batch_worker(batch: list[_EncodeItem], job: _EncodeJob, report: Connection[object, object]) -> None:
    timeline, drawings, frame, cache_dir, raster_bin, ffmpeg_bin = job
    try:
        _draw_batch(batch, timeline, drawings, frame, cache_dir, raster_bin, ffmpeg_bin)
        report.send([k for k, _, _ in batch])
        report.close()
    except ToolChangedError as e:
        try:
            report.send(("ToolChangedError", str(e)))
            report.close()
        except Exception:
            pass
        os._exit(1)
    except BaseException as e:
        try:
            report.send(f"{type(e).__name__}: {e}")
            report.close()
        except Exception:
            pass
        os._exit(1)
    os._exit(0)  # skips the exit hooks inherited from the parent; see _run_fork


def _draw(
    svgs: Iterable[str],
    flags: Sequence[str],
    encode: Sequence[str | Path],
    *,
    raster_bin: str | None = None,
    ffmpeg_bin: str | None = None,
) -> None:
    """SVG documents through film-raster into one ffmpeg."""
    raster = subprocess.Popen([raster_bin or tool_path("film-raster"), str(FONTS), *flags], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
    r_stdin, r_stdout, r_stderr = raster.stdin, raster.stdout, raster.stderr
    if r_stdin is None or r_stdout is None or r_stderr is None:
        raster.kill()
        raster.wait()
        raise RuntimeError("frames: film-raster missing stdio pipes")
    ffmpeg = subprocess.Popen([*_ffmpeg_cmd(ffmpeg_bin), *map(str, encode)], stdin=r_stdout, stderr=subprocess.PIPE)
    ff_stderr = ffmpeg.stderr
    if ff_stderr is None:
        ffmpeg.kill()
        ffmpeg.wait()
        raster.kill()
        raster.wait()
        raise RuntimeError("frames: ffmpeg missing stderr pipe")
    r_stdout.close()
    try:
        for svg in svgs:
            b = svg.encode()
            r_stdin.write(len(b).to_bytes(4, "little") + b)
    except BrokenPipeError:
        pass  # one of them failed; its own message is read below
    finally:  # however the frames ended, both children finish and are waited for, or they stay as zombies
        try:
            r_stdin.close()
        except BrokenPipeError:
            pass
        errors = [err.read().decode().strip() for err in (r_stderr, ff_stderr)]
        codes = [raster.wait(), ffmpeg.wait()]
    if codes != [0, 0]:
        raise RuntimeError("frames: " + " | ".join(e for e in errors if e))


def _ffmpeg(*args: str | Path, cwd: Path | str | None = None, ffmpeg_bin: str | None = None) -> None:
    subprocess.run([*_ffmpeg_cmd(ffmpeg_bin), *map(str, args)], check=True, cwd=cwd)


def _same_file(a: Path, b: Path) -> bool:
    try:
        sa = a.lstat()
        sb = b.lstat()
    except OSError:
        return False
    if not (stat.S_ISREG(sa.st_mode) and stat.S_ISREG(sb.st_mode)) or sa.st_size != sb.st_size:
        return False
    try:
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                ca = fa.read(65536)
                cb = fb.read(65536)
                if ca != cb:
                    return False
                if not ca:
                    return True
    except OSError:
        return False


def _replace_if_changed(src: Path, dst: Path) -> None:
    if _same_file(src, dst):
        return
    os.replace(src, dst)


@contextmanager
def _work(out: Path) -> Generator[Path]:
    """A work folder beside `out`, this call's alone so two calls for one file cannot mix, and removed
    however the call ends. Beside it, so the finished file reaches `out` by a rename."""
    work = Path(tempfile.mkdtemp(prefix=f".{out.name}.", dir=out.parent))
    try:
        yield work
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _frames_in(video: Path) -> int:
    r = subprocess.run([tool_path("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames",
                        "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True)
    return int(r.stdout.strip())


def _adts(m4a: Path) -> list[bytes]:
    """The file's AAC packets in order, each with its ADTS header, priming packet first."""
    data = subprocess.run([*_ffmpeg_cmd(), "-i", str(m4a), "-map", "0:a", "-c", "copy", "-f", "adts", "-"],
                          capture_output=True, check=True).stdout
    packets: list[bytes] = []
    at = 0
    while at < len(data):
        size = ((data[at + 3] & 3) << 11) | (data[at + 4] << 3) | (data[at + 5] >> 5)
        packets.append(data[at:at + size])
        at += size
    return packets
