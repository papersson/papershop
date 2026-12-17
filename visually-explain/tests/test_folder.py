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
    fake = lambda text, m: cast.Drawing(m.id, (0.0, 0.0, 1.0, 1.0), {"": text}, {"": (0.0, 0.0)}, {}, {})
    monkeypatch.setattr(cast, "parse_drawing", lambda text, m: calls.append(text) or fake(text, m))
    assert film.drawing("circle 1 2 3", MEMBER) == fake("circle 1 2 3", MEMBER)
    assert film.drawing("circle 1 2 3", MEMBER) == fake("circle 1 2 3", MEMBER)
    assert film.drawing("circle 1 2 4", MEMBER) == fake("circle 1 2 4", MEMBER)
    assert calls == ["circle 1 2 3", "circle 1 2 4"]
    assert all(p.is_relative_to(film.root / ".cache") for p in tmp_path.rglob("*.pickle"))
    folder.Folder(tmp_path / "next").drawing("circle 1 2 3", MEMBER)
    assert calls[-1] == "circle 1 2 3"  # the next film starts with nothing


def test_a_weak_pose_is_used_and_a_broken_drawing_is_not(monkeypatch, film):
    def parse(text, m):
        r = story.Refusal(0, "lit changes 0.2% of the canvas", "weak_pose")
        if text == "weak":
            r.drawing = "usable"
        raise r

    monkeypatch.setattr(cast, "parse_drawing", parse)
    assert film.drawing("weak", MEMBER) == "usable"
    with pytest.raises(story.Refusal):
        film.drawing("broken", MEMBER)


def test_a_chapter_enters_the_cache_whole_or_not_at_all(film, tmp_path):
    """Both picture and sound entries enter the cache whole (with media + valid metadata + fx.npy when keys > 0) or not at all."""
    assert not hasattr(film, "commit_chapter")
    pic_meta = {
        "frames": 32,
        "seconds": 32 / frames.FPS,
        "keys": [0.5],
        "chapter": 1,
        "sentences": [{"text": "One.", "start": 0.6, "end": 1.0, "introduces": []}],
    }
    work_p = film.begin_frames("k1")
    (work_p / "pic.mp4").write_bytes(b"pic")
    assert film.cached_frames("k1") is None  # half made: not there
    pic_entry = film.commit_frames(work_p, "k1", pic_meta)
    assert film.cached_frames("k1") == pic_entry and json.loads((pic_entry / "meta.json").read_text()) == pic_meta
    assert pic_entry.is_relative_to(film.root / ".cache")
    again_p = film.begin_frames("k1")  # a second run on this folder made the same entry meanwhile
    (again_p / "pic.mp4").write_bytes(b"pic")
    assert film.commit_frames(again_p, "k1", pic_meta) == pic_entry and not again_p.exists()
    assert folder.Folder(tmp_path / "next").cached_frames("k1") is None  # the next film starts with nothing

    snd_meta = {"chapter": 1, "samples": 32 * frames.SAMPLES_PER_FRAME, "keys": 1}
    work_s = film.begin_sound("s1")
    (work_s / "sound.aac").write_bytes(b"aac")
    assert film.cached_sound("s1") is None
    # Missing fx.npy when keys > 0 must refuse commit
    with pytest.raises(ValueError, match="incomplete"):
        film.commit_sound(work_s, "s1", snd_meta)
    assert not work_s.exists() and film.cached_sound("s1") is None

    work_s2 = film.begin_sound("s1")
    (work_s2 / "sound.aac").write_bytes(b"aac")
    np.save(work_s2 / "fx.npy", np.zeros(32 * frames.SAMPLES_PER_FRAME, np.float32))
    snd_entry = film.commit_sound(work_s2, "s1", snd_meta)
    assert film.cached_sound("s1") == snd_entry and snd_entry.is_relative_to(film.root / ".cache")
    again_s = film.begin_sound("s1")
    (again_s / "sound.aac").write_bytes(b"aac")
    np.save(again_s / "fx.npy", np.zeros(32 * frames.SAMPLES_PER_FRAME, np.float32))
    assert film.commit_sound(again_s, "s1", snd_meta) == snd_entry and not again_s.exists()
    assert folder.Folder(tmp_path / "next").cached_sound("s1") is None


def test_files_are_written_whole_under_a_temporary_name(tmp_path):
    f = folder.Folder(tmp_path)
    f.write("cast/tag.txt", "circle 1 2 3")
    assert (tmp_path / "cast" / "tag.txt").read_text() == "circle 1 2 3"
    assert sorted(os.listdir(tmp_path / "cast")) == ["tag.txt"]


