"""Declared lifetimes: what a scene says each drawn thing is for, and how long it stays.

A live scene declares an owner with `c.own(name, span, draw)` (and furniture that lives the whole
chapter with `c.ground(draw)`); every node drawn inside carries the owner, and its opacity follows
the owner's fade, which leaves at the next sentence after the span by default. A chapter that calls
c.own at least once is declared, and these checks hold it to its declarations:

  orphan   a visible node in a declared chapter that no owner drew (outside the back and bg layers
           and the kit's own header and overlay): a limit, since the scene declared ownership and
           broke it; the fix is to declare the node, never to change the picture
  owners   in a declared chapter, a spoken word at which nothing but the ground is visible: a limit,
           for the same reason (an empty screen the declarations made). With a plan.json at the video
           root (keyed by sentence id: subject, keeps, enters, leaves), also a look for an owner left
           over from a sentence that does not keep it and for a subject that is not visible

`studio lifetimes VIDEO --chapter CLIP` prints, per sentence, what is on, what enters and what leaves.
Chapters that never call c.own are not checked: films written before owners keep working as they were.
"""
import json
import re
from pathlib import Path

from . import dense
from . import timeline as tl

VISIBLE = 0.05      # opacity from which a node counts as on screen; the in_frame check's floor
LEFT_AFTER = 0.6    # seconds after a sentence's first word by which an owner its plan lists in "leaves" must be gone; the default fade-out (0.4 s) plus a margin
LONG = 6            # sentences an owner other than the ground may stay before the report points at it; a span that long is usually hand-timed opacity inside one owner
EXEMPT_LAYERS = ("back", "bg")


def declared(video, clip):
    """Whether a chapter's scene calls c.own (or c.ground): read from its source, before any render."""
    f = Path(video) / "scenes" / f"{clip}.js"
    return f.exists() and bool(re.search(r"\.(own|ground)\(", f.read_text()))


def any_declared(video):
    """Whether any chapter's scene declares owners: the chapters the timeline names, else every scene
    file but the copied templates (example-*.js)."""
    try:
        ids = [c["id"] for c in tl.load(video)["tracks"]["scene"]]
    except (FileNotFoundError, SystemExit, KeyError, json.JSONDecodeError):
        ids = [f.stem for f in (Path(video) / "scenes").glob("*.js") if not f.name.startswith("example-")]
    return any(declared(video, i) for i in ids)


def frames(video, engine, clips=None):
    """Owners at the dense samples (dense.times) of the declared chapters: [{clip, t, declared, nodes}]."""
    t = tl.load(video)
    clips = {c["id"] for c in t["tracks"]["scene"] if (clips is None or c["id"] in clips) and declared(video, c["id"])}
    reqs = dense.times(t, clips) if clips else []
    return engine.owners_at([{"clip": r["clip"], "t": r["t"]} for r in reqs]) if reqs else []


def visible(f):
    return [n for n in f["nodes"] if n.get("opacity", 1) >= VISIBLE]


def owners_on(f):
    return {n["owner"] for n in visible(f) if n.get("owner")}


def arriving(f):
    """Whether an owner other than the ground has begun its span at this sample and not yet left: its
    fade-in starts on its first word, so that word's first frame shows it at nothing yet."""
    return any(d["name"] != "ground" and d["from"] - 1e-6 <= f["t"] and (d.get("leave") is None or f["t"] < d["leave"])
               for d in f.get("declared", []))


def plan(video):
    p = Path(video) / "plan.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise SystemExit(f"{p} is not valid JSON: {e}")


def orphan(video, found):
    rows, seen = [], set()
    for f in found:
        for n in visible(f):
            if n.get("owner") or n.get("layer") in EXEMPT_LAYERS or (f["clip"], n["key"]) in seen:
                continue
            seen.add((f["clip"], n["key"]))
            rows.append({"check": "orphan", "clip": f["clip"], "t": f["t"], "ok": False,
                         "detail": f"{n['key'][:32]!r} is drawn with no owner: draw it inside c.own or c.ground"})
    clips = sorted({f["clip"] for f in found})
    bad = {r["clip"] for r in rows}
    return rows + [{"check": "orphan", "clip": c, "ok": True, "detail": "every visible node has an owner"} for c in clips if c not in bad]


def _sentence(t, clip, at):
    start = tl.clip(t, clip)["start"]
    before = [s for s in t["tracks"]["narration"] if s.get("clip") == clip and s["start"] - start <= at + 1e-6]
    return max(before, key=lambda s: s["start"]) if before else None


