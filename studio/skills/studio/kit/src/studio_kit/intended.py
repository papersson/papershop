"""`studio intended`: answer a check's "look here" with the reason it is meant.

A check row is a limit (a failure: an outside limit, a measured floor, or two declarations that
disagree), which stops work, or a look (a warning: a number standing in for judgement), which asks
the builder to look at one place. A look is either fixed or answered "intended" with a reason. The
answers live in files their owner may write: `data/<clip>/intended.json` for a chapter (its agent
owns `data/<clip>/`), `intended.json` at the video's root for video-wide checks (the main session).

    [{"check": "pacing", "clip": "s3", "from": 12.6, "to": 18.0, "sentence": "s3_04",
      "text": "<sha1 of the sentence's text>", "reason": "...", "by": "s3 builder", "at": "2026-12-02 10:14"}]

An answer covers a later look of the same check and clip when their time ranges overlap by at least
half of the shorter one (a point lies inside the other's range), and the sentence spoken there keeps
its id and its text: a changed sentence reopens the question, as the reason may no longer hold, while
edits elsewhere keep the answer. A covered row still prints, with the reason beside it. An answer
that matches no row of a check that ran is listed once as an answer without a finding.
"""
import hashlib
import json
import time as clock
from pathlib import Path

from . import timeline as tl

COVER = 0.5      # share of the shorter range two ranges must share; half, so a range that moved a little still matches


def file_for(video, clip=None):
    return Path(video) / "data" / clip / "intended.json" if clip else Path(video) / "intended.json"


def load(video):
    """Every answer: the video's own, then each chapter's."""
    files = [file_for(video)] + sorted((Path(video) / "data").glob("*/intended.json"))
    out = []
    for f in files:
        if f.exists():
            try:
                entries = json.loads(f.read_text())
            except json.JSONDecodeError as e:
                raise SystemExit(f"{f} is not valid JSON: {e}")
            out += [{**e, "file": str(f)} for e in entries]
    return out


def digest(text):
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def sentence_at(t, clip, at):
    """(id, text hash) of the sentence spoken at clip time `at`, or the last one before it, or (None, None)."""
    try:
        start = tl.clip(t, clip)["start"]
    except (StopIteration, KeyError, TypeError):
        return None, None
    before = [s for s in t["tracks"].get("narration", []) if s.get("clip") == clip and s["start"] <= start + at + 1e-6]
    if not before:
        return None, None
    s = max(before, key=lambda s: s["start"])
    return s["id"], digest(s.get("text", ""))


def about(t, row):
    """(id, text hash) of the sentence a row is about: the one it names (a new sentence over a still
    picture), else the one spoken at its start."""
    if not t:
        return None, None
    if row.get("sentence"):
        s = next((s for s in t["tracks"].get("narration", []) if s["id"] == row["sentence"]), None)
        return (s["id"], digest(s.get("text", ""))) if s else (None, None)
    return sentence_at(t, row.get("clip"), span(row)[0]) if span(row)[0] is not None else (None, None)


def span(row):
    a = row.get("t", row.get("from"))
    b = row.get("end", row.get("to", a))
    return (None, None) if a is None else (a, b if b is not None else a)


def overlaps(a, b):
    (a0, a1), (b0, b1) = a, b
    if a0 is None or b0 is None:
        return a0 is None and b0 is None
    shared = min(a1, b1) - max(a0, b0)
    if shared < -1e-6:
        return False
    return shared + 1e-6 >= COVER * min(a1 - a0, b1 - b0)


def _timeline(video):
    try:
        return tl.load(video)
    except (FileNotFoundError, SystemExit, json.JSONDecodeError):
        return None


def apply(video, rows):
    """Rows with each covered look marked `intended: reason`, plus one note per answer that no row of a
    check that ran matches."""
    from .check import tier
    answers = load(video)
    if not answers:
        return rows
    t = _timeline(video)
    chapters = {c["id"] for c in t["tracks"]["scene"]} if t else set()
    same = lambda a, r: a.get("clip") == r.get("clip") or (a.get("clip") is None and r.get("clip") not in chapters)  # noqa: E731
    used = set()
    for r in rows:
        if tier(r) != "look":
            continue
        here = about(t, r)
        for i, a in enumerate(answers):
            if a["check"] == r["check"] and same(a, r) and overlaps(span(r), span(a)) \
                    and (a.get("sentence"), a.get("text")) == here:
                r["intended"] = a["reason"]
                used.add(i)
                break
    spare = [{"check": a["check"], "clip": a.get("clip"), **({"t": a["from"]} if a.get("from") is not None else {}),
              "ok": True, "tier": "note", "detail": f"answer without a finding: {a['reason']}"}
             for i, a in enumerate(answers) if i not in used and any(a["check"] == r["check"] and same(a, r) for r in rows)]
    return rows + spare


def open_looks(rows):
    """The looks neither fixed nor answered."""
    from .check import tier
    return [r for r in rows if tier(r) == "look" and not r.get("intended")]


def add(video, check, reason, clip=None, at=None, to=None, by="", rows=None):
    """Write one answer. `rows` are the latest check rows of this chapter, when there are some: an answer
    to a limit is refused, since a limit is fixed, never answered."""
    from . import check as checks
    if check not in checks.REGISTRY:
        raise SystemExit(f"no check {check!r}; the checks are {', '.join(checks.REGISTRY)}")
    if not reason.strip():
        raise SystemExit("an answer needs its reason")
    here = (at, to if to is not None else at)
    for r in rows or []:
        if r["check"] == check and r.get("clip") == clip and checks.tier(r) == "limit" and overlaps(span(r), here):
            raise SystemExit(f"{check} at {r.get('t')} is a limit, which stops work: fix it rather than answer it "
                             f"({r.get('detail', '')})")
    t = _timeline(video)
    row = next((r for r in rows or [] if r["check"] == check and r.get("clip") == clip and checks.tier(r) == "look"
                and overlaps(span(r), here)), {"clip": clip, "t": at})
    sid, text = about(t, row) if clip and at is not None else (None, None)
    entry = {"check": check, "clip": clip, "from": at, "to": to if to is not None else at, "sentence": sid,
             "text": text, "reason": reason.strip(), "by": by, "at": clock.strftime("%Y-%m-%d %H:%M")}
    f = file_for(video, clip)
    entries = json.loads(f.read_text()) if f.exists() else []
    entries.append(entry)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(entries, indent=1) + "\n")
    return entry


def brief(video, clip):
    """The builder's answers for a chapter as lines for a review brief, or ""."""
    mine = [a for a in load(video) if a.get("clip") in (clip, None)]
    if not mine:
        return ""
    lines = [f"- {a['check']} at {a.get('from')}" + (f"-{a['to']}" if a.get("to") not in (None, a.get("from")) else "")
             + f" s ({a.get('sentence') or 'no sentence'}): {a['reason']}" for a in mine]
    return ("\n\nThe builder answered these checks as intended, with a reason. Judge the moment yourself; "
            "an answer is not a verdict:\n" + "\n".join(lines) + "\n")


def main(args):
    rows = None
    if args.chapter:
        f = Path(args.video) / ".cache" / "chapters" / args.chapter / "check.json"
        rows = json.loads(f.read_text()) if f.exists() else None
    e = add(args.video, args.check, args.reason, args.chapter, args.at, args.to, args.by or "", rows)
    print(f"answered {e['check']} at {e['from']} s in {e['clip'] or 'the video'}"
          + (f" ({e['sentence']})" if e["sentence"] else "") + f": {e['reason']}\n{file_for(args.video, args.chapter)}")
    return 0
