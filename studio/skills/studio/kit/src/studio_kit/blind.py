"""`studio blind`: a blind comparison of two or more versions of the same moments, judged by others.

  studio blind VIDEO NAME --pair CLIP OLD.mp4 NEW.mp4 [--pair ...] [--item CLIP V1 V2 V3 ...]
                          [--question TEXT] [--judges 3]
      -> research/blind/NAME/: each item's versions under random letters (CLIP-A.mp4, CLIP-B.mp4, ...),
         all with the same modification time, and BRIEF.md for the judges; versions whose pictures are
         identical are listed as identical and not copied. The key (which letter is which version) is
         written to .cache/blind/NAME.key.json, never beside the files.
  studio blind VIDEO NAME --tally
      -> reads each judge's file research/blind/NAME/<judge>-<CLIP>.md, whose first lines are
         "VERDICT CLIP: A" (a letter, or "=" for no preference) and "STRENGTH: clearly|slightly",
         un-blinds them with the key and prints, per item, the votes, the winner and its strength;
         writes research/blind/NAME/result.json

The kit owns the labels, the key, the brief, the verdict format and the tally. Starting the judges
does not belong to it, as how agents are started differs per user: the main session starts them,
with the roles in models.json when it has them (roles.py). A majority of the judges decides; a tie,
a split or a missing verdict is reported as such and never resolved by guessing. The blinding keeps
context away from a judge, not secrets: a judge that reads the whole disk can find the key, so the
brief names the folder it must not read.
"""
import hashlib
import json
import os
import random
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import proc

JUDGES = 3              # judges per comparison; the smallest panel with a majority, as the plan asks
MTIME = 946684800       # the modification time every copied version gets (2000-01-01), so file times give no order away
LETTERS = "ABCDEFGH"


@dataclass
class Item:
    id: str
    files: dict = field(default_factory=dict)      # version name ("old", "new", "v1") -> path


def folder(video, name):
    return Path(video) / "research" / "blind" / name


def key_file(video, name):
    return Path(video) / ".cache" / "blind" / f"{name}.key.json"


def picture(path):
    """A digest of a file's decoded pictures at 2 frames a second, or of its bytes for a non-video."""
    path = Path(path)
    if path.suffix.lower() not in (".mp4", ".mov", ".webm", ".mkv"):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    out = proc.ffmpeg("-i", str(path), "-vf", "fps=2", "-an", "-f", "md5", "-", capture_output=True).stdout
    return out.decode().strip() if isinstance(out, bytes) else str(out).strip()


def brief(name, items, judges, question, identical):
    lines = [f"# Blind comparison: {name}", "",
             question or "Which version explains its moment better to a viewer who knows nothing of the subject?", "",
             "Watch each version once at normal speed first; only what you notice then counts. Then look again as often as you like.",
             f"Do not read {Path('.cache') / 'blind'} or anything outside this folder that would tell you which version is which.", "",
             "For each item below, write one file named <your judge name>-<item>.md whose first two lines are:", "",
             "    VERDICT <item>: <letter, or = for no preference>",
             "    STRENGTH: clearly | slightly", "",
             "and then, in a few sentences, what you saw that decided it.", "", "## Items", ""]
    for it in items:
        lines.append(f"- {it['id']}: " + ", ".join(f"{L} ({it['files'][L]})" for L in sorted(it["files"])))
    if identical:
        lines += ["", "Identical versions (not copied, nothing to judge): " + ", ".join(identical)]
    lines += ["", f"{judges} judges; a majority decides."]
    return "\n".join(lines) + "\n"


