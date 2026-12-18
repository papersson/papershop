"""Timeline sampling and visible on-screen text extraction."""
from __future__ import annotations

import bisect
import math
import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .. import figure as notation, scene as scene_mod, screens
from ..pictures import figure as runtime, stage

from .types import SentenceTextsDict, SyncFinding, TextSourceDict, VIS_FLOOR

if TYPE_CHECKING:
    from ..lint import Seen


# Timeline sampling & visible screen state -------------------------------------------------------

@dataclass(frozen=True)
class _SentRef:
    """One sentence in the film with its global 0-based index, chapter number, beat key, and span."""
    seen: Seen
    chapter_n: int
    local_k: int
    global_idx: int
    beat_key: tuple[int, int]  # (chapter_n, beat_idx)
    t0: float
    t1: float
    film_t0: float
    text: str

def _film_sentences(seens: Sequence[Seen]) -> list[_SentRef]:
    out: list[_SentRef] = []
    g = 0
    for s in seens:
        for k, sen in enumerate(s.ch.sentences):
            if k >= len(s.tl.sentences):
                break
            t0, t1 = s.tl.sentences[k]
            out.append(_SentRef(
                seen=s,
                chapter_n=s.ch.n,
                local_k=k,
                global_idx=g,
                beat_key=(s.ch.n, sen.beat),
                t0=t0,
                t1=t1,
                film_t0=s.start + t0,
                text=sen.text,
            ))
            g += 1
    return out

def _sentence_samples(ref: _SentRef) -> list[float]:
    """Deterministic sample times spanning [t0, t1], including cues and transition-landing points."""
    t0, t1 = ref.t0, ref.t1
    pts: set[float] = {t0, t1}
    if t1 > t0:
        steps = 10
        for step in range(1, steps):
            pts.add(t0 + (t1 - t0) * step / steps)
        pts.add(min(t1, t0 + 0.05))
        pts.add(max(t0, t1 - 0.05))
    tl = ref.seen.tl
    if ref.local_k < len(tl.cues):
        for tc in tl.cues[ref.local_k]:
            if t0 - stage.EPS <= tc <= t1 + stage.EPS:
                pts.add(min(t1, max(t0, tc + 0.02)))
                pts.add(min(t1, max(t0, tc + stage.FADE + 0.02)))
                pts.add(min(t1, max(t0, tc + stage.TYPE_FIELD + 0.02)))
                pts.add(min(t1, max(t0, tc + runtime.WRITE + 0.02)))
    if ref.seen.spoken is not None and ref.local_k < len(ref.seen.spoken):
        sen = ref.seen.ch.sentences[ref.local_k]
        sp = ref.seen.spoken[ref.local_k]
        for c in sen.changes:
            if c.cue is not None and c.cue < len(sp.starts):
                tc = t0 + sp.starts[c.cue]
                pts.add(min(t1, max(t0, tc + 0.02)))
                pts.add(min(t1, max(t0, tc + stage.FADE + 0.02)))
                pts.add(min(t1, max(t0, tc + stage.TYPE_FIELD + 0.02)))
                pts.add(min(t1, max(t0, tc + runtime.WRITE + 0.02)))
    return sorted(pts)

def _screen_texts_at(a: stage.Actor, sc: screens.Screen, t: float) -> list[tuple[str, str]]:
    """Every `(text, source)` visible on a window `sc` at time `t`, after `screens.fit()`/`_wrap()`
    clipping and `stage.TYPE_FIELD` typing progress (single source of truth with `screens.svg`)."""
    values: dict[str, tuple[str, float]] = {}
    for s_t, part, text in a.fills:
        if t >= s_t - stage.EPS:
            # Matches `stage._screen`: initial entry types over TYPE_FIELD; replacements are whole.
            values[part] = (text, 1.0 if part in values else min(1.0, max(0.0, (t - s_t) / stage.TYPE_FIELD)))
    lay = screens.laid(sc)
    rendered = screens.slot_lines(sc, values)
    win_src = f"window {a.id}"
    out: list[tuple[str, str]] = []
    if sc.title:
        out.append((sc.title, win_src))
    if sc.address:
        if "url" in rendered:
            out.append((" ".join(rendered["url"]), f"window {a.id}.url" if "url" in values else win_src))
    elif sc.url:
        out.append((screens.fit(sc.url, lay.width - 200, screens.SMALL), win_src))
    for raw in (sc.banner, sc.heading, sc.line, sc.note):
        if raw:
            out.append((raw, win_src))
    out.extend((x, win_src) for x in sc.menu if x)
    out.extend((s.lstrip("*").strip(), win_src) for s in sc.sidebar if s.lstrip("*").strip())
    out.extend((x, win_src) for x in sc.buttons if x)
    out.extend((s.lstrip("*").strip(), win_src) for s in sc.tabs if s.lstrip("*").strip())
    out.extend((x, win_src) for x in sc.sheets if x)
    used_fills: set[str] = {"url"}
    if sc.select is not None:
        sel_id, _ = sc.select
        used_fills.add(sel_id)
        if sel_id in rendered:
            out.append((" ".join(rendered[sel_id]), f"window {a.id}.{sel_id}"))
    for col_title, items in sc.columns:
        if col_title:
            out.append((col_title, win_src))
        for it in items:
            used_fills.add(it.id)
            if it.label:
                out.append((it.label, win_src))
            if it.id in rendered:
                out.append((" ".join(rendered[it.id]), f"window {a.id}.{it.id}"))
            for ex in it.extra:
                if ex:
                    out.append((ex, win_src))
    for part, (val, u) in values.items():
        if part not in used_fills and val:
            if part in rendered:
                out.append((" ".join(rendered[part]), f"window {a.id}.{part}"))
            elif part not in lay.slots:
                shown = val[:math.ceil(len(val) * u)]
                if shown:
                    out.append((shown, f"window {a.id}.{part}"))
    return out

