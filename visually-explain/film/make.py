"""The order of work: plan, fan out, assemble, announce (DESIGN.md, "The path").

A build graph on asyncio: each step starts the moment what it needs exists, and nothing else waits.
Model calls and the voice block on other processes, so they run in threads; the frames bring their own
process pool. Every step's start and end goes to times.jsonl with the steps it waited for, so the
path the film waited on can be walked back from its last step.
"""
from __future__ import annotations

import argparse
import asyncio
import atexit
import collections
import contextlib
import difflib
import dataclasses
import hashlib
import inspect
import json
import math
import os
import pickle
import re
import sys
import threading
import time
import traceback
from collections.abc import Awaitable, Callable, Generator, Iterable, Iterator, Sequence
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, as_completed, wait as wait_futures
from pathlib import Path
from typing import Literal, NoReturn, assert_never, overload

import numpy as np

from . import cast, figure, folder, judge, lint, screens, sound, story, sync, taste, words, writers
from . import qc as qc_
from .direction import (
    Dim,
    Direction,
    Draw,
    Exit,
    Hide,
    Hold,
    Home,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    Pose,
    Show,
    Target,
    Tint,
    Type,
    Write,
)
from .folder import Folder
from .pictures import frames, stage

DRAWER, STANDBY = "opus", "sonnet"  # opus draws best; sonnet is the second attempt for a late drawing
LATE = 25.0  # s: an opus drawing takes 15 to 22 s, so one still going at 25 is stuck, not slow
DRAWING_FLOOR_48 = (
    " All on-screen text is set at 48 px or larger, so a tight label makes the whole member too wide to fit beside others."
)


def say(line: str) -> None:
    print(line, flush=True)


def log(entry: object) -> None:
    print(json.dumps(entry) if isinstance(entry, dict) else entry, file=sys.stderr, flush=True)


DRAIN_TIMEOUT = 60.0  # s: already-sent ElevenLabs requests get up to 60 s to arrive and cache on error
_LIVE_LOCK = threading.Lock()
_LIVE_ELEVEN = 0


def _live_eleven() -> int:
    with _LIVE_LOCK:
        return _LIVE_ELEVEN


class Speaker:
    """One speaking adapter per film: engine, caches, previous_text, lazy key, paid count, and drain on error."""

    def __init__(self, f: Folder, voice: words.VoiceConfig = words.LOCAL, keep_speech: bool = False) -> None:
        self.f, self.voice, self.paid, self.keep_speech = f, voice, 0, keep_speech
        self._lock = threading.Lock()
        self._key_lock = threading.Lock()
        self._idle = threading.Condition(self._lock)
        self._active = 0
        self._error: Exception | None = None
        self._key_box: list[str | None] = []
        self._drain_deadline: float | None = None

    def _on_paid(self, chars: int) -> None:
        with self._lock:
            self.paid += chars

    def _get_key(self) -> str | None:
        with self._key_lock:
            if not self._key_box:
                self._key_box.append(words.eleven_key())
            return self._key_box[0]

    def _fail(self, err: Exception | None = None) -> Exception | None:
        with self._lock:
            if err is not None and self._error is None:
                self._error = err
            return self._error

    def pairs(self, sentences: Sequence[story.Sentence]) -> list[tuple[str, str | None]]:
        return [(s.text, None if self.voice.is_local or not i else sentences[i - 1].text) for i, s in enumerate(sentences)]

    def speak(
        self,
        text: str,
        previous_text: str | None = None,
        on_miss: Callable[[], object] | None = None,
        use_index: bool = True,
    ) -> words.Spoken:
        global _LIVE_ELEVEN
        pass_miss = on_miss is not None and _accepts_kw(words.speak, "on_miss")
        pass_idx = not use_index and _accepts_kw(words.speak, "use_index")
        if on_miss is not None and not pass_miss:
            on_miss()  # monkeypatched words.speak without on_miss: treat as synthesized
        if self.voice.is_local:
            ws = story.split_words(text)
            vc = self.f.cache / "voice"
            if self.keep_speech:
                lc = self.f.root / words.LOCAL_CACHE
                if pass_miss and pass_idx:
                    return words.speak(text, ws, vc, local_cache=lc, keep_speech=True, on_miss=on_miss, use_index=False)
                if pass_miss:
                    return words.speak(text, ws, vc, local_cache=lc, keep_speech=True, on_miss=on_miss)
                if pass_idx:
                    return words.speak(text, ws, vc, local_cache=lc, keep_speech=True, use_index=False)
                return words.speak(text, ws, vc, local_cache=lc, keep_speech=True)
            if pass_miss and pass_idx:
                return words.speak(text, ws, vc, on_miss=on_miss, use_index=False)
            if pass_miss:
                return words.speak(text, ws, vc, on_miss=on_miss)
            if pass_idx:
                return words.speak(text, ws, vc, use_index=False)
            return words.speak(text, ws, vc)
        with self._lock:
            if self._error is not None:
                raise self._error
            self._active += 1
        with _LIVE_LOCK:
            _LIVE_ELEVEN += 1
        try:
            ws = story.split_words(text)
            vc = self.f.cache / "voice"
            ec = self.f.root / "elevenlabs_cache"
            if pass_miss and pass_idx:
                return words.speak(text, ws, vc, voice=self.voice, previous_text=previous_text, eleven_cache=ec,
                                   on_paid=self._on_paid, key_fn=self._get_key, stop=self._fail, on_miss=on_miss, use_index=False)
            if pass_miss:
                return words.speak(text, ws, vc, voice=self.voice, previous_text=previous_text, eleven_cache=ec,
                                   on_paid=self._on_paid, key_fn=self._get_key, stop=self._fail, on_miss=on_miss)
            if pass_idx:
                return words.speak(text, ws, vc, voice=self.voice, previous_text=previous_text, eleven_cache=ec,
                                   on_paid=self._on_paid, key_fn=self._get_key, stop=self._fail, use_index=False)
            return words.speak(text, ws, vc, voice=self.voice, previous_text=previous_text, eleven_cache=ec,
                               on_paid=self._on_paid, key_fn=self._get_key, stop=self._fail)
        except Exception as e:
            self._fail(e)
            raise
        finally:
            with _LIVE_LOCK:
                _LIVE_ELEVEN -= 1
            with self._lock:
                self._active -= 1
                if self._active == 0:
                    self._idle.notify_all()

    def drain(self, timeout: float | None = None) -> None:
        """Stop starting new requests and wait up to `timeout` s for already-sent requests to finish and cache."""
        wait = DRAIN_TIMEOUT if timeout is None else timeout
        with self._lock:
            if self._error is None:
                self._error = words.VoiceError("speaking stopped after an earlier error")
            if self._drain_deadline is None:
                self._drain_deadline = time.monotonic() + wait
            deadline = self._drain_deadline
            while self._active > 0 and (left := deadline - time.monotonic()) > 0:
                self._idle.wait(timeout=left)

    @contextlib.contextmanager
    def pool(self) -> Generator[Callable[[str, str | None], Future[words.Spoken]]]:
        if self.voice.is_local:
            with ThreadPoolExecutor(words.WORKERS) as ex:
                yield lambda text, prev=None: ex.submit(self.speak, text, prev)
            return
        ex = ThreadPoolExecutor(words.ELEVEN_CONCURRENCY)
        try:
            yield lambda text, prev=None: ex.submit(self.speak, text, prev)
        except BaseException:
            ex.shutdown(wait=False, cancel_futures=True)
            self.drain()
            raise
        else:
            ex.shutdown(wait=True)


class Film:
    """What one film's steps share: its folder, its clock, its drawings, the voice and the cores."""

    def __init__(
        self,
        root: Path,
        voice: words.VoiceConfig = words.LOCAL,
        f: Folder | None = None,
        command: folder.Command | None = None,
        text_min: int = stage.TEXT_MIN,
        keep_speech: bool = False,
    ) -> None:
        self.f = f if f is not None else Folder(root)
        self.steps: dict[str, tuple[float, float, list[str], bool]] = {}
        self.drawings: dict[tuple[story.Member, str], asyncio.Task[tuple[str, cast.Drawing]]] = {}
        self._step_names: dict[object, str] = {}
        self.command: folder.Command | None = command
        self.text_min: int = text_min
        self.speaker, self.voice = Speaker(self.f, voice, keep_speech=keep_speech), voice
        self.plan: story.Plan | None = None
        self.look: cast.Look | None = None
        self.plan_step: asyncio.Task[tuple[story.Plan, str]] | None = None
        self.file_steps: dict[int, asyncio.Task[None]] = {}
        self.every: tuple[Direction, ...] = ()  # every chapter's changes, once all are known (render): windows are laid out once a film
        self.window_sizes: dict[str, dict[str, object]] | None = None
        self.chapter_sizes: dict[int, dict[str, dict[str, object]]] = {}
        self.chapter_shortfalls: dict[int, tuple[stage.Shortfall, ...]] = {}
        self.chapter_staged: dict[
            int,
            tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]],
        ] = {}
        self.chapter_ready: dict[
            int,
            tuple[
                dict[str, tuple[str, cast.Drawing]],
                list[words.Spoken],
                asyncio.Future[list[words.Spoken]],
                asyncio.Future[dict[str, tuple[str, cast.Drawing]]],
            ],
        ] = {}
        self.newly_spoken: set[str | tuple[str, str | None]] = set()
        self.cores = asyncio.Semaphore(1)  # a render fills every core: one at a time, so the first chapter is first
        # Sentences wait here, chapter 1's first, and only as many go to the pool as it has workers: a later
        # chapter's sentences never queue in the pool ahead of an earlier one's.
        self.sentences: asyncio.PriorityQueue[
            tuple[int, int, str | tuple[str, str | None], str, str | None, asyncio.Future[words.Spoken]]
        ] = asyncio.PriorityQueue()
        self.said: dict[str | tuple[str, str | None], asyncio.Future[words.Spoken]] = {}
        voice_workers = words.WORKERS if voice.is_local else words.ELEVEN_CONCURRENCY
        self.voices = [asyncio.ensure_future(self._voice()) for _ in range(voice_workers)]

    def close(self) -> None:
        writers.drain_records()
        if self.voice.is_local:
            return
        for v in self.voices:
            v.cancel()
        self.speaker.drain()

    def start_step[T](
        self,
        name: str,
        work: Awaitable[T] | Callable[[], Awaitable[T]],
        after: Iterable[object] = (),
        *,
        meta: dict[str, object] | Callable[[], dict[str, object]] | None = None,
    ) -> asyncio.Task[T]:
        """Launch `step` as a named Task handle so downstream steps can await it and derive `after` from it."""
        task = asyncio.ensure_future(self.step(name, work, after=after, meta=meta))
        self._step_names[task] = name
        return task

    async def step[T](
        self,
        name: str,
        work: Awaitable[T] | Callable[[], Awaitable[T]],
        after: Iterable[object] = (),
        *,
        meta: dict[str, object] | Callable[[], dict[str, object]] | None = None,
    ) -> T:
        """Run a step after awaiting every prerequisite step handle in `after`, deriving the
        recorded `after` list solely from the step handles that were actually awaited."""
        deps: list[asyncio.Future[object]] = [d for d in after if isinstance(d, asyncio.Future)]
        if deps:
            await asyncio.gather(*deps)
        dep_names = [self._step_names[d] for d in deps if d in self._step_names]
        start = time.monotonic()
        try:
            coro: Awaitable[T] = work if isinstance(work, Awaitable) else work()
            return await coro
        finally:
            end = time.monotonic()
            extra: dict[str, object] = dict(meta) if isinstance(meta, dict) else (dict(meta()) if meta is not None else {})
            cached = bool(extra.get("cached", False))
            self.steps[name] = (start, end, dep_names, cached)
            self.f.time(name, start, end, dep_names, **extra)

    def note_cached(self, name: str, after: Iterable[object] = (), *, reason: str = "cached") -> asyncio.Future[None]:
        """Record a cached step whose `after` list is derived from already-completed prerequisite handles."""
        dep_names = [self._step_names[d] for d in after if isinstance(d, asyncio.Future) and d in self._step_names]
        now = time.monotonic()
        self.steps[name] = (now, now, dep_names, True)
        self.f.time(name, now, now, dep_names, cached=True, reason=reason)
        done: asyncio.Future[None] = asyncio.Future(loop=asyncio.get_running_loop())
        done.set_result(None)
        self._step_names[done] = name
        return done

    def waited_on(self, last: str) -> str:
        """Back from the last step, always through what it waited for longest; the longest step on that path."""
        elapsed = time.monotonic() - self.f.t0
        non_cached = [s for s, info in self.steps.items() if not info[3]]
        if not non_cached:
            return f"the film waited longest on nothing (cached): 0.0 s of {elapsed:.1f} s (path: cached)"
        if last not in self.steps or self.steps[last][3]:
            last = max(non_cached, key=lambda s: self.steps[s][1])
        path: list[str] = []
        name: str | None = last
        while name is not None and name in self.steps:
            path.append(name)
            deps = [a for a in self.steps[name][2] if a in self.steps]
            live = [a for a in deps if not self.steps[a][3]]
            pool = live or deps
            name = max(pool, key=lambda a: self.steps[a][1], default=None)
        took = lambda s: 0.0 if self.steps[s][3] else self.steps[s][1] - self.steps[s][0]
        worst = max(path, key=took)
        return (f"the film waited longest on {worst}: {took(worst):.1f} s of {self.steps[last][1] - self.f.t0:.1f} s "
                f"(path: {' < '.join(path)})")

    def say(self, n: int, text: str, previous_text: str | None = None) -> asyncio.Future[words.Spoken]:
        """The sentence spoken, once however often it is asked for: a repaired chapter's lines come again,
        and only the sentences that changed are new."""
        prev = None if self.voice.is_local else previous_text
        key: str | tuple[str, str | None] = text if self.voice.is_local else (text, prev)
        if key not in self.said:
            self.said[key] = asyncio.get_running_loop().create_future()
            self.sentences.put_nowait((n, len(self.said), key, text, prev, self.said[key]))
        return self.said[key]

    def line(self, n: int, line: str) -> None:
        """A line of chapter n as it is written: a local sentence goes to the voice at once. A paid ElevenLabs
        voice waits until the chapter parses, so refused drafts are never paid for and previous_text matches render."""
        if self.voice.is_local and line.startswith("S "):
            self.say(n, story.unmarked(line[2:].strip()))

    async def _voice(self) -> None:
        while True:
            _, _, key, text, prev, done = await self.sentences.get()
            missed = False

            def mark_miss() -> None:
                nonlocal missed
                missed = True

            try:
                res = await asyncio.to_thread(self.speaker.speak, text, prev, mark_miss)
                if missed:
                    self.newly_spoken.add(key)
                if not done.cancelled():
                    done.set_result(res)
            except Exception as e:
                if not done.cancelled():
                    done.set_exception(e)

    def draw(self, member: story.Member, plan: story.Plan, text: str | None = None) -> None:
        """Start member's drawing, unless one of exactly this cast line and look is under way (a repaired plan's
        unchanged lines keep their drawing; one started from a losing attempt's lines is never taken). With
        text, the drawing is compiled from it instead."""
        if (member, plan.look) not in self.drawings:
            meta: dict[str, object] | Callable[[], dict[str, object]]
            if member.id in plan.screens:  # a screen is typeset from its own lines: nobody draws it
                sc = plan.screens[member.id]
                work: Awaitable[tuple[str, cast.Drawing]] = asyncio.to_thread(lambda: ("\n".join(sc.source) + "\n", screens.drawing(sc)))
                meta = {"cached": True, "reason": "screen typeset from plan"}
            elif text is None:
                pass_cmd = self.command is not None and _accepts_kw(drawing, "command")
                pass_floor = self.text_min != stage.TEXT_MIN and _accepts_kw(drawing, "text_min")
                if pass_cmd and pass_floor:
                    work = drawing(self.f, member, plan, command=self.command, text_min=self.text_min)
                elif pass_cmd:
                    work = drawing(self.f, member, plan, command=self.command)
                elif pass_floor:
                    work = drawing(self.f, member, plan, text_min=self.text_min)
                else:
                    work = drawing(self.f, member, plan)
                meta = {"cached": False, "reason": "drawn by model"}
            else:
                k = self.f.drawing_key(text, member)
                work = asyncio.to_thread(lambda: (text, self.f.drawing(text, member)))
                meta = lambda k=k: (
                    {"cached": False, "reason": "drawing changed"}
                    if k in self.f.compiled_drawings
                    else {"cached": True, "reason": "cached"}
                )
            self.drawings[member, plan.look] = self.start_step(f"draw {member.id}", work, meta=meta)

    async def cast_of(self, ids: Sequence[str]) -> dict[str, tuple[str, cast.Drawing]]:
        assert self.plan is not None
        plan = self.plan
        got: dict[str, tuple[str, cast.Drawing]] = dict(
            zip(ids, await asyncio.gather(*(self.drawings[plan.cast[i], plan.look] for i in ids)))
        )
        for i, (text, _) in got.items():
            self.f.write(f"cast/{i}.txt", text)
        return got


