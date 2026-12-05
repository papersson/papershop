"""Frames: a timeline to pixels to a chapter's video, on every core, with no browser.

A chapter is cut only at sentence start frames (plus chapter lead-in and alignment tail) and every
two seconds (60 frames) counted from each sentence's start. Each piece is keyed on its frames' SVGs
(with fonts, tool identities, and encoder flags) and stored as a closed-GOP H.264 elementary stream
(`.h264`). Cache misses run in parallel through `film-raster` (resvg, fonts in memory) into x264
closed-GOP `.h264`, and the chapter's pieces concatenate as raw bytes and mux once with stream copy.
The measurements behind every choice: ~/drafts/studio-rewrite/spikes/raster.md.
"""
from __future__ import annotations

import contextvars
import dataclasses
import hashlib
import json
import math
import multiprocessing as mp
import os
import shutil
import stat
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from multiprocessing.connection import wait
from pathlib import Path

import numpy as np

from .. import cast, screens
from . import stage
from .stage import FPS, HEIGHT, WIDTH, Timeline

FONTS = screens.FONTS  # Geist and Geist Mono, 400 500 600 and 400 500: what a screen's text is measured by
# A segment's one raster thread is its bottleneck, so more, shorter segments than the spike's 20 x 90
# frames: on z840's 40 threads, 30 at a time of 60 frames made a minute in 2.8-3.0 s against 3.2-3.3 s
# (five minutes at once: 12.2-13.6 s either way, the machine is full). A keyframe every 2 s: +4 % bytes.
SEGMENT = 60
WORKERS = max(1, (os.cpu_count() or 4) * 3 // 4)
SR = 24000  # the voice's sample rate; chapter audio is encoded at it
AAC = 1024  # samples in an AAC packet, and the encoder's priming at the start of every file
SAMPLES_PER_FRAME = SR // FPS
ALIGN = AAC // math.gcd(AAC, SAMPLES_PER_FRAME)  # 32 frames: the shortest chapter whose audio fills whole packets
KEY_SAMPLES = int(0.08 * SR)  # length of one key click in sound.py (80 ms)

FFMPEG = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
RAW = ["-f", "rawvideo", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS)]
# ultrafast: the fastest preset and, at crf 20, the most faithful to the frames (spike: 63 dB PSNR). The
# colour tags go to x264 itself: ffmpeg 8's -color_primaries and -color_trc do not reach a raw input's stream.
X264 = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-threads", "2",
        "-x264-params", "open-gop=0:colorprim=bt709:transfer=bt709:colormatrix=bt709:range=tv"]
TOOL_NAMES = ("ffmpeg", "film-raster", "ffprobe")


@dataclass(frozen=True)
class Tool:
    """One resolved external binary: its absolute path, cheap stable identity, and pinned stat."""
    name: str
    path: str | None
    identity: str
    stat: tuple[int, int, int, int] | None = None


class ToolChangedError(RuntimeError):
    """A pinned external tool binary changed on disk while a build was in progress."""


_PINNED_TOOLS: contextvars.ContextVar[dict[str, Tool] | None] = contextvars.ContextVar("pinned_tools", default=None)
_TOOL_HASHES: dict[tuple[str, int, int, int, int], str] = {}


def _stat_sig(path: str | Path) -> tuple[int, int, int, int]:
    st = os.stat(path)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def _resolve_tool(name: str) -> Tool:
    """Resolve `name` honouring PATH order to an absolute path and cheap stable identity.
    Never invokes the binary; caches non-Nix digests by (path, dev, ino, size, mtime_ns)."""
    found = shutil.which(name)
    if not found:
        return Tool(name, None, f"missing:{name}")
    resolved = Path(found).resolve()
    path = str(resolved)
    st = resolved.stat()
    stat_sig = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    if path.startswith("/nix/store/"):
        return Tool(name, path, path, stat_sig)
    sig = (path, *stat_sig)
    digest = _TOOL_HASHES.get(sig)
    if digest is None:
        digest = hashlib.sha256(resolved.read_bytes()).hexdigest()[:32]
        _TOOL_HASHES[sig] = digest
    return Tool(name, path, digest, stat_sig)


def resolve_tools(names: tuple[str, ...] = TOOL_NAMES) -> dict[str, Tool]:
    """Resolve all external tools once for a build."""
    return {name: _resolve_tool(name) for name in names}


def verify_pinned_tools() -> None:
    """Compare each pinned tool's current stat (dev, inode, size, mtime_ns) against what was pinned;
    on any difference, fail with a single clear line so nothing further is published."""
    pinned = _PINNED_TOOLS.get()
    if not pinned:
        return
    for tool in pinned.values():
        if tool.path is None or tool.stat is None:
            continue
        try:
            now = _stat_sig(tool.path)
        except OSError:
            raise ToolChangedError(
                f"tool {tool.name} at {tool.path} disappeared during the build; rerun to build cleanly"
            ) from None
        if now != tool.stat:
            raise ToolChangedError(
                f"tool {tool.name} at {tool.path} changed during the build; rerun to build cleanly"
            )


@contextmanager
def pin_tools(tools: dict[str, Tool] | None = None):
    """Pin resolved external tool paths and identities for the duration of one build."""
    token = _PINNED_TOOLS.set(resolve_tools() if tools is None else dict(tools))
    try:
        yield _PINNED_TOOLS.get()
        verify_pinned_tools()
    finally:
        _PINNED_TOOLS.reset(token)


def clear_tool_cache() -> None:
    _TOOL_HASHES.clear()


def _tool(name: str) -> Tool:
    pinned = _PINNED_TOOLS.get()
    if pinned is not None and name in pinned:
        return pinned[name]
    return _resolve_tool(name)


def tool_path(name: str) -> str:
    """Absolute path of `name` (pinned for the active build), falling back to `name` if missing."""
    return _tool(name).path or name


def tool_id(name: str) -> str:
    """Stable identity of `name` (pinned for the active build), using the same resolved path as execution."""
    return _tool(name).identity


def _ffmpeg_cmd(ffmpeg_bin: str | None = None) -> list[str]:
    return [ffmpeg_bin or tool_path("ffmpeg"), "-v", "error", "-nostdin", "-y"]


def frame_count(timeline: Timeline) -> int:
    return round(timeline.seconds * FPS)


def piece_env_key(code_digest: str, fonts_digest: str) -> str:
    """Environment digest for cached video pieces: frames/raster code, font bytes, film-raster and
    ffmpeg identities, and x264/rawvideo flags — never position or start time in the chapter."""
    payload = [
        code_digest,
        fonts_digest,
        tool_id("film-raster"),
        tool_id("ffmpeg"),
        X264,
        RAW,
        FPS,
        WIDTH,
        HEIGHT,
    ]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()[:32]


def sentence_env_key(frames_code_digest: str, fonts_digest: str) -> str:
    """Environment digest for sentence-level SVG-skip caching: includes ALL frames/staging/drawing
    code (`folder.FRAMES_CODE`) plus everything in `piece_env_key`."""
    return piece_env_key(frames_code_digest, fonts_digest)


