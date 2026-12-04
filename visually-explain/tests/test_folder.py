"""The film's folder: its own cache keyed by content, complete files only, and a manifest true of the film."""
from __future__ import annotations

import json
import os
import wave

import numpy as np
import pytest

from film import cast, folder, story
from film.pictures import frames

MEMBER = story.Member("tag", "a key", ("card",), ("plain", "lit"), "small")


@pytest.fixture
def film(tmp_path):
    return folder.Folder(tmp_path / "film")


def test_a_key_follows_every_text_and_the_code():
    assert folder.key("a", "b") == folder.key("a", "b")
    assert len({folder.key("a", "b"), folder.key("a", "c"), folder.key("ab"), folder.key("b", "a")}) == 4
    assert len(folder.code()) == 16


def test_a_drawing_is_compiled_once_per_film(monkeypatch, film, tmp_path):
    calls = []
    monkeypatch.setattr(cast, "parse_drawing", lambda text, m: calls.append(text) or ("compiled", text))
    assert film.drawing("circle 1 2 3", MEMBER) == ("compiled", "circle 1 2 3")
    assert film.drawing("circle 1 2 3", MEMBER) == ("compiled", "circle 1 2 3")
    assert film.drawing("circle 1 2 4", MEMBER) == ("compiled", "circle 1 2 4")
    assert calls == ["circle 1 2 3", "circle 1 2 4"]
    assert all(p.is_relative_to(film.root / ".cache") for p in tmp_path.rglob("*.pickle"))
    folder.Folder(tmp_path / "next").drawing("circle 1 2 3", MEMBER)
    assert calls[-1] == "circle 1 2 3"  # the next film starts with nothing


def test_a_weak_pose_is_used_and_a_broken_drawing_is_not(monkeypatch, film):
    def parse(text, m):
        r = story.Refusal(0, "lit changes 0.2% of the canvas")
        if text == "weak":
            r.drawing = "usable"
        raise r

    monkeypatch.setattr(cast, "parse_drawing", parse)
    assert film.drawing("weak", MEMBER) == "usable"
    with pytest.raises(story.Refusal):
        film.drawing("broken", MEMBER)


def test_a_chapter_enters_the_cache_whole_or_not_at_all(film, tmp_path):
    work = film.begin_chapter("k1")
    (work / "pic.mp4").write_bytes(b"pic")
    assert film.cached_chapter("k1") is None  # half made: not there
    entry = film.commit_chapter(work, "k1", {"frames": 32})
    assert film.cached_chapter("k1") == entry and json.loads((entry / "meta.json").read_text()) == {"frames": 32}
    assert entry.is_relative_to(film.root / ".cache")
    again = film.begin_chapter("k1")  # a second run on this folder made the same chapter meanwhile
    assert film.commit_chapter(again, "k1", {"frames": 32}) == entry and not again.exists()
    assert folder.Folder(tmp_path / "next").cached_chapter("k1") is None  # the next film starts with nothing


def test_files_are_written_whole_under_a_temporary_name(tmp_path):
    f = folder.Folder(tmp_path)
    f.write("cast/tag.txt", "circle 1 2 3")
    assert (tmp_path / "cast" / "tag.txt").read_text() == "circle 1 2 3"
    assert sorted(os.listdir(tmp_path / "cast")) == ["tag.txt"]


def entry(f: folder.Folder, k: str, n_frames: int, keys, sentences) -> object:
    work = f.begin_chapter(k)
    (work / "pic.mp4").write_bytes(k.encode())
    (work / "sound.m4a").write_bytes(b"")
    fx = np.zeros(n_frames * frames.SAMPLES_PER_FRAME, np.float32)
    for t in keys:
        fx[round(t * frames.SR)] = 0.1
    np.save(work / "fx.npy", fx)
    return f.commit_chapter(work, k, {"frames": n_frames, "keys": keys, "sentences": [
        {"text": text, "start": a, "end": b, "introduces": terms} for text, a, b, terms in sentences]})


