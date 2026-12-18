"""The film's folder (DESIGN.md, "The film's folder"), the cache inside it, the manifest and the join.

Everything here is written under a temporary name and renamed, so a file that exists is complete.
The cache holds what is costly and follows from text alone: compiled drawings and rendered chapters,
keyed by the text they were made from and the code that made them. It lives in the film's own
`.cache/`, so a redo reuses what did not change and a new film starts with nothing
(verifier/INTERFACE.md, "Warm helpers").
"""
from __future__ import annotations

import contextlib
import errno
import fcntl
import functools
import hashlib
import inspect
import io
import json
import math
import os
import pickle
import re
import shutil
import stat
import sys
import tempfile
import textwrap
import threading
import time
import wave
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Literal, TypedDict, TypeGuard, overload, override

import numpy as np

from . import cast, screens, story, words
from .pictures import frames

HELPERS = ["voice pool (film.words) kept warm between films, idle for at most 30 minutes"]
_CODE = Path(__file__).parent

DRAWING_CODE = ("cast.py", "story.py")
FRAMES_CODE = (
    "cast.py",
    "direction.py",
    "figure.py",
    "pictures/figure.py",
    "pictures/continuity.py",
    "pictures/frames.py",
    "pictures/raster.c",
    *(p.relative_to(_CODE).as_posix() for p in sorted((_CODE / "pictures/stage").glob("*.py"))),
    "screens.py",
    "story.py",
)
SEGMENT_CODE = ("pictures/frames.py", "pictures/raster.c")
SOUND_CODE = (
    "pictures/frames.py", "sound.py", "sounds/keys/provenance.json", "sounds/contact/provenance.json",
    *(p.relative_to(_CODE).as_posix() for p in sorted((_CODE / "sounds/keys").glob("key-*.wav"))),
    *(p.relative_to(_CODE).as_posix() for p in sorted((_CODE / "sounds/contact").glob("*.wav"))),
)
JOIN_CODE = ("pictures/frames.py",)
FILM_CODE = ("folder.py", "pictures/frames.py")


@functools.lru_cache(maxsize=0)  # keep cache_clear API; always fingerprint current bytes
def code_for(*relpaths: str) -> str:
    """SHA-256[:16] of the named source files under film/: each result hashes only what it runs."""
    h = hashlib.sha256()
    for rel in sorted(set(relpaths)):
        p = _CODE / rel
        h.update(rel.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:16]


@functools.cache
def fonts_digest(names: tuple[str, ...] | None = None) -> str:
    """SHA-256[:16] of the film's font bytes (all .otf and .ttf under film/fonts/ unless named)."""
    fonts_dir = _CODE / "fonts"
    if names is not None:
        paths = [fonts_dir / n for n in sorted(names)]
    else:
        paths = sorted(
            (p for p in fonts_dir.iterdir()
             if len(p.name) >= 5 and p.name.endswith((".otf", ".ttf")) and p.is_file()),
            key=lambda p: p.name,
        )
    h = hashlib.sha256()
    for p in paths:
        h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:16]


class _ToolIdLookup:
    """Cheap stable identity of an external binary (film-raster, ffmpeg), pinned once per build
    to the same resolved absolute path that frames executes."""

    def __call__(self, name: str) -> str:
        return frames.tool_id(name)

    def cache_clear(self) -> None:
        frames.clear_tool_cache()


tool_id = _ToolIdLookup()


@functools.cache
def code() -> str:
    """Render-path code fingerprint (excludes judge, score, lint, checked, writers, prompts)."""
    return code_for(*FRAMES_CODE, *SOUND_CODE, "folder.py")


def key(*parts: object) -> str:
    return hashlib.sha256(json.dumps(list(parts)).encode()).hexdigest()[:32]


def _same_bytes(path: Path, raw: bytes) -> bool:
    try:
        st = path.lstat()
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or st.st_size != len(raw):
        return False
    try:
        return path.read_bytes() == raw
    except OSError:
        return False


def put(path: Path, data: bytes | str) -> Path:
    raw = data.encode() if isinstance(data, str) else data
    if _same_bytes(path, raw):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(raw)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def _accepts_kw(fn: Callable[..., object], name: str) -> bool:
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def _mux_key() -> str:
    return key(code_for(*JOIN_CODE), tool_id("ffmpeg"))


@dataclass(frozen=True)
class ChapterRef:
    """Separate kept picture and sound cache entries for one chapter."""
    pic: Path
    sound: Path

    @property
    def name(self) -> str:
        return json.dumps({"mux": _mux_key(), "pic": self.pic.name, "sound": self.sound.name}, sort_keys=True)


def _entry_paths(e: Path | ChapterRef) -> tuple[Path, Path, Path, Path]:
    """Return (meta_path, pic_path, audio_path, fx_path) for either a ChapterRef or a legacy chapter Path."""
    if isinstance(e, ChapterRef):
        return e.pic / "meta.json", e.pic / "pic.mp4", e.sound / "sound.aac", e.sound / "fx.npy"
    audio = e / "sound.aac" if (e / "sound.aac").exists() else e / "sound.m4a"
    return e / "meta.json", e / "pic.mp4", audio, e / "fx.npy"


