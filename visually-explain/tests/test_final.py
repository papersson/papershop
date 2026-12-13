"""Tests for sketch, detail, note and resume (`film/final.py`), using stand-in model families only."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from collections.abc import Callable, Sequence
from itertools import cycle
from pathlib import Path

import numpy as np
import pytest

from film import final, final_io, story, words

FIXTURE_TCP: Path = Path(__file__).resolve().parent / "fixtures" / "tcp"
PNG_MAGIC: bytes = b"\x89PNG\r\n\x1a\n"

VALID_SPINES: str = """# Spines

## Approaches taught
1. Start from two strangers on an unreliable wire agreeing on starting sequence numbers.
2. Start from a broken two-message handshake and show why the third message closes the hole.
3. Start from two ledgers keeping byte counts in sync across an echo delay.
4. Start from a phone call where both people check they can hear and be heard.

## Chosen
a: Two strangers on an unreliable wire must confirm both starting sequence numbers in three trips.
b: A two-message handshake leaves the server blind; folding SYN and ACK fixes it in three.
c: Two byte-count ledgers stay synchronized once each side hears its own starting count echoed back.

## Why they differ
a: Builds forward from first principles on one shared wire diagram.
b: Breaks a naive two-message protocol first, then derives the third message from the failure.
c: Frames the handshake around two side-by-side sequence ledgers rather than message arrows.
"""


def _copy_tcp_fixture(film_dir: Path) -> None:
    if film_dir.exists():
        shutil.rmtree(film_dir)
    shutil.copytree(FIXTURE_TCP, film_dir, ignore=shutil.ignore_patterns(".cache"))


def _seed_local_speech_cache(film_dir: Path) -> None:
    """Pre-populate `film/kokoro_cache/` with synthetic local speech so real `lint`/`render` run offline."""
    plan_text = (film_dir / "plan.txt").read_text(encoding="utf-8")
    chapters = sum(1 for ln in plan_text.splitlines() if ln.startswith("H "))
    plan = story.parse_plan(plan_text, chapters, on_disk=True)
    ch = story.parse_chapter((film_dir / "ch1.txt").read_text(encoding="utf-8"), plan, 1, on_disk=True)
    local_dir = film_dir / words.LOCAL_CACHE
    local_dir.mkdir(parents=True, exist_ok=True)
    for sent in ch.sentences:
        ws = story.split_words(sent.text)
        tokens = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
        audio = np.full(int((0.1 + 0.25 * len(ws)) * words.RATE), 0.1, dtype=np.float32)
        words._write_local_cache(words.local_cache_path(local_dir, sent.text), sent.text, audio, tokens)


def _fake_tool(
    lint_fn: Callable[[Path], tuple[int, str]] | None = None,
    render_fn: Callable[[Path], tuple[int, str]] | None = None,
) -> Callable[..., tuple[int, str]]:
    def run(name: str, folder: Path, *extra: str) -> tuple[int, str]:
        del extra
        if name == "lint":
            if lint_fn is not None:
                return lint_fn(folder)
            return 0, ""
        if name == "render":
            if render_fn is not None:
                return render_fn(folder)
            (folder / "film.mp4").write_bytes(b"fake-mp4-data")
            (folder / "film.json").write_text(
                json.dumps({"chapters": [{"chapter": 1, "start": 0.0, "end": 62.5}]}),
                encoding="utf-8",
            )
            return 0, "rendered"
        return 2, f"unexpected tool {name}"

    return run


def _tagged_render(folder: Path) -> tuple[int, str]:
    (folder / "film.mp4").write_bytes(f"video-{folder.parent.name}".encode())
    return 0, "rendered"


def _fake_sheet(film_dir: Path, out: Path) -> bool:
    if not (film_dir / "film.mp4").is_file():
        return False
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(PNG_MAGIC + b"sheet")
    return True


def _write_sketch_files(folder: Path, *, broken: bool = False) -> None:
    (folder / "treatment.md").write_text("# Treatment\n\nBeat 1: open on client and server.\n", encoding="utf-8")
    _copy_tcp_fixture(folder / "film")
    if broken:
        ch1 = folder / "film" / "ch1.txt"
        ch1.write_text(ch1.read_text(encoding="utf-8") + "\n> nobody.idle\n", encoding="utf-8")


def _base_writer(
    calls: list[tuple[str, str, Path, tuple[str, ...]]],
    *,
    broken_slots: set[str] | None = None,
    fail_on: set[tuple[str, str]] | None = None,
    spines_texts: list[str] | None = None,
    watched: list[tuple[str, bytes]] | None = None,
    director_notes: Sequence[str] | None = None,
    write_prediction: bool = True,
    write_treatment: bool = True,
    write_detail_files: bool = True,
) -> Callable[[final.Family, str, Path], None]:
    broken = set(broken_slots or ())
    failing = set(fail_on or ())
    spines_queue = list(spines_texts) if spines_texts is not None else [VALID_SPINES]
    default_notes = [
        "Notes: 1\n\n1. [TASTE 4.1] Beat 2: the acknowledgment jump from 1000 to 1001 goes by too fast.\n",
        "Notes: 0\n",
    ]
    votes = cycle(("2", "1"))
    notes_queue = list(director_notes) if director_notes is not None else default_notes

    def standin(family: final.Family, prompt: str, folder: Path, *, videos: Sequence[Path] = ()) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        if "Better: same" in prompt:
            assert family.can_watch
            choice = next(votes)
            (folder / "compare.md").write_text(f"Better: {choice}\nThe handshake is clearer.\n")
            return
        entries = tuple(sorted(p.name for p in folder.iterdir()))
        calls.append((family.name, prompt, folder, entries))
        if watched is not None and videos:
            watched.append((folder.name, videos[0].read_bytes()))
        if "takeaway.txt" in prompt:
            (folder / "takeaway.txt").write_text(
                "Each side must hear its own starting sequence number acknowledged. "
                "Folding the server's SYN and ACK into one trip makes three messages enough.\n",
                encoding="utf-8",
            )
            return
        if "spines.md" in prompt and "## Approaches taught" in prompt:
            text = spines_queue.pop(0) if len(spines_queue) > 1 else spines_queue[0]
            (folder / "spines.md").write_text(text, encoding="utf-8")
            return
        if "prediction.md" in prompt and "Prediction: a" in prompt:
            if write_prediction:
                (folder / "prediction.md").write_text(
                    "Prediction: b\n"
                    "Sketch b shows why two messages fail before introducing the third.\n"
                    "The central sequence-number picture stays clear and readable throughout.\n",
                    encoding="utf-8",
                )
            return
        if "notes.md" in prompt and "Notes: 0" in prompt:
            assert (folder / "reference" / "TASTE.md").is_file()
            assert (folder / "reference" / "GLOSSARY.md").is_file()
            note_body = notes_queue.pop(0) if len(notes_queue) > 1 else notes_queue[0]
            (folder / "notes.md").write_text(note_body, encoding="utf-8")
            return
        if "retelling.txt" in prompt and "no other context" in prompt:
            (folder / "retelling.txt").write_text(
                "A client and server each choose a starting sequence number. "
                "The server combines its acknowledgment with its own number so both confirm in three trips. "
                "Without that third reply, the server could never know its own number arrived.\n",
                encoding="utf-8",
            )
            return
        if "refusals or findings (verbatim)" in prompt:
            _copy_tcp_fixture(folder / "film")
            return
        if (folder.name, family.name) in failing:
            (folder / "junk.txt").write_text("leftover partial output\n", encoding="utf-8")
            raise final.FamilyFailed(family.name, "simulated outage")
        if (
            "Detail round" in prompt or "rewrite from Patrik's note" in prompt
        ) and not write_detail_files:
            return
        slot = folder.name.removeprefix("sketch-")
        should_break = slot in broken
        if should_break:
            broken.discard(slot)
        _write_sketch_files(folder, broken=should_break)
        if not write_treatment:
            (folder / "treatment.md").unlink(missing_ok=True)

    return standin


def test_sketch_full_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    calls: list[tuple[str, str, Path, tuple[str, ...]]] = []
    monkeypatch.setattr(final, "write", _base_writer(calls))
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _d: 62.5)

    out_dir = (tmp_path / "run").resolve()
    rc = final.sketch("Why does TCP need a three-way handshake?", "backend engineers", 1.0, out_dir)
    assert rc == 0

    # Premise and spines run in their own work folders; no model is ever started in DIR itself.
    assert all(folder != out_dir for _, _, folder, _ in calls)
    premise_calls = [(fam, p, f, e) for fam, p, f, e in calls if "takeaway.txt" in p]
    assert len(premise_calls) == 1 and premise_calls[0][2] == out_dir / "premise-work"
    spines_calls = [
        (fam, p, f, e) for fam, p, f, e in calls if "spines.md" in p and "## Approaches taught" in p
    ]
    assert len(spines_calls) == 1 and spines_calls[0][2] == out_dir / "spines-work"
    assert "premise.md" in spines_calls[0][3]

    premise = (out_dir / "premise.md").read_text(encoding="utf-8")
    assert "Subject: Why does TCP need a three-way handshake?" in premise
    assert "Audience: backend engineers" in premise
    assert "Length: 1 minute" in premise
    assert "Keep: nothing" in premise
    assert "Notes: none" in premise

    spines = final.parse_spines((out_dir / "spines.md").read_text(encoding="utf-8"))
    assert set(spines) == {"a", "b", "c"}

    for slot in ("a", "b", "c"):
        sdir = out_dir / f"sketch-{slot}"
        assert (sdir / "treatment.md").is_file()
        assert (sdir / "film" / "film.mp4").is_file()
        assert (sdir / "film" / "floor.txt").read_text(encoding="utf-8") == "48\n"
        assert (sdir / "film" / "request.txt").read_text(encoding="utf-8").strip() == "Why does TCP need a three-way handshake?"
        assert (out_dir / f"sheet-{slot}.png").read_bytes().startswith(PNG_MAGIC)
        # Model's own folder holds local reference copies (docs + text/SVG examples, no media).
        ref_dir = sdir / "reference"
        for doc_name in ("DESIGN.md", "GLOSSARY.md", "TASTE.md"):
            assert (ref_dir / doc_name).is_file()
        ex_files = [p for p in (ref_dir / "examples").rglob("*") if p.is_file()]
        assert ex_files
        assert all(p.suffix.lower() in {".txt", ".svg", ".md"} for p in ex_files)
        assert any(p.suffix.lower() == ".svg" for p in ex_files)

    sketch_prompts = {folder.name: prompt for _, prompt, folder, _ in calls if folder.name.startswith("sketch-")}
    assert set(sketch_prompts) == {"sketch-a", "sketch-b", "sketch-c"}
    for slot in ("a", "b", "c"):
        p = sketch_prompts[f"sketch-{slot}"]
        assert spines[slot] in p
        for other in ("a", "b", "c"):
            if other != slot:
                assert spines[other] in p
        assert "not yours" in p.lower()
        assert "reference/DESIGN.md" in p and "reference/TASTE.md" in p
        assert "prompts/figure.md" not in p and "prompts/chapter.md" not in p

    # Judge runs in fresh DIR/judging/ holding ONLY premise.md, TASTE.md, and a|b|c.mp4.
    judge_calls = [(fam, prompt, folder, entries) for fam, prompt, folder, entries in calls if "prediction.md" in prompt]
    assert len(judge_calls) == 1
    judge_family, judge_prompt, judge_folder, judge_entries = judge_calls[0]
    assert judge_family == "gemini"
    assert judge_folder == out_dir / "judging"
    assert judge_entries == ("TASTE.md", "a.mp4", "b.mp4", "c.mp4", "premise.md")
    assert "TASTE.md" in judge_prompt
    for slot in ("a", "b", "c"):
        assert f"{slot}.mp4" in judge_prompt
    for fam_name in ("gemini", "claude", "gpt"):
        assert fam_name not in judge_prompt.lower()
    assert (out_dir / "prediction.md").read_text(encoding="utf-8").startswith("Prediction: b")
    assert not (judge_folder / "prediction.md").exists()

    summary = (out_dir / "sketches.md").read_text(encoding="utf-8")
    assert "prediction" not in summary.lower()
    assert "judge" not in summary.lower()
    for slot, fam in (("a", "gemini"), ("b", "claude"), ("c", "gpt")):
        assert f"## Sketch {slot}" in summary
        assert f"- Spine: {spines[slot]}" in summary
        assert f"- Family: {fam}" in summary
        assert "- Length: 62.5 s" in summary
        assert "- Repair turns: 0" in summary
        assert "- Failures: none" in summary

    stdout_lines = capsys.readouterr().out.strip().splitlines()
    assert any(line.startswith("sketch: premise card written") for line in stdout_lines)
    assert stdout_lines[-3:] == [
        f"sketch-a: {out_dir / 'sketch-a' / 'film' / 'film.mp4'}",
        f"sketch-b: {out_dir / 'sketch-b' / 'film' / 'film.mp4'}",
        f"sketch-c: {out_dir / 'sketch-c' / 'film' / 'film.mp4'}",
    ]


def test_existing_premise_spines_and_rendered_sketch_kept_and_incomplete_archived(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = (tmp_path / "run").resolve()
    out_dir.mkdir()
    custom_premise = (
        "# Premise card\n\n"
        "Subject: Custom TCP topic\n"
        "Audience: curious builders\n"
        "Length: 2 minutes\n"
        "Takeaway: Patrik edited this takeaway by hand.\n"
        "Keep: nothing\n"
        "Notes: none\n"
    )
    (out_dir / "premise.md").write_text(custom_premise, encoding="utf-8")
    (out_dir / "spines.md").write_text(VALID_SPINES, encoding="utf-8")

    # Pre-create a rendered sketch-a (must be kept without rewriting) and an incomplete sketch-b (must be archived).
    sketch_a = out_dir / "sketch-a"
    (sketch_a / "film").mkdir(parents=True)
    (sketch_a / "treatment.md").write_text("hand-edited treatment\n", encoding="utf-8")
    (sketch_a / "film" / "film.mp4").write_bytes(b"kept-video")
    (sketch_a / "film" / "film.json").write_text(
        json.dumps({"chapters": [{"chapter": 1, "start": 0.0, "end": 55.0}]}), encoding="utf-8"
    )
    sketch_b = out_dir / "sketch-b"
    sketch_b.mkdir()
    (sketch_b / "partial.txt").write_text("incomplete draft\n", encoding="utf-8")

    calls: list[tuple[str, str, Path, tuple[str, ...]]] = []
    monkeypatch.setattr(final, "write", _base_writer(calls))
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _d: 55.0)

    rc = final.sketch("Ignored new request", "ignored audience", 5.0, out_dir)
    assert rc == 0
    assert (out_dir / "premise.md").read_text(encoding="utf-8") == custom_premise
    assert (out_dir / "spines.md").read_text(encoding="utf-8") == VALID_SPINES
    assert not any("takeaway.txt" in p for _, p, _, _ in calls)
    assert not any("Approaches taught" in p for _, p, _, _ in calls)
    assert not any(folder == sketch_a for _, _, folder, _ in calls)
    assert (sketch_a / "treatment.md").read_text(encoding="utf-8") == "hand-edited treatment\n"
    assert (sketch_a / "film" / "film.mp4").read_bytes() == b"kept-video"
    assert (out_dir / ".failed" / "sketch-b-1" / "partial.txt").read_text(encoding="utf-8") == "incomplete draft\n"
    assert (sketch_b / "film" / "film.mp4").is_file()
    assert "sketch: a kept" in capsys.readouterr().out
    # Without an earlier sketches.md record, kept sketch-a records Family: unknown.
    sketch_a_summary = (out_dir / "sketches.md").read_text(encoding="utf-8").split("## Sketch b")[0]
    assert "- Family: unknown" in sketch_a_summary

    # With an earlier sketches.md whose spine differs from spines.md, keep the old spine + family and flag it.
    old_spine = "An earlier wire diagram from a previous run."
    (out_dir / "sketches.md").write_text(
        f"# Sketches\n\n## Sketch a\n- Spine: {old_spine}\n- Family: claude\n"
        f"- Film: {sketch_a / 'film' / 'film.mp4'}\n- Length: 55.0 s\n- Repair turns: 0\n- Failures: none\n",
        encoding="utf-8",
    )
    rc2 = final.sketch("Ignored", "ignored", 5.0, out_dir)
    assert rc2 == 0
    out2 = capsys.readouterr().out
    assert "sketch: a kept (written for an earlier spine)" in out2
    sketch_a_summary2 = (out_dir / "sketches.md").read_text(encoding="utf-8").split("## Sketch b")[0]
    assert f"- Spine: {old_spine} (written for an earlier spine)" in sketch_a_summary2
    assert "- Family: claude" in sketch_a_summary2


def test_lint_refusal_repaired_once_then_renders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, Path, tuple[str, ...]]] = []

    def lint_fn(film_dir: Path) -> tuple[int, str]:
        ch1 = (film_dir / "ch1.txt").read_text(encoding="utf-8")
        if "nobody.idle" in ch1:
            return 2, "ch1.txt: line 45: unknown member 'nobody'"
        return 0, ""

    monkeypatch.setattr(final, "write", _base_writer(calls, broken_slots={"a"}))
    monkeypatch.setattr(final, "tool", _fake_tool(lint_fn=lint_fn))
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)

    out_dir = (tmp_path / "run").resolve()
    rc = final.sketch("Why does TCP need a three-way handshake?", "engineers", 1.0, out_dir)
    assert rc == 0
    assert (out_dir / "sketch-a" / "film" / "film.mp4").is_file()
    assert not (out_dir / "sketch-a" / "lint.txt").exists()

    repair_calls = [p for _, p, folder, _ in calls if folder.name == "sketch-a" and "refusals or findings (verbatim)" in p]
    assert len(repair_calls) == 1
    assert "unknown member 'nobody'" in repair_calls[0]
    assert "teaching spine" in repair_calls[0].lower()

    summary = (out_dir / "sketches.md").read_text(encoding="utf-8")
    sketch_a_block = summary.split("## Sketch b")[0]
    assert "- Repair turns: 1" in sketch_a_block


def test_remaining_lint_findings_saved_and_do_not_block_render(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, Path, tuple[str, ...]]] = []

    def persistent_lint(film_dir: Path) -> tuple[int, str]:
        if film_dir.parent.name == "sketch-a":
            return 1, "1.3: busy: four things move at once"
        return 0, ""

    monkeypatch.setattr(final, "write", _base_writer(calls))
    monkeypatch.setattr(final, "tool", _fake_tool(lint_fn=persistent_lint))
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)

    out_dir = (tmp_path / "run").resolve()
    rc = final.sketch("Why does TCP need a three-way handshake?", "engineers", 1.0, out_dir)
    assert rc == 0
    assert (out_dir / "sketch-a" / "film" / "film.mp4").is_file()
    assert "1.3: busy: four things move at once" in (out_dir / "sketch-a" / "lint.txt").read_text(encoding="utf-8")
    sketch_a_block = (out_dir / "sketches.md").read_text(encoding="utf-8").split("## Sketch b")[0]
    assert f"- Repair turns: {final.LINT_REPAIRS}" in sketch_a_block


def test_lint_repair_rollback_preserves_rendered_cut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work_dir = tmp_path / "sketch-a"
    film_dir = work_dir / "film"
    _copy_tcp_fixture(film_dir)
    orig_treatment = "# Treatment v1\n\nBeat 1: keep this treatment intact.\n"
    (work_dir / "treatment.md").write_text(orig_treatment, encoding="utf-8")
    keep_dir = tmp_path / ".keep" / "sketch-a"
    card = final.PremiseCard("TCP", "engineers", "Three trips.", "1 minute", "nothing", "none")

    def lint_fn(folder: Path) -> tuple[int, str]:
        text = (folder / "ch1.txt").read_text(encoding="utf-8")
        if "BROKEN_BY_REPAIR" in text:
            return 2, "ch1.txt: line 1: syntax error"
        return 1, "1.2: busy: three moves at once"

    def render_fn(folder: Path) -> tuple[int, str]:
        (folder / "film.mp4").write_bytes(b"good-v1-video")
        return 0, "rendered"

    def breaking_repair(family: final.Family, prompt: str, folder: Path) -> None:
        del family, prompt
        # Rollback copy lives outside the model's folder (never inside work_dir).
        assert not (folder / "film.before-repair").exists()
        assert (keep_dir / "film" / "film.mp4").read_bytes() == b"good-v1-video"
        assert (keep_dir / "treatment.md").read_text(encoding="utf-8") == orig_treatment
        (folder / "film" / "ch1.txt").write_text("BROKEN_BY_REPAIR\n", encoding="utf-8")
        (folder / "film" / "film.mp4").unlink(missing_ok=True)
        (folder / "treatment.md").write_text("DAMAGED BY REPAIR\n", encoding="utf-8")

    monkeypatch.setattr(final, "tool", _fake_tool(lint_fn=lint_fn, render_fn=render_fn))
    monkeypatch.setattr(final, "write", breaking_repair)

    video, repairs, err = final._lint_and_render(work_dir, final.FAMILIES["claude"], card, "wire")
    assert err == ""
    assert video == film_dir / "film.mp4"
    assert repairs == 1
    assert (film_dir / "film.mp4").read_bytes() == b"good-v1-video"
    assert "BROKEN_BY_REPAIR" not in (film_dir / "ch1.txt").read_text(encoding="utf-8")
    assert (work_dir / "treatment.md").read_text(encoding="utf-8") == orig_treatment
    assert not (work_dir / "film.before-repair").exists()
    assert not keep_dir.is_relative_to(work_dir)
    assert "1.2: busy: three moves at once" in (work_dir / "lint.txt").read_text(encoding="utf-8")

    # Replacing film/ with a symlink during repair counts as failed and restores both without touching target.
    ext_dir = tmp_path / "external_target"
    ext_dir.mkdir()
    (ext_dir / "keep_ext.txt").write_text("untouched\n", encoding="utf-8")
    (ext_dir / "film.mp4").write_bytes(b"external-video")

    def symlink_repair(family: final.Family, prompt: str, folder: Path) -> None:
        del family, prompt
        shutil.rmtree(folder / "film")
        (folder / "film").symlink_to(ext_dir)
        (folder / "treatment.md").write_text("SYMLINK ATTACK TREATMENT\n", encoding="utf-8")

    monkeypatch.setattr(final, "write", symlink_repair)
    video_s, repairs_s, err_s = final._lint_and_render(work_dir, final.FAMILIES["claude"], card, "wire")
    assert err_s == "" and video_s == film_dir / "film.mp4" and repairs_s == 1
    assert not film_dir.is_symlink() and film_dir.is_dir()
    assert (film_dir / "film.mp4").read_bytes() == b"good-v1-video"
    assert (work_dir / "treatment.md").read_text(encoding="utf-8") == orig_treatment
    assert (ext_dir / "keep_ext.txt").read_text(encoding="utf-8") == "untouched\n"

    # Also rolls back if the lint-repair turn raises FamilyFailed after damaging film/ and treatment.md.
    def crashing_repair(family: final.Family, prompt: str, folder: Path) -> None:
        del prompt
        (folder / "film" / "film.mp4").unlink(missing_ok=True)
        (folder / "treatment.md").write_text("CRASHED TREATMENT\n", encoding="utf-8")
        raise final.FamilyFailed(family.name, "crash during repair")

    monkeypatch.setattr(final, "write", crashing_repair)
    video2, repairs2, err2 = final._lint_and_render(work_dir, final.FAMILIES["claude"], card, "wire")
    assert err2 == ""
    assert video2 == film_dir / "film.mp4"
    assert repairs2 == 1
    assert (film_dir / "film.mp4").read_bytes() == b"good-v1-video"
    assert (work_dir / "treatment.md").read_text(encoding="utf-8") == orig_treatment


def test_voice_txt_removed_before_lint_and_render(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work_dir = tmp_path / "sketch-a"
    film_dir = work_dir / "film"
    _copy_tcp_fixture(film_dir)
    (film_dir / "voice.txt").write_text("elevenlabs paid_voice\n", encoding="utf-8")
    seen_voice: list[tuple[str, bool]] = []

    def check_tool(name: str, folder: Path, *extra: str) -> tuple[int, str]:
        del extra
        seen_voice.append((name, (folder / "voice.txt").exists()))
        if name == "lint":
            # Even if something re-creates voice.txt before render, it must be removed again.
            (folder / "voice.txt").write_text("elevenlabs paid_voice\n", encoding="utf-8")
            return 0, ""
        (folder / "film.mp4").write_bytes(b"ok")
        return 0, ""

    monkeypatch.setattr(final, "tool", check_tool)
    card = final.PremiseCard("TCP", "engineers", "Three trips.", "1 minute", "nothing", "none")
    video, _, err = final._lint_and_render(work_dir, final.FAMILIES["claude"], card, "wire")
    assert err == "" and video == film_dir / "film.mp4"
    assert seen_voice == [("lint", False), ("render", False)]


def test_family_failure_falls_back_to_next_family_and_preserves_all_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[tuple[str, str, Path, tuple[str, ...]]] = []
    # Both gemini and claude fail on sketch-a before gpt succeeds; both attempts stay under .failed/.
    monkeypatch.setattr(
        final, "write", _base_writer(calls, fail_on={("sketch-a", "gemini"), ("sketch-a", "claude")})
    )
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)

    out_dir = (tmp_path / "run").resolve()
    rc = final.sketch("Why does TCP need a three-way handshake?", "engineers", 1.0, out_dir)
    assert rc == 0
    assert (out_dir / "sketch-a" / "film" / "film.mp4").is_file()
    assert not (out_dir / "sketch-a" / "junk.txt").exists()
    assert (out_dir / ".failed" / "sketch-a-1" / "junk.txt").is_file()
    assert (out_dir / ".failed" / "sketch-a-2" / "junk.txt").is_file()

    sketch_a_block = (out_dir / "sketches.md").read_text(encoding="utf-8").split("## Sketch b")[0]
    assert "- Family: gpt" in sketch_a_block
    assert "gemini: simulated outage" in sketch_a_block
    assert "claude: simulated outage" in sketch_a_block

    # Missing treatment.md counts as a family failure too.
    out_notr = tmp_path / "no_treatment"
    monkeypatch.setattr(final, "write", _base_writer([], write_treatment=False))
    rc_notr = final.sketch("Why does TCP need a three-way handshake?", "engineers", 1.0, out_notr)
    assert rc_notr == 1
    assert "did not write treatment.md" in capsys.readouterr().out


def test_missing_prediction_and_stale_sheet_ffmpeg_failure_exit_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Judge writes nothing -> exit 1, prediction reported missing, rendered films still listed.
    out_nopred = (tmp_path / "no_pred").resolve()
    monkeypatch.setattr(final, "write", _base_writer([], write_prediction=False))
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _d: 60.0)
    rc1 = final.sketch("Why does TCP need a three-way handshake?", "engineers", 1.0, out_nopred)
    assert rc1 == 1
    out1 = capsys.readouterr().out
    assert "prediction: could not be made" in out1
    for slot in ("a", "b", "c"):
        assert f"sketch-{slot}: {out_nopred / f'sketch-{slot}' / 'film' / 'film.mp4'}" in out1

    # Old sheet-b.png exists and real make_sheet's ffmpeg fails -> exit 1 and stale sheet removed.
    out_nosheet = (tmp_path / "no_sheet").resolve()
    out_nosheet.mkdir()
    (out_nosheet / "sheet-b.png").write_bytes(PNG_MAGIC + b"stale-old-sheet")

    def fake_media(argv: Sequence[str], timeout: int, label: str) -> tuple[int, str]:
        del timeout
        if label == "ffprobe":
            return 0, "60.0"
        out_arg = Path(argv[-1])
        if "sheet-b" in out_arg.name:
            return 1, ""
        out_arg.write_bytes(PNG_MAGIC + b"fresh-sheet")
        return 0, ""

    monkeypatch.setattr(final, "write", _base_writer([]))
    monkeypatch.setattr(final, "make_sheet", final_io.make_sheet)
    monkeypatch.setattr(final_io, "run_media", fake_media)
    rc2 = final.sketch("Why does TCP need a three-way handshake?", "engineers", 1.0, out_nosheet)
    assert rc2 == 1
    assert not (out_nosheet / "sheet-b.png").exists()
    assert (out_nosheet / "sheet-a.png").read_bytes() == PNG_MAGIC + b"fresh-sheet"
    assert (out_nosheet / "sheet-c.png").read_bytes() == PNG_MAGIC + b"fresh-sheet"
    out2 = capsys.readouterr().out
    assert "sheet-b: could not be made" in out2
    assert f"sketch-a: {out_nosheet / 'sketch-a' / 'film' / 'film.mp4'}" in out2


def test_spines_unparseable_gets_one_repair_then_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls_ok: list[tuple[str, str, Path, tuple[str, ...]]] = []
    monkeypatch.setattr(final, "write", _base_writer(calls_ok, spines_texts=["# Spines\n\nNo chosen section.\n", VALID_SPINES]))
    out_ok = tmp_path / "ok"
    out_ok.mkdir()
    spines = final.ensure_spines(out_ok, "Subject: TCP")
    assert set(spines) == {"a", "b", "c"}
    assert len(calls_ok) == 2
    assert all(folder == out_ok / "spines-work" for _, _, folder, _ in calls_ok)
    assert "did not parse" in calls_ok[1][1]
    assert (out_ok / "spines.md").is_file()
    assert not (out_ok / "spines-work" / "spines.md").exists()

    calls_bad: list[tuple[str, str, Path, tuple[str, ...]]] = []
    monkeypatch.setattr(final, "write", _base_writer(calls_bad, spines_texts=["# Spines\n\nbad 1\n", "## Chosen\na: only one\n"]))
    out_bad = tmp_path / "bad"
    out_bad.mkdir()
    with pytest.raises(SystemExit) as excinfo:
        final.ensure_spines(out_bad, "Subject: TCP")
    assert len(calls_bad) == 2
    assert all(folder == out_bad / "spines-work" for _, _, folder, _ in calls_bad)
    assert "did not parse after repair" in str(excinfo.value)

    with pytest.raises(ValueError, match="duplicate chosen spine"):
        final.parse_spines("## Chosen\na: one\na: two\nb: three\nc: four\n")
    with pytest.raises(ValueError, match="three different lines"):
        final.parse_spines("## Chosen\na: same\nb: same\nc: other\n")


def _seed_detail_dir(out_dir: Path, *, prediction: str | None = "b") -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    final.write_premise(
        out_dir / "premise.md",
        final.PremiseCard(
            subject="Why does TCP need a three-way handshake?",
            audience="backend engineers",
            takeaway="Each side must hear its own starting number echoed back in three trips.",
            length="1 minute",
            keep="nothing",
            notes="none",
        ),
    )
    (out_dir / "spines.md").write_text(VALID_SPINES, encoding="utf-8")
    spines = final.parse_spines(VALID_SPINES)
    sketch_b_film = out_dir / "sketch-b" / "film"
    _copy_tcp_fixture(sketch_b_film)
    (sketch_b_film / "film.mp4").write_bytes(b"sketch-b-video")
    (sketch_b_film / "film.json").write_text(
        json.dumps({"chapters": [{"chapter": 1, "start": 0.0, "end": 60.0}]}), encoding="utf-8"
    )
    (out_dir / "sheet-b.png").write_bytes(PNG_MAGIC + b"sheet-b")
    (out_dir / "sketches.md").write_text(
        f"# Sketches\n\n## Sketch b\n- Spine: {spines['b']}\n- Family: claude\n"
        f"- Film: {sketch_b_film / 'film.mp4'}\n- Length: 60.0 s\n- Repair turns: 0\n- Failures: none\n",
        encoding="utf-8",
    )
    if prediction is not None:
        (out_dir / "prediction.md").write_text(
            f"Prediction: {prediction}\nReason one.\nReason two.\nReason three.\n", encoding="utf-8"
        )
    return sketch_b_film


def test_detail_flow_two_rounds_staging_pick_append_and_teachback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = (tmp_path / "run").resolve()
    _seed_detail_dir(out_dir, prediction="b")
    # Put stale bytes in sheet-b.png to verify detail rebuilds it from sketch-b/film.
    (out_dir / "sheet-b.png").write_bytes(PNG_MAGIC + b"stale-pick-sheet")

    def tagged_sheet(film_dir: Path, out: Path) -> bool:
        if not (film_dir / "film.mp4").is_file():
            return False
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(PNG_MAGIC + b"from:" + (film_dir / "film.mp4").read_bytes())
        return True

    calls: list[tuple[str, str, Path, tuple[str, ...]]] = []
    director_seq = [
        "Notes: 1\n\n1. [TASTE 1.9] 00:00 — opening shows the tree early.\n",
        "Notes: 1\n\n1. [GLOSSARY frozen] 00:40 — frame holds too long.\n",
        "Notes: 0\n",
    ]
    monkeypatch.setattr(final, "write", _base_writer(calls, director_notes=director_seq))
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    monkeypatch.setattr(final, "make_sheet", tagged_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda d: 62.5 if d.parent.name.startswith("round") else 60.0)

    rc = final.detail(
        out_dir, pick="b", note="Make the +1 sequence jump unmistakably clear",
        rounds=4, now="2026-12-09T12:00:00Z",
    )
    assert rc == 0
    stdout = capsys.readouterr().out
    assert "predicted" not in stdout.lower()
    assert "prediction" not in stdout.lower()
    assert stdout.strip().splitlines()[-1] == f"final: {out_dir / 'final' / 'round2' / 'film' / 'film.mp4'}"

    updated_premise = (out_dir / "premise.md").read_text(encoding="utf-8")
    assert "Subject: Why does TCP need a three-way handshake?" in updated_premise
    assert "Make the +1 sequence jump unmistakably clear" not in updated_premise
    his_notes = (out_dir / "his-notes.md").read_text(encoding="utf-8")
    assert "Make the +1 sequence jump unmistakably clear" in his_notes

    pick_text = (out_dir / "pick.md").read_text(encoding="utf-8")
    assert "Pick: b\n" in pick_text
    assert "Note: Make the +1 sequence jump unmistakably clear\n" in pick_text
    assert "Time: 2026-12-09T12:00:00Z\n" in pick_text
    assert "Predicted: b\n" in pick_text
    assert "Matched: yes\n" in pick_text

    r1 = out_dir / "final" / "round1"
    r2 = out_dir / "final" / "round2"
    r3 = out_dir / "final" / "round3"
    for rdir in (r1, r2):
        assert (rdir / "notes.md").is_file()
        assert (rdir / "treatment.md").is_file()
        assert (rdir / "film" / "film.mp4").is_file()
        assert (rdir / "sheet.png").read_bytes().startswith(PNG_MAGIC)
        assert (rdir / "previous" / "film" / "film.mp4").is_file()
        assert (rdir / "previous" / "sheet.png").is_file()
        assert (rdir / "reference" / "TASTE.md").is_file()
        assert (rdir / "reference" / "GLOSSARY.md").is_file()
    # Round 3 watched round 2's cut and passed with Notes: 0 (no writer ran in round 3).
    assert (r3 / "notes.md").read_text(encoding="utf-8").strip() == "Notes: 0"
    assert not (r3 / "film").exists()
    assert (r3 / "previous" / "film" / "film.mp4").read_bytes() == b"video-round2"

    # Round 1 got a freshly rebuilt sheet for sketch-b; round 2 got round 1's video and sheet.
    assert (r1 / "previous" / "film" / "film.mp4").read_bytes() == b"sketch-b-video"
    assert (r1 / "previous" / "sheet.png").read_bytes() == PNG_MAGIC + b"from:sketch-b-video"
    assert (r2 / "previous" / "film" / "film.mp4").read_bytes() == b"video-round1"
    assert (r2 / "previous" / "sheet.png").read_bytes() == PNG_MAGIC + b"from:video-round1"

    # Director sees reference/ (TASTE.md, GLOSSARY.md), premise.md, and previous/ BEFORE running.
    director_calls = [
        (fam, prompt, folder, entries)
        for fam, prompt, folder, entries in calls
        if "notes.md" in prompt and "Notes: 0" in prompt
    ]
    assert len(director_calls) == 3
    assert director_calls[0][0] == "gpt"
    assert director_calls[0][3] == ("premise.md", "previous", "reference")
    assert "previous/film/film.mp4" in director_calls[0][1]
    assert "reference/TASTE.md" in director_calls[0][1]
    assert "reference/GLOSSARY.md" in director_calls[0][1]
    assert "Plussing" not in director_calls[0][1]

    writer_calls = [
        (fam, prompt, folder, entries)
        for fam, prompt, folder, entries in calls
        if "Detail round" in prompt
    ]
    assert len(writer_calls) == 2
    assert [fam for fam, _, _, _ in writer_calls] == ["gpt", "gpt"]
    assert "previous/film" in writer_calls[0][1]
    assert "reference" in writer_calls[0][3]

    # rounds.md records every round (round, whose notes, note count, cut length, UTC time).
    rounds_md = (out_dir / "final" / "rounds.md").read_text(encoding="utf-8")
    assert "| 1 | director | 1 | 62.5 s | 2026-12-09T12:00:00Z |" in rounds_md
    assert "| 2 | director | 1 | 62.5 s | 2026-12-09T12:00:00Z |" in rounds_md
    assert "| 3 | director | 0 | 62.5 s | 2026-12-09T12:00:00Z |" in rounds_md

    # Teach-back runs in final/teach-back/ holding ONLY film.mp4 (from the director-passed cut).
    tb_calls = [(fam, prompt, folder, entries) for fam, prompt, folder, entries in calls if "retelling.txt" in prompt]
    assert len(tb_calls) == 1
    assert tb_calls[0][0] == "gpt"
    assert tb_calls[0][2] == out_dir / "final" / "teach-back"
    assert tb_calls[0][3] == ("film.mp4",)
    assert (out_dir / "final" / "teach-back" / "film.mp4").read_bytes() == b"video-round2"
    assert "film.mp4" in tb_calls[0][1]
    assert "three-way handshake" not in tb_calls[0][1]
    assert "backend engineers" not in tb_calls[0][1]
    assert "sequence jump" not in tb_calls[0][1]

    teachback = (out_dir / "final" / "teach-back.md").read_text(encoding="utf-8")
    takeaway_pos = teachback.index("Each side must hear its own starting number echoed back in three trips.")
    retelling_pos = teachback.index("A client and server each choose a starting sequence number.")
    assert takeaway_pos < retelling_pos

    # Moving final/ away and running detail again appends a second block to pick.md; a failed round sheet says so and still counts.
    shutil.move(str(out_dir / "final"), str(out_dir / "final-old"))
    (out_dir / "prediction.md").write_text("Prediction: a\nOther.\n", encoding="utf-8")
    monkeypatch.setattr(
        final, "write",
        _base_writer([], director_notes=["Notes: 1\n\n1. [TASTE 4.1] Slow down.\n", "Notes: 0\n"]),
    )
    monkeypatch.setattr(
        final, "make_sheet",
        lambda film_dir, out: False if out.name == "sheet.png" else tagged_sheet(film_dir, out),
    )
    assert final.detail(out_dir, pick="b", note="Second pass", rounds=1, now="2026-12-09T13:00:00Z") == 0
    assert "detail: round 1 sheet could not be made" in capsys.readouterr().out
    pick_text2 = (out_dir / "pick.md").read_text(encoding="utf-8")
    assert pick_text2.count("Pick: b\n") == 2
    assert "Matched: yes\n" in pick_text2
    assert "Predicted: a\nMatched: no\n" in pick_text2


def test_detail_stops_on_first_no_notes_and_passes_watched_sketch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = (tmp_path / "run").resolve()
    sketch_film = _seed_detail_dir(out_dir, prediction="b")
    calls: list[tuple[str, str, Path, tuple[str, ...]]] = []
    monkeypatch.setattr(final, "write", _base_writer(calls, director_notes=["Notes: 0\n"]))
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _d: 58.0)

    rc = final.detail(out_dir, pick="b", now="2026-12-10T14:00:00Z")
    assert rc == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[-1] == f"final: {sketch_film / 'film.mp4'}"

    director_calls = [c for c in calls if "notes.md" in c[1] and "Notes: 0" in c[1]]
    writer_calls = [c for c in calls if "Detail round" in c[1]]
    assert len(director_calls) == 1
    assert len(writer_calls) == 0
    assert "reference" in director_calls[0][3]
    assert (out_dir / "final" / "round1" / "reference" / "TASTE.md").is_file()
    assert (out_dir / "final" / "round1" / "reference" / "GLOSSARY.md").is_file()
    assert (out_dir / "final" / "round1" / "previous" / "film" / "film.mp4").read_bytes() == b"sketch-b-video"
    assert not (out_dir / "final" / "round1" / "film").exists()
    assert (out_dir / "final" / "final.txt").read_text(encoding="utf-8").strip() == str(sketch_film / "film.mp4")
    rounds_md = (out_dir / "final" / "rounds.md").read_text(encoding="utf-8")
    assert "| 1 | director | 0 | 58.0 s | 2026-12-10T14:00:00Z |" in rounds_md


def test_detail_stops_at_cap_leaves_unanswered_notes_and_keeps_last_watched_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = (tmp_path / "run").resolve()
    _seed_detail_dir(out_dir, prediction="b")
    calls: list[tuple[str, str, Path, tuple[str, ...]]] = []
    watched_bytes: list[tuple[str, bytes]] = []
    always_two = (
        "Notes: 2\n\n"
        "1. [TASTE 1.9] 00:00 — opening shows later parts.\n"
        "2. [GLOSSARY frozen] 00:35 — picture stays still.\n"
    )
    base_standin = _base_writer(calls, watched=watched_bytes, director_notes=[always_two])
    monkeypatch.setattr(final, "write", base_standin)
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _d: 61.0)

    rc = final.detail(out_dir, pick="b", rounds=2, now="2026-12-10T14:10:00Z")
    assert rc == 0
    out = capsys.readouterr().out
    assert "reached cap of 2 writer round(s) with 2 note(s) left" in out
    final_video = out_dir / "final" / "round2" / "film" / "film.mp4"
    assert out.strip().splitlines()[-1] == f"final: {final_video}"
    assert (out_dir / "final" / "final.txt").read_text(encoding="utf-8").strip() == str(final_video)

    director_calls = [c for c in calls if "notes.md" in c[1] and "Notes: 0" in c[1]]
    writer_calls = [c for c in calls if "Detail round" in c[1]]
    # Cap of 2 writer rounds -> writer ran twice (round1, round2), director watched 3 times (round1, round2, round3).
    assert len(writer_calls) == 2
    assert len(director_calls) == 3
    assert director_calls[2][2] == out_dir / "final" / "round3"
    assert watched_bytes == [
        ("round1", b"sketch-b-video"),
        ("round2", b"video-round1"),
        ("round3", b"video-round2"),
        ("teach-back", b"video-round2"),
    ]
    assert (out_dir / "final" / "round3" / "notes.md").read_text(encoding="utf-8") == always_two
    assert not (out_dir / "final" / "round3" / "film").exists()
    assert (out_dir / "final" / "teach-back" / "film.mp4").read_bytes() == b"video-round2"
    rounds_md = (out_dir / "final" / "rounds.md").read_text(encoding="utf-8")
    assert "| 1 | director | 2 | 61.0 s | 2026-12-10T14:10:00Z |" in rounds_md
    assert "| 2 | director | 2 | 61.0 s | 2026-12-10T14:10:00Z |" in rounds_md
    assert "| 3 | director | 2 | 61.0 s | 2026-12-10T14:10:00Z |" in rounds_md


@pytest.mark.parametrize(
    "bad_notes",
    [
        "",
        "Everything looks great, ship it!\n",
        "Notes: none\n",
        "Notes: 0\n\nWait, actually fix the opening.\n",
        "Notes: 2\n\n1. [TASTE 1.9] Only one note here.\n",
        "Notes: 1\n\nJust a prose paragraph without a note list.\n",
        "Notes: 2\n\n1. First.\n3. Skipped number two.\n",
    ],
)
def test_detail_malformed_notes_fails_with_clear_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_notes: str
) -> None:
    out_dir = (tmp_path / "run").resolve()
    _seed_detail_dir(out_dir, prediction="b")
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=[bad_notes]))
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)

    with pytest.raises(SystemExit, match="malformed"):
        final.detail(out_dir, pick="b", rounds=2, now="2026-12-10T14:15:00Z")


def test_parse_notes_valid_forms() -> None:
    assert final_io.parse_notes("Notes: 0\n") == 0
    assert final_io.parse_notes("Notes: 0   \r\n\r\n") == 0
    assert final_io.parse_notes("Notes: 2\n\n1. [TASTE 1.9] One.\n2. [Premise] Two.\n") == 2
    assert (
        final_io.parse_notes(
            "Notes: 2\r\n\r\n"
            "1. [TASTE 1.9] One.\r\n"
            "   Indented continuation line.\r\n"
            "\r\n"
            "2. [Premise] Two.\r\n"
            "\tTab-indented continuation.\r\n\r\n"
        )
        == 2
    )


@pytest.mark.parametrize(
    ("bad_notes", "expected_line"),
    [
        ("Notes: 1\n1. Missing blank line after header.\n", "line 2"),
        ("Notes: 1\n\n1. First.\n2) Another numbering style.\n", "line 4"),
        ("Notes: 1\n\n1. First.\n\n## Summary\nLooks close.\n", "line 5"),
        ("Notes: 1\n\n1. First.\nUnindented left-margin line.\n", "line 4"),
        ("Notes: 1\n\n1. First.\n2. Extra item.\n", "line 4"),
        ("Notes: 2\n\n1. First.\n3. Skipped two.\n", "line 4"),
        ("Notes: 2\n\n## 1. Opening\n- detail\n\n## 2. Turn\n", "line 3"),
        ("Notes: 2\n\n- [TASTE 1.1] One.\n- [GLOSSARY frozen] Two.\n", "line 3"),
        ("Notes: 1\n\n   Indented before item 1.\n1. First.\n", "line 3"),
        ("Notes: 1\n\n01. Leading zero.\n", "line 3"),
        ("Notes: 2\n\n1. First.\n", "end of file"),
        ("Notes: 1\n\n", "end of file"),
    ],
)
def test_parse_notes_rejects_malformed_lines(bad_notes: str, expected_line: str) -> None:
    with pytest.raises(ValueError, match=expected_line):
        final_io.parse_notes(bad_notes)


def test_note_refuses_before_detail(tmp_path: Path) -> None:
    out_dir = (tmp_path / "run").resolve()
    _seed_detail_dir(out_dir, prediction="b")

    with pytest.raises(SystemExit, match="has no cut yet"):
        final.note(out_dir, "start on the query alone")
    assert not (out_dir / "his-notes.md").exists()
    assert not (out_dir / "final").exists()

    # An empty final/ folder with no cuts is also refused.
    (out_dir / "final").mkdir()
    with pytest.raises(SystemExit, match="has no cut yet"):
        final.note(out_dir, "start on the query alone")
    assert not (out_dir / "his-notes.md").exists()

    with pytest.raises(SystemExit, match="non-empty"):
        final.note(out_dir, "   ")


def test_note_refuses_after_unfinished_detail_and_requires_final_txt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Unfinished round1 (director wrote malformed notes): round1/ and pick.md exist, no final.txt.
    out_dir = (tmp_path / "unfinished-r1").resolve()
    _seed_detail_dir(out_dir, prediction="b")
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=["not valid notes\n"]))
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    with pytest.raises(SystemExit, match="malformed"):
        final.detail(out_dir, pick="b", rounds=2, now="2026-12-10T14:00:00Z")
    assert (out_dir / "final" / "round1").is_dir()
    assert (out_dir / "pick.md").is_file()
    assert not (out_dir / "final" / "final.txt").exists()

    with pytest.raises(SystemExit, match="has no cut yet"):
        final.note(out_dir, "start on the query alone")
    assert not (out_dir / "his-notes.md").exists()
    assert not (out_dir / "final" / "round2").exists()

    # Director crashes on round 2 after round 1 rendered: still no final.txt, so note refuses.
    out_r2 = (tmp_path / "unfinished-r2").resolve()
    _seed_detail_dir(out_r2, prediction="b")
    base_standin = _base_writer(
        [], director_notes=["Notes: 1\n\n1. [TASTE 4.1] Slow down.\n", "Notes: 0\n"]
    )

    def crash_on_r2_director(family: final.Family, prompt: str, folder: Path, *, videos: Sequence[Path] = ()) -> None:
        if folder.name == "round2" and "notes.md" in prompt and "Notes: 0" in prompt:
            raise final.FamilyFailed(family.name, "director crashed")
        base_standin(family, prompt, folder)

    monkeypatch.setattr(final, "write", crash_on_r2_director)
    with pytest.raises(final.FamilyFailed, match="director crashed"):
        final.detail(out_r2, pick="b", rounds=2, now="2026-12-10T14:00:00Z")
    assert (out_r2 / "final" / "round1" / "film" / "film.mp4").is_file()
    assert not (out_r2 / "final" / "final.txt").exists()
    with pytest.raises(SystemExit, match="unfinished work"):
        final.note(out_r2, "fix opening")
    assert not (out_r2 / "his-notes.md").exists()

    # A final.txt naming a missing film is also refused.
    (out_r2 / "final" / "final.txt").write_text(
        str(out_r2 / "final" / "round99" / "film" / "film.mp4") + "\n", encoding="utf-8"
    )
    with pytest.raises(SystemExit, match="unfinished work"):
        final.note(out_r2, "fix opening")
    assert not (out_r2 / "his-notes.md").exists()


def test_note_appends_verbatim_continues_rounds_and_passes_all_his_notes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = (tmp_path / "run").resolve()
    _seed_detail_dir(out_dir, prediction="b")

    calls: list[tuple[str, str, Path, tuple[str, ...]]] = []
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _d: 64.0)

    # First run detail: round 1 has 1 note -> writer makes round1/film -> round 2 passes with Notes: 0.
    monkeypatch.setattr(
        final, "write",
        _base_writer(calls, director_notes=["Notes: 1\n\n1. [TASTE 4.1] Pause longer.\n", "Notes: 0\n"]),
    )
    assert final.detail(out_dir, pick="b", rounds=4, now="2026-12-10T14:00:00Z") == 0
    capsys.readouterr()

    # Patrik's first note (verbatim, with deliberate casing/spacing).
    note1 = "i dont like the start anymore.  keep query alone"
    calls_n1: list[tuple[str, str, Path, tuple[str, ...]]] = []
    monkeypatch.setattr(
        final, "write",
        _base_writer(
            calls_n1,
            director_notes=["Notes: 1\n\n1. [His note] 00:05 — dimmed tree still visible.\n", "Notes: 0\n"],
        ),
    )
    assert final.note(out_dir, note1, rounds=4, now="2026-12-10T14:30:00Z") == 0
    out1 = capsys.readouterr().out
    assert out1.strip().splitlines()[-1] == f"final: {out_dir / 'final' / 'round4' / 'film' / 'film.mp4'}"

    # Verbatim note + date in DIR/his-notes.md.
    his_text1 = (out_dir / "his-notes.md").read_text(encoding="utf-8")
    assert "## 2026-12-10" in his_text1
    assert note1 in his_text1

    # Round 3 answered Patrik's note (his-notes.md, no notes.md) from round1/film.
    r3 = out_dir / "final" / "round3"
    assert (r3 / "his-notes.md").is_file()
    assert not (r3 / "notes.md").exists()
    assert (r3 / "previous" / "film" / "film.mp4").read_bytes() == b"video-round1"
    assert (r3 / "film" / "film.mp4").read_bytes() == b"video-round3"

    # Round 4 director watched round3/film, saw reference/ + his-notes, and writer in round 4 also got his-notes.
    r4 = out_dir / "final" / "round4"
    assert (r4 / "notes.md").is_file()
    assert not (r4 / "his-notes.md").exists()
    assert (r4 / "reference" / "his-notes.md").is_file()
    assert (r4 / "previous" / "film" / "film.mp4").read_bytes() == b"video-round3"
    r5 = out_dir / "final" / "round5"
    assert (r5 / "notes.md").read_text(encoding="utf-8").strip() == "Notes: 0"
    assert not (r5 / "film").exists()

    n1_directors = [c for c in calls_n1 if "notes.md" in c[1] and "Notes: 0" in c[1]]
    n1_writers = [c for c in calls_n1 if "rewrite from Patrik's note" in c[1] or "Detail round" in c[1]]
    assert len(n1_directors) == 2
    assert len(n1_writers) == 2
    assert all(note1 in p for _, p, _, _ in n1_directors)
    assert all(note1 in p for _, p, _, _ in n1_writers)
    assert all("reference" in e for _, _, _, e in n1_directors)

    # Patrik's second note: appended oldest-first; continues at round6 (writer) and round7 (director).
    note2 = "keep the closing beat warm and unhurried"
    calls_n2: list[tuple[str, str, Path, tuple[str, ...]]] = []
    monkeypatch.setattr(final, "write", _base_writer(calls_n2, director_notes=["Notes: 0\n"]))
    assert final.note(out_dir, note2, rounds=4, now="2026-12-10T15:00:00Z") == 0
    out2 = capsys.readouterr().out
    assert out2.strip().splitlines()[-1] == f"final: {out_dir / 'final' / 'round6' / 'film' / 'film.mp4'}"

    his_text2 = (out_dir / "his-notes.md").read_text(encoding="utf-8")
    assert his_text2.index(note1) < his_text2.index(note2)
    assert (out_dir / "final" / "round6" / "previous" / "film" / "film.mp4").read_bytes() == b"video-round4"
    assert (out_dir / "final" / "round6" / "his-notes.md").is_file()
    assert not (out_dir / "final" / "round6" / "notes.md").exists()
    assert (out_dir / "final" / "round7" / "notes.md").read_text(encoding="utf-8").strip() == "Notes: 0"

    n2_writer = next(p for _, p, _, _ in calls_n2 if "rewrite from Patrik's note" in p)
    n2_director = next(p for _, p, _, _ in calls_n2 if "notes.md" in p and "Notes: 0" in p)
    n2_all_notes = n2_writer.split("All of Patrik's notes so far", 1)[1]
    assert n2_all_notes.index(note1) < n2_all_notes.index(note2)
    assert n2_director.index(note1) < n2_director.index(note2)

    rounds_md = (out_dir / "final" / "rounds.md").read_text(encoding="utf-8")
    for expected in (
        "| 1 | director | 1 | 64.0 s | 2026-12-10T14:00:00Z |",
        "| 2 | director | 0 | 64.0 s | 2026-12-10T14:00:00Z |",
        "| 3 | patrik | 1 | 64.0 s | 2026-12-10T14:30:00Z |",
        "| 4 | director | 1 | 64.0 s | 2026-12-10T14:30:00Z |",
        "| 5 | director | 0 | 64.0 s | 2026-12-10T14:30:00Z |",
        "| 6 | patrik | 1 | 64.0 s | 2026-12-10T15:00:00Z |",
        "| 7 | director | 0 | 64.0 s | 2026-12-10T15:00:00Z |",
    ):
        assert expected in rounds_md


def test_note_works_after_detail_passed_sketch_on_round_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = (tmp_path / "run").resolve()
    _seed_detail_dir(out_dir, prediction="b")
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _d: 60.0)
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=["Notes: 0\n"]))
    assert final.detail(out_dir, pick="b", now="2026-12-10T14:00:00Z") == 0
    capsys.readouterr()

    monkeypatch.setattr(final, "write", _base_writer([], director_notes=["Notes: 0\n"]))
    assert final.note(out_dir, "tighten the opening", now="2026-12-10T14:05:00Z") == 0
    assert (out_dir / "final" / "round2" / "previous" / "film" / "film.mp4").read_bytes() == b"sketch-b-video"
    assert (out_dir / "final" / "round2" / "his-notes.md").is_file()
    assert (out_dir / "final" / "round3" / "notes.md").read_text(encoding="utf-8").strip() == "Notes: 0"


def test_note_stops_at_cap_counting_his_note_writer_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = (tmp_path / "run").resolve()
    _seed_detail_dir(out_dir, prediction="b")

    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _d: 60.0)
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=["Notes: 0\n"]))
    assert final.detail(out_dir, pick="b", now="2026-12-10T14:00:00Z") == 0
    capsys.readouterr()

    always_one = "Notes: 1\n\n1. [His note] 00:02 — opening still shows extra context.\n"

    # --rounds 1: Patrik's writer counts as the 1st and only writer round; director watches it and stops.
    calls1: list[tuple[str, str, Path, tuple[str, ...]]] = []
    watched1: list[tuple[str, bytes]] = []
    base1 = _base_writer(calls1, watched=watched1, director_notes=[always_one])
    monkeypatch.setattr(final, "write", base1)
    assert final.note(out_dir, "start on query alone", rounds=1, now="2026-12-10T14:10:00Z") == 0
    out1 = capsys.readouterr().out
    assert "reached cap of 1 writer round(s) with 1 note(s) left" in out1
    r2_video = out_dir / "final" / "round2" / "film" / "film.mp4"
    assert out1.strip().splitlines()[-1] == f"final: {r2_video}"
    assert (out_dir / "final" / "final.txt").read_text(encoding="utf-8").strip() == str(r2_video)
    writers1 = [c for c in calls1 if "rewrite from Patrik's note" in c[1] or "Detail round" in c[1]]
    directors1 = [c for c in calls1 if "notes.md" in c[1] and "Notes: 0" in c[1]]
    assert len(writers1) == 1
    assert len(directors1) == 1
    assert watched1 == [("round3", b"video-round2"), ("teach-back", b"video-round2")]
    assert not (out_dir / "final" / "round3" / "film").exists()
    assert (out_dir / "final" / "round3" / "notes.md").read_text(encoding="utf-8") == always_one

    # --rounds 2: Patrik's writer (round4) + 1 director-driven writer (round5), then round6 stops.
    calls2: list[tuple[str, str, Path, tuple[str, ...]]] = []
    watched2: list[tuple[str, bytes]] = []
    base2 = _base_writer(calls2, watched=watched2, director_notes=[always_one])
    monkeypatch.setattr(final, "write", base2)
    assert final.note(out_dir, "keep the closing calm", rounds=2, now="2026-12-10T14:20:00Z") == 0
    out2 = capsys.readouterr().out
    assert "reached cap of 2 writer round(s) with 1 note(s) left" in out2
    r5_video = out_dir / "final" / "round5" / "film" / "film.mp4"
    assert out2.strip().splitlines()[-1] == f"final: {r5_video}"
    assert (out_dir / "final" / "final.txt").read_text(encoding="utf-8").strip() == str(r5_video)
    writers2 = [c for c in calls2 if "rewrite from Patrik's note" in c[1] or "Detail round" in c[1]]
    directors2 = [c for c in calls2 if "notes.md" in c[1] and "Notes: 0" in c[1]]
    assert len(writers2) == 2
    assert len(directors2) == 2
    assert watched2 == [
        ("round5", b"video-round4"), ("round6", b"video-round5"), ("teach-back", b"video-round5"),
    ]
    assert not (out_dir / "final" / "round6" / "film").exists()


def test_failed_writer_round_recorded_in_rounds_md_and_resumed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    watched: list[tuple[str, bytes]] = []

    def broken_render(_folder: Path) -> tuple[int, str]:
        return 1, "simulated render crash"

    monkeypatch.setattr(final, "REPAIRS", 1)
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _d: 60.0)

    # Director-driven writer round fails to render: rounds.md still records round 1 before stopping.
    out_detail = (tmp_path / "detail-fail").resolve()
    _seed_detail_dir(out_detail, prediction="b")
    monkeypatch.setattr(
        final, "write",
        _base_writer([], watched=watched, director_notes=["Notes: 1\n\n1. [TASTE 4.1] Slow down.\n"]),
    )
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=broken_render))
    with pytest.raises(SystemExit, match="did not render a film"):
        final.detail(out_detail, pick="b", rounds=2, now="2026-12-10T14:00:00Z")
    assert not (out_detail / "final" / "final.txt").exists()
    detail_rounds = (out_detail / "final" / "rounds.md").read_text(encoding="utf-8")
    assert detail_rounds.splitlines().count(
        "| 1 | director | 1 | render failed | 2026-12-10T14:00:00Z |"
    ) == 1

    assert watched == [("round1", b"sketch-b-video")]
    watched.clear()

    # Completed detail followed by a failed film note render, then a successful resume.
    out_note = (tmp_path / "note-fail").resolve()
    _seed_detail_dir(out_note, prediction="b")
    monkeypatch.setattr(
        final, "write",
        _base_writer([], watched=watched, director_notes=["Notes: 1\n\n1. [TASTE 4.1] Slow down.\n", "Notes: 0\n"]),
    )
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    assert final.detail(out_note, pick="b", rounds=4, now="2026-12-10T14:00:00Z") == 0
    capsys.readouterr()
    r1_video = out_note / "final" / "round1" / "film" / "film.mp4"
    assert (out_note / "final" / "final.txt").read_text(encoding="utf-8").strip() == str(r1_video)

    # Terminal render failure on round 3 records "render failed" and preserves final.txt.
    monkeypatch.setattr(final, "write", _base_writer([], watched=watched, director_notes=["Notes: 0\n"]))
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=broken_render))
    with pytest.raises(SystemExit, match="did not render a film"):
        final.note(out_note, "first note that fails render", now="2026-12-10T14:30:00Z")
    assert (out_note / "final" / "final.txt").read_text(encoding="utf-8").strip() == str(r1_video)
    rounds_after_fail = (out_note / "final" / "rounds.md").read_text(encoding="utf-8")
    assert rounds_after_fail.splitlines().count(
        "| 3 | patrik | 1 | render failed | 2026-12-10T14:30:00Z |"
    ) == 1

    # Resume reuses the first round after the published cut.
    with pytest.raises(SystemExit, match="unfinished work"):
        final.note(out_note, "second note must wait")
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    assert final.resume(out_note, now="2026-12-10T15:00:00Z") == 0
    assert watched == [
        ("round1", b"sketch-b-video"), ("round2", b"video-round1"), ("teach-back", b"video-round1"),
        ("round3", b"video-round2"), ("teach-back", b"video-round2"),
    ]
    r2_video = out_note / "final" / "round2" / "film" / "film.mp4"
    assert (out_note / "final" / "round2" / "previous" / "film" / "film.mp4").read_bytes() == b"video-round1"
    assert (out_note / "final" / "final.txt").read_text(encoding="utf-8").strip() == str(r2_video)
    rounds_all = (out_note / "final" / "rounds.md").read_text(encoding="utf-8")
    for expected in (
        "| 1 | director | 1 | 60.0 s | 2026-12-10T14:00:00Z |",
        "| 2 | director | 0 | 60.0 s | 2026-12-10T14:00:00Z |",
        "| 3 | patrik | 1 | render failed | 2026-12-10T14:30:00Z |",
        "| 2 | patrik | 1 | 60.0 s | 2026-12-10T15:00:00Z |",
        "| 3 | director | 0 | 60.0 s | 2026-12-10T15:00:00Z |",
    ):
        assert rounds_all.splitlines().count(expected) == 1


def test_detail_retry_after_sheet_interruption_does_not_append_note_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_dir = (tmp_path / "run").resolve()
    _seed_detail_dir(out_dir, prediction="b")
    raw_note = "Keep the handshake explanation brief."

    def interrupted_sheet(_film: Path, _sheet: Path) -> bool:
        assert (out_dir / "his-notes.md").read_text(encoding="utf-8").count(raw_note) == 1
        raise KeyboardInterrupt("simulated sheet interruption")

    monkeypatch.setattr(final, "make_sheet", interrupted_sheet)
    with pytest.raises(KeyboardInterrupt, match="simulated sheet interruption"):
        final.detail(out_dir, pick="b", note=raw_note, now="2026-12-10T14:00:00Z")

    assert (out_dir / "final").is_dir()
    with pytest.raises(SystemExit, match="already exists"):
        final.detail(out_dir, pick="b", note=raw_note, now="2026-12-10T14:00:00Z")
    assert (out_dir / "his-notes.md").read_text(encoding="utf-8").count(raw_note) == 1


def test_detail_note_goes_to_his_notes_at_top_priority_not_premise_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_dir = (tmp_path / "run").resolve()
    _seed_detail_dir(out_dir, prediction="b")
    raw_note = "keep  the  query  alone  at start"
    calls: list[tuple[str, str, Path, tuple[str, ...]]] = []
    monkeypatch.setattr(
        final, "write",
        _base_writer(
            calls,
            director_notes=["Notes: 1\n\n1. [His note] 00:00 — extra context shown.\n", "Notes: 0\n"],
        ),
    )
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _d: 60.0)

    assert final.detail(out_dir, pick="b", note=raw_note, rounds=4, now="2026-12-10T14:00:00Z") == 0

    his_text = (out_dir / "his-notes.md").read_text(encoding="utf-8")
    assert "## 2026-12-10" in his_text
    assert raw_note in his_text

    premise_text = (out_dir / "premise.md").read_text(encoding="utf-8")
    assert raw_note not in premise_text
    assert "Notes: none" in premise_text

    director_calls = [c for c in calls if "notes.md" in c[1] and "Notes: 0" in c[1]]
    writer_calls = [c for c in calls if "Detail round" in c[1]]
    assert len(director_calls) == 2
    assert len(writer_calls) == 1
    for _, prompt, folder, _ in director_calls:
        assert (folder / "reference" / "his-notes.md").is_file()
        assert prompt.index(raw_note) < prompt.index("reference/TASTE.md")
        assert prompt.index(raw_note) < prompt.index("## Premise card")
    assert raw_note in writer_calls[0][1]
    assert "Patrik's notes (highest priority" in writer_calls[0][1]


def test_symlinks_not_copied_into_next_folder_and_symlink_film_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_dir = (tmp_path / "run").resolve()
    sketch_b_film = _seed_detail_dir(out_dir, prediction="b")
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("do not leak\n", encoding="utf-8")
    secret_dir = tmp_path / "secret_dir"
    secret_dir.mkdir()
    (secret_dir / "nested.txt").write_text("do not leak dir\n", encoding="utf-8")
    (sketch_b_film / "linked.txt").symlink_to(secret_file)
    (sketch_b_film / "linked_dir").symlink_to(secret_dir)

    monkeypatch.setattr(final, "write", _base_writer([]))
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)

    assert final.detail(out_dir, pick="b", rounds=1, now="2026-12-09T12:00:00Z") == 0
    prev_film = out_dir / "final" / "round1" / "previous" / "film"
    assert (prev_film / "plan.txt").is_file()
    assert not (prev_film / "linked.txt").exists() and not (prev_film / "linked.txt").is_symlink()
    assert not (prev_film / "linked_dir").exists() and not (prev_film / "linked_dir").is_symlink()

    # Installing reference/ over an existing symlink unlinks it without writing into its target.
    ext_ref = tmp_path / "ext_ref"
    ext_ref.mkdir()
    work = tmp_path / "work_ref"
    work.mkdir()
    (work / "reference").symlink_to(ext_ref)
    final.copy_reference(work, "TCP", ())
    assert not (work / "reference").is_symlink() and (work / "reference" / "DESIGN.md").is_file()
    assert list(ext_ref.iterdir()) == []

    # A symlinked film/ directory counts as no film and is never written into.
    ext_film = tmp_path / "ext_film"
    ext_film.mkdir()
    (ext_film / "film.mp4").write_bytes(b"outside")
    sym_work = tmp_path / "sym_work"
    sym_work.mkdir()
    (sym_work / "film").symlink_to(ext_film)
    card = final.PremiseCard("TCP", "engineers", "Three trips.", "1 minute", "nothing", "none")
    _, _, ok, err = final._check_and_render(sym_work / "film", card)
    assert not ok and "symlink" in err
    assert not (ext_film / "floor.txt").exists()


def test_detail_refuses_existing_final_and_missing_writer_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_dir = (tmp_path / "run").resolve()
    _seed_detail_dir(out_dir, prediction="b")
    (out_dir / "final").mkdir()
    (out_dir / "final" / "keep.txt").write_text("do not delete\n", encoding="utf-8")
    before_premise = (out_dir / "premise.md").read_text(encoding="utf-8")

    with pytest.raises(SystemExit, match=f"already exists.*film resume {out_dir}"):
        final.detail(out_dir, pick="b", note="must not be written", rounds=1)
    assert (out_dir / "final" / "keep.txt").read_text(encoding="utf-8") == "do not delete\n"
    assert (out_dir / "premise.md").read_text(encoding="utf-8") == before_premise
    assert not (out_dir / "pick.md").exists()

    # Remove final/; if writer exits 0 without writing treatment.md and film/plan.txt, round fails plainly.
    shutil.rmtree(out_dir / "final")
    monkeypatch.setattr(final, "write", _base_writer([], write_detail_files=False))
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    with pytest.raises(SystemExit, match="treatment.md or film/plan.txt"):
        final.detail(out_dir, pick="b", rounds=1, now="2026-12-09T12:00:00Z")


@pytest.mark.parametrize("missing_round", [1, 2])
def test_claude_missing_sheet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing_round: int) -> None:
    _seed_detail_dir(tmp_path, prediction="b")
    calls = []
    monkeypatch.setattr(final, "write", _base_writer(calls))
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "film_seconds", lambda _: 60.0)
    monkeypatch.setattr(final, "make_sheet", lambda film, path: (
        missing_round == 2 and film.parent.name == "sketch-b" and _fake_sheet(film, path)
    ))
    with pytest.raises(SystemExit) as exc:
        final.detail(tmp_path, pick="b", director="claude")
    assert str(exc.value) == (
        f"film: detail round {missing_round} director (claude) failed: missing previous/sheet.png for claude; "
        f"log {tmp_path}/final/round{missing_round}/claude.log"
    )
    assert not any(d.name == f"round{missing_round}" for _, _, d, _ in calls)
    assert not (tmp_path / "final/final.txt").exists()


@pytest.fixture
def completed_detail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _seed_detail_dir(tmp_path, prediction="b")
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=["Notes: 0\n"]))
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    monkeypatch.setattr(final, "film_seconds", lambda _: 60.0)
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    assert final.detail(tmp_path, pick="b") == 0
    return tmp_path


def test_teachback_report_directory(completed_detail: Path) -> None:
    root = completed_detail / "final"
    report = root / "teach-back.md"
    report.unlink()
    report.mkdir()
    personal = report / "personal.txt"
    personal.write_text("keep")
    old = (root / "final.txt").read_text()
    with pytest.raises(SystemExit) as exc:
        final.note(completed_detail, "Slow down.", director="claude")
    assert str(exc.value) == f"film: expected a real file at {report}"
    assert not (root / "round2").exists()
    assert personal.read_text() == "keep"
    assert (root / "final.txt").read_text() == old


def test_teachback_cleanup_failure(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = completed_detail / "final"
    old = (root / "final.txt").read_text()
    rename = Path.rename

    def protected(path: Path, target: Path) -> Path:
        if path == root / "teach-back":
            raise PermissionError(path)
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", protected)
    with pytest.raises(SystemExit) as exc:
        final.note(completed_detail, "Slow down.")
    assert str(exc.value) == f"teach-back: cannot remove {root / 'teach-back'}"
    assert (root / "final.txt").read_text() == old


def test_claude_note_missing_sheet_recorded(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(final, "make_sheet", lambda *_: False)
    with pytest.raises(SystemExit, match=r"round 3 director \(claude\) failed: missing previous/sheet.png"):
        final.note(completed_detail, "Slow down.", director="claude")
    rows = (completed_detail / "final/rounds.md").read_text()
    assert rows.count("| 3 | director | 0 | no sheet for claude |") == 1


def test_claude_note_director_rounds(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(final, "write", _base_writer(calls))
    with pytest.raises(SystemExit, match="claude cannot watch"):
        final.main(["note", str(completed_detail), "Slow down.", "--director", "claude"])
    assert [(d.name, family) for family, prompt, d, _ in calls if "Notes: 0" in prompt] == [
        ("round3", "claude"), ("round4", "claude"),
    ]


def test_note_removes_stale_teachback(completed_detail: Path) -> None:
    root = completed_detail / "final"
    assert (root / "teach-back.md").is_file()
    assert (root / "teach-back/film.mp4").read_bytes() == b"sketch-b-video"
    with pytest.raises(SystemExit) as exc:
        final.note(completed_detail, "Slow down.", director="claude")
    assert str(exc.value) == (
        "film: note round 2 teach-back (claude) failed: teach-back: claude cannot watch the film; "
        f"log {root}/teach-back/claude.log"
    )
    assert Path((root / "final.txt").read_text().strip()).read_bytes() == b"video-round2"
    assert not (root / "teach-back.md").exists()
    assert not (root / "teach-back").exists()


def test_codex_leading_dash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        assert argv[argv.index("-i"):] == ["-i", "./-draft.mp4", "-C", str(cwd), "-"]
        return 0, "", "", False

    monkeypatch.setattr(final, "run_proc", fake_run)
    video = tmp_path / "-draft.mp4"
    video.write_bytes(b"cut")
    final.write(final.FAMILIES["gpt"], "Watch this.", tmp_path, videos=[video])


def test_director_commands_watching_postscript() -> None:
    assert final.FAMILIES["gpt"].watch_postscript == (
        "\n\nFor you only: you have no separate file tools, so use your shell to read and write "
        "files inside your folder (cat, ls, apply_patch and the like). "
        "Use your video viewing tool as instructed. You may also run ffprobe and ffmpeg "
        "read-only on attached films to measure them. Run nothing else."
    )


def test_codex_stdin_marker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        assert argv[argv.index("-i") + 2] == "-C"
        assert argv[-1] == "-" and stdin_text.startswith("Watch this.")
        return 0, "", "", False

    monkeypatch.setattr(final, "run_proc", fake_run)
    (tmp_path / "film.mp4").write_bytes(b"cut")
    final.write(final.FAMILIES["gpt"], "Watch this.", tmp_path, videos=[tmp_path / "film.mp4"])


@pytest.mark.parametrize("name, reason", [
    ("../outside.mp4", "video must be inside the task folder"),
    ("cut, revised/film.mp4", "relative video path contains a comma"),
])
def test_codex_invalid_attachment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, reason: str) -> None:
    monkeypatch.setattr(final, "run_proc", lambda *a, **kw: pytest.fail("unexpected Codex invocation"))
    folder = tmp_path / "round1"
    with pytest.raises(SystemExit) as exc:
        final.write(final.FAMILIES["gpt"], "Watch this.", folder, videos=[folder / name])
    assert str(exc.value) == f"gpt: {reason}"


def _record_reviews(monkeypatch: pytest.MonkeyPatch, executable: str, notes: str) -> list[tuple[str, bytes]]:
    standin = _base_writer([], director_notes=[notes])
    reviews = []

    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        prompt = stdin_text if stdin_text is not None else argv[argv.index("-p") + 1]
        if "Notes: 0" in prompt or "retelling.txt" in prompt:
            video = "film.mp4" if "retelling.txt" in prompt else "previous/film/film.mp4"
            assert argv[0] == executable
            assert (cwd / video).is_file()
            assert video in prompt and "attached" in prompt
            assert "video viewing tool" in prompt and "whole cut with sound" in prompt
            assert "sample densely wherever anything is in motion" in prompt.lower()
            if executable == "codex":
                assert argv == [
                    "codex", "exec", "--skip-git-repo-check", "--ephemeral", "-s", "workspace-write",
                    "-c", "notify=[]", "-c", 'approval_policy="never"',
                    "-m", "gpt-6.3-astra", "-i", video, "-C", str(cwd), "-",
                ]
                reviews.append((cwd.name, (cwd / video).read_bytes()))
                assert stdin_text == prompt and prompt not in argv
                assert prompt.endswith(final.FAMILIES["gpt"].watch_postscript)
            else:
                reviews.append((cwd.name, (cwd / video).read_bytes()))
                assert stdin_text is None and "-i" not in argv
        standin(final.FAMILIES[log_path.stem], prompt, cwd)
        return 0, "", "", False

    monkeypatch.setattr(final, "run_proc", fake_run)
    return reviews


def test_director_commands_after_failed_render(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed_detail_dir(tmp_path, prediction="b")
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _: 60.0)
    reviews = _record_reviews(monkeypatch, "codex", "Notes: 0\n")
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=lambda _: (1, "render failed")))
    assert final.detail(tmp_path, pick="b") == 0
    with pytest.raises(SystemExit, match="did not render"):
        final.note(tmp_path, "Slow down.")
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    with pytest.raises(SystemExit, match="unfinished work"):
        final.note(tmp_path, "Retry.")
    assert final.resume(tmp_path) == 0
    assert reviews == [
        ("round1", b"sketch-b-video"), ("teach-back", b"sketch-b-video"),
        ("round2", b"video-round1"), ("teach-back", b"video-round1"),
    ]


@pytest.mark.parametrize("options, executable", [
    ([], "codex"), (["--director", "gemini"], "agy"), (["--director", "gpt"], "codex"),
], ids=["default", "gemini", "gpt"])
@pytest.mark.parametrize("at_cap", [False, True])
def test_director_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                           options: list[str], executable: str, at_cap: bool) -> None:
    tmp_path = tmp_path / "cut, revised"
    _seed_detail_dir(tmp_path, prediction="b")
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _: 60.0)
    notes = "Notes: 1\n\n1. [TASTE 4.1] Slow down.\n" if at_cap else "Notes: 0\n"
    reviews = _record_reviews(monkeypatch, executable, notes)
    options = [*options, "--rounds", "1"]
    assert final.main(["detail", str(tmp_path), "--pick", "b", *options]) == 0
    assert final.main(["note", str(tmp_path), "Slow down.", *options]) == 0
    if at_cap:
        assert reviews == [
            ("round1", b"sketch-b-video"), ("round2", b"video-round1"), ("teach-back", b"video-round1"),
            ("round4", b"video-round3"), ("teach-back", b"video-round3"),
        ]
    else:
        assert reviews == [
            ("round1", b"sketch-b-video"), ("teach-back", b"sketch-b-video"),
            ("round3", b"video-round2"), ("teach-back", b"video-round2"),
        ]


@pytest.mark.parametrize("command, args", [("detail", ["--pick", "b"]), ("note", ["Slow down."])])
def test_unknown_director(tmp_path: Path, command: str, args: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        final.main([command, str(tmp_path), *args, "--director", "unknown"])
    assert str(exc.value) == f"film: unknown family 'unknown' (valid: {', '.join(final.FAMILIES)})"


def test_detail_non_hearing_director_gets_frame_sheet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out_dir = (tmp_path / "run").resolve()
    _seed_detail_dir(out_dir, prediction="b")

    calls: list[tuple[str, str, Path, tuple[str, ...]]] = []
    monkeypatch.setattr(final, "write", _base_writer(calls))
    monkeypatch.setattr(final, "tool", _fake_tool())
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)

    with pytest.raises(SystemExit) as exc:
        final.main(["detail", str(out_dir), "--pick", "b", "--director", "claude"])
    assert str(exc.value) == (
        "film: detail round 1 teach-back (claude) failed: teach-back: claude cannot watch the film; "
        f"log {out_dir / 'final'}/teach-back/claude.log"
    )
    assert (out_dir / "final/final.txt").is_file()
    assert all("retelling.txt" not in p for _, p, _, _ in calls)
    assert calls[0][0] == "claude"
    director_prompt = next(p for _, p, _, _ in calls if "Notes: 0" in p)
    assert "previous/sheet.png" in director_prompt
    assert "film.mp4" not in director_prompt


def test_command_lines_name_only_the_models_folder_unknown_family_and_example_filter(tmp_path: Path) -> None:
    folder = tmp_path / "work"

    gem = final.FAMILIES["gemini"].command("hello", folder, [])
    assert gem == [
        "agy", "-p", "hello", "--model", "gemini-4-neon-high", "--print-timeout", "0",
        "--disable-slash-commands", "--add-dir", str(folder),
    ]
    assert gem.count("--add-dir") == 1
    assert not final.FAMILIES["gemini"].stdin and final.FAMILIES["gemini"].can_watch

    cla = final.FAMILIES["claude"].command("hello", folder, [])
    assert cla == [
        "claude", "-p", "hello", "--model", "opus", "--permission-mode", "acceptEdits",
        "--allowedTools", "Read,Write,Edit,Glob,Grep",
        "--disallowedTools", "Bash,WebSearch,WebFetch,Task",
    ]
    assert "--add-dir" not in cla
    assert not final.FAMILIES["claude"].stdin and not final.FAMILIES["claude"].can_watch

    gpt = final.FAMILIES["gpt"].command("hello", folder, [])
    assert gpt == [
        "codex", "exec", "--skip-git-repo-check", "--ephemeral", "-s", "workspace-write",
        "-c", "notify=[]", "-c", 'approval_policy="never"',
        "-m", "gpt-6.3-astra", "-C", str(folder), "-",
    ]
    assert final.FAMILIES["gpt"].stdin and final.FAMILIES["gpt"].can_watch
    # codex has no file tools apart from its shell, so its prompts say the shell may read and write.
    assert "use your shell to read and write" in final.FAMILIES["gpt"].postscript
    assert final.FAMILIES["gemini"].postscript == "" and final.FAMILIES["claude"].postscript == ""

    for argv in (gem, cla, gpt):
        assert not any(bad in argv for bad in ("--dangerously-skip-permissions", "--yolo", "--full-auto"))

    with pytest.raises(ValueError, match="unknown family"):
        final._family("nonexistent")

    # _example_paths skips an example whose plan title shares a 4+-letter word with the subject.
    all_ex = final._example_paths("How photosynthesis converts light")
    assert len(all_ex) == len(final.EXAMPLE_FOLDERS)
    dns_ex = final._example_paths("How an address lookup works")
    assert all(p.name != "figure" for p in dns_ex)

    # Verify real `final.write` with python stand-ins: stdin delivery, log append, non-zero exit, missing program.
    stdin_fam = final.Family(
        "echo_stdin",
        lambda _p, _f, _v: [sys.executable, "-c", "import sys, pathlib; s = sys.stdin.read(); pathlib.Path('got.txt').write_text(s); print('logged-ok')"],
        stdin=True,
    )
    final.write(stdin_fam, "from-stdin", folder)
    assert (folder / "got.txt").read_text(encoding="utf-8") == "from-stdin"
    assert "logged-ok" in (folder / "echo_stdin.log").read_text(encoding="utf-8")

    failing_fam = final.Family(
        "boom", lambda _p, _f, _v: [sys.executable, "-c", "import sys; print('err', file=sys.stderr); sys.exit(3)"], stdin=False
    )
    with pytest.raises(final.FamilyFailed, match="exited with status 3"):
        final.write(failing_fam, "x", folder)
    assert "err" in (folder / "boom.log").read_text(encoding="utf-8")

    missing_fam = final.Family("missing", lambda _p, _f, _v: ["nonexistent_binary_for_test_final_xyz"], stdin=False)
    with pytest.raises(final.FamilyFailed, match="program not found"):
        final.write(missing_fam, "x", folder)


def test_bin_film_routes_sketch_and_detail_and_cli_parse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = (final.PACKAGE_ROOT / "bin" / "film").read_text(encoding="utf-8")
    assert 'module="film.make"' in script
    assert 'sketch|detail|note|resume) module="film.final" ;;' in script
    assert 'python -m "$module" "$@"' in script
    header = "\n".join(script.splitlines()[:7])
    assert "sketch" in header and "detail" in header and "note" in header and "resume" in header

    seen: list[tuple[str, object]] = []
    monkeypatch.setattr(final, "sketch", lambda r, a, m, o, f: (seen.append(("sketch", (r, a, m, o, tuple(f)))) or 0))
    monkeypatch.setattr(final, "detail", lambda d, p, n, r, director, writer: (seen.append(("detail", (d, p, n, r, director, writer))) or 0))
    monkeypatch.setattr(final, "note", lambda d, t, r, director, writer: (seen.append(("note", (d, t, r, director, writer))) or 0))

    assert final.main(["sketch", "--request", "TCP", "--audience", "devs", "--minutes", "2", "--out", str(tmp_path), "--families", "claude,gpt"]) == 0
    assert final.main(["detail", str(tmp_path), "--pick", "b", "--note", "tighter"]) == 0
    assert final.main(["note", str(tmp_path), "start on query alone", "--rounds", "2"]) == 0
    assert seen == [
        ("sketch", ("TCP", "devs", 2.0, tmp_path, ("claude", "gpt"))),
        ("detail", (tmp_path, "b", "tighter", 3, "gpt", "gpt")),
        ("note", (tmp_path, "start on query alone", 2, "gpt", "gpt")),
    ]


def test_real_lint_and_render_on_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run real child-process `lint` and `render` (plus `make_sheet`) on the TCP fixture with synthetic speech cache."""
    work_dir = tmp_path / "sketch-a"
    film_dir = work_dir / "film"
    _copy_tcp_fixture(film_dir)
    _seed_local_speech_cache(film_dir)
    good_ch1 = (film_dir / "ch1.txt").read_text(encoding="utf-8")
    (film_dir / "ch1.txt").write_text(good_ch1 + "\n> nobody.idle\n", encoding="utf-8")

    repairs_seen: list[str] = []

    def repair_standin(family: final.Family, prompt: str, folder: Path) -> None:
        del family
        repairs_seen.append(prompt)
        (folder / "film" / "ch1.txt").write_text(good_ch1, encoding="utf-8")

    monkeypatch.setattr(final, "write", repair_standin)
    monkeypatch.setattr(final, "REPAIRS", 1)
    monkeypatch.setattr(final, "LINT_REPAIRS", 0)

    card = final.PremiseCard(
        subject="Why does TCP need a three-way handshake?",
        audience="engineers",
        takeaway="Three messages confirm both starting sequence numbers.",
        length="1 minute",
        keep="nothing",
        notes="none",
    )
    video, repairs, err = final._lint_and_render(work_dir, final.FAMILIES["claude"], card, "three-way handshake")
    assert err == ""
    assert video == film_dir / "film.mp4"
    assert video is not None and video.is_file() and video.stat().st_size > 1000
    assert repairs == 1
    assert len(repairs_seen) == 1 and "nobody" in repairs_seen[0]
    assert (film_dir / "floor.txt").read_text(encoding="utf-8") == "48\n"
    assert (film_dir / "film.json").is_file()
    # film_seconds probes film.mp4 with ffprobe, ignoring film.json even if it disagrees.
    (film_dir / "film.json").write_text(
        json.dumps({"chapters": [{"chapter": 1, "start": 0.0, "end": 9999.0}]}), encoding="utf-8"
    )
    secs = final.film_seconds(film_dir)
    assert secs is not None and 10.0 < secs < 100.0

    sheet_out = tmp_path / "sheet-a.png"
    assert final.make_sheet(film_dir, sheet_out) is True
    assert sheet_out.read_bytes().startswith(PNG_MAGIC)


