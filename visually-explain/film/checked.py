"""What the frozen test's measured checks (verifier/CHECKS.md) would object to, computed from the plugin's own timeline,
frames and word times, so that a polisher learns it from `bin/film lint` before the test does. The plugin never runs
or imports the verifier; its numbers are copied here, each with where it comes from, and each kept a little on the
safe side where the plugin's measure and the test's can differ (the test hears the words and reads pixels; the
plugin has the voice's own word times and the frames' SVG).

Which measured checks a text or a stage direction can break, and where each is caught:

| Check (CHECKS.md)                 | Parser refuses | Stage keeps it     | lint reports                       |
|-----------------------------------|----------------|--------------------|------------------------------------|
| no empty frames                   |                |                    | `empty` (here)                     |
| long enough                       | 140 words a ch.|                    | `length` (here)                    |
| not rushed                        |                | the voice's pace   | `rate` (here)                      |
| no rushed stretch                 |                |                    | `stretch` (here)                   |
| rests                             | 70 words a beat| GAP, REST          | `rests` (here)                     |
| no dead air                       |                | HOLD, REST         | `dead` (here)                      |
| picture moves with the words      | no two holds   |                    | `still` (here)                     |
| one thing moves at a time         |                |                    | `movers` (here), `busy`            |
| term introduced before use, said  | yes            |                    |                                    |
| term introduced before use, shown | figures, cards | values wait        | `term` (here): drawings, windows   |
| does not repeat itself, words     |                |                    | `repeat` (here)                    |
| sounds on their frames            |                | one key, one frame |                                    |
| the picture matches the words     |                |                    | `late` (here), `read` (judges' frame at 30-95 % of a sentence) |
| one place to look (judges)        | 3 lines a figure sentence | the stage quiets the rest | `crowded` (here): figures |
| term shown early, a window's label| | declared windows (stage.standing) | `term`, `unseen` (here) |
| voice, sentence times, loudness,  |                | the voice and the  |                                    |
| quiet otherwise, 1080p, 30 fps    |                | renderer           |                                    |

Not built: "is about the request" (the request is not kept in the folder) and the picture half of "does not repeat
itself" (runs of three still pictures shown again): a polish that copies a beat would be the way to break either.
"""
from __future__ import annotations

import math
import re
import subprocess
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, assert_never
from weakref import WeakKeyDictionary

import numpy as np

from . import scene as scene_mod, screens, story
from .direction import (
    DiagramId,
    Dim,
    Direction,
    Draw,
    Exit,
    Hide,
    Hold,
    InDiagram,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    PartName,
    Pose,
    SceneCue,
    Show,
    Tint,
    Type,
    Write,
)
from .pictures import figure as runtime, stage
from .pictures.stage import FPS, HEIGHT, WIDTH

if TYPE_CHECKING:
    from .lint import Seen

type FindingTuple = tuple[int, float, str, str, str, str]
type FrameState = tuple[str | None, tuple[tuple[str, str, float, str], ...]]
type WindowEntry = dict[str, object]

_STATE_CACHE: WeakKeyDictionary[Seen, dict[int, FrameState]] = WeakKeyDictionary()
_DECLARED_CACHE: WeakKeyDictionary[Seen, list[WindowEntry]] = WeakKeyDictionary()

# The test's numbers (verifier/checks.py, frozen), and the margin lint keeps from each.
EMPTY = 0.002 * 1.5       # checks.EMPTY: a frame under 0.2 % drawn is empty; lint calls under 0.3 % empty
EMPTY_RUN = 0.5 - 0.1     # checks.EMPTY_RUN: 0.5 s of speech over empty frames fails; lint reports 0.4 s
MAX_WPM = 240 - 8         # checks.MAX_WPM, over heard sentence time
MAX_STRETCH_WPM = 265 - 10  # checks.MAX_STRETCH_WPM: the test snaps heard words out to the voiced audio, which only
                            # slows a run; the voice's own word times can still differ by a few hundredths a word
STRETCH_WORDS, PAUSE = 15, 0.25  # checks.STRETCH_WORDS, PAUSE: every run of 15 words, each pause counted up to 0.25 s
GAP, GAP_SHARE = 0.25 + 0.05, 0.9  # checks.GAP, GAP_SHARE: a breath between sentences, for nine in ten
REST, REST_EVERY = 1.0 + 0.1, 35.0 - 2.0  # checks.REST, REST_EVERY: a rest of 1 s at least every 35 s
MAX_COVER = 0.85 - 0.02   # checks.MAX_COVER: speech fills at most 85 % of the film
DEAD_AIR = 4.0 - 0.5      # checks.DEAD_AIR: no 4 s with neither speech nor change
MOVED_SHARE, FROZEN = 0.8 + 0.05, 8.0 - 1.0  # checks.MOVED_SHARE, FROZEN: 80 % of sentences move; no 8 s still speech
SPLIT_SHARE, APART = 0.6 - 0.1, 3 * 40 * 3  # checks.SPLIT_SHARE; checks.APART cells of 40 px on a 640 px frame
MIN_LENGTH, WORDS_PER_MINUTE = 0.95 + 0.01, 110 + 5  # checks.MIN_LENGTH, WORDS_PER_MINUTE, of a minute a chapter
REPEAT_N, REPEAT_WORDS = 8, 0.2 - 0.03  # checks.REPEAT_N, REPEAT_WORDS: 8-word runs said before, at most 20 %
SPEECH_BRIDGE = 0.15      # checks.VAD_BRIDGE: a pause shorter than this inside speech is still speech
INK = 24                  # media.INK: grey levels from the background that count as drawn
LOW = (640, 360)          # media.LO_W, LO_H: the size the test measures drawn area at


