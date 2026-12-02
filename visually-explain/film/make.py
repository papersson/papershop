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
import dataclasses
import json
import os
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import cast, folder, screens, sound, story, words, writers
from .folder import Folder
from .pictures import frames, stage

DRAWER, STANDBY = "opus", "sonnet"  # opus draws best; sonnet is the second attempt for a late drawing
LATE = 25.0  # s: an opus drawing takes 15 to 22 s, so one still going at 25 is stuck, not slow
DRAWING = (Path(__file__).parent / "prompts" / "drawing.md").read_text()


def say(line: str) -> None:
    print(line, flush=True)


def log(entry) -> None:
    print(json.dumps(entry) if isinstance(entry, dict) else entry, file=sys.stderr, flush=True)


class Film:
    """What one film's steps share: its folder, its clock, its drawings, the voice and the cores."""

    def __init__(self, root: Path):
        self.f, self.steps, self.drawings = Folder(root), {}, {}
        self.plan, self.look = None, None
        self.cores = asyncio.Semaphore(1)  # a render fills every core: one at a time, so the first chapter is first
        # Sentences wait here, chapter 1's first, and only as many go to the pool as it has workers: a later
        # chapter's sentences never queue in the pool ahead of an earlier one's.
        self.sentences, self.said = asyncio.PriorityQueue(), {}
        self.voices = [asyncio.ensure_future(self._voice()) for _ in range(words.WORKERS)]

    async def step(self, name: str, work, after=()):
        start = time.monotonic()
        try:
            return await work
        finally:
            self.steps[name] = (start, time.monotonic(), list(after))
            self.f.time(name, start, self.steps[name][1], self.steps[name][2])

    def waited_on(self, last: str) -> str:
        """Back from the last step, always through what it waited for longest; the longest step on that path."""
        path, name = [], last
        while name in self.steps:
            path.append(name)
            name = max((a for a in self.steps[name][2] if a in self.steps), key=lambda a: self.steps[a][1], default=None)
        took = lambda s: self.steps[s][1] - self.steps[s][0]
        worst = max(path, key=took)
        return (f"the film waited longest on {worst}: {took(worst):.1f} s of {self.steps[last][1] - self.f.t0:.1f} s "
                f"(path: {' < '.join(path)})")

    def say(self, n: int, text: str) -> asyncio.Future:
        """The sentence spoken, once however often it is asked for: a repaired chapter's lines come again,
        and only the sentences that changed are new."""
        if text not in self.said:
            self.said[text] = asyncio.get_running_loop().create_future()
            self.sentences.put_nowait((n, len(self.said), text, self.said[text]))
        return self.said[text]

    def line(self, n: int, line: str) -> None:
        """A line of chapter n as it is written: a sentence goes to the voice at once."""
        if line.startswith("S "):
            self.say(n, story.unmarked(line[2:].strip()))

    async def _voice(self):
        while True:
            *_, text, done = await self.sentences.get()
            try:
                done.set_result(await asyncio.to_thread(words.speak, text, story.split_words(text), self.f.cache / "voice"))
            except Exception as e:
                done.set_exception(e)

    def draw(self, member: story.Member, plan: story.Plan, text: str | None = None) -> None:
        """Start member's drawing, unless one of exactly this cast line and look is under way (a repaired plan's
        unchanged lines keep their drawing; one started from a losing attempt's lines is never taken). With
        text, the drawing is compiled from it instead."""
        if (member, plan.look) not in self.drawings:
            if member.id in plan.screens:  # a screen is typeset from its own lines: nobody draws it
                sc = plan.screens[member.id]
                work = asyncio.to_thread(lambda: ("\n".join(sc.source) + "\n", screens.drawing(sc)))
            else:
                work = (drawing(self.f, member, plan) if text is None
                        else asyncio.to_thread(lambda: (text, self.f.drawing(text, member))))
            self.drawings[member, plan.look] = asyncio.ensure_future(self.step(f"draw {member.id}", work))

    async def cast_of(self, ids) -> dict[str, tuple[str, cast.Drawing]]:
        got = dict(zip(ids, await asyncio.gather(*(self.drawings[self.plan.cast[i], self.plan.look] for i in ids))))
        for i, (text, _) in got.items():
            if not (self.f / f"cast/{i}.txt").exists() or (self.f / f"cast/{i}.txt").read_text() != text:
                self.f.write(f"cast/{i}.txt", text)
        return got


