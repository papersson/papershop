"""The polisher's levers: render the film again from its folder's text, a sheet of stills, one still, and an
audience for the writers. On the fixtures (tests/fixtures/<film>/), with the voice replaced by a steady
synthetic one that still goes through the film's own voice cache, so what is spoken again can be counted."""
from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import assert_never

import numpy as np
import pytest

import test_legible as legible
from film import cast, folder, lint, make, qc, screens, sound, story, words, writers
from film.direction import (
    Dim,
    Draw,
    Exit,
    Hide,
    Hold,
    Home,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    PartName,
    Pose,
    Show,
    Target,
    Tint,
    Type,
    Write,
)
from film.pictures import figure, frames, stage
from test_make import Film, run

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def voice(monkeypatch):
    """The pool replaced: each word a quarter second of steady sound. Returns the texts it was asked to say."""
    asked = []

    def ask(text):
        asked.append(text)
        ws = story.split_words(text)
        tokens = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
        return np.full(int((0.1 + 0.25 * len(ws)) * words.RATE), 0.1, np.float32), tokens

    monkeypatch.setattr(words, "_ask", ask)
    nobody = lambda *a, **k: pytest.fail("render called a writer or a drawer")
    for name in ("ask", "plan", "chapter", "warm"):
        monkeypatch.setattr(writers, name, nobody)
    return asked


@pytest.fixture
def quick(monkeypatch):
    """Pixels replaced by a digest of the timeline, which every frame is a pure function of (stage.Timeline);
    the sound by silence."""
    def render(tl, drawings, out):
        h = hashlib.sha256(repr(tl).encode())
        for i in range(0, frames.frame_count(tl), 15) if getattr(tl, "figures", ()) else ():  # a figure's drawing too
            h.update(stage.frame(tl, drawings, i).encode())
        out.write_bytes(h.digest())

    monkeypatch.setattr(frames, "render", render)
    monkeypatch.setattr(sound, "track", lambda tl, spoken: (np.zeros(frames.frame_count(tl) * frames.SAMPLES_PER_FRAME,
                                                                      np.float32),) * 2)  # 3.5 s a chapter, real
    monkeypatch.setattr(frames, "encode_audio", lambda s, out: out.write_bytes(hashlib.sha256(s.tobytes()).digest()))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"".join(p.read_bytes() for p in pics)))


def copy(tmp_path, name) -> Path:
    return Path(shutil.copytree(FIXTURES / name, tmp_path / name, ignore=shutil.ignore_patterns(".cache")))


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new))


def files(film: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(film.glob("*.mp4")) + [film / "film.json"]}


def test_render_after_editing_one_sentence_speaks_exactly_that_sentence_again(tmp_path, voice, quick, capsys):
    film = copy(tmp_path, "hash")
    run(make.render(film), capsys)
    first = {s.text for s in story.parse_chapter((film / "ch1.txt").read_text(),
                                                  make.from_disk(make.Folder(film))[0], 1).sentences}
    assert sorted(voice) == sorted(first)
    line = next(x for x in (film / "ch1.txt").read_text().splitlines() if x.startswith("S "))
    edit(film / "ch1.txt", line, line.rstrip(".") + ", again.")
    voice.clear()
    out = run(make.render(film), capsys).out.splitlines()
    assert voice == [story.unmarked(line[2:].strip()).rstrip(".") + ", again."]
    assert out == [f"film {film / 'film.mp4'}"]
    m = json.loads((film / "film.json").read_text())  # the manifest make writes
    assert set(m) >= {"chapters", "sentences", "sounds", "helpers"} and m["sentences"][0]["text"].endswith(", again.")


def test_render_after_editing_one_stage_direction_changes_that_chapter_and_no_other(tmp_path, voice, quick, capsys):
    film = copy(tmp_path, "raft")
    run(make.render(film), capsys)
    before = files(film)
    edit(film / "ch2.txt", "> s1.crown\n", "> s1.crown @leader\n")
    voice.clear()
    run(make.render(film), capsys)
    after = files(film)
    assert voice == []  # no word changed
    assert [n for n in before if before[n] != after[n]] == ["ch2.mp4", "film.mp4"]  # no time moved: film.json is as it was


def test_a_chapter_that_no_longer_parses_is_refused_and_the_film_stays(tmp_path, voice, quick, capsys):
    film = copy(tmp_path, "hash")
    run(make.render(film), capsys)
    before = files(film)
    edit(film / "ch1.txt", "> hasher.idle\n", "> nobody.idle\n")
    with pytest.raises(SystemExit) as e:
        run(make.render(film), capsys)
    k = next(k for k, x in enumerate((film / "ch1.txt").read_text().splitlines(), 1) if "nobody" in x)
    assert f"ch1.txt line {k}:" in str(e.value) and "> nobody.idle" in str(e.value)
    assert files(film) == before


def cli(*args) -> tuple[int, str, str]:
    """bin/film's own entry, in a process of its own: (exit code, stdout, stderr)."""
    r = subprocess.run([sys.executable, "-m", "film.make", *map(str, args)], capture_output=True, text=True,
                       cwd=Path(make.__file__).parents[2], env={**os.environ, "PYTHONPATH": str(Path(make.__file__).parents[2])})
    return r.returncode, r.stdout, r.stderr


def spoil(film: Path, how: str) -> str:
    """One way a film's folder can be wrong, and the refusal's first line as a pattern."""
    ch = (film / "ch1.txt").read_text()
    if how == "missing chapter":
        (film / "ch1.txt").unlink()
        return r"ch1.txt is missing"
    if how == "missing drawing":
        (film / "cast/hasher.txt").unlink()
        return r"cast/hasher.txt is missing"
    if how == "not UTF-8":
        (film / "ch1.txt").write_bytes(ch.replace("No match.", "No café.").encode("latin-1"))
        k = next(k for k, x in enumerate(ch.splitlines(), 1) if "No match." in x)
        return rf"ch1.txt line {k}: not UTF-8 text"
    if how == "unused member":
        plan = (film / "plan.txt").read_text().splitlines()
        k = next(k for k, x in enumerate(plan, 1) if x.startswith("C ")) + 1
        (film / "plan.txt").write_text("\n".join(plan[:k - 1] + ["C ghost | a ghost | sheet | idle | small"] + plan[k - 1:]) + "\n")
        return rf"plan.txt line {k}: no chapter uses ghost"
    raise ValueError(how)


@pytest.mark.parametrize("how", ["missing chapter", "missing drawing", "not UTF-8", "unused member"])
def test_a_refusal_is_one_reason_and_that_nothing_was_changed(tmp_path, how):
    film = copy(tmp_path, "hash")
    before = sorted(p for p in film.rglob("*"))
    first = spoil(film, how)
    for args in (["render", film], ["sheet", film], ["still", film, "--sentence", 1]):
        code, out, err = cli(*args)
        lines = err.strip().splitlines()
        assert code == 1 and out == "" and re.fullmatch(f"film: .*{first}.*", lines[0]), err
        assert lines[-1] == "nothing was changed" and "Traceback" not in err and "Task" not in err, err
    assert sorted(p for p in film.rglob("*")) == before or how.startswith("missing")


def test_a_member_renamed_in_the_plan_only_is_refused_with_the_chapters_own_faults(tmp_path):
    """Breaker 1: renaming finger to pointer in plan.txt alone. What is wrong is the chapter's lines naming finger,
    not that pointer is unused."""
    film = copy(tmp_path, "hash")
    edit(film / "plan.txt", "C finger |", "C pointer |")
    with pytest.raises(SystemExit) as e:
        make.from_disk(make.Folder(film))
    first = str(e.value).splitlines()[0]
    k = next(k for k, x in enumerate((film / "ch1.txt").read_text().splitlines(), 1) if "finger" in x)
    assert first.startswith(f"film: {film / 'ch1.txt'} line {k}: ") and "'finger' is not in the plan" in first, e.value


def test_what_is_not_a_film_or_not_in_it_is_refused_in_the_same_form(tmp_path, voice, capsys):
    nowhere = tmp_path / "no" / "film"
    code, _, err = cli("render", nowhere)
    assert (code, err) == (1, f"film: there is no film at {nowhere}\n") and not (tmp_path / "no").exists()
    film = copy(tmp_path, "hash")
    staged = make.staged(film)
    n, seconds = len(staged[0][0].sentences), staged[0][1].seconds
    for sentence, at in ((0, None), (-1, None), (n + 1, None), (None, -0.01), (None, float("nan")), (None, seconds)):
        with pytest.raises(SystemExit) as e:
            make.still(film, sentence, at, None)
        asked = f"sentence {sentence}" if at is None else f"moment {at} s"
        assert str(e.value) == (f"film: the film has sentences 1 to {n} and lasts {seconds:.2f} s; there is no {asked}\n"
                                "nothing was changed")
    with pytest.raises(SystemExit, match=r"--out .* is a folder; give it a file name"):
        make.still(film, 1, None, tmp_path)
    make.still(film, 1, None, tmp_path / "new" / "deeper" / "one.png")  # a folder that is not there is made
    assert (tmp_path / "new" / "deeper" / "one.png").is_file()


def test_render_holds_a_film_to_what_make_holds_it_to(tmp_path, voice, quick, monkeypatch, capsys):
    """A one-chapter film's chapter is checked against what was asked, as the title says it; a longer film's
    idle member and unnamed request are noted, as make notes them."""
    asked, parse = [], story.parse_chapter
    monkeypatch.setattr(story, "parse_chapter", lambda t, plan, n, request="", **k: asked.append(request) or parse(t, plan, n, request, **k))
    film = copy(tmp_path, "hash")
    run(make.render(film), capsys)
    assert asked == ["How does a hash table handle collisions?"]
    edit(film / "plan.txt", "T How does a hash table handle collisions?", "T How does a zebra crossing stop traffic?")
    with pytest.raises(SystemExit, match=r"ch1.txt line 1: .*zebra"):  # the parser's own reason, as make's writer gets it
        make.from_disk(make.Folder(film), None, held=True)
    make.from_disk(make.Folder(film), None)  # sheet, still and lint look at what is there
    film = copy(tmp_path, "raft")
    plan = (film / "plan.txt").read_text()
    (film / "plan.txt").write_text(plan.replace("\nH 1", "\nC ghost | a ghost | sheet | idle | small\nH 1", 1))
    make.from_disk(make.Folder(film), None, held=True)
    assert "film: note: no chapter uses ghost" in capsys.readouterr().err


@pytest.mark.parametrize("killed", ["after the join", "during the join"])
def test_a_render_killed_while_it_replaces_a_chapter_file_is_repaired_by_the_next(tmp_path, voice, quick, monkeypatch,
                                                                                   capsys, killed):
    """The breaker's way: edit a word, a render dies around chN.mp4, the edit is reverted, render again."""
    film = copy(tmp_path, "hash")
    run(make.render(film), capsys)
    before, text = files(film), (film / "ch1.txt").read_text()
    line = next(x for x in text.splitlines() if x.startswith("S "))
    edit(film / "ch1.txt", line, line.rstrip(".") + ", again.")
    with monkeypatch.context() as m:
        if killed == "after the join":
            made = make.Folder.made
            m.setattr(make.Folder, "made", lambda self, n, e: made(self, n, e) if e is None else sys.exit("killed"))
        else:
            join = frames.join
            m.setattr(frames, "join", lambda pics, audio, out: (join(pics, audio, out), sys.exit("killed")))
        with pytest.raises(SystemExit, match="killed"):
            run(make.render(film), capsys)
    assert files(film)["ch1.mp4"] != before["ch1.mp4"]  # the edited chapter's file is in place, unrecorded
    (film / "ch1.txt").write_text(text)
    run(make.render(film), capsys)
    assert files(film) == before


def _pic_entry(f: make.Folder, k: str, chapter: int, payload: bytes = b"pic") -> Path:
    work = f.begin_frames(k)
    (work / "pic.mp4").write_bytes(payload)
    return f.commit_frames(
        work,
        k,
        {
            "frames": 32,
            "seconds": 32 / frames.FPS,
            "keys": [],
            "chapter": chapter,
            "sentences": [{"text": "Hi.", "start": 0.6, "end": 1.0, "introduces": []}],
        },
    )


def _snd_entry(f: make.Folder, k: str, chapter: int) -> Path:
    work = f.begin_sound(k)
    (work / "sound.aac").write_bytes(b"aac")
    return f.commit_sound(work, k, {"chapter": chapter, "samples": 32 * frames.SAMPLES_PER_FRAME, "keys": 0})


def test_the_cache_keeps_what_is_used_and_the_newest_and_drops_a_killed_runs_work(tmp_path):
    from film import folder as folder_mod
    f = make.Folder(tmp_path / "film")  # entries 0 to 6 are chapter 1's, 7 chapter 2's
    entries = [_pic_entry(f, f"k{i}", 1 + (i == 7)) for i in range(8)]
    snd0 = _snd_entry(f, "s0", 1)
    abandoned, live = f.begin_frames("k9"), f.begin_frames("k10")
    f._release_work_lock(abandoned)  # simulate a killed run whose flock was released by the OS
    (f / "ch1.mp4").write_bytes(b"")
    f.made(1, folder_mod.ChapterRef(entries[0], snd0))
    for age, p in enumerate([*entries, live]):  # entries[0] the oldest; live work aged too, yet still locked
        os.utime(p, (1e9 + age, 1e9 + age))
    f.tidy(chapters=2)
    left = sorted(p.name for p in (f.cache / "frames").iterdir())
    # the one in use, chapter 1's three newest spare ones, chapter 2's one, and the locked live run's work
    assert left == sorted(e.name for e in [entries[0], *entries[4:8], live])
    f.discard_work(live)


