"""Tests for the three defaults:
A. Quoted words in a cast member's C line are its standing name (and require a label in its drawing).
B. Three staged refusals in make/redo inside the writer's single-budget repair loop (lit_hidden_part,
   hidden_target, lit_empty_label) decided from the staged timeline as one source of truth with lint;
   disk text does not refuse in render/from_disk and is reported by lint.
C. Per-film 48 px floor recorded in floor.txt for new films (windows keep 18 px; folders without
   floor.txt keep the legacy 34/40 px numeric sizing).
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from film import cast, direction, figure, folder, lint, make, screens, sound, story, words, writers
from film.direction import Exit, InstanceName, Light, Link, MemberId, Move, PartName, Pose, PoseName, Target
from film.pictures import frames, stage
from test_figure import HASH as FIG_HASH
from test_figure import HASH_48_SVG
from test_figure import HASH_PLAN as FIG_HASH_PLAN
from test_figure import plan_of as fig_plan_of
from test_writers import Fake

LOOK = cast.Look(
    colours={"paper": "#F2EEE6", "ink": "#23272E", "accent": "#D9482B", "accent2": "#E3DDD0", "muted": "#77715F"},
    stroke=1.9,
    seed=7,
)

CARD_DRAWING = """\
part card pivot 100 100
 rect 16 40 168 120 r8 f=accent2
 part text pivot 100 100
  rect 24 56 152 88 r4 f=paper
  label 28 60 144 80
 end
end
pose plain
pose encoded | card f=accent | text y=-12
"""

CARD_NO_LABEL_DRAWING = """\
part card pivot 100 100
 rect 16 40 168 120 r8 f=accent2
 part text pivot 100 100
  rect 24 56 152 88 r4 f=paper
 end
end
pose plain
pose encoded | card f=accent | text y=-12
"""

SPACE_DRAWING = """\
part space pivot 160 80
 rect 14 14 292 132 r6 f=accent2
 part origin pivot 40 120
  circle 40 120 8 f=ink
 end
 part query_arrow pivot 120 80 hidden
  rect 60 60 120 26 r4 f=paper
 end
 part a_arrow pivot 220 80 hidden
  rect 180 90 100 26 r4 f=paper
 end
end
pose empty
pose three_arrows | query_arrow o=1 | a_arrow o=1
"""

SPACE_TWO_POSES_DRAWING = """\
part space pivot 160 80
 rect 14 14 292 132 r6 f=accent2
 part origin pivot 40 120
  circle 40 120 8 f=ink
 end
 part query_arrow pivot 120 80 hidden
  rect 60 60 120 26 r4 f=paper
 end
 part a_arrow pivot 220 80 hidden
  rect 180 90 100 26 r4 f=paper
 end
end
pose empty
pose one_arrow | query_arrow o=1
pose three_arrows | query_arrow o=1 | a_arrow o=1
"""

FLAP_DRAWING = """\
part env pivot 100 100
 rect 16 32 168 136 r6 f=accent2
 part flap pivot 100 50
  rect 28 40 144 48 r4 f=paper
 end
end
pose open
pose folded | env f=accent | flap o=0
"""

NESTED_HIDDEN_DRAWING = """\
part box pivot 100 100
 rect 16 16 168 168 r6 f=accent2
 part panel pivot 100 100 hidden
  rect 30 30 140 140 r4 f=paper
  part inner_tag pivot 100 100
   rect 50 50 100 60 r3 f=accent2
  end
 end
end
pose closed
pose open | panel o=1
"""

PIECES_DRAWING = """\
part chain pivot 100 100
 line 20 100 180 100 s=muted
 part bead_one pivot 60 100 hidden
  circle 60 100 24 f=accent2
 end
 part bead_two pivot 140 100 hidden
  circle 140 100 24 f=accent2
 end
end
pose empty
pose complete | bead_one o=1 | bead_two o=1
"""

TINY_LABEL_DRAWING = """\
part card pivot 100 100
 rect 16 16 168 168 r8 f=accent2
 part text pivot 100 100
  rect 90 95 20 10 r2 f=paper
  label 90 95 20 10
 end
end
pose plain
pose lit | card f=accent
"""

NUMBERED_DRAWING = """\
part row pivot 160 80
 rect 14 24 292 112 r6 f=accent2
 part bucket_0 pivot 80 80
  rect 40 40 80 80 r4 f=paper
 end
 part bucket_1 pivot 240 80
  rect 200 40 80 80 r4 f=paper
 end
end
pose empty
pose lit | row f=accent
"""

STACKED_NUMBERED_DRAWING = """\
part row pivot 100 100
 rect 16 16 168 168 r6 f=accent2
 part bucket_0 pivot 100 56
  rect 40 28 120 56 r4 f=paper
 end
 part bucket_1 pivot 100 144
  rect 40 116 120 56 r4 f=paper
 end
end
pose empty
pose lit | row f=accent
"""


def _inst(member: str, name: str | None = None) -> InstanceName:
    return InstanceName(MemberId(member), name)


def _sent(text: str, beat: int, *changes: direction.Direction) -> story.Sentence:
    ws = story.split_words(text)
    return story.Sentence(text, ws, (), tuple(changes), beat)


def _speak(s: story.Sentence) -> words.Spoken:
    t, starts, ends = 0.0, [], []
    for w in s.words:
        starts.append(t)
        t += 0.12 + 0.05 * len(w)
        ends.append(t)
        t += 0.04
    return words.Spoken(np.zeros(int(ends[-1] * words.RATE), np.float32), tuple(starts), tuple(ends))


def _fake_speak(text: str, ws: tuple[str, ...], keep: Path) -> words.Spoken:
    starts = tuple(0.05 + 0.1 * i for i in range(len(ws)))
    ends = tuple(s + 0.08 for s in starts)
    return words.Spoken(np.zeros(max(2400, int((ends[-1] + 0.1) * words.RATE)), np.float32), starts, ends)


def _query_plan(
    query_desc: str = 'the search query "fix flat tyre"',
    space_poses: tuple[str, ...] = ("empty", "three_arrows"),
) -> story.Plan:
    return story.Plan(
        "Vector search",
        "Embeddings map meaning to angles.",
        "query 0.91",
        "paper",
        {
            "query": story.Member("query", query_desc, ("text",), ("plain", "encoded"), "medium"),
            "space": story.Member("space", "a coordinate space", ("origin", "query_arrow", "a_arrow"), space_poses, "wide"),
        },
        {},
        (story.Head(1, "Angles match meaning.", (), "query", "space"),),
    )


def _stage_and_check(
    ch: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: list[words.Spoken] | None = None,
    *,
    text: str | None = None,
) -> tuple[stage.Timeline, list[words.Spoken]]:
    sp = spoken if spoken is not None else [_speak(s) for s in ch.sentences]
    tl = stage.stage(ch, plan, drawings, sp, LOOK)
    stage.check_timeline(tl, ch, plan, drawings, sp, text=text)
    return tl, sp


# A. Standing name from quoted words in C line -----------------------------------------------------


def test_standing_name_extraction() -> None:
    def m(desc: str) -> story.Member:
        return story.Member("x", desc, ("p",), ("a",), "medium")

    assert story.standing_name(m('the search query "fix flat tyre"')) == "fix flat tyre"
    assert story.standing_name(m('document A, "mend punctures"')) == "mend punctures"
    assert story.standing_name(m("document A, “mend punctures”")) == "mend punctures"
    assert story.standing_name(m('first "fix flat tyre", second "mend punctures"')) == "fix flat tyre"
    assert story.standing_name(m("the cell's reader")) == ""
    assert story.standing_name(m('empty "" then "real words"')) == "real words"
    assert story.standing_name(m('only "" empty')) == ""
    assert story.standing_name(m("a plain search card")) == ""


def test_cast_parse_drawing_requires_label_when_c_line_quotes_standing_words() -> None:
    quoted = story.Member("query", 'the search query "fix flat tyre"', ("text",), ("plain", "encoded"), "medium")
    with pytest.raises(story.Refusal) as exc:
        cast.parse_drawing(CARD_NO_LABEL_DRAWING, quoted)
    assert exc.value.id == "missing_part"
    assert "label" in exc.value.reason and "fix flat tyre" in exc.value.reason

    unquoted = story.Member("query", "a plain search card", ("text",), ("plain", "encoded"), "medium")
    d = cast.parse_drawing(CARD_NO_LABEL_DRAWING, unquoted)
    assert d.label is None


def test_standing_name_shows_from_first_appearance_without_value_direction() -> None:
    plan = _query_plan()
    drawings = {
        "query": cast.parse_drawing(CARD_DRAWING, plan.cast["query"]),
        "space": cast.parse_drawing(SPACE_DRAWING, plan.cast["space"]),
    }
    ch = story.Chapter(1, ("one",), (
        _sent("The search query arrives.", 0, Pose(_inst("query"), PoseName("plain"), cue=0)),
        _sent("Look closely at its words.", 0, Light(_inst("query"), PartName("text"), cue=0)),
    ))
    spoken = [_speak(s) for s in ch.sentences]
    tl = stage.stage(ch, plan, drawings, spoken, LOOK, text_min=stage.FLOOR)
    actor = next(a for a in tl.tracks if a.id == "query")
    assert actor.name == "fix flat tyre"
    assert stage._label_words(actor, tl.sentences[0][0] + 0.1, drawings["query"])[:2] == ("fix flat tyre", "")

    # Visible on an early entrance frame and through both sentences, at >= 48 px
    entrance_frame = round((actor.enter + stage.ENTER * 0.5) * stage.FPS)
    check_frames = [
        entrance_frame,
        round((tl.sentences[0][1] - 0.1) * stage.FPS),
        round((tl.sentences[1][1] - 0.1) * stage.FPS),
    ]
    for i in check_frames:
        texts = lint.read(stage.frame(tl, drawings, i))[0]
        hits = [x for x in texts if x[0] == "fix flat tyre"]
        assert hits and max(x[5] for x in hits) >= stage.FLOOR - 0.5


def test_value_appears_beside_standing_name_and_never_replaces_it() -> None:
    plan = _query_plan()
    drawings = {
        "query": cast.parse_drawing(CARD_DRAWING, plan.cast["query"]),
        "space": cast.parse_drawing(SPACE_DRAWING, plan.cast["space"]),
    }
    ch = story.Chapter(1, ("one",), (
        _sent("The search query arrives.", 0, Pose(_inst("query"), PoseName("plain"), cue=0)),
        _sent("The encoder gives it a score.", 0, Pose(_inst("query"), PoseName("encoded"), "0.91", cue=0)),
    ))
    spoken = [_speak(s) for s in ch.sentences]
    tl = stage.stage(ch, plan, drawings, spoken, LOOK, text_min=stage.FLOOR)
    actor = next(a for a in tl.tracks if a.id == "query")
    t_end = tl.sentences[1][1] - 0.05
    name, val, u = stage._label_words(actor, t_end, drawings["query"])
    assert (name, val) == ("fix flat tyre", "0.91") and u > 0.99
    texts = {x[0] for x in lint.read(stage.frame(tl, drawings, round(t_end * stage.FPS)))[0]}
    assert {"fix flat tyre", "0.91"} <= texts


def test_instance_name_overrides_standing_name_and_unquoted_keeps_old_behaviour() -> None:
    plan_quoted = _query_plan()
    plan_plain = _query_plan(query_desc="a plain search query")
    d_q = cast.parse_drawing(CARD_DRAWING, plan_quoted.cast["query"])
    d_p = cast.parse_drawing(CARD_DRAWING, plan_plain.cast["query"])

    ch_inst = story.Chapter(1, ("one",), (
        _sent("A second query arrives.", 0, Pose(_inst("query", "alt"), PoseName("plain"), cue=0)),
    ))
    tl_inst = stage.stage(ch_inst, plan_quoted, {"query": d_q}, [_speak(ch_inst.sentences[0])], LOOK)
    a_inst = next(a for a in tl_inst.tracks if a.id == "query:alt")
    assert a_inst.name == "alt"

    ch_plain = story.Chapter(1, ("one",), (
        _sent("A plain card arrives.", 0, Pose(_inst("query"), PoseName("plain"), cue=0)),
        _sent("Now it shows seven.", 0, Pose(_inst("query"), PoseName("encoded"), "7", cue=0)),
    ))
    tl_plain = stage.stage(ch_plain, plan_plain, {"query": d_p}, [_speak(s) for s in ch_plain.sentences], LOOK)
    a_plain = next(a for a in tl_plain.tracks if a.id == "query")
    assert a_plain.name is None
    assert stage._label_words(a_plain, tl_plain.sentences[0][0] + 0.1, d_p) == ("", "", 0.0)
    assert stage._label_words(a_plain, tl_plain.sentences[1][1] - 0.05, d_p) == ("7", "", 0.0)


def test_legible_counts_standing_name_and_value() -> None:
    plan = _query_plan()
    d = cast.parse_drawing(CARD_DRAWING, plan.cast["query"])
    changes = [(0, Pose(_inst("query"), PoseName("encoded"), "0.91", cue=0))]
    without_standing = stage._legible(d, _inst("query"), changes, text_min=stage.FLOOR)
    with_standing = stage._legible(d, _inst("query"), changes, story.standing_name(plan.cast["query"]), text_min=stage.FLOOR)
    assert with_standing > without_standing
    only_standing = stage._legible(d, _inst("query"), [], story.standing_name(plan.cast["query"]), text_min=stage.FLOOR)
    assert only_standing > 0.0 and with_standing >= only_standing
    legacy = stage._legible(d, _inst("query"), changes, story.standing_name(plan.cast["query"]), text_min=stage.TEXT_MIN)
    assert with_standing > legacy


# B. Staged visibility & empty-label checks (single source of truth with lint) ---------------------


def test_refuses_lighting_hidden_part_with_pose_hint() -> None:
    plan = _query_plan()
    drawings = {
        "query": cast.parse_drawing(CARD_DRAWING, plan.cast["query"]),
        "space": cast.parse_drawing(SPACE_DRAWING, plan.cast["space"]),
    }
    ch = story.Chapter(1, ("one",), (
        _sent("The space starts empty.", 0, Pose(_inst("space"), PoseName("empty"), cue=0)),
        _sent("Look at the arrow.", 0, Light(_inst("space"), PartName("a_arrow"), cue=3)),
    ))
    spoken = [_speak(s) for s in ch.sentences]
    tl = stage.stage(ch, plan, drawings, spoken, LOOK)
    with pytest.raises(story.Refusal) as exc:
        stage.check_timeline(tl, ch, plan, drawings, spoken)
    assert exc.value.id == "lit_hidden_part"
    assert "`space.a_arrow` is hidden until the pose `three_arrows`: pose `space.three_arrows` first, at or before this cue" in exc.value.reason
    found = lint.hidden_or_empty(lint.Seen(plan, ch, tl, drawings, 0, spoken))
    assert [f.rule for f in found] == ["lit_hidden_part"]


def test_refuses_moving_to_hidden_part_with_pose_hint() -> None:
    plan = _query_plan()
    drawings = {
        "query": cast.parse_drawing(CARD_DRAWING, plan.cast["query"]),
        "space": cast.parse_drawing(SPACE_DRAWING, plan.cast["space"]),
    }
    ch = story.Chapter(1, ("one",), (
        _sent("The space starts empty.", 0, Pose(_inst("space"), PoseName("empty"), cue=0)),
        _sent("The query lands on its arrow.", 0, Move(_inst("query"), Target(_inst("space"), PartName("query_arrow")), cue=2)),
    ))
    spoken = [_speak(s) for s in ch.sentences]
    tl = stage.stage(ch, plan, drawings, spoken, LOOK)
    with pytest.raises(story.Refusal) as exc:
        stage.check_timeline(tl, ch, plan, drawings, spoken)
    assert exc.value.id == "hidden_target"
    assert "`space.query_arrow` is hidden until the pose `three_arrows`: pose `space.three_arrows` first, before this cue" in exc.value.reason
    found = lint.hidden_or_empty(lint.Seen(plan, ch, tl, drawings, 0, spoken))
    assert [f.rule for f in found] == ["hidden_target"]


def test_refuses_lighting_empty_label_with_repair_hint() -> None:
    plan = _query_plan(query_desc="a plain search query")
    drawings = {"query": cast.parse_drawing(CARD_DRAWING, plan.cast["query"])}
    ch = story.Chapter(1, ("one",), (
        _sent("A card sits plain.", 0, Pose(_inst("query"), PoseName("plain"), cue=0)),
        _sent("Look at its text.", 0, Light(_inst("query"), PartName("text"), cue=3)),
    ))
    spoken = [_speak(s) for s in ch.sentences]
    tl = stage.stage(ch, plan, drawings, spoken, LOOK)
    with pytest.raises(story.Refusal) as exc:
        stage.check_timeline(tl, ch, plan, drawings, spoken)
    assert exc.value.id == "lit_empty_label"
    assert "`query.text`" in exc.value.reason and "parentheses" in exc.value.reason
    found = lint.hidden_or_empty(lint.Seen(plan, ch, tl, drawings, 0, spoken))
    assert [f.rule for f in found] == ["lit_empty_label"]


def test_non_empty_label_passes_via_value_standing_name_or_instance_name() -> None:
    plan_plain = _query_plan(query_desc="a plain search query")
    d_plain = cast.parse_drawing(CARD_DRAWING, plan_plain.cast["query"])

    # 1. Value on the same Light direction
    ch_same = story.Chapter(1, ("one",), (
        _sent("Show hello here.", 0, Light(_inst("query"), PartName("text"), "hello", cue=1)),
    ))
    _stage_and_check(ch_same, plan_plain, {"query": d_plain})

    # 2. Value written by an earlier Pose
    ch_prior = story.Chapter(1, ("one",), (
        _sent("Show hello first.", 0, Pose(_inst("query"), PoseName("plain"), "hello", cue=1)),
        _sent("Point at the label.", 0, Light(_inst("query"), PartName("text"), cue=3)),
    ))
    _stage_and_check(ch_prior, plan_plain, {"query": d_plain})

    # 3. Instance name id:name
    ch_inst = story.Chapter(1, ("one",), (
        _sent("Point at owl.", 0, Light(_inst("query", "owl"), PartName("text"), cue=2)),
    ))
    _stage_and_check(ch_inst, plan_plain, {"query": d_plain})


def test_cue_order_in_same_sentence_is_respected_not_text_order() -> None:
    plan = _query_plan()
    drawings = {"space": cast.parse_drawing(SPACE_DRAWING, plan.cast["space"])}
    intro = _sent("The space starts empty.", 0, Pose(_inst("space"), PoseName("empty"), cue=0))
    sent_text = "First look closely at that spot before the three arrows appear."
    spoken = [_speak(intro), _speak(_sent(sent_text, 0))]

    def frame_part_opacity(tl: stage.Timeline, t_show: float) -> float:
        """Maximum effective opacity of query_arrow's rect in the rendered SVG frame at t_show."""
        root = ET.fromstring(stage.frame(tl, drawings, round(t_show * stage.FPS)))
        best = 0.0

        def walk(el: ET.Element, parent_op: float) -> None:
            nonlocal best
            op = parent_op * float(el.attrib.get("opacity", "1"))
            if (
                el.tag.endswith("rect")
                and el.attrib.get("x") == "60"
                and el.attrib.get("y") == "60"
                and el.attrib.get("width") == "120"
                and el.attrib.get("height") == "26"
            ):
                best = max(best, op)
            for child in el:
                walk(child, op)

        walk(root, 1.0)
        return best

    # 1. Space is already on stage in `empty`; Pose lands at a LATER cue (@appear, idx 10) than Light (@look, idx 1):
    #    renderer draws query_arrow hidden at t_show -> REFUSED
    ch_late_pose = story.Chapter(1, ("one",), (
        intro,
        _sent(
            sent_text,
            0,
            Pose(_inst("space"), PoseName("three_arrows"), cue=10),
            Light(_inst("space"), PartName("query_arrow"), cue=1),
        ),
    ))
    tl_late = stage.stage(ch_late_pose, plan, drawings, spoken, LOOK)
    a_late = next(a for a in tl_late.tracks if a.id == "space")
    t_late = tl_late.sentences[1][0] + spoken[1].starts[1] + stage.FADE
    assert stage._rendered_opacity(a_late, t_late, drawings["space"], "query_arrow") == 0.0
    assert frame_part_opacity(tl_late, t_late) == 0.0
    with pytest.raises(story.Refusal) as exc:
        stage.check_timeline(tl_late, ch_late_pose, plan, drawings, spoken)
    assert exc.value.id == "lit_hidden_part"

    # 2. Light written first in text, but Pose lands at an EARLIER cue (@look) than Light (@appear):
    #    renderer draws query_arrow visible at t_show -> ACCEPTED
    ch_early_pose = story.Chapter(1, ("one",), (
        intro,
        _sent(
            sent_text,
            0,
            Light(_inst("space"), PartName("query_arrow"), cue=10),
            Pose(_inst("space"), PoseName("three_arrows"), cue=1),
        ),
    ))
    tl_early = stage.stage(ch_early_pose, plan, drawings, spoken, LOOK)
    a_early = next(a for a in tl_early.tracks if a.id == "space")
    t_early = tl_early.sentences[1][0] + spoken[1].starts[10] + stage.FADE
    assert stage._rendered_opacity(a_early, t_early, drawings["space"], "query_arrow") > 0.99
    assert frame_part_opacity(tl_early, t_early) > 0.9
    stage.check_timeline(tl_early, ch_early_pose, plan, drawings, spoken)

    # 3. Pose and Light on the EXACT same cue (even Light first in text):
    #    renderer eases query_arrow visible by t0 + FADE -> ACCEPTED
    ch_same_cue = story.Chapter(1, ("one",), (
        intro,
        _sent(
            sent_text,
            0,
            Light(_inst("space"), PartName("query_arrow"), cue=5),
            Pose(_inst("space"), PoseName("three_arrows"), cue=5),
        ),
    ))
    tl_same = stage.stage(ch_same_cue, plan, drawings, spoken, LOOK)
    a_same = next(a for a in tl_same.tracks if a.id == "space")
    t_same = tl_same.sentences[1][0] + spoken[1].starts[5] + stage.FADE
    assert stage._rendered_opacity(a_same, t_same, drawings["space"], "query_arrow") > 0.1
    assert frame_part_opacity(tl_same, t_same) > 0.1
    stage.check_timeline(tl_same, ch_same_cue, plan, drawings, spoken)

    # 4. Light with no cue (sentence start) while Pose is on a late word cue:
    #    renderer draws query_arrow hidden at t_show -> REFUSED
    ch_nocue_light = story.Chapter(1, ("one",), (
        intro,
        _sent(
            sent_text,
            0,
            Light(_inst("space"), PartName("query_arrow"), cue=None),
            Pose(_inst("space"), PoseName("three_arrows"), cue=10),
        ),
    ))
    tl_nc = stage.stage(ch_nocue_light, plan, drawings, spoken, LOOK)
    a_nc = next(a for a in tl_nc.tracks if a.id == "space")
    t_nc = tl_nc.sentences[1][0] + stage.FADE
    assert stage._rendered_opacity(a_nc, t_nc, drawings["space"], "query_arrow") == 0.0
    assert frame_part_opacity(tl_nc, t_nc) == 0.0
    with pytest.raises(story.Refusal) as exc2:
        stage.check_timeline(tl_nc, ch_nocue_light, plan, drawings, spoken)
    assert exc2.value.id == "lit_hidden_part"

    # 5. Pose with no cue (sentence start) while Light is on word 0:
    #    renderer draws query_arrow visible by t0 + FADE -> ACCEPTED
    ch_nocue_pose = story.Chapter(1, ("one",), (
        intro,
        _sent(
            sent_text,
            0,
            Pose(_inst("space"), PoseName("three_arrows"), cue=None),
            Light(_inst("space"), PartName("query_arrow"), cue=0),
        ),
    ))
    tl_np = stage.stage(ch_nocue_pose, plan, drawings, spoken, LOOK)
    a_np = next(a for a in tl_np.tracks if a.id == "space")
    t_np = tl_np.sentences[1][0] + spoken[1].starts[0] + stage.FADE
    assert stage._rendered_opacity(a_np, t_np, drawings["space"], "query_arrow") > 0.1
    assert frame_part_opacity(tl_np, t_np) > 0.1
    stage.check_timeline(tl_np, ch_nocue_pose, plan, drawings, spoken)

    # 6. First-ever appearance with a single late Pose: `shifts` initializes from `a.poses[0]`'s target
    #    pose (`three_arrows`), so the renderer draws query_arrow visible at t_show and the check agrees
    ch_first = story.Chapter(1, ("one",), (
        _sent(
            sent_text,
            0,
            Pose(_inst("space"), PoseName("three_arrows"), cue=10),
            Light(_inst("space"), PartName("query_arrow"), cue=1),
        ),
    ))
    sp_first = [_speak(_sent(sent_text, 0))]
    tl_first = stage.stage(ch_first, plan, drawings, sp_first, LOOK)
    a_first = next(a for a in tl_first.tracks if a.id == "space")
    t_first = tl_first.sentences[0][0] + sp_first[0].starts[1] + stage.FADE
    assert stage._rendered_opacity(a_first, t_first, drawings["space"], "query_arrow") > 0.99
    assert frame_part_opacity(tl_first, t_first) > 0.9
    stage.check_timeline(tl_first, ch_first, plan, drawings, sp_first)


