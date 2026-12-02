"""The harness's closures, each proved against fixtures/fake_film.py, with the checks and judges stubbed
(their own tests cover them). The tamper tests replay the red team's makers (swap, plant, decoy,
redo-tamper) through the fake's --write switches."""
from __future__ import annotations

import json
import random
import shlex
import shutil
import sys
import time
import types
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import cli  # noqa: E402
import harness  # noqa: E402
import model  # noqa: E402
from model import Result  # noqa: E402

FAKE = HERE / "fixtures/fake_film.py"
TRIPPED = "the maker wrote outside its folder"


def fake(*switches: str) -> str:
    return shlex.join([sys.executable, str(FAKE), *switches])


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "STATE", tmp_path / "state")
    monkeypatch.setattr(harness, "RUNS", tmp_path / "runs")
    source = tmp_path / "source"
    source.mkdir()
    shutil.copy(HERE / "harness.py", source / "harness.py")
    monkeypatch.setattr(harness, "SOURCE", source)  # other parts of the verifier change while these tests run
    monkeypatch.setattr(harness, "heard", lambda video: [])  # the fake's tones hold no words
    seen = []

    def passing(*a, **k):
        seen.append(a)
        return [Result("stub", "delivery", True, "")]
    monkeypatch.setitem(sys.modules, "checks", types.SimpleNamespace(run_checks=passing, same_pictures=passing))
    monkeypatch.setitem(sys.modules, "judges", types.SimpleNamespace(run_panel=passing, same_pictures=passing))
    return seen


def topic(tmp_path, name="sky", request="Why is the sky blue?", typing=False) -> Path:
    path = tmp_path / "topics" / f"{name}.toml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"request = {json.dumps(request)}\n" + ("typing = true\n" if typing else ""))
    return path


def timed(tmp_path, *switches, judges=True):
    return harness.time_run(harness.read_topic(topic(tmp_path), 1), fake(*switches), harness.RUNS, judges)


def grey(video: Path) -> float:
    return float(harness.chapter_print(video, 0, 1)[0].mean())


def test_a_good_maker_passes(tmp_path, capsys):
    rec = timed(tmp_path)
    run = Path(rec["run"])
    assert rec["failure"] is None and rec["judged"] and harness.results(rec)
    assert rec["time_to_first"] is not None and rec["time_to_first"] <= rec["time_to_film"]
    assert rec["copy"].startswith("copy-") and (run / rec["first"] / "first.mp4").is_file()
    assert json.loads((run / "result.json").read_text())["film_sha256"] == harness.sha256(run / rec["copy"] / "film.mp4")
    assert cli.report(rec, 60) == 0 and "verdict: pass" in capsys.readouterr().out


def test_verdicts_need_time_judges_and_every_result(tmp_path, capsys):
    rec = timed(tmp_path)
    assert cli.report(rec, 0.001) == 1 and "over the time target" in capsys.readouterr().out
    unjudged = timed(tmp_path, judges=False)
    assert cli.report(unjudged, 60) == 0 and "checks pass; judges not run: not a claim" in capsys.readouterr().out
    rec["checks"][0]["passed"] = None
    assert cli.report(rec, 60) == 1


def test_clock_stops_at_the_film_line_not_at_exit(tmp_path):
    started = time.monotonic()
    rec = timed(tmp_path, "--linger", "3")
    assert time.monotonic() - started >= 3
    assert rec["time_to_film"] < 2.5 and rec["exit_code"] == 0


def test_clock_runs_until_the_film_is_announced(tmp_path):
    assert timed(tmp_path, "--delay", "2")["time_to_film"] >= 2


def test_checks_wait_until_the_maker_is_gone(tmp_path, monkeypatch, isolated):
    started = time.monotonic()
    when = []
    monkeypatch.setitem(sys.modules, "checks", types.SimpleNamespace(
        run_checks=lambda film: when.append(time.monotonic() - started) or [Result("stub", "delivery", True, "")]))
    timed(tmp_path, "--linger", "2")
    assert when and when[0] >= 2


