"""The writers: model calls through the `claude` CLI, one prompt in, one answer out, read as it comes.

A process is started before its prompt is known (spawn and login cost 1 to 2 s), so a few wait in a
pool for each model in use. A slow call gets a second attempt beside it, and an answer the parser
refuses gets one repair turn from the same writer, which still holds its first answer.
Measurements: ~/drafts/studio-rewrite/spikes/model-calls.md and contract.md.
"""
from __future__ import annotations

import atexit
import collections
import contextlib
import dataclasses
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from pathlib import Path
from typing import Literal, Protocol, TypedDict, overload

from . import cast, figure, story, taste

# Sonnet for plan and chapters: it ranked first of three for narration that sounds like a person
# (judge mean rank 2.1 against opus 3.4, haiku 5.0), and it is the one model that obeys thinking off.
MODEL = "sonnet"
LEAN = ["--system-prompt", "Reply with the requested text only.", "--tools", "", "--strict-mcp-config",
        "--disable-slash-commands", "--no-session-persistence", "--setting-sources", "",
        "--settings", '{"alwaysThinkingEnabled":false}']  # input 33,100 tokens to 610; no hooks or plugins
AHEAD = 3  # processes kept started per model: a plan, then its chapters, while more start (~200 MB each)
FIRST_TEXT, RATE = 8.0, 130  # sonnet thinks before it writes even told not to: first text 7-13 s, then 130 tokens/s
SLACK = 1.6  # a call this many times its expected length is stuck, not slow: start a second attempt
TRIES = 3  # deadlines a write may take in all: the second attempt starts after one, and may need a repair turn
SILENT = 60.0  # s without a line from a process is stuck: its first text comes in 7-13 s, then many a second
PROMPTS = Path(__file__).parent / "prompts"
_empty: str | None = None
_empty_lock = threading.Lock()


def _empty_dir() -> str:
    """An empty temporary directory for claude subprocesses, created lazily on first real use."""
    global _empty
    with _empty_lock:
        if _empty is None:
            _empty = tempfile.mkdtemp(prefix="writers-")  # nothing in the writer's directory to read
        return _empty


