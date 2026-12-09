"""Stage polish (P2): consistent row placement, no member cut at rest, boxed part values (and box growing),
plus legacy byte-equality for folders without floor.txt."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from film import cast, direction, lint, story, sync, words
from film.direction import InstanceName, Light, MemberId, PartName, Pose, PoseName
from film.pictures import stage

FIXTURES = Path(__file__).parent / "fixtures" / "stage-polish"

LOOK = cast.Look(
    colours={
        "paper": "#faf6ef",
        "ink": "#22242a",
        "accent": "#c9532b",
        "accent2": "#35688a",
        "muted": "#8a867c",
    },
    stroke=5.0,
    seed=3,
    manner="paper",
)


def _inst(member: str, name: str | None = None) -> InstanceName:
    return InstanceName(MemberId(member), name)


def _sent(text: str, beat: int, *changes: direction.Direction) -> story.Sentence:
    return story.Sentence(text, tuple(text.split()), (), tuple(changes), beat)


def _speak(s: story.Sentence) -> words.Spoken:
    t, starts, ends = 0.0, [], []
    for w in s.words:
        starts.append(t)
        t += 0.1 + 0.05 * len(w)
        ends.append(t)
        t += 0.04
    return words.Spoken(np.zeros(int(ends[-1] * words.RATE), np.float32), tuple(starts), tuple(ends))


def _parse_allow_weak(txt: str, mem: story.Member) -> cast.Drawing:
    try:
        return cast.parse_drawing(txt, mem)
    except story.Refusal as exc:
        drw = getattr(exc, "drawing", None)
        if exc.id == "weak_pose" and isinstance(drw, cast.Drawing):
            return drw
        raise


def _load_film(
    name: str,
) -> tuple[story.Plan, cast.Look, dict[str, cast.Drawing], dict[int, tuple[story.Chapter, list[words.Spoken], stage.Timeline, str]]]:
    folder = FIXTURES / name
    floor_path = folder / "floor.txt"
    text_min = int(floor_path.read_text().strip()) if floor_path.exists() else stage.TEXT_MIN
    ch_files = sorted(folder.glob("ch*.txt"), key=lambda p: int(p.stem[2:]))
    plan = story.parse_plan((folder / "plan.txt").read_text(), len(ch_files), text_min=text_min, on_disk=True)
    lk = cast.look(plan)
    drawings: dict[str, cast.Drawing] = {}
    for mid, mem in plan.cast.items():
        cast_file = folder / "cast" / f"{mid}.txt"
        if cast_file.exists():
            drawings[mid] = _parse_allow_weak(cast_file.read_text(), mem)
    chapters: dict[int, tuple[story.Chapter, list[words.Spoken], stage.Timeline, str]] = {}
    for p in ch_files:
        n = int(p.stem[2:])
        raw = p.read_text()
        ch = story.parse_chapter(raw, plan, n, text_min=text_min, on_disk=True)
        sp = [_speak(s) for s in ch.sentences]
        tl = stage.stage(ch, plan, drawings, sp, lk, text_min=text_min, allow_shortfall=True)
        chapters[n] = (ch, sp, tl, raw)
    return plan, lk, drawings, chapters


def _local_to_frame(
    tl: stage.Timeline,
    actor: stage.Actor,
    d: cast.Drawing,
    t: float,
    local_box: stage.Box,
    part: str = "",
) -> stage.Box:
    box = stage.place(actor, t)
    k = box[2] / d.box[2]
    rise = stage.RISE * (1.0 - stage.ease((t - actor.enter) / stage.ENTER))
    sh = stage.shifts(actor, t, d)
    m = (k, 0.0, 0.0, k, box[0] - d.box[0] * k, box[1] + rise - d.box[1] * k)
    if part:
        m = stage._mul_affine(m, stage._part_affine(d, part, sh))
    sb = stage._transform_box(m, local_box)
    aim = stage.camera(tl, t)
    assert len(aim) == 3
    cx, cy, z = aim
    return (
        stage.WIDTH / 2.0 + (sb[0] - cx) * z,
        stage.HEIGHT / 2.0 + (sb[1] - cy) * z,
        sb[2] * z,
        sb[3] * z,
    )


# 1. Consistent row placement ---------------------------------------------------------------------


def test_hash_table_consistent_row_placement_and_stills() -> None:
    """In hash-table ch1 & ch2, pear/kiwi do not fit inside table's slots at 48 px, so fig too
    goes consistently outside (above the row) for the whole chapter, including in stage.still()."""
    plan, _, drawings, chapters = _load_film("hash-table")
    d_table = drawings["table"]
    assert tuple(f"slot_{i}" for i in range(8)) in stage._part_rows(d_table)

    ch1, sp1, tl1, _ = chapters[1]
    a_table1 = next(a for a in tl1.tracks if a.id == "table")
    assert {f"slot_{i}" for i in range(8)} <= a_table1.row_outside

    seen1 = lint.Seen(plan, ch1, tl1, drawings, spoken=sp1, text_min=stage.FLOOR)
    for sent_idx, expected_vals in ((3, {"pear", "fig"}), (4, {"pear", "fig", "kiwi"}), (13, {"pear", "fig", "kiwi"})):
        t = tl1.rests[sent_idx][0]
        pls = stage._part_value_placements(a_table1, t, d_table, stage.place(a_table1, t), stage.FLOOR)
        by_part = {pl.part: pl for pl in pls}
        assert expected_vals <= {pl.text for pl in pls}
        assert all(not pl.inside for pl in pls), pls
        assert "slot_6" in by_part and not by_part["slot_6"].inside

        # Check rendered still frame: every slot value sits above the slot row at >= 48 px
        stl, fi = stage.still(tl1, sent_idx)
        t_still = fi / stage.FPS
        a_still = next(a for a in stl.tracks if a.id == "table")
        still_pls = stage._part_value_placements(a_still, t_still, d_table, stage.place(a_still, t_still), stage.FLOOR)
        assert all(not pl.inside for pl in still_pls), still_pls

        texts = lint.read(stage.frame(stl, drawings, fi))[0]
        slot_top_f = _local_to_frame(stl, a_still, d_table, t_still, stage._extent(d_table, "slot_6"), "slot_6")[1]
        for part_name, val in (("slot_0", "pear"), ("slot_6", "fig"), ("slot_4", "kiwi")):
            if val not in expected_vals:
                continue
            slot_f = _local_to_frame(stl, a_still, d_table, t_still, stage._extent(d_table, part_name), part_name)
            slot_cx = slot_f[0] + slot_f[2] / 2.0
            hits = [
                x for x in texts
                if x[0] == val and abs((x[1] + x[3] / 2.0) - slot_cx) < slot_f[2] * 2.0
            ]
            assert hits, (sent_idx, part_name, val, texts)
            best = min(hits, key=lambda x: abs((x[1] + x[3] / 2.0) - slot_cx))
            assert best[2] + best[4] < slot_top_f, (sent_idx, part_name, val, best, slot_top_f)
            assert best[5] >= stage.FLOOR - 0.5, (sent_idx, part_name, val, best)

        # sync.py agrees on visible values
        vis_vals = {txt for txt, _ in sync._visible_text_entries_at(seen1, t)}
        assert expected_vals <= vis_vals

    # Chapter 2 stays consistent across all table sentences and stills too
    _, _, tl2, _ = chapters[2]
    a_table2 = next(a for a in tl2.tracks if a.id == "table")
    assert {f"slot_{i}" for i in range(8)} <= a_table2.row_outside
    for sent_idx in (1, 2, 7):
        t = tl2.rests[sent_idx][0]
        pls2 = stage._part_value_placements(a_table2, t, d_table, stage.place(a_table2, t), stage.FLOOR)
        assert pls2 and all(not pl.inside for pl in pls2), (sent_idx, pls2)
        stl2, fi2 = stage.still(tl2, sent_idx)
        a_st2 = next(a for a in stl2.tracks if a.id == "table")
        st_pls2 = stage._part_value_placements(a_st2, fi2 / stage.FPS, d_table, stage.place(a_st2, fi2 / stage.FPS), stage.FLOOR)
        assert st_pls2 and all(not pl.inside for pl in st_pls2), (sent_idx, st_pls2)


def test_consistent_row_placement_late_long_word_and_unnumbered_rows() -> None:
    """1. A short early value on a numbered row starts outside from S0 onward (including still(tl, 0))
       when a later sentence writes a too-long value to the same row (numbered-row exception stays).
    2. An unnumbered horizontal row of sibling boxes (cells) grows to hold its value inside where
       there is room (never placing it outside), and refuses with `unreadable_text` when it cannot
       fit at the 48 px floor."""
    # Subtest A: late long word on a numbered row (P2's words-above-row exception stays)
    row_txt = (
        "# drawn for: paper\n"
        "part row pivot 160 80\n"
        + "".join(
            f" part slot_{i} pivot {30 + 66 * i} 80\n  rect {12 + 66 * i} 42 36 76 r4 f=accent2 s=ink\n end\n"
            for i in range(4)
        )
        + "end\npose plain\npose lit | slot_0 s=accent\n"
    )
    plan_num = story.Plan(
        "Row test",
        "Consistent row.",
        "a, longerword",
        "paper",
        {"row": story.Member("row", "a row of four slots", ("slot_0", "slot_1", "slot_2", "slot_3"), ("plain", "lit"), "wide")},
        {},
        (story.Head(1, "Row.", (), "row", "row"),),
    )
    d_row = _parse_allow_weak(row_txt, plan_num.cast["row"])
    ch_late = story.Chapter(1, ("Late long word.",), (
        _sent("Slot zero holds a.", 0, Pose(_inst("row"), PoseName("plain"), cue=0), Light(_inst("row"), PartName("slot_0"), "a", cue=3)),
        _sent("Slot two holds a long word.", 0, Light(_inst("row"), PartName("slot_2"), "longerword", cue=5)),
    ))
    sp_late = [_speak(s) for s in ch_late.sentences]
    tl_late = stage.stage(ch_late, plan_num, {"row": d_row}, sp_late, LOOK, text_min=stage.FLOOR)
    a_row = next(a for a in tl_late.tracks if a.id == "row")
    assert {"slot_0", "slot_1", "slot_2", "slot_3"} <= a_row.row_outside

    # At sentence 0 (before "longerword" is written) AND in stage.still(tl_late, 0), "a" is already outside
    t0 = tl_late.rests[0][0]
    pls0 = stage._part_value_placements(a_row, t0, d_row, stage.place(a_row, t0), stage.FLOOR)
    assert len(pls0) == 1 and pls0[0].text == "a" and not pls0[0].inside
    stl0, fi0 = stage.still(tl_late, 0)
    a_row_s0 = next(a for a in stl0.tracks if a.id == "row")
    pls_st0 = stage._part_value_placements(a_row_s0, fi0 / stage.FPS, d_row, stage.place(a_row_s0, fi0 / stage.FPS), stage.FLOOR)
    assert len(pls_st0) == 1 and pls_st0[0].text == "a" and not pls_st0[0].inside

    # Subtest B: unnumbered horizontal sibling cells grow in place (never outside) or refuse when too wide
    pair_txt = """\
