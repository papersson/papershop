"""Chapter timeline construction, 48 px layout verification, and timeline fault checks."""
from __future__ import annotations

import bisect
import dataclasses
import math
import random
import re
from collections.abc import Sequence
from typing import Literal, assert_never

from ... import cast, direction, screens, story, words

from .framing import _camera, _framed, _touch, _type, camera
from .geometry import (
    _Affine,
    _BoxedPlacement,
    _actor_grow_slack,
    _actor_row_outside,
    _extent,
    _fit_part_box_full,
    _label_local_boxes,
    _mul_affine,
    _numbered_parts,
    _numbered_rows,
    _overlaps,
    _part_pill_boxes,
    _part_screen_box,
    _part_value_placements,
    _row_outside_parts,
    _seats,
    _shift_matrix,
    _shown_numbered_parts,
    _tip_anchor,
    _transform_box,
)
from .layout import (
    GUEST_PAD,
    _GuestError,
    _GuestSpec,
    _SeatedGuest,
    _choose_code_cols,
    _code_rows,
    _find_guest_spot,
    _first_guest_blocker,
    _guest_boxes_at,
    _host_own_text_boxes,
    _layout,
    _least,
    _member_pill_boxes,
    _solve_host_guests_at_size,
)
from .model import (
    Actor,
    BREATH,
    Box,
    CAMERA,
    CODE_GUTTER,
    CODE_LINE,
    CODE_PAD,
    DOCK_FILL,
    DOCK_MIN,
    ENTER,
    EPS,
    EXIT,
    FADE,
    FOCUS,
    FPS,
    GAP,
    HEIGHT,
    LAND,
    LEAD,
    LINK,
    MEMBER_MIN,
    MONO,
    MOVE,
    MOVE_MIN,
    Move,
    POSE,
    PosePoint,
    RISE,
    SAFE,
    SCREEN_SCALE,
    SETTLE,
    Shortfall,
    TEXT_MIN,
    TIGHT_MARGIN,
    TYPE_FIELD,
    TYPE_SLACK,
    Timeline,
    View,
    WIDTH,
    _Track,
    _effective_size,
    _number_font,
    _thin,
    _times,
    _value_font,
    _window,
    ease,
    travel_start,
)
from .moment import (
    _actor_name,
    _docked_to,
    _in_label,
    _in_label_value,
    _label_words,
    _legible,
    _named,
    _named_instances,
    _part_opacity,
    _pieces,
    _pointed,
    _rendered_opacity,
    _rendered_pose,
    presence,
    scene,
    shifts,
)


def _beats(chapter: story.Chapter) -> tuple[list[str], dict[str, set[int]]]:
    """Actors in order of first naming, and the beats that name each. A member resting in another is
    named whenever its host is, and the host whenever it is: they leave together."""
    order: list[str] = []
    beats: dict[str, set[int]] = {}
    dock: dict[str, str] = {}
    for s in chapter.sentences:
        for c in s.changes:
            for a in _named(c):
                order += [] if a in beats else [a]
                beats.setdefault(a, set()).add(s.beat)
            match c:
                case direction.Move(who=who, to=to):
                    match to:
                        case direction.Home():
                            dock[str(who)] = ""
                        case direction.Target(host=host):
                            dock[str(who)] = str(host)
                        case _ as never:
                            assert_never(never)
                case (
                    direction.Pose()
                    | direction.Light()
                    | direction.Link()
                    | direction.Exit()
                    | direction.Type()
                    | direction.Mark()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                | direction.SceneCue()
                ):
                    pass
                case _ as never:
                    assert_never(never)
    for a, host in dock.items():
        if host:
            beats[a] = beats[host] = beats[a] | beats[host]
    return order, beats

# Motion: building the tracks ----------------------------------------------------------------------

def _grow(changes: Sequence[direction.Direction], plan: story.Plan, drawings: dict[str, cast.Drawing]) -> None:
    """Each window laid out to show whole every text a sentence points at or types (screens.grown), from the
    changes of the whole film where the caller has them, so a window keeps one shape across its chapters: its
    drawing in `drawings` is replaced, so the frames drawn from them show it too. Kept when all fit."""
    by_screen: dict[str, dict[str, list[str]]] = {}
    for c in changes:
        match c:
            case direction.Light(who=who, part=part, value=value):
                sid = str(who.member)
                if sid in plan.screens and sid in drawings:
                    by_screen.setdefault(sid, {}).setdefault(str(part), []).append(value)
            case (
                direction.Pose()
                | direction.Move()
                | direction.Link()
                | direction.Exit()
                | direction.Type()
                | direction.Mark()
                | direction.Hold()
                | direction.Show()
                | direction.Hide()
                | direction.Dim()
                | direction.LightInDiagram()
                | direction.Draw()
                | direction.MoveInDiagram()
                | direction.Tint()
                | direction.Write()
                | direction.SceneCue()
            ):
                pass
            case _ as never:
                assert_never(never)
    for sid, pointed in by_screen.items():
        if (g := screens.grown(plan.screens[sid], pointed)) != drawings[sid].screen:
            drawings[sid] = screens.drawing(g)

def _chapter_lines(text: str) -> tuple[dict[tuple[int, int], int], dict[int, int], dict[tuple[int, int], str]]:
    """Map (sentence_idx, change_idx) -> 1-based line number, beat_idx -> line number, and raw `> ...` line."""
    change_lines: dict[tuple[int, int], int] = {}
    beat_lines: dict[int, int] = {}
    change_raw: dict[tuple[int, int], str] = {}
    beat_idx = -1
    sent_idx = -1
    chg_idx = 0
    for line_no, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("B "):
            beat_idx += 1
            beat_lines[beat_idx] = line_no
        elif s.startswith("S "):
            sent_idx += 1
            chg_idx = 0
        elif s.startswith("> ") and sent_idx >= 0:
            change_lines[(sent_idx, chg_idx)] = line_no
            change_raw[(sent_idx, chg_idx)] = s
            chg_idx += 1
    return change_lines, beat_lines, change_raw

def hidden_parts(member: story.Member, d: cast.Drawing) -> dict[str, tuple[str, ...]]:
    """Parts of `member` hidden in at least one pose, mapped to the poses that show them."""
    out: dict[str, tuple[str, ...]] = {}
    for part in member.parts:
        if part not in d.parts:
            continue
        showing = tuple(p for p in member.poses if _part_opacity(d, p, part) > 1e-6)
        if len(showing) < len(member.poses):
            out[part] = showing
    return out

def _cue_suffix(c: direction.Direction, sen: story.Sentence, raw: str | None) -> str:
    if raw is not None and (m := re.search(r"\s@\S+$", raw)):
        return m.group(0)
    cue = c.cue
    if cue is not None and 0 <= cue < len(sen.words):
        word = sen.words[cue]
        nth = sum(1 for w in sen.words[:cue + 1] if story._same(w, word))
        return f" @{word}#{nth}" if nth > 1 else f" @{word}"
    return ""

def _direction_line(c: direction.Direction, sen: story.Sentence, raw: str | None) -> str:
    if raw is not None:
        return raw
    return f"> {direction.written(c)}{_cue_suffix(c, sen, None)}"

def _hidden_reason(
    who: direction.InstanceName,
    part: str,
    cur_pose: str,
    member: story.Member,
    d: cast.Drawing,
    offending: str,
    cue_sfx: str,
    *,
    before_only: bool = False,
) -> str:
    when = "before this cue" if before_only else "at or before this cue"
    showing = [p for p in member.poses if _part_opacity(d, p, part) > 1e-6]
    if len(showing) == 1:
        pose_line = f"> {who}.{showing[0]}" + ("" if before_only else cue_sfx)
        return (
            f"`{who}.{part}` is hidden until the pose `{showing[0]}`: "
            f"pose `{who}.{showing[0]}` first, {when}. "
            f"Replace `{offending}` with `{pose_line}` then `{offending}`."
        )
    if showing:
        listed = ", ".join(f"`{p}`" for p in showing)
        pose_line = f"> {who}.{showing[0]}" + ("" if before_only else cue_sfx)
        return (
            f"`{who}.{part}` is hidden in pose `{cur_pose}` (shown in {listed}): "
            f"pose `{who}.{showing[0]}` first, {when}. "
            f"Replace `{offending}` with `{pose_line}` then `{offending}`."
        )
    return (
        f"`{who}.{part}` is hidden in every pose of `{who.member}` (`{offending}`): "
        f"show it in a pose of `cast/{who.member}.txt` or target a visible part."
    )

type ChapterFaultKind = Literal["lit_hidden_part", "hidden_target", "lit_empty_label"]

def timeline_faults(
    timeline: Timeline,
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: Sequence[words.Spoken] | None = None,
    *,
    text: str | None = None,
) -> list[tuple[int, int, float, ChapterFaultKind, str, str]]:
    """Decide `lit_hidden_part`, `hidden_target` and `lit_empty_label` from the staged `timeline` using
    the renderer's own functions (`presence`, `shifts`, `_label_words`, `_pieces`, `FADE`, `LINK`).
    Returns `(sentence_idx, line_no, t_show, kind, who, reason)`."""
    change_lines, _, change_raw = _chapter_lines(text) if text is not None else ({}, {}, {})
    byid: dict[str, Actor] = {a.id: a for a in timeline.tracks}
    faults: list[tuple[int, int, float, ChapterFaultKind, str, str]] = []
    used_points: dict[tuple[str, int, str], int] = {}
    used_moves: dict[tuple[str, int], int] = {}

    for k, sen in enumerate(chapter.sentences):
        if k >= len(timeline.sentences):
            break
        s0, s1 = timeline.sentences[k]
        sp = spoken[k] if spoken is not None and k < len(spoken) else None

        for chg_idx, c in enumerate(sen.changes):
            line = change_lines.get((k, chg_idx), k + 1)
            raw_line = change_raw.get((k, chg_idx))
            offending = _direction_line(c, sen, raw_line)
            cue_sfx = _cue_suffix(c, sen, raw_line)
            match c:
                case direction.Light(who=who, part=part, value=value, cue=cue):
                    who_id = str(who)
                    part_s = str(part)
                    actor = byid.get(who_id)
                    member = plan.cast.get(who.member)
                    d = drawings.get(who.member)
                    if actor is None or member is None or d is None:
                        continue
                    if sp is not None:
                        t0 = s0 + (sp.starts[cue] if cue is not None and cue < len(sp.starts) else 0.0)
                    else:
                        pts = [p[0] for p in actor.points if p[2] == part_s and abs(p[1] - (s1 + FADE)) < 1e-6]
                        idx = used_points.get((who_id, k, part_s), 0)
                        t0 = pts[idx] if idx < len(pts) else s0
                        used_points[(who_id, k, part_s)] = idx + 1
                    t_show = t0 + FADE
                    t_rep = min(t_show, s1)
                    if presence(actor, t_show) <= 1e-6:
                        why = (
                            f"`{who}.{part_s}` is not on screen at this cue because `{who}` has already exited "
                            f"(`{offending}`): remove `> {who}.exit` or move it after this sentence."
                            if t_show >= actor.leave - EPS
                            else f"`{who}.{part_s}` is not on screen at this cue (`{offending}`): "
                            f"pose `> {who}.{member.poses[0]}` first, then `{offending}`."
                        )
                        faults.append((k, line, t_rep, "lit_hidden_part", f"{who}.{part_s}", why))
                        continue
                    if d.screen is None and _rendered_opacity(actor, t_show, d, part_s) <= 1e-6:
                        cur_pose = _rendered_pose(actor, t_show)
                        faults.append((
                            k,
                            line,
                            t_rep,
                            "lit_hidden_part",
                            f"{who}.{part_s}",
                            _hidden_reason(who, part_s, cur_pose, member, d, offending, cue_sfx),
                        ))
                    if d.screen is None and _in_label(d, part_s):
                        label_name, _, _ = _label_words(actor, t_show, d, text_min=timeline.text_min)
                        if not label_name:
                            extra = (
                                " (a value naming a later chapter's term is withheld until that chapter)"
                                if value
                                else ""
                            )
                            fix_line = f"> {who}.{part_s} (text){cue_sfx}"
                            faults.append((
                                k,
                                line,
                                t_rep,
                                "lit_empty_label",
                                f"{who}.{part_s}",
                                f"`{who}.{part_s}` is a label with no words yet{extra}: write a value in parentheses "
                                f"(`{who}.{part_s} (text)`), give `{who.member}` quoted words in its C line, "
                                f"or write a value on `{who}` first. Replace `{offending}` with `{fix_line}`.",
                            ))
                case direction.Move(who=who, to=to, cue=cue):
                    match to:
                        case direction.Home():
                            pass
                        case direction.Target(host=host, part=part):
                            host_id = str(host)
                            host_actor = byid.get(host_id)
                            member = plan.cast.get(host.member)
                            d = drawings.get(host.member)
                            if host_actor is None:
                                continue
                            if sp is not None:
                                t_show = s0 + (sp.starts[cue] if cue is not None and cue < len(sp.starts) else 0.0)
                            else:
                                mover = byid.get(str(who))
                                ms = [
                                    m.t1 for m in (mover.moves if mover is not None else ())
                                    if m.dock_to is not None and s0 - 1e-6 <= m.t1 <= s1 + 1e-6
                                ]
                                idx = used_moves.get((str(who), k), 0)
                                t_show = ms[idx] if idx < len(ms) else s0
                                used_moves[(str(who), k)] = idx + 1
                            t_rep = min(t_show, s1)
                            target_name = f"{host}.{part}" if part is not None else host_id
                            if presence(host_actor, t_show) <= 1e-6:
                                pose_intro = (
                                    f"pose `> {host}.{member.poses[0]}`"
                                    if member is not None
                                    else f"bring `{host}` on screen"
                                )
                                why = (
                                    f"`{target_name}` is not on screen at this cue because `{host}` has already exited "
                                    f"(`{offending}`): remove `> {host}.exit` or move it after this sentence."
                                    if t_show >= host_actor.leave - EPS
                                    else f"`{target_name}` is not on screen at this cue (`{offending}`): "
                                    f"{pose_intro} first, then `{offending}`."
                                )
                                faults.append((k, line, t_rep, "hidden_target", target_name, why))
                            elif part is not None and member is not None and d is not None and d.screen is None:
                                part_s = str(part)
                                if _rendered_opacity(host_actor, t_show, d, part_s) <= 1e-6:
                                    cur_pose = _rendered_pose(host_actor, t_show)
                                    if _part_opacity(d, cur_pose, part_s) > 1e-6 and part_s in _pieces(host_actor, d):
                                        why = (
                                            f"`{host}.{part_s}` is a piece hidden until it is first pointed at: "
                                            f"point at `{host}.{part_s}` before this cue. "
                                            f"Replace `{offending}` with `> {host}.{part_s}` then `{offending}`."
                                        )
                                    else:
                                        why = _hidden_reason(
                                            host, part_s, cur_pose, member, d, offending, cue_sfx, before_only=True
                                        )
                                    faults.append((k, line, t_rep, "hidden_target", f"{host}.{part_s}", why))
                        case _ as never:
                            assert_never(never)
                case direction.Link(who=who, other=other, cue=cue):
                    who_id, other_id = str(who), str(other)
                    a_who, a_other = byid.get(who_id), byid.get(other_id)
                    link_actor = byid.get(f"{who_id}--{other_id}")
                    if sp is not None:
                        t0 = s0 + (sp.starts[cue] if cue is not None and cue < len(sp.starts) else 0.0)
                    elif link_actor is not None:
                        t0 = link_actor.enter
                    else:
                        t0 = s0
                    t_show = t0 + LINK
                    t_rep = min(t_show, s1)
                    for endpoint, actor in ((who, a_who), (other, a_other)):
                        if actor is not None and presence(actor, t_show) <= 1e-6:
                            ep_id = str(endpoint)
                            ep_member = plan.cast.get(endpoint.member)
                            pose_intro = (
                                f"pose `> {ep_id}.{ep_member.poses[0]}`"
                                if ep_member is not None
                                else f"bring `{ep_id}` on screen"
                            )
                            why = (
                                f"`{ep_id}` is not on screen at this cue because `{ep_id}` has already exited "
                                f"(`{offending}`): remove `> {ep_id}.exit` or move it after this sentence."
                                if t_show >= actor.leave - EPS
                                else f"`{ep_id}` is not on screen at this cue (`{offending}`): "
                                f"{pose_intro} first, then `{offending}`."
                            )
                            faults.append((k, line, t_rep, "hidden_target", ep_id, why))
                case (
                    direction.Pose()
                    | direction.Exit()
                    | direction.Type()
                    | direction.Mark()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                | direction.SceneCue()
                ):
                    pass
                case _ as never:
                    assert_never(never)

    return faults