def _read_frames_index(frames_dir: Path) -> tuple[dict[str, dict[str, object]], dict[str, float]]:
    """Read `.cache/frames/index.json`, returning (entries_by_key, touched_by_key).
    Legacy keys such as `sentences` are ignored."""
    idx = frames_dir / "index.json"
    if not idx.is_file():
        return {}, {}
    try:
        data: object = json.loads(idx.read_text())
    except (OSError, ValueError):
        return {}, {}
    if not isinstance(data, dict):
        return {}, {}
    raw_entries = data.get("entries")
    raw_touched = data.get("touched")
    if not isinstance(raw_entries, dict):
        return {}, {}
    entries: dict[str, dict[str, object]] = {
        str(k): {str(ek): ev for ek, ev in v.items()}
        for k, v in raw_entries.items()
        if isinstance(k, str) and isinstance(v, dict)
    }
    touched: dict[str, float] = (
        {
            str(k): float(v)
            for k, v in raw_touched.items()
            if isinstance(k, str) and isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        if isinstance(raw_touched, dict)
        else {}
    )
    return entries, touched


def _referenced_segments(frames_root: Path) -> set[str]:
    """Return every segment piece key referenced by a committed frames entry (`index.json` or legacy dir)."""
    used_segments: set[str] = set()
    if not frames_root.is_dir():
        return used_segments
    for p in frames_root.iterdir():
        if not p.is_dir():
            continue
        try:
            meta = json.loads((p / "meta.json").read_text())
        except (OSError, ValueError):
            continue
        pieces = meta.get("pieces")
        if isinstance(pieces, list):
            used_segments.update(pk for pk in pieces if isinstance(pk, str))
    idx_entries, _ = _read_frames_index(frames_root)
    for meta in idx_entries.values():
        pieces = meta.get("pieces")
        if isinstance(pieces, list):
            used_segments.update(pk for pk in pieces if isinstance(pk, str))
    return used_segments


def _entry_meta_bytes(e: Path | ChapterRef) -> bytes:
    """Canonical metadata bytes for a chapter entry (from legacy `meta.json` or `.cache/frames/index.json`)."""
    meta_p, _, _, _ = _entry_paths(e)
    if meta_p.is_file():
        return meta_p.read_bytes()
    if isinstance(e, ChapterRef):
        entries, _ = _read_frames_index(e.pic.parent)
        meta = entries.get(e.pic.name)
        if meta is not None:
            return json.dumps(meta, sort_keys=True).encode()
    raise FileNotFoundError(f"missing chapter metadata for {e}")


def _is_num(v: object) -> TypeGuard[int | float]:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _is_int(v: object) -> TypeGuard[int]:
    return isinstance(v, int) and not isinstance(v, bool)


class SentenceMeta(TypedDict):
    text: str
    start: float
    end: float
    introduces: list[object]


class FramesMeta(dict[str, object]):
    """Validated frames cache metadata: a real dict[str, object] with typed accessors for known keys."""

    @overload
    def __getitem__(self, key: Literal["frames"]) -> int: ...
    @overload
    def __getitem__(self, key: Literal["keys"]) -> list[float]: ...
    @overload
    def __getitem__(self, key: Literal["sentences"]) -> list[SentenceMeta]: ...
    @overload
    def __getitem__(self, key: Literal["seconds"]) -> float: ...
    @overload
    def __getitem__(self, key: Literal["chapter"]) -> int: ...
    @overload
    def __getitem__(self, key: Literal["pieces"]) -> list[str]: ...
    @overload
    def __getitem__(self, key: Literal["screens"]) -> list[object]: ...
    @overload
    def __getitem__(self, key: Literal["inputs"]) -> dict[str, object]: ...
    @overload
    def __getitem__(self, key: str) -> object: ...

    @override
    def __getitem__(self, key: str) -> object:
        return super().__getitem__(key)

    @overload
    def get(self, key: Literal["seconds"], /) -> float | None: ...
    @overload
    def get(self, key: Literal["seconds"], default: float, /) -> float: ...
    @overload
    def get(self, key: Literal["pieces"], /) -> list[str] | None: ...
    @overload
    def get[T](self, key: Literal["pieces"], default: T, /) -> list[str] | T: ...
    @overload
    def get(self, key: Literal["inputs"], /) -> dict[str, object] | None: ...
    @overload
    def get(self, key: Literal["enters"], /) -> list[float] | None: ...
    @overload
    def get(self, key: Literal["clicks"], /) -> list[float] | None: ...
    @overload
    def get(self, key: Literal["contacts"], /) -> list[tuple[str, float]] | None: ...
    @overload
    def get(self, key: object, default: object = None, /) -> object: ...

    @override
    def get(self, key: object, default: object = None, /) -> object:
        return super().get(key, default)


def _parse_frames_meta(meta: object) -> FramesMeta | None:
    if not isinstance(meta, dict):
        return None
    n_frames = meta.get("frames")
    if not (_is_int(n_frames) and n_frames >= 1):
        return None
    keys_raw = meta.get("keys")
    if not isinstance(keys_raw, list) or not all(_is_num(k) for k in keys_raw):
        return None
    keys_list = [float(k) for k in keys_raw]
    sents_raw = meta.get("sentences")
    if not isinstance(sents_raw, list):
        return None
    sents: list[SentenceMeta] = []
    for s in sents_raw:
        if not isinstance(s, dict):
            return None
        s_text = s.get("text")
        s_start = s.get("start")
        s_end = s.get("end")
        s_intro = s.get("introduces")
        if not isinstance(s_text, str) or not _is_num(s_start) or not _is_num(s_end) or not isinstance(s_intro, list):
            return None
        sents.append({"text": s_text, "start": float(s_start), "end": float(s_end), "introduces": list(s_intro)})
    out = FramesMeta({"frames": n_frames, "keys": keys_list, "sentences": sents})
    if "seconds" in meta:
        secs = meta["seconds"]
        if not (_is_num(secs) and secs > 0):
            return None
        out["seconds"] = float(secs)
    if "chapter" in meta:
        ch = meta["chapter"]
        if _is_int(ch):
            out["chapter"] = ch
    if "screens" in meta:
        scr = meta["screens"]
        if not isinstance(scr, list):
            return None
        out["screens"] = list(scr)
    if "pieces" in meta:
        pieces = meta["pieces"]
        if not isinstance(pieces, list) or not pieces or not all(isinstance(p, str) and p for p in pieces):
            return None
        out["pieces"] = [p for p in pieces if isinstance(p, str)]
    if "inputs" in meta:
        inp = meta["inputs"]
        if isinstance(inp, dict):
            out["inputs"] = {str(k): v for k, v in inp.items()}
    if "shortfalls" in meta:
        out["shortfalls"] = meta["shortfalls"]
    if "fps" in meta:
        fps_val = meta["fps"]
        if not (_is_int(fps_val) and fps_val in (30, 60)):
            return None
        out["fps"] = fps_val
    for cue_key in ("enters", "clicks"):
        if cue_key in meta:
            raw_cues = meta[cue_key]
            if not isinstance(raw_cues, list) or not all(_is_num(k) for k in raw_cues):
                return None
            out[cue_key] = [float(k) for k in raw_cues]
    if "contacts" in meta:
        raw_contacts = meta["contacts"]
        if not isinstance(raw_contacts, list):
            return None
        parsed_contacts: list[tuple[str, float]] = []
        for pair in raw_contacts:
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or not isinstance(pair[0], str)
                or not _is_num(pair[1])
            ):
                return None
            parsed_contacts.append((pair[0], float(pair[1])))
        out["contacts"] = parsed_contacts
    return out


def _valid_frames_meta(meta: object) -> bool:
    return _parse_frames_meta(meta) is not None


def _valid_sound_meta(meta: object) -> tuple[bool, bool]:
    """Return (valid, needs_fx) for a sound cache entry's metadata."""
    if not isinstance(meta, dict):
        return False, False
    samples = meta.get("samples")
    if not (_is_int(samples) and samples >= 0):
        return False, False
    keys = meta.get("keys")
    if not (_is_int(keys) and keys >= 0):
        return False, False
    contacts = meta.get("contacts", 0)
    if not (_is_int(contacts) and contacts >= 0):
        return False, False
    return True, (keys > 0 or contacts > 0)


_INIT_PREFIX = ".init-"
_WORK_PREFIX = ".work-"


def _try_remove_work(p: Path, when: float, cut: float) -> None:
    """Remove an abandoned work directory iff no live process holds its flock.
    Age alone never marks a locked work directory as abandoned."""
    lock_path = p / ".lock"
    try:
        lf = open(lock_path, "r+b")
    except FileNotFoundError:
        if when < cut:
            shutil.rmtree(p, ignore_errors=True)
        return
    except OSError:
        return
    try:
        try:
            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        shutil.rmtree(p, ignore_errors=True)
    finally:
        try:
            lf.close()
        except OSError:
            pass


