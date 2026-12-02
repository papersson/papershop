"""Measure a film once and keep the measurements in the folder the verifier made for them.

Everything a check looks at comes from here: decode facts (ffprobe, packet timestamps), the change
between every pair of frames on a 640x360 grey copy, how much of each frame is drawn, sampled
full-size frames read with tesseract, the audio, its loudness, and what a pinned faster-whisper model
hears with word times. Whatever stays the same for nearly the whole film (a dot grid, a frame, a
texture) is background: it is never counted as drawn, as detail, or as something that joins movers.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

VERSION = 5  # bump when a measurement changes, so old caches are not reused
LO_W, LO_H, CELL = 640, 360, 40  # 16x9 cells of 40 px: one cell is about a word of 1080p text
SR = 16000
WHISPER = ("Systran/faster-whisper-small.en", "d1d751a5f8271d482d14ca55d9e2deeebbae577f")
DIFF = 10  # grey levels: x264 noise on a still frame stays below this, any drawn edge moving exceeds it
INK = 24  # grey levels from the background that count as drawn
SHOT_EVERY = 0.5  # seconds between OCR samples while the picture changes
STATIC = 0.97  # a pixel at its usual value in this share of the samples is background


@dataclass
class Media:
    probe: dict  # width, height, fps, frames, vdur, rate, adur, videos, audios, start, jitter
    change: np.ndarray  # [n] share of the frame that changed since the previous frame
    grid: np.ndarray  # [n, 9, 16] share of each cell that changed
    drawn: np.ndarray  # [n, 9, 16] share of each cell drawn, film-static background left out
    audio: np.ndarray  # mono, SR Hz
    words: list  # [(word, start, end)] as heard
    shots: list  # sampled full-size frames: {"frame", "t", "text", "detail": [per cell], "settled"}
    masks: np.ndarray  # [len(shots), 72, 128] what is drawn in each shot, text and background blanked
    loudness: dict  # lufs, true_peak, clipped (share of samples at full scale)

    @property
    def content(self) -> np.ndarray:
        return self.drawn.mean(axis=(1, 2))


def measure(video: Path, work: Path) -> Media:
    key = hashlib.sha256(video.read_bytes()).hexdigest()[:20]
    cache = Path(work) / f"media-v{VERSION}-{key}"
    if not (cache / "facts.json").exists():
        cache.mkdir(parents=True, exist_ok=True)
        _measure(video, cache)
    facts = json.loads((cache / "facts.json").read_text())
    arrays = np.load(cache / "arrays.npz")
    return Media(facts["probe"], arrays["change"], arrays["grid"], arrays["drawn"], arrays["audio"],
                 [tuple(w) for w in facts["words"]], facts["shots"], arrays["masks"], facts["loudness"])


def transcript(video: str | Path) -> list:
    """What the voice says, [(word, start, end)], from the same cached measurement the checks use."""
    video = Path(video)
    return measure(video, video.parent / "measured").words


def onscreen_text(film) -> list[tuple[float, str]]:
    """Text read off the frames, each time it changes, with the time it is first seen."""
    out, last = [], ""
    for s in measure(film.video, film.work).shots:
        if s["text"] and s["text"] != last:
            out.append((round(s["t"], 2), s["text"]))
        last = s["text"]
    return out


def stem(path: Path | None) -> np.ndarray | None:
    """The effects stem, mono at SR, or None when there is none."""
    if not path or not Path(path).exists():
        return None
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def probe(video: Path) -> dict:
    out = json.loads(subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_streams", "-show_format", str(video)],
                                    capture_output=True, check=True).stdout)
    vs = [s for s in out["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")]
    aus = [s for s in out["streams"] if s["codec_type"] == "audio"]
    v, a = (vs or [{}])[0], (aus or [{}])[0]
    num, den = (v.get("avg_frame_rate") or "0/1").split("/")
    fps = float(num) / float(den) if float(den) else 0.0
    vdur = float(v.get("duration") or out["format"].get("duration") or 0)
    # Packet timestamps, not container metadata, say whether frames are evenly spaced from zero.
    pts = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
                          "-of", "csv=p=0", str(video)], capture_output=True, text=True).stdout.split()
    t = np.sort(np.array([float(x) for x in pts if x not in ("", "N/A")]))
    jitter = float(np.abs(np.diff(t) - 1 / fps).max()) if len(t) > 1 and fps else 1.0
    return {"width": v.get("width", 0), "height": v.get("height", 0), "fps": fps, "vdur": vdur,
            "frames": int(v.get("nb_frames") or round(vdur * fps)), "rate": int(a.get("sample_rate", 0)),
            "adur": float(a.get("duration", 0) or 0), "audio": bool(aus), "videos": len(vs), "audios": len(aus),
            "start": float(t[0]) if len(t) else 0.0, "jitter": jitter}


def _measure(video: Path, cache: Path) -> None:
    p = probe(video)
    fps, n = p["fps"] or 30.0, p["frames"]
    chunks = [(i * n // 12, (i + 1) * n // 12) for i in range(12)]
    with ProcessPoolExecutor(min(16, os.cpu_count() or 4)) as pool:
        heard = pool.submit(_transcribe, str(video)) if p["audio"] else None
        sound = pool.submit(_audio, str(video), p["audio"])
        samples = np.concatenate([s for s in pool.map(_sample, [str(video)] * 12, [fps] * 12, chunks) if len(s)])
        # Background is what never changes: a pixel at its usual value in 97% of the half-second
        # samples (a dot grid, a frame, a texture). Anything lit, dimmed, moved or redrawn for longer
        # than a passing shape covers a pixel is foreground, however long it stays on screen.
        usual = np.median(samples, axis=0).astype(np.int16)
        static = (np.abs(samples.astype(np.int16) - usual) <= DIFF).mean(axis=0) >= STATIC
        scans = [pool.submit(_scan, str(video), fps, a, b, static, usual) for a, b in chunks]
        change, grid, drawn = (np.concatenate(parts) for parts in zip(*(s.result() for s in scans)))
        picks, settled = _pick_shots(change, fps)
        groups = [list(map(int, g)) for g in np.array_split(np.array(picks), min(len(picks), 16)) if len(g)]
        shots = [s for part in pool.map(_read, [str(video)] * len(groups), [fps] * len(groups), groups,
                                        [static] * len(groups), [usual] * len(groups)) for s in part]
        audio, loudness = sound.result()
        words = heard.result() if heard else []
    masks = np.stack([s.pop("mask") for s in shots]) if shots else np.zeros((0, 72, 128), bool)
    for s in shots:
        s["settled"] = s["frame"] in settled
    p["frames"] = len(change)
    np.savez_compressed(cache / "arrays.npz", change=change, grid=grid, drawn=drawn, audio=audio, masks=masks)
    (cache / "facts.json").write_text(json.dumps({"probe": p, "words": words, "shots": shots, "loudness": loudness}))


def _frames(video: str, fps: float, first: int, count: int, w: int, h: int, scale: str) -> np.ndarray:
    # Seek half a frame early so the first frame decoded is exactly `first`.
    seek = ["-ss", f"{(first - 0.5) / fps:.6f}"] if first else []
    raw = subprocess.run(["ffmpeg", "-v", "error", "-threads", "2", *seek, "-i", video, "-map", "0:v:0", "-vf",
                          f"{scale}format=gray", "-frames:v", str(count), "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8)[: len(raw) // (w * h) * w * h].reshape(-1, h, w)


def _sample(video: str, fps: float, chunk: tuple[int, int]) -> np.ndarray:
    """Every 15th frame of a chunk, to find what never changes."""
    a, b = chunk
    every = max(1, round(fps / 2))
    pick = f"select='not(mod(n\\,{every}))',"
    return _frames(video, fps, a, (b - a + every - 1) // every, LO_W, LO_H, f"scale={LO_W}:{LO_H}:flags=area,{pick}")


def _scan(video: str, fps: float, a: int, b: int, static: np.ndarray, usual: np.ndarray):
    first = max(a - 1, 0)
    f = _frames(video, fps, first, b - first, LO_W, LO_H, f"scale={LO_W}:{LO_H}:flags=area,").astype(np.int16)
    bg = np.array([np.bincount(x.ravel() >> 2, minlength=64).argmax() * 4 + 2 for x in f], np.int16)
    # A background pixel is drawn again whenever something covers it (it is away from its usual value).
    ink = (np.abs(f - bg[:, None, None]) > INK) & ~(static & (np.abs(f - usual) <= DIFF))
    drawn = ink.reshape(-1, 9, CELL, 16, CELL).mean(axis=(2, 4))
    moved = (np.abs(np.diff(f, axis=0)) > DIFF).reshape(-1, 9, CELL, 16, CELL).mean(axis=(2, 4))
    if a == 0:  # the first frame has nothing before it
        moved = np.concatenate([np.zeros((1, 9, 16)), moved])
    else:
        drawn = drawn[1:]
    grid = moved.astype(np.float32)
    return grid.mean(axis=(1, 2)), grid, drawn.astype(np.float32)


def _pick_shots(change: np.ndarray, fps: float) -> tuple[list[int], set[int]]:
    """Frames to read at full size: every half second while the picture changes, and each still picture."""
    still = change < 1e-4
    settled, run = set(), 0
    for i, s in enumerate(still):
        run = run + 1 if s else 0
        if run == 10:  # a third of a second without change: the picture has settled
            settled.add(i)
    step, picks, moved = max(1, round(SHOT_EVERY * fps)), {0}, 0.0
    for i in range(len(change)):
        moved += change[i]
        if i % step == 0 and moved > 1e-4:
            picks.add(i)
            moved = 0.0
    return sorted(picks | settled), settled


def _read(video: str, fps: float, frames: list[int], static: np.ndarray, usual: np.ndarray) -> list[dict]:
    first = frames[0]
    pick = "+".join(f"eq(n\\,{i - first})" for i in frames)
    f = _frames(video, fps, first, len(frames), 1920, 1080, f"scale=1920:1080,select='{pick}',")
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, img in zip(frames, f):
            small = np.asarray(Image.fromarray(img).resize((LO_W, LO_H), Image.Resampling.BOX), np.int16)
            quiet = static & (np.abs(small - usual) <= DIFF)
            still = np.repeat(np.repeat(quiet, 3, axis=0), 3, axis=1)
            bg = int(np.bincount(img.ravel()).argmax())
            ink = (np.abs(img.astype(np.int16) - bg) > INK) & ~still
            words = read_words(img, Path(tmp) / f"{i}.png")
            for _, x, y, w, h in words:
                ink[max(y - 8, 0):y + h + 8, max(x - 8, 0):x + w + 8] = False
            mask = ink.reshape(72, 15, 128, 15).mean(axis=(1, 3)) > 0.05
            out.append({"frame": i, "t": i / fps, "text": " ".join(w[0] for w in words), "detail": _detail(img, still),
                        "mask": mask})
    return out


def read_words(img: np.ndarray, path: Path) -> list[tuple[str, int, int, int, int]]:
    """The words tesseract reads on a full-size grey frame, with their boxes (x, y, width, height). The
    frame is written to `path` first, dark backgrounds inverted."""
    bg = int(np.bincount(img.ravel()).argmax())
    Image.fromarray(255 - img if bg < 128 else img).save(path)
    tsv = subprocess.run(["tesseract", str(path), "stdout", "--psm", "11", "tsv"], capture_output=True, text=True,
                         env={**os.environ, "OMP_THREAD_LIMIT": "1"}).stdout
    words = []
    for row in tsv.splitlines()[1:]:
        c = row.split("\t")
        if len(c) == 12 and c[11].strip() and float(c[10]) > 30:
            words.append((c[11].strip(), *map(int, c[6:10])))
    return words


def frame_words(video: Path, fps: float, frame: int) -> tuple[np.ndarray, list]:
    """One full-size grey frame and the words read on it, exactly as the shots were read."""
    img = _frames(str(video), fps, frame, 1, 1920, 1080, "scale=1920:1080,")[0]
    with tempfile.TemporaryDirectory() as tmp:
        return img, read_words(img, Path(tmp) / "frame.png")


def _detail(img: np.ndarray, still: np.ndarray) -> list[float]:
    """Per 120 px cell that is not background and has edges: what a round trip through half size loses
    on its edges, as a share of their contrast (so soft or faint drawing is not mistaken for low
    resolution). About 0.24 for native 1080p renders, at most 0.11 for 540p scaled up."""
    f = img.astype(np.float32)
    half = Image.fromarray(img).resize((960, 540), Image.Resampling.BOX).resize((1920, 1080), Image.Resampling.BICUBIC)
    lost = np.abs(f - np.asarray(half, np.float32))
    grad = np.abs(np.diff(f, axis=1, prepend=f[:, :1])) + np.abs(np.diff(f, axis=0, prepend=f[:1]))
    edge = (grad > 40) & ~still
    out = []
    for y in range(0, 1080, 120):
        for x in range(0, 1920, 120):
            e = edge[y:y + 120, x:x + 120]
            if e.sum() >= 200:
                out.append(round(float(lost[y:y + 120, x:x + 120][e].sum() / grad[y:y + 120, x:x + 120][e].sum()), 4))
    return out


def _audio(video: str, present: bool):
    if not present:
        return np.zeros(0, np.float32), {"lufs": None, "true_peak": None, "clipped": 0.0}
    mono = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-map", "0:a:0", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                          capture_output=True, check=True).stdout
    native = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-map", "0:a:0", "-f", "f32le", "-"],
                                          capture_output=True, check=True).stdout, np.float32)
    log = subprocess.run(["ffmpeg", "-nostats", "-i", video, "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True).stderr.split("Summary:")[-1]
    lufs = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", log)
    peak = re.search(r"True peak:\s+Peak:\s+(-?[\d.]+|-inf) dBFS", log)
    return np.frombuffer(mono, np.float32).copy(), {
        "lufs": float(lufs.group(1)) if lufs else None,
        "true_peak": float(peak.group(1)) if peak else None,
        "clipped": float(np.mean(np.abs(native) >= 0.999)) if len(native) else 0.0}


def _transcribe(video: str) -> list:
    from faster_whisper import WhisperModel

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-map", "0:a:0", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    model = WhisperModel(WHISPER[0], revision=WHISPER[1], device="cpu", compute_type="int8", cpu_threads=8)
    segments, _ = model.transcribe(np.frombuffer(raw, np.float32), language="en", beam_size=5, temperature=0.0,
                                   word_timestamps=True, condition_on_previous_text=False)
    return [(w.word.strip(), round(w.start, 3), round(w.end, 3)) for s in segments for w in (s.words or [])]


# --- speech, from a trained detector, and each sentence heard alone --------------------------------

VAD_WIN = 512  # samples: Silero's window, 32 ms at SR
REHEAR_THREADS = 4  # per worker: ten workers of four threads re-hear a one-minute film's 18 sentences in about 10 s
_POOL = None
_MODEL = None


def speech_probs(audio: np.ndarray) -> np.ndarray:
    """Speech probability for every 32 ms window, from the Silero model faster-whisper ships
    (faster_whisper/assets/silero_vad_v6.onnx). Key clicks, whooshes, noise, tones, hum and chords
    score at most 0.37; Kokoro and espeak speech reach 0.98 (CHECKS.md)."""
    if not len(audio):
        return np.zeros(0)
    from faster_whisper.vad import get_vad_model
    x = np.pad(audio.astype(np.float32), (0, VAD_WIN - len(audio) % VAD_WIN))
    return np.asarray(get_vad_model()(x), np.float64).reshape(-1)


def _rehear_init():
    global _MODEL
    from faster_whisper import WhisperModel
    _MODEL = WhisperModel(WHISPER[0], revision=WHISPER[1], device="cpu", compute_type="int8", cpu_threads=REHEAR_THREADS)


def _rehear_one(x: np.ndarray) -> list:
    segments, _ = _MODEL.transcribe(x, language="en", beam_size=5, temperature=0.0, condition_on_previous_text=False,
                                    word_timestamps=True, vad_filter=False)
    return [(w.word.strip(), round(w.start, 3), round(w.end, 3)) for s in segments for w in (s.words or [])]


def rehear(clips: list[np.ndarray], work: Path | None) -> list[list]:
    """What the pinned recogniser hears in each clip given alone, nothing from the rest of the film:
    [(word, start, end)] with times from the clip's start. Cached under work, keyed on the clips."""
    key = hashlib.sha256(b"rehear-2" + b"".join(hashlib.sha256(c.astype(np.float32).tobytes()).digest() for c in clips))
    cache = Path(work) / f"rehear-{key.hexdigest()[:20]}.json" if work else None
    if cache and cache.exists():
        return [[tuple(w) for w in ws] for ws in json.loads(cache.read_text())]
    global _POOL
    if _POOL is None:
        import multiprocessing  # spawn: the parent already runs onnxruntime and may hold a recogniser
        _POOL = ProcessPoolExecutor(max(1, min(10, (os.cpu_count() or 4) // REHEAR_THREADS)), initializer=_rehear_init,
                                    mp_context=multiprocessing.get_context("spawn"))
    heard = list(_POOL.map(_rehear_one, [c.astype(np.float32) for c in clips]))
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(heard))
    return heard
