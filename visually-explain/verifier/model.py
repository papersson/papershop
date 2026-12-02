"""The few types every part of the verifier shares.

A film maker hands over two files, `film.mp4` and `film.json` (INTERFACE.md). The harness copies
them the moment the film is announced, and everything else judges that copy: `media` measures it,
`checks` decides the standards a measurement can decide, `judges` asks three model families about
the rest. Each of them returns `Result`s.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Sentence:
    text: str
    start: float  # seconds into the film at which the narrator starts it
    end: float
    chapter: int  # index into the manifest's chapters
    introduces: tuple[str, ...] = ()  # terms this sentence explains for the first time


@dataclass(frozen=True)
class Sound:
    kind: str  # "key" or "click"
    t: float  # seconds into the film at which it is heard and its change is seen


@dataclass(frozen=True)
class Chapter:
    title: str
    start: float
    end: float


@dataclass(frozen=True)
class Screen:
    """An application's window the film shows as the application does, with its labels (INTERFACE.md)."""
    start: float  # seconds: the window is on screen, still, from here
    end: float
    box: tuple[float, float, float, float]  # x, y, width, height of its outline in the 1920x1080 frame
    labels: tuple[str, ...]  # the texts the window shows as labels: field names, column heads, tabs, buttons
    window: str | None = None  # which window: entries with one name are one window (a loose entry needs it)
    view: tuple[float, float, float, float] = (0.0, 0.0, 1920.0, 1080.0)  # the part of the frame it is shown in
    to: tuple[float, float, float, float] | None = None  # its box at `end`, reached in a straight line from `box`

    @property
    def whole(self) -> bool:
        """The window stands still and whole in its view, WHOLE_MARGIN inside it. Otherwise it is loose (a
        close shot, a window moving, coming or going), and `box` is its outline as if the frame had no edge."""
        x, y, w, h = self.box
        vx, vy, vw, vh = self.view
        if self.window is None and self.to is None and self.view == (0.0, 0.0, 1920.0, 1080.0):
            return True  # an entry of change 5, read as it was: whole, its outline checked as declared
        return self.to is None and x >= vx + WHOLE_MARGIN and y >= vy + WHOLE_MARGIN and \
            x + w <= vx + vw - WHOLE_MARGIN and y + h <= vy + vh - WHOLE_MARGIN

    def box_at(self, t: float) -> tuple[float, float, float, float]:
        """Its box at time t: `box` at start, `to` at end, a straight line between."""
        if self.to is None:
            return self.box
        u = min(max((t - self.start) / (self.end - self.start), 0.0), 1.0)
        return tuple(a + (b - a) * u for a, b in zip(self.box, self.to))

    def occupies(self, t: float) -> tuple[float, float, float, float] | None:
        """What it covers of the frame at time t: its box then, clipped to its view (None if nothing)."""
        x, y, w, h = self.box_at(t)
        vx, vy, vw, vh = self.view
        x0, y0, x1, y1 = max(x, vx), max(y, vy), min(x + w, vx + vw), min(y + h, vy + vh)
        return (x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else None


LABEL_CHARS, LABEL_WORDS, MOST_LABELS = 40, 4, 80  # a label names a field; it is not a sentence
MOST_FRAME = 0.75  # a window's box covers at most this share of the frame: a screen shown whole is about 0.7
WHOLE_MARGIN = 8  # px a whole window keeps inside its view (checks.outlined asks the same of the frame)


def words_of(label: str) -> list[str]:
    """A label's words as the term check reads them (checks.plain_words): "A.quorum.approves" is three."""
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", label.lower().replace("-", " "))


@dataclass(frozen=True)
class Film:
    video: Path  # the copy taken when the film was announced
    request: str
    minutes: float  # the length that was asked for
    typing: bool  # the request asks to see something typed, so keys must be heard
    chapters: tuple[Chapter, ...]
    sentences: tuple[Sentence, ...]
    sounds: tuple[Sound, ...]
    helpers: tuple[str, ...] = ()  # processes the maker kept warm between films, as it declares them
    source: Path | None = None  # the page, code or article the request came with
    screens: tuple[Screen, ...] = ()  # declared application windows, whose labels may be shown before their sentences
    audience: str | None = None  # who watches and what they already know, from the topic (the person who
                                 # asks); never from the manifest, so nothing the maker writes sets or widens it
    work: Path | None = None  # where measurements of this copy are kept; the harness makes it fresh and empty
    sfx: Path | None = None  # the sound effects alone, as long as the film; there when sounds are declared

    def __post_init__(self):
        if self.work is None:  # a film checked by hand keeps its measurements beside it
            object.__setattr__(self, "work", self.video.parent / "measured")


@dataclass
class Result:
    check: str  # short name, e.g. "voice says the narration"
    standard: str  # "delivery", "attention", "room to breathe", "terms", "picture", "cast", "sound", "words"
    passed: bool | None  # None: no verdict (a judge did not answer, or the film declares nothing to test)
    detail: str  # one line a builder can act on, with times in seconds where it applies
    measured: dict = field(default_factory=dict)


def _field(obj, key, kind, where):
    name = f"{where}.{key}" if where else key
    if not isinstance(obj, dict) or key not in obj:
        raise ValueError(f"film.json has no {name}")
    value = obj[key]
    if kind is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"film.json: {name} must be a finite number, not {value!r}")
        return float(value)
    if kind is int and isinstance(value, bool) or not isinstance(value, kind):
        raise ValueError(f"film.json: {name} must be {kind.__name__}, not {type(value).__name__}")
    return value


