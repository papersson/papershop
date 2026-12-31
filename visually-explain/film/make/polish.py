"""QC polish loops and scoped sentence redo."""
from __future__ import annotations

import asyncio
import collections
import dataclasses
import hashlib
import json
import math
import re
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import NoReturn

from .. import cast, folder, lint, qc as qc_, screens, spill as spill_, story, words, writers
from ..direction import Direction
from ..folder import Folder
from ..pictures import frames, stage

from .build import (
    _built_chapter_ref,
    _cached_drawing_readonly,
    _input_diff,
    _is_type,
    _load_chapters_into_film,
    _pic_input_digests,
    _placeholder_card_timeline,
    _produce_chapter,
    _run_bounded,
    _sound_input_digests,
    _stage_call,
    _stage_prev_chapter,
    _validate_candidate,
    chapter,
    check_facts,
    finish,
    warm,
    window_sizes,
)
from .drafting import once_more
from .session import (
    Film,
    QC_REWRITE_DEADLINE,
    QC_REWRITE_REPAIRS,
    Speaker,
    WRITERS,
    _accepts_kw,
    _append_polish_log,
    _draw_cast_from_disk,
    _drawing_in_memory,
    _every,
    _first,
    _ready_drawings,
    _resolved,
    folder_floor,
    folder_of,
    folder_voice,
    from_disk,
    log,
    refused,
    say,
)


type _ScreenSpec = list[tuple[str, str, list[str], dict[str, object] | None]]

def _validate_qc_args(qc_on: bool, qc_rounds: int, listen: bool) -> tuple[bool, str | None]:
    if qc_rounds < 0:
        raise SystemExit(f"film: --qc-rounds must be 0 or greater, got {qc_rounds}")
    run_qc = qc_on or qc_rounds > 0
    return run_qc, (qc_.require_agy() if listen else None)

async def _staged_for_qc(
    film: Film,
    n: int,
    ch: story.Chapter,
) -> tuple[stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]]:
    """Return `(timeline, drawings, spoken)` for chapter `n`, reusing the timeline just staged when possible."""
    cached = film.chapter_staged.get(n)
    if cached is not None and cached[0] == ch:
        return cached[1], dict(cached[2]), list(cached[3])
    assert film.plan is not None and film.look is not None
    if not ch.sentences and ch.cards:
        tl_card = _placeholder_card_timeline(ch.cards[0][1], film.look, film.text_min)
        film.chapter_staged[n] = (ch, tl_card, {}, [])
        return tl_card, {}, []
    got, spoken, _, _ = film.chapter_ready[n]
    drawings = {i: d for i, (_, d) in got.items()}
    every = film.every if (film.every and film.plan.screens) else ()
    tl = await asyncio.to_thread(
        _stage_call,
        ch,
        film.plan,
        drawings,
        spoken,
        film.look,
        every,
        film.text_min,
        allow_shortfall=True,
    )
    film.chapter_staged[n] = (ch, tl, dict(drawings), list(spoken))
    return tl, dict(drawings), list(spoken)

async def _inspect_chapter_async(
    film: Film,
    ch: story.Chapter,
    tl: stage.Timeline,
    drawings: dict[str, cast.Drawing],
    spoken: list[words.Spoken],
    *,
    request: str,
    audience: str | None,
    round_n: int,
    listen: bool,
    agy_bin: str | None,
) -> qc_.QcReport:
    """Run QC (and in parallel the `agy` listener when `--listen` is on) for one chapter."""
    if not listen:
        return await asyncio.to_thread(
            qc_.qc_chapter,
            ch,
            tl,
            drawings,
            request=request,
            audience=audience,
            spoken=spoken,
            round_n=round_n,
        )
    t0 = time.monotonic()
    video = film.f / f"ch{ch.n}.mp4"
    primary, listener = await asyncio.gather(
        asyncio.to_thread(
            qc_.qc_chapter,
            ch,
            tl,
            drawings,
            request=request,
            audience=audience,
            spoken=spoken,
            round_n=round_n,
        ),
        asyncio.to_thread(
            qc_.listen_chapter,
            ch,
            tl,
            video,
            request=request,
            audience=audience,
            round_n=round_n,
            agy_bin=agy_bin,
        ),
    )
    return qc_.merge_reports(primary, listener, seconds=time.monotonic() - t0)

@dataclasses.dataclass(frozen=True)
class _QcLintItem:
    """One chapter-level lint finding tracked across a QC rewrite round."""
    key: tuple[str, str]
    sentence: int  # 1-based sentence number in chapter
    rule: str
    who: str
    says: str
    fix: str

    @property
    def desc(self) -> str:
        return f"s{self.sentence}: {self.says}"

    @property
    def message(self) -> str:
        return f"{self.says}; {self.fix}" if self.fix else self.says

def _spoken_word_count(ch: story.Chapter) -> int:
    """Total spoken word count across every sentence of `ch`."""
    return sum(len(s.words) for s in ch.sentences)

def _scoped_length_lint_lines(ch: story.Chapter, pace: float) -> list[str]:
    """Lint-only lines when a scoped note leaves chapter or beat spoken words outside limits."""
    (lo_words, hi_words), (prompt_lo, prompt_hi), beat_limit = story.word_limits(pace)
    lines: list[str] = []
    total = _spoken_word_count(ch)
    if not lo_words <= total <= hi_words:
        lines.append(
            f"film: chapter {ch.n} now has {total} spoken words "
            f"(a chapter is {prompt_lo} to {prompt_hi}): lint only for a scoped note"
        )
    for b_idx in range(len(ch.beats)):
        said = sum(len(s.words) for s in ch.sentences if s.beat == b_idx)
        if said > beat_limit:
            lines.append(
                f"film: chapter {ch.n} beat {b_idx + 1} now has {said} spoken words "
                f"(a beat has at most {beat_limit}): lint only for a scoped note"
            )
    return lines

def _qc_lint_items(
    plan: story.Plan,
    ch: story.Chapter,
    tl: stage.Timeline,
    drawings: Mapping[str, object],
    spoken: list[words.Spoken],
    voice: words.VoiceConfig,
    text_min: int,
) -> list[_QcLintItem]:
    """Chapter-level lint findings keyed by `(rule, who)` for deciding whether a QC round added new lint."""
    real: dict[str, cast.Drawing] = {k: d for k, d in drawings.items() if isinstance(d, cast.Drawing)}
    if len(real) != len(drawings):
        return []
    seen = lint.Seen(plan, ch, tl, real, 0.0, spoken, voice, text_min=text_min)
    return [
        _QcLintItem(
            key=(f.rule, f.who),
            sentence=f.sentence + 1,
            rule=f.rule,
            who=f.who,
            says=f.says,
            fix=f.fix,
        )
        for f in lint.check(seen)
        if f.rule != "words"
    ]

def _new_qc_lint(
    was: Sequence[_QcLintItem],
    now: Sequence[_QcLintItem],
) -> list[_QcLintItem]:
    """Findings present in `now` that `was` did not already have (counted as multisets)."""
    left = collections.Counter(item.key for item in was)
    out: list[_QcLintItem] = []
    for item in now:
        if left[item.key]:
            left[item.key] -= 1
        else:
            out.append(item)
    return out

async def _lint_chapter_in_memory(
    film: Film,
    n: int,
    ch: story.Chapter,
    plan_now: story.Plan,
    *,
    seen_out: list[lint.Seen] | None = None,
) -> list[_QcLintItem]:
    """Stage `ch` in memory and return its chapter-level lint items without rendering video."""
    assert film.look is not None
    look = film.look
    cand_plan = (
        story.trimmed(plan_now, [story.named(ch)], text_min=film.text_min)
        if len(plan_now.heads) == 1
        else plan_now
    )
    ids = sorted(story.named(ch) & set(cand_plan.cast))
    ready = film.chapter_ready.get(n)
    ready_got = ready[0] if ready is not None else {}
    drawings: dict[str, object] = {}
    for cid in ids:
        if cid in ready_got:
            drawings[cid] = ready_got[cid][1]
        elif cid in cand_plan.screens:
            drawings[cid] = screens.drawing(cand_plan.screens[cid])
        else:
            key = (cand_plan.cast[cid], cand_plan.look)
            task = film.drawings.get(key)
            if task is not None:
                _, d_val = await task
                drawings[cid] = d_val
            else:
                drawn_p = film.f / f"cast/{cid}.txt"
                if drawn_p.is_file():
                    drawings[cid] = await asyncio.to_thread(
                        _drawing_in_memory, film.f, drawn_p.read_text(), cand_plan.cast[cid],
                    )
                else:
                    return []
    real: dict[str, cast.Drawing] = {k: d for k, d in drawings.items() if isinstance(d, cast.Drawing)}
    if len(real) != len(ids):
        return []
    pairs = film.speaker.pairs(ch)
    spoken = list(await asyncio.gather(*(film.say(n, t, p) for t, p in pairs)))
    every = (
        (tuple(c for s in ch.sentences for c in s.changes) if len(cand_plan.heads) == 1 else film.every)
        if cand_plan.screens
        else ()
    )
    tl = await asyncio.to_thread(
        _stage_call,
        ch,
        cand_plan,
        dict(real),
        spoken,
        look,
        every,
        film.text_min,
        allow_shortfall=True,
    )
    if seen_out is not None:
        seen_out.append(lint.Seen(cand_plan, ch, tl, dict(real), 0.0, list(spoken), film.voice, text_min=film.text_min))
    return await asyncio.to_thread(
        _qc_lint_items, cand_plan, ch, tl, real, spoken, film.voice, film.text_min,
    )

def _sure_fault_dicts(report: qc_.QcReport) -> list[dict[str, object]]:
    """Serialize a QC report's sure faults as `{sentence, kind, says}` dicts for `polish.jsonl`."""
    return [
        {
            "sentence": flt.sentence,
            "kind": flt.category,
            "says": flt.what,
        }
        for flt in report.faults
        if flt.sure
    ]

@dataclasses.dataclass(frozen=True)
class _QcRoundOutcome:
    """Summary of one executed QC rewrite round for a chapter."""
    chapter: int
    round: int
    sure_before: int
    sure_after: int | None
    kept: bool
    sentences_changed: tuple[int, ...]
    seconds: float
    dropped: int = 0

def _format_qc_round_line(outcome: _QcRoundOutcome) -> str:
    """Format one closing summary line for `film qc --rounds N`."""
    after_txt = "?" if outcome.sure_after is None else str(outcome.sure_after)
    status = "kept" if outcome.kept else "not kept"
    sents = ", ".join(str(s) for s in outcome.sentences_changed) if outcome.sentences_changed else "none"
    drop_part = f", dropped: {outcome.dropped}" if outcome.dropped > 0 else ""
    return (
        f"qc: chapter {outcome.chapter} round {outcome.round}: "
        f"sure {outcome.sure_before} -> {after_txt}, {status}, "
        f"sentences changed: {sents}{drop_part}, {outcome.seconds:.1f} s"
    )