@pytest.mark.parametrize("failure", ["exit", "timeout", "missing", "malformed"])
def test_director_failed_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    _seed_detail_dir(tmp_path)
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)

    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        if failure == "malformed":
            (cwd / "notes.md").write_text("Notes: many")
        return int(failure == "exit"), "", "", failure == "timeout"

    monkeypatch.setattr(final, "run_proc", fake_run)
    with pytest.raises((SystemExit, final.FamilyFailed)):
        final.detail(tmp_path, "b")
    rows = (tmp_path / "final/rounds.md").read_text()
    assert rows.count("| 1 | director | 0 | director failed |") == 1
    assert not (tmp_path / "final/final.txt").exists()


@pytest.mark.parametrize("failure", ["replace", "report"])
def test_teachback_publication_failure(completed_detail: Path, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    root = completed_detail / "final"
    pointer = root / "final.txt"
    report = root / "teach-back.md"
    old = {p: p.read_bytes() for p in (pointer, report, root / "teach-back/film.mp4")}
    replace = final_io.os.replace
    unlink = Path.unlink

    def blocked_replace(src, dst):
        if dst == pointer:
            assert Path(src).parent == root
            assert Path(src).read_bytes() != old[pointer]
            assert report.read_bytes() == old[report]
            raise PermissionError(pointer)
        return replace(src, dst)

    def blocked_unlink(path, *args, **kwargs):
        if path == report:
            assert pointer.read_bytes() != old[pointer]
            raise PermissionError(report)
        return unlink(path, *args, **kwargs)

    if failure == "replace":
        monkeypatch.setattr(final_io.os, "replace", blocked_replace)
    else:
        monkeypatch.setattr(Path, "unlink", blocked_unlink)
    with pytest.raises(SystemExit) as exc:
        final.note(completed_detail, "Slow down.")
    assert str(pointer if failure == "replace" else report) in str(exc.value)
    assert len(str(exc.value).splitlines()) == 1
    assert all(p.read_bytes() == data for p, data in old.items())


def test_director_missing_video(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed_detail_dir(tmp_path)

    def disappear(film, out):
        (film / "film.mp4").unlink()
        return False

    monkeypatch.setattr(final, "make_sheet", disappear)
    monkeypatch.setattr(final, "run_proc", lambda *a, **kw: pytest.fail("missing video sent"))
    with pytest.raises(SystemExit, match="previous/film/film.mp4"):
        final.detail(tmp_path, "b")
    assert not (tmp_path / "final/final.txt").exists()


@pytest.mark.parametrize("raises", [False, True])
def test_teachback_copy_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raises: bool) -> None:
    def failed_copy(src, dst):
        if raises:
            raise OSError("copy failed")
        return False

    monkeypatch.setattr(final, "copy_regular_file", failed_copy)
    monkeypatch.setattr(final, "run_proc", lambda *a, **kw: pytest.fail("missing video sent"))
    with pytest.raises(SystemExit, match="cannot copy .*film.mp4"):
        final._run_teachback(tmp_path, tmp_path / "film.mp4", "idea", final.FAMILIES["gpt"])


def test_codex_relative_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    folder = Path("cut")
    folder.mkdir()
    video = folder / "film.mp4"
    video.write_bytes(b"cut")

    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        assert cwd == folder.resolve() == Path(argv[argv.index("-C") + 1])
        assert cwd / argv[argv.index("-i") + 1] == video.resolve()
        return 0, "", "", False

    monkeypatch.setattr(final, "run_proc", fake_run)
    final.write(final.FAMILIES["gpt"], "Watch", folder, videos=[video])


def test_director_commands_repaired_cut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed_detail_dir(tmp_path)
    attempts = []

    def render(folder):
        attempts.append(folder)
        return (1, "failed") if len(attempts) == 1 else _tagged_render(folder)

    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=render))
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _: 60.0)
    reviews = _record_reviews(monkeypatch, "codex", "Notes: 1\n\n1. [TASTE 4.1] Slow down.\n")
    assert final.detail(tmp_path, "b", rounds=1) == 0
    assert attempts == [tmp_path / "final/round1/film"] * 2
    assert reviews == [
        ("round1", b"sketch-b-video"), ("round2", b"video-round1"), ("teach-back", b"video-round1"),
    ]


