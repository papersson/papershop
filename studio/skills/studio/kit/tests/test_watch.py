"""The done gate: a chapter is done when its current version was checked with no limit, every look is
fixed or answered, and its builder recorded a watch of it."""
import json
from argparse import Namespace

import pytest

from studio_kit import intended, watch
from test_live_engine import needs_engine
from test_render import make_video


@pytest.fixture
def video(tmp_path, monkeypatch):
    make_video(tmp_path)
    monkeypatch.setattr(watch, "current_key", lambda v, c: "key-now")
    monkeypatch.setattr(watch.chapter, "validate", lambda v, c: c)
    return tmp_path


def checked(video, rows, key="key-now"):
    here = watch.cache(video, "s1")
    here.mkdir(parents=True, exist_ok=True)
    (here / "check.json").write_text(json.dumps(rows))
    watch.record_check(video, "s1", key)


def watched(video, key="key-now"):
    here = watch.cache(video, "s1")
    here.mkdir(parents=True, exist_ok=True)
    (here / "watch.json").write_text(json.dumps({"key": key, "seen": "a shelf, then one book"}))


OK = {"check": "length", "clip": "s1", "ok": True, "detail": ""}
LOOK = {"check": "stale", "clip": "s1", "t": 0.6, "end": 1.4, "ok": True, "severity": "warning", "detail": "still"}
LIMIT = {"check": "orphan", "clip": "s1", "t": 1.0, "ok": False, "detail": "'x' has no owner"}


def test_done_refuses_without_a_check(video):
    assert "no check of this chapter" in watch.gate(video, "s1")[0]


def test_done_refuses_a_check_of_an_earlier_version_and_a_missing_watch(video):
    checked(video, [OK], key="key-before")
    reasons = watch.gate(video, "s1")
    assert any("earlier version" in r for r in reasons) and any("no watch recorded" in r for r in reasons)


def test_done_refuses_an_open_limit_and_an_unanswered_look_and_names_the_answer(video):
    checked(video, [OK, LOOK, LIMIT])
    watched(video)
    reasons = watch.gate(video, "s1")
    assert any(r.startswith("limit: orphan") for r in reasons)
    assert any("studio intended" in r and "--check stale --at 0.6 --to 1.4" in r for r in reasons)


def test_done_passes_when_checked_answered_and_watched(video, capsys):
    checked(video, [OK, LOOK])
    watched(video)
    intended.add(video, "stale", "the voice lists what is on the shelf", clip="s1", at=0.6, to=1.4)
    assert watch.gate(video, "s1") == []
    assert watch.main_done(Namespace(video=video, chapter="s1", message=[])) == 0
    assert "s1 is done" in capsys.readouterr().out
    watched(video, key="key-before")
    assert any("no watch recorded" in r for r in watch.gate(video, "s1"))


def test_a_fresh_viewer_is_skipped_without_a_watcher(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_HOME", str(tmp_path))
    make_video(tmp_path)
    assert watch.fresh(tmp_path)[0].startswith("fresh viewer skipped")
    assert not (tmp_path / "research" / "reviews").exists()


def test_a_watch_note_needs_words(video):
    with pytest.raises(SystemExit, match="empty"):
        watch.note(video, "s1", "  ")
    f = watch.note(video, "s1", "a shelf, then one book")
    assert json.loads(f.read_text())["key"] == "key-now"


@needs_engine
def test_a_chapter_check_records_the_version_the_gate_compares(tmp_path):
    from studio_kit import chapter
    from test_live_engine import live_video
    live_video(tmp_path)
    chapter.check(tmp_path, "s1", only=["length"])
    assert json.loads((watch.cache(tmp_path, "s1") / "check-key.json").read_text())["key"] == watch.current_key(tmp_path, "s1")
