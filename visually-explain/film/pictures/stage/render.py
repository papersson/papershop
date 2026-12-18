"""SVG frame, member, screen, code, pill, link, and standing window rendering."""
from __future__ import annotations

import bisect
import dataclasses
import functools
import math
import re
from collections.abc import Callable, Sequence
from xml.sax.saxutils import escape

from ... import cast, screens, story

from .framing import camera
from .geometry import (
    _actor_label_screen_boxes,
    _extent,
    _numbered_parts,
    _overlaps,
    _part_box,
    _part_pill_boxes,
    _part_value_placements,
    _shown_numbered_parts,
    _union,
)
from .layout import _code_rows
from .model import (
    Actor,
    Box,
    CODE_GUTTER,
    CODE_LINE,
    CODE_PAD,
    CODE_SEEN,
    CUT,
    ENTER,
    EPS,
    EXIT,
    FADE,
    FLOOR,
    FPS,
    HEIGHT,
    LINE,
    LINE_MIN,
    LINK,
    LINK_CLEAR,
    LINK_WIDTH,
    MARK,
    MONO,
    NUMBER_FONT,
    PATCH,
    RING,
    RISE,
    SCREEN_RING,
    STRONG_FILL,
    STRONG_TEXT,
    Standing,
    TEXT_MIN,
    TYPE_FIELD,
    Timeline,
    UNDERLINE,
    VALUE_FONT,
    VEIL_POINTED,
    VEIL_QUIET,
    View,
    WIDTH,
    _number_font,
    _value_font,
    _window,
    ease,
)
from .moment import (
    _docked_to,
    _in_label_value,
    _key_text,
    _label_font,
    _label_words,
    _pointed,
    _under,
    docked,
    light,
    presence,
    scene,
    shifts,
)


OUTLINE = 36  # grey levels a window's outline must stand off the paper to be declared: the test sees a step of more

              # than 24 on its limited-range grey copy (219 levels for our 255), with room for the encoder's noise
INSET = 8  # px a declared window keeps inside the frame, and inside its half of a split (verifier/INTERFACE.md)

STRAIGHT = 4.0  # px, at the most, a loose entry's straight line puts any point of the window that can be seen from where

             # it is drawn, on any frame the entry covers: "a few pixels". The camera's eased zoom curves the most (a
             # label at the view's edge travels 1300 px in 1.1 s), so there a piece is a frame or two; at 2 px a minute
             # with two windows (the loan fixture) took 344 entries, at 4 px 218
SEEN = 0.0  # a window drawn at more than this opacity is declared: the test's reader (tesseract, which sets its own

            # threshold on each frame) read 16 of the loan desk's label words at 0.0115, one frame into its fade


def _round_box(b: Box) -> Box:
    return (round(b[0], 1), round(b[1], 1), round(b[2], 1), round(b[3], 1))

def _standing_base(timeline: Timeline, drawings: dict[str, cast.Drawing]) -> list[Standing]:
    """A window (a screen) declared for all the time any of it can be read on screen (verifier/INTERFACE.md and
    the close-shot interface): (id, from, to, box, view, box at `to` or None), shown from `from` up to but not at
    `to`, each box its outline on the 1920x1080 frame as drawn, rising into place included, as if the frame had no
    edge. Whole: still for a tenth of a second or more, INSET inside its view (the whole frame, view None, or one
    half of a split), its outline strong enough to be seen. Loose, anything else (a close shot, the window or the
    camera moving, the window coming, going or quiet): pieces in which the box goes in a straight line, each as
    long as keeps that line within STRAIGHT px of the drawn box, its view the part of the frame (or of its half) the
    window covers over the piece."""
    if not any(getattr(drawings.get(a.member), "screen", None) is not None for a in timeline.tracks if a.kind == "drawing"):
        return []  # nothing to declare, and nothing more to do for a film without a window
    seen: dict[tuple[str, int, int], dict[int, tuple[Box, bool]]] = {}  # (id, half, halves) -> {frame: (box, whole)}
    for i in range(round(timeline.seconds * FPS)):
        t = i / FPS
        aim = camera(timeline, t)
        views: tuple[View, ...] = aim if len(aim) == 2 else (aim,)
        tall = HEIGHT / len(views)
        for a, box, op in scene(timeline, t):
            d = drawings.get(a.member)
            if a.kind != "drawing" or d is None or not isinstance(d.screen, screens.Screen) or op <= SEEN:
                continue
            level = max((_window(t, s, e) for s, e, _, _ in a.points if s - FADE < t < e + FADE), default=0.0)
            strong = outline_step(timeline.look, d.screen.app, a, t, op, level) >= OUTLINE
            rise = RISE * (1 - ease((t - a.enter) / ENTER))
            for j, (cx, cy, z) in enumerate(views):
                b = (WIDTH / 2 + (box[0] - cx) * z, j * tall + tall / 2 + (box[1] + rise - cy) * z, box[2] * z, box[3] * z)
                if not _overlaps(b, (0.0, j * tall, float(WIDTH), tall)):
                    continue
                whole = strong and b[0] >= INSET and b[0] + b[2] <= WIDTH - INSET and b[1] >= j * tall + INSET \
                    and b[1] + b[3] <= (j + 1) * tall - INSET
                seen.setdefault((a.id, j, len(views)), {})[i] = (b, whole)
    out: list[Standing] = []
    for (who, j, n), frames_ in seen.items():
        half: Box = (0.0, j * HEIGHT / n, float(WIDTH), HEIGHT / n)
        view: Box | None = half if n == 2 else None
        idx = sorted(frames_)
        k = 0
        while k < len(idx):  # runs of consecutive frames
            e = k
            while e + 1 < len(idx) and idx[e + 1] == idx[e] + 1:
                e += 1
            run = idx[k:e + 1]

            def box_at(frame_i: int) -> Box:
                return frames_[frame_i][0] if frame_i in frames_ else _ahead(frames_, frame_i)

            loose: list[int] = []
            m = 0
            while m < len(run):  # whole stretches: still, whole and strong for a tenth of a second or more
                q = m
                while q + 1 < len(run) and frames_[run[m]][1] and frames_[run[q + 1]][1] and \
                        max(abs(p - r) for p, r in zip(box_at(run[m]), box_at(run[q + 1]))) <= 1.0:
                    q += 1
                if frames_[run[m]][1] and q - m + 1 >= 3:
                    out.append((who, run[m] / FPS, (run[q] + 1) / FPS, _round_box(box_at(run[m])), view, None))
                else:
                    loose += run[m:q + 1]
                m = q + 1
            for piece in _lines(loose, box_at, half):
                a_f, b_f = piece[0], piece[-1] + 1
                frm, to = box_at(a_f), box_at(b_f)
                still = max(abs(p - r) for p, r in zip(frm, to)) <= 0.05
                x0, y0 = max(min(frm[0], to[0]), half[0]), max(min(frm[1], to[1]), half[1])
                x1 = min(max(frm[0] + frm[2], to[0] + to[2]), half[0] + half[2])
                y1 = min(max(frm[1] + frm[3], to[1] + to[3]), half[1] + half[3])
                out.append((who, a_f / FPS, b_f / FPS, _round_box(frm),
                            _round_box((x0, y0, x1 - x0, y1 - y0)), None if still else _round_box(to)))
            k = e + 1
    return sorted(out, key=lambda e: (e[1], e[0]))