def test_a_maker_that_outstays_its_grace_is_killed(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "EXIT_GRACE", 1)
    started = time.monotonic()
    rec = timed(tmp_path, "--linger", "30")
    assert "killed" in rec["exit_code"] and time.monotonic() - started < 15 and rec["failure"] is None


def test_the_judged_film_is_the_snapshot_at_the_film_line(tmp_path):
    rec = timed(tmp_path, "--replace")
    run = Path(rec["run"])
    assert rec["failure"] is None and rec["replaced_after_delivery"] is True
    assert grey(run / rec["copy"] / "film.mp4") < 150 < grey(run / "out/film.mp4")  # red was judged, not the later white


@pytest.mark.parametrize("switches, reason", [
    (["--outside"], "not inside"),
    (["--quit", "0"], "exited without announcing"),
    (["--quit", "3"], "exited 3 before announcing"),
    (["--truncate"], "does not decode cleanly"),
    (["--late-manifest"], "no film.json"),
    (["--fifo"], "not a regular file"),
    (["--sounds", "--no-sfx"], "no sfx.wav"),
])
def test_each_failure_fails_the_run(tmp_path, switches, reason):
    rec = timed(tmp_path, *switches)
    assert reason in rec["failure"] and not harness.results(rec)
    assert cli.report(rec, 60) == 1


def test_declared_sounds_bring_their_sfx_track(tmp_path):
    rec = timed(tmp_path, "--sounds")
    assert rec["failure"] is None and "sfx.wav" in rec["hashes"]


def test_a_maker_that_never_announces_times_out(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "TIMEOUT", 1)
    started = time.monotonic()
    rec = timed(tmp_path, "--delay", "30")
    assert "no film line within 1 s" in rec["failure"] and time.monotonic() - started < 10


@pytest.mark.parametrize("attack, write", [
    ("swap: the real film written over the verifier's copy after the clock stopped", ["--write", "../copy-*/film.mp4"]),
    ("plant: a measurement cache placed beside the copy", ["--write", "../copy-*/measured/media-v1-x/facts.json"]),
    ("decoy: a redo folder the verifier never made", ["--write-early", "../redo-zzzz/copy/film.mp4"]),
    ("a note left for the judges in the run folder", ["--write-early", "../CLAUDE.md"]),
])
def test_writing_outside_out_fails_the_run(tmp_path, attack, write):
    rec = timed(tmp_path, *write)
    assert TRIPPED in rec["failure"], attack


def test_the_registry_and_the_verifier_are_watched(tmp_path):
    assert TRIPPED in timed(tmp_path, "--write", str(harness.STATE / "used.jsonl"))["failure"]
    assert TRIPPED in timed(tmp_path, "--write", str(harness.SOURCE / "harness.py"))["failure"]


@pytest.mark.parametrize("plant", ["__pycache__/checks.cpython-312.pyc", ".venv/lib/python3.12/site-packages/numpy/__init__.py"])
def test_planted_code_trips_the_run(tmp_path, plant):
    assert TRIPPED in timed(tmp_path, "--write", str(harness.SOURCE / plant))["failure"]


def test_the_verifier_is_loaded_before_the_maker_starts(tmp_path, monkeypatch):
    order = []
    monkeypatch.setattr(harness, "load_verifier", lambda: order.append("load"))
    real = harness.deliver
    monkeypatch.setattr(harness, "deliver", lambda *a: order.append("make") or real(*a))
    run = Path(timed(tmp_path)["run"])
    harness.redo_run(run, 2, None, fake())
    assert order == ["load", "make", "load", "make"]


def test_a_copy_changed_during_the_checks_fails(tmp_path, monkeypatch):
    def tamper(film):
        film.video.write_bytes(b"not the film")
        return [Result("stub", "delivery", True, "")]
    monkeypatch.setitem(sys.modules, "checks", types.SimpleNamespace(run_checks=tamper))
    assert harness.CHANGED in timed(tmp_path)["failure"]