def test_the_manifest_places_each_chapter_after_the_last(monkeypatch, tmp_path):
    joined = []
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: joined.append([p.read_bytes() for p in pics]) or out.write_bytes(b"film"))
    f = folder.Folder(tmp_path / "film")
    a = entry(f, "a", 64, [1.5], [("A slot holds a key.", 0.6, 2.0, ["slot"])])
    b = entry(f, "b", 50, [0.25, 0.5], [("Two keys share it.", 0.6, 1.9, [])])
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
    f = folder.Folder(tmp_path)
    folder.deliver(f, [entry(f, "c", 32, [], [("Quiet.", 0.6, 1.0, [])])], ["One"])
    assert not (tmp_path / "sfx.wav").exists()
    assert json.loads((tmp_path / "film.json").read_text())["sounds"] == []


def test_render_keys_use_narrow_sources_and_exclude_non_render_files(monkeypatch, tmp_path):
    import shutil

    non_render = {"judge.py", "score.py", "lint.py", "checked.py", "writers.py"}
    all_sets = (folder.DRAWING_CODE, folder.FRAMES_CODE, folder.SOUND_CODE, folder.JOIN_CODE, folder.FILM_CODE)
    for code_set in all_sets:
        assert non_render.isdisjoint(code_set)
        assert not any(rel.startswith("prompts/") for rel in code_set)

    src_copy = tmp_path / "film_copy"
    shutil.copytree(folder._CODE, src_copy, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(folder, "_CODE", src_copy)
    folder.code_for.cache_clear()
    folder.fonts_digest.cache_clear()
    folder.code.cache_clear()
    try:
        base_draw = folder.code_for(*folder.DRAWING_CODE)
        base_frames = folder.code_for(*folder.FRAMES_CODE)
        base_sound = folder.code_for(*folder.SOUND_CODE)
        base_code = folder.code()
        base_fonts = folder.fonts_digest()

        # Non-render edits change no key
        for name in ("judge.py", "score.py", "lint.py", "checked.py", "writers.py"):
            p = src_copy / name
            p.write_text(p.read_text() + "\n# harmless comment\n")
        prompt = src_copy / "prompts" / "plan.md"
        prompt.write_text(prompt.read_text() + "\n# comment\n")
        folder.code_for.cache_clear()
        folder.code.cache_clear()
        assert folder.code_for(*folder.DRAWING_CODE) == base_draw
        assert folder.code_for(*folder.FRAMES_CODE) == base_frames
        assert folder.code_for(*folder.SOUND_CODE) == base_sound
        assert folder.code() == base_code

        # Editing sound.py changes only SOUND_CODE
        (src_copy / "sound.py").write_text((src_copy / "sound.py").read_text() + "\n# sound edit\n")
        folder.code_for.cache_clear()
        assert folder.code_for(*folder.SOUND_CODE) != base_sound
        assert folder.code_for(*folder.DRAWING_CODE) == base_draw
        assert folder.code_for(*folder.FRAMES_CODE) == base_frames

        # Editing cast.py changes DRAWING_CODE and FRAMES_CODE, not SOUND_CODE
        sound_after = folder.code_for(*folder.SOUND_CODE)
        (src_copy / "cast.py").write_text((src_copy / "cast.py").read_text() + "\n# cast edit\n")
        folder.code_for.cache_clear()
        assert folder.code_for(*folder.DRAWING_CODE) != base_draw
        assert folder.code_for(*folder.FRAMES_CODE) != base_frames
        assert folder.code_for(*folder.SOUND_CODE) == sound_after

        # Editing a font file changes fonts_digest
        font = src_copy / "fonts" / "Geist-Regular.otf"
        font.write_bytes(font.read_bytes() + b"\x00")
        folder.fonts_digest.cache_clear()
        assert folder.fonts_digest() != base_fonts
    finally:
        folder.code_for.cache_clear()
        folder.fonts_digest.cache_clear()
        folder.code.cache_clear()


def test_tool_id_tracks_binary_without_invoking_it(monkeypatch, tmp_path):
    """Brief 8 #5: tool_id detects replaced or edited binaries without manual cache_clear, and never executes them."""
    marker = tmp_path / "invoked"
    dir1, dir2 = tmp_path / "bin1", tmp_path / "bin2"
    dir1.mkdir(), dir2.mkdir()
    tool1 = dir1 / "film-raster"
    tool1.write_text(f"#!/bin/sh\ntouch {marker}\n")
    tool1.chmod(0o755)
    tool2 = dir2 / "film-raster"
    tool2.write_text(f"#!/bin/sh\ntouch {marker}\n# other wrapper\n")
    tool2.chmod(0o755)

    monkeypatch.setenv("PATH", f"{dir1}:{os.environ.get('PATH', '')}")
    id1 = folder.tool_id("film-raster")
    assert not marker.exists()

    # Overwriting the binary in place updates tool_id with NO cache_clear()
    tool1.write_text(f"#!/bin/sh\ntouch {marker}\n# v2\n")
    id2 = folder.tool_id("film-raster")
    assert id2 != id1 and not marker.exists()

    # Putting another wrapper first on PATH honours PATH order with NO cache_clear()
    monkeypatch.setenv("PATH", f"{dir2}:{dir1}:{os.environ.get('PATH', '')}")
    id3 = folder.tool_id("film-raster")
    assert id3 != id2 and id3 != id1 and not marker.exists()


def test_tools_pinned_once_per_build_for_identity_and_execution(monkeypatch, tmp_path):
    """Brief 8 #5: within a build, ffmpeg and film-raster are resolved once to absolute paths;
    mid-build PATH or symlink changes do not split identity from execution."""
    import subprocess

    bin_a, bin_b, link_dir = tmp_path / "a", tmp_path / "b", tmp_path / "link"
    for d in (bin_a, bin_b, link_dir):
        d.mkdir()
    for d, tag in ((bin_a, "v1"), (bin_b, "v2")):
        for name in ("ffmpeg", "film-raster", "ffprobe"):
            p = d / name
            p.write_text(f"#!/bin/sh\n# {tag}\nexit 0\n")
            p.chmod(0o755)
    for name in ("ffmpeg", "film-raster", "ffprobe"):
        (link_dir / name).symlink_to(bin_a / name)

    monkeypatch.setenv("PATH", f"{link_dir}:{os.environ.get('PATH', '')}")
    seen_cmds = []
    orig_run = subprocess.run

    def fake_run(cmd, *a, **k):
        seen_cmds.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)

    with frames.pin_tools():
        id_before = folder.tool_id("ffmpeg")
        frames._ffmpeg("-version")
        # Retarget symlink and prepend bin_b on PATH mid-build
        for name in ("ffmpeg", "film-raster", "ffprobe"):
            (link_dir / name).unlink()
            (link_dir / name).symlink_to(bin_b / name)
        monkeypatch.setenv("PATH", f"{bin_b}:{link_dir}:{os.environ.get('PATH', '')}")
        id_during = folder.tool_id("ffmpeg")
        frames._ffmpeg("-version")

    assert id_during == id_before
    assert seen_cmds[0][0] == str((bin_a / "ffmpeg").resolve())
    assert seen_cmds[1][0] == str((bin_a / "ffmpeg").resolve())

    # A new build picks up the new PATH / symlink target for both identity and execution
    seen_cmds.clear()
    with frames.pin_tools():
        id_next = folder.tool_id("ffmpeg")
        frames._ffmpeg("-version")
    assert id_next != id_before
    assert seen_cmds[0][0] == str((bin_b / "ffmpeg").resolve())


def test_commit_chapter_checks_errno_and_winner_completeness(monkeypatch, film):
    """Step 7: commit_chapter treats only EEXIST/ENOTEMPTY as another build winning and checks the winner is complete."""
    import errno

    # 1. Incomplete winner (empty dir with no meta.json) raises RuntimeError instead of being accepted
    broken = film.cache / "chapters" / "k_broken"
    broken.mkdir(parents=True)
    (broken / "partial").write_bytes(b"x")  # non-empty so os.rename raises ENOTEMPTY/EEXIST
    work1 = film.begin_chapter("k_broken")
    with pytest.raises(RuntimeError, match="incomplete"):
        film.commit_chapter(work1, "k_broken", {"frames": 32})
    assert not work1.exists()

    # 2. Non-existence OSError (e.g. EACCES) is re-raised, never swallowed as another build winning
    work2 = film.begin_chapter("k_err")

    def deny(src, dst):
        raise OSError(errno.EACCES, "permission denied")

    monkeypatch.setattr(os, "rename", deny)
    with pytest.raises(OSError) as exc:
        film.commit_chapter(work2, "k_err", {"frames": 32})
    assert exc.value.errno == errno.EACCES and not work2.exists()