# drawn for: paper
part first pivot 35 100
 rect 14 70 42 60 r6 f=accent2 s=ink
end
line 56 100 144 100 s=muted
part second pivot 165 100
 rect 144 70 42 60 r6 f=accent2 s=ink
end
pose plain
pose lit | second s=accent
"""
    peer_txt = """\
# drawn for: paper
part peer pivot 100 100
 rect 20 50 160 100 r6 f=accent2 s=ink
 label 30 64 140 72
end
pose plain
pose lit | peer s=accent
"""
    plan_pair = story.Plan(
        "Pair test",
        "Unnumbered sibling row.",
        "ok, sixval, longvalue",
        "paper",
        {
            "pair": story.Member("pair", "two linked boxes", ("first", "second"), ("plain", "lit"), "small"),
            "peer": story.Member("peer", 'a peer box "peer"', ("peer",), ("plain", "lit"), "medium"),
        },
        {},
        (story.Head(1, "Pair.", (), "pair", "pair"),),
    )
    drws_pair = {
        "pair": _parse_allow_weak(pair_txt, plan_pair.cast["pair"]),
        "peer": _parse_allow_weak(peer_txt, plan_pair.cast["peer"]),
    }
    assert stage._part_rows(drws_pair["pair"]) == (("first", "second"),)
    assert stage._numbered_rows(drws_pair["pair"]) == ()

    # When there is room to grow `second` within grow_slack, both values sit INSIDE their boxes (never outside)
    ch_pair_grow = story.Chapter(1, ("Unnumbered row grows inside.",), (
        _sent("Peer and pair arrive.", 0, Pose(_inst("peer"), PoseName("plain"), cue=0), Light(_inst("pair"), PartName("first"), "ok", cue=2)),
        _sent("Second takes a wider word.", 0, Light(_inst("pair"), PartName("second"), "sixval", cue=3)),
    ))
    sp_pg = [_speak(s) for s in ch_pair_grow.sentences]
    tl_pg = stage.stage(ch_pair_grow, plan_pair, drws_pair, sp_pg, LOOK, text_min=stage.FLOOR)
    a_pair_g = next(a for a in tl_pg.tracks if a.id == "pair")
    assert a_pair_g.row_outside == frozenset()

    t_pg1 = tl_pg.rests[1][0]
    box_pg1 = stage.place(a_pair_g, t_pg1)
    k_pg1 = box_pg1[2] / drws_pair["pair"].box[2]
    pls_pg1 = stage._part_value_placements(a_pair_g, t_pg1, drws_pair["pair"], box_pg1, stage.FLOOR)
    assert {pl.text for pl in pls_pg1} == {"ok", "sixval"}
    assert all(pl.inside and not pl.unfit for pl in pls_pg1)
    pl_second = next(pl for pl in pls_pg1 if pl.part == "second")
    assert pl_second.grown and pl_second.box is not None and pl_second.box.box[2] > 42.0
    assert pl_second.font_local * k_pg1 >= stage.FLOOR - 0.5

    seen_pg = lint.Seen(plan_pair, ch_pair_grow, tl_pg, drws_pair, spoken=sp_pg, text_min=stage.FLOOR)
    vis_pg = {txt for txt, _ in sync._visible_text_entries_at(seen_pg, t_pg1)}
    assert {"ok", "sixval"} <= vis_pg

    # When a cell value cannot fit inside its box at 48 px within grow_slack (e.g. `longvalue`), stage refuses with `unreadable_text`
    ch_pair_refuse = story.Chapter(1, ("Unnumbered row refuses.",), (
        _sent("Peer and pair arrive.", 0, Pose(_inst("peer"), PoseName("plain"), cue=0), Light(_inst("pair"), PartName("first"), "ok", cue=2)),
        _sent(
            "Second takes a wide word.",
            0,
            Light(_inst("pair"), PartName("second"), "longvalue", cue=3),
        ),
    ))
    sp_pr = [_speak(s) for s in ch_pair_refuse.sentences]
    with pytest.raises(story.Refusal) as exc_pair:
        stage.stage(ch_pair_refuse, plan_pair, drws_pair, sp_pr, LOOK, text_min=stage.FLOOR)
    assert exc_pair.value.id == "unreadable_text"
    assert "`pair.second`" in exc_pair.value.reason
    assert "cannot fit inside its box at 48 px" in exc_pair.value.reason
    assert "shorten" in exc_pair.value.reason

    # Subtest C: unnumbered row where ALL values fit -> all stay inside without growing
    ch_pair_in = story.Chapter(1, ("Unnumbered row inside.",), (
        _sent("First holds one.", 0, Light(_inst("pair"), PartName("first"), "1", cue=2)),
        _sent("Second holds two.", 0, Light(_inst("pair"), PartName("second"), "2", cue=2)),
    ))
    sp_pi = [_speak(s) for s in ch_pair_in.sentences]
    tl_pi = stage.stage(ch_pair_in, plan_pair, drws_pair, sp_pi, LOOK, text_min=stage.FLOOR)
    a_pair_i = next(a for a in tl_pi.tracks if a.id == "pair")
    assert a_pair_i.row_outside == frozenset()
    t_pi1 = tl_pi.rests[1][0]
    pls_pi1 = stage._part_value_placements(a_pair_i, t_pi1, drws_pair["pair"], stage.place(a_pair_i, t_pi1), stage.FLOOR)
    assert {pl.text for pl in pls_pi1} == {"1", "2"}
    assert all(pl.inside for pl in pls_pi1)


# 2. No member cut by the frame edge at rest ------------------------------------------------------


def test_cut_at_rest_empty_on_both_evidence_films() -> None:
    """Every chapter of hash-table and vector-search holds all shown members wholly in or out at every rest view."""
    for film_name in ("hash-table", "vector-search"):
        _, _, drawings, chapters = _load_film(film_name)
        for ch_n, (_, _, tl, _) in chapters.items():
            assert stage.cut_at_rest(tl) == [], (film_name, ch_n)
            assert stage.cut_at_rest(tl, drawings) == [], (film_name, ch_n)


def test_cut_at_rest_catches_synthetic_cut_and_allows_passing_move_cut() -> None:
    """cut_at_rest detects a member cut at a rest view, ignores passing cuts strictly during a camera
    move, and staged chapters widen rather than cut a neighbouring member."""
    # Synthetic cut at rest: actor at x=100..500, camera rests at (900, 540, 1.5) -> left edge at x=260
    actor_cut = stage.Actor("box_a", "box_a", "drawing", (100.0, 340.0, 400.0, 200.0), 0.0, 10.0)
    tl_cut = stage.Timeline(
        seconds=5.0,
        sentences=((0.0, 4.0),),
        keys=(),
        look=LOOK,
        tracks=(actor_cut,),
        camera=((0.0, (900.0, 540.0, 1.5)),),
        text_min=stage.FLOOR,
    )
    cuts = stage.cut_at_rest(tl_cut)
    assert cuts and cuts[0][1] == "box_a" and cuts[0][0] >= stage.CAMERA - 0.05

    # Passing cut only during camera move [1.0, 2.1]: actor at x=600..800 is whole at home [0, 1.0]
    # and wholly outside at rest [2.1, 5.0] (view left edge = 1500 - 480 = 1020 > 800)
    actor_pass = stage.Actor("box_b", "box_b", "drawing", (600.0, 440.0, 200.0, 200.0), 0.0, 10.0)
    tl_pass = stage.Timeline(
        seconds=5.0,
        sentences=((0.0, 4.0),),
        keys=(),
        look=LOOK,
        tracks=(actor_pass,),
        camera=((1.0, (1500.0, 540.0, 2.0)),),
        text_min=stage.FLOOR,
    )
    assert stage.cut_at_rest(tl_pass) == []

    # Staged multi-member chapter where a close shot on one host could cut its neighbour:
    # camera widens cleanly (never cutting any member at rest)
    card_txt = """\
