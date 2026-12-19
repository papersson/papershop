"""Tactile SVG micro-interaction primitives for narrated explainers (`visually-explain 0.11.0`).

Adapted for attention-budgeted dark-mode explainers (`TASTE 5.20`):
- Every micro-interaction fires ONCE on its exact spoken cue and settles dead-still.
- Pass linear progress `lin(t, t0, dur)` over `0.60–0.75 s` into each primitive (single internal
  `ease_in_out_cubic`; never double-ease with `prog(..., EASE_OUT_EXPO)`).
- One-Move-Per-Beat restraint: fire at most one hero tactile primitive per spoken beat while
  secondary badges settle quietly.
- Restrict `square_trace` to compact focal chips/badges (`<= 420x160 px`), never large panels.
- Pure deterministic SVG compatible with `film-raster` / `resvg` (no CSS animations, no SMIL).
"""
from __future__ import annotations

import contextvars
import math
from collections.abc import Sequence
from xml.sax.saxutils import escape

FONT_SANS: str = "Geist, sans-serif"
FONT_MONO: str = "Geist Mono, monospace"

# Canonical explainer micro-interaction timing bounds (seconds)
TACTILE_MIN_DUR: float = 0.60
TACTILE_MAX_DUR: float = 0.75
TACTILE_DEFAULT_DUR: float = 0.64

# Compact-only ceiling for `square_trace` focal chips/badges (pixels at 1920x1080)
SQUARE_TRACE_MAX_W: float = 420.0
SQUARE_TRACE_MAX_H: float = 160.0

# Motivated camera timing & zoom band (`TASTE 6.4`, `TASTE 8.4`, `TASTE 5.21`)
CAMERA_MOVE_DUR: float = 0.75
CAMERA_ZOOM_MIN: float = 1.30
CAMERA_ZOOM_MAX: float = 1.46
_CAMERA_W: float = 1920.0
_CAMERA_H: float = 1080.0
_CAM_ZOOM_VAR: contextvars.ContextVar[float] = contextvars.ContextVar("film_moments_cam_zoom", default=1.0)


def _clamp01(v: float) -> float:
    return 0.0 if v <= 0.0 else (1.0 if v >= 1.0 else v)


def _lerp(a: float, b: float, u: float) -> float:
    return a + (b - a) * u


def _fmt(v: float) -> str:
    return f"{v:.2f}"


def _esc_attr(v: str) -> str:
    return escape(v, {'"': "&quot;"})


def ease_out_expo(u: float) -> float:
    """Fast-start exponential ease-out in `[0, 1]`."""
    u = _clamp01(u)
    return 1.0 if u >= 1.0 else 1.0 - math.pow(2.0, -10.0 * u)


def ease_out_quint(u: float) -> float:
    """Quintic ease-out in `[0, 1]`."""
    u = _clamp01(u)
    r = 1.0 - u
    return 1.0 - r * r * r * r * r


def ease_out_cubic(u: float) -> float:
    """Cubic ease-out in `[0, 1]`."""
    u = _clamp01(u)
    r = 1.0 - u
    return 1.0 - r * r * r


def ease_in_out_cubic(u: float) -> float:
    """Symmetric cubic ease-in-out in `[0, 1]` (internal curve for tactile explainer primitives)."""
    u = _clamp01(u)
    if u < 0.5:
        return 4.0 * u * u * u
    r = -2.0 * u + 2.0
    return 1.0 - (r * r * r) / 2.0


def lin(t: float, t0: float, dur: float) -> float:
    """Linear progress in `[0, 1]` over `[t0, t0 + dur]`.

    Always pass `lin(t, t0, dur)` (over `0.60–0.75 s`) into tactile primitives that apply their
    own internal `ease_in_out_cubic`, avoiding accidental double-easing.
    """
    if dur <= 0.0:
        return 1.0 if t >= t0 else 0.0
    return _clamp01((t - t0) / dur)


linear_progress = lin


def damped_recoil(t: float, t0: float, amp: float = 2.4, dur: float = 0.28) -> float:
    """Short exponentially damped horizontal tremor on collision/clobber; settles dead-still to `0.0`."""
    dt = t - t0
    if dt <= 0.0 or dt >= dur:
        return 0.0
    return math.sin(dt * 48.0) * math.exp(-dt * 14.0) * amp


