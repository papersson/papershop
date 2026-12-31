"""Film session state (Speaker, Film, Reading), drawing pipeline, and folder/option helpers."""
from __future__ import annotations

import asyncio
import atexit
import contextlib
import contextvars
import dataclasses
import inspect
import json
import math
import os
import re
import sys
import threading
import time
from collections.abc import Awaitable, Callable, Generator, Iterable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import NoReturn, TypedDict, override

from .. import basis, cast, folder, screens, story, taste, words, writers
from ..direction import Direction
from ..folder import Folder
from ..pictures import frames, stage


_EXPLICIT_BASIS: contextvars.ContextVar[Path | None] = contextvars.ContextVar("_EXPLICIT_BASIS", default=None)


@contextlib.contextmanager
def with_basis(basis_dir: Path | None) -> Generator[None]:
    """Scope an explicit CLI `--basis DIR` for downstream `from_disk`, `Speaker`, and `Film` calls."""
    token = _EXPLICIT_BASIS.set(basis_dir)
    try:
        yield
    finally:
        _EXPLICIT_BASIS.reset(token)


class _BasisFolder(Folder):
    """Folder whose `plan()` overlays basis `cast/*.svg` figures underneath local `cast/*.svg`."""

    def __init__(self, root: Path, resolved_basis: basis.ResolvedBasis) -> None:
        super().__init__(root)
        self._resolved_basis = resolved_basis

    @override
    def plan(self, *, text_min: int | None = None) -> story.Plan:
        text = (self.root / "plan.txt").read_text()
        merged = {stem: svg for stem, (svg, _) in basis.effective_cast_figures(self.root, self._resolved_basis).items()}
        return story.parse_plan(
            text,
            sum(line.startswith("H ") for line in text.splitlines()),
            merged,
            text_min=text_min,
            on_disk=True,
        )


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
    stop: words.StopSignal
    publish_local: Callable[[Path, Path], None]
    on_miss: Callable[[], object] | None
    use_index: bool

