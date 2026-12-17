"""Stage band packing, code wrapping/sizing, and host/guest placement."""
from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

from ... import cast, direction, screens, story

from .geometry import (
    _box_overlaps_pad,
    _dedup_coords,
    _extent,
    _fit_part_box,
    _fit_part_box_full,
    _numbered_parts,
    _numbered_row,
    _overlaps,
    _part_box,
    _part_pill_boxes,
    _row_outside_parts,
    _said,
    _seats,
    _shown_numbered_parts,
    _tip_anchor,
)
from .model import (
    Box,
    CODE_GUTTER,
    CODE_LINE,
    CODE_PAD,
    CODE_SHARE,
    DOCK_MIN,
    FILL,
    GUTTER,
    HEIGHT,
    MONO,
    PosePoint,
    REL,
    SAFE,
    TEXT_MIN,
    TIGHT_GAP,
    TIGHT_GROW_H,
    TIGHT_MARGIN,
    VALUE_FONT,
    VALUE_ROOM,
    WIDTH,
    _effective_size,
    _number_font,
    _value_font,
)


type _SeatedGuest = tuple[str, float, float, cast.Drawing, dict[str, str]]

def _least(
    d: cast.Drawing,
    seated: dict[str, list[_SeatedGuest]],
    said: dict[str, str],
    *,
    value_font: int = VALUE_FONT,
    text_min: int = TEXT_MIN,
    chapter_said: dict[str, str] | None = None,
) -> float:
    """The least width in px a host is shown at so that what rests in its parts, each at its own least
    size, and its parts' words and theirs all sit apart: scaling the host is the first way to make room.
    `seated`: part -> guests as (id, least px, height / width, its drawing, its parts' words)."""
    number_font = _number_font(text_min)

    def _part_word_boxes(
        drw: cast.Drawing,
        part_said: dict[str, str],
        scale_k: float,
        all_said: dict[str, str] | None = None,
    ) -> list[Box]:
        if not part_said:
            return []
        if text_min <= TEXT_MIN:
            return [_said(drw, p, txt, scale_k, value_font=value_font) for p, txt in part_said.items()]
        numbered_d = _numbered_parts(drw)
        row_src = all_said if all_said is not None else part_said
        forced_out = _row_outside_parts(drw, list(row_src.items()), scale_k, text_min, number_font)
        out_b: list[Box] = []
        outside_items: list[tuple[str, str]] = []
        for part_p, txt in part_said.items():
            pb, inside, _, _, unfit, _ = _fit_part_box_full(
                drw, part_p, txt, scale_k, 1.0, text_min,
                number_font=number_font, forced_outside=forced_out,
            )
            if (inside or unfit) and pb is not None:
                out_b.append(pb.box)
                continue
            outside_items.append((part_p, txt))
        if outside_items:
            pill_map = _part_pill_boxes(
                drw, outside_items, scale_k, [], box=None,
                value_font=value_font, number_font=number_font, text_min=text_min,
                max_nudge_steps=4,
            )
            for part_p, txt in outside_items:
                px_p, py_p, pw_p, ph_p = pill_map[part_p]
                in_row_p = part_p in numbered_d or bool(_numbered_row(drw, part_p))
                if in_row_p and (_part_box(drw, part_p) is not None or _tip_anchor(drw, part_p) is None):
                    tw_p = len(txt) * MONO * value_font / scale_k
                    cx_p = px_p + pw_p / 2.0
                    out_b.append((cx_p - tw_p / 2.0 - 2.0 / scale_k, py_p + 0.30 * value_font / scale_k, tw_p + 4.0 / scale_k, 0.8 * value_font / scale_k))
                else:
                    out_b.append((px_p, py_p, pw_p, ph_p))
        return out_b

    k = 0.2
    while k < 50:  # one member resting in two parts is there at two times: it never meets itself
        # guests apart from guests, words from words; words are drawn over whatever rests in a part
        placed = [(g[0], b, g) for part, guests in seated.items() for g, b in zip(guests, _seats(d, part, [(g[1], g[2]) for g in guests], k))]
        word_boxes: list[tuple[str | None, Box]] = [(None, wb) for wb in _part_word_boxes(d, said, k, chapter_said)]
        for _, (bx, by, bw, _), (_, _, _, gd, gsaid) in placed:  # a guest's own words, where it rests
            kg = bw * k / gd.box[2]
            word_boxes += [(None, (bx + (x - gd.box[0]) * kg / k, by + (y - gd.box[1]) * kg / k, w * kg / k, h * kg / k))
                           for x, y, w, h in _part_word_boxes(gd, gsaid, kg)]
        all_boxes: list[tuple[str | None, Box]] = [(g_id, b) for g_id, b, _ in placed] + word_boxes
        if not any(_overlaps(p, q) and (g is None) == (h is None) and (g is None or g != h)
                   for i, (g, p) in enumerate(all_boxes) for h, q in all_boxes[i + 1:]):
            break
        k *= 1.04
    return k * d.box[2]

@dataclass(frozen=True)
class _CodeRow:
    """One visual row of a code panel (unwrapped or auto-wrapped)."""
    line: int    # 0-based logical line index in Actor.lines
    start: int   # start char offset in Actor.lines[line] (inclusive)
    end: int     # end char offset in Actor.lines[line] (exclusive)
    indent: int  # synthetic continuation spaces prepended before Actor.lines[line][start:end]
    first: bool  # True on the first visual row of a logical line (shows line number)

_CODE_DELIMS = frozenset(",([{:;./=+-*")

def _code_max_cols(w: float, text_min: int) -> int:
    """Maximum characters per visual code row that fit inside width `w` at `text_min` px."""
    return max(1, math.floor((w / text_min - 2 * CODE_PAD) / MONO - CODE_GUTTER))

