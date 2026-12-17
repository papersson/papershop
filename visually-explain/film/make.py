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
from collections.abc import Awaitable, Callable, Generator, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, as_completed, wait as wait_futures
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, NoReturn, TypedDict, assert_never, overload

import numpy as np

from . import cast, figure, folder, judge, lint, screens, sound, story, sync, taste, words, writers
from . import qc as qc_
from . import spill as spill_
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
from .pictures import figure as pic_figure
from .pictures import frames, stage

DRAWER, STANDBY = "opus", "sonnet"  # opus draws best; sonnet is the second attempt for a late drawing
LATE = 25.0  # s: an opus drawing takes 15 to 22 s, so one still going at 25 is stuck, not slow
EXIT_NOT_CLEAN: int = 3  # make handed back a film with one or more refused chapters (see faults.txt)
PLACEHOLDER_CARD_SECONDS: float = (
    math.ceil(3.0 * stage.FPS / frames.ALIGN) * frames.ALIGN / stage.FPS
)  # 3 s aligned to whole AAC packets (96 frames = 3.2 s)
_POLISH_LOCK = threading.Lock()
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


# Local speech needs the location only for corrected sentences. Paid speech needs the previous line.
SpeechContext = words.Position | str | None
SpeechKey = str | tuple[str, SpeechContext]


class _LocalOptions(TypedDict, total=False):
    position: words.Position
    local_cache: Path
    keep_speech: bool
    on_miss: Callable[[], object] | None
    use_index: bool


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

    def pairs(self, ch: story.Chapter) -> list[tuple[str, SpeechContext]]:
        if not self.voice.is_local:
            return [(s.text, ch.sentences[i - 1].text if i else None) for i, s in enumerate(ch.sentences)]
        corrected = {(k.chapter, k.sentence, k.text) for k in words.read_pronunciations(self.f.root)}
        return [(s.text, (ch.n, i) if (ch.n, i, s.text) in corrected else None)
                for i, s in enumerate(ch.sentences, 1)]

    def cached(self, text: str, context: SpeechContext) -> words.Spoken | None:
        return words.load_cached_speech(
            text, story.split_words(text), self.f.cache / "voice", voice=self.voice,
            previous_text=context if isinstance(context, str) else None,
            eleven_cache=None if self.voice.is_local else self.f.root / "elevenlabs_cache",
            position=context if isinstance(context, tuple) else None,
        )

    def speak(
        self,
        text: str,
        context: SpeechContext = None,
        on_miss: Callable[[], object] | None = None,
        use_index: bool = True,
    ) -> words.Spoken:
        global _LIVE_ELEVEN
        pass_miss = on_miss is not None and _accepts_kw(words.speak, "on_miss")
        pass_idx = not use_index and _accepts_kw(words.speak, "use_index")
        if on_miss is not None and not pass_miss:
            on_miss()  # monkeypatched words.speak without on_miss: treat as synthesized
        if self.voice.is_local:
            options: _LocalOptions = {}
            if isinstance(context, tuple):
                options["position"] = context
            if self.keep_speech:
                options.update(local_cache=self.f.root / words.LOCAL_CACHE, keep_speech=True)
            if pass_miss:
                options["on_miss"] = on_miss
            if pass_idx:
                options["use_index"] = False
            return words.speak(text, story.split_words(text), self.f.cache / "voice", **options)
        previous_text = context if isinstance(context, str) else None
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
    def pool(self) -> Generator[Callable[[str, SpeechContext], Future[words.Spoken]]]:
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
        self.chapter_frame_build: dict[int, dict[str, object]] = {}
        self.refused_chapters: dict[int, folder.RefusedChapter] = {}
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
        self.newly_spoken: set[SpeechKey] = set()
        self.cores = asyncio.Semaphore(1)  # a render fills every core: one at a time, so the first chapter is first
        # Sentences wait here, chapter 1's first, and only as many go to the pool as it has workers: a later
        # chapter's sentences never queue in the pool ahead of an earlier one's.
        self.sentences: asyncio.PriorityQueue[
            tuple[int, int, SpeechKey, str, SpeechContext, asyncio.Future[words.Spoken]]
        ] = asyncio.PriorityQueue()
        self.said: dict[SpeechKey, asyncio.Future[words.Spoken]] = {}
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

    def say(self, n: int, text: str, context: SpeechContext = None) -> asyncio.Future[words.Spoken]:
        """The sentence spoken, once however often it is asked for: a repaired chapter's lines come again,
        and only the sentences that changed are new."""
        key: SpeechKey = text if self.voice.is_local and context is None else (text, context)
        if key not in self.said:
            self.said[key] = asyncio.get_running_loop().create_future()
            self.sentences.put_nowait((n, len(self.said), key, text, context, self.said[key]))
        return self.said[key]

    def line(self, n: int, line: str) -> None:
        """A line of chapter n as it is written: a local sentence goes to the voice at once. A paid ElevenLabs
        voice waits until the chapter parses, so refused drafts are never paid for and previous_text matches render."""
        if self.voice.is_local and line.startswith("S "):
            text = story.unmarked(line[2:].strip())
            # Drafts can restart. Wait for pairs() to supply the sentence number
            # when this line could have a position-specific reading.
            if not any(k.chapter == n and k.text == text for k in words.read_pronunciations(self.f.root)):
                self.say(n, text)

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
                d_mem = _drawing_in_memory(film.f, drawn_path.read_text(), m)
                out[cid] = d_mem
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
        case MoveInDiagram(diagram=diagram, part=part, to=to, cue=cue, slow=slow, peers=peers):
            match to:
                case Home():
                    fig_dest: list[object] = ["home"]
                case str():
                    fig_dest = ["place", to]
                case _ as never:
                    assert_never(never)
            key: list[object] = ["move_in_diagram", diagram, part, fig_dest, cue, slow]
            if peers:
                key.append([_direction_key(dataclasses.replace(d, part=p, to=dest, peers=())) for p, dest in peers])
            return key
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
    use_every = bool(every) and (_accepts_kw(stage.stage, "film") or _accepts_kw(stage.stage, "every"))
    pass_min = text_min != stage.TEXT_MIN and _accepts_kw(stage.stage, "text_min")
    pass_sf = allow_shortfall and _accepts_kw(stage.stage, "allow_shortfall")
    if pass_min and pass_sf:
        return (
            stage.stage(ch, plan, drawings, spoken, look, every, text_min=text_min, allow_shortfall=True)
            if use_every
            else stage.stage(ch, plan, drawings, spoken, look, text_min=text_min, allow_shortfall=True)
        )
    if pass_min:
        return (
            stage.stage(ch, plan, drawings, spoken, look, every, text_min=text_min)
            if use_every
            else stage.stage(ch, plan, drawings, spoken, look, text_min=text_min)
        )
    if pass_sf:
        return (
            stage.stage(ch, plan, drawings, spoken, look, every, allow_shortfall=True)
            if use_every
            else stage.stage(ch, plan, drawings, spoken, look, allow_shortfall=True)
        )
    return stage.stage(ch, plan, drawings, spoken, look, every) if use_every else stage.stage(ch, plan, drawings, spoken, look)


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


