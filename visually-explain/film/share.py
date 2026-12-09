"""Measure how much of the 1920x1080 frame the lit subject takes per sentence.

Used by `script/measure-share` to tabulate frame-share statistics across film folders and by
`sync.small_subject` (lint-only) to flag consecutive runs of sentences where the lit subject
reads small on a phone (narrower than `WIDTH_FLOOR` and lower than `HEIGHT_FLOOR`).

Kept in its own read-only module outside `folder.FRAMES_CODE` (so render caches are never
invalidated) and outside `film/sync.py`.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import cast, figure as notation, screens
from .pictures import figure as runtime, stage

if TYPE_CHECKING:
    from .lint import Seen

WIDTH_FLOOR: float = 0.40
HEIGHT_FLOOR: float = 0.40
CANDIDATE_THRESHOLDS: tuple[float, ...] = (0.25, 0.33, 0.40, 0.50)

_VIS_FLOOR: float = 0.05


@dataclass(frozen=True)
class SentenceShare:
    """Measured frame share of the lit subject at the end of one spoken sentence."""

    chapter: int
    sentence: int  # 1-based film-wide sentence number
    local_sentence: int  # 0-based index in its chapter
    seconds: float  # sentence start in the film
    width_share: float
    height_share: float
    area_share: float
    measured: tuple[str, ...]  # ids measured (member, member.part, figure.part, or "card")
    text: str


@dataclass(frozen=True)
class SmallSubjectRun:
    """One consecutive run of sentences in a chapter whose lit subject is small both ways."""

    chapter: int
    start_sentence: int  # 1-based film-wide
    end_sentence: int  # 1-based film-wide (inclusive)
    seconds: float
    width_share: float
    height_share: float
    measured: tuple[str, ...]

    def who(self) -> str:
        if not self.measured:
            return "subject"
        if len(self.measured) <= 4:
            return ", ".join(self.measured)
        return ", ".join(self.measured[:4]) + f" (+{len(self.measured) - 4})"

    def says(self) -> str:
        w_pct = round(self.width_share * 100.0)
        h_pct = round(self.height_share * 100.0)
        if self.start_sentence == self.end_sentence:
            span = f"at sentence {self.start_sentence}"
        else:
            span = f"from sentence {self.start_sentence} to {self.end_sentence}"
        return (
            f"the lit subject takes {w_pct}% of the frame's width and {h_pct}% of its height "
            f"{span}; it reads small on a phone (lint only)"
        )


@dataclass(frozen=True)
class FolderSummary:
    """Per-folder summary statistics for `script/measure-share --summary`."""

    folder: str
    sentences: int
    median_width: float
    q1_width: float
    median_area: float
    q1_area: float
    under_width: dict[float, int]


def _quantile(values: Sequence[float], q: float) -> float:
    """Linear-interpolated quantile in [0, 1] (matches `statistics.median` at q=0.5)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = q * (len(ordered) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def _clip_box(box: stage.Box, bounds: stage.Box) -> stage.Box | None:
    """Clip `box` to `bounds`; return None if the intersection has zero width or height."""
    x0 = max(box[0], bounds[0])
    y0 = max(box[1], bounds[1])
    x1 = min(box[0] + box[2], bounds[0] + bounds[2])
    y1 = min(box[1] + box[3], bounds[1] + bounds[3])
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def _union_boxes(boxes: Sequence[stage.Box]) -> stage.Box | None:
    """Bounding box enclosing all `boxes`, or None when empty."""
    if not boxes:
        return None
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    return (x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0))


def _shares_of(boxes: Sequence[stage.Box]) -> tuple[float, float, float]:
    """Convert clipped 1920x1080 frame boxes to (width_share, height_share, area_share)."""
    frame_bounds: stage.Box = (0.0, 0.0, float(stage.WIDTH), float(stage.HEIGHT))
    clipped = [cb for b in boxes if (cb := _clip_box(b, frame_bounds)) is not None]
    box = _union_boxes(clipped)
    if box is None:
        return 0.0, 0.0, 0.0
    w_share = min(1.0, max(0.0, box[2] / float(stage.WIDTH)))
    h_share = min(1.0, max(0.0, box[3] / float(stage.HEIGHT)))
    return w_share, h_share, w_share * h_share


