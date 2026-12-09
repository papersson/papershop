"""Kept local speech (`kokoro_cache/`): format, keying, reading before `.cache/voice` and the pool,
atomic writing via `film render --keep-speech`, strict refusal of damaged/mismatching entries,
consistent path across every speaking command, and fresh-synthesis bounds against kept fixtures."""
from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import lzma
import os
import shutil
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from film import cast, lint, make, score, sound, story, words, writers
from film.pictures import frames

FIXTURES = Path(__file__).parent / "fixtures"
INC_FIXTURES = Path(__file__).parents[1] / "incremental" / "fixtures"


def _synthetic_ask(text: str, *, offset: float = 0.0000123, freq: float = 220.0) -> tuple[np.ndarray, list]:
    """Deterministic local-voice stand-in whose float32 samples are NOT already exact multiples of 1/32768."""
    ws = story.split_words(text)
    n = int((0.16 + 0.25 * len(ws)) * words.RATE)
    t = np.arange(n, dtype=np.float32) / words.RATE
    lead = int(0.05 * words.RATE)
    audio = np.zeros(n, dtype=np.float32)
    body = 0.25 * np.sin(2.0 * np.pi * freq * t[lead:-lead]) + 0.1 * np.sin(2.0 * np.pi * (freq * 1.5) * t[lead:-lead])
    audio[lead:-lead] = (body + offset).astype(np.float32)
    tokens = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
    return audio, tokens


def _stub_media(monkeypatch) -> None:
    """Stub only video raster/encode and audio AAC encode while keeping REAL stage, SVGs, and sound.track."""
    monkeypatch.setattr(
        frames,
        "render",
        lambda tl, d, out: out.write_bytes(hashlib.sha256(repr(tl).encode()).digest()),
    )
    monkeypatch.setattr(
        frames,
        "encode_audio",
        lambda s, out, cuts=None: out.write_bytes(hashlib.sha256(np.ascontiguousarray(s, "<f4").tobytes()).digest()),
    )
    monkeypatch.setattr(
        frames,
        "join",
        lambda pics, audio, out, frame_counts=None: out.write_bytes(
            b"".join(p.read_bytes() for p in pics) + b"".join(a.read_bytes() for a in audio)
        ),
    )
    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(b"png"))


def _block_pool(monkeypatch) -> None:
    def _boom(*_a, **_k):
        pytest.fail("must read kept speech from kokoro_cache/, never contact the voice pool")

    monkeypatch.setattr(words, "_ask", _boom)
    monkeypatch.setattr(words, "_connect", _boom)
    monkeypatch.setattr(words, "start", _boom)


def _run_cli(monkeypatch, argv: list[str], capsys) -> tuple[int, str, str]:
    monkeypatch.setattr(make.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)
    with pytest.raises(SystemExit) as exc:
        make.main(argv)
    io_out = capsys.readouterr()
    code = exc.value.code if isinstance(exc.value.code, int) else 1
    return code, io_out.out, io_out.err


def _pack_raw_entry(header: dict, pcm_bytes: bytes, *, magic: bytes = words._LOCAL_MAGIC) -> bytes:
    head = json.dumps(header, separators=(",", ":")).encode("utf-8")
    payload = magic + struct.pack("<I", len(head)) + head + pcm_bytes
    return lzma.compress(payload, format=lzma.FORMAT_XZ, preset=6)


def test_pcm16_quantize_and_delta_roundtrip():
    """Quantisation rounds once with clipping and is idempotent; mod-2^16 first-difference is exact."""
    edge = np.array([-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 0.0000152587890625], dtype=np.float32)
    q = words.quantize_pcm16(edge)
    expected = np.round(edge * 32768).clip(-32768, 32767).astype("<i2")
    assert q.dtype == np.dtype("<i2")
    assert np.array_equal(q, expected)
    # Round-trip float32 -> int16 -> float32 -> int16 is idempotent
    as_f32 = q.astype(np.float32) / 32768.0
    assert np.array_equal(words.quantize_pcm16(as_f32), q)

    # Lossless delta coding across full int16 range including worst-case wraparound
    for arr in (
        np.array([0], dtype="<i2"),
        np.array([-32768, 32767, -32768, 32767, 0, -1, 1, -32768], dtype="<i2"),
        words.quantize_pcm16(_synthetic_ask("One smooth speech-like sentence.")[0]),
    ):
        raw_delta = words._encode_pcm16_delta(arr)
        assert len(raw_delta) == len(arr) * 2
        decoded = words._decode_pcm16_delta(raw_delta)
        assert decoded.dtype == np.dtype("<i2")
        assert np.array_equal(decoded, arr)