def _luma(c: str) -> float:
    return 0.299 * int(c[1:3], 16) + 0.587 * int(c[3:5], 16) + 0.114 * int(c[5:7], 16)

def outline_step(look: cast.Look, app: str, a: Actor, t: float, op: float, level: float) -> float:
    """Grey levels between the ground and a window's frame as drawn at t (its frame line is the least of what
    stands off the ground at its edge; the body inside it stands off more): faded on a light ground, under its
    veil on a dark one. The ground keeps the look's own colour through every shot."""
    frame = screens.PALETTES[app]["frame"]
    assert isinstance(frame, str)
    if dark(look):  # the frame line, veiled with the window, against the ground
        shown, over_rest, over_all = veils(a, t, op, level, look)
        grey = cast.veil(look.colours["paper"])
        line = cast._mix(cast._mix(frame, grey, over_rest), grey, over_all)
        return shown * abs(_luma(look.colours["paper"]) - _luma(line))
    return op * (1 - (1 - _pointed(look)) * level) * abs(_luma(look.colours["paper"]) - _luma(frame))

def _ahead(frames_: dict[int, tuple[Box, bool]], i: int) -> Box:
    """The box one frame past the last one drawn: where the line it was on puts it."""
    last, before = frames_[i - 1][0], frames_.get(i - 2, frames_[i - 1])[0]
    return (2 * last[0] - before[0], 2 * last[1] - before[1], 2 * last[2] - before[2], 2 * last[3] - before[3])

def _lines(frames_: list[int], box: Callable[[int], Box], half: Box) -> list[list[int]]:
    """Consecutive frames cut into pieces, each as long as a straight line from its first box to the box just past
    its last puts every point of the window seen on a frame of it within STRAIGHT px of where it is drawn."""
    out: list[list[int]] = []
    k = 0
    while k < len(frames_):
        e = k
        while e + 1 < len(frames_) and frames_[e + 1] == frames_[e] + 1 and _straight(frames_[k:e + 2], box, half):
            e += 1
        out.append(frames_[k:e + 1])
        k = e + 1
    return out

def _straight(piece: list[int], box: Callable[[int], Box], half: Box) -> bool:
    a, b = piece[0], piece[-1] + 1
    frm, to = box(a), box(b)
    return all(
        _off(
            (
                frm[0] + (to[0] - frm[0]) * (i - a) / (b - a),
                frm[1] + (to[1] - frm[1]) * (i - a) / (b - a),
                frm[2] + (to[2] - frm[2]) * (i - a) / (b - a),
                frm[3] + (to[3] - frm[3]) * (i - a) / (b - a),
            ),
            box(i),
            half,
        ) <= STRAIGHT
        for i in piece
    )

def _off(said: Box, drawn: Box, half: Box) -> float:
    """How far, in px, a point of the window that can be seen (inside `half`) is put by the declared box from where
    the drawn box has it: what a label read on screen is checked against. A zoom moves the box's edges far past the
    frame much faster than anything that can be read."""
    worst = 0.0
    for k in (0, 1):  # across, then down
        x, w, lo, hi = drawn[k], drawn[k + 2], half[k], half[k] + half[k + 2]
        for edge in (max(x, lo), min(x + w, hi)):  # the seen part's ends, as shares of the drawn box
            u = (edge - x) / w if w else 0.0
            worst = max(worst, abs(said[k] + u * said[k + 2] - edge))
    return worst

# The frame ----------------------------------------------------------------------------------------

def still(timeline: Timeline, k: int) -> tuple[Timeline, int]:
    """Sentence k's still, as (timeline, frame) for `frame`: the picture the sentence leaves behind, at its last
    word or once its own changes have landed if that is later, with its rings still lit and nothing of a later
    sentence begun. Where the film gets there before the next sentence sets off, this is the film's own frame
    but for the rings; where it does not, the frame is drawn from the timeline stopped where the next begins."""
    fps = timeline.fps
    b, n = timeline.sentences[k][1], round(timeline.seconds * fps)
    landed, _, started = timeline.rests[k][:3] if timeline.rests else (b, b, b)
    # A later sentence may set off before this one's last change does (its light, a newcomer's entrance, the
    # room made for it): its light is told apart by when it is reached, after these words; the rest by time.
    stop = max(min((r[1] for r in timeline.rests[k + 1:]), default=math.inf), started + 1e-3)
    i = min(max(math.floor(b * fps + EPS), math.ceil(landed * fps - 1e-6)), n - 1)
    return timeline.stopped(stop, b, i), i