def _format_lint_repair_line(
    chapter_n: int,
    round_idx: int,
    sentences_changed: Sequence[int],
    clean: bool,
    seconds: float,
) -> str:
    """Format one summary line for a lint repair pass inside a QC round."""
    status = "clean" if clean else "not clean"
    sents = ", ".join(str(s) for s in sentences_changed) if sentences_changed else "none"
    return (
        f"qc: chapter {chapter_n} round {round_idx} lint_repair: "
        f"{status}, sentences changed: {sents}, {seconds:.1f} s"
    )

async def _qc_loop_chapter(
    film: Film,
    n: int,
    ch: story.Chapter,
    ref: folder.ChapterRef,
    *,
    request: str,
    audience: str | None,
    max_rounds: int,
    listen: bool,
    agy_bin: str | None,
    after_step: object,
    command: folder.Command,
    concurrent_chapters: bool,
    round_outcomes: list[_QcRoundOutcome] | None = None,
) -> tuple[story.Chapter, folder.ChapterRef, list[qc_.QcReport], object, bool]:
    """Run QC on chapter `n` and up to `max_rounds` scoped rewrite rounds (0 for report only).

    Sure faults that name a sentence are grouped into scoped notes (merging same/adjacent sentences
    up to 3 sentences per run, splitting longer runs) and applied one after another through
    `redo_sentences`. Each note's splice is linted before rendering; new lint findings on sentences
    it changed go back once as a scoped lint repair pass, and a note whose new lint findings are
    not cleared is dropped alone (restoring its sentences byte for byte) while the round's other
    notes stay. Sure faults naming no sentence are counted, printed, and not sent; likely faults
    are never sent. Lint runs before QC so a round that lint would reject does not pay for a QC
    run. A round is kept only when sure faults strictly decrease and lint finds nothing new;
    otherwise the chapter is restored byte for byte and another round is tried while rounds remain.
    Every round and lint repair pass appends a row to `polish.jsonl` and keeps `qc.jsonl` and
    `faults.txt` current.
    """
    chapter_reports: list[qc_.QcReport] = []
    cur_ch = ch
    cur_ref = ref
    changed = False

    tl1, draw1, sp1 = await _staged_for_qc(film, n, cur_ch)
    t_qc1: asyncio.Task[qc_.QcReport] = film.start_step(
        f"ch{n} qc 1",
        lambda: _inspect_chapter_async(
            film,
            cur_ch,
            tl1,
            draw1,
            sp1,
            request=request,
            audience=audience,
            round_n=1,
            listen=listen,
            agy_bin=agy_bin,
        ),
        [after_step],
        meta={"cached": False, "reason": "qc round 1"},
    )
    cur_report = await t_qc1
    last_step: object = t_qc1

    if not cur_report.ok:
        rec_rep = dataclasses.replace(cur_report, notes_sent=(), kept=None)
        chapter_reports.append(rec_rep)
        await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_rep])
        return cur_ch, cur_ref, chapter_reports, last_step, changed

    if max_rounds <= 0:
        rec_rep = dataclasses.replace(cur_report, notes_sent=(), kept=True)
        chapter_reports.append(rec_rep)
        await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_rep])
        return cur_ch, cur_ref, chapter_reports, last_step, changed

    scoped_notes, unnamed_sure = qc_.scoped_notes_for(cur_report, max_sentence=len(cur_ch.sentences))
    if unnamed_sure > 0:
        say(qc_.format_unnamed_sure(unnamed_sure))
    if not scoped_notes:
        rec_rep = dataclasses.replace(cur_report, notes_sent=(), kept=True)
        chapter_reports.append(rec_rep)
        await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_rep])
        return cur_ch, cur_ref, chapter_reports, last_step, changed

    rec_rep = dataclasses.replace(cur_report, notes_sent=tuple(sn.note for sn in scoped_notes), kept=True)
    chapter_reports.append(rec_rep)
    await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_rep])
    cur_report = rec_rep

    for round_idx in range(1, max_rounds + 1):
        round_t0 = time.monotonic()
        round_notes = scoped_notes
        round_unnamed = unnamed_sure
        notes_payload: list[dict[str, object]] = [
            {"sentences": [sn.start, sn.end], "note": sn.note}
            for sn in round_notes
        ]
        snap = await asyncio.to_thread(film.f.snapshot_chapter, n)
        prev_plan = film.plan
        prev_ready = film.chapter_ready.get(n)
        prev_sizes = film.chapter_sizes.get(n)
        prev_shortfalls = film.chapter_shortfalls.get(n)
        prev_staged = film.chapter_staged.get(n)
        prev_frame_build = film.chapter_frame_build.get(n)
        prev_ch = cur_ch
        prev_ref = cur_ref
        prev_words: int = _spoken_word_count(prev_ch)

        assert prev_plan is not None
        tl_before, draw_before, sp_before = await _staged_for_qc(film, n, prev_ch)
        lint_before = await asyncio.to_thread(
            _qc_lint_items, prev_plan, prev_ch, tl_before, draw_before, sp_before, film.voice, film.text_min,
        )

        keep_cast: frozenset[str] = (
            frozenset(f"{cid}.txt" for cid in prev_plan.cast)
            | frozenset(f"{fid}.svg" for fid in prev_plan.figures)
            if concurrent_chapters
            else frozenset()
        )

        def _should_restore_plan(plan_changed_flag: bool) -> bool:
            return (
                plan_changed_flag
                or (not concurrent_chapters and film.plan is not prev_plan)
                or len(prev_plan.heads) == 1
            )

        def _restore_state(restore_plan_flag: bool) -> None:
            if restore_plan_flag:
                film.plan = prev_plan
            if prev_ready is not None:
                film.chapter_ready[n] = prev_ready
            else:
                film.chapter_ready.pop(n, None)
            if prev_sizes is not None:
                film.chapter_sizes[n] = prev_sizes
            else:
                film.chapter_sizes.pop(n, None)
            if prev_shortfalls is not None:
                film.chapter_shortfalls[n] = prev_shortfalls
            else:
                film.chapter_shortfalls.pop(n, None)
            if prev_staged is not None:
                film.chapter_staged[n] = prev_staged
            else:
                film.chapter_staged.pop(n, None)
            if prev_frame_build is not None:
                film.chapter_frame_build[n] = prev_frame_build
            else:
                film.chapter_frame_build.pop(n, None)

        def _restore_sync(plan_changed_flag: bool) -> None:
            restore_plan_flag = _should_restore_plan(plan_changed_flag)
            film.f.restore_chapter(
                snap,
                restore_plan=restore_plan_flag,
                restore_cast=True,
                keep_cast=keep_cast,
            )
            _restore_state(restore_plan_flag)

        async def _restore(plan_changed_flag: bool) -> None:
            restore_plan_flag = _should_restore_plan(plan_changed_flag)
            await asyncio.to_thread(
                film.f.restore_chapter,
                snap,
                restore_plan=restore_plan_flag,
                restore_cast=True,
                keep_cast=keep_cast,
            )
            _restore_state(restore_plan_flag)

        plan_changed = False
        redo_err: list[BaseException] = []
        type _RedoOut = tuple[
            story.Chapter, folder.ChapterRef, set[int], int, int, list[str], list[str], list[dict[str, object]],
        ]
        t_redo: asyncio.Task[_RedoOut | None] | None = None
        t_next_qc: asyncio.Task[qc_.QcReport] | None = None

        async def _do_redo(
            notes_arg: tuple[qc_.ScopedNote, ...] = round_notes,
            start_ch: story.Chapter = prev_ch,
            start_ref: folder.ChapterRef = prev_ref,
        ) -> _RedoOut | None:
            nonlocal plan_changed
            try:
                round_deadline = time.monotonic() + QC_REWRITE_DEADLINE
                shift = 0
                skipped = 0
                dropped = 0
                changed_sents: set[int] = set()
                skip_reasons: list[str] = []
                drop_reasons: list[str] = []
                round_spill: list[dict[str, object]] = []
                working_ch = start_ch
                working_bytes = (film.f / f"ch{n}.txt").read_bytes()
                working_seen: lint.Seen | None = lint.Seen(
                    prev_plan, prev_ch, tl_before, dict(draw_before), 0.0, list(sp_before),
                    film.voice, text_min=film.text_min,
                )
                cur_sent_count = len(start_ch.sentences)

                for sn in notes_arg:
                    left_s = round_deadline - time.monotonic()
                    if left_s <= 0.0:
                        skipped += 1
                        skip_reasons.append(f"timed out after {QC_REWRITE_DEADLINE:.0f} s")
                        continue
                    target_start = sn.start + shift
                    target_end = sn.end + shift
                    if not (1 <= target_start <= target_end <= cur_sent_count):
                        skipped += 1
                        skip_reasons.append(
                            f"sentence range {target_start}-{target_end} out of bounds for {cur_sent_count} sentences"
                        )
                        continue
                    note_prev_bytes = working_bytes
                    note_prev_ch = working_ch
                    note_prev_seen = working_seen
                    note_prev_sent_count = cur_sent_count
                    qc_lines = [
                        f"- s{flt.sentence} ({flt.time:.1f}s, {flt.category}, sure): {flt.what}"
                        + (f" — {flt.note}" if flt.note else "")
                        for flt in sn.faults
                    ]
                    res = await redo_sentences(
                        film.f.root,
                        n,
                        (target_start, target_end),
                        sn.note,
                        qc=False,
                        film=film,
                        command=command,
                        join_film=False,
                        render_chapter=False,
                        log_polish=False,
                        print_beats=False,
                        qc_notes_override="\n".join(qc_lines),
                        max_writers=1,
                        hedge=False,
                        overall_deadline=left_s,
                        max_repairs=QC_REWRITE_REPAIRS,
                    )
                    if not res.kept:
                        skipped += 1
                        if res.reason is not None and res.reason:
                            skip_reasons.append(res.reason)
                        continue
                    if not res.changed:
                        continue

                    after_note_ch = res.chapter
                    after_note_bytes = (film.f / f"ch{n}.txt").read_bytes()
                    after_note_count = len(after_note_ch.sentences)
                    note_delta = after_note_count - note_prev_sent_count
                    note_end_after = max(target_start, target_end + note_delta)

                    cur_plan = film.plan
                    assert cur_plan is not None
                    note_seen_box: list[lint.Seen] = []
                    note_lint = await _lint_chapter_in_memory(
                        film, n, after_note_ch, cur_plan, seen_out=note_seen_box,
                    )
                    note_after_seen: lint.Seen | None = note_seen_box[-1] if note_seen_box else None
                    new_note_lint = _new_qc_lint(lint_before, note_lint)
                    if new_note_lint:
                        fixable_by_sent: dict[int, list[_QcLintItem]] = {}
                        for item in new_note_lint:
                            if target_start <= item.sentence <= note_end_after:
                                fixable_by_sent.setdefault(item.sentence, []).append(item)

                        cand_ch = after_note_ch
                        cand_bytes = after_note_bytes
                        cand_sent_count = after_note_count
                        remaining_lint = new_note_lint

                        if fixable_by_sent:
                            repair_t0 = time.monotonic()
                            repair_shift = 0
                            repair_changed: set[int] = set()
                            for orig_sent in sorted(fixable_by_sent):
                                rep_left = round_deadline - time.monotonic()
                                if rep_left <= 0.0:
                                    break
                                rep_target = orig_sent + repair_shift
                                if not (1 <= rep_target <= cand_sent_count):
                                    continue
                                sent_items = fixable_by_sent[orig_sent]
                                lint_note = "; ".join(dict.fromkeys(it.message for it in sent_items))
                                rep_res = await redo_sentences(
                                    film.f.root,
                                    n,
                                    (rep_target, rep_target),
                                    lint_note,
                                    qc=False,
                                    film=film,
                                    command=command,
                                    join_film=False,
                                    render_chapter=False,
                                    log_polish=False,
                                    print_beats=False,
                                    qc_notes_override="",
                                    max_writers=1,
                                    hedge=False,
                                    overall_deadline=rep_left,
                                    max_repairs=QC_REWRITE_REPAIRS,
                                    repair_of_last=True,
                                )
                                if not rep_res.kept:
                                    continue
                                rep_new_count = len(rep_res.chapter.sentences)
                                rep_delta = rep_new_count - cand_sent_count
                                rep_end_after = max(rep_target, rep_target + rep_delta)
                                if rep_res.changed:
                                    repair_changed.update(range(rep_target, rep_end_after + 1))
                                repair_shift += rep_delta
                                cand_sent_count = rep_new_count
                                cand_ch = rep_res.chapter
                                cand_bytes = (film.f / f"ch{n}.txt").read_bytes()

                            if repair_changed:
                                rep_plan = film.plan
                                assert rep_plan is not None
                                rep_seen_box: list[lint.Seen] = []
                                repaired_lint = await _lint_chapter_in_memory(
                                    film, n, cand_ch, rep_plan, seen_out=rep_seen_box,
                                )
                                if rep_seen_box:
                                    note_after_seen = rep_seen_box[-1]
                                remaining_lint = _new_qc_lint(lint_before, repaired_lint)
                            repair_clean = not remaining_lint
                            repair_elapsed = round(time.monotonic() - repair_t0, 3)
                            repair_changed_sorted = sorted(repair_changed)
                            _append_polish_log(film.f, {
                                "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "kind": "lint_repair",
                                "chapter": n,
                                "round": round_idx,
                                "sentences_changed": repair_changed_sorted,
                                "clean": repair_clean,
                                "seconds": repair_elapsed,
                                "words_before": _spoken_word_count(after_note_ch),
                                "words_after": _spoken_word_count(cand_ch),
                            })
                            say(_format_lint_repair_line(
                                n, round_idx, repair_changed_sorted, repair_clean, repair_elapsed,
                            ))

                        if remaining_lint:
                            folder.put(film.f / f"ch{n}.txt", note_prev_bytes)
                            working_ch = note_prev_ch
                            working_bytes = note_prev_bytes
                            cur_sent_count = note_prev_sent_count
                            dropped += 1
                            drop_reasons.append(remaining_lint[0].desc)
                            continue
                        after_note_ch = cand_ch
                        after_note_bytes = cand_bytes
                        after_note_count = cand_sent_count

                    total_delta = after_note_count - note_prev_sent_count
                    end_after_total = max(target_start, target_end + total_delta)
                    note_plan = film.plan if film.plan is not None else prev_plan
                    note_look = film.look if film.look is not None else cast.look(note_plan)
                    note_every_after = (
                        tuple(c for s in after_note_ch.sentences for c in s.changes)
                        if len(note_plan.heads) == 1
                        else film.every
                    )
                    note_diffs, note_spill_lines = await asyncio.to_thread(
                        spill_.compute_for_chapter,
                        film.f, note_plan, note_plan, note_prev_ch, after_note_ch, note_look,
                        film.voice, film.text_min, (target_start, target_end),
                        before_seen=note_prev_seen,
                        after_seen=note_after_seen,
                        before_text=note_prev_bytes.decode("utf-8"),
                        after_text=after_note_bytes.decode("utf-8"),
                        every_before=film.every,
                        every_after=note_every_after,
                    )
                    for spill_line in note_spill_lines:
                        say(spill_line)
                    round_spill.extend(spill_.row_dicts(note_diffs))
                    changed_sents.update(range(target_start, end_after_total + 1))
                    shift += total_delta
                    cur_sent_count = after_note_count
                    working_ch = after_note_ch
                    working_bytes = after_note_bytes
                    working_seen = note_after_seen

                if not changed_sents:
                    return (
                        working_ch, start_ref, changed_sents, skipped, dropped, skip_reasons, drop_reasons, round_spill,
                    )

                assert film.plan is not None
                plan_now = film.plan
                new_text = (film.f / f"ch{n}.txt").read_text()
                if (
                    len(plan_now.heads) == 1
                    and (left := story.trimmed(plan_now, [story.named(working_ch)], text_min=film.text_min)) is not plan_now
                ):
                    log({"what": "cast", "left out": story.left_out(plan_now, left)})
                    film.plan = left
                    film.f.write("plan.txt", story.plan_text(left))
                    plan_changed = True
                    plan_now = left
                new_ch = await check_facts(plan_now, working_ch)
                ids = sorted(story.named(new_ch) & set(plan_now.cast))
                pairs = film.speaker.pairs(new_ch)
                spoken_new = list(await asyncio.gather(*(film.say(n, t, p) for t, p in pairs)))
                for cid in ids:
                    if (plan_now.cast[cid], plan_now.look) not in film.drawings:
                        drawn_p = film.f / f"cast/{cid}.txt"
                        film.draw(plan_now.cast[cid], plan_now, drawn_p.read_text() if drawn_p.exists() else None)
                got_new = await film.cast_of(ids)
                t_noop_sp: asyncio.Task[list[words.Spoken]] = asyncio.create_task(_resolved(spoken_new))
                await t_noop_sp
                t_noop_ca: asyncio.Task[dict[str, tuple[str, cast.Drawing]]] = asyncio.create_task(_resolved(got_new))
                await t_noop_ca
                film.chapter_ready[n] = (got_new, spoken_new, t_noop_sp, t_noop_ca)
                sizes_new = (
                    window_sizes(plan_now, _every({n: (new_ch, new_text)}))
                    if len(plan_now.heads) == 1 or film.window_sizes is None
                    else film.window_sizes
                )
                ref_new = await _produce_chapter(
                    film, n, new_ch, got_new, spoken_new, t_noop_sp, t_noop_ca, sizes_new, record_steps=False,
                )
                return new_ch, ref_new, changed_sents, skipped, dropped, skip_reasons, drop_reasons, round_spill
            except (Exception, SystemExit) as exc:
                redo_err.append(exc)
                return None

        try:
            t_redo = film.start_step(
                f"ch{n} redo {round_idx}",
                _do_redo,
                [last_step],
                meta={"cached": False, "reason": f"qc round {round_idx} scoped rewrite"},
            )
            redo_res = await t_redo
            if redo_res is None or not redo_res[2]:
                await _restore(plan_changed)
                cur_ch, cur_ref = prev_ch, prev_ref
                skipped_n = redo_res[3] if redo_res is not None else len(round_notes)
                dropped_n = redo_res[4] if redo_res is not None else 0
                s_reasons = redo_res[5] if redo_res is not None else []
                d_reasons = redo_res[6] if redo_res is not None else []
                if redo_err:
                    why = _first(redo_err[0])
                elif d_reasons:
                    why = f"new lint finding ({d_reasons[0]})"
                elif s_reasons:
                    why = s_reasons[0]
                else:
                    why = "no sentences changed"
                elapsed_s = round(time.monotonic() - round_t0, 3)
                sure_before_list = _sure_fault_dicts(cur_report)
                _append_polish_log(film.f, {
                    "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "kind": "qc_round",
                    "chapter": n,
                    "round": round_idx,
                    "notes": notes_payload,
                    "sentences_changed": [],
                    "skipped": skipped_n,
                    "dropped": dropped_n,
                    "unnamed_sure": round_unnamed,
                    "sure_before": sure_before_list,
                    "sure_after": sure_before_list,
                    "sure_before_n": cur_report.sure_count,
                    "sure_after_n": cur_report.sure_count,
                    "kept": False,
                    "reason": why,
                    "seconds": elapsed_s,
                    "words_before": prev_words,
                    "words_after": prev_words,
                    "spill": [],
                })
                if round_outcomes is not None:
                    round_outcomes.append(
                        _QcRoundOutcome(
                            chapter=n,
                            round=round_idx,
                            sure_before=cur_report.sure_count,
                            sure_after=cur_report.sure_count,
                            kept=False,
                            sentences_changed=(),
                            seconds=elapsed_s,
                            dropped=dropped_n,
                        )
                    )
                rec_skip = qc_.QcReport(
                    chapter=n,
                    round=round_idx + 1,
                    checker="rewrite",
                    seconds=elapsed_s,
                    faults=(),
                    clean=(),
                    notes_sent=(),
                    kept=False,
                    error=why,
                )
                chapter_reports.append(rec_skip)
                await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_skip])
                if d_reasons and not redo_err:
                    say(
                        f"qc: chapter {n} round {round_idx} introduced new lint findings ({d_reasons[0]}); "
                        "restored previous version"
                    )
                else:
                    say(f"qc: chapter {n} round {round_idx} rewrite not kept ({why}); chapter stayed as it was")
                last_step = t_redo
                continue
            new_ch, new_ref, changed_sents, skipped_n, dropped_n, _, _, round_spill = redo_res
            if skipped_n > 0:
                noun = "note" if skipped_n == 1 else "notes"
                verb = "was" if skipped_n == 1 else "were"
                say(f"qc: chapter {n} round {round_idx}: {skipped_n} scoped {noun} could not be met and {verb} skipped")
            if dropped_n > 0:
                d_noun = "note" if dropped_n == 1 else "notes"
                d_verb = "was" if dropped_n == 1 else "were"
                say(
                    f"qc: chapter {n} round {round_idx}: {dropped_n} scoped {d_noun} "
                    f"raised new lint findings and {d_verb} dropped"
                )

            next_round = round_idx + 1
            tl_next, draw_next, sp_next = await _staged_for_qc(film, n, new_ch)
            assert film.plan is not None
            lint_after = await asyncio.to_thread(
                _qc_lint_items, film.plan, new_ch, tl_next, draw_next, sp_next, film.voice, film.text_min,
            )
            new_lint = _new_qc_lint(lint_before, lint_after)
            if new_lint:
                await _restore(plan_changed)
                cur_ch, cur_ref = prev_ch, prev_ref
                restore_why = f"new lint finding ({new_lint[0].desc})"
                elapsed_s = round(time.monotonic() - round_t0, 3)
                changed_sorted = sorted(changed_sents)
                _append_polish_log(film.f, {
                    "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "kind": "qc_round",
                    "chapter": n,
                    "round": round_idx,
                    "notes": notes_payload,
                    "sentences_changed": changed_sorted,
                    "skipped": skipped_n,
                    "dropped": dropped_n,
                    "unnamed_sure": round_unnamed,
                    "sure_before": _sure_fault_dicts(cur_report),
                    "sure_after": None,
                    "sure_before_n": cur_report.sure_count,
                    "sure_after_n": None,
                    "kept": False,
                    "reason": restore_why,
                    "seconds": elapsed_s,
                    "words_before": prev_words,
                    "words_after": prev_words,
                    "spill": [],
                })
                if round_outcomes is not None:
                    round_outcomes.append(
                        _QcRoundOutcome(
                            chapter=n,
                            round=round_idx,
                            sure_before=cur_report.sure_count,
                            sure_after=None,
                            kept=False,
                            sentences_changed=tuple(changed_sorted),
                            seconds=elapsed_s,
                            dropped=dropped_n,
                        )
                    )
                rec_lint_rej = qc_.QcReport(
                    chapter=n,
                    round=next_round,
                    checker="rewrite",
                    seconds=elapsed_s,
                    faults=(),
                    clean=(),
                    notes_sent=(),
                    kept=False,
                    error=restore_why,
                )
                chapter_reports.append(rec_lint_rej)
                await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_lint_rej])
                say(
                    f"qc: chapter {n} round {round_idx} introduced new lint findings ({new_lint[0].desc}); "
                    "restored previous version"
                )
                last_step = t_redo
                continue

            t_next_qc = film.start_step(
                f"ch{n} qc {next_round}",
                lambda: _inspect_chapter_async(
                    film,
                    new_ch,
                    tl_next,
                    draw_next,
                    sp_next,
                    request=request,
                    audience=audience,
                    round_n=next_round,
                    listen=listen,
                    agy_bin=agy_bin,
                ),
                [t_redo],
                meta={"cached": False, "reason": f"qc round {next_round}"},
            )
            after_report = await t_next_qc
            last_step = t_next_qc

            keep_round = qc_.should_keep(cur_report, after_report)
            if not keep_round:
                await _restore(plan_changed)
                cur_ch, cur_ref = prev_ch, prev_ref
                rec_after = dataclasses.replace(after_report, notes_sent=(), kept=False)
                chapter_reports.append(rec_after)
                await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_after])
                if not after_report.ok:
                    restore_why = f"qc failed ({after_report.error})"
                    say(f"qc: chapter {n} round {round_idx} qc failed ({after_report.error}); restored previous version")
                elif cur_report.complete and not after_report.complete:
                    restore_why = "qc incomplete"
                    say(f"qc: chapter {n} round {round_idx} qc incomplete; restored previous version")
                else:
                    restore_why = f"{after_report.sure_count} sure faults (was {cur_report.sure_count})"
                    say(
                        f"qc: chapter {n} round {round_idx} had {after_report.sure_count} sure faults "
                        f"(was {cur_report.sure_count}); restored previous version"
                    )
                elapsed_s = round(time.monotonic() - round_t0, 3)
                changed_sorted = sorted(changed_sents)
                sure_after_val: int | None = after_report.sure_count if after_report.ok else None
                sure_after_list: list[dict[str, object]] | None = (
                    _sure_fault_dicts(after_report) if after_report.ok else None
                )
                _append_polish_log(film.f, {
                    "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "kind": "qc_round",
                    "chapter": n,
                    "round": round_idx,
                    "notes": notes_payload,
                    "sentences_changed": changed_sorted,
                    "skipped": skipped_n,
                    "dropped": dropped_n,
                    "unnamed_sure": round_unnamed,
                    "sure_before": _sure_fault_dicts(cur_report),
                    "sure_after": sure_after_list,
                    "sure_before_n": cur_report.sure_count,
                    "sure_after_n": sure_after_val,
                    "kept": False,
                    "reason": restore_why,
                    "seconds": elapsed_s,
                    "words_before": prev_words,
                    "words_after": prev_words,
                    "spill": [],
                })
                if round_outcomes is not None:
                    round_outcomes.append(
                        _QcRoundOutcome(
                            chapter=n,
                            round=round_idx,
                            sure_before=cur_report.sure_count,
                            sure_after=sure_after_val,
                            kept=False,
                            sentences_changed=tuple(changed_sorted),
                            seconds=elapsed_s,
                            dropped=dropped_n,
                        )
                    )
                continue

            elapsed_s = round(time.monotonic() - round_t0, 3)
            changed_sorted = sorted(changed_sents)
            _append_polish_log(film.f, {
                "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "kind": "qc_round",
                "chapter": n,
                "round": round_idx,
                "notes": notes_payload,
                "sentences_changed": changed_sorted,
                "skipped": skipped_n,
                "dropped": dropped_n,
                "unnamed_sure": round_unnamed,
                "sure_before": _sure_fault_dicts(cur_report),
                "sure_after": _sure_fault_dicts(after_report),
                "sure_before_n": cur_report.sure_count,
                "sure_after_n": after_report.sure_count,
                "kept": True,
                "seconds": elapsed_s,
                "words_before": prev_words,
                "words_after": _spoken_word_count(new_ch),
                "spill": round_spill,
            })
            if round_outcomes is not None:
                round_outcomes.append(
                    _QcRoundOutcome(
                        chapter=n,
                        round=round_idx,
                        sure_before=cur_report.sure_count,
                        sure_after=after_report.sure_count,
                        kept=True,
                        sentences_changed=tuple(changed_sorted),
                        seconds=elapsed_s,
                        dropped=dropped_n,
                    )
                )

            more_rounds = round_idx < max_rounds
            if more_rounds:
                next_scoped, next_unnamed = qc_.scoped_notes_for(
                    after_report, max_sentence=len(new_ch.sentences),
                )
                if next_unnamed > 0:
                    say(qc_.format_unnamed_sure(next_unnamed))
            else:
                next_scoped, next_unnamed = (), 0
            rec_after = dataclasses.replace(
                after_report,
                notes_sent=tuple(sn.note for sn in next_scoped),
                kept=True,
            )
            await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_after])
        except BaseException:
            try:
                if t_redo is not None and not t_redo.done():
                    t_redo.cancel()
                    await asyncio.gather(t_redo, return_exceptions=True)
                if t_next_qc is not None and not t_next_qc.done():
                    t_next_qc.cancel()
                    await asyncio.gather(t_next_qc, return_exceptions=True)
            finally:
                _restore_sync(plan_changed)
            raise

        cur_ch, cur_ref = new_ch, new_ref
        changed = True
        chapter_reports.append(rec_after)
        cur_report = rec_after
        scoped_notes = next_scoped
        unnamed_sure = next_unnamed
        if not scoped_notes:
            break

    return cur_ch, cur_ref, chapter_reports, last_step, changed

