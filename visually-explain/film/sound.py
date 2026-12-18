"""The sound: the narration laid on the chapter's time, and a key heard on the frame it is seen."""
from __future__ import annotations

import io
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import words
from .pictures.stage import Timeline

RATE = words.RATE
LOUDNESS = -16.0  # LUFS integrated: the usual target for spoken audio heard on phones
CEILING = 10 ** (-1.5 / 20)  # true peak: room for the codec, since AAC lifts clean audio's peaks by up to about 1 dB
# Kokoro's peaks stand 15 to 22 dB over its loudness (24 sentences measured), so gain alone reaches -16
# only with peaks up to +5.5 dBTP, or stays near -22 LUFS under the ceiling. The rare peaks above this
# (0.01 to 0.13% of samples at -16) are held down by a gain that dips for 20 ms around each; the
# keys come after it with room left for them.
VOICE_PEAK = 10 ** (-2.5 / 20)
HOLD = int(0.01 * RATE)  # the dip reaches 10 ms each side of a peak: smooth enough not to be heard as a click
# -10 dBFS: Patrik's pick by ear on 11 Dec 2026, from -18, -14 and -10 ("typing loud, close to the voice").
# Seeded variation takes another 0 to 2 dB off each recorded stroke.
KEY_PEAK = 10 ** (-10 / 20)
KEY_FILES = tuple(sorted((Path(__file__).parent / "sounds" / "keys").glob("key-*.wav")))
# Curated CC0 physical-contact sound kit (TASTE 2.4: zero procedural oscillators, opt-in per timeline).
CONTACT_DIR = Path(__file__).parent / "sounds" / "contact"
ENTER_FILE = CONTACT_DIR / "enter.wav"
CLICK_FILE = CONTACT_DIR / "click.wav"
ENTER_PEAK = 10 ** (-12.5 / 20)
CLICK_PEAK = 10 ** (-16.5 / 20)


def highpass_and_carve_voice(
    x: np.ndarray,
    sr: int = RATE,
    hp_hz: float = 85.0,
    voice_dip_db: float = -3.0,
) -> np.ndarray:
    """High-pass sub-bass rumble and gently carve the 1.5-3.8 kHz speech presence band in FFT domain."""
    n = len(x)
    if n < 16:
        return x.astype(np.float64, copy=True)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    spec = np.fft.rfft(x.astype(np.float64))
    hp = (freqs / hp_hz) ** 2 / (1.0 + (freqs / hp_hz) ** 2)
    dip_lin = 10.0 ** (voice_dip_db / 20.0)
    sigma = 950.0
    bell = 1.0 - (1.0 - dip_lin) * np.exp(-0.5 * ((freqs - 2400.0) / sigma) ** 2)
    return np.fft.irfft(spec * hp * bell, n)


def load_contact(
    path: Path,
    *,
    peak: float,
    hp_hz: float = 85.0,
    voice_dip_db: float = -3.0,
) -> tuple[np.ndarray, int]:
    """Load a bundled CC0 physical-contact WAV, voice-carved and scaled to `peak`, with its peak sample offset."""
    raw = _decode_key(path.read_bytes())
    shaped = highpass_and_carve_voice(raw, RATE, hp_hz=hp_hz, voice_dip_db=voice_dip_db)
    mag = float(np.abs(shaped).max())
    if mag <= 0.0:
        raise ValueError(f"silent contact sound: {path}")
    scaled = shaped / mag * peak
    return scaled, int(np.argmax(np.abs(scaled)))


def _duck_under_voice(fx: np.ndarray, voice: np.ndarray, dip_db: float = -3.5) -> np.ndarray:
    """Gently duck contact FX under active speech without touching silent spans."""
    if not voice.any() or not fx.any():
        return fx
    win = int(0.03 * RATE)
    sm = int(0.04 * RATE)
    v_env = np.sqrt(np.convolve(voice * voice, np.ones(win) / win, mode="same"))
    duck = np.where(v_env > 0.02, 10.0 ** (dip_db / 20.0), 1.0)
    duck = np.convolve(duck, np.ones(sm) / sm, mode="same")
    return fx * duck


