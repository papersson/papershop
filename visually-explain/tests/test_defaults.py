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

from film import cast, direction, figure, folder, lint, make, screens, sound, story, sync, words, writers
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
        "S Vector search starts with an open and bright coordinate space sitting clearly right on the stage.\n"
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

    # 3. Three-round budget: persistent failure stops after 3 rounds * 2 turns = 6 attempts, hands back
    #    the stageable refused attempt with faults.txt and refused.json, and exits EXIT_NOT_CLEAN (3).
    started.clear()
    scripts[:] = [[bad_ch, bad_ch], [bad_ch, bad_ch], [bad_ch, bad_ch], [bad_ch, bad_ch]]
    monkeypatch.setattr(writers, "_pool", {})
    rendered.clear()
    fail_dir = tmp_path / "failed_film"
    with pytest.raises(SystemExit) as exc_fail:
        asyncio.run(make.make("Vector search", 1, fail_dir))
    assert exc_fail.value.code == make.EXIT_NOT_CLEAN == 3
    assert len(started) == make.WRITERS == 3
    assert sum(len(p.prompts) for p in started) == 6
    assert "three_arrows" in started[2].prompts[0]
    assert len(rendered) == 1
    assert (fail_dir / "plan.txt").is_file()
    assert (fail_dir / stage.FLOOR_FILE).read_text().strip() == str(stage.FLOOR)
    assert (fail_dir / "attempts.jsonl").is_file()
    assert (fail_dir / "film.mp4").is_file()
    assert (fail_dir / "faults.txt").is_file()
    ref_fail = folder.read_refused(fail_dir)
    assert 1 in ref_fail and ref_fail[1].kind == "refused_attempt"
    assert ref_fail[1].refusals and ref_fail[1].refusals[0].id == "lit_hidden_part"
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


def test_stage_suppresses_overlapping_numbered_part_numbers_at_48_px() -> None:
    """In 48 px films (`floor.txt`), when a member's own automatic digits cannot all be set apart at
    the floor size (e.g. vertically stacked numbered parts), the stage draws none of that member's
    digits and refuses nothing, and `sync` reads the same decision; legacy mode (`text_min=TEXT_MIN`)
    still draws them unchanged."""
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
    sp = [_speak(ch.sentences[0])]
    tl = stage.stage(ch, plan, drawings, sp, LOOK, text_min=stage.FLOOR)
    t_mid = (tl.sentences[0][0] + tl.sentences[0][1]) / 2.0
    texts = lint.read(stage.frame(tl, drawings, round(t_mid * stage.FPS)))[0]
    assert not any(txt in ("0", "1") for txt, *_ in texts), texts
    seen = lint.Seen(plan, ch, tl, drawings, spoken=sp)
    assert not any(txt in ("0", "1") for txt, _ in sync._visible_text_entries_at(seen, t_mid))

    # Legacy mode (no floor.txt) still draws the digits unchanged.
    tl_leg = stage.stage(ch, plan, drawings, sp, LOOK, text_min=stage.TEXT_MIN)
    t_leg = (tl_leg.sentences[0][0] + tl_leg.sentences[0][1]) / 2.0
    texts_leg = lint.read(stage.frame(tl_leg, drawings, round(t_leg * stage.FPS)))[0]
    assert {"0", "1"} <= {txt for txt, *_ in texts_leg}, texts_leg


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


def test_stage_auto_wraps_long_code_lines_at_48_px_preserving_marks_tokens_and_overflow_refusal() -> None:
    """Taste 8.3: long code lines auto-wrap at >= 48 px with hanging indent, gutter numbers only on first
    visual rows, syntax colours preserved across wrapped strings/comments, underlines on every wrapped
    row of a marked line, hard-wrap fallback for unbreakable tokens, and refusal on vertical overflow."""
    # 1. Long indented lines with string literal + unbreakable token wrap cleanly at >= 48 px alone.
    long_lines = (
        'def summarize_entry(bucket_entries, target_key):',
        '    label = "a long string literal that crosses the fifty-one column wrap boundary cleanly"',
        '    return hash_token_' + 'x' * 55,
    )
    plan = story.Plan(
        "t", "r", "x 1", "night",
        {},
        {"prog": story.Code("prog", "python", long_lines)},
        (story.Head(1, "p", (), "o", "c"),),
    )
    ch = story.Chapter(1, ("one",), (
        _sent("Type the wrapped code lines into the editor panel slowly and clearly now.", 0,
              direction.Type(_inst("prog"), 1, 3, "1-3", cue=0)),
        _sent("Mark the wrapped string line.", 0, direction.Mark(_inst("prog"), 2, "2", cue=0)),
    ))
    look = cast.look(plan)
    tl = stage.stage(ch, plan, {}, [_speak(s) for s in ch.sentences], look, text_min=stage.FLOOR)
    actor = next(a for a in tl.tracks if a.id == "prog")
    assert actor.code_cols is not None
    rows = stage._code_rows(actor.lines, actor.code_cols)
    assert len(rows) > len(long_lines)
    assert all(r.indent + (r.end - r.start) <= actor.code_cols for r in rows)
    # Continuation rows of indented line 2 carry hanging indent > original 4-space indent
    l2_rows = [r for r in rows if r.line == 1]
    assert len(l2_rows) >= 2 and l2_rows[0].first and all(not r.first and r.indent > 4 for r in l2_rows[1:])
    # Rendered still of mark sentence (all typed lines settled): all text >= 48 px, line numbers only 1/2/3,
    # multiple underlines for line 2, and string colour preserved across wrapped rows.
    st_tl, st_i = stage.still(tl, 1)
    svg = stage.frame(st_tl, {}, st_i)
    texts = lint.read(svg)[0]
    assert texts and all(x[5] >= 48.0 - 0.5 for x in texts)
    gutter_nums = [x[0] for x in texts if x[0].isdigit()]
    assert gutter_nums == ["1", "2", "3"]
    assert svg.count('data-mark="prog.2"') == len(l2_rows)
    # Syntax colour of string literal (accent2) survives onto continuation row of line 2
    import re as _re
    panel = cast._mix(look.colours["paper"], look.colours["ink"], 0.05)
    want_str_col = look.colours["accent2"] if cast._contrast(look.colours["accent2"], panel) >= stage.CODE_SEEN else look.colours["ink"]
    assert 'boundary cleanly"' in svg
    assert _re.search(rf'<tspan fill="{_re.escape(want_str_col)}">[^<]*boundary cleanly"</tspan>', svg)

    # 2. Code beside a drawing wraps to fit its side share at 48 px instead of crowding the drawing.
    plan_side = story.Plan(
        "t", "r", "x 1", "paper",
        {"card": story.Member("card", 'a card "key"', ("text",), ("plain",), "small")},
        {"prog": story.Code("prog", "python", (
            "def lookup_value(table, key):",
            "    return table[hash(key) % 8]",
        ))},
        (story.Head(1, "p", (), "o", "c"),),
    )
    drawings_side = {"card": cast.parse_drawing(CARD_DRAWING, plan_side.cast["card"])}
    ch_side = story.Chapter(1, ("one",), (
        _sent("Show the card and code.", 0,
              Pose(_inst("card"), PoseName("plain"), cue=0),
              direction.Type(_inst("prog"), 1, 2, "1-2", cue=1)),
    ))
    tl_side = stage.stage(ch_side, plan_side, drawings_side, [_speak(ch_side.sentences[0])], LOOK, text_min=stage.FLOOR)
    _assert_48px_sampled_frames(tl_side, drawings_side, "auto_wrap_code_beside_drawing")

    # 3. Wrapping that still exceeds vertical height at 48 px refuses with unreadable_text.
    too_tall = tuple(f"result_{i} = compute_long_expression_value(alpha_{i}, beta_{i})" for i in range(7))
    plan_tall = story.Plan(
        "t", "r", "x 1", "paper",
        {},
        {"prog": story.Code("prog", "python", too_tall)},
        (story.Head(1, "p", (), "o", "c"),),
    )
    ch_tall = story.Chapter(1, ("one",), (
        _sent("Type too many wrapped rows.", 0, direction.Type(_inst("prog"), 1, 7, "1-7", cue=0)),
    ))
    with pytest.raises(story.Refusal) as exc_tall:
        stage.stage(ch_tall, plan_tall, {}, [_speak(ch_tall.sentences[0])], LOOK, text_min=stage.FLOOR)
    assert exc_tall.value.id == "unreadable_text"

    # 4. Legacy 34 px floor does not auto-wrap.
    tl_legacy = stage.stage(ch, plan, {}, [_speak(s) for s in ch.sentences], look, text_min=stage.TEXT_MIN)
    assert next(a for a in tl_legacy.tracks if a.id == "prog").code_cols is None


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
        "S Vector search starts with an open and bright coordinate space sitting clearly right on the stage.\n"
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
    assert make.DRAWING_FLOOR_48 not in d_legacy and "quoted in its brief" in d_legacy
    assert make.DRAWING_FLOOR_48 in d_48 and "quoted in its brief" in d_48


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

    # 2b. ch1_w1_a1.txt beat 2 has query_card -> encoder.intake_slot while doc_b sits directly above encoder
    #     leaving only 373 px below doc_b (query_card at 48 px is 492 px tall): strict 48 px refuses naming
    #     doc_b and `.exit`; under allow_shortfall=True the guest rule scales query_card down (>= 34 px,
    #     recording a shortfall) to clear doc_b, and check_timeline still refuses lit_hidden_part.
    raw_g, ch_g, sp_g = load("ch1_w1_a1.txt", 1)
    with pytest.raises(story.Refusal) as exc_g48:
        stage.stage(ch_g, plan, drawings, sp_g, lk, text_min=stage.FLOOR)
    assert exc_g48.value.id == "unreadable_text"
    assert "query_card" in exc_g48.value.reason
    assert "doc_b" in exc_g48.value.reason
    assert "> doc_b.exit" in exc_g48.value.reason
    tl_g = stage.stage(ch_g, plan, drawings, sp_g, lk, text_min=stage.FLOOR, allow_shortfall=True)
    assert tl_g.shortfalls and any(
        sf.beat == 2 and sf.member == "query_card" and stage.TEXT_MIN <= sf.size < stage.FLOOR
        for sf in tl_g.shortfalls
    ), tl_g.shortfalls
    _assert_guest_frames_clean(tl_g, drawings, "ch1_w1_a1.txt", min_font=stage.TEXT_MIN)
    with pytest.raises(story.Refusal) as exc_ghid:
        stage.check_timeline(tl_g, ch_g, plan, drawings, sp_g, text=raw_g)
    assert exc_ghid.value.id == "lit_hidden_part", exc_ghid.value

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

    # 5. Attempts where encoder holds both query_card (output_tray) and doc_a (intake_slot) beside doc_b
    #    in beat 3 cannot fit both resting guests apart at 48 px (neither stacked 492+754=1246 > 1044 px
    #    nor side-by-side 591+607=1198 px left of doc_b) -> refused by the guest rule naming query_card and `.exit`
    _, ch_enc, sp_enc = load("ch1_w3_a1.txt", 1)
    with pytest.raises(story.Refusal) as exc_enc:
        stage.stage(ch_enc, plan, drawings, sp_enc, lk, text_min=stage.FLOOR)
    assert exc_enc.value.id == "unreadable_text"
    assert (
        "encoder" in exc_enc.value.reason
        and "doc_a" in exc_enc.value.reason
        and "query_card" in exc_enc.value.reason
        and "> query_card.exit" in exc_enc.value.reason
        and "cannot fit clear at 48 px" in exc_enc.value.reason
    ), exc_enc.value.reason

    _, ch_enc2, sp_enc2 = load("ch1_w3_a1_repair.txt", 1)
    with pytest.raises(story.Refusal) as exc_enc2:
        stage.stage(ch_enc2, plan, drawings, sp_enc2, lk, text_min=stage.FLOOR)
    assert exc_enc2.value.id == "unreadable_text"
    assert (
        "encoder" in exc_enc2.value.reason
        and "doc_a" in exc_enc2.value.reason
        and "query_card" in exc_enc2.value.reason
        and "> query_card.exit" in exc_enc2.value.reason
    ), exc_enc2.value.reason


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
    with pytest.raises(SystemExit) as exc_below:
        asyncio.run(make.make("Crowded cards", 1, below_dir))
    assert exc_below.value.code == make.EXIT_NOT_CLEAN == 3
    assert len(started) == make.WRITERS == 3
    assert (below_dir / "film.mp4").is_file()
    assert (below_dir / "faults.txt").is_file()
    ref_below = folder.read_refused(below_dir)
    assert 1 in ref_below and ref_below[1].kind == "placeholder_card"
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
    with pytest.raises(SystemExit) as exc_mixed:
        asyncio.run(make.make("Crowded cards", 1, mixed_dir))
    assert exc_mixed.value.code == make.EXIT_NOT_CLEAN == 3
    assert len(started) == make.WRITERS == 3
    assert (mixed_dir / "film.mp4").is_file()
    assert (mixed_dir / "faults.txt").is_file()
    ref_mixed = folder.read_refused(mixed_dir)
    assert 1 in ref_mixed and ref_mixed[1].kind == "refused_attempt"
    mixed_rows = [
        json.loads(ln)
        for ln in (mixed_dir / "attempts.jsonl").read_text().splitlines()
        if json.loads(ln)["for"] == "chapter"
    ]
    assert len(mixed_rows) == 6
    repairs = [r for r in mixed_rows if r["repair"] is True]
    assert len(repairs) == 3
    assert all(r["accepted"] is False and r["refusals"][0]["id"] == "lit_hidden_part" for r in repairs)


