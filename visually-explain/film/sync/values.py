"""Word-picture check: unshown_value (plus shared spoken-match helpers for lint.early_quiet)."""
from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal
from typing import TYPE_CHECKING, assert_never

from .. import cast, figure as notation, story
from ..direction import (
    Dim,
    Draw,
    Exit,
    Hide,
    Hold,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    Pose,
    SceneCue,
    Show,
    Tint,
    Type,
    Write,
)
from ..pictures import figure as runtime, stage

from .numbers import (
    Quantity,
    SpokenNumber,
    _WORD_RE,
    _canon,
    _is_approx_intro,
    _match_spoken_to_screen,
    extract_screen_numbers,
    extract_screen_quantities,
    parse_spoken_numbers,
    refusal_values,
)
from .screen import (
    _SentRef,
    _film_sentences,
    _sentence_samples,
    _visible_text_entries_at,
)
from .types import SyncFinding, VIS_FLOOR

if TYPE_CHECKING:
    from ..lint import Seen


# Check: unshown_value ---------------------------------------------------------------------------

def _figure_as_digits(sn: SpokenNumber) -> str:
    """Format `sn` as digits for an example direction value (e.g. `point eight` -> `0.8`, `192 dot 0 dot 2 dot 7` -> `192.0.2.7`)."""
    if sn.dotted:
        return sn.dotted
    num_s = format(sn.value, "f")
    if sn.raw.startswith("+") and not num_s.startswith(("+", "-")):
        num_s = f"+{num_s}"
    if sn.unit == "percent":
        return f"{num_s}%"
    if sn.unit == "degrees":
        return f"{num_s}°"
    if sn.unit:
        return f"{num_s} {sn.unit}"
    return num_s

def _cue_for_span(text: str, start: int, end: int) -> str:
    """A valid `@word` cue (without `@`) for the word of `text` that `[start, end)` ends on."""
    words_with_spans: list[tuple[int, int, str]] = []
    for m in re.finditer(r"\S+", text):
        w = str(m.group(0)).strip(story.PUNCT)
        if w:
            words_with_spans.append((m.start(), m.end(), w))
    chosen_idx: int | None = None
    for idx, (ws, we, _) in enumerate(words_with_spans):
        if ws < end and we > start:
            chosen_idx = idx
    if chosen_idx is None:
        for idx, (ws, _, _) in enumerate(words_with_spans):
            if ws <= end:
                chosen_idx = idx
    if chosen_idx is not None:
        word = words_with_spans[chosen_idx][2]
        nth = sum(1 for _, _, prev_w in words_with_spans[:chosen_idx + 1] if story._same(prev_w, word))
        return f"{word}#{nth}" if nth > 1 else word
    parts = text[start:end].split()
    last = parts[-1] if parts else text[start:end]
    return last.strip(story.PUNCT) or last

def _visible_part_for_actor(
    s: Seen,
    a: stage.Actor,
    d: cast.Drawing,
    samples: Sequence[float],
    preferred_parts: Sequence[str] = (),
) -> str | None:
    """Pick a visible part on drawing actor `a` during `samples`, preferring `preferred_parts` then its label."""
    member = s.plan.cast.get(a.member)
    cands: list[str] = []
    for p in preferred_parts:
        if p in d.parts and p not in cands:
            cands.append(p)
    if d.label is not None and d.label[0] in d.parts and d.label[0] not in cands:
        cands.append(d.label[0])
    if member is not None:
        for p in member.parts:
            if p in d.parts and p not in cands:
                cands.append(p)
    for p in d.parts:
        if p and p not in cands:
            cands.append(p)
    for p in cands:
        if any(
            not s.covered(t) and stage.presence(a, t) > VIS_FLOOR and stage._rendered_opacity(a, t, d, p) > VIS_FLOOR
            for t in samples
        ):
            return p
    return None

