"""Learning from film to film: patterns live in the user's Studio home, never in the plugin, and each
published film adds one line with the findings in its first cut."""
import json

import pytest

from studio_kit import patterns
from studio_kit.env import ROOT
from test_render import make_video


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def test_a_pattern_is_copied_with_its_reason_outside_the_plugin(tmp_path, home):
    v = tmp_path / "v"
    v.mkdir()
    make_video(v)
    (v / "scenes" / "s1.js").write_text("export default function draw(c) {}\n")
    out = patterns.add(v, "s1", (0.5, 1.5), "slow-reveal", "the subject arrives alone, then its label")
    assert out.parent == home / "patterns" and ROOT not in out.parents
    assert (out / "beat.js").read_text().startswith("export default") and "arrives alone" in (out / "README.md").read_text()
    assert patterns.listed() == [("slow-reveal", "the subject arrives alone, then its label")]
    with pytest.raises(SystemExit, match="exists"):
        patterns.add(v, "s1", (0.5, 1.5), "slow-reveal", "again")
    with pytest.raises(SystemExit, match="reason"):
        patterns.add(v, "s1", (0.5, 1.5), "other", " ")


def test_a_published_film_adds_its_first_cut_findings(tmp_path, home):
    v = tmp_path / "v"
    v.mkdir()
    make_video(v)
    (v / "video.json").write_text('{"kind": "topic"}')
    for n, count in ((3, 4), (7, 1)):
        d = v / "research" / "reviews" / f"cut{n}" / "s1"
        d.mkdir(parents=True)
        (d / "findings.json").write_text(json.dumps({"cut": n, "chapter": "s1", "findings": [{"t": 1, "note": "x"}] * count}))
    line = patterns.record_film(v)
    assert line["first_cut"] == 3 and line["first_cut_findings"] == 4 and line["rounds"] == 2 and line["kind"] == "topic"
    assert [f["film"] for f in patterns.history()] == ["v"]
    from studio_kit import stage
    assert any("4 in cut 3" in x for x in stage.films())


def test_chapter_jobs_list_pattern_names_and_reasons(tmp_path, monkeypatch):
    from studio_kit import shoot
    from test_kinds import shootable
    shootable(tmp_path, monkeypatch, kind="overview")
    out = tmp_path / "home" / "patterns" / "slow-reveal"
    out.mkdir(parents=True)
    (out / "pattern.json").write_text(json.dumps({"name": "slow-reveal", "reason": "one thing at a time"}))
    (out / "beat.js").write_text("SECRET CODE")
    job = shoot.prepare(tmp_path)[0]
    text = (tmp_path / f"research/shoot/{job['chapter']}.md").read_text()
    assert "- slow-reveal: one thing at a time" in text and "SECRET CODE" not in text