def entry(f: folder.Folder, k: str, n_frames: int, keys, sentences) -> folder.ChapterRef:
    work_p = f.begin_frames(k)
    (work_p / "pic.mp4").write_bytes(k.encode())
    pic_entry = f.commit_frames(
        work_p,
        k,
        {
            "frames": n_frames,
            "seconds": n_frames / frames.FPS,
            "keys": keys,
            "chapter": 1,
            "sentences": [
                {"text": text, "start": a, "end": b, "introduces": terms}
                for text, a, b, terms in sentences
            ],
        },
    )
    work_s = f.begin_sound(k)
    (work_s / "sound.aac").write_bytes(b"")
    if keys:
        fx = np.zeros(n_frames * frames.SAMPLES_PER_FRAME, np.float32)
        for t in keys:
            fx[round(t * frames.SR)] = 0.1
        np.save(work_s / "fx.npy", fx)
    snd_entry = f.commit_sound(work_s, k, {"chapter": 1, "samples": n_frames * frames.SAMPLES_PER_FRAME, "keys": len(keys)})
    return folder.ChapterRef(pic_entry, snd_entry)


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


def test_split_stage_submodules_invalidate_frames_code_and_sync_make_do_not(monkeypatch, tmp_path):
    """Every submodule under pictures/stage/ is hashed into FRAMES_CODE; sync/ and make/ never bust render caches."""
    import shutil

    stage_files = sorted(
        p.relative_to(folder._CODE).as_posix()
        for p in (folder._CODE / "pictures" / "stage").glob("*.py")
    )
    assert len(stage_files) >= 2
    for rel in stage_files:
        assert rel in folder.FRAMES_CODE, f"{rel} missing from folder.FRAMES_CODE"

    non_render_submodules = sorted(
        p.relative_to(folder._CODE).as_posix()
        for pkg in ("sync", "make")
        for p in (folder._CODE / pkg).glob("*.py")
    )
    assert non_render_submodules
    all_sets = (folder.DRAWING_CODE, folder.FRAMES_CODE, folder.SOUND_CODE, folder.JOIN_CODE, folder.FILM_CODE)
    for code_set in all_sets:
        assert set(non_render_submodules).isdisjoint(code_set)

    src_copy = tmp_path / "film_copy"
    shutil.copytree(folder._CODE, src_copy, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(folder, "_CODE", src_copy)
    folder.code_for.cache_clear()
    folder.code.cache_clear()
    try:
        base_draw = folder.code_for(*folder.DRAWING_CODE)
        base_frames = folder.code_for(*folder.FRAMES_CODE)
        base_sound = folder.code_for(*folder.SOUND_CODE)
        base_code = folder.code()

        # Mutating every sync/ and make/ submodule must not invalidate any render cache key.
        for rel in non_render_submodules:
            p = src_copy / rel
            p.write_text(p.read_text(encoding="utf-8") + "\n# mutation\n", encoding="utf-8")
        folder.code_for.cache_clear()
        folder.code.cache_clear()
        assert folder.code_for(*folder.DRAWING_CODE) == base_draw
        assert folder.code_for(*folder.FRAMES_CODE) == base_frames
        assert folder.code_for(*folder.SOUND_CODE) == base_sound
        assert folder.code() == base_code

        # Mutating each pictures/stage/*.py submodule individually must change FRAMES_CODE (and only FRAMES_CODE).
        for rel in stage_files:
            p = src_copy / rel
            orig = p.read_text(encoding="utf-8")
            p.write_text(orig + "\n# stage mutation\n", encoding="utf-8")
            folder.code_for.cache_clear()
            assert folder.code_for(*folder.FRAMES_CODE) != base_frames, f"mutating {rel} did not bust FRAMES_CODE"
            assert folder.code_for(*folder.DRAWING_CODE) == base_draw
            assert folder.code_for(*folder.SOUND_CODE) == base_sound
            p.write_text(orig, encoding="utf-8")
            folder.code_for.cache_clear()
            assert folder.code_for(*folder.FRAMES_CODE) == base_frames
    finally:
        folder.code_for.cache_clear()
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


def test_replaced_tool_inside_pinned_build_fails_and_publishes_nothing(monkeypatch, tmp_path):
    """Brief 12 #2 (review 5): replacing a pinned binary at the same resolved path during a build
    fails with one clear line and publishes nothing further under the old identity."""
    import asyncio
    from film import make, words

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("ffmpeg", "film-raster", "ffprobe"):
        p = bin_dir / name
        p.write_text("#!/bin/sh\n# v1\nexit 0\n")
        p.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ.get('PATH', '')}")

    def replace_binary(name: str, tag: str) -> None:
        tmp_bin = bin_dir / f".{name}.new"
        tmp_bin.write_text(f"#!/bin/sh\n# {tag}\nexit 0\n")
        tmp_bin.chmod(0o755)
        os.replace(tmp_bin, bin_dir / name)

    # 1. Replacement inside a pinned context fails commit_frames and leaves nothing published in .cache
    f = folder.Folder(tmp_path / "film_cache")
    pic_meta = {
        "frames": 32,
        "seconds": 32 / frames.FPS,
        "keys": [],
        "chapter": 1,
        "sentences": [{"text": "Hi.", "start": 0.6, "end": 1.0, "introduces": []}],
    }
    with pytest.raises(frames.ToolChangedError) as exc_commit:
        with frames.pin_tools():
            work = f.begin_frames("k_replaced")
            (work / "pic.mp4").write_bytes(b"pic")
            replace_binary("film-raster", "v2-replaced")
            f.commit_frames(work, "k_replaced", pic_meta)
    msg = str(exc_commit.value)
    assert "\n" not in msg and "film-raster" in msg and "changed" in msg
    assert f.cached_frames("k_replaced") is None
    assert not work.exists()

    # 2. Replacement inside a bare pin_tools() context fails on context exit before reporting success
    with pytest.raises(frames.ToolChangedError) as exc_exit:
        with frames.pin_tools():
            replace_binary("ffmpeg", "v2-replaced")
    msg2 = str(exc_exit.value)
    assert "\n" not in msg2 and "ffmpeg" in msg2 and "changed" in msg2

    # 3. End-to-end make.render: replacing film-raster during frames.render fails render and publishes nothing
    import shutil
    from pathlib import Path

    film_dir = tmp_path / "hash_film"
    shutil.copytree(Path(__file__).parent / "fixtures" / "hash", film_dir)

    def fake_ask(text):
        ws = story.split_words(text)
        toks = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
        return np.full(int((0.1 + 0.25 * len(ws)) * words.RATE), 0.1, np.float32), toks

    def render_that_replaces_tool(tl, drawings, out):
        replace_binary("film-raster", "v3-mid-render")
        out.write_bytes(b"tainted-pic")

    monkeypatch.setattr(words, "_ask", fake_ask)
    monkeypatch.setattr(frames, "render", render_that_replaces_tool)
    monkeypatch.setattr(frames, "encode_audio", lambda s, out, cuts=None: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out, frame_counts=None: out.write_bytes(b"mp4"))

    with pytest.raises(frames.ToolChangedError) as exc_render:
        asyncio.run(make.render(film_dir))
    assert "\n" not in str(exc_render.value) and "film-raster" in str(exc_render.value)
    assert not (film_dir / "ch1.mp4").exists()
    assert not (film_dir / "film.mp4").exists()
    assert not (film_dir / ".cache" / "ch1.from").exists()
    assert not (film_dir / ".cache" / "film.from").exists()
    frames_dir = film_dir / ".cache" / "frames"
    assert not frames_dir.exists() or list(frames_dir.iterdir()) == []


