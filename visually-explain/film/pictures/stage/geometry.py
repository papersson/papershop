"""SVG part bounding boxes, affines, closed-box detection, row growing, and pill geometry."""
from __future__ import annotations

import dataclasses
import functools
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

from ... import cast

from .model import (
    Actor,
    Box,
    DOCK_FILL,
    ENTER,
    EPS,
    FADE,
    HEIGHT,
    MONO,
    Move,
    NUMBER_FONT,
    RISE,
    SEAT_GAP,
    TEXT_MIN,
    VALUE_FONT,
    WIDTH,
    _Pt,
    _Seg,
    _number_font,
    ease,
)
from .moment import (
    PIECE,
    _docked_to,
    _in_label,
    _in_label_value,
    _label_words,
    _part_opacity,
    _part_words,
    place,
    presence,
    shifts,
)


# Where --------------------------------------------------------------------------------------------

def _extent(d: cast.Drawing, part: str) -> tuple[float, float, float, float]:
    """A part's box in drawing units, nested parts and rep/ring copies included: to size an arrival
    and place a number, never drawn."""
    pts: list[tuple[float, float]] = []

    def walk(pid: str, m: tuple[float, float, float, float, float, float]) -> None:
        for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", d.parts[pid]):
            at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
            if "data-part" in at:
                walk(at["data-part"], m)
                continue
            n = [float(v) for v in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", at.get("transform", ""))]
            mm = _mul(m, (n[0], n[1], n[2], n[3], n[4], n[5])) if len(n) == 6 else m
            f = lambda k: float(at.get(k, 0))
            if tag == "rect":
                xy = [(f("x"), f("y")), (f("x") + f("width"), f("y") + f("height"))]
            elif tag == "ellipse":
                xy = [(f("cx") - f("rx"), f("cy") - f("ry")), (f("cx") + f("rx"), f("cy") + f("ry"))]
            else:
                v = [float(x) for x in re.findall(r"-?\d*\.?\d+", at.get("points", "") + " " +
                                                  re.sub(r"[Aa][^A-Za-z]*", " ", at.get("d", "")).translate(
                                                      str.maketrans("MLCQSTZHVmlcqstzhv", " " * 18)))]
                xy = list(zip(v[0::2], v[1::2]))
            pts.extend((mm[0] * x + mm[2] * y + mm[4], mm[1] * x + mm[3] * y + mm[5]) for x, y in xy)

    walk(part, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    if not pts:
        px, py = d.pivots[part]
        return (px - 10, py - 10, 20, 20)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(max(xs) - min(xs), 1.0), max(max(ys) - min(ys), 1.0))

def _mul(
    m: tuple[float, float, float, float, float, float],
    n: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float, float, float, float]:
    a, b, c, d, e, f = m
    return (a * n[0] + c * n[1], b * n[0] + d * n[1], a * n[2] + c * n[3], b * n[2] + d * n[3],
            a * n[4] + c * n[5] + e, b * n[4] + d * n[5] + f)

def _seats(d: cast.Drawing, part: str, guests: Sequence[tuple[float, float]], k: float) -> list[Box]:
    """Boxes, in the host's drawing units, of the members resting in one part, in order of arrival: side by
    side along the part's longer side, centred on its pivot, each as large as its share of the part allows
    and never under its own least size. `guests` are (least width in px, height / width); k is px a unit."""
    _, _, pw, ph = _extent(d, part) if part else (0.0, 0.0, d.box[2] / 2, d.box[3] / 2)
    px, py = d.pivots[part] if part else (d.box[0] + d.box[2] / 2, d.box[1] + d.box[3] / 2)
    n, col = len(guests), ph > pw
    sizes = [(w := max(DOCK_FILL * (min(pw, ph / n / r) if col else min(pw / n, ph / r)), least / k), w * r)
             for least, r in guests]
    along = [h if col else w for w, h in sizes]
    gap = SEAT_GAP * sum(along) / n
    at = (py if col else px) - (sum(along) + gap * (n - 1)) / 2
    out: list[Box] = []
    for (w, h), a in zip(sizes, along):
        out.append((px - w / 2, at, w, h) if col else (at, py - h / 2, w, h))
        at += a + gap
    return out

@dataclass(frozen=True)
class _PartBox:
    """An empty closed box inside a drawing part that can hold a value centred inside it."""
    box: Box
    shape_idx: int
    fill: str
    is_sole: bool
    is_rect: bool = False

@dataclass(frozen=True)
class _BoxedPlacement:
    """Placement decision for one active part value on a drawing."""
    part: str
    text: str
    u: float
    box: _PartBox | None
    inside: bool
    font_local: float
    grown: bool = False
    unfit: bool = False
    extra_overrides: tuple[tuple[str, int, Box], ...] = ()

def _point_in_poly(px: float, py: float, pts: Sequence[tuple[float, float]]) -> bool:
    inside = False
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        if (y0 > py) != (y1 > py):
            denom = y1 - y0
            if denom != 0.0 and px < x0 + (py - y0) * (x1 - x0) / denom:
                inside = not inside
    return inside

def _sample_arc_py(
    x0: float,
    y0: float,
    rx: float,
    ry: float,
    phi_deg: float,
    large: bool,
    sweep: bool,
    x1: float,
    y1: float,
    steps: int = 8,
) -> list[tuple[float, float]]:
    if rx == 0.0 or ry == 0.0 or (x0 == x1 and y0 == y1):
        return [(x1, y1)]
    phi = math.radians(phi_deg)
    cp, sp = math.cos(phi), math.sin(phi)
    dx2, dy2 = (x0 - x1) / 2.0, (y0 - y1) / 2.0
    x1p = cp * dx2 + sp * dy2
    y1p = -sp * dx2 + cp * dy2
    rx, ry = abs(rx), abs(ry)
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1.0:
        s_lam = math.sqrt(lam)
        rx *= s_lam
        ry *= s_lam
    rx2, ry2 = rx * rx, ry * ry
    x1p2, y1p2 = x1p * x1p, y1p * y1p
    num = max(0.0, rx2 * ry2 - rx2 * y1p2 - ry2 * x1p2)
    den = rx2 * y1p2 + ry2 * x1p2
    coef = math.sqrt(num / den) if den > 0.0 else 0.0
    if large == sweep:
        coef = -coef
    cxp = coef * rx * y1p / ry
    cyp = -coef * ry * x1p / rx
    mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    cx = cp * cxp - sp * cyp + mx
    cy = sp * cxp + cp * cyp + my
    t0 = math.atan2((y1p - cyp) / ry, (x1p - cxp) / rx)
    t1 = math.atan2((-y1p - cyp) / ry, (-x1p - cxp) / rx)
    dt = (t1 - t0) % (2.0 * math.pi)
    if not sweep:
        dt = -((t0 - t1) % (2.0 * math.pi))
    out: list[tuple[float, float]] = []
    for k in range(1, steps + 1):
        ang = t0 + dt * (k / steps)
        ca, sa = math.cos(ang), math.sin(ang)
        out.append((cx + cp * rx * ca - sp * ry * sa, cy + sp * rx * ca + cp * ry * sa))
    return out

def _closed_box_path(d_attr: str) -> Box | None:
    """Bounding box of a single closed pill/rounded-box SVG path, or None if not a closed box path."""
    s = d_attr.strip()
    if not s or s[0] not in "Mm" or s[-1] not in "Zz":
        return None
    if len(re.findall(r"[Mm]", s)) != 1 or len(re.findall(r"[Zz]", s)) != 1:
        return None
    toks = cast.PATH.findall(s)
    if not toks:
        return None
    heads = [i for i, tok in enumerate(toks) if tok.isalpha()]
    pts: list[tuple[float, float]] = []
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0
    ctrl_x, ctrl_y = 0.0, 0.0
    prev_cmd = ""
    for i, j in zip(heads, [*heads[1:], len(toks)]):
        cmd = toks[i]
        up = cmd.upper()
        arity = cast.ARITY.get(up, -1)
        if arity < 0:
            return None
        try:
            vals = [float(v) for v in toks[i + 1:j]]
        except ValueError:
            return None
        if arity == 0:
            if vals:
                return None
            if up == "Z":
                cx, cy = sx, sy
                prev_cmd = up
            continue
        if not vals or len(vals) % arity != 0:
            return None
        rel = cmd.islower()
        for g in range(0, len(vals), arity):
            ox, oy = (cx, cy) if rel else (0.0, 0.0)
            if up == "M":
                nx, ny = ox + vals[g], oy + vals[g + 1]
                if g == 0:
                    sx, sy = nx, ny
                pts.append((nx, ny))
                cx, cy = nx, ny
            elif up == "L":
                nx, ny = ox + vals[g], oy + vals[g + 1]
                pts.append((nx, ny))
                cx, cy = nx, ny
            elif up == "H":
                nx = ox + vals[g]
                pts.append((nx, cy))
                cx = nx
            elif up == "V":
                ny = oy + vals[g]
                pts.append((cx, ny))
                cy = ny
            elif up == "Q":
                qx, qy = ox + vals[g], oy + vals[g + 1]
                nx, ny = ox + vals[g + 2], oy + vals[g + 3]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * cx + 2.0 * u * step * qx + step * step * nx,
                        u * u * cy + 2.0 * u * step * qy + step * step * ny,
                    ))
                ctrl_x, ctrl_y = qx, qy
                cx, cy = nx, ny
            elif up == "T":
                qx, qy = (2.0 * cx - ctrl_x, 2.0 * cy - ctrl_y) if prev_cmd in ("Q", "T") else (cx, cy)
                nx, ny = ox + vals[g], oy + vals[g + 1]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * cx + 2.0 * u * step * qx + step * step * nx,
                        u * u * cy + 2.0 * u * step * qy + step * step * ny,
                    ))
                ctrl_x, ctrl_y = qx, qy
                cx, cy = nx, ny
            elif up == "C":
                c1x, c1y = ox + vals[g], oy + vals[g + 1]
                c2x, c2y = ox + vals[g + 2], oy + vals[g + 3]
                nx, ny = ox + vals[g + 4], oy + vals[g + 5]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * u * cx + 3.0 * u * u * step * c1x + 3.0 * u * step * step * c2x + step * step * step * nx,
                        u * u * u * cy + 3.0 * u * u * step * c1y + 3.0 * u * step * step * c2y + step * step * step * ny,
                    ))
                ctrl_x, ctrl_y = c2x, c2y
                cx, cy = nx, ny
            elif up == "S":
                c1x, c1y = (2.0 * cx - ctrl_x, 2.0 * cy - ctrl_y) if prev_cmd in ("C", "S") else (cx, cy)
                c2x, c2y = ox + vals[g], oy + vals[g + 1]
                nx, ny = ox + vals[g + 2], oy + vals[g + 3]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * u * cx + 3.0 * u * u * step * c1x + 3.0 * u * step * step * c2x + step * step * step * nx,
                        u * u * u * cy + 3.0 * u * u * step * c1y + 3.0 * u * step * step * c2y + step * step * step * ny,
                    ))
                ctrl_x, ctrl_y = c2x, c2y
                cx, cy = nx, ny
            elif up == "A":
                rx, ry, phi_deg, flg_l, flg_s = vals[g], vals[g + 1], vals[g + 2], vals[g + 3], vals[g + 4]
                nx, ny = ox + vals[g + 5], oy + vals[g + 6]
                pts.extend(_sample_arc_py(cx, cy, rx, ry, phi_deg, bool(flg_l), bool(flg_s), nx, ny))
                cx, cy = nx, ny
            prev_cmd = up
    if len(pts) < 3:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    w, h = max_x - min_x, max_y - min_y
    if w <= 0.0 or h <= 0.0:
        return None
    area2 = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        area2 += x0 * y1 - x1 * y0
    if abs(area2) * 0.5 / (w * h) < 0.76:
        return None
    # Verify the inner 70% box corners lie inside the closed contour (rejects concave/notched shapes).
    for ix, iy in (
        (min_x + 0.15 * w, min_y + 0.15 * h),
        (max_x - 0.15 * w, min_y + 0.15 * h),
        (max_x - 0.15 * w, max_y - 0.15 * h),
        (min_x + 0.15 * w, max_y - 0.15 * h),
    ):
        if not _point_in_poly(ix, iy, pts):
            return None
    return (min_x, min_y, w, h)