def _estimate_sentence(text: str, ws: Sequence[str], wpm: int) -> words.Spoken:
    """Estimate word start/end times for one uncached sentence from `wpm`, word lengths, and punctuation pauses.

    Calibrated against 59 cached ElevenLabs sentences (717 words): reduces median duration bias from -1.10 s
    to -0.14 s and word-start MAE from 0.56 s to 0.37 s compared with fixed 0.35 s/word.
    """
    if not ws:
        return words.Spoken(None, (), (), _n_samples=int(round(1.0 * words.RATE)))
    base_step = 60.0 / max(60, wpm)
    scale = base_step * 0.85
    starts: list[float] = []
    ends: list[float] = []
    t_cur = 0.0
    pos = 0
    last_idx = len(ws) - 1
    for idx, word in enumerate(ws):
        at = text.find(word, pos)
        if at == -1:
            at = pos
        end_at = at + len(word)
        pos = end_at
        after = text[end_at:end_at + 2]
        weight = max(0.45, 0.35 + 0.13 * len(word))
        pause = 0.0
        if idx < last_idx:
            if any(ch in after for ch in ".?!"):
                pause = 0.35
            elif any(ch in after for ch in ",;:—–"):
                pause = 0.18
        starts.append(t_cur)
        t_cur += scale * weight
        ends.append(t_cur)
        t_cur += pause
    dur = max(1.0, t_cur)
    return words.Spoken(None, tuple(starts), tuple(ends), _n_samples=int(round(dur * words.RATE)))


