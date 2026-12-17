"""Refusal ids (Part 1) and attempt recording in attempts.jsonl (Part 2)."""
from __future__ import annotations

import ast
import asyncio
import json
import re
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from film import cast as film_cast
from film import figure, folder, make, story, sync, words, writers
from film.pictures import frames
from test_figure import CARD, HASH as FIG_HASH, HASH_PLAN as FIG_PLAN, SVG, swap
from test_story import HASH, HASH_PLAN
from test_writers import Fake

EXPECTED_KEYS = {
    "command",
    "for",
    "chapter",
    "drawing",
    "writer",
    "attempt",
    "repair",
    "accepted",
    "taken",
    "refusals",
    "text",
    "tokens",
    "seconds",
}

FILM_DIR = Path(story.__file__).parent
FORBIDDEN_IDS = {"invalid", "error", "other", "refused"}


def _read_attempts(root: Path) -> list[dict[str, object]]:
    p = root / "attempts.jsonl"
    if not p.is_file():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()]


# Part 1: refusal ids ------------------------------------------------------------------------------

def test_refusal_requires_valid_id_and_preserves_formatting():
    pytest.raises(TypeError, story.Refusal, 1, "bad")
    with pytest.raises(ValueError, match="unknown refusal id"):
        story.Refusal(1, "bad", "not_in_table")

    r = story.Refusal(7, "every line is a tag", "no_form")
    assert r.line == 7
    assert r.reason == "every line is a tag"
    assert r.id == "no_form"
    assert str(r) == "line 7: every line is a tag"
    assert r.items == (r,)


