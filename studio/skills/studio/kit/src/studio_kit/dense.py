"""Checks on element boxes taken densely through each chapter, not only at its three check samples:
what happens during a move. Each is a look (a place to inspect, answerable with `studio intended`),
on by default only for a film with a kind; `--only` runs them on any film.

  overlap-dense  text on text (as overlap), at any sampled moment: during a cross-fade or a slide
  cutoff         a text box partly outside the frame while it is visibly there; unlike bounds, a box
                 under a moved camera counts, as its words are cut all the same
  legible-dense  text under video.json min_text_px (default MIN_TEXT_PX) while visibly there
  symbols        on-screen text that uses a glyph in place of a word (an arrow for "becomes");
                 video.json "symbols" replaces the list
  layout-shift   a node changes its paint (a highlight) while another node, unchanged, moves: a
                 highlight that pushes the layout about (a heuristic)
  pops           a node appears at nearly full opacity from one frame to the next, with no fade in:
                 found between dense samples and confirmed frame by frame (a heuristic)

Samples: every STEP-th frame, plus each sentence's first and last frame. Consecutive samples with the
same finding are one row with a time range.
"""
from . import settings
from . import timeline as tl

STEP = 5                 # frames between dense samples: 6 a second at 30 fps, the analysis's proposal; measure the cost on long chapters
SHOWN = 0.2              # opacity from which text counts as there to be read; a fade's first fifth is still arriving
MIN_TEXT_PX = 18         # the default text floor, the kit's legible check's; video.json min_text_px sets the film's own
SHIFT_PX = 4             # px another node must move during a paint change to count as a shift; above antialiasing jitter
POP_FROM, POP_TO = 0.05, 0.9   # a pop goes from under POP_FROM (or absent) to at least POP_TO in one frame
SYMBOLS = ("→", "←", "↑", "↓", "↔", "⇒", "⇐", "⇔", "⟶", "⟵", "➜", "➔")   # arrows standing for words; staging.md rule 9


def times(t, clips=None):
    """[{clip, t}] the dense samples of each chapter: every STEP-th frame and each sentence's ends."""
    out = []
    for c in t["tracks"]["scene"]:
        if clips is not None and c["id"] not in clips:
            continue
        n = tl.frames(t, c["id"])[1]
        frames = set(range(0, n, STEP))
        for s in t["tracks"].get("narration", []):
            if s.get("clip") == c["id"]:
                for x in (s["start"], s["end"]):
                    f = tl.half_up((x - c["start"]) * t["fps"])
                    if 0 <= f < n:
                        frames.add(f)
        out += [{"clip": c["id"], "t": round(f / t["fps"], 4), "frame": f} for f in sorted(frames)]
    return out


def boxes(video, engine, clips=None):
    """(layout, frames): boxes at the dense samples, in time order per chapter."""
    t = tl.load(video)
    reqs = times(t, clips)
    frames = engine.boxes_at([{"clip": r["clip"], "t": r["t"]} for r in reqs]) if reqs else []
    return engine.layout(), [{**f, "frame": r["frame"]} for f, r in zip(frames, reqs)]


def look(name, clip, a, b, detail):
    return {"check": name, "clip": clip, "t": round(a, 3), "end": round(b, 3), "ok": True, "severity": "warning",
            "detail": detail}


def ranges(name, frames, find):
    """Rows for findings `find(frame) -> {thing: detail}`, each thing's consecutive samples joined."""
    rows, open_ = [], {}
    for f in frames + [None]:
        found = find(f) if f else {}
        clip = f["clip"] if f else None
        for thing in list(open_):
            if thing not in found or open_[thing][0] != clip:
                c, a, b, d = open_.pop(thing)
                rows.append(look(name, c, a, b, d))
        for thing, detail in found.items():
            if thing not in open_:
                open_[thing] = [clip, f["t"], f["t"], detail]
            else:
                open_[thing][2] = f["t"]
    return sorted(rows, key=lambda r: (r["clip"], r["t"]))


def passed(name, frames, note):
    return [{"check": name, "clip": c, "ok": True, "detail": note} for c in sorted({f["clip"] for f in frames})]


def overlap_dense(video, dense):
    from .check import OVERLAP
    _, frames = dense

    def find(f):
        texts = [b for b in f["boxes"] if b.get("kind") == "text" and b["w"] > 2 and b["h"] > 2 and b.get("opacity", 1) >= SHOWN]
        out = {}
        for i, a in enumerate(texts):
            for b in texts[i + 1:]:
                if a["name"] == b["name"]:
                    continue
                w = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
                h = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
                if w > 0 and h > 0 and w * h > OVERLAP * min(a["w"] * a["h"], b["w"] * b["h"]):
                    pair = tuple(sorted((a["name"][:24], b["name"][:24])))
                    out[pair] = f"{pair[0]!r} and {pair[1]!r} overlap: look whether one is meant to cover the other in passing"
        return out
    return ranges("overlap-dense", frames, find) or passed("overlap-dense", frames, "no text on text at any dense sample")