def check_timeline(
    timeline: Timeline,
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: Sequence[words.Spoken] | None = None,
    *,
    text: str | None = None,
) -> None:
    """Refuse a staged chapter that lights a hidden/absent part, moves or links to a hidden/absent target,
    or lights a label that has no words at that moment."""
    faults: list[story.Refusal] = []
    for _, line, _, kind, _, reason in timeline_faults(timeline, chapter, plan, drawings, spoken, text=text):
        if kind == "lit_hidden_part":
            faults.append(story.Refusal(line, reason, "lit_hidden_part"))
        elif kind == "hidden_target":
            faults.append(story.Refusal(line, reason, "hidden_target"))
        elif kind == "lit_empty_label":
            faults.append(story.Refusal(line, reason, "lit_empty_label"))
        else:
            assert_never(kind)
    if faults:
        faults.sort(key=lambda r: r.line)
        raise story.Refusal.combine(faults)

type _StageTextKind = Literal["label", "value", "part_value", "number", "code"]

type _StageText = tuple[_StageTextKind, str, Box, float]

def _check_48px_layout(tl: Timeline, drawings: dict[str, cast.Drawing]) -> None:
    """In a 48 px film, after pose, docking and camera transforms, every visible stage-set text
    (label, member value, part value, numbered-part number, code line) lies inside the frame and
    apart from other text, or the chapter is refused with `unreadable_text`."""
    n_frames = max(1, round(tl.seconds * FPS))
    times: list[float] = []
    for k_idx, (s0, s1) in enumerate(tl.sentences):
        times.extend((s0 + 0.1, (s0 + s1) / 2, max(s0, s1 - 0.05)))
        if k_idx < len(tl.rests):
            times.append(tl.rests[k_idx][0])
    for a in tl.tracks:
        for s_t, _, _ in a.values:
            times.append(s_t + FADE)
        for s_t, _, _, v in a.points:
            if v:
                times.append(s_t + FADE)
        for m in a.moves:
            times.append(m.t1)
    for ct, _ in tl.camera:
        times.append(ct + CAMERA)
    sample_frames = sorted({min(max(0, round(t * FPS)), n_frames - 1) for t in times if math.isfinite(t)})
    value_font = _value_font(tl.text_min)
    number_font = _number_font(tl.text_min)

    for i in sample_frames:
        t = i / FPS
        seen = scene(tl, t)
        aim = camera(tl, t)
        views: tuple[View, ...] = aim if len(aim) == 2 else (aim,)
        sent_line = next((idx + 1 for idx, (_, e_s) in enumerate(tl.sentences) if t <= e_s + GAP), max(1, len(tl.sentences)))
        moving_now = any(m.t0 - EPS < t < m.t1 - EPS for tr_a in tl.tracks for m in tr_a.moves)
        for j, (cx, cy, z) in enumerate(views):
            tall = HEIGHT / len(views)
            sight: Box = (cx - WIDTH / (2 * z), cy - tall / (2 * z), WIDTH / z, tall / z)
            whole_stage = len(views) == 1 and abs(z - 1.0) <= 1e-4
            here = [e for e in seen if len(views) == 1 or _overlaps(e[1], sight)]
            taken: list[Box] = []
            items: list[_StageText] = []
            vis_members: list[tuple[Actor, Box, direction.Target | None]] = []

            def add_text(
                kind: _StageTextKind,
                owner: str,
                actor_box: Box,
                sb: Box,
                f_stage: float,
            ) -> None:
                slack = 2.0
                if (
                    sb[0] < -slack
                    or sb[1] < -slack
                    or sb[0] + sb[2] > WIDTH + slack
                    or sb[1] + sb[3] > HEIGHT + slack
                ):
                    if kind in ("value", "part_value"):
                        msg = f"The value on `{owner}` cannot fit in the frame at {tl.text_min} px: shorten the value or remove it."
                    elif kind == "number":
                        msg = f"The number on `{owner}` cannot fit in the frame at {tl.text_min} px: remove numbered parts or put fewer members on screen at once."
                    elif kind == "code":
                        msg = f"Code block `{owner}` cannot fit in the frame at {tl.text_min} px: remove lines or shorten lines."
                    else:
                        msg = f"The label on `{owner}` cannot fit in the frame at {tl.text_min} px: use shorter words or put fewer members on screen at once."
                    raise story.Refusal(sent_line, msg, "unreadable_text")
                if whole_stage or _overlaps(sb, sight):
                    if f_stage * z < TEXT_MIN - 0.5:
                        raise story.Refusal(
                            sent_line,
                            f"Text on `{owner}` would be {f_stage * z:.0f} px (below the {TEXT_MIN} px floor): "
                            f"put fewer members on screen at once or use shorter words.",
                            "unreadable_text",
                        )
                    vb: Box = (
                        WIDTH / 2 + (sb[0] - cx) * z,
                        j * tall + tall / 2 + (sb[1] - cy) * z,
                        sb[2] * z,
                        sb[3] * z,
                    )
                    items.append((kind, owner, vb, f_stage * z))

            for a, box, op in here:
                if op <= 0.05:
                    continue
                if a.kind != "link":
                    vis_members.append((a, box, _docked_to(a, t)))
                if a.kind == "code":
                    rows = _code_rows(a.lines, a.code_cols)
                    fs = box[3] / (len(rows) * CODE_LINE + 2 * CODE_PAD)
                    lh, (x, y), pad = fs * CODE_LINE, box[:2], CODE_PAD * fs
                    for v_idx, row in enumerate(rows):
                        frames_of = a.typed[row.line]
                        n_ch = bisect.bisect_right(frames_of, i)
                        seg_n = max(0, min(n_ch, row.end) - row.start)
                        if seg_n or (row.first and n_ch > 0):
                            base = y + pad + v_idx * lh + lh * 0.7
                            lw = (CODE_GUTTER + row.indent + seg_n) * MONO * fs
                            add_text("code", a.id, box, (x + pad, base - 0.72 * fs, lw, 0.8 * fs), fs)
                    continue
                if a.kind != "drawing":
                    continue
                d = drawings.get(a.member)
                if d is None or d.screen is not None:
                    continue
                k = box[2] / d.box[2]
                rise = RISE * (1.0 - ease((t - a.enter) / ENTER))
                sh = shifts(a, t, d)
                point = next(((p, _window(t, s, e)) for s, e, p, _ in a.points if s - FADE < t < e + FADE), None)
                rest = op * (1.0 - (1.0 - _pointed(tl.look)) * point[1]) if point else op

                label_sboxes: list[Box] = []
                if d.label is not None:
                    chain_p: list[str] = []
                    cur = d.label[0]
                    while cur:
                        chain_p.append(cur)
                        cur = d.nesting.get(cur, "")
                    chain_p.reverse()
                    m: _Affine = (k, 0.0, 0.0, k, box[0] - d.box[0] * k, box[1] + rise - d.box[1] * k)
                    part_op = 1.0
                    for pid in chain_p:
                        s_part = sh.get(pid, cast.Shift())
                        m = _mul_affine(m, _shift_matrix(s_part, d.pivots[pid]))
                        part_op *= max(0.0, s_part.opacity)
                    lw_name, lw_val, lw_u = _label_words(a, t, d, text_min=tl.text_min)
                    if lw_name and op * part_op > 0.05:
                        scale_m = math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
                        for lbox, lf in _label_local_boxes(d.label, lw_name, lw_val, lw_u):
                            sb_lbl = _transform_box(m, lbox)
                            label_sboxes.append(sb_lbl)
                            add_text("label", a.id, box, sb_lbl, lf * scale_m)

                outside_pls: list[_BoxedPlacement] = []
                for pl in _part_value_placements(a, t, d, box, tl.text_min, sh):
                    part, ptext, pu_in = pl.part, pl.text, pl.u
                    pu = max((_window(t, s, e) for s, e, p, _ in a.points if p == part and s - FADE < t < e + FADE), default=0.0)
                    o = rest if "strong" in tl.look.ways and point and pu <= 0 else op
                    if pl.unfit:
                        part_op_u = 1.0
                        cur_u = part
                        while cur_u:
                            part_op_u *= max(0.0, sh.get(cur_u, cast.Shift()).opacity)
                            cur_u = d.nesting.get(cur_u, "")
                        if op * part_op_u * pu_in > 0.05:
                            raise story.Refusal(
                                sent_line,
                                f"The value `{ptext}` on `{a.id}.{part}` cannot fit inside its box at {tl.text_min} px: "
                                f"shorten the value (write the working one step at a time, each step short enough for the cell).",
                                "unreadable_text",
                            )
                        continue
                    if pl.inside and pl.box is not None:
                        chain_pv: list[str] = []
                        cur_pv = part
                        while cur_pv:
                            chain_pv.append(cur_pv)
                            cur_pv = d.nesting.get(cur_pv, "")
                        chain_pv.reverse()
                        m_pv: _Affine = (k, 0.0, 0.0, k, box[0] - d.box[0] * k, box[1] + rise - d.box[1] * k)
                        part_op_pv = 1.0
                        for pid_pv in chain_pv:
                            s_pv = sh.get(pid_pv, cast.Shift())
                            m_pv = _mul_affine(m_pv, _shift_matrix(s_pv, d.pivots[pid_pv]))
                            part_op_pv *= max(0.0, s_pv.opacity)
                        if o * part_op_pv * pu_in > 0.05:
                            bx_p, by_p, bw_p, bh_p = pl.box.box
                            f_pv = pl.font_local
                            tw_pv = len(ptext) * cast.MONO * f_pv
                            lbox_pv: Box = (
                                bx_p + bw_p / 2.0 - tw_pv / 2.0,
                                by_p + bh_p / 2.0 + 0.36 * f_pv - 0.72 * f_pv,
                                tw_pv,
                                0.8 * f_pv,
                            )
                            scale_pv = math.sqrt(abs(m_pv[0] * m_pv[3] - m_pv[1] * m_pv[2]))
                            add_text("part_value", f"{a.id}.{part}", box, _transform_box(m_pv, lbox_pv), f_pv * scale_pv)
                        continue
                    outside_pls.append(pl)

                if outside_pls:
                    pill_map_chk = _part_pill_boxes(
                        d, [(pl.part, pl.text) for pl in outside_pls], k, taken, box=box,
                        label_screen_boxes=label_sboxes, value_font=value_font,
                        number_font=number_font, text_min=tl.text_min,
                    )
                    for pl in outside_pls:
                        part, ptext, pu_in = pl.part, pl.text, pl.u
                        pu = max((_window(t, s, e) for s, e, p, _ in a.points if p == part and s - FADE < t < e + FADE), default=0.0)
                        o = rest if "strong" in tl.look.ways and point and pu <= 0 else op
                        sx, sy, sw, sh_b = pill_map_chk[part]
                        taken.append((box[0] + (sx - d.box[0]) * k, box[1] + (sy - d.box[1]) * k, sw * k, sh_b * k))
                        pcx = box[0] + (sx + sw / 2 - d.box[0]) * k
                        pcy = box[1] + (sy - d.box[1]) * k
                        if o * pu_in > 0.05:
                            ph = value_font * 1.5
                            tw = len(ptext) * MONO * value_font
                            ty = pcy + ph * 0.68
                            add_text("part_value", f"{a.id}.{part}", box, (pcx - tw / 2, ty - 0.72 * value_font, tw, 0.8 * value_font), float(value_font))

                for p in _shown_numbered_parts(d, k, tl.text_min):
                    nx_p, ny_p, nw_p, nh_p = _extent(d, p)
                    lit = point is not None and (point[0] == p or bool(tl.look.ways) and any(
                        q == p and s - FADE < t < e + FADE for s, e, q, _ in a.points))
                    o = rest if "strong" in tl.look.ways and point and not lit else op
                    if o > 0.05:
                        num_m = re.search(r"\d+$", p)
                        assert num_m is not None
                        tx = box[0] + (nx_p - d.box[0] + nw_p / 2) * k
                        ty = box[1] + (d.box[3] - cast.PAD) * k + number_font
                        tw = len(num_m[0]) * MONO * number_font
                        add_text("number", f"{a.id}.{p}", box, (tx - tw / 2, ty - 0.72 * number_font, tw, 0.8 * number_font), float(number_font))

                for s_t, e_t, vtext in () if d.label else a.values:
                    if s_t - FADE < t < e_t + FADE:
                        w_op = op * _window(t, s_t, e_t)
                        if w_op > 0.05:
                            ph = value_font * 1.5
                            tw = len(vtext) * MONO * value_font
                            tx = box[0] + box[2] / 2
                            ty = box[1] + box[3] + 14 + ph * 0.68
                            add_text("value", a.id, box, (tx - tw / 2, ty - 0.72 * value_font, tw, 0.8 * value_font), float(value_font))

            for idx_a, (ka, oa, ba, _) in enumerate(items):
                for kb, ob, bb, _ in items[idx_a + 1:]:
                    if (
                        ba[0] + 1.0 < bb[0] + bb[2]
                        and bb[0] + 1.0 < ba[0] + ba[2]
                        and ba[1] + 1.0 < bb[1] + bb[3]
                        and bb[1] + 1.0 < ba[1] + ba[3]
                    ):
                        if ka == "number" and kb == "number":
                            msg = (
                                f"The numbers on `{oa}` and `{ob}` overlap at {tl.text_min} px: "
                                f"remove numbered parts or give their numbers separate places."
                            )
                        elif ka == "part_value" and kb == "part_value":
                            target = ob if bb[2] >= ba[2] else oa
                            msg = (
                                f"Text on `{oa}` and `{ob}` overlap at {tl.text_min} px: "
                                f"shorten the value on `{target}` or write it to a separate member."
                            )
                        else:
                            msg = (
                                f"Text on `{oa}` and `{ob}` overlap at {tl.text_min} px: "
                                f"put fewer members on screen at once, use shorter words, or remove one of the values."
                            )
                        raise story.Refusal(sent_line, msg, "unreadable_text")

            if not moving_now and vis_members:
                dock_parent: dict[str, str] = {
                    ma.id: str(dt.host) for ma, _, dt in vis_members if dt is not None
                }

                def _is_ancestor(child_id: str, maybe_anc: str) -> bool:
                    cur_id = dock_parent.get(child_id)
                    hops = 0
                    while cur_id is not None and hops < 16:
                        if cur_id == maybe_anc:
                            return True
                        cur_id = dock_parent.get(cur_id)
                        hops += 1
                    return False

                def _is_touch_guest(a_id: str) -> bool:
                    p_id = dock_parent.get(a_id)
                    return p_id is not None and p_id in dock_parent

                for idx_m, (ma, ba_m, dta) in enumerate(vis_members):
                    for mb, bb_m, dtb in vis_members[idx_m + 1:]:
                        if dta is None and dtb is None:
                            continue
                        if _is_touch_guest(ma.id) or _is_touch_guest(mb.id):
                            continue
                        if _is_ancestor(ma.id, mb.id) or _is_ancestor(mb.id, ma.id):
                            continue
                        if (
                            ba_m[0] + 1.0 < bb_m[0] + bb_m[2]
                            and bb_m[0] + 1.0 < ba_m[0] + ba_m[2]
                            and ba_m[1] + 1.0 < bb_m[1] + bb_m[3]
                            and bb_m[1] + 1.0 < ba_m[1] + ba_m[3]
                        ):
                            guest_a, guest_dt, blocker = (ma, dta, mb) if dta is not None else (mb, dtb, ma)
                            assert guest_dt is not None
                            raise story.Refusal(
                                sent_line,
                                f"`{guest_a.id}` resting on `{guest_dt}` overlaps `{blocker.id}`: "
                                f"make `{blocker.id}` leave with `> {blocker.id}.exit` first.",
                                "unreadable_text",
                            )

                vis_view: list[tuple[Actor, Box, direction.Target | None]] = [
                    (
                        ma,
                        (
                            WIDTH / 2 + (mb_s[0] - cx) * z,
                            j * tall + tall / 2 + (mb_s[1] - cy) * z,
                            mb_s[2] * z,
                            mb_s[3] * z,
                        ),
                        dt,
                    )
                    for ma, mb_s, dt in vis_members
                ]
                for _, owner_t, tb_v, _ in items:
                    owner_id = owner_t.split(".", 1)[0]
                    owner_is_guest = owner_id in dock_parent and not _is_touch_guest(owner_id)
                    for ma, mb_v, dt_m in vis_view:
                        if ma.id == owner_id:
                            continue
                        if _is_touch_guest(ma.id):
                            continue
                        if not owner_is_guest and dt_m is None:
                            continue
                        if _is_ancestor(owner_id, ma.id) or _is_ancestor(ma.id, owner_id):
                            continue
                        if (
                            tb_v[0] + 1.0 < mb_v[0] + mb_v[2]
                            and mb_v[0] + 1.0 < tb_v[0] + tb_v[2]
                            and tb_v[1] + 1.0 < mb_v[1] + mb_v[3]
                            and mb_v[1] + 1.0 < tb_v[1] + tb_v[3]
                        ):
                            if owner_is_guest:
                                g_id, b_id = owner_id, ma.id
                            else:
                                g_id, b_id = ma.id, owner_id
                            raise story.Refusal(
                                sent_line,
                                f"`{g_id}` resting on `{dock_parent.get(g_id, '')}` overlaps text of `{b_id}`: "
                                f"make `{b_id}` leave with `> {b_id}.exit` first.",
                                "unreadable_text",
                            )