def _elem_bbox(tag: str, at: dict[str, str]) -> Box | None:
    """Axis-aligned bounding box of a single compiled drawing element in drawing units."""
    nums_tr = [float(v) for v in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", at.get("transform", ""))]
    m: _Affine = (
        (nums_tr[0], nums_tr[1], nums_tr[2], nums_tr[3], nums_tr[4], nums_tr[5])
        if len(nums_tr) == 6
        else (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    )
    f = lambda k: float(at.get(k, "0") or "0")
    if tag == "rect":
        x, y, w, h = f("x"), f("y"), f("width"), f("height")
        xy = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    elif tag == "ellipse":
        cx, cy, rx, ry = f("cx"), f("cy"), f("rx"), f("ry")
        xy = [(cx - rx, cy - ry), (cx + rx, cy - ry), (cx + rx, cy + ry), (cx - rx, cy + ry)]
    else:
        raw_coords = at.get("points", "") + " " + re.sub(r"[Aa][^A-Za-z]*", " ", at.get("d", "")).translate(
            str.maketrans("MLCQSTZHVmlcqstzhv", " " * 18)
        )
        v = [float(val) for val in re.findall(r"-?\d*\.?\d+", raw_coords)]
        xy = list(zip(v[0::2], v[1::2]))
    if not xy:
        return None
    tpts = [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x, y in xy]
    xs = [p[0] for p in tpts]
    ys = [p[1] for p in tpts]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

@functools.lru_cache(maxsize=512)
def _part_box_from_frag(frag: str) -> _PartBox | None:
    """Detect an empty closed box (a rect or closed pill path holding no other shape) in a leaf part fragment."""
    if not frag or cast.PLACE.search(frag) is not None:
        return None
    raw_elems = re.findall(r"<(\w+) ([^>]*?)/>", frag)
    if not raw_elems:
        return None
    bboxes: list[Box | None] = []
    cands: list[tuple[int, Box, str, bool]] = []
    for idx, (tag, attrs) in enumerate(raw_elems):
        at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
        bboxes.append(_elem_bbox(tag, at))
        if "transform" in at:
            continue
        if tag == "rect":
            bx = float(at.get("x", "0") or "0")
            by = float(at.get("y", "0") or "0")
            bw = float(at.get("width", "0") or "0")
            bh = float(at.get("height", "0") or "0")
            if bw > 0.0 and bh > 0.0:
                cands.append((idx, (bx, by, bw, bh), at.get("fill", "none"), True))
        elif tag == "path":
            pbox = _closed_box_path(at.get("d", ""))
            if pbox is not None:
                cands.append((idx, pbox, at.get("fill", "none"), False))
    if len(raw_elems) == 1:
        if len(cands) == 1:
            idx0, box0, fill0, is_rect0 = cands[0]
            if box0[2] >= 8.0 and box0[3] >= 6.0:
                return _PartBox(box=box0, shape_idx=idx0, fill=fill0, is_sole=True, is_rect=is_rect0)
        return None

    # Multi-shape leaf part (e.g. a chain entry card with an inner empty field box, or a result/output
    # box with a connector arrow pointing into it): look for a unique empty box with no other shape
    # overlapping its interior, either enclosed by an outer frame or forming the main body of the part.
    valid_bs = [b for b in bboxes if b is not None]
    if valid_bs:
        ux0 = min(b[0] for b in valid_bs)
        uy0 = min(b[1] for b in valid_bs)
        ux1 = max(b[0] + b[2] for b in valid_bs)
        uy1 = max(b[1] + b[3] for b in valid_bs)
        part_area = max((ux1 - ux0) * (uy1 - uy0), 1.0)
    else:
        part_area = 1.0
    qualifying: list[_PartBox] = []
    for idx, (bx, by, bw, bh), fill, is_rect in cands:
        if bw < 24.0 or bh < 12.0 or bw < bh:
            continue
        inner: Box = (bx + 0.5, by + 0.5, bw - 1.0, bh - 1.0)
        has_enclosing = False
        blocked = False
        for j, ob in enumerate(bboxes):
            if j == idx or ob is None:
                continue
            ox, oy, ow, oh = ob
            if ox <= bx - 0.5 and oy <= by - 0.5 and ox + ow >= bx + bw + 0.5 and oy + oh >= by + bh + 0.5:
                has_enclosing = True
                continue
            if _overlaps(inner, ob):
                blocked = True
                break
        if not blocked and (has_enclosing or bw * bh >= 0.35 * part_area):
            qualifying.append(_PartBox(box=(bx, by, bw, bh), shape_idx=idx, fill=fill, is_sole=False, is_rect=is_rect))
    return qualifying[0] if len(qualifying) == 1 else None

def _part_box(d: cast.Drawing, part: str) -> _PartBox | None:
    """Return the empty closed box drawn for `part` (holding no other shape and no label), or None."""
    if d.screen is not None or not part or part not in d.parts:
        return None
    if _in_label(d, part):
        return None
    return _part_box_from_frag(d.parts[part])

def _box_font_size(box: Box, text: str) -> float:
    """Font size in drawing units for `text` centred inside `box` with the stage's usual inner margin."""
    _, _, bw, bh = box
    return min(0.72 * bh, cast.FIT * bw / (cast.MONO * max(len(text), 1)))

def _part_pose_scale(d: cast.Drawing, sh: dict[str, cast.Shift], part: str) -> float:
    """Cumulative pose scale applied to `part` via its nesting chain."""
    sc = 1.0
    cur = part
    while cur:
        sc *= abs(sh.get(cur, cast.Shift()).scale)
        cur = d.nesting.get(cur, "")
    return sc

def _numbered_parts(d: cast.Drawing) -> list[str]:
    """Parts of `d` drawn with automatic index digits beneath them (two or more numeric-suffix parts)."""
    numbered = [p for p in d.nesting if (m := PIECE.match(p)) and m[2].isdigit()]
    return numbered if len(numbered) > 1 else []

def _shown_numbered_parts(d: cast.Drawing, k: float, text_min: int = TEXT_MIN) -> list[str]:
    """Numbered parts of `d` whose automatic digits are drawn at scale `k`.

    In legacy films (`text_min <= TEXT_MIN`), every numbered part (when there are two or more) gets
    its digit, byte-for-byte unchanged. In 48 px films (`text_min > TEXT_MIN`), when `d`'s own
    digits cannot all be set apart from each other at the floor size at scale `k`, none of `d`'s
    digits are drawn.
    """
    numbered = _numbered_parts(d)
    if not numbered:
        return []
    if text_min <= TEXT_MIN:
        return numbered
    if k <= 0.0:
        return []
    number_font = _number_font(text_min)
    spans: list[tuple[float, float]] = []
    for p in numbered:
        nx, _, nw, _ = _extent(d, p)
        num_m = re.search(r"\d+$", p)
        if num_m is None:
            continue
        cx = (nx + nw / 2.0) * k
        tw = len(num_m[0]) * MONO * number_font
        spans.append((cx - tw / 2.0, cx + tw / 2.0))
    spans.sort()
    for idx in range(len(spans) - 1):
        if spans[idx][1] + 2.0 > spans[idx + 1][0]:
            return []
    return numbered

def _number_digit_boxes(
    d: cast.Drawing,
    k: float,
    number_font: int,
    *,
    text_min: int = TEXT_MIN,
) -> list[tuple[str, Box]]:
    """Drawing-unit text boxes of automatic digits under numbered parts of `d` at scale `k`."""
    numbered = _shown_numbered_parts(d, k, text_min)
    if not numbered or k <= 0.0:
        return []
    out: list[tuple[str, Box]] = []
    dy = d.box[1] + (d.box[3] - cast.PAD) + 0.28 * number_font / k
    dh = 0.8 * number_font / k
    for p in numbered:
        nx, _, nw, _ = _extent(d, p)
        num_m = re.search(r"\d+$", p)
        if num_m is None:
            continue
        dw = len(num_m[0]) * MONO * number_font / k
        out.append((p, (nx + nw / 2.0 - dw / 2.0, dy, dw, dh)))
    return out

def _part_column_width(d: cast.Drawing, part: str, numbered: Sequence[str]) -> float:
    """Horizontal column span (drawing units) of numbered `part` among its horizontal siblings."""
    px, _, pw, _ = _extent(d, part)
    cx = px + pw / 2.0
    xs = sorted(e[0] + e[2] / 2.0 for p in numbered for e in [_extent(d, p)])
    lefts = [xv for xv in xs if xv < cx - 1e-3]
    rights = [xv for xv in xs if xv > cx + 1e-3]
    pitches: list[float] = []
    if lefts:
        pitches.append(cx - lefts[-1])
    if rights:
        pitches.append(rights[0] - cx)
    return min(pitches) if pitches else pw

def _inside_box_clear_of_digits(
    d: cast.Drawing,
    part: str,
    pb: _PartBox,
    f_local: float,
    text: str,
    box: Box | None,
    k: float,
    sh: dict[str, cast.Shift] | None,
    rise: float,
    number_font: int,
    *,
    text_min: int = TEXT_MIN,
) -> bool:
    """Whether inside-box text for `part` stays clear of every numbered-part digit on `d`."""
    digit_boxes_d = [db for _, db in _number_digit_boxes(d, k, number_font, text_min=text_min)]
    if not digit_boxes_d:
        return True
    bx_p, by_p, bw_p, bh_p = pb.box
    tw_pv = len(text) * cast.MONO * f_local
    lbox_pv: Box = (
        bx_p + bw_p / 2.0 - tw_pv / 2.0,
        by_p + bh_p / 2.0 + 0.36 * f_local - 0.72 * f_local,
        tw_pv,
        0.8 * f_local,
    )
    if box is None:
        return not any(_box_overlaps_pad(lbox_pv, db, 2.0 / k) for db in digit_boxes_d)
    chain_pv: list[str] = []
    cur_pv = part
    while cur_pv:
        chain_pv.append(cur_pv)
        cur_pv = d.nesting.get(cur_pv, "")
    chain_pv.reverse()
    m_pv: _Affine = (k, 0.0, 0.0, k, box[0] - d.box[0] * k, box[1] + rise - d.box[1] * k)
    sh_map = sh or {}
    for pid_pv in chain_pv:
        m_pv = _mul_affine(m_pv, _shift_matrix(sh_map.get(pid_pv, cast.Shift()), d.pivots[pid_pv]))
    sb_pv = _transform_box(m_pv, lbox_pv)
    return not any(
        _box_overlaps_pad(
            sb_pv,
            (box[0] + (db[0] - d.box[0]) * k, box[1] + (db[1] - d.box[1]) * k, db[2] * k, db[3] * k),
            2.0,
        )
        for db in digit_boxes_d
    )

@functools.lru_cache(maxsize=512)
def _part_rows_cached(
    parts_items: tuple[tuple[str, str], ...],
    nesting_items: tuple[tuple[str, str], ...],
    label_part: str | None,
) -> tuple[tuple[str, ...], ...]:
    """Horizontal rows of sibling parts (numbered or unnumbered boxes lined up in a row)."""
    parts_map = dict(parts_items)
    nesting_map = dict(nesting_items)
    d = cast.Drawing(
        "",
        (0.0, 0.0, 1.0, 1.0),
        parts_map,
        {p: (0.0, 0.0) for p in parts_map},
        nesting_map,
        {},
        (label_part, 0.0, 0.0, 1.0, 1.0) if label_part is not None else None,
    )
    numbered_set = frozenset(_numbered_parts(d))
    by_parent: dict[str, list[str]] = {}
    all_by_parent: dict[str, list[str]] = {}
    box_of: dict[str, Box] = {}
    for p, parent in nesting_map.items():
        if not p or p not in parts_map:
            continue
        all_by_parent.setdefault(parent, []).append(p)
        if _in_label(d, p):
            continue
        pb = _part_box_from_frag(parts_map[p])
        if p in numbered_set or pb is not None:
            by_parent.setdefault(parent, []).append(p)
            box_of[p] = pb.box if pb is not None else _extent(d, p)

    rows: list[tuple[str, ...]] = []
    for parent, cands in by_parent.items():
        if len(cands) < 2:
            continue

        def _aligned(pa: str, pb_id: str) -> bool:
            ba, bb = box_of[pa], box_of[pb_id]
            ov_y = min(ba[1] + ba[3], bb[1] + bb[3]) - max(ba[1], bb[1])
            if ov_y < 0.5 * min(ba[3], bb[3]):
                return False
            cya, cyb = ba[1] + ba[3] / 2.0, bb[1] + bb[3] / 2.0
            return abs(cya - cyb) <= 0.35 * max(ba[3], bb[3])

        visited: set[str] = set()
        for start in cands:
            if start in visited:
                continue
            comp: list[str] = []
            stack = [start]
            visited.add(start)
            while stack:
                cur = stack.pop()
                comp.append(cur)
                for nxt in cands:
                    if nxt not in visited and _aligned(cur, nxt):
                        visited.add(nxt)
                        stack.append(nxt)
            if len(comp) < 2:
                continue
            comp.sort(key=lambda pid: (box_of[pid][0] + box_of[pid][2] / 2.0, pid))
            ok_horiz = True
            for i in range(len(comp) - 1):
                ba, bb = box_of[comp[i]], box_of[comp[i + 1]]
                if min(ba[0] + ba[2], bb[0] + bb[2]) - max(ba[0], bb[0]) > 2.0:
                    ok_horiz = False
                    break
                if (bb[0] + bb[2] / 2.0) <= (ba[0] + ba[2] / 2.0) + 1e-3:
                    ok_horiz = False
                    break
            if not ok_horiz:
                continue
            comp_set = set(comp)
            non_row_sibs = [
                _extent(d, q)
                for q in all_by_parent.get(parent, ())
                if q not in comp_set
            ]
            seg: list[str] = [comp[0]]
            for i in range(len(comp) - 1):
                ba, bb = box_of[comp[i]], box_of[comp[i + 1]]
                split = False
                for eq in non_row_sibs:
                    q_cx = eq[0] + eq[2] / 2.0
                    if ba[0] + ba[2] - 1.0 < q_cx < bb[0] + 1.0:
                        if min(eq[1] + eq[3], max(ba[1] + ba[3], bb[1] + bb[3])) - max(eq[1], min(ba[1], bb[1])) > 0.0:
                            split = True
                            break
                if split:
                    if len(seg) >= 2:
                        rows.append(tuple(seg))
                    seg = [comp[i + 1]]
                else:
                    seg.append(comp[i + 1])
            if len(seg) >= 2:
                rows.append(tuple(seg))
    rows.sort(key=lambda r: (min(box_of[p][1] for p in r), r))
    return tuple(rows)

def _part_rows(d: cast.Drawing) -> tuple[tuple[str, ...], ...]:
    """Horizontal rows of sibling parts on `d` (numbered or unnumbered boxes in a line)."""
    if d.screen is not None or not d.nesting:
        return ()
    label_part = d.label[0] if d.label is not None else None
    return _part_rows_cached(tuple(sorted(d.parts.items())), tuple(sorted(d.nesting.items())), label_part)

def _part_row(d: cast.Drawing, part: str) -> tuple[str, ...]:
    """The horizontal sibling row containing `part`, or `()` if `part` is not in a row."""
    for row in _part_rows(d):
        if part in row:
            return row
    return ()

def _numbered_rows(d: cast.Drawing) -> tuple[tuple[str, ...], ...]:
    """Horizontal rows whose parts are all numbered parts (words-above-a-row-of-slots exception)."""
    numbered_set = frozenset(_numbered_parts(d))
    if not numbered_set:
        return ()
    return tuple(row for row in _part_rows(d) if all(p in numbered_set for p in row))

def _numbered_row(d: cast.Drawing, part: str) -> tuple[str, ...]:
    """The numbered-part horizontal row containing `part`, or `()` if none."""
    for row in _numbered_rows(d):
        if part in row:
            return row
    return ()

def _is_cell_part(d: cast.Drawing, part: str) -> bool:
    """Whether `part` is a box-like cell (not in a row of numbered parts) whose value must sit inside it."""
    return _part_box(d, part) is not None and not _numbered_row(d, part)

def _row_outside_parts(
    d: cast.Drawing,
    part_values: Sequence[tuple[str, str]],
    k: float,
    text_min: int,
    number_font: int,
    *,
    pose_scales: dict[str, float] | None = None,
    box: Box | None = None,
    sh: dict[str, cast.Shift] | None = None,
    rise: float = 0.0,
) -> frozenset[str]:
    """Numbered-row parts forced outside because at least one value written to that numbered row
    does not fit inside at `text_min`."""
    if text_min <= TEXT_MIN or d.screen is not None or k <= 0.0 or not part_values:
        return frozenset()
    rows = _numbered_rows(d)
    if not rows:
        return frozenset()
    numbered = _numbered_parts(d)
    out: set[str] = set()
    for row in rows:
        row_set = frozenset(row)
        vals = [(p, txt) for p, txt in part_values if txt and p in row_set]
        if not vals:
            continue
        any_outside = False
        for p, txt in vals:
            pb = _part_box(d, p)
            if pb is None:
                any_outside = True
                break
            f_loc = _box_font_size(pb.box, txt)
            p_sc = pose_scales.get(p, 1.0) if pose_scales is not None else 1.0
            if f_loc * k * p_sc < text_min - 1e-6:
                any_outside = True
                break
            if p in numbered and not _inside_box_clear_of_digits(
                d, p, pb, f_loc, txt, box, k, sh, rise, number_font, text_min=text_min,
            ):
                any_outside = True
                break
        if any_outside:
            out.update(row)
    return frozenset(out)

def _actor_row_outside(
    d: cast.Drawing,
    home: Box,
    moves: Sequence[Move],
    poses: Sequence[tuple[float, str, str]],
    points: Sequence[tuple[float, float, str, str]],
    text_min: int,
) -> frozenset[str]:
    """Chapter-wide numbered-row placement decision for an actor: if any value written to a row of
    numbered parts in the chapter cannot fit inside its box at any width/pose scale the actor holds
    while that value is active, all values on that numbered row go outside."""
    if text_min <= TEXT_MIN or d.screen is not None or d.box[2] <= 0.0:
        return frozenset()
    val_events = [(s, p, v) for s, _, p, v in points if v and not _in_label_value(d, p, text_min)]
    if not val_events or not _numbered_rows(d):
        return frozenset()

    def _width_at(t: float) -> float:
        w = home[2]
        for m in moves:
            if t < m.t0:
                break
            u = ease((t - m.t0) / (m.t1 - m.t0)) if m.t1 > m.t0 else 1.0
            w = m.a[2] + (m.b[2] - m.a[2]) * u
        return w

    first_val_t = min(s for s, _, _ in val_events)
    active_widths = [w for w in (_width_at(s) for s, _, _ in val_events) if w > 0.0]
    active_widths.extend(m.b[2] for m in moves if m.b[2] > 0.0 and m.t1 >= first_val_t - FADE)
    if not active_widths and home[2] > 0.0:
        active_widths.append(home[2])
    if not active_widths:
        return frozenset()
    min_k = min(active_widths) / d.box[2]
    pose_names: set[str] = set()
    for _, frm, to in poses:
        pose_names.add(frm)
        pose_names.add(to)
    all_vals = [(p, v) for _, p, v in val_events]
    min_scales: dict[str, float] = {}
    for p, _ in all_vals:
        if p in min_scales:
            continue
        scales = [
            _part_pose_scale(d, d.poses.get(pn, {}), p)
            for pn in pose_names
            if _part_opacity(d, pn, p) > 1e-6
        ]
        min_scales[p] = min(scales) if scales else 1.0
    return _row_outside_parts(
        d, all_vals, min_k, text_min, _number_font(text_min), pose_scales=min_scales,
    )

def _part_affine(d: cast.Drawing, part: str, sh: dict[str, cast.Shift] | None) -> _Affine:
    """Cumulative pose affine matrix of `part` in root drawing coordinates."""
    m: _Affine = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    if sh is None or not sh or not part:
        return m
    chain_p: list[str] = []
    cur = part
    while cur:
        chain_p.append(cur)
        cur = d.nesting.get(cur, "")
    chain_p.reverse()
    for pid in chain_p:
        m = _mul_affine(m, _shift_matrix(sh.get(pid, cast.Shift()), d.pivots[pid]))
    return m

def _part_pose_turn(d: cast.Drawing, sh: dict[str, cast.Shift] | None, part: str) -> float:
    """Sum of absolute pose rotations along `part`'s nesting chain."""
    if sh is None or not sh:
        return 0.0
    total = 0.0
    cur = part
    while cur:
        total += abs(sh.get(cur, cast.Shift()).turn)
        cur = d.nesting.get(cur, "")
    return total

def _grow_part_box(
    d: cast.Drawing,
    part: str,
    pb: _PartBox,
    text: str,
    k: float,
    p_scale: float,
    text_min: int,
    *,
    box: Box | None = None,
    sh: dict[str, cast.Shift] | None = None,
    rise: float = 0.0,
) -> Box | None:
    """Grow a non-row box-like rect part in drawing space to hold `text` at `text_min` px where there
    is room inside `d.box` (and any enclosing frame) without colliding with other shapes or labels."""
    if not pb.is_rect or k <= 0.0 or p_scale <= 0.0 or _part_pose_turn(d, sh, part) > 1e-3:
        return None
    bx, by, bw, bh = pb.box
    need_w = text_min * cast.MONO * max(len(text), 1) / (cast.FIT * k * p_scale) + 0.05
    need_h = text_min / (0.72 * k * p_scale) + 0.05
    want_w = max(bw, need_w)
    want_h = max(bh, need_h)

    m_part = _part_affine(d, part, sh)
    sc_x, sc_y, tx_p, ty_p = m_part[0], m_part[3], m_part[4], m_part[5]
    if abs(sc_x) <= 1e-6 or abs(sc_y) <= 1e-6:
        return None

    def _root_to_local(rb: Box) -> Box:
        x0 = (rb[0] - tx_p) / sc_x
        y0 = (rb[1] - ty_p) / sc_y
        x1 = (rb[0] + rb[2] - tx_p) / sc_x
        y1 = (rb[1] + rb[3] - ty_p) / sc_y
        lx, ly = min(x0, x1), min(y0, y1)
        return (lx, ly, abs(x1 - x0), abs(y1 - y0))

    dbox_loc = _root_to_local((d.box[0] + 1.0, d.box[1] + 1.0, max(d.box[2] - 2.0, 1.0), max(d.box[3] - 2.0, 1.0)))
    lim_x0 = min(bx, dbox_loc[0])
    lim_y0 = min(by, dbox_loc[1])
    lim_x1 = max(bx + bw, dbox_loc[0] + dbox_loc[2])
    lim_y1 = max(by + bh, dbox_loc[1] + dbox_loc[3])

    obstacles: list[Box] = []
    for pid, frag in d.parts.items():
        m_pid = _part_affine(d, pid, sh) if pid != part else m_part
        s_idx = 0
        for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", frag):
            at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
            if "data-part" in at:
                continue
            cur_idx = s_idx
            s_idx += 1
            if pid == part and cur_idx == pb.shape_idx:
                continue
            eb = _elem_bbox(tag, at)
            if eb is None:
                continue
            ob = eb if pid == part else _root_to_local(_transform_box(m_pid, eb))
            ox, oy, ow, oh = ob
            if ox <= bx - 0.5 and oy <= by - 0.5 and ox + ow >= bx + bw + 0.5 and oy + oh >= by + bh + 0.5:
                lim_x0 = max(lim_x0, min(bx, ox + 2.0))
                lim_y0 = max(lim_y0, min(by, oy + 2.0))
                lim_x1 = min(lim_x1, max(bx + bw, ox + ow - 2.0))
                lim_y1 = min(lim_y1, max(by + bh, oy + oh - 2.0))
            else:
                obstacles.append(ob)
    if d.label is not None:
        l_pid, lx, ly, lw, lh = d.label
        lbox_raw: Box = (lx, ly, lw, lh)
        lob = lbox_raw if l_pid == part else _root_to_local(_transform_box(_part_affine(d, l_pid, sh), lbox_raw))
        obstacles.append(lob)

    x_lo = max(lim_x0, bx + bw - want_w)
    x_hi = min(lim_x1 - want_w, bx)
    y_lo = max(lim_y0, by + bh - want_h)
    y_hi = min(lim_y1 - want_h, by)
    if x_lo > x_hi + 1e-6 or y_lo > y_hi + 1e-6:
        return None

    gx0 = min(max(bx + (bw - want_w) / 2.0, x_lo), x_hi)
    gy0 = min(max(by + (bh - want_h) / 2.0, y_lo), y_hi)
    xs_raw: list[float] = [gx0, bx, bx + bw - want_w, x_lo, x_hi]
    ys_raw: list[float] = [gy0, by, by + bh - want_h, y_lo, y_hi]
    for ox, oy, ow, oh in obstacles:
        xs_raw.extend((ox - want_w - 0.5, ox + ow + 0.5))
        ys_raw.extend((oy - want_h - 0.5, oy + oh + 0.5))
    xs = _dedup_coords(xs_raw, x_lo, x_hi)
    ys = _dedup_coords(ys_raw, y_lo, y_hi)

    obs_pads = [(ob, 0.0 if _box_overlaps_pad(pb.box, ob, 0.5) else 0.45) for ob in obstacles]
    orig_cx, orig_cy = bx + bw / 2.0, by + bh / 2.0
    m_screen = (
        _mul_affine((k, 0.0, 0.0, k, box[0] - d.box[0] * k, box[1] + rise - d.box[1] * k), m_part)
        if box is not None
        else None
    )

    for gx, gy in sorted(
        ((x, y) for x in xs for y in ys),
        key=lambda p: math.hypot((p[0] + want_w / 2.0) - orig_cx, (p[1] + want_h / 2.0) - orig_cy),
    ):
        cand: Box = (gx, gy, want_w, want_h)
        if any(_overlaps(cand, ob) if pad == 0.0 else _box_overlaps_pad(cand, ob, pad) for ob, pad in obs_pads):
            continue
        if m_screen is not None:
            sb = _transform_box(m_screen, cand)
            if sb[0] < 0.0 or sb[1] < 0.0 or sb[0] + sb[2] > WIDTH or sb[1] + sb[3] > HEIGHT:
                continue
        return cand
    return None

def _actor_screen_bounds(a: Actor, box: Box) -> Box:
    """Allowed screen-space box `(x0, y0, w, h)` for growing `a`'s cells and enclosing parent box."""
    if a.grow_slack is None:
        return (2.0, 2.0, float(WIDTH) - 4.0, float(HEIGHT) - 4.0)
    sl_l, sl_r, sl_t, sl_b = a.grow_slack
    x0 = max(2.0, box[0] - sl_l)
    y0 = max(2.0, box[1] - sl_t)
    x1 = min(float(WIDTH) - 2.0, box[0] + box[2] + sl_r)
    y1 = min(float(HEIGHT) - 2.0, box[1] + box[3] + sl_b)
    return (x0, y0, max(1.0, x1 - x0), max(1.0, y1 - y0))

def _actor_grow_slack(
    a: Actor,
    tracks: Sequence[Actor],
    d: cast.Drawing,
    text_min: int,
    seconds: float,
    sentences: Sequence[tuple[float, float]],
) -> tuple[float, float, float, float] | None:
    """Maximum `(left, right, top, bottom)` screen-pixel expansion around `a` clear of other visible
    members and frame edges while any box-like cell value on `a` is active."""
    if text_min <= TEXT_MIN or a.kind != "drawing" or a.is_screen:
        return None
    cell_times = [
        s for s, _, p, v in a.points
        if v and not _in_label_value(d, p, text_min) and _is_cell_part(d, p)
    ]
    if not cell_times:
        return None
    first_t = min(cell_times)
    end_t = min(a.leave, seconds)
    raw_times: list[float] = [s + FADE for s in cell_times]
    for s0, s1 in sentences:
        raw_times.extend((s0 + 0.1, (s0 + s1) / 2.0, max(s0, s1 - 0.05)))
    for tr_o in tracks:
        for mv in tr_o.moves:
            raw_times.append(mv.t1)
    samples = sorted({
        round(min(max(first_t, t), max(first_t, end_t - 0.01)), 3)
        for t in raw_times
        if math.isfinite(t) and first_t - EPS <= t <= end_t + EPS
    })
    if not samples:
        samples = [first_t]

    min_l, min_r, min_t, min_b = math.inf, math.inf, math.inf, math.inf
    seen_any = False
    for t in samples:
        if presence(a, t) <= 0.05:
            continue
        seen_any = True
        ab = place(a, t)
        ax0, ay0, aw, ah = ab
        ax1, ay1 = ax0 + aw, ay0 + ah
        cl_l = max(0.0, ax0 - 8.0)
        cl_r = max(0.0, float(WIDTH) - 8.0 - ax1)
        cl_t = max(0.0, ay0 - 8.0)
        cl_b = max(0.0, float(HEIGHT) - 8.0 - ay1)
        dt_a = _docked_to(a, t)
        for o in tracks:
            if o.id == a.id or o.kind == "link" or presence(o, t) <= 0.05:
                continue
            dt_o = _docked_to(o, t)
            if dt_o is not None and str(dt_o.host) == a.id:
                continue
            if dt_a is not None and str(dt_a.host) == o.id:
                continue
            ob = place(o, t)
            ox0, oy0, ow, oh = ob
            ox1, oy1 = ox0 + ow, oy0 + oh
            if oy0 < ay1 + 8.0 and oy1 > ay0 - 8.0:
                if ox1 <= ax0 + 1.0:
                    cl_l = min(cl_l, max(0.0, ax0 - ox1 - 8.0))
                if ox0 >= ax1 - 1.0:
                    cl_r = min(cl_r, max(0.0, ox0 - ax1 - 8.0))
            if ox0 < ax1 + 8.0 and ox1 > ax0 - 8.0:
                if oy1 <= ay0 + 1.0:
                    cl_t = min(cl_t, max(0.0, ay0 - oy1 - 8.0))
                if oy0 >= ay1 - 1.0:
                    cl_b = min(cl_b, max(0.0, oy0 - ay1 - 8.0))
        min_l = min(min_l, cl_l)
        min_r = min(min_r, cl_r)
        min_t = min(min_t, cl_t)
        min_b = min(min_b, cl_b)
    if not seen_any:
        return None
    return (min_l, min_r, min_t, min_b)

def _grow_row_and_parent(
    d: cast.Drawing,
    row: tuple[str, ...],
    texts_by_part: dict[str, str],
    k: float,
    text_min: int,
    *,
    box: Box | None = None,
    sh: dict[str, cast.Shift] | None = None,
    rise: float = 0.0,
    screen_bounds: Box | None = None,
) -> tuple[dict[str, Box], tuple[tuple[str, int, Box], ...]] | None:
    """Grow a box-like rect cell (or unnumbered horizontal row of cells) and its enclosing parent
    rect(s) in root drawing space to hold `texts_by_part` at `text_min` px where there is room
    clear of non-enclosing obstacles and inside `screen_bounds`.

    Returns `(local_cell_boxes, extra_parent_overrides)` or `None` when it cannot fit."""
    if not row or k <= 0.0:
        return None
    pb_of: dict[str, _PartBox] = {}
    m_of: dict[str, _Affine] = {}
    rb_of: dict[str, Box] = {}
    want_rw: dict[str, float] = {}
    want_rh: dict[str, float] = {}
    for p in row:
        pb = _part_box(d, p)
        if pb is None or not pb.is_rect or _part_pose_turn(d, sh, p) > 1e-3:
            return None
        m_p = _part_affine(d, p, sh)
        if abs(m_p[0]) <= 1e-6 or abs(m_p[3]) <= 1e-6:
            return None
        rb_p = _transform_box(m_p, pb.box)
        pb_of[p] = pb
        m_of[p] = m_p
        rb_of[p] = rb_p
        if p in texts_by_part:
            txt_p = texts_by_part[p]
            need_rw = text_min * cast.MONO * max(len(txt_p), 1) / (cast.FIT * k) + 0.05
            need_rh = text_min / (0.72 * k) + 0.05
            want_rw[p] = max(rb_p[2], need_rw)
            want_rh[p] = max(rb_p[3], need_rh)
        else:
            want_rw[p] = rb_p[2]
            want_rh[p] = rb_p[3]

    def _inv_box(m_a: _Affine, rb: Box) -> Box:
        sx, sy, tx_a, ty_a = m_a[0], m_a[3], m_a[4], m_a[5]
        x0 = (rb[0] - tx_a) / sx
        y0 = (rb[1] - ty_a) / sy
        x1 = (rb[0] + rb[2] - tx_a) / sx
        y1 = (rb[1] + rb[3] - ty_a) / sy
        lx, ly = min(x0, x1), min(y0, y1)
        return (lx, ly, abs(x1 - x0), abs(y1 - y0))

    ux0 = min(rb_of[p][0] for p in row)
    uy0 = min(rb_of[p][1] for p in row)
    ux1 = max(rb_of[p][0] + rb_of[p][2] for p in row)
    uy1 = max(rb_of[p][1] + rb_of[p][3] for p in row)
    orig_cx, orig_cy = (ux0 + ux1) / 2.0, (uy0 + uy1) / 2.0

    row_set = frozenset(row)
    enclosing_rects: list[tuple[str, int, Box, _Affine, tuple[float, float, float, float]]] = []
    hard_lim: list[Box] = []
    obstacles: list[Box] = []
    for pid, frag in d.parts.items():
        m_pid = _part_affine(d, pid, sh)
        s_idx = 0
        for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", frag):
            at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
            if "data-part" in at:
                continue
            cur_idx = s_idx
            s_idx += 1
            if pid in row_set and cur_idx == pb_of[pid].shape_idx:
                continue
            eb = _elem_bbox(tag, at)
            if eb is None:
                continue
            ob = _transform_box(m_pid, eb)
            ox, oy, ow, oh = ob
            if ox <= ux0 - 0.5 and oy <= uy0 - 0.5 and ox + ow >= ux1 + 0.5 and oy + oh >= uy1 + 0.5:
                if tag == "rect" and _part_pose_turn(d, sh, pid) <= 1e-3 and abs(m_pid[0]) > 1e-6 and abs(m_pid[3]) > 1e-6:
                    pad_l = min(max(ux0 - ox, 2.0), 12.0)
                    pad_r = min(max((ox + ow) - ux1, 2.0), 12.0)
                    pad_t = min(max(uy0 - oy, 2.0), 10.0)
                    pad_b = min(max((oy + oh) - uy1, 2.0), 10.0)
                    enclosing_rects.append((pid, cur_idx, ob, m_pid, (pad_l, pad_r, pad_t, pad_b)))
                else:
                    hard_lim.append((ox + 2.0, oy + 2.0, max(1.0, ow - 4.0), max(1.0, oh - 4.0)))
            else:
                obstacles.append(ob)
    if d.label is not None:
        l_pid, lx, ly, lw, lh = d.label
        obstacles.append(_transform_box(_part_affine(d, l_pid, sh), (lx, ly, lw, lh)))

    if box is not None:
        sb_lim = screen_bounds if screen_bounds is not None else (2.0, 2.0, float(WIDTH) - 4.0, float(HEIGHT) - 4.0)
        lim_x0 = d.box[0] + (sb_lim[0] - box[0]) / k
        lim_y0 = d.box[1] + (sb_lim[1] - (box[1] + rise)) / k
        lim_x1 = d.box[0] + (sb_lim[0] + sb_lim[2] - box[0]) / k
        lim_y1 = d.box[1] + (sb_lim[1] + sb_lim[3] - (box[1] + rise)) / k
    else:
        lim_x0 = d.box[0] - d.box[2]
        lim_y0 = d.box[1] - d.box[3]
        lim_x1 = d.box[0] + 2.0 * d.box[2]
        lim_y1 = d.box[1] + 2.0 * d.box[3]
    for hx, hy, hw, hh in hard_lim:
        lim_x0 = max(lim_x0, min(ux0, hx))
        lim_y0 = max(lim_y0, min(uy0, hy))
        lim_x1 = min(lim_x1, max(ux1, hx + hw))
        lim_y1 = min(lim_y1, max(uy1, hy + hh))

    max_pad_l = max((pds[0] for _, _, _, _, pds in enclosing_rects), default=0.0)
    max_pad_r = max((pds[1] for _, _, _, _, pds in enclosing_rects), default=0.0)
    max_pad_t = max((pds[2] for _, _, _, _, pds in enclosing_rects), default=0.0)
    max_pad_b = max((pds[3] for _, _, _, _, pds in enclosing_rects), default=0.0)
    row_lim_x0 = lim_x0 + max_pad_l
    row_lim_x1 = lim_x1 - max_pad_r
    row_lim_y0 = lim_y0 + max_pad_t
    row_lim_y1 = lim_y1 - max_pad_b

    gaps = [
        max(2.0, rb_of[row[i + 1]][0] - (rb_of[row[i]][0] + rb_of[row[i]][2]))
        for i in range(len(row) - 1)
    ]
    total_rw = sum(want_rw[p] for p in row) + sum(gaps)
    max_rh = max(want_rh[p] for p in row)
    if max_rh > (row_lim_y1 - row_lim_y0) + 1e-6:
        return None

    y_lo = max(row_lim_y0, min(uy0, uy1 - max_rh))
    y_hi = min(row_lim_y1 - max_rh, max(uy0, uy1 - max_rh))
    if y_lo > y_hi + 1e-6:
        return None
    ys_raw: list[float] = [orig_cy - max_rh / 2.0, uy0, uy1 - max_rh, y_lo, y_hi]
    for _, oy, _, oh in obstacles:
        ys_raw.extend((oy - max_rh - 0.5, oy + oh + 0.5))
    ys = _dedup_coords(ys_raw, y_lo, y_hi)

    candidates: list[tuple[float, dict[str, Box]]] = []
    if total_rw <= (row_lim_x1 - row_lim_x0) + 1e-6:
        x_lo = max(row_lim_x0, min(ux0, ux1 - total_rw))
        x_hi = min(row_lim_x1 - total_rw, max(ux0, ux1 - total_rw))
        if x_lo <= x_hi + 1e-6:
            xs_raw: list[float] = [orig_cx - total_rw / 2.0, ux0, ux1 - total_rw, x_lo, x_hi]
            for ox, _, ow, _ in obstacles:
                xs_raw.extend((ox - total_rw - 0.5, ox + ow + 0.5))
            xs = _dedup_coords(xs_raw, x_lo, x_hi)
            for rx0 in xs:
                for ry0 in ys:
                    cmap: dict[str, Box] = {}
                    cur_x = rx0
                    for idx_r, p in enumerate(row):
                        pw_p, ph_p = want_rw[p], want_rh[p]
                        cmap[p] = (cur_x, ry0 + (max_rh - ph_p) / 2.0, pw_p, ph_p)
                        cur_x += pw_p + (gaps[idx_r] if idx_r < len(gaps) else 0.0)
                    disp = math.hypot((rx0 + total_rw / 2.0) - orig_cx, (ry0 + max_rh / 2.0) - orig_cy)
                    candidates.append((disp, cmap))

    if len(row) == 2:
        p0, p1 = row
        b0_x = rb_of[p0][0] + rb_of[p0][2] - want_rw[p0]
        b1_x = rb_of[p1][0]
        if b0_x + want_rw[p0] <= b1_x + 1e-6:
            for ry0 in ys:
                cmap_out: dict[str, Box] = {
                    p0: (b0_x, ry0 + (max_rh - want_rh[p0]) / 2.0, want_rw[p0], want_rh[p0]),
                    p1: (b1_x, ry0 + (max_rh - want_rh[p1]) / 2.0, want_rw[p1], want_rh[p1]),
                }
                cx_o = (b0_x + b1_x + want_rw[p1]) / 2.0
                disp_o = math.hypot(cx_o - orig_cx, (ry0 + max_rh / 2.0) - orig_cy)
                candidates.append((disp_o, cmap_out))

    candidates.sort(key=lambda item: item[0])
    obs_pads_by_part: dict[str, list[tuple[Box, float]]] = {
        p: [(ob, 0.0 if _box_overlaps_pad(rb_of[p], ob, 0.5) else 0.45) for ob in obstacles]
        for p in row
    }

    for _, cmap in candidates:
        blocked = False
        for p, cb in cmap.items():
            if (
                cb[0] < lim_x0 - 1e-6
                or cb[1] < lim_y0 - 1e-6
                or cb[0] + cb[2] > lim_x1 + 1e-6
                or cb[1] + cb[3] > lim_y1 + 1e-6
            ):
                blocked = True
                break
            if any(
                _overlaps(cb, ob) if pad == 0.0 else _box_overlaps_pad(cb, ob, pad)
                for ob, pad in obs_pads_by_part[p]
            ):
                blocked = True
                break
        if blocked:
            continue
        nux0 = min(cb[0] for cb in cmap.values())
        nuy0 = min(cb[1] for cb in cmap.values())
        nux1 = max(cb[0] + cb[2] for cb in cmap.values())
        nuy1 = max(cb[1] + cb[3] for cb in cmap.values())
        enc_ovs: list[tuple[str, int, Box]] = []
        enc_ok = True
        for enc_pid, enc_idx, enc_ob, enc_m, (pl_m, pr_m, pt_m, pb_m) in enclosing_rects:
            need_enc: Box = (
                nux0 - pl_m,
                nuy0 - pt_m,
                (nux1 - nux0) + pl_m + pr_m,
                (nuy1 - nuy0) + pt_m + pb_m,
            )
            grown_enc = _union(enc_ob, need_enc)
            if (
                grown_enc[0] < lim_x0 - 1e-6
                or grown_enc[1] < lim_y0 - 1e-6
                or grown_enc[0] + grown_enc[2] > lim_x1 + 1e-6
                or grown_enc[1] + grown_enc[3] > lim_y1 + 1e-6
            ):
                enc_ok = False
                break
            enc_ovs.append((enc_pid, enc_idx, _inv_box(enc_m, grown_enc)))
        if not enc_ok:
            continue
        local_cells = {p: _inv_box(m_of[p], cb) for p, cb in cmap.items()}
        return (local_cells, tuple(enc_ovs))
    return None

def _fit_part_box_full(
    d: cast.Drawing,
    part: str,
    text: str,
    k: float,
    p_scale: float,
    text_min: int,
    *,
    box: Box | None = None,
    sh: dict[str, cast.Shift] | None = None,
    rise: float = 0.0,
    number_font: int = NUMBER_FONT,
    forced_outside: frozenset[str] = frozenset(),
    screen_bounds: Box | None = None,
) -> tuple[_PartBox | None, bool, float, bool, bool, tuple[tuple[str, int, Box], ...]]:
    """Shared inside-box decision for one part value: returns
    `(part_box, inside, font_local, grown, unfit, extra_overrides)`.

    In 48 px films, a box-like part (cell) not in a row of numbered parts is placed inside its box
    (growing the cell and its enclosing parent box where there is room) or marked `unfit=True`
    (never placed outside). Rows of numbered parts keep the words-above-row exception."""
    if text_min <= TEXT_MIN or d.screen is not None or k <= 0.0:
        return (None, False, 0.0, False, False, ())
    pb = _part_box(d, part)
    if pb is None:
        return (None, False, 0.0, False, False, ())
    in_num_row = bool(_numbered_row(d, part))
    if in_num_row and part in forced_outside:
        return (pb, False, 0.0, False, False, ())
    f_local = _box_font_size(pb.box, text)
    numbered = _numbered_parts(d)
    fits = f_local * k * p_scale >= text_min - 1e-6
    if fits and part in numbered:
        fits = _inside_box_clear_of_digits(d, part, pb, f_local, text, box, k, sh, rise, number_font, text_min=text_min)
    if fits:
        return (pb, True, f_local, False, False, ())
    if in_num_row:
        return (pb, False, 0.0, False, False, ())
    gbox = _grow_part_box(d, part, pb, text, k, p_scale, text_min, box=box, sh=sh, rise=rise)
    if gbox is not None:
        gpb = dataclasses.replace(pb, box=gbox)
        return (gpb, True, _box_font_size(gbox, text), True, False, ())
    sol = _grow_row_and_parent(
        d, (part,), {part: text}, k, text_min, box=box, sh=sh, rise=rise, screen_bounds=screen_bounds,
    )
    if sol is not None and part in sol[0]:
        gbox2 = sol[0][part]
        gpb2 = dataclasses.replace(pb, box=gbox2)
        return (gpb2, True, _box_font_size(gbox2, text), True, False, sol[1])
    return (pb, False, 0.0, False, True, ())

def _fit_part_box(
    d: cast.Drawing,
    part: str,
    text: str,
    k: float,
    p_scale: float,
    text_min: int,
    *,
    box: Box | None = None,
    sh: dict[str, cast.Shift] | None = None,
    rise: float = 0.0,
    number_font: int = NUMBER_FONT,
    forced_outside: frozenset[str] = frozenset(),
) -> tuple[_PartBox | None, bool, float, bool]:
    """Shared inside-box decision for one part value: returns `(part_box, inside, font_local, grown)`."""
    pb, inside, f_local, grown, _, _ = _fit_part_box_full(
        d, part, text, k, p_scale, text_min,
        box=box, sh=sh, rise=rise, number_font=number_font, forced_outside=forced_outside,
    )
    return (pb, inside, f_local, grown)

def _pill_text_box_screen(pill_s: Box, value_font: int) -> Box:
    """Screen-space text bbox corresponding to a pill knockout rect `pill_s`."""
    tw = max(0.0, pill_s[2] - value_font)
    return (pill_s[0] + 0.5 * value_font, pill_s[1] + 0.30 * value_font, tw, 0.8 * value_font)

def _actor_label_screen_boxes(
    a: Actor,
    t: float,
    d: cast.Drawing,
    box: Box,
    k: float,
    sh: dict[str, cast.Shift],
    *,
    text_min: int = TEXT_MIN,
) -> list[Box]:
    """Screen-space bounding boxes of `a`'s active label texts at `t` (empty if no label or no words)."""
    if d.label is None or d.screen is not None or box[2] <= 0.0:
        return []
    rise = RISE * (1.0 - ease((t - a.enter) / ENTER))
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
    lw_name, lw_val, lw_u = _label_words(a, t, d, text_min=text_min)
    if not lw_name or part_op <= 0.05:
        return []
    return [_transform_box(m, lbox) for lbox, _ in _label_local_boxes(d.label, lw_name, lw_val, lw_u)]

def _path_subpaths(d_attr: str) -> list[tuple[list[_Pt], bool]]:
    """Sample every subpath of an SVG path `d` attribute into `(points, closed)` lists."""
    toks = cast.PATH.findall(d_attr.strip())
    if not toks:
        return []
    heads = [i for i, tok in enumerate(toks) if tok.isalpha()]
    subpaths: list[tuple[list[_Pt], bool]] = []
    pts: list[_Pt] = []
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0
    ctrl_x, ctrl_y = 0.0, 0.0
    prev_cmd = ""
    for i, j in zip(heads, [*heads[1:], len(toks)]):
        cmd = toks[i]
        up = cmd.upper()
        arity = cast.ARITY.get(up, -1)
        if arity < 0:
            break
        try:
            vals = [float(v) for v in toks[i + 1:j]]
        except ValueError:
            break
        if arity == 0:
            if up == "Z":
                if pts:
                    subpaths.append((pts, True))
                    pts = []
                cx, cy = sx, sy
                prev_cmd = up
            continue
        if not vals or len(vals) % arity != 0:
            break
        rel = cmd.islower()
        for g in range(0, len(vals), arity):
            ox, oy = (cx, cy) if rel else (0.0, 0.0)
            if up == "M":
                nx, ny = ox + vals[g], oy + vals[g + 1]
                if g == 0:
                    if pts:
                        subpaths.append((pts, False))
                    pts = [(nx, ny)]
                    sx, sy = nx, ny
                else:
                    pts.append((nx, ny))
                cx, cy = nx, ny
            elif up == "L":
                nx, ny = ox + vals[g], oy + vals[g + 1]
                pts.append((nx, ny))
                cx, cy = nx, ny
            elif up == "H":
                nx = ox + vals[g]
                pts.append((nx, cy))
                cx = nx
            elif up == "V":
                ny = oy + vals[g]
                pts.append((cx, ny))
                cy = ny
            elif up == "Q":
                qx, qy = ox + vals[g], oy + vals[g + 1]
                nx, ny = ox + vals[g + 2], oy + vals[g + 3]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * cx + 2.0 * u * step * qx + step * step * nx,
                        u * u * cy + 2.0 * u * step * qy + step * step * ny,
                    ))
                ctrl_x, ctrl_y = qx, qy
                cx, cy = nx, ny
            elif up == "T":
                qx, qy = (2.0 * cx - ctrl_x, 2.0 * cy - ctrl_y) if prev_cmd in ("Q", "T") else (cx, cy)
                nx, ny = ox + vals[g], oy + vals[g + 1]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * cx + 2.0 * u * step * qx + step * step * nx,
                        u * u * cy + 2.0 * u * step * qy + step * step * ny,
                    ))
                ctrl_x, ctrl_y = qx, qy
                cx, cy = nx, ny
            elif up == "C":
                c1x, c1y = ox + vals[g], oy + vals[g + 1]
                c2x, c2y = ox + vals[g + 2], oy + vals[g + 3]
                nx, ny = ox + vals[g + 4], oy + vals[g + 5]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * u * cx + 3.0 * u * u * step * c1x + 3.0 * u * step * step * c2x + step * step * step * nx,
                        u * u * u * cy + 3.0 * u * u * step * c1y + 3.0 * u * step * step * c2y + step * step * step * ny,
                    ))
                ctrl_x, ctrl_y = c2x, c2y
                cx, cy = nx, ny
            elif up == "S":
                c1x, c1y = (2.0 * cx - ctrl_x, 2.0 * cy - ctrl_y) if prev_cmd in ("C", "S") else (cx, cy)
                c2x, c2y = ox + vals[g], oy + vals[g + 1]
                nx, ny = ox + vals[g + 2], oy + vals[g + 3]
                for step in (0.25, 0.5, 0.75, 1.0):
                    u = 1.0 - step
                    pts.append((
                        u * u * u * cx + 3.0 * u * u * step * c1x + 3.0 * u * step * step * c2x + step * step * step * nx,
                        u * u * u * cy + 3.0 * u * u * step * c1y + 3.0 * u * step * step * c2y + step * step * step * ny,
                    ))
                ctrl_x, ctrl_y = c2x, c2y
                cx, cy = nx, ny
            elif up == "A":
                rx, ry, phi_deg, flg_l, flg_s = vals[g], vals[g + 1], vals[g + 2], vals[g + 3], vals[g + 4]
                nx, ny = ox + vals[g + 5], oy + vals[g + 6]
                pts.extend(_sample_arc_py(cx, cy, rx, ry, phi_deg, bool(flg_l), bool(flg_s), nx, ny))
                cx, cy = nx, ny
            prev_cmd = up
    if pts:
        subpaths.append((pts, False))
    return subpaths