def test_two_tidies_at_once_pass_over_what_the_other_removes(tmp_path):
    """Breaker 1's e15 in one process: two renders finishing together over many old entries."""
    import threading
    for _ in range(4):
        f = make.Folder(tmp_path / f"film{_}")
        for i in range(150):
            e = _pic_entry(f, f"k{i}", 1, b"x" * 200_000)
            # k0 must be evicted even when directory iteration breaks the other age ties.
            when = 1e9 - 1 if i == 0 else 1e9
            os.utime(e, (when, when))
        errors = []
        threads = [threading.Thread(target=_guard, args=(f, errors)) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert errors == [] and len(list((f.cache / "frames").iterdir())) == 3
        assert f.cached_frames("k0") is None  # one removed meanwhile is made again, not an error


def _guard(f, errors):
    try:
        f.tidy(chapters=1)
        f.cached_frames("k5")
    except Exception as e:  # noqa: BLE001 - what the test counts
        errors.append(e)


def test_render_of_one_chapter_makes_only_that_chapter(tmp_path, voice, quick, capsys):
    film = copy(tmp_path, "raft")
    run(make.render(film), capsys)
    before = files(film)
    edit(film / "ch3.txt", (film / "ch3.txt").read_text().splitlines()[1], "S A new sentence for chapter three.")
    out = run(make.render(film, 3), capsys).out.splitlines()
    assert out == [f"chapter {film / 'ch3.mp4'}"]
    assert [n for n in before if before[n] != files(film)[n]] == ["ch3.mp4"]


def png_size(path: Path) -> tuple[int, int]:
    return struct.unpack(">II", path.read_bytes()[16:24])


def test_a_sheet_has_one_numbered_tile_per_sentence(tmp_path, voice, monkeypatch, capsys):
    film = copy(tmp_path, "tcp")
    drawn, png = [], frames._png
    monkeypatch.setattr(frames, "_png", lambda svg, out: drawn.append(svg) or png(svg, out))
    make.sheet(film, None)
    out = capsys.readouterr().out.splitlines()
    n = sum(x.startswith("S ") for x in (film / "ch1.txt").read_text().splitlines())
    pages = -(-n // frames.SHEET)
    assert [x.split()[0] for x in out if not x.startswith(" ")] == ["sheet"] * pages
    assert out[0] == f"sheet {film / 'sheet-1.png'} sentences 1-{frames.SHEET}"
    assert sum(svg.count('viewBox="0 0 1920 1080">') - 1 for svg in drawn) == n  # each sheet's own viewBox, then its tiles
    labels = [int(x.split()[0]) for x in out if x.startswith("  ")]
    assert labels == list(range(1, n + 1))
    assert all(png_size(film / f"sheet-{p}.png") == (1920, 1080) for p in range(1, pages + 1))


def test_sheets_are_numbered_pages_say_where_chapters_begin_and_leave_no_old_page(tmp_path, voice, monkeypatch, capsys):
    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(svg[-200:].encode()))
    film = copy(tmp_path, "raft")
    with monkeypatch.context() as m:  # an earlier sheet of this film, in more pages
        m.setattr(frames, "SHEET", 4)
        make.sheet(film, tmp_path / "look.png")
    many = len(list(tmp_path.glob("look-*.png")))
    (tmp_path / f"look-{many - 1}.png").write_bytes(b"mine now")  # a page someone has since written over
    (tmp_path / f"look-{many + 1}.png").write_bytes(b"not a page")  # a file that only has a page's name
    capsys.readouterr()
    make.sheet(film, tmp_path / "look.png")
    out = capsys.readouterr().out.splitlines()
    pages = [x for x in out if x.startswith("sheet ")]
    n = len([x for x in out if x.startswith("  ")])
    assert len(pages) == -(-n // frames.SHEET) < many - 2
    left = sorted(p.name for p in tmp_path.glob("look*"))
    assert left == sorted([f"look-{k}.png" for k in range(1, len(pages) + 1)] + [f"look-{many - 1}.png", f"look-{many + 1}.png"])
    begins = [int(x.split()[0]) for x in out if "(chapter " in x]
    counts = [len(c.sentences) for c, _, _ in make.staged(film)]
    assert begins == [1 + sum(counts[:j]) for j in range(len(counts))]
    assert "  1 (chapter 1 begins) " in out[1]
    make.sheet(copy(tmp_path / "one", "hash"), None)  # one page is still page 1
    assert capsys.readouterr().out.splitlines()[0].startswith(f"sheet {tmp_path / 'one' / 'hash' / 'sheet-1.png'} ")


def test_still_at_a_second_is_the_frame_a_player_shows_then(tmp_path, voice, monkeypatch):
    film, asked = copy(tmp_path, "hash"), []
    monkeypatch.setattr(frames, "still", lambda tl, d, seconds, out: asked.append(round(seconds * stage.FPS)))
    for at in (2.0, 2.0 + 0.9 / stage.FPS, 2.0 + 0.4 / stage.FPS, 0.0):
        make.still(film, None, at, None)
    assert asked == [60, 60, 60, 0]  # the frame on screen from its own start until the next one's

def shown(svg: str) -> str:
    """The words of every <text> in a frame that can be seen (opacity above 0.2 through its ancestors)."""
    out = []

    def walk(e, op):
        op *= float(e.get("opacity", 1))
        if e.tag.endswith("text") and op > 0.2:
            out.append("".join(e.itertext()))
        for c in e:
            walk(c, op)
    walk(ET.fromstring(svg), 1.0)
    return "\n".join(out)


def stills(root: Path):
    """Every chapter of a film folder staged with the steady voice: (chapter, timeline, drawings)."""
    text, figs = (root / "plan.txt").read_text(), {p.stem: p.read_text() for p in sorted((root / "cast").glob("*.svg"))}
    plan = story.parse_plan(text, sum(x.startswith("H ") for x in text.splitlines()), figs)
    for n in range(1, len(plan.heads) + 1):
        ch = story.parse_chapter((root / f"ch{n}.txt").read_text(), plan, n)
        d = {m: legible._drawing((root / f"cast/{m}.txt").read_text(), plan.cast[m]) if m not in plan.screens
             else screens.drawing(plan.screens[m]) for m in story.named(ch) & set(plan.cast)}
        yield ch, stage.stage(ch, plan, d, [legible.speak(s) for s in ch.sentences], cast.look(plan)), d


@pytest.mark.parametrize("name", sorted(p.name for p in FIXTURES.iterdir() if (p / "plan.txt").exists()))
def test_a_still_is_the_picture_its_sentence_leaves_behind(name):
    left_behind(FIXTURES / name)


def test_a_value_on_a_sentences_last_word_is_in_its_still(tmp_path):
    film = copy(tmp_path, "hash")  # the breaker's case: "no" lands on "match", the sentence's last word
    edit(film / "ch1.txt", "S The lookup checks owl first. No match.\n", "S The lookup checks owl first, and owl is no match.\n")
    edit(film / "ch1.txt", "> finger.walking\n", "> card.key_word (missed) @match\n")
    left_behind(film)


def left_behind(root: Path):
    """Every value a sentence shows is in its still, every ring it lights is lit and no other, its own and
    its hosts' lights are on and the rest quiet, nobody a later sentence brings is there, whoever it moved
    rests where it went, and nothing is still on its way."""
    for ch, tl, d in stills(root):
        name = root.name
        first = {}
        for k, s in enumerate(ch.sentences):
            for c in s.changes:
                for a in stage._named(c):
                    first.setdefault(a, k)
        rests = {}
        for k, s in enumerate(ch.sentences):
            st, i = stage.still(tl, k)
            t, where = i / stage.FPS, f"{name} ch{ch.n} sentence {k + 1} ({s.text})"
            assert tl.sentences[k][1] - 1 / stage.FPS <= t < tl.seconds, where
            words_ = shown(stage.frame(st, d, i))
            stop = tl.sentences[k + 1][0] if k + 1 < len(tl.sentences) else tl.seconds
            film = [shown(stage.frame(tl, d, j)) for j in range(round(tl.sentences[k][0] * stage.FPS),
                                                                    round(stop * stage.FPS), 3)] if s.changes else []
            expected_rings: set[tuple[str, str]] = set()
            for c in s.changes:
                match c:
                    case Pose(value=value):
                        if value and any(max(value.split(), key=len) in f for f in film):
                            assert max(value.split(), key=len) in words_, f"{where}: {value!r} is not in its still"
                    case Light(who=who, part=part, value=value):
                        expected_rings.add((str(who), part))
                        if value and any(max(value.split(), key=len) in f for f in film):
                            assert max(value.split(), key=len) in words_, f"{where}: {value!r} is not in its still"
                    case Write(text=value):
                        if value and any(max(value.split(), key=len) in f for f in film):
                            assert max(value.split(), key=len) in words_, f"{where}: {value!r} is not in its still"
                    case Tint(colour=value):
                        if value and any(max(value.split(), key=len) in f for f in film):
                            assert max(value.split(), key=len) in words_, f"{where}: {value!r} is not in its still"
                    case Type(who=who, first=first_line, last=last_line):
                        code = next(a for a in st.tracks if a.id == str(who))
                        assert all(x <= i for r in range(first_line - 1, last_line) for x in code.typed[r]), \
                            f"{where}: {who} is typed only in part"
                    case Move(who=who, to=to):
                        match to:
                            case Home():
                                rests[str(who)] = ""
                            case Target():
                                rests[str(who)] = str(to)
                            case _ as never_to:
                                assert_never(never_to)
                    case Link() | Exit() | Mark() | Hold() | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram():
                        pass
                    case _ as never:
                        assert_never(never)
            rings = {(a.id, p) for a in st.tracks for s0, e, p, _ in a.points if s0 <= t < e}
            assert rings == expected_rings, where
            here = {a.id: a for a, _, op in stage.scene(st, t)}
            assert not [a for a in here if first.get(a, 0) > k], f"{where}: a later sentence's member is on stage"
            for a, dock in rests.items():
                if a in here:
                    assert bool(stage.docked(here[a], t)) == bool(dock), f"{where}: {a} is not where it went"
            for a in here.values():
                assert stage.place(a, t) == stage.place(a, t + 30), f"{where}: {a.id} is still moving"
            if fig := (ch.figures[s.beat] if ch.figures else ""):  # a figure's sentence: its changes there, landed
                mine = [e for e in st.events if e.sentence == k]
                assert all(e.sentence <= k for e in st.events if e.t0 <= t), f"{where}: a later sentence's change began"
                looks: list[tuple[PartName, ...]] = []
                for e in mine:
                    match e.direction:
                        case LightInDiagram(parts=parts):
                            looks.append(parts)
                        case Show() | Hide() | Dim() | Draw() | MoveInDiagram() | Tint() | Write():
                            assert e.t1 <= t + 1e-6, f"{where}: a change of its own has not landed"
                        case _ as never:
                            assert_never(never)
                tr = dict(st.tracks_of)[fig]
                assert figure.moment(dict(st.figures)[fig], tr, t).lit == (looks[-1] if looks else ()), f"{where}: look"
                assert max(o.alpha(t) for o in st.overlays if o.what == fig) == 1.0, f"{where}: the figure is not shown"
                continue  # the stage under it is veiled and changes nothing
            assert all(o.alpha(t) == 0 for o in getattr(st, "overlays", ())), f"{where}: a figure or card covers it"
            named = {x for c in s.changes for x in stage._named(c)}
            for a in here.values():
                if named and a.kind != "link":  # a sentence that changes nothing leaves the light as it was
                    lit = a.id in named or stage.docked(a, t).split(".")[0] in named
                    assert stage.light(a, t) == pytest.approx(1.0 if lit else tl.look.quiet), f"{where}: {a.id}'s light"


def test_a_still_is_drawn_from_the_stage(tmp_path, voice, monkeypatch, capsys):
    film = copy(tmp_path, "hash")
    monkeypatch.setattr(frames, "_frames_in", lambda v: pytest.fail("a still decoded the video"))
    make.still(film, 3, None, None)
    make.still(film, None, 2.0, tmp_path / "at.png")
    assert capsys.readouterr().out.splitlines() == [f"still {film / 'still.png'}", f"still {tmp_path / 'at.png'}"]
    assert png_size(film / "still.png") == png_size(tmp_path / "at.png") == (1920, 1080)
    for bad in ((99, None), (0, None), (None, 9999.0)):
        with pytest.raises(SystemExit, match="there is no"):
            make.still(film, *bad, None)


# The audience -------------------------------------------------------------------------------------

def prompts(monkeypatch, audience=None, folder=None) -> list[str]:
    got = []
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: got.append(prompt))
    if folder:
        monkeypatch.setattr(writers, "PROMPTS", folder)
    text = (FIXTURES / "raft" / "plan.txt").read_text()
    plan = story.parse_plan(text, 5)  # a point, like a redo's note, may say "{audience}" in so many words
    plan = dataclasses.replace(plan, heads=(dataclasses.replace(plan.heads[0], point=plan.heads[0].point + " {audience}"),
                                            *plan.heads[1:]))
    writers.plan("How does Raft elect a leader? {audience}", 5, audience=audience)
    for n in (1, 3):
        writers.chapter(plan, n, request="How does Raft elect a leader?", audience=audience)
    return got


def test_without_an_audience_the_prompts_are_as_before(monkeypatch, tmp_path):
    before = tmp_path / "prompts"
    before.mkdir()
    for p in writers.PROMPTS.glob("*.md"):  # the prompts as they were, before the audience had a place in them
        (before / p.name).write_text(p.read_text().replace("{audience}", ""))
    old = prompts(monkeypatch, folder=before)
    assert "{audience}" in old[0] and "{audience}" in old[1]
    for blank in (None, "", "   ", ".", " ?! "):  # a blank audience is no audience
        assert prompts(monkeypatch, blank) == old


def test_an_audience_goes_to_the_plan_writer_and_every_chapter_writer(monkeypatch):
    who = "Site reliability engineers who run etcd clusters every day"
    got = prompts(monkeypatch, who)
    assert len(got) == 3 and all(f"Who will watch: {who}. Use" in p for p in got)
    # the request's own and the point's own (in the plan and as the chapter's point), left as they were
    assert [p.count("{audience}") for p in got] == [1, 2, 1]
    assert f"Who will watch: Kids? Use" in prompts(monkeypatch, "  Kids? ")[0]


@pytest.mark.parametrize("who", ["{plan}", "{source}", "{request}", "{point} and {members}"])
def test_an_audience_is_filled_in_last_so_nothing_in_it_is_a_placeholder(monkeypatch, who):
    got = prompts(monkeypatch, who)
    assert all(f"Who will watch: {who}. Use" in p for p in got)


def test_make_keeps_the_request_and_the_source_and_redo_leaves_them(monkeypatch, tmp_path, capsys):
    Film(monkeypatch, tmp_path)
    film = tmp_path / "film"
    asked, source = "How do hash  collisions\twork? {plan}", "def find(table, key):\n    return table[hash(key) % 5]\n"
    run(make.make(asked, 1, film, source), capsys)
    assert (film / "request.txt").read_text() == asked + "\n" and (film / "source.txt").read_text() == source
    kept = {n: (film / n).read_bytes() for n in ("request.txt", "source.txt")}
    run(make.redo(film, 1, None), capsys)
    assert {n: (film / n).read_bytes() for n in kept} == kept
    run(make.make("hash collisions", 1, film), capsys)  # made again in that folder, with no source
    assert (film / "request.txt").read_text() == "hash collisions\n" and not (film / "source.txt").exists()


def test_render_checks_a_one_chapter_film_against_its_kept_request(tmp_path, voice, quick, capsys):
    film = copy(tmp_path, "hash")
    (film / "request.txt").write_text("How does a hash table handle collisions?\n")
    run(make.render(film), capsys)
    before = files(film)
    (film / "request.txt").write_text("How does a zebra crossing stop traffic?\n")  # the title still says hash tables
    with pytest.raises(SystemExit) as e:
        run(make.render(film), capsys)
    assert "zebra" in str(e.value) and "the narration, all of it, says" in str(e.value) and "first beat" not in str(e.value)
    assert files(film) == before and (film / "request.txt").read_text().startswith("How does a zebra")


def test_make_keeps_the_audience_and_redo_writes_for_it(monkeypatch, tmp_path, capsys):
    f = Film(monkeypatch, tmp_path)
    film = tmp_path / "film"
    run(make.make("hash collisions", 1, film, audience="Database engineers."), capsys)
    assert (film / "audience.txt").read_text() == "Database engineers.\n"
    assert f.audiences == [("plan", "Database engineers."), ("ch1", "Database engineers.")]
    run(make.redo(film, 1, None), capsys)
    assert f.audiences[-1] == ("ch1", "Database engineers.")
    run(make.make("hash collisions", 1, tmp_path / "plain"), capsys)
    assert f.audiences[-2:] == [("plan", None), ("ch1", None)] and not (tmp_path / "plain" / "audience.txt").exists()
    run(make.make("hash collisions", 1, film, audience="  "), capsys)  # made again in that folder, for nobody
    assert f.audiences[-2:] == [("plan", None), ("ch1", None)] and not (film / "audience.txt").exists()
    run(make.redo(film, 1, None), capsys)
    assert f.audiences[-1] == ("ch1", None)
    (film / "audience.txt").write_text(" .\n")
    run(make.redo(film, 1, None), capsys)
    assert f.audiences[-1] == ("ch1", None)


def test_make_takes_audience_on_the_command_line(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(make, "make", lambda *a, **k: seen.update(args=a, kw=k) or asyncio.sleep(0))
    monkeypatch.setattr(make.os, "_exit", lambda code: seen.setdefault("code", code))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)
    make.main(["make", "--request", "r", "--minutes", "1", "--out", str(tmp_path / "f"), "--audience", "Nurses."])
    assert seen == {"args": ("r", 1, tmp_path / "f", None, "Nurses.", None, None), "code": 0,  # last: no --ways, no --voice
                    "kw": {"qc": True, "qc_rounds": 0, "listen": False}}  # the command line runs QC once with 0 rewrite rounds; the function's own default is off


# A film with a figure and a card ------------------------------------------------------------------

# The procedure (skills/visually-explain/references/polish.md) -----------------------------------

POLISH = Path(make.__file__).parents[2] / "skills" / "visually-explain" / "references" / "polish.md"


def test_the_polishing_pass_climbs_against_a_frozen_card_and_a_judge_that_has_passed_the_users_picks():
    text = " ".join(POLISH.read_text().split())
    for must in ("film score sketch --save polish/baseline.json", "film score polished --against polish/baseline.json",
                 "--save polish/baseline.json --why", "--cut", "film judge pair", "film judge verdict",
                 "film judge add", "film judge score PICKS NAME", "--licence PICKS/NAME.licence.json",
                 "both orders", "licence", "polish/rounds.md", "not seen",
                 # how the field teaches it, and what a search may carry
                 "How the field teaches it", "only the public name of the concept",
                 "never anything from the user's source, request or material", "marked as from memory",
                 # when to stop: never on pairs waiting, never on votes, not before the readers
                 "Pairs waiting for the user never end the pass", "fresh readers have had at least one turn",
                 "every finding is cleared or answered",
                 # a pair sent to the user keeps its new version
                 "cp -r polished polish/rounds/K/film",
                 # the judge's answer stays with the judge until the user has picked
                 "never open the answer files yourself", "reach the user only after they have picked"):
        assert must in text, must
    # the card frozen before the first render; the field read before the notes; answers sealed before the user's
    # pick is added; the judge scored on those picks before the taste file absorbs them
    assert text.index("film score sketch --save") < text.index("film render")
    assert text.index("How the field teaches it") < text.index("One page of notes")
    assert text.index("film judge verdict") < text.index("film judge add") < text.index("film judge score PICKS NAME")
    assert text.index("film judge score PICKS NAME") < text.index("offer back one line for the taste file")
    assert "--round N" not in text  # a licence is earned across films, not one sitting


def test_every_command_in_the_polishing_procedure_takes_the_flags_it_is_written_with():
    spans = re.findall(r"`(film [^`]+)`", POLISH.read_text().replace("\n", " "))
    helps = {}
    for span in spans:
        words_ = span.split()
        sub = tuple(words_[1:3] if words_[1] == "judge" else words_[1:2])
        if sub not in helps:
            code, out, err = cli(*sub, "-h")
            assert code == 0, (span, err)
            helps[sub] = out
        for flag in (w.split("=")[0] for w in words_ if w.startswith("--")):
            assert re.search(rf"{re.escape(flag)}\b", helps[sub]), f"{span}: {flag} is not a flag of film {' '.join(sub)}"
    assert {("score",), ("render",), ("sheet",), ("still",), ("lint",),
            ("judge", "pair"), ("judge", "verdict"), ("judge", "add"), ("judge", "score")} <= set(helps)


def figure_film(tmp_path) -> Path:
    """Two chapters: the hash fixture's, on the stage alone, then test_figure's hashing film, which opens on a
    card and draws its middle on the invented `hashing` figure (tests/fixtures/figures/)."""
    import test_figure as TF
    film = copy(tmp_path, "hash")
    (film / "cast" / "hashing.svg").write_text(TF.SVG["hashing"])
    head = TF.HASH_PLAN.split("\nH 1 ", 1)[1].replace("| hash function, remainder |", "| remainder |")
    plan = (film / "plan.txt").read_text().replace(
        "\nH 1 ", "\nF hashing | a key's trip through the hash function into its slot\nH 1 ", 1)
    (film / "plan.txt").write_text(plan.rstrip("\n") + "\nH 2 " + head)
    (film / "ch2.txt").write_text(TF.HASH.replace("*hash function*", "hash function"))
    return film


def test_render_sheet_and_still_read_a_film_with_a_figure_and_a_card(tmp_path, voice, quick, monkeypatch, capsys):
    film = figure_film(tmp_path)
    run(make.render(film), capsys)
    m = json.loads((film / "film.json").read_text())
    assert len(m["chapters"]) == 2 and "Added up, those three make fifty." in [s["text"] for s in m["sentences"]], m
    out = run(make.render(film, 2), capsys).out.splitlines()
    assert out == [f"chapter {film / 'ch2.mp4'}"]
    drawn = []
    monkeypatch.setattr(frames, "_png", lambda svg, out: drawn.append(svg) or out.write_bytes(b"png"))
    make.sheet(film, None)
    n = len(m["sentences"])
    assert sum(svg.count('viewBox="0 0 1920 1080">') - 1 for svg in drawn) == n
    assert any(">add the letters<" in svg for svg in drawn)  # the figure itself, on its sentences' tiles
    make.still(film, n, None, None)
    assert "still" in capsys.readouterr().out


def test_a_refusal_from_a_figures_drawing_names_its_file_and_line(tmp_path):
    film = figure_film(tmp_path)
    svg = (film / "cast" / "hashing.svg").read_text().splitlines()
    k = next(k for k, x in enumerate(svg, 1) if 'id="title"' in x)
    svg[k - 1] = svg[k - 1].replace('id="title"', 'id="title" onclick="go()"')
    (film / "cast" / "hashing.svg").write_text("\n".join(svg) + "\n")
    code, out, err = cli("render", film)
    lines = err.strip().splitlines()
    assert code == 1 and lines[0].startswith(f"film: {film / 'cast' / 'hashing.svg'} line {k}: "), err
    assert lines[1].strip() == svg[k - 1].strip() and lines[-1] == "nothing was changed", err


def test_editing_only_a_figures_drawing_makes_again_the_chapter_that_shows_it_and_no_other(tmp_path, voice, quick, capsys):
    film = figure_film(tmp_path)
    run(make.render(film), capsys)
    before = files(film)
    edit(film / "cast" / "hashing.svg", ">add the letters<", ">add up the letters<")
    run(make.render(film), capsys)
    assert voice[-1:] != [] and [n for n in before if before[n] != files(film)[n]] == ["ch2.mp4", "film.mp4"]


def test_a_still_holds_for_a_figure_sentence_and_the_sentence_after_a_card(tmp_path):
    film = figure_film(tmp_path)
    left_behind(film)
    chs = list(stills(film))
    assert chs[1][0].cards and any(chs[1][0].figures)  # the second chapter has both


def test_lint_names_a_sentence_whose_change_the_film_finishes_in_the_next(tmp_path, voice, monkeypatch):
    """Breaker 2's two cases: closure's first sentence types seven lines and the film ends them in its second; the
    figure film's "the remainder is zero" writes the title on its last word and the 0 comes in the next sentence."""
    from film import lint

    def quick_voice(text):  # a fast talker, as the real voice is on closure's first sentence: 0.15 s a word
        ws = story.split_words(text)
        return np.full(int((0.1 + 0.15 * len(ws)) * words.RATE), 0.1, np.float32), \
            [(w, 0.05 + 0.15 * k, 0.05 + 0.15 * k + 0.12) for k, w in enumerate(ws)]

    monkeypatch.setattr(words, "_ask", quick_voice)
    film = copy(tmp_path, "closure")
    (_, tl, _), *_ = make.staged(film)
    st, i = stage.still(tl, 0)  # and its still shows the seven lines whole, though the film ends them later
    code = next(a for a in st.tracks if a.kind == "code")
    assert all(x <= i for r in code.typed[:7] for x in r)
    film_code = next(a for a in tl.tracks if a.kind == "code")
    assert max(film_code.typed[6]) / stage.FPS > tl.sentences[1][0]  # the breaker's case: the typing runs into sentence 2
    found = [f for f in lint.lint(film) if f["rule"] == "overrun"]
    assert found and found[0]["sentence"] == 1 and found[0]["who"] == "counter_code.type", found
    assert found[0]["fix"].startswith("type fewer lines")
    late = {k + 1 for k, r in enumerate(tl.rests[:-1]) if r[3][0] > tl.sentences[k + 1][0] + 0.5 / stage.FPS}
    assert {f["sentence"] for f in found} == late  # each and only those
    film = figure_film(tmp_path / "fig")
    found = [f for f in lint.lint(film) if f["rule"] == "overrun"]
    zero = next(n for n, s in enumerate((s for c, _, _ in make.staged(film) for s in c.sentences), 1)
                if s.text.endswith("the remainder is zero."))
    assert any(f["sentence"] == zero and f["who"] == "hashing.write" for f in found), found


def test_title_unused_plan_lines_and_whitespace_cut_off_when_effective_look_is_unchanged(tmp_path, voice, quick, monkeypatch, capsys):
    """Step 2: chapter keys hold only used plan lines, parsed chapter, and effective look (seed only for wobble/typing)."""
    film = copy(tmp_path, "raft")
    # Ensure a bar-form night look (wobble == 0) so we can verify title early cutoff in the same accent bucket
    plan_path = film / "plan.txt"
    plan_lines = plan_path.read_text().splitlines()
    plan_lines = ["L | precise, steady" if ln.startswith("L ") else ln for ln in plan_lines]
    plan_path.write_text("\n".join(plan_lines) + "\n")

    renders = []
    orig_render = frames.render
    monkeypatch.setattr(frames, "render", lambda tl, d, out: renders.append(out) or orig_render(tl, d, out))
    run(make.render(film), capsys)
    assert len(renders) == 5
    renders.clear()

    # Find another title that produces the exact same look colours (only look.seed differs)
    orig_plan = make.from_disk(make.Folder(film))[0]
    orig_look = cast.look(orig_plan)
    assert orig_look.wobble == 0
    new_title = next(
        f"{orig_plan.title} — draft {k}"
        for k in range(1, 200)
        if cast.look(dataclasses.replace(orig_plan, title=f"{orig_plan.title} — draft {k}")).colours == orig_look.colours
    )
    assert cast.look(dataclasses.replace(orig_plan, title=new_title)).seed != orig_look.seed

    # Edit T (same colours, different seed), R, X, and add trailing spaces on ch2.txt
    edited_lines = []
    for ln in plan_path.read_text().splitlines():
        if ln.startswith("T "):
            edited_lines.append(f"T {new_title}")
        elif ln.startswith("R "):
            edited_lines.append(ln + " (edited rule)")
        elif ln.startswith("X "):
            edited_lines.append(ln + " (edited example)")
        else:
            edited_lines.append(ln)
    plan_path.write_text("\n".join(edited_lines) + "\n")
    ch2_path = film / "ch2.txt"
    ch2_path.write_text("\n".join(ln + "   " if ln.startswith("S ") else ln for ln in ch2_path.read_text().splitlines()) + "\n\n")

    run(make.render(film), capsys)
    assert renders == []

    # effective_look keeps seed when wobble != 0 or when K typing is used
    closure_dir = copy(tmp_path, "closure")
    c_plan, c_chs, _ = make.from_disk(make.Folder(closure_dir))
    c_ch = c_chs[1][0]
    c_cast = sorted(story.named(c_ch) & set(c_plan.cast))
    c_look = cast.Look(colours=orig_look.colours, stroke=3.0, seed=42, wobble=0.0)
    assert "seed" in make.effective_look(c_look, c_ch, c_cast, c_plan)
    no_type_ch = dataclasses.replace(c_ch, sentences=tuple(
        dataclasses.replace(s, changes=tuple(c for c in s.changes if not make._is_type(c))) for s in c_ch.sentences
    ))
    assert "seed" not in make.effective_look(c_look, no_type_ch, c_cast, c_plan)
    wobbly_look = dataclasses.replace(c_look, wobble=0.5)
    assert "seed" in make.effective_look(wobbly_look, no_type_ch, c_cast, c_plan)


def test_window_sizes_cut_off_fitting_edits_and_rebuild_chapters_when_window_grows(tmp_path, voice, quick, monkeypatch, capsys):
    """Step 2: window sizes are computed from all chapters; chapter keys hold only `holds` of windows they show."""
    film = copy(tmp_path, "loan")
    # Turn loan into a 2-chapter film sharing W desk and W catalogue
    plan_text = (film / "plan.txt").read_text().rstrip("\n")
    plan_text += "\nH 2 Checking the same loan again. | | opens: the loan screen | closes: both agree\n"
    (film / "plan.txt").write_text(plan_text)
    ch1_text = (film / "ch1.txt").read_text()
    (film / "ch2.txt").write_text(ch1_text.replace("*barcode*", "barcode"))

    renders = []
    orig_render = frames.render
    monkeypatch.setattr(frames, "render", lambda tl, d, out: renders.append(out) or orig_render(tl, d, out))
    run(make.render(film), capsys)
    assert len(renders) == 2
    renders.clear()
    ch1_from_before = (film / ".cache" / "ch1.from").read_text()

    # Edit ch2 pointed value to another value that STILL fits inside desk.barcode -> ch1 must stay cached
    edit(film / "ch2.txt", "> desk.barcode (31234000567) @barcode", "> desk.barcode (31234000568) @barcode")
    run(make.render(film), capsys)
    assert len(renders) == 1
    assert (film / ".cache" / "ch1.from").read_text() == ch1_from_before
    renders.clear()

    # Edit ch2 pointed value to 40 wide chars that GROW desk.barcode -> BOTH ch1 and ch2 must rebuild
    edit(film / "ch2.txt", "> desk.barcode (31234000568) @barcode", "> desk.barcode (" + "W" * 40 + ") @barcode")
    run(make.render(film), capsys)
    assert len(renders) == 2
    assert (film / ".cache" / "ch1.from").read_text() != ch1_from_before


def test_visual_edits_keep_sound_cached_and_frames_and_audio_do_not_block_each_other(tmp_path, voice, quick, monkeypatch, capsys):
    """Step 4: pictures and sound are separate kept results; visual edits skip sound, and frames/audio run concurrently."""
    import threading

    film = copy(tmp_path, "raft")
    renders, encodes = [], []
    orig_render = frames.render
    orig_encode = frames.encode_audio
    monkeypatch.setattr(frames, "render", lambda tl, d, out: renders.append(out) or orig_render(tl, d, out))
    monkeypatch.setattr(frames, "encode_audio", lambda s, out: encodes.append(out) or orig_encode(s, out))

    run(make.render(film), capsys)
    assert len(renders) == 5 and len(encodes) == 5
    renders.clear()
    encodes.clear()

    # Pose edit in ch2: only ch2 frames rebuild; 0 audio encodes
    edit(film / "ch2.txt", "> s1.crown\n", "> s1.crown @leader\n")
    run(make.render(film), capsys)
    assert len(renders) == 1 and encodes == []
    renders.clear()

    # Look edit across whole film: all 5 frames rebuild; 0 audio encodes
    plan_path = film / "plan.txt"
    plan_lines = ["L paper | warm, calm" if ln.startswith("L ") else ln for ln in plan_path.read_text().splitlines()]
    plan_path.write_text("\n".join(plan_lines) + "\n")
    run(make.render(film), capsys)
    assert len(renders) == 5 and encodes == []

    # Concurrency proof: frames and audio overlap (neither waits for the other to finish)
    both_started = threading.Barrier(2, timeout=5.0)
    hash_film = copy(tmp_path, "hash")
    monkeypatch.setattr(frames, "render", lambda tl, d, out: (both_started.wait(), orig_render(tl, d, out)))
    monkeypatch.setattr(frames, "encode_audio", lambda s, out: (both_started.wait(), orig_encode(s, out)))
    run(make.render(hash_film), capsys)


def test_unchanged_film_keeps_bytes_inode_mtime_and_skips_join_waste(tmp_path, voice, quick, monkeypatch, capsys):
    """Step 5: .cache/chN.from and .cache/film.from skip unchanged joins (preserving bytes/inode/mtime)
    and never call ffprobe, _adts, or np.load when there are no key clicks."""
    film = copy(tmp_path, "raft")
    joins = []
    orig_join = frames.join

    def spy_join(pics, audio, out, frame_counts=None):
        joins.append((out.name, frame_counts))
        return orig_join(pics, audio, out)

    monkeypatch.setattr(frames, "join", spy_join)
    monkeypatch.setattr(frames, "_frames_in", lambda *a, **k: pytest.fail("ffprobe should not run"))
    monkeypatch.setattr(frames, "_adts", lambda *a, **k: pytest.fail("_adts extraction should not run"))
    orig_np_load = np.load

    def no_fx_load(path, *a, **k):
        if str(path).endswith("fx.npy"):
            pytest.fail("fx.npy should not load when there are no keys")
        return orig_np_load(path, *a, **k)

    monkeypatch.setattr(np, "load", no_fx_load)

    run(make.render(film), capsys)
    assert any(name == "film.mp4" and counts is not None and len(counts) == 5 for name, counts in joins)
    assert (film / ".cache" / "film.from").is_file()

    def snap():
        tracked = [*(f"ch{k}.mp4" for k in range(1, 6)), "film.mp4", "film.json", ".cache/film.from"]
        return {
            name: ((film / name).read_bytes(), (film / name).stat().st_ino, (film / name).stat().st_mtime_ns)
            for name in tracked
        }

    before = snap()
    joins.clear()

    # No-op render: nothing joins; bytes, inode, and mtime of every output stay untouched
    run(make.render(film), capsys)
    assert joins == []
    assert snap() == before

    # Editing only H 1's point text updates film.json without re-joining film.mp4 or any chN.mp4
    plan_path = film / "plan.txt"
    lines = plan_path.read_text().splitlines()
    h1_idx = next(i for i, ln in enumerate(lines) if ln.startswith("H 1 "))
    head, rest = lines[h1_idx].split(" | ", 1)
    lines[h1_idx] = f"{head} (renamed) | {rest}"
    plan_path.write_text("\n".join(lines) + "\n")
    run(make.render(film), capsys)
    assert joins == []
    after = snap()
    assert after["film.mp4"] == before["film.mp4"]
    assert all(after[f"ch{k}.mp4"] == before[f"ch{k}.mp4"] for k in range(1, 6))
    assert after["film.json"][0] != before["film.json"][0]
    assert "(renamed)" in json.loads((film / "film.json").read_text())["chapters"][0]["title"]


def test_times_jsonl_reports_cached_reasons_sentences_frame_ranges_and_waited_on(tmp_path, voice, quick, capsys):
    """Step 6: times.jsonl records cached/ran, invalidation reasons, spoken sentence indices, and drawn frame ranges;
    waited_on stays true; inspect outputs read-only per-frame SVG and sound digests."""
    film = copy(tmp_path, "raft")
    times = film / "times.jsonl"

    def new_records(since: int) -> tuple[list[dict], int]:
        lines = times.read_text().splitlines()
        return [json.loads(ln) for ln in lines[since:]], len(lines)

    # 0. Cold cache: inspect must refuse without speaking or writing .cache
    with pytest.raises(SystemExit) as cold_exc:
        make.inspect_film(film)
    assert cold_exc.value.code not in (0, None)
    assert not (film / ".cache").exists() and voice == []

    # 1. Clean render
    err1 = run(make.render(film), capsys).err.strip().splitlines()
    recs1, pos = new_records(0)
    by1 = {r["step"]: r for r in recs1}
    assert by1["ch2 speak"]["cached"] is False and by1["ch2 speak"]["sentences"]
    assert by1["ch2 frames"]["cached"] is False and len(by1["ch2 frames"]["frame_ranges"]) == 1
    assert by1["ch2 frames"]["frame_ranges"][0][0] == 0 and by1["ch2 frames"]["frame_ranges"][0][1] > 0
    assert by1["ch2 frames"]["reason"] == "missing"
    assert by1["film"]["cached"] is False and by1["film"]["reason"] == "missing"
    assert err1[-1].startswith("the film waited longest on ")

    # 2. No-op render: every non-glue step is cached=True with no work lists
    err2 = run(make.render(film), capsys).err.strip().splitlines()
    recs2, pos = new_records(pos)
    for r in recs2:
        if r["step"].endswith((" write", " cast")):
            continue
        assert r.get("cached") is True and r.get("reason") == "cached", r
        assert "sentences" not in r and "frame_ranges" not in r, r
    assert err2[-1].startswith("the film waited longest on nothing (cached):")

    # 3. One-sentence edit in ch2 sentence 0
    line = next(x for x in (film / "ch2.txt").read_text().splitlines() if x.startswith("S "))
    edit(film / "ch2.txt", line, line.rstrip(".") + ", again.")
    err3 = run(make.render(film), capsys).err.strip().splitlines()
    recs3, pos = new_records(pos)
    by3 = {r["step"]: r for r in recs3}
    assert by3["ch2 speak"]["cached"] is False and by3["ch2 speak"]["sentences"] == [0]
    assert by3["ch1 speak"]["cached"] is True and "sentences" not in by3["ch1 speak"]
    assert by3["ch2 frames"]["cached"] is False and "chapter" in by3["ch2 frames"]["reason"]
    assert by3["ch2 audio"]["cached"] is False and "spoken" in by3["ch2 audio"]["reason"]
    assert by3["ch1 frames"]["cached"] is True and by3["ch1 file"]["cached"] is True
    assert by3["film"]["cached"] is False and "chapters" in by3["film"]["reason"]
    assert err3[-1].startswith("the film waited longest on ") and "nothing (cached)" not in err3[-1]

    # 4. Pose edit in ch2: speak & audio cached, frames ran with reason="chapter changed"
    edit(film / "ch2.txt", "> s1.crown\n", "> s1.crown @leader\n")
    run(make.render(film), capsys)
    recs4, pos = new_records(pos)
    by4 = {r["step"]: r for r in recs4}
    assert by4["ch2 speak"]["cached"] is True
    assert by4["ch2 audio"]["cached"] is True
    assert by4["ch2 frames"]["cached"] is False and by4["ch2 frames"]["reason"] == "chapter changed"
    assert by4["ch2 file"]["cached"] is False and by4["ch2 file"]["reason"] == "frames changed"

    # 5. inspect outputs valid schema without mutating files
    before_files = {p.relative_to(film): p.read_bytes() for p in sorted(film.rglob("*")) if p.is_file()}
    make.inspect_film(film, only=2)
    insp = json.loads(capsys.readouterr().out)
    assert len(insp["chapters"]) == 1 and insp["chapters"][0]["chapter"] == 2
    assert len(insp["chapters"][0]["svg_hashes"]) == insp["chapters"][0]["frames"]
    assert len(insp["chapters"][0]["sound_sha256"]) == 64
    after_files = {p.relative_to(film): p.read_bytes() for p in sorted(film.rglob("*")) if p.is_file()}
    assert after_files == before_files


def _offline_render_script(film_dir: Path, delay_s: float = 0.0, stall_publish: str | None = None,
                           ready_file: Path | None = None) -> str:
    """Self-contained subprocess script running real make.render with deterministic fast synthetic voice."""
    return (
        "import asyncio, time, numpy as np\n"
        "from pathlib import Path\n"
        "from film import make, story, words\n"
        "from film.pictures import frames\n"
        "def fake_ask(text):\n"
        "    ws = story.split_words(text)\n"
        "    toks = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]\n"
        "    return np.full(int((0.1 + 0.25 * len(ws)) * words.RATE), 0.1, np.float32), toks\n"
        "words._ask = fake_ask\n"
        f"if {delay_s!r} > 0:\n"
        "    _orig_render = frames.render\n"
        "    def slow_render(tl, d, out):\n"
        f"        time.sleep({delay_s!r})\n"
        "        return _orig_render(tl, d, out)\n"
        "    frames.render = slow_render\n"
        f"if {stall_publish!r} is not None:\n"
        "    _orig_join = frames.join\n"
        "    def stall_join(pics, audio, out, frame_counts=None):\n"
        f"        if out.name == {stall_publish!r}:\n"
        "            out.write_bytes(b'PARTIAL-CORRUPT')\n"
        f"            Path({str(ready_file)!r}).write_text('ready')\n"
        "            time.sleep(60)\n"
        "        return _orig_join(pics, audio, out, frame_counts=frame_counts)\n"
        "    frames.join = stall_join\n"
        f"asyncio.run(make.render(Path({str(film_dir)!r})))\n"
    )


def test_sigkill_mid_render_leaves_nothing_mistaken_for_finished_and_rerun_recovers(tmp_path):
    """Brief 8 #10: SIGKILL synchronized with publication during a WARM rebuild (with previous finished records)
    clears .from before replacing ch1.mp4 / film.mp4 so reverting and rerunning recovers the exact clean film."""
    import signal
    import time

    inc_dir = copy(tmp_path / "inc", "hash")
    clean_dir = copy(tmp_path / "clean", "hash")
    pkg_root = str(Path(make.__file__).parents[2])
    env = {**os.environ, "PYTHONPATH": pkg_root}
    orig_ch1 = (inc_dir / "ch1.txt").read_text()

    # 1. Warm build to completion so previous finished records (.cache/ch1.from, .cache/film.from) exist
    r_warm = subprocess.run([sys.executable, "-c", _offline_render_script(inc_dir)], cwd=pkg_root, env=env,
                            capture_output=True, text=True, timeout=120)
    assert r_warm.returncode == 0, r_warm.stderr
    r_clean = subprocess.run([sys.executable, "-c", _offline_render_script(clean_dir)], cwd=pkg_root, env=env,
                             capture_output=True, text=True, timeout=120)
    assert r_clean.returncode == 0, r_clean.stderr

    # 2. Edit ch1, start warm rebuild, SIGKILL deterministically mid-publication of ch1.mp4, then revert and recover
    first_s = next(ln for ln in orig_ch1.splitlines() if ln.startswith("S "))
    for target, record_name in (("ch1.mp4", "ch1.from"), ("film.mp4", "film.from")):
        (inc_dir / "ch1.txt").write_text(orig_ch1.replace(first_s, first_s.rstrip(".") + ", edited.", 1))
        ready = tmp_path / f"ready_{target}"
        proc = subprocess.Popen(
            [sys.executable, "-c", _offline_render_script(inc_dir, stall_publish=target, ready_file=ready)],
            cwd=pkg_root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 120
            while not ready.exists():
                assert proc.poll() is None, proc.communicate()
                assert time.monotonic() < deadline, f"timed out waiting for {target} publication"
                time.sleep(0.02)
            # Record must be cleared BEFORE replacement so reverting back to orig_ch1 cannot trust the corrupt file
            assert (inc_dir / ".cache" / record_name).read_text() == ""
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=30)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=10)

        assert (inc_dir / target).read_bytes() == b"PARTIAL-CORRUPT"
        # Revert ch1.txt to original (same ref as the pre-kill finished record!) and rerun
        (inc_dir / "ch1.txt").write_text(orig_ch1)
        r_rec = subprocess.run([sys.executable, "-c", _offline_render_script(inc_dir)], cwd=pkg_root, env=env,
                               capture_output=True, text=True, timeout=120)
        assert r_rec.returncode == 0, r_rec.stderr
        for name in ("ch1.mp4", "film.mp4", "film.json"):
            assert (inc_dir / name).read_bytes() == (clean_dir / name).read_bytes(), (target, name)


