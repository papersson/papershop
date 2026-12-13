"""Compare staged chapter timelines to list on-screen changes outside a scoped note.

Moves the timeline-comparison logic shared by `script/measure-spill` and the scoped-redo /
QC-round paths of `film/make.py` into one pure, read-only module outside `folder.FRAMES_CODE`.
Uses the stage's own timeline objects (`stage.presence`, `stage.light`, `stage._rendered_pose`,
`stage._rendered_opacity`, `stage._label_words`, `stage._part_value_placements`, `pictures.figure`)
and ignores camera aim/zoom and pure timing shifts.
"""
from __future__ import annotations

import bisect
import difflib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from . import cast, figure as notation, folder, lint, screens, story, sync, words
from .direction import Direction
from .pictures import figure as runtime, stage

type DiffKind = Literal["value", "pose", "lit", "visible"]

_KIND_ORDER: dict[DiffKind, int] = {
    "visible": 0,
    "pose": 1,
    "lit": 2,
    "value": 3,
}

_SHORTEN_LIMIT: int = 60


@dataclass(frozen=True)
class PartState:
    """Visible state of one part of a member, window, code block, or figure at a moment."""

    visible: bool
    lit: bool
    value: str


@dataclass(frozen=True)
class MemberState:
    """Visible state of one member, link, code block, figure, or card at a moment."""

    visible: bool
    pose: str
    lit: bool
    value: str
    parts: dict[str, PartState]


@dataclass(frozen=True)
class Difference:
    """One on-screen spill difference on an outside-scope sentence."""

    chapter: int
    sentence: int  # 1-based sentence number in the after chapter
    sentence_text: str
    target: str  # member or member.part
    what: DiffKind
    before: str
    after: str

    def as_dict(self) -> dict[str, object]:
        return {
            "sentence": self.sentence,
            "sentence_text": self.sentence_text,
            "target": self.target,
            "what": self.what,
            "before": self.before,
            "after": self.after,
        }


def tsv_cell(text: str) -> str:
    """Normalise text for a single tab-separated cell or one-line notice."""
    return " ".join(text.replace("\t", " ").splitlines())


def shorten(text: str, limit: int = _SHORTEN_LIMIT) -> str:
    """Shorten a sentence for tabular output."""
    clean = tsv_cell(text)
    if len(clean) <= limit:
        return clean
    return clean[: limit - 3].rstrip() + "..."


def _norm_val(text: str) -> str:
    """Normalise a displayed value string (thin space to regular space; blank clears to '')."""
    return text.replace("\u2009", " ").strip()


def format_cell(val: str) -> str:
    """Render an empty value as `(none)` for tabular and terminal output."""
    clean = tsv_cell(val)
    return clean if clean else "(none)"


def _bool_str(flag: bool) -> str:
    return "yes" if flag else "no"


def parse_sentence_scope(spec: str) -> tuple[int, int]:
    """Parse `K-L` or `K` (1-based inclusive sentence numbers in the before chapter)."""
    raw = spec.strip()
    if not raw:
        raise ValueError("empty --sentences scope")
    if "-" in raw:
        left, sep, right = raw.partition("-")
        if not sep or "-" in right:
            raise ValueError(f"invalid --sentences scope {spec!r}; expected K or K-L")
        lo = int(left.strip())
        hi = int(right.strip())
    else:
        lo = int(raw)
        hi = lo
    if lo < 1 or hi < lo:
        raise ValueError(f"invalid --sentences range {spec!r}; require 1 <= K <= L")
    return lo, hi


def extract_s_lines(chapter_text: str) -> list[str]:
    """Extract raw `S ` line contents in order from chapter text."""
    return [line[2:].strip() for line in chapter_text.splitlines() if line.startswith("S ")]