def test_director_commands_without_sheet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed_detail_dir(tmp_path)
    monkeypatch.setattr(final, "make_sheet", lambda *_: False)
    monkeypatch.setattr(final, "film_seconds", lambda _: 60.0)
    reviews = _record_reviews(monkeypatch, "codex", "Notes: 0\n")
    assert final.detail(tmp_path, "b") == 0
    assert not (tmp_path / "final/round1/previous/sheet.png").exists()
    assert reviews == [("round1", b"sketch-b-video"), ("teach-back", b"sketch-b-video")]


def test_detail_prompt_contract() -> None:
    prompt = final._prompt("detail", his_notes="", premise="", spine="", watch="", output="notes.md")
    assert "watching once would misunderstand, lose the thread, or be visibly distracted" in " ".join(prompt.split())
    assert "Every note MUST cite the exact item or fault" in prompt
    assert "write ONLY what **must** be fixed" in prompt
    assert "Line 1 MUST be `Notes: N`, where `N` is the exact integer count of notes" in prompt
    assert "When nothing must be fixed, write ONLY the single line:\n  `Notes: 0`\n  and nothing else." in prompt
    assert "leave one blank line after `Notes: N`, then\n  write exactly `N` numbered notes" in prompt
    assert not re.search(r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:notes?|suggestions?)\b",
                         prompt, re.I)


