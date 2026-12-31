"""The words, spoken: a voice kept warm between films, one sentence in, audio and word times out.

The voice is Kokoro-82M without torch: misaki turns the text into the sounds to speak, and
onnxruntime runs the timestamped export, which also says how long it made each sound, so word times
come with the audio. A pool of warm workers sits behind a Unix socket and outlives each film (a named
warm helper, verifier/INTERFACE.md); `speak` starts it on first use. The pool keeps a loaded model and
nothing else: spoken sentences are kept only in the folder of the film they were spoken for.
"""
from __future__ import annotations

import base64
import contextlib
import fcntl
import functools
import hashlib
import http.client
import importlib.metadata
import inspect
import json
import lzma
import math
import os
import platform
import re
import shutil
import socket
import ssl
import stat
import struct
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, TYPE_CHECKING, BinaryIO, Protocol, overload, override

import numpy as np

if TYPE_CHECKING:
    from misaki.en import G2P

RATE = 24_000  # samples a second, the voice's own
VOICE = "af_heart"
SPEED = 0.95  # the old Studio's pace for this voice, the one its owner settled on; at 1.0 the fastest
              # fifteen words of five-minute films ran 273 a minute, faster than a person explaining
LOCAL_WPM = 162  # measured on five sentences of one film (4 Dec 2026)
LOCAL_CACHE = "kokoro_cache"
_LOCAL_MAGIC = b"VSK1"
KEPT_VERSION = 1  # raise by hand when pronunciation, chunking or word-timing semantics change
KEPT_MAX_COMPRESSED = 8 * 1024 * 1024  # 8 MiB compressed kept-speech file limit
KEPT_MAX_DECOMPRESSED = 64 * 1024 * 1024  # 64 MiB decompressed payload limit (>10 min of 16-bit 24 kHz speech)
KEPT_MAX_HEADER = 1 * 1024 * 1024  # 1 MiB JSON header limit
KEPT_MAX_LZMA_MEM = 64 * 1024 * 1024  # 64 MiB LZMA decoder memory limit
ELEVEN_MODEL = "eleven_v4"
ELEVEN_STABILITY = 0.5
ELEVEN_SIMILARITY = 0.75
# ElevenLabs presets: name -> (voice_id, measured words per minute). All on ELEVEN_MODEL with no speed setting.
ELEVEN_PRESETS = {
    "spuds": ("NOpBlnGInO9m6vDvFkFC", 123),
    "jon": ("MFZUKuGQUsGJPQjTS4wC", 144),
    "max": ("Gfpl8Yo74Is0W6cPUWWT", 133),
}
ELEVEN_DEFAULT = "spuds"
ELEVEN_DEFAULT_WPM = min(w for _, w in ELEVEN_PRESETS.values())
ELEVEN_API = "https://api.elevenlabs.io/v1"
ELEVEN_HTTP_ERRORS = {
    401: "the key was refused",
    402: "the account has no characters left",
    404: "no such voice (check voice.txt)",
    409: "the voice is being added to the account, try again",
    422: "the request was refused as invalid",
    429: "too many requests, try again in a minute",
}
ELEVEN_CONCURRENCY = 2
ELEVEN_RETRY_409 = 2.0
ELEVEN_HTTP_TIMEOUT = 60.0
SOPS_TIMEOUT = 30.0
ELEVEN_LOCK_TIMEOUT = 120.0
# Measured across 59 real ElevenLabs answers (~/drafts/studio-rewrite/build/eleven/dns/elevenlabs_cache/):
# in 58 the last character ends past the audio, by 0.080 s at most. Times up to 0.1 s past the audio are
# accepted and clamped to the audio length; anything further past is refused.
ELEVEN_END_SLACK = 0.1
CA_BUNDLES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/certs/ca-bundle.crt")
NO_KEY = ("no ElevenLabs key, and this sentence is not in elevenlabs_cache/ yet; "
          "set ELEVENLABS_API_KEY in your environment or unlock secrets/secrets.json with `script/secrets` (see `script/doctor`)")
