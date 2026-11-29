"""The blind comparison: random letters, equal file times, a key kept away from the judges, identical
pairs left out, and a tally that never guesses. Generated clips, no film's content."""
import json
import random
import subprocess

import pytest

from studio_kit import blind


def clip(path, colour):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=64x36:d=1:r=10",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


@pytest.fixture
def laid_out(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    items = [blind.Item("s1", {"old": clip(src / "a.mp4", "red"), "new": clip(src / "b.mp4", "blue")}),
             blind.Item("s2", {"old": clip(src / "c.mp4", "green"), "new": clip(src / "d.mp4", "yellow")}),
             blind.Item("s3", {"old": clip(src / "e.mp4", "white"), "new": clip(src / "f.mp4", "white")}),
             blind.Item("s4", {"v1": clip(src / "g.mp4", "red"), "v2": clip(src / "h.mp4", "blue"), "v3": clip(src / "i.mp4", "gray")})]
    out = blind.make(tmp_path, "round1", items, rng=random.Random(4))
    return tmp_path, out


def test_versions_are_relabelled_with_equal_times_and_the_key_kept_apart(laid_out):
    video, out = laid_out
    names = sorted(p.name for p in out.glob("*.mp4"))
    assert names == ["s1-A.mp4", "s1-B.mp4", "s2-A.mp4", "s2-B.mp4", "s4-A.mp4", "s4-B.mp4", "s4-C.mp4"]
    assert len({p.stat().st_mtime for p in out.glob("*.mp4")}) == 1
    key = json.loads(blind.key_file(video, "round1").read_text())
    assert out not in blind.key_file(video, "round1").parents
    assert sorted(key["items"]["s4"]["labels"].values()) == ["v1", "v2", "v3"] and key["items"]["s3"]["identical"]
    brief = (out / "BRIEF.md").read_text()
    assert "VERDICT <item>" in brief and "s3" in brief.split("Identical versions")[1] and "(old" not in brief and "new" not in brief


def verdict(out, judge, item, letter, strength="clearly"):
    (out / f"{judge}-{item}.md").write_text(f"VERDICT {item}: {letter}\nSTRENGTH: {strength}\n\nWhat decided it.\n")


def test_the_tally_unblinds_a_majority_and_reports_ties_and_bad_files(laid_out):
    video, out = laid_out
    key = json.loads(blind.key_file(video, "round1").read_text())["items"]
    letter = {item: {v: L for L, v in k["labels"].items()} for item, k in key.items() if "labels" in k}
    for j, strength in (("j1", "clearly"), ("j2", "clearly"), ("j3", "slightly")):
        verdict(out, j, "s1", letter["s1"]["new"] if j != "j3" else letter["s1"]["old"], strength)
    verdict(out, "j1", "s2", letter["s2"]["new"])
    verdict(out, "j2", "s2", "=")
    (out / "j3-s2.md").write_text("I liked the second one\n")
    for j in ("j1", "j2", "j3"):
        verdict(out, j, "s4", letter["s4"]["v3"])
    r = blind.tally(video, "round1")
    assert r["s1"]["winner"] == "new" and r["s1"]["votes"]["new"] == 2 and r["s1"]["strength"] == "clearly"
    assert r["s2"]["winner"] == "tie" and r["s2"]["malformed"] == ["j3-s2.md"] and r["s2"]["missing"] == 1
    assert r["s3"]["winner"] == "identical" and r["s4"]["winner"] == "v3"
    assert json.loads((out / "result.json").read_text())["s1"]["winner"] == "new"


def test_a_comparison_needs_two_versions_and_a_fresh_name(tmp_path):
    a = clip(tmp_path / "a.mp4", "red")
    with pytest.raises(SystemExit, match="two or more"):
        blind.make(tmp_path, "x", [blind.Item("s1", {"old": a})])
    blind.make(tmp_path, "y", [blind.Item("s1", {"old": a, "new": clip(tmp_path / "b.mp4", "blue")})])
    with pytest.raises(SystemExit, match="exists"):
        blind.make(tmp_path, "y", [blind.Item("s1", {"old": a, "new": a})])