def start(model: str) -> subprocess.Popen[bytes]:
    """A lean claude process waiting on stdin for its prompt."""
    return subprocess.Popen(
        ["claude", "-p", "--model", model, "--input-format", "stream-json", "--output-format", "stream-json",
         "--verbose", "--include-partial-messages", *LEAN], cwd=_empty_dir(), env={**os.environ, "MAX_THINKING_TOKENS": "0"},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


_pool: dict[str, list[subprocess.Popen[bytes]]] = {}
_owned: list[subprocess.Popen[bytes]] = []  # every process started, the pool's and the ones taken, so the exit hook ends them all
_lock = threading.Lock()


@overload
def warm(model: str = MODEL, take: Literal[True] = ...) -> subprocess.Popen[bytes]: ...


@overload
def warm(model: str = MODEL, take: Literal[False] = False) -> None: ...


@overload
def warm(model: str = MODEL, take: bool = False) -> subprocess.Popen[bytes] | None: ...


def warm(model: str = MODEL, take: bool = False) -> subprocess.Popen[bytes] | None:
    """Keep AHEAD processes started for this model; with take, hand one over first."""
    with _lock:
        ready = _pool.setdefault(model, [])
        ready[:] = [p for p in ready if p.poll() is None]
        proc = ready.pop(0) if take and ready else start(model) if take else None
        ready.extend(start(model) for _ in range(AHEAD - len(ready)))
        _owned[:] = [p for p in _owned if p.poll() is None] + [p for p in [proc, *ready] if p is not None and p not in _owned]
    return proc


_pending_records_lock = threading.Lock()
_pending_records: set[threading.Event] = set()


def drain_records() -> None:
    """Wait for every in-flight attempt record write to finish."""
    while True:
        with _pending_records_lock:
            events = list(_pending_records)
        if not events:
            return
        for ev in events:
            ev.wait()


def _track_record(
    record: AttemptRecordFn,
    *,
    attempt: int,
    repair: bool,
    accepted: bool,
    taken: bool,
    refusals: tuple[story.Refusal, ...],
    text: str,
    tokens: int | None,
    seconds: float,
    done_event: threading.Event | None = None,
) -> None:
    ev = done_event
    if ev is None:
        ev = threading.Event()
        with _pending_records_lock:
            _pending_records.add(ev)
    try:
        record(
            attempt=attempt,
            repair=repair,
            accepted=accepted,
            taken=taken,
            refusals=refusals,
            text=text,
            tokens=tokens,
            seconds=seconds,
        )
    finally:
        ev.set()
        with _pending_records_lock:
            _pending_records.discard(ev)


@atexit.register
def _close() -> None:
    global _empty
    drain_records()
    for p in _owned:
        p.kill()
        p.wait()
    with _empty_lock:
        if _empty is not None:
            shutil.rmtree(_empty, ignore_errors=True)
            _empty = None


class Timing(TypedDict):
    first_text: float | None
    first_line: float | None
    done: float
    tokens: int | None


class AttemptRecordFn(Protocol):
    def __call__(
        self,
        *,
        attempt: int,
        repair: bool,
        accepted: bool,
        taken: bool,
        refusals: tuple[story.Refusal, ...],
        text: str,
        tokens: int | None,
        seconds: float,
    ) -> None: ...


class Writer:
    """One process, one conversation: a prompt, and perhaps one repair."""

    def __init__(self, model: str) -> None:
        self.proc: subprocess.Popen[bytes] = warm(model, take=True)
        self.lines: queue.Queue[bytes] = queue.Queue()
        stdout = self.proc.stdout
        if stdout is None:
            raise RuntimeError("claude subprocess has no stdout pipe")
        threading.Thread(target=lambda: [self.lines.put(x) for x in stdout] + [self.lines.put(b"")],
                         daemon=True).start()

    def say(self, text: str, on_line: Callable[[str], object] | None = None) -> tuple[str, Timing]:
        t0 = time.monotonic()
        first: float | None = None
        first_line: float | None = None
        parts: list[str] = []
        line = ""
        stdin = self.proc.stdin
        if stdin is None:
            raise RuntimeError("claude subprocess has no stdin pipe")
        stdin.write((json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n").encode())
        stdin.flush()
        while raw := self._next():
            if not raw.strip():
                continue
            m = json.loads(raw)
            if m["type"] == "stream_event" and m["event"].get("delta", {}).get("type") == "text_delta":
                if first is None:
                    first = time.monotonic() - t0
                parts.append(m["event"]["delta"]["text"])
                *done, line = (line + parts[-1]).split("\n")
                if first_line is None and done:
                    first_line = time.monotonic() - t0
                if on_line is not None:
                    for d in done:
                        on_line(d)
            elif m["type"] == "result":
                if m.get("is_error"):
                    raise RuntimeError(f"claude: {m.get('result')}")
                if line and on_line is not None:
                    on_line(line)
                usage = m.get("usage")
                raw_tokens = usage.get("output_tokens") if isinstance(usage, dict) else None
                tokens = raw_tokens if isinstance(raw_tokens, int) and not isinstance(raw_tokens, bool) else None
                timing: Timing = {
                    "first_text": first,
                    "first_line": first_line,
                    "done": time.monotonic() - t0,
                    "tokens": tokens,
                }
                return "".join(parts), timing
        raise RuntimeError(f"claude exited before answering (code {self.proc.wait()})")

    def _next(self) -> bytes:
        try:
            return self.lines.get(timeout=SILENT)
        except queue.Empty:
            raise RuntimeError(f"claude wrote nothing for {SILENT:.0f} s") from None

    def close(self) -> None:
        self.proc.kill()  # a used process has nothing more to say; its exit flush takes 0.7 s
        self.proc.wait()  # reaped, not left a zombie


class _TimingState(threading.local):
    value: Timing | None = None

    def set(self, timing: Timing | None) -> None:
        self.value = timing

    def take(self) -> Timing | None:
        timing = self.value
        self.value = None
        return timing


_last_timing = _TimingState()


def ask(prompt: str, model: str = MODEL, on_line: Callable[[str], object] | None = None) -> str:
    """One prompt, one answer; on_line gets each complete line as it is written."""
    w = Writer(model)
    try:
        text, timing = w.say(prompt, on_line)
        _last_timing.set(timing)
        return text
    finally:
        w.close()


def ask_timed(
    prompt: str,
    model: str = MODEL,
    on_line: Callable[[str], object] | None = None,
) -> tuple[str, Timing]:
    """Call `ask` and return `(text, timing)`, preserving `Writer.say` timing without changing `ask`'s return value."""
    _last_timing.set(None)
    t0 = time.monotonic()
    text = ask(prompt, model) if on_line is None else ask(prompt, model, on_line)
    timing = _last_timing.take()
    if timing is None:
        return text, {"first_text": None, "first_line": None, "done": time.monotonic() - t0, "tokens": None}
    return text, timing


class _ClockState(threading.local):
    hooks: tuple[Callable[[], None], Callable[[], None]] | None = None


_clock_hooks = _ClockState()


@contextlib.contextmanager
def pause_deadline() -> Generator[None]:
    """Pause the enclosing `write` model-only deadline clock while waiting on non-model work
    (such as drawings, speech, or staging inside a validation callback)."""
    hooks = _clock_hooks.hooks
    if hooks is None:
        yield
        return
    enter, leave = hooks
    enter()
    try:
        yield
    finally:
        leave()


_monotonic: Callable[[], float] = time.monotonic


def _cond_wait(cond: threading.Condition, timeout: float | None = None) -> bool:
    return cond.wait(timeout=timeout)


def _fault_beats(r: story.Refusal, text: str) -> dict[tuple[str, int], story.Refusal]:
    """Map (refusal_id, 1-based beat number) -> Refusal item for chapter refusals."""
    beat_of_line: dict[int, int] = {}
    cur_beat = 0
    for ln_no, raw in enumerate(text.splitlines(), 1):
        if raw.lstrip().startswith("B "):
            cur_beat += 1
        if cur_beat:
            beat_of_line[ln_no] = cur_beat
    out: dict[tuple[str, int], story.Refusal] = {}
    for item in r.items:
        if m := re.search(r"\bbeat (\d+)\b", item.reason):
            beat = int(m.group(1))
        elif item.line in beat_of_line:
            beat = beat_of_line[item.line]
        else:
            continue
        out.setdefault((item.id, beat), item)
    return out


def _repeat_summary(item: story.Refusal, beat: int) -> str:
    if m := re.search(r'beat (\d+)(?: \("[^"]*"\))? has (\d+) members on screen \(([^)]+)\)', item.reason):
        return f"beat {m[1]} still has {m[2]} members on screen ({m[3]})"
    first_clause = item.reason.split(".", 1)[0].strip()
    return f"beat {beat} still fails `{item.id}` ({first_clause})"


def _repeat_note(
    r1: story.Refusal,
    text1: str,
    r2: story.Refusal,
    text2: str,
) -> str:
    """When `r2` repeats a fault of `r1` with the same refusal id on the same beat, describe it."""
    prev = _fault_beats(r1, text1)
    curr = _fault_beats(r2, text2)
    for (rid, beat), item in curr.items():
        if (rid, beat) in prev:
            return _repeat_summary(item, beat)
    return ""


def write[T](
    prompt: str,
    check: Callable[[str], T],
    deadline: float,
    what: str,
    log: Callable[[dict[str, object]], object],
    on_line: Callable[[str], object] | None = None,
    model: str = MODEL,
    record: AttemptRecordFn | None = None,
    prev_fault: tuple[story.Refusal, str] | None = None,
    repair_check: Callable[[str, list[story.Refusal]], T] | None = None,
    hedge: bool = True,
    overall_deadline: float | None = None,
    max_repairs: int = 1,
    repair_instruction: str | None = None,
) -> tuple[T, str]:
    """check(text) -> result, or a story.Refusal. Returns (result, text). A second attempt starts if
    the first has not finished its current turn by `deadline` (unless `hedge=False`), and the first to
    finish well is taken. Each turn (first attempt and up to `max_repairs` repair turns) gets its own
    `TRIES * deadline` model-time limit instead of sharing one cap across turns; when `overall_deadline`
    is given, one wall-clock deadline bounds the whole call across first answer, validation, and repair
    turns. Time spent inside `pause_deadline()` (validation waiting on drawings, speech, or staging) is
    not counted against per-turn model deadlines."""
    done: collections.deque[tuple[int, T | Exception, str | None, dict[str, object]]] = collections.deque()
    started = _monotonic()
    hard_end: float | None = (started + overall_deadline) if overall_deadline is not None else None
    writers_live: list[Writer] = []
    live: list[str] = []
    over = threading.Event()
    lock = threading.Lock()
    cond = threading.Condition(lock)
    winner: list[int] = []
    winner_record_done: dict[int, threading.Event] = {}
    validating = 0
    model_elapsed = 0.0
    tick_since: float | None = started
    turn_limit = TRIES * deadline
    turn_start: dict[int, float] = {1: 0.0}
    turn_timed_out: set[int] = set()
    attempt_writer: dict[int, Writer] = {}
    hedged = not hedge
    hedge_base = 0.0

    def _model_time(now: float) -> float:
        return model_elapsed + (0.0 if tick_since is None else max(0.0, now - tick_since))

    def _enter_validate() -> None:
        nonlocal validating, model_elapsed, tick_since
        with cond:
            if validating == 0 and tick_since is not None:
                model_elapsed += max(0.0, _monotonic() - tick_since)
                tick_since = None
            validating += 1
            cond.notify_all()

    def _leave_validate() -> None:
        nonlocal validating, tick_since
        with cond:
            validating -= 1
            if validating == 0 and tick_since is None:
                tick_since = _monotonic()
            cond.notify_all()

    def _run_check(candidate: str) -> T:
        prev_hooks = _clock_hooks.hooks
        _clock_hooks.hooks = (_enter_validate, _leave_validate)
        try:
            return check(candidate)
        finally:
            _clock_hooks.hooks = prev_hooks

    def _run_repair_check(candidate: str, observed: list[story.Refusal]) -> T:
        prev_hooks = _clock_hooks.hooks
        _clock_hooks.hooks = (_enter_validate, _leave_validate)
        try:
            if repair_check is not None:
                return repair_check(candidate, observed)
            return check(candidate)
        finally:
            _clock_hooks.hooks = prev_hooks

    def attempt(n: int) -> None:
        nonlocal hedge_base
        w: Writer | None = None
        t = _monotonic()
        try:
            w = Writer(model)
            with cond:
                if over.is_set() or n in turn_timed_out:  # the other attempt won or this turn expired while starting
                    return
                writers_live.append(w)
                attempt_writer[n] = w
                now_m = _model_time(_monotonic())
                turn_start[n] = now_m
                if n == 1 and not hedged:
                    hedge_base = now_m
                cond.notify_all()
            heard = on_line and (lambda line: over.is_set() or on_line(line))  # nothing after the winner
            text, timing = w.say(prompt, heard if n == 1 else None)
            if n == 1:
                live.append(text)
            entry: dict[str, object] = {"what": what, "attempt": n, "started": round(t - started, 2), **timing}
            repaired = False
            observed: list[story.Refusal] = []
            try:
                out = _run_check(text)
            except Declined as dec:
                with cond:
                    turn_start.pop(n, None)
                    cond.notify_all()
                if record is not None:
                    _track_record(
                        record,
                        attempt=n, repair=False, accepted=False, taken=False,
                        refusals=dec.refusals, text=text, tokens=timing["tokens"], seconds=timing["done"],
                    )
                raise
            except story.Refusal as r:
                prev_r: story.Refusal | None = prev_fault[0] if prev_fault is not None else None
                prev_text: str | None = prev_fault[1] if prev_fault is not None else None
                last_r: story.Refusal = r
                last_text: str = text
                with cond:
                    turn_start.pop(n, None)
                    cond.notify_all()
                if record is not None:
                    _track_record(
                        record,
                        attempt=n, repair=False, accepted=False, taken=False,
                        refusals=r.items, text=text, tokens=timing["tokens"], seconds=timing["done"],
                    )
                entry["refused"] = str(r)
                log(entry)
                for repair_idx in range(1, max_repairs + 1):
                    if over.is_set() or n in turn_timed_out or (hard_end is not None and _monotonic() >= hard_end):
                        return
                    rep_prefix = ""
                    if (
                        prev_r is not None
                        and prev_text is not None
                        and (rep := _repeat_note(prev_r, prev_text, last_r, last_text))
                    ):
                        rep_prefix = f"This is the same fault as before: {rep}. "
                    with cond:
                        if over.is_set() or n in turn_timed_out or (hard_end is not None and _monotonic() >= hard_end):
                            return
                        now_m = _model_time(_monotonic())
                        turn_start[n] = now_m
                        if n == 1 and not hedged:
                            hedge_base = now_m
                        cond.notify_all()
                    repair_msg = (
                        repair_instruction
                        if repair_instruction is not None
                        else (
                            "Write the whole answer again with only that fixed and everything else kept as it was, "
                            "in the same format, nothing before or after it."
                        )
                    )
                    text, timing = w.say(f"{rep_prefix}The parser refused your answer at {last_r}. {repair_msg}")
                    repaired = True
                    entry = {"what": what, "attempt": n, "repair": True, "started": round(t - started, 2), **timing}
                    observed = []
                    try:
                        out = _run_repair_check(text, observed)
                        break
                    except Declined as dec:
                        with cond:
                            turn_start.pop(n, None)
                            cond.notify_all()
                        if record is not None:
                            _track_record(
                                record,
                                attempt=n, repair=True, accepted=False, taken=False,
                                refusals=dec.refusals, text=text, tokens=timing["tokens"], seconds=timing["done"],
                            )
                        raise
                    except story.Refusal as again:
                        with cond:
                            turn_start.pop(n, None)
                            cond.notify_all()
                        if record is not None:
                            _track_record(
                                record,
                                attempt=n, repair=True, accepted=False, taken=False,
                                refusals=again.items, text=text, tokens=timing["tokens"], seconds=timing["done"],
                            )
                        if repair_idx < max_repairs:
                            entry["refused"] = str(again)
                            log(entry)
                            prev_r, prev_text = last_r, last_text
                            last_r, last_text = again, text
                            continue
                        again.text = text  # what was written, for whoever reports the failure
                        if rep := _repeat_note(last_r, last_text, again, text):
                            again.repeated = rep
                        raise
                else:
                    last_r.text = last_text
                    raise last_r
            rec_done: threading.Event | None = None
            with cond:
                turn_start.pop(n, None)
                if n in turn_timed_out:
                    cond.notify_all()
                    return
                taken = not winner and not over.is_set()
                if taken:
                    winner.append(n)
                    if record is not None:
                        rec_done = threading.Event()
                        winner_record_done[n] = rec_done
                        with _pending_records_lock:
                            _pending_records.add(rec_done)
                    done.append((n, out, text, entry))
                    cond.notify_all()
                elif record is not None:
                    rec_done = threading.Event()
                    with _pending_records_lock:
                        _pending_records.add(rec_done)
                    cond.notify_all()
                else:
                    cond.notify_all()
            if record is not None:
                _track_record(
                    record,
                    attempt=n, repair=repaired, accepted=True, taken=taken,
                    refusals=tuple(observed), text=text, tokens=timing["tokens"], seconds=timing["done"],
                    done_event=rec_done,
                )
        except Exception as e:  # a refused repair or a dead process: the other attempt may still do well
            with cond:
                turn_start.pop(n, None)
                if n not in turn_timed_out and not over.is_set():
                    done.append((n, e, None, {"what": what, "attempt": n, "failed": str(e)}))
                cond.notify_all()
        finally:
            with cond:
                turn_start.pop(n, None)
                attempt_writer.pop(n, None)
                cond.notify_all()
            if w:
                w.close()

    def stop() -> None:
        with cond:
            over.set()
            for w in writers_live:  # the slower attempt is still writing, and paying for it
                w.close()

    threading.Thread(target=attempt, args=(1,), daemon=True).start()
    running = 1
    last_refusal: story.Refusal | None = None
    hard_timed_out = False
    while True:
        item: tuple[int, T | Exception, str | None, dict[str, object]] | None = None
        with cond:
            while True:
                if done:
                    item = done.popleft()
                    break
                if running == 0:
                    break
                if hard_end is not None:
                    hard_left = hard_end - _monotonic()
                    if hard_left <= 0.0:
                        hard_timed_out = True
                        break
                else:
                    hard_left = None
                if validating > 0:
                    if hard_left is not None:
                        _cond_wait(cond, timeout=max(0.0, hard_left))
                    else:
                        _cond_wait(cond)
                    continue
                now_m = _model_time(_monotonic())
                if not hedged and 1 in turn_start and now_m - hedge_base >= deadline:
                    hedged = True
                    turn_start[2] = now_m
                    running += 1
                    threading.Thread(target=attempt, args=(2,), daemon=True).start()
                expired = [k for k, ts in list(turn_start.items()) if now_m - ts >= turn_limit]
                if expired:
                    for k in expired:
                        turn_start.pop(k, None)
                        turn_timed_out.add(k)
                        running -= 1
                        if (wk := attempt_writer.pop(k, None)) is not None:
                            wk.close()
                    if running == 0:
                        break
                    continue
                waits_for: list[float] = []
                if hard_left is not None:
                    waits_for.append(hard_left)
                if not hedged and 1 in turn_start:
                    waits_for.append(deadline - (now_m - hedge_base))
                for ts in turn_start.values():
                    waits_for.append(turn_limit - (now_m - ts))
                if not waits_for:
                    _cond_wait(cond)
                else:
                    _cond_wait(cond, timeout=max(0.0, min(waits_for)))
        if item is None:
            stop()
            drain_records()
            if hard_timed_out:
                assert overall_deadline is not None
                raise TimeoutError(f"{what}: no answer in {overall_deadline:.0f} s") from None
            if last_refusal is not None:
                raise last_refusal
            raise TimeoutError(f"{what}: no answer the parser takes in {turn_limit:.0f} s") from None
        n, out, text, entry = item
        running -= 1
        if text is not None:
            stop()
            log({**entry, "won": True})
            if on_line and text not in live[:1]:
                for line in text.split("\n"):
                    on_line(line)
            if (ev := winner_record_done.get(n)) is not None:
                ev.wait()
            assert not isinstance(out, Exception)
            return out, text
        log(entry)
        if isinstance(out, story.Refusal):
            last_refusal = out
        if running == 0:
            assert isinstance(out, Exception)
            raise out


def _expect(tokens: int) -> float:
    return SLACK * (FIRST_TEXT + tokens / RATE)


def audience_of(text: str | None) -> str | None:
    """An audience as given, trimmed; one with no letter or digit in it is no audience."""
    return text.strip() if text is not None and text != "" and any(ch.isalnum() for ch in text) else None


def watching(audience: str | None, before: str = "") -> str:
    """The film's audience as a writer is told it; nothing at all without one."""
    cleaned = audience_of(audience)
    if cleaned is None:
        return ""
    end = "" if cleaned[-1] in ".!?" else "."
    return (f"{before}Who will watch: {cleaned}{end} Use the words they use for their own work, without "
            "explaining the ones they already know, and explain only what is new to them.")


AUDIENCE = "\0audience\0"  # the template's place for it, held while the rest is filled: the audience goes in
                           # last, so nothing in it is read as a placeholder and a "{audience}" elsewhere stays


def plan(
    request: str,
    minutes: int,
    source: str | None = None,
    log: Callable[[dict[str, object]], object] = print,
    on_line: Callable[[str], object] | None = None,
    audience: str | None = None,
    warn: str = "",
    record: AttemptRecordFn | None = None,
    text_min: int | None = None,
) -> tuple[story.Plan, str]:
    """The plan for a film, and its text. source is the text the request came with (code, a page). warn: one
    sentence naming what an earlier writer was refused for (make.once_more), added at the end."""
    src = f"\nThe request came with this source:\n{source}\n" if source is not None and source != "" else ""
    prompt = taste.fill_prompt((PROMPTS / "plan.md").read_text(), "plan").replace("{audience}", AUDIENCE).replace(
        "{minutes}", str(minutes)).replace("{chapters}", str(minutes)).replace("{request}", request).replace(
        "{source}", src).replace(AUDIENCE, watching(audience, "\n")) + (f"\n{warn}\n" if warn else "")
    # a plan is about 450 tokens and 70 more per chapter (the spike's outlines: 430-800)
    check = lambda t: (
        story.parse_plan(look_named(no_ways(t), request), minutes, text_min=text_min),
        look_named(no_ways(t), request),
    )
    got = (
        write(prompt, check, _expect(450 + 70 * minutes), "plan", log, on_line, record=record)
        if record is not None
        else write(prompt, check, _expect(450 + 70 * minutes), "plan", log, on_line)
    )
    return got and got[0]  # the plan and its text with the look named


STRONG_LINE = ("\nEvery thing a sentence is about is named in that sentence's directions (a pose, a light, a move, a "
               "value), because on the stage whatever a sentence's directions do not name is dimmed heavily while it is "
               "spoken; a diagram is drawn as always.\n")
FLOOR_48_CHAPTER = (
    "Stage rules at 48 px (follow these numbers):\n"
    "- Crowd limit: up to 4 members with short words on screen in one beat (standing name plus value up to 14 "
    "characters each, including with a wide member), or at most 2 with longer words (15 to 17 characters); a fifth "
    "must leave first with exit. Sample: `> encoder.exit` before `> vector_map.three_arrows`. Standing words are "
    "at most 33 characters.\n"
)


def no_ways(text: str) -> str:
    """A plan as its writer wrote it, less any E line: the ways are the user's standing choice (`make --ways`),
    never the writer's, and no writer is told of them."""
    return re.sub(r"^E(?:[ \t][^\n]*)?(?:\n|$)", "", text, flags=re.M)  # whole E lines only: `Estrong` is the writer's


def look_named(text: str, request: str | None = None) -> str:
    """A plan's text with its look line as it is kept (cast.look_line), read before the plan is parsed: a slip in it
    (`**night** | cool`, `neon | calm`) is read or replaced, never refused, so it costs the writer no turn; with the
    request, a ground it does not ask for is the one ground."""
    title = next((x[2:].strip() for x in text.splitlines() if x.startswith("T ")), "")
    return re.sub(r"^L (.*)$", lambda m: f"L {cast.look_line(title, m[1].strip(), request)}", text, count=1, flags=re.M)


def named_look(
    plan: story.Plan,
    text: str,
    minutes: int,
    request: str | None = None,
    *,
    text_min: int | None = None,
) -> tuple[story.Plan, str]:
    """The plan with its look line as it is kept (cast.look_line): the look the writer named, or the one its title
    picks where it named none. plan.txt then names the film's look, and the film keeps it whatever the defaults
    become."""
    line = cast.look_line(plan.title, plan.look, request)
    if line == plan.look:
        return plan, text
    text = re.sub(r"^L .*$", lambda _: f"L {line}", text, count=1, flags=re.M)
    return story.parse_plan(text, minutes, {f.id: f.source for f in plan.figures.values()}, text_min=text_min, on_disk=True), text


def _member_line(m: story.Member, d: cast.Drawing | None) -> str:
    line = f"  {m.id}: poses {', '.join(m.poses)}; places others can go: {', '.join(m.parts)}"
    if standing := story.standing_name(m):
        line += f'; standing words: "{standing}" (already shown, never write as a value)'
    if d is not None:
        from .pictures import stage as stage_
        if hidden := stage_.hidden_parts(m, d):
            desc = ", ".join(
                f"{part} (shown in {', '.join(poses)})" if poses else f"{part} (hidden in all poses)"
                for part, poses in hidden.items()
            )
            line += f"; hidden parts: {desc}"
    return line


def _member_lines(plan: story.Plan, draw_map: dict[str, cast.Drawing]) -> str:
    return "\n".join(
        [_member_line(m, draw_map.get(m.id)) for m in plan.cast.values()
         if m.id not in plan.screens] +
        [f"  {m.id}: a window ({plan.screens[m.id].app}); its parts, each one lit with {m.id}.part, and typed into "
         f"with {m.id}.part (value), the value up to {story.SCREEN_VALUE} characters and kept there: {', '.join(m.parts)}"
         for m in plan.cast.values() if m.id in plan.screens] +
        [f"  {c.id}: a code block of {len(c.lines)} lines; it can type and mark" for c in plan.code.values()] +
        [figure_lines(f) for f in plan.figures.values()])


def _chapter_direction_rules() -> str:
    """Slice the direction-syntax rules straight from chapter.md so sentences.md reuses them verbatim."""
    raw = (PROMPTS / "chapter.md").read_text()
    start = raw.index("The directions, each optionally ending in @word")
    end = raw.index("\n\nWhat each member can do, and nothing else:", start)
    return raw[start:end]


def chapter(
    plan: story.Plan,
    n: int,
    log: Callable[[dict[str, object]], object] = print,
    on_line: Callable[[str], object] | None = None,
    request: str = "",
    audience: str | None = None,
    grow: bool = False,
    previous: str | None = None,
    keep: Callable[[str, story.Chapter, story.Plan], None] | None = None,
    warn: str = "",
    pace: float = 1.0,
    record: AttemptRecordFn | None = None,
    text_min: int | None = None,
    validate: Callable[[str, story.Chapter, story.Plan], None] | None = None,
    drawings: dict[str, cast.Drawing] | None = None,
    prev_fault: tuple[story.Refusal, str] | None = None,
    repair_validate: Callable[[str, story.Chapter, story.Plan, list[story.Refusal]], None] | None = None,
    hedge: bool = True,
    overall_deadline: float | None = None,
    max_repairs: int = 1,
) -> tuple[story.Chapter, str]:
    """Chapter n of the plan, and its text. on_line sees each line as it is written, as in plan(). The
    request is what the viewer asked, in their words; the narration names it (story.check_request). With
    `grow` (a redo's note on a film with a figure), the writer may name parts a figure does not have yet
    (growing), and is shown the chapter's `previous` version, which the note is on; keep(text, chapter, plan)
    may refuse what the answer lost of it (make.keeper). `pace` scales the target word counts to the film's voice."""
    from .pictures import stage as stage_
    last, many, asked = len(plan.heads), len(plan.heads) > 1, story.request_words(request)
    _, (prompt_lo, prompt_hi), beat_limit = story.word_limits(pace)
    draw_map = drawings or {}
    floor_rules = FLOOR_48_CHAPTER if (text_min is not None and text_min > stage_.TEXT_MIN) else ""
    fill = {
        "{words}": f"{prompt_lo} to {prompt_hi}",
        "{beat_words}": str(beat_limit),
        "{floor_rules}": floor_rules,
        "{others}": "Other writers are writing the other chapters right now from the same plan. " if many else "",
        "{opening}": "Your first sentence shows one concrete thing on a nearly empty screen and says one plain "
                     "thing about it; the thing moves on the word that names it. Do not open with \"Here's\", "
                     "\"Here are\", \"This is\", \"Imagine\" or a question." if n == 1 else
                     f"Pick up where chapter {n - 1} left off, on its closing picture, without recapping it.",
        "{ending}": "End on the picture that sums the mechanism up, and stop. The last sentence says what happened "
                    "to the worked example, not what is on screen, and is no moral, lesson or recap." if n == last else
                    "End on your closing picture; the next chapter goes on from there.",
        "{members}": _member_lines(plan, draw_map),
        "{n}": str(n), "{chapters}": str(last), "{point}": plan.heads[n - 1].point,
        "{asked}": f"In your first beat, say {'at least two' if len(asked) > 2 else 'one'} of these words "
                   f"from it, as they are written there: {', '.join(asked)}."
                   if n == 1 and asked else "",
        "{request}": request or plan.title,  # after the placeholders above, so a brace in the request is left alone
        "{plan}": story.plan_text(dataclasses.replace(plan, ways=())),  # last, so nothing in it is taken for a placeholder
        AUDIENCE: watching(audience, " " if n == 1 and asked else ""),
    }
    prompt = taste.fill_prompt((PROMPTS / "chapter.md").read_text(), "chapter").replace("{audience}", AUDIENCE)
    for k, v in fill.items():
        prompt = prompt.replace(k, v)
    if "strong" in plan.ways:  # the one thing a chapter's writer is told of the ways: what is not named goes far back
        prompt += STRONG_LINE
    if grow and plan.figures:
        prompt += GROW_LINE.format(most=figure.MOST_NEW, ids=" or ".join(plan.figures))
        others = [m for m in [*plan.cast, *plan.code] if m not in plan.figures]
        if others:
            prompt += (f"The diagram does not draw {', '.join(others)}: each is a member of its own, on screen in beats "
                       "of its own, and the chapter uses each of them.\n")
        if previous is not None and previous != "":
            prompt += f"\nThe last version of this chapter, which the note is on; keep what the note does not ask to revise:\n{previous.strip()}\n"
    if warn:  # a fresh writer: what the one before it was refused for (make.once_more)
        prompt += f"\n{warn}\n"
    # a chapter is about 160 spoken words and their changes: 700-900 tokens
    def _check_kept(t: str) -> story.Chapter:
        ch = kept(t, plan, n, request, pace=pace, text_min=text_min)
        if validate is not None:
            with pause_deadline():
                validate(t, ch, plan)
        return ch

    def _repair_check_kept(t: str, observed: list[story.Refusal]) -> story.Chapter:
        ch = kept(t, plan, n, request, pace=pace, text_min=text_min)
        if repair_validate is not None:
            with pause_deadline():
                repair_validate(t, ch, plan, observed)
        elif validate is not None:
            with pause_deadline():
                validate(t, ch, plan)
        return ch

    def _repair_check_growing(t: str, obs: list[story.Refusal]) -> story.Chapter:
        return growing(
            t, plan, n, request, keep, pace=pace, text_min=text_min,
            validate=validate, repair_validate=repair_validate, observed=obs,
        )

    check = (
        (lambda t: growing(t, plan, n, request, keep, pace=pace, text_min=text_min, validate=validate))
        if grow and plan.figures
        else _check_kept
    )
    repair_check = _repair_check_growing if (grow and plan.figures) else _repair_check_kept
    if not hedge or overall_deadline is not None or max_repairs != 1:
        return write(
            prompt, check, _expect(900), f"ch{n}", log, on_line,
            record=record, prev_fault=prev_fault,
            repair_check=repair_check if repair_validate is not None else None,
            hedge=hedge, overall_deadline=overall_deadline, max_repairs=max_repairs,
        )
    if repair_validate is not None:
        return write(
            prompt, check, _expect(900), f"ch{n}", log, on_line,
            record=record, prev_fault=prev_fault, repair_check=repair_check,
        )
    if record is not None and prev_fault is not None:
        return write(prompt, check, _expect(900), f"ch{n}", log, on_line, record=record, prev_fault=prev_fault)
    if record is not None:
        return write(prompt, check, _expect(900), f"ch{n}", log, on_line, record=record)
    if prev_fault is not None:
        return write(prompt, check, _expect(900), f"ch{n}", log, on_line, prev_fault=prev_fault)
    return write(prompt, check, _expect(900), f"ch{n}", log, on_line)


def figure_lines(f: figure.Figure) -> str:
    """A figure as a chapter's writer is told it: its verbs, and each part by its name with what it is."""
    v = (f"{f.id}.show a, b; {f.id}.hide a; {f.id}.quiet a; {f.id}.look a, b (at most {figure.LOOK_MOST}); "
         f"{f.id}.draw line; {f.id}.move part -> place (or -> home; comma-separated mappings move rows together); {f.id}.tint part accent; {f.id}.write text (new text)")
    return (f"  {f.id}: a diagram, the whole frame drawn for one idea ({f.stands_for}). A beat whose directions name it shows "
            f"it and nothing else, so give the other members beats of their own; at most {story.FIGURE_CHANGES} of its "
            f"directions a sentence. Its directions: {v}, each optionally ending in slowly. Its parts, by these names "
            "exactly, and nothing else:\n" + "\n".join(f"    {x}" for x in figure.inventory(f)))


GROW_LINE = ("\nKeep every line of the last version below that the note does not ask to revise, word for word, its "
             "directions and their @word cues too. A sentence may carry up to three directions, so keep a light beside a new draw. "
             "Use the diagram's parts as they are: a note about the narration needs no new part. Only if the note asks for "
             "something {ids} does not show, name it as a new part in your directions, lower_snake, "
             "and an illustrator adds it to the diagram after you, leaving every part it has as it is: a new line comes in with "
             "{ids}.draw new_name; anything else new, a text too, starts unseen and comes in with {ids}.show new_name on "
             "the sentence it appears, and a new text updates later with {ids}.write new_name (new text). Name a "
             "new part only for what the diagram does not have, never an old part under a new name, and at most {most} "
             "new parts in all.\n"
             "A diagram holds only lines, shapes and one-line texts in the film's colours, which appear, leave, dim, "
             "are lit, drawn along their stroke, moved to a place, tinted or rewritten. It holds no photo or "
             "image, no second picture, no motion beyond those (nothing spins, flows or plays), no sound. "
             "If the note asks only for what it cannot hold, answer with one line and nothing else: CANNOT <what the "
             "note asks> | <why the film cannot show it>. If part of it is possible, do that part, and after the "
             "chapter add one line: LEFT <what was left out> | <why>.\n")

ASIDES = ("CANNOT", "LEFT")  # a writer's lines to the caller, after the chapter: never part of it


class Declined(Exception):
    """A writer's one line saying the note asks for what the film cannot hold."""

    def __init__(self, reason: str, refusals: tuple[story.Refusal, ...] = ()) -> None:
        super().__init__(reason)
        self.refusals = refusals


def asides(text: str) -> tuple[str, dict[str, list[str]]]:
    """A writer's answer as its chapter and its lines to the caller (CANNOT, LEFT), each kind in order; one that
    says nothing after its word is dropped."""
    said: dict[str, list[str]] = {k: [] for k in ASIDES}
    body = []
    for line in text.splitlines():
        k = line.split(" ", 1)[0]
        if k not in said:
            body.append(line)
        elif k == "CANNOT" or line[len(k):].strip(" |"):
            said[k].append(line[len(k):].strip())
    return "\n".join(body).strip("\n") + "\n", said


def growing(
    text: str,
    plan: story.Plan,
    n: int,
    request: str = "",
    keep: Callable[[str, story.Chapter, story.Plan], None] | None = None,
    pace: float = 1.0,
    text_min: int | None = None,
    validate: Callable[[str, story.Chapter, story.Plan], None] | None = None,
    repair_validate: Callable[[str, story.Chapter, story.Plan, list[story.Refusal]], None] | None = None,
    observed: list[story.Refusal] | None = None,
) -> story.Chapter:
    """Chapter n as the parser takes it when the figures may grow: names a figure lacks are read against
    stand-ins (figure.stubbed), whose faults wait until the drawer has drawn them (make.grow); every other
    fault is refused here, to the writer. keep(text, chapter, plan) may refuse what the last version lost."""
    text, said = asides(text)
    if said["CANNOT"]:
        raise Declined(said["CANNOT"][0])
    new = figure.asked(text, plan)
    if (total := sum(len(v) for v in new.values())) > figure.MOST_NEW:
        raise story.Refusal(len(text.splitlines()), f"{total} new parts ({', '.join(p for v in new.values() for p in v)}); "
                                                    f"a note adds at most {figure.MOST_NEW}: use the parts there are", "too_many_new_parts")
    for fid, names in new.items():
        shown = set(re.findall(rf"^> {fid}\.(?:show|draw) ([\w, ]+)", text, re.M))
        shown = {p.split()[0] for s in shown for p in s.split(",") if p.strip()}  # "a, b slowly"
        if unseen := [p for p, k in names.items() if k in ("text", "part") and p not in shown]:
            k = next(i for i, x in enumerate(text.splitlines(), 1) if re.search(rf"\b{unseen[0]}\b", x))
            raise story.Refusal(k, f"{', '.join(unseen)}: new in {fid}, so unseen until a sentence brings it in with "
                                   f"{fid}.show {unseen[0]}; show it on the sentence where it appears", "unshown_new_part")
    stand_in = stand_ins(plan, new, text_min=text_min)
    ch = kept(text, stand_in, n, request, excuse=frozenset(p for v in new.values() for p in v), pace=pace, text_min=text_min)
    if repair_validate is not None and observed is not None:
        with pause_deadline():
            repair_validate(text, ch, stand_in, observed)
    elif validate is not None:
        with pause_deadline():
            validate(text, ch, stand_in)
    if keep is not None:
        with pause_deadline():
            keep(text, ch, stand_in)
    return ch


def stand_ins(plan: story.Plan, new: Mapping[str, dict[str, str]], text_min: int | None = None) -> story.Plan:
    """The plan with each figure that is to grow given stand-ins for its new parts (figure.stubbed)."""
    look = cast.look(plan) if new else None
    return dataclasses.replace(plan, figures={**plan.figures, **{
        fid: figure.stubbed(plan.figures[fid], names, look, text_min=text_min) for fid, names in new.items()}})


def kept(
    text: str,
    plan: story.Plan,
    n: int,
    request: str = "",
    excuse: frozenset[str] = frozenset(),
    pace: float = 1.0,
    text_min: int | None = None,
    *,
    check_word_count: bool = True,
) -> story.Chapter:
    """Chapter n as the parser takes it from a writer. A member of a one-chapter film's plan that the chapter
    does not use is no refusal: the film leaves it out (make.chapter, story.trimmed), unless that leaves
    too few, and then the writer is told to use it. `excuse`: parts not drawn yet (story.parse_chapter).
    With `check_word_count=False` (scoped path), chapter and beat word counts are lint only and never refused."""
    if check_word_count:
        if text_min is None:
            ch = (story.parse_chapter(text, plan, n, request, idle=False, excuse=excuse) if pace == 1.0
                  else story.parse_chapter(text, plan, n, request, idle=False, excuse=excuse, pace=pace))
        else:
            ch = (story.parse_chapter(text, plan, n, request, idle=False, excuse=excuse, text_min=text_min) if pace == 1.0
                  else story.parse_chapter(text, plan, n, request, idle=False, excuse=excuse, pace=pace, text_min=text_min))
    elif text_min is None:
        ch = (
            story.parse_chapter(text, plan, n, request, idle=False, excuse=excuse, check_word_count=False)
            if pace == 1.0
            else story.parse_chapter(text, plan, n, request, idle=False, excuse=excuse, pace=pace, check_word_count=False)
        )
    else:
        ch = (
            story.parse_chapter(
                text, plan, n, request, idle=False, excuse=excuse, text_min=text_min, check_word_count=False,
            )
            if pace == 1.0
            else story.parse_chapter(
                text, plan, n, request, idle=False, excuse=excuse, pace=pace, text_min=text_min, check_word_count=False,
            )
        )
    if len(plan.heads) == 1:
        try:
            story.trimmed(plan, [story.named(ch)], text_min=text_min)
        except story.Refusal as r:
            raise story.Refusal(len(text.splitlines()), r.reason, r.id) from None
    return ch


_CHAPTER_WIDE_REFUSAL_IDS: frozenset[str] = frozenset({
    "wrong_beat_count",
    "unmarked_term",
    "unused_member",
    "missing_request_words",
    "kept_lost",
    "new_finding",
})

_SCOPED_LINT_ONLY_IDS: frozenset[str] = frozenset({
    "wrong_word_count",
    "beat_too_long",
})

_BRACKET_SENT_RE: re.Pattern[str] = re.compile(r"^\[(\d+)\]\s*(?:S\b.*)?$")
_BEAT_NUM_RE: re.Pattern[str] = re.compile(r"\bbeat (\d+)\b")
_CUE_TAIL_RE: re.Pattern[str] = re.compile(r"\s+@\S+(?:#\d+)?$")


def _norm_direction_no_cue(line: str) -> str:
    """Normalize a `> ...` direction line with any trailing `@word` / `@word#n` cue removed."""
    body = line.strip()
    if body.startswith(">"):
        body = body[1:].strip()
    body = _CUE_TAIL_RE.sub("", body).strip()
    return " ".join(body.split())


def _norm_direction_with_cue(line: str) -> str:
    """Normalize a `> ...` direction line while keeping any trailing `@word` / `@word#n` cue."""
    body = line.strip()
    if body.startswith(">"):
        body = body[1:].strip()
    return " ".join(body.split())


def scope_label(k_start: int, k_end: int) -> str:
    """Human-readable label for a 1-based inclusive sentence run."""
    return f"sentence {k_start}" if k_start == k_end else f"sentences {k_start}-{k_end}"


@dataclasses.dataclass(frozen=True)
class SentenceBlock:
    """One 1-based sentence and its trailing direction lines in a chapter's raw text."""
    index: int       # 1-based sentence number in the chapter
    beat: int        # 0-based beat index
    start_line: int  # 0-based index into splitlines(keepends=True) of the S line
    end_line: int    # 0-based exclusive index immediately after its last > direction line
    raw_lines: tuple[str, ...]
    s_line: str      # stripped S line
    spoken: str      # unmarked spoken text


def parse_sentence_blocks(chapter_text: str) -> list[SentenceBlock]:
    """Split raw chapter text into 1-based sentence blocks while keeping B, T and blank lines outside."""
    lines = chapter_text.splitlines(keepends=True)
    blocks: list[SentenceBlock] = []
    beat = -1
    cur_start: int | None = None
    cur_end = 0
    cur_beat = 0
    cur_s = ""

    def flush() -> None:
        nonlocal cur_start
        if cur_start is None:
            return
        blocks.append(SentenceBlock(
            index=len(blocks) + 1,
            beat=max(0, cur_beat),
            start_line=cur_start,
            end_line=cur_end,
            raw_lines=tuple(lines[cur_start:cur_end]),
            s_line=cur_s,
            spoken=story.unmarked(cur_s[2:].strip()),
        ))
        cur_start = None

    for i, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.startswith("B "):
            flush()
            beat += 1
        elif stripped.startswith("T "):
            flush()
        elif stripped.startswith("S "):
            flush()
            cur_start = i
            cur_end = i + 1
            cur_beat = beat
            cur_s = stripped
        elif stripped.startswith("> ") and cur_start is not None:
            cur_end = i + 1
    flush()
    return blocks


def number_chapter_sentences(chapter_text: str) -> str:
    """Prefix each S line with its 1-based sentence number `[k]` for the scoped writer prompt."""
    out: list[str] = []
    idx = 0
    for line in chapter_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("S "):
            idx += 1
            out.append(f"[{idx}] {stripped}")
        else:
            out.append(line)
    return "\n".join(out)


def _norm_words(text: str) -> tuple[str, ...]:
    return tuple(w.lower() for w in story.split_words(story.unmarked(text)))


def _format_block_lines(block_lines: Sequence[str], eol: str, trailing_eol: bool) -> list[str]:
    if not block_lines:
        return []
    out = [f"{ln}{eol}" for ln in block_lines[:-1]]
    out.append(f"{block_lines[-1]}{eol}" if trailing_eol else block_lines[-1])
    return out


def splice_sentences(
    chapter_text: str,
    k_start: int,
    k_end: int,
    answer_text: str,
    *,
    words_only: bool = False,
    allow_cue_only: bool = False,
) -> tuple[str, int]:
    """Validate a scoped writer answer and splice it into `chapter_text`, keeping every line outside
    sentences `k_start..k_end` byte-equal. Raises `Declined` on `CANNOT:` and `story.Refusal` on
    format, B/T, count, or outside-sentence violations. When `words_only` is True, `unchanged_answer`
    does not apply and any change to a direction line other than its `@cue` word is refused. When
    `allow_cue_only` is True, a moved `@cue` counts as a change for `unchanged_answer`.
    Returns `(spliced_text, new_sentence_count)`."""
    blocks = parse_sentence_blocks(chapter_text)
    if not (1 <= k_start <= k_end <= len(blocks)):
        raise ValueError(f"sentence range {k_start}-{k_end} out of bounds for {len(blocks)} sentences")
    label = scope_label(k_start, k_end)

    non_empty: list[tuple[int, str]] = [
        (i, ln.strip())
        for i, ln in enumerate(answer_text.splitlines(), 1)
        if ln.strip()
    ]
    for _, stripped in non_empty:
        if stripped.startswith("CANNOT:") or stripped == "CANNOT" or stripped.startswith("CANNOT "):
            reason = (
                stripped.split(":", 1)[1].strip()
                if stripped.startswith("CANNOT:")
                else stripped[len("CANNOT"):].strip()
            )
            raise Declined(reason or f"cannot be met inside {label}")

    if not non_empty:
        raise story.Refusal(1, f"answer is empty; reply with {label} or CANNOT: <reason>", "empty_beat")

    ans_blocks: list[tuple[int, str, list[str]]] = []
    for line_no, stripped in non_empty:
        if m := _BRACKET_SENT_RE.match(stripped):
            num = int(m.group(1))
            if not (k_start <= num <= k_end):
                raise story.Refusal(
                    line_no,
                    f"answer includes sentence {num}, which is outside {label}; reply with only {label}",
                    "misplaced_line",
                )
            raise story.Refusal(
                line_no,
                "omit sentence number brackets [N] in your reply; write plain S and > lines only",
                "no_form",
            )
        if stripped == "B" or stripped.startswith("B "):
            raise story.Refusal(
                line_no,
                f"do not include B lines; reply with only the replacement S and > lines for {label}",
                "misplaced_line",
            )
        if stripped == "T" or stripped.startswith("T "):
            raise story.Refusal(
                line_no,
                f"do not include T title card lines; reply with only the replacement S and > lines for {label}",
                "misplaced_line",
            )
        if stripped.startswith("S "):
            ans_blocks.append((line_no, stripped, []))
        elif stripped.startswith("> "):
            if not ans_blocks:
                raise story.Refusal(line_no, "direction without an S line before it", "misplaced_line")
            ans_blocks[-1][2].append(stripped)
        else:
            raise story.Refusal(
                line_no,
                f"reply must contain only S lines and > directions for {label}, or CANNOT: <reason>",
                "no_form",
            )

    if not ans_blocks:
        raise story.Refusal(1, f"answer has no S lines; reply with {label} or CANNOT: <reason>", "empty_beat")
    for s_line_no, _, dirs in ans_blocks:
        if not dirs:
            raise story.Refusal(s_line_no, "sentence has no > direction line after it", "missing_direction")

    inside_spoken = {_norm_words(b.spoken) for b in blocks[k_start - 1 : k_end]}
    outside_spoken = {
        b.index: _norm_words(b.spoken)
        for b in blocks
        if not (k_start <= b.index <= k_end)
    }
    for s_line_no, s_ln, _ in ans_blocks:
        nw = _norm_words(s_ln[2:].strip())
        if nw and nw not in inside_spoken:
            if (hit := next((idx for idx, ow in outside_spoken.items() if ow == nw), None)) is not None:
                raise story.Refusal(
                    s_line_no,
                    f"answer repeats sentence {hit}, which is outside {label}; reply with only {label}",
                    "misplaced_line",
                )

    expected = k_end - k_start + 1
    same_beat = blocks[k_start - 1].beat == blocks[k_end - 1].beat
    if words_only:
        min_count = expected
        max_count = expected
    else:
        min_count = max(1, expected - 1) if same_beat else expected
        max_count = (expected + 1) if same_beat else expected
    if not (min_count <= len(ans_blocks) <= max_count):
        if words_only:
            raise story.Refusal(
                1,
                f"this note is about the narration alone: expected exactly {expected} sentence(s) for {label} "
                f"so every direction line stays as it is, got {len(ans_blocks)}",
                "no_form",
            )
        if same_beat:
            raise story.Refusal(
                1,
                f"expected {expected} sentence(s) ({min_count} to {max_count}) for {label}, got {len(ans_blocks)}",
                "misplaced_line",
            )
        raise story.Refusal(
            1,
            f"expected exactly {expected} sentence(s) for {label} (crosses a beat boundary), got {len(ans_blocks)}",
            "misplaced_line",
        )

    orig_span = blocks[k_start - 1 : k_end]
    if words_only:
        for orig_blk, (s_line_no, _, dirs) in zip(orig_span, ans_blocks):
            orig_dirs = tuple(
                _norm_direction_no_cue(ln)
                for ln in orig_blk.raw_lines[1:]
                if ln.strip().startswith("> ")
            )
            new_dirs = tuple(_norm_direction_no_cue(d) for d in dirs)
            if new_dirs != orig_dirs:
                raise story.Refusal(
                    s_line_no,
                    f"this note is about the narration alone in {label}: keep every direction line "
                    "as it is (only the S lines' words may change, and a @cue word may move to a "
                    "word that still exists in the sentence)",
                    "no_form",
                )
    elif len(ans_blocks) == len(orig_span) and all(
        _norm_words(s_ln[2:].strip()) == _norm_words(orig_blk.spoken)
        and tuple(
            (_norm_direction_with_cue if allow_cue_only else _norm_direction_no_cue)(d)
            for d in dirs
        )
        == tuple(
            (_norm_direction_with_cue if allow_cue_only else _norm_direction_no_cue)(ln)
            for ln in orig_blk.raw_lines[1:]
            if ln.strip().startswith("> ")
        )
        for orig_blk, (_, s_ln, dirs) in zip(orig_span, ans_blocks)
    ):
        raise story.Refusal(
            ans_blocks[0][0],
            f"your answer changes nothing on screen in {label}: the note asks for a change; "
            "write a direction that shows it (for a figure, a value on a part, e.g. "
            "`> member.part (11 + 9 + 23 + 9)`), change the narration, or answer CANNOT: <reason>",
            "unchanged_answer",
        )

    lines = chapter_text.splitlines(keepends=True)
    eol = "\r\n" if "\r\n" in chapter_text else "\n"
    eof_eol = bool(lines) and lines[-1].endswith(("\n", "\r\n"))

    if same_beat:
        lo = blocks[k_start - 1].start_line
        hi = blocks[k_end - 1].end_line
        trailing_eol = (hi < len(lines)) or eof_eol
        flat = [ln for _, s_ln, dirs in ans_blocks for ln in (s_ln, *dirs)]
        lines[lo:hi] = _format_block_lines(flat, eol, trailing_eol)
    else:
        for offset in range(expected - 1, -1, -1):
            blk = blocks[k_start - 1 + offset]
            lo, hi = blk.start_line, blk.end_line
            trailing_eol = (hi < len(lines)) or eof_eol
            _, s_ln, dirs = ans_blocks[offset]
            lines[lo:hi] = _format_block_lines([s_ln, *dirs], eol, trailing_eol)

    return "".join(lines), len(ans_blocks)


def _beat_line_map(chapter_text: str) -> dict[int, int]:
    """Map 1-based line numbers of `B ` lines to 1-based beat numbers."""
    out: dict[int, int] = {}
    beat_num = 0
    for line_no, raw in enumerate(chapter_text.splitlines(), 1):
        if raw.strip().startswith("B "):
            beat_num += 1
            out[line_no] = beat_num
    return out


def _sentence_for_line(blocks: Sequence[SentenceBlock], line_no: int) -> int | None:
    """Return 1-based sentence index whose block contains 1-based `line_no`, or None."""
    for blk in blocks:
        if blk.start_line + 1 <= line_no <= blk.end_line:
            return blk.index
    return None


def refusal_keys(err: story.Refusal, chapter_text: str) -> frozenset[tuple[str, str, int]]:
    """Map each refusal item in `err` on `chapter_text` to a stable `(kind, id, index)` key."""
    blocks = parse_sentence_blocks(chapter_text)
    beat_lines = _beat_line_map(chapter_text)
    keys: set[tuple[str, str, int]] = set()
    for item in err.items:
        if item.id in _CHAPTER_WIDE_REFUSAL_IDS:
            continue
        if item.id == "unreadable_text" and (m := _BEAT_NUM_RE.search(item.reason)):
            keys.add(("beat", item.id, int(m.group(1))))
            continue
        if item.line in beat_lines:
            keys.add(("beat", item.id, beat_lines[item.line]))
            continue
        if (s_idx := _sentence_for_line(blocks, item.line)) is not None:
            keys.add(("sentence", item.id, s_idx))
    return frozenset(keys)


_NAMED_PART_RE = re.compile(r"`([a-z_]\w*\.\w+)`")


def partition_scoped_refusals(
    err: story.Refusal,
    spliced_text: str,
    k_start: int,
    old_count: int,
    new_count: int,
    preexisting: frozenset[tuple[str, str, int]],
) -> tuple[tuple[story.Refusal, ...], tuple[story.Refusal, ...], tuple[story.Refusal, ...]]:
    """Partition refusal items in `err` into `(new_outside, preexisting_outside, actionable)`:
    - `new_outside`: points outside the spliced run `k_start..k_end_new` and was not present before
      the splice (counts as 'cannot be met inside its sentences').
    - `preexisting_outside`: points outside the spliced run and was already present before the splice.
    - `actionable`: points inside the spliced run or is chapter-wide (returned to the writer for repair)."""
    blocks = parse_sentence_blocks(spliced_text)
    beat_lines = _beat_line_map(spliced_text)
    k_end_new = k_start + new_count - 1
    delta = new_count - old_count
    touched_beats = {blk.beat + 1 for blk in blocks if k_start <= blk.index <= k_end_new}
    run_text = "".join(line for blk in blocks if k_start <= blk.index <= k_end_new for line in blk.raw_lines)
    new_outside: list[story.Refusal] = []
    pre_outside: list[story.Refusal] = []
    actionable: list[story.Refusal] = []
    for item in err.items:
        if item.id in _SCOPED_LINT_ONLY_IDS:
            continue
        if item.id in _CHAPTER_WIDE_REFUSAL_IDS:
            actionable.append(item)
            continue
        # a refusal from the stage may carry a line that is not the direction's own: when it names a
        # part the answer's own directions write to, it is the answer's to repair
        named = set(_NAMED_PART_RE.findall(item.reason)) if item.id == "unreadable_text" else set()
        if named and any(f"> {name} " in run_text or f"> {name}\n" in run_text for name in named):
            actionable.append(item)
            continue
        if item.id == "unreadable_text" and (m := _BEAT_NUM_RE.search(item.reason)):
            b_num = int(m.group(1))
            if b_num not in touched_beats:
                if ("beat", item.id, b_num) in preexisting:
                    pre_outside.append(item)
                else:
                    new_outside.append(item)
                continue
        if item.line in beat_lines:
            b_num = beat_lines[item.line]
            if b_num not in touched_beats:
                if ("beat", item.id, b_num) in preexisting:
                    pre_outside.append(item)
                else:
                    new_outside.append(item)
                continue
        if (s_idx := _sentence_for_line(blocks, item.line)) is not None:
            if not (k_start <= s_idx <= k_end_new):
                orig_idx = s_idx if s_idx < k_start else s_idx - delta
                if ("sentence", item.id, orig_idx) in preexisting:
                    pre_outside.append(item)
                else:
                    new_outside.append(item)
                continue
        actionable.append(item)
    return tuple(new_outside), tuple(pre_outside), tuple(actionable)


def outside_refusal_items(
    err: story.Refusal,
    spliced_text: str,
    k_start: int,
    old_count: int,
    new_count: int,
    preexisting: frozenset[tuple[str, str, int]],
) -> tuple[story.Refusal, ...]:
    """Return refusal items from `err` that point outside the spliced sentence run `k_start..k_end_new`
    and were not present before the splice."""
    new_outside, _, _ = partition_scoped_refusals(
        err, spliced_text, k_start, old_count, new_count, preexisting,
    )
    return new_outside


def sentences(
    plan: story.Plan,
    n: int,
    previous: str,
    k_start: int,
    k_end: int,
    note: str,
    log: Callable[[dict[str, object]], object] = print,
    on_line: Callable[[str], object] | None = None,
    request: str = "",
    audience: str | None = None,
    qc_notes: str = "",
    warn: str = "",
    pace: float = 1.0,
    record: AttemptRecordFn | None = None,
    text_min: int | None = None,
    validate: Callable[[str, story.Chapter, story.Plan], None] | None = None,
    drawings: dict[str, cast.Drawing] | None = None,
    prev_fault: tuple[story.Refusal, str] | None = None,
    repair_validate: Callable[[str, story.Chapter, story.Plan, list[story.Refusal]], None] | None = None,
    preexisting: Callable[[], frozenset[tuple[str, str, int]]] | None = None,
    refusals_out: list[story.Refusal] | None = None,
    hedge: bool = True,
    overall_deadline: float | None = None,
    max_repairs: int = 1,
    words_only: bool = False,
    repair_of_last: bool = False,
) -> tuple[story.Chapter, str]:
    """Revise only sentences `k_start..k_end` (1-based inclusive) of chapter `n` under `note`,
    splicing the answer into `previous` and validating the whole chapter."""
    from .pictures import stage as stage_

    blocks = parse_sentence_blocks(previous)
    if not (1 <= k_start <= k_end <= len(blocks)):
        raise ValueError(f"sentence range {k_start}-{k_end} out of bounds for chapter {n} ({len(blocks)} sentences)")
    label = scope_label(k_start, k_end)
    old_count = k_end - k_start + 1
    same_beat = blocks[k_start - 1].beat == blocks[k_end - 1].beat
    count_desc = "1 sentence" if old_count == 1 else f"{old_count} sentences"
    if words_only:
        count_flex = (
            "because this note is about the narration alone, keep the exact same count of sentences so every "
            "direction stays with its sentence."
        )
        change_rule = (
            "- This note is about the narration alone: alter only the spoken text on each S line and keep "
            "every direction line as it is (a @cue may move to a word that still exists in that sentence). "
            "Altering any direction other than its @cue is refused."
        )
    elif repair_of_last:
        count_flex = (
            "you may answer with one more or one fewer sentence than named only if the note cannot be met otherwise "
            "(at least one sentence in the beat)."
            if same_beat
            else "because this span crosses a beat boundary, keep the exact same count of sentences so each beat keeps its own sentences."
        )
        change_rule = (
            "- This is a repair of your last answer: alter the narration, a direction, or its @cue so the lint "
            "finding is cleared while keeping the improvement your last answer made."
        )
    else:
        count_flex = (
            "you may answer with one more or one fewer sentence than named only if the note cannot be met otherwise "
            "(at least one sentence in the beat)."
            if same_beat
            else "because this span crosses a beat boundary, keep the exact same count of sentences so each beat keeps its own sentences."
        )
        change_rule = (
            "- Your reply must alter what is on screen or spoken so the note is met; replying with the same "
            "narration and directions (even with a moved @cue) leaves the picture as it was and is refused.\n"
            "- When the note asks to show a calculation, write the numbers as a value on a part that can show "
            "text, one step per direction."
        )
    draw_map = drawings or {}
    floor_rules = FLOOR_48_CHAPTER if (text_min is not None and text_min > stage_.TEXT_MIN) else ""
    dir_rules = _chapter_direction_rules().replace("{floor_rules}", floor_rules)
    qc_block = f"\nQC's last report on these sentences:\n{qc_notes.strip()}\n" if qc_notes.strip() else ""
    aud_line = f"{w}\n" if (w := watching(audience, "\n")) else ""
    note_text = (
        f"This is a repair of your last answer for {label}. "
        f"Fix this lint finding while keeping the improvement your last answer made:\n{note.strip()}"
        if repair_of_last
        else note.strip()
    )

    fill = {
        "{scope}": label,
        "{n}": str(n),
        "{chapters}": str(len(plan.heads)),
        "{count}": str(old_count),
        "{count_desc}": count_desc,
        "{count_flex}": count_flex,
        "{change_rule}": change_rule,
        "{direction_rules}": dir_rules,
        "{members}": _member_lines(plan, draw_map),
        "{note}": note_text,
        "{qc_notes}": qc_block,
        "{chapter}": number_chapter_sentences(previous),
        "{plan}": story.plan_text(dataclasses.replace(plan, ways=())),
        AUDIENCE: aud_line,
    }
    prompt = taste.fill_prompt((PROMPTS / "sentences.md").read_text(), "chapter").replace("{audience}", AUDIENCE)
    for k, v in fill.items():
        prompt = prompt.replace(k, v)
    if "strong" in plan.ways:
        prompt += STRONG_LINE
    if warn:
        prompt += f"\n{warn}\n"

    pre_box: list[frozenset[tuple[str, str, int]]] = []

    def _get_preexisting() -> frozenset[tuple[str, str, int]]:
        if not pre_box:
            if preexisting is None:
                pre_box.append(frozenset())
            else:
                pre_box.append(preexisting())
        return pre_box[0]

    def _record_refusals(err: story.Refusal) -> None:
        if refusals_out is not None:
            refusals_out.extend(err.items)

    def _run_scoped_check(
        raw_answer: str,
        *,
        is_repair: bool,
        observed: list[story.Refusal] | None = None,
    ) -> tuple[story.Chapter, str]:
        try:
            spliced, new_count = splice_sentences(
                previous,
                k_start,
                k_end,
                raw_answer,
                words_only=words_only,
                allow_cue_only=repair_of_last,
            )
        except story.Refusal as err:
            _record_refusals(err)
            raise
        try:
            ch = kept(spliced, plan, n, request, pace=pace, text_min=text_min, check_word_count=False)
        except story.Refusal as err:
            with pause_deadline():
                pre = _get_preexisting()
            new_outside, _, actionable = partition_scoped_refusals(
                err, spliced, k_start, old_count, new_count, pre,
            )
            if new_outside:
                if refusals_out is not None:
                    refusals_out.extend(new_outside)
                summary = "; ".join(f"line {item.line}: {item.reason}" for item in new_outside)
                raise Declined(f"refusal outside {label} ({summary})", refusals=new_outside) from None
            _record_refusals(err)
            if actionable:
                raise story.Refusal.combine(list(actionable)) from None
            raise
        try:
            if is_repair and repair_validate is not None and observed is not None:
                with pause_deadline():
                    repair_validate(spliced, ch, plan, observed)
            elif validate is not None:
                with pause_deadline():
                    validate(spliced, ch, plan)
            return ch, spliced
        except story.Refusal as err:
            with pause_deadline():
                pre = _get_preexisting()
            new_outside, _, actionable = partition_scoped_refusals(
                err, spliced, k_start, old_count, new_count, pre,
            )
            if new_outside:
                if refusals_out is not None:
                    refusals_out.extend(new_outside)
                summary = "; ".join(f"line {item.line}: {item.reason}" for item in new_outside)
                raise Declined(f"refusal outside {label} ({summary})", refusals=new_outside) from None
            if not actionable:
                return ch, spliced
            if refusals_out is not None:
                refusals_out.extend(actionable)
            raise story.Refusal.combine(list(actionable)) from None

    def _check_first(raw_answer: str) -> tuple[story.Chapter, str]:
        return _run_scoped_check(raw_answer, is_repair=False)

    def _check_repair(raw_answer: str, observed: list[story.Refusal]) -> tuple[story.Chapter, str]:
        return _run_scoped_check(raw_answer, is_repair=True, observed=observed)

    repair_inst = (
        (
            f"Reply again with ONLY the replacement S lines and their > direction lines for {label} "
            "with that fixed, keeping every direction line as it is (a @cue may move to a word that "
            "still exists), nothing before or after them, or one line: CANNOT: <reason>."
        )
        if words_only
        else (
            f"Reply again with ONLY the replacement S lines and their > direction lines for {label} "
            "with that fixed, nothing before or after them, or one line: CANNOT: <reason>."
        )
    )
    what = f"ch{n} s{k_start}" if k_start == k_end else f"ch{n} s{k_start}-{k_end}"
    got = write(
        prompt,
        _check_first,
        _expect(350),
        what,
        log,
        on_line,
        record=record,
        prev_fault=prev_fault,
        repair_check=_check_repair if repair_validate is not None else None,
        hedge=hedge,
        overall_deadline=overall_deadline,
        max_repairs=max_repairs,
        repair_instruction=repair_inst,
    )
    return got and got[0]
