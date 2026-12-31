"""Chapter cache keys, candidate validation, staging, frame/sound rendering, and read-only commands."""
from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import inspect
import json
import math
import numpy as np
import pickle
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed, wait as wait_futures
from pathlib import Path
from typing import Literal, assert_never, overload

from .. import cast, figure, folder, lint, screens, sound, story, sync, words, writers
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
from ..pictures import figure as pic_figure, frames, stage

from .session import (
    DRAWER,
    Film,
    PLACEHOLDER_CARD_SECONDS,
    Speaker,
    VALIDATE_WAIT,
    _accepts_kw,
    _draw_cast_from_disk,
    _drawing_in_memory,
    _every,
    _first,
    _resolved,
    folder_floor,
    folder_fps,
    folder_of,
    folder_voice,
    from_disk,
    log,
    output,
    refused,
    say,
    voice_of,
)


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
                    | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue()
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
            | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue()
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
            | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue()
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
        case SceneCue(diagram=diagram, names=names, cue=cue):
            return ["scene_cue", diagram, list(names), cue]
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
    if ch.continues:
        chapter_spec.append(list(ch.continues))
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

def _accepts_own_kw(fn: Callable[..., object], name: str) -> bool:
    """Check whether `fn` itself (without unwrapping `@functools.wraps`) accepts keyword `name`."""
    try:
        return name in inspect.signature(fn, follow_wrapped=False).parameters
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
    figure_states: Mapping[str, figure.State] | None = None,
) -> stage.Timeline:
    use_every = bool(every) and (_accepts_kw(stage.stage, "film") or _accepts_kw(stage.stage, "every"))
    pass_min = text_min != stage.TEXT_MIN and _accepts_kw(stage.stage, "text_min")
    pass_sf = allow_shortfall and _accepts_kw(stage.stage, "allow_shortfall")
    pass_fig = (
        figure_states is not None
        and len(figure_states) > 0
        and (_accepts_own_kw(stage.stage, "figure_states") or _accepts_kw(stage.stage, "figure_states"))
    )
    if pass_fig:
        if pass_min and pass_sf:
            return (
                stage.stage(ch, plan, drawings, spoken, look, every, text_min=text_min, allow_shortfall=True, figure_states=figure_states)
                if use_every
                else stage.stage(ch, plan, drawings, spoken, look, text_min=text_min, allow_shortfall=True, figure_states=figure_states)
            )
        if pass_min:
            return (
                stage.stage(ch, plan, drawings, spoken, look, every, text_min=text_min, figure_states=figure_states)
                if use_every
                else stage.stage(ch, plan, drawings, spoken, look, text_min=text_min, figure_states=figure_states)
            )
        if pass_sf:
            return (
                stage.stage(ch, plan, drawings, spoken, look, every, allow_shortfall=True, figure_states=figure_states)
                if use_every
                else stage.stage(ch, plan, drawings, spoken, look, allow_shortfall=True, figure_states=figure_states)
            )
        return (
            stage.stage(ch, plan, drawings, spoken, look, every, figure_states=figure_states)
            if use_every
            else stage.stage(ch, plan, drawings, spoken, look, figure_states=figure_states)
        )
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
    *,
    enters: Sequence[float] = (),
    clicks: Sequence[float] = (),
    contacts: Sequence[tuple[str, float]] = (),
) -> str:
    """Cache key for a chapter's sound (sound.aac + fx.npy): depends only on sound code, ffmpeg,
    timeline length, sentence positions, key/contact cues, and spoken sample digests — nothing about
    look, drawings, windows, or fonts."""
    parts: list[object] = [
        folder.code_for(*folder.SOUND_CODE),
        folder.tool_id("ffmpeg"),
        seconds,
        [[a, b] for a, b in sentences],
        list(keys),
        [words.spoken_audio_digest(s) for s in spoken],
    ]
    if enters:
        parts.append(["enters", list(enters)])
    if clicks:
        parts.append(["clicks", list(clicks)])
    if contacts:
        parts.append(["contacts", [[k, float(t)] for k, t in contacts]])
    return folder.key(*parts)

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
    *,
    fps: int = stage.FPS,
    figure_states: Mapping[str, figure.State] | None = None,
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
    if figure_sources:
        icons_h = folder.code_for("icons.py")
        digests["icons"] = icons_h
        payload.append(["icons", icons_h])
        if any(plan.figures[spec[0]].scene is not None for spec in figure_sources):
            scene_h = folder.code_for("scene.py", "ui.py")
            digests["scene_code"] = scene_h
            payload.append(["scene_code", scene_h])
        if figure_states is not None:
            used_figs = {spec[0] for spec in figure_sources}
            carried_payload: list[object] = [
                [fid, figure.state_payload(figure_states[fid])]
                for fid in sorted(figure_states)
                if fid in used_figs
            ]
            if carried_payload:
                digests["carried_figures"] = _hash_part(carried_payload)
                payload.append(["carried_figures", carried_payload])
    if text_min != stage.TEXT_MIN and (drawing_digests or code_blocks or figure_sources):
        digests["text_min"] = _hash_part(text_min)
        payload.append(text_min)
    if fps != stage.FPS:
        digests["fps"] = _hash_part(fps)
        payload.append(["fps", fps])
    return payload, digests

