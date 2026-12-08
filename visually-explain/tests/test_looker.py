"""Tests for the looker (`film/looker.py`): frame selection, sheets, prompt text, strict parsing,
repair and fallback, notes selection, keep-or-revert rule, `looks.jsonl`/`faults.txt`, `--listen`
merging and refusal, and the `film look` subcommand. Never calls a real language model or `agy`."""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from film import cast, looker, make, story, words, writers
from film.pictures import frames, stage
from language import fake_looker
from test_story import HASH, HASH_PLAN

FIXTURES = Path(__file__).parent / "fixtures" / "looks"
FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _hash_chapter_and_timeline() -> tuple[story.Plan, story.Chapter, stage.Timeline, list[words.Spoken]]:
    plan = story.parse_plan(HASH_PLAN, 1)
    ch = story.parse_chapter(HASH, plan, 1)
    spans: list[tuple[float, float]] = []
    spoken: list[words.Spoken] = []
    t = 1.0
    for sen in ch.sentences:
        dur = max(1.2, 0.35 * len(sen.words))
        spans.append((t, t + dur))
        step = dur / max(len(sen.words), 1)
        starts = tuple(i * step for i in range(len(sen.words)))
        ends = tuple((i + 1) * step for i in range(len(sen.words)))
        spoken.append(words.Spoken(np.zeros(2400, np.float32), starts, ends))
        t += dur + 0.6
    tl = stage.Timeline(
        seconds=t + 2.0,
        sentences=tuple(spans),
        keys=(),
        look=cast.look(plan),
        tracks=(),
    )
    return plan, ch, tl, spoken


def _svg(tag: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
        f'<rect width="1920" height="1080" fill="#111"/><text x="960" y="540">{tag}</text></svg>'
    )


# --- Section 1: frames chosen, sheets, and prompt text -------------------------------------------

def test_choose_frames_picks_start_mid_end_and_cues_and_drops_identical_svgs():
    plan = story.parse_plan(HASH_PLAN, 1)
    # Build a 3-sentence synthetic chapter:
    # s1: cued Pose (changes mid-sentence)
    # s2: Hold (completely static: start, mid, end have identical SVG -> only start kept)
    # s3: identical SVG to s2's start, followed by a change at end (not dropped across sentence boundary)
    ch = story.Chapter(
        n=1,
        beats=("b1",),
        sentences=(
            story.Sentence(
                text="We slide the tag now.",
                words=("We", "slide", "the", "tag", "now"),
                introduces=(),
                changes=(
                    story.Pose(
                        story.InstanceName(story.MemberId("tag")),
                        story.PoseName("slide"),
                        cue=1,
                    ),
                ),
                beat=0,
            ),
            story.Sentence(
                text="Everything stays still here.",
                words=("Everything", "stays", "still", "here"),
                introduces=(),
                changes=(story.Hold(),),
                beat=0,
            ),
            story.Sentence(
                text="Then the table fills up.",
                words=("Then", "the", "table", "fills", "up"),
                introduces=(),
                changes=(
                    story.Pose(
                        story.InstanceName(story.MemberId("table")),
                        story.PoseName("filled"),
                        cue=3,
                    ),
                ),
                beat=0,
            ),
        ),
    )
    spoken = [
        words.Spoken(np.zeros(100, np.float32), (0.0, 0.4, 0.8, 1.2, 1.6), (0.4, 0.8, 1.2, 1.6, 2.0)),
        words.Spoken(np.zeros(100, np.float32), (0.0, 0.5, 1.0, 1.5), (0.5, 1.0, 1.5, 2.0)),
        words.Spoken(np.zeros(100, np.float32), (0.0, 0.5, 1.0, 1.5, 2.0), (0.5, 1.0, 1.5, 2.0, 2.5)),
    ]
    tl = stage.Timeline(
        seconds=12.0,
        sentences=((1.0, 3.0), (4.0, 6.0), (7.0, 9.5)),
        keys=(),
        look=cast.look(plan),
        tracks=(),
    )

    # Frame renderer where:
    # - s1 (1.0-3.0s): changes at t=1.9s (pose cue 1.4 + POSE 0.5), changes again at t=2.5s
    # - s2 (4.0-6.0s): completely constant SVG ("static-s2")
    # - s3 (7.0-9.5s): starts with same SVG ("static-s2"), changes after cue 8.5 + 0.5 = 9.0s
    def fake_frame(_tl: stage.Timeline, _d: dict[str, cast.Drawing], i: int) -> str:
        t = i / stage.FPS
        if t < 1.89:
            return _svg("s1-before")
        if t < 2.5:
            return _svg("s1-after-pose")
        if t < 3.5:
            return _svg("s1-end")
        if t < 8.99:
            return _svg("static-s2")
        return _svg("s3-after-fill")

    samples = looker.choose_frames(ch, tl, {}, spoken, frame_fn=fake_frame)
    by_s: dict[int, list[looker.SampleFrame]] = {}
    for s in samples:
        by_s.setdefault(s.sentence, []).append(s)

    # Sentence 1: start (1.0s), cue (1.4 + 0.5 = 1.9s), end (3.0s); mid (2.0s) has same SVG as cue -> dropped.
    assert [(s.tag, round(s.time, 1)) for s in by_s[1]] == [("start", 1.0), ("cue", 1.9), ("end", 3.0)]
    assert [s.label for s in by_s[1]] == ["s1 1.0s start", "s1 1.9s cue", "s1 3.0s end"]

    # Sentence 2: Hold + constant SVG -> mid and end dropped, only start kept.
    assert [(s.tag, round(s.time, 1)) for s in by_s[2]] == [("start", 4.0)]

    # Sentence 3: start is NOT dropped even though its SVG matches s2's last frame; cue at 9.0s kept; end (9.5s) matches cue -> dropped.
    assert [(s.tag, round(s.time, 1)) for s in by_s[3]] == [("start", 7.0), ("cue", 9.0)]