# The words, as heard ------------------------------------------------------------------------------------------

def words(seens: list[Seen]) -> list[tuple[str, float, float, int, int]]:
    """Every word of the film as the test counts them, (word, start, end, sentence from 0 in the film, chapter
    index), in film seconds: the voice's own word times, snapped to its voiced audio as the test snaps what it
    hears (checks.hear: a word starts at a voiced run that begins inside it, else up to SNAP back to the run it
    starts in, and ends at the end of its run, at most SNAP later). A hyphen splits a word in two (checks.words()
    reads a hyphen as a space), its time shared out by letters."""
    raw: list[tuple[str, float, float, int, int]] = []
    runs: list[tuple[float, np.ndarray]] = []
    onsets: list[float] = []
    first = 0
    for c, s in enumerate(seens):
        for k, sentence in enumerate(s.ch.sentences):
            sp = s.spoken[k] if s.spoken is not None and s.spoken else None
            at0 = s.start + s.tl.sentences[k][0]
            if sp is not None and sp.samples is not None and len(sp.samples):
                env = _level(sp.samples)
                runs.append((at0, env))
                onsets += [float(env[min(int(a * 100), len(env) - 1)]) for a in sp.starts]
            for i, w in enumerate(sentence.words):
                a, b = (sp.starts[i], sp.ends[i]) if sp else (0.0, 0.0)
                parts = [p for p in re.split(r"[-–/]", w) if p] or [w]
                n, at = sum(map(len, parts)), a
                for p in parts:
                    end = at + (b - a) * len(p) / n
                    raw.append((p, at0 + at, at0 + end, first + k, c))
                    at = end
        first += len(s.ch.sentences)
    if not onsets:
        return raw
    level = float(np.percentile(onsets, 90))  # checks.hear: the 90th percentile of the level at word starts
    on_list: list[float] = []
    off_list: list[float] = []
    for at0, env in runs:
        loud = env > level - LOUD
        for a, b in _runs(~loud):  # a stop's closure inside a word is not a pause
            if a and b < len(loud) and b - a < 15:
                loud[a:b] = True
        for a, b in _runs(loud):
            on_list.append(at0 + a / 100)
            off_list.append(at0 + b / 100)
    on, off = np.array(on_list), np.array(off_list)

    def snap(s: float, e: float) -> tuple[float, float]:
        inside = np.flatnonzero((off > s) & (on <= e))
        if len(inside):
            begins = on[inside][on[inside] > s]
            s = float(begins[-1]) if len(begins) else max(float(on[inside[0]]), s - SNAP)
            e = min(float(off[inside[-1]]), e + SNAP)
        return float(s), float(e)
    return [(w, *snap(a, b), k, c) for w, a, b, k, c in raw]


LOUD, SNAP = 35, 0.4  # checks.hear: within 35 dB of the voice is voiced; checks.SNAP


def _level(x: np.ndarray) -> np.ndarray:
    """checks.level_db over 10 ms windows of the voice (words.RATE)."""
    from . import words as voice
    hop = voice.RATE // 100
    return 10 * np.log10(np.mean(x[: len(x) // hop * hop].reshape(-1, hop).astype(float) ** 2, axis=1) + 1e-10)


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(int), [0]])))
    return list(zip(edges[::2], edges[1::2]))


def _speech(seens: list[Seen]) -> list[tuple[float, float]]:
    """Film seconds in which the voice speaks: its words, pauses under SPEECH_BRIDGE closed."""
    out: list[tuple[float, float]] = []
    for _, a, b, _, _ in words(seens):
        if out and a - out[-1][1] < SPEECH_BRIDGE:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _at(seens: list[Seen], t: float) -> tuple[int, float]:
    """The sentence (from 0 in the film) spoken at film time t, or the next one; and t."""
    first = 0
    for s in seens:
        if t < s.start + s.tl.seconds:
            return first + s.sentence_at(t - s.start), t
        first += len(s.ch.sentences)
    return first - 1, t


# Room to breathe ------------------------------------------------------------------------------------------------

def rate(seens: list[Seen]) -> list[FindingTuple]:
    """not rushed: words a minute over the time sentences are spoken; no rushed stretch: every run of
    STRETCH_WORDS words, each pause counted up to PAUSE."""
    w = words(seens)
    out: list[FindingTuple] = []
    spans = [(s.start + a, s.start + b) for s in seens for a, b in s.tl.sentences]
    if spans and w:
        wpm = 60 * len(w) / sum(b - a for a, b in spans)
        if wpm > MAX_WPM:
            out.append((0, spans[0][0], "rate", "narration", f"the narration runs at {wpm:.0f} words a minute while "
                        f"speaking; the test fails over {MAX_WPM + 8}", "shorter sentences of plainer words, or fewer of them"))
    worst = None
    for i in range(len(w) - STRETCH_WORDS + 1):
        run = w[i:i + STRETCH_WORDS]
        span = run[-1][2] - run[0][1] - sum(max(b[1] - a[2] - PAUSE, 0) for a, b in zip(run, run[1:]))
        if span > 0 and 60 * STRETCH_WORDS / span > MAX_STRETCH_WPM and (worst is None or 60 * STRETCH_WORDS / span > worst[0]):
            worst = (60 * STRETCH_WORDS / span, run)
    if worst:
        wpm, run = worst
        out.append((run[0][3], run[0][1], "stretch", "narration",
                    f'the {STRETCH_WORDS} words from "{run[0][0]}" to "{run[-1][0]}" are spoken at {wpm:.0f} words a '
                    f"minute; the test fails a run over {MAX_STRETCH_WPM + 10}",
                    "add a rest (end the sentence there) or use fewer short words in a row"))
    return out