def _piece_key(env_key: str, svgs: list[str]) -> str:
    """Content key for one video piece from its environment key and length-prefixed frame SVGs."""
    h = hashlib.sha256()
    h.update(env_key.encode() + b"\0")
    for svg in svgs:
        b = svg.encode()
        h.update(len(b).to_bytes(4, "little"))
        h.update(b)
    return h.hexdigest()[:32]


def _qtime(dt: float):
    """Quantize a relative time offset (seconds) to 10 ps (1e-11 s) so IEEE-754 shift noise
    (~1e-13 s) never causes spurious cache misses while staying 100x finer than stage.EPS (1e-9 s)."""
    if math.isinf(dt):
        return "inf" if dt > 0 else "-inf"
    return round(dt * 100_000_000_000)


def _drawing_digest_for_key(d: cast.Drawing) -> str:
    """Canonical digest of a Drawing (preserving dict order, including screen window geometry,
    poses, parts, pivots, nesting, label, manner, and box)."""
    if d.screen is None:
        screen_val = None
    elif dataclasses.is_dataclass(d.screen):
        screen_val = dataclasses.asdict(d.screen)
    else:
        screen_val = repr(d.screen)
    payload = {
        "member": d.member,
        "box": list(d.box),
        "parts": list(d.parts.items()),
        "pivots": [[k, list(v)] for k, v in d.pivots.items()],
        "nesting": list(d.nesting.items()),
        "poses": [
            [pose, [[part, list(dataclasses.astuple(sh))] for part, sh in m.items()]]
            for pose, m in d.poses.items()
        ],
        "label": list(d.label) if d.label is not None else None,
        "screen": screen_val,
        "manner": d.manner,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:32]


def _sentence_spans(timeline: Timeline) -> list[tuple[int | None, list[tuple[int, int]]]]:
    """Group `piece_ranges(timeline)` by logical span: lead-in (`None`), each sentence (`0..S-1`),
    and the ALIGN padding tail (`None`). Concatenating all piece lists matches `piece_ranges`."""
    n = frame_count(timeline)
    if n < 1:
        raise ValueError(f"a chapter of {timeline.seconds} s has no frames")
    if not timeline.sentences:
        return [(None, [(lo, min(lo + SEGMENT, n)) for lo in range(0, n, SEGMENT)])]

    def cut(a: int, b: int) -> list[tuple[int, int]]:
        return [(lo, min(lo + SEGMENT, b)) for lo in range(a, b, SEGMENT)] if b > a else []

    starts = [max(0, min(n, round(a * FPS))) for a, _ in timeline.sentences]
    spans: list[tuple[int | None, list[tuple[int, int]]]] = []
    lead = cut(0, starts[0])
    if lead:
        spans.append((None, lead))
    for k in range(len(starts) - 1):
        pcs = cut(starts[k], starts[k + 1])
        if pcs:
            spans.append((k, pcs))
    last_start = starts[-1]
    hold_end = max(last_start, min(n, math.ceil((timeline.sentences[-1][1] + stage.HOLD) * FPS - stage.EPS)))
    last_pcs = cut(last_start, hold_end)
    if last_pcs:
        spans.append((len(starts) - 1, last_pcs))
    if hold_end < n:
        tail_pcs = [(hold_end, n)] if (n - hold_end) <= SEGMENT else cut(hold_end, n)
        spans.append((None, tail_pcs))
    return spans


def _light_state(light_events: tuple[tuple[float, float], ...], lo_t: float, hi_t: float, t_ref: float, eps: float):
    """Exact projection of an actor's light track over [lo_t, hi_t], or None if unsorted."""
    for idx in range(1, len(light_events)):
        if light_events[idx][0] < light_events[idx - 1][0]:
            return None
    settled = 1.0
    active = []
    for at, to in light_events:
        if at <= lo_t - eps:
            settled = to
        elif at <= hi_t + stage.FOCUS + eps:
            active.append([_qtime(at - t_ref), to])
    return [settled, active]


