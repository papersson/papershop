"""Frames: a timeline to pixels to a chapter's video, on every core, with no browser.

A chapter is cut into segments of two seconds. Each segment is one process that writes its frames'
SVG through `film-raster` (resvg, fonts in memory) into its own x264, as closed-GOP MPEG-TS stamped
with the segment's place in the chapter. The segments' bytes then join as one stream and are remuxed
once to mp4. The measurements behind every choice: ~/drafts/studio-rewrite/spikes/raster.md.
"""
from __future__ import annotations

import math
import multiprocessing as mp
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np

from .. import cast
from . import stage
from .stage import FPS, HEIGHT, WIDTH, Timeline

FONTS = Path(__file__).resolve().parent.parent / "fonts"  # Geist and Geist Mono, 400 500 600 and 400 500
# A segment's one raster thread is its bottleneck, so more, shorter segments than the spike's 20 x 90
# frames: on z840's 40 threads, 30 at a time of 60 frames made a minute in 2.8-3.0 s against 3.2-3.3 s
# (five minutes at once: 12.2-13.6 s either way, the machine is full). A keyframe every 2 s: +4 % bytes.
SEGMENT = 60
WORKERS = max(1, (os.cpu_count() or 4) * 3 // 4)
SR = 24000  # the voice's sample rate; chapter audio is encoded at it
AAC = 1024  # samples in an AAC packet, and the encoder's priming at the start of every file
SAMPLES_PER_FRAME = SR // FPS
ALIGN = AAC // math.gcd(AAC, SAMPLES_PER_FRAME)  # 32 frames: the shortest chapter whose audio fills whole packets

FFMPEG = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
RAW = ["-f", "rawvideo", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS)]
# ultrafast: the fastest preset and, at crf 20, the most faithful to the frames (spike: 63 dB PSNR). The
# colour tags go to x264 itself: ffmpeg 8's -color_primaries and -color_trc do not reach a raw input's stream.
X264 = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-threads", "2",
        "-x264-params", "open-gop=0:colorprim=bt709:transfer=bt709:colormatrix=bt709:range=tv"]


def frame_count(timeline: Timeline) -> int:
    return round(timeline.seconds * FPS)


def render(timeline: Timeline, drawings: dict[str, cast.Drawing], out: Path, frame=stage.frame) -> None:
    """Write the chapter's picture to `out` (H.264, 1920x1080, a constant 30 frames a second, no
    audio). Frames that repeat are drawn once. The same timeline gives the same file. `frame` is
    stage.frame unless a test brings its own."""
    n = frame_count(timeline)
    if n < 1:
        raise ValueError(f"a chapter of {timeline.seconds} s has no frames")
    work = _fresh(out.with_name(f".{out.name}.parts"))
    segments = [(lo, min(lo + SEGMENT, n), work / f"{lo:07d}.ts") for lo in range(0, n, SEGMENT)]
    # fork: the workers inherit the timeline, the drawings and the frame function without pickling them.
    with mp.get_context("fork").Pool(min(WORKERS, len(segments)), _adopt, (timeline, drawings, frame)) as pool:
        pool.map(_segment, segments, chunksize=1)
    # MPEG-TS segments that carry their own timestamps join by concatenating their bytes.
    _ffmpeg("-f", "mpegts", "-i", "concat:" + "|".join(str(s[2]) for s in segments), "-map", "0:v", "-c", "copy",
            "-movflags", "+faststart", "-f", "mp4", work / "chapter.mp4")
    os.replace(work / "chapter.mp4", out)
    shutil.rmtree(work)


def still(timeline: Timeline, drawings: dict[str, cast.Drawing], seconds: float, out: Path,
          frame=stage.frame) -> None:
    """One frame as a PNG, for anyone who needs to look."""
    i = min(max(round(seconds * FPS), 0), frame_count(timeline) - 1)
    tmp = out.with_name(f".{out.name}.part")
    _draw([frame(timeline, drawings, i)], ["--rgba"],
          [*RAW, "-pix_fmt", "rgba", "-i", "-", "-frames:v", "1", "-c:v", "png", "-f", "image2", "-update", "1", tmp])
    os.replace(tmp, out)


