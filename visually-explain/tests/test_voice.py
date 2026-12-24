"""ElevenLabs voice integration: --voice, voice.txt, caches, locks, secrecy, drain, pace, lint/score, no-network."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
import io
import json
import math
import os
import select
import socket
import ssl
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytest

from film import cast, checked, folder, lint, make, score, sound, story, taste, words, writers
from film.pictures import frames, stage
from test_make import ONE_PLAN, TWO_PLAN, chapter_text
import test_ways


def pcm_tone(seconds: float = 0.6, freq: float = 220.0) -> str:
    """Base64-encoded 16-bit signed little-endian PCM at 24 kHz with brief silence at both edges."""
    n = int(seconds * words.RATE)
    t = np.arange(n, dtype=np.float32) / words.RATE
    tone = 0.25 * np.sin(2 * np.pi * freq * t)
    lead = np.zeros(int(0.05 * words.RATE), dtype=np.float32)
    full = np.concatenate([lead, tone, lead])
    pcm = (np.clip(full, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    return base64.b64encode(pcm).decode("ascii")


def eleven_reply(text: str, *, freq: float = 220.0, align_text: str | None = None,
                 extra_end_punct: float = 0.0) -> dict:
    """Build a synthetic ElevenLabs /with-timestamps JSON response for `text`."""
    shown = text if align_text is None else align_text
    chars = list(shown)
    dur = max(0.4, 0.04 * len(chars))
    step = dur / max(1, len(chars))
    starts = [round(0.05 + i * step, 4) for i in range(len(chars))]
    ends = [round(0.05 + (i + 1) * step, 4) for i in range(len(chars))]
    if extra_end_punct and ends:
        ends[-1] = round(dur + 0.1 + extra_end_punct, 4)
    return {
        "audio_base64": pcm_tone(dur, freq=freq),
        "alignment": {
            "characters": chars,
            "character_start_times_seconds": starts,
            "character_end_times_seconds": ends,
        },
    }


def _local_ask(text: str, freq: float = 180.0):
    ws = story.split_words(text)
    audio = np.frombuffer(base64.b64decode(pcm_tone(0.4, freq=freq)), "<i2").astype(np.float32) / 32768.0
    return audio, [(w, 0.05 + 0.03 * i, 0.07 + 0.03 * i) for i, w in enumerate(ws)]


def _sized_chapter(n_sentences: int, words_per_sentence: int = 10, beats: int = 3, *,
                   prefix: str = "s", extra_words: int = 0) -> str:
    """Build a valid chapter with `n_sentences * words_per_sentence + extra_words` spoken words."""
    used = ["> tag.rest", "> hasher.idle", "> table.empty", "> chain.single"]
    per = max(1, (n_sentences + beats - 1) // beats)
    filler = " ".join(f"w{k}" for k in range(max(0, words_per_sentence - 3)))
    lines = []
    for i in range(n_sentences):
        if i % per == 0 and i // per < beats:
            lines.append(f"B Beat {i // per + 1}.")
        tail = " ".join(f"x{k}" for k in range(extra_words)) if i == n_sentences - 1 and extra_words else ""
        sent = " ".join(p for p in ("Tag", "table", filler, f"{prefix}{i}", tail) if p) + "."
        lines.append(f"S {sent}")
        lines.append(used[i % 4])
    return "\n".join(lines) + "\n"


def _stub_film_pipeline(monkeypatch, *, chapter_fn=None, plan_text: str = ONE_PLAN, chapters_n: int = 1):
    """Stub writers, drawings, stage, frames, sound so make/render/redo run fast with real words.speak."""
    starts = []
    monkeypatch.setattr(writers, "warm", lambda *a, **k: None)
    monkeypatch.setattr(words, "start", lambda: starts.append("local"))
    monkeypatch.setattr(writers, "plan", lambda req, mins, src=None, log=print, on_line=None, audience=None, warn="": (
        story.parse_plan(plan_text, chapters_n), plan_text))

    def default_chapter(plan, n, log=print, on_line=None, request="", audience=None, warn="", pace=1.0, **k):
        text = chapter_text("slot" if "note" in plan.heads[n - 1].point else "table")
        if pace != 1.0:
            text = _sized_chapter(12, 10, beats=3, prefix=f"c{n}s")
        if on_line:
            for line in text.splitlines():
                on_line(line)
        return story.parse_chapter(text, plan, n, pace=pace), text

    monkeypatch.setattr(writers, "chapter", chapter_fn or default_chapter)
    monkeypatch.setattr(writers, "ask", lambda prompt, model="sonnet", on_line=None: "circle 0 0 10")
    monkeypatch.setattr(folder.Folder, "drawing", lambda self, text, m: f"drawing of {m.id}")
    monkeypatch.setattr(cast, "look", lambda plan: cast.Look(
        {"paper": "#f6f3ec", "ink": "#1d2433", "accent": "#e4572e", "field": "#e4572e", "accent2": "#e8e3d9", "muted": "#6e7681"},
        3.0, 0))
    monkeypatch.setattr(stage, "stage", lambda ch, plan, drawings, spoken, look, *a: stage.Timeline(
        seconds=62.0, sentences=tuple((1.0 + 3.0 * k, 3.0 + 3.0 * k) for k in range(len(ch.sentences))),
        keys=(), look=look, tracks=()))
    monkeypatch.setattr(frames, "render", lambda tl, drawings, out: out.write_bytes(b"pic"))
    monkeypatch.setattr(frames, "encode_audio", lambda samples, out: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"".join(p.read_bytes() for p in pics)))
    monkeypatch.setattr(sound, "track", lambda tl, spoken: (
        np.zeros(frames.frame_count(tl) * 800, np.float32), np.zeros(frames.frame_count(tl) * 800, np.float32)))
    return starts


def _run_cli(monkeypatch, argv, capfd):
    monkeypatch.setattr(make.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)
    with pytest.raises(SystemExit) as exc:
        make.main(list(map(str, argv)))
    io_out = capfd.readouterr()
    return exc.value.code, io_out.out, io_out.err


def _make_disk_film(root: Path, ch_texts: dict[int, str], plan_text: str = ONE_PLAN,
                    voice: words.VoiceConfig | None = None) -> Path:
    (root / "cast").mkdir(parents=True, exist_ok=True)
    (root / "plan.txt").write_text(plan_text)
    (root / "request.txt").write_text("tag table\n")
    for m in ("tag", "hasher", "table", "chain"):
        (root / "cast" / f"{m}.txt").write_text("circle 0 0 10\n")
    for n, text in ch_texts.items():
        (root / f"ch{n}.txt").write_text(text)
    if voice is not None:
        folder.put(root / "voice.txt", voice.format() + "\n")
    return root


@pytest.fixture(autouse=True)
def clean_eleven_state(monkeypatch):
    """Isolate module-level voice warm state and retry delay across tests."""
    monkeypatch.setattr(words, "_VOICE_WARMED", set())
    monkeypatch.setattr(words, "_VOICE_LOCKS", {})
    monkeypatch.setattr(words, "_CACHE_LOCKS", {})
    monkeypatch.setattr(words, "ELEVEN_RETRY_409", 0.0)


# --- Decision 8: voice flags & bad voice.txt ---------------------------------------------------------------

def test_voice_flag_and_voice_txt_roundtrip_and_bad_files(monkeypatch, tmp_path, capfd):
    assert words.parse_voice(None) == words.LOCAL
    assert words.parse_voice("local") == words.LOCAL
    assert words.read_voice(tmp_path) == words.LOCAL  # absent file means local

    spuds = words.parse_voice("elevenlabs")
    assert spuds == words.parse_voice("elevenlabs:spuds")
    assert (spuds.engine, spuds.preset, spuds.voice_id, spuds.model, spuds.stability, spuds.similarity_boost, spuds.wpm) == (
        "elevenlabs", "spuds", "NOpBlnGInO9m6vDvFkFC", "eleven_v4", 0.5, 0.75, 123
    )
    jon = words.parse_voice("elevenlabs:jon")
    mx = words.parse_voice("elevenlabs:max")
    custom = words.parse_voice("elevenlabs:CustomVoiceId1234567")
    assert (jon.preset, jon.voice_id, jon.wpm) == ("jon", "MFZUKuGQUsGJPQjTS4wC", 144)
    assert (mx.preset, mx.voice_id, mx.wpm) == ("max", "Gfpl8Yo74Is0W6cPUWWT", 133)
    assert (custom.preset, custom.voice_id, custom.wpm) == (None, "CustomVoiceId1234567", 123)

    for v in (words.LOCAL, spuds, jon, mx, custom):
        folder.put(tmp_path / "voice.txt", v.format() + "\n")
        assert words.read_voice(tmp_path) == v
        assert len((tmp_path / "voice.txt").read_text().splitlines()) == 1

    edited = words.parse_voice_file("elevenlabs jon eleven_v4 stability=0.4 similarity_boost=0.8\n")
    assert edited.preset == "jon" and edited.stability == 0.4 and edited.similarity_boost == 0.8

    for bad in ("bogus", "elevenlabs:", "elevenlabs:../bad", "elevenlabs:a/b"):
        with pytest.raises(words.VoiceError):
            words.parse_voice(bad)

    # Every kind of bad voice.txt on disk: directory, dangling link, empty, whitespace, unknown words, bad bytes
    cases = [
        ("dir", lambda d: (d / "voice.txt").mkdir()),
        ("dangling", lambda d: os.symlink(d / "no-such-target", d / "voice.txt")),
        ("empty", lambda d: (d / "voice.txt").write_text("")),
        ("blank", lambda d: (d / "voice.txt").write_text("   \n\t\n")),
        ("unknown_engine", lambda d: (d / "voice.txt").write_text("whisper spuds\n")),
        ("local_extra", lambda d: (d / "voice.txt").write_text("local extra\n")),
        ("unknown_tok", lambda d: (d / "voice.txt").write_text("elevenlabs spuds eleven_v4 bogus\n")),
        ("speed", lambda d: (d / "voice.txt").write_text("elevenlabs spuds eleven_v4 speed=1.2\n")),
        ("bad_num", lambda d: (d / "voice.txt").write_text("elevenlabs spuds eleven_v4 stability=1.5\n")),
        ("multiline", lambda d: (d / "voice.txt").write_text("elevenlabs spuds\nelevenlabs jon\n")),
        ("non_utf8", lambda d: (d / "voice.txt").write_bytes(b"\xff\xfe\x00")),
    ]
    _stub_film_pipeline(monkeypatch)
    for name, setup in cases:
        d = _make_disk_film(tmp_path / f"bad_{name}", {1: _sized_chapter(15, 10)})
        setup(d)
        with pytest.raises(words.VoiceError) as exc:
            words.read_voice(d)
        msg = str(exc.value)
        assert len(msg.splitlines()) == 1 and "voice.txt" in msg and "expected 'local' or 'elevenlabs" in msg, (name, msg)

        code, out, err = _run_cli(monkeypatch, ["render", d], capfd)
        assert code == 1 and out == "" and "Traceback" not in err and len(err.strip().splitlines()) == 1
        assert "voice.txt" in err and "expected 'local' or 'elevenlabs" in err, (name, err)
        assert f"film render {d} --voice" in err, (name, err)


def test_broken_voice_txt_refusal_names_repair_command_and_full_render_replaces_it(monkeypatch, tmp_path, capfd):
    """Fix F: broken voice.txt refusal names `film render FOLDER --voice ...`, and running it without --chapter repairs the file."""
    _stub_film_pipeline(monkeypatch)
    monkeypatch.setattr(words, "_ask", _local_ask)
    for name, setup in (
        ("empty", lambda d: (d / "voice.txt").write_text("")),
        ("bogus", lambda d: (d / "voice.txt").write_text("whisper bad\n")),
        ("dangling", lambda d: os.symlink(d / "missing-target", d / "voice.txt")),
    ):
        d = _make_disk_film(tmp_path / f"repair_{name}", {1: _sized_chapter(15, 10)})
        setup(d)
        code, out, err = _run_cli(monkeypatch, ["render", d], capfd)
        assert code == 1 and out == "" and "Traceback" not in err and len(err.strip().splitlines()) == 1
        assert f"film render {d} --voice" in err, (name, err)

        # Full render with explicit --voice (without --chapter) repairs and replaces voice.txt
        code, out, err = _run_cli(monkeypatch, ["render", d, "--voice", "local"], capfd)
        assert code == 0 and f"film {d / 'film.mp4'}" in out, (name, out, err)
        assert not (d / "voice.txt").is_symlink()
        assert (d / "voice.txt").read_text() == "local\n"
        assert words.read_voice(d) == words.LOCAL


def test_bad_elevenlabs_voice_name_refused_before_any_request(monkeypatch, tmp_path, capfd):
    """A voice neither a preset nor a 20-character alphanumeric id is refused in one line before any request."""
    _stub_film_pipeline(monkeypatch)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("must not send any request"))
    monkeypatch.setattr(words, "_eleven_post", lambda *a, **k: pytest.fail("must not send any request"))

    def assert_refusal(err: str):
        assert "Traceback" not in err and len(err.strip().splitlines()) == 1, err
        for needle in ("spuds", "jon", "max", "20"):
            assert needle in err, (needle, err)

    # 1. `elevenlabs nobody` in voice.txt with `film lint` and `film render`
    d_nobody = _make_disk_film(tmp_path / "nobody_film", {1: _sized_chapter(12, 10)})
    (d_nobody / "voice.txt").write_text("elevenlabs nobody\n")

    code, out, err = _run_cli(monkeypatch, ["lint", d_nobody], capfd)
    assert code == 2 and out == ""
    assert_refusal(err)

    code, out, err = _run_cli(monkeypatch, ["render", d_nobody], capfd)
    assert code == 1 and out == ""
    assert_refusal(err)

    # 2. `--voice elevenlabs:spud` on render (leaves existing voice.txt untouched) and make (writes no voice.txt)
    d_ok = _make_disk_film(tmp_path / "spud_render", {1: _sized_chapter(15, 10)}, voice=words.LOCAL)
    code, out, err = _run_cli(monkeypatch, ["render", d_ok, "--voice", "elevenlabs:spud"], capfd)
    assert code == 1 and out == ""
    assert_refusal(err)
    assert (d_ok / "voice.txt").read_text() == "local\n"

    d_make = tmp_path / "spud_make"
    code, out, err = _run_cli(monkeypatch, ["make", "--request", "tag table", "--minutes", "1", "--out", d_make, "--voice", "elevenlabs:spud"], capfd)
    assert code == 1 and out == ""
    assert_refusal(err)
    assert not (d_make / "voice.txt").exists()

    # 3. Shape boundaries: 19 chars, 21 chars, and 20 chars with non-alnum are refused; 20 alnum accepted
    for bad in ("nobody", "spud", "a" * 19, "a" * 21, "a" * 19 + "_", "a" * 19 + "-"):
        with pytest.raises(words.VoiceError) as exc:
            words.parse_voice(f"elevenlabs:{bad}")
        assert_refusal(str(exc.value))
    ok = words.parse_voice("elevenlabs:AbCdEfGhIj0123456789")
    assert ok.voice_id == "AbCdEfGhIj0123456789" and ok.preset is None


# --- Cache keys & separation -------------------------------------------------------------------------------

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


def test_eleven_speak_caches_once_and_reuses_raw_cache_without_key(monkeypatch, tmp_path):
    v = words.parse_voice("elevenlabs")
    sent = "You type www.example.com and wait."
    calls, paid = [], []
    monkeypatch.setattr(words, "_eleven_post", lambda url, key, body: (calls.append((url, body)), eleven_reply(body["text"]))[1])
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")

    keep, ecache = tmp_path / ".cache" / "voice", tmp_path / "elevenlabs_cache"
    s1 = words.speak(sent, story.split_words(sent), keep, voice=v, eleven_cache=ecache, on_paid=paid.append)
    assert len(calls) == 1 and paid == [len(sent)]
    assert calls[0][0] == f"https://api.elevenlabs.io/v1/text-to-speech/{v.voice_id}/with-timestamps?output_format=pcm_24000"

    s2 = words.speak(sent, story.split_words(sent), keep, voice=v, eleven_cache=ecache, on_paid=paid.append)
    assert len(calls) == 1 and paid == [len(sent)]
    assert np.array_equal(s1.samples, s2.samples) and s1.starts == s2.starts and s1.ends == s2.ends

    for p in keep.iterdir():
        p.unlink()
    monkeypatch.setattr(words, "eleven_key", lambda: None)
    s3 = words.speak(sent, story.split_words(sent), keep, voice=v, eleven_cache=ecache, on_paid=paid.append)
    assert len(calls) == 1 and paid == [len(sent)]
    assert np.array_equal(s1.samples, s3.samples) and s1.starts == s3.starts and s1.ends == s3.ends


def test_voice_cache_tells_local_and_elevenlabs_and_presets_apart(monkeypatch, tmp_path):
    sent, ws = "Two keys share one slot.", story.split_words("Two keys share one slot.")
    keep, ecache = tmp_path / ".cache" / "voice", tmp_path / "elevenlabs_cache"
    monkeypatch.setattr(words, "_ask", lambda text: _local_ask(text, 180.0))
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    monkeypatch.setattr(words, "_eleven_post", lambda url, key, body: eleven_reply(
        body["text"], freq=440.0 if "NOpBlnGInO9m6vDvFkFC" in url else 660.0))

    s_local = words.speak(sent, ws, keep)
    s_spuds = words.speak(sent, ws, keep, voice=words.parse_voice("elevenlabs:spuds"), eleven_cache=ecache)
    s_jon = words.speak(sent, ws, keep, voice=words.parse_voice("elevenlabs:jon"), eleven_cache=ecache)
    assert not np.array_equal(s_local.samples, s_spuds.samples)
    assert not np.array_equal(s_spuds.samples, s_jon.samples)
    assert len(list(keep.glob("*.npz"))) == 3

    monkeypatch.setattr(words, "_ask", lambda text: pytest.fail("should hit local cache"))
    monkeypatch.setattr(words, "_eleven_post", lambda *a: pytest.fail("should hit elevenlabs cache"))
    assert np.array_equal(words.speak(sent, ws, keep).samples, s_local.samples)
    assert np.array_equal(words.speak(sent, ws, keep, voice=words.parse_voice("elevenlabs:spuds"), eleven_cache=ecache).samples, s_spuds.samples)


# --- Alignment edge cases & validation (Decisions 2 & 5) ---------------------------------------------------

@pytest.mark.parametrize("sent", [
    "Visit 192.0.2.7 and 3.14 on www.example.com.",
    "It doesn't stop and we’re fine.",
    "A three-way SYN-ACK handshake.",
    'She said "hello," then “bye.”',
    "One key—two slots—one chain.",
    "Привет мир and café naïve 東京.",
    "Status ok 🚀 done.",
])
def test_alignment_handles_punctuation_digits_contractions_dashes_unicode_and_emoji(monkeypatch, tmp_path, sent):
    v = words.parse_voice("elevenlabs")
    ws = story.split_words(sent)
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    monkeypatch.setattr(words, "_eleven_post", lambda url, key, body: eleven_reply(body["text"], extra_end_punct=0.08))
    sp = words.speak(sent, ws, tmp_path / ".cache" / "voice", voice=v, eleven_cache=tmp_path / "ec")
    assert len(sp.starts) == len(sp.ends) == len(ws)
    assert all(math.isfinite(a) and math.isfinite(b) and 0.0 <= a <= b <= sp.seconds + 1e-6 for a, b in zip(sp.starts, sp.ends))
    assert all(a <= b for a, b in zip(sp.starts, sp.starts[1:]))


def test_invalid_audio_and_alignment_refused_in_one_line_and_never_cached(monkeypatch, tmp_path):
    v = words.parse_voice("elevenlabs")
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    sent = "Hello world."

    def mutated(fn):
        r = eleven_reply(sent)
        fn(r)
        return r

    bad_replies = [
        ("mismatched_with_conflicting_normalized", mutated(lambda r: (
            r["alignment"].__setitem__("characters", list("Other words.")),
            r.__setitem__("normalized_alignment", eleven_reply(sent)["alignment"]),
        ))),
        ("empty_audio", mutated(lambda r: r.__setitem__("audio_base64", ""))),
        ("odd_pcm", mutated(lambda r: r.__setitem__("audio_base64", base64.b64encode(b"\x01\x02\x03").decode()))),
        ("nan_time", mutated(lambda r: r["alignment"]["character_start_times_seconds"].__setitem__(0, float("nan")))),
        ("inf_time", mutated(lambda r: r["alignment"]["character_end_times_seconds"].__setitem__(0, float("inf")))),
        ("neg_inf_time", mutated(lambda r: r["alignment"]["character_start_times_seconds"].__setitem__(0, float("-inf")))),
        ("none_time", mutated(lambda r: r["alignment"]["character_start_times_seconds"].__setitem__(0, None))),
        ("str_time", mutated(lambda r: r["alignment"]["character_start_times_seconds"].__setitem__(0, "0.1"))),
        ("bool_time", mutated(lambda r: r["alignment"]["character_start_times_seconds"].__setitem__(0, True))),
        ("reversed_char", mutated(lambda r: (
            r["alignment"]["character_start_times_seconds"].__setitem__(1, 0.2),
            r["alignment"]["character_end_times_seconds"].__setitem__(1, 0.1),
        ))),
        ("out_of_order", mutated(lambda r: r["alignment"]["character_start_times_seconds"].__setitem__(2, 0.01))),
        ("negative_start", mutated(lambda r: r["alignment"]["character_start_times_seconds"].__setitem__(0, -0.05))),
        ("past_audio_end", mutated(lambda r: r["alignment"]["character_end_times_seconds"].__setitem__(-1, 99.0))),
        ("word_past_audio", mutated(lambda r: r["alignment"]["character_end_times_seconds"].__setitem__(10, 5.0))),
        ("alignment_list", {"audio_base64": pcm_tone(0.4), "alignment": []}),
        ("alignment_none", {"audio_base64": pcm_tone(0.4), "alignment": None}),
        ("chars_non_str", mutated(lambda r: r["alignment"].__setitem__("characters", [1] * len(sent)))),
        ("chars_whole_sentence", {
            "audio_base64": pcm_tone(0.5),
            "alignment": {
                "characters": [sent],
                "character_start_times_seconds": [0.05],
                "character_end_times_seconds": [0.45],
            },
        }),
        ("end_0_2s_past_audio", eleven_reply(sent, extra_end_punct=0.2)),
        ("len_mismatch", mutated(lambda r: r["alignment"]["character_end_times_seconds"].pop())),
        ("not_dict", ["oops"]),
    ]
    for name, reply in bad_replies:
        sub = tmp_path / name
        keep, ecache = sub / ".cache" / "voice", sub / "elevenlabs_cache"
        monkeypatch.setattr(words, "_eleven_post", lambda url, key, body, rep=reply: rep)
        with pytest.raises(words.VoiceError) as exc:
            words.speak(sent, story.split_words(sent), keep, voice=v, eleven_cache=ecache)
        assert len(str(exc.value).splitlines()) == 1, name
        assert not list(ecache.glob("*.json")) if ecache.exists() else True, name
        assert not list(keep.glob("*.npz")) if keep.exists() else True, name

    # Fix D: an end 0.08 s past the audio is accepted and clamped to the audio length
    sent_no_punct = "Hello world"
    rep_008 = eleven_reply(sent_no_punct, extra_end_punct=0.08)
    audio, toks = words._decode_eleven(sent_no_punct, rep_008)
    dur = len(audio) / words.RATE
    assert rep_008["alignment"]["character_end_times_seconds"][-1] > dur + 0.07
    assert toks[-1][2] - words.LAG == pytest.approx(dur)
    sub_ok = tmp_path / "clamp_008"
    monkeypatch.setattr(words, "_eleven_post", lambda url, key, body: rep_008)
    sp_ok = words.speak(sent_no_punct, story.split_words(sent_no_punct), sub_ok / ".cache" / "voice",
                        voice=v, eleven_cache=sub_ok / "ec")
    assert sp_ok.ends[-1] <= sp_ok.seconds + 1e-9


# --- Decision 2: every failure ends in one plain line, never a traceback ----------------------------------

def test_decision2_failures_all_end_in_one_line_through_cli(monkeypatch, tmp_path, capfd):
    _stub_film_pipeline(monkeypatch)
    spuds = words.parse_voice("elevenlabs")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key-valid")

    class FakeResp:
        def __init__(self, data=b"", err=None):
            self._data, self._err = data, err
        def read(self):
            if self._err: raise self._err
            return self._data
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def check_cli(name, setup):
        d = _make_disk_film(tmp_path / f"d2_{name}", {1: _sized_chapter(12, 10)}, voice=spuds)
        setup(d)
        code, out, err = _run_cli(monkeypatch, ["render", d], capfd)
        assert code == 1 and out == "" and "Traceback" not in err and len(err.strip().splitlines()) == 1, (name, err)

    check_cli("read_timeout", lambda d: monkeypatch.setattr(
        urllib.request, "urlopen", lambda *a, **k: FakeResp(err=TimeoutError("timed out"))))
    check_cli("socket_timeout", lambda d: monkeypatch.setattr(
        urllib.request, "urlopen", lambda *a, **k: FakeResp(err=socket.timeout("timed out"))))
    check_cli("not_json", lambda d: monkeypatch.setattr(
        urllib.request, "urlopen", lambda *a, **k: FakeResp(b"<html>502 Bad Gateway</html>")))
    check_cli("bad_alignment_shape", lambda d: monkeypatch.setattr(
        urllib.request, "urlopen", lambda *a, **k: FakeResp(json.dumps({"audio_base64": pcm_tone(0.4), "alignment": "bad"}).encode())))
    check_cli("null_time", lambda d: monkeypatch.setattr(
        urllib.request, "urlopen", lambda *a, **k: FakeResp(json.dumps({
            "audio_base64": pcm_tone(0.4),
            "alignment": {"characters": list("Tag table w0 w1 w2 w3 w4 w5 w6 s0."),
                          "character_start_times_seconds": [None] + [0.05] * 33,
                          "character_end_times_seconds": [0.1] * 34},
        }).encode())))
    # Fix C: 401-digit integer timestamp -> one-line VoiceError naming OverflowError, nothing from exception text
    d_big = _make_disk_film(tmp_path / "d2_huge_int_401", {1: _sized_chapter(12, 10)}, voice=spuds)
    def huge_int_reply(req, *a, **k):
        rep = eleven_reply(json.loads(req.data)["text"])
        rep["alignment"]["character_end_times_seconds"][0] = 10**400  # 401 digits
        return FakeResp(json.dumps(rep).encode())
    monkeypatch.setattr(urllib.request, "urlopen", huge_int_reply)
    code, out, err = _run_cli(monkeypatch, ["render", d_big], capfd)
    assert code == 1 and out == "" and "Traceback" not in err and len(err.strip().splitlines()) == 1
    assert "OverflowError" in err and "too large" not in err
    assert not list((d_big / "elevenlabs_cache").glob("*.json")) if (d_big / "elevenlabs_cache").exists() else True
    assert not list((d_big / ".cache" / "voice").glob("*.npz")) if (d_big / ".cache" / "voice").exists() else True

    # Fix C: processed .npz with a NaN end beside a good raw answer is thrown away and rebuilt, nothing paid
    d_nan = _make_disk_film(tmp_path / "d2_nan_npz_rebuild", {1: _sized_chapter(12, 10)}, voice=spuds)
    sent0 = "Tag table w0 w1 w2 w3 w4 w5 w6 s0."
    keep_nan, ec_nan = d_nan / ".cache" / "voice", d_nan / "elevenlabs_cache"
    good_raw = eleven_reply(sent0)
    ec_nan.mkdir(parents=True, exist_ok=True)
    body0 = words.eleven_body(spuds, sent0, None)
    (ec_nan / f"{words.eleven_cache_key(spuds.voice_id, body0)}.json").write_text(json.dumps(good_raw))
    npz_key = hashlib.sha256(json.dumps([
        "elevenlabs", spuds.voice_id, spuds.model, spuds.stability, spuds.similarity_boost, sent0, None,
    ]).encode()).hexdigest()[:40]
    keep_nan.mkdir(parents=True, exist_ok=True)
    good_audio = np.frombuffer(base64.b64decode(good_raw["audio_base64"]), "<i2").astype(np.float32) / 32768.0
    np.savez(keep_nan / f"{npz_key}.npz", audio=good_audio, tokens=json.dumps([["Tag", 0.05, float("nan")]]))
    paid_nan = []
    monkeypatch.setattr(words, "_eleven_post", lambda *a, **k: pytest.fail("must rebuild from raw cache without paying"))
    monkeypatch.setattr(words, "eleven_key", lambda: None)
    rebuilt = words.speak(sent0, story.split_words(sent0), keep_nan, voice=spuds, eleven_cache=ec_nan, on_paid=paid_nan.append)
    assert paid_nan == [] and all(math.isfinite(e) for e in rebuilt.ends) and len(rebuilt.starts) == len(story.split_words(sent0))
    # Rebuilt .npz is valid on disk and reused without touching raw cache again
    for p in ec_nan.glob("*.json"):
        p.unlink()
    rebuilt2 = words.speak(sent0, story.split_words(sent0), keep_nan, voice=spuds, eleven_cache=ec_nan, on_paid=paid_nan.append)
    assert paid_nan == [] and np.array_equal(rebuilt.samples, rebuilt2.samples)

    # Fix C: any other unexpected exception during ElevenLabs processing becomes one-line VoiceError with class name only
    (ec_nan / f"{words.eleven_cache_key(spuds.voice_id, body0)}.json").write_text(json.dumps(good_raw))
    with monkeypatch.context() as mp:
        mp.setattr(words, "finish", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("SECRET_INTERNAL_DETAIL")))
        with pytest.raises(words.VoiceError) as exc:
            words.speak(sent0, story.split_words(sent0), keep_nan, voice=spuds, eleven_cache=ec_nan)
        assert "RuntimeError" in str(exc.value) and "SECRET_INTERNAL_DETAIL" not in str(exc.value)
        assert len(str(exc.value).splitlines()) == 1
    check_cli("unwritable_eleven_cache", lambda d: (
        (d / "elevenlabs_cache").write_text("file blocking dir"),
        monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: FakeResp(json.dumps(eleven_reply(
            json.loads(a[0].data)["text"])).encode())),
    ))
    check_cli("unwritable_voice_cache", lambda d: (
        (d / ".cache").mkdir(parents=True, exist_ok=True),
        (d / ".cache" / "voice").write_text("file blocking dir"),
        monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: FakeResp(json.dumps(eleven_reply(
            json.loads(a[0].data)["text"])).encode())),
    ))
    check_cli("tls_error", lambda d: monkeypatch.setattr(
        urllib.request, "urlopen",
        lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError(ssl.SSLCertVerificationError("bad cert")))))
    # Interrupted write during atomic cache publish leaves no .tmp or target file and ends in one line
    d_iw = _make_disk_film(tmp_path / "d2_interrupted_write", {1: _sized_chapter(12, 10)}, voice=spuds)
    with monkeypatch.context() as mp:
        mp.setattr(urllib.request, "urlopen", lambda *a, **k: FakeResp(json.dumps(eleven_reply(
            json.loads(a[0].data)["text"])).encode()))
        mp.setattr(words.os, "replace", lambda src, dst: (_ for _ in ()).throw(OSError(5, "I/O error")))
        code, out, err = _run_cli(mp, ["render", d_iw], capfd)
    assert code == 1 and out == "" and "Traceback" not in err and len(err.strip().splitlines()) == 1
    assert not list((d_iw / "elevenlabs_cache").glob("*.json")) and not list((d_iw / "elevenlabs_cache").glob("*.tmp"))


# --- Decision 1: secrecy with sentinel, echoed server error, bad key, failing sops ------------------------

def _assert_sentinel_absent(sentinel: str, out: str, err: str, film_dir: Path):
    assert sentinel not in out and sentinel not in err
    for sub in (film_dir / ".cache" / "voice", film_dir / "elevenlabs_cache"):
        if sub.is_dir():
            for p in sub.rglob("*"):
                if p.is_file():
                    assert sentinel.encode() not in p.read_bytes(), p
    times = film_dir / "times.jsonl"
    if times.is_file():
        assert sentinel not in times.read_text()


def test_secrecy_sentinel_echoed_error_unusable_key_and_failing_sops(monkeypatch, tmp_path, capfd):
    _stub_film_pipeline(monkeypatch)
    spuds = words.parse_voice("elevenlabs")
    sentinel = "sk_SENTINEL_NEVER_LEAK_778899"

    # 1. Missing key on empty cache stops in one line naming the fix
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setenv("PAPERSHOP_SECRETS", str(tmp_path / "missing.json"))
    d0 = _make_disk_film(tmp_path / "nokey", {1: _sized_chapter(12, 10)}, voice=spuds)
    code, out, err = _run_cli(monkeypatch, ["render", d0], capfd)
    assert code == 1 and "Traceback" not in err and len(err.strip().splitlines()) == 1
    assert "ELEVENLABS_API_KEY" in err and "script/secrets" in err

    # 2. Fake server echoes sentinel and body text inside detail.message and HTTP reason: zero server text appears anywhere
    d1 = _make_disk_film(tmp_path / "echo", {1: _sized_chapter(12, 10)}, voice=spuds)
    monkeypatch.setenv("ELEVENLABS_API_KEY", sentinel)
    body_marker = "SERVER_BODY_NEVER_PRINT"
    reason_marker = "SERVER_REASON_NEVER_PRINT"
    frag_a, frag_b = sentinel[:10], sentinel[10:]
    long_msg = f"{body_marker} {frag_a} split {frag_b}\nrejected with {sentinel} " + ("x" * 300)
    payload = json.dumps({"detail": {"message": long_msg}}).encode()

    def echo_boom(req, timeout=300, context=None):
        assert req.get_header("Xi-api-key") == sentinel
        raise urllib.error.HTTPError(req.full_url, 401, f"Unauthorized {reason_marker} {sentinel}", {}, io.BytesIO(payload))

    monkeypatch.setattr(urllib.request, "urlopen", echo_boom)
    code, out, err = _run_cli(monkeypatch, ["render", d1], capfd)
    assert code == 1 and out == "" and "Traceback" not in err and len(err.strip().splitlines()) == 1
    assert err.strip() == "film: ElevenLabs refused the request (401): the key was refused"
    assert "[redacted]" not in err
    for forbidden in (sentinel, frag_a, frag_b, body_marker, reason_marker):
        _assert_sentinel_absent(forbidden, out, err, d1)

    # Every status in the HTTP error table uses only the tool's own message and never any server body text
    for status, want in (
        (401, "ElevenLabs refused the request (401): the key was refused"),
        (402, "ElevenLabs refused the request (402): the account has no characters left"),
        (404, "ElevenLabs refused the request (404): no such voice (check voice.txt)"),
        (409, "ElevenLabs refused the request (409): the voice is being added to the account, try again"),
        (422, "ElevenLabs refused the request (422): the request was refused as invalid"),
        (429, "ElevenLabs refused the request (429): too many requests, try again in a minute"),
        (500, "ElevenLabs refused the request (500): ElevenLabs is failing, try again"),
        (503, "ElevenLabs refused the request (503): ElevenLabs is failing, try again"),
        (418, "ElevenLabs refused the request (418)"),
    ):
        monkeypatch.setattr(
            urllib.request,
            "urlopen",
            lambda req, timeout=60, context=None, _s=status: (_ for _ in ()).throw(
                urllib.error.HTTPError(req.full_url, _s, f"Reason {reason_marker}", {}, io.BytesIO(payload))
            ),
        )
        with pytest.raises(words.VoiceError) as exc:
            words._eleven_post("https://api.elevenlabs.io/v1/text-to-speech/x", sentinel, {"text": "hi"})
        assert str(exc.value) == want
        assert body_marker not in str(exc.value) and reason_marker not in str(exc.value) and sentinel not in str(exc.value)

    # 3. Unusable keys (line breaks, NUL, space, non-ASCII) refused BEFORE any HTTP request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("must not send request with bad key"))
    for idx, bad_key in enumerate((f"{sentinel}\nX-Evil: 1", f"{sentinel}\r\n", f"{sentinel} extra", f"{sentinel}\u00e9")):
        monkeypatch.setenv("ELEVENLABS_API_KEY", bad_key)
        db = _make_disk_film(tmp_path / f"badkey_{idx}", {1: _sized_chapter(12, 10)}, voice=spuds)
        code, out, err = _run_cli(monkeypatch, ["render", db], capfd)
        assert code == 1 and "Traceback" not in err and len(err.strip().splitlines()) == 1
        _assert_sentinel_absent(sentinel, out, err, db)
    # Key with embedded NUL byte (cannot live in os.environ, e.g. from sops/key_fn) also refused before request
    with monkeypatch.context() as mp:
        mp.setattr(words, "eleven_key", lambda: f"{sentinel}\x00x")
        db_nul = _make_disk_film(tmp_path / "badkey_nul", {1: _sized_chapter(12, 10)}, voice=spuds)
        code, out, err = _run_cli(mp, ["render", db_nul], capfd)
        assert code == 1 and "Traceback" not in err and len(err.strip().splitlines()) == 1
        _assert_sentinel_absent(sentinel, out, err, db_nul)

    # 4. Failing sops reported by exit status only, NEVER its stdout/stderr
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_sops = fake_bin / "sops"
    fake_sops.write_text(f"#!/bin/sh\necho 'STDOUT {sentinel}'\necho 'STDERR {sentinel}' >&2\nexit 42\n")
    fake_sops.chmod(fake_sops.stat().st_mode | stat.S_IXUSR)
    fake_sec = tmp_path / "secrets.json"
    fake_sec.write_text("{}")
    monkeypatch.setenv("PAPERSHOP_SECRETS", str(fake_sec))
    monkeypatch.setattr(words.shutil, "which", lambda name: str(fake_sops) if name == "sops" else None)
    ds = _make_disk_film(tmp_path / "sops_fail", {1: _sized_chapter(12, 10)}, voice=spuds)
    code, out, err = _run_cli(monkeypatch, ["render", ds], capfd)
    assert code == 1 and "Traceback" not in err and len(err.strip().splitlines()) == 1
    assert "42" in err and "STDOUT" not in err and "STDERR" not in err
    _assert_sentinel_absent(sentinel, out, err, ds)

    # 5. HTTP 200 whose alignment.characters are the sentinel key leaks sentinel nowhere (Fix B)
    monkeypatch.setenv("ELEVENLABS_API_KEY", sentinel)
    class OkResp:
        def __init__(self, payload_bytes): self._b = payload_bytes
        def read(self): return self._b
        def __enter__(self): return self
        def __exit__(self, *a): return False

    d_align_leak = _make_disk_film(tmp_path / "echo_align_200", {1: _sized_chapter(12, 10)}, voice=spuds)
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout=60, context=None: OkResp(json.dumps(eleven_reply(
            json.loads(req.data)["text"], align_text=sentinel
        )).encode()),
    )
    code, out, err = _run_cli(monkeypatch, ["render", d_align_leak], capfd)
    assert code == 1 and out == "" and "Traceback" not in err and len(err.strip().splitlines()) == 1
    assert str(len(sentinel)) in err and "does not match" in err
    _assert_sentinel_absent(sentinel, out, err, d_align_leak)

    # 6. Successful render with sentinel key leaves sentinel absent from stdout, stderr, both caches, and times.jsonl
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout=60, context=None: OkResp(json.dumps(eleven_reply(json.loads(req.data)["text"])).encode()),
    )
    d_ok = _make_disk_film(tmp_path / "ok_secret", {1: _sized_chapter(12, 10)}, voice=spuds)
    code, out, err = _run_cli(monkeypatch, ["render", d_ok], capfd)
    assert code == 0 and (d_ok / "times.jsonl").is_file() and list((d_ok / "elevenlabs_cache").glob("*.json"))
    _assert_sentinel_absent(sentinel, out, err, d_ok)


# --- Concurrency, barriers, 409 retry & refusal, recovery, multiprocess lock (Decision 5) -----------------

def test_first_request_alone_with_barriers_concurrency_409_and_recovery(monkeypatch, tmp_path):
    v = words.parse_voice("elevenlabs:FreshVoiceBarrier001")
    start_barrier = threading.Barrier(5)
    pair_enter = threading.Barrier(2)
    pair_exit = threading.Barrier(2)
    all_contending = threading.Event()
    contended_tids = set()
    lock = threading.Lock()
    state = {
        "active": 0, "peak": 0, "calls": 0,
        "first_done": False, "first_was_alone": False, "saw_concurrent": False,
        "first_waited_ok": False,
    }
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")

    orig_lock_for = words._lock_for

    class ObservedVoiceLock:
        def __init__(self, real_lock):
            self._real = real_lock

        def acquire(self, *args, **kwargs):
            if self._real.acquire(blocking=False):
                return True
            with lock:
                contended_tids.add(threading.get_ident())
                if len(contended_tids) == 4:
                    all_contending.set()
            return self._real.acquire(*args, **kwargs)

        def release(self):
            return self._real.release()

        def __enter__(self):
            self.acquire()
            return self

        def __exit__(self, *exc):
            self.release()
            return False

    def traced_lock_for(table, key):
        lk = orig_lock_for(table, key)
        if table is words._VOICE_LOCKS and key == v.voice_id:
            return ObservedVoiceLock(lk)
        return lk

    def post(url, key, body):
        with lock:
            state["calls"] += 1
            cid = state["calls"]
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            if cid > 1:
                if not state["first_done"]:
                    all_contending.set()
                assert state["first_done"], "second request started before first completed"
        if cid == 1:
            # Wait until all 4 sibling threads have attempted and failed to acquire the real _VOICE_LOCKS lock.
            state["first_waited_ok"] = all_contending.wait(timeout=30.0)
            with lock:
                state["first_was_alone"] = (state["active"] == 1)
                state["active"] -= 1
                state["first_done"] = True
            return eleven_reply(body["text"])
        if cid in (2, 3):
            pair_enter.wait(timeout=30.0)
            try:
                with lock:
                    if state["active"] == 2:
                        state["saw_concurrent"] = True
                free = words._ELEVEN_GATE.acquire(blocking=False)
                if free:
                    words._ELEVEN_GATE.release()
                assert not free, "two active requests must exhaust the ElevenLabs gate"
            except BaseException:
                pair_exit.abort()
                raise
            pair_exit.wait(timeout=30.0)
        with lock:
            state["active"] -= 1
        return eleven_reply(body["text"])

    monkeypatch.setattr(words, "_eleven_post", post)
    errs = []

    def worker(i):
        try:
            s = f"Barrier sentence number {i}."
            start_barrier.wait(timeout=30.0)
            words.speak(s, story.split_words(s), tmp_path / ".cache" / "voice", voice=v, eleven_cache=tmp_path / "ec")
        except BaseException as e:
            errs.append(e)

    with monkeypatch.context() as mp:
        mp.setattr(words, "_lock_for", traced_lock_for)
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(5)]
        [t.start() for t in threads]
        [t.join(timeout=30.0) for t in threads]
    assert all(not t.is_alive() for t in threads)
    assert not errs
    assert len(contended_tids) == 4
    assert state["first_waited_ok"] and state["first_was_alone"] and state["first_done"]
    assert state["saw_concurrent"] and state["peak"] == 2

    # First-request failure releases lock and does NOT mark voice warmed; next succeeds and warms it
    v2 = words.parse_voice("elevenlabs:RecoverVoiceId000001")
    n_try = [0]

    def fail_then_ok(url, key, body):
        n_try[0] += 1
        if n_try[0] == 1:
            raise words.VoiceError("ElevenLabs refused the request (503)")
        return eleven_reply(body["text"])

    monkeypatch.setattr(words, "_eleven_post", fail_then_ok)
    with pytest.raises(words.VoiceError):
        words.speak("Recover one.", ("Recover", "one"), tmp_path / ".cache" / "voice", voice=v2, eleven_cache=tmp_path / "ec")
    assert v2.voice_id not in words._VOICE_WARMED
    words.speak("Recover one.", ("Recover", "one"), tmp_path / ".cache" / "voice", voice=v2, eleven_cache=tmp_path / "ec")
    assert v2.voice_id in words._VOICE_WARMED

    # 409 retried once -> succeeds; a SECOND 409 is refused in one line and not cached
    attempts = [0]

    def one_409(url, key, body):
        attempts[0] += 1
        if attempts[0] == 1:
            e = words.VoiceError("ElevenLabs refused the request (409): busy")
            e.code = 409
            raise e
        return eleven_reply(body["text"])

    monkeypatch.setattr(words, "_eleven_post", one_409)
    s = words.speak("Retry once.", ("Retry", "once"), tmp_path / ".cache" / "voice", voice=v2, eleven_cache=tmp_path / "ec")
    assert attempts[0] == 2 and len(s.starts) == 2

    attempts2 = [0]

    def always_409(url, key, body):
        attempts2[0] += 1
        e = words.VoiceError("ElevenLabs refused the request (409): still busy")
        e.code = 409
        raise e

    monkeypatch.setattr(words, "_eleven_post", always_409)
    ec2, keep2 = tmp_path / "ec409", tmp_path / "keep409"
    with pytest.raises(words.VoiceError) as exc:
        words.speak("Double 409.", ("Double", "409"), keep2, voice=v2, eleven_cache=ec2)
    assert attempts2[0] == 2 and len(str(exc.value).splitlines()) == 1
    assert not list(ec2.glob("*.json")) and not list(keep2.glob("*.npz"))


def test_http_200_null_or_non_object_is_refused_without_retry_or_cache(monkeypatch, tmp_path):
    """HTTP 200 JSON null (or any non-object JSON) is refused in one line with no second request and nothing cached."""
    v = words.parse_voice("elevenlabs")
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    sent = "Null answer must not retry."
    ws = story.split_words(sent)

    class FakeResp:
        def __init__(self, data: bytes):
            self._data = data
        def read(self):
            return self._data
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    # 1. Through urllib.request.urlopen: first answer is JSON null (and other non-objects), second is valid
    for label, raw in (("null", b"null"), ("list", b"[]"), ("string", b'"ok"')):
        calls, paid = [], []

        def fake_urlopen(req, timeout=60, context=None, _raw=raw, _calls=calls):
            _calls.append(req.full_url)
            if len(_calls) == 1:
                return FakeResp(_raw)
            return FakeResp(json.dumps(eleven_reply(json.loads(req.data)["text"])).encode())

        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        sub = tmp_path / f"http_{label}"
        keep, ec = sub / ".cache" / "voice", sub / "elevenlabs_cache"
        with pytest.raises(words.VoiceError, match="not a JSON object") as exc:
            words.speak(sent, ws, keep, voice=v, eleven_cache=ec, on_paid=paid.append)
        assert len(calls) == 1 and paid == [] and len(str(exc.value).splitlines()) == 1
        assert not list(ec.glob("*.json")) if ec.exists() else True
        assert not list(keep.glob("*.npz")) if keep.exists() else True

    # 2. Directly through _eleven_post returning None first and valid second: sentinel separates None from 409 retry
    post_calls, paid2 = [], []

    def null_then_valid(url, key, body):
        post_calls.append(url)
        return None if len(post_calls) == 1 else eleven_reply(body["text"])

    monkeypatch.setattr(words, "_eleven_post", null_then_valid)
    sub2 = tmp_path / "post_null"
    keep2, ec2 = sub2 / ".cache" / "voice", sub2 / "elevenlabs_cache"
    with pytest.raises(words.VoiceError, match="not a JSON object") as exc:
        words.speak(sent, ws, keep2, voice=v, eleven_cache=ec2, on_paid=paid2.append)
    assert len(post_calls) == 1 and paid2 == [] and len(str(exc.value).splitlines()) == 1
    assert not list(ec2.glob("*.json")) if ec2.exists() else True
    assert not list(keep2.glob("*.npz")) if keep2.exists() else True


def test_same_uncached_sentence_paid_once_across_threads_and_processes(monkeypatch, tmp_path):
    v = words.parse_voice("elevenlabs")
    sent = "Same sentence asked twice at once."
    ws = story.split_words(sent)
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")

    # 1. Two threads racing on same uncached sentence: both miss cache and meet at _lock_for(_CACHE_LOCKS, ...)
    t_ec = tmp_path / "t_ec"
    b = threading.Barrier(2)
    calls, paid, results, errs = [], [], [], []
    orig_lock_for = words._lock_for

    def traced_lock_for(table, key):
        lk = orig_lock_for(table, key)
        if table is words._CACHE_LOCKS and key.parent == t_ec.resolve():
            b.wait(timeout=30.0)
        return lk

    def post_once(url, key, body):
        calls.append(body["text"])
        return eleven_reply(body["text"])

    monkeypatch.setattr(words, "_eleven_post", post_once)

    def th_run():
        try:
            results.append(words.speak(
                sent, ws, tmp_path / "t_keep", voice=v, eleven_cache=t_ec,
                on_paid=paid.append,
            ))
        except BaseException as e:
            errs.append(e)

    with monkeypatch.context() as mp:
        mp.setattr(words, "_lock_for", traced_lock_for)
        ts = [threading.Thread(target=th_run) for _ in range(2)]
        [t.start() for t in ts]
        [t.join(timeout=30.0) for t in ts]
    assert all(not t.is_alive() for t in ts)
    assert not errs and len(calls) == 1 and paid == [len(sent)]
    assert len(results) == 2 and np.array_equal(results[0].samples, results[1].samples)

    # 2. Two OS processes racing on the same uncached sentence in the same elevenlabs_cache (fcntl.flock)
    p_ec = tmp_path / "p_ec"
    calls_log = tmp_path / "calls.log"
    go_file = tmp_path / "go"
    ready_dir = tmp_path / "ready"
    ready_dir.mkdir()
    child = f"""
