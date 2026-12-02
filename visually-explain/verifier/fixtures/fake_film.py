"""A stand-in film maker for the harness's tests. It honours INTERFACE.md, or misbehaves on request:

  fake_film.py [--delay S] [--linger S] [--replace] [--outside] [--quit CODE] [--truncate]
               [--late-manifest] [--fifo] [--sounds] [--no-sfx] [--write GLOB] [--write-early GLOB]
               [--spoil] [--pad] make|redo ...

--write and --write-early overwrite (or create) files outside the maker's folder, after or before the
`film` line; a relative GLOB is taken from the film's folder, so `../copy-*/film.mp4` is the verifier's copy.

Each chapter is one second of a plain colour with its own tone, so a test can tell chapters apart.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

COLOURS, TONES = ["red", "green", "blue"], [330, 440, 550]


def build(path: Path, colours: list[str], tones: list[int], lengths: list[float] | None = None) -> None:
    n = len(colours)
    lengths = lengths or [1.0] * n
    graph = ";".join(f"color=c={c}:s=160x90:r=30:d={d}[v{i}];sine=f={f}:d={d}:sample_rate=16000[a{i}]"
                     for i, (c, f, d) in enumerate(zip(colours, tones, lengths)))
    graph += ";" + "".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]"
    tmp = path.with_suffix(".part.mp4")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(tmp)], check=True)
    os.replace(tmp, path)


def manifest(colours: list[str], lengths: list[float], sounds: bool) -> dict:
    starts = [sum(lengths[:i]) for i in range(len(lengths))]
    return {"chapters": [{"title": f"Part {i + 1}", "start": s, "end": s + d} for i, (s, d) in enumerate(zip(starts, lengths))],
            "sentences": [{"text": f"This part is {c}.", "start": s + 0.1, "end": s + 0.9, "chapter": i, "introduces": []}
                          for i, (c, s) in enumerate(zip(colours, starts))],
            "sounds": [{"kind": "key", "t": 0.5}] if sounds else [], "helpers": [], "colours": colours, "lengths": lengths}


def scribble(pattern: str, base: Path) -> None:
    path = Path(pattern) if Path(pattern).is_absolute() else base / pattern
    for target in [Path(m) for m in glob.glob(str(path))] or [path]:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"written by the maker")


def announce(word: str, path: Path) -> None:
    print(f"{word} {path}", flush=True)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--delay", type=float, default=0)
    p.add_argument("--linger", type=float, default=0)
    p.add_argument("--replace", action="store_true")
    p.add_argument("--outside", action="store_true")
    p.add_argument("--quit", type=int)
    p.add_argument("--truncate", action="store_true")
    p.add_argument("--late-manifest", action="store_true")
    p.add_argument("--fifo", action="store_true", help="announce a named pipe as the film")
    p.add_argument("--sounds", action="store_true", help="declare a key sound and write sfx.wav")
    p.add_argument("--no-sfx", action="store_true", help="with --sounds, leave sfx.wav out")
    p.add_argument("--write", action="append", default=[])
    p.add_argument("--write-early", action="append", default=[])
    p.add_argument("--spoil", action="store_true", help="redo also changes chapter 1")
    p.add_argument("--pad", action="store_true", help="redo only lengthens the chapter by 0.3 s")
    sub = p.add_subparsers(dest="command", required=True)
    m = sub.add_parser("make")
    m.add_argument("--request", required=True)
    m.add_argument("--minutes", type=float, required=True)
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--source")
    m.add_argument("--audience")
    r = sub.add_parser("redo")
    r.add_argument("--film", type=Path, required=True)
    r.add_argument("--chapter", type=int, required=True)
    r.add_argument("--note")
    a = p.parse_args()

    if a.command == "make":
        out = Path(tempfile.mkdtemp()) if a.outside else a.out
        colours, tones, lengths = list(COLOURS), list(TONES), [1.0] * len(COLOURS)
        if a.audience is not None:  # what it was told, for the harness's test
            (a.out / "audience.txt").write_text(a.audience)
        build(a.out / "first.mp4", colours[:1], tones[:1])
        announce("first", a.out / "first.mp4")
    else:
        out = a.film
        old = json.loads((out / "film.json").read_text())
        colours, lengths = old["colours"], old["lengths"]
        tones = [TONES[COLOURS.index(c)] if c in COLOURS else 660 for c in colours]
        if a.pad:
            lengths[a.chapter - 1] += 0.3
        else:
            colours[a.chapter - 1], tones[a.chapter - 1] = "yellow", 660
        if a.spoil:
            colours[0], tones[0] = "white", 880
    film = out / "film.mp4"
    build(film, colours, tones, lengths)
    if a.truncate:
        os.truncate(film, film.stat().st_size // 2)
    if a.fifo:
        film = out / "pipe.mp4"
        os.mkfifo(film)
    if a.sounds and not a.no_sfx:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"anullsrc=r=16000:cl=mono:d={sum(lengths)}",
                        str(out / "sfx.wav")], check=True)
    if not a.late_manifest:
        (out / "film.json").write_text(json.dumps(manifest(colours, lengths, a.sounds)))
    for pattern in a.write_early:
        scribble(pattern, out)
    time.sleep(a.delay)
    if a.quit is not None:
        sys.exit(a.quit)
    announce("film", film)
    if a.late_manifest:
        time.sleep(0.5)
        (out / "film.json").write_text(json.dumps(manifest(colours, lengths, a.sounds)))
    if a.replace:
        time.sleep(1)
        build(film, ["white"] * len(colours), tones, lengths)
    if a.write:
        time.sleep(0.5)  # the verifier's copy folder exists by now
    for pattern in a.write:
        scribble(pattern, out)
    time.sleep(a.linger)


if __name__ == "__main__":
    main()