def _wrap_code_line(line_idx: int, text: str, max_cols: int) -> list[_CodeRow]:
    """Wrap one logical code line to at most `max_cols` columns with hanging continuation indent.

    Prefers whitespace boundaries, then code delimiter boundaries, and falls back to hard character
    breaks for unbreakable tokens. Lines already within `max_cols` return a single unchanged row.
    """
    if len(text) <= max_cols:
        return [_CodeRow(line_idx, 0, len(text), 0, True)]
    lead = len(text) - len(text.lstrip(" "))
    cont = min(lead + 2, max(0, max_cols - 8)) if max_cols > 8 else 0
    rows: list[_CodeRow] = []
    pos = 0
    first = True
    n = len(text)
    while pos < n:
        indent = 0 if first else cont
        avail = max(1, max_cols - indent)
        if n - pos <= avail:
            rows.append(_CodeRow(line_idx, pos, n, indent, first))
            break
        limit = pos + avail
        min_break = (lead + 1) if first and lead < limit else pos + 1
        pref_min = max(min_break, pos + max(1, avail // 3))
        end: int | None = None
        next_pos: int | None = None
        # 1. Prefer whitespace boundary (rightmost space in preferred window, then anywhere after min_break).
        for floor in (pref_min, min_break):
            for k in range(min(n - 1, limit), floor - 1, -1):
                if text[k] == " ":
                    end = k
                    nxt = k + 1
                    while nxt < n and text[nxt] == " ":
                        nxt += 1
                    next_pos = nxt
                    break
            if end is not None:
                break
        # 2. Fall back to breaking after a code delimiter.
        if end is None:
            for floor in (pref_min, min_break):
                for k in range(limit - 1, floor - 2, -1):
                    if k >= pos and text[k] in _CODE_DELIMS and k + 1 > pos:
                        end = k + 1
                        nxt = end
                        while nxt < n and text[nxt] == " ":
                            nxt += 1
                        next_pos = nxt
                        break
                if end is not None:
                    break
        # 3. Hard character break for unbreakable tokens.
        if end is None or end <= pos:
            end = limit
            next_pos = limit
        assert next_pos is not None
        rows.append(_CodeRow(line_idx, pos, end, indent, first))
        pos = next_pos
        first = False
    return rows or [_CodeRow(line_idx, 0, 0, 0, True)]

def _code_rows(lines: Sequence[str], max_cols: int | None = None) -> tuple[_CodeRow, ...]:
    """Visual rows for a code block's logical lines at `max_cols` (None = unwrapped)."""
    if max_cols is None:
        return tuple(_CodeRow(r, 0, len(line), 0, True) for r, line in enumerate(lines))
    return tuple(row for r, line in enumerate(lines) for row in _wrap_code_line(r, line, max_cols))

def _code_metrics(lines: Sequence[str], max_cols: int | None = None) -> tuple[int, int]:
    """(max visual row width in chars, visual row count) for `lines` wrapped to `max_cols`."""
    rows = _code_rows(lines, max_cols)
    max_w = max((r.indent + (r.end - r.start) for r in rows), default=1)
    return max(1, max_w), len(rows)

def _choose_code_cols(
    code: story.Code,
    *,
    shares_beat: bool,
    max_codes: int,
    text_min: int,
) -> int | None:
    """Pick one wrap column width for a code block in a `text_min` > `TEXT_MIN` film, or None if unwrapped."""
    if text_min <= TEXT_MIN:
        return None
    max_len = max((len(line) for line in code.lines), default=0)
    full_cols = _code_max_cols(WIDTH * SAFE[0], text_min)
    if not shares_beat:
        return full_cols if max_len > full_cols else None
    side_cols = _code_max_cols(WIDTH * SAFE[0] * CODE_SHARE, text_min)
    if max_len <= side_cols:
        return None
    max_rows = max(1, math.floor((HEIGHT * SAFE[1] / text_min / max(1, max_codes) - 2 * CODE_PAD) / CODE_LINE))
    cap = min(max_len, full_cols)
    for cols in range(side_cols, cap + 1):
        if len(_code_rows(code.lines, cols)) <= max_rows:
            return None if cols >= max_len else cols
    return full_cols if max_len > full_cols else None

def _code_size(
    code: story.Code,
    w: float,
    h: float,
    *,
    text_min: int = TEXT_MIN,
    max_cols: int | None = None,
) -> tuple[float, float]:
    """A code panel as large as the room w x h lets its type be, and never set under text_min."""
    max_w, n_rows = _code_metrics(code.lines, max_cols)
    ew, eh = (max_w + CODE_GUTTER) * MONO + 2 * CODE_PAD, n_rows * CODE_LINE + 2 * CODE_PAD
    fs = max(text_min, min(w / ew, h / eh))
    return ew * fs, eh * fs

def _arrange(
    row: list[str],
    wide: list[str],
    nat: dict[str, tuple[float, float]],
    under: float,
    mode: str,
) -> tuple[dict[str, Box], float, float]:
    """Cells in relative units, and the arrangement's width and height: the row in order of arrival, as
    a line above the band of wide members ("under"), a line beside it ("beside"), or a column beside it
    ("column"). A row member keeps `under` below it for its value."""
    n, col, side = len(row), mode == "column", mode != "under"
    ws, hs = [nat[a][0] for a in row], [nat[a][1] + under for a in row]
    rw, rh = (max(ws, default=0.0), sum(hs) + GUTTER * max(0, n - 1)) if col else \
        (sum(ws) + GUTTER * max(0, n - 1), max(hs, default=0.0))
    bw, bh = max((nat[a][0] for a in wide), default=0.0), sum(nat[a][1] for a in wide) + GUTTER * max(0, len(wide) - 1)
    gap = GUTTER if row and wide else 0.0
    aw, ah = (rw + gap + bw, max(rh, bh)) if side else (max(rw, bw), rh + gap + bh)
    cells: dict[str, Box] = {}
    at = 0.0
    rx, ry = (0.0, (ah - rh) / 2) if side else ((aw - rw) / 2, 0.0)
    for a, w, h in zip(row, ws, hs):
        cells[a] = (rx + (rw - w) / 2, ry + at, nat[a][0], nat[a][1]) if col else (rx + at, ry + (rh - h) / 2, nat[a][0], nat[a][1])
        at += (h if col else w) + GUTTER
    y = (ah - bh) / 2 if side else rh + gap
    for a in wide:
        cells[a] = (rw + gap if side else (aw - nat[a][0]) / 2, y, nat[a][0], nat[a][1])
        y += nat[a][1] + GUTTER
    return cells, aw, ah

def _pack_bands(
    bands: Sequence[Sequence[str]],
    min_w: dict[str, float],
    nat: dict[str, tuple[float, float]],
    vroom: dict[str, float],
    gap: float,
    x0: float,
    y0: float,
    avail_w: float,
    avail_h: float,
    safe_w: float,
    safe_h: float,
) -> tuple[dict[str, Box], float] | None:
    """Place horizontal bands of actors at pixel widths >= `min_w` inside `(x0, y0, avail_w, avail_h)`.
    Returns `(cells, drawn_area)` or `None` if the bands do not fit."""
    non_empty = [list(b) for b in bands if b]
    if not non_empty:
        return None
    w: dict[str, float] = {a: max(min_w[a], 1.0) for b in non_empty for a in b}
    r: dict[str, float] = {a: nat[a][1] / nat[a][0] for b in non_empty for a in b}
    h: dict[str, float] = {a: w[a] * r[a] for a in w}
    band_w = [sum(w[a] for a in b) + gap * (len(b) - 1) for b in non_empty]
    band_h = [max(h[a] + vroom[a] for a in b) for b in non_empty]
    req_w = max(band_w)
    req_h = sum(band_h) + gap * (len(non_empty) - 1)
    if req_w > avail_w + 0.01 or req_h > avail_h + 0.01:
        return None

    safe_w_c = min(safe_w, avail_w)
    safe_h_c = min(safe_h, avail_h)
    s_ref = max(w[a] / nat[a][0] for a in w)
    w_cap = min(avail_w, max(req_w, safe_w_c))
    h_cap = min(avail_h, max(req_h, HEIGHT * TIGHT_GROW_H))
    spare_h = max(0.0, h_cap - req_h)
    wants_h = [max(0.0, max(nat[a][1] * s_ref + vroom[a] for a in b) - band_h[i]) for i, b in enumerate(non_empty)]
    total_want_h = sum(wants_h)
    if spare_h > 0.5 and total_want_h > 0.5:
        h_budgets = [
            band_h[i] + min(wants_h[i], spare_h * wants_h[i] / total_want_h)
            for i in range(len(non_empty))
        ]
    else:
        h_budgets = list(band_h)

    for i, b in enumerate(non_empty):
        hb = h_budgets[i]
        desired_extra: dict[str, float] = {}
        for a in b:
            max_by_h = max(w[a], (hb - vroom[a]) / r[a])
            target_w = min(nat[a][0] * s_ref, max_by_h)
            desired_extra[a] = max(0.0, target_w - w[a])
        spare_w_i = max(0.0, w_cap - band_w[i])
        total_extra = sum(desired_extra.values())
        if spare_w_i > 0.5 and total_extra > 0.5:
            scale_extra = min(1.0, spare_w_i / total_extra)
            for a in b:
                w[a] += desired_extra[a] * scale_extra
                h[a] = w[a] * r[a]

    band_w = [sum(w[a] for a in b) + gap * (len(b) - 1) for b in non_empty]
    band_h = [max(h[a] + vroom[a] for a in b) for b in non_empty]
    req_w = max(band_w)
    req_h = sum(band_h) + gap * (len(non_empty) - 1)

    gap_u = gap
    if req_w < safe_w_c - 0.5 and req_h < safe_h_c - 0.5:
        u = max(1.0, min(safe_w_c / req_w, safe_h_c / req_h))
        if u > 1.001:
            for a in w:
                w[a] *= u
                h[a] *= u
            gap_u = gap * u
            band_w = [sum(w[a] for a in b) + gap_u * (len(b) - 1) for b in non_empty]
            band_h = [max(h[a] + vroom[a] for a in b) for b in non_empty]
            req_w = max(band_w)
            req_h = sum(band_h) + gap_u * (len(non_empty) - 1)

    left = x0 + (avail_w - req_w) / 2.0
    y = y0 + (avail_h - req_h) / 2.0
    cells: dict[str, Box] = {}
    for i, b in enumerate(non_empty):
        rx = left + (req_w - band_w[i]) / 2.0
        for a in b:
            ay = y + (band_h[i] - (h[a] + vroom[a])) / 2.0
            cells[a] = (rx, ay, w[a], h[a])
            rx += w[a] + gap_u
        y += band_h[i] + gap_u
    area = sum(bw_ * bh_ for _, _, bw_, bh_ in cells.values())
    return cells, area

def _pack_beside(
    left_bands: Sequence[Sequence[str]],
    right_bands: Sequence[Sequence[str]],
    min_w: dict[str, float],
    nat: dict[str, tuple[float, float]],
    vroom: dict[str, float],
    gap: float,
    x0: float,
    y0: float,
    avail_w: float,
    avail_h: float,
    safe_w: float,
    safe_h: float,
) -> tuple[dict[str, Box], float] | None:
    """Place `left_bands` beside `right_bands`, each packed in its own column of `(x0, y0, avail_w, avail_h)`."""
    l_bands = [list(b) for b in left_bands if b]
    r_bands = [list(b) for b in right_bands if b]
    if not l_bands or not r_bands:
        return None

    def min_dims(bs: list[list[str]]) -> tuple[float, float]:
        bw = max(sum(max(min_w[a], 1.0) for a in b) + gap * (len(b) - 1) for b in bs)
        bh = sum(
            max(max(min_w[a], 1.0) * (nat[a][1] / nat[a][0]) + vroom[a] for a in b)
            for b in bs
        ) + gap * (len(bs) - 1)
        return bw, bh

    lw_min, lh_min = min_dims(l_bands)
    rw_min, rh_min = min_dims(r_bands)
    req_w = lw_min + gap + rw_min
    req_h = max(lh_min, rh_min)
    if req_w > avail_w + 0.01 or req_h > avail_h + 0.01:
        return None

    safe_w_c = min(safe_w, avail_w)
    safe_h_c = min(safe_h, avail_h)
    w_cap = min(avail_w, max(req_w, safe_w_c))
    spare_w = max(0.0, w_cap - req_w)
    all_actors = [a for b in l_bands + r_bands for a in b]
    s_ref = max(max(min_w[a], 1.0) / nat[a][0] for a in all_actors)
    l_want = max(0.0, max(sum(nat[a][0] * s_ref for a in b) + gap * (len(b) - 1) for b in l_bands) - lw_min)
    r_want = max(0.0, max(sum(nat[a][0] * s_ref for a in b) + gap * (len(b) - 1) for b in r_bands) - rw_min)
    if spare_w > 0.5 and l_want + r_want > 0.5:
        add_l = min(l_want, spare_w * l_want / (l_want + r_want))
        add_r = min(r_want, spare_w * r_want / (l_want + r_want))
    else:
        add_l, add_r = 0.0, 0.0
    lw_bud = lw_min + add_l
    rw_bud = rw_min + add_r
    total_w = lw_bud + gap + rw_bud
    left_x = x0 + (avail_w - total_w) / 2.0
    l_res = _pack_bands(l_bands, min_w, nat, vroom, gap, left_x, y0, lw_bud, avail_h, lw_bud, safe_h_c)
    r_res = _pack_bands(r_bands, min_w, nat, vroom, gap, left_x + lw_bud + gap, y0, rw_bud, avail_h, rw_bud, safe_h_c)
    if l_res is None or r_res is None:
        return None
    cells = dict(l_res[0])
    cells.update(r_res[0])
    return cells, l_res[1] + r_res[1]

def _layout_tight(
    row: list[str],
    wide: list[str],
    nat: dict[str, tuple[float, float]],
    raw_need: dict[str, float],
    vroom: dict[str, float],
    x0: float,
    y0: float,
    avail_w: float,
    avail_h: float,
    safe_w: float,
    safe_h: float,
) -> dict[str, Box] | None:
    """Crowded 48 px layout: first use spare frame margins and tighter gaps in a single row
    (under / beside / column); if that still cannot meet every member's need, split across two rows."""
    gap = TIGHT_GAP
    min_w = {a: max(raw_need.get(a, 0.0), 1.0) for a in row + wide}

    # Preference 1: single row (or column) using unused margins and tighter gaps
    tier1: list[tuple[float, dict[str, Box]]] = []
    if row and wide:
        t1_cands: tuple[tuple[dict[str, Box], float] | None, ...] = (
            _pack_bands([row, *([a] for a in wide)], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
            _pack_beside([row], [[a] for a in wide], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
            _pack_beside([[a] for a in row], [[a] for a in wide], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
        )
        for res in t1_cands:
            if res is not None:
                tier1.append((res[1], res[0]))
    elif row:
        t1_row: tuple[tuple[dict[str, Box], float] | None, ...] = (
            _pack_bands([row], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
            _pack_bands([[a] for a in row], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
        )
        for res in t1_row:
            if res is not None:
                tier1.append((res[1], res[0]))
    elif wide:
        res_w = _pack_bands([[a] for a in wide], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h)
        if res_w is not None:
            tier1.append((res_w[1], res_w[0]))
    if tier1:
        return max(tier1, key=lambda item: item[0])[1]

    # Preference 2a: split `row` contiguously into two rows (with `wide` under or beside)
    if len(row) >= 2:
        tier2a: list[tuple[tuple[int, float], dict[str, Box]]] = []
        for k in range(1, len(row)):
            top_r, bot_r = row[:k], row[k:]
            balance = -abs(len(top_r) - len(bot_r))
            cands2a: tuple[tuple[dict[str, Box], float] | None, ...] = (
                (
                    _pack_bands([top_r, bot_r, *([a] for a in wide)], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
                    _pack_beside([top_r, bot_r], [[a] for a in wide], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),
                )
                if wide
                else (_pack_bands([top_r, bot_r], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h),)
            )
            for res in cands2a:
                if res is not None:
                    tier2a.append(((balance, res[1]), res[0]))
        if tier2a:
            return max(tier2a, key=lambda item: item[0])[1]

    # Preference 2b: contiguous two-row split of all non-code drawings (`row + wide`)
    all_items = row + wide
    if len(all_items) >= 2:
        tier2b: list[tuple[tuple[int, float], dict[str, Box]]] = []
        for k in range(1, len(all_items)):
            top_r, bot_r = all_items[:k], all_items[k:]
            res_2b = _pack_bands([top_r, bot_r], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h)
            if res_2b is not None:
                tier2b.append(((-abs(len(top_r) - len(bot_r)), res_2b[1]), res_2b[0]))
        if tier2b:
            return max(tier2b, key=lambda item: item[0])[1]

    # Preference 2c: order-preserving two-row partition when arrival order interleaves tall and short members
    n = len(all_items)
    if n >= 3:
        partitions: list[tuple[list[str], list[str]]] = []
        if n <= 8:
            for mask in range(1, 1 << (n - 1)):
                top_r = [all_items[i] for i in range(n) if i == 0 or not (mask & (1 << (i - 1)))]
                bot_r = [all_items[i] for i in range(1, n) if mask & (1 << (i - 1))]
                if top_r and bot_r:
                    partitions.append((top_r, bot_r))
        else:
            by_h = sorted(
                range(n),
                key=lambda i: min_w[all_items[i]] * (nat[all_items[i]][1] / nat[all_items[i]][0]),
                reverse=True,
            )
            for k in range(1, n):
                top_set = set(by_h[:k])
                partitions.append((
                    [all_items[i] for i in range(n) if i in top_set],
                    [all_items[i] for i in range(n) if i not in top_set],
                ))
        tier2c: list[tuple[tuple[int, float], dict[str, Box]]] = []
        for top_r, bot_r in partitions:
            res_2c = _pack_bands([top_r, bot_r], min_w, nat, vroom, gap, x0, y0, avail_w, avail_h, safe_w, safe_h)
            if res_2c is not None:
                tier2c.append(((-abs(len(top_r) - len(bot_r)), res_2c[1]), res_2c[0]))
        if tier2c:
            return max(tier2c, key=lambda item: item[0])[1]

    return None

def _layout(
    group: list[str],
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    need: dict[str, float],
    waits: dict[str, direction.Target],
    home_time: dict[str, tuple[float, float]],
    valued: frozenset[str] | set[str] = frozenset(),
    crowded: list[bool] | None = None,
    instances: dict[str, direction.InstanceName] | None = None,
    *,
    text_min: int = TEXT_MIN,
    code_min: int | None = None,
    use_tight: bool | None = None,
    extra_vroom: dict[str, float] | None = None,
    code_wrap: dict[str, int | None] | None = None,
) -> dict[str, Box] | None:
    """Places for actors that share the stage. Code takes the right half; wide members a band under or
    beside a row of the rest in order of arrival, whichever lets the group be larger. The arrangement is
    scaled and centred to fill the safe area, so one member alone is large and in the middle; a member
    that needs more room (`need`, px wide: its words, or what rests in it) is grown inside it. A member
    that enters only to go into another waits above its destination instead of holding a cell, when there is room.
    Whoever is still short of its need is added to `crowded`."""
    if any(str(t.host) not in group or str(t.host) in waits for t in waits.values()):
        return None  # a member waits above a host that is on stage, or not at all

    def member_of(a: str) -> str:
        return str(instances[a].member) if instances is not None and a in instances else a

    eff_code_min = text_min if code_min is None else code_min
    tight_mode = (text_min > TEXT_MIN) if use_tight is None else use_tight
    code = [a for a in group if a in plan.code]
    raw_need_in = need

    def size(a: str) -> str:
        return _effective_size(plan.cast[member_of(a)], raw_need_in.get(a, 0.0), text_min)

    wide = [a for a in group if a not in code and size(a) == "wide"]
    row = [a for a in group if a not in code and a not in wide and a not in waits]
    nat: dict[str, tuple[float, float]] = {}
    for a in wide + row:
        _, _, bw, bh = drawings[member_of(a)].box
        # screens share one scale, their own units: a narrow window is never shown in larger type than a wide one
        k = REL[size(a)] / (screens.W if size(a) == "screen" else bw if size(a) == "wide" else max(bw, bh))
        nat[a] = (bw * k, bh * k)
    places: dict[str, Box] = {}
    W, H = WIDTH * SAFE[0], HEIGHT * SAFE[1]
    x0, y0 = (WIDTH - W) / 2, (HEIGHT - H) / 2
    cx_code: float | None = None
    if code:  # one code block takes the side; a second goes under it
        share = 1.0 if len(code) == len(group) else CODE_SHARE
        cw_map = code_wrap or {}
        sizes = [_code_size(plan.code[a], W * share, H / len(code), text_min=eff_code_min, max_cols=cw_map.get(a)) for a in code]
        cw, y = max(w for w, _ in sizes), (HEIGHT - sum(h for _, h in sizes)) / 2
        cx = x0 + W - cw if len(code) < len(group) else (WIDTH - cw) / 2
        cx_code = cx
        for a, (_, h) in zip(code, sizes):
            places[a], y = (cx, y, cw, h), y + h
        W = cx - x0 - 60  # px between the code and the drawings
    if tight_mode and (wide or row or waits) and W <= 0:
        if waits:
            return None
        if crowded is not None:
            crowded.append(True)
        for a in wide + row:
            places[a] = (x0, y0, 0.0, 0.0)
        return places
    raw_need = need
    need = {a: min(v, W, H * nat[a][0] / nat[a][1]) if a in nat else v for a, v in raw_need.items()}  # never more than the frame holds
    clamped = tight_mode and any(a in nat and raw_need.get(a, 0.0) > need[a] + 0.01 for a in group)
    extra_v = extra_vroom or {}
    under = (
        VALUE_ROOM
        if any(
            (a in valued and not drawings[member_of(a)].label)
            or (text_min > TEXT_MIN and extra_v.get(a, 0.0) > 0.0)
            for a in row
        )
        else 0.0
    )  # a labelled member's value is on it
    best: tuple[tuple[bool, bool, float], dict[str, Box], float, float, float] | None = None
    for mode in ("under", "beside", "column") if row and wide else ("under", "column"):  # wide windows stack
        g = dict(nat)
        cells: dict[str, Box] = {}
        aw, ah, s = 0.0, 0.0, 1.0
        short: dict[str, float] = {}
        for _ in range(40):  # grow whoever is short of its need until it is met, or the arrangement can give no more
            cells, aw, ah = _arrange(row, wide, g, under, mode)
            s = min(W / aw, H / ah) if aw > 0 else 1.0
            short = {a: need[a] / (g[a][0] * s) for a in g if need.get(a, 0.0) > g[a][0] * s + 0.01}
            if not short:
                break
            g = {a: (g[a][0] * short[a] * 1.01, g[a][1] * short[a] * 1.01) if a in short else g[a] for a in g}
        fills = sorted((aw * s / WIDTH, ah * s / HEIGHT), reverse=True) >= [FILL[0], FILL[1]] or len(cells) < 2
        score = (not short, fills, sum(w * h for _, _, w, h in cells.values()) * s * s)  # needs met, the frame filled, the most drawn
        if best is None or score > best[0]:
            best = (score, cells, aw, ah, s)
    tight_cells: dict[str, Box] | None = None
    if tight_mode and (wide or row) and (best is None or not best[0][0] or clamped):
        tx0, ty0 = TIGHT_MARGIN
        tw = (cx_code - tx0 - 60.0) if cx_code is not None else (WIDTH - 2.0 * tx0)
        th = HEIGHT - 2.0 * ty0
        if tw > 0.0 and th > 0.0:
            vroom_px = 14.0 + 1.5 * _value_font(text_min)
            vroom = {
                a: max(
                    vroom_px if a in valued and drawings[member_of(a)].label is None else 0.0,
                    extra_v.get(a, 0.0) if text_min > TEXT_MIN else 0.0,
                )
                for a in row + wide
            }
            tight_cells = _layout_tight(row, wide, nat, raw_need, vroom, tx0, ty0, tw, th, W, H)
    wait_gap = 0.0
    if tight_cells is not None:
        places.update(tight_cells)
        wait_gap = TIGHT_GAP / 2.0
    elif best is not None and best[2] > 0:
        _, cells, aw, ah, s = best
        if crowded is not None and (not best[0][0] or clamped):
            crowded.append(True)
        left, top = x0 + (W - aw * s) / 2, y0 + (H - ah * s) / 2
        for a, (x, y, w, h) in cells.items():
            places[a] = (left + x * s, top + y * s, w * s, h * s)
        wait_gap = GUTTER * s / 2.0
    if tight_cells is not None or (best is not None and best[2] > 0):
        for a, target in waits.items():  # above the part it will go into, at the size it will rest at
            host = str(target.host)
            part = target.part
            if host not in places or part is None:
                return None
            d, md, (hx, hy, hw, hh) = drawings[target.host.member], drawings[member_of(a)], places[host]
            w = max(DOCK_MIN, raw_need.get(a, 0.0))
            h = w * md.box[3] / md.box[2]
            px = hx + (d.pivots[part][0] - d.box[0]) * hw / d.box[2]
            places[a] = (px - w / 2, hy - wait_gap - h, w, h)
            if places[a][1] < 0 or places[a][0] < 0 or places[a][0] + w > WIDTH:
                return None
    for i, a in enumerate(group):
        for b in group[i + 1:]:
            ta, tb = home_time[a], home_time[b]
            if ta[0] < tb[1] and tb[0] < ta[1] and _overlaps(places[a], places[b]):
                if a in waits or b in waits:
                    return None  # no room to wait there: the caller gives it a cell
                raise ValueError(f"stage: {a} and {b} overlap at {places[a]} and {places[b]}")
    return places

GUEST_PAD = 4.0  # px kept between a resting guest (and its words) and neighbouring members/texts in 48 px films

type _GuestError = tuple[str, str, str | None, int, bool]  # (guest_id, dest_s, blocker, size_px, tried_to_min)

@dataclass(frozen=True)
class _GuestSpec:
    id: str
    part: str
    part_box: Box
    tcx: float
    tcy: float
    gw: float
    gh: float
    rel_extras: tuple[Box, ...]

def _overlap_area(p: Box, q: Box) -> float:
    ox = min(p[0] + p[2], q[0] + q[2]) - max(p[0], q[0])
    oy = min(p[1] + p[3], q[1] + q[3]) - max(p[1], q[1])
    return max(0.0, ox) * max(0.0, oy)

def _member_pill_boxes(
    d: cast.Drawing,
    box: Box,
    part_words: dict[str, str],
    values: Sequence[str],
    value_font: int,
    number_font: int,
    *,
    text_min: int = TEXT_MIN,
    forced_outside: frozenset[str] = frozenset(),
) -> list[Box]:
    """Screen-space boxes of pills and numbered-part digits drawn outside or over `d` at `box`."""
    if d.screen is not None or box[2] <= 0.0:
        return []
    k = box[2] / d.box[2]
    out: list[Box] = []
    taken: list[Box] = []
    label_sboxes: list[Box] = (
        [(box[0] + (d.label[1] - d.box[0]) * k, box[1] + (d.label[2] - d.box[1]) * k, d.label[3] * k, d.label[4] * k)]
        if d.label is not None
        else []
    )
    eff_outside = forced_outside | _row_outside_parts(
        d, list(part_words.items()), k, text_min, number_font, box=box,
    )
    outside_items: list[tuple[str, str]] = []
    for part, ptext in part_words.items():
        if not ptext or part not in d.parts:
            continue
        _, inside, _, _, unfit, _ = _fit_part_box_full(
            d, part, ptext, k, 1.0, text_min,
            box=box, number_font=number_font, forced_outside=eff_outside,
        )
        if inside or unfit:
            continue
        outside_items.append((part, ptext))
    pill_map = _part_pill_boxes(
        d, outside_items, k, taken, box=box, label_screen_boxes=label_sboxes,
        value_font=value_font, number_font=number_font, text_min=text_min,
    )
    for part, _ in outside_items:
        sx1, sy1, sw1, sh1 = pill_map[part]
        b1: Box = (box[0] + (sx1 - d.box[0]) * k, box[1] + (sy1 - d.box[1]) * k, sw1 * k, sh1 * k)
        taken.append(b1)
        out.append(b1)
    if d.label is None:
        for vtext in values:
            if not vtext:
                continue
            pw = (len(vtext) * MONO + 1.0) * value_font
            ph = 1.5 * value_font
            out.append((box[0] + box[2] / 2.0 - pw / 2.0, box[1] + box[3] + 14.0, pw, ph))
    for p in _shown_numbered_parts(d, k, text_min):
        nx_p, _, nw_p, _ = _extent(d, p)
        num_m = re.search(r"\d+$", p)
        if num_m is None:
            continue
        tx = box[0] + (nx_p - d.box[0] + nw_p / 2.0) * k
        ty = box[1] + (d.box[3] - cast.PAD) * k + number_font
        tw = len(num_m[0]) * MONO * number_font
        out.append((tx - tw / 2.0, ty - 0.72 * number_font, tw, 0.8 * number_font))
    return out

def _host_own_text_boxes(
    d: cast.Drawing,
    box: Box,
    has_label_words: bool,
    part_words: dict[str, str],
    values: Sequence[str],
    value_font: int,
    number_font: int,
    *,
    skip_label_parts: frozenset[str] = frozenset(),
    text_min: int = TEXT_MIN,
    forced_outside: frozenset[str] = frozenset(),
) -> list[Box]:
    """Screen-space boxes of a host's own texts (label, part pills, boxed part values, value pills, numbered-part digits)."""
    out = _member_pill_boxes(
        d, box, part_words, values, value_font, number_font,
        text_min=text_min, forced_outside=forced_outside,
    )
    if d.screen is None and box[2] > 0.0:
        k = box[2] / d.box[2]
        if text_min > TEXT_MIN:
            eff_outside = forced_outside | _row_outside_parts(
                d, list(part_words.items()), k, text_min, number_font, box=box,
            )
            for part, ptext in part_words.items():
                if not ptext or part not in d.parts or part in skip_label_parts:
                    continue
                pb, inside, _, _ = _fit_part_box(
                    d, part, ptext, k, 1.0, text_min,
                    box=box, number_font=number_font, forced_outside=eff_outside,
                )
                if inside and pb is not None:
                    bx, by, bw, bh = pb.box
                    out.append((box[0] + (bx - d.box[0]) * k, box[1] + (by - d.box[1]) * k, bw * k, bh * k))
        if (
            d.label is not None
            and has_label_words
            and d.label[0] not in skip_label_parts
        ):
            _, lx, ly, lw, lh = d.label
            out.append((box[0] + (lx - d.box[0]) * k, box[1] + (ly - d.box[1]) * k, lw * k, lh * k))
    return out

def _guest_bounds(
    host_box: Box,
    gw: float,
    gh: float,
    rel_extras: Sequence[Box],
    margin: tuple[float, float] = TIGHT_MARGIN,
) -> tuple[float, float, float, float] | None:
    """Allowed `(cx_min, cx_max, cy_min, cy_max)` keeping guest + extras inside the frame's
    margins (`TIGHT_MARGIN`) and over `host_box`."""
    mx, my = margin
    f_cx_lo = mx + gw / 2.0
    f_cx_hi = WIDTH - mx - gw / 2.0
    f_cy_lo = my + gh / 2.0
    f_cy_hi = HEIGHT - my - gh / 2.0
    for rx, ry, rw, rh in rel_extras:
        f_cx_lo = max(f_cx_lo, mx + gw / 2.0 - rx)
        f_cx_hi = min(f_cx_hi, WIDTH - mx + gw / 2.0 - (rx + rw))
        f_cy_lo = max(f_cy_lo, my + gh / 2.0 - ry)
        f_cy_hi = min(f_cy_hi, HEIGHT - my + gh / 2.0 - (ry + rh))
    if f_cx_lo > f_cx_hi + 1e-6 or f_cy_lo > f_cy_hi + 1e-6:
        return None
    hx, hy, hw, hh = host_box
    cx_lo = max(f_cx_lo, min(hx, f_cx_hi))
    cx_hi = min(f_cx_hi, max(hx + hw, f_cx_lo))
    cy_lo = max(f_cy_lo, min(hy, f_cy_hi))
    cy_hi = min(f_cy_hi, max(hy + hh, f_cy_lo))
    if cx_lo > cx_hi + 1e-6 or cy_lo > cy_hi + 1e-6:
        return None
    return cx_lo, cx_hi, cy_lo, cy_hi

def _in_frame_margin(box: Box, margin: tuple[float, float] = TIGHT_MARGIN) -> bool:
    mx, my = margin
    return (
        box[0] >= mx - 1e-6
        and box[1] >= my - 1e-6
        and box[0] + box[2] <= WIDTH - mx + 1e-6
        and box[1] + box[3] <= HEIGHT - my + 1e-6
    )

def _guest_boxes_at(cx: float, cy: float, gw: float, gh: float, rel_extras: Sequence[Box]) -> list[Box]:
    gx, gy = cx - gw / 2.0, cy - gh / 2.0
    return [(gx, gy, gw, gh), *((gx + rx, gy + ry, rw, rh) for rx, ry, rw, rh in rel_extras)]

def _find_guest_spot(
    tcx: float,
    tcy: float,
    host_box: Box,
    gw: float,
    gh: float,
    rel_extras: Sequence[Box],
    obstacles: Sequence[tuple[str, Box]],
    pad: float = GUEST_PAD,
) -> tuple[float, float] | None:
    """Closest centre `(cx, cy)` to `(tcx, tcy)` inside frame margins and over `host_box` clear of `obstacles`."""
    bounds = _guest_bounds(host_box, gw, gh, rel_extras)
    if bounds is None:
        return None
    cx_lo, cx_hi, cy_lo, cy_hi = bounds
    all_rel: tuple[Box, ...] = ((0.0, 0.0, gw, gh), *rel_extras)

    def ok(cx: float, cy: float) -> bool:
        gbox: Box = (cx - gw / 2.0, cy - gh / 2.0, gw, gh)
        if not _overlaps(gbox, host_box):
            return False
        boxes = _guest_boxes_at(cx, cy, gw, gh, rel_extras)
        if not all(_in_frame_margin(b) for b in boxes):
            return False
        return not any(_box_overlaps_pad(b, ob, pad) for b in boxes for _, ob in obstacles)

    c0x = min(max(tcx, cx_lo), cx_hi)
    c0y = min(max(tcy, cy_lo), cy_hi)
    if ok(c0x, c0y):
        return (c0x, c0y)

    xs_raw: list[float] = [c0x, cx_lo, cx_hi, host_box[0] + host_box[2] / 2.0]
    ys_raw: list[float] = [c0y, cy_lo, cy_hi, host_box[1] + host_box[3] / 2.0]
    for _, (ox, oy, ow, oh) in obstacles:
        for rx, ry, rw, rh in all_rel:
            xs_raw.append(ox - pad - (rx + rw) + gw / 2.0)
            xs_raw.append(ox + ow + pad - rx + gw / 2.0)
            ys_raw.append(oy - pad - (ry + rh) + gh / 2.0)
            ys_raw.append(oy + oh + pad - ry + gh / 2.0)
    xs = _dedup_coords(xs_raw, cx_lo, cx_hi)
    ys = _dedup_coords(ys_raw, cy_lo, cy_hi)
    cands = sorted(((cx, cy) for cx in xs for cy in ys), key=lambda p: math.hypot(p[0] - tcx, p[1] - tcy))
    for cx, cy in cands:
        if ok(cx, cy):
            return (cx, cy)
    return None

def _first_guest_blocker(
    tcx: float,
    tcy: float,
    host_box: Box,
    gw: float,
    gh: float,
    rel_extras: Sequence[Box],
    obstacles: Sequence[tuple[str, Box]],
    host_id: str,
) -> str | None:
    """Identify the obstacle most blocking a guest at its ideal clamped position over `host_box`."""
    bounds = _guest_bounds(host_box, gw, gh, rel_extras)
    if bounds is not None:
        cx_lo, cx_hi, cy_lo, cy_hi = bounds
        cx = min(max(tcx, cx_lo), cx_hi)
        cy = min(max(tcy, cy_lo), cy_hi)
    else:
        mx, my = TIGHT_MARGIN
        cx = min(max(tcx, mx + gw / 2.0), WIDTH - mx - gw / 2.0)
        cy = min(max(tcy, my + gh / 2.0), HEIGHT - my - gh / 2.0)
    boxes = _guest_boxes_at(cx, cy, gw, gh, rel_extras)
    best_name: str | None = None
    best_score: tuple[int, float] = (-1, -1.0)
    for obs_name, ob in obstacles:
        area = sum(_overlap_area(b, ob) for b in boxes)
        if area <= 0.0:
            if any(_box_overlaps_pad(b, ob, GUEST_PAD) for b in boxes):
                area = 0.01
            else:
                continue
        non_host = 1 if obs_name != host_id else 0
        score = (non_host, area)
        if score > best_score:
            best_score = score
            best_name = obs_name
    return best_name

def _solve_host_guests_at_size(
    specs: Sequence[_GuestSpec],
    host_box: Box,
    obstacles: Sequence[tuple[str, Box]],
    pad: float,
) -> list[PosePoint] | None:
    """Place one or more guests on one host at fixed sizes, over `host_box`, in frame, apart from
    `obstacles` and from each other. Returns PosePoints in `specs` order, or None."""
    m = len(specs)
    if m == 0:
        return []
    if m == 1:
        sp = specs[0]
        spot = _find_guest_spot(sp.tcx, sp.tcy, host_box, sp.gw, sp.gh, sp.rel_extras, obstacles, pad)
        return [(spot[0], spot[1], sp.gw)] if spot is not None else None

    def try_sequential(order_idxs: Sequence[int], targets: dict[int, tuple[float, float]]) -> list[PosePoint] | None:
        placed: dict[int, PosePoint] = {}
        cur_obs = list(obstacles)
        for idx in order_idxs:
            sp = specs[idx]
            tx, ty = targets[idx]
            spot = _find_guest_spot(tx, ty, host_box, sp.gw, sp.gh, sp.rel_extras, cur_obs, pad)
            if spot is None:
                return None
            placed[idx] = (spot[0], spot[1], sp.gw)
            for b in _guest_boxes_at(spot[0], spot[1], sp.gw, sp.gh, sp.rel_extras):
                cur_obs.append((sp.id, b))
        return [placed[i] for i in range(m)]

    # 1. Group guests sharing a part symmetrically along that part's longer side, then place sequentially
    by_part: dict[str, list[int]] = {}
    for i, sp in enumerate(specs):
        by_part.setdefault(sp.part, []).append(i)
    if any(len(g_idxs) >= 2 for g_idxs in by_part.values()):
        sym_targets: dict[int, tuple[float, float]] = {i: (sp.tcx, sp.tcy) for i, sp in enumerate(specs)}
        for g_idxs in by_part.values():
            if len(g_idxs) < 2:
                continue
            pb = specs[g_idxs[0]].part_box
            col = pb[3] >= pb[2]
            if col:
                spans = [specs[i].gh for i in g_idxs]
                total = sum(spans) + pad * (len(g_idxs) - 1)
                at = specs[g_idxs[0]].tcy - total / 2.0
                for i, h_i in zip(g_idxs, spans):
                    sym_targets[i] = (specs[i].tcx, at + h_i / 2.0)
                    at += h_i + pad
            else:
                spans = [specs[i].gw for i in g_idxs]
                total = sum(spans) + pad * (len(g_idxs) - 1)
                at = specs[g_idxs[0]].tcx - total / 2.0
                for i, w_i in zip(g_idxs, spans):
                    sym_targets[i] = (at + w_i / 2.0, specs[i].tcy)
                    at += w_i + pad
        if (res := try_sequential(range(m), sym_targets)) is not None:
            return res

    # 2. Direct sequential placement around each guest's own part centre
    raw_targets = {i: (sp.tcx, sp.tcy) for i, sp in enumerate(specs)}
    if (res := try_sequential(range(m), raw_targets)) is not None:
        return res

    # 3. Stacked vertically over host (sorted top to bottom by target part centre)
    mx, my = TIGHT_MARGIN
    hx, hy, hw, hh = host_box
    v_order = sorted(range(m), key=lambda i: (specs[i].tcy, i))
    v_top_ov = [max((max(0.0, -ry) for _, ry, _, _ in specs[i].rel_extras), default=0.0) for i in v_order]
    v_bot_ov = [max((max(0.0, ry + rh - specs[i].gh) for _, ry, _, rh in specs[i].rel_extras), default=0.0) for i in v_order]
    v_slots = [v_top_ov[j] + specs[i].gh + v_bot_ov[j] for j, i in enumerate(v_order)]
    v_total = sum(v_slots) + pad * (m - 1)
    if v_total <= HEIGHT - 2.0 * my + 1e-6:
        offsets_y: list[float] = []
        acc = 0.0
        for j, i in enumerate(v_order):
            offsets_y.append(acc + v_top_ov[j] + specs[i].gh / 2.0)
            acc += v_slots[j] + pad
        cx_lo, cx_hi = mx, float(WIDTH) - mx
        for i in v_order:
            b_i = _guest_bounds(host_box, specs[i].gw, specs[i].gh, specs[i].rel_extras)
            if b_i is None:
                cx_lo, cx_hi = 1.0, 0.0
                break
            cx_lo = max(cx_lo, b_i[0])
            cx_hi = min(cx_hi, b_i[1])
        if cx_lo <= cx_hi + 1e-6:
            avg_tx = sum(specs[i].tcx for i in v_order) / m
            avg_ty = sum(specs[i].tcy for i in v_order) / m
            top0 = avg_ty - v_total / 2.0
            top_lo, top_hi = my, max(my, HEIGHT - my - v_total)
            xs_v_raw: list[float] = [avg_tx, cx_lo, cx_hi, hx + hw / 2.0]
            ts_v_raw: list[float] = [top0, top_lo, top_hi, hy + hh / 2.0 - v_total / 2.0]
            for _, (ox, oy, ow, oh) in obstacles:
                for j, i in enumerate(v_order):
                    sp = specs[i]
                    off_y = offsets_y[j]
                    for rx, ry, rw, rh in ((0.0, 0.0, sp.gw, sp.gh), *sp.rel_extras):
                        xs_v_raw.append(ox - pad - (rx + rw) + sp.gw / 2.0)
                        xs_v_raw.append(ox + ow + pad - rx + sp.gw / 2.0)
                        ts_v_raw.append(oy - pad - (ry + rh) + sp.gh / 2.0 - off_y)
                        ts_v_raw.append(oy + oh + pad - ry + sp.gh / 2.0 - off_y)
            xs_v = _dedup_coords(xs_v_raw, cx_lo, cx_hi)
            ts_v = _dedup_coords(ts_v_raw, top_lo, top_hi)
            for cx, top in sorted(((x, y) for x in xs_v for y in ts_v), key=lambda p: math.hypot(p[0] - avg_tx, p[1] - top0)):
                ok_v = True
                pos_v: dict[int, PosePoint] = {}
                for j, i in enumerate(v_order):
                    sp = specs[i]
                    cy = top + offsets_y[j]
                    gbox: Box = (cx - sp.gw / 2.0, cy - sp.gh / 2.0, sp.gw, sp.gh)
                    if not _overlaps(gbox, host_box):
                        ok_v = False
                        break
                    gboxes = _guest_boxes_at(cx, cy, sp.gw, sp.gh, sp.rel_extras)
                    if not all(_in_frame_margin(b) for b in gboxes):
                        ok_v = False
                        break
                    if any(_box_overlaps_pad(b, ob, pad) for b in gboxes for _, ob in obstacles):
                        ok_v = False
                        break
                    pos_v[i] = (cx, cy, sp.gw)
                if ok_v:
                    return [pos_v[i] for i in range(m)]

    # 4. Row horizontally over host (sorted left to right by target part centre)
    h_order = sorted(range(m), key=lambda i: (specs[i].tcx, i))
    h_left_ov = [max((max(0.0, -rx) for rx, _, _, _ in specs[i].rel_extras), default=0.0) for i in h_order]
    h_right_ov = [max((max(0.0, rx + rw - specs[i].gw) for rx, _, rw, _ in specs[i].rel_extras), default=0.0) for i in h_order]
    h_slots = [h_left_ov[j] + specs[i].gw + h_right_ov[j] for j, i in enumerate(h_order)]
    h_total = sum(h_slots) + pad * (m - 1)
    if h_total <= WIDTH - 2.0 * mx + 1e-6:
        offsets_x: list[float] = []
        acc_x = 0.0
        for j, i in enumerate(h_order):
            offsets_x.append(acc_x + h_left_ov[j] + specs[i].gw / 2.0)
            acc_x += h_slots[j] + pad
        cy_lo, cy_hi = my, float(HEIGHT) - my
        for i in h_order:
            b_i = _guest_bounds(host_box, specs[i].gw, specs[i].gh, specs[i].rel_extras)
            if b_i is None:
                cy_lo, cy_hi = 1.0, 0.0
                break
            cy_lo = max(cy_lo, b_i[2])
            cy_hi = min(cy_hi, b_i[3])
        if cy_lo <= cy_hi + 1e-6:
            avg_tx = sum(specs[i].tcx for i in h_order) / m
            avg_ty = sum(specs[i].tcy for i in h_order) / m
            left0 = avg_tx - h_total / 2.0
            left_lo, left_hi = mx, max(mx, WIDTH - mx - h_total)
            ls_h_raw: list[float] = [left0, left_lo, left_hi, hx + hw / 2.0 - h_total / 2.0]
            ys_h_raw: list[float] = [avg_ty, cy_lo, cy_hi, hy + hh / 2.0]
            for _, (ox, oy, ow, oh) in obstacles:
                for j, i in enumerate(h_order):
                    sp = specs[i]
                    off_x = offsets_x[j]
                    for rx, ry, rw, rh in ((0.0, 0.0, sp.gw, sp.gh), *sp.rel_extras):
                        ls_h_raw.append(ox - pad - (rx + rw) + sp.gw / 2.0 - off_x)
                        ls_h_raw.append(ox + ow + pad - rx + sp.gw / 2.0 - off_x)
                        ys_h_raw.append(oy - pad - (ry + rh) + sp.gh / 2.0)
                        ys_h_raw.append(oy + oh + pad - ry + sp.gh / 2.0)
            ls_h = _dedup_coords(ls_h_raw, left_lo, left_hi)
            ys_h = _dedup_coords(ys_h_raw, cy_lo, cy_hi)
            for left, cy in sorted(((x, y) for x in ls_h for y in ys_h), key=lambda p: math.hypot(p[0] - left0, p[1] - avg_ty)):
                ok_h = True
                pos_h: dict[int, PosePoint] = {}
                for j, i in enumerate(h_order):
                    sp = specs[i]
                    cx = left + offsets_x[j]
                    gbox = (cx - sp.gw / 2.0, cy - sp.gh / 2.0, sp.gw, sp.gh)
                    if not _overlaps(gbox, host_box):
                        ok_h = False
                        break
                    gboxes = _guest_boxes_at(cx, cy, sp.gw, sp.gh, sp.rel_extras)
                    if not all(_in_frame_margin(b) for b in gboxes):
                        ok_h = False
                        break
                    if any(_box_overlaps_pad(b, ob, pad) for b in gboxes for _, ob in obstacles):
                        ok_h = False
                        break
                    pos_h[i] = (cx, cy, sp.gw)
                if ok_h:
                    return [pos_h[i] for i in range(m)]

    # 5. Reverse arrival order fallback
    if (res := try_sequential(list(reversed(range(m))), raw_targets)) is not None:
        return res
    return None