import base64, json, os, sys, time
from pathlib import Path
import numpy as np
from film import story, words

idx = sys.argv[1]
ec = Path({str(p_ec)!r})
keep = Path({str(tmp_path)!r}) / f"p_keep_{{idx}}"
calls_log = Path({str(calls_log)!r})
ready_dir = Path({str(ready_dir)!r})
go_file = Path({str(go_file)!r})

words.eleven_key = lambda: "test-key"
orig_lock_for = words._lock_for
def traced_lock_for(table, key):
    lk = orig_lock_for(table, key)
    if table is words._CACHE_LOCKS and key.parent == ec.resolve():
        (ready_dir / idx).write_text("ok")
        while not go_file.exists():
            time.sleep(0.01)
    return lk
words._lock_for = traced_lock_for

def fake_post(url, key, body):
    with open(calls_log, "a") as f:
        f.write(idx + "\\n")
    t = body["text"]
    chars = list(t)
    dur = max(0.4, 0.04 * len(chars))
    step = dur / len(chars)
    n = int(dur * words.RATE)
    lead = np.zeros(int(0.05 * words.RATE), np.float32)
    tone = 0.25 * np.sin(2 * np.pi * 220.0 * np.arange(n, dtype=np.float32) / words.RATE)
    pcm = (np.concatenate([lead, tone, lead]) * 32767).astype("<i2").tobytes()
    return {{
        "audio_base64": base64.b64encode(pcm).decode("ascii"),
        "alignment": {{
            "characters": chars,
            "character_start_times_seconds": [round(0.05 + i * step, 4) for i in range(len(chars))],
            "character_end_times_seconds": [round(0.05 + (i + 1) * step, 4) for i in range(len(chars))],
        }},
    }}