def test_two_concurrent_renders_in_one_folder_both_succeed_with_right_film(tmp_path):
    """Step 7: two renders at once in one folder (with sfx.wav) both exit 0 and end with the exact clean film."""
    both_dir = copy(tmp_path / "both", "closure")
    clean_dir = copy(tmp_path / "clean", "closure")
    pkg_root = str(Path(make.__file__).parents[2])
    env = {**os.environ, "PYTHONPATH": pkg_root}

    script_both = _offline_render_script(both_dir)
    p1 = subprocess.Popen([sys.executable, "-c", script_both], cwd=pkg_root, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    p2 = subprocess.Popen([sys.executable, "-c", script_both], cwd=pkg_root, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    o1, e1 = p1.communicate(timeout=180)
    o2, e2 = p2.communicate(timeout=180)
    assert p1.returncode == 0, e1
    assert p2.returncode == 0, e2

    r_clean = subprocess.run([sys.executable, "-c", _offline_render_script(clean_dir)], cwd=pkg_root, env=env,
                             capture_output=True, text=True, timeout=180)
    assert r_clean.returncode == 0, r_clean.stderr
    for name in ("ch1.mp4", "film.mp4", "film.json", "sfx.wav"):
        assert (both_dir / name).read_bytes() == (clean_dir / name).read_bytes(), name


def test_picture_key_tracks_spoken_duration_and_stage_speech_helpers(tmp_path, voice, quick, monkeypatch, capsys):
    """Brief 8 #2: spoken_digest includes effective duration and picture keys track stage speech helpers/constants."""
    film = copy(tmp_path / "inc", "hash")
    clean = copy(tmp_path / "clean", "hash")
    run(make.render(film), capsys)

    # Change Spoken.seconds calculation: picture cache must miss and match a clean render's timeline
    monkeypatch.setattr(words.Spoken, "seconds", property(lambda self: len(self.samples) / words.RATE + 0.5))
    run(make.render(film), capsys)
    run(make.render(clean), capsys)
    assert (film / "film.json").read_bytes() == (clean / "film.json").read_bytes()
    assert (film / "ch1.mp4").read_bytes() == (clean / "ch1.mp4").read_bytes()
    monkeypatch.undo()

    # Picture key also tracks words.RATE and words.Spoken source without hashing unrelated words.py code
    f_obj = make.Folder(film)
    plan, chs, drawn = make.from_disk(f_obj)
    ch, _ = chs[1]
    got = {i: (drawn[i], f_obj.drawing(drawn[i], plan.cast[i])) for i in sorted(story.named(ch) & set(plan.cast))}
    spoken = [words.Spoken(np.zeros(2400, np.float32), (0.0,) * len(s.words), (0.1,) * len(s.words)) for s in ch.sentences]
    look = cast.look(plan)
    k1 = make._pic_input_digests(plan, 1, ch, got, spoken, look, {})[0]

    # Changing words.RATE (used by pictures/figure.py for card silence) changes the picture key even if spoken.seconds is pinned
    monkeypatch.setattr(words.Spoken, "seconds", property(lambda self: 0.1))
    k_pinned = make._pic_input_digests(plan, 1, ch, got, spoken, look, {})[0]
    monkeypatch.setattr(words, "RATE", words.RATE + 1000)
    k_rate = make._pic_input_digests(plan, 1, ch, got, spoken, look, {})[0]
    assert k_rate != k_pinned
    monkeypatch.undo()

    # Unrelated edits to words.py do not change the picture key
    monkeypatch.setattr(words, "LAG", words.LAG + 0.01)
    assert make._pic_input_digests(plan, 1, ch, got, spoken, look, {})[0] == k1


def test_drawing_digest_is_canonical_across_pythonhashseed(tmp_path):
    """Brief 8 #3: compiled drawing digest and picture key are identical under different PYTHONHASHSEEDs."""
    pkg_root = str(Path(make.__file__).parents[2])
    tcp2 = FIXTURES / "tcp2"
    probe = (
        "import json, hashlib, numpy as np\n"
        "from pathlib import Path\n"
        "from film import cast, make, story, words\n"
        "from film.pictures import frames, stage\n"
        f"root = Path({str(tcp2)!r})\n"
        "plan = make.Folder(root).plan()\n"
        "ch_text = (root / 'ch1.txt').read_text()\n"
        "ch = story.parse_chapter(ch_text, plan, 1, on_disk=True)\n"
        "used = sorted(story.named(ch) & set(plan.cast))\n"
        "got = {}\n"
        "for i in used:\n"
        "    txt = (root / f'cast/{i}.txt').read_text()\n"
        "    try:\n"
        "        d = cast.parse_drawing(txt, plan.cast[i])\n"
        "    except story.Refusal as r:\n"
        "        d = r.drawing\n"
        "    got[i] = (txt, d)\n"
        "spoken = [words.Spoken(np.zeros(2400, np.float32), (0.0,) * len(s.words), (0.1,) * len(s.words)) for s in ch.sentences]\n"
        "look = cast.look(plan)\n"
        "parts, digests = make._pic_input_digests(plan, 1, ch, got, spoken, look, {})\n"
        "drawings = {i: d for i, (_, d) in got.items()}\n"
        "tl = stage.stage(ch, plan, drawings, spoken, look)\n"
        "svg_h = hashlib.sha256(''.join(stage.frame(tl, drawings, i) for i in range(0, frames.frame_count(tl), 15)).encode()).hexdigest()\n"
        "print(json.dumps({'drawings': digests['drawings'], 'svg': svg_h}))\n"
    )
    results = []
    for seed in ("1", "2"):
        env = {**os.environ, "PYTHONPATH": pkg_root, "PYTHONHASHSEED": seed}
        r = subprocess.run([sys.executable, "-c", probe], cwd=pkg_root, env=env,
                           capture_output=True, text=True, check=True, timeout=60)
        results.append(json.loads(r.stdout))
    assert results[0]["svg"] == results[1]["svg"]
    assert results[0]["drawings"] == results[1]["drawings"]

    # Equal Drawing instances with reversed dict insertion order have identical canonical digests
    d1 = cast.Drawing(
        "m",
        (0.0, 0.0, 100.0, 100.0),
        {"": '<g data-part="a"/><g data-part="b"/>', "a": "<rect/>", "b": "<circle/>"},
        {"": (50.0, 50.0), "a": (10.0, 10.0), "b": (90.0, 90.0)},
        {"a": "", "b": ""},
        {"p1": {"a": cast.Shift(opacity=0.0), "b": cast.Shift(opacity=0.0)}, "p2": {}},
    )
    d2 = cast.Drawing(
        "m",
        (0.0, 0.0, 100.0, 100.0),
        {"b": "<circle/>", "a": "<rect/>", "": '<g data-part="a"/><g data-part="b"/>'},
        {"b": (90.0, 90.0), "a": (10.0, 10.0), "": (50.0, 50.0)},
        {"b": "", "a": ""},
        {"p2": {}, "p1": {"b": cast.Shift(opacity=0.0), "a": cast.Shift(opacity=0.0)}},
    )
    assert d1 == d2
    assert make.drawing_digest(d1) == make.drawing_digest(d2)


def test_window_geometry_cuts_off_40_W_to_40_M_across_chapters(tmp_path, voice, quick, monkeypatch, capsys):
    """Brief 8 #4: replacing 40 Ws with 40 Ms in ch2 produces identical desk geometry, so ch1 does not redraw."""
    loan_dir = FIXTURES / "loan"
    plan_text = (loan_dir / "plan.txt").read_text().rstrip("\n")
    plan_text += "\nH 2 Checking the same loan again. | | opens: the loan screen | closes: both agree\n"
    ch1_text = (loan_dir / "ch1.txt").read_text()
    ch2_base = ch1_text.replace("*barcode*", "barcode")
    ch2_w = ch2_base.replace("> desk.barcode (31234000567) @barcode", f"> desk.barcode ({'W' * 40}) @barcode")
    ch2_m = ch2_base.replace("> desk.barcode (31234000567) @barcode", f"> desk.barcode ({'M' * 40}) @barcode")

    film = tmp_path / "inc"
    film.mkdir()
    (film / "plan.txt").write_text(plan_text)
    (film / "ch1.txt").write_text(ch1_text)
    (film / "ch2.txt").write_text(ch2_w)

    rendered = []
    orig_render = frames.render

    def spy_render(tl, drawings, out):
        rendered.append(out)
        return orig_render(tl, drawings, out)

    monkeypatch.setattr(frames, "render", spy_render)
    run(make.render(film), capsys)
    assert len(rendered) == 2

    ch1_before = ((film / "ch1.mp4").read_bytes(), (film / "ch1.mp4").stat().st_ino, (film / "ch1.mp4").stat().st_mtime_ns)
    rendered.clear()

    # Change ch2's barcode from 40 Ws to 40 Ms (equal grown layout geometry for desk)
    (film / "ch2.txt").write_text(ch2_m)
    run(make.render(film), capsys)
    assert len(rendered) == 1  # only ch2 redraws; ch1 hits cache
    ch1_after = ((film / "ch1.mp4").read_bytes(), (film / "ch1.mp4").stat().st_ino, (film / "ch1.mp4").stat().st_mtime_ns)
    assert ch1_after == ch1_before

    # Verify incremental output matches a clean render byte for byte
    clean = tmp_path / "clean"
    clean.mkdir()
    (clean / "plan.txt").write_text(plan_text)
    (clean / "ch1.txt").write_text(ch1_text)
    (clean / "ch2.txt").write_text(ch2_m)
    run(make.render(clean), capsys)
    for name in ("ch1.mp4", "ch2.mp4", "film.mp4", "film.json"):
        assert (film / name).read_bytes() == (clean / name).read_bytes(), name


def test_inspect_is_strictly_readonly_applies_chapter_first_and_refuses_unbuilt(tmp_path, voice, quick, monkeypatch, capsys):
    """Brief 8 #9: inspect never speaks, compiles drawings, writes files, or calls paid APIs;
    applies --chapter first; exits non-zero with plain message when film is not built for current text."""
    # 1. Cold folder (never rendered): must refuse without writing .cache or calling voice/cast
    cold = copy(tmp_path / "cold", "raft")
    cold_before = {p.relative_to(cold): p.read_bytes() for p in sorted(cold.rglob("*")) if p.is_file()}
    with monkeypatch.context() as m:
        m.setattr(words, "_ask", lambda *a, **k: pytest.fail("inspect must never speak"))
        m.setattr(words, "_eleven_post", lambda *a, **k: pytest.fail("inspect must never call ElevenLabs"))
        m.setattr(cast, "parse_drawing", lambda *a, **k: pytest.fail("inspect must never compile drawings"))
        with pytest.raises(SystemExit) as exc:
            make.inspect_film(cold)
        assert exc.value.code not in (0, None)
        with pytest.raises(SystemExit) as exc2:
            make.inspect_film(cold, only=99)
        assert "1 to 5" in str(exc2.value.code)
    assert not (cold / ".cache").exists()
    cold_after = {p.relative_to(cold): p.read_bytes() for p in sorted(cold.rglob("*")) if p.is_file()}
    assert cold_after == cold_before

    # 2. Build film, then edit chapter 2's sentence to an uncached text
    warm = copy(tmp_path / "warm", "raft")
    run(make.render(warm), capsys)
    line = next(x for x in (warm / "ch2.txt").read_text().splitlines() if x.startswith("S "))
    edit(warm / "ch2.txt", line, line.rstrip(".") + ", unbuilt.")
    warm_before = {p.relative_to(warm): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(warm.rglob("*")) if p.is_file()}

    with monkeypatch.context() as m:
        m.setattr(words, "_ask", lambda *a, **k: pytest.fail("inspect must never speak"))
        m.setattr(words, "_eleven_post", lambda *a, **k: pytest.fail("inspect must never call ElevenLabs"))
        m.setattr(cast, "parse_drawing", lambda *a, **k: pytest.fail("inspect must never compile drawings"))
        # --chapter 1 is applied first: chapter 1 is built and succeeds without touching chapter 2
        make.inspect_film(warm, only=1)
        data = json.loads(capsys.readouterr().out)
        assert len(data["chapters"]) == 1 and data["chapters"][0]["chapter"] == 1
        # --chapter 2 and whole-film inspect must refuse plainly
        with pytest.raises(SystemExit) as exc3:
            make.inspect_film(warm, only=2)
        assert "speech" in str(exc3.value.code).lower() or "missing" in str(exc3.value.code).lower()
        with pytest.raises(SystemExit):
            make.inspect_film(warm)

    warm_after = {p.relative_to(warm): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(warm.rglob("*")) if p.is_file()}
    assert warm_after == warm_before

    # 3. Pose-only edit in chapter 2 (speech & drawings still cached, but ch2 not rebuilt): must refuse
    pose_film = copy(tmp_path / "pose", "raft")
    run(make.render(pose_film), capsys)
    edit(pose_film / "ch2.txt", "> s1.crown\n", "> s1.crown @leader\n")
    with monkeypatch.context() as m:
        m.setattr(words, "_ask", lambda *a, **k: pytest.fail("inspect must never speak"))
        with pytest.raises(SystemExit) as exc4:
            make.inspect_film(pose_film, only=2)
        assert "not built" in str(exc4.value.code).lower()


@pytest.mark.slow
@pytest.mark.parametrize("fixture_name", ["five-chapter", "five-chapter-screen"])
def test_kept_speech_svg_and_sound_digests_match(fixture_name, tmp_path, monkeypatch, capsys):
    """Every frame's SVG hash and every sound.track sample/effects digest on the public five-chapter
    fixtures match the pinned digests rendered from their kept 16-bit local speech (`kokoro_cache/`).
    These digests come from the kept 16-bit speech and therefore do not equal earlier commit f7243bb's
    fresh-synthesis digests (fresh synthesis can round a duration on a half-step boundary differently
    across CPUs). The voice pool is made unreachable so a missing or stale kept file fails instead of
    falling back to synthesis."""
    pinned = json.loads((FIXTURES / "kept_speech_digests.json").read_text())["films"][fixture_name]
    src = Path(__file__).parents[1] / "incremental" / "fixtures" / fixture_name
    assert (src / words.LOCAL_CACHE).is_dir(), f"missing kept speech folder {src / words.LOCAL_CACHE}"
    film = tmp_path / fixture_name
    shutil.copytree(
        src,
        film,
        ignore=shutil.ignore_patterns(
            ".cache", "*.mp4", "film.json", "sfx.wav", "times.jsonl"
        ),
    )

    # Every unique sentence of the fixture must have a kept file in kokoro_cache/ (no missing or orphan files)
    _, chapters, _ = make.from_disk(make.Folder(film), compile_drawings=False)
    unique_sents = {s.text for ch, _ in chapters.values() for s in ch.sentences}
    kept_files = sorted((film / words.LOCAL_CACHE).glob("*.xz"))
    assert unique_sents
    assert len(kept_files) == len(unique_sents)
    assert {p.name for p in kept_files} == {f"{words.local_cache_key(t)}.xz" for t in unique_sents}

    # Make the voice pool unreachable: every sentence must come from kept speech, never fresh synthesis
    def _no_synth(*_a, **_k):
        pytest.fail("digest test must read kept speech, never synthesise")

    monkeypatch.setattr(words, "_ask", _no_synth)
    monkeypatch.setattr(words, "_connect", _no_synth)
    monkeypatch.setattr(words, "start", _no_synth)

    # Stub only video/audio muxing; run REAL kept speech, REAL drawings, REAL stage, REAL frame SVGs, REAL sound.track
    monkeypatch.setattr(frames, "render", lambda tl, d, out: out.write_bytes(b"pic"))
    monkeypatch.setattr(frames, "encode_audio", lambda s, out, cuts=None: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out, frame_counts=None: out.write_bytes(b"mp4"))
    run(make.render(film), capsys)
    capsys.readouterr()

    make.inspect_film(film)
    got = json.loads(capsys.readouterr().out)["chapters"]
    assert [c["chapter"] for c in got] == list(range(1, 6))
    assert [c["chapter"] for c in pinned] == list(range(1, 6))
    assert all(
        c["frames"] > 0
        and len(c["svg_hashes"]) == c["frames"]
        and c["sound_samples"] > 0
        for c in got
    )
    summary = [
        {
            "chapter": c["chapter"],
            "frames": c["frames"],
            "svg_hashes_sha256": hashlib.sha256("\n".join(c["svg_hashes"]).encode()).hexdigest(),
            "sound_samples": c["sound_samples"],
            "sound_sha256": c["sound_sha256"],
            "fx_sha256": c["fx_sha256"],
        }
        for c in got
    ]
    assert summary == pinned


# ---------------------------------------------------------------------------
# Brief P1: scoped notes (`film redo --sentence` / `--film-sentence`)
# ---------------------------------------------------------------------------


def _scoped_env(monkeypatch: pytest.MonkeyPatch):
    """Stand-in writer (`Fake` from test_writers), deterministic local voice going through
    `.cache/voice/`, and piece-cached frame hashing (real `frames.piece_ranges`, real `stage.frame`,
    real `frames._piece_key`, and real `.cache/segments/` without invoking film-raster or ffmpeg)."""
    from test_writers import Fake

    asked: list[str] = []

    def ask_voice(text: str):
        asked.append(text)
        ws = story.split_words(text)
        tokens = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
        return np.full(int((0.1 + 0.25 * len(ws)) * words.RATE), 0.1, np.float32), tokens

    monkeypatch.setattr(words, "_ask", ask_voice)
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(make, "warm", lambda *a, **k: None)

    scripts: list[tuple[list[str], float]] = []
    started: list[Fake] = []

    def fake_start(model: str) -> Fake:
        answers, delay = scripts.pop(0) if scripts else ([], 0.0)
        proc = Fake(answers, delay)
        started.append(proc)
        return proc

    monkeypatch.setattr(writers, "start", fake_start)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})

    async def skip_unused_drawing(*_a, **_k):
        return "", None

    monkeypatch.setattr(make, "drawing", skip_unused_drawing)

    def fast_render_pieces(tl, drawings, cache_dir, env_key, frame=stage.frame, *, referenced=None):
        body, tail = frames.piece_ranges(tl)
        cache_dir.mkdir(parents=True, exist_ok=True)
        items = list(body) + ([tail] if tail is not None else [])
        piece_keys: list[str] = []
        rendered_ranges: list[tuple[int, int]] = []
        seen_miss: set[str] = set()
        for lo, hi in items:
            svgs = [frame(tl, drawings, i) for i in range(lo, hi)]
            pk = frames._piece_key(env_key, svgs)
            piece_keys.append(pk)
            if not frames.piece_valid(cache_dir, pk, expected_frames=hi - lo) and pk not in seen_miss:
                seen_miss.add(pk)
                tmp = cache_dir / f".test.{pk}.tmp"
                tmp.write_bytes(pk.encode())
                frames._publish_piece(tmp, cache_dir / f"{pk}.h264", hi - lo)
                rendered_ranges.append((lo, hi))
        return piece_keys, sorted(rendered_ranges)

    def fast_join(chapters, audio, out, frame_counts=None):
        buf = bytearray()
        for ch_src in chapters:
            for p in (ch_src if isinstance(ch_src, (list, tuple)) else [ch_src]):
                buf.extend(Path(p).read_bytes())
        for a in audio:
            buf.extend(Path(a).read_bytes())
        out.write_bytes(bytes(buf))

    monkeypatch.setattr(frames, "render_pieces", fast_render_pieces)
    monkeypatch.setattr(
        sound,
        "track",
        lambda tl, spoken: (
            np.zeros(frames.frame_count(tl) * frames.SAMPLES_PER_FRAME, np.float32),
            np.zeros(frames.frame_count(tl) * frames.SAMPLES_PER_FRAME, np.float32),
        ),
    )
    monkeypatch.setattr(
        frames,
        "encode_audio",
        lambda s, out, cuts=None: out.write_bytes(hashlib.sha256(s.tobytes()).digest()),
    )
    monkeypatch.setattr(frames, "join", fast_join)
    return asked, scripts, started