def rests(seens: list[Seen]) -> list[FindingTuple]:
    """rests: a breath between sentences for nine in ten, a rest of REST at least every REST_EVERY, speech
    filling at most MAX_COVER of the film."""
    spans = [(s.start + a, s.start + b, first + k) for first, s in _firsts(seens) for k, (a, b) in enumerate(s.tl.sentences)]
    if not spans:
        return []
    end = seens[-1].start + seens[-1].tl.seconds
    out: list[FindingTuple] = []
    gaps = [(b[0] - a[1], a[1], b[2]) for a, b in zip(spans, spans[1:])]
    short = [g for g in gaps if g[0] < GAP]
    if len(short) > int((1 - GAP_SHARE) * len(gaps)):
        out.append((short[0][2], short[0][1], "rests", "narration", f"{len(short)} of {len(gaps)} sentences start less than "
                    f"{GAP:.2f} s after the one before; the test asks a breath of 0.25 s", ""))
    edges = [(0.0, 0)] + [(t + g / 2, k) for g, t, k in gaps if g >= REST] + [(end, spans[-1][2])]
    longest = max(zip(edges, edges[1:]), key=lambda e: e[1][0] - e[0][0])
    if longest[1][0] - longest[0][0] > REST_EVERY:
        out.append((longest[0][1], longest[0][0], "rests", "narration", f"{longest[1][0] - longest[0][0]:.0f} s go by "
                    f"without a rest of {REST:.1f} s; the test asks for one every 35 s", "end the beat sooner (a new B line)"))
    cover = sum(b - a for a, b, _ in spans) / end
    if cover > MAX_COVER:
        out.append((0, 0.0, "rests", "narration", f"speech fills {cover:.0%} of the film; the test fails over 85 %",
                    "fewer words, or more beats"))
    return out


def length(seens: list[Seen]) -> list[FindingTuple]:
    """long enough: a minute a chapter (the plan asks for one per minute), at least 95 % of it, and 110 words a
    minute heard."""
    minutes = len(seens[0].plan.heads)
    seconds, said = seens[-1].start + seens[-1].tl.seconds, len(words(seens))
    out = []
    if seconds < MIN_LENGTH * 60 * minutes:
        out.append((0, 0.0, "length", "film", f"the film runs {seconds:.1f} s of the {60 * minutes} s asked; the test "
                    f"fails under {0.95 * 60 * minutes:.0f} s", "add a sentence or two"))
    if said < WORDS_PER_MINUTE * minutes:
        out.append((0, 0.0, "length", "film", f"the narration says {said} words in a film of {minutes} minute"
                    f"{'s' if minutes > 1 else ''}; the test fails under {110 * minutes}", "add a sentence or two"))
    return out


def repeat(seens: list[Seen]) -> list[FindingTuple]:
    """does not repeat itself (the words): at most REPEAT_WORDS of the 8-word runs said earlier in the film."""
    w = [re.sub(r"[^\w']", "", x[0].lower()) for x in words(seens)]
    runs = [tuple(w[i:i + REPEAT_N]) for i in range(len(w) - REPEAT_N + 1)]
    seen, again, first = set(), [], None
    for i, r in enumerate(runs):
        if r in seen:
            again.append(i)
        seen.add(r)
    if runs and len(again) / len(runs) > REPEAT_WORDS:
        x = words(seens)[again[0]]
        return [(x[3], x[1], "repeat", "narration", f"{len(again) / len(runs):.0%} of the narration's {REPEAT_N}-word runs "
                 f"were said before; the test fails over 20 %", "say it once, in other words the second time")]
    return []


def _firsts(seens: list[Seen]) -> Iterator[tuple[int, Seen]]:
    first = 0
    for s in seens:
        yield first, s
        first += len(s.ch.sentences)


# The picture -------------------------------------------------------------------------------------------------

def empty(seens: list[Seen]) -> list[FindingTuple]:
    """no empty frames: no run of frames with less than EMPTY of the frame drawn holds more than EMPTY_RUN of
    speech. A frame the stage surely draws on (a member, a code block, at a third of its strength or more) is not
    looked at; the rest under speech are drawn small, as the test measures them, every 0.1 s."""
    out: list[FindingTuple] = []
    speech = _speech(seens)
    for first, s in _firsts(seens):
        said = [(a - s.start, b - s.start) for a, b in speech if b > s.start and a < s.start + s.tl.seconds]
        n, step = round(s.tl.seconds * FPS), 3
        look = [i for i in range(0, n, step) if any(a - 0.2 <= i / FPS <= b + 0.2 for a, b in said) and not _surely_drawn(s, i / FPS)]
        shares = dict(zip(look, _drawn(s, look)))
        run = []
        for i in look + [None]:
            if i is not None and shares[i] < EMPTY and (not run or i - run[-1] == step):
                run.append(i)
                continue
            if run:
                a, b = run[0] / FPS - step / FPS / 2, run[-1] / FPS + step / FPS / 2
                held = sum(max(0.0, min(b, y) - max(a, x)) for x, y in said)
                if held > EMPTY_RUN:
                    k = s.sentence_at(max(a, said[0][0]) if said else a)
                    out.append((first + k, s.start + a, "empty", "picture", f"the screen is empty from {s.start + a:.2f} to "
                                f"{s.start + b:.2f} s while the narrator speaks ({held:.1f} s of speech)", _empty_fix(s, k, a)))
            run = [i] if i is not None and shares[i] < EMPTY else []
    return out


