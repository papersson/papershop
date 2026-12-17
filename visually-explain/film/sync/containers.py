"""Word-picture checks 4-6: lit empty containers, wordless_part, wordless_label, lost_value."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, assert_never

from .. import cast, figure as notation, story
from ..direction import (
    Dim,
    Draw,
    Exit,
    Hide,
    Hold,
    Home,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    Pose,
    Show,
    Target,
    Tint,
    Type,
    Write,
)
from ..pictures import figure as runtime, stage

from .screen import _SentRef, _film_sentences, _part_visible_at, _sentence_samples
from .types import LOST_VALUE_LINT_ONLY, SyncFinding, VIS_FLOOR, _NUMBERED_PART_RE

if TYPE_CHECKING:
    from .. import words
    from ..lint import Seen


def _is_numbered_sibling(part: str, all_parts: Iterable[str]) -> bool:
    """Whether `part` belongs to a numbered sibling series (e.g. `slot_1..slot_4`, `slot0..slot4`)."""
    m = stage.PIECE.match(part)
    if m is not None:
        stem = m[1]
        return sum(1 for p in all_parts if (mp := stage.PIECE.match(p)) is not None and mp[1] == stem) > 1
    m2 = _NUMBERED_PART_RE.match(part)
    if m2 is not None:
        stem2 = m2[1]
        return sum(1 for p in all_parts if (mp2 := _NUMBERED_PART_RE.match(p)) is not None and mp2[1] == stem2) > 1
    return False

def _parse_points(pts_attr: str) -> list[tuple[float, float]]:
    nums = [float(x) for x in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", pts_attr)]
    return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]

def _is_axis_aligned(p0: tuple[float, float], p1: tuple[float, float], eps: float = 0.5) -> str:
    """Return 'h' (horizontal), 'v' (vertical), or '' for segment p0->p1."""
    dx = abs(p1[0] - p0[0])
    dy = abs(p1[1] - p0[1])
    if dy <= eps and dx > eps:
        return "h"
    if dx <= eps and dy > eps:
        return "v"
    return ""

def _is_u_bracket(pts: Sequence[tuple[float, float]]) -> bool:
    """Whether a 4-vertex polyline forms an orthogonal 3-sided U/C bracket (open on one side)."""
    if len(pts) != 4:
        return False
    a0 = _is_axis_aligned(pts[0], pts[1])
    a1 = _is_axis_aligned(pts[1], pts[2])
    a2 = _is_axis_aligned(pts[2], pts[3])
    if not (a0 and a1 and a2) or a0 != a2 or a0 == a1:
        return False
    if a0 == "v":
        # Vertical arms going opposite ways (U opening up or down) with a wide horizontal bar.
        dy0 = pts[1][1] - pts[0][1]
        dy2 = pts[3][1] - pts[2][1]
        span = abs(pts[2][0] - pts[1][0])
        return dy0 * dy2 < 0 and span >= 16.0
    # Horizontal arms going opposite ways (C opening left or right) with a vertical bar.
    dx0 = pts[1][0] - pts[0][0]
    dx2 = pts[3][0] - pts[2][0]
    span = abs(pts[2][1] - pts[1][1])
    return dx0 * dx2 < 0 and span >= 16.0

def _is_axis_stem(pts: Sequence[tuple[float, float]]) -> bool:
    return len(pts) == 2 and bool(_is_axis_aligned(pts[0], pts[1]))

type _RectInfo = tuple[float, float, float, float, float, str]  # x, y, w, h, rx, fill

def _is_inside_rect(inner: _RectInfo, outer: _RectInfo) -> bool:
    ix, iy, iw, ih, _, _ = inner
    ox, oy, ow, oh, _, _ = outer
    return (
        iw > 0.0
        and ih > 0.0
        and ix > ox + 0.5
        and iy > oy + 0.5
        and ix + iw < ox + ow - 0.5
        and iy + ih < oy + oh - 0.5
    )

def _rect_container_kind(
    rects: Sequence[_RectInfo],
    *,
    min_w: float,
    min_h: float,
    min_aspect: float,
) -> str:
    """Classify 1–2 `<rect>` shapes as a text container (`'pill'` or `'rounded box'`), or `''`.

    Matches:
      - a capsule/pill (`rx >= 0.25 * h`),
      - a single unfilled rounded outline box (`fill` absent or `'none'`, `rx > 0`),
      - a framed double text box (two concentric rects, both wide enough to hold text).
    Excludes plain filled low-radius rectangles (like thick bars or arrow shafts).
    """
    if not rects or len(rects) > 2:
        return ""
    for _, _, w, h, rx, _ in rects:
        if rx > 0.0 and w >= min_w and h >= min_h and (w / max(h, 1e-6)) >= min_aspect and rx >= 0.25 * h:
            return "pill"
    if len(rects) == 1:
        _, _, w, h, rx, fill = rects[0]
        if fill in ("", "none") and rx > 0.0 and w >= min_w and h >= min_h and (w / max(h, 1e-6)) >= min_aspect:
            return "rounded box"
        return ""
    r0, r1 = rects[0], rects[1]
    if _is_inside_rect(r1, r0):
        outer, inner = r0, r1
    elif _is_inside_rect(r0, r1):
        outer, inner = r1, r0
    else:
        return ""
    _, _, ow, oh, _, _ = outer
    _, _, iw, ih, _, _ = inner
    if ow >= min_w and oh >= min_h and (ow / max(oh, 1e-6)) >= min_aspect and (iw / max(ih, 1e-6)) >= min_aspect:
        return "rounded box"
    return ""

def _is_pointed_tag_polygon(
    pts: Sequence[tuple[float, float]],
    *,
    min_w: float,
    min_h: float,
) -> bool:
    """Whether a 5-vertex polygon forms a horizontal pointed luggage/price tag."""
    if len(pts) != 5:
        return False
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    w = max_x - min_x
    h = max_y - min_y
    if w < min_w or h < min_h or (w / max(h, 1e-6)) < 1.3:
        return False
    tol = max(1.5, 0.03 * max(w, h))
    top = [p for p in pts if abs(p[1] - min_y) <= tol]
    bot = [p for p in pts if abs(p[1] - max_y) <= tol]
    mid = [p for p in pts if abs(p[1] - min_y) > tol and abs(p[1] - max_y) > tol]
    if len(top) != 2 or len(bot) != 2 or len(mid) != 1:
        return False
    tip = mid[0]
    if not (min_y + 0.15 * h <= tip[1] <= max_y - 0.15 * h):
        return False
    if abs(tip[0] - max_x) > tol and abs(tip[0] - min_x) > tol:
        return False
    top_xs = sorted(p[0] for p in top)
    bot_xs = sorted(p[0] for p in bot)
    return abs(top_xs[0] - bot_xs[0]) <= tol and abs(top_xs[1] - bot_xs[1]) <= tol

def _tag_container_kind(
    rects: Sequence[_RectInfo],
    polys: Sequence[list[tuple[float, float]]],
    eyelets: Sequence[float],
    strings: Sequence[list[tuple[float, float]]],
    other_count: int,
    *,
    min_w: float,
    min_h: float,
    max_eyelet_r: float,
) -> str:
    """Classify an empty luggage/price tag shape (1 body + optional eyelet + optional string), or `''`."""
    if other_count > 0 or len(eyelets) > 1 or len(strings) > 1:
        return ""
    if any(r > max_eyelet_r for r in eyelets):
        return ""
    if any(len(s) != 2 for s in strings):
        return ""
    pointed_polys = [pts for pts in polys if _is_pointed_tag_polygon(pts, min_w=min_w, min_h=min_h)]
    if len(pointed_polys) == 1 and len(polys) == 1 and not rects:
        return "tag"
    if len(rects) == 1 and not polys and (len(eyelets) + len(strings)) >= 1:
        _, _, w, h, rx, fill = rects[0]
        if w >= min_w and h >= min_h and (w / max(h, 1e-6)) >= 1.3:
            if (rx > 0.0 and rx >= 0.25 * h) or (rx > 0.0 and fill in ("", "none")):
                return "tag"
    return ""

def _drawing_part_container_kind(d: cast.Drawing, part: str) -> str:
    """Describe why a leaf drawing part looks like a text container by shape, or `''` if it does not."""
    frag = d.parts.get(part, "")
    if not frag:
        return ""
    if d.label is not None and part == d.label[0]:
        return "label box"
    # Skip wrapper parts that contain nested child parts.
    if cast.PLACE.search(frag) is not None:
        return ""

    try:
        root = ET.fromstring(f"<g>{frag}</g>")
    except ET.ParseError:
        return ""

    shapes = [el for el in root if el.tag in ("rect", "ellipse", "circle", "polygon", "polyline", "line", "path")]
    if not shapes:
        return ""

    # 1. Pill, unfilled rounded outline box, or concentric double text box (1–2 rects).
    if all(el.tag == "rect" for el in shapes) and len(shapes) <= 2:
        rects: list[_RectInfo] = [
            (
                float(el.get("x", "0") or "0"),
                float(el.get("y", "0") or "0"),
                float(el.get("width", "0") or "0"),
                float(el.get("height", "0") or "0"),
                float(el.get("rx", "0") or "0"),
                (el.get("fill") or "").strip().casefold(),
            )
            for el in shapes
        ]
        kind = _rect_container_kind(rects, min_w=24.0, min_h=6.0, min_aspect=1.5)
        if kind:
            return kind

    # 2. Orthogonal U/C-bracket polyline with optional perpendicular stem (e.g. query.word_flat).
    if all(el.tag in ("polyline", "line") for el in shapes) and len(shapes) <= 2:
        pts_list: list[list[tuple[float, float]]] = []
        for el in shapes:
            if el.tag == "polyline":
                pts_list.append(_parse_points(el.get("points", "")))
            else:
                pts_list.append([
                    (float(el.get("x1", "0") or "0"), float(el.get("y1", "0") or "0")),
                    (float(el.get("x2", "0") or "0"), float(el.get("y2", "0") or "0")),
                ])
        brackets = [pts for pts in pts_list if _is_u_bracket(pts)]
        others = [pts for pts in pts_list if not _is_u_bracket(pts)]
        if len(brackets) == 1 and all(_is_axis_stem(pts) for pts in others):
            return "bracket"

    # 3. Empty tag (5-vertex pointed tag or pill/outline rect + eyelet/string, no interior marks).
    if len(shapes) <= 3:
        t_rects: list[_RectInfo] = []
        t_polys: list[list[tuple[float, float]]] = []
        t_eyelets: list[float] = []
        t_strings: list[list[tuple[float, float]]] = []
        t_other = 0
        for el in shapes:
            if el.tag == "rect":
                t_rects.append((
                    float(el.get("x", "0") or "0"),
                    float(el.get("y", "0") or "0"),
                    float(el.get("width", "0") or "0"),
                    float(el.get("height", "0") or "0"),
                    float(el.get("rx", "0") or "0"),
                    (el.get("fill") or "").strip().casefold(),
                ))
            elif el.tag == "polygon":
                t_polys.append(_parse_points(el.get("points", "")))
            elif el.tag == "circle":
                t_eyelets.append(float(el.get("r", "0") or "0"))
            elif el.tag == "ellipse":
                t_eyelets.append(max(float(el.get("rx", "0") or "0"), float(el.get("ry", "0") or "0")))
            elif el.tag == "polyline":
                t_strings.append(_parse_points(el.get("points", "")))
            elif el.tag == "line":
                t_strings.append([
                    (float(el.get("x1", "0") or "0"), float(el.get("y1", "0") or "0")),
                    (float(el.get("x2", "0") or "0"), float(el.get("y2", "0") or "0")),
                ])
            else:
                t_other += 1
        tag_kind = _tag_container_kind(
            t_rects, t_polys, t_eyelets, t_strings, t_other,
            min_w=24.0, min_h=6.0, max_eyelet_r=6.0,
        )
        if tag_kind:
            return tag_kind

    return ""

def _figure_part_container_kind(fig: notation.Figure, pid: str) -> str:
    """Describe why a figure part (`cast/*.svg`) looks like an empty text container by shape, or `''`."""
    node = fig.parts[pid]
    if node.tag == "text" or pid in fig.drawn or pid in fig.places or "data-place" in node.attrs:
        return ""
    # Skip groups that hold any text or any nested named part.
    for desc in node.walk():
        if desc is node:
            continue
        if desc.tag == "text":
            return ""
        did = desc.get("id")
        if did is not None and did in fig.parts:
            return ""

    shapes = [n for n in node.walk() if n.tag in notation.SHAPES]
    if not shapes:
        return ""

    def _px(val: str) -> float:
        return float(val.removesuffix("px") or "0")

    # 1. Pill, unfilled rounded outline box, or concentric double text box.
    if all(n.tag == "rect" for n in shapes) and len(shapes) <= 2:
        rects: list[_RectInfo] = [
            (
                _px(n.get("x", "0")),
                _px(n.get("y", "0")),
                _px(n.get("width", "0")),
                _px(n.get("height", "0")),
                _px(n.get("rx", "0")),
                n.get("fill", "").strip().casefold(),
            )
            for n in shapes
        ]
        kind = _rect_container_kind(rects, min_w=40.0, min_h=16.0, min_aspect=1.2)
        if kind:
            return kind

    # 2. Orthogonal U/C-bracket + optional stem.
    if all(n.tag in ("polyline", "line") for n in shapes) and len(shapes) <= 2:
        pts_list: list[list[tuple[float, float]]] = []
        for n in shapes:
            if n.tag == "polyline":
                pts_list.append(_parse_points(n.get("points", "")))
            else:
                pts_list.append([
                    (_px(n.get("x1", "0")), _px(n.get("y1", "0"))),
                    (_px(n.get("x2", "0")), _px(n.get("y2", "0"))),
                ])
        brackets = [pts for pts in pts_list if _is_u_bracket(pts)]
        others = [pts for pts in pts_list if not _is_u_bracket(pts)]
        if len(brackets) == 1 and all(_is_axis_stem(pts) for pts in others):
            return "bracket"

    # 3. Empty tag.
    if len(shapes) <= 3:
        t_rects: list[_RectInfo] = []
        t_polys: list[list[tuple[float, float]]] = []
        t_eyelets: list[float] = []
        t_strings: list[list[tuple[float, float]]] = []
        t_other = 0
        for n in shapes:
            if n.tag == "rect":
                t_rects.append((
                    _px(n.get("x", "0")),
                    _px(n.get("y", "0")),
                    _px(n.get("width", "0")),
                    _px(n.get("height", "0")),
                    _px(n.get("rx", "0")),
                    n.get("fill", "").strip().casefold(),
                ))
            elif n.tag == "polygon":
                t_polys.append(_parse_points(n.get("points", "")))
            elif n.tag == "circle":
                t_eyelets.append(_px(n.get("r", "0")))
            elif n.tag == "ellipse":
                t_eyelets.append(max(_px(n.get("rx", "0")), _px(n.get("ry", "0"))))
            elif n.tag == "polyline":
                t_strings.append(_parse_points(n.get("points", "")))
            elif n.tag == "line":
                t_strings.append([
                    (_px(n.get("x1", "0")), _px(n.get("y1", "0"))),
                    (_px(n.get("x2", "0")), _px(n.get("y2", "0"))),
                ])
            else:
                t_other += 1
        tag_kind = _tag_container_kind(
            t_rects, t_polys, t_eyelets, t_strings, t_other,
            min_w=40.0, min_h=16.0, max_eyelet_r=14.0,
        )
        if tag_kind:
            return tag_kind

    return ""

def _docking_targets_of(sentences: Iterable[story.Sentence]) -> set[tuple[str, str]]:
    """Every `(member_id, part)` targeted by a `Move` direction in `sentences`."""
    targets: set[tuple[str, str]] = set()
    for sen in sentences:
        for c in sen.changes:
            match c:
                case Move(to=to):
                    match to:
                        case Target(host=host, part=part):
                            if part is not None:
                                targets.add((str(host.member), str(part)))
                        case Home():
                            pass
                        case _ as never:
                            assert_never(never)
                case (
                    Pose()
                    | Light()
                    | Link()
                    | Exit()
                    | Type()
                    | Mark()
                    | Hold()
                    | Show()
                    | Hide()
                    | Dim()
                    | LightInDiagram()
                    | Draw()
                    | MoveInDiagram()
                    | Tint()
                    | Write()
                ):
                    pass
                case _ as never:
                    assert_never(never)
    return targets

def _docking_targets(seens: Sequence[Seen]) -> set[tuple[str, str]]:
    """Every `(member_id, part)` targeted by a `Move` direction anywhere in the film."""
    return _docking_targets_of(sen for s in seens for sen in s.ch.sentences)

def lit_empty_container_faults(
    timeline: stage.Timeline,
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: Sequence[words.Spoken] | None = None,
    *,
    text: str | None = None,
) -> list[tuple[int, int, float, str, str]]:
    """Find `Light` directions that light a visible non-label drawing part shaped as an empty text
    container (bracket, pill, rounded box, or tag) with no words on it at that moment.

    Returns `(sentence_idx, line_no, t_rep, who, reason)` for `lit_empty_label`.
    Label boxes themselves are already checked by `stage.timeline_faults`.
    """
    change_lines, _, change_raw = stage._chapter_lines(text) if text is not None else ({}, {}, {})
    byid: dict[str, stage.Actor] = {a.id: a for a in timeline.tracks}
    docked = _docking_targets_of(chapter.sentences)
    faults: list[tuple[int, int, float, str, str]] = []
    used_points: dict[tuple[str, int, str], int] = {}

    for k, sen in enumerate(chapter.sentences):
        if k >= len(timeline.sentences):
            break
        s0, s1 = timeline.sentences[k]
        sp = spoken[k] if spoken is not None and k < len(spoken) else None

        for chg_idx, c in enumerate(sen.changes):
            match c:
                case Light(who=who, part=part, value=value, cue=cue):
                    who_id = str(who)
                    part_s = str(part)
                    actor = byid.get(who_id)
                    member = plan.cast.get(who.member)
                    d = drawings.get(who.member)
                    if actor is None or member is None or d is None or d.screen is not None:
                        continue
                    if stage._in_label(d, part_s):
                        continue
                    if (who.member, part_s) in docked:
                        continue
                    all_part_names = [p for p in d.parts if p]
                    if _is_numbered_sibling(part_s, all_part_names):
                        continue
                    kind = _drawing_part_container_kind(d, part_s)
                    if not kind:
                        continue
                    if sp is not None:
                        t0 = s0 + (sp.starts[cue] if cue is not None and cue < len(sp.starts) else 0.0)
                    else:
                        pts = [p[0] for p in actor.points if p[2] == part_s and abs(p[1] - (s1 + stage.FADE)) < 1e-6]
                        idx = used_points.get((who_id, k, part_s), 0)
                        t0 = pts[idx] if idx < len(pts) else s0
                        used_points[(who_id, k, part_s)] = idx + 1
                    t_show = t0 + stage.FADE
                    t_rep = min(t_show, s1)
                    if stage.presence(actor, t_show) <= 1e-6 or stage._rendered_opacity(actor, t_show, d, part_s) <= 1e-6:
                        continue
                    placements = stage._part_value_placements(actor, t_show, d, stage.place(actor, t_show), timeline.text_min)
                    if any(pl.part == part_s and pl.text and pl.u > 0.0 for pl in placements):
                        continue
                    line = change_lines.get((k, chg_idx), k + 1)
                    raw_line = change_raw.get((k, chg_idx))
                    offending = stage._direction_line(c, sen, raw_line)
                    cue_sfx = stage._cue_suffix(c, sen, raw_line)
                    extra = (
                        " (a value naming a later chapter's term is withheld until that chapter)"
                        if value
                        else ""
                    )
                    fix_line = f"> {who}.{part_s} (text){cue_sfx}"
                    reason = (
                        f"`{who}.{part_s}` is drawn as an empty {kind} with no words yet{extra}: "
                        f"give it words (`{fix_line}`) or light `{who}` itself instead of `{offending}`."
                    )
                    faults.append((k, line, t_rep, f"{who}.{part_s}", reason))
                case (
                    Pose()
                    | Move()
                    | Link()
                    | Exit()
                    | Type()
                    | Mark()
                    | Hold()
                    | Show()
                    | Hide()
                    | Dim()
                    | LightInDiagram()
                    | Draw()
                    | MoveInDiagram()
                    | Tint()
                    | Write()
                ):
                    pass
                case _ as never:
                    assert_never(never)

    return faults

def _drawing_part_ever_holds_words(
    seens: Sequence[Seen],
    refs: Sequence[_SentRef],
    all_samples: Sequence[Sequence[float]],
    member_id: str,
    part: str,
) -> bool:
    """Whether `member_id.part` ever carries visible words or a value at any point in the film."""
    for g, ref in enumerate(refs):
        d = ref.seen.drawings.get(member_id)
        if d is None or d.screen is not None:
            continue
        is_lbl = stage._in_label_value(d, part, ref.seen.text_min)
        for t in all_samples[g]:
            if ref.seen.covered(t):
                continue
            for a in ref.seen.tl.tracks:
                if a.kind != "drawing" or a.member != member_id or stage.presence(a, t) <= VIS_FLOOR:
                    continue
                if is_lbl:
                    lbl_name, lbl_val, _ = stage._label_words(a, t, d, text_min=ref.seen.text_min)
                    if lbl_name or lbl_val:
                        return True
                else:
                    for pl in stage._part_value_placements(a, t, d, stage.place(a, t), ref.seen.text_min):
                        if pl.part == part and pl.text and pl.u > 0.0:
                            if pl.inside and stage._rendered_opacity(a, t, d, part) <= VIS_FLOOR:
                                continue
                            return True
    # Also respect a `Light(who, part, value)` with non-empty value on that part.
    for s in seens:
        for sen in s.ch.sentences:
            for c in sen.changes:
                match c:
                    case Light(who=who, part=p, value=value):
                        if str(who.member) == member_id and str(p) == part and value:
                            return True
                    case (
                        Pose()
                        | Move()
                        | Link()
                        | Exit()
                        | Type()
                        | Mark()
                        | Hold()
                        | Show()
                        | Hide()
                        | Dim()
                        | LightInDiagram()
                        | Draw()
                        | MoveInDiagram()
                        | Tint()
                        | Write()
                    ):
                        pass
                    case _ as never:
                        assert_never(never)
    return False

def wordless_part(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag each visible drawing or figure part shaped to hold words that never holds words or a value (lint only)."""
    if not seens:
        return []
    plan = seens[0].plan
    refs = _film_sentences(seens)
    if not refs:
        return []
    all_samples: list[list[float]] = [_sentence_samples(ref) for ref in refs]
    docked = _docking_targets(seens)
    out: list[SyncFinding] = []

    # 1. Stage drawings (`cast/*.txt`).
    drawings_all: dict[str, cast.Drawing] = {}
    for s in seens:
        for mid, drw in s.drawings.items():
            drawings_all.setdefault(mid, drw)

    for mid, d in drawings_all.items():
        if d.screen is not None:
            continue
        all_part_names = [p for p in d.parts if p]
        for part in all_part_names:
            if (mid, part) in docked:
                continue
            if _is_numbered_sibling(part, all_part_names):
                continue
            kind = _drawing_part_container_kind(d, part)
            if not kind:
                continue
            # Find the first sentence where this part is actually visible on screen.
            first_vis = next(
                (g for g, ref in enumerate(refs) if any(_part_visible_at(ref.seen, mid, part, t) for t in all_samples[g])),
                None,
            )
            if first_vis is None:
                continue
            if _drawing_part_ever_holds_words(seens, refs, all_samples, mid, part):
                continue
            ref = refs[first_vis]
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="wordless_part",
                who=f"{mid}.{part}",
                says=(
                    f"`{mid}.{part}` is drawn as a {kind} and becomes visible here, "
                    f"but never holds words or a value anywhere in the film (lint only)"
                ),
                fix=(
                    f"give `{mid}.{part}` a value (`> {mid}.{part} (text)`), declare a `label` for it, "
                    f"or remove the empty {kind} from `cast/{mid}.txt`"
                ),
                lint_only=True,
            ))

    # 2. Writer-drawn figures (`cast/*.svg`).
    for fid, fig in plan.figures.items():
        all_fig_parts = list(fig.parts.keys())
        place_boxes = [
            notation.box_of(fig, [pl], fig.matrix) for pl in fig.places.values()
        ]
        text_boxes = [
            notation.text_box(tn, fig.matrix[tn], notation.content(tn))[0] for tn in fig.texts
        ]
        for pid in all_fig_parts:
            if _is_numbered_sibling(pid, all_fig_parts):
                continue
            kind = _figure_part_container_kind(fig, pid)
            if not kind:
                continue
            pbox = notation.box_of(fig, list(fig.parts[pid].walk()), fig.matrix)
            # Skip slots/containers that hold a move destination (`data-place`) or have a sibling `<text>` over them.
            if any(notation.overlap(pbox, pb, slack=0.0) for pb in place_boxes):
                continue
            if any(notation.overlap(pbox, tb, slack=0.0) for tb in text_boxes):
                continue
            # Check if `pid` is ever visible in any figure beat of the film.
            fig_first_vis: int | None = None
            for g, ref in enumerate(refs):
                tl = ref.seen.tl
                if not isinstance(tl, runtime.Timeline):
                    continue
                figs = dict(tl.figures)
                trs = dict(tl.tracks_of)
                if fid not in figs or fid not in trs:
                    continue
                fig_obj = figs[fid]
                tr_obj = trs[fid]
                for t in all_samples[g]:
                    if not any(ov.kind == "figure" and ov.what == fid and ov.alpha(t) > VIS_FLOOR for ov in tl.overlays):
                        continue
                    mo = runtime.moment(fig_obj, tr_obj, t)
                    shown_map = {p: mo.shown[p] * mo.level[p] for p in fig_obj.parts}
                    if notation.visible(fig_obj, fig_obj.parts[pid], shown_map) > VIS_FLOOR:
                        fig_first_vis = g
                        break
                if fig_first_vis is not None:
                    break
            if fig_first_vis is None:
                continue
            ref = refs[fig_first_vis]
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="wordless_part",
                who=f"{fid}.{pid}",
                says=(
                    f"`{fid}.{pid}` is drawn as a {kind} in `cast/{fid}.svg` and becomes visible here, "
                    f"but holds no `<text>` element anywhere in the film (lint only)"
                ),
                fix=f"add a `<text>` element inside `{pid}` or remove the empty {kind} from `cast/{fid}.svg`",
                lint_only=True,
            ))

    return out