async def drawing(
    f: Folder,
    m: story.Member,
    plan: story.Plan,
    command: folder.Command | None = None,
    text_min: int = stage.TEXT_MIN,
) -> tuple[str, cast.Drawing]:
    floor_note = DRAWING_FLOOR_48 if text_min > stage.TEXT_MIN else ""
    raw_drawing = (writers.PROMPTS / "drawing.md").read_text()
    prompt = f"{taste.fill_prompt(raw_drawing, 'drawing').replace('{floor_note}', floor_note)}\n\n{cast.brief(m, plan)}"
    mark = cast.drawn_for(cast.look(plan))  # kept with the drawing: the manner it was drawn in (lint's `manner`)

    type _DrawOutcome = tuple[int, str, str, cast.Drawing, writers.Timing, tuple[story.Refusal, ...]]

    def run_one(n: int, model: str) -> _DrawOutcome:
        raw, timing = writers.ask_timed(prompt, model)
        text = mark + raw
        observed: list[story.Refusal] = []
        try:
            d = (
                f.drawing(text, m, on_refusal=lambda r: observed.extend(r.items))
                if _accepts_kw(f.drawing, "on_refusal")
                else f.drawing(text, m)
            )
        except story.Refusal as r:
            if command is not None:
                f.record_attempt(
                    command=command, for_="drawing", chapter=None, drawing=m.id, writer=1,
                    attempt=n, repair=False, accepted=False, taken=False,
                    refusals=r.items, text=raw, tokens=timing["tokens"], seconds=timing["done"],
                )
            raise
        return n, raw, text, d, timing, tuple(observed)

    def _record_loser(fut: asyncio.Future[_DrawOutcome]) -> None:
        if fut.cancelled() or fut.exception() is not None:
            return
        ln, lraw, _, _, ltiming, lobserved = fut.result()
        if command is not None:
            f.record_attempt(
                command=command, for_="drawing", chapter=None, drawing=m.id, writer=1,
                attempt=ln, repair=False, accepted=True, taken=False,
                refusals=lobserved, text=lraw, tokens=ltiming["tokens"], seconds=ltiming["done"],
            )

    tries: list[asyncio.Task[_DrawOutcome]] = [asyncio.ensure_future(asyncio.to_thread(run_one, 1, DRAWER))]
    done, _ = await asyncio.wait(tries, timeout=LATE)
    if not done or tries[0].exception():
        tries.append(asyncio.ensure_future(asyncio.to_thread(run_one, 2, STANDBY)))
    error: Exception | None = None
    for next_done in asyncio.as_completed(tries):  # the first good drawing wins
        try:
            n, raw, text, d, timing, observed = await next_done
        except Exception as e:
            log({"what": f"draw {m.id}", "failed": str(e)})
            error = e
            continue
        if command is not None:
            f.record_attempt(
                command=command, for_="drawing", chapter=None, drawing=m.id, writer=1,
                attempt=n, repair=False, accepted=True, taken=True,
                refusals=observed, text=raw, tokens=timing["tokens"], seconds=timing["done"],
            )
            for idx, other in enumerate(tries, 1):
                if idx == n:
                    continue
                if other.done():
                    _record_loser(other)
                else:
                    other.add_done_callback(_record_loser)
        return text, d
    raise RuntimeError(f"no drawing of {m.id}: {error}")


class Reading:
    """The plan as it is written: each cast line starts its member's drawing at once."""

    def __init__(self, film: Film, request: str | None = None) -> None:
        self.film = film
        self.one: dict[str, str] = {}
        self.cast: dict[str, story.Member] = {}
        self.request = request

    def line(self, line: str) -> None:
        tag, body = line[:1], line[2:].strip()
        if tag in "TRXL" and line[1:2] == " ":
            self.one[tag] = body
            if tag == "L":  # as writers.plan will keep it (a slip read or replaced, never refused), so a drawing
                self.one[tag] = cast.look_line(self.one.get("T", ""), body, self.request)  # started now: the film's look
        f = [x.strip() for x in body.split("|")]
        if tag != "C" or len(f) != 5 or len(self.one) < 4:
            return  # what the parser would refuse is left to it
        split = lambda s: tuple(x.strip() for x in s.split(",") if x.strip())
        m = story.Member(f[0], f[1], split(f[2]), split(f[3]), f[4])
        if self.film.text_min > stage.TEXT_MIN and (standing := story.standing_name(m)):
            if (raised := stage.size_for_words(m.size, standing, self.film.text_min)) is not None:
                m = dataclasses.replace(m, size=raised)
        self.cast[m.id] = m
        # Members not yet read are missing from this brief: the drawing cannot wait for them.
        self.film.draw(m, story.Plan(self.one["T"], self.one["R"], self.one["X"], self.one["L"], dict(self.cast), {}, ()))


WRITERS = 3  # fresh writers, each with its repair turn, before a plan or a chapter is given up


def warning(r: story.Refusal) -> str:
    """The sentence a fresh writer is told: what the writer before it was refused for, in the parser's
    words (at most their first two lines). When the previous writer's repair repeated the same fault on
    the same beat, say so in the first sentence."""
    said = " ".join(x.strip() for x in str(r).strip().splitlines()[:2])
    if r.repeated:
        return (
            f"This is the same fault as before: {r.repeated}. "
            f"A writer before you was refused for this twice, so change the structure instead of repeating it: {said}"
        )
    return f"A writer before you was refused for this, after its repair, so do not write it that way: {said}"


def once_more[T](
    call: Callable[[str, folder.AttemptRecorder | None], T],
    what: str,
    recorder: folder.AttemptRecorder | None = None,
) -> T:
    """A refused repair gets a fresh writer, and that one's refused repair one more: a film is not lost to two bad
    answers. call(warn, record) writes; the last writer (or the next writer after a repeated fault on the same beat)
    is called with warn, the sentence naming what the one before it was refused for. Refused three times, the last
    Refusal is raised."""
    last: story.Refusal | None = None
    for k in range(1, WRITERS + 1):
        try:
            warn = warning(last) if last is not None and (k == WRITERS or bool(last.repeated)) else ""
            return call(
                warn,
                recorder.for_writer(k) if recorder is not None else None,
            )
        except story.Refusal as e:
            last = e
            log({"what": what, "writer": k, "refused after repair": str(e)})
    assert last is not None
    raise last


def _drawing_in_memory(f: Folder, text: str, member: story.Member) -> cast.Drawing:
    """Compile a drawing without writing `.cache/drawings/<k>.pickle` on a cache miss."""
    return f.drawing(text, member, cache=False) if _accepts_kw(f.drawing, "cache") else f.drawing(text, member)


def _ready_drawings(film: Film, plan: story.Plan) -> dict[str, cast.Drawing]:
    """Already-compiled cast drawings available for the chapter prompt's hidden-part listing."""
    out: dict[str, cast.Drawing] = {}
    for cid, m in plan.cast.items():
        if cid in plan.screens:
            continue
        task = film.drawings.get((m, plan.look))
        if task is not None and task.done() and not task.cancelled():
            try:
                if task.exception() is None:
                    _, d_done = task.result()
                    out[cid] = d_done
                    continue
            except (asyncio.InvalidStateError, asyncio.CancelledError):
                pass
        drawn_path = film.f / f"cast/{cid}.txt"
        if drawn_path.is_file():
            try:
                out[cid] = _drawing_in_memory(film.f, drawn_path.read_text(), m)
            except (OSError, story.Refusal):
                continue
    return out


def _call_plan(
    request: str,
    minutes: int,
    source: str | None,
    on_line: Callable[[str], object],
    audience: str | None,
    warn: str,
    record: folder.AttemptRecorder | None,
    *,
    text_min: int | None = None,
) -> tuple[story.Plan, str]:
    use_record = record is not None and _accepts_kw(writers.plan, "record")
    if text_min is not None and _accepts_kw(writers.plan, "text_min"):
        if use_record and warn:
            return writers.plan(request, minutes, source, log=log, on_line=on_line, audience=audience, warn=warn, record=record, text_min=text_min)
        if use_record:
            return writers.plan(request, minutes, source, log=log, on_line=on_line, audience=audience, record=record, text_min=text_min)
        if warn:
            return writers.plan(request, minutes, source, log=log, on_line=on_line, audience=audience, warn=warn, text_min=text_min)
        return writers.plan(request, minutes, source, log=log, on_line=on_line, audience=audience, text_min=text_min)
    if use_record and warn:
        return writers.plan(request, minutes, source, log=log, on_line=on_line, audience=audience, warn=warn, record=record)
    if use_record:
        return writers.plan(request, minutes, source, log=log, on_line=on_line, audience=audience, record=record)
    if warn:
        return writers.plan(request, minutes, source, log=log, on_line=on_line, audience=audience, warn=warn)
    return writers.plan(request, minutes, source, log=log, on_line=on_line, audience=audience)


def _call_chapter(
    plan: story.Plan,
    n: int,
    on_line: Callable[[str], object],
    audience: str | None,
    warn: str,
    record: folder.AttemptRecorder | None,
    *,
    request: str | None = None,
    grow: bool = False,
    previous: str | None = None,
    keep: Callable[[str, story.Chapter, story.Plan], None] | None = None,
    pace: float | None = None,
    text_min: int | None = None,
    validate: Callable[[str, story.Chapter, story.Plan], None] | None = None,
    repair_validate: Callable[[str, story.Chapter, story.Plan, list[story.Refusal]], None] | None = None,
    drawings: dict[str, cast.Drawing] | None = None,
    prev_fault: tuple[story.Refusal, str] | None = None,
    hedge: bool = True,
    overall_deadline: float | None = None,
    max_repairs: int = 1,
) -> tuple[story.Chapter, str]:
    if _accepts_kw(writers.chapter, "validate") and (
        validate is not None
        or repair_validate is not None
        or (text_min is not None and text_min != stage.TEXT_MIN)
        or not hedge
        or overall_deadline is not None
        or max_repairs != 1
    ):
        if _accepts_kw(writers.chapter, "repair_validate") and _accepts_kw(writers.chapter, "drawings") and _accepts_kw(writers.chapter, "prev_fault"):
            if (
                (not hedge or overall_deadline is not None or max_repairs != 1)
                and _accepts_kw(writers.chapter, "hedge")
                and _accepts_kw(writers.chapter, "overall_deadline")
            ):
                if max_repairs != 1 and _accepts_kw(writers.chapter, "max_repairs"):
                    return writers.chapter(
                        plan,
                        n,
                        log=log,
                        on_line=on_line,
                        request=request or "",
                        audience=audience,
                        grow=grow,
                        previous=previous,
                        keep=keep,
                        warn=warn,
                        pace=1.0 if pace is None else pace,
                        record=record,
                        text_min=text_min,
                        validate=validate,
                        drawings=drawings,
                        prev_fault=prev_fault,
                        repair_validate=repair_validate,
                        hedge=hedge,
                        overall_deadline=overall_deadline,
                        max_repairs=max_repairs,
                    )
                return writers.chapter(
                    plan,
                    n,
                    log=log,
                    on_line=on_line,
                    request=request or "",
                    audience=audience,
                    grow=grow,
                    previous=previous,
                    keep=keep,
                    warn=warn,
                    pace=1.0 if pace is None else pace,
                    record=record,
                    text_min=text_min,
                    validate=validate,
                    drawings=drawings,
                    prev_fault=prev_fault,
                    repair_validate=repair_validate,
                    hedge=hedge,
                    overall_deadline=overall_deadline,
                )
            return writers.chapter(
                plan,
                n,
                log=log,
                on_line=on_line,
                request=request or "",
                audience=audience,
                grow=grow,
                previous=previous,
                keep=keep,
                warn=warn,
                pace=1.0 if pace is None else pace,
                record=record,
                text_min=text_min,
                validate=validate,
                drawings=drawings,
                prev_fault=prev_fault,
                repair_validate=repair_validate,
            )
        if _accepts_kw(writers.chapter, "drawings") and _accepts_kw(writers.chapter, "prev_fault"):
            return writers.chapter(
                plan,
                n,
                log=log,
                on_line=on_line,
                request=request or "",
                audience=audience,
                grow=grow,
                previous=previous,
                keep=keep,
                warn=warn,
                pace=1.0 if pace is None else pace,
                record=record,
                text_min=text_min,
                validate=validate,
                drawings=drawings,
                prev_fault=prev_fault,
            )
        return writers.chapter(
            plan,
            n,
            log=log,
            on_line=on_line,
            request=request or "",
            audience=audience,
            grow=grow,
            previous=previous,
            keep=keep,
            warn=warn,
            pace=1.0 if pace is None else pace,
            record=record,
            text_min=text_min,
            validate=validate,
        )
    use_record = record is not None and _accepts_kw(writers.chapter, "record")
    if grow:
        if use_record and pace is not None and warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, grow=True, previous=previous, keep=keep, pace=pace, warn=warn, record=record)
        elif use_record and pace is not None:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, grow=True, previous=previous, keep=keep, pace=pace, record=record)
        elif use_record and warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, grow=True, previous=previous, keep=keep, warn=warn, record=record)
        elif use_record:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, grow=True, previous=previous, keep=keep, record=record)
        elif pace is not None and warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, grow=True, previous=previous, keep=keep, pace=pace, warn=warn)
        elif pace is not None:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, grow=True, previous=previous, keep=keep, pace=pace)
        elif warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, grow=True, previous=previous, keep=keep, warn=warn)
        else:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, grow=True, previous=previous, keep=keep)
    elif request is not None:
        if use_record and pace is not None and warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, request=request, audience=audience, pace=pace, warn=warn, record=record)
        elif use_record and pace is not None:
            res = writers.chapter(plan, n, log=log, on_line=on_line, request=request, audience=audience, pace=pace, record=record)
        elif use_record and warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, request=request, audience=audience, warn=warn, record=record)
        elif use_record:
            res = writers.chapter(plan, n, log=log, on_line=on_line, request=request, audience=audience, record=record)
        elif pace is not None and warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, request=request, audience=audience, pace=pace, warn=warn)
        elif pace is not None:
            res = writers.chapter(plan, n, log=log, on_line=on_line, request=request, audience=audience, pace=pace)
        elif warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, request=request, audience=audience, warn=warn)
        else:
            res = writers.chapter(plan, n, log=log, on_line=on_line, request=request, audience=audience)
    else:
        if use_record and pace is not None and warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, pace=pace, warn=warn, record=record)
        elif use_record and pace is not None:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, pace=pace, record=record)
        elif use_record and warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, warn=warn, record=record)
        elif use_record:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, record=record)
        elif pace is not None and warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, pace=pace, warn=warn)
        elif pace is not None:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, pace=pace)
        elif warn:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience, warn=warn)
        else:
            res = writers.chapter(plan, n, log=log, on_line=on_line, audience=audience)
    if prev_fault is not None and repair_validate is not None:
        raw = writers.asides(res[1])[0] if grow else res[1]
        used = writers.stand_ins(plan, new, text_min=text_min) if (grow and (new := figure.asked(raw, plan))) else plan
        repair_validate(raw, res[0], used, [])
    elif validate is not None:
        raw = writers.asides(res[1])[0] if grow else res[1]
        used = writers.stand_ins(plan, new, text_min=text_min) if (grow and (new := figure.asked(raw, plan))) else plan
        validate(raw, res[0], used)
    return res


async def check_facts(plan: story.Plan, chapter: story.Chapter) -> story.Chapter:
    """The fact pass goes here, between writing and speaking, beside the drawings (not built yet)."""
    return chapter


def _window_geometry(g: screens.Screen) -> dict[str, object]:
    """Resulting layout geometry of a grown window: box size, part boxes, value slots, wrapped parts,
    and base chrome. Excludes other chapters' literal text values so equal layouts cut off."""
    lay = screens.laid(g)
    return {
        "width": lay.width,
        "height": lay.height,
        "boxes": sorted((k, list(v)) for k, v in lay.boxes.items()),
        "slots": sorted((k, list(v)) for k, v in lay.slots.items()),
        "wrapped": sorted(part for part, _ in g.holds),
        "base": [[part, svg] for part, svg in lay.base],
    }


def window_sizes(plan: story.Plan, changes: Iterable[Direction]) -> dict[str, dict[str, object]]:
    """Resulting layout geometry for every W window in `plan`, computed from `changes`."""
    out: dict[str, dict[str, object]] = {}
    for sid, sc in plan.screens.items():
        pointed: dict[str, list[str]] = {}
        for c in changes:
            match c:
                case Light(who=who, part=part, value=value):
                    if who.member == sid:
                        pointed.setdefault(part, []).append(value)
                case (
                    Pose() | Move() | Link() | Exit() | Type() | Mark() | Hold()
                    | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write()
                ):
                    pass
                case _ as never:
                    assert_never(never)
        g = screens.grown(sc, pointed) if pointed else sc
        out[sid] = _window_geometry(g)
    return out


def _is_type(d: Direction) -> bool:
    match d:
        case Type():
            return True
        case (
            Pose() | Light() | Move() | Link() | Exit() | Mark() | Hold()
            | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write()
        ):
            return False
        case _ as never:
            assert_never(never)