# I. Stage B round 2: 48 px guest placement rule & host shortfall accept-after-one-repair ---------


def _box_hits(a: stage.Box, b: stage.Box, tol: float = 1.0) -> bool:
    return (
        a[0] + tol < b[0] + b[2]
        and b[0] + tol < a[0] + a[2]
        and a[1] + tol < b[1] + b[3]
        and b[1] + tol < a[1] + a[3]
    )


def _assert_guest_frames_clean(
    tl: stage.Timeline,
    drawings: dict[str, cast.Drawing],
    label: str,
    *,
    min_font: int = stage.TEXT_MIN,
) -> int:
    """Assert on every non-moving frame of `tl` that:
    1. No member's box overlaps another member's box except a guest and its own host.
    2. Every resting guest's centre lies inside its host part's box, or (when moved by the rule)
       the guest stays over its host's box inside the frame.
    3. Every rendered text box is in-frame, >= `min_font`, disjoint from every other text box,
       and disjoint from every visible member that is not its own (or its own host for a guest).
    Returns the number of non-moving frames checked."""
    n_frames = max(1, round(tl.seconds * stage.FPS))
    checked = 0
    last_svg_key: tuple[object, ...] | None = None
    saw_guest = False

    for i in range(n_frames):
        t = i / stage.FPS
        if (
            any(m.t0 - stage.EPS < t < m.t1 - stage.EPS for a in tl.tracks for m in a.moves)
            or any(ct - stage.EPS < t < ct + stage.CAMERA - stage.EPS for ct, _ in tl.camera)
        ):
            continue
        checked += 1
        seen = [(a, box, op) for a, box, op in stage.scene(tl, t) if op > 0.05 and a.kind != "link"]
        by_id = {a.id: (a, box) for a, box, _ in seen}
        dock_of = {a.id: stage._docked_to(a, t) for a, _, _ in seen}

        # 1. Member-to-member disjointness (except guest and its own host)
        for idx_a, (aa, ba, _) in enumerate(seen):
            for ab, bb, _ in seen[idx_a + 1:]:
                da, db = dock_of[aa.id], dock_of[ab.id]
                if (da is not None and str(da.host) == ab.id) or (db is not None and str(db.host) == aa.id):
                    continue
                assert not _box_hits(ba, bb), f"{label} frame {i} (t={t:.2f}s): {aa.id} {ba} overlaps {ab.id} {bb}"

        # 2. Guest placement over host part (or moved over host box inside frame)
        for a, ba, _ in seen:
            dt = dock_of[a.id]
            if dt is None:
                continue
            saw_guest = True
            host_id = str(dt.host)
            assert host_id in by_id, f"{label} frame {i}: guest {a.id} host {host_id} not visible"
            host_a, hb = by_id[host_id]
            assert ba[0] >= -1.0 and ba[1] >= -1.0 and ba[0] + ba[2] <= stage.WIDTH + 1.0 and ba[1] + ba[3] <= stage.HEIGHT + 1.0, (
                f"{label} frame {i}: guest {a.id} outside frame: {ba}"
            )
            gcx, gcy = ba[0] + ba[2] / 2.0, ba[1] + ba[3] / 2.0
            part_s = str(dt.part) if dt.part is not None else ""
            pbox = stage._part_screen_box(drawings[host_a.member], part_s, hb)
            in_part = (
                pbox[0] - 1.5 <= gcx <= pbox[0] + pbox[2] + 1.5
                and pbox[1] - 1.5 <= gcy <= pbox[1] + pbox[3] + 1.5
            )
            over_host = stage._overlaps(ba, hb)
            assert in_part or over_host, (
                f"{label} frame {i}: guest {a.id} ({ba}) neither centred on {host_id}.{part_s} ({pbox}) "
                f"nor overlapping {host_id} ({hb})"
            )

        # 3. Text boxes: run SVG walk whenever scene, camera, pose, or text state changes
        aim = stage.camera(tl, t)
        svg_key = (
            tuple(
                (
                    a.id,
                    round(ba[0], 1),
                    round(ba[1], 1),
                    round(ba[2], 1),
                    round(ba[3], 1),
                    round(op, 1),
                    stage._label_words(a, t, drawings[a.member])[:2] if a.member in drawings else ("", ""),
                    tuple((p, w) for p, w, u in stage._part_words(a, t, drawings[a.member]) if u > 0.05)
                    if a.member in drawings
                    else (),
                )
                for a, ba, op in seen
            ),
            tuple(round(v, 3) for v in (aim if len(aim) == 3 else (*aim[0], *aim[1]))),
        )
        if svg_key == last_svg_key:
            continue
        last_svg_key = svg_key

        views = aim if len(aim) == 2 else (aim,)
        whole_stage = len(views) == 1 and abs(views[0][2] - 1.0) <= 1e-4
        raw_texts = lint._walk(stage.frame(tl, drawings, i))[0]
        dedup: dict[tuple[str, float, float, float, float], lint.TextEntry] = {}
        for entry in raw_texts:
            key = (entry[0], round(entry[1], 1), round(entry[2], 1), round(entry[3], 1), round(entry[4], 1))
            prev = dedup.get(key)
            if prev is None or entry[6] > prev[6]:
                dedup[key] = entry
        visible_texts: list[lint.TextEntry] = []
        for entry in dedup.values():
            _, x, y, w, h, font_px, _ = entry
            in_view = x + w > 0.0 and x < stage.WIDTH and y + h > 0.0 and y < stage.HEIGHT
            if not whole_stage and not in_view:
                continue
            assert font_px >= min_font - 0.5, f"{label} frame {i}: small text {entry}"
            assert x >= -2.0 and y >= -2.0 and x + w <= stage.WIDTH + 2.0 and y + h <= stage.HEIGHT + 2.0, (
                f"{label} frame {i}: text outside frame {entry}"
            )
            visible_texts.append(entry)

        # Text-to-text disjointness
        for idx_t, ta in enumerate(visible_texts):
            tba: stage.Box = (ta[1], ta[2], ta[3], ta[4])
            for tb in visible_texts[idx_t + 1:]:
                tbb: stage.Box = (tb[1], tb[2], tb[3], tb[4])
                assert not _box_hits(tba, tbb), f"{label} frame {i}: text overlap {ta} vs {tb}"

        # Text-to-non-owner member disjointness (project member boxes into the active view(s))
        if len(views) == 1:
            cx, cy, z = views[0]
            view_members: list[tuple[str, stage.Box]] = [
                (
                    a.id,
                    (
                        stage.WIDTH / 2.0 + (ba[0] - cx) * z,
                        stage.HEIGHT / 2.0 + (ba[1] - cy) * z,
                        ba[2] * z,
                        ba[3] * z,
                    ),
                )
                for a, ba, _ in seen
            ]
            # Build exact candidate owners for each text string
            text_owners: dict[str, set[str]] = {}
            for a, _, _ in seen:
                if a.member not in drawings:
                    continue
                d_a = drawings[a.member]
                if d_a.label is not None:
                    nm, vl, _ = stage._label_words(a, t, d_a)
                    for piece in (nm, vl, f"{nm} {vl}".strip()):
                        if piece:
                            text_owners.setdefault(piece, set()).add(a.id)
                for _, pw_s, pu in stage._part_words(a, t, d_a):
                    if pu > 0.05:
                        text_owners.setdefault(pw_s, set()).add(a.id)
                for s_v, e_v, vt in () if d_a.label else a.values:
                    if s_v - stage.FADE < t < e_v + stage.FADE:
                        text_owners.setdefault(vt, set()).add(a.id)
            for entry in visible_texts:
                txt, tx, ty, tw, th, _, _ = entry
                tbox: stage.Box = (tx, ty, tw, th)
                tcx_t, tcy_t = tx + tw / 2.0, ty + th / 2.0
                cands = text_owners.get(txt, set())
                owner_id: str | None = None
                if len(cands) == 1:
                    owner_id = next(iter(cands))
                elif cands:
                    owner_id = min(
                        cands,
                        key=lambda oid: min(
                            (
                                abs(tcx_t - (mb[0] + mb[2] / 2.0)) + abs(tcy_t - (mb[1] + mb[3] / 2.0))
                                for mid, mb in view_members
                                if mid == oid
                            ),
                            default=1e9,
                        ),
                    )
                if owner_id is None:
                    continue
                owner_host = str(dock_of[owner_id].host) if dock_of.get(owner_id) is not None else None
                for mid, mbox in view_members:
                    if mid == owner_id or mid == owner_host:
                        continue
                    assert not _box_hits(tbox, mbox), (
                        f"{label} frame {i}: text {entry!r} of {owner_id} overlaps member {mid} ({mbox})"
                    )

    assert checked > 0 and saw_guest, f"{label}: checked={checked}, saw_guest={saw_guest}"
    return checked


def test_guest_fixture_vs1_ch1_and_ch2_no_overlap_and_centred_on_host_part() -> None:
    """Offline test on the copied trial-p3/vs1 fixture (`tests/fixtures/defaults/guest/`):
    ch1 stages cleanly with no member or text overlaps on every non-moving frame and `query`
    resting centred on `encoder.intake` (never covering `doc_b`); ch2 either stages with the
    same invariants or refuses with `unreadable_text` naming the member in the way."""
    guest_dir = Path(__file__).parent / "fixtures" / "defaults" / "guest"
    f = folder.Folder(guest_dir)
    assert stage.read_floor(guest_dir) == stage.FLOOR == 48
    plan = f.plan(text_min=stage.FLOOR)
    lk = cast.look(plan)
    drawings = {
        mid: f.drawing((guest_dir / "cast" / f"{mid}.txt").read_text(encoding="utf-8"), m, cache=False)
        for mid, m in plan.cast.items()
    }

    # Chapter 1 must stage cleanly under allow_shortfall=True and pass every non-moving frame invariant
    raw1 = (guest_dir / "ch1.txt").read_text(encoding="utf-8")
    ch1 = story.parse_chapter(raw1, plan, 1, text_min=stage.FLOOR)
    sp1 = [_speak(s) for s in ch1.sentences]
    tl1 = stage.stage(ch1, plan, drawings, sp1, lk, text_min=stage.FLOOR, allow_shortfall=True)
    stage.check_timeline(tl1, ch1, plan, drawings, sp1, text=raw1)
    _assert_guest_frames_clean(tl1, drawings, "guest/ch1")

    # Specifically check Beat 2 (`query -> encoder.intake`): query rests centred on encoder.intake, clear of doc_b
    s5_end = tl1.sentences[5][1] - 0.05
    seen_b2 = {a.id: (a, b, op) for a, b, op in stage.scene(tl1, s5_end) if op > 0.05}
    assert "query" in seen_b2 and "encoder" in seen_b2
    qb = seen_b2["query"][1]
    eb = seen_b2["encoder"][1]
    intake_box = stage._part_screen_box(drawings["encoder"], "intake", eb)
    qcx, qcy = qb[0] + qb[2] / 2.0, qb[1] + qb[3] / 2.0
    assert intake_box[0] - 1.5 <= qcx <= intake_box[0] + intake_box[2] + 1.5
    assert "doc_b" not in seen_b2 or not _box_hits(qb, seen_b2["doc_b"][1])

    # Chapter 2: either stages cleanly satisfying all frame invariants, or refuses naming the blocking member
    raw2 = (guest_dir / "ch2.txt").read_text(encoding="utf-8")
    ch2 = story.parse_chapter(raw2, plan, 2, text_min=stage.FLOOR)
    sp2 = [_speak(s) for s in ch2.sentences]
    try:
        tl2 = stage.stage(ch2, plan, drawings, sp2, lk, text_min=stage.FLOOR, allow_shortfall=True)
    except story.Refusal as exc2:
        assert exc2.id == "unreadable_text"
        assert ".exit" in exc2.reason
        assert any(name in exc2.reason for name in plan.cast), exc2.reason
    else:
        stage.check_timeline(tl2, ch2, plan, drawings, sp2, text=raw2)
        _assert_guest_frames_clean(tl2, drawings, "guest/ch2")