def test_multiple_showing_poses_and_hidden_ancestor_and_pieces() -> None:
    # Multiple showing poses are listed
    plan_multi = _query_plan(space_poses=("empty", "one_arrow", "three_arrows"))
    d_multi = cast.parse_drawing(SPACE_TWO_POSES_DRAWING, plan_multi.cast["space"])
    ch_multi = story.Chapter(1, ("one",), (
        _sent("Look at the query arrow.", 0, Light(_inst("space"), PartName("query_arrow"), cue=3)),
    ))
    sp_m = [_speak(ch_multi.sentences[0])]
    tl_m = stage.stage(ch_multi, plan_multi, {"space": d_multi}, sp_m, LOOK)
    with pytest.raises(story.Refusal) as exc:
        stage.check_timeline(tl_m, ch_multi, plan_multi, {"space": d_multi}, sp_m)
    assert exc.value.id == "lit_hidden_part"
    assert "`one_arrow`" in exc.value.reason and "`three_arrows`" in exc.value.reason

    # Nested child inside a hidden parent is hidden
    plan_nest = story.Plan(
        "t", "r", "x 1", "paper",
        {"box": story.Member("box", "a box", ("panel", "inner_tag"), ("closed", "open"), "medium")},
        {},
        (story.Head(1, "p", (), "o", "c"),),
    )
    d_nest = cast.parse_drawing(NESTED_HIDDEN_DRAWING, plan_nest.cast["box"])
    ch_nest = story.Chapter(1, ("one",), (
        _sent("Point inside the box.", 0, Light(_inst("box"), PartName("inner_tag"), cue=1)),
    ))
    sp_n = [_speak(ch_nest.sentences[0])]
    tl_n = stage.stage(ch_nest, plan_nest, {"box": d_nest}, sp_n, LOOK)
    with pytest.raises(story.Refusal) as exc_nest:
        stage.check_timeline(tl_n, ch_nest, plan_nest, {"box": d_nest}, sp_n)
    assert exc_nest.value.id == "lit_hidden_part" and "`open`" in exc_nest.value.reason

    # Numbered sibling pieces revealed one at a time by Light (stage._pieces) pass
    plan_pieces = story.Plan(
        "t", "r", "x 1", "paper",
        {
            "chain": story.Member("chain", "a chain", ("bead_one", "bead_two"), ("empty", "complete"), "medium"),
            "query": story.Member("query", 'a card "hi"', ("text",), ("plain", "encoded"), "small"),
        },
        {},
        (story.Head(1, "p", (), "o", "c"),),
    )
    drawings_p = {
        "chain": cast.parse_drawing(PIECES_DRAWING, plan_pieces.cast["chain"]),
        "query": cast.parse_drawing(CARD_DRAWING, plan_pieces.cast["query"]),
    }
    ch_pieces = story.Chapter(1, ("one",), (
        _sent("First bead appears.", 0, Light(_inst("chain"), PartName("bead_one"), "met", cue=0)),
        _sent("Second bead appears.", 0, Light(_inst("chain"), PartName("bead_two"), "val", cue=0)),
    ))
    _stage_and_check(ch_pieces, plan_pieces, drawings_p)

    # Moving onto an unrevealed piece is still refused with hidden_target
    ch_move_piece = story.Chapter(1, ("one",), (
        _sent("Card moves to hidden bead.", 0, Move(_inst("query"), Target(_inst("chain"), PartName("bead_two")), cue=1)),
    ))
    sp_mp = [_speak(ch_move_piece.sentences[0])]
    tl_mp = stage.stage(ch_move_piece, plan_pieces, drawings_p, sp_mp, LOOK)
    with pytest.raises(story.Refusal) as exc_mp:
        stage.check_timeline(tl_mp, ch_move_piece, plan_pieces, drawings_p, sp_mp)
    assert exc_mp.value.id == "hidden_target"


# Findings 5, 6 (both), 7 (both): renderer, check_timeline, and lint agree -------------------------


def test_finding5_absent_exited_actor_refused_and_linted() -> None:
    """An actor that exited is gone in the rendered timeline: Light, Move, and Link targeting it all
    refuse and lint with the exact same rule ids."""
    plan = _query_plan()
    drawings = {
        "query": cast.parse_drawing(CARD_DRAWING, plan.cast["query"]),
        "space": cast.parse_drawing(SPACE_DRAWING, plan.cast["space"]),
    }

    # 1. Light on an exited actor -> lit_hidden_part
    ch_light = story.Chapter(1, ("one",), (
        _sent("Space leaves early.", 0, Pose(_inst("space"), PoseName("three_arrows"), cue=0), Exit(_inst("space"), cue=2)),
        _sent("Now point at origin.", 0, Light(_inst("space"), PartName("origin"), cue=3)),
    ))
    sp_l = [_speak(s) for s in ch_light.sentences]
    tl_l = stage.stage(ch_light, plan, drawings, sp_l, LOOK)
    a_space = next(a for a in tl_l.tracks if a.id == "space")
    t_show = tl_l.sentences[1][0] + sp_l[1].starts[3] + stage.FADE
    assert stage.presence(a_space, t_show) == 0.0
    with pytest.raises(story.Refusal) as exc_l:
        stage.check_timeline(tl_l, ch_light, plan, drawings, sp_l)
    assert exc_l.value.id == "lit_hidden_part"
    assert [f.rule for f in lint.hidden_or_empty(lint.Seen(plan, ch_light, tl_l, drawings, 0, sp_l))] == ["lit_hidden_part"]

    # 2. Move to an exited host -> hidden_target
    ch_move = story.Chapter(1, ("one",), (
        _sent("Space leaves early.", 0, Pose(_inst("space"), PoseName("three_arrows"), cue=0), Exit(_inst("space"), cue=2)),
        _sent("Query moves to space.", 0, Move(_inst("query"), Target(_inst("space"), PartName("origin")), cue=3)),
    ))
    sp_m = [_speak(s) for s in ch_move.sentences]
    tl_m = stage.stage(ch_move, plan, drawings, sp_m, LOOK)
    with pytest.raises(story.Refusal) as exc_m:
        stage.check_timeline(tl_m, ch_move, plan, drawings, sp_m)
    assert exc_m.value.id == "hidden_target"
    assert [f.rule for f in lint.hidden_or_empty(lint.Seen(plan, ch_move, tl_m, drawings, 0, sp_m))] == ["hidden_target"]

    # 3. Link to an exited actor -> hidden_target
    ch_link = story.Chapter(1, ("one",), (
        _sent("Space leaves early.", 0, Pose(_inst("space"), PoseName("empty"), cue=0), Exit(_inst("space"), cue=2)),
        _sent("Link query to space.", 0, Link(_inst("query"), _inst("space"), cue=2)),
    ))
    sp_k = [_speak(s) for s in ch_link.sentences]
    tl_k = stage.stage(ch_link, plan, drawings, sp_k, LOOK)
    with pytest.raises(story.Refusal) as exc_k:
        stage.check_timeline(tl_k, ch_link, plan, drawings, sp_k)
    assert exc_k.value.id == "hidden_target"
    assert [f.rule for f in lint.hidden_or_empty(lint.Seen(plan, ch_link, tl_k, drawings, 0, sp_k))] == ["hidden_target"]


def test_finding6_base_visible_part_hidden_by_pose_refused_and_linted() -> None:
    """A part visible in the base drawing that a pose hides with o=0 is actually hidden at render
    time, and both check_timeline and lint report it."""
    plan = story.Plan(
        "t", "r", "x 1", "paper",
        {
            "env": story.Member("env", "an envelope", ("flap",), ("open", "folded"), "medium"),
            "query": story.Member("query", 'a card "hi"', ("text",), ("plain", "encoded"), "small"),
        },
        {},
        (story.Head(1, "p", (), "o", "c"),),
    )
    drawings = {
        "env": cast.parse_drawing(FLAP_DRAWING, plan.cast["env"]),
        "query": cast.parse_drawing(CARD_DRAWING, plan.cast["query"]),
    }
    ch = story.Chapter(1, ("one",), (
        _sent("The envelope folds shut.", 0, Pose(_inst("env"), PoseName("folded"), cue=0)),
        _sent("Point at the hidden flap.", 0, Light(_inst("env"), PartName("flap"), cue=4)),
    ))
    spoken = [_speak(s) for s in ch.sentences]
    tl = stage.stage(ch, plan, drawings, spoken, LOOK)
    a_env = next(a for a in tl.tracks if a.id == "env")
    t_show = tl.sentences[1][0] + spoken[1].starts[4] + stage.FADE
    assert stage._rendered_opacity(a_env, t_show, drawings["env"], "flap") == 0.0
    with pytest.raises(story.Refusal) as exc:
        stage.check_timeline(tl, ch, plan, drawings, spoken)
    assert exc.value.id == "lit_hidden_part" and "`open`" in exc.value.reason
    assert [f.rule for f in lint.hidden_or_empty(lint.Seen(plan, ch, tl, drawings, 0, spoken))] == ["lit_hidden_part"]


