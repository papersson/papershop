"""Top-level film orchestration workflows (`make` and `redo`)."""
from __future__ import annotations

import asyncio
import dataclasses
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .. import cast, figure, folder, lint, qc as qc_, story, sync, writers
from ..pictures import frames, stage

from .build import (
    _AllAttemptsRefused,
    _RefusedDrafts,
    _VALIDATION_DEADLINE,
    _format_shortfalls,
    _load_chapters_into_film,
    _produce_chapter,
    _stage_prev_chapter,
    _validate_candidate,
    chapter,
    finish,
    warm,
    window_sizes,
)
from .drafting import Lints, _REAL_LINTS_ANSWER, _call_chapter, _call_plan, grow, once_more, summary
from .polish import (
    _format_not_clean_line,
    _print_qc_wallclock,
    _qc_loop_chapter,
    _refresh_chapters_after_qc,
    _scoped_length_lint_lines,
    _validate_qc_args,
    redo_sentences,
    resolve_sentence_scope,
)
from .session import (
    EXIT_NOT_CLEAN,
    Film,
    Reading,
    VALIDATE_WAIT,
    WRITERS,
    _accepts_kw,
    _draw_cast_from_disk,
    _first,
    _ready_drawings,
    folder_floor,
    folder_fps,
    folder_of,
    folder_voice,
    given_up,
    log,
    say,
    stop,
    voice_of,
    ways_of,
    with_ways,
)


