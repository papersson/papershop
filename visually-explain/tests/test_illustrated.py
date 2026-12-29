"""Run the actual worked scene in the guide, including a narration edit."""

import re

import pytest

from film import cast, final, final_io, folder, story, words
from film.pictures import stage


def _example(root):
    docs, _ = final_io.copy_reference(root, "Lamp heights", ())
    assert "reference/illustrated.md" in docs
    guide = (root / "reference/illustrated.md").read_text()
    chapter, scene = re.findall(r"```(?:text|python)\n(.*?)```", guide, re.DOTALL)
    film = root / "film"
    (film / "cast").mkdir(parents=True)
    (film / "cast/lamps.py").write_text(scene)
    (film / "plan.txt").write_text(
        "T Lamps\nR Only lamps below the limit fit.\n"
        "X A 32 cm lamp fits under 46 cm and a 65 cm lamp does not.\n"
        "L paper | ink and wash\nF lamps | two lamps and a proposed shelf\n"
        "H 1 Compare heights | | opens: lamps | closes: the short one fits\n"
    )
    (film / "ch1.txt").write_text(chapter)
    return film


def _timeline(film, chapter):
    plan = folder.Folder(film).plan(text_min=stage.FLOOR)
    ch = story.parse_chapter(chapter, plan, 1, on_disk=True, text_min=stage.FLOOR)
    spoken = []
    for s in ch.sentences:
        starts = tuple(i * 0.35 for i in range(len(s.words)))
        ends = tuple(t + 0.28 for t in starts)
        spoken.append(
            words.Spoken(None, starts, ends, _n_samples=round(ends[-1] * words.RATE))
        )
    return stage.stage(ch, plan, {}, spoken, cast.look(plan), text_min=stage.FLOOR)


def test_paper_example_follows_the_word_after_insertion(tmp_path):
    film = _example(tmp_path)
    chapter = (film / "ch1.txt").read_text()
    # Insert a complete sentence without changing the later directions.
    extra = "S Both bases rest on the desk.\n> hold\n"
    old = _timeline(film, chapter)
    new = _timeline(film, chapter.replace("S The shelf", extra + "S The shelf"))
    old_cues, new_cues = [dict(dict(tl.scene_cues)["lamps"]) for tl in (old, new)]
    assert new_cues["pair"] == old_cues["pair"]
    assert new_cues["reading"] > old_cues["reading"]
    for tl, cues in ((old, old_cues), (new, new_cues)):
        assert cues["fits"] == pytest.approx(tl.sentences[-1][0] + 4 * 0.35)
        assert cues["reading"] == pytest.approx(tl.sentences[-3][0] + 4 * 0.35)
        frame = round(cues["reading"] * tl.fps)
        assert "46 cm" not in stage.frame(tl, {}, frame - 1)
        assert "46 cm" in stage.frame(tl, {}, frame + 1)
        assert cues["inspect"] == pytest.approx(tl.sentences[-2][0])
        assert 'data-camera-moving="1"' in stage.frame(
            tl, {}, round((cues["inspect"] + 0.25) * tl.fps)
        )
        before = stage.frame(tl, {}, round((cues["fits"] - 0.2) * tl.fps))
        after = stage.frame(tl, {}, round((cues["fits"] + 0.2) * tl.fps))
        assert 'opacity="0.18"' not in before
        assert 'opacity="0.18"' in after
        assert after.replace('opacity="0.18"', 'opacity="1.0"') == before


def test_revision_keeps_scene_source_only_in_cast(tmp_path):
    film = _example(tmp_path)
    scene = film / "cast/lamps.py"
    (film / "cast/linked.py").symlink_to(scene)
    (film / "extra.py").write_text("unrelated")
    premise = tmp_path / "premise.md"
    card = final_io.PremiseCard(
        "Lamp heights",
        "Beginners",
        "The shorter lamp fits.",
        "1 minute",
        "nothing",
        "none",
    )
    final.write_premise(premise, card)
    review = tmp_path / "round"
    final._stage_round_dir(review, film, None, premise, card, ())
    revised = review / "previous" / "film"
    assert (review / "reference" / "illustrated.md").is_file()
    assert (revised / "cast/lamps.py").read_bytes() == scene.read_bytes()
    assert not (revised / "cast/linked.py").exists()
    assert not (revised / "extra.py").exists()
    _timeline(revised, (revised / "ch1.txt").read_text())