def _sound_input_digests(
    seconds: float,
    sentences: Sequence[tuple[float, float]],
    keys: Sequence[float],
    spoken: list[words.Spoken],
    *,
    enters: Sequence[float] = (),
    clicks: Sequence[float] = (),
    contacts: Sequence[tuple[str, float]] = (),
) -> dict[str, str]:
    out = {
        "code": folder.code_for(*folder.SOUND_CODE),
        "ffmpeg": _hash_part(folder.tool_id("ffmpeg")),
        "seconds": _hash_part(seconds),
        "sentences": _hash_part([[a, b] for a, b in sentences]),
        "keys": _hash_part(list(keys)),
        "spoken": _hash_part([words.spoken_audio_digest(s) for s in spoken]),
    }
    if enters:
        out["enters"] = _hash_part(list(enters))
    if clicks:
        out["clicks"] = _hash_part(list(clicks))
    if contacts:
        out["contacts"] = _hash_part([[k, float(t)] for k, t in contacts])
    return out

def _build_sound(film: Film, n: int, tl: stage.Timeline, spoken: list[words.Spoken], k_snd: str,
                 snd_inputs: dict[str, str]) -> Path:
    """Mix, encode in parallel silence-cut ADTS pieces, and commit a sound cache entry."""
    work = film.f.begin_sound(k_snd)
    try:
        mix, fx = sound.track(tl, spoken)
        contacts = (*tl.enters, *tl.clicks, *(t for _, t in tl.contacts))
        if tl.keys or contacts:
            np.save(work / "fx.npy", fx)
        cuts = frames.audio_cuts(tl.sentences, (*tl.keys, *contacts), len(mix))
        if _accepts_kw(frames.encode_audio, "cuts"):
            frames.encode_audio(mix, work / "sound.aac", cuts=cuts)
        else:
            frames.encode_audio(mix, work / "sound.aac")
        meta: dict[str, object] = {"chapter": n, "samples": len(mix), "keys": len(tl.keys), "inputs": snd_inputs}
        if contacts:
            meta["contacts"] = len(contacts)
        return film.f.commit_sound(work, k_snd, meta)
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
            **({"enters": list(tl.enters)} if tl.enters else {}),
            **({"clicks": list(tl.clicks)} if tl.clicks else {}),
            **({"contacts": [[k, t] for k, t in tl.contacts]} if tl.contacts else {}),
            "chapter": n,
            "inputs": pic_inputs,
            **({"fps": tl.fps} if tl.fps != stage.FPS else {}),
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
        env_key = (
            frames.piece_env_key(folder.code_for(*folder.SEGMENT_CODE), folder.fonts_digest(), fps=tl.fps)
            if tl.fps != stage.FPS
            else frames.piece_env_key(folder.code_for(*folder.SEGMENT_CODE), folder.fonts_digest())
        )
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
    figure_states: Mapping[str, figure.State] | None = None,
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
        pic_key_parts, pic_inputs = _pic_input_digests(
            plan, n, ch, got, spoken, look, sizes, film.text_min,
            fps=film.fps, figure_states=figure_states,
        )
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
            raw_meta_fps = meta.get("fps")
            meta_fps = raw_meta_fps if isinstance(raw_meta_fps, int) and not isinstance(raw_meta_fps, bool) else frames.FPS
            seconds = meta.get("seconds", meta["frames"] / meta_fps)
            sentences = tuple((s["start"], s["end"]) for s in meta["sentences"])
            keys = tuple(meta["keys"])
            raw_enters = meta.get("enters")
            enters = tuple(raw_enters) if isinstance(raw_enters, list) else ()
            raw_clicks = meta.get("clicks")
            clicks = tuple(raw_clicks) if isinstance(raw_clicks, list) else ()
            raw_contacts = meta.get("contacts")
            contacts = tuple((str(k), float(t)) for k, t in raw_contacts) if isinstance(raw_contacts, list) else ()
            k_snd = (
                sound_key(seconds, sentences, keys, spoken, enters=enters, clicks=clicks, contacts=contacts)
                if (enters or clicks or contacts)
                else sound_key(seconds, sentences, keys, spoken)
            )
            sound_entry = film.f.cached_sound(k_snd)
            if sound_entry is None:
                bad = await asyncio.to_thread(_materialize_spoken, spoken)
                if bad:
                    await reload_stale(bad)
                    continue
                snd_inputs = _sound_input_digests(
                    seconds, sentences, keys, spoken, enters=enters, clicks=clicks, contacts=contacts,
                )
                snd_reason = _diff_inputs(prev_snd_meta, snd_inputs)
                tl_sound = stage.Timeline(
                    seconds=seconds, sentences=sentences, keys=keys, look=look, tracks=(),
                    enters=enters, clicks=clicks, contacts=contacts,
                )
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
                    tl_out: stage.Timeline = _placeholder_card_timeline(ch.cards[0][1], look, film.text_min)
                else:
                    tl_out = _stage_call(
                        ch,
                        plan,
                        drawings,
                        spoken,
                        look,
                        film.every if (film.every and plan.screens) else (),
                        film.text_min,
                        allow_shortfall=True,
                        figure_states=figure_states,
                    )
                return dataclasses.replace(tl_out, fps=film.fps) if film.fps != stage.FPS else tl_out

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
            k_snd = (
                sound_key(
                    tl.seconds, tl.sentences, tl.keys, spoken,
                    enters=tl.enters, clicks=tl.clicks, contacts=tl.contacts,
                )
                if (tl.enters or tl.clicks or tl.contacts)
                else sound_key(tl.seconds, tl.sentences, tl.keys, spoken)
            )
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
                    snd_inputs = _sound_input_digests(
                        tl.seconds, tl.sentences, tl.keys, spoken,
                        enters=tl.enters, clicks=tl.clicks, contacts=tl.contacts,
                    )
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
                    snd_inputs = _sound_input_digests(
                        tl.seconds, tl.sentences, tl.keys, spoken,
                        enters=tl.enters, clicks=tl.clicks, contacts=tl.contacts,
                    )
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
            raw_fps = pic_meta.get("fps", frames.FPS)
            pic_fps = raw_fps if isinstance(raw_fps, int) and not isinstance(raw_fps, bool) else frames.FPS
            vids = film.f.chapter_videos(ref, n=n, prefer_chapter_file=False)
            chapter_arg: list[Path | list[Path]] = list(vids) if (len(vids) == 1 and (pic_entry / "pic.mp4").is_file()) else [vids]
            if _accepts_kw(frames.join, "frame_counts"):
                if pic_fps != frames.FPS and _accepts_kw(frames.join, "fps"):
                    frames.join(chapter_arg, [sound_entry / "sound.aac"], film.f / f"ch{n}.mp4", frame_counts=[n_frames], fps=pic_fps)
                else:
                    frames.join(chapter_arg, [sound_entry / "sound.aac"], film.f / f"ch{n}.mp4", frame_counts=[n_frames])
            else:
                frames.join(chapter_arg, [sound_entry / "sound.aac"], film.f / f"ch{n}.mp4")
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
    *,
    figure_states: Mapping[str, figure.State] | None = None,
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
    ref = await _produce_chapter(film, n, ch, got, spoken, t_speak, t_cast, sizes, figure_states=figure_states)
    if fresh:
        film.f.write(f"ch{n}.txt", text)
    return ch, ref