words._eleven_post = fake_post
paid = []
sp = words.speak({sent!r}, story.split_words({sent!r}), keep, voice=words.parse_voice("elevenlabs"),
                 eleven_cache=ec, on_paid=paid.append)
print(json.dumps({{"paid": sum(paid), "len": len(sp.samples)}}))
"""
    env = {**os.environ, "PYTHONPATH": str(Path(words.__file__).parent.parent)}
    procs = [subprocess.Popen([sys.executable, "-c", child, str(i)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, env=env) for i in range(2)]
    try:
        deadline = time.monotonic() + 60.0
        while len(list(ready_dir.iterdir())) < 2 and time.monotonic() < deadline:
            if any(p.poll() is not None for p in procs):
                break
            time.sleep(0.02)
        assert len(list(ready_dir.iterdir())) == 2, [(p.poll(), p.stderr.read() if p.poll() is not None else "running") for p in procs]
        go_file.write_text("go")
        outs = [p.communicate(timeout=60.0) for p in procs]
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait()
    assert all(p.returncode == 0 for p in procs), outs
    assert len(calls_log.read_text().splitlines()) == 1  # paid ONCE across processes
    parsed = [json.loads(o[0]) for o in outs]
    assert sorted(x["paid"] for x in parsed) == [0, len(sent)]
    assert parsed[0]["len"] == parsed[1]["len"] > 0


# --- Decision 6: a paid answer is not thrown away when another sentence fails -----------------------------

def test_paid_answer_is_drained_and_cached_when_another_sentence_fails(monkeypatch, tmp_path):
    _stub_film_pipeline(monkeypatch)
    spuds = words.parse_voice("elevenlabs")
    words._VOICE_WARMED.add(spuds.voice_id)  # allow 2 concurrent requests immediately
    d = _make_disk_film(tmp_path / "drain_film", {1: _sized_chapter(12, 10)}, voice=spuds)
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")

    both_in = threading.Barrier(2)
    drain_entered = threading.Event()
    drain_active = []
    lock = threading.Lock()
    seen = []
    other_waited_ok = [False]

    orig_drain = make.Speaker.drain

    def traced_drain(self, timeout=None):
        with self._lock:
            drain_active.append(("enter", self._active))
        drain_entered.set()
        orig_drain(self, timeout=timeout)
        with self._lock:
            drain_active.append(("exit", self._active))

    monkeypatch.setattr(make.Speaker, "drain", traced_drain)

    def post(url, key, body):
        with lock:
            idx = len(seen)
            seen.append(body["text"])
        if idx < 2:
            both_in.wait(timeout=30.0)
        if idx == 0:
            raise words.VoiceError("ElevenLabs refused the request (500)")
        if idx == 1:
            # Already sent: stay in flight until render enters Speaker.drain(), then return and cache.
            other_waited_ok[0] = drain_entered.wait(timeout=30.0)
            return eleven_reply(body["text"])
        return eleven_reply(body["text"])  # must never be reached; asserted via len(seen) == 2 below

    monkeypatch.setattr(words, "_eleven_post", post)
    with pytest.raises(words.VoiceError, match="500"):
        asyncio.run(make.render(d))
    assert drain_entered.is_set() and other_waited_ok[0]
    assert drain_active == [("enter", 1), ("exit", 0)]
    # Only the two already-sent requests ever ran; no queued worker sent a third paid request after the failure
    assert len(seen) == 2
    # Sentence 1's paid answer must have been written to both elevenlabs_cache/ and .cache/voice/
    cached_jsons = list((d / "elevenlabs_cache").glob("*.json"))
    assert len(cached_jsons) == 1
    assert "".join(json.loads(cached_jsons[0].read_text())["alignment"]["characters"]) == seen[1]
    assert len(list((d / ".cache" / "voice").glob("*.npz"))) == 1


def test_bounded_timeouts_lock_and_gate_held_through_validation_and_write(monkeypatch, tmp_path):
    """Fix E: 60 s HTTP timeout, 30 s sops timeout, 120 s flock timeout, and gate held through validation/write."""
    assert words.ELEVEN_HTTP_TIMEOUT == 60.0
    assert words.SOPS_TIMEOUT == 30.0
    assert words.ELEVEN_LOCK_TIMEOUT == 120.0
    assert make.DRAIN_TIMEOUT == 60.0

    # 1. urlopen receives timeout=60.0
    seen_timeouts = []
    class OkResp:
        def __init__(self, body): self._b = body
        def read(self): return json.dumps(eleven_reply(json.loads(self._b)["text"])).encode()
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake_urlopen(req, timeout=None, context=None):
        seen_timeouts.append(timeout)
        return OkResp(req.data)
    with monkeypatch.context() as mp:
        mp.setattr(urllib.request, "urlopen", fake_urlopen)
        mp.setattr(words, "eleven_key", lambda: "test-key")
        spuds = words.parse_voice("elevenlabs")
        words.speak("Timeout check.", ("Timeout", "check"), tmp_path / "t_keep", voice=spuds, eleven_cache=tmp_path / "t_ec")
    assert seen_timeouts == [60.0]

    # 2. sops timeout passes SOPS_TIMEOUT and produces a one-line VoiceError without waiting for sops to finish
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setattr(words, "SOPS_TIMEOUT", 0.15)
    slow_sops = tmp_path / "slow_sops"
    slow_sops.write_text("#!/bin/sh\nsleep 10\n")
    slow_sops.chmod(slow_sops.stat().st_mode | stat.S_IXUSR)
    fake_sec = tmp_path / "secrets.json"
    fake_sec.write_text("{}")
    monkeypatch.setenv("PAPERSHOP_SECRETS", str(fake_sec))
    monkeypatch.setattr(words.shutil, "which", lambda name: str(slow_sops) if name == "sops" else None)
    seen_sops_timeouts = []
    orig_sub_run = words.subprocess.run

    def traced_sub_run(*a, **k):
        seen_sops_timeouts.append(k.get("timeout"))
        return orig_sub_run(*a, **k)

    t0 = time.monotonic()
    with monkeypatch.context() as mp:
        mp.setattr(words.subprocess, "run", traced_sub_run)
        with pytest.raises(words.VoiceError, match="timed out") as exc:
            words.eleven_key()
    assert time.monotonic() - t0 < 2.0
    assert seen_sops_timeouts == [0.15]
    assert len(str(exc.value).splitlines()) == 1

    # 3. Cross-process lock timeout refuses in one line saying another run is speaking this film
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    monkeypatch.setattr(words, "ELEVEN_LOCK_TIMEOUT", 0.2)
    sent = "Locked sentence."
    body = words.eleven_body(spuds, sent, None)
    lock_ec = tmp_path / "lock_ec"
    lock_ec.mkdir()
    lock_file = lock_ec / f".{words.eleven_cache_key(spuds.voice_id, body)}.lock"
    holder = subprocess.Popen(
        [sys.executable, "-c", (
            f"import fcntl, select, sys; "
            f"f = open({str(lock_file)!r}, 'a+'); fcntl.flock(f, fcntl.LOCK_EX); "
            f"sys.stdout.write('ready\\n'); sys.stdout.flush(); "
            f"select.select([sys.stdin], [], [], 30.0)"
        )],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert select.select([holder.stdout], [], [], 30.0)[0], "lock holder never became ready"
        ready_line = holder.stdout.readline()
        assert ready_line == "ready\n", (ready_line, holder.stderr.read())
        t0 = time.monotonic()
        with monkeypatch.context() as mp:
            mp.setattr(words, "_eleven_post", lambda *a, **k: pytest.fail("must not post while lock is held"))
            with pytest.raises(words.VoiceError, match="another run is speaking this film") as exc:
                words.speak(
                    sent, story.split_words(sent), tmp_path / "lock_keep",
                    voice=spuds, eleven_cache=lock_ec,
                )
        assert holder.poll() is None  # timed out while the other process still held the lock
        assert time.monotonic() - t0 < 2.0
        assert len(str(exc.value).splitlines()) == 1
    finally:
        for pipe in (holder.stdin, holder.stdout, holder.stderr):
            if pipe:
                pipe.close()
        holder.kill()
        holder.wait()

    # 4. Gate is held through validation and cache write so no 3rd request starts after either fails
    _stub_film_pipeline(monkeypatch)
    words._VOICE_WARMED.add(spuds.voice_id)
    orig_write = words._write_cache
    orig_decode = words._decode_eleven
    orig_drain = make.Speaker.drain
    for mode in ("bad_validation", "bad_write"):
        # 4a. End-to-end render: drain waits for request 1 while gate stays full during validation/write
        d = _make_disk_film(tmp_path / f"gate_{mode}", {1: _sized_chapter(12, 10)}, voice=spuds)
        both_in = threading.Barrier(2)
        drain_entered = threading.Event()
        lock = threading.Lock()
        seen = []
        gate_held_in_render = []
        other_waited_ok = [False]

        def traced_drain(self, timeout=None, _ev=drain_entered):
            _ev.set()
            orig_drain(self, timeout=timeout)

        def post_gate(url, key, body, _mode=mode, _seen=seen, _lock=lock, _b=both_in, _ev=drain_entered, _ok=other_waited_ok):
            with _lock:
                idx = len(_seen)
                _seen.append(dict(body))
            if idx < 2:
                _b.wait(timeout=30.0)
            if idx == 0 and _mode == "bad_validation":
                return eleven_reply(body["text"], align_text="wrong")
            if idx == 1:
                _ok[0] = _ev.wait(timeout=30.0)
            return eleven_reply(body["text"])

        def check_gate_held(_out=gate_held_in_render):
            free = words._ELEVEN_GATE.acquire(blocking=False)
            if free:
                words._ELEVEN_GATE.release()
            _out.append(not free)

        def traced_decode(text, resp, _mode=mode, _seen=seen, _chk=check_gate_held):
            if _mode == "bad_validation" and len(_seen) >= 1 and text == _seen[0]["text"]:
                _chk()
            return orig_decode(text, resp)

        def flaky_write(path, write_fn, _mode=mode, _seen=seen, _chk=check_gate_held):
            if _mode == "bad_write" and path.suffix == ".json" and len(_seen) >= 1:
                key0 = words.eleven_cache_key(spuds.voice_id, _seen[0])
                if path.stem == key0:
                    _chk()
                    raise words.VoiceError(f"cannot write voice cache {path.parent}: disk full")
            return orig_write(path, write_fn)

        with monkeypatch.context() as mp:
            mp.setattr(make.Speaker, "drain", traced_drain)
            mp.setattr(words, "_eleven_post", post_gate)
            mp.setattr(words, "_decode_eleven", traced_decode)
            mp.setattr(words, "_write_cache", flaky_write)
            with pytest.raises(words.VoiceError):
                asyncio.run(make.render(d))
        assert drain_entered.is_set() and other_waited_ok[0], mode
        assert gate_held_in_render == [True], (mode, gate_held_in_render)
        assert len(seen) == 2, (mode, seen)
        assert len(list((d / "elevenlabs_cache").glob("*.json"))) == 1, mode
        assert len(list((d / ".cache" / "voice").glob("*.npz"))) == 1, mode

        # 4b. Direct 3-thread contention on _ELEVEN_GATE: thread 2 encounters an occupied gate
        # while thread 0 is inside validation/cache-write, so thread 2 must see stop() and never call _eleven_post.
        f3 = folder.Folder(tmp_path / f"gate3_{mode}")
        sp3 = make.Speaker(f3, spuds)
        sents3 = [f"Gate sentence {k} for {mode}." for k in range(3)]
        both_in3 = threading.Barrier(2)
        in_consume = threading.Event()
        t2_at_gate = threading.Event()
        release_t1 = threading.Event()
        lock3 = threading.Lock()
        seen3 = []
        gate_held_3 = []
        t2_waited_ok = [False]
        t1_waited_ok = [False]
        errs3 = {}
        real_gate = words._ELEVEN_GATE

        def post3(url, key, body, _mode=mode, _seen=seen3, _lock=lock3, _b=both_in3, _rel=release_t1, _ok=t1_waited_ok, _sents=sents3):
            with _lock:
                idx = len(_seen)
                _seen.append(dict(body))
            if idx < 2:
                _b.wait(timeout=30.0)
            if body["text"] == _sents[0] and _mode == "bad_validation":
                return eleven_reply(body["text"], align_text="wrong")
            if body["text"] == _sents[1]:
                _ok[0] = _rel.wait(timeout=30.0)
            return eleven_reply(body["text"])

        def hold_and_check(_in=in_consume, _t2=t2_at_gate, _ok=t2_waited_ok, _out=gate_held_3, _rg=real_gate):
            _in.set()
            _ok[0] = _t2.wait(timeout=30.0)
            free = _rg.acquire(blocking=False)
            if free:
                _rg.release()
            _out.append(not free)

        def decode3(text, resp, _mode=mode, _sents=sents3, _hc=hold_and_check):
            if _mode == "bad_validation" and text == _sents[0]:
                _hc()
            return orig_decode(text, resp)

        key0_3 = words.eleven_cache_key(spuds.voice_id, words.eleven_body(spuds, sents3[0], None))

        def write3(path, write_fn, _mode=mode, _k0=key0_3, _hc=hold_and_check):
            if _mode == "bad_write" and path.suffix == ".json" and path.stem == _k0:
                _hc()
                raise words.VoiceError(f"cannot write voice cache {path.parent}: disk full")
            return orig_write(path, write_fn)

        def run_spk(k, _sp=sp3, _sents=sents3, _errs=errs3):
            try:
                _sp.speak(_sents[k])
            except BaseException as e:
                _errs[k] = e

        t0_th = threading.Thread(target=run_spk, args=(0,))
        t1_th = threading.Thread(target=run_spk, args=(1,))
        t2_th = threading.Thread(target=run_spk, args=(2,))

        class ObservedGate:
            def acquire(self, *args, **kwargs):
                if real_gate.acquire(blocking=False):
                    return True
                if threading.current_thread() is t2_th:
                    t2_at_gate.set()
                return real_gate.acquire(*args, **kwargs)

            def release(self):
                return real_gate.release()

            def __enter__(self):
                self.acquire()
                return self

            def __exit__(self, *exc):
                self.release()
                return False

        with monkeypatch.context() as mp:
            mp.setattr(words, "_ELEVEN_GATE", ObservedGate())
            mp.setattr(words, "_eleven_post", post3)
            mp.setattr(words, "_decode_eleven", decode3)
            mp.setattr(words, "_write_cache", write3)
            t0_th.start()
            t1_th.start()
            try:
                assert in_consume.wait(timeout=30.0), mode
                t2_th.start()
                t0_th.join(timeout=30.0)
                t2_th.join(timeout=30.0)
                release_t1.set()
                t1_th.join(timeout=30.0)
            finally:
                t2_at_gate.set()
                release_t1.set()
                for th in (t0_th, t1_th, t2_th):
                    if th.is_alive():
                        th.join(timeout=30.0)
        assert all(not th.is_alive() for th in (t0_th, t1_th, t2_th)), mode
        assert t2_waited_ok[0] and t1_waited_ok[0], mode
        assert gate_held_3 == [True], (mode, gate_held_3)
        assert len(seen3) == 2, (mode, seen3)
        assert isinstance(errs3.get(0), words.VoiceError) and isinstance(errs3.get(2), words.VoiceError)
        assert 1 not in errs3
        assert len(list((f3.root / "elevenlabs_cache").glob("*.json"))) == 1, mode
        assert len(list((f3.cache / "voice").glob("*.npz"))) == 1, mode


def test_cli_exit_path_stops_within_bound_for_both_orders_and_all_commands(tmp_path):
    """Fix E: real CLI subprocess exit path stops inside the drain bound for both failure orders across
    render, lint, score, make, and redo, caches answers arriving inside the bound, and starts no 3rd request."""
    spuds = words.parse_voice("elevenlabs")
    ch_text = _sized_chapter(12, 10)
    ve_root = Path(words.__file__).parent.parent
    env = {**os.environ, "PYTHONPATH": f"{ve_root}:{ve_root / 'tests'}", "ELEVENLABS_API_KEY": "test-key"}

    harness = """
