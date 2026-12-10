"""The sound: narration laid on the timeline, keys on their samples, loudness by gain."""
import hashlib
import asyncio
import dataclasses
import json
import wave

import numpy as np
import pytest

from film import folder, sound, words
from film.pictures import frames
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
    timeline, _, _, fx = chapter(keys=(1.0, 1.4, 1.8))
    for t in timeline.keys:
        i = round(t * RATE)
        assert fx[i - 1] == 0 and np.abs(fx[i:i + 48]).max() > 0  # silent before, sounding within 2 ms


def test_keys_vary_by_index_and_never_by_chance():
    first, second = chapter(), chapter()
    assert np.array_equal(first[2], second[2])
    a, b = first[3], second[3]
    assert np.array_equal(a, b)
    hits = [b[round(t * RATE):round(t * RATE) + 960] for t in (1.0, 1.1, 1.2, 1.3)]
    assert len({h.tobytes() for h in hits}) > 1  # not one sample on a loop


def test_recorded_keys_keep_the_attack_and_fade_to_silence():
    for k in sound.KEYS:
        assert 0.17 <= len(k) / RATE <= 0.27
        assert k[0] == k[-1] == 0
        assert np.abs(k[:120]).max() >= sound.KEY_PEAK * 0.25
        tail = k[-240:]
        assert np.sqrt(np.mean(tail ** 2)) < sound.KEY_PEAK * 10 ** (-35 / 20)


def test_stroke_provenance_matches_every_bundled_byte():
    manifest = json.loads((sound.KEY_FILES[0].parent / "provenance.json").read_text())
    assert manifest["license"] == "CC0-1.0"
    assert manifest["sample_rate"] == RATE
    rows = manifest["strokes"]
    assert 8 <= len(rows) == len(sound.KEYS) <= 12
    assert [r["file"] for r in rows] == [p.name for p in sound.KEY_FILES]
    for row, path, key in zip(rows, sound.KEY_FILES, sound.KEYS):
        data = path.read_bytes()
        assert row["sha256"] == hashlib.sha256(data).hexdigest()
        assert row["bytes"] == len(data)
        with wave.open(str(path), "rb") as w:
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, RATE)
            assert w.getnframes() == row["end_sample"] - row["start_sample"] == len(key)
        assert row["start_seconds"] == row["start_sample"] / RATE
        assert row["end_seconds"] == row["end_sample"] / RATE


def test_each_cut_keeps_its_second_impact():
    # Independent measured impact windows from the source; a 65 ms cut or a long
    # zero-padded tick fails, as does a fade that erases the release impact.
    impacts_ms = (115, 125, 135, 110, 120, 110, 85, 95, 90, 120)
    for path, ms in zip(sound.KEY_FILES, impacts_ms):
        with wave.open(str(path), "rb") as w:
            raw = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(float)
        assert np.abs(raw).max() < 32767  # check source PCM, before normalization
        initial = max(np.sqrt(np.mean(raw[i:i + 120] ** 2)) for i in range(0, 1200, 120))
        second = raw[ms * 24:(ms + 10) * 24]
        assert len(second) == 240
        assert np.sqrt(np.mean(second ** 2)) > initial * 10 ** (-22 / 20)
        assert frames.KEY_SAMPLES >= len(raw)


def test_loader_preserves_pcm_shape_and_sets_peak(tmp_path):
    path = tmp_path / "key.wav"
    pcm = np.array([0, 300, -1000, 500, 0], dtype="<i2")
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        w.writeframes(pcm.tobytes())
    np.testing.assert_allclose(sound.load_key(path), pcm / 1000 * sound.KEY_PEAK)


