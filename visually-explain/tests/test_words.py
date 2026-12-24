"""The words, spoken. The fast tests use a stand-in voice; those marked slow speak through the real pool
(it starts on first use, about 15 s, and stays warm). Fast subset: pytest -m "not slow"."""
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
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
    assert s0 == 0.0  # the trimmed audio starts with the first word's sound, whatever the durations say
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


def test_the_same_text_gives_the_same_spoken_from_the_films_cache(monkeypatch, tmp_path):
    calls = fake_voice(monkeypatch, tmp_path / "pool")
    film, other = tmp_path / "film" / ".cache" / "voice", tmp_path / "other" / ".cache" / "voice"
    a = words.speak("one two three", ("one", "two", "three"), film)
    b = words.speak("one two three", ("one", "two", "three"), film)
    assert calls == ["one two three"]
    assert np.array_equal(a.samples, b.samples) and a.starts == b.starts and a.ends == b.ends
    assert len(list(film.iterdir())) == 1  # the finished file, no temporary left behind
    words.speak("one two three", ("one", "two", "three"), other)
    assert calls == ["one two three"] * 2  # another film starts with nothing
    assert not list((tmp_path / "pool").rglob("*.npz"))  # and the pool keeps no audio


def test_many_sentences_are_spoken_at_once(monkeypatch, tmp_path):
    calls = fake_voice(monkeypatch, tmp_path, delay=0.2)
    texts = [f"sentence number {i} here" for i in range(8)]
    out, t = [None] * 8, time.monotonic()
    threads = [threading.Thread(target=lambda i=i: out.__setitem__(i, words.speak(texts[i], tuple(texts[i].split()), tmp_path / "keep")))
               for i in range(8)]
    [th.start() for th in threads]
    [th.join() for th in threads]
    assert time.monotonic() - t < 1.0  # eight at once, not 1.6 s one after another
    assert sorted(calls) == sorted(texts) and all(len(s.starts) == 4 for s in out)


def test_an_interrupted_reply_is_refused_and_not_cached(monkeypatch, tmp_path):
    monkeypatch.setattr(words, "HOME", tmp_path)
    monkeypatch.setattr(words, "SOCKET", tmp_path / "pool.sock")
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(words.SOCKET))
    server.listen()

    def answer():  # a second of audio promised, 100 samples sent, then the connection drops
        conn, _ = server.accept()
        conn.makefile("rb").readline()
        conn.sendall(struct.pack("<II", 2, RATE * 4) + b"[]" + bytes(400))
        conn.close()

    threading.Thread(target=answer, daemon=True).start()
    with pytest.raises(RuntimeError):
        words.speak("one two", ("one", "two"), tmp_path / "keep")
    assert not (tmp_path / "keep").exists() or not list((tmp_path / "keep").iterdir())


def test_a_pool_going_idle_finishes_the_sentence_in_hand(monkeypatch, tmp_path):
    """The idle check may fire while a film is being spoken; the sentence in hand is answered first."""
    done = threading.Event()

    class Pool:
        def __init__(self, *_):
            pass

        def apply(self, f, args):
            time.sleep(2.5)  # longer than IDLE: the check fires while this sentence is spoken
            if done.is_set():
                raise RuntimeError("the pool was stopped under a request")
            return f(*args)

        def terminate(self):
            done.set()

    monkeypatch.setattr(multiprocessing, "get_context", lambda _: type("C", (), {"Pool": Pool}))
    monkeypatch.setattr(words, "_voice", lambda text: (burst(0.1), [(text, 0.3, 0.4)]))
    monkeypatch.setattr(words, "IDLE", 1)
    monkeypatch.setattr(words, "time", type("T", (), {"monotonic": time.monotonic, "sleep": lambda s: time.sleep(s / 10)}))
    monkeypatch.setattr(words, "HOME", tmp_path)
    monkeypatch.setattr(words, "SOCKET", tmp_path / "pool.sock")
    server = threading.Thread(target=words.serve, daemon=True)
    server.start()
    while not words.SOCKET.exists():
        time.sleep(0.01)
    audio, tokens = words._ask("hello")
    assert len(audio) == len(burst(0.1)) and tokens == [("hello", 0.3, 0.4)]
    server.join(10)
    assert done.is_set() and not server.is_alive()


