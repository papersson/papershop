"""The few types every part of the verifier shares.

A film maker hands over two files, `film.mp4` and `film.json` (INTERFACE.md). The harness copies
them the moment the film is announced, and everything else judges that copy: `media` measures it,
`checks` decides the standards a measurement can decide, `judges` asks three model families about
the rest. Each of them returns `Result`s.
"""
from __future__ import annotations

import json
import math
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
        helpers=_strings(data, "helpers", ""),
        work=work,
        sfx=sfx if sfx.is_file() else None,
    )