def test_local_cache_key_is_sentence_addressed_and_identity_mismatch_is_refused(tmp_path, monkeypatch):
    """Kept speech is addressed by the unmarked sentence alone; header identity mismatches are refused
    in one line (never treated as a miss), while THREADS/IDLE/provenance changes still hit kept speech."""
    text = "The hash function turns a key into a bucket."
    expected_key = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    assert words.local_cache_key(text) == expected_key
    assert len(expected_key) == 16
    assert words.local_cache_key(text + " ") != expected_key

    # Filename depends only on sentence text; raw_key() / .cache/voice keeps tracking THREADS and IDLE
    base_raw_key = words.raw_key(text)
    for attr, new_val in (
        ("KEPT_VERSION", words.KEPT_VERSION + 1),
        ("VOICE", "af_bella"),
        ("SPEED", words.SPEED + 0.05),
        ("ONNX_REPO", "other/repo"),
        ("ONNX_REV", "0" * 40),
        ("KOKORO_REPO", "other/kokoro"),
        ("KOKORO_REV", "1" * 40),
        ("RATE", words.RATE // 2),
        ("STEP", words.STEP // 2),
        ("THREADS", words.THREADS + 1),
        ("IDLE", words.IDLE + 60),
    ):
        with monkeypatch.context() as m:
            m.setattr(words, attr, new_val)
            assert words.local_cache_key(text) == expected_key, attr

    for attr, new_val in (("THREADS", words.THREADS + 1), ("IDLE", words.IDLE + 60)):
        with monkeypatch.context() as m:
            m.setattr(words, attr, new_val)
            assert words.raw_key(text) != base_raw_key, attr

    # Write kept speech under current identity and inspect stored header
    film_dir = tmp_path / "film"
    keep = film_dir / ".cache" / "voice"
    local_dir = film_dir / words.LOCAL_CACHE
    ws = story.split_words(text)
    asked: list[str] = []

    def ask(t: str):
        asked.append(t)
        return _synthetic_ask(t, freq=220.0)

    monkeypatch.setattr(words, "_ask", ask)
    kept_spoken = words.speak(text, ws, keep, keep_speech=True)
    assert asked == [text]
    entry = words.local_cache_path(local_dir, text)
    assert entry.is_file()
    original_bytes = entry.read_bytes()

    raw = lzma.decompress(original_bytes, format=lzma.FORMAT_XZ)
    head_len = int(struct.unpack("<I", raw[4:8])[0])
    header = json.loads(raw[8:8 + head_len].decode("utf-8"))
    assert header["identity"] == words.kept_identity()
    assert set(header["identity"]) == {
        "version",
        "voice",
        "speed",
        "onnx_repo",
        "onnx_rev",
        "kokoro_repo",
        "kokoro_rev",
        "rate",
        "step",
    }
    assert set(header["provenance"]) == {"onnxruntime", "misaki", "cpu"}
    assert all(isinstance(v, str) and v for v in header["provenance"].values())

    # Changing THREADS or IDLE does NOT invalidate kept speech (pool blocked!)
    with monkeypatch.context() as m:
        _block_pool(m)
        m.setattr(words, "THREADS", words.THREADS + 2)
        m.setattr(words, "IDLE", words.IDLE + 120)
        got = words.speak(text, ws, keep)
        assert np.array_equal(got.samples, kept_spoken.samples)

    # Changing provenance alone (onnxruntime, misaki, cpu) is never compared and still loads cleanly
    diff_prov_header = {
        **header,
        "provenance": {"onnxruntime": "0.0.0-other", "misaki": "0.0.0-other", "cpu": "Another CPU"},
    }
    prov_dir = tmp_path / "prov_film"
    prov_entry = words.local_cache_path(prov_dir / words.LOCAL_CACHE, text)
    prov_entry.parent.mkdir(parents=True, exist_ok=True)
    prov_entry.write_bytes(_pack_raw_entry(diff_prov_header, raw[8 + head_len:]))
    with monkeypatch.context() as m:
        _block_pool(m)
        got_prov = words.speak(text, ws, prov_dir / ".cache" / "voice")
        assert np.array_equal(got_prov.samples, kept_spoken.samples)

    # Changing any semantic identity field refuses the existing kept file (never falls back to synthesis)
    with monkeypatch.context() as m:
        _block_pool(m)
        for attr, field_name, new_val in (
            ("KEPT_VERSION", "version", words.KEPT_VERSION + 1),
            ("VOICE", "voice", "af_bella"),
            ("SPEED", "speed", words.SPEED + 0.05),
            ("ONNX_REPO", "onnx_repo", "other/repo"),
            ("ONNX_REV", "onnx_rev", "0" * 40),
            ("KOKORO_REPO", "kokoro_repo", "other/kokoro"),
            ("KOKORO_REV", "kokoro_rev", "1" * 40),
            ("RATE", "rate", words.RATE // 2),
            ("STEP", "step", words.STEP // 2),
        ):
            with monkeypatch.context() as inner:
                inner.setattr(words, attr, new_val)
                for keep_flag in (False, True):
                    with pytest.raises(words.VoiceError) as exc:
                        words.speak(text, ws, keep, keep_speech=keep_flag)
                    msg = str(exc.value)
                    assert len(msg.splitlines()) == 1, (attr, msg)
                    assert str(entry) in msg, (attr, msg)
                    assert field_name in msg, (attr, msg)
                    assert str(local_dir) in msg and f"film render {film_dir} --keep-speech" in msg, (attr, msg)
                with pytest.raises(words.VoiceError) as exc_ro:
                    words.load_cached_speech(text, ws, keep)
                assert str(entry) in str(exc_ro.value) and field_name in str(exc_ro.value), attr
    assert entry.read_bytes() == original_bytes

    # A sentence with no kept file is still an ordinary miss (synthesised, and written if keep_speech=True)
    new_text = "A brand new sentence with no kept file yet."
    new_ws = story.split_words(new_text)
    asked.clear()
    words.speak(new_text, new_ws, keep)
    assert asked == [new_text]
    assert not words.local_cache_path(local_dir, new_text).exists()
    words.speak(new_text, new_ws, keep, keep_speech=True)
    assert words.local_cache_path(local_dir, new_text).is_file()


def test_kept_speech_is_read_before_voice_cache_and_before_pool(tmp_path, monkeypatch):
    """When `kokoro_cache/` holds a sentence, it wins over `.cache/voice/`, `.cache/index.json`, and the pool."""
    film_dir = tmp_path / "film"
    keep = film_dir / ".cache" / "voice"
    local_dir = film_dir / words.LOCAL_CACHE
    text = "Kept speech comes before the voice cache."
    ws = story.split_words(text)

    # First populate `.cache/voice/` AND `.cache/index.json` with a 440 Hz tone
    monkeypatch.setattr(words, "_ask", lambda t: _synthetic_ask(t, freq=440.0))
    from_voice_cache = words.speak(text, ws, keep)
    assert (film_dir / ".cache" / "index.json").is_file()

    # Now write a 220 Hz tone into `kokoro_cache/` directly
    raw_220, toks_220 = _synthetic_ask(text, freq=220.0)
    kept_path = words.local_cache_path(local_dir, text)
    q_220, _ = words._write_local_cache(kept_path, text, raw_220, toks_220)
    want_samples, _ = words.finish(q_220, toks_220)
    assert not np.array_equal(from_voice_cache.samples, want_samples)

    # Block the pool completely; both speak() and load_cached_speech() must serve the 220 Hz kept speech
    _block_pool(monkeypatch)
    misses: list[int] = []
    got = words.speak(text, ws, keep, on_miss=lambda: misses.append(1))
    assert misses == []
    assert np.array_equal(got.samples, want_samples)

    got_ro = words.load_cached_speech(text, ws, keep)
    assert got_ro is not None and np.array_equal(got_ro.samples, want_samples)


def test_damaged_or_mismatching_kept_file_is_refused_and_never_overwritten(tmp_path, monkeypatch, capsys):
    """Any damaged, oversized, trailing-junk, bad-token, or mismatching file in `kokoro_cache/` is refused
    in one line naming it, never overwritten."""
    text = "One sentence with kept speech."
    ws = story.split_words(text)
    raw_audio, raw_tokens = _synthetic_ask(text)
    pcm16 = words.quantize_pcm16(raw_audio)
    delta_bytes = words._encode_pcm16_delta(pcm16)
    good_identity = words.kept_identity()
    good_header = {
        "text": text,
        "identity": good_identity,
        "provenance": {"onnxruntime": "1.0.0", "misaki": "0.1.0", "cpu": "test-cpu"},
        "samples": int(len(pcm16)),
        "tokens": [[t, s, e] for t, s, e in raw_tokens],
    }
    valid_xz = _pack_raw_entry(good_header, delta_bytes)

    bad_cases: list[tuple[str, bytes | str]] = [
        ("empty_file", b""),
        ("garbage_not_xz", b"not valid xz bytes at all"),
        ("truncated_xz", valid_xz[:-10]),
        ("trailing_junk", valid_xz + b"junk"),
        ("concatenated_xz_streams", valid_xz + lzma.compress(b"second stream", format=lzma.FORMAT_XZ)),
        ("bad_magic", _pack_raw_entry(good_header, delta_bytes, magic=b"NOPE")),
        ("truncated_header", lzma.compress(words._LOCAL_MAGIC + struct.pack("<I", 999) + b"{}", format=lzma.FORMAT_XZ)),
        ("bad_json", lzma.compress(words._LOCAL_MAGIC + struct.pack("<I", 3) + b"{!!", format=lzma.FORMAT_XZ)),
        ("non_dict_json", lzma.compress(words._LOCAL_MAGIC + struct.pack("<I", 2) + b"[]", format=lzma.FORMAT_XZ)),
        ("wrong_text", _pack_raw_entry({**good_header, "text": "Another sentence."}, delta_bytes)),
        ("missing_identity", _pack_raw_entry({k: v for k, v in good_header.items() if k != "identity"}, delta_bytes)),
        ("non_dict_identity", _pack_raw_entry({**good_header, "identity": []}, delta_bytes)),
        ("identity_missing_field", _pack_raw_entry({**good_header, "identity": {k: v for k, v in good_identity.items() if k != "step"}}, delta_bytes)),
        ("identity_extra_field", _pack_raw_entry({**good_header, "identity": {**good_identity, "extra": 1}}, delta_bytes)),
        ("identity_bool_version", _pack_raw_entry({**good_header, "identity": {**good_identity, "version": True}}, delta_bytes)),
        ("wrong_rate", _pack_raw_entry({**good_header, "identity": {**good_identity, "rate": 16_000}}, delta_bytes)),
        ("zero_samples", _pack_raw_entry({**good_header, "samples": 0}, b"")),
        ("huge_declared_samples", _pack_raw_entry({**good_header, "samples": 10**9}, delta_bytes)),
        ("length_mismatch", _pack_raw_entry(good_header, delta_bytes[:-2])),
        ("empty_tokens", _pack_raw_entry({**good_header, "tokens": []}, delta_bytes)),
        ("bad_token_shape", _pack_raw_entry({**good_header, "tokens": [["only", 0.1]]}, delta_bytes)),
        ("nan_token", _pack_raw_entry({**good_header, "tokens": [["One", float("nan"), 0.2]]}, delta_bytes)),
        ("overflow_token_time", _pack_raw_entry({**good_header, "tokens": [["One", 10**400, 10**400]]}, delta_bytes)),
        ("reversed_token", _pack_raw_entry({**good_header, "tokens": [["One", 0.3, 0.1]]}, delta_bytes)),
        ("past_audio_token", _pack_raw_entry({**good_header, "tokens": [["One", 0.1, 999.0]]}, delta_bytes)),
        ("unordered_token_start", _pack_raw_entry({**good_header, "tokens": [["One", 0.3, 0.4], ["sentence", 0.2, 0.5]]}, delta_bytes)),
        ("unordered_token_end", _pack_raw_entry({**good_header, "tokens": [["One", 0.1, 0.5], ["sentence", 0.2, 0.4]]}, delta_bytes)),
        ("dir_entry", "dir"),
        ("dangling_symlink", "dangling"),
    ]

    _block_pool(monkeypatch)
    for name, content in bad_cases:
        film_dir = tmp_path / f"bad_{name}"
        keep = film_dir / ".cache" / "voice"
        local_dir = film_dir / words.LOCAL_CACHE
        local_dir.mkdir(parents=True, exist_ok=True)
        entry = words.local_cache_path(local_dir, text)
        if content == "dir":
            entry.mkdir()
        elif content == "dangling":
            os.symlink(local_dir / "missing-target", entry)
        else:
            assert isinstance(content, bytes)
            entry.write_bytes(content)

        for keep_flag in (False, True):
            with pytest.raises(words.VoiceError) as exc:
                words.speak(text, ws, keep, keep_speech=keep_flag)
            msg = str(exc.value)
            assert len(msg.splitlines()) == 1 and str(entry) in msg, (name, keep_flag, msg)

        with pytest.raises(words.VoiceError) as exc_ro:
            words.load_cached_speech(text, ws, keep)
        assert len(str(exc_ro.value).splitlines()) == 1 and str(entry) in str(exc_ro.value), name

        # Entry must remain untouched (never deleted or resynthesised over)
        if isinstance(content, bytes):
            assert entry.read_bytes() == content, name
        elif content == "dir":
            assert entry.is_dir(), name
        else:
            assert entry.is_symlink(), name

    # Bounded decoding limits: compressed size, decompressed size, and header size
    assert words.KEPT_MAX_COMPRESSED == 8 * 1024 * 1024
    assert words.KEPT_MAX_DECOMPRESSED == 64 * 1024 * 1024
    bounds_dir = tmp_path / "bounds"
    bounds_entry = words.local_cache_path(bounds_dir / words.LOCAL_CACHE, text)
    bounds_entry.parent.mkdir(parents=True, exist_ok=True)

    bounds_entry.write_bytes(valid_xz)
    with monkeypatch.context() as m:
        m.setattr(words, "KEPT_MAX_COMPRESSED", 32)
        with pytest.raises(words.VoiceError) as exc_c:
            words.speak(text, ws, bounds_dir / ".cache" / "voice")
        assert len(str(exc_c.value).splitlines()) == 1 and str(bounds_entry) in str(exc_c.value)

    bomb_xz = lzma.compress(b"\x00" * 8192, format=lzma.FORMAT_XZ)
    bounds_entry.write_bytes(bomb_xz)
    with monkeypatch.context() as m:
        m.setattr(words, "KEPT_MAX_DECOMPRESSED", 4096)
        with pytest.raises(words.VoiceError) as exc_d:
            words.speak(text, ws, bounds_dir / ".cache" / "voice")
        assert len(str(exc_d.value).splitlines()) == 1 and str(bounds_entry) in str(exc_d.value)

    bounds_entry.write_bytes(valid_xz)
    with monkeypatch.context() as m:
        m.setattr(words, "KEPT_MAX_HEADER", 16)
        with pytest.raises(words.VoiceError) as exc_h:
            words.speak(text, ws, bounds_dir / ".cache" / "voice")
        assert len(str(exc_h.value).splitlines()) == 1 and str(bounds_entry) in str(exc_h.value)

    # Regular file blocking the kokoro_cache/ folder itself is also refused in one line naming it
    blocked_dir = tmp_path / "blocked_folder"
    blocked_dir.mkdir()
    blocker = blocked_dir / words.LOCAL_CACHE
    blocker.write_text("not a directory")
    with pytest.raises(words.VoiceError) as exc_blk:
        words.speak(text, ws, blocked_dir / ".cache" / "voice")
    assert len(str(exc_blk.value).splitlines()) == 1 and str(blocker) in str(exc_blk.value)

    # CLI refusal through `film render` is one line naming the damaged file, exit 1, no traceback
    film = tmp_path / "cli_bad"
    shutil.copytree(FIXTURES / "hash", film)
    _stub_media(monkeypatch)
    first_s = next(ln for ln in (film / "ch1.txt").read_text().splitlines() if ln.startswith("S "))
    first_text = story.unmarked(first_s[2:].strip())
    bad_file = words.local_cache_path(film / words.LOCAL_CACHE, first_text)
    bad_file.parent.mkdir(parents=True, exist_ok=True)
    bad_file.write_bytes(b"corrupt")
    code, out, err = _run_cli(monkeypatch, ["render", str(film)], capsys)
    assert code == 1 and out == "" and "Traceback" not in err
    assert len(err.strip().splitlines()) == 1 and str(bad_file) in err
    assert bad_file.read_bytes() == b"corrupt"


def test_concurrent_keep_speech_writers_never_overwrite_and_render_from_published_entry(tmp_path, monkeypatch):
    """Concurrent `--keep-speech` writers lock per entry across check, create, and publish: the second
    writer never replaces an entry published meanwhile and renders from the entry actually on disk."""
    text = "Concurrent writers publish once and share the same kept speech."
    ws = story.split_words(text)

    # 1. Two threads race past the initial unlocked lookup; only one synthesises and both return its entry
    film_t = tmp_path / "threads"
    keep_t = film_t / ".cache" / "voice"
    local_t = film_t / words.LOCAL_CACHE
    barrier = threading.Barrier(2)
    orig_load = words._load_local_cache
    ask_calls: list[float] = []
    ask_lock = threading.Lock()

    def synced_load(*a, **k):
        res = orig_load(*a, **k)
        barrier.wait(timeout=5.0)
        return res

    def racing_ask(t: str):
        with ask_lock:
            freq = 220.0 if not ask_calls else 440.0
            ask_calls.append(freq)
        time.sleep(0.05)
        return _synthetic_ask(t, freq=freq)

    with monkeypatch.context() as m:
        m.setattr(words, "_load_local_cache", synced_load)
        m.setattr(words, "_ask", racing_ask)
        with ThreadPoolExecutor(2) as ex:
            f1 = ex.submit(words.speak, text, ws, keep_t, keep_speech=True)
            f2 = ex.submit(words.speak, text, ws, keep_t, keep_speech=True)
            r1, r2 = f1.result(), f2.result()

    assert ask_calls == [220.0]
    assert np.array_equal(r1.samples, r2.samples)
    assert r1.starts == r2.starts and r1.ends == r2.ends
    on_disk_audio, on_disk_toks = words.read_local_cache(words.local_cache_path(local_t, text), text)
    want_samples, _ = words.finish(on_disk_audio, on_disk_toks)
    assert np.array_equal(r1.samples, want_samples)

    # 2. Cross-process lock: another process holds flock, publishes a 330 Hz entry, then releases;
    #    the waiting writer must reuse that 330 Hz entry without synthesising or overwriting it
    film_p = tmp_path / "flock_reuse"
    keep_p = film_p / ".cache" / "voice"
    local_p = film_p / words.LOCAL_CACHE
    local_p.mkdir(parents=True, exist_ok=True)
    kept_p = words.local_cache_path(local_p, text)
    lock_p = kept_p.with_name(f".{kept_p.stem}.lock")
    raw_330, toks_330 = _synthetic_ask(text, freq=330.0)
    compressed_330, q_330, valid_toks_330 = words._pack_local_cache(kept_p, text, raw_330, toks_330)
    want_330, _ = words.finish(q_330, valid_toks_330)

    orig_flock = words._acquire_flock
    entered_flock = threading.Event()

    def tracked_flock(lf, cache_dir, stop=None):
        entered_flock.set()
        return orig_flock(lf, cache_dir, stop=stop)

    with monkeypatch.context() as m:
        _block_pool(m)
        m.setattr(words, "_acquire_flock", tracked_flock)
        with open(lock_p, "a+") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            result_box: list[words.Spoken] = []
            err_box: list[BaseException] = []

            def worker() -> None:
                try:
                    result_box.append(words.speak(text, ws, keep_p, keep_speech=True))
                except BaseException as e:
                    err_box.append(e)

            t = threading.Thread(target=worker)
            t.start()
            assert entered_flock.wait(timeout=5.0)
            time.sleep(0.08)
            assert t.is_alive()
            kept_p.write_bytes(compressed_330)
            fcntl.flock(holder, fcntl.LOCK_UN)
            t.join(timeout=5.0)
            assert not t.is_alive()

    assert not err_box, err_box
    assert len(result_box) == 1 and np.array_equal(result_box[0].samples, want_330)
    assert kept_p.read_bytes() == compressed_330

    # 3. Cross-process lock: if another process leaves a damaged entry before releasing flock,
    #    the waiting writer refuses it and never replaces it
    film_bad = tmp_path / "flock_bad"
    keep_bad = film_bad / ".cache" / "voice"
    local_bad = film_bad / words.LOCAL_CACHE
    local_bad.mkdir(parents=True, exist_ok=True)
    kept_bad = words.local_cache_path(local_bad, text)
    lock_bad = kept_bad.with_name(f".{kept_bad.stem}.lock")
    entered_flock.clear()

    with monkeypatch.context() as m:
        _block_pool(m)
        m.setattr(words, "_acquire_flock", tracked_flock)
        with open(lock_bad, "a+") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            bad_err: list[BaseException] = []

            def worker_bad() -> None:
                try:
                    words.speak(text, ws, keep_bad, keep_speech=True)
                except BaseException as e:
                    bad_err.append(e)

            t = threading.Thread(target=worker_bad)
            t.start()
            assert entered_flock.wait(timeout=5.0)
            time.sleep(0.08)
            assert t.is_alive()
            kept_bad.write_bytes(b"corrupt")
            fcntl.flock(holder, fcntl.LOCK_UN)
            t.join(timeout=5.0)
            assert not t.is_alive()

    assert len(bad_err) == 1 and isinstance(bad_err[0], words.VoiceError)
    assert str(kept_bad) in str(bad_err[0]) and len(str(bad_err[0]).splitlines()) == 1
    assert kept_bad.read_bytes() == b"corrupt"


def test_atomic_write_interrupted_leaves_no_partial_or_tmp_file(tmp_path, monkeypatch):
    """Interrupted atomic publish leaves no `.xz` or `.tmp` file in `kokoro_cache/` and raises one-line VoiceError."""
    film_dir = tmp_path / "atomic"
    keep = film_dir / ".cache" / "voice"
    local_dir = film_dir / words.LOCAL_CACHE
    text = "Atomic writes leave no partial files."
    ws = story.split_words(text)
    monkeypatch.setattr(words, "_ask", lambda t: _synthetic_ask(t))
    monkeypatch.setattr(words.os, "replace", lambda src, dst: (_ for _ in ()).throw(OSError(5, "I/O error")))
    with pytest.raises(words.VoiceError) as exc:
        words.speak(text, ws, keep, keep_speech=True)
    assert len(str(exc.value).splitlines()) == 1
    assert not list(local_dir.glob("*.xz")) and not list(local_dir.glob("*.tmp"))


def test_render_keep_speech_uses_16bit_and_matches_later_clean_render_byte_for_byte(tmp_path, monkeypatch, capsys):
    """`film render --keep-speech` writes `kokoro_cache/`, uses 16-bit samples on that render itself,
    and matches a clean render from `kokoro_cache/` byte-for-byte; ordinary render leaves no `kokoro_cache/`."""
    _stub_media(monkeypatch)
    monkeypatch.setattr(words, "_ask", lambda t: _synthetic_ask(t))

    plain = tmp_path / "plain"
    writer = tmp_path / "writer"
    shutil.copytree(FIXTURES / "hash", plain)
    shutil.copytree(FIXTURES / "hash", writer)

    # 1. Ordinary render: no kokoro_cache/, unquantized float32 samples
    asyncio.run(make.render(plain))
    capsys.readouterr()
    assert not (plain / words.LOCAL_CACHE).exists()
    make.inspect_film(plain)
    plain_insp = json.loads(capsys.readouterr().out)

    # 2. Render with --keep-speech: writes kokoro_cache/ and uses 16-bit samples on this render
    code, out, err = _run_cli(monkeypatch, ["render", str(writer), "--keep-speech"], capsys)
    assert code == 0 and f"film {writer / 'film.mp4'}" in out, (out, err)
    kept_files = sorted((writer / words.LOCAL_CACHE).glob("*.xz"))
    plan, chs, _ = make.from_disk(make.Folder(writer))
    unique_sents = {s.text for ch, _ in chs.values() for s in ch.sentences}
    assert len(kept_files) == len(unique_sents)
    make.inspect_film(writer)
    writer_insp = json.loads(capsys.readouterr().out)
    # Unquantized float32 render differs in sound_sha256 from 16-bit quantized kept speech
    assert plain_insp["chapters"][0]["sound_sha256"] != writer_insp["chapters"][0]["sound_sha256"]

    # 3. Clean render from text + kokoro_cache/ alone (pool unreachable!) is byte-equal to writer
    reader = tmp_path / "reader"
    shutil.copytree(FIXTURES / "hash", reader)
    shutil.copytree(writer / words.LOCAL_CACHE, reader / words.LOCAL_CACHE)
    with monkeypatch.context() as m:
        _block_pool(m)
        asyncio.run(make.render(reader))
        capsys.readouterr()
        make.inspect_film(reader)
        reader_insp = json.loads(capsys.readouterr().out)

    assert reader_insp == writer_insp
    for name in ("ch1.mp4", "film.mp4", "film.json"):
        assert (reader / name).read_bytes() == (writer / name).read_bytes(), name

    # 4. Running --keep-speech on an already-rendered folder (`plain` with warm `.cache/voice/`) reuses
    #    `.cache/voice/` raw audio (pool unreachable!), writes `kokoro_cache/`, and updates outputs to match `reader`
    with monkeypatch.context() as m:
        _block_pool(m)
        asyncio.run(make.render(plain, keep_speech=True))
        capsys.readouterr()
    assert (plain / words.LOCAL_CACHE).is_dir()
    for name in ("ch1.mp4", "film.mp4", "film.json"):
        assert (plain / name).read_bytes() == (reader / name).read_bytes(), name

    # 5. `--keep-speech` on an ElevenLabs film is refused in one line
    el = tmp_path / "el"
    shutil.copytree(FIXTURES / "hash", el)
    (el / "voice.txt").write_text("elevenlabs spuds eleven_v4 stability=0.5 similarity_boost=0.75\n")
    code, out, err = _run_cli(monkeypatch, ["render", str(el), "--keep-speech"], capsys)
    assert code == 1 and out == "" and "elevenlabs_cache/" in err and len(err.strip().splitlines()) == 1


def test_all_speaking_commands_use_kept_speech_without_synthesising(tmp_path, monkeypatch, capsys):
    """Every speaking command (`make`, `redo`, `render`, `lint`, `score`, `sheet`, `still`, `inspect`)
    reads kept speech from `kokoro_cache/` before `.cache/voice/` and before the pool."""
    _stub_media(monkeypatch)
    monkeypatch.setattr(words, "_ask", lambda t: _synthetic_ask(t))

    seed = tmp_path / "seed"
    shutil.copytree(FIXTURES / "hash", seed)
    asyncio.run(make.render(seed))
    asyncio.run(make.render(seed, keep_speech=True))
    capsys.readouterr()
    kept_src = seed / words.LOCAL_CACHE

    # 1. render, inspect, lint, score, sheet, still — all with pool completely unreachable
    work = tmp_path / "work"
    shutil.copytree(FIXTURES / "hash", work)
    shutil.copytree(kept_src, work / words.LOCAL_CACHE)
    with monkeypatch.context() as m:
        _block_pool(m)
        asyncio.run(make.render(work))
        capsys.readouterr()
        make.inspect_film(work)
        insp = json.loads(capsys.readouterr().out)
        assert len(insp["chapters"]) == 1
        lint.lint(work)
        score.card(work)
        make.sheet(work, None)
        make.still(work, 1, None, None)
        capsys.readouterr()

    # 2. make and redo — mock writers to emit the fixture's exact text; `_ask` must NEVER be called
    plan_text = (FIXTURES / "hash" / "plan.txt").read_text()
    ch1_text = (
        (FIXTURES / "hash" / "ch1.txt")
        .read_text()
        .replace("> hasher.running (50)", "> hasher.running (15+23+12=50)")
        .replace(
            "> card:dog -> table.bucket_1 @bucket",
            "> card:dog -> table.bucket_1 @bucket\n> hasher.running (26)",
        )
    )
    cast_texts = {p.stem: p.read_text() for p in (FIXTURES / "hash" / "cast").glob("*.txt")}

    def fake_plan(req, mins, src=None, log=print, on_line=None, audience=None, warn="", **k):
        return story.parse_plan(plan_text, 1), plan_text

    def fake_chapter(plan, n, log=print, on_line=None, request="", audience=None, warn="", **k):
        if on_line is not None:
            for ln in ch1_text.splitlines():
                on_line(ln)
        return story.parse_chapter(ch1_text, plan, n, on_disk=True), ch1_text

    async def fake_drawing(f, m_obj, plan, command=None):
        txt = cast_texts[m_obj.id]
        return txt, f.drawing(txt, m_obj)

    made = tmp_path / "made"
    shutil.copytree(kept_src, made / words.LOCAL_CACHE)
    with monkeypatch.context() as m:
        m.setattr(writers, "warm", lambda *a, **k: None)
        m.setattr(writers, "plan", fake_plan)
        m.setattr(writers, "chapter", fake_chapter)
        m.setattr(writers, "named_look", lambda plan, text, mins, req: (plan, text))
        m.setattr(make, "drawing", fake_drawing)
        m.setattr(words, "start", lambda: None)  # warm() launches background thread for fresh chapters
        m.setattr(words, "_ask", lambda *a, **k: pytest.fail("make/redo must read kept speech, never call _ask"))
        asyncio.run(make.make("How does a hash table handle collisions?", 1, made))
        capsys.readouterr()
        asyncio.run(make.redo(made, 1, "keep the same words"))
        capsys.readouterr()


# --- Slow test: fresh local synthesis vs kept speech (what can be promised across CPUs) ----------------

_G2P_CACHE: tuple[object, dict[str, int]] | None = None


def _g2p_and_vocab() -> tuple[object, dict[str, int]]:
    global _G2P_CACHE
    if _G2P_CACHE is None:
        from huggingface_hub import hf_hub_download
        from misaki import en, espeak

        g2p = en.G2P(trf=False, british=False, fallback=espeak.EspeakFallback(british=False), unk="")
        vocab = json.loads(
            Path(hf_hub_download(words.KOKORO_REPO, "config.json", revision=words.KOKORO_REV)).read_text()
        )["vocab"]
        _G2P_CACHE = (g2p, vocab)
    return _G2P_CACHE


def _sound_counts(text: str) -> tuple[list[tuple[str, int]], int]:
    """Per-token sound count and total predicted-duration steps for `text`, matching `Voice.__call__`."""
    g2p, vocab = _g2p_and_vocab()
    _, tokens = g2p(text)
    chars: list[tuple[str, int]] = []
    for k, t in enumerate(tokens):
        chars += [(p, k) for p in t.phonemes or ""]
        chars += [(" ", -1)] if t.whitespace else []
    while chars and chars[-1][0] == " ":
        chars.pop()
    while chars and chars[0][0] == " ":
        chars.pop(0)
    kept: list[tuple[str, int]] = []
    total_steps = 0
    rem = list(chars)
    while rem:
        cut = len(rem) if len(rem) <= 510 else max((j for j in range(1, 510) if rem[j][0] == " "), default=510)
        piece = [c for c in rem[:cut] if c[0] in vocab]
        total_steps += len(piece) + 2  # leading and trailing pad 0 in input_ids
        kept.extend(piece)
        rem = rem[cut:]
    per_token: list[tuple[str, int]] = []
    for k, t in enumerate(tokens):
        at = [j for j, (p, i) in enumerate(kept) if i == k and p not in ';:,.!?—…"()“”']
        if at:
            per_token.append((t.text, at[-1] - at[0] + 1))
    return per_token, total_steps


@pytest.mark.slow
@pytest.mark.parametrize("fixture_name", ["five-chapter", "five-chapter-screen"])
def test_fresh_synthesis_matches_kept_speech_within_rounding_bounds(fixture_name, tmp_path):
    """Speak every sentence of both fixtures with the real local voice in a scratch folder (no kept speech)
    and compare with the committed kept speech (`kokoro_cache/`):
      1. same words in the same order and count;
      2. each word's length within one step (`STEP / RATE` s) per sound in it of the kept length;
      3. whole sentence's sample count within one step (`STEP`) per sound.

    Equal total sample counts do not imply equal duration decisions or equal PCM16 samples across CPUs.
    Exact waveform equality is tested between renders using the same kept speech, not between fresh
    synthesis and kept speech."""
    src = INC_FIXTURES / fixture_name
    kept_dir = src / words.LOCAL_CACHE
    assert kept_dir.is_dir(), f"missing kept speech folder {kept_dir}"

    _, chapters, _ = make.from_disk(make.Folder(src), compile_drawings=False)
    sentences = [
        (ch_n, idx, s.text, s.words)
        for ch_n, (ch, _) in sorted(chapters.items())
        for idx, s in enumerate(ch.sentences)
    ]

    scratch_keep = tmp_path / f"{fixture_name}_scratch" / ".cache" / "voice"
    kept_keep = tmp_path / f"{fixture_name}_kept" / ".cache" / "voice"

    unique_texts = list(dict.fromkeys(text for _, _, text, _ in sentences))

    def speak_fresh(text: str) -> tuple[str, words.Spoken]:
        return text, words.speak(text, story.split_words(text), scratch_keep)

    with ThreadPoolExecutor(words.WORKERS) as ex:
        fresh_by_text = dict(ex.map(speak_fresh, unique_texts))

    step_s = words.STEP / words.RATE

    for ch_n, idx, text, ws in sentences:
        fresh_sp = fresh_by_text[text]
        where = f"{fixture_name}/ch{ch_n}/s{idx + 1} ({text!r})"
        kept_path = words.local_cache_path(kept_dir, text)
        assert kept_path.is_file(), f"{where}: missing kept speech file {kept_path}"

        kept_audio, kept_tokens = words.read_local_cache(kept_path, text)
        kept_sp = words.speak(text, ws, kept_keep, local_cache=kept_dir)
        assert len(fresh_sp.starts) == len(kept_sp.starts) == len(ws), where

        fresh_raw = words._read_voice_cache_readonly(scratch_keep / f"{words.raw_key(text)[:40]}.npz")
        assert fresh_raw is not None, f"{where}: fresh synthesis did not populate .cache/voice"
        fresh_audio, fresh_tokens = fresh_raw

        per_token, total_steps = _sound_counts(text)

        # 1. Same words in the same order and count
        fresh_words = [t[0] for t in fresh_tokens]
        kept_words = [t[0] for t in kept_tokens]
        assert fresh_words == kept_words, f"{where}: words differ: {fresh_words!r} != {kept_words!r}"
        assert len(fresh_tokens) == len(per_token), f"{where}: token count {len(fresh_tokens)} != g2p {len(per_token)}"

        # 2. Each word's length within one step (STEP / RATE s) per sound in it of the kept length
        for (ftok, fs, fe), (ktok, ks, ke), (_, n_sounds) in zip(fresh_tokens, kept_tokens, per_token):
            fresh_dur = fe - fs
            kept_dur = ke - ks
            limit = n_sounds * step_s + 1e-9
            assert abs(fresh_dur - kept_dur) <= limit, (
                f"{where}: word {ktok!r} length diff {abs(fresh_dur - kept_dur):.6f} s "
                f"> {n_sounds} * {step_s:.6f} s ({limit:.6f} s)"
            )

        # 3. Whole sentence's sample count within one step per sound
        sample_limit = total_steps * words.STEP
        assert abs(len(fresh_audio) - len(kept_audio)) <= sample_limit, (
            f"{where}: sample count diff {abs(len(fresh_audio) - len(kept_audio))} "
            f"({len(fresh_audio)} vs {len(kept_audio)}) > {total_steps} * {words.STEP} ({sample_limit})"
        )