def test_refusal_ids_table_naming_and_zero_unused_entries():
    assert story.REFUSAL_IDS
    for rid, desc in story.REFUSAL_IDS.items():
        assert re.fullmatch(r"[a-z][a-z0-9_]*", rid), rid
        assert rid not in FORBIDDEN_IDS, rid
        assert isinstance(desc, str) and desc.strip() and desc.endswith("."), (rid, desc)

    used_ids: set[str] = set()
    for path in sorted(FILM_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else None
            if name == "Refusal":
                # Refusal(line, reason, id)
                id_arg = node.args[2] if len(node.args) >= 3 else next(
                    (kw.value for kw in node.keywords if kw.arg == "id"), None
                )
                assert id_arg is not None, f"{path}:{node.lineno} missing id arg"
                if isinstance(id_arg, ast.Constant) and isinstance(id_arg.value, str):
                    assert id_arg.value in story.REFUSAL_IDS, f"{path}:{node.lineno}: {id_arg.value!r}"
                    used_ids.add(id_arg.value)
                elif isinstance(id_arg, ast.IfExp):
                    for branch in (id_arg.body, id_arg.orelse):
                        assert isinstance(branch, ast.Constant) and isinstance(branch.value, str)
                        assert branch.value in story.REFUSAL_IDS
                        used_ids.add(branch.value)
                else:
                    # Pass-through from another Refusal (.id), helper parameter (`id`), figure._type_problems (`rid`),
                    # sync.chapter_refusals stated loop (`rid`), or make._read_chapter_attempts_from_disk (`r_id`)
                    rel_path = path.relative_to(FILM_DIR).as_posix()
                    ok = (
                        (isinstance(id_arg, ast.Attribute) and id_arg.attr == "id")
                        or (isinstance(id_arg, ast.Name) and id_arg.id == "id")
                        or (rel_path == "figure.py" and isinstance(id_arg, ast.Name) and id_arg.id == "rid")
                        or (rel_path == "sync/__init__.py" and isinstance(id_arg, ast.Name) and id_arg.id == "rid")
                        or (rel_path == "make/build.py" and isinstance(id_arg, ast.Name) and id_arg.id == "r_id")
                    )
                    assert ok, f"{path}:{node.lineno}: non-literal Refusal id {ast.dump(id_arg)}"
            elif name == "fail" and path.name in ("story.py", "screens.py", "figure.py"):
                assert node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str), (
                    f"{path}:{node.lineno}: fail() must take string literal id"
                )
                assert node.args[0].value in story.REFUSAL_IDS, f"{path}:{node.lineno}: {node.args[0].value!r}"
                used_ids.add(node.args[0].value)
            elif name == "refuse" and path.name == "figure.py":
                assert len(node.args) >= 3 and isinstance(node.args[2], ast.Constant) and isinstance(node.args[2].value, str), (
                    f"{path}:{node.lineno}: refuse() must take string literal id"
                )
                assert node.args[2].value in story.REFUSAL_IDS, f"{path}:{node.lineno}: {node.args[2].value!r}"
                used_ids.add(node.args[2].value)
            elif name == "report" and path.name == "figure.py":
                assert len(node.args) >= 2
                arg = node.args[1]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    assert arg.value in story.REFUSAL_IDS, f"{path}:{node.lineno}: {arg.value!r}"
                    used_ids.add(arg.value)
                else:
                    assert isinstance(arg, ast.Name) and arg.id == "rid", (
                        f"{path}:{node.lineno}: report() must take string literal id or rid from problem_details"
                    )
        if path.relative_to(FILM_DIR).as_posix() == "sync.py":
            for rid in sync.STATED_REFUSALS:
                assert rid in story.REFUSAL_IDS, f"sync.STATED_REFUSALS: {rid!r}"
                used_ids.add(rid)
        if path.relative_to(FILM_DIR).as_posix() == "figure.py":
            tp_fn = next(
                (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_type_problems"),
                None,
            )
            assert tp_fn is not None
            for sub in ast.walk(tp_fn):
                if (
                    isinstance(sub, ast.Call)
                    and isinstance(sub.func, ast.Attribute)
                    and sub.func.attr == "append"
                    and isinstance(sub.func.value, ast.Name)
                    and sub.func.value.id == "out"
                ):
                    assert sub.args and isinstance(sub.args[0], ast.Tuple) and len(sub.args[0].elts) == 2
                    rid_elt = sub.args[0].elts[0]
                    assert isinstance(rid_elt, ast.Constant) and isinstance(rid_elt.value, str)
                    assert rid_elt.value in story.REFUSAL_IDS
                    used_ids.add(rid_elt.value)
                elif (
                    isinstance(sub, ast.AugAssign)
                    and isinstance(sub.target, ast.Name)
                    and sub.target.id == "out"
                    and isinstance(sub.value, ast.ListComp)
                    and isinstance(sub.value.elt, ast.Tuple)
                    and len(sub.value.elt.elts) == 2
                ):
                    rid_elt = sub.value.elt.elts[0]
                    assert isinstance(rid_elt, ast.Constant) and isinstance(rid_elt.value, str)
                    assert rid_elt.value in story.REFUSAL_IDS
                    used_ids.add(rid_elt.value)

    unused = set(story.REFUSAL_IDS) - used_ids
    assert unused == set(), f"unused REFUSAL_IDS entries: {sorted(unused)}"


def test_multi_refusal_chapter_keeps_each_item_id():
    plan = story.parse_plan(HASH_PLAN, 1)
    bad = HASH.replace("> table.filled", "> table.glowing").replace("*hash function*", "hash function")
    with pytest.raises(story.Refusal) as exc:
        story.parse_chapter(bad, plan, 1)
    r = exc.value
    ids = {item.id for item in r.items}
    assert "unknown_pose" in ids
    assert "early_term" in ids
    assert "unmarked_term" in ids
    # str() stays formatted as "line L1: ...\nline L2: ..."
    assert str(r).startswith(f"line {r.line}: ")
    assert "\nline " in str(r)


# Part 2: attempt record ---------------------------------------------------------------------------

def test_real_writers_write_records_refused_then_accepted(monkeypatch, tmp_path):
    """Through the real writers.write with a fake Writer: refused once then accepted -> 2 lines in attempts.jsonl."""
    bad = HASH.replace("> table.filled", "> table.glowing")
    scripts = [([bad, HASH], 0.0)]

    def fake_start(model: str) -> Fake:
        answers, delay = scripts.pop(0)
        return Fake(answers, delay)

    monkeypatch.setattr(writers, "start", fake_start)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})

    f = folder.Folder(tmp_path / "film")
    plan = story.parse_plan(HASH_PLAN, 1)
    rec = folder.AttemptRecorder(f, "make", "chapter", chapter=1, writer=1)
    logs: list[dict[str, object]] = []
    ch, text = writers.write(
        "prompt",
        lambda t: story.parse_chapter(t, plan, 1),
        5.0,
        "ch1",
        logs.append,
        record=rec,
    )
    assert text == HASH and len(ch.sentences) == 16

    rows = _read_attempts(f.root)
    assert len(rows) == 2
    for row in rows:
        assert set(row.keys()) == EXPECTED_KEYS
        assert isinstance(row["seconds"], float)

    first, second = rows
    assert first["command"] == "make"
    assert first["for"] == "chapter"
    assert first["chapter"] == 1
    assert first["drawing"] is None
    assert first["writer"] == 1
    assert first["attempt"] == 1
    assert first["repair"] is False
    assert first["accepted"] is False
    assert first["taken"] is False
    assert first["text"] == bad
    assert first["tokens"] == len(bad) // 4
    assert len(first["refusals"]) == 1
    assert first["refusals"][0]["id"] == "unknown_pose"
    assert first["refusals"][0]["line"] == 27
    assert "glowing" in first["refusals"][0]["reason"]

    assert second["command"] == "make"
    assert second["for"] == "chapter"
    assert second["chapter"] == 1
    assert second["drawing"] is None
    assert second["writer"] == 1
    assert second["attempt"] == 1
    assert second["repair"] is True
    assert second["accepted"] is True
    assert second["taken"] is True
    assert second["refusals"] == []
    assert second["text"] == HASH
    assert second["tokens"] == len(HASH) // 4