def sentence_key(
    timeline: Timeline,
    drawings: dict[str, cast.Drawing],
    span_pieces: list[tuple[int, int]],
    sent_env: str,
    *,
    spoken_digest=None,
    drawing_digests: dict[str, str] | None = None,
) -> str | None:
    """Sound position-independent key for a contiguous span of pieces `[lo, hi)` relative to `lo`.

    Hashes every input `stage.frame` (and `figure.framed` / `figure.draw`) reads over `[lo, hi)`:
    all fields of `look`, drawings (preserving dict order and screen geometry), exact camera state
    and moves, every active actor's state in force at `lo` and transitions during `[lo, hi)`
    (enter, leave, away, moves, poses, pieces, points, part words, label words/line, underlines,
    values, light, fills, marks, typed code), active links and docked-host lights, figure/card
    overlays and figure tracks, piece lengths, environment key (all `FRAMES_CODE`, fonts, tool
    identities, x264 flags), and optional spoken timing digest. Returns None on hold-boundary
    spans or unsorted tracks (falls back to direct SVG hashing)."""
    lo, hi = span_pieces[0][0], span_pieces[-1][1]
    t_ref = lo / FPS
    lo_t, hi_t = t_ref, (hi - 1) / FPS
    eps = stage.EPS
    margin = 1e-6

    look = timeline.look
    if len(dataclasses.fields(look)) != 11:
        return None

    # 1. Figure / card overlays and figure tracks (if figure.Timeline)
    overlays_all = getattr(timeline, "overlays", ())
    overlays_s = []
    fig_state = []
    fully_veiled = False
    if overlays_all:
        shown_figs: set[str] = set()
        for o in overlays_all:
            if o.hold - eps <= hi_t and lo_t < o.t0 - eps:
                # Stage hold freezes frames at round(o.hold * FPS); fall back to direct SVG hashing.
                return None
            if o.t0 <= lo_t - margin and o.t1 + o.fade_out + stage.EXIT >= hi_t + margin:
                fully_veiled = True
            if o.t0 - stage.EXIT - eps <= hi_t and o.t1 + o.fade_out + stage.EXIT + stage.BREATH + eps >= lo_t:
                t0_tok = (
                    "IN"
                    if o.t0 <= lo_t - margin and o.t0 + max(o.fade_in, 0.0) <= lo_t - margin
                    else _qtime(o.t0 - t_ref)
                )
                t1_tok = "OUT" if o.t1 >= hi_t + margin else _qtime(o.t1 - t_ref)
                overlays_s.append([
                    o.kind,
                    o.what,
                    t0_tok,
                    t1_tok,
                    None if t0_tok == "IN" else o.fade_in,
                    None if t1_tok == "OUT" else o.fade_out,
                ])
                if o.kind == "figure" and o.t0 - eps <= hi_t and o.t1 + o.fade_out + eps >= lo_t:
                    shown_figs.add(o.what)
        if shown_figs:
            figs_map = dict(getattr(timeline, "figures", ()))
            trs_map = dict(getattr(timeline, "tracks_of", ()))
            for fid in sorted(shown_figs):
                fig = figs_map.get(fid)
                tr = trs_map.get(fid)
                if fig is None or tr is None:
                    return None
                tracks_s = []
                at_at_lo: list[tuple[float, str]] = []
                for (prop, part), es in sorted(tr.tracks.items()):
                    for idx in range(1, len(es)):
                        if es[idx][0] < es[idx - 1][0]:
                            return None
                    e_lo = None
                    future_es = []
                    for t0, t1, frm, to in es:
                        if t0 <= lo_t + eps:
                            e_lo = (t0, t1, frm, to)
                        elif t0 <= hi_t + eps:
                            future_es.append([_qtime(t0 - t_ref), _qtime(t1 - t_ref), frm, to])
                    if e_lo is None:
                        settled_e = None
                    elif e_lo[1] <= lo_t - margin:
                        settled_e = ["S", e_lo[3]]
                    else:
                        settled_e = ["A", _qtime(e_lo[0] - t_ref), _qtime(e_lo[1] - t_ref), e_lo[2], e_lo[3]]
                    if prop == "at" and e_lo is not None:
                        at_at_lo.append((e_lo[0], part))
                    tracks_s.append([prop, part, settled_e, future_es])
                at_order = [p for _, p in sorted(at_at_lo)]
                looks_s = [
                    [
                        "S" if t0 + stage.FOCUS <= lo_t - margin else _qtime(t0 - t_ref),
                        "L" if t1 - stage.FOCUS >= hi_t + margin else _qtime(t1 - t_ref),
                        list(parts),
                    ]
                    for t0, t1, parts in tr.looks
                    if t1 >= lo_t - eps and t0 <= hi_t + eps
                ]
                fig_state.append([fid, fig.source, sorted(tr.written), tracks_s, at_order, looks_s])

    # 2. Camera and stage actors (skipped when an opaque overlay veil hides the stage completely)
    cam_state: list = []
    actors_state: list = []
    host_lights: list = []
    if not fully_veiled:
        for idx in range(1, len(timeline.camera)):
            if timeline.camera[idx][0] < timeline.camera[idx - 1][0]:
                return None
        at = (stage.WIDTH / 2, stage.HEIGHT / 2, 1.0)
        frm = None
        to = None
        start = 0.0
        cam_future = []
        for w, aim in timeline.camera:
            if w <= lo_t + eps:
                if to is not None:
                    at = stage._toward(frm, to, stage.ease((w - start) / stage.CAMERA))
                if len(at) == len(aim):
                    frm = at
                elif len(aim) == 2:
                    frm = aim
                else:
                    frm = (stage.WIDTH / 2, stage.HEIGHT / 2, 1.0)
                to, start = aim, w
            elif w <= hi_t + eps:
                cam_future.append([_qtime(w - t_ref), aim])
        if to is None:
            cam_init = ["S", at]
        elif lo_t - start >= stage.CAMERA + margin:
            cam_init = ["S", to]
        else:
            cam_init = ["M", frm, to, _qtime(start - t_ref)]
        cam_state = [cam_init, cam_future]

        dd = (
            drawing_digests
            if drawing_digests is not None
            else {k: _drawing_digest_for_key(v) for k, v in drawings.items()}
        )
        byid = {a.id: a for a in timeline.tracks}
        active_non_link: set[str] = set()
        for a in timeline.tracks:
            if a.kind != "link" and a.enter <= hi_t + eps and a.leave >= lo_t - eps:
                active_non_link.add(a.id)

        extra_hosts: set[str] = set()
        for a in timeline.tracks:
            if a.id not in active_non_link:
                continue
            last_dock = ""
            for m in a.moves:
                if m.t0 <= lo_t + eps:
                    last_dock = m.dock
                elif m.t0 <= hi_t + eps:
                    if m.dock:
                        h = m.dock.split(".")[0]
                        if h in byid and h not in active_non_link:
                            extra_hosts.add(h)
            if last_dock:
                h = last_dock.split(".")[0]
                if h in byid and h not in active_non_link:
                    extra_hosts.add(h)

        for hid in sorted(extra_hosts):
            ls = _light_state(byid[hid].light, lo_t, hi_t, t_ref, eps)
            if ls is None:
                return None
            host_lights.append([hid, ls])

        for a in timeline.tracks:
            if a.kind == "link":
                if not (a.ends and a.ends[0] in active_non_link and a.ends[1] in active_non_link):
                    continue
            elif a.id not in active_non_link:
                continue

            d = drawings.get(a.member) if a.kind == "drawing" else None
            if a.kind == "link":
                if a.enter + stage.LINK <= lo_t - margin:
                    enter_s = "S"
                elif a.enter >= hi_t + margin:
                    enter_s = "N"
                else:
                    enter_s = _qtime(a.enter - t_ref)
            else:
                enter_s = "S" if a.enter + stage.ENTER <= lo_t - margin else _qtime(a.enter - t_ref)

            if a.leave - stage.EXIT >= hi_t + margin:
                leave_s = "L"
            elif a.leave <= lo_t - margin:
                leave_s = "G"
            else:
                leave_s = _qtime(a.leave - t_ref)

            away_s = []
            for t0, t1 in a.away:
                if t1 <= lo_t - margin or t0 >= hi_t + margin:
                    continue
                if t0 + stage.EXIT <= lo_t - margin and t1 - stage.ENTER >= hi_t + margin:
                    away_s.append("C")
                else:
                    away_s.append([_qtime(t0 - t_ref), _qtime(t1 - t_ref)])

            # Moves: exact settled destination + active/future moves (with resolved overlap starts)
            for idx in range(1, len(a.moves)):
                if a.moves[idx].t0 < a.moves[idx - 1].t0:
                    return None
            settled_move = None
            moves_s = []
            for idx, m in enumerate(a.moves):
                if m.t0 > hi_t + eps:
                    break
                if m.t1 <= lo_t - margin and not moves_s:
                    settled_move = [list(m.b), m.dock]
                else:
                    eff_a = m.a
                    if idx and a.moves[idx - 1].t1 > m.t0:
                        px, py, pw, ph = stage.place(dataclasses.replace(a, moves=a.moves[:idx]), m.t0)
                        eff_a = (px + pw / 2, py + ph / 2, pw)
                    moves_s.append([
                        _qtime(m.t0 - t_ref),
                        _qtime(m.t1 - t_ref),
                        list(eff_a),
                        list(m.b),
                        m.dock,
                    ])

            # Poses: exact stage.shifts state at lo_t + transitions in (lo_t, hi_t]
            pose_init = None
            poses_future = []
            if a.poses:
                p_frm, p_to = a.poses[0][1], a.poses[0][2]
                p_start = None
                for start_p, pf, pt in a.poses:
                    if start_p > hi_t + eps:
                        break
                    if start_p <= lo_t + eps:
                        p_frm, p_to, p_start = pf, pt, start_p
                    else:
                        poses_future.append([_qtime(start_p - t_ref), pf, pt])
                if p_start is None or p_start + stage.POSE <= lo_t - margin:
                    pose_init = ["S", p_to]
                else:
                    pose_init = ["M", _qtime(p_start - t_ref), p_frm, p_to]

            # Piece reveals (_pieces)
            pieces_s = []
            if d is not None:
                for p, s in sorted(stage._pieces(a, d).items()):
                    after = next((start_p for start_p, _, _ in a.poses if start_p > s), math.inf)
                    if after <= lo_t - margin:
                        continue
                    if s + stage.FADE <= lo_t - margin:
                        s_val = "S"
                    elif s >= hi_t + margin:
                        s_val = "N"
                    else:
                        s_val = _qtime(s - t_ref)
                    a_val = "L" if after >= hi_t + margin else _qtime(after - t_ref)
                    pieces_s.append([p, s_val, a_val])

            # Points: active windows (for point ring/highlight), _drawn, _part_words, _label_line
            active_win_points = []
            for s, e, p, _ in a.points:
                if e + stage.FADE > lo_t - eps and s - stage.FADE < hi_t + eps:
                    s_tok = "S" if s + stage.FADE <= lo_t - margin else _qtime(s - t_ref)
                    e_tok = "L" if e - stage.FADE >= hi_t + margin else _qtime(e - t_ref)
                    active_win_points.append([s_tok, e_tok, p])

            drawn_settled = sorted({p for s, _, p, _ in a.points if s + stage.UNDERLINE <= lo_t - margin})
            drawn_active = [
                [_qtime(s - t_ref), p]
                for s, _, p, _ in a.points
                if s + stage.UNDERLINE > lo_t - margin and s <= hi_t + eps
            ]

            pw_pre: dict[str, str] = {}
            pw_post: list = []
            if d is not None:
                split = len(a.points)
                for idx, (s, _, p, v) in enumerate(a.points):
                    if v and not stage._in_label(d, p) and s > lo_t - stage.FADE - margin:
                        split = idx
                        break
                for s, _, p, v in a.points[:split]:
                    if v and not stage._in_label(d, p):
                        pw_pre[p] = v
                for s, _, p, v in a.points[split:]:
                    if v and not stage._in_label(d, p) and s < hi_t + stage.FADE + eps:
                        s_tok = "S" if s <= lo_t - stage.FADE - margin else _qtime(s - t_ref)
                        pw_post.append([s_tok, p, v])

            ll_state = None
            if d is not None and d.label:
                idx_lo = None
                for idx, (s, _, p, _) in enumerate(a.points):
                    if stage._in_label(d, p) and s <= lo_t - eps:
                        idx_lo = idx
                ll_init = [a.points[idx_lo][2], a.points[idx_lo][3]] if idx_lo is not None else None
                start_idx = idx_lo + 1 if idx_lo is not None else 0
                ll_after = [
                    [_qtime(s - t_ref), p, v]
                    for s, _, p, v in a.points[start_idx:]
                    if stage._in_label(d, p) and s <= hi_t + eps
                ]
                ll_state = [ll_init, ll_after]

            # Label words (_label_words)
            label_state = None
            if d is not None and d.label:
                merged = sorted(
                    [(s, v) for s, _, v in a.values]
                    + [(s, v) for s, _, p, v in a.points if v and stage._in_label(d, p)]
                )
                s_lw, v_lw = 0.0, ""
                lw_after = []
                for s1, v1 in merged:
                    if s1 <= lo_t - eps:
                        if not set(v1.split()) <= set(v_lw.split()):
                            s_lw, v_lw = s1, v1
                    elif s1 <= hi_t + eps:
                        lw_after.append([_qtime(s1 - t_ref), v1])
                s_lw_tok = "S" if s_lw + stage.FADE <= lo_t - margin else _qtime(s_lw - t_ref)
                label_state = [[v_lw, s_lw_tok], lw_after]

            # Unlabelled values
            unlabelled_values = []
            if d is None or not d.label:
                for s, e, text in a.values:
                    if e + stage.FADE > lo_t - eps and s - stage.FADE < hi_t + eps:
                        s_tok = "S" if s + stage.FADE <= lo_t - margin else _qtime(s - t_ref)
                        e_tok = "L" if e - stage.FADE >= hi_t + margin else _qtime(e - t_ref)
                        unlabelled_values.append([s_tok, e_tok, text])

            # Light
            light_s = _light_state(a.light, lo_t, hi_t, t_ref, eps)
            if light_s is None:
                return None

            # Fills (screen): maximal settled prefix + remaining active in order
            fills_pre: dict[str, str] = {}
            fills_post: list = []
            if d is not None and d.screen is not None:
                fsplit = len(a.fills)
                for idx, (s, _, _) in enumerate(a.fills):
                    if s + stage.TYPE_FIELD > lo_t - margin:
                        fsplit = idx
                        break
                for _, part, text in a.fills[:fsplit]:
                    fills_pre[part] = text
                for s, part, text in a.fills[fsplit:]:
                    if s <= hi_t + eps:
                        s_tok = "S" if s + stage.TYPE_FIELD <= lo_t - margin else _qtime(s - t_ref)
                        fills_post.append([s_tok, part, text])

            # Marks (code): exact suffix from last mark with m[0] <= lo_t - eps
            marks_s = []
            if a.marks:
                m_lo = None
                for idx, m in enumerate(a.marks):
                    if m[0] <= lo_t - eps:
                        m_lo = idx
                m_start = m_lo if m_lo is not None else 0
                mark_fade = max(stage.FADE, stage.UNDERLINE)
                for m in a.marks[m_start:]:
                    if m[0] > hi_t + eps:
                        continue
                    s_tok = "S" if m[0] + mark_fade <= lo_t - margin else _qtime(m[0] - t_ref)
                    if len(m) == 2:
                        marks_s.append([s_tok, m[1]])
                    else:
                        if m[2] <= lo_t - margin:
                            e_tok = "E"
                        elif m[2] - stage.FADE >= hi_t + margin:
                            e_tok = "L"
                        else:
                            e_tok = _qtime(m[2] - t_ref)
                        marks_s.append([s_tok, m[1], e_tok])

            # Typed (code): count typed before lo + relative offsets inside [lo, hi)
            typed_s = [[sum(1 for c in row if c < lo), [c - lo for c in row if lo <= c < hi]] for row in a.typed]

            actors_state.append([
                a.id, a.member, a.kind, list(a.home), list(a.ends), list(a.lines),
                dd.get(a.member) if d is not None else None,
                enter_s, leave_s, away_s,
                settled_move, moves_s,
                pose_init, poses_future, pieces_s,
                active_win_points, drawn_settled, drawn_active,
                list(pw_pre.items()), pw_post, ll_state,
                label_state, unlabelled_values,
                light_s,
                sorted(fills_pre.items()), fills_post,
                marks_s, typed_s,
            ])

    look_s = [
        look.stroke,
        look.wobble,
        look.fill,
        look.corner,
        look.shadow,
        look.tint,
        look.manner,
        look.seed,
        look.quiet,
        list(look.ways),
        sorted(look.colours.items()),
    ]
    payload = [
        sent_env,
        [p_hi - p_lo for p_lo, p_hi in span_pieces],
        look_s,
        cam_state,
        actors_state,
        host_lights,
        overlays_s,
        fig_state,
        spoken_digest,
    ]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:32]