def test_48px_guest_rule_centre_move_scale_refuse_multi_and_legacy_unchanged() -> None:
    """Unit tests covering every clause of the 48 px guest rule and legacy byte-compatibility:
    1. Guest with words centres on its host part.
    2. Guest moves over its host's box away from a neighbouring member at 48 px.
    3. Guest scales down (34..47 px) with a recorded shortfall when 48 px does not fit.
    4. Guest that still overlaps at 34 px refuses with `unreadable_text` naming blocker and `.exit`.
    5. Two guests on one host are placed apart from each other.
    6. Legacy 34 px folder (no `floor.txt`) keeps legacy `_seats` placement unchanged."""
    host_drawing = """\
part box pivot 100 100
 rect 10 10 180 180 r8 f=accent2
 part left_slot pivot 40 100
  rect 20 70 40 60 r4 f=paper
 end
 part right_slot pivot 160 100
  rect 140 70 40 60 r4 f=paper
 end
end
pose idle
"""

    def make_plan_and_drawings(specs: dict[str, tuple[str, str]]) -> tuple[story.Plan, dict[str, cast.Drawing]]:
        members: dict[str, story.Member] = {}
        drawings_m: dict[str, cast.Drawing] = {}
        for mid, (desc, sz) in specs.items():
            if mid == "host":
                m = story.Member("host", desc, ("left_slot", "right_slot"), ("idle",), sz)
                drawings_m[mid] = cast.parse_drawing(host_drawing, m)
            else:
                m = story.Member(mid, desc, ("text",), ("plain", "encoded"), sz)
                drawings_m[mid] = cast.parse_drawing(CARD_DRAWING, m)
            members[mid] = m
        pl = story.Plan("t", "r", "x 1", "paper", members, {}, (story.Head(1, "p", (), "o", "c"),))
        return pl, drawings_m

    # 1. Single guest with words centres on host part
    pl1, dr1 = make_plan_and_drawings({"host": ("a host box", "medium"), "g": ('card "item"', "small")})
    ch1 = story.Chapter(1, ("One guest enters host.",), (
        _sent("Host and guest appear.", 0, Pose(_inst("host"), PoseName("idle"), cue=0), Pose(_inst("g"), PoseName("plain"), cue=2)),
        _sent("Guest goes into left slot.", 0, Move(_inst("g"), Target(_inst("host"), PartName("left_slot")), cue=0)),
    ))
    sp1 = [_speak(s) for s in ch1.sentences]
    tl1 = stage.stage(ch1, pl1, dr1, sp1, LOOK, text_min=stage.FLOOR)
    assert tl1.shortfalls == ()
    t_end1 = tl1.seconds - 0.1
    seen1 = {a.id: b for a, b, op in stage.scene(tl1, t_end1) if op > 0.05}
    pbox1 = stage._part_screen_box(dr1["host"], "left_slot", seen1["host"])
    gb1 = seen1["g"]
    assert abs((gb1[0] + gb1[2] / 2.0) - (pbox1[0] + pbox1[2] / 2.0)) < 1.5
    assert abs((gb1[1] + gb1[3] / 2.0) - (pbox1[1] + pbox1[3] / 2.0)) < 1.5

    # 2. Neighbour to the left of host: guest slides right over host box away from neighbour at full 48 px
    pl2, dr2 = make_plan_and_drawings({
        "left_n": ('left card "left neighbour"', "medium"),
        "host": ("a host box", "medium"),
        "g": ('guest card "fix flat tyre"', "medium"),
    })
    ch2 = story.Chapter(1, ("Guest avoids left neighbour.",), (
        _sent(
            "Left neighbour, host, and guest appear.",
            0,
            Pose(_inst("left_n"), PoseName("plain"), cue=0),
            Pose(_inst("host"), PoseName("idle"), cue=2),
            Pose(_inst("g"), PoseName("plain"), cue=4),
        ),
        _sent("Guest goes into left slot.", 0, Move(_inst("g"), Target(_inst("host"), PartName("left_slot")), cue=0)),
    ))
    sp2 = [_speak(s) for s in ch2.sentences]
    tl2 = stage.stage(ch2, pl2, dr2, sp2, LOOK, text_min=stage.FLOOR)
    assert tl2.shortfalls == ()
    _assert_guest_frames_clean(tl2, dr2, "guest_move_48", min_font=stage.FLOOR)
    t_end2 = tl2.seconds - 0.1
    seen2 = {a.id: b for a, b, op in stage.scene(tl2, t_end2) if op > 0.05}
    assert stage._overlaps(seen2["g"], seen2["host"])
    assert not _box_hits(seen2["g"], seen2["left_n"])
    mx, my = stage.TIGHT_MARGIN
    assert (
        seen2["g"][0] >= mx - 0.5
        and seen2["g"][1] >= my - 0.5
        and seen2["g"][0] + seen2["g"][2] <= stage.WIDTH - mx + 0.5
        and seen2["g"][1] + seen2["g"][3] <= stage.HEIGHT - my + 0.5
    )

    # 2b. A guest pushed toward a frame edge cannot take an out-of-margin spot as a candidate
    edge_host: stage.Box = (mx, 300.0, 200.0, 200.0)
    right_block: list[tuple[str, stage.Box]] = [("blocker", (240.0, 100.0, 500.0, 800.0))]
    assert stage._find_guest_spot(120.0, 400.0, edge_host, 300.0, 200.0, (), right_block) is None
    spot_small = stage._find_guest_spot(120.0, 400.0, edge_host, 180.0, 140.0, (), right_block)
    assert spot_small is not None
    assert spot_small[0] - 90.0 >= mx - 1e-6 and spot_small[0] + 90.0 <= 240.0 - stage.GUEST_PAD + 1e-6

    # 3. Tight beat: 48 px strict refuses, allow_shortfall scales down (>= 34 px) and records shortfall
    pl3, dr3 = make_plan_and_drawings({
        "left_n": ('left card "left card phrase"', "medium"),
        "host": ("a host box", "small"),
        "right_n": ('right card "right card phrase"', "medium"),
        "g": ('guest card "fix flat tyre"', "medium"),
    })
    ch3 = story.Chapter(1, ("Tight beat with guest.",), (
        _sent(
            "Left, host, right, and guest appear.",
            0,
            Pose(_inst("left_n"), PoseName("plain"), cue=0),
            Pose(_inst("host"), PoseName("idle"), cue=1),
            Pose(_inst("right_n"), PoseName("plain"), cue=2),
            Pose(_inst("g"), PoseName("plain"), cue=4),
        ),
        _sent("Guest goes into host.", 0, Move(_inst("g"), Target(_inst("host"), PartName("left_slot")), cue=0)),
    ))
    sp3 = [_speak(s) for s in ch3.sentences]
    with pytest.raises(story.Refusal) as exc3:
        stage.stage(ch3, pl3, dr3, sp3, LOOK, text_min=stage.FLOOR, allow_shortfall=False)
    assert exc3.value.id == "unreadable_text"
    tl3 = stage.stage(ch3, pl3, dr3, sp3, LOOK, text_min=stage.FLOOR, allow_shortfall=True)
    assert tl3.shortfalls and all(sf.size >= stage.TEXT_MIN for sf in tl3.shortfalls)
    _assert_guest_frames_clean(tl3, dr3, "guest_scale_34", min_font=stage.TEXT_MIN)

    # 4. Three wide guests on one host beside a blocker: cannot fit even at 34 px -> refuse naming blocker & .exit
    pl4, dr4 = make_plan_and_drawings({
        "host": ("a host box", "medium"),
        "blocker": ('blocker card "blocker card text"', "medium"),
        "g1": ('first "first heavy card 1"', "medium"),
        "g2": ('second "second heavy card2"', "medium"),
        "g3": ('third "third heavy card 3"', "medium"),
    })
    ch4 = story.Chapter(1, ("First guest enters.", "Second guest enters.", "Third guest crowds host."), (
        _sent("Host and first guest appear.", 0, Pose(_inst("host"), PoseName("idle"), cue=0), Pose(_inst("g1"), PoseName("plain"), cue=2)),
        _sent("First guest goes into host.", 0, Move(_inst("g1"), Target(_inst("host"), PartName("left_slot")), cue=0)),
        _sent("Second guest enters host.", 1, Pose(_inst("g2"), PoseName("plain"), cue=0), Move(_inst("g2"), Target(_inst("host"), PartName("right_slot")), cue=2)),
        _sent(
            "Blocker stays beside host while third guest tries to enter.",
            2,
            Pose(_inst("blocker"), PoseName("plain"), cue=0),
            Pose(_inst("g3"), PoseName("plain"), cue=5),
            Move(_inst("g3"), Target(_inst("host"), PartName("left_slot")), cue=7),
        ),
    ))
    sp4 = [_speak(s) for s in ch4.sentences]
    with pytest.raises(story.Refusal) as exc4:
        stage.stage(ch4, pl4, dr4, sp4, LOOK, text_min=stage.FLOOR, allow_shortfall=True)
    assert exc4.value.id == "unreadable_text"
    assert "even at 34 px" in exc4.value.reason
    assert ".exit" in exc4.value.reason
    assert any(name in exc4.value.reason for name in ("blocker", "g1", "g2")), exc4.value.reason
    assert "overlaps `host`" not in exc4.value.reason

    # 4b. A guest resting directly over its own host (even on the host's own label part) is never refused for that
    pl_own = story.Plan(
        "t", "r", "x 1", "paper",
        {
            "host": story.Member("host", 'host "flat screen deals"', ("text",), ("plain", "encoded"), "medium"),
            "guest": story.Member("guest", "a small token", ("text",), ("plain", "encoded"), "small"),
        },
        {},
        (story.Head(1, "p", (), "o", "c"),),
    )
    dr_own = {mid: cast.parse_drawing(CARD_DRAWING, m) for mid, m in pl_own.cast.items()}
    ch_own = story.Chapter(1, ("Guest rests on host label.",), (
        _sent("Guest rests on host.", 0, Move(_inst("guest"), Target(_inst("host"), PartName("text")), cue=0)),
    ))
    tl_own = stage.stage(ch_own, pl_own, dr_own, [_speak(ch_own.sentences[0])], LOOK, text_min=stage.FLOOR)
    seen_own = {a.id: b for a, b, op in stage.scene(tl_own, tl_own.seconds - 0.1) if op > 0.05}
    assert stage._overlaps(seen_own["guest"], seen_own["host"])
    pbox_own = stage._part_screen_box(dr_own["host"], "text", seen_own["host"])
    assert abs((seen_own["guest"][0] + seen_own["guest"][2] / 2.0) - (pbox_own[0] + pbox_own[2] / 2.0)) < 1.5
    assert abs((seen_own["guest"][1] + seen_own["guest"][3] / 2.0) - (pbox_own[1] + pbox_own[3] / 2.0)) < 1.5

    # 5. Two guests on one host (same part and different parts) are placed apart
    pl5, dr5 = make_plan_and_drawings({
        "host": ("a host box", "medium"),
        "g1": ('first "alpha"', "small"),
        "g2": ('second "beta"', "small"),
    })
    ch5 = story.Chapter(1, ("Two guests share host.",), (
        _sent(
            "Host, alpha, and beta appear.",
            0,
            Pose(_inst("host"), PoseName("idle"), cue=0),
            Pose(_inst("g1"), PoseName("plain"), cue=1),
            Pose(_inst("g2"), PoseName("plain"), cue=3),
        ),
        _sent(
            "Both go into left slot.",
            0,
            Move(_inst("g1"), Target(_inst("host"), PartName("left_slot")), cue=0),
            Move(_inst("g2"), Target(_inst("host"), PartName("left_slot")), cue=2),
        ),
    ))
    sp5 = [_speak(s) for s in ch5.sentences]
    tl5 = stage.stage(ch5, pl5, dr5, sp5, LOOK, text_min=stage.FLOOR)
    _assert_guest_frames_clean(tl5, dr5, "two_guests_same_part", min_font=stage.FLOOR)
    t_end5 = tl5.seconds - 0.1
    seen5 = {a.id: b for a, b, op in stage.scene(tl5, t_end5) if op > 0.05}
    assert not _box_hits(seen5["g1"], seen5["g2"])
    assert stage._overlaps(seen5["g1"], seen5["host"]) and stage._overlaps(seen5["g2"], seen5["host"])

    # 6. Legacy 34 px staging is completely unaffected by the 48 px guest rule
    tl_legacy_a = stage.stage(ch1, pl1, dr1, sp1, LOOK, text_min=stage.TEXT_MIN)
    tl_legacy_b = stage.stage(ch1, pl1, dr1, sp1, LOOK, text_min=stage.TEXT_MIN)
    assert tl_legacy_a == tl_legacy_b
    assert tl_legacy_a.shortfalls == ()
    assert tl_legacy_a.text_min == stage.TEXT_MIN


def test_host_shortfall_accepts_after_one_repair_when_at_least_34px() -> None:
    """A host that cannot fit its parts' words and resting members apart at 48 px refuses on
    strict first attempt (`allow_shortfall=False`) and accepts under `allow_shortfall=True`
    when resulting words are >= 34 px, matching the hash fixture used by `test_kept_speech.py`."""
    hash_dir = Path(__file__).parent / "fixtures" / "hash"
    f = folder.Folder(hash_dir)
    plan = f.plan(text_min=stage.FLOOR)
    lk = cast.look(plan)
    drawings = {
        mid: f.drawing((hash_dir / "cast" / f"{mid}.txt").read_text(encoding="utf-8"), m, cache=False)
        for mid, m in plan.cast.items()
    }
    raw = (hash_dir / "ch1.txt").read_text(encoding="utf-8")
    ch = story.parse_chapter(raw, plan, 1, text_min=stage.FLOOR)
    sp = [_speak(s) for s in ch.sentences]

    with pytest.raises(story.Refusal) as exc_strict:
        stage.stage(ch, plan, drawings, sp, lk, text_min=stage.FLOOR, allow_shortfall=False)
    assert exc_strict.value.id == "unreadable_text"
    assert "table" in exc_strict.value.reason

    tl_ok = stage.stage(ch, plan, drawings, sp, lk, text_min=stage.FLOOR, allow_shortfall=True)
    stage.check_timeline(tl_ok, ch, plan, drawings, sp, text=raw)
    assert all(sf.size >= stage.TEXT_MIN for sf in tl_ok.shortfalls)


# J. Numbered-part values stay clear of automatic digits at 48 px ----------------------------------