def odometer_slot(
    x: float,
    y: float,
    old_txt: str,
    new_txt: str,
    p: float,
    size: float,
    old_col: str,
    new_col: str,
    clip_id: str,
    *,
    width: float = 120.0,
    anchor: str = "start",
    weight: int = 600,
    direction: float = 1.0,
    opacity: float = 1.0,
    font_family: str = FONT_MONO,
) -> str:
    """Vertical masked `<clipPath>` odometer roll (`tabular-nums`, single internal `ease_in_out_cubic`).

    Pass linear progress `p = lin(t, t0, 0.64)`. `direction=+1.0` rolls upward (increment);
    `direction=-1.0` rolls downward (decrement/overwrite). Accepts any short string pair
    (e.g. `"?" -> "7"`, `"7" -> "8"`, `"$100" -> "$200"`, `"v1" -> "v2"`).
    """
    p = _clamp01(p)
    if opacity <= 0.005:
        return ""
    slot_h = size * 1.32
    top_y = y - size * 0.96
    if anchor == "end":
        cx0 = x - width
    elif anchor == "middle":
        cx0 = x - width * 0.5
    else:
        cx0 = x - 4.0

    u = ease_in_out_cubic(p)
    travel = size * 1.18 * direction
    old_dy = -travel * u
    new_dy = travel * (1.0 - u)
    old_op = _clamp01(1.0 - u * 1.25) * opacity
    new_op = _clamp01((u - 0.05) / 0.78) * opacity

    cid = _esc_attr(clip_id)
    ff = _esc_attr(font_family)
    active = ' data-moment-active="1"' if 0.02 < p < 0.98 else ""
    out = [
        f'<defs><clipPath id="{cid}"><rect x="{_fmt(cx0)}" y="{_fmt(top_y)}" width="{_fmt(width)}" height="{_fmt(slot_h)}"/></clipPath></defs>',
        f'<g clip-path="url(#{cid})" data-moment="odometer"{active}>',
    ]
    if old_op > 0.01:
        out.append(
            f'<text x="{_fmt(x)}" y="{_fmt(y + old_dy)}" font-family="{ff}" font-size="{_fmt(size)}" '
            f'font-weight="{weight}" fill="{_esc_attr(old_col)}" text-anchor="{_esc_attr(anchor)}" '
            f'opacity="{old_op:.3f}" font-variant-numeric="tabular-nums">{escape(old_txt)}</text>'
        )
    if new_op > 0.01:
        out.append(
            f'<text x="{_fmt(x)}" y="{_fmt(y + new_dy)}" font-family="{ff}" font-size="{_fmt(size)}" '
            f'font-weight="{weight}" fill="{_esc_attr(new_col)}" text-anchor="{_esc_attr(anchor)}" '
            f'opacity="{new_op:.3f}" font-variant-numeric="tabular-nums">{escape(new_txt)}</text>'
        )
    out.append("</g>")
    return "\n".join(out)


def mechanical_padlock(
    cx: float,
    cy: float,
    color: str,
    bg: str,
    lock_p: float,
    *,
    scale: float = 1.0,
    impact_t: float = -1.0,
    opacity: float = 1.0,
) -> str:
    """Articulated mechanical padlock: shackle pivots `-34°` + `-7 px` lift, drops & snaps cleanly.

    Works smoothly for both locking (`0 -> 1`) and unlocking (`1 -> 0`) when driven with linear
    progress `lin(t, t0, 0.64)`. Set `impact_t = t - snap_time` for a `2.6 px` damped vertical
    body settle on lock snap.
    """
    if opacity <= 0.005:
        return ""
    u = _clamp01(lock_p)
    u_rot = ease_in_out_cubic(_clamp01(u / 0.72))
    u_drop = ease_in_out_cubic(_clamp01((u - 0.25) / 0.75))
    shackle_rot = _lerp(-34.0, 0.0, u_rot)
    shackle_dy = _lerp(-7.0, 0.0, u_drop)
    body_dy = 0.0
    if 0.0 < impact_t < 0.28:
        body_dy = math.sin(impact_t * 26.0) * math.exp(-impact_t * 14.0) * 2.6

    col = _esc_attr(color)
    fill_bg = _esc_attr(bg)
    active = ' data-moment-active="1"' if 0.02 < u < 0.98 else ""
    return (
        f'<g transform="translate({_fmt(cx)},{_fmt(cy + body_dy)}) scale({_fmt(scale)})" '
        f'opacity="{opacity:.3f}" data-moment="padlock"{active}>'
        f'<g transform="translate(0,{_fmt(shackle_dy)}) rotate({_fmt(shackle_rot)} -7 -4)">'
        f'<path d="M -7 -4 V -11 A 7 7 0 0 1 7 -11 V -4" fill="none" stroke="{col}" '
        f'stroke-width="2.4" stroke-linecap="round"/>'
        f"</g>"
        f'<rect x="-11" y="-4" width="22" height="17" rx="4" fill="{fill_bg}" stroke="{col}" stroke-width="2.1"/>'
        f'<circle cx="0" cy="3.5" r="{_fmt(_lerp(1.6, 2.3, u))}" fill="{col}"/>'
        f'<line x1="0" y1="5.0" x2="0" y2="8.8" stroke="{col}" stroke-width="1.9" '
        f'stroke-linecap="round" opacity="{_lerp(0.35, 1.0, u):.2f}"/>'
        f"</g>"
    )