def _empty_fix(s: Seen, k: int, t: float) -> str:
    fig = (s.ch.figures or ("",) * len(s.ch.beats))[s.ch.sentences[k].beat]
    if fig:  # the figure's breaker measured it: only a figure with every part hidden whose first show waits for a word
        return (f"show one part of the figure {fig} from the sentence's start (a show without @word), or leave one "
                "part unhidden in the drawing")
    return "show something of the picture from the sentence's first word"


def _surely_drawn(s: Seen, t: float) -> bool:
    """Whether something is surely drawn at t, at a third of its strength or more: a member or code block of the
    stage the frame shows, a card, or a shape or text of a figure whose parts are shown and whose line is drawn."""
    if not s.covered(t) and any(a.kind != "link" and op >= 0.33 for a, _, op in stage.scene(s.tl, t)):
        return True
    if not isinstance(s.tl, runtime.Timeline):
        return False
    figs, tracks = dict(s.tl.figures), dict(s.tl.tracks_of)
    for o in s.tl.overlays:
        if o.alpha(t) < 0.33:
            continue
        if o.kind == "card":
            return True
        fig, mo = figs[o.what], runtime.moment(figs[o.what], tracks[o.what], t)
        for n in fig.painted:
            parts = [m.get("id") for m in [n, *n.ancestors()] if m.get("id") in fig.parts]
            if all(mo.shown.get(p, 1.0) >= 0.33 for p in parts) and mo.drawn.get(n.get("id"), 1.0) >= 0.33:
                return True
    return False


def _drawn(s: Seen, frames_: list[int]) -> list[float]:
    """The share of each frame drawn (more than INK grey levels from the paper), drawn at the test's small size."""
    if not frames_:
        return []
    paper = s.tl.look.colours["paper"]
    grey = 0.299 * int(paper[1:3], 16) + 0.587 * int(paper[3:5], 16) + 0.114 * int(paper[5:7], 16)
    w, h = LOW
    svgs = [stage.frame(s.tl, s.drawings, i) for i in frames_]
    from .pictures import frames
    with tempfile.TemporaryDirectory() as work:
        out = Path(work) / "grey"
        frames._draw(svgs, ["--rgba"], [*frames.RAW, "-pix_fmt", "rgba", "-i", "-", "-vf", f"scale={w}:{h}:flags=area",
                                        "-pix_fmt", "gray", "-f", "rawvideo", out])
        pixels = np.frombuffer(out.read_bytes(), np.uint8).reshape(len(svgs), h, w).astype(int)
    return [float((np.abs(p - grey) > INK).mean()) for p in pixels]


STEP = 3  # frames between the ones compared for a change: anything the stage or a figure does lasts longer


def _state(s: Seen, i: int) -> FrameState:
    """What frame i of a chapter shows, cheaply, for telling whether two frames are the same: the stage's own frame
    unless something covers it, and each figure or card over it with how far it is in and the figure's moment."""
    cache = _STATE_CACHE.setdefault(s, {})
    if i not in cache:
        t = i / FPS
        if isinstance(s.tl, runtime.Timeline):
            live = [(o, o.alpha(t)) for o in s.tl.overlays if o.alpha(t) > 0]
            figs, tracks = dict(s.tl.figures), dict(s.tl.tracks_of)
            cues_by_fig = dict(s.tl.scene_cues)
            overlay_items: list[tuple[str, str, float, str]] = []
            for o, a in live:
                if o.kind == "figure":
                    fig = figs[o.what]
                    if fig.scene is not None:
                        cues = dict(cues_by_fig.get(o.what, ()))
                        detail = scene_mod.render_body(fig.scene, t, cues, s.tl.look)
                    else:
                        detail = repr(runtime.moment(fig, tracks[o.what], t))
                else:
                    detail = ""
                overlay_items.append((o.kind, o.what, round(a, 4), detail))
            overlay_state = tuple(overlay_items)
            covered = any(a >= 0.999 for _, a in live)
        else:
            overlay_state = ()
            covered = False
        draw_fn = getattr(stage.frame, "__wrapped__", stage.frame)
        base_svg: str | None = None if covered else str(draw_fn(s.tl, s.drawings, i))
        cache[i] = (base_svg, overlay_state)
    return cache[i]