import json, os, sys, threading, time
from pathlib import Path
import numpy as np
from film import cast, checked, folder, make, sound, story, words, writers
from film.pictures import frames, stage
from test_make import ONE_PLAN, chapter_text
from test_voice import eleven_reply

cfg = json.loads(sys.argv[1])
calls_log = Path(cfg["calls_log"])
trace_path = Path(cfg["trace_path"])
spuds = words.parse_voice("elevenlabs")
words._VOICE_WARMED.add(spuds.voice_id)
make.DRAIN_TIMEOUT = cfg["drain_timeout"]

# Stub non-voice parts so make/render/redo/lint/score reach voice immediately
writers.warm = lambda *a, **k: None
words.start = lambda: None
writers.plan = lambda req, mins, src=None, log=print, on_line=None, audience=None, warn="": (
    story.parse_plan(ONE_PLAN, 1), ONE_PLAN)
def fake_ch(plan, n, log=print, on_line=None, request="", audience=None, warn="", pace=1.0, **k):
    text = cfg["ch_text"]
    return story.parse_chapter(text, plan, n, pace=pace), text
writers.chapter = fake_ch
writers.ask = lambda prompt, model="sonnet", on_line=None: "circle 0 0 10"
folder.Folder.drawing = lambda self, text, m: f"drawing of {m.id}"
cast.look = lambda plan: cast.Look(
    {"paper": "#f6f3ec", "ink": "#1d2433", "accent": "#e4572e", "field": "#e4572e", "accent2": "#e8e3d9", "muted": "#6e7681"},
    3.0, 0)