def _lit_floor(look: cast.Look) -> float:
    """Midpoint between quiet and full strength so dimmed members are excluded cleanly."""
    if look.quiet < 1.0 - 1e-6:
        return (1.0 + look.quiet) / 2.0
    return 0.99


def _figure_node_visible(
    fig: notation.Figure,
    n: notation.Node,
    shown: dict[str, float],
    drawn: Mapping[str, float],
) -> bool:
    if notation.visible(fig, n, shown) <= _VIS_FLOOR:
        return False
    for a in (n, *n.ancestors()):
        pid = a.get("id")
        if pid is not None and pid in drawn and drawn[pid] <= _VIS_FLOOR:
            return False
    return True


def _figure_node_level(n: notation.Node, level: Mapping[str, float]) -> float:
    lvl = 1.0
    for a in (n, *n.ancestors()):
        pid = a.get("id")
        if pid is not None and pid in level:
            lvl *= level[pid]
    return lvl


def _figure_node_box(
    fig: notation.Figure,
    n: notation.Node,
    matrices: Mapping[notation.Node, notation.Matrix],
    mo: runtime.Moment,
) -> stage.Box | None:
    """Bounding box of one painted node in a figure at `mo`, in 1920x1080 frame pixels."""
    if n.tag == "text":
        pid = n.get("id")
        if pid is not None and pid in mo.text:
            frm, to, u = mo.text[pid]
            txt = to if u >= 0.5 else frm
        else:
            txt = notation.content(n)
        if not txt:
            return None
        box, _ = notation.text_box(n, matrices[n], txt)
        return box
    local_pts = fig.local.get(n)
    if local_pts is None or not local_pts:
        return None
    m = matrices[n]
    pts = [notation.at(m, p[0], p[1]) for p in local_pts]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    pad = 0.0
    if n.inherited("stroke", "none") != "none" and float(n.inherited("stroke-opacity", "1")) > 0.0:
        sw_raw = n.inherited("stroke-width", "1").strip().removesuffix("px")
        pad = float(sw_raw) * notation.scale_of(m) / 2.0
    x0, x1 = min(xs) - pad, max(xs) + pad
    y0, y1 = min(ys) - pad, max(ys) + pad
    return (x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0))


def _measure_figure(
    fig: notation.Figure,
    tr: runtime.Tracks,
    t: float,
    look: cast.Look,
) -> tuple[float, float, float, tuple[str, ...]]:
    """Measure the lit subject of a figure overlay at `t`."""
    mo = runtime.moment(fig, tr, t)
    matrices = notation.matrices(fig, mo.moves)
    shown = {p: mo.shown[p] for p in fig.parts}
    vis_set = {n for n in fig.painted if _figure_node_visible(fig, n, shown, mo.drawn)}
    if not vis_set:
        return 0.0, 0.0, 0.0, ()

    floor = _lit_floor(look)
    boxes: list[stage.Box] = []
    measured: list[str] = []

    if mo.look > _VIS_FLOOR and mo.lit:
        for pid in mo.lit:
            part_node = fig.parts.get(pid)
            if part_node is None:
                continue
            part_boxes: list[stage.Box] = []
            for node in part_node.walk():
                if node in vis_set and _figure_node_level(node, mo.level) > floor:
                    nb = _figure_node_box(fig, node, matrices, mo)
                    if nb is not None:
                        part_boxes.append(nb)
            if part_boxes:
                boxes.extend(part_boxes)
                tag = f"{fig.id}.{pid}"
                if tag not in measured:
                    measured.append(tag)
        if not boxes:
            return 0.0, 0.0, 0.0, ()
        w_s, h_s, a_s = _shares_of(boxes)
        return w_s, h_s, a_s, tuple(measured)

    vis_ordered = [n for n in fig.painted if n in vis_set]
    lit_nodes = [n for n in vis_ordered if _figure_node_level(n, mo.level) > floor]
    if not lit_nodes:
        return 0.0, 0.0, 0.0, ()
    for node in lit_nodes:
        nb = _figure_node_box(fig, node, matrices, mo)
        if nb is None:
            continue
        boxes.append(nb)
        inner = fig.part_of(node)
        tag = f"{fig.id}.{inner}" if inner is not None else fig.id
        if tag not in measured:
            measured.append(tag)
    if not boxes:
        return 0.0, 0.0, 0.0, ()
    w_s, h_s, a_s = _shares_of(boxes)
    return w_s, h_s, a_s, tuple(measured)