def test_labelled_sheet_svg_is_3x2_at_least_640px_wide_with_labels():
    svgs = [_svg(f"f{i}") for i in range(6)]
    labels = [
        "s1 0.6s start",
        "s1 1.1s cue",
        "s1 2.4s end",
        "s2 3.0s start",
        "s2 4.2s mid",
        "s2 5.4s end",
    ]
    sheet_svg = frames.labelled_sheet_svg(svgs, labels)
    for label in labels:
        assert f">{label}</text>" in sheet_svg
    widths = [float(w) for w in re.findall(r'<svg x="[^"]+" y="[^"]+" width="([0-9.]+)"', sheet_svg)]
    assert len(widths) == 6 and all(w >= 640.0 for w in widths)

    with pytest.raises(ValueError, match="at most 6"):
        frames.labelled_sheet_svg([_svg("x")] * 7, [f"s{i}" for i in range(7)])
    with pytest.raises(ValueError, match="labels"):
        frames.labelled_sheet_svg([_svg("x")] * 2, ["s1"])


def test_render_sheets_splits_into_pages_of_at_most_six(monkeypatch, tmp_path):
    written: list[tuple[Path, list[str]]] = []

    def fake_labelled_sheet(svgs, labels, out: Path) -> None:
        written.append((out, list(labels)))
        out.write_bytes(FAKE_PNG)

    monkeypatch.setattr(frames, "labelled_sheet", fake_labelled_sheet)
    samples = [
        looker.SampleFrame(sentence=i + 1, frame=i * 30, time=float(i), tag="start", label=f"s{i + 1} {i:.1f}s start", svg=_svg(str(i)))
        for i in range(8)
    ]
    pages = looker.render_sheets(samples, tmp_path / "sheets", prefix="ch1")
    assert len(pages) == 2
    assert len(pages[0][1]) == 6 and len(pages[1][1]) == 2
    assert [p.name for p, _ in pages] == ["ch1-1.png", "ch1-2.png"]


def test_build_prompt_carries_request_audience_words_times_and_directions():
    _, ch, tl, _ = _hash_chapter_and_timeline()
    prompt = looker.build_prompt(
        ch,
        tl,
        request="How does a hash table handle collisions?",
        audience="a software developer learning data structures",
        sheet_labels=[("ch1-sheet-1.png", ["s1 1.0s start", "s1 1.8s cue"])],
    )
    assert "Request: How does a hash table handle collisions?" in prompt
    assert "Audience: a software developer learning data structures" in prompt
    assert "Chapter: 1" in prompt
    assert "ch1-sheet-1.png: s1 1.0s start, s1 1.8s cue" in prompt
    # Every sentence's number, words, times, and written directions appear in the prompt.
    for k, (sen, (a, b)) in enumerate(zip(ch.sentences, tl.sentences), 1):
        assert f"Sentence {k} ({a:.1f}s-{b:.1f}s): {sen.text}" in prompt
    assert "> tag.slide @file" in prompt
    assert "> tag -> table.slot2 @two" in prompt
    assert "> hasher.compute (2) @two" in prompt
    assert "> hold" in prompt
    # Instructions from film/prompts/look.md are included.
    assert "not_shown" in prompt and "empty_words" in prompt and "Do not judge style or taste" in prompt


