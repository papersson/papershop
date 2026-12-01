"""The sound: the narration laid on the chapter's time, and a key heard on the frame it is seen."""
from __future__ import annotations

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
# A key's loudest sample in the finished mix: where a key stays audible under speech without being
# louder than a real key beside a speaker. The old plugin kept effects at -24 dBFS, but a key there is
# lost under sibilants: typing through twelve whole sentences, a matched filter found 93% of the keys at
# -24 and 97-98% at -20 (~/drafts/studio-rewrite/build/words/keylab.py). Still 14 dB under the voice's
# loudness, and masked by it.
KEY_PEAK = 10 ** (-20 / 20)
KEY_SEEDS = (11, 23, 37, 53)  # four keys of one keyboard, so a run of typing is not one sample on a loop


def track(timeline: Timeline, spoken: list[words.Spoken]) -> tuple[np.ndarray, np.ndarray]:
    """The chapter's audio and its effects alone, both mono float32 at words.RATE and exactly as
    long as the timeline."""
    n = round(timeline.seconds * RATE)
    voice, fx = np.zeros(n), np.zeros(n)
    for (start, _), s in zip(timeline.sentences, spoken):
        lay(voice, s.samples, start)
    for k, t in enumerate(timeline.keys):
        rng = np.random.default_rng(k)  # which key and how hard it is struck follow from its index alone
        lay(fx, KEYS[rng.integers(len(KEYS))] * 10 ** (rng.uniform(-2, 0) / 20), t)
    voice = limit(voice * 10 ** ((LOUDNESS - lufs(voice)) / 20)) if voice.any() else voice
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


def key(seed: int) -> np.ndarray:
    """One soft mechanical key, 80 ms: a click of wide-band noise around 4-5 kHz held for 8 ms and
    then dying away, over a faint thump of the keycap bottoming out. One rise and one fall, so the
    stem holds exactly one onset per key; nothing tonal long enough to ring. The hold gives the click
    enough energy to be found under a voice without a louder peak."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(0.08 * RATE)) / RATE
    noise = np.fft.rfft(rng.standard_normal(len(t)))
    f = np.fft.rfftfreq(len(t), 1 / RATE)
    centre = rng.uniform(4000, 5500)  # each key a little brighter or duller than its neighbours
    noise *= np.exp(-0.5 * np.log(np.maximum(f, 1) / centre) ** 2)  # a wide band, no whistle
    click = np.fft.irfft(noise, len(t)) * np.exp(-np.maximum(t - 0.008, 0) / rng.uniform(0.008, 0.012))
    thump = np.sin(2 * np.pi * rng.uniform(150, 210) * t) * np.exp(-t / 0.012) * 0.2
    s = (click / np.abs(click).max() + thump) * np.minimum(t / 0.0004, 1)  # a 0.4 ms attack, never a step
    s *= np.clip((t[-1] - t) / 0.01, 0, 1)  # and a fade at the end, so nothing is cut off
    return s / np.abs(s).max() * KEY_PEAK


KEYS = [key(s) for s in KEY_SEEDS]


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


def _biquad_power(f, b, a):
    z = np.exp(-1j * 2 * np.pi * f / RATE)
    return np.abs((b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)) ** 2


# BS.1770's two filters at any rate, from their analogue prototypes as libebur128 derives them.
def _shelf(f):  # the head's lift: +4 dB above about 1.7 kHz
    k, q, vh = np.tan(np.pi * 1681.974450955533 / RATE), 0.7071752369554196, 10 ** (3.999843853973347 / 20)
    vb = vh ** 0.4996667741545416
    return _biquad_power(f, (vh + vb * k / q + k * k, 2 * (k * k - vh), vh - vb * k / q + k * k),
                         (1 + k / q + k * k, 2 * (k * k - 1), 1 - k / q + k * k))


def _highpass(f):  # nothing under 38 Hz counts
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