def _try_unlink_temp(p: Path) -> None:
    """Remove an abandoned segment temp file iff no live worker holds an flock on it."""
    try:
        fd = os.open(p, os.O_RDONLY | os.O_CLOEXEC)
    except OSError:
        return
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


Command = Literal["make", "redo", "qc"]
TargetKind = Literal["plan", "chapter", "drawing"]
RefusedKind = Literal["refused_attempt", "placeholder_card"]
REFUSED_FILE: str = "refused.json"


@dataclass(frozen=True)
class RefusalRecord:
    """One refusal a chapter stood built with when all writer attempts were refused."""
    id: str
    line: int
    sentence: int | None
    reason: str


@dataclass(frozen=True)
class RefusedChapter:
    """Marker kept in `<film>/refused.json` for a chapter built from a refused attempt or placeholder card."""
    chapter: int
    kind: RefusedKind
    card: str | None
    refusals: tuple[RefusalRecord, ...]


def read_refused(root: Path) -> dict[int, RefusedChapter]:
    """Read `<film>/refused.json`, returning `{chapter_n: RefusedChapter}` (empty when absent)."""
    path = root / REFUSED_FILE
    if not path.is_file():
        return {}
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[int, RefusedChapter] = {}
    for key_str, item in raw.items():
        if not isinstance(item, dict):
            continue
        raw_ch: object = item.get("chapter")
        if isinstance(raw_ch, int) and not isinstance(raw_ch, bool):
            ch_n = raw_ch
        elif isinstance(key_str, str) and key_str.isdigit():
            ch_n = int(key_str)
        else:
            continue
        raw_kind: object = item.get("kind")
        if raw_kind == "refused_attempt":
            kind: RefusedKind = "refused_attempt"
        elif raw_kind == "placeholder_card":
            kind = "placeholder_card"
        else:
            continue
        raw_card: object = item.get("card")
        card: str | None = raw_card if isinstance(raw_card, str) else None
        raw_refs: object = item.get("refusals")
        recs: list[RefusalRecord] = []
        if isinstance(raw_refs, list):
            for entry in raw_refs:
                if not isinstance(entry, dict):
                    continue
                r_id: object = entry.get("id")
                r_line: object = entry.get("line")
                r_sent: object = entry.get("sentence")
                r_reason: object = entry.get("reason")
                if (
                    isinstance(r_id, str)
                    and isinstance(r_line, int)
                    and not isinstance(r_line, bool)
                    and (r_sent is None or (isinstance(r_sent, int) and not isinstance(r_sent, bool)))
                    and isinstance(r_reason, str)
                ):
                    recs.append(RefusalRecord(id=r_id, line=r_line, sentence=r_sent, reason=r_reason))
        out[ch_n] = RefusedChapter(chapter=ch_n, kind=kind, card=card, refusals=tuple(recs))
    return out


def write_refused(root: Path, refused: Mapping[int, RefusedChapter]) -> None:
    """Atomically write `<film>/refused.json`, or unlink it when `refused` is empty."""
    path = root / REFUSED_FILE
    if not refused:
        path.unlink(missing_ok=True)
        return
    payload: dict[str, object] = {}
    for ch_n in sorted(refused):
        rc = refused[ch_n]
        payload[str(ch_n)] = {
            "chapter": rc.chapter,
            "kind": rc.kind,
            "card": rc.card,
            "refusals": [
                {"id": r.id, "line": r.line, "sentence": r.sentence, "reason": r.reason}
                for r in rc.refusals
            ],
        }
    put(path, json.dumps(payload, indent=1, sort_keys=True) + "\n")


def clear_refused(root: Path, chapter: int) -> bool:
    """Remove `chapter` from `<film>/refused.json`; return True if it was marked refused."""
    cur = read_refused(root)
    if chapter not in cur:
        return False
    cur.pop(chapter, None)
    write_refused(root, cur)
    return True


def clear_all_refused(root: Path) -> None:
    """Remove `<film>/refused.json` if present."""
    (root / REFUSED_FILE).unlink(missing_ok=True)


@dataclass(frozen=True)
class AttemptRecorder:
    """Binds a film folder and target metadata so a writer or check appends attempt records."""
    folder: Folder
    command: Command
    for_: TargetKind
    chapter: int | None = None
    drawing: str | None = None
    writer: int = 1
    scope: str | None = None
    on_record: Callable[[str, tuple[story.Refusal, ...], bool], object] | None = None

    def for_writer(self, writer: int) -> AttemptRecorder:
        return AttemptRecorder(
            self.folder, self.command, self.for_, self.chapter, self.drawing,
            writer, self.scope, self.on_record,
        )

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
    ) -> None:
        if self.on_record is not None:
            self.on_record(text, refusals, accepted)
        self.folder.record_attempt(
            command=self.command,
            for_=self.for_,
            chapter=self.chapter,
            drawing=self.drawing,
            writer=self.writer,
            attempt=attempt,
            repair=repair,
            accepted=accepted,
            taken=taken,
            refusals=refusals,
            text=text,
            tokens=tokens,
            seconds=seconds,
            scope=self.scope,
        )


@dataclass(frozen=True)
class ChapterSnapshot:
    """Exact byte snapshot of one chapter's published source, cast, video, and cache pointer."""
    chapter: int
    chapter_txt: bytes | None
    chapter_mp4: bytes | None
    chapter_from: bytes | None
    plan_txt: bytes | None
    cast_files: tuple[tuple[str, bytes], ...]


