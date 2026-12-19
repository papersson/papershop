"""Human-frontier UI design tokens, Emil Kowalski motion curves, and SVG primitives for procedural scenes.

Built from Emil Kowalski's craft rules (TASTE 5.15, 5.18, 5.19, 8.7-8.13):
- Flat neutral dark architecture (#0B0B0D ground -> #131316 / #19191D / #222228 surfaces + 1px rings).
- Zero glows, zero radial blobs, zero gradients, zero pill-badge-itis, zero left-edge accent strips.
- Derived nested corner radii (`inner_rx = outer_rx - padding`).
- Sentence case, size-graded negative Geist display tracking, tabular Geist Mono numerals.
- Analytic cubic-bezier easing (`EASE_OUT_EXPO` for enters/exits, `EASE_IN_OUT_CUBIC` for moves/morphs)
  and optical-center `scale(0.965)` entrances (never `scale(0)`, zero overshoot).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from xml.sax.saxutils import escape

from . import cast, words
from .icons import (
    caution_mark as caution_mark,
    compact_db_shelf as compact_db_shelf,
    pgsql_cylinder as pgsql_cylinder,
    ram_chip_glyph as ram_chip_glyph,
    recessed_shelf as recessed_shelf,
    server_tower_glyph as server_tower_glyph,
    shield_glyph as shield_glyph,
)
from .moments import (
    CAMERA_MOVE_DUR as CAMERA_MOVE_DUR,
    CAMERA_ZOOM_MAX as CAMERA_ZOOM_MAX,
    CAMERA_ZOOM_MIN as CAMERA_ZOOM_MIN,
    SQUARE_TRACE_MAX_H as SQUARE_TRACE_MAX_H,
    SQUARE_TRACE_MAX_W as SQUARE_TRACE_MAX_W,
    TACTILE_DEFAULT_DUR as TACTILE_DEFAULT_DUR,
    TACTILE_MAX_DUR as TACTILE_MAX_DUR,
    TACTILE_MIN_DUR as TACTILE_MIN_DUR,
    camera_group_open as camera_group_open,
    camera_state as camera_state,
    damped_recoil as damped_recoil,
    ease_in_out_cubic as ease_in_out_cubic,
    ease_out_cubic as ease_out_cubic,
    ease_out_expo as ease_out_expo,
    ease_out_quint as ease_out_quint,
    header_opacity as header_opacity,
    launch_packet as launch_packet,
    lin as lin,
    linear_progress as linear_progress,
    mechanical_padlock as mechanical_padlock,
    minimal_header as minimal_header,
    morph_status_pill as morph_status_pill,
    odometer_slot as odometer_slot,
    set_camera_zoom as set_camera_zoom,
    square_trace as square_trace,
    stroke_check as stroke_check,
    stroke_cross as stroke_cross,
)
from .words import (
    CueSpan as CueSpan,
    MentionInterval as MentionInterval,
    MentionTrack as MentionTrack,
    extract_entity_mentions as extract_entity_mentions,
    find_phrase as find_phrase,
    normalize_token as normalize_token,
)

W: int = 1920
H: int = 1080

# --- Neutral Monochrome Scale (matte charcoal, zero indigo cast) ---
GROUND: str = "#0B0B0D"
SURFACE_1: str = "#131316"
SURFACE_2: str = "#19191D"
SURFACE_3: str = "#222228"

# 1px white-alpha rings & layout hairlines (dark mode collapses elevation shadows to rings)
RING_SUBTLE: str = "rgba(255,255,255,0.08)"
RING_DEFAULT: str = "rgba(255,255,255,0.12)"
RING_ACTIVE: str = "rgba(255,255,255,0.26)"
HAIRLINE: str = "rgba(255,255,255,0.07)"

# Single-spotlight quiet ground (0.16–0.20): inactive context stays legible without competing for gaze
DIM_GROUND: float = 0.18

# Typographic ink ramp
INK_PRIMARY: str = "#EDEDEF"
INK_SECONDARY: str = "#8A8F98"
INK_TERTIARY: str = "#5A5F6B"
INK_DIMMED: str = "#3C4049"

# OKLCH-calibrated semantic accents (~6:1 on #0B0B0D) and solid low-luminance surface tints
ACCENT: str = "#5E9EFF"
ACCENT_FILL: str = "#121A26"
ACCENT_RING: str = "rgba(94,158,255,0.34)"

POSITIVE: str = "#4CC38A"
POSITIVE_FILL: str = "#13231D"
POSITIVE_RING: str = "rgba(76,195,138,0.34)"

CAUTION: str = "#D9A45B"
IN_PROG: str = CAUTION
CAUTION_FILL: str = "#241E14"
CAUTION_RING: str = "rgba(217,164,91,0.34)"

WARN: str = "#E56B6F"
WARN_FILL: str = "#201315"
WARN_RING: str = "rgba(229,107,111,0.32)"

FONT_SANS: str = "Geist, sans-serif"
FONT_MONO: str = "Geist Mono, monospace"


@dataclass(frozen=True)
class Palette:
    """Resolved UI palette for a film's `cast.Look`."""
    ground: str
    surface_1: str
    surface_2: str
    surface_3: str
    ring_subtle: str
    ring_default: str
    ring_active: str
    hairline: str
    ink_primary: str
    ink_secondary: str
    ink_tertiary: str
    ink_dimmed: str
    accent: str
    accent_fill: str
    positive: str
    positive_fill: str
    caution: str
    caution_fill: str
    warn: str
    warn_fill: str