def _estimate_spoken(
    ch: story.Chapter,
    *,
    voice: words.VoiceConfig | None = None,
    speaker: Speaker | None = None,
) -> list[words.Spoken]:
    """Word timings for validating a candidate chapter without paying an external voice.

    Reuses already-cached speech from `.cache/voice/` or `elevenlabs_cache/` at zero API cost when
    `speaker` is provided, and estimates uncached sentences from the voice's measured WPM, word
    lengths, and punctuation pauses.
    """
    eff_voice = voice if voice is not None else (speaker.voice if speaker is not None else words.LOCAL)
    pairs = speaker.pairs(ch) if speaker is not None else [(s.text, None) for s in ch.sentences]
    out: list[words.Spoken] = []
    for s, (text, ctx) in zip(ch.sentences, pairs):
        if speaker is not None:
            hit = speaker.cached(text, ctx)
            if hit is not None:
                out.append(hit)
                continue
        out.append(_estimate_sentence(s.text, s.words, eff_voice.wpm))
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
        prev_spoken_l = _estimate_spoken(prev_ch, voice=film.voice, speaker=film.speaker)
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
    staged_out: list[lint.Seen] | None = None,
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
            pairs = film.speaker.pairs(ch)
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
            spoken = _estimate_spoken(ch, voice=film.voice, speaker=film.speaker)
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
        if staged_out is not None:
            staged_out.append(
                lint.Seen(cand_plan, ch, tl, dict(stage_drawings), 0.0, list(spoken), film.voice, text_min=film.text_min)
            )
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
        film.chapter_frame_build[n] = {
            "cached": not rendered_ranges,
            "mode": "pieces",
            "rendered_ranges": [(int(lo), int(hi)) for lo, hi in rendered_ranges],
            "piece_keys": list(piece_keys),
        }
        return film.f.commit_frames_pieces(k_pic, _meta(piece_keys))

    work = film.f.begin_frames(k_pic)
    try:
        frame_info.clear()
        frame_info.update({
            "cached": False,
            "frame_ranges": [[0, frames.frame_count(tl)]],
            "reason": pic_reason,
        })
        film.chapter_frame_build[n] = {
            "cached": False,
            "mode": "whole",
            "rendered_ranges": [(0, frames.frame_count(tl))],
            "piece_keys": [],
        }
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
    pairs = film.speaker.pairs(ch)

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
            film.chapter_frame_build[n] = {
                "cached": True,
                "mode": "chapter_cache",
                "rendered_ranges": [],
                "piece_keys": list(meta.get("pieces", ())) if isinstance(meta.get("pieces"), list) else [],
            }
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
            is_placeholder = not ch.sentences and bool(ch.cards)

            def _run_stage() -> stage.Timeline:
                if is_placeholder:
                    return _placeholder_card_timeline(ch.cards[0][1], look, film.text_min)
                return _stage_call(
                    ch,
                    plan,
                    drawings,
                    spoken,
                    look,
                    film.every if (film.every and plan.screens) else (),
                    film.text_min,
                    allow_shortfall=True,
                )

            if record_steps:
                t_stage_run = film.start_step(
                    f"ch{n} stage",
                    lambda: asyncio.to_thread(_run_stage),
                    [t_speak, t_cast],
                    meta={"cached": False, "reason": pic_reason},
                )
                tl = await t_stage_run
            else:
                tl = await asyncio.to_thread(_run_stage)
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


@dataclasses.dataclass(frozen=True)
class _RefusedDrafts:
    """All refused attempts collected for chapter `n` when every writer ran out."""
    chapter: int
    candidates: tuple[tuple[str, tuple[story.Refusal, ...]], ...]
    last_refusal: story.Refusal


class _AllAttemptsRefused(Exception):
    """Internal signal from `make`'s chapter writer that all writers were refused."""

    def __init__(self, drafts: _RefusedDrafts) -> None:
        super().__init__(str(drafts.last_refusal))
        self.drafts = drafts