_RAFT_CH2_GOOD_S3_S4 = (
    "S Only the regular heartbeat reaches a follower.\n"
    "> heartbeat.line_to_s2 @heartbeat\n"
    "> heartbeat.line_to_s3 @heartbeat\n"
    "S When heartbeats stop, silence warns the follower.\n"
    "> heartbeat.stopped @silence"
)


def test_scoped_redo_sentences_3_4_reuses_speech_and_unchanged_beat(tmp_path, monkeypatch, capsys):
    """Scoped redo of sentences 3-4 of a three-beat chapter (`raft/ch2.txt`): every line outside
    sentences 3-4 stays byte-equal, untouched sentences reuse exact speech cache files/bytes,
    unchanged beat 2 is reported reused, and polish.jsonl + attempts.jsonl record the run."""
    asked, scripts, started = _scoped_env(monkeypatch)
    film = copy(tmp_path, "raft")
    run(make.render(film), capsys)

    orig_text = (film / "ch2.txt").read_text()
    orig_lines = orig_text.splitlines(keepends=True)
    orig_blocks = writers.parse_sentence_blocks(orig_text)
    assert len({b.beat for b in orig_blocks}) == 3  # three-beat chapter
    voice_before = {p.name: p.read_bytes() for p in sorted((film / ".cache" / "voice").glob("*.npz"))}
    assert voice_before

    # Seed a QC report on sentence 3 so the prompt carries QC's last words about it.
    (film / "qc.jsonl").write_text(
        json.dumps({
            "chapter": 2,
            "round": 1,
            "checker": "qc",
            "seconds": 1.0,
            "faults": [{
                "chapter": 2,
                "sentence": 3,
                "time": 5.0,
                "category": "mistimed",
                "sure": True,
                "what": "heartbeat cue reads abruptly",
                "note": "Clarify that the heartbeat is all a follower hears.",
            }],
            "clean": [1, 2],
            "notes_sent": [],
            "kept": True,
            "error": None,
        }) + "\n",
        encoding="utf-8",
    )

    asked.clear()
    scripts.append(([_RAFT_CH2_GOOD_S3_S4], 0.0))
    res = asyncio.run(make.redo_sentences(film, 2, (3, 4), "Make sentences 3 and 4 crisper.", qc=False))
    out_lines = capsys.readouterr().out.splitlines()

    assert res.kept is True
    assert res.changed is True
    assert res.refusals == ()
    assert res.seconds >= 0.0
    assert len(started) == 1
    assert "heartbeat cue reads abruptly" in started[0].prompts[0]

    # Every line outside sentences 3-4 is byte-equal.
    after_text = (film / "ch2.txt").read_text()
    after_lines = after_text.splitlines(keepends=True)
    lo, hi = orig_blocks[2].start_line, orig_blocks[3].end_line
    assert after_lines[:lo] == orig_lines[:lo]
    assert after_lines[lo + 5:] == orig_lines[hi:]
    assert "Only the regular heartbeat reaches a follower." in after_text
    assert "When heartbeats stop, silence warns the follower." in after_text

    # Only the two changed sentences were spoken again; every prior speech cache file kept its exact bytes.
    assert sorted(asked) == sorted([
        "Only the regular heartbeat reaches a follower.",
        "When heartbeats stop, silence warns the follower.",
    ])
    for name, raw in voice_before.items():
        assert (film / ".cache" / "voice" / name).read_bytes() == raw

    # Beat 1 changed (sentences 3-4), beat 2 (unchanged) is reported reused.
    assert "beat 1: changed (sentences 3-4)" in out_lines
    assert "beat 2: unchanged, reused" in out_lines
    assert any(line.startswith("beat 3: unchanged") for line in out_lines)

    # polish.jsonl and attempts.jsonl recorded the scoped redo.
    polish_rows = [json.loads(x) for x in (film / "polish.jsonl").read_text().splitlines() if x.strip()]
    assert len(polish_rows) == 1
    p_row = polish_rows[0]
    assert p_row["chapter"] == 2
    assert p_row["sentences"] == [3, 4]
    assert p_row["note"] == "Make sentences 3 and 4 crisper."
    assert p_row["kept"] is True
    assert p_row["refusals_met"] == []
    assert p_row["standing"] == []
    assert "refusals" not in p_row
    assert p_row["sha256_before"] == hashlib.sha256(orig_text.encode("utf-8")).hexdigest()
    assert p_row["sha256_after"] == hashlib.sha256(after_text.encode("utf-8")).hexdigest()
    assert p_row["sha256_before"] != p_row["sha256_after"]
    assert any(b["beat"] == 2 and b["status"] == "reused" for b in p_row["beats"])

    attempt_rows = [json.loads(x) for x in (film / "attempts.jsonl").read_text().splitlines() if x.strip()]
    assert len(attempt_rows) == 1
    assert attempt_rows[0]["scope"] == "sentences 3-4"
    assert attempt_rows[0]["accepted"] is True and attempt_rows[0]["taken"] is True


