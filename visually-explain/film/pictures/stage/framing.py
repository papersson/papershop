"""Camera framing, rest-cut enforcement, and typing schedule."""
from __future__ import annotations

import functools
import math
import random
from collections.abc import Sequence
from typing import assert_never

from ... import cast, direction, screens, story

from .geometry import (
    _Affine,
    _actor_label_screen_boxes,
    _extent,
    _mul_affine,
    _number_digit_boxes,
    _part_affine,
    _part_pill_boxes,
    _part_value_placements,
    _pill_text_box_screen,
    _transform_box,
    _union,
)
from .model import (
    Actor,
    Aim,
    Box,
    CAMERA,
    CLOSE,
    ENTER,
    EPS,
    FADE,
    FPS,
    GAP,
    HEIGHT,
    LAND,
    MONO,
    NEAR,
    PosePoint,
    READ,
    REST,
    RISE,
    SAFE,
    SCREEN_CLOSE,
    SCREEN_CONTEXT,
    SCREEN_RING,
    SCREEN_SCALE,
    TEXT_MIN,
    TYPE_JITTER,
    TYPE_PACE,
    TYPE_PAUSE,
    TYPE_SPACE,
    Timeline,
    VALUE_FONT,
    View,
    WIDTH,
    _number_font,
    _value_font,
    ease,
)
from .moment import _docked_to, _named, place, scene, shifts


def _reach(
    a: Actor,
    t: float,
    box: Box,
    d: cast.Drawing,
    boxes: dict[str, Box] | None = None,
    *,
    value_font: int = VALUE_FONT,
    text_min: int = TEXT_MIN,
) -> Box:
    """A member's box with the words it shows at t beside its parts and under it: what a view must hold."""
    k = box[2] / d.box[2]
    if text_min <= TEXT_MIN:
        number_font = _number_font(text_min)
        taken_r: list[Box] = []
        outside_r = [pl for pl in _part_value_placements(a, t, d, box, text_min, None) if not pl.inside]
        pill_map_r = _part_pill_boxes(
            d, [(pl.part, pl.text) for pl in outside_r], k, taken_r, box=box,
            label_screen_boxes=[], value_font=value_font,
            number_font=number_font, text_min=text_min,
        )
        for pl in outside_r:
            x, y, w, h = pill_map_r[pl.part]
            sb_r: Box = (box[0] + (x - d.box[0]) * k, box[1] + (y - d.box[1]) * k, w * k, h * k)
            taken_r.append(sb_r)
            box = _union(box, sb_r)
        for s, e, text in () if d.label else a.values:
            if s - FADE < t < e + FADE:
                pw = len(text) * MONO * value_font + value_font
                box = _union(box, (box[0] + box[2] / 2 - pw / 2, box[1] + box[3] + 14, pw, value_font * 1.5))
        return box

    orig = box
    reach = box
    sh = shifts(a, t, d) if d.screen is None else {}
    label_sboxes = _actor_label_screen_boxes(a, t, d, orig, k, sh, text_min=text_min)
    number_font = _number_font(text_min)
    taken_48: list[Box] = []
    all_pls = _part_value_placements(a, t, d, orig, text_min, sh or None)
    if d.screen is None:
        rise = RISE * (1.0 - ease((t - a.enter) / ENTER))
        base_m: _Affine = (k, 0.0, 0.0, k, orig[0] - d.box[0] * k, orig[1] + rise - d.box[1] * k)
        for pl in all_pls:
            if pl.inside and pl.grown and pl.box is not None:
                m_pv = _mul_affine(base_m, _part_affine(d, pl.part, sh))
                reach = _union(reach, _transform_box(m_pv, pl.box.box))
                for ov_part, _, ov_box in pl.extra_overrides:
                    m_ov = _mul_affine(base_m, _part_affine(d, ov_part, sh))
                    reach = _union(reach, _transform_box(m_ov, ov_box))
        for _, db in _number_digit_boxes(d, k, number_font, text_min=text_min):
            sb_d: Box = (orig[0] + (db[0] - d.box[0]) * k, orig[1] + (db[1] - d.box[1]) * k, db[2] * k, db[3] * k)
            reach = _union(reach, sb_d)
    outside_48 = [pl for pl in all_pls if not pl.inside and not pl.unfit]
    pill_map_48 = _part_pill_boxes(
        d, [(pl.part, pl.text) for pl in outside_48], k, taken_48, box=orig,
        label_screen_boxes=label_sboxes, value_font=value_font,
        number_font=number_font, text_min=text_min,
    )
    for pl in outside_48:
        x, y, w, h = pill_map_48[pl.part]
        sb_48: Box = (orig[0] + (x - d.box[0]) * k, orig[1] + (y - d.box[1]) * k, w * k, h * k)
        taken_48.append(sb_48)
        reach = _union(reach, _pill_text_box_screen(sb_48, value_font))
    for s, e, text in () if d.label else a.values:
        if s - FADE < t < e + FADE:
            ph = value_font * 1.5
            tw = len(text) * MONO * value_font
            ty = orig[1] + orig[3] + 14 + ph * 0.68
            reach = _union(reach, (orig[0] + orig[2] / 2 - tw / 2, ty - 0.72 * value_font, tw, 0.8 * value_font))
    return reach