def map_outside_sentences(
    before_lines: Sequence[str],
    after_lines: Sequence[str],
    scope: tuple[int, int],
) -> list[tuple[int, int]]:
    """Map 0-based `(before_idx, after_idx)` pairs for sentences outside 1-based `scope=(K, L)`.

    Matches by identical S lines rather than sentence number so the after text may have more or
    fewer sentences inside the scope. Anchors untouched prefix sentences from the start and
    untouched suffix sentences from the end, with a sequence-matching fallback for any remaining
    unmatched outside-scope sentences.
    """
    lo, hi = scope
    n_before = len(before_lines)
    n_after = len(after_lines)
    prefix_end_b = min(lo - 1, n_before)
    suffix_start_b = min(hi, n_before)

    prefix_pairs: list[tuple[int, int]] = []
    bi = 0
    ai = 0
    while bi < prefix_end_b and ai < n_after and before_lines[bi] == after_lines[ai]:
        prefix_pairs.append((bi, ai))
        bi += 1
        ai += 1
    rem_prefix_b_start = bi
    after_lo = ai

    suffix_pairs_rev: list[tuple[int, int]] = []
    bi = n_before - 1
    ai = n_after - 1
    while bi >= suffix_start_b and ai >= after_lo and before_lines[bi] == after_lines[ai]:
        suffix_pairs_rev.append((bi, ai))
        bi -= 1
        ai -= 1
    rem_suffix_b_end = bi + 1
    after_hi = ai + 1

    mid_pairs: list[tuple[int, int]] = []
    if rem_prefix_b_start < prefix_end_b and after_lo < after_hi:
        rem_b = before_lines[rem_prefix_b_start:prefix_end_b]
        rem_a = after_lines[after_lo:after_hi]
        sm_pre = difflib.SequenceMatcher(None, rem_b, rem_a, autojunk=False)
        for block in sm_pre.get_matching_blocks():
            for off in range(block.size):
                mid_pairs.append((rem_prefix_b_start + block.a + off, after_lo + block.b + off))
        if mid_pairs:
            after_lo = mid_pairs[-1][1] + 1

    if suffix_start_b < rem_suffix_b_end and after_lo < after_hi:
        rem_b = before_lines[suffix_start_b:rem_suffix_b_end]
        rem_a = after_lines[after_lo:after_hi]
        sm_suf = difflib.SequenceMatcher(None, rem_b, rem_a, autojunk=False)
        for block in sm_suf.get_matching_blocks():
            for off in range(block.size):
                mid_pairs.append((suffix_start_b + block.a + off, after_lo + block.b + off))

    pairs = prefix_pairs + mid_pairs + list(reversed(suffix_pairs_rev))
    pairs.sort(key=lambda pair: (pair[1], pair[0]))
    return pairs


def _part_lit_at(a: stage.Actor, part: str, t: float) -> bool:
    """Whether `part` on `a` is actively pointed/lit at chapter time `t`."""
    return any(
        p == part
        and s_p - stage.FADE < t < e_p + stage.FADE
        and stage._window(t, s_p, e_p) > sync.VIS_FLOOR
        for s_p, e_p, p, _ in a.points
    )


def _label_text_at(a: stage.Actor, t: float, d: cast.Drawing, text_min: int) -> str:
    """Visible label words shown on drawing actor `a` at time `t`."""
    lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d, text_min=text_min)
    if a.name is not None:
        if lbl_val and lbl_u > sync.VIS_FLOOR:
            return _norm_val(f"{lbl_name} {lbl_val}")
        return _norm_val(lbl_name)
    return _norm_val(lbl_name)


def _member_pill_value_at(a: stage.Actor, t: float) -> str:
    """Visible under-member value pill shown on an unlabelled drawing actor `a` at time `t`."""
    val = ""
    for s_t, e_t, raw in a.values:
        if raw and s_t - stage.FADE < t < e_t + stage.FADE and stage._window(t, s_t, e_t) > sync.VIS_FLOOR:
            val = _norm_val(raw)
    return val