ONNX_REPO, ONNX_REV = "onnx-community/Kokoro-82M-v1.0-ONNX-timestamped", "dd4401a9add81ac692d20e240d22ec9dda82cc29"
KOKORO_REPO, KOKORO_REV = "hexgrad/Kokoro-82M", "f3ff3571791e39611d31c381e3a41a3af07b4987"
STEP = 600  # samples per unit of the predicted durations: the decoder makes 600 samples (25 ms) per unit
THREADS = 4  # per worker: a sentence of 6 s needs 3-4 threads to come back fast (spikes/voice.md)
# Ten workers of four threads was the best pool on 40 hardware threads; keep that ratio elsewhere.
WORKERS = max(1, len(os.sched_getaffinity(0)) // THREADS)
IDLE = 1800  # s; a pool nobody has asked for in half an hour gives its memory back
# The pool's socket, start lock and log; never audio, which belongs to the film it was spoken for.
HOME = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "visually-explain" / "voice"
QUIET = 10 ** (-50 / 20)  # the edges of a sentence: where the voice first and last rises above -50 dBFS
# Word starts from the durations come late against where the sound rises in the waveform: 36 ms on
# average, median 40, over 60 words that follow a silence in 24 sentences (~/drafts/studio-rewrite/
# build/words/q3_measure.py). Moved back by 40 ms, 50 of the 60 land within one frame (33 ms).
LAG = 0.040
# A word before a pause is given the pause's breath as well: its predicted end runs up to 370 ms past
# its last sound. Ends are pulled back to where the sound falls below this, relative to the loudest.
FALL = 10 ** (-35 / 20)
HOP = RATE // 100  # 10 ms windows for that level


type Token = tuple[str, float, float]


class VoiceError(RuntimeError):
    """A plain one-line refusal from the voice layer (missing key, bad voice.txt, alignment mismatch, HTTP/TLS)."""
    code: int | None = None


@dataclass(frozen=True)
class VoiceConfig:
    """The voice chosen for a film: local Kokoro (default) or ElevenLabs (opt-in, kept in voice.txt)."""
    engine: str = "local"
    preset: str | None = None
    voice_id: str = VOICE
    model: str = ""
    stability: float = ELEVEN_STABILITY
    similarity_boost: float = ELEVEN_SIMILARITY
    wpm: int = LOCAL_WPM

    @property
    def is_local(self) -> bool:
        return self.engine == "local"

    @property
    def pace(self) -> float:
        return self.wpm / LOCAL_WPM

    def cache_id(self) -> str:
        return "local" if self.is_local else json.dumps(["elevenlabs", self.voice_id, self.model, self.stability, self.similarity_boost])

    def format(self) -> str:
        if self.is_local:
            return "local"
        return f"elevenlabs {self.preset or self.voice_id} {self.model} stability={self.stability:g} similarity_boost={self.similarity_boost:g}"


LOCAL = VoiceConfig()
VOICE_LINE = "expected 'local' or 'elevenlabs <preset|id> [model] [stability=<0..1>] [similarity_boost=<0..1>]'"


def _resolve_eleven(who: str, model: str = ELEVEN_MODEL, stability: float = ELEVEN_STABILITY,
                    similarity_boost: float = ELEVEN_SIMILARITY) -> VoiceConfig:
    low = who.lower()
    if low in ELEVEN_PRESETS:
        vid, wpm, preset = *ELEVEN_PRESETS[low], low
    elif re.fullmatch(r"[A-Za-z0-9]{20}", who):
        vid, wpm, preset = who, ELEVEN_DEFAULT_WPM, None
    else:
        raise VoiceError(f"invalid ElevenLabs voice {who!r}; use {', '.join(ELEVEN_PRESETS)} or a 20-character voice id of letters and digits")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", model):
        raise VoiceError(f"invalid ElevenLabs model {model!r}")
    for name, val in (("stability", stability), ("similarity_boost", similarity_boost)):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or not 0.0 <= val <= 1.0:
            raise VoiceError(f"{name} must be a number between 0 and 1, not {val!r}")
    return VoiceConfig("elevenlabs", preset, vid, model, float(stability), float(similarity_boost), wpm)


def parse_voice(spec: str | None) -> VoiceConfig:
    """Parse a `--voice` flag value: local, elevenlabs, elevenlabs:<preset>, or elevenlabs:<voice id>."""
    if spec in (None, "local"):
        return LOCAL
    if spec == "elevenlabs":
        return _resolve_eleven(ELEVEN_DEFAULT)
    if spec.startswith("elevenlabs:") and (who := spec.split(":", 1)[1]):
        return _resolve_eleven(who)
    raise VoiceError(f"unknown voice {spec!r}; use local, elevenlabs, {', '.join(f'elevenlabs:{k}' for k in ELEVEN_PRESETS)}, or elevenlabs:<voice_id>")


def parse_voice_file(text: str) -> VoiceConfig:
    """Read a film's one-line voice.txt: `local` or `elevenlabs <preset|id> [model] [stability=…] [similarity_boost=…]`."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) != 1:
        raise VoiceError(f"{'empty voice file' if not lines else 'voice.txt must be one line'}; {VOICE_LINE}")
    parts = lines[0].split()
    if parts[0] == "local":
        if len(parts) > 1:
            raise VoiceError(f"local voice takes no settings; {VOICE_LINE}")
        return LOCAL
    if parts[0] != "elevenlabs":
        raise VoiceError(f"unknown voice engine {parts[0]!r}; {VOICE_LINE}")
    rest = parts[1:]
    who = rest.pop(0) if rest and "=" not in rest[0] else ELEVEN_DEFAULT
    model = rest.pop(0) if rest and "=" not in rest[0] else ELEVEN_MODEL
    opts: dict[str, float] = {}
    for tok in rest:
        if "=" not in tok:
            raise VoiceError(f"unexpected token {tok!r}; {VOICE_LINE}")
        k, v = tok.split("=", 1)
        if k == "speed":
            raise VoiceError("speed is not supported (eleven_v4 ignores it and the voice is never sped up)")
        if k not in ("stability", "similarity_boost") or k in opts:
            raise VoiceError(f"{'duplicate' if k in opts else 'unknown'} voice setting {k!r}; {VOICE_LINE}")
        try:
            opts[k] = float(v)
        except ValueError:
            raise VoiceError(f"{k} must be a number between 0 and 1, not {v!r}") from None
    return _resolve_eleven(who, model, opts.get("stability", ELEVEN_STABILITY), opts.get("similarity_boost", ELEVEN_SIMILARITY))


def read_voice(root: Path) -> VoiceConfig:
    """The film's voice from `<root>/voice.txt`, or LOCAL only when the file is absent."""
    p = root / "voice.txt"
    if not os.path.lexists(p):
        return LOCAL
    fix = f"to replace it, run: film render {root} --voice <local|elevenlabs>"
    if p.is_dir():
        raise VoiceError(f"{p} is a directory, not a voice file; {VOICE_LINE}; {fix}")
    if p.is_symlink() and not p.exists():
        raise VoiceError(f"{p} is a dangling link; {VOICE_LINE}; {fix}")
    try:
        return parse_voice_file(p.read_text())
    except VoiceError as e:
        base = f"{p}: {e}" if VOICE_LINE in str(e) else f"{p}: {e}; {VOICE_LINE}"
        raise VoiceError(f"{base}; {fix}") from None
    except (OSError, UnicodeDecodeError):
        raise VoiceError(f"{p} cannot be read as text; {VOICE_LINE}; {fix}") from None


class VoiceCacheMismatch(RuntimeError):
    """A lazily-loaded `.cache/voice/*.npz` no longer matches the metadata index entry it was built from."""


@dataclass(frozen=True)
class Spoken:
    samples: np.ndarray | None  # mono float32 at RATE; loaded lazily from `_path` when None
    starts: tuple[float, ...]  # one per word of the sentence, seconds from the first sample
    ends: tuple[float, ...]
    _n_samples: int = field(default=-1, repr=False, compare=False)
    _audio_digest: str = field(default="", repr=False, compare=False)
    _path: Path | None = field(default=None, repr=False, compare=False)
    _size: int = field(default=-1, repr=False, compare=False)
    _mtime_ns: int = field(default=-1, repr=False, compare=False)

    @override
    def __getattribute__(self, name: str) -> object:
        val = object.__getattribute__(self, name)
        if name == "samples" and val is None:
            path = object.__getattribute__(self, "_path")
            if path is not None:
                exp_size = object.__getattribute__(self, "_size")
                exp_mtime = object.__getattribute__(self, "_mtime_ns")
                exp_n = object.__getattribute__(self, "_n_samples")
                exp_digest = object.__getattribute__(self, "_audio_digest")
                try:
                    st = path.stat()
                except OSError as e:
                    raise VoiceCacheMismatch(f"cached voice entry unavailable: {path}") from e
                if st.st_size != exp_size or st.st_mtime_ns != exp_mtime:
                    raise VoiceCacheMismatch(f"cached voice entry changed: {path}")
                cached = _load_voice_cache(path)
                if cached is None:
                    raise VoiceCacheMismatch(f"cached voice entry unavailable: {path}")
                samples, _ = finish(*cached)
                digest = hashlib.sha256(np.ascontiguousarray(samples, dtype="<f4").tobytes()).hexdigest()
                if len(samples) != exp_n or not exp_digest or digest != exp_digest:
                    raise VoiceCacheMismatch(f"cached voice entry digest mismatch: {path}")
                object.__setattr__(self, "samples", samples)
                return samples
        return val

    @property
    def seconds(self) -> float:
        raw: object = object.__getattribute__(self, "samples")
        if isinstance(raw, np.ndarray):
            return len(raw) / RATE
        n_samples: object = object.__getattribute__(self, "_n_samples")
        if not isinstance(n_samples, int):
            raise TypeError(f"expected int _n_samples, got {type(n_samples).__name__}")
        return n_samples / RATE


def _find_quietest_cut(samples: np.ndarray, t_lo: float, t_hi: float) -> int:
    """Find the lowest-RMS ~6.7 ms window in `[t_lo, t_hi]` so breath splices are click-free."""
    n = len(samples)
    if n <= 480:
        return max(0, min(n, int(round(((t_lo + t_hi) * 0.5) * RATE))))
    i0 = max(240, min(n - 240, int(round(t_lo * RATE))))
    i1 = max(i0 + 1, min(n - 240, int(round(t_hi * RATE))))
    win = 160  # ~6.7 ms at 24 kHz
    best_i = (i0 + i1) // 2
    best_e = float("inf")
    for idx in range(i0, i1, 24):
        seg = samples[max(0, idx - win // 2):min(n, idx + win // 2)]
        if len(seg) == 0:
            continue
        e = float(np.mean(seg * seg))
        if e < best_e:
            best_e = e
            best_i = idx
    return best_i


_BREATH_PUNCT: str = ".,;:?!"
_CLAUSE_END_PUNCT: str = ".,;:?!—–-"


@dataclass(frozen=True)
class MidPhraseSilence:
    """Suspicious low-RMS silence cutout detected between two non-punctuation words."""
    word_index: int
    word: str
    next_word: str
    gap_start: float
    gap_end: float
    gap_s: float
    rms_db: float


def resolve_breath_anchors(
    tokens: Sequence[str],
    anchors: Sequence[tuple[str, int, float]],
) -> list[tuple[int, float]]:
    """Resolve exact punctuation-ending breath anchors `(word_with_punct, occurrence, extra_s)` into
    verified 0-based word indices, refusing non-punctuation words or final-word splices."""
    tok_list = list(tokens)
    resolved: list[tuple[int, float]] = []
    for target, occ, dur in anchors:
        if not target or target[-1] not in _BREATH_PUNCT:
            raise ValueError(
                f"breath anchor {target!r} must end with clause/sentence punctuation ({_BREATH_PUNCT!r})"
            )
        if occ < 1:
            raise ValueError(f"breath anchor occurrence must be >= 1, got {occ}")
        seen = 0
        matched: int | None = None
        for idx, w in enumerate(tok_list):
            if w == target:
                seen += 1
                if seen == occ:
                    matched = idx
                    break
        if matched is None:
            raise ValueError(f"breath anchor {target!r} (occurrence {occ}) not found in {tok_list!r}")
        if matched >= len(tok_list) - 1:
            raise ValueError(
                f"breath anchor {target!r} is the final word (index {matched}); use trailing sentence pause instead"
            )
        resolved.append((matched, float(dur)))
    return resolved


def insert_breaths(
    spoken: Spoken,
    breaths: Sequence[tuple[int, float]],
    *,
    fade_ms: float = 14.0,
    room_tone_db: float | None = None,
    post_word_valley: bool = False,
) -> Spoken:
    """Insert clean silence breaths (0.50–0.80 s typical) after specified 0-based word indices
    without re-synthesizing TTS audio (zero extra paid voice credits).

    When `post_word_valley=True` (used by `insert_breaths_by_anchor`), restricts the cut search
    strictly to `[t_word_end - 0.008, t_next_start - 0.018]` so trailing consonants are never clipped;
    otherwise searches `gap_hi = max(t_word_end - 0.010, t_next_start - 0.035)` for pre-consonant safety.
    When `room_tone_db` is set (e.g. `-70.0`), fills spliced pauses with ultra-quiet deterministic
    studio room tone instead of digital-zero vacuum drops.
    """
    starts = list(spoken.starts)
    ends = list(spoken.ends)
    if not breaths or not starts:
        raw_s = spoken.samples
        if raw_s is not None:
            copied = np.asarray(raw_s, dtype=np.float32).copy()
            return Spoken(copied, tuple(starts), tuple(ends), _n_samples=len(copied))
        return Spoken(None, tuple(starts), tuple(ends), _n_samples=spoken._n_samples)

    merged: dict[int, float] = {}
    for w_idx, extra_s in breaths:
        if not (0 <= w_idx < len(starts)):
            raise ValueError(f"breath word index {w_idx} out of range for {len(starts)} words")
        if extra_s > 0.0:
            merged[w_idx] = merged.get(w_idx, 0.0) + float(extra_s)
    ordered = sorted(merged.items(), key=lambda pair: pair[0])
    if not ordered:
        raw_s = spoken.samples
        if raw_s is not None:
            copied = np.asarray(raw_s, dtype=np.float32).copy()
            return Spoken(copied, tuple(starts), tuple(ends), _n_samples=len(copied))
        return Spoken(None, tuple(starts), tuple(ends), _n_samples=spoken._n_samples)

    samples_opt = spoken.samples
    new_starts = list(starts)
    new_ends = list(ends)

    if samples_opt is None:
        total_pad = 0
        for w_idx, extra_s in ordered:
            pad_n = int(round(extra_s * RATE))
            total_pad += pad_n
            shift = pad_n / RATE
            for j in range(w_idx + 1, len(new_starts)):
                new_starts[j] += shift
                new_ends[j] += shift
        base_n = spoken._n_samples if spoken._n_samples >= 0 else int(round((ends[-1] if ends else 0.0) * RATE))
        return Spoken(None, tuple(new_starts), tuple(new_ends), _n_samples=base_n + total_pad)

    samples = np.asarray(samples_opt, dtype=np.float32)
    fade_len = max(1, int(round((fade_ms / 1000.0) * RATE)))
    rng = np.random.default_rng(20261219) if room_tone_db is not None else None
    room_amp = float(10.0 ** (room_tone_db / 20.0)) if room_tone_db is not None else 0.0
    chunks: list[np.ndarray] = []
    prev_sample = 0

    for w_idx, extra_s in ordered:
        t_word_end = ends[w_idx]
        t_next_start = starts[w_idx + 1] if (w_idx + 1) < len(starts) else (len(samples) / RATE)
        if post_word_valley:
            gap_lo = max(t_word_end - 0.008, starts[w_idx] + 0.04)
            gap_hi = max(gap_lo + 0.010, t_next_start - 0.018)
        else:
            # Search cleanly BEFORE the next word's consonant onset so no initial fricative/stop leaks before the pause.
            gap_hi = max(t_word_end - 0.010, t_next_start - 0.035)
            gap_lo = min(gap_hi - 0.015, max(starts[w_idx] + 0.05, t_word_end - 0.085))
        cut_i = _find_quietest_cut(samples, gap_lo, gap_hi)
        cut_i = max(prev_sample + fade_len, min(len(samples) - fade_len, cut_i))
        if cut_i < prev_sample:
            cut_i = prev_sample

        seg = samples[prev_sample:cut_i].copy()
        if len(seg) >= fade_len:
            ramp_out = 0.5 * (1.0 + np.cos(np.linspace(0.0, math.pi, fade_len, dtype=np.float32)))
            seg[-fade_len:] *= ramp_out
        chunks.append(seg)

        pad_n = int(round(extra_s * RATE))
        if rng is not None and room_amp > 0.0:
            chunks.append((rng.standard_normal(pad_n) * room_amp).astype(np.float32))
        else:
            chunks.append(np.zeros(pad_n, dtype=np.float32))
        prev_sample = cut_i

        actual_shift = pad_n / RATE
        for j in range(w_idx + 1, len(new_starts)):
            new_starts[j] += actual_shift
            new_ends[j] += actual_shift

    tail = samples[prev_sample:].copy()
    if len(tail) >= fade_len:
        ramp_in = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, fade_len, dtype=np.float32)))
        tail[:fade_len] *= ramp_in
    chunks.append(tail)

    # Apply matching raised-cosine fade-in on every intermediate spoken chunk after the first.
    for ci in range(2, len(chunks) - 1, 2):
        c = chunks[ci]
        if len(c) >= fade_len:
            ramp_in = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, fade_len, dtype=np.float32)))
            c[:fade_len] *= ramp_in

    out_samples = np.concatenate(chunks).astype(np.float32, copy=False)
    return Spoken(out_samples, tuple(new_starts), tuple(new_ends), _n_samples=len(out_samples))


def insert_breaths_by_anchor(
    spoken: Spoken,
    tokens: Sequence[str],
    anchors: Sequence[tuple[str, int, float]],
    *,
    fade_ms: float = 18.0,
    room_tone_db: float = -70.0,
) -> Spoken:
    """Resolve punctuation-anchored breaths and splice them strictly in post-word valleys with `-70 dBFS` room tone."""
    breaths = resolve_breath_anchors(tokens, anchors)
    return insert_breaths(
        spoken,
        breaths,
        fade_ms=fade_ms,
        room_tone_db=room_tone_db,
        post_word_valley=True,
    )


def audit_mid_phrase_silences(
    spoken: Spoken,
    tokens: Sequence[str],
    *,
    min_gap_s: float = 0.35,
    max_rms_db: float = -45.0,
) -> list[MidPhraseSilence]:
    """Detect drifted breath splices or dead-air cutouts (`>= min_gap_s` low-RMS gaps after non-punctuation words)."""
    n_words = min(len(tokens), len(spoken.starts), len(spoken.ends))
    if n_words < 2:
        return []
    samples = np.asarray(spoken.samples, dtype=np.float64) if spoken.samples is not None else None
    hits: list[MidPhraseSilence] = []
    for i in range(n_words - 1):
        w = tokens[i].strip()
        if not w:
            continue
        bare_end = w.rstrip("\"'”’)]}")
        if bare_end and bare_end[-1] in _CLAUSE_END_PUNCT:
            continue
        g0 = float(spoken.ends[i])
        g1 = float(spoken.starts[i + 1])
        gap_s = g1 - g0
        if gap_s < min_gap_s:
            continue
        rms_db = -120.0
        if samples is not None and len(samples) > 0:
            i0 = max(0, min(len(samples) - 1, int(round((g0 + 0.015) * RATE))))
            i1 = max(i0 + 1, min(len(samples), int(round((g1 - 0.015) * RATE))))
            seg = samples[i0:i1]
            rms = float(np.sqrt(np.mean(seg * seg))) if len(seg) else 0.0
            rms_db = 20.0 * math.log10(max(rms, 1e-6))
            if rms_db > max_rms_db:
                continue
        hits.append(
            MidPhraseSilence(
                word_index=i,
                word=w,
                next_word=tokens[i + 1].strip(),
                gap_start=round(g0, 3),
                gap_end=round(g1, 3),
                gap_s=round(gap_s, 3),
                rms_db=round(rms_db, 1),
            )
        )
    return hits


_NUM_WORD_MAP: dict[str, str] = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13",
    "fourteen": "14", "fifteen": "15", "sixteen": "16", "seventeen": "17",
    "eighteen": "18", "nineteen": "19", "twenty": "20", "thirty": "30",
    "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70",
    "eighty": "80", "ninety": "90",
}
_TENS_WORDS: dict[str, int] = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_ONES_WORDS: dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9,
}
MULTI_ENTITY_MARKERS: frozenset[str] = frozenset({
    "both", "all", "together", "each", "compare", "comparison",
    "versus", "vs", "between",
})


@dataclass(frozen=True)
class CueSpan:
    """Exact whole-token phrase span resolved against aligned word timestamps."""

    phrase: str
    start: float
    end: float
    token_start: int
    token_end: int