# --- the real voice ---------------------------------------------------------------------------------------

SENTENCES = ["Two keys that hash to one slot share it as a chain.",
             "First, the key; next, the hash; last, the slot.",
             "Packets arrive late, out of order, or never."]


@pytest.mark.slow
@pytest.mark.parametrize("text", [SENTENCES[0], "First, wait for the packet.", "Send the packet to the next router."])
def test_a_real_sentence_is_trimmed_and_timed(text, tmp_path):
    s = words.speak(text, tuple(text.split()), tmp_path)
    assert len(s.starts) == len(s.ends) == len(text.split())
    assert np.abs(s.samples[:24]).max() > words.QUIET * 0.5 and np.abs(s.samples[-24:]).max() > 0  # sound at both edges
    assert s.starts[0] == 0.0 and s.ends[-1] <= s.seconds
    assert all(a <= b for a, b in zip(s.starts, s.starts[1:]))
    assert all(a <= b for a, b in zip(s.starts, s.ends))


@pytest.mark.slow
def test_word_starts_after_a_pause_land_within_a_frame_of_the_sound(tmp_path):
    """Where a word follows silence, the sound's rise is the truth to compare with."""
    errors = []
    for text in SENTENCES[1:]:
        s = words.speak(text, tuple(text.split()), tmp_path)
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


@pytest.mark.slow
def test_a_short_sentence_with_a_long_digest_is_spoken(tmp_path):
    """Five words, past the model's 510 sounds: spoken in pieces, the times running on across them."""
    text = "The SHA-512 digest is " + "a3f19b8e4d72c560" * 8 + "."
    s = words.speak(text, tuple(text.split()), tmp_path)
    assert s.seconds > 10 and all(a <= b for a, b in zip(s.starts, s.starts[1:]))
    assert s.ends[-1] == pytest.approx(s.seconds, abs=0.5)


@pytest.mark.slow
def test_a_pool_whose_voice_cannot_start_says_so(monkeypatch):
    """No weights and no network: the request fails with the reason instead of waiting forever."""
    tmp_path = words.Path(tempfile.mkdtemp())  # short: a socket's path has room for 107 bytes
    monkeypatch.setattr(words, "HOME", tmp_path / "visually-explain" / "voice")
    monkeypatch.setattr(words, "SOCKET", words.HOME / f"pool-{words.CODE}.sock")
    env = {**os.environ, "XDG_CACHE_HOME": str(tmp_path), "HF_HOME": str(tmp_path / "hf"), "HF_HUB_OFFLINE": "1"}
    words.HOME.mkdir(parents=True)
    pool = subprocess.Popen([sys.executable, "-m", "film.words"], cwd=words.Path(words.__file__).parents[1], env=env,
                            preexec_fn=lambda: os.sched_setaffinity(0, {min(os.sched_getaffinity(0))}))  # one worker
    out = []
    asker = threading.Thread(target=lambda: out.append(pytest.raises(RuntimeError, words._ask, "Hello.")), daemon=True)
    try:
        while not words.SOCKET.exists():
            assert pool.poll() is None
            time.sleep(0.05)
        asker.start()
        asker.join(60)
        assert out and "could not start" in str(out[0].value)
        assert pool.wait(30) is not None  # and the pool goes, so the next film starts a fresh one
    finally:
        words.SOCKET.unlink(missing_ok=True)
        pool.kill()
        shutil.rmtree(tmp_path)