class Folder:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.cache = self.root / ".cache"
        self.t0 = time.monotonic()
        self.compiled_drawings: set[str] = set()
        self._work_locks: dict[Path, IO[bytes]] = {}
        self._work_lock_guard = threading.Lock()
        self._attempts_lock = threading.Lock()
        self._attempts_warned = False

    def __truediv__(self, name: str) -> Path:
        return self.root / name

    def write(self, name: str, text: str) -> Path:
        return put(self.root / name, text)

    @contextlib.contextmanager
    def publish_lock(self) -> Generator[None]:
        """Serialize chapter and film publication transactions on this film folder via flock in .cache/."""
        self.cache.mkdir(parents=True, exist_ok=True)
        with open(self.cache / ".publish.lock", "a+b") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf, fcntl.LOCK_UN)

    def snapshot_chapter(self, n: int) -> ChapterSnapshot:
        """Capture exact bytes of chapter `n`'s text, video, `.from` ref, `plan.txt`, and `cast/` files."""
        def _read_opt(p: Path) -> bytes | None:
            return p.read_bytes() if p.is_file() else None

        with self.publish_lock():
            ch_txt = _read_opt(self.root / f"ch{n}.txt")
            ch_mp4 = _read_opt(self.root / f"ch{n}.mp4")
            ch_from = _read_opt(self.cache / f"ch{n}.from")
            plan_txt = _read_opt(self.root / "plan.txt")
            cast_dir = self.root / "cast"
            cast_files: tuple[tuple[str, bytes], ...] = (
                tuple(
                    (p.name, p.read_bytes())
                    for p in sorted(cast_dir.iterdir())
                    if p.is_file()
                )
                if cast_dir.is_dir()
                else ()
            )
        return ChapterSnapshot(
            chapter=n,
            chapter_txt=ch_txt,
            chapter_mp4=ch_mp4,
            chapter_from=ch_from,
            plan_txt=plan_txt,
            cast_files=cast_files,
        )

    def restore_chapter(
        self,
        snap: ChapterSnapshot,
        *,
        restore_plan: bool = False,
        restore_cast: bool = True,
        keep_cast: frozenset[str] = frozenset(),
    ) -> None:
        """Restore chapter `snap.chapter`'s files byte for byte from `snap` under `publish_lock`."""
        def _restore_opt(p: Path, data: bytes | None) -> None:
            if data is None:
                p.unlink(missing_ok=True)
            else:
                put(p, data)

        with self.publish_lock():
            _restore_opt(self.root / f"ch{snap.chapter}.txt", snap.chapter_txt)
            _restore_opt(self.root / f"ch{snap.chapter}.mp4", snap.chapter_mp4)
            _restore_opt(self.cache / f"ch{snap.chapter}.from", snap.chapter_from)
            if restore_plan:
                _restore_opt(self.root / "plan.txt", snap.plan_txt)
            if restore_cast:
                cast_dir = self.root / "cast"
                expected = dict(snap.cast_files)
                for name, data in expected.items():
                    put(cast_dir / name, data)
                if cast_dir.is_dir():
                    for p in list(cast_dir.iterdir()):
                        if p.is_file() and p.name not in expected and p.name not in keep_cast:
                            p.unlink(missing_ok=True)

    def time(self, step: str, start: float, end: float, after: list[str], **extra: object) -> None:
        """One line of times.jsonl: seconds since the film began, dependencies, and optional work metadata."""
        rec = {
            "step": step,
            "start": round(start - self.t0, 3),
            "end": round(end - self.t0, 3),
            "after": after,
            **extra,
        }
        with open(self.root / "times.jsonl", "a") as f:
            f.write(json.dumps(rec) + "\n")

    def record_attempt(
        self,
        *,
        command: Command,
        for_: TargetKind,
        chapter: int | None,
        drawing: str | None,
        writer: int,
        attempt: int,
        repair: bool,
        accepted: bool,
        taken: bool,
        refusals: tuple[story.Refusal, ...],
        text: str,
        tokens: int | None,
        seconds: float,
        scope: str | None = None,
    ) -> None:
        """Append one attempt record as one JSON line to `<film folder>/attempts.jsonl` under a lock."""
        rec: dict[str, object] = {
            "command": command,
            "for": for_,
            "chapter": chapter,
            "drawing": drawing,
            "writer": writer,
            "attempt": attempt,
            "repair": repair,
            "accepted": accepted,
            "taken": taken,
            "refusals": [{"id": r.id, "line": r.line, "reason": r.reason} for r in refusals],
            "text": text,
            "tokens": tokens,
            "seconds": float(seconds),
        }
        if scope is not None:
            rec["scope"] = scope
        line = json.dumps(rec) + "\n"
        with self._attempts_lock:
            try:
                with open(self.root / "attempts.jsonl", "a", encoding="utf-8") as fh:
                    fh.write(line)
            except OSError as error:
                if not self._attempts_warned:
                    self._attempts_warned = True
                    msg = error.strerror or str(error)
                    print(
                        f"make: could not write attempts.jsonl: {msg}; going on without the record",
                        file=sys.stderr,
                    )

    def plan(self, *, text_min: int | None = None) -> story.Plan:
        """plan.txt as parsed, with its figures' drawings (`cast/<id>.svg` or `cast/<id>.py`) read beside it:
        the one way a film's plan is read back from its folder."""
        text = (self.root / "plan.txt").read_text()
        cast_dir = self.root / "cast"
        drawings = {p.stem: p.read_bytes().decode() for p in sorted(cast_dir.glob("*.svg"))} if cast_dir.is_dir() else {}
        scenes = {p.stem: p.read_bytes().decode() for p in sorted(cast_dir.glob("*.py"))} if cast_dir.is_dir() else {}
        return story.parse_plan(
            text, sum(line.startswith("H ") for line in text.splitlines()), drawings,
            scenes=scenes, text_min=text_min, on_disk=True,
        )

    def drawing_key(self, text: str, member: story.Member) -> str:
        return key(code_for(*DRAWING_CODE), text, repr(member))

    def drawing(
        self,
        text: str,
        member: story.Member,
        on_refusal: Callable[[story.Refusal], object] | None = None,
        *,
        cache: bool = True,
    ) -> cast.Drawing:
        """A drawer's text compiled, from the cache when it was compiled before. A pose too weak to see
        is accepted here: the drawing works, and nobody waits for a better one. With `cache=False`,
        reads an existing cache entry if present and compiles in memory on a miss without writing."""
        k = self.drawing_key(text, member)
        path = self.cache / "drawings" / f"{k}.pickle"
        try:
            loaded: object = pickle.loads(path.read_bytes())
            if isinstance(loaded, cast.Drawing):
                return loaded
        except (OSError, pickle.UnpicklingError, EOFError):
            pass
        try:
            d = cast.parse_drawing(text, member)
        except story.Refusal as r:
            if r.drawing is None:
                raise
            if on_refusal is not None:
                on_refusal(r)
            d = r.drawing
        if cache:
            put(path, pickle.dumps(d))
            self.compiled_drawings.add(k)
        return d

    def made(self, n: int, entry: Path | ChapterRef | None) -> None:
        """Record the entry chN.mp4 is made from; None, before it is replaced, so that a run killed while
        replacing it leaves no record, and the next run makes it again."""
        put(self.cache / f"ch{n}.from", entry.name if entry else "")

    def made_from(self, n: int) -> Path | ChapterRef | None:
        """The cache entry chN.mp4 was last made from, if the file is there and was made whole
        with the current mux code and ffmpeg."""
        p = self.cache / f"ch{n}.from"
        name = p.read_text() if p.exists() and (self.root / f"ch{n}.mp4").exists() else ""
        if not name:
            return None
        if name.startswith("{"):
            try:
                data = json.loads(name)
                if data.get("mux") != _mux_key():
                    return None
                return ChapterRef(self.cache / "frames" / data["pic"], self.cache / "sound" / data["sound"])
            except (ValueError, KeyError, TypeError):
                return None
        return self.cache / "chapters" / name

    def film_made(self, record: Mapping[str, object] | None) -> None:
        """Record what film.mp4, film.json and sfx.wav were made from; None while replacing them."""
        put(self.cache / "film.from", json.dumps(record, sort_keys=True) if record is not None and record else "")

    def film_made_from(self) -> dict[str, object] | None:
        """The record film.mp4 and film.json were last made from, if all expected outputs exist."""
        p = self.cache / "film.from"
        if not (p.exists() and (self.root / "film.mp4").exists() and (self.root / "film.json").exists()):
            return None
        raw = p.read_text()
        if not raw:
            return None
        try:
            data: object = json.loads(raw)
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        if data.get("has_sfx") and not (self.root / "sfx.wav").exists():
            return None
        if not data.get("has_sfx") and (self.root / "sfx.wav").exists():
            return None
        return {str(k): v for k, v in data.items()}

    def segment_path(self, k: str) -> Path:
        return self.cache / "segments" / f"{k}.h264"

    def frames_meta(self, entry: Path | ChapterRef) -> FramesMeta | None:
        """Read-only lookup of a frames cache entry's metadata (from legacy dir or `index.json`)."""
        pic = entry.pic if isinstance(entry, ChapterRef) else entry
        meta_p = pic / "meta.json"
        if meta_p.is_file():
            try:
                data: object = json.loads(meta_p.read_text())
                return _parse_frames_meta(data)
            except (OSError, ValueError):
                return None
        entries, _ = _read_frames_index(self.cache / "frames")
        return _parse_frames_meta(entries.get(pic.name))

    def _pieces_present(self, meta: Mapping[str, object]) -> bool:
        pieces = meta.get("pieces")
        if not isinstance(pieces, list) or not pieces:
            return False
        seg_dir = self.cache / "segments"
        checked: dict[str, int] = {}
        total_frames = 0
        for pk in pieces:
            if not isinstance(pk, str):
                return False
            if pk not in checked:
                pm = frames.piece_meta(seg_dir, pk)
                if pm is None:
                    return False
                checked[pk] = pm["frames"]
            total_frames += checked[pk]
        expected = meta.get("frames")
        if _is_int(expected) and total_frames != expected:
            return False
        return True

    def frames_entry_complete(self, entry: Path) -> bool:
        """Read-only completeness check for either a legacy frames directory or an indexed piece entry."""
        if entry.is_dir():
            return self._entry_complete(entry, "frames")
        meta = self.frames_meta(entry)
        return meta is not None and _valid_frames_meta(meta) and self._pieces_present(meta)

    def chapter_videos(
        self,
        entry: Path | ChapterRef,
        n: int | None = None,
        *,
        prefer_chapter_file: bool = False,
    ) -> list[Path]:
        """Video input file(s) for a chapter entry: legacy `pic.mp4`, the already-published
        `chN.mp4` (when `prefer_chapter_file` and `made_from(n) == entry`), or its piece `.mp4`s."""
        _, pic_p, _, _ = _entry_paths(entry)
        if pic_p.is_file():
            return [pic_p]
        if prefer_chapter_file and n is not None:
            ch_mp4 = self.root / f"ch{n}.mp4"
            if ch_mp4.is_file() and self.made_from(n) == entry:
                return [ch_mp4]
        meta = self.frames_meta(entry)
        if meta is None or "pieces" not in meta:
            raise FileNotFoundError(f"missing piece metadata for {entry}")
        pieces = meta["pieces"]
        if not isinstance(pieces, list):
            raise FileNotFoundError(f"missing piece metadata for {entry}")
        return [self.segment_path(str(pk)) for pk in pieces]

    def _entry_complete(self, entry: Path, bucket: str) -> bool:
        if not entry.is_dir():
            return False
        try:
            meta = json.loads((entry / "meta.json").read_text())
        except (OSError, ValueError):
            return False
        if bucket == "frames":
            if not _valid_frames_meta(meta):
                return False
            if (entry / "pic.mp4").is_file():
                return True
            return self._pieces_present(meta)
        if bucket == "sound":
            ok, needs_fx = _valid_sound_meta(meta)
            if not ok or not (entry / "sound.aac").is_file():
                return False
            return (entry / "fx.npy").is_file() if needs_fx else True
        return False

    def _cached_entry(self, bucket: str, k: str) -> Path | None:
        entry = self.cache / bucket / k
        try:
            os.utime(entry)  # in use: the newest are what `tidy` keeps
        except FileNotFoundError:  # never made, or removed by another run meanwhile: made (again) here
            return None
        return entry if self._entry_complete(entry, bucket) else None

    def _begin_entry(self, bucket: str, k: str) -> Path:
        bucket_dir = self.cache / bucket
        bucket_dir.mkdir(parents=True, exist_ok=True)
        init_work = Path(tempfile.mkdtemp(prefix=f"{_INIT_PREFIX}{k}.", dir=bucket_dir))
        lf = None
        try:
            lf = open(init_work / ".lock", "wb")
            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
            work = init_work.with_name(f"{_WORK_PREFIX}{init_work.name.removeprefix(_INIT_PREFIX)}")
            os.rename(init_work, work)
        except BaseException:
            if lf is not None:
                try:
                    lf.close()
                except OSError:
                    pass
            shutil.rmtree(init_work, ignore_errors=True)
            raise
        with self._work_lock_guard:
            self._work_locks[work] = lf
        return work

    def _release_work_lock(self, work: Path, unlink_under: Path | None = None) -> None:
        with self._work_lock_guard:
            lf = self._work_locks.pop(work, None)
        if unlink_under is not None:
            try:
                (unlink_under / ".lock").unlink(missing_ok=True)
            except OSError:
                pass
        if lf is not None:
            try:
                lf.close()
            except OSError:
                pass

    def discard_work(self, work: Path) -> None:
        """Delete an uncommitted work directory while still holding its lock, then release the lock."""
        shutil.rmtree(work, ignore_errors=True)
        self._release_work_lock(work)

    def _commit_entry(self, bucket: str, work: Path, k: str, meta: Mapping[str, object]) -> Path:
        try:
            frames.verify_pinned_tools()
            put(work / "meta.json", json.dumps(meta))
            if not self._entry_complete(work, bucket):
                shutil.rmtree(work, ignore_errors=True)
                raise ValueError(f"cannot commit incomplete {bucket} cache entry {k}")
            final = self.cache / bucket / k
            try:
                os.rename(work, final)
            except OSError as e:
                shutil.rmtree(work, ignore_errors=True)
                if e.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise
                # A second run on this folder may have won the rename; accept it only if it is complete.
                if not self._entry_complete(final, bucket):
                    raise RuntimeError(f"cache entry {final} already exists but is incomplete") from e
                return final
            self._release_work_lock(work, unlink_under=final)
            return final
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        finally:
            self._release_work_lock(work)

    def cached_frames(self, k: str) -> Path | None:
        hit = self._cached_entry("frames", k)
        if hit is not None:
            return hit
        entry = self.cache / "frames" / k
        return entry if self.frames_entry_complete(entry) else None

    def begin_frames(self, k: str) -> Path:
        return self._begin_entry("frames", k)

    def commit_frames(self, work: Path, k: str, meta: Mapping[str, object]) -> Path:
        return self._commit_entry("frames", work, k, meta)

    def commit_frames_pieces(self, k: str, meta: Mapping[str, object]) -> Path:
        """Record a piece-backed frames entry in `.cache/frames/index.json` without creating a
        per-key directory under `.cache/frames/` (all media lives in `.cache/segments/`)."""
        frames.verify_pinned_tools()
        if not _valid_frames_meta(meta):
            raise ValueError(f"cannot commit incomplete piece-backed frames entry {k}")
        frames_dir = self.cache / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        meta_dict = dict(meta)
        with self.publish_lock():
            if not self._pieces_present(meta_dict):
                raise ValueError(f"cannot commit incomplete piece-backed frames entry {k}")
            entries, touched = _read_frames_index(frames_dir)
            if entries.get(k) != meta_dict:
                entries[k] = meta_dict
                touched[k] = time.time()
                put(frames_dir / "index.json", json.dumps({"entries": entries, "touched": touched}, sort_keys=True))
        return frames_dir / k

    def cached_sound(self, k: str) -> Path | None:
        return self._cached_entry("sound", k)

    def begin_sound(self, k: str) -> Path:
        return self._begin_entry("sound", k)

    def commit_sound(self, work: Path, k: str, meta: Mapping[str, object]) -> Path:
        return self._commit_entry("sound", work, k, meta)

    def tidy(self, chapters: int, keep: int = 3, old: float = 600) -> None:
        """What runs leave behind in the caches: a killed run's work folders, and entries no chapter
        file is made from, beyond the `keep` newest of each chapter (an edit is often taken back). Only what
        has not been touched for `old` seconds, so a run beside this one keeps what it is making or using; a
        folder another run removes meanwhile is passed over."""
        cut = time.time() - old
        used: set[Path] = set()
        for n in range(1, chapters + 1):
            ref = self.made_from(n)
            if isinstance(ref, ChapterRef):
                used.add(ref.pic)
                used.add(ref.sound)
            elif ref is not None:
                used.add(ref)

        def seen(p: Path) -> tuple[float, object] | None:  # (when last touched, its chapter), or None for a folder gone meanwhile
            try:
                when = p.stat().st_mtime
            except OSError:
                return None
            try:
                return when, None if p.name.startswith(".") else json.loads((p / "meta.json").read_text()).get("chapter")
            except (OSError, ValueError):
                return when, None

        for bucket in ("chapters", "frames", "sound"):
            root = self.cache / bucket
            if not root.is_dir():
                continue
            spare = sorted(
                (
                    (p, s)
                    for p in root.iterdir()
                    if p.is_dir() and p not in used and not p.name.startswith(_INIT_PREFIX) and (s := seen(p))
                ),
                key=lambda e: -e[1][0],
            )
            count = {}
            for p, (when, n) in spare:
                if p.name.startswith("."):
                    _try_remove_work(p, when, cut)
                    continue
                count[n] = count.get(n, 0) + 1
                if count[n] > keep and when < cut:
                    shutil.rmtree(p, ignore_errors=True)

        frames_root = self.cache / "frames"
        idx_path = frames_root / "index.json"
        seg_root = self.cache / "segments"
        if idx_path.is_file() or seg_root.is_dir():
            with self.publish_lock():
                locked_used: set[Path] = set()
                for n in range(1, chapters + 1):
                    ref = self.made_from(n)
                    if isinstance(ref, ChapterRef):
                        locked_used.add(ref.pic)
                    elif ref is not None:
                        locked_used.add(ref)
                if idx_path.is_file():
                    entries, touched = _read_frames_index(frames_root)
                    used_keys = {p.name for p in locked_used if p.parent == frames_root}
                    spare_idx = sorted(
                        ((k, float(touched.get(k, 0.0)), m.get("chapter")) for k, m in entries.items() if k not in used_keys),
                        key=lambda e: -e[1],
                    )
                    count_idx: dict[object, int] = {}
                    drop: list[str] = []
                    for k, when, ch_n in spare_idx:
                        count_idx[ch_n] = count_idx.get(ch_n, 0) + 1
                        if count_idx[ch_n] > keep and when < cut:
                            drop.append(k)
                    if drop:
                        for k in drop:
                            entries.pop(k, None)
                            touched.pop(k, None)
                        put(idx_path, json.dumps({"entries": entries, "touched": touched}, sort_keys=True))
                if seg_root.is_dir():
                    used_segments = _referenced_segments(frames_root)
                    for p in list(seg_root.iterdir()):
                        try:
                            when = p.stat().st_mtime
                        except OSError:
                            continue
                        if when >= cut:
                            continue
                        if p.name.startswith("."):
                            _try_unlink_temp(p)
                        elif p.suffix in (".h264", ".mp4", ".json") and p.stem not in used_segments:
                            p.unlink(missing_ok=True)