def stroke_check(
    cx: float,
    cy: float,
    color: str,
    bg: str,
    p: float,
    *,
    r: float = 10.5,
    opacity: float = 1.0,
) -> str:
    """Circle traces its perimeter, then a vector checkmark draws smoothly along its stroke path."""
    p = _clamp01(p)
    if p <= 0.005 or opacity <= 0.005:
        return ""
    p_ring = ease_out_cubic(_clamp01(p / 0.52))
    p_tick = ease_in_out_cubic(_clamp01((p - 0.28) / 0.72))
    circ = 2.0 * math.pi * r
    ring_dash = circ * p_ring
    tick_len = 2.1 * r
    tick_off = tick_len * (1.0 - p_tick)
    x1, y1 = cx - r * 0.42, cy + r * 0.04
    x2, y2 = cx - r * 0.10, cy + r * 0.38
    x3, y3 = cx + r * 0.46, cy - r * 0.34
    sc = _lerp(0.88, 1.0, p_ring)
    col = _esc_attr(color)
    fill_bg = _esc_attr(bg)
    active = ' data-moment-active="1"' if 0.02 < p < 0.98 else ""
    return (
        f'<g opacity="{opacity:.3f}" transform="translate({_fmt(cx)},{_fmt(cy)}) scale({_fmt(sc)}) '
        f'translate({_fmt(-cx)},{_fmt(-cy)})" data-moment="stroke_check"{active}>'
        f'<circle cx="{_fmt(cx)}" cy="{_fmt(cy)}" r="{_fmt(r)}" fill="{fill_bg}" opacity="{p_ring:.3f}"/>'
        f'<circle cx="{_fmt(cx)}" cy="{_fmt(cy)}" r="{_fmt(r)}" fill="none" stroke="{col}" stroke-width="1.65" '
        f'stroke-dasharray="{_fmt(ring_dash)} {_fmt(circ)}" transform="rotate(-90 {_fmt(cx)} {_fmt(cy)})"/>'
        f'<path d="M {_fmt(x1)} {_fmt(y1)} L {_fmt(x2)} {_fmt(y2)} L {_fmt(x3)} {_fmt(y3)}" fill="none" stroke="{col}" '
        f'stroke-width="2.15" stroke-linecap="round" stroke-linejoin="round" '
        f'stroke-dasharray="{_fmt(tick_len)}" stroke-dashoffset="{_fmt(tick_off)}"/>'
        f"</g>"
    )