def test_commit_entry_checks_errno_and_winner_completeness(monkeypatch, film):
    """Brief 8 #6: commit_frames/commit_sound treat only EEXIST/ENOTEMPTY as another build winning and require a complete winner."""
    import errno

    valid_meta = {
        "frames": 32,
        "seconds": 32 / frames.FPS,
        "keys": [],
        "chapter": 1,
        "sentences": [{"text": "Hi.", "start": 0.6, "end": 1.0, "introduces": []}],
    }
    # 1. Incomplete winners (no meta.json, or valid meta.json with missing media) raise RuntimeError
    broken = film.cache / "frames" / "k_broken"
    broken.mkdir(parents=True)
    (broken / "partial").write_bytes(b"x")  # non-empty so os.rename raises ENOTEMPTY/EEXIST
    work1 = film.begin_frames("k_broken")
    (work1 / "pic.mp4").write_bytes(b"pic")
    with pytest.raises(RuntimeError, match="incomplete"):
        film.commit_frames(work1, "k_broken", valid_meta)
    assert not work1.exists()

    broken_media = film.cache / "frames" / "k_nomedia"
    broken_media.mkdir(parents=True)
    (broken_media / "meta.json").write_text(json.dumps(valid_meta))  # valid metadata, missing pic.mp4
    work1b = film.begin_frames("k_nomedia")
    (work1b / "pic.mp4").write_bytes(b"pic")
    with pytest.raises(RuntimeError, match="incomplete"):
        film.commit_frames(work1b, "k_nomedia", valid_meta)
    assert not work1b.exists()

    # 2. Non-existence OSError (e.g. EACCES) is re-raised, never swallowed as another build winning
    work2 = film.begin_frames("k_err")
    (work2 / "pic.mp4").write_bytes(b"pic")

    def deny(src, dst):
        raise OSError(errno.EACCES, "permission denied")

    monkeypatch.setattr(os, "rename", deny)
    with pytest.raises(OSError) as exc:
        film.commit_frames(work2, "k_err", valid_meta)
    assert exc.value.errno == errno.EACCES and not work2.exists()


