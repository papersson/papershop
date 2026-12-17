"""The order of work: plan, fan out, assemble, announce (DESIGN.md, "The path").

A build graph on asyncio: each step starts the moment what it needs exists, and nothing else waits.
Model calls and the voice block on other processes, so they run in threads; the frames bring their own
process pool. Every step's start and end goes to times.jsonl with the steps it waited for, so the
path the film waited on can be walked back from its last step.
"""
from __future__ import annotations

import atexit as atexit
import os as os
import sys
import types as _types
from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor
from typing import override

from .. import (
    cast as cast,
    figure as figure,
    folder as folder,
    judge as judge,
    lint as lint,
    screens as screens,
    sound as sound,
    story as story,
    sync as sync,
    taste as taste,
    words as words,
    writers as writers,
)
from ..folder import Folder as Folder
from ..pictures import frames as frames, stage as stage

from . import build as _mod_build
from . import cli as _mod_cli
from . import drafting as _mod_drafting
from . import polish as _mod_polish
from . import session as _mod_session
from . import workflows as _mod_workflows
from .build import (
    ValidationTimeout as ValidationTimeout,
    _AllAttemptsRefused as _AllAttemptsRefused,
    _DeadlineState as _DeadlineState,
    _RefusedDrafts as _RefusedDrafts,
    _VALIDATION_DEADLINE as _VALIDATION_DEADLINE,
    _build_frames as _build_frames,
    _build_refused_chapter as _build_refused_chapter,
    _build_sound as _build_sound,
    _built_chapter_ref as _built_chapter_ref,
    _cached_drawing_readonly as _cached_drawing_readonly,
    _chapter_inputs as _chapter_inputs,
    _diff_inputs as _diff_inputs,
    _direction_key as _direction_key,
    _estimate_sentence as _estimate_sentence,
    _estimate_spoken as _estimate_spoken,
    _fit_card_line as _fit_card_line,
    _format_shortfalls as _format_shortfalls,
    _hash_part as _hash_part,
    _input_diff as _input_diff,
    _is_hold as _is_hold,
    _is_type as _is_type,
    _load_chapters_into_film as _load_chapters_into_film,
    _materialize_spoken as _materialize_spoken,
    _parse_meta_shortfalls as _parse_meta_shortfalls,
    _pic_input_digests as _pic_input_digests,
    _placeholder_card_text as _placeholder_card_text,
    _placeholder_card_timeline as _placeholder_card_timeline,
    _produce_chapter as _produce_chapter,
    _read_chapter_attempts_from_disk as _read_chapter_attempts_from_disk,
    _refusal_records_for as _refusal_records_for,
    _remaining as _remaining,
    _run_bounded as _run_bounded,
    _sound_input_digests as _sound_input_digests,
    _stage_call as _stage_call,
    _stage_prev_chapter as _stage_prev_chapter,
    _validate_candidate as _validate_candidate,
    _window_geometry as _window_geometry,
    chapter as chapter,
    check_facts as check_facts,
    drawing_digest as drawing_digest,
    effective_look as effective_look,
    finish as finish,
    inspect_film as inspect_film,
    render as render,
    sheet as sheet,
    sound_key as sound_key,
    staged as staged,
    still as still,
    warm as warm,
    window_sizes as window_sizes,
)
from .cli import main as main
from .drafting import (
    Lints as Lints,
    _REAL_LINTS_ANSWER as _REAL_LINTS_ANSWER,
    _call_chapter as _call_chapter,
    _call_plan as _call_plan,
    change_of as change_of,
    findings_of as findings_of,
    fresh as fresh,
    grow as grow,
    lost as lost,
    once_more as once_more,
    places as places,
    shown as shown,
    summary as summary,
    uses as uses,
    warning as warning,
)
from .polish import (
    ScopedRedoResult as ScopedRedoResult,
    _QcLintItem as _QcLintItem,
    _QcRoundOutcome as _QcRoundOutcome,
    _SENTENCE_RANGE_RE as _SENTENCE_RANGE_RE,
    _ScreenSpec as _ScreenSpec,
    _beat_reuse_report as _beat_reuse_report,
    _beat_svgs_equal as _beat_svgs_equal,
    _format_lint_repair_line as _format_lint_repair_line,
    _format_not_clean_line as _format_not_clean_line,
    _format_qc_round_line as _format_qc_round_line,
    _inspect_chapter_async as _inspect_chapter_async,
    _lint_chapter_in_memory as _lint_chapter_in_memory,
    _new_qc_lint as _new_qc_lint,
    _preexisting_chapter_refusals as _preexisting_chapter_refusals,
    _print_qc_wallclock as _print_qc_wallclock,
    _qc_lint_items as _qc_lint_items,
    _qc_loop_chapter as _qc_loop_chapter,
    _qc_notes_for_sentences as _qc_notes_for_sentences,
    _qc_rounds as _qc_rounds,
    _refresh_chapters_after_qc as _refresh_chapters_after_qc,
    _scoped_length_lint_lines as _scoped_length_lint_lines,
    _seens_for_lost_value as _seens_for_lost_value,
    _snapshot_pre_edit_stage as _snapshot_pre_edit_stage,
    _spoken_word_count as _spoken_word_count,
    _staged_for_qc as _staged_for_qc,
    _sure_fault_dicts as _sure_fault_dicts,
    _validate_qc_args as _validate_qc_args,
    parse_sentence_range as parse_sentence_range,
    qc as qc,
    redo_sentences as redo_sentences,
    resolve_sentence_scope as resolve_sentence_scope,
)
from .session import (
    DRAIN_TIMEOUT as DRAIN_TIMEOUT,
    DRAWER as DRAWER,
    DRAWING_FLOOR_48 as DRAWING_FLOOR_48,
    EXIT_NOT_CLEAN as EXIT_NOT_CLEAN,
    FILM_WIDE as FILM_WIDE,
    Film as Film,
    FindingKey as FindingKey,
    KINDS as KINDS,
    LATE as LATE,
    PLACEHOLDER_CARD_SECONDS as PLACEHOLDER_CARD_SECONDS,
    QC_REWRITE_DEADLINE as QC_REWRITE_DEADLINE,
    QC_REWRITE_REPAIRS as QC_REWRITE_REPAIRS,
    Reading as Reading,
    STANDBY as STANDBY,
    Speaker as Speaker,
    SpeechContext as SpeechContext,
    SpeechKey as SpeechKey,
    VALIDATE_WAIT as VALIDATE_WAIT,
    WRITERS as WRITERS,
    _LIVE_ELEVEN as _LIVE_ELEVEN,
    _LIVE_LOCK as _LIVE_LOCK,
    _LocalOptions as _LocalOptions,
    _POLISH_LOCK as _POLISH_LOCK,
    _accepts_kw as _accepts_kw,
    _append_polish_log as _append_polish_log,
    _draw_cast_from_disk as _draw_cast_from_disk,
    _drawing_in_memory as _drawing_in_memory,
    _every as _every,
    _first as _first,
    _leave as _leave,
    _live_eleven as _live_eleven,
    _ready_drawings as _ready_drawings,
    _resolved as _resolved,
    drawing as drawing,
    folder_floor as folder_floor,
    folder_of as folder_of,
    folder_voice as folder_voice,
    from_disk as from_disk,
    given_up as given_up,
    log as log,
    output as output,
    refused as refused,
    say as say,
    stop as stop,
    voice_of as voice_of,
    ways_of as ways_of,
    with_ways as with_ways,
)
from .workflows import make as make, redo as redo


_SUBMODULES: tuple[_types.ModuleType, ...] = (_mod_session, _mod_build, _mod_drafting, _mod_polish, _mod_workflows, _mod_cli)
_SUBMODULE_NAMES: frozenset[str] = frozenset({"session", "build", "drafting", "polish", "workflows", "cli"})


class _MakeFacade(_types.ModuleType):
    """Forward monkeypatch.setattr(make, ...) to owning submodules transparently."""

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


sys.modules[__name__].__class__ = _MakeFacade
