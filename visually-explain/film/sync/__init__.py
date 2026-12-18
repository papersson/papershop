"""Word-picture agreement checks decided from the staged timeline.

Five deterministic checks verify exact invariants between narration and staged frames using the
same timelines and renderer helpers (`stage.presence`, `stage._rendered_opacity`,
`stage._label_words`, `stage._part_words`, `pictures.figure.moment`) that the visibility
refusals use:

- `unshown_value`: a spoken written figure (decimal, sign, unit, scale, or 2+ digits),
  spelled-out decimal, or dotted digit run not visibly on screen during its sentence is refused
  in `make` and `redo`; ambiguous quantity conversions stay lint-only.
- `lit_empty_label` (widened here via `lit_empty_container_faults`): lighting a visible drawing
  part shaped as an empty text container (bracket, pill, rounded box, or tag) with no words yet
  is refused in `make` and `redo` and reported in `film lint`.
- `wordless_label`: a drawing member declaring a `label` is visible in a chapter while its label
  shows no words in every sentence of that chapter in which the member is visible (refused in
  `make` and `redo`), or is empty for a whole sentence before a value arrives later in the chapter
  (lint only). Windows and code blocks are never findings.
- `lost_value`: for chapter N > 1 when chapter N-1 exists, a part of a drawing member that held a
  value in chapter N-1's last sentence showing that member is empty when chapter N first shows the
  member while writing a value to at least one other part of it (controlled by `LOST_VALUE_LINT_ONLY`).
- `small_subject`: lit subject narrower than `share.WIDTH_FLOOR` and lower than `share.HEIGHT_FLOOR`
  across consecutive sentences (lint-only).

These checks live in their own package outside `film/pictures/stage/` (which is part of
`folder.FRAMES_CODE` and invalidates render caches).
"""
from __future__ import annotations

import sys
import types as _types
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, override

from .. import cast, story
from ..pictures import stage

