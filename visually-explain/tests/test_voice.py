"""ElevenLabs voice integration: --voice, voice.txt, caches, concurrency, key/TLS errors, and no-network stubs."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytest

from film import cast, folder, make, sound, story, words, writers
from film.pictures import frames, stage
from test_make import ONE_PLAN, chapter_text


def pcm_tone(seconds: float = 0.6, freq: float = 220.0) -> str:
    """Base64-encoded 16-bit signed little-endian PCM at 24 kHz with brief silence at both edges."""
    n = int(seconds * words.RATE)
    t = np.arange(n, dtype=np.float32) / words.RATE
    tone = 0.25 * np.sin(2 * np.pi * freq * t)
    lead = np.zeros(int(0.05 * words.RATE), dtype=np.float32)
    full = np.concatenate([lead, tone, lead])
    pcm = (np.clip(full, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    return base64.b64encode(pcm).decode("ascii")


def eleven_reply(text: str, *, freq: float = 220.0, align_text: str | None = None) -> dict:
    """Build a synthetic ElevenLabs /with-timestamps JSON response for `text`."""
    shown = text if align_text is None else align_text
    chars = list(shown)
    dur = max(0.4, 0.04 * len(chars))
    step = dur / max(1, len(chars))
    starts = [round(0.05 + i * step, 4) for i in range(len(chars))]
    ends = [round(0.05 + (i + 1) * step, 4) for i in range(len(chars))]
    return {
        "audio_base64": pcm_tone(dur, freq=freq),
        "alignment": {
            "characters": chars,
            "character_start_times_seconds": starts,
            "character_end_times_seconds": ends,
        },
    }


@pytest.fixture(autouse=True)
def clean_eleven_state(monkeypatch):
    """Isolate module-level voice warm state and retry delay across tests."""
    monkeypatch.setattr(words, "_VOICE_WARMED", set())
    monkeypatch.setattr(words, "_VOICE_LOCKS", {})
    monkeypatch.setattr(words, "_CACHE_LOCKS", {})
    monkeypatch.setattr(words, "ELEVEN_RETRY_409", 0.0)


def test_voice_flag_and_voice_txt_roundtrip(tmp_path):
    assert words.parse_voice(None) == words.LOCAL
    assert words.parse_voice("local") == words.LOCAL

    spuds = words.parse_voice("elevenlabs")
    assert spuds == words.parse_voice("elevenlabs:spuds")
    assert (spuds.engine, spuds.preset, spuds.voice_id, spuds.model, spuds.stability, spuds.similarity_boost, spuds.wpm) == (
        "elevenlabs", "spuds", "NOpBlnGInO9m6vDvFkFC", "eleven_v4", 0.5, 0.75, 123
    )
    jon = words.parse_voice("elevenlabs:jon")
    assert (jon.preset, jon.voice_id, jon.wpm) == ("jon", "MFZUKuGQUsGJPQjTS4wC", 144)
    mx = words.parse_voice("elevenlabs:max")
    assert (mx.preset, mx.voice_id, mx.wpm) == ("max", "Gfpl8Yo74Is0W6cPUWWT", 133)
    custom = words.parse_voice("elevenlabs:CustomId_99")
    assert (custom.preset, custom.voice_id, custom.wpm) == (None, "CustomId_99", 123)

    for v in (words.LOCAL, spuds, jon, mx, custom):
        words.write_voice(tmp_path, v)
        assert words.read_voice(tmp_path) == v
        text = (tmp_path / "voice.txt").read_text()
        assert len(text.splitlines()) == 1

    # Editable settings in voice.txt
    edited = words.parse_voice_file("elevenlabs jon eleven_v4 stability=0.4 similarity_boost=0.8\n")
    assert edited.preset == "jon" and edited.stability == 0.4 and edited.similarity_boost == 0.8

    for bad in ("bogus", "elevenlabs:", "elevenlabs:../bad", "elevenlabs:a/b"):
        with pytest.raises(words.VoiceError):
            words.parse_voice(bad)
    for bad_file in (
        "elevenlabs spuds eleven_v4 speed=1.2\n",
        "elevenlabs spuds eleven_v4 stability=1.5\n",
        "elevenlabs spuds eleven_v4 unknown=0.5\n",
        "local extra\n",
        "elevenlabs spuds\nelevenlabs jon\n",
    ):
        with pytest.raises(words.VoiceError):
            words.parse_voice_file(bad_file)


def test_eleven_cache_key_matches_spec_and_has_no_next_text_or_speed():
    v = words.parse_voice("elevenlabs")
    b0 = words.eleven_body(v, "First sentence.", None)
    assert b0 == {
        "text": "First sentence.",
        "model_id": "eleven_v4",
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
    }
    assert "previous_text" not in b0 and "next_text" not in b0 and "speed" not in b0["voice_settings"]

    b1 = words.eleven_body(v, "Second sentence.", "First sentence.")
    assert b1["previous_text"] == "First sentence." and "next_text" not in b1
    expected = hashlib.sha256(json.dumps([v.voice_id, b1], sort_keys=True).encode()).hexdigest()[:16]
    assert words.eleven_cache_key(v.voice_id, b1) == expected


def test_eleven_speak_decodes_pcm_and_alignment_and_caches_once(monkeypatch, tmp_path):
    v = words.parse_voice("elevenlabs")
    sent = "You type www.example.com and wait."
    calls = []

    def fake_post(url, key, body):
        calls.append((url, body))
        return eleven_reply(body["text"])

    monkeypatch.setattr(words, "_eleven_post", fake_post)
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")

    keep = tmp_path / ".cache" / "voice"
    ecache = tmp_path / "elevenlabs_cache"
    paid = []
    s1 = words.speak(sent, story.split_words(sent), keep, voice=v, eleven_cache=ecache, on_paid=paid.append)
    assert len(calls) == 1
    assert calls[0][0] == f"https://api.elevenlabs.io/v1/text-to-speech/{v.voice_id}/with-timestamps?output_format=pcm_24000"
    assert paid == [len(sent)]
    assert len(s1.starts) == len(s1.ends) == len(story.split_words(sent))
    assert s1.starts[0] == 0.0 and all(a <= b for a, b in zip(s1.starts, s1.ends))
    assert all(a <= b for a, b in zip(s1.starts, s1.starts[1:]))

    # Second call hits .cache/voice: 0 network calls, 0 paid
    s2 = words.speak(sent, story.split_words(sent), keep, voice=v, eleven_cache=ecache, on_paid=paid.append)
    assert len(calls) == 1 and paid == [len(sent)]
    assert np.array_equal(s1.samples, s2.samples) and s1.starts == s2.starts and s1.ends == s2.ends

    # Clearing .cache/voice still hits elevenlabs_cache: 0 network calls, 0 paid, key never needed
    for f in keep.iterdir():
        f.unlink()
    monkeypatch.setattr(words, "eleven_key", lambda: None)
    s3 = words.speak(sent, story.split_words(sent), keep, voice=v, eleven_cache=ecache, on_paid=paid.append)
    assert len(calls) == 1 and paid == [len(sent)]
    assert np.array_equal(s1.samples, s3.samples) and s1.starts == s3.starts and s1.ends == s3.ends


def test_voice_cache_tells_local_and_elevenlabs_and_presets_apart(monkeypatch, tmp_path):
    sent = "Two keys share one slot."
    ws = story.split_words(sent)
    keep = tmp_path / ".cache" / "voice"
    ecache = tmp_path / "elevenlabs_cache"

    local_audio = np.frombuffer(base64.b64decode(pcm_tone(0.5, freq=180.0)), "<i2").astype(np.float32) / 32768.0
    local_toks = [(w, 0.05 + 0.08 * i, 0.12 + 0.08 * i) for i, w in enumerate(ws)]
    monkeypatch.setattr(words, "_ask", lambda text: (local_audio.copy(), list(local_toks)))
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    monkeypatch.setattr(words, "_eleven_post", lambda url, key, body: eleven_reply(
        body["text"], freq=440.0 if "NOpBlnGInO9m6vDvFkFC" in url else 660.0))

    s_local = words.speak(sent, ws, keep)
    s_spuds = words.speak(sent, ws, keep, voice=words.parse_voice("elevenlabs:spuds"), eleven_cache=ecache)
    s_jon = words.speak(sent, ws, keep, voice=words.parse_voice("elevenlabs:jon"), eleven_cache=ecache)
    assert not np.array_equal(s_local.samples, s_spuds.samples)
    assert not np.array_equal(s_spuds.samples, s_jon.samples)
    assert not np.array_equal(s_local.samples, s_jon.samples)
    assert len(list(keep.glob("*.npz"))) == 3

    # Re-reading local never returns ElevenLabs audio and vice versa
    monkeypatch.setattr(words, "_ask", lambda text: pytest.fail("should hit local cache"))
    monkeypatch.setattr(words, "_eleven_post", lambda *a: pytest.fail("should hit elevenlabs cache"))
    assert np.array_equal(words.speak(sent, ws, keep).samples, s_local.samples)
    assert np.array_equal(words.speak(sent, ws, keep, voice=words.parse_voice("elevenlabs:spuds"), eleven_cache=ecache).samples, s_spuds.samples)


def test_mismatched_alignment_is_refused_in_one_line_and_not_cached(monkeypatch, tmp_path):
    v = words.parse_voice("elevenlabs")
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    monkeypatch.setattr(words, "_eleven_post", lambda url, key, body: eleven_reply(body["text"], align_text="completely different"))
    keep, ecache = tmp_path / ".cache" / "voice", tmp_path / "elevenlabs_cache"
    with pytest.raises(words.VoiceError) as exc:
        words.speak("Original sentence.", ("Original", "sentence"), keep, voice=v, eleven_cache=ecache)
    assert len(str(exc.value).splitlines()) == 1
    assert not ecache.exists() or not list(ecache.iterdir())
    assert not keep.exists() or not list(keep.iterdir())


def test_no_key_stops_in_one_line_and_key_never_leaks(monkeypatch, tmp_path):
    v = words.parse_voice("elevenlabs")
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setenv("PAPERSHOP_SECRETS", str(tmp_path / "missing-secrets.json"))
    with pytest.raises(words.VoiceError) as exc:
        words.speak("Hello world.", ("Hello", "world"), tmp_path / ".cache" / "voice", voice=v, eleven_cache=tmp_path / "ec")
    msg = str(exc.value)
    assert len(msg.splitlines()) == 1 and "ELEVENLABS_API_KEY" in msg and "script/secrets" in msg

    # Even when a key IS set and HTTP fails, the key value appears nowhere in the error
    secret = "SECRET-SENTINEL-DO-NOT-PRINT-999"
    monkeypatch.setenv("ELEVENLABS_API_KEY", secret)

    def boom(req, timeout=300, context=None):
        assert req.get_header("Xi-api-key") == secret
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(words.VoiceError) as exc2:
        words.speak("Hello world.", ("Hello", "world"), tmp_path / ".cache" / "voice", voice=v, eleven_cache=tmp_path / "ec")
    assert len(str(exc2.value).splitlines()) == 1 and secret not in str(exc2.value)


def test_concurrency_at_most_two_first_call_alone_and_409_retry(monkeypatch, tmp_path):
    v = words.parse_voice("elevenlabs:FreshVoice99")
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    active, peak, seen_first, lock = [0], [0], [], threading.Lock()

    def slow_post(url, key, body):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            seen_first.append(active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return eleven_reply(body["text"])

    monkeypatch.setattr(words, "_eleven_post", slow_post)
    sents = [f"Sentence number {i} here." for i in range(6)]
    errs = []
    threads = [threading.Thread(target=lambda s=s: words.speak(
        s, story.split_words(s), tmp_path / ".cache" / "voice", voice=v, eleven_cache=tmp_path / "ec")) for s in sents]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errs
    assert seen_first[0] == 1  # first request for this voice ran alone
    assert peak[0] <= 2  # at most two requests at a time

    # 409 retried once
    attempts = [0]

    def flakey_post(url, key, body):
        attempts[0] += 1
        if attempts[0] == 1:
            e = words.VoiceError("ElevenLabs refused the request (409): Multiple voice additions")
            e.code = 409
            raise e
        return eleven_reply(body["text"])

    monkeypatch.setattr(words, "_eleven_post", flakey_post)
    s = words.speak("Retry sentence.", ("Retry", "sentence"), tmp_path / ".cache" / "voice", voice=v, eleven_cache=tmp_path / "ec")
    assert attempts[0] == 2 and len(s.starts) == 2


def test_tls_error_gives_one_line_naming_ssl_cert_file(monkeypatch, tmp_path):
    v = words.parse_voice("elevenlabs")
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=300, context=None: (_ for _ in ()).throw(
                            urllib.error.URLError(ssl.SSLCertVerificationError("certificate verify failed"))))
    with pytest.raises(words.VoiceError) as exc:
        words.speak("TLS check.", ("TLS", "check"), tmp_path / ".cache" / "voice", voice=v, eleven_cache=tmp_path / "ec")
    msg = str(exc.value)
    assert len(msg.splitlines()) == 1 and "SSL_CERT_FILE" in msg


def _stub_film_pipeline(monkeypatch):
    """Stub writers, drawings, stage, frames, sound so make/render/redo run fast with real words.speak."""
    starts = []
    monkeypatch.setattr(writers, "warm", lambda *a, **k: None)
    monkeypatch.setattr(words, "start", lambda: starts.append("local"))
    monkeypatch.setattr(writers, "plan", lambda req, mins, src=None, log=print, on_line=None, audience=None, warn="": (
        story.parse_plan(ONE_PLAN, 1), ONE_PLAN))

    def fake_chapter(plan, n, log=print, on_line=None, request="", audience=None, warn="", **k):
        text = chapter_text("slot" if "note" in plan.heads[n - 1].point else "table")
        if on_line:
            for line in text.splitlines():
                on_line(line)
        return story.parse_chapter(text, plan, n), text

    monkeypatch.setattr(writers, "chapter", fake_chapter)
    monkeypatch.setattr(writers, "ask", lambda prompt, model="sonnet", on_line=None: "circle 0 0 10")
    monkeypatch.setattr(folder.Folder, "drawing", lambda self, text, m: f"drawing of {m.id}")
    monkeypatch.setattr(cast, "look", lambda plan: cast.Look({}, 3.0, 0))
    monkeypatch.setattr(stage, "stage", lambda ch, plan, drawings, spoken, look, *a: stage.Timeline(
        seconds=32.0, sentences=tuple((1.0 + 2 * k, 2.5 + 2 * k) for k in range(len(ch.sentences))),
        keys=(), look=look, tracks=()))
    monkeypatch.setattr(frames, "render", lambda tl, drawings, out: out.write_bytes(b"pic"))
    monkeypatch.setattr(frames, "encode_audio", lambda samples, out: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"".join(p.read_bytes() for p in pics)))
    monkeypatch.setattr(sound, "track", lambda tl, spoken: (
        np.zeros(frames.frame_count(tl) * 800, np.float32), np.zeros(frames.frame_count(tl) * 800, np.float32)))
    return starts


def test_make_render_redo_and_staged_remember_voice_and_render_reports_paid(monkeypatch, tmp_path, capsys):
    starts = _stub_film_pipeline(monkeypatch)
    local_calls, eleven_calls = [], []

    def fake_local(text):
        local_calls.append(text)
        ws = text.split()
        audio = np.frombuffer(base64.b64decode(pcm_tone(0.4, freq=180.0)), "<i2").astype(np.float32) / 32768.0
        return audio, [(w, 0.05 + 0.03 * i, 0.07 + 0.03 * i) for i, w in enumerate(ws)]

    def fake_post(url, key, body):
        eleven_calls.append((url, body))
        return eleven_reply(body["text"], freq=440.0 if "NOpBlnGInO9m6vDvFkFC" in url else 580.0)

    monkeypatch.setattr(words, "_ask", fake_local)
    monkeypatch.setattr(words, "_eleven_post", fake_post)
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")

    # 1. make --voice elevenlabs: writes voice.txt, never starts local pool, populates elevenlabs_cache with previous_text
    out = tmp_path / "film"
    asyncio.run(make.make("tag table", 1, out, voice="elevenlabs"))
    capsys.readouterr()
    assert starts == [] and local_calls == []
    assert (out / "voice.txt").read_text().strip() == "elevenlabs spuds eleven_v4 stability=0.5 similarity_boost=0.75"
    assert len(eleven_calls) == 15
    by_text = {b["text"]: b for _, b in eleven_calls}
    s0 = "The tag and the table rest here for sentence number 0."
    s1 = "The tag and the table rest here for sentence number 1."
    assert "previous_text" not in by_text[s0]
    assert by_text[s1]["previous_text"] == s0
    assert all("next_text" not in b for _, b in eleven_calls)

    # 2. render (no --voice) reads voice.txt and pays 0
    eleven_calls.clear()
    asyncio.run(make.render(out))
    stdout = capsys.readouterr().out.splitlines()
    assert eleven_calls == [] and local_calls == []
    assert "elevenlabs characters newly paid for: 0" in stdout

    # 3. staged() reads voice.txt and uses ElevenLabs cache without touching local
    staged = make.staged(out, voices=True)
    assert len(staged) == 1 and local_calls == [] and eleven_calls == []

    # 4. render --voice local updates voice.txt, uses local voice, makes a fresh chapter cache entry, prints no paid line
    chapters_before = set((out / ".cache" / "chapters").iterdir())
    asyncio.run(make.render(out, voice="local"))
    stdout = capsys.readouterr().out.splitlines()
    assert (out / "voice.txt").read_text().strip() == "local"
    assert len(local_calls) == 15 and not any("elevenlabs characters" in l for l in stdout)
    assert len(set((out / ".cache" / "chapters").iterdir()) - chapters_before) == 1

    # 5. render --voice elevenlabs:jon updates voice.txt, calls Jon, pays > 0 then 0 on second render
    asyncio.run(make.render(out, voice="elevenlabs:jon"))
    stdout = capsys.readouterr().out.splitlines()
    assert (out / "voice.txt").read_text().strip() == "elevenlabs jon eleven_v4 stability=0.5 similarity_boost=0.75"
    assert len(eleven_calls) == 15 and all("MFZUKuGQUsGJPQjTS4wC" in u for u, _ in eleven_calls)
    paid_line = [l for l in stdout if l.startswith("elevenlabs characters newly paid for:")][0]
    assert int(paid_line.split(": ")[1]) > 0

    eleven_calls.clear()
    asyncio.run(make.render(out))
    stdout = capsys.readouterr().out.splitlines()
    assert eleven_calls == [] and "elevenlabs characters newly paid for: 0" in stdout

    # 6. redo reads voice.txt (jon) and does not start local pool
    local_calls.clear()
    asyncio.run(make.redo(out, 1, "note"))
    capsys.readouterr()
    assert starts == [] and local_calls == [] and len(eleven_calls) == 15
    assert all("MFZUKuGQUsGJPQjTS4wC" in u for u, _ in eleven_calls)


def test_without_voice_flag_no_voice_txt_and_local_unchanged(monkeypatch, tmp_path, capsys):
    starts = _stub_film_pipeline(monkeypatch)
    monkeypatch.setattr(words, "_ask", lambda text: (
        np.frombuffer(base64.b64decode(pcm_tone(0.3)), "<i2").astype(np.float32) / 32768.0,
        [(w, 0.05 + 0.02 * i, 0.06 + 0.02 * i) for i, w in enumerate(text.split())]))
    out = tmp_path / "local_film"
    asyncio.run(make.make("tag table", 1, out))
    capsys.readouterr()
    assert not (out / "voice.txt").exists()
    assert starts == ["local"]


def test_cli_render_no_key_stops_in_one_line_without_writing_voice_txt(monkeypatch, tmp_path, capfd):
    _stub_film_pipeline(monkeypatch)
    monkeypatch.setattr(words, "_ask", lambda text: (
        np.frombuffer(base64.b64decode(pcm_tone(0.3)), "<i2").astype(np.float32) / 32768.0,
        [(w, 0.05 + 0.02 * i, 0.06 + 0.02 * i) for i, w in enumerate(text.split())]))
    out = tmp_path / "film"
    asyncio.run(make.make("tag table", 1, out))
    capfd.readouterr()

    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setenv("PAPERSHOP_SECRETS", str(tmp_path / "none.json"))
    monkeypatch.setattr(make.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)
    with pytest.raises(SystemExit) as exc:
        make.main(["render", str(out), "--voice", "elevenlabs"])
    err = capfd.readouterr().err
    assert exc.value.code == 1
    assert "Traceback" not in err and len(err.strip().splitlines()) == 1
    assert "ELEVENLABS_API_KEY" in err
    assert not (out / "voice.txt").exists()


def _sized_chapter(n_sentences: int, words_per_sentence: int = 10, beats: int = 3) -> str:
    """Build a valid chapter with `n_sentences * words_per_sentence` spoken words spread across `beats` beats."""
    used = ["> tag.rest", "> hasher.idle", "> table.empty", "> chain.single"]
    per = max(1, (n_sentences + beats - 1) // beats)
    filler = " ".join(f"w{k}" for k in range(max(0, words_per_sentence - 3)))
    lines = []
    for i in range(n_sentences):
        if i % per == 0 and i // per < beats:
            lines.append(f"B Beat {i // per + 1}.")
        lines.append(f"S Tag table {filler} s{i}.".replace("  ", " "))
        lines.append(used[i % 4])
    return "\n".join(lines) + "\n"


def test_preset_paces_and_scaled_word_limits():
    assert words.LOCAL.wpm == 162 and words.LOCAL.pace == 1.0
    assert story.word_limits(words.LOCAL.pace) == ((140, 185), (150, 165), 70)

    spuds = words.parse_voice("elevenlabs:spuds")
    mx = words.parse_voice("elevenlabs:max")
    jon = words.parse_voice("elevenlabs:jon")
    custom = words.parse_voice("elevenlabs:UnknownVoice42")
    assert (spuds.wpm, mx.wpm, jon.wpm, custom.wpm) == (123, 133, 144, 123)
    assert story.word_limits(spuds.pace) == ((106, 140), (114, 125), 53)
    assert story.word_limits(mx.pace) == ((115, 152), (123, 135), 57)
    assert story.word_limits(jon.pace) == ((124, 164), (133, 147), 62)
    assert story.word_limits(custom.pace) == story.word_limits(spuds.pace)


def test_parse_chapter_and_writer_prompt_follow_voice_pace(monkeypatch):
    plan = story.parse_plan(ONE_PLAN, 1)
    spuds = words.parse_voice("elevenlabs:spuds")
    ch_120 = _sized_chapter(12, 10, beats=3)  # 120 words, 40 per beat
    ch_150 = _sized_chapter(15, 10, beats=3)  # 150 words, 50 per beat

    # 120 words: accepted for Spuds, refused for local
    story.parse_chapter(ch_120, plan, 1, pace=spuds.pace)
    with pytest.raises(story.Refusal, match="120 spoken words; a chapter is a minute, 150 to 165 words"):
        story.parse_chapter(ch_120, plan, 1)

    # 150 words: accepted for local, refused for Spuds (strict writing limits)
    story.parse_chapter(ch_150, plan, 1)
    with pytest.raises(story.Refusal, match="150 spoken words; a chapter is a minute, 114 to 125 words"):
        story.parse_chapter(ch_150, plan, 1, pace=spuds.pace)

    # A 60-word beat is accepted for local (<=70) but refused for Spuds (<=53)
    ch_big_beat = _sized_chapter(12, 10, beats=3)
    # Put 6 sentences (60 words) in beat 1, 3 in beat 2, 3 in beat 3 -> 120 words total
    used = ["> tag.rest", "> hasher.idle", "> table.empty", "> chain.single"]
    big_beat_lines = ["B Beat one."] + [x for i in range(6) for x in (f"S Tag table a b c d e f g s{i}.", used[i % 4])]
    big_beat_lines += ["B Beat two."] + [x for i in range(3) for x in (f"S Tag table a b c d e f g t{i}.", used[i % 4])]
    big_beat_lines += ["B Beat three."] + [x for i in range(3) for x in (f"S Tag table a b c d e f g u{i}.", used[i % 4])]
    with pytest.raises(story.Refusal, match="this beat says 60 words; a beat has at most 53"):
        story.parse_chapter("\n".join(big_beat_lines) + "\n", plan, 1, pace=spuds.pace)

    # Writer prompt reflects voice pace, and local prompt keeps exact 150 to 165 / 70
    prompts = []
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: prompts.append(prompt) or (None, ""))
    writers.chapter(plan, 1)
    writers.chapter(plan, 1, pace=spuds.pace)
    assert "one minute, 150 to 165 spoken words." in prompts[0] and "at most 70 spoken words" in prompts[0] and "{" not in prompts[0]
    assert "one minute, 114 to 125 spoken words." in prompts[1] and "at most 53 spoken words" in prompts[1] and "{" not in prompts[1]


def test_from_disk_accepts_spuds_chapter_and_existing_local_chapter_switched_to_spuds(monkeypatch, tmp_path):
    monkeypatch.setattr(folder.Folder, "drawing", lambda self, text, m: f"drawing of {m.id}")
    spuds = words.parse_voice("elevenlabs:spuds")
    film = tmp_path / "film"
    (film / "cast").mkdir(parents=True)
    (film / "plan.txt").write_text(ONE_PLAN)
    for m in ("tag", "hasher", "table", "chain"):
        (film / "cast" / f"{m}.txt").write_text("circle 0 0 10\n")

    # 1. A 120-word chapter made for Spuds parses cleanly when voice.txt names Spuds, refused for local
    (film / "ch1.txt").write_text(_sized_chapter(12, 10, beats=3))
    with pytest.raises(SystemExit, match="120 spoken words"):
        make.from_disk(make.Folder(film))
    words.write_voice(film, spuds)
    plan, chapters, _ = make.from_disk(make.Folder(film))
    assert len(chapters[1][0].sentences) == 12

    # 2. An existing 168-word local chapter switched to Spuds also parses cleanly for render/lint
    (film / "ch1.txt").write_text(_sized_chapter(14, 12, beats=3))  # 168 words
    plan, chapters, _ = make.from_disk(make.Folder(film), voice=spuds)
    assert sum(len(s.words) for s in chapters[1][0].sentences) == 168

    # 3. Too short even for Spuds (90 words) is still refused
    (film / "ch1.txt").write_text(_sized_chapter(9, 10, beats=3))
    with pytest.raises(SystemExit, match="90 spoken words"):
        make.from_disk(make.Folder(film), voice=spuds)


def test_make_with_elevenlabs_passes_voice_pace_to_chapter_writer(monkeypatch, tmp_path, capsys):
    _stub_film_pipeline(monkeypatch)
    seen_paces = []
    good = writers.chapter

    def spy_chapter(plan, n, **k):
        seen_paces.append(k.get("pace", 1.0))
        return good(plan, n, **k)

    monkeypatch.setattr(writers, "chapter", spy_chapter)
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    monkeypatch.setattr(words, "_eleven_post", lambda url, key, body: eleven_reply(body["text"]))
    asyncio.run(make.make("tag table", 1, tmp_path / "f", voice="elevenlabs:max"))
    capsys.readouterr()
    assert seen_paces == [pytest.approx(133 / 162)]

