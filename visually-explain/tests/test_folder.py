"""The film's folder: the cache keyed by content, complete files only, and a manifest true of the film."""
from __future__ import annotations

import json
import os
import wave

import numpy as np
import pytest

from film import cast, folder, story
from film.pictures import frames

MEMBER = story.Member("tag", "a key", ("card",), ("plain", "lit"), "small")


@pytest.fixture(autouse=True)
def cache(monkeypatch, tmp_path):
    monkeypatch.setattr(folder, "CACHE", tmp_path / "cache")


def test_a_key_follows_every_text_and_the_code():
    assert folder.key("a", "b") == folder.key("a", "b")
    assert len({folder.key("a", "b"), folder.key("a", "c"), folder.key("ab"), folder.key("b", "a")}) == 4
    assert len(folder.code()) == 16


def test_a_drawing_is_compiled_once(monkeypatch):
    calls = []
    monkeypatch.setattr(cast, "parse_drawing", lambda text, m: calls.append(text) or ("compiled", text))
    assert folder.drawing("circle 1 2 3", MEMBER) == ("compiled", "circle 1 2 3")
    assert folder.drawing("circle 1 2 3", MEMBER) == ("compiled", "circle 1 2 3")
    assert folder.drawing("circle 1 2 4", MEMBER) == ("compiled", "circle 1 2 4")
    assert calls == ["circle 1 2 3", "circle 1 2 4"]


def test_a_weak_pose_is_used_and_a_broken_drawing_is_not(monkeypatch):
    def parse(text, m):
        r = story.Refusal(0, "lit changes 0.2% of the canvas")
        if text == "weak":
            r.drawing = "usable"
        raise r

    monkeypatch.setattr(cast, "parse_drawing", parse)
    assert folder.drawing("weak", MEMBER) == "usable"
    with pytest.raises(story.Refusal):
        folder.drawing("broken", MEMBER)


def test_a_chapter_enters_the_cache_whole_or_not_at_all():
    work = folder.begin_chapter("k1")
    (work / "pic.mp4").write_bytes(b"pic")
    assert folder.cached_chapter("k1") is None  # half made: not there
    entry = folder.commit_chapter(work, "k1", {"frames": 32})
    assert folder.cached_chapter("k1") == entry and json.loads((entry / "meta.json").read_text()) == {"frames": 32}
    again = folder.begin_chapter("k1")  # another film made the same chapter meanwhile
    assert folder.commit_chapter(again, "k1", {"frames": 32}) == entry and not again.exists()


def test_files_are_written_whole_under_a_temporary_name(tmp_path):
    f = folder.Folder(tmp_path)
    f.write("cast/tag.txt", "circle 1 2 3")
    assert (tmp_path / "cast" / "tag.txt").read_text() == "circle 1 2 3"
    assert sorted(os.listdir(tmp_path / "cast")) == ["tag.txt"]


def entry(k: str, n_frames: int, keys, sentences) -> object:
    work = folder.begin_chapter(k)
    (work / "pic.mp4").write_bytes(k.encode())
    (work / "sound.m4a").write_bytes(b"")
    fx = np.zeros(n_frames * frames.SAMPLES_PER_FRAME, np.float32)
    for t in keys:
        fx[round(t * frames.SR)] = 0.1
    np.save(work / "fx.npy", fx)
    return folder.commit_chapter(work, k, {"frames": n_frames, "keys": keys, "sentences": [
        {"text": text, "start": a, "end": b, "introduces": terms} for text, a, b, terms in sentences]})


def test_the_manifest_places_each_chapter_after_the_last(monkeypatch, tmp_path):
    joined = []
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: joined.append([p.read_bytes() for p in pics]) or out.write_bytes(b"film"))
    a = entry("a", 64, [1.5], [("A slot holds a key.", 0.6, 2.0, ["slot"])])
    b = entry("b", 50, [0.25, 0.5], [("Two keys share it.", 0.6, 1.9, [])])
    f = folder.Folder(tmp_path / "film")
    path = folder.deliver(f, [a, b], ["One", "Two"])
    m = json.loads((tmp_path / "film" / "film.json").read_text())
    start_b = 64 / 30
    assert m["chapters"] == [{"title": "One", "start": 0.0, "end": round(start_b, 4)},
                             {"title": "Two", "start": round(start_b, 4), "end": round(114 / 30, 4)}]
    assert m["sentences"][1] == {"text": "Two keys share it.", "start": round(start_b + 0.6, 4), "end": round(start_b + 1.9, 4),
                                 "chapter": 1, "introduces": []}
    assert [s["t"] for s in m["sounds"]] == [1.5, round(start_b + 0.25, 4), round(start_b + 0.5, 4)]
    assert all(s["kind"] == "key" for s in m["sounds"]) and m["helpers"]
    with wave.open(str(tmp_path / "film" / "sfx.wav")) as w:
        fx = np.frombuffer(w.readframes(w.getnframes()), "<i2")
    assert len(fx) == 114 * frames.SAMPLES_PER_FRAME  # as long as the film
    assert [round(i / frames.SR, 4) for i in np.flatnonzero(fx)] == [s["t"] for s in m["sounds"]]
    assert joined == [[b"a", b"b"]] and path == tmp_path / "film" / "film.mp4"


def test_a_film_without_sounds_has_no_effects_track(monkeypatch, tmp_path):
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"film"))
    folder.deliver(folder.Folder(tmp_path), [entry("c", 32, [], [("Quiet.", 0.6, 1.0, [])])], ["One"])
    assert not (tmp_path / "sfx.wav").exists()
    assert json.loads((tmp_path / "film.json").read_text())["sounds"] == []