def track(timeline: Timeline, spoken: list[words.Spoken]) -> tuple[np.ndarray, np.ndarray]:
    """The chapter's audio and its effects alone, both mono float32 at words.RATE and exactly as
    long as the timeline."""
    n = round(timeline.seconds * RATE)
    voice, fx = np.zeros(n), np.zeros(n)
    for (start, _), s in zip(timeline.sentences, spoken):
        samples = s.samples
        if samples is None:
            raise ValueError("spoken sentence has no audio samples")
        lay(voice, samples, start)
    keys = [load_key(path) for path in KEY_FILES]
    sequence = key_sequence(len(timeline.keys))
    for t, (index, gain) in zip(timeline.keys, sequence):
        lay(fx, keys[index] * gain, t)
    voice = limit(voice * 10 ** ((LOUDNESS - lufs(voice)) / 20)) if voice.any() else voice
    enters = getattr(timeline, "enters", ())
    clicks = getattr(timeline, "clicks", ())
    if enters or clicks:
        contact = np.zeros(n)
        if enters:
            ent, ent_pk = load_contact(ENTER_FILE, peak=ENTER_PEAK, hp_hz=85.0, voice_dip_db=-3.0)
            for t in enters:
                lay(contact, ent, max(0.0, t - ent_pk / RATE))
        if clicks:
            clk, clk_pk = load_contact(CLICK_FILE, peak=CLICK_PEAK, hp_hz=120.0, voice_dip_db=-4.0)
            for t in clicks:
                lay(contact, clk, max(0.0, t - clk_pk / RATE))
        fx = fx + _duck_under_voice(contact, voice)
    mix = voice + fx
    over = true_peak(mix) / CEILING
    if over > 1:  # the peaks between samples the limit did not see: the whole track a little quieter
        mix, fx = mix / over, fx / over
    return mix.astype(np.float32), fx.astype(np.float32)


def lay(into: np.ndarray, sound: np.ndarray, t: float) -> None:
    """Add sound into the track starting on the sample of time t, cut at the track's end."""
    i = round(t * RATE)
    if 0 <= i < len(into):
        part = sound[: len(into) - i]
        into[i:i + len(part)] += part


def limit(x: np.ndarray) -> np.ndarray:
    """x with every sample under VOICE_PEAK: around each one over it, the gain dips to what that
    sample needs, eased in and out over HOLD on each side. Everything else is untouched."""
    need = np.minimum(1.0, VOICE_PEAK / np.maximum(np.abs(x), 1e-12))
    g = np.ones(len(x) + 4 * HOLD)
    for i in np.flatnonzero(need < 1):  # a few hundred samples a minute
        g[i + HOLD:i + 3 * HOLD + 1] = np.minimum(g[i + HOLD:i + 3 * HOLD + 1], need[i])
    # A box average of width 2*HOLD+1 over a gain already held for HOLD on each side never rises
    # above what any sample in the box needs, so the peak itself is always fully held down.
    c = np.concatenate([[0], np.cumsum(g)])
    smooth = (c[2 * HOLD + 1:] - c[:-2 * HOLD - 1]) / (2 * HOLD + 1)
    return x * smooth[HOLD:HOLD + len(x)]


def load_key(path: Path) -> np.ndarray:
    """A bundled mono PCM16 stroke, normalized to the mix's key peak; no decoder or network."""
    return _decode_key(path.read_bytes()) * KEY_PEAK


@lru_cache(maxsize=32)
def _decode_key(data: bytes) -> np.ndarray:
    """Cache by content so replacing a WAV in a warm process replaces its samples too."""
    with wave.open(io.BytesIO(data), "rb") as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, RATE):
            raise ValueError(f"expected mono PCM16 at {RATE} Hz")
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64)
    if not len(x) or not np.any(x):
        raise ValueError("empty or silent key")
    return x / np.abs(x).max()


KEYS = [load_key(path) for path in KEY_FILES]


