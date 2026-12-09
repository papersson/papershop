"""The order of work, with every other part replaced by a fake that records when it ran: no model calls,
no voice, no pixels. What is proved is when each step starts against the others."""
from __future__ import annotations

import asyncio
import json
import threading
import time

import numpy as np
import pytest

from film import cast, folder, make, qc, sound, story, words, writers
from film.pictures import frames, stage
from test_story import HASH_PLAN

ONE_PLAN = HASH_PLAN.split("H 1")[0] + "H 1 One key | | opens: a tag | closes: a slot\n"  # no terms to mark
TWO_PLAN = ONE_PLAN + "H 2 Two keys | | opens: a slot | closes: a chain\n"


def chapter_text(word: str) -> str:
    """A chapter of 150 words that the parser takes: fifteen sentences of ten, in beats of five."""
    used = ["> tag.rest", "> hasher.idle", "> table.empty", "> chain.single"]
    return "".join(("B One idea.\n" if i % 5 == 0 else "") +
                   f"S The tag and the {word} rest here for sentence number {i}.\n{used[i % 4]}\n" for i in range(15))


class Film:
    """Fakes for every part, logging (seconds since start, event)."""

    def __init__(self, monkeypatch, tmp_path, chapters=1, slow_chapter=None):
        self.t0, self.events, self.lock = time.monotonic(), [], threading.Lock()
        self.plan_text = TWO_PLAN if chapters == 2 else ONE_PLAN
        self.chapters, self.notes, self.renders, self.audiences = chapters, [], [], []
        self.slow_chapter, self.voice_time = slow_chapter, 0.02
        mp = monkeypatch
        mp.setattr(writers, "warm", lambda *a, **k: None)
        mp.setattr(words, "start", lambda: None)
        mp.setattr(writers, "plan", self.plan)
        mp.setattr(writers, "chapter", self.chapter)
        mp.setattr(writers, "ask", self.ask)
        mp.setattr(folder.Folder, "drawing", lambda self, text, m: f"drawing of {m.id}")
        mp.setattr(cast, "look", lambda plan: cast.Look({}, 3.0, 0))
        mp.setattr(words, "speak", self.speak)
        mp.setattr(stage, "stage", self.stage)
        mp.setattr(frames, "render", self.render)
        mp.setattr(frames, "encode_audio", lambda samples, out: out.write_bytes(b"aac"))
        mp.setattr(frames, "join", self.join)
        mp.setattr(sound, "track", lambda tl, spoken: (np.zeros(frames.frame_count(tl) * 800, np.float32),) * 2)
        mp.setattr(qc, "qc_chapter", lambda *a, **k: pytest.fail("qc_chapter must not start in test_make"))
        mp.setattr(qc, "listen_chapter", lambda *a, **k: pytest.fail("listen_chapter must not start in test_make"))

    def note(self, what):
        with self.lock:
            self.events.append((time.monotonic() - self.t0, what))

    def at(self, what) -> float:
        return next(t for t, e in self.events if e == what)

    def plan(self, request, minutes, source=None, log=print, on_line=None, audience=None):
        self.audiences.append(("plan", audience))
        self.note("plan start")
        for line in self.plan_text.splitlines():
            time.sleep(0.02)
            on_line(line)
        self.note("plan end")
        return story.parse_plan(self.plan_text, self.chapters), self.plan_text

    def chapter(self, plan, n, log=print, on_line=None, request="", audience=None):
        self.audiences.append((f"ch{n}", audience))
        self.note(f"ch{n} start")
        point = plan.heads[n - 1].point
        self.notes.append(point)
        text = chapter_text("slot" if "note" in point else "table" if n == 1 else "chain")
        for line in text.splitlines():  # written over 0.3 s or 0.05 s, a line at a time
            time.sleep((0.3 if n == self.slow_chapter else 0.05) / 30)
            on_line(line)
        self.note(f"ch{n} end")
        return story.parse_chapter(text, plan, n), text

    def ask(self, prompt, model="sonnet", on_line=None):
        who = prompt.rsplit("Brief: ", 1)[1].split(":")[0]
        self.note(f"draw {who} start")
        time.sleep(0.05)
        return f"drawing text of {who}"

    def speak(self, text, ws, keep):
        self.note(f"speak {text}")
        time.sleep(self.voice_time)
        return words.Spoken(np.zeros(2400, np.float32), (0.0,) * len(ws), (0.1,) * len(ws))

    def stage(self, ch, plan, drawings, spoken, look):
        self.note(f"stage {ch.n}")
        spans = tuple((1.0 + 2 * k, 2.5 + 2 * k) for k in range(len(ch.sentences)))
        return stage.Timeline(seconds=32 * 30 / 30, sentences=spans, keys=(0.5 + ch.n / 10,), look=look, tracks=())

    def render(self, tl, drawings, out):
        self.note("render")
        self.renders.append(sorted(drawings))
        out.write_bytes(b"pic")

    def join(self, pics, audio, out):
        out.write_bytes(b"".join(p.read_bytes() for p in pics))


def run(coro, capsys):
    asyncio.run(coro)
    return capsys.readouterr()