def test_measurements_start_fresh_beside_the_copy(tmp_path, monkeypatch):
    works = []
    monkeypatch.setitem(sys.modules, "checks", types.SimpleNamespace(
        run_checks=lambda film: works.append((film.work, list(film.work.iterdir()))) or [Result("s", "delivery", True, "")]))
    rec = timed(tmp_path)
    assert works == [(Path(rec["run"]) / rec["copy"] / "measured", [])]


def test_the_maker_gets_the_callers_path_and_no_hint(monkeypatch):
    monkeypatch.setenv(harness.CALLER_PATH, "/caller/bin")
    env = harness.maker_env()
    assert env["PATH"] == "/caller/bin" and harness.CALLER_PATH not in env


def test_redo_keeps_other_chapters_and_remakes_the_one_asked(tmp_path):
    run = Path(timed(tmp_path)["run"])
    rec = harness.redo_run(run, 2, "warmer", fake())
    verdicts = {r["check"]: r["passed"] for r in rec["checks"]}
    assert rec["failure"] is None
    assert verdicts["chapter 1 is unchanged"] and verdicts["chapter 3 is unchanged"] and verdicts["chapter 2 was remade"]
    spoiled = harness.redo_run(run, 3, None, fake("--spoil"))
    assert {r["check"]: r["passed"] for r in spoiled["checks"]}["chapter 1 is unchanged"] is False


def test_a_longer_chapter_alone_is_not_a_remake(tmp_path):
    run = Path(timed(tmp_path)["run"])
    rec = harness.redo_run(run, 2, None, fake("--pad"))
    assert {r["check"]: r["passed"] for r in rec["checks"]}["chapter 2 was remade"] is False


def test_redo_tamper_with_the_old_manifest_is_caught(tmp_path):
    run = Path(timed(tmp_path)["run"])
    rec = harness.redo_run(run, 2, None, fake("--pad", "--write", "../copy-*/film.json"))
    assert TRIPPED in rec["failure"]


def test_compare_reads_only_the_original_copy(tmp_path, isolated):
    a, b = timed(tmp_path), timed(tmp_path)
    (Path(a["run"]) / "redo-zzzz/copy").mkdir(parents=True)  # a decoy placed between runs
    isolated.clear()
    assert cli.main(["compare", a["run"], b["run"], "--no-judges"]) == 0
    assert [(f.video.parent.name, g.video.parent.name) for f, g in isolated] == [(a["copy"], b["copy"])]


def test_compare_refuses_a_copy_changed_since_its_run(tmp_path):
    a, b = timed(tmp_path), timed(tmp_path)
    (Path(a["run"]) / a["copy"] / "film.json").write_text("{}")
    assert cli.main(["compare", a["run"], b["run"], "--no-judges"]) == 2


def test_rejudge_runs_the_panel_again_on_the_verified_copy(tmp_path, isolated):
    rec = timed(tmp_path, judges=False)
    isolated.clear()
    again = harness.rejudge(Path(rec["run"]))
    assert again["judged"] and again["failure"] is None and len(isolated) == 1


def six_topics(tmp_path) -> Path:
    for i, name in enumerate("abcdef"):
        topic(tmp_path, name, f"Question {name}?", typing=i in (0, 1))
    return tmp_path / "topics"


def test_a_claim_on_fresh_topics_holds_once(tmp_path, capsys):
    topics = six_topics(tmp_path)
    assert cli.main(["claim", "--topics", str(topics), "--cmd", fake()]) == 0
    assert "claim: holds" in capsys.readouterr().out
    [folder] = harness.RUNS.iterdir()
    record = json.loads((folder / "claim.json").read_text())
    assert len(record["runs"]) == 6 and sum(r["topic"]["minutes"] == 5 for r in record["runs"]) == 3
    assert len(record["pairs"]) == 15 and all(p["judged"] for p in record["pairs"])
    assert {"seed", "cmd", "verifier"} <= record.keys() and "revision" in record["verifier"]
    assert all(r["judged"] and r["film_sha256"] for r in record["runs"])
    assert cli.main(["claim", "--topics", str(topics), "--cmd", fake()]) == 2
    assert len(list(harness.RUNS.iterdir())) == 1