stage.stage = lambda ch, plan, drawings, spoken, look, *a: stage.Timeline(
    seconds=62.0, sentences=tuple((1.0 + 3.0 * k, 3.0 + 3.0 * k) for k in range(len(ch.sentences))),
    keys=(), look=look, tracks=())
frames.render = lambda tl, drawings, out: out.write_bytes(b"pic")
frames.encode_audio = lambda samples, out: out.write_bytes(b"aac")
frames.join = lambda pics, audio, out: out.write_bytes(b"".join(p.read_bytes() for p in pics))
sound.track = lambda tl, spoken: (
    np.zeros(frames.frame_count(tl) * 800, np.float32), np.zeros(frames.frame_count(tl) * 800, np.float32))
checked.film = lambda seens: []

both_in = threading.Barrier(2)
drain_entered = threading.Event()
never_release = threading.Event()
other_finished = threading.Event()
lock = threading.Lock()
seen = []
trace = {
    "drain_calls": 0,
    "drain_saw_active": None,
    "drain_left_active": None,
    "drain_elapsed": None,
    "drain_deadline_set": False,
    "failed_at": None,
    "left_at": None,
    "other_waited_ok": None,
    "other_finished_at_leave": None,
    "live_eleven_at_leave": None,
    "left_via_leave": False,
}