def test_a_drawing_starts_before_the_plan_ends(monkeypatch, tmp_path, capsys):
    f = Film(monkeypatch, tmp_path)
    run(make.make("hash collisions", 1, tmp_path / "film"), capsys)
    assert f.at("draw tag start") < f.at("plan end")
    assert {e for _, e in f.events if e.startswith("draw")} == {f"draw {m} start" for m in ("tag", "hasher", "table", "chain")}


def test_a_sentence_is_spoken_while_its_chapter_is_still_being_written(monkeypatch, tmp_path, capsys):
    f = Film(monkeypatch, tmp_path, slow_chapter=1)
    run(make.make("hash collisions", 1, tmp_path / "film"), capsys)
    said = [t for t, e in f.events if e.startswith("speak")]
    assert len(said) == 15 and min(said) < f.at("ch1 end") - 0.2


def test_a_repaired_chapter_speaks_only_the_sentences_that_changed(monkeypatch, tmp_path, capsys):
    f = Film(monkeypatch, tmp_path)
    good = f.chapter

    def chapter(plan, n, log=print, on_line=None, request="", audience=None):  # the first answer's lines, then the repaired answer's
        for line in chapter_text("table").replace("number 3.", "number three.").splitlines():
            on_line(line)
        return good(plan, n, log, on_line)

    monkeypatch.setattr(writers, "chapter", chapter)
    run(make.make("hash collisions", 1, tmp_path / "film"), capsys)
    said = [e for _, e in f.events if e.startswith("speak")]
    assert len(said) == 16 and len(set(said)) == 16


def test_first_comes_before_film_and_before_the_last_chapter_is_written(monkeypatch, tmp_path, capsys):
    f = Film(monkeypatch, tmp_path, chapters=2, slow_chapter=2)
    orig_chapter = f.chapter

    def delayed_chapter(plan, n, log=print, on_line=None, request="", audience=None):
        res = orig_chapter(plan, n, log=log, on_line=on_line, request=request, audience=audience)
        if n == 2:
            time.sleep(0.6)  # delay later chapter completion so first-chapter arrival time is measurably earlier
            f.note("ch2 delayed end")
        return res

    monkeypatch.setattr(writers, "chapter", delayed_chapter)
    orig_say = make.say
    emitted: dict[str, float] = {}

    def spy_say(line: str):
        tag = line.split()[0]
        if tag == "first":
            assert (tmp_path / "film" / "ch1.mp4").is_file()
            emitted["first"] = time.monotonic() - f.t0
        elif tag == "film":
            emitted["film"] = time.monotonic() - f.t0
        orig_say(line)

    monkeypatch.setattr(make, "say", spy_say)
    out = run(make.make("hash collisions", 2, tmp_path / "film"), capsys).out.splitlines()
    assert [line.split()[0] for line in out] == ["first", "film"]
    assert out[0] == f"first {tmp_path / 'film' / 'ch1.mp4'}"
    assert f.at("ch1 start") < f.at("ch2 end") and f.at("ch2 start") < f.at("ch1 end")  # written side by side
    # First-chapter file appears measurably before chapter 2 finishes writing and before film.mp4
    assert emitted["first"] < f.at("ch2 delayed end") - 0.3
    assert emitted["first"] < emitted["film"] - 0.3


def test_the_manifest_and_the_effects_follow_each_chapter_in_place(monkeypatch, tmp_path, capsys):
    Film(monkeypatch, tmp_path, chapters=2)
    run(make.make("hash collisions", 2, tmp_path / "film"), capsys)
    m = json.loads((tmp_path / "film" / "film.json").read_text())
    assert [(c["start"], c["end"]) for c in m["chapters"]] == [(0.0, 32.0), (32.0, 64.0)]
    assert m["sentences"][15]["start"] == 33.0 and m["sentences"][15]["chapter"] == 1
    assert [s["t"] for s in m["sounds"]] == [0.6, 32.7]
    import wave
    with wave.open(str(tmp_path / "film" / "sfx.wav")) as w:
        assert w.getnframes() == 64 * 30 * 800 and w.getframerate() == words.RATE
    for name in ("plan.txt", "ch1.txt", "ch2.txt", "cast/tag.txt", "ch1.mp4", "ch2.mp4", "film.mp4"):
        assert (tmp_path / "film" / name).exists(), name


def test_times_name_every_step_and_the_last_line_names_the_wait(monkeypatch, tmp_path, capsys):
    Film(monkeypatch, tmp_path)
    err = run(make.make("hash collisions", 1, tmp_path / "film"), capsys).err.strip().splitlines()
    steps = [json.loads(line) for line in (tmp_path / "film" / "times.jsonl").read_text().splitlines()]
    names = {s["step"] for s in steps}
    assert {"plan", "draw tag", "ch1 write", "ch1 speak", "ch1 stage", "ch1 frames", "ch1 audio", "ch1 file", "film"} <= names
    assert all(0 <= s["start"] <= s["end"] for s in steps)
    assert err[-1].startswith("the film waited longest on ") and "film < ch1 file" in err[-1]