async def _seens_for_lost_value(
    film: Film,
    done: Sequence[tuple[story.Chapter, folder.ChapterRef]],
) -> list[lint.Seen]:
    """Build `lint.Seen` objects for accepted chapters so `sync.lost_value` can inspect boundaries."""
    assert film.plan is not None
    seens: list[lint.Seen] = []
    start = 0.0
    for ch_n, (ch, _) in enumerate(done, 1):
        tl, drawings, spoken = await _staged_for_qc(film, ch_n, ch)
        seens.append(
            lint.Seen(film.plan, ch, tl, drawings, start, spoken, film.voice, text_min=film.text_min)
        )
        start += tl.seconds
    return seens

def _print_qc_wallclock(
    film: Film,
    t_without_qc: float,
    reports: Sequence[qc_.QcReport] = (),
    *,
    rounds: int = 0,
) -> None:
    """Print one closing line reporting wall-clock time added by QC (and per-chapter sure counts when rounds > 0)."""
    t_done = time.monotonic()
    join_info = film.steps.get("film")
    join_dur = 0.0 if (join_info is None or join_info[3]) else max(0.0, join_info[1] - join_info[0])
    total_s = max(0.0, t_done - film.f.t0)
    without_s = max(0.0, (t_without_qc - film.f.t0) + join_dur)
    added_s = max(0.0, total_s - without_s)
    changes = qc_.format_sure_changes(reports) if rounds > 0 else ""
    suffix = f"; {changes}" if changes else ""
    say(f"qc: added {added_s:.1f} s to wall-clock time (total {total_s:.1f} s, without qc {without_s:.1f} s){suffix}")