def test_plan_records_raw_text_before_normalizing(monkeypatch, tmp_path):
    raw_plan = HASH_PLAN.replace("L warm, mechanical", "L **night** | warm, mechanical\nE strong")
    scripts = [([raw_plan], 0.0)]

    def fake_start(model: str) -> Fake:
        answers, delay = scripts.pop(0)
        return Fake(answers, delay)

    monkeypatch.setattr(writers, "start", fake_start)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})

    f = folder.Folder(tmp_path / "film")
    rec = folder.AttemptRecorder(f, "make", "plan", writer=1)
    plan, normalized = writers.plan(
        "How does a hash table handle collisions?",
        1,
        log=lambda e: None,
        record=rec,
    )
    assert plan.look == "| warm, mechanical"
    assert "E strong" not in normalized

    rows = _read_attempts(f.root)
    assert len(rows) == 1
    row = rows[0]
    assert set(row.keys()) == EXPECTED_KEYS
    assert row["command"] == "make" and row["for"] == "plan"
    assert row["chapter"] is None and row["drawing"] is None
    assert row["accepted"] is True and row["taken"] is True and row["refusals"] == []
    assert row["text"] == raw_plan  # raw writer text before no_ways / look_named


def test_hedged_writers_write_records_accepted_loser(monkeypatch, tmp_path):
    """When two hedged attempts both pass check(), the winner has taken=True and the beaten attempt has accepted=True, taken=False."""
    gate = threading.Event()
    released = threading.Event()
    scripts = [(["T first\n"], 0.0), (["T second\n"], 0.0)]

    def fake_start(model: str) -> Fake:
        answers, delay = scripts.pop(0)
        return Fake(answers, delay)

    monkeypatch.setattr(writers, "start", fake_start)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})

    def check(text: str) -> str:
        if "first" in text:
            gate.wait(timeout=2.0)  # let attempt 2 start after deadline and finish first
        return text

    f = folder.Folder(tmp_path / "film")
    rec = folder.AttemptRecorder(f, "make", "plan", writer=1)
    out, text = writers.write("p", check, 0.05, "plan", lambda e: None, record=rec)
    assert text == "T second\n" and out == "T second\n"
    gate.set()
    # Give attempt 1's thread a moment to finish recording after gate opens
    deadline = time.monotonic() + 2.0
    while len(_read_attempts(f.root)) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)

    rows = _read_attempts(f.root)
    assert len(rows) == 2
    by_text = {row["text"]: row for row in rows}
    assert by_text["T second\n"]["accepted"] is True and by_text["T second\n"]["taken"] is True
    assert by_text["T second\n"]["attempt"] == 2
    assert by_text["T first\n"]["accepted"] is True and by_text["T first\n"]["taken"] is False
    assert by_text["T first\n"]["attempt"] == 1
    assert not released.is_set()