def test_redo_writes_one_chapter_again_and_reuses_the_others(monkeypatch, tmp_path, capsys):
    f = Film(monkeypatch, tmp_path, chapters=2)
    film = tmp_path / "film"
    run(make.make("hash collisions", 2, film), capsys)
    kept = {n: (film / n).stat().st_mtime_ns for n in ("ch2.mp4", "ch2.txt", "plan.txt", "cast/tag.txt")}
    before = (film / "ch1.txt").read_text()
    f.renders.clear()
    out = run(make.redo(film, 1, "slower, please"), capsys).out.splitlines()
    assert out == [f"film {film / 'film.mp4'}"]
    assert len(f.renders) == 1  # chapter 2 came from the cache
    assert "slower, please" in f.notes[-1]
    assert (film / "ch1.txt").read_text() != before
    assert {n: (film / n).stat().st_mtime_ns for n in kept} == kept
    m = json.loads((film / "film.json").read_text())
    assert "slot" in m["sentences"][0]["text"] and "chain" in m["sentences"][15]["text"]


def test_redo_lays_its_chapters_out_for_the_whole_film_as_render_does(monkeypatch, tmp_path, capsys):
    """Every chapter redo makes after writing its one is staged with every chapter's changes, as render stages
    them: so a window is laid out the same by both, and never changes shape between chapters."""
    Film(monkeypatch, tmp_path, chapters=2)
    film = tmp_path / "film"
    run(make.make("hash collisions", 2, film), capsys)
    seen, chapter = {}, make.chapter

    async def spy(f, n, text, fresh=False):
        seen.setdefault(fresh, []).append(f.every)
        return await chapter(f, n, text, fresh)
    monkeypatch.setattr(make, "chapter", spy)
    run(make.redo(film, 1, "slower, please"), capsys)
    whole = make._every(make.from_disk(make.Folder(film))[1])
    assert whole and seen[False] == [whole, whole]
    seen.clear()
    run(make.render(film), capsys)
    assert seen[False] == [whole, whole]


def test_a_new_film_starts_from_its_request(monkeypatch, tmp_path, capsys):
    """The same request again, in another folder: nothing is taken from the first film."""
    f = Film(monkeypatch, tmp_path)
    run(make.make("hash collisions", 1, tmp_path / "one"), capsys)
    spoken, drawn = sum(e.startswith("speak ") for _, e in f.events), sum(e.startswith("draw ") for _, e in f.events)
    run(make.make("hash collisions", 1, tmp_path / "two"), capsys)
    assert len(f.renders) == 2
    assert sum(e.startswith("speak ") for _, e in f.events) == 2 * spoken
    assert sum(e.startswith("draw ") for _, e in f.events) == 2 * drawn
    assert (tmp_path / "one" / ".cache").is_dir() and not [p for p in tmp_path.iterdir() if p.name not in ("one", "two")]


def test_a_late_drawing_gets_a_second_attempt_on_another_model(monkeypatch, tmp_path, capsys):
    f = Film(monkeypatch, tmp_path)
    monkeypatch.setattr(make, "LATE", 0.05)
    models = []

    def ask(prompt, model="sonnet", on_line=None):
        models.append(model)
        time.sleep(0.5 if model == make.DRAWER else 0.01)
        return "text by " + model

    monkeypatch.setattr(writers, "ask", ask)
    run(make.make("hash collisions", 1, tmp_path / "film"), capsys)
    assert models.count(make.STANDBY) == 4
    kept = (tmp_path / "film" / "cast" / "tag.txt").read_text()  # with the manner it was drawn in, on its first line
    assert kept.startswith("# drawn for: ") and kept.endswith("\ntext by " + make.STANDBY)


def test_a_refused_repair_gets_one_fresh_writer(monkeypatch, tmp_path, capsys):
    f = Film(monkeypatch, tmp_path)
    calls = []
    good = f.chapter

    def chapter(plan, n, log=print, on_line=None, request="", audience=None):
        calls.append(n)
        if len(calls) == 1:
            raise story.Refusal(3, "too short", "wrong_word_count")
        return good(plan, n, log, on_line)

    monkeypatch.setattr(writers, "chapter", chapter)
    err = run(make.make("hash collisions", 1, tmp_path / "film"), capsys).err
    assert calls == [1, 1] and "refused after repair" in err


@pytest.mark.parametrize("which", ["cast", "plan"])
def test_a_film_that_cannot_be_made_fails_with_the_reason(monkeypatch, tmp_path, capsys, which):
    Film(monkeypatch, tmp_path)
    if which == "cast":
        monkeypatch.setattr(writers, "ask", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("claude: usage limit")))
        with pytest.raises(RuntimeError, match="no drawing of"):
            asyncio.run(make.make("hash collisions", 1, tmp_path / "film"))
    else:  # plan's three writers refused: two plain lines, no traceback, no film
        monkeypatch.setattr(writers, "plan", lambda *a, **k: (_ for _ in ()).throw(story.Refusal(1, "no", "no_form")))
        with pytest.raises(SystemExit) as e:
            asyncio.run(make.make("hash collisions", 1, tmp_path / "film"))
        assert e.value.code == ("make: the plan's 3 writers each wrote lines the parser refused, even after a repair "
                                "(the last: line 1: no); no film was made.\nRun the same command again for a new attempt.")
    assert not (tmp_path / "film" / "film.mp4").exists()