def test_finding6_pose_carries_across_beats_in_renderer_checker_and_lint() -> None:
    """In the stage renderer, an actor's pose persists across beat boundaries; lighting a part
    revealed in beat 0 during beat 1 is rendered visible and passes both check_timeline and lint."""
    plan = _query_plan()
    drawings = {"space": cast.parse_drawing(SPACE_DRAWING, plan.cast["space"])}
    ch = story.Chapter(1, ("one", "two"), (
        _sent("Beat one reveals the arrows.", 0, Pose(_inst("space"), PoseName("three_arrows"), cue=0)),
        _sent("Beat two points at the arrow.", 1, Light(_inst("space"), PartName("query_arrow"), cue=4)),
    ))
    spoken = [_speak(s) for s in ch.sentences]
    tl = stage.stage(ch, plan, drawings, spoken, LOOK)
    a_space = next(a for a in tl.tracks if a.id == "space")
    t_show = tl.sentences[1][0] + spoken[1].starts[4] + stage.FADE
    assert stage._rendered_opacity(a_space, t_show, drawings["space"], "query_arrow") > 0.99
    stage.check_timeline(tl, ch, plan, drawings, spoken)
    assert lint.hidden_or_empty(lint.Seen(plan, ch, tl, drawings, 0, spoken)) == []


def test_finding7_label_value_persists_across_beats_and_late_cue_is_empty() -> None:
    """Label values written in an earlier beat remain rendered in later beats (passes check and
    lint), while lighting an unlabelled member's label before a later cue writes its value renders
    empty (refuses and lints with lit_empty_label)."""
    plan_plain = _query_plan(query_desc="a plain search query")
    drawings = {"query": cast.parse_drawing(CARD_DRAWING, plan_plain.cast["query"])}

    # Case 1: Value written in beat 0 still renders on the label in beat 1 -> accepted
    ch_carry = story.Chapter(1, ("one", "two"), (
        _sent("Beat one writes seven.", 0, Pose(_inst("query"), PoseName("plain"), "7", cue=0)),
        _sent("Beat two points at the label.", 1, Light(_inst("query"), PartName("text"), cue=4)),
    ))
    sp_c = [_speak(s) for s in ch_carry.sentences]
    tl_c = stage.stage(ch_carry, plan_plain, drawings, sp_c, LOOK)
    a_c = next(a for a in tl_c.tracks if a.id == "query")
    t_c = tl_c.sentences[1][0] + sp_c[1].starts[4] + stage.FADE
    assert stage._label_words(a_c, t_c, drawings["query"])[0] == "7"
    assert any(x[0] == "7" for x in lint.read(stage.frame(tl_c, drawings, round(t_c * stage.FPS)))[0])
    stage.check_timeline(tl_c, ch_carry, plan_plain, drawings, sp_c)
    assert lint.hidden_or_empty(lint.Seen(plan_plain, ch_carry, tl_c, drawings, 0, sp_c)) == []

    # Case 2: Light fires before a later cue in the same sentence writes the value -> empty -> refused & linted
    sent_text = "First look closely at that blank box before writing seven."
    ch_late = story.Chapter(1, ("one",), (
        _sent(
            sent_text,
            0,
            Light(_inst("query"), PartName("text"), cue=1),
            Pose(_inst("query"), PoseName("encoded"), "7", cue=9),
        ),
    ))
    sp_l = [_speak(ch_late.sentences[0])]
    tl_l = stage.stage(ch_late, plan_plain, drawings, sp_l, LOOK)
    a_l = next(a for a in tl_l.tracks if a.id == "query")
    t_l = tl_l.sentences[0][0] + sp_l[0].starts[1] + stage.FADE
    assert stage._label_words(a_l, t_l, drawings["query"])[0] == ""
    with pytest.raises(story.Refusal) as exc_l:
        stage.check_timeline(tl_l, ch_late, plan_plain, drawings, sp_l)
    assert exc_l.value.id == "lit_empty_label"
    assert [f.rule for f in lint.hidden_or_empty(lint.Seen(plan_plain, ch_late, tl_l, drawings, 0, sp_l))] == ["lit_empty_label"]


# End-to-end make / redo / render / repair loop tests (Findings 2, 3, 8, 9) ------------------------


def test_old_disk_text_with_hidden_part_renders_and_lints_while_make_and_redo_refuse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan_text = """\
T Vector search matches meaning
R Meaning turns into arrows whose angle measures closeness.
X query score 0.91
L paper
C query | the search query "fix flat tyre" | text | plain, encoded | medium
C space | a coordinate space | origin, query_arrow, a_arrow | empty, three_arrows | wide
H 1 Meaning turns into arrows. | | opens: query | closes: space
"""
    bad_ch = (
        "B First idea.\n"
        "S Vector search starts with the query card and an empty coordinate space sitting on the stage.\n"
        "> space.empty\n"
        "S The query arrow points out from the origin across the middle of the bright empty space.\n"
        "> space.query_arrow\n"
        "S Our plain card keeps its standing words ready before any number is written on the side.\n"
        "> query.plain\n"
        "B Second idea.\n"
        "S The encoder reads the standing words and writes a clean score right beside the query phrase.\n"
        "> query.encoded (0.91)\n"
        "S Even with that score beside it, the viewer still reads the original search words on screen.\n"
        "> query.text\n"
        "S Now the wide coordinate space switches pose so every single arrow appears clearly inside the frame.\n"
        "> space.three_arrows\n"
        "B Third idea.\n"
        "S With all the arrows now visible, pointing at the first arrow highlights a real shape on screen.\n"
        "> space.a_arrow\n"
        "S Both cards and every arrow stay fully readable from start to finish without hiding any target part.\n"
        "> space.origin\n"
        "S That leaves the search query and its matching arrow clear on the final frame together.\n"
        "> query.plain\n"
    )
    good_ch = bad_ch.replace("> space.empty\n", "> space.three_arrows\n", 1)

    rendered: list[int] = []
    started: list[Fake] = []
    scripts: list[list[str]] = []

    def start_proc(model: str) -> Fake:
        assert scripts, f"unexpected real writer start for {model}"
        f = Fake(scripts.pop(0), 0.0)
        started.append(f)
        return f

    monkeypatch.setattr(writers, "start", start_proc)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(words, "speak", _fake_speak)
    monkeypatch.setattr(frames, "render", lambda tl, d, out: (rendered.append(1), out.write_bytes(b"pic"))[1])
    monkeypatch.setattr(frames, "encode_audio", lambda s, out: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"mp4"))
    monkeypatch.setattr(sound, "track", lambda tl, spoken: (np.zeros(frames.frame_count(tl) * 800, np.float32),) * 2)

    # 1. Existing disk text with a hidden-part fault does NOT refuse in from_disk or render, and lint reports it
    disk = tmp_path / "disk_film"
    (disk / "cast").mkdir(parents=True)
    (disk / "plan.txt").write_text(plan_text)
    (disk / "ch1.txt").write_text(bad_ch)
    (disk / "cast" / "query.txt").write_text(CARD_DRAWING)
    (disk / "cast" / "space.txt").write_text(SPACE_DRAWING)

    plan_disk, chs_disk, _ = make.from_disk(make.Folder(disk))
    assert 1 in chs_disk and "space" in plan_disk.cast
    asyncio.run(make.render(disk))
    assert (disk / "film.mp4").is_file()
    findings = lint.lint(disk)
    hits = [f for f in findings if f["rule"] == "lit_hidden_part"]
    assert hits and hits[0]["who"] == "space.query_arrow" and "three_arrows" in hits[0]["says"]

    # 2. Real writers.write repair turn inside make.make: recovers on repair turn without rendering or publishing bad_ch
    def fake_plan(request: str, minutes: int, source: str | None = None, log: object = print,
                  on_line: object = None, audience: str | None = None) -> tuple[story.Plan, str]:
        return story.parse_plan(plan_text, 1), plan_text

    def fake_ask_timed(prompt: str, model: str = "sonnet") -> tuple[str, writers.Timing]:
        raw = CARD_DRAWING if "Brief: query:" in prompt else SPACE_DRAWING
        return raw, {"first_text": 0.0, "first_line": 0.0, "done": 0.01, "tokens": 10}

    monkeypatch.setattr(writers, "plan", fake_plan)
    monkeypatch.setattr(writers, "ask_timed", fake_ask_timed)

    scripts[:] = [[bad_ch, good_ch]]
    rendered.clear()
    out_dir = tmp_path / "made_film"
    asyncio.run(make.make("Vector search", 1, out_dir))
    assert len(started) == 1
    assert len(started[0].prompts) == 2
    assert "three_arrows" in started[0].prompts[1]
    assert len(rendered) == 1
    assert (out_dir / "ch1.txt").read_text() == good_ch
    assert (out_dir / stage.FLOOR_FILE).read_text().strip() == str(stage.FLOOR)
    made_rows = [json.loads(ln) for ln in (out_dir / "attempts.jsonl").read_text().splitlines() if json.loads(ln)["for"] == "chapter"]
    assert len(made_rows) == 2
    assert made_rows[0]["accepted"] is False and made_rows[0]["refusals"][0]["id"] == "lit_hidden_part"
    assert made_rows[0]["text"] == bad_ch
    assert made_rows[1]["accepted"] is True and made_rows[1]["taken"] is True and made_rows[1]["text"] == good_ch

    # 3. Three-round budget: persistent failure stops after 3 rounds * 2 turns = 6 attempts; chapter/drawing/film
    #    are not published, while plan.txt, floor.txt, and attempts.jsonl remain in the folder to be read.
    started.clear()
    scripts[:] = [[bad_ch, bad_ch], [bad_ch, bad_ch], [bad_ch, bad_ch], [bad_ch, bad_ch]]
    monkeypatch.setattr(writers, "_pool", {})
    rendered.clear()
    fail_dir = tmp_path / "failed_film"
    with pytest.raises(SystemExit, match="3 writers"):
        asyncio.run(make.make("Vector search", 1, fail_dir))
    assert len(started) == make.WRITERS == 3
    assert sum(len(p.prompts) for p in started) == 6
    assert "three_arrows" in started[2].prompts[0]
    assert rendered == []
    assert (fail_dir / "plan.txt").is_file()
    assert (fail_dir / stage.FLOOR_FILE).read_text().strip() == str(stage.FLOOR)
    assert (fail_dir / "attempts.jsonl").is_file()
    assert not (fail_dir / "ch1.txt").exists()
    assert not (fail_dir / "cast" / "space.txt").exists()
    assert not (fail_dir / "film.mp4").exists()
    fail_rows = [json.loads(ln) for ln in (fail_dir / "attempts.jsonl").read_text().splitlines() if json.loads(ln)["for"] == "chapter"]
    assert len(fail_rows) == 6
    assert all(r["accepted"] is False and r["text"] == bad_ch and r["refusals"][0]["id"] == "lit_hidden_part" for r in fail_rows)

    # 4. make.redo also repairs inside the writer's repair loop and preserves the folder's legacy floor
    started.clear()
    scripts[:] = [[bad_ch, good_ch]]
    monkeypatch.setattr(writers, "_pool", {})
    rendered.clear()
    asyncio.run(make.redo(disk, 1, "fix hidden arrow"))
    assert len(started) == 1 and len(started[0].prompts) == 2
    assert "three_arrows" in started[0].prompts[1]
    assert len(rendered) == 1
    assert not (disk / stage.FLOOR_FILE).exists()


def test_make_refuses_sub_48px_figure_in_plan_before_publishing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Finding 8: a plan declaring a figure with <48 px text is refused during make before plan.txt,
    floor.txt, or cast/<id>.svg is written."""
    monkeypatch.setattr(writers, "warm", lambda *a, **k: None)
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (fig_plan_of(FIG_HASH_PLAN), FIG_HASH_PLAN))

    out = tmp_path / "bad_fig_film"
    with pytest.raises(SystemExit, match="48 px"):
        asyncio.run(make.make("where a key goes in a hash table", 1, out))
    assert not (out / "plan.txt").exists()
    assert not (out / stage.FLOOR_FILE).exists()
    assert not (out / "cast" / "hashing.svg").exists()
    assert not (out / "film.mp4").exists()


def test_redo_with_figures_refuses_stage_fault_and_bad_grown_svg_without_touching_disk(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Finding 3: redo on a film with figures validates stage faults inside the writer repair loop
    and refuses a failing grown SVG before touching ch1.txt or cast/<fid>.svg."""
    plan_text = FIG_HASH_PLAN.replace(
        "C card | one entry, a key word with its value | key_word, value_tag | in_hand, filed, matched | small",
        "C space | a coordinate space | origin, query_arrow, a_arrow | empty, three_arrows | wide",
    )
    good_ch = (
        FIG_HASH
        .replace("> card.in_hand (owl) @owl", "> space.three_arrows @owl")
        .replace("> card.filed @file", "> space.query_arrow @file")
        .replace("> card.matched (owl) @find", "> space.three_arrows @find")
        .replace("> card.in_hand (slot 0) @zero", "> space.a_arrow @zero")
        .replace("> card.matched @there", "> space.origin @there")
    )
    bad_stage_ch = good_ch.replace("> space.three_arrows @owl", "> space.empty @owl", 1)
    grow_ch = good_ch.replace(
        "> hashing.write sum (50) @fifty",
        "> hashing.write sum (50) @fifty\n> hashing.show extra_note @fifty",
        1,
    )

    film_dir = tmp_path / "fig_film"
    (film_dir / "cast").mkdir(parents=True)
    (film_dir / "plan.txt").write_text(plan_text)
    (film_dir / "ch1.txt").write_text(good_ch)
    (film_dir / "request.txt").write_text("where a key goes in a hash table\n")
    (film_dir / stage.FLOOR_FILE).write_text("48\n")
    (film_dir / "cast" / "space.txt").write_text(SPACE_DRAWING)
    (film_dir / "cast" / "hashing.svg").write_text(HASH_48_SVG)

    started: list[Fake] = []
    scripts: list[list[str]] = []

    def start_proc(model: str) -> Fake:
        assert scripts, f"unexpected real writer start for {model}"
        f = Fake(scripts.pop(0), 0.0)
        started.append(f)
        return f

    monkeypatch.setattr(writers, "start", start_proc)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(words, "speak", _fake_speak)
    monkeypatch.setattr(frames, "render", lambda tl, d, out: out.write_bytes(b"pic"))
    monkeypatch.setattr(frames, "encode_audio", lambda s, out: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"mp4"))
    monkeypatch.setattr(sound, "track", lambda tl, spoken: (np.zeros(frames.frame_count(tl) * 800, np.float32),) * 2)

    # 1. Persistent hidden-part stage fault in a figure film leaves ch1.txt and hashing.svg untouched
    scripts[:] = [[bad_stage_ch, bad_stage_ch]] * 4
    with pytest.raises(SystemExit, match="refused"):
        asyncio.run(make.redo(film_dir, 1, "start empty"))
    assert len(started) == make.WRITERS == 3
    assert "three_arrows" in started[0].prompts[1]
    assert (film_dir / "ch1.txt").read_text() == good_ch
    assert (film_dir / "cast" / "hashing.svg").read_text() == HASH_48_SVG

    # 2. Repair inside the writer loop fixes the stage fault and succeeds
    started.clear()
    scripts[:] = [[bad_stage_ch, good_ch]]
    monkeypatch.setattr(writers, "_pool", {})
    asyncio.run(make.redo(film_dir, 1, "keep arrows visible"))
    assert len(started) == 1 and len(started[0].prompts) == 2
    assert "three_arrows" in started[0].prompts[1]
    assert (film_dir / "ch1.txt").read_text() == good_ch

    # 3. Grown figure addition with <48 px text is refused before writing hashing.svg or ch1.txt
    started.clear()
    scripts[:] = [[grow_ch]]
    monkeypatch.setattr(writers, "_pool", {})
    bad_addition = '<text id="extra_note" data-hidden="" x="960" y="960" font-size="30" text-anchor="middle" fill="ink">note</text>'
    monkeypatch.setattr(
        writers,
        "ask_timed",
        lambda prompt, model="opus": (bad_addition, {"first_text": 0.0, "first_line": 0.0, "done": 0.01, "tokens": 10}),
    )
    with pytest.raises(SystemExit, match="nothing was changed"):
        asyncio.run(make.redo(film_dir, 1, "add a small note"))
    assert (film_dir / "ch1.txt").read_text() == good_ch
    assert (film_dir / "cast" / "hashing.svg").read_text() == HASH_48_SVG