class FilmInputs(TypedDict):
    media: str
    manifest: str
    has_sfx: bool


def film_inputs(
    entries: list[Path | ChapterRef],
    titles: list[str],
    *,
    embed_chapters: bool = False,
) -> FilmInputs:
    """Content keys for film.mp4 (media), film.json/sfx.wav (manifest), and whether sfx.wav exists."""
    meta_bytes = [_entry_meta_bytes(e) for e in entries]
    metas = [json.loads(b) for b in meta_bytes]
    has_sfx = any(m.get("keys") or m.get("enters") or m.get("clicks") or m.get("contacts") for m in metas)
    media_parts: list[object] = [
        code_for(*JOIN_CODE),
        tool_id("ffmpeg"),
        [[e.pic.name, e.sound.name] if isinstance(e, ChapterRef) else [e.name] for e in entries],
    ]
    if embed_chapters:
        media_parts.append(["chapters", list(titles)])
    media = key(*media_parts)
    manifest = key(
        code_for(*FILM_CODE),
        [hashlib.sha256(b).hexdigest() for b in meta_bytes],
        [e.sound.name if isinstance(e, ChapterRef) else e.name for e in entries] if has_sfx else [],
        list(titles),
    )
    return {"media": media, "manifest": manifest, "has_sfx": has_sfx}