def stroke_cross(
    cx: float,
    cy: float,
    color: str,
    bg: str,
    p: float,
    *,
    r: float = 10.5,
    opacity: float = 1.0,
) -> str:
    """Circle traces its perimeter, then two cross strokes draw sequentially."""
    p = _clamp01(p)
    if p <= 0.005 or opacity <= 0.005:
        return ""
    p_ring = ease_out_cubic(_clamp01(p / 0.48))
    p_s1 = ease_in_out_cubic(_clamp01((p - 0.22) / 0.44))
    p_s2 = ease_in_out_cubic(_clamp01((p - 0.48) / 0.52))
    circ = 2.0 * math.pi * r
    d = r * 0.38
    seg_len = 2.0 * d * math.sqrt(2.0) + 1.0
    sc = _lerp(0.88, 1.0, p_ring)
    col = _esc_attr(color)
    fill_bg = _esc_attr(bg)
    active = ' data-moment-active="1"' if 0.02 < p < 0.98 else ""
    return (
        f'<g opacity="{opacity:.3f}" transform="translate({_fmt(cx)},{_fmt(cy)}) scale({_fmt(sc)}) '
        f'translate({_fmt(-cx)},{_fmt(-cy)})" data-moment="stroke_cross"{active}>'
        f'<circle cx="{_fmt(cx)}" cy="{_fmt(cy)}" r="{_fmt(r)}" fill="{fill_bg}" opacity="{p_ring:.3f}"/>'
        f'<circle cx="{_fmt(cx)}" cy="{_fmt(cy)}" r="{_fmt(r)}" fill="none" stroke="{col}" stroke-width="1.65" '
        f'stroke-dasharray="{_fmt(circ * p_ring)} {_fmt(circ)}" transform="rotate(-90 {_fmt(cx)} {_fmt(cy)})"/>'
        f'<line x1="{_fmt(cx - d)}" y1="{_fmt(cy - d)}" x2="{_fmt(cx + d)}" y2="{_fmt(cy + d)}" stroke="{col}" '
        f'stroke-width="2.15" stroke-linecap="round" stroke-dasharray="{_fmt(seg_len)}" '
        f'stroke-dashoffset="{_fmt(seg_len * (1.0 - p_s1))}"/>'
        f'<line x1="{_fmt(cx + d)}" y1="{_fmt(cy - d)}" x2="{_fmt(cx - d)}" y2="{_fmt(cy + d)}" stroke="{col}" '
        f'stroke-width="2.15" stroke-linecap="round" stroke-dasharray="{_fmt(seg_len)}" '
        f'stroke-dashoffset="{_fmt(seg_len * (1.0 - p_s2))}"/>'
        f"</g>"
    )


def square_trace(
    x: float,
    y: float,
    w: float,
    h: float,
    rx: float,
    color: str,
    p: float,
    *,
    stroke_width: float = 2.0,
    opacity: float = 1.0,
) -> str:
    """One-shot accent perimeter sweep around a compact rounded rect, settling to a calm `0.50` ring.

    Keep `square_trace` strictly to compact focal chips/badges (`w <= 420`, `h <= 160`);
    never trace full-width cards or large panels.
    """
    p = _clamp01(p)
    if p <= 0.005 or opacity <= 0.005:
        return ""
    perim = 2.0 * (w + h - 2.0 * rx) + 2.0 * math.pi * rx
    draw = ease_in_out_cubic(p)
    ring_op = _lerp(0.95, 0.50, _clamp01((p - 0.65) / 0.35)) * opacity
    active = ' data-moment-active="1"' if 0.02 < p < 0.98 else ""
    return (
        f'<rect x="{_fmt(x)}" y="{_fmt(y)}" width="{_fmt(w)}" height="{_fmt(h)}" rx="{_fmt(rx)}" '
        f'fill="none" stroke="{_esc_attr(color)}" stroke-width="{_fmt(stroke_width)}" stroke-linecap="round" '
        f'stroke-dasharray="{_fmt(perim * draw)} {_fmt(perim)}" opacity="{ring_op:.3f}" '
        f'data-moment="square_trace"{active}/>'
    )