def _actor_lit_at(s: lint.Seen, a: stage.Actor, t: float, lit_floor: float) -> bool:
    """Whether `a` (or the host it rests in) is lit above `lit_floor` at time `t`."""
    dock = stage.docked_to(a, t)
    host = s.byid.get(str(dock.host)) if dock is not None else None
    lvl = max(stage.light(a, t), stage.light(host, t) if host is not None else 0.0)
    return lvl > lit_floor


def _screen_snapshot(
    a: stage.Actor,
    sc: screens.Screen,
    t: float,
    lit: bool,
) -> MemberState:
    """Snapshot a visible window actor and its fields at time `t`."""
    fills_now: dict[str, str] = {}
    for s_t, fpart, text in a.fills:
        if t >= s_t - stage.EPS:
            fills_now[fpart] = _norm_val(text)

    defaults: dict[str, str] = {}
    if sc.url:
        defaults["url"] = _norm_val(sc.url)
    if sc.select is not None:
        defaults[sc.select[0]] = _norm_val(sc.select[1])
    for _, items in sc.columns:
        for it in items:
            defaults[it.id] = _norm_val(it.value)

    part_names = sorted(
        set(sc.parts) | set(defaults) | set(fills_now) | {p for _, _, p, _ in a.points if p}
    )
    parts: dict[str, PartState] = {}
    for p in part_names:
        parts[p] = PartState(
            visible=True,
            lit=_part_lit_at(a, p, t),
            value=fills_now.get(p, defaults.get(p, "")),
        )
    pose = stage._rendered_pose(a, t) if a.poses else "shown"
    return MemberState(visible=True, pose=pose, lit=lit, value="", parts=parts)


def _code_snapshot(a: stage.Actor, t: float, lit: bool) -> MemberState:
    """Snapshot a visible code block actor and its typed/marked lines at time `t`."""
    marked_line: int | None = None
    active_marks = [m for m in a.marks if m[0] <= t + stage.EPS]
    if active_marks:
        m_entry = active_marks[-1]
        match m_entry:
            case (s_m, r_m, e_m):
                gone = stage.ease((e_m - t) / stage.FADE)
            case (s_m, r_m):
                gone = 1.0
        if stage.ease((t - s_m) / stage.FADE) * gone > sync.VIS_FLOOR:
            marked_line = r_m

    frame_i = round(t * stage.FPS)
    parts: dict[str, PartState] = {}
    for r, line_text in enumerate(a.lines):
        shown_chars = bisect.bisect_right(a.typed[r], frame_i) if r < len(a.typed) else 0
        parts[f"line_{r + 1}"] = PartState(
            visible=shown_chars > 0,
            lit=marked_line == r,
            value=_norm_val(line_text[:shown_chars]) if shown_chars > 0 else "",
        )
    return MemberState(visible=True, pose="", lit=lit, value="", parts=parts)


def _drawing_snapshot(
    s: lint.Seen,
    a: stage.Actor,
    d: cast.Drawing,
    t: float,
    lit: bool,
) -> MemberState:
    """Snapshot a visible drawing actor and all its parts at time `t`."""
    pose = stage._rendered_pose(a, t) if a.poses else ""
    lbl_part = d.label[0] if d.label is not None else ""

    if d.label is None:
        member_val = _member_pill_value_at(a, t)
    elif lbl_part == "":
        member_val = _label_text_at(a, t, d, s.text_min)
    else:
        member_val = ""

    placed_by_part: dict[str, str] = {}
    for pl in stage._part_value_placements(a, t, d, stage.place(a, t), s.text_min):
        if pl.unfit or pl.u <= sync.VIS_FLOOR:
            continue
        if pl.inside and stage._rendered_opacity(a, t, d, pl.part) <= sync.VIS_FLOOR:
            continue
        placed_by_part[pl.part] = _norm_val(pl.text)

    part_names = sorted(
        {p for p in d.parts if p}
        | set(placed_by_part)
        | {p for _, _, p, _ in a.points if p}
    )
    parts: dict[str, PartState] = {}
    for p in part_names:
        p_vis = stage._rendered_opacity(a, t, d, p) > sync.VIS_FLOOR if p in d.parts else False
        p_lit = _part_lit_at(a, p, t)
        if lbl_part and p == lbl_part:
            p_val = _label_text_at(a, t, d, s.text_min) if p_vis else ""
        else:
            p_val = placed_by_part.get(p, "")
        parts[p] = PartState(visible=p_vis, lit=p_lit, value=p_val)

    return MemberState(visible=True, pose=pose, lit=lit, value=member_val, parts=parts)