def test_pool_socket_depends_only_on_pool_code(tmp_path):
    """Editing finish/align or ElevenLabs helpers keeps the pool socket name; editing pool code changes it."""
    import importlib.util

    def load_code(src_text: str, name: str) -> str:
        p = tmp_path / f"{name}.py"
        p.write_text(src_text)
        spec = importlib.util.spec_from_file_location(name, p)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        try:
            spec.loader.exec_module(mod)
            return mod.CODE
        finally:
            sys.modules.pop(name, None)

    orig = words.Path(words.__file__).read_text()
    base = load_code(orig, "words_base")
    assert base == words.CODE

    # Changing non-pool code (finish/align / ElevenLabs) leaves CODE unchanged
    edited_non_pool = orig.replace("ELEVEN_DEFAULT = \"spuds\"", "ELEVEN_DEFAULT = \"spuds\"  # edited", 1)
    edited_non_pool = edited_non_pool.replace("LAG = 0.040", "LAG = 0.045", 1)
    assert load_code(edited_non_pool, "words_non_pool") == base

    # Changing pool code (SPEED or Voice) changes CODE
    edited_pool = orig.replace("SPEED = 0.95", "SPEED = 0.96", 1)
    assert load_code(edited_pool, "words_pool") != base


def test_raw_speech_ignores_finish_align_while_processed_speech_follows_it(monkeypatch, tmp_path):
    """Raw speech cache key stays fixed when finish/align changes; processed key and spoken digest change."""
    calls = fake_voice(monkeypatch, tmp_path / "pool")
    keep = tmp_path / "film" / ".cache" / "voice"
    text, ws = "one two three", ("one", "two", "three")
    raw_before = words.raw_key(text)
    proc_before = words.processed_key(text)
    s1 = words.speak(text, ws, keep)
    d1 = words.spoken_digest(s1)
    assert calls == [text]

    monkeypatch.setattr(words, "LAG", words.LAG + 0.015)
    words.process_code.cache_clear()
    try:
        assert words.raw_key(text) == raw_before
        assert words.processed_key(text) != proc_before
        s2 = words.speak(text, ws, keep)
        assert calls == [text]  # raw audio reused without calling the voice pool
        assert words.spoken_digest(s2) != d1
    finally:
        words.process_code.cache_clear()


def test_local_raw_key_tracks_synth_constants_and_voice_source_only(monkeypatch, tmp_path):
    """Local raw_key tracks STEP, RATE, and Voice source, but ignores unrelated edits to words.py."""
    import importlib.util

    def eval_mod(src_text: str, name: str, fn):
        p = tmp_path / f"{name}.py"
        p.write_text(src_text)
        spec = importlib.util.spec_from_file_location(name, p)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        try:
            spec.loader.exec_module(mod)
            return fn(mod)
        finally:
            sys.modules.pop(name, None)

    text = "Two keys share one slot."
    base_key = words.raw_key(text)

    monkeypatch.setattr(words, "STEP", words.STEP + 100)
    assert words.raw_key(text) != base_key
    monkeypatch.undo()

    monkeypatch.setattr(words, "RATE", words.RATE + 1000)
    assert words.raw_key(text) != base_key
    monkeypatch.undo()

    orig = words.Path(words.__file__).read_text()
    assert eval_mod(orig, "words_rk_base", lambda m: m.raw_key(text)) == base_key

    # Unrelated edits to words.py (ElevenLabs constants, LAG) do not change local raw_key
    unrelated = orig.replace('ELEVEN_DEFAULT = "spuds"', 'ELEVEN_DEFAULT = "spuds"  # comment', 1)
    unrelated = unrelated.replace("LAG = 0.040", "LAG = 0.055", 1)
    assert eval_mod(unrelated, "words_rk_unrelated", lambda m: m.raw_key(text)) == base_key

    # Editing Voice.__call__ changes local raw_key
    edited_voice = orig.replace("edge = np.cumsum(", "edge = np.cumsum(  # changed\n            ", 1)
    assert eval_mod(edited_voice, "words_rk_voice", lambda m: m.raw_key(text)) != base_key