# drawn for: paper
part card pivot 100 100
 rect 20 50 160 100 r6 f=accent2 s=ink
 part val pivot 100 100
  rect 40 72 120 56 r4 s=ink
 end
end
pose plain
pose lit | val s=accent
"""
    plan_w = story.Plan(
        "Widen test",
        "No member cut.",
        "hi",
        "paper",
        {
            "left": story.Member("left", "left box", ("val",), ("plain", "lit"), "small"),
            "mid": story.Member("mid", "middle box", ("val",), ("plain", "lit"), "small"),
            "right": story.Member("right", "right box", ("val",), ("plain", "lit"), "small"),
        },
        {},
        (story.Head(1, "Three boxes.", (), "left", "right"),),
    )
    drws_w = {m: _parse_allow_weak(card_txt, plan_w.cast[m]) for m in ("left", "mid", "right")}
    ch_w = story.Chapter(1, ("Three boxes.",), (
        _sent("Three boxes appear together.", 0,
              Pose(_inst("left"), PoseName("plain"), cue=0),
              Pose(_inst("mid"), PoseName("plain"), cue=1),
              Pose(_inst("right"), PoseName("plain"), cue=2)),
        _sent("Focus closely on the left box value.", 0, Light(_inst("left"), PartName("val"), "hi", cue=4)),
        _sent("All three stay whole on stage.", 0, Pose(_inst("right"), PoseName("lit"), cue=2)),
    ))
    sp_w = [_speak(s) for s in ch_w.sentences]
    tl_w = stage.stage(ch_w, plan_w, drws_w, sp_w, LOOK, text_min=stage.FLOOR)
    assert stage.cut_at_rest(tl_w) == []
    assert stage.cut_at_rest(tl_w, drws_w) == []


# 3. Box-like part value inside its box (and growing where there is room) -------------------------


def test_box_part_value_inside_hash_fn_result_and_grow_box() -> None:
    """1. In hash-table ch1, '52' and '4' sit inside hash_fn.result's box at >= 48 px and hide with it.
    2. A small non-row rect box grows in place where there is room so its value fits inside at >= 48 px.
    3. When surrounding obstacles leave no room to grow, the chapter is refused with `unreadable_text`
       naming the part and telling the writer to shorten the value (never placed outside the box)."""
    # Subtest A: hash-table ch1 hash_fn.result
    plan, _, drawings, chapters = _load_film("hash-table")
    d_hfn = drawings["hash_fn"]
    pb_res = stage._part_box(d_hfn, "result")
    assert pb_res is not None and pb_res.is_rect

    ch1, sp1, tl1, _ = chapters[1]
    a_hfn = next(a for a in tl1.tracks if a.id == "hash_fn")
    seen1 = lint.Seen(plan, ch1, tl1, drawings, spoken=sp1, text_min=stage.FLOOR)

    for sent_idx, expected_val in ((7, "52"), (8, "4")):
        t = tl1.rests[sent_idx][0]
        box = stage.place(a_hfn, t)
        k = box[2] / d_hfn.box[2]
        pls = stage._part_value_placements(a_hfn, t, d_hfn, box, stage.FLOOR)
        res_pl = next(pl for pl in pls if pl.part == "result")
        assert res_pl.text == expected_val
        assert res_pl.inside and res_pl.box is not None
        assert res_pl.font_local * k >= stage.FLOOR - 0.5

        fi = round(t * stage.FPS)
        texts = lint.read(stage.frame(tl1, drawings, fi))[0]
        res_f = _local_to_frame(tl1, a_hfn, d_hfn, t, res_pl.box.box, "result")
        hits = [
            x for x in texts
            if x[0] == expected_val
            and res_f[0] - 2.0 <= x[1] + x[3] / 2.0 <= res_f[0] + res_f[2] + 2.0
            and res_f[1] - 2.0 <= x[2] + x[4] / 2.0 <= res_f[1] + res_f[3] + 2.0
        ]
        assert hits, (sent_idx, expected_val, res_f, texts)
        assert hits[0][5] >= stage.FLOOR - 0.5
        assert any(txt == expected_val and src == "hash_fn.result value" for txt, src in sync._visible_text_entries_at(seen1, t))

    # At sentence 10 (> hash_fn.idle), result is hidden so '4' hides with it in sync.py too
    t_idle = tl1.sentences[10][1] - 0.05
    assert not any(src == "hash_fn.result value" for _, src in sync._visible_text_entries_at(seen1, t_idle))

    # Subtest B: small rect box with room around it grows so '12345' fits inside at >= 48 px
    grow_card_txt = """\