def _frame_base(timeline: Timeline, drawings: dict[str, cast.Drawing], i: int, *,
                matching: bool = True, keyed: bool = False) -> str:
    """Frame i as an SVG document of WIDTH x HEIGHT: the stage through the camera, or through its two
    views, one above the other, each drawing only what it shows."""
    fps = timeline.fps
    t, look = i / fps, timeline.look
    i_30 = math.floor(t * FPS + EPS) if fps != FPS else i
    if matching:
        from .. import continuity
        active = [(a.id, s) for a in timeline.tracks for s in
                  [*(s for s, _, _ in a.values if any(p < s for p, _, _ in a.values)),
                   *(s for s, _, part, v in a.points if v and any(p < s and q == part and old for p, _, q, old in a.points)),
                   *(s for s, part, _ in a.fills if any(p < s and q == part for p, q, _ in a.fills))]
                  if s <= t < s + FADE]
        if active:
            canvas = _frame_base(timeline, drawings, i, matching=False, keyed=keyed)
            for who, start in sorted(set(active)):
                before = tuple(dataclasses.replace(a,
                    values=tuple(v for v in a.values if v[0] != start),
                    points=tuple((s, e, p, v if s != start else "") for s, e, p, v in a.points),
                    fills=tuple(v for v in a.fills if v[0] != start)) if a.id == who else a for a in timeline.tracks)
                after = tuple(dataclasses.replace(a,
                    values=tuple((s - FADE if s == start else s, e, v) for s, e, v in a.values),
                    points=tuple((s - FADE if s == start else s, e, p, v) for s, e, p, v in a.points),
                    fills=tuple((s - TYPE_FIELD if s == start else s, p, v) for s, p, v in a.fills)) if a.id == who else a for a in timeline.tracks)
                old = _frame_base(dataclasses.replace(timeline, tracks=before), drawings, i, matching=False, keyed=keyed)
                new = _frame_base(dataclasses.replace(timeline, tracks=after), drawings, i, matching=False, keyed=keyed)
                canvas = continuity.rewrite(old, new, (t - start) / FADE, canvas)
            return canvas
    seen, aim = scene(timeline, t), camera(timeline, t)
    views: tuple[View, ...] = aim if len(aim) == 2 else (aim,)
    out: list[str] = []
    for j, (cx, cy, z) in enumerate(views):
        tall = HEIGHT / len(views)
        sight = (cx - WIDTH / (2 * z), cy - tall / (2 * z), WIDTH / z, tall / z)  # the stage this view shows
        here = [e for e in seen if len(views) == 1 or _overlaps(e[1], sight)]
        boxes = {a.id: b for a, b, _ in here}
        body = [_link(a, t, boxes[a.ends[0]], boxes[a.ends[1]], look.colours) for a in timeline.tracks
                if a.kind == "link" and len(a.ends) == 2 and a.ends[0] in boxes and a.ends[1] in boxes]  # under what they join
        top: list[str] = []
        taken: list[Box] = []  # values: over everything, so what comes to rest in a member never covers its words;
        value_font = _value_font(timeline.text_min)
        number_font = _number_font(timeline.text_min)
        is_hold = any(hs - EPS <= t <= he + EPS for hs, he in timeline.hold_spans)
        for a, box, op in here:  # taken: where parts' words already are, so others step round them
            first = len(top)
            svg = (_code(a, t, i_30, box, op, look.colours, look, text_min=timeline.text_min) if a.kind == "code" else
                   _member(a, t, box, op, drawings[a.member], look, boxes, top, sight, taken,
                           value_font=value_font, number_font=number_font, text_min=timeline.text_min,
                           is_hold=is_hold))
            if keyed:
                # The seam needs stable identities even when a sibling enters earlier in paint order.
                prefix = f"@stage/{j}/{escape(a.id)}"
                svg = _key_text(svg, prefix)
                for k in range(first, len(top)):
                    top[k] = _key_text(top[k], f"{prefix}/pill/{k - first}")
            body.append(svg)
        if len(views) == 2:
            out.append(f'<svg x="0" y="{j * tall:.0f}" width="{WIDTH}" height="{tall:.0f}" viewBox="{sight[0]:.2f} '
                       f'{sight[1]:.2f} {sight[2]:.2f} {sight[3]:.2f}">{"".join(body + top)}</svg>')
        else:
            view = (f'<g transform="translate({WIDTH / 2} {HEIGHT / 2}) scale({z:.4f}) translate({-cx:.2f} {-cy:.2f})">', "</g>") \
                if abs(z - 1) > 1e-4 else ("", "")
            out.append(view[0] + "".join(body + top) + view[1])
    if len(views) == 2:  # the line between the halves
        out.append(f'<rect x="0" y="{HEIGHT / 2 - LINE_MIN:.1f}" width="{WIDTH}" height="{2 * LINE_MIN:.1f}" fill="{look.colours["ink"]}"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
            f'viewBox="0 0 {WIDTH} {HEIGHT}"><rect width="{WIDTH}" height="{HEIGHT}" fill="{look.colours["paper"]}"/>'
            + "".join(out) + "</svg>")

_CLOSED_SHAPE = re.compile(r"<(rect|ellipse|polygon|path)\b([^>]*?)/>")

def _knockout_svg(svg: str, paper: str) -> str:
    """Make every closed shape in a paper-coloured silhouette opaque in `paper` so a host's
    outline underneath never bleeds through a resting guest (even when dimmed or unfilled)."""
    def _fill_closed(m: re.Match[str]) -> str:
        tag, attrs = m.group(1), m.group(2)
        if 'stroke-opacity="' in attrs:
            return m.group(0)
        if tag == "path":
            dm = re.search(r'\bd="([^"]*)"', attrs)
            if dm is None or not re.search(r"[Zz]", dm.group(1)):
                return m.group(0)
        if 'fill="none"' in attrs:
            attrs = attrs.replace('fill="none"', f'fill="{paper}"', 1)
        elif 'fill="' not in attrs:
            attrs = f'{attrs} fill="{paper}"'
        if 'stroke="none"' in attrs:
            attrs = attrs.replace('stroke="none"', f'stroke="{paper}"', 1)
        return f"<{tag}{attrs}/>"
    return _CLOSED_SHAPE.sub(_fill_closed, svg.replace('stroke="none"', f'stroke="{paper}"'))

