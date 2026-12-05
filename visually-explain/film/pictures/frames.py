"""Frames: a timeline to pixels to a chapter's video, on every core, with no browser.

A chapter is cut at sentence boundaries (plus lead-in, pauses, and tail) into pieces of at most
two seconds (60 frames). Each piece is keyed on its frames' SVGs (with fonts, tool identities,
and encoder flags); pure-static pieces compress to a single reusable 1-frame closed-GOP H.264
elementary stream (`.h264`). Cache misses run in parallel through `film-raster` (resvg, fonts in
memory) into x264 closed-GOP `.h264`, and the chapter's pieces concatenate as raw bytes and mux
once with stream copy. The measurements behind every choice: ~/drafts/studio-rewrite/spikes/raster.md.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import math
import multiprocessing as mp
import os
import shutil
import stat
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from multiprocessing.connection import wait
from pathlib import Path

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
KEY_SAMPLES = int(0.08 * SR)  # length of one key click in sound.py (80 ms)

FFMPEG = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
RAW = ["-f", "rawvideo", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS)]
# ultrafast: the fastest preset and, at crf 20, the most faithful to the frames (spike: 63 dB PSNR). The
# colour tags go to x264 itself: ffmpeg 8's -color_primaries and -color_trc do not reach a raw input's stream.
X264 = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-threads", "2",
        "-x264-params", "open-gop=0:colorprim=bt709:transfer=bt709:colormatrix=bt709:range=tv"]
TOOL_NAMES = ("ffmpeg", "film-raster", "ffprobe")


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
    if not found:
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
    if not pinned:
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
def pin_tools(tools: dict[str, Tool] | None = None):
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


def frame_count(timeline: Timeline) -> int:
    return round(timeline.seconds * FPS)


def piece_env_key(code_digest: str, fonts_digest: str) -> str:
    """Environment digest for cached video pieces: frames/raster code, font bytes, film-raster and
    ffmpeg identities, and x264/rawvideo flags — never position or start time in the chapter."""
    payload = [
        code_digest,
        fonts_digest,
        tool_id("film-raster"),
        tool_id("ffmpeg"),
        X264,
        RAW,
        FPS,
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


BEAT_TAIL = round((stage.EXIT + stage.BREATH) * FPS)  # 27 frames: beat exit + next beat reframe/enter


def piece_ranges(timeline: Timeline) -> tuple[list[tuple[int, int]], tuple[int, int] | None]:
    """Content-determined video piece boundaries for `timeline`: (body_pieces, tail).

    Boundaries fall at sentence start frames, each sentence's speech end (separating the speech
    span from its trailing pause so edits to sentence length never strand an unchanged trailing
    pause sliver), the last sentence's GAP and HOLD ends, and the ALIGN padding tail, with each
    span cut at most SEGMENT (60) frames counted from its start. When the timeline has no
    sentences, falls back to fixed SEGMENT chunks."""
    n = frame_count(timeline)
    if n < 1:
        raise ValueError(f"a chapter of {timeline.seconds} s has no frames")
    if not timeline.sentences:
        return [(lo, min(lo + SEGMENT, n)) for lo in range(0, n, SEGMENT)], None

    def cut(a: int, b: int) -> list[tuple[int, int]]:
        return [(lo, min(lo + SEGMENT, b)) for lo in range(a, b, SEGMENT)] if b > a else []

    starts = [max(0, min(n, round(a * FPS))) for a, _ in timeline.sentences]
    body: list[tuple[int, int]] = []
    body.extend(cut(0, starts[0]))
    for k in range(len(starts) - 1):
        a, b = starts[k], starts[k + 1]
        speech_end = max(a, min(b, math.ceil(timeline.sentences[k][1] * FPS - stage.EPS)))
        body.extend(cut(a, speech_end))
        if b - speech_end > SEGMENT:
            beat_cut = max(speech_end, b - BEAT_TAIL)
            body.extend(cut(speech_end, beat_cut))
            body.extend(cut(beat_cut, b))
        else:
            body.extend(cut(speech_end, b))
    last_start = starts[-1]
    last_end_s = timeline.sentences[-1][1]
    speech_end = max(last_start, min(n, math.ceil(last_end_s * FPS - stage.EPS)))
    gap_end = max(speech_end, min(n, math.ceil((last_end_s + stage.GAP) * FPS - stage.EPS)))
    hold_end = max(gap_end, min(n, math.ceil((last_end_s + stage.HOLD) * FPS - stage.EPS)))
    body.extend(cut(last_start, speech_end))
    body.extend(cut(speech_end, gap_end))
    body.extend(cut(gap_end, hold_end))
    if hold_end < n and (n - hold_end) <= SEGMENT:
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


def render_pieces(
    timeline: Timeline,
    drawings: dict[str, cast.Drawing],
    cache_dir: Path,
    env_key: str,
    frame=stage.frame,
) -> tuple[list[str], list[tuple[int, int]]]:
    """Ensure every video piece of `timeline` exists as a closed-GOP `.h264` in `cache_dir`,
    rendering only unique cache misses in parallel on the worker pool.

    Pure-static pieces (every frame in the piece identical) compress to repeated references to a
    1-frame content-keyed piece, so length changes to static holds never trigger re-encoding.

    Returns (piece_keys, rendered_ranges): `piece_keys` lists the content keys to concatenate in
    order; `rendered_ranges` lists the sorted disjoint `[lo, hi)` frame ranges actually rastered
    and encoded in this call (empty when every piece hit the cache)."""
    body, tail = piece_ranges(timeline)
    cache_dir.mkdir(parents=True, exist_ok=True)
    raster_bin, ffmpeg_bin = tool_path("film-raster"), tool_path("ffmpeg")
    items = list(body)
    if tail is not None:
        items.append(tail)

    # Pass 1: hash all pieces in parallel and identify unique cache misses.
    hashed = _run_fork(items, _hash_piece_worker, (timeline, drawings, frame, cache_dir, env_key))
    piece_keys: list[str] = []
    seen_miss: set[str] = set()
    todo: list[tuple[str, int, int]] = []
    for key, repeat, enc_range, is_cached in hashed:
        piece_keys.extend([key] * repeat)
        if not is_cached and key not in seen_miss:
            seen_miss.add(key)
            todo.append((key, enc_range[0], enc_range[1]))

    # Pass 2: raster and encode only unique uncached pieces in parallel.
    if todo:
        _run_fork(todo, _encode_piece_worker, (timeline, drawings, frame, cache_dir, raster_bin, ffmpeg_bin))
    verify_pinned_tools()
    rendered_ranges = sorted((lo, hi) for _, lo, hi in todo)
    return piece_keys, rendered_ranges


def render(
    timeline: Timeline,
    drawings: dict[str, cast.Drawing],
    out: Path,
    frame=stage.frame,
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
            "-r", str(FPS), "-f", "h264", "-i", work / "video.h264",
            "-map", "0:v", "-c", "copy", "-movflags", "+faststart", "-f", "mp4", work / "chapter.mp4",
            ffmpeg_bin=ffmpeg_bin,
        )
        verify_pinned_tools()
        _replace_if_changed(work / "chapter.mp4", out)


def still(timeline: Timeline, drawings: dict[str, cast.Drawing], seconds: float, out: Path,
          frame=stage.frame) -> None:
    """One frame as a PNG, for anyone who needs to look."""
    _png(frame(timeline, drawings, min(max(round(seconds * FPS), 0), frame_count(timeline) - 1)), out)


# A sheet is three rows of three stills, each a third of the frame: the size a phone shows a film at, which
# the stage keeps every word legible at (stage.TEXT_MIN), so a model reading the sheet reads what a viewer would.
ACROSS = 3
SHEET = ACROSS * ACROSS


def sheet(svgs: list[str], first: int, out: Path) -> None:
    """Up to SHEET frames as one PNG of a frame's size, in rows, each numbered from `first` in its corner."""
    w, h, tiles = WIDTH / ACROSS, HEIGHT / ACROSS, []
    for k, svg in enumerate(svgs):
        x, y, inner = k % ACROSS * w, k // ACROSS * h, svg[svg.index(">") + 1:]
        tiles.append(f'<svg x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" viewBox="0 0 {WIDTH} {HEIGHT}">{inner}'
                     f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="none" stroke="#000" stroke-width="2"/>'
                     f'<rect x="{x:.1f}" y="{y:.1f}" width="64" height="44" fill="#000"/>'
                     f'<text x="{x + 32:.1f}" y="{y + 32:.1f}" font-size="30" font-weight="600" fill="#fff" '
                     f'text-anchor="middle">{first + k}</text>')
    _png(f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">'
         f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#fff"/>{"".join(tiles)}</svg>', out)


def _png(svg: str, out: Path) -> None:
    with _work(out) as work:
        _draw([svg], ["--rgba"], [*RAW, "-pix_fmt", "rgba", "-i", "-", "-frames:v", "1",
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
    packets, at = [], 0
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
        pieces = cuts if cuts else [(0, len(samples))]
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


def join(
    chapters: list[Path | list[Path]],
    audio: list[Path],
    out: Path,
    frame_counts: list[int] | None = None,
) -> None:
    """The chapters end to end with their audio, as one mp4 with one video and one audio stream,
    nothing re-encoded. Each chapter entry may be a single video file or a list of closed-GOP pieces.

    Every AAC file starts with one packet of encoder priming, and audio can only be cut between
    packets. Kept `.aac` files are already priming-stripped ADTS; `.m4a` inputs have their priming
    packet dropped here. Each chapter but the last must be a whole number of ALIGN frames so every
    chapter's sound starts on the sample its picture does."""
    sources = [list(c) if isinstance(c, (list, tuple)) else [c] for c in chapters]
    if len(sources) != len(audio) or not sources or any(not v for v in sources):
        raise ValueError(f"join needs one audio file per chapter: {len(sources)} chapters, {len(audio)} audio")
    if frame_counts is not None and len(frame_counts) != len(sources):
        raise ValueError(f"join needs one frame count per chapter: {len(sources)} chapters, {len(frame_counts)} counts")
    packets = []
    for k, (vids, sound) in enumerate(zip(sources, audio)):
        n_frames = frame_counts[k] if frame_counts is not None else sum(_frames_in(v) for v in vids)
        last = k == len(sources) - 1
        if not last and n_frames % ALIGN:
            raise ValueError(f"{vids[0].name} is {n_frames} frames; every chapter but the last must be a multiple of "
                             f"{ALIGN} frames, or its audio cannot join on the right sample")
        need = math.ceil(n_frames * SAMPLES_PER_FRAME / AAC)
        if sound.suffix == ".aac":
            raw = sound.read_bytes()
            have = _parse_adts(raw)
            if len(have) < need:
                raise ValueError(f"{sound.name} holds {len(have) * AAC / SR:.2f} s of sound for {n_frames / FPS:.2f} s of picture")
            packets.append(raw if len(have) == need else b"".join(have[:need]))
        else:
            have = _adts(sound)[1:]
            if len(have) < need:
                raise ValueError(f"{sound.name} holds {len(have) * AAC / SR:.2f} s of sound for {n_frames / FPS:.2f} s of picture")
            packets.append(b"".join(have[:need]))
    all_vids = [v for vids in sources for v in vids]
    all_h264 = all(v.suffix == ".h264" for v in all_vids)
    with _work(out) as work:
        (work / "audio.aac").write_bytes(b"".join(packets))
        if all_h264:
            _concat_h264(all_vids, work / "video.h264")
            _ffmpeg("-r", str(FPS), "-f", "h264", "-i", work / "video.h264", "-f", "aac", "-i", work / "audio.aac",
                    "-map", "0:v", "-map", "1:a", "-c", "copy", "-movflags", "+faststart", "-f", "mp4", work / "film.mp4")
        else:
            # The concat list quotes each path; a quote inside one closes, escapes and reopens it.
            (work / "list.txt").write_text("".join(_concat_quote(v) for v in all_vids))
            _ffmpeg("-f", "concat", "-safe", "0", "-i", work / "list.txt", "-f", "aac", "-i", work / "audio.aac",
                    "-map", "0:v", "-map", "1:a", "-c", "copy", "-movflags", "+faststart", "-f", "mp4", work / "film.mp4")
        verify_pinned_tools()
        _replace_if_changed(work / "film.mp4", out)


def _run_fork(items: list, worker_fn, job: tuple) -> list:
    """Run `worker_fn(item, job, report)` across `items`, WORKERS at a time, forked so workers
    inherit the timeline, drawings, and frame function without pickling them. Not a Pool or an
    executor: a Pool waits forever for a worker the kernel killed, and an executor's forked workers
    run the parent's exit hooks, which hang on a lock another render's thread held at the fork."""
    fork = mp.get_context("fork")
    todo = list(enumerate(items))
    running = {}
    results: list = [None] * len(items)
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
                p, read, idx, item = running.pop(done)
                res = read.recv() if read.poll() else None
                read.close()
                p.join()
                if p.exitcode:
                    if isinstance(res, tuple) and len(res) == 2 and res[0] == "ToolChangedError":
                        raise ToolChangedError(res[1])
                    why = res if isinstance(res, str) else f"its process ended with {p.exitcode}"
                    lo, hi = (item[1], item[2]) if len(item) == 3 else (item[0], item[1])
                    raise RuntimeError(f"frames {lo}-{hi - 1}: {why}")
                results[idx] = res
    finally:
        for p, read, _, _ in running.values():
            p.kill()
            read.close()
            p.join()
    return results


def _publish_piece(tmp: Path, target: Path) -> None:
    """Atomically publish a completed piece `.h264` without disturbing an existing entry's inode/mtime."""
    try:
        os.link(tmp, target)
    except FileExistsError:
        pass
    except OSError:
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _hash_piece_worker(item: tuple[int, int], job: tuple, report) -> None:
    lo, hi = item
    timeline, drawings, frame, cache_dir, env_key = job
    try:
        svgs = [frame(timeline, drawings, i) for i in range(lo, hi)]
        if len(svgs) > 1 and all(s == svgs[0] for s in svgs[1:]):
            enc_svgs, enc_range, repeat = [svgs[0]], (lo, lo + 1), len(svgs)
        else:
            enc_svgs, enc_range, repeat = svgs, (lo, hi), 1
        key = _piece_key(env_key, enc_svgs)
        target = cache_dir / f"{key}.h264"
        try:
            cached = target.is_file() and target.stat().st_size > 0
        except OSError:
            cached = False
        report.send((key, repeat, enc_range, cached))
        report.close()
    except BaseException as e:
        try:
            report.send(f"{type(e).__name__}: {e}")
            report.close()
        except Exception:
            pass
        os._exit(1)
    os._exit(0)


def _encode_piece_worker(item: tuple[str, int, int], job: tuple, report) -> None:
    key, lo, hi = item
    timeline, drawings, frame, cache_dir, raster_bin, ffmpeg_bin = job
    tmp: Path | None = None
    try:
        target = cache_dir / f"{key}.h264"
        tmp = cache_dir / f".seg.{key}.{os.getpid()}.tmp"
        _draw(
            (frame(timeline, drawings, i) for i in range(lo, hi)),
            [],
            [*RAW, "-pix_fmt", "yuv420p", "-i", "-", *X264, "-f", "h264", tmp],
            raster_bin=raster_bin,
            ffmpeg_bin=ffmpeg_bin,
        )
        verify_pinned_tools()
        _publish_piece(tmp, target)
        tmp = None
        report.send(key)
        report.close()
    except ToolChangedError as e:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        try:
            report.send(("ToolChangedError", str(e)))
            report.close()
        except Exception:
            pass
        os._exit(1)
    except BaseException as e:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        try:
            report.send(f"{type(e).__name__}: {e}")
            report.close()
        except Exception:
            pass
        os._exit(1)
    os._exit(0)  # skips the exit hooks inherited from the parent; see _run_fork


def _draw(svgs, flags: list[str], encode: list, *, raster_bin: str | None = None, ffmpeg_bin: str | None = None) -> None:
    """SVG documents through film-raster into one ffmpeg."""
    raster = subprocess.Popen([raster_bin or tool_path("film-raster"), str(FONTS), *flags], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
    ffmpeg = subprocess.Popen([*_ffmpeg_cmd(ffmpeg_bin), *map(str, encode)], stdin=raster.stdout, stderr=subprocess.PIPE)
    raster.stdout.close()
    try:
        for svg in svgs:
            b = svg.encode()
            raster.stdin.write(len(b).to_bytes(4, "little") + b)
    except BrokenPipeError:
        pass  # one of them failed; its own message is read below
    finally:  # however the frames ended, both children finish and are waited for, or they stay as zombies
        try:
            raster.stdin.close()
        except BrokenPipeError:
            pass
        errors = [p.stderr.read().decode().strip() for p in (raster, ffmpeg)]
        codes = [raster.wait(), ffmpeg.wait()]
    if codes != [0, 0]:
        raise RuntimeError("frames: " + " | ".join(e for e in errors if e))


def _ffmpeg(*args, cwd=None, ffmpeg_bin: str | None = None) -> None:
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
def _work(out: Path):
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
    packets, at = [], 0
    while at < len(data):
        size = ((data[at + 3] & 3) << 11) | (data[at + 4] << 3) | (data[at + 5] >> 5)
        packets.append(data[at:at + size])
        at += size
    return packets