def direction_landing(
    c: direction.Direction,
    t0: float,
    t1: float,
    *,
    typed_done: float | None = None,
    val_wait: float | None = None,
    sent_end: float | None = None,
) -> float | None:
    """Landing time in seconds for a stage direction, shared by staging and QC cue framing.

    Returns None for `Hold` and diagram directions (which `pictures/figure.py` times).
    """
    done: float
    match c:
        case direction.Pose():
            done = t1 + POSE
        case direction.Light():
            done = t1 + FADE
        case direction.Move():
            done = t1
        case direction.Link():
            done = t1 + LINK
        case direction.Exit():
            done = t0 + EXIT
        case direction.Type():
            done = typed_done if typed_done is not None else t1 + POSE
        case direction.Mark():
            done = t1 + FADE
        case direction.Hold():
            return None
        case (
            direction.Show()
            | direction.Hide()
            | direction.Dim()
            | direction.LightInDiagram()
            | direction.Draw()
            | direction.MoveInDiagram()
            | direction.Tint()
            | direction.Write()
                | direction.SceneCue()
        ):
            return None
        case _ as never:
            assert_never(never)
    if val_wait is not None and (sent_end is None or val_wait <= sent_end):
        done = max(done, val_wait + max(FADE, TYPE_FIELD))
    return done

