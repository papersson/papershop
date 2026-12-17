"""Word-picture agreement checks decided from the staged timeline.

Four checks verify that what the narration says and what the picture shows agree, using the
same staged timelines and renderer helpers (`stage.presence`, `stage._rendered_opacity`,
`stage._label_words`, `stage._part_words`, `pictures.figure.moment`) that the visibility
refusals use:

- `unshown_value`: a spoken written figure (decimal, sign, unit, or 2+ digits) or spelled-out
  decimal not visibly on screen during its sentence is refused in `make` and `redo`; number
  words and single unsigned unitless non-decimal digits stay lint-only.
- `named_offscreen`: a cast member's standing name is spoken while neither that member nor its
  name appears visibly on screen during the sentence; refused in `make` and `redo`.
- `lit_empty_label` (widened here): lighting a visible drawing part shaped as an empty text
  container (bracket, pill, rounded box, or tag) with no words yet is refused in `make` and
  `redo` and reported in `film lint`.
- `shown_unnamed`: a standing-named member, a value-carrying hidden part, or a displayed value
  becomes visible before the narration first names it (lint-only).
- `wordless_part`: a drawing (`cast/*.txt`) or figure (`cast/*.svg`) part shaped to hold words
  is visible at some point in the film yet never holds words or a value (lint-only).
- `wordless_label`: a drawing member declaring a `label` is visible in a chapter while its label
  shows no words in every sentence of that chapter in which the member is visible (refused in
  `make` and `redo`), or is empty for a whole sentence before a value arrives later in the chapter
  (lint only). Windows and code blocks are never findings.
- `lost_value`: for chapter N > 1 when chapter N-1 exists, a part of a drawing member that held a
  value in chapter N-1's last sentence showing that member is empty when chapter N first shows the
  member while writing a value to at least one other part of it (controlled by `LOST_VALUE_LINT_ONLY`).
- Stated-step checks (`STATED_IDS`, controlled by `STATED_REFUSALS` for refusal vs lint-only):
  currently all lint-only (`STATED_REFUSALS` is empty) — `bare_sentence`, `exit_only`,
  `unchanged_picture`, `held_picture`, `unshown_arithmetic`, `absent_member`,
  `step_without_motion`, `loose_step_word`, and `unlit_numbered_part`.
- Additional lint-only checks: `small_subject` (lit subject narrower than `share.WIDTH_FLOOR`
  and lower than `share.HEIGHT_FLOOR` across consecutive sentences) and `spoken_letter`
  (narrated standalone single letters in a letter list or after `letter`/`letters`/`spelled`/`spell`).

These checks live in their own module outside `film/pictures/stage.py` (which is part of
`folder.FRAMES_CODE` and invalidates render caches).
"""
from __future__ import annotations

import sys
import types as _types
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from typing import TYPE_CHECKING, override

from .. import cast, story
from ..pictures import stage