# C. Per-film 48 px floor, layout checks, figure floor, and 18 px windows --------------------------


def test_floor_constants_preserve_legacy_and_windows_and_define_48_px_floor() -> None:
    assert stage.TEXT_MIN == 34
    assert stage.VALUE_FONT == 40
    assert stage.NUMBER_FONT == 40
    assert stage.SCREEN_TYPE == 18
    assert lint.LEAST_TEXT == 34
    assert lint.LEAST_SCREEN == 18
    assert stage.FLOOR == 48
    assert figure.CARD_FONT >= 48


def test_read_floor_and_folder_floor(tmp_path: Path) -> None:
    d = tmp_path / "f"
    d.mkdir()
    assert stage.read_floor(d) == stage.TEXT_MIN == 34
    assert make.folder_floor(d) == 34

    (d / stage.FLOOR_FILE).write_text("48\n")
    assert stage.read_floor(d) == 48
    assert make.folder_floor(d) == 48

    (d / stage.FLOOR_FILE).write_text("20\n")
    with pytest.raises(SystemExit, match="floor"):
        make.folder_floor(d)

    (d / stage.FLOOR_FILE).write_text("not-a-number\n")
    with pytest.raises(SystemExit, match="floor.txt"):
        make.folder_floor(d)


def test_stage_emits_no_words_under_48_px_for_labels_values_and_numbers() -> None:
    plan = story.Plan(
        "t", "r", "x 1", "paper",
        {
            "query": story.Member("query", 'a query "hi"', ("text",), ("plain", "encoded"), "medium"),
            "row": story.Member("row", "a row", ("bucket_0", "bucket_1"), ("empty", "lit"), "wide"),
        },
        {},
        (story.Head(1, "p", (), "o", "c"),),
    )
    drawings = {
        "query": cast.parse_drawing(CARD_DRAWING, plan.cast["query"]),
        "row": cast.parse_drawing(NUMBERED_DRAWING, plan.cast["row"]),
    }
    ch = story.Chapter(1, ("one",), (
        _sent("Query arrives with value.", 0, Pose(_inst("query"), PoseName("encoded"), "42", cue=0)),
        _sent("Bucket zero shows owl.", 0, Light(_inst("row"), PartName("bucket_0"), "owl", cue=0)),
    ))
    tl = stage.stage(ch, plan, drawings, [_speak(s) for s in ch.sentences], LOOK, text_min=stage.FLOOR)
    seen_texts = []
    for k in (0, 1):
        i = round((tl.sentences[k][1] - 0.05) * stage.FPS)
        seen_texts.extend(lint.read(stage.frame(tl, drawings, i))[0])
    words_seen = {x[0] for x in seen_texts}
    assert {"hi", "42", "owl", "0", "1"} <= words_seen, seen_texts
    assert all(x[5] >= 48.0 - 0.5 for x in seen_texts), seen_texts

    # Legacy floor keeps 40 px value pills and part numbers
    tl_old = stage.stage(ch, plan, drawings, [_speak(s) for s in ch.sentences], LOOK, text_min=stage.TEXT_MIN)
    old_texts = lint.read(stage.frame(tl_old, drawings, round((tl_old.sentences[1][1] - 0.05) * stage.FPS)))[0]
    assert any(x[0] == "owl" and abs(x[5] - 40.0) < 0.5 for x in old_texts), old_texts


def test_figure_refuses_text_under_48_px_only_with_48_px_floor() -> None:
    svg_47 = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">'
        '<text id="t" x="960" y="540" font-family="Geist" font-size="47" text-anchor="middle" fill="ink">hello</text>'
        "</svg>"
    )
    # Legacy floor (34 px) accepts 47 px text
    assert "t" in figure.parse("fig", "a figure", svg_47, LOOK).parts

    # 48 px floor refuses 47 px text and accepts 48 px text
    with pytest.raises(story.Refusal) as exc:
        figure.parse("fig", "a figure", svg_47, LOOK, text_min=stage.FLOOR)
    assert exc.value.id == "unreadable_text" and "48 px" in exc.value.reason

    svg_48 = svg_47.replace('font-size="47"', 'font-size="48"')
    parsed = figure.parse("fig", "a figure", svg_48, LOOK, text_min=stage.FLOOR)
    assert "t" in parsed.parts


def test_refuses_type_shrunk_under_the_floor_by_a_move() -> None:
    """Finding 1: a figure with two >=48 px texts where a move shrinks the second text into a tiny
    data-place is refused at both 48 px and 34 px (the earlier text must not overwrite the floor)."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">'
        '<text id="heading" x="960" y="160" font-family="Geist" font-size="52" text-anchor="middle" fill="ink">title</text>'
        '<g id="card">'
        '<rect x="200" y="360" width="320" height="160" rx="12" fill="accent2" stroke="ink" stroke-width="5"/>'
        '<text id="word" x="360" y="458" font-family="Geist Mono" font-size="52" text-anchor="middle" fill="ink">owl</text>'
        "</g>"
        '<rect id="tiny_slot" data-place="" x="1400" y="420" width="60" height="24"/>'
        "</svg>"
    )
    fig = figure.parse("fig", "a figure", svg, LOOK, text_min=stage.FLOOR)
    move_dir = direction.MoveInDiagram(direction.DiagramId("fig"), PartName("card"), direction.PlaceName("tiny_slot"))
    st = figure.apply(fig, figure.initial(fig), move_dir)

    probs_48 = figure.problem_details(fig, st, LOOK, text_min=stage.FLOOR)
    assert any(rid == "unreadable_text" and "48 px" in msg for rid, msg in probs_48), probs_48

    probs_34 = figure.problem_details(fig, st, LOOK, text_min=stage.TEXT_MIN)
    assert any(rid == "unreadable_text" and "34 px" in msg for rid, msg in probs_34), probs_34


def test_stage_refuses_unlabelled_long_value_overflowing_frame_at_48_px() -> None:
    """Finding 4: an unlabelled member's 48 px value pill that overflows the frame is refused."""
    plan = _query_plan()
    drawings = {"space": cast.parse_drawing(SPACE_DRAWING, plan.cast["space"])}
    ch = story.Chapter(1, ("one",), (
        _sent("Space shows an enormous value.", 0, Pose(_inst("space"), PoseName("empty"), "X" * 100, cue=0)),
    ))
    with pytest.raises(story.Refusal) as exc:
        stage.stage(ch, plan, drawings, [_speak(ch.sentences[0])], LOOK, text_min=stage.FLOOR)
    assert exc.value.id == "unreadable_text"
    assert "The value on `space` cannot fit in the frame at 48 px" in exc.value.reason


def test_stage_refuses_overlapping_numbered_part_numbers_at_48_px() -> None:
    """Finding 4: vertically stacked numbered parts whose bottom digits overlap at 48 px are refused."""
    plan = story.Plan(
        "t", "r", "x 1", "paper",
        {"row": story.Member("row", "a stacked row", ("bucket_0", "bucket_1"), ("empty", "lit"), "medium")},
        {},
        (story.Head(1, "p", (), "o", "c"),),
    )
    drawings = {"row": cast.parse_drawing(STACKED_NUMBERED_DRAWING, plan.cast["row"])}
    ch = story.Chapter(1, ("one",), (
        _sent("The stacked buckets appear.", 0, Pose(_inst("row"), PoseName("empty"), cue=0)),
    ))
    with pytest.raises(story.Refusal) as exc:
        stage.stage(ch, plan, drawings, [_speak(ch.sentences[0])], LOOK, text_min=stage.FLOOR)
    assert exc.value.id == "unreadable_text"
    assert "The numbers on `row.bucket_0` and `row.bucket_1` overlap at 48 px" in exc.value.reason


def test_stage_refuses_crowded_beat_at_48_px_and_advises_removing_things() -> None:
    # Four members with short words (13 chars) now fit at 48 px via two-row layout
    short_members = {
        f"m{i}": story.Member(f"m{i}", f'member {i} "fix flat tyre"', ("text",), ("plain", "encoded"), "medium")
        for i in range(4)
    }
    plan_short = story.Plan("t", "r", "x 1", "paper", short_members, {}, (story.Head(1, "p", (), "o", "c"),))
    drawings_short = {mid: cast.parse_drawing(CARD_DRAWING, m) for mid, m in short_members.items()}
    ch_four_short = story.Chapter(1, ("one", "two"), (
        _sent("First two show up.", 0, Pose(_inst("m0"), PoseName("plain"), cue=0), Pose(_inst("m1"), PoseName("plain"), cue=1)),
        _sent("Next two show up.", 0, Pose(_inst("m2"), PoseName("plain"), cue=0), Pose(_inst("m3"), PoseName("plain"), cue=1)),
        _sent("First two encode now.", 1, Pose(_inst("m0"), PoseName("encoded"), cue=0), Pose(_inst("m1"), PoseName("encoded"), cue=1)),
        _sent("Next two encode now.", 1, Pose(_inst("m2"), PoseName("encoded"), cue=0), Pose(_inst("m3"), PoseName("encoded"), cue=1)),
    ))
    tl_four = stage.stage(ch_four_short, plan_short, drawings_short, [_speak(s) for s in ch_four_short.sentences], LOOK, text_min=stage.FLOOR)
    assert lint.too_small(lint.Seen(plan_short, ch_four_short, tl_four, drawings_short)) == []

    # Four members with longer words (17 chars) genuinely cannot fit at 48 px -> refused with removal advice
    cast_members = {
        f"m{i}": story.Member(f"m{i}", f'member {i} "flat screen deals"', ("text",), ("plain", "encoded"), "medium")
        for i in range(5)
    }
    plan = story.Plan("t", "r", "x 1", "paper", cast_members, {}, (story.Head(1, "p", (), "o", "c"),))
    drawings = {mid: cast.parse_drawing(CARD_DRAWING, m) for mid, m in cast_members.items()}

    # Beat 0 brings m0..m3 onto the stage; beat 1 names all 4 together so none can step out -> cannot fit at 48 px
    ch_crowded = story.Chapter(1, ("one", "two"), (
        _sent("First two show up.", 0, Pose(_inst("m0"), PoseName("plain"), cue=0), Pose(_inst("m1"), PoseName("plain"), cue=1)),
        _sent("Next two show up.", 0, Pose(_inst("m2"), PoseName("plain"), cue=0), Pose(_inst("m3"), PoseName("plain"), cue=1)),
        _sent("First two encode now.", 1, Pose(_inst("m0"), PoseName("encoded"), cue=0), Pose(_inst("m1"), PoseName("encoded"), cue=1)),
        _sent("Next two encode now.", 1, Pose(_inst("m2"), PoseName("encoded"), cue=0), Pose(_inst("m3"), PoseName("encoded"), cue=1)),
    ))
    with pytest.raises(story.Refusal) as exc:
        stage.stage(ch_crowded, plan, drawings, [_speak(s) for s in ch_crowded.sentences], LOOK, text_min=stage.FLOOR)
    assert exc.value.id == "unreadable_text"
    assert "48 px" in exc.value.reason
    assert "fewer members" in exc.value.reason and "shrink" not in exc.value.reason.lower()

    # Split to 2 members per beat: fits cleanly at >= 48 px, inside frame, with no overlap
    ch_clean = story.Chapter(1, ("one", "two"), (
        _sent("First two show up.", 0, Pose(_inst("m0"), PoseName("plain"), cue=0), Pose(_inst("m1"), PoseName("plain"), cue=1)),
        _sent("Next two show up.", 1, Pose(_inst("m2"), PoseName("plain"), cue=0), Pose(_inst("m3"), PoseName("plain"), cue=1)),
    ))
    tl = stage.stage(ch_clean, plan, drawings, [_speak(s) for s in ch_clean.sentences], LOOK, text_min=stage.FLOOR)
    seen = lint.Seen(plan, ch_clean, tl, drawings)
    assert seen.text_min == 48 and lint.too_small(seen) == []
    for k in (0, 1):
        i = round((tl.sentences[k][1] - 0.05) * stage.FPS)
        texts = lint.read(stage.frame(tl, drawings, i))[0]
        assert any(t[0] == "flat screen deals" for t in texts), texts
        assert all(t[5] >= 48.0 - 0.5 for t in texts), texts
        for _, x, y, w, h, _ in texts:
            assert x >= -2.0 and y >= -2.0 and x + w <= stage.WIDTH + 2.0 and y + h <= stage.HEIGHT + 2.0
        for idx_a, a in enumerate(texts):
            for b in texts[idx_a + 1:]:
                overlaps = (
                    a[1] + 1.0 < b[1] + b[3]
                    and b[1] + 1.0 < a[1] + a[3]
                    and a[2] + 1.0 < b[2] + b[4]
                    and b[2] + 1.0 < a[2] + a[4]
                )
                assert not overlaps, (a, b)


def test_stage_refuses_single_member_whose_label_cannot_fit_at_48_px() -> None:
    plan = story.Plan(
        "t", "r", "x 1", "paper",
        {"card": story.Member("card", 'a tiny label "hello"', ("text",), ("plain", "lit"), "medium")},
        {},
        (story.Head(1, "p", (), "o", "c"),),
    )
    drawings = {"card": cast.parse_drawing(TINY_LABEL_DRAWING, plan.cast["card"])}
    ch = story.Chapter(1, ("one",), (
        _sent("Card shows alone.", 0, Pose(_inst("card"), PoseName("plain"), cue=0)),
    ))
    with pytest.raises(story.Refusal) as exc:
        stage.stage(ch, plan, drawings, [_speak(ch.sentences[0])], LOOK, text_min=stage.FLOOR)
    assert exc.value.id == "unreadable_text" and "48 px" in exc.value.reason


def test_stage_refuses_oversized_code_panel_at_48_px_and_accepts_short_code() -> None:
    long_lines = tuple(f"const variable_name_{i:02d} = compute_something_long({i});" for i in range(14))
    plan_big = story.Plan(
        "t", "r", "x 1", "paper",
        {},
        {"prog": story.Code("prog", "javascript", long_lines)},
        (story.Head(1, "p", (), "o", "c"),),
    )
    ch_big = story.Chapter(1, ("one",), (
        _sent("Type the long code.", 0, direction.Type(_inst("prog"), 1, 2, "1-2", cue=0)),
    ))
    with pytest.raises(story.Refusal) as exc:
        stage.stage(ch_big, plan_big, {}, [_speak(ch_big.sentences[0])], LOOK, text_min=stage.FLOOR)
    assert exc.value.id == "unreadable_text" and "remove lines or shorten lines" in exc.value.reason

    plan_small = story.Plan(
        "t", "r", "x 1", "paper",
        {},
        {"prog": story.Code("prog", "python", ("x = 1", "y = x + 2", "return y"))},
        (story.Head(1, "p", (), "o", "c"),),
    )
    ch_small = story.Chapter(1, ("one",), (
        _sent("Type three short lines.", 0, direction.Type(_inst("prog"), 1, 3, "1-3", cue=0)),
    ))
    tl = stage.stage(ch_small, plan_small, {}, [_speak(ch_small.sentences[0])], LOOK, text_min=stage.FLOOR)
    texts = lint.read(stage.frame(tl, {}, round((tl.sentences[0][1] - 0.05) * stage.FPS)))[0]
    assert texts and all(x[5] >= 48.0 - 0.5 for x in texts)


def test_windows_keep_18_px_rule_even_in_48_px_film() -> None:
    plan_text = """\
T Library loan
R Type barcode into the loan window.
X barcode 123
L paper
W desk | the loan window | windows
 title Library
 field patron | Patron | | 2207
 field barcode | Barcode
C card | a card "hi" | text | plain, encoded | small
H 1 Scan a book. | | opens: desk | closes: desk
"""
    plan = story.parse_plan(plan_text, 1)
    drawings = {
        "desk": screens.drawing(plan.screens["desk"]),
        "card": cast.parse_drawing(CARD_DRAWING, plan.cast["card"]),
    }
    ch = story.Chapter(1, ("one",), (
        _sent("Open the desk.", 0, Light(_inst("desk"), PartName("patron"), cue=0)),
    ))
    tl = stage.stage(ch, plan, drawings, [_speak(ch.sentences[0])], LOOK, text_min=stage.FLOOR)
    assert lint.small_screen(lint.Seen(plan, ch, tl, drawings)) == []