def _is_hold(d: Direction) -> bool:
    match d:
        case Hold():
            return True
        case (
            Pose() | Light() | Move() | Link() | Exit() | Type() | Mark()
            | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write()
        ):
            return False
        case _ as never:
            assert_never(never)


def _direction_key(d: Direction) -> list[object]:
    """Deterministic JSON-serializable key for a direction in chapter cache keys."""
    match d:
        case Pose(who=who, pose=pose, value=value, cue=cue):
            return ["pose", who.member, who.name, pose, value, cue]
        case Light(who=who, part=part, value=value, cue=cue):
            return ["light", who.member, who.name, part, value, cue]
        case Move(who=who, to=to, cue=cue):
            match to:
                case Home():
                    dest: list[object] = ["home"]
                case Target(host=host, part=part):
                    dest = ["dock", host.member, host.name, part]
                case _ as never:
                    assert_never(never)
            return ["move", who.member, who.name, dest, cue]
        case Link(who=who, other=other, cue=cue):
            return ["link", who.member, who.name, other.member, other.name, cue]
        case Exit(who=who, cue=cue):
            return ["exit", who.member, who.name, cue]
        case Type(who=who, first=first, last=last, written=written, cue=cue):
            return ["type", who.member, who.name, first, last, written, cue]
        case Mark(who=who, line=line, written=text, cue=cue):
            return ["mark", who.member, who.name, line, text, cue]
        case Hold(cue=cue):
            return ["hold", cue]
        case Show(diagram=diagram, parts=parts, cue=cue, slow=slow):
            return ["show", diagram, list(parts), cue, slow]
        case Hide(diagram=diagram, parts=parts, cue=cue, slow=slow):
            return ["hide", diagram, list(parts), cue, slow]
        case Dim(diagram=diagram, parts=parts, cue=cue, slow=slow):
            return ["dim", diagram, list(parts), cue, slow]
        case LightInDiagram(diagram=diagram, parts=parts, cue=cue, slow=slow):
            return ["light_in_diagram", diagram, list(parts), cue, slow]
        case Draw(diagram=diagram, parts=parts, cue=cue, slow=slow):
            return ["draw", diagram, list(parts), cue, slow]
        case MoveInDiagram(diagram=diagram, part=part, to=to, cue=cue, slow=slow):
            match to:
                case Home():
                    fig_dest: list[object] = ["home"]
                case str():
                    fig_dest = ["place", to]
                case _ as never:
                    assert_never(never)
            return ["move_in_diagram", diagram, part, fig_dest, cue, slow]
        case Tint(diagram=diagram, part=part, colour=colour, cue=cue, slow=slow):
            return ["tint", diagram, part, colour, cue, slow]
        case Write(diagram=diagram, part=part, text=text, cue=cue, slow=slow):
            return ["write", diagram, part, text, cue, slow]
        case _ as never:
            assert_never(never)


def effective_look(look: cast.Look, ch: story.Chapter, used_cast: list[str], plan: story.Plan) -> dict[str, object]:
    """The Look as it takes effect in chapter `ch`: drops `seed` unless wobble or K typing uses it."""
    uses_typing = any(_is_type(c) for s in ch.sentences for c in s.changes)
    uses_wobble = look.wobble != 0 and any(i not in plan.screens for i in used_cast)
    d: dict[str, object] = {str(k): v for k, v in dataclasses.asdict(look).items()}
    if not (uses_typing or uses_wobble):
        d.pop("seed", None)
    return d


def drawing_digest(d: object) -> str:
    """Canonical SHA-256 digest of a compiled cast.Drawing, independent of dict insertion order / PYTHONHASHSEED."""
    if isinstance(d, cast.Drawing):
        payload = [
            d.member,
            list(d.box),
            sorted(d.parts.items()),
            sorted((k, list(v)) for k, v in d.pivots.items()),
            sorted(d.nesting.items()),
            sorted(
                (pose, sorted((part, list(dataclasses.astuple(sh))) for part, sh in shifts.items()))
                for pose, shifts in d.poses.items()
            ),
            list(d.label) if d.label is not None else None,
            dataclasses.asdict(d.screen) if isinstance(d.screen, screens.Screen) else None,
            d.manner,
        ]
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return hashlib.sha256(pickle.dumps(d)).hexdigest()


type _ScreenSpec = list[tuple[str, str, list[str], dict[str, object] | None]]


def _chapter_inputs(
    plan: story.Plan,
    n: int,
    ch: story.Chapter,
    got: dict[str, tuple[str, cast.Drawing]],
    spoken: list[words.Spoken],
    look: cast.Look,
    sizes: dict[str, dict[str, object]],
) -> tuple[
    list[object],
    dict[str, object],
    list[list[object]],
    list[list[str]],
    list[list[object]],
    list[list[object]],
    list[list[str]],
    list[str],
    list[object],
]:
    """Exact stage/frame inputs for chapter `n`: parsed chapter, effective look, used plan lines,
    used compiled drawing digests, used window layout geometry, later chapter terms, and spoken digests."""
    used_all = story.named(ch)
    used_cast = sorted(used_all & set(plan.cast))
    used_screens = sorted(used_all & set(plan.screens))
    used_code = sorted(used_all & set(plan.code))
    used_figures = sorted(set(ch.figures) - {""})
    later_terms = sorted({t.lower() for h in plan.heads if h.n > n for t in h.terms})
    chapter_spec: list[object] = [
        ch.n,
        len(ch.beats),
        [
            [s.text, list(s.words), list(s.introduces), [_direction_key(c) for c in s.changes], s.beat]
            for s in ch.sentences
        ],
        list(ch.figures),
        [list(c) for c in ch.cards],
    ]
    return (
        chapter_spec,
        effective_look(look, ch, used_cast, plan),
        [[i, dataclasses.asdict(plan.cast[i])] for i in used_cast],
        [[i, drawing_digest(got[i][1])] for i in used_cast if i not in plan.screens],
        [
            [sid, plan.screens[sid].app, list(plan.screens[sid].source), sizes.get(sid)]
            for sid in used_screens
        ],
        [[cid, dataclasses.asdict(plan.code[cid])] for cid in used_code],
        [[fid, plan.figures[fid].source] for fid in used_figures],
        later_terms,
        [words.spoken_digest(s) for s in spoken],
    )


def _accepts_kw(fn: Callable[..., object], name: str) -> bool:
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def _stage_call(
    ch: story.Chapter,
    plan: story.Plan,
    drawings: dict[str, cast.Drawing],
    spoken: list[words.Spoken],
    look: cast.Look,
    every: Sequence[Direction] = (),
    text_min: int = stage.TEXT_MIN,
    *,
    allow_shortfall: bool = False,
) -> stage.Timeline:
    pass_min = text_min != stage.TEXT_MIN and _accepts_kw(stage.stage, "text_min")
    pass_sf = allow_shortfall and _accepts_kw(stage.stage, "allow_shortfall")
    if pass_min and pass_sf:
        return (
            stage.stage(ch, plan, drawings, spoken, look, every, text_min=text_min, allow_shortfall=True)
            if every
            else stage.stage(ch, plan, drawings, spoken, look, text_min=text_min, allow_shortfall=True)
        )
    if pass_min:
        return (
            stage.stage(ch, plan, drawings, spoken, look, every, text_min=text_min)
            if every
            else stage.stage(ch, plan, drawings, spoken, look, text_min=text_min)
        )
    if pass_sf:
        return (
            stage.stage(ch, plan, drawings, spoken, look, every, allow_shortfall=True)
            if every
            else stage.stage(ch, plan, drawings, spoken, look, allow_shortfall=True)
        )
    return stage.stage(ch, plan, drawings, spoken, look, every) if every else stage.stage(ch, plan, drawings, spoken, look)


def _format_shortfalls(chapter_n: int, shortfalls: Sequence[stage.Shortfall], text_min: int) -> str:
    noun = "label" if len(shortfalls) == 1 else "labels"
    details = ", ".join(f"{sf.member} {sf.size} px in beat {sf.beat}" for sf in shortfalls)
    return f"chapter {chapter_n}: {len(shortfalls)} {noun} under {text_min} px ({details}): see film lint"


def _parse_meta_shortfalls(raw: object) -> tuple[stage.Shortfall, ...]:
    if not isinstance(raw, list):
        return ()
    out: list[stage.Shortfall] = []
    for item in raw:
        if (
            isinstance(item, list)
            and len(item) == 4
            and isinstance(item[0], int)
            and isinstance(item[1], str)
            and isinstance(item[2], int)
            and isinstance(item[3], str)
        ):
            out.append(stage.Shortfall(item[0], item[1], item[2], item[3]))
    return tuple(out)


def _estimate_spoken(ch: story.Chapter) -> list[words.Spoken]:
    """Synthetic word timings for validating a candidate chapter before paying an external voice."""
    out: list[words.Spoken] = []
    for s in ch.sentences:
        w = len(s.words)
        step = 0.35
        dur = max(1.0, w * step)
        out.append(words.Spoken(
            None,
            tuple(i * step for i in range(w)),
            tuple((i + 1) * step for i in range(w)),
            _n_samples=int(round(dur * words.RATE)),
        ))
    return out


VALIDATE_WAIT = 180.0  # s: overall wall-clock deadline for one candidate validation (drawings, speech, staging, lint)
QC_REWRITE_DEADLINE = 150.0  # s: one overall deadline for a QC rewrite round (one writer + up to three repairs)
QC_REWRITE_REPAIRS = 3  # repair turns after the first answer for a QC rewrite round


class ValidationTimeout(TimeoutError):
    """A candidate validation exceeded its wall-clock deadline."""


class _DeadlineState(threading.local):
    at: float | None = None


_VALIDATION_DEADLINE = _DeadlineState()


def _remaining(deadline_at: float, n: int, waiting_for: str, *, budget_s: float | None = None) -> float:
    budget = VALIDATE_WAIT if budget_s is None else budget_s
    left = deadline_at - time.monotonic()
    if left <= 0.0:
        raise ValidationTimeout(
            f"ch{n} validation: timed out after {budget:.0f} s waiting for {waiting_for}"
        )
    return left


def _run_bounded[T](
    deadline_at: float,
    n: int,
    waiting_for: str,
    fn: Callable[[], T],
    *,
    budget_s: float | None = None,
) -> T:
    """Run a synchronous validation step under `deadline_at` without waiting on or killing a stalled thread."""
    budget = VALIDATE_WAIT if budget_s is None else budget_s
    left = _remaining(deadline_at, n, waiting_for, budget_s=budget)
    ex = ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(fn)
    done_set, _ = wait_futures([fut], timeout=left)
    if not done_set:
        ex.shutdown(wait=False, cancel_futures=True)
        raise ValidationTimeout(
            f"ch{n} validation: timed out after {budget:.0f} s waiting for {waiting_for}"
        )
    ex.shutdown(wait=True)
    return fut.result()


def _stage_prev_chapter(film: Film, plan: story.Plan, n: int) -> lint.Seen | None:
    """Stage chapter `n - 1` from cache or disk in memory for `lost_value` validation, or `None`."""
    if n <= 1:
        return None
    cached = film.chapter_staged.get(n - 1)
    if cached is not None:
        prev_ch, prev_tl, prev_drawings, prev_spoken = cached
        return lint.Seen(
            plan, prev_ch, prev_tl, dict(prev_drawings), 0.0, list(prev_spoken),
            film.voice, text_min=film.text_min,
        )
    prev_path = film.f / f"ch{n - 1}.txt"
    if not prev_path.is_file():
        return None
    try:
        prev_text = prev_path.read_text()
        prev_ch = story.parse_chapter(prev_text, plan, n - 1, on_disk=True, text_min=film.text_min)
        prev_ids = sorted(story.named(prev_ch) & set(plan.cast))
        prev_drawings_d: dict[str, cast.Drawing] = {}
        for cid in prev_ids:
            if cid in plan.screens:
                prev_drawings_d[cid] = screens.drawing(plan.screens[cid])
            elif (film.f / f"cast/{cid}.txt").is_file():
                prev_drawings_d[cid] = _drawing_in_memory(
                    film.f, (film.f / f"cast/{cid}.txt").read_text(), plan.cast[cid],
                )
            else:
                return None
        prev_spoken_l = _estimate_spoken(prev_ch)
        prev_tl = _stage_call(
            prev_ch, plan, prev_drawings_d, prev_spoken_l, cast.look(plan),
            text_min=film.text_min, allow_shortfall=True,
        )
        return lint.Seen(
            plan, prev_ch, prev_tl, prev_drawings_d, 0.0, prev_spoken_l,
            film.voice, text_min=film.text_min,
        )
    except Exception:
        return None


def _validate_candidate(
    film: Film,
    loop: asyncio.AbstractEventLoop,
    n: int,
    text: str,
    ch: story.Chapter,
    used_plan: story.Plan,
    every: Sequence[Direction] = (),
    *,
    deadline_at: float | None = None,
    budget_s: float | None = None,
    allow_shortfall: bool = False,
    observed: list[story.Refusal] | None = None,
    prev_seen: lint.Seen | None = None,
) -> None:
    """Stage a candidate chapter in memory and enforce 48 px layout and staged visibility checks
    inside the writer's repair loop, under one overall wall-clock deadline, before publishing any
    chapter, drawing, or cache file."""
    budget = VALIDATE_WAIT if budget_s is None else budget_s
    end = time.monotonic() + budget if deadline_at is None else deadline_at
    cand_plan = (
        story.trimmed(used_plan, [story.named(ch)], text_min=film.text_min)
        if len(used_plan.heads) == 1
        else used_plan
    )
    ids = sorted(story.named(ch) & set(cand_plan.cast))

    async def _compile_bounded(name: str, fn: Callable[[], cast.Drawing]) -> cast.Drawing:
        left = _remaining(end, n, f"drawings ({name})", budget_s=budget)
        task: asyncio.Task[cast.Drawing] = asyncio.ensure_future(asyncio.to_thread(fn))
        done_t, _ = await asyncio.wait([task], timeout=left)
        if not done_t:
            raise ValidationTimeout(
                f"ch{n} validation: timed out after {budget:.0f} s waiting for drawings ({name})"
            )
        return task.result()

    async def _gather() -> tuple[dict[str, cast.Drawing], list[words.Spoken]] | None:
        got: dict[str, object] = {}
        pending: list[tuple[str, asyncio.Task[tuple[str, cast.Drawing]]]] = []
        for i in ids:
            m = cand_plan.cast[i]
            key = (m, cand_plan.look)
            if key in film.drawings:
                pending.append((i, film.drawings[key]))
            elif i in cand_plan.screens:
                sc_i = cand_plan.screens[i]
                got[i] = await _compile_bounded(i, lambda: screens.drawing(sc_i))
            elif (film.f / f"cast/{i}.txt").exists():
                raw = (film.f / f"cast/{i}.txt").read_text()
                got[i] = await _compile_bounded(i, lambda: _drawing_in_memory(film.f, raw, m))
            else:
                film.draw(m, cand_plan)
                pending.append((i, film.drawings[key]))
        if pending:
            draw_futs = [fut for _, fut in pending]
            left = _remaining(end, n, f"drawings ({', '.join(i for i, _ in pending)})", budget_s=budget)
            _, still = await asyncio.wait(draw_futs, timeout=left, return_when=asyncio.FIRST_EXCEPTION)
            for _, fut in pending:
                if fut.done() and not fut.cancelled() and fut.exception() is not None:
                    fut.result()
            if still:
                waiting = [i for i, fut in pending if not fut.done()]
                raise ValidationTimeout(
                    f"ch{n} validation: timed out after {budget:.0f} s waiting for drawings ({', '.join(waiting)})"
                )
            for i, fut in pending:
                _, d = fut.result()
                got[i] = d
        drawings = {i: d for i, d in got.items() if isinstance(d, cast.Drawing)}
        if len(drawings) != len(ids):
            return None
        if film.voice.is_local:
            pairs = film.speaker.pairs(ch.sentences)
            say_futs = [film.say(n, t, p) for t, p in pairs]
            if say_futs:
                left = _remaining(end, n, "speech", budget_s=budget)
                _, still_say = await asyncio.wait(say_futs, timeout=left, return_when=asyncio.FIRST_EXCEPTION)
                for fut in say_futs:
                    if fut.done() and not fut.cancelled() and fut.exception() is not None:
                        fut.result()
                if still_say:
                    raise ValidationTimeout(
                        f"ch{n} validation: timed out after {budget:.0f} s waiting for speech"
                    )
            spoken = [fut.result() for fut in say_futs]
        else:
            spoken = _estimate_spoken(ch)
        return drawings, spoken

    gather_fut = asyncio.run_coroutine_threadsafe(_gather(), loop)
    try:
        outer_wait = _remaining(end, n, "drawings or speech", budget_s=budget) + 1.0
        ready = gather_fut.result(timeout=outer_wait)
    except TimeoutError as exc:
        if isinstance(exc, ValidationTimeout):
            raise
        raise ValidationTimeout(
            f"ch{n} validation: timed out after {budget:.0f} s waiting for drawings or speech"
        ) from None
    if ready is None:
        return
    drawings, spoken = ready
    look = cast.look(cand_plan)
    eff_every = every if (every and cand_plan.screens) else ()

    def _stage_and_check() -> None:
        size_refusals: list[story.Refusal] = []
        stage_drawings: dict[str, cast.Drawing] = dict(drawings)
        try:
            tl = _stage_call(
                ch, cand_plan, stage_drawings, spoken, look, eff_every, film.text_min,
                allow_shortfall=allow_shortfall,
            )
        except story.Refusal as err:
            if allow_shortfall or not all(item.id == "unreadable_text" for item in err.items):
                raise
            # Recoverable size-only shortfall on the first answer: stage once more allowing
            # the shortfall so visibility and sync refusals are reported in the same message.
            stage_drawings = dict(drawings)
            try:
                tl = _stage_call(
                    ch, cand_plan, stage_drawings, spoken, look, eff_every, film.text_min,
                    allow_shortfall=True,
                )
            except story.Refusal:
                raise err from None
            size_refusals.extend(err.items)
        refusals: list[story.Refusal] = list(size_refusals)
        try:
            stage.check_timeline(tl, ch, cand_plan, stage_drawings, spoken, text=text)
        except story.Refusal as err:
            refusals.extend(err.items)
        refusals.extend(sync.chapter_refusals(
            tl, ch, cand_plan, stage_drawings, spoken, text=text, prev_seen=prev_seen,
        ))
        if refusals:
            refusals.sort(key=lambda r: (r.line, r.id))
            raise story.Refusal.combine(refusals)
        if observed is not None and tl.shortfalls:
            observed.extend(stage.shortfall_refusals(tl.shortfalls))

    _run_bounded(end, n, "staging", _stage_and_check, budget_s=budget)