@dataclass(frozen=True)
class MentionInterval:
    """Immutable half-open `[start, end)` mention interval for a registered entity."""

    entity_id: str
    phrase: str
    start: float
    end: float
    sentence_idx: int
    token_start: int
    token_end: int
    multi_entity_clause: bool = False


@dataclass(frozen=True)
class MentionTrack:
    """Ordered entity mention intervals extracted from aligned speech timestamps."""

    intervals: tuple[MentionInterval, ...]
    entities: tuple[str, ...]

    def for_entity(self, entity_id: str) -> tuple[MentionInterval, ...]:
        return tuple(m for m in self.intervals if m.entity_id == entity_id)

    def active_at(self, t: float) -> tuple[MentionInterval, ...]:
        return tuple(m for m in self.intervals if m.start <= t < m.end)


def normalize_token(word: str) -> str:
    """Normalize one spoken token: lowercase, strip punctuation/possessives, normalize number words."""
    w = word.lower().replace("\u2019", "'").replace("\u2018", "'")
    w = re.sub(r"[^a-z0-9'-]", "", w).strip("'-")
    if w.endswith("'s"):
        w = w[:-2]
    if "-" in w:
        parts = w.split("-")
        if len(parts) == 2 and parts[0] in _TENS_WORDS and parts[1] in _ONES_WORDS:
            return str(_TENS_WORDS[parts[0]] + _ONES_WORDS[parts[1]])
    return _NUM_WORD_MAP.get(w, w)


def _normalize_phrase_tokens(phrase: str) -> tuple[str, ...]:
    raw = [normalize_token(tok) for tok in re.split(r"\s+", phrase.strip()) if tok]
    raw = [t for t in raw if t]
    out: list[str] = []
    i = 0
    while i < len(raw):
        if (
            i + 1 < len(raw)
            and raw[i] in ("20", "30", "40", "50", "60", "70", "80", "90")
            and raw[i + 1] in ("1", "2", "3", "4", "5", "6", "7", "8", "9")
        ):
            out.append(str(int(raw[i]) + int(raw[i + 1])))
            i += 2
            continue
        out.append(raw[i])
        i += 1
    return tuple(out)


def _coerce_word_tokens(
    tokens: Sequence[Mapping[str, object]] | Sequence[tuple[str, float, float]] | tuple[Sequence[str], Spoken],
) -> list[tuple[str, str, float, float]]:
    """Convert supported token representations into `(raw_word, norm_word, start, end)` tuples."""
    if isinstance(tokens, tuple) and len(tokens) == 2:
        ws_cand, sp_cand = tokens
        if (
            isinstance(sp_cand, Spoken)
            and isinstance(ws_cand, Sequence)
            and not isinstance(ws_cand, (str, bytes))
        ):
            if len(ws_cand) != len(sp_cand.starts) or len(ws_cand) != len(sp_cand.ends):
                raise ValueError(f"token count mismatch: {len(ws_cand)} words vs {len(sp_cand.starts)} starts")
            raw_list = [(str(w), float(s), float(e)) for w, s, e in zip(ws_cand, sp_cand.starts, sp_cand.ends)]
        else:
            raw_list = []
            for item in tokens:
                if isinstance(item, Mapping):
                    w_obj = item.get("w")
                    s_obj = item.get("s")
                    e_obj = item.get("e")
                    if not isinstance(w_obj, str) or not isinstance(s_obj, (int, float)) or not isinstance(e_obj, (int, float)):
                        raise ValueError(f"malformed token mapping: {item!r}")
                    raw_list.append((w_obj, float(s_obj), float(e_obj)))
                elif isinstance(item, tuple) and len(item) == 3:
                    w_obj, s_obj, e_obj = item
                    raw_list.append((str(w_obj), float(s_obj), float(e_obj)))
                else:
                    raise ValueError(f"unsupported token entry: {item!r}")
    else:
        raw_list = []
        for item in tokens:
            if isinstance(item, Mapping):
                w_obj = item.get("w")
                s_obj = item.get("s")
                e_obj = item.get("e")
                if not isinstance(w_obj, str) or not isinstance(s_obj, (int, float)) or not isinstance(e_obj, (int, float)):
                    raise ValueError(f"malformed token mapping: {item!r}")
                raw_list.append((w_obj, float(s_obj), float(e_obj)))
            elif isinstance(item, tuple) and len(item) == 3:
                w_obj, s_obj, e_obj = item
                raw_list.append((str(w_obj), float(s_obj), float(e_obj)))
            else:
                raise ValueError(f"unsupported token entry: {item!r}")

    # Collapse spoken two-token tens+ones ("twenty", "one") into a single normalized token span.
    out: list[tuple[str, str, float, float]] = []
    i = 0
    while i < len(raw_list):
        rw, rs, re_ = raw_list[i]
        nw = normalize_token(rw)
        if i + 1 < len(raw_list):
            rw2, _, re2 = raw_list[i + 1]
            nw2 = normalize_token(rw2)
            if (
                nw in ("20", "30", "40", "50", "60", "70", "80", "90")
                and nw2 in ("1", "2", "3", "4", "5", "6", "7", "8", "9")
            ):
                out.append((f"{rw} {rw2}", str(int(nw) + int(nw2)), rs, re2))
                i += 2
                continue
        out.append((rw, nw, rs, re_))
        i += 1
    return out


def find_phrase(
    tokens: Sequence[Mapping[str, object]] | Sequence[tuple[str, float, float]] | tuple[Sequence[str], Spoken],
    phrase: str,
    *,
    occurrence: int | None = 1,
    aliases: Sequence[str] | None = None,
) -> CueSpan:
    """Resolve an exact whole-token phrase span from aligned word timestamps.

    Normalizes punctuation, possessives (`worker B's` -> `worker b`), and number words
    (`twelve` -> `12`), matching whole tokens only (never substring matches like `"all"` in
    `"wall"`). Raises `ValueError` on missing matches or ambiguous matches (`occurrence=None`).
    """
    if occurrence is not None and occurrence < 1:
        raise ValueError(f"occurrence must be >= 1 or None, got {occurrence}")

    candidates_raw = [phrase, *(aliases or ())]
    targets: list[tuple[str, tuple[str, ...]]] = []
    seen_targets: set[tuple[str, ...]] = set()
    for cand in candidates_raw:
        ntoks = _normalize_phrase_tokens(cand)
        if ntoks and ntoks not in seen_targets:
            seen_targets.add(ntoks)
            targets.append((cand, ntoks))
    if not targets:
        raise ValueError(f"phrase {phrase!r} has no searchable tokens")
    # Prefer longest token sequence when aliases share a prefix.
    targets.sort(key=lambda item: -len(item[1]))

    coerced = _coerce_word_tokens(tokens)
    normed = [nw for _, nw, _, _ in coerced]

    hits: list[CueSpan] = []
    i = 0
    while i < len(normed):
        matched_span: CueSpan | None = None
        for _, t_toks in targets:
            k = len(t_toks)
            if i + k <= len(normed) and tuple(normed[i:i + k]) == t_toks:
                matched_text = " ".join(coerced[j][0] for j in range(i, i + k))
                matched_span = CueSpan(
                    phrase=matched_text,
                    start=coerced[i][2],
                    end=coerced[i + k - 1][3],
                    token_start=i,
                    token_end=i + k,
                )
                i += k
                break
        if matched_span is not None:
            hits.append(matched_span)
        else:
            i += 1

    if not hits:
        available = " ".join(rw for rw, _, _, _ in coerced[:18])
        raise ValueError(f"phrase {phrase!r} not found as whole token(s) in: {available!r}")
    if occurrence is None:
        if len(hits) > 1:
            times = ", ".join(f"{h.start:.2f}s" for h in hits)
            raise ValueError(
                f"ambiguous phrase {phrase!r}: {len(hits)} occurrences at {times}; pass explicit occurrence=N"
            )
        return hits[0]
    if occurrence > len(hits):
        raise ValueError(
            f"phrase {phrase!r} occurred {len(hits)} time(s), cannot select occurrence={occurrence}"
        )
    return hits[occurrence - 1]


def extract_entity_mentions(
    timeline: Mapping[str, object] | Sequence[Mapping[str, object]] | Sequence[tuple[Sequence[str], Spoken, float]],
    entities: Mapping[str, Sequence[str]],
) -> MentionTrack:
    """Extract immutable half-open `[start, end)` mention intervals for registered entities
    directly from aligned word timestamps (single source of truth for attention & lint)."""
    entity_ids = tuple(entities.keys())
    alias_table: list[tuple[tuple[str, ...], str, str]] = []
    for eid, aliases in entities.items():
        all_names = [eid, *aliases]
        seen_a: set[tuple[str, ...]] = set()
        for name in all_names:
            ntoks = _normalize_phrase_tokens(name)
            if ntoks and ntoks not in seen_a:
                seen_a.add(ntoks)
                alias_table.append((ntoks, eid, name))
    # Longest whole-token match first so "mysql innodb" wins over "mysql".
    alias_table.sort(key=lambda item: (-len(item[0]), item[1]))

    sentence_tokens: list[list[tuple[str, str, float, float]]] = []
    if isinstance(timeline, Mapping):
        raw_sents = timeline.get("sentences", ())
        if not isinstance(raw_sents, Sequence):
            raise ValueError("timeline['sentences'] must be a sequence")
        for s_item in raw_sents:
            if not isinstance(s_item, Mapping):
                raise ValueError(f"expected sentence mapping, got {type(s_item).__name__}")
            toks_raw = s_item.get("tokens", ())
            if not isinstance(toks_raw, Sequence):
                raise ValueError("sentence['tokens'] must be a sequence")
            sentence_tokens.append(_coerce_word_tokens(toks_raw))
    else:
        for entry in timeline:
            if isinstance(entry, Mapping):
                toks_raw = entry.get("tokens", ())
                if not isinstance(toks_raw, Sequence):
                    raise ValueError("sentence['tokens'] must be a sequence")
                sentence_tokens.append(_coerce_word_tokens(toks_raw))
            elif isinstance(entry, tuple) and len(entry) == 3:
                ws, sp, offset = entry
                shifted = [(str(w), float(offset) + float(s), float(offset) + float(e)) for w, s, e in zip(ws, sp.starts, sp.ends)]
                sentence_tokens.append(_coerce_word_tokens(shifted))
            else:
                raise ValueError(f"unsupported sentence entry in timeline: {entry!r}")

    intervals: list[MentionInterval] = []
    for s_idx, coerced in enumerate(sentence_tokens):
        normed = [nw for _, nw, _, _ in coerced]
        i = 0
        while i < len(normed):
            found: MentionInterval | None = None
            for t_toks, eid, _ in alias_table:
                k = len(t_toks)
                if i + k <= len(normed) and tuple(normed[i:i + k]) == t_toks:
                    ts = coerced[i][2]
                    te = max(ts + 1e-4, coerced[i + k - 1][3])
                    win = set(normed[max(0, i - 3):min(len(normed), i + k + 4)])
                    multi = bool(win & MULTI_ENTITY_MARKERS)
                    phrase_txt = " ".join(coerced[j][0] for j in range(i, i + k))
                    found = MentionInterval(
                        entity_id=eid,
                        phrase=phrase_txt,
                        start=ts,
                        end=te,
                        sentence_idx=s_idx,
                        token_start=i,
                        token_end=i + k,
                        multi_entity_clause=multi,
                    )
                    i += k
                    break
            if found is not None:
                intervals.append(found)
            else:
                i += 1

    intervals.sort(key=lambda m: (m.start, m.end, m.entity_id))
    return MentionTrack(intervals=tuple(intervals), entities=entity_ids)


def eleven_body(voice: VoiceConfig, text: str, previous_text: str | None = None) -> dict[str, object]:
    """The ElevenLabs request body: model_id, voice_settings (never speed), text, and previous_text when given."""
    body: dict[str, object] = {
        "text": text,
        "model_id": voice.model,
        "voice_settings": {"stability": voice.stability, "similarity_boost": voice.similarity_boost},
    }
    return body | ({"previous_text": previous_text} if previous_text is not None and previous_text else {})


def eleven_cache_key(voice_id: str, body: Mapping[str, object]) -> str:
    """16 hex chars of sha256(json.dumps([voice_id, body], sort_keys=True)): matches paid cache entries."""
    return hashlib.sha256(json.dumps([voice_id, body], sort_keys=True).encode()).hexdigest()[:16]


