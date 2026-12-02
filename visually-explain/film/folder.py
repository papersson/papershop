"""The film's folder (DESIGN.md, "The film's folder"), the cache inside it, the manifest and the join.

Everything here is written under a temporary name and renamed, so a file that exists is complete.
The cache holds what is costly and follows from text alone: compiled drawings and rendered chapters,
keyed by the text they were made from and the code that made them. It lives in the film's own
`.cache/`, so a redo reuses what did not change and a new film starts with nothing
(verifier/INTERFACE.md, "Warm helpers").
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import pickle
import shutil
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

from . import cast, story, words
from .pictures import frames

HELPERS = ["voice pool (film.words) kept warm between films, idle for at most 30 minutes"]
_CODE = Path(__file__).parent


@functools.cache
def code() -> str:
    """What the pictures and sound are made by: a cached chapter from older code is not reused."""
    h = hashlib.sha256()
    for p in sorted([*_CODE.rglob("*.py"), _CODE / "pictures" / "raster.c"]):
        h.update(p.name.encode() + p.read_bytes())
    return h.hexdigest()[:16]


def key(*texts: str) -> str:
    return hashlib.sha256(json.dumps([code(), *texts]).encode()).hexdigest()[:32]


def put(path: Path, data: bytes | str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data.encode() if isinstance(data, str) else data)
    os.replace(tmp, path)
    return path


class Folder:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.cache = self.root / ".cache"
        self.t0 = time.monotonic()

    def __truediv__(self, name: str) -> Path:
        return self.root / name

    def write(self, name: str, text: str) -> Path:
        return put(self.root / name, text)

    def time(self, step: str, start: float, end: float, after: list[str]) -> None:
        """One line of times.jsonl: seconds since the film began, and the steps this one waited for."""
        with open(self.root / "times.jsonl", "a") as f:
            f.write(json.dumps({"step": step, "start": round(start - self.t0, 3), "end": round(end - self.t0, 3),
                                "after": after}) + "\n")

    def plan(self) -> story.Plan:
        """plan.txt as parsed, with its figures' drawings (cast/<id>.svg) read beside it: the one way a film's
        plan is read back from its folder."""
        text = (self.root / "plan.txt").read_text()
        drawings = {p.stem: p.read_text() for p in sorted((self.root / "cast").glob("*.svg"))}
        return story.parse_plan(text, sum(line.startswith("H ") for line in text.splitlines()), drawings)

    def drawing(self, text: str, member: story.Member) -> cast.Drawing:
        """A drawer's text compiled, from the cache when it was compiled before. A pose too weak to see
        is accepted here: the drawing works, and nobody waits for a better one."""
        path = self.cache / "drawings" / f"{key(text, repr(member))}.pickle"
        try:
            return pickle.loads(path.read_bytes())
        except (OSError, pickle.UnpicklingError, EOFError):
            pass
        try:
            d = cast.parse_drawing(text, member)
        except story.Refusal as r:
            if not hasattr(r, "drawing"):
                raise
            d = r.drawing
        put(path, pickle.dumps(d))
        return d

    def made(self, n: int, entry: Path) -> None:
        put(self.cache / f"ch{n}.from", entry.name)

    def made_from(self, n: int) -> Path | None:
        """The cache entry chN.mp4 was last made from, if the file is there."""
        p = self.cache / f"ch{n}.from"
        return self.cache / "chapters" / p.read_text() if p.exists() and (self.root / f"ch{n}.mp4").exists() else None

    def cached_chapter(self, k: str) -> Path | None:
        entry = self.cache / "chapters" / k
        return entry if (entry / "meta.json").exists() else None

    def begin_chapter(self, k: str) -> Path:
        """A fresh folder for a chapter's pic.mp4, sound.m4a, fx.npy and meta.json; commit_chapter makes
        it the cache entry in one rename."""
        (self.cache / "chapters").mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=f".{k}.", dir=self.cache / "chapters"))

    def commit_chapter(self, work: Path, k: str, meta: dict) -> Path:
        put(work / "meta.json", json.dumps(meta))
        final = self.cache / "chapters" / k
        try:
            os.rename(work, final)
        except OSError:  # a second run on this folder made the same chapter first; it is the same
            shutil.rmtree(work)
        return final


def deliver(folder: Folder, entries: list[Path], titles: list[str]) -> Path:
    """film.mp4 from the chapters' entries, with film.json and sfx.wav complete beside it first."""
    metas = [json.loads((e / "meta.json").read_text()) for e in entries]
    chapters, sentences, sounds, t = [], [], [], 0.0
    for n, (m, title) in enumerate(zip(metas, titles)):
        chapters.append({"title": title, "start": round(t, 4), "end": round(t + m["frames"] / frames.FPS, 4)})
        sentences += [{"text": s["text"], "start": round(t + s["start"], 4), "end": round(t + s["end"], 4),
                       "chapter": n, "introduces": s["introduces"]} for s in m["sentences"]]
        sounds += [{"kind": "key", "t": round(t + k, 4)} for k in m["keys"]]
        t += m["frames"] / frames.FPS
    fx = np.concatenate([_fit(np.load(e / "fx.npy"), m["frames"]) for e, m in zip(entries, metas)])
    if sounds:
        pcm = (np.clip(fx, -1, 1) * 32767).round().astype("<i2").tobytes()
        tmp = folder / ".sfx.wav.tmp"
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(words.RATE), w.writeframes(pcm)
        os.replace(tmp, folder / "sfx.wav")
    folder.write("film.json", json.dumps({"chapters": chapters, "sentences": sentences, "sounds": sounds,
                                          "helpers": HELPERS}, indent=1))
    frames.join([e / "pic.mp4" for e in entries], [e / "sound.m4a" for e in entries], folder / "film.mp4")
    return folder / "film.mp4"


def _fit(x: np.ndarray, n_frames: int) -> np.ndarray:
    n = n_frames * frames.SAMPLES_PER_FRAME
    return np.pad(x[:n], (0, max(0, n - len(x))))