def cutoff(video, dense):
    lay, frames = dense
    W, H = lay["width"], lay["height"]

    def find(f):
        out = {}
        for b in f["boxes"]:
            if b.get("kind") != "text" or b.get("opacity", 1) < SHOWN or b["w"] <= 2:
                continue
            x0, y0, x1, y1 = b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]
            inside = x1 > 0 and x0 < W and y1 > 0 and y0 < H
            cut = x0 < -1 or y0 < -1 or x1 > W + 1 or y1 > H + 1
            if inside and cut:
                out[b["name"][:28]] = f"{b['name'][:28]!r} is cut by the frame's edge while visible: look whether it is meant to leave that way"
        return out
    return ranges("cutoff", frames, find) or passed("cutoff", frames, "no visible text cut by the frame")


def min_text(video):
    return settings.raw(video).get("min_text_px", MIN_TEXT_PX)


def legible_dense(video, dense):
    _, frames = dense
    least = min_text(video)

    def find(f):
        return {b["name"][:28]: f"{b['name'][:28]!r} is {round(b['h'])} px tall, under {least} px: look whether it can be read at the size it is watched"
                for b in f["boxes"] if b.get("kind") == "text" and b["w"] > 2 and b["h"] < least and b.get("opacity", 1) >= SHOWN}
    return ranges("legible-dense", frames, find) or passed("legible-dense", frames, f"all visible text at least {least} px")


def symbols(video, dense):
    _, frames = dense
    glyphs = settings.raw(video).get("symbols", SYMBOLS)

    def find(f):
        out = {}
        for b in f["boxes"]:
            used = [g for g in glyphs if g in (b.get("text") or "")]
            if used and b.get("opacity", 1) >= SHOWN:
                out[b["name"][:28]] = (f"{b['name'][:28]!r} shows {' '.join(used)} in place of a word: look whether the word would read better")
        return out
    return ranges("symbols", frames, find) or passed("symbols", frames, "no glyph standing for a word")


def layout_shift(video, dense):
    _, frames = dense
    rows = []
    for a, b in zip(frames, frames[1:]):
        if a["clip"] != b["clip"]:
            continue
        before = {x.get("key", x["name"]): x for x in a["boxes"]}
        after = {x.get("key", x["name"]): x for x in b["boxes"]}
        both = [k for k in after if k in before]
        repainted = [k for k in both if (before[k].get("fill"), before[k].get("stroke")) != (after[k].get("fill"), after[k].get("stroke"))]
        if not repainted:
            continue
        moved = [k for k in both if k not in repainted and (before[k].get("fill"), before[k].get("stroke")) == (after[k].get("fill"), after[k].get("stroke"))
                 and max(abs(after[k]["x"] - before[k]["x"]), abs(after[k]["y"] - before[k]["y"])) > SHIFT_PX
                 and not after[k].get("camera")]
        if moved:
            rows.append(look("layout-shift", b["clip"], a["t"], b["t"],
                             f"{before[repainted[0]]['name'][:24]!r} changes colour while {before[moved[0]]['name'][:24]!r} moves: "
                             "look whether the highlight pushes the layout"))
    return rows or passed("layout-shift", frames, "no highlight that moves other elements")


def pops(video, dense, engine):
    """Candidates between dense samples (absent or faint, then nearly opaque), confirmed frame by frame."""
    _, frames = dense
    t = tl.load(video)
    candidates = []
    for a, b in zip(frames, frames[1:]):
        if a["clip"] != b["clip"] or a["frame"] == 0:
            continue
        before = {x.get("key", x["name"]): x.get("opacity", 1) for x in a["boxes"]}
        for x in b["boxes"]:
            k = x.get("key", x["name"])
            if before.get(k, 0) < POP_FROM and x.get("opacity", 1) >= POP_TO:
                candidates.append((a, b, k, x["name"]))
    rows = []
    for a, b, k, name in candidates[:40]:      # a cap on the frame-by-frame pass; a chapter with more is mostly cuts
        reqs = [{"clip": a["clip"], "t": round(f / t["fps"], 4)} for f in range(a["frame"], b["frame"] + 1)]
        seen = [next((x.get("opacity", 1) for x in fr["boxes"] if x.get("key", x["name"]) == k), 0) for fr in engine.boxes_at(reqs)]
        for i in range(1, len(seen)):
            if seen[i - 1] < POP_FROM and seen[i] >= POP_TO:
                at = reqs[i]["t"]
                rows.append(look("pops", a["clip"], at, at, f"{name[:28]!r} appears at full strength in one frame at {at:.2f} s: "
                                 "look whether it should fade or move in, or whether the cut is meant"))
                break
    return rows or passed("pops", frames, "nothing appears at full strength in one frame")