def palette_for(look: cast.Look | None = None) -> Palette:
    """Resolve UI palette from `look`, defaulting to calibrated matte neutral dark tokens."""
    if look is None or look.manner == "matte":
        return Palette(
            ground=GROUND,
            surface_1=SURFACE_1,
            surface_2=SURFACE_2,
            surface_3=SURFACE_3,
            ring_subtle=RING_SUBTLE,
            ring_default=RING_DEFAULT,
            ring_active=RING_ACTIVE,
            hairline=HAIRLINE,
            ink_primary=INK_PRIMARY,
            ink_secondary=INK_SECONDARY,
            ink_tertiary=INK_TERTIARY,
            ink_dimmed=INK_DIMMED,
            accent=ACCENT,
            accent_fill=ACCENT_FILL,
            positive=POSITIVE,
            positive_fill=POSITIVE_FILL,
            caution=CAUTION,
            caution_fill=CAUTION_FILL,
            warn=WARN,
            warn_fill=WARN_FILL,
        )
    c = look.colours
    dark_ground = cast.dark(c)
    ring_base = "255,255,255" if dark_ground else "0,0,0"
    return Palette(
        ground=c["paper"],
        surface_1=c.get("surface", SURFACE_1),
        surface_2=c.get("surface2", SURFACE_2),
        surface_3=c.get("surface3", SURFACE_3),
        ring_subtle=f"rgba({ring_base},0.08)",
        ring_default=f"rgba({ring_base},0.12)",
        ring_active=f"rgba({ring_base},0.26)",
        hairline=f"rgba({ring_base},0.07)",
        ink_primary=c["ink"],
        ink_secondary=c["muted"],
        ink_tertiary=cast._mix(c["paper"], c["ink"], 0.40),
        ink_dimmed=cast._mix(c["paper"], c["ink"], 0.24),
        accent=c["accent"],
        accent_fill=c.get("accent_fill", ACCENT_FILL),
        positive=c.get("positive", POSITIVE),
        positive_fill=c.get("positive_fill", POSITIVE_FILL),
        caution=c.get("caution", CAUTION),
        caution_fill=c.get("caution_fill", CAUTION_FILL),
        warn=c["warn"],
        warn_fill=c.get("warn_fill", WARN_FILL),
    )