class Speaker:
    """One speaking adapter per film: engine, caches, previous_text, lazy key, paid count, and drain on error."""

    def __init__(
        self,
        f: Folder,
        voice: words.VoiceConfig = words.LOCAL,
        keep_speech: bool = False,
        *,
        resolved_basis: basis.ResolvedBasis | None = None,
    ) -> None:
        self.f, self.voice, self.paid, self.keep_speech = f, voice, 0, keep_speech
        self.basis: basis.ResolvedBasis | None = (
            resolved_basis
            if resolved_basis is not None
            else basis.load_for_film(f.root, _EXPLICIT_BASIS.get(), refresh_snapshot=False)
        )
        self._lock = threading.Lock()
        self._key_lock = threading.Lock()
        self._idle = threading.Condition(self._lock)
        self._active = 0
        self._error: Exception | None = None
        self._key_box: list[str | None] = []
        self._drain_deadline: float | None = None
        self._basis_pron_entries: dict[words.Occurrence, str] = {}
        self._basis_pron_cache: Path | None = None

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

    def _publish_local(self, staged: Path, destination: Path) -> None:
        # Film.close sets _error under this same lock. Keep compression, staging
        # and file flush outside it. Only the atomic rename can precede a stop.
        with self._lock:
            if self._error is not None:
                raise self._error
            os.replace(staged, destination)

    def pairs(self, ch: story.Chapter) -> list[tuple[str, SpeechContext]]:
        if not self.voice.is_local:
            return [(s.text, ch.sentences[i - 1].text if i else None) for i, s in enumerate(ch.sentences)]
        if self.basis is not None:
            ch_eff = self.basis.pronunciations.resolve_for_chapter(ch)
            corrected = {(k.chapter, k.sentence, k.text) for k in ch_eff}
            needs_overlay = (
                not self.basis.basis_pronunciations.is_empty()
                or bool(self.basis.pronunciations.word_readings)
            )
            if ch_eff and needs_overlay:
                with self._lock:
                    merged = {**self._basis_pron_entries, **ch_eff}
                    if merged != self._basis_pron_entries or self._basis_pron_cache is None:
                        self._basis_pron_entries = merged
                        env_dir = self.f.cache / "basis_pronunciations"
                        folder.put(env_dir / words.PRONUNCIATIONS, words.format_pronunciations(merged))
                        self._basis_pron_cache = env_dir / words.LOCAL_CACHE
        else:
            corrected = {(k.chapter, k.sentence, k.text) for k in words.read_pronunciations(self.f.root)}
        return [(s.text, (ch.n, i) if (ch.n, i, s.text) in corrected else None)
                for i, s in enumerate(ch.sentences, 1)]

    def _effective_local_cache(self, context: SpeechContext) -> Path | None:
        if not isinstance(context, tuple) or self.keep_speech or (self.f.root / words.LOCAL_CACHE).is_dir():
            return None
        with self._lock:
            return self._basis_pron_cache

    def cached(self, text: str, context: SpeechContext) -> words.Spoken | None:
        local_cache = self._effective_local_cache(context) if self.voice.is_local else None
        return words.load_cached_speech(
            text, story.split_words(text), self.f.cache / "voice", voice=self.voice,
            previous_text=context if isinstance(context, str) else None,
            local_cache=local_cache,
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
            if _accepts_kw(words.speak, "stop"):
                options["stop"] = self._fail
            if _accepts_kw(words.speak, "publish_local"):
                options["publish_local"] = self._publish_local
            if isinstance(context, tuple):
                options["position"] = context
            if self.keep_speech:
                options.update(local_cache=self.f.root / words.LOCAL_CACHE, keep_speech=True)
            elif (basis_cache := self._effective_local_cache(context)) is not None and _accepts_kw(words.speak, "local_cache"):
                options["local_cache"] = basis_cache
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

class _Stopped(words.VoiceError):
    """The owner closed admission while a local worker was waiting."""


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
        *,
        fps: int = stage.FPS,
        basis_dir: Path | None = None,
    ) -> None:
        explicit = basis_dir if basis_dir is not None else _EXPLICIT_BASIS.get()
        self.basis: basis.ResolvedBasis | None = basis.load_for_film(
            root, explicit, refresh_snapshot=True,
        )
        if self.basis is not None and self.basis.warning is not None:
            log(f"film: warning: {self.basis.warning}")
        if f is not None:
            self.f = f
        elif self.basis is not None and self.basis.cast_figures:
            self.f = _BasisFolder(root, self.basis)
        else:
            self.f = Folder(root)
        self.steps: dict[str, tuple[float, float, list[str], bool]] = {}
        self.drawings: dict[tuple[story.Member, str], asyncio.Task[tuple[str, cast.Drawing]]] = {}
        self._basis_drawings: set[str] = set()
        self._step_names: dict[object, str] = {}
        self.command: folder.Command | None = command
        self.text_min: int = text_min
        self.fps: int = fps
        self.speaker, self.voice = Speaker(self.f, voice, keep_speech=keep_speech, resolved_basis=self.basis), voice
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
        self._sequence = 0
        self._closed = False
        self._busy: set[asyncio.Task[object]] = set()
        self._readers: dict[asyncio.Future[words.Spoken], list[asyncio.Future[words.Spoken]]] = {}
        self._render_failed = False
        self.fail_fast = False
        voice_workers = words.WORKERS if voice.is_local else words.ELEVEN_CONCURRENCY
        self.voices = [asyncio.ensure_future(self._voice()) for _ in range(voice_workers)]

    def close(self) -> None:
        """End admission. Only a local call already in flight may finish normally."""
        if self._closed:
            return
        self._closed = True
        if self.voice.is_local:
            self.speaker._fail(_Stopped("film stopped"))
        for future in self.said.values():
            if not future.done():
                future.cancel()
            elif not future.cancelled() and (error := future.exception()) is not None:
                # A streamed line may be discarded, or all its readers may leave.
                if all(reader.cancelled() for reader in self._readers.get(future, ())):
                    log(f"unused speech failed: {error}")
        for task in self.voices:
            if not self.voice.is_local or task not in self._busy:
                task.cancel()
        if not self.voice.is_local:
            self.speaker.drain()
        writers.drain_records()

    async def aclose(self) -> None:
        """Join this film's workers without shutting down the loop's shared executor."""
        self.close()
        if self._busy and self.voice.is_local:
            _, stalled = await asyncio.wait(self.voices, timeout=DRAIN_TIMEOUT)
            if stalled:
                log(f"film: {len(stalled)} local voice worker(s) still running after {DRAIN_TIMEOUT:g} s")
                for task in stalled:
                    task.cancel()
        results = await asyncio.gather(*self.voices, return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException) and not isinstance(result, asyncio.CancelledError):
                raise result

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

    def _enqueue(self, n: int, text: str, context: SpeechContext = None) -> asyncio.Future[words.Spoken]:
        if self._closed:
            raise RuntimeError("film voice session is closed")
        key: SpeechKey = text if self.voice.is_local and context is None else (text, context)
        if key not in self.said or self.said[key].cancelled():
            self.said[key] = asyncio.get_running_loop().create_future()
            self._sequence += 1
            self.sentences.put_nowait((n, self._sequence, key, text, context, self.said[key]))
        return self.said[key]

    def say(self, n: int, text: str, context: SpeechContext = None) -> asyncio.Future[words.Spoken]:
        """Each reader can cancel its wait independently of the shared take."""
        take = self._enqueue(n, text, context)
        reader = asyncio.shield(take)
        if not take.done() or take.exception() is not None:
            self._readers.setdefault(take, []).append(reader)
        return reader

    def line(self, n: int, line: str) -> None:
        """A line of chapter n as it is written: a local sentence goes to the voice at once. A paid ElevenLabs
        voice waits until the chapter parses, so refused drafts are never paid for and previous_text matches render."""
        if not self._closed and self.voice.is_local and line.startswith("S "):
            text = story.unmarked(line[2:].strip())
            # Drafts can restart. Wait for pairs() to supply the sentence number
            # when this line could have a position-specific reading.
            if self.basis is not None:
                has_match = (
                    any(w in text for w, _ in self.basis.pronunciations.word_readings)
                    or any(k.chapter == n and k.text == text for k, _ in self.basis.pronunciations.occurrence_readings)
                )
            else:
                has_match = any(k.chapter == n and k.text == text for k in words.read_pronunciations(self.f.root))
            if not has_match:
                self._enqueue(n, text)

    async def _voice(self) -> None:
        worker = asyncio.current_task()
        assert worker is not None
        while not self._closed and not self._render_failed:
            _, _, key, text, prev, done = await self.sentences.get()
            readers = self._readers.get(done)
            if readers is not None and all(reader.cancelled() for reader in readers):
                done.cancel()
                continue
            missed = False

            def mark_miss() -> None:
                nonlocal missed
                if self._closed or self._render_failed:
                    raise _Stopped("film stopped before synthesis")
                missed = True

            self._busy.add(worker)
            try:
                res = await asyncio.to_thread(self.speaker.speak, text, prev, mark_miss)
                if missed:
                    self.newly_spoken.add(key)
                if not done.cancelled():
                    done.set_result(res)
                self._readers.pop(done, None)
            except (asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit):
                done.cancel()
                raise
            except BaseException as e:
                # A fixed render has no replacement draft. A writer can still
                # repair a discarded line without losing unrelated speech.
                if self.fail_fast:
                    self._render_failed = True
                if not done.cancelled():
                    done.set_exception(e)
                elif not isinstance(e, _Stopped):
                    log(f"voice work failed during shutdown: {e}")
            finally:
                self._busy.remove(worker)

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
                effective_drawn = basis.effective_cast_drawing(self.f.root, member.id, self.basis)
                if effective_drawn is not None:
                    btext, origin = effective_drawn
                    if origin != "local":
                        self._basis_drawings.add(member.id)
                    k = self.f.drawing_key(btext, member)
                    work = asyncio.to_thread(lambda btext=btext: (btext, self.f.drawing(btext, member)))
                    meta = lambda k=k, origin=origin: (
                        {"cached": False, "reason": f"{origin} drawing changed"}
                        if k in self.f.compiled_drawings
                        else {"cached": True, "reason": f"{origin} cached"}
                    )
                else:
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
                if (
                    self.basis is not None
                    and not (self.f / f"cast/{member.id}.txt").is_file()
                    and member.id in self.basis.drawing_map()
                ):
                    self._basis_drawings.add(member.id)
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
            # Leave basis-provided drawings in the basis / .basis_snapshot rather than copying into local cast/.
            if i not in self._basis_drawings:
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
        effective_drawn = basis.effective_cast_drawing(film.f.root, cid, film.basis)
        if effective_drawn is not None:
            try:
                d_mem = _drawing_in_memory(film.f, effective_drawn[0], m)
                out[cid] = d_mem
            except (OSError, story.Refusal):
                continue
    return out

