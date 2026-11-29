"""The pixel checks read the rendered clip of any film: an empty screen under narration, and a new
sentence over a picture that does not change. Synthetic clips and signals, no film's content."""
import json
import subprocess

import pytest

np = pytest.importorskip("numpy")

from studio_kit import attention, check, intended, pixels  # noqa: E402
from test_render import make_video  # noqa: E402


def test_an_empty_screen_under_speech_is_a_look_and_a_short_crossfade_is_not():
    fps = attention.FPS
    drawn = [0.2] * fps + [0.0] * 6 + [0.2] * fps * 2          # 1.2 s empty from 1.0 s
    rows = pixels.empty("s1", drawn, fps, [(0.5, 3.5)])
    assert len(rows) == 1 and rows[0]["t"] == 1.0 and rows[0]["end"] == 2.2 and check.tier(rows[0]) == "look"
    short = [0.2] * fps + [0.0] * 3 + [0.2] * fps * 2          # 0.6 s
    assert pixels.empty("s1", short, fps, [(0.5, 3.5)]) == []
    assert pixels.empty("s1", drawn, fps, [(2.5, 3.5)]) == []    # dark while nobody speaks


def test_the_drawn_share_of_a_file(tmp_path):
    movie = tmp_path / "m.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=480x270:d=1.2:r=30",
                    "-f", "lavfi", "-i", "testsrc=s=480x270:d=1:r=30", "-filter_complex", "[0][1]concat=n=2:v=1",
                    "-pix_fmt", "yuv420p", str(movie)], check=True)
    drawn = pixels.drawn_of(movie)
    assert max(drawn[:5]) < pixels.EMPTY_DRAWN and min(drawn[7:]) > 0.5
    rows = pixels.empty("s1", drawn, attention.FPS, [(0.0, 2.2)])
    assert len(rows) == 1 and rows[0]["t"] == 0.0


def test_a_sentence_starting_in_an_unchanged_span_is_a_look():
    spoken = [(0.0, 3.0), (3.2, 9.0)]
    rows = pixels.stale("s1", [(2.0, 7.0)], [("s1_01", 0.0), ("s1_02", 3.2)], spoken)
    assert len(rows) == 1 and "s1_02 starts at 3.2 s" in rows[0]["detail"] and rows[0]["end"] == 7.0
    assert pixels.stale("s1", [(3.5, 9.5)], [("s1_01", 0.0), ("s1_02", 3.2)], spoken) == []    # inside one sentence


def test_an_unchanged_end_card_after_the_last_word_is_not_counted():
    spoken = [(0.0, 3.0), (3.2, 5.0)]
    assert pixels.stale("s1", [(2.0, 12.0)], [("s1_01", 0.0), ("s1_02", 3.2)], spoken) == []   # 3 s up to the last word


def signal(duration, moves_at):
    """A pacing signal: still, with a full move at each time in moves_at."""
    out = []
    for k in range(int(duration * 10)):
        t = k / 10 + 0.05
        out.append((round(t, 3), 2.0 if any(a <= t < a + 0.3 for a in moves_at) else 0.0, 1.0, 0.0))
    return out


def stale_video(tmp_path, second_text="Two."):
    t = json.loads((tmp_path / "timeline.json").read_text()) if (tmp_path / "timeline.json").exists() else make_video(tmp_path)
    for s in t["tracks"]["scene"]:
        s["end"] = s["start"] + 10 if s["id"] == "s1" else s["end"]
    t["tracks"]["narration"] = [{"id": "s1_01", "clip": "s1", "text": "One.", "start": 0.2, "end": 2.5, "words": []},
                                {"id": "s1_02", "clip": "s1", "text": second_text, "start": 3.0, "end": 8.0, "words": []}]
    (tmp_path / "timeline.json").write_text(json.dumps(t))


def test_a_stale_look_is_answered_and_reopened_when_its_sentence_changes(tmp_path, monkeypatch):
    from studio_kit import motion
    stale_video(tmp_path)
    monkeypatch.setattr(motion, "pacing_signal", lambda *a, **k: {"s1": signal(10, [0.0, 9.0])})
    rows = pixels.check_stale(tmp_path, engine=object(), clips={"s1"})
    assert len(rows) == 1 and check.tier(rows[0]) == "look" and rows[0]["t"] < 3.0 < rows[0]["end"]
    intended.add(tmp_path, "stale", "the list is read over one picture", clip="s1", at=rows[0]["t"], to=rows[0]["end"],
                 rows=rows)
    assert intended.apply(tmp_path, pixels.check_stale(tmp_path, engine=object(), clips={"s1"}))[0]["intended"]
    stale_video(tmp_path, "Two, now with new words.")
    again = intended.apply(tmp_path, pixels.check_stale(tmp_path, engine=object(), clips={"s1"}))
    assert "intended" not in again[0] and intended.open_looks(again) == [again[0]]


def test_the_pixel_checks_are_on_by_default_only_for_a_film_with_a_kind(tmp_path):
    make_video(tmp_path)
    (tmp_path / "video.json").write_text('{"engine": "live"}')
    assert not {"empty", "stale"} & set(check.chapter_checks(tmp_path))
    (tmp_path / "video.json").write_text('{"engine": "live", "kind": "topic"}')
    assert {"empty", "stale"} <= set(check.chapter_checks(tmp_path))
