"""The words, spoken. The fast tests use a stand-in voice; those marked slow speak through the real pool
(it starts on first use, about 15 s, and stays warm). Fast subset: pytest -m "not slow"."""
import threading
import time

import numpy as np
import pytest

from film import words
from film.words import RATE


def burst(seconds, lead=0.3, tail=0.4):
    """Silence, a second of sound, silence: a sentence as the voice returns it."""
    rng = np.random.default_rng(0)
    return np.concatenate([np.zeros(int(lead * RATE)), 0.3 * rng.standard_normal(int(seconds * RATE)),
                           np.zeros(int(tail * RATE))]).astype(np.float32)


def test_finish_cuts_the_edges_and_trues_the_times():
    audio, tokens = words.finish(burst(1.0), [("a", 0.35, 0.8), ("b", 0.8, 1.6)])
    assert len(audio) == RATE  # the second of sound, nothing around it
    (_, s0, e0), (_, s1, e1) = tokens
    assert s0 == pytest.approx(0.35 - words.LAG - 0.3)
    assert s1 == pytest.approx(0.8 - words.LAG - 0.3)
    assert e1 == pytest.approx(1.0, abs=0.011)  # the pause's breath is not the word's: it ends with the sound


def test_words_meet_tokens_on_the_text():
    text = 'The bucket is hash("cat") % 8, a SYN-ACK.'
    tokens = [("The", 0.0, 0.1), ("bucket", 0.1, 0.4), ("is", 0.4, 0.5), ('hash("cat', 0.5, 0.9), ('"', 0.9, 0.9),
              ("%", 0.9, 1.3), ("8", 1.3, 1.5), ("a", 1.7, 1.8), ("SYN", 1.8, 2.0), ("ACK", 2.0, 2.3)]
    starts, ends = words.align(text, ("The", "bucket", "is", 'hash("cat")', "%", "8,", "a", "SYN-ACK."), tokens)
    assert starts == (0.0, 0.1, 0.4, 0.5, 0.9, 1.3, 1.7, 1.8)
    assert ends == (0.1, 0.4, 0.5, 0.9, 1.3, 1.5, 1.8, 2.3)


def test_a_repeated_word_is_found_in_order_and_a_silent_one_waits_for_the_next():
    text = "two keys - two slots"
    tokens = [("two", 0.0, 0.2), ("keys", 0.2, 0.5), ("two", 0.7, 0.9), ("slots", 0.9, 1.3)]
    starts, ends = words.align(text, ("two", "keys", "-", "two", "slots"), tokens)
    assert starts == (0.0, 0.2, 0.7, 0.7, 0.9)
    assert ends[2] == starts[2]


def fake_voice(monkeypatch, tmp_path, delay=0.0):
    calls = []

    def ask(text):
        calls.append(text)
        time.sleep(delay)
        return burst(0.2 + len(text) / 100), [(w, 0.3 + 0.1 * i, 0.4 + 0.1 * i) for i, w in enumerate(text.split())]

    monkeypatch.setattr(words, "HOME", tmp_path)
    monkeypatch.setattr(words, "_ask", ask)
    return calls


def test_the_same_text_gives_the_same_spoken_from_the_cache(monkeypatch, tmp_path):
    calls = fake_voice(monkeypatch, tmp_path)
    a = words.speak("one two three", ("one", "two", "three"))
    b = words.speak("one two three", ("one", "two", "three"))
    assert calls == ["one two three"]
    assert np.array_equal(a.samples, b.samples) and a.starts == b.starts and a.ends == b.ends
    assert len(list((tmp_path / "cache").iterdir())) == 1  # the finished file, no temporary left behind


def test_many_sentences_are_spoken_at_once(monkeypatch, tmp_path):
    calls = fake_voice(monkeypatch, tmp_path, delay=0.2)
    texts = [f"sentence number {i} here" for i in range(8)]
    out, t = [None] * 8, time.monotonic()
    threads = [threading.Thread(target=lambda i=i: out.__setitem__(i, words.speak(texts[i], tuple(texts[i].split()))))
               for i in range(8)]
    [th.start() for th in threads]
    [th.join() for th in threads]
    assert time.monotonic() - t < 1.0  # eight at once, not 1.6 s one after another
    assert sorted(calls) == sorted(texts) and all(len(s.starts) == 4 for s in out)


# --- the real voice ---------------------------------------------------------------------------------------

SENTENCES = ["Two keys that hash to one slot share it as a chain.",
             "First, the key; next, the hash; last, the slot.",
             "Packets arrive late, out of order, or never."]


@pytest.mark.slow
def test_a_real_sentence_is_trimmed_and_timed():
    text = SENTENCES[0]
    s = words.speak(text, tuple(text.split()))
    assert len(s.starts) == len(s.ends) == 12
    assert np.abs(s.samples[:24]).max() > words.QUIET * 0.5 and np.abs(s.samples[-24:]).max() > 0  # sound at both edges
    assert 0 <= s.starts[0] < 0.02 and s.ends[-1] <= s.seconds
    assert all(a <= b for a, b in zip(s.starts, s.starts[1:]))
    assert all(a <= b for a, b in zip(s.starts, s.ends))


@pytest.mark.slow
def test_word_starts_after_a_pause_land_within_a_frame_of_the_sound():
    """Where a word follows silence, the sound's rise is the truth to compare with."""
    errors = []
    for text in SENTENCES[1:]:
        s = words.speak(text, tuple(text.split()))
        level = 20 * np.log10(np.sqrt(np.convolve(s.samples.astype(float) ** 2, np.ones(240) / 240, "same")) + 1e-9)
        loud = level > level.max() - 35
        for w, start in zip(text.split()[:-1], s.starts[1:]):
            if w[-1] in ",;":  # the next word comes after a pause
                rise = [i for i in range(int((start - 0.15) * RATE), int((start + 0.15) * RATE)) if loud[i] and not loud[i - 1]]
                errors.append(min((abs(i / RATE - start) for i in rise), default=1.0))
    assert len(errors) >= 4 and float(np.median(errors)) < 1 / 30


@pytest.mark.slow
def test_the_pool_answers_bit_for_bit_the_same_from_any_worker():
    texts = [SENTENCES[2]] * 6
    out = [None] * 6
    threads = [threading.Thread(target=lambda i=i: out.__setitem__(i, words._ask(texts[i]))) for i in range(6)]
    [th.start() for th in threads]
    [th.join() for th in threads]
    assert all(np.array_equal(o[0], out[0][0]) and o[1] == out[0][1] for o in out)