# --- Section 2: strict JSON parsing, repair once, and failure without failing the film -----------

def test_parse_answer_parses_valid_fixture_and_rejects_invalid_ones():
    valid = frozenset(range(1, 17))
    faults, clean = looker.parse_answer(_fixture("good_ch1.json"), chapter=1, valid_sentences=valid, allow_voice=False)
    assert len(faults) == 5
    assert faults[0].sentence == 7 and faults[0].category == "not_shown" and faults[0].sure is True
    assert faults[4].sentence == 6 and faults[4].category == "empty_frame" and faults[4].sure is False
    assert clean == (1, 2, 4, 5, 8, 9, 12, 13, 14, 15, 16)

    # Voice fault rejected for silent sheets, allowed for listener.
    with pytest.raises(looker.LookParseError, match="voice"):
        looker.parse_answer(_fixture("bad_voice_from_sheets.json"), chapter=1, valid_sentences=valid, allow_voice=False)
    v_faults, _ = looker.parse_answer(_fixture("listen_ch1.json"), chapter=1, valid_sentences=valid, allow_voice=True)
    assert any(f.category == "voice" for f in v_faults)

    # Bad JSON and bad schema rejected strictly.
    with pytest.raises(looker.LookParseError, match="invalid JSON"):
        looker.parse_answer(_fixture("bad_not_json.txt"), chapter=1, valid_sentences=valid)
    with pytest.raises(looker.LookParseError, match="category"):
        looker.parse_answer(_fixture("bad_schema.json"), chapter=1, valid_sentences=valid)

    # Bool masquerading as int, overlap between faults and clean, out-of-range sentence.
    bad_bool = json.dumps({
        "faults": [{"sentence": True, "time": 1.0, "category": "not_shown", "sure": True, "what": "x", "note": "y"}],
        "clean": [],
    })
    with pytest.raises(looker.LookParseError, match="integer"):
        looker.parse_answer(bad_bool, chapter=1, valid_sentences=valid)

    overlap = json.dumps({
        "faults": [{"sentence": 1, "time": 1.0, "category": "not_shown", "sure": True, "what": "x", "note": "y"}],
        "clean": [1],
    })
    with pytest.raises(looker.LookParseError, match="both"):
        looker.parse_answer(overlap, chapter=1, valid_sentences=valid)

    out_of_range = json.dumps({"faults": [], "clean": [99]})
    with pytest.raises(looker.LookParseError, match="not in chapter"):
        looker.parse_answer(out_of_range, chapter=1, valid_sentences=valid)