def test_a_chapter_whose_writers_are_all_refused_still_hands_back_a_film(monkeypatch, tmp_path, capsys):
    Film(monkeypatch, tmp_path)
    monkeypatch.setattr(writers, "chapter", lambda *a, **k: (_ for _ in ()).throw(story.Refusal(1, "no", "no_form")))
    film_dir = tmp_path / "film"
    with pytest.raises(SystemExit) as e:
        asyncio.run(make.make("hash collisions", 1, film_dir))
    assert e.value.code == make.EXIT_NOT_CLEAN == 3
    out_lines = capsys.readouterr().out.strip().splitlines()
    assert out_lines[-1].startswith("film: not clean: chapter 1 was replaced by a title card")
    assert str(film_dir / "faults.txt") in out_lines[-1]
    assert (film_dir / "film.mp4").is_file()
    assert (film_dir / "faults.txt").is_file()
    assert "unstageable" in (film_dir / "faults.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("which", ["plan", "chapter"])
def test_a_film_is_given_up_only_after_three_writers_and_the_third_is_told_why(monkeypatch, tmp_path, capsys, which):
    """Audit 4, item 1: a refused repair gets a fresh writer, and its refused repair one more; the third writer is
    told, in one sentence, what the second was refused for (the parser's first two lines)."""
    f = Film(monkeypatch, tmp_path)
    good, warned = getattr(f, which), []

    def writer(*a, warn="", **k):
        warned.append(warn)
        if len(warned) < 3:
            raise story.Refusal(len(warned), f"refusal {len(warned)}\n  the line itself\n  a third line", "no_form")
        return good(*a, **k)

    monkeypatch.setattr(writers, which, writer)
    err = run(make.make("hash collisions", 1, tmp_path / "film"), capsys).err
    assert (tmp_path / "film" / "film.mp4").exists() and err.count("refused after repair") == 2
    assert warned[:2] == ["", ""] and warned[2] == ("A writer before you was refused for this, after its repair, so do "
                                                    "not write it that way: line 2: refusal 2 the line itself")
    assert len(warned) == 3


@pytest.mark.parametrize("argv", [["redo", "--film", "{}", "--chapter", "1", "--note", "x"], ["render", "{}"],
                                  ["sheet", "{}"], ["still", "{}", "--sentence", "1"], ["lint", "{}"], ["score", "{}"]])
def test_a_missing_folder_is_one_line_and_no_traceback(monkeypatch, tmp_path, capfd, argv):
    """Audit 4, finding 3: `film redo --film <none>` printed a traceback before its one line."""
    monkeypatch.setattr(writers, "warm", lambda *a, **k: pytest.fail("a writer started for a missing folder"))
    monkeypatch.setattr(make.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)  # pytest's own are not run mid-test
    with pytest.raises(SystemExit) as e:
        make.main([a.format(tmp_path / "none") for a in argv])
    err = capfd.readouterr().err
    assert e.value.code in (1, 2) and "Traceback" not in err and len(err.strip().splitlines()) == 1, err
    assert not (tmp_path / "none").exists()


def test_the_warning_reaches_the_writers_prompt(monkeypatch):
    seen = []
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: seen.append(prompt))
    plan = story.parse_plan(ONE_PLAN, 1)
    writers.chapter(plan, 1, warn="A writer before you was refused for this: x")
    writers.plan("hash collisions", 1, warn="A writer before you was refused for this: y")
    assert seen[0].endswith("\nA writer before you was refused for this: x\n")
    assert seen[1].endswith("\nA writer before you was refused for this: y\n")


def test_an_earlier_chapter_is_spoken_before_a_later_one_waiting_with_it(monkeypatch, tmp_path, capsys):
    f = Film(monkeypatch, tmp_path, chapters=2, slow_chapter=1)  # chapter 2 is written first
    f.voice_time = 0.05
    monkeypatch.setattr(words, "WORKERS", 2)
    run(make.make("hash collisions", 2, tmp_path / "film"), capsys)
    order = [e for _, e in f.events if e.startswith("speak")]
    i = next(k for k, e in enumerate(order) if "table" in e)
    assert i < 15 and all("table" in e for e in order[i:i + 15])  # chapter 1 goes ahead of chapter 2's rest