from . import containers as _mod_containers
from . import numbers as _mod_numbers
from . import screen as _mod_screen
from . import types as _mod_types
from . import values as _mod_values
from .containers import (
    _RectInfo as _RectInfo,
    _docking_targets_of as _docking_targets_of,
    _drawing_part_container_kind as _drawing_part_container_kind,
    _first_label_value_in as _first_label_value_in,
    _is_axis_aligned as _is_axis_aligned,
    _is_axis_stem as _is_axis_stem,
    _is_inside_rect as _is_inside_rect,
    _is_numbered_sibling as _is_numbered_sibling,
    _is_pointed_tag_polygon as _is_pointed_tag_polygon,
    _is_u_bracket as _is_u_bracket,
    _parse_points as _parse_points,
    _part_values_in_sentence as _part_values_in_sentence,
    _rect_container_kind as _rect_container_kind,
    _tag_container_kind as _tag_container_kind,
    _written_parts_in_sentence as _written_parts_in_sentence,
    lit_empty_container_faults as lit_empty_container_faults,
    lost_value as lost_value,
    wordless_label as wordless_label,
)
from .numbers import (
    Quantity as Quantity,
    SpokenNumber as SpokenNumber,
    _APPROX_INTRO_RE as _APPROX_INTRO_RE,
    _ATTACHED_UNIT_PAT as _ATTACHED_UNIT_PAT,
    _BINARY_BYTE_SCALES as _BINARY_BYTE_SCALES,
    _CLOCK_SPAN_RE as _CLOCK_SPAN_RE,
    _DIGIT_WORD as _DIGIT_WORD,
    _MatchResult as _MatchResult,
    _NON_QUANTITY_PREFIX_WORDS as _NON_QUANTITY_PREFIX_WORDS,
    _ODDS_DENOM_PAT as _ODDS_DENOM_PAT,
    _ODDS_NUM_PAT as _ODDS_NUM_PAT,
    _ODDS_SPAN_RE as _ODDS_SPAN_RE,
    _PHONE_SPAN_RE as _PHONE_SPAN_RE,
    _PLURAL_BEFORE_S as _PLURAL_BEFORE_S,
    _QUOTE_OR_TERM_SPAN_RE as _QUOTE_OR_TERM_SPAN_RE,
    _SCALE_SUFFIXES as _SCALE_SUFFIXES,
    _SCREEN_NUM_RE as _SCREEN_NUM_RE,
    _SCREEN_QUANT_RE as _SCREEN_QUANT_RE,
    _SCREEN_WORD_FRAC_RE as _SCREEN_WORD_FRAC_RE,
    _SEP_UNIT_AFTER_RE as _SEP_UNIT_AFTER_RE,
    _SIGN_WORDS as _SIGN_WORDS,
    _SLASHED_SPAN_RE as _SLASHED_SPAN_RE,
    _SPACED_MINUS_BEFORE_RE as _SPACED_MINUS_BEFORE_RE,
    _SPOKEN_TOKEN_RE as _SPOKEN_TOKEN_RE,
    _SpokenTok as _SpokenTok,
    _UNIT_SPECS as _UNIT_SPECS,
    _VERSION_SPAN_RE as _VERSION_SPAN_RE,
    _VULGAR_FRACTIONS as _VULGAR_FRACTIONS,
    _WORD_RE as _WORD_RE,
    _approx_quantum as _approx_quantum,
    _binary_byte_match as _binary_byte_match,
    _build_attached_unit_pattern as _build_attached_unit_pattern,
    _canon as _canon,
    _digit_count as _digit_count,
    _is_approx_intro as _is_approx_intro,
    _is_bare_year as _is_bare_year,
    _is_prefixed_non_quantity as _is_prefixed_non_quantity,
    _is_set_aside as _is_set_aside,
    _is_terminating_fraction as _is_terminating_fraction,
    _lookup_unit as _lookup_unit,
    _match_spoken_to_screen as _match_spoken_to_screen,
    _non_refusal_spans as _non_refusal_spans,
    _overlaps_any as _overlaps_any,
    _parse_digit_token as _parse_digit_token,
    _parse_dot_rest as _parse_dot_rest,
    _parse_point_frac as _parse_point_frac,
    _peek_sep_unit as _peek_sep_unit,
    _prev_raw_word as _prev_raw_word,
    _screen_shows_spoken as _screen_shows_spoken,
    _unit_after as _unit_after,
    _val_matches as _val_matches,
    extract_screen_numbers as extract_screen_numbers,
    extract_screen_quantities as extract_screen_quantities,
    is_refusal_value as is_refusal_value,
    parse_spoken_numbers as parse_spoken_numbers,
    refusal_values as refusal_values,
)
from .screen import (
    _SentRef as _SentRef,
    _film_sentences as _film_sentences,
    _member_exited_before as _member_exited_before,
    _member_visible_at as _member_visible_at,
    _part_visible_at as _part_visible_at,
    _screen_texts_at as _screen_texts_at,
    _sentence_samples as _sentence_samples,
    _visible_text_entries_at as _visible_text_entries_at,
    _visible_texts_at as _visible_texts_at,
    sentence_texts as sentence_texts,
    small_subject as small_subject,
)
from .types import (
    LINT_ONLY_SYNC_IDS as LINT_ONLY_SYNC_IDS,
    LOST_VALUE_LINT_ONLY as LOST_VALUE_LINT_ONLY,
    SYNC_IDS as SYNC_IDS,
    SentenceTextsDict as SentenceTextsDict,
    SyncFinding as SyncFinding,
    SyncRule as SyncRule,
    TextSourceDict as TextSourceDict,
    VIS_FLOOR as VIS_FLOOR,
    _NUMBERED_PART_RE as _NUMBERED_PART_RE,
)
from .values import (
    _COMPOUND_EXPR_RE as _COMPOUND_EXPR_RE,
    _STOP_WORDS as _STOP_WORDS,
    _cue_for_span as _cue_for_span,
    _example_target as _example_target,
    _figure_as_digits as _figure_as_digits,
    _first_spoken_index as _first_spoken_index,
    _spoken_num_seq as _spoken_num_seq,
    _subsequence_in as _subsequence_in,
    _visible_part_for_actor as _visible_part_for_actor,
    _word_matches as _word_matches,
    _words_of as _words_of,
    unshown_value as unshown_value,
)

if TYPE_CHECKING:
    from .. import words
    from ..lint import FindingDict, Seen


# Entry points -----------------------------------------------------------------------------------

def _sentence_lines(text: str) -> dict[int, int]:
    """Map 0-based sentence index in chapter text to 1-based line number of its `S ` line."""
    out: dict[int, int] = {}
    sent_idx = -1
    for line_no, raw in enumerate(text.splitlines(), 1):
        if raw.strip().startswith("S "):
            sent_idx += 1
            out[sent_idx] = line_no
    return out