async def make(
    request: str,
    minutes: int,
    out: Path,
    source: str | None = None,
    audience: str | None = None,
    ways: str | None = None,
    voice: str | None = None,
    qc: bool = False,
    qc_rounds: int = 0,
    listen: bool = False,
    *,
    fps: int = stage.FPS,
) -> None:
    ways_ = ways_of(ways)  # before any writer is asked: a typo costs nothing
    voice_ = voice_of(voice)
    if fps not in stage.VALID_FPS:
        raise SystemExit(f"film: --fps must be one of {', '.join(map(str, stage.VALID_FPS))}, got {fps}")
    run_qc, agy_bin = _validate_qc_args(qc, qc_rounds, listen)
    warm(voice_)
    with frames.pin_tools():
        film, loop = Film(out, voice_, command="make", text_min=stage.FLOOR, fps=fps), asyncio.get_running_loop()
        try:
            folder.clear_all_refused(film.f.root)
            # What was asked, kept as written: render holds the film to it, and a polisher checks facts against the source
            film.f.write("request.txt", request + "\n")
            if voice is not None:
                film.f.write("voice.txt", voice_.format() + "\n")
            else:
                (film.f / "voice.txt").unlink(missing_ok=True)
            if source is not None:
                film.f.write("source.txt", source)
            else:
                (film.f / "source.txt").unlink(missing_ok=True)
            aud = writers.audience_of(audience)
            if aud is not None and aud:  # kept, so a redo writes for the same people
                audience = aud
                film.f.write("audience.txt", audience + "\n")
            else:  # and none kept from an earlier film in this folder
                audience = None
                (film.f / "audience.txt").unlink(missing_ok=True)
            reading = Reading(film, request)
            on_line = lambda line: loop.call_soon_threadsafe(reading.line, line)
            heard = lambda n: lambda line: loop.call_soon_threadsafe(film.line, n, line)
            def _make_plan(warn: str, rec: folder.AttemptRecorder | None) -> tuple[story.Plan, str]:
                p, t = _call_plan(request, minutes, source, on_line, audience, warn, rec, text_min=film.text_min)
                p, t = (
                    writers.named_look(p, t, minutes, request, text_min=film.text_min)
                    if _accepts_kw(writers.named_look, "text_min")
                    else writers.named_look(p, t, minutes, request)
                )
                if p.figures:
                    look = cast.look(p)
                    for fid, fig in p.figures.items():
                        figure.parse(fid, fig.stands_for, fig.source, look, text_min=film.text_min)
                return p, t
            try:
                film.plan_step = film.start_step(
                    "plan",
                    lambda: asyncio.to_thread(
                        once_more,
                        _make_plan,
                        "plan",
                        folder.AttemptRecorder(film.f, "make", "plan"),
                    ),
                )
                film.plan, text = await film.plan_step
            except story.Refusal as r:
                raise given_up("the plan's", r) from None
            if ways_:  # the user's standing choice: plan.txt's E line is its one record, which redo and render read back
                text = with_ways(text, ways_)
                film.plan = dataclasses.replace(film.plan, ways=ways_)
            film.f.write("plan.txt", text)
            film.f.write(stage.FLOOR_FILE, f"{stage.FLOOR}\n")
            if fps != stage.FPS:
                film.f.write(stage.FPS_FILE, f"{fps}\n")
            else:
                (film.f / stage.FPS_FILE).unlink(missing_ok=True)
            for f in film.plan.figures.values():  # a figure's drawing is kept beside the cast's, as it was given
                film.f.write(f"cast/{f.id}.svg", f.source)
            for m in film.plan.cast.values():
                film.draw(m, film.plan)
            film.look = cast.look(film.plan)
            plan = film.plan
            pace_val = None if film.voice.is_local else film.voice.pace
            def written(n: int) -> Callable[[], tuple[story.Chapter, str]]:
                def run() -> tuple[story.Chapter, str]:
                    last_fault: list[tuple[story.Refusal, str]] = []
                    collected_lock = threading.Lock()
                    collected: list[tuple[str, tuple[story.Refusal, ...]]] = []

                    def _on_attempt(txt: str, refs: tuple[story.Refusal, ...], accepted: bool) -> None:
                        if not accepted and txt.strip():
                            with collected_lock:
                                collected.append((txt, refs))

                    def attempt_writer(warn: str, rec: folder.AttemptRecorder | None) -> tuple[story.Chapter, str]:
                        try:
                            return _call_chapter(
                                plan, n, heard(n), audience, warn, rec,
                                request=request, pace=pace_val, text_min=film.text_min,
                                validate=lambda t, c, p: _validate_candidate(film, loop, n, t, c, p),
                                repair_validate=lambda t, c, p, obs: _validate_candidate(
                                    film, loop, n, t, c, p, allow_shortfall=True, observed=obs
                                ),
                                drawings=_ready_drawings(film, plan),
                                prev_fault=last_fault[-1] if last_fault else None,
                            )
                        except story.Refusal as err:
                            last_fault.append((err, err.text))
                            if err.text.strip():
                                with collected_lock:
                                    collected.append((err.text, err.items))
                            raise

                    try:
                        return once_more(
                            attempt_writer,
                            f"ch{n}",
                            folder.AttemptRecorder(
                                film.f, "make", "chapter", chapter=n, on_record=_on_attempt,
                            ),
                        )
                    except story.Refusal as r:
                        with collected_lock:
                            snap_cands = tuple(collected)
                        raise _AllAttemptsRefused(_RefusedDrafts(n, snap_cands, r)) from None
                return run

            tasks = [asyncio.ensure_future(chapter(film, n, written(n), fresh=True)) for n in range(1, len(film.plan.heads) + 1)]
            all_run_reports: list[qc_.QcReport] = []
            final_steps: list[object] | None = None
            t_without_qc: float | None = None
            any_qc_changed = False
            qc_changed_chapters: list[int] = []

            if not run_qc:
                if film.voice.is_local or len(tasks) == 1:
                    await tasks[0]
                else:
                    pending = set(tasks)
                    while tasks[0] in pending:
                        finished, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                        for t in finished:
                            if (exc := t.exception()) is not None:
                                raise exc
                    await tasks[0]
                frames.verify_pinned_tools()
                say(f"first {film.f / 'ch1.mp4'}")
                done = list(await asyncio.gather(*tasks))
            else:
                first_announced = asyncio.Event()
                renders_done_at: list[float] = []
                n_chapters = len(tasks)

                async def _announce_first() -> None:
                    try:
                        if film.voice.is_local or n_chapters == 1:
                            await tasks[0]
                        else:
                            pending_r = set(tasks)
                            while tasks[0] in pending_r:
                                finished_r, pending_r = await asyncio.wait(
                                    pending_r, return_when=asyncio.FIRST_COMPLETED,
                                )
                                for t in finished_r:
                                    if (exc := t.exception()) is not None:
                                        raise exc
                            await tasks[0]
                        frames.verify_pinned_tools()
                        say(f"first {film.f / 'ch1.mp4'}")
                    finally:
                        first_announced.set()

                async def _track_renders() -> None:
                    await asyncio.gather(*tasks)
                    renders_done_at.append(time.monotonic())

                async def _run_chapter_qc(
                    ch_num: int,
                ) -> tuple[story.Chapter, folder.ChapterRef, list[qc_.QcReport], object, bool]:
                    ch_init, ref_init = await tasks[ch_num - 1]
                    if ch_num == 1:
                        await first_announced.wait()
                    return await _qc_loop_chapter(
                        film,
                        ch_num,
                        ch_init,
                        ref_init,
                        request=request,
                        audience=audience,
                        max_rounds=qc_rounds,
                        listen=listen,
                        agy_bin=agy_bin,
                        after_step=film.file_steps[ch_num],
                        command="make",
                        concurrent_chapters=n_chapters > 1,
                    )

                announce_task = asyncio.ensure_future(_announce_first())
                track_task = asyncio.ensure_future(_track_renders())
                qc_tasks = [asyncio.ensure_future(_run_chapter_qc(k)) for k in range(1, n_chapters + 1)]
                try:
                    await announce_task
                    qc_results = list(await asyncio.gather(*qc_tasks))
                    await track_task
                except BaseException:
                    for qt in qc_tasks:
                        qt.cancel()
                    track_task.cancel()
                    announce_task.cancel()
                    await asyncio.gather(*qc_tasks, track_task, announce_task, return_exceptions=True)
                    raise
                t_without_qc = renders_done_at[0] if renders_done_at else time.monotonic()
                done = [(ch_f, ref_f) for ch_f, ref_f, _, _, _ in qc_results]
                final_steps = [step_f for _, _, _, step_f, _ in qc_results]
                any_qc_changed = any(ch_changed for _, _, _, _, ch_changed in qc_results)
                qc_changed_chapters = [
                    ch_f.n for ch_f, _, _, _, ch_changed in qc_results if ch_changed
                ]
                for _, _, ch_reps, _, _ in qc_results:
                    all_run_reports.extend(ch_reps)

            if len(done) > 1 and (film.plan.screens or any_qc_changed):
                film.every = tuple(c for ch, _ in done for s in ch.sentences for c in s.changes)
                film.window_sizes = window_sizes(film.plan, film.every)
                if any_qc_changed:
                    refreshed = await asyncio.gather(*(
                        _produce_chapter(
                            film, n, ch, *film.chapter_ready[n], film.window_sizes,
                            record_steps=False,
                        )
                        for n, (ch, _) in enumerate(done, 1)
                    ))
                    done = [(ch, entry) for (ch, _), entry in zip(done, refreshed)]
                else:
                    stale = [
                        (n, ch)
                        for n, (ch, _) in enumerate(done, 1)
                        if any(
                            film.window_sizes.get(sid) != film.chapter_sizes.get(n, {}).get(sid)
                            for sid in (story.named(ch) & set(film.plan.screens))
                        )
                    ]
                    if stale:
                        refreshed = await asyncio.gather(*(
                            _produce_chapter(
                                film, n, ch, *film.chapter_ready[n], film.window_sizes,
                                record_steps=(not run_qc),
                            )
                            for n, ch in stale
                        ))
                        for (n, ch), entry in zip(stale, refreshed):
                            done[n - 1] = (ch, entry)
            if len(done) > 1:
                try:
                    story.check_cast(film.plan, [story.named(ch) for ch, _ in done])
                except story.Refusal as r:  # an idle member costs a drawing nobody sees, not the film
                    log({"what": "cast", "refused": r.reason})
                try:
                    story.check_request(request, [ch for ch, _ in done])
                except story.Refusal as r:  # the chapter writers were told; a whole film is not written again for this
                    log({"what": "request", "refused": r.reason})
                try:
                    # read back from the folder, as `film lint` does: the one path known to see the boundary
                    lost_seens = await asyncio.to_thread(lint.seen, film.f.root)
                    for finding in sync.lost_value(lost_seens):
                        say(
                            f"lost_value: ch{finding.chapter} s{finding.sentence}: {finding.says} "
                            f"(run: film redo --film {film.f.root} --chapter {finding.chapter})"
                        )
                except Exception as exc:  # never make `make` give up because of `lost_value`
                    log({"what": "lost_value", "error": _first(exc)})
            for ch_n in range(1, len(done) + 1):
                sfs = film.chapter_shortfalls.get(ch_n)
                if sfs is not None and len(sfs) > 0:
                    say(_format_shortfalls(ch_n, sfs, film.text_min))
            if run_qc:
                path = await finish(film, [e for _, e in done], after=final_steps, announce=False)
                faults = await asyncio.to_thread(qc_.refresh_standing, film.f)
                all_run_reports.sort(key=lambda rep: (rep.chapter, rep.round))
                for line in qc_.format_report(faults, all_run_reports):
                    say(line)
                assert t_without_qc is not None
                _print_qc_wallclock(film, t_without_qc, all_run_reports, rounds=qc_rounds)
                say(f"film {path}")
                qc_pace_val = 1.0 if film.voice.is_local else film.voice.pace
                for ch_num in qc_changed_chapters:
                    for lint_line in _scoped_length_lint_lines(done[ch_num - 1][0], qc_pace_val):
                        say(lint_line)
                log(film.waited_on("film"))
            else:
                await finish(film, [e for _, e in done], after=final_steps)
                if film.refused_chapters:
                    await asyncio.to_thread(qc_.refresh_standing, film.f)
            if not film.voice.is_local:
                log(f"elevenlabs characters newly paid for: {film.speaker.paid}")
            if film.refused_chapters:
                say(_format_not_clean_line(film.refused_chapters, film.f / "faults.txt"))
                raise SystemExit(EXIT_NOT_CLEAN)
        finally:
            await film.aclose()