def clamp01(x: float) -> float:
    return 0.0 if x <= 0.0 else (1.0 if x >= 1.0 else x)


def _cubic_bezier(x1: float, y1: float, x2: float, y2: float) -> Callable[[float], float]:
    """Exact analytic cubic-bezier(x1, y1, x2, y2) solver via Newton-Raphson."""
    def eval_curve(u: float) -> float:
        u = clamp01(u)
        if u == 0.0 or u == 1.0:
            return u
        s = u
        ax = 3.0 * x1 - 3.0 * x2 + 1.0
        bx = 3.0 * x2 - 6.0 * x1
        cx = 3.0 * x1
        for _ in range(6):
            xs = ((ax * s + bx) * s + cx) * s - u
            dx = (3.0 * ax * s + 2.0 * bx) * s + cx
            if abs(dx) < 1e-6:
                break
            s = clamp01(s - xs / dx)
        ay = 3.0 * y1 - 3.0 * y2 + 1.0
        by = 3.0 * y2 - 6.0 * y1
        cy = 3.0 * y1
        return ((ay * s + by) * s + cy) * s
    return eval_curve


EASE_OUT_EXPO: Callable[[float], float] = _cubic_bezier(0.19, 1.0, 0.22, 1.0)
EASE_IN_OUT_CUBIC: Callable[[float], float] = _cubic_bezier(0.645, 0.045, 0.355, 1.0)
EASE_DRAWER: Callable[[float], float] = _cubic_bezier(0.25, 1.0, 0.5, 1.0)


def lerp(a: float, b: float, u: float) -> float:
    return a + (b - a) * u


def prog(
    t: float,
    start: float,
    dur: float,
    fn: Callable[[float], float] = EASE_OUT_EXPO,
) -> float:
    """Normalized progress in [0, 1] over [start, start + dur] shaped by `fn`."""
    if dur <= 0.0:
        return 1.0 if t >= start else 0.0
    return fn((t - start) / dur)


def spotlight(focus: float, dim: float = DIM_GROUND) -> float:
    """Single-spotlight opacity: `1.0` when active (`focus=1`), receding cleanly to `dim` (`0.16–0.20`) when inactive."""
    return lerp(dim, 1.0, clamp01(focus))


def mention_spotlight(
    t: float,
    track: words.MentionTrack,
    entity_id: str,
    *,
    prelap: float = 0.08,
    min_hold: float = 0.60,
    dim: float = DIM_GROUND,
    fade_in: float = 0.14,
    fade_out: float = 0.22,
    dual_window: float = 1.20,
) -> float:
    """Decoupled noun-driven actor spotlight from a `words.MentionTrack`.

    - Leads spoken noun onset by `prelap` (default 80 ms, matching saccadic latency).
    - Holds each mention at least `min_hold` (default 0.60 s) and merges closely spaced
      re-mentions to prevent mickey-mousing / strobing.
    - When another registered entity is spoken within `<= dual_window` (1.20 s) in the same
      sentence (e.g. `"Worker B blocks behind Worker A"`), keeps both lit cleanly across the
      shared causal clause without spoiling the second entity early.
    - Outside dual-mention clauses, releases cleanly before the next entity's `+150 ms` check.
    """
    mine = track.for_entity(entity_id)
    if not mine:
        return dim

    raw_spans: list[tuple[float, float]] = []
    for m in mine:
        a = max(0.0, m.start - prelap)
        b = max(m.end, m.start + min_hold)
        for other in track.intervals:
            if other.entity_id == entity_id:
                continue
            dt = other.start - m.start
            if other.sentence_idx == m.sentence_idx and 0.0 <= dt <= dual_window:
                # Dual-mention causal clause: hold first entity through the second entity's hold.
                b = max(b, other.end, other.start + min_hold)
            elif dt > dual_window:
                # Next distinct entity outside dual clause: release before its pre-lap handoff.
                b = min(b, max(a + 0.05, other.start - prelap))
                break
        raw_spans.append((a, b))

    # Merge overlapping or closely adjacent spans (anti-mickey-mousing hysteresis).
    raw_spans.sort()
    merged: list[tuple[float, float]] = []
    for a, b in raw_spans:
        if merged and a <= merged[-1][1] + fade_out:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))

    focus = 0.0
    for a, b in merged:
        focus = max(focus, window_focus(t, a, b, fade_in=fade_in, fade_out=fade_out))
    return spotlight(focus, dim=dim)