def make(video, name, items, judges=JUDGES, question=None, rng=None):
    """Lay out the versions under random letters, write the brief and keep the key apart. Returns the folder."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise SystemExit(f"invalid comparison name {name!r}")
    rng = rng or random.SystemRandom()
    out = folder(video, name)
    if out.exists():
        raise SystemExit(f"{out} exists: pick a new name for a new comparison")
    out.mkdir(parents=True)
    key, listed, identical = {"name": name, "judges": judges, "items": {}}, [], []
    for it in items:
        if len(it.files) < 2:
            raise SystemExit(f"{it.id}: a comparison needs two or more versions")
        for f in it.files.values():
            if not Path(f).is_file():
                raise SystemExit(f"{it.id}: no file {f}")
        if len({picture(f) for f in it.files.values()}) == 1:
            identical.append(it.id)
            key["items"][it.id] = {"identical": True, "versions": {v: str(f) for v, f in it.files.items()}}
            continue
        versions = list(it.files)
        rng.shuffle(versions)
        labels = {}
        for letter, v in zip(LETTERS, versions):
            src = Path(it.files[v])
            dst = out / f"{it.id}-{letter}{src.suffix}"
            shutil.copyfile(src, dst)
            os.utime(dst, (MTIME, MTIME))
            labels[letter] = v
        key["items"][it.id] = {"labels": labels, "versions": {v: str(f) for v, f in it.files.items()}}
        listed.append({"id": it.id, "files": {L: f"{it.id}-{L}{Path(it.files[v]).suffix}" for L, v in labels.items()}})
    (out / "BRIEF.md").write_text(brief(name, listed, judges, question, identical))
    kf = key_file(video, name)
    kf.parent.mkdir(parents=True, exist_ok=True)
    kf.write_text(json.dumps(key, indent=1) + "\n")
    return out


VERDICT = re.compile(r"^\s*VERDICT\s+(\S+?)\s*:\s*([A-H]|=)\s*$", re.I)
STRENGTH = re.compile(r"^\s*STRENGTH\s*:\s*(clearly|slightly)\s*$", re.I)


def read_verdict(path, item):
    """(letter or "=", strength or None), or None for a malformed or mismatched file."""
    lines = path.read_text().splitlines()
    m = VERDICT.match(lines[0]) if lines else None
    if not m or m.group(1) != item:
        return None
    s = STRENGTH.match(lines[1]) if len(lines) > 1 else None
    return m.group(2).upper(), (s.group(1).lower() if s else None)


def tally(video, name):
    kf = key_file(video, name)
    if not kf.exists():
        raise SystemExit(f"no key for {name} at {kf}")
    key, out = json.loads(kf.read_text()), folder(video, name)
    result = {}
    for item, k in key["items"].items():
        if k.get("identical"):
            result[item] = {"identical": True, "winner": "identical"}
            continue
        votes, strengths, malformed = {v: 0 for v in k["labels"].values()}, {}, []
        votes["="] = 0
        files = sorted(p for p in out.glob(f"*-{item}.md"))
        for p in files:
            got = read_verdict(p, item)
            if got is None:
                malformed.append(p.name)
                continue
            letter, strength = got
            version = "=" if letter == "=" else k["labels"].get(letter)
            if version is None:
                malformed.append(p.name)
                continue
            votes[version] += 1
            strengths.setdefault(version, []).append(strength)
        cast = sum(votes.values())
        best = max((v for v in votes if v != "="), key=lambda v: votes[v])
        majority = votes[best] * 2 > key["judges"]
        missing = key["judges"] - cast
        winner = best if majority else "tie"
        st = strengths.get(best, []) if majority else []
        result[item] = {"votes": votes, "winner": winner, "missing": max(0, missing), "malformed": malformed,
                        "strength": ("clearly" if st.count("clearly") * 2 > len(st) else "slightly") if st else None}
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


def _items(pairs, items):
    out = []
    for p in pairs or []:
        out.append(Item(p[0], {"old": Path(p[1]), "new": Path(p[2])}))
    for p in items or []:
        out.append(Item(p[0], {f"v{i}": Path(f) for i, f in enumerate(p[1:], 1)}))
    return out


def main(args):
    if args.tally:
        for item, r in tally(args.video, args.name).items():
            if r.get("identical"):
                print(f"{item}: identical versions, nothing judged")
                continue
            votes = ", ".join(f"{v} {n}" for v, n in r["votes"].items())
            extra = (f"; {r['missing']} verdict(s) missing" if r["missing"] else "") + (f"; unreadable: {', '.join(r['malformed'])}" if r["malformed"] else "")
            print(f"{item}: {votes} -> {r['winner']}" + (f" ({r['strength']})" if r["strength"] else "") + extra)
        print(folder(args.video, args.name) / "result.json")
        return 0
    items = _items(args.pair, args.item)
    if not items:
        raise SystemExit("name at least one --pair CLIP OLD NEW or --item CLIP V1 V2 ...")
    out = make(args.video, args.name, items, args.judges, args.question)
    print(f"blind comparison laid out in {out}; give each of {args.judges} judges its BRIEF.md and only that folder.\n"
          f"Key (keep it from the judges): {key_file(args.video, args.name)}\nThen: studio blind {args.video} {args.name} --tally")
    return 0
