"""Decisions stored as data: the example world stays true from chapter to chapter, the cast is drawn
by its own module, and the director's decisions and the cast's meanings reach every brief."""
import json

from studio_kit import check, review_pack, world
from test_render import make_video

ITEMS = [{"id": "a", "text": "Bananas ripen faster in a paper bag"}, {"id": "b", "text": "Store apples away from potatoes"}]


def example(tmp_path, steps):
    make_video(tmp_path)
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data" / "world.json").write_text(json.dumps({"items": ITEMS, "states": {"shelf": ["a", "b"]}, "steps": steps}))


def step(before, after, sentence="s1_01", **kw):
    return {"chapter": "s1", "sentence": sentence, "state": "shelf", "does": "sort", "before": before, "after": after, **kw}


def test_a_consistent_example_passes_and_walks(tmp_path):
    example(tmp_path, [step(["a", "b"], ["b", "a"]), step(["b", "a"], ["b"], sentence="s2_01")])
    rows = world.check(tmp_path)
    assert [check.tier(r) for r in rows] == [None]
    assert any("--sort--> ['b']" in line for line in world.walk(tmp_path))


def test_a_continuity_break_and_an_unknown_item_are_limits(tmp_path):
    example(tmp_path, [step(["a", "b"], ["b", "a"]), step(["a", "b"], ["a", "c"], sentence="s9_01")])
    rows = world.check(tmp_path)
    limits = [r["detail"] for r in rows if check.tier(r) == "limit"]
    assert any("names c" in d for d in limits) and any("starts from ['a', 'b']" in d for d in limits)
    assert any("sentence s9_01" in d for d in limits)


def test_a_step_that_changes_nothing_and_retyped_text_are_looks(tmp_path):
    example(tmp_path, [step(["a", "b"], ["a", "b"])])
    (tmp_path / "scenes" / "s1.js").write_text("S.text('t', 0, 0, 'Bananas ripen faster in a paper bag')\nS.text('u', 0, 0, 'a')\n")
    looks = [r["detail"] for r in world.check(tmp_path) if check.tier(r) == "look"]
    assert any("changes nothing" in d for d in looks) and any("scenes/s1.js:1 retypes item a" in d for d in looks)


def test_a_chapter_that_draws_a_cast_member_itself(tmp_path):
    make_video(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "cast.json").write_text(json.dumps({"members": {"query": {
        "stands_for": "what the viewer typed", "never": "a result", "draw": "scenes/cast.js#drawQuery"}}}))
    (tmp_path / "scenes" / "s1.js").write_text("import { drawQuery } from './cast.js'\n")
    (tmp_path / "scenes" / "s2.js").write_text("function drawQuery(c) {}\nimport { drawQuery as q } from './other.js'\n")
    rows = world.cast_check(tmp_path)
    assert {r["clip"] for r in rows if check.tier(r) == "look"} == {"s2"}
    assert world.meanings(tmp_path) == ["- query: stands for what the viewer typed; never a result; drawn by scenes/cast.js#drawQuery"]


def test_the_world_and_cast_checks_run_only_where_their_files_exist(tmp_path):
    make_video(tmp_path)
    assert check.REGISTRY["world"].default(tmp_path) is False and check.REGISTRY["cast"].default(tmp_path) is False


def test_decisions_and_cast_reach_both_review_briefs(tmp_path):
    make_video(tmp_path)
    (tmp_path / "research").mkdir()
    (tmp_path / "research" / "decisions.md").write_text("- The shelf stays on the left in every chapter.\n")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "cast.json").write_text(json.dumps({"members": {"book": {"stands_for": "one stored item"}}}))
    text = review_pack.context(tmp_path, "s1")
    assert "Director's decisions, not findings" in text and "shelf stays on the left" in text
    assert "- book: stands for one stored item" in text


def test_every_chapter_job_carries_the_cast_and_the_example(tmp_path, monkeypatch):
    from studio_kit import shoot
    from test_kinds import shootable
    shootable(tmp_path, monkeypatch, kind="overview")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "cast.json").write_text(json.dumps({"members": {"book": {"stands_for": "one stored item", "never": "a shelf"}}}))
    (tmp_path / "data" / "world.json").write_text(json.dumps({"items": ITEMS, "states": {}, "steps": []}))
    for job in shoot.prepare(tmp_path):
        text = (tmp_path / f"research/shoot/{job['chapter']}.md").read_text()
        assert "- book: stands for one stored item; never a shelf" in text and "data/world.json" in text