def key_sequence(count: int) -> list[tuple[int, float]]:
    """Seeded stroke and level per character, excluding the previous stroke from each draw."""
    previous = -1
    result = []
    for k in range(count):
        rng = np.random.default_rng(k)
        index = int(rng.integers(len(KEYS) - (previous >= 0)))
        if previous >= 0 and index >= previous:
            index += 1
        result.append((index, float(10 ** (rng.uniform(-2, 0) / 20))))
        previous = index
    return result


def lufs(x: np.ndarray) -> float:
    """Integrated loudness by ITU-R BS.1770-4: K-weighted, 400 ms blocks, gated at -70 LUFS and
    10 LU under the ungated mean. The K filter is applied by its magnitude in the frequency domain:
    block power does not depend on phase."""
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    grid = np.linspace(0, RATE / 2, 4097)  # the filters' response is smooth: worked out on 4097 points, not every bin
    y = np.fft.irfft(np.fft.rfft(x) * np.sqrt(np.interp(f, grid, _shelf(grid) * _highpass(grid))), len(x))
    block, hop = int(0.4 * RATE), int(0.1 * RATE)
    if len(y) < block:
        y = np.pad(y, (0, block - len(y)))
    c = np.concatenate([[0.0], np.cumsum(y * y)])  # every block's power from one running sum
    at = np.arange(0, len(y) - block + 1, hop)
    p = (c[at + block] - c[at]) / block
    loud = lambda q: -0.691 + 10 * np.log10(np.mean(q) + 1e-20)
    p = p[-0.691 + 10 * np.log10(p + 1e-20) > -70]
    if not len(p):
        return -70.0
    return float(loud(p[-0.691 + 10 * np.log10(p + 1e-20) > loud(p) - 10]))


def _biquad_power(
    f: np.ndarray,
    b: tuple[float, float, float],
    a: tuple[float, float, float],
) -> np.ndarray:
    z = np.exp(-1j * 2 * np.pi * f / RATE)
    return np.abs((b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)) ** 2


# BS.1770's two filters at any rate, from their analogue prototypes as libebur128 derives them.
def _shelf(f: np.ndarray) -> np.ndarray:  # the head's lift: +4 dB above about 1.7 kHz
    k, q, vh = np.tan(np.pi * 1681.974450955533 / RATE), 0.7071752369554196, 10 ** (3.999843853973347 / 20)
    vb = vh ** 0.4996667741545416
    return _biquad_power(f, (vh + vb * k / q + k * k, 2 * (k * k - vh), vh - vb * k / q + k * k),
                         (1 + k / q + k * k, 2 * (k * k - 1), 1 - k / q + k * k))


def _highpass(f: np.ndarray) -> np.ndarray:  # nothing under 38 Hz counts
    k, q = np.tan(np.pi * 38.13547087602444 / RATE), 0.5003270373238773
    a0 = 1 + k / q + k * k
    return _biquad_power(f, (1, -2, 1), (1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0))


PEAK_BLOCK, PEAK_PAD = 1024, 128  # oversampled a block at a time, with room each side for the ringing


def true_peak(x: np.ndarray) -> float:
    """The largest sample after 4x oversampling, as BS.1770 measures true peak. Between samples a peak
    stands at most about 3 dB over its neighbours, so only blocks holding a sample within 4 dB of the
    loudest are oversampled: a few dozen short transforms instead of one over the whole track."""
    if not len(x):
        return 0.0
    loud = np.abs(x).max()
    best = loud
    for b in np.unique(np.flatnonzero(np.abs(x) > loud * 10 ** (-4 / 20)) // PEAK_BLOCK):
        a = max(0, b * PEAK_BLOCK - PEAK_PAD)
        seg = x[a:b * PEAK_BLOCK + PEAK_BLOCK + PEAK_PAD]
        up = np.fft.irfft(np.fft.rfft(seg), 4 * len(seg)) * 4
        core = up[4 * (b * PEAK_BLOCK - a):4 * (b * PEAK_BLOCK - a + PEAK_BLOCK)]
        best = max(best, float(np.abs(core).max()))
    return float(best)