def test_local_raw_key_covers_worker_and_transport_code(tmp_path):
    """Brief 12 #1 (review 1): local raw_key includes everything _pool_code() includes (including _say, _warm, serve)
    plus client transport (_ask), so changing _say() invalidates cached .npz entries."""
    import importlib.util

    def load_mod(src_text: str, name: str):
        p = tmp_path / f"{name}.py"
        p.write_text(src_text)
        spec = importlib.util.spec_from_file_location(name, p)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    orig = words.Path(words.__file__).read_text()
    text = "Two keys share one slot."
    ws = tuple(text.split())
    base_mod = load_mod(orig, "words_r1_base")
    try:
        base_key = base_mod.raw_key(text)

        # Reviewer's reproduction: shift token timestamps in _say() by +100 ms
        edited_say = orig.replace(
            "return audio.tobytes(), tokens",
            "return audio.tobytes(), [(t, s + 0.1, e + 0.1) for t, s, e in tokens]",
            1,
        )
        assert edited_say != orig
        say_mod = load_mod(edited_say, "words_r1_say")
        try:
            assert say_mod.CODE != base_mod.CODE
            assert say_mod.raw_key(text) != base_key

            # End-to-end cache check with real _say() driving _ask() into a shared .cache/voice
            def fake_voice_fn(s):
                return burst(1.0), [(w, 0.35 + 0.1 * i, 0.45 + 0.1 * i) for i, w in enumerate(s.split())]

            for mod in (base_mod, say_mod):
                mod._voice = fake_voice_fn

                def wire(s, m=mod):
                    raw_audio, toks = m._say(s)
                    return np.frombuffer(raw_audio, np.float32).copy(), [tuple(t) for t in toks]

                mod._ask = wire

            shared = tmp_path / "shared_cache"
            clean = tmp_path / "clean_cache"
            s_orig = base_mod.speak(text, ws, shared)
            s_after = say_mod.speak(text, ws, shared)
            s_clean = say_mod.speak(text, ws, clean)
            assert s_after.starts == s_clean.starts and s_after.ends == s_clean.ends
            assert s_after.starts != s_orig.starts
        finally:
            sys.modules.pop("words_r1_say", None)

        # Editing _warm, serve, or _ask also changes local raw_key
        for tag, old, new in (
            ("warm", 'global _voice', 'global _voice  # changed'),
            ("serve", 'seen = [time.monotonic()]', 'seen = [time.monotonic()]  # changed'),
            ("ask", 'n, m = struct.unpack("<II", read(8))', 'n, m = struct.unpack("<II", read(8))  # changed'),
        ):
            edited = orig.replace(old, new, 1)
            assert edited != orig
            mod = load_mod(edited, f"words_r1_{tag}")
            try:
                assert mod.raw_key(text) != base_key, tag
            finally:
                sys.modules.pop(f"words_r1_{tag}", None)
    finally:
        sys.modules.pop("words_r1_base", None)