def _example_target(ref: _SentRef, samples: Sequence[float]) -> tuple[str, bool]:
    """Pick a real visible `(target, is_figure)` for the example direction in `unshown_value`.

    Prefers a visible drawing member and part named in this sentence's own changes, then any other
    visible drawing member and part, then a visible figure text part, falling back to `member.part`.
    """
    s = ref.seen
    sen = s.ch.sentences[ref.local_k]
    lit_parts_by_actor: dict[str, list[str]] = {}
    named_order: list[str] = []
    for c in sen.changes:
        for aid in stage._named(c):
            if aid not in named_order:
                named_order.append(aid)
        match c:
            case Light(who=who, part=part):
                aid = str(who)
                lit_parts_by_actor.setdefault(aid, []).append(str(part))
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
                | SceneCue()
            ):
                pass
            case _ as never:
                assert_never(never)

    by_id: dict[str, stage.Actor] = {a.id: a for a in s.tl.tracks if a.kind == "drawing"}

    # 1. Prefer a visible drawing actor named in this sentence's own changes.
    for aid in named_order:
        a = by_id.get(aid)
        if a is None:
            continue
        d = s.drawings.get(a.member)
        if d is None or d.screen is not None:
            continue
        part = _visible_part_for_actor(s, a, d, samples, lit_parts_by_actor.get(aid, ()))
        if part is not None:
            return f"{a.id}.{part}", False

    # 2. Otherwise pick the first visible drawing actor on screen during this sentence.
    for a in s.tl.tracks:
        if a.kind != "drawing":
            continue
        d = s.drawings.get(a.member)
        if d is None or d.screen is not None:
            continue
        part = _visible_part_for_actor(s, a, d, samples)
        if part is not None:
            return f"{a.id}.{part}", False

    # 3. Otherwise, if a figure overlay is visible, pick a visible `<text id="...">` part of it.
    tl = s.tl
    if isinstance(tl, runtime.Timeline):
        figs = dict(tl.figures)
        trs = dict(tl.tracks_of)
        for t in samples:
            for ov in tl.overlays:
                if ov.kind != "figure" or ov.alpha(t) <= VIS_FLOOR or ov.what not in figs or ov.what not in trs:
                    continue
                fig = figs[ov.what]
                tr = trs[ov.what]
                mo = runtime.moment(fig, tr, t)
                shown_map = {p: mo.shown[p] * mo.level[p] for p in fig.parts}
                for tn in fig.texts:
                    tid = tn.get("id")
                    if tid is not None and tid != "" and notation.visible(fig, tn, shown_map) > VIS_FLOOR:
                        return f"{ov.what} {tid}", True

    return "member.part", False