def _fmt_srt_time(sec: float) -> str:
    ms = max(0, int(round(sec * 1000)))
    hh, rem = divmod(ms, 3_600_000)
    mm, rem = divmod(rem, 60_000)
    ss, msec = divmod(rem, 1000)
    return f"{hh:02d}:{mm:02d}:{ss:02d},{msec:03d}"


def _split_srt_chunks(text: str, max_chars: int = 84) -> list[str]:
    clean = re.sub(r"\s+", " ", text.strip())
    if len(clean) <= max_chars:
        return [clean] if clean else []
    parts = re.split(r"(?<=[.!?;:—,])\s+", clean)
    chunks: list[str] = []
    buf = ""
    for p in parts:
        cand = f"{buf} {p}".strip() if buf else p
        if len(cand) <= max_chars:
            buf = cand
        else:
            if buf:
                chunks.append(buf)
            if len(p) <= max_chars:
                buf = p
            else:
                wrapped = textwrap.wrap(p, width=max_chars, break_long_words=False)
                chunks.extend(wrapped[:-1])
                buf = wrapped[-1]
    if buf:
        chunks.append(buf)
    return chunks


def _wrap_srt_two_lines(chunk: str, width: int = 44) -> str:
    if len(chunk) <= width:
        return chunk
    lines = textwrap.wrap(chunk, width=width, break_long_words=False)
    if len(lines) <= 2:
        return "\n".join(lines)
    mid = len(chunk) // 2
    best = min((i for i, ch in enumerate(chunk) if ch == " "), key=lambda i: abs(i - mid), default=mid)
    return chunk[:best].strip() + "\n" + chunk[best + 1:].strip()


