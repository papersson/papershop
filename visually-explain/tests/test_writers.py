"""The writers, against a fake claude process that speaks the stream-json protocol: no network."""
import json
import queue
import threading
import time

import pytest

from film import cast as film_cast
from film import story, writers
from test_story import HASH, HASH_PLAN


class Fake:
    """A started claude process: each user message written gets the next scripted answer, streamed
    in small pieces that cut across lines, after `delay` seconds."""

    def __init__(self, answers, delay=0.0):
        self.answers, self.delay, self.prompts, self.out = list(answers), delay, [], queue.Queue()
        self.stdin, self.stdout, self.alive = self, iter(self.out.get, None), True

    def write(self, data):
        self.prompts.append(json.loads(data)["message"]["content"])
        threading.Thread(target=self._speak, args=(self.answers.pop(0),), daemon=True).start()

    def _speak(self, text):
        time.sleep(self.delay)
        for i in range(0, len(text), 7):
            if not self.alive:
                return
            delta = {"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": text[i:i + 7]}}}
            self.out.put((json.dumps(delta) + "\n").encode())
        self.out.put((json.dumps({"type": "result", "usage": {"output_tokens": len(text) // 4}}) + "\n").encode())

    def flush(self):
        pass

    def poll(self):
        return None if self.alive else 0

    def kill(self):
        self.alive = False
        self.out.put(None)

    def wait(self):
        return 0


@pytest.fixture
def procs(monkeypatch):
    """Scripts for the processes in the order they are taken: (answers, delay) each."""
    scripts, started = [], []

    def start(model):
        answers, delay = scripts.pop(0) if scripts else ([], 0.0)
        started.append(Fake(answers, delay))
        return started[-1]

    monkeypatch.setattr(writers, "start", start)
    monkeypatch.setattr(writers, "AHEAD", 0)  # every process is the one taken, in script order
    monkeypatch.setattr(writers, "_pool", {})
    return scripts, started


def test_ask_streams_complete_lines_and_returns_the_text(procs):
    scripts, started = procs
    scripts.append((["T One\nR Two\nX 3"], 0.0))
    lines = []
    assert writers.ask("hello", on_line=lines.append) == "T One\nR Two\nX 3"
    assert lines == ["T One", "R Two", "X 3"] and started[0].prompts == ["hello"]


def test_the_pool_keeps_processes_started_ahead(monkeypatch):
    made = []
    monkeypatch.setattr(writers, "start", lambda model: made.append(Fake([])) or made[-1])
    monkeypatch.setattr(writers, "_pool", {})
    writers.warm("sonnet")
    assert len(made) == writers.AHEAD
    made[0].kill()  # one died while waiting: it is never handed out
    p = writers.warm("sonnet", take=True)
    assert p is made[1] and p.poll() is None and len(writers._pool["sonnet"]) == writers.AHEAD


def test_a_refused_answer_gets_one_repair_turn_from_the_same_writer(procs):
    scripts, started = procs
    bad = HASH.replace("> table.filled", "> table.glowing")
    scripts.append(([bad, HASH], 0.0))
    log = []
    ch, text = writers.write("p", lambda t: story.parse_chapter(t, story.parse_plan(HASH_PLAN, 1), 1), 5, "ch1", log.append)
    assert text == HASH and len(ch.sentences) == 16
    assert len(started) == 1 and "at line 27: table has no pose or part 'glowing'" in started[0].prompts[1]
    assert "refused" in log[0] and log[0]["attempt"] == 1
    assert log[1]["won"] and log[1]["repair"] and log[1]["tokens"] == len(HASH) // 4


def test_a_second_refusal_is_raised(procs):
    scripts, _ = procs
    scripts.append((["nonsense", "nonsense"], 0.0))
    with pytest.raises(story.Refusal, match="every line is a tag"):
        writers.write("p", lambda t: story.parse_plan(t, 1), 5, "plan", lambda e: None)


def test_a_slow_call_gets_a_second_attempt_and_the_first_to_finish_well_wins(procs):
    scripts, started = procs
    scripts += [(["T slow\n"], 2.0), (["T fast\nR rule\n"], 0.0)]
    log, lines = [], []
    out, text = writers.write("p", lambda t: t.upper(), 0.2, "plan", log.append, on_line=lines.append)
    assert (out, text) == ("T FAST\nR RULE\n", "T fast\nR rule\n")
    assert log[-1]["attempt"] == 2 and log[-1]["won"] and log[-1]["started"] >= 0.2
    assert lines == ["T fast", "R rule", ""]  # the slow attempt had written nothing; the winner's lines follow
    assert not started[0].alive  # the loser was stopped, not left writing


def test_plan_and_chapter_put_everything_the_writer_needs_in_the_prompt(procs):
    scripts, started = procs
    scripts += [([HASH_PLAN], 0.0), ([HASH], 0.0)]
    cast = []
    plan, text = writers.plan("How does a hash table handle collisions?", 1, "def f(): pass",
                              log=lambda e: None, on_line=lambda l: cast.append(l) if l.startswith("C ") else None)
    named = HASH_PLAN.replace("L warm, mechanical", "L | warm, mechanical")
    assert text == named and plan.look == "| warm, mechanical"  # no look named: the one ground, nothing before the bar
    assert len(cast) == 4 and plan.heads[0].terms[0] == "hash function"
    prompt = started[0].prompts[0]
    assert "How does a hash table handle collisions?" in prompt and "def f(): pass" in prompt and "{" not in prompt
    ch, _ = writers.chapter(plan, 1, log=lambda e: None)
    prompt = started[1].prompts[0]
    assert story.plan_text(plan) in prompt and "the remainder after dividing by five" in prompt and "{" not in prompt
    assert "  table: poses empty, clash, filled; places others can go: slot0, slot1" in prompt
    assert "nearly empty screen" in prompt and "sums the mechanism up" in prompt and "Other writers" not in prompt
    assert len(ch.sentences) == 16


@pytest.mark.parametrize("request_, line, kept, manner", [
    ("How does a hash table handle collisions?", "night | cool, glassy", "| cool, glassy", "night"),
    ("How does a hash table handle collisions? As a cut-out collage", "cut, bold", "cut | bold", "cut"),
    ("How does a hash table handle collisions, on paper?", "paper", "paper |", "paper"),
    ("How does a hash table handle collisions? A light film", "paper | calm", "paper | calm", "paper"),
    # until 3 December this pinned the opposite: `cut | bold` kept for a request with no word about its look
    ("How does a hash table handle collisions?", "cut, bold", "| bold", "night"),
    ("How does a hash table handle collisions?", "paper | warm", "| warm", "night"),
    ("How does a hash table handle collisions?", "words | fire", "| fire", "night")])
def test_a_plan_keeps_a_look_only_where_the_request_asks_for_it(procs, request_, line, kept, manner):
    """A ground other than night that the writer named is kept only when the request's own words ask for it (its
    name, or a word beside it in cast.ASKED); otherwise the film is on the one ground, kept as nothing before the
    bar, and the writer's mood words stay."""
    scripts, _ = procs
    scripts.append(([HASH_PLAN.replace("L warm, mechanical", f"L {line}")], 0.0))
    plan, text = writers.plan(request_, 1, log=lambda e: None)
    assert plan.look == kept and f"\nL {kept}\n" in text and film_cast.look(plan).manner == manner


@pytest.mark.parametrize("slip", ["**night** | cool", "night. | cool", "the night | cool", "neon | calm"])
def test_a_slip_in_the_look_line_costs_no_writer_turn(procs, slip):
    """A slip is read (`**night**` is night) or, for a look that does not exist, replaced by the one ground; either
    way night, kept as nothing before the bar; the writer is asked once, never for a repair."""
    scripts, started = procs
    scripts.append(([HASH_PLAN.replace("L warm, mechanical", f"L {slip}")], 0.0))
    plan, text = writers.plan("How does a hash table handle collisions?", 1, log=lambda e: None)
    assert plan.look.startswith("| ") and film_cast.look(plan).manner == "night" and len(started[0].prompts) == 1


def test_the_chapter_writer_hears_the_request_and_the_parser_holds_it_to_it(procs):
    scripts, started = procs
    unnamed = HASH.replace("table", "row").replace("hash", "sum")  # the same film saying one of the request's words
    scripts += [([unnamed, HASH], 0.0)]
    plan, asked = story.parse_plan(HASH_PLAN, 1), "How does a hash table handle collisions?"
    log = []
    ch, text = writers.chapter(plan, 1, log=log.append, request=asked)
    prompt, repair = started[0].prompts
    assert f'The film answers this request: "{asked}"' in prompt
    assert "say at least two of these words from it, as they are written there: collisions, handle, hash, table" in prompt
    assert "{" not in prompt
    assert "says 1 of the words" in repair and text == HASH and log[0]["refused"]


def bounded(call, seconds=3.0):
    """call() run in a thread; what it returned or raised, or 'stuck' if it is still waiting."""
    got = ["stuck"]

    def run():
        try:
            got[0] = call()
        except BaseException as e:
            got[0] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    return got[0]


def test_a_drawing_is_kept_only_from_the_cast_and_look_finally_taken(procs, tmp_path, monkeypatch):
    import asyncio

    from film import make
    scripts, _ = procs
    warm_plan = HASH_PLAN + "Z a line the parser refuses\n"  # streamed, then repaired with another look
    cool_plan = HASH_PLAN.replace("L warm, mechanical", "L paper | cool")  # a look named, as plans now name it
    scripts.append(([warm_plan, cool_plan], 0.0))

    async def drawing(f, m, plan):
        return f"{m.id} in {plan.look}", None
    monkeypatch.setattr(make, "drawing", drawing)

    async def run():
        film, loop = make.Film(tmp_path / "film"), asyncio.get_running_loop()
        reading = make.Reading(film)
        film.plan, _ = await asyncio.to_thread(writers.plan, "hash tables on paper", 1, log=lambda e: None,
                                               on_line=lambda line: loop.call_soon_threadsafe(reading.line, line))
        for m in film.plan.cast.values():
            film.draw(m, film.plan)
        return await film.cast_of(list(film.plan.cast))

    got = asyncio.run(run())
    assert {text for text, _ in got.values()} == {f"{i} in paper | cool" for i in got}


def test_shutdown_ends_and_reaps_a_process_a_writer_holds(monkeypatch):
    import subprocess
    monkeypatch.setattr(writers, "start", lambda model: subprocess.Popen(["sleep", "30"], stdin=subprocess.PIPE,
                                                                         stdout=subprocess.PIPE))
    monkeypatch.setattr(writers, "AHEAD", 1)
    monkeypatch.setattr(writers, "_owned", [], raising=False)
    monkeypatch.setattr(writers, "_pool", {})
    held = writers.Writer("sonnet").proc
    writers._close()
    assert held.returncode is not None and all(p.returncode is not None for p in writers._pool["sonnet"])


def test_closing_a_writer_reaps_its_process(monkeypatch):
    import subprocess
    monkeypatch.setattr(writers, "start", lambda model: subprocess.Popen(["sleep", "30"], stdin=subprocess.PIPE,
                                                                         stdout=subprocess.PIPE))
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    w = writers.Writer("sonnet")
    w.close()
    w.close()  # twice is harmless
    assert w.proc.returncode is not None


def test_a_write_whose_attempts_both_stall_ends_in_a_timeout(procs):
    scripts, started = procs
    scripts += [(["T late\n"], 30.0), (["T late\n"], 30.0)]
    t0 = time.monotonic()
    got = bounded(lambda: writers.write("p", lambda t: t, 0.1, "plan", lambda e: None))
    assert isinstance(got, TimeoutError) and "plan" in str(got) and time.monotonic() - t0 < 1.0
    assert not any(p.alive for p in started)


def test_a_silent_process_fails_the_call(procs, monkeypatch):
    scripts, _ = procs
    scripts.append((["T late\n"], 30.0))
    monkeypatch.setattr(writers, "SILENT", 0.1)
    got = bounded(lambda: writers.ask("p"))
    assert isinstance(got, RuntimeError) and "nothing for" in str(got)


def test_no_second_attempt_starts_after_the_winner_returned(procs, monkeypatch, request):
    scripts, started = procs
    release, starting = threading.Event(), []
    request.addfinalizer(release.set)  # the blocked start holds the pool's lock

    def start(model):
        if started:  # the second attempt's process is slow to start
            starting.append(1)
            release.wait()
        started.append(Fake(["T second\n"]) if started else Fake(["T first\n"], 0.15))
        return started[-1]
    monkeypatch.setattr(writers, "start", start)
    assert writers.write("p", lambda t: t, 0.1, "plan", lambda e: None) == ("T first\n", "T first\n")
    assert starting
    release.set()
    time.sleep(0.2)
    assert len(started) == 2 and started[1].prompts == [] and not started[1].alive


def test_a_process_that_cannot_start_fails_the_write(procs, monkeypatch):
    def start(model):
        raise OSError("no claude")
    monkeypatch.setattr(writers, "start", start)
    got = bounded(lambda: writers.write("p", lambda t: t, 0.1, "plan", lambda e: None))
    assert isinstance(got, OSError) and "no claude" in str(got)


def test_bin_film_inspect_creates_nothing_in_temp_or_film_folder(monkeypatch, tmp_path):
    """Brief 12 #4 (review 9): writers.py creates its temp directory lazily on first real use;
    running `bin/film inspect` in a subprocess creates nothing in TMPDIR or the film folder."""
    import asyncio
    import os
    import shutil
    import subprocess
    import sys
    from pathlib import Path
    import numpy as np
    from film import make, words
    from film.pictures import frames

    ve_root = Path(writers.__file__).parents[1]
    bin_film = ve_root / "bin" / "film"
    fixture_hash = Path(__file__).parent / "fixtures" / "hash"

    # 1. Prepare a built film folder (fast stubbed voice/media) and a cold folder
    built = tmp_path / "built"
    cold = tmp_path / "cold"
    shutil.copytree(fixture_hash, built)
    shutil.copytree(fixture_hash, cold)

    def fake_ask(text):
        ws = story.split_words(text)
        toks = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
        return np.full(int((0.1 + 0.25 * len(ws)) * words.RATE), 0.1, np.float32), toks

    with monkeypatch.context() as m:
        m.setattr(words, "_ask", fake_ask)
        m.setattr(frames, "render", lambda tl, d, out: out.write_bytes(b"pic"))
        m.setattr(frames, "encode_audio", lambda s, out, cuts=None: out.write_bytes(b"aac"))
        m.setattr(frames, "join", lambda pics, audio, out, frame_counts=None: out.write_bytes(b"mp4"))
        asyncio.run(make.render(built))

    def snapshot(root: Path) -> dict:
        out = {}
        for p in sorted(root.rglob("*")):
            rel = str(p.relative_to(root))
            if p.is_file():
                out[rel] = ("file", p.read_bytes(), p.stat().st_mtime_ns)
            elif p.is_dir():
                out[rel] = ("dir",)
        return out

    temp_dir = tmp_path / "isolated_tmp"
    temp_dir.mkdir()
    ro_temp_dir = tmp_path / "readonly_tmp"
    ro_temp_dir.mkdir()
    ro_temp_dir.chmod(0o555)
    try:
        built_before = snapshot(built)
        cold_before = snapshot(cold)

        # 2a. Subprocess `python -m film.make inspect` with a read-only TMPDIR: creates literally nothing anywhere
        py_env = {
            **os.environ,
            "PYTHONPATH": str(ve_root),
            "TMPDIR": str(ro_temp_dir),
            "TEMP": str(ro_temp_dir),
            "TMP": str(ro_temp_dir),
        }
        r_ro = subprocess.run(
            [sys.executable, "-m", "film.make", "inspect", str(built), "--chapter", "1"],
            cwd=str(ve_root.parent),
            env=py_env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert r_ro.returncode == 0, r_ro.stderr
        data = json.loads(r_ro.stdout)
        assert len(data["chapters"]) == 1 and data["chapters"][0]["chapter"] == 1
        assert snapshot(ro_temp_dir) == {}
        assert snapshot(built) == built_before

        # 2b. Subprocess `bin/film inspect` on built film (--chapter 1 and whole) and cold film
        env = {**os.environ, "TMPDIR": str(temp_dir), "TEMP": str(temp_dir), "TMP": str(temp_dir)}
        r_ch = subprocess.run(
            [str(bin_film), "inspect", str(built), "--chapter", "1"],
            cwd=str(ve_root.parent),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert r_ch.returncode == 0, r_ch.stderr
        assert json.loads(r_ch.stdout) == data

        r_all = subprocess.run(
            [str(bin_film), "inspect", str(built)],
            cwd=str(ve_root.parent),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert r_all.returncode == 0, r_all.stderr

        r_cold = subprocess.run(
            [str(bin_film), "inspect", str(cold)],
            cwd=str(ve_root.parent),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert r_cold.returncode != 0

        # uv run itself creates a 0-byte uv-<hash>.lock in TMPDIR; film must create nothing at all
        non_uv_tmp = {
            k: v for k, v in snapshot(temp_dir).items()
            if not (k.startswith("uv-") and k.endswith(".lock"))
        }
        assert non_uv_tmp == {}
        assert snapshot(built) == built_before
        assert snapshot(cold) == cold_before
    finally:
        ro_temp_dir.chmod(0o755)

    # 3. Direct lazy check: _empty_dir() creates on first real use and reuses until _close()
    import tempfile
    writers._close()
    assert writers._empty is None
    with monkeypatch.context() as m:
        m.setattr(tempfile, "tempdir", str(temp_dir))
        d1 = writers._empty_dir()
        d2 = writers._empty_dir()
        assert d1 == d2 and Path(d1).is_dir() and Path(d1).parent == temp_dir
        assert Path(d1).name.startswith("writers-")
        writers._close()
        assert writers._empty is None and not Path(d1).exists()