def morph_status_pill(
    right_x: float,
    cy: float,
    old_label: str,
    new_label: str,
    p: float,
    old_w: float,
    new_w: float,
    old_col: str,
    new_col: str,
    bg: str,
    ring: str,
    clip_id: str,
    *,
    icon_svg: str = "",
    h: float = 34.0,
    opacity: float = 1.0,
    font_family: str = FONT_MONO,
) -> str:
    """Right-anchored status pill that smoothly interpolates width while rolling labels inside a `<clipPath>`."""
    if opacity <= 0.005:
        return ""
    p = _clamp01(p)
    u_roll = ease_in_out_cubic(p)
    w = _lerp(old_w, new_w, u_roll)
    x0 = right_x - w
    y0 = cy - h * 0.5
    text_x = right_x - 14.0
    text_y = cy + 5.5

    travel = 22.0
    old_dy = -travel * u_roll
    new_dy = travel * (1.0 - u_roll)
    old_op = _clamp01(1.0 - u_roll * 1.30)
    new_op = _clamp01((u_roll - 0.08) / 0.76)

    cid = _esc_attr(clip_id)
    ff = _esc_attr(font_family)
    active = ' data-moment-active="1"' if 0.02 < p < 0.98 else ""
    out = [
        f'<defs><clipPath id="{cid}"><rect x="{_fmt(x0 + 2)}" y="{_fmt(y0 + 2)}" '
        f'width="{_fmt(max(4.0, w - 4))}" height="{_fmt(max(4.0, h - 4))}" rx="{_fmt(max(0.0, h * 0.5 - 1))}"/></clipPath></defs>',
        f'<g opacity="{opacity:.3f}" data-moment="morph_pill"{active}>',
        f'<rect x="{_fmt(x0)}" y="{_fmt(y0)}" width="{_fmt(w)}" height="{_fmt(h)}" rx="{_fmt(h * 0.5)}" '
        f'fill="{_esc_attr(bg)}" stroke="{_esc_attr(ring)}" stroke-width="1.2"/>',
        f'<g clip-path="url(#{cid})">',
    ]
    if icon_svg:
        out.append(icon_svg)
    if old_label and old_op > 0.01:
        out.append(
            f'<text x="{_fmt(text_x)}" y="{_fmt(text_y + old_dy)}" font-family="{ff}" font-size="14.5" '
            f'font-weight="600" fill="{_esc_attr(old_col)}" text-anchor="end" opacity="{old_op:.3f}">{escape(old_label)}</text>'
        )
    if new_label and new_op > 0.01:
        out.append(
            f'<text x="{_fmt(text_x)}" y="{_fmt(text_y + new_dy)}" font-family="{ff}" font-size="14.5" '
            f'font-weight="600" fill="{_esc_attr(new_col)}" text-anchor="end" opacity="{new_op:.3f}">{escape(new_label)}</text>'
        )
    out.append("</g></g>")
    return "\n".join(out)


def launch_packet(
    x: float,
    y0: float,
    y1: float,
    p: float,
    label: str,
    color: str,
    bg: str,
    *,
    opacity: float = 1.0,
    font_family: str = FONT_MONO,
) -> str:
    """Crisp directional capsule with velocity-scaled speed tail that launches cleanly and vanishes on arrival."""
    p = _clamp01(p)
    if p <= 0.02 or p >= 0.98 or opacity <= 0.005:
        return ""
    u = ease_in_out_cubic(p)
    cy = _lerp(y0, y1, u)
    sgn = 1.0 if y1 > y0 else -1.0
    vel = math.sin(math.pi * p)
    op = _clamp01(min(p * 6.0, (1.0 - p) * 6.0)) * opacity
    pw = max(36.0, len(label) * 9.8 + 24.0)
    ph = 27.0
    tail_len = 26.0 * vel
    col = _esc_attr(color)
    fill_bg = _esc_attr(bg)
    ff = _esc_attr(font_family)
    return (
        f'<g opacity="{op:.3f}" data-moment="launch_packet" data-moment-active="1">'
        f'<line x1="{_fmt(x)}" y1="{_fmt(cy - sgn * (ph * 0.5 + 2))}" '
        f'x2="{_fmt(x)}" y2="{_fmt(cy - sgn * (ph * 0.5 + 2 + tail_len))}" '
        f'stroke="{col}" stroke-width="2.0" stroke-linecap="round" opacity="{(vel * 0.65):.3f}"/>'
        f'<rect x="{_fmt(x - pw * 0.5)}" y="{_fmt(cy - ph * 0.5)}" width="{_fmt(pw)}" height="{_fmt(ph)}" '
        f'rx="13.5" fill="{fill_bg}" stroke="{col}" stroke-width="1.5"/>'
        f'<text x="{_fmt(x)}" y="{_fmt(cy + 4.8)}" font-family="{ff}" font-size="13.5" font-weight="600" '
        f'fill="{col}" text-anchor="middle">{escape(label)}</text>'
        f"</g>"
    )