def test_eleven_paid_key_matches_kept_dns_cache_and_npz_tracks_decoder(monkeypatch, tmp_path):
    """ElevenLabs paid JSON key stays identical to kept dns cache; decoded .npz follows LAG and _decode_eleven."""
    import importlib.util
    from pathlib import Path
    from film import story

    dns_dir = Path.home() / "drafts" / "studio-rewrite" / "build" / "eleven" / "dns"
    if not (dns_dir / "elevenlabs_cache").is_dir():
        pytest.skip("kept dns ElevenLabs cache not present on this machine")

    voice = words.read_voice(dns_dir)
    text = "Say you want to open a page in your browser."
    ws = story.split_words(text)
    paid_key = words.eleven_cache_key(voice.voice_id, words.eleven_body(voice, text, None))
    assert paid_key == "704ec4d22def766a"
    kept_json = dns_dir / "elevenlabs_cache" / f"{paid_key}.json"
    assert kept_json.is_file()

    # Copy only the retained paid JSON answer; forbid any paid HTTP/key access
    ec = tmp_path / "elevenlabs_cache"
    ec.mkdir()
    shutil.copy2(kept_json, ec / kept_json.name)
    monkeypatch.setattr(words, "_eleven_post", lambda *a, **k: pytest.fail("must not make paid HTTP call"))
    forbid_key = lambda: pytest.fail("must not read API key when paid JSON is cached")

    keep = tmp_path / "keep"
    s1 = words.speak(text, ws, keep, voice=voice, eleven_cache=ec, key_fn=forbid_key)
    assert len(s1.starts) == len(ws)

    # Changing LAG must invalidate the decoded .npz while still reusing the retained paid JSON answer
    monkeypatch.setattr(words, "LAG", 0.055)
    s2 = words.speak(text, ws, keep, voice=voice, eleven_cache=ec, key_fn=forbid_key)
    s_clean = words.speak(text, ws, tmp_path / "keep_clean", voice=voice, eleven_cache=ec, key_fn=forbid_key)
    assert s2.starts == s_clean.starts and s2.ends == s_clean.ends

    # Editing _decode_eleven changes ElevenLabs raw_key without changing eleven_cache_key; editing Voice leaves it alone
    orig = words.Path(words.__file__).read_text()

    def eval_mod(src_text: str, name: str, fn):
        p = tmp_path / f"{name}.py"
        p.write_text(src_text)
        spec = importlib.util.spec_from_file_location(name, p)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        try:
            spec.loader.exec_module(mod)
            return fn(mod)
        finally:
            sys.modules.pop(name, None)

    base_raw = eval_mod(orig, "words_el_base", lambda m: m.raw_key(text, voice=voice))
    edited_dec = orig.replace("toks.append((text[i:j],", "toks.append((text[i:j],  # changed\n                    ", 1)
    dec_paid, dec_raw = eval_mod(
        edited_dec,
        "words_el_dec",
        lambda m: (m.eleven_cache_key(voice.voice_id, m.eleven_body(voice, text, None)), m.raw_key(text, voice=voice)),
    )
    assert dec_paid == paid_key
    assert dec_raw != base_raw

    edited_local = orig.replace("STEP = 600", "STEP = 601", 1)
    assert eval_mod(edited_local, "words_el_local", lambda m: m.raw_key(text, voice=voice)) == base_raw


def test_voice_index_avoids_reloading_npz_on_cache_hit_and_lazy_loads_samples(monkeypatch, tmp_path):
    """Cached speech metadata in .cache/voice/index.json avoids re-reading .npz on hits while
    lazily loading exact samples when `.samples` is accessed and invalidating on any .npz change."""
    from film import story

    text = "Cached speech stays fast."
    ws = story.split_words(text)
    raw_audio = np.full(int(1.2 * words.RATE), 0.15, np.float32)
    raw_tokens = [(w, 0.05 + 0.25 * i, 0.25 + 0.25 * i) for i, w in enumerate(ws)]
    monkeypatch.setattr(words, "_ask", lambda s: (raw_audio.copy(), list(raw_tokens)))

    keep = tmp_path / ".cache" / "voice"
    idx_file = tmp_path / ".cache" / "index.json"
    s1 = words.speak(text, ws, keep)
    assert idx_file.is_file()
    assert len(list(keep.iterdir())) == 1  # .cache/voice stays strictly .npz-only
    idx_before = idx_file.stat()

    # On a cache hit, neither _ask nor _load_voice_cache should run until `.samples` is accessed
    monkeypatch.setattr(words, "_ask", lambda s: pytest.fail("must not re-speak cached sentence"))
    loads = []
    orig_load = words._load_voice_cache

    def spy_load(p):
        loads.append(p)
        return orig_load(p)

    monkeypatch.setattr(words, "_load_voice_cache", spy_load)
    s2 = words.speak(text, ws, keep)
    assert loads == []
    assert idx_file.stat().st_mtime_ns == idx_before.st_mtime_ns  # zero writes on hit
    assert s2.seconds == s1.seconds and s2.starts == s1.starts and s2.ends == s1.ends
    assert words.spoken_digest(s2) == words.spoken_digest(s1)
    assert words.spoken_audio_digest(s2) == words.spoken_audio_digest(s1)
    assert loads == []

    # Accessing `.samples` lazily loads the exact processed audio
    assert np.array_equal(s2.samples, s1.samples)
    assert len(loads) == 1

    # Replacing `.samples` via dataclasses.replace updates seconds and audio digest cleanly
    import dataclasses
    s3 = dataclasses.replace(s2, samples=np.pad(s2.samples, (0, 800)))
    assert abs(s3.seconds - (s2.seconds + 800 / words.RATE)) < 1e-9
    assert words.spoken_audio_digest(s3) != words.spoken_audio_digest(s2)