def window_focus(
    t: float,
    on_t: float,
    off_t: float,
    fade_in: float = 0.28,
    fade_out: float = 0.32,
) -> float:
    """Smooth 0..1 focal weight over [on_t, off_t] using ease-out for both enter and exit."""
    if t < on_t:
        return 0.0
    a = prog(t, on_t, fade_in, EASE_OUT_EXPO)
    if t < off_t:
        return a
    return a * (1.0 - prog(t, off_t, fade_out, EASE_OUT_EXPO))


def fmt(v: float) -> str:
    return f"{v:.2f}"


def scale_around(cx: float, cy: float, s: float, dy: float = 0.0) -> str:
    """Scale around an element's optical center (cx, cy) plus an optional vertical shift `dy`."""
    if abs(s - 1.0) < 0.0005 and abs(dy) < 0.05:
        return ""
    tx = cx * (1.0 - s)
    ty = cy * (1.0 - s) + dy
    return f' transform="translate({fmt(tx)},{fmt(ty)}) scale({s:.4f})"'


def surface_box(
    x: float,
    y: float,
    w: float,
    h: float,
    rx: float = 12.0,
    fill: str = SURFACE_1,
    ring: str = RING_SUBTLE,
    stroke_width: float = 1.0,
    dashed: str = "",
) -> str:
    """Flat neutral dark surface with a single 1px ring (zero shadows, zero glows)."""
    dash = f' stroke-dasharray="{dashed}"' if dashed else ""
    return (
        f'<rect x="{fmt(x)}" y="{fmt(y)}" width="{fmt(w)}" height="{fmt(h)}" rx="{fmt(rx)}" '
        f'fill="{fill}" stroke="{ring}" stroke-width="{fmt(stroke_width)}"{dash}/>'
    )


def text_el(
    x: float,
    y: float,
    content: str,
    size: float,
    color: str = INK_PRIMARY,
    weight: int = 500,
    mono: bool = False,
    anchor: str = "start",
    opacity: float = 1.0,
    tracking: float | None = None,
) -> str:
    """SVG `<text>` with automatic size-graded negative tracking for Geist sans display sizes."""
    ff = FONT_MONO if mono else FONT_SANS
    if tracking is None and not mono:
        if size >= 44.0:
            tracking = -size * 0.028
        elif size >= 28.0:
            tracking = -size * 0.018
        elif size >= 22.0:
            tracking = -size * 0.010
        else:
            tracking = 0.0
    op = f' opacity="{opacity:.3f}"' if opacity < 0.999 else ""
    ls = f' letter-spacing="{fmt(tracking)}"' if tracking is not None and abs(tracking) > 0.05 else ""
    return (
        f'<text x="{fmt(x)}" y="{fmt(y)}" text-anchor="{anchor}" font-family="{ff}" '
        f'font-size="{fmt(size)}" font-weight="{weight}" fill="{color}"{op}{ls}>{escape(content)}</text>'
    )


def status_dot(
    cx: float,
    cy: float,
    color: str,
    r: float = 4.5,
    hollow: bool = False,
    ground: str = GROUND,
) -> str:
    """Minimal 4.5px geometric status indicator (replaces rounded pill capsules)."""
    if hollow:
        return f'<circle cx="{fmt(cx)}" cy="{fmt(cy)}" r="{fmt(r)}" fill="{ground}" stroke="{color}" stroke-width="2.0"/>'
    return f'<circle cx="{fmt(cx)}" cy="{fmt(cy)}" r="{fmt(r)}" fill="{color}"/>'