def _procedural_svg_texts(svg: str, source: str) -> list[tuple[str, str]]:
    """Extract visibly rendered `<text>` strings from a procedural SVG frame."""
    try:
        root = ET.fromstring(svg)
    except ET.ParseError:
        return []
    found: list[tuple[str, str]] = []

    def _op(raw: str | None) -> float:
        if raw is None or raw == "":
            return 1.0
        try:
            return max(0.0, min(1.0, float(raw)))
        except ValueError:
            return 1.0

    def _walk(node: ET.Element, parent_op: float) -> None:
        op = parent_op * _op(node.get("opacity"))
        if op <= VIS_FLOOR:
            return
        tag = node.tag.split("}")[-1]
        if tag == "text":
            if op * _op(node.get("fill-opacity")) > VIS_FLOOR:
                txt = " ".join("".join(node.itertext()).split())
                if txt:
                    found.append((txt, source))
            return
        for child in node:
            _walk(child, op)

    _walk(root, 1.0)
    return found


def _visible_text_entries_at(s: Seen, t: float) -> list[tuple[str, str]]:
    """All `(text, source)` pairs visibly rendered on screen at chapter time `t`.

    Mirrors what `stage.frame` (`_member`, `_label_words`, `cast._words`, `_part_words`, numbered
    parts, `_screen`, `_code`) and `pictures.figure` actually draw as `<text>` elements.
    """
    out: list[tuple[str, str]] = []
    covered = False
    tl = s.tl
    if isinstance(tl, runtime.Timeline):
        figs = dict(tl.figures)
        trs = dict(tl.tracks_of)
        for ov in tl.overlays:
            alpha = ov.alpha(t)
            if alpha >= 0.999:
                covered = True
            if alpha <= VIS_FLOOR:
                continue
            if ov.kind == "card":
                out.append((ov.what, "card"))
            elif ov.kind == "figure" and ov.what in figs and ov.what in trs:
                fig = figs[ov.what]
                if fig.scene is not None:
                    cues = dict(dict(tl.scene_cues).get(ov.what, ()))
                    svg = scene_mod.render_svg(fig.scene, t, cues, tl.look)
                    out.extend(_procedural_svg_texts(svg, f"figure {ov.what}"))
                    continue
                tr = trs[ov.what]
                mo = runtime.moment(fig, tr, t)
                shown_map = {p: mo.shown[p] * mo.level[p] for p in fig.parts}
                for tn in fig.texts:
                    if notation.visible(fig, tn, shown_map) <= VIS_FLOOR:
                        continue
                    tid = tn.get("id")
                    fig_src = f"figure {ov.what}.{tid}" if tid is not None and tid != "" else f"figure {ov.what}"
                    if tid is not None and tid in mo.text:
                        frm, to, u = mo.text[tid]
                        if u >= 1.0 or frm == to:
                            if to:
                                out.append((to, fig_src))
                        else:
                            # Matches `pictures/figure.py` `_written`: outgoing letters fade over [0, 1 - GONE],
                            # incoming letters fade in over [GONE, 1].
                            if frm and (1.0 - stage.ease(u / (1.0 - runtime.GONE))) > VIS_FLOOR:
                                out.append((frm, fig_src))
                            if to and stage.ease((u - runtime.GONE) / (1.0 - runtime.GONE)) > VIS_FLOOR:
                                out.append((to, fig_src))
                    else:
                        txt = notation.content(tn)
                        if txt:
                            out.append((txt, fig_src))

    if covered:
        return out

    frame_i = round(t * stage.FPS)
    for a in tl.tracks:
        if a.kind == "link":
            continue
        if stage.presence(a, t) <= VIS_FLOOR:
            continue
        if a.kind == "code":
            for r, line_text in enumerate(a.lines):
                if r < len(a.typed):
                    shown_chars = bisect.bisect_right(a.typed[r], frame_i)
                    if shown_chars > 0:
                        out.append((line_text[:shown_chars], f"{a.id} code"))
            continue
        d = s.drawings.get(a.member)
        if d is None:
            continue
        if isinstance(d.screen, screens.Screen):
            out.extend(_screen_texts_at(a, d.screen, t))
            continue
        # Drawing: label box words (standing name, copy instance name when `d.label` exists, or value),
        # under-member value pills (only when `d.label is None`), part values (inside a box or beside), and numbered-part digits.
        if d.label is not None:
            lbl_part = d.label[0]
            if stage._rendered_opacity(a, t, d, lbl_part) > VIS_FLOOR:
                lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d, text_min=s.text_min)
                if a.name is not None:
                    name_src = (
                        f"{a.id}.{lbl_part} copy label"
                        if ":" in a.id
                        else f"{a.id}.{lbl_part} standing"
                    )
                    if lbl_name:
                        out.append((lbl_name, name_src))
                    if lbl_val and lbl_u > 0.5:
                        out.append((lbl_val, f"{a.id}.{lbl_part} value"))
                else:
                    if lbl_name:
                        out.append((lbl_name, f"{a.id}.{lbl_part} value"))
        else:
            for s_t, e_t, val in a.values:
                if val and s_t - stage.FADE < t < e_t + stage.FADE and stage._window(t, s_t, e_t) > VIS_FLOOR:
                    out.append((val, f"{a.id} value"))
        for pl in stage._part_value_placements(a, t, d, stage.place(a, t), s.text_min):
            if pl.text and pl.u > 0.0:
                if pl.inside and stage._rendered_opacity(a, t, d, pl.part) <= VIS_FLOOR:
                    continue
                out.append((pl.text, f"{a.id}.{pl.part} value"))
        actor_box = stage.place(a, t)
        k_act = actor_box[2] / d.box[2] if d.box[2] > 0.0 else 0.0
        for p in stage._shown_numbered_parts(d, k_act, s.text_min):
            # Matches `stage._member`: the renderer draws every shown numbered part's digit whenever
            # the actor is visible, without checking individual part opacity.
            num_m = re.search(r"\d+$", p)
            if num_m is not None:
                out.append((str(num_m.group(0)), f"{a.id}.{p} drawing"))
    return out

