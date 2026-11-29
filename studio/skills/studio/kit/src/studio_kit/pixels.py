"""Checks read off a chapter's rendered clip, for any film, declared or not: places to look at.

  empty   the screen is (nearly) empty while words are spoken: the attention audit's `drawn` share
          (tiles visibly different from the frame's median ground) under EMPTY_DRAWN for at least
          EMPTY_MIN seconds of speech
  stale   a new sentence starts while the picture does not change: an unchanged span (motion's
          pacing signal, marked rests left out) of at least STALE_MIN seconds, cut at the last word
          spoken inside it, with a sentence beginning inside it

Both are looks, never limits: a deliberate black beat or a still picture the voice talks over can be
right. A row names the place and what to inspect; the builder fixes it or answers it with
`studio intended`. They read the cut's clip of the current scenes (a chapter without one is skipped,
as pacing is) and are on by default only for a film with a kind.

The numbers were calibrated on one film's chapter files, read-only (2026-11-29): an accepted cut had
nearly-empty runs of at most 0.6 s (cross-fades) and an earlier cut had a 2.0 s empty screen; the
accepted cut's longest unchanged span with a sentence starting inside it was 5.5 s, with about eight
such spans of 4 s or more across eleven chapters, each answerable in a line.
"""
from . import timeline as tl

EMPTY_DRAWN = 0.01      # share of tiles drawn under which the frame reads as empty; one film: 0% at the empty screen, 2.1% at its accepted fix
EMPTY_MIN = 1.0         # seconds of speech over an empty frame before it is worth a look; one film: cross-fades reached 0.6 s, the empty screen 2.0 s
STALE_MIN = 4.0         # seconds unchanged with a new sentence inside; the plan's number, one film's accepted cut had about eight such spans up to 5.5 s
JOIN = 0.3              # seconds between two words that still count as one stretch of speech; a breath inside a sentence


def speech(t, clip):
    """[(start, end)] clip seconds in which the chapter's narration is speaking: its words, joined
    across short gaps, or each sentence's span when it has no word timings."""
    start = tl.clip(t, clip)["start"]
    spans = []
    for s in t["tracks"].get("narration", []):
        if s.get("clip") != clip:
            continue
        words = s.get("words") or [{"start": s["start"], "end": s["end"]}]
        spans += [(w["start"] - start, w["end"] - start) for w in words]
    return join(sorted(spans))


def join(spans, gap=JOIN):
    out = []
    for a, b in spans:
        if out and a - out[-1][1] <= gap:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def sentences(t, clip):
    """[(id, start)] clip seconds at which each of the chapter's sentences begins."""
    start = tl.clip(t, clip)["start"]
    return [(s["id"], s["start"] - start) for s in t["tracks"].get("narration", []) if s.get("clip") == clip]


def overlap(a, b, spans):
    return sum(max(0.0, min(b, y) - max(a, x)) for x, y in spans)


def empty(clip, drawn, fps, spoken, minimum=EMPTY_MIN, level=EMPTY_DRAWN):
    """Rows for runs of frames whose drawn share is under `level` while speech covers at least
    `minimum` seconds of the run. `drawn` is one share per sample at `fps`."""
    rows, i = [], 0
    while i < len(drawn):
        if drawn[i] >= level:
            i += 1
            continue
        j = i
        while j + 1 < len(drawn) and drawn[j + 1] < level:
            j += 1
        a, b = i / fps, (j + 1) / fps
        said = overlap(a, b, spoken)
        if said >= minimum - 1e-6:
            rows.append({"check": "empty", "clip": clip, "t": round(a, 2), "end": round(b, 2), "ok": True,
                         "severity": "warning", "tier": "look",
                         "detail": f"the screen is nearly empty ({max(drawn[i:j + 1]):.1%} drawn at most) for {b - a:.1f} s "
                                   f"while {said:.1f} s of narration is spoken ({a:.1f}-{b:.1f} s): look whether the voice "
                                   "has a picture to go with it, or whether the dark is meant"})
        i = j + 1
    return rows


def stale(clip, spans, starts, spoken, minimum=STALE_MIN):
    """Rows for unchanged spans [(a, b)] in which a sentence starts. Each span is cut at the last word
    spoken inside it, so a still end card after the last sentence is not counted."""
    rows = []
    for a, b in spans:
        inside = [x for x in spoken if x[0] < b and x[1] > a]
        if not inside:
            continue
        end = min(b, max(y for _, y in inside))
        new = [(sid, s) for sid, s in starts if a < s < end]
        if not new or end - a < minimum - 1e-6:
            continue
        rows.append({"check": "stale", "clip": clip, "t": round(a, 2), "end": round(end, 2), "sentence": new[0][0], "ok": True,
                     "severity": "warning", "tier": "look",
                     "detail": f"the picture does not change for {end - a:.1f} s ({a:.1f}-{end:.1f} s) while "
                               + ", ".join(f"{sid} starts at {s:.1f} s" for sid, s in new)
                               + ": look whether the new sentence has something new to look at, or whether the hold is meant"})
    return rows


def drawn_of(movie, start=None, end=None):
    """The attention audit's drawn share of each sample of a video file (attention.read_frames)."""
    from . import attention
    return [attention.drawn_share(im) for im in attention.read_frames(movie, start, end)]


def _rests(t, clip):
    c = tl.clip(t, clip)
    return [(s["pause"]["start"] - c["start"], s["pause"]["end"] - c["start"]) for s in t["tracks"].get("narration", [])
            if s.get("clip") == clip and s.get("pause") and (s["pause"].get("prediction") or s["pause"].get("breath"))]


def _clips(video, t, clips, fmt):
    from . import motion
    for c in t["tracks"]["scene"]:
        if clips is None or c["id"] in clips:
            yield c["id"], motion.rendered_clip(video, t, c["id"], fmt)


def skipped(name, cid):
    return {"check": name, "clip": cid, "ok": True, "skipped": True,
            "detail": "no rendered clip for these scenes: `studio cut` renders one"}


def check_empty(video, clips=None, fmt=None):
    from . import attention
    t = tl.load(video)
    rows = []
    for cid, f in _clips(video, t, clips, fmt):
        if f is None:
            rows.append(skipped("empty", cid))
            continue
        found = empty(cid, drawn_of(f), attention.FPS, speech(t, cid))
        rows += found or [{"check": "empty", "clip": cid, "ok": True, "detail": "no empty screen under narration"}]
    return rows


def check_stale(video, engine=None, clips=None, fmt=None):
    from . import motion
    t = tl.load(video)
    rows = []
    signals = motion.pacing_signal(video, engine, clips, stills=False)
    for cid, signal in signals.items():
        if signal is None:
            rows.append(skipped("stale", cid))
            continue
        c = tl.clip(t, cid)
        spans = motion.unchanged_spans(signal, c["end"] - c["start"], _rests(t, cid), limit=STALE_MIN)
        found = stale(cid, spans, sentences(t, cid), speech(t, cid))
        rows += found or [{"check": "stale", "clip": cid, "ok": True, "detail": "every new sentence has a changing picture"}]
    return rows
