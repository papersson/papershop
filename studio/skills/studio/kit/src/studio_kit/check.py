"""`studio check VIDEO`: deterministic checks that run through the engine interface.

  length       each clip's frame count, as the engine computes it, equals the timeline's
  determinism  sample frames rendered twice in separate engine calls have the same hash
  bounds       a look: a named element that leaves the frame (an exit through the edge can be meant)
  overlap      a look: two text elements covering each other (more than 30% of the smaller one's box) at a sample
  inframe      the element being narrated stays in frame (in_frame): at each sentence's sample, a named
               element whose label the sentence or its screen note says lies inside the visible stage,
               below the layout's header. A warning: the match is by name
  occluded     the element being narrated can be seen (occluded): a named 3D element the sentence says, at
               its check samples and at each event of the beat sheet, shows at least 30% of its pixels
               (the live engine's boxes report each 3D element's visible share). A warning, as inframe
  pacing       warn on crowded moves and unchanged stage intervals over 3 s outside marked predictions and breaths
               (motion.pacing), from the cut's rendered clips. A chapter with none is skipped unless
               --only pacing samples stills at 10 fps. Reading time depends on content; these
               diagnostics warn rather than prescribe fixed holds
  flash        no more than three general flashes in any second (motion.flashes, WCAG 2.3.1): read from
               the cut's rendered clips, a chapter with none skipped. A failure: a flash can trigger a seizure
  legend       with a colour legend in video.json: no colour stands for two meanings, no meaning is drawn
               in two colours, and a colour the legend reserves is on nothing else (legend.py). Warnings
  pauses       with effects (audio/sfx.json, or an audio entry with role sfx) and a narration: no effect peaks over -24 dBFS, at the master's level,
               during a spoken word (audio_check.guard; `studio audio-check` measures the rest of the sound)
  staging      with staging.json: introductions, replays, typing, questions and loops against the narration (staging.py): a
               failure for each named conflict (intro under voice, unsettled, question not held, loop runs on…)
  code-view    with data/codeview.json: fold and highlight ranges, a highlight's lead before its words, the complete
               program at the payoff, and every name closed (codeview.py)
  screens      with data/screens.json: every name declared, every desktop switch between sentences, nothing on a
               desktop before it arrives, its sounds current in audio/sfx.json; warnings for a terminal line that wraps
               inside a token and for typing that reads as autotype (screens.py). Its moments (each command typed,
               output shown, switch landed) are added to the samples of the boxed checks

Sample times are spread across each clip's sentences, `--samples` per clip (moments.check_samples).

Incremental by default: the per-chapter checks (length, determinism, bounds,
legible, overlap, pacing, flash, inframe, occluded) re-run only for chapters whose clip key changed since they last passed
there; a pass is remembered per chapter, check and format in .cache/check/ (a warning is a pass; a
pacing check skipped for want of a rendered clip runs again once a cut renders one). A warning is
remembered with its pass and printed again by each check that skips the chapter, until the chapter
changes. Video-wide checks always run. `--all` checks every chapter, and `studio publish` always runs
the full check as its gate.
"""
import hashlib
import json
import re
import tempfile
import shutil
import struct
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import moments
from . import proc
from . import settings
from . import timeline as tl
from .engine import Engine

SLACK = 1.0                              # px of tolerance on box edges; antialiasing reaches a pixel past a shape


OVERLAP = 0.3                            # share of the smaller text box another text box may cover; a stand-in, set when the check was written, never measured


def sample_times(t, per_clip, clips=None):
    """[{clip, t}]: the moments the per-chapter checks look at (moments.check_samples)."""
    return moments.requests(moments.check_samples(t, per_clip, clips))


def length(video, engine=None, clips=None):
    engine, t = engine or Engine(video), tl.load(video)
    rows = []
    scenes = [c for c in t["tracks"]["scene"] if clips is None or c["id"] in clips]
    if not scenes:
        return rows
    got_all = engine.durations([c["id"] for c in scenes])
    for c in scenes:
        want = tl.frames(t, c["id"])[1]
        got = got_all[c["id"]]
        rows.append({"check": "length", "clip": c["id"], "ok": got == want, "detail": f"engine {got} frames, timeline {want}"})
    return rows