def format_srt(sentences: Sequence[Mapping[str, object]]) -> str:
    """Format sentence manifests into a frame-accurate sidecar `.srt` (kept external so players
    never force `mov_text` captions on top of the film's bottom typography)."""
    entries: list[str] = []
    idx = 1
    for s in sentences:
        raw_text = s.get("text")
        raw_start = s.get("start")
        raw_end = s.get("end")
        if not isinstance(raw_text, str) or not _is_num(raw_start) or not _is_num(raw_end):
            continue
        t0, t1 = float(raw_start), float(raw_end)
        chunks = _split_srt_chunks(raw_text)
        if not chunks:
            continue
        total_w = sum(max(1, len(c)) for c in chunks)
        cur = t0
        for k, chunk in enumerate(chunks):
            frac = max(1, len(chunk)) / total_w
            nxt = t1 if k == len(chunks) - 1 else cur + (t1 - t0) * frac
            entries.append(f"{idx}\n{_fmt_srt_time(cur)} --> {_fmt_srt_time(max(cur + 0.05, nxt))}\n{_wrap_srt_two_lines(chunk)}\n")
            cur = nxt
            idx += 1
    return "\n".join(entries)


def deliver(
    folder: Folder,
    entries: list[Path | ChapterRef],
    titles: list[str],
    *,
    join_media: bool = True,
    embed_chapters: bool = False,
) -> Path:
    """film.mp4 from the chapters' entries, with film.json, film.srt, and sfx.wav complete beside it first.
    When `join_media` is False, updates only film.json/film.srt/sfx.wav and leaves film.mp4 untouched.
    When `embed_chapters` is True, embeds clickable MP4 chapter markers losslessly into film.mp4."""
    parts = [_entry_paths(e) for e in entries]
    metas = [json.loads(_entry_meta_bytes(e)) for e in entries]
    fps_vals = {int(m.get("fps", frames.FPS)) for m in metas}
    if len(fps_vals) > 1:
        raise ValueError(f"deliver: chapters have mixed frame rates: {sorted(fps_vals)}")
    fps = next(iter(fps_vals), frames.FPS)
    chapters, sentences, sounds, shown, t = [], [], [], [], 0.0
    for n, (m, title) in enumerate(zip(metas, titles)):
        chapters.append({"title": title, "start": round(t, 4), "end": round(t + m["frames"] / fps, 4)})
        sentences += [{"text": s["text"], "start": round(t + s["start"], 4), "end": round(t + s["end"], 4),
                       "chapter": n, "introduces": s["introduces"]} for s in m["sentences"]]
        sounds += [{"kind": "key", "t": round(t + k, 4)} for k in m["keys"]]
        sounds += [{"kind": "enter", "t": round(t + k, 4)} for k in m.get("enters", ())]
        sounds += [{"kind": "click", "t": round(t + k, 4)} for k in m.get("clicks", ())]
        sounds += [{"kind": str(kind), "t": round(t + float(k), 4)} for kind, k in m.get("contacts", ())]
        shown += [{**s, "start": t + s["start"], "end": t + s["end"]} for s in m.get("screens", ())]  # windows() puts
        # them on whole frames
        t += m["frames"] / fps
    if sounds:
        if any(s["kind"] != "key" for s in sounds):
            sounds.sort(key=lambda s: (float(s["t"]), str(s["kind"])))
        fx_parts = []
        for (_, _, _, fx_p), m in zip(parts, metas):
            if m["keys"] or m.get("enters") or m.get("clicks") or m.get("contacts"):
                if not fx_p.is_file():
                    raise FileNotFoundError(f"missing effects track {fx_p}")
                fx_parts.append(_fit(np.load(fx_p), m["frames"], fps=fps))
            else:
                fx_parts.append(np.zeros(m["frames"] * frames.samples_per_frame(fps), np.float32))
        fx = np.concatenate(fx_parts)
        pcm = (np.clip(fx, -1, 1) * 32767).round().astype("<i2").tobytes()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(words.RATE)
            w.writeframes(pcm)
        put(folder / "sfx.wav", buf.getvalue())
    else:
        (folder / "sfx.wav").unlink(missing_ok=True)
    manifest = {"chapters": chapters, "sentences": sentences, "sounds": sounds, "helpers": HELPERS}
    if shown := windows(shown):  # a film without a window writes exactly what it did before
        manifest["screens"] = shown
    folder.write("film.json", json.dumps(manifest, indent=1))
    if sentences:
        folder.write("film.srt", format_srt(sentences))
    else:
        (folder / "film.srt").unlink(missing_ok=True)
    if join_media:
        video_sources = [folder.chapter_videos(e, n=k, prefer_chapter_file=True) for k, e in enumerate(entries, 1)]
        auds = [aud_p for _, _, aud_p, _ in parts]
        counts = [m["frames"] for m in metas]
        chapters_arg = [v[0] if len(v) == 1 else v for v in video_sources]
        marks = [(str(c["title"]), float(c["start"]), float(c["end"])) for c in chapters]
        if _accepts_kw(frames.join, "frame_counts"):
            use_fps = fps != frames.FPS and _accepts_kw(frames.join, "fps")
            use_marks = embed_chapters and bool(marks) and _accepts_kw(frames.join, "chapter_marks")
            if use_fps and use_marks:
                frames.join(chapters_arg, auds, folder / "film.mp4", frame_counts=counts, fps=fps, chapter_marks=marks)
            elif use_fps:
                frames.join(chapters_arg, auds, folder / "film.mp4", frame_counts=counts, fps=fps)
            elif use_marks:
                frames.join(chapters_arg, auds, folder / "film.mp4", frame_counts=counts, chapter_marks=marks)
            else:
                frames.join(chapters_arg, auds, folder / "film.mp4", frame_counts=counts)
        else:
            frames.join(chapters_arg, auds, folder / "film.mp4")
    return folder / "film.mp4"


MOST_FRAME = 0.75  # of the frame, at most, the windows shown at once cover together (verifier/INTERFACE.md)


