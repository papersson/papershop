"""The writers: model calls through the `claude` CLI, one prompt in, one answer out, read as it comes.

A process is started before its prompt is known (spawn and login cost 1 to 2 s), so a few wait in a
pool for each model in use. A slow call gets a second attempt beside it, and an answer the parser
refuses gets one repair turn from the same writer, which still holds its first answer.
Measurements: ~/drafts/studio-rewrite/spikes/model-calls.md and contract.md.
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import story

# Sonnet for plan and chapters: it ranked first of three for narration that sounds like a person
# (judge mean rank 2.1 against opus 3.4, haiku 5.0), and it is the one model that obeys thinking off.
MODEL = "sonnet"
LEAN = ["--system-prompt", "Reply with the requested text only.", "--tools", "", "--strict-mcp-config",
        "--disable-slash-commands", "--no-session-persistence", "--setting-sources", "",
        "--settings", '{"alwaysThinkingEnabled":false}']  # input 33,100 tokens to 610; no hooks or plugins
AHEAD = 3  # processes kept started per model: a plan, then its chapters, while more start (~200 MB each)
FIRST_TEXT, RATE = 8.0, 130  # sonnet thinks before it writes even told not to: first text 7-13 s, then 130 tokens/s
SLACK = 1.6  # a call this many times its expected length is stuck, not slow: start a second attempt
PROMPTS = Path(__file__).parent / "prompts"
EMPTY = tempfile.mkdtemp(prefix="writers-")  # nothing in the writer's directory to read


def start(model: str) -> subprocess.Popen:
    """A lean claude process waiting on stdin for its prompt."""
    return subprocess.Popen(
        ["claude", "-p", "--model", model, "--input-format", "stream-json", "--output-format", "stream-json",
         "--verbose", "--include-partial-messages", *LEAN], cwd=EMPTY, env={**os.environ, "MAX_THINKING_TOKENS": "0"},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


_pool: dict[str, list] = {}
_lock = threading.Lock()


def warm(model: str = MODEL, take: bool = False):
    """Keep AHEAD processes started for this model; with take, hand one over first."""
    with _lock:
        ready = _pool.setdefault(model, [])
        ready[:] = [p for p in ready if p.poll() is None]
        proc = ready.pop(0) if take and ready else start(model) if take else None
        ready.extend(start(model) for _ in range(AHEAD - len(ready)))
    return proc


@atexit.register
def _close():
    for p in (p for ready in _pool.values() for p in ready):
        p.kill()


class Writer:
    """One process, one conversation: a prompt, and perhaps one repair."""

    def __init__(self, model: str):
        self.proc, self.lines = warm(model, take=True), queue.Queue()
        threading.Thread(target=lambda: [self.lines.put(x) for x in self.proc.stdout] + [self.lines.put(b"")],
                         daemon=True).start()

    def say(self, text: str, on_line=None) -> tuple[str, dict]:
        t0, first, first_line, parts, line = time.monotonic(), None, None, [], ""
        self.proc.stdin.write((json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n").encode())
        self.proc.stdin.flush()
        while raw := self.lines.get():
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

    def close(self):
        self.proc.kill()  # a used process has nothing more to say; its exit flush takes 0.7 s


def ask(prompt: str, model: str = MODEL, on_line=None) -> str:
    """One prompt, one answer; on_line gets each complete line as it is written."""
    w = Writer(model)
    try:
        return w.say(prompt, on_line)[0]
    finally:
        w.close()


def write(prompt: str, check, deadline: float, what: str, log, on_line=None, model: str = MODEL):
    """check(text) -> result, or a story.Refusal. Returns (result, text). A second attempt starts if
    the first has not finished well by the deadline, and the first to finish well is taken. on_line
    sees the first attempt's lines as they come; if the text taken differs, its lines follow after."""
    done, started, writers, live = queue.Queue(), time.time(), [], []

    def attempt(n):
        w, t = Writer(model), time.time()
        writers.append(w)
        try:
            text, timing = w.say(prompt, on_line if n == 1 else None)
            if n == 1:
                live.append(text)
            entry = {"what": what, "attempt": n, "started": round(t - started, 2), **timing}
            try:
                out = check(text)
            except story.Refusal as r:
                entry["refused"] = str(r)
                log(entry)
                text, timing = w.say(f"The parser refused your answer at {r}. Write the whole answer again with only "
                                     "that fixed and everything else kept as it was, in the same format, nothing "
                                     "before or after it.")
                entry = {"what": what, "attempt": n, "repair": True, "started": round(t - started, 2), **timing}
                try:
                    out = check(text)
                except story.Refusal as again:
                    again.text = text  # what was written, for whoever reports the failure
                    raise
            done.put((n, out, text, entry))
        except Exception as e:  # a refused repair or a dead process: the other attempt may still do well
            done.put((n, e, None, {"what": what, "attempt": n, "failed": str(e)}))
        finally:
            w.close()

    threading.Thread(target=attempt, args=(1,), daemon=True).start()
    running, failure = 1, None
    try:
        first = done.get(timeout=deadline)
    except queue.Empty:
        threading.Thread(target=attempt, args=(2,), daemon=True).start()
        running, first = 2, done.get()
    while True:
        n, out, text, entry = first
        running -= 1
        if text is not None:
            log({**entry, "won": True})
            for w in writers:  # the slower attempt is still writing, and paying for it
                w.close()
            if on_line and text not in live[:1]:
                for line in text.split("\n"):
                    on_line(line)
            return out, text
        log(entry)
        failure = out
        if not running:
            raise failure
        first = done.get()