def _member(
    a: Actor,
    t: float,
    box: Box,
    op: float,
    d: cast.Drawing,
    look: cast.Look,
    boxes: dict[str, Box] | None = None,
    top: list[str] | None = None,
    sight: Box | None = None,
    taken: list[Box] | None = None,
    *,
    value_font: int = VALUE_FONT,
    number_font: int = NUMBER_FONT,
    text_min: int = TEXT_MIN,
    is_hold: bool = False,
) -> str:
    """A drawing placed in its box at the film's one line width, with what it points at, its numbered
    parts, its words in its label, its parts' words inside their boxes or beside them, and a value under a member with no label."""
    k = box[2] / d.box[2]
    if d.screen is not None:
        return _screen(a, t, box, op, d, look, k, sight)
    px = max(look.stroke * LINE, LINE_MIN / cast.THIN / (1 - 0.3 * look.wobble))  # scale the drawing, not its line; a thin line too stays visible
    small = min([1.0] + [q.scale for pose in d.poses.values() for q in pose.values()])  # a pose that shrinks a part thins its line
    look = dataclasses.replace(look, stroke=math.ceil(px / k / small / 0.05) * 0.05)
    sh = shifts(a, t, d)
    at = f'translate({box[0]:.2f} {box[1] + RISE * (1 - ease((t - a.enter) / ENTER)):.2f}) scale({k:.4f}) ' \
         f'translate({-d.box[0]:.2f} {-d.box[1]:.2f})'
    point = next(((p, _window(t, s, e)) for s, e, p, v in a.points if s - FADE < t < e + FADE), None)
    rest = op * (1 - (1 - _pointed(look)) * point[1]) if point else op
    words, taken = _label_words(a, t, d, text_min=text_min) if d.label else None, [] if taken is None else taken
    numbered = _numbered_parts(d)
    numbered_set = frozenset(numbered)
    shown = presence(a, t)
    strong = "strong" in look.ways
    val_end_map = dict(a.value_ends) if strong else {}
    mem_g = rest / shown if shown > 0 else 1.0

    def _part_active(part_name: str) -> float:
        if is_hold:
            return 1.0
        best = 0.0
        for s_p, e_p, p_p, _ in a.points:
            if p_p != part_name:
                continue
            eff_e = e_p if e_p > 0 else val_end_map.get(s_p, math.inf)
            if s_p - FADE < t < eff_e + FADE:
                best = max(best, _window(t, s_p, eff_e))
        return best

    placements = _part_value_placements(a, t, d, box, text_min, sh)
    part_texts: dict[str, tuple[float, float, float, float, str, float, str]] = {
        pl.part: (
            pl.box.box[0],
            pl.box.box[1],
            pl.box.box[2],
            pl.box.box[3],
            pl.text,
            pl.u * (_strong_val_scale(_part_active(pl.part), mem_g, look) if strong else 1.0),
            pl.box.fill,
        )
        for pl in placements
        if pl.inside and pl.box is not None
    }
    hide_shapes: dict[str, frozenset[int]] = {
        pl.part: frozenset({pl.box.shape_idx})
        for pl in placements
        if not pl.inside and not pl.unfit and pl.box is not None and pl.part not in numbered_set
    }
    box_ov_lists: dict[str, dict[int, Box]] = {}
    for pl in placements:
        if pl.inside and pl.grown and pl.box is not None:
            box_ov_lists.setdefault(pl.part, {})[pl.box.shape_idx] = pl.box.box
            for ov_part, ov_idx, ov_box in pl.extra_overrides:
                box_ov_lists.setdefault(ov_part, {})[ov_idx] = ov_box
    box_overrides: dict[str, tuple[tuple[int, Box], ...]] = {
        pid: tuple(idx_map.items())
        for pid, idx_map in box_ov_lists.items()
    }
    def _draw_svg(
        drw: cast.Drawing,
        lk: cast.Look,
        w_arg: tuple[str, str, float] | tuple[str, str, float, float, float] | None = None,
        pt_arg: dict[str, tuple[float, float, float, float, str, float, str]] | None = None,
        hs_arg: dict[str, frozenset[int]] | None = None,
        bo_arg: dict[str, tuple[tuple[int, Box], ...]] | None = None,
    ) -> str:
        if bo_arg is not None and len(bo_arg) > 0:
            return cast.svg(drw, sh, lk, w_arg, pt_arg, hs_arg, bo_arg)
        if (pt_arg is not None and len(pt_arg) > 0) or (hs_arg is not None and len(hs_arg) > 0):
            return cast.svg(drw, sh, lk, w_arg, pt_arg, hs_arg)
        if w_arg is not None:
            return cast.svg(drw, sh, lk, w_arg)
        return cast.svg(drw, sh, lk)

    cut = ""
    held = lambda svg, o: _held(svg, o / shown if shown > 0 else 1.0, look)
    base_words: tuple[str, str, float] | tuple[str, str, float, float, float] | None = (
        words if words and words[0] else None
    )
    if base_words is not None and strong and not is_hold and d.label is not None:
        if a.name is not None and bool(base_words[1]):
            act_lbl = _label_value_active(a, t, d, val_end_map, text_min=text_min)
            scale_lbl = _strong_val_scale(act_lbl, mem_g, look)
            if scale_lbl < 0.999:
                base_words = (base_words[0], base_words[1], base_words[2], 1.0, scale_lbl)
    out: list[str] = []
    is_docked = bool(docked(a, t)) or _docked_to(a, t) is not None
    if text_min > TEXT_MIN and is_docked:
        ground = dataclasses.replace(
            look,
            fill="solid",
            shadow=0.0,
            stroke=CUT / k if look.fill == "flat" else look.stroke,
            colours={c: look.colours["paper"] for c in look.colours},
        )
        ko = _knockout_svg(_draw_svg(d, ground, hs_arg=hide_shapes or None, bo_arg=box_overrides or None), look.colours["paper"])
        if shown > 0.0:
            out.append(f'<g opacity="{shown:.3f}" transform="{at}">{ko}</g>')
    elif look.fill == "flat" and docked(a, t):  # flat shapes on flat shapes merge: a gap of ground cuts it out
        ground = dataclasses.replace(look, stroke=CUT / k, colours={c: look.colours["paper"] for c in look.colours})
        cut = _draw_svg(d, ground, hs_arg=hide_shapes or None, bo_arg=box_overrides or None).replace('stroke="none"', f'stroke="{look.colours["paper"]}"')
    out.append(f'<g opacity="{rest:.3f}" transform="{at}">{held(cut + _draw_svg(d, look, base_words, part_texts or None, hide_shapes or None, box_overrides or None), rest)}</g>')
    col, under = look.colours, "underline" in look.ways
    if point:
        part, u = point
        family = {part} | {p for p in d.nesting if _under(d, p, part)}
        alone = dataclasses.replace(d, parts={p: f if p in family else "".join(
            f'<g data-part="{c}"/>' for c in cast.PLACE.findall(f)) for p, f in d.parts.items()})  # its shapes only
        x, y, w, h = _extent(d, part)
        lit_words = words if words and words[0] and d.label is not None and d.label[0] in family else None  # the words it covers come with it
        lit_part_texts = {p: v for p, v in part_texts.items() if p in family} or None
        lit_hide = {p: v for p, v in hide_shapes.items() if p in family} or None
        lit_overrides = {p: v for p, v in box_overrides.items() if p in family} or None
        if lit_overrides is not None:
            pb_lit = _part_box(d, part)
            if part in lit_overrides and family == {part} and pb_lit is not None and pb_lit.is_sole:
                x, y, w, h = lit_overrides[part][0][1]
            else:
                for ovs in lit_overrides.values():
                    for _, ob in ovs:
                        x, y, w, h = _union((x, y, w, h), ob)
        # with the ways the part is drawn whole from the first frame of its pointing, so its words never dip
        # with the rest of the member going quiet under them; without, it eases in as it always did
        ring = (f'<rect x="{box[0] + (x - d.box[0]) * k - 2 * RING:.1f}" y="{box[1] + (y - d.box[1]) * k - 2 * RING:.1f}" '
                f'width="{w * k + 4 * RING:.1f}" height="{h * k + 4 * RING:.1f}" rx="{2.5 * RING}" fill="none" '
                f'stroke="{col["accent"]}" stroke-width="{RING}"/>')
        if not (under and lit_words):  # not the label's words: the stage's own close ring, as without the ways (a
            # value said of the part is underlined on its pill, below, as well)
            if op * u > 0:
                out.append(f'<g opacity="{op * u:.3f}"><g transform="{at}">{_draw_svg(alone, look, lit_words, lit_part_texts, lit_hide, lit_overrides)}</g>{ring}</g>')
        else:  # text: the part whole from the first frame of its pointing, so its words never dip, and underlined
            out.append(f'<g opacity="{op:.3f}" transform="{at}">{_draw_svg(alone, look, lit_words, lit_part_texts, lit_hide, lit_overrides)}</g>')
            if op * u > 0:
                out.append(f'<g opacity="{op * u:.3f}">{_label_line(a, t, d, box, k, look, f"{a.id}.{part}", text_min=text_min)}</g>')
    label_sboxes = _actor_label_screen_boxes(a, t, d, box, k, sh, text_min=text_min) if text_min > TEXT_MIN else []
    outside_mem = [pl for pl in placements if not pl.inside and not pl.unfit]
    pill_map_mem = _part_pill_boxes(
        d, [(pl.part, pl.text) for pl in outside_mem], k, taken, box=box,
        label_screen_boxes=label_sboxes, value_font=value_font,
        number_font=number_font, text_min=text_min,
    )
    for pl in outside_mem:  # over everything, so what comes to rest never covers them
        part, text, u = pl.part, pl.text, pl.u
        x, y, w, h = pill_map_mem[part]
        taken.append((box[0] + (x - d.box[0]) * k, box[1] + (y - d.box[1]) * k, w * k, h * k))
        cx, cy = box[0] + (x + w / 2 - d.box[0]) * k, box[1] + (y - d.box[1]) * k
        pu = max((_window(t, s, e) for s, e, p, _ in a.points if p == part and s - FADE < t < e + FADE), default=0.0)
        o = rest if strong and point and pu <= 0 else op  # words of a part not pointed at: held back
        pill = held(_pill(cx, cy, text, o * u, col, value_font=value_font), o) if o * u > 0 else ""
        if pill and strong and not is_hold:
            scale_p = _strong_val_scale(_part_active(part), o / shown if shown > 0 else 1.0, look)
            if scale_p < 0.999:
                pill = HELD.sub(lambda m: f'<g opacity="{scale_p:.3f}">{m[0]}</g>', pill)
        if under and pu > 0:  # the value said of a part pointed at: underlined
            tw = len(text) * MONO * value_font
            pill += _underline(cx - tw / 2, cy + value_font * 1.25, tw, LINE_MIN * 2, _seen_accent(look), op * pu,
                               _drawn(a.points, part, t), f"{a.id}.{part}")
        if pill:
            (out if top is None else top).append(pill)
    for p in _shown_numbered_parts(d, k, text_min):  # "bucket three" can be seen to be bucket three
        x, y, w, h = _extent(d, p)
        lit = point is not None and (point[0] == p or bool(look.ways) and any(  # with the ways: every part pointed at
            q == p and s - FADE < t < e + FADE for s, e, q, _ in a.points))
        o = rest if "strong" in look.ways and point and not lit else op  # under strong, held back with the other parts
        num_m = re.search(r"\d+$", p)
        assert num_m is not None
        out.append(held(f'<text x="{box[0] + (x - d.box[0] + w / 2) * k:.1f}" y="{box[1] + (d.box[3] - cast.PAD) * k + number_font:.1f}" '
                   f'font-family="Geist" font-weight="500" font-size="{number_font}" text-anchor="middle" '
                   f'fill="{col["accent"] if lit else col["ink"]}" opacity="{o:.3f}">{num_m[0]}</text>', o))
    for s, e, text in () if d.label else a.values:  # it rides under the member wherever it goes
        if s - FADE < t < e + FADE:
            w = op * _window(t, s, e)
            if w > 0:
                pill_v = _pill(box[0] + box[2] / 2, box[1] + box[3] + 14, text, w, col, value_font=value_font)
                if strong:
                    pill_v = held(pill_v, op)
                    if not is_hold:
                        sent_e = val_end_map.get(s, e)
                        act_v = _window(t, s, sent_e) if s - FADE < t < sent_e + FADE else 0.0
                        scale_v = _strong_val_scale(act_v, op / shown if shown > 0 else 1.0, look)
                        if scale_v < 0.999:
                            pill_v = HELD.sub(lambda m: f'<g opacity="{scale_v:.3f}">{m[0]}</g>', pill_v)
                out.append(pill_v)
    return "".join(out)

