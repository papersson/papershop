"""Film-owned speech on a loop that survives the command. No speech services."""
import asyncio
import shutil
import threading

import numpy as np
import pytest

from film import make, words
from test_kept_speech import FIXTURES, _stub_media, _synthetic_ask


def _track(monkeypatch, root):
    _stub_media(monkeypatch)
    shutil.copytree(FIXTURES / "hash", root)
    films = []
    init = make.Film.__init__

    def record(self, *args, **kwargs):
        init(self, *args, **kwargs)
        films.append(self)

    monkeypatch.setattr(make.Film, "__init__", record)
    return films


def _finished(film):
    assert all(worker.done() for worker in film.voices)
    assert all(take.done() for take in film.said.values())


@pytest.mark.parametrize("workers", [1, 4])
def test_bad_kept_input_stops_before_pool_then_clean_retry(tmp_path, monkeypatch, workers):
    root = tmp_path / "film"
    sessions = _track(monkeypatch, root)
    monkeypatch.setattr(words, "WORKERS", workers)
    calls = []

    def ask(text):
        calls.append(text)
        return _synthetic_ask(text)

    monkeypatch.setattr(words, "_ask", ask)
    _, chapters, _ = make.from_disk(make.Folder(root))
    lines = [s.text for s in chapters[1][0].sentences]
    # The preceding lines are missing. A damaged last line must still prevent synthesis.
    path = words.local_cache_path(root / words.LOCAL_CACHE, lines[-1])
    path.parent.mkdir()
    path.write_bytes(b"bad")

    async def exercise():
        with pytest.raises(words.VoiceError) as caught:
            await make.render(root)
        assert str(path) in str(caught.value) and path.read_bytes() == b"bad"
        assert not calls and not list((root / ".cache/voice").glob("*.npz"))
        _finished(sessions[0])
        path.unlink()
        await make.render(root, keep_speech=True)
        _finished(sessions[1])
        assert sorted(calls) == sorted(set(lines))
        original = (root / "film.mp4").read_bytes()
        await make.render(root)
        _finished(sessions[2])
        assert (root / "film.mp4").read_bytes() == original
        assert len(calls) == len(set(lines))

    asyncio.run(exercise())


@pytest.mark.parametrize("cancel", [True, False], ids=["cancel", "sibling-error"])
def test_shutdown_joins_active_take_and_starts_no_more(tmp_path, monkeypatch, cancel):
    root = tmp_path / "film"
    films = _track(monkeypatch, root)
    monkeypatch.setattr(words, "WORKERS", 1 if cancel else 2)
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    closing = asyncio.Event()
    calls = []
    lock = threading.Lock()
    failure = words.VoiceError("second sentence failed")
    close = make.Film.close

    def track_close(self):
        close(self)
        closing.set()

    def ask(text):
        with lock:
            calls.append(text)
            first = len(calls) == 1
        if first:
            started.set()
            assert release.wait(10)
            finished.set()
            return _synthetic_ask(text)
        raise failure

    monkeypatch.setattr(make.Film, "close", track_close)
    monkeypatch.setattr(words, "_ask", ask)

    async def exercise():
        command = asyncio.create_task(make.render(root, keep_speech=True))
        try:
            assert await asyncio.to_thread(started.wait, 10)
            if cancel:
                command.cancel()
            await asyncio.wait_for(closing.wait(), 10)
            assert not command.done() and not finished.is_set()
        finally:
            release.set()
        if cancel:
            with pytest.raises(asyncio.CancelledError):
                await command
        else:
            with pytest.raises(words.VoiceError) as caught:
                await command
            assert caught.value is failure
        assert finished.is_set() and len(calls) == (1 if cancel else 2)
        assert not list((root / words.LOCAL_CACHE).glob("*.xz"))
        _finished(films[0])

    asyncio.run(exercise())


def test_independent_readers_and_abandoned_queue_entry(tmp_path, monkeypatch):
    monkeypatch.setattr(words, "WORKERS", 1)
    calls = []

    def ask(text):
        calls.append(text)
        return _synthetic_ask(text)

    monkeypatch.setattr(words, "_ask", ask)

    async def exercise():
        film = make.Film(tmp_path)
        try:
            abandoned = film.say(1, "Discard me.")
            abandoned.cancel()
            first = film.say(1, "Same take.")
            second = film.say(2, "Same take.")
            first.cancel()
            actual = await asyncio.wait_for(second, 10)
            expected, _ = words.finish(*_synthetic_ask("Same take."))
            assert np.array_equal(actual.samples, expected)
            assert calls == ["Same take."]
            await film.say(2, "Discard me.")
            assert calls == ["Same take.", "Discard me."]
        finally:
            await film.aclose()
        _finished(film)
        film.line(1, "S Late draft.")
        with pytest.raises(RuntimeError, match="closed"):
            film.say(1, "Too late.")

    asyncio.run(exercise())


