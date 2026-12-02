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


LABEL_CHARS, LABEL_WORDS, MOST_LABELS = 40, 4, 80  # a label names a field; it is not a sentence
MOST_FRAME = 0.75  # a window's box covers at most this share of the frame: a screen shown whole is about 0.7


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
        box = _field(sc, "box", list, where)
        if len(box) != 4 or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in box):
            raise ValueError(f"film.json: {where}.box must be four finite numbers: x, y, width, height")
        x, y, w, h = map(float, box)
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > 1920 or y + h > 1080:
            raise ValueError(f"film.json: {where}.box must lie inside the 1920x1080 frame, is {box}")
        labels = _strings(sc, "labels", where)
        if not labels or len(labels) > MOST_LABELS or any(
                not re.search(r"[A-Za-z0-9]", t) or len(t) > LABEL_CHARS or len(words_of(t)) > LABEL_WORDS for t in labels):
            raise ValueError(f"film.json: {where}.labels must be 1 to {MOST_LABELS} labels, each a name of at most "
                             f"{LABEL_WORDS} words and {LABEL_CHARS} characters")
        if w * h > MOST_FRAME * 1920 * 1080:
            raise ValueError(f"film.json: {where}.box covers {w * h / (1920 * 1080):.0%} of the frame; a window covers "
                             f"at most {MOST_FRAME:.0%}")
        screen = Screen(*_span(sc, where), (x, y, w, h), labels)
        for j, other in enumerate(screens):  # two windows at once must not overlap, or one could hide the other
            if other.start < screen.end and screen.start < other.end and \
                    max(x, other.box[0]) < min(x + w, other.box[0] + other.box[2]) and \
                    max(y, other.box[1]) < min(y + h, other.box[1] + other.box[3]):
                raise ValueError(f"film.json: {where} overlaps screens[{j}] in time and place")
        screens.append(screen)
    for t in sorted({sc.start for sc in screens}):  # at any moment, all windows shown together stay in bounds
        now = [sc for sc in screens if sc.start <= t < sc.end]
        if sum(sc.box[2] * sc.box[3] for sc in now) > MOST_FRAME * 1920 * 1080 or sum(len(sc.labels) for sc in now) > MOST_LABELS:
            raise ValueError(f"film.json: the screens shown at {t:g} s cover more than {MOST_FRAME:.0%} of the frame "
                             f"or hold more than {MOST_LABELS} labels together")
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