def dead(seens: list[Seen]) -> list[FindingTuple]:
    """no dead air: no DEAD_AIR with neither speech nor a change on screen (the frame's SVG the same)."""
    out: list[FindingTuple] = []
    speech = _speech(seens)
    for first, s in _firsts(seens):
        n = round(s.tl.seconds * FPS)
        said = [(a - s.start, b - s.start) for a, b in speech]
        quiet = [i for i in range(0, n, STEP) if not any(a <= i / FPS < b for a, b in said)]
        run, last = [], None
        for i in quiet + [None]:
            svg = _state(s, i) if i is not None else None
            if i is not None and run and i == run[-1] + STEP and svg == last:
                run.append(i)
            else:
                if run and (run[-1] - run[0] + STEP) / FPS > DEAD_AIR:
                    long_ = (run[-1] - run[0] + STEP) / FPS
                    out.append((first + s.sentence_at(run[0] / FPS), s.start + run[0] / FPS, "dead", "picture",
                                f"{long_:.1f} s from {s.start + run[0] / FPS:.2f} s with no word and nothing moving; "
                                "the test fails 4 s", "shorten the rest, or let something change in it"))
                run = [i] if i is not None else []
            last = svg
    return out


def still(seens: list[Seen]) -> list[FindingTuple]:
    """picture moves with the words: something changes from 0.5 s before a sentence to its end, in MOVED_SHARE of
    the sentences; and no picture stays still through FROZEN of speech."""
    out: list[FindingTuple] = []
    still_: list[tuple[int, float]] = []
    total, speech = 0, _speech(seens)
    for first, s in _firsts(seens):
        n = round(s.tl.seconds * FPS)
        frame = lambda i: _state(s, min(max(i, 0), n - 1))
        for k, (a, b) in enumerate(s.tl.sentences):
            total += 1
            i0, i1 = round((a - 0.5) * FPS), round(b * FPS)
            if all(frame(i) == frame(i0) for i in range(i0, i1 + 1, STEP)) and frame(i1) == frame(i0):
                still_.append((first + k, s.start + a))
        said = [(x - s.start, y - s.start) for x, y in speech]
        run = [0]
        for i in range(STEP, n + STEP, STEP):
            if i < n and frame(i) == frame(i - STEP):
                continue
            a, b = run[0] / FPS, i / FPS
            held = sum(max(0.0, min(b, y) - max(a, x)) for x, y in said)
            if held > FROZEN:
                out.append((first + s.sentence_at(a), s.start + a, "still", "picture", f"the picture does not change from "
                            f"{s.start + a:.2f} to {s.start + b:.2f} s through {held:.1f} s of speech; the test fails 8 s",
                            "change something on screen in one of these sentences"))
            run = [i]
    if total and 1 - len(still_) / total < MOVED_SHARE:
        k, t = still_[0]
        out.append((k, t, "still", "picture", f"nothing changes on screen during {len(still_)} of {total} sentences "
                    f"(this the first); the test fails when more than one in five do", "give these sentences a change"))
    return out


def movers(seens: list[Seen]) -> list[FindingTuple]:
    """one thing moves at a time: in no second are SPLIT_SHARE of the frames split, two things moving at once at
    least APART px from each other while the camera holds and they are under half of what is drawn."""
    out = []
    for first, s in _firsts(seens):
        n = round(s.tl.seconds * FPS)
        split = []
        for i in range(1, n):
            t, u = i / FPS, (i - 1) / FPS
            if s.covered(t) or stage.camera(s.tl, t) != stage.camera(s.tl, u):
                split.append(False)
                continue
            now = {a.id: (b, op) for a, b, op in stage.scene(s.tl, t) if a.kind != "link" and op > 0.05}
            before = {a.id: b for a, b, _ in stage.scene(s.tl, u)}
            moving = [now[k][0] for k in now if k in before and max(abs(p - q) for p, q in zip(now[k][0], before[k])) > 1.0]
            drawn = sum(b[2] * b[3] for b, _ in now.values())
            split.append(len(moving) >= 2 and sum(b[2] * b[3] for b in moving) < 0.5 * drawn and
                         any(_gap(p, q) >= APART for j, p in enumerate(moving) for q in moving[j + 1:]))
        for i in range(0, max(0, len(split) - FPS + 1)):
            if sum(split[i:i + FPS]) >= SPLIT_SHARE * FPS:
                t = (i + 1) / FPS
                out.append((first + s.sentence_at(t), s.start + t, "movers", "picture", f"two things move at once far apart "
                            f"for most of the second from {s.start + t:.2f} s; the test fails 60 % of a second",
                            "land the two changes on different words"))
                break
    return out


def _gap(p: stage.Box, q: stage.Box) -> float:
    dx = max(q[0] - (p[0] + p[2]), p[0] - (q[0] + q[2]), 0)
    dy = max(q[1] - (p[1] + p[3]), p[1] - (q[1] + q[3]), 0)
    return math.hypot(dx, dy)