def mark_failed():
    with lock:
        if trace["failed_at"] is None:
            trace["failed_at"] = time.monotonic()

def flush_trace():
    with lock:
        snap = dict(trace)
    trace_path.write_text(json.dumps(snap))

orig_drain = make.Speaker.drain
def traced_drain(self, timeout=None):
    mark_failed()
    with self._lock:
        saw = self._active
    with lock:
        trace["drain_calls"] += 1
        trace["drain_saw_active"] = saw
    drain_entered.set()
    t0 = time.monotonic()
    orig_drain(self, timeout=timeout)
    t1 = time.monotonic()
    with self._lock:
        left = self._active
        deadline = self._drain_deadline
    with lock:
        trace["drain_left_active"] = left
        trace["drain_elapsed"] = t1 - t0
        trace["drain_deadline_set"] = deadline is not None
    flush_trace()

make.Speaker.drain = traced_drain

orig_leave = make._leave
def traced_leave(code):
    with lock:
        trace["left_via_leave"] = True
        trace["other_finished_at_leave"] = other_finished.is_set()
        trace["live_eleven_at_leave"] = make._live_eleven()
        trace["left_at"] = time.monotonic()
    flush_trace()
    orig_leave(code)

make._leave = traced_leave

def post(url, key, body):
    with lock:
        idx = len(seen)
        seen.append(body["text"])
        with open(calls_log, "a") as f:
            f.write(body["text"] + "\\n")
    if idx < 2:
        both_in.wait(timeout=30.0)
    fail_idx = cfg["fail_idx"]
    other_idx = 1 - fail_idx
    if idx == fail_idx:
        mark_failed()
        raise words.VoiceError("ElevenLabs refused the request (500)")
    if idx == other_idx:
        if cfg["other_mode"] == "arrive_on_drain":
            waited_ok = drain_entered.wait(timeout=30.0)
            with lock:
                trace["other_waited_ok"] = waited_ok
            rep = eleven_reply(body["text"])
            other_finished.set()
            return rep
        # Stall indefinitely until process exits via make._leave -> os._exit
        never_release.wait()
        other_finished.set()
        return eleven_reply(body["text"])
    return eleven_reply(body["text"])

words._eleven_post = post
make.main(cfg["argv"])
"""

    def run_case(name: str, argv: list[str], *, fail_idx: int, other_mode: str, drain_timeout: float):
        calls_log = tmp_path / f"calls_{name}.log"
        trace_path = tmp_path / f"trace_{name}.json"
        cfg = {
            "argv": argv,
            "calls_log": str(calls_log),
            "trace_path": str(trace_path),
            "fail_idx": fail_idx,
            "other_mode": other_mode,
            "drain_timeout": drain_timeout,
            "ch_text": ch_text,
        }
        r = subprocess.run(
            [sys.executable, "-c", harness, json.dumps(cfg)],
            capture_output=True, text=True, env=env, timeout=30.0,
        )
        calls = calls_log.read_text().splitlines() if calls_log.exists() else []
        trace = json.loads(trace_path.read_text()) if trace_path.exists() else {}
        return r, trace, calls

    # 1. Both orders when the other answer arrives INSIDE the drain bound -> kept in BOTH caches, no 3rd request
    for order, fail_idx in (("first_arrives_second_fails", 1), ("first_fails_second_arrives", 0)):
        d = _make_disk_film(tmp_path / f"cli_{order}", {1: ch_text}, voice=spuds)
        r, trace, calls = run_case(order, ["render", str(d)], fail_idx=fail_idx, other_mode="arrive_on_drain", drain_timeout=2.0)
        assert r.returncode == 1 and "Traceback" not in r.stderr and len(r.stderr.strip().splitlines()) == 1, (order, r.stderr)
        assert len(calls) == 2, (order, calls)
        assert trace.get("drain_calls") == 1 and trace.get("drain_saw_active") == 1 and trace.get("drain_left_active") == 0, (order, trace)
        assert trace.get("other_waited_ok") is True and trace.get("other_finished_at_leave") is True, (order, trace)
        assert trace.get("live_eleven_at_leave") == 0 and trace.get("left_via_leave") is True, (order, trace)
        assert trace.get("failed_at") is not None and trace.get("left_at") is not None, (order, trace)
        assert trace["left_at"] - trace["failed_at"] < 3.0, (order, trace["left_at"] - trace["failed_at"], trace)
        jsons = list((d / "elevenlabs_cache").glob("*.json"))
        npzs = list((d / ".cache" / "voice").glob("*.npz"))
        assert len(jsons) == 1 and len(npzs) == 1, (order, jsons, npzs)
        assert "".join(json.loads(jsons[0].read_text())["alignment"]["characters"]) == calls[1 - fail_idx]

    # 2. Stalling PAST the drain bound (indefinite stall vs 0.25 s drain): both orders on render, plus lint, score, make, redo
    stall_cases = [
        ("render_first_stalls", lambda d: ["render", str(d)], 1, 1),
        ("render_second_stalls", lambda d: ["render", str(d)], 0, 1),
        ("lint_first_stalls", lambda d: ["lint", str(d)], 1, 2),
        ("score_first_stalls", lambda d: ["score", str(d)], 1, 2),
        ("redo_first_stalls", lambda d: ["redo", "--film", str(d), "--chapter", "1"], 1, 1),
        ("make_first_stalls", lambda d: ["make", "--request", "tag table", "--minutes", "1", "--out", str(d), "--voice", "elevenlabs"], 1, 1),
    ]
    for name, mk_argv, fail_idx, want_rc in stall_cases:
        d = tmp_path / f"stall_{name}"
        if not name.startswith("make_"):
            _make_disk_film(d, {1: ch_text}, voice=spuds)
        r, trace, calls = run_case(name, mk_argv(d), fail_idx=fail_idx, other_mode="stall", drain_timeout=0.25)
        assert r.returncode == want_rc, (name, r.returncode, r.stderr)
        assert "Traceback" not in r.stderr and len(r.stderr.strip().splitlines()) == 1, (name, r.stderr)
        assert len(calls) == 2, (name, calls)  # no 3rd request started
        assert trace.get("drain_calls") == 1 and trace.get("drain_saw_active") == 1 and trace.get("drain_left_active") == 1, (name, trace)
        assert trace.get("drain_deadline_set") is True and trace.get("drain_elapsed", 0.0) >= 0.25 - 1e-6, (name, trace)
        assert trace.get("left_via_leave") is True and trace.get("other_finished_at_leave") is False, (name, trace)
        assert trace.get("live_eleven_at_leave") == 1, (name, trace)
        assert trace.get("failed_at") is not None and trace.get("left_at") is not None, (name, trace)
        assert trace["left_at"] - trace["failed_at"] < 3.0, (name, trace["left_at"] - trace["failed_at"], trace)


def test_cli_local_exit_path_runs_atexit_hooks(tmp_path):
    """Subprocess leaving through make.main's exit path with the local voice runs registered atexit hooks."""
    d = _make_disk_film(tmp_path / "local_exit", {1: _sized_chapter(15, 10)})
    marker = tmp_path / "atexit_marker.txt"
    ve_root = Path(words.__file__).parent.parent
    env = {**os.environ, "PYTHONPATH": f"{ve_root}:{ve_root / 'tests'}"}
    child = f"""
import atexit, sys
from pathlib import Path
import numpy as np
from film import cast, folder, make, sound, story, words, writers
from film.pictures import frames, stage
from test_voice import _local_ask

marker = Path({str(marker)!r})
atexit.register(lambda: marker.write_text("ran"))

writers.warm = lambda *a, **k: None
words.start = lambda: None
words._ask = _local_ask
folder.Folder.drawing = lambda self, text, m: f"drawing of {{m.id}}"
cast.look = lambda plan: cast.Look(
    {{"paper": "#f6f3ec", "ink": "#1d2433", "accent": "#e4572e", "field": "#e4572e", "accent2": "#e8e3d9", "muted": "#6e7681"}},
    3.0, 0)
stage.stage = lambda ch, plan, drawings, spoken, look, *a: stage.Timeline(
    seconds=62.0, sentences=tuple((1.0 + 3.0 * k, 3.0 + 3.0 * k) for k in range(len(ch.sentences))),
    keys=(), look=look, tracks=())
frames.render = lambda tl, drawings, out: out.write_bytes(b"pic")
frames.encode_audio = lambda samples, out: out.write_bytes(b"aac")
frames.join = lambda pics, audio, out: out.write_bytes(b"".join(p.read_bytes() for p in pics))
sound.track = lambda tl, spoken: (
    np.zeros(frames.frame_count(tl) * 800, np.float32), np.zeros(frames.frame_count(tl) * 800, np.float32))

make.main(["render", {str(d)!r}])
"""
    r = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True, env=env, timeout=60.0)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert marker.is_file() and marker.read_text() == "ran"