def arrow_h(
    x1: float,
    y: float,
    x2: float,
    color: str,
    p: float,
    width: float = 1.6,
) -> str:
    """Hairline horizontal connector arrow drawing smoothly from `x1` toward `x2`."""
    p = clamp01(p)
    if p <= 0.001:
        return ""
    cur_x = lerp(x1, x2, p)
    direction = 1.0 if x2 >= x1 else -1.0
    parts = [
        f'<line x1="{fmt(x1)}" y1="{fmt(y)}" x2="{fmt(cur_x)}" y2="{fmt(y)}" '
        f'stroke="{color}" stroke-width="{fmt(width)}" stroke-linecap="round"/>'
    ]
    if p > 0.78:
        ah = clamp01((p - 0.78) / 0.22)
        back = cur_x - direction * 8.5
        parts.append(
            f'<path d="M {fmt(back)} {fmt(y - 5.0)} L {fmt(cur_x)} {fmt(y)} L {fmt(back)} {fmt(y + 5.0)}" '
            f'fill="none" stroke="{color}" stroke-width="{fmt(width)}" stroke-linecap="round" '
            f'stroke-linejoin="round" opacity="{ah:.3f}"/>'
        )
    return "\n".join(parts)


def axis_wall(
    x: float,
    y1: float,
    y2: float,
    color: str = ACCENT,
    p: float = 1.0,
    width: float = 1.5,
    tick: float = 5.0,
) -> str:
    """Signature architectural 1.5px vertical axis line with crisp top/bottom end ticks."""
    p = clamp01(p)
    if p <= 0.001:
        return ""
    cur_y = lerp(y1, y2, p)
    lines = [
        f'<line x1="{fmt(x)}" y1="{fmt(y1)}" x2="{fmt(x)}" y2="{fmt(cur_y)}" '
        f'stroke="{color}" stroke-width="{fmt(width)}"/>',
        f'<line x1="{fmt(x - tick)}" y1="{fmt(y1)}" x2="{fmt(x + tick)}" y2="{fmt(y1)}" '
        f'stroke="{color}" stroke-width="{fmt(width)}"/>',
    ]
    if p > 0.85:
        lines.append(
            f'<line x1="{fmt(x - tick)}" y1="{fmt(cur_y)}" x2="{fmt(x + tick)}" y2="{fmt(cur_y)}" '
            f'stroke="{color}" stroke-width="{fmt(width)}"/>'
        )
    return "\n".join(lines)


def check_mark(
    cx: float,
    cy: float,
    color: str = POSITIVE,
    size: float = 14.0,
    width: float = 2.2,
    opacity: float = 1.0,
) -> str:
    """Vector `<path>` checkmark centered at `(cx, cy)` (avoids tofu glyphs in mono fonts under resvg)."""
    s = size * 0.5
    x0, y0 = cx - s * 0.85, cy + s * 0.05
    x1, y1 = cx - s * 0.18, cy + s * 0.72
    x2, y2 = cx + s * 0.92, cy - s * 0.65
    op = f' opacity="{opacity:.3f}"' if opacity < 0.999 else ""
    return (
        f'<path d="M {fmt(x0)} {fmt(y0)} L {fmt(x1)} {fmt(y1)} L {fmt(x2)} {fmt(y2)}" '
        f'fill="none" stroke="{color}" stroke-width="{fmt(width)}" '
        f'stroke-linecap="round" stroke-linejoin="round"{op}/>'
    )