def chapter_refusals(
    timeline: stage.Timeline,
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: Sequence[words.Spoken] | None = None,
    *,
    text: str | None = None,
    prev_seen: Seen | None = None,
) -> list[story.Refusal]:
    """Return every word-picture refusal on a single staged chapter (`unshown_value`, empty-container
    `lit_empty_label`, whole-chapter `wordless_label`, and `lost_value` when enabled and `prev_seen`
    is supplied), sorted by line number."""
    from ..lint import Seen as _Seen

    s = _Seen(plan, chapter, timeline, drawings, 0.0, list(spoken) if spoken is not None else None)
    sent_lines = _sentence_lines(text) if text is not None else {}
    refusals: list[story.Refusal] = []

    for f in unshown_value([s]):
        if f.lint_only:
            continue
        line = sent_lines.get(f.sentence - 1, f.sentence)
        reason = f"{f.says}; {f.fix}" if f.fix else f.says
        refusals.append(story.Refusal(line, reason, "unshown_value"))

    for _, line, _, _, reason in lit_empty_container_faults(timeline, chapter, plan, drawings, spoken, text=text):
        refusals.append(story.Refusal(line, reason, "lit_empty_label"))

    for f in wordless_label([s]):
        if f.lint_only:
            continue
        line = sent_lines.get(f.sentence - 1, f.sentence)
        reason = f"{f.says}; {f.fix}" if f.fix else f.says
        refusals.append(story.Refusal(line, reason, "wordless_label"))

    if prev_seen is not None and chapter.n == prev_seen.ch.n + 1:
        prev_offset = len(prev_seen.ch.sentences)
        for f in lost_value([prev_seen, s]):
            if f.lint_only:
                continue
            local_idx = f.sentence - 1 - prev_offset
            line = sent_lines.get(local_idx, local_idx + 1)
            reason = f"{f.says}; {f.fix}" if f.fix else f.says
            refusals.append(story.Refusal(line, reason, "lost_value"))

    refusals.sort(key=lambda r: (r.line, r.id))
    return refusals

def check_chapter(
    timeline: stage.Timeline,
    chapter: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: Sequence[words.Spoken] | None = None,
    *,
    text: str | None = None,
    prev_seen: Seen | None = None,
) -> None:
    """Refuse a staged chapter that fails any word-picture refusal check."""
    refusals = chapter_refusals(timeline, chapter, plan, drawings, spoken, text=text, prev_seen=prev_seen)
    if refusals:
        raise story.Refusal.combine(refusals)

def check_film(
    seens: Sequence[Seen],
    *,
    chapter: int | None = None,
    rules: frozenset[str] | None = None,
    chapter_texts: Mapping[int, str] | None = None,
) -> list[SyncFinding]:
    """Run selected (or all) word-picture checks over a whole staged film, optionally filtered to one chapter."""
    del chapter_texts
    want = SYNC_IDS if rules is None else (rules & SYNC_IDS)
    found: list[SyncFinding] = []
    if "unshown_value" in want:
        found.extend(unshown_value(seens))
    if "wordless_label" in want:
        found.extend(wordless_label(seens))
    if "lost_value" in want:
        found.extend(lost_value(seens))
    if "small_subject" in want:
        found.extend(small_subject(seens))
    if chapter is not None:
        found = [f for f in found if f.chapter == chapter]
    return sorted(found)

def findings(
    seens: Sequence[Seen],
    only: int | None = None,
    rules: frozenset[str] | None = None,
) -> list[FindingDict]:
    """Word-picture findings as `lint.FindingDict`s, numbered film-wide like `lint.findings`."""
    return [f.as_dict() for f in check_film(seens, chapter=only, rules=rules)]


_SUBMODULES: tuple[_types.ModuleType, ...] = (_mod_types, _mod_numbers, _mod_screen, _mod_values, _mod_containers)
_SUBMODULE_NAMES: frozenset[str] = frozenset({"types", "numbers", "screen", "values", "containers"})


class _SyncFacade(_types.ModuleType):
    """Forward monkeypatch.setattr(sync, ...) to owning submodules transparently."""

    @override
    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        if not (name.startswith("__") and name.endswith("__")) and name not in _SUBMODULE_NAMES:
            for sub in _SUBMODULES:
                if name in sub.__dict__:
                    setattr(sub, name, value)

    @override
    def __delattr__(self, name: str) -> None:
        super().__delattr__(name)
        if not (name.startswith("__") and name.endswith("__")) and name not in _SUBMODULE_NAMES:
            for sub in _SUBMODULES:
                if name in sub.__dict__:
                    delattr(sub, name)


sys.modules[__name__].__class__ = _SyncFacade