def _cut(b: Box, cx: float, cy: float, vx: float, vy: float) -> bool:
    """True where the view centred at (cx, cy), vx by vy each side, takes some of box b and not all of it."""
    return not (b[0] + b[2] <= cx - vx or b[0] >= cx + vx or b[1] + b[3] <= cy - vy or b[1] >= cy + vy) \
        and not (b[0] >= cx - vx and b[0] + b[2] <= cx + vx and b[1] >= cy - vy and b[1] + b[3] <= cy + vy)

def _cut_slack(b: Box, cx: float, cy: float, vx: float, vy: float, slack: float = 0.0) -> bool:
    """True where the view centred at (cx, cy) with half-extents (vx, vy) cuts box `b` by more than `slack`."""
    left, right = cx - vx, cx + vx
    top, bottom = cy - vy, cy + vy
    x0, y0, x1, y1 = b[0], b[1], b[0] + b[2], b[1] + b[3]
    if x1 <= left + slack or x0 >= right - slack or y1 <= top + slack or y0 >= bottom - slack:
        return False
    if x0 >= left - slack and x1 <= right + slack and y0 >= top - slack and y1 <= bottom + slack:
        return False
    return True

def _camera_rest_intervals(
    camera_keys: Sequence[tuple[float, Aim]],
    seconds: float,
) -> list[tuple[int, float, float, Aim]]:
    """Every rest interval of the camera as `(key_index, start, end, aim)` (`key_index == -1` before the first key)."""
    home: Aim = (WIDTH / 2, HEIGHT / 2, 1.0)
    if seconds <= 0.0:
        return []
    if not camera_keys:
        return [(-1, 0.0, seconds, home)]
    out: list[tuple[int, float, float, Aim]] = []
    if camera_keys[0][0] > 1e-6:
        out.append((-1, 0.0, min(camera_keys[0][0], seconds), home))
    at: Aim = home
    frm: Aim | None = None
    to: Aim | None = None
    start = 0.0
    for idx, (when, aim_val) in enumerate(camera_keys):
        if to is not None and frm is not None:
            at = _toward(frm, to, ease((when - start) / CAMERA))
        frm = at if len(at) == len(aim_val) else aim_val if len(aim_val) == 2 else home
        to, start = aim_val, when
        next_when = camera_keys[idx + 1][0] if idx + 1 < len(camera_keys) else seconds
        r0 = when if frm == to else when + CAMERA
        r1 = min(next_when, seconds)
        if r0 <= r1 - 1e-6:
            out.append((idx, r0, r1, to))
    return out