async def finish(
    film: Film,
    entries: list[Path | folder.ChapterRef],
    *,
    after: Sequence[object] | None = None,
    announce: bool = True,
    embed_chapters: bool = False,
) -> Path:
    assert film.plan is not None
    titles = [h.point for h in film.plan.heads]
    want = folder.film_inputs(entries, titles, embed_chapters=embed_chapters)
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
            path = (
                folder.deliver(film.f, entries, titles, join_media=need_media, embed_chapters=True)
                if embed_chapters
                else folder.deliver(film.f, entries, titles, join_media=need_media)
            )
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
    carried = figure.carried_states(plan, {k: c for k, (c, _) in all_chapters.items()}) if plan.figures else {}

    def kept(k: int) -> Callable[[], tuple[story.Chapter, str]]:
        pair_k = all_chapters[k]
        return lambda: pair_k

    return list(
        await asyncio.gather(*(
            (
                chapter(film, k, kept(k), fresh=False, figure_states=fs)
                if (fs := carried.get(k)) is not None and len(fs) > 0
                else chapter(film, k, kept(k), fresh=False)
            )
            for k in range(1, len(plan.heads) + 1)
        ))
    )

async def render(
    root: Path,
    only: int | None = None,
    voice: str | None = None,
    keep_speech: bool = False,
    *,
    fps: int | None = None,
    embed_chapters: bool = False,
) -> None:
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
    if fps is not None:
        if fps not in stage.VALID_FPS:
            raise SystemExit(f"film: --fps must be one of {', '.join(map(str, stage.VALID_FPS))}, got {fps}")
        if only is not None and fps != folder_fps(root):
            raise SystemExit("film: cannot change fps with --chapter; render the whole film without --chapter")
        fps_ = fps
    else:
        fps_ = folder_fps(root)
    if keep_speech and not voice_.is_local:
        raise SystemExit("film: --keep-speech is for the local voice; ElevenLabs speech is already kept in elevenlabs_cache/")
    floor = folder_floor(root)
    plan, chapters, drawn = from_disk(f, only, held=True, text_min=floor)
    with frames.pin_tools():
        film = Film(root, voice_, f=f, text_min=floor, keep_speech=keep_speech, fps=fps_)
        try:
            film.fail_fast = True
            film.plan, film.look = plan, cast.look(plan)
            # Resolve the selected kept inputs through the normal shared futures
            # before a missing sentence can start the local pool.
            kept = root / words.LOCAL_CACHE
            if voice_.is_local and kept.is_dir():
                present = []
                for n, (ch, _) in chapters.items():
                    for text, context in film.speaker.pairs(ch):
                        position = context if isinstance(context, tuple) else None
                        spoken = words.local_text(text, f.cache / "voice", kept, position=position)
                        path = words.local_cache_path(kept, spoken)
                        if path.exists() or path.is_symlink():
                            present.append(film.say(n, text, context))
                await asyncio.gather(*present)
            all_chapters = from_disk(film.f, text_min=floor)[1] if only is not None else chapters
            film.every = _every(all_chapters)
            film.window_sizes = window_sizes(plan, film.every)
            carried = figure.carried_states(plan, {k: c for k, (c, _) in all_chapters.items()}) if plan.figures else {}
            for i in sorted({m for ch, _ in chapters.values() for m in story.named(ch)} & set(plan.cast)):
                film.draw(plan.cast[i], plan, drawn.get(i))
            try:
                done = await asyncio.gather(*(
                    (
                        chapter(film, n, lambda c=c: c, fresh=False, figure_states=fs)
                        if (fs := carried.get(n)) is not None and len(fs) > 0
                        else chapter(film, n, lambda c=c: c, fresh=False)
                    )
                    for n, c in chapters.items()
                ))
            except story.Refusal as r:
                raise refused(str(r)) from None
            if voice is not None and only is None:
                frames.verify_pinned_tools()
                film.f.write("voice.txt", voice_.format() + "\n")
            if fps is not None and only is None:
                frames.verify_pinned_tools()
                if fps_ != stage.FPS:
                    film.f.write(stage.FPS_FILE, f"{fps_}\n")
                else:
                    (film.f / stage.FPS_FILE).unlink(missing_ok=True)
            if only is not None:
                frames.verify_pinned_tools()
                say(f"chapter {film.f / f'ch{only}.mp4'}")
            else:
                await finish(film, [e for _, e in done], embed_chapters=embed_chapters)
            if not film.voice.is_local:
                say(f"elevenlabs characters newly paid for: {film.speaker.paid}")
            film.f.tidy(len(plan.heads))
        finally:
            await film.aclose()