def screen_snapshot(s: lint.Seen, t: float) -> dict[str, MemberState]:
    """Read every visible member, part, value, pose, and light state at chapter time `t`.

    Uses only the stage's own timeline objects and ignores camera aim/zoom and absolute clock time.
    """
    snap: dict[str, MemberState] = {}
    tl = s.tl
    quiet = tl.look.quiet
    lit_floor = (1.0 + quiet) / 2.0 if quiet < 1.0 - 1e-6 else 0.99
    covered = False

    if isinstance(tl, runtime.Timeline):
        figs = dict(tl.figures)
        trs = dict(tl.tracks_of)
        for ov in tl.overlays:
            alpha = ov.alpha(t)
            if alpha >= 0.999:
                covered = True
            if alpha <= sync.VIS_FLOOR:
                continue
            if ov.kind == "card":
                snap["card"] = MemberState(
                    visible=True,
                    pose="",
                    lit=True,
                    value=_norm_val(ov.what),
                    parts={},
                )
            elif ov.kind == "figure" and ov.what in figs and ov.what in trs:
                fig = figs[ov.what]
                tr = trs[ov.what]
                mo = runtime.moment(fig, tr, t)
                shown_map = {p: mo.shown[p] * mo.level[p] for p in fig.parts}
                text_nodes: dict[str, notation.Node] = {}
                for tn in fig.texts:
                    tid = tn.get("id")
                    if tid is not None and tid != "":
                        text_nodes[tid] = tn
                lit_parts = {str(p) for p in mo.lit}
                parts: dict[str, PartState] = {}
                for pid in sorted(fig.parts):
                    p_vis = notation.visible(fig, fig.parts[pid], shown_map) > sync.VIS_FLOOR
                    if pid in mo.drawn and mo.drawn[pid] <= sync.VIS_FLOOR:
                        p_vis = False
                    p_lit = (
                        pid in lit_parts
                        if (mo.look > sync.VIS_FLOOR and lit_parts)
                        else mo.level.get(pid, 1.0) > lit_floor
                    )
                    p_val = ""
                    if p_vis and pid in text_nodes:
                        if pid in mo.text:
                            frm, to, u = mo.text[pid]
                            p_val = _norm_val(to if u >= 0.5 else frm)
                        else:
                            p_val = _norm_val(notation.content(text_nodes[pid]))
                    parts[pid] = PartState(visible=p_vis, lit=p_lit, value=p_val)
                snap[ov.what] = MemberState(
                    visible=True,
                    pose="",
                    lit=True,
                    value="",
                    parts=parts,
                )

    if covered:
        return snap

    for a in tl.tracks:
        if stage.presence(a, t) <= sync.VIS_FLOOR:
            continue
        if a.kind == "link":
            snap[a.id] = MemberState(
                visible=True,
                pose="",
                lit=stage.light(a, t) > lit_floor,
                value="",
                parts={},
            )
            continue
        lit = _actor_lit_at(s, a, t, lit_floor)
        if a.kind == "code":
            snap[a.id] = _code_snapshot(a, t, lit)
            continue
        d = s.drawings.get(a.member)
        if d is None:
            pose = stage._rendered_pose(a, t) if a.poses else ""
            snap[a.id] = MemberState(visible=True, pose=pose, lit=lit, value="", parts={})
            continue
        if isinstance(d.screen, screens.Screen):
            snap[a.id] = _screen_snapshot(a, d.screen, t, lit)
            continue
        snap[a.id] = _drawing_snapshot(s, a, d, t, lit)

    return snap