def sound_key(
    seconds: float,
    sentences: Sequence[tuple[float, float]],
    keys: Sequence[float],
    spoken: list[words.Spoken],
) -> str:
    """Cache key for a chapter's sound (sound.aac + fx.npy): depends only on sound code, ffmpeg,
    timeline length, sentence positions, key clicks, and spoken sample digests — nothing about look,
    drawings, windows, or fonts."""
    return folder.key(
        folder.code_for(*folder.SOUND_CODE),
        folder.tool_id("ffmpeg"),
        seconds,
        [[a, b] for a, b in sentences],
        list(keys),
        [words.spoken_audio_digest(s) for s in spoken],
    )


def _hash_part(val: object) -> str:
    return hashlib.sha256(json.dumps(val).encode()).hexdigest()[:16]


def _diff_inputs(prev_meta: Path | dict[str, object] | None, cur: dict[str, str]) -> str:
    """Compare named input digests against the previous cache entry's metadata to report why a step ran."""
    if prev_meta is None:
        return "missing"
    if isinstance(prev_meta, dict):
        prev = prev_meta.get("inputs")
    else:
        if not prev_meta.is_file():
            return "missing"
        try:
            prev = json.loads(prev_meta.read_text()).get("inputs")
        except (OSError, ValueError):
            return "missing"
    if not isinstance(prev, dict):
        return "missing"
    changed = [name for name, val in cur.items() if prev.get(name) != val]
    return (", ".join(changed) + " changed") if changed else "cache miss"


def _pic_input_digests(
    plan: story.Plan,
    n: int,
    ch: story.Chapter,
    got: dict[str, tuple[str, cast.Drawing]],
    spoken: list[words.Spoken],
    look: cast.Look,
    sizes: dict[str, dict[str, object]],
    text_min: int = stage.TEXT_MIN,
) -> tuple[list[object], dict[str, str]]:
    """Return (ordered key payload, named input digests) for chapter picture caching and invalidation reasons."""
    code_h = folder.code_for(*folder.FRAMES_CODE)
    speech_code_h = words.stage_speech_code()
    fonts_h = folder.fonts_digest()
    raster_id = folder.tool_id("film-raster")
    ffmpeg_id = folder.tool_id("ffmpeg")
    parts = _chapter_inputs(plan, n, ch, got, spoken, look, sizes)
    (
        chapter_spec,
        eff_look,
        cast_specs,
        drawing_digests,
        screen_specs,
        code_blocks,
        figure_sources,
        later_terms,
        spoken_digests,
    ) = parts
    screen_base = [[spec[0], spec[1], spec[2]] for spec in screen_specs]
    screen_holds = [[spec[0], spec[3]] for spec in screen_specs]
    digests = {
        "code": code_h,
        "speech_code": speech_code_h,
        "fonts": fonts_h,
        "film-raster": _hash_part(raster_id),
        "ffmpeg": _hash_part(ffmpeg_id),
        "chapter": _hash_part(chapter_spec),
        "look": _hash_part(eff_look),
        "cast": _hash_part(cast_specs),
        "drawings": _hash_part(drawing_digests),
        "screens": _hash_part(screen_base),
        "window_sizes": _hash_part(screen_holds),
        "code_blocks": _hash_part(code_blocks),
        "figures": _hash_part(figure_sources),
        "later_terms": _hash_part(later_terms),
        "spoken": _hash_part(spoken_digests),
    }
    payload: list[object] = [code_h, speech_code_h, fonts_h, raster_id, ffmpeg_id, *parts]
    if text_min != stage.TEXT_MIN and (drawing_digests or code_blocks or figure_sources):
        digests["text_min"] = _hash_part(text_min)
        payload.append(text_min)
    return payload, digests


def _sound_input_digests(
    seconds: float,
    sentences: Sequence[tuple[float, float]],
    keys: Sequence[float],
    spoken: list[words.Spoken],
) -> dict[str, str]:
    return {
        "code": folder.code_for(*folder.SOUND_CODE),
        "ffmpeg": _hash_part(folder.tool_id("ffmpeg")),
        "seconds": _hash_part(seconds),
        "sentences": _hash_part([[a, b] for a, b in sentences]),
        "keys": _hash_part(list(keys)),
        "spoken": _hash_part([words.spoken_audio_digest(s) for s in spoken]),
    }


def _build_sound(film: Film, n: int, tl: stage.Timeline, spoken: list[words.Spoken], k_snd: str,
                 snd_inputs: dict[str, str]) -> Path:
    """Mix, encode in parallel silence-cut ADTS pieces, and commit a sound cache entry."""
    work = film.f.begin_sound(k_snd)
    try:
        mix, fx = sound.track(tl, spoken)
        if tl.keys:
            np.save(work / "fx.npy", fx)
        cuts = frames.audio_cuts(tl.sentences, tl.keys, len(mix))
        if _accepts_kw(frames.encode_audio, "cuts"):
            frames.encode_audio(mix, work / "sound.aac", cuts=cuts)
        else:
            frames.encode_audio(mix, work / "sound.aac")
        return film.f.commit_sound(work, k_snd, {"chapter": n, "samples": len(mix), "keys": len(tl.keys), "inputs": snd_inputs})
    except BaseException:
        film.f.discard_work(work)
        raise


async def _build_frames(
    film: Film,
    n: int,
    ch: story.Chapter,
    tl: stage.Timeline,
    drawings: dict[str, cast.Drawing],
    k_pic: str,
    pic_inputs: dict[str, str],
    pic_reason: str,
    frame_info: dict[str, object],
) -> Path:
    """Render any uncached sentence pieces (or pic.mp4 when frames.render is stubbed) and commit a
    picture cache entry with its chapter metadata."""
    member_of = {a.id: a.member for a in tl.tracks}

    def _meta(piece_keys: list[str] | None) -> dict[str, object]:
        declared_screens: list[dict[str, object]] = []
        for who, a, b, box, view, to in stage.standing(tl, drawings):
            sc = drawings[member_of[who]].screen
            if isinstance(sc, screens.Screen) and (labels := screens.labels(sc)):
                declared_screens.append({
                    "start": a,
                    "end": b,
                    "box": list(box),
                    "labels": list(labels),
                    "window": who,
                    **({"view": list(view)} if view else {}),
                    **({"to": list(to)} if to else {}),
                })
        return {
            "frames": frames.frame_count(tl),
            "seconds": tl.seconds,
            "keys": list(tl.keys),
            "chapter": n,
            "inputs": pic_inputs,
            **({"pieces": piece_keys} if piece_keys is not None else {}),
            "sentences": [
                {"text": s.text, "start": a, "end": b, "introduces": list(s.introduces)}
                for s, (a, b) in zip(ch.sentences, tl.sentences)
            ],
            "screens": declared_screens,
            **(
                {"shortfalls": [[sf.beat, sf.member, sf.size, sf.reason] for sf in tl.shortfalls]}
                if tl.shortfalls
                else {}
            ),
        }

    if _accepts_kw(frames.render, "piece_cache"):
        env_key = frames.piece_env_key(folder.code_for(*folder.SEGMENT_CODE), folder.fonts_digest())
        async with film.cores:
            piece_keys, rendered_ranges = await asyncio.to_thread(
                frames.render_pieces, tl, drawings, film.f.cache / "segments", env_key,
            )
        frame_info.clear()
        if rendered_ranges:
            frame_info.update({
                "cached": False,
                "frame_ranges": [[lo, hi] for lo, hi in rendered_ranges],
                "reason": pic_reason,
            })
        else:
            frame_info.update({"cached": True, "reason": "all pieces cached"})
        return film.f.commit_frames_pieces(k_pic, _meta(piece_keys))

    work = film.f.begin_frames(k_pic)
    try:
        frame_info.clear()
        frame_info.update({
            "cached": False,
            "frame_ranges": [[0, frames.frame_count(tl)]],
            "reason": pic_reason,
        })
        async with film.cores:
            await asyncio.to_thread(frames.render, tl, drawings, work / "pic.mp4")
        return film.f.commit_frames(work, k_pic, _meta(None))
    except BaseException:
        film.f.discard_work(work)
        raise


def _materialize_spoken(spoken: list[words.Spoken]) -> list[int]:
    """Load and validate any lazy Spoken samples before building sound; return stale sentence indices."""
    bad = []
    for idx, sp in enumerate(spoken):
        try:
            _ = sp.samples
        except words.VoiceCacheMismatch:
            bad.append(idx)
    return bad


async def _produce_chapter(
    film: Film,
    n: int,
    ch: story.Chapter,
    got: dict[str, tuple[str, cast.Drawing]],
    spoken: list[words.Spoken],
    t_speak: asyncio.Future[list[words.Spoken]],
    t_cast: asyncio.Future[dict[str, tuple[str, cast.Drawing]]],
    sizes: dict[str, dict[str, object]],
    *,
    record_steps: bool = True,
) -> folder.ChapterRef:
    """Build or reuse chapter `n`'s separate picture and sound entries and deliverable chN.mp4."""
    assert film.plan is not None and film.look is not None
    plan, look = film.plan, film.look
    film.chapter_sizes[n] = sizes
    prev_ref = film.f.made_from(n)
    prev_pic_meta = film.f.frames_meta(prev_ref.pic) if isinstance(prev_ref, folder.ChapterRef) else None
    prev_snd_meta = prev_ref.sound / "meta.json" if isinstance(prev_ref, folder.ChapterRef) else None
    spoken = list(spoken)
    pairs = film.speaker.pairs(ch.sentences)

    async def reload_stale(bad: list[int]) -> None:
        for idx in bad:
            t_text, prev_text = pairs[idx]
            spoken[idx] = await asyncio.to_thread(film.speaker.speak, t_text, prev_text, use_index=False)
        film.chapter_ready[n] = (got, spoken, t_speak, t_cast)

    t_frames: asyncio.Future[Path] | asyncio.Future[None] | None = None
    t_audio: asyncio.Future[Path] | asyncio.Future[None] | None = None

    while True:
        pic_key_parts, pic_inputs = _pic_input_digests(plan, n, ch, got, spoken, look, sizes, film.text_min)
        k_pic = folder.key(*pic_key_parts)
        pic_entry = film.f.cached_frames(k_pic)
        if pic_entry is not None:
            meta = film.f.frames_meta(pic_entry)
            assert meta is not None
            film.chapter_shortfalls[n] = _parse_meta_shortfalls(meta.get("shortfalls"))
            seconds = meta.get("seconds", meta["frames"] / frames.FPS)
            sentences = tuple((s["start"], s["end"]) for s in meta["sentences"])
            keys = tuple(meta["keys"])
            k_snd = sound_key(seconds, sentences, keys, spoken)
            sound_entry = film.f.cached_sound(k_snd)
            if sound_entry is None:
                bad = await asyncio.to_thread(_materialize_spoken, spoken)
                if bad:
                    await reload_stale(bad)
                    continue
                snd_inputs = _sound_input_digests(seconds, sentences, keys, spoken)
                snd_reason = _diff_inputs(prev_snd_meta, snd_inputs)
                tl_sound = stage.Timeline(seconds=seconds, sentences=sentences, keys=keys, look=look, tracks=())
                if record_steps:
                    t_stage = film.note_cached(f"ch{n} stage", [t_speak, t_cast])
                    t_frames = film.note_cached(f"ch{n} frames", [t_stage])
                    t_audio = film.start_step(
                        f"ch{n} audio",
                        lambda: asyncio.to_thread(_build_sound, film, n, tl_sound, spoken, k_snd, snd_inputs),
                        [t_speak],
                        meta={"cached": False, "reason": snd_reason},
                    )
                    sound_entry = await t_audio
                else:
                    sound_entry = await asyncio.to_thread(_build_sound, film, n, tl_sound, spoken, k_snd, snd_inputs)
            elif record_steps:
                t_stage = film.note_cached(f"ch{n} stage", [t_speak, t_cast])
                t_frames = film.note_cached(f"ch{n} frames", [t_stage])
                t_audio = film.note_cached(f"ch{n} audio", [t_stage])
            break
        else:
            pic_reason = _diff_inputs(prev_pic_meta, pic_inputs)
            drawings = {i: d for i, (_, d) in got.items()}
            t_stage_run: asyncio.Future[stage.Timeline] | None = None
            if record_steps:
                t_stage_run = film.start_step(
                    f"ch{n} stage",
                    lambda: asyncio.to_thread(
                        _stage_call,
                        ch,
                        plan,
                        drawings,
                        spoken,
                        look,
                        film.every if (film.every and plan.screens) else (),
                        film.text_min,
                        allow_shortfall=True,
                    ),
                    [t_speak, t_cast],
                    meta={"cached": False, "reason": pic_reason},
                )
                tl = await t_stage_run
            else:
                tl = await asyncio.to_thread(
                    _stage_call,
                    ch,
                    plan,
                    drawings,
                    spoken,
                    look,
                    film.every if (film.every and plan.screens) else (),
                    film.text_min,
                    allow_shortfall=True,
                )
            film.chapter_staged[n] = (ch, tl, dict(drawings), list(spoken))
            film.chapter_shortfalls[n] = tl.shortfalls
            k_snd = sound_key(tl.seconds, tl.sentences, tl.keys, spoken)
            sound_entry = film.f.cached_sound(k_snd)
            if sound_entry is None:
                bad = await asyncio.to_thread(_materialize_spoken, spoken)
                if bad:
                    await reload_stale(bad)
                    continue
            frame_info: dict[str, object] = {"cached": False, "reason": pic_reason}
            if record_steps:
                assert t_stage_run is not None
                t_frames_task = film.start_step(
                    f"ch{n} frames",
                    lambda: _build_frames(film, n, ch, tl, drawings, k_pic, pic_inputs, pic_reason, frame_info),
                    [t_stage_run],
                    meta=lambda: frame_info,
                )
                t_frames = t_frames_task
                if sound_entry is None:
                    snd_inputs = _sound_input_digests(tl.seconds, tl.sentences, tl.keys, spoken)
                    snd_reason = _diff_inputs(prev_snd_meta, snd_inputs)
                    t_audio_task = film.start_step(
                        f"ch{n} audio",
                        lambda: asyncio.to_thread(_build_sound, film, n, tl, spoken, k_snd, snd_inputs),
                        [t_stage_run],
                        meta={"cached": False, "reason": snd_reason},
                    )
                    t_audio = t_audio_task
                    pic_entry, sound_entry = await asyncio.gather(t_frames_task, t_audio_task)
                else:
                    t_audio = film.note_cached(f"ch{n} audio", [t_stage_run])
                    pic_entry = await t_frames_task
            else:
                if sound_entry is None:
                    snd_inputs = _sound_input_digests(tl.seconds, tl.sentences, tl.keys, spoken)
                    pic_entry, sound_entry = await asyncio.gather(
                        _build_frames(film, n, ch, tl, drawings, k_pic, pic_inputs, pic_reason, frame_info),
                        asyncio.to_thread(_build_sound, film, n, tl, spoken, k_snd, snd_inputs),
                    )
                else:
                    pic_entry = await _build_frames(film, n, ch, tl, drawings, k_pic, pic_inputs, pic_reason, frame_info)
            break
    assert isinstance(sound_entry, Path)
    ref = folder.ChapterRef(pic_entry, sound_entry)
    file_info: dict[str, object] = {"cached": True, "reason": "cached"}

    def publish_chapter() -> None:
        with film.f.publish_lock():
            cur_ref = film.f.made_from(n)
            if cur_ref == ref:
                frames.verify_pinned_tools()
                return
            if not isinstance(cur_ref, folder.ChapterRef):
                file_reason = "missing"
            else:
                file_parts = []
                if cur_ref.pic != pic_entry:
                    file_parts.append("frames")
                if cur_ref.sound != sound_entry:
                    file_parts.append("audio")
                file_reason = (", ".join(file_parts) + " changed") if file_parts else "mux changed"
            file_info["cached"] = False
            file_info["reason"] = file_reason
            frames.verify_pinned_tools()
            film.f.made(n, None)  # no record while the file is being replaced: a run killed now is repaired by the next
            pic_meta = film.f.frames_meta(pic_entry)
            assert pic_meta is not None
            n_frames = pic_meta["frames"]
            vids = film.f.chapter_videos(ref, n=n, prefer_chapter_file=False)
            join_kw = {"frame_counts": [n_frames]} if _accepts_kw(frames.join, "frame_counts") else {}
            chapter_arg: list[Path | list[Path]] = list(vids) if (len(vids) == 1 and (pic_entry / "pic.mp4").is_file()) else [vids]
            frames.join(chapter_arg, [sound_entry / "sound.aac"], film.f / f"ch{n}.mp4", **join_kw)
            frames.verify_pinned_tools()
            film.f.made(n, ref)

    if record_steps:
        assert t_frames is not None and t_audio is not None
        t_file = film.start_step(
            f"ch{n} file",
            lambda: asyncio.to_thread(publish_chapter),
            [t_frames, t_audio],
            meta=lambda: file_info,
        )
        await t_file
        film.file_steps[n] = t_file
    else:
        await asyncio.to_thread(publish_chapter)
    return ref