def terms(seens: list[Seen]) -> list[FindingTuple]:
    """term introduced before use (what is shown): no term is written on the stage before the sentence that
    introduces it, sampled every 0.5 s as the test samples it. A window's label is reported when, and only when,
    the film's own declarations would not excuse it there (`_excused`). A figure's text and a card's are the
    parser's to refuse."""
    plan = seens[0].plan
    out: list[FindingTuple] = []
    labels = {t for sc in plan.screens.values() for t in screens.labels(sc)}
    later = {t.lower(): math.inf for h in plan.heads for t in h.terms}
    when, start = {}, 0.0
    for s in seens:
        for k, sen in enumerate(s.ch.sentences):
            for term in sen.introduces:
                when.setdefault(term.lower(), s.start + s.tl.sentences[k][0])
    when = later | when
    for first, s in _firsts(seens):
        told = set()
        for i in range(0, round(s.tl.seconds * FPS), FPS // 2):
            t = s.start + i / FPS
            if s.covered(i / FPS):
                continue
            for text in s.frame(i)[0]:
                x, y, w, h = text[1:5]
                if y + h <= 0 or y >= HEIGHT or text[0] in labels and _excused(seens, text, round(t * FPS)):
                    continue
                each = w / max(1, len(text[0]))  # a word cut by the frame's edge is not read as itself
                seen_ = [m.group(0) for m in re.finditer(r"[\w'-]+", text[0].lower())
                         if x + m.start() * each >= 0 and x + m.end() * each <= WIDTH]
                for w in seen_:
                    for term in (w, w[:-1] if w.endswith("s") else w, w[:-2] if w.endswith("es") else w):
                        if t < when.get(term, -1) - 0.05 and term not in told:
                            told.add(term)
                            out.append((first + s.sentence_at(i / FPS), t, "term", term, f'"{term}" is written on screen at '
                                        f"{t:.2f} s, before the sentence that introduces it", "hold that value or label "
                                        "back until the term is said, or introduce the term earlier"))
    return out


def declared(seens: list[Seen]) -> list[WindowEntry]:
    """The film's `screens` as film.json will declare them (folder.deliver: stage.standing per chapter, then
    folder.windows over the film), in film seconds; worked out once."""
    if seens[0] not in _DECLARED_CACHE:
        from . import folder
        shown: list[WindowEntry] = []
        for s in seens:
            for who, a, b, box, view, to in stage.standing(s.tl, s.drawings):
                sc = s.drawings[s.byid[who].member].screen
                if isinstance(sc, screens.Screen) and (labels := screens.labels(sc)):
                    shown.append({"start": s.start + a, "end": s.start + b, "box": list(box), "window": who,
                                  "labels": list(labels),
                                  **({"view": list(view)} if view else {}), **({"to": list(to)} if to else {})})
        _DECLARED_CACHE[seens[0]] = [dict(e) for e in folder.windows(shown)]
    return _DECLARED_CACHE[seens[0]]


def _excused(seens: list[Seen], text: tuple[str, float, float, float, float, float, float], frame: int) -> bool:
    """Whether the test would let a window's label be read here before its term's sentence, approximated from the
    film's own declarations without the test: an entry of a window that has the label covers the frame, the text
    lies inside what that entry's window occupies then (its box clipped to its view), and the window is declared
    whole somewhere in the film. The test also reads the label whole, in place, beside enough of its neighbours
    (CHECKS.md, "The same window, wherever the camera is"); on the plugin's own drawing those hold, the boxes being
    the drawing's own, and the reader's misses are not foreseen here."""
    from . import folder
    from .lint import inside
    entries = declared(seens)
    whole = {e["window"] for e in entries if folder.whole(e)}
    t = frame / FPS
    for e in entries:
        e_start, e_end = e["start"], e["end"]
        e_labels = e["labels"]
        if (
            e["window"] in whole
            and isinstance(e_labels, list)
            and text[0] in e_labels
            and isinstance(e_start, (int, float))
            and isinstance(e_end, (int, float))
            and round(e_start * FPS) <= frame < round(e_end * FPS)
            and inside(text[1:5], folder.occupied(e, t), 4)
        ):
            return True
    return False


def unseen(seens: list[Seen]) -> list[FindingTuple]:
    """A window on screen that the film never declares whole: then nothing of it is declared (a loose entry needs a
    whole one of its window), and every label of it that holds a later term counts as shown early."""
    from . import folder
    whole = {e["window"] for e in declared(seens) if folder.whole(e)}
    out: list[FindingTuple] = []
    for first, s in _firsts(seens):
        for k, sen in enumerate(s.ch.sentences):
            for w in sorted({a for c in sen.changes for a in stage._named(c)}):
                if w in s.byid and s.screen(s.byid[w].member) and w not in whole and all(f[3] != w for f in out):
                    out.append((first + k, s.start + s.tl.sentences[k][0], "unseen", w, f"the window {w} is never shown "
                                "whole and still, so none of it is declared; its labels count as words on screen",
                                "show this window whole once, standing still, before or after closing in: the film's "
                                "labels can only be read ahead of their sentences on a window that has been seen whole"))
    return out


# The picture matches the words (the judges) ---------------------------------------------------------------

SEEN_FROM, SEEN_TO = 0.3, 0.95  # the judges of "the picture matches the words" look at a frame taken between 30 % and
                                # 95 % of each sentence (the figure's breaker, build/break-figure/2-round3/REPORT.md)
LANDED = 0.5  # of that part of a sentence, at the least, every one of the sentence's changes has landed in


def _late_label(d: Direction) -> str:
    """The word the `late` finding prints for this direction; used only for output text, never branched on."""
    match d:
        case Pose():
            return "pose"
        case Light():
            return "point"
        case Move():
            return "move"
        case Link():
            return "link"
        case Exit():
            return "exit"
        case Type():
            return "typing"
        case Mark():
            return "mark"
        case Hold():
            return "hold"
        case Show():
            return "show"
        case Hide():
            return "hide"
        case Dim():
            return "quiet"
        case LightInDiagram():
            return "look"
        case Draw():
            return "draw"
        case MoveInDiagram():
            return "move"
        case Tint():
            return "tint"
        case Write():
            return "write"
        case SceneCue():
            return "cue"
        case _ as never:
            assert_never(never)


def _late_fix(d: Direction) -> str:
    match d:
        case Type():
            return "type fewer lines in this sentence, or give the sentence more words after them"
        case (
            Pose() | Light() | Move() | Link() | Exit() | Mark() | Hold()
            | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue()
        ):
            return "tie it to an earlier word, give it no word so it starts with the sentence, or say the word earlier"
        case _ as never:
            assert_never(never)


type _LateIdentity = tuple[type[InDiagram], DiagramId, tuple[PartName, ...]]


def _late_identity(d: Direction) -> _LateIdentity | None:
    match d:
        case (
            Show() | Hide() | Dim() | LightInDiagram()
            | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue()
        ):
            return (type(d), d.diagram, runtime.event_parts(d))
        case Pose() | Light() | Move() | Link() | Exit() | Type() | Mark() | Hold():
            return None
        case _ as never:
            assert_never(never)


def _event_landed(e: runtime.Event) -> float:
    match e.direction:
        case LightInDiagram():
            return e.t0 + stage.FOCUS
        case Show() | Hide() | Dim() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue():
            return e.t1
        case _ as never:
            assert_never(never)


def late(seens: list[Seen]) -> list[FindingTuple]:
    """A change that lands so late in its sentence that a frame taken between SEEN_FROM and SEEN_TO of it more likely
    shows it before or while it happens: every sentence's changes, stage and figure alike, landed for less than
    LANDED of that part. One finding a sentence, on the change that lands last."""
    out: list[FindingTuple] = []
    for first, s in _firsts(seens):
        if s.spoken is None or not s.spoken:
            continue
        events: tuple[runtime.Event, ...] = s.tl.events if isinstance(s.tl, runtime.Timeline) else ()
        for k, (s0, s1) in enumerate(s.tl.sentences):
            sen, length_ = s.ch.sentences[k], s1 - s0
            lands: list[tuple[float, str, str, str | None, Direction]] = []
            for e in (e for e in events if e.sentence == k):  # a look is held to its sentence's end: it lands in FOCUS
                target_id = _late_identity(e.direction)
                matched = next((c for c in sen.changes if _late_identity(c) == target_id), None)
                word = s.word(k, matched) if matched is not None and matched.cue is not None else None
                lands.append((_event_landed(e), _late_label(e.direction), e.direction.diagram, word, e.direction))
            for c in sen.changes:
                match c:
                    case Pose(who=who_inst, cue=cue):
                        who = str(who_inst)
                        if who in s.byid:
                            at = s0 + (s.spoken[k].starts[cue] if cue is not None else 0.0)
                            lands.append((at + stage.POSE, _late_label(c), who, s.word(k, c) if cue is not None else None, c))
                    case Light(who=who_inst, value=value, cue=cue):
                        who = str(who_inst)
                        if who in s.byid:
                            at = s0 + (s.spoken[k].starts[cue] if cue is not None else 0.0)
                            typed = bool(value) and s.screen(who_inst.member)
                            lands.append((at + (stage.TYPE_FIELD if typed else stage.FADE), _late_label(c), who,
                                          s.word(k, c) if cue is not None else None, c))
                    case Move(who=who_inst, cue=cue):
                        who = str(who_inst)
                        if who in s.byid:
                            at = s0 + (s.spoken[k].starts[cue] if cue is not None else 0.0)
                            lands.append((at, _late_label(c), who, s.word(k, c) if cue is not None else None, c))
                    case Link(who=who_inst, cue=cue):
                        who = str(who_inst)
                        if who in s.byid:
                            at = s0 + (s.spoken[k].starts[cue] if cue is not None else 0.0)
                            lands.append((at + stage.LINK, _late_label(c), who, s.word(k, c) if cue is not None else None, c))
                    case Exit(who=who_inst, cue=cue):
                        who = str(who_inst)
                        if who in s.byid:
                            at = s0 + (s.spoken[k].starts[cue] if cue is not None else 0.0)
                            lands.append((at + stage.EXIT, _late_label(c), who, s.word(k, c) if cue is not None else None, c))
                    case Mark(who=who_inst, cue=cue):
                        who = str(who_inst)
                        if who in s.byid:
                            at = s0 + (s.spoken[k].starts[cue] if cue is not None else 0.0)
                            lands.append((at + stage.FADE, _late_label(c), who, s.word(k, c) if cue is not None else None, c))
                    case Type(who=who_inst, cue=cue):
                        who = str(who_inst)
                        if who in s.byid:
                            lands.append((_typed(s, k, c), _late_label(c), who, s.word(k, c) if cue is not None else None, c))
                    case Hold() | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue():
                        pass
                    case _ as never:
                        assert_never(never)
            if not lands or length_ <= 0:
                continue
            a, b = s0 + SEEN_FROM * length_, s0 + SEEN_TO * length_
            last = max(lands, key=lambda item: (item[0], item[1], item[2], "" if item[3] is None else item[3]))
            share = min(max((b - last[0]) / (b - a), 0.0), 1.0)
            if share < LANDED:
                when, verb, who, word, d = last
                on = f'on "{word}"' if word is not None else "with the sentence"
                landed = f"has landed only {s1 - when:.2f} s before the sentence ends" if when <= s1 else \
                    f"lands {when - s1:.2f} s after the sentence ends"
                out.append((first + k, s.start + when, "late", who, f"{who}'s {verb} {on} {landed}: a frame from its middle on shows it "
                            f"finished {share:.0%} of the time", _late_fix(d)))
    return out


CROWD_PARTS, CROWD_WORDS = 7, 12  # parts a figure's earlier sentences showed, at full strength while a sentence is not
# about them, and the words they hold: at both or more the frame is crowded. From the judges of "one place to
# look" on the polishing re-test (build/procedure-test-2): the sky film's sentences 10 and 11 (7 parts and 12 words,
# 8 and 21), which they called cluttered, are reported; its other thirteen are not (at most 5 and 6), nor the
# first test's sky film (at most 9 parts with 11 words, or 8 with 10), nor the three invented figure chapters (at
# most 5 and 11). The first test's secret film is reported three times (7-10 parts, 12-18 words) on a board the
# judges passed. A second round (two more judged-crowded frames, five polished films) found no better measure:
# every part on screen weighted by its strength, lines of text, words, the share of the frame inked, the share
# this sentence names, and the built parts weighted by strength all put judged-crowded frames among passed ones
# (one judged crowded at 5 weighted parts and 10 words, passed ones at up to 10 and 21), and neighbouring
# sentences with near-equal measures got opposite verdicts. What changed is the advice: quieting the built parts
# cleared this rule on a judged-crowded frame and did not clear the judges.
FULL = 0.8  # a part at this strength or more is at full strength: neither quiet nor on its way


def crowded(seens: list[Seen]) -> list[FindingTuple]:
    """In a figure beat, what earlier sentences built that this one is not about, left at full strength: the parts
    the drawing starts hidden and a show brought in, not named by the sentence, over SEEN_FROM to SEEN_TO of it
    (the median of five moments). A `look` quiets the rest only while its sentence lasts, so what was built comes
    back. The stage needs no such rule: every member a sentence does not change goes quiet."""
    from . import figure as notation
    out: list[FindingTuple] = []
    for first, s in _firsts(seens):
        if not isinstance(s.tl, runtime.Timeline):
            continue
        figs, tracks = dict(s.tl.figures), dict(s.tl.tracks_of)
        for k, (s0, s1) in enumerate(s.tl.sentences):
            events: list[runtime.Event] = [e for e in s.tl.events if e.sentence == k]
            if not events:
                continue
            fid = events[0].direction.diagram
            fig, tr = figs[fid], tracks[fid]
            named = {p for e in events for p in runtime.event_parts(e.direction)}
            counts = []
            for u in (0.3, 0.45, 0.6, 0.75, 0.9):
                mo = runtime.moment(fig, tr, s0 + u * (s1 - s0))
                built = []
                for p in fig.hidden:
                    v = mo.shown.get(p, 0.0) * mo.level.get(p, 1.0) * mo.drawn.get(p, 1.0)
                    if mo.look and p not in mo.lit:
                        v *= 1 - (1 - s.tl.look.quiet) * mo.look
                    if p not in named and v >= FULL:
                        built.append(p)
                said = sum(len(notation.content(n).split()) for n in fig.texts
                           if any(a.get("id") in built for a in [n, *n.ancestors()]))
                counts.append((len(built), said, built))
            parts, said, built = sorted(counts)[2]
            if parts >= CROWD_PARTS and said >= CROWD_WORDS:
                out.append((first + k, s.start + s0 + SEEN_FROM * (s1 - s0), "crowded", fid,
                            f"{parts} parts earlier sentences showed ({', '.join(built[:6])}{', …' if parts > 6 else ''}) "
                            f"stay at full strength, {said} words, while this sentence is about "
                            f"{', '.join(sorted(named)) or 'something else'}",
                            f"hide what is finished (`{fid}.hide {', '.join(built[:3])}`), or give this step its own "
                            "picture; a `quiet` leaves it all on screen, which viewers still find crowded, and a "
                            "`look` only lasts its sentence"))
    return out


def _typed(s: Seen, k: int, c: Type) -> float:
    """When sentence k's typing of a code block's lines has landed: its last character's frame, as typed in this
    sentence (a line typed again later keeps only its later frames, so then the stage's own aim, TYPE_SLACK before
    the sentence ends)."""
    s0, s1 = s.tl.sentences[k]
    until = s.tl.sentences[k + 1][0] if k + 1 < len(s.tl.sentences) else s.tl.seconds
    rows = s.byid[str(c.who)].typed
    shown = [f for r in range(c.first - 1, c.last) if r < len(rows) for f in rows[r] if s0 - 1 <= f / FPS <= until]
    return (max(shown) + 1) / FPS if shown else s1 - stage.TYPE_SLACK


RULES = (empty, rate, rests, length, dead, still, movers, terms, repeat, late, crowded, unseen)
NAMES = ("empty", "rate", "stretch", "rests", "length", "dead", "still", "movers", "term", "repeat", "late",
         "crowded", "unseen")  # their findings' rules


def film(seens: list[Seen]) -> list[FindingTuple]:
    """Every check above on the film's staged chapters, in film seconds: (sentence from 0 in the film, seconds, rule,
    who, says, fix)."""
    return [f for rule in RULES for f in rule(seens)]