def test_scoped_redo_refused_first_answer_is_repaired_and_still_scoped(tmp_path, monkeypatch, capsys):
    """A refused first answer goes back to the same writer in a still-scoped repair turn,
    and every line outside sentences 3-4 stays byte-equal after repair."""
    _, scripts, started = _scoped_env(monkeypatch)
    film = copy(tmp_path, "raft")
    run(make.render(film), capsys)

    orig_text = (film / "ch2.txt").read_text()
    orig_lines = orig_text.splitlines(keepends=True)
    orig_blocks = writers.parse_sentence_blocks(orig_text)

    bad_first = (
        "S Only the regular heartbeat reaches a follower.\n"
        "> heartbeat.nonexistent_pose @heartbeat\n"
        "S When heartbeats stop, silence warns the follower.\n"
        "> heartbeat.stopped @silence"
    )
    scripts.append(([bad_first, _RAFT_CH2_GOOD_S3_S4], 0.0))

    res = asyncio.run(make.redo_sentences(film, 2, (3, 4), "Tighten sentences 3 and 4.", qc=False))
    capsys.readouterr()

    assert res.kept is True
    assert res.changed is True
    assert any(r.id == "unknown_pose" for r in res.refusals)
    assert len(started) == 1
    assert len(started[0].prompts) == 2
    assert "nonexistent_pose" in started[0].prompts[1]
    assert "sentences 3-4" in started[0].prompts[1]

    after_lines = (film / "ch2.txt").read_text().splitlines(keepends=True)
    lo, hi = orig_blocks[2].start_line, orig_blocks[3].end_line
    assert after_lines[:lo] == orig_lines[:lo]
    assert after_lines[lo + 5:] == orig_lines[hi:]

    attempt_rows = [json.loads(x) for x in (film / "attempts.jsonl").read_text().splitlines() if x.strip()]
    assert len(attempt_rows) == 2
    assert attempt_rows[0]["repair"] is False and attempt_rows[0]["accepted"] is False
    assert attempt_rows[1]["repair"] is True and attempt_rows[1]["accepted"] is True
    assert all(r["scope"] == "sentences 3-4" for r in attempt_rows)