def dark(look: cast.Look) -> bool:
    """A ground darker than its ink: a window on it is set back by a veil, not faded (VEIL_QUIET)."""
    return cast.dark(look.colours)

def veils(a: Actor, t: float, op: float, level: float, look: cast.Look) -> tuple[float, float, float]:
    """A window on a dark ground at t: (its opacity, which is only its coming and going; the veil over the rest
    of it while `level` of a field is read; the veil over all of it while it is quiet). `op` is what the scene
    gives it, its presence times its light."""
    shown, strong = presence(a, t), "strong" in look.ways  # strong: veiled to a third of the window's own strength
    quiet = 0.0 if shown <= 0 else min(1.0, max(0.0, (1 - op / shown) / max(1e-6, 1 - look.quiet)))
    return shown, (1 - STRONG_FILL if strong else VEIL_POINTED) * level, (1 - STRONG_FILL if strong else VEIL_QUIET) * quiet

HELD = re.compile(r'<text\b.*?</text>')

def _held(svg: str, g: float, look: cast.Look) -> str:
    """Under `strong`, what is drawn at `g` of its strength (the look's quiet, or the rest of a pointed member): its
    words taken on down to STRONG_TEXT; its drawing stays exactly as without the way. Otherwise as it is."""
    if "strong" not in look.ways or g >= 0.999 or g <= 0:
        return svg
    b = min(1.0, (1 - g) / (1 - _pointed(look)))  # how far it is held back
    m = (1 - b * (1 - STRONG_TEXT)) / g
    return HELD.sub(lambda x: f'<g opacity="{min(1.0, m):.3f}">{x[0]}</g>', svg)