def test_entries_require_media_valid_metadata_and_fx_for_keys(film):
    """Brief 8 #6: frames/sound entries are complete only with media, valid metadata, and fx.npy when keys > 0."""
    good_pic_meta = {
        "frames": 32,
        "seconds": 32 / frames.FPS,
        "keys": [],
        "chapter": 1,
        "sentences": [{"text": "Hi.", "start": 0.6, "end": 1.0, "introduces": []}],
    }
    # 1. Frames target with {} metadata + pic.mp4 is incomplete
    bad_meta = film.cache / "frames" / "f_badmeta"
    bad_meta.mkdir(parents=True)
    (bad_meta / "pic.mp4").write_bytes(b"pic")
    (bad_meta / "meta.json").write_text("{}")
    assert film.cached_frames("f_badmeta") is None
    w = film.begin_frames("f_badmeta")
    (w / "pic.mp4").write_bytes(b"pic")
    with pytest.raises(RuntimeError, match="incomplete"):
        film.commit_frames(w, "f_badmeta", good_pic_meta)

    # 2. Frames target with valid metadata but missing pic.mp4 is incomplete
    no_media = film.cache / "frames" / "f_nomedia"
    no_media.mkdir(parents=True)
    (no_media / "meta.json").write_text(json.dumps(good_pic_meta))
    assert film.cached_frames("f_nomedia") is None
    w2 = film.begin_frames("f_nomedia")
    (w2 / "pic.mp4").write_bytes(b"pic")
    with pytest.raises(RuntimeError, match="incomplete"):
        film.commit_frames(w2, "f_nomedia", good_pic_meta)

    # 3. Sound target with keys > 0 and sound.aac but missing fx.npy is incomplete
    snd_meta = {"chapter": 1, "samples": 24000, "keys": 2}
    no_fx = film.cache / "sound" / "s_nofx"
    no_fx.mkdir(parents=True)
    (no_fx / "sound.aac").write_bytes(b"aac")
    (no_fx / "meta.json").write_text(json.dumps(snd_meta))
    assert film.cached_sound("s_nofx") is None
    w3 = film.begin_sound("s_nofx")
    (w3 / "sound.aac").write_bytes(b"aac")
    np.save(w3 / "fx.npy", np.zeros(800, np.float32))
    with pytest.raises(RuntimeError, match="incomplete"):
        film.commit_sound(w3, "s_nofx", snd_meta)

    # 4. Sound entry with keys == 0 does not need fx.npy; with keys > 0 + fx.npy it succeeds
    w4 = film.begin_sound("s_nokeys")
    (w4 / "sound.aac").write_bytes(b"aac")
    e4 = film.commit_sound(w4, "s_nokeys", {"chapter": 1, "samples": 24000, "keys": 0})
    assert film.cached_sound("s_nokeys") == e4

    w5 = film.begin_sound("s_withkeys")
    (w5 / "sound.aac").write_bytes(b"aac")
    np.save(w5 / "fx.npy", np.zeros(800, np.float32))
    e5 = film.commit_sound(w5, "s_withkeys", snd_meta)
    assert film.cached_sound("s_withkeys") == e5