def test_numbered_part_value_avoids_digits_and_wide_neighbour_collision_gives_repair_message() -> None:
    """In 48 px films (`floor.txt`), a value on a numbered part never lands on the part's own digit:
    1. films-2 hash-table fixture (`slots` with 8 numbered boxes): `slot_6` values (both fitting and
       wide) and full `ch1.txt` stage cleanly with every value text box clear of every digit box.
    2. hash-table-gave-up-2 `table` (7 multi-shape numbered buckets): `table.bucket_1 (50)` and
       `table.bucket_2 (23)` stage cleanly above their buckets, clear of every digit, and `sync`
       extracts them identically.
    3. Two wide values on neighbouring slots (`dog:4 owl:9`, `cat:1 fox:2`) give the repair message
       naming the slot to shorten or move to a separate member.
    4. A folder without `floor.txt` (`text_min=TEXT_MIN`) stages identically to legacy placement."""
    from test_ways import BEFORE, digest

    # 1. films-2 hash-table fixture (`tests/fixtures/defaults/hash-slots/`)
    slots_dir = Path(__file__).parent / "fixtures" / "defaults" / "hash-slots"
    f = folder.Folder(slots_dir)
    assert stage.read_floor(slots_dir) == stage.FLOOR == 48
    plan = f.plan(text_min=stage.FLOOR)
    lk = cast.look(plan)
    drawings = {
        mid: f.drawing((slots_dir / "cast" / f"{mid}.txt").read_text(encoding="utf-8"), m, cache=False)
        for mid, m in plan.cast.items()
    }

    # 1a. Both a short value ("eel") and a wide value ("dog:4 owl:9") on `slots.slot_6` stage with
    #     no refusal at strict 48 px, clear of every digit ("0".."7") and clear of the table label.
    for val in ("eel", "dog:4 owl:9"):
        ch_one = story.Chapter(1, ("Slot six holds a key.",), (
            _sent("The hash table has eight slots.", 0, Pose(_inst("slots"), PoseName("empty"), cue=0)),
            _sent("Slot six holds the key.", 0, Light(_inst("slots"), PartName("slot_6"), val, cue=0)),
        ))
        sp_one = [_speak(s) for s in ch_one.sentences]
        tl_one = stage.stage(ch_one, plan, drawings, sp_one, lk, text_min=stage.FLOOR)
        stage.check_timeline(tl_one, ch_one, plan, drawings, sp_one)
        _assert_48px_sampled_frames(tl_one, drawings, f"hash_slots_{val}")
        t_check = tl_one.sentences[1][1] - 0.05
        texts = lint.read(stage.frame(tl_one, drawings, round(t_check * stage.FPS)))[0]
        expected = stage._thin(val)
        val_hits = [x for x in texts if x[0] == expected]
        digit_hits = [x for x in texts if x[0] in {str(d) for d in range(8)}]
        assert val_hits and len(digit_hits) >= 8, (val_hits, digit_hits)
        for v_t in val_hits:
            vb: stage.Box = (v_t[1], v_t[2], v_t[3], v_t[4])
            for d_t in digit_hits:
                db: stage.Box = (d_t[1], d_t[2], d_t[3], d_t[4])
                assert not _box_hits(vb, db), f"{val!r} box {vb} overlaps digit {d_t}"
        seen_one = lint.Seen(plan, ch_one, tl_one, drawings, spoken=sp_one)
        assert expected in sync._visible_texts_at(seen_one, t_check)

    # 1b. Full ch1.txt from films-2 (previously refused with "Text on `slots.slot_6` and `slots.slot_6` overlap")
    raw_ch1 = (slots_dir / "ch1.txt").read_text(encoding="utf-8")
    ch1 = story.parse_chapter(raw_ch1, plan, 1, text_min=stage.FLOOR)
    sp1 = [_speak(s) for s in ch1.sentences]
    tl_ch1 = stage.stage(ch1, plan, drawings, sp1, lk, text_min=stage.FLOOR, allow_shortfall=True)
    stage.check_timeline(tl_ch1, ch1, plan, drawings, sp1, text=raw_ch1)
    # Check Beat 3 where slot_6 (eel), slot_0 (cat), slot_2 (dog), slot_4 (bee) are all visible
    tl_b3, f_b3 = stage.still(tl_ch1, 10)
    b3_texts = lint.read(stage.frame(tl_b3, drawings, f_b3))[0]
    b3_words = {x[0] for x in b3_texts}
    assert {"eel", "cat", "dog", "bee", "0", "6"} <= b3_words, b3_texts

    # 2. hash-table-gave-up-2 case: 7 multi-shape numbered buckets (`table.bucket_1 (50)`, `table.bucket_2 (23)`)
    bucket_table_drawing = """\
part table pivot 160 100
 rect 12 118 296 22 r5 f=accent2
 line 20 128 300 128 s=muted
 part bucket_0 pivot 34 88
  arc 34 56 16 180 360 s=muted
  poly 16 56 52 56 47 116 21 116
  ellipse 34 56 18 4
  line 19 76 49 76 s=muted
  circle 34 126 3 s=muted
 end
 part bucket_1 pivot 76 88
  arc 76 56 16 180 360 s=muted
  poly 58 56 94 56 89 116 63 116
  ellipse 76 56 18 4
  line 61 76 91 76 s=muted
  circle 76 126 3 s=muted
 end
 part bucket_2 pivot 118 88
  arc 118 56 16 180 360 s=muted
  poly 100 56 136 56 131 116 105 116
  ellipse 118 56 18 4
  line 103 76 133 76 s=muted
  circle 118 126 3 s=muted
 end
 part bucket_3 pivot 160 88
  arc 160 56 16 180 360 s=muted
  poly 142 56 178 56 173 116 147 116
  ellipse 160 56 18 4
  line 145 76 175 76 s=muted
  circle 160 126 3 s=muted
 end
 part bucket_4 pivot 202 88
  arc 202 56 16 180 360 s=muted
  poly 184 56 220 56 215 116 189 116
  ellipse 202 56 18 4
  line 187 76 217 76 s=muted
  circle 202 126 3 s=muted
 end
 part bucket_5 pivot 244 88
  arc 244 56 16 180 360 s=muted
  poly 226 56 262 56 257 116 231 116
  ellipse 244 56 18 4
  line 229 76 259 76 s=muted
  circle 244 126 3 s=muted
 end
 part bucket_6 pivot 286 88
  arc 286 56 16 180 360 s=muted
  poly 268 56 304 56 299 116 273 116
  ellipse 286 56 18 4
  line 271 76 301 76 s=muted
  circle 286 126 3 s=muted
 end
end
pose empty
pose filling | bucket_1 y=-14 r=-6 | bucket_2 y=-14 r=6
pose probed | bucket_1 y=-18 s=1.15 s=accent
"""
    plan_b = story.Plan(
        "Hash buckets",
        "Keys hash to numbered buckets.",
        "50 in bucket 1, 23 in bucket 2",
        "night | cool, mechanical",
        {
            "table": story.Member(
                "table",
                "the hash table as a row of seven numbered buckets",
                tuple(f"bucket_{i}" for i in range(7)),
                ("empty", "filling", "probed"),
                "wide",
            ),
        },
        {},
        (story.Head(1, "Buckets.", (), "table", "table"),),
    )
    dr_b = {"table": cast.parse_drawing(bucket_table_drawing, plan_b.cast["table"])}
    ch_b = story.Chapter(1, ("Buckets hold keys.",), (
        _sent("Bucket one holds fifty.", 0, Light(_inst("table"), PartName("bucket_1"), "50", cue=0)),
        _sent("Bucket two holds twenty three.", 0, Light(_inst("table"), PartName("bucket_2"), "23", cue=0)),
    ))
    sp_b = [_speak(s) for s in ch_b.sentences]
    tl_b = stage.stage(ch_b, plan_b, dr_b, sp_b, cast.look(plan_b), text_min=stage.FLOOR)
    stage.check_timeline(tl_b, ch_b, plan_b, dr_b, sp_b)
    _assert_48px_sampled_frames(tl_b, dr_b, "gave_up_2_buckets")
    t_b_end = tl_b.sentences[1][1] - 0.05
    b_texts = lint.read(stage.frame(tl_b, dr_b, round(t_b_end * stage.FPS)))[0]
    val_50 = [x for x in b_texts if x[0] == "50"]
    val_23 = [x for x in b_texts if x[0] == "23"]
    b_digits = [x for x in b_texts if x[0] in {str(d) for d in range(7)}]
    assert val_50 and val_23 and len(b_digits) >= 7, b_texts
    for vt in (*val_50, *val_23):
        for dt in b_digits:
            assert not _box_hits((vt[1], vt[2], vt[3], vt[4]), (dt[1], dt[2], dt[3], dt[4]))
    seen_b = lint.Seen(plan_b, ch_b, tl_b, dr_b, spoken=sp_b)
    vis_b = sync._visible_texts_at(seen_b, t_b_end)
    assert "50" in vis_b and "23" in vis_b

    # 3a. Two wide values on neighbouring slots alternate above and below (under the digits' band)
    ch_two_wide = story.Chapter(1, ("Two wide values alternate.",), (
        _sent(
            "Neighbouring slots both hold long chains.",
            0,
            Light(_inst("slots"), PartName("slot_5"), "dog:4 owl:9", cue=0),
            Light(_inst("slots"), PartName("slot_6"), "cat:1 fox:2", cue=2),
        ),
    ))
    sp_two = [_speak(s) for s in ch_two_wide.sentences]
    tl_two = stage.stage(ch_two_wide, plan, drawings, sp_two, lk, text_min=stage.FLOOR)
    _assert_48px_sampled_frames(tl_two, drawings, "two_wide_alternate")
    t_two = tl_two.sentences[0][1] - 0.05
    two_texts = lint.read(stage.frame(tl_two, drawings, round(t_two * stage.FPS)))[0]
    y_above = next(x[2] for x in two_texts if x[0] == stage._thin("dog:4 owl:9"))
    y_below = next(x[2] for x in two_texts if x[0] == stage._thin("cat:1 fox:2"))
    y_digit = next(x[2] for x in two_texts if x[0] == "6")
    assert y_above < y_digit < y_below, (y_above, y_digit, y_below)

    # 3b. Three mutually colliding wide values refuse with T5's message when neither place is free
    ch_collide = story.Chapter(1, ("Three wide values collide.",), (
        _sent(
            "Three neighbouring slots all hold long chains.",
            0,
            Light(_inst("slots"), PartName("slot_4"), "ant:3 bee:5 cod:6", cue=0),
            Light(_inst("slots"), PartName("slot_5"), "dog:4 owl:9 elk:7", cue=1),
            Light(_inst("slots"), PartName("slot_6"), "cat:1 fox:2 bat:8", cue=2),
        ),
    ))
    sp_col = [_speak(s) for s in ch_collide.sentences]
    with pytest.raises(story.Refusal) as exc_col:
        stage.stage(ch_collide, plan, drawings, sp_col, lk, text_min=stage.FLOOR)
    assert exc_col.value.id == "unreadable_text"
    assert "shorten the value on `slots.slot_6` or write it to a separate member" in exc_col.value.reason

    # 4. A folder without `floor.txt` stages and renders identically to before
    assert digest("hash") == BEFORE["hash"]
    ch_legacy = story.Chapter(1, ("Legacy slot value.",), (
        _sent("Slot six holds eel.", 0, Light(_inst("slots"), PartName("slot_6"), "eel", cue=0)),
    ))
    sp_leg = [_speak(s) for s in ch_legacy.sentences]
    tl_leg = stage.stage(ch_legacy, plan, drawings, sp_leg, lk, text_min=stage.TEXT_MIN)
    a_leg = next(a for a in tl_leg.tracks if a.id == "slots")
    t_leg = tl_leg.sentences[0][1] - 0.05
    box_leg = stage.place(a_leg, t_leg)
    k_leg = box_leg[2] / drawings["slots"].box[2]
    assert stage._part_pill_box(
        drawings["slots"], "slot_6", "eel", k_leg, (), box=box_leg, text_min=stage.TEXT_MIN,
    ) == stage._said(drawings["slots"], "slot_6", "eel", k_leg, False, value_font=stage.VALUE_FONT)