def test_teachback_report_write_failure(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = completed_detail / "final"
    report = root / "teach-back.md"
    replace = final_io.os.replace

    def blocked(src, dst):
        if dst == report:
            raise OSError("disk full")
        return replace(src, dst)

    monkeypatch.setattr(final_io.os, "replace", blocked)
    with pytest.raises(SystemExit) as exc:
        final.note(completed_detail, "Slow down.")
    assert str(exc.value) == (
        f"film: note round 2 teach-back (gpt) failed: teach-back: cannot write {report}: disk full; log {root}/teach-back/gpt.log"
    )
    assert (root / "final.txt").read_text().strip() == str(root / "round2/film/film.mp4")
    assert not report.exists()


@pytest.fixture
def picked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _seed_detail_dir(tmp_path)
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    monkeypatch.setattr(final, "film_seconds", lambda _: 60.0)
    monkeypatch.setattr(final, "run_proc", lambda *a, **kw: pytest.fail("unexpected model call"))
    return tmp_path


@pytest.mark.parametrize("options, writer, executable", [
    ([], "gpt", "codex"), (["--writer", "claude"], "claude", "claude"),
])
def test_writer_commands(picked: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                         options: list[str], writer: str, executable: str) -> None:
    commands = []
    rewrite = "Notes: 1\n\n1. Slow down.\n"
    standin = _base_writer([], director_notes=[rewrite, "Notes: 0", rewrite, rewrite, "Notes: 0"])
    (picked / "sketches.md").write_text("## Sketch b\n- Spine: custom spine\n- Family: gemini\n")

    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        prompt = stdin_text if stdin_text is not None else argv[argv.index("-p") + 1]
        if "Notes: 0" not in prompt and "retelling.txt" not in prompt and "Better: same" not in prompt:
            assert "custom spine" in prompt
            commands.append((cwd.name, argv[0]))
        standin(final.FAMILIES[log_path.stem], prompt, cwd)
        return 0, "", "", False

    monkeypatch.setattr(final, "run_proc", fake_run)
    for command, args in [("detail", ["--pick", "b"]), ("note", ["Slow down."])]:
        assert final.main([command, str(picked), *args, *options, "--director", "gemini"]) == 0
        start = capsys.readouterr().out.splitlines()[0]
        assert start.startswith(command + ":") and f"writer {writer}, director gemini" in start
    assert commands == [(f"round{n}", executable) for n in (1, 3, 4, 5)]
    assert f"Writer: {writer}" in (picked / "pick.md").read_text().splitlines()


def _snapshot(folder: Path) -> dict[Path, bytes | None]:
    return {p: p.read_bytes() if p.is_file() else None for p in folder.rglob("*")}


@pytest.mark.parametrize("command, args", [("detail", ["--pick", "b"]), ("note", ["Fix it"]), ("resume", [])])
def test_unknown_writer(picked: Path, command: str, args: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    if command != "detail":
        monkeypatch.setattr(final, "write", _base_writer([]))
        final.detail(picked, "b")
    before = _snapshot(picked)
    with pytest.raises(SystemExit) as exc:
        final.main([command, str(picked), *args, "--writer", "bad"])
    assert str(exc.value) == f"film: unknown family 'bad' (valid: {', '.join(final.FAMILIES)})"
    assert _snapshot(picked) == before


@pytest.mark.parametrize("stage", ["writer", "director", "repair", "lint-repair", "teach-back"])
def test_family_failure_line(picked: Path, monkeypatch: pytest.MonkeyPatch,
                             capsys: pytest.CaptureFixture[str], stage: str) -> None:
    standin = _base_writer([], director_notes=["Notes: 1\n\n1. Slow down.\n"])

    def fail(family, prompt, folder, *, videos=()):
        role = ("teach-back" if folder.name == "teach-back" else "director" if videos
                else "repair" if "refusals or findings (verbatim)" in prompt else "writer")
        if role == stage or (role == "repair" and stage == "lint-repair"):
            raise final.FamilyFailed(family.name, "usage limit\nmore details")
        standin(family, prompt, folder)

    if stage == "lint-repair":
        monkeypatch.setattr(final, "tool", _fake_tool(lint_fn=lambda _: (1, "warning")))
    if stage == "repair":
        monkeypatch.setattr(final, "tool", _fake_tool(render_fn=lambda _: (1, "failed")))
    monkeypatch.setattr(final, "write", fail)
    assert final.main(["detail", str(picked), "--pick", "b", "--writer", "claude", "--rounds", "1"]) == 1
    role = "writer" if stage.endswith("repair") else stage
    family = "claude" if role == "writer" else "gpt"
    folder = "teach-back" if stage == "teach-back" else "round1"
    assert capsys.readouterr().err == (
        f"film: detail round 1 {role} ({family}) failed: usage limit; log {picked}/final/{folder}/{family}.log\n"
    )
    if stage == "teach-back":
        assert (picked / "final/final.txt").exists()
        assert not (picked / "final/teach-back.md").exists()
    else:
        row = (picked / "final/rounds.md").read_text().splitlines()[-1]
        assert row.split("|")[4].strip() == f"{role} failed"


@pytest.mark.parametrize("command, args", [("detail", ["--pick", "b"]), ("note", ["Fix it"]), ("resume", [])])
def test_file_failure_line(picked: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                           command: str, args: list[str]) -> None:
    if command != "detail":
        monkeypatch.setattr(final, "write", _base_writer([]))
        final.detail(picked, "b")
        (picked / "final/teach-back.md").unlink()

    def blocked(path):
        raise OSError("cannot read premise.md\nmore details")

    monkeypatch.setattr(final, "read_premise", blocked)
    assert final.main([command, str(picked), *args]) == 1
    assert capsys.readouterr().err == f"film: {command} failed: cannot read premise.md\n"


def test_resume_writer_failure(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(final, "write", _base_writer([], fail_on={("round2", "gpt")},
                        director_notes=["Notes: 1\n\n1. Slow down.\n"]))
    assert final.main(["detail", str(picked), "--pick", "b", "--note", "Show the count."]) == 1
    root = picked / "final"
    history = (root / "rounds.md").read_text()
    assert "| 2 | director | 1 | writer failed |" in history
    calls, watched = [], []
    monkeypatch.setattr(final, "write", _base_writer(calls, watched=watched))
    assert final.main(["resume", str(picked), "--director", "gemini", "--writer", "claude"]) == 0
    assert watched == [("round2", b"video-round1"), ("round3", b"video-round2"), ("teach-back", b"video-round2")]
    assert [c[0] for c in calls] == ["gemini", "claude", "gemini", "gemini"]
    assert all("Show the count." in prompt for _, prompt, _, _ in calls[:-1])
    assert (picked / ".failed/round2-1/junk.txt").is_file()
    assert not (root / "round2/junk.txt").exists()
    assert (root / "rounds.md").read_text().startswith(history + "| 2 | director | 1 | 60.0 s |")
    assert (root / "final.txt").read_text().strip() == str(root / "round2/film/film.mp4")
    assert (root / "teach-back.md").is_file()


def test_resume_director_failure(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (picked / "pick.md").write_text("Pick: a\n")
    monkeypatch.setattr(final, "run_proc", lambda *a, **kw: (1, "", "", False))
    assert final.main(["detail", str(picked), "--pick", "b"]) == 1
    watched = []
    monkeypatch.setattr(final, "write", _base_writer([], watched=watched, director_notes=["Notes: 0"]))
    assert final.main(["resume", str(picked)]) == 0
    assert watched == [("round1", b"sketch-b-video"), ("teach-back", b"sketch-b-video")]
    assert (picked / ".failed/round1-1/previous/film/film.mp4").is_file()


def test_resume_published(completed_detail: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = completed_detail / "final"
    before = _snapshot(completed_detail)
    capsys.readouterr()
    assert final.main(["resume", str(completed_detail)]) == 0
    video = (root / "final.txt").read_text().strip()
    assert capsys.readouterr().out == f"resume: nothing to resume ({video})\n"
    assert _snapshot(completed_detail) == before


def test_resume_teachback_only(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = completed_detail / "final"
    report = root / "teach-back.md"
    report.unlink()
    calls = []
    monkeypatch.setattr(final, "write", _base_writer(calls))
    monkeypatch.setattr(final, "_publish_cut", lambda *args: pytest.fail("republished"))
    assert final.main(["resume", str(completed_detail)]) == 0
    assert [(family, folder.name, entries) for family, _, folder, entries in calls] == [
        ("gpt", "teach-back", ("film.mp4",))
    ]
    assert "A client and server" in report.read_text()


@pytest.mark.parametrize("options, cap", [([], 3), (["--rounds", "1"], 1)])
def test_resume_note_cap(completed_detail: Path, monkeypatch: pytest.MonkeyPatch,
                         options: list[str], cap: int) -> None:
    def stop_after_writer(family, prompt, folder, *, videos=()):
        if videos:
            raise final.FamilyFailed(family.name, "offline")
        _write_sketch_files(folder)

    monkeypatch.setattr(final, "write", stop_after_writer)
    assert final.main(["note", str(completed_detail), "Keep this note."]) == 1
    calls, watched = [], []
    monkeypatch.setattr(final, "write", _base_writer(calls, watched=watched,
                        director_notes=["Notes: 1\n\n1. Slow down.\n"]))
    assert final.main(["resume", str(completed_detail), *options]) == 0
    assert watched[0] == ("round3", b"video-round2")
    assert watched[-1] == ("teach-back", f"video-round{2 + cap}".encode())
    assert len(calls) == 2 * cap + 2
    assert all(name == "gpt" and "Keep this note." in prompt for name, prompt, _, _ in calls[:-1])
    assert (completed_detail / "final/final.txt").read_text().strip().endswith(f"/round{2 + cap}/film/film.mp4")


def test_resume_round_selection(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = picked / "final"
    (picked / "pick.md").write_text("Pick: b\n")
    for n in (2, 10, 11, 12, 13, 14):
        folder = root / f"round{n}/film"
        folder.mkdir(parents=True)
        if n == 12:
            (folder / "film.mp4").symlink_to(root / "round2/film/film.mp4")
        else:
            (folder / "film.mp4").write_bytes(str(n).encode())
        if n in (2, 10, 12):
            (folder.parent / "rendered.txt").write_text("unknown 2026-12-10T12:00:00Z\n")
        if n == 14:
            (folder.parent / "rendered.txt").symlink_to(root / "round10/rendered.txt")
        if n != 14:
            final_io.append_round_record(root, n, "director", 1, 60, "stamp")
    final_io.append_round_record(root, 11, "director", 1, None, "stamp", outcome="render failed")
    previous = root / "round10/previous/film"
    previous.mkdir(parents=True)
    (previous / "film.mp4").write_bytes(b"2")
    (previous.parent / "source.txt").write_text("round2\n")
    # Round 13 has an old pass row and a partial MP4, but no marker.
    watched = []
    monkeypatch.setattr(final, "write", _base_writer([], watched=watched, director_notes=["Notes: 0"]))
    assert final.main(["resume", str(picked)]) == 0
    assert watched == [("round11", b"10"), ("teach-back", b"10")]
    assert sorted(p.name for p in (picked / ".failed").iterdir()) == [f"round{n}-1" for n in range(11, 15)]
    assert (root / "round2/film/film.mp4").read_bytes() == b"2"


@pytest.mark.parametrize("missing", ["final", "premise.md", "pick.md", "sketch-b/film/film.mp4", "--rounds"])
def test_resume_refusal(picked: Path, missing: str) -> None:
    (picked / "pick.md").write_text("Pick: b\n")
    (picked / "final/round1").mkdir(parents=True)
    args = ["resume", str(picked)]
    if missing == "--rounds":
        args.extend(["--rounds", "0"])
    else:
        final_io.remove_path(picked / missing)
    before = _snapshot(picked)
    with pytest.raises(SystemExit) as exc:
        final.main(args)
    assert len(str(exc.value).splitlines()) == 1 and missing in str(exc.value)
    assert _snapshot(picked) == before


def test_render_failure_line(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(final, "write", _base_writer([]))
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=lambda _: (1, "Traceback (most recent call last):\nOSError: disk full\n  \n")))
    with pytest.raises(SystemExit) as exc:
        final.main(["detail", str(picked), "--pick", "b"])
    log = picked / "final/round1/render.log"
    assert str(exc.value) == f"film: detail round 1 render (gpt) failed: did not render a film (OSError: disk full); log {log}"
    assert log.read_text().startswith("Traceback")


def test_render_marker_after_row(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = picked / "final"
    marker = root / "round1/rendered.txt"
    stamp = "2026-12-10T12:00:00Z"
    replace = final_io.os.replace
    installed = []

    def check_order(src, dst):
        if dst == marker:
            assert Path(src).parent == marker.parent
            assert Path(src).read_text() == f"unknown {stamp}\n"
            assert (root / "rounds.md").read_text().endswith(f"| unknown | {stamp} |\n")
            installed.append(dst)
        return replace(src, dst)

    monkeypatch.setattr(final_io.os, "replace", check_order)
    monkeypatch.setattr(final, "write", _base_writer([]))
    monkeypatch.setattr(final, "film_seconds", lambda _: None)
    assert final.detail(picked, "b", now=stamp) == 0
    assert installed == [marker]
    assert not (root / "round2/rendered.txt").exists()
    (root / "rounds.md").unlink()
    (root / "final.txt").unlink()
    watched = []
    monkeypatch.setattr(final, "write", _base_writer([], watched=watched, director_notes=["Notes: 0"]))
    assert final.resume(picked) == 0
    assert watched[0] == ("round2", b"video-round1")


def test_writer_sheet_oserror(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def sheet(film, path):
        if film.parent.name == "round1":
            raise OSError("disk full")
        return _fake_sheet(film, path)

    monkeypatch.setattr(final, "make_sheet", sheet)
    monkeypatch.setattr(final, "write", _base_writer([]))
    assert final.detail(picked, "b") == 0
    assert (picked / "final/round1/rendered.txt").read_text().startswith("60.0 s ")
    assert "| 1 | director | 1 | 60.0 s |" in (picked / "final/rounds.md").read_text()


def test_preserve_legacy_publication(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rewrite = "Notes: 1\n\n1. Slower."
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=[rewrite, rewrite, "Notes: 0"]))
    assert final.detail(picked, "b") == 0
    root = picked / "final"
    (root / "round2/rendered.txt").unlink(missing_ok=True)
    (root / "rounds.md").write_text("torn row")
    (root / "teach-back.md").unlink()
    watched = []
    monkeypatch.setattr(final, "write", _base_writer([], watched=watched))
    assert final.resume(picked) == 0
    assert watched == [("teach-back", b"video-round2")]
    assert (root / "round2/film/film.mp4").is_file()
    assert not (picked / ".failed/round2-1").exists()


@pytest.mark.parametrize("failure", ["writer", "render"])
def test_pending_note(completed_detail: Path, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    run = completed_detail
    root = run / "final"
    pending = root / "pending-note.md"
    text = "Pause here.\nCount to three."
    if failure == "writer":
        monkeypatch.setattr(final, "write", _base_writer([], fail_on={("round2", "gpt")}))
        assert final.main(["note", str(run), text]) == 1
    else:
        monkeypatch.setattr(final, "tool", _fake_tool(render_fn=lambda _: (1, "failed")))
        with pytest.raises(SystemExit, match="did not render"):
            final.note(run, text)
    assert final.PendingNote.load(pending).text == text
    assert not (root / "round2/rendered.txt").exists()
    history = (run / "his-notes.md").read_text()
    assert history.count(text) == 1
    calls = []
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    monkeypatch.setattr(final, "write", _base_writer(calls))
    assert final.main(["resume", str(run), "--writer", "claude", "--rounds", "1"]) == 0
    assert [(family, folder.name) for family, _, folder, _ in calls] == [
        ("claude", "round1"), ("gpt", "round2"), ("gpt", "teach-back"),
    ]
    assert "> Pause here.\n> Count to three." in calls[0][1]
    assert (root / "round1/previous/film/film.mp4").read_bytes() == b"sketch-b-video"
    assert (root / "round1/rendered.txt").is_file() and not pending.exists()
    assert (run / "his-notes.md").read_text() == history
    assert (run / ".failed/round2-1").is_dir()
    assert (root / "final.txt").read_text().strip() == str(root / "round1/film/film.mp4")


def test_stale_teachback(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = completed_detail / "final"
    report = root / "teach-back.md"
    old = report.read_text()
    assert final.note(completed_detail, "Pause.") == 0
    report.write_text(old)
    watched = []
    monkeypatch.setattr(final, "write", _base_writer([], watched=watched))
    assert final.resume(completed_detail) == 0
    assert watched == [("teach-back", b"video-round2")]
    assert report.read_text().splitlines()[1] == f"Film: {(root / 'final.txt').read_text().strip()}"


@pytest.mark.parametrize("output", ["missing", "blank", "directory", "link"])
def test_bad_retelling(picked: Path, monkeypatch: pytest.MonkeyPatch, output: str) -> None:
    standin = _base_writer([], director_notes=["Notes: 0"])

    def bad(family, prompt, folder, *, videos=()):
        if folder.name != "teach-back":
            return standin(family, prompt, folder, videos=videos)
        target = folder / "retelling.txt"
        if output == "blank":
            target.write_text(" \n\t")
        elif output == "directory":
            target.mkdir()
        elif output == "link":
            target.symlink_to(picked / "premise.md")

    monkeypatch.setattr(final, "write", bad)
    with pytest.raises(SystemExit, match=r"round 0 teach-back .*retelling.txt; log"):
        final.detail(picked, "b")
    assert not (picked / "final/teach-back.md").exists()
    calls = []
    monkeypatch.setattr(final, "write", _base_writer(calls))
    assert final.resume(picked) == 0
    assert [folder.name for _, _, folder, _ in calls] == ["teach-back"]


def test_nonzero_family_log(picked: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def limit(argv, timeout, *, cwd, stdin_text, log_path):
        log_path.write_text("starting\nusage limit " + "x" * 300 + "\n \n")
        return 3, "", "", False

    monkeypatch.setattr(final, "run_proc", limit)
    assert final.main(["detail", str(picked), "--pick", "b"]) == 1
    assert capsys.readouterr().err == (
        f"film: detail round 1 director (gpt) failed: exited with status 3: usage limit {'x' * 188}; "
        f"log {picked}/final/round1/gpt.log\n"
    )


def test_launch_value_error(picked: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def launch(argv, timeout, *, cwd, stdin_text, log_path):
        if argv[0] == "claude":
            raise ValueError("embedded null character")
        (cwd / "notes.md").write_text("Notes: 1\n\n1. Edit.")
        return 0, "", "", False

    monkeypatch.setattr(final, "run_proc", launch)
    assert final.main(["detail", str(picked), "--pick", "b", "--writer", "claude"]) == 1
    assert "writer (claude) failed: embedded null character; log" in capsys.readouterr().err
    assert "| 1 | director | 1 | writer failed |" in (picked / "final/rounds.md").read_text()


def test_decode_path(completed_detail: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = completed_detail / "his-notes.md"
    path.write_bytes(b"bad\xff")
    before = _snapshot(completed_detail)
    assert final.main(["resume", str(completed_detail)]) == 1
    line, = capsys.readouterr().err.splitlines()
    assert str(path) in line and "decode" in line
    assert _snapshot(completed_detail) == before


@pytest.mark.parametrize("name", [
    "final", "final/rounds.md", "his-notes.md", "pick.md", "final/final.txt", "final/teach-back.md",
    "final/teach-back", "final/pending-note.md", ".failed", "final/round2", "sketch-b", "sketch-b/film",
])
def test_linked_run_path(completed_detail: Path, name: str) -> None:
    run = completed_detail
    path = run / name
    target = run / "other"
    if path.exists():
        path.rename(target)
    else:
        target.mkdir()
    path.symlink_to(target)
    before = _snapshot(run)
    for args in (["detail", str(run), "--pick", "b"], ["resume", str(run)], ["note", str(run), "Slower."]):
        with pytest.raises(SystemExit) as exc:
            final.main(args)
        assert str(exc.value).startswith("film: expected a real ")
        assert str(exc.value).endswith(f" at {path}") and len(str(exc.value).splitlines()) == 1
        assert path.is_symlink() and _snapshot(run) == before


@pytest.mark.parametrize("name", ["his-notes.md", "final/rounds.md"])
def test_append_preserves_directory(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.mkdir(parents=True)
    (path / "keep").write_text("keep")
    with pytest.raises(SystemExit, match=name):
        if name == "his-notes.md":
            final_io.append_his_note(tmp_path, "Slower.", "date")
        else:
            final_io.append_round_record(path.parent, 1, "director", 1, 60, "stamp")
    assert (path / "keep").read_text() == "keep"


def test_append_torn_line(completed_detail: Path) -> None:
    notes = completed_detail / "his-notes.md"
    log = completed_detail / "final/rounds.md"
    notes.write_text("first")
    log.write_text("partial")
    assert final.note(completed_detail, "Another note.", now="2026-12-10T12:00:00Z") == 0
    assert notes.read_text().startswith("first\n\n## 2026-12-10\n")
    assert log.read_text().startswith("partial\n| 2 | patrik |")


def test_long_round_ignored(tmp_path: Path) -> None:
    (tmp_path / "round1000000").mkdir()
    (tmp_path / "round23").mkdir()
    assert final_io.round_paths(tmp_path) == [(23, tmp_path / "round23")]


@pytest.mark.parametrize("error", [RuntimeError, ValueError])
def test_main_path_errors(picked: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], error) -> None:
    def fail(path):
        raise error(f"invalid {path}\nextra")

    monkeypatch.setattr(Path, "resolve", fail)
    assert final.main(["resume", str(picked)]) == 1
    assert capsys.readouterr().err == f"film: resume failed: invalid {picked}\n"


def test_pick_continuation(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = picked / "pick.md"
    path.write_text("Pick: a\nNote: old\n")
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=["Notes: 0"]))
    assert final.detail(picked, "b", "Old decision:\nPick: c\nKeep this.") == 0
    assert "Note: Old decision:\n  Pick: c\n  Keep this.\n" in path.read_text()
    assert final_io.read_last_pick(picked) == "b"


def test_empty_final_retry(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (picked / "final").mkdir()
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=["Notes: 0"]))
    assert final.detail(picked, "b") == 0
    assert (picked / "final/final.txt").is_file()


@pytest.mark.parametrize("bad", ["nul", "missing", "foreign"])
def test_invalid_publication(completed_detail: Path, bad: str) -> None:
    root = completed_detail / "final"
    video = completed_detail / "other/film/film.mp4"
    if bad == "foreign":
        video.parent.mkdir(parents=True)
        video.write_bytes(b"other")
    pointer = root / "final.txt"
    pointer.write_text("bad\x00/film.mp4" if bad == "nul" else str(video))
    before = _snapshot(completed_detail)
    with pytest.raises(SystemExit, match="final.txt"):
        final.resume(completed_detail)
    assert _snapshot(completed_detail) == before


def test_retry_archives_marker_without_video(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (picked / "pick.md").write_text("Pick: b\n")
    root = picked / "final"
    marker = root / "round1/rendered.txt"
    marker.parent.mkdir(parents=True)
    marker.write_text("unknown old\n")
    monkeypatch.setattr(final, "write", _base_writer([], fail_on={("round1", "gpt")}))
    assert final.main(["resume", str(picked)]) == 1
    assert (picked / ".failed/round1-1/rendered.txt").read_text() == "unknown old\n"
    assert not marker.exists()


def test_round_limit_before_writing(completed_detail: Path) -> None:
    (completed_detail / "final/round999999").mkdir()
    before = _snapshot(completed_detail)
    with pytest.raises(SystemExit, match="round999999"):
        final.note(completed_detail, "Slower.")
    assert _snapshot(completed_detail) == before


def _disk_full(*args, **kwargs):
    raise OSError("disk full")


def test_pending_before_history(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = completed_detail
    with monkeypatch.context() as patch:
        patch.setattr(final, "append_his_note", _disk_full)
        assert final.main(["note", str(run), "Count twice."]) == 1
    assert final.PendingNote.load(run / "final/pending-note.md").text == "Count twice."
    with pytest.raises(SystemExit, match="resume"):
        final.note(run, "Another note.")


def test_resume_missing_history(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = completed_detail
    text = "Count twice.\nThen stop."
    final_io.append_his_note(run, text, "2026-12-01")
    final_io.append_his_note(run, "Earlier: " + text, "2026-12-02")
    with monkeypatch.context() as patch:
        patch.setattr(final, "append_his_note", _disk_full)
        assert final.main(["note", str(run), text]) == 1
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=["Notes: 0"]))
    assert final.resume(run) == 0
    history = (run / "his-notes.md").read_text()
    assert history.count(text) == 3 and history.endswith("\n\n" + text + "\n")
    assert (run / "final/round1/his-notes.md").read_text() == history


def test_detail_history_before_pick(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(final, "append_his_note", _disk_full)
        assert final.main(["detail", str(picked), "--pick", "b", "--note", "Count."]) == 1
    assert not (picked / "pick.md").exists()
    assert not list((picked / "final").iterdir())
    calls = []
    monkeypatch.setattr(final, "write", _base_writer(calls, director_notes=["Notes: 0"]))
    assert final.detail(picked, "b", "Count.") == 0
    assert "Count." in calls[0][1]


def test_resume_marked_note(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = completed_detail
    pending = run / "final/pending-note.md"
    unlink = Path.unlink

    def stop(path, *args, **kwargs):
        if path == pending:
            raise PermissionError("cannot unlink")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", stop)
        assert final.main(["note", str(run), "Add two seconds."]) == 1
    calls, watched = [], []
    monkeypatch.setattr(final, "write", _base_writer(calls, watched=watched))
    assert final.resume(run, rounds=1) == 0
    assert not pending.exists()
    assert watched == [("round3", b"video-round2"), ("round4", b"video-round3"), ("teach-back", b"video-round3")]
    assert len(calls) == 4 and "Notes: 0" in calls[0][1]


def test_resume_pending_writer_commands(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = completed_detail
    monkeypatch.setattr(final, "write", _base_writer([], fail_on={("round2", "gpt")}))
    assert final.main(["note", str(run), "Keep this."]) == 1
    calls = []
    monkeypatch.setattr(final, "write", _base_writer(calls))
    assert final.main(["resume", str(run), "--writer", "claude", "--rounds", "2"]) == 0
    assert [(name, folder.name) for name, _, folder, _ in calls] == [
        ("claude", "round1"), ("gpt", "round2"), ("claude", "round2"),
        ("gpt", "round3"), ("gpt", "teach-back"),
    ]


@pytest.mark.parametrize("marker", [
    "", "broken 2026-12-10T12:00:00Z", "unknown 2026-02-30T12:00:00Z",
    "1.0 s 2026-12-10T12:00:00", "1.0 s 2026-12-10T12:00:00Z sha256:abcd",
])
def test_resume_bad_marker(completed_detail: Path, marker: str) -> None:
    root = completed_detail / "final"
    folder = root / "round1"
    (folder / "film").mkdir()
    (folder / "film/film.mp4").write_bytes(b"partial")
    (folder / "rendered.txt").write_text(marker)
    before = _snapshot(root)
    assert final.resume(completed_detail) == 0
    assert _snapshot(root) == before


@pytest.mark.parametrize("name", ["round1", "round1/rendered.txt", "round1/film", "round1/film/film.mp4",
                                  "final.txt", "../sketch-b/film/film.mp4"])
def test_resume_inspection_error(completed_detail: Path, monkeypatch: pytest.MonkeyPatch,
                                 capsys: pytest.CaptureFixture[str], name: str) -> None:
    root = completed_detail / "final"
    folder = root / "round1"
    (folder / "film").mkdir()
    (folder / "film/film.mp4").write_bytes(b"cut")
    (folder / "rendered.txt").write_text("unknown 2026-12-10T12:00:00Z\n")
    target = (root / name).resolve()
    before = _snapshot(completed_detail)
    lstat = Path.lstat

    def deny(path):
        if path == target:
            raise PermissionError("inspection denied")
        return lstat(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "lstat", deny)
        assert final.main(["resume", str(completed_detail)]) == 1
    line, = capsys.readouterr().err.splitlines()
    assert str(target) in line and "inspection denied" in line
    assert _snapshot(completed_detail) == before


@pytest.mark.parametrize("tail", ["", "\n## Retelling\n \n", "\n## Retelling\n\n## Other\ntext"])
def test_resume_short_report(completed_detail: Path, monkeypatch: pytest.MonkeyPatch, tail: str) -> None:
    report = completed_detail / "final/teach-back.md"
    report.write_text(report.read_text().partition("\n## Premise takeaway")[0] + tail)
    calls = []
    monkeypatch.setattr(final, "write", _base_writer(calls))
    assert final.resume(completed_detail) == 0
    assert [folder.name for _, _, folder, _ in calls] == ["teach-back"]
    assert report.read_text().partition("\n## Retelling\n")[2].strip()


def test_round_names(completed_detail: Path) -> None:
    root = completed_detail / "final"
    for name in ("round0", "round01", "round0001", "round10"):
        (root / name).mkdir()
    assert final_io.round_paths(root) == [(10, root / "round10"), (1, root / "round1")]


def test_probe_decode(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def bad_output(*args, **kwargs):
        b"\xff".decode("utf-8")

    monkeypatch.setattr(final_io, "run_proc", bad_output)
    monkeypatch.setattr(final, "film_seconds", final_io.film_seconds)
    monkeypatch.setattr(final, "write", _base_writer([]))
    assert final.detail(picked, "b") == 0
    assert (picked / "final/round1/rendered.txt").read_text().startswith("unknown ")


def test_failure_row_error(picked: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(final, "append_round_record", _disk_full)
    monkeypatch.setattr(final, "write", _base_writer([], fail_on={("round1", "gpt")}))
    assert final.main(["detail", str(picked), "--pick", "b"]) == 1
    line, = capsys.readouterr().err.splitlines()
    assert "round 1 writer (gpt) failed: simulated outage" in line and "round1/gpt.log" in line
    assert "cannot write failure row" in line and "rounds.md" in line and "disk full" in line


def test_silent_writer(picked: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        if "-i" in argv:
            log_path.write_text("director succeeded\n")
            (cwd / "notes.md").write_text("Notes: 1\n\n1. Slower.")
            return 0, "", "", False
        return 17, "", "", False

    monkeypatch.setattr(final, "run_proc", fake_run)
    assert final.main(["detail", str(picked), "--pick", "b"]) == 1
    line, = capsys.readouterr().err.splitlines()
    assert "writer (gpt) failed: exited with status 17; log" in line and "director succeeded" not in line


def test_marker_write_error(picked: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(final, "write", _base_writer([]))
    monkeypatch.setattr(final, "atomic_write_text", _disk_full)
    assert final.main(["detail", str(picked), "--pick", "b"]) == 1
    line, = capsys.readouterr().err.splitlines()
    assert "round 1" in line and str(picked / "final/round1/rendered.txt") in line and "disk full" in line


def test_newline_refusal(tmp_path: Path) -> None:
    run = tmp_path / "first\nsecond"
    run.mkdir()
    (run / "final").symlink_to(tmp_path / "other")
    with pytest.raises(SystemExit) as exc:
        final.main(["resume", str(run)])
    line, = str(exc.value).splitlines()
    assert r"first\nsecond/final" in line


def test_newline_progress(picked: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = picked / "first\nsecond"
    _seed_detail_dir(run)
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=["Notes: 0"]))
    assert final.main(["detail", str(run), "--pick", "b"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1].startswith("final: ") and r"first\nsecond/" in lines[-1]
    assert not any(line.startswith("second/") for line in lines)


def test_pending_write_error(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = _snapshot(completed_detail)
    monkeypatch.setattr(final, "atomic_write_text", _disk_full)
    assert final.main(["note", str(completed_detail), "Slower."]) == 1
    assert _snapshot(completed_detail) == before


def test_resume_unreadable_publication(completed_detail: Path, monkeypatch: pytest.MonkeyPatch,
                                       capsys: pytest.CaptureFixture[str]) -> None:
    video = completed_detail / "sketch-b/film/film.mp4"
    before = _snapshot(completed_detail)
    original = Path.open

    def deny(path, *args, **kwargs):
        if path == video:
            raise PermissionError("access denied")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", deny)
        assert final.main(["resume", str(completed_detail)]) == 1
    line, = capsys.readouterr().err.splitlines()
    assert str(video) in line and "access denied" in line
    assert _snapshot(completed_detail) == before


def test_resume_before_markers(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = picked / "final"
    (picked / "pick.md").write_text("Pick: b\n")
    (root / "round1/film").mkdir(parents=True)
    (root / "round1/film/film.mp4").write_bytes(b"finished")
    (root / "round2").mkdir()
    before = _snapshot(picked)
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=["Notes: 0"]))
    with pytest.raises(SystemExit) as exc:
        final.resume(picked)
    assert str(exc.value) == (
        "resume: this run predates render markers; add roundN/rendered.txt to finished rounds or move final/ away"
    )
    assert _snapshot(picked) == before


@pytest.mark.parametrize("outcome", ["writer failed", "render failed"])
def test_resume_before_pending_notes(completed_detail: Path, outcome: str) -> None:
    run = completed_detail
    final_io.append_round_record(run / "final", 2, "patrik", 1, None, "stamp", outcome=outcome)
    before = _snapshot(run)
    with pytest.raises(SystemExit) as exc:
        final.resume(run)
    assert str(exc.value) == "resume: the note in round 2 failed before notes were kept for resume; run film note again"
    assert _snapshot(run) == before


@pytest.mark.parametrize("stage", ["pending", "marked"])
def test_note_waits(completed_detail: Path, monkeypatch: pytest.MonkeyPatch, stage: str) -> None:
    run = completed_detail
    with monkeypatch.context() as patch:
        if stage == "pending":
            patch.setattr(final, "write", _base_writer([], fail_on={("round2", "gpt")}))
        else:
            patch.setattr(final, "_run_director_loop", _disk_full)
        assert final.main(["note", str(run), "Hold."]) == 1
    before = _snapshot(run)
    with pytest.raises(SystemExit) as exc:
        final.note(run, "Hold." if stage == "pending" else "Cut.")
    assert str(exc.value) == f"note: {run} has unfinished work; run film resume {run} first"
    assert _snapshot(run) == before


@pytest.mark.parametrize("second", ["Hold.", "Cut."])
def test_resume_distinct_note(completed_detail: Path, monkeypatch: pytest.MonkeyPatch, second: str) -> None:
    run = completed_detail
    root = run / "final"
    stamp = "2026-12-10T12:00:00Z"
    assert final.note(run, "Hold.", now=stamp) == 0
    with monkeypatch.context() as patch:
        patch.setattr(final, "write", _base_writer([], fail_on={("round4", "gpt")}))
        with pytest.raises(final.FamilyFailed):
            final.note(run, second, now=stamp)
    calls = []
    monkeypatch.setattr(final, "write", _base_writer(calls, director_notes=["Notes: 0"]))
    assert final.resume(run) == 0
    assert f"> {second}" in calls[0][1] and calls[0][2] == root / "round3"
    assert (root / "round3/previous/film/film.mp4").read_bytes() == b"video-round2"
    assert (root / "round2/rendered.txt").read_text().split()[-1] != (root / "round3/rendered.txt").read_text().split()[-1]


def test_resume_repeat_before_append(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = completed_detail
    assert final.note(run, "Again.") == 0
    with monkeypatch.context() as patch:
        patch.setattr(final, "append_his_note", _disk_full)
        assert final.main(["note", str(run), "Again."]) == 1
    assert final.resume(run) == 0
    assert (run / "his-notes.md").read_text().count("Again.") == 2


@pytest.mark.parametrize("name", ["his-notes.md", "pick.md", "rounds.md"])
def test_atomic_append(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    path = tmp_path / name
    path.write_bytes(b"previous")
    monkeypatch.setattr(final_io.os, "replace", _disk_full)
    with pytest.raises(OSError, match="disk full"):
        if name == "his-notes.md":
            final_io.append_his_note(tmp_path, "Gör det.", "date")
        elif name == "pick.md":
            final_io.record_pick(tmp_path, "a", "Gör det.", "stamp", "gpt")
        else:
            final_io.append_round_record(tmp_path, 1, "director", 1, 60, "stamp")
    assert list(tmp_path.iterdir()) == [path] and path.read_bytes() == b"previous"


def test_note_marker_sync(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = completed_detail / "final"
    marker = root / "round2/rendered.txt"
    events = []
    os = final_io.os
    replace, unlink = os.replace, Path.unlink

    def sync(fd):
        info = os.fstat(fd)
        events.append(("sync", info.st_ino, info.st_size))

    def publish(src, dst):
        if dst == marker:
            info = Path(src).stat()
            assert info.st_size and events[-1] == ("sync", info.st_ino, info.st_size)
            events.append(("rename",))
        replace(src, dst)

    def remove(path, *args, **kwargs):
        if path == root / "pending-note.md":
            assert events[-2] == ("rename",)
            assert events[-1][:2] == ("sync", marker.parent.stat().st_ino)
            events.append(("unlink",))
        unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "fsync", sync)
    monkeypatch.setattr(os, "replace", publish)
    monkeypatch.setattr(Path, "unlink", remove)
    assert final.note(completed_detail, "Hold.") == 0
    assert ("unlink",) in events


@pytest.mark.parametrize("command, name", [
    ("note", "pending-note.md"), ("resume", "pending-note.md"), ("note", "final.txt"), ("resume", "final.txt"),
])
def test_second_inspection(completed_detail: Path, monkeypatch: pytest.MonkeyPatch,
                           capsys: pytest.CaptureFixture[str], command: str, name: str) -> None:
    run = completed_detail
    target = run / "final" / name
    before = _snapshot(run)
    original = Path.lstat
    seen = 0

    def inspect(path):
        nonlocal seen
        if path == target:
            seen += 1
            if seen == 2:
                raise OSError("lookup failed")
        return original(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "lstat", inspect)
        assert final.main([command, str(run)] + (["Hold."] if command == "note" else [])) == 1
    line, = capsys.readouterr().err.splitlines()
    assert str(target) in line and "lookup failed" in line
    assert _snapshot(run) == before


def test_publication_pointer_inspection(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = completed_detail / "final"
    original = Path.lstat
    before = _snapshot(root)

    def inspect(path):
        if path == root / "final.txt":
            raise OSError("lookup failed")
        return original(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "lstat", inspect)
        with pytest.raises(SystemExit, match="final.txt.*lookup failed"):
            final._publish_cut(root, completed_detail / "sketch-b/film/film.mp4")
    assert _snapshot(root) == before


@pytest.mark.parametrize("damage", ["empty", "missing"])
def test_resume_damaged_note_cut(completed_detail: Path, monkeypatch: pytest.MonkeyPatch, damage: str) -> None:
    run = completed_detail
    with monkeypatch.context() as patch:
        patch.setattr(final, "_run_director_loop", _disk_full)
        assert final.main(["note", str(run), "Hold."]) == 1
    video = run / "final/round2/film/film.mp4"
    if damage == "missing":
        video.unlink()
    else:
        video.write_bytes(b"")
    before = _snapshot(run)
    with pytest.raises(SystemExit, match="round2/film/film.mp4"):
        final.resume(run)
    assert _snapshot(run) == before


def test_resume_empty_publication(completed_detail: Path) -> None:
    (completed_detail / "sketch-b/film/film.mp4").write_bytes(b"")
    with pytest.raises(SystemExit, match="invalid .*final.txt"):
        final.resume(completed_detail)


def test_empty_render(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def empty(folder):
        (folder / "film.mp4").touch()
        return 0, ""

    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=empty))
    with pytest.raises(SystemExit, match="empty .*film.mp4"):
        final.note(completed_detail, "Hold.")
    assert not (completed_detail / "final/round2/rendered.txt").exists()


def test_sheet_decode(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args):
        b"\xff".decode()

    monkeypatch.setattr(final, "make_sheet", broken)
    assert final.note(completed_detail, "Hold.") == 0
    folder = completed_detail / "final/round2"
    assert (folder / "rendered.txt").is_file() and not (folder / "sheet.png").exists()


@pytest.mark.parametrize("status", [-9, 17])
def test_silent_render(completed_detail: Path, monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    tool = _fake_tool(lint_fn=lambda _: (1, "lint warning"), render_fn=lambda _: (status, ""))
    monkeypatch.setattr(final, "tool", tool)
    with pytest.raises(SystemExit) as exc:
        final.note(completed_detail, "Hold.")
    assert str(status) in str(exc.value) and "lint warning" not in str(exc.value)
    log = completed_detail / "final/round2/render.log"
    assert log.read_text().strip() == f"film render exited with status {status}"


def test_render_log_error(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    save = final.atomic_write_text

    def blocked(path, text):
        if path.name == "render.log":
            raise OSError("disk full")
        save(path, text)

    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=lambda _: (1, "encoder crashed")))
    monkeypatch.setattr(final, "atomic_write_text", blocked)
    with pytest.raises(SystemExit) as exc:
        final.note(completed_detail, "Hold.")
    line, = str(exc.value).splitlines()
    assert all(part in line for part in ("round 2", "encoder crashed", "render.log", "disk full"))


def test_success_row_error(completed_detail: Path, monkeypatch: pytest.MonkeyPatch,
                           capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(final, "append_round_record", _disk_full)
    assert final.main(["note", str(completed_detail), "Hold."]) == 1
    line, = capsys.readouterr().err.splitlines()
    assert all(part in line for part in ("round 2", "succeeded", "rounds.md", "disk full"))


def test_pending_history_conflict(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = completed_detail
    with monkeypatch.context() as patch:
        patch.setattr(final, "append_his_note", _disk_full)
        assert final.main(["note", str(run), "Remove the title only at the end."]) == 1
    (run / "his-notes.md").write_text("# His notes\n\n## 2026-12-10\n\nRemove the title")
    before = _snapshot(run)
    with pytest.raises(SystemExit, match="conflicts with .*his-notes.md"):
        final.resume(run)
    assert _snapshot(run) == before


def test_pending_without_id(completed_detail: Path) -> None:
    (completed_detail / "final/pending-note.md").write_text("Hold.")
    before = _snapshot(completed_detail)
    with pytest.raises(SystemExit, match="invalid .*pending-note.md"):
        final.resume(completed_detail)
    assert _snapshot(completed_detail) == before


def test_resume_empty_marked_round(completed_detail: Path) -> None:
    folder = completed_detail / "final/round2"
    (folder / "film").mkdir(parents=True)
    (folder / "film/film.mp4").touch()
    (folder / "rendered.txt").write_text("unknown 2026-12-10T12:00:00Z\n")
    with pytest.raises(SystemExit, match="round2/film/film.mp4"):
        final.resume(completed_detail)


def test_empty_attachment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    video = tmp_path / "film.mp4"
    video.touch()
    monkeypatch.setattr(final, "run_proc", lambda *a, **kw: pytest.fail("empty attachment sent"))
    with pytest.raises(SystemExit, match="invalid film"):
        final.write(final.FAMILIES["gpt"], "Watch.", tmp_path, videos=[video])


def test_atomic_append_keeps_line_endings(tmp_path: Path) -> None:
    notes = tmp_path / "his-notes.md"
    original = b"# His notes\r\n\r\n## 2026-12-01\r\n\r\nHold.\r\n"
    notes.write_bytes(original)
    final_io.append_his_note(tmp_path, "Cut.", "2026-12-10")
    assert notes.read_bytes() == original + b"\n## 2026-12-10\n\nCut.\n"


def _comparison_commands(monkeypatch: pytest.MonkeyPatch, answers: Sequence[str | None],
                         *, notes: Sequence[str] | None = None, director: str | None = None,
                         fail_call: int | None = None) -> list[tuple[bytes, bytes]]:
    """Record the films in viewing order at the CLI boundary, after staging and argument building."""
    pairs = []
    tasks = set()
    replies = iter(answers)
    standin = _base_writer([], director_notes=notes)

    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        prompt = stdin_text if stdin_text is not None else argv[argv.index("-p") + 1]
        if "Better: same" in prompt:
            assert "seeing it once" in prompt and "three-way handshake" in prompt
            assert not re.search(r"\b(new(?:er)?|old(?:er)?|rewrite|before|previous|round\s*\d+)\b", prompt, re.I)
            paths = ["cut-1.mp4", "cut-2.mp4"]
            assert re.findall(r"cut ([12]): `([^`]+)`", prompt) == [("1", paths[0]), ("2", paths[1])]
            assert cwd not in tasks and cwd.name not in ("pair-a", "pair-b")
            tasks.add(cwd)
            if director:
                assert argv[0] == {"gpt": "codex", "gemini": "agy"}[director]
            assert sorted(p.name for p in cwd.iterdir()) == paths
            if argv[0] == "codex":
                assert argv[argv.index("-i"):] == ["-i", paths[0], "-i", paths[1], "-C", str(cwd), "-"]
                assert stdin_text == prompt
            else:
                assert argv[0] == "agy" and "-i" not in argv and stdin_text is None
            pairs.append(tuple((cwd / path).read_bytes() for path in paths))
            assert len(pairs) <= len(answers), "unexpected comparison call"
            answer = next(replies)
            if answer is None:
                raise KeyboardInterrupt
            (cwd / "compare.md").write_text(answer)
            if len(pairs) == fail_call:
                log_path.write_text("director stopped")
                return 1, "", "", False
        else:
            standin(final.FAMILIES[log_path.stem], prompt, cwd)
        return 0, "", "", False

    monkeypatch.setattr(final, "run_proc", fake_run)
    return pairs


def _vote(choice: str) -> str:
    return f"Better: {choice}\nThe message labels make the exchange easier to follow. They stay visible.\n"


@pytest.mark.parametrize("director", ["gpt", "gemini"])
def test_compare_both_wins(picked: Path, monkeypatch: pytest.MonkeyPatch, director: str) -> None:
    pairs = _comparison_commands(monkeypatch, [_vote("2"), _vote("1")], director=director)
    assert final.detail(picked, "b", director=director) == 0
    assert pairs == [(b"sketch-b-video", b"video-round1"), (b"video-round1", b"sketch-b-video")]
    root = picked / "final"
    assert (root / "round1/previous/film/film.mp4").read_bytes() == b"sketch-b-video"
    assert (root / "round2/notes.md").read_text().strip() == "Notes: 0"
    assert (root / "teach-back/film.mp4").read_bytes() == b"video-round1"


@pytest.mark.parametrize("votes,wins", [
    (("same", "same"), 0), (("1", "2"), 0), (("1", "1"), 1), (("2", "2"), 1), (("2", "same"), 1),
], ids=["same", "loss", "split", "split-second", "one-tie"])
def test_compare_stop(picked: Path, monkeypatch: pytest.MonkeyPatch, votes: tuple[str, str], wins: int) -> None:
    pairs = _comparison_commands(monkeypatch, [_vote(v) for v in votes])
    assert final.detail(picked, "b") == 0
    root = picked / "final"
    assert pairs == [(b"sketch-b-video", b"video-round1"), (b"video-round1", b"sketch-b-video")]
    assert not (root / "round2/notes.md").exists()
    assert f"| 2 | director | 0 | not better ({wins} of 2) |" in (root / "rounds.md").read_text()
    assert (root / "final.txt").read_text().strip() == str(picked / "sketch-b/film/film.mp4")
    assert (root / "teach-back/film.mp4").read_bytes() == b"sketch-b-video"
    assert (root / "round1/rendered.txt").is_file()
    assert final.resume(picked) == 0
    assert len(pairs) == 2


def test_compare_gemini_stop(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _comparison_commands(monkeypatch, [_vote("same")] * 2, director="gemini")
    assert final.detail(picked, "b", director="gemini") == 0
    assert (picked / "final/teach-back/film.mp4").read_bytes() == b"sketch-b-video"


@pytest.mark.parametrize("call", [1, 2])
def test_compare_failed_command(picked: Path, monkeypatch: pytest.MonkeyPatch, call: int) -> None:
    pairs = _comparison_commands(monkeypatch, [_vote("2"), _vote("1")], fail_call=call)
    assert final.main(["detail", str(picked), "--pick", "b"]) == 1
    root = picked / "final"
    assert len(pairs) == call
    assert not (root / "round1/comparison.txt").exists()
    assert not (root / "final.txt").exists()
    assert "compare failed" in (root / "rounds.md").read_text()
    assert [p.read_text() for p in (root / "round2").glob("pair-*/gpt.log")] == ["director stopped"]


def test_compare_reason(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reason = "The U.S. example helps.\nCut 1 explains it better: watch e.g. the ACK. It stays visible."
    _comparison_commands(monkeypatch, ["Better: 2\n" + reason, "Better: 1\n" + "x" * 600])
    assert final.detail(picked, "b") == 0
    assert (picked / "final/teach-back/film.mp4").read_bytes() == b"video-round1"


@pytest.mark.parametrize("bad", [
    "Better: 3\nClearer.", "Better: 1.\nClearer.", "Better: same\n", "Better: 1\nBetter: 2",
    "Better: 1\nClear.\n\u2003Better\u00a0: 2", "Better: 1\nbetter: 2",
    "Better: 1\nClear.\n  BeTTeR : 2", "Better: 1\n" + "x" * 601, " Better: 1\nClear.",
])
def test_compare_malformed(picked: Path, monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    _comparison_commands(monkeypatch, [_vote("2"), bad])
    with pytest.raises(SystemExit) as exc:
        final.main(["detail", str(picked), "--pick", "b"])
    line, = str(exc.value).splitlines()
    assert "detail round 2 compare (gpt) failed: malformed" in line
    assert "pair-b/compare.md" in line and "pair-b/gpt.log" in line
    root = picked / "final"
    assert "| 2 | director | 0 | compare failed |" in (root / "rounds.md").read_text()
    assert not (root / "final.txt").exists()


def test_compare_resume(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = _comparison_commands(monkeypatch, [_vote("2"), None, _vote("same"), _vote("same")])
    with pytest.raises(KeyboardInterrupt):
        final.detail(picked, "b")
    root = picked / "final"
    marker = (root / "round1/rendered.txt").read_bytes()
    assert final.resume(picked) == 0
    assert pairs == [(b"sketch-b-video", b"video-round1"), (b"video-round1", b"sketch-b-video")] * 2
    assert (picked / ".failed/round2-1/pair-a/compare.md").read_text() == _vote("2")
    assert (root / "round1/rendered.txt").read_bytes() == marker
    assert (root / "teach-back/film.mp4").read_bytes() == b"sketch-b-video"
    (root / "teach-back.md").unlink()
    assert final.resume(picked) == 0
    assert (root / "teach-back.md").is_file() and len(pairs) == 4


def test_compare_note(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = picked / "final"
    pairs = _comparison_commands(monkeypatch, [_vote("same")] * 2,
                                 notes=["Notes: 0", "Notes: 1\n\n1. [Premise] Slow down.", "Notes: 0"])
    assert final.detail(picked, "b") == 0
    assert final.note(picked, "Hold the label.") == 0
    assert not (root / "pending-note.md").exists()
    assert pairs == [(b"video-round2", b"video-round3"), (b"video-round3", b"video-round2")]
    assert (root / "teach-back/film.mp4").read_bytes() == b"video-round2"
    assert final.resume(picked) == 0
    assert final.note(picked, "Slow down.", rounds=1) == 0
    assert (root / "round5/previous/film/film.mp4").read_bytes() == b"video-round2"
    assert (root / "teach-back/film.mp4").read_bytes() == b"video-round5"
    assert len(pairs) == 2


def test_compare_claude_skips_pairs(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = _comparison_commands(monkeypatch, [])
    with pytest.raises(SystemExit, match="claude cannot watch"):
        final.detail(picked, "b", director="claude")
    assert pairs == []
    root = picked / "final"
    assert (root / "round2/notes.md").read_text().strip() == "Notes: 0"
    assert (root / "final.txt").read_text().strip() == str(root / "round1/film/film.mp4")


@pytest.mark.parametrize("director", ["gpt", "gemini"])
def test_compare_prompt_independent_of_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, director: str) -> None:
    """Even with the old order-specific folder names, write must pass the same prompt."""
    family = final.FAMILIES[director]
    prompt = final._prompt("compare", premise="Explain the handshake.")
    sent = []

    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        sent.append(stdin_text if family.stdin else argv[argv.index("-p") + 1])
        return 0, "", "", False

    monkeypatch.setattr(final, "run_proc", fake_run)
    for name in ("pair-a", "pair-b"):
        folder = tmp_path / name
        folder.mkdir()
        videos = [folder / "cut-1.mp4", folder / "cut-2.mp4"]
        for video in videos:
            video.write_bytes(b"film")
        final.write(family, prompt, folder, videos=videos)
    assert sent == [prompt + family.watch_postscript] * 2


def test_compare_attachment_guards(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first, second = picked / "one.mp4", picked / "-two.mp4"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    gpt = final.FAMILIES["gpt"]
    for path, error in [(picked.parent / "outside.mp4", "inside"), (picked / "x,y.mp4", "comma"),
                        (picked / "absent.mp4", "invalid film")]:
        with pytest.raises(SystemExit, match=error):
            final.write(gpt, "Watch.", picked, videos=[first, path])

    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        assert argv[argv.index("-i"):] == ["-i", "one.mp4", "-i", "./-two.mp4", "-C", str(cwd), "-"]
        return 0, "", "", False

    monkeypatch.setattr(final, "run_proc", fake_run)
    final.write(gpt, "Watch.", picked, videos=[first, second])


@pytest.mark.parametrize("stage", ["writer", "pending", "consumed"])
def test_compare_resume_note(picked: Path, monkeypatch: pytest.MonkeyPatch, stage: str) -> None:
    root = picked / "final"
    pending = root / "pending-note.md"
    pairs = _comparison_commands(monkeypatch, [], notes=["Notes: 0"])
    assert final.detail(picked, "b") == 0
    unlink = Path.unlink

    def stop(path, *args, **kwargs):
        if path == pending:
            if stage == "consumed":
                unlink(path)
            raise KeyboardInterrupt
        return unlink(path, *args, **kwargs)

    def interrupt_writer(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        if stage == "writer":
            patch.setattr(final, "run_proc", interrupt_writer)
        else:
            patch.setattr(Path, "unlink", stop)
        final.note(picked, "Hold the label.")
    assert pending.exists() == (stage != "consumed")
    assert final.resume(picked) == 0
    assert not pending.exists() and not pairs
    # Before a render marker, resume reuses the first round after the published sketch.
    expected = b"video-round1" if stage == "writer" else b"video-round2"
    assert (root / "teach-back/film.mp4").read_bytes() == expected


@pytest.mark.parametrize("citation", ["[His note]", "[ HiS  NoTe ]", "[His\n   note]"])
@pytest.mark.parametrize("interrupt", [False, True])
def test_compare_detail_note(picked: Path, monkeypatch: pytest.MonkeyPatch, interrupt: bool, citation: str) -> None:
    notes = [f"Notes: 2\n\n1. [Premise] Count.\n2. {citation} The ACK disappears.", "Notes: 0"]
    pairs = _comparison_commands(monkeypatch, [], notes=notes)
    run = final.run_proc

    def stop(*args, **kwargs):
        if kwargs["cwd"].name == "round2":
            raise KeyboardInterrupt
        return run(*args, **kwargs)

    if interrupt:
        with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
            patch.setattr(final, "run_proc", stop)
            final.detail(picked, "b", note="Keep the ACK visible.")
        (picked / "final/round1/notes.md").unlink()
        assert final.resume(picked) == 0
    else:
        assert final.detail(picked, "b", note="Keep the ACK visible.") == 0
    assert not pairs
    assert (picked / "final/teach-back/film.mp4").read_bytes() == b"video-round1"


def _decision(first: str, second: str, choice: str) -> str:
    return (
        f"Better: {first}\nBetter: {second}\n"
        f"Source SHA256: {hashlib.sha256(b'sketch-b-video').hexdigest()}\n"
        f"Rewrite SHA256: {hashlib.sha256(b'video-round1').hexdigest()}\nKeep: {choice}\n"
    )


@pytest.mark.parametrize("after", [False, True])
def test_compare_interrupted_publication(picked: Path, monkeypatch: pytest.MonkeyPatch, after: bool) -> None:
    root = picked / "final"
    pairs = _comparison_commands(monkeypatch, [_vote("same"), _vote("1")])
    publish = final._publish_cut

    def stop(*args):
        assert (root / "round1/comparison.txt").read_text() == _decision("same", "1", "sketch-b")
        if after:
            publish(*args)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(final, "_publish_cut", stop)
        final.detail(picked, "b")
    assert (root / "final.txt").exists() == after
    assert final.resume(picked) == 0
    assert len(pairs) == 2
    assert (root / "teach-back/film.mp4").read_bytes() == b"sketch-b-video"


def test_compare_won_before_writer_failure(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fix = "Notes: 1\n\n1. [Premise] Slow down."
    pairs = _comparison_commands(monkeypatch, [_vote("2"), _vote("1")], notes=[fix, fix, "Notes: 0"])
    run = final.run_proc

    def fail(*args, **kwargs):
        if "Detail round 2:" in (kwargs["stdin_text"] or ""):
            return 1, "", "", False
        return run(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(final, "run_proc", fail)
        assert final.main(["detail", str(picked), "--pick", "b"]) == 1
    root = picked / "final"
    assert "writer failed" in (root / "rounds.md").read_text()
    assert (root / "round1/comparison.txt").read_text() == _decision("2", "1", "round1")
    assert final.resume(picked) == 0
    assert len(pairs) == 2
    assert (root / "teach-back/film.mp4").read_bytes() == b"video-round1"


@pytest.mark.parametrize("damage", ["marker", "video", "replacement", "snapshot"])
def test_compare_snapshot(picked: Path, monkeypatch: pytest.MonkeyPatch, damage: str) -> None:
    pairs = _comparison_commands(monkeypatch, [_vote("2"), _vote("1"), None, _vote("same"), _vote("same")],
                                 notes=["Notes: 1\n\n1. Slow down."])
    with pytest.raises(KeyboardInterrupt):
        final.detail(picked, "b")
    root = picked / "final"
    if damage == "snapshot":
        (root / "round2/previous/film/film.mp4").unlink()
        before = _snapshot(picked)
        with pytest.raises(SystemExit) as exc:
            final.resume(picked)
        line, = str(exc.value).splitlines()
        assert "round2/previous/film/film.mp4" in line
        assert _snapshot(picked) == before
        return
    if damage == "marker":
        (root / "round1/rendered.txt").unlink()
        assert final.resume(picked) == 0
        assert (root / "teach-back/film.mp4").read_bytes() == b"video-round1"
    else:
        original = root / "round1/film/film.mp4"
        if damage == "replacement":
            original.write_bytes(b"video-roundX")
        else:
            original.unlink()
        with pytest.raises(SystemExit, match="cannot match"):
            final.resume(picked)
        assert not (root / "final.txt").exists()
        (root / "round1/film/film.mp4").write_bytes(b"video-round1")
        assert final.resume(picked) == 0
        assert (root / "teach-back/film.mp4").read_bytes() == b"video-round1"
    assert len(pairs) == 5
    assert pairs[-2:] == [(b"video-round1", b"video-round2"), (b"video-round2", b"video-round1")]


def test_compare_isolation(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _comparison_commands(monkeypatch, [_vote("2"), _vote("1")])
    run = final.run_proc
    tasks = []

    def inspect(*args, **kwargs):
        if "Better: same" in (kwargs["stdin_text"] or ""):
            task = kwargs["cwd"]
            assert not task.is_relative_to(picked)
            assert all(not old.exists() for old in tasks)
            tasks.append(task)
        return run(*args, **kwargs)

    monkeypatch.setattr(final, "run_proc", inspect)
    assert final.detail(picked, "b") == 0
    assert len(tasks) == 2 and not any(task.exists() for task in tasks)


def test_compare_record_failure(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = picked / "final"
    record = root / "round1/comparison.txt"
    pairs = _comparison_commands(monkeypatch, [_vote("same")] * 2 + [_vote("2"), _vote("1")])
    replace = final_io.os.replace

    def fail(src, dst):
        if dst == record:
            assert Path(src).parent == record.parent
            assert Path(src).read_text() == _decision("same", "same", "sketch-b")
            raise OSError("disk full")
        return replace(src, dst)

    with monkeypatch.context() as patch, pytest.raises(SystemExit) as exc:
        patch.setattr(final_io.os, "replace", fail)
        final.main(["detail", str(picked), "--pick", "b"])
    line, = str(exc.value).splitlines()
    assert "detail round 2 compare (gpt) failed" in line and str(record) in line and "disk full" in line
    assert not record.exists() and not (root / "final.txt").exists()
    record.write_text("Better: same\nBetter: same\n")
    assert final.resume(picked) == 0
    assert len(pairs) == 4
    assert (root / "rounds.md").read_text().count("| 2 | director | 0 | compare failed |") == 1
    assert record.read_text() == _decision("2", "1", "round1")
    assert (root / "teach-back/film.mp4").read_bytes() == b"video-round1"


def test_compare_at_cap(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = _comparison_commands(monkeypatch, [_vote("same")] * 2)
    assert final.detail(picked, "b", rounds=1) == 0
    assert len(pairs) == 2
    assert (picked / "final/teach-back/film.mp4").read_bytes() == b"sketch-b-video"


def test_compare_legacy(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = _comparison_commands(monkeypatch, [None])
    with pytest.raises(KeyboardInterrupt):
        final.detail(picked, "b")
    (picked / "final/round1/previous/source.txt").unlink()
    before = _snapshot(picked)
    with pytest.raises(SystemExit) as exc:
        final.resume(picked)
    line, = str(exc.value).splitlines()
    assert "previous/source.txt" in line
    assert _snapshot(picked) == before and len(pairs) == 1


def test_compare_mention(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    notes = ["Notes: 1\n\n1. [Premise] His note is satisfied.\n   [His note] needs no work."]
    pairs = _comparison_commands(monkeypatch, [None, _vote("same"), _vote("same")], notes=notes)
    with pytest.raises(KeyboardInterrupt):
        final.detail(picked, "b")
    (picked / "final/round1/notes.md").write_text("Notes: 1\n\n1. [His note] Changed.")
    assert final.resume(picked) == 0
    assert len(pairs) == 3
    assert (picked / "final/teach-back/film.mp4").read_bytes() == b"sketch-b-video"


def test_compare_log_failure(picked: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    _comparison_commands(monkeypatch, [_vote("2")], fail_call=1)
    copy = final.copy_regular_file

    def full(src, dst):
        if dst.parent.name == "pair-a" and dst.name == "gpt.log":
            raise OSError("disk full")
        return copy(src, dst)

    monkeypatch.setattr(final, "copy_regular_file", full)
    assert final.main(["detail", str(picked), "--pick", "b"]) == 1
    line, = capsys.readouterr().err.splitlines()
    assert "exited with status 1: director stopped" in line
    assert "gpt.log (unavailable)" in line


@pytest.mark.parametrize("missing", [False, True])
def test_compare_recover_stop(picked: Path, monkeypatch: pytest.MonkeyPatch, missing: bool) -> None:
    pairs = _comparison_commands(monkeypatch, [_vote("2"), _vote("same")])
    root = picked / "final"
    append = final.append_round_record

    def full(*args, **kwargs):
        if kwargs.get("outcome"):
            raise OSError("disk full")
        return append(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(final, "append_round_record", full)
        assert final.main(["detail", str(picked), "--pick", "b"]) == 1
    if missing:
        (root / "round1/film/film.mp4").unlink()
    row = "| 2 | director | 0 | not better (1 of 2) |"
    assert row not in (root / "rounds.md").read_text()
    publish = final._publish_cut

    def check_history(*args):
        assert row in (root / "rounds.md").read_text()
        publish(*args)

    monkeypatch.setattr(final, "_publish_cut", check_history)
    assert final.resume(picked) == 0
    assert final.resume(picked) == 0
    assert (root / "rounds.md").read_text().count(row) == 1
    assert (root / "teach-back/film.mp4").read_bytes() == b"sketch-b-video"
    assert len(pairs) == 2


@pytest.mark.parametrize("rewrite_wins", [True, False])
@pytest.mark.parametrize("damage", ["source", "snapshot", "rewrite", "missing-loser", "missing-winner"])
def test_compare_identity(picked: Path, monkeypatch: pytest.MonkeyPatch, rewrite_wins: bool, damage: str) -> None:
    votes = ("2", "1") if rewrite_wins else ("1", "1")
    pairs = _comparison_commands(monkeypatch, [_vote(v) for v in votes])
    root = picked / "final"
    save = final.atomic_write_text

    def stop(path, text):
        save(path, text)
        if path.name == "comparison.txt":
            raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(final, "atomic_write_text", stop)
        final.detail(picked, "b")
    source = picked / "sketch-b/film/film.mp4"
    snapshot = root / "round1/previous/film/film.mp4"
    rewrite = root / "round1/film/film.mp4"
    winner, loser = (rewrite, source) if rewrite_wins else (source, rewrite)
    if damage == "missing-loser":
        loser.unlink()
        assert final.resume(picked) == 0
        assert (root / "teach-back/film.mp4").read_bytes() == winner.read_bytes()
    else:
        if damage == "missing-winner":
            winner.unlink()
        else:
            {"source": source, "snapshot": snapshot, "rewrite": rewrite}[damage].write_bytes(b"changed")
        before = _snapshot(picked)
        with pytest.raises(SystemExit) as exc:
            final.resume(picked)
        line, = str(exc.value).splitlines()
        assert "cannot match" in line and "comparison.txt" in line
        assert _snapshot(picked) == before
    assert len(pairs) == 2


def test_compare_director_bar(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _comparison_commands(monkeypatch, [], notes=["Notes: 0"])
    run = final.run_proc
    prompts = []

    def capture(*args, **kwargs):
        if kwargs["cwd"].name == "round1":
            prompts.append(" ".join(kwargs["stdin_text"].split()))
        return run(*args, **kwargs)

    monkeypatch.setattr(final, "run_proc", capture)
    assert final.detail(picked, "b") == 0
    prompt, = prompts
    assert "watching once would misunderstand, lose the thread, or be visibly distracted" in prompt
    assert "A citation alone is insufficient" in prompt


@pytest.mark.parametrize("resume", [False, True])
def test_compare_next_rewrite(picked: Path, monkeypatch: pytest.MonkeyPatch, resume: bool) -> None:
    fix = "Notes: 1\n\n1. [Premise] Slow down."
    replies = [_vote("2"), _vote("1"), _vote("same"), _vote("same")]
    pairs = _comparison_commands(monkeypatch, ([None] if resume else []) + replies, notes=[fix, fix, "Notes: 0"])
    if resume:
        with pytest.raises(KeyboardInterrupt):
            final.detail(picked, "b")
        assert final.resume(picked) == 0
    else:
        assert final.detail(picked, "b") == 0
    first = (b"sketch-b-video", b"video-round1")
    second = (b"video-round1", b"video-round2")
    assert pairs == ([first] if resume else []) + [first, first[::-1], second, second[::-1]]
    assert (picked / "final/teach-back/film.mp4").read_bytes() == b"video-round1"


@pytest.mark.parametrize("history", [None, "# His notes\n", "# His notes\n\n## 2026-12-10\n\n  "])
def test_compare_phantom_note(picked: Path, monkeypatch: pytest.MonkeyPatch, history: str | None) -> None:
    if history is not None:
        (picked / "his-notes.md").write_text(history)
    pairs = _comparison_commands(monkeypatch, [_vote("same")] * 2,
                                 notes=["Notes: 1\n\n1. [His note] Slow down.", "Notes: 0"])
    assert final.detail(picked, "b") == 0
    assert len(pairs) == 2
    assert "note:his" not in (picked / "final/round1/rendered.txt").read_text()
    assert (picked / "final/teach-back/film.mp4").read_bytes() == b"sketch-b-video"


def test_compare_digest_failure(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = _comparison_commands(monkeypatch, [])

    def fail(video):
        raise OSError("digest read error")

    monkeypatch.setattr(final, "film_digest", fail)
    with pytest.raises(SystemExit) as exc:
        final.main(["detail", str(picked), "--pick", "b"])
    line, = str(exc.value).splitlines()
    assert "detail round 2 compare (gpt) failed" in line and "digest read error" in line
    assert not pairs
    assert (picked / "final/rounds.md").read_text().count("| 2 | director | 0 | compare failed |") == 1


def test_compare_source_before_voting(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = _comparison_commands(monkeypatch, [None, _vote("2"), _vote("1")])
    with pytest.raises(KeyboardInterrupt):
        final.detail(picked, "b")
    root = picked / "final"
    (root / "round1/previous/film/film.mp4").write_bytes(b"damaged")
    with pytest.raises(SystemExit, match="cannot match"):
        final.resume(picked)
    assert len(pairs) == 1
    assert not (root / "round1/comparison.txt").exists()
    assert not (root / "final.txt").exists()


@pytest.mark.parametrize("change", ["snapshot", "rewrite", "review"])
def test_compare_live_change(picked: Path, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    root = picked / "final"
    pairs = _comparison_commands(monkeypatch, [_vote("2"), _vote("1")])
    run = final.run_proc
    files = []

    def replace(*args, **kwargs):
        task = kwargs["cwd"]
        if (task / "cut-1.mp4").exists():
            files.append(tuple((task / f"cut-{n}.mp4").stat().st_ino for n in (1, 2)))
        result = run(*args, **kwargs)
        if change == "review":
            if task == root / "round2":
                (root / "round1/film/film.mp4").write_bytes(b"replacement")
        elif len(pairs) == 1:
            folder = root / "round1"
            if change == "snapshot":
                folder = folder / "previous"
            (folder / "film/film.mp4").write_bytes(b"replacement")
        return result

    monkeypatch.setattr(final, "run_proc", replace)
    with pytest.raises(SystemExit) as exc:
        final.main(["detail", str(picked), "--pick", "b"])
    line, = str(exc.value).splitlines()
    assert "cannot match" in line
    assert pairs == [(b"sketch-b-video", b"video-round1"), (b"video-round1", b"sketch-b-video")]
    assert files[0] == files[1][::-1]
    assert not (root / "final.txt").exists() and not (root / "teach-back").exists()


@pytest.mark.parametrize("wins", [False, True])
def test_compare_without_marker(picked: Path, monkeypatch: pytest.MonkeyPatch, wins: bool) -> None:
    root = picked / "final"
    fix = "Notes: 1\n\n1. [Premise] Slow down."
    win = [_vote("2"), _vote("1")]
    pairs = _comparison_commands(monkeypatch, win + (win if wins else [_vote("same")] * 2),
                                 notes=[fix, fix, "Notes: 0"])

    def interrupt(*args):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(final, "_publish_cut", interrupt)
        final.detail(picked, "b")
    record = root / "round2/comparison.txt"
    original = record.read_bytes()
    (root / "round2/rendered.txt").unlink()
    assert final.resume(picked) == 0
    assert record.read_bytes() == original and len(pairs) == 4
    assert not (picked / ".failed/round2-1").exists()
    assert (root / "teach-back/film.mp4").read_bytes() == (b"video-round2" if wins else b"video-round1")


def test_compare_inconsistent_keep(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = _comparison_commands(monkeypatch, [_vote("same")] * 2)
    assert final.detail(picked, "b") == 0
    record = picked / "final/round1/comparison.txt"
    record.write_text(record.read_text().replace("Keep: sketch-b", "Keep: round1"))
    before = _snapshot(picked)
    with pytest.raises(SystemExit, match="inconsistent decision"):
        final.resume(picked)
    assert _snapshot(picked) == before and len(pairs) == 2