def test_voice_index_records_written_file_stat_not_concurrent_replacement(monkeypatch, tmp_path):
    """Brief 27 #1 (review 18a finding 1): replacing the `.npz` between writing A and recording
    `.cache/index.json` must never pair A's metadata with B's stat."""
    from film import story

    text = "Hello."
    ws = story.split_words(text)
    audio_a = np.full(2400, 0.2, np.float32)  # 0.1 s
    tokens_a = [("Hello", 0.0, 0.1)]
    audio_b = np.full(4800, 0.3, np.float32)  # 0.2 s
    tokens_b = [("Hello", 0.0, 0.2)]

    keep = tmp_path / ".cache" / "voice"
    orig_record = words._record_voice_index
    replaced = []

    def interleave_record(k, p, samples, tokens, *args, **kwargs):
        # Simulate another process replacing `p` with valid B.npz right before index recording
        b_tmp = tmp_path / "B.npz"
        np.savez(b_tmp, audio=audio_b, tokens=json.dumps(tokens_b))
        os.replace(b_tmp, p)
        replaced.append(p)
        return orig_record(k, p, samples, tokens, *args, **kwargs)

    monkeypatch.setattr(words, "_ask", lambda s: (audio_a.copy(), list(tokens_a)))
    monkeypatch.setattr(words, "_record_voice_index", interleave_record)
    words.speak(text, ws, keep)
    assert len(replaced) == 1

    # Subsequent lookup must reject the stale A index entry against B's stat and load B
    monkeypatch.setattr(words, "_record_voice_index", orig_record)
    monkeypatch.setattr(words, "_ask", lambda s: pytest.fail("must load B from disk, not re-speak"))
    assert words._lookup_voice_index(keep, replaced[0]) is None
    got = words.speak(text, ws, keep)
    assert len(got.samples) == 4800
    assert got.seconds == pytest.approx(0.2)