def test_render_of_48_px_film_refuses_crowded_hand_edit_while_legacy_folder_renders(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan_text = """\
T Crowded cards
R Too many cards at once cannot fit at forty eight pixels.
X four cards 1, 2, 3, 4
L paper
C m0 | first card "flat screen deals" | text | plain, encoded | medium
C m1 | second card "flat screen deals" | text | plain, encoded | medium
C m2 | third card "flat screen deals" | text | plain, encoded | medium
C m3 | fourth card "flat screen deals" | text | plain, encoded | medium
H 1 Crowded cards need fewer members on screen. | | opens: m0 | closes: m3
"""
    ch_text = (
        "B First beat brings the cards onto the stage.\n"
        "S Crowded cards start when the first two members step out onto the open stage together.\n"
        "> m0.plain\n"
        "> m1.plain\n"
        "S Then two more members step right beside them so four cards are waiting in the beat.\n"
        "> m2.plain\n"
        "> m3.plain\n"
        "S Each card carries standing words in its label box that must stay clearly readable throughout.\n"
        "> m0.text\n"
        "B Second beat names all four cards at once.\n"
        "S Now the first two cards switch pose while every other card stays named in this beat.\n"
        "> m0.encoded\n"
        "> m1.encoded\n"
        "S And the remaining two cards switch pose right beside them so nobody can step off stage.\n"
        "> m2.encoded\n"
        "> m3.encoded\n"
        "S Putting four wide labels side by side leaves far too little room for forty eight pixels.\n"
        "> m0.text\n"
        "B Third beat closes cleanly.\n"
        "S Removing extra cards from one beat leaves every remaining label large, clear, and easy to read.\n"
        "> m3.plain\n"
        "S That keeps each phrase bold and sharp on a small phone screen from beginning to end.\n"
        "> m3.encoded\n"
    )
    film = tmp_path / "crowded_film"
    (film / "cast").mkdir(parents=True)
    (film / "plan.txt").write_text(plan_text)
    (film / "ch1.txt").write_text(ch_text)
    for i in range(4):
        (film / "cast" / f"m{i}.txt").write_text(CARD_DRAWING)
    (film / stage.FLOOR_FILE).write_text("48\n")

    monkeypatch.setattr(words, "speak", _fake_speak)
    monkeypatch.setattr(frames, "render", lambda tl, d, out: out.write_bytes(b"pic"))
    monkeypatch.setattr(frames, "encode_audio", lambda s, out: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"mp4"))
    monkeypatch.setattr(sound, "track", lambda tl, spoken: (np.zeros(frames.frame_count(tl) * 800, np.float32),) * 2)

    # Between 34 and 48 px (47 px shortfall): render succeeds and lint reports unreadable_text
    asyncio.run(make.render(film))
    assert (film / "film.mp4").is_file()
    sfs = [f for f in lint.lint(film) if f["rule"] == "unreadable_text"]
    assert sfs and any("47 px" in f["says"] and "beat 2" in f["says"] for f in sfs), sfs

    # Below 34 px (tiny label): render of a 48 px film still refuses, while legacy folder renders
    (film / "cast" / "m0.txt").write_text(TINY_LABEL_DRAWING.replace("pose lit", "pose encoded"))
    with pytest.raises(SystemExit, match="48 px"):
        asyncio.run(make.render(film))

    # Without floor.txt (legacy folder), the same film renders without refusing
    (film / "film.mp4").unlink()
    (film / stage.FLOOR_FILE).unlink()
    asyncio.run(make.render(film))
    assert (film / "film.mp4").is_file()


# D. Model-only writer deadline, validation timeout, attempts record on timeout, and parallelism ---


def _sample_vector_plan_and_chapters(chapters: int = 1) -> tuple[str, str, str]:
    h2 = (
        "H 2 Angles pick the closest match. | | opens: space | closes: query\n"
        if chapters == 2
        else ""
    )
    plan_text = (
        "T Vector search matches meaning\n"
        "R Meaning turns into arrows whose angle measures closeness.\n"
        "X query score 0.91\n"
        "L paper\n"
        'C query | the search query "fix flat tyre" | text | plain, encoded | medium\n'
        "C space | a coordinate space | origin, query_arrow, a_arrow | empty, three_arrows | wide\n"
        "H 1 Meaning turns into arrows. | | opens: query | closes: space\n"
        + h2
    )
    bad_ch = (
        "B First idea.\n"
        "S Vector search starts with the query card and an empty coordinate space sitting on the stage.\n"
        "> space.empty\n"
        "S The query arrow points out from the origin across the middle of the bright empty space.\n"
        "> space.query_arrow\n"
        "S Our plain card keeps its standing words ready before any number is written on the side.\n"
        "> query.plain\n"
        "B Second idea.\n"
        "S The encoder reads the standing words and writes a clean score right beside the query phrase.\n"
        "> query.encoded (0.91)\n"
        "S Even with that score beside it, the viewer still reads the original search words on screen.\n"
        "> query.text\n"
        "S Now the wide coordinate space switches pose so every single arrow appears clearly inside the frame.\n"
        "> space.three_arrows\n"
        "B Third idea.\n"
        "S With all the arrows now visible, pointing at the first arrow highlights a real shape on screen.\n"
        "> space.a_arrow\n"
        "S Both cards and every arrow stay fully readable from start to finish without hiding any target part.\n"
        "> space.origin\n"
        "S That leaves the search query and its matching arrow clear on the final frame together.\n"
        "> query.plain\n"
    )
    good_ch = bad_ch.replace("> space.empty\n", "> space.three_arrows\n", 1)
    return plan_text, bad_ch, good_ch


def test_writer_model_deadline_ignores_validation_wait_and_repairs_and_records_attempts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Time spent inside the validation callback (drawings, speech, staging) is not counted against
    the writer's model-only deadline, and both stage refusals and repairs are recorded in attempts.jsonl."""
    plan_text, bad_ch, good_ch = _sample_vector_plan_and_chapters(1)
    plan = story.parse_plan(plan_text, 1)
    started: list[Fake] = []
    scripts: list[list[str]] = [[bad_ch, good_ch]]

    def start_proc(model: str) -> Fake:
        assert scripts, f"unexpected real writer start for {model}"
        f = Fake(scripts.pop(0), 0.0)
        started.append(f)
        return f

    monkeypatch.setattr(writers, "start", start_proc)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(writers, "_expect", lambda tokens: 0.15)  # TRIES * deadline = 0.45 s

    calls = 0

    def slow_validate(text: str, ch: story.Chapter, used_plan: story.Plan) -> None:
        nonlocal calls
        calls += 1
        time.sleep(0.55)  # exceeds the entire TRIES * deadline (0.45 s) on every turn
        if calls == 1:
            raise story.Refusal(3, "`space.query_arrow` is hidden until `three_arrows`", "lit_hidden_part")

    f = folder.Folder(tmp_path / "film")
    rec = folder.AttemptRecorder(f, "make", "chapter", chapter=1, writer=1)
    ch, text = writers.chapter(
        plan,
        1,
        log=lambda e: None,
        request="Vector search",
        record=rec,
        text_min=stage.FLOOR,
        validate=slow_validate,
    )
    assert text == good_ch and ch.n == 1
    assert len(started) == 1 and len(started[0].prompts) == 2
    assert "three_arrows" in started[0].prompts[1]

    rows = [json.loads(ln) for ln in (f.root / "attempts.jsonl").read_text().splitlines()]
    assert len(rows) == 2
    assert rows[0]["repair"] is False and rows[0]["accepted"] is False and rows[0]["taken"] is False
    assert rows[0]["text"] == bad_ch
    assert rows[0]["refusals"] == [{
        "id": "lit_hidden_part",
        "line": 3,
        "reason": "`space.query_arrow` is hidden until `three_arrows`",
    }]
    assert rows[1]["repair"] is True and rows[1]["accepted"] is True and rows[1]["taken"] is True
    assert rows[1]["text"] == good_ch and rows[1]["refusals"] == []


def test_writer_timeout_after_stage_refusal_leaves_attempts_recorded(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When a chapter's repair turn stalls and times out, the earlier stage refusal is already
    recorded in attempts.jsonl with its text and refusal id/reason."""
    plan_text, bad_ch, _ = _sample_vector_plan_and_chapters(1)
    plan = story.parse_plan(plan_text, 1)

    class DelayedFake(Fake):
        def __init__(self, answers: list[str], delays: list[float]) -> None:
            super().__init__(answers, 0.0)
            self._delays = list(delays)

        def write(self, data: bytes) -> None:
            self.delay = self._delays.pop(0) if self._delays else 0.0
            super().write(data)

    scripts: list[tuple[list[str], list[float]]] = [
        ([bad_ch, bad_ch], [0.0, 30.0]),
        ([bad_ch], [30.0]),
    ]

    def start_proc(model: str) -> Fake:
        answers, delays = scripts.pop(0)
        return DelayedFake(answers, delays)

    monkeypatch.setattr(writers, "start", start_proc)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(writers, "_expect", lambda tokens: 0.12)

    def refuse_stage(text: str, ch: story.Chapter, used_plan: story.Plan) -> None:
        time.sleep(0.2)
        raise story.Refusal(3, "`space.query_arrow` is hidden until `three_arrows`", "lit_hidden_part")

    f = folder.Folder(tmp_path / "film")
    rec = folder.AttemptRecorder(f, "make", "chapter", chapter=1, writer=1)
    with pytest.raises(TimeoutError, match="ch1: no answer the parser takes in"):
        writers.chapter(
            plan,
            1,
            log=lambda e: None,
            request="Vector search",
            record=rec,
            text_min=stage.FLOOR,
            validate=refuse_stage,
        )

    rows = [json.loads(ln) for ln in (f.root / "attempts.jsonl").read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["chapter"] == 1 and rows[0]["repair"] is False
    assert rows[0]["accepted"] is False and rows[0]["taken"] is False
    assert rows[0]["text"] == bad_ch
    assert rows[0]["refusals"][0]["id"] == "lit_hidden_part"
    assert "three_arrows" in rows[0]["refusals"][0]["reason"]


def test_validation_wait_timeout_names_drawings_and_two_chapters_run_in_parallel(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1. A hung drawing during candidate validation times out cleanly naming what it waited for.
    2. In a two-chapter film, both chapters' writers run in parallel and ch1 renders and announces
    `first` without waiting for ch2."""
    # Part 1: validation timeout naming drawings
    plan1_text, _, good_ch = _sample_vector_plan_and_chapters(1)
    release_draw = threading.Event()

    def slow_draw_ask(prompt: str, model: str = "sonnet") -> tuple[str, writers.Timing]:
        if "Brief: space:" in prompt:
            release_draw.wait(timeout=5.0)
            raw = SPACE_DRAWING
        else:
            raw = CARD_DRAWING
        return raw, {"first_text": 0.0, "first_line": 0.0, "done": 0.01, "tokens": 10}

    scripts1: list[list[str]] = [[good_ch]]
    monkeypatch.setattr(writers, "start", lambda model: Fake(scripts1.pop(0), 0.0))
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (story.parse_plan(plan1_text, 1), plan1_text))
    monkeypatch.setattr(writers, "ask_timed", slow_draw_ask)
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(words, "speak", _fake_speak)
    monkeypatch.setattr(frames, "render", lambda tl, d, out: out.write_bytes(b"pic"))
    monkeypatch.setattr(frames, "encode_audio", lambda s, out: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"mp4"))
    monkeypatch.setattr(sound, "track", lambda tl, spoken: (np.zeros(frames.frame_count(tl) * 800, np.float32),) * 2)
    monkeypatch.setattr(make, "VALIDATE_WAIT", 0.3)
    try:
        with pytest.raises(TimeoutError, match=r"ch1 validation: timed out .* waiting for drawings \(space\)"):
            asyncio.run(make.make("Vector search", 1, tmp_path / "val_timeout"))
    finally:
        release_draw.set()

    # Part 2: two chapters write in parallel and ch1 emits `first` before ch2 finishes writing
    monkeypatch.setattr(make, "VALIDATE_WAIT", 10.0)
    plan2_text, _, good_ch = _sample_vector_plan_and_chapters(2)
    ch2_started = threading.Event()
    first_emitted = threading.Event()
    ch1_saw_ch2 = [False]
    ch2_saw_first = [False]

    class ParallelFake(Fake):
        def _speak(self, text: str) -> None:
            is_ch2 = bool(self.prompts) and "Pick up where chapter 1 left off" in self.prompts[-1]
            if is_ch2:
                ch2_started.set()
                ch2_saw_first[0] = first_emitted.wait(timeout=5.0)
            else:
                ch1_saw_ch2[0] = ch2_started.wait(timeout=5.0)
            super()._speak(text)

    monkeypatch.setattr(writers, "start", lambda model: ParallelFake([good_ch], 0.0))
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (story.parse_plan(plan2_text, 2), plan2_text))
    monkeypatch.setattr(
        writers,
        "ask_timed",
        lambda prompt, model="sonnet": (
            CARD_DRAWING if "Brief: query:" in prompt else SPACE_DRAWING,
            {"first_text": 0.0, "first_line": 0.0, "done": 0.01, "tokens": 10},
        ),
    )
    par_dir = tmp_path / "parallel_film"
    orig_say = make.say

    def spy_say(line: str) -> None:
        if line.startswith("first "):
            assert (par_dir / "ch1.mp4").is_file()
            first_emitted.set()
        orig_say(line)

    monkeypatch.setattr(make, "say", spy_say)
    asyncio.run(make.make("Vector search", 2, par_dir))
    assert ch1_saw_ch2[0], "ch2 writer did not start in parallel with ch1"
    assert ch2_saw_first[0], "first ch1.mp4 waited for ch2 writer"
    assert (par_dir / "film.mp4").is_file()
    rows = [json.loads(ln) for ln in (par_dir / "attempts.jsonl").read_text().splitlines() if json.loads(ln)["for"] == "chapter"]
    assert {r["chapter"] for r in rows if r["accepted"] and r["taken"]} == {1, 2}


# E. Round 5: satisfiable defaults, messages, repeated faults, and per-attempt deadlines -----------


def test_size_class_raised_for_standing_words_and_plan_refuses_too_long() -> None:
    """In a 48 px film, standing words raise a member's size class automatically (small -> medium -> wide),
    and only words that fit no class (> 33 chars) are refused at plan time."""
    assert stage.max_standing_chars(stage.FLOOR) == 33
    assert stage.size_for_words("small", "hi", stage.FLOOR) == "small"
    assert stage.size_for_words("small", "fix flat tyre", stage.FLOOR) == "medium"
    assert stage.size_for_words("small", "mend punctured wheel", stage.FLOOR) == "wide"
    assert stage.size_for_words("medium", "mend punctured wheel", stage.FLOOR) == "wide"
    assert stage.size_for_words("wide", "a" * 34, stage.FLOOR) is None

    plan_text = """\
T Vector search matches meaning
R Meaning turns into arrows.
X query score 0.91
L paper
C short_card | a card "hi" | text | plain, encoded | small
C query | the search query "fix flat tyre" | text | plain, encoded | small
C doc_a | a document "mend punctured wheel" | text | plain, encoded | small
H 1 Meaning turns into arrows. | | opens: query | closes: doc_a
"""
    plan_48 = story.parse_plan(plan_text, 1, text_min=stage.FLOOR)
    assert plan_48.cast["short_card"].size == "small"
    assert plan_48.cast["query"].size == "medium"
    assert plan_48.cast["doc_a"].size == "wide"

    # Legacy floor keeps the plan's size classes untouched
    plan_34 = story.parse_plan(plan_text, 1, text_min=stage.TEXT_MIN)
    assert plan_34.cast["query"].size == "small"
    assert plan_34.cast["doc_a"].size == "small"

    # Standing words longer than 33 characters are refused at plan time in a 48 px film
    too_long = plan_text.replace(
        'the search query "fix flat tyre"',
        'the search query "this standing phrase is far too long"',
    )
    with pytest.raises(story.Refusal) as exc:
        story.parse_plan(too_long, 1, text_min=stage.FLOOR)
    assert exc.value.id == "unreadable_text"
    assert "33 characters" in exc.value.reason

    # Direct stage.stage also raises a small member with standing words so it lays out wider than a plain small
    direct_plan = story.Plan(
        "Vector search", "r", "x 1", "paper",
        {
            "query": story.Member("query", 'the search query "fix flat tyre"', ("text",), ("plain", "encoded"), "small"),
            "other": story.Member("other", "a plain card", ("text",), ("plain", "encoded"), "small"),
        },
        {},
        (story.Head(1, "p", (), "o", "c"),),
    )
    drawings = {
        "query": cast.parse_drawing(CARD_DRAWING, direct_plan.cast["query"]),
        "other": cast.parse_drawing(CARD_DRAWING, direct_plan.cast["other"]),
    }
    ch = story.Chapter(1, ("one",), (
        _sent("Both cards appear together.", 0, Pose(_inst("query"), PoseName("plain"), cue=0), Pose(_inst("other"), PoseName("plain"), cue=1)),
    ))
    tl = stage.stage(ch, direct_plan, drawings, [_speak(ch.sentences[0])], LOOK, text_min=stage.FLOOR)
    a_query = next(a for a in tl.tracks if a.id == "query")
    a_other = next(a for a in tl.tracks if a.id == "other")
    assert a_query.home[2] > a_other.home[2]
    texts = lint.read(stage.frame(tl, drawings, round((tl.sentences[0][1] - 0.05) * stage.FPS)))[0]
    hits = [t for t in texts if t[0] == "fix flat tyre"]
    assert hits and max(t[5] for t in hits) >= stage.FLOOR - 0.5