def test_look_chapter_sends_images_repairs_once_and_gives_up_without_failing(monkeypatch):
    _, ch, tl, spoken = _hash_chapter_and_timeline()
    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(FAKE_PNG))
    frame_fn = lambda _tl, _d, i: _svg(f"f-{i // 30}")

    # 1. Bad answer first, good answer on repair -> 1 process, 2 turns, succeeds.
    started: list[fake_looker.FakeClaudeProcess] = []

    def start_repair(model: str) -> fake_looker.FakeClaudeProcess:
        assert model == looker.LOOK_MODEL
        proc = fake_looker.FakeClaudeProcess([_fixture("bad_not_json.txt"), _fixture("good_ch1.json")])
        started.append(proc)
        return proc

    monkeypatch.setattr(writers, "start", start_repair)
    attempts: list[dict[str, object]] = []
    res = looker.look_chapter(
        ch,
        tl,
        {},
        request="How does a hash table handle collisions?",
        spoken=spoken,
        frame_fn=frame_fn,
        on_attempt=attempts.append,
    )
    assert res.ok and len(res.faults) == 5 and res.sure_count == 4
    assert len(started) == 1 and len(started[0].contents) == 2
    first_content = started[0].contents[0]
    assert isinstance(first_content, list)
    image_blocks = [b for b in first_content if isinstance(b, dict) and b.get("type") == "image"]
    assert image_blocks and base64.b64decode(image_blocks[0]["source"]["data"]) == FAKE_PNG
    assert isinstance(started[0].contents[1], str) and "invalid JSON" in started[0].contents[1]
    assert [a["accepted"] for a in attempts] == [False, True]
    assert [a["repair"] for a in attempts] == [False, True]

    # 2. Bad answer twice -> returns failed Look, does NOT raise.
    monkeypatch.setattr(
        writers,
        "start",
        lambda model: fake_looker.FakeClaudeProcess([_fixture("bad_not_json.txt"), _fixture("bad_schema.json")]),
    )
    failed = looker.look_chapter(
        ch, tl, {}, request="How does a hash table handle collisions?", spoken=spoken, frame_fn=frame_fn
    )
    assert not failed.ok and failed.error is not None and "twice" in failed.error and failed.faults == ()

    # 3. Unreachable `claude` -> returns failed Look, does NOT raise.
    def missing_claude(model: str):
        raise FileNotFoundError("No such file or directory: 'claude'")

    monkeypatch.setattr(writers, "start", missing_claude)
    unreachable = looker.look_chapter(
        ch, tl, {}, request="How does a hash table handle collisions?", spoken=spoken, frame_fn=frame_fn
    )
    assert not unreachable.ok and unreachable.error is not None and "claude" in unreachable.error


# --- Subprocess wire-protocol test using language/fake_looker.py ---------------------------------

def test_fake_looker_subprocess_protocol_for_claude_and_agy(monkeypatch, tmp_path):
    _, ch, tl, spoken = _hash_chapter_and_timeline()
    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(FAKE_PNG))
    frame_fn = lambda _tl, _d, i: _svg(f"f-{i // 30}")

    log_file = tmp_path / "fake.log.jsonl"
    state_file = tmp_path / "fake.state.json"
    cfg_path = tmp_path / "fake.cfg.json"
    cfg_path.write_text(
        json.dumps({
            "log_file": str(log_file),
            "state_file": str(state_file),
            "claude": [_fixture("bad_not_json.txt"), _fixture("good_ch1.json")],
            "agy": [_fixture("listen_ch1.json")],
        }),
        encoding="utf-8",
    )
    bin_dir = fake_looker.install_fake_bins(tmp_path / "bin", cfg_path, with_claude=True, with_agy=True)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")

    video = tmp_path / "ch1.mp4"
    video.write_bytes(b"fake-mp4-bytes")

    primary = looker.look_chapter(
        ch, tl, {}, request="How does a hash table handle collisions?", spoken=spoken, frame_fn=frame_fn
    )
    listener = looker.listen_chapter(
        ch, tl, video, request="How does a hash table handle collisions?"
    )
    assert primary.ok and len(primary.faults) == 5
    assert listener.ok and len(listener.faults) == 3

    entries = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    claude_entries = [e for e in entries if e["mode"] == "claude"]
    agy_entries = [e for e in entries if e["mode"] == "agy"]
    assert len(claude_entries) == 2
    assert claude_entries[0]["repair"] is False and claude_entries[0]["image_count"] >= 1
    assert claude_entries[0]["image_bytes"][0] == len(FAKE_PNG)
    assert claude_entries[1]["repair"] is True
    assert "--input-format" in claude_entries[0]["argv"] and "stream-json" in claude_entries[0]["argv"]

    assert len(agy_entries) == 1
    assert agy_entries[0]["model"] == looker.LISTEN_MODEL
    assert "--disable-slash-commands" in agy_entries[0]["argv"]
    assert "--print-timeout" in agy_entries[0]["argv"]
    assert sorted(agy_entries[0]["staged_files"]) == ["ch1.mp4", "prompt.txt"]


# --- Section 3 & 4: notes_for, should_keep, merge_looks, looks.jsonl, faults.txt -----------------

