"""Learning from film to film: proven beats and the first-cut count, kept in the user's Studio home.

  studio pattern add VIDEO --chapter CLIP --range A B --name NAME --reason TEXT
        copies a beat that won a blind comparison into STUDIO_HOME/patterns/NAME/: the chapter's scene
        as written (beat.js), stills every STILL_EVERY seconds of the range from the latest cut, and a
        README with the reason, the range and where it came from
  studio pattern list
        each pattern's name and reason; the shoot lists them (not their code) in every chapter job

A pattern's code may be a film's own, so patterns live under STUDIO_HOME, never in the plugin.
`studio publish` appends one line to STUDIO_HOME/films.jsonl: the film, its kind, its minutes, the
findings files of its first reviewed cut, its review rounds, and the answers its builders gave to
looks (intended.py), so the count tracked across films is findings in the first cut.
"""
import json
import re
import shutil
import time
from pathlib import Path

from .env import studio_home

STILL_EVERY = 0.5     # seconds between a pattern's stills; enough to read a beat's motion from the frames


def home():
    return studio_home() / "patterns"


def add(video, clip, span, name, reason):
    from . import cuts, proc
    from . import timeline as tl
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise SystemExit(f"invalid pattern name {name!r}")
    if not reason.strip():
        raise SystemExit("a pattern needs its reason: what it teaches and why it won")
    video = Path(video).resolve()
    out = home() / name
    if out.exists():
        raise SystemExit(f"{out} exists: patterns are kept, never overwritten")
    scene = video / "scenes" / f"{clip}.js"
    if not scene.is_file():
        raise SystemExit(f"no scene {scene}")
    (out / "frames").mkdir(parents=True)
    shutil.copyfile(scene, out / "beat.js")
    n, rec = cuts.resolve(video, None)
    a, b = span
    if rec and rec.get("video"):
        t = tl.load(video)
        start = tl.clip(t, clip)["start"]
        movie = cuts.cut_dir(video, n) / rec["video"]
        k, at = 0, a
        while at <= b + 1e-6:
            proc.ffmpeg("-ss", f"{start + at:.3f}", "-i", str(movie), "-frames:v", "1", "-vf", "scale=640:-2",
                        str(out / "frames" / f"{k:03d}.jpg"))
            k, at = k + 1, at + STILL_EVERY
    (out / "README.md").write_text(f"# {name}\n\n{reason.strip()}\n\nChapter {clip}, {a:g} to {b:g} s of {video.name}"
                                   + (f", cut {n}" if rec else "") + f", saved {time.strftime('%Y-%m-%d')}.\n"
                                   "The code in beat.js is the whole chapter as written; the beat is the range above.\n")
    (out / "pattern.json").write_text(json.dumps({"name": name, "reason": reason.strip(), "chapter": clip, "range": [a, b],
                                                  "from": video.name}, indent=1) + "\n")
    return out


def listed():
    """[(name, reason)] of every pattern in the user's home."""
    out = []
    for f in sorted(home().glob("*/pattern.json")):
        try:
            p = json.loads(f.read_text())
            out.append((p["name"], p["reason"]))
        except (json.JSONDecodeError, KeyError):
            continue
    return out


def record_film(video):
    """One line in STUDIO_HOME/films.jsonl for a published film."""
    from . import intended, kinds
    from . import timeline as tl
    video = Path(video).resolve()
    reviews = video / "research" / "reviews"
    cut_dirs = sorted((d for d in reviews.glob("cut*") if d.is_dir() and d.name[3:].isdigit()), key=lambda d: int(d.name[3:])) \
        if reviews.is_dir() else []
    first = cut_dirs[0] if cut_dirs else None
    count = 0
    if first:
        for f in first.rglob("*.json"):
            try:
                data = json.loads(f.read_text())
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict) and isinstance(data.get("findings"), list):
                count += len(data["findings"])
    line = {"film": video.name, "kind": kinds.kind(video), "minutes": round(tl.load(video)["duration"] / 60, 1),
            "first_cut": int(first.name[3:]) if first else None, "first_cut_findings": count if first else None,
            "rounds": len(cut_dirs), "intended": len(intended.load(video)), "published": time.strftime("%Y-%m-%d %H:%M")}
    f = studio_home() / "films.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a") as out:
        out.write(json.dumps(line) + "\n")
    return line


def history():
    f = studio_home() / "films.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.exists() else []


def main(args):
    if args.action == "list":
        found = listed()
        for name, reason in found:
            print(f"{name}: {reason}")
        if not found:
            print(f"no patterns in {home()}")
        return 0
    if not (args.video and args.chapter and args.range and args.name and args.reason):
        raise SystemExit("studio pattern add VIDEO --chapter CLIP --range A B --name NAME --reason TEXT")
    out = add(args.video, args.chapter, args.range, args.name, args.reason)
    print(f"pattern {args.name} saved in {out}")
    return 0