def _format_not_clean_line(
    refused_chapters: Mapping[int, folder.RefusedChapter],
    faults_path: Path,
) -> str:
    """Format the closing status line when `make` hands back a film with refused chapters."""
    parts: list[str] = []
    for ch_n in sorted(refused_chapters):
        rc = refused_chapters[ch_n]
        k = len(rc.refusals)
        noun = "refusal" if k == 1 else "refusals"
        if rc.kind == "placeholder_card":
            if k > 0:
                parts.append(f"chapter {ch_n} was replaced by a title card (no stageable attempt; {k} {noun})")
            else:
                parts.append(f"chapter {ch_n} was replaced by a title card (no stageable attempt)")
        else:
            parts.append(f"chapter {ch_n} was built from a refused attempt ({k} {noun})")
    return f"film: not clean: {'; '.join(parts)}, see {faults_path}"

async def _refresh_chapters_after_qc(
    film: Film,
    done: list[tuple[story.Chapter, folder.ChapterRef]],
) -> list[tuple[story.Chapter, folder.ChapterRef]]:
    """Re-produce all chapters after a kept QC rewrite so cross-chapter windows and figures stay aligned."""
    assert film.plan is not None
    film.every = tuple(
        c for ch_i, _ in done
        for s in ch_i.sentences
        for c in s.changes
    )
    sizes = window_sizes(film.plan, film.every)
    film.window_sizes = sizes
    refreshed = await asyncio.gather(*(
        _produce_chapter(
            film, k, ch_k, *film.chapter_ready[k],
            sizes, record_steps=False,
        )
        for k, (ch_k, _) in enumerate(done, 1)
    ))
    return [(ch_k, entry) for (ch_k, _), entry in zip(done, refreshed)]

_SENTENCE_RANGE_RE: re.Pattern[str] = re.compile(r"^\s*(\d+)(?:\s*-\s*(\d+))?\s*$")