def _accepts_kw(fn: Callable[..., object], name: str) -> bool:
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False

VALIDATE_WAIT = 180.0  # s: overall wall-clock deadline for one candidate validation (drawings, speech, staging, lint)

QC_REWRITE_DEADLINE = 150.0  # s: one overall deadline for a QC rewrite round (one writer + up to three repairs)

QC_REWRITE_REPAIRS = 3  # repair turns after the first answer for a QC rewrite round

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

def folder_fps(root: Path) -> int:
    try:
        return stage.read_fps(root)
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

async def _resolved[T](value: T) -> T:
    """Return `value` in a typed `asyncio.Task[T]` without introducing `Future[Any]`."""
    return value

KINDS = {"line": "a line the chapter draws along its length", "text": "a text the chapter writes",
         "place": "a place a part is moved to", "part": "a part the chapter shows"}

type FindingKey = tuple[str] | tuple[str, tuple[int, tuple[tuple[str, ...], int]] | int, str]

FILM_WIDE = ("length", "rate", "rests")  # checked.film's findings about the whole film, put on some sentence

def stop(root: Path, what: str, files: Sequence[str]) -> SystemExit:
    """A note redo cannot meet: one plain line, what it needed and what to do by hand. Nothing was written."""
    return SystemExit(f"redo: {what}; nothing was changed. To do it by hand, edit "
                      f"{' and '.join(str(root / f) for f in files)}, then run: film render {root}")

