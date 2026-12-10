"""Wire format shared by the review builder and ArtifactData importer (schema 1)."""
from typing import TypedDict


class Term(TypedDict):
    id: str
    term: str
    kind: str
    section: str
    is_not: str
    retires: list[str]


class Glossary(TypedDict):
    sections: list[dict[str, str]]
    entries: list[Term]


class Part(TypedDict):
    id: str
    name: str
    box: list[float]


class Word(TypedDict):
    text: str
    start: float
    end: float


class Sentence(TypedDict):
    id: str
    number: int
    text: str
    start: float
    end: float
    chapter: str
    beat: str
    words: list[Word]
    parts: list[Part]


class Chapter(TypedDict):
    id: str
    title: str
    start: float
    end: float


class Beat(TypedDict):
    id: str
    chapter: str
    start: float
    text: str


class Cut(TypedDict):
    id: int
    duration: float
    title: str
    chapters: list[Chapter]
    beats: list[Beat]
    sentences: list[Sentence]
    fps: int


class Timeline(TypedDict):
    schema: int
    current: int
    cuts: list[Cut]


class Anchor(TypedDict, total=False):
    cut: int
    sentence_id: str | None
    sentence_ids: list[str]
    quote: str
    prefix: str
    suffix: str
    start: float
    end: float
    part_id: str | None
    orphaned: bool


class Note(TypedDict, total=False):
    id: str
    schema: int
    type: str
    round: int
    closed: bool
    status: str
    scope: str
    intent: str
    text: str
    term_ids: list[str]
    anchor: Anchor
    placement: Anchor
    reply: str
    reason: str
    created_at: str


class Notes(TypedDict):
    schema: int
    notes: list[Note]