def test_make_reaches_renders_film_when_later_chapter_grows_a_shared_window(monkeypatch, tmp_path, capsys):
    """Step 3: ch1 shows early on known window sizes; after all chapters finish, any chapter whose
    shared window grew is re-staged and re-drawn so make matches render byte for byte and render rebuilds nothing."""
    import hashlib
    from pathlib import Path

    loan_dir = Path(__file__).parent / "fixtures" / "loan"
    plan_text = (loan_dir / "plan.txt").read_text().rstrip("\n")
    plan_text += "\nH 2 Checking the same loan again. | | opens: the loan screen | closes: both agree\n"
    ch1_text = (loan_dir / "ch1.txt").read_text()
    long_val = "W" * 40
    ch2_text = ch1_text.replace("*barcode*", "barcode").replace(
        "> desk.barcode (31234000567) @barcode",
        f"> desk.barcode ({long_val}) @barcode",
    )

    t0, events, lock = time.monotonic(), [], threading.Lock()
    first_emitted = threading.Event()

    def note(what):
        with lock:
            events.append((time.monotonic() - t0, what))

    def fake_ask(text):
        note(f"speak {text}")
        ws = story.split_words(text)
        tokens = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
        n_samp = int((0.1 + 0.25 * len(ws)) * words.RATE)
        freq = 220.0 + (sum(map(ord, text)) % 200)
        t = np.arange(n_samp, dtype=np.float32) / words.RATE
        return (0.2 * np.sin(2 * np.pi * freq * t)).astype(np.float32), tokens

    def fake_plan(req, minutes, src=None, log=print, on_line=None, audience=None, warn=""):
        for ln in plan_text.splitlines():
            if on_line:
                on_line(ln)
        return story.parse_plan(plan_text, 2), plan_text

    def fake_chapter(plan, n, log=print, on_line=None, request="", audience=None, pace=1.0, warn=""):
        txt = ch1_text if n == 1 else ch2_text
        if n == 2:
            assert first_emitted.wait(timeout=10.0), "first ch1.mp4 waited for ch2 writer"
        for ln in txt.splitlines():
            if on_line:
                on_line(ln)
        note(f"ch{n} write end")
        return story.parse_chapter(txt, plan, n, on_disk=True), txt

    orig_say = make.say

    def spy_say(line: str):
        if line.startswith("first "):
            note("first")
            first_emitted.set()
        orig_say(line)

    renders = []

    def quick_render(tl, drawings, out):
        holds = {sid: d.screen.holds for sid, d in drawings.items() if getattr(d, "screen", None) is not None}
        renders.append(holds)
        h = hashlib.sha256(repr(tl).encode())
        h.update(repr(sorted(holds.items())).encode())
        out.write_bytes(h.digest())

    monkeypatch.setattr(writers, "warm", lambda *a, **k: None)
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(writers, "plan", fake_plan)
    monkeypatch.setattr(writers, "chapter", fake_chapter)
    monkeypatch.setattr(words, "_ask", fake_ask)
    monkeypatch.setattr(make, "say", spy_say)
    monkeypatch.setattr(frames, "render", quick_render)
    # Use REAL sound.track and include both picture and encoded audio bytes in join (so broken audio fails equality)
    monkeypatch.setattr(frames, "encode_audio", lambda s, out, cuts=None: out.write_bytes(hashlib.sha256(s.tobytes()).digest()))
    monkeypatch.setattr(
        frames,
        "join",
        lambda pics, audio, out, frame_counts=None: out.write_bytes(
            b"P:" + b"".join(p.read_bytes() for p in pics) + b"|A:" + b"".join(a.read_bytes() for a in audio)
        ),
    )

    made = tmp_path / "made"
    run(make.make("library loan", 2, made), capsys)
    at = lambda w: next(t for t, e in events if e == w)
    assert at("first") < at("ch2 write end")  # ch1 file emitted before ch2 even finished writing
    assert len(renders) == 3  # ch1 (ungrown), ch2 (grown), then ch1 refreshed (grown)
    assert renders[-1]["desk"] == (("barcode", long_val),)
    # Running render on the made folder rebuilds 0 chapters
    renders.clear()
    spoken_before = sum(1 for _, e in events if e.startswith("speak "))
    run(make.render(made), capsys)
    assert renders == []
    assert sum(1 for _, e in events if e.startswith("speak ")) == spoken_before

    # Clean render on a text-only copy produces the exact same files and cache keys
    clean = tmp_path / "clean"
    clean.mkdir()
    for name in ("plan.txt", "ch1.txt", "ch2.txt", "request.txt", "floor.txt"):  # floor.txt is part of a film's text since the 48 px floor
        (clean / name).write_text((made / name).read_text())
    run(make.render(clean), capsys)
    for name in ("ch1.mp4", "ch2.mp4", "film.mp4", "film.json", ".cache/ch1.from", ".cache/ch2.from"):
        assert (made / name).read_bytes() == (clean / name).read_bytes(), name