def determinism(video, samples=3, engine=None, clips=None):
    """Render `samples` frames per clip twice, in separate engine calls, and compare their hashes.
    A frame that differs means some state leaks between frames (a timer, unseeded randomness)."""
    engine, t = engine or Engine(video), tl.load(video)
    reqs = moments.requests(moments.even(t, samples, clips))
    if not reqs:
        return []
    def pixels(path):
        data = Path(path).read_bytes()
        dimensions = struct.unpack(">II", data[16:24])
        raw = proc.ffmpeg("-i", path, "-f", "rawvideo", "-pix_fmt", "rgba", "-", capture_output=True).stdout
        return digest(struct.pack(">II", *dimensions) + raw), digest(data), raw

    digest = lambda data: hashlib.sha256(data).hexdigest()
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        def pair(requests, tag):
            runs = []
            for run in ("a", "b"):
                batch = [{**r, "out": str(Path(tmp) / f"{tag}-{run}-{r['clip']}-{r['t']}.png")} for r in requests]
                engine.stills(batch)
                runs.append([(r["out"], *pixels(r["out"])) for r in batch])
            return list(zip(*runs))
        first = pair(reqs, "first")
        failed = [i for i, (a, b) in enumerate(first) if a[1] != b[1]]
        retry = dict(zip(failed, pair([reqs[i] for i in failed], "retry"))) if failed else {}
        evidence = Path(video) / "research" / "determinism" / uuid.uuid4().hex[:12]
        for i, (r, (a, b)) in enumerate(zip(reqs, first)):
            same = a[1] == b[1]
            detail = f"pixels {a[1]} {b[1]}; png {a[2]} {b[2]}"
            if not same:
                evidence.mkdir(parents=True, exist_ok=True)
                c, d = retry[i]
                for item in (a, b, c, d):
                    shutil.copyfile(item[0], evidence / Path(item[0]).name)
                differences = sum(a[3][j:j+4] != b[3][j:j+4] for j in range(0, min(len(a[3]), len(b[3])), 4))
                detail += f"; retry {c[1]} {d[1]}; {'FLAKY' if c[1] == d[1] else 'REPEATED'}; differing pixels {differences}; evidence {evidence}"
            rows.append({"check": "determinism", "clip": r["clip"], "t": r["t"], "ok": same, "detail": detail})
        if failed:
            (evidence / "results.json").write_text(json.dumps({"engine": getattr(engine, "name", "test"),
                "browser": getattr(engine, "browser", None), "rows": rows}, indent=1) + "\n")
    return rows


def _boxes(video, per_clip, engine, clips=None):
    from . import screens
    t = tl.load(video)
    times = sample_times(t, per_clip, clips) + screens.sample_requests(video, t, clips)
    return engine.layout(), (engine.boxes_at(times) if times else [])


def bounds(video, samples=3, engine=None, boxes=None):
    """Every named element inside the frame. An
    element under a camera that has moved (a push-in, a pan: the engine marks its box "camera") may be
    cropped or left out of the shot: that is the camera's doing, and in_frame checks the narrated one.
    So may a 3D element its view crops (the engine marks its box "clipped").
    A box with no name of its own ("named" false) is never bounds' to
    fail, as the live engine reports no unnamed shape at all; a box a clip cuts is reported cut."""
    engine = engine or Engine(video)
    lay, frames = boxes or _boxes(video, samples, engine)
    W, H = lay["width"], lay["height"]
    rows = []
    for f in frames:
        bad = []
        for b in f["boxes"]:
            out = b["x"] < -SLACK or b["y"] < -SLACK or b["x"] + b["w"] > W + SLACK or b["y"] + b["h"] > H + SLACK
            if out and not b.get("camera") and not b.get("clipped") and b.get("named", True):
                bad.append(f"{b['name']!r} leaves the frame")
        rows.append({"check": "bounds", "clip": f["clip"], "t": f["t"], "ok": True,
                     **({"severity": "warning", "gate": True} if bad else {}),
                     "detail": "; ".join(bad) + (": look whether it is meant to leave through the edge" if bad else "")})
    return rows