def piece_ranges(timeline: Timeline) -> tuple[list[tuple[int, int]], tuple[int, int] | None]:
    """Content-determined video piece boundaries for `timeline`: (body_pieces, tail).

    Boundaries fall only at sentence start frames (plus chapter lead-in before the first sentence
    and the ALIGN padding tail after the last sentence's hold), and every SEGMENT (60) frames
    counted from each sentence's start. When the timeline has no sentences, falls back to fixed
    SEGMENT chunks."""
    n = frame_count(timeline)
    if n < 1:
        raise ValueError(f"a chapter of {timeline.seconds} s has no frames")
    if not timeline.sentences:
        return [(lo, min(lo + SEGMENT, n)) for lo in range(0, n, SEGMENT)], None

    def cut(a: int, b: int) -> list[tuple[int, int]]:
        return [(lo, min(lo + SEGMENT, b)) for lo in range(a, b, SEGMENT)] if b > a else []

    starts = [max(0, min(n, round(a * FPS))) for a, _ in timeline.sentences]
    body: list[tuple[int, int]] = []
    body.extend(cut(0, starts[0]))
    for k in range(len(starts) - 1):
        body.extend(cut(starts[k], starts[k + 1]))
    last_start = starts[-1]
    hold_end = max(last_start, min(n, math.ceil((timeline.sentences[-1][1] + stage.HOLD) * FPS - stage.EPS)))
    body.extend(cut(last_start, hold_end))
    if hold_end < n and (n - hold_end) <= SEGMENT:
        return body, (hold_end, n)
    body.extend(cut(hold_end, n))
    return body, None