def owners(video, found):
    """The declared-empty limit, and with plan.json the stale and subject looks."""
    from . import pixels
    if not found:
        return []
    t = tl.load(video)
    want = plan(video)
    rows = []
    for clip in sorted({f["clip"] for f in found}):
        mine = [f for f in found if f["clip"] == clip]
        spoken = pixels.speech(t, clip)
        empty = [f for f in mine if any(a <= f["t"] <= b for a, b in spoken) and not (owners_on(f) - {"ground"})
                 and not arriving(f)]
        for run in _runs(empty, mine):
            rows.append({"check": "owners", "clip": clip, "t": run[0], "end": run[1], "ok": False,
                         "detail": f"nothing but the ground is on screen while words are spoken ({run[0]:.2f}-{run[1]:.2f} s): "
                                   "an owner's span ends before its words do; widen the span or give the words an owner"})
        start = tl.clip(t, clip)["start"]
        for s in [s for s in t["tracks"]["narration"] if s.get("clip") == clip and s["id"] in want]:
            p, a, b = want[s["id"]], s["start"] - start, s["end"] - start
            mid = min(mine, key=lambda f: abs(f["t"] - (a + b) / 2))
            on = owners_on(mid)
            if p.get("subject") and p["subject"] not in on:
                rows.append({"check": "owners", "clip": clip, "t": mid["t"], "ok": True, "severity": "warning", "sentence": s["id"],
                             "detail": f"{s['id']}'s plan names {p['subject']!r} as its subject, which is not on screen at its middle: "
                                       "look whether the plan or the scene is wrong"})
            allowed = set([p.get("subject")] + p.get("keeps", []) + p.get("enters", []) + ["ground"])
            extra = sorted(on - allowed) if ("keeps" in p or "subject" in p) else []
            late = [f for f in mine if a + LEFT_AFTER <= f["t"] <= b]
            stayed = sorted({o for o in p.get("leaves", []) for f in late if o in owners_on(f)})
            for o in sorted(set(extra) | set(stayed)):
                rows.append({"check": "owners", "clip": clip, "t": mid["t"], "ok": True, "severity": "warning", "sentence": s["id"],
                             "detail": f"{o!r} is on screen during {s['id']}, whose plan " + ("lists it as leaving" if o in stayed else "neither keeps nor names it")
                                       + ": look whether it outstays its sentence"})
        if not any(r["clip"] == clip for r in rows):
            rows.append({"check": "owners", "clip": clip, "ok": True, "detail": "every spoken word has an owner on screen"})
    return rows


def _runs(hits, frames):
    """[(start, end)] runs of consecutive samples in `hits` (a subset of `frames`, in order)."""
    index = {id(f): i for i, f in enumerate(frames)}
    out, last = [], None
    for f in hits:
        i = index[id(f)]
        if out and last == i - 1:
            out[-1][1] = f["t"]
        else:
            out.append([f["t"], f["t"]])
        last = i
    return [tuple(r) for r in out]


def report(video, found, clip):
    """Lines: per sentence of the chapter, the owners on screen at its middle, what entered and what left."""
    t = tl.load(video)
    mine = [f for f in found if f["clip"] == clip]
    if not mine:
        return [f"{clip} declares no owners (no c.own in scenes/{clip}.js)"]
    start = tl.clip(t, clip)["start"]
    lines, before, alive = [], set(), {}
    for s in [s for s in t["tracks"]["narration"] if s.get("clip") == clip]:
        mid = (s["start"] + s["end"]) / 2 - start
        on = owners_on(min(mine, key=lambda f: abs(f["t"] - mid)))
        for o in on:
            alive[o] = alive.get(o, 0) + 1
        lines.append(f"{s['id']}: on {', '.join(sorted(on)) or 'nothing'}"
                     + (f"; enters {', '.join(sorted(on - before))}" if on - before else "")
                     + (f"; leaves {', '.join(sorted(before - on))}" if before - on else ""))
        before = on
    long = sorted(o for o, n in alive.items() if n > LONG and o != "ground")
    if long:
        lines.append(f"on for more than {LONG} sentences: {', '.join(long)}; look whether its opacity is timed by hand inside one owner")
    return lines


def main(args):
    from .engine import Engine
    from . import chapter
    with chapter.working_copy(args.video, args.chapter) as (work, _):
        found = frames(work, Engine(work), {args.chapter})
        print("\n".join(report(work, found, args.chapter)))
    return 0
