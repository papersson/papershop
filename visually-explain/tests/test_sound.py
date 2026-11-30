"""The sound: narration laid on the timeline, keys on their samples, loudness by gain."""
import numpy as np
import pytest

from film import sound, words
from film.pictures.stage import Timeline
from film.words import RATE


def voice(seconds, seed):
    """A stand-in sentence: noise shaped like speech's syllables, peaky enough to need the limit."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * RATE)) / RATE
    x = rng.standard_normal(len(t)) * (0.55 + 0.45 * np.sin(2 * np.pi * 4 * t)) * 0.05
    x[rng.integers(len(t), size=3)] = 0.6  # the voice's rare spikes
    return words.Spoken(x.astype(np.float32), (0.0,), (seconds,))


def chapter(keys=(1.0, 1.1, 1.2, 1.3, 6.2, 6.3)):
    spoken = [voice(2.5, 1), voice(3.0, 2)]
    timeline = Timeline(seconds=9.5, sentences=((0.5, 3.0), (3.6, 6.6)), keys=keys, look=None, tracks=())
    return timeline, spoken, *sound.track(timeline, spoken)


def test_both_tracks_are_exactly_as_long_as_the_timeline():
    timeline, _, mix, fx = chapter()
    assert len(mix) == len(fx) == round(9.5 * RATE)
    assert mix.dtype == fx.dtype == np.float32


def test_each_sentence_starts_on_its_sample():
    timeline, spoken, mix, _ = chapter(keys=())
    for (start, _), s in zip(timeline.sentences, spoken):
        i = round(start * RATE)
        assert mix[i - 1] == 0 and mix[i] != 0  # silence before it, sound from its first sample


def test_each_key_starts_on_the_sample_of_its_time():
    timeline, _, _, fx = chapter()
    for t in timeline.keys:
        i = round(t * RATE)
        assert fx[i - 1] == 0 and np.abs(fx[i:i + 48]).max() > 0  # silent before, sounding within 2 ms


def test_keys_vary_by_index_and_never_by_chance():
    a, b = chapter()[3], chapter()[3]
    assert np.array_equal(a, b)
    hits = [b[round(t * RATE):round(t * RATE) + 960] for t in (1.0, 1.1, 1.2, 1.3)]
    assert len({h.tobytes() for h in hits}) > 1  # not one sample on a loop


def test_a_key_is_one_short_sound_under_the_voice():
    for k in sound.KEYS:
        assert np.abs(k).max() == pytest.approx(sound.KEY_PEAK)
        tail = k[int(0.05 * RATE):]
        assert np.sqrt(np.mean(tail ** 2)) < sound.KEY_PEAK * 10 ** (-40 / 20)  # gone in 50 ms: no ring
        e = np.add.reduceat(np.diff(k) ** 2, np.arange(0, len(k) - 1, 48))  # high-frequency energy, 2 ms steps
        rising = np.flatnonzero(e[1:] > 3 * e[:-1] + 1e-12)
        assert len(rising) <= 1  # one strike, no second click


def test_the_effects_are_silent_away_from_the_keys():
    timeline, _, _, fx = chapter()
    keep = np.ones(len(fx), bool)
    for t in timeline.keys:
        keep[round((t - 0.03) * RATE):round((t + 0.3) * RATE)] = False
    assert np.abs(fx[keep]).max() < 10 ** (-50 / 20)


def test_loud_enough_for_a_phone_and_never_over_the_ceiling():
    _, _, mix, _ = chapter()
    assert sound.lufs(mix.astype(float)) == pytest.approx(sound.LOUDNESS, abs=0.5)
    assert sound.true_peak(mix.astype(float)) <= sound.CEILING * 1.001


def test_the_limit_touches_only_the_peaks():
    x = np.full(RATE, 0.1)
    x[RATE // 2] = 1.0
    y = sound.limit(x)
    assert np.abs(y).max() <= sound.VOICE_PEAK + 1e-9
    assert np.array_equal(y[:RATE // 2 - 3 * sound.HOLD], x[:RATE // 2 - 3 * sound.HOLD])


def test_loudness_is_measured_as_bs1770_does():
    t = np.arange(10 * RATE) / RATE
    assert sound.lufs(np.sin(2 * np.pi * 997 * t)) == pytest.approx(-3.01, abs=0.05)  # the standard's own check
    assert sound.lufs(0.1 * np.sin(2 * np.pi * 997 * t)) == pytest.approx(-23.01, abs=0.05)