def encode_audio(samples: np.ndarray, out: Path) -> None:
    """A chapter's audio (float32, mono, 24 kHz, as long as the chapter) to AAC in an .m4a."""
    tmp = out.with_name(f".{out.name}.part")
    pcm = np.ascontiguousarray(samples, dtype="<f4").tobytes()
    subprocess.run([*FFMPEG, "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-c:a", "aac", "-b:a", "96k",
                    "-f", "mp4", str(tmp)], input=pcm, check=True)
    os.replace(tmp, out)


def join(chapters: list[Path], audio: list[Path], out: Path) -> None:
    """The chapters end to end with their audio, as one mp4 with one video and one audio stream,
    nothing re-encoded.

    Every AAC file starts with one packet of encoder priming, and audio can only be cut between
    packets. So each chapter's priming packet is dropped, and each chapter but the last must be a
    whole number of ALIGN frames; then every chapter's sound starts on the sample its picture does."""
    if len(chapters) != len(audio) or not chapters:
        raise ValueError(f"join needs one audio file per chapter: {len(chapters)} chapters, {len(audio)} audio")
    work = _fresh(out.with_name(f".{out.name}.parts"))
    packets = []
    for k, (video, sound) in enumerate(zip(chapters, audio)):
        frames, last = _frames_in(video), k == len(chapters) - 1
        if not last and frames % ALIGN:
            raise ValueError(f"{video.name} is {frames} frames; every chapter but the last must be a multiple of "
                             f"{ALIGN} frames, or its audio cannot join on the right sample")
        need = math.ceil(frames * SAMPLES_PER_FRAME / AAC)
        have = _adts(sound)[1:]
        if len(have) < need:
            raise ValueError(f"{sound.name} holds {len(have) * AAC / SR:.2f} s of sound for {frames / FPS:.2f} s of picture")
        packets += have[:need]
    (work / "audio.aac").write_bytes(b"".join(packets))
    (work / "list.txt").write_text("".join(f"file '{Path(c).resolve()}'\n" for c in chapters))
    _ffmpeg("-f", "concat", "-safe", "0", "-i", work / "list.txt", "-f", "aac", "-i", work / "audio.aac",
            "-map", "0:v", "-map", "1:a", "-c", "copy", "-movflags", "+faststart", "-f", "mp4", work / "film.mp4")
    os.replace(work / "film.mp4", out)
    shutil.rmtree(work)


_job = None  # (timeline, drawings, frame), set in each worker


def _adopt(*job) -> None:
    global _job
    _job = job


def _segment(seg: tuple[int, int, Path]) -> None:
    lo, hi, path = seg
    timeline, drawings, frame = _job
    _draw((frame(timeline, drawings, i) for i in range(lo, hi)), [],
          [*RAW, "-pix_fmt", "yuv420p", "-i", "-", *X264, "-output_ts_offset", str(lo / FPS), "-f", "mpegts", path])


def _draw(svgs, flags: list[str], encode: list) -> None:
    """SVG documents through film-raster into one ffmpeg."""
    raster = subprocess.Popen(["film-raster", str(FONTS), *flags], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
    ffmpeg = subprocess.Popen([*FFMPEG, *map(str, encode)], stdin=raster.stdout, stderr=subprocess.PIPE)
    raster.stdout.close()
    try:
        for svg in svgs:
            b = svg.encode()
            raster.stdin.write(len(b).to_bytes(4, "little") + b)
        raster.stdin.close()
    except BrokenPipeError:
        pass  # one of them failed; its own message is read below
    errors = [p.stderr.read().decode().strip() for p in (raster, ffmpeg)]
    if raster.wait() or ffmpeg.wait():
        raise RuntimeError("frames: " + " | ".join(e for e in errors if e))


def _ffmpeg(*args) -> None:
    subprocess.run([*FFMPEG, *map(str, args)], check=True)


def _fresh(folder: Path) -> Path:
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    return folder


def _frames_in(video: Path) -> int:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames",
                        "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True)
    return int(r.stdout.strip())


def _adts(m4a: Path) -> list[bytes]:
    """The file's AAC packets in order, each with its ADTS header, priming packet first."""
    data = subprocess.run([*FFMPEG, "-i", str(m4a), "-map", "0:a", "-c", "copy", "-f", "adts", "-"],
                          capture_output=True, check=True).stdout
    packets, at = [], 0
    while at < len(data):
        size = ((data[at + 3] & 3) << 11) | (data[at + 4] << 3) | (data[at + 5] >> 5)
        packets.append(data[at:at + size])
        at += size
    return packets