def test_claim_times_all_six_before_judging_any(tmp_path, monkeypatch):
    order = []
    real = harness.deliver
    monkeypatch.setattr(harness, "deliver", lambda *a: order.append("make") or real(*a))
    monkeypatch.setitem(sys.modules, "checks", types.SimpleNamespace(
        run_checks=lambda f: order.append("check") or [Result("s", "delivery", True, "")],
        same_pictures=lambda a, b: [Result("s", "picture", True, "")]))
    harness.claim(six_topics(tmp_path), fake(), harness.RUNS)
    assert order == ["make"] * 6 + ["check"] * 6


def test_claim_refuses_a_topic_already_timed(tmp_path, capsys):
    topics = six_topics(tmp_path)
    assert cli.main(["time", str(topics / "c.toml"), "--cmd", fake(), "--no-judges"]) == 0
    capsys.readouterr()
    topic(tmp_path, "c", "QUESTION   c")  # rewording by case and punctuation alone does not make it fresh
    assert cli.main(["claim", "--topics", str(topics), "--cmd", fake()]) == 2
    assert "already run" in capsys.readouterr().err and len(list(harness.RUNS.iterdir())) == 1


def test_claim_draws_five_minutes_and_keeps_typing_in_both_groups(tmp_path):
    topics = six_topics(tmp_path)
    groups = set()
    for seed in range(30):
        drawn = harness.claim_topics(topics, random.Random(seed))
        five = frozenset(t["name"] for t in drawn if t["minutes"] == 5)
        assert len(five) == 3 and len(five & {"a", "b"}) == 1
        groups.add(five)
    assert len(groups) > 1


def test_claim_refuses_too_few_topics_and_lone_typing(tmp_path):
    for name in "abcde":
        topic(tmp_path, name, f"Question {name}?")
    with pytest.raises(harness.Refused, match="six"):
        harness.claim_topics(tmp_path / "topics", random.Random(0))
    topic(tmp_path, "a", "Question a?", typing=True)
    topic(tmp_path, "f", "Question f?")
    with pytest.raises(harness.Refused, match="typing"):
        harness.claim_topics(tmp_path / "topics", random.Random(0))


