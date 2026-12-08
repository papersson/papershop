#!/usr/bin/env python3
"""Render both five-chapter fixtures strictly from their kept local speech (`kokoro_cache/`)
the way `test_polish.py::test_kept_speech_svg_and_sound_digests_match` does, and rewrite
`kept_speech_digests.json` beside this script.

Run with the project's Python, e.g.:
    uv run --frozen --project visually-explain python visually-explain/tests/fixtures/pin_digests.py
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
VE_ROOT = HERE.parents[1]
if str(VE_ROOT) not in sys.path:
    sys.path.insert(0, str(VE_ROOT))

from film import make, words
from film.pictures import frames

FIXTURE_NAMES = ("five-chapter", "five-chapter-screen")
OUT_PATH = HERE / "kept_speech_digests.json"


def _no_synth(*_args: object, **_kwargs: object) -> None:
    raise RuntimeError(
        "pin_digests must read kept speech (kokoro_cache/), never synthesise; "
        "run `film render <fixture> --keep-speech` first"
    )


def _pin_one(fixture_name: str, work_root: Path) -> list[dict[str, object]]:
    src = VE_ROOT / "incremental" / "fixtures" / fixture_name
    kept_dir = src / words.LOCAL_CACHE
    if not kept_dir.is_dir():
        raise SystemExit(
            f"pin_digests: missing kept speech folder {kept_dir}; "
            f"run `visually-explain/bin/film render {src} --keep-speech` first"
        )
    film = work_root / fixture_name
    shutil.copytree(
        src,
        film,
        ignore=shutil.ignore_patterns(".cache", "*.mp4", "film.json", "sfx.wav", "times.jsonl"),
    )

    _, chapters, _ = make.from_disk(make.Folder(film), compile_drawings=False)
    unique_sents = {s.text for ch, _ in chapters.values() for s in ch.sentences}
    kept_files = sorted((film / words.LOCAL_CACHE).glob("*.xz"))
    if (
        not unique_sents
        or len(kept_files) != len(unique_sents)
        or {p.name for p in kept_files} != {f"{words.local_cache_key(t)}.xz" for t in unique_sents}
    ):
        raise SystemExit(
            f"pin_digests: {fixture_name} kept speech coverage mismatch "
            f"({len(kept_files)} .xz files for {len(unique_sents)} unique sentences); "
            f"delete {kept_dir} and run `visually-explain/bin/film render {src} --keep-speech`"
        )

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        asyncio.run(make.render(film))

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        make.inspect_film(film)
    got = json.loads(buf.getvalue())["chapters"]
    if [c["chapter"] for c in got] != list(range(1, 6)):
        raise SystemExit(f"pin_digests: {fixture_name} expected chapters 1..5, got {[c['chapter'] for c in got]}")
    if not all(
        c["frames"] > 0
        and len(c["svg_hashes"]) == c["frames"]
        and c["sound_samples"] > 0
        for c in got
    ):
        raise SystemExit(f"pin_digests: {fixture_name} produced empty frames or sound")
    return [
        {
            "chapter": c["chapter"],
            "frames": c["frames"],
            "svg_hashes_sha256": hashlib.sha256("\n".join(c["svg_hashes"]).encode()).hexdigest(),
            "sound_samples": c["sound_samples"],
            "sound_sha256": c["sound_sha256"],
            "fx_sha256": c["fx_sha256"],
        }
        for c in got
    ]


def main() -> int:
    orig_ask, orig_connect, orig_start = words._ask, words._connect, words.start
    orig_render, orig_encode, orig_join = frames.render, frames.encode_audio, frames.join
    words._ask = _no_synth
    words._connect = _no_synth
    words.start = _no_synth
    frames.render = lambda tl, d, out: out.write_bytes(b"pic")
    frames.encode_audio = lambda s, out, cuts=None: out.write_bytes(b"aac")
    frames.join = lambda pics, audio, out, frame_counts=None: out.write_bytes(b"mp4")
    try:
        films: dict[str, list[dict[str, object]]] = {}
        with tempfile.TemporaryDirectory(prefix="ve-pin-digests-") as td:
            work_root = Path(td)
            for name in FIXTURE_NAMES:
                summary = _pin_one(name, work_root)
                films[name] = summary
                total_frames = sum(int(c["frames"]) for c in summary)
                print(f"{name}: {len(summary)} chapters, {total_frames} frames")
    finally:
        words._ask, words._connect, words.start = orig_ask, orig_connect, orig_start
        frames.render, frames.encode_audio, frames.join = orig_render, orig_encode, orig_join

    payload = {
        "source": f"kept 16-bit local speech ({words.LOCAL_CACHE}/)",
        "films": films,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