def test_t8_suppressed_digits_and_alternating_wide_row_values_from_hash_table_runs() -> None:
    """Brief T8 items 2 & 3 on fixtures cut from `films-4/hash-table/` and `logs/hash-table-gave-up-4/`:
    1. `films-4` ch1 (`entries` with vertically stacked `entry_1..entry_3`): previously refused three
       times for overlapping `entries.entry_1`/`entry_2` numbers; now stages cleanly at 48 px with
       none of `entries`'s digits drawn (and `sync` sees none), while `table`'s horizontal digits
       `0..7` still render; without `floor.txt`, `entries` renders its digits unchanged.
    2. `films-4` ch2 (line 19) and `gave-up-4` ch2 (line 15): previously refused for `table.slot_4`
       and `table.slot_6` overlapping at 48 px; now stage cleanly with `slot_4` above the row and
       `slot_6` below the row (under the digits' band) whenever they would collide horizontally.
    3. `gave-up-4` ch2 (line 10): no longer refused for `table.slot_4`/`table.slot_6` overlap;
       refused only for the separate real overlap between `table.slot_6` and `lookup_code`.
    4. Three alternating wide values (`slot_1`, `slot_3`, `slot_5`) alternate above / below / above;
       three mutually colliding wide values (`slot_4`, `slot_5`, `slot_6`) refuse with T5's message.
    """
    from test_ways import BEFORE, digest

    # --- 1. films-4/hash-table fixture ---
    films4_plan_txt = """\
T How does a hash table find a key without looking at every entry?
R A hash table runs the key through a hash function to get a slot number, then looks only in that slot, comparing keys there.
X The toy hash function adds each letter's place in the alphabet (a=1 … z=26) and takes the total mod 8, over a table of 8 slots numbered 0 to 7. Three entries: "kiwi" 7 totals 11+9+23+9 = 52, 52 mod 8 = slot 4. "pear" 2 totals 16+5+1+18 = 40, 40 mod 8 = slot 0. "fig" 3 totals 6+9+7 = 22, 22 mod 8 = slot 6. Looking up "fig" the slow way compares kiwi, pear, then fig, which is 3 comparisons, and it grows with every entry added. Looking it up by hash goes straight to slot 6, which is 1 comparison. Then "plum" 5 totals 16+12+21+13 = 62, 62 mod 8 = slot 6, the same slot as "fig". Slot 6 now holds fig 3 and plum 5, in that order. Looking up "plum" goes to slot 6, compares fig (no match), then plum (match), and returns 5.
L | technical, quiet
C entries | the stored entries in the order they were added | entry_1, entry_2, entry_3 | plain, scanning, found | medium
C key | a plain labelled box holding the key being looked up | word | plain, lit | small
C index | a plain labelled box holding the slot number the hash function returned | number | plain, lit | small
C table | the hash table, a row of eight plain boxes numbered 0 to 7 | slot_0, slot_1, slot_2, slot_3, slot_4, slot_5, slot_6, slot_7 | empty, filled, lit | wide
K slot_code python
 def slot(key):
 total = 0
 for ch in key:
 total += ord(ch) - 96
 return total % 8
H 1 A hash table runs the key through a hash function to get a slot number and goes straight to that slot instead of scanning the entries. | hash table, hash function | opens: entries | closes: table
H 2 When two keys hash to the same slot, that slot holds both and only those few are compared. | collision, bucket | opens: table | closes: table
"""
    entries_txt = """\
part entries pivot 108 102
 rect 30 16 156 170 r6 f=accent2
 part entry_1 pivot 109 48 hidden
  rect 42 26 134 44 r4
 end
 part entry_2 pivot 109 102 hidden
  rect 42 80 134 44 r4
 end
 part entry_3 pivot 109 156 hidden
  rect 42 134 134 44 r4
 end
 part pointer pivot 22 48
  line 10 48 30 48
  poly 36 48 26 42 26 54 f=accent2
 end
end
pose plain
pose scanning | pointer y=54
pose found | pointer y=108 | entry_1 o=1 | entry_2 o=1 | entry_3 o=1 s=accent
"""
    key_txt = "part word pivot 100 100\n rect 22 62 156 76 r6 f=accent2 s=ink\n label 34 72 132 56\nend\npose plain\npose lit | word s=1.1 s=accent\n"
    index_txt = (
        "part index pivot 100 100\n rect 20 50 160 100 r6 f=accent2 s=ink\n"
        " part number pivot 100 100\n  rect 34 62 132 76 r4 s=ink\n  label 40 68 120 64\n end\nend\n"
        "pose plain\npose lit | number s=accent s=1.1\n"
    )
    table_f4_txt = (
        "rect 12 14 296 134 r6 f=accent2 s=ink\n"
        + "".join(
            f"part slot_{i} pivot {31 + 37 * i} 60\n rect {14 + 37 * i} 22 34 76 r4 s=muted\nend\n"
            for i in range(8)
        )
        + "line 14 104 307 104 s=muted\nlabel 20 106 280 40\n"
        + "pose empty\npose filled | slot_0 s=ink y=-4 | slot_4 s=ink y=-4 | slot_6 s=ink y=-4\n"
        + "pose lit | slot_0 s=ink | slot_4 s=ink | slot_6 s=accent y=-8\n"
    )
    plan_f4 = story.parse_plan(films4_plan_txt, 2, text_min=stage.FLOOR)
    lk_f4 = cast.look(plan_f4)

    def _parse_allow_weak(txt: str, member: story.Member) -> cast.Drawing:
        try:
            return cast.parse_drawing(txt, member)
        except story.Refusal as exc:
            assert exc.drawing is not None
            return exc.drawing

    drawings_f4 = {
        "entries": _parse_allow_weak(entries_txt, plan_f4.cast["entries"]),
        "key": _parse_allow_weak(key_txt, plan_f4.cast["key"]),
        "index": _parse_allow_weak(index_txt, plan_f4.cast["index"]),
        "table": _parse_allow_weak(table_f4_txt, plan_f4.cast["table"]),
    }

    # films-4 ch1 repair (line 15): previously refused on overlapping entries.entry_1/entry_2 digits
    ch1_f4_txt = """\
B Three entries, and a table that finds one without looking at all of them.
S A *hash table* finds a key without looking at every entry.
> entries.plain @entry
S Scanning them one by one gets slower with every entry we add.
> entries.scanning @one
S Looking up fig that way means comparing kiwi, then pear, then fig.
> entries.found @fig

B The key goes through a function first.
S Say we want fig.
> entries.exit
> key.plain (fig) @fig
S We run the key through a *hash function*, code that turns any key into a number.
> slot_code.type 1-5 @hash
S This one adds each letter's place in the alphabet.
> slot_code.mark 4 @adds
S Then it keeps the remainder after dividing by eight.
> slot_code.mark 5 @remainder
S The same key always gives the same number.
> key.lit @same

B The number is a slot.
S For fig, that comes out as six.
> index.lit (6) @six
S That number is where fig lives.
> index.plain @lives
S Slot six, in a table of eight slots.
> table.slot_6 (fig 3) @six#2
S Kiwi and pear were filed the same way, into slots four and zero.
> table.slot_4 (kiwi 7) @four
> table.slot_0 (pear 2) @zero

B We skip the scan.
S So we go straight to slot six.
> table.lit @six#3
S Fig is sitting right there.
> key.lit @Fig
S We never search for it. We work out where it has to be.
> index.plain @work
S One comparison, instead of three.
> index.lit @One
S Every lookup does the same small job, however many entries we add.
> table.filled @Every
"""
    ch1_f4 = story.parse_chapter(ch1_f4_txt, plan_f4, 1, text_min=stage.FLOOR)
    sp1_f4 = [_speak(s) for s in ch1_f4.sentences]
    tl1_f4 = stage.stage(ch1_f4, plan_f4, drawings_f4, sp1_f4, lk_f4, text_min=stage.FLOOR)
    stage.check_timeline(tl1_f4, ch1_f4, plan_f4, drawings_f4, sp1_f4, text=ch1_f4_txt)
    assert sync.chapter_refusals(tl1_f4, ch1_f4, plan_f4, drawings_f4, sp1_f4, text=ch1_f4_txt) == []
    _assert_48px_sampled_frames(tl1_f4, drawings_f4, "t8_films4_ch1_entries")
    # Beat 1: entries draws zero digits, and sync reports zero digits for entries
    t_b1 = (tl1_f4.sentences[0][0] + tl1_f4.sentences[0][1]) / 2.0
    b1_texts = lint.read(stage.frame(tl1_f4, drawings_f4, round(t_b1 * stage.FPS)))[0]
    assert not any(x[0] in ("1", "2", "3") for x in b1_texts), b1_texts
    seen1_f4 = lint.Seen(plan_f4, ch1_f4, tl1_f4, drawings_f4, spoken=sp1_f4)
    assert not any(txt in ("1", "2", "3") for txt, _ in sync._visible_text_entries_at(seen1_f4, t_b1))
    # Beat 3: table's 8 horizontal digits 0..7 are still drawn
    t_b3 = tl1_f4.sentences[11][1] - 0.05
    b3_words = {x[0] for x in lint.read(stage.frame(tl1_f4, drawings_f4, round(t_b3 * stage.FPS)))[0]}
    assert {str(i) for i in range(8)} <= b3_words, b3_words

    # Legacy mode without floor.txt: entries still draws digits 1, 2, 3 unchanged, and pinned hash film unchanged
    tl1_leg = stage.stage(ch1_f4, plan_f4, drawings_f4, sp1_f4, lk_f4, text_min=stage.TEXT_MIN)
    t_b1_leg = (tl1_leg.sentences[0][0] + tl1_leg.sentences[0][1]) / 2.0
    b1_leg_words = {x[0] for x in lint.read(stage.frame(tl1_leg, drawings_f4, round(t_b1_leg * stage.FPS)))[0]}
    assert {"1", "2", "3"} <= b1_leg_words, b1_leg_words
    assert digest("hash") == BEFORE["hash"]

    # films-4 ch2 (line 19): previously refused on table.slot_4 / table.slot_6 overlap
    ch2_f4_19_txt = """\
B Fig is one entry.
S Fig hashes to six, and we find it right there.
> key.plain (fig)
> index.plain (6) @six
S Kiwi sits in slot four, and pear sits in slot zero.
> table.slot_4 (kiwi 7)
> table.slot_0 (pear 2) @zero
S Fig waits in slot six, all by itself.
> table.slot_6 (fig 3)
B Plum lands in the same slot.
S Now we add plum, and the hash function sends it to slot six as well.
> slot_code.mark 5 @function
> table.slot_6 @six
S That's a *collision*: two different keys, one slot.
> table.slot_6 @collision
S The table doesn't turn plum away, and it doesn't overwrite fig.
> hold
S Slot six holds both, in the order they arrived, and we call that a *bucket*.
> table.slot_6 (fig 3, plum 5) @both
S Two entries is a tiny crowd to check.
> index.lit
B Looking inside the bucket.
S Look up plum, and we jump straight to slot six.
> key.lit (plum)
> table.slot_6 @six
S Slot six is the only place plum could be.
> table.lit
S Fig comes first. It isn't plum, so we move on.
> table.slot_6 @fig
S Then plum matches, and we get back five.
> key.lit (plum 5) @five
S The hash function narrows the search to one slot, and the bucket finishes the job.
> hold
S Plum took two comparisons, and kiwi and pear were never touched.
> table.slot_0 (pear 2) @pear
"""
    ch2_f4_19 = story.parse_chapter(ch2_f4_19_txt, plan_f4, 2, text_min=stage.FLOOR)
    sp2_f4_19 = [_speak(s) for s in ch2_f4_19.sentences]
    tl2_f4_19 = stage.stage(ch2_f4_19, plan_f4, drawings_f4, sp2_f4_19, lk_f4, text_min=stage.FLOOR)
    stage.check_timeline(tl2_f4_19, ch2_f4_19, plan_f4, drawings_f4, sp2_f4_19, text=ch2_f4_19_txt)
    assert sync.chapter_refusals(tl2_f4_19, ch2_f4_19, plan_f4, drawings_f4, sp2_f4_19, text=ch2_f4_19_txt) == []
    _assert_48px_sampled_frames(tl2_f4_19, drawings_f4, "t8_films4_ch2_line19")
    # Sentence 7: kiwi 7 sits above the row, fig 3, plum 5 sits below the row under the digits' band
    t_s7 = tl2_f4_19.sentences[6][1] - 0.05
    s7_texts = lint.read(stage.frame(tl2_f4_19, drawings_f4, round(t_s7 * stage.FPS)))[0]
    y_kiwi = next(x[2] for x in s7_texts if x[0] == "kiwi 7")
    y_bucket = next(x[2] for x in s7_texts if x[0] == "fig 3, plum 5")
    y_d6 = next(x[2] for x in s7_texts if x[0] == "6" and x[2] > 600.0)
    assert y_kiwi < y_d6 < y_bucket, (y_kiwi, y_d6, y_bucket)

    # --- 2. logs/hash-table-gave-up-4 fixture ---
    gu4_plan_txt = """\
T How does a hash table find a key without looking at every entry?
R A hash table runs the key through a hash function to get a slot number, jumps straight to that slot, and compares keys only among the few entries stored there.
X The hash function adds each letter's place in the alphabet (a=1 … z=26), and the table has 8 slots, numbered 0 to 7, so the slot is the sum mod 8. "pear" is 16+5+1+18 = 40, and 40 mod 8 = 0, so it is stored as pear 3 in slot 0. "kiwi" is 11+9+23+9 = 52, and 52 mod 8 = 4, so it is stored as kiwi 7 in slot 4. "fig" is 6+9+7 = 22, and 22 mod 8 = 6, so it is stored as fig 2 in slot 6. Chapter 1 looks up "kiwi": slot 4 holds kiwi 7, found in one jump. Scanning the slots from 0 would pass slot 0 and the empty slots 1 to 3 first. Then "plum" is added: 16+12+21+13 = 62, and 62 mod 8 = 6, the same slot as fig, so slot 6 now holds fig 2 then plum 9. Chapter 2 looks up "plum": it jumps to slot 6, compares "fig" (not equal), compares "plum" (equal), and returns 9.
L | cool, technical
C key_kiwi | the key being looked up | word | waiting, hashed | small
C key_plum | the second key being looked up, which lands in an occupied slot | word | waiting, hashed | small
C hash_fn | the hash function | input, sum, output | idle, lit | medium
C table | the hash table, a row of eight plain boxes, slots 0 to 7 | slot_0, slot_1, slot_2, slot_3, slot_4, slot_5, slot_6, slot_7 | scanning, one_slot_lit, filled, collided | wide
K lookup_code python
 def h(key):
     return sum(ord(c) - 96 for c in key)
 
 def get(table, key):
     for k, v in table[h(key) % 8]:
         if k == key:
             return v
H 1 A hash table turns the key into a slot number with a hash function and jumps straight to that slot, instead of scanning every entry. | hash table, hash function, slot | opens: key_kiwi | closes: table
H 2 When two keys hash to the same slot, a collision, the lookup still jumps to that one slot and compares keys along its chain, never the whole table. | collision, chain | opens: table | closes: table
"""
    gu4_key_kiwi = "part word pivot 100 100\n rect 15 62 170 76 r6 f=accent2\n label 30 72 140 56\nend\npose waiting\npose hashed | word y=-24 s=0.85 s=accent\n"
    gu4_key_plum = (
        "part word pivot 100 60\n rect 25 15 150 90 r6 f=accent2 s=ink\n label 35 27 130 66\nend\n"
        "part arrow pivot 100 110 hidden\n line 100 110 100 168 s=ink\n poly 89 164 111 164 100 182 s=ink\nend\n"
        "pose waiting\npose hashed | arrow o=1 | word y=-4\n"
    )
    gu4_hash_fn = """\
part hash_fn pivot 100 100
 rect 72 58 56 84 r6 f=accent2 s=ink
 line 58 100 68 100 s=ink
 poly 70 100 64 96 64 104 f=ink s=ink
 line 132 100 140 100 s=ink
 poly 142 100 136 96 136 104 f=ink s=ink
 part input pivot 34 100
  rect 12 66 44 68 r6 s=ink
 end
 part sum pivot 100 100
  line 80 74 106 100 s=muted
  line 80 87 106 100 s=muted
  line 80 100 106 100 s=muted
  line 80 113 106 100 s=muted
  line 80 126 106 100 s=muted
  line 106 100 120 100 s=ink
  circle 106 100 5 s=ink
 end
 part output pivot 166 100
  rect 144 66 44 68 r6 s=ink
 end
end
pose idle
pose lit | input x=4 s=0.9 | sum s=1.08 r=8 | output s=1.12 s=accent
"""
    gu4_table = (
        "part table pivot 160 80\n rect 10 30 300 100 r6 f=accent2\n line 14 128 307 128 s=muted\n"
        + "".join(
            f" part slot_{i} pivot {31 + 37 * i} 80\n  rect {14 + 37 * i} 40 34 80 r4\n end\n"
            for i in range(8)
        )
        + "end\n"
        + "pose scanning | slot_0 y=-14 | slot_1 y=-14 | slot_2 y=-14 | slot_3 y=-14\n"
        + "pose one_slot_lit | slot_4 y=-14\n"
        + "pose filled | slot_0 f=paper | slot_4 f=paper | slot_6 f=paper\n"
        + "pose collided | slot_0 f=paper | slot_4 f=paper | slot_6 f=paper s=accent y=-14\n"
    )
    plan_gu4 = story.parse_plan(gu4_plan_txt, 2, text_min=stage.FLOOR)
    lk_gu4 = cast.look(plan_gu4)
    drawings_gu4 = {
        "key_kiwi": _parse_allow_weak(gu4_key_kiwi, plan_gu4.cast["key_kiwi"]),
        "key_plum": _parse_allow_weak(gu4_key_plum, plan_gu4.cast["key_plum"]),
        "hash_fn": _parse_allow_weak(gu4_hash_fn, plan_gu4.cast["hash_fn"]),
        "table": _parse_allow_weak(gu4_table, plan_gu4.cast["table"]),
    }

    # gave-up-4 ch2 writer 3 attempt 2 (line 15): previously refused for table.slot_4 / table.slot_6 overlap
    ch2_gu4_15_txt = """\
B 1
S A hash table finds a key by jumping straight to one slot, never by scanning every entry.
> key_kiwi.hashed
> hash_fn.output (4) @slot
S Kiwi went to slot four and had it to itself.
> table.one_slot_lit
> table.slot_4 (kiwi 7) @four
S That was the easy case.
> hold

B 2
S Now we add plum.
> key_kiwi.exit
> key_plum.word (plum)
S The hash function adds up its letters and gets 62.
> hash_fn.sum (62) @62
S Dividing by eight leaves a remainder of 6.
> hash_fn.output (6) @6
> key_plum.hashed
S That's slot six, and slot six is already taken.
> table.slot_6 (fig 2) @six

B 3
S Fig lives there, so this is a *collision*: two keys wanting one slot.
> table.collided @collision
S The table doesn't push fig out.
> table.slot_6 (fig 2) @fig
S Plum simply joins it, and the entries sharing a slot form a *chain*.
> table.slot_6 (fig 2 plum 9) @chain

B 4
S Now we look up plum.
> lookup_code.type 1-7
S The hash function sends us straight to slot six, and every other slot stays untouched.
> table.one_slot_lit @six
S Fig comes first. It's not equal to plum, so we move along the chain.
> lookup_code.mark 5 @Fig
S The next entry is plum, it's equal, and the lookup returns 9.
> lookup_code.mark 6 @equal
S Plum took two comparisons in one slot, and the other seven slots never saw it.
> table.collided @two
"""
    ch2_gu4_15 = story.parse_chapter(ch2_gu4_15_txt, plan_gu4, 2, text_min=stage.FLOOR)
    sp2_gu4_15 = [_speak(s) for s in ch2_gu4_15.sentences]
    tl2_gu4_15 = stage.stage(ch2_gu4_15, plan_gu4, drawings_gu4, sp2_gu4_15, lk_gu4, text_min=stage.FLOOR)
    stage.check_timeline(tl2_gu4_15, ch2_gu4_15, plan_gu4, drawings_gu4, sp2_gu4_15, text=ch2_gu4_15_txt)
    # Beat 3 sentence 10: after matching letters settle, both complete values are
    # visible and disjoint from each other and digits 0..7. The final-word cue
    # starts the replacement; the sentence's last frame is still mid-transition.
    t_gu15_b3 = tl2_gu4_15.sentences[9][1] + stage.FADE
    gu15_texts = lint.read(stage.frame(tl2_gu4_15, drawings_gu4, round(t_gu15_b3 * stage.FPS)))[0]
    gu15_words = {x[0] for x in gu15_texts}
    assert {"kiwi 7", "fig 2 plum 9", "4", "6"} <= gu15_words, gu15_texts
    gu15_kiwi = next(x for x in gu15_texts if x[0] == "kiwi 7")
    gu15_chain = next(x for x in gu15_texts if x[0] == "fig 2 plum 9")
    assert not _box_hits((gu15_kiwi[1], gu15_kiwi[2], gu15_kiwi[3], gu15_kiwi[4]), (gu15_chain[1], gu15_chain[2], gu15_chain[3], gu15_chain[4]))
    # Keep the original in-sentence sample too: the chain is individual glyphs
    # here, each of which must clear kiwi and the other slot digits.
    near_end = tl2_gu4_15.sentences[9][1] - .05
    near_texts = lint.read(stage.frame(tl2_gu4_15, drawings_gu4, round(near_end * stage.FPS)))[0]
    kiwi = next(x for x in near_texts if x[0] == 'kiwi 7')
    glyphs = [x for x in near_texts if len(x[0]) == 1 and not x[0].isspace()]
    assert glyphs
    assert all(not _box_hits(kiwi[1:5], glyph[1:5]) for glyph in glyphs), near_texts
    for j, glyph in enumerate(glyphs):
        assert all(not _box_hits(glyph[1:5], other[1:5]) for other in glyphs[j + 1:]), near_texts

    # gave-up-4 ch2 writer 1 repair (line 10): with code auto-wrapping, `lookup_code` wraps to fit
    # its half beside `table` at 48 px, so `table.slot_6` and `lookup_code` no longer collide either.
    ch2_gu4_10_txt = """\
B Slot four was easy.
S Kiwi had slot four to itself, found in one jump.
> hash_fn.output (4) @four
> table.slot_4 (kiwi 7) @itself
S That was one jump, with no scanning at all.
> hash_fn.lit @jump
S But slot six already holds fig.
> table.slot_6 (fig 2) @fig

B A new key arrives.
S Now a new key, plum, shows up, and we hash it too.
> key_kiwi.exit
> key_plum.waiting (plum) @plum
S Its letters sum to 62, and the remainder after dividing by eight is six.
> hash_fn.sum (62) @62
> hash_fn.output (6) @six
S So plum is headed for fig's slot.
> key_plum.hashed @headed

B Two keys, one slot.
S Slot six is taken, but nothing gets overwritten.
> table.collided @overwritten
S That's a *collision*: two keys, one slot.
> table.slot_6 (fig 2, plum 9) @slot
S The table simply keeps both, in the order they arrived.
> table.slot_6 @both
S Inside the slot they sit side by side as a *chain*, fig first and plum second.
> table.slot_6 @chain

B The lookup stays small.
S To look up plum, we hash it and jump straight to slot six.
> table.one_slot_lit @jump
S The other slots never get a visit.
> hold
S The code loops over that one chain only.
> lookup_code.type 1-7 @code
> lookup_code.mark 5 @loops
S We compare fig. It's not equal to plum, so we move on.
> table.slot_6 (fig 2) @fig
S Then we compare plum. They're equal, so we return 9.
> table.slot_6 (fig 2, plum 9) @plum
S Plum sat behind fig in slot six, and the lookup found its 9 after two comparisons.
> table.collided @slot
"""
    ch2_gu4_10 = story.parse_chapter(ch2_gu4_10_txt, plan_gu4, 2, text_min=stage.FLOOR)
    sp2_gu4_10 = [_speak(s) for s in ch2_gu4_10.sentences]
    tl2_gu4_10 = stage.stage(ch2_gu4_10, plan_gu4, drawings_gu4, sp2_gu4_10, lk_gu4, text_min=stage.FLOOR)
    stage.check_timeline(tl2_gu4_10, ch2_gu4_10, plan_gu4, drawings_gu4, sp2_gu4_10, text=ch2_gu4_10_txt)
    t_b4 = tl2_gu4_10.sentences[-1][1] - 0.05
    b4_texts = lint.read(stage.frame(tl2_gu4_10, drawings_gu4, round(t_b4 * stage.FPS)))[0]
    assert b4_texts and all(x[5] >= stage.FLOOR - 0.5 for x in b4_texts)
    assert any(x[0] == "fig 2, plum 9" for x in b4_texts)
    for idx_a, ta in enumerate(b4_texts):
        for tb in b4_texts[idx_a + 1:]:
            assert not _box_hits(ta[1:5], tb[1:5]), (ta, tb)

    # 3. Alternation across 3 wide values along the row: above -> below -> above
    ch_alt = story.Chapter(1, ("Three wide values alternate.",), (
        _sent(
            "Three wide values alternate along the row.",
            0,
            Light(_inst("table"), PartName("slot_1"), "alpha:1 beta:2", cue=0),
            Light(_inst("table"), PartName("slot_3"), "gamma:3 delta:4", cue=2),
            Light(_inst("table"), PartName("slot_5"), "omega:5 zeta:6", cue=4),
        ),
    ))
    sp_alt = [_speak(s) for s in ch_alt.sentences]
    tl_alt = stage.stage(ch_alt, plan_gu4, drawings_gu4, sp_alt, lk_gu4, text_min=stage.FLOOR)
    _assert_48px_sampled_frames(tl_alt, drawings_gu4, "t8_three_wide_alternate")
    t_alt = tl_alt.sentences[0][1] - 0.05
    alt_texts = lint.read(stage.frame(tl_alt, drawings_gu4, round(t_alt * stage.FPS)))[0]
    y_1 = next(x[2] for x in alt_texts if x[0] == "alpha:1 beta:2")
    y_3 = next(x[2] for x in alt_texts if x[0] == "gamma:3 delta:4")
    y_5 = next(x[2] for x in alt_texts if x[0] == "omega:5 zeta:6")
    y_dig = next(x[2] for x in alt_texts if x[0] == "3")
    assert y_1 < y_dig < y_3 and y_5 < y_dig, (y_1, y_3, y_5, y_dig)

    # 4. Three mutually colliding wide values on adjacent slots refuse with T5's message
    ch_three_col = story.Chapter(1, ("Three mutually colliding wide values.",), (
        _sent(
            "Three adjacent slots all hold wide values.",
            0,
            Light(_inst("table"), PartName("slot_4"), "alpha:11 beta:22", cue=0),
            Light(_inst("table"), PartName("slot_5"), "gamma:33 delta:44", cue=2),
            Light(_inst("table"), PartName("slot_6"), "omega:55 zeta:66", cue=4),
        ),
    ))
    sp_tc = [_speak(s) for s in ch_three_col.sentences]
    with pytest.raises(story.Refusal) as exc_tc:
        stage.stage(ch_three_col, plan_gu4, drawings_gu4, sp_tc, lk_gu4, text_min=stage.FLOOR)
    assert exc_tc.value.id == "unreadable_text"
    assert "shorten the value on `table.slot_6` or write it to a separate member" in exc_tc.value.reason


