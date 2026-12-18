"""Writer retry loops, figure growth/diffs, and redo lint accounting."""
from __future__ import annotations

import collections
import dataclasses
import difflib
import re
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, wait as wait_futures
from typing import assert_never

from .. import cast, figure, folder, lint, screens, story, taste, words, writers
from ..direction import (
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
    SceneCue,
    Show,
    Target,
    Tint,
    Type,
    Write,
)
from ..folder import Folder
from ..pictures import stage

from .build import (
    ValidationTimeout,
    _VALIDATION_DEADLINE,
    _is_hold,
    _remaining,
    _run_bounded,
    _stage_call,
)
from .session import (
    DRAWER,
    FILM_WIDE,
    Film,
    FindingKey,
    KINDS,
    VALIDATE_WAIT,
    WRITERS,
    _accepts_kw,
    _drawing_in_memory,
    _first,
    log,
)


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
        case SceneCue(diagram=diagram, names=names):
            return SceneCue(diagram, tuple(sorted(names)), cue=None)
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
        case SceneCue(diagram=diagram, names=names):
            return f"{diagram}.cue {','.join(names)}"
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

def findings_of(seens: list[lint.Seen]) -> list[tuple[FindingKey, str]]:
    """`film lint`'s findings (lint.findings: the stage's and the measured ones), keyed by rule, sentence (chapter
    and place) and what each is about; one about the whole film (FILM_WIDE) by its rule alone."""
    at = [(c, p) for c, s in enumerate(seens, 1) for p in places(x.text for x in s.ch.sentences)]
    return [((f["rule"],) if f["rule"] in FILM_WIDE or f["says"].startswith("nothing changes on screen during") else
             (f["rule"], at[f["sentence"] - 1] if 0 < f["sentence"] <= len(at) else 0, f["who"]), lint.line(f))
            for f in (lint.findings(seens) if seens else [])]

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