def secrets_file() -> Path:
    """papershop's sops-encrypted secrets (script/secrets): PAPERSHOP_SECRETS, else this checkout's own."""
    return Path(os.environ.get("PAPERSHOP_SECRETS") or Path(__file__).parents[2] / "secrets" / "secrets.json")


def eleven_key() -> str | None:
    """The ElevenLabs API key from ELEVENLABS_API_KEY or decrypted from secrets/secrets.json; never printed."""
    raw = os.environ.get("ELEVENLABS_API_KEY")
    if raw is not None and raw:
        return raw
    f = secrets_file()
    sops = shutil.which("sops") or str(f.parents[1] / ".cache" / "tools" / "secrets" / "bin" / "sops")
    if not f.is_file() or not Path(sops).is_file():
        return None
    try:
        r = subprocess.run(
            [sops, "decrypt", "--extract", '["ELEVENLABS_API_KEY"]', str(f)],
            capture_output=True,
            text=True,
            timeout=SOPS_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        raise VoiceError(f"could not read ElevenLabs key: sops timed out after {int(SOPS_TIMEOUT)} s") from None
    except (OSError, UnicodeDecodeError):
        raise VoiceError("could not run sops to read ElevenLabs key") from None
    if r.returncode != 0:
        raise VoiceError(f"could not read ElevenLabs key: sops exited with status {r.returncode}")
    return r.stdout.removesuffix("\r\n").removesuffix("\n") or None


def _validate_key(key: str | None) -> str:
    if key is None or not key:
        raise VoiceError(NO_KEY)
    if not re.fullmatch(r"[\x21-\x7e]+", key):
        raise VoiceError("ElevenLabs API key has a line break or character an HTTP header cannot hold")
    return key


def _ssl_context() -> ssl.SSLContext:
    """TLS context inside the Nix shell without SSL_CERT_FILE set: env var, system bundles, default."""
    ca = next(
        (p for p in (os.environ.get("SSL_CERT_FILE"), *CA_BUNDLES) if p is not None and p != "" and os.path.isfile(p)),
        None,
    )
    return ssl.create_default_context(cafile=ca) if ca is not None else ssl.create_default_context()


_ELEVEN_GATE = threading.Semaphore(ELEVEN_CONCURRENCY)
_ELEVEN_META_LOCK = threading.Lock()
_VOICE_LOCKS: dict[str, threading.Lock] = {}
_VOICE_WARMED: set[str] = set()
_CACHE_LOCKS: dict[Path, threading.Lock] = {}
_RETRY_409 = object()


def _lock_for[K](table: dict[K, threading.Lock], key: K) -> threading.Lock:
    with _ELEVEN_META_LOCK:
        return table.setdefault(key, threading.Lock())


def _eleven_post(url: str, key: str, body: Mapping[str, object]) -> dict[str, object]:
    """One POST to ElevenLabs using stdlib urllib; never passes through the key, server body, or raw exception text."""
    key = _validate_key(key)
    try:
        req = urllib.request.Request(url, method="POST", data=json.dumps(body).encode(),
                                     headers={"xi-api-key": key, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=ELEVEN_HTTP_TIMEOUT, context=_ssl_context()) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        msg = ELEVEN_HTTP_ERRORS.get(e.code) or ("ElevenLabs is failing, try again" if e.code >= 500 else "")
        err = VoiceError(f"ElevenLabs refused the request ({e.code})" + (f": {msg}" if msg else ""))
        err.code = e.code
        raise err from None
    except (urllib.error.URLError, ssl.SSLError, TimeoutError, socket.timeout, OSError, http.client.HTTPException, ValueError) as e:
        why = e.reason if isinstance(e, urllib.error.URLError) else e
        if isinstance(why, ssl.SSLError):
            raise VoiceError(f"TLS verification failed for api.elevenlabs.io; set SSL_CERT_FILE to a CA bundle (e.g. {CA_BUNDLES[0]})") from None
        if isinstance(why, (TimeoutError, socket.timeout)):
            raise VoiceError("request to api.elevenlabs.io timed out") from None
        raise VoiceError("could not reach api.elevenlabs.io" if isinstance(e, urllib.error.URLError) else "ElevenLabs request failed") from None
    try:
        data: object = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise VoiceError("ElevenLabs returned a response that is not JSON") from None
    if not isinstance(data, dict):
        raise VoiceError("ElevenLabs returned a response that is not a JSON object")
    return {str(k): v for k, v in data.items()}


def _stopped(stop: Callable[[], Exception | None] | None) -> None:
    if stop is not None and (err := stop()) is not None:
        raise err


class StopSignal(Protocol):
    def __call__(self, err: Exception | None = None) -> Exception | None: ...


@contextlib.contextmanager
def _guarded_acquire(
    lock: threading.Lock | threading.Semaphore,
    stop: Callable[[], Exception | None] | None = None,
) -> Generator[None]:
    if stop is None:
        with lock:
            yield
        return
    while True:
        _stopped(stop)
        if lock.acquire(timeout=0.05):
            break
    try:
        _stopped(stop)
        yield
    finally:
        lock.release()


def _acquire_flock(lf: IO[str] | IO[bytes] | int, cache_dir: Path, stop: Callable[[], Exception | None] | None = None) -> None:
    deadline = time.monotonic() + ELEVEN_LOCK_TIMEOUT
    while True:
        _stopped(stop)
        try:
            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise VoiceError(
                    f"another run is speaking this film (timed out waiting {int(ELEVEN_LOCK_TIMEOUT)} s for lock in {cache_dir})"
                ) from None
            time.sleep(0.05)
        except OSError as e:
            raise VoiceError(f"cannot write voice cache {cache_dir}: {e.strerror or 'lock failed'}") from None


@overload
def _eleven_request(
    voice: VoiceConfig,
    body: Mapping[str, object],
    key_fn: Callable[[], str | None] | None = None,
    stop: StopSignal | None = None,
    consume: None = None,
) -> dict[str, object]: ...


@overload
def _eleven_request[T](
    voice: VoiceConfig,
    body: Mapping[str, object],
    key_fn: Callable[[], str | None] | None = None,
    stop: StopSignal | None = None,
    consume: Callable[[dict[str, object]], T] = ...,
) -> T: ...


def _eleven_request[T](
    voice: VoiceConfig,
    body: Mapping[str, object],
    key_fn: Callable[[], str | None] | None = None,
    stop: StopSignal | None = None,
    consume: Callable[[dict[str, object]], T] | None = None,
) -> dict[str, object] | T:
    """Fetch one sentence: at most ELEVEN_CONCURRENCY in flight, first call for a voice alone, one 409 retry.
    When `consume` is given, it runs while the gate of two is still held so no new request starts after a
    validation or cache-write failure."""
    _stopped(stop)
    try:
        key = _validate_key((key_fn or eleven_key)())
    except Exception as e:
        err = e if isinstance(e, VoiceError) else VoiceError(f"ElevenLabs voice failed ({type(e).__name__})")
        if stop is not None:
            stop(err)
        raise err from None
    url = f"{ELEVEN_API}/text-to-speech/{voice.voice_id}/with-timestamps?output_format=pcm_24000"

    def call_once() -> dict[str, object] | T:
        for attempt in range(2):
            _stopped(stop)
            with _guarded_acquire(_ELEVEN_GATE, stop):
                raw_resp: object
                try:
                    raw_resp = _eleven_post(url, key, body)
                except VoiceError as e:
                    if e.code != 409 or attempt:
                        if stop is not None:
                            stop(e)
                        raise
                    raw_resp = _RETRY_409
                except Exception as e:
                    err = VoiceError(f"ElevenLabs voice failed ({type(e).__name__})")
                    if stop is not None:
                        stop(err)
                    raise err from None
                if raw_resp is not _RETRY_409:
                    if not isinstance(raw_resp, dict):
                        err = VoiceError("ElevenLabs returned a response that is not a JSON object")
                        if stop is not None:
                            stop(err)
                        raise err
                    checked_resp: dict[str, object] = {str(k): v for k, v in raw_resp.items()}
                    if consume is None:
                        return checked_resp
                    try:
                        return _voice_boundary(lambda: consume(checked_resp))
                    except Exception as e:
                        if stop is not None:
                            stop(e)
                        raise
            _stopped(stop)
            time.sleep(ELEVEN_RETRY_409)
        raise AssertionError("unreachable")

    if voice.voice_id not in _VOICE_WARMED:
        with _guarded_acquire(_lock_for(_VOICE_LOCKS, voice.voice_id), stop):
            if voice.voice_id not in _VOICE_WARMED:
                result = call_once()
                _VOICE_WARMED.add(voice.voice_id)
                return result
    return call_once()


def _voice_boundary[T](fn: Callable[[], T]) -> T:
    """Turn any unexpected non-VoiceError exception from ElevenLabs handling into a one-line VoiceError with class name only."""
    try:
        return fn()
    except VoiceError:
        raise
    except Exception as e:
        raise VoiceError(f"ElevenLabs voice failed ({type(e).__name__})") from None


def _decode_eleven(text: str, resp: Mapping[str, object]) -> tuple[np.ndarray, list[Token]]:
    """Validate and decode ElevenLabs' JSON answer (24 kHz 16-bit PCM + character alignment) into (audio, tokens)."""
    def run() -> tuple[np.ndarray, list[Token]]:
        if not isinstance(resp, dict):
            raise VoiceError("ElevenLabs returned a response without valid audio_base64 and alignment")
        audio_b64 = resp.get("audio_base64")
        al = resp.get("alignment")
        if not isinstance(audio_b64, str) or not isinstance(al, dict):
            raise VoiceError("ElevenLabs returned a response without valid audio_base64 and alignment")
        chars, starts, ends = al.get("characters"), al.get("character_start_times_seconds"), al.get("character_end_times_seconds")
        if not isinstance(chars, list) or not all(isinstance(c, str) and len(c) == 1 for c in chars):
            raise VoiceError("ElevenLabs alignment characters must be single characters")
        got = "".join(chars)
        if got != text:
            raise VoiceError(
                f"ElevenLabs alignment text does not match the sentence sent (got {len(got)} chars, expected {len(text)})"
            )
        if not isinstance(starts, list) or not isinstance(ends, list) or len(starts) != len(chars) or len(ends) != len(chars):
            raise VoiceError("ElevenLabs alignment timestamps do not match its characters")
        try:
            pcm = base64.b64decode(audio_b64, validate=True)
            if not pcm or len(pcm) % 2:
                raise ValueError
            audio = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768.0
        except Exception:
            raise VoiceError("ElevenLabs returned empty or unreadable PCM audio") from None
        dur = len(audio) / RATE
        prev: tuple[float, float] | None = None
        cs: list[float] = []
        ce: list[float] = []
        for s, e in zip(starts, ends):
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (s, e)):
                raise VoiceError("ElevenLabs alignment contains a non-numeric or non-finite timestamp")
            sf, ef = float(s), float(e)
            if (
                sf < 0.0
                or ef < sf
                or sf > dur + ELEVEN_END_SLACK
                or ef > dur + ELEVEN_END_SLACK
                or (prev is not None and (sf < prev[0] - 1e-6 or ef < prev[1] - 1e-6))
            ):
                raise VoiceError("ElevenLabs alignment timestamps are reversed, out of order, or outside the audio")
            prev = (sf, ef)
            cs.append(min(sf, dur))
            ce.append(min(ef, dur))
        toks: list[Token] = []
        i = 0
        while i < len(chars):
            if chars[i].isalnum():
                j = i
                while j < len(chars) and (chars[j].isalnum() or (chars[j] in "'’-" and j + 1 < len(chars) and chars[j + 1].isalnum())):
                    j += 1
                toks.append((text[i:j], cs[i] + LAG, ce[j - 1] + LAG))  # +LAG cancels finish()'s -LAG for Kokoro
                i = j
            else:
                i += 1
        return audio, toks

    return _voice_boundary(run)


def _write_cache(
    path: Path,
    write_fn: Callable[[BinaryIO], object],
    *,
    publish: Callable[[Path, Path], None] | None = None,
) -> os.stat_result:
    """Write a cache entry atomically and return the written temp file's stat before rename;
    any OS error becomes a plain one-line VoiceError."""
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
        with open(tmp, "wb") as f:
            write_fn(f)
            f.flush()
            st = os.fstat(f.fileno())
        if publish is None:
            os.replace(tmp, path)
        else:
            publish(tmp, path)
        return st
    except OSError as e:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        raise VoiceError(f"cannot write voice cache {path.parent}: {e.strerror or 'write failed'}") from None
    except BaseException:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def _read_eleven_cache(text: str, cf: Path) -> tuple[np.ndarray, list[Token]]:
    def run() -> tuple[np.ndarray, list[Token]]:
        try:
            data = json.loads(cf.read_text())
        except (OSError, ValueError):
            raise VoiceError(f"broken ElevenLabs cache entry {cf}") from None
        return _decode_eleven(text, data)

    return _voice_boundary(run)


def _load_voice_cache(path: Path) -> tuple[np.ndarray, list[Token]] | None:
    """Read and validate a processed `.cache/voice/*.npz` entry; discard and return None if unusable."""
    if not os.path.lexists(path):
        return None
    try:
        with np.load(path) as z:
            audio = np.array(z["audio"], copy=True)
            raw_tokens = json.loads(str(z["tokens"]))
        if (
            audio.ndim != 1
            or len(audio) == 0
            or not np.issubdtype(audio.dtype, np.floating)
            or not bool(np.all(np.isfinite(audio)))
            or not isinstance(raw_tokens, list)
        ):
            raise ValueError("invalid cached audio or tokens")
        dur = len(audio) / RATE
        tokens: list[Token] = []
        for item in raw_tokens:
            if not isinstance(item, (list, tuple)) or len(item) != 3:
                raise ValueError("invalid cached token shape")
            tok, s, e = item
            if not isinstance(tok, str) or isinstance(s, bool) or isinstance(e, bool):
                raise ValueError("invalid cached token types")
            sf, ef = float(s), float(e)
            if not (math.isfinite(sf) and math.isfinite(ef) and 0.0 <= sf <= ef <= dur + 1.0):
                raise ValueError("invalid cached token times")
            tokens.append((tok, sf, ef))
        return audio, tokens
    except Exception:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return None


def _ask_eleven(
    text: str,
    voice: VoiceConfig,
    previous_text: str | None,
    cache_dir: Path,
    on_paid: Callable[[int], object] | None = None,
    key_fn: Callable[[], str | None] | None = None,
    stop: StopSignal | None = None,
    voice_cache_path: Path | None = None,
) -> tuple[np.ndarray, list[Token], os.stat_result | None]:
    """One sentence spoken by ElevenLabs, locked per key across processes and cached as raw JSON.
    Returns (audio, tokens, wrote_voice_stat)."""
    body = eleven_body(voice, text, previous_text)
    cf = cache_dir / f"{eleven_cache_key(voice.voice_id, body)}.json"
    if cf.is_file():
        audio, tokens = _read_eleven_cache(text, cf)
        return audio, tokens, None
    _stopped(stop)
    with _guarded_acquire(_lock_for(_CACHE_LOCKS, cf.resolve()), stop):
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            lf = open(cf.with_name(f".{cf.stem}.lock"), "a+")
        except OSError as e:
            raise VoiceError(f"cannot write voice cache {cache_dir}: {e.strerror or 'write failed'}") from None
        with lf:
            _acquire_flock(lf, cache_dir, stop=stop)
            if cf.is_file():
                audio, tokens = _read_eleven_cache(text, cf)
                return audio, tokens, None

            def consume(resp: dict[str, object]) -> tuple[np.ndarray, list[Token], os.stat_result | None]:
                audio, tokens = _decode_eleven(text, resp)
                _write_cache(cf, lambda f: f.write(json.dumps(resp).encode()))
                wrote_stat = None
                if voice_cache_path is not None:
                    wrote_stat = _write_cache(voice_cache_path, lambda f: np.savez(f, audio=audio, tokens=json.dumps(tokens)))
                if on_paid:
                    on_paid(len(text))
                return audio, tokens, wrote_stat

            return _eleven_request(voice, body, key_fn=key_fn, stop=stop, consume=consume)


@functools.cache
def _source_digest(*objs: Callable[..., object] | type[object]) -> str:
    h = hashlib.sha256()
    for obj in objs:
        h.update(inspect.getsource(obj).encode())
    return h.hexdigest()[:16]


def local_synth_code() -> str:
    """Fingerprint of local raw synthesis: everything in _pool_code() plus client transport (_ask)."""
    return hashlib.sha256(
        json.dumps([
            _pool_digest(),
            _source_digest(_LOCAL_ASK),
        ]).encode()
    ).hexdigest()[:16]


def eleven_decode_code() -> str:
    """Fingerprint of ElevenLabs JSON->(audio, tokens) decoding: decoder constants (including LAG) and source."""
    return hashlib.sha256(
        json.dumps([
            RATE,
            ELEVEN_END_SLACK,
            LAG,
            _source_digest(_decode_eleven),
        ]).encode()
    ).hexdigest()[:16]


def raw_key(text: str, *, voice: VoiceConfig | None = None, previous_text: str | None = None) -> str:
    """Cache key for raw voice output (audio + raw tokens): depends on synthesis inputs and code
    (or for ElevenLabs, request parameters plus decoder constants/code), never finish/align for local."""
    is_local = voice is None or voice.is_local
    if is_local:
        payload = [text, local_synth_code()]
    else:
        payload = [
            "elevenlabs",
            voice.voice_id,
            voice.model,
            voice.stability,
            voice.similarity_boost,
            text,
            previous_text,
            eleven_decode_code(),
        ]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()


@functools.cache
def process_code() -> str:
    """Fingerprint of speech post-processing (finish + align + constants): changes processed speech, not raw cache."""
    h = hashlib.sha256()
    h.update(json.dumps([RATE, QUIET, LAG, FALL, HOP]).encode())
    for fn in (finish, spans, align):
        h.update(inspect.getsource(fn).encode())
    return h.hexdigest()[:16]


def processed_key(text: str, *, voice: VoiceConfig | None = None, previous_text: str | None = None) -> str:
    """Cache key for processed Spoken output: raw speech key plus finish/align code."""
    return hashlib.sha256(json.dumps([raw_key(text, voice=voice, previous_text=previous_text), process_code()]).encode()).hexdigest()


def stage_speech_code() -> str:
    """Fingerprint of the speech helpers and constants that staging actually runs (RATE and Spoken)."""
    return hashlib.sha256(json.dumps([RATE, _source_digest(Spoken)]).encode()).hexdigest()[:16]


def spoken_audio_digest(spoken: Spoken) -> str:
    """SHA-256 of a Spoken sentence's mono float32 samples (for sound cache keys)."""
    raw: object = object.__getattribute__(spoken, "samples")
    cached_d: object = object.__getattribute__(spoken, "_audio_digest")
    if raw is None and isinstance(cached_d, str) and cached_d:
        return cached_d
    samples = spoken.samples
    if samples is None:
        raise ValueError("spoken sentence has no audio samples")
    pcm = np.ascontiguousarray(samples, dtype="<f4").tobytes()
    return hashlib.sha256(pcm).hexdigest()


def spoken_digest(spoken: Spoken) -> list[float | list[float]]:
    """Content digest of a processed Spoken sentence for stage/picture keys: effective duration and word times."""
    return [float(spoken.seconds), list(spoken.starts), list(spoken.ends)]


@dataclass(frozen=True)
class _VoiceIndexEntry:
    size: int
    mtime_ns: int
    n_samples: int
    audio_digest: str
    tokens: list[Token]


_VOICE_INDEX_LOCK = threading.Lock()
_VOICE_INDEX_MEM: dict[Path, tuple[int, int, dict[str, dict[str, object]]]] = {}


@functools.lru_cache(maxsize=8)
def _finish_src_digest(fn: Callable[..., object]) -> str:
    try:
        return _source_digest(fn)
    except (OSError, TypeError):
        return f"dynamic:{id(fn)}"


def _voice_index_code() -> str:
    """Fingerprint of `finish` and its DSP constants; invalidates `.cache/index.json` if DSP changes."""
    return hashlib.sha256(
        json.dumps([RATE, QUIET, LAG, FALL, HOP, _finish_src_digest(finish)]).encode()
    ).hexdigest()[:16]


def _voice_index_path(keep: Path) -> Path | None:
    """Top-level `.cache/index.json` beside `.cache/voice/` (keeps `.cache/voice/` strictly `.npz`-only)."""
    return keep.parent / "index.json" if keep.name == "voice" and keep.parent.name == ".cache" else None


def _read_voice_index(keep: Path) -> dict[str, dict[str, object]]:
    """Read `.cache/index.json` (cached in-memory by mtime_ns and size)."""
    idx = _voice_index_path(keep)
    if idx is None:
        return {}
    try:
        st = idx.stat()
    except OSError:
        return {}
    sig = (st.st_mtime_ns, st.st_size)
    with _VOICE_INDEX_LOCK:
        hit = _VOICE_INDEX_MEM.get(idx)
        if hit is not None and (hit[0], hit[1]) == sig:
            return hit[2]
    try:
        data: object = json.loads(idx.read_text())
    except (OSError, ValueError):
        return {}
    raw_entries = data.get("voice") if isinstance(data, dict) else None
    if not isinstance(raw_entries, dict):
        return {}
    entries: dict[str, dict[str, object]] = {
        str(k): {str(ek): ev for ek, ev in v.items()}
        for k, v in raw_entries.items()
        if isinstance(k, str) and isinstance(v, dict)
    }
    with _VOICE_INDEX_LOCK:
        _VOICE_INDEX_MEM[idx] = (sig[0], sig[1], entries)
    return entries


def _lookup_voice_index(keep: Path, path: Path) -> _VoiceIndexEntry | None:
    """Validate and return the metadata index entry for `path`, or None on any mismatch."""
    try:
        st = path.stat()
    except OSError:
        return None
    entry = _read_voice_index(keep).get(path.name)
    if not isinstance(entry, dict):
        return None
    size = entry.get("size")
    mtime_ns = entry.get("mtime_ns")
    if (
        isinstance(size, bool) or not isinstance(size, int) or size != st.st_size
        or isinstance(mtime_ns, bool) or not isinstance(mtime_ns, int) or mtime_ns != st.st_mtime_ns
        or entry.get("code") != _voice_index_code()
    ):
        return None
    n_samples = entry.get("n_samples")
    audio_digest = entry.get("audio_digest")
    raw_tokens = entry.get("tokens")
    if (
        isinstance(n_samples, bool) or not isinstance(n_samples, int) or n_samples <= 0
        or not isinstance(audio_digest, str) or len(audio_digest) != 64
        or not isinstance(raw_tokens, list)
    ):
        return None
    tokens: list[Token] = []
    for item in raw_tokens:
        if not isinstance(item, (list, tuple)) or len(item) != 3:
            return None
        tok, s, e = item
        if (
            not isinstance(tok, str)
            or isinstance(s, bool) or not isinstance(s, (int, float))
            or isinstance(e, bool) or not isinstance(e, (int, float))
        ):
            return None
        tokens.append((tok, float(s), float(e)))
    return _VoiceIndexEntry(
        size=size,
        mtime_ns=mtime_ns,
        n_samples=n_samples,
        audio_digest=audio_digest,
        tokens=tokens,
    )


def _record_voice_index(keep: Path, path: Path, samples: np.ndarray, tokens: Sequence[Token],
                        stat_result: os.stat_result | None = None) -> str:
    """Record processed voice metadata for a newly-written `.npz` in `.cache/index.json`
    using the stat of the file descriptor written before rename (never re-stating the pathname)."""
    audio_digest = hashlib.sha256(np.ascontiguousarray(samples, dtype="<f4").tobytes()).hexdigest()
    idx = _voice_index_path(keep)
    if idx is None or stat_result is None:
        return audio_digest
    rec: dict[str, object] = {
        "code": _voice_index_code(),
        "size": stat_result.st_size,
        "mtime_ns": stat_result.st_mtime_ns,
        "n_samples": int(len(samples)),
        "audio_digest": audio_digest,
        "tokens": [[tok, float(s), float(e)] for tok, s, e in tokens],
    }
    with _lock_for(_CACHE_LOCKS, idx):
        entries = dict(_read_voice_index(keep))
        entries[path.name] = rec
        payload = json.dumps({"voice": entries}, sort_keys=True).encode()
        if len(payload) <= 1024 * 1024:  # stay under 1 MiB bookkeeping cap
            tmp = idx.parent / f".index.{os.getpid()}.{threading.get_ident()}.tmp"
            try:
                with open(tmp, "wb") as f:
                    f.write(payload)
                    f.flush()
                    st_idx = os.fstat(f.fileno())
                os.replace(tmp, idx)
                with _VOICE_INDEX_LOCK:
                    _VOICE_INDEX_MEM[idx] = (st_idx.st_mtime_ns, st_idx.st_size, entries)
            except OSError:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
    return audio_digest


def _read_voice_cache_readonly(path: Path) -> tuple[np.ndarray, list[Token]] | None:
    """Read and validate a `.cache/voice/*.npz` entry without ever writing or unlinking."""
    if not path.is_file():
        return None
    try:
        with np.load(path) as z:
            audio = np.array(z["audio"], copy=True)
            raw_tokens = json.loads(str(z["tokens"]))
        if (
            audio.ndim != 1
            or len(audio) == 0
            or not np.issubdtype(audio.dtype, np.floating)
            or not bool(np.all(np.isfinite(audio)))
            or not isinstance(raw_tokens, list)
        ):
            return None
        dur = len(audio) / RATE
        tokens = []
        for item in raw_tokens:
            if not isinstance(item, (list, tuple)) or len(item) != 3:
                return None
            tok, s, e = item
            if not isinstance(tok, str) or isinstance(s, bool) or isinstance(e, bool):
                return None
            sf, ef = float(s), float(e)
            if not (math.isfinite(sf) and math.isfinite(ef) and 0.0 <= sf <= ef <= dur + 1.0):
                return None
            tokens.append((tok, sf, ef))
        return audio, tokens
    except Exception:
        return None


def quantize_pcm16(audio: np.ndarray) -> np.ndarray:
    """Round mono float32 samples once to signed 16-bit little-endian integers."""
    scaled = np.asarray(audio, dtype=np.float32) * 32768.0
    clipped = np.clip(np.round(scaled), -32768, 32767)
    return np.asarray(clipped, dtype="<i2")


def _encode_pcm16_delta(pcm16: np.ndarray) -> bytes:
    """Lossless first-difference of signed 16-bit samples mod 2^16, as little-endian int16 bytes."""
    u = np.asarray(pcm16, dtype="<i2").view("<u2")
    d = np.empty_like(u)
    if len(u) > 0:
        d[0] = u[0]
    if len(u) > 1:
        diff = u[1:].astype(np.int32) - u[:-1].astype(np.int32)
        d[1:] = np.asarray(np.bitwise_and(diff, 0xFFFF), dtype="<u2")
    return d.view("<i2").tobytes()


def _decode_pcm16_delta(raw: bytes) -> np.ndarray:
    """Inverse of `_encode_pcm16_delta`: little-endian delta bytes back to signed 16-bit samples."""
    d = np.frombuffer(raw, dtype="<u2")
    u = np.asarray(np.bitwise_and(np.cumsum(d, dtype=np.uint64), np.uint64(0xFFFF)), dtype="<u2")
    return u.view("<i2").copy()


def kept_identity() -> dict[str, int | float | str]:
    """Semantic identity of kept local speech: version, voice, speed, weights revisions, rate and step.
    Excludes Python source text, transport code, thread counts, idle timeouts and package versions."""
    return {
        "version": KEPT_VERSION,
        "voice": VOICE,
        "speed": float(SPEED),
        "onnx_repo": ONNX_REPO,
        "onnx_rev": ONNX_REV,
        "kokoro_repo": KOKORO_REPO,
        "kokoro_rev": KOKORO_REV,
        "rate": RATE,
        "step": STEP,
    }


@functools.cache
def _pkg_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


@functools.cache
def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace").splitlines():
            key, sep, val = line.partition(":")
            if sep and key.strip().lower() in ("model name", "model", "hardware"):
                if name := val.strip():
                    return name
    except OSError:
        pass
    if sys.platform == "darwin":
        try:
            r = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            if r.returncode == 0 and (name := r.stdout.strip()):
                return name
        except (OSError, subprocess.SubprocessError):
            pass
    return platform.processor() or platform.machine() or "unknown"


def _kept_provenance() -> dict[str, str]:
    """Producer versions and CPU model recorded in kept speech headers for provenance only (never compared)."""
    return {
        "onnxruntime": _pkg_version("onnxruntime"),
        "misaki": _pkg_version("misaki"),
        "cpu": _cpu_model(),
    }


def _identity_matches(got: object, expected: int | float | str) -> bool:
    if isinstance(got, bool):
        return False
    if isinstance(expected, int):
        return isinstance(got, int) and got == expected
    if isinstance(expected, float):
        if not isinstance(got, (int, float)):
            return False
        try:
            return math.isfinite(got) and float(got) == expected
        except OverflowError:
            return False
    return isinstance(got, str) and got == expected


def _check_kept_identity(got_obj: object, path: Path) -> None:
    if not isinstance(got_obj, dict):
        raise VoiceError(f"broken local speech entry {path}: missing or invalid identity")
    expected = kept_identity()
    diffs: list[str] = []
    for key, exp_val in expected.items():
        if key not in got_obj:
            diffs.append(f"{key} (missing; current {exp_val!r})")
        else:
            got_val = got_obj[key]
            if not _identity_matches(got_val, exp_val):
                diffs.append(f"{key} (file {got_val!r}, current {exp_val!r})")
    for key in sorted(str(k) for k in got_obj if k not in expected):
        diffs.append(f"{key!r} (unexpected)")
    if diffs:
        raise VoiceError(
            f"incompatible local speech entry {path}: {', '.join(diffs)}; "
            f"delete {path.parent} and run: film render {path.parent.parent} --keep-speech"
        )


def _validate_local_tokens(
    raw_tokens: object,
    dur: float,
    path: Path,
) -> list[tuple[str, float, float]]:
    if not isinstance(raw_tokens, list) or not raw_tokens:
        raise VoiceError(f"broken local speech entry {path}: invalid tokens")
    tokens: list[tuple[str, float, float]] = []
    for item in raw_tokens:
        if not isinstance(item, (list, tuple)) or len(item) != 3:
            raise VoiceError(f"broken local speech entry {path}: invalid token shape")
        tok, s, e = item
        if (
            not isinstance(tok, str)
            or isinstance(s, bool)
            or isinstance(e, bool)
            or not isinstance(s, (int, float))
            or not isinstance(e, (int, float))
        ):
            raise VoiceError(f"broken local speech entry {path}: invalid token types")
        try:
            sf, ef = float(s), float(e)
        except (OverflowError, ValueError):
            raise VoiceError(f"broken local speech entry {path}: invalid token times") from None
        if not (math.isfinite(sf) and math.isfinite(ef) and 0.0 <= sf <= ef <= dur + 1.0):
            raise VoiceError(f"broken local speech entry {path}: invalid token times")
        if tokens and (sf < tokens[-1][1] or ef < tokens[-1][2]):
            raise VoiceError(f"broken local speech entry {path}: unordered token times")
        tokens.append((tok, sf, ef))
    return tokens


def local_cache_key(text: str) -> str:
    """16 hex chars of sha256(text): kept speech is addressed by the sentence sent to the pool."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def local_cache_path(local_dir: Path, text: str) -> Path:
    """Kept speech file path `<local_dir>/<key16>.xz` for a local-voice sentence."""
    return local_dir / f"{local_cache_key(text)}.xz"


def _local_cache_dir(keep: Path, local_cache: Path | None) -> Path | None:
    if local_cache is not None:
        return local_cache
    return keep.parents[1] / LOCAL_CACHE if keep.name == "voice" and keep.parent.name == ".cache" else None


def _decompress_local_cache(path: Path) -> bytes:
    """Read and decompress one bounded XZ stream from a kept local-speech file."""
    try:
        with open(path, "rb") as f:
            compressed = f.read(KEPT_MAX_COMPRESSED + 1)
    except OSError as e:
        raise VoiceError(f"broken local speech entry {path}: {e.strerror or 'cannot read'}") from None
    if len(compressed) > KEPT_MAX_COMPRESSED:
        raise VoiceError(
            f"broken local speech entry {path}: compressed size exceeds {KEPT_MAX_COMPRESSED} bytes"
        )
    try:
        dec = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=KEPT_MAX_LZMA_MEM)
        raw = dec.decompress(compressed, max_length=KEPT_MAX_DECOMPRESSED + 1)
    except (lzma.LZMAError, EOFError, OSError):
        raise VoiceError(f"broken local speech entry {path}: invalid xz data") from None
    if len(raw) > KEPT_MAX_DECOMPRESSED:
        raise VoiceError(
            f"broken local speech entry {path}: decompressed size exceeds {KEPT_MAX_DECOMPRESSED} bytes"
        )
    if not dec.eof:
        raise VoiceError(f"broken local speech entry {path}: truncated xz stream")
    if dec.unused_data:
        raise VoiceError(f"broken local speech entry {path}: trailing data after xz stream")
    return raw


def _read_local_cache(
    path: Path,
    text: str,
) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
    """Read and validate one kept local-voice sentence file; refuse damaged or incompatible entries in one line."""
    if path.is_dir():
        raise VoiceError(f"broken local speech entry {path}: is a directory")
    if path.is_symlink() and not path.exists():
        raise VoiceError(f"broken local speech entry {path}: dangling symlink")
    raw = _decompress_local_cache(path)
    if len(raw) < 8 or raw[:4] != _LOCAL_MAGIC:
        raise VoiceError(f"broken local speech entry {path}: bad header magic")
    head_len = int(struct.unpack("<I", raw[4:8])[0])
    if head_len == 0 or head_len > KEPT_MAX_HEADER or 8 + head_len > len(raw):
        raise VoiceError(f"broken local speech entry {path}: invalid or truncated header")
    try:
        header_obj: object = json.loads(raw[8:8 + head_len].decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise VoiceError(f"broken local speech entry {path}: invalid JSON header") from None
    if not isinstance(header_obj, dict):
        raise VoiceError(f"broken local speech entry {path}: header is not a JSON object")
    if header_obj.get("text") != text:
        raise VoiceError(f"mismatched local speech entry {path}: does not match this sentence")
    _check_kept_identity(header_obj.get("identity"), path)
    max_samples = (KEPT_MAX_DECOMPRESSED - 8 - head_len) // 2
    n_samples = header_obj.get("samples")
    if isinstance(n_samples, bool) or not isinstance(n_samples, int) or n_samples <= 0 or n_samples > max_samples:
        raise VoiceError(f"broken local speech entry {path}: invalid sample count")
    pcm_bytes = raw[8 + head_len:]
    if len(pcm_bytes) != n_samples * 2:
        raise VoiceError(f"broken local speech entry {path}: sample payload length mismatch")
    tokens = _validate_local_tokens(header_obj.get("tokens"), n_samples / RATE, path)
    pcm16 = _decode_pcm16_delta(pcm_bytes)
    audio = pcm16.astype(np.float32) / 32768.0
    return audio, tokens


def read_local_cache(path: Path, text: str) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
    """Read and validate one kept local-voice sentence file for `text` under the current kept identity."""
    return _read_local_cache(path, text)


def _load_local_cache(
    text: str,
    keep: Path,
    local_cache: Path | None,
) -> tuple[np.ndarray, list[tuple[str, float, float]]] | None:
    """Return kept local (audio_f32, raw_tokens) if present, None if absent, or raise VoiceError if damaged/incompatible."""
    local_dir = _local_cache_dir(keep, local_cache)
    if local_dir is None or not os.path.lexists(local_dir):
        return None
    if not local_dir.is_dir():
        raise VoiceError(f"broken local speech folder {local_dir}: not a directory")
    path = local_cache_path(local_dir, text)
    if not os.path.lexists(path):
        return None
    return _read_local_cache(path, text)


def _pack_local_cache(
    path: Path,
    text: str,
    audio: np.ndarray,
    tokens: object,
) -> tuple[bytes, np.ndarray, list[tuple[str, float, float]]]:
    """Quantize audio once to 16-bit PCM and pack into one bounded VSK1 xz stream."""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim != 1 or len(arr) == 0 or not bool(np.all(np.isfinite(arr))):
        raise VoiceError(f"cannot keep local speech {path}: invalid audio samples")
    pcm16 = quantize_pcm16(arr)
    valid_tokens = _validate_local_tokens(tokens, len(pcm16) / RATE, path)
    head = json.dumps(
        {
            "text": text,
            "identity": kept_identity(),
            "provenance": _kept_provenance(),
            "samples": int(len(pcm16)),
            "tokens": [[tok, s, e] for tok, s, e in valid_tokens],
        },
        separators=(",", ":"),
    ).encode("utf-8")
    if len(head) > KEPT_MAX_HEADER:
        raise VoiceError(f"cannot keep local speech {path}: header exceeds {KEPT_MAX_HEADER} bytes")
    payload = _LOCAL_MAGIC + struct.pack("<I", len(head)) + head + _encode_pcm16_delta(pcm16)
    if len(payload) > KEPT_MAX_DECOMPRESSED:
        raise VoiceError(f"cannot keep local speech {path}: payload exceeds {KEPT_MAX_DECOMPRESSED} bytes")
    compressed = lzma.compress(payload, format=lzma.FORMAT_XZ, preset=6)
    if len(compressed) > KEPT_MAX_COMPRESSED:
        raise VoiceError(f"cannot keep local speech {path}: compressed size exceeds {KEPT_MAX_COMPRESSED} bytes")
    return compressed, pcm16.astype(np.float32) / 32768.0, valid_tokens


def _keep_local_entry(
    kept_path: Path,
    text: str,
    produce: Callable[[], tuple[np.ndarray, object]],
    *,
    publish: Callable[[Path, Path], None] | None = None,
    stop: Callable[[], Exception | None] | None = None,
) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
    """Under per-entry thread and cross-process locks, validate and reuse an existing kept entry (refusing
    a damaged or incompatible one), or call `produce()` and atomically publish a missing entry."""
    _stopped(stop)
    local_dir = kept_path.parent
    with _guarded_acquire(_lock_for(_CACHE_LOCKS, kept_path.resolve()), stop):
        try:
            local_dir.mkdir(parents=True, exist_ok=True)
            lf = open(kept_path.with_name(f".{kept_path.stem}.lock"), "a+")
        except OSError as e:
            raise VoiceError(f"cannot write voice cache {local_dir}: {e.strerror or 'write failed'}") from None
        with lf:
            _acquire_flock(lf, local_dir, stop=stop)
            if os.path.lexists(kept_path):
                return _read_local_cache(kept_path, text)
            raw_audio, raw_tokens = produce()
            _stopped(stop)
            compressed, audio_q, valid_tokens = _pack_local_cache(kept_path, text, raw_audio, raw_tokens)
            _stopped(stop)
            _write_cache(kept_path, lambda f: f.write(compressed), publish=publish)
            return audio_q, valid_tokens


def _write_local_cache(
    path: Path,
    text: str,
    audio: np.ndarray,
    tokens: object,
    *,
    stop: Callable[[], Exception | None] | None = None,
) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
    """Quantize audio once to 16-bit PCM, publish kept local speech under locks without replacing an existing
    entry, and return the float32 samples and validated tokens of the entry on disk."""
    return _keep_local_entry(path, text, lambda: (audio, tokens), stop=stop)


PRONUNCIATIONS = "pronunciations.txt"
# Phonemes and the space from the pinned Kokoro config.json vocabulary (exclude punctuation).
INVENTORY = " ̃ʣʥʦʨᵝꭧAIOQSTWYᵊabcdefhijklmnopqrstuvwxyzɑɐɒæβɔɕçɖðʤəɚɛɜɟɡɥɨɪʝɯɰŋɳɲɴøɸθœɹɾɻʁɽʂʃʈʧʊʋʌɣɤχʎʒʔˈˌːʰʲ↓→↗↘ᵻ"
Position = tuple[int, int]  # chapter and sentence, both one-based


@dataclass(frozen=True, order=True)
class Occurrence:
    chapter: int
    sentence: int
    text: str
    offset: int
    word: str


def valid_sounds(ps: str) -> bool:
    return bool(ps.strip(" ̃ᵝᵊˈˌːʰʲ↓→↗↘")) and ps == ps.strip() and all(c in INVENTORY for c in ps)


@functools.cache
def _misaki() -> G2P:
    from misaki import en, espeak
    return en.G2P(trf=False, british=False, fallback=espeak.EspeakFallback(british=False), unk="")


_G2P_LOCK = threading.Lock()


@functools.lru_cache(maxsize=256)
def tokens(text: str) -> tuple[tuple[str, str, str], ...]:
    # The render threads share a single lazy tokenizer for checking corrected lines.
    with _G2P_LOCK:
        return tuple((str(t.text), str(t.phonemes or ""), str(t.whitespace)) for t in _misaki()(text)[1])


def word_offsets(text: str, word: str) -> dict[int, int]:
    """Character offset to Misaki token index, with exact spelling and punctuation."""
    result = {}
    at = 0
    for i, (name, _, _) in enumerate(tokens(text)):
        start = text.find(name, at)
        if start < 0:
            break
        if name == word:
            result[start] = i
        at = start + len(name)
    return result


def correctable(text: str, index: int) -> bool:
    """Exclude quantities and symbols whose sounds may belong to another token."""
    line = tokens(text)
    name, sounds, _ = line[index]
    if not sounds or not re.fullmatch(r"[^\W\d_]+(?:[-.’'][^\W\d_]+)*", name):
        return False
    # A preceding number may make this a unit, as in "10 kg".
    if index and line[index - 1][0][-1:].isdigit():
        return False
    return not any(c == "%" or unicodedata.category(c).startswith("S")
                   for neighbor, _, _ in line[max(0, index - 1):index + 2] for c in neighbor)


def normalize_sounds(ps: str) -> str:
    """Misaki English applies these replacements to inline phonemes too."""
    return ps.replace("ɾ", "T").replace("ʔ", "t")


def marked_line(text: str, position: Position, readings: dict[Occurrence, str]) -> str | None:
    entries = tuple((k, ps) for k, ps in readings.items() if (k.chapter, k.sentence) == position and k.text == text)
    return _checked_line(text, entries) if entries else text


@functools.lru_cache(maxsize=256)
def _checked_line(text: str, entries: tuple[tuple[Occurrence, str], ...]) -> str | None:
    """Reject markup if Misaki changes any other token, its whitespace or its sounds."""
    expected = list(tokens(text))
    for key, ps in entries:
        i = word_offsets(text, key.word).get(key.offset)
        if i is None:
            return None
        expected[i] = (key.word, normalize_sounds(ps), expected[i][2])
    # Insert from the right so offsets always refer to the unmarked sentence.
    marked = text
    for key, ps in sorted(entries, reverse=True):
        i = key.offset
        marked = f"{marked[:i]}[{key.word}](/{ps}/){marked[i + len(key.word):]}"
    return marked if tokens(marked) == tuple(expected) else None


def format_pronunciations(readings: dict[Occurrence, str]) -> str:
    return "".join(json.dumps({**vars(key), "sounds": ps}, ensure_ascii=False) + "\n"
                   for key, ps in sorted(readings.items()))


def read_pronunciations(root: Path) -> dict[Occurrence, str]:
    path = root / PRONUNCIATIONS
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise VoiceError(f"expected a regular file at {path}")
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError) as exc:
        raise VoiceError(f"cannot read {path}: {exc}") from None
    result: dict[Occurrence, str] = {}
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            fields = json.loads(line)
            ps = fields.pop("sounds")
            key = Occurrence(**fields)
            if (not all(type(n) is int and n > 0 for n in (key.chapter, key.sentence))
                    or type(key.offset) is not int or key.offset < 0 or not isinstance(key.text, str)
                    or not isinstance(key.word, str) or not key.word or not isinstance(ps, str)
                    or not key.text.startswith(key.word, key.offset) or key in result or not valid_sounds(ps)):
                raise ValueError
        except (ValueError, KeyError, TypeError, AttributeError):
            raise VoiceError(f"{path} line {number}: expected one occurrence and Kokoro phonemes") from None
        result[key] = ps
    return result


def local_text(text: str, keep: Path, local_cache: Path | None = None, *, position: Position | None = None) -> str:
    """Key both local caches by exactly what the pool sees. Align against the original text."""
    directory = _local_cache_dir(keep, local_cache)
    if directory is None:
        return text
    readings = read_pronunciations(directory.parent)
    if position is None:
        return text
    marked = marked_line(text, position, readings)
    if marked is None:
        raise VoiceError(f"{directory.parent / PRONUNCIATIONS}: unsafe token change at {position}")
    return marked


def cached_tokens(text: str, keep: Path, *, voice: VoiceConfig | None = None,
                  previous_text: str | None = None, local_cache: Path | None = None,
                  eleven_cache: Path | None = None,
                  position: Position | None = None) -> tuple[np.ndarray, list[tuple[str, float, float]]] | None:
    """Finished sentence audio and individual token times, before alignment to story cues."""
    local = voice is None or voice.is_local
    spoken = local_text(text, keep, local_cache, position=position) if local else text
    cached = _load_local_cache(spoken, keep, local_cache) if local else None
    if cached is None:
        key = raw_key(spoken, voice=voice, previous_text=previous_text)
        cached = _read_voice_cache_readonly(keep / f"{key[:40]}.npz")
    if cached is None and voice is not None and not voice.is_local:
        cache_dir = eleven_cache if eleven_cache is not None else keep.parents[1] / "elevenlabs_cache"
        cf = cache_dir / f"{eleven_cache_key(voice.voice_id, eleven_body(voice, text, previous_text))}.json"
        if cf.is_file():
            try:
                cached = _read_eleven_cache(text, cf)
            except VoiceError:
                cached = None
    return finish(*cached) if cached is not None else None


def load_cached_speech(text: str, words: tuple[str, ...], keep: Path, *,
                       voice: VoiceConfig | None = None, previous_text: str | None = None,
                       local_cache: Path | None = None, eleven_cache: Path | None = None,
                       position: Position | None = None) -> Spoken | None:
    """Read-only lookup of a cached Spoken sentence: speaks nothing, writes nothing, deletes nothing."""
    cached = cached_tokens(text, keep, voice=voice, previous_text=previous_text,
                           local_cache=local_cache, eleven_cache=eleven_cache, position=position)
    if cached is None:
        return None
    samples, tokens = cached
    starts, ends = align(text, words, tokens)
    return Spoken(samples, starts, ends)


def speak(
    text: str,
    words: tuple[str, ...],
    keep: Path,
    *,
    voice: VoiceConfig | None = None,
    previous_text: str | None = None,
    eleven_cache: Path | None = None,
    local_cache: Path | None = None,
    position: Position | None = None,
    keep_speech: bool = False,
    publish_local: Callable[[Path, Path], None] | None = None,
    on_paid: Callable[[int], object] | None = None,
    key_fn: Callable[[], str | None] | None = None,
    stop: StopSignal | None = None,
    on_miss: Callable[[], object] | None = None,
    use_index: bool = True,
) -> Spoken:
    """Speak one sentence and say when each of `words` (story.Sentence.words) starts and ends.
    The same text gives the same Spoken: for the local voice, kept speech in `kokoro_cache/` is read
    first (before `.cache/voice` and before the pool), and with `keep_speech=True` spoken sentences
    are quantised once to 16-bit PCM and written there atomically under per-entry locks. Otherwise the
    voice's own output is kept in `keep` (the film's own cache) under a key made from the engine, text,
    voice and settings (or model revisions for local), so a redo speaks only the sentences that changed
    and local/ElevenLabs caches never collide."""
    is_local = voice is None or voice.is_local
    spoken_text = local_text(text, keep, local_cache, position=position) if is_local else text
    key = raw_key(spoken_text, voice=voice, previous_text=previous_text)
    path = keep / f"{key[:40]}.npz"

    def run_speak() -> Spoken:
        if is_local:
            kept = _load_local_cache(spoken_text, keep, local_cache)
            if kept is not None:
                samples, tokens = finish(*kept)
                starts, ends = align(text, words, tokens)
                return Spoken(samples, starts, ends)
            if keep_speech:
                local_dir = _local_cache_dir(keep, local_cache)
                if local_dir is None:
                    raise VoiceError("cannot keep local speech without a film folder or local_cache directory")
                kept_path = local_cache_path(local_dir, spoken_text)

                def produce() -> tuple[np.ndarray, object]:
                    cached_raw = _load_voice_cache(path)
                    if cached_raw is not None:
                        return cached_raw
                    if on_miss is not None:
                        on_miss()
                    return _ask(spoken_text)

                audio_q, raw_tokens = _keep_local_entry(
                    kept_path, spoken_text, produce, stop=stop, publish=publish_local,
                )
                samples, tokens = finish(audio_q, raw_tokens)
                starts, ends = align(text, words, tokens)
                return Spoken(samples, starts, ends)
        if use_index:
            indexed = _lookup_voice_index(keep, path)
            if indexed is not None:
                try:
                    starts, ends = align(text, words, indexed.tokens)
                    return Spoken(
                        None,
                        starts,
                        ends,
                        _n_samples=indexed.n_samples,
                        _audio_digest=indexed.audio_digest,
                        _path=path,
                        _size=indexed.size,
                        _mtime_ns=indexed.mtime_ns,
                    )
                except Exception:
                    pass
        cached = _load_voice_cache(path)
        if cached is not None:
            try:
                samples, tokens = finish(*cached)
                starts, ends = align(text, words, tokens)
                return Spoken(samples, starts, ends)
            except Exception:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
        if on_miss is not None:
            on_miss()
        if voice is None or voice.is_local:
            audio, tokens = _ask(spoken_text)
            _stopped(stop)
            wrote_stat = _write_cache(
                path, lambda f: np.savez(f, audio=audio, tokens=json.dumps(tokens)), publish=publish_local,
            )
        else:
            cache_dir = eleven_cache if eleven_cache is not None else keep.parents[1] / "elevenlabs_cache"
            audio, tokens, wrote_stat = _ask_eleven(
                text, voice, previous_text, cache_dir,
                on_paid=on_paid, key_fn=key_fn, stop=stop, voice_cache_path=path,
            )
            if wrote_stat is None:
                wrote_stat = _write_cache(path, lambda f: np.savez(f, audio=audio, tokens=json.dumps(tokens)))
        samples, tokens = finish(audio, tokens)
        starts, ends = align(text, words, tokens)
        audio_digest = _record_voice_index(keep, path, samples, tokens, stat_result=wrote_stat)
        return Spoken(samples, starts, ends, _audio_digest=audio_digest)

    if is_local:
        return run_speak()
    return _voice_boundary(run_speak)


def finish(audio: np.ndarray, tokens: Sequence[Token]) -> tuple[np.ndarray, list[Token]]:
    """Cut the silence the voice leaves at both edges, and true the token times to the sound."""
    loud = np.flatnonzero(np.abs(audio) > QUIET)
    a, b = (int(loud[0]), int(loud[-1]) + 1) if len(loud) else (0, len(audio))
    level = np.sqrt(np.mean(np.pad(audio, (0, -len(audio) % HOP)).reshape(-1, HOP) ** 2, axis=1))
    sounding = level > FALL * level.max(initial=0)
    out: list[Token] = []
    for t, s, e in tokens:
        s = s - LAG
        k = min(int(e * RATE) // HOP, len(level))
        while k > int(s * RATE) // HOP + 1 and not sounding[k - 1]:
            k -= 1
        e = min(e - LAG, k * HOP / RATE)
        clamp = lambda x: min(max(x - a / RATE, 0.0), (b - a) / RATE)
        # The cut is where the first word's sound begins; its predicted start runs up to 60 ms past it.
        out.append((t, clamp(s) if out else 0.0, max(clamp(e), clamp(s))))
    return audio[a:b].copy(), out


def spans(text: str, pieces: Sequence[str]) -> list[tuple[int, int] | None]:
    """Where each piece sits in text, in order, as (start, end) character offsets or None. A piece
    matches by its letters and digits alone, so "SYN-ACK" finds "synack" and "*term*" finds "term"."""
    out: list[tuple[int, int] | None] = []
    at, low = 0, text.lower()
    for p in pieces:
        key = re.sub(r"[\W_]", "", p.lower()) or p.strip()
        m = re.compile(r"[\W_]*?".join(map(re.escape, key))).search(low, at) if key else None
        out.append((m.start(), m.end()) if m else None)
        at = m.end() if m else at
    return out


def align(text: str, words: Sequence[str], tokens: Sequence[Token]) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Each of the story's words timed by the voice's tokens it overlaps in the text. The two splits
    differ ("hash("cat")" is one word and three tokens; "$4.99" is two tokens), so they meet on
    character offsets. A word the voice says nothing for ("=" read as part of a neighbour) takes the
    moment between its neighbours."""
    tok = [(sp, s, e) for sp, (_, s, e) in zip(spans(text, [t[0] for t in tokens]), tokens) if sp]
    starts: list[float] = []
    ends: list[float] = []
    last = 0.0
    for sp in spans(text, words):
        hit = [(s, e) for (a, b), s, e in tok if sp and a < sp[1] and sp[0] < b]
        if hit:
            last = max(e for _, e in hit)
            starts.append(min(s for s, _ in hit))
            ends.append(last)
        else:
            nxt = [s for (a, _), s, _ in tok if sp and a >= sp[1]]
            starts.append(min(nxt, default=last))
            ends.append(starts[-1])
    return tuple(starts), tuple(ends)