def parse_sentence_range(spec: str) -> tuple[int, int]:
    """Parse a 1-based sentence span `'K'` or `'K-L'` into `(k_start, k_end)`."""
    m = _SENTENCE_RANGE_RE.match(spec)
    if not m:
        raise SystemExit(f"film: bad sentence range {spec!r}; use K or K-L with 1 <= K <= L")
    k_start = int(m.group(1))
    k_end = int(m.group(2)) if m.group(2) is not None else k_start
    if k_start < 1 or k_end < k_start:
        raise SystemExit(f"film: bad sentence range {spec!r}; use K or K-L with 1 <= K <= L")
    return k_start, k_end

def resolve_sentence_scope(
    root: Path,
    *,
    chapter: int | None = None,
    sentence: str | None = None,
    film_sentence: str | None = None,
) -> tuple[int, tuple[int, int]]:
    """Resolve `--chapter`/`--sentence` or `--film-sentence` into `(chapter_n, (local_k, local_l))`."""
    if sentence is not None and film_sentence is not None:
        raise SystemExit("film: use either --sentence or --film-sentence, not both")
    if sentence is None and film_sentence is None:
        raise SystemExit("film: give --sentence or --film-sentence")
    f = folder_of(root)
    floor = folder_floor(root)
    plan = f.plan(text_min=floor)
    n_chapters = len(plan.heads)
    refused_map = folder.read_refused(root)

    def _chapter_sentences_count(ch_n: int) -> int:
        rc = refused_map.get(ch_n)
        if rc is not None and rc.kind == "placeholder_card":
            return 0
        ch_text = (f / f"ch{ch_n}.txt").read_text()
        ch_obj = story.parse_chapter(
            ch_text, plan, ch_n, on_disk=True, text_min=floor, lenient=(rc is not None),
        )
        return len(ch_obj.sentences)

    if film_sentence is not None:
        g_start, g_end = parse_sentence_range(film_sentence)
        offset = 0
        spans: list[tuple[int, int, int]] = []
        for ch_n in range(1, n_chapters + 1):
            count = _chapter_sentences_count(ch_n)
            if count > 0:
                spans.append((ch_n, offset + 1, offset + count))
            offset += count
        total = offset
        if total == 0 or g_end > total:
            raise SystemExit(f"film: the film has sentences 1 to {total}; there is no {film_sentence}")
        c_start = next(ch_n for ch_n, lo, hi in spans if lo <= g_start <= hi)
        c_end = next(ch_n for ch_n, lo, hi in spans if lo <= g_end <= hi)
        if c_start != c_end:
            raise SystemExit(
                f"film: --film-sentence {film_sentence} spans chapters {c_start} and {c_end}; "
                "name sentences within one chapter"
            )
        if chapter is not None and chapter != c_start:
            raise SystemExit(
                f"film: --film-sentence {film_sentence} is in chapter {c_start}, not chapter {chapter}"
            )
        lo_ch = next(lo for ch_n, lo, _ in spans if ch_n == c_start)
        return c_start, (g_start - lo_ch + 1, g_end - lo_ch + 1)

    assert sentence is not None
    if chapter is None:
        raise SystemExit("film: --sentence requires --chapter")
    if not 1 <= chapter <= n_chapters:
        raise SystemExit(f"redo: the film has chapters 1 to {n_chapters}, not {chapter}")
    k_start, k_end = parse_sentence_range(sentence)
    ch_count = _chapter_sentences_count(chapter)
    if ch_count == 0:
        raise SystemExit(
            f"film: chapter {chapter} has no sentences (placeholder title card); "
            f"run whole-chapter redo: film redo --film {root} --chapter {chapter}"
        )
    if k_end > ch_count:
        raise SystemExit(
            f"film: chapter {chapter} has sentences 1 to {ch_count}; there is no {sentence}"
        )
    return chapter, (k_start, k_end)

@dataclasses.dataclass(frozen=True)
class ScopedRedoResult:
    """Outcome of a scoped sentence redo (`redo_sentences`), for Python callers and CLI."""
    changed: bool
    chapter: story.Chapter
    refusals: tuple[story.Refusal, ...]
    seconds: float
    kept: bool
    scope: str
    beats: tuple[dict[str, object], ...] = ()
    sha256_before: str = ""
    sha256_after: str = ""
    reason: str | None = None
    standing: tuple[story.Refusal, ...] = ()
    words_before: int = 0
    words_after: int = 0
    length_lint: tuple[str, ...] = ()
    spill: tuple[spill_.Difference, ...] = ()

def _qc_notes_for_sentences(f: Folder, n: int, k_start: int, k_end: int) -> str:
    """Format QC's last kept report words about sentences `k_start..k_end` of chapter `n`, or ''."""
    try:
        reports = qc_.read_reports(f)
    except Exception:
        return ""
    latest: qc_.QcReport | None = None
    for rep in reports:
        if rep.chapter == n and rep.ok and rep.kept is not False:
            latest = rep
    if latest is None:
        return ""
    lines: list[str] = []
    for fault in latest.faults:
        if fault.sentence is not None and k_start <= fault.sentence <= k_end:
            level = "sure" if fault.sure else "likely"
            line = f"- s{fault.sentence} ({fault.time:.1f}s, {fault.category}, {level}): {fault.what}"
            if fault.note:
                line += f" — {fault.note}"
            lines.append(line)
    return "\n".join(lines)

def _preexisting_chapter_refusals(
    film: Film,
    loop: asyncio.AbstractEventLoop,
    n: int,
    orig_text: str,
    orig_ch: story.Chapter,
    plan: story.Plan,
    every: Sequence[Direction],
    prev_seen: lint.Seen | None,
    pace: float,
    *,
    staged_out: list[lint.Seen] | None = None,
) -> frozenset[tuple[str, str, int]]:
    """Collect refusal keys already present on `orig_text` before splicing so pre-existing faults on
    untouched sentences do not falsely trigger 'cannot be met inside its sentences'."""
    keys: set[tuple[str, str, int]] = set()
    try:
        writers.kept(orig_text, plan, n, "", pace=pace, text_min=film.text_min, check_word_count=False)
    except story.Refusal as err:
        keys.update(writers.refusal_keys(err, orig_text))
    try:
        _validate_candidate(
            film, loop, n, orig_text, orig_ch, plan,
            every=every, allow_shortfall=True, prev_seen=prev_seen, staged_out=staged_out,
        )
    except story.Refusal as err:
        keys.update(writers.refusal_keys(err, orig_text))
    except Exception:
        pass
    return frozenset(keys)

def _snapshot_pre_edit_stage(
    f: Folder,
    plan: story.Plan,
    n: int,
    orig_ch: story.Chapter,
    look: cast.Look,
    voice: words.VoiceConfig,
    floor: int,
    every: Sequence[Direction],
) -> tuple[stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]] | None:
    """Best-effort read-only stage snapshot of the chapter before editing (using only cached speech
    and read-only drawings) so beat-reuse diagnostics can tell SVG changes apart from cache misses."""
    try:
        used = sorted(story.named(orig_ch) & set(plan.cast))
        drawings: dict[str, cast.Drawing] = {}
        for cid in used:
            if cid in plan.screens:
                drawings[cid] = screens.drawing(plan.screens[cid])
            elif (f / f"cast/{cid}.txt").is_file():
                drawings[cid] = _drawing_in_memory(f, (f / f"cast/{cid}.txt").read_text(), plan.cast[cid])
            else:
                return None
        speaker = Speaker(f, voice)
        spoken: list[words.Spoken] = []
        for t_text, prev_text in speaker.pairs(orig_ch):
            sp = speaker.cached(t_text, prev_text)
            if sp is None:
                return None
            spoken.append(sp)
        tl = _stage_call(
            orig_ch, plan, dict(drawings), spoken, look,
            every if (every and plan.screens) else (), floor, allow_shortfall=True,
        )
        return tl, drawings, spoken
    except Exception:
        return None