def test_scoped_redo_cannot_and_runout_leave_folder_unchanged_and_exit_nonzero(tmp_path, monkeypatch, capsys):
    """Both `CANNOT:` and exhausted repairs/writers leave `chN.txt`, audio, and video byte-equal,
    record scoped rows in `attempts.jsonl`, and exit non-zero with the one required line."""
    _, scripts, _ = _scoped_env(monkeypatch)
    film = copy(tmp_path, "raft")
    run(make.render(film), capsys)

    before_ch = (film / "ch2.txt").read_bytes()
    before_files = files(film)
    before_sound = {
        p.relative_to(film): p.read_bytes()
        for p in sorted((film / ".cache" / "sound").rglob("*"))
        if p.is_file()
    }

    # 1. CANNOT: response
    scripts.append((["CANNOT: this note needs a new beat"], 0.0))
    with pytest.raises(SystemExit) as exc:
        run(make.redo(film, 2, "Add a whole new beat.", sentence="3-4", qc=False), capsys)
    assert str(exc.value) == "film: the note cannot be met inside sentences 3-4: this note needs a new beat"
    assert (film / "ch2.txt").read_bytes() == before_ch
    assert files(film) == before_files
    after_sound = {
        p.relative_to(film): p.read_bytes()
        for p in sorted((film / ".cache" / "sound").rglob("*"))
        if p.is_file()
    }
    assert after_sound == before_sound

    attempt_rows = [json.loads(x) for x in (film / "attempts.jsonl").read_text().splitlines() if x.strip()]
    assert len(attempt_rows) == 1
    assert attempt_rows[0]["scope"] == "sentences 3-4"
    assert attempt_rows[0]["accepted"] is False

    # 2. Run-out across all writers and repair turns
    monkeypatch.setattr(make, "WRITERS", 2)
    bad = (
        "S Only the regular heartbeat reaches a follower.\n"
        "> heartbeat.bad_pose @heartbeat\n"
        "S When heartbeats stop, silence warns the follower.\n"
        "> heartbeat.stopped @silence"
    )
    scripts.append(([bad, bad], 0.0))
    scripts.append(([bad, bad], 0.0))
    with pytest.raises(SystemExit) as exc2:
        run(make.redo(film, 2, "Tighten sentences 3 and 4.", sentence="3-4", qc=False), capsys)
    msg2 = str(exc2.value)
    assert msg2.startswith("film: the note cannot be met inside sentences 3-4: ")
    assert "\n" not in msg2
    assert (film / "ch2.txt").read_bytes() == before_ch
    assert files(film) == before_files
    after_sound2 = {
        p.relative_to(film): p.read_bytes()
        for p in sorted((film / ".cache" / "sound").rglob("*"))
        if p.is_file()
    }
    assert after_sound2 == before_sound

    attempt_rows2 = [json.loads(x) for x in (film / "attempts.jsonl").read_text().splitlines() if x.strip()]
    assert len(attempt_rows2) == 5  # 1 from CANNOT + 2 writers * 2 turns
    assert all(r["scope"] == "sentences 3-4" for r in attempt_rows2)

    polish_rows = [json.loads(x) for x in (film / "polish.jsonl").read_text().splitlines() if x.strip()]
    assert len(polish_rows) == 2
    assert polish_rows[0]["kept"] is False and polish_rows[0]["refusals_met"] == [] and polish_rows[0]["standing"] == []
    assert "refusals" not in polish_rows[0]
    assert polish_rows[1]["kept"] is False and "refusals" not in polish_rows[1]
    assert any(r["id"] == "unknown_pose" for r in polish_rows[1]["refusals_met"])
    assert len(polish_rows[1]["standing"]) == 1 and polish_rows[1]["standing"][0]["id"] == "unknown_pose"


def test_scoped_answer_refuses_b_line_outside_sentence_and_outside_refusal(tmp_path, monkeypatch, capsys):
    """An answer that tries to add/change a B line or T line or answer another sentence is refused,
    and a refusal pointing at an untouched outside sentence that was not there before counts as
    cannot be met inside its sentences."""
    _, scripts, _ = _scoped_env(monkeypatch)
    film = copy(tmp_path, "raft")
    run(make.render(film), capsys)
    ch2 = (film / "ch2.txt").read_text()

    # Refuses B line
    with pytest.raises(story.Refusal) as r_b:
        writers.splice_sentences(ch2, 3, 4, "B A new beat.\n" + _RAFT_CH2_GOOD_S3_S4)
    assert r_b.value.id == "misplaced_line" and "B lines" in r_b.value.reason

    # Refuses T title card line
    with pytest.raises(story.Refusal) as r_t:
        writers.splice_sentences(ch2, 3, 4, "T A title card\n" + _RAFT_CH2_GOOD_S3_S4)
    assert r_t.value.id == "misplaced_line"

    # Refuses repeating an untouched outside sentence (sentence 2)
    ans_outside = (
        "S A follower can't see its leader.\n"
        "> s1.crown\n"
        "S When heartbeats stop, silence warns the follower.\n"
        "> heartbeat.stopped @silence"
    )
    with pytest.raises(story.Refusal) as r_out:
        writers.splice_sentences(ch2, 3, 4, ans_outside)
    assert r_out.value.id == "misplaced_line" and "sentence 2" in r_out.value.reason

    # Refuses bracketed outside sentence number
    with pytest.raises(story.Refusal) as r_br:
        writers.splice_sentences(ch2, 3, 4, "[5] S Each heartbeat resets the timer.\n> heartbeat.beating")
    assert r_br.value.id == "misplaced_line" and "sentence 5" in r_br.value.reason

    # A new refusal on sentence 7 (outside sentences 5-6: two `> hold` in a row -> `frozen` on s7)
    # counts as "cannot be met inside sentences 5-6" and leaves ch2.txt byte-equal.
    before_ch = (film / "ch2.txt").read_bytes()
    causes_s7_frozen = (
        "S Each heartbeat resets the timer.\n"
        "> heartbeat.beating @resets\n"
        "> s2.timer_dial (reset)\n"
        "S The length is random, somewhere from 150 to 300 milliseconds.\n"
        "> hold"
    )
    scripts.append(([causes_s7_frozen], 0.0))
    with pytest.raises(SystemExit) as exc:
        run(make.redo(film, 2, "Hold on sentence 6.", sentence="5-6", qc=False), capsys)
    assert str(exc.value).startswith("film: the note cannot be met inside sentences 5-6: ")
    assert (film / "ch2.txt").read_bytes() == before_ch


def test_film_sentence_maps_to_chapter_and_local_numbers(tmp_path, monkeypatch, capsys):
    """`--film-sentence` maps film-wide 1-based sentence numbers to the right chapter and local
    numbers (without needing `--chapter`), rejects cross-chapter ranges, and edits only that chapter."""
    _, scripts, started = _scoped_env(monkeypatch)
    film = copy(tmp_path, "raft")
    run(make.render(film), capsys)

    # raft ch1 has 19 sentences (1..19); ch2 starts at film sentence 20, so 22-23 -> ch2 s3-4.
    assert make.resolve_sentence_scope(film, film_sentence="1-2") == (1, (1, 2))
    assert make.resolve_sentence_scope(film, film_sentence="22-23") == (2, (3, 4))
    assert make.resolve_sentence_scope(film, film_sentence="22") == (2, (3, 3))

    with pytest.raises(SystemExit, match="spans chapters 1 and 2"):
        make.resolve_sentence_scope(film, film_sentence="19-20")
    with pytest.raises(SystemExit, match="in chapter 2, not chapter 1"):
        make.resolve_sentence_scope(film, chapter=1, film_sentence="22-23")

    ch1_before = (film / "ch1.txt").read_bytes()
    orig_ch2 = (film / "ch2.txt").read_text()
    orig_lines = orig_ch2.splitlines(keepends=True)
    orig_blocks = writers.parse_sentence_blocks(orig_ch2)

    scripts.append(([_RAFT_CH2_GOOD_S3_S4], 0.0))
    run(make.redo(film, None, "Clarify sentences 3 and 4.", film_sentence="22-23", qc=False), capsys)

    assert (film / "ch1.txt").read_bytes() == ch1_before
    assert "sentences 3-4 of chapter 2" in started[0].prompts[0]
    after_lines = (film / "ch2.txt").read_text().splitlines(keepends=True)
    lo, hi = orig_blocks[2].start_line, orig_blocks[3].end_line
    assert after_lines[:lo] == orig_lines[:lo]
    assert after_lines[lo + 5:] == orig_lines[hi:]


# --- Brief P4 Part B: QC scoped rewrite rounds ---------------------------------------------------

_HASH_LOST_CH1_GOOD_S2 = (
    "S Scanning checks entries one by one, and that grows painful as they pile up.\n"
    "> key.plain"
)
_HASH_LOST_CH1_GOOD_S5 = (
    "S Kiwi waits in slot four.\n"
    "> table.slot_4 (kiwi) @four"
)


def _route_scoped_writers(
    monkeypatch: pytest.MonkeyPatch,
    by_marker: dict[str, list[str]],
) -> list:
    """Prompt-routed stand-in writer: picks its answer list by marker in the first prompt and
    repeats its last answer if a second writer or retry asks the same scope."""
    from test_writers import Fake

    started: list[Fake] = []

    class _RoutedFake(Fake):
        def __init__(self) -> None:
            super().__init__([], 0.0)
            self._selected: list[str] | None = None

        def write(self, data: bytes | str) -> None:
            content = json.loads(data)["message"]["content"]
            self.prompts.append(content)
            if self._selected is None:
                for marker, answers in by_marker.items():
                    if marker in content:
                        self._selected = list(answers)
                        break
                assert self._selected is not None, f"unrouted prompt: {content[:160]}"
            ans = self._selected.pop(0) if len(self._selected) > 1 else self._selected[0]
            threading.Thread(target=self._speak, args=(ans,), daemon=True).start()

    def _start(_model: str) -> Fake:
        proc = _RoutedFake()
        started.append(proc)
        return proc

    monkeypatch.setattr(writers, "start", _start)
    monkeypatch.setattr(make, "WRITERS", 1)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    return started


def test_scoped_redo_refuses_unchanged_answer_with_moved_cue_and_repairs(tmp_path, monkeypatch, capsys):
    """A scoped answer that keeps the same narration words and same directions once `@word` cues are
    ignored is refused with `unchanged_answer` and sent back to the writer in the scoped repair loop."""
    assert "unchanged_answer" in story.REFUSAL_IDS
    _scoped_env(monkeypatch)
    film = copy(tmp_path, "sync/hash-table-lost-value")
    run(make.render(film), capsys)
    ch1 = (film / "ch1.txt").read_text()

    moved_cue_only = (
        "S Kiwi's letters add up to 52.\n"
        "> hash_fn.answered @add\n"
        "> hash_fn.result (52) @add"
    )
    with pytest.raises(story.Refusal) as r_same:
        writers.splice_sentences(ch1, 8, 8, moved_cue_only)
    assert r_same.value.id == "unchanged_answer"
    assert r_same.value.reason == (
        "your answer changes nothing on screen in sentence 8: the note asks for a change; "
        "write a direction that shows it (for a figure, a value on a part, e.g. "
        "`> member.part (11 + 9 + 23 + 9)`), change the narration, or answer CANNOT: <reason>"
    )

    moved_cue_span = (
        "S Kiwi's letters add up to 52.\n"
        "> hash_fn.answered @add\n"
        "> hash_fn.result (52) @add\n"
        "S Then *mod* keeps the remainder after dividing by eight.\n"
        "> hash_fn.answered @eight\n"
        "> hash_fn.result (4) @eight"
    )
    with pytest.raises(story.Refusal) as r_span:
        writers.splice_sentences(ch1, 8, 9, moved_cue_span)
    assert r_span.value.id == "unchanged_answer" and "in sentences 8-9:" in r_span.value.reason

    repaired_s8 = (
        "S Kiwi's letters add up to 52.\n"
        "> hash_fn.answered (52) @add\n"
        "> hash_fn.result (52) @52"
    )
    # Either changing a direction or changing narration words is accepted by splice_sentences.
    assert writers.splice_sentences(ch1, 8, 8, repaired_s8)[1] == 1
    assert writers.splice_sentences(
        ch1, 8, 8, "S Kiwi's four letters total 52.\n> hash_fn.answered @52\n> hash_fn.result (52) @52",
    )[1] == 1

    started = _route_scoped_writers(
        monkeypatch,
        {"sentence 8 of chapter 1": [moved_cue_only, repaired_s8]},
    )
    res = asyncio.run(
        make.redo_sentences(film, 1, (8, 8), "Show 52 on hash_fn as the letters add up.", qc=False)
    )
    capsys.readouterr()

    assert res.kept is True and res.changed is True
    assert any(r.id == "unchanged_answer" for r in res.refusals)
    repaired_writers = [p for p in started if len(p.prompts) >= 2]
    assert repaired_writers
    w = repaired_writers[0]
    assert "leaves the picture as it was and is refused" in w.prompts[0]
    assert "one step per direction" in w.prompts[0]
    assert "changes nothing on screen in sentence 8" in w.prompts[1]
    assert "> hash_fn.answered (52) @add" in (film / "ch1.txt").read_text()

    polish_rows = [json.loads(x) for x in (film / "polish.jsonl").read_text().splitlines() if x.strip()]
    assert len(polish_rows) == 1
    assert polish_rows[0]["chapter"] == 1 and polish_rows[0]["sentences"] == [8, 8] and polish_rows[0]["kept"] is True
    assert any(r["id"] == "unchanged_answer" for r in polish_rows[0]["refusals_met"])
    assert polish_rows[0]["standing"] == [] and "refusals" not in polish_rows[0]
    assert polish_rows[0]["sha256_before"] != polish_rows[0]["sha256_after"]

    attempt_rows = [json.loads(x) for x in (film / "attempts.jsonl").read_text().splitlines() if x.strip()]
    ch_rows = [r for r in attempt_rows if r.get("for") == "chapter"]
    assert len(ch_rows) >= 2
    assert any(
        r["accepted"] is False and any(ref["id"] == "unchanged_answer" for ref in r["refusals"])
        for r in ch_rows
    )
    assert any(r["repair"] is True and r["accepted"] is True for r in ch_rows)


def test_qc_scoped_notes_grouping_and_unnamed_count():
    """Sure faults on the same or adjacent sentences merge into runs of at most 3 (splitting longer
    runs); likely faults are excluded; sure faults naming no sentence are counted and not sent."""
    rep = qc.QcReport(
        chapter=1,
        round=1,
        checker="claude:sonnet",
        seconds=1.0,
        faults=(
            qc.Fault(1, 2, 3.0, "unshown", True, "w2a", "Fix s2 part A."),
            qc.Fault(1, 2, 3.5, "mistimed", True, "w2b", "Fix s2 part B."),
            qc.Fault(1, 5, 10.0, "wordless", True, "w5", "Fix s5."),
            qc.Fault(1, 6, 12.0, "unreadable", True, "w6", "Fix s6."),
            qc.Fault(1, 7, 14.0, "empty_frame", True, "w7", "Fix s7."),
            qc.Fault(1, 8, 16.0, "unshown", True, "w8", "Fix s8."),
            qc.Fault(1, 10, 20.0, "mistimed", False, "w10", "Likely fault ignored."),
            qc.Fault(1, None, 0.0, "unreadable", True, "wnone", "Whole-chapter note."),
            qc.Fault(1, 0, 0.0, "unshown", True, "wzero", "Zero-sentence note."),
        ),
        clean=(1, 3, 4, 9),
    )
    notes, unnamed = qc.scoped_notes_for(rep, max_sentence=14)
    assert unnamed == 2
    assert [(sn.start, sn.end) for sn in notes] == [(2, 2), (5, 7), (8, 8)]
    assert "Fix s2 part A." in notes[0].note and "Fix s2 part B." in notes[0].note
    assert "s5: Fix s5." in notes[1].note and "s6: Fix s6." in notes[1].note and "s7: Fix s7." in notes[1].note
    assert notes[2].note == "Fix s8."
    assert all("Likely fault" not in sn.note for sn in notes)
    assert qc.format_unnamed_sure(1) == "qc: 1 sure fault names no sentence and was not sent"
    assert qc.format_unnamed_sure(2) == "qc: 2 sure faults name no sentence and were not sent"