def test_redo_reaches_renders_film_when_edited_chapter_grows_shared_window(monkeypatch, tmp_path, capsys):
    """Step 3: redo updates any other chapter whose shared window grew, and a follow-up render rebuilds nothing."""
    import hashlib
    from pathlib import Path

    loan_dir = Path(__file__).parent / "fixtures" / "loan"
    plan_text = (loan_dir / "plan.txt").read_text().rstrip("\n")
    plan_text += "\nH 2 Checking the same loan again. | | opens: the loan screen | closes: both agree\n"
    ch1_text = (loan_dir / "ch1.txt").read_text()
    ch2_short = ch1_text.replace("*barcode*", "barcode")
    long_val = "W" * 40
    ch2_long = ch2_short.replace("> desk.barcode (31234000567) @barcode", f"> desk.barcode ({long_val}) @barcode")

    def fake_ask(text):
        ws = story.split_words(text)
        tokens = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
        n_samp = int((0.1 + 0.25 * len(ws)) * words.RATE)
        freq = 220.0 + (sum(map(ord, text)) % 200)
        t = np.arange(n_samp, dtype=np.float32) / words.RATE
        return (0.2 * np.sin(2 * np.pi * freq * t)).astype(np.float32), tokens

    renders = []

    def quick_render(tl, drawings, out):
        holds = {sid: d.screen.holds for sid, d in drawings.items() if getattr(d, "screen", None) is not None}
        renders.append(holds)
        h = hashlib.sha256(repr(tl).encode())
        h.update(repr(sorted(holds.items())).encode())
        out.write_bytes(h.digest())

    monkeypatch.setattr(writers, "warm", lambda *a, **k: None)
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(words, "_ask", fake_ask)
    monkeypatch.setattr(frames, "render", quick_render)
    # Use REAL sound.track and include both picture and encoded audio bytes in join (so broken audio fails equality)
    monkeypatch.setattr(frames, "encode_audio", lambda s, out, cuts=None: out.write_bytes(hashlib.sha256(s.tobytes()).digest()))
    monkeypatch.setattr(
        frames,
        "join",
        lambda pics, audio, out, frame_counts=None: out.write_bytes(
            b"P:" + b"".join(p.read_bytes() for p in pics) + b"|A:" + b"".join(a.read_bytes() for a in audio)
        ),
    )

    film_dir = tmp_path / "film"
    film_dir.mkdir()
    (film_dir / "plan.txt").write_text(plan_text)
    (film_dir / "ch1.txt").write_text(ch1_text)
    (film_dir / "ch2.txt").write_text(ch2_short)
    run(make.render(film_dir), capsys)
    renders.clear()

    monkeypatch.setattr(
        writers,
        "chapter",
        lambda plan, n, log=print, on_line=None, request="", audience=None, pace=1.0, warn="": (
            story.parse_chapter(ch2_long, plan, n, on_disk=True),
            ch2_long,
        ),
    )
    run(make.redo(film_dir, 2, "use a longer barcode"), capsys)
    assert len(renders) == 2  # ch2 (grown) and ch1 (rebuilt for grown desk)
    assert all(r["desk"] == (("barcode", long_val),) for r in renders)
    renders.clear()
    run(make.render(film_dir), capsys)
    assert renders == []


def test_film_step_schedules_by_after_and_derives_recorded_deps(tmp_path):
    """Step 7: Film.step awaits its `after` step handles before running work and derives recorded `after` from them."""
    order = []

    async def exercise():
        film = make.Film(tmp_path / "f")
        try:
            async def work_a():
                order.append("a start")
                await asyncio.sleep(0.05)
                order.append("a end")
                return "A"

            async def work_b():
                order.append("b start")
                return "B"

            ta = film.start_step("step_a", work_a)
            tb = film.start_step("step_b", work_b, after=[ta])
            res = await asyncio.gather(tb, ta)
            assert res == ["B", "A"]
        finally:
            film.close()

    asyncio.run(exercise())
    assert order == ["a start", "a end", "b start"]
    recs = {json.loads(ln)["step"]: json.loads(ln) for ln in (tmp_path / "f" / "times.jsonl").read_text().splitlines()}
    assert recs["step_a"]["after"] == []
    assert recs["step_b"]["after"] == ["step_a"]
    assert recs["step_b"]["start"] >= recs["step_a"]["end"]


def test_unchanged_redo_rewrites_no_output_file(monkeypatch, tmp_path, capsys):
    """Brief 8 #8: redo whose writer returns the same chapter (or only parser-ignored whitespace changes)
    rewrites no chapter or film file (same bytes, inode, mtime; zero joins)."""
    f = Film(monkeypatch, tmp_path, chapters=2)
    film = tmp_path / "film"
    run(make.make("hash collisions", 2, film), capsys)

    joins = []
    orig_join = frames.join

    def spy_join(pics, audio, out, *a, **k):
        joins.append(out.name)
        return orig_join(pics, audio, out)

    monkeypatch.setattr(frames, "join", spy_join)
    ch1_orig = (film / "ch1.txt").read_text()

    def snap(names):
        return {
            name: ((film / name).read_bytes(), (film / name).stat().st_ino, (film / name).stat().st_mtime_ns)
            for name in names
        }

    media_files = ("ch1.mp4", "ch2.mp4", "film.mp4", "film.json")
    before = snap(("ch1.txt", *media_files))

    # 1. Writer returns the exact same chapter text: not even ch1.txt or ch1.mp4 is rewritten
    monkeypatch.setattr(
        writers,
        "chapter",
        lambda plan, n, log=print, on_line=None, request="", audience=None, pace=1.0, warn="": (
            story.parse_chapter(ch1_orig, plan, n, on_disk=True),
            ch1_orig,
        ),
    )
    f.renders.clear()
    run(make.redo(film, 1, "keep it as is"), capsys)
    assert joins == [] and f.renders == []
    assert snap(("ch1.txt", *media_files)) == before

    # 2. Writer returns text differing only in parser-ignored blank lines / trailing spaces: no output file rewritten
    ws_only = "\n\n" + ch1_orig.replace("\n", "   \n") + "\n\n"
    monkeypatch.setattr(
        writers,
        "chapter",
        lambda plan, n, log=print, on_line=None, request="", audience=None, pace=1.0, warn="": (
            story.parse_chapter(ws_only, plan, n, on_disk=True),
            ws_only,
        ),
    )
    run(make.redo(film, 1, "whitespace only"), capsys)
    assert joins == [] and f.renders == []
    assert snap(media_files) == {k: before[k] for k in media_files}