def unshown_value(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag each spoken written figure, spelled-out decimal, or dotted number not visibly on screen.

    Written figures (decimal, scientific notation, scale suffix, sign, unit, or 2+ digits),
    spelled-out decimals, and non-version spoken dotted numbers outside set-aside non-quantity spans
    are refused (`lint_only=False`); ambiguous quantity conversions (e.g. binary 1024 bytes vs 1 KB)
    stay lint-only (`lint_only=True`, marked `"(lint only)"`).
    """
    if not seens:
        return []
    refs = _film_sentences(seens)
    out: list[SyncFinding] = []

    for ref in refs:
        sen = ref.seen.ch.sentences[ref.local_k]
        vals = refusal_values(ref.text, extra_terms=sen.introduces)
        if not vals:
            continue
        samples = _sentence_samples(ref)
        vis_texts: list[str] = []
        seen_txt: set[str] = set()
        screen_quants: list[Quantity] = []
        for t in samples:
            for txt, _ in _visible_text_entries_at(ref.seen, t):
                if txt not in seen_txt:
                    seen_txt.add(txt)
                    vis_texts.append(txt)
                    screen_quants.extend(extract_screen_quantities(txt))

        reported: set[tuple[Decimal | str, str]] = set()
        example_target: tuple[str, bool] | None = None
        for sn in vals:
            dedup_key: tuple[Decimal | str, str] = (sn.dotted if sn.dotted else sn.value, sn.unit)
            if dedup_key in reported:
                continue
            status = _match_spoken_to_screen(
                sn, vis_texts, screen_quants, is_approx=_is_approx_intro(ref.text, sn)
            )
            if status == "match":
                continue
            reported.add(dedup_key)
            refusal = status == "miss"
            if refusal:
                if example_target is None:
                    example_target = _example_target(ref, samples)
                target, is_fig = example_target
                fig_digits = _figure_as_digits(sn)
                cue_w = _cue_for_span(ref.text, sn.start, sn.end)
                if is_fig:
                    fid, _, tid = target.partition(" ")
                    example = f"> {fid}.write {tid} ({fig_digits}) @{cue_w}"
                else:
                    example = f"> {target} ({fig_digits}) @{cue_w}"
                says = f'"{ref.text}" says {sn.raw}, which is not shown on screen during this sentence'
                fix = (
                    f"put {fig_digits} on a visible member or part with a value "
                    f"(e.g. `{example}`), or drop the figure from the narration"
                )
            else:
                says = f'"{sn.raw}" is spoken here but not shown on screen during this sentence (lint only)'
                fix = (
                    f"add a value showing {sn.raw} on a visible member or part during this sentence, "
                    f"or drop the figure from the narration"
                )
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="unshown_value",
                who=sn.raw,
                says=says,
                fix=fix,
                lint_only=not refusal,
            ))
    return out


# Shared spoken-text match helpers (used by `lint.early_quiet`) ----------------------------------

_STOP_WORDS: frozenset[str] = frozenset({
    "a",
    "an",
    "the",
    "of",
    "to",
    "in",
    "on",
    "at",
    "by",
    "for",
    "is",
    "it",
    "vs",
    "and",
    "or",
})

_COMPOUND_EXPR_RE = re.compile(r"\bvs\b|\+|\s[-−]\s", re.IGNORECASE)

def _words_of(text: str) -> tuple[str, ...]:
    return tuple(str(m.group(0)) for m in _WORD_RE.finditer(text.casefold()))

def _subsequence_in(needle: Sequence[Decimal], haystack: Sequence[Decimal]) -> bool:
    """Whether `needle` appears as a contiguous ordered subsequence of `haystack`."""
    m = len(needle)
    if m == 0 or m > len(haystack):
        return False
    for i in range(len(haystack) - m + 1):
        if list(haystack[i:i + m]) == list(needle):
            return True
    return False

def _word_matches(word: str, sentence_words: frozenset[str]) -> bool:
    if word in sentence_words:
        return True
    if word + "s" in sentence_words or word + "es" in sentence_words:
        return True
    if len(word) > 3 and word.endswith("s") and word[:-1] in sentence_words:
        return True
    return False

def _spoken_num_seq(text: str) -> tuple[Decimal, ...]:
    """Sequence of spoken numbers in `text`, expanding dotted numbers into their digit runs."""
    seq: list[Decimal] = []
    for sn in parse_spoken_numbers(text):
        if sn.dotted:
            seq.extend(_canon(Decimal(seg)) for seg in sn.dotted.split("."))
        else:
            seq.append(sn.value)
    return tuple(seq)

def _first_spoken_index(
    val: str,
    sent_words: Sequence[frozenset[str]],
    sent_nums: Sequence[tuple[Decimal, ...]],
) -> int | None:
    """Earliest global sentence index where `val` is named by the narration, or None if never spoken."""
    nums = extract_screen_numbers(val)
    if nums:
        if len(nums) == 1:
            target = nums[0]
            for g, snums in enumerate(sent_nums):
                if target in snums:
                    return g
            return None
        if _COMPOUND_EXPR_RE.search(val) is not None:
            needed = set(nums)
            seen_so_far: set[Decimal] = set()
            for g, snums in enumerate(sent_nums):
                seen_so_far.update(snums)
                if needed <= seen_so_far:
                    return g
            return None
        for g, snums in enumerate(sent_nums):
            if _subsequence_in(nums, snums):
                return g
        return None

    cwords = [w for w in _words_of(val) if len(w) >= 2 and w not in _STOP_WORDS]
    if not cwords:
        return None
    for g, sw in enumerate(sent_words):
        if all(_word_matches(w, sw) for w in cwords):
            return g
    return None