# --- Decisions 3 & 4: switching both ways, lint/score words rule, writer limits & prompt ------------------

def test_switching_spuds_and_local_both_ways_with_lint_and_score(monkeypatch, tmp_path, capsys):
    _stub_film_pipeline(monkeypatch)
    spuds = words.parse_voice("elevenlabs:spuds")
    monkeypatch.setattr(words, "_ask", _local_ask)
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    monkeypatch.setattr(words, "_eleven_post", lambda url, key, body: eleven_reply(body["text"]))
    # Stub checked.film so synthetic timelines don't add unrelated visual findings
    monkeypatch.setattr(checked, "film", lambda seens: [])

    # 1. 120-word Spuds film -> local -> Spuds
    f_spuds = _make_disk_film(tmp_path / "spuds120", {1: _sized_chapter(12, 10)}, voice=spuds)
    asyncio.run(make.render(f_spuds))
    capsys.readouterr()
    assert [f for f in lint.lint(f_spuds) if f["rule"] == "words"] == []

    asyncio.run(make.render(f_spuds, voice="local"))
    capsys.readouterr()
    assert (f_spuds / "voice.txt").read_text().strip() == "local"
    found = [f for f in lint.lint(f_spuds) if f["rule"] == "words"]
    assert len(found) == 1 and "120 spoken words" in found[0]["says"] and "140 to 185" in found[0]["says"] and "short" in found[0]["says"]
    c = score.card(f_spuds)
    assert any(f["rule"] == "words" for f in c["dimensions"]["breath"]["findings"])

    asyncio.run(make.render(f_spuds, voice="elevenlabs"))
    capsys.readouterr()
    assert [f for f in lint.lint(f_spuds) if f["rule"] == "words"] == []

    # 2. 168-word local film -> Spuds -> local
    f_local = _make_disk_film(tmp_path / "local168", {1: _sized_chapter(14, 12)})
    asyncio.run(make.render(f_local))
    capsys.readouterr()
    assert [f for f in lint.lint(f_local) if f["rule"] == "words"] == []

    asyncio.run(make.render(f_local, voice="elevenlabs"))
    capsys.readouterr()
    found = [f for f in lint.lint(f_local) if f["rule"] == "words"]
    assert len(found) == 1 and "168 spoken words" in found[0]["says"] and "115 to 140" in found[0]["says"] and "long" in found[0]["says"]
    c2 = score.card(f_local)
    assert any(f["rule"] == "words" for f in c2["dimensions"]["breath"]["findings"])

    asyncio.run(make.render(f_local, voice="local"))
    capsys.readouterr()
    assert [f for f in lint.lint(f_local) if f["rule"] == "words"] == []


def test_writer_limits_spuds_prompt_and_checked_length_agreement(monkeypatch, tmp_path, capsys):
    # max_words and max_beat removed from parse_chapter (Decision 3)
    sig = inspect.signature(story.parse_chapter).parameters
    assert "max_words" not in sig and "max_beat" not in sig

    spuds, mx, jon = (words.parse_voice(f"elevenlabs:{k}") for k in ("spuds", "max", "jon"))
    custom = words.parse_voice("elevenlabs:UnknownVoiceId000042")
    assert story.word_limits(words.LOCAL.pace) == ((140, 185), (150, 165), 70)
    assert story.word_limits(spuds.pace) == ((115, 140), (118, 128), 53)
    assert story.word_limits(mx.pace) == ((115, 152), (123, 135), 57)
    assert story.word_limits(jon.pace) == ((124, 164), (133, 147), 62)
    assert story.word_limits(custom.pace) == story.word_limits(spuds.pace)

    plan = story.parse_plan(ONE_PLAN, 1)
    # Writer path refuses 105, 114, 141 for Spuds and accepts 115 and 140
    for n_words in (105, 114, 141):
        ch = _sized_chapter(12, n_words // 12, beats=4, extra_words=n_words % 12)
        with pytest.raises(story.Refusal, match=f"{n_words} spoken words"):
            writers.kept(ch, plan, 1, pace=spuds.pace)
    for n_words in (115, 140):
        ch = _sized_chapter(12, n_words // 12, beats=4, extra_words=n_words % 12)
        writers.kept(ch, plan, 1, pace=spuds.pace)

    # Writer prompt names 118 to 128 and 53 for Spuds
    prompts = []
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: prompts.append(prompt) or (None, ""))
    writers.chapter(plan, 1, pace=spuds.pace)
    assert "one minute, 118 to 128 spoken words." in prompts[0] and "at most 53 spoken words" in prompts[0] and "{" not in prompts[0]

    # End-to-end agreement: a 118-word Spuds chapter accepted by writers.kept also passes checked.length
    ch118 = writers.kept(_sized_chapter(11, 10, extra_words=8), plan, 1, pace=spuds.pace)
    spoken = [words.Spoken(np.full(int(4.5 * words.RATE), 0.1, np.float32),
                           tuple(0.2 * j for j in range(len(s.words))),
                           tuple(0.2 * j + 0.15 for j in range(len(s.words)))) for s in ch118.sentences]
    tl = stage.Timeline(seconds=60.0, sentences=tuple((5.0 * k, 5.0 * k + 4.5) for k in range(len(ch118.sentences))),
                        keys=(), look=cast.Look({}, 3.0, 0), tracks=())
    assert checked.length([lint.Seen(plan, ch118, tl, {}, 0.0, spoken, spuds)]) == []


# --- Decision 7: --chapter with voice change refused ------------------------------------------------------

def test_render_chapter_with_voice_change_is_refused(monkeypatch, tmp_path, capfd):
    _stub_film_pipeline(monkeypatch, plan_text=TWO_PLAN, chapters_n=2)
    monkeypatch.setattr(words, "_ask", _local_ask)
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    monkeypatch.setattr(words, "_eleven_post", lambda url, key, body: eleven_reply(body["text"]))

    d = _make_disk_film(tmp_path / "two", {1: _sized_chapter(15, 10, prefix="a"),
                                           2: _sized_chapter(15, 10, prefix="b")}, plan_text=TWO_PLAN)
    code, out, err = _run_cli(monkeypatch, ["render", d, "--chapter", 1, "--voice", "elevenlabs"], capfd)
    assert code == 1 and out == "" and "Traceback" not in err and len(err.strip().splitlines()) == 1
    assert "whole film" in err and not (d / "voice.txt").exists()

    # Switch whole film to Spuds, then changing to local or jon with --chapter is refused; same voice is allowed
    asyncio.run(make.render(d, voice="elevenlabs"))
    capfd.readouterr()
    for target in ("local", "elevenlabs:jon"):
        code, out, err = _run_cli(monkeypatch, ["render", d, "--chapter", 1, "--voice", target], capfd)
        assert code == 1 and len(err.strip().splitlines()) == 1 and "whole film" in err
        assert (d / "voice.txt").read_text().strip().startswith("elevenlabs spuds")

    code, out, err = _run_cli(monkeypatch, ["render", d, "--chapter", 1, "--voice", "elevenlabs"], capfd)
    assert code == 0 and f"ch1.mp4" in out


# --- Decision 10: without --voice, prompt byte-identical to 3a2289d, fixture pins & sound unchanged -------

def test_without_voice_prompt_byte_identical_and_fixtures_unchanged(monkeypatch, tmp_path, capsys):
    # 1. The writer's chapter prompt is pinned, all but the taste rules, so the voice adds nothing to it. The rules
    #    are left out because taste.toml changes on purpose; test_taste checks that they arrive in the prompt.
    plan = story.parse_plan(ONE_PLAN, 1)
    prompts = []
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: prompts.append(prompt) or (None, ""))
    writers.chapter(plan, 1, request="tag table")
    rules = taste.for_prompt("chapter")
    assert prompts[0].count(rules) == 1
    rest = prompts[0].replace(rules, taste.PLACEHOLDER)
    assert hashlib.sha256(rest.encode()).hexdigest() == "d01811bf9f624b58c14df09c1e9fc88863d9fcf1dd1c6332df3e8057fb8ac26d"

    # 2. Fixture films' pinned frames match suite's existing pins (test_ways.BEFORE)
    for name in ("hash", "closure", "loan"):
        assert test_ways.digest(name) == test_ways.BEFORE[name]

    # 3. Fixture sound.track deterministic, local sentence-audio cache key & render stdout unchanged, no voice.txt
    _, ch, _, tl = test_ways.fixture("hash")
    spoken = [words.Spoken(np.full(int(0.5 * words.RATE), 0.1, np.float32), (0.0,), (0.5,)) for _ in ch.sentences]
    mix1, fx1 = sound.track(tl, spoken)
    mix2, fx2 = sound.track(tl, spoken)
    assert np.array_equal(mix1, mix2) and np.array_equal(fx1, fx2)

    starts = _stub_film_pipeline(monkeypatch)
    monkeypatch.setattr(words, "_ask", _local_ask)
    out = tmp_path / "local_film"
    asyncio.run(make.make("tag table", 1, out))
    capsys.readouterr()
    assert starts == ["local"] and not (out / "voice.txt").exists()
    s0 = "The tag and the table rest here for sentence number 0."
    expected_key = words.raw_key(s0)[:40]
    assert (out / ".cache" / "voice" / f"{expected_key}.npz").is_file()

    asyncio.run(make.render(out))
    stdout = capsys.readouterr().out.splitlines()
    assert stdout == [f"film {out / 'film.mp4'}"]


def test_local_streamed_draft_failure_does_not_poison_repaired_sentences_and_pool_waits(monkeypatch, tmp_path, capsys):
    """Fix A: local synthesis failure belongs to that sentence alone, and local pool shuts down by waiting."""
    bad_sent = "Discarded draft line that cannot be spoken."
    bad_failed = threading.Event()
    bad_propagated = threading.Event()
    spoken_ok = []

    def ask_local(text: str):
        if text == bad_sent:
            bad_failed.set()
            raise RuntimeError("nothing to say")
        spoken_ok.append(text)
        return _local_ask(text)

    orig_speak = make.Speaker.speak

    def traced_speak(self, text, previous_text=None, on_miss=None, use_index=True):
        try:
            return orig_speak(self, text, previous_text, on_miss, use_index)
        except BaseException:
            if text == bad_sent:
                bad_propagated.set()
            raise

    attempts = [0]

    def chapter_with_failed_draft(plan, n, log=print, on_line=None, request="", audience=None, warn="", pace=1.0, **k):
        attempts[0] += 1
        if attempts[0] == 1:
            if on_line:
                on_line(f"S {bad_sent}")
            assert bad_propagated.wait(timeout=30.0), "streamed bad draft sentence never propagated through Speaker"
            assert bad_failed.is_set(), "streamed bad draft sentence never reached local voice"
            raise story.Refusal(1, "bad draft", "no_form")
        text = chapter_text("table")
        if on_line:
            for line in text.splitlines():
                on_line(line)
        return story.parse_chapter(text, plan, n, pace=pace), text

    _stub_film_pipeline(monkeypatch, chapter_fn=chapter_with_failed_draft)
    monkeypatch.setattr(words, "_ask", ask_local)
    monkeypatch.setattr(make.Speaker, "speak", traced_speak)
    out = tmp_path / "local_recover"
    asyncio.run(make.make("tag table", 1, out))
    capsys.readouterr()
    assert attempts[0] == 2
    assert (out / "film.mp4").is_file()
    assert len(spoken_ok) >= 10

    # Local pool shuts down by waiting for already-running local sentences on exception (as at 3a2289d)
    monkeypatch.setattr(words, "WORKERS", 2)
    f = folder.Folder(tmp_path / "local_pool_wait")
    started = threading.Event()
    allow_finish = threading.Event()
    finished = threading.Event()
    shutdown_entered = threading.Event()
    shutdown_waits = []
    order = []
    fail_waited_ok = [False]
    slow_waited_ok = [False]

    def slow_or_fail(text: str):
        if text == "fail":
            fail_waited_ok[0] = started.wait(timeout=30.0)
            raise RuntimeError("boom")
        started.set()
        slow_waited_ok[0] = allow_finish.wait(timeout=30.0)
        order.append("slow_done")
        finished.set()
        return _local_ask(text)

    orig_tpe = make.ThreadPoolExecutor

    class TracingTPE(orig_tpe):
        def shutdown(self, wait=True, *, cancel_futures=False):
            shutdown_waits.append(wait)
            shutdown_entered.set()
            return super().shutdown(wait=wait, cancel_futures=cancel_futures)

    monkeypatch.setattr(words, "_ask", slow_or_fail)
    monkeypatch.setattr(make, "ThreadPoolExecutor", TracingTPE)
    sp = make.Speaker(f, words.LOCAL)
    runner_err = []

    def run_pool():
        try:
            with pytest.raises(RuntimeError, match="boom"):
                with sp.pool() as submit:
                    f_slow = submit("slow")
                    f_fail = submit("fail")
                    f_fail.result()
                    f_slow.result()
            order.append("pool_exited")
        except BaseException as e:
            runner_err.append(e)

    runner = threading.Thread(target=run_pool)
    runner.start()
    try:
        assert shutdown_entered.wait(timeout=30.0)
        assert shutdown_waits == [True], "local pool must wait for in-flight work"
        allow_finish.set()
        runner.join(timeout=30.0)
    finally:
        allow_finish.set()
        runner.join(timeout=30.0)
    assert not runner.is_alive() and not runner_err
    assert fail_waited_ok[0] and slow_waited_ok[0]
    assert finished.is_set(), "local pool returned without waiting for in-flight local worker"
    assert order == ["slow_done", "pool_exited"]