def _strong_val_scale(act: float, member_g: float, look: cast.Look) -> float:
    """Extra text-opacity multiplier for a value written by an earlier sentence under `strong`, without
    double-dimming a member already held back by `member_g`."""
    if "strong" not in look.ways or act >= 0.999:
        return 1.0
    b_mem = min(1.0, max(0.0, (1.0 - member_g) / (1.0 - _pointed(look))))
    eff_mem = 1.0 - b_mem * (1.0 - STRONG_TEXT)
    desired = STRONG_TEXT + (1.0 - STRONG_TEXT) * max(0.0, act)
    return min(1.0, desired / max(eff_mem, 1e-6))

def _label_value_active(
    a: Actor,
    t: float,
    d: cast.Drawing,
    val_end_map: dict[float, float],
    *,
    text_min: int = TEXT_MIN,
) -> float:
    """Active factor (0..1) of the latest value shown on `a`'s label at time `t`."""
    s, v, end_s = 0.0, "", -math.inf
    name = a.name if a.name is not None else ""
    entries = sorted(
        [(sv, val_end_map.get(sv, ev), vv) for sv, ev, vv in a.values]
        + [
            (sp, ep if ep > 0 else val_end_map.get(sp, math.inf), vp)
            for sp, ep, pp, vp in a.points
            if vp and _in_label_value(d, pp, text_min)
        ],
        key=lambda item: (item[0], item[2]),
    )
    for s1, e1, v1 in entries:
        if s1 <= t + EPS and not (name != "" and story.redundant_value(v1, name)) and not set(v1.split()) <= set(v.split()):
            s, end_s, v = s1, e1, v1
    act = _window(t, s, end_s) if v and s - FADE < t < end_s + FADE else 0.0
    for sp, ep, pp, _ in a.points:
        if _in_label_value(d, pp, text_min) and ep > 0 and sp - FADE < t < ep + FADE:
            act = max(act, _window(t, sp, ep))
    return act

def _drawn(points: Sequence[tuple[float, float, str, str]], part: str, t: float) -> float:
    """How far the underline under a part pointed at has drawn itself at t: from the point's start, over UNDERLINE."""
    return max((ease((t - s) / UNDERLINE) for s, _, p, _ in points if p == part and s <= t + EPS), default=0.0)

def _underline(x: float, y: float, w: float, width: float, colour: str, op: float, u: float, mark: str = "") -> str:
    """`underline`: a thin line in the accent under a text, drawn left to right to u of its length. `mark` names
    what it marks (`who.part`), so lint can tell the point was really marked."""
    if u <= 0 or op <= 0.002 or w <= 0:
        return ""
    return (f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + w * u:.1f}" y2="{y:.1f}" stroke="{colour}" '
            f'stroke-width="{width:.1f}" stroke-linecap="round" opacity="{op:.3f}"' + (f' data-mark="{mark}"' if mark else "") + '/>')

@functools.lru_cache(maxsize=256)
def _accent_on(accent: str, behind: str) -> str:
    """The accent, its lightness moved away from what it is drawn on until it keeps CODE_SEEN (3:1) there."""
    if cast._contrast(accent, behind) >= CODE_SEEN:
        return accent
    l, c, h = cast._lch(accent)
    return cast._nudge(l, c, h, lambda x: cast._contrast(x, behind) >= CODE_SEEN, 1 if cast._lch(behind)[0] < 0.5 else -1)

def _seen_accent(look: cast.Look, behind: str | None = None) -> str:
    return _accent_on(look.colours["accent"], behind or look.colours["paper"])

def _label_line(
    a: Actor,
    t: float,
    d: cast.Drawing,
    box: Box,
    k: float,
    look: cast.Look,
    mark: str,
    *,
    text_min: int = TEXT_MIN,
) -> str:
    """The underline under a member's label words, when its pointed part holds the label: under the words the
    sentence said of it where the label shows them ("owl" of "owl 7"), else under all of them, as set."""
    assert d.label is not None
    label = d.label
    name, value, _ = _label_words(a, t, d, text_min=text_min)
    _, lx, ly, lw, lh = label
    f = _label_font(label, name, value)
    shown = f"{name} {value}".strip()
    part, said = next(((p, v) for s, _, p, v in reversed(a.points) if _in_label_value(d, p, text_min) and s <= t + EPS), (label[0], ""))
    at = re.search(rf"(?<!\S){re.escape(said)}(?!\S)", shown) if said else None
    i0, n = (at.start(), len(said)) if at else (0, len(shown))
    adv = min(cast.MONO * f, cast.FIT * lw / max(1, len(shown)))
    x = box[0] + (lx + lw / 2 - adv * len(shown) / 2 + adv * i0 - d.box[0]) * k
    y = box[1] + (ly + lh / 2 + 0.55 * f - d.box[1]) * k
    behind = re.search(r'fill="(\w+)"', d.parts[label[0]])
    return _underline(x, y, adv * n * k, LINE_MIN * 2, _seen_accent(look, look.colours.get(behind[1]) if behind else None),
                      1.0, _drawn(a.points, part, t), mark)