async def redo(
    root: Path,
    n: int | None,
    note: str | None,
    qc: bool = False,
    qc_rounds: int = 0,
    listen: bool = False,
    *,
    sentence: str | None = None,
    film_sentence: str | None = None,
    words_only: bool = False,
) -> None:
    """Chapter n written again (with the note to its writer), and every other chapter reused as it is. In a
    film with a figure, the writer is told the figure's parts and may name new ones, which the drawer adds
    (grow) before anything is written; a note it cannot meet stops with one line (stop) and changes nothing.
    With `sentence` or `film_sentence`, only the named sentences are rewritten and spliced in."""
    if sentence is not None and film_sentence is not None:
        raise SystemExit("film: use either --sentence or --film-sentence, not both")
    if sentence is not None or film_sentence is not None:
        if note is None or not note.strip():
            raise SystemExit("film: --sentence and --film-sentence require --note")
        ch_n, sent_range = resolve_sentence_scope(
            root, chapter=n, sentence=sentence, film_sentence=film_sentence,
        )
        res = await redo_sentences(
            root, ch_n, sent_range, note, qc=qc, qc_rounds=qc_rounds, listen=listen,
            words_only=words_only,
        )
        if not res.kept:
            raise SystemExit(f"film: the note cannot be met inside {res.scope}: {res.reason}")
        return
    if words_only:
        raise SystemExit("film: --words-only requires --sentence or --film-sentence")
    if n is None:
        raise SystemExit("film: redo requires --chapter unless --film-sentence is given")
    run_qc, agy_bin = _validate_qc_args(qc, qc_rounds, listen)
    folder_of(root)  # no folder: one line, before a writer is started
    voice_ = folder_voice(root)
    floor = folder_floor(root)
    fps = folder_fps(root)
    warm(voice_)
    with frames.pin_tools():
        film = Film(root, voice_, command="redo", text_min=floor, fps=fps)
        try:
            plan = film.plan = film.f.plan(text_min=floor)
            if not 1 <= n <= len(plan.heads):
                raise SystemExit(f"redo: the film has chapters 1 to {len(plan.heads)}, not {n}")
            if not plan.figures:  # with a figure, once the note is met: a note that is not leaves the folder as it was
                _draw_cast_from_disk(film)
            film.look = cast.look(plan)
            refused_map = folder.read_refused(root)
            refused_ch = refused_map.get(n)
            if refused_ch is not None:
                k_ref = len(refused_ch.refusals)
                if refused_ch.kind == "placeholder_card":
                    say(f"redo: chapter {n} currently stands as a placeholder title card (no stageable attempt during make)")
                else:
                    noun_ref = "refusal" if k_ref == 1 else "refusals"
                    say(f"redo: chapter {n} currently stands refused ({k_ref} {noun_ref})")
            if note is not None and note.strip():
                ask = note
            elif refused_ch is not None and refused_ch.refusals:
                summary_refs = "; ".join(f"{r.id}: {r.reason}" for r in refused_ch.refusals[:3])
                ask = f"fix the standing refusals: {summary_refs}"
            elif refused_ch is not None:
                ask = "write chapter cleanly from the plan"
            else:
                ask = "write it again afresh, in other words than before"
            audience = writers.audience_of((film.f / "audience.txt").read_text()) if (film.f / "audience.txt").exists() else None
            noted = dataclasses.replace(plan, heads=tuple(
                dataclasses.replace(h, point=f"{h.point} (A note on the last version, to act on: {ask})") if h.n == n else h
                for h in plan.heads))
            pace_val = None if film.voice.is_local else film.voice.pace
            grow_pace = 1.0 if film.voice.is_local else film.voice.pace
            loop = asyncio.get_running_loop()
            heard = lambda line: loop.call_soon_threadsafe(film.line, n, line)
            ch_rec = folder.AttemptRecorder(film.f, "redo", "chapter", chapter=n)
            lints: Lints | None = None
            ch: story.Chapter | None = None
            said: dict[str, list[str]] | None = None
            if plan.figures:  # written, and the figure grown, before anything in the folder changes
                last = (film.f / f"ch{n}.txt").read_text()
                try:  # before anything else: the last version as `film lint` stages it, or one line
                    lints_ = await asyncio.to_thread(Lints, film, n)
                    lints = lints_
                except (Exception, SystemExit) as e:
                    raise stop(root, f"the last version does not stage, so what the note changes cannot be checked "
                                     f"({_first(e).removeprefix('film: ')})",
                               [f"ch{n}.txt"]) from None
                every_base = tuple(
                    c
                    for idx, s in enumerate(lints_.seens, 1)
                    if idx != n
                    for x in s.ch.sentences
                    for c in x.changes
                )
                prev_fig_seen: lint.Seen | None = lints_.seens[n - 2] if n > 1 and len(lints_.seens) >= n - 1 else None
                def _validate_fig_candidate(t: str, c: story.Chapter, p: story.Plan) -> None:
                    end = time.monotonic() + VALIDATE_WAIT
                    _VALIDATION_DEADLINE.at = end
                    try:
                        _validate_candidate(
                            film, loop, n, t, c, p,
                            every=(*every_base, *(d for s in c.sentences for d in s.changes)),
                            deadline_at=end,
                            prev_seen=prev_fig_seen,
                        )
                    except BaseException:
                        _VALIDATION_DEADLINE.at = None
                        raise

                def _repair_validate_fig_candidate(
                    t: str, c: story.Chapter, p: story.Plan, obs: list[story.Refusal]
                ) -> None:
                    end = time.monotonic() + VALIDATE_WAIT
                    _VALIDATION_DEADLINE.at = end
                    try:
                        _validate_candidate(
                            film, loop, n, t, c, p,
                            every=(*every_base, *(d for s in c.sentences for d in s.changes)),
                            deadline_at=end,
                            allow_shortfall=True,
                            observed=obs,
                            prev_seen=prev_fig_seen,
                        )
                    except BaseException:
                        _VALIDATION_DEADLINE.at = None
                        raise

                validate_fig: Callable[[str, story.Chapter, story.Plan], None] | None = (
                    _validate_fig_candidate
                    if getattr(lints_.answer, "__func__", None) is _REAL_LINTS_ANSWER
                    else None
                )
                repair_validate_fig: Callable[[str, story.Chapter, story.Plan, list[story.Refusal]], None] | None = (
                    _repair_validate_fig_candidate
                    if getattr(lints_.answer, "__func__", None) is _REAL_LINTS_ANSWER
                    else None
                )
                last_fig_fault: list[tuple[story.Refusal, str]] = []

                def _redo_fig_writer(warn: str, rec: folder.AttemptRecorder | None) -> tuple[story.Chapter, str]:
                    try:
                        return _call_chapter(
                            noted, n, heard, audience, warn, rec,
                            grow=True, previous=last, keep=lints_.keep, pace=pace_val,
                            text_min=film.text_min, validate=validate_fig,
                            repair_validate=repair_validate_fig,
                            drawings=_ready_drawings(film, noted),
                            prev_fault=last_fig_fault[-1] if last_fig_fault else None,
                        )
                    except story.Refusal as err:
                        last_fig_fault.append((err, err.text))
                        raise
                    finally:
                        _VALIDATION_DEADLINE.at = None

                try:
                    ch, text = await asyncio.to_thread(
                        lints_.timed,
                        f"ch{n} answer",
                        lambda: once_more(
                            _redo_fig_writer,
                            f"ch{n}",
                            ch_rec,
                        ),
                    )
                except writers.Declined as d:
                    raise SystemExit(f"redo: the note cannot be met in this film: {d}; nothing was changed") from None
                except story.Refusal:
                    raise stop(root, f"chapter {n}'s {WRITERS} writers each wrote lines the parser refused, so the note was not met "
                                     f"(\"{ask}\")", [f"ch{n}.txt"]) from None
                except Exception as e:  # a call that timed out or died: one line, as for any note not met
                    raise stop(root, f"chapter {n}'s writer could not answer ({_first(e)})", [f"ch{n}.txt"]) from None
                text, said = writers.asides(text)
                if new := figure.asked(text, plan):
                    what = "; ".join(f"{', '.join(names)} in the figure {fid}" for fid, names in new.items())
                    files = [*(f"cast/{fid}.svg" for fid in new), f"ch{n}.txt"]
                    try:
                        cand_plan, ch = await asyncio.to_thread(
                            lints_.timed, f"ch{n} grow",
                            lambda: grow(plan, n, text, new, pace=grow_pace, f=film.f, text_min=film.text_min),
                            [f"ch{n} answer"],
                        )
                        if validate_fig is not None:
                            await asyncio.to_thread(
                                _validate_candidate,
                                film, loop, n, text, ch, cand_plan,
                                (*every_base, *(d for s in ch.sentences for d in s.changes)),
                                allow_shortfall=True,
                                prev_seen=prev_fig_seen,
                            )
                    except story.Refusal:
                        raise stop(root, f"the note needed new parts ({what}), and the parser refused the drawer's additions "
                                         "twice", files) from None
                    except Exception as e:
                        raise stop(root, f"the note needed new parts ({what}), and the drawer could not answer ({_first(e)})",
                                   files) from None
                    film.plan = cand_plan
                    for fid in new:
                        film.f.write(f"cast/{fid}.svg", film.plan.figures[fid].source)
                    log({"what": "grow", "added": {fid: list(names) for fid, names in new.items()}})
                lints_.flush()  # the note is met: its steps go to times.jsonl
                _draw_cast_from_disk(film)
                done_ch = ch
                write = lambda: (done_ch, text)
                await chapter(film, n, write, fresh=True)
            else:
                prev_redo_seen = await asyncio.to_thread(_stage_prev_chapter, film, plan, n)

                def _redo_write() -> tuple[story.Chapter, str]:
                    last_redo_fault: list[tuple[story.Refusal, str]] = []

                    def attempt_redo(warn: str, rec: folder.AttemptRecorder | None) -> tuple[story.Chapter, str]:
                        try:
                            return _call_chapter(
                                noted, n, heard, audience, warn, rec,
                                pace=pace_val, text_min=film.text_min,
                                validate=lambda t, c, p: _validate_candidate(
                                    film, loop, n, t, c, p, prev_seen=prev_redo_seen,
                                ),
                                repair_validate=lambda t, c, p, obs: _validate_candidate(
                                    film, loop, n, t, c, p, allow_shortfall=True, observed=obs,
                                    prev_seen=prev_redo_seen,
                                ),
                                drawings=_ready_drawings(film, noted),
                                prev_fault=last_redo_fault[-1] if last_redo_fault else None,
                            )
                        except story.Refusal as err:
                            last_redo_fault.append((err, err.text))
                            raise

                    try:
                        return once_more(
                            attempt_redo,
                            f"ch{n}",
                            ch_rec,
                        )
                    except story.Refusal as r:
                        raise given_up(f"chapter {n}'s", r) from None
                await chapter(film, n, _redo_write, fresh=True)

            cleared_refused = folder.clear_refused(film.f.root, n)
            line_fut: asyncio.Future[str] | None = None
            if not run_qc and lints is not None and ch is not None and said is not None:
                line_fut = asyncio.ensure_future(asyncio.to_thread(summary, lints, ch, said))
            done = await _load_chapters_into_film(film)

            if not run_qc:
                await finish(film, [e for _, e in done])
                if cleared_refused and (film.f / "faults.txt").is_file():
                    await asyncio.to_thread(qc_.refresh_standing, film.f)
                if not film.voice.is_local:
                    log(f"elevenlabs characters newly paid for: {film.speaker.paid}")
                if lints is not None and line_fut is not None:
                    say(await line_fut)
                    lints.flush()
            else:
                assert film.plan is not None
                t_before_qc = time.monotonic()
                req_path = film.f / "request.txt"
                req_str = req_path.read_text(encoding="utf-8").strip() if req_path.is_file() else film.plan.title

                final_ch, final_ref, ch_reports, last_qc_step, changed = await _qc_loop_chapter(
                    film,
                    n,
                    done[n - 1][0],
                    done[n - 1][1],
                    request=req_str,
                    audience=audience,
                    max_rounds=qc_rounds,
                    listen=listen,
                    agy_bin=agy_bin,
                    after_step=film.file_steps[n],
                    command="redo",
                    concurrent_chapters=False,
                )
                done[n - 1] = (final_ch, final_ref)
                if changed:
                    done = await _refresh_chapters_after_qc(film, done)
                final_steps: list[object] = [
                    last_qc_step if k == n else film.file_steps[k]
                    for k in range(1, len(done) + 1)
                    if k == n or k in film.file_steps
                ]
                path = await finish(film, [e for _, e in done], after=final_steps, announce=False)
                faults = await asyncio.to_thread(qc_.refresh_standing, film.f)
                for line in qc_.format_report(faults, ch_reports):
                    say(line)
                _print_qc_wallclock(film, t_before_qc, ch_reports, rounds=qc_rounds)
                say(f"film {path}")
                if changed:
                    for lint_line in _scoped_length_lint_lines(
                        final_ch, 1.0 if film.voice.is_local else film.voice.pace,
                    ):
                        say(lint_line)
                log(film.waited_on("film"))
                if not film.voice.is_local:
                    log(f"elevenlabs characters newly paid for: {film.speaker.paid}")
                if lints is not None and said is not None:
                    say(await asyncio.to_thread(summary, lints, final_ch, said))
                    lints.flush()
        finally:
            await film.aclose()
