"""Frames: a timeline to pixels to a chapter's video, on every core, with no browser.

A chapter is cut into segments of two seconds. Each segment is one process that writes its frames'
SVG through `film-raster` (resvg, fonts in memory) into its own x264, as closed-GOP MPEG-TS stamped
with the segment's place in the chapter. The segments' bytes then join as one stream and are remuxed
once to mp4. The measurements behind every choice: ~/drafts/studio-rewrite/spikes/raster.md.
"""
from __future__ import annotations

import contextvars
import hashlib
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


def render(timeline: Timeline, drawings: dict[str, cast.Drawing], out: Path, frame=stage.frame) -> None:
    """Write the chapter's picture to `out` (H.264, 1920x1080, a constant 30 frames a second, no
    audio). Frames that repeat are drawn once. The same timeline gives the same file. `frame` is
    stage.frame unless a test brings its own."""
    n = frame_count(timeline)
    if n < 1:
        raise ValueError(f"a chapter of {timeline.seconds} s has no frames")
    raster_bin, ffmpeg_bin = tool_path("film-raster"), tool_path("ffmpeg")
    with _work(out) as work:
        segments = [(lo, min(lo + SEGMENT, n), work / f"{lo:07d}.ts") for lo in range(0, n, SEGMENT)]
        _run(segments, (timeline, drawings, frame, raster_bin, ffmpeg_bin))
        # MPEG-TS segments that carry their own timestamps join by concatenating their bytes. Named relative
        # to the work folder, since the concat: URL splits on "|" and the folder's own path may hold one.
        _ffmpeg("-f", "mpegts", "-i", "concat:" + "|".join(s[2].name for s in segments), "-map", "0:v", "-c", "copy",
                "-movflags", "+faststart", "-f", "mp4", "chapter.mp4", cwd=work, ffmpeg_bin=ffmpeg_bin)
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


def join(chapters: list[Path], audio: list[Path], out: Path, frame_counts: list[int] | None = None) -> None:
    """The chapters end to end with their audio, as one mp4 with one video and one audio stream,
    nothing re-encoded.

    Every AAC file starts with one packet of encoder priming, and audio can only be cut between
    packets. Kept `.aac` files are already priming-stripped ADTS; `.m4a` inputs have their priming
    packet dropped here. Each chapter but the last must be a whole number of ALIGN frames so every
    chapter's sound starts on the sample its picture does."""
    if len(chapters) != len(audio) or not chapters:
        raise ValueError(f"join needs one audio file per chapter: {len(chapters)} chapters, {len(audio)} audio")
    if frame_counts is not None and len(frame_counts) != len(chapters):
        raise ValueError(f"join needs one frame count per chapter: {len(chapters)} chapters, {len(frame_counts)} counts")
    packets = []
    for k, (video, sound) in enumerate(zip(chapters, audio)):
        n_frames = frame_counts[k] if frame_counts is not None else _frames_in(video)
        last = k == len(chapters) - 1
        if not last and n_frames % ALIGN:
            raise ValueError(f"{video.name} is {n_frames} frames; every chapter but the last must be a multiple of "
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
    with _work(out) as work:
        (work / "audio.aac").write_bytes(b"".join(packets))
        # The concat list quotes each path; a quote inside one closes, escapes and reopens it.
        (work / "list.txt").write_text("".join("file '" + str(Path(c).resolve()).replace("'", "'\\''") + "'\n"
                                               for c in chapters))
        _ffmpeg("-f", "concat", "-safe", "0", "-i", work / "list.txt", "-f", "aac", "-i", work / "audio.aac",
                "-map", "0:v", "-map", "1:a", "-c", "copy", "-movflags", "+faststart", "-f", "mp4", work / "film.mp4")
        verify_pinned_tools()
        _replace_if_changed(work / "film.mp4", out)


def _run(segments: list, job: tuple) -> None:
    """Each segment in a process of its own, WORKERS at a time, forked so it inherits the timeline, the
    drawings and the frame function without pickling them. Not a Pool or an executor: a Pool waits
    forever for a worker the kernel killed, and an executor's forked workers run the parent's exit hooks,
    which hang on a lock another render's thread held at the fork. A process's exit code cannot go missing."""
    fork, todo, running = mp.get_context("fork"), list(segments), {}
    try:
        while todo or running:
            while todo and len(running) < WORKERS:
                seg, (read, write) = todo.pop(0), mp.Pipe(duplex=False)
                p = fork.Process(target=_segment, args=(seg, job, write))
                p.start()
                write.close()
                running[p.sentinel] = (p, read, seg)
            for done in wait(list(running)):
                p, read, seg = running.pop(done)
                p.join()
                if p.exitcode:
                    why = read.recv() if read.poll() else f"its process ended with {p.exitcode}"
                    raise RuntimeError(f"frames {seg[0]}-{seg[1] - 1}: {why}")
    finally:
        for p, _, _ in running.values():
            p.kill()
            p.join()


def _segment(seg: tuple[int, int, Path], job: tuple, report) -> None:
    lo, hi, path = seg
    timeline, drawings, frame, raster_bin, ffmpeg_bin = job
    try:
        _draw(
            (frame(timeline, drawings, i) for i in range(lo, hi)),
            [],
            [*RAW, "-pix_fmt", "yuv420p", "-i", "-", *X264, "-output_ts_offset", str(lo / FPS), "-f", "mpegts", path],
            raster_bin=raster_bin,
            ffmpeg_bin=ffmpeg_bin,
        )
    except BaseException as e:
        report.send(f"{type(e).__name__}: {e}")
        os._exit(1)
    os._exit(0)  # skips the exit hooks inherited from the parent; see _run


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