def _screen(a: Actor, t: float, box: Box, op: float, d: cast.Drawing, look: cast.Look, k: float, sight: Box | None = None) -> str:
    """A screen in its box: the values typed into it so far, the parts pointed at full strength with a
    ring round each, the rest of the window a little quiet. A ring is lit only wholly inside the view."""
    sc = d.screen
    assert isinstance(sc, screens.Screen)
    values: dict[str, tuple[str, float]] = {}
    for s, part, text in a.fills:
        if t >= s - EPS:
            # Only initial entry types. Replacements use the matching-glyph frame
            # transition, then remain whole rather than resuming partial typing.
            values[part] = (text, 1.0 if part in values else min(1.0, max(0.0, (t - s) / TYPE_FIELD)))
    # every part a sentence points at is lit at once: "these two" shows both
    points: dict[str, float] = {}
    for s, e, p, _ in a.points:
        if s - FADE < t < e + FADE:
            points[p] = max(points.get(p, 0.0), _window(t, s, e))
    level = max(points.values(), default=0.0)
    rest = 1 - (1 - _pointed(look)) * level
    at = f'translate({box[0]:.2f} {box[1] + RISE * (1 - ease((t - a.enter) / ENTER)):.2f}) scale({k:.4f})'
    if dark(look):  # set back under a veil of the ground, never faded into it
        op, over_rest, over_all = veils(a, t, op, level, look)
        patch = tuple((x - PATCH, y - PATCH, w + 2 * PATCH, h + 2 * PATCH, u) for p, u in points.items()
                      if u > 0 for x, y, w, h in [_extent(d, p)]) if "strong" in look.ways else ()
        window = screens.svg(sc, values, tuple(points), veil=(cast.veil(look.colours["paper"]), over_rest, over_all), patch=patch)
    elif "strong" in look.ways:  # light ground under `strong`: hold non-lit window words down to STRONG_TEXT, body at rest/op
        shown_s = presence(a, t)
        g_all = op / shown_s if shown_s > 0 else 1.0
        if points and rest < 0.999:
            g_rest = g_all * rest
            window = screens.svg(sc, values, tuple(points), rest, hold_rest=lambda s_: _held(s_, g_rest, look))
        else:
            window = screens.svg(sc, values, tuple(points), rest)
            if g_all < 0.999:
                window = _held(window, g_all, look)
    else:
        window = screens.svg(sc, values, tuple(points), rest)
    out = [f'<g opacity="{op:.3f}" transform="{at}">{window}</g>']
    view_sight = sight if sight is not None else (0.0, 0.0, float(WIDTH), float(HEIGHT))
    for part, u in points.items():
        x, y, w, h = _extent(d, part)
        r = SCREEN_RING  # the camera comes close to a screen: a drawing's ring would cover the neighbouring rows
        x, y, w, h = box[0] + x * k - r, box[1] + y * k - r, w * k + 2 * r, h * k + 2 * r
        u *= ease(min(x - view_sight[0], y - view_sight[1], view_sight[0] + view_sight[2] - x - w, view_sight[1] + view_sight[3] - y - h) / (4 * r))  # gone over 4 lines' width
        if "underline" in look.ways:  # under the words the field shows now, in place of the ring; a part with no
            body_col = screens.PALETTES[sc.app]["body"]
            assert isinstance(body_col, str)
            ink = _accent_on(look.colours.get("field", look.colours["accent"]), body_col)
            said = screens.words_at(sc, values, part)
            if said is not None:  # a part with no words of its own (a grid, a note) keeps its ring, as without the way
                wx, wy, ww, size = said
                out.append(_underline(box[0] + wx * k, box[1] + (wy + 0.22 * size) * k, ww * k, r, ink, op * u,
                                      _drawn(a.points, part, t), f"{a.id}.{part}"))
                continue
        if op * u > 0:
            out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" fill="none" '
                       f'stroke="{look.colours.get("field", look.colours["accent"])}" stroke-width="{r}" opacity="{op * u:.3f}"/>')  # on the window, not the ground
    return "".join(out)

def _pill(
    x: float,
    y: float,
    text: str,
    op: float,
    col: dict[str, str],
    above: bool = False,
    side: bool = False,
    *,
    value_font: int = VALUE_FONT,
) -> str:
    """A value on a knockout in the ground's own colour, no border: centred under (or over, or beside) a point."""
    w, h = len(text) * MONO * value_font + value_font, value_font * 1.5
    x, y = (x, y - h / 2) if side else (x - w / 2, y - h if above else y)
    return (f'<g opacity="{op:.3f}"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h / 2:.1f}" '
            f'fill="{col["paper"]}"/><text x="{x + w / 2:.1f}" y="{y + h * 0.68:.1f}" font-family="Geist Mono" '
            f'font-weight="500" font-size="{value_font}" fill="{col["ink"]}" text-anchor="middle">{escape(text)}</text></g>')

def _link(a: Actor, t: float, p: Box, q: Box, col: dict[str, str]) -> str:
    (ax, ay), (bx, by) = (p[0] + p[2] / 2, p[1] + p[3] / 2), (q[0] + q[2] / 2, q[1] + q[3] / 2)
    dx, dy = bx - ax, by - ay
    n = math.hypot(dx, dy) or 1.0
    clear = lambda b: min((b[2] / 2 + LINK_CLEAR) / abs(dx) if dx else math.inf,
                          (b[3] / 2 + LINK_CLEAR) / abs(dy) if dy else math.inf) * n
    s0, s1 = clear(p), n - clear(q)
    if s1 <= s0:
        return ""
    e = s0 + (s1 - s0) * ease((t - a.enter) / LINK)
    return (f'<line x1="{ax + dx / n * s0:.1f}" y1="{ay + dy / n * s0:.1f}" x2="{ax + dx / n * e:.1f}" '
            f'y2="{ay + dy / n * e:.1f}" stroke="{col["ink"]}" stroke-width="{LINK_WIDTH}" stroke-linecap="round" '
            f'opacity="{ease((a.leave - t) / EXIT) * light(a, t):.3f}"/>')