def _visible_texts_at(s: Seen, t: float) -> list[str]:
    """All text visibly shown on screen at chapter time `t` (stage drawings, windows, code, figures, cards)."""
    return [txt for txt, _ in _visible_text_entries_at(s, t)]

def sentence_texts(seens: Sequence[Seen], only: int | None = None) -> list[SentenceTextsDict]:
    """Every text visibly on screen during each sentence with its source, for `film lint --texts`."""
    rows: list[SentenceTextsDict] = []
    for ref in _film_sentences(seens):
        if only is not None and ref.chapter_n != only:
            continue
        shown_texts: list[str] = []
        seen_t: set[str] = set()
        shown_sources: list[TextSourceDict] = []
        seen_pairs: set[tuple[str, str]] = set()
        for t in _sentence_samples(ref):
            for txt, src in _visible_text_entries_at(ref.seen, t):
                if txt not in seen_t:
                    seen_t.add(txt)
                    shown_texts.append(txt)
                if (txt, src) not in seen_pairs:
                    seen_pairs.add((txt, src))
                    shown_sources.append({"text": txt, "source": src})
        rows.append({
            "chapter": ref.chapter_n,
            "sentence": ref.global_idx + 1,
            "seconds": round(ref.film_t0, 2),
            "text": ref.text,
            "texts": shown_texts,
            "sources": shown_sources,
        })
    return rows

def _member_visible_at(s: Seen, member_id: str, t: float) -> bool:
    """Whether any non-link actor of `member_id` is visibly on screen at time `t`."""
    if s.covered(t):
        return False
    for a in s.tl.tracks:
        if a.kind != "link" and a.member == member_id and stage.presence(a, t) > VIS_FLOOR:
            return True
    return False

def _part_visible_at(s: Seen, member_id: str, part: str, t: float) -> bool:
    """Whether `part` on any actor of `member_id` is visibly drawn at time `t`."""
    if s.covered(t):
        return False
    d = s.drawings.get(member_id)
    if d is None or d.screen is not None:
        return False
    for a in s.tl.tracks:
        if a.kind == "drawing" and a.member == member_id and stage.presence(a, t) > VIS_FLOOR:
            if stage._rendered_opacity(a, t, d, part) > VIS_FLOOR:
                return True
    return False

def _member_exited_before(s: Seen, member_id: str, t0: float) -> bool:
    """Whether an actor of `member_id` existed in this chapter and exited at or before `t0`."""
    return any(
        a.kind != "link" and a.member == member_id and a.leave <= t0 + stage.EPS
        for a in s.tl.tracks
    )

def small_subject(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag consecutive runs of sentences where the lit subject is narrower than `share.WIDTH_FLOOR`
    and lower than `share.HEIGHT_FLOOR` (lint only). Never a refusal."""
    from .. import share

    rows = share.measure_film(seens)
    runs = share.small_subject_runs(rows)
    return [
        SyncFinding(
            chapter=run.chapter,
            sentence=run.start_sentence,
            seconds=run.seconds,
            rule="small_subject",
            who=run.who(),
            says=run.says(),
            fix=(
                "frame the lit subject larger (at least 40% of the frame's width or height) "
                "by widening the part, lighting a larger group, or moving closer"
            ),
            lint_only=True,
        )
        for run in runs
    ]
