"""The polisher's levers: render the film again from its folder's text, a sheet of stills, one still, and an
audience for the writers. On the fixtures (tests/fixtures/<film>/), with the voice replaced by a steady
synthetic one that still goes through the film's own voice cache, so what is spoken again can be counted."""
from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import os
import shutil
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

import test_legible as legible
from film import cast, make, screens, sound, story, words, writers
from film.pictures import frames, stage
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
        out.write_bytes(hashlib.sha256(repr(tl).encode()).digest())

    monkeypatch.setattr(frames, "render", render)
    monkeypatch.setattr(sound, "track", lambda tl, spoken: (np.zeros(frames.frame_count(tl) * frames.SAMPLES_PER_FRAME,
                                                                      np.float32),) * 2)  # 3.5 s a chapter, real
    monkeypatch.setattr(frames, "encode_audio", lambda s, out: out.write_bytes(hashlib.sha256(s.tobytes()).digest()))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"".join(p.read_bytes() for p in pics)))


def copy(tmp_path, name) -> Path:
    return Path(shutil.copytree(FIXTURES / name, tmp_path / name))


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


def test_the_cache_keeps_what_is_used_and_the_newest_and_drops_a_killed_runs_work(tmp_path):
    f = make.Folder(tmp_path / "film")
    entries = [f.commit_chapter(f.begin_chapter(f"k{i}"), f"k{i}", {}) for i in range(8)]
    work, fresh = f.begin_chapter("k9"), f.begin_chapter("k10")
    (f / "ch1.mp4").write_bytes(b"")
    f.made(1, entries[0])
    for age, p in enumerate([*entries, work]):  # entries[0] the oldest of all; work as old as the rest
        os.utime(p, (1e9 + age, 1e9 + age))
    f.tidy(chapters=2)
    left = sorted(p.name for p in (f.cache / "chapters").iterdir())
    assert left == sorted([entries[0].name, *(e.name for e in entries[2:]), fresh.name])  # in use, six newest, one running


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
    text = (root / "plan.txt").read_text()
    plan = story.parse_plan(text, sum(x.startswith("H ") for x in text.splitlines()))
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
            for c in s.changes:  # a value the film shows (one holding a later chapter's term never is)
                if c.value and any(max(c.value.split(), key=len) in f for f in film):
                    assert max(c.value.split(), key=len) in words_, f"{where}: {c.value!r} is not in its still"
            rings = {(a.id, p) for a in st.tracks for s0, e, p, _ in a.points if s0 <= t < e}
            assert rings == {(c.who, c.what) for c in s.changes if c.verb == "point"}, where
            for c in s.changes:
                if c.verb == "move":
                    rests[c.who] = "" if c.what == "home" else c.what
            here = {a.id: a for a, _, op in stage.scene(st, t)}
            assert not [a for a in here if first.get(a, 0) > k], f"{where}: a later sentence's member is on stage"
            for a, dock in rests.items():
                if a in here:
                    assert bool(stage.docked(here[a], t)) == bool(dock), f"{where}: {a} is not where it went"
            for a in here.values():
                assert stage.place(a, t) == stage.place(a, t + 30), f"{where}: {a.id} is still moving"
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
    monkeypatch.setattr(make, "make", lambda *a: seen.update(args=a) or asyncio.sleep(0))
    monkeypatch.setattr(make.os, "_exit", lambda code: seen.setdefault("code", code))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)
    make.main(["make", "--request", "r", "--minutes", "1", "--out", str(tmp_path / "f"), "--audience", "Nurses."])
    assert seen == {"args": ("r", 1, tmp_path / "f", None, "Nurses."), "code": 0}