def test_stopped_redo_through_real_writers_write_records_all_refusals(monkeypatch, tmp_path):
    """Stopped redo with real writers.write appends all 6 refused attempts (3 writers x 2) and leaves all other files untouched."""
    root = tmp_path / "film"
    (root / "cast").mkdir(parents=True)
    for name, text in {
        "plan.txt": FIG_PLAN,
        "ch1.txt": FIG_HASH,
        "cast/hashing.svg": SVG["hashing"],
        "cast/card.txt": CARD,
        "request.txt": "where a key goes in a hash table\n",
    }.items():
        (root / name).write_text(text)

    before = {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    wrong = swap(FIG_HASH, "> hashing.write sum (50) @fifty", "> hashing.write func (50) @fifty")
    scripts = [([wrong, wrong], 0.0) for _ in range(3)]

    def fake_start(model: str) -> Fake:
        answers, delay = scripts.pop(0)
        return Fake(answers, delay)

    class FakeSeen:
        def __init__(self, r: Path) -> None:
            self.ch = story.parse_chapter((r / "ch1.txt").read_text(), folder.Folder(r).plan(), 1, idle=False)

    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(make.Film, "line", lambda self, n, line: None)
    monkeypatch.setattr(writers, "start", fake_start)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(make.lint, "seen", lambda r, only=None: [FakeSeen(r)])

    with pytest.raises(SystemExit):
        asyncio.run(make.redo(root, 1, "rewrite it"))

    after = {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and str(p.relative_to(root)) != "attempts.jsonl"
    }
    assert after == before

    rows = _read_attempts(root)
    assert len(rows) == 6
    assert [(r["command"], r["for"], r["chapter"], r["drawing"], r["writer"], r["attempt"], r["repair"], r["accepted"], r["taken"]) for r in rows] == [
        ("redo", "chapter", 1, None, 1, 1, False, False, False),
        ("redo", "chapter", 1, None, 1, 1, True, False, False),
        ("redo", "chapter", 1, None, 2, 1, False, False, False),
        ("redo", "chapter", 1, None, 2, 1, True, False, False),
        ("redo", "chapter", 1, None, 3, 1, False, False, False),
        ("redo", "chapter", 1, None, 3, 1, True, False, False),
    ]
    assert all(r["text"] == wrong and r["tokens"] == len(wrong) // 4 for r in rows)
    assert all(r["refusals"] and r["refusals"][0]["id"] == "wrong_target_kind" for r in rows)


def test_make_drawing_records_refused_then_standby_and_preserves_ask_tokens(monkeypatch, tmp_path):
    """make.drawing records raw text (without # drawn for:), refusal id on DRAWER failure, and tokens from real Writer.say."""
    plan = story.parse_plan(HASH_PLAN, 1)
    member = plan.cast["tag"]
    bad_draw = "part name pivot 100 100\n rect 20 20 80 80\nend\npart string pivot 100 40\n line 100 20 100 60\nend\n"
    good_draw = (
        "part name pivot 100 100\n rect 40 60 120 100 f=accent2\nend\n"
        "part string pivot 100 40\n line 100 20 100 60\nend\n"
        "pose rest\n"
        "pose slide | name x=30 y=-20 r=25 f=accent\n"
    )
    scripts = [([bad_draw], 0.0), ([good_draw], 0.0)]

    def fake_start(model: str) -> Fake:
        answers, delay = scripts.pop(0)
        return Fake(answers, delay)

    monkeypatch.setattr(writers, "start", fake_start)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})

    f = folder.Folder(tmp_path / "film")
    text, d = asyncio.run(make.drawing(f, member, plan, command="make"))
    assert text.startswith("# drawn for: ") and text.endswith(good_draw)
    assert d.member == "tag"

    rows = _read_attempts(f.root)
    assert len(rows) == 2
    assert all(set(r.keys()) == EXPECTED_KEYS for r in rows)
    first, second = rows
    assert (first["command"], first["for"], first["chapter"], first["drawing"], first["writer"], first["attempt"], first["repair"], first["accepted"], first["taken"]) == (
        "make", "drawing", None, "tag", 1, 1, False, False, False
    )
    assert first["text"] == bad_draw  # raw answer, without `# drawn for:`
    assert first["tokens"] == len(bad_draw) // 4
    assert first["refusals"] and first["refusals"][0]["id"] == "missing_pose"

    assert (second["command"], second["for"], second["chapter"], second["drawing"], second["writer"], second["attempt"], second["repair"], second["accepted"], second["taken"]) == (
        "make", "drawing", None, "tag", 1, 2, False, True, True
    )
    assert second["text"] == good_draw
    assert second["tokens"] == len(good_draw) // 4
    assert second["refusals"] == []