# --- the voice, inside a worker -----------------------------------------------------------------------

class Voice:
    def __init__(self, threads: int = THREADS) -> None:
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from misaki import en, espeak
        self.g2p = en.G2P(trf=False, british=False, fallback=espeak.EspeakFallback(british=False), unk="")
        get = hf_hub_download
        self.vocab: dict[str, int] = json.loads(Path(get(KOKORO_REPO, "config.json", revision=KOKORO_REV)).read_text())["vocab"]
        self.styles = np.fromfile(get(ONNX_REPO, f"voices/{VOICE}.bin", revision=ONNX_REV), np.float32).reshape(-1, 1, 256)
        session_options_cls = getattr(ort, "SessionOptions")
        exec_mode = getattr(ort, "ExecutionMode")
        so = session_options_cls()
        so.intra_op_num_threads, so.inter_op_num_threads = threads, 1
        so.execution_mode = exec_mode.ORT_SEQUENTIAL
        self.sess = ort.InferenceSession(get(ONNX_REPO, "onnx/model.onnx", revision=ONNX_REV), so,
                                         providers=["CPUExecutionProvider"])

    def __call__(self, text: str) -> tuple[np.ndarray, list[Token]]:
        """The raw audio, and each spoken token as (text, start s, end s): the boundaries of its own
        sounds in the durations the audio was made from (KPipeline's join_timestamps starts a word
        half way through the space before it instead)."""
        _, tokens = self.g2p(text)
        chars: list[tuple[str, int]] = []  # (phoneme, index of its token; -1 for a space)
        for k, t in enumerate(tokens):
            chars += [(p, k) for p in t.phonemes or ""]
            chars += [(" ", -1)] if t.whitespace else []
        while chars and chars[-1][0] == " ":
            chars.pop()
        while chars and chars[0][0] == " ":
            chars.pop(0)
        assert chars, f"nothing to say: {text!r}"
        parts: list[np.ndarray] = []
        kept: list[tuple[str, int]] = []
        starts: list[float] = []
        ends: list[float] = []
        while chars:  # the model takes 510 sounds at most; a long run of spelled-out letters goes in pieces
            cut = len(chars) if len(chars) <= 510 else max((j for j in range(1, 510) if chars[j][0] == " "), default=510)
            piece = [c for c in chars[:cut] if c[0] in self.vocab]
            ids = [0, *(self.vocab[p] for p, _ in piece), 0]  # the style follows the unfiltered length, as KPipeline's
            audio, dur = self.sess.run(None, {"input_ids": np.array([ids], np.int64), "style": self.styles[cut - 1],
                                              "speed": np.array([SPEED], np.float32)})
            if not isinstance(audio, np.ndarray) or not isinstance(dur, np.ndarray):
                raise RuntimeError("unexpected non-array output from Kokoro ONNX session")
            edge = np.cumsum(np.round(dur[0]).astype(int)) * STEP / RATE + sum(map(len, parts)) / RATE
            kept = kept + piece
            starts.extend(float(x) for x in edge[:len(piece)])
            ends.extend(float(x) for x in edge[1:len(piece) + 1])
            parts, chars = parts + [audio[0].astype(np.float32)], chars[cut:]
        out: list[Token] = []
        for k, t in enumerate(tokens):
            at = [j for j, (p, i) in enumerate(kept) if i == k and p not in ';:,.!?—…"()“”']
            if at:
                out.append((t.text, float(starts[at[0]]), float(ends[at[-1]])))
        return np.concatenate(parts), out