def cut_at_rest(
    timeline: Timeline,
    drawings: dict[str, cast.Drawing] | None = None,
) -> list[tuple[float, str]]:
    """Return `(time, member)` for every shown member cut by the frame edge at any camera rest view.
    When `drawings` is given, also checks each non-screen drawing's full reach (part value pills,
    grown boxes, and numbered-part digits). Passing cuts during camera moves are ignored."""
    if timeline.seconds <= 0.0:
        return []
    n_frames = max(1, round(timeline.seconds * FPS))
    overlays = getattr(timeline, "overlays", ())
    value_font = _value_font(timeline.text_min)
    out: list[tuple[float, str]] = []
    for _, r0, r1, aim_val in _camera_rest_intervals(timeline.camera, timeline.seconds):
        views: tuple[View, ...] = aim_val if len(aim_val) == 2 else (aim_val,)
        tall = HEIGHT / len(views)
        f0 = max(0, math.ceil(r0 * FPS - 1e-6))
        f1 = min(n_frames - 1, math.floor(r1 * FPS + 1e-6))
        if f0 > f1:
            continue
        reported: set[str] = set()
        for fi in range(f0, f1 + 1):
            t = fi / FPS
            if overlays and any(ov.veil(t) >= 0.99 for ov in overlays):
                continue
            seen = scene(timeline, t)
            boxes = {a.id: b for a, b, _ in seen}
            for a, box, op in seen:
                if a.kind == "link" or op <= 0.05 or a.id in reported:
                    continue
                d = drawings.get(a.member) if drawings is not None and a.kind == "drawing" else None
                is_sc = a.is_screen or (d is not None and d.screen is not None)
                check_box = (
                    _reach(a, t, box, d, boxes, value_font=value_font, text_min=timeline.text_min)
                    if d is not None and d.screen is None
                    else box
                )
                for cx, cy, z in views:
                    if is_sc and z > 1.0 + 1e-4:
                        if box[0] <= cx <= box[0] + box[2] and box[1] <= cy <= box[1] + box[3]:
                            continue
                    vx, vy = WIDTH / (2.0 * z), tall / (2.0 * z)
                    if _cut_slack(check_box, cx, cy, vx, vy, 1.0 / z):
                        out.append((round(t, 2), a.id))
                        reported.add(a.id)
                        break
    out.sort(key=lambda item: (item[0], item[1]))
    return out

def _enforce_uncut_rests(
    keys: list[tuple[float, Aim]],
    seconds: float,
    tracks: Sequence[Actor],
    drawings: dict[str, cast.Drawing],
    look_style: cast.Look,
    *,
    value_font: int,
    text_min: int,
) -> list[tuple[float, Aim]]:
    """Ensure every non-home single-view camera rest holds all visible members wholly in or wholly out.
    Widens any rest view that cuts a member (using the smallest widening that clears all cuts across
    the rest interval) or returns to `home` if widening drops below `NEAR`."""
    home: View = (WIDTH / 2, HEIGHT / 2, 1.0)
    if not keys or seconds <= 0.0:
        return keys

    def _dedup(ks: list[tuple[float, Aim]]) -> list[tuple[float, Aim]]:
        clean: list[tuple[float, Aim]] = []
        prev: Aim = home
        for wt, am in ks:
            if am == prev:
                continue
            clean.append((wt, am))
            prev = am
        return clean

    cur = _dedup(keys)
    n_frames = max(1, round(seconds * FPS))
    look_tl = Timeline(seconds, (), (), look_style, tuple(tracks), text_min=text_min)

    for _ in range(len(cur) + 2):
        changed = False
        for key_idx, r0, r1, aim_val in _camera_rest_intervals(cur, seconds):
            if key_idx < 0 or len(aim_val) != 3:
                continue
            cx, cy, z = aim_val
            if abs(z - 1.0) <= 1e-4:
                continue
            f0 = max(0, math.ceil(r0 * FPS - 1e-6))
            f1 = min(n_frames - 1, math.floor(r1 * FPS + 1e-6))
            if f0 > f1:
                continue

            frame_boxes: list[list[Box]] = []
            any_cut = False
            vx0, vy0 = WIDTH / (2.0 * z), HEIGHT / (2.0 * z)
            for fi in range(f0, f1 + 1):
                t = fi / FPS
                seen = scene(look_tl, t)
                boxes = {a.id: b for a, b, _ in seen}
                row_b: list[Box] = []
                for a, box, op in seen:
                    if a.kind == "link" or op <= 0.05:
                        continue
                    d = drawings.get(a.member) if a.kind == "drawing" else None
                    is_sc = a.is_screen or (d is not None and d.screen is not None)
                    if is_sc and box[0] <= cx <= box[0] + box[2] and box[1] <= cy <= box[1] + box[3]:
                        continue
                    cb = (
                        _reach(a, t, box, d, boxes, value_font=value_font, text_min=text_min)
                        if d is not None and d.screen is None
                        else box
                    )
                    row_b.append(cb)
                    if not any_cut and _cut_slack(cb, cx, cy, vx0, vy0, 0.0):
                        any_cut = True
                frame_boxes.append(row_b)

            if not any_cut:
                continue

            framed: Box | None = None
            left0, right0 = cx - vx0, cx + vx0
            top0, bot0 = cy - vy0, cy + vy0
            for row_b in frame_boxes:
                for cb in row_b:
                    if not (cb[0] + cb[2] <= left0 or cb[0] >= right0 or cb[1] + cb[3] <= top0 or cb[1] >= bot0):
                        framed = cb if framed is None else _union(framed, cb)

            new_view: View = home
            if framed is not None:
                for _ in range(len(tracks) + 2):
                    ncx = framed[0] + framed[2] / 2.0
                    ncy = framed[1] + framed[3] / 2.0
                    nz = min(z, CLOSE, WIDTH * SAFE[0] / framed[2], HEIGHT * SAFE[1] / framed[3])
                    if nz < NEAR:
                        new_view = home
                        break
                    nvx, nvy = WIDTH / (2.0 * nz), HEIGHT / (2.0 * nz)
                    added = False
                    for row_b in frame_boxes:
                        for cb in row_b:
                            if _cut_slack(cb, ncx, ncy, nvx, nvy, 0.0):
                                framed = _union(framed, cb)
                                added = True
                    if not added:
                        new_view = (ncx, ncy, nz)
                        break

            cur[key_idx] = (cur[key_idx][0], new_view)
            changed = True
            break
        if not changed:
            break
        cur = _dedup(cur)
    return cur