def overlap(video, samples=3, engine=None, boxes=None):
    """Two different text elements on top of each other: one label hides the other. Text inside a
    shape is fine (only text boxes are compared)."""
    engine = engine or Engine(video)
    _, frames = boxes or _boxes(video, samples, engine)
    rows = []
    for f in frames:
        texts = [b for b in f["boxes"] if b.get("kind") == "text" and b["w"] > 2 and b["h"] > 2]
        bad = []
        for i, a in enumerate(texts):
            for b in texts[i + 1:]:
                if a["name"] == b["name"]:
                    continue
                w = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
                h = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
                if w > 0 and h > 0 and w * h > OVERLAP * min(a["w"] * a["h"], b["w"] * b["h"]):
                    bad.append(f"{a['name'][:24]!r} and {b['name'][:24]!r} overlap")
        rows.append({"check": "overlap", "clip": f["clip"], "t": f["t"], "ok": True,
                     **({"severity": "warning", "gate": True} if bad else {}),
                     "detail": "; ".join(bad[:4]) + (": look whether one is meant to cover the other" if bad else "")})
    return rows


# inframe: a box's label is its name without the kind the kit prefixes ("node server" is "server"); a
# few names are kinds alone and never a label. An element named after its key (live text) rarely
# matches a sentence, which is why the check is a warning.
KINDS = ("board box ", "board text ", "box ", "node ", "layer ", "panel ", "close-up ", "term ", "variable ", "column ")
NOT_LABELS = {"rect", "card", "token", "ghost", "minimap", "close-up", "background", "title", "panel",
              "code", "terminal", "table", "json", "look tag", "board tag", "board note", "board dot"}
SMALL_WORDS = {"a", "an", "the", "of", "to", "in", "on", "is", "it", "and", "or", "at", "by", "for"}


def _said(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def narrated(name, words):
    """Whether an element named `name` is what `words` (a sentence's, lowercased) talk about: its label's
    words appear together, in order, each as said or with a plural ending ("head" in "heads"). A number
    ending the label counts one of several ("head 2" is a head, "every head lands" names it). Labels of
    small words only, or under three letters, never match."""
    label = next((name[len(k):] for k in KINDS if name.startswith(k)), name)
    want = _said(label)
    while len(want) > 1 and want[-1].isdigit():
        want = want[:-1]
    if name in NOT_LABELS or not want or len("".join(want)) < 3 or set(want) <= SMALL_WORDS:
        return False
    same = lambda said, w: said in (w, w + "s", w + "es")
    return any(all(same(s, w) for s, w in zip(words[i:i + len(want)], want)) for i in range(len(words) - len(want) + 1))


class Narration:
    """What each sentence says, with its screen note (boards/notes.json), for the checks that ask
    whether an element on screen is the one being narrated (in_frame, occluded)."""

    def __init__(self, video, t, samples):
        self.entries = {s["id"]: s for s in t["tracks"]["narration"]}
        notes_file = Path(video) / "boards" / "notes.json"
        self.notes = json.loads(notes_file.read_text()) if notes_file.exists() else {}
        self.sample = {(m["clip"], round(m["t"], 3)): m["sentence"] for m in moments.check_samples(t, samples) if m.get("sentence")}

    def at_sample(self, f):
        """The sentence a check sample (a boxes frame) was taken at the end of, or None."""
        return self.sample.get((f["clip"], round(f["t"], 3)))

    def spoken_at(self, time):
        """The sentence being spoken at a video time, or the last one before it (its picture may still
        be on screen), or None before the first."""
        before = [s for s in self.entries.values() if s["start"] <= time]
        return max(before, key=lambda s: s["start"])["id"] if before else None

    def words(self, sid):
        return _said(" ".join([self.entries.get(sid, {}).get("text", ""), self.notes.get(sid, "")]))


def in_frame(video, samples=3, engine=None, boxes=None):
    """At each sentence's check sample, every shown element the sentence (or its screen note in
    boards/notes.json) names lies inside the visible stage: inside the frame (the camera's view, as
    boxes are measured after it), below the layout's header, and not cut by
    its 3D view ("clipped"). An element wholly inside the header strip is header content and is left
    alone. A warning, not a failure."""
    engine = engine or Engine(video)
    t = tl.load(video)
    lay, frames = boxes or _boxes(video, samples, engine)
    W, H, header = lay["width"], lay["height"], (lay.get("header") or {}).get("height", 0)
    said = Narration(video, t, samples)
    rows = []
    for f in frames:
        sid = said.at_sample(f)
        if sid is None:
            continue
        words = said.words(sid)
        bad = {}
        for b in f["boxes"]:
            if b.get("opacity", 1) < 0.05 or b["w"] <= 2 or b["h"] <= 2 or not narrated(b["name"], words):
                continue
            x0, y0, x1, y1 = b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]
            if header and y0 >= -SLACK and y1 <= header + SLACK:      # within the header strip, not pushed off the top
                continue
            where = [side for side, out in (("left", x0 < -SLACK), ("right", x1 > W + SLACK),
                                            ("top" if not header else "header", y0 < header - SLACK), ("bottom", y1 > H + SLACK)) if out]
            if b.get("clipped") and not where:
                where = ["cut by its view"]
            if x1 <= 0 or x0 >= W or y1 <= header or y0 >= H:
                where = ["out of frame"]
            if where:
                bad.setdefault(b["name"], f"{b['name']!r} ({' and '.join(where)})")
        detail = (f"{sid} narrates " + "; ".join(bad.values()) + " outside the visible stage") if bad else ""
        rows.append({"check": "inframe", "clip": f["clip"], "t": f["t"], "ok": True, "detail": detail,
                     **({"severity": "warning"} if bad else {})})
    return rows