# --- the pool: a server on a Unix socket, and the client side of it ---------------------------------

_voice: Voice | Exception | None = None


def _warm() -> None:
    global _voice
    try:
        _voice = Voice()
        _voice("A warm voice answers the first sentence of a film as fast as the last.")
    except Exception as e:  # raised, the pool would start the worker again forever and never answer
        _voice = e


def _say(text: str) -> tuple[bytes, list[Token] | str]:
    if isinstance(_voice, Exception):
        return b"", f"the voice could not start: {_voice!r}"
    if _voice is None:
        return b"", "the voice could not start: worker not initialized"
    try:
        audio, tokens = _voice(text)
        return audio.tobytes(), tokens
    except Exception as e:  # the client says what went wrong instead of finding the connection closed
        return b"", f"the voice could not speak {text!r}: {e!r}"


def serve() -> None:
    """Run the pool until nobody has asked for anything in IDLE seconds, or its socket is removed."""
    import multiprocessing
    import socketserver
    pool = multiprocessing.get_context("spawn").Pool(WORKERS, _warm)
    seen = [time.monotonic()]

    class Handler(socketserver.StreamRequestHandler):
        @override
        def handle(self) -> None:
            seen[0] = time.monotonic()
            audio, tokens = pool.apply(_say, (json.loads(self.rfile.readline()),))
            head = json.dumps(tokens).encode()
            self.wfile.write(struct.pack("<II", len(head), len(audio)) + head + audio)
            seen[0] = time.monotonic()
            if str(tokens).startswith("the voice could not start"):
                SOCKET.unlink(missing_ok=True)  # the next film starts a fresh pool, which may well start

    SOCKET.unlink(missing_ok=True)
    server = socketserver.ThreadingUnixStreamServer(str(SOCKET), Handler)  # closing it waits for the requests in hand
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while time.monotonic() - seen[0] < IDLE and SOCKET.exists():
        time.sleep(10)
    SOCKET.unlink(missing_ok=True)
    time.sleep(1)  # a film that connected just before the socket went is still taken in
    server.shutdown()
    server.server_close()
    pool.terminate()


