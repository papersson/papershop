"""Models by role: the user's models.json names them; without it the panel reads as it always has."""
import json

import pytest

from studio_kit import review, roles


def home(tmp_path, monkeypatch, data=None, text=None):
    monkeypatch.setenv("STUDIO_HOME", str(tmp_path))
    monkeypatch.delenv("STUDIO_REVIEW_COMMAND", raising=False)
    if data is not None or text is not None:
        (tmp_path / "models.json").write_text(text if text is not None else json.dumps(data))


def test_without_models_json_the_reader_is_the_old_command(tmp_path, monkeypatch):
    home(tmp_path, monkeypatch)
    assert roles.command("reader") == ["claude", "-p"]
    monkeypatch.setenv("STUDIO_REVIEW_COMMAND", "my-reader --stdin")
    assert roles.command("reader") == ["my-reader", "--stdin"]
    assert roles.command("watcher") is None and roles.command("judge") is None and not roles.can_watch()


def test_configured_roles_and_families(tmp_path, monkeypatch):
    home(tmp_path, monkeypatch, {"roles": {"reader": {"command": "reader-a", "family": "a"},
                                           "judge": [{"command": "judge-a", "family": "a"},
                                                     {"command": "judge-b --video", "family": "b", "video": True}]}})
    assert roles.command("reader") == ["reader-a"]
    assert [e["command"] for e in roles.different_family("judge", than="a")] == ["judge-b --video"]
    assert len(roles.different_family("reader", than="a")) == 1         # one family is all there is
    assert roles.can_watch() and any("can video" in line for _, line, _ in roles.describe())


def test_a_malformed_models_json_names_the_file(tmp_path, monkeypatch):
    home(tmp_path, monkeypatch, text="{not json")
    with pytest.raises(SystemExit, match="models.json is not readable JSON"):
        roles.load()
    home(tmp_path, monkeypatch, {"roles": {"critic": {"command": "x"}}})
    with pytest.raises(SystemExit, match="unknown role 'critic'"):
        roles.load()


def test_the_panel_reviewer_runs_the_configured_reader(tmp_path, monkeypatch):
    home(tmp_path, monkeypatch, {"roles": {"reader": {"command": "definitely-not-installed-reader"}}})
    with pytest.raises(RuntimeError, match="definitely-not-installed-reader"):
        review.run_reviewer("brief")