def diff_snapshots(
    before_snap: dict[str, MemberState],
    after_snap: dict[str, MemberState],
) -> list[tuple[str, DiffKind, str, str]]:
    """Compare two screen snapshots and return `(target, what, before, after)` tuples."""
    diffs: list[tuple[str, DiffKind, str, str]] = []
    for mid in sorted(set(before_snap) | set(after_snap)):
        bm = before_snap.get(mid)
        am = after_snap.get(mid)
        if bm is None and am is not None:
            diffs.append((mid, "visible", "no", "yes"))
            continue
        if bm is not None and am is None:
            diffs.append((mid, "visible", "yes", "no"))
            continue
        assert bm is not None and am is not None
        if bm.pose != am.pose:
            diffs.append((mid, "pose", bm.pose, am.pose))
        if bm.lit != am.lit:
            diffs.append((mid, "lit", _bool_str(bm.lit), _bool_str(am.lit)))
        if bm.value != am.value:
            diffs.append((mid, "value", bm.value, am.value))
        for part in sorted(set(bm.parts) | set(am.parts)):
            bp = bm.parts.get(part)
            ap = am.parts.get(part)
            b_vis = bp.visible if bp is not None else False
            a_vis = ap.visible if ap is not None else False
            b_lit = bp.lit if bp is not None else False
            a_lit = ap.lit if ap is not None else False
            b_val = bp.value if bp is not None else ""
            a_val = ap.value if ap is not None else ""
            if not (b_vis or a_vis or b_val or a_val or b_lit or a_lit):
                continue
            target = f"{mid}.{part}"
            if b_vis != a_vis:
                diffs.append((target, "visible", _bool_str(b_vis), _bool_str(a_vis)))
            if b_val != a_val:
                diffs.append((target, "value", b_val, a_val))
            if (b_vis or a_vis) and b_lit != a_lit:
                diffs.append((target, "lit", _bool_str(b_lit), _bool_str(a_lit)))
    return diffs


def differences(
    before_seen: lint.Seen,
    after_seen: lint.Seen,
    scope: tuple[int, int],
    *,
    before_text: str | None = None,
    after_text: str | None = None,
) -> list[Difference]:
    """Compare staged chapter timelines on every sentence outside `scope=(K, L)`.

    Evaluates screen state at each outside sentence's end and start, deduplicating identical
    differences across start and end.
    """
    before_refs = sync._film_sentences([before_seen])
    after_refs = sync._film_sentences([after_seen])
    if scope[0] > len(before_refs):
        raise ValueError(
            f"--sentences {scope[0]}-{scope[1]} is out of range for chapter {before_seen.ch.n} "
            f"({len(before_refs)} sentences)"
        )

    before_s = extract_s_lines(before_text) if before_text is not None else []
    after_s = extract_s_lines(after_text) if after_text is not None else []
    before_keys = before_s if len(before_s) == len(before_refs) else [r.text for r in before_refs]
    after_keys = after_s if len(after_s) == len(after_refs) else [r.text for r in after_refs]

    pairs = map_outside_sentences(before_keys, after_keys, scope)
    rows: list[Difference] = []

    for b_idx, a_idx in pairs:
        b_ref = before_refs[b_idx]
        a_ref = after_refs[a_idx]
        end_diffs = diff_snapshots(
            screen_snapshot(before_seen, b_ref.t1),
            screen_snapshot(after_seen, a_ref.t1),
        )
        start_diffs = diff_snapshots(
            screen_snapshot(before_seen, b_ref.t0),
            screen_snapshot(after_seen, a_ref.t0),
        )
        merged: list[tuple[str, DiffKind, str, str]] = []
        seen_keys: set[tuple[str, DiffKind, str, str]] = set()
        for item in (*end_diffs, *start_diffs):
            if item not in seen_keys:
                seen_keys.add(item)
                merged.append(item)
        merged.sort(key=lambda it: (it[0], _KIND_ORDER[it[1]], it[2], it[3]))
        for target, what, b_val, a_val in merged:
            rows.append(
                Difference(
                    chapter=a_ref.chapter_n,
                    sentence=a_ref.local_k + 1,
                    sentence_text=a_ref.text,
                    target=target,
                    what=what,
                    before=b_val,
                    after=a_val,
                )
            )
    return rows


