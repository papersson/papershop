"""Command-line argument parsing and entry point for `bin/film`."""
from __future__ import annotations

import argparse
import asyncio
import sys
import traceback
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NoReturn

from .. import basis, judge, lint, status, story, words
from ..pictures import frames, stage

from .build import ValidationTimeout, inspect_film, render, sheet, still
from .polish import qc
from .session import _leave, _live_eleven, folder_of, log, with_basis
from .workflows import make, redo


def main(argv: Sequence[str] | None = None) -> NoReturn:
    p = argparse.ArgumentParser(prog="film", description="A narrated explainer film from one sentence.")
    sub = p.add_subparsers(dest="command", required=True)
    m = sub.add_parser("make")
    m.add_argument("--request", required=True)
    m.add_argument("--depth", choices=story.VALID_DEPTHS, default=story.DEFAULT_DEPTH,
                   help="conceptual depth sizing runtime: quick (~2-4 min), mechanism (~4-7 min, default), deep (~7-11 min)")
    m.add_argument("--minutes", type=float, default=None,
                   help="optional explicit runtime ceiling in minutes (overrides --depth default)")
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--source", type=Path)
    m.add_argument("--basis", type=Path, help="shared series basis folder (cast/, pronunciations.txt, terms.txt); saved to basis.txt")
    m.add_argument("--audience", help="who watches and what they already know, in one sentence")
    m.add_argument("--ways", help=f"how the film leads the eye, of: {', '.join(story.WAYS)} (\"strong, underline\")")
    m.add_argument("--voice", help="narration voice: local (default), elevenlabs (spuds), elevenlabs:jon, elevenlabs:max, or elevenlabs:<voice id>")
    m.add_argument("--fps", type=int, choices=stage.VALID_FPS, default=stage.FPS,
                   help="output frame rate: 30 (default for quick drafts) or 60")
    m.add_argument("--qc", action=argparse.BooleanOptionalAction, default=True,
                   help="run QC on each rendered chapter (default: on; --no-qc to skip)")
    m.add_argument("--qc-rounds", type=int, default=0,
                   help="maximum QC rewrite rounds per chapter (default: 0, report only)")
    m.add_argument("--listen", action="store_true", help="also watch and listen to each chapter's video with agy")
    r = sub.add_parser("redo")
    r.add_argument("--film", type=Path, required=True)
    r.add_argument("--chapter", type=int)
    scope_grp = r.add_mutually_exclusive_group()
    scope_grp.add_argument("--sentence", help="revise only sentences K or K-L of --chapter (1-based)")
    scope_grp.add_argument("--film-sentence", help="revise only film-wide sentences K or K-L (1-based; no --chapter needed)")
    r.add_argument("--words-only", action="store_true",
                   help="the note is about the narration alone; the directions stay as they are")
    r.add_argument("--note")
    r.add_argument("--basis", type=Path, help="shared series basis folder (cast/, pronunciations.txt, terms.txt); saved to basis.txt")
    r.add_argument("--qc", action=argparse.BooleanOptionalAction, default=True,
                   help="run QC on the rendered chapter (default: on; --no-qc to skip)")
    r.add_argument("--qc-rounds", type=int, default=0,
                   help="maximum QC rewrite rounds on the chapter (default: 0, report only)")
    r.add_argument("--listen", action="store_true", help="also watch and listen to the chapter's video with agy")
    r = sub.add_parser("render", help="the film again from the text in its folder, with no writer or drawer")
    r.add_argument("film", type=Path)
    r.add_argument("--chapter", type=int)
    r.add_argument("--voice", help="write or change voice.txt and render with this voice: local, elevenlabs, elevenlabs:jon, elevenlabs:max, or elevenlabs:<voice id>")
    r.add_argument("--keep-speech", action="store_true",
                   help="keep the local voice's spoken sentences in kokoro_cache/ so every machine renders from the same samples")
    r.add_argument("--fps", type=int, choices=stage.VALID_FPS,
                   help="write or change fps.txt and render at 30 or 60 fps")
    r.add_argument("--chapters", action="store_true",
                   help="embed clickable MP4 chapter markers losslessly into film.mp4")
    r.add_argument("--basis", type=Path, help="shared series basis folder (cast/, pronunciations.txt, terms.txt); saved to basis.txt")
    r = sub.add_parser("sheet", help="one numbered still per sentence, nine to a sheet")
    r.add_argument("film", type=Path)
    r.add_argument("--out", type=Path)
    r.add_argument("--grayscale", action="store_true",
                   help="also write a grayscale luminance-hierarchy sheet beside each colour sheet")
    r.add_argument("--basis", type=Path, help="override shared series basis folder read-only for this run")
    r = sub.add_parser("still", help="one frame at full size")
    r.add_argument("film", type=Path)
    which = r.add_mutually_exclusive_group(required=True)
    which.add_argument("--sentence", type=int)
    which.add_argument("--at", type=float)
    r.add_argument("--out", type=Path)
    r.add_argument("--basis", type=Path, help="override shared series basis folder read-only for this run")
    r = sub.add_parser("lint", help="what a viewer would see wrong in motion, sentence by sentence; exit 1 with findings")
    r.add_argument("film", type=Path)
    r.add_argument("--chapter", type=int)
    r.add_argument("--json", action="store_true", help="the findings as a list of objects")
    r.add_argument("--only", help="comma-separated rule ids to run alone (one finding per line: <id> ch<N> s<N> <start>s: <message>)")
    r.add_argument("--texts", action="store_true", help="print every text visibly on screen during each sentence")
    r = sub.add_parser("inspect", help="read-only per-frame SVG hashes and sound sample digests as JSON")
    r.add_argument("film", type=Path)
    r.add_argument("--chapter", type=int)
    r.add_argument("--basis", type=Path, help="override shared series basis folder read-only for this run")
    r = sub.add_parser("status", help="inspect on-disk state of one or more film folders")
    r.add_argument("roots", nargs="*", type=Path, help="film folder(s) or parent directories to scan (default: current directory)")
    r.add_argument("--json", action="store_true", dest="as_json", help="emit structured JSON to stdout")
    r.add_argument("--html", type=Path, dest="html_out", help="write a zero-server mobile-friendly HTML dashboard to OUT")
    r.add_argument("--state", choices=status.ALL_STATES, help="filter output to a single state")
    r = sub.add_parser("qc", help="run QC on each rendered chapter and list standing faults")
    r.add_argument("film", type=Path)
    r.add_argument("--chapter", type=int)
    r.add_argument("--rounds", type=int, default=0,
                   help="maximum QC rewrite rounds per chapter (default: 0, report only)")
    r.add_argument("--listen", action="store_true", help="also watch and listen to each chapter's video with agy")
    r = sub.add_parser("score", help="lint's findings and measured numbers in eight dimensions, and what the film "
                                     "shows; with --against, better, same or worse than a saved card. Exit 0 same or "
                                     "better, 1 worse or shows less, 2 could not compare")
    r.add_argument("film", type=Path)
    r.add_argument("--chapter", type=int)
    r.add_argument("--json", action="store_true", help="the whole card as JSON")
    r.add_argument("--save", type=Path, help="write the card as JSON, the baseline; not when --against fails")
    r.add_argument("--against", type=Path, help="a saved card of this film to compare with")
    r.add_argument("--cut", help="what was cut and why: the film may show less than its baseline")
    r.add_argument("--added", help="ids of parts or members added on request, comma separated: left out of the counts "
                                   "they only grow by existing (most lit, busiest ten seconds) in the comparison")
    r.add_argument("--why", help="why a saved card is replaced; the earlier one is kept under history")
    j = sub.add_parser("judge", help="blind pairs for a judge, scored against the user's own picks").add_subparsers(
        dest="act", required=True)
    r = j.add_parser("blind", help="every pick as two blind sets, one the other's mirror, the key outside them")
    r.add_argument("picks", type=Path)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--round", type=int)
    r.add_argument("--seed", type=int, default=1)
    r = j.add_parser("score", help="a judge's answers on both sets against the picks, and its licence; "
                                   "PICKS NAME scores the answers it sealed on pairs before the user picked, over "
                                   "all rounds (--round N: that round only)")
    r.add_argument("picks", type=Path)
    r.add_argument("dir", help="the blind set; or, alone, the judge's name")
    r.add_argument("name", nargs="?")
    r.add_argument("--round", type=int)
    r = j.add_parser("pair", help="one sentence's still before and after one change, blind in both orders; the two "
                                  "film folders are not kept, so the key records their stills' hashes, each film's "
                                  "request or title and the sentence's words")
    r.add_argument("old", type=Path)
    r.add_argument("new", type=Path)
    which = r.add_mutually_exclusive_group(required=True)
    which.add_argument("--sentence", type=int)
    which.add_argument("--at", type=float)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--about", required=True, choices=judge.KINDS, help="what the change is a change of")
    r = j.add_parser("verdict", help="new, old, undecided or ask the user: exit 0, 1, 3, 4 (2 refused)")
    r.add_argument("dir", type=Path)
    r.add_argument("name")
    r.add_argument("--licence", type=Path, help="the judge's licence; checked again here, and the pair's kind read from its key")
    r.add_argument("--picks", type=Path, help="the picks folder whose verdicts log this verdict goes to, without a licence")
    r = j.add_parser("add", help="the user's own verdict on a pair, added to their picks")
    r.add_argument("picks", type=Path)
    r.add_argument("dir", type=Path)
    r.add_argument("--choice", required=True, choices=judge.CHOICES)
    r.add_argument("--about", choices=judge.KINDS, help="the pair's own kind; refused if it differs")
    r.add_argument("--unsure", action="store_true")
    r.add_argument("--note", default="")
    r.add_argument("--new-round", action="store_true")
    a = p.parse_args(argv)
    if a.command == "lint":  # 0 clean, 1 findings, 2 not staged: no writer, drawer or render to wait for
        code = lint.main(a.film, a.chapter, a.json, a.only, a.texts)
        (_leave if _live_eleven() else sys.exit)(code)
    if a.command == "score":
        from .. import score
        code = score.main(a.film, a.chapter, a.json, a.save, a.against, a.cut, a.why, a.added)
        (_leave if _live_eleven() else sys.exit)(code)
    if a.command == "judge":  # no model call: blind sets, scores, verdicts and picks (judge.py)
        sys.exit(judge.main(a))
    if a.command == "status":
        sys.exit(
            status.run_status(
                a.roots,
                as_json=bool(a.as_json),
                html_out=a.html_out,
                state_filter=status.parse_state_filter(a.state),
            )
        )

    async def run() -> None:
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(96))  # sentences, calls, drawings
        if a.command == "make":
            if not a.qc and a.qc_rounds > 0:
                raise SystemExit("film: --no-qc cannot be combined with --qc-rounds")
            if a.basis is not None:
                basis.attach_basis(a.out, a.basis)
            source = a.source.read_text(errors="replace") if a.source else None
            target_minutes = story.minutes_for_depth(a.depth, a.minutes)
            with with_basis(a.basis):
                if a.fps != stage.FPS:
                    await make(
                        a.request, max(1, round(target_minutes)), a.out, source, a.audience, a.ways, a.voice,
                        qc=a.qc, qc_rounds=a.qc_rounds, listen=a.listen, fps=a.fps,
                    )
                else:
                    await make(
                        a.request, max(1, round(target_minutes)), a.out, source, a.audience, a.ways, a.voice,
                        qc=a.qc, qc_rounds=a.qc_rounds, listen=a.listen,
                    )
        elif a.command == "render":
            if a.basis is not None:
                folder_of(a.film)
                basis.attach_basis(a.film, a.basis)
            with with_basis(a.basis):
                if a.fps is not None and a.chapters:
                    await render(a.film, a.chapter, a.voice, a.keep_speech, fps=a.fps, embed_chapters=True)
                elif a.fps is not None:
                    await render(a.film, a.chapter, a.voice, a.keep_speech, fps=a.fps)
                elif a.chapters:
                    await render(a.film, a.chapter, a.voice, a.keep_speech, embed_chapters=True)
                else:
                    await render(a.film, a.chapter, a.voice, a.keep_speech)
        elif a.command == "sheet":
            with with_basis(a.basis):
                if a.grayscale:
                    await asyncio.to_thread(sheet, a.film, a.out, grayscale=True)
                else:
                    await asyncio.to_thread(sheet, a.film, a.out)
        elif a.command == "still":
            with with_basis(a.basis):
                await asyncio.to_thread(still, a.film, a.sentence, a.at, a.out)
        elif a.command == "inspect":
            with with_basis(a.basis):
                await asyncio.to_thread(inspect_film, a.film, a.chapter)
        elif a.command == "qc":
            if a.rounds != 0:
                await asyncio.to_thread(qc, a.film, a.chapter, a.listen, a.rounds)
            else:
                await asyncio.to_thread(qc, a.film, a.chapter, a.listen)
        else:
            if not a.qc and a.qc_rounds > 0:
                raise SystemExit("film: --no-qc cannot be combined with --qc-rounds")
            if a.basis is not None:
                folder_of(a.film)
                basis.attach_basis(a.film, a.basis)
            with with_basis(a.basis):
                if a.sentence is not None or a.film_sentence is not None:
                    if a.words_only:
                        await redo(
                            a.film, a.chapter, a.note,
                            qc=a.qc, qc_rounds=a.qc_rounds, listen=a.listen,
                            sentence=a.sentence, film_sentence=a.film_sentence,
                            words_only=True,
                        )
                    else:
                        await redo(
                            a.film, a.chapter, a.note,
                            qc=a.qc, qc_rounds=a.qc_rounds, listen=a.listen,
                            sentence=a.sentence, film_sentence=a.film_sentence,
                        )
                else:
                    if a.words_only:
                        raise SystemExit("film: --words-only requires --sentence or --film-sentence")
                    if a.chapter is None:
                        raise SystemExit("film: redo requires --chapter unless --film-sentence is given")
                    await redo(a.film, a.chapter, a.note, qc=a.qc, qc_rounds=a.qc_rounds, listen=a.listen)

    code, loop = 0, asyncio.new_event_loop()
    try:  # not asyncio.run: on leaving it would wait for every thread, a late second attempt among them
        loop.run_until_complete(run())
    except SystemExit as e:  # a refusal: its own words and nothing after them
        if isinstance(e.code, str):
            log(e.code)
        code = e.code if isinstance(e.code, int) else 1
    except (basis.BasisError, words.VoiceError, frames.ToolChangedError, ValidationTimeout) as e:  # plain one-line refusal (basis, voice layer, replaced tool, or validation deadline)
        log(f"film: {e}")
        code = 1
    except Exception as e:
        traceback.print_exc()
        log(f"film: {e}")
        code = 1
    # Leave now: a second attempt still writing or a stalled voice request past drain is not waited for.
    _leave(code)