# Check 5: wordless_label ------------------------------------------------------------------------

def _first_label_value_in(s: Seen, member_id: str, actor_id: str) -> str:
    """Earliest non-empty label words shown on `actor_id` (or any actor of `member_id`) in `s`, or `''`."""
    d = s.drawings.get(member_id)
    if d is None or d.screen is not None or d.label is None:
        return ""
    cands = [a for a in s.tl.tracks if a.kind == "drawing" and a.id == actor_id]
    if not cands:
        cands = [a for a in s.tl.tracks if a.kind == "drawing" and a.member == member_id]
    for a in cands:
        vals = sorted(
            [(st, v) for st, _, v in a.values if v]
            + [(st, v) for st, _, p, v in a.points if v and stage._in_label_value(d, p, s.text_min)]
        )
        if vals:
            return vals[0][1]
        if a.name is not None and a.name != "":
            return a.name
    return ""

def wordless_label(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag each drawing member with a declared `label` whose label shows no words.

    Two cases are distinguished in code:
    - Whole-chapter (`lint_only=False`, refused in `make`/`redo`): the member's C line quotes words
      or declares a words-holding part (the same test `unquoted_words` uses), the member is visible
      in the chapter, and its label shows no words (no standing name, no value) in every sentence
      of that chapter in which the member is visible.
    - Lint only (`lint_only=True`): either the member's C line quotes no words and declares no
      words-holding part (e.g. a container whose drawing declared an unused label), or the label is
      empty for at least one whole sentence before receiving words later in the same chapter (a
      slot waiting for its value).

    Not a finding: a label hidden in the pose shown; a member not yet entered or already gone;
    windows and code blocks.
    """
    if not seens:
        return []
    refs = _film_sentences(seens)
    if not refs:
        return []

    by_chapter: dict[int, list[_SentRef]] = {}
    for ref in refs:
        by_chapter.setdefault(ref.chapter_n, []).append(ref)

    out: list[SyncFinding] = []
    for chapter_n, ch_refs in by_chapter.items():
        s = ch_refs[0].seen
        uncovered: list[tuple[_SentRef, list[float]]] = []
        for ref in ch_refs:
            samples = _sentence_samples(ref)
            if samples and not any(s.covered(t) for t in samples):
                uncovered.append((ref, samples))
        if not uncovered:
            continue

        seen_actors: set[str] = set()
        for a in s.tl.tracks:
            if a.kind != "drawing" or a.id in seen_actors:
                continue
            seen_actors.add(a.id)
            d = s.drawings.get(a.member)
            if d is None or d.screen is not None or d.label is None:
                continue
            lbl_part = d.label[0]

            first_empty_ref: _SentRef | None = None
            ever_has_words = False
            for ref, samples in uncovered:
                sent_has_words = False
                for t in samples:
                    if stage.presence(a, t) > VIS_FLOOR and stage._rendered_opacity(a, t, d, lbl_part) > VIS_FLOOR:
                        lw = stage._label_words(a, t, d, text_min=s.text_min)
                        if lw[0] or lw[1]:
                            sent_has_words = True
                            ever_has_words = True
                            break
                if sent_has_words:
                    continue
                if (
                    first_empty_ref is None
                    and all(stage.presence(a, t) > VIS_FLOOR for t in samples)
                    and all(stage._rendered_opacity(a, t, d, lbl_part) > VIS_FLOOR for t in samples)
                ):
                    first_empty_ref = ref

            if first_empty_ref is None:
                continue

            member = s.plan.cast.get(a.member)
            wpart = next((p for p in member.parts if story.words_part(p)), None) if member is not None else None
            has_own_words = member is not None and (bool(story.standing_name(member)) or wpart is not None)
            whole_chapter = not ever_has_words
            is_lint_only = not (whole_chapter and has_own_words)

            prev_val = ""
            for prev_s in seens:
                if prev_s.ch.n < chapter_n:
                    pv = _first_label_value_in(prev_s, a.member, a.id)
                    if pv:
                        prev_val = pv

            sample_val = prev_val or "text"
            member_parts = set(member.parts) if member is not None else set()
            valid_lbl_part = lbl_part if lbl_part and lbl_part in member_parts else ""
            example_part = valid_lbl_part or (wpart or "")

            if whole_chapter:
                says = (
                    f"`{a.id}` is visible in this chapter with its declared label showing no words in any sentence"
                    if not is_lint_only
                    else f"`{a.id}` is visible in this chapter with its declared label showing no words in any sentence (lint only)"
                )
            else:
                says = (
                    f"`{a.id}` is visible for the whole sentence with its declared label showing no words "
                    f"before a value arrives (lint only)"
                )
            if example_part:
                cmd = f"> {a.id}.{example_part} ({sample_val})"
                fix = (
                    f"write its words at its first sentence, e.g. `{cmd}`; "
                    f"a chapter does not inherit the last chapter's values "
                    f"(or quote `{a.member}`'s words in the plan's cast line)"
                )
            elif not has_own_words:
                fix = (
                    f"remove the unused label from `{a.member}`'s drawing "
                    f"(or quote `{a.member}`'s words in the plan's cast line)"
                )
            else:
                fix = (
                    f"write its words at its first sentence; "
                    f"a chapter does not inherit the last chapter's values "
                    f"(or quote `{a.member}`'s words in the plan's cast line)"
                )
            out.append(SyncFinding(
                chapter=chapter_n,
                sentence=first_empty_ref.global_idx + 1,
                seconds=first_empty_ref.film_t0,
                rule="wordless_label",
                who=a.id,
                says=says,
                fix=fix,
                lint_only=is_lint_only,
            ))

    return out

# Check 6: lost_value ----------------------------------------------------------------------------

def _part_values_in_sentence(
    s: Seen,
    a: stage.Actor,
    d: cast.Drawing,
    samples: Sequence[float],
) -> dict[str, str]:
    """Part values visibly held on drawing actor `a` by the end of `samples` (blank clears)."""
    held: dict[str, str] = {}
    for t in samples:
        if s.covered(t) or stage.presence(a, t) <= VIS_FLOOR:
            continue
        for pl in stage._part_value_placements(a, t, d, stage.place(a, t), s.text_min):
            if pl.u <= 0.0:
                continue
            if pl.inside and stage._rendered_opacity(a, t, d, pl.part) <= VIS_FLOOR:
                continue
            val = pl.text.replace("\u2009", " ")
            if val.strip():
                held[pl.part] = val
            else:
                held.pop(pl.part, None)
        if d.label is not None and stage._rendered_opacity(a, t, d, d.label[0]) > VIS_FLOOR:
            lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d, text_min=s.text_min)
            shown_lbl = (lbl_val if lbl_u > 0.0 else "") if a.name is not None else lbl_name
            for p_t, _, p_part, p_val in a.points:
                if p_val and p_t <= t + stage.EPS and stage._in_label_value(d, p_part, s.text_min):
                    val = p_val.replace("\u2009", " ")
                    if val.strip() and shown_lbl.strip():
                        held[p_part] = val
                    else:
                        held.pop(p_part, None)
    return held

def _written_parts_in_sentence(sen: story.Sentence, actor_id: str) -> list[str]:
    """Distinct part names of `actor_id` written with a non-empty value in `sen`, in order."""
    out: list[str] = []
    for c in sen.changes:
        match c:
            case Light(who=who, part=part, value=value):
                if str(who) == actor_id and value.strip():
                    part_s = str(part)
                    if part_s not in out:
                        out.append(part_s)
            case (
                Pose()
                | Move()
                | Link()
                | Exit()
                | Type()
                | Mark()
                | Hold()
                | Show()
                | Hide()
                | Dim()
                | LightInDiagram()
                | Draw()
                | MoveInDiagram()
                | Tint()
                | Write()
            ):
                pass
            case _ as never:
                assert_never(never)
    return out

def lost_value(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag each part P of drawing member M that held a value when chapter N-1 ended (in M's last
    visible sentence), is empty when chapter N first shows M, and has at least one other part of M
    written there (or before it, extending across consecutive restoring sentences in the same beat so
    members with more than two parts can be restored under `MOST_CHANGES = 2`).
    """
    if len(seens) < 2:
        return []
    refs = _film_sentences(seens)
    if not refs:
        return []

    by_chapter: dict[int, list[_SentRef]] = {}
    for ref in refs:
        by_chapter.setdefault(ref.chapter_n, []).append(ref)

    out: list[SyncFinding] = []
    is_lint_only = LOST_VALUE_LINT_ONLY
    suffix = " (lint only)" if is_lint_only else ""

    for chapter_n in sorted(by_chapter):
        if chapter_n <= 1 or (chapter_n - 1) not in by_chapter:
            continue
        prev_refs = by_chapter[chapter_n - 1]
        cur_refs = by_chapter[chapter_n]
        prev_s = prev_refs[0].seen
        cur_s = cur_refs[0].seen
        prev_samples = [_sentence_samples(r) for r in prev_refs]
        cur_samples = [_sentence_samples(r) for r in cur_refs]

        cur_actors: dict[str, stage.Actor] = {}
        for a in cur_s.tl.tracks:
            if a.kind == "drawing" and a.id not in cur_actors:
                cur_actors[a.id] = a

        seen_prev: set[str] = set()
        for a_prev in prev_s.tl.tracks:
            if a_prev.kind != "drawing" or a_prev.id in seen_prev:
                continue
            seen_prev.add(a_prev.id)
            d_prev = prev_s.drawings.get(a_prev.member)
            if d_prev is None or d_prev.screen is not None:
                continue
            a_cur = cur_actors.get(a_prev.id)
            if a_cur is None:
                continue
            d_cur = cur_s.drawings.get(a_cur.member)
            if d_cur is None or d_cur.screen is not None:
                continue

            last_idx: int | None = None
            for idx, samples in enumerate(prev_samples):
                if any(not prev_s.covered(t) and stage.presence(a_prev, t) > VIS_FLOOR for t in samples):
                    last_idx = idx
            if last_idx is None:
                continue

            held_prev = _part_values_in_sentence(prev_s, a_prev, d_prev, prev_samples[last_idx])
            if not held_prev:
                continue

            first_idx: int | None = None
            for idx, samples in enumerate(cur_samples):
                if any(not cur_s.covered(t) and stage.presence(a_cur, t) > VIS_FLOOR for t in samples):
                    first_idx = idx
                    break
            if first_idx is None:
                continue

            written_init: list[str] = []
            for j in range(first_idx + 1):
                for p in _written_parts_in_sentence(cur_s.ch.sentences[cur_refs[j].local_k], a_cur.id):
                    if p not in written_init:
                        written_init.append(p)
            if not written_init:
                continue

            # Allow restoring 3+ parts across consecutive sentences in the opening beat (`MOST_CHANGES = 2`).
            beat0 = cur_refs[first_idx].beat_key
            win_end = first_idx
            written_win = list(written_init)
            for j in range(first_idx + 1, len(cur_refs)):
                if cur_refs[j].beat_key != beat0:
                    break
                wp = _written_parts_in_sentence(cur_s.ch.sentences[cur_refs[j].local_k], a_cur.id)
                if not wp:
                    break
                win_end = j
                for p in wp:
                    if p not in written_win:
                        written_win.append(p)

            shown_cur: set[str] = set(written_win)
            for j in range(first_idx, win_end + 1):
                shown_cur.update(_part_values_in_sentence(cur_s, a_cur, d_cur, cur_samples[j]))

            first_ref = cur_refs[first_idx]
            for part, val in held_prev.items():
                if part in shown_cur:
                    continue
                other_written = [p for p in written_win if p != part]
                if not other_written:
                    continue
                if part in d_cur.parts and not any(
                    not cur_s.covered(t)
                    and stage.presence(a_cur, t) > VIS_FLOOR
                    and stage._rendered_opacity(a_cur, t, d_cur, part) > VIS_FLOOR
                    for j in range(first_idx, win_end + 1)
                    for t in cur_samples[j]
                ):
                    continue
                others_str = ", ".join(f"`{a_cur.id}.{p}`" for p in other_written)
                be = "is" if len(other_written) == 1 else "are"
                pron = "it" if len(other_written) == 1 else "them"
                says = (
                    f"`{a_cur.id}.{part}` held `{val}` when chapter {chapter_n - 1} ended and is empty "
                    f"when chapter {chapter_n} first shows `{a_cur.id}`, while {others_str} {be} written there: "
                    f"write `> {a_cur.id}.{part} ({val})` with {pron}, or write none of them.{suffix}"
                )
                out.append(SyncFinding(
                    chapter=chapter_n,
                    sentence=first_ref.global_idx + 1,
                    seconds=first_ref.film_t0,
                    rule="lost_value",
                    who=f"{a_cur.id}.{part}",
                    says=says,
                    fix="",
                    lint_only=is_lint_only,
                ))

    return out