def row_dicts(diffs: Sequence[Difference]) -> list[dict[str, object]]:
    """Serialize `Difference` rows for `polish.jsonl`'s `spill` field."""
    return [d.as_dict() for d in diffs]


def _scope_span(lo: int, hi: int) -> str:
    return f"sentence {lo}" if lo == hi else f"sentences {lo}-{hi}"


def format_lines(diffs: Sequence[Difference], scope: tuple[int, int]) -> list[str]:
    """Format the terminal spill summary lines for a kept scoped note."""
    scope_txt = _scope_span(scope[0], scope[1])
    if not diffs:
        return [f"film: outside {scope_txt} nothing on screen changed"]

    n_sents = len({d.sentence for d in diffs})
    lines: list[str] = [f"film: outside {scope_txt} the screen changed in {n_sents} sentence(s):"]

    by_key: dict[tuple[str, DiffKind, str, str], set[int]] = {}
    for d in diffs:
        by_key.setdefault((d.target, d.what, d.before, d.after), set()).add(d.sentence)

    runs: list[tuple[int, int, str, DiffKind, str, str]] = []
    for (target, what, before, after), sent_set in by_key.items():
        ordered = sorted(sent_set)
        run_lo = ordered[0]
        run_hi = ordered[0]
        for s_num in ordered[1:]:
            if s_num == run_hi + 1:
                run_hi = s_num
            else:
                runs.append((run_lo, run_hi, target, what, before, after))
                run_lo = s_num
                run_hi = s_num
        runs.append((run_lo, run_hi, target, what, before, after))

    runs.sort(key=lambda r: (r[0], r[1], r[2], _KIND_ORDER[r[3]], r[4], r[5]))
    for run_lo, run_hi, target, what, before, after in runs:
        span = _scope_span(run_lo, run_hi)
        lines.append(f"  {span}: {target} {what} {format_cell(before)} -> {format_cell(after)}")
    return lines


def unavailable_line(exc: BaseException) -> str:
    """One-line fallback notice when computing the spill list raises."""
    first = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
    reason = tsv_cell(first)[:160] or type(exc).__name__
    return f"film: spill list not available: {reason}"


def _parse_drawing_in_memory(raw: str, member: story.Member) -> cast.Drawing:
    try:
        return cast.parse_drawing(raw, member)
    except story.Refusal as err:
        kept: object = getattr(err, "drawing", None)
        if isinstance(kept, cast.Drawing):
            return kept
        raise


def _estimated_spoken(s: story.Sentence) -> words.Spoken:
    w = len(s.words)
    step = 0.35
    dur = max(1.0, w * step)
    return words.Spoken(
        None,
        tuple(i * step for i in range(w)),
        tuple((i + 1) * step for i in range(w)),
        _n_samples=int(round(dur * words.RATE)),
    )