@pytest.mark.parametrize("keep", [False, True])
def test_local_answer_past_shutdown_deadline_cannot_publish(tmp_path, monkeypatch, capsys, keep):
    """Cancellation of to_thread alone does not stop the thread. Check after it really exits."""
    started, release, exited = threading.Event(), threading.Event(), threading.Event()
    calls = []
    original = make.Speaker.speak

    def trace(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        finally:
            exited.set()

    def ask(text):
        calls.append(text)
        started.set()
        assert release.wait(10)
        return _synthetic_ask(text)

    monkeypatch.setattr(words, "WORKERS", 1)
    monkeypatch.setattr(make, "DRAIN_TIMEOUT", 0.0)
    monkeypatch.setattr(make.Speaker, "speak", trace)
    monkeypatch.setattr(words, "_ask", ask)

    async def exercise():
        film = make.Film(tmp_path, keep_speech=keep)
        film.say(1, "Already running.")
        film.say(1, "Must never start.")
        try:
            assert await asyncio.to_thread(started.wait, 10)
            await asyncio.wait_for(film.aclose(), 5)
            _finished(film)
            assert not exited.is_set()
        finally:
            release.set()
        assert await asyncio.to_thread(exited.wait, 10)
        assert calls == ["Already running."]
        assert not list(tmp_path.rglob("*.xz"))
        assert not list(tmp_path.rglob("*.npz"))

    asyncio.run(exercise())
    assert "still running" in capsys.readouterr().err


def test_worker_guard_failure_reaches_caller(tmp_path, monkeypatch):
    """A pytest provider guard raises a BaseException. Leaving its reader waiting would hang."""
    monkeypatch.setattr(words, "WORKERS", 1)

    def guard(text):
        pytest.fail("unexpected synthesis")

    monkeypatch.setattr(words, "_ask", guard)

    async def exercise():
        film = make.Film(tmp_path)
        try:
            with pytest.raises(pytest.fail.Exception, match="unexpected synthesis"):
                await asyncio.wait_for(film.say(1, "A guarded line."), 5)
        finally:
            await film.aclose()
        _finished(film)

    asyncio.run(exercise())


@pytest.mark.parametrize("keep", [False, True])
@pytest.mark.parametrize("committed", [False, True])
def test_local_stop_orders_publication_against_retry(tmp_path, monkeypatch, keep, committed):
    """Stop just before or after rename. Only a committed take may survive a retry."""
    ready, release, exited = threading.Event(), threading.Event(), threading.Event()
    calls = []
    text = "One take."
    monkeypatch.setattr(words, "WORKERS", 1)
    monkeypatch.setattr(make, "DRAIN_TIMEOUT", 0.0)

    def ask(line):
        calls.append(220 if not calls else 440)
        return _synthetic_ask(line, freq=calls[-1])

    monkeypatch.setattr(words, "_ask", ask)

    async def exercise():
        film = make.Film(tmp_path, keep_speech=keep)
        publish = film.speaker._publish_local
        speak = film.speaker.speak

        def paused(staged, destination):
            assert staged.is_file()
            if committed:
                publish(staged, destination)
            ready.set()
            assert release.wait(10)
            if not committed:
                publish(staged, destination)

        def tracked(*args, **kwargs):
            try:
                return speak(*args, **kwargs)
            finally:
                exited.set()

        monkeypatch.setattr(film.speaker, "_publish_local", paused)
        monkeypatch.setattr(film.speaker, "speak", tracked)

        async def retry():
            other = make.Film(tmp_path, keep_speech=keep)
            try:
                return await asyncio.wait_for(other.say(1, text), 10)
            finally:
                await other.aclose()

        film.say(1, text)
        try:
            assert await asyncio.to_thread(ready.wait, 10)
            await asyncio.wait_for(film.aclose(), 5)
            assert not exited.is_set()
            # Ordinary cache writers can publish a replacement while the first
            # writer is parked. Kept writers serialize on the per-entry lock.
            if not keep:
                await retry()
        finally:
            release.set()
        assert await asyncio.to_thread(exited.wait, 10)
        actual = await retry()
        assert calls == ([220] if committed else [220, 440])
        raw, tokens = _synthetic_ask(text, freq=calls[-1])
        if keep:
            raw = words.quantize_pcm16(raw).astype(np.float32) / 32768
        expected, _ = words.finish(raw, tokens)
        assert np.array_equal(actual.samples, expected)
        assert not list(tmp_path.rglob("*.tmp"))

    asyncio.run(exercise())
