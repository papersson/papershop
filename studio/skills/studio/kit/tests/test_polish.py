"""Polish tools: a frame diff that finds the one second that changed, findings two reviewers share,
and the budget against what was used. Generated clips and synthetic findings."""
import json
import subprocess

from studio_kit import events, polish


def clip(path, *parts):
    """A clip of (colour, seconds) parts, 10 fps."""
    inputs, n = [], len(parts)
    for colour, d in parts:
        inputs += ["-f", "lavfi", "-i", f"color=c={colour}:s=192x108:d={d}:r=10"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", "".join(f"[{i}]" for i in range(n)) + f"concat=n={n}:v=1",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_two_clips_that_differ_in_one_second(tmp_path):
    old = clip(tmp_path / "old.mp4", ("black", 2), ("black", 1), ("black", 2))
    new = clip(tmp_path / "new.mp4", ("black", 2), ("white", 1), ("black", 2))
    ranges, n = polish.frame_diff(old, new)
    assert n == 10 and ranges == [(2.0, 3.0)]
    assert polish.frame_diff(old, old)[0] == []


def write(folder, name, findings):
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps({"cut": 1, "chapter": "s1", "findings": findings}))


def test_only_findings_two_reviewers_share_are_listed(tmp_path):
    d = tmp_path / "reviews"
    write(d, "a", [{"t": 10.0, "kind": "picture", "dimension": "lifetimes", "note": "the shelf stays"},
                   {"t": 30.0, "kind": "picture", "dimension": "type", "note": "small label"}])
    write(d, "b", [{"t": 11.2, "kind": "picture", "dimension": "lifetimes", "note": "old shelf still there", "seen_at_speed": True},
                   {"t": 30.5, "kind": "picture", "dimension": "rhythm", "note": "rushed"}])
    write(d, "c", [{"t": 40.0, "kind": "narration", "note": "unclear"}])
    groups = polish.shared(d)
    assert len(groups) == 1 and groups[0]["reviewers"] == ["a", "b"] and groups[0]["dimension"] == "lifetimes"


def test_the_status_counts_hours_and_agent_runs_against_the_budget(tmp_path):
    (tmp_path / "research").mkdir()
    (tmp_path / "research" / "polish.json").write_text(json.dumps({
        "budget": {"hours": 20, "agent_runs": 200}, "started": 1000,
        "rounds": [{"round": r, "scores": {"s1": 3}} for r in (1, 2, 3)] }))
    events.emit(tmp_path, "agent.started", "one", lane="s1", ts=2000, agent="x")
    events.emit(tmp_path, "agent.started", "two", lane="s2", ts=2000, agent="y")
    events.emit(tmp_path, "agent.started", "before", lane="s1", ts=10, agent="z")
    lines = polish.status(tmp_path, now=1000 + 2 * 3600)
    assert lines[0] == "hours: 2.0 of 20" and lines[1].startswith("agent runs: 2 of 200")
    assert "change the question" in lines[-1]


def test_extended_findings_import_as_suggested_notes(tmp_path):
    """suggest.py reads t, kind and note and leaves the polish fields alone."""
    from studio_kit import suggest
    from test_suggest import findings as findings_file, saved_video
    saved_video(tmp_path)
    f = findings_file(tmp_path, [{"t": 1.0, "kind": "picture", "note": "The old shelf stays.", "dimension": "lifetimes",
                                  "severity": "B", "seen_at_speed": True}])
    notes = suggest.import_file(tmp_path, f)
    assert len(notes) == 1 and notes[0]["note"] == "The old shelf stays." and notes[0]["status"] == "suggested"