from . import containers as _mod_containers
from . import numbers as _mod_numbers
from . import screen as _mod_screen
from . import stated as _mod_stated
from . import types as _mod_types
from . import values as _mod_values
from .containers import (
    _RectInfo as _RectInfo,
    _docking_targets as _docking_targets,
    _docking_targets_of as _docking_targets_of,
    _drawing_part_container_kind as _drawing_part_container_kind,
    _drawing_part_ever_holds_words as _drawing_part_ever_holds_words,
    _figure_part_container_kind as _figure_part_container_kind,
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
    wordless_part as wordless_part,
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
    _NON_NOUN_AFTER as _NON_NOUN_AFTER,
    _NON_QUANTITY_PREFIX_WORDS as _NON_QUANTITY_PREFIX_WORDS,
    _ODDS_DENOM_PAT as _ODDS_DENOM_PAT,
    _ODDS_NUM_PAT as _ODDS_NUM_PAT,
    _ODDS_SPAN_RE as _ODDS_SPAN_RE,
    _ORDER_LABELS as _ORDER_LABELS,
    _PHONE_SPAN_RE as _PHONE_SPAN_RE,
    _PRONOUN_ONE_AFTER as _PRONOUN_ONE_AFTER,
    _PRONOUN_ONE_BEFORE as _PRONOUN_ONE_BEFORE,
    _QUOTE_OR_TERM_SPAN_RE as _QUOTE_OR_TERM_SPAN_RE,
    _SCALES as _SCALES,
    _SCALE_SUFFIXES as _SCALE_SUFFIXES,
    _SCREEN_NUM_RE as _SCREEN_NUM_RE,
    _SCREEN_QUANT_RE as _SCREEN_QUANT_RE,
    _SCREEN_WORD_FRAC_RE as _SCREEN_WORD_FRAC_RE,
    _SEP_UNIT_AFTER_RE as _SEP_UNIT_AFTER_RE,
    _SIGN_WORDS as _SIGN_WORDS,
    _SLASHED_SPAN_RE as _SLASHED_SPAN_RE,
    _SPOKEN_TOKEN_RE as _SPOKEN_TOKEN_RE,
    _SpokenTok as _SpokenTok,
    _TEENS as _TEENS,
    _TENS as _TENS,
    _UNITS as _UNITS,
    _UNIT_SPECS as _UNIT_SPECS,
    _UNIT_WORDS as _UNIT_WORDS,
    _VERSION_SPAN_RE as _VERSION_SPAN_RE,
    _VULGAR_FRACTIONS as _VULGAR_FRACTIONS,
    _WORD_RE as _WORD_RE,
    _approx_quantum as _approx_quantum,
    _binary_byte_match as _binary_byte_match,
    _build_attached_unit_pattern as _build_attached_unit_pattern,
    _canon as _canon,
    _counts_following_noun as _counts_following_noun,
    _digit_count as _digit_count,
    _direction_texts as _direction_texts,
    _is_approx_intro as _is_approx_intro,
    _is_bare_year as _is_bare_year,
    _is_ordering_label as _is_ordering_label,
    _is_prefixed_non_quantity as _is_prefixed_non_quantity,
    _is_pronoun_one as _is_pronoun_one,
    _is_set_aside as _is_set_aside,
    _is_terminating_fraction as _is_terminating_fraction,
    _lookup_unit as _lookup_unit,
    _match_spoken_to_screen as _match_spoken_to_screen,
    _next_word as _next_word,
    _non_refusal_spans as _non_refusal_spans,
    _overlaps_any as _overlaps_any,
    _parse_digit_token as _parse_digit_token,
    _parse_dot_rest as _parse_dot_rest,
    _parse_point_frac as _parse_point_frac,
    _parse_word_int as _parse_word_int,
    _peek_sep_unit as _peek_sep_unit,
    _prev_raw_word as _prev_raw_word,
    _prev_word as _prev_word,
    _screen_shows_spoken as _screen_shows_spoken,
    _unit_after as _unit_after,
    _val_matches as _val_matches,
    extract_screen_numbers as extract_screen_numbers,
    extract_screen_quantities as extract_screen_quantities,
    film_data_values as film_data_values,
    is_refusal_value as is_refusal_value,
    is_spoken_value as is_spoken_value,
    parse_spoken_numbers as parse_spoken_numbers,
    plan_x_numbers as plan_x_numbers,
    refusal_values as refusal_values,
    spoken_values as spoken_values,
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
)
from .stated import (
    _ABSENT_CLAUSE_RE as _ABSENT_CLAUSE_RE,
    _ABSENT_STOP_WORDS as _ABSENT_STOP_WORDS,
    _ARITH_BINARY_OP_RE as _ARITH_BINARY_OP_RE,
    _ARITH_OP_RE as _ARITH_OP_RE,
    _A_NON_ARTICLE_NEXT as _A_NON_ARTICLE_NEXT,
    _COORD_PAIR_RE as _COORD_PAIR_RE,
    _DOING_VERB_RE as _DOING_VERB_RE,
    _EACH_NOUN_STEP_RE as _EACH_NOUN_STEP_RE,
    _EXIT_EXCUSE_RE as _EXIT_EXCUSE_RE,
    _EXPLICIT_STEP_RE as _EXPLICIT_STEP_RE,
    _GENERIC_ID_WORDS as _GENERIC_ID_WORDS,
    _ID_TOKEN_EXPAND as _ID_TOKEN_EXPAND,
    _INTRO_HEAD_RE as _INTRO_HEAD_RE,
    _LEADING_SHAPE_WORDS as _LEADING_SHAPE_WORDS,
    _LETTER_BOUND_L as _LETTER_BOUND_L,
    _LETTER_BOUND_R as _LETTER_BOUND_R,
    _LETTER_INTRO_RE as _LETTER_INTRO_RE,
    _LETTER_LIST_RE as _LETTER_LIST_RE,
    _LETTER_SEP as _LETTER_SEP,
    _LETTER_SINGLE as _LETTER_SINGLE,
    _LETTER_TOK_RE as _LETTER_TOK_RE,
    _LETTER_UNIT as _LETTER_UNIT,
    _MULTI_CLAUSE_RE as _MULTI_CLAUSE_RE,
    _NEXT_WORD_RE as _NEXT_WORD_RE,
    _NUM_ATOM_PAT as _NUM_ATOM_PAT,
    _NUM_WORD_SET as _NUM_WORD_SET,
    _RATIO_TIMES_RE as _RATIO_TIMES_RE,
    _REFERRING_DET as _REFERRING_DET,
    _REFERRING_HEAD as _REFERRING_HEAD,
    _REST_VERB_RE as _REST_VERB_RE,
    _SCREEN_ARITH_OP_RE as _SCREEN_ARITH_OP_RE,
    _SEQUENCE_IDIOM_RE as _SEQUENCE_IDIOM_RE,
    _SEQUENCE_STEP_RE as _SEQUENCE_STEP_RE,
    _SINGLE_NEGATED_ACTION_RE as _SINGLE_NEGATED_ACTION_RE,
    _SMALL_NUM_PAT as _SMALL_NUM_PAT,
    _SMALL_NUM_WORDS as _SMALL_NUM_WORDS,
    _SPOKEN_NUM_WORD as _SPOKEN_NUM_WORD,
    _SPOKEN_PART_NUM_RE as _SPOKEN_PART_NUM_RE,
    _STATED_MIN_WORDS as _STATED_MIN_WORDS,
    _UNCHANGED_LEAD as _UNCHANGED_LEAD,
    _VAR_A_EQUALS_RE as _VAR_A_EQUALS_RE,
    _VAR_A_IS_NUM_RE as _VAR_A_IS_NUM_RE,
    _VAR_LET_A_RE as _VAR_LET_A_RE,
    _VAR_OF_A_RE as _VAR_OF_A_RE,
    _VAR_OP_A_RE as _VAR_OP_A_RE,
    _absent_exempt_span as _absent_exempt_span,
    _actor_visible_before as _actor_visible_before,
    _arith_example_expr as _arith_example_expr,
    _direction_change_key as _direction_change_key,
    _distinct_substantive_changes as _distinct_substantive_changes,
    _example_direction as _example_direction,
    _exit_who as _exit_who,
    _extract_letter_tokens as _extract_letter_tokens,
    _frame_is_unchanged as _frame_is_unchanged,
    _has_arith_op as _has_arith_op,
    _has_authored_non_hold as _has_authored_non_hold,
    _has_stated_content as _has_stated_content,
    _is_accent_or_lift as _is_accent_or_lift,
    _is_article_or_pronoun_tail as _is_article_or_pronoun_tail,
    _is_binary_sign_op as _is_binary_sign_op,
    _is_card_covered as _is_card_covered,
    _is_excused_part_mention as _is_excused_part_mention,
    _is_hold_dir as _is_hold_dir,
    _is_resting_revert as _is_resting_revert,
    _leading_role_phrase as _leading_role_phrase,
    _member_numbered_stems as _member_numbered_stems,
    _member_or_figure_visible_at as _member_or_figure_visible_at,
    _pose_light_key as _pose_light_key,
    _resting_revert_who as _resting_revert_who,
    _sentence_authored_non_hold as _sentence_authored_non_hold,
    _speaks_bare_a as _speaks_bare_a,
    _targeted_parts as _targeted_parts,
    _targeted_parts_for_sentence as _targeted_parts_for_sentence,
    absent_member as absent_member,
    bare_sentence as bare_sentence,
    exit_only as exit_only,
    held_picture as held_picture,
    loose_step_word as loose_step_word,
    small_subject as small_subject,
    spoken_letter as spoken_letter,
    step_without_motion as step_without_motion,
    unchanged_picture as unchanged_picture,
    unlit_numbered_part as unlit_numbered_part,
    unshown_arithmetic as unshown_arithmetic,
)
from .types import (
    LINT_ONLY_SYNC_IDS as LINT_ONLY_SYNC_IDS,
    LOST_VALUE_LINT_ONLY as LOST_VALUE_LINT_ONLY,
    STATED_IDS as STATED_IDS,
    STATED_REFUSALS as STATED_REFUSALS,
    SYNC_IDS as SYNC_IDS,
    SentenceTextsDict as SentenceTextsDict,
    SyncFinding as SyncFinding,
    SyncRule as SyncRule,
    TextSourceDict as TextSourceDict,
    VALUE_BEAT_LEAD as VALUE_BEAT_LEAD,
    VIS_FLOOR as VIS_FLOOR,
    _NUMBERED_PART_RE as _NUMBERED_PART_RE,
    _STATED_LINT_DESCS as _STATED_LINT_DESCS,
)
from .values import (
    _ABSENCE_RE as _ABSENCE_RE,
    _CLAUSE_SPLIT_RE as _CLAUSE_SPLIT_RE,
    _COMMON_ONE_WORD_NAMES as _COMMON_ONE_WORD_NAMES,
    _COMPOUND_EXPR_RE as _COMPOUND_EXPR_RE,
    _NAME_TOK_RE as _NAME_TOK_RE,
    _NameMatch as _NameMatch,
    _NameToken as _NameToken,
    _OwnerKind as _OwnerKind,
    _STOP_WORDS as _STOP_WORDS,
    _allow_early as _allow_early,
    _clause_spans as _clause_spans,
    _cue_for_span as _cue_for_span,
    _example_target as _example_target,
    _exempt_match_indices as _exempt_match_indices,
    _figure_as_digits as _figure_as_digits,
    _first_spoken_index as _first_spoken_index,
    _is_plural_of as _is_plural_of,
    _name_tokens as _name_tokens,
    _owner_shows_value_in as _owner_shows_value_in,
    _owner_texts_at as _owner_texts_at,
    _part_shows_value_in as _part_shows_value_in,
    _phrase_in_words as _phrase_in_words,
    _resolve_name_matches as _resolve_name_matches,
    _says_name as _says_name,
    _spoken_num_seq as _spoken_num_seq,
    _subsequence_in as _subsequence_in,
    _visible_part_for_actor as _visible_part_for_actor,
    _word_matches as _word_matches,
    _words_of as _words_of,
    named_offscreen as named_offscreen,
    shown_unnamed as shown_unnamed,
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
    """Return every word-picture refusal on a single staged chapter (`unshown_value`, `named_offscreen`,
    empty-container `lit_empty_label`, whole-chapter `wordless_label`, `lost_value` when enabled and
    `prev_seen` is supplied, and any stated-step check enabled in `STATED_REFUSALS`), sorted by line number."""
    from ..lint import Seen as _Seen

    s = _Seen(plan, chapter, timeline, drawings, 0.0, list(spoken) if spoken is not None else None)
    sent_lines = _sentence_lines(text) if text is not None else {}
    refusals: list[story.Refusal] = []

    uv_findings = unshown_value([s])
    for f in uv_findings:
        if f.lint_only:
            continue
        line = sent_lines.get(f.sentence - 1, f.sentence)
        reason = f"{f.says}; {f.fix}" if f.fix else f.says
        refusals.append(story.Refusal(line, reason, "unshown_value"))

    for f in named_offscreen([s]):
        if f.lint_only:
            continue
        line = sent_lines.get(f.sentence - 1, f.sentence)
        reason = f"{f.says}; {f.fix}" if f.fix else f.says
        refusals.append(story.Refusal(line, reason, "named_offscreen"))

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

    if STATED_REFUSALS:
        ch_texts: dict[int, str] | None = {chapter.n: text} if text is not None else None
        stated_checks: tuple[tuple[SyncRule, Callable[[Sequence[Seen]], list[SyncFinding]]], ...] = (
            ("exit_only", exit_only),
            ("unchanged_picture", lambda ss: unchanged_picture(ss, chapter_texts=ch_texts)),
            ("unshown_arithmetic", unshown_arithmetic),
            ("absent_member", absent_member),
            ("step_without_motion", step_without_motion),
            ("unlit_numbered_part", unlit_numbered_part),
        )
        uv_by_sent: dict[int, set[Decimal]] = {}
        if "unshown_arithmetic" in STATED_REFUSALS:
            for uv in uv_findings:
                if not uv.lint_only:
                    for sn in parse_spoken_numbers(uv.who):
                        uv_by_sent.setdefault(uv.sentence, set()).add(sn.value)
        for rid, check_fn in stated_checks:
            if rid not in STATED_REFUSALS:
                continue
            for f in check_fn([s]):
                if f.lint_only:
                    continue
                if rid == "unshown_arithmetic" and "bare operands" not in f.says:
                    miss_vals = {sn.value for sn in parse_spoken_numbers(f.who)}
                    if miss_vals and miss_vals <= uv_by_sent.get(f.sentence, set()):
                        continue
                line = sent_lines.get(f.sentence - 1, f.sentence)
                reason = f"{f.says}; {f.fix}" if f.fix else f.says
                refusals.append(story.Refusal(line, reason, rid))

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
    want = SYNC_IDS if rules is None else (rules & SYNC_IDS)
    found: list[SyncFinding] = []
    if "unshown_value" in want:
        found.extend(unshown_value(seens))
    if "named_offscreen" in want:
        found.extend(named_offscreen(seens))
    if "shown_unnamed" in want:
        found.extend(shown_unnamed(seens))
    if "wordless_part" in want:
        found.extend(wordless_part(seens))
    if "wordless_label" in want:
        found.extend(wordless_label(seens))
    if "lost_value" in want:
        found.extend(lost_value(seens))
    if "bare_sentence" in want:
        found.extend(bare_sentence(seens))
    if "exit_only" in want:
        found.extend(exit_only(seens))
    if "unchanged_picture" in want:
        found.extend(unchanged_picture(seens, chapter_texts=chapter_texts))
    if "held_picture" in want:
        found.extend(held_picture(seens, chapter_texts=chapter_texts))
    if "unshown_arithmetic" in want:
        found.extend(unshown_arithmetic(seens))
    if "absent_member" in want:
        found.extend(absent_member(seens))
    if "step_without_motion" in want:
        found.extend(step_without_motion(seens))
    if "loose_step_word" in want:
        found.extend(loose_step_word(seens))
    if "unlit_numbered_part" in want:
        found.extend(unlit_numbered_part(seens))
    if "small_subject" in want:
        found.extend(small_subject(seens))
    if "spoken_letter" in want:
        found.extend(spoken_letter(seens))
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


_SUBMODULES: tuple[_types.ModuleType, ...] = (_mod_types, _mod_numbers, _mod_screen, _mod_values, _mod_containers, _mod_stated)
_SUBMODULE_NAMES: frozenset[str] = frozenset({"types", "numbers", "screen", "values", "containers", "stated"})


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