@pytest.mark.parametrize("pause_target", ["ch1.mp4", "film.mp4"])
def test_concurrent_publication_of_different_texts_never_mismatches_media_and_ref(pause_target, monkeypatch, tmp_path, capsys):
    """Brief 12 #5 (review 10): chapter and film publication each run as one transaction under
    .cache/.publish.lock so two concurrent builds of different texts X and Y can never pair X's
    reference with Y's media."""
    import hashlib
    import shutil
    from pathlib import Path

    fixture_hash = Path(__file__).parent / "fixtures" / "hash"
    film_dir = tmp_path / "film"
    clean_x = tmp_path / "clean_x"
    shutil.copytree(fixture_hash, film_dir)
    shutil.copytree(fixture_hash, clean_x)

    ch1_x = (film_dir / "ch1.txt").read_text()
    first_s = next(ln for ln in ch1_x.splitlines() if ln.startswith("S "))
    ch1_y = ch1_x.replace(first_s, first_s.rstrip(".") + ", edited.", 1)
    assert ch1_y != ch1_x

    def fake_ask(text):
        ws = story.split_words(text)
        toks = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
        n_samp = int((0.1 + 0.25 * len(ws)) * words.RATE)
        freq = 220.0 + (sum(map(ord, text)) % 200)
        t = np.arange(n_samp, dtype=np.float32) / words.RATE
        return (0.2 * np.sin(2 * np.pi * freq * t)).astype(np.float32), toks

    def quick_render(tl, drawings, out):
        out.write_bytes(hashlib.sha256(repr(tl).encode()).digest())

    def quick_join(pics, audio, out, frame_counts=None):
        out.write_bytes(
            b"P:" + b"".join(p.read_bytes() for p in pics) + b"|A:" + b"".join(a.read_bytes() for a in audio)
        )

    monkeypatch.setattr(words, "_ask", fake_ask)
    monkeypatch.setattr(frames, "render", quick_render)
    monkeypatch.setattr(frames, "encode_audio", lambda s, out, cuts=None: out.write_bytes(hashlib.sha256(s.tobytes()).digest()))
    monkeypatch.setattr(frames, "join", quick_join)

    # Clean reference for text X
    run(make.render(clean_x), capsys)

    # Interleaving: pause render A (text X) right after join writes pause_target, before .from is recorded;
    # edit chapter to Y and start render B (text Y); wait until B reaches publication, then resume A.
    a_paused = threading.Event()
    b_at_publish = threading.Event()
    resume_a = threading.Event()
    b_done = threading.Event()
    errors: list[BaseException] = []
    paused_once = [False]

    orig_publish_lock = folder.Folder.publish_lock

    def tracked_publish_lock(self):
        if a_paused.is_set() and not resume_a.is_set():
            b_at_publish.set()
        return orig_publish_lock(self)

    monkeypatch.setattr(folder.Folder, "publish_lock", tracked_publish_lock)

    def hooked_join(pics, audio, out, frame_counts=None):
        quick_join(pics, audio, out, frame_counts=frame_counts)
        if out.name == pause_target and not paused_once[0]:
            paused_once[0] = True
            a_paused.set()
            assert resume_a.wait(timeout=10.0), "timed out waiting to resume render A"

    monkeypatch.setattr(frames, "join", hooked_join)

    def run_render(is_b: bool = False):
        try:
            asyncio.run(make.render(film_dir))
        except BaseException as e:
            errors.append(e)
        finally:
            if is_b:
                b_done.set()

    ta = threading.Thread(target=run_render, daemon=True)
    ta.start()
    assert a_paused.wait(timeout=10.0), f"render A never reached {pause_target} join"

    # Edit chapter to Y and launch render B while A is paused mid-publication
    (film_dir / "ch1.txt").write_text(ch1_y)
    tb = threading.Thread(target=run_render, args=(True,), daemon=True)
    tb.start()

    # Wait until B finishes building Y and enters publish_lock()
    assert b_at_publish.wait(timeout=15.0), "render B never reached publication"
    # Give B time to complete publication if it is NOT blocked by the lock
    b_done.wait(timeout=0.5)
    resume_a.set()

    ta.join(timeout=15.0)
    tb.join(timeout=15.0)
    assert not ta.is_alive() and not tb.is_alive()
    assert not errors, errors

    # Lock file lives inside .cache/, never beside the user's text
    assert (film_dir / ".cache" / ".publish.lock").is_file()
    assert not any(p.name.endswith(".lock") for p in film_dir.iterdir())

    # Restore text X and render again: must produce the exact clean X bytes (never stale Y media)
    monkeypatch.setattr(frames, "join", quick_join)
    (film_dir / "ch1.txt").write_text(ch1_x)
    run(make.render(film_dir), capsys)
    for name in ("ch1.mp4", "film.mp4", "film.json"):
        assert (film_dir / name).read_bytes() == (clean_x / name).read_bytes(), (pause_target, name)


