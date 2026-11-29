"""Declared lifetimes in the live engine: c.own and c.ground tag what they draw and fade it with its
span, and the checks name an orphan node and an empty screen under declared speech. Synthetic scenes."""
import hashlib
import json

import pytest

from studio_kit import check, lifetimes
from studio_kit import timeline as tl
from studio_kit.engine import Engine
from test_live_engine import needs_engine


def declared_video(tmp_path, scene, plan=None):
    (tmp_path / "scenes").mkdir()
    (tmp_path / "scenes" / "s1.js").write_text(scene)
    narration = [{"id": f"s1_0{i}", "clip": "s1", "text": text, "caption": text, "paragraph": 0, "start": a, "end": b, "words": []}
                 for i, (text, a, b) in enumerate([("A shelf holds the books.", 0.2, 1.4), ("One book is lent.", 1.6, 2.8),
                                                   ("A note says borrowed.", 3.0, 4.2), ("The shelf waits.", 4.4, 5.6)], 1)]
    t = {"version": 1, "fps": 30, "duration": 6.0, "cues": {},
         "tracks": {"scene": [{"id": "s1", "engine": "live", "title": "One", "start": 0.0, "end": 6.0}],
                    "narration": narration, "captions": tl.chunk_captions(narration), "audio": []}}
    (tmp_path / "timeline.json").write_text(json.dumps(t))
    (tmp_path / "video.json").write_text(json.dumps({"title": "t", "engine": "live"}))
    if plan:
        (tmp_path / "plan.json").write_text(json.dumps(plan))
    return t


GOOD = """
export default function draw(c) {
  const { S } = c
  c.ground(() => S.rect('floor', 0, 900, c.W, 4, { fill: '#888' }))
  c.own('shelf', ['01', '04'], () => S.rect('shelf', 300, 600, 1320, 12, { fill: '#ccc' }))
  c.own('book', { from: c.phrase('02', 'book'), until: '02' }, p => S.rect('book', 900, 420 + 40 * (1 - p), 120, 180, { fill: '#c80', box: 'book' }))
  c.own('note', '03', () => S.text('note', 960, 300, 'borrowed', { size: 40, anchor: 'middle' }))
}
"""


@needs_engine
def test_an_owner_tags_its_nodes_and_fades_them_with_its_span(tmp_path):
    declared_video(tmp_path, GOOD)
    e = Engine(tmp_path)
    during, after = e.owners_at([{"clip": "s1", "t": 2.2}, {"clip": "s1", "t": 3.6}])
    by = lambda f: {n["key"]: n for n in f["nodes"]}
    assert by(during)["book"]["owner"] == "book" and by(during)["book"]["opacity"] == pytest.approx(1, abs=0.01)
    assert by(during)["floor"]["owner"] == "ground" and "note" not in by(during)
    assert "book" not in by(after) or by(after)["book"]["opacity"] < 0.05         # left as sentence 03 began
    assert {d["name"] for d in during["declared"]} == {"ground", "shelf", "book", "note"}
    found = lifetimes.frames(tmp_path, e)
    assert [r for r in lifetimes.orphan(tmp_path, found) if not r["ok"]] == []
    assert [r for r in lifetimes.owners(tmp_path, found) if check.tier(r)] == []
    assert any(line.startswith("s1_02: on") and "enters book" in line for line in lifetimes.report(tmp_path, found, "s1"))


@needs_engine
def test_a_node_with_no_owner_and_an_empty_sentence_are_limits(tmp_path):
    scene = GOOD.replace("c.own('note', '03', () => S.text(", "S.text(").replace("anchor: 'middle' }))\n}", "anchor: 'middle', op: c.P(c.at('03'), 0.3) })\n}")
    scene = scene.replace("c.own('shelf', ['01', '04']", "c.own('shelf', '01'")
    declared_video(tmp_path, scene)
    found = lifetimes.frames(tmp_path, Engine(tmp_path))
    orphans = [r for r in lifetimes.orphan(tmp_path, found) if not r["ok"]]
    assert [r["detail"].split()[0] for r in orphans] == ["'note'"]
    empty = [r for r in lifetimes.owners(tmp_path, found) if not r["ok"]]
    assert empty and all(r["t"] >= 3.0 for r in empty)               # 03 (its note has no owner) and 04: only the ground


@needs_engine
def test_a_plan_names_an_owner_that_outstays_and_a_missing_subject(tmp_path):
    scene = GOOD.replace("until: '02' }", "until: '04' }")
    declared_video(tmp_path, scene, plan={"s1_03": {"subject": "note", "keeps": ["shelf"], "leaves": ["book"]},
                                          "s1_04": {"subject": "lamp", "keeps": ["shelf"]}})
    rows = lifetimes.owners(tmp_path, lifetimes.frames(tmp_path, Engine(tmp_path)))
    looks = {(r["sentence"], r["detail"].split()[0]) for r in rows if check.tier(r) == "look"}
    assert ("s1_03", "'book'") in looks and ("s1_04", "s1_04's") in looks


@needs_engine
def test_nested_owners_multiply_and_an_over_layer_stays_over(tmp_path):
    scene = """
export default function draw(c) {
  const { S } = c
  c.own('outer', { from: 0, until: 1.0 }, () => {
    c.own('inner', { from: 0, until: 1.0 }, () => S.rect('both', 10, 10, 100, 100, { fill: '#fff', op: 0.5, layer: 'over' }))
  }, { in: 0.01 })
}
"""
    declared_video(tmp_path, scene)
    e = Engine(tmp_path)
    f = e.owners_at([{"clip": "s1", "t": 1.2}])[0]          # both fading out: 0.2 s into a 0.4 s fade
    node = next(n for n in f["nodes"] if n["key"] == "both")
    assert node["owner"] == "inner" and node["layer"] == "over"
    assert node["opacity"] == pytest.approx(0.5 * 0.5 * 0.5, abs=0.06)


@needs_engine
def test_a_declared_frame_is_the_same_whatever_was_drawn_before(tmp_path):
    declared_video(tmp_path, GOOD)
    e = Engine(tmp_path)
    e.stills([{"clip": "s1", "t": 2.2, "out": str(tmp_path / "alone.png")}])
    e.stills([{"clip": "s1", "t": 3.6, "out": str(tmp_path / "x.png")}, {"clip": "s1", "t": 2.2, "out": str(tmp_path / "after.png")}])
    h = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    assert h(tmp_path / "alone.png") == h(tmp_path / "after.png")


def test_only_chapters_that_call_own_are_declared(tmp_path):
    declared_video(tmp_path, GOOD)
    assert lifetimes.declared(tmp_path, "s1") and lifetimes.any_declared(tmp_path)
    (tmp_path / "scenes" / "s1.js").write_text("export default function draw(c) {}\n")
    assert not lifetimes.declared(tmp_path, "s1") and not lifetimes.any_declared(tmp_path)


@needs_engine
def test_the_template_declares_every_node_it_draws(tmp_path):
    from studio_kit.env import ROOT
    scene = (ROOT / "templates" / "live" / "scenes" / "example-lifetimes.js").read_text()
    scene = scene.replace("{{a phrase in sentence 2}}", "book").replace("{{", "").replace("}}", "")
    t = declared_video(tmp_path, scene)
    t["tracks"]["narration"] = t["tracks"]["narration"][:3]          # the template's chapter has three sentences
    (tmp_path / "timeline.json").write_text(json.dumps(t))
    found = lifetimes.frames(tmp_path, Engine(tmp_path))
    assert [r for r in lifetimes.orphan(tmp_path, found) + lifetimes.owners(tmp_path, found) if check.tier(r)] == []