def _measure_card(title: str) -> tuple[float, float, float, tuple[str, ...]]:
    """Measure a title card overlay's text footprint."""
    w = screens.advance(title, notation.CARD_FONT, "Geist")
    h = (notation.ASCENT + notation.DESCENT) * float(notation.CARD_FONT)
    x = (float(stage.WIDTH) - w) / 2.0
    y = (float(stage.HEIGHT) - h) / 2.0
    w_s, h_s, a_s = _shares_of([(x, y, w, h)])
    return w_s, h_s, a_s, ("card",)


def _project_stage_box(tl: stage.Timeline, t: float, box: stage.Box) -> stage.Box | None:
    """Project a stage-space box through every view it intersects at `t` and take the union."""
    aim = stage.camera(tl, t)
    vs: tuple[stage.View, ...] = aim if len(aim) == 2 else (aim,)
    tall = float(stage.HEIGHT) / len(vs)
    pieces: list[stage.Box] = []
    for j, (cx, cy, z) in enumerate(vs):
        projected: stage.Box = (
            float(stage.WIDTH) / 2.0 + (box[0] - cx) * z,
            j * tall + tall / 2.0 + (box[1] - cy) * z,
            box[2] * z,
            box[3] * z,
        )
        view_bounds: stage.Box = (0.0, j * tall, float(stage.WIDTH), tall)
        clipped = _clip_box(projected, view_bounds)
        if clipped is not None:
            pieces.append(clipped)
    return _union_boxes(pieces)


def _active_parts(a: stage.Actor, d: cast.Drawing, t: float) -> list[str]:
    """Parts of `a` (drawing or window) actively lit/pointed at `t`, preserving timeline order."""
    out: list[str] = []
    for s_p, e_p, part_name, _ in a.points:
        if (
            s_p - stage.FADE < t < e_p + stage.FADE
            and stage._window(t, s_p, e_p) > _VIS_FLOOR
            and part_name in d.parts
            and part_name not in out
        ):
            out.append(part_name)
    return out


def _measure_stage(
    tl: stage.Timeline,
    drawings: Mapping[str, cast.Drawing],
    t: float,
) -> tuple[float, float, float, tuple[str, ...]]:
    """Measure the lit subject of a stage beat (drawings, windows, or code blocks) at `t`."""
    vis = [
        (a, box, op)
        for a, box, op in stage.scene(tl, t)
        if a.kind != "link" and stage.presence(a, t) > _VIS_FLOOR
    ]
    if not vis:
        return 0.0, 0.0, 0.0, ()

    byid: dict[str, stage.Actor] = {a.id: a for a, _, _ in vis}
    floor = _lit_floor(tl.look)

    active_by_id: dict[str, list[str]] = {}
    for a, _, _ in vis:
        if a.kind == "drawing":
            d = drawings.get(a.member)
            if d is not None:
                pts = _active_parts(a, d, t)
                if pts:
                    active_by_id[a.id] = pts

    lit_entries: list[tuple[stage.Actor, stage.Box, float]] = []
    for a, box, op in vis:
        own_light = stage.light(a, t)
        if own_light > floor:
            lit_entries.append((a, box, op))
            continue
        target = stage.docked_to(a, t)
        if target is None:
            continue
        host = byid.get(str(target.host))
        if host is None or stage.light(host, t) <= floor:
            continue
        host_parts = active_by_id.get(host.id)
        if host_parts is None or len(host_parts) == 0:
            lit_entries.append((a, box, op))
        elif target.part is not None and str(target.part) in host_parts:
            lit_entries.append((a, box, op))

    chosen = lit_entries if lit_entries else vis

    frame_boxes: list[stage.Box] = []
    measured: list[str] = []
    for a, box, _ in chosen:
        if a.kind == "drawing":
            d = drawings.get(a.member)
            parts = active_by_id.get(a.id)
            if d is not None and parts is not None and len(parts) > 0:
                for p in parts:
                    pb = _project_stage_box(tl, t, stage._part_screen_box(d, p, box))
                    if pb is not None:
                        frame_boxes.append(pb)
                        tag = f"{a.id}.{p}"
                        if tag not in measured:
                            measured.append(tag)
                continue
        fb = _project_stage_box(tl, t, box)
        if fb is not None:
            frame_boxes.append(fb)
            if a.id not in measured:
                measured.append(a.id)

    w_s, h_s, a_s = _shares_of(frame_boxes)
    return w_s, h_s, a_s, tuple(measured)