async def chapter(
    film: Film,
    n: int,
    write: Callable[[], tuple[story.Chapter, str]],
    fresh: bool = True,
) -> tuple[story.Chapter, folder.ChapterRef]:
    """Chapter n from its writing to its own playable file. write() -> (Chapter, text), in a thread."""
    t_write = film.start_step(
        f"ch{n} write",
        lambda: asyncio.to_thread(write),
        [film.plan_step],
        meta={"cached": not fresh, "reason": "written by model" if fresh else "cached"},
    )
    ch, text = await t_write
    assert film.plan is not None
    if len(film.plan.heads) == 1 and (left := story.trimmed(film.plan, [story.named(ch)], text_min=film.text_min)) is not film.plan:
        # a member the one chapter told its story without is left out of the plan, not written in (writers.kept)
        log({"what": "cast", "left out": story.left_out(film.plan, left)})
        film.plan = left
        film.f.write("plan.txt", story.plan_text(left))
    plan = film.plan
    ch = await check_facts(plan, ch)
    ids = sorted(story.named(ch) & set(plan.cast))
    pairs = film.speaker.pairs(ch.sentences)

    def speak_meta() -> dict[str, object]:
        indices = sorted(
            idx for idx, (t, p) in enumerate(pairs)
            if (t if film.voice.is_local else (t, p)) in film.newly_spoken
        )
        if not indices:
            return {"cached": True, "reason": "cached"}
        return {
            "cached": False,
            "sentences": indices,
            "reason": f"voice or sentence changed ({len(indices)} sentences)",
        }

    def cast_meta() -> dict[str, object]:
        all_cached = all(film.steps.get(f"draw {i}", (0.0, 0.0, [], False))[3] for i in ids)
        return {"cached": all_cached, "reason": "cached" if all_cached else "cast compiled"}

    said = asyncio.gather(*(film.say(n, t, p) for t, p in pairs))
    t_speak = film.start_step(f"ch{n} speak", said, [t_write], meta=speak_meta)
    draw_tasks = [film.drawings[plan.cast[i], plan.look] for i in ids]
    t_cast = film.start_step(f"ch{n} cast", lambda: film.cast_of(ids), draw_tasks, meta=cast_meta)
    spoken, got = await asyncio.gather(t_speak, t_cast)
    film.chapter_ready[n] = (got, spoken, t_speak, t_cast)
    sizes = film.window_sizes if film.window_sizes is not None else window_sizes(plan, _every({n: (ch, text)}))
    ref = await _produce_chapter(film, n, ch, got, spoken, t_speak, t_cast, sizes)
    if fresh:
        film.f.write(f"ch{n}.txt", text)
    return ch, ref


async def finish(
    film: Film,
    entries: list[Path | folder.ChapterRef],
    *,
    after: Sequence[object] | None = None,
    announce: bool = True,
) -> Path:
    assert film.plan is not None
    titles = [h.point for h in film.plan.heads]
    want = folder.film_inputs(entries, titles)
    deps: list[object] = (
        list(after)
        if after is not None
        else [film.file_steps[k] for k in range(1, len(entries) + 1) if k in film.file_steps]
    )
    film_info: dict[str, object] = {"cached": True, "reason": "cached"}

    def publish_film() -> Path:
        with film.f.publish_lock():
            cur = film.f.film_made_from()
            if cur == want:
                frames.verify_pinned_tools()
                return film.f / "film.mp4"
            need_media = cur is None or cur.get("media") != want["media"]
            if cur is None:
                film_reason = "missing"
            else:
                changed = []
                if cur.get("media") != want["media"]:
                    changed.append("chapters")
                if cur.get("manifest") != want["manifest"]:
                    changed.append("manifest")
                film_reason = (", ".join(changed) + " changed") if changed else "changed"
            film_info["cached"] = False
            film_info["reason"] = film_reason
            frames.verify_pinned_tools()
            film.f.film_made(None)
            path = folder.deliver(film.f, entries, titles, join_media=need_media)
            frames.verify_pinned_tools()
            film.f.film_made(want)
            return path

    t_film = film.start_step(
        "film",
        lambda: asyncio.to_thread(publish_film),
        deps,
        meta=lambda: film_info,
    )
    path = await t_film
    if announce:
        say(f"film {path}")
        log(film.waited_on("film"))
    return path


def warm(voice: words.VoiceConfig = words.LOCAL) -> None:
    """Start what takes long to start before anything is known: writers for the plan, the chapters and
    the drawings, and the local voice pool (13 s cold) when the film uses it."""
    writers.warm()
    writers.warm(DRAWER)
    if voice.is_local:
        threading.Thread(target=words.start, daemon=True).start()


def voice_of(spec: str | None) -> words.VoiceConfig:
    try:
        return words.parse_voice(spec)
    except words.VoiceError as e:
        raise SystemExit(f"film: {e}") from None


def folder_voice(root: Path) -> words.VoiceConfig:
    try:
        return words.read_voice(root)
    except words.VoiceError as e:
        raise SystemExit(f"film: {e}") from None


def folder_floor(root: Path) -> int:
    try:
        return stage.read_floor(root)
    except (OSError, ValueError) as e:
        raise SystemExit(f"film: {e}") from None


def ways_of(ways: str | None) -> tuple[str, ...]:
    """`--ways "strong, underline"` as the plan's E line will hold it, or a SystemExit naming the ways there are."""
    got = tuple(w.strip() for w in (ways or "").split(",") if w.strip())
    if bad := [w for w in got if w not in story.WAYS]:
        raise SystemExit(f"make: {', '.join(bad)}: no such way; the ways are {', '.join(story.WAYS)}")
    if len(set(got)) < len(got):
        raise SystemExit("make: a way named twice; name each way once")
    return got


def with_ways(text: str, ways: tuple[str, ...]) -> str:
    """The plan's text with its E line, written by code after the plan's writer has answered (writers.no_ways)."""
    return re.sub(r"^(L .*)$", lambda m: f"{m[1]}\nE {', '.join(ways)}", text, count=1, flags=re.M) if ways else text


def given_up(whose: str, r: story.Refusal) -> SystemExit:
    """A film given up after three writers were refused: two plain lines, what was refused and what to do."""
    return SystemExit(f"make: {whose} {WRITERS} writers each wrote lines the parser refused, even after a repair "
                      f"(the last: {_first(r)}); no film was made.\nRun the same command again for a new attempt.")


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


async def _resolved[T](value: T) -> T:
    """Return `value` in a typed `asyncio.Task[T]` without introducing `Future[Any]`."""
    return value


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
    rewrite_fn: Callable[[str], Awaitable[tuple[story.Chapter, str, bool]]],
    concurrent_chapters: bool,
) -> tuple[story.Chapter, folder.ChapterRef, list[qc_.QcReport], object, bool]:
    """Run QC on chapter `n` and up to `max_rounds` rewrite rounds (0 for report only).

    Every report is appended to `qc.jsonl` and `faults.txt` is kept current. A round whose
    follow-up QC fails, is incomplete against a complete report, or raises sure faults is restored
    byte for byte from its pre-round snapshot and announced in one line.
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

    notes = qc_.selected_notes(cur_report)
    note_text = qc_.notes_for(cur_report)
    if note_text is None:
        rec_rep = dataclasses.replace(cur_report, notes_sent=(), kept=True)
        chapter_reports.append(rec_rep)
        await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_rep])
        return cur_ch, cur_ref, chapter_reports, last_step, changed

    rec_rep = dataclasses.replace(cur_report, notes_sent=notes, kept=True)
    chapter_reports.append(rec_rep)
    await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_rep])
    cur_report = rec_rep

    for round_idx in range(1, max_rounds + 1):
        assert note_text is not None
        round_note = note_text
        snap = await asyncio.to_thread(film.f.snapshot_chapter, n)
        prev_plan = film.plan
        prev_ready = film.chapter_ready.get(n)
        prev_sizes = film.chapter_sizes.get(n)
        prev_shortfalls = film.chapter_shortfalls.get(n)
        prev_staged = film.chapter_staged.get(n)
        prev_ch = cur_ch
        prev_ref = cur_ref

        keep_cast: frozenset[str] = (
            frozenset(f"{cid}.txt" for cid in prev_plan.cast)
            | frozenset(f"{fid}.svg" for fid in prev_plan.figures)
            if concurrent_chapters and prev_plan is not None
            else frozenset()
        )

        def _should_restore_plan(plan_changed_flag: bool) -> bool:
            return (
                plan_changed_flag
                or (not concurrent_chapters and film.plan is not prev_plan)
                or (prev_plan is not None and len(prev_plan.heads) == 1)
            )

        def _restore_state(restore_plan_flag: bool) -> None:
            if prev_plan is not None and restore_plan_flag:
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
        t_redo: asyncio.Task[tuple[story.Chapter, folder.ChapterRef] | None] | None = None
        t_next_qc: asyncio.Task[qc_.QcReport] | None = None

        async def _do_redo(note_arg: str = round_note) -> tuple[story.Chapter, folder.ChapterRef] | None:
            nonlocal plan_changed
            try:
                new_ch, new_text, plan_changed = await rewrite_fn(note_arg)
                assert film.plan is not None
                plan_now = film.plan
                if (
                    len(plan_now.heads) == 1
                    and (left := story.trimmed(plan_now, [story.named(new_ch)], text_min=film.text_min)) is not plan_now
                ):
                    log({"what": "cast", "left out": story.left_out(plan_now, left)})
                    film.plan = left
                    film.f.write("plan.txt", story.plan_text(left))
                    plan_changed = True
                    plan_now = left
                new_ch = await check_facts(plan_now, new_ch)
                ids = sorted(story.named(new_ch) & set(plan_now.cast))
                pairs = film.speaker.pairs(new_ch.sentences)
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
                film.f.write(f"ch{n}.txt", new_text)
                return new_ch, ref_new
            except (Exception, SystemExit) as exc:
                redo_err.append(exc)
                return None

        try:
            redo_t0 = time.monotonic()
            t_redo = film.start_step(
                f"ch{n} redo {round_idx}",
                _do_redo,
                [last_step],
                meta={"cached": False, "reason": f"qc round {round_idx} rewrite"},
            )
            redo_res = await t_redo
            if redo_res is None:
                await _restore(plan_changed)
                why = _first(redo_err[0]) if redo_err else "rewrite failed"
                rec_skip = qc_.QcReport(
                    chapter=n,
                    round=round_idx + 1,
                    checker="rewrite",
                    seconds=round(time.monotonic() - redo_t0, 3),
                    faults=(),
                    clean=(),
                    notes_sent=(),
                    kept=False,
                    error=why,
                )
                chapter_reports.append(rec_skip)
                await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_skip])
                say(f"qc: chapter {n} round {round_idx} rewrite not kept ({why}); chapter stayed as it was")
                last_step = t_redo
                break
            new_ch, new_ref = redo_res

            next_round = round_idx + 1
            tl_next, draw_next, sp_next = await _staged_for_qc(film, n, new_ch)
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

            if not qc_.should_keep(cur_report, after_report):
                await _restore(plan_changed)
                cur_ch, cur_ref = prev_ch, prev_ref
                rec_after = dataclasses.replace(after_report, notes_sent=(), kept=False)
                chapter_reports.append(rec_after)
                await asyncio.to_thread(qc_.record_and_standing, film.f, [rec_after])
                if not after_report.ok:
                    say(f"qc: chapter {n} round {round_idx} qc failed ({after_report.error}); restored previous version")
                elif cur_report.complete and not after_report.complete:
                    say(f"qc: chapter {n} round {round_idx} qc incomplete; restored previous version")
                else:
                    say(
                        f"qc: chapter {n} round {round_idx} had {after_report.sure_count} sure faults "
                        f"(was {cur_report.sure_count}); restored previous version"
                    )
                break

            more_rounds = round_idx < max_rounds
            next_notes = qc_.selected_notes(after_report) if more_rounds else ()
            next_note_text = qc_.notes_for(after_report) if more_rounds else None
            rec_after = dataclasses.replace(after_report, notes_sent=next_notes, kept=True)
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
        note_text = next_note_text
        if note_text is None:
            break

    return cur_ch, cur_ref, chapter_reports, last_step, changed


def _rewrite_plain_chapter(
    film: Film,
    loop: asyncio.AbstractEventLoop,
    n: int,
    note_text: str,
    heard_fn: Callable[[str], object],
    audience: str | None,
    pace_val: float | None,
    command: folder.Command,
    request: str | None = None,
) -> tuple[story.Chapter, str, bool]:
    """Rewrite chapter `n` with `note_text` for a QC round: one writer, its first answer and up to
    three repair turns (`QC_REWRITE_REPAIRS`), under one overall deadline (`QC_REWRITE_DEADLINE`)."""
    assert film.plan is not None
    plan = film.plan
    noted = dataclasses.replace(
        plan,
        heads=tuple(
            dataclasses.replace(h, point=f"{h.point} (A note on the last version, to act on: {note_text})")
            if h.n == n
            else h
            for h in plan.heads
        ),
    )
    deadline_s = QC_REWRITE_DEADLINE
    write_end = time.monotonic() + deadline_s
    rec = folder.AttemptRecorder(film.f, command, "chapter", chapter=n).for_writer(1)
    prev_seen = _stage_prev_chapter(film, plan, n)

    def _run_one() -> tuple[story.Chapter, str]:
        return _call_chapter(
            noted,
            n,
            heard_fn,
            audience,
            "",
            rec,
            request=request,
            pace=pace_val,
            text_min=film.text_min,
            validate=lambda t, c, p: _validate_candidate(
                film, loop, n, t, c, p, deadline_at=write_end, budget_s=deadline_s, prev_seen=prev_seen,
            ),
            repair_validate=lambda t, c, p, obs: _validate_candidate(
                film, loop, n, t, c, p,
                deadline_at=write_end, budget_s=deadline_s, allow_shortfall=True, observed=obs,
                prev_seen=prev_seen,
            ),
            drawings=_ready_drawings(film, noted),
            hedge=False,
            overall_deadline=deadline_s,
            max_repairs=QC_REWRITE_REPAIRS,
        )

    if _accepts_kw(writers.chapter, "overall_deadline"):
        ch_new, text_new = _run_one()
    else:
        ch_new, text_new = _run_bounded(write_end, n, "qc rewrite", _run_one, budget_s=deadline_s)
    return ch_new, text_new, False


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
) -> None:
    ways_ = ways_of(ways)  # before any writer is asked: a typo costs nothing
    voice_ = voice_of(voice)
    run_qc, agy_bin = _validate_qc_args(qc, qc_rounds, listen)
    warm(voice_)
    with frames.pin_tools():
        film, loop = Film(out, voice_, command="make", text_min=stage.FLOOR), asyncio.get_running_loop()
        try:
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
                            raise

                    try:
                        return once_more(
                            attempt_writer,
                            f"ch{n}",
                            folder.AttemptRecorder(film.f, "make", "chapter", chapter=n),
                        )
                    except story.Refusal as r:
                        raise given_up(f"chapter {n}'s", r) from None
                return run

            tasks = [asyncio.ensure_future(chapter(film, n, written(n), fresh=True)) for n in range(1, len(film.plan.heads) + 1)]
            all_run_reports: list[qc_.QcReport] = []
            final_steps: list[object] | None = None
            t_without_qc: float | None = None
            any_qc_changed = False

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

                    async def _rewrite(note_str: str) -> tuple[story.Chapter, str, bool]:
                        return await asyncio.to_thread(
                            _rewrite_plain_chapter,
                            film,
                            loop,
                            ch_num,
                            note_str,
                            heard(ch_num),
                            audience,
                            pace_val,
                            "make",
                            request,
                        )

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
                        rewrite_fn=_rewrite,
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
                log(film.waited_on("film"))
            else:
                await finish(film, [e for _, e in done], after=final_steps)
            if not film.voice.is_local:
                log(f"elevenlabs characters newly paid for: {film.speaker.paid}")
        finally:
            film.close()


KINDS = {"line": "a line the chapter draws along its length", "text": "a text the chapter writes",
         "place": "a place a part is moved to", "part": "a part the chapter shows"}


def uses(text: str, fid: str, names: Iterable[str]) -> str:
    """The sentences of a chapter whose changes name any of `names` in figure fid, each with its changes."""
    out: list[str] = []
    said: str | None = None
    lines: list[str] = []
    for line in [*text.splitlines(), "S "]:
        if line.startswith(("S ", "B ", "T ")):
            if said is not None and any(re.search(rf"^> {fid}\.\w+ .*\b({'|'.join(map(re.escape, names))})\b", x) for x in lines):
                out.append("\n".join([said, *lines]))
            said = line if line.startswith("S ") else None
            lines = []
        elif line.startswith("> "):
            lines.append(line)
    return "\n\n".join(out)


def grow(
    plan: story.Plan,
    n: int,
    text: str,
    new: dict[str, dict[str, str]],
    request: str = "",
    pace: float = 1.0,
    f: Folder | None = None,
    text_min: int | None = None,
) -> tuple[story.Plan, story.Chapter]:
    """The figures with the parts chapter n names added by the drawer, and the chapter read against them: each
    figure's drawing keeps every element it had, byte for byte, with the new ones drawn after. A drawing the
    parser refuses goes back to the drawer once with the reason; refused again, a Refusal naming the figure."""
    look, figures = cast.look(plan), dict(plan.figures)
    ch: story.Chapter | None = None
    for k, (fid, names) in enumerate(new.items()):
        fig = plan.figures[fid]
        raw_figure = (writers.PROMPTS / "figure.md").read_text()
        prompt = (
            taste.fill_prompt(raw_figure, "figure")
            .replace("{parts}", "\n".join(f"  {p}: {KINDS[x]}" for p, x in names.items()))
            .replace("{sentences}", uses(text, fid, names))
            .replace("{figure}", fig.source)
        )
        later = dict(list(new.items())[k + 1:])  # figures not drawn yet keep their stand-ins, and their faults wait
        answer, why, last_err = "", None, None
        for attempt in range(2):
            ask = prompt if not attempt else (f"{prompt}\n\nYour earlier answer:\n{answer}\n\nThe parser refused it: {why}\n"
                                              "Write the new elements again with that fixed, and only them.")
            answer, timing = writers.ask_timed(ask, DRAWER)
            try:
                added = figure.additions(answer)
                got = figure.parse(fid, fig.stands_for, figure.grown(fig.source, added), look, text_min=text_min)
                figure.check_added(fig, names, got, added)
                ch = writers.kept(text, writers.stand_ins(dataclasses.replace(plan, figures={**figures, fid: got}), later, text_min=text_min),
                                  n, request, excuse=frozenset(p for v in later.values() for p in v), pace=pace, text_min=text_min)
                figures[fid] = got  # this figure's drawing and what it shows, sentence by sentence, checked on its own
                if f is not None:
                    f.record_attempt(
                        command="redo", for_="drawing", chapter=n, drawing=fid, writer=1,
                        attempt=attempt + 1, repair=bool(attempt), accepted=True, taken=True,
                        refusals=(), text=answer, tokens=timing["tokens"], seconds=timing["done"],
                    )
                break
            except story.Refusal as e:
                why, last_err = str(e), e
                if f is not None:
                    f.record_attempt(
                        command="redo", for_="drawing", chapter=n, drawing=fid, writer=1,
                        attempt=attempt + 1, repair=bool(attempt), accepted=False, taken=False,
                        refusals=e.items, text=answer, tokens=timing["tokens"], seconds=timing["done"],
                    )
                log({"what": f"grow {fid}", "attempt": attempt + 1, "refused": why})
        else:
            assert last_err is not None
            raise story.Refusal(0, fid, last_err.id)
    assert ch is not None
    return dataclasses.replace(plan, figures=figures), ch


def places(texts: Iterable[str]) -> Iterator[tuple[tuple[str, ...], int]]:
    """Each sentence's place: (its words as the voice splits them, k), the k-th sentence with those words. Commas,
    spaces, case and term marks do not count."""
    seen: collections.Counter[tuple[str, ...]] = collections.Counter()
    for w in (tuple(x.lower() for x in story.split_words(story.unmarked(t))) for t in texts):
        seen[w] += 1
        yield w, seen[w]


def change_of(c: Direction) -> Direction:
    """A direction as the parser read it, less its cue: the parts of a look or a show in any order are one direction."""
    match c:
        case Show(diagram=diagram, parts=parts, slow=slow):
            return Show(diagram, tuple(sorted(parts)), cue=None, slow=slow)
        case Hide(diagram=diagram, parts=parts, slow=slow):
            return Hide(diagram, tuple(sorted(parts)), cue=None, slow=slow)
        case Dim(diagram=diagram, parts=parts, slow=slow):
            return Dim(diagram, tuple(sorted(parts)), cue=None, slow=slow)
        case LightInDiagram(diagram=diagram, parts=parts, slow=slow):
            return LightInDiagram(diagram, tuple(sorted(parts)), cue=None, slow=slow)
        case Draw(diagram=diagram, parts=parts, slow=slow):
            return Draw(diagram, tuple(sorted(parts)), cue=None, slow=slow)
        case (
            Pose() | Light() | Move() | Link() | Exit() | Type() | Mark() | Hold()
            | MoveInDiagram() | Tint() | Write()
        ):
            return dataclasses.replace(c, cue=None)
        case _ as never:
            assert_never(never)


def shown(c: Direction) -> str:
    """A direction in the chapter's own notation, without its cue."""
    match c:
        case Pose(who=who, pose=pose, value=value):
            return f"{who}.{pose}" + (f" ({value})" if value else "")
        case Light(who=who, part=part, value=value):
            return f"{who}.{part}" + (f" ({value})" if value else "")
        case Move(who=who, to=to):
            match to:
                case Home():
                    dest = "home"
                case Target():
                    dest = str(to)
                case _ as never:
                    assert_never(never)
            return f"{who} -> {dest}"
        case Link(who=who, other=other):
            return f"{who} -- {other}"
        case Exit(who=who):
            return f"{who}.exit "
        case Type(who=who, written=written):
            return f"{who}.type {written}"
        case Mark(who=who, written=text):
            return f"{who}.mark {text}"
        case Hold():
            return ".hold "
        case Show(diagram=diagram, parts=parts):
            return f"{diagram}.show {','.join(parts)}"
        case Hide(diagram=diagram, parts=parts):
            return f"{diagram}.hide {','.join(parts)}"
        case Dim(diagram=diagram, parts=parts):
            return f"{diagram}.quiet {','.join(parts)}"
        case LightInDiagram(diagram=diagram, parts=parts):
            return f"{diagram}.look {','.join(parts)}"
        case Draw(diagram=diagram, parts=parts):
            return f"{diagram}.draw {','.join(parts)}"
        case MoveInDiagram(diagram=diagram, part=part, to=to):
            match to:
                case Home():
                    fig_dest = "home"
                case str():
                    fig_dest = to
                case _ as never:
                    assert_never(never)
            return f"{diagram}.move {part} -> {fig_dest}"
        case Tint(diagram=diagram, part=part, colour=colour):
            return f"{diagram}.tint {part} ({colour})"
        case Write(diagram=diagram, part=part, text=text):
            return f"{diagram}.write {part} ({text})"
        case _ as never:
            assert_never(never)