_POOL_OBJS = (Voice, _warm, _say, serve)


def _pool_digest() -> str:
    """Full SHA-256 fingerprint of what the voice pool runs: model constants, Voice, worker entrypoints, and server."""
    h = hashlib.sha256()
    h.update(json.dumps([
        RATE, VOICE, SPEED, ONNX_REPO, ONNX_REV, KOKORO_REPO, KOKORO_REV, STEP, THREADS, IDLE,
    ]).encode())
    h.update(_source_digest(*_POOL_OBJS).encode())
    return h.hexdigest()


def _pool_code() -> str:
    """Fingerprint of what the voice pool runs: model constants, Voice, worker entrypoints, and server protocol."""
    return _pool_digest()[:10]


# A server started from older pool code would answer with older audio, so the socket is named by what the pool runs.
CODE = _pool_code()
SOCKET = HOME / f"pool-{CODE}.sock"


def start() -> None:
    """Have the pool running, starting it if need be, and return once it answers. A film calls this first
    thing, in a thread, so its first sentence does not wait the 13 s a cold pool takes."""
    _connect().close()


def _ask(text: str) -> tuple[np.ndarray, list[Token]]:
    with _connect() as s, s.makefile("rwb") as f:
        f.write(json.dumps(text).encode() + b"\n")
        f.flush()

        def read(n: int) -> bytes:  # a reply cut short must never be taken, and cached, as a shorter sentence
            if len(b := f.read(n)) < n:
                raise RuntimeError(f"the voice pool stopped mid-reply; see {HOME / 'pool.log'}")
            return b
        n, m = struct.unpack("<II", read(8))
        tokens = json.loads(read(n))
        if isinstance(tokens, str):
            raise RuntimeError(tokens)
        return np.frombuffer(read(m), np.float32).copy(), [(str(t[0]), float(t[1]), float(t[2])) for t in tokens]


_LOCAL_ASK = _ask


def _connect() -> socket.socket:
    """A connection to the pool, starting it first when it is not running. One process starts it;
    the others wait on the lock and then find it running."""
    def attempt() -> socket.socket | None:
        s = socket.socket(socket.AF_UNIX)
        try:
            s.connect(str(SOCKET))
            return s
        except OSError:
            s.close()
            return None

    if (s := attempt()) is not None:
        return s
    HOME.mkdir(parents=True, exist_ok=True)
    with open(HOME / "start.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (s := attempt()) is not None:
            return s
        with open(HOME / "pool.log", "ab") as log:
            subprocess.Popen([sys.executable, "-m", "film.words"], cwd=Path(__file__).parents[1],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        deadline = time.monotonic() + 120  # a cold pool answers in 15 s; a busy machine is slower
        while (s := attempt()) is None:
            if time.monotonic() > deadline:
                raise RuntimeError(f"the voice pool did not start in 120 s; see {HOME / 'pool.log'}")
            time.sleep(0.05)
        return s


if __name__ == "__main__":
    import importlib
    run_serve = getattr(importlib.import_module("film.words"), "serve")  # the workers must find these functions under the module's name
    run_serve()