def _fit_card_line(raw: str, font_px: int) -> str:
    """Clean one card line and fit it inside `figure.CARD_WIDTH` at `font_px`."""
    cleaned = " ".join(raw.split()).strip()
    if not cleaned:
        return ""
    if gone := figure.missing(cleaned, "Geist"):
        drop = set(gone)
        cleaned = " ".join("".join(ch for ch in cleaned if ch not in drop).split()).strip()
    if not cleaned:
        return ""
    if screens.advance(cleaned, font_px) <= figure.CARD_WIDTH:
        return cleaned
    words_list = cleaned.split()
    while len(words_list) > 1:
        words_list.pop()
        cand = " ".join(words_list).rstrip(".,;:") + "..."
        if screens.advance(cand, font_px) <= figure.CARD_WIDTH:
            return cand
    trimmed = cleaned
    while len(trimmed) > 4 and screens.advance(trimmed + "...", font_px) > figure.CARD_WIDTH:
        trimmed = trimmed[:-1]
    return trimmed.rstrip() + "..."


def _placeholder_card_text(head_point: str, n: int) -> str:
    """Format the two-line missing-chapter card: 'Chapter N couldn't be drawn' above the chapter's head line."""
    top = f"Chapter {n} couldn't be drawn"
    head_line = _fit_card_line(head_point, pic_figure.CARD_SUB_FONT)
    return f"{top}\n{head_line}" if head_line else top


def _placeholder_card_timeline(card_text: str, look: cast.Look, text_min: int) -> pic_figure.Timeline:
    """Plain title card timeline holding `card_text` for ~3 seconds (aligned to AAC packets)."""
    overlay = pic_figure.Overlay(
        kind="card",
        what=card_text,
        t0=0.0,
        fade_in=0.0,
        t1=math.inf,
        fade_out=stage.EXIT,
    )
    return pic_figure.Timeline(
        seconds=PLACEHOLDER_CARD_SECONDS,
        sentences=(),
        keys=(),
        look=look,
        tracks=(),
        text_min=text_min,
        overlays=(overlay,),
    )


def _refusal_records_for(text: str, refusals: Sequence[story.Refusal]) -> tuple[folder.RefusalRecord, ...]:
    """Convert `story.Refusal` items into persisted `folder.RefusalRecord`s with 1-based sentence numbers."""
    blocks = writers.parse_sentence_blocks(text) if text.strip() else []
    out: list[folder.RefusalRecord] = []
    for item in refusals:
        sent = writers._sentence_for_line(blocks, item.line) if blocks and item.line > 0 else None
        out.append(
            folder.RefusalRecord(
                id=item.id,
                line=item.line,
                sentence=sent,
                reason=" ".join(item.reason.split()),
            )
        )
    return tuple(out)


def _read_chapter_attempts_from_disk(root: Path, chapter_n: int) -> list[tuple[str, tuple[story.Refusal, ...]]]:
    """Fallback reader of chapter `chapter_n` attempts from `<film>/attempts.jsonl`."""
    path = root / "attempts.jsonl"
    if not path.is_file():
        return []
    out: list[tuple[str, tuple[story.Refusal, ...]]] = []
    try:
        raw_lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for raw_ln in raw_lines:
        if not raw_ln.strip():
            continue
        try:
            rec: object = json.loads(raw_ln)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        if rec.get("for") != "chapter" or rec.get("chapter") != chapter_n:
            continue
        txt: object = rec.get("text")
        raw_refs: object = rec.get("refusals")
        if not isinstance(txt, str) or not txt.strip():
            continue
        refs: list[story.Refusal] = []
        if isinstance(raw_refs, list):
            for r_item in raw_refs:
                if not isinstance(r_item, dict):
                    continue
                r_id: object = r_item.get("id")
                r_line: object = r_item.get("line")
                r_reason: object = r_item.get("reason")
                if (
                    isinstance(r_id, str)
                    and isinstance(r_line, int)
                    and not isinstance(r_line, bool)
                    and isinstance(r_reason, str)
                ):
                    refs.append(story.Refusal(r_line, r_reason, r_id))
        out.append((txt, tuple(refs)))
    return out