@overload
def staged(root: Path, voices: Literal[False] = False, *, strict_craft: bool = True) -> list[tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing]]]: ...

@overload
def staged(root: Path, voices: Literal[True], *, strict_craft: bool = True) -> list[tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]]]: ...

def staged(
    root: Path,
    voices: bool = False,
    *,
    strict_craft: bool = True,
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
    plan, chapters, drawn = from_disk(f, text_min=floor, strict_craft=strict_craft)
    look, every = cast.look(plan), _every(chapters)
    carried = figure.carried_states(plan, {k: c for k, (c, _) in chapters.items()}) if plan.figures else {}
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
                        tl = _stage_call(
                            ch, plan, d, said, look, every if (every and plan.screens) else (), floor,
                            allow_shortfall=True, figure_states=carried.get(n),
                        )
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
                    tl_plain = _stage_call(
                        ch, plan, d, said, look, every if (every and plan.screens) else (), floor,
                        allow_shortfall=True, figure_states=carried.get(n),
                    )
                except story.Refusal as r:
                    raise refused(f"{f / f'ch{n}.txt'} {r}") from None
            out.append((ch, tl_plain, d))
        return out

def sheet(root: Path, out: Path | None, *, grayscale: bool = False) -> None:
    """One numbered still per sentence (stage.still), frames.SHEET to a sheet, as NAME-1.png, NAME-2.png…;
    with `grayscale=True`, also writes luminance-hierarchy sheets as NAME-gray-1.png… beside them.
    Pages an earlier, longer film left under that name are taken away: only pages this command wrote, as it
    wrote them (the film's .cache/sheets.json keeps each page's path and digest)."""
    tiles = [(ch.n, tl, d, k, s) for ch, tl, d in staged(root) for k, s in enumerate(ch.sentences)]
    out = output(out or root / "sheet.png")
    pages = [tiles[i:i + frames.SHEET] for i in range(0, len(tiles), frames.SHEET)]
    page = lambda p: out.with_name(f"{out.stem}-{p}{out.suffix}")
    gray_page = lambda p: out.with_name(f"{out.stem}-gray-{p}{out.suffix}")
    record = root / ".cache" / "sheets.json"
    try:
        wrote = json.loads(record.read_text())
    except (OSError, ValueError):
        wrote = {}
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    for p, tiles_ in enumerate(pages):
        first = p * frames.SHEET + 1
        svgs = [stage.frame(s, d, i) for _, tl, d, k, _ in tiles_ for s, i in [stage.still(tl, k)]]
        frames.sheet(svgs, first, page(p + 1))
        wrote[str(page(p + 1).resolve())] = digest(page(p + 1))
        say(f"sheet {page(p + 1)} sentences {first}-{first + len(tiles_) - 1}")
        if grayscale:
            frames.sheet(svgs, first, gray_page(p + 1), grayscale=True)
            wrote[str(gray_page(p + 1).resolve())] = digest(gray_page(p + 1))
            say(f"sheet {gray_page(p + 1)} sentences {first}-{first + len(tiles_) - 1} (grayscale)")
        for j, (n, _, _, k, s) in enumerate(tiles_):
            say(f"  {first + j} {f'(chapter {n} begins) ' if k == 0 else ''}{s.text}")
    p = len(pages) + 1
    while page(p).is_file():  # this command's own pages, from a film that had more sentences, and only those
        key = str(page(p).resolve())
        if wrote.get(key) == digest(page(p)):
            page(p).unlink()
        wrote.pop(key, None)
        if gray_page(p).is_file():
            gkey = str(gray_page(p).resolve())
            if wrote.get(gkey) == digest(gray_page(p)):
                gray_page(p).unlink()
            wrote.pop(gkey, None)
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
    fps = folder_fps(root)
    plan, chapters, drawn = from_disk(f, only, compile_drawings=False, text_min=floor)
    if only is not None and (plan.screens or plan.figures):
        all_chapters = from_disk(f, None, compile_drawings=False, text_min=floor)[1]
    else:
        all_chapters = chapters
    look = cast.look(plan)
    every = _every(all_chapters) if plan.screens else ()
    sizes = window_sizes(plan, every) if plan.screens else {}
    carried = figure.carried_states(plan, {k: c for k, (c, _) in all_chapters.items()}) if plan.figures else {}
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

        _, pic_inputs = _pic_input_digests(plan, n, ch, got, said, look, sizes, floor, fps=fps, figure_states=carried.get(n))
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
                allow_shortfall=True, figure_states=carried.get(n),
            )
        )
        if fps != stage.FPS:
            tl = dataclasses.replace(tl, fps=fps)
        snd_inputs = _sound_input_digests(
            tl.seconds, tl.sentences, tl.keys, said, enters=tl.enters, clicks=tl.clicks, contacts=tl.contacts,
        )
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