def test_redundant_standing_words_value_dropped_only_on_exact_label_match() -> None:
    """Drop a value only when it equals the name the label actually displays (whitespace/case aside),
    and only at that label: never by containment, never on a separate part, never for `id:name` whose
    displayed name differs."""
    assert story.redundant_value("mend punctured wheel", "mend punctured wheel")
    assert story.redundant_value("  Mend   Punctured  Wheel ", "mend punctured wheel")
    assert not story.redundant_value("Mend, Punctured Wheel!", "mend punctured wheel")
    assert not story.redundant_value("not ready", "ready")
    assert not story.redundant_value("10", "sensor 10")
    assert not story.redundant_value("-1", "1")
    assert not story.redundant_value("red", "red blue")
    assert not story.redundant_value("0.6, 0.8", "mend punctured wheel")

    # 1. Exact standing words on a Pose (> 14 chars) are dropped silently; exact standing words on the
    #    label part (<= 14 chars) are suppressed at the label in stage rather than rendered twice.
    plan_text, _, good_ch = _sample_vector_plan_and_chapters(1)
    plan_long = story.parse_plan(
        plan_text.replace(
            'the search query "fix flat tyre" | text | plain, encoded | medium',
            'the search query "mend punctured wheel" | text | plain, encoded | medium',
        ),
        1,
        text_min=stage.FLOOR,
    )
    ch_long_text = good_ch.replace("> query.plain\n", "> query.plain (mend punctured wheel)\n", 1)
    ch_long = story.parse_chapter(ch_long_text, plan_long, 1, request="Vector search", text_min=stage.FLOOR)
    q_long = [c for s in ch_long.sentences for c in s.changes if isinstance(c, (Pose, Light)) and c.who.member == "query"]
    assert q_long[0].value == ""  # exact standing words on Pose (> 14 chars) dropped, not value_too_long
    assert q_long[1].value == "0.91"  # real value kept
    drawings_long = {
        "query": cast.parse_drawing(CARD_DRAWING, plan_long.cast["query"]),
        "space": cast.parse_drawing(SPACE_DRAWING, plan_long.cast["space"]),
    }
    tl_long = stage.stage(ch_long, plan_long, drawings_long, [_speak(s) for s in ch_long.sentences], LOOK, text_min=stage.FLOOR)
    texts_long = lint.read(stage.frame(tl_long, drawings_long, round((tl_long.sentences[2][1] - 0.05) * stage.FPS)))[0]
    assert sum(1 for t in texts_long if t[0] == "mend punctured wheel") == 1

    # Exact standing words on the label part are suppressed at the label in stage
    plan_short = story.parse_plan(plan_text, 1, text_min=stage.FLOOR)
    ch_short_text = good_ch.replace("> query.text\n", "> query.text (  FIX FLAT TYRE )\n", 1)
    ch_short = story.parse_chapter(ch_short_text, plan_short, 1, request="Vector search", text_min=stage.FLOOR)
    drawings_short = {
        "query": cast.parse_drawing(CARD_DRAWING, plan_short.cast["query"]),
        "space": cast.parse_drawing(SPACE_DRAWING, plan_short.cast["space"]),
    }
    tl_short = stage.stage(ch_short, plan_short, drawings_short, [_speak(s) for s in ch_short.sentences], LOOK, text_min=stage.FLOOR)
    a_short = next(a for a in tl_short.tracks if a.id == "query")
    assert stage._label_words(a_short, tl_short.sentences[4][1] - 0.05, drawings_short["query"])[:2] == ("fix flat tyre", "0.91")

    # 2. The six reviewer examples all keep their values in both parser and staged label/part rendering
    card_with_badge = """\
part card pivot 100 100
 rect 16 24 168 152 r8 f=accent2
 part text pivot 100 76
  rect 24 36 152 68 r4 f=paper
  label 28 40 144 60
 end
 part badge pivot 100 144
  rect 60 124 80 40 r4 f=paper
 end
end
pose plain
pose lit | card f=accent
"""
    for standing, val in (
        ("ready", "not ready"),
        ("sensor 10", "10"),
        ("1", "-1"),
        ("red blue", "red"),
    ):
        p = story.Plan(
            "t", "r", "x 1", "paper",
            {"card": story.Member("card", f'a card "{standing}"', ("text", "badge"), ("plain", "lit"), "medium")},
            {},
            (story.Head(1, "p", (), "o", "c"),),
        )
        d = {"card": cast.parse_drawing(card_with_badge, p.cast["card"])}
        c_pose = story._change(f"card.plain ({val})", p, ("word",), lambda rid, msg: (_ for _ in ()).throw(AssertionError(msg)))
        assert isinstance(c_pose, Pose) and c_pose.value == val
        ch_ex = story.Chapter(1, ("one",), (_sent("Show the card.", 0, c_pose),))
        tl_ex = stage.stage(ch_ex, p, d, [_speak(ch_ex.sentences[0])], LOOK)
        a_ex = next(a for a in tl_ex.tracks if a.id == "card")
        assert stage._label_words(a_ex, tl_ex.sentences[0][1] - 0.05, d["card"])[:2] == (standing, val)

    # Example 5: matching value on a separate non-label part (`badge`) is kept
    p_sep = story.Plan(
        "t", "r", "x 1", "paper",
        {"card": story.Member("card", 'a card "ready"', ("text", "badge"), ("plain", "lit"), "medium")},
        {},
        (story.Head(1, "p", (), "o", "c"),),
    )
    d_sep = {"card": cast.parse_drawing(card_with_badge, p_sep.cast["card"])}
    c_badge = story._change("card.badge (ready)", p_sep, ("word",), lambda rid, msg: (_ for _ in ()).throw(AssertionError(msg)))
    assert isinstance(c_badge, Light) and c_badge.value == "ready"
    ch_sep = story.Chapter(1, ("one",), (_sent("Show the badge.", 0, c_badge),))
    tl_sep = stage.stage(ch_sep, p_sep, d_sep, [_speak(ch_sep.sentences[0])], LOOK)
    a_sep = next(a for a in tl_sep.tracks if a.id == "card")
    assert [(part, part_txt) for part, part_txt, _ in stage._part_words(a_sep, tl_sep.sentences[0][1] - 0.05, d_sep["card"])] == [("badge", "ready")]

    # Example 6: `card:other` displays "other", so `(ready)` is kept even though the C line quotes "ready"
    c_other = story._change("card:other.plain (ready)", p_sep, ("word",), lambda rid, msg: (_ for _ in ()).throw(AssertionError(msg)))
    assert isinstance(c_other, Pose) and c_other.value == "ready"
    ch_other = story.Chapter(1, ("one",), (_sent("Show other card.", 0, c_other),))
    tl_other = stage.stage(ch_other, p_sep, d_sep, [_speak(ch_other.sentences[0])], LOOK)
    a_other = next(a for a in tl_other.tracks if a.id == "card:other")
    assert stage._label_words(a_other, tl_other.sentences[0][1] - 0.05, d_sep["card"])[:2] == ("other", "ready")


def test_wider_eviction_steps_out_code_and_docked_carryover_before_refusing() -> None:
    """In a 48 px film, unnamed carryover members (including code blocks and unnamed host+guest clusters)
    step out during a crowded beat instead of triggering a refusal."""
    # 1. Unnamed carryover code block steps out in Beat 1 so m0 and m1 fit at 48 px
    code_lines = tuple(f"total_{i} = compute_step({i})" for i in range(5))
    plan_code = story.Plan(
        "t", "r", "x 1", "paper",
        {
            "m0": story.Member("m0", 'first card "flat screen deals"', ("text",), ("plain", "encoded"), "medium"),
            "m1": story.Member("m1", 'second card "flat screen deals"', ("text",), ("plain", "encoded"), "medium"),
        },
        {"prog": story.Code("prog", "python", code_lines)},
        (story.Head(1, "p", (), "o", "c"),),
    )
    drawings_code = {mid: cast.parse_drawing(CARD_DRAWING, m) for mid, m in plan_code.cast.items()}
    ch_code = story.Chapter(1, ("Show code.", "Compare cards.", "Mark code."), (
        _sent("The code block types out.", 0, direction.Type(_inst("prog"), 1, 5, "1-5", cue=0)),
        _sent("Both cards appear together.", 1, Pose(_inst("m0"), PoseName("plain"), cue=0), Pose(_inst("m1"), PoseName("plain"), cue=1)),
        _sent("Return to the first line.", 2, direction.Mark(_inst("prog"), 1, "1", cue=0)),
    ))
    tl_code = stage.stage(ch_code, plan_code, drawings_code, [_speak(s) for s in ch_code.sentences], LOOK, text_min=stage.FLOOR)
    a_prog = next(a for a in tl_code.tracks if a.id == "prog")
    assert a_prog.away
    t_b1 = (tl_code.sentences[1][0] + tl_code.sentences[1][1]) / 2
    t_b2 = (tl_code.sentences[2][0] + tl_code.sentences[2][1]) / 2
    assert stage.presence(a_prog, t_b1) == 0.0
    assert stage.presence(a_prog, t_b2) > 0.99

    # 2. Unnamed carryover host + docked guest cluster steps out together in Beat 1
    plan_dock = story.Plan(
        "t", "r", "x 1", "paper",
        {
            "host": story.Member("host", 'host "flat screen deals"', ("text",), ("plain", "encoded"), "medium"),
            "guest": story.Member("guest", "a small token", ("text",), ("plain", "encoded"), "small"),
            "m0": story.Member("m0", 'first "flat screen deals"', ("text",), ("plain", "encoded"), "medium"),
            "m1": story.Member("m1", 'second "flat screen deals"', ("text",), ("plain", "encoded"), "medium"),
        },
        {},
        (story.Head(1, "p", (), "o", "c"),),
    )
    drawings_dock = {mid: cast.parse_drawing(CARD_DRAWING, m) for mid, m in plan_dock.cast.items()}
    ch_dock = story.Chapter(1, ("Dock guest.", "Show two other cards.", "Return to host."), (
        _sent("The guest lands in the host.", 0, Move(_inst("guest"), Target(_inst("host"), PartName("text")), cue=2)),
        _sent("Two other cards fill the beat.", 1, Pose(_inst("m0"), PoseName("plain"), cue=0), Pose(_inst("m1"), PoseName("plain"), cue=1)),
        _sent("The host lights up again.", 2, Pose(_inst("host"), PoseName("encoded"), cue=0)),
    ))
    tl_dock = stage.stage(ch_dock, plan_dock, drawings_dock, [_speak(s) for s in ch_dock.sentences], LOOK, text_min=stage.FLOOR)
    a_host = next(a for a in tl_dock.tracks if a.id == "host")
    a_guest = next(a for a in tl_dock.tracks if a.id == "guest")
    t_db1 = (tl_dock.sentences[1][0] + tl_dock.sentences[1][1]) / 2
    t_db2 = (tl_dock.sentences[2][0] + tl_dock.sentences[2][1]) / 2
    assert stage.presence(a_host, t_db1) == 0.0
    assert stage.presence(a_guest, t_db1) == 0.0
    assert stage.presence(a_host, t_db2) > 0.99
    assert stage.presence(a_guest, t_db2) > 0.99


def test_refusal_messages_and_cast_listing_content(monkeypatch: pytest.MonkeyPatch) -> None:
    """1. Crowded beat unreadable_text names the B line, lists members on screen, says how many fit at 48 px,
    and names who could leave.
    2. lit_hidden_part / hidden_target / lit_empty_label quote the offending line and give corrected lines.
    3. writers.chapter cast listing shows standing words and hidden parts with their showing poses."""
    # 1. Crowded beat message
    members = {
        f"m{i}": story.Member(f"m{i}", f'doc {i} "flat screen deals"', ("text",), ("plain", "encoded"), "medium")
        for i in range(3)
    }
    plan_crowd = story.Plan("t", "r", "x 1", "paper", members, {}, (story.Head(1, "p", (), "o", "c"),))
    drawings_crowd = {mid: cast.parse_drawing(CARD_DRAWING, m) for mid, m in members.items()}
    ch_crowd = story.Chapter(1, ("Compare all three documents at once.",), (
        _sent("First two arrive.", 0, Pose(_inst("m0"), PoseName("plain"), cue=0), Pose(_inst("m1"), PoseName("plain"), cue=1)),
        _sent("Third arrives beside them.", 0, Pose(_inst("m2"), PoseName("plain"), cue=0)),
    ))
    with pytest.raises(story.Refusal) as exc_c:
        stage.stage(ch_crowd, plan_crowd, drawings_crowd, [_speak(s) for s in ch_crowd.sentences], LOOK, text_min=stage.FLOOR)
    assert exc_c.value.id == "unreadable_text"
    msg = exc_c.value.reason
    assert 'beat 1 ("Compare all three documents at once.")' in msg
    assert all(mid in msg for mid in ("m0", "m1", "m2"))
    assert "only 2 fit with their words at 48 px" in msg
    assert ".exit" in msg

    # 2a. lit_hidden_part quotes offending line and gives pose + light lines
    plan_q = _query_plan(query_desc="a plain search query")
    drawings_q = {
        "query": cast.parse_drawing(CARD_DRAWING, plan_q.cast["query"]),
        "space": cast.parse_drawing(SPACE_DRAWING, plan_q.cast["space"]),
    }
    ch_hid_text = (
        "B One.\n"
        "S The space starts empty.\n"
        "> space.empty @space\n"
        "S Look at the arrow.\n"
        "> space.a_arrow @arrow\n"
    )
    ch_hid = story.Chapter(1, ("One.",), (
        _sent("The space starts empty.", 0, Pose(_inst("space"), PoseName("empty"), cue=1)),
        _sent("Look at the arrow.", 0, Light(_inst("space"), PartName("a_arrow"), cue=3)),
    ))
    sp_hid = [_speak(s) for s in ch_hid.sentences]
    tl_hid = stage.stage(ch_hid, plan_q, drawings_q, sp_hid, LOOK)
    with pytest.raises(story.Refusal) as exc_h:
        stage.check_timeline(tl_hid, ch_hid, plan_q, drawings_q, sp_hid, text=ch_hid_text)
    assert exc_h.value.id == "lit_hidden_part"
    assert "Replace `> space.a_arrow @arrow` with `> space.three_arrows @arrow` then `> space.a_arrow @arrow`." in exc_h.value.reason

    # 2b. hidden_target quotes offending Move line and gives pose + move lines
    ch_mov_text = (
        "B One.\n"
        "S The space starts empty.\n"
        "> space.empty @space\n"
        "S The query lands on its arrow.\n"
        "> query -> space.query_arrow @lands\n"
    )
    ch_mov = story.Chapter(1, ("One.",), (
        _sent("The space starts empty.", 0, Pose(_inst("space"), PoseName("empty"), cue=1)),
        _sent("The query lands on its arrow.", 0, Move(_inst("query"), Target(_inst("space"), PartName("query_arrow")), cue=2)),
    ))
    sp_mov = [_speak(s) for s in ch_mov.sentences]
    tl_mov = stage.stage(ch_mov, plan_q, drawings_q, sp_mov, LOOK)
    with pytest.raises(story.Refusal) as exc_m:
        stage.check_timeline(tl_mov, ch_mov, plan_q, drawings_q, sp_mov, text=ch_mov_text)
    assert exc_m.value.id == "hidden_target"
    assert "Replace `> query -> space.query_arrow @lands` with `> space.three_arrows` then `> query -> space.query_arrow @lands`." in exc_m.value.reason

    # 2c. lit_empty_label quotes offending line and gives corrected line with value
    ch_emp_text = (
        "B One.\n"
        "S A card sits plain.\n"
        "> query.plain @card\n"
        "S Look at its text.\n"
        "> query.text @text\n"
    )
    ch_emp = story.Chapter(1, ("One.",), (
        _sent("A card sits plain.", 0, Pose(_inst("query"), PoseName("plain"), cue=1)),
        _sent("Look at its text.", 0, Light(_inst("query"), PartName("text"), cue=3)),
    ))
    sp_emp = [_speak(s) for s in ch_emp.sentences]
    tl_emp = stage.stage(ch_emp, plan_q, drawings_q, sp_emp, LOOK)
    with pytest.raises(story.Refusal) as exc_e:
        stage.check_timeline(tl_emp, ch_emp, plan_q, drawings_q, sp_emp, text=ch_emp_text)
    assert exc_e.value.id == "lit_empty_label"
    assert "Replace `> query.text @text` with `> query.text (text) @text`." in exc_e.value.reason

    # 3. Chapter prompt cast listing shows standing words and hidden parts with showing poses
    plan_list = _query_plan()
    drawings_list = {
        "query": cast.parse_drawing(CARD_DRAWING, plan_list.cast["query"]),
        "space": cast.parse_drawing(SPACE_DRAWING, plan_list.cast["space"]),
    }
    captured: list[str] = []
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: (captured.append(prompt), (None, ""))[1])
    writers.chapter(plan_list, 1, drawings=drawings_list)
    prompt = captured[0]
    assert 'standing words: "fix flat tyre"' in prompt
    assert "hidden parts: query_arrow (shown in three_arrows), a_arrow (shown in three_arrows)" in prompt
    assert "{" not in prompt