def _concat_quote(path: Path) -> str:
    return "file '" + str(Path(path).resolve()).replace("'", "'\\''") + "'\n"


def _concat_h264(paths: list[Path], out: Path) -> None:
    """Concatenate raw closed-GOP Annex-B H.264 piece files into one elementary stream."""
    cache: dict[Path, bytes] = {}
    with open(out, "wb") as dst:
        for p in paths:
            data = cache.get(p)
            if data is None:
                data = p.read_bytes()
                if len(data) <= 512 * 1024:  # cache small/repeated pieces (e.g. 1-frame statics) in memory
                    cache[p] = data
            dst.write(data)


def _pack_batches(items: list, size_fn, max_workers: int) -> list[list]:
    """Pack `items` into up to `max_workers` balanced batches (LPT scheduling)."""
    if not items:
        return []
    n_buckets = min(max_workers, len(items))
    buckets: list[list] = [[] for _ in range(n_buckets)]
    loads = [0] * n_buckets
    for item in sorted(items, key=size_fn, reverse=True):
        best = min(range(n_buckets), key=loads.__getitem__)
        buckets[best].append(item)
        loads[best] += size_fn(item)
    return [b for b in buckets if b]


def render_pieces(
    timeline: Timeline,
    drawings: dict[str, cast.Drawing],
    cache_dir: Path,
    env_key: str,
    frame=stage.frame,
    *,
    sentence_cache: dict[str, list[str]] | None = None,
    sent_env: str = "",
    spoken_digests: list | None = None,
    new_sentences: dict[str, list[str]] | None = None,
) -> tuple[list[str], list[tuple[int, int]]]:
    """Ensure every video piece of `timeline` exists as a closed-GOP `.h264` in `cache_dir`,
    skipping SVG generation for sentences that hit `sentence_cache` and rendering only unique
    cache misses in parallel on the worker pool.

    Returns (piece_keys, rendered_ranges): `piece_keys` lists the content keys to concatenate in
    order; `rendered_ranges` lists the sorted disjoint `[lo, hi)` frame ranges actually rastered
    and encoded in this call (empty when every piece hit the cache)."""
    spans = _sentence_spans(timeline)
    cache_dir.mkdir(parents=True, exist_ok=True)
    raster_bin, ffmpeg_bin = tool_path("film-raster"), tool_path("ffmpeg")
    use_sent = frame is stage.frame and sentence_cache is not None and bool(sent_env)
    dd = {k: _drawing_digest_for_key(v) for k, v in drawings.items()} if use_sent else None

    all_pieces: list[tuple[int, int]] = []
    piece_keys: list[str | None] = []
    span_records: list[tuple[str | None, int, int]] = []  # (sent_key, start_idx, end_idx)
    unmatched: list[tuple[int, int, int]] = []  # (piece_idx, lo, hi)

    for sent_idx, pcs in spans:
        start_idx = len(all_pieces)
        all_pieces.extend(pcs)
        end_idx = len(all_pieces)
        sk: str | None = None
        hit_keys: list[str] | None = None
        if use_sent:
            sp_d = spoken_digests[sent_idx] if (spoken_digests is not None and sent_idx is not None and sent_idx < len(spoken_digests)) else None
            sk = sentence_key(timeline, drawings, pcs, sent_env, spoken_digest=sp_d, drawing_digests=dd)
            if sk is not None:
                cand = sentence_cache.get(sk)
                if isinstance(cand, list) and len(cand) == len(pcs):
                    ok = True
                    for pk in set(cand):
                        sp = cache_dir / f"{pk}.h264"
                        try:
                            if not (sp.is_file() and sp.stat().st_size > 0):
                                ok = False
                                break
                        except OSError:
                            ok = False
                            break
                    if ok:
                        hit_keys = cand
        if hit_keys is not None:
            piece_keys.extend(hit_keys)
        else:
            for offset, (lo, hi) in enumerate(pcs):
                unmatched.append((start_idx + offset, lo, hi))
            piece_keys.extend([None] * len(pcs))
        span_records.append((sk, start_idx, end_idx))

    # Pass 1: hash only unmatched pieces in parallel across balanced worker batches.
    seen_miss: set[str] = set()
    todo: list[tuple[str, int, int]] = []
    if unmatched:
        hash_batches = _pack_batches(unmatched, lambda x: x[2] - x[1], WORKERS)
        batch_results = _run_fork(hash_batches, _hash_batch_worker, (timeline, drawings, frame, cache_dir, env_key))
        hashed_by_idx: dict[int, tuple[str, tuple[int, int], bool]] = {}
        for batch_res in batch_results:
            for idx, key, enc_range, is_cached in batch_res:
                hashed_by_idx[idx] = (key, enc_range, is_cached)
        for idx, lo, hi in unmatched:
            key, enc_range, is_cached = hashed_by_idx[idx]
            piece_keys[idx] = key
            if not is_cached and key not in seen_miss:
                seen_miss.add(key)
                todo.append((key, enc_range[0], enc_range[1]))

    # Pass 2: raster and encode only unique uncached pieces in LPT-balanced batches (up to WORKERS
    # parallel processes; 1 piece per worker uses zero-copy pipe directly into ffmpeg).
    if todo:
        enc_batches = _pack_batches(todo, lambda x: x[2] - x[1], WORKERS)
        _run_fork(enc_batches, _encode_batch_worker, (timeline, drawings, frame, cache_dir, raster_bin, ffmpeg_bin))
    verify_pinned_tools()

    final_keys = [k for k in piece_keys if k is not None]
    assert len(final_keys) == len(all_pieces)
    if new_sentences is not None and use_sent:
        for sk, start_idx, end_idx in span_records:
            if sk is not None:
                new_sentences[sk] = final_keys[start_idx:end_idx]
    rendered_ranges = sorted((lo, hi) for _, lo, hi in todo)
    return final_keys, rendered_ranges