def camera_state(
    t: float,
    keyframes: Sequence[tuple[float, float, float, float]],
    move_dur: float = CAMERA_MOVE_DUR,
    *,
    w: float = _CAMERA_W,
    h: float = _CAMERA_H,
) -> tuple[float, float, float, bool]:
    """Motivated SVG camera state `(cx, cy, z, is_moving)` over chronological `(when, cx, cy, z)` keyframes.

    Eases smoothly between wide `(w / 2, h / 2, 1.0)` and motivated focal close-ups (`1.30x–1.46x`)
    via `ease_in_out_cubic`, then holds dead-still (`is_moving=False`) with zero drift or overshoot.
    Schedule camera moves strictly in tactile-free quiet gaps so `data-camera-moving="1"` never
    overlaps `data-moment-active="1"`.
    """
    cx, cy, z = w * 0.5, h * 0.5, 1.0
    moving = False
    for when, ncx, ncy, nz in keyframes:
        if t < when:
            break
        dt = t - when
        if move_dur > 0.0 and dt < move_dur:
            u = ease_in_out_cubic(dt / move_dur)
            cx = _lerp(cx, ncx, u)
            cy = _lerp(cy, ncy, u)
            z = _lerp(z, nz, u)
            moving = True
            break
        cx, cy, z = float(ncx), float(ncy), float(nz)
        moving = False
    return cx, cy, z, moving


def camera_group_open(
    cx: float,
    cy: float,
    z: float,
    is_moving: bool,
    *,
    w: float = _CAMERA_W,
    h: float = _CAMERA_H,
) -> str:
    """Open an SVG camera `<g>` centered on `(cx, cy)` at zoom `z`, or return `""` at wide `1.0x`.

    Emits `data-camera="1"`, `data-camera-moving="0|1"`, and `data-camera-zoom="..."` for
    deterministic `TASTE 8.4` zoomed-rest bounds and change-blindness lint verification.
    """
    if abs(z - 1.0) < 0.0005 and abs(cx - w * 0.5) < 0.05 and abs(cy - h * 0.5) < 0.05:
        return ""
    tx = w * 0.5 - cx * z
    ty = h * 0.5 - cy * z
    mv = "1" if is_moving else "0"
    return (
        f'<g data-camera="1" data-camera-moving="{mv}" data-camera-zoom="{z:.3f}" '
        f'transform="translate({_fmt(tx)},{_fmt(ty)}) scale({z:.4f})">'
    )


def set_camera_zoom(z: float) -> None:
    """Record the active camera zoom factor in the current context for zero-arg `header_opacity()`."""
    _CAM_ZOOM_VAR.set(float(z))


def header_opacity(
    z: float | None = None,
    *,
    fade_start: float = 1.01,
    fade_span: float = 0.14,
) -> float:
    """Return `1.0` at wide `1.0x` and fade smoothly to `0.0` once zoomed (`z > 1.01`).

    Pass `z` explicitly for pure stateless calls, or omit `z` after `set_camera_zoom(z)`.
    """
    zoom = _CAM_ZOOM_VAR.get() if z is None else float(z)
    if zoom <= fade_start:
        return 1.0
    if fade_span <= 0.0:
        return 0.0
    return _clamp01(1.0 - (zoom - fade_start) / fade_span)


def minimal_header(
    title: str,
    *,
    z: float | None = None,
    y_title: float = 108.0,
    y_rule: float = 140.0,
    show_rule: bool = True,
    ink: str = "#EDEDEF",
    hairline: str = "rgba(255,255,255,0.08)",
    x: float = 140.0,
    x_end: float = 1780.0,
    size: float = 30.0,
) -> str:
    """Zoom-aware scene header + 1px hairline that fades cleanly out during close-up zooms."""
    hop = header_opacity(z)
    if hop <= 0.01:
        return ""
    tracking = -size * 0.018 if size >= 28.0 else (-size * 0.010 if size >= 22.0 else 0.0)
    ls = f' letter-spacing="{_fmt(tracking)}"' if abs(tracking) > 0.05 else ""
    op = f' opacity="{hop:.3f}"' if hop < 0.999 else ""
    out = [
        f'<text x="{_fmt(x)}" y="{_fmt(y_title)}" text-anchor="start" font-family="{_esc_attr(FONT_SANS)}" '
        f'font-size="{_fmt(size)}" font-weight="600" fill="{_esc_attr(ink)}"{op}{ls}>{escape(title)}</text>'
    ]
    if show_rule:
        out.append(
            f'<line x1="{_fmt(x)}" y1="{_fmt(y_rule)}" x2="{_fmt(x_end)}" y2="{_fmt(y_rule)}" '
            f'stroke="{_esc_attr(hairline)}" stroke-width="1" opacity="{hop:.3f}"/>'
        )
    return "\n".join(out)