def lost(last: story.Chapter, now: story.Chapter, first: int = 0) -> tuple[int, int, list[str]]:
    """What a redo lost of the last version, both as the parser read them. The sentences are aligned by their spoken
    words (an inserted or repeated sentence shifts nothing); within a pair the changes are compared as multisets: one
    not there is gone, the same change on another word is moved. Sentences are numbered as `film lint` numbers them,
    after `first` in earlier chapters. (kept, of how many, what was lost)."""
    said = lambda ch: [tuple(w.lower() for w in s.words) for s in ch.sentences]
    kept_, total = 0, 0
    out: list[str] = []
    ops = difflib.SequenceMatcher(None, said(last), said(now), autojunk=False).get_opcodes()
    pair = {i0 + d: j0 + d for tag, i0, i1, j0, _ in ops if tag == "equal" for d in range(i1 - i0)}
    # A card (T line) stands at a slot: before the i-th sentence, len(sentences) at the end. One of the last version
    # whose sentences round it are kept, side by side, is kept only as the card at the same slot with the same words.
    slot = lambda ch, b: next((i for i, s in enumerate(ch.sentences) if s.beat >= b), len(ch.sentences))
    cards_now = {slot(now, b): t for b, t in now.cards}
    for b, t in last.cards:
        i, n_ = slot(last, b), len(last.sentences)
        j = pair.get(i - 1, -2) + 1 if i else (0 if pair.get(0) == 0 else None)
        if i and i < n_ and pair.get(i) != j or j is None or j < 0 or (i == n_ and j != len(now.sentences)):
            continue  # the sentences round it changed: a card there is the note's to move or drop
        total += 1
        if cards_now.get(j) == t:
            kept_ += 1
        else:
            where = f"before sentence {first + i + 1}" if i < n_ else f"after sentence {first + n_}"
            out.append(f"the card {where}: `T {t}` " + (f"became `T {cards_now[j]}`" if j in cards_now else "is gone"))
    for tag, i0, i1, j0, _ in ops:
        for k, a, b in ((i0 + d + 1, last.sentences[i0 + d], now.sentences[j0 + d]) for d in range(i1 - i0) if tag == "equal"):
            old = collections.Counter((change_of(c), c.cue) for c in a.changes if not _is_hold(c))
            new = collections.Counter((change_of(c), c.cue) for c in b.changes if not _is_hold(c))
            left, total = new - old, total + sum(old.values())
            kept_ += sum((old & new).values())
            word = lambda w_: f"@{b.words[w_]}" if w_ is not None else "the sentence's start"
            for (c, w), m in (old - new).items():
                what = next(shown(x) for x in a.changes if (change_of(x), x.cue) == (c, w))
                for _ in range(m):
                    to = next((x for x, k_ in left.items() if x[0] == c and k_ > 0), None)
                    if to:
                        left[to] -= 1
                    out.append(f"sentence {first + k}: `{what}` " + (f"moved from {word(w)} to {word(to[1])}" if to else "is gone"))
    return kept_, total, out


type FindingKey = tuple[str] | tuple[str, tuple[int, tuple[tuple[str, ...], int]] | int, str]


def findings_of(seens: list[lint.Seen]) -> list[tuple[FindingKey, str]]:
    """`film lint`'s findings (lint.findings: the stage's and the measured ones), keyed by rule, sentence (chapter
    and place) and what each is about; one about the whole film (FILM_WIDE) by its rule alone."""
    at = [(c, p) for c, s in enumerate(seens, 1) for p in places(x.text for x in s.ch.sentences)]
    return [((f["rule"],) if f["rule"] in FILM_WIDE or f["says"].startswith("nothing changes on screen during") else
             (f["rule"], at[f["sentence"] - 1] if 0 < f["sentence"] <= len(at) else 0, f["who"]), lint.line(f))
            for f in (lint.findings(seens) if seens else [])]


FILM_WIDE = ("length", "rate", "rests")  # checked.film's findings about the whole film, put on some sentence


def fresh(was: list[tuple[FindingKey, str]], now: list[tuple[FindingKey, str]]) -> list[str]:
    """The findings of `now` the last version had no finding of: one finding answers one, so two are two."""
    left = collections.Counter(k for k, _ in was)
    out: list[str] = []
    for k, line in now:
        if left[k]:
            left[k] -= 1  # the last version had this one
        else:
            out.append(line)
    return out


class Lints:
    """`film lint`, the one lint of a redo, made three times: of the last version (staged first: a redo stops at
    once if it cannot be), of the writer's first answer against the stand-ins (its one repair turn, `keep`), and of
    the film as written (the last line). Each is a step in times.jsonl, held back until the note is met."""

    def __init__(self, film: Film, n: int) -> None:
        self.film, self.n, self.first = film, n, True
        self.steps: list[tuple[str, float, float, list[str]]] = []
        self.seens = self.timed(f"ch{n} lint last", lambda: lint.seen(film.f.root))  # refused: a SystemExit
        self.lastCh, self.before = self.seens[n - 1].ch, sum(len(s.ch.sentences) for s in self.seens[:n - 1])

    def timed[T](self, name: str, work: Callable[[], T], after: Sequence[str] = ()) -> T:
        t = time.monotonic()
        try:
            return work()
        finally:
            self.steps.append((name, t, time.monotonic(), list(after)))

    def lost(self, ch: story.Chapter) -> tuple[int, int, list[str]]:
        return lost(self.lastCh, ch, self.before)

    def answer(self, plan: story.Plan, ch: story.Chapter, *, deadline_at: float | None = None) -> list[str]:
        """What lint finds in the film with this answer for chapter n, staged in memory, and not in the last version."""
        seens, f, n = self.seens, self.film.f, self.n
        end = time.monotonic() + VALIDATE_WAIT if deadline_at is None else deadline_at

        def _compile_all() -> dict[str, cast.Drawing]:
            return {
                i: screens.drawing(plan.screens[i])
                if i in plan.screens
                else _drawing_in_memory(f, (f / f"cast/{i}.txt").read_text(), plan.cast[i])
                for i in sorted(story.named(ch) & set(plan.cast))
            }

        d = _run_bounded(end, n, "drawings", _compile_all)
        ex = ThreadPoolExecutor(words.WORKERS)
        try:
            futs = [ex.submit(self.film.speaker.speak, t, p) for t, p in self.film.speaker.pairs(ch.sentences)]
            pending: set[Future[words.Spoken]] = set(futs)
            while pending:
                left = _remaining(end, n, "speech")
                done_set, pending = wait_futures(pending, timeout=left, return_when=FIRST_EXCEPTION)
                for fut in done_set:
                    fut.result()
                if pending and time.monotonic() >= end:
                    raise ValidationTimeout(
                        f"ch{n} validation: timed out after {VALIDATE_WAIT:.0f} s waiting for speech"
                    )
            said = [fut.result() for fut in futs]
        except BaseException as exc:
            ex.shutdown(wait=False, cancel_futures=True)
            if not isinstance(exc, ValidationTimeout) and not self.film.voice.is_local:
                self.film.speaker.drain()
            raise
        else:
            ex.shutdown(wait=True)
        every = tuple(c for s in seens for x in (ch if s is seens[n - 1] else s.ch).sentences for c in x.changes)
        tl = _run_bounded(
            end, n, "staging",
            lambda: _stage_call(ch, plan, d, said, cast.look(plan), every, self.film.text_min, allow_shortfall=True),
        )
        now = [lint.Seen(plan, ch, tl, d, s.start, said, self.film.voice, text_min=self.film.text_min)
               if s is seens[n - 1] else s for s in seens]
        return _run_bounded(end, n, "lint", lambda: fresh(findings_of(seens), findings_of(now)))

    def finished(self) -> list[str]:
        """What `film lint` finds in the folder as it now stands and not in the last version."""
        return self.timed(f"ch{self.n} lint film", lambda: fresh(findings_of(self.seens), findings_of(lint.seen(self.film.f.root))))

    def keep(self, text: str, ch: story.Chapter, used: story.Plan) -> None:
        """The writer's first answer: what it lost of the last version and what lint newly finds go back to it in
        its one repair turn. The repair is taken."""
        deadline_at = _VALIDATION_DEADLINE.at
        _VALIDATION_DEADLINE.at = None
        if not self.first:
            return
        self.first = False
        end = time.monotonic() + VALIDATE_WAIT if deadline_at is None else deadline_at
        gone = self.lost(ch)[2]

        def _run_answer() -> list[str]:
            if _accepts_kw(self.answer, "deadline_at"):
                return self.answer(used, ch, deadline_at=end)
            return _run_bounded(end, self.n, "lint", lambda: self.answer(used, ch))

        new = self.timed(f"ch{self.n} lint answer", _run_answer, [f"ch{self.n} answer"])
        if gone or new:
            line = len(text.splitlines())
            parts: list[story.Refusal] = []
            if gone:
                parts.append(story.Refusal(
                    line,
                    f"these changes of the last version are gone or moved: {'; '.join(gone)}. Keep as you have it any "
                    "change the note itself asks to remove or move; restore only the others, as they were. A sentence may "
                    "carry three changes, so keep those beside yours",
                    "kept_lost",
                ))
            if new:
                parts.append(story.Refusal(line, f"lint finds what the last version did not: {'; '.join(new)}", "new_finding"))
            if len(parts) == 1:
                raise parts[0]
            err = story.Refusal(line, "; ".join(p.reason for p in parts), parts[0].id)
            err.items = tuple(parts)
            raise err

    def flush(self) -> None:
        for name, a, b, after in self.steps:
            self.film.f.time(name, a, b, after)
        self.steps.clear()