async def drawing(f: Folder, m: story.Member, plan: story.Plan) -> tuple[str, cast.Drawing]:
    prompt = f"{DRAWING}\n\n{cast.brief(m, plan)}"
    attempt = lambda model: asyncio.ensure_future(asyncio.to_thread(
        lambda: (text := writers.ask(prompt, model), f.drawing(text, m))))
    tries = [attempt(DRAWER)]
    done, _ = await asyncio.wait(tries, timeout=LATE)
    if not done or tries[0].exception():
        tries.append(attempt(STANDBY))
    error = None
    for next_done in asyncio.as_completed(tries):  # the first good drawing wins
        try:
            return await next_done
        except Exception as e:
            log({"what": f"draw {m.id}", "failed": str(e)})
            error = e
    raise RuntimeError(f"no drawing of {m.id}: {error}")


class Reading:
    """The plan as it is written: each cast line starts its member's drawing at once."""

    def __init__(self, film: Film):
        self.film, self.one, self.cast = film, {}, {}

    def line(self, line: str) -> None:
        tag, body = line[:1], line[2:].strip()
        if tag in "TRXL" and line[1:2] == " ":
            self.one[tag] = body
        f = [x.strip() for x in body.split("|")]
        if tag != "C" or len(f) != 5 or len(self.one) < 4:
            return  # what the parser would refuse is left to it
        split = lambda s: tuple(x.strip() for x in s.split(",") if x.strip())
        m = story.Member(f[0], f[1], split(f[2]), split(f[3]), f[4])
        self.cast[m.id] = m
        # Members not yet read are missing from this brief: the drawing cannot wait for them.
        self.film.draw(m, story.Plan(self.one["T"], self.one["R"], self.one["X"], self.one["L"], dict(self.cast), {}, ()))


def once_more(call, what: str):
    """A refused repair gets one fresh writer: a film is not lost to one bad answer."""
    try:
        return call()
    except story.Refusal as r:
        log({"what": what, "refused after repair": str(r)})
        return call()


async def check_facts(plan: story.Plan, chapter: story.Chapter) -> story.Chapter:
    """The fact pass goes here, between writing and speaking, beside the drawings (not built yet)."""
    return chapter


async def chapter(film: Film, n: int, write, fresh: bool = True) -> tuple[story.Chapter, Path]:
    """Chapter n from its writing to its own playable file. write() -> (Chapter, text), in a thread."""
    ch, text = await film.step(f"ch{n} write", asyncio.to_thread(write), ["plan"])
    if fresh:
        film.f.write(f"ch{n}.txt", text)
    ch = await check_facts(film.plan, ch)
    ids = sorted(story.named(ch) & set(film.plan.cast))
    said = asyncio.gather(*(film.say(n, s.text) for s in ch.sentences))
    spoken, got = await asyncio.gather(film.step(f"ch{n} speak", said, [f"ch{n} write"]),
                                       film.step(f"ch{n} cast", film.cast_of(ids), [f"draw {i}" for i in ids]))
    k = folder.key(story.plan_text(film.plan), str(n), text, *(got[i][0] for i in ids),
                   *(film.plan.figures[f].source for f in sorted(set(ch.figures) - {""})))  # a figure's drawing too
    entry = film.f.cached_chapter(k) or await assemble(film, n, ch, {i: d for i, (_, d) in got.items()}, spoken, k)
    if fresh or not (film.f / f"ch{n}.mp4").exists():
        await film.step(f"ch{n} file", asyncio.to_thread(frames.join, [entry / "pic.mp4"], [entry / "sound.m4a"],
                                                         film.f / f"ch{n}.mp4"), [f"ch{n} frames", f"ch{n} audio"])
    return ch, entry


async def assemble(film: Film, n: int, ch, drawings, spoken, k: str) -> Path:
    """Stage, then the picture and the sound at once, into a cache entry."""
    tl = await film.step(f"ch{n} stage", asyncio.to_thread(stage.stage, ch, film.plan, drawings, spoken, film.look),
                         [f"ch{n} speak", f"ch{n} cast"])
    work = film.f.begin_chapter(k)

    async def picture():
        async with film.cores:
            await asyncio.to_thread(frames.render, tl, drawings, work / "pic.mp4")

    def audio():
        mix, fx = sound.track(tl, spoken)
        np.save(work / "fx.npy", fx)
        frames.encode_audio(mix, work / "sound.m4a")

    await asyncio.gather(film.step(f"ch{n} frames", picture(), [f"ch{n} stage"]),
                         film.step(f"ch{n} audio", asyncio.to_thread(audio), [f"ch{n} stage"]))
    return film.f.commit_chapter(work, k, {
        "frames": frames.frame_count(tl), "keys": list(tl.keys),
        "sentences": [{"text": s.text, "start": a, "end": b, "introduces": list(s.introduces)}
                      for s, (a, b) in zip(ch.sentences, tl.sentences)]})


async def finish(film: Film, entries: list[Path]) -> None:
    path = await film.step("film", asyncio.to_thread(folder.deliver, film.f, entries, [h.point for h in film.plan.heads]),
                           [f"ch{k} file" for k in range(1, len(entries) + 1)])
    say(f"film {path}")
    log(film.waited_on("film"))