def cross_mark(
    cx: float,
    cy: float,
    color: str = WARN,
    size: float = 12.0,
    width: float = 2.2,
    opacity: float = 1.0,
) -> str:
    """Vector `<path>` cross mark centered at `(cx, cy)`."""
    r = size * 0.42
    op = f' opacity="{opacity:.3f}"' if opacity < 0.999 else ""
    return (
        f'<path d="M {fmt(cx - r)} {fmt(cy - r)} L {fmt(cx + r)} {fmt(cy + r)} '
        f'M {fmt(cx + r)} {fmt(cy - r)} L {fmt(cx - r)} {fmt(cy + r)}" '
        f'fill="none" stroke="{color}" stroke-width="{fmt(width)}" '
        f'stroke-linecap="round"{op}/>'
    )


def label_knockout(
    x: float,
    y: float,
    w: float,
    h: float,
    ground: str = GROUND,
    rx: float = 4.0,
    opacity: float = 1.0,
) -> str:
    """Opaque matte backdrop behind labels crossing axes or walls so lines never strike through text."""
    op = f' opacity="{opacity:.3f}"' if opacity < 0.999 else ""
    return (
        f'<rect x="{fmt(x)}" y="{fmt(y)}" width="{fmt(w)}" height="{fmt(h)}" rx="{fmt(rx)}" '
        f'fill="{ground}"{op}/>'
    )


def clip_rect(
    clip_id: str,
    x: float,
    y: float,
    w: float,
    h: float,
    rx: float = 0.0,
) -> str:
    """Emit a `<defs><clipPath>` rectangle for crisp physical wipes and scanline curtains."""
    cid = escape(clip_id, {'"': "&quot;"})
    rx_attr = f' rx="{fmt(rx)}"' if rx > 0.0 else ""
    return (
        f'<defs><clipPath id="{cid}">'
        f'<rect x="{fmt(x)}" y="{fmt(y)}" width="{fmt(max(0.0, w))}" height="{fmt(max(0.0, h))}"{rx_attr}/>'
        "</clipPath></defs>"
    )


def wipe_group(
    clip_id: str,
    body: str,
    x: float,
    y: float,
    w: float,
    h: float,
    p: float = 1.0,
    direction: str = "ltr",
    rx: float = 0.0,
) -> str:
    """Wrap `body` in a physical `<clipPath>` reveal or curtain wipe (`ltr`, `rtl`, `ttb`, `btt`)."""
    u = clamp01(p)
    if u <= 0.001 or w <= 0.0 or h <= 0.0:
        return ""
    cx, cy, cw, ch = x, y, w, h
    if direction == "ltr":
        cw = w * u
    elif direction == "rtl":
        cw = w * u
        cx = x + w - cw
    elif direction == "ttb":
        ch = h * u
    elif direction == "btt":
        ch = h * u
        cy = y + h - ch
    else:
        raise ValueError(f"wipe_group direction must be ltr, rtl, ttb, or btt; got {direction!r}")
    cid = escape(clip_id, {'"': "&quot;"})
    return f'{clip_rect(clip_id, cx, cy, cw, ch, rx=rx)}\n<g clip-path="url(#{cid})">\n{body}\n</g>'


def rolling_number(
    start: float,
    end: float,
    p: float,
    prefix: str = "",
    suffix: str = "",
    decimals: int = 0,
    commas: bool = True,
) -> str:
    """Format an interpolated numeric readout cleanly for 60 fps `tabular-nums` rolling counters."""
    val = lerp(start, end, clamp01(p))
    if decimals <= 0:
        iv = round(val)
        body = f"{iv:,}" if commas else str(iv)
    else:
        body = f"{val:,.{decimals}f}" if commas else f"{val:.{decimals}f}"
    return f"{prefix}{body}{suffix}"


def svg_doc(body: str, ground: str = GROUND) -> str:
    """Wrap SVG body markup in a canonical 1920x1080 `<svg>` root over `ground`."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">\n'
        f'<rect width="{W}" height="{H}" fill="{ground}"/>\n'
        f"{body}\n"
        "</svg>"
    )
