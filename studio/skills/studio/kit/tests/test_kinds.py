"""The film's kind: a film made before kinds is a topic (or polished, with kodawari) and shoots as before."""
import json

import pytest

from studio_kit import kinds, narration, settings, shoot
from test_narration import SCRIPT


def film(tmp_path, **cfg):
    (tmp_path / "video.json").write_text(json.dumps({"engine": "live", **cfg}))
    return tmp_path


def test_a_film_without_a_kind_keeps_what_it_had(tmp_path):
    assert kinds.kind(film(tmp_path)) == "topic" and kinds.needs(tmp_path, "panel")
    assert not kinds.needs(tmp_path, "bible") and kinds.needs(tmp_path, "reviewers") == 2
    assert kinds.kind(film(tmp_path, kodawari=True)) == "polished" and kinds.needs(tmp_path, "bible")
    assert kinds.declared(tmp_path) is None and "derived" in kinds.describe(tmp_path)
    settings.load(tmp_path)                    # no kind is valid


def test_an_overview_needs_no_panel_and_no_reviewers(tmp_path):
    film(tmp_path, kind="overview")
    assert kinds.kind(tmp_path) == "overview" and not kinds.needs(tmp_path, "panel")
    assert kinds.needs(tmp_path, "reviewers") == 0
    film(tmp_path, kind="lavish")
    with pytest.raises(SystemExit, match="kind must be one of"):
        settings.load(tmp_path)


def test_moving_down_a_kind_asks_for_it(tmp_path, capsys):
    from argparse import Namespace
    film(tmp_path, kind="polished")
    with pytest.raises(SystemExit, match="--down"):
        kinds.main(Namespace(video=tmp_path, kind="topic", down=False))
    kinds.main(Namespace(video=tmp_path, kind="topic", down=True))
    assert settings.raw(tmp_path)["kind"] == "topic"


def shootable(tmp_path, monkeypatch, **cfg):
    monkeypatch.setenv("STUDIO_HOME", str(tmp_path / "home"))
    film(tmp_path, **cfg)
    (tmp_path / "research").mkdir()
    (tmp_path / "research/brief.md").write_text("Story locked by the user.")
    (tmp_path / "SCRIPT.md").write_text(SCRIPT)
    original = narration.narrate
    monkeypatch.setattr(shoot.narration, "narrate", lambda v: original(v, estimate=True))


def test_an_overview_shoots_without_a_panel_while_a_topic_still_refuses(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    shootable(tmp_path / "a", monkeypatch, kind="overview")
    assert [j["chapter"] for j in shoot.prepare(tmp_path / "a")] == ["s1", "s2"]
    (tmp_path / "b").mkdir()
    shootable(tmp_path / "b", monkeypatch, kind="topic")
    with pytest.raises(SystemExit, match="studio panel"):
        shoot.prepare(tmp_path / "b")


def test_the_new_command_records_the_kind(tmp_path, monkeypatch):
    from studio_kit import cli
    cli.main(["new", "demo", "--dir", str(tmp_path / "demo"), "--kind", "overview"])
    assert settings.raw(tmp_path / "demo")["kind"] == "overview"