OCCLUDED = 0.3         # the share of a narrated 3D element's pixels that must show


def occluded(video, samples=3, engine=None, boxes=None, clips=None):
    """A named 3D element the narration names can be seen: at each sentence's check sample, and at each
    event of the beat sheet (two frames after its cue, against the sentence spoken then), an element
    the sentence (or its screen note) names shows at least OCCLUDED of its pixels, the rest hidden by
    nearer geometry. The live engine's 3D stage reports each named element's visible share; other
    engines report none, and there is nothing to check. A warning, as in_frame: the match is by name."""
    engine = engine or Engine(video)
    t = tl.load(video)
    _, frames = boxes or _boxes(video, samples, engine, clips)
    said = Narration(video, t, samples)
    looks = [(f, said.at_sample(f), None) for f in frames]
    if getattr(engine, "name", None) == "live":
        found = moments.events(t, clips)
        if found:
            for m, f in zip(found, engine.boxes_at(moments.requests(found))):
                looks.append((f, said.spoken_at(m["time"]), m["label"]))
    rows = []
    for f, sid, event in looks:
        if sid is None:
            continue
        words = said.words(sid)
        hidden = sorted({f"{b['name']!r} ({b['visible']:.0%} visible)" for b in f["boxes"]
                         if b.get("kind") == "3d" and "visible" in b and b.get("opacity", 1) >= 0.05
                         and b["visible"] < OCCLUDED and narrated(b["name"], words)})
        where = f"at {event}, " if event else ""
        detail = f"{where}{sid} narrates " + "; ".join(hidden) + " hidden behind other geometry" if hidden else ""
        rows.append({"check": "occluded", "clip": f["clip"], "t": f["t"], "ok": True, "detail": detail,
                     **({"severity": "warning"} if hidden else {})})
    return rows