def test_qc_round_sends_scoped_notes_counts_unnamed_and_skips_unmet(tmp_path, monkeypatch, capsys):
    """A chapter with sure faults on sentences 2 and 5, one sure fault with no sentence, and one
    likely fault sends two scoped notes (sentences 2 and 5 only), changes only those lines, prints
    the unnamed sure count, skips an unmet note cleanly, and logs a round row to `polish.jsonl`."""
    _scoped_env(monkeypatch)
    film = copy(tmp_path, "sync/hash-table-lost-value")
    run(make.render(film), capsys)
    orig_ch1 = (film / "ch1.txt").read_text()
    orig_lines = orig_ch1.splitlines(keepends=True)
    orig_blocks = writers.parse_sentence_blocks(orig_ch1)

    # Whole-chapter redo returns ch1 unchanged so QC round 1 inspects orig_ch1.
    def keep_ch1(plan, n, *a, text_min=None, **kw):
        return story.parse_chapter(orig_ch1, plan, n, on_disk=True, text_min=text_min), orig_ch1

    monkeypatch.setattr(writers, "chapter", keep_ch1)
    qc_reports = [
        qc.QcReport(
            chapter=1,
            round=1,
            checker="claude:sonnet",
            seconds=0.5,
            faults=(
                qc.Fault(1, 2, 4.0, "unshown", True, "Slow way unclear.", "Clarify sentence 2."),
                qc.Fault(1, 5, 11.0, "mistimed", True, "Slot four timing.", "Tighten sentence 5."),
                qc.Fault(1, None, 0.0, "unreadable", True, "Chapter-wide note.", "Untargeted fix."),
                qc.Fault(1, 4, 8.0, "empty_frame", False, "Likely issue.", "Do not send likely."),
            ),
            clean=(1, 3, 6, 7),
        ),
        qc.QcReport(
            chapter=1,
            round=2,
            checker="claude:sonnet",
            seconds=0.5,
            faults=(),
            clean=tuple(range(1, len(orig_blocks) + 1)),
        ),
    ]
    monkeypatch.setattr(qc, "qc_chapter", lambda *a, **kw: qc_reports.pop(0))

    started = _route_scoped_writers(
        monkeypatch,
        {
            "sentence 2 of chapter 1": [_HASH_LOST_CH1_GOOD_S2],
            "sentence 5 of chapter 1": [_HASH_LOST_CH1_GOOD_S5],
        },
    )
    out = run(make.redo(film, 1, "check with qc rounds", qc_rounds=1), capsys).out

    # Unnamed sure fault printed; only sentences 2 and 5 sent (never likely s4 or unnamed).
    assert "qc: 1 sure fault names no sentence and was not sent" in out
    first_prompts = [p.prompts[0] for p in started if p.prompts]
    s2_prompts = [pr for pr in first_prompts if "sentence 2 of chapter 1" in pr]
    s5_prompts = [pr for pr in first_prompts if "sentence 5 of chapter 1" in pr]
    assert s2_prompts and all("Clarify sentence 2." in pr for pr in s2_prompts)
    assert s5_prompts and all("Tighten sentence 5." in pr for pr in s5_prompts)
    assert len(s2_prompts) + len(s5_prompts) == len(first_prompts)
    assert all("Do not send likely." not in pr and "Untargeted fix." not in pr for pr in first_prompts)

    # Every line outside sentences 2 and 5 stayed byte-equal.
    after_lines = (film / "ch1.txt").read_text().splitlines(keepends=True)
    b2, b5 = orig_blocks[1], orig_blocks[4]
    assert after_lines[: b2.start_line] == orig_lines[: b2.start_line]
    assert after_lines[b2.end_line : b5.start_line] == orig_lines[b2.end_line : b5.start_line]
    assert after_lines[b5.end_line :] == orig_lines[b5.end_line :]
    assert "one by one, and that grows painful" in "".join(after_lines[b2.start_line : b2.end_line])
    assert "Kiwi waits in slot four." in "".join(after_lines[b5.start_line : b5.end_line])

    polish_rows = [json.loads(ln) for ln in (film / "polish.jsonl").read_text().splitlines() if ln.strip()]
    assert len(polish_rows) == 1
    row = polish_rows[0]
    assert row["kind"] == "qc_round" and row["round"] == 1 and row["kept"] is True
    assert row["sentences_changed"] == [2, 5] and row["skipped"] == 0 and row["dropped"] == 0 and row["unnamed_sure"] == 1
    assert row["sure_before_n"] == 3 and row["sure_after_n"] == 0
    assert [(f["sentence"], f["kind"]) for f in row["sure_before"]] == [
        (2, "unshown"),
        (5, "mistimed"),
        (None, "unreadable"),
    ]
    assert row["sure_after"] == []
    assert [n_item["sentences"] for n_item in row["notes"]] == [[2, 2], [5, 5]]

    # Second run where note 1 replies CANNOT: -> skipped and counted, note 2 still applies.
    film2 = copy(tmp_path / "skip", "sync/hash-table-lost-value")
    run(make.render(film2), capsys)
    qc_reports2 = [
        qc.QcReport(
            chapter=1,
            round=1,
            checker="claude:sonnet",
            seconds=0.5,
            faults=(
                qc.Fault(1, 2, 4.0, "unshown", True, "Slow way unclear.", "Needs new beat."),
                qc.Fault(1, 5, 11.0, "mistimed", True, "Slot four timing.", "Tighten sentence 5."),
            ),
            clean=(1, 3, 4),
        ),
        qc.QcReport(
            chapter=1,
            round=2,
            checker="claude:sonnet",
            seconds=0.5,
            faults=(
                qc.Fault(1, 2, 4.0, "unshown", True, "Slow way unclear.", "Needs new beat."),
            ),
            clean=(1, 3, 4, 5),
        ),
    ]
    monkeypatch.setattr(qc, "qc_chapter", lambda *a, **kw: qc_reports2.pop(0))
    started2 = _route_scoped_writers(
        monkeypatch,
        {
            "sentence 2 of chapter 1": ["CANNOT: needs a new beat"],
            "sentence 5 of chapter 1": [_HASH_LOST_CH1_GOOD_S5],
        },
    )
    out2 = run(make.redo(film2, 1, "skip unmet note", qc_rounds=1), capsys).out
    assert "1 scoped note could not be met and was skipped" in out2
    first_prompts2 = [p.prompts[0] for p in started2 if p.prompts]
    assert any("sentence 2 of chapter 1" in pr and "Needs new beat." in pr for pr in first_prompts2)
    assert any("sentence 5 of chapter 1" in pr and "Tighten sentence 5." in pr for pr in first_prompts2)
    after2 = (film2 / "ch1.txt").read_text()
    assert "one at a time, and that gets painful" in after2
    assert "Kiwi waits in slot four." in after2
    p2 = [json.loads(ln) for ln in (film2 / "polish.jsonl").read_text().splitlines() if ln.strip()][0]
    assert p2["kept"] is True and p2["skipped"] == 1 and p2["sentences_changed"] == [5]


def test_qc_round_not_lowering_sure_faults_or_adding_lint_restores_byte_equal(tmp_path, monkeypatch, capsys):
    """A round that does not strictly lower sure faults, or introduces a new lint finding, returns
    the chapter (text, video, cache metadata) byte-for-byte to its pre-round state."""
    _scoped_env(monkeypatch)
    film = copy(tmp_path / "flat", "sync/hash-table-lost-value")
    run(make.render(film), capsys)
    orig_ch1 = (film / "ch1.txt").read_text()
    before_txt = (film / "ch1.txt").read_bytes()
    before_mp4 = (film / "ch1.mp4").read_bytes()
    before_from = (film / ".cache" / "ch1.from").read_bytes()

    def keep_ch1(plan, n, *a, text_min=None, **kw):
        return story.parse_chapter(orig_ch1, plan, n, on_disk=True, text_min=text_min), orig_ch1

    monkeypatch.setattr(writers, "chapter", keep_ch1)

    two_sure = (
        qc.Fault(1, 2, 4.0, "unshown", True, "Slow way unclear.", "Clarify sentence 2."),
        qc.Fault(1, 5, 11.0, "mistimed", True, "Slot four timing.", "Tighten sentence 5."),
    )
    # 1. Flat sure count (2 -> 2): must NOT be kept and must restore byte-equal.
    reps_flat = [
        qc.QcReport(chapter=1, round=1, checker="claude:sonnet", seconds=0.5, faults=two_sure, clean=(1, 3)),
        qc.QcReport(chapter=1, round=2, checker="claude:sonnet", seconds=0.5, faults=two_sure, clean=(1, 3)),
    ]
    monkeypatch.setattr(qc, "qc_chapter", lambda *a, **kw: reps_flat.pop(0))
    started_flat = _route_scoped_writers(
        monkeypatch,
        {
            "sentence 2 of chapter 1": [_HASH_LOST_CH1_GOOD_S2],
            "sentence 5 of chapter 1": [_HASH_LOST_CH1_GOOD_S5],
        },
    )
    out_flat = run(make.redo(film, 1, "flat round", qc_rounds=1), capsys).out
    assert any("sentence 2 of chapter 1" in p.prompts[0] for p in started_flat if p.prompts)
    assert any("sentence 5 of chapter 1" in p.prompts[0] for p in started_flat if p.prompts)
    assert "had 2 sure faults (was 2); restored previous version" in out_flat
    assert (film / "ch1.txt").read_bytes() == before_txt
    assert (film / "ch1.mp4").read_bytes() == before_mp4
    assert (film / ".cache" / "ch1.from").read_bytes() == before_from
    p_flat = [json.loads(ln) for ln in (film / "polish.jsonl").read_text().splitlines() if ln.strip()][0]
    assert p_flat["kept"] is False and p_flat["sure_before_n"] == 2 and p_flat["sure_after_n"] == 2
    assert len(p_flat["sure_before"]) == 2 and len(p_flat["sure_after"]) == 2

    # 2. Lower sure count (2 -> 0) BUT new lint finding introduced: must NOT be kept and must restore byte-equal.
    film_lint = copy(tmp_path / "new-lint", "sync/hash-table-lost-value")
    run(make.render(film_lint), capsys)
    before_txt2 = (film_lint / "ch1.txt").read_bytes()
    before_mp42 = (film_lint / "ch1.mp4").read_bytes()
    before_from2 = (film_lint / ".cache" / "ch1.from").read_bytes()

    reps_lint = [
        qc.QcReport(chapter=1, round=1, checker="claude:sonnet", seconds=0.5, faults=two_sure, clean=(1, 3)),
        qc.QcReport(chapter=1, round=2, checker="claude:sonnet", seconds=0.5, faults=(), clean=(1, 2, 3, 4, 5)),
    ]
    monkeypatch.setattr(qc, "qc_chapter", lambda *a, **kw: reps_lint.pop(0))
    lint_calls = 0

    def fake_lint_check(seen_obj):
        nonlocal lint_calls
        lint_calls += 1
        if lint_calls == 1:
            return []
        return [lint.Finding(1, 4.0, "piled", "key", "key overlaps table")]

    monkeypatch.setattr(lint, "check", fake_lint_check)
    started_lint = _route_scoped_writers(
        monkeypatch,
        {
            "sentence 2 of chapter 1": [_HASH_LOST_CH1_GOOD_S2],
            "sentence 5 of chapter 1": [_HASH_LOST_CH1_GOOD_S5],
        },
    )
    out_lint = run(make.redo(film_lint, 1, "lint regression", qc_rounds=1), capsys).out
    assert any("sentence 2 of chapter 1" in p.prompts[0] for p in started_lint if p.prompts)
    assert any("sentence 5 of chapter 1" in p.prompts[0] for p in started_lint if p.prompts)
    assert "introduced new lint findings" in out_lint and "restored previous version" in out_lint
    assert (film_lint / "ch1.txt").read_bytes() == before_txt2
    assert (film_lint / "ch1.mp4").read_bytes() == before_mp42
    assert (film_lint / ".cache" / "ch1.from").read_bytes() == before_from2
    rows_lint = [json.loads(ln) for ln in (film_lint / "polish.jsonl").read_text().splitlines() if ln.strip()]
    lr_rows = [r for r in rows_lint if r.get("kind") == "lint_repair"]
    qc_rows = [r for r in rows_lint if r.get("kind") == "qc_round"]
    assert len(lr_rows) == 1 and lr_rows[0]["clean"] is False
    assert len(qc_rows) == 1 and qc_rows[0]["kept"] is False and qc_rows[0]["dropped"] == 2
    assert qc_rows[0]["sure_before_n"] == 2 and qc_rows[0]["sure_after_n"] == 2
    assert len(reps_lint) == 1  # cheap check first: lint rejected before paying for follow-up QC


# --- Brief P4 Part D: `make` always hands back a film --------------------------------------------


def test_make_hands_back_best_refused_attempt_with_faults_lint_redo_and_exit_3(tmp_path, monkeypatch, capsys):
    """When all chapter writers are refused, `make` picks the best stageable refused attempt (fewest
    refusals), builds `film.mp4`, runs QC, writes both build refusals and QC faults into `faults.txt`,
    marks `refused.json` for `lint`/`redo`, prints the `film: not clean:` line, and exits 3."""
    f_env = Film(monkeypatch, tmp_path)
    # Candidate A: 2 refusals (short chapter + two consecutive holds -> wrong_word_count + frozen).
    cand_two = (
        "B First idea.\n"
        "S The tag rests quietly here in candidate two.\n> tag.rest\n"
        "S The hasher stays idle in candidate two.\n> hold\n"
        "S Nothing moves in candidate two.\n> hold\n"
        "B Second idea.\n"
        "S The table is empty now.\n> table.empty\n"
        "B Third idea.\n"
        "S The chain stays single now.\n> chain.single\n"
    )
    # Candidate B: 1 refusal only (wrong_word_count; no frozen holds, valid syntax & stageable).
    cand_one = (
        "B First idea.\n"
        "S The tag rests quietly here in candidate one.\n> tag.rest\n"
        "S The hasher stays idle in candidate one.\n> hasher.idle\n"
        "B Second idea.\n"
        "S The table is empty now in candidate one.\n> table.empty\n"
        "B Third idea.\n"
        "S The chain stays single now in candidate one.\n> chain.single\n"
    )
    attempts_to_yield = [
        (cand_two, (
            story.Refusal(6, "second hold in a row", "frozen"),
            story.Refusal(11, "too few words", "wrong_word_count"),
        )),
        (cand_one, (
            story.Refusal(11, "too few words", "wrong_word_count"),
        )),
        (cand_two, (
            story.Refusal(6, "second hold in a row", "frozen"),
            story.Refusal(11, "too few words", "wrong_word_count"),
        )),
    ]

    def refusing_chapter(plan, n, log=print, on_line=None, request="", audience=None, warn="", record=None, **kw):
        cand_txt, refs = attempts_to_yield.pop(0) if attempts_to_yield else (cand_two, (story.Refusal(1, "bad", "wrong_word_count"),))
        if record is not None:
            record(
                attempt=1, repair=False, accepted=False, taken=False,
                refusals=refs, text=cand_txt, tokens=50, seconds=0.01,
            )
        err = story.Refusal.combine(list(refs))
        err.text = cand_txt
        raise err

    monkeypatch.setattr(writers, "chapter", refusing_chapter)
    monkeypatch.setattr(
        qc,
        "qc_chapter",
        lambda ch, tl, d, **kw: qc.QcReport(
            chapter=ch.n,
            round=kw.get("round_n", 1),
            checker="claude:sonnet",
            seconds=0.1,
            faults=(qc.Fault(ch.n, 2, 3.0, "unshown", True, "Missing hasher.", "Show hasher."),),
            clean=(1, 3, 4),
        ),
    )

    film_dir = tmp_path / "refused-film"
    with pytest.raises(SystemExit) as exc:
        asyncio.run(make.make("hash collisions", 1, film_dir, qc=True))
    assert exc.value.code == make.EXIT_NOT_CLEAN == 3

    out_lines = capsys.readouterr().out.strip().splitlines()
    assert out_lines[-1] == (
        f"film: not clean: chapter 1 was built from a refused attempt (1 refusal), see {film_dir / 'faults.txt'}"
    )
    assert (film_dir / "film.mp4").is_file()
    assert "candidate one" in (film_dir / "ch1.txt").read_text(encoding="utf-8")

    # refused.json marks chapter 1; faults.txt has BOTH the build refusal and the QC fault.
    ref_map = folder.read_refused(film_dir)
    assert 1 in ref_map and ref_map[1].kind == "refused_attempt" and len(ref_map[1].refusals) == 1
    assert ref_map[1].refusals[0].id == "wrong_word_count"
    faults_txt = (film_dir / "faults.txt").read_text(encoding="utf-8")
    assert "ch1 s4 refusal wrong_word_count: too few words" in faults_txt
    assert "ch1 s2 3.0s unshown sure: Missing hasher." in faults_txt

    # `lint` knows chapter 1 stands refused and exits 1 (even when stage checks are clean).
    monkeypatch.setattr(lint, "check", lambda s: [])
    monkeypatch.setattr(lint, "measured", lambda seens: [])
    monkeypatch.setattr(make.sync, "check_film", lambda *a, **k: [])
    lint_code = lint.main(film_dir, None, False)
    lint_out = capsys.readouterr().out
    assert lint_code == 1
    assert "chapter 1 stands refused (wrong_word_count)" in lint_out

    # `redo` sees chapter 1 stood refused and clears `refused.json` when fixed cleanly.
    monkeypatch.setattr(writers, "chapter", f_env.chapter)
    redo_out = run(make.redo(film_dir, 1, None, qc=False), capsys).out
    assert "redo: chapter 1 currently stands refused (1 refusal)" in redo_out
    assert folder.read_refused(film_dir) == {}
    assert "refusal wrong_word_count" not in (film_dir / "faults.txt").read_text(encoding="utf-8")