# drawn for: paper
part card pivot 100 100
 rect 10 20 180 160 r6 f=accent2 s=ink
 part out pivot 100 108
  rect 80 100 40 16 r4 s=ink
 end
end
pose plain
pose active | out s=accent
"""
    peer_wide_txt = """\
# drawn for: paper
part peer pivot 160 80
 rect 10 30 300 100 r6 f=accent2 s=ink
 label 30 50 260 60
end
pose plain
pose lit | peer s=accent
"""
    plan_g = story.Plan(
        "Grow box test",
        "Grow a small box where there is room.",
        "12345",
        "paper",
        {
            "card": story.Member("card", "a card with a small output box", ("out",), ("plain", "active"), "medium"),
            "peer": story.Member("peer", 'a wide peer "peer"', ("peer",), ("plain", "lit"), "wide"),
        },
        {},
        (story.Head(1, "Grow box.", (), "card", "card"),),
    )
    drws_g = {
        "card": _parse_allow_weak(grow_card_txt, plan_g.cast["card"]),
        "peer": _parse_allow_weak(peer_wide_txt, plan_g.cast["peer"]),
    }
    ch_g = story.Chapter(1, ("Grow.",), (
        _sent("Peer and card appear.", 0, Pose(_inst("peer"), PoseName("plain"), cue=0), Pose(_inst("card"), PoseName("plain"), cue=2)),
        _sent("The output box holds 12345.", 0, Light(_inst("card"), PartName("out"), "12345", cue=4)),
    ))
    sp_g = [_speak(s) for s in ch_g.sentences]
    tl_g = stage.stage(ch_g, plan_g, drws_g, sp_g, LOOK, text_min=stage.FLOOR)
    a_card = next(a for a in tl_g.tracks if a.id == "card")
    t_g = tl_g.rests[1][0]
    box_g = stage.place(a_card, t_g)
    pls_g = stage._part_value_placements(a_card, t_g, drws_g["card"], box_g, stage.FLOOR)
    assert len(pls_g) == 1
    pl_g = pls_g[0]
    assert pl_g.inside and pl_g.grown and pl_g.box is not None
    assert pl_g.box.box[2] > 40.0 and pl_g.box.box[3] > 16.0

    fi_g = round(t_g * stage.FPS)
    svg_g = stage.frame(tl_g, drws_g, fi_g)
    root_g = ET.fromstring(svg_g)
    grown_rects = [
        (float(el.get("width", "0")), float(el.get("height", "0")))
        for el in root_g.iter()
        if el.tag.endswith("rect") and el.get("fill") == "none" and el.get("width") and el.get("height")
    ]
    assert any(
        abs(w - pl_g.box.box[2]) < 0.2 and abs(h - pl_g.box.box[3]) < 0.2
        for w, h in grown_rects
    ), (pl_g.box.box, grown_rects)
    texts_g = lint.read(svg_g)[0]
    hits_g = [x for x in texts_g if x[0] == "12345"]
    assert hits_g and hits_g[0][5] >= stage.FLOOR - 0.5
    seen_g = lint.Seen(plan_g, ch_g, tl_g, drws_g, spoken=sp_g, text_min=stage.FLOOR)
    assert any(txt == "12345" and src == "card.out value" for txt, src in sync._visible_text_entries_at(seen_g, t_g))

    # Subtest C: tightly boxed-in small rect with NO room to grow is refused with `unreadable_text`
    # (never placed outside the cell).
    tight_card_txt = """\