async def _build_refused_chapter(
    film: Film,
    n: int,
    drafts: _RefusedDrafts,
) -> tuple[story.Chapter, folder.ChapterRef]:
    """Build chapter `n` from its best refused attempt (fewest refusals among stageable candidates
    with `allow_shortfall=True`; on a tie the later attempt wins), or a 3-second missing-chapter
    card ('Chapter N couldn't be drawn' above the chapter's head line) when no attempt can be staged."""
    assert film.plan is not None and film.look is not None
    plan, look = film.plan, film.look
    raw_cands = list(drafts.candidates)
    if not any(txt.strip() for txt, _ in raw_cands):
        raw_cands.extend(_read_chapter_attempts_from_disk(film.f.root, n))

    # Deduplicate by candidate text, keeping the fewest-refusals (and latest on tie) record for each
    # text, then sort by fewest refusals with the later attempt winning ties.
    by_text: dict[str, tuple[int, tuple[story.Refusal, ...]]] = {}
    for idx, (cand_text, cand_refs) in enumerate(raw_cands):
        if not cand_text.strip():
            continue
        items = cand_refs if cand_refs else drafts.last_refusal.items
        prev = by_text.get(cand_text)
        if prev is None or len(items) <= len(prev[1]):
            by_text[cand_text] = (idx, items)
    ordered = sorted(
        ((txt, refs, idx) for txt, (idx, refs) in by_text.items()),
        key=lambda item: (len(item[1]), -item[2]),
    )

    stage_fail_reason: str | None = None
    for cand_text, cand_refs, _ in ordered:
        try:
            cand_ch = story.parse_chapter(
                cand_text, plan, n, idle=False, on_disk=True, text_min=film.text_min, lenient=True,
            )
        except story.Refusal as err:
            if stage_fail_reason is None:
                stage_fail_reason = _first(err)
            continue
        ids = sorted(story.named(cand_ch) & set(plan.cast))
        try:
            got = await film.cast_of(ids)
        except Exception as exc:
            if stage_fail_reason is None:
                stage_fail_reason = _first(exc)
            continue
        drawings = {i: d for i, (_, d) in got.items()}
        if not film.voice.is_local:
            try:
                est_spoken = _estimate_spoken(cand_ch, voice=film.voice, speaker=film.speaker)
                await asyncio.to_thread(
                    _stage_call,
                    cand_ch, plan, dict(drawings), est_spoken, look, (), film.text_min,
                    allow_shortfall=True,
                )
            except Exception as exc:
                if stage_fail_reason is None:
                    stage_fail_reason = _first(exc)
                continue
        pairs = film.speaker.pairs(cand_ch)
        try:
            spoken = list(await asyncio.gather(*(film.say(n, t, p) for t, p in pairs)))
            await asyncio.to_thread(
                _stage_call,
                cand_ch, plan, dict(drawings), spoken, look, (), film.text_min,
                allow_shortfall=True,
            )
        except Exception as exc:
            if stage_fail_reason is None:
                stage_fail_reason = _first(exc)
            continue
        t_speak: asyncio.Task[list[words.Spoken]] = asyncio.create_task(_resolved(spoken))
        await t_speak
        t_cast: asyncio.Task[dict[str, tuple[str, cast.Drawing]]] = asyncio.create_task(_resolved(got))
        await t_cast
        film.chapter_ready[n] = (got, spoken, t_speak, t_cast)
        sizes = film.window_sizes if film.window_sizes is not None else window_sizes(plan, _every({n: (cand_ch, cand_text)}))
        ref = await _produce_chapter(film, n, cand_ch, got, spoken, t_speak, t_cast, sizes)
        film.f.write(f"ch{n}.txt", cand_text)
        film.refused_chapters[n] = folder.RefusedChapter(
            chapter=n,
            kind="refused_attempt",
            card=None,
            refusals=_refusal_records_for(cand_text, cand_refs),
        )
        with film.f.publish_lock():
            folder.write_refused(film.f.root, film.refused_chapters)
        return cand_ch, ref

    # No attempt could be parsed and staged: replace with a ~3-second missing-chapter card.
    head_point = plan.heads[n - 1].point if 1 <= n <= len(plan.heads) else ""
    card_text = _placeholder_card_text(head_point, n)
    card_ch = story.Chapter(n=n, beats=(), sentences=(), cards=((0, card_text),))
    card_txt = "".join(f"T {ln}\n" for ln in card_text.splitlines())
    if ordered:
        best_text, best_refs, _ = ordered[0]
    else:
        best_text, best_refs = drafts.last_refusal.text, drafts.last_refusal.items
    if not best_refs and stage_fail_reason is not None:
        best_refs = (story.Refusal(0, stage_fail_reason, "no_form"),)
    t_empty_sp: asyncio.Task[list[words.Spoken]] = asyncio.create_task(_resolved([]))
    await t_empty_sp
    t_empty_ca: asyncio.Task[dict[str, tuple[str, cast.Drawing]]] = asyncio.create_task(_resolved({}))
    await t_empty_ca
    film.chapter_ready[n] = ({}, [], t_empty_sp, t_empty_ca)
    ref_card = await _produce_chapter(film, n, card_ch, {}, [], t_empty_sp, t_empty_ca, {})
    film.f.write(f"ch{n}.txt", card_txt)
    film.refused_chapters[n] = folder.RefusedChapter(
        chapter=n,
        kind="placeholder_card",
        card=card_text,
        refusals=_refusal_records_for(best_text, best_refs),
    )
    with film.f.publish_lock():
        folder.write_refused(film.f.root, film.refused_chapters)
    return card_ch, ref_card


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
    try:
        ch, text = await t_write
    except _AllAttemptsRefused as fallback:
        return await _build_refused_chapter(film, n, fallback.drafts)
    assert film.plan is not None
    if len(film.plan.heads) == 1 and (left := story.trimmed(film.plan, [story.named(ch)], text_min=film.text_min)) is not film.plan:
        # a member the one chapter told its story without is left out of the plan, not written in (writers.kept)
        log({"what": "cast", "left out": story.left_out(film.plan, left)})
        film.plan = left
        film.f.write("plan.txt", story.plan_text(left))
    plan = film.plan
    ch = await check_facts(plan, ch)
    ids = sorted(story.named(ch) & set(plan.cast))
    pairs = film.speaker.pairs(ch)

    def speak_meta() -> dict[str, object]:
        indices = sorted(
            idx for idx, (t, p) in enumerate(pairs)
            if (t if film.voice.is_local and p is None else (t, p)) in film.newly_spoken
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


async def _resolved[T](value: T) -> T:
    """Return `value` in a typed `asyncio.Task[T]` without introducing `Future[Any]`."""
    return value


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
        case MoveInDiagram(diagram=diagram, part=part, to=to, peers=peers):
            match to:
                case Home():
                    fig_dest = "home"
                case str():
                    fig_dest = to
                case _ as never:
                    assert_never(never)
            rest = "".join(f", {p} -> {'home' if dest == Home() else dest}" for p, dest in peers)
            return f"{diagram}.move {part} -> {fig_dest}{rest}"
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
            futs = [ex.submit(self.film.speaker.speak, t, p) for t, p in self.film.speaker.pairs(ch)]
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


def _draw_cast_from_disk(film: Film) -> None:
    """Start compiling every cast member's drawing from `cast/<id>.txt` not already started on `film`."""
    assert film.plan is not None
    cur_plan = film.plan
    for m in cur_plan.cast.values():
        if (m, cur_plan.look) not in film.drawings:
            drawn = film.f / f"cast/{m.id}.txt"
            film.draw(m, cur_plan, drawn.read_text() if drawn.exists() else None)


async def _load_chapters_into_film(film: Film) -> list[tuple[story.Chapter, folder.ChapterRef]]:
    """Load plan (if unset), cast drawings, chapters, speech, and chapter entries into `film` from disk.

    Shared by `redo` and `qc --rounds N` so both load an existing film folder into `Film` the same way
    before running `_qc_loop_chapter` and `finish`.
    """
    if film.plan is None:
        film.plan = film.f.plan(text_min=film.text_min)
    plan = film.plan
    if film.look is None:
        film.look = cast.look(plan)
    _draw_cast_from_disk(film)
    all_chapters = from_disk(film.f, text_min=film.text_min)[1]
    film.every = _every(all_chapters)  # then every chapter laid out for the whole film, as render does
    film.window_sizes = window_sizes(plan, film.every)

    def kept(k: int) -> Callable[[], tuple[story.Chapter, str]]:
        pair_k = all_chapters[k]
        return lambda: pair_k

    return list(
        await asyncio.gather(*(chapter(film, k, kept(k), fresh=False) for k in range(1, len(plan.heads) + 1)))
    )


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
    warm(voice_)
    with frames.pin_tools():
        film = Film(root, voice_, command="redo", text_min=floor)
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
            film.close()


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


def _append_polish_log(f: Folder, record: dict[str, object]) -> None:
    """Append one JSON line for a scoped redo or QC round to `<film folder>/polish.jsonl`."""
    line = json.dumps(record) + "\n"
    with _POLISH_LOCK:
        with open(f / "polish.jsonl", "a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()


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
            owned.close()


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
    refused_map = folder.read_refused(f.root)

    def _parse_disk_chapter(ch_n: int) -> tuple[story.Chapter, str]:
        rc = refused_map.get(ch_n)
        if rc is not None and rc.kind == "placeholder_card":
            raw_txt = read(f"ch{ch_n}.txt")
            nonempty = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
            if nonempty and all(ln.startswith("T ") for ln in nonempty):
                card_lines = [ln[2:].strip() for ln in nonempty if ln[2:].strip()]
                card_lbl = "\n".join(card_lines) or (
                    rc.card if rc.card is not None and rc.card else f"Chapter {ch_n} couldn't be drawn"
                )
                return story.Chapter(n=ch_n, beats=(), sentences=(), cards=((0, card_lbl),)), raw_txt
        is_refused = rc is not None
        return parsed(
            f"ch{ch_n}.txt",
            lambda t, ch_n=ch_n, is_refused=is_refused: story.parse_chapter(
                t, plan, ch_n, asked, on_disk=True, text_min=floor, lenient=is_refused,
            ),
        )

    chapters = {
        n: _parse_disk_chapter(n)
        for n in ([only] if only is not None else range(1, len(plan.heads) + 1))
    }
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
        spoken = {n: [submit(t, p) for t, p in speaker.pairs(ch)] for n, (ch, _) in chapters.items()}
        if not speaker.voice.is_local:
            for done in as_completed([s for futs in spoken.values() for s in futs]):
                done.result()
        if voices:
            out_v: list[tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]]] = []
            for n, (ch, _) in chapters.items():
                used = sorted(story.named(ch) & set(plan.cast))
                d = {i: screens.drawing(plan.screens[i]) if i in plan.screens else f.drawing(drawn[i], plan.cast[i]) for i in used}
                said = [s.result() for s in spoken[n]]
                if not ch.sentences and ch.cards:
                    tl: stage.Timeline = _placeholder_card_timeline(ch.cards[0][1], look, floor)
                else:
                    try:
                        tl = _stage_call(ch, plan, d, said, look, every if (every and plan.screens) else (), floor, allow_shortfall=True)
                    except story.Refusal as r:
                        raise refused(f"{f / f'ch{n}.txt'} {r}") from None
                out_v.append((ch, tl, d, said))
            return out_v
        out: list[tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing]]] = []
        for n, (ch, _) in chapters.items():
            used = sorted(story.named(ch) & set(plan.cast))
            d = {i: screens.drawing(plan.screens[i]) if i in plan.screens else f.drawing(drawn[i], plan.cast[i]) for i in used}
            said = [s.result() for s in spoken[n]]
            if not ch.sentences and ch.cards:
                tl_plain: stage.Timeline = _placeholder_card_timeline(ch.cards[0][1], look, floor)
            else:
                try:
                    tl_plain = _stage_call(ch, plan, d, said, look, every if (every and plan.screens) else (), floor, allow_shortfall=True)
                except story.Refusal as r:
                    raise refused(f"{f / f'ch{n}.txt'} {r}") from None
            out.append((ch, tl_plain, d))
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
            film.close()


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
        for idx, (text, prev) in enumerate(speaker.pairs(ch)):
            sp = speaker.cached(text, prev)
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
        tl: stage.Timeline = (
            _placeholder_card_timeline(ch.cards[0][1], look, floor)
            if (not ch.sentences and ch.cards)
            else _stage_call(
                ch, plan, stage_drawings, said, look, every if (every and plan.screens) else (), floor,
                allow_shortfall=True,
            )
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
    r.add_argument("--chapter", type=int)
    scope_grp = r.add_mutually_exclusive_group()
    scope_grp.add_argument("--sentence", help="revise only sentences K or K-L of --chapter (1-based)")
    scope_grp.add_argument("--film-sentence", help="revise only film-wide sentences K or K-L (1-based; no --chapter needed)")
    r.add_argument("--words-only", action="store_true",
                   help="the note is about the narration alone; the directions stay as they are")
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
            if a.rounds != 0:
                await asyncio.to_thread(qc, a.film, a.chapter, a.listen, a.rounds)
            else:
                await asyncio.to_thread(qc, a.film, a.chapter, a.listen)
        else:
            if not a.qc and a.qc_rounds > 0:
                raise SystemExit("film: --no-qc cannot be combined with --qc-rounds")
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