def _draw_cast_from_disk(film: Film) -> None:
    """Start compiling every cast member's drawing from local or basis `cast/<id>.txt` not already started."""
    assert film.plan is not None
    cur_plan = film.plan
    for m in cur_plan.cast.values():
        if (m, cur_plan.look) not in film.drawings:
            effective = basis.effective_cast_drawing(film.f.root, m.id, film.basis)
            film.draw(m, cur_plan, effective[0] if effective is not None else None)

def _append_polish_log(f: Folder, record: dict[str, object]) -> None:
    """Append one JSON line for a scoped redo or QC round to `<film folder>/polish.jsonl`."""
    line = json.dumps(record) + "\n"
    with _POLISH_LOCK:
        with open(f / "polish.jsonl", "a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()

def _first(e: BaseException) -> str:
    """An error as one short phrase: its first line."""
    return (str(e).strip().splitlines() or [type(e).__name__])[0][:160]

def from_disk(
    f: Folder,
    only: int | None = None,
    held: bool = False,
    compile_drawings: bool = True,
    text_min: int | None = None,
    strict_craft: bool = True,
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
            if (py := re.match(r"cast/([\w-]+)\.py: (.*)", r.reason, re.S)) and py[1] in scenes:
                raise at(f"cast/{py[1]}.py", scenes[py[1]], r.line, py[2]) from None  # the procedural scene's own line
            if name != "plan.txt" and (idle := re.fullmatch(r"no chapter uses ([^;\n]+)[^\n]*", r.reason)):
                # a member the plan declares and no chapter uses is the plan's line, not the chapter's; when the
                # chapter has faults of its own (a member renamed in the plan only), those are what is wrong
                first = idle[1].split(", ")[0]
                k = next((k for k, x in enumerate(plans, 1) if x[:1] in "CKWF" and x[2:].split(" ", 1)[0] == first), 0)
                raise at("plan.txt", "\n".join(plans), k, idle[0]) from None
            raise at(name, text, r.line, str(r).split(": ", 1)[1]) from None

    try:
        resolved_basis = basis.load_for_film(f.root, _EXPLICIT_BASIS.get(), refresh_snapshot=False)
    except basis.BasisError as exc:
        raise refused(str(exc)) from None
    if resolved_basis is not None and resolved_basis.warning is not None:
        log(f"film: warning: {resolved_basis.warning}")
    basis_drawings = resolved_basis.drawing_map() if resolved_basis is not None else {}
    basis_figures = resolved_basis.figure_map() if resolved_basis is not None else {}

    def read_cast_drawing(member_id: str) -> str:
        rel = f"cast/{member_id}.txt"
        if (f / rel).exists() or member_id not in basis_drawings:
            return read(rel)
        return basis_drawings[member_id]

    def parsed_cast_drawing(member_id: str, parse: Callable[[str], object]) -> str:
        rel = f"cast/{member_id}.txt"
        text = read_cast_drawing(member_id)
        try:
            parse(text)
            return text
        except story.Refusal as r:
            raise at(rel, text, r.line, str(r).split(": ", 1)[1]) from None

    local_figures = {p.stem: read(f"cast/{p.name}") for p in sorted((f / "cast").glob("*.svg"))}
    figures = {**basis_figures, **local_figures}  # local film cast/*.svg always wins over basis
    scenes = {p.stem: read(f"cast/{p.name}") for p in sorted((f / "cast").glob("*.py"))}
    plan, plan_text = parsed(
        "plan.txt",
        lambda t: story.parse_plan(
            t, sum(x.startswith("H ") for x in t.splitlines()), figures,
            scenes=scenes, text_min=floor, on_disk=True, strict_craft=strict_craft,
        ),
    )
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
        drawn = {i: parsed_cast_drawing(i, lambda t, i=i: f.drawing(t, plan.cast[i])) for i in sorted(used - set(plan.screens))}
    else:
        drawn = {i: read_cast_drawing(i) for i in sorted(used - set(plan.screens))}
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

def _leave(code: int) -> NoReturn:
    """Flush output, run exit hooks, and exit without waiting on stalled threads."""
    sys.stdout.flush()
    sys.stderr.flush()
    atexit._run_exitfuncs()
    os._exit(code)