def test_t9_vector_search_tip_anchored_values_and_guest_above_host() -> None:
    """Brief T9 items 1 & 2 on the `films-4/vector-search/` fixture:
    1. Overlapping sibling parts (`plane.query_point`, `plane.tube_point`, `plane.recipe_point`)
       anchor their values beyond each part's geometric tip along the outward ray from their
       shared origin: at every sentence naming them in ch1 and ch2, each value's text box is
       strictly nearer its own part's tip than any other part's tip or the origin, with no overlap.
    2. Moving every arrow's pivot to the shared origin `(160, 140)` yields the exact same placement.
    3. Colliding tip-anchored values on tightly angled arrows nudge outward along their own rays,
       never swapping toward another part or to the origin.
    4. While `query` rests on `model.input` (both lit and quiet), `query`'s shapes come after
       `model`'s (and `model.input`'s) in the staged SVG, preceded by an opaque paper knockout so
       `model.input`'s outline never bleeds through dimmed `query` across `0.6, 0.8`.
    5. Folders without `floor.txt` keep legacy placement and pinned legacy digests byte-for-byte.
    """
    import math
    from test_ways import BEFORE, digest

    vs_plan_txt = """\
T Search by meaning: how a search engine finds documents that share no words with your query
R An embedding model turns the query and every document into a vector, and the documents whose vectors point closest to the query's vector (highest cosine similarity) are the ones that mean the same.
X Query "fix flat tyre" against documents "patch a bike tube" and "flat white recipe". Keyword search: the recipe shares 1 word ("flat"), the tube document shares 0, so keyword search ranks the recipe first. Toy embedding with 2 dimensions (real ones have hundreds), every vector length 1: query = (0.6, 0.8), tube = (0.8, 0.6), recipe = (-0.6, 0.8). Dot product with the query: tube 0.6×0.8 + 0.8×0.6 = 0.48 + 0.48 = 0.96; recipe 0.6×(-0.6) + 0.8×0.8 = -0.36 + 0.64 = 0.28. Because the lengths are 1, these dot products are the cosine similarities, so the tube document ranks first at 0.96 and the recipe second at 0.28.
L | cool, technical
C query | the search query, a plain labelled box holding "fix flat tyre" | words | plain, embedded | small
C doc_tube | a document, a plain labelled box holding "patch a bike tube" | words | plain, embedded, winner | medium
C doc_recipe | a document, a plain labelled box holding "flat white recipe" | words | plain, embedded | medium
C model | the embedding model, a plain labelled box "embedding model" | input, output | idle, running | medium
C plane | a 2-dimension plane drawn as two axes, holding the points as arrows from the origin | x_axis, y_axis, query_point, tube_point, recipe_point | empty, plotted, angles_marked | wide
C scores | a row of two plain boxes titled "similarity" | tube_score, recipe_score | hidden, shown, ranked | medium
H 1 The embedding model turns each text into a vector, a list of numbers, so texts with similar meaning land near each other even with no shared words. | embedding, vector, dimension | opens: the query "fix flat tyre" alone as a plain labelled box on a nearly empty screen | closes: the plane with the query_point, tube_point and recipe_point plotted, and the model
H 2 Cosine similarity, the dot product of two length-1 vectors, scores how closely they point the same way, and ranking by it puts the tube document first at 0.96 and the recipe at 0.28. | cosine similarity, dot product | opens: the plane with the query_point, tube_point and recipe_point plotted, and the model | closes: the query, the model, the plane with angles_marked, and the scores ranked with tube_score 0.96 above recipe_score 0.28
"""
    vs_query = """\
# drawn for: night
part query pivot 100 100
 rect 16 56 168 88 r6 f=accent2
 part words pivot 100 100
  rect 26 66 148 68 r4
  label 32 72 136 56
 end
end
pose plain
pose embedded | words y=-6 s=0.9 s=accent
"""
    vs_doc_tube = """\
# drawn for: night
part doc pivot 100 100
 part words pivot 100 70
  rect 20 20 160 100 r6 f=accent2 s=ink
  line 20 38 180 38 s=muted
  label 30 46 140 64
 end
 part vector pivot 60 176 hidden
  line 50 176 150 176 s=muted
  line 60 186 60 130 s=muted
  line 60 176 108 140 s=ink
  poly 108 140 102 152 95 142 f=accent2 s=ink
 end
end
pose plain
pose embedded | vector o=1 | words y=-4
pose winner | vector o=1 s=accent | words y=-4 s=accent s=1.05
"""
    vs_doc_recipe = """\
# drawn for: night
part doc pivot 100 100
 rect 20 36 160 128 r6 f=accent2
 part words pivot 100 82
  rect 32 50 136 64 r4 s=muted
  label 36 54 128 56
 end
 part vector pivot 44 146 hidden
  line 44 146 44 124 s=muted thin
  line 44 146 156 146 s=muted thin
  line 44 146 148 128
  poly 148 128 136 126 140 136 f=ink
 end
end
pose plain
pose embedded | words y=-6 s=0.95 | vector o=1
"""
    vs_model = """\
# drawn for: night
part model pivot 100 100
 rect 30 62 140 76 r6 f=accent2
 label 40 70 120 60
end
part input pivot 100 29
 rect 60 14 80 30 r4
 line 100 44 100 54 s=muted
 poly 94 52 106 52 100 60 s=muted
end
part output pivot 100 171 hidden
 line 100 138 100 148 s=muted
 poly 94 146 106 146 100 154 s=muted
 rect 60 156 80 30 r4
end
pose idle
pose running | input y=6 s=0.9 | output o=1
"""
    vs_plane = """\
# drawn for: night
part plane pivot 160 140
 rect 16 14 288 134 r6 f=accent2
 arc 160 140 110 180 360 s=muted thin dash
 part x_axis pivot 160 140
  line 28 140 298 140
  pline 288 134 298 140 288 146
 end
 part y_axis pivot 160 140
  line 160 146 160 20
  pline 154 30 160 20 166 30
 end
 part recipe_point pivot 94 52 hidden
  line 160 140 94 52
  poly 94 52 105.2 58.6 97.2 64.6
  circle 94 52 4
 end
 part tube_point pivot 248 74 hidden
  line 160 140 248 74
  poly 248 74 241.4 85.2 235.4 77.2
  circle 248 74 4
 end
 part query_point pivot 226 52 hidden
  line 160 140 226 52
  poly 226 52 222.8 64.6 214.8 58.6
  circle 226 52 4
 end
 part angle_recipe pivot 160 140 hidden
  arc 160 140 30 233.13 306.87 s=muted
 end
 part angle_tube pivot 160 140 hidden
  arc 160 140 48 306.87 323.13
  arc 160 140 54 306.87 323.13
 end
end
pose empty
pose plotted | recipe_point o=1 | tube_point o=1 | query_point o=1
pose angles_marked | recipe_point o=1 | tube_point o=1 s=accent | query_point o=1 | angle_recipe o=1 | angle_tube o=1 s=accent
"""
    vs_scores = """\
# drawn for: night
rect 10 30 180 140 r6 f=accent2 s=ink
label 30 38 140 48
line 22 90 178 90 s=muted
part tube_score pivot 58 128 hidden
 rect 22 96 72 64 r4 s=ink
end
part recipe_score pivot 142 128 hidden
 rect 106 96 72 64 r4 s=ink
end
pose hidden
pose shown | tube_score o=1 | recipe_score o=1
pose ranked | tube_score o=1 s=1.12 y=-2 s=accent | recipe_score o=1 s=0.88 y=6
"""
    vs_ch1_txt = """\
B Our query goes in, and a search engine has to find what it means.
S This query, fix flat tyre, goes into a search engine.
> query -> home @query
S The document we want, patch a bike tube, shares no words with it.
> doc_tube.words @tube
S The recipe shares one word, flat, yet it means something else.
> doc_tube.exit @recipe
> doc_recipe.words @flat
S A keyword match would rank the recipe first, and that's wrong.
> doc_recipe.plain @first

B A model turns each text into numbers.
S We pass the query through an *embedding* model, which turns text into numbers that capture its meaning.
> model.running @embedding
> query -> model.input @query
S Out comes a *vector*, a list of numbers standing for that text.
> query.embedded (0.6, 0.8) @vector
S The documents go through the same model.
> doc_tube.embedded (0.8, 0.6) @documents
> doc_recipe.embedded (-0.6, 0.8) @model
S It has learned that fixing a tyre and patching a tube belong together.
> doc_tube.winner @together

B Each number is one direction to measure along.
S Each number in the list is one *dimension*.
> doc_tube.exit @dimension
> doc_recipe.exit @dimension
S Ours has two, so we can draw them; real ones have hundreds.
> query.exit @two
> plane.empty @draw

B Meaning becomes position.
S Now every text becomes a point we can place.
> plane.x_axis @point
> plane.plotted @place
S The point for the query sits at the top, near the tube.
> plane.query_point (query) @query
> plane.tube_point (tube) @tube
S The recipe lands off to the side.
> plane.recipe_point (recipe) @side
S Texts about similar things end up close together.
> plane.tube_point @close
S Meaning has become position.
> model.idle @position
"""
    vs_ch2_txt = """\
B Three vectors sit on the plane, and one number should say how closely they agree.
S Three vectors sit on the plane, and we want one number for how closely two of them point the same way.
> plane.query_point @Three
> plane.tube_point @two
S That score is *cosine similarity*.
> scores.shown @cosine
S Think of it as the angle between them.
> plane.angles_marked
B The dot product turns two vectors into that score.
S To compute it, we take the *dot product*: multiply matching entries, then add them up.
> plane.x_axis @multiply
> plane.y_axis @add
S Multiply 0.6 by 0.8, then 0.8 by 0.6, and add.
> plane.query_point (0.6, 0.8) @0.6
> plane.tube_point (0.8, 0.6) @0.8
S For the query and the tube document, that comes to 0.96.
> scores.tube_score (0.96) @0.96
S All our vectors have length one, so the dot product is the cosine similarity itself.
> hold
B The recipe points away, so it scores low.
S The recipe vector leans the other way, at negative 0.6 and 0.8.
> plane.recipe_point (-0.6, 0.8)
S The same multiply and add gives only 0.28.
> scores.recipe_score (0.28) @0.28
S A smaller number means a wider gap between the directions.
> plane.recipe_point
B Sorting by score puts the tube document on top.
S Now we sort by score.
> scores.ranked
S The tube document comes first at 0.96, with the recipe behind at 0.28.
> scores.tube_score @0.96
> scores.recipe_score @0.28
S Keyword search would've put the recipe first, on one shared word.
> scores.recipe_score
S Our flat tyre query shared no words with the tube document, and it still landed on top.
> query.embedded
"""

    def _parse_allow_weak(txt: str, mem: story.Member) -> cast.Drawing:
        try:
            return cast.parse_drawing(txt, mem)
        except story.Refusal as exc:
            drw = getattr(exc, "drawing", None)
            if exc.id == "weak_pose" and isinstance(drw, cast.Drawing):
                return drw
            raise

    plan = story.parse_plan(vs_plan_txt, 2, text_min=stage.FLOOR, on_disk=True)
    lk = cast.look(plan)
    drawings = {
        "query": _parse_allow_weak(vs_query, plan.cast["query"]),
        "doc_tube": _parse_allow_weak(vs_doc_tube, plan.cast["doc_tube"]),
        "doc_recipe": _parse_allow_weak(vs_doc_recipe, plan.cast["doc_recipe"]),
        "model": _parse_allow_weak(vs_model, plan.cast["model"]),
        "plane": _parse_allow_weak(vs_plane, plan.cast["plane"]),
        "scores": _parse_allow_weak(vs_scores, plan.cast["scores"]),
    }
    ch1 = story.parse_chapter(vs_ch1_txt, plan, 1, text_min=stage.FLOOR, on_disk=True)
    ch2 = story.parse_chapter(vs_ch2_txt, plan, 2, text_min=stage.FLOOR, on_disk=True)
    sp1 = [_speak(s) for s in ch1.sentences]
    sp2 = [_speak(s) for s in ch2.sentences]
    tl1 = stage.stage(ch1, plan, drawings, sp1, lk, text_min=stage.FLOOR, allow_shortfall=True)
    tl2 = stage.stage(ch2, plan, drawings, sp2, lk, text_min=stage.FLOOR, allow_shortfall=True)
    stage.check_timeline(tl1, ch1, plan, drawings, sp1, text=vs_ch1_txt)
    seen1 = lint.Seen(plan, ch1, tl1, drawings, spoken=sp1, text_min=stage.FLOOR)
    seen2 = lint.Seen(plan, ch2, tl2, drawings, spoken=sp2, text_min=stage.FLOOR)

    def _assert_clean_sampled_frames(tl_in: stage.Timeline, drws: dict[str, cast.Drawing], label: str) -> None:
        n_frames = max(1, round(tl_in.seconds * stage.FPS))
        times: list[float] = []
        for k_idx, (s0, s1) in enumerate(tl_in.sentences):
            times.extend((s0 + 0.1, (s0 + s1) / 2, max(s0, s1 - 0.05)))
            if k_idx < len(tl_in.rests):
                times.append(tl_in.rests[k_idx][0])
        sample_frames = sorted({min(max(0, round(t * stage.FPS)), n_frames - 1) for t in times})
        for fi in sample_frames:
            t = fi / stage.FPS
            aim = stage.camera(tl_in, t)
            whole_stage = len(aim) == 3 and abs(aim[2] - 1.0) <= 1e-4
            raw_texts = lint._walk(stage.frame(tl_in, drws, fi))[0]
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
                assert font_px >= stage.TEXT_MIN - 0.5, f"{label} frame {fi}: {entry}"
                if whole_stage:
                    assert x >= -2.0 and y >= -2.0 and x + w <= stage.WIDTH + 2.0 and y + h <= stage.HEIGHT + 2.0, (
                        f"{label} frame {fi} out of frame: {entry}"
                    )
                visible.append(entry)
            for idx_a in range(len(visible)):
                a_t = visible[idx_a]
                for idx_b in range(idx_a + 1, len(visible)):
                    b_t = visible[idx_b]
                    assert not _box_hits((a_t[1], a_t[2], a_t[3], a_t[4]), (b_t[1], b_t[2], b_t[3], b_t[4])), (
                        f"{label} frame {fi} overlap: {a_t} vs {b_t}"
                    )

    _assert_clean_sampled_frames(tl1, drawings, "t9_vector_search_ch1")
    _assert_clean_sampled_frames(tl2, drawings, "t9_vector_search_ch2")

    tips_local = {
        "query_point": (226.0, 52.0),
        "tube_point": (248.0, 74.0),
        "recipe_point": (94.0, 52.0),
    }
    origin_local = (160.0, 140.0)

    def _frame_pt(tl_in: stage.Timeline, drws: dict[str, cast.Drawing], t: float, local_pt: tuple[float, float]) -> tuple[float, float]:
        a_pl = next(a for a in tl_in.tracks if a.id == "plane")
        pb = stage.place(a_pl, t)
        pd = drws["plane"]
        k = pb[2] / pd.box[2]
        sx = pb[0] + (local_pt[0] - pd.box[0]) * k
        sy = pb[1] + (local_pt[1] - pd.box[1]) * k
        aim = stage.camera(tl_in, t)
        assert len(aim) == 3
        cx, cy, z = aim
        return (stage.WIDTH / 2.0 + (sx - cx) * z, stage.HEIGHT / 2.0 + (sy - cy) * z)

    def _assert_near_own_tip(
        tl_in: stage.Timeline,
        drws: dict[str, cast.Drawing],
        sent_idx: int,
        expected: dict[str, str],
    ) -> dict[str, tuple[float, float, float, float]]:
        t = tl_in.sentences[sent_idx][1] - 0.05
        fi = round(t * stage.FPS)
        texts = lint.read(stage.frame(tl_in, drws, fi))[0]
        aim = stage.camera(tl_in, t)
        assert len(aim) == 3
        cam_cx, cam_cy, cam_z = aim
        tips_f = {p: _frame_pt(tl_in, drws, t, pt) for p, pt in tips_local.items()}
        orig_f = _frame_pt(tl_in, drws, t, origin_local)
        found: dict[str, tuple[float, float, float, float]] = {}
        stage_found: dict[str, tuple[float, float, float, float]] = {}
        for part_name, label_text in expected.items():
            matches = [x for x in texts if x[0] == label_text]
            assert len(matches) == 1, (part_name, label_text, texts)
            _, tx, ty, tw, th, _ = matches[0]
            found[part_name] = (tx, ty, tw, th)
            stage_found[part_name] = (
                (tx - stage.WIDTH / 2.0) / cam_z + cam_cx,
                (ty - stage.HEIGHT / 2.0) / cam_z + cam_cy,
                tw / cam_z,
                th / cam_z,
            )
            cx_t, cy_t = tx + tw / 2.0, ty + th / 2.0
            d_own = math.hypot(cx_t - tips_f[part_name][0], cy_t - tips_f[part_name][1])
            d_orig = math.hypot(cx_t - orig_f[0], cy_t - orig_f[1])
            assert d_own < d_orig, (part_name, label_text, d_own, d_orig)
            for other_part, other_tip in tips_f.items():
                if other_part == part_name:
                    continue
                d_other = math.hypot(cx_t - other_tip[0], cy_t - other_tip[1])
                assert d_own < d_other, (part_name, other_part, label_text, d_own, d_other)
        boxes_list = list(found.values())
        for ia in range(len(boxes_list)):
            for ib in range(ia + 1, len(boxes_list)):
                assert not _box_hits(boxes_list[ia], boxes_list[ib]), (expected, found)
        return stage_found

    # 1. ch1 S12 (query, tube), ch1 S13 (query, tube, recipe), ch2 S5 (0.6, 0.8 & 0.8, 0.6), ch2 S8 (all three)
    ch1_s12 = _assert_near_own_tip(tl1, drawings, 11, {"query_point": "query", "tube_point": "tube"})
    ch1_s13 = _assert_near_own_tip(tl1, drawings, 12, {"query_point": "query", "tube_point": "tube", "recipe_point": "recipe"})
    ch2_s5 = _assert_near_own_tip(tl2, drawings, 4, {"query_point": "0.6, 0.8", "tube_point": "0.8, 0.6"})
    ch2_s8 = _assert_near_own_tip(tl2, drawings, 7, {"query_point": "0.6, 0.8", "tube_point": "0.8, 0.6", "recipe_point": "-0.6, 0.8"})

    # sync.py text extraction reads the same part values at those sentences
    st1 = sync.sentence_texts([seen1])
    st2 = sync.sentence_texts([seen2])
    assert {"query", "tube"} <= set(st1[11]["texts"])
    assert {"query", "tube", "recipe"} <= set(st1[12]["texts"])
    assert {"0.6, 0.8", "0.8, 0.6"} <= set(st2[4]["texts"])
    assert {"0.6, 0.8", "0.8, 0.6", "-0.6, 0.8"} <= set(st2[7]["texts"])

    # 2. Moving every arrow's pivot to the shared origin (160, 140) gives the exact same placement
    vs_plane_origin_pivots = (
        vs_plane
        .replace("part recipe_point pivot 94 52 hidden", "part recipe_point pivot 160 140 hidden")
        .replace("part tube_point pivot 248 74 hidden", "part tube_point pivot 160 140 hidden")
        .replace("part query_point pivot 226 52 hidden", "part query_point pivot 160 140 hidden")
    )
    drawings_op = dict(drawings)
    drawings_op["plane"] = _parse_allow_weak(vs_plane_origin_pivots, plan.cast["plane"])
    tl1_op = stage.stage(ch1, plan, drawings_op, sp1, lk, text_min=stage.FLOOR, allow_shortfall=True)
    tl2_op = stage.stage(ch2, plan, drawings_op, sp2, lk, text_min=stage.FLOOR, allow_shortfall=True)
    def _assert_same_boxes(
        got: dict[str, tuple[float, float, float, float]],
        want: dict[str, tuple[float, float, float, float]],
    ) -> None:
        assert set(got) == set(want)
        for key, want_b in want.items():
            assert got[key] == pytest.approx(want_b, abs=0.05), (key, got[key], want_b)

    _assert_same_boxes(_assert_near_own_tip(tl1_op, drawings_op, 11, {"query_point": "query", "tube_point": "tube"}), ch1_s12)
    _assert_same_boxes(_assert_near_own_tip(tl1_op, drawings_op, 12, {"query_point": "query", "tube_point": "tube", "recipe_point": "recipe"}), ch1_s13)
    _assert_same_boxes(_assert_near_own_tip(tl2_op, drawings_op, 4, {"query_point": "0.6, 0.8", "tube_point": "0.8, 0.6"}), ch2_s5)
    _assert_same_boxes(_assert_near_own_tip(tl2_op, drawings_op, 7, {"query_point": "0.6, 0.8", "tube_point": "0.8, 0.6", "recipe_point": "-0.6, 0.8"}), ch2_s8)
    assert stage._part_pill_boxes(
        drawings_op["plane"],
        [("query_point", "query"), ("tube_point", "tube"), ("recipe_point", "recipe")],
        4.0, (), value_font=stage.FLOOR, number_font=stage.FLOOR, text_min=stage.FLOOR,
    ) == stage._part_pill_boxes(
        drawings["plane"],
        [("query_point", "query"), ("tube_point", "tube"), ("recipe_point", "recipe")],
        4.0, (), value_font=stage.FLOOR, number_font=stage.FLOOR, text_min=stage.FLOOR,
    )

    # 3. Tightly angled colliding tip pills nudge outward along their own rays, never swapping or reversing
    tight_plane_txt = """\
# drawn for: night
part plane pivot 160 140
 rect 16 14 288 134 r6 f=accent2
 part a_vec pivot 160 140
  line 160 140 226 52
  circle 226 52 4
 end
 part b_vec pivot 160 140
  line 160 140 236 60
  circle 236 60 4
 end
end
pose empty
pose plotted | a_vec o=1 | b_vec o=1
"""
    tight_member = story.Member("plane", "tight arrows", ("a_vec", "b_vec"), ("empty", "plotted"), "wide")
    tight_d = _parse_allow_weak(tight_plane_txt, tight_member)
    tight_box: stage.Box = (115.0, 200.0, 1200.0, 1200.0 * tight_d.box[3] / tight_d.box[2])
    tight_k = tight_box[2] / tight_d.box[2]
    tight_pills = stage._part_pill_boxes(
        tight_d, [("a_vec", "0.6, 0.8"), ("b_vec", "0.7, 0.7")], tight_k, (),
        box=tight_box, value_font=stage.FLOOR, number_font=stage.FLOOR, text_min=stage.FLOOR,
    )
    pa, pb_t = tight_pills["a_vec"], tight_pills["b_vec"]
    assert not _box_hits(pa, pb_t), (pa, pb_t)
    ca = (pa[0] + pa[2] / 2.0, pa[1] + pa[3] / 2.0)
    cb = (pb_t[0] + pb_t[2] / 2.0, pb_t[1] + pb_t[3] / 2.0)
    # Both lie strictly outward beyond their own tips (farther from origin 160, 140 than the tip at ~114)
    assert math.hypot(ca[0] - 160.0, ca[1] - 140.0) > 114.0
    assert math.hypot(cb[0] - 160.0, cb[1] - 140.0) > 114.0
    # Neither swapped toward the other ray: a_vec stays steeper (higher up, smaller y) than b_vec
    assert ca[1] < cb[1] and ca[0] < cb[0], (ca, cb)

    # 4. While query rests on model.input (S6 lit, S7 & S8 quiet), query's shapes come AFTER model's
    #    in the staged SVG, and an opaque paper knockout precedes query's dimmed group at S7/S8
    for sent_idx, expect_quiet in ((5, False), (6, True), (7, True)):
        t_rest = tl1.sentences[sent_idx][1] - 0.05
        order_ids = [a.id for a, _, _ in stage.scene(tl1, t_rest)]
        assert "model" in order_ids and "query" in order_ids
        assert order_ids.index("model") < order_ids.index("query"), (sent_idx, order_ids)
        svg_str = stage.frame(tl1, drawings, round(t_rest * stage.FPS))
        root = ET.fromstring(svg_str)
        elems = list(root.iter())
        model_input_rects = [
            idx for idx, el in enumerate(elems)
            if el.tag.endswith("rect")
            and el.get("x") == "60" and el.get("y") == "14"
            and el.get("width") == "80" and el.get("height") == "30"
        ]
        model_texts = [idx for idx, el in enumerate(elems) if el.tag.endswith("text") and "".join(el.itertext()) == "embedding model"]
        query_texts = [idx for idx, el in enumerate(elems) if el.tag.endswith("text") and "".join(el.itertext()) in ("fix flat tyre", "0.6, 0.8")]
        query_outer_rects = [
            idx for idx, el in enumerate(elems)
            if el.tag.endswith("rect")
            and el.get("x") == "16" and el.get("y") == "56"
            and el.get("width") == "168" and el.get("height") == "88"
        ]
        assert model_input_rects and model_texts and query_texts and query_outer_rects
        assert max([*model_input_rects, *model_texts]) < min([*query_outer_rects, *query_texts]), (
            sent_idx, model_input_rects, model_texts, query_outer_rects, query_texts,
        )
        # An opaque paper knockout of query's outer rect sits between model and query's body
        paper_ko_rects = [
            idx for idx in query_outer_rects
            if elems[idx].get("fill") == lk.colours["paper"]
        ]
        assert paper_ko_rects, (sent_idx, "expected paper knockout rect for resting guest")
        assert max([*model_input_rects, *model_texts]) < paper_ko_rects[0] < min(query_texts)
        if expect_quiet:
            # Verify the knockout group itself is at full opacity="1.000" while query is dimmed
            parent_map = {child: parent for parent in elems for child in parent}
            cur = elems[paper_ko_rects[0]]
            ko_op = 1.0
            while cur in parent_map:
                cur = parent_map[cur]
                if "opacity" in cur.attrib:
                    ko_op *= float(cur.attrib["opacity"])
            assert ko_op == pytest.approx(1.0), (sent_idx, ko_op)
            cur_q = elems[query_texts[0]]
            q_op = 1.0
            while cur_q in parent_map:
                cur_q = parent_map[cur_q]
                if "opacity" in cur_q.attrib:
                    q_op *= float(cur_q.attrib["opacity"])
            assert q_op < 0.99, (sent_idx, q_op)

    # 5. Legacy folders without floor.txt render byte-for-byte identically to pinned hashes
    for name in ("hash", "closure", "loan", "fridge", "tcp"):
        assert digest(name) == BEFORE[name], f"{name} drifted without floor.txt"