def test_repeated_fault_on_same_beat_starts_next_message_with_repeat_notice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When a repair turn's answer is refused for the same id on the same beat as the attempt before it,
    the next message says so in its first sentence."""
    plan_text, bad_ch, good_ch = _sample_vector_plan_and_chapters(1)
    plan = story.parse_plan(plan_text, 1, text_min=stage.FLOOR)

    started: list[Fake] = []
    scripts: list[list[str]] = [
        [bad_ch, bad_ch],   # Writer 1: attempt 1 and repair both hit unreadable_text on beat 2
        [bad_ch, good_ch],  # Writer 2: attempt 1 repeats again; repair succeeds
    ]

    def start_proc(model: str) -> Fake:
        assert scripts, f"unexpected real writer start for {model}"
        f = Fake(scripts.pop(0), 0.0)
        started.append(f)
        return f

    monkeypatch.setattr(writers, "start", start_proc)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})

    def validate_crowded(text: str, ch: story.Chapter, used_plan: story.Plan) -> None:
        if text == bad_ch:
            raise story.Refusal(
                2,
                'beat 2 ("Second idea.") has 5 members on screen (query, doc_a, doc_b, encoder, space), '
                'and only 2 fit with their words at 48 px (`query` would be 42 px). '
                'Put fewer members on screen at once: make encoder, doc_b leave with `.exit`.',
                "unreadable_text",
            )

    last_fault: list[tuple[story.Refusal, str]] = []

    def run_writer(warn: str, rec: folder.AttemptRecorder | None) -> tuple[story.Chapter, str]:
        try:
            return writers.chapter(
                plan,
                1,
                log=lambda e: None,
                request="Vector search",
                warn=warn,
                record=rec,
                text_min=stage.FLOOR,
                validate=validate_crowded,
                prev_fault=last_fault[-1] if last_fault else None,
            )
        except story.Refusal as err:
            last_fault.append((err, err.text))
            raise

    ch, text = make.once_more(run_writer, "ch1")
    assert text == good_ch and ch.n == 1
    assert len(started) == 2
    # Writer 2's prompt received the repeated-fault notice in its warning's first sentence
    warn_line = started[1].prompts[0].strip().splitlines()[-1]
    assert warn_line.startswith("This is the same fault as before: beat 2 still has 5 members on screen")
    # Writer 2's repair message starts with the repeated-fault sentence as its very first sentence
    assert started[1].prompts[1].startswith("This is the same fault as before: beat 2 still has 5 members on screen")


def test_per_attempt_deadline_with_fake_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each turn (first attempt and repair turn) gets its own deadline instead of a whole-loop 72 s cap,
    while a turn that stalls past its own deadline still times out cleanly (tested with a fake clock)."""
    deadline = writers._expect(900)  # ~23.88 s; TRIES * deadline = ~71.63 s
    turn_limit = writers.TRIES * deadline

    # Part 1: Turn 1 (50 s) + Repair (50 s) = 100 s > 72 s succeeds because each turn gets its own limit
    clock_a = [0.0]

    class TimedFake(Fake):
        def __init__(self, answers: list[str], times: list[float], delay: float = 0.0) -> None:
            super().__init__(answers, delay=delay)
            self._times = list(times)

        def _speak(self, text: str) -> None:
            if self._times:
                clock_a[0] = max(clock_a[0], self._times.pop(0))
            super()._speak(text)

    scripts_a: list[Fake] = [
        TimedFake(["bad", "good"], [50.0, 100.0]),
        Fake(["stalled"], delay=30.0),
    ]
    monkeypatch.setattr(writers, "start", lambda model: scripts_a.pop(0))
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(writers, "_monotonic", lambda: clock_a[0])
    monkeypatch.setattr(writers, "_cond_wait", lambda cond, timeout=None: cond.wait(timeout=0.01))

    def check_good(text: str) -> str:
        if text != "good":
            raise story.Refusal(1, "need good", "no_form")
        return text

    out, text = writers.write("prompt", check_good, deadline, "ch1", lambda e: None)
    assert (out, text) == ("good", "good")
    assert clock_a[0] == 100.0 and clock_a[0] > turn_limit

    # Part 2: Both attempts stalling past their own per-turn deadline raise TimeoutError via fake clock
    clock_b = [0.0]
    started_b: list[Fake] = []

    def start_stalled(model: str) -> Fake:
        f = Fake(["never"], delay=30.0)
        started_b.append(f)
        return f

    def fake_wait_b(cond: threading.Condition, timeout: float | None = None) -> bool:
        notified = cond.wait(timeout=0.02)
        if not notified and timeout is not None and timeout > 0.0:
            clock_b[0] += timeout
        return notified

    monkeypatch.setattr(writers, "start", start_stalled)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(writers, "_monotonic", lambda: clock_b[0])
    monkeypatch.setattr(writers, "_cond_wait", fake_wait_b)

    t_wall = time.monotonic()
    with pytest.raises(TimeoutError, match="ch1: no answer the parser takes in 72 s"):
        writers.write("prompt", lambda t: t, deadline, "ch1", lambda e: None)
    assert time.monotonic() - t_wall < 2.0
    assert len(started_b) == 2 and all(not p.alive for p in started_b)
    assert clock_b[0] >= turn_limit


# F. Round 6: overall validation deadline (including Lints.keep) and floor-gated prompts -----------


def test_validation_deadline_bounds_figure_redo_keep_and_staging_in_one_line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stalled speech call inside Lints.keep / Lints.answer (figure redo) or stalled staging
    exceeds make.VALIDATE_WAIT and fails with one line naming what it waited for, without hanging."""
    # 1. Stalled speech inside Lints.keep during figure redo fails in one line naming speech
    film_dir = tmp_path / "fig_stall"
    (film_dir / "cast").mkdir(parents=True)
    plan_text = FIG_HASH_PLAN.replace(
        "C card | one entry, a key word with its value | key_word, value_tag | in_hand, filed, matched | small",
        "C space | a coordinate space | origin, query_arrow, a_arrow | empty, three_arrows | wide",
    )
    good_ch = (
        FIG_HASH
        .replace("> card.in_hand (owl) @owl", "> space.three_arrows @owl")
        .replace("> card.filed @file", "> space.query_arrow @file")
        .replace("> card.matched (owl) @find", "> space.three_arrows @find")
        .replace("> card.in_hand (slot 0) @zero", "> space.a_arrow @zero")
        .replace("> card.matched @there", "> space.origin @there")
    )
    (film_dir / "plan.txt").write_text(plan_text)
    (film_dir / "ch1.txt").write_text(good_ch)
    (film_dir / "request.txt").write_text("where a key goes in a hash table\n")
    (film_dir / stage.FLOOR_FILE).write_text("48\n")
    (film_dir / "cast" / "space.txt").write_text(SPACE_DRAWING)
    (film_dir / "cast" / "hashing.svg").write_text(HASH_48_SVG)

    release = threading.Event()
    in_answer = [False]
    orig_answer = make.Lints.answer

    def spy_answer(
        self: make.Lints,
        plan: story.Plan,
        ch: story.Chapter,
        *,
        deadline_at: float | None = None,
    ) -> list[str]:
        in_answer[0] = True
        try:
            return orig_answer(self, plan, ch, deadline_at=deadline_at)
        finally:
            in_answer[0] = False

    def speak_then_stall(text: str, ws: tuple[str, ...], keep: Path) -> words.Spoken:
        if in_answer[0]:
            release.wait(timeout=5.0)
        return _fake_speak(text, ws, keep)

    scripts: list[list[str]] = [[good_ch]]
    monkeypatch.setattr(make.Lints, "answer", spy_answer)
    monkeypatch.setattr(make, "_REAL_LINTS_ANSWER", spy_answer)
    monkeypatch.setattr(writers, "start", lambda model: Fake(scripts.pop(0), 0.0))
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(words, "speak", speak_then_stall)
    monkeypatch.setattr(make, "VALIDATE_WAIT", 0.15)

    t0 = time.monotonic()
    try:
        with pytest.raises(SystemExit) as exc:
            asyncio.run(make.redo(film_dir, 1, "keep it"))
    finally:
        release.set()
    assert time.monotonic() - t0 < 2.0
    line = str(exc.value.code)
    assert "\n" not in line
    assert "waiting for speech" in line
    assert (film_dir / "ch1.txt").read_text() == good_ch
    assert (film_dir / "cast" / "hashing.svg").read_text() == HASH_48_SVG

    # 2. Stalled staging in _validate_candidate fails with ValidationTimeout naming staging
    release_stage = threading.Event()

    def slow_stage(*a: object, **k: object) -> stage.Timeline:
        release_stage.wait(timeout=5.0)
        raise AssertionError("unreachable")

    monkeypatch.setattr(make, "_stage_call", slow_stage)
    plan_s = _query_plan()
    ch_s = story.Chapter(
        1,
        ("one",),
        (
            _sent(
                "Show the space and query.",
                0,
                Pose(_inst("space"), PoseName("three_arrows"), cue=0),
                Pose(_inst("query"), PoseName("plain"), cue=4),
            ),
        ),
    )
    f_dir = tmp_path / "stage_stall"
    (f_dir / "cast").mkdir(parents=True)
    (f_dir / "cast" / "space.txt").write_text(SPACE_DRAWING)
    (f_dir / "cast" / "query.txt").write_text(CARD_DRAWING)
    monkeypatch.setattr(words, "speak", _fake_speak)

    async def run_stage_timeout() -> None:
        fl = make.Film(f_dir, text_min=stage.FLOOR)
        loop = asyncio.get_running_loop()
        try:
            await asyncio.to_thread(
                make._validate_candidate,
                fl,
                loop,
                1,
                "B one\nS Show the space and query.\n> space.three_arrows\n> query.plain\n",
                ch_s,
                plan_s,
            )
        finally:
            fl.close()

    t1 = time.monotonic()
    try:
        with pytest.raises(make.ValidationTimeout, match=r"ch1 validation: timed out .* waiting for staging"):
            asyncio.run(run_stage_timeout())
    finally:
        release_stage.set()
    assert time.monotonic() - t1 < 2.0


def test_prompts_gate_48_px_numbers_to_48_px_films_and_share_standing_and_visibility_rules(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Chapter and drawing prompts include 48 px numbers and crowd limits only when text_min > TEXT_MIN,
    while standing-name and hidden-part rules apply to all films."""
    plan = _query_plan()
    captured: list[str] = []
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: (captured.append(prompt), (None, ""))[1])

    writers.chapter(plan, 1, text_min=None)
    writers.chapter(plan, 1, text_min=stage.TEXT_MIN)
    writers.chapter(plan, 1, text_min=stage.FLOOR)
    legacy_none, legacy_34, floor_48 = captured

    assert legacy_none == legacy_34
    for p in (legacy_none, legacy_34, floor_48):
        assert "{" not in p
        assert "Standing words:" in p
        assert "Hidden parts:" in p
        assert "Empty labels and absent members:" in p
    assert "48 px" not in legacy_none and "Crowd limit" not in legacy_none and "33 characters" not in legacy_none
    assert "48 px" in floor_48 and "Crowd limit" in floor_48 and "33 characters" in floor_48

    # Drawing prompt also gates its 48 px sentence to text_min > TEXT_MIN
    draw_prompts: list[str] = []

    def fake_ask_timed(prompt: str, model: str = "sonnet") -> tuple[str, writers.Timing]:
        draw_prompts.append(prompt)
        return CARD_DRAWING, {"first_text": 0.0, "first_line": 0.0, "done": 0.01, "tokens": 10}

    monkeypatch.setattr(writers, "ask_timed", fake_ask_timed)
    f = folder.Folder(tmp_path / "draw_prompt_check")
    asyncio.run(make.drawing(f, plan.cast["query"], plan, text_min=stage.TEXT_MIN))
    asyncio.run(make.drawing(f, plan.cast["query"], plan, text_min=stage.FLOOR))
    d_legacy, d_48 = draw_prompts
    assert "{" not in d_legacy and "{" not in d_48
    assert "48 px" not in d_legacy and "quoted in its brief" in d_legacy
    assert "48 px" in d_48 and "quoted in its brief" in d_48


# G. Round 7: crowded 48 px row fitting (margins/gaps + second row) and offline vs4 evidence -------


def _assert_48px_sampled_frames(tl: stage.Timeline, drawings: dict[str, cast.Drawing], label: str) -> None:
    """Assert that in every sampled frame of `tl`, every visible stage-set text is >= 48 px,
    inside the 1920x1080 frame, and disjoint from every other text."""
    n_frames = max(1, round(tl.seconds * stage.FPS))
    times: list[float] = []
    for k_idx, (s0, s1) in enumerate(tl.sentences):
        times.extend((s0 + 0.1, (s0 + s1) / 2, max(s0, s1 - 0.05)))
        if k_idx < len(tl.rests):
            times.append(tl.rests[k_idx][0])
    sample_frames = sorted({min(max(0, round(t * stage.FPS)), n_frames - 1) for t in times})
    assert sample_frames, label
    saw_any_text = False
    for i in sample_frames:
        t = i / stage.FPS
        aim = stage.camera(tl, t)
        whole_stage = len(aim) == 3 and abs(aim[2] - 1.0) <= 1e-4
        raw_texts = lint._walk(stage.frame(tl, drawings, i))[0]
        # Deduplicate exact lit-part highlight copies emitted at identical coordinates over the dimmed base label
        dedup: dict[tuple[str, float, float, float, float], lint.TextEntry] = {}
        for entry in raw_texts:
            key = (entry[0], round(entry[1], 1), round(entry[2], 1), round(entry[3], 1), round(entry[4], 1))
            prev = dedup.get(key)
            if prev is None or entry[6] > prev[6]:
                dedup[key] = entry
        visible: list[lint.TextEntry] = []
        for entry in dedup.values():
            _, x, y, w, h, font_px, _ = entry
            in_view = x + w > 0.0 and x < stage.WIDTH and y + h > 0.0 and y < stage.HEIGHT
            if not whole_stage and not in_view:
                continue
            saw_any_text = True
            assert font_px >= stage.FLOOR - 0.5, f"{label} frame {i}: {entry}"
            assert x >= -2.0 and y >= -2.0 and x + w <= stage.WIDTH + 2.0 and y + h <= stage.HEIGHT + 2.0, (
                f"{label} frame {i} outside frame: {entry}"
            )
            visible.append(entry)
        for idx_a, a in enumerate(visible):
            for b in visible[idx_a + 1:]:
                overlaps = (
                    a[1] + 1.0 < b[1] + b[3]
                    and b[1] + 1.0 < a[1] + a[3]
                    and a[2] + 1.0 < b[2] + b[4]
                    and b[2] + 1.0 < a[2] + a[4]
                )
                assert not overlaps, f"{label} frame {i} overlap: {a} vs {b}"
    assert saw_any_text, f"{label}: no text observed in sampled frames"


def test_round7_four_short_word_members_fit_at_48_px_and_legacy_layout_unchanged() -> None:
    """In a 48 px film, a beat of four members with short words (up to 14 chars each) fits cleanly
    at >= 48 px inside the frame with no overlap, while a legacy (34 px) film keeps the single-row layout."""
    phrases = ("laptop is dead", "PC won't boot", "laptop bags", "vector score")
    members = {
        f"c{i}": story.Member(f"c{i}", f'card {i} "{phrases[i]}"', ("text",), ("plain", "encoded"), "medium")
        for i in range(4)
    }
    plan = story.Plan("t", "r", "x 1", "paper", members, {}, (story.Head(1, "p", (), "o", "c"),))
    drawings = {mid: cast.parse_drawing(CARD_DRAWING, m) for mid, m in members.items()}
    ch = story.Chapter(1, ("All four cards share the beat.",), (
        _sent("First two cards appear.", 0, Pose(_inst("c0"), PoseName("plain"), cue=0), Pose(_inst("c1"), PoseName("plain"), cue=1)),
        _sent("Next two cards appear.", 0, Pose(_inst("c2"), PoseName("encoded"), "0.96", cue=0), Pose(_inst("c3"), PoseName("encoded"), "0.28", cue=1)),
    ))
    spoken = [_speak(s) for s in ch.sentences]
    tl_48 = stage.stage(ch, plan, drawings, spoken, LOOK, text_min=stage.FLOOR)
    _assert_48px_sampled_frames(tl_48, drawings, "four_short_words_48")
    # Verify two rows were used (two distinct row vertical centres among final homes)
    end_t = tl_48.sentences[-1][1] - 0.05
    cys_48 = {round(b[1] + b[3] / 2, 1) for a in tl_48.tracks for b in [stage.place(a, end_t)]}
    assert len(cys_48) == 2, cys_48

    # Legacy 34 px film lays out on one single row as before
    tl_34 = stage.stage(ch, plan, drawings, spoken, LOOK, text_min=stage.TEXT_MIN)
    end_t34 = tl_34.sentences[-1][1] - 0.05
    cys_34 = {round(b[1] + b[3] / 2, 1) for a in tl_34.tracks for b in [stage.place(a, end_t34)]}
    assert len(cys_34) == 1, cys_34