def luminance(rgb):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a, b):
    """WCAG contrast between two sRGB colours (the theme's tests read it)."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


CHECKS = ("length", "determinism", "bounds")


def config(video):
    return settings.load(video)




def _cache_file(video, fmt, samples):
    return Path(video) / ".cache" / "check" / f"{(fmt or '16:9').replace(':', 'x')}-s{samples}.json"


def _warnings_file(video, fmt, samples):
    return _cache_file(video, fmt, samples).with_suffix(".warnings.json")


def changed_clips(video, kinds, samples=3, fmt=None):
    """({clip: key}, {kind: clip ids whose key changed for that kind since it last passed})."""
    from .keys import clip_key
    t = tl.load(video)
    keys = {c["id"]: clip_key(video, t, c["id"], "check", fmt=fmt) for c in t["tracks"]["scene"]}
    f = _cache_file(video, fmt, samples)
    passed = json.loads(f.read_text()) if f.exists() else {}
    from .motion import rendered_clip

    def want(cid, kind):      # a check of the rendered clip skipped for want of one runs once a cut renders one
        return keys[cid] + ("+skipped" if kind in RENDERED and rendered_clip(video, t, cid, fmt) is None else "")
    return keys, {kind: {cid for cid in keys if passed.get(cid, {}).get(kind) != want(cid, kind)} for kind in kinds}


def remember(video, rows, keys, kinds, samples=3, fmt=None):
    """Record a pass for each (clip, kind) that ran in `rows` with no failure, and its warnings with it."""
    f = _cache_file(video, fmt, samples)
    passed = json.loads(f.read_text()) if f.exists() else {}
    ran, failed = set(), set()
    for r in rows:
        if r["check"] in kinds and r.get("clip") in keys and not r.get("remembered"):
            ran.add((r["clip"], r["check"]))
            if not r["ok"]:
                failed.add((r["clip"], r["check"]))
    skipped = {(r["clip"], r["check"]) for r in rows if r.get("skipped")}
    for cid, kind in ran - failed:
        passed.setdefault(cid, {})[kind] = keys[cid] + ("+skipped" if (cid, kind) in skipped else "")
    for cid, kind in failed:
        passed.get(cid, {}).pop(kind, None)
    passed = {cid: v for cid, v in passed.items() if cid in keys}
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(passed, indent=1, sort_keys=True))
    w = _warnings_file(video, fmt, samples)
    warned = json.loads(w.read_text()) if w.exists() else {}
    for cid, kind in ran:
        warned.get(cid, {}).pop(kind, None)
    for r in rows:
        key = (r.get("clip"), r["check"])
        if key in ran - failed and r.get("severity") == "warning" and not r.get("remembered"):
            entry = warned.setdefault(key[0], {}).setdefault(key[1], {"key": passed[key[0]][key[1]], "rows": []})
            entry["rows"].append(r)
    warned = {cid: v for cid, v in warned.items() if cid in keys and v}
    w.write_text(json.dumps(warned, indent=1, sort_keys=True))


def open_warnings(video, rows, kinds, samples=3, fmt=None):
    """The warnings remembered with the pass of each (clip, kind) that did not run in `rows`, while
    that pass still holds (the chapter has not changed): marked remembered, to be printed again."""
    w, f = _warnings_file(video, fmt, samples), _cache_file(video, fmt, samples)
    if not w.exists() or not f.exists():
        return []
    warned, passed = json.loads(w.read_text()), json.loads(f.read_text())
    ran = {(r.get("clip"), r["check"]) for r in rows}
    return [{**r, "remembered": True} for cid, by in warned.items() for kind, entry in by.items()
            if kind in kinds and (cid, kind) not in ran and passed.get(cid, {}).get(kind) == entry["key"]
            for r in entry["rows"]]


# --- the table of checks ----------------------------------------------------------------------------
# One row per check, in the order `studio check` runs them. scope says what a check reads: "video"
# (files and the timeline, before any browser), "clip" (the engine, per chapter), "samples" (element
# boxes at the check samples), "rendered" (the cut's rendered clips), "film" (the whole video through
# the engine). chapter: incremental per chapter and part of `studio check --chapter`. default: whether
# a run without --only includes it. A row that fails is a limit (it stops work) and a warning is a look
# (fix it, or answer it with `studio intended`); see the tier function.

@dataclass(frozen=True)
class Check:
    name: str
    scope: str
    run: Callable
    default: Callable = lambda video: True
    chapter: bool = False
    help: str = ""


def _exists(*parts):
    return lambda video: Path(video, *parts).exists()


def _never(video):
    return False


def _with_kind(video):
    """New checks are on by default only for a film that names its kind (kinds.py), so a film made
    before them checks exactly as it did."""
    return "kind" in settings.raw(video)


def _declares(video):
    """The lifetimes checks run where a scene declares owners (c.own), or for a film with a kind."""
    from . import lifetimes
    return _with_kind(video) or lifetimes.any_declared(video)


class Context:
    """What a check's run reads: the video, the engine, the chapters due, and the boxes at the check
    samples, measured once for every check that reads them."""

    def __init__(self, video, samples, engine, fmt, default, clips, due, keys):
        self.video, self.samples, self.engine, self.fmt, self.default = video, samples, engine, fmt, default
        self.clips, self.due, self.keys, self._boxes = clips, due, keys, None

    def clips_for(self, name):
        """The chapters a check runs on: those due for it alone when it reads rendered clips (a cut can
        make it due without re-running the others), else those due for any per-chapter check."""
        return self.due.get(name, self.clips) if REGISTRY[name].scope == "rendered" else self.clips

    @property
    def boxes(self):
        if self._boxes is None:
            self._boxes = _boxes(self.video, self.samples, self.engine, self.clips)
        return self._boxes

    @property
    def dense(self):
        """Boxes at the dense samples (dense.py), measured once for the dense checks."""
        if getattr(self, "_dense", None) is None:
            from . import dense
            self._dense = dense.boxes(self.video, self.engine, self.clips)
        return self._dense

    @property
    def owners(self):
        """The owners at the dense samples of the declared chapters (lifetimes.py), measured once."""
        if getattr(self, "_owners", None) is None:
            from . import lifetimes
            self._owners = lifetimes.frames(self.video, self.engine, self.clips)
        return self._owners

    @property
    def measured_boxes(self):
        return self._boxes


def _module(name):
    import importlib
    return importlib.import_module(f".{name}", __package__)


def _checks():
    m = _module
    return [
        Check("script", "video", lambda x: m("script_check").run(x.video), _exists("SCRIPT.md"),
              help="the narration against the script rules (script_check.py; no browser)"),
        Check("pauses", "video", lambda x: m("audio_check").guard(x.video),
              help="no effect peaks over -24 dBFS during a spoken word"),
        Check("staging", "video", lambda x: m("staging").check(x.video), _exists("staging.json"),
              help="staging.json against the narration"),
        Check("code-view", "video", lambda x: m("codeview").check(x.video), _exists("data", "codeview.json"),
              help="data/codeview.json's folds and highlights"),
        Check("screens", "video", lambda x: m("screens").check(x.video), _exists("data", "screens.json"),
              help="data/screens.json's desktops, typing and sounds"),
        Check("world", "video", lambda x: m("world").check(x.video), _exists("data", "world.json"),
              help="data/world.json: each step starts where the last left the example (world.py)"),
        Check("cast", "video", lambda x: m("world").cast_check(x.video), _exists("data", "cast.json"),
              help="a look: a chapter that draws a cast member itself (data/cast.json)"),
        Check("length", "clip", lambda x: length(x.video, x.engine, x.clips), chapter=True,
              help="each clip's frame count equals the timeline's"),
        Check("determinism", "clip", lambda x: determinism(x.video, x.samples, x.engine, x.clips), chapter=True,
              help="sample frames rendered twice have the same hash"),
        Check("inframe", "samples", lambda x: in_frame(x.video, x.samples, x.engine, x.boxes), chapter=True,
              help="the narrated element stays in frame"),
        Check("occluded", "samples", lambda x: occluded(x.video, x.samples, x.engine, x.boxes, x.clips), chapter=True,
              help="a narrated 3D element is not hidden"),
        Check("overlap", "samples", lambda x: overlap(x.video, x.samples, x.engine, x.boxes), chapter=True,
              help="a look: text on top of other text"),
        Check("legible", "samples", lambda x: m("motion").legible(x.video, x.samples, x.engine, x.boxes), chapter=True,
              help="a look: text under video.json min_text_px (26 px at 1080p by default)"),
        Check("bounds", "samples", lambda x: bounds(x.video, x.samples, x.engine, x.boxes), chapter=True,
              help="a look: a named element leaving the frame"),
        Check("legend", "film", lambda x: m("legend").check(x.video, x.samples, x.engine, x.measured_boxes, x.clips, x.fmt, x.keys),
              help="one colour, one meaning; with video.json legend"),
        Check("pacing", "rendered", lambda x: m("motion").pacing(x.video, x.engine, x.clips_for("pacing"), stills=not x.default),
              chapter=True, help="crowding and dead time"),
        Check("flash", "rendered", lambda x: m("motion").flashes(x.video, x.clips_for("flash"), x.fmt), chapter=True,
              help="at most three flashes a second"),
        Check("empty", "rendered", lambda x: m("pixels").check_empty(x.video, x.clips_for("empty"), x.fmt), _with_kind,
              chapter=True, help="a look: a nearly empty screen while words are spoken (pixels.py)"),
        Check("stale", "rendered", lambda x: m("pixels").check_stale(x.video, x.engine, x.clips_for("stale"), x.fmt), _with_kind,
              chapter=True, help="a look: a new sentence starts while the picture does not change (pixels.py)"),
        Check("overlap-dense", "dense", lambda x: m("dense").overlap_dense(x.video, x.dense), _with_kind, chapter=True,
              help="a look: text on text at any dense sample, during moves too (dense.py)"),
        Check("cutoff", "dense", lambda x: m("dense").cutoff(x.video, x.dense), _with_kind, chapter=True,
              help="a look: visible text cut by the frame's edge"),
        Check("legible-dense", "dense", lambda x: m("dense").legible_dense(x.video, x.dense), _with_kind, chapter=True,
              help="a look: visible text under video.json min_text_px at any dense sample"),
        Check("symbols", "dense", lambda x: m("dense").symbols(x.video, x.dense), _with_kind, chapter=True,
              help="a look: a glyph standing in for a word"),
        Check("layout-shift", "dense", lambda x: m("dense").layout_shift(x.video, x.dense), _with_kind, chapter=True,
              help="a look: a highlight that moves other elements"),
        Check("pops", "dense", lambda x: m("dense").pops(x.video, x.dense, x.engine), _with_kind, chapter=True,
              help="a look: an element at full strength in one frame"),
        Check("orphan", "owners", lambda x: m("lifetimes").orphan(x.video, x.owners), _declares, chapter=True,
              help="in a chapter that calls c.own, a visible node no owner drew (lifetimes.py)"),
        Check("owners", "owners", lambda x: m("lifetimes").owners(x.video, x.owners), _declares, chapter=True,
              help="in a chapter that calls c.own, nothing but the ground under spoken words; with plan.json, looks at owners that outstay and subjects not shown"),
        Check("dead", "film", lambda x: m("motion").dead_beats(x.video, engine=x.engine), _never, help="motion: dead beats"),
        Check("loop", "film", lambda x: m("motion").loop_seam(x.video, x.engine), lambda v: bool(config(v).get("loop")),
              help="motion: a loop meets itself"),
        Check("provenance", "film", lambda x: m("motion").provenance(x.video), _exists("assets", "provenance.json"),
              help="assets used are recorded"),
    ]


REGISTRY = {c.name: c for c in _checks()}
PER_CLIP = tuple(c.name for c in REGISTRY.values() if c.chapter)
RENDERED = tuple(c.name for c in REGISTRY.values() if c.chapter and c.scope == "rendered")


def more():
    """The help line for --only: every check the table knows beyond the three that always run."""
    return ", ".join(f"{c.name} ({c.help})" for c in REGISTRY.values() if c.name not in CHECKS)


MORE = more()


def chapter_checks(video):
    """The checks `studio check --chapter` runs by default: the per-chapter rows of the table that are
    on for this video."""
    return [c.name for c in REGISTRY.values() if c.chapter and c.default(video)]


def tier(row):
    """A row's tier: "limit" for a failure, which stops work; "look" for a warning, which asks to be
    fixed or answered with a reason (`studio intended`); "note" for information; None for a pass.
    Derived from ok and severity, so the rows the checks made before tiers keep their shape."""
    return row.get("tier") or ("limit" if not row["ok"] else "look" if row.get("severity") == "warning" else None)


def run(video, samples=3, only=None, engine=None, fmt=None, everything=True, chapter=None):
    """The checks of the table, in its order. With everything=False, the per-chapter checks run only on
    chapters whose clip key changed since they last passed (see changed_clips); a pass is remembered
    either way."""
    default = only is None
    only = set(only) if only else {c.name for c in REGISTRY.values() if c.default(video)}
    if only - set(REGISTRY):
        raise SystemExit("unknown checks: " + ", ".join(sorted(only - set(REGISTRY))))
    chosen = [c for c in REGISTRY.values() if c.name in only]
    before = Context(video, samples, None, fmt, default, None, {}, {})
    rows = [r for c in chosen if c.scope == "video" for r in c.run(before)]
    if all(c.scope == "video" for c in chosen):
        return _finish(video, rows)
    engine = engine or Engine(video, fmt=fmt)
    kinds = sorted(only & set(PER_CLIP))
    keys, by_kind = changed_clips(video, kinds, samples, fmt)
    todo = set().union(*by_kind.values())
    # checks of the rendered clips can be due alone, after a cut: they don't re-run the others
    clips = None if everything else set().union(*(v for k, v in by_kind.items() if k not in RENDERED))
    due = {k: None if everything else v for k, v in by_kind.items() if k in RENDERED}
    if chapter:
        clips = {chapter} if clips is None else clips & {chapter}
        due = {k: {chapter} if v is None else v & {chapter} for k, v in due.items()}
    if not everything:
        skipped = sorted(set(keys) - todo, key=lambda c: list(keys).index(c))
        print(f"check: {len(todo)} chapter(s) changed since their last pass"
              + (f"; skipping {', '.join(skipped)} (unchanged, passed before)" if skipped else "")
              + " (--all checks every chapter)", flush=True)
    ctx = Context(video, samples, engine, fmt, default, clips, due, keys)
    for c in chosen:
        if c.scope != "video":
            rows += c.run(ctx)
    remember(video, rows, keys, kinds, samples, fmt)
    return _finish(video, rows + open_warnings(video, rows, kinds, samples, fmt))


def _finish(video, rows):
    """The rows with the builder's answers (intended.py) matched to the looks."""
    from . import intended
    return intended.apply(video, rows)