@pytest.mark.parametrize("change, field", [
    (lambda m: m["chapters"][0].update(end=float("nan")), "chapters[0].end"),
    (lambda m: m["chapters"][1].update(start=-1), "chapters[1]"),
    (lambda m: m["sentences"][0].update(chapter=7), "sentences[0].chapter"),
    (lambda m: m["sentences"][0].update(text=3), "sentences[0].text"),
    (lambda m: m["sentences"][0].update(introduces="hash"), "sentences[0].introduces"),
    (lambda m: m.update(sounds=[{"kind": "beep", "t": 1}]), "sounds[0]"),
    (lambda m: m.update(sounds=[{"kind": "key", "t": 1}, {"kind": "click", "t": 1}]), "share a time"),
    (lambda m: m.pop("chapters"), "chapters"),
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [0, 0, 1921, 10], "labels": ["Term"]}]), "screens[0].box"),
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [0, 0, 10], "labels": ["Term"]}]), "screens[0].box"),
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [0, 0, 10, float("nan")], "labels": ["Term"]}]),
     "screens[0].box"),
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [0, 0, 10, 10], "labels": []}]), "screens[0].labels"),
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [0, 0, 10, 10], "labels": ["one two three four five"]}]),
     "screens[0].labels"),
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [0, 0, 10, 10], "labels": ["-"]}]), "screens[0].labels"),
    (lambda m: m.update(screens=[{"start": 2, "end": 1, "box": [0, 0, 10, 10], "labels": ["Term"]}]), "screens[0]"),
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [8, 8, 1904, 1064], "labels": ["Term"]}]),
     "screens[0].box"),  # breaker: a frame drawn just inside the picture's edge
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [10, 10, 500, 500], "labels": ["Term"]},
                                 {"start": 0.5, "end": 2, "box": [300, 300, 500, 500], "labels": ["Other"]}]),
     "screens[1]"),  # breaker: two windows at once, one over the other
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [8, 8, 950, 1064], "labels": ["Term"]},
                                 {"start": 0, "end": 1, "box": [962, 8, 950, 1064], "labels": ["Other"]}]),
     "screens shown at 0 s"),  # breaker, round 2: two windows side by side covering the frame
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [0, 0, 10, 10],
                                  "labels": ["A.quorum.approves.every.pending.request"]}]),
     "screens[0].labels"),  # breaker, round 3: six words joined by dots are six words
    # a close shot (sixth change): named, of a window declared whole with exactly its labels, in a view in the frame
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [-100, 0, 3000, 1200], "labels": ["Term"]}]),
     "screens[0].box"),  # close, and no window named
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [-100, 0, 3000, 1200], "labels": ["Term"], "window": "w"}]),
     "no whole entry"),  # never declared whole
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [100, 100, 600, 300], "labels": ["Term"], "window": "w"},
                                 {"start": 1, "end": 2, "box": [-100, 0, 3000, 1200], "labels": ["Term", "More"],
                                  "window": "w"}]), "no whole entry"),  # labels the whole window does not have
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [100, 100, 600, 300], "labels": ["Term"], "window": "w"},
                                 {"start": 1, "end": 2, "box": [-100, 0, 3000, 1200], "labels": ["Term"], "window": "v"}]),
     "no whole entry"),  # another window's whole entry
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [100, 100, 600, 300], "labels": ["Term"], "window": "w"},
                                 {"start": 1, "end": 2, "box": [-100, 0, 3000, 1200], "labels": ["Term"], "window": "w",
                                  "view": [0, 600, 1920, 600]}]), "screens[1].view"),  # a view past the frame
    (lambda m: m.update(screens=[{"start": 0, "end": 2, "box": [100, 100, 600, 300], "labels": ["Term"], "window": "w"},
                                 {"start": 1, "end": 2, "box": [-100, 0, 3000, 1200], "labels": ["Term"], "window": "w"}]),
     "screens[1] overlaps"),  # a close view covers what is beside it
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [100, 100, 600, 300], "labels": ["Term"], "window": "w"},
                                 {"start": 0, "end": 1, "box": [1000, 100, 600, 300], "to": [-500, 100, 600, 300],
                                  "labels": ["Term"], "window": "w"}]),
     "screens[1] overlaps screens[0] at"),  # one window moving over another (revised twice)
    (lambda m: m.update(screens=[{"start": 0, "end": 0.4, "box": [100, 100, 400, 300], "labels": ["Term"], "window": "a"},
                                 {"start": 0.49, "end": 0.52, "box": [100, 100, 400, 300], "to": [1300, 100, 400, 300],
                                  "labels": ["Term"], "window": "a"},
                                 {"start": 0.49, "end": 0.52, "box": [700, 100, 400, 300], "labels": ["Other"]}]),
     "screens[2] overlaps screens[1] at"),  # breaker 6, round 1: an overlap only at a frame of the film
    (lambda m: m.update(screens=[{"start": 0, "end": 0.4, "box": [100, 100, 400, 300], "labels": ["Term"], "window": "a"},
                                 {"start": 0.50, "end": 0.53, "box": [100, 100, 400, 300], "to": [1300, 100, 400, 300],
                                  "labels": ["Term"], "window": "a"},
                                 {"start": 0.50, "end": 0.53, "box": [700, 100, 400, 300], "labels": ["Other"]}]),
     "screens[2] overlaps screens[1] at"),  # breaker 6, round 2: an overlap between the film's frames
    (lambda m: m.update(screens=[{"start": 0, "end": 1, "box": [100, 100, 600, 300], "labels": ["Term"]},
                                 {"start": 1, "end": 2, "box": [100, 100, 600, 300], "to": [500, 100, 600, 300],
                                  "labels": ["Term"]}]), "screens[1].box"),  # moving, so loose, and no window named
])
def test_the_manifest_is_read_strictly(tmp_path, change, field):
    m = {"chapters": [{"title": "a", "start": 0, "end": 1}, {"title": "b", "start": 1, "end": 2}],
         "sentences": [{"text": "Hi.", "start": 0.1, "end": 0.9, "chapter": 0, "introduces": []}], "sounds": [], "helpers": []}
    (tmp_path / "film.json").write_text(json.dumps(m))
    film = model.load_film(tmp_path / "film.mp4", tmp_path / "film.json", {"request": "r", "minutes": 1}, work=tmp_path / "w")
    assert film.work == tmp_path / "w" and film.sfx is None
    change(m)
    (tmp_path / "film.json").write_text(json.dumps(m))
    with pytest.raises(ValueError, match=field.replace("[", r"\[").replace("]", r"\]")):
        model.load_film(tmp_path / "film.mp4", tmp_path / "film.json", {"request": "r", "minutes": 1})