def test_round7_vs4_offline_evidence_shortfalls_stage_and_real_faults_still_refuse() -> None:
    """Offline evidence from trial-p2/vs4: all 41-46 px 3-or-4-member shortfall attempts and both
    accepted chapters stage cleanly at floor 48 with >= 48 px in-frame disjoint text, while attempts
    with real faults (lit hidden parts, overlapping values, encoder 808 px host need) are still refused."""
    vs4 = Path(__file__).parent / "fixtures" / "defaults" / "vs4"
    f = folder.Folder(vs4)
    plan = f.plan(text_min=stage.FLOOR)
    request = (vs4 / "request.txt").read_text(encoding="utf-8").strip()
    lk = cast.look(plan)
    drawings = {
        mid: f.drawing((vs4 / "cast" / f"{mid}.txt").read_text(encoding="utf-8"), m, cache=False)
        for mid, m in plan.cast.items()
    }

    def load(name: str, ch_n: int) -> tuple[str, story.Chapter, list[words.Spoken]]:
        raw = (vs4 / name).read_text(encoding="utf-8")
        ch = story.parse_chapter(raw, plan, ch_n, request=request, text_min=stage.FLOOR)
        return raw, ch, [_speak(s) for s in ch.sentences]

    # 1. Pure 41-46 px shortfall attempts (no other faults) and both accepted chapters: stage AND pass check_timeline
    for name, ch_n in (
        ("ch1_w2_a2.txt", 1),
        ("ch2_w2_a1.txt", 2),
        ("ch1_w2_a2_repair.txt", 1),
        ("ch1.txt", 1),
        ("ch2.txt", 2),
    ):
        raw, ch, sp = load(name, ch_n)
        tl = stage.stage(ch, plan, drawings, sp, lk, text_min=stage.FLOOR)
        stage.check_timeline(tl, ch, plan, drawings, sp, text=raw)
        _assert_48px_sampled_frames(tl, drawings, name)

    # 2. Attempts refused in vs4 for a 41-46 px shortfall that ALSO contain a hidden-part fault:
    #    stage.stage now succeeds with >= 48 px in-frame disjoint text, while check_timeline still refuses lit_hidden_part
    for name, ch_n in (
        ("ch1_w1_a1.txt", 1),
        ("ch2_w1_a1.txt", 2),
        ("ch1_w1_a1_repair.txt", 1),
        ("ch2_w1_a2.txt", 2),
    ):
        raw, ch, sp = load(name, ch_n)
        tl = stage.stage(ch, plan, drawings, sp, lk, text_min=stage.FLOOR)
        _assert_48px_sampled_frames(tl, drawings, name)
        with pytest.raises(story.Refusal) as exc_hid:
            stage.check_timeline(tl, ch, plan, drawings, sp, text=raw)
        assert exc_hid.value.id == "lit_hidden_part", (name, exc_hid.value)

    # 3. Attempts refused in vs4 for lit_hidden_part are still refused for lit_hidden_part
    for name, ch_n in (
        ("ch2_w1_a1_repair.txt", 2),
        ("ch2_w1_a2_repair.txt", 2),
    ):
        raw, ch, sp = load(name, ch_n)
        tl = stage.stage(ch, plan, drawings, sp, lk, text_min=stage.FLOOR)
        with pytest.raises(story.Refusal) as exc_h:
            stage.check_timeline(tl, ch, plan, drawings, sp, text=raw)
        assert exc_h.value.id == "lit_hidden_part", (name, exc_h.value)

    # 4. Attempts with overlapping values on docked members are still refused for overlap
    for name in ("ch1_w2_a1.txt", "ch1_w2_a1_repair.txt"):
        _, ch, sp = load(name, 1)
        with pytest.raises(story.Refusal) as exc_ov:
            stage.stage(ch, plan, drawings, sp, lk, text_min=stage.FLOOR)
        assert exc_ov.value.id == "unreadable_text" and "overlap" in exc_ov.value.reason, (name, exc_ov.value)

    # 5. Attempts where encoder needs 808 px wide (resting guests + plane part values) are still refused
    _, ch_enc, sp_enc = load("ch1_w3_a1.txt", 1)
    with pytest.raises(story.Refusal) as exc_enc:
        stage.stage(ch_enc, plan, drawings, sp_enc, lk, text_min=stage.FLOOR)
    assert exc_enc.value.id == "unreadable_text"
    assert "encoder" in exc_enc.value.reason and "808 px" in exc_enc.value.reason

    _, ch_enc2, sp_enc2 = load("ch1_w3_a1_repair.txt", 1)
    with pytest.raises(story.Refusal) as exc_enc2:
        stage.stage(ch_enc2, plan, drawings, sp_enc2, lk, text_min=stage.FLOOR)
    assert exc_enc2.value.id == "unreadable_text"


# H. Round 8: one repair turn for 48 px layout shortfalls, then accept and record ----------------


def _round8_plan_and_chapters() -> tuple[str, str, str]:
    plan_text = """\
T Crowded cards explain meaning
R Too many cards at once cannot fit at forty eight pixels.
X four cards 1, 2, 3, 4
L paper
C m0 | first card "flat screen deals" | text | plain, encoded | medium
C m1 | second card "flat screen deals" | text | plain, encoded | medium
C m2 | third card "flat screen deals" | text | plain, encoded | medium
C m3 | fourth card "flat screen deals" | text | plain, encoded | medium
C space | a coordinate space | origin, query_arrow, a_arrow | empty, three_arrows | wide
H 1 Crowded cards explain meaning clearly. | | opens: m0 | closes: space
"""
    shortfall_ch = (
        "B First beat brings the cards onto the stage.\n"
        "S Crowded cards start when the first two members step out onto the open stage together.\n"
        "> m0.plain\n"
        "> m1.plain\n"
        "S Then two more members step right beside them so four cards are waiting in the beat.\n"
        "> m2.plain\n"
        "> m3.plain\n"
        "S Each card carries standing words in its label box that must stay clearly readable throughout.\n"
        "> m0.text\n"
        "B Second beat names all four cards at once.\n"
        "S Now the first two cards switch pose while every other card stays named in this beat.\n"
        "> m0.encoded\n"
        "> m1.encoded\n"
        "S And the remaining two cards switch pose right beside them so nobody can step off stage.\n"
        "> m2.encoded\n"
        "> m3.encoded\n"
        "S Putting four wide labels side by side leaves far too little room for forty eight pixels.\n"
        "> m0.text\n"
        "B Third beat shows the space cleanly.\n"
        "S Next the wide coordinate space arrives in full view so every arrow sits ready for inspection.\n"
        "> space.three_arrows\n"
        "S Removing extra cards from one beat leaves every remaining label large, clear, and easy to read.\n"
        "> space.query_arrow\n"
        "S That keeps each phrase bold and sharp on a small phone screen from beginning to end.\n"
        "> m3.plain\n"
    )
    mixed_ch = shortfall_ch.replace("> space.three_arrows\n", "> space.empty\n", 1)
    return plan_text, shortfall_ch, mixed_ch


def test_round8_48px_shortfall_refused_first_then_accepted_recorded_rendered_and_linted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """First answer with a 48 px layout shortfall is refused; the writer's repair answer with only
    layout shortfalls (>= 34 px, no overlap/clipping) is accepted and recorded in attempts.jsonl,
    announced by make, reported by film lint with id unreadable_text, and film render of the
    accepted folder succeeds with identical frames."""
    import shutil

    plan_text, shortfall_ch, _ = _round8_plan_and_chapters()
    started: list[Fake] = []
    scripts: list[list[str]] = [[shortfall_ch, shortfall_ch]]

    def start_proc(model: str) -> Fake:
        assert scripts, f"unexpected writer start for {model}"
        f = Fake(scripts.pop(0), 0.0)
        started.append(f)
        return f

    def fake_ask_timed(prompt: str, model: str = "sonnet") -> tuple[str, writers.Timing]:
        raw = SPACE_DRAWING if "Brief: space:" in prompt else CARD_DRAWING
        return raw, {"first_text": 0.0, "first_line": 0.0, "done": 0.01, "tokens": 10}

    rendered_runs: list[tuple[stage.Timeline, list[str]]] = []

    def capture_render(tl: stage.Timeline, d: dict[str, cast.Drawing], out: Path) -> None:
        count = frames.frame_count(tl)
        idxs = sorted({*range(0, count, 5), count - 1})
        svgs = [stage.frame(tl, d, idx) for idx in idxs]
        rendered_runs.append((tl, svgs))
        out.write_bytes(b"pic")

    spoken_lines: list[str] = []
    monkeypatch.setattr(writers, "start", start_proc)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (story.parse_plan(plan_text, 1, text_min=stage.FLOOR), plan_text))
    monkeypatch.setattr(writers, "ask_timed", fake_ask_timed)
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(words, "speak", _fake_speak)
    monkeypatch.setattr(frames, "render", capture_render)
    monkeypatch.setattr(frames, "encode_audio", lambda s, out: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"mp4"))
    monkeypatch.setattr(sound, "track", lambda tl, spoken: (np.zeros(frames.frame_count(tl) * 800, np.float32),) * 2)
    monkeypatch.setattr(make, "say", spoken_lines.append)

    out_dir = tmp_path / "shortfall_film"
    asyncio.run(make.make("Crowded cards", 1, out_dir))

    # 1. Exactly one writer ran: first answer refused, repair turn accepted
    assert len(started) == 1 and len(started[0].prompts) == 2
    assert "48 px" in started[0].prompts[1]
    assert (out_dir / "film.mp4").is_file()
    assert (out_dir / "ch1.txt").read_text() == shortfall_ch
    assert (out_dir / stage.FLOOR_FILE).read_text().strip() == "48"

    # 2. attempts.jsonl records the first refusal and the accepted repair with its shortfalls
    ch_rows = [
        json.loads(ln)
        for ln in (out_dir / "attempts.jsonl").read_text().splitlines()
        if json.loads(ln)["for"] == "chapter"
    ]
    assert len(ch_rows) == 2
    assert ch_rows[0]["repair"] is False and ch_rows[0]["accepted"] is False and ch_rows[0]["taken"] is False
    assert ch_rows[0]["refusals"][0]["id"] == "unreadable_text"
    assert ch_rows[1]["repair"] is True and ch_rows[1]["accepted"] is True and ch_rows[1]["taken"] is True
    assert ch_rows[1]["refusals"]
    assert all(r["id"] == "unreadable_text" for r in ch_rows[1]["refusals"])
    assert any("47 px" in r["reason"] and "beat 2" in r["reason"] for r in ch_rows[1]["refusals"])

    # 3. make printed one summary line for chapter 1 naming member, size, beat, and film lint
    summary_lines = [ln for ln in spoken_lines if ln.startswith("chapter 1:") and "under 48 px" in ln]
    assert len(summary_lines) == 1
    assert "47 px in beat 2" in summary_lines[0] and "see film lint" in summary_lines[0]

    # 4. film lint stages the accepted folder and reports unreadable_text findings with member, beat, size
    findings = lint.lint(out_dir)
    ut_findings = [f for f in findings if f["rule"] == "unreadable_text"]
    assert ut_findings
    assert any(
        f["who"] == "m0" and "beat 2" in f["says"] and "47 px" in f["says"]
        for f in ut_findings
    ), ut_findings

    # 5. film render of the accepted folder (with .cache cleared to force fresh re-stage/re-render)
    #    succeeds and produces the exact same timeline and SVG frames as make did
    assert len(rendered_runs) == 1
    make_tl, make_svgs = rendered_runs[0]
    shutil.rmtree(out_dir / ".cache")
    asyncio.run(make.render(out_dir))
    assert len(rendered_runs) == 2
    render_tl, render_svgs = rendered_runs[1]
    assert render_tl.tracks == make_tl.tracks
    assert render_tl.camera == make_tl.camera
    assert render_tl.shortfalls == make_tl.shortfalls
    assert render_svgs == make_svgs


def test_round8_below_34_and_mixed_hidden_part_still_refused_on_repair(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1. Text below the legacy 34 px floor is still refused even with allow_shortfall=True and on repair.
    2. A repair answer with both a 48 px layout shortfall and a lit_hidden_part fault is still refused."""
    plan_text, shortfall_ch, mixed_ch = _round8_plan_and_chapters()

    # 1a. Direct stage.stage with allow_shortfall=True still refuses below 34 px
    tiny_plan = story.Plan(
        "t", "r", "x 1", "paper",
        {"card": story.Member("card", 'a tiny label "flat screen deals"', ("text",), ("plain", "lit"), "medium")},
        {},
        (story.Head(1, "p", (), "o", "c"),),
    )
    tiny_drawings = {"card": cast.parse_drawing(TINY_LABEL_DRAWING, tiny_plan.cast["card"])}
    tiny_ch = story.Chapter(1, ("one",), (_sent("Card shows alone.", 0, Pose(_inst("card"), PoseName("plain"), cue=0)),))
    with pytest.raises(story.Refusal) as exc_tiny:
        stage.stage(
            tiny_ch, tiny_plan, tiny_drawings, [_speak(tiny_ch.sentences[0])], LOOK,
            text_min=stage.FLOOR, allow_shortfall=True,
        )
    assert exc_tiny.value.id == "unreadable_text"

    # Common mocks for make.make tests
    scripts: list[list[str]] = []
    started: list[Fake] = []

    def start_proc(model: str) -> Fake:
        assert scripts, f"unexpected writer start for {model}"
        f = Fake(scripts.pop(0), 0.0)
        started.append(f)
        return f

    monkeypatch.setattr(writers, "start", start_proc)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (story.parse_plan(plan_text, 1, text_min=stage.FLOOR), plan_text))
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(words, "speak", _fake_speak)
    monkeypatch.setattr(frames, "render", lambda tl, d, out: out.write_bytes(b"pic"))
    monkeypatch.setattr(frames, "encode_audio", lambda s, out: out.write_bytes(b"aac"))
    monkeypatch.setattr(frames, "join", lambda pics, audio, out: out.write_bytes(b"mp4"))
    monkeypatch.setattr(sound, "track", lambda tl, spoken: (np.zeros(frames.frame_count(tl) * 800, np.float32),) * 2)

    # 1b. End-to-end make: below 34 px (m0 with TINY_LABEL_DRAWING) is refused across all 3 writers
    def tiny_m0_draw(prompt: str, model: str = "sonnet") -> tuple[str, writers.Timing]:
        if "Brief: space:" in prompt:
            raw = SPACE_DRAWING
        elif "Brief: m0:" in prompt:
            raw = TINY_LABEL_DRAWING.replace("pose lit", "pose encoded")
        else:
            raw = CARD_DRAWING
        return raw, {"first_text": 0.0, "first_line": 0.0, "done": 0.01, "tokens": 10}

    monkeypatch.setattr(writers, "ask_timed", tiny_m0_draw)
    scripts[:] = [[shortfall_ch, shortfall_ch]] * 3
    below_dir = tmp_path / "below_34_film"
    with pytest.raises(SystemExit, match="3 writers"):
        asyncio.run(make.make("Crowded cards", 1, below_dir))
    assert len(started) == make.WRITERS == 3
    assert not (below_dir / "ch1.txt").exists()
    below_rows = [
        json.loads(ln)
        for ln in (below_dir / "attempts.jsonl").read_text().splitlines()
        if json.loads(ln)["for"] == "chapter"
    ]
    assert len(below_rows) == 6
    assert all(r["accepted"] is False and r["refusals"][0]["id"] == "unreadable_text" for r in below_rows)

    # 2. Mixed answer (47 px shortfall + lit_hidden_part) is still refused on the repair turn
    def normal_draw(prompt: str, model: str = "sonnet") -> tuple[str, writers.Timing]:
        raw = SPACE_DRAWING if "Brief: space:" in prompt else CARD_DRAWING
        return raw, {"first_text": 0.0, "first_line": 0.0, "done": 0.01, "tokens": 10}

    monkeypatch.setattr(writers, "ask_timed", normal_draw)
    monkeypatch.setattr(writers, "_pool", {})
    started.clear()
    scripts[:] = [[shortfall_ch, mixed_ch]] * 3
    mixed_dir = tmp_path / "mixed_film"
    with pytest.raises(SystemExit, match="3 writers"):
        asyncio.run(make.make("Crowded cards", 1, mixed_dir))
    assert len(started) == make.WRITERS == 3
    assert not (mixed_dir / "ch1.txt").exists()
    mixed_rows = [
        json.loads(ln)
        for ln in (mixed_dir / "attempts.jsonl").read_text().splitlines()
        if json.loads(ln)["for"] == "chapter"
    ]
    assert len(mixed_rows) == 6
    repairs = [r for r in mixed_rows if r["repair"] is True]
    assert len(repairs) == 3
    assert all(r["accepted"] is False and r["refusals"][0]["id"] == "lit_hidden_part" for r in repairs)