INSET = 8  # px a whole window's box keeps inside its view (verifier/INTERFACE.md)


def _box4(val: object) -> tuple[float, float, float, float]:
    if not isinstance(val, (list, tuple)) or len(val) != 4:
        raise TypeError(f"expected 4-number box, got {val!r}")
    a, b, c, d = val
    if not (_is_num(a) and _is_num(b) and _is_num(c) and _is_num(d)):
        raise TypeError(f"expected 4-number box, got {val!r}")
    return (float(a), float(b), float(c), float(d))


def _num_field(s: Mapping[str, object], name: str) -> float:
    v = s[name]
    if not _is_num(v):
        raise TypeError(f"expected numeric field {name!r}, got {v!r}")
    return float(v)


def _labels_field(s: Mapping[str, object]) -> Sequence[object]:
    v = s["labels"]
    if not isinstance(v, (list, tuple)):
        raise TypeError(f"expected sequence field 'labels', got {v!r}")
    return v


def whole(s: Mapping[str, object]) -> bool:
    """A `screens` entry with no `to` whose box lies inside its view (the whole frame unless it says) by INSET;
    else it is loose: a close shot, a window on the move, coming in, going or quiet, its box running anywhere."""
    x, y, w, h = _box4(s["box"])
    vx, vy, vw, vh = _box4(s.get("view", (0, 0, 1920, 1080)))
    return "to" not in s and x >= vx + INSET and y >= vy + INSET and x + w <= vx + vw - INSET and y + h <= vy + vh - INSET


def _meet(p: tuple[float, float, float, float], q: tuple[float, float, float, float]) -> bool:
    return max(p[0], q[0]) < min(p[0] + p[2], q[0] + q[2]) and max(p[1], q[1]) < min(p[1] + p[3], q[1] + q[3])


def windows(shown: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    """The manifest's `screens` (stage.standing), whole and loose, with its labels, `window`, a split's or a loose
    entry's `view` and a moving one's `to`, kept within what the test accepts (the close-shot interface): a window
    with no label it can take is not declared, nor a loose entry of a window never declared whole. A whole entry
    is left out when, with the whole ones already declared at that time, they would overlap, cover more than
    MOST_FRAME of the frame or hold more than screens.MOST_LABELS labels; a loose one when its view would meet
    another loose entry's view or a whole entry's box at that time. Leaving a window out only asks more of the film."""
    out: list[dict[str, object]] = []
    order: Callable[[Mapping[str, object]], tuple[float, tuple[float, float, float, float]]] = (
        lambda s: (_num_field(s, "start"), _box4(s["box"]))
    )
    for s in sorted((s for s in shown if _labels_field(s) and whole(s)), key=order):  # the whole ones, as change 5 has them
        s_start, s_end, s_box = _num_field(s, "start"), _num_field(s, "end"), _box4(s["box"])
        with_ = [o for o in out if _num_field(o, "start") < s_end and s_start < _num_field(o, "end")]
        _, _, w, h = s_box
        if (
            not any(_meet(s_box, _box4(o["box"])) for o in with_)
            and w * h + sum(_box4(o["box"])[2] * _box4(o["box"])[3] for o in with_) <= MOST_FRAME * 1920 * 1080
            and len(_labels_field(s)) + sum(len(_labels_field(o)) for o in with_) <= screens.MOST_LABELS
        ):
            out.append(dict(s))
    shown_whole = {o.get("window") for o in out}  # a loose entry needs its window declared whole somewhere
    out += [dict(s) for s in shown if _labels_field(s) and not whole(s) and s.get("window") in shown_whole]
    return sorted(_apart(out), key=order)


def occupied(s: Mapping[str, object], t: float) -> tuple[float, float, float, float]:
    """What an entry's window occupies at t: its box then (from `box` at start to `to` at end, in a straight line),
    clipped to its view."""
    start, end = _num_field(s, "start"), _num_field(s, "end")
    u = (t - start) / (end - start)
    box = _box4(s["box"])
    to_box = _box4(s.get("to", box))
    x, y, w, h = (p + (q - p) * u for p, q in zip(box, to_box))
    vx, vy, vw, vh = _box4(s.get("view", (0, 0, 1920, 1080)))
    x0, y0, x1, y1 = max(x, vx), max(y, vy), min(x + w, vx + vw), min(y + h, vy + vh)
    return (x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0))


def _apart(entries: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    """The entries cut so that at no frame do two windows' occupied boxes overlap: where two would, neither is
    declared for that frame (the close-shot interface, revised twice)."""
    fps = frames.FPS
    bad: list[set[int]] = [set() for _ in entries]
    for i, s in enumerate(entries):
        s_start, s_end = _num_field(s, "start"), _num_field(s, "end")
        for j in range(i + 1, len(entries)):
            o = entries[j]
            o_start, o_end = _num_field(o, "start"), _num_field(o, "end")
            if o_start >= s_end or s_start >= o_end or o.get("window") == s.get("window") and "window" in s:
                continue
            for f in range(round(max(s_start, o_start) * fps), round(min(s_end, o_end) * fps)):
                if _meet(occupied(s, f / fps), occupied(o, f / fps)):
                    bad[i].add(f)
                    bad[j].add(f)
    out: list[dict[str, object]] = []
    for s, gone in zip(entries, bad):
        s_start, s_end = _num_field(s, "start"), _num_field(s, "end")
        s_box = _box4(s["box"])
        s_to = _box4(s.get("to", s_box))
        f0, f1 = round(s_start * fps), round(s_end * fps)
        keep = [f for f in range(f0, f1) if f not in gone]
        if len(keep) == f1 - f0:  # on whole frames, so that one entry ends exactly where the next begins
            out.append({**s, "start": _second(f0), "end": _second(f1)})
            continue
        runs: list[list[int]] = [[keep[0]]] if keep else []
        for f in keep[1:]:
            if f == runs[-1][-1] + 1:
                runs[-1].append(f)
            else:
                runs.append([f])
        for r in runs:
            a, b = r[0] / fps, (r[-1] + 1) / fps
            at = lambda t: [round(v, 1) for v in (p + (q - p) * (t - s_start) / (s_end - s_start)
                                                  for p, q in zip(s_box, s_to))]
            piece: dict[str, object] = {**s, "start": _second(r[0]), "end": _second(r[-1] + 1), "box": at(a)}
            if "to" in s:
                piece["to"] = at(b)
            out.append(piece)
    return out


def _second(frame: int) -> float:
    """A frame's time to four places, never after it: an entry declared from 0.2667 s would miss frame 8, at
    0.26667 s, which the test shows (a screen is shown from its start)."""
    return math.floor(frame / frames.FPS * 1e4) / 1e4


def _fit(x: np.ndarray, n_frames: int, *, fps: int = frames.FPS) -> np.ndarray:
    n = n_frames * frames.samples_per_frame(fps)
    return np.pad(x[:n], (0, max(0, n - len(x))))