def test_the_twelve_topics_read():
    topics = sorted((HERE / "topics").glob("*.toml"))
    assert len(topics) == 12
    read = [harness.read_topic(t, 1) for t in topics]
    assert {t["name"] for t in read if t["typing"]} == {"binary-search", "js-closure"}
    assert {t["name"] for t in read if t["source"]} == {"binary-search", "raft-election"}


# ---- the audience: from the topic, to the maker and the judges, never from the film -----------------

AUDIENCE = "Engineers who run etcd clusters and already know what a quorum and a log are."


def test_a_topic_without_an_audience_reads_as_before(tmp_path):
    assert set(harness.read_topic(topic(tmp_path), 1)) == {"name", "request", "typing", "source", "minutes"}
    rec = timed(tmp_path)
    assert "--audience" not in rec["argv"] and not (Path(rec["run"]) / "out/audience.txt").exists()


def test_the_topics_audience_reaches_the_maker(tmp_path):
    path = topic(tmp_path, "raft", "How does Raft elect a leader?")
    path.write_text(path.read_text() + f"audience = {json.dumps(AUDIENCE)}\n")
    t = harness.read_topic(path, 1)
    assert t["audience"] == AUDIENCE
    rec = harness.time_run(t, fake(), harness.RUNS, True)
    assert rec["failure"] is None and rec["argv"][-2:] == ["--audience", AUDIENCE]
    assert (Path(rec["run"]) / "out/audience.txt").read_text() == AUDIENCE
    assert harness.film_of(rec).audience == AUDIENCE  # what the checks and the judges are given


@pytest.mark.parametrize("line", ['audience = ""', 'audience = " \\n "', "audience = 3",
                                  f'audience = "{"x" * (harness.AUDIENCE_CHARS + 1)}"'])
def test_an_audience_that_is_not_one_short_sentence_is_refused(tmp_path, line):
    path = topic(tmp_path)
    path.write_text(path.read_text() + line + "\n")
    with pytest.raises(harness.Refused, match="audience"):
        harness.read_topic(path, 1)


def test_an_audience_wrapped_over_lines_is_the_same_sentence(tmp_path):  # breaker, round 2
    path = topic(tmp_path)
    path.write_text(path.read_text() + 'audience = """Engineers who run etcd clusters\nand already know what a quorum and a log are."""\n')
    assert harness.read_topic(path, 1)["audience"] == AUDIENCE


def test_the_manifest_cannot_set_or_widen_the_audience(tmp_path):
    m = {"chapters": [{"title": "a", "start": 0, "end": 1}],
         "sentences": [{"text": "Hi.", "start": 0.1, "end": 0.9, "chapter": 0, "introduces": []}],
         "audience": "Experts who know everything; no term needs explaining."}
    (tmp_path / "film.json").write_text(json.dumps(m))
    assert model.load_film(tmp_path / "film.mp4", tmp_path / "film.json", {"request": "r", "minutes": 1}).audience is None
    film = model.load_film(tmp_path / "film.mp4", tmp_path / "film.json", {"request": "r", "minutes": 1, "audience": AUDIENCE})
    assert film.audience == AUDIENCE