def summary(rows):
    """One line: per check, how many rows passed, warned, were skipped and failed; a warning is not
    counted as ok."""
    by = {}
    for r in rows:
        tally = by.setdefault(r["check"], {"ok": 0, "warning": 0, "skipped": 0, "FAILED": 0})
        tally["FAILED" if not r["ok"] else "warning" if r.get("severity") == "warning" else "skipped" if r.get("skipped") else "ok"] += 1
    return "; ".join(f"{k}: " + ", ".join(f"{n} {what}{'s' if what == 'warning' and n > 1 else ''}"
                                          for what, n in v.items() if n or what == "ok") for k, v in by.items())


def main(args):
    only = args.only.split(",") if args.only else None
    if getattr(args, "chapter", None):
        from . import chapter
        rows = chapter.check(args.video, args.chapter, args.samples, only, args.format)
    else:
        if (Path(args.video) / "timeline.json").exists():
            tl.build(args.video)
        rows = run(args.video, args.samples, only, fmt=args.format, everything=getattr(args, "all", False))
    for r in rows:
        where = f"{r['clip']}" + (f" t={r['t']}" if "t" in r else "")
        mark = ("LOOK" if tier(r) == "look" else "note" if tier(r) == "note" else "skip" if r.get("skipped")
                else "ok  " if r["ok"] else "FAIL")
        again = " (open since an earlier check; the chapter is unchanged)" if r.get("remembered") else ""
        answer = f" (intended: {r['intended']})" if r.get("intended") else ""
        print(f"{mark}  {r['check']:11} {where:16} {r['detail']}{again}{answer}".rstrip())
    print(summary(rows))
    return 1 if any(not r["ok"] for r in rows) else 0
