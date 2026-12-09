"""Tests for visually-explain/taste.toml, film/taste.py, script/taste, TASTE.md, and DESIGN.md."""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from film import cast, figure, folder, make, story, taste, writers
from test_story import HASH_PLAN

ROOT: Path = Path(__file__).resolve().parent.parent
TASTE_TOML: Path = ROOT / "taste.toml"
TASTE_MD: Path = ROOT / "TASTE.md"
DESIGN_MD: Path = ROOT / "DESIGN.md"
TASTE_SCRIPT: Path = ROOT / "script" / "taste"

# Every numbered rule of the eight principles in taste-v7.md (excluding Open lines).
TASTE_V7_RULE_IDS: tuple[str, ...] = (
    # 1. Lead the eye
    "1.1", "1.2", "1.3", "1.4", "1.5", "1.6", "1.7", "1.8",
    # 2. Words and picture stay in sync
    "2.1", "2.2", "2.3", "2.4", "2.5",
    # 3. A person is talking to you
    "3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "3.8",
    # 4. Let it breathe
    "4.1", "4.2", "4.3", "4.4",
    # 5. The picture is the explanation
    "5.1", "5.2", "5.3", "5.4", "5.5", "5.6", "5.7",
    # 6. Real and concrete, in the order a mind needs
    "6.1", "6.2", "6.3", "6.4", "6.5", "6.6", "6.7", "6.8", "6.9",
    # 7. Everything on screen means something
    "7.1", "7.2", "7.3", "7.4", "7.5", "7.6", "7.7", "7.8", "7.9",
    # 8. It looks made, and your films look like one set
    "8.1", "8.2", "8.3", "8.4", "8.5", "8.6",
)

SIMPLE_FIGURE_SVG: str = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">'
    '<rect id="box" x="100" y="100" width="300" height="200" fill="accent2" stroke="ink" stroke-width="5"/>'
    "</svg>"
)

_DUMMY_TIMING: writers.Timing = {"first_text": 0.0, "first_line": 0.0, "done": 0.01, "tokens": 10}


class _Captured(BaseException):
    """Stop after capturing the assembled prompt sent to a writer."""


def _figure_plan() -> story.Plan:
    base = story.Plan(
        title="Figure taste test",
        rule="One box with an arrow.",
        example="One box.",
        look="night | plain",
        cast={},
        code={},
        heads=(story.Head(1, "Show the box.", (), "box", "box"),),
    )
    fig = figure.parse("diag", "a diagram", SIMPLE_FIGURE_SVG, cast.look(base))
    return story.Plan(
        title=base.title,
        rule=base.rule,
        example=base.example,
        look=base.look,
        cast={},
        code={},
        heads=base.heads,
        figures={"diag": fig},
    )


def _capture_sent_prompts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> dict[taste.PromptName, str]:
    """Capture the exact prompt sent by each of the four writer code paths."""
    sent: dict[taste.PromptName, str] = {}
    plan = story.parse_plan(HASH_PLAN, 1)

    def fake_write(prompt: str, *args: object, **kwargs: object) -> tuple[object, str]:
        what = args[2] if len(args) > 2 else kwargs.get("what")
        if what == "plan":
            sent["plan"] = prompt
        else:
            sent["chapter"] = prompt
        return (None, "")

    monkeypatch.setattr(writers, "write", fake_write)
    writers.plan("How does a hash table handle collisions?", 1)
    writers.chapter(plan, 1, request="How does a hash table handle collisions?")

    def fake_draw_ask(prompt: str, model: str = "sonnet") -> tuple[str, writers.Timing]:
        sent["drawing"] = prompt
        return "ok", _DUMMY_TIMING

    monkeypatch.setattr(writers, "ask_timed", fake_draw_ask)
    monkeypatch.setattr(folder.Folder, "drawing", lambda self, text, m, **kw: None)
    asyncio.run(make.drawing(folder.Folder(tmp_path / "draw"), plan.cast["tag"], plan))

    def fake_fig_ask(prompt: str, model: str = "sonnet") -> tuple[str, writers.Timing]:
        sent["figure"] = prompt
        raise _Captured()

    monkeypatch.setattr(writers, "ask_timed", fake_fig_ask)
    with pytest.raises(_Captured):
        make.grow(
            _figure_plan(),
            1,
            "B Add arrow.\nS Draw the arrow.\n> diag.draw arrow @arrow\n",
            {"diag": {"arrow": "line"}},
        )

    assert set(sent) == set(taste.PROMPT_HOMES)
    return sent


def test_every_rule_id_from_taste_v7_is_in_taste_toml_once() -> None:
    """Every numbered rule of the eight principles in taste-v7.md appears in taste.toml exactly once."""
    rules = taste.load(TASTE_TOML)
    ids = [r.id for r in rules]
    assert len(ids) == len(set(ids)), "duplicate rule ids in taste.toml"
    assert set(ids) == set(TASTE_V7_RULE_IDS)
    assert len(ids) == len(TASTE_V7_RULE_IDS)


