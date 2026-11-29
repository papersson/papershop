"""Stand-in numbers prompt instead of failing (Studio 0.40.0): each check that failed on a number a
correct film can break for a reason now exits 0 with a look row, which `studio intended` can answer.
Consistency stays a limit. The publish gate still stops on such a look until it is fixed or answered."""
import json

import pytest

from studio_kit import check, codeview, intended, motion, publish, staging
from studio_kit import timeline as tl
from test_render import make_video

LAY = {"width": 1920, "height": 1080}


def answered(video, rows, name, clip):
    """The look rows pass (exit 0), and an answer on the first covers it."""
    assert rows and all(r["ok"] for r in rows) and check.tier(rows[0]) == "look"
    r = rows[0]
    intended.add(video, name, "meant: the reason", clip=clip, at=r.get("t"), to=r.get("end"), rows=rows)
    return intended.apply(video, [dict(x) for x in rows])[0].get("intended") == "meant: the reason"


def test_bounds(tmp_path):
    make_video(tmp_path)
    rows = check.bounds(tmp_path, engine=object(), boxes=(LAY, [{"clip": "s1", "t": 1.0, "boxes": [
        {"name": "leaving", "kind": "", "x": 1800, "y": 100, "w": 300, "h": 100}]}]))
    assert answered(tmp_path, rows, "bounds", "s1")


def test_overlap(tmp_path):
    make_video(tmp_path)
    text = lambda n, x: {"name": n, "kind": "text", "x": x, "y": 100, "w": 200, "h": 40}  # noqa: E731
    rows = check.overlap(tmp_path, engine=object(), boxes=(LAY, [{"clip": "s1", "t": 1.0, "boxes": [text("a", 100), text("b", 120)]}]))
    assert answered(tmp_path, rows, "overlap", "s1")


def test_legible_at_the_films_floor(tmp_path):
    make_video(tmp_path)
    rows = motion.legible(tmp_path, boxes=(LAY, [{"clip": "s1", "t": 1.0, "boxes": [
        {"name": "small", "kind": "text", "x": 0, "y": 0, "w": 90, "h": 20}]}]))
    assert answered(tmp_path, rows, "legible", "s1") and "under 26 px" in rows[0]["detail"]
    (tmp_path / "video.json").write_text('{"min_text_px": 18}')
    assert check.tier(motion.legible(tmp_path, boxes=(LAY, [{"clip": "s1", "t": 1.0, "boxes": [
        {"name": "small", "kind": "text", "x": 0, "y": 0, "w": 90, "h": 20}]}]))[0]) is None


class Still:
    """Stills that never change: every frame identical."""
    def stills(self, reqs):
        from test_check import png
        for r in reqs:
            open(r["out"], "wb").write(png((1, 2, 3, 255), b"x"))


def test_dead_is_a_look_and_leaves_a_marked_rest_alone(tmp_path):
    t = make_video(tmp_path)
    t["duration"] = 10.0
    t["tracks"]["scene"][1]["end"] = 10.0
    (tmp_path / "timeline.json").write_text(json.dumps(t))
    rows = motion.dead_beats(tmp_path, engine=Still())
    assert check.tier(rows[0]) == "look" and rows[0]["ok"]
    t["tracks"]["narration"][0]["pause"] = {"start": 1.0, "end": 8.0, "breath": True}
    (tmp_path / "timeline.json").write_text(json.dumps(t))
    assert all(check.tier(r) is None for r in motion.dead_beats(tmp_path, engine=Still()))


def staged(tmp_path, monkeypatch, events):
    t = json.loads((tmp_path / "timeline.json").read_text()) if (tmp_path / "timeline.json").exists() else make_video(tmp_path)
    t["tracks"]["narration"][0]["words"] = [{"w": "One.", "start": 0.5, "end": 1.5}]
    monkeypatch.setattr(tl, "build", lambda video, quiet=False: t)
    (tmp_path / "staging.json").write_text(json.dumps({"events": events}))


def test_staging_timing_conflicts_are_looks_and_an_unknown_reference_a_limit(tmp_path, monkeypatch):
    staged(tmp_path, monkeypatch, [{"id": "drop", "kind": "intro", "start": 0.0, "end": 1.0},
                                   {"id": "spin", "kind": "loop", "start": 2.0, "end": 2.5}])
    rows = staging.check(tmp_path)
    assert {r["conflict"] for r in rows} == {"intro-under-voice", "loop-runs-on"} and answered(tmp_path, rows, "staging", None)
    staged(tmp_path, monkeypatch, [{"id": "again", "kind": "replay", "start": 3.0, "end": 3.2, "introduced_by": "nothing"}])
    assert any(r["conflict"] == "unknown-reference" and check.tier(r) == "limit" for r in staging.check(tmp_path))


def test_a_code_highlights_short_lead(tmp_path, monkeypatch):
    t = make_video(tmp_path)
    t["cues"] = {"lit": 1.0, "says": 1.2, "payoff": 3.0}
    monkeypatch.setattr(tl, "build", lambda video, quiet=False: t)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "typing.json").write_text(json.dumps({"x": {"after": ["int x = 1;", "return x;"]}}))
    (tmp_path / "data" / "codeview.json").write_text(json.dumps({"source": "x", "payoff": "payoff", "externals": ["int", "return"],
                                                                 "highlights": [{"lines": [1, 1], "from": "lit", "refer": "says"}]}))
    rows = [r for r in codeview.check(tmp_path) if check.tier(r) == "look"]
    assert answered(tmp_path, rows, "code-view", None)


def test_the_publish_gate_stops_on_a_formerly_failing_look_until_it_is_answered(tmp_path, monkeypatch):
    make_video(tmp_path)
    look = {"check": "bounds", "clip": "s1", "t": 1.0, "ok": True, "severity": "warning", "gate": True, "detail": "'x' leaves the frame"}
    pacing = {"check": "pacing", "clip": "s1", "t": 1.0, "ok": True, "severity": "warning", "detail": "a hold"}
    monkeypatch.setattr(check, "run", lambda video, everything=True: intended.apply(video, [dict(look), dict(pacing)]))
    with pytest.raises(SystemExit, match="publish stopped"):
        publish.gate(tmp_path)
    intended.add(tmp_path, "bounds", "the card slides out as the next one arrives", clip="s1", at=1.0)
    publish.gate(tmp_path)                       # answered; the pacing look never stopped a publish