def _stage_base(
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: list[words.Spoken],
    look: cast.Look,
    film: Sequence[direction.Direction] = (),
    *,
    text_min: int = TEXT_MIN,
    allow_shortfall: bool = False,
) -> Timeline:
    """`film`: the changes of every chapter, where the caller has them all, so windows are laid out once."""
    if len(spoken) != len(chapter.sentences):
        raise ValueError(f"stage: {len(chapter.sentences)} sentences but {len(spoken)} spoken")
    spans, beat_out, seconds = _times(chapter, spoken)
    order, beats = _beats(chapter)
    changes: list[tuple[int, direction.Direction]] = [(k, c) for k, s in enumerate(chapter.sentences) for c in s.changes]
    _grow([c for _, c in changes] + list(film), plan, drawings)

    # When each change begins and lands, and when each actor arrives, leaves, and stops being at home.
    onset: dict[int, tuple[float, float]] = {}
    enter: dict[str, float] = {}
    first_move: dict[str, tuple[int, direction.Target | direction.Home, float]] = {}
    instances: dict[str, direction.InstanceName] = {}
    for k, c in changes:
        t = spans[k][0] + (spoken[k].starts[c.cue] if c.cue is not None else 0.0)
        match c:
            case direction.Move(who=who, to=to):
                t0 = min(max(t - MOVE, spans[k][0] - LEAD), t - MOVE_MIN)
                first_move.setdefault(str(who), (k, to, t0))
            case (
                direction.Pose()
                | direction.Light()
                | direction.Link()
                | direction.Exit()
                | direction.Type()
                | direction.Mark()
                | direction.Hold()
                | direction.Show()
                | direction.Hide()
                | direction.Dim()
                | direction.LightInDiagram()
                | direction.Draw()
                | direction.MoveInDiagram()
                | direction.Tint()
                | direction.Write()
                | direction.SceneCue()
            ):
                t0 = t
            case _ as never:
                assert_never(never)
        onset[id(c)] = (t0, t)  # a move arrives on its word, so it sets off earlier
        for inst in _named_instances(c):
            a = str(inst)
            instances.setdefault(a, inst)
            enter[a] = min(enter.get(a, math.inf), t0 - ENTER)  # there before anything lands in it
    # Who rests where, in order of arrival, and the least size each member is shown at. A member going to a
    # part of something that itself rests in another touches it instead (a finger on a card in a slot).
    # One going to a part of its own kind that rests somewhere joins it there, after it: a chain.
    seats: dict[direction.Target, list[str]] = {}
    touch: set[tuple[str, direction.Target]] = set()
    at: dict[str, direction.Target | None] = {}
    came: dict[tuple[str, direction.Target], float] = {}
    chain: dict[int, direction.Target] = {}
    valued: set[str] = set()  # who shows a value under it
    for _, c in changes:
        match c:
            case direction.Move(who=who, to=to):
                who_id = str(who)
                match to:
                    case direction.Home():
                        at[who_id] = None
                    case direction.Target(host=host) as to_dock:
                        target_id = str(host)
                        host_dock = at.get(target_id)
                        if host_dock is not None and host.member == who.member:
                            chain[id(c)] = host_dock
                        dock = chain.get(id(c), to_dock)
                        if host_dock is not None and id(c) not in chain:
                            touch.add((who_id, to_dock))
                        elif who_id not in seats.setdefault(dock, []):
                            seats[dock].append(who_id)
                            came[who_id, dock] = onset[id(c)][0]
                        at[who_id] = dock
                    case _ as never:
                        assert_never(never)
            case direction.Pose(who=who, value=value):
                if value:
                    valued.add(str(who))
            case (
                direction.Light()
                | direction.Link()
                | direction.Exit()
                | direction.Type()
                | direction.Mark()
                | direction.Hold()
                | direction.Show()
                | direction.Hide()
                | direction.Dim()
                | direction.LightInDiagram()
                | direction.Draw()
                | direction.MoveInDiagram()
                | direction.Tint()
                | direction.Write()
                | direction.SceneCue()
            ):
                pass
            case _ as never:
                assert_never(never)
    # Old bug kept on purpose: base filtered `"--" not in a`, leaving `tag:a--b` out of drawn and actors.
    drawn = [
        a for a in order
        if "--" not in (instances[a].name or "")
        and instances[a].member not in plan.code
    ]

    def said(a: str, until: float = math.inf) -> dict[str, str]:
        """The words sentences put on a member's parts by `until`, the longest each part is given."""
        d = drawings[instances[a].member]
        out: dict[str, str] = {}
        if d.screen is not None:  # a screen's values are typed into its own fields
            return out
        for _, c in changes:
            match c:
                case direction.Light(who=who, part=part, value=value):
                    if str(who) == a and value and not _in_label_value(d, str(part), text_min) and onset[id(c)][0] < until:
                        out[str(part)] = max(out.get(str(part), ""), _thin(value), key=len)
                case (
                    direction.Pose()
                    | direction.Move()
                    | direction.Link()
                    | direction.Exit()
                    | direction.Type()
                    | direction.Mark()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                | direction.SceneCue()
                ):
                    pass
                case _ as never:
                    assert_never(never)
        return out

    # Never under an icon, its label's words at text_min, and its parts' words apart wherever it goes
    value_font = _value_font(text_min)
    number_font = _number_font(text_min)
    word_need: dict[str, float] = {
        a: (
            0.0
            if drawings[instances[a].member].screen is not None
            else _legible(
                drawings[instances[a].member],
                instances[a],
                changes,
                story.standing_name(plan.cast[instances[a].member]),
                text_min=text_min,
            )
        )
        for a in drawn
    }
    need: dict[str, float] = {
        a: max(
            DOCK_MIN,
            word_need[a],
            _least(drawings[instances[a].member], {}, said(a), value_font=value_font, text_min=text_min) if said(a) else 0.0,
        )
        for a in drawn
    }

    def guest(a: str) -> tuple[float, float]:
        d = drawings[instances[a].member]
        return (max(DOCK_MIN, need[a]), d.box[3] / d.box[2])

    def host_needs(until: float, *, skip_numbered_values: bool = False) -> dict[str, float]:
        """Each host's least width so its resting guests (at text_min) and its parts' words sit apart."""
        out: dict[str, float] = {}
        for a in drawn:
            d, part_words = drawings[instances[a].member], said(a, until)
            chapter_words = said(a) if text_min > TEXT_MIN else None
            if skip_numbered_values and text_min > TEXT_MIN:
                numbered_d = _numbered_parts(d)
                row_d = {p for r in _numbered_rows(d) for p in r}
                part_words = {
                    p: v for p, v in part_words.items()
                    if p not in numbered_d and p not in row_d and _tip_anchor(d, p) is None
                }
            seated: dict[str, list[_SeatedGuest]] = {
                str(dock.part) if dock.part is not None else "": [
                    (g, *guest(g), drawings[instances[g].member], said(g, until))
                    for g in gs if came[g, dock] < until
                ]
                for dock, gs in seats.items() if str(dock.host) == a
            }
            if any(seated.values()) or part_words:
                out[a] = _least(
                    d,
                    {p: g for p, g in seated.items() if g},
                    part_words,
                    value_font=value_font,
                    text_min=text_min,
                    chapter_said=chapter_words,
                )
        return out

    def needs(until: float, focus: set[str]) -> dict[str, float]:
        """Each member's least width while a layout lasts: its own words, and, for a host, what has come to
        rest in it by then and its parts' words, all apart. Growing the host is the first way to make room.
        A screen is read at SCREEN_TYPE while the sentences are about it; the other screen waits small."""
        out = dict(need)
        for a in drawn:
            _, _, bw, bh = drawings[instances[a].member].box
            out[a] = max(out[a], MEMBER_MIN * bw / max(bw, bh))
        for a in focus & set(drawn):
            if (d := drawings[instances[a].member]).screen is not None:
                out[a] = SCREEN_SCALE * d.box[2]
        for a, hneed in host_needs(until).items():
            out[a] = max(out[a], hneed)
        return out

    def rest(who: str, dock: direction.Target, hp: PosePoint) -> PosePoint:
        """Where a member rests in a part of a host whose centre and width are hp: its seat there, or touching it."""
        part = str(dock.part) if dock.part is not None else ""
        d, md = drawings[dock.host.member], drawings[instances[who].member]
        k = hp[2] / d.box[2]
        x0, y0 = hp[0] - hp[2] / 2, hp[1] - d.box[3] * k / 2
        if (who, dock) in touch:
            return _touch(d, part, md, plan.cast[instances[who].member].parts[0], x0, y0, k, guest(who)[0])
        bx, by, bw, bh = _seats(d, part, [guest(g) for g in seats[dock]], k)[seats[dock].index(who)]
        return _framed(x0 + (bx + bw / 2 - d.box[0]) * k, y0 + (by + bh / 2 - d.box[1]) * k, bw * k, bh / bw)

    leave = {a: min(max(beat_out[b] for b in beats[a]), seconds + EXIT) for a in order}
    comes_home: set[tuple[str, int]] = set()
    ever_home: set[str] = set()
    docks: set[int] = set()
    move_end: dict[int, float] = {}
    for k, c in changes:
        match c:
            case direction.Exit(who=who):
                leave[str(who)] = onset[id(c)][0] + EXIT
            case direction.Move(who=who, to=to):
                move_end[k] = max(move_end.get(k, -math.inf), onset[id(c)][1])
                match to:
                    case direction.Home():
                        who_id = str(who)
                        comes_home.add((who_id, chapter.sentences[k].beat))
                        ever_home.add(who_id)
                    case direction.Target(part=part):
                        if part is not None:
                            docks.add(k)
                    case _ as never:
                        assert_never(never)
            case (
                direction.Pose()
                | direction.Light()
                | direction.Link()
                | direction.Type()
                | direction.Mark()
                | direction.Hold()
                | direction.Show()
                | direction.Hide()
                | direction.Dim()
                | direction.LightInDiagram()
                | direction.Draw()
                | direction.MoveInDiagram()
                | direction.Tint()
                | direction.Write()
                | direction.SceneCue()
            ):
                pass
            case _ as never:
                assert_never(never)
    for a in order:  # a window comes in the pause before the sentence that first names it, as room is made for it
        k = next(k for k, s in enumerate(chapter.sentences) for c in s.changes if a in _named(c))
        if a in plan.screens and k and chapter.sentences[k - 1].beat == chapter.sentences[k].beat:
            enter[a] = min(enter[a], spans[k][0] - GAP + 0.05 + ENTER / 2)
    # Never an empty screen under speech: when a sentence starts on an empty stage, the first member it
    # names is already there as its first word is said; its change still lands on its own word.
    for k, sen in enumerate(chapter.sentences):
        t, named = spans[k][0], [a for c in sen.changes for a in _named(c)]
        if named and not any(enter[a] + ENTER <= t < leave[a] for a in order):
            enter[named[0]] = min(enter[named[0]], t - ENTER)
    actors = [a for a in order if "--" not in (instances[a].name or "")]
    home_time = {a: (enter[a], first_move[a][2] if a in first_move else leave[a]) for a in actors}
    first_said: dict[str, int] = {}
    for k, c in changes:
        for a in _named(c):
            first_said.setdefault(a, k)
    first_beat = {a: chapter.sentences[first_said[a]].beat for a in actors}  # its own, not its host's
    # For stills: when each sentence first changes anything (its changes, its newcomers, the room made for it,
    # its light), and when all its own changes have landed.
    begun, landed, started = [math.inf] * len(spans), [a for a, _ in spans], [a for a, _ in spans]
    last_change: list[tuple[float, str]] = [(0.0, "")] * len(spans)  # (when, what): the sentence's own change that lands last
    cues_by_sent: list[list[float]] = [[] for _ in spans]
    for k, c in changes:
        begun[k] = min(begun[k], onset[id(c)][0])
        started[k] = max(started[k], onset[id(c)][0])
    for a in actors:
        begun[first_said[a]] = min(begun[first_said[a]], enter[a])
    waits: dict[str, direction.Target] = {}
    for a, (k, target_to, _) in first_move.items():
        match target_to:
            case direction.Target(part=part) as target_dock:
                if (
                    part is not None
                    and a not in plan.code
                    and plan.cast[instances[a].member].size != "wide"
                    and chapter.sentences[k].beat == first_beat[a]
                    and a not in ever_home
                ):
                    waits[a] = target_dock
            case direction.Home():
                pass
            case _ as never:
                assert_never(never)

    # A term's word is written no earlier than the sentence that introduces it: a value holding one waits.
    said_at = {t.lower(): math.inf for h in plan.heads if h.n > chapter.n for t in h.terms}
    for k, sen in enumerate(chapter.sentences):
        for term in sen.introduces:
            said_at.setdefault(term.lower(), spans[k][0])

    def wait(text: str, t: float) -> float:
        return max([t] + [said_at.get(w, said_at.get(w[:-1], -1.0)) for w in re.findall(r"[\w'-]+", text.lower())])

    # Places are solved for each beat from who is on stage in it, and kept through the beat. In the
    # reset after a beat's rest, a member that stays glides to its new place, and what rests in it goes along.
    homes: dict[str, Box] = {}
    first_home: dict[str, Box] = {}
    pos: dict[str, tuple[float, float, float, direction.Target | None]] = {}
    tr: dict[str, _Track] = {a: _Track() for a in actors}
    lights: dict[str, list[tuple[float, float]]] = {a: [] for a in actors}
    links: dict[str, tuple[float, float, tuple[str, str]]] = {}
    keys: list[float] = []
    away: dict[str, list[tuple[float, float]]] = {a: [] for a in actors}

    def carry(a: str, old: PosePoint, new: PosePoint, t0: float, t1: float) -> None:
        """What rests in a member goes along when it moves, and what rests in that."""
        for o, q in list(pos.items()):
            q_dock = q[3]
            if q_dock is not None and str(q_dock.host) == a:
                nq = rest(o, q_dock, new)
                tr[o].moves.append(Move(t0, t1, (q[0], q[1], q[2]), nq, str(q_dock), q_dock))
                pos[o] = (nq[0], nq[1], nq[2], q_dock)
                carry(o, (q[0], q[1], q[2]), nq, t0, t1)

    beat_named_map: dict[int, set[str]] = {
        b_idx: {a for sen in chapter.sentences if sen.beat == b_idx for chg in sen.changes for a in _named(chg)}
        for b_idx in range(len(chapter.beats))
    }
    code_wrap: dict[str, int | None] = {}
    if text_min > TEXT_MIN and any(a in plan.code for a in actors):
        beat_here_list: list[list[str]] = []
        for b_idx in range(len(chapter.beats)):
            b_s = min((spans[k][0] for k, sen in enumerate(chapter.sentences) if sen.beat == b_idx), default=0.0)
            b_e = beat_out[b_idx]
            beat_here_list.append([
                a for a in actors
                if enter[a] < b_e and leave[a] > b_s and chapter.sentences[first_said[a]].beat <= b_idx
            ])
        for a in actors:
            if a in plan.code:
                a_beats = [bh for bh in beat_here_list if a in bh]
                shares_beat = any(any(o not in plan.code for o in bh) for bh in a_beats)
                max_codes = max((sum(1 for o in bh if o in plan.code) for bh in a_beats), default=1)
                code_wrap[a] = _choose_code_cols(
                    plan.code[a], shares_beat=shares_beat, max_codes=max_codes, text_min=text_min,
                )

    def _guests_of(host_id: str) -> set[str]:
        found: set[str] = set()
        stack = [host_id]
        while stack:
            cur = stack.pop()
            for o, q in pos.items():
                if q[3] is not None and str(q[3].host) == cur and o not in found:
                    found.add(o)
                    stack.append(o)
        return found

    def _mark_away(a: str, t_start: float, t_end: float) -> None:
        if away[a] and t_start <= away[a][-1][1]:
            away[a][-1] = (away[a][-1][0], max(away[a][-1][1], t_end))
        else:
            away[a].append((t_start, t_end))

    def _is_away(a: str, start_t: float, until_t: float) -> bool:
        return any(at0 <= start_t + EPS and until_t <= at1 + EPS for at0, at1 in away[a])

    def _is_away_at(a: str, t_at: float) -> bool:
        return any(at0 <= t_at + EPS and t_at < at1 - EPS for at0, at1 in away[a])

    def _pos_to_box(a: str, p: PosePoint) -> Box:
        if a in plan.code:
            hb = homes[a]
            h = hb[3] * (p[2] / hb[2]) if hb[2] > 0.0 else hb[3]
            return (p[0] - p[2] / 2.0, p[1] - h / 2.0, p[2], h)
        d_a = drawings[instances[a].member]
        h = p[2] * d_a.box[3] / d_a.box[2]
        return (p[0] - p[2] / 2.0, p[1] - h / 2.0, p[2], h)

    def _beat_values(a: str, b_idx: int, until_t: float = math.inf) -> list[str]:
        vals: list[str] = []
        for k_s, chg in changes:
            if chapter.sentences[k_s].beat != b_idx:
                continue
            if onset[id(chg)][0] >= until_t - EPS:
                continue
            match chg:
                case direction.Pose(who=who, value=val_s):
                    if str(who) == a and val_s:
                        vals.append(_thin(val_s))
                case (
                    direction.Light()
                    | direction.Move()
                    | direction.Link()
                    | direction.Exit()
                    | direction.Type()
                    | direction.Mark()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                | direction.SceneCue()
                ):
                    pass
                case _ as never:
                    assert_never(never)
        return vals

    def _guest_snap_until(guest_ids: set[str], b_idx: int, t_at: float, default_until: float) -> float:
        """End of the resting interval starting at `t_at`: the next Move of any guest in `guest_ids`
        within beat `b_idx` that finishes after `t_at`, or `default_until`."""
        end_t = default_until
        for k_s, chg in changes:
            if chapter.sentences[k_s].beat != b_idx:
                continue
            match chg:
                case direction.Move(who=who):
                    if str(who) not in guest_ids:
                        continue
                    mv_t0, mv_t1 = onset[id(chg)]
                    if mv_t1 > t_at + EPS:
                        end_t = min(end_t, max(t_at + EPS, mv_t0))
                case (
                    direction.Pose()
                    | direction.Light()
                    | direction.Link()
                    | direction.Exit()
                    | direction.Type()
                    | direction.Mark()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                | direction.SceneCue()
                ):
                    pass
                case _ as never:
                    assert_never(never)
        return end_t

    def _extra_vroom_for(until_t: float) -> dict[str, float]:
        out_v: dict[str, float] = {}
        for a in drawn:
            d_a = drawings[instances[a].member]
            if d_a.screen is not None:
                continue
            k_est = max(MEMBER_MIN, need.get(a, 0.0)) / d_a.box[2]
            ov = 0.0
            taken_est: list[Box] = []
            outside_est: list[tuple[str, str]] = []
            forced_est = _row_outside_parts(
                d_a, list(said(a).items()), k_est, text_min, number_font,
            )
            for part_p, ptext in said(a, until_t).items():
                if not ptext or part_p not in d_a.parts:
                    continue
                _, inside_p, _, _, unfit_p, _ = _fit_part_box_full(
                    d_a, part_p, ptext, k_est, 1.0, text_min,
                    number_font=number_font, forced_outside=forced_est,
                )
                if inside_p or unfit_p:
                    continue
                outside_est.append((part_p, ptext))
            pill_map_est = _part_pill_boxes(
                d_a, outside_est, k_est, taken_est, box=None,
                value_font=value_font, number_font=number_font, text_min=text_min,
            )
            for part_p, _ in outside_est:
                sx, sy, sw, sh = pill_map_est[part_p]
                taken_est.append((sx, sy, sw, sh))
                bot_ov = (sy + sh - (d_a.box[1] + d_a.box[3])) * k_est
                if bot_ov > 0.0:
                    ov = max(ov, bot_ov + 6.0)
            if _shown_numbered_parts(d_a, k_est, text_min):
                num_ov = number_font * 1.1 - cast.PAD * k_est
                if num_ov > 0.0:
                    ov = max(ov, num_ov + 4.0)
            if ov > 0.0:
                out_v[a] = ov
        return out_v

    def _active_guests_on(host_id: str, t_at: float) -> list[tuple[str, direction.Target]]:
        found: list[tuple[float, int, str, direction.Target]] = []
        for idx_a, o in enumerate(actors):
            q = pos.get(o)
            if q is None or q[3] is None:
                continue
            if str(q[3].host) != host_id or (o, q[3]) in touch:
                continue
            if leave[o] <= t_at + EPS or _is_away_at(o, t_at):
                continue
            found.append((came.get((o, q[3]), float(idx_a)), idx_a, o, q[3]))
        found.sort(key=lambda item: (item[0], item[1]))
        return [(o, dk) for _, _, o, dk in found]

    def _place_host_guests_48(
        host_id: str,
        host_box: Box,
        guests_list: Sequence[tuple[str, direction.Target]],
        boxes_map: dict[str, Box],
        b_idx: int,
        t_at: float,
        until_t: float,
        *,
        allow_sf: bool,
    ) -> tuple[
        dict[str, PosePoint] | None,
        list[tuple[str, int]],
        _GuestError | None,
    ]:
        """Place resting guests on `host_id` under the 48 px guest rule: centred on host part,
        then moved over host box away from non-host overlaps, then scaled down (never under 34 px),
        else return `(None, [], (guest_id, dest_str, blocker_name, size_px, tried_to_min))`.
        A guest may always overlap its own host and is never refused for that."""
        if not guests_list:
            return {}, [], None
        host_d = drawings[instances[host_id].member]
        guest_ids = {g for g, _ in guests_list}
        snap_until = _guest_snap_until(guest_ids, b_idx, t_at, until_t)

        hard_obstacles: list[tuple[str, Box]] = []
        for o, ob in boxes_map.items():
            if o == host_id or o in guest_ids:
                continue
            q_o = pos.get(o)
            if q_o is not None and q_o[3] is not None and (o, q_o[3]) in touch and str(q_o[3].host) in (guest_ids | {host_id}):
                continue
            if leave[o] <= t_at + EPS or _is_away_at(o, t_at):
                continue
            hard_obstacles.append((o, ob))
            if o in drawn:
                od = drawings[instances[o].member]
                if od.screen is None:
                    o_forced = _row_outside_parts(
                        od, list(said(o).items()), ob[2] / od.box[2] if od.box[2] > 0.0 else 0.0,
                        text_min, number_font, box=ob,
                    )
                    for tb in _member_pill_boxes(
                        od, ob, said(o, snap_until), _beat_values(o, b_idx, snap_until), value_font, number_font,
                        text_min=text_min, forced_outside=o_forced,
                    ):
                        hard_obstacles.append((o, tb))

        targeted_parts = frozenset(str(g_dk.part) for _, g_dk in guests_list if g_dk.part is not None)
        host_text_obstacles: list[tuple[str, Box]] = []
        if host_d.screen is None:
            h_forced = _row_outside_parts(
                host_d, list(said(host_id).items()), host_box[2] / host_d.box[2] if host_d.box[2] > 0.0 else 0.0,
                text_min, number_font, box=host_box,
            )
            for tb in _host_own_text_boxes(
                host_d,
                host_box,
                word_need.get(host_id, 0.0) > 0.0,
                said(host_id, snap_until),
                _beat_values(host_id, b_idx, snap_until),
                value_font,
                number_font,
                skip_label_parts=targeted_parts,
                text_min=text_min,
                forced_outside=h_forced,
            ):
                host_text_obstacles.append((host_id, tb))

        def make_specs(eff: int) -> list[_GuestSpec]:
            out_specs: list[_GuestSpec] = []
            scale = eff / text_min
            for g_id, g_dock in guests_list:
                gd = drawings[instances[g_id].member]
                ar = gd.box[3] / gd.box[2]
                part_s = str(g_dock.part) if g_dock.part is not None else ""
                pbox = _part_screen_box(host_d, part_s, host_box)
                tcx, tcy = pbox[0] + pbox[2] / 2.0, pbox[1] + pbox[3] / 2.0
                wn_g = word_need.get(g_id, 0.0)
                g_part_words = said(g_id, snap_until)
                g_vals = _beat_values(g_id, b_idx, snap_until)
                mx, my = TIGHT_MARGIN
                if wn_g > 0.0 or g_part_words:
                    w_full = max(DOCK_MIN, need.get(g_id, DOCK_MIN))
                else:
                    w_full = max(DOCK_MIN, DOCK_FILL * min(pbox[2], pbox[3] / ar))
                    w_full = min(w_full, float(WIDTH) - 2.0 * mx, (float(HEIGHT) - 2.0 * my) / ar)
                if eff >= text_min:
                    gw = w_full
                elif wn_g > 0.0:
                    gw = min(w_full, max(DOCK_MIN, wn_g * scale + 0.5))
                else:
                    gw = min(w_full, max(DOCK_MIN, w_full * scale))
                gh = gw * ar
                g_forced = _row_outside_parts(
                    gd, list(said(g_id).items()), gw / gd.box[2] if gd.box[2] > 0.0 else 0.0,
                    text_min, number_font, box=(0.0, 0.0, gw, gh),
                )
                rel_ex = tuple(_member_pill_boxes(
                    gd, (0.0, 0.0, gw, gh), g_part_words, g_vals, value_font, number_font,
                    text_min=text_min, forced_outside=g_forced,
                ))
                out_specs.append(_GuestSpec(g_id, part_s, pbox, tcx, tcy, gw, gh, rel_ex))
            return out_specs

        def try_solve(
            eff_seq: Sequence[int],
            obs: Sequence[tuple[str, Box]],
        ) -> tuple[dict[str, PosePoint], list[tuple[str, int]]] | None:
            for eff in eff_seq:
                specs = make_specs(eff)
                for pad_try in (GUEST_PAD, 1.5):
                    solved_g = _solve_host_guests_at_size(specs, host_box, obs, pad_try)
                    if solved_g is not None:
                        placed_map: dict[str, PosePoint] = {}
                        sfs: list[tuple[str, int]] = []
                        for sp, pp in zip(specs, solved_g):
                            placed_map[sp.id] = pp
                            wn_g = word_need.get(sp.id, 0.0)
                            if wn_g > 0.0:
                                actual_px = text_min * pp[2] / wn_g
                                if actual_px < text_min - 0.5:
                                    sfs.append((sp.id, max(TEXT_MIN, round(actual_px))))
                        return placed_map, sfs
            return None

        eff_list = list(range(text_min, TEXT_MIN - 1, -1)) if allow_sf else [text_min]
        if host_text_obstacles:
            if (solved_with_host := try_solve(eff_list, [*hard_obstacles, *host_text_obstacles])) is not None:
                return solved_with_host[0], solved_with_host[1], None
        if (solved_hard := try_solve(eff_list, hard_obstacles)) is not None:
            return solved_hard[0], solved_hard[1], None

        # Failed against non-host obstacles (or frame edge). Identify culprit guest and blocker,
        # and check whether scaling down to TEXT_MIN (34 px) would clear them or still fail.
        fit_eff: int | None = None
        if not allow_sf:
            for e_try in range(text_min - 1, TEXT_MIN - 1, -1):
                if try_solve([e_try], hard_obstacles) is not None:
                    fit_eff = e_try
                    break
        diag_eff = text_min if fit_eff is not None else TEXT_MIN
        diag_specs = make_specs(diag_eff)
        culprit_g = diag_specs[-1]
        cur_obs = list(hard_obstacles)
        blocker_name: str | None = None
        for sp in diag_specs:
            spot = _find_guest_spot(sp.tcx, sp.tcy, host_box, sp.gw, sp.gh, sp.rel_extras, cur_obs, 1.5)
            if spot is None:
                culprit_g = sp
                blocker_name = _first_guest_blocker(
                    sp.tcx, sp.tcy, host_box, sp.gw, sp.gh, sp.rel_extras, cur_obs, host_id,
                )
                break
            for b_ex in _guest_boxes_at(spot[0], spot[1], sp.gw, sp.gh, sp.rel_extras):
                cur_obs.append((sp.id, b_ex))
        dest_s = f"{host_id}.{culprit_g.part}" if culprit_g.part else host_id
        if fit_eff is not None:
            return None, [], (culprit_g.id, dest_s, blocker_name, fit_eff, False)
        return None, [], (culprit_g.id, dest_s, blocker_name, TEXT_MIN, True)

    def _guest_refusal(line_no: int, b_idx: int, err: _GuestError) -> story.Refusal:
        g_id, dest_s, blocker, size_px, tried_to_min = err
        beat_label = f'beat {b_idx + 1} ("{chapter.beats[b_idx]}")' if b_idx < len(chapter.beats) and chapter.beats[b_idx] else f"beat {b_idx + 1}"
        if blocker is not None and blocker != "":
            detail = (
                f"cannot fit clear even at {size_px} px"
                if tried_to_min
                else f"cannot fit clear at {text_min} px; would need {size_px} px"
            )
            msg = (
                f"{beat_label}: `{g_id}` resting on `{dest_s}` overlaps `{blocker}` "
                f"({detail}): make `{blocker}` leave with `> {blocker}.exit` first "
                f"(or move `{g_id}` to another beat)."
            )
        else:
            detail = f"even at {size_px} px" if tried_to_min else f"at {text_min} px (would need {size_px} px)"
            msg = (
                f"{beat_label}: `{g_id}` resting on `{dest_s}` cannot fit inside the frame {detail}: "
                f"put fewer members on screen at once (make another member leave with `.exit` first) or use shorter words."
            )
        return story.Refusal(line_no, msg, "unreadable_text")

    def _beat_host_guest_needs(b_idx: int, start_t: float, until_t: float) -> dict[str, float]:
        """Max guest word_need per host for guests resting on or moving to that host during [start_t, until_t]."""
        out_hn: dict[str, float] = {}
        for o, q in pos.items():
            if q[3] is not None and (o, q[3]) not in touch:
                h_id = str(q[3].host)
                out_hn[h_id] = max(out_hn.get(h_id, 0.0), word_need.get(o, 0.0))
        for k_s, chg in changes:
            if chapter.sentences[k_s].beat != b_idx:
                continue
            _, mv_t1 = onset[id(chg)]
            if mv_t1 < start_t - EPS or mv_t1 > until_t + EPS:
                continue
            match chg:
                case direction.Move(who=who, to=to):
                    match to:
                        case direction.Target() as to_dk:
                            dk = chain.get(id(chg), to_dk)
                            who_s = str(who)
                            if (who_s, dk) not in touch:
                                h_id = str(dk.host)
                                out_hn[h_id] = max(out_hn.get(h_id, 0.0), word_need.get(who_s, 0.0))
                        case direction.Home():
                            pass
                        case _ as never:
                            assert_never(never)
                case (
                    direction.Pose()
                    | direction.Light()
                    | direction.Link()
                    | direction.Exit()
                    | direction.Type()
                    | direction.Mark()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                | direction.SceneCue()
                ):
                    pass
                case _ as never:
                    assert_never(never)
        return out_hn

    def _guests_fit_in_layout(
        cand_places: dict[str, Box],
        b_idx: int,
        start_t: float,
        until_t: float,
        *,
        allow_sf: bool,
    ) -> _GuestError | None:
        """Simulate resting guest sets across [start_t, until_t] for `cand_places`; return first failure or None."""
        sim_dock: dict[str, direction.Target | None] = {
            o: q[3] for o, q in pos.items() if q[3] is not None and (o, q[3]) not in touch
        }

        def check_snapshot(t_check: float) -> _GuestError | None:
            by_host: dict[str, list[tuple[str, direction.Target]]] = {}
            docked_now: set[str] = set()
            for o in actors:
                dk = sim_dock.get(o)
                if dk is None:
                    continue
                if leave[o] <= t_check + EPS or _is_away_at(o, t_check):
                    continue
                h_id = str(dk.host)
                if h_id in cand_places:
                    by_host.setdefault(h_id, []).append((o, dk))
                    docked_now.add(o)
            if not by_host:
                return None
            boxes_snap = {
                o: ob for o, ob in cand_places.items()
                if o not in docked_now and leave[o] > t_check + EPS and not _is_away_at(o, t_check)
            }
            for h_id, g_list in by_host.items():
                placed_g, _, err_g = _place_host_guests_48(
                    h_id, cand_places[h_id], g_list, boxes_snap, b_idx, t_check, beat_out[b_idx], allow_sf=allow_sf,
                )
                if placed_g is None and err_g is not None:
                    return err_g
            return None

        # Gather moves in this beat within [start_t, until_t]
        beat_moves: list[tuple[float, direction.Move]] = []
        for k_s, chg in changes:
            if chapter.sentences[k_s].beat != b_idx:
                continue
            _, mv_t1 = onset[id(chg)]
            if mv_t1 < start_t - EPS or mv_t1 > until_t + EPS:
                continue
            match chg:
                case direction.Move() as mv:
                    beat_moves.append((mv_t1, mv))
                case (
                    direction.Pose()
                    | direction.Light()
                    | direction.Link()
                    | direction.Exit()
                    | direction.Type()
                    | direction.Mark()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                | direction.SceneCue()
                ):
                    pass
                case _ as never:
                    assert_never(never)

        # Apply any -> home moves that land right at start_t before checking initial snapshot
        idx_mv = 0
        while idx_mv < len(beat_moves) and beat_moves[idx_mv][0] <= start_t + EPS:
            mv = beat_moves[idx_mv][1]
            match mv.to:
                case direction.Home():
                    sim_dock.pop(str(mv.who), None)
                case direction.Target() as to_dk:
                    dk = chain.get(id(mv), to_dk)
                    if (str(mv.who), dk) not in touch:
                        sim_dock[str(mv.who)] = dk
                case _ as never:
                    assert_never(never)
            idx_mv += 1
        if (err0 := check_snapshot(start_t)) is not None:
            return err0
        for mv_t1, mv in beat_moves[idx_mv:]:
            match mv.to:
                case direction.Home():
                    sim_dock.pop(str(mv.who), None)
                case direction.Target() as to_dk:
                    dk = chain.get(id(mv), to_dk)
                    if (str(mv.who), dk) not in touch:
                        sim_dock[str(mv.who)] = dk
                case _ as never:
                    assert_never(never)
            if (err_m := check_snapshot(mv_t1)) is not None:
                return err_m
        return None

    shortfalls_by_key: dict[tuple[int, str], Shortfall] = {}

    def _record_shortfall(beat_num: int, member_id: str, size_px: int, reason: str) -> None:
        key = (beat_num, member_id)
        prev = shortfalls_by_key.get(key)
        if prev is None or size_px < prev.size:
            shortfalls_by_key[key] = Shortfall(beat_num, member_id, size_px, reason)

    def _fit_problem(
        cand_here: list[str],
        cand_places: dict[str, Box],
        hneeds: dict[str, float],
        *,
        word_scale: float = 1.0,
        check_hosts: bool = True,
    ) -> tuple[str, str] | None:
        safe_w, safe_h = WIDTH * SAFE[0], HEIGHT * SAFE[1]
        code_here = [a for a in cand_here if a in plan.code]
        if code_here:
            total_code_h = sum(cand_places[a][3] for a in code_here)
            max_code_w = max(cand_places[a][2] for a in code_here)
            others = [a for a in cand_here if a not in plan.code]
            if max_code_w > safe_w + 0.5 or total_code_h > safe_h + 0.5:
                return ("code_overflow", code_here[0])
            if others and (safe_w - max_code_w - 60) <= 0:
                return ("code_no_room", code_here[0])
        for a in cand_here:
            if a in plan.code:
                continue
            d = drawings[instances[a].member]
            if d.screen is not None:
                continue
            pw = cand_places[a][2] if a in cand_places else 0.0
            wn = word_need.get(a, 0.0) * word_scale
            if wn > 0.0 and pw < wn - 0.5:
                return ("word", a)
            if check_hosts:
                hn = hneeds.get(a, 0.0)
                if hn > 0.0 and pw < hn - 0.5:
                    return ("host", a)
        return None

    def reframe(
        b: int,
        start: float,
        until: float,
        t0: float,
        t1: float,
        focus: set[str],
        named: set[str],
        settle: bool = False,
    ) -> None:
        # Who shares this beat's stage: not one already arriving for the next beat in this one's rest.
        here = [
            a for a in actors
            if enter[a] < until and leave[a] > start and chapter.sentences[first_said[a]].beat <= b
            and (text_min <= TEXT_MIN or not _is_away(a, start, until))
            and (not (a in pos and pos[a][3] is not None) or (a, b) in comes_home)
        ]
        w = {a: d_target for a, d_target in waits.items() if a in here and first_beat[a] == b}
        places: dict[str, Box] = {}
        hneeds = host_needs(beat_out[b]) if text_min > TEXT_MIN else {}
        hneeds_hard = host_needs(beat_out[b], skip_numbered_values=True) if text_min > TEXT_MIN else {}
        extra_v = _extra_vroom_for(beat_out[b]) if text_min > TEXT_MIN else None
        beat_named_b = beat_named_map.get(b, set())
        check_until = beat_out[b]
        for _ in range(2):
            crowded: list[bool] = []
            while (solved := _layout(here, plan, drawings, needs(beat_out[b], focus), w, home_time, valued, crowded, instances, text_min=text_min, extra_vroom=extra_v, code_wrap=code_wrap)) is None:
                w.pop(next(iter(w)))  # the first that cannot wait above its destination gets a cell of its own
            places = solved
            if text_min > TEXT_MIN:
                is_crowded = (
                    bool(crowded)
                    or _fit_problem(here, places, hneeds) is not None
                    or _guests_fit_in_layout(places, b, start, check_until, allow_sf=False) is not None
                )
                out_actors = [
                    a for a in here
                    if is_crowded and a not in beat_named_b and a not in w
                    and not (a in pos and pos[a][3] is not None)
                    and not (_guests_of(a) & beat_named_b)
                ]
                if len(out_actors) == len(here) and out_actors:
                    out_actors = out_actors[1:]
                if not out_actors:
                    break
                for a in out_actors:
                    end_away = beat_out[b] + MOVE_MIN
                    _mark_away(a, t0, end_away)
                    for g in _guests_of(a):
                        _mark_away(g, t0, end_away)
                here = [a for a in here if a not in out_actors]
            else:
                out_actors = [a for a in here if crowded and a not in named and a not in plan.code and a not in w
                              and not any(q[3] is not None and str(q[3].host) == a for q in pos.values())
                              and not (a in pos and pos[a][3] is not None)]
                if not out_actors:
                    break
                for a in out_actors:  # the frame cannot hold everyone readable: who these sentences do not name steps out
                    away[a].append((t0, until + MOVE_MIN))  # back after the next layout has made it room
                here = [a for a in here if a not in out_actors]
        if text_min > TEXT_MIN:
            # Never shrink text under text_min when strict; with allow_shortfall, lay out as near
            # to text_min as fits (down to TEXT_MIN = 34), never overlapping/clipping/out of frame.
            prob = _fit_problem(here, places, hneeds_hard)
            guest_prob = (
                _guests_fit_in_layout(places, b, start, check_until, allow_sf=allow_shortfall)
                if prob is None
                else None
            )
            if prob is None and guest_prob is not None:
                host_guest_needs_48 = _beat_host_guest_needs(b, start, check_until)
                if host_guest_needs_48:
                    boost_need: dict[str, float] = dict(needs(beat_out[b], focus))
                    for h_a, gn_a in host_guest_needs_48.items():
                        if gn_a > 0.0:
                            boost_need[h_a] = max(boost_need.get(h_a, 0.0), gn_a)
                    w_boost = dict(w)
                    c_boost: list[bool] = []
                    solved_boost: dict[str, Box] | None = None
                    while (
                        solved_boost := _layout(
                            here, plan, drawings, boost_need, w_boost, home_time, valued, c_boost,
                            instances, text_min=text_min, code_min=text_min, use_tight=True, extra_vroom=extra_v,
                            code_wrap=code_wrap,
                        )
                    ) is None:
                        if not w_boost:
                            break
                        w_boost.pop(next(iter(w_boost)))
                        c_boost.clear()
                    if (
                        solved_boost is not None
                        and _fit_problem(here, solved_boost, hneeds_hard) is None
                        and _guests_fit_in_layout(solved_boost, b, start, check_until, allow_sf=allow_shortfall) is None
                    ):
                        places = solved_boost
                        guest_prob = None
            if (prob is not None or guest_prob is not None) and allow_shortfall:
                host_guest_needs = _beat_host_guest_needs(b, start, check_until)
                last_guest_err: list[_GuestError] = []

                def _try_eff(
                    eff: int,
                    *,
                    include_hosts: bool,
                    boost_guests: bool = False,
                ) -> dict[str, Box] | None:
                    scale = eff / text_min
                    cand_need: dict[str, float] = {}
                    for a in drawn:
                        d_a = drawings[instances[a].member]
                        _, _, bw, bh = d_a.box
                        if d_a.screen is not None:
                            cand_need[a] = (
                                SCREEN_SCALE * bw
                                if a in focus
                                else max(DOCK_MIN, MEMBER_MIN * bw / max(bw, bh))
                            )
                        else:
                            wn_scaled = word_need[a] * scale
                            base_w = max(DOCK_MIN, wn_scaled, MEMBER_MIN * bw / max(bw, bh))
                            if include_hosts:
                                hn_a = hneeds_hard.get(a, 0.0)
                                if hn_a > 0.0:
                                    base_w = max(base_w, hn_a)
                            if boost_guests:
                                gn_a = host_guest_needs.get(a, 0.0)
                                if gn_a > 0.0:
                                    base_w = max(base_w, gn_a * scale)
                            cand_need[a] = base_w
                    w_try = dict(w)
                    c_flag: list[bool] = []
                    while (
                        solved_eff := _layout(
                            here, plan, drawings, cand_need, w_try, home_time, valued, c_flag,
                            instances, text_min=text_min, code_min=eff, use_tight=True, extra_vroom=extra_v,
                            code_wrap=code_wrap,
                        )
                    ) is None:
                        if not w_try:
                            return None
                        w_try.pop(next(iter(w_try)))
                        c_flag.clear()
                    if _fit_problem(here, solved_eff, hneeds_hard, word_scale=scale, check_hosts=include_hosts) is not None:
                        return None
                    for a in here:
                        if a in plan.code:
                            n_rows_c = len(_code_rows(plan.code[a].lines, code_wrap.get(a)))
                            fs_c = solved_eff[a][3] / (n_rows_c * CODE_LINE + 2 * CODE_PAD)
                            if fs_c < TEXT_MIN - 0.25:
                                return None
                        elif drawings[instances[a].member].screen is None:
                            wn_a = word_need.get(a, 0.0)
                            if wn_a > 0.0 and text_min * solved_eff[a][2] / wn_a < TEXT_MIN - 0.25:
                                return None
                    if (g_err := _guests_fit_in_layout(solved_eff, b, start, check_until, allow_sf=True)) is not None:
                        last_guest_err.append(g_err)
                        return None
                    return solved_eff

                fallback_places: dict[str, Box] | None = None
                for eff_try in range(text_min - 1, TEXT_MIN - 1, -1):
                    if (cand_p := _try_eff(eff_try, include_hosts=True)) is not None:
                        fallback_places = cand_p
                        break
                if fallback_places is None and (
                    any(hneeds_hard.get(a, 0.0) > 0.0 for a in here) or guest_prob is not None
                ):
                    for eff_try in range(text_min, TEXT_MIN - 1, -1):
                        if host_guest_needs and (
                            cand_p := _try_eff(eff_try, include_hosts=False, boost_guests=True)
                        ) is not None:
                            fallback_places = cand_p
                            break
                        if (cand_p := _try_eff(eff_try, include_hosts=False, boost_guests=False)) is not None:
                            fallback_places = cand_p
                            break
                if fallback_places is not None:
                    places = fallback_places
                    prob = None
                    guest_prob = None
                elif last_guest_err:
                    prob = None
                    guest_prob = last_guest_err[-1]
            if prob is not None:
                kind, culprit = prob
                beat_label = f'beat {b + 1} ("{chapter.beats[b]}")' if b < len(chapter.beats) and chapter.beats[b] else f"beat {b + 1}"
                safe_w, safe_h = WIDTH * SAFE[0], HEIGHT * SAFE[1]
                if kind == "code_overflow":
                    code_here = [a for a in here if a in plan.code]
                    total_code_h = sum(places[a][3] for a in code_here)
                    max_code_w = max(places[a][2] for a in code_here)
                    raise story.Refusal(
                        b + 1,
                        f"{beat_label}: code block `{culprit}` cannot fit at {text_min} px "
                        f"({max_code_w:.0f}x{total_code_h:.0f} px exceeds {safe_w:.0f}x{safe_h:.0f} px): "
                        f"remove lines or shorten lines in `{culprit}`.",
                        "unreadable_text",
                    )
                if kind == "code_no_room":
                    others = [a for a in here if a not in plan.code]
                    raise story.Refusal(
                        b + 1,
                        f"{beat_label} has {len(here)} members on screen ({', '.join(here)}), and code block "
                        f"`{culprit}` at {text_min} px leaves no room beside {', '.join(others)}. "
                        f"Put fewer members on screen at once or give `{culprit}` a beat of its own.",
                        "unreadable_text",
                    )
                if kind == "word":
                    pw = places[culprit][2] if culprit in places else 0.0
                    wn = word_need.get(culprit, 0.0)
                    actual_px = text_min * max(pw, 0.0) / wn
                    if len(here) == 1:
                        reason = (
                            f"{beat_label} has `{culprit}` alone on screen, and its words cannot fit at {text_min} px "
                            f"(would be {actual_px:.0f} px). Use shorter words on `{culprit}` or widen its label box "
                            f"in `cast/{instances[culprit].member}.txt`."
                        )
                    else:
                        ranked = sorted(here, key=lambda x: (x in plan.code, word_need.get(x, 0.0)))
                        fit_count = 0
                        for m_cnt in range(len(here) - 1, 0, -1):
                            keep_set = set(ranked[:m_cnt])
                            sub = [x for x in here if x in keep_set]
                            sub_w = {wk: wv for wk, wv in w.items() if wk in sub and str(wv.host) in sub}
                            sub_crowded: list[bool] = []
                            sub_places = _layout(
                                sub, plan, drawings, needs(beat_out[b], focus), sub_w, home_time,
                                valued, sub_crowded, instances, text_min=text_min, code_wrap=code_wrap,
                            )
                            if sub_places is not None and not sub_crowded and _fit_problem(sub, sub_places, hneeds_hard) is None:
                                fit_count = m_cnt
                                break
                        mention_count: dict[str, int] = {
                            x: sum(1 for sen in chapter.sentences if sen.beat == b for chg in sen.changes if x in _named(chg))
                            for x in here
                        }
                        not_in_beat = [x for x in here if x not in beat_named_b]
                        in_beat = sorted(
                            (x for x in here if x in beat_named_b),
                            key=lambda x: (mention_count[x], -word_need.get(x, 0.0)),
                        )
                        excess = max(1, len(here) - fit_count)
                        could_leave = (not_in_beat + in_beat)[:max(len(not_in_beat), excess)]
                        if fit_count == 0:
                            reason = (
                                f"{beat_label} has {len(here)} members on screen ({', '.join(here)}), and `{culprit}` "
                                f"cannot fit its words at {text_min} px even alone (would be {actual_px:.0f} px). "
                                f"Put fewer members on screen at once and use shorter words on `{culprit}`."
                            )
                        else:
                            leave_note = (
                                f"make {', '.join(could_leave)} leave with `.exit` (not named in this beat)"
                                if not_in_beat and len(not_in_beat) >= excess
                                else f"make {', '.join(could_leave)} leave with `.exit` (or move to another beat)"
                            )
                            reason = (
                                f"{beat_label} has {len(here)} members on screen ({', '.join(here)}), and only "
                                f"{fit_count} fit with their words at {text_min} px (`{culprit}` would be {actual_px:.0f} px). "
                                f"Put fewer members on screen at once: {leave_note}."
                            )
                    raise story.Refusal(b + 1, reason, "unreadable_text")
                pw = places[culprit][2] if culprit in places else 0.0
                hn = hneeds_hard.get(culprit, 0.0)
                raise story.Refusal(
                    b + 1,
                    f"{beat_label}: `{culprit}` cannot fit its parts' words and resting members apart at {text_min} px "
                    f"(needs {hn:.0f} px wide, has {pw:.0f} px): put fewer members or values on `{culprit}` at once, "
                    f"or use shorter words.",
                    "unreadable_text",
                )
            if guest_prob is not None:
                raise _guest_refusal(b + 1, b, guest_prob)
        if settle and all(abs(p[2] / homes[a][2] - 1) < SETTLE and abs(p[0] + p[2] / 2 - homes[a][0] - homes[a][2] / 2)
                          < SETTLE * WIDTH / 4 for a, p in places.items() if a in homes):
            return  # neither larger nor nearer the middle: moving would be motion for nothing
        if text_min > TEXT_MIN and allow_shortfall:
            beat_label = f'beat {b + 1} ("{chapter.beats[b]}")' if b < len(chapter.beats) and chapter.beats[b] else f"beat {b + 1}"
            for a in here:
                if a not in places:
                    continue
                if a in plan.code:
                    n_rows_a = len(_code_rows(plan.code[a].lines, code_wrap.get(a)))
                    fs_a = places[a][3] / (n_rows_a * CODE_LINE + 2 * CODE_PAD)
                    if fs_a < text_min - 0.5:
                        sz = max(TEXT_MIN, round(fs_a))
                        _record_shortfall(
                            b + 1,
                            a,
                            sz,
                            f"{beat_label}: `{a}` set at {sz} px (under {text_min} px)",
                        )
                elif drawings[instances[a].member].screen is None:
                    wn_a = word_need.get(a, 0.0)
                    if wn_a > 0.0:
                        actual_px = text_min * max(places[a][2], 0.0) / wn_a
                        if actual_px < text_min - 0.5:
                            sz = max(TEXT_MIN, round(actual_px))
                            _record_shortfall(
                                b + 1,
                                a,
                                sz,
                                f"{beat_label}: `{a}` words set at {sz} px (under {text_min} px)",
                            )
        if text_min <= TEXT_MIN:
            for a, p in places.items():
                new = (p[0] + p[2] / 2, p[1] + p[3] / 2, p[2])
                if a in pos and pos[a][3] is not None:  # resting in another, home later in this beat: a cell is kept to come back to
                    homes[a] = p
                    continue
                if a in pos and homes[a] != p:
                    prev_pos = (pos[a][0], pos[a][1], pos[a][2])
                    tr[a].moves.append(Move(t0, t1, prev_pos, new))
                    carry(a, prev_pos, new, t0, t1)
                if a not in pos or homes[a] != p:
                    pos[a] = (new[0], new[1], new[2], None)
                homes[a] = p
                first_home.setdefault(a, p)
        else:
            def _carry_touches(host_a: str, old_p: PosePoint, new_p: PosePoint) -> None:
                for o_t, q_t in list(pos.items()):
                    q_dk = q_t[3]
                    if q_dk is not None and str(q_dk.host) == host_a and (o_t, q_dk) in touch:
                        nq_t = rest(o_t, q_dk, new_p)
                        tr[o_t].moves.append(Move(t0, t1, (q_t[0], q_t[1], q_t[2]), nq_t, str(q_dk), q_dk))
                        pos[o_t] = (nq_t[0], nq_t[1], nq_t[2], q_dk)
                        _carry_touches(o_t, (q_t[0], q_t[1], q_t[2]), nq_t)

            moved_hosts: list[tuple[str, PosePoint, PosePoint]] = []
            for a, p in places.items():
                new = (p[0] + p[2] / 2, p[1] + p[3] / 2, p[2])
                if a in pos and pos[a][3] is not None:
                    homes[a] = p
                    continue
                if a in pos and homes[a] != p:
                    prev_pos = (pos[a][0], pos[a][1], pos[a][2])
                    tr[a].moves.append(Move(t0, t1, prev_pos, new))
                    moved_hosts.append((a, prev_pos, new))
                if a not in pos or homes[a] != p:
                    pos[a] = (new[0], new[1], new[2], None)
                homes[a] = p
                first_home.setdefault(a, p)

            for h_a, old_p, new_p in moved_hosts:
                _carry_touches(h_a, old_p, new_p)

            # Re-place any resting non-touch guests on hosts in `places` against the full updated stage.
            def _is_home_move_of(chg_m: direction.Direction, who_s: str) -> bool:
                match chg_m:
                    case direction.Move(who=w_m, to=to_m):
                        if str(w_m) != who_s:
                            return False
                        match to_m:
                            case direction.Home():
                                return True
                            case direction.Target():
                                return False
                            case _ as never:
                                assert_never(never)
                    case (
                        direction.Pose()
                        | direction.Light()
                        | direction.Link()
                        | direction.Exit()
                        | direction.Type()
                        | direction.Mark()
                        | direction.Hold()
                        | direction.Show()
                        | direction.Hide()
                        | direction.Dim()
                        | direction.LightInDiagram()
                        | direction.Draw()
                        | direction.MoveInDiagram()
                        | direction.Tint()
                        | direction.Write()
                | direction.SceneCue()
                    ):
                        return False
                    case _ as never:
                        assert_never(never)

            beat_label_r = f'beat {b + 1} ("{chapter.beats[b]}")' if b < len(chapter.beats) and chapter.beats[b] else f"beat {b + 1}"
            for h_id in places:
                g_list = _active_guests_on(h_id, start)
                if not g_list:
                    continue
                # Skip guests that immediately return home at `start` (their -> home move is about to run)
                g_stay = [
                    (g_o, g_dk) for g_o, g_dk in g_list
                    if not any(
                        chapter.sentences[k_s].beat == b
                        and onset[id(chg)][1] <= start + EPS
                        and _is_home_move_of(chg, g_o)
                        for k_s, chg in changes
                    )
                ]
                if not g_stay:
                    continue
                cur_boxes: dict[str, Box] = {
                    o_b: _pos_to_box(o_b, (q_b[0], q_b[1], q_b[2]))
                    for o_b, q_b in pos.items()
                    if leave[o_b] > start + EPS and not _is_away_at(o_b, start)
                }
                cur_boxes[h_id] = places[h_id]
                placed_g, g_sfs, err_g = _place_host_guests_48(
                    h_id, places[h_id], g_stay, cur_boxes, b, start, beat_out[b], allow_sf=allow_shortfall,
                )
                if placed_g is None:
                    assert err_g is not None
                    raise _guest_refusal(b + 1, b, err_g)
                for g_sf_id, g_sf_sz in g_sfs:
                    _record_shortfall(
                        b + 1,
                        g_sf_id,
                        g_sf_sz,
                        f"{beat_label_r}: `{g_sf_id}` resting words set at {g_sf_sz} px (under {text_min} px)",
                    )
                for g_o, g_dk in g_stay:
                    new_gp = placed_g[g_o]
                    prev_gp = (pos[g_o][0], pos[g_o][1], pos[g_o][2])
                    if (
                        abs(prev_gp[0] - new_gp[0]) > 0.5
                        or abs(prev_gp[1] - new_gp[1]) > 0.5
                        or abs(prev_gp[2] - new_gp[2]) > 0.5
                    ):
                        tr[g_o].moves.append(Move(t0, t1, prev_gp, new_gp, str(g_dk), g_dk))
                    pos[g_o] = (new_gp[0], new_gp[1], new_gp[2], g_dk)
                    _carry_touches(g_o, prev_gp, new_gp)

    # A beat is framed for who is on stage so far, and framed again when a sentence brings someone new:
    # what is there first is large while it is alone, and makes room as the others arrive.
    shown = [{a for c in s.changes for a in _named(c) if a in drawn and drawings[instances[a].member].screen is not None}
             for s in chapter.sentences]  # the screens each sentence is about: the one read takes the room
    news = [k for k, s in enumerate(chapter.sentences) if k == 0 or s.beat != chapter.sentences[k - 1].beat
            or any(first_said.get(a) == k for c in s.changes for a in _named(c) if a in tr) or k - 1 in docks
            or shown[k] and shown[k] != shown[k - 1]]
    hold_spans: list[tuple[float, float]] = []
    for k, s in enumerate(chapter.sentences):
        if k in news:
            later = [j for j in news if j > k and chapter.sentences[j].beat == s.beat]
            until = min([enter[a] for a in actors if first_said.get(a) == later[0]],
                        default=spans[later[0]][0]) if later else beat_out[s.beat]
            end = later[0] if later else max(j for j, o in enumerate(chapter.sentences) if o.beat == s.beat) + 1
            focus: set[str] = {x for s_ in shown[k:end] for x in s_}
            named_here = {a for o in chapter.sentences[k:end] for c in o.changes for a in _named(c)}
            if k == 0 or s.beat != chapter.sentences[k - 1].beat:
                t0 = spans[k][0] - BREATH - EXIT
                reframe(s.beat, spans[k][0], until, t0, spans[k][0] - 0.1, focus, named_here)
            elif any(first_said.get(a) == k for a in actors):  # the others make room in the pause before, begun
                arrive = min(enter[a] for a in actors if first_said.get(a) == k)  # before the newcomer shows,
                t0 = min(spans[k][0] - GAP + 0.05, arrive - ENTER / 2)  # so it never fades in over one of them
                reframe(s.beat, arrive, until, t0, max(t0 + MOVE_MIN, arrive + ENTER), focus, named_here)
            elif k - 1 not in docks:  # the sentence is about another screen: it takes the room in the pause before
                t0 = spans[k][0] - GAP + 0.05
                reframe(s.beat, spans[k][0], until, t0, t0 + CAMERA, focus, named_here)  # with the camera, as one movement
            else:  # something went into another and left its place: what is left grows into the room as soon
                # as it has landed, so the pair is large for the rest of the sentence that put it there
                t0 = move_end[k - 1] + LAND
                reframe(s.beat, spans[k][0], until, t0, t0 + MOVE, focus, named_here, settle=True)
                landed[k - 1], started[k - 1] = max(landed[k - 1], t0 + MOVE), max(started[k - 1], t0)
                t0 = math.inf  # the sentence before's, not this one's
            begun[k] = min(begun[k], t0)
        now: set[str] = set()
        beat_end = beat_out[s.beat]
        for c in s.changes:
            t0, t1 = onset[id(c)]
            now.update(_named(c))
            val = ""
            val_typeset = False
            typed_done: float | None = None
            match c:
                case direction.Pose(who=who, pose=pose, value=value):
                    who_id = str(who)
                    me = tr[who_id]
                    last_pose = me.poses[-1][2] if me.poses else None
                    if last_pose is None and enter[who_id] + ENTER >= t0 - 1e-9:  # it arrives with this change, in this pose
                        me.poses.append((-1.0, str(pose), str(pose)))
                    else:  # it was there already, in its plan's first pose: the change happens on its word
                        me.poses.append((t0, last_pose or plan.cast[who.member].poses[0], str(pose)))
                    if value:  # a value lasts its beat, unless a later one replaces it
                        vs = me.values
                        if vs and vs[-1][1] > t0:
                            vs[-1] = (vs[-1][0], t0, vs[-1][2])
                        v_start = wait(value, t0)
                        if v_start < beat_end:
                            vs.append((v_start, beat_end, _thin(value)))
                            v_sent_end = next((s1 for s0, s1 in spans if s0 - EPS <= v_start <= s1 + EPS), spans[k][1])
                            me.value_ends.append((v_start, v_sent_end + FADE))
                    done = t1 + POSE
                    val = value
                    label = f"{who_id}.{pose}" + (f" ({value})" if value else "")
                case direction.Light(who=who, part=part, value=value):
                    who_id = str(who)
                    me = tr[who_id]
                    typeset = drawings[who.member].screen is not None
                    val_typeset = typeset
                    if typeset and value:  # typed into the field, and it stays there
                        me.fills.append((wait(value, t0), str(part), value))
                    v_start = wait(value, t0) if value else t0
                    early = bool(value) and not typeset and v_start > t0
                    me.points.append((t0, spans[k][1] + FADE, str(part), "" if typeset or early else _thin(value)))
                    if early:  # the words alone, later: a point that never lights
                        me.points.append((v_start, -math.inf, str(part), _thin(value)))
                        v_sent_end = next((s1 for s0, s1 in spans if s0 - EPS <= v_start <= s1 + EPS), spans[k][1])
                        me.value_ends.append((v_start, v_sent_end + FADE))
                    done = t1 + FADE
                    val = value
                    label = f"{who_id}.{part}" + (f" ({value})" if value else "")
                case direction.Move(who=who, to=to):
                    who_id = str(who)
                    me = tr[who_id]
                    hx, hy, hw, hh = homes[who_id]
                    cur_pos = (pos[who_id][0], pos[who_id][1], pos[who_id][2])
                    match to:
                        case direction.Home():
                            prev_host_dk = pos[who_id][3]
                            b = (hx + hw / 2, hy + hh / 2, hw)
                            me.moves.append(Move(t0, t1, cur_pos, b))
                            pos[who_id] = (b[0], b[1], b[2], None)
                            if text_min > TEXT_MIN and prev_host_dk is not None and (who_id, prev_host_dk) not in touch:
                                prev_h = str(prev_host_dk.host)
                                rem_g = _active_guests_on(prev_h, t1)
                                if rem_g and prev_h in pos:
                                    hb_prev = _pos_to_box(prev_h, (pos[prev_h][0], pos[prev_h][1], pos[prev_h][2]))
                                    cur_boxes_h: dict[str, Box] = {
                                        o_b: _pos_to_box(o_b, (q_b[0], q_b[1], q_b[2]))
                                        for o_b, q_b in pos.items()
                                        if leave[o_b] > t1 + EPS and not _is_away_at(o_b, t1)
                                    }
                                    placed_rem, rem_sfs, _ = _place_host_guests_48(
                                        prev_h, hb_prev, rem_g, cur_boxes_h, s.beat, t1, beat_out[s.beat],
                                        allow_sf=allow_shortfall,
                                    )
                                    if placed_rem is not None:
                                        beat_label_h = f'beat {s.beat + 1} ("{chapter.beats[s.beat]}")' if s.beat < len(chapter.beats) and chapter.beats[s.beat] else f"beat {s.beat + 1}"
                                        for g_sf_id, g_sf_sz in rem_sfs:
                                            _record_shortfall(
                                                s.beat + 1,
                                                g_sf_id,
                                                g_sf_sz,
                                                f"{beat_label_h}: `{g_sf_id}` resting words set at {g_sf_sz} px (under {text_min} px)",
                                            )
                                        for g_o, g_dk in rem_g:
                                            new_gp = placed_rem[g_o]
                                            prev_gp = (pos[g_o][0], pos[g_o][1], pos[g_o][2])
                                            if (
                                                abs(prev_gp[0] - new_gp[0]) > 0.5
                                                or abs(prev_gp[1] - new_gp[1]) > 0.5
                                                or abs(prev_gp[2] - new_gp[2]) > 0.5
                                            ):
                                                tr[g_o].moves.append(Move(t0, t1, prev_gp, new_gp, str(g_dk), g_dk))
                                            pos[g_o] = (new_gp[0], new_gp[1], new_gp[2], g_dk)
                            label = f"{who_id}.home"
                        case direction.Target() as to_dock:
                            dock = chain.get(id(c), to_dock)
                            host = str(dock.host)
                            hp = (
                                (pos[host][0], pos[host][1], pos[host][2])
                                if host in pos
                                else (homes[host][0] + homes[host][2] / 2, homes[host][1] + homes[host][3] / 2, homes[host][2])
                            )
                            if text_min > TEXT_MIN and (who_id, dock) not in touch:
                                host_box_m = _pos_to_box(host, hp)
                                prev_guests = [
                                    (g_o, g_dk) for g_o, g_dk in _active_guests_on(host, t1) if g_o != who_id
                                ]
                                guests_now = [*prev_guests, (who_id, dock)]
                                cur_boxes_m: dict[str, Box] = {
                                    o_b: _pos_to_box(o_b, (q_b[0], q_b[1], q_b[2]))
                                    for o_b, q_b in pos.items()
                                    if o_b != who_id and leave[o_b] > t1 + EPS and not _is_away_at(o_b, t1)
                                }
                                cur_boxes_m[host] = host_box_m
                                placed_m, m_sfs, err_m = _place_host_guests_48(
                                    host, host_box_m, guests_now, cur_boxes_m, s.beat, t1, beat_out[s.beat],
                                    allow_sf=allow_shortfall,
                                )
                                if placed_m is None:
                                    assert err_m is not None
                                    raise _guest_refusal(k + 1, s.beat, err_m)
                                beat_label_m = f'beat {s.beat + 1} ("{chapter.beats[s.beat]}")' if s.beat < len(chapter.beats) and chapter.beats[s.beat] else f"beat {s.beat + 1}"
                                for g_sf_id, g_sf_sz in m_sfs:
                                    _record_shortfall(
                                        s.beat + 1,
                                        g_sf_id,
                                        g_sf_sz,
                                        f"{beat_label_m}: `{g_sf_id}` resting words set at {g_sf_sz} px (under {text_min} px)",
                                    )
                                b = placed_m[who_id]
                                me.moves.append(Move(t0, t1, cur_pos, b, str(dock), dock))
                                pos[who_id] = (b[0], b[1], b[2], dock)
                                for g_o, g_dk in prev_guests:
                                    new_gp = placed_m[g_o]
                                    prev_gp = (pos[g_o][0], pos[g_o][1], pos[g_o][2])
                                    if (
                                        abs(prev_gp[0] - new_gp[0]) > 0.5
                                        or abs(prev_gp[1] - new_gp[1]) > 0.5
                                        or abs(prev_gp[2] - new_gp[2]) > 0.5
                                    ):
                                        tr[g_o].moves.append(Move(t0, t1, prev_gp, new_gp, str(g_dk), g_dk))
                                    pos[g_o] = (new_gp[0], new_gp[1], new_gp[2], g_dk)
                                    for o_t, q_t in list(pos.items()):
                                        q_tdk = q_t[3]
                                        if q_tdk is not None and str(q_tdk.host) == g_o and (o_t, q_tdk) in touch:
                                            nq_t = rest(o_t, q_tdk, new_gp)
                                            tr[o_t].moves.append(Move(t0, t1, (q_t[0], q_t[1], q_t[2]), nq_t, str(q_tdk), q_tdk))
                                            pos[o_t] = (nq_t[0], nq_t[1], nq_t[2], q_tdk)
                            else:
                                b = rest(who_id, dock, hp)
                                me.moves.append(Move(t0, t1, cur_pos, b, str(dock), dock))
                                pos[who_id] = (b[0], b[1], b[2], dock)
                            label = f"{who_id}.{to_dock}"
                        case _ as never:
                            assert_never(never)
                    done = t1
                case direction.Link(who=who, other=other):
                    who_id, other_id = str(who), str(other)
                    lid = f"{who_id}--{other_id}"
                    links[lid] = (t0, min(leave[who_id], leave[other_id]), (who_id, other_id))
                    lights[lid] = []
                    now.add(lid)
                    done = t1 + LINK
                    label = f"{who_id}.{other_id}"
                case direction.Exit(who=who):
                    who_id = str(who)
                    done = t0 + EXIT
                    label = f"{who_id}.exit"
                case direction.Type(who=who, first=first_line, last=last_line, written=written, cue=cue):
                    who_id = str(who)
                    me = tr[who_id]
                    rel_t0 = spoken[k].starts[cue] if cue is not None else 0.0
                    typed_now = _type(plan.code[who.member], first_line, last_line, round(spans[k][0] * FPS), rel_t0,
                                      spoken[k].seconds - TYPE_SLACK, me.typed,
                                      random.Random(f"{look.seed}:{who_id}:{k}"), keys)
                    me.typed = typed_now
                    # the last of its characters shows on this frame, however far past its sentence
                    done = (max(typed_now[r][-1] for r in range(first_line - 1, last_line) if typed_now[r]) + 1) / FPS
                    typed_done = done
                    label = f"{who_id}.type {written}"
                case direction.Mark(who=who, line=line_num, written=written):
                    who_id = str(who)
                    me = tr[who_id]
                    # with the ways, a mark ends with its sentence, as a point does: what an earlier sentence marked is not lit
                    if look.ways:
                        me.marks.append((t0, line_num - 1, spans[k][1] + FADE))
                    else:
                        me.marks.append((t0, line_num - 1))
                    done = t1 + FADE
                    label = f"{who_id}.{written}"
                case direction.Hold():
                    done = t1
                    label = "."
                case (
                    direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                | direction.SceneCue()
                ):
                    done = t1
                    label = ""
                case _ as never:
                    assert_never(never)
            val_w = wait(val, t0) if val else None
            if val_w is not None and val_w <= spans[k][1]:
                done = max(done, val_w + max(FADE, TYPE_FIELD))
            cue_done = direction_landing(
                c, t0, t1, typed_done=typed_done, val_wait=val_w, sent_end=spans[k][1],
            )
            if cue_done is not None:
                cues_by_sent[k].append(cue_done)
            if val_w is not None and spans[k][1] < val_w < beat_end:
                reveal_dur = TYPE_FIELD if val_typeset else FADE
                for j in range(k + 1, len(spans)):
                    if spans[j][0] - EPS <= val_w <= spans[j][1] + EPS:
                        cues_by_sent[j].append(val_w + reveal_dur)
                        break
            landed[k] = max(landed[k], done)
            if done > last_change[k][0]:  # what the sentence wrote that lands last, for lint's `late`
                last_change[k] = (done, label)
            if val_w is not None and val_w <= spans[k][1]:  # one waiting for a later sentence's term is that one's
                started[k] = max(started[k], val_w)
        last = k + 1 == len(chapter.sentences) or chapter.sentences[k + 1].beat != s.beat
        if last and k in docks:  # the beat's last arrival left a place: what is left grows into it for the rest
            t0 = move_end[k] + LAND
            settle_named = beat_named_map.get(s.beat, set()) if text_min > TEXT_MIN else set(actors)
            reframe(s.beat, spans[k][1], beat_out[s.beat], t0, t0 + MOVE, set(), settle_named, settle=True)
            landed[k], started[k] = max(landed[k], t0 + MOVE), max(started[k], t0)
        if not now and "strong" in look.ways:  # a sentence that singles nothing out (a hold, a summing-up) holds
            hold_spans.append((spans[k][0], spans[k + 1][0] if k + 1 < len(spans) else seconds))
            for a, ev in lights.items():  # nothing back: the whole picture, at full strength
                if (ev[-1][1] if ev else 1.0) != 1.0:
                    ev.append((spans[k][0], 1.0))
        if now:  # this sentence's changes are lit, with whatever rests in them; the rest go quiet
            lit = now | {a for a, p in pos.items() if p[3] is not None and str(p[3].host) in now}
            if "strong" in look.ways:  # each member by whether the sentence is about it: named, or resting in the
                pointed: set[direction.Target] = set()  # very part pointed at
                for c in s.changes:
                    match c:
                        case direction.Light(who=who, part=part):
                            pointed.add(direction.Target(who, part))
                        case (
                            direction.Pose()
                            | direction.Move()
                            | direction.Link()
                            | direction.Exit()
                            | direction.Type()
                            | direction.Mark()
                            | direction.Hold()
                            | direction.Show()
                            | direction.Hide()
                            | direction.Dim()
                            | direction.LightInDiagram()
                            | direction.Draw()
                            | direction.MoveInDiagram()
                            | direction.Tint()
                            | direction.Write()
                | direction.SceneCue()
                        ):
                            pass
                        case _ as never:
                            assert_never(never)
                lit = now | {a for a, p in pos.items() if p[3] in pointed}
            focus_at = min(onset[id(c)][0] for c in s.changes)
            begun[k] = min(begun[k], focus_at - FOCUS)
            for a, ev in lights.items():
                level = 1.0 if a in lit else look.quiet
                if (ev[-1][1] if ev else 1.0) != level:
                    ev.append((focus_at, level))

    out: list[Actor] = []
    for a in actors:
        me = tr[a]
        inst = instances[a]
        member = str(inst.member)
        paced: list[Move] = []
        for move in me.moves:
            # Geometry is known only after layout. Keep every landing and every reveal;
            # shorten a long journey when narration leaves less room than it wants.
            sent_start = max((s for s, _ in spans if s <= move.t1 + EPS), default=0.0)
            available = max(enter[a] + ENTER, sent_start - LEAD,
                            paced[-1].t1 if paced else 0.0)
            if not any(s - EPS <= move.t1 <= e + EPS for s, e in spans):
                # Automatic layout changes in a rest already have a safe window
                # after the preceding card/beat. Do not expand it into that beat.
                available = max(available, move.t0)
            distance = math.hypot(move.b[0] - move.a[0], move.b[1] - move.a[1])
            paced.append(dataclasses.replace(move, t0=travel_start(move.t1, available, distance)))
        me.moves[:] = paced
        if member in plan.code:
            lines = plan.code[member].lines
            typed_rows = me.typed if me.typed is not None else tuple(() for _ in lines)
            typed = tuple(f if f else (0,) * len(lines[r])  # lines nobody types are there from the start
                          for r, f in enumerate(typed_rows))
            out.append(Actor(a, member, "code", first_home[a], enter[a], leave[a], tuple(me.moves), light=tuple(lights[a]),
                             typed=typed, marks=tuple(me.marks), lines=lines, away=tuple(away[a]), name=inst.name,
                             code_cols=code_wrap.get(a)))
        else:
            first = plan.cast[member].poses[0]
            d_a = drawings[member]
            is_sc = d_a.screen is not None
            poses_a = tuple(me.poses) or ((-1.0, first, first),)
            points_a = tuple(me.points)
            moves_a = tuple(me.moves)
            row_out = (
                _actor_row_outside(d_a, first_home[a], moves_a, poses_a, points_a, text_min)
                if text_min > TEXT_MIN and not is_sc
                else frozenset()
            )
            out.append(Actor(a, member, "drawing", first_home[a], enter[a], leave[a], moves_a,
                             poses_a, tuple(me.values),
                             points_a, tuple(lights[a]), fills=tuple(me.fills), away=tuple(away[a]),
                             name=_actor_name(inst, plan), row_outside=row_out, is_screen=is_sc,
                             value_ends=tuple(me.value_ends)))
    out += [Actor(lid, lid, "link", (0, 0, 0, 0), t0, t1, light=tuple(lights[lid]), ends=ends)
            for lid, (t0, t1, ends) in links.items()]
    if text_min > TEXT_MIN:
        out = [
            dataclasses.replace(
                a_o,
                grow_slack=_actor_grow_slack(a_o, out, drawings[a_o.member], text_min, seconds, spans),
            )
            if a_o.kind == "drawing" and not a_o.is_screen and a_o.member in drawings
            else a_o
            for a_o in out
        ]
    wide = {
        a for a in actors
        if a not in plan.code and _effective_size(plan.cast[instances[a].member], word_need.get(a, 0.0), text_min) == "wide"
    }
    tl = Timeline(
        seconds,
        tuple(spans),
        tuple(sorted(set(keys))),
        look,
        tuple(out),
        _camera(chapter, spans, onset, out, drawings, wide, look, value_font=value_font, text_min=text_min, seconds=seconds),
        tuple(zip(landed, begun, started, last_change)),
        text_min=text_min,
        shortfalls=tuple(sorted(shortfalls_by_key.values())),
        cues=tuple(tuple(cs) for cs in cues_by_sent),
        hold_spans=tuple(hold_spans),
    )
    if text_min > TEXT_MIN:
        _check_48px_layout(tl, drawings)
    return tl