def test_each_prompt_sent_contains_its_rules_and_no_other(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Each writer prompt contains every rule homed in it (in file order) and no rule homed elsewhere."""
    rules = taste.load(TASTE_TOML)
    sent = _capture_sent_prompts(monkeypatch, tmp_path)

    for prompt_name in taste.PROMPT_HOMES:
        prompt_text = sent[prompt_name]
        assert taste.PLACEHOLDER not in prompt_text
        assert "{" not in prompt_text

        positions: list[int] = []
        for rule in rules:
            mine = rule.say_for(prompt_name)
            if mine is not None:
                assert mine in prompt_text, f"{prompt_name} prompt missing rule {rule.id}"
                positions.append(prompt_text.index(mine))
            else:
                for other_prompt, other_say in rule.say:
                    assert other_say not in prompt_text, (
                        f"{prompt_name} prompt unexpectedly contains rule {rule.id} ({other_prompt})"
                    )
        assert positions == sorted(positions), f"{prompt_name} rules not in taste.toml file order"


def test_changing_one_say_in_temp_copy_changes_prompt_sent(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Editing one rule's `say` in a temp copy of taste.toml updates the sent prompt immediately."""
    tmp_copy = tmp_path / "taste.toml"
    original_toml = TASTE_TOML.read_text(encoding="utf-8")
    tmp_copy.write_text(original_toml, encoding="utf-8")
    monkeypatch.setattr(taste, "TASTE_FILE", tmp_copy)

    before = _capture_sent_prompts(monkeypatch, tmp_path / "run1")

    rule_14 = next(r for r in taste.load(tmp_copy) if r.id == "1.4")
    old_14 = rule_14.say_for("plan")
    assert old_14 is not None
    new_14 = "Sentinel plan rule 1.4: focus first even when a window has more rows."
    assert old_14 in original_toml
    updated_toml = original_toml.replace(old_14, new_14, 1)
    tmp_copy.write_text(updated_toml, encoding="utf-8")

    after = _capture_sent_prompts(monkeypatch, tmp_path / "run2")
    assert new_14 in after["plan"] and old_14 not in after["plan"]
    assert after["plan"] != before["plan"]
    assert after["chapter"] == before["chapter"]
    assert after["drawing"] == before["drawing"]
    assert after["figure"] == before["figure"]

    # Second change in the same process also takes effect (no cross-call cache)
    rule_57 = next(r for r in taste.load(tmp_copy) if r.id == "5.7")
    old_57_draw = rule_57.say_for("drawing")
    assert old_57_draw is not None
    new_57_draw = "Sentinel drawing rule 5.7: draw plain boxes and straight arrows."
    tmp_copy.write_text(updated_toml.replace(old_57_draw, new_57_draw, 1), encoding="utf-8")

    after2 = _capture_sent_prompts(monkeypatch, tmp_path / "run3")
    assert new_57_draw in after2["drawing"] and old_57_draw not in after2["drawing"]
    assert after2["plan"] == after["plan"]


def test_prompts_on_disk_have_no_say_and_exactly_one_placeholder(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """No prompt file on disk contains any rule's `say` or `{taste}` twice; missing placeholder fails."""
    rules = taste.load(TASTE_TOML)
    all_says: list[tuple[str, str]] = [(r.id, text) for r in rules for _, text in r.say]
    assert all_says

    for prompt_name in taste.PROMPT_HOMES:
        disk = (writers.PROMPTS / f"{prompt_name}.md").read_text(encoding="utf-8")
        assert disk.count(taste.PLACEHOLDER) == 1, f"{prompt_name}.md must have {taste.PLACEHOLDER} once"
        for rid, text in all_says:
            assert text not in disk, f"{prompt_name}.md on disk contains rule {rid}'s say"

    # Missing or duplicated placeholder fails directly
    with pytest.raises(taste.TasteError, match="once"):
        taste.fill_prompt("No placeholder here.", "plan")
    with pytest.raises(taste.TasteError, match="once"):
        taste.fill_prompt(f"{taste.PLACEHOLDER}\n{taste.PLACEHOLDER}", "plan")

    # Missing placeholder in any prompt directory fails through the real writer loaders
    bad_prompts = tmp_path / "bad_prompts"
    bad_prompts.mkdir()
    for p in writers.PROMPTS.glob("*.md"):
        (bad_prompts / p.name).write_text(
            p.read_text(encoding="utf-8").replace(taste.PLACEHOLDER, ""),
            encoding="utf-8",
        )
    monkeypatch.setattr(writers, "PROMPTS", bad_prompts)
    plan = story.parse_plan(HASH_PLAN, 1)

    with pytest.raises(taste.TasteError, match="plan"):
        writers.plan("How does a hash table work?", 1)
    with pytest.raises(taste.TasteError, match="chapter"):
        writers.chapter(plan, 1, request="How does a hash table work?")
    with pytest.raises(taste.TasteError, match="drawing"):
        asyncio.run(make.drawing(folder.Folder(tmp_path / "bad_draw"), plan.cast["tag"], plan))
    with pytest.raises(taste.TasteError, match="figure"):
        make.grow(
            _figure_plan(),
            1,
            "B Add arrow.\nS Draw the arrow.\n> diag.draw arrow @arrow\n",
            {"diag": {"arrow": "line"}},
        )


def test_taste_md_and_design_table_match_script(tmp_path: Path) -> None:
    """TASTE.md and DESIGN.md's table match what script/taste writes, and --check catches drift."""
    res = subprocess.run(
        [sys.executable, str(TASTE_SCRIPT), "--check"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"script/taste --check failed:\n{res.stdout}{res.stderr}"

    taste_out = tmp_path / "TASTE.md"
    design_copy = tmp_path / "DESIGN.md"
    shutil.copyfile(DESIGN_MD, design_copy)

    # Missing TASTE.md -> exit 1
    missing = subprocess.run(
        [
            sys.executable, str(TASTE_SCRIPT), "--check",
            "--taste-out", str(taste_out), "--design", str(design_copy),
        ],
        capture_output=True,
        text=True,
    )
    assert missing.returncode == 1

    # Write both and check determinism
    write1 = subprocess.run(
        [
            sys.executable, str(TASTE_SCRIPT),
            "--taste-out", str(taste_out), "--design", str(design_copy),
        ],
        capture_output=True,
        text=True,
    )
    assert write1.returncode == 0, write1.stderr
    assert taste_out.read_text(encoding="utf-8") == TASTE_MD.read_text(encoding="utf-8")
    assert design_copy.read_text(encoding="utf-8") == DESIGN_MD.read_text(encoding="utf-8")

    ok = subprocess.run(
        [
            sys.executable, str(TASTE_SCRIPT), "--check",
            "--taste-out", str(taste_out), "--design", str(design_copy),
        ],
        capture_output=True,
        text=True,
    )
    assert ok.returncode == 0, ok.stderr

    # Drift in TASTE.md -> exit 1
    taste_out.write_text(taste_out.read_text(encoding="utf-8") + "\nstale\n", encoding="utf-8")
    stale_taste = subprocess.run(
        [
            sys.executable, str(TASTE_SCRIPT), "--check",
            "--taste-out", str(taste_out), "--design", str(design_copy),
        ],
        capture_output=True,
        text=True,
    )
    assert stale_taste.returncode == 1

    # Drift in DESIGN.md table -> exit 1
    taste_out.write_text(TASTE_MD.read_text(encoding="utf-8"), encoding="utf-8")
    design_copy.write_text(
        design_copy.read_text(encoding="utf-8").replace("| 1.4 |", "| 1.4 | stale"),
        encoding="utf-8",
    )
    stale_design = subprocess.run(
        [
            sys.executable, str(TASTE_SCRIPT), "--check",
            "--taste-out", str(taste_out), "--design", str(design_copy),
        ],
        capture_output=True,
        text=True,
    )
    assert stale_design.returncode == 1


@pytest.mark.parametrize(
    ("bad_toml", "expected_id"),
    [
        (
            '[[rule]]\nid = "9.1"\nprinciple = "Lead"\nrule = "Rule text."\nhome = "editor"\nsay = "Do it."\n',
            "9.1",
        ),
        (
            '[[rule]]\nid = "4.4"\nprinciple = "Breathe"\nrule = "First."\nhome = "plan"\nsay = "One."\n\n'
            '[[rule]]\nid = "4.4"\nprinciple = "Breathe"\nrule = "Second."\nhome = "plan"\nsay = "Two."\n',
            "4.4",
        ),
        (
            '[[rule]]\nid = "7.2"\nprinciple = "Clean"\nrule = "Few numbers."\nhome = "plan"\n',
            "7.2",
        ),
        (
            '[[rule]]\nid = "7.2"\nprinciple = "Clean"\nrule = "Few numbers."\nhome = "plan"\nsay = "   "\n',
            "7.2",
        ),
        (
            '[[rule]]\nid = "5.7"\nprinciple = "Picture"\nrule = "Diagrams."\nhome = "plan"\n'
            'also = ["drawing"]\n[rule.say]\nplan = "Only plan."\n',
            "5.7",
        ),
        (
            '[[rule]]\nid = "5.8"\nprinciple = "Picture"\nrule = "Diagrams."\nhome = "plan"\n'
            'also = ["qc"]\nsay = "Bad prompt."\n',
            "5.8",
        ),
        (
            '[[rule]]\nid = "1.9"\nprinciple = "Lead"\nrule = "Stage rule."\nhome = "stage"\n',
            "1.9",
        ),
        (
            '[[rule]]\nid = "8.9"\nprinciple = "Look"\nrule = "Unhomed rule."\nhome = "none"\n',
            "8.9",
        ),
    ],
)
def test_malformed_taste_file_refused_with_rule_id(
    tmp_path: Path,
    bad_toml: str,
    expected_id: str,
) -> None:
    """Malformed taste.toml entries are refused with a one-line message naming the rule id."""
    bad = tmp_path / "bad.toml"
    bad.write_text(bad_toml, encoding="utf-8")
    with pytest.raises(taste.TasteError) as exc:
        taste.load(bad)
    msg = str(exc.value)
    assert "\n" not in msg
    assert expected_id in msg