def _span(obj, where) -> tuple[float, float]:
    start, end = _field(obj, "start", float, where), _field(obj, "end", float, where)
    if not 0 <= start < end:
        raise ValueError(f"film.json: {where} needs 0 <= start < end, has {start}..{end}")
    return start, end


def overlap_time(a: Screen, b: Screen, lo: float, hi: float) -> float | None:
    """A moment in [lo, hi) at which a and b, each its box then clipped to its view, overlap; None if
    there is none, at any moment. Each edge moves in a straight line, so the overlap (the least of the
    gaps between a right or bottom edge and a left or top edge, all linear in t) is a minimum of linear
    functions: it is largest at lo, at hi or where two of them cross, and only those are tried. Two
    windows that do not move are compared exactly, as change 5 compared them."""
    if a.to is None and b.to is None:
        p, q = a.occupies(lo), b.occupies(lo)
        return lo if p and q and max(p[0], q[0]) < min(p[0] + p[2], q[0] + q[2]) and \
            max(p[1], q[1]) < min(p[1] + p[3], q[1] + q[3]) else None
    def edges(s: Screen, axis: int):  # (left/top edges, right/bottom edges) as (value at lo, slope)
        p0, p1 = s.box_at(lo), s.box_at(hi)
        lin = lambda v0, v1: (v0, (v1 - v0) / (hi - lo))  # noqa: E731
        near = lin(p0[axis], p1[axis])
        far = lin(p0[axis] + p0[axis + 2], p1[axis] + p1[axis + 2])
        v0, v1 = s.view[axis], s.view[axis] + s.view[axis + 2]
        return [near, (v0, 0.0)], [far, (v1, 0.0)]
    gaps = []
    for axis in (0, 1):
        la, ra = edges(a, axis)
        lb, rb = edges(b, axis)
        for r in ra + rb:
            for left in la + lb:
                gaps.append((r[0] - left[0], r[1] - left[1]))  # right minus left: (value at lo, slope)
    times = {lo, hi}
    for k, (c1, m1) in enumerate(gaps):
        for c2, m2 in gaps[k + 1:]:
            if m1 != m2:
                u = (c2 - c1) / (m1 - m2)
                if 0 < u < hi - lo:
                    times.add(lo + u)
    for t in sorted(times):
        if min(c + m * (t - lo) for c, m in gaps) > 1e-6:
            return min(t, max(lo, hi - 1e-6))
    return None


def _rect(obj, key, where) -> tuple[float, float, float, float]:
    r = _field(obj, key, list, where)
    if len(r) != 4 or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in r):
        raise ValueError(f"film.json: {where}.{key} must be four finite numbers: x, y, width, height")
    return tuple(map(float, r))


def _strings(obj, key, where) -> tuple[str, ...]:
    items = _field(obj, key, list, where) if key in obj else []
    if not all(isinstance(x, str) for x in items):
        raise ValueError(f"film.json: {where + '.' if where else ''}{key} must be a list of strings")
    return tuple(items)