# drawn for: paper
part card pivot 100 100
 rect 10 20 180 160 r6 f=accent2 s=ink
 rect 14 24 68 152 r2 f=paper s=muted
 rect 118 24 68 152 r2 f=paper s=muted
 rect 84 24 32 62 r2 f=paper s=muted
 rect 84 114 32 62 r2 f=paper s=muted
 part tiny pivot 100 100
  rect 84 88 32 24 r2 s=ink
 end
end
pose plain
pose active | tiny s=accent
"""
    plan_t = story.Plan(
        "Refuse box test",
        "Refuse when a cell has no room to grow.",
        "12345",
        "paper",
        {
            "card": story.Member("card", "a crowded card", ("tiny",), ("plain", "active"), "medium"),
            "peer": story.Member("peer", 'a wide peer "peer"', ("peer",), ("plain", "lit"), "wide"),
        },
        {},
        (story.Head(1, "Refuse.", (), "card", "card"),),
    )
    drws_t = {
        "card": _parse_allow_weak(tight_card_txt, plan_t.cast["card"]),
        "peer": _parse_allow_weak(peer_wide_txt, plan_t.cast["peer"]),
    }
    ch_t = story.Chapter(1, ("Refuse.",), (
        _sent("Peer and card appear.", 0, Pose(_inst("peer"), PoseName("plain"), cue=0), Pose(_inst("card"), PoseName("plain"), cue=2)),
        _sent("Tiny holds 12345.", 0, Light(_inst("card"), PartName("tiny"), "12345", cue=2)),
    ))
    sp_t = [_speak(s) for s in ch_t.sentences]
    with pytest.raises(story.Refusal) as exc_t:
        stage.stage(ch_t, plan_t, drws_t, sp_t, LOOK, text_min=stage.FLOOR)
    assert exc_t.value.id == "unreadable_text"
    assert "`card.tiny`" in exc_t.value.reason
    assert "shorten" in exc_t.value.reason
    assert "cell" in exc_t.value.reason


def test_vector_search_cell_value_fits_grown_or_refused_never_outside() -> None:
    """Brief P9 (stage): a value written to a box-like cell (`scores.tube_score`) is drawn inside
    that cell (growing the cell and its enclosing parent box where there is room) or refused with
    `unreadable_text` naming the part — never hung outside the box. Hash-table's `'4'` still sits
    inside `hash_fn.result`."""
    vs_dir = FIXTURES / "vector-search"
    ch_files = sorted(vs_dir.glob("ch*.txt"), key=lambda p: int(p.stem[2:]))
    plan_vs = story.parse_plan((vs_dir / "plan.txt").read_text(encoding="utf-8"), len(ch_files))
    look_vs = cast.look(plan_vs)
    drws_vs: dict[str, cast.Drawing] = {
        mid: _parse_allow_weak((vs_dir / "cast" / f"{mid}.txt").read_text(encoding="utf-8"), mem)
        for mid, mem in plan_vs.cast.items()
    }
    ch2_raw = (vs_dir / "ch2.txt").read_text(encoding="utf-8")
    assert "> scores.tube_score (0.96) @0.96" in ch2_raw
    ch2_evidence_txt = ch2_raw.replace(
        "> scores.tube_score (0.96) @0.96",
        "> scores.tube_score (0.48+0.48=0.96) @0.96",
        1,
    )
    ch2_ev = story.parse_chapter(ch2_evidence_txt, plan_vs, 2)
    sp_ev = [_speak(s) for s in ch2_ev.sentences]

    # 1. Exact vector-search evidence line 17: either fits inside the grown cell or is refused
    #    with `unreadable_text` naming `scores.tube_score` — never placed outside the cell.
    try:
        tl_ev = stage.stage(ch2_ev, plan_vs, drws_vs, sp_ev, look_vs, text_min=stage.FLOOR)
    except story.Refusal as exc_ev:
        assert exc_ev.id == "unreadable_text"
        assert "`scores.tube_score`" in exc_ev.reason
        assert "shorten" in exc_ev.reason
        assert "cell" in exc_ev.reason
    else:
        a_scores = next(a for a in tl_ev.tracks if a.id == "scores")
        d_scores = drws_vs["scores"]
        found_ev = False
        for r_t, _, _, _ in tl_ev.rests:
            box_s = stage.place(a_scores, r_t)
            k_s = box_s[2] / d_scores.box[2]
            for pl in stage._part_value_placements(a_scores, r_t, d_scores, box_s, stage.FLOOR):
                if pl.part == "tube_score" and pl.text == "0.48+0.48=0.96":
                    found_ev = True
                    assert pl.inside and not pl.unfit and pl.box is not None
                    assert pl.font_local * k_s >= stage.FLOOR - 0.5
        assert found_ev

    # 2. When `scores` has room on stage, growing `scores.tube_score` and its enclosing parent box
    #    holds `"0.48+0.48=0.96"` inside the grown cell at >= 48 px without hanging outside.
    ch_grow = story.Chapter(1, ("Scores grows.",), (
        _sent("The similarity box arrives.", 0, Pose(_inst("scores"), PoseName("shown"), cue=1)),
        _sent("The tube score adds 0.48 plus 0.48 to 0.96.", 0, Light(_inst("scores"), PartName("tube_score"), "0.48+0.48=0.96", cue=4)),
    ))
    sp_grow = [_speak(s) for s in ch_grow.sentences]
    tl_grow = stage.stage(ch_grow, plan_vs, drws_vs, sp_grow, look_vs, text_min=stage.FLOOR)
    assert stage.cut_at_rest(tl_grow, drws_vs) == []
    a_sc = next(a for a in tl_grow.tracks if a.id == "scores")
    d_sc = drws_vs["scores"]
    t_sc = tl_grow.rests[1][0]
    box_sc = stage.place(a_sc, t_sc)
    k_sc = box_sc[2] / d_sc.box[2]
    pls_sc = stage._part_value_placements(a_sc, t_sc, d_sc, box_sc, stage.FLOOR)
    pl_ts = next(pl for pl in pls_sc if pl.part == "tube_score")
    assert pl_ts.text == "0.48+0.48=0.96"
    assert pl_ts.inside and pl_ts.grown and not pl_ts.unfit and pl_ts.box is not None
    assert pl_ts.box.box[2] > 72.0
    assert pl_ts.font_local * k_sc >= stage.FLOOR - 0.5
    ov_parts = {ov_p for ov_p, _, _ in pl_ts.extra_overrides}
    assert "" in ov_parts and "recipe_score" in ov_parts

    svg_sc = stage.frame(tl_grow, drws_vs, round(t_sc * stage.FPS))
    texts_sc = lint.read(svg_sc)[0]
    ts_f = _local_to_frame(tl_grow, a_sc, d_sc, t_sc, pl_ts.box.box, "tube_score")
    hits_sc = [
        x for x in texts_sc
        if x[0] == "0.48+0.48=0.96"
        and ts_f[0] - 2.0 <= x[1] + x[3] / 2.0 <= ts_f[0] + ts_f[2] + 2.0
        and ts_f[1] - 2.0 <= x[2] + x[4] / 2.0 <= ts_f[1] + ts_f[3] + 2.0
    ]
    assert hits_sc and hits_sc[0][5] >= stage.FLOOR - 0.5

    # 3. Hash-table's '4' still sits inside `hash_fn.result` at >= 48 px.
    _, _, ht_drawings, ht_chapters = _load_film("hash-table")
    _, _, ht_tl1, _ = ht_chapters[1]
    a_hfn = next(a for a in ht_tl1.tracks if a.id == "hash_fn")
    t_four = ht_tl1.rests[8][0]
    box_hfn = stage.place(a_hfn, t_four)
    k_hfn = box_hfn[2] / ht_drawings["hash_fn"].box[2]
    pl_four = next(
        pl for pl in stage._part_value_placements(a_hfn, t_four, ht_drawings["hash_fn"], box_hfn, stage.FLOOR)
        if pl.part == "result"
    )
    assert pl_four.text == "4" and pl_four.inside and not pl_four.unfit and pl_four.box is not None
    assert pl_four.font_local * k_hfn >= stage.FLOOR - 0.5


# 4. Legacy byte-equality without floor.txt -------------------------------------------------------


def test_legacy_without_floor_unchanged() -> None:
    """Folders without floor.txt stage and render byte-for-byte identically to pinned legacy digests."""
    from test_ways import BEFORE, digest

    for name in ("hash", "closure", "loan", "fridge", "tcp"):
        assert digest(name) == BEFORE[name], f"{name} drifted without floor.txt"

    # Explicit legacy stage call sets no 48 px row_outside or box growing
    hash_dir = Path(__file__).parent / "fixtures" / "hash"
    assert not (hash_dir / "floor.txt").exists()
    plan_h = story.parse_plan((hash_dir / "plan.txt").read_text(), 1, on_disk=True)
    lk_h = cast.look(plan_h)
    drws_h = {
        mid: _parse_allow_weak((hash_dir / "cast" / f"{mid}.txt").read_text(), mem)
        for mid, mem in plan_h.cast.items()
        if (hash_dir / "cast" / f"{mid}.txt").exists()
    }
    ch_h = story.parse_chapter((hash_dir / "ch1.txt").read_text(), plan_h, 1, on_disk=True)
    sp_h = [_speak(s) for s in ch_h.sentences]
    tl_h = stage.stage(ch_h, plan_h, drws_h, sp_h, lk_h)
    assert tl_h.text_min == stage.TEXT_MIN
    assert all(a.row_outside == frozenset() for a in tl_h.tracks)
