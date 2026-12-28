"""Tests for sketch, detail, note and resume (`film/final.py`), using stand-in model families only."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
from collections.abc import Callable, Sequence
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


@pytest.fixture(autouse=True)
def _stub_silent_viewer(monkeypatch: pytest.MonkeyPatch) -> None:
    # These workflow tests use byte labels for movies. test_chronology exercises both real streams.
    monkeypatch.setattr(final, "_silent_chronology", lambda director, cut: "The client sends a number.")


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
    manifest = film_dir / "film.json"
    data = json.loads(manifest.read_text()) if manifest.exists() else None
    for i, sent in enumerate(ch.sentences):
        ws = story.split_words(sent.text)
        tokens = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
        audio = np.full(int((0.1 + 0.25 * len(ws)) * words.RATE), 0.1, dtype=np.float32)
        words._write_local_cache(words.local_cache_path(local_dir, sent.text), sent.text, audio, tokens)
        if data:
            row = data["sentences"][i]
            row["end"] = row["start"] + len(audio) / words.RATE
    if data:
        manifest.write_text(json.dumps(data))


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


def _notes(count: int) -> str:
    items = "".join(f"{n}. [TASTE 4.1] Beat {n} goes by too fast.\n" for n in range(1, count + 1))
    return f"Notes: {count}\n\n{items}" if items else "Notes: 0\n"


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
    notes_queue = list(director_notes) if director_notes is not None else default_notes

    def standin(family: final.Family, prompt: str, folder: Path, *, video: Path | None = None) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        entries = tuple(sorted(p.name for p in folder.iterdir()))
        calls.append((family.name, prompt, folder, entries))
        if watched is not None and video is not None:
            watched.append((folder.name, video.read_bytes()))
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
        _notes(2),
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
    assert director_calls[0][3] == ("cap.txt", "premise.md", "previous", "reference")
    assert (r1 / "cap.txt").read_text() == "4\n"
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
    assert "| 1 | director | 2 | 62.5 s | 2026-12-09T12:00:00Z |" in rounds_md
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
    assert "## Silent chronology\nThe client sends a number." in teachback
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
    base_standin = _base_writer(calls, watched=watched_bytes, director_notes=[_notes(n) for n in (4, 3, 2)])
    monkeypatch.setattr(final, "write", base_standin)
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    monkeypatch.setattr(final, "make_sheet", _fake_sheet)
    monkeypatch.setattr(final, "film_seconds", lambda _d: 61.0)

    rc = final.detail(out_dir, pick="b", rounds=2, now="2026-12-10T14:10:00Z")
    assert rc == 0
    out = capsys.readouterr().out
    assert "reached cap of 2 writer or voice round(s) with 2 note(s) left" in out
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
    assert (out_dir / "final" / "round3" / "notes.md").read_text(encoding="utf-8") == _notes(2)
    assert not (out_dir / "final" / "round3" / "film").exists()
    assert (out_dir / "final" / "teach-back" / "film.mp4").read_bytes() == b"video-round2"
    rounds_md = (out_dir / "final" / "rounds.md").read_text(encoding="utf-8")
    assert "| 1 | director | 4 | 61.0 s | 2026-12-10T14:10:00Z |" in rounds_md
    assert "| 2 | director | 3 | 61.0 s | 2026-12-10T14:10:00Z |" in rounds_md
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

    def crash_on_r2_director(family: final.Family, prompt: str, folder: Path, *, video: Path | None = None) -> None:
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
    assert "reached cap of 1 writer or voice round(s) with 1 note(s) left" in out1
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
    assert "reached cap of 2 writer or voice round(s) with 1 note(s) left" in out2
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

    # Resume skips both the completed review and the failed note attempt.
    with pytest.raises(SystemExit, match="unfinished work"):
        final.note(out_note, "second note must wait")
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    assert final.resume(out_note, now="2026-12-10T15:00:00Z") == 0
    assert watched == [
        ("round1", b"sketch-b-video"), ("round2", b"video-round1"), ("teach-back", b"video-round1"),
        ("round5", b"video-round4"), ("teach-back", b"video-round4"),
    ]
    r4_video = out_note / "final" / "round4" / "film" / "film.mp4"
    assert (out_note / "final" / "round4" / "previous" / "film" / "film.mp4").read_bytes() == b"video-round1"
    assert (out_note / "final" / "final.txt").read_text(encoding="utf-8").strip() == str(r4_video)
    rounds_all = (out_note / "final" / "rounds.md").read_text(encoding="utf-8")
    for expected in (
        "| 1 | director | 1 | 60.0 s | 2026-12-10T14:00:00Z |",
        "| 2 | director | 0 | 60.0 s | 2026-12-10T14:00:00Z |",
        "| 3 | patrik | 1 | render failed | 2026-12-10T14:30:00Z |",
        "| 4 | patrik | 1 | 60.0 s | 2026-12-10T15:00:00Z |",
        "| 5 | director | 0 | 60.0 s | 2026-12-10T15:00:00Z |",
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
    final.write(final.FAMILIES["gpt"], "Watch this.", tmp_path, video=video)


def test_director_commands_watching_postscript() -> None:
    assert final.FAMILIES["gpt"].watch_postscript == (
        "\n\nFor you only: you have no separate file tools, so use your shell to read and write "
        "files inside your folder (cat, ls, apply_patch and the like). "
        "Use your video viewing tool as instructed. You may also run ffprobe and ffmpeg "
        "read-only on the attached film to measure it. Run nothing else."
    )


def test_codex_stdin_marker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        assert argv[argv.index("-i") + 2] == "-C"
        assert argv[-1] == "-" and stdin_text.startswith("Watch this.")
        return 0, "", "", False

    monkeypatch.setattr(final, "run_proc", fake_run)
    (tmp_path / "film.mp4").write_bytes(b"cut")
    final.write(final.FAMILIES["gpt"], "Watch this.", tmp_path, video=tmp_path / "film.mp4")


@pytest.mark.parametrize("name, reason", [
    ("../outside.mp4", "video must be inside the task folder"),
    ("cut, revised/film.mp4", "relative video path contains a comma"),
])
def test_codex_invalid_attachment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, reason: str) -> None:
    monkeypatch.setattr(final, "run_proc", lambda *a, **kw: pytest.fail("unexpected Codex invocation"))
    folder = tmp_path / "round1"
    with pytest.raises(SystemExit) as exc:
        final.write(final.FAMILIES["gpt"], "Watch this.", folder, video=folder / name)
    assert str(exc.value) == f"gpt: {reason}"


def _record_reviews(monkeypatch: pytest.MonkeyPatch, executable: str, notes: str | list[str]) -> list[tuple[str, bytes]]:
    standin = _base_writer([], director_notes=[notes] if isinstance(notes, str) else notes)
    reviews = []

    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        prompt = stdin_text if stdin_text is not None else argv[argv.index("-p") + 1]
        if "Kokoro phoneme inventory" in prompt:
            assert argv[0] == "codex" and stdin_text == prompt and log_path is None
            word = prompt.split("Word: ")[1].splitlines()[0]
            return 0, {"live": "lˈɪv", "photo": "fˈOtˌO"}[word] + "\n", "", False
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
        ("round4", b"video-round3"), ("teach-back", b"video-round3"),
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
            ("round1", b"sketch-b-video"), ("round2", b"video-round1"), ("teach-back", b"sketch-b-video"),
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

    gem = final.FAMILIES["gemini"].command("hello", folder, None)
    assert gem == [
        "agy", "-p", "hello", "--model", "gemini-4-neon-high", "--print-timeout", "0",
        "--disable-slash-commands", "--add-dir", str(folder),
    ]
    assert gem.count("--add-dir") == 1
    assert not final.FAMILIES["gemini"].stdin and final.FAMILIES["gemini"].can_watch

    cla = final.FAMILIES["claude"].command("hello", folder, None)
    assert cla == [
        "claude", "-p", "hello", "--model", "opus", "--permission-mode", "acceptEdits",
        "--allowedTools", "Read,Write,Edit,Glob,Grep",
        "--disallowedTools", "Bash,WebSearch,WebFetch,Task",
    ]
    assert "--add-dir" not in cla
    assert not final.FAMILIES["claude"].stdin and not final.FAMILIES["claude"].can_watch

    gpt = final.FAMILIES["gpt"].command("hello", folder, None)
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
    final.write(final.FAMILIES["gpt"], "Watch", folder, video=video)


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
        ("round1", b"sketch-b-video"), ("round2", b"video-round1"), ("teach-back", b"sketch-b-video"),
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
    assert "A citation alone is insufficient" in prompt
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
    standin = _base_writer([], director_notes=[rewrite, "Notes: 0", _notes(2), rewrite, "Notes: 0"])
    (picked / "sketches.md").write_text("## Sketch b\n- Spine: custom spine\n- Family: gemini\n")

    def fake_run(argv, timeout, *, cwd, stdin_text, log_path):
        prompt = stdin_text if stdin_text is not None else argv[argv.index("-p") + 1]
        if "Notes: 0" not in prompt and "retelling.txt" not in prompt:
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
    standin = _base_writer([], director_notes=[_notes(1), _notes(0)])

    def fail(family, prompt, folder, *, video=None):
        role = ("teach-back" if folder.name == "teach-back" else "director" if video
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
                        director_notes=[_notes(2), _notes(1)]))
    assert final.main(["detail", str(picked), "--pick", "b", "--note", "Show the count."]) == 1
    root = picked / "final"
    history = (root / "rounds.md").read_text()
    assert "| 2 | director | 1 | writer failed |" in history
    calls, watched = [], []
    monkeypatch.setattr(final, "write", _base_writer(calls, watched=watched, director_notes=[_notes(0)]))
    assert final.main(["resume", str(picked), "--director", "gemini", "--writer", "claude"]) == 0
    assert watched == [("round3", b"video-round2"), ("teach-back", b"video-round2")]
    assert [c[0] for c in calls] == ["claude", "gemini", "gemini"]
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
    def stop_after_writer(family, prompt, folder, *, video=None):
        if video:
            raise final.FamilyFailed(family.name, "offline")
        _write_sketch_files(folder)

    monkeypatch.setattr(final, "write", stop_after_writer)
    assert final.main(["note", str(completed_detail), "Keep this note."]) == 1
    calls, watched = [], []
    monkeypatch.setattr(final, "write", _base_writer(calls, watched=watched,
                        director_notes=[_notes(n) for n in (4, 3, 2, 1)]))
    assert final.main(["resume", str(completed_detail), *options]) == 0
    assert watched[0] == ("round3", b"video-round2")
    assert watched[-1] == ("teach-back", f"video-round{1 + cap}".encode())
    assert len(calls) == 2 * cap
    assert all(name == "gpt" and "Keep this note." in prompt for name, prompt, _, _ in calls[:-1])
    assert (completed_detail / "final/final.txt").read_text().strip().endswith(f"/round{1 + cap}/film/film.mp4")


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
    (root / "round10/notes.md").write_text(_notes(1))
    for film in (root / "round9/film", root / "round10/previous/film"):
        film.mkdir(parents=True)
        (film / "film.mp4").write_bytes(b"9")
    # Round 13 has an old pass row and a partial MP4, but no marker.
    watched = []
    monkeypatch.setattr(final, "write", _base_writer([], watched=watched, director_notes=["Notes: 0"]))
    assert final.main(["resume", str(picked)]) == 0
    assert watched == [("round11", b"10"), ("teach-back", b"10")]
    assert sorted(p.name for p in (picked / ".failed").iterdir()) == [f"round{n}-1" for n in range(11, 15)]
    assert (root / "round2/film/film.mp4").read_bytes() == b"2"
    assert (root / "round10/reviewed.txt").is_file()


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
    assert watched == [("teach-back", b"video-round1")]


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
    monkeypatch.setattr(final, "write", _base_writer([], director_notes=[_notes(2), rewrite, "Notes: 0"]))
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
            final.note(run, text, rounds=1)
    assert final.PendingNote.load(pending).text == text
    assert not (root / "round2/rendered.txt").exists()
    history = (run / "his-notes.md").read_text()
    assert history.count(text) == 1
    calls = []
    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=_tagged_render))
    monkeypatch.setattr(final, "write", _base_writer(calls))
    limit = ["--rounds", "1"] if failure == "writer" else []
    assert final.main(["resume", str(run), "--writer", "claude", *limit]) == 0
    assert [(family, folder.name) for family, _, folder, _ in calls] == [
        ("claude", "round3"), ("gpt", "round4"), ("gpt", "teach-back"),
    ]
    assert "> Pause here.\n> Count to three." in calls[0][1]
    assert (root / "round3/previous/film/film.mp4").read_bytes() == b"sketch-b-video"
    assert (root / "round3/rendered.txt").is_file() and not pending.exists()
    assert (run / "his-notes.md").read_text() == history
    assert (root / "round2").is_dir()
    assert (root / "final.txt").read_text().strip() == str(root / "round3/film/film.mp4")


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

    def bad(family, prompt, folder, *, video=None):
        if folder.name != "teach-back":
            return standin(family, prompt, folder, video=video)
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
    assert (run / "final/round2/his-notes.md").read_text() == history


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
    assert watched == [("round3", b"video-round2"), ("teach-back", b"video-round2")]
    assert len(calls) == 2 and "Notes: 0" in calls[0][1]


def test_resume_pending_writer_commands(completed_detail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = completed_detail
    monkeypatch.setattr(final, "write", _base_writer([], fail_on={("round2", "gpt")}))
    assert final.main(["note", str(run), "Keep this."]) == 1
    calls = []
    monkeypatch.setattr(final, "write", _base_writer(calls))
    assert final.main(["resume", str(run), "--writer", "claude", "--rounds", "2"]) == 0
    assert [(name, folder.name) for name, _, folder, _ in calls] == [
        ("claude", "round3"), ("gpt", "round4"), ("claude", "round4"),
        ("gpt", "round5"), ("gpt", "teach-back"),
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


@pytest.mark.parametrize("name", ["rendered.txt", "reviewed.txt"])
def test_marker_write_error(picked: Path, monkeypatch: pytest.MonkeyPatch,
                            capsys: pytest.CaptureFixture[str], name: str) -> None:
    write = final.atomic_write_text

    def fail(path, text):
        if path.name == name:
            raise OSError("disk full")
        write(path, text)

    monkeypatch.setattr(final, "write", _base_writer([]))
    monkeypatch.setattr(final, "atomic_write_text", fail)
    assert final.main(["detail", str(picked), "--pick", "b"]) == 1
    line, = capsys.readouterr().err.splitlines()
    assert "round 1" in line and str(picked / "final/round1" / name) in line and "disk full" in line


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
    assert f"> {second}" in calls[0][1] and calls[0][2] == root / "round5"
    assert (root / "round5/previous/film/film.mp4").read_bytes() == b"video-round2"
    assert (root / "round2/rendered.txt").read_text().split()[-1] != (root / "round5/rendered.txt").read_text().split()[-1]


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
        final.write(final.FAMILIES["gpt"], "Watch.", tmp_path, video=video)


def test_atomic_append_keeps_line_endings(tmp_path: Path) -> None:
    notes = tmp_path / "his-notes.md"
    original = b"# His notes\r\n\r\n## 2026-12-01\r\n\r\nHold.\r\n"
    notes.write_bytes(original)
    final_io.append_his_note(tmp_path, "Cut.", "2026-12-10")
    assert notes.read_bytes() == original + b"\n## 2026-12-10\n\nCut.\n"


@pytest.mark.parametrize("counts, winner", [
    ([0], "sketch-b"),
    ([2, 1, 0], "round2"),
    ([2, 2], "sketch-b"),
    ([3, 2, 3], "round1"),
    ([4, 3, 2, 1], "round3"),
    ([4, 3, 2, 2], "round2"),
])
def test_stop_counts(picked: Path, monkeypatch: pytest.MonkeyPatch, counts: list[int], winner: str) -> None:
    reviews = _record_reviews(monkeypatch, "codex", [_notes(n) for n in counts])
    assert final.detail(picked, "b") == 0
    root = picked / "final"
    video = (picked if winner == "sketch-b" else root) / winner / "film/film.mp4"
    assert (root / "final.txt").read_text().strip() == str(video)
    assert reviews == [
        ("round1", b"sketch-b-video"),
        *((f"round{n + 1}", f"video-round{n}".encode()) for n in range(1, len(counts))),
        ("teach-back", video.read_bytes()),
    ]
    assert not (root / f"round{len(counts)}" / "film").exists()
    rows = (root / "rounds.md").read_text()
    if counts[-1] and counts[-1] >= counts[-2]:
        assert f"| {len(counts)} | director | {counts[-1]} | not better ({counts[-1]} notes vs {counts[-2]}) |" in rows
    else:
        assert "not better" not in rows


@pytest.mark.parametrize("interrupt", [False, True])
def test_citation_resets_count(picked: Path, monkeypatch: pytest.MonkeyPatch, interrupt: bool) -> None:
    notes = ["Notes: 1\n\n1. [ HiS  Note ] Hold the opening.", _notes(3), _notes(2), _notes(2)]
    reviews = _record_reviews(monkeypatch, "codex", notes)
    root = picked / "final"
    if interrupt:
        write = final.atomic_write_text

        def stop(path, text):
            write(path, text)
            if path.name == "rendered.txt":
                raise KeyboardInterrupt

        with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
            patch.setattr(final, "atomic_write_text", stop)
            final.detail(picked, "b", note="Hold.")
        (root / "round1/notes.md").unlink()
        assert final.resume(picked) == 0
    else:
        assert final.detail(picked, "b", note="Hold.") == 0
    assert (root / "round1/rendered.txt").read_text().endswith(" note:his\n")
    assert reviews[-1] == ("teach-back", b"video-round2")
    assert "| 4 | director | 2 | not better (2 notes vs 2) |" in (root / "rounds.md").read_text()


@pytest.mark.parametrize("history, item", [
    (None, "[His note] Hold."),
    ("## 2026-12-10\n\n", "[His note] Hold."),
    ("## 2026-12-10\n\nHold.", "A mention of [His note]."),
    ("## 2026-12-10\n\nHold.", "Another fault.\n   [His note] Hold."),
])
def test_citation_requires_note_and_prefix(picked: Path, monkeypatch: pytest.MonkeyPatch,
                                           history: str | None, item: str) -> None:
    if history:
        (picked / "his-notes.md").write_text(history)
    reviews = _record_reviews(monkeypatch, "agy", [f"Notes: 1\n\n1. {item}", _notes(2)])
    assert final.detail(picked, "b", director="gemini") == 0
    assert reviews[-1] == ("teach-back", b"sketch-b-video")
    assert "note:his" not in (picked / "final/round1/rendered.txt").read_text()


@pytest.mark.parametrize("count, winner", [(0, "round1"), (1, "round1"), (2, "sketch-b"), (3, "sketch-b")])
def test_resume_review(picked: Path, monkeypatch: pytest.MonkeyPatch, count: int, winner: str) -> None:
    reviews = _record_reviews(monkeypatch, "codex", [_notes(2), _notes(count)])
    with monkeypatch.context() as patch, pytest.raises(OSError):
        patch.setattr(final, "_publish_cut", _disk_full)
        final.detail(picked, "b", rounds=1)
    root = picked / "final"
    history = root / "rounds.md"
    if count == 3:
        history.unlink()
    reviews.clear()
    assert final.resume(picked) == 0
    assert final.resume(picked) == 0
    assert reviews == [("teach-back", b"video-round1" if winner == "round1" else b"sketch-b-video")]
    assert history.read_text().count(f"| 2 | director | {count} |") == 1
    assert (root / "final.txt").read_text().strip().endswith(f"/{winner}/film/film.mp4")


@pytest.mark.parametrize("number", [1, 2])
@pytest.mark.parametrize("damage", ["missing", "malformed"])
def test_resume_needs_reviews(picked: Path, monkeypatch: pytest.MonkeyPatch, number: int,
                              damage: str) -> None:
    reviews = _record_reviews(monkeypatch, "codex", _notes(2))
    with monkeypatch.context() as patch, pytest.raises(OSError):
        patch.setattr(final, "_publish_cut", _disk_full)
        final.detail(picked, "b")
    path = picked / f"final/round{number}/notes.md"
    if damage == "missing":
        path.unlink()
    else:
        path.write_text("Notes: 2\n\n1. Missing item.")
    before = _snapshot(picked)
    reviews.clear()
    with pytest.raises(SystemExit) as exc:
        final.main(["resume", str(picked)])
    line, = str(exc.value).splitlines()
    assert str(path) in line
    assert not reviews and _snapshot(picked) == before


def test_pending_after_rejection(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reviews = _record_reviews(monkeypatch, "codex", [_notes(n) for n in (1, 2, 3, 3)])
    assert final.detail(picked, "b") == 0
    with monkeypatch.context() as patch, pytest.raises(OSError):
        patch.setattr(final, "_run_writer", _disk_full)
        final.note(picked, "Hold.")
    reviews.clear()
    assert final.resume(picked) == 0
    root = picked / "final"
    assert (root / "round4/previous/film/film.mp4").read_bytes() == b"sketch-b-video"
    assert reviews == [("round5", b"video-round4"), ("round6", b"video-round5"), ("teach-back", b"video-round4")]
    assert not (root / "pending-note.md").exists()
    assert final.resume(picked) == 0
    assert (root / "final.txt").read_text().strip() == str(root / "round4/film/film.mp4")


@pytest.mark.parametrize("stage", ["rendered", "reviewed", "writer"])
def test_resume_between_rounds(picked: Path, monkeypatch: pytest.MonkeyPatch, stage: str) -> None:
    counts = (2, 2, 0) if stage == "rendered" else (3, 2, 2)
    reviews = _record_reviews(monkeypatch, "codex", [_notes(n) for n in counts])
    root = picked / "final"
    write = final.atomic_write_text
    run = final.run_proc

    def stop_after_render(path, text):
        write(path, text)
        if path.name == "rendered.txt":
            raise KeyboardInterrupt

    def stop_in_round_two(*args, **kwargs):
        if kwargs["cwd"].name == "round2":
            if stage == "reviewed" and "Notes: 0" in kwargs["stdin_text"]:
                run(*args, **kwargs)
                raise KeyboardInterrupt
            if stage == "writer" and "Detail round" in kwargs["stdin_text"]:
                raise KeyboardInterrupt
        return run(*args, **kwargs)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        if stage == "rendered":
            patch.setattr(final, "atomic_write_text", stop_after_render)
        else:
            patch.setattr(final, "run_proc", stop_in_round_two)
        final.detail(picked, "b")
    assert final.resume(picked) == 0
    if stage == "rendered":
        assert reviews == [
            ("round1", b"sketch-b-video"), ("round2", b"video-round1"), ("teach-back", b"sketch-b-video"),
        ]
        assert "| 2 | director | 2 | not better (2 notes vs 2) |" in (root / "rounds.md").read_text()
        return
    assert reviews == [
        ("round1", b"sketch-b-video"), ("round2", b"video-round1"),
        ("round3", b"video-round2"), ("teach-back", b"video-round1"),
    ]
    assert (root / "round2/notes.md").read_text() == _notes(2)
    assert "| 3 | director | 2 | not better (2 notes vs 2) |" in (root / "rounds.md").read_text()


def test_resume_review_without_marker_at_cap(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reviews = _record_reviews(monkeypatch, "codex", [_notes(2), _notes(1), _notes(0)])
    root = picked / "final"
    marker = root / "round2/reviewed.txt"
    write = final.atomic_write_text

    def interrupt(path, text):
        if path == marker:
            raise KeyboardInterrupt
        write(path, text)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(final, "atomic_write_text", interrupt)
        final.detail(picked, "b", rounds=1)
    reviews.clear()
    assert final.resume(picked) == 0
    assert reviews == [("teach-back", b"video-round1")]
    assert marker.is_file()
    assert not (root / "round2/rendered.txt").exists()


def test_resume_review_restores_marker_before_writer(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reviews = _record_reviews(monkeypatch, "codex", [_notes(2), _notes(0)])
    with monkeypatch.context() as patch, pytest.raises(OSError):
        patch.setattr(final, "_write_marker", _disk_full)
        final.detail(picked, "b")
    with monkeypatch.context() as patch, pytest.raises(OSError):
        patch.setattr(final, "_run_writer", _disk_full)
        final.resume(picked)
    folder = picked / "final/round1"
    assert (folder / "reviewed.txt").is_file()
    (folder / "notes.md").unlink()
    with pytest.raises(SystemExit, match="round1/notes.md"):
        final.resume(picked)
    assert reviews == [("round1", b"sketch-b-video")]


@pytest.mark.parametrize("when", ["during", "resume", "marker missing", "published", "rejection"])
def test_resume_review_changed_film(picked: Path, monkeypatch: pytest.MonkeyPatch, when: str) -> None:
    root = picked / "final"
    video = (picked / "sketch-b" if when == "rejection" else root / "round1") / "film/film.mp4"
    reviews = _record_reviews(monkeypatch, "codex", [_notes(2), _notes(2 if when == "rejection" else 0)])
    run = final.run_proc

    def replace_film(*args, **kwargs):
        result = run(*args, **kwargs)
        if kwargs["cwd"].name == "round2":
            video.write_bytes(b"replacement")
        return result

    if when == "during":
        monkeypatch.setattr(final, "run_proc", replace_film)
    else:
        if when == "published":
            assert final.detail(picked, "b") == 0
        else:
            with monkeypatch.context() as patch, pytest.raises(OSError):
                patch.setattr(final, "_publish_cut", _disk_full)
                final.detail(picked, "b")
        if when == "marker missing":
            (root / "round2/reviewed.txt").unlink()
        video.write_bytes(b"replacement")
    with pytest.raises(SystemExit) as exc:
        if when == "during":
            final.detail(picked, "b")
        else:
            final.resume(picked)
    line, = str(exc.value).splitlines()
    assert str(video) in line and "review" in line
    assert (root / "final.txt").exists() == (when == "published")
    assert ("teach-back", b"replacement") not in reviews


def test_pending_after_cap(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reviews = _record_reviews(monkeypatch, "codex", [_notes(2), _notes(1), _notes(0)])
    assert final.detail(picked, "b", rounds=1) == 0
    root = picked / "final"
    before = _snapshot(root / "round2")
    with monkeypatch.context() as patch, pytest.raises(OSError):
        patch.setattr(final, "_run_writer", _disk_full)
        final.note(picked, "Hold.")
    assert (root / "round3/his-notes.md").exists()
    assert final.resume(picked) == 0
    assert _snapshot(root / "round2") == before
    assert reviews[-1] == ("teach-back", b"video-round4")
    assert "| 4 | patrik | 1 |" in (root / "rounds.md").read_text()


def test_resume_first_render_without_marker(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reviews = _record_reviews(monkeypatch, "codex", [_notes(2), _notes(0)])
    write = final.atomic_write_text

    def interrupt(path, text):
        if path.name == "rendered.txt":
            raise KeyboardInterrupt
        write(path, text)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(final, "atomic_write_text", interrupt)
        final.detail(picked, "b")
    assert final.resume(picked) == 0
    assert reviews == [
        ("round1", b"sketch-b-video"), ("round2", b"video-round1"), ("teach-back", b"video-round1"),
    ]
    assert (picked / ".failed/round1-1/film/film.mp4").is_file()


def test_resume_review_cap_warning(picked: Path, monkeypatch: pytest.MonkeyPatch,
                                   capsys: pytest.CaptureFixture[str]) -> None:
    _record_reviews(monkeypatch, "codex", [_notes(2), _notes(1)])
    with monkeypatch.context() as patch, pytest.raises(OSError):
        patch.setattr(final, "_record_stop", _disk_full)
        final.detail(picked, "b", rounds=1)
    capsys.readouterr()
    assert final.resume(picked) == 0
    notes = picked / "final/round2/notes.md"
    assert f"resume: reached cap of 1 writer or voice round(s) with 1 note(s) left (see {notes})" in capsys.readouterr().out


def test_note_stops_at_cap_on_tie(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reviews = _record_reviews(monkeypatch, "codex", [_notes(n) for n in (0, 2, 2, 0)])
    assert final.detail(picked, "b") == 0
    assert final.note(picked, "Hold.", rounds=2) == 0
    assert reviews[-1] == ("teach-back", b"video-round2")
    assert "| 4 | director | 2 | not better (2 notes vs 2) |" in (picked / "final/rounds.md").read_text()


def test_citation_exempts_one_rewrite(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reviews = _record_reviews(monkeypatch, "codex", ["Notes: 1\n\n1. [His note] Hold.", _notes(3), _notes(3), _notes(0)])
    assert final.detail(picked, "b", note="Hold.") == 0
    assert reviews[-1] == ("teach-back", b"video-round1")
    assert "| 3 | director | 3 | not better (3 notes vs 3) |" in (picked / "final/rounds.md").read_text()


def test_resume_explicit_default_survives_interrupted_voice(picked, monkeypatch):
    _voice_source(picked)
    _record_reviews(monkeypatch, "codex", [_notes(2), f"Notes: 1\n\n1. {_LIVE}", _notes(0)])

    def render(folder):
        _timed_source(folder, _VERB, _PICTURE)
        return _tagged_render(folder)

    monkeypatch.setattr(final, "tool", _fake_tool(render_fn=render))
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(final, "_review", _interrupt_second_review(final._review))
        final.detail(picked, "b", rounds=1)

    def interrupt_staging(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(final, "_stage_round_dir", interrupt_staging)
        final.resume(picked, rounds=3)
    run = final.run_proc

    def stop(*args, **kwargs):
        if "Kokoro phoneme inventory" in kwargs["stdin_text"]:
            raise KeyboardInterrupt
        return run(*args, **kwargs)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(final, "run_proc", stop)
        final.resume(picked)
    assert final.resume(picked) == 0
    assert words.read_pronunciations(picked / "final/round2/film") == {_LIVE_KEY: "lˈɪv"}


def test_resume_note_cap_includes_citation(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reviews = _record_reviews(monkeypatch, "codex", [
        _notes(1), _notes(0), "Notes: 1\n\n1. [His note] Hold.", _notes(2), _notes(0),
    ])
    assert final.detail(picked, "b") == 0
    write = final.atomic_write_text

    def stop_after_render(path, text):
        write(path, text)
        if path.name == "rendered.txt":
            raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(final, "atomic_write_text", stop_after_render)
        with pytest.raises(KeyboardInterrupt):
            final.note(picked, "Hold.", rounds=2)
        with pytest.raises(KeyboardInterrupt):
            final.resume(picked)
    assert final.resume(picked) == 0
    assert reviews[-3:] == [
        ("round4", b"video-round3"), ("round5", b"video-round4"), ("teach-back", b"video-round4"),
    ]


def _timed_source(source: Path, *lines: str) -> None:
    path = source / "ch1.txt"
    chapter = path.read_text()
    for old, new in zip(("Neither side can trust a count until it hears it back.", "The server picks its own, 5000."), lines):
        chapter = chapter.replace(old, new)
    path.write_text(chapter)
    times = [{"text": story.unmarked(line[2:]), "chapter": 0, "start": i * 3, "end": i * 3 + 2.8}
             for i, line in enumerate(line for line in chapter.splitlines() if line.startswith("S "))]
    keep = source / ".cache/voice"
    keep.mkdir(parents=True, exist_ok=True)
    for text in lines:
        names = [name for name, ps, _ in words.tokens(text) if ps and ps not in ".,!?—"]
        step = 2.2 / len(names)
        raw = [(name, .05 + step * i, step * (i + 1)) for i, name in enumerate(names)]
        np.savez(keep / f"{words.raw_key(text)[:40]}.npz",
                 audio=np.full(round(2.8 * words.RATE), .1, np.float32), tokens=json.dumps(raw))
    # A writer round can inherit kept speech, which takes precedence over raw speech.
    for row in times:
        cached = words.cached_tokens(row["text"], keep)
        if cached is not None:
            row["end"] = row["start"] + len(cached[0]) / words.RATE
    (source / "film.json").write_text(json.dumps({"sentences": times}))


def _voice_source(picked: Path) -> Path:
    source = picked / "sketch-b/film"
    _timed_source(source, _VERB, _PICTURE)
    _seed_local_speech_cache(source)
    audio, tokens = words.read_local_cache(words.local_cache_path(source / words.LOCAL_CACHE, _RAW), _RAW)
    words.local_cache_path(source / words.LOCAL_CACHE, _RAW).unlink()
    np.savez(source / ".cache/voice" / f"{words.raw_key(_RAW)[:40]}.npz", audio=audio, tokens=json.dumps(tokens))
    return source


_RAW = "Now it owes the client an answer."
_VERB = "Where the objects your code creates all live."
_PICTURE = "Your photo still waits."
_LIVE = "[GLOSSARY misspoken] 00:07-00:08 — `live` rhymes with five."
_PHOTO = "[GLOSSARY misspoken] 00:15.35 — `photo` comes out as foat."
_LIVE_KEY = words.Occurrence(1, 3, _VERB, _VERB.index("live"), "live")
_PHOTO_KEY = words.Occurrence(1, 6, _PICTURE, _PICTURE.index("photo"), "photo")


def test_misspoken_only_renders_without_writer(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _voice_source(picked)
    notes = f"Notes: 2\n\n1. {_LIVE}\n2. {_PHOTO}\n"
    reviews = _record_reviews(monkeypatch, "codex", [notes, _notes(0)])

    def render(folder):
        assert words.local_text(_VERB, folder / ".cache/voice", position=(1, 3)).endswith("[live](/lˈɪv/).")
        assert words.local_text(_PICTURE, folder / ".cache/voice", position=(1, 6)) == "Your [photo](/fˈOtˌO/) still waits."
        assert words.load_cached_speech("Two jobs, one trip.", ("Two", "jobs", "one", "trip"), folder / ".cache/voice")
        return _tagged_render(folder)

    monkeypatch.setattr(final, "tool", _fake_tool(lambda _: (1, "lint finding"), render))
    monkeypatch.setattr(final, "_run_writer", lambda *a, **k: pytest.fail("unexpected writer"))
    assert final.detail(picked, "b") == 0
    cut = picked / "final/round1/film"
    assert (cut / "ch1.txt").read_bytes() == (source / "ch1.txt").read_bytes()
    assert words.load_cached_speech(_RAW, story.split_words(_RAW), cut / ".cache/voice")
    assert not (source / words.PRONUNCIATIONS).exists()
    assert words.read_pronunciations(cut) == {_LIVE_KEY: "lˈɪv", _PHOTO_KEY: "fˈOtˌO"}
    assert reviews == [("round1", b"sketch-b-video"), ("round2", b"video-round1"), ("teach-back", b"video-round1")]
    assert (cut.parent / "rendered.txt").is_file()
    assert (cut.parent / "notes.md").read_text() == notes


def test_misspoken_mixed_filters_writer_and_keeps_count(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _voice_source(picked)
    monkeypatch.setattr(final, "_locate", lambda *a: pytest.fail("unexpected voice lookup"))
    notes = f"Notes: 2\n\n1. {_LIVE}\n2. [Premise] Show the count.\n"
    reviews = _record_reviews(monkeypatch, "codex", [notes, _notes(1), _notes(0)])
    run = final.run_proc
    prompts = []

    def record(*args, **kwargs):
        assert "Kokoro phoneme inventory" not in kwargs["stdin_text"]
        result = run(*args, **kwargs)
        if "Detail round" in kwargs["stdin_text"]:
            prompts.append(kwargs["stdin_text"])
            _timed_source(kwargs["cwd"] / "film", _PICTURE, _VERB)
        return result

    monkeypatch.setattr(final, "run_proc", record)
    assert final.detail(picked, "b") == 0
    assert len(prompts) == 2 and notes.strip() in prompts[0]
    assert reviews[-1] == ("teach-back", b"video-round2")
    for number in [1, 2]:
        cut = picked / f"final/round{number}/film"
        assert _VERB in (cut / "ch1.txt").read_text()
        assert not words.read_pronunciations(cut)
    assert (picked / "final/round1/notes.md").read_text() == notes


@pytest.mark.parametrize("interrupt", [False, True, "sheet"])
def test_misspoken_round_counts_toward_cap(picked: Path, monkeypatch: pytest.MonkeyPatch, interrupt: bool | str) -> None:
    _voice_source(picked)
    reviews = _record_reviews(monkeypatch, "codex", [f"Notes: 2\n\n1. {_LIVE}\n2. {_PHOTO}", _notes(1), _notes(0)])
    if interrupt:
        with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
            if interrupt == "sheet":
                def stop(*args):
                    raise KeyboardInterrupt
                patch.setattr(final, "make_sheet", stop)
            else:
                patch.setattr(final, "_review", _interrupt_second_review(final._review))
            final.detail(picked, "b", rounds=1)
        assert final.resume(picked) == 0
    else:
        assert final.detail(picked, "b", rounds=1) == 0
    assert reviews[-1] == ("teach-back", b"video-round1")
    assert (picked / "final/round2/notes.md").read_text() == _notes(1)
    assert not (picked / "final/round2/rendered.txt").exists()
    assert words.read_pronunciations(picked / "final/round1/film")[_LIVE_KEY] == "lˈɪv"


def _interrupt_second_review(review):
    def interrupted(folder, *args):
        if folder.name == "round2":
            raise KeyboardInterrupt
        return review(folder, *args)
    return interrupted


def test_misspoken_render_failure_resume_and_tie(picked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _voice_source(picked)
    reviews = _record_reviews(monkeypatch, "codex", [f"Notes: 1\n\n1. {_LIVE}", f"Notes: 1\n\n1. {_PHOTO}"])
    monkeypatch.setattr(final, "_run_writer", lambda *a, **k: pytest.fail("unexpected writer"))
    write = final.write

    def no_repair(family, prompt, *args, **kwargs):
        assert "refusals or findings (verbatim)" not in prompt
        return write(family, prompt, *args, **kwargs)

    monkeypatch.setattr(final, "write", no_repair)
    with monkeypatch.context() as patch, pytest.raises(SystemExit) as failure:
        patch.setattr(final, "tool", _fake_tool(render_fn=lambda _: (2, "details\nbroken render")))
        final.detail(picked, "b")
    line, = str(failure.value).splitlines()
    assert "round 1 render" in line and "broken render" in line
    root = picked / "final"
    assert (root / "round1/reviewed.txt").is_file() and not (root / "round1/rendered.txt").exists()
    assert final.resume(picked) == 0
    assert reviews == [("round1", b"sketch-b-video"), ("round2", b"video-round1"), ("teach-back", b"sketch-b-video")]
    assert "not better (1 notes vs 1)" in (root / "rounds.md").read_text()
    assert (root / "final.txt").read_text().strip() == str(source / "film.mp4")


@pytest.mark.parametrize("readings", [{}, {_LIVE_KEY: "lˈɪv"}])
def test_voice_repair_restores_both_caches(picked, monkeypatch, readings):
    source = _voice_source(picked)
    if readings:
        (source / words.PRONUNCIATIONS).write_text(words.format_pronunciations(readings))
    notes = _notes(1)
    _record_reviews(monkeypatch, "codex", [notes, _notes(0)])
    visits = []

    def lint(folder):
        visits.append(folder)
        assert words.read_pronunciations(folder) == readings
        assert words.load_cached_speech(_RAW, story.split_words(_RAW), folder / ".cache/voice")
        text = "Two jobs, one trip."
        assert words.load_cached_speech(text, story.split_words(text), folder / ".cache/voice")
        return (2, "repair diagram") if len(visits) == 1 else (0, "")

    monkeypatch.setattr(final, "tool", _fake_tool(lint, _tagged_render))
    assert final.detail(picked, "b") == 0
    assert len(visits) == 2 and visits[0] != source


def test_voice_failed_first_render_remembers_cap(picked, monkeypatch, capsys):
    _voice_source(picked)
    _record_reviews(monkeypatch, "codex", [f"Notes: 2\n\n1. {_LIVE}\n2. {_PHOTO}", _notes(1), _notes(0)])
    with monkeypatch.context() as patch, pytest.raises(SystemExit, match="offline"):
        patch.setattr(final, "tool", _fake_tool(render_fn=lambda _: (2, "offline")))
        final.detail(picked, "b", rounds=1)
    run = final.run_proc

    def retry(argv, timeout, **kwargs):
        assert kwargs["log_path"] is not None, "retried a completed pronunciation request"
        return run(argv, timeout, **kwargs)

    monkeypatch.setattr(final, "run_proc", retry)
    assert final.resume(picked) == 0
    assert "cap of 1 writer or voice round(s)" in capsys.readouterr().out
    assert not (picked / "final/round2/rendered.txt").exists()
    assert words.read_pronunciations(picked / "final/round1/film")[_LIVE_KEY] == "lˈɪv"


@pytest.mark.parametrize("reply", ["ɹˈid", "ɹˈɛd☃", "not sure", "", "ˈ", "ː", "ɹˈɛd\nOK", "ɹˈɛd\t"])
def test_voice_invalid_or_unchanged_goes_to_writer(picked, monkeypatch, reply):
    source = picked / "sketch-b/film"
    _timed_source(source, "Read that yesterday?")
    item = "[GLOSSARY misspoken] 00:06-00:08 `Read` rhymes with seed despite the past tense."
    calls = []

    def answer(argv, timeout, *, cwd, stdin_text, log_path):
        calls.append(argv[0])
        assert argv == final._claude_cmd(argv[2], cwd) and stdin_text is None
        assert all(part in argv[2] for part in ["Read that yesterday?", "Word: Read", "ɹˈid", item, words.INVENTORY])
        return 0, reply + "\n", "", False

    monkeypatch.setattr(final, "run_proc", answer)
    assert final._route_notes([item], source, final.FAMILIES["claude"], picked) == ([item], {})
    assert calls == ["claude"]


def test_voice_only_exact_timed_tokens(picked, monkeypatch):
    source = picked / "sketch-b/film"
    _timed_source(source, "The US server sends us the reply.", "JavaScript runs here.")
    _seed_local_speech_cache(source)
    (source / "ch1-old.txt").write_text("S Never spoken.")
    rejected = [
        "00:07 An odd pause after “server”.", "00:07 A cut-off sentence.", "`US` sounds wrong.",
        "00:15 `US` sounds wrong.", "00:07 `Us` sounds wrong.", "00:07 `Never` sounds wrong.",
        "00:07 `US` and `us` sound wrong.", "00:17-00:16 `JavaScript` sounds wrong.",
    ]
    rejected = [f"[GLOSSARY misspoken] {item}" for item in rejected]
    targets = {"US": "jˈuˈɛs", "JavaScript": "ʤˈævəskɹˌɪpt", "three-way": "θɹˌiwˈA"}
    accepted = [f"[GLOSSARY misspoken] 00:{t} `{word}` has the wrong stress."
                for t, word in zip(("06.4", "15", "10.1"), targets)]
    calls = []

    def answer(argv, timeout, *, cwd, stdin_text, log_path):
        assert argv == final._gemini_cmd(argv[2], cwd) and stdin_text is None
        word = argv[2].split("Word: ")[1].splitlines()[0]
        calls.append(word)
        return 0, targets[word], "", False

    monkeypatch.setattr(final, "run_proc", answer)
    for item in rejected:
        review = accepted + [item]
        assert final._route_notes(review, source, final.FAMILIES["gemini"], picked) == (review, {})
    assert not calls
    # Switching engines can leave perfectly usable local timings on disk.
    (source / "voice.txt").write_text("elevenlabs\n")
    assert final._route_notes(accepted, source, final.FAMILIES["gemini"], picked) == (accepted, {})
    assert not calls
    (source / "voice.txt").unlink()
    remaining, fixes = final._route_notes(accepted + accepted, source, final.FAMILIES["gemini"], picked)
    assert not remaining
    assert calls == list(targets)
    assert {key.word: ps for key, ps in fixes.items()} == targets
    (source / words.PRONUNCIATIONS).write_text(words.format_pronunciations(fixes))
    assert words.local_text("The US server sends us the reply.", source / ".cache/voice", position=(1, 3)) == (
        "The [US](/jˈuˈɛs/) server sends us the reply."
    )


@pytest.mark.parametrize("text,word,time,expected", [
    ("Use live_data to go live.", "live", "06.5-00:08.1", None),
    ("Use data_live to go live.", "live", "06.5-00:08.1", None),
    ("Use live_data to go live.", "live", "08.1", "lˈɪv"),
    ("One Node.js server runs.", "Node", "06.7", None),
    ("Send photo.png now.", "photo", "07", None),
    ("The cache's size grows.", "cache", "06.7", None),
    ("The photo’s size grows.", "photo", "06.7", None),
    ("I read the read-only file yesterday.", "read", "07.2", None),
    ("The file photo.png contains a photo.", "photo", "06.8", None),
    ("Now pay $5 for it.", "5", "07", None),
    ("We save 5% today.", "5%", "07.2", None),
    ("We use 10 Hz today.", "Hz", "07.5", None),
    ("We use 10Hz today.", "10Hz", "07.2", None),
    ("We live here.", "live", "06.2", None),
    ("Pay $5 now.", "Pay", "06.2", None),
    ("We save 5% today.", "save", "06.7", None),
    ("I read the read-only file yesterday.", "read", "06.4-00:07.3:", None),
    ("Watch us live—live from the studio.", "live", "07.05:", "lˌIv"),
    ("Your photo still waits.", "photo", "06.70-00:07.00:", "fˈOTˌO"),
])
def test_voice_timed_token(picked, monkeypatch, text, word, time, expected):
    source = picked / "sketch-b/film"
    _timed_source(source, text)
    assert final._narration(source)
    item = f"[GLOSSARY misspoken] 00:{time} `{word}` sounds wrong."
    if expected is not None:
        if word == "photo":
            # The flap in the current fˈOTO is also spelled ɾ.
            monkeypatch.setattr(final, "run_proc", lambda *a, **k: (0, "fˈOɾO", "", False))
            assert final._route_notes([item], source, final.FAMILIES["gpt"], picked / "noop") == ([item], {})
        reply = "fˈOɾˌO" if word == "photo" else expected
        monkeypatch.setattr(final, "run_proc", lambda *a, **k: (0, reply, "", False))
        key = words.Occurrence(1, 3, text, text.rindex(word), word)
        assert final._route_notes([item], source, final.FAMILIES["gpt"], picked) == ([], {key: expected})
        (source / ".cache/voice" / f"{words.raw_key(text)[:40]}.npz").unlink()
    assert final._route_notes([item], source, final.FAMILIES["gpt"], picked) == ([item], {})


def test_voice_uses_word_times_and_current_reading(picked, monkeypatch):
    from film import make

    source = picked / "sketch-b/film"
    text = "We live near a live broadcast."
    _timed_source(source, text, text)
    _seed_local_speech_cache(source)
    key = words.Occurrence(1, 3, text, text.rindex("live"), "live")
    item = "[GLOSSARY misspoken] 00:07.12-00:07.20 `live` sounds wrong."
    ambiguous = "[GLOSSARY misspoken] 00:06-00:08 `live` sounds wrong."
    calls = []

    def answer(argv, timeout, *, cwd, stdin_text, log_path):
        calls.append(stdin_text)
        assert f"Character offset (zero-based): {key.offset}" in stdin_text
        return 0, "lˈaɪv", "", False

    monkeypatch.setattr(final, "run_proc", answer)
    for interval in ["00:06-00:08", "00:06.35-00:07.15:", "00:06.35-00:77", "00:06.35-00:07.15x",
                     "00:06.35-00:07.15.3", "00:06.35-invalid", "00:06.35--00:07.15"]:
        note = ambiguous.replace("00:06-00:08", interval)
        assert final._route_notes([note], source, final.FAMILIES["gpt"], picked) == ([note], {})
    assert not calls
    remaining, fixes = final._route_notes([item], source, final.FAMILIES["gpt"], picked)
    assert not remaining and fixes == {key: "lˈaɪv"}
    (source / words.PRONUNCIATIONS).write_text(words.format_pronunciations(fixes))
    _, chapters, _ = make.from_disk(make.folder_of(source), compile_drawings=False)
    speaker = make.Speaker(make.folder_of(source))
    pairs = speaker.pairs(chapters[1][0])
    assert speaker.cached(*pairs[2]) is None and speaker.cached(*pairs[5]) is not None
    requests = []

    def ask(marked):
        requests.append(marked)
        return np.full(words.RATE * 2, .1, np.float32), [(w, i * .25, i * .25 + .2) for i, w in enumerate(story.split_words(text))]

    monkeypatch.setattr(words, "_ask", ask)

    async def queued():
        film = make.Film(source, keep_speech=True)
        try:
            corrected, plain = (film.say(1, *pairs[i]) for i in (2, 5))
            assert corrected is not plain
            await asyncio.gather(corrected, plain)
        finally:
            for task in film.voices:
                task.cancel()

    asyncio.run(queued())
    assert requests == ["We live near a [live](/lˈaɪv/) broadcast."]
    # A new cache alone does not change the cut under review.
    assert final._route_notes([item], source, final.FAMILIES["gpt"], picked / "stale") == ([item], {})
    assert len(calls) == 1
    manifest = source / "film.json"
    data = json.loads(manifest.read_text())
    data["sentences"][2]["end"] = 8.0
    manifest.write_text(json.dumps(data))
    assert final._route_notes([item], source, final.FAMILIES["gpt"], picked / "again") == ([item], {})
    assert len(calls) == 2 and "Current phonemes: lˈaɪv" in calls[1]

    _check_staged_speech(source, speaker)

    # Redo streams a retained line before parsing. Only its correction is cached.
    words.local_cache_path(source / words.LOCAL_CACHE, text).unlink()
    (source / ".cache/voice" / f"{words.raw_key(text)[:40]}.npz").unlink()

    async def redo():
        film = make.Film(source)
        try:
            film.line(1, "S " + text)
            await film.say(1, *pairs[2])
            await asyncio.gather(*film.said.values())
        finally:
            for task in film.voices:
                task.cancel()

    asyncio.run(redo())
    assert len(requests) == 1


def _check_staged_speech(source, speaker):
    from dataclasses import replace
    from film import make, spill

    folder = make.folder_of(source)
    plan, chapters, _ = make.from_disk(folder)
    chapter = chapters[1][0]
    # The same sentence at the same index in a different chapter stays plain.
    other = speaker.pairs(replace(chapter, n=2))[2]
    assert speaker.cached(*other).seconds == pytest.approx(1.6)
    _, timeline, _, _ = make.staged(source, voices=True)[0]
    seen = spill.stage_chapter_in_memory(folder, plan, chapter, make.cast.look(plan),
                                         words.LOCAL, make.folder_floor(source))
    for staged in (timeline, seen.tl):
        start, end = staged.sentences[2]
        assert end - start == pytest.approx(2.0)


def test_voice_rejects_changed_neighbor_and_preserves_plural(picked, monkeypatch):
    source = picked / "sketch-b/film"
    _timed_source(source, "The photo is here.", "The GPUs run.")
    photo = "[GLOSSARY misspoken] 00:07 `photo` sounds wrong."
    plural = "[GLOSSARY misspoken] 00:16 `GPUs` has the wrong stress."
    answers = iter(["ʤˈipˈijˈuz", "ˈOtˌO"])
    monkeypatch.setattr(final, "run_proc", lambda *a, **k: (0, next(answers), "", False))
    # The proposed vowel onset would also turn "The" from ðə into ði.
    review = [plural, photo]
    assert final._route_notes(review, source, final.FAMILIES["gpt"], picked) == (review, {})
    remaining, fixes = final._route_notes([plural], source, final.FAMILIES["gpt"], picked)
    assert not remaining
    assert fixes == {words.Occurrence(1, 6, "The GPUs run.", 4, "GPUs"): "ʤˈipˈijˈuz"}

    # A changed neighbor is safe when both words were explicitly corrected.
    line = "The SQL query runs."
    _copy_tcp_fixture(source)
    _timed_source(source, line)
    notes = ["[GLOSSARY misspoken] 00:06.8 `SQL` sounded like sequel.",
             "[GLOSSARY misspoken] 00:06.2 `The` needs the vowel in thee."]
    answers = iter(["ˌɛskjˌuˈɛl", "ði"])
    for order in (notes, notes[::-1]):
        remaining, fixes = final._route_notes(order, source, final.FAMILIES["gpt"], picked)
        assert not remaining
        assert words.marked_line(line, (1, 3), fixes) == "[The](/ði/) [SQL](/ˌɛskjˌuˈɛl/) query runs."


def test_voice_manifest_must_match_planned_chapters(picked):
    source = picked / "sketch-b/film"
    _timed_source(source, _VERB)
    (source / "ch1-old.txt").write_text((source / "ch1.txt").read_text())
    assert final._narration(source)
    path = source / "ch1.txt"
    path.write_text(path.read_text().replace("the count its bytes start from", "where the bytes live"))
    assert _VERB in path.read_text()
    assert not final._narration(source)
    path.write_text((source / "ch1-old.txt").read_text())
    manifest = source / "film.json"
    data = json.loads(manifest.read_text())
    data["sentences"][2]["chapter"] = 1
    manifest.write_text(json.dumps(data))
    assert not final._narration(source)
    assert final._route_notes([_LIVE], source, final.FAMILIES["gpt"], picked) == ([_LIVE], {})


class TestRoundInputs:
    def test_writer_overrides_only_its_own_occurrence(self, picked, monkeypatch):
        source = _voice_source(picked)
        old = {_LIVE_KEY: "lˈɪv", _PHOTO_KEY: "fˈOTO"}
        (source / words.PRONUNCIATIONS).write_text(words.format_pronunciations(old))
        _record_reviews(monkeypatch, "codex", [_notes(0), _notes(0)])
        assert final.detail(picked, "b") == 0
        run = final.run_proc

        def writer(*args, **kwargs):
            result = run(*args, **kwargs)
            if "rewrite from Patrik's note" in kwargs["stdin_text"]:
                film = kwargs["cwd"] / "film"
                _timed_source(film, _VERB, _PICTURE)
                (film / words.PRONUNCIATIONS).write_text(words.format_pronunciations({_PHOTO_KEY: "fˈOtˌO"}))
            return result

        monkeypatch.setattr(final, "run_proc", writer)
        assert final.note(picked, "Fix the pronunciation of photo.") == 0
        cut = picked / "final/round2/film"
        assert words.read_pronunciations(cut) == {_LIVE_KEY: "lˈɪv", _PHOTO_KEY: "fˈOtˌO"}
        assert words.read_pronunciations(source) == old
        assert words.load_cached_speech(_RAW, story.split_words(_RAW), cut / ".cache/voice")

    def test_voice_round_replaces_the_copied_reading(self, picked, monkeypatch):
        source = _voice_source(picked)
        old = {_LIVE_KEY: "lˌIv"}
        (source / words.PRONUNCIATIONS).write_text(words.format_pronunciations(old))
        marked = words.marked_line(_VERB, (1, 3), old)
        cache = source / words.LOCAL_CACHE
        audio, tokens = words.read_local_cache(words.local_cache_path(cache, _VERB), _VERB)
        words._write_local_cache(words.local_cache_path(cache, marked), marked, audio, tokens)
        _record_reviews(monkeypatch, "codex", [f"Notes: 1\n\n1. {_LIVE}", _notes(0)])
        assert final.detail(picked, "b") == 0
        assert words.read_pronunciations(picked / "final/round1/film") == {_LIVE_KEY: "lˈɪv"}

    def test_voice_round_keeps_refused_chapter_loadable(self, picked, monkeypatch):
        from film import folder, make

        source = _voice_source(picked)
        chapter = source / "ch1.txt"
        chapter.write_text(chapter.read_text().replace("> server.listening\n", ""))
        folder.write_refused(source, {1: folder.RefusedChapter(1, "refused_attempt", None, ())})
        _record_reviews(monkeypatch, "codex", [f"Notes: 1\n\n1. {_LIVE}", _notes(0)])
        assert final.detail(picked, "b") == 0
        cut = picked / "final/round1/film"
        assert words.read_pronunciations(cut) == {_LIVE_KEY: "lˈɪv"}
        make.from_disk(make.folder_of(cut), compile_drawings=False)


def test_ensure_premise_and_spines_respect_families_and_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`--families gemini` never calls Claude for premise/spines; multi-family runs fall back on FamilyFailed."""
    calls: list[tuple[str, str]] = []

    def fake_write(family: final.Family, prompt: str, folder: Path, *, video: Path | None = None) -> None:
        del prompt, video
        calls.append((family.name, folder.name))
        if family.name == "claude":
            raise final.FamilyFailed("claude", "quota exceeded")
        if folder.name == "premise-work":
            (folder / "takeaway.txt").write_text("One crisp takeaway.\n", encoding="utf-8")
        elif folder.name == "spines-work":
            (folder / "spines.md").write_text(
                "## Chosen\n\na: First spine.\nb: Second spine.\nc: Third spine.\n",
                encoding="utf-8",
            )

    monkeypatch.setattr(final, "write", fake_write)

    # 1. Single family (`gemini`): Claude is never called.
    dir_gem = tmp_path / "gem"
    dir_gem.mkdir()
    card = final.ensure_premise(dir_gem, "MVCC visibility", "engineers", 2.0, families=("gemini",))
    assert card.takeaway == "One crisp takeaway."
    spines = final.ensure_spines(dir_gem, "Subject: MVCC", families=("gemini",))
    assert set(spines) == {"a", "b", "c"}
    assert calls == [("gemini", "premise-work"), ("gemini", "spines-work")]

    # 2. Multi-family with Claude failing: falls back cleanly to Gemini.
    calls.clear()
    dir_fb = tmp_path / "fallback"
    dir_fb.mkdir()
    card2 = final.ensure_premise(dir_fb, "MVCC visibility", "engineers", 2.0, families=("gemini", "claude", "gpt"))
    assert card2.takeaway == "One crisp takeaway."
    spines2 = final.ensure_spines(dir_fb, "Subject: MVCC", families=("gemini", "claude", "gpt"))
    assert set(spines2) == {"a", "b", "c"}
    assert calls == [
        ("claude", "premise-work"),
        ("gemini", "premise-work"),
        ("claude", "spines-work"),
        ("gemini", "spines-work"),
    ]