def _part_shapes_geom(d: cast.Drawing, part: str) -> tuple[tuple[_Pt, ...], tuple[_Seg, ...]]:
    """Sampled boundary points and line segments of `part`'s own shapes (nested parts included), never using pivots."""
    pts: list[_Pt] = []
    segs: list[_Seg] = []

    def _xform(m: tuple[float, float, float, float, float, float], x: float, y: float) -> _Pt:
        return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])

    def _add_poly(raw: Sequence[_Pt], m: tuple[float, float, float, float, float, float], closed: bool) -> None:
        if not raw:
            return
        tp = [_xform(m, x, y) for x, y in raw]
        pts.extend(tp)
        for idx in range(len(tp) - 1):
            segs.append((tp[idx], tp[idx + 1]))
        if closed and len(tp) >= 2:
            segs.append((tp[-1], tp[0]))

    def walk(pid: str, m: tuple[float, float, float, float, float, float]) -> None:
        frag = d.parts.get(pid, "")
        for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", frag):
            at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
            if "data-part" in at:
                walk(at["data-part"], m)
                continue
            nums_tr = [float(v) for v in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", at.get("transform", ""))]
            mm = _mul(m, (nums_tr[0], nums_tr[1], nums_tr[2], nums_tr[3], nums_tr[4], nums_tr[5])) if len(nums_tr) == 6 else m
            if tag == "rect":
                x = float(at.get("x", "0") or "0")
                y = float(at.get("y", "0") or "0")
                w = float(at.get("width", "0") or "0")
                h = float(at.get("height", "0") or "0")
                _add_poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], mm, True)
            elif tag == "ellipse":
                cx = float(at.get("cx", "0") or "0")
                cy = float(at.get("cy", "0") or "0")
                rx = float(at.get("rx", "0") or "0")
                ry = float(at.get("ry", "0") or "0")
                n_s = 32
                ring = [
                    (cx + rx * math.cos(2.0 * math.pi * k_s / n_s), cy + ry * math.sin(2.0 * math.pi * k_s / n_s))
                    for k_s in range(n_s)
                ]
                _add_poly(ring, mm, True)
            elif tag in ("polyline", "polygon"):
                v = [float(x) for x in re.findall(r"-?\d*\.?\d+", at.get("points", ""))]
                _add_poly(list(zip(v[0::2], v[1::2])), mm, tag == "polygon")
            elif tag == "path":
                for sp_pts, closed in _path_subpaths(at.get("d", "")):
                    _add_poly(sp_pts, mm, closed)

    walk(part, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    return (tuple(pts), tuple(segs))

def _point_seg_dist(px: float, py: float, a: _Pt, b: _Pt) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(px - ax, py - ay)
    u = min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return math.hypot(px - (ax + u * dx), py - (ay + u * dy))

def _point_part_dist(px: float, py: float, pts: Sequence[_Pt], segs: Sequence[_Seg]) -> float:
    if segs:
        return min(_point_seg_dist(px, py, a, b) for a, b in segs)
    if pts:
        return min(math.hypot(px - x, py - y) for x, y in pts)
    return math.inf

def _seg_intersect(a: _Pt, b: _Pt, c: _Pt, d_pt: _Pt) -> _Pt | None:
    if (
        max(a[0], b[0]) < min(c[0], d_pt[0]) - 1e-6
        or max(c[0], d_pt[0]) < min(a[0], b[0]) - 1e-6
        or max(a[1], b[1]) < min(c[1], d_pt[1]) - 1e-6
        or max(c[1], d_pt[1]) < min(a[1], b[1]) - 1e-6
    ):
        return None
    r_x, r_y = b[0] - a[0], b[1] - a[1]
    s_x, s_y = d_pt[0] - c[0], d_pt[1] - c[1]
    denom = r_x * s_y - r_y * s_x
    if abs(denom) <= 1e-12:
        return None
    qpx, qpy = c[0] - a[0], c[1] - a[1]
    t = (qpx * s_y - qpy * s_x) / denom
    u = (qpx * r_y - qpy * r_x) / denom
    if -1e-6 <= t <= 1.0 + 1e-6 and -1e-6 <= u <= 1.0 + 1e-6:
        tc = min(1.0, max(0.0, t))
        return (a[0] + tc * r_x, a[1] + tc * r_y)
    return None

def _parts_touch(
    pts_a: Sequence[_Pt],
    segs_a: Sequence[_Seg],
    pts_b: Sequence[_Pt],
    segs_b: Sequence[_Seg],
    tol: float = 1.0,
) -> bool:
    for sa, sb in segs_a:
        for sc, sd in segs_b:
            if _seg_intersect(sa, sb, sc, sd) is not None:
                return True
    if any(_point_part_dist(px, py, pts_b, segs_b) <= tol for px, py in pts_a):
        return True
    return any(_point_part_dist(px, py, pts_a, segs_a) <= tol for px, py in pts_b)

@functools.lru_cache(maxsize=512)
def _tip_anchor_cached(
    part: str,
    parts_items: tuple[tuple[str, str], ...],
    nesting_items: tuple[tuple[str, str], ...],
) -> tuple[float, float, float, float, float] | None:
    parts_map = dict(parts_items)
    nesting_map = dict(nesting_items)
    d = cast.Drawing("", (0.0, 0.0, 1.0, 1.0), parts_map, {p: (0.0, 0.0) for p in parts_map}, nesting_map, {})
    parent = nesting_map[part]
    sibs = [p for p in nesting_map if p != part and nesting_map[p] == parent and p in parts_map]
    if not sibs:
        return None
    eb = _extent(d, part)
    my_pts, my_segs = _part_shapes_geom(d, part)
    if not my_pts:
        return None
    my_is_box = _part_box_from_frag(parts_map[part]) is not None
    sib_geoms: list[tuple[tuple[_Pt, ...], tuple[_Seg, ...]]] = []
    for s in sibs:
        es = _extent(d, s)
        strict = _overlaps(eb, es)
        closed = (
            eb[0] <= es[0] + es[2] + 1e-3
            and es[0] <= eb[0] + eb[2] + 1e-3
            and eb[1] <= es[1] + es[3] + 1e-3
            and es[1] <= eb[1] + eb[3] + 1e-3
        )
        if not strict and not closed:
            continue
        s_pts, s_segs = _part_shapes_geom(d, s)
        if not s_pts:
            continue
        if strict:
            sib_geoms.append((s_pts, s_segs))
        elif not my_is_box and _part_box_from_frag(parts_map[s]) is None and _parts_touch(my_pts, my_segs, s_pts, s_segs, 1.0):
            sib_geoms.append((s_pts, s_segs))
    if not sib_geoms:
        return None

    seen_keys: set[tuple[int, int]] = set()
    cands: list[_Pt] = []

    def _add_cand(pt: _Pt) -> None:
        key = (round(pt[0] * 100.0), round(pt[1] * 100.0))
        if key not in seen_keys:
            seen_keys.add(key)
            cands.append(pt)

    for pt in my_pts:
        _add_cand(pt)
    for sa, sb in my_segs:
        for _, s_segs in sib_geoms:
            for sc, sd in s_segs:
                hit = _seg_intersect(sa, sb, sc, sd)
                if hit is not None:
                    _add_cand(hit)

    scored: list[tuple[int, float, _Pt]] = []
    for qx, qy in cands:
        dists = [_point_part_dist(qx, qy, s_pts, s_segs) for s_pts, s_segs in sib_geoms]
        touches = sum(1 for dist in dists if dist <= 2.0)
        scored.append((touches, sum(dists), (qx, qy)))
    best_touches = max(item[0] for item in scored)
    best_total = min(item[1] for item in scored if item[0] == best_touches)
    tied = [pt for touches, total, pt in scored if touches == best_touches and total <= best_total + 1e-2]
    ox = sum(pt[0] for pt in tied) / len(tied)
    oy = sum(pt[1] for pt in tied) / len(tied)

    max_d = max(math.hypot(x - ox, y - oy) for x, y in my_pts)
    if max_d <= 1e-6:
        return None
    far = [(x, y) for x, y in my_pts if math.hypot(x - ox, y - oy) >= max_d - 1e-2]
    tx = sum(pt[0] for pt in far) / len(far)
    ty = sum(pt[1] for pt in far) / len(far)
    dx, dy = tx - ox, ty - oy
    norm = math.hypot(dx, dy)
    if norm <= 1e-6:
        return None
    return (tx, ty, dx / norm, dy / norm, norm)

def _tip_anchor(d: cast.Drawing, part: str) -> tuple[float, float, float, float, float] | None:
    """When `part`'s box overlaps a sibling part's box, return `(tx, ty, ux, uy, tip_dist)`:
    its tip (the point of `part`'s own shapes farthest from the point the overlapping siblings
    share, computed purely from geometry and never from pivots) and the outward unit direction
    from that shared point to the tip. Returns `None` if `part` has no overlapping sibling."""
    if d.screen is not None or part not in d.nesting or part not in d.parts:
        return None
    return _tip_anchor_cached(part, tuple(sorted(d.parts.items())), tuple(sorted(d.nesting.items())))

def _part_pill_boxes(
    d: cast.Drawing,
    items: Sequence[tuple[str, str]],
    k: float,
    taken_screen: Sequence[Box],
    *,
    box: Box | None = None,
    label_screen_boxes: Sequence[Box] = (),
    value_font: int = VALUE_FONT,
    number_font: int = NUMBER_FONT,
    text_min: int = TEXT_MIN,
    max_nudge_steps: int = 80,
) -> dict[str, Box]:
    """Drawing-unit pill rects for all outside part values on `d` at scale `k` (shared by renderer,
    layout check, reach, and host sizing).

    For legacy films (`text_min <= TEXT_MIN`), delegates sequentially to `_part_pill_box` (`_said`)
    byte-for-byte identically. For 48 px films (`text_min > TEXT_MIN`), any part whose box overlaps
    a sibling part's box is anchored beyond its geometric tip along the outward ray from the shared
    origin; colliding tip-anchored pills are each nudged further outward along their own directions,
    never swapped toward another part or to the origin.
    """
    if not items:
        return {}
    if text_min <= TEXT_MIN or k <= 0.0:
        out_legacy: dict[str, Box] = {}
        local_taken = list(taken_screen)
        for part, text in items:
            b = _part_pill_box(
                d, part, text, k, local_taken, box=box, label_screen_boxes=label_screen_boxes,
                value_font=value_font, number_font=number_font, text_min=text_min,
            )
            out_legacy[part] = b
            if box is not None:
                local_taken.append((box[0] + (b[0] - d.box[0]) * k, box[1] + (b[1] - d.box[1]) * k, b[2] * k, b[3] * k))
            else:
                local_taken.append(b)
        return out_legacy

    numbered = _numbered_parts(d)
    out: dict[str, Box] = {}
    local_taken = list(taken_screen)
    tip_specs: list[tuple[str, float, float, float, float, float, float, float]] = []
    # Each entry: (part, tx, ty, ux, uy, tip_dist, pw, ph)
    for part, text in items:
        in_row = part in numbered or bool(_numbered_row(d, part))
        anchor = (
            _tip_anchor(d, part)
            if (not in_row or _part_box(d, part) is None)
            else None
        )
        if anchor is not None:
            tx, ty, ux, uy, tip_dist = anchor
            pw = (len(text) * MONO + 1.0) * value_font / k
            ph = 1.5 * value_font / k
            tip_specs.append((part, tx, ty, ux, uy, tip_dist, pw, ph))
        else:
            b = _part_pill_box(
                d, part, text, k, local_taken, box=box, label_screen_boxes=label_screen_boxes,
                value_font=value_font, number_font=number_font, text_min=text_min,
            )
            out[part] = b
            if box is not None:
                local_taken.append((box[0] + (b[0] - d.box[0]) * k, box[1] + (b[1] - d.box[1]) * k, b[2] * k, b[3] * k))
            else:
                local_taken.append(b)

    if not tip_specs:
        return out

    gap = 8.0 / k
    s_vals: list[float] = []
    for _, _, _, ux, uy, _, pw, ph in tip_specs:
        hw, hh = pw / 2.0, ph / 2.0
        sx_lim = (hw + gap) / abs(ux) if abs(ux) > 1e-6 else math.inf
        sy_lim = (hh + gap) / abs(uy) if abs(uy) > 1e-6 else math.inf
        s_vals.append(min(sx_lim, sy_lim))

    def _tip_rect(idx: int, s_dist: float) -> Box:
        _, tx, ty, ux, uy, _, pw, ph = tip_specs[idx]
        return (tx + s_dist * ux - pw / 2.0, ty + s_dist * uy - ph / 2.0, pw, ph)

    def _to_screen(b: Box) -> Box:
        assert box is not None
        return (box[0] + (b[0] - d.box[0]) * k, box[1] + (b[1] - d.box[1]) * k, b[2] * k, b[3] * k)

    def _in_frame(b: Box) -> bool:
        if box is None:
            return True
        tb = _pill_text_box_screen(_to_screen(b), value_font)
        return tb[0] >= 0.0 and tb[1] >= 0.0 and tb[0] + tb[2] <= WIDTH and tb[1] + tb[3] <= HEIGHT

    # External obstacles (already-placed pills and own label boxes)
    ext_obs: list[Box] = []
    if box is not None:
        ext_obs.extend(_pill_text_box_screen(q, value_font) for q in local_taken)
        ext_obs.extend(label_screen_boxes)
    else:
        ext_obs.extend(local_taken)
        if d.label is not None:
            _, lx, ly, lw, lh = d.label
            ext_obs.append((lx, ly, lw, lh))

    pad_d = 2.0 / k
    step = 6.0 / k

    def _pair_deficit(ra: Box, rb: Box) -> float:
        ox = min(ra[0] + ra[2], rb[0] + rb[2]) - max(ra[0], rb[0]) + pad_d
        oy = min(ra[1] + ra[3], rb[1] + rb[3]) - max(ra[1], rb[1]) + pad_d
        if ox <= 0.0 or oy <= 0.0:
            return 0.0
        return min(ox, oy)

    m = len(tip_specs)
    for _ in range(max_nudge_steps):
        rects = [_tip_rect(idx, s_vals[idx]) for idx in range(m)]
        to_nudge: set[int] = set()
        for ia in range(m):
            for ib in range(ia + 1, m):
                if _box_overlaps_pad(rects[ia], rects[ib], pad_d):
                    ux_a, uy_a, td_a = tip_specs[ia][3], tip_specs[ia][4], tip_specs[ia][5]
                    ux_b, uy_b, td_b = tip_specs[ib][3], tip_specs[ib][4], tip_specs[ib][5]
                    if ux_a * ux_b + uy_a * uy_b > 0.995:
                        to_nudge.add(ia if td_a > td_b else ib)
                    else:
                        ra_next = _tip_rect(ia, s_vals[ia] + step)
                        rb_next = _tip_rect(ib, s_vals[ib] + step)
                        ok_a = _in_frame(ra_next)
                        ok_b = _in_frame(rb_next)
                        options: list[tuple[float, int, tuple[int, ...]]] = []
                        if ok_a:
                            options.append((_pair_deficit(ra_next, rects[ib]), 1, (ia,)))
                        if ok_b:
                            options.append((_pair_deficit(rects[ia], rb_next), 1, (ib,)))
                        if ok_a and ok_b:
                            options.append((_pair_deficit(ra_next, rb_next), 2, (ia, ib)))
                        if options:
                            _, _, chosen = min(options, key=lambda item: (round(item[0], 6), item[1]))
                            to_nudge.update(chosen)
        if ext_obs:
            for ia in range(m):
                if box is not None:
                    tb_s = _pill_text_box_screen(_to_screen(rects[ia]), value_font)
                    if any(_box_overlaps_pad(tb_s, ob, 2.0) for ob in ext_obs):
                        to_nudge.add(ia)
                else:
                    if any(_box_overlaps_pad(rects[ia], ob, pad_d) for ob in ext_obs):
                        to_nudge.add(ia)
        if not to_nudge:
            break
        moved = False
        for ia in to_nudge:
            cand_s = s_vals[ia] + step
            if _in_frame(_tip_rect(ia, cand_s)):
                s_vals[ia] = cand_s
                moved = True
        if not moved:
            break

    for idx in range(m):
        out[tip_specs[idx][0]] = _tip_rect(idx, s_vals[idx])
    return out

def _part_pill_box(
    d: cast.Drawing,
    part: str,
    text: str,
    k: float,
    taken_screen: Sequence[Box],
    *,
    box: Box | None = None,
    label_screen_boxes: Sequence[Box] = (),
    value_font: int = VALUE_FONT,
    number_font: int = NUMBER_FONT,
    text_min: int = TEXT_MIN,
) -> Box:
    """Drawing-unit pill rect for an outside part value (shared by renderer, layout check, and reach).

    For legacy films (`text_min <= TEXT_MIN`) or non-numbered parts, preserves `_said` exactly.
    For 48 px films on a part overlapping a sibling part: anchors beyond its geometric tip.
    For 48 px films on a numbered part: avoids any drawn digit boxes underneath, prefers directly
    above the part (or above the member if the member's label occupies the space above the part),
    else directly below the digits' band; a value wider than its column starts above the row, moves
    below the row (under the digits' band) when it would collide with one already above, and
    alternates so on, leaving an overlap to be refused only when neither place is free.
    """
    numbered = _numbered_parts(d) if text_min > TEXT_MIN else []
    row_parts = _numbered_row(d, part) if text_min > TEXT_MIN else ()
    in_row = part in numbered or bool(row_parts)
    if text_min > TEXT_MIN and k > 0.0 and (not in_row or _part_box(d, part) is None) and _tip_anchor(d, part) is not None:
        return _part_pill_boxes(
            d, [(part, text)], k, taken_screen, box=box, label_screen_boxes=label_screen_boxes,
            value_font=value_font, number_font=number_font, text_min=text_min,
        )[part]
    if text_min <= TEXT_MIN or not in_row or k <= 0.0:
        b0 = _said(d, part, text, k, False, value_font=value_font)
        if box is not None:
            sb0: Box = (box[0] + (b0[0] - d.box[0]) * k, box[1] + (b0[1] - d.box[1]) * k, b0[2] * k, b0[3] * k)
            if any(_overlaps(sb0, q) for q in taken_screen):
                return _said(d, part, text, k, True, value_font=value_font)
        return b0

    peers: Sequence[str] = row_parts if row_parts else numbered
    x, y, w, _ = _extent(d, part)
    cx = x + w / 2.0
    pw = (len(text) * MONO + 1.0) * value_font / k
    ph = 1.5 * value_font / k
    tw = len(text) * MONO * value_font / k
    col_w = _part_column_width(d, part, peers)
    wide_val = tw + 4.0 / k > col_w
    digit_boxes_d = [db for _, db in _number_digit_boxes(d, k, number_font, text_min=text_min)] if part in numbered else []
    digit_bottom_d = (
        d.box[1] + (d.box[3] - cast.PAD) + 1.08 * number_font / k
        if digit_boxes_d
        else d.box[1] + (d.box[3] - cast.PAD)
    )
    row_top_d = min(_extent(d, p)[1] for p in peers)
    member_top_d = d.box[1] + cast.PAD
    taken_texts = (
        [_pill_text_box_screen(q, value_font) for q in taken_screen]
        if box is not None
        else [
            (q[0] + 0.5 * value_font / k, q[1] + 0.30 * value_font / k, max(0.0, q[2] - value_font / k), 0.8 * value_font / k)
            for q in taken_screen
        ]
    )

    def _to_screen_text(py_d: float) -> Box:
        if box is None:
            return (cx - tw / 2.0, py_d + 0.30 * value_font / k, tw, 0.8 * value_font / k)
        sx = box[0] + (cx - tw / 2.0 - d.box[0]) * k
        sy = box[1] + (py_d + 0.30 * value_font / k - d.box[1]) * k
        return (sx, sy, tw * k, 0.8 * value_font)

    def _fits(py_d: float, *, check_taken: bool) -> bool:
        tb_d: Box = (cx - tw / 2.0, py_d + 0.30 * value_font / k, tw, 0.8 * value_font / k)
        pad_d = 2.0 / k
        if any(_box_overlaps_pad(tb_d, db, pad_d) for db in digit_boxes_d):
            return False
        if box is not None:
            tb_s = _to_screen_text(py_d)
            if tb_s[1] < 0.0 or tb_s[1] + tb_s[3] > HEIGHT:
                return False
            if any(_box_overlaps_pad(tb_s, lb, 2.0) for lb in label_screen_boxes):
                return False
            if check_taken and any(_box_overlaps_pad(tb_s, q, 2.0) for q in taken_texts):
                return False
        else:
            if d.label is not None:
                _, lx, ly, lw, lh = d.label
                if _box_overlaps_pad(tb_d, (lx, ly, lw, lh), pad_d):
                    return False
            if check_taken and any(_box_overlaps_pad(tb_d, q, pad_d) for q in taken_texts):
                return False
        return True

    y_above_part = (row_top_d if wide_val else y) - 8.0 / k - ph
    y_above_member = min(row_top_d, member_top_d) - 8.0 / k - ph
    y_below_digit = digit_bottom_d + 8.0 / k

    if wide_val:
        if _fits(y_above_part, check_taken=False):
            y_above_wide = y_above_part
        elif abs(y_above_member - y_above_part) > 1e-3 and _fits(y_above_member, check_taken=False):
            y_above_wide = y_above_member
        else:
            y_above_wide = y_above_part
        wide_cands: list[float] = [y_above_wide, y_below_digit]
        for py_c in wide_cands:
            if _fits(py_c, check_taken=True):
                return (cx - pw / 2.0, py_c, pw, ph)
        for py_c in wide_cands:
            if _fits(py_c, check_taken=False):
                return (cx - pw / 2.0, py_c, pw, ph)
        return (cx - pw / 2.0, y_above_wide, pw, ph)

    cands: list[float] = [y_above_part]
    if abs(y_above_member - y_above_part) > 1e-3:
        cands.append(y_above_member)
    cands.append(y_below_digit)

    for py_c in cands:
        if _fits(py_c, check_taken=True):
            return (cx - pw / 2.0, py_c, pw, ph)
    for py_c in cands:
        if _fits(py_c, check_taken=False):
            return (cx - pw / 2.0, py_c, pw, ph)
    return (cx - pw / 2.0, y_above_part, pw, ph)

def _part_value_placements(
    a: Actor,
    t: float,
    d: cast.Drawing,
    box: Box,
    text_min: int,
    sh: dict[str, cast.Shift] | None = None,
) -> list[_BoxedPlacement]:
    """Placement decision for every active part value on `a` at `t` (shared by renderer, layout check, and sync)."""
    pws = _part_words(a, t, d, text_min=text_min)
    if text_min <= TEXT_MIN or d.screen is not None or box[2] <= 0.0:
        return [_BoxedPlacement(p, txt, u, None, False, 0.0) for p, txt, u in pws]
    k = box[2] / d.box[2]
    if sh is None:
        sh = shifts(a, t, d)
    rise = RISE * (1.0 - ease((t - a.enter) / ENTER))
    number_font = _number_font(text_min)
    all_vals = [(p, v) for _, _, p, v in a.points if v and not _in_label_value(d, p, text_min)]
    pose_scales = {p: _part_pose_scale(d, sh, p) for p, _ in all_vals}
    forced_outside = a.row_outside | _row_outside_parts(
        d, all_vals, k, text_min, number_font, pose_scales=pose_scales, box=box, sh=sh, rise=rise,
    )
    sb_lim = _actor_screen_bounds(a, box)

    row_solutions: dict[tuple[str, ...], tuple[dict[str, Box], tuple[tuple[str, int, Box], ...]] | None] = {}
    active_by_part: dict[str, str] = {p: txt for p, txt, _ in pws}
    for row in _part_rows(d):
        if _numbered_row(d, row[0]):
            continue
        row_texts = {p: active_by_part[p] for p in row if p in active_by_part}
        if not row_texts:
            continue
        needs_grow = False
        for p, txt in row_texts.items():
            pb_p = _part_box(d, p)
            if pb_p is None:
                continue
            p_sc = _part_pose_scale(d, sh, p)
            if _box_font_size(pb_p.box, txt) * k * p_sc < text_min - 1e-6:
                needs_grow = True
                break
        if needs_grow:
            row_solutions[row] = _grow_row_and_parent(
                d, row, row_texts, k, text_min, box=box, sh=sh, rise=rise, screen_bounds=sb_lim,
            )

    out: list[_BoxedPlacement] = []
    emitted_row_extras: set[tuple[str, ...]] = set()
    for p, txt, u in pws:
        p_scale = _part_pose_scale(d, sh, p)
        unnum_row = _part_row(d, p) if not _numbered_row(d, p) else ()
        if unnum_row and unnum_row in row_solutions:
            sol = row_solutions[unnum_row]
            pb_p = _part_box(d, p)
            if sol is not None and pb_p is not None and p in sol[0]:
                gbox = sol[0][p]
                gpb = dataclasses.replace(pb_p, box=gbox)
                extras: list[tuple[str, int, Box]] = []
                if unnum_row not in emitted_row_extras:
                    emitted_row_extras.add(unnum_row)
                    extras.extend(sol[1])
                    for sib in unnum_row:
                        if sib not in active_by_part and sib in sol[0]:
                            pb_sib = _part_box(d, sib)
                            if pb_sib is not None:
                                extras.append((sib, pb_sib.shape_idx, sol[0][sib]))
                is_grown = any(abs(a_c - b_c) > 1e-3 for a_c, b_c in zip(gbox, pb_p.box)) or bool(extras)
                out.append(_BoxedPlacement(p, txt, u, gpb, True, _box_font_size(gbox, txt), is_grown, False, tuple(extras)))
                continue
            if pb_p is not None:
                f_loc = _box_font_size(pb_p.box, txt)
                if f_loc * k * p_scale >= text_min - 1e-6:
                    out.append(_BoxedPlacement(p, txt, u, pb_p, True, f_loc, False, False))
                else:
                    out.append(_BoxedPlacement(p, txt, u, pb_p, False, 0.0, False, True))
                continue
        pb, fits, f_loc, grown, unfit, extras_single = _fit_part_box_full(
            d, p, txt, k, p_scale, text_min,
            box=box, sh=sh, rise=rise, number_font=number_font,
            forced_outside=forced_outside, screen_bounds=sb_lim,
        )
        out.append(_BoxedPlacement(p, txt, u, pb, fits, f_loc, grown, unfit, extras_single))
    return out

def _said(
    d: cast.Drawing,
    part: str,
    text: str,
    k: float,
    flip: bool = False,
    *,
    value_font: int = VALUE_FONT,
) -> Box:
    """Where a part's words sit, in the host's drawing units: a pill touching the part on the side away
    from the member's middle, so the words of neighbouring parts alternate rather than collide; on the
    other side when other words are already there (`flip`)."""
    x, y, w, h = _extent(d, part)
    pw, ph = len(text) * MONO * value_font / k + value_font / k, 1.5 * value_font / k
    below = (y + h / 2 > d.box[1] + d.box[3] / 2) != flip
    return (x + w / 2 - pw / 2, y + h + 8 / k if below else y - 8 / k - ph, pw, ph)

def _overlaps(p: Box, q: Box) -> bool:
    return p[0] < q[0] + q[2] and q[0] < p[0] + p[2] and p[1] < q[1] + q[3] and q[1] < p[1] + p[3]

def _box_overlaps_pad(p: Box, q: Box, pad: float = 0.0) -> bool:
    return (
        p[0] < q[0] + q[2] + pad
        and q[0] < p[0] + p[2] + pad
        and p[1] < q[1] + q[3] + pad
        and q[1] < p[1] + p[3] + pad
    )

def _part_screen_box(d: cast.Drawing, part: str, host_box: Box) -> Box:
    """Screen-space bounding box of `part` on a host rendered at `host_box`."""
    if not part or part not in d.parts:
        return host_box
    k = host_box[2] / d.box[2]
    px, py, pw, ph = _extent(d, part)
    return (host_box[0] + (px - d.box[0]) * k, host_box[1] + (py - d.box[1]) * k, pw * k, ph * k)

def _dedup_coords(vals: Sequence[float], lo: float, hi: float) -> list[float]:
    seen: set[int] = set()
    out: list[float] = []
    for v in vals:
        if v < lo - 1e-6 or v > hi + 1e-6:
            continue
        c = min(max(v, lo), hi)
        key = round(c * 10.0)
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out

type _Affine = tuple[float, float, float, float, float, float]

def _shift_matrix(s: cast.Shift, pivot: tuple[float, float]) -> _Affine:
    px, py = pivot
    a = math.radians(s.turn)
    c, sn = math.cos(a) * s.scale, math.sin(a) * s.scale
    return (c, sn, -sn, c, s.x + px - c * px + sn * py, s.y + py - sn * px - c * py)

def _mul_affine(a: _Affine, b: _Affine) -> _Affine:
    return (
        a[0] * b[0] + a[2] * b[1],
        a[1] * b[0] + a[3] * b[1],
        a[0] * b[2] + a[2] * b[3],
        a[1] * b[2] + a[3] * b[3],
        a[0] * b[4] + a[2] * b[5] + a[4],
        a[1] * b[4] + a[3] * b[5] + a[5],
    )

def _transform_box(m: _Affine, b: Box) -> Box:
    x, y, w, h = b
    pts = (
        (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]),
        (m[0] * (x + w) + m[2] * y + m[4], m[1] * (x + w) + m[3] * y + m[5]),
        (m[0] * (x + w) + m[2] * (y + h) + m[4], m[1] * (x + w) + m[3] * (y + h) + m[5]),
        (m[0] * x + m[2] * (y + h) + m[4], m[1] * x + m[3] * (y + h) + m[5]),
    )
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

