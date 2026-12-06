"""The writers: model calls through the `claude` CLI, one prompt in, one answer out, read as it comes.

A process is started before its prompt is known (spawn and login cost 1 to 2 s), so a few wait in a
pool for each model in use. A slow call gets a second attempt beside it, and an answer the parser
refuses gets one repair turn from the same writer, which still holds its first answer.
Measurements: ~/drafts/studio-rewrite/spikes/model-calls.md and contract.md.
"""
from __future__ import annotations

import atexit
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
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, TypedDict

from . import cast, figure, story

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
    if _empty is None:
        with _empty_lock:
            if _empty is None:
                _empty = tempfile.mkdtemp(prefix="writers-")  # nothing in the writer's directory to read
    return _empty


def start(model: str) -> subprocess.Popen:
    """A lean claude process waiting on stdin for its prompt."""
    return subprocess.Popen(
        ["claude", "-p", "--model", model, "--input-format", "stream-json", "--output-format", "stream-json",
         "--verbose", "--include-partial-messages", *LEAN], cwd=_empty_dir(), env={**os.environ, "MAX_THINKING_TOKENS": "0"},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


_pool: dict[str, list] = {}
_owned: list = []  # every process started, the pool's and the ones taken, so the exit hook ends them all
_lock = threading.Lock()


def warm(model: str = MODEL, take: bool = False):
    """Keep AHEAD processes started for this model; with take, hand one over first."""
    with _lock:
        ready = _pool.setdefault(model, [])
        ready[:] = [p for p in ready if p.poll() is None]
        proc = ready.pop(0) if take and ready else start(model) if take else None
        ready.extend(start(model) for _ in range(AHEAD - len(ready)))
        _owned[:] = [p for p in _owned if p.poll() is None] + [p for p in [proc, *ready] if p and p not in _owned]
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
def _close():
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

    def __init__(self, model: str):
        self.proc, self.lines = warm(model, take=True), queue.Queue()
        threading.Thread(target=lambda: [self.lines.put(x) for x in self.proc.stdout] + [self.lines.put(b"")],
                         daemon=True).start()

    def say(self, text: str, on_line: Callable[[str], object] | None = None) -> tuple[str, Timing]:
        t0, first, first_line, parts, line = time.monotonic(), None, None, [], ""
        self.proc.stdin.write((json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n").encode())
        self.proc.stdin.flush()
        while raw := self._next():
            if not raw.strip():
                continue
            m = json.loads(raw)
            if m["type"] == "stream_event" and m["event"].get("delta", {}).get("type") == "text_delta":
                first = first or time.monotonic() - t0
                parts.append(m["event"]["delta"]["text"])
                *done, line = (line + parts[-1]).split("\n")
                first_line = first_line or (done and time.monotonic() - t0) or None
                for d in done if on_line else ():
                    on_line(d)
            elif m["type"] == "result":
                if m.get("is_error"):
                    raise RuntimeError(f"claude: {m.get('result')}")
                if line and on_line:
                    on_line(line)
                return "".join(parts), {"first_text": first, "first_line": first_line, "done": time.monotonic() - t0,
                                        "tokens": m.get("usage", {}).get("output_tokens")}
        raise RuntimeError(f"claude exited before answering (code {self.proc.wait()})")

    def _next(self) -> bytes:
        try:
            return self.lines.get(timeout=SILENT)
        except queue.Empty:
            raise RuntimeError(f"claude wrote nothing for {SILENT:.0f} s") from None

    def close(self):
        self.proc.kill()  # a used process has nothing more to say; its exit flush takes 0.7 s
        self.proc.wait()  # reaped, not left a zombie


_last_timing = threading.local()


def ask(prompt: str, model: str = MODEL, on_line: Callable[[str], object] | None = None) -> str:
    """One prompt, one answer; on_line gets each complete line as it is written."""
    w = Writer(model)
    try:
        text, timing = w.say(prompt, on_line)
        _last_timing.value = timing
        return text
    finally:
        w.close()


def ask_timed(
    prompt: str,
    model: str = MODEL,
    on_line: Callable[[str], object] | None = None,
) -> tuple[str, Timing]:
    """Call `ask` and return `(text, timing)`, preserving `Writer.say` timing without changing `ask`'s return value."""
    _last_timing.value = None
    t0 = time.monotonic()
    text = ask(prompt, model) if on_line is None else ask(prompt, model, on_line)
    timing: Timing | None = getattr(_last_timing, "value", None)
    _last_timing.value = None
    if timing is None:
        return text, {"first_text": None, "first_line": None, "done": time.monotonic() - t0, "tokens": None}
    return text, timing


def write[T](
    prompt: str,
    check: Callable[[str], T],
    deadline: float,
    what: str,
    log: Callable[[dict[str, object]], object],
    on_line: Callable[[str], object] | None = None,
    model: str = MODEL,
    record: AttemptRecordFn | None = None,
) -> tuple[T, str]:
    """check(text) -> result, or a story.Refusal. Returns (result, text). A second attempt starts if
    the first has not finished well by the deadline, and the first to finish well is taken. on_line
    sees the first attempt's lines as they come; if the text taken differs, its lines follow after,
    so a caller acting on a line can tell the lines taken from the ones streamed."""
    done: queue.Queue[tuple[int, T | Exception, str | None, dict[str, object]]] = queue.Queue()
    started, writers, live, over, lock = time.time(), [], [], threading.Event(), threading.Lock()
    winner: list[int] = []
    winner_record_done: dict[int, threading.Event] = {}
    end = time.monotonic() + TRIES * deadline

    def attempt(n: int) -> None:
        w, t = None, time.time()
        try:
            w = Writer(model)
            with lock:
                if over.is_set():  # the other attempt won while this one was starting
                    return
                writers.append(w)
            heard = on_line and (lambda line: over.is_set() or on_line(line))  # nothing after the winner
            text, timing = w.say(prompt, heard if n == 1 else None)
            if n == 1:
                live.append(text)
            entry: dict[str, object] = {"what": what, "attempt": n, "started": round(t - started, 2), **timing}
            repaired = False
            try:
                out = check(text)
            except Declined:
                if record is not None:
                    _track_record(
                        record,
                        attempt=n, repair=False, accepted=False, taken=False,
                        refusals=(), text=text, tokens=timing["tokens"], seconds=timing["done"],
                    )
                raise
            except story.Refusal as r:
                if record is not None:
                    _track_record(
                        record,
                        attempt=n, repair=False, accepted=False, taken=False,
                        refusals=r.items, text=text, tokens=timing["tokens"], seconds=timing["done"],
                    )
                entry["refused"] = str(r)
                log(entry)
                text, timing = w.say(f"The parser refused your answer at {r}. Write the whole answer again with only "
                                     "that fixed and everything else kept as it was, in the same format, nothing "
                                     "before or after it.")
                repaired = True
                entry = {"what": what, "attempt": n, "repair": True, "started": round(t - started, 2), **timing}
                try:
                    out = check(text)
                except Declined:
                    if record is not None:
                        _track_record(
                            record,
                            attempt=n, repair=True, accepted=False, taken=False,
                            refusals=(), text=text, tokens=timing["tokens"], seconds=timing["done"],
                        )
                    raise
                except story.Refusal as again:
                    if record is not None:
                        _track_record(
                            record,
                            attempt=n, repair=True, accepted=False, taken=False,
                            refusals=again.items, text=text, tokens=timing["tokens"], seconds=timing["done"],
                        )
                    again.text = text  # what was written, for whoever reports the failure
                    raise
            rec_done: threading.Event | None = None
            with lock:
                taken = not winner and not over.is_set()
                if taken:
                    winner.append(n)
                    if record is not None:
                        rec_done = threading.Event()
                        winner_record_done[n] = rec_done
                        with _pending_records_lock:
                            _pending_records.add(rec_done)
                    done.put((n, out, text, entry))
                elif record is not None:
                    rec_done = threading.Event()
                    with _pending_records_lock:
                        _pending_records.add(rec_done)
            if record is not None:
                _track_record(
                    record,
                    attempt=n, repair=repaired, accepted=True, taken=taken,
                    refusals=(), text=text, tokens=timing["tokens"], seconds=timing["done"],
                    done_event=rec_done,
                )
        except Exception as e:  # a refused repair or a dead process: the other attempt may still do well
            done.put((n, e, None, {"what": what, "attempt": n, "failed": str(e)}))
        finally:
            if w:
                w.close()

    def stop() -> None:
        with lock:
            over.set()
            for w in writers:  # the slower attempt is still writing, and paying for it
                w.close()

    threading.Thread(target=attempt, args=(1,), daemon=True).start()
    running = 1
    try:
        first = done.get(timeout=deadline)
    except queue.Empty:
        threading.Thread(target=attempt, args=(2,), daemon=True).start()
        running, first = 2, None
    while True:
        try:
            n, out, text, entry = first or done.get(timeout=max(0.0, end - time.monotonic()))
        except queue.Empty:
            stop()
            raise TimeoutError(f"{what}: no answer the parser takes in {TRIES * deadline:.0f} s") from None
        running, first = running - 1, None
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
        if not running:
            assert isinstance(out, Exception)
            raise out


def _expect(tokens: int) -> float:
    return SLACK * (FIRST_TEXT + tokens / RATE)


def audience_of(text: str | None) -> str | None:
    """An audience as given, trimmed; one with no letter or digit in it is no audience."""
    return text.strip() if text and any(ch.isalnum() for ch in text) else None


def watching(audience: str | None, before: str = "") -> str:
    """The film's audience as a writer is told it; nothing at all without one."""
    if not (audience := audience_of(audience)):
        return ""
    end = "" if audience[-1] in ".!?" else "."
    return (f"{before}Who will watch: {audience}{end} Use the words they use for their own work, without "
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
) -> tuple[story.Plan, str]:
    """The plan for a film, and its text. source is the text the request came with (code, a page). warn: one
    sentence naming what an earlier writer was refused for (make.once_more), added at the end."""
    src = f"\nThe request came with this source:\n{source}\n" if source else ""
    prompt = (PROMPTS / "plan.md").read_text().replace("{audience}", AUDIENCE).replace("{minutes}", str(minutes)).replace(
        "{chapters}", str(minutes)).replace("{request}", request).replace("{source}", src).replace(
        AUDIENCE, watching(audience, "\n")) + (f"\n{warn}\n" if warn else "")
    # a plan is about 450 tokens and 70 more per chapter (the spike's outlines: 430-800)
    check = lambda t: (story.parse_plan(look_named(no_ways(t), request), minutes), look_named(no_ways(t), request))
    got = (
        write(prompt, check, _expect(450 + 70 * minutes), "plan", log, on_line, record=record)
        if record is not None
        else write(prompt, check, _expect(450 + 70 * minutes), "plan", log, on_line)
    )
    return got and got[0]  # the plan and its text with the look named


STRONG_LINE = ("\nEvery thing a sentence is about is named in that sentence's changes (a pose, a point, a move, a "
               "value), because on the stage whatever a sentence's changes do not name is pushed far back while it is "
               "spoken; a figure is drawn as always.\n")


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


def named_look(plan: story.Plan, text: str, minutes: int, request: str | None = None):
    """The plan with its look line as it is kept (cast.look_line): the look the writer named, or the one its title
    picks where it named none. plan.txt then names the film's look, and the film keeps it whatever the defaults
    become."""
    line = cast.look_line(plan.title, plan.look, request)
    if line == plan.look:
        return plan, text
    text = re.sub(r"^L .*$", lambda _: f"L {line}", text, count=1, flags=re.M)
    return story.parse_plan(text, minutes, {f.id: f.source for f in plan.figures.values()}), text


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
) -> tuple[story.Chapter, str]:
    """Chapter n of the plan, and its text. on_line sees each line as it is written, as in plan(). The
    request is what the viewer asked, in their words; the narration names it (story.check_request). With
    `grow` (a redo's note on a film with a figure), the writer may name parts a figure does not have yet
    (growing), and is shown the chapter's `previous` version, which the note is on; keep(text, chapter, plan)
    may refuse what the answer lost of it (make.keeper). `pace` scales the target word counts to the film's voice."""
    last, many, asked = len(plan.heads), len(plan.heads) > 1, story.request_words(request)
    _, (prompt_lo, prompt_hi), beat_limit = story.word_limits(pace)
    fill = {
        "{words}": f"{prompt_lo} to {prompt_hi}",
        "{beat_words}": str(beat_limit),
        "{others}": "Other writers are writing the other chapters right now from the same plan. " if many else "",
        "{opening}": "Your first sentence shows one concrete thing on a nearly empty screen and says one plain "
                     "thing about it; the thing moves on the word that names it. Do not open with \"Here's\", "
                     "\"Here are\", \"This is\", \"Imagine\" or a question." if n == 1 else
                     f"Pick up where chapter {n - 1} left off, on its closing picture, without recapping it.",
        "{ending}": "End on the picture that sums the mechanism up, and stop. The last sentence says what happened "
                    "to the example, not what is on screen, and is no moral, lesson or recap." if n == last else
                    "End on your closing picture; the next chapter goes on from there.",
        "{members}": "\n".join(
            [f"  {m.id}: poses {', '.join(m.poses)}; places others can go: {', '.join(m.parts)}" for m in plan.cast.values()
             if m.id not in plan.screens] +
            [f"  {m.id}: a screen ({plan.screens[m.id].app}); its parts, each one pointed at with {m.id}.part, and typed into "
             f"with {m.id}.part (value), the value up to {story.SCREEN_VALUE} characters and kept there: {', '.join(m.parts)}"
             for m in plan.cast.values() if m.id in plan.screens] +
            [f"  {c.id}: a code block of {len(c.lines)} lines; it can type and mark" for c in plan.code.values()] +
            [figure_lines(f) for f in plan.figures.values()]),
        "{n}": str(n), "{chapters}": str(last), "{point}": plan.heads[n - 1].point,
        "{asked}": f"In your first beat, say {'at least two' if len(asked) > 2 else 'one'} of these words "
                   f"from it, as they are written there: {', '.join(asked)}."
                   if n == 1 and asked else "",
        "{request}": request or plan.title,  # after the placeholders above, so a brace in the request is left alone
        "{plan}": story.plan_text(dataclasses.replace(plan, ways=())),  # last, so nothing in it is taken for a placeholder
        AUDIENCE: watching(audience, " " if n == 1 and asked else ""),
    }
    prompt = (PROMPTS / "chapter.md").read_text().replace("{audience}", AUDIENCE)
    for k, v in fill.items():
        prompt = prompt.replace(k, v)
    if "strong" in plan.ways:  # the one thing a chapter's writer is told of the ways: what is not named goes far back
        prompt += STRONG_LINE
    if grow and plan.figures:
        prompt += GROW_LINE.format(most=figure.MOST_NEW, ids=" or ".join(plan.figures))
        others = [m for m in [*plan.cast, *plan.code] if m not in plan.figures]
        if others:
            prompt += (f"The figure does not draw {', '.join(others)}: each is a member of its own, on screen in beats "
                       "of its own, and the chapter uses each of them.\n")
        if previous:
            prompt += f"\nThe last version of this chapter, which the note is on; keep what the note does not ask to change:\n{previous.strip()}\n"
    if warn:  # the last fresh writer: what the one before it was refused for (make.once_more)
        prompt += f"\n{warn}\n"
    # a chapter is about 160 spoken words and their changes: 700-900 tokens
    check = ((lambda t: growing(t, plan, n, request, keep, pace=pace)) if grow and plan.figures
             else (lambda t: kept(t, plan, n, request, pace=pace)))
    if record is not None:
        return write(prompt, check, _expect(900), f"ch{n}", log, on_line, record=record)
    return write(prompt, check, _expect(900), f"ch{n}", log, on_line)


def figure_lines(f) -> str:
    """A figure as a chapter's writer is told it: its verbs, and each part by its name with what it is."""
    v = (f"{f.id}.show a, b; {f.id}.hide a; {f.id}.quiet a; {f.id}.look a, b (at most {figure.LOOK_MOST}); "
         f"{f.id}.draw line; {f.id}.move part -> place (or -> home); {f.id}.tint part accent; {f.id}.write text (new words)")
    return (f"  {f.id}: a figure, the whole frame drawn for one idea ({f.stands_for}). A beat whose changes name it shows "
            f"it and nothing else, so give the other members beats of their own; at most {story.FIGURE_CHANGES} of its "
            f"changes a sentence. Its changes: {v}, each optionally ending in slowly. Its parts, by these names "
            "exactly, and nothing else:\n" + "\n".join(f"    {x}" for x in figure.inventory(f)))


GROW_LINE = ("\nKeep every line of the last version below that the note does not ask to change, word for word, its "
             "changes and their @words too. A sentence may carry up to three changes, so keep a look beside a new draw. "
             "Use the figure's parts as they are: a note about the words needs no new part. Only if the note asks for "
             "something {ids} does not show, name it as a new part in your changes, lower_snake, "
             "and a drawer adds it to the figure after you, leaving every part it has as it is: a new line comes in with "
             "{ids}.draw new_name; anything else new, a text too, starts unseen and comes in with {ids}.show new_name on "
             "the sentence it appears, and a new text's words change later with {ids}.write new_name (new words). Name a "
             "new part only for what the figure does not have, never an old part under a new name, and at most {most} "
             "new parts in all.\n"
             "A figure holds only lines, shapes and one-line texts in the film's colours, which appear, leave, go quiet, "
             "are looked at, drawn along their length, moved to a place, tinted or rewritten. It holds no photo or "
             "image, no second picture or diagram, no motion beyond those (nothing spins, flows or plays), no sound. "
             "If the note asks only for what it cannot hold, answer with one line and nothing else: CANNOT <what the "
             "note asks> | <why the film cannot show it>. If part of it is possible, do that part, and after the "
             "chapter add one line: LEFT <what was left out> | <why>.\n")

ASIDES = ("CANNOT", "LEFT")  # a writer's lines to the caller, after the chapter: never part of it


class Declined(Exception):
    """A writer's one line saying the note asks for what the film cannot hold."""


def asides(text: str) -> tuple[str, dict[str, list[str]]]:
    """A writer's answer as its chapter and its lines to the caller (CANNOT, LEFT), each kind in order; one that
    says nothing after its word is dropped."""
    said = {k: [] for k in ASIDES}
    body = []
    for line in text.splitlines():
        k = line.split(" ", 1)[0]
        if k not in said:
            body.append(line)
        elif k == "CANNOT" or line[len(k):].strip(" |"):
            said[k].append(line[len(k):].strip())
    return "\n".join(body).strip("\n") + "\n", said


def growing(text: str, plan: story.Plan, n: int, request: str = "", keep=None, pace: float = 1.0) -> story.Chapter:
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
    stand_in = stand_ins(plan, new)
    ch = kept(text, stand_in, n, request, excuse=frozenset(p for v in new.values() for p in v), pace=pace)
    if keep:
        keep(text, ch, stand_in)
    return ch


def stand_ins(plan: story.Plan, new: dict) -> story.Plan:
    """The plan with each figure that is to grow given stand-ins for its new parts (figure.stubbed)."""
    look = cast.look(plan) if new else None
    return dataclasses.replace(plan, figures={**plan.figures, **{
        fid: figure.stubbed(plan.figures[fid], names, look) for fid, names in new.items()}})


def kept(text: str, plan: story.Plan, n: int, request: str = "", excuse=frozenset(), pace: float = 1.0) -> story.Chapter:
    """Chapter n as the parser takes it from a writer. A member of a one-chapter film's plan that the chapter
    does not use is no refusal: the film leaves it out (make.chapter, story.trimmed), unless that leaves
    too few, and then the writer is told to use it. `excuse`: parts not drawn yet (story.parse_chapter)."""
    ch = story.parse_chapter(text, plan, n, request, idle=False, excuse=excuse,
                             **({} if pace == 1.0 else {"pace": pace}))
    if len(plan.heads) == 1:
        try:
            story.trimmed(plan, [story.named(ch)])
        except story.Refusal as r:
            raise story.Refusal(len(text.splitlines()), r.reason, r.id) from None
    return ch