def measure_chapter(s: Seen, sentence_offset: int = 0) -> list[SentenceShare]:
    """Measure the lit subject's frame share at sentence end for every sentence of one chapter."""
    if not s.tl.sentences or s.tl.seconds <= 0.0:
        return []
    out: list[SentenceShare] = []
    for k, sen in enumerate(s.ch.sentences):
        if k >= len(s.tl.sentences):
            break
        s0, s1 = s.tl.sentences[k]
        stl, frame_i = stage.still(s.tl, k)
        t = max(0, frame_i) / float(stage.FPS)

        ov: runtime.Overlay | None = None
        if isinstance(stl, runtime.Timeline):
            ov = next((o for o in stl.overlays if o.alpha(s1) >= 0.999), None)
            if ov is None:
                ov = next((o for o in stl.overlays if o.alpha(t) >= 0.999), None)

        if ov is not None and ov.kind == "card":
            w_s, h_s, a_s, measured = _measure_card(ov.what)
        elif ov is not None and ov.kind == "figure" and isinstance(stl, runtime.Timeline):
            fig = dict(stl.figures).get(ov.what)
            tr = dict(stl.tracks_of).get(ov.what)
            if fig is not None and tr is not None:
                w_s, h_s, a_s, measured = _measure_figure(fig, tr, t, stl.look)
            else:
                w_s, h_s, a_s, measured = 0.0, 0.0, 0.0, ()
        else:
            w_s, h_s, a_s, measured = _measure_stage(stl, s.drawings, t)

        out.append(
            SentenceShare(
                chapter=s.ch.n,
                sentence=sentence_offset + k + 1,
                local_sentence=k,
                seconds=s.start + s0,
                width_share=w_s,
                height_share=h_s,
                area_share=a_s,
                measured=measured,
                text=sen.text,
            )
        )
    return out


def measure_film(seens: Sequence[Seen]) -> list[SentenceShare]:
    """Measure the lit subject's frame share for every sentence across a staged film."""
    rows: list[SentenceShare] = []
    offset = 0
    for s in seens:
        rows.extend(measure_chapter(s, sentence_offset=offset))
        offset += len(s.ch.sentences)
    return rows


def small_subject_runs(
    rows: Sequence[SentenceShare],
    *,
    width_floor: float = WIDTH_FLOOR,
    height_floor: float = HEIGHT_FLOOR,
) -> list[SmallSubjectRun]:
    """Group consecutive sentences in a chapter whose lit subject is small both ways."""
    runs: list[SmallSubjectRun] = []
    cur: list[SentenceShare] = []

    def _flush() -> None:
        if not cur:
            return
        ids: list[str] = []
        for r in cur:
            for item in r.measured:
                if item not in ids:
                    ids.append(item)
        runs.append(
            SmallSubjectRun(
                chapter=cur[0].chapter,
                start_sentence=cur[0].sentence,
                end_sentence=cur[-1].sentence,
                seconds=cur[0].seconds,
                width_share=_quantile([r.width_share for r in cur], 0.5),
                height_share=_quantile([r.height_share for r in cur], 0.5),
                measured=tuple(ids),
            )
        )
        cur.clear()

    for row in rows:
        is_small = (
            bool(row.measured)
            and row.measured != ("card",)
            and row.width_share < width_floor - 1e-9
            and row.height_share < height_floor - 1e-9
        )
        if is_small:
            if cur and (cur[-1].chapter != row.chapter or row.sentence != cur[-1].sentence + 1):
                _flush()
            cur.append(row)
        else:
            _flush()
    _flush()
    return runs


def summarize_folder(
    folder: str,
    rows: Sequence[SentenceShare],
    thresholds: Sequence[float] = CANDIDATE_THRESHOLDS,
) -> FolderSummary:
    """Compute median and lowest quartile (Q1) of width and area shares, plus threshold counts."""
    widths = [r.width_share for r in rows]
    areas = [r.area_share for r in rows]
    under = {th: sum(1 for w in widths if w < th - 1e-9) for th in thresholds}
    return FolderSummary(
        folder=folder,
        sentences=len(rows),
        median_width=_quantile(widths, 0.5),
        q1_width=_quantile(widths, 0.25),
        median_area=_quantile(areas, 0.5),
        q1_area=_quantile(areas, 0.25),
        under_width=under,
    )