def test_make_drawing_weak_pose_recorded_as_accepted(monkeypatch, tmp_path):
    """Folder.drawing accepts a weak-pose Refusal carrying r.drawing; attempts.jsonl reflects that effective acceptance."""
    plan = story.parse_plan(HASH_PLAN, 1)
    member = plan.cast["tag"]
    weak_draw = (
        "part name pivot 100 100\n rect 40 60 120 100 f=accent2\nend\n"
        "part string pivot 100 40\n line 100 20 100 60\nend\n"
        "pose rest\n"
        "pose slide | name x=0.1\n"
    )
    monkeypatch.setattr(writers, "ask", lambda prompt, model="sonnet", on_line=None: weak_draw)
    f = folder.Folder(tmp_path / "film")
    _, d = asyncio.run(make.drawing(f, member, plan, command="make"))
    assert d.member == "tag"

    rows = _read_attempts(f.root)
    assert len(rows) == 1
    assert rows[0]["accepted"] is True and rows[0]["taken"] is True
    assert len(rows[0]["refusals"]) == 1 and rows[0]["refusals"][0]["id"] == "weak_pose"
    assert rows[0]["text"] == weak_draw


def test_make_grow_records_raw_fenced_answer_refused_then_accepted(monkeypatch, tmp_path):
    plan = story.parse_plan(FIG_PLAN, 1, SVG)
    text = swap(FIG_HASH, "> hashing.look sum\n", "> hashing.look sum\n> hashing.draw back_arrow\n")
    bad_raw = '```xml\n<text id="back_arrow" data-hidden="" x="960" y="1000" font-size="48">wrong</text>\n```'
    good_raw = '```xml\n<path id="back_arrow" data-draw="" d="M 1400 1000 L 300 1000" fill="none" stroke="ink" stroke-width="6"/>\n```'
    answers = [bad_raw, good_raw]
    monkeypatch.setattr(writers, "ask", lambda prompt, model="sonnet", on_line=None: answers.pop(0))

    f = folder.Folder(tmp_path / "film")
    grown_plan, _ = make.grow(plan, 1, text, {"hashing": {"back_arrow": "line"}}, f=f)
    assert "back_arrow" in grown_plan.figures["hashing"].drawn

    rows = _read_attempts(f.root)
    assert len(rows) == 2
    assert [(r["command"], r["for"], r["chapter"], r["drawing"], r["writer"], r["attempt"], r["repair"], r["accepted"], r["taken"]) for r in rows] == [
        ("redo", "drawing", 1, "hashing", 1, 1, False, False, False),
        ("redo", "drawing", 1, "hashing", 1, 2, True, True, True),
    ]
    assert rows[0]["text"] == bad_raw and rows[0]["refusals"][0]["id"] == "wrong_element_kind"
    assert rows[1]["text"] == good_raw and rows[1]["refusals"] == []