_REAL_LINTS_ANSWER = Lints.answer


def stop(root: Path, what: str, files: Sequence[str]) -> SystemExit:
    """A note redo cannot meet: one plain line, what it needed and what to do by hand. Nothing was written."""
    return SystemExit(f"redo: {what}; nothing was changed. To do it by hand, edit "
                      f"{' and '.join(str(root / f) for f in files)}, then run: film render {root}")


async def redo(
    root: Path,
    n: int,
    note: str | None,
    qc: bool = False,
    qc_rounds: int = 0,
    listen: bool = False,
) -> None:
    """Chapter n written again (with the note to its writer), and every other chapter reused as it is. In a
    film with a figure, the writer is told the figure's parts and may name new ones, which the drawer adds
    (grow) before anything is written; a note it cannot meet stops with one line (stop) and changes nothing."""
    run_qc, agy_bin = _validate_qc_args(qc, qc_rounds, listen)
    folder_of(root)  # no folder: one line, before a writer is started
    voice_ = folder_voice(root)
    floor = folder_floor(root)
    warm(voice_)
    with frames.pin_tools():
        film = Film(root, voice_, command="redo", text_min=floor)
        try:
            plan = film.plan = film.f.plan(text_min=floor)
            if not 1 <= n <= len(plan.heads):
                raise SystemExit(f"redo: the film has chapters 1 to {len(plan.heads)}, not {n}")
            def draw() -> None:
                assert film.plan is not None
                cur_plan = film.plan
                for m in cur_plan.cast.values():
                    drawn = film.f / f"cast/{m.id}.txt"
                    film.draw(m, cur_plan, drawn.read_text() if drawn.exists() else None)
            if not plan.figures:  # with a figure, once the note is met: a note that is not leaves the folder as it was
                draw()
            film.look = cast.look(plan)
            ask = note or "write it again afresh, in other words than before"
            audience = writers.audience_of((film.f / "audience.txt").read_text()) if (film.f / "audience.txt").exists() else None
            noted = dataclasses.replace(plan, heads=tuple(
                dataclasses.replace(h, point=f"{h.point} (A note on the last version, to act on: {ask})") if h.n == n else h
                for h in plan.heads))
            pace_val = None if film.voice.is_local else film.voice.pace
            grow_pace = 1.0 if film.voice.is_local else film.voice.pace
            def kept(k: int) -> Callable[[], tuple[story.Chapter, str]]:
                t = (film.f / f"ch{k}.txt").read_text()
                def read_kept() -> tuple[story.Chapter, str]:
                    assert film.plan is not None
                    return (story.parse_chapter(t, film.plan, k, on_disk=True, text_min=film.text_min), t)
                return read_kept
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
                draw()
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

            line_fut: asyncio.Future[str] | None = None
            if not run_qc and lints is not None and ch is not None and said is not None:
                line_fut = asyncio.ensure_future(asyncio.to_thread(summary, lints, ch, said))
            film.every = _every(from_disk(film.f, text_min=film.text_min)[1])  # then every chapter laid out for the whole film, as render does
            assert film.plan is not None
            film.window_sizes = window_sizes(film.plan, film.every)
            done = list(await asyncio.gather(*(chapter(film, k, kept(k), fresh=False) for k in range(1, len(plan.heads) + 1))))

            if not run_qc:
                await finish(film, [e for _, e in done])
                if not film.voice.is_local:
                    log(f"elevenlabs characters newly paid for: {film.speaker.paid}")
                if lints is not None and line_fut is not None:
                    say(await line_fut)
                    lints.flush()
            else:
                t_before_qc = time.monotonic()
                req_path = film.f / "request.txt"
                req_str = req_path.read_text(encoding="utf-8").strip() if req_path.is_file() else film.plan.title

                async def _redo_qc_rewrite(note_str: str) -> tuple[story.Chapter, str, bool]:
                    assert film.plan is not None
                    cur_plan = film.plan
                    if not cur_plan.figures:
                        return await asyncio.to_thread(
                            _rewrite_plain_chapter,
                            film,
                            loop,
                            n,
                            note_str,
                            heard,
                            audience,
                            pace_val,
                            "redo",
                            None,
                        )
                    cur_last = (film.f / f"ch{n}.txt").read_text()
                    fig_lints = await asyncio.to_thread(Lints, film, n)
                    fig_every_base = tuple(
                        c
                        for idx, s in enumerate(fig_lints.seens, 1)
                        if idx != n
                        for x in s.ch.sentences
                        for c in x.changes
                    )
                    fig_noted = dataclasses.replace(
                        cur_plan,
                        heads=tuple(
                            dataclasses.replace(
                                h, point=f"{h.point} (A note on the last version, to act on: {note_str})",
                            )
                            if h.n == n
                            else h
                            for h in cur_plan.heads
                        ),
                    )

                    deadline_s = QC_REWRITE_DEADLINE
                    write_end = time.monotonic() + deadline_s
                    fig_qc_prev_seen: lint.Seen | None = (
                        fig_lints.seens[n - 2] if n > 1 and len(fig_lints.seens) >= n - 1 else None
                    )

                    def _v_fig(t: str, c: story.Chapter, p: story.Plan) -> None:
                        _VALIDATION_DEADLINE.at = write_end
                        try:
                            _validate_candidate(
                                film, loop, n, t, c, p,
                                every=(*fig_every_base, *(d for s in c.sentences for d in s.changes)),
                                deadline_at=write_end,
                                budget_s=deadline_s,
                                prev_seen=fig_qc_prev_seen,
                            )
                        except BaseException:
                            _VALIDATION_DEADLINE.at = None
                            raise

                    def _rv_fig(t: str, c: story.Chapter, p: story.Plan, obs: list[story.Refusal]) -> None:
                        _VALIDATION_DEADLINE.at = write_end
                        try:
                            _validate_candidate(
                                film, loop, n, t, c, p,
                                every=(*fig_every_base, *(d for s in c.sentences for d in s.changes)),
                                deadline_at=write_end,
                                budget_s=deadline_s,
                                allow_shortfall=True,
                                observed=obs,
                                prev_seen=fig_qc_prev_seen,
                            )
                        except BaseException:
                            _VALIDATION_DEADLINE.at = None
                            raise

                    use_fig_val = getattr(fig_lints.answer, "__func__", None) is _REAL_LINTS_ANSWER
                    fig_rec = folder.AttemptRecorder(film.f, "redo", "chapter", chapter=n).for_writer(1)

                    def _w_fig() -> tuple[story.Chapter, str]:
                        try:
                            return _call_chapter(
                                fig_noted, n, heard, audience, "", fig_rec,
                                grow=True, previous=cur_last, keep=fig_lints.keep, pace=pace_val,
                                text_min=film.text_min,
                                validate=_v_fig if use_fig_val else None,
                                repair_validate=_rv_fig if use_fig_val else None,
                                drawings=_ready_drawings(film, fig_noted),
                                hedge=False,
                                overall_deadline=deadline_s,
                                max_repairs=QC_REWRITE_REPAIRS,
                            )
                        finally:
                            _VALIDATION_DEADLINE.at = None

                    if _accepts_kw(writers.chapter, "overall_deadline"):
                        ch_new, raw_text = await asyncio.to_thread(_w_fig)
                    else:
                        ch_new, raw_text = await asyncio.to_thread(
                            _run_bounded, write_end, n, "qc rewrite", _w_fig, budget_s=deadline_s,
                        )
                    clean_text, _ = writers.asides(raw_text)
                    plan_mod = False
                    if new_parts := figure.asked(clean_text, cur_plan):
                        cand_plan, ch_new = await asyncio.to_thread(
                            grow, cur_plan, n, clean_text, new_parts,
                            pace=grow_pace, f=film.f, text_min=film.text_min,
                        )
                        if use_fig_val:
                            await asyncio.to_thread(
                                _validate_candidate,
                                film, loop, n, clean_text, ch_new, cand_plan,
                                (*fig_every_base, *(d for s in ch_new.sentences for d in s.changes)),
                                deadline_at=write_end,
                                budget_s=deadline_s,
                                allow_shortfall=True,
                                prev_seen=fig_qc_prev_seen,
                            )
                        film.plan = cand_plan
                        for fid in new_parts:
                            film.f.write(f"cast/{fid}.svg", film.plan.figures[fid].source)
                        plan_mod = True
                    fig_lints.flush()
                    return ch_new, clean_text, plan_mod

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
                    rewrite_fn=_redo_qc_rewrite,
                    concurrent_chapters=False,
                )
                done[n - 1] = (final_ch, final_ref)
                if changed:
                    film.every = tuple(
                        c for ch_i, _ in done
                        for s in ch_i.sentences
                        for c in s.changes
                    )
                    film.window_sizes = window_sizes(film.plan, film.every)
                    refreshed = await asyncio.gather(*(
                        _produce_chapter(
                            film, k, ch_k, *film.chapter_ready[k],
                            film.window_sizes, record_steps=False,
                        )
                        for k, (ch_k, _) in enumerate(done, 1)
                    ))
                    done = [
                        (ch_k, entry)
                        for (ch_k, _), entry in zip(done, refreshed)
                    ]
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
                log(film.waited_on("film"))
                if not film.voice.is_local:
                    log(f"elevenlabs characters newly paid for: {film.speaker.paid}")
                if lints is not None and said is not None:
                    say(await asyncio.to_thread(summary, lints, final_ch, said))
                    lints.flush()
        finally:
            film.close()


def _first(e: BaseException) -> str:
    """An error as one short phrase: its first line."""
    return (str(e).strip().splitlines() or [type(e).__name__])[0][:160]


def summary(lints: Lints, ch: story.Chapter, said: dict[str, list[str]]) -> str:
    """One line a caller reads after a redo on a figure: what of the last version was kept, what is gone or moved
    (three named, then a count), what `film lint` finds in the film as written that the last version did not,
    and what of the note was left out. Sentences are numbered as `film lint` numbers them."""
    kept_, total, gone = lints.lost(ch)
    try:
        new = lints.finished()
    except (Exception, SystemExit) as e:  # the film is made; the line says lint could not be read rather than failing it
        new = [f"lint could not run ({_first(e)})"]
    parts = [f"redo: kept {kept_} of {total} changes of the last version in sentences whose words stayed"]
    if gone:
        parts.append("gone or moved: " + "; ".join(gone[:3]) + (f" and {len(gone) - 3} more" if len(gone) > 3 else ""))
    parts.append(("new lint: " + "; ".join(new)) if new else "no new lint finding")
    parts += [f"left out: {x}" for x in said["LEFT"]]
    return " | ".join(parts).replace("\n", " ")


def from_disk(
    f: Folder,
    only: int | None = None,
    held: bool = False,
    compile_drawings: bool = True,
    text_min: int | None = None,
) -> tuple[story.Plan, dict[int, tuple[story.Chapter, str]], dict[str, str]]:
    """The plan, the chapters (all, or only that one) and the drawings they use, as the folder holds them
    now: (plan, {n: (chapter, text)}, {id: drawing text}). A text that no longer parses is refused here,
    with the parser's message and its line, before anything is written. `held` (render) holds the film to
    what make holds it to as well: what was asked is named, as the title says it."""
    floor = folder_floor(f.root) if text_min is None else text_min

    def read(name: str) -> str:
        try:
            data = (f / name).read_bytes()
        except FileNotFoundError:
            raise refused(f"{f / name} is missing") from None
        except OSError as e:
            raise refused(f"{f / name} cannot be read: {e.strerror}") from None
        try:
            return data.decode()
        except UnicodeDecodeError as e:
            raise refused(f"{f / name} line {data[:e.start].count(10) + 1}: not UTF-8 text") from None

    def at(name: str, text: str, line: int, reason: str) -> SystemExit:
        lines = text.splitlines()
        return refused(f"{f / name} line {line}: {reason}" + (f"\n  {lines[line - 1]}" if 1 <= line <= len(lines) else ""))

    def parsed[T](name: str, parse: Callable[[str], T]) -> tuple[T, str]:
        text = read(name)
        try:
            return parse(text), text
        except story.Refusal as r:
            if (svg := re.match(r"cast/([\w-]+)\.svg: (.*)", r.reason, re.S)) and svg[1] in figures:
                raise at(f"cast/{svg[1]}.svg", figures[svg[1]], r.line, svg[2]) from None  # the figure's own line
            if name != "plan.txt" and (idle := re.fullmatch(r"no chapter uses ([^;\n]+)[^\n]*", r.reason)):
                # a member the plan declares and no chapter uses is the plan's line, not the chapter's; when the
                # chapter has faults of its own (a member renamed in the plan only), those are what is wrong
                first = idle[1].split(", ")[0]
                k = next((k for k, x in enumerate(plans, 1) if x[:1] in "CKWF" and x[2:].split(" ", 1)[0] == first), 0)
                raise at("plan.txt", "\n".join(plans), k, idle[0]) from None
            raise at(name, text, r.line, str(r).split(": ", 1)[1]) from None

    figures = {p.stem: read(f"cast/{p.name}") for p in sorted((f / "cast").glob("*.svg"))}  # as Folder.plan reads them
    plan, plan_text = parsed("plan.txt", lambda t: story.parse_plan(t, sum(x.startswith("H ") for x in t.splitlines()), figures, text_min=floor, on_disk=True))
    plans = plan_text.splitlines()
    if only is not None and not 1 <= only <= len(plan.heads):
        raise refused(f"the film has chapters 1 to {len(plan.heads)}, not {only}")
    # held to what make holds a film to: the request as make kept it (request.txt); in a folder from before that,
    # the title, which says what was asked in the asker's words (prompts/plan.md)
    asked = (read("request.txt").strip() if (f / "request.txt").is_file() else plan.title) if held else ""
    chapters = {n: parsed(f"ch{n}.txt", lambda t, n=n: story.parse_chapter(t, plan, n, asked, on_disk=True, text_min=floor))
                for n in ([only] if only is not None else range(1, len(plan.heads) + 1))}
    if held and len(chapters) > 1:  # what make only notes for a longer film, render notes too
        for check in (lambda: story.check_cast(plan, [story.named(ch) for ch, _ in chapters.values()]),
                      lambda: story.check_request(asked, [ch for ch, _ in chapters.values()])):
            try:
                check()
            except story.Refusal as r:
                log(f"film: note: {r.reason}")
    used = {m for ch, _ in chapters.values() for m in story.named(ch)} & set(plan.cast)
    if compile_drawings:
        drawn = {i: parsed(f"cast/{i}.txt", lambda t, i=i: f.drawing(t, plan.cast[i]))[1] for i in sorted(used - set(plan.screens))}
    else:
        drawn = {i: read(f"cast/{i}.txt") for i in sorted(used - set(plan.screens))}
    return plan, chapters, drawn


def _every(chapters: dict[int, tuple[story.Chapter, str]]) -> tuple[Direction, ...]:
    """Every change of every chapter: what the windows are laid out for, once for the whole film."""
    return tuple(c for ch, _ in chapters.values() for s in ch.sentences for c in s.changes)


def refused(what: str, film: bool = True) -> SystemExit:
    """A refusal of render, sheet or still: what, where and why on one line, then, for a film that exists,
    that nothing was changed."""
    return SystemExit(f"film: {what}" + ("\nnothing was changed" if film else ""))


def folder_of(root: Path) -> Folder:
    """The film's folder, refused without creating anything if there is none."""
    if not root.is_dir():
        raise refused(f"there is no film at {root}", film=False)
    return Folder(root)


def output(out: Path) -> Path:
    """Where a picture goes: its folder is made if need be; a folder is not a file name."""
    if out.is_dir():
        raise refused(f"--out {out} is a folder; give it a file name, like {out / 'still.png'}")
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


async def render(root: Path, only: int | None = None, voice: str | None = None, keep_speech: bool = False) -> None:
    """The film made again from its folder's text, calling no writer and no drawer: a sentence that did
    not change keeps its voice, and a chapter that did not change its file. With `--voice`, writes or
    updates voice.txt for the film and renders with that voice. With `--keep-speech`, writes the local
    voice's spoken sentences into `kokoro_cache/` and renders from those 16-bit samples."""
    f = folder_of(root)
    if voice is not None:
        voice_ = voice_of(voice)
        if only is not None and voice_ != folder_voice(root):
            raise SystemExit("film: cannot change voice with --chapter; render the whole film without --chapter")
    else:
        voice_ = folder_voice(root)
    if keep_speech and not voice_.is_local:
        raise SystemExit("film: --keep-speech is for the local voice; ElevenLabs speech is already kept in elevenlabs_cache/")
    floor = folder_floor(root)
    plan, chapters, drawn = from_disk(f, only, held=True, text_min=floor)
    with frames.pin_tools():
        film = Film(root, voice_, f=f, text_min=floor, keep_speech=keep_speech)
        try:
            film.plan, film.look = plan, cast.look(plan)
            film.every = _every(from_disk(film.f, text_min=floor)[1] if only is not None else chapters)
            film.window_sizes = window_sizes(plan, film.every)
            for i in sorted({m for ch, _ in chapters.values() for m in story.named(ch)} & set(plan.cast)):
                film.draw(plan.cast[i], plan, drawn.get(i))
            try:
                done = await asyncio.gather(*(chapter(film, n, lambda c=c: c, fresh=False) for n, c in chapters.items()))
            except story.Refusal as r:
                raise refused(str(r)) from None
            if voice is not None and only is None:
                frames.verify_pinned_tools()
                film.f.write("voice.txt", voice_.format() + "\n")
            if only is not None:
                frames.verify_pinned_tools()
                say(f"chapter {film.f / f'ch{only}.mp4'}")
            else:
                await finish(film, [e for _, e in done])
            if not film.voice.is_local:
                say(f"elevenlabs characters newly paid for: {film.speaker.paid}")
            film.f.tidy(len(plan.heads))
        finally:
            film.close()