SHOT_STEP = 1.02  # a window's close shot steps out by this, from the closest: fine enough to keep it close

SHOT_TRIES = 9    # centres tried on each axis at each step, the pointed parts' own first, then shifted

def _read_close(
    z: float,
    least: float,
    tall: float,
    hb: Box,
    core: Box,
    word_boxes: list[Box],
    others: list[Box],
) -> View | None:
    """The closest view of a window read close, from zoom z down to `least`, that keeps `core` (the pointed parts and
    their labels) whole, every other member wholly in or out, and cuts none of the window's `words`: at each step the
    centre on the parts first, then shifted as far as the parts and the window's edges allow. Where none cuts no word,
    the view that cuts the fewest (never the parts' own); None where the parts fit no view."""
    def spots(c: float, size: float, half: float, lo: float, span: float) -> list[float]:
        if 2 * half >= span:
            return [lo + span / 2]
        a, b = max(c + size - half, lo + half), min(c + half, lo + span - half)
        if a > b + 1e-6:
            return []
        mid = min(max(c + size / 2, a), b)
        return [mid] + [a + (b - a) * i / (SHOT_TRIES - 1) for i in range(SHOT_TRIES)]
    best: tuple[int, View] | None = None
    while z >= least:
        vx, vy = WIDTH / (2 * z), tall / (2 * z)
        xs, ys = spots(core[0], core[2], vx, hb[0], hb[2]), spots(core[1], core[3], vy, hb[1], hb[3])
        for cx, cy in sorted(((x, y) for x in xs for y in ys), key=lambda p: abs(p[0] - xs[0]) / vx + abs(p[1] - ys[0]) / vy):
            if any(_cut(o, cx, cy, vx, vy) for o in others):
                continue
            n = sum(_cut(w, cx, cy, vx, vy) for w in word_boxes)
            if n == 0:
                return cx, cy, z
            if best is None or n < best[0]:
                best = (n, (cx, cy, z))
        z /= SHOT_STEP
    return best[1] if best else None