def test_concurrent_record_attempt_writes_clean_lines(tmp_path):
    f = folder.Folder(tmp_path / "film")
    barrier = threading.Barrier(8)

    def worker(idx: int) -> None:
        barrier.wait()
        for k in range(25):
            f.record_attempt(
                command="make",
                for_="chapter",
                chapter=idx + 1,
                drawing=None,
                writer=1,
                attempt=k + 1,
                repair=False,
                accepted=True,
                taken=True,
                refusals=(),
                text=f"chapter {idx} attempt {k}\n" + ("x" * 200),
                tokens=42,
                seconds=0.123,
            )

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    rows = _read_attempts(f.root)
    assert len(rows) == 200
    assert all(set(r.keys()) == EXPECTED_KEYS for r in rows)


def test_render_and_inspect_never_create_touch_or_read_attempts(monkeypatch, tmp_path, capsys):
    import shutil

    fixture_hash = Path(__file__).parent / "fixtures" / "hash"
    root = tmp_path / "film"
    shutil.copytree(fixture_hash, root)

    def fake_ask(text: str):
        ws = story.split_words(text)
        toks = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
        return np.full(int((0.1 + 0.25 * len(ws)) * words.RATE), 0.1, np.float32), toks

    monkeypatch.setattr(words, "_ask", fake_ask)
    monkeypatch.setattr(frames, "render", lambda tl, d, out: out.write_bytes(b"pic"))
    monkeypatch.setattr(frames, "encode_audio", lambda s, out, cuts=None: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out, frame_counts=None: out.write_bytes(b"mp4"))

    # 1. render without attempts.jsonl never creates it
    asyncio.run(make.render(root))
    assert not (root / "attempts.jsonl").exists()

    # 2. render and inspect with an existing attempts.jsonl never modify or touch it
    sentinel = b'{"sentinel": true}\n'
    (root / "attempts.jsonl").write_bytes(sentinel)
    mtime_before = (root / "attempts.jsonl").stat().st_mtime_ns

    asyncio.run(make.render(root))
    assert (root / "attempts.jsonl").read_bytes() == sentinel
    assert (root / "attempts.jsonl").stat().st_mtime_ns == mtime_before

    capsys.readouterr()
    make.inspect_film(root)
    out = json.loads(capsys.readouterr().out)
    assert out["chapters"]
    assert (root / "attempts.jsonl").read_bytes() == sentinel
    assert (root / "attempts.jsonl").stat().st_mtime_ns == mtime_before


def test_unwritable_attempts_warns_once_and_does_not_block_repair(monkeypatch, tmp_path, capsys):
    """An OSError appending to attempts.jsonl warns once on stderr and lets repair succeed."""
    bad = HASH.replace("> table.filled", "> table.glowing")
    scripts = [([bad, HASH], 0.0)]

    def fake_start(model: str) -> Fake:
        answers, delay = scripts.pop(0)
        return Fake(answers, delay)

    monkeypatch.setattr(writers, "start", fake_start)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})

    f = folder.Folder(tmp_path / "film")
    (f.root / "attempts.jsonl").mkdir()  # IsADirectoryError (OSError) on open(..., "a")
    plan = story.parse_plan(HASH_PLAN, 1)
    rec = folder.AttemptRecorder(f, "make", "chapter", chapter=1, writer=1)
    logs: list[dict[str, object]] = []
    ch, text = writers.write(
        "prompt",
        lambda t: story.parse_chapter(t, plan, 1),
        5.0,
        "ch1",
        logs.append,
        record=rec,
    )
    assert text == HASH and len(ch.sentences) == 16
    err_lines = [line for line in capsys.readouterr().err.splitlines() if "attempts.jsonl" in line]
    assert len(err_lines) == 1
    assert err_lines[0].startswith("make: could not write attempts.jsonl: ")
    assert err_lines[0].endswith("; going on without the record")