def load_film(video: Path, manifest: Path, topic: dict, work: Path | None = None) -> Film:
    """Build a Film from the copied files and the topic. Raises ValueError naming the field that is
    missing or wrong, so a maker cannot slip a NaN, a negative time or a chapter that is not there past
    the checks."""
    try:
        data = json.loads(manifest.read_text())
    except (OSError, ValueError) as e:
        raise ValueError(f"film.json does not read as JSON: {e}") from None
    if not isinstance(data, dict):
        raise ValueError("film.json must be an object")
    chapters = []
    for i, c in enumerate(_field(data, "chapters", list, "")):
        chapters.append(Chapter(_field(c, "title", str, f"chapters[{i}]"), *_span(c, f"chapters[{i}]")))
    if not chapters:
        raise ValueError("film.json: chapters is empty")
    sentences = []
    for i, s in enumerate(_field(data, "sentences", list, "")):
        where = f"sentences[{i}]"
        chapter = _field(s, "chapter", int, where)
        if not 0 <= chapter < len(chapters):
            raise ValueError(f"film.json: {where}.chapter is {chapter}, but there are {len(chapters)} chapters")
        sentences.append(Sentence(_field(s, "text", str, where), *_span(s, where), chapter, _strings(s, "introduces", where)))
    sounds = []
    for i, s in enumerate(_field(data, "sounds", list, "") if "sounds" in data else []):
        kind, t = _field(s, "kind", str, f"sounds[{i}]"), _field(s, "t", float, f"sounds[{i}]")
        if kind not in ("key", "click") or t < 0:
            raise ValueError(f"film.json: sounds[{i}] must be a key or click at t >= 0, is {kind} at {t}")
        sounds.append(Sound(kind, t))
    if len({s.t for s in sounds}) < len(sounds):
        raise ValueError("film.json: two sounds share a time")
    screens = []
    for i, sc in enumerate(_field(data, "screens", list, "") if "screens" in data else []):
        where = f"screens[{i}]"
        x, y, w, h = _rect(sc, "box", where)
        view = _rect(sc, "view", where) if "view" in sc else (0.0, 0.0, 1920.0, 1080.0)
        if view[0] < 0 or view[1] < 0 or view[2] <= 0 or view[3] <= 0 or view[0] + view[2] > 1920 or view[1] + view[3] > 1080:
            raise ValueError(f"film.json: {where}.view must lie inside the 1920x1080 frame, is {list(view)}")
        window = _field(sc, "window", str, where) if "window" in sc else None
        if window is not None and not window.strip():
            raise ValueError(f"film.json: {where}.window must name the window")
        labels = _strings(sc, "labels", where)
        if not labels or len(labels) > MOST_LABELS or any(
                not re.search(r"[A-Za-z0-9]", t) or len(t) > LABEL_CHARS or len(words_of(t)) > LABEL_WORDS for t in labels):
            raise ValueError(f"film.json: {where}.labels must be 1 to {MOST_LABELS} labels, each a name of at most "
                             f"{LABEL_WORDS} words and {LABEL_CHARS} characters")
        to = _rect(sc, "to", where) if "to" in sc else None
        screen = Screen(*_span(sc, where), (x, y, w, h), labels, window, view, to)
        if w <= 0 or h <= 0 or (to is not None and (to[2] <= 0 or to[3] <= 0)):
            raise ValueError(f"film.json: {where}.box and .to must have a width and a height")
        if screen.whole:
            if x < 0 or y < 0 or x + w > 1920 or y + h > 1080:
                raise ValueError(f"film.json: {where}.box must lie inside the 1920x1080 frame, is {[x, y, w, h]}")
            if w * h > MOST_FRAME * 1920 * 1080:
                raise ValueError(f"film.json: {where}.box covers {w * h / (1920 * 1080):.0%} of the frame; a window covers "
                                 f"at most {MOST_FRAME:.0%}")
        elif window is None:  # loose: a close shot, a window moving, coming or going; it must say which window
            raise ValueError(f"film.json: {where}.box is not whole and still inside its view, so the entry is loose "
                             "and must name its window")
        screens.append(screen)
    for i, sc in enumerate(screens):  # a loose entry shows exactly the labels of the same window shown whole
        if not sc.whole and not any(o.whole and o.window == sc.window and sorted(o.labels) == sorted(sc.labels)
                                    for o in screens):
            raise ValueError(f"film.json: screens[{i}] is a loose entry of window {sc.window!r}, and no whole entry of "
                             "that window has exactly its labels")
    for i, a in enumerate(screens):  # no two windows shown at once lie over each other: each as its box then,
        for j in range(i):           # clipped to its view
            b = screens[j]
            lo, hi = max(a.start, b.start), min(a.end, b.end)
            if lo >= hi:
                continue
            t = overlap_time(a, b, lo, hi)
            if t is not None:
                raise ValueError(f"film.json: screens[{i}] overlaps screens[{j}] at {t:.2f} s")
    for t in sorted({sc.start for sc in screens}):  # the whole windows shown together stay in bounds
        now = [sc for sc in screens if sc.start <= t < sc.end and sc.whole]
        if sum(sc.box[2] * sc.box[3] for sc in now) > MOST_FRAME * 1920 * 1080 or sum(len(sc.labels) for sc in now) > MOST_LABELS:
            raise ValueError(f"film.json: the screens shown at {t:g} s: their whole windows cover more than "
                             f"{MOST_FRAME:.0%} of the frame, or hold more than {MOST_LABELS} labels together")
    sfx = manifest.parent / "sfx.wav"
    return Film(
        video=video,
        request=topic["request"],
        minutes=float(topic["minutes"]),
        typing=bool(topic.get("typing", False)),
        source=Path(topic["source"]) if topic.get("source") else None,
        audience=topic.get("audience") or None,  # the topic's, never the manifest's
        chapters=tuple(chapters),
        sentences=tuple(sentences),
        sounds=tuple(sounds),
        screens=tuple(screens),
        helpers=_strings(data, "helpers", ""),
        work=work,
        sfx=sfx if sfx.is_file() else None,
    )