def _label_local_boxes(
    label: tuple[str, float, float, float, float],
    name: str,
    value: str,
    u: float,
) -> list[tuple[Box, float]]:
    """Local (box, font_size) pairs for the label text(s) `cast._words` emits."""
    _, x, y, w, h = label
    cx, n1, n2 = x + w / 2, max(len(name), 1), len(value)
    alone = min(0.72 * h, cast.FIT * w / (cast.MONO * n1))
    b_spec: tuple[float, float, float] | None = None
    if value:
        side = min(0.72 * h, cast.FIT * w / (cast.MONO * (n1 + 1 + n2)))
        stack = min(0.5 * h, cast.FIT * w / (cast.MONO * n1))
        if side >= stack:
            x0 = cx - cast.MONO * side * (n1 + 1 + n2) / 2
            a_spec = (x0 + cast.MONO * side * n1 / 2, y + h / 2 + 0.36 * side, side)
            b_spec = (x0 + cast.MONO * side * (n1 + 1 + n2 / 2), a_spec[1], side)
        else:
            small = min(0.34 * h, cast.FIT * w / (cast.MONO * n2), stack)
            top = y + (h - stack - small * 1.15) / 2
            a_spec = (cx, top + 0.76 * stack, stack)
            b_spec = (cx, top + stack + 0.95 * small, small)
    else:
        a_spec = (cx, 0.0, 0.0)
        u = 0.0
    lone = (cx, y + h / 2 + 0.36 * alone, alone)
    s_u = min(1.0, 2.0 * u)
    nx = lone[0] + (a_spec[0] - lone[0]) * s_u
    ny = lone[1] + (a_spec[1] - lone[1]) * s_u
    nf = lone[2] + (a_spec[2] - lone[2]) * s_u
    val_u = max(0.0, 2.0 * u - 1.0)
    nw = len(name) * cast.MONO * nf
    out: list[tuple[Box, float]] = [((nx - nw / 2, ny - 0.72 * nf, nw, 0.8 * nf), nf)]
    if b_spec is not None and val_u > 0.05:
        bx, by, bf = b_spec
        bw = len(value) * cast.MONO * bf
        out.append(((bx - bw / 2, by - 0.72 * bf, bw, 0.8 * bf), bf))
    return out

def _union(p: Box, q: Box) -> Box:
    x0, y0 = min(p[0], q[0]), min(p[1], q[1])
    return (x0, y0, max(p[0] + p[2], q[0] + q[2]) - x0, max(p[1] + p[3], q[1] + q[3]) - y0)