def test_render_picture_only_change_leaves_film_json_and_sfx_wav_untouched(monkeypatch, tmp_path, capsys):
    """Brief 14: after a pose change that alters pictures but not sound effects or film.json content,
    ch1.mp4 and film.mp4 update inside publish_lock while film.json and sfx.wav keep their inode and mtime_ns."""
    import os

    f = Film(monkeypatch, tmp_path, chapters=2)
    render_count = [0]

    def unique_render(tl, drawings, out):
        render_count[0] += 1
        f.renders.append(sorted(drawings))
        out.write_bytes(f"pic-{render_count[0]}".encode())

    monkeypatch.setattr(frames, "render", unique_render)
    film_dir = tmp_path / "film"
    run(make.make("hash collisions", 2, film_dir), capsys)

    old_ns = 1_700_000_000_000_000_000
    for name in ("film.json", "sfx.wav", "ch1.mp4", "ch2.mp4", "film.mp4"):
        os.utime(film_dir / name, ns=(old_ns, old_ns))

    def snap(name: str):
        p = film_dir / name
        st = p.stat()
        return p.read_bytes(), st.st_ino, st.st_mtime_ns

    before = {name: snap(name) for name in ("film.json", "sfx.wav", "ch1.mp4", "ch2.mp4", "film.mp4")}

    # Track that deliver() runs inside publish_lock
    in_lock = [0]
    deliver_locked = []
    orig_lock = folder.Folder.publish_lock
    orig_deliver = folder.deliver

    import contextlib

    @contextlib.contextmanager
    def spy_lock(self):
        with orig_lock(self):
            in_lock[0] += 1
            try:
                yield
            finally:
                in_lock[0] -= 1

    def spy_deliver(*a, **k):
        deliver_locked.append(in_lock[0] > 0)
        return orig_deliver(*a, **k)

    monkeypatch.setattr(folder.Folder, "publish_lock", spy_lock)
    monkeypatch.setattr(folder, "deliver", spy_deliver)

    # Edit a pose line in ch1.txt: alters pictures, keeps sentences and key-click sound effects identical
    ch1 = film_dir / "ch1.txt"
    ch1_text = ch1.read_text()
    assert "> tag.rest\n" in ch1_text
    ch1.write_text(ch1_text.replace("> tag.rest\n", "> tag.slide\n", 1))
    f.renders.clear()

    run(make.render(film_dir), capsys)

    assert len(f.renders) == 1
    assert deliver_locked == [True]
    assert snap("ch1.mp4")[0] != before["ch1.mp4"][0]
    assert snap("film.mp4")[0] != before["film.mp4"][0]
    assert snap("ch2.mp4") == before["ch2.mp4"]
    assert snap("film.json") == before["film.json"]
    assert snap("sfx.wav") == before["sfx.wav"]

    # Passing --voice with an already-matching voice.txt leaves voice.txt untouched
    run(make.render(film_dir, voice="local"), capsys)
    os.utime(film_dir / "voice.txt", ns=(old_ns, old_ns))
    voice_before = snap("voice.txt")
    run(make.render(film_dir, voice="local"), capsys)
    assert snap("voice.txt") == voice_before


def test_noop_render_leaves_frame_and_segment_caches_untouched(monkeypatch, tmp_path, capsys):
    """Brief 31: after a full piece-backed build, a second identical build must leave inode, size,
    and mtime_ns of every file under .cache/segments/ and .cache/frames/ unchanged."""
    import os

    orig_render = frames.render
    orig_render_pieces = frames.render_pieces
    orig_encode_audio = frames.encode_audio
    orig_join = frames.join
    f = Film(monkeypatch, tmp_path, chapters=1)
    monkeypatch.setattr(frames, "render", orig_render)
    monkeypatch.setattr(frames, "encode_audio", orig_encode_audio)
    monkeypatch.setattr(frames, "join", orig_join)

    def short_stage(ch, plan, drawings, spoken, look):
        f.note(f"stage {ch.n}")
        spans = tuple((0.1 + 0.05 * k, 0.14 + 0.05 * k) for k in range(len(ch.sentences)))
        return stage.Timeline(seconds=32 / frames.FPS, sentences=spans, keys=(), look=look, tracks=())

    def simple_frame(tl, drawings, i):
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
            '<rect width="1920" height="1080" fill="#f6f3ec"/>'
            f'<circle cx="{200 + 8 * i}" cy="540" r="80" fill="#e4572e"/></svg>'
        )

    monkeypatch.setattr(stage, "stage", short_stage)
    monkeypatch.setattr(
        frames,
        "render_pieces",
        lambda tl, drawings, cache_dir, env_key, **kw: orig_render_pieces(
            tl, drawings, cache_dir, env_key, frame=simple_frame, **kw
        ),
    )

    film_dir = tmp_path / "film"
    run(make.make("table collisions", 1, film_dir), capsys)

    seg_dir = film_dir / ".cache" / "segments"
    frames_dir = film_dir / ".cache" / "frames"
    assert list(seg_dir.glob("*.h264"))
    assert list(seg_dir.glob("*.json"))
    assert (frames_dir / "index.json").is_file()

    def cache_snap():
        snap = {}
        for sub in (seg_dir, frames_dir):
            if not sub.is_dir():
                continue
            for p in sorted(sub.rglob("*")):
                if p.is_file():
                    st = p.stat()
                    snap[str(p.relative_to(film_dir))] = (st.st_ino, st.st_size, st.st_mtime_ns)
        return snap

    old_ns = 1_700_000_000_000_000_000
    for rel in cache_snap():
        os.utime(film_dir / rel, ns=(old_ns, old_ns))
    before = cache_snap()

    run(make.render(film_dir), capsys)

    after = cache_snap()
    assert after == before