@overload
def staged(root: Path, voices: Literal[False] = False) -> list[tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing]]]: ...
@overload
def staged(root: Path, voices: Literal[True]) -> list[tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]]]: ...


def staged(
    root: Path,
    voices: bool = False,
) -> (
    list[tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing]]]
    | list[tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]]]
):
    """Each chapter's timeline from the folder's text as it is now, with the drawings it shows: what a
    still is drawn from, with no video made or read. A sentence not spoken before is spoken now. With
    `voices`, each chapter's spoken sentences come fourth, for what needs their word times (lint)."""
    f = folder_of(root)
    speaker = Speaker(f, folder_voice(root))
    floor = folder_floor(root)
    plan, chapters, drawn = from_disk(f, text_min=floor)
    look, every = cast.look(plan), _every(chapters)
    with speaker.pool() as submit:
        spoken = {n: [submit(t, p) for t, p in speaker.pairs(ch.sentences)] for n, (ch, _) in chapters.items()}
        if not speaker.voice.is_local:
            for done in as_completed([s for futs in spoken.values() for s in futs]):
                done.result()
        if voices:
            out_v: list[tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]]] = []
            for n, (ch, _) in chapters.items():
                used = sorted(story.named(ch) & set(plan.cast))
                d = {i: screens.drawing(plan.screens[i]) if i in plan.screens else f.drawing(drawn[i], plan.cast[i]) for i in used}
                said = [s.result() for s in spoken[n]]
                try:
                    tl = _stage_call(ch, plan, d, said, look, every if every else (), floor, allow_shortfall=True)
                except story.Refusal as r:
                    raise refused(f"{f / f'ch{n}.txt'} {r}") from None
                out_v.append((ch, tl, d, said))
            return out_v
        out: list[tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing]]] = []
        for n, (ch, _) in chapters.items():
            used = sorted(story.named(ch) & set(plan.cast))
            d = {i: screens.drawing(plan.screens[i]) if i in plan.screens else f.drawing(drawn[i], plan.cast[i]) for i in used}
            said = [s.result() for s in spoken[n]]
            try:
                tl = _stage_call(ch, plan, d, said, look, every if every else (), floor, allow_shortfall=True)
            except story.Refusal as r:
                raise refused(f"{f / f'ch{n}.txt'} {r}") from None
            out.append((ch, tl, d))
        return out


def sheet(root: Path, out: Path | None) -> None:
    """One numbered still per sentence (stage.still), frames.SHEET to a sheet, as NAME-1.png, NAME-2.png…;
    pages an earlier, longer film left under that name are taken away: only pages this command wrote, as it
    wrote them (the film's .cache/sheets.json keeps each page's path and digest)."""
    tiles = [(ch.n, tl, d, k, s) for ch, tl, d in staged(root) for k, s in enumerate(ch.sentences)]
    out = output(out or root / "sheet.png")
    pages = [tiles[i:i + frames.SHEET] for i in range(0, len(tiles), frames.SHEET)]
    page = lambda p: out.with_name(f"{out.stem}-{p}{out.suffix}")
    record = root / ".cache" / "sheets.json"
    try:
        wrote = json.loads(record.read_text())
    except (OSError, ValueError):
        wrote = {}
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    for p, tiles_ in enumerate(pages):
        first = p * frames.SHEET + 1
        frames.sheet([stage.frame(s, d, i) for _, tl, d, k, _ in tiles_ for s, i in [stage.still(tl, k)]], first, page(p + 1))
        wrote[str(page(p + 1).resolve())] = digest(page(p + 1))
        say(f"sheet {page(p + 1)} sentences {first}-{first + len(tiles_) - 1}")
        for j, (n, _, _, k, s) in enumerate(tiles_):
            say(f"  {first + j} {f'(chapter {n} begins) ' if k == 0 else ''}{s.text}")
    p = len(pages) + 1
    while page(p).is_file():  # this command's own pages, from a film that had more sentences, and only those
        key = str(page(p).resolve())
        if wrote.get(key) == digest(page(p)):
            page(p).unlink()
        wrote.pop(key, None)
        p += 1
    folder.put(record, json.dumps(wrote, indent=1))


def still(root: Path, sentence: int | None, at: float | None, out: Path | None) -> None:
    """One frame at full size, drawn from the stage: sentence N's still (stage.still), or the frame a player
    shows at that second of the film."""
    films = staged(root)
    out = output(out or root / "still.png")
    asked = f"sentence {sentence}" if at is None else f"moment {at} s"
    count, length, start = sum(len(c.sentences) for c, _, _ in films), sum(tl.seconds for _, tl, _ in films), 0.0
    for ch, tl, d in films:
        if sentence is not None and 1 <= sentence <= len(ch.sentences):
            tl, i = stage.still(tl, sentence - 1)
            break
        if at is not None and start <= at < start + tl.seconds:
            i = min(math.floor((at - start) * stage.FPS + 1e-9), frames.frame_count(tl) - 1)
            break
        sentence, start = sentence and sentence - len(ch.sentences), start + tl.seconds
    else:
        raise refused(f"the film has sentences 1 to {count} and lasts {length:.2f} s; there is no {asked}")
    frames.still(tl, d, i / stage.FPS, out)
    say(f"still {out}")


def qc(root: Path, chapter_n: int | None = None, listen: bool = False) -> None:
    """Run QC on each rendered chapter (all in parallel), keeping qc.jsonl and faults.txt.

    Verifies every requested chapter against its published render (`_built_chapter_ref`,
    `_pic_input_digests`, `_input_diff`) and stages only the chapters asked for; refuses before
    staging or calling QC or the listener if any requested chapter has changed since rendering.
    """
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
        for text, prev in speaker.pairs(ch.sentences):
            sp = words.load_cached_speech(
                text, story.split_words(text), f.cache / "voice", voice=voice, previous_text=prev,
            )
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


def _built_chapter_ref(f: Folder, n: int) -> folder.ChapterRef | None:
    """Read-only lookup of the ChapterRef chN.mp4 was built from, without mutating mtimes or requiring matching tool wrappers."""
    p = f.cache / f"ch{n}.from"
    if not (p.is_file() and (f.root / f"ch{n}.mp4").is_file()):
        return None
    try:
        data = json.loads(p.read_text())
        if not isinstance(data, dict) or "pic" not in data or "sound" not in data:
            return None
        pic = f.cache / "frames" / data["pic"]
        snd = f.cache / "sound" / data["sound"]
    except (OSError, ValueError, TypeError):
        return None
    if not (f.frames_entry_complete(pic) and f._entry_complete(snd, "sound")):
        return None
    return folder.ChapterRef(pic, snd)


def _cached_drawing_readonly(f: Folder, text: str, member: story.Member) -> cast.Drawing | None:
    """Read a compiled drawing from .cache/drawings without ever compiling or writing."""
    path = f.cache / "drawings" / f"{f.drawing_key(text, member)}.pickle"
    if not path.is_file():
        return None
    try:
        loaded: object = pickle.loads(path.read_bytes())
        return loaded if isinstance(loaded, cast.Drawing) else None
    except (OSError, pickle.UnpicklingError, EOFError):
        return None


def _input_diff(recorded: object, current: dict[str, str], ignore: set[str]) -> list[str]:
    if not isinstance(recorded, dict):
        return ["metadata"]
    return [k for k, v in current.items() if k not in ignore and recorded.get(k) != v]


def inspect_film(root: Path, only: int | None = None) -> None:
    """Strictly read-only JSON dump of per-frame SVG digests and sound sample digests for built chapters.
    Speaks nothing, compiles nothing into .cache, writes nothing, and refuses plainly if not built for current text."""
    f = folder_of(root)
    voice = folder_voice(root)
    floor = folder_floor(root)
    plan, chapters, drawn = from_disk(f, only, compile_drawings=False, text_min=floor)
    if only is not None and plan.screens:
        all_chapters = from_disk(f, None, compile_drawings=False, text_min=floor)[1]
    else:
        all_chapters = chapters
    look = cast.look(plan)
    every = _every(all_chapters) if plan.screens else ()
    sizes = window_sizes(plan, every) if plan.screens else {}
    speaker = Speaker(f, voice)

    out_chapters, refs = [], []
    for n, (ch, _) in chapters.items():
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
                    raise refused(f"chapter {n} is missing cached drawing for {i}; run: film render {root}")
                d[i], got[i] = compiled, (drawn[i], compiled)

        said: list[words.Spoken] = []
        for idx, (text, prev) in enumerate(speaker.pairs(ch.sentences)):
            sp = words.load_cached_speech(
                text, story.split_words(text), f.cache / "voice", voice=voice, previous_text=prev,
            )
            if sp is None:
                raise refused(f"chapter {n} sentence {idx + 1} has no cached speech; run: film render {root}")
            said.append(sp)

        ref = _built_chapter_ref(f, n)
        if ref is None:
            raise refused(f"chapter {n} is not built (ch{n}.mp4 or cache entry missing); run: film render {root}")

        _, pic_inputs = _pic_input_digests(plan, n, ch, got, said, look, sizes, floor)
        pic_meta = f.frames_meta(ref.pic)
        if pic_meta is None:
            raise refused(f"chapter {n} is missing cached metadata; run: film render {root}")
        if diff := _input_diff(pic_meta.get("inputs"), pic_inputs, {"film-raster", "ffmpeg"}):
            raise refused(
                f"chapter {n} is not built for the current text ({', '.join(diff)} changed); run: film render {root}"
            )

        stage_drawings = dict(d)
        tl = _stage_call(
            ch, plan, stage_drawings, said, look, every if (every and plan.screens) else (), floor,
            allow_shortfall=True,
        )
        snd_inputs = _sound_input_digests(tl.seconds, tl.sentences, tl.keys, said)
        snd_meta = json.loads((ref.sound / "meta.json").read_text())
        if diff := _input_diff(snd_meta.get("inputs"), snd_inputs, {"ffmpeg"}):
            raise refused(
                f"chapter {n} sound is not built for the current text ({', '.join(diff)} changed); run: film render {root}"
            )

        count = frames.frame_count(tl)
        svg_hashes = [
            hashlib.sha256(stage.frame(tl, stage_drawings, i).encode()).hexdigest()[:16]
            for i in range(count)
        ]
        mix, fx = sound.track(tl, said)
        out_chapters.append({
            "chapter": ch.n,
            "frames": count,
            "svg_hashes": svg_hashes,
            "sound_samples": len(mix),
            "sound_sha256": hashlib.sha256(mix.tobytes()).hexdigest(),
            "fx_sha256": hashlib.sha256(fx.tobytes()).hexdigest(),
        })
        refs.append(ref)

    if only is None:
        titles = [h.point for h in plan.heads]
        want = folder.film_inputs(refs, titles)
        prev = f.film_made_from()
        if prev is None or prev.get("manifest") != want["manifest"] or prev.get("has_sfx") != want["has_sfx"]:
            raise refused(f"film is not built for the current text (film.mp4/film.json missing or stale); run: film render {root}")

    say(json.dumps({"chapters": out_chapters}))


def _leave(code: int) -> NoReturn:
    """Flush output, run exit hooks, and exit without waiting on stalled threads."""
    sys.stdout.flush()
    sys.stderr.flush()
    atexit._run_exitfuncs()
    os._exit(code)


def main(argv: Sequence[str] | None = None) -> NoReturn:
    p = argparse.ArgumentParser(prog="film", description="A narrated explainer film from one sentence.")
    sub = p.add_subparsers(dest="command", required=True)
    m = sub.add_parser("make")
    m.add_argument("--request", required=True)
    m.add_argument("--minutes", type=float, required=True)
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--source", type=Path)
    m.add_argument("--audience", help="who watches and what they already know, in one sentence")
    m.add_argument("--ways", help=f"how the film leads the eye, of: {', '.join(story.WAYS)} (\"strong, underline\")")
    m.add_argument("--voice", help="narration voice: local (default), elevenlabs (spuds), elevenlabs:jon, elevenlabs:max, or elevenlabs:<voice id>")
    m.add_argument("--qc", action=argparse.BooleanOptionalAction, default=True,
                   help="run QC on each rendered chapter (default: on; --no-qc to skip)")
    m.add_argument("--qc-rounds", type=int, default=0,
                   help="maximum QC rewrite rounds per chapter (default: 0, report only)")
    m.add_argument("--listen", action="store_true", help="also watch and listen to each chapter's video with agy")
    r = sub.add_parser("redo")
    r.add_argument("--film", type=Path, required=True)
    r.add_argument("--chapter", type=int, required=True)
    r.add_argument("--note")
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
    r = sub.add_parser("sheet", help="one numbered still per sentence, nine to a sheet")
    r.add_argument("film", type=Path)
    r.add_argument("--out", type=Path)
    r = sub.add_parser("still", help="one frame at full size")
    r.add_argument("film", type=Path)
    which = r.add_mutually_exclusive_group(required=True)
    which.add_argument("--sentence", type=int)
    which.add_argument("--at", type=float)
    r.add_argument("--out", type=Path)
    r = sub.add_parser("lint", help="what a viewer would see wrong in motion, sentence by sentence; exit 1 with findings")
    r.add_argument("film", type=Path)
    r.add_argument("--chapter", type=int)
    r.add_argument("--json", action="store_true", help="the findings as a list of objects")
    r.add_argument("--only", help="comma-separated rule ids to run alone (one finding per line: <id> ch<N> s<N> <start>s: <message>)")
    r.add_argument("--texts", action="store_true", help="print every text visibly on screen during each sentence")
    r = sub.add_parser("inspect", help="read-only per-frame SVG hashes and sound sample digests as JSON")
    r.add_argument("film", type=Path)
    r.add_argument("--chapter", type=int)
    r = sub.add_parser("qc", help="run QC on each rendered chapter and list standing faults")
    r.add_argument("film", type=Path)
    r.add_argument("--chapter", type=int)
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
        from . import score
        code = score.main(a.film, a.chapter, a.json, a.save, a.against, a.cut, a.why, a.added)
        (_leave if _live_eleven() else sys.exit)(code)
    if a.command == "judge":  # no model call: blind sets, scores, verdicts and picks (judge.py)
        sys.exit(judge.main(a))

    async def run() -> None:
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(96))  # sentences, calls, drawings
        if a.command == "make":
            if not a.qc and a.qc_rounds > 0:
                raise SystemExit("film: --no-qc cannot be combined with --qc-rounds")
            source = a.source.read_text(errors="replace") if a.source else None
            await make(
                a.request, max(1, round(a.minutes)), a.out, source, a.audience, a.ways, a.voice,
                qc=a.qc, qc_rounds=a.qc_rounds, listen=a.listen,
            )
        elif a.command == "render":
            await render(a.film, a.chapter, a.voice, a.keep_speech)
        elif a.command == "sheet":
            await asyncio.to_thread(sheet, a.film, a.out)
        elif a.command == "still":
            await asyncio.to_thread(still, a.film, a.sentence, a.at, a.out)
        elif a.command == "inspect":
            await asyncio.to_thread(inspect_film, a.film, a.chapter)
        elif a.command == "qc":
            await asyncio.to_thread(qc, a.film, a.chapter, a.listen)
        else:
            if not a.qc and a.qc_rounds > 0:
                raise SystemExit("film: --no-qc cannot be combined with --qc-rounds")
            await redo(a.film, a.chapter, a.note, qc=a.qc, qc_rounds=a.qc_rounds, listen=a.listen)

    code, loop = 0, asyncio.new_event_loop()
    try:  # not asyncio.run: on leaving it would wait for every thread, a late second attempt among them
        loop.run_until_complete(run())
    except SystemExit as e:  # a refusal: its own words and nothing after them
        if isinstance(e.code, str):
            log(e.code)
        code = e.code if isinstance(e.code, int) else 1
    except (words.VoiceError, frames.ToolChangedError, ValidationTimeout) as e:  # plain one-line refusal (voice layer, replaced tool, or validation deadline)
        log(f"film: {e}")
        code = 1
    except Exception as e:
        traceback.print_exc()
        log(f"film: {e}")
        code = 1
    # Leave now: a second attempt still writing or a stalled voice request past drain is not waited for.
    _leave(code)


if __name__ == "__main__":
    main()