def test_make_hands_back_placeholder_card_when_unstageable_and_gives_up_on_plan(tmp_path, monkeypatch, capsys):
    """When no attempt of a chapter can be parsed or staged, `make` replaces it with a ~3s plain title
    card holding the chapter's H line and exits 3; when the plan itself never stands, `make` gives up."""
    # 1. Unstageable chapter -> 3s placeholder title card holding head.point ("One key"), film joins, exit 3.
    orig_look = cast.look
    Film(monkeypatch, tmp_path)
    monkeypatch.setattr(
        qc,
        "qc_chapter",
        lambda ch, tl, d, **kw: qc.QcReport(chapter=ch.n, round=1, checker="claude:sonnet", seconds=0.0, faults=(), clean=()),
    )

    def garbage_chapter(plan, n, log=print, on_line=None, request="", audience=None, warn="", record=None, **kw):
        bad_txt = "totally invalid text with no B or S lines\n"
        r = story.Refusal(1, "every line is B, S, > or T", "no_form")
        if record is not None:
            record(attempt=1, repair=False, accepted=False, taken=False, refusals=(r,), text=bad_txt, tokens=10, seconds=0.01)
        r.text = bad_txt
        raise r

    monkeypatch.setattr(writers, "chapter", garbage_chapter)
    card_dir = tmp_path / "card-film"
    with pytest.raises(SystemExit) as exc:
        asyncio.run(make.make("hash collisions", 1, card_dir, qc=True))
    assert exc.value.code == make.EXIT_NOT_CLEAN == 3

    out_lines = capsys.readouterr().out.strip().splitlines()
    assert out_lines[-1] == (
        f"film: not clean: chapter 1 was replaced by a title card (no stageable attempt; 1 refusal), see {card_dir / 'faults.txt'}"
    )
    assert (card_dir / "film.mp4").is_file()
    expected_card = "Chapter 1 couldn't be drawn\nOne key"
    assert (card_dir / "ch1.txt").read_text(encoding="utf-8") == (
        "T Chapter 1 couldn't be drawn\nT One key\n"
    )
    ref_map = folder.read_refused(card_dir)
    assert 1 in ref_map and ref_map[1].kind == "placeholder_card" and ref_map[1].card == expected_card
    faults_txt = (card_dir / "faults.txt").read_text(encoding="utf-8")
    assert (
        'ch1 refusal unstageable: no attempt could be staged; '
        'replaced by a 3s title card ("Chapter 1 couldn\'t be drawn / One key")'
    ) in faults_txt
    assert "refusal no_form: every line is B, S, > or T" in faults_txt

    # `from_disk`, `staged`, rendered SVG, and `lint` all handle the two-line missing-chapter card cleanly.
    monkeypatch.setattr(cast, "look", orig_look)
    staged_chapters = make.staged(card_dir)
    assert len(staged_chapters) == 1
    assert staged_chapters[0][0].sentences == () and staged_chapters[0][0].cards == ((0, expected_card),)
    assert staged_chapters[0][1].seconds == pytest.approx(make.PLACEHOLDER_CARD_SECONDS)
    card_svg = stage.frame(staged_chapters[0][1], {}, 0)
    card_texts = [
        ("".join(el.itertext()), float(el.get("y", "0")), float(el.get("font-size", "0")))
        for el in ET.fromstring(card_svg).iter()
        if el.tag.endswith("text")
    ]
    assert [txt for txt, _, _ in card_texts] == ["Chapter 1 couldn't be drawn", "One key"]
    assert card_texts[0][1] < card_texts[1][1]  # missing-chapter line sits above the chapter's head line
    assert all(fs >= stage.FLOOR for _, _, fs in card_texts)
    assert make._placeholder_card_text("How Raft elects a leader.", 2) == (
        "Chapter 2 couldn't be drawn\nHow Raft elects a leader."
    )
    assert lint.main(card_dir, None, False) == 1
    assert "placeholder title card" in capsys.readouterr().out

    # 2. Plan that never stands -> gives up as today (exit 1, no film.mp4).
    Film(monkeypatch, tmp_path)
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (_ for _ in ()).throw(story.Refusal(1, "bad plan", "no_form")))
    no_plan_dir = tmp_path / "no-plan"
    with pytest.raises(SystemExit) as exc_plan:
        asyncio.run(make.make("hash collisions", 1, no_plan_dir))
    assert "the plan's 3 writers" in str(exc_plan.value) and "no film was made" in str(exc_plan.value)
    assert not (no_plan_dir / "film.mp4").exists()


# --- Brief P9: --words-only scoped redo and hand-back tie-breaking -------------------------------


def test_scoped_redo_words_only_keeps_directions_and_disables_unchanged_answer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`film redo --sentence/--film-sentence --words-only` tells the writer to change only the S
    lines' words and keep every direction line as it is (cue words may move to a word that still
    exists), disables `unchanged_answer`, refuses any direction change other than its cue word
    with `no_form`, refuses `--words-only` without a sentence scope, and is never set by QC rounds."""
    # CLI help carries the glossary wording.
    code, help_out, _ = cli("redo", "-h")
    assert code == 0
    assert "--words-only" in help_out
    norm_help = " ".join(help_out.split())
    assert "narration alone" in norm_help and "directions stay as they are" in norm_help

    _, scripts, started = _scoped_env(monkeypatch)
    film = copy(tmp_path, "raft")
    run(make.render(film), capsys)
    orig_ch2 = (film / "ch2.txt").read_text(encoding="utf-8")
    orig_lines = orig_ch2.splitlines(keepends=True)
    orig_blocks = writers.parse_sentence_blocks(orig_ch2)

    # --words-only without --sentence or --film-sentence is refused cleanly.
    with pytest.raises(SystemExit, match="--words-only requires --sentence or --film-sentence"):
        run(make.redo(film, 2, "Tighten wording.", words_only=True, qc=False), capsys)

    # Direct splice_sentences(..., words_only=True):
    # 1. Same S lines and same directions (even with moved @cue) is refused with unchanged_answer
    #    under normal scoped redo, and accepted under words_only=True.
    same_with_moved_cue = (
        "S All it hears is the heartbeat.\n"
        "> heartbeat.line_to_s2 @hears\n"
        "> heartbeat.line_to_s3 @hears\n"
        "S Silence is the only warning a follower gets.\n"
        "> heartbeat.stopped @follower"
    )
    with pytest.raises(story.Refusal) as r_unchanged:
        writers.splice_sentences(orig_ch2, 3, 4, same_with_moved_cue)
    assert r_unchanged.value.id == "unchanged_answer"
    assert writers.splice_sentences(orig_ch2, 3, 4, same_with_moved_cue, words_only=True)[1] == 2

    # 2. Changed S words with moved @cue to a word that still exists is accepted.
    good_words_only = (
        "S Only the leader's steady heartbeat reaches a follower.\n"
        "> heartbeat.line_to_s2 @heartbeat\n"
        "> heartbeat.line_to_s3 @follower\n"
        "S Once heartbeats stop, silence warns the follower.\n"
        "> heartbeat.stopped @silence"
    )
    assert writers.splice_sentences(orig_ch2, 3, 4, good_words_only, words_only=True)[1] == 2

    # 3. Changing a direction other than its cue word is refused with existing format id `no_form`.
    changed_dir = (
        "S Only the leader's steady heartbeat reaches a follower.\n"
        "> heartbeat.stopped @heartbeat\n"
        "> heartbeat.line_to_s3 @follower\n"
        "S Once heartbeats stop, silence warns the follower.\n"
        "> heartbeat.stopped @silence"
    )
    with pytest.raises(story.Refusal) as r_dir:
        writers.splice_sentences(orig_ch2, 3, 4, changed_dir, words_only=True)
    assert r_dir.value.id == "no_form"
    assert "keep every direction line as it is" in r_dir.value.reason

    # 4. Changing sentence count under words_only is refused with `no_form`.
    with pytest.raises(story.Refusal) as r_cnt:
        writers.splice_sentences(
            orig_ch2,
            3,
            4,
            "S Only the leader's steady heartbeat reaches a follower.\n> heartbeat.line_to_s2 @heartbeat\n> heartbeat.line_to_s3 @follower",
            words_only=True,
        )
    assert r_cnt.value.id == "no_form"

    # End-to-end redo(..., sentence="3-4", words_only=True): first answer changes a direction ->
    # refused with `no_form` -> repaired in scoped loop -> only S lines' words and @cue change.
    scripts.append(([changed_dir, good_words_only], 0.0))
    run(
        make.redo(film, 2, "Make sentences 3 and 4 flow more cleanly.", sentence="3-4", words_only=True, qc=False),
        capsys,
    )
    assert len(started) == 1
    assert len(started[0].prompts) == 2
    assert "about the narration alone" in started[0].prompts[0]
    assert "keep every direction line as it is" in started[0].prompts[0]
    assert "leaves the picture as it was and is refused" not in started[0].prompts[0]
    assert "keep every direction line as it is" in started[0].prompts[1]

    after_text = (film / "ch2.txt").read_text(encoding="utf-8")
    after_lines = after_text.splitlines(keepends=True)
    lo, hi = orig_blocks[2].start_line, orig_blocks[3].end_line
    assert after_lines[:lo] == orig_lines[:lo]
    assert after_lines[lo + 5:] == orig_lines[hi:]
    assert "Only the leader's steady heartbeat reaches a follower." in after_text
    assert "Once heartbeats stop, silence warns the follower." in after_text

    # QC rounds never set words_only=True (confirm redo_sentences default is False and QC calls omit it).
    import inspect

    assert inspect.signature(make.redo_sentences).parameters["words_only"].default is False
    qc_src = inspect.getsource(make._qc_loop_chapter)
    assert "words_only" not in qc_src


def test_make_hand_back_tie_picks_later_refused_attempt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Among a chapter's refused attempts with the fewest refusals, on a tie the LATER attempt wins."""
    Film(monkeypatch, tmp_path)
    cand_early_one = (
        "B First idea.\n"
        "S The tag rests quietly in early attempt.\n> tag.rest\n"
        "S The hasher stays idle in early attempt.\n> hasher.idle\n"
        "B Second idea.\n"
        "S The table is empty in early attempt.\n> table.empty\n"
        "B Third idea.\n"
        "S The chain stays single in early attempt.\n> chain.single\n"
    )
    cand_mid_two = (
        "B First idea.\n"
        "S The tag rests quietly in middle attempt.\n> tag.rest\n"
        "S The hasher stays idle in middle attempt.\n> hold\n"
        "S Nothing moves in middle attempt.\n> hold\n"
        "B Second idea.\n"
        "S The table is empty in middle attempt.\n> table.empty\n"
        "B Third idea.\n"
        "S The chain stays single in middle attempt.\n> chain.single\n"
    )
    cand_later_one = (
        "B First idea.\n"
        "S The tag rests quietly in later attempt.\n> tag.rest\n"
        "S The hasher stays idle in later attempt.\n> hasher.idle\n"
        "B Second idea.\n"
        "S The table is empty in later attempt.\n> table.empty\n"
        "B Third idea.\n"
        "S The chain stays single in later attempt.\n> chain.single\n"
    )
    attempts_seq = [
        (cand_early_one, (story.Refusal(11, "too few words", "wrong_word_count"),)),
        (
            cand_mid_two,
            (
                story.Refusal(6, "second hold in a row", "frozen"),
                story.Refusal(11, "too few words", "wrong_word_count"),
            ),
        ),
        (cand_later_one, (story.Refusal(11, "too few words", "wrong_word_count"),)),
    ]

    def refusing_chapter(plan, n, log=print, on_line=None, request="", audience=None, warn="", record=None, **kw):
        cand_txt, refs = attempts_seq.pop(0) if attempts_seq else (cand_mid_two, (story.Refusal(1, "bad", "wrong_word_count"),))
        if record is not None:
            record(
                attempt=1, repair=False, accepted=False, taken=False,
                refusals=refs, text=cand_txt, tokens=50, seconds=0.01,
            )
        err = story.Refusal.combine(list(refs))
        err.text = cand_txt
        raise err

    monkeypatch.setattr(writers, "chapter", refusing_chapter)
    film_dir = tmp_path / "tie-film"
    with pytest.raises(SystemExit) as exc:
        asyncio.run(make.make("hash collisions", 1, film_dir, qc=False))
    assert exc.value.code == make.EXIT_NOT_CLEAN == 3
    assert (film_dir / "film.mp4").is_file()
    ch1_written = (film_dir / "ch1.txt").read_text(encoding="utf-8")
    assert "later attempt" in ch1_written
    assert "early attempt" not in ch1_written
    assert "middle attempt" not in ch1_written


# --- Brief P11a: scoped word count is lint, whole-chapter stays a refusal ------------------------


def test_scoped_redo_word_count_is_lint_and_whole_chapter_redo_still_refuses(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """In the scoped path, a note taking the chapter over the word limit (or a beat over MOST_BEAT,
    which cannot be split without a B line) is kept without sending wrong_word_count/beat_too_long
    to the writer, prints the lint-only line(s) at the end, records words_before/words_after in
    polish.jsonl (whether or not over the limit), and still renders/lints from disk; a whole-chapter
    redo over the limit is still refused."""
    _, scripts, started = _scoped_env(monkeypatch)

    # 1. Under-limit scoped redo: words_before/words_after recorded, no length lint line printed.
    film_ok = copy(tmp_path / "under", "raft")
    run(make.render(film_ok), capsys)
    scripts.append(([_RAFT_CH2_GOOD_S3_S4], 0.0))
    res_ok = asyncio.run(make.redo_sentences(film_ok, 2, (3, 4), "Tighten sentences 3 and 4.", qc=False))
    out_ok = capsys.readouterr().out.splitlines()
    assert res_ok.kept is True and res_ok.changed is True and res_ok.refusals == ()
    assert res_ok.words_before == 153 and res_ok.words_after == 153
    assert not any("lint only for a scoped note" in ln for ln in out_ok)
    ok_rows = [json.loads(x) for x in (film_ok / "polish.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(ok_rows) == 1
    assert ok_rows[0]["words_before"] == 153 and ok_rows[0]["words_after"] == 153

    # 2. Scoped redo that pushes chapter 2 over WORDS[1] (182 -> 192 words, all beats <= 70): kept,
    #    never sent back for repair, prints the required line last, records words_before/words_after,
    #    and renders + lints cleanly from disk.
    film = copy(tmp_path / "over", "raft")
    edit(
        film / "ch2.txt",
        "S Different servers draw different lengths, so they rarely match.\n",
        "S Different servers draw different random lengths every single time they reset, so the followers almost never pick the exact same wait.\n",
    )
    edit(
        film / "ch2.txt",
        "S A longer draw means a longer wait before it gives up.\n",
        "S A longer draw means a much longer quiet wait while the follower sits patiently before it finally gives up on silence.\n",
    )
    edit(
        film / "ch2.txt",
        "S The timers will run out at different moments.\n",
        "S Because those random draws stay far apart, the timers will run out at different moments.\n",
    )
    run(make.render(film), capsys)

    over_s3_s4 = (
        "S All a quiet follower ever hears across the network is the heartbeat.\n"
        "> heartbeat.line_to_s2 @heartbeat\n"
        "> heartbeat.line_to_s3 @heartbeat\n"
        "S When that pulse stops, silence is the only clear warning it gets.\n"
        "> heartbeat.stopped @silence"
    )
    started.clear()
    scripts.append(([over_s3_s4], 0.0))
    res_over = asyncio.run(make.redo_sentences(film, 2, (3, 4), "Spell out what the follower hears.", qc=False))
    out_over = capsys.readouterr().out.splitlines()

    assert res_over.kept is True and res_over.changed is True and res_over.refusals == ()
    assert res_over.words_before == 182 and res_over.words_after == 192
    assert len(started) == 1 and len(started[0].prompts) == 1
    expected_word_line = "film: chapter 2 now has 192 spoken words (a chapter is 150 to 165): lint only for a scoped note"
    assert out_over[-1] == expected_word_line
    assert res_over.length_lint == (expected_word_line,)

    over_text = (film / "ch2.txt").read_text(encoding="utf-8")
    assert "All a quiet follower ever hears across the network is the heartbeat." in over_text
    over_rows = [json.loads(x) for x in (film / "polish.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(over_rows) == 1
    assert over_rows[0]["kept"] is True
    assert over_rows[0]["words_before"] == 182 and over_rows[0]["words_after"] == 192

    # The over-limit chapter on disk still renders and lints (with lint reporting `words`).
    run(make.render(film), capsys)
    words_findings = [f for f in lint.lint(film, only=2) if f["rule"] == "words"]
    assert len(words_findings) == 1 and "192 spoken words" in words_findings[0]["says"]

    # 3. A subsequent scoped redo on the already-over-limit chapter that also pushes beat 1 over
    #    MOST_BEAT (70 -> 74 words, chapter 192 -> 196) is also kept as lint only.
    over_beat_s3_s4 = (
        "S All a quiet follower ever hears across the whole network is the steady and regular heartbeat.\n"
        "> heartbeat.line_to_s2 @heartbeat\n"
        "> heartbeat.line_to_s3 @heartbeat\n"
        "S When that pulse stops, silence is the only clear warning it gets.\n"
        "> heartbeat.stopped @silence"
    )
    started.clear()
    scripts.append(([over_beat_s3_s4], 0.0))
    res_beat = asyncio.run(make.redo_sentences(film, 2, (3, 4), "Emphasise the steady heartbeat.", qc=False))
    out_beat = capsys.readouterr().out.splitlines()

    assert res_beat.kept is True and res_beat.changed is True and res_beat.refusals == ()
    assert res_beat.words_before == 192 and res_beat.words_after == 196
    assert len(started) == 1 and len(started[0].prompts) == 1
    assert out_beat[-2] == "film: chapter 2 now has 196 spoken words (a chapter is 150 to 165): lint only for a scoped note"
    assert out_beat[-1] == "film: chapter 2 beat 1 now has 74 spoken words (a beat has at most 70): lint only for a scoped note"
    over_rows2 = [json.loads(x) for x in (film / "polish.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(over_rows2) == 2
    assert over_rows2[1]["words_before"] == 192 and over_rows2[1]["words_after"] == 196

    # 4. Whole-chapter redo returning the exact same 192-word chapter is still refused with wrong_word_count.
    film_whole = copy(tmp_path / "whole", "raft")
    run(make.render(film_whole), capsys)
    before_whole = (film_whole / "ch2.txt").read_bytes()
    monkeypatch.setattr(make, "WRITERS", 1)
    started.clear()
    scripts.append(([over_text, over_text], 0.0))
    with pytest.raises(SystemExit) as exc_whole:
        run(make.redo(film_whole, 2, "Expand chapter 2.", qc=False), capsys)
    assert "192 spoken words" in str(exc_whole.value)
    assert (film_whole / "ch2.txt").read_bytes() == before_whole
    assert len(started) == 1 and len(started[0].prompts) == 2
    assert "192 spoken words" in started[0].prompts[1]
    attempt_rows = [json.loads(x) for x in (film_whole / "attempts.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(attempt_rows) == 2
    assert all(
        r["accepted"] is False and any(ref["id"] == "wrong_word_count" for ref in r["refusals"])
        for r in attempt_rows
    )