def test_tidy_respects_flock_not_age_for_live_and_killed_work(tmp_path):
    """Brief 8 #7: tidy never deletes a live process's work dir even when aged past `old`,
    and deletes a killed process's abandoned work dir even when brand new."""
    import signal
    import subprocess
    import sys

    root = tmp_path / "film"
    f = folder.Folder(root)
    pkg_root = str(folder._CODE.parent)
    env = {**os.environ, "PYTHONPATH": pkg_root}

    # 1. Live subprocess creates a work dir, ages it to year 2001 (far older than old=600), and waits
    ready_file = tmp_path / "live_work.txt"
    go_file = tmp_path / "go.txt"
    live_script = (
        "import os, time\n"
        "from pathlib import Path\n"
        "from film import folder\n"
        "from film.pictures import frames\n"
        f"f = folder.Folder(Path({str(root)!r}))\n"
        "w = f.begin_frames('live_k')\n"
        "(w / 'pic.mp4').write_bytes(b'pic')\n"
        "os.utime(w, (1e9, 1e9))\n"
        f"Path({str(ready_file)!r}).write_text(str(w))\n"
        f"while not Path({str(go_file)!r}).exists():\n"
        "    time.sleep(0.02)\n"
        "f.commit_frames(w, 'live_k', {'frames': 32, 'seconds': 32 / frames.FPS, 'keys': [], 'chapter': 1, "
        "'sentences': [{'text': 'Hi.', 'start': 0.6, 'end': 1.0, 'introduces': []}]})\n"
    )
    proc_live = subprocess.Popen([sys.executable, "-c", live_script], cwd=pkg_root, env=env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        while not ready_file.exists():
            assert proc_live.poll() is None, proc_live.communicate()
            import time
            time.sleep(0.02)
        live_work = folder.Path(ready_file.read_text())
        assert live_work.is_dir()

        # Run tidy with both default old=600 and old=0: live work must survive despite ancient mtime
        f.tidy(chapters=1, old=600)
        assert live_work.is_dir()
        f.tidy(chapters=1, old=0)
        assert live_work.is_dir()

        # Release subprocess to finish committing
        go_file.write_text("go")
        out, err = proc_live.communicate(timeout=30)
        assert proc_live.returncode == 0, err
        assert f.cached_frames("live_k") is not None
    finally:
        if proc_live.poll() is None:
            proc_live.kill()
            proc_live.wait(timeout=10)

    # 2. Subprocess creates a work dir and is SIGKILLed while brand new; tidy must clean it without waiting for age
    dead_file = tmp_path / "dead_work.txt"
    dead_script = (
        "import time\n"
        "from pathlib import Path\n"
        "from film import folder\n"
        f"f = folder.Folder(Path({str(root)!r}))\n"
        "w = f.begin_frames('dead_k')\n"
        f"Path({str(dead_file)!r}).write_text(str(w))\n"
        "time.sleep(60)\n"
    )
    proc_dead = subprocess.Popen([sys.executable, "-c", dead_script], cwd=pkg_root, env=env)
    try:
        while not dead_file.exists():
            assert proc_dead.poll() is None
            import time
            time.sleep(0.02)
        dead_work = folder.Path(dead_file.read_text())
        os.kill(proc_dead.pid, signal.SIGKILL)
        proc_dead.wait(timeout=10)
    finally:
        if proc_dead.poll() is None:
            proc_dead.kill()
            proc_dead.wait(timeout=10)

    assert dead_work.is_dir()
    f.tidy(chapters=1, old=600)
    assert not dead_work.exists()


def test_tidy_never_removes_work_dir_between_create_and_flock(monkeypatch, tmp_path):
    """Brief 12 #3 (review 7): if tidy() runs between creating .lock and calling flock(),
    the work directory is under a name tidy ignores and survives until locked, renamed, and committed."""
    import fcntl

    root = tmp_path / "film"
    fa = folder.Folder(root)
    fb = folder.Folder(root)
    orig_flock = fcntl.flock
    ran_tidy = []

    def interleaved_flock(fd, op):
        if not ran_tidy:
            ran_tidy.append(True)
            # Render B runs tidy() while render A has opened .lock but has not acquired flock() yet
            fb.tidy(chapters=1, old=600)
            fb.tidy(chapters=1, old=0)
        return orig_flock(fd, op)

    monkeypatch.setattr(folder.fcntl, "flock", interleaved_flock)

    work = fa.begin_frames("race_k")
    assert ran_tidy == [True]
    assert work.is_dir()

    # Still protected after begin_frames returns (now renamed into tidy's work namespace and locked)
    fb.tidy(chapters=1, old=0)
    assert work.is_dir()

    (work / "pic.mp4").write_bytes(b"pic")
    pic_meta = {
        "frames": 32,
        "seconds": 32 / frames.FPS,
        "keys": [],
        "chapter": 1,
        "sentences": [{"text": "Hi.", "start": 0.6, "end": 1.0, "introduces": []}],
    }
    committed = fa.commit_frames(work, "race_k", pic_meta)
    assert fa.cached_frames("race_k") == committed


def test_deliver_leaves_identical_film_json_and_sfx_wav_untouched(monkeypatch, tmp_path):
    """Brief 14: deliver() leaves film.json and sfx.wav untouched (inode and mtime_ns) when bytes do not change,
    while still publishing atomically when bytes differ."""
    monkeypatch.setattr(
        frames,
        "join",
        lambda pics, audio, out, frame_counts=None: out.write_bytes(b"".join(p.read_bytes() for p in pics)),
    )
    f = folder.Folder(tmp_path / "film")
    a = entry(f, "a", 64, [1.5], [("A slot holds a key.", 0.6, 2.0, ["slot"])])
    b = entry(f, "b", 50, [0.25, 0.5], [("Two keys share it.", 0.6, 1.9, [])])
    folder.deliver(f, [a, b], ["One", "Two"])

    old_ns = 1_700_000_000_000_000_000
    for name in ("film.json", "sfx.wav", "film.mp4"):
        os.utime(f / name, ns=(old_ns, old_ns))

    def snap(name: str):
        p = f / name
        st = p.stat()
        return p.read_bytes(), st.st_ino, st.st_mtime_ns

    before_json = snap("film.json")
    before_sfx = snap("sfx.wav")
    before_mp4 = snap("film.mp4")

    # Picture-only change: new pic.mp4 bytes, identical manifest metadata and identical sound/key clicks
    work_p2 = f.begin_frames("a_pic2")
    (work_p2 / "pic.mp4").write_bytes(b"a-recolored")
    pic2 = f.commit_frames(work_p2, "a_pic2", json.loads((a.pic / "meta.json").read_text()))
    a2 = folder.ChapterRef(pic2, a.sound)

    folder.deliver(f, [a2, b], ["One", "Two"])

    assert (f / "film.mp4").read_bytes() == b"a-recoloredb"
    assert snap("film.mp4") != before_mp4
    assert snap("film.json") == before_json
    assert snap("sfx.wav") == before_sfx
    assert not any(p.name.endswith(".tmp") for p in f.root.iterdir())

    # Manifest-only change (title changed): film.json updates atomically, sfx.wav stays untouched
    folder.deliver(f, [a2, b], ["One (renamed)", "Two"], join_media=False)
    assert json.loads((f / "film.json").read_text())["chapters"][0]["title"] == "One (renamed)"
    assert snap("film.json")[1:] != before_json[1:]
    assert snap("sfx.wav") == before_sfx
    assert not any(p.name.endswith(".tmp") for p in f.root.iterdir())


def test_put_and_replace_if_changed_preserve_identical_files(tmp_path):
    """Brief 14: folder.put and frames._replace_if_changed leave identical files alone and replace differing ones atomically."""
    p = tmp_path / "note.txt"
    folder.put(p, "hello\n")
    old_ns = 1_700_000_000_000_000_000
    os.utime(p, ns=(old_ns, old_ns))
    st_before = p.stat()

    folder.put(p, "hello\n")
    st_same = p.stat()
    assert (st_same.st_ino, st_same.st_mtime_ns) == (st_before.st_ino, st_before.st_mtime_ns)
    assert sorted(os.listdir(tmp_path)) == ["note.txt"]

    folder.put(p, "changed\n")
    st_diff = p.stat()
    assert p.read_text() == "changed\n"
    assert st_diff.st_ino != st_before.st_ino
    assert sorted(os.listdir(tmp_path)) == ["note.txt"]

    dst = tmp_path / "media.bin"
    dst.write_bytes(b"same-bytes")
    os.utime(dst, ns=(old_ns, old_ns))
    dst_before = dst.stat()
    src_same = tmp_path / "src_same.bin"
    src_same.write_bytes(b"same-bytes")
    frames._replace_if_changed(src_same, dst)
    dst_after_same = dst.stat()
    assert (dst_after_same.st_ino, dst_after_same.st_mtime_ns) == (dst_before.st_ino, dst_before.st_mtime_ns)

    src_diff = tmp_path / "src_diff.bin"
    src_diff.write_bytes(b"new-bytes")
    frames._replace_if_changed(src_diff, dst)
    assert dst.read_bytes() == b"new-bytes"
    assert dst.stat().st_ino != dst_before.st_ino
    assert not src_diff.exists()


def _write_piece(seg_dir: Path, key: str, data: bytes, n_frames: int) -> Path:
    """Publish a synthetic piece `.h264` + sidecar `.json` in `seg_dir`."""
    seg_dir.mkdir(parents=True, exist_ok=True)
    p = seg_dir / f"{key}.h264"
    p.write_bytes(data)
    (seg_dir / f"{key}.json").write_text(json.dumps({"bytes": len(data), "frames": n_frames}))
    return p


def test_piece_backed_frames_entry_completeness_and_tidy_keeps_referenced_segments(tmp_path):
    """Piece-backed frames entries validate all referenced segments, and tidy keeps referenced
    segments while pruning old unreferenced segments and stale temporary files."""
    f = folder.Folder(tmp_path / "film")
    seg_dir = f.cache / "segments"
    seg_keep = _write_piece(seg_dir, "keep_seg", b"h264-keep", 32)
    seg_keep_meta = seg_dir / "keep_seg.json"
    seg_orphan = _write_piece(seg_dir, "orphan_seg", b"h264-orphan", 32)
    seg_orphan_meta = seg_dir / "orphan_seg.json"
    seg_tmp = seg_dir / ".seg.dead.123.tmp"
    seg_tmp.write_bytes(b"partial")

    meta = {
        "frames": 32,
        "seconds": 32 / frames.FPS,
        "keys": [],
        "chapter": 1,
        "pieces": ["keep_seg"],
        "sentences": [{"text": "Hi.", "start": 0.6, "end": 1.0, "introduces": []}],
    }
    pic_entry = f.commit_frames_pieces("pic_pieces", meta)
    assert not pic_entry.exists()  # stored in .cache/frames/index.json, no per-key directory
    assert (f.cache / "frames" / "index.json").is_file()
    assert f.cached_frames("pic_pieces") == pic_entry
    assert f.frames_meta(pic_entry) == meta

    # Removing or truncating a referenced segment makes the entry incomplete
    seg_keep.unlink()
    assert f.cached_frames("pic_pieces") is None
    seg_keep.write_bytes(b"x")
    assert f.cached_frames("pic_pieces") is None
    seg_keep.write_bytes(b"h264-keep")
    assert f.cached_frames("pic_pieces") == pic_entry

    # Publish chapter 1 so chapter_videos prefers ch1.mp4 when made_from matches
    work_s = f.begin_sound("snd_pieces")
    (work_s / "sound.aac").write_bytes(b"aac")
    snd_entry = f.commit_sound(work_s, "snd_pieces", {"chapter": 1, "samples": 32 * frames.SAMPLES_PER_FRAME, "keys": 0})
    ref = folder.ChapterRef(pic_entry, snd_entry)
    (f / "ch1.mp4").write_bytes(b"ch1-bytes")
    f.made(1, ref)
    assert f.chapter_videos(ref, n=1, prefer_chapter_file=True) == [f / "ch1.mp4"]
    assert f.chapter_videos(ref, n=1, prefer_chapter_file=False) == [seg_keep]

    # Age all segment files past old=600: tidy must keep keep_seg.{h264,json} and remove orphan_seg.{h264,json} and .seg.dead.123.tmp
    import time
    ancient = time.time() - 3600
    for p in (seg_keep, seg_keep_meta, seg_orphan, seg_orphan_meta, seg_tmp):
        os.utime(p, (ancient, ancient))
    f.tidy(chapters=1, keep=3, old=600)
    assert seg_keep.is_file()
    assert seg_keep_meta.is_file()
    assert not seg_orphan.exists()
    assert not seg_orphan_meta.exists()
    assert not seg_tmp.exists()


def test_frames_index_ignores_legacy_sentences_entries(tmp_path):
    """An old `.cache/frames/index.json` that still holds a `sentences` table is read without error
    and the legacy table is ignored and dropped on the next index write."""
    f = folder.Folder(tmp_path / "film")
    seg_dir = f.cache / "segments"
    _write_piece(seg_dir, "seg_a", b"h264-a", 32)
    _write_piece(seg_dir, "seg_b", b"h264-b", 32)

    meta_a = {
        "frames": 32,
        "seconds": 32 / frames.FPS,
        "keys": [],
        "chapter": 1,
        "pieces": ["seg_a"],
        "sentences": [{"text": "Hi.", "start": 0.6, "end": 1.0, "introduces": []}],
    }
    meta_b = {**meta_a, "pieces": ["seg_b"]}

    frames_dir = f.cache / "frames"
    frames_dir.mkdir(parents=True)
    idx_path = frames_dir / "index.json"
    idx_path.write_text(json.dumps({
        "entries": {"pic_a": meta_a},
        "touched": {"pic_a": 1.0},
        "sentences": {"legacy_sk": ["seg_a"], "bad": 123},
    }))

    assert f.cached_frames("pic_a") == frames_dir / "pic_a"
    assert f.frames_meta(frames_dir / "pic_a") == meta_a

    f.commit_frames_pieces("pic_b", meta_b)
    written = json.loads(idx_path.read_text())
    assert "sentences" not in written
    assert set(written["entries"]) == {"pic_a", "pic_b"}


def test_tidy_segments_holds_publish_lock_refreshes_reused_and_protects_live_temp(monkeypatch, tmp_path):
    """Brief 27 #3 (review 18a finding 4): Folder.tidy takes the segment reference snapshot and
    unlinks under publish_lock, reuse refreshes piece mtime, and locked live temp files survive tidy."""
    import fcntl
    import threading
    import time

    f = folder.Folder(tmp_path / "film")
    (f.cache / "frames").mkdir(parents=True)
    seg_dir = f.cache / "segments"
    orphan = _write_piece(seg_dir, "orphan_race", b"h264-orphan-race", 32)
    orphan_meta = seg_dir / "orphan_race.json"
    ancient = time.time() - 3600
    os.utime(orphan, (ancient, ancient))
    os.utime(orphan_meta, (ancient, ancient))

    # 1. Protected live temp file: aged past old=600, but flock held by a live worker
    live_tmp = seg_dir / ".seg.live.4242.tmp"
    live_tmp.write_bytes(b"encoding-in-progress")
    os.utime(live_tmp, (ancient, ancient))
    live_fd = os.open(live_tmp, os.O_RDWR)
    try:
        fcntl.flock(live_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        # 2. Verify tidy holds publish_lock during segment snapshot and unlink, so a concurrent
        #    commit_frames_pieces cannot slip between snapshot and unlink to leave a dangling ref.
        meta_race = {
            "frames": 32,
            "seconds": 32 / frames.FPS,
            "keys": [],
            "chapter": 1,
            "pieces": ["orphan_race"],
            "sentences": [{"text": "Hi.", "start": 0.6, "end": 1.0, "introduces": []}],
        }
        orig_read = folder._read_frames_index
        snap_done = threading.Event()
        resume_tidy = threading.Event()
        lock_held_at_snapshot = []

        def spy_read(frames_dir):
            res = orig_read(frames_dir)
            if not snap_done.is_set():
                # Probe whether publish_lock is currently held by tidy
                lock_p = f.cache / ".publish.lock"
                held = False
                if lock_p.exists():
                    pfd = os.open(lock_p, os.O_RDONLY)
                    try:
                        try:
                            fcntl.flock(pfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            fcntl.flock(pfd, fcntl.LOCK_UN)
                        except BlockingIOError:
                            held = True
                    finally:
                        os.close(pfd)
                lock_held_at_snapshot.append(held)
                snap_done.set()
                resume_tidy.wait(timeout=5)
            return res

        monkeypatch.setattr(folder, "_read_frames_index", spy_read)
        tidy_err = []

        def run_tidy():
            try:
                f.tidy(chapters=1, keep=3, old=600)
            except BaseException as exc:
                tidy_err.append(exc)

        t_tidy = threading.Thread(target=run_tidy)
        t_tidy.start()
        assert snap_done.wait(timeout=5)

        commit_result = []

        def run_commit():
            try:
                commit_result.append(("ok", f.commit_frames_pieces("pic_race", meta_race)))
            except ValueError as exc:
                commit_result.append(("rejected", exc))

        t_commit = threading.Thread(target=run_commit)
        t_commit.start()
        # Give commit_frames_pieces a moment to attempt acquiring publish_lock while tidy is paused
        time.sleep(0.05)
        resume_tidy.set()
        t_tidy.join(timeout=5)
        t_commit.join(timeout=5)
        assert not tidy_err
        assert lock_held_at_snapshot == [True]
        # Either tidy deleted the orphan before commit ran (so commit rejected it) or orphan survived;
        # never a committed index entry pointing at a missing piece!
        if commit_result and commit_result[0][0] == "ok":
            assert f.cached_frames("pic_race") is not None
            assert orphan.is_file()
        else:
            assert commit_result and commit_result[0][0] == "rejected"
            assert f.cached_frames("pic_race") is None

        # Live locked temp file must have survived tidy despite being 1 hour old
        assert live_tmp.is_file()
    finally:
        os.close(live_fd)

    # Once the worker releases its flock, tidy removes the aged temp file
    monkeypatch.undo()
    f.tidy(chapters=1, keep=3, old=600)
    assert not live_tmp.exists()

    # 3. A piece already referenced by a committed index entry is kept by tidy without
    #    mutating its inode, size, or mtime_ns on reuse via cached_frames or commit_frames_pieces.
    reused = _write_piece(seg_dir, "reused_seg", b"h264-reused", 32)
    reused_meta = seg_dir / "reused_seg.json"
    meta_reuse = {
        "frames": 32,
        "seconds": 32 / frames.FPS,
        "keys": [],
        "chapter": 1,
        "pieces": ["reused_seg"],
        "sentences": [{"text": "Hi.", "start": 0.6, "end": 1.0, "introduces": []}],
    }
    pic_r = f.commit_frames_pieces("pic_reuse", meta_reuse)
    os.utime(reused, (ancient, ancient))
    os.utime(reused_meta, (ancient, ancient))
    before_h264 = (reused.stat().st_ino, reused.stat().st_size, reused.stat().st_mtime_ns)
    before_json = (reused_meta.stat().st_ino, reused_meta.stat().st_size, reused_meta.stat().st_mtime_ns)
    assert f.cached_frames("pic_reuse") == pic_r
    assert f.commit_frames_pieces("pic_reuse", meta_reuse) == pic_r
    assert (reused.stat().st_ino, reused.stat().st_size, reused.stat().st_mtime_ns) == before_h264
    assert (reused_meta.stat().st_ino, reused_meta.stat().st_size, reused_meta.stat().st_mtime_ns) == before_json
    f.tidy(chapters=1, keep=3, old=600)
    assert reused.is_file() and reused_meta.is_file()


def test_fonts_digest_hashes_otf_and_ttf_in_fixed_order(monkeypatch, tmp_path):
    """Brief 27 #4 (review 18a finding 5): fonts_digest hashes every .otf and .ttf file that
    film-raster loads (len >= 5, matching raster.c), in a fixed sorted order."""
    import hashlib
    src_copy = tmp_path / "film_fonts"
    fonts_dir = src_copy / "fonts"
    fonts_dir.mkdir(parents=True)
    (fonts_dir / "A.otf").write_bytes(b"otf-bytes")
    (fonts_dir / "B.ttf").write_bytes(b"ttf-v1")
    (fonts_dir / "OFL.txt").write_text("license")
    (fonts_dir / ".ttf").write_bytes(b"ignored-too-short")

    monkeypatch.setattr(folder, "_CODE", src_copy)
    folder.fonts_digest.cache_clear()
    try:
        d1 = folder.fonts_digest()
        # Modifying a .ttf file must change fonts_digest
        (fonts_dir / "B.ttf").write_bytes(b"ttf-v2")
        folder.fonts_digest.cache_clear()
        d2 = folder.fonts_digest()
        assert d2 != d1

        # Renaming an .otf to .ttf (same bytes, different filename) must change fonts_digest
        (fonts_dir / "A.otf").rename(fonts_dir / "A.ttf")
        folder.fonts_digest.cache_clear()
        d3 = folder.fonts_digest()
        assert d3 != d2

        # Editing non-font files or 4-char ".ttf" (skipped by raster.c len < 5) must not change digest
        (fonts_dir / "OFL.txt").write_text("license-changed")
        (fonts_dir / ".ttf").write_bytes(b"still-ignored")
        folder.fonts_digest.cache_clear()
        assert folder.fonts_digest() == d3

        # Digest matches fixed sorted order of (name + \0 + bytes + \0)
        h = hashlib.sha256()
        for name in ("A.ttf", "B.ttf"):
            h.update(name.encode() + b"\0" + (fonts_dir / name).read_bytes() + b"\0")
        assert d3 == h.hexdigest()[:16]
    finally:
        folder.fonts_digest.cache_clear()