def _beat_svgs_equal(
    orig_ch: story.Chapter,
    prev_tl: stage.Timeline,
    prev_drawings: dict[str, cast.Drawing],
    new_ch: story.Chapter,
    new_tl: stage.Timeline,
    new_drawings: dict[str, cast.Drawing],
    beat_idx: int,
) -> bool | None:
    """Compare sampled frame SVGs of unchanged beat `beat_idx` relative to each sentence's start."""
    try:
        orig_sents = [i for i, s in enumerate(orig_ch.sentences) if s.beat == beat_idx]
        new_sents = [i for i, s in enumerate(new_ch.sentences) if s.beat == beat_idx]
        if len(orig_sents) != len(new_sents):
            return False
        prev_n = frames.frame_count(prev_tl)
        new_n = frames.frame_count(new_tl)
        for ok, nk in zip(orig_sents, new_sents):
            p_a, p_b = prev_tl.sentences[ok]
            n_a, n_b = new_tl.sentences[nk]
            p0 = max(0, min(prev_n - 1, round(p_a * frames.FPS)))
            p1 = max(p0 + 1, min(prev_n, round(p_b * frames.FPS)))
            n0 = max(0, min(new_n - 1, round(n_a * frames.FPS)))
            n1 = max(n0 + 1, min(new_n, round(n_b * frames.FPS)))
            if (p1 - p0) != (n1 - n0):
                return False
            span = p1 - p0
            offsets = sorted({0, span // 2, max(0, span - 1)})
            for off in offsets:
                if stage.frame(prev_tl, prev_drawings, p0 + off) != stage.frame(new_tl, new_drawings, n0 + off):
                    return False
        return True
    except Exception:
        return None

def _beat_reuse_report(
    ch: story.Chapter,
    tl: stage.Timeline | None,
    drawings: dict[str, cast.Drawing] | None,
    build_info: dict[str, object],
    k_start: int,
    k_end_new: int,
    changed: bool,
    orig_ch: story.Chapter,
    prev_stage: tuple[stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]] | None,
    prev_sizes: dict[str, dict[str, object]],
    new_sizes: dict[str, dict[str, object]],
) -> list[dict[str, object]]:
    """Build per-beat reuse lines from `_build_frames`'s own record of rendered frame ranges."""
    mode = str(build_info.get("mode", "chapter_cache"))
    raw_ranges = build_info.get("rendered_ranges", ())
    rendered_ranges: list[tuple[int, int]] = [
        (int(lo), int(hi))
        for lo, hi in (raw_ranges if isinstance(raw_ranges, (list, tuple)) else ())
    ]
    total_frames = frames.frame_count(tl) if tl is not None else 0
    starts = (
        [max(0, min(total_frames, round(a * frames.FPS))) for a, _ in tl.sentences]
        if tl is not None and tl.sentences
        else []
    )
    hold_end = (
        max(
            starts[-1],
            min(total_frames, math.ceil((tl.sentences[-1][1] + stage.HOLD) * frames.FPS - stage.EPS)),
        )
        if tl is not None and tl.sentences and starts
        else total_frames
    )

    rows: list[dict[str, object]] = []
    n_beats = len(ch.beats)
    for b in range(n_beats):
        beat_sents = [i + 1 for i, s in enumerate(ch.sentences) if s.beat == b]
        changed_in_beat = [idx for idx in beat_sents if k_start <= idx <= k_end_new] if changed else []
        if changed_in_beat:
            lo_s, hi_s = changed_in_beat[0], changed_in_beat[-1]
            span_txt = f"sentence {lo_s}" if lo_s == hi_s else f"sentences {lo_s}-{hi_s}"
            rows.append({
                "beat": b + 1,
                "status": "changed",
                "sentences": [lo_s, hi_s],
                "line": f"beat {b + 1}: changed ({span_txt})",
            })
            continue
        if not rendered_ranges or not beat_sents or tl is None or not starts:
            rows.append({
                "beat": b + 1,
                "status": "reused",
                "line": f"beat {b + 1}: unchanged, reused",
            })
            continue
        first_k = beat_sents[0] - 1
        last_k = beat_sents[-1] - 1
        beat_lo = 0 if b == 0 else starts[first_k]
        beat_hi = starts[last_k + 1] if (last_k + 1) < len(starts) else total_frames
        overlap = [(lo, hi) for lo, hi in rendered_ranges if lo < beat_hi and hi > beat_lo]
        if not overlap:
            rows.append({
                "beat": b + 1,
                "status": "reused",
                "line": f"beat {b + 1}: unchanged, reused",
            })
            continue
        if mode == "whole":
            why = "whole-chapter render"
        elif b == n_beats - 1 and all(lo >= hold_end for lo, _ in overlap):
            why = "alignment tail length changed"
        elif prev_stage is None or drawings is None:
            why = "not cached before redo"
        else:
            svgs_same = _beat_svgs_equal(
                orig_ch, prev_stage[0], prev_stage[1], ch, tl, drawings, b,
            )
            if svgs_same is True:
                why = "piece not in segment cache"
            elif prev_sizes != new_sizes:
                why = "window size changed"
            elif len(orig_ch.sentences) != len(ch.sentences) and any(
                _is_type(c) for idx in beat_sents for c in ch.sentences[idx - 1].changes
            ):
                why = "code typing seed shifted with sentence index"
            else:
                why = "stage layout or carryover state changed"
        rows.append({
            "beat": b + 1,
            "status": "rebuilt",
            "why": why,
            "line": f"beat {b + 1}: unchanged text, rebuilt ({why})",
        })
    return rows

async def redo_sentences(
    root: Path,
    n: int,
    sentences: str | tuple[int, int],
    note: str,
    *,
    qc: bool = False,
    qc_rounds: int = 0,
    listen: bool = False,
    film: Film | None = None,
    command: folder.Command = "redo",
    join_film: bool = True,
    render_chapter: bool = True,
    log_polish: bool = True,
    print_beats: bool = True,
    qc_notes_override: str | None = None,
    max_writers: int | None = None,
    hedge: bool = True,
    overall_deadline: float | None = None,
    max_repairs: int = 1,
    words_only: bool = False,
    repair_of_last: bool = False,
) -> ScopedRedoResult:
    """Revise only the named 1-based sentence span of chapter `n` under `note`, splicing the answer
    byte-for-byte into `chN.txt`, validating the whole chapter, reusing unchanged speech and video
    pieces, printing per-beat reuse lines, and appending a record to `polish.jsonl`.

    On `CANNOT:` or exhausted repairs/writers, leaves `chN.txt`, audio, and video untouched, logs
    scoped attempts to `attempts.jsonl` and an unkept row to `polish.jsonl`, and returns
    `ScopedRedoResult(changed=False, kept=False, reason=...)`."""
    t_start = time.monotonic()
    run_qc, agy_bin = _validate_qc_args(qc, qc_rounds, listen) if render_chapter else (False, None)
    f_check = film.f if film is not None else folder_of(root)
    voice_ = film.voice if film is not None else folder_voice(root)
    floor = film.text_min if film is not None else folder_floor(root)
    plan_check = film.plan if (film is not None and film.plan is not None) else f_check.plan(text_min=floor)
    if not 1 <= n <= len(plan_check.heads):
        raise SystemExit(f"redo: the film has chapters 1 to {len(plan_check.heads)}, not {n}")
    k_start, k_end = parse_sentence_range(sentences) if isinstance(sentences, str) else sentences
    if not note or not note.strip():
        raise SystemExit("film: scoped redo requires a non-empty --note")
    refused_map = folder.read_refused(root)
    orig_rc = refused_map.get(n)
    if orig_rc is not None and orig_rc.kind == "placeholder_card":
        raise SystemExit(
            f"film: chapter {n} has no sentences (placeholder title card); "
            f"run whole-chapter redo: film redo --film {root} --chapter {n}"
        )
    orig_text = (f_check / f"ch{n}.txt").read_text()
    orig_ch = story.parse_chapter(
        orig_text, plan_check, n, on_disk=True, text_min=floor, lenient=(orig_rc is not None),
    )
    if not (1 <= k_start <= k_end <= len(orig_ch.sentences)):
        raise SystemExit(
            f"film: chapter {n} has sentences 1 to {len(orig_ch.sentences)}; there is no {k_start}-{k_end}"
        )

    scope = writers.scope_label(k_start, k_end)
    sha256_before = hashlib.sha256(orig_text.encode("utf-8")).hexdigest()
    words_before: int = _spoken_word_count(orig_ch)
    qc_notes = qc_notes_override if qc_notes_override is not None else _qc_notes_for_sentences(f_check, n, k_start, k_end)
    owns_film = film is None

    async def _run_in_film(active_film: Film) -> ScopedRedoResult:
        plan = active_film.plan if active_film.plan is not None else active_film.f.plan(text_min=floor)
        active_film.plan = plan
        if active_film.look is None:
            active_film.look = cast.look(plan)
        look = active_film.look
        audience = (
            writers.audience_of((active_film.f / "audience.txt").read_text())
            if (active_film.f / "audience.txt").exists()
            else None
        )
        pace_val = 1.0 if active_film.voice.is_local else active_film.voice.pace
        all_ch_before: dict[int, tuple[story.Chapter, str]] = {}
        for k in range(1, len(plan.heads) + 1):
            if k == n:
                all_ch_before[k] = (orig_ch, orig_text)
            else:
                ch_path = active_film.f / f"ch{k}.txt"
                if not join_film and not ch_path.is_file():
                    continue
                rc_k = refused_map.get(k)
                t_k = ch_path.read_text()
                if rc_k is not None and rc_k.kind == "placeholder_card":
                    card_lbl = rc_k.card if rc_k.card is not None and rc_k.card else f"Chapter {k} couldn't be drawn"
                    all_ch_before[k] = (story.Chapter(n=k, beats=(), sentences=(), cards=((0, card_lbl),)), t_k)
                else:
                    all_ch_before[k] = (
                        story.parse_chapter(
                            t_k, plan, k, on_disk=True, text_min=active_film.text_min, lenient=(rc_k is not None),
                        ),
                        t_k,
                    )
        every_before = _every(all_ch_before)
        every_other = tuple(
            c
            for k, (ch_k, _) in sorted(all_ch_before.items())
            if k != n
            for s in ch_k.sentences
            for c in s.changes
        )
        prev_sizes = window_sizes(plan, every_before) if plan.screens else {}
        prev_seen = await asyncio.to_thread(_stage_prev_chapter, active_film, plan, n)
        prev_stage = (
            await asyncio.to_thread(
                _snapshot_pre_edit_stage,
                active_film.f, plan, n, orig_ch, look, active_film.voice, active_film.text_min, every_before,
            )
            if render_chapter and print_beats
            else None
        )

        loop = asyncio.get_running_loop()
        preexisting_cache: list[frozenset[tuple[str, str, int]]] = []
        before_staged: list[lint.Seen] = []
        after_staged: list[lint.Seen] = []

        def _get_preexisting() -> frozenset[tuple[str, str, int]]:
            if not preexisting_cache:
                preexisting_cache.append(
                    _preexisting_chapter_refusals(
                        active_film, loop, n, orig_text, orig_ch, plan, every_before, prev_seen, pace_val,
                        staged_out=before_staged,
                    )
                )
            return preexisting_cache[0]

        heard = lambda line: loop.call_soon_threadsafe(active_film.line, n, line)
        ch_rec = folder.AttemptRecorder(active_film.f, command, "chapter", chapter=n, scope=scope)
        refusals_met: list[story.Refusal] = []
        last_fault: list[tuple[story.Refusal, str]] = []
        deadline_end = (time.monotonic() + overall_deadline) if overall_deadline is not None else None

        def _attempt_scoped(
            warn_msg: str,
            rec: folder.AttemptRecorder | None,
        ) -> tuple[story.Chapter, str]:
            def _validate_scoped(t: str, c: story.Chapter, p: story.Plan) -> None:
                _validate_candidate(
                    active_film, loop, n, t, c, p,
                    every=(*every_other, *(d for s in c.sentences for d in s.changes)),
                    deadline_at=deadline_end,
                    budget_s=overall_deadline,
                    prev_seen=prev_seen,
                    staged_out=after_staged,
                )

            def _repair_validate_scoped(
                t: str, c: story.Chapter, p: story.Plan, obs: list[story.Refusal],
            ) -> None:
                _validate_candidate(
                    active_film, loop, n, t, c, p,
                    every=(*every_other, *(d for s in c.sentences for d in s.changes)),
                    deadline_at=deadline_end,
                    budget_s=overall_deadline,
                    allow_shortfall=True,
                    observed=obs,
                    prev_seen=prev_seen,
                    staged_out=after_staged,
                )

            def _call_writers_sentences() -> tuple[story.Chapter, str]:
                pass_words_only = words_only and _accepts_kw(writers.sentences, "words_only")
                pass_repair = repair_of_last and _accepts_kw(writers.sentences, "repair_of_last")
                if (
                    _accepts_kw(writers.sentences, "hedge")
                    and _accepts_kw(writers.sentences, "overall_deadline")
                    and _accepts_kw(writers.sentences, "max_repairs")
                ):
                    rem_deadline = (
                        max(0.001, deadline_end - time.monotonic())
                        if deadline_end is not None
                        else None
                    )
                    if pass_words_only:
                        return writers.sentences(
                            plan,
                            n,
                            orig_text,
                            k_start,
                            k_end,
                            note,
                            log=log,
                            on_line=heard,
                            audience=audience,
                            qc_notes=qc_notes,
                            warn=warn_msg,
                            pace=pace_val,
                            record=rec,
                            text_min=active_film.text_min,
                            validate=_validate_scoped,
                            repair_validate=_repair_validate_scoped,
                            drawings=_ready_drawings(active_film, plan),
                            prev_fault=last_fault[-1] if last_fault else None,
                            preexisting=_get_preexisting,
                            refusals_out=refusals_met,
                            hedge=hedge,
                            overall_deadline=rem_deadline,
                            max_repairs=max_repairs,
                            words_only=True,
                        )
                    if pass_repair:
                        return writers.sentences(
                            plan,
                            n,
                            orig_text,
                            k_start,
                            k_end,
                            note,
                            log=log,
                            on_line=heard,
                            audience=audience,
                            qc_notes=qc_notes,
                            warn=warn_msg,
                            pace=pace_val,
                            record=rec,
                            text_min=active_film.text_min,
                            validate=_validate_scoped,
                            repair_validate=_repair_validate_scoped,
                            drawings=_ready_drawings(active_film, plan),
                            prev_fault=last_fault[-1] if last_fault else None,
                            preexisting=_get_preexisting,
                            refusals_out=refusals_met,
                            hedge=hedge,
                            overall_deadline=rem_deadline,
                            max_repairs=max_repairs,
                            repair_of_last=True,
                        )
                    return writers.sentences(
                        plan,
                        n,
                        orig_text,
                        k_start,
                        k_end,
                        note,
                        log=log,
                        on_line=heard,
                        audience=audience,
                        qc_notes=qc_notes,
                        warn=warn_msg,
                        pace=pace_val,
                        record=rec,
                        text_min=active_film.text_min,
                        validate=_validate_scoped,
                        repair_validate=_repair_validate_scoped,
                        drawings=_ready_drawings(active_film, plan),
                        prev_fault=last_fault[-1] if last_fault else None,
                        preexisting=_get_preexisting,
                        refusals_out=refusals_met,
                        hedge=hedge,
                        overall_deadline=rem_deadline,
                        max_repairs=max_repairs,
                    )
                if pass_words_only:
                    return writers.sentences(
                        plan,
                        n,
                        orig_text,
                        k_start,
                        k_end,
                        note,
                        log=log,
                        on_line=heard,
                        audience=audience,
                        qc_notes=qc_notes,
                        warn=warn_msg,
                        pace=pace_val,
                        record=rec,
                        text_min=active_film.text_min,
                        validate=_validate_scoped,
                        repair_validate=_repair_validate_scoped,
                        drawings=_ready_drawings(active_film, plan),
                        prev_fault=last_fault[-1] if last_fault else None,
                        preexisting=_get_preexisting,
                        refusals_out=refusals_met,
                        words_only=True,
                    )
                if pass_repair:
                    return writers.sentences(
                        plan,
                        n,
                        orig_text,
                        k_start,
                        k_end,
                        note,
                        log=log,
                        on_line=heard,
                        audience=audience,
                        qc_notes=qc_notes,
                        warn=warn_msg,
                        pace=pace_val,
                        record=rec,
                        text_min=active_film.text_min,
                        validate=_validate_scoped,
                        repair_validate=_repair_validate_scoped,
                        drawings=_ready_drawings(active_film, plan),
                        prev_fault=last_fault[-1] if last_fault else None,
                        preexisting=_get_preexisting,
                        refusals_out=refusals_met,
                        repair_of_last=True,
                    )
                return writers.sentences(
                    plan,
                    n,
                    orig_text,
                    k_start,
                    k_end,
                    note,
                    log=log,
                    on_line=heard,
                    audience=audience,
                    qc_notes=qc_notes,
                    warn=warn_msg,
                    pace=pace_val,
                    record=rec,
                    text_min=active_film.text_min,
                    validate=_validate_scoped,
                    repair_validate=_repair_validate_scoped,
                    drawings=_ready_drawings(active_film, plan),
                    prev_fault=last_fault[-1] if last_fault else None,
                    preexisting=_get_preexisting,
                    refusals_out=refusals_met,
                )

            try:
                if deadline_end is not None and not _accepts_kw(writers.sentences, "overall_deadline"):
                    return _run_bounded(
                        deadline_end, n, f"ch{n} {scope}", _call_writers_sentences, budget_s=overall_deadline,
                    )
                return _call_writers_sentences()
            except story.Refusal as err:
                last_fault.append((err, err.text))
                raise

        def _refusal_dicts(items: Sequence[story.Refusal]) -> list[dict[str, object]]:
            return [{"id": r.id, "line": r.line, "reason": r.reason} for r in items]

        def _fail_result(
            why: str,
            standing_items: Sequence[story.Refusal] = (),
        ) -> ScopedRedoResult:
            elapsed = round(time.monotonic() - t_start, 3)
            standing_tuple = tuple(standing_items)
            if log_polish:
                _append_polish_log(active_film.f, {
                    "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "chapter": n,
                    "sentences": [k_start, k_end],
                    "note": note,
                    "refusals_met": _refusal_dicts(refusals_met),
                    "standing": _refusal_dicts(standing_tuple),
                    "kept": False,
                    "reason": why,
                    "seconds": elapsed,
                    "beats": [],
                    "sha256_before": sha256_before,
                    "sha256_after": sha256_before,
                    "words_before": words_before,
                    "words_after": words_before,
                    "spill": [],
                })
            return ScopedRedoResult(
                changed=False,
                chapter=orig_ch,
                refusals=tuple(refusals_met),
                seconds=elapsed,
                kept=False,
                scope=scope,
                beats=(),
                sha256_before=sha256_before,
                sha256_after=sha256_before,
                reason=why,
                standing=standing_tuple,
                words_before=words_before,
                words_after=words_before,
            )

        try:
            if max_writers == 1:
                new_ch, new_text = await asyncio.to_thread(_attempt_scoped, "", ch_rec.for_writer(1))
            else:
                new_ch, new_text = await asyncio.to_thread(
                    once_more,
                    _attempt_scoped,
                    f"ch{n} {scope}",
                    ch_rec,
                )
        except writers.Declined as dec:
            return _fail_result(_first(dec), dec.refusals)
        except story.Refusal as err:
            n_try = 1 if max_writers == 1 else WRITERS
            noun_w = "writer" if n_try == 1 else "writers"
            return _fail_result(f"refused after {n_try} {noun_w} ({_first(err)})", err.items)
        except Exception as err:
            return _fail_result(_first(err), ())

        changed = new_text != orig_text
        if not render_chapter:
            if changed:
                active_film.f.write(f"ch{n}.txt", new_text)
            sha256_after = hashlib.sha256(new_text.encode("utf-8")).hexdigest()
            words_after_nr: int = _spoken_word_count(new_ch)
            length_lint_nr: tuple[str, ...] = tuple(_scoped_length_lint_lines(new_ch, pace_val))
            elapsed = round(time.monotonic() - t_start, 3)
            return ScopedRedoResult(
                changed=changed,
                chapter=new_ch,
                refusals=tuple(refusals_met),
                seconds=elapsed,
                kept=True,
                scope=scope,
                beats=(),
                sha256_before=sha256_before,
                sha256_after=sha256_after,
                words_before=words_before,
                words_after=words_after_nr,
                length_lint=length_lint_nr,
            )

        old_count = k_end - k_start + 1
        new_count = len(new_ch.sentences) - len(orig_ch.sentences) + old_count
        k_end_new = k_start + new_count - 1

        _draw_cast_from_disk(active_film)

        all_ch_after = dict(all_ch_before)
        all_ch_after[n] = (new_ch, new_text)
        active_film.every = _every(all_ch_after)
        new_sizes = window_sizes(plan, active_film.every) if plan.screens else {}
        active_film.window_sizes = new_sizes

        ch_built, ref_n = await chapter(active_film, n, lambda: (new_ch, new_text), fresh=True)
        cleared_ref = False
        if orig_rc is not None:
            try:
                story.parse_chapter(new_text, plan, n, on_disk=True, text_min=active_film.text_min)
                cleared_ref = folder.clear_refused(active_film.f.root, n)
            except story.Refusal:
                cleared_ref = False
        build_info = dict(active_film.chapter_frame_build.get(n, {}))
        staged_after = active_film.chapter_staged.get(n)
        tl_after = staged_after[1] if staged_after is not None else None
        drawings_after = staged_after[2] if staged_after is not None else None
        beat_rows = (
            _beat_reuse_report(
                ch_built,
                tl_after,
                drawings_after,
                build_info,
                k_start,
                k_end_new,
                changed,
                orig_ch,
                prev_stage,
                prev_sizes,
                new_sizes,
            )
            if print_beats
            else []
        )

        plan_after = active_film.plan
        before_seen = spill_.seen_from_stage(plan, orig_ch, prev_stage, active_film.voice, active_film.text_min)
        if before_seen is None and before_staged:
            before_seen = before_staged[-1]
        after_seen = spill_.seen_from_cached(plan_after, ch_built, staged_after, active_film.voice, active_film.text_min)
        if after_seen is None:
            after_seen = next((s for s in reversed(after_staged) if s.ch == ch_built), None)
        spill_diffs, spill_lines = await asyncio.to_thread(
            spill_.compute_for_chapter,
            active_film.f, plan, plan_after, orig_ch, ch_built, look,
            active_film.voice, active_film.text_min, (k_start, k_end),
            before_seen=before_seen,
            after_seen=after_seen,
            before_text=orig_text,
            after_text=new_text,
            every_before=every_before,
            every_after=active_film.every,
        )

        def kept_ch(k: int) -> Callable[[], tuple[story.Chapter, str]]:
            ch_k, t_k = all_ch_after[k]
            return lambda: (ch_k, t_k)

        done: list[tuple[story.Chapter, folder.ChapterRef]] = []
        for k in range(1, len(plan.heads) + 1):
            if k == n:
                done.append((ch_built, ref_n))
            elif k in all_ch_after:
                done.append(await chapter(active_film, k, kept_ch(k), fresh=False))

        final_ch = ch_built
        if not run_qc:
            if join_film:
                await finish(active_film, [e for _, e in done])
                if cleared_ref and (active_film.f / "faults.txt").is_file():
                    await asyncio.to_thread(qc_.refresh_standing, active_film.f)
                if not active_film.voice.is_local:
                    log(f"elevenlabs characters newly paid for: {active_film.speaker.paid}")
        else:
            t_before_qc = time.monotonic()
            req_path = active_film.f / "request.txt"
            req_str = req_path.read_text(encoding="utf-8").strip() if req_path.is_file() else plan.title

            final_ch, final_ref, ch_reports, last_qc_step, qc_changed = await _qc_loop_chapter(
                active_film,
                n,
                done[n - 1][0],
                done[n - 1][1],
                request=req_str,
                audience=audience,
                max_rounds=qc_rounds,
                listen=listen,
                agy_bin=agy_bin,
                after_step=active_film.file_steps[n],
                command=command,
                concurrent_chapters=False,
            )
            done[n - 1] = (final_ch, final_ref)
            if qc_changed:
                done = await _refresh_chapters_after_qc(active_film, done)
            final_steps: list[object] = [
                last_qc_step if k == n else active_film.file_steps[k]
                for k in range(1, len(done) + 1)
                if k == n or k in active_film.file_steps
            ]
            if join_film:
                path = await finish(active_film, [e for _, e in done], after=final_steps, announce=False)
                faults = await asyncio.to_thread(qc_.refresh_standing, active_film.f)
                for line in qc_.format_report(faults, ch_reports):
                    say(line)
                _print_qc_wallclock(active_film, t_before_qc, ch_reports, rounds=qc_rounds)
                say(f"film {path}")
                log(active_film.waited_on("film"))
                if not active_film.voice.is_local:
                    log(f"elevenlabs characters newly paid for: {active_film.speaker.paid}")

        words_after: int = _spoken_word_count(final_ch)
        length_lint: tuple[str, ...] = tuple(_scoped_length_lint_lines(final_ch, pace_val))

        if print_beats:
            for row in beat_rows:
                say(str(row["line"]))
        for spill_line in spill_lines:
            say(spill_line)
        for lint_line in length_lint:
            say(lint_line)

        final_disk_text = (active_film.f / f"ch{n}.txt").read_text()
        sha256_after = hashlib.sha256(final_disk_text.encode("utf-8")).hexdigest()
        elapsed = round(time.monotonic() - t_start, 3)
        if log_polish:
            _append_polish_log(active_film.f, {
                "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "chapter": n,
                "sentences": [k_start, k_end],
                "note": note,
                "refusals_met": _refusal_dicts(refusals_met),
                "standing": [],
                "kept": True,
                "seconds": elapsed,
                "beats": beat_rows,
                "sha256_before": sha256_before,
                "sha256_after": sha256_after,
                "words_before": words_before,
                "words_after": words_after,
                "spill": spill_.row_dicts(spill_diffs),
            })
        return ScopedRedoResult(
            changed=sha256_after != sha256_before,
            chapter=final_ch,
            refusals=tuple(refusals_met),
            seconds=elapsed,
            kept=True,
            scope=scope,
            beats=tuple(beat_rows),
            sha256_before=sha256_before,
            sha256_after=sha256_after,
            standing=(),
            words_before=words_before,
            words_after=words_after,
            length_lint=length_lint,
            spill=tuple(spill_diffs),
        )

    if not owns_film:
        assert film is not None
        return await _run_in_film(film)

    warm(voice_)
    with frames.pin_tools():
        owned = Film(root, voice_, command=command, text_min=floor)
        try:
            return await _run_in_film(owned)
        finally:
            await owned.aclose()

async def _qc_rounds(
    root: Path,
    chapter_n: int | None,
    rounds: int,
    listen: bool,
) -> None:
    """Polish an existing rendered film through `_qc_loop_chapter` without rewriting any chapter first.

    Chapters run one after another (simplest, reusing `redo`'s `Film` setup and keeping `plan.txt`/
    `cast/` snapshots serialized). Joins `film.mp4` again, writes `faults.txt`, and prints one
    closing summary line per chapter per round.
    """
    agy_bin = qc_.require_agy() if listen else None
    f = folder_of(root)
    voice_ = folder_voice(root)
    floor = folder_floor(root)
    from_disk(f, only=chapter_n, compile_drawings=False, text_min=floor)  # validate folder and --chapter before warming
    warm(voice_)
    with frames.pin_tools():
        film = Film(root, voice_, f=f, command="qc", text_min=floor)
        try:
            done = await _load_chapters_into_film(film)
            assert film.plan is not None
            plan = film.plan
            target_chapters = [chapter_n] if chapter_n is not None else list(range(1, len(plan.heads) + 1))
            req_path = film.f / "request.txt"
            req_str = req_path.read_text(encoding="utf-8").strip() if req_path.is_file() else plan.title
            aud_path = film.f / "audience.txt"
            audience = writers.audience_of(aud_path.read_text(encoding="utf-8")) if aud_path.is_file() else None

            all_run_reports: list[qc_.QcReport] = []
            round_outcomes: list[_QcRoundOutcome] = []
            qc_steps: dict[int, object] = {}
            any_changed = False
            changed_chapters: list[int] = []

            # Chapters run one after another (simplest; keeps plan/cast snapshots serialized).
            for ch_n in target_chapters:
                final_ch, final_ref, ch_reports, last_qc_step, ch_changed = await _qc_loop_chapter(
                    film,
                    ch_n,
                    done[ch_n - 1][0],
                    done[ch_n - 1][1],
                    request=req_str,
                    audience=audience,
                    max_rounds=rounds,
                    listen=listen,
                    agy_bin=agy_bin,
                    after_step=film.file_steps[ch_n],
                    command="qc",
                    concurrent_chapters=False,
                    round_outcomes=round_outcomes,
                )
                done[ch_n - 1] = (final_ch, final_ref)
                qc_steps[ch_n] = last_qc_step
                all_run_reports.extend(ch_reports)
                if ch_changed:
                    any_changed = True
                    changed_chapters.append(ch_n)

            if any_changed:
                done = await _refresh_chapters_after_qc(film, done)

            final_steps: list[object] = [
                qc_steps[k] if k in qc_steps else film.file_steps[k]
                for k in range(1, len(done) + 1)
                if k in qc_steps or k in film.file_steps
            ]
            path = await finish(film, [e for _, e in done], after=final_steps, announce=False)
            faults = await asyncio.to_thread(qc_.refresh_standing, film.f)
            all_run_reports.sort(key=lambda rep: (rep.chapter, rep.round))
            for line in qc_.format_report(faults, all_run_reports):
                say(line)
            for outcome in round_outcomes:
                say(_format_qc_round_line(outcome))
            say(f"film {path}")
            qc_pace_val = 1.0 if film.voice.is_local else film.voice.pace
            for ch_n in changed_chapters:
                for lint_line in _scoped_length_lint_lines(done[ch_n - 1][0], qc_pace_val):
                    say(lint_line)
            log(film.waited_on("film"))
            if not film.voice.is_local:
                log(f"elevenlabs characters newly paid for: {film.speaker.paid}")
        finally:
            await film.aclose()

def qc(root: Path, chapter_n: int | None = None, listen: bool = False, rounds: int = 0) -> None:
    """Run QC on each rendered chapter, keeping qc.jsonl and faults.txt.

    Without `--rounds` (or with `rounds=0`), verifies every requested chapter against its published
    render (`_built_chapter_ref`, `_pic_input_digests`, `_input_diff`) and stages only the chapters
    asked for, inspecting them in parallel and refusing if any requested chapter has changed since
    rendering. With `rounds > 0`, runs QC and up to `rounds` scoped rewrite rounds per chapter
    (one chapter after another, with no rewriting first), re-joins `film.mp4`, writes `faults.txt`,
    and prints one closing line per chapter per round.
    """
    if rounds < 0:
        raise SystemExit(f"film: --rounds must be 0 or greater, got {rounds}")
    if rounds > 0:
        async def _run_qc_rounds() -> None:
            asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(96))
            await _qc_rounds(root, chapter_n, rounds, listen)

        asyncio.run(_run_qc_rounds())
        return
    if listen:
        qc_.require_agy()
    f = folder_of(root)
    voice = folder_voice(root)
    floor = folder_floor(root)
    plan, chapters, drawn = from_disk(f, only=chapter_n, compile_drawings=False, text_min=floor)
    if chapter_n is not None and plan.screens:
        all_chapters = from_disk(f, None, compile_drawings=False, text_min=floor)[1]
    else:
        all_chapters = chapters
    look_style = cast.look(plan)
    every = _every(all_chapters) if plan.screens else ()
    sizes = window_sizes(plan, every) if plan.screens else {}
    speaker = Speaker(f, voice)

    def _stale(n: int) -> NoReturn:
        raise SystemExit(f"film: chapter {n} has changed since rendering; run film render first")

    verified: list[
        tuple[int, story.Chapter, dict[str, cast.Drawing], list[words.Spoken], folder.ChapterRef]
    ] = []
    for n, (ch, _) in chapters.items():
        ref = _built_chapter_ref(f, n)
        if ref is None:
            _stale(n)
        used = sorted(story.named(ch) & set(plan.cast))
        d: dict[str, cast.Drawing] = {}
        got: dict[str, tuple[str, cast.Drawing]] = {}
        for i in used:
            if i in plan.screens:
                sc_d = screens.drawing(plan.screens[i])
                d[i], got[i] = sc_d, ("\n".join(plan.screens[i].source) + "\n", sc_d)
            else:
                compiled = _cached_drawing_readonly(f, drawn[i], plan.cast[i])
                if compiled is None:
                    _stale(n)
                d[i], got[i] = compiled, (drawn[i], compiled)

        said: list[words.Spoken] = []
        for text, prev in speaker.pairs(ch):
            sp = speaker.cached(text, prev)
            if sp is None:
                _stale(n)
            said.append(sp)

        _, pic_inputs = _pic_input_digests(plan, n, ch, got, said, look_style, sizes, floor)
        pic_meta = f.frames_meta(ref.pic)
        if pic_meta is None or _input_diff(pic_meta.get("inputs"), pic_inputs, {"film-raster", "ffmpeg"}):
            _stale(n)
        verified.append((n, ch, d, said, ref))

    items: list[qc_.StagedChapter] = []
    for n, ch, d, said, ref in verified:
        stage_drawings = dict(d)
        if not ch.sentences and ch.cards:
            tl: stage.Timeline = _placeholder_card_timeline(ch.cards[0][1], look_style, floor)
        else:
            try:
                tl = _stage_call(
                    ch, plan, stage_drawings, said, look_style,
                    every if (every and plan.screens) else (), floor, allow_shortfall=True,
                )
            except story.Refusal as r:
                raise refused(f"{f / f'ch{n}.txt'} {r}") from None
        snd_inputs = _sound_input_digests(tl.seconds, tl.sentences, tl.keys, said)
        try:
            snd_meta: object = json.loads((ref.sound / "meta.json").read_text())
        except (OSError, ValueError):
            _stale(n)
        if not isinstance(snd_meta, dict) or _input_diff(snd_meta.get("inputs"), snd_inputs, {"ffmpeg"}):
            _stale(n)
        items.append((ch, tl, stage_drawings, said))

    req_path = f / "request.txt"
    request = req_path.read_text(encoding="utf-8").strip() if req_path.is_file() else plan.title
    aud_path = f / "audience.txt"
    audience = writers.audience_of(aud_path.read_text(encoding="utf-8")) if aud_path.is_file() else None
    qc_.qc_film(f, items, request=request, audience=audience, listen=listen, say=say)
