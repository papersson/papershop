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
    failure = words.VoiceError("second sentence failed")
    close = make.Film.close

    def track_close(self):
        close(self)
        closing.set()

    def ask(text):
        calls.append(text)
        if len(calls) == 1:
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