def render(
    timeline: Timeline,
    drawings: dict[str, cast.Drawing],
    out: Path,
    frame=stage.frame,
    *,
    piece_cache: Path | None = None,
    piece_env: str = "",
) -> None:
    """Write the chapter's picture to `out` (H.264, 1920x1080, a constant 30 frames a second, no
    audio). Pieces are cut at sentence boundaries (at most 60 frames each), encoded closed-GOP as
    Annex-B H.264, concatenated as raw bytes, and muxed once with stream copy."""
    n = frame_count(timeline)
    if n < 1:
        raise ValueError(f"a chapter of {timeline.seconds} s has no frames")
    ffmpeg_bin = tool_path("ffmpeg")
    with _work(out) as work:
        cache_dir = piece_cache if piece_cache is not None else (work / "pieces")
        env_key = piece_env if piece_cache is not None else "standalone"
        piece_keys, _ = render_pieces(timeline, drawings, cache_dir, env_key, frame=frame)
        paths = [cache_dir / f"{k}.h264" for k in piece_keys]
        _concat_h264(paths, work / "video.h264")
        _ffmpeg(
            "-r", str(FPS), "-f", "h264", "-i", work / "video.h264",
            "-map", "0:v", "-c", "copy", "-movflags", "+faststart", "-f", "mp4", work / "chapter.mp4",
            ffmpeg_bin=ffmpeg_bin,
        )
        verify_pinned_tools()
        _replace_if_changed(work / "chapter.mp4", out)


def still(timeline: Timeline, drawings: dict[str, cast.Drawing], seconds: float, out: Path,
          frame=stage.frame) -> None:
    """One frame as a PNG, for anyone who needs to look."""
    _png(frame(timeline, drawings, min(max(round(seconds * FPS), 0), frame_count(timeline) - 1)), out)


# A sheet is three rows of three stills, each a third of the frame: the size a phone shows a film at, which
# the stage keeps every word legible at (stage.TEXT_MIN), so a model reading the sheet reads what a viewer would.
ACROSS = 3
SHEET = ACROSS * ACROSS