def _ends_with_light(changes: tuple[direction.Direction, ...]) -> bool:
    """Whether the last Light or Move in `changes` is a Light."""
    last_is_light = False
    for c in changes:
        match c:
            case direction.Light():
                last_is_light = True
            case direction.Move():
                last_is_light = False
            case (
                direction.Pose()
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
    return last_is_light

def _camera(
    chapter: story.Chapter,
    spans: list[tuple[float, float]],
    onset: dict[int, tuple[float, float]],
    tracks: list[Actor],
    drawings: dict[str, cast.Drawing],
    wide: set[str],
    look_style: cast.Look,
    *,
    value_font: int = VALUE_FONT,
    text_min: int = TEXT_MIN,
    seconds: float | None = None,
) -> tuple[tuple[float, Aim], ...]:
    """Close shots, so a phone reads what a sentence is about: from where a beat points at a part or puts
    something in one, sentence by sentence, back to the whole stage for a newcomer, anything else, and the
    beat's rest. A shot frames its host (a wide one: the part and its neighbours; a screen: its fields, inside
    the window), every other member wholly in view or out, or is not taken. Fields of two windows are two such
    shots, a half of the frame each. The film ends on the whole stage: the last picture is the mechanism."""
    byid = {a.id: a for a in tracks}
    keys: list[tuple[float, Aim]] = []
    home: View = (WIDTH / 2, HEIGHT / 2, 1.0)
    look_tl = Timeline(0.0, (), (), look_style, tuple(tracks), text_min=text_min)

    # a view's centre on one axis, slid to stay inside [lo, lo + size]; centred when it is wider
    def within(c: float, half: float, lo: float, size: float) -> float:
        return lo + size / 2 if 2 * half >= size else min(max(c, lo + half), lo + size - half)

    def aim(t: float, host: str, parts: list[str], tall: float = HEIGHT) -> View | None:
        a = byid.get(host)
        if a is None:
            return None
        d = drawings.get(a.member)
        if d is None:
            return None
        seen = {o.id: (o, ob) for o, ob, _ in scene(look_tl, t)}
        boxes = {i: ob for i, (_, ob) in seen.items()}
        hb = boxes.get(host) or place(a, t)
        box, k, part = hb, hb[2] / d.box[2], parts[-1]
        close, least = CLOSE, NEAR
        core: Box | None = None
        if isinstance(d.screen, screens.Screen) and part in d.pivots:  # a screen is read: the fields and those around them, close
            x, y, w, h = functools.reduce(_union, (_extent(d, p) for p in parts))
            cxm, cym = SCREEN_CONTEXT
            box, close = (hb[0] + (x - cxm) * k, hb[1] + (y - cym) * k, (w + 2 * cxm) * k, (h + 2 * cym) * k), SCREEN_CLOSE
            ring = 3 * SCREEN_RING  # the ring round a part, its pad and its line, with room to spare
            core = (hb[0] + x * k - ring, hb[1] + y * k - ring, w * k + 2 * ring, h * k + 2 * ring)  # what must be whole: the pointed parts, labels, rings
            least = max(NEAR, SCREEN_SCALE / k)
        elif text_min <= TEXT_MIN and host in wide and part in d.pivots:  # the part with a neighbour each side, the host's whole height
            sib = sorted((p for p in d.nesting if d.nesting[p] == d.nesting.get(part, "")), key=lambda p: d.pivots[p][0])
            i = sib.index(part) if part in sib else 0
            ext = [_extent(d, p) for p in sib[max(0, i - 1):i + 2]] or [_extent(d, part)]
            x0, x1 = min(e[0] for e in ext), max(e[0] + e[2] for e in ext)
            box = (hb[0] + (x0 - d.box[0]) * k, hb[1], (x1 - x0) * k, hb[3])
        inside = {host}
        for i, (o, ob) in seen.items():  # what rests in it is part of the shot
            dock_to = _docked_to(o, t)
            if dock_to is not None and str(dock_to.host) == host and (text_min > TEXT_MIN or host not in wide or str(dock_to) == f"{host}.{part}"):
                od = drawings.get(o.member) if o.kind == "drawing" else None
                oreach = _reach(o, t, ob, od, boxes, value_font=value_font, text_min=text_min) if od is not None else ob
                box = _union(box, oreach)
                inside.add(i)
                if core is not None:
                    core = _union(core, oreach)
        if (text_min > TEXT_MIN or host not in wide) and d.screen is None:
            box = _union(box, _reach(a, t, hb, d, boxes, value_font=value_font, text_min=text_min))
        if text_min > TEXT_MIN:
            others: list[Box] = []
            for i, (o, ob) in seen.items():
                if i in inside or o.kind == "link":
                    continue
                od = drawings.get(o.member) if o.kind == "drawing" else None
                others.append(
                    _reach(o, t, ob, od, boxes, value_font=value_font, text_min=text_min)
                    if od is not None and od.screen is None
                    else ob
                )
        else:
            others = [ob for i, (o, ob) in seen.items() if i not in inside and o.kind != "link"]
        if isinstance(d.screen, screens.Screen) and core is not None and tall == HEIGHT:  # a half of a split frames as before
            cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
            z = min(close, WIDTH * SAFE[0] / box[2], tall * SAFE[1] / box[3])
            word_boxes = [(hb[0] + (x - d.box[0]) * k, hb[1] + (y - d.box[1]) * k, w * k, h * k)
                          for x, y, w, h in screens.texts(d.screen, {p: v for s, p, v in a.fills if s <= t or p in parts})]
            return _read_close(z, least, tall, hb, core, word_boxes, others)
        if text_min > TEXT_MIN and d.screen is None:
            framed = box
            while True:
                cx, cy = framed[0] + framed[2] / 2.0, framed[1] + framed[3] / 2.0
                z = min(close, WIDTH * SAFE[0] / framed[2], tall * SAFE[1] / framed[3])
                if z < least:
                    return None
                vx, vy = WIDTH / (2.0 * z), tall / (2.0 * z)
                cut_obs = [ob for ob in others if _cut_slack(ob, cx, cy, vx, vy, 0.0)]
                if not cut_obs:
                    return cx, cy, z
                for ob in cut_obs:
                    framed = _union(framed, ob)
        cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
        z = min(close, WIDTH * SAFE[0] / box[2], tall * SAFE[1] / box[3])  # framed as the stage frames its arrangement
        while z >= least:
            vx, vy = WIDTH / (2 * z), tall / (2 * z)
            if d.screen is not None:  # a window seen close fills the view: no paper past its edge while it goes on
                cx, cy = within(cx, vx, hb[0], hb[2]), within(cy, vy, hb[1], hb[3])
            if not any(_cut(ob, cx, cy, vx, vy) for ob in others):
                return cx, cy, z
            z /= 1.04  # a wider view, until whoever was cut is wholly in it
        return None

    def is_screen(h: str) -> bool:
        a = byid.get(h)
        if a is None:
            return False
        d = drawings.get(a.member)
        return d is not None and isinstance(d.screen, screens.Screen)

    def hit(k: int) -> dict[str, tuple[tuple[float, str], ...]] | None:
        """{host: ((when, part), ...)} for a sentence about one host's part (a drawing's last; a screen's every
        field) or an arrival in one, with that host's poses, or about fields of two windows; else None."""
        cs = chapter.sentences[k].changes
        hs: list[tuple[float, str, str]] = []
        all_light = True
        movers: set[str] = set()
        for c in cs:
            match c:
                case direction.Light(who=who, part=part):
                    hs.append((onset[id(c)][1], str(who), str(part)))
                case direction.Move(who=who, to=to):
                    all_light = False
                    movers.add(str(who))
                    match to:
                        case direction.Target(host=host, part=part):
                            if part is not None:
                                hs.append((onset[id(c)][1], str(host), str(part)))
                        case direction.Home():
                            pass
                        case _ as never:
                            assert_never(never)
                case (
                    direction.Pose()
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
                    all_light = False
                case _ as never:
                    assert_never(never)
        if not hs or k == len(chapter.sentences) - 1:
            return None
        out = {h: tuple((t, p) for t, o, p in hs if o == h) for _, h, _ in hs}
        if len(out) == 2 and all(is_screen(h) for h in out) and all_light:
            return out
        last_host = hs[-1][1]
        ok = True
        for c in cs:
            match c:
                case direction.Light(who=who):
                    if str(who) != last_host:
                        ok = False
                case direction.Move(to=to):
                    match to:
                        case direction.Target(host=host):
                            if str(host) != last_host:
                                ok = False
                        case direction.Home():
                            ok = False
                        case _ as never:
                            assert_never(never)
                case direction.Pose(who=who):
                    if str(who) != last_host and str(who) not in movers:
                        ok = False
                case (
                    direction.Link()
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
                    ok = False
                case _ as never:
                    assert_never(never)
        on_screen = is_screen(last_host)  # an arrival in a window is seen on the whole stage
        if not ok or (on_screen and movers):
            return None
        return out if on_screen else {last_host: ((hs[-1][0], hs[-1][2]),)}

    def shots(
        k: int,
        about: dict[str, tuple[tuple[float, str], ...]],
        last: tuple[float, Aim] | None,
    ) -> list[tuple[float, Aim | None]]:
        """A drawing's shot sets off once its change has landed. A screen's moves in the pause before its sentence
        with whatever glides there, to where that ends: both fields if they fit, else each in turn lit for READ,
        else none. A split is cut to once both windows rest (from the whole stage, if something glides first)."""
        (host, fields), *_ = about.items()
        if not is_screen(host):
            t_aim = fields[-1][0] + LAND + CAMERA if text_min > TEXT_MIN else fields[-1][0] + CAMERA
            return [(fields[-1][0] + LAND, aim(t_aim, host, [fields[-1][1]]))]  # after it lands
        ps = max(spans[k][0] - GAP + 0.05, last[0] if last else 0.0)
        glide = [m for a in tracks for m in a.moves if m.t1 > ps - 0.05 and m.t0 < spans[k][1]]
        travel = 0.0 if len(about) == 2 else CAMERA
        t = max([ps] + [m.t1 - travel for m in glide] + [byid[h].enter + ENTER - travel for h in about])
        pre: list[tuple[float, Aim | None]] = [(ps, home)] if last and last[1] != home and any(m.t0 < t - 1e-6 for m in glide) else []
        if len(about) == 2:
            raw_halves = [(place(byid[h], t)[1], aim(t, h, [p for _, p in fs], HEIGHT / 2)) for h, fs in about.items()]
            if t + CAMERA < spans[k][1] and all(v is not None for _, v in raw_halves):
                valid = sorted((y, v) for y, v in raw_halves if v is not None)
                return [*pre, (t, (valid[0][1], valid[1][1]))]
            return []
        if both := aim(t + CAMERA, host, [p for _, p in fields]):
            return [*pre, (t, both)]
        (t1, p1), (t2, p2) = fields[0], fields[-1]
        later = max(t2 - CAMERA, max(t1 + FADE, t + CAMERA) + READ)  # the second, once the first has been read
        one, two = aim(t + CAMERA, host, [p1]), aim(later + CAMERA, host, [p2])
        held = p1 != p2 and spans[k][1] - max(t2 + FADE, later + CAMERA) >= READ
        return [*pre, (t, one), (later, two)] if one is not None and two is not None and held else []

    ss = chapter.sentences
    first = {a: k for k in reversed(range(len(ss))) for c in ss[k].changes for a in _named(c)}
    for b in range(len(chapter.beats)):
        ks = [k for k, s in enumerate(ss) if s.beat == b]
        hits: dict[int, dict[str, tuple[tuple[float, str], ...]]] = {k: h for k in ks if (h := hit(k)) is not None}
        if not hits:
            continue
        k0 = next((k for k in hits if _ends_with_light(ss[k].changes)), min(hits))
        out: list[tuple[float, Aim]] = []
        on: dict[str, tuple[tuple[float, str], ...]] | None = None
        ended = False
        host: set[str] = set(hits[k0])  # the beat's keys; the shot's hosts, while there is one
        for k in ks[ks.index(k0):]:
            h = hits.get(k)
            home_: list[tuple[float, Aim]] = [(max(spans[k][0] - GAP + 0.05, out[-1][0] if out else 0.0), home)]
            sc = h is not None and all(is_screen(x) for x in h)
            new = k != k0 and any(first[a] == k for c in ss[k].changes for a in _named(c) if a in first)
            stop = new or (k != k0 and set(h or ()) != host and (bool(ss[k].changes) or k == len(ss) - 1))
            if on is not None and new:  # a newcomer needs the whole stage to arrive on
                out = out + home_
                on = None
            ended = ended or stop  # and after that only a screen's fields are read close again in this beat
            mine: list[tuple[float, Aim]] = (
                [(t, a) for t, a in shots(k, h, out[-1] if out else None) if a is not None]
                if h is not None and (sc or not ended)
                else []
            )
            if on is not None and (stop or len(on) == 2 or (sc and not mine)) and not (mine and sc and all(is_screen(x) for x in on)):
                out = out + home_
                on = None  # anything else is about the whole stage again; a split ends with its sentence
            if mine:
                assert h is not None
                out = out + mine
                on, host = h, set(h)
        if on is not None:  # the end is held on the whole stage
            out.append((spans[ks[-1]][1] + (0.05 if len(on) == 2 or b + 1 == len(chapter.beats) else REST * 0.6), home))
        keys += out
    sorted_keys = sorted(keys, key=lambda e: e[0])
    if text_min > TEXT_MIN:
        eff_seconds = seconds if seconds is not None else max((e for _, e in spans), default=0.0) + REST
        sorted_keys = _enforce_uncut_rests(
            sorted_keys, eff_seconds, tracks, drawings, look_style,
            value_font=value_font, text_min=text_min,
        )
    return tuple(sorted_keys)

def camera(timeline: Timeline, t: float) -> Aim:
    """The camera at time t: centre and zoom, eased from where it was toward each new aim over CAMERA; or two
    of them, a half of the frame each. Into two halves it cuts, and out of them to the whole stage, moving on from
    there: no type is seen at two sizes at once."""
    at: Aim = (WIDTH / 2, HEIGHT / 2, 1.0)
    frm: Aim | None = None
    to: Aim | None = None
    start = 0.0
    for when, aim in timeline.camera:
        if when > t + EPS:
            break
        if to is not None and frm is not None:  # a new aim before the last was reached starts from where the camera is
            at = _toward(frm, to, ease((when - start) / CAMERA))
        frm = at if len(at) == len(aim) else aim if len(aim) == 2 else (WIDTH / 2, HEIGHT / 2, 1.0)
        to, start = aim, when
    return at if to is None or frm is None else _toward(frm, to, ease((t - start) / CAMERA))

def _toward_view(p: View, q: View, u: float) -> View:
    return (p[0] + (q[0] - p[0]) * u, p[1] + (q[1] - p[1]) * u, p[2] + (q[2] - p[2]) * u)

def _toward(p: Aim, q: Aim, u: float) -> Aim:
    if len(p) == 2 and len(q) == 2:
        return (_toward_view(p[0], q[0], u), _toward_view(p[1], q[1], u))
    assert len(p) == 3 and len(q) == 3
    return _toward_view(p, q, u)

def _touch(d: cast.Drawing, part: str, md: cast.Drawing, tip: str, x0: float, y0: float, k: float, size: float) -> PosePoint:
    """A pointer on a part: the far end of its tip (the part its plan names) on the part's near edge, its
    body outside the part, at its least size. It points up, down, left or right, as it is drawn."""
    px, py, pw, ph = _extent(d, part) if part else d.box
    tx, ty, tw, th = _extent(md, tip) if tip in md.pivots else md.box
    cx, cy = md.box[0] + md.box[2] / 2, md.box[1] + md.box[3] / 2
    ends = [((tx + tw / 2, ty), (0, -1)), ((tx + tw / 2, ty + th), (0, 1)), ((tx, ty + th / 2), (-1, 0)), ((tx + tw, ty + th / 2), (1, 0))]
    (ex, ey), (ux, uy) = max(ends, key=lambda e: math.hypot(e[0][0] - cx, e[0][1] - cy))
    gx = x0 + (px + pw / 2 * (1 - ux) - d.box[0]) * k  # the part's edge facing the pointer, in px
    gy = y0 + (py + ph / 2 * (1 - uy) - d.box[1]) * k
    mk = size / md.box[2]
    return _framed(gx - (ex - cx) * mk, gy - (ey - cy) * mk, size, md.box[3] / md.box[2])

def _framed(x: float, y: float, w: float, aspect: float) -> PosePoint:
    """A resting place nudged wholly into the frame: one at the floor's size in a part at its host's
    edge would otherwise hang out of the picture."""
    h = w * aspect
    return (min(max(x, w / 2), WIDTH - w / 2), min(max(y, h / 2), HEIGHT - h / 2), w)

def _type(
    code: story.Code,
    first: int,
    last: int,
    start_frame: int,
    rel_t0: float,
    rel_t1: float,
    typed: tuple[tuple[int, ...], ...] | None,
    rnd: random.Random,
    keys: list[float],
) -> tuple[tuple[int, ...], ...]:
    """Frames on which each character of the lines appears: a person's rhythm from a seed, sped up
    only as much as the sentence needs, computed relative to `start_frame` so shifts by whole frames
    never change the rhythm. Each shown character is one key, on a frame of its own."""
    rows = range(first - 1, last)
    typed_buf: list[list[int]] = [list(r) for r in typed] if typed is not None and typed else [[] for _ in code.lines]
    steps: list[tuple[int, float, bool]] = []  # (row, weight, is a key)
    for r in rows:
        text, typed_buf[r] = code.lines[r], []
        indent = len(text) - len(text.lstrip())
        for i, ch in enumerate(text):
            if i < indent or ch == " ":  # indentation comes with the first character; a space is silent
                steps.append((r, 0.0 if i < indent else TYPE_SPACE, False))
            else:
                pause = TYPE_PAUSE if i == len(text) - 1 or ch in ",:;.)" else 1.0
                steps.append((r, rnd.uniform(1 - TYPE_JITTER, 1 + TYPE_JITTER) * pause, True))
    pace = min(TYPE_PACE, (rel_t1 - rel_t0) / max(1e-9, sum(w for _, w, _ in steps)))
    t, last_frame = rel_t0, math.ceil(rel_t0 * FPS - EPS) - 1
    waiting: list[int] = []
    for r, w, key in steps:
        waiting.append(r)
        if key:
            last_frame = max(last_frame + 1, math.ceil(t * FPS - EPS))
            frame_idx = start_frame + last_frame
            keys.append(frame_idx / FPS)
            for rr in waiting:
                typed_buf[rr].append(frame_idx)
            waiting = []
        t += w * pace
    for rr in waiting:
        typed_buf[rr].append(start_frame + last_frame)
    return tuple(tuple(r) for r in typed_buf)
