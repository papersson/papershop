"""Blind viewers get different media and never see each other's account."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from film import final, status


@pytest.fixture
def cut(tmp_path: Path) -> Path:
    subs = tmp_path / "answer.srt"
    subs.write_text("1\n00:00:00,000 --> 00:00:01,000\nThe answer is in the narration.\n")
    chapters = tmp_path / "chapters.txt"
    chapters.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=Spoiler\n")
    video = tmp_path / "source.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=96x54:r=5:d=1",
        "-f", "lavfi", "-i", "sine=d=1", "-i", str(subs),
        "-i", str(chapters), "-c:s", "mov_text", "-map_chapters", "3", "-metadata", "title=Spoiler", str(video),
    ], check=True)
    return video


@pytest.mark.parametrize("gap_in", ["neither", "silent", "sound"])
def test_blind_chronology(cut: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gap_in: str) -> None:
    seen: list[str] = []

    def viewer(family: final.Family, prompt: str, folder: Path, *, video: Path) -> None:
        assert list(folder.iterdir()) == [video]
        assert video.name in prompt and "Spoiler" not in prompt
        assert "red ticket" not in prompt
        probe = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-of", "json", "-show_streams", "-show_format", "-show_chapters", str(video),
        ]))
        streams = probe["streams"]
        assert streams[0]["nb_frames"] == "5"
        if not seen:
            assert [s["codec_type"] for s in streams] == ["video"]
            assert not probe["chapters"] and "Spoiler" not in str(probe)
            assert "chronological order" in prompt
            assert not any(w in prompt.lower() for w in ("replay", "reset", "alternative", "counter"))
            seen.append("silent")
            name, text = "chronology.txt", "A red ticket moves twice."
        else:
            assert video.read_bytes() == cut.read_bytes()
            assert probe["chapters"] and "Spoiler" in str(probe)
            assert {"audio", "subtitle"} <= {s["codec_type"] for s in streams}
            assert "with sound" in prompt
            seen.append("sound")
            name, text = "retelling.txt", "A different ticket moves."
        if seen[-1] == gap_in:
            text += "\nGAP: 00:00 The second action is unclear."
        (folder / name).write_text(text)

    monkeypatch.setattr(final, "write", viewer)
    report = final._run_teachback(tmp_path / "final", cut, "Spoiler", final.FAMILIES["gpt"])
    assert seen == ["silent", "sound"]
    text = report.read_text()
    assert "## Silent chronology\nA red ticket moves twice." in text
    assert "## Retelling\nA different ticket moves." in text
    info = status.parse_teachback_file(report, [])
    assert info.status == ("pass" if gap_in == "neither" else "gap")
    assert len(info.gaps) == int(gap_in != "neither")


@pytest.mark.parametrize("failure", ["bad media", "missing", "empty", "link"])
def test_incomplete_chronology_never_passes(
    cut: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str,
) -> None:
    def viewer(family: final.Family, prompt: str, folder: Path, *, video: Path) -> None:
        assert failure != "bad media"
        assert "chronology.txt" in prompt
        target = folder / "chronology.txt"
        if failure == "empty":
            target.write_text("  ")
        if failure == "link":
            target.symlink_to(cut)

    if failure == "bad media":
        cut.write_bytes(b"not a movie")
    monkeypatch.setattr(final, "write", viewer)
    root = tmp_path / "final"
    with pytest.raises(SystemExit, match="chronology"):
        final._run_teachback(root, cut, "Spoiler", final.FAMILIES["gemini"])
    assert not (root / "teach-back.md").exists()


def test_silent_viewer_failure_keeps_log(cut: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(family: final.Family, prompt: str, folder: Path, *, video: Path) -> None:
        assert "chronology.txt" in prompt
        (folder / f"{family.name}.log").write_text("Viewer unavailable")
        raise final.FamilyFailed(family.name, "quota")

    monkeypatch.setattr(final, "write", unavailable)
    root = tmp_path / "final"
    with pytest.raises(final.FamilyFailed, match="quota"):
        final._run_teachback(root, cut, "Spoiler", final.FAMILIES["gpt"])
    assert (root / "teach-back/gpt.log").read_text() == "Viewer unavailable"
    assert not list((root / "teach-back").glob("chronology-*"))
    assert not (root / "teach-back.md").exists()