def sheet(svgs: list[str], first: int, out: Path) -> None:
    """Up to SHEET frames as one PNG of a frame's size, in rows, each numbered from `first` in its corner."""
    w, h, tiles = WIDTH / ACROSS, HEIGHT / ACROSS, []
    for k, svg in enumerate(svgs):
        x, y, inner = k % ACROSS * w, k // ACROSS * h, svg[svg.index(">") + 1:]
        tiles.append(f'<svg x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" viewBox="0 0 {WIDTH} {HEIGHT}">{inner}'
                     f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="none" stroke="#000" stroke-width="2"/>'
                     f'<rect x="{x:.1f}" y="{y:.1f}" width="64" height="44" fill="#000"/>'
                     f'<text x="{x + 32:.1f}" y="{y + 32:.1f}" font-size="30" font-weight="600" fill="#fff" '
                     f'text-anchor="middle">{first + k}</text>')
    _png(f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">'
         f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#fff"/>{"".join(tiles)}</svg>', out)


def _png(svg: str, out: Path) -> None:
    with _work(out) as work:
        _draw([svg], ["--rgba"], [*RAW, "-pix_fmt", "rgba", "-i", "-", "-frames:v", "1",
                                  "-c:v", "png", "-f", "image2", "-update", "1", work / "still"])
        _replace_if_changed(work / "still", out)


def audio_cuts(sentences: tuple[tuple[float, float], ...], keys: tuple[float, ...],
               n_samples: int) -> list[tuple[int, int]]:
    """Content-determined parallel audio encode pieces cut in silence between sentences on the
    AAC (1,024-sample) grid, ensuring at least AAC samples of silence from both adjacent sentences
    and that no key click lies within AAC samples of any cut."""
    if n_samples <= 0:
        return []
    key_spans = [(round(t * SR), round(t * SR) + KEY_SAMPLES) for t in keys]

    def clear_of_keys(c: int) -> bool:
        return all(c <= a - AAC or c >= b + AAC for a, b in key_spans)

    cuts = [0]
    for i in range(len(sentences) - 1):
        gap_lo = round(sentences[i][1] * SR) + AAC
        gap_hi = round(sentences[i + 1][0] * SR) - AAC
        lo = max(cuts[-1] + AAC, math.ceil(gap_lo / AAC) * AAC)
        hi = min(n_samples - AAC, (gap_hi // AAC) * AAC)
        if lo > hi:
            continue
        mid = round(((sentences[i][1] + sentences[i + 1][0]) / 2.0) * SR)
        candidates = range(lo, hi + 1, AAC)
        picked = min((c for c in candidates if clear_of_keys(c)), key=lambda c: (abs(c - mid), c), default=None)
        if picked is not None:
            cuts.append(picked)
    cuts.append(n_samples)
    return list(zip(cuts[:-1], cuts[1:]))


def _parse_adts(data: bytes) -> list[bytes]:
    """Split a raw ADTS byte stream into individual AAC packets."""
    packets, at = [], 0
    while at < len(data):
        if at + 7 > len(data):
            raise ValueError("truncated ADTS header")
        size = ((data[at + 3] & 3) << 11) | (data[at + 4] << 3) | (data[at + 5] >> 5)
        if size < 7 or at + size > len(data):
            raise ValueError("corrupt ADTS packet length")
        packets.append(data[at:at + size])
        at += size
    return packets


def _encode_adts_chunk(samples: np.ndarray, ffmpeg_bin: str | None = None) -> bytes:
    """Encode one mono 24 kHz float32 audio chunk into priming-stripped raw ADTS bytes."""
    need = math.ceil(len(samples) / AAC)
    if need == 0:
        return b""
    pad = need * AAC - len(samples) + AAC  # whole packets + 1 trailing zero packet to flush AAC MDCT
    padded = np.concatenate([np.ascontiguousarray(samples, dtype="<f4"), np.zeros(pad, dtype="<f4")])
    r = subprocess.run(
        [*_ffmpeg_cmd(ffmpeg_bin), "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-c:a", "aac", "-b:a", "96k",
         "-f", "adts", "-"],
        input=padded.tobytes(),
        capture_output=True,
        check=True,
    )
    packets = _parse_adts(r.stdout)
    if len(packets) < 1 + need:
        raise RuntimeError(f"frames: expected at least {1 + need} AAC packets, got {len(packets)}")
    return b"".join(packets[1 : 1 + need])


def encode_audio(samples: np.ndarray, out: Path, cuts: list[tuple[int, int]] | None = None) -> None:
    """A chapter's audio (float32, mono, 24 kHz, as long as the chapter) to AAC.
    Writes priming-stripped raw ADTS when `out` ends in `.aac` (encoding `cuts` in parallel),
    otherwise writes an `.m4a` container."""
    ffmpeg_bin = tool_path("ffmpeg")
    if out.suffix == ".aac":
        pieces = cuts if cuts else [(0, len(samples))]
        if len(pieces) <= 1:
            a, b = pieces[0] if pieces else (0, 0)
            adts = _encode_adts_chunk(samples[a:b], ffmpeg_bin=ffmpeg_bin)
        else:
            with ThreadPoolExecutor(max_workers=min(16, len(pieces))) as ex:
                chunks = list(ex.map(lambda ab: _encode_adts_chunk(samples[ab[0]:ab[1]], ffmpeg_bin=ffmpeg_bin), pieces))
            adts = b"".join(chunks)
        with _work(out) as work:
            (work / "audio.aac").write_bytes(adts)
            verify_pinned_tools()
            _replace_if_changed(work / "audio.aac", out)
        return
    pcm = np.ascontiguousarray(samples, dtype="<f4").tobytes()
    with _work(out) as work:
        subprocess.run([*_ffmpeg_cmd(ffmpeg_bin), "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-c:a", "aac", "-b:a", "96k",
                        "-f", "mp4", str(work / "audio")], input=pcm, check=True)
        verify_pinned_tools()
        _replace_if_changed(work / "audio", out)


def join(
    chapters: list[Path | list[Path]],
    audio: list[Path],
    out: Path,
    frame_counts: list[int] | None = None,
) -> None:
    """The chapters end to end with their audio, as one mp4 with one video and one audio stream,
    nothing re-encoded. Each chapter entry may be a single video file or a list of closed-GOP pieces.

    Every AAC file starts with one packet of encoder priming, and audio can only be cut between
    packets. Kept `.aac` files are already priming-stripped ADTS; `.m4a` inputs have their priming
    packet dropped here. Each chapter but the last must be a whole number of ALIGN frames so every
    chapter's sound starts on the sample its picture does."""
    sources = [list(c) if isinstance(c, (list, tuple)) else [c] for c in chapters]
    if len(sources) != len(audio) or not sources or any(not v for v in sources):
        raise ValueError(f"join needs one audio file per chapter: {len(sources)} chapters, {len(audio)} audio")
    if frame_counts is not None and len(frame_counts) != len(sources):
        raise ValueError(f"join needs one frame count per chapter: {len(sources)} chapters, {len(frame_counts)} counts")
    packets = []
    for k, (vids, sound) in enumerate(zip(sources, audio)):
        n_frames = frame_counts[k] if frame_counts is not None else sum(_frames_in(v) for v in vids)
        last = k == len(sources) - 1
        if not last and n_frames % ALIGN:
            raise ValueError(f"{vids[0].name} is {n_frames} frames; every chapter but the last must be a multiple of "
                             f"{ALIGN} frames, or its audio cannot join on the right sample")
        need = math.ceil(n_frames * SAMPLES_PER_FRAME / AAC)
        if sound.suffix == ".aac":
            raw = sound.read_bytes()
            have = _parse_adts(raw)
            if len(have) < need:
                raise ValueError(f"{sound.name} holds {len(have) * AAC / SR:.2f} s of sound for {n_frames / FPS:.2f} s of picture")
            packets.append(raw if len(have) == need else b"".join(have[:need]))
        else:
            have = _adts(sound)[1:]
            if len(have) < need:
                raise ValueError(f"{sound.name} holds {len(have) * AAC / SR:.2f} s of sound for {n_frames / FPS:.2f} s of picture")
            packets.append(b"".join(have[:need]))
    all_vids = [v for vids in sources for v in vids]
    all_h264 = all(v.suffix == ".h264" for v in all_vids)
    with _work(out) as work:
        (work / "audio.aac").write_bytes(b"".join(packets))
        if all_h264:
            _concat_h264(all_vids, work / "video.h264")
            _ffmpeg("-r", str(FPS), "-f", "h264", "-i", work / "video.h264", "-f", "aac", "-i", work / "audio.aac",
                    "-map", "0:v", "-map", "1:a", "-c", "copy", "-movflags", "+faststart", "-f", "mp4", work / "film.mp4")
        else:
            # The concat list quotes each path; a quote inside one closes, escapes and reopens it.
            (work / "list.txt").write_text("".join(_concat_quote(v) for v in all_vids))
            _ffmpeg("-f", "concat", "-safe", "0", "-i", work / "list.txt", "-f", "aac", "-i", work / "audio.aac",
                    "-map", "0:v", "-map", "1:a", "-c", "copy", "-movflags", "+faststart", "-f", "mp4", work / "film.mp4")
        verify_pinned_tools()
        _replace_if_changed(work / "film.mp4", out)


def _run_fork(items: list, worker_fn, job: tuple) -> list:
    """Run `worker_fn(item, job, report)` across `items`, WORKERS at a time, forked so workers
    inherit the timeline, drawings, and frame function without pickling them. Not a Pool or an
    executor: a Pool waits forever for a worker the kernel killed, and an executor's forked workers
    run the parent's exit hooks, which hang on a lock another render's thread held at the fork."""
    fork = mp.get_context("fork")
    todo = list(enumerate(items))
    running = {}
    results: list = [None] * len(items)
    try:
        while todo or running:
            while todo and len(running) < WORKERS:
                idx, item = todo.pop(0)
                read, write = mp.Pipe(duplex=False)
                p = fork.Process(target=worker_fn, args=(item, job, write))
                p.start()
                write.close()
                running[p.sentinel] = (p, read, idx, item)
            for done in wait(list(running)):
                p, read, idx, item = running.pop(done)
                res = read.recv() if read.poll() else None
                read.close()
                p.join()
                if p.exitcode:
                    if isinstance(res, tuple) and len(res) == 2 and res[0] == "ToolChangedError":
                        raise ToolChangedError(res[1])
                    why = res if isinstance(res, str) else f"its process ended with {p.exitcode}"
                    first = item[0] if isinstance(item, list) and item else item
                    lo, hi = (first[1], first[2]) if len(first) == 3 else (first[0], first[1])
                    raise RuntimeError(f"frames {lo}-{hi - 1}: {why}")
                results[idx] = res
    finally:
        for p, read, _, _ in running.values():
            p.kill()
            read.close()
            p.join()
    return results


def _publish_piece(tmp: Path, target: Path) -> None:
    """Atomically publish a completed piece `.h264` without disturbing an existing entry's inode/mtime."""
    try:
        os.link(tmp, target)
    except FileExistsError:
        pass
    except OSError:
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


FRAME_BYTES = WIDTH * HEIGHT * 3 // 2  # yuv420p bytes per 1920x1080 frame


def _hash_batch_worker(batch: list[tuple[int, int, int]], job: tuple, report) -> None:
    timeline, drawings, frame, cache_dir, env_key = job
    try:
        out = []
        for idx, lo, hi in batch:
            svgs = [frame(timeline, drawings, i) for i in range(lo, hi)]
            key = _piece_key(env_key, svgs)
            target = cache_dir / f"{key}.h264"
            try:
                cached = target.is_file() and target.stat().st_size > 0
            except OSError:
                cached = False
            out.append((idx, key, (lo, hi), cached))
        report.send(out)
        report.close()
    except BaseException as e:
        try:
            report.send(f"{type(e).__name__}: {e}")
            report.close()
        except Exception:
            pass
        os._exit(1)
    os._exit(0)


def _draw_batch(
    batch: list[tuple[str, int, int]],
    timeline: Timeline,
    drawings: dict[str, cast.Drawing],
    frame,
    cache_dir: Path,
    raster_bin: str,
    ffmpeg_bin: str,
) -> None:
    """Raster and encode a batch of pieces using one persistent `film-raster` process and one
    closed-GOP `ffmpeg` per piece, publishing each piece atomically."""
    if len(batch) == 1:
        key, lo, hi = batch[0]
        target = cache_dir / f"{key}.h264"
        tmp = cache_dir / f".seg.{key}.{os.getpid()}.tmp"
        try:
            _draw(
                (frame(timeline, drawings, i) for i in range(lo, hi)),
                [],
                [*RAW, "-pix_fmt", "yuv420p", "-i", "-", *X264, "-f", "h264", tmp],
                raster_bin=raster_bin,
                ffmpeg_bin=ffmpeg_bin,
            )
            verify_pinned_tools()
            _publish_piece(tmp, target)
            tmp = None
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        return

    raster = subprocess.Popen(
        [raster_bin, str(FONTS)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    feed_err: list[BaseException] = []

    def feed() -> None:
        try:
            for _, lo, hi in batch:
                for i in range(lo, hi):
                    b = frame(timeline, drawings, i).encode()
                    raster.stdin.write(len(b).to_bytes(4, "little") + b)
        except BrokenPipeError:
            pass
        except BaseException as exc:
            feed_err.append(exc)
        finally:
            try:
                raster.stdin.close()
            except BrokenPipeError:
                pass

    feeder = threading.Thread(target=feed, daemon=True)
    feeder.start()
    buf = bytearray(1 << 20)
    mv = memoryview(buf)
    tmp: Path | None = None
    try:
        for key, lo, hi in batch:
            target = cache_dir / f"{key}.h264"
            tmp = cache_dir / f".seg.{key}.{os.getpid()}.tmp"
            ffmpeg = subprocess.Popen(
                [*_ffmpeg_cmd(ffmpeg_bin), *RAW, "-pix_fmt", "yuv420p", "-i", "-", *X264, "-f", "h264", str(tmp)],
                stdin=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            need = (hi - lo) * FRAME_BYTES
            try:
                while need > 0:
                    n_read = raster.stdout.readinto(mv[:min(need, len(buf))])
                    if not n_read:
                        raise RuntimeError("frames: film-raster ended early")
                    ffmpeg.stdin.write(mv[:n_read])
                    need -= n_read
            except BrokenPipeError:
                pass
            finally:
                try:
                    ffmpeg.stdin.close()
                except BrokenPipeError:
                    pass
                ff_err = ffmpeg.stderr.read().decode().strip()
                ff_code = ffmpeg.wait()
            if ff_code != 0:
                raise RuntimeError(f"frames: {ff_err or f'ffmpeg exited with {ff_code}'}")
            verify_pinned_tools()
            _publish_piece(tmp, target)
            tmp = None
    except BaseException:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        try:
            raster.kill()
        except OSError:
            pass
        raise
    finally:
        try:
            raster.stdout.close()
        except OSError:
            pass
        feeder.join(timeout=5)
        r_err = raster.stderr.read().decode().strip()
        r_code = raster.wait()
    if feed_err:
        raise feed_err[0]
    if r_code != 0:
        raise RuntimeError(f"frames: {r_err or f'film-raster exited with {r_code}'}")


def _encode_batch_worker(batch: list[tuple[str, int, int]], job: tuple, report) -> None:
    timeline, drawings, frame, cache_dir, raster_bin, ffmpeg_bin = job
    try:
        _draw_batch(batch, timeline, drawings, frame, cache_dir, raster_bin, ffmpeg_bin)
        report.send([k for k, _, _ in batch])
        report.close()
    except ToolChangedError as e:
        try:
            report.send(("ToolChangedError", str(e)))
            report.close()
        except Exception:
            pass
        os._exit(1)
    except BaseException as e:
        try:
            report.send(f"{type(e).__name__}: {e}")
            report.close()
        except Exception:
            pass
        os._exit(1)
    os._exit(0)  # skips the exit hooks inherited from the parent; see _run_fork


def _draw(svgs, flags: list[str], encode: list, *, raster_bin: str | None = None, ffmpeg_bin: str | None = None) -> None:
    """SVG documents through film-raster into one ffmpeg."""
    raster = subprocess.Popen([raster_bin or tool_path("film-raster"), str(FONTS), *flags], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
    ffmpeg = subprocess.Popen([*_ffmpeg_cmd(ffmpeg_bin), *map(str, encode)], stdin=raster.stdout, stderr=subprocess.PIPE)
    raster.stdout.close()
    try:
        for svg in svgs:
            b = svg.encode()
            raster.stdin.write(len(b).to_bytes(4, "little") + b)
    except BrokenPipeError:
        pass  # one of them failed; its own message is read below
    finally:  # however the frames ended, both children finish and are waited for, or they stay as zombies
        try:
            raster.stdin.close()
        except BrokenPipeError:
            pass
        errors = [p.stderr.read().decode().strip() for p in (raster, ffmpeg)]
        codes = [raster.wait(), ffmpeg.wait()]
    if codes != [0, 0]:
        raise RuntimeError("frames: " + " | ".join(e for e in errors if e))


def _ffmpeg(*args, cwd=None, ffmpeg_bin: str | None = None) -> None:
    subprocess.run([*_ffmpeg_cmd(ffmpeg_bin), *map(str, args)], check=True, cwd=cwd)


def _same_file(a: Path, b: Path) -> bool:
    try:
        sa = a.lstat()
        sb = b.lstat()
    except OSError:
        return False
    if not (stat.S_ISREG(sa.st_mode) and stat.S_ISREG(sb.st_mode)) or sa.st_size != sb.st_size:
        return False
    try:
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                ca = fa.read(65536)
                cb = fb.read(65536)
                if ca != cb:
                    return False
                if not ca:
                    return True
    except OSError:
        return False


def _replace_if_changed(src: Path, dst: Path) -> None:
    if _same_file(src, dst):
        return
    os.replace(src, dst)


@contextmanager
def _work(out: Path):
    """A work folder beside `out`, this call's alone so two calls for one file cannot mix, and removed
    however the call ends. Beside it, so the finished file reaches `out` by a rename."""
    work = Path(tempfile.mkdtemp(prefix=f".{out.name}.", dir=out.parent))
    try:
        yield work
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _frames_in(video: Path) -> int:
    r = subprocess.run([tool_path("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames",
                        "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True)
    return int(r.stdout.strip())


def _adts(m4a: Path) -> list[bytes]:
    """The file's AAC packets in order, each with its ADTS header, priming packet first."""
    data = subprocess.run([*_ffmpeg_cmd(), "-i", str(m4a), "-map", "0:a", "-c", "copy", "-f", "adts", "-"],
                          capture_output=True, check=True).stdout
    packets, at = [], 0
    while at < len(data):
        size = ((data[at + 3] & 3) << 11) | (data[at + 4] << 3) | (data[at + 5] >> 5)
        packets.append(data[at:at + size])
        at += size
    return packets