def test_chapter_track_is_independent_of_preceding_chapters(monkeypatch, tmp_path):
    from film import make
    from film.pictures import stage
    from test_voice import _stub_film_pipeline, _make_disk_film, _local_ask
    from test_make import TWO_PLAN, chapter_text

    real_track = sound.track
    _stub_film_pipeline(monkeypatch, plan_text=TWO_PLAN, chapters_n=2)
    monkeypatch.setattr(sound, "track", real_track)
    monkeypatch.setattr(words, "_ask", _local_ask)
    preceding = (1.0, 1.4, 1.8)
    monkeypatch.setattr(stage, "stage", lambda ch, plan, drawings, spoken, look, *a:
                        Timeline(62.0, (), preceding if ch.n == 1 else (1.0,), look, ()))
    root = _make_disk_film(tmp_path / "film", {
        1: chapter_text("table"), 2: chapter_text("slot"),
    }, TWO_PLAN)
    # Chapter 2 can be built before chapter 1 has any cached metadata.
    asyncio.run(asyncio.wait_for(make.render(root, only=2), timeout=10))
    f = folder.Folder(root)
    ref = f.made_from(2)
    expected = np.load(ref.sound / "fx.npy")
    for preceding in ((1.0, 1.4, 1.8), (), (1.0, 1.4, 1.8, 2.2)):
        # A fresh folder forces staging instead of reusing the old picture entry.
        other = _make_disk_film(tmp_path / f"film-{len(preceding)}", {
            1: chapter_text("table"), 2: chapter_text("slot"),
        }, TWO_PLAN)
        asyncio.run(asyncio.wait_for(make.render(other), timeout=10))
        other_f = folder.Folder(other)
        actual = other_f.made_from(2)
        assert actual.sound.name == ref.sound.name
        np.testing.assert_array_equal(np.load(actual.sound / "fx.npy"), expected)
        preceding = (*preceding, 3.0)
        (other / "ch1.txt").write_text(chapter_text("bucket"))
        asyncio.run(asyncio.wait_for(make.render(other, only=1), timeout=10))
        assert other_f.made_from(2) == actual
        asyncio.run(asyncio.wait_for(make.render(other, only=2), timeout=10))
        assert other_f.made_from(2) == actual
        asyncio.run(asyncio.wait_for(make.render(other), timeout=10))
        assert other_f.made_from(2) == actual


def test_no_stroke_is_selected_twice_in_a_row():
    sequence = sound.key_sequence(1000)
    assert sequence == sound.key_sequence(1000)
    assert sequence[:42] == sound.key_sequence(42)
    indices = [index for index, _ in sequence]
    assert set(indices) == set(range(len(sound.KEYS)))
    assert all(a != b for a, b in zip(indices, indices[1:]))
    assert all(10 ** (-2 / 20) <= gain <= 1 for _, gain in sequence)


def test_track_keeps_selection_across_pauses_and_two_runs_in_one_sentence():
    timeline = Timeline(9.5, ((0.5, 9.0),), (1.0, 1.4, 1.8, 6.2, 6.6), None, ())
    _, fx = sound.track(timeline, [])  # no voice peak to trigger the common ceiling adjustment
    expected = np.zeros(len(fx))
    for t, (index, gain) in zip(timeline.keys, sound.key_sequence(len(timeline.keys))):
        sound.lay(expected, sound.KEYS[index] * gain, t)
    assert np.array_equal(fx, expected.astype(np.float32))
    indices = [index for index, _ in sound.key_sequence(len(timeline.keys))]
    assert all(a != b for a, b in zip(indices, indices[1:]))


def test_recording_bytes_invalidate_sound_cache(monkeypatch, tmp_path):
    for relative in folder.SOUND_CODE:
        dest = tmp_path / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((folder._CODE / relative).read_bytes())
    monkeypatch.setattr(folder, "_CODE", tmp_path)
    folder.code_for.cache_clear()
    try:
        before = folder.code_for(*folder.SOUND_CODE)
        path = tmp_path / "sounds/keys/key-01.wav"
        changed = bytearray(path.read_bytes())
        changed[100] ^= 1
        path.write_bytes(changed)
        assert folder.code_for(*folder.SOUND_CODE) != before
    finally:
        folder.code_for.cache_clear()


def test_replacing_a_recording_changes_the_next_track(monkeypatch, tmp_path):
    paths = []
    for src in sound.KEY_FILES:
        dest = tmp_path / src.name
        dest.write_bytes(src.read_bytes())
        paths.append(dest)
    monkeypatch.setattr(sound, "KEY_FILES", tuple(paths))
    tl = dataclasses.replace(chapter()[0], keys=(1.0,))
    _, before = sound.track(tl, [])
    selected = paths[sound.key_sequence(1)[0][0]]
    with wave.open(str(selected), "rb") as w:
        params = w.getparams()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").copy()
    pcm[100] = 1000 if pcm[100] != 1000 else -1000
    with wave.open(str(selected), "wb") as w:
        w.setparams(params)
        w.writeframes(pcm.tobytes())
    _, after = sound.track(tl, [])
    assert not np.array_equal(before, after)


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
