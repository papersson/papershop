"""The check table: `studio check` runs the same checks in the same order as before it became a table,
and every row it prints says its tier (limit stops work, look asks for a look or an answer)."""
import json

from studio_kit import check
from test_render import make_video

# The default run's checks for a video with every optional file, recorded from check.run before the
# checks became a table (Studio 0.39.1).
BEFORE = ["script", "pauses", "staging", "code-view", "screens", "length", "determinism", "inframe",
          "occluded", "overlap", "legible", "bounds", "legend", "pacing", "flash", "loop", "provenance"]


def stub_checks(monkeypatch, ran, warn=(), fail=()):
    """Replace every check's function by one that records its name and returns one row."""
    from studio_kit import audio_check, codeview, legend, motion, screens, script_check, staging

    def row(name, clip="s1", t=1.0):
        r = {"check": name, "clip": clip, "t": t, "ok": name not in fail, "detail": name}
        return [{**r, "severity": "warning"} if name in warn else r]

    def fake(name):
        def f(*a, **k):
            ran.append(name)
            return row(name)
        return f
    for module, attr, name in [(script_check, "run", "script"), (audio_check, "guard", "pauses"),
                               (staging, "check", "staging"), (codeview, "check", "code-view"),
                               (screens, "check", "screens"), (check, "length", "length"),
                               (check, "determinism", "determinism"), (check, "in_frame", "inframe"),
                               (check, "occluded", "occluded"), (check, "overlap", "overlap"),
                               (motion, "legible", "legible"), (check, "bounds", "bounds"),
                               (legend, "check", "legend"), (motion, "pacing", "pacing"),
                               (motion, "flashes", "flash"), (motion, "dead_beats", "dead"),
                               (motion, "loop_seam", "loop"), (motion, "provenance", "provenance")]:
        monkeypatch.setattr(module, attr, fake(name))
    monkeypatch.setattr(check, "_boxes", lambda *a, **k: ({"width": 1920, "height": 1080}, []))
    monkeypatch.setattr(check, "changed_clips", lambda video, kinds, *a, **k: ({"s1": "k1", "s2": "k2"}, {k: {"s1", "s2"} for k in kinds}))
    monkeypatch.setattr(check, "remember", lambda *a, **k: None)
    monkeypatch.setattr(check, "open_warnings", lambda *a, **k: [])


def everything(tmp_path):
    make_video(tmp_path)
    (tmp_path / "SCRIPT.md").write_text("# Script\n")
    (tmp_path / "staging.json").write_text("{}")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "codeview.json").write_text("{}")
    (tmp_path / "data" / "screens.json").write_text("{}")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "provenance.json").write_text("[]")
    (tmp_path / "video.json").write_text(json.dumps({"title": "T", "loop": True}))


def test_the_default_checks_run_in_the_order_they_did_before_the_table(tmp_path, monkeypatch):
    everything(tmp_path)
    ran = []
    stub_checks(monkeypatch, ran)
    rows = check.run(tmp_path, engine=object())
    assert ran == BEFORE and [r["check"] for r in rows] == BEFORE


def test_a_chapter_check_asks_for_the_per_chapter_checks_of_old(tmp_path):
    assert sorted(check.chapter_checks(tmp_path)) == sorted(["length", "determinism", "bounds", "legible", "overlap",
                                                             "pacing", "flash", "inframe", "occluded"])


def test_only_validates_against_the_table(tmp_path, monkeypatch):
    import pytest
    make_video(tmp_path)
    with pytest.raises(SystemExit, match="unknown checks: nonsense"):
        check.run(tmp_path, only=["nonsense"], engine=object())


def test_failures_are_limits_and_warnings_are_looks(tmp_path, monkeypatch):
    everything(tmp_path)
    stub_checks(monkeypatch, [], warn={"pacing"}, fail={"bounds"})
    rows = {r["check"]: r for r in check.run(tmp_path, engine=object())}
    assert check.tier(rows["bounds"]) == "limit" and check.tier(rows["pacing"]) == "look"
    assert check.tier(rows["length"]) is None
    assert "limit" in check.summary(list(rows.values())) or "FAILED" in check.summary(list(rows.values()))


def look(t=1.0, end=None, clip="s1", check_name="pacing"):
    return {"check": check_name, "clip": clip, "t": t, **({"end": end} if end else {}), "ok": True,
            "severity": "warning", "detail": "look here"}


def test_an_answer_covers_an_overlapping_look_until_its_sentence_changes(tmp_path):
    from studio_kit import intended
    t = make_video(tmp_path)
    (tmp_path / "data" / "s1").mkdir(parents=True)
    intended.add(tmp_path, "pacing", "the list is the picture", clip="s1", at=0.6, to=1.4, by="s1 builder")
    rows = intended.apply(tmp_path, [look(0.8, 1.6)])
    assert rows[0]["intended"] == "the list is the picture" and len(rows) == 1
    assert "intended" not in intended.apply(tmp_path, [look(1.5, 3.0)])[0]          # shares too little
    t["tracks"]["narration"][0]["text"] = "One, said differently."
    (tmp_path / "timeline.json").write_text(json.dumps(t))
    rows = intended.apply(tmp_path, [look(0.8, 1.6)])
    assert "intended" not in rows[0] and rows[1]["detail"] == "answer without a finding: the list is the picture"
    assert intended.open_looks(rows) == [rows[0]]


def test_a_limit_cannot_be_answered(tmp_path):
    import pytest
    from studio_kit import intended
    make_video(tmp_path)
    failed = [{"check": "bounds", "clip": "s1", "t": 1.0, "ok": False, "detail": "'x' leaves the frame"}]
    with pytest.raises(SystemExit, match="is a limit"):
        intended.add(tmp_path, "bounds", "meant", clip="s1", at=1.0, rows=failed)
    with pytest.raises(SystemExit, match="no check"):
        intended.add(tmp_path, "nonsense", "meant", clip="s1", at=1.0)


def test_answers_reach_the_check_run_and_both_review_briefs(tmp_path, monkeypatch):
    from studio_kit import intended
    everything(tmp_path)
    intended.add(tmp_path, "pacing", "a held list", clip="s1", at=1.0)
    stub_checks(monkeypatch, [], warn={"pacing"})
    rows = {r["check"]: r for r in check.run(tmp_path, engine=object())}
    assert rows["pacing"]["intended"] == "a held list"
    assert "a held list" in intended.brief(tmp_path, "s1") and intended.brief(tmp_path, "s2") == ""