def test_voice_dispatch_counts_follow_workers_for_local_and_eleven_concurrency_for_paid(monkeypatch, tmp_path):
    """Regression test for make.py dispatch policy: local dispatches words.WORKERS at once;
    ElevenLabs dispatches words.ELEVEN_CONCURRENCY regardless of words.WORKERS (1 or 10)."""
    spuds = words.parse_voice("elevenlabs")
    orig_tpe = make.ThreadPoolExecutor
    dummy_spoken = words.Spoken(np.zeros(240, np.float32), (0.0,), (0.01,))

    for workers_n in (1, 10):
        monkeypatch.setattr(words, "WORKERS", workers_n)
        for label, voice, want in (("local", words.LOCAL, workers_n), ("elevenlabs", spuds, words.ELEVEN_CONCURRENCY)):
            n_tasks = max(workers_n, words.ELEVEN_CONCURRENCY) + 2

            # 1. Speaker.pool() (used by staged -> lint, score, sheet, still)
            seen_max_workers = []

            class SpyTPE(orig_tpe):
                def __init__(self, max_workers=None, *a, **k):
                    seen_max_workers.append(max_workers)
                    super().__init__(max_workers, *a, **k)

            barrier = threading.Barrier(want)
            lk = threading.Lock()
            state = {"active": 0, "peak": 0, "entered": 0}

            def fake_speak_pool(text, ws, keep, *, on_miss=None, use_index=True, **kw):
                with lk:
                    idx = state["entered"]
                    state["entered"] += 1
                    state["active"] += 1
                    state["peak"] = max(state["peak"], state["active"])
                try:
                    if idx < want:
                        barrier.wait(timeout=30.0)
                    return dummy_spoken
                finally:
                    with lk:
                        state["active"] -= 1

            with monkeypatch.context() as mp:
                mp.setattr(make, "ThreadPoolExecutor", SpyTPE)
                mp.setattr(words, "speak", fake_speak_pool)
                sp = make.Speaker(folder.Folder(tmp_path / f"pool_{label}_{workers_n}"), voice)
                with sp.pool() as submit:
                    assert seen_max_workers == [want], (label, workers_n, seen_max_workers)
                    futs = [submit(f"Sentence {i}.") for i in range(n_tasks)]
                    results = [f.result() for f in futs]
            assert len(results) == n_tasks
            assert state["peak"] == want, (label, workers_n, state)

            # 2. Film voice workers (used by make, render, redo)
            barrier2 = threading.Barrier(want)
            lk2 = threading.Lock()
            state2 = {"active": 0, "peak": 0, "entered": 0}

            def fake_speak_film(text, ws, keep, *, on_miss=None, use_index=True, **kw):
                with lk2:
                    idx = state2["entered"]
                    state2["entered"] += 1
                    state2["active"] += 1
                    state2["peak"] = max(state2["peak"], state2["active"])
                try:
                    if idx < want:
                        barrier2.wait(timeout=30.0)
                    return dummy_spoken
                finally:
                    with lk2:
                        state2["active"] -= 1

            async def run_film():
                asyncio.get_running_loop().set_default_executor(orig_tpe(max_workers=32))
                film = make.Film(tmp_path / f"film_{label}_{workers_n}", voice)
                try:
                    assert len(film.voices) == want, (label, workers_n, len(film.voices))
                    futs = [film.say(1, f"Sentence {i}.") for i in range(n_tasks)]
                    got = await asyncio.gather(*futs)
                    assert len(got) == n_tasks
                finally:
                    film.close()
                    for v in film.voices:
                        v.cancel()
                    await asyncio.gather(*film.voices, return_exceptions=True)

            with monkeypatch.context() as mp:
                mp.setattr(words, "speak", fake_speak_film)
                asyncio.run(run_film())
            assert state2["peak"] == want, (label, workers_n, state2)


# --- previous_text across chapters, repeated sentences, term marks, all paths, and rewrites ---------------

def test_previous_text_chapters_repeats_terms_and_all_speaking_paths(monkeypatch, tmp_path, capsys):
    plan_2 = TWO_PLAN.replace("| | opens:", "| collision | opens:", 1)
    ch1 = (
        "B Beat one.\n"
        "S Tag table shows a *collision* right here today.\n> tag.rest\n"
        "S The slot stays open now for us.\n> hasher.idle\n"
        "S Hasher turns the key slowly around here.\n> table.empty\n"
        "S The slot stays open now for us.\n> chain.single\n"
        + "\n".join(f"{'B Beat two.\n' if i == 4 else 'B Beat three.\n' if i == 8 else 'B Beat four.\n' if i == 12 else ''}"
                    f"S Tag table extra words fill line {i} well.\n{['> tag.rest', '> hasher.idle', '> table.empty', '> chain.single'][i % 4]}"
                    for i in range(4, 16))
        + "\n"
    )
    ch2 = _sized_chapter(14, 9, beats=3, prefix="two")

    def fake_chapter(plan, n, log=print, on_line=None, request="", audience=None, warn="", pace=1.0, **k):
        text = ch1 if n == 1 else ch2
        if "note" in plan.heads[n - 1].point:
            text = text.replace("Hasher turns the key slowly around here.", "Hasher spins the key quickly around here.")
        return story.parse_chapter(text, plan, n, pace=pace), text

    _stub_film_pipeline(monkeypatch, chapter_fn=fake_chapter, plan_text=plan_2, chapters_n=2)
    monkeypatch.setattr(checked, "film", lambda seens: [])
    calls = []
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    monkeypatch.setattr(words, "_eleven_post", lambda url, key, body: (calls.append(body), eleven_reply(body["text"]))[1])

    out = tmp_path / "prev_film"
    asyncio.run(make.make("tag table", 2, out, voice="elevenlabs"))
    capsys.readouterr()

    # Term marks stripped from text and previous_text
    assert all("*" not in b["text"] and "*" not in b.get("previous_text", "") for b in calls)
    # Same sentence after two different predecessors -> two distinct requests & keys in both caches
    rep = [b for b in calls if b["text"] == "The slot stays open now for us."]
    assert len(rep) == 2
    assert {b["previous_text"] for b in rep} == {
        "Tag table shows a collision right here today.",
        "Hasher turns the key slowly around here.",
    }
    spuds = words.parse_voice("elevenlabs")
    assert len({words.eleven_cache_key(spuds.voice_id, b) for b in rep}) == 2
    # Chapter 2 sentence 0 has NO previous_text (reset at chapter boundary)
    ch2_first = [b for b in calls if b["text"].startswith("Tag table w0 w1 w2 w3 w4 w5 two0.")]
    assert len(ch2_first) == 1 and "previous_text" not in ch2_first[0]

    # render, lint (staged), and redo's kept chapter 2 all reuse the exact same keys at 0 cost
    calls.clear()
    asyncio.run(make.render(out))
    assert "elevenlabs characters newly paid for: 0" in capsys.readouterr().out
    assert calls == []

    lint.lint(out)
    assert calls == []

    # Rewrite sentence 2 of ch1 via redo -> ch2 pays 0, unchanged ch1 sentences pay 0, obsolete raw JSON stays!
    before_files = set((out / "elevenlabs_cache").glob("*.json"))
    asyncio.run(make.redo(out, 1, "spin faster"))
    capsys.readouterr()
    assert before_files <= set((out / "elevenlabs_cache").glob("*.json"))  # obsolete answers remain
    # Only the edited sentence and the sentence immediately after it (new previous_text) were newly paid
    assert {b["text"] for b in calls} == {
        "Hasher spins the key quickly around here.",
        "The slot stays open now for us.",
    }
    # Subsequent render pays 0
    calls.clear()
    asyncio.run(make.render(out))
    assert "elevenlabs characters newly paid for: 0" in capsys.readouterr().out and calls == []


def test_figure_redo_lints_answer_uses_same_previous_text_keys(monkeypatch, tmp_path):
    """Lints.answer (figure redo) speaks through Film.speaker with the same previous_text keys."""
    import test_figure as F
    film_dir = tmp_path / "tcp_fig"
    (film_dir / "cast").mkdir(parents=True)
    (film_dir / "plan.txt").write_text(F.TCP_PLAN)
    (film_dir / "ch1.txt").write_text(F.TCP)
    (film_dir / "cast" / "handshake.svg").write_text(F.SVG["handshake"])
    (film_dir / "cast" / "card.txt").write_text(F.CARD)
    spuds = words.parse_voice("elevenlabs")
    folder.put(film_dir / "voice.txt", spuds.format() + "\n")

    calls = []
    monkeypatch.setattr(words, "eleven_key", lambda: "test-key")
    monkeypatch.setattr(words, "_eleven_post", lambda url, key, body: (calls.append(body), eleven_reply(body["text"]))[1])

    async def run_check():
        film = make.Film(film_dir, spuds)
        try:
            lints = make.Lints(film, 1)  # calls lint.seen -> make.staged
            assert len(calls) == len(lints.lastCh.sentences)
            by_text = {b["text"]: b for b in calls}
            assert "previous_text" not in by_text[lints.lastCh.sentences[0].text]
            assert by_text[lints.lastCh.sentences[1].text]["previous_text"] == lints.lastCh.sentences[0].text
            # Lints.answer on the same chapter hits cache with 0 new calls (same keys!)
            calls.clear()
            plan = film.f.plan()
            lints.answer(plan, lints.lastCh)
            assert calls == []
        finally:
            film.close()

    asyncio.run(run_check())


def test_estimate_spoken_uses_voice_wpm_punctuation_and_reuses_elevenlabs_cache_offline(monkeypatch, tmp_path):
    """`_estimate_spoken` scales with `voice.wpm`, word length, and punctuation pauses for uncached
    sentences, and reuses exact timings from `elevenlabs_cache/` at zero API cost when present."""
    spuds = words.parse_voice("elevenlabs:spuds")  # 123 wpm
    jon = words.parse_voice("elevenlabs:jon")      # 144 wpm
    s1 = story.Sentence(
        "First, a short sentence.",
        story.split_words("First, a short sentence."),
        (), (), 0,
    )
    s2 = story.Sentence(
        "Extraordinary configurations take noticeably longer to pronounce.",
        story.split_words("Extraordinary configurations take noticeably longer to pronounce."),
        (), (), 0,
    )
    ch = story.Chapter(1, ("b1",), (s1, s2))

    # 1. Slower preset (spuds=123 wpm) yields longer duration than faster preset (jon=144 wpm);
    #    longer words take longer than short words, and punctuation inserts a pause.
    est_spuds = make._estimate_spoken(ch, voice=spuds)
    est_jon = make._estimate_spoken(ch, voice=jon)
    assert est_spuds[1].seconds > est_jon[1].seconds
    assert (est_spuds[1].ends[0] - est_spuds[1].starts[0]) > (est_spuds[0].ends[1] - est_spuds[0].starts[1])
    # Comma after "First," creates a pause before "a"
    assert est_spuds[0].starts[1] - est_spuds[0].ends[0] >= 0.15

    # 2. Cached sentence in `elevenlabs_cache/` (without `.cache/voice/*.npz`) is reused verbatim
    #    with zero network requests, while uncached sentences still fall back to estimation.
    film_dir = tmp_path / "el_est"
    ecache = film_dir / "elevenlabs_cache"
    ecache.mkdir(parents=True)
    body = words.eleven_body(spuds, s1.text, None)
    cf = ecache / f"{words.eleven_cache_key(spuds.voice_id, body)}.json"
    reply = eleven_reply(s1.text)
    cf.write_text(json.dumps(reply))

    monkeypatch.setattr(words, "_eleven_post", lambda *a, **k: pytest.fail("must not call ElevenLabs API"))

    async def check_cached():
        film = make.Film(film_dir, spuds)
        try:
            mixed = make._estimate_spoken(ch, voice=spuds, speaker=film.speaker)
            assert mixed[0].samples is not None  # came from elevenlabs_cache/
            assert mixed[0].seconds == pytest.approx(max(0.4, 0.04 * len(s1.text)), abs=0.1)
            assert mixed[1].samples is None      # uncached -> estimated without API call
            assert mixed[1].seconds == pytest.approx(est_spuds[1].seconds, abs=1e-6)
            assert film.speaker.paid == 0
        finally:
            film.close()

    asyncio.run(check_cached())