def _expect(tokens: int) -> float:
    return SLACK * (FIRST_TEXT + tokens / RATE)


def plan(request: str, minutes: int, source: str | None = None, log=print, on_line=None):
    """The plan for a film, and its text. source is the text the request came with (code, a page)."""
    src = f"\nThe request came with this source:\n{source}\n" if source else ""
    prompt = (PROMPTS / "plan.md").read_text().replace("{minutes}", str(minutes)).replace(
        "{chapters}", str(minutes)).replace("{request}", request).replace("{source}", src)
    # a plan is about 450 tokens and 70 more per chapter (the spike's outlines: 430-800)
    return write(prompt, lambda t: story.parse_plan(t, minutes), _expect(450 + 70 * minutes), "plan", log, on_line)


def chapter(plan: story.Plan, n: int, log=print, on_line=None):
    """Chapter n of the plan, and its text. on_line sees each line as it is written, as in plan()."""
    last, many = len(plan.heads), len(plan.heads) > 1
    fill = {
        "{others}": "Other writers are writing the other chapters right now from the same plan. " if many else "",
        "{opening}": "Your first sentence shows one concrete thing on a nearly empty screen and says one plain "
                     "thing about it; the thing moves on the word that names it. Do not open with \"Here's\", "
                     "\"Here are\", \"This is\", \"Imagine\" or a question." if n == 1 else
                     f"Pick up where chapter {n - 1} left off, on its closing picture, without recapping it.",
        "{ending}": "End on the picture that sums the mechanism up, and stop. The last sentence says what happened "
                    "to the example, not what is on screen, and is no moral, lesson or recap." if n == last else
                    "End on your closing picture; the next chapter goes on from there.",
        "{members}": "\n".join(
            [f"  {m.id}: poses {', '.join(m.poses)}; places others can go: {', '.join(m.parts)}" for m in plan.cast.values()] +
            [f"  {c.id}: a code block of {len(c.lines)} lines; it can type and mark" for c in plan.code.values()]),
        "{n}": str(n), "{chapters}": str(last), "{point}": plan.heads[n - 1].point,
        "{plan}": story.plan_text(plan),  # last, so nothing in it is taken for a placeholder
    }
    prompt = (PROMPTS / "chapter.md").read_text()
    for k, v in fill.items():
        prompt = prompt.replace(k, v)
    # a chapter is about 160 spoken words and their changes: 700-900 tokens
    return write(prompt, lambda t: story.parse_chapter(t, plan, n), _expect(900), f"ch{n}", log, on_line)