KEYWORDS = set("def return if elif else for while in not and or class import from as with try except "
               "let const var function fn pub match struct int void None True False null true false".split())

TOKEN = re.compile(r"(#.*|//.*)|(\"[^\"]*\"?|'[^']*'?)|(\b\d+\b)|([A-Za-z_]\w*)|(\s+)|(.)")

def _code(a: Actor, t: float, i: int, box: Box, op: float, col: dict[str, str], look: cast.Look | None = None,
          *, text_min: int = TEXT_MIN) -> str:
    """A quiet editor panel: line numbers, the typed part of each line, and the mark under a line.
    Keywords in the accent, strings and numbers in the second accent, comments muted: each in ink when
    its colour would not be seen on the panel. A film's ways: `strong` holds the other lines back while a line is
    marked. Legacy films without `underline` retain the panel-wide band."""
    ways = look.ways if look else ()
    rows = _code_rows(a.lines, a.code_cols)
    fs = box[3] / (len(rows) * CODE_LINE + 2 * CODE_PAD)
    lh, (x, y), pad = fs * CODE_LINE, box[:2], CODE_PAD * fs
    panel = cast._mix(col["paper"], col["ink"], 0.05)
    seen = {k: v if cast._contrast(v, panel) >= CODE_SEEN else col["ink"] for k, v in col.items()}
    out = [f'<g opacity="{op:.3f}"><rect x="{x:.1f}" y="{y:.1f}" width="{box[2]:.1f}" height="{box[3]:.1f}" rx="18" '
           f'fill="{col["ink"]}" fill-opacity="0.05" stroke="{col["muted"]}" stroke-opacity="0.6" stroke-width="{LINE_MIN}"/>']
    marked = None
    for s, r, *end in [m for m in a.marks if m[0] <= t + EPS][-1:]:  # the latest mark; a new one replaces it
        gone = ease((end[0] - t) / FADE) if end else 1.0  # with the ways, it leaves as its sentence ends
        marked = (r, ease((t - s) / FADE) * gone)
        if marked[1] <= 0.001 and end:  # its sentence is over: nothing of it is drawn
            marked = None
            continue
        n_r = bisect.bisect_right(a.typed[r], i) if a.typed else len(a.lines[r])
        text = a.lines[r][:n_r]
        r_rows = [(v_idx, row) for v_idx, row in enumerate(rows) if row.line == r]
        if look is not None and (text_min >= FLOOR or "underline" in ways) and text.strip():
            for v_idx, row in r_rows:
                seg = a.lines[r][row.start:min(n_r, row.end)]
                if seg.strip():
                    lead = row.indent + (len(seg) - len(seg.lstrip()))
                    out.append(_underline(x + pad + (CODE_GUTTER + lead) * MONO * fs, y + pad + (v_idx + 1) * lh - 0.12 * lh,
                                          len(seg.strip()) * MONO * fs, LINE_MIN * 2, _seen_accent(look), gone, ease((t - s) / UNDERLINE),
                                          f"{a.id}.{r + 1}"))
            continue
        if r_rows:
            v0, v1 = r_rows[0][0], r_rows[-1][0]
            out.append(f'<rect x="{x + 10:.1f}" y="{y + pad + v0 * lh:.1f}" width="{box[2] - 20:.1f}" height="{(v1 - v0 + 1) * lh:.1f}" '
                       f'rx="8" fill="{col["accent"]}" opacity="{MARK * marked[1]:.3f}"/>')
    line_tokens: dict[int, tuple[int, list[tuple[int, int, str]]]] = {}
    for r, frames_of in enumerate(a.typed):
        n = bisect.bisect_right(frames_of, i)
        if n:
            toks = [
                (m.start(), m.end(),
                 seen["muted"] if m[1] else seen["accent2"] if m[2] or m[3] else
                 seen["accent"] if m[4] in KEYWORDS else col["ink"])
                for m in TOKEN.finditer(a.lines[r][:n])
            ]
            line_tokens[r] = (n, toks)
    for v_idx, row in enumerate(rows):
        tok_entry = line_tokens.get(row.line)
        if tok_entry is None:
            continue
        n, toks = tok_entry
        seg_end = min(n, row.end)
        if not row.first and seg_end <= row.start:
            continue
        spans: list[str] = []
        if row.indent:
            spans.append(f'<tspan fill="{col["ink"]}">{" " * row.indent}</tspan>')
        for ts, te, c in toks:
            os_, oe = max(ts, row.start), min(te, seg_end)
            if os_ < oe:
                spans.append(f'<tspan fill="{c}">{escape(a.lines[row.line][os_:oe])}</tspan>')
        base = y + pad + v_idx * lh + lh * 0.7
        gutter = (
            f'<text x="{x + pad:.1f}" y="{base:.1f}" font-family="Geist Mono" font-size="{fs:.1f}" '
            f'fill="{seen["muted"]}">{row.line + 1}</text>'
            if row.first else ""
        )
        line = (f'{gutter}<text x="{x + pad + CODE_GUTTER * MONO * fs:.1f}" '
                f'y="{base:.1f}" font-family="Geist Mono" font-size="{fs:.1f}" xml:space="preserve">{"".join(spans)}</text>')
        if "strong" in ways and marked and marked[0] != row.line:  # the lines around the marked one, held back
            line = f'<g opacity="{1 - marked[1] * (1 - STRONG_TEXT):.3f}">{line}</g>'
        out.append(line)
    if "strong" in ways and look:  # a quiet panel: its words on down to STRONG_TEXT, the panel as without the way
        return _held("".join(out) + "</g>", op / max(presence(a, t), 1e-6), look)
    return "".join(out) + "</g>"