def test_notes_for_picks_at_most_three_sure_faults_most_harmful_first_never_likely():
    valid = frozenset(range(1, 17))
    faults, clean = looker.parse_answer(_fixture("good_ch1.json"), chapter=1, valid_sentences=valid)
    lk = looker.Look(chapter=1, round=1, looker="claude:sonnet", seconds=1.2, faults=faults, clean=clean)

    chosen = looker.selected_notes(lk)
    assert len(chosen) == looker.LOOK_NOTES == 3
    assert chosen == (faults[0].note, faults[1].note, faults[2].note)
    # 4th sure fault and 5th likely fault are excluded.
    note = looker.notes_for(lk)
    assert note is not None and "\n" not in note
    assert faults[0].note in note and faults[1].note in note and faults[2].note in note
    assert faults[3].note not in note and faults[4].note not in note

    # Only likely faults -> None.
    likely_only = looker.Look(
        chapter=1,
        round=1,
        looker="claude:sonnet",
        seconds=0.5,
        faults=(faults[4],),
        clean=clean,
    )
    assert looker.selected_notes(likely_only) == ()
    assert looker.notes_for(likely_only) is None


def test_should_keep_rejects_round_that_raises_sure_count():
    valid = frozenset(range(1, 17))
    f_before, c_before = looker.parse_answer(_fixture("good_ch1.json"), chapter=1, valid_sentences=valid)
    f_worse, c_worse = looker.parse_answer(_fixture("worse_ch1.json"), chapter=1, valid_sentences=valid)
    f_clean, c_clean = looker.parse_answer(_fixture("clean_ch1.json"), chapter=1, valid_sentences=valid)

    before = looker.Look(chapter=1, round=1, looker="claude:sonnet", seconds=1.0, faults=f_before, clean=c_before)
    worse = looker.Look(chapter=1, round=2, looker="claude:sonnet", seconds=1.0, faults=f_worse, clean=c_worse)
    same = looker.Look(chapter=1, round=2, looker="claude:sonnet", seconds=1.0, faults=f_before, clean=c_before)
    better = looker.Look(chapter=1, round=2, looker="claude:sonnet", seconds=1.0, faults=f_clean, clean=c_clean)

    assert before.sure_count == 4 and worse.sure_count == 5
    assert looker.should_keep(before, worse) is False
    assert looker.should_keep(before, same) is True
    assert looker.should_keep(before, better) is True


def test_merge_looks_counts_same_sentence_and_category_once_and_promotes_sure():
    valid = frozenset(range(1, 17))
    p_faults, p_clean = looker.parse_answer(_fixture("good_ch1.json"), chapter=1, valid_sentences=valid)
    l_faults, l_clean = looker.parse_answer(_fixture("listen_ch1.json"), chapter=1, valid_sentences=valid, allow_voice=True)

    primary = looker.Look(chapter=1, round=1, looker="claude:sonnet", seconds=2.0, faults=p_faults, clean=p_clean)
    listener = looker.Look(chapter=1, round=1, looker="agy:gemini-4-neon-high", seconds=3.5, faults=l_faults, clean=l_clean)

    merged = looker.merge_looks(primary, listener, seconds=3.5)
    # Primary had 5 faults; listener had 3: s7/not_shown (dup), s6/empty_frame (dup, promotes likely->sure), s12/voice (new).
    assert len(merged.faults) == 6
    keys = [(f.sentence, f.category) for f in merged.faults]
    assert len(keys) == len(set(keys))
    s6 = next(f for f in merged.faults if f.sentence == 6 and f.category == "empty_frame")
    assert s6.sure is True
    assert any(f.sentence == 12 and f.category == "voice" for f in merged.faults)
    # Sentence 3 (faulted in primary, clean in listener) and sentence 12 (faulted in listener) are not in merged clean.
    assert 3 not in merged.clean and 12 not in merged.clean and 1 in merged.clean