def test_lazy_spoken_rejects_replaced_npz_and_render_falls_back_unindexed(monkeypatch, tmp_path):
    """Brief 27 #1 (review 18a finding 2): lazy loading validates size, mtime_ns, and audio digest,
    refusing mismatched bytes; `make.render` falls back to the unindexed path so key, timeline, and
    samples all come from the same bytes."""
    import asyncio
    import shutil
    from film import make, sound, story, writers
    from film.pictures import frames

    text = "Hello."
    ws = story.split_words(text)
    audio_a = np.full(2400, 0.2, np.float32)  # 0.1 s
    tokens_a = [("Hello", 0.0, 0.1)]
    audio_b = np.full(4800, 0.3, np.float32)  # 0.2 s
    tokens_b = [("Hello", 0.0, 0.2)]
    audio_same_len = np.full(2400, 0.4, np.float32)

    keep = tmp_path / "unit" / ".cache" / "voice"
    monkeypatch.setattr(words, "_ask", lambda s: (audio_a.copy(), list(tokens_a)))
    words.speak(text, ws, keep)
    npz_path = next(keep.glob("*.npz"))

    # 1. Size/mtime replacement raises VoiceCacheMismatch
    lazy1 = words.speak(text, ws, keep)
    np.savez(tmp_path / "b.npz", audio=audio_b, tokens=json.dumps(tokens_b))
    os.replace(tmp_path / "b.npz", npz_path)
    with pytest.raises(words.VoiceCacheMismatch):
        _ = lazy1.samples

    # 2. Even a same-size, same-mtime replacement with different PCM raises VoiceCacheMismatch
    keep2 = tmp_path / "unit2" / ".cache" / "voice"
    words.speak(text, ws, keep2)
    npz2 = next(keep2.glob("*.npz"))
    st_orig = npz2.stat()
    lazy2 = words.speak(text, ws, keep2)
    np.savez(tmp_path / "b2.npz", audio=audio_same_len, tokens=json.dumps(tokens_a))
    os.replace(tmp_path / "b2.npz", npz2)
    os.utime(npz2, ns=(st_orig.st_atime_ns, st_orig.st_mtime_ns))
    assert npz2.stat().st_size == st_orig.st_size
    with pytest.raises(words.VoiceCacheMismatch):
        _ = lazy2.samples

    # 3. End-to-end make.render: replace sentence 0's .npz after ch1 speak returns lazy A,
    #    with a forced sound-cache miss -> render must fall back unindexed so timeline, sound key,
    #    and encoded samples all match B.
    fix = Path(__file__).parent / "fixtures" / "hash"
    film_dir = tmp_path / "film"
    shutil.copytree(fix, film_dir)

    def synth(t):
        w = story.split_words(t)
        toks = [(tok, 0.05 + 0.25 * i, 0.25 + 0.25 * i) for i, tok in enumerate(w)]
        return np.full(int((0.1 + 0.25 * len(w)) * words.RATE), 0.1, np.float32), toks

    monkeypatch.setattr(words, "_ask", synth)
    for name in ("ask", "plan", "chapter", "warm"):
        monkeypatch.setattr(writers, name, lambda *a, **k: pytest.fail("must not call writers"))
    monkeypatch.setattr(frames, "render", lambda tl, d, out: out.write_bytes(b"pic"))
    monkeypatch.setattr(frames, "encode_audio", lambda s, out, cuts=None: out.write_bytes(hashlib.sha256(s.tobytes()).digest()))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out, frame_counts=None: out.write_bytes(b"mp4"))

    asyncio.run(make.render(film_dir))
    manifest_a = json.loads((film_dir / "film.json").read_text())
    s0_text = manifest_a["sentences"][0]["text"]
    s0_words = story.split_words(s0_text)
    s0_path = film_dir / ".cache" / "voice" / f"{words.raw_key(s0_text)[:40]}.npz"
    assert s0_path.is_file()

    # Build a longer valid voice B for sentence 0 (+0.5 s longer)
    b_toks = [(tok, 0.05 + 0.35 * i, 0.30 + 0.35 * i) for i, tok in enumerate(s0_words)]
    b_audio = np.full(int((0.6 + 0.35 * len(s0_words)) * words.RATE), 0.22, np.float32)

    # Force a sound-cache miss while keeping .cache/index.json; swap s0_path to B right after speak returns lazy A
    shutil.rmtree(film_dir / ".cache" / "sound")
    orig_sound_key = make.sound_key
    swapped = []
    recorded_tracks = []
    orig_track = sound.track

    def spy_sound_key(seconds, sentences, keys, spoken):
        if not swapped:
            swapped.append(True)
            tmp_b = tmp_path / "swap_b.npz"
            np.savez(tmp_b, audio=b_audio, tokens=json.dumps(b_toks))
            os.replace(tmp_b, s0_path)
        return orig_sound_key(seconds, sentences, keys, spoken)

    def spy_track(tl, spoken):
        recorded_tracks.append((tl.sentences[0], len(spoken[0].samples)))
        return orig_track(tl, spoken)

    monkeypatch.setattr(make, "sound_key", spy_sound_key)
    monkeypatch.setattr(sound, "track", spy_track)
    asyncio.run(make.render(film_dir))

    manifest_b = json.loads((film_dir / "film.json").read_text())
    expected_b_samples, _ = words.finish(b_audio, b_toks)
    assert swapped == [True]
    assert recorded_tracks and recorded_tracks[-1][1] == len(expected_b_samples)
    # Timeline and manifest updated to B's longer duration, matching the encoded samples
    s0_dur = manifest_b["sentences"][0]["end"] - manifest_b["sentences"][0]["start"]
    assert s0_dur == pytest.approx(len(expected_b_samples) / words.RATE, abs=1e-3)
    assert manifest_b["sentences"][0]["end"] > manifest_a["sentences"][0]["end"] + 0.4