def stage_chapter_in_memory(
    f: folder.Folder,
    plan: story.Plan,
    ch: story.Chapter,
    look: cast.Look,
    voice: words.VoiceConfig,
    text_min: int,
    every: Sequence[Direction] = (),
) -> lint.Seen:
    """Stage `ch` purely in memory without writing into `f` (reusing cached speech when present)."""
    used = sorted(story.named(ch) & set(plan.cast))
    drawings: dict[str, cast.Drawing] = {}
    for cid in used:
        if cid in plan.screens:
            drawings[cid] = screens.drawing(plan.screens[cid])
        else:
            d_path = f / f"cast/{cid}.txt"
            if not d_path.is_file():
                raise FileNotFoundError(f"{d_path} is missing")
            drawings[cid] = _parse_drawing_in_memory(d_path.read_text(encoding="utf-8"), plan.cast[cid])

    spoken: list[words.Spoken] = []
    for idx, sen in enumerate(ch.sentences):
        prev_text = None if voice.is_local or idx == 0 else ch.sentences[idx - 1].text
        cached = words.load_cached_speech(
            sen.text,
            story.split_words(sen.text),
            f.cache / "voice",
            voice=voice,
            previous_text=prev_text,
            position=(ch.n, idx + 1),
        )
        spoken.append(cached if cached is not None else _estimated_spoken(sen))

    tl = stage.stage(
        ch,
        plan,
        dict(drawings),
        spoken,
        look,
        tuple(every) if (every and plan.screens) else (),
        text_min=text_min,
        allow_shortfall=True,
    )
    return lint.Seen(plan, ch, tl, drawings, 0.0, spoken, voice, text_min=text_min)


def seen_from_stage(
    plan: story.Plan,
    ch: story.Chapter,
    staged: tuple[stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]] | None,
    voice: words.VoiceConfig,
    text_min: int,
) -> lint.Seen | None:
    """Wrap a pre-edit `(tl, drawings, spoken)` tuple into `lint.Seen`."""
    if staged is None:
        return None
    tl, drawings, spoken = staged
    return lint.Seen(plan, ch, tl, dict(drawings), 0.0, list(spoken), voice, text_min=text_min)


def seen_from_cached(
    plan: story.Plan,
    ch: story.Chapter,
    staged: tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]] | None,
    voice: words.VoiceConfig,
    text_min: int,
) -> lint.Seen | None:
    """Wrap a cached `(ch, tl, drawings, spoken)` tuple into `lint.Seen` when it matches `ch`."""
    if staged is None:
        return None
    st_ch, tl, drawings, spoken = staged
    if st_ch != ch:
        return None
    return lint.Seen(plan, st_ch, tl, dict(drawings), 0.0, list(spoken), voice, text_min=text_min)


def report(
    before_seen: lint.Seen | None,
    after_seen: lint.Seen | None,
    scope: tuple[int, int],
    *,
    before_text: str | None = None,
    after_text: str | None = None,
    stage_before: Callable[[], lint.Seen] | None = None,
    stage_after: Callable[[], lint.Seen] | None = None,
) -> tuple[list[Difference], list[str]]:
    """Compute spill differences and formatted lines, never raising (falls back to one notice line)."""
    try:
        before = before_seen if before_seen is not None else (stage_before() if stage_before is not None else None)
        after = after_seen if after_seen is not None else (stage_after() if stage_after is not None else None)
        if before is None or after is None:
            raise RuntimeError("staged chapter timeline unavailable")
        diffs = differences(
            before,
            after,
            scope,
            before_text=before_text,
            after_text=after_text,
        )
        return diffs, format_lines(diffs, scope)
    except Exception as exc:
        return [], [unavailable_line(exc)]


def compute_for_chapter(
    f: folder.Folder,
    plan_before: story.Plan,
    plan_after: story.Plan,
    ch_before: story.Chapter,
    ch_after: story.Chapter,
    look: cast.Look,
    voice: words.VoiceConfig,
    text_min: int,
    scope: tuple[int, int],
    *,
    before_seen: lint.Seen | None = None,
    after_seen: lint.Seen | None = None,
    before_text: str | None = None,
    after_text: str | None = None,
    every_before: Sequence[Direction] = (),
    every_after: Sequence[Direction] = (),
) -> tuple[list[Difference], list[str]]:
    """Compute spill differences for a chapter edit, reusing staged timelines or staging in memory."""
    return report(
        before_seen,
        after_seen,
        scope,
        before_text=before_text,
        after_text=after_text,
        stage_before=lambda: stage_chapter_in_memory(
            f, plan_before, ch_before, look, voice, text_min, every_before,
        ),
        stage_after=lambda: stage_chapter_in_memory(
            f, plan_after, ch_after, look, voice, text_min, every_after,
        ),
    )