def warm() -> None:
    """Start what takes long to start before anything is known: writers for the plan, the chapters and
    the drawings, and the voice pool (13 s cold)."""
    writers.warm()
    writers.warm(DRAWER)
    threading.Thread(target=words.start, daemon=True).start()


async def make(request: str, minutes: int, out: Path, source: str | None = None) -> None:
    warm()
    film, loop = Film(out), asyncio.get_running_loop()
    reading = Reading(film)
    on_line = lambda line: loop.call_soon_threadsafe(reading.line, line)
    heard = lambda n: lambda line: loop.call_soon_threadsafe(film.line, n, line)
    film.plan, text = await film.step("plan", asyncio.to_thread(
        once_more, lambda: writers.plan(request, minutes, source, log=log, on_line=on_line), "plan"))
    film.f.write("plan.txt", text)
    for f in film.plan.figures.values():  # a figure's drawing is kept beside the cast's, as it was given
        film.f.write(f"cast/{f.id}.svg", f.source)
    for m in film.plan.cast.values():
        film.draw(m, film.plan)
    film.look = cast.look(film.plan)
    write = lambda n: lambda: once_more(
        lambda: writers.chapter(film.plan, n, log=log, on_line=heard(n), request=request), f"ch{n}")
    tasks = [asyncio.ensure_future(chapter(film, n, write(n))) for n in range(1, len(film.plan.heads) + 1)]
    await tasks[0]
    say(f"first {film.f / 'ch1.mp4'}")
    done = await asyncio.gather(*tasks)
    if len(done) > 1:
        try:
            story.check_cast(film.plan, [story.named(ch) for ch, _ in done])
        except story.Refusal as r:  # an idle member costs a drawing nobody sees, not the film
            log({"what": "cast", "refused": r.reason})
        try:
            story.check_request(request, [ch for ch, _ in done])
        except story.Refusal as r:  # the chapter writers were told; a whole film is not written again for this
            log({"what": "request", "refused": r.reason})
    await finish(film, [e for _, e in done])


async def redo(root: Path, n: int, note: str | None) -> None:
    """Chapter n written again (with the note to its writer), and every other chapter reused as it is."""
    warm()
    film = Film(root)
    plan = film.plan = film.f.plan()
    if not 1 <= n <= len(plan.heads):
        raise SystemExit(f"redo: the film has chapters 1 to {len(plan.heads)}, not {n}")
    for m in plan.cast.values():
        drawn = film.f / f"cast/{m.id}.txt"
        film.draw(m, plan, drawn.read_text() if drawn.exists() else None)
    film.look = cast.look(plan)
    ask = note or "write it again afresh, in other words than before"
    noted = dataclasses.replace(plan, heads=tuple(
        dataclasses.replace(h, point=f"{h.point} (A note on the last version, to act on: {ask})") if h.n == n else h
        for h in plan.heads))

    def kept(k):
        t = (film.f / f"ch{k}.txt").read_text()
        return lambda: (story.parse_chapter(t, plan, k), t)

    loop = asyncio.get_running_loop()
    heard = lambda line: loop.call_soon_threadsafe(film.line, n, line)
    done = await asyncio.gather(*(
        chapter(film, k, (lambda: once_more(lambda: writers.chapter(noted, n, log=log, on_line=heard), f"ch{n}"))
                if k == n else kept(k),
                fresh=k == n) for k in range(1, len(plan.heads) + 1)))
    await finish(film, [e for _, e in done])


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="film", description="A narrated explainer film from one sentence.")
    sub = p.add_subparsers(dest="command", required=True)
    m = sub.add_parser("make")
    m.add_argument("--request", required=True)
    m.add_argument("--minutes", type=float, required=True)
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--source", type=Path)
    r = sub.add_parser("redo")
    r.add_argument("--film", type=Path, required=True)
    r.add_argument("--chapter", type=int, required=True)
    r.add_argument("--note")
    a = p.parse_args(argv)

    async def run():
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(96))  # sentences, calls, drawings
        if a.command == "make":
            source = a.source.read_text(errors="replace") if a.source else None
            await make(a.request, max(1, round(a.minutes)), a.out, source)
        else:
            await redo(a.film, a.chapter, a.note)

    code, loop = 0, asyncio.new_event_loop()
    try:  # not asyncio.run: on leaving it would wait for every thread, a late second attempt among them
        loop.run_until_complete(run())
    except Exception as e:
        traceback.print_exc()
        log(f"film: {e}")
        code = 1
    # Leave now: a second attempt still writing is not waited for. The writers' exit hook ends their processes.
    sys.stdout.flush(), sys.stderr.flush()
    atexit._run_exitfuncs()
    os._exit(code)


if __name__ == "__main__":
    main()