def test_keep_writes_looks_jsonl_and_standing_writes_faults_txt(tmp_path):
    valid = frozenset(range(1, 17))
    f_r1, c_r1 = looker.parse_answer(_fixture("good_ch1.json"), chapter=1, valid_sentences=valid)
    f_worse, c_worse = looker.parse_answer(_fixture("worse_ch1.json"), chapter=1, valid_sentences=valid)

    lk1 = looker.Look(
        chapter=1,
        round=1,
        looker="claude:sonnet",
        seconds=2.4,
        faults=f_r1,
        clean=c_r1,
        notes_sent=looker.selected_notes(
            looker.Look(chapter=1, round=1, looker="claude:sonnet", seconds=2.4, faults=f_r1, clean=c_r1)
        ),
        kept=True,
    )
    # Round 2 worsened sure count and was reverted (kept=False): round 1's faults must still stand.
    lk2 = looker.Look(
        chapter=1,
        round=2,
        looker="claude:sonnet",
        seconds=2.1,
        faults=f_worse,
        clean=c_worse,
        kept=False,
    )
    looker.keep(tmp_path, lk1)
    looker.keep(tmp_path, lk2)

    lines = (tmp_path / "looks.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    rec1 = json.loads(lines[0])
    assert rec1["chapter"] == 1 and rec1["round"] == 1 and rec1["looker"] == "claude:sonnet"
    assert rec1["seconds"] == 2.4 and len(rec1["notes_sent"]) == 3 and rec1["kept"] is True
    assert looker.read_looks(tmp_path) == [lk1, lk2]

    standing = looker.standing(tmp_path, [lk1, lk2])
    assert standing == list(f_r1)
    fault_lines = (tmp_path / "faults.txt").read_text(encoding="utf-8").splitlines()
    assert len(fault_lines) == 5
    assert "ch1 s7 18.4s not_shown sure:" in fault_lines[0]
    assert "ch1 s6 15.1s empty_frame likely:" in fault_lines[4]


def test_listen_without_agy_is_refused_before_any_work(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    with pytest.raises(SystemExit, match="agy"):
        looker.require_agy()

    called = False

    def fail_start(model: str):
        nonlocal called
        called = True
        raise AssertionError("claude must not start when --listen is refused")

    monkeypatch.setattr(writers, "start", fail_start)
    with pytest.raises(SystemExit, match="agy"):
        looker.look_film(tmp_path, [], request="test", listen=True)
    assert not called


# --- `film look` subcommand (parallel chapters, no rewrites, --chapter, missing folder) ----------

def test_film_look_command_runs_chapters_in_parallel_and_rewrites_nothing(monkeypatch, tmp_path, capsys):
    plan = story.parse_plan(
        HASH_PLAN + "H 2 Second chapter point. | | opens: a slot | closes: a chain\n",
        2,
    )
    ch1 = story.parse_chapter(HASH, plan, 1)
    ch2 = story.parse_chapter(HASH.replace("*hash function*", "hash function")
                              .replace("*collision*", "collision")
                              .replace("*chain*", "chain")
                              .replace("*chaining*", "chaining"), plan, 2)
    film_dir = tmp_path / "film"
    film_dir.mkdir()
    (film_dir / "plan.txt").write_text(story.plan_text(plan), encoding="utf-8")
    (film_dir / "ch1.txt").write_text(HASH, encoding="utf-8")
    (film_dir / "ch2.txt").write_text(
        HASH.replace("*hash function*", "hash function")
        .replace("*collision*", "collision")
        .replace("*chain*", "chain")
        .replace("*chaining*", "chaining"),
        encoding="utf-8",
    )
    (film_dir / "request.txt").write_text("How does a hash table handle collisions?\n", encoding="utf-8")
    cast_dir = film_dir / "cast"
    cast_dir.mkdir()
    for member_id in plan.cast:
        (cast_dir / f"{member_id}.txt").write_text(f"# stub drawing for {member_id}\n", encoding="utf-8")
    before_bytes = {name: (film_dir / name).read_bytes() for name in ("plan.txt", "ch1.txt", "ch2.txt")}

    _, _, tl1, sp1 = _hash_chapter_and_timeline()
    staged_items = [(ch1, tl1, {}, sp1), (ch2, tl1, {}, sp1)]
    monkeypatch.setattr(make, "staged", lambda root, voices=False: staged_items)
    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(FAKE_PNG))
    monkeypatch.setattr(stage, "frame", lambda _tl, _d, i: _svg(f"f-{i // 30}"))

    # Track concurrency: both chapters must overlap in flight.
    barrier = threading.Barrier(2, timeout=5.0)
    monkeypatch.setattr(looker, "find_agy", lambda: (_ for _ in ()).throw(AssertionError("agy called without --listen")))

    def start_parallel(model: str) -> fake_looker.FakeClaudeProcess:
        barrier.wait()
        return fake_looker.FakeClaudeProcess([_fixture("good_ch1.json")])

    monkeypatch.setattr(writers, "start", start_parallel)

    make.look(film_dir)
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("look: 10 faults (8 sure, 2 likely)")
    assert "ch1 " in out[0] and "ch2 " in out[0]
    assert len(out) == 11  # 1 summary line + 5 faults ch1 + 5 faults ch2
    assert len((film_dir / "looks.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    assert len((film_dir / "faults.txt").read_text(encoding="utf-8").splitlines()) == 10
    assert {name: (film_dir / name).read_bytes() for name in before_bytes} == before_bytes

    # `--chapter 2` looks only at chapter 2 and appends one more line to looks.jsonl.
    monkeypatch.setattr(
        writers, "start", lambda model: fake_looker.FakeClaudeProcess([_fixture("clean_ch1.json")])
    )
    make.look(film_dir, chapter_n=2)
    out2 = capsys.readouterr().out.splitlines()
    assert out2 == [out2[0]] and out2[0].startswith("look: no faults [ch2 ")
    assert len((film_dir / "looks.jsonl").read_text(encoding="utf-8").splitlines()) == 3
    assert (film_dir / "faults.txt").read_text(encoding="utf-8") == ""


def test_film_look_with_listen_merges_claude_and_agy_faults(monkeypatch, tmp_path, capsys):
    plan, ch1, tl1, sp1 = _hash_chapter_and_timeline()
    film_dir = tmp_path / "film"
    film_dir.mkdir()
    (film_dir / "plan.txt").write_text(story.plan_text(plan), encoding="utf-8")
    (film_dir / "ch1.txt").write_text(HASH, encoding="utf-8")
    (film_dir / "ch1.mp4").write_bytes(b"fake-video-ch1")
    (film_dir / "request.txt").write_text("How does a hash table handle collisions?\n", encoding="utf-8")
    cast_dir = film_dir / "cast"
    cast_dir.mkdir()
    for member_id in plan.cast:
        (cast_dir / f"{member_id}.txt").write_text(f"# stub drawing for {member_id}\n", encoding="utf-8")

    monkeypatch.setattr(make, "staged", lambda root, voices=False: [(ch1, tl1, {}, sp1)])
    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(FAKE_PNG))
    monkeypatch.setattr(stage, "frame", lambda _tl, _d, i: _svg(f"f-{i // 30}"))

    cfg_path = tmp_path / "listen.cfg.json"
    cfg_path.write_text(
        json.dumps({
            "log_file": str(tmp_path / "listen.log.jsonl"),
            "state_file": str(tmp_path / "listen.state.json"),
            "claude": [_fixture("good_ch1.json")],
            "agy": [_fixture("listen_ch1.json")],
        }),
        encoding="utf-8",
    )
    bin_dir = fake_looker.install_fake_bins(tmp_path / "bin", cfg_path, with_claude=True, with_agy=True)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")

    make.look(film_dir, listen=True)
    out = capsys.readouterr().out.splitlines()
    # Merged: 6 faults, all 6 sure (s6 promoted from likely->sure, s7 counted once, s12 voice added).
    assert out[0].startswith("look: 6 faults (6 sure, 0 likely)")
    assert len(out) == 7
    faults_txt = (film_dir / "faults.txt").read_text(encoding="utf-8")
    assert "ch1 s6 15.0s empty_frame sure:" in faults_txt
    assert "ch1 s12 33.4s voice sure:" in faults_txt
    rec = json.loads((film_dir / "looks.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert rec["looker"] == f"claude:{looker.LOOK_MODEL}+agy:{looker.LISTEN_MODEL}"
    assert len(rec["faults"]) == 6


def test_film_look_cli_missing_folder_and_missing_agy(monkeypatch, tmp_path, capfd):
    monkeypatch.setattr(make.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)

    with pytest.raises(SystemExit) as exc1:
        make.main(["look", str(tmp_path / "missing")])
    err1 = capfd.readouterr().err
    assert exc1.value.code == 1 and "Traceback" not in err1 and len(err1.strip().splitlines()) == 1

    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    with pytest.raises(SystemExit) as exc2:
        make.main(["look", str(tmp_path / "missing"), "--listen"])
    err2 = capfd.readouterr().err
    assert exc2.value.code == 1 and "agy" in err2 and "Traceback" not in err2