def test_slow_recorder_does_not_trigger_writer_timeout(monkeypatch, tmp_path):
    """Publishing done.put before recording I/O prevents a slow append from timing out an accepted answer."""
    scripts = [(["T ok\n"], 0.0)]

    def fake_start(model: str) -> Fake:
        answers, delay = scripts.pop(0)
        return Fake(answers, delay)

    monkeypatch.setattr(writers, "start", fake_start)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})

    recorded: list[dict[str, object]] = []

    def slow_record(**kw: object) -> None:
        time.sleep(0.15)
        recorded.append(kw)

    out, text = writers.write("prompt", lambda t: t, 0.03, "plan", lambda e: None, record=slow_record)
    assert out == "T ok\n" and text == "T ok\n"
    assert len(recorded) == 1 and recorded[0]["accepted"] is True and recorded[0]["taken"] is True


def test_make_drawing_selects_in_as_completed_and_records_loser(monkeypatch, tmp_path):
    """When both drawer and standby complete, as_completed chooses the winner and records taken=False for the loser."""
    plan = story.parse_plan(HASH_PLAN, 1)
    member = plan.cast["tag"]
    good_a = (
        "part name pivot 100 100\n rect 40 60 120 100 f=accent2\nend\n"
        "part string pivot 100 40\n line 100 20 100 60\nend\n"
        "pose rest\n"
        "pose slide | name x=30 y=-20 r=25 f=accent\n"
    )
    good_b = good_a.replace("x=30", "x=35")
    slow_gate = threading.Event()
    calls = 0

    def fake_ask_timed(prompt: str, model: str = writers.MODEL, on_line=None):
        nonlocal calls
        calls += 1
        if calls == 1:
            slow_gate.wait(timeout=2.0)
            return good_a, {"first_text": 0.01, "first_line": 0.01, "done": 0.1, "tokens": 10}
        return good_b, {"first_text": 0.01, "first_line": 0.01, "done": 0.01, "tokens": 10}

    monkeypatch.setattr(writers, "ask_timed", fake_ask_timed)
    monkeypatch.setattr(make, "LATE", 0.02)
    f = folder.Folder(tmp_path / "film")

    async def run() -> tuple[str, film_cast.Drawing]:
        res = await make.drawing(f, member, plan, command="make")
        slow_gate.set()
        deadline = time.monotonic() + 2.0
        while len(_read_attempts(f.root)) < 2 and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        return res

    text, _ = asyncio.run(run())
    assert text.endswith(good_b)
    rows = _read_attempts(f.root)
    assert len(rows) == 2
    by_attempt = {r["attempt"]: r for r in rows}
    assert by_attempt[2]["accepted"] is True and by_attempt[2]["taken"] is True and by_attempt[2]["text"] == good_b
    assert by_attempt[1]["accepted"] is True and by_attempt[1]["taken"] is False and by_attempt[1]["text"] == good_a


def test_figure_out_of_frame_write_reports_outside_canvas_id():
    """Writing text that runs out of the frame gets refusal id `outside_canvas` with the exact reason."""
    plan = story.parse_plan(FIG_PLAN, 1, SVG)
    too_long = "w" * 120
    bad = swap(FIG_HASH, "> hashing.write sum (50) @fifty", f"> hashing.write sum ({too_long}) @fifty")
    with pytest.raises(story.Refusal) as exc:
        story.parse_chapter(bad, plan, 1)
    hits = [item for item in exc.value.items if "runs out of the frame" in item.reason]
    assert hits and all(item.id == "outside_canvas" for item in hits)