def test_misaki_pronunciation_changes_only_the_named_word(tmp_path):
    from misaki import en, espeak

    g2p = en.G2P(trf=False, british=False, fallback=espeak.EspeakFallback(british=False), unk="")
    text = "A TCP client asks where the objects your code creates all live."
    keep = tmp_path / ".cache/voice"
    before = [(t.text, t.phonemes) for t in g2p(text)[1]]
    key = words.Occurrence(1, 2, text, text.index("live"), "live")
    (tmp_path / words.PRONUNCIATIONS).write_text(words.format_pronunciations({key: "lˈɪv"}))
    assert words.local_text(text, keep, position=(2, 2)) == text
    assert words.local_text(text, keep, position=(1, 1)) == text
    assert words.local_text(text.upper(), keep, position=(1, 2)) == text.upper()
    after = [(t.text, t.phonemes) for t in g2p(words.local_text(text, keep, position=(1, 2)))[1]]
    assert [(a, b) for a, b in zip(before, after, strict=True) if a != b] == [
        (("live", "lˈIv"), ("live", "lˈɪv"))
    ]


@pytest.mark.parametrize("kept", [False, True])
def test_pronunciation_cache_changes_only_matching_sentences(tmp_path, monkeypatch, kept):
    keep = tmp_path / ".cache/voice"
    path = tmp_path / words.PRONUNCIATIONS
    requests = []

    raw = [("Live", .3, .6), ("now", .65, 1.3)]

    def ask(text):
        requests.append(text)
        return burst(2 if "[" in text else 1), raw if "Live" in text else [("Olive", .3, 1.3)]

    monkeypatch.setattr(words, "_ask", ask)
    lines = ["Live—now.", "Olive."]

    key = words.Occurrence(1, 1, "Live—now.", 0, "Live")

    def render():
        for i, text in enumerate(lines, 1):
            spoken = words.speak(text, (text,), keep, position=(1, i), keep_speech=kept)
            if i == 1:
                assert spoken.starts == (0.0,)
                assert spoken.ends == pytest.approx((1.0 - words.LAG,))

    render()
    path.write_text(words.format_pronunciations({key: "lˈɪv"}))
    assert words.load_cached_speech(lines[0], (lines[0],), keep, position=(1, 1)) is None
    render()
    assert words.load_cached_speech(lines[0], (lines[0],), keep, position=(1, 1)) is not None
    assert len(words.speak("Live—now.", ("Live",), keep, position=(1, 1)).samples) == 2 * RATE
    assert len(words.speak("Live—now.", ("Live",), keep, position=(1, 2)).samples) == RATE
    path.write_text(words.format_pronunciations({key: "lˈIv"}))
    render()
    path.unlink()
    render()
    assert requests == [*lines, "[Live](/lˈɪv/)—now.", "[Live](/lˈIv/)—now."]


def test_pronunciations_are_local_only(tmp_path, monkeypatch):
    keep = tmp_path / ".cache/voice"
    (tmp_path / words.PRONUNCIATIONS).write_text("live /bad/\n")
    with pytest.raises(words.VoiceError, match="pronunciations.txt line 1"):
        words.speak("live", ("live",), keep)
    requests = []

    def paid(text, *args, **kwargs):
        requests.append(text)
        return burst(1), [("live", .3, 1.3)], None

    monkeypatch.setattr(words, "_ask_eleven", paid)
    words.speak("live", ("live",), keep, voice=words.parse_voice("elevenlabs"))
    assert requests == ["live"]
