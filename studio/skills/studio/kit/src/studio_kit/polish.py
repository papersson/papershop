"""Tools for a long polish (references/polish.md): small, deterministic and general.

  studio frame-diff VIDEO OLD.mp4 NEW.mp4 [--every 0.5]
        the time ranges where two renders of the same stretch differ: both decoded grey at motion's
        PACING_SIZE every --every seconds, a sample differing when more than DIFF_SHARE of its pixels
        change by more than motion.CHANGED. A single-element fix should differ only where it meant to.
  studio findings VIDEO --shared DIR
        findings two reviewers share: from different files in DIR (the findings JSON reviewers write,
        with optional "dimension", "severity" and "seen_at_speed" per finding), within SHARED_WITHIN
        seconds of each other and on the same dimension (or kind, when neither names one)
  studio polish VIDEO --status
        research/polish.json's budget, in hours and agent runs, against what has been used (hours
        since it started; agent runs from the chapter agents' start events the hooks record), each
        round's scores and the chapters restored after losing a blind comparison
"""
import json
import time
from pathlib import Path

from . import events

DIFF_SHARE = 0.001      # share of a sample's pixels that must change for it to differ; about 20 of 192 by 108, above encoder noise between identical renders
SHARED_WITHIN = 1.5     # seconds two reviewers' findings may lie apart and still be one finding; the span of a short sentence's start
EVERY = 0.5             # seconds between compared samples by default; a frame diff every half second, as one film's polish ran it


def frame_diff(old, new, every=EVERY):
    """[(start, end)] seconds where the two files' pictures differ, and the number of samples compared."""
    from . import motion
    w, h = motion.PACING_SIZE
    fps = f"fps={1 / every:g},"
    a = motion._gray(["-i", str(old)], h, fps)
    b = motion._gray(["-i", str(new)], h, fps)
    ranges, n = [], min(len(a), len(b))
    for i in range(max(len(a), len(b))):
        if i < n:
            changed = sum(1 for x, y in zip(a[i], b[i]) if abs(x - y) > motion.CHANGED) / (w * h)
            differs = changed > DIFF_SHARE
        else:
            differs = True                  # one file runs longer than the other
        if differs:
            t = round(i * every, 3)
            if ranges and abs(ranges[-1][1] - t) < 1e-6:
                ranges[-1][1] = round(t + every, 3)
            else:
                ranges.append([t, round(t + every, 3)])
    return [tuple(r) for r in ranges], max(len(a), len(b))


def findings(folder):
    """[(reviewer, finding)] from every findings file in a folder."""
    out = []
    for f in sorted(Path(folder).glob("*.json")):
        try:
            data = json.loads(f.read_text())
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and isinstance(data.get("findings"), list):
            out += [(f.stem, x) for x in data["findings"] if isinstance(x, dict) and isinstance(x.get("t"), (int, float))]
    return out


def shared(folder, within=SHARED_WITHIN):
    """Groups of findings from at least two reviewers on the same moment and dimension."""
    found = sorted(findings(folder), key=lambda r: r[1]["t"])
    used, groups = set(), []
    for i, (who, f) in enumerate(found):
        if i in used:
            continue
        what = f.get("dimension") or f.get("kind", "picture")
        group = [(who, f)]
        for j in range(i + 1, len(found)):
            other, g = found[j]
            if g["t"] - f["t"] > within:
                break
            if j not in used and other not in {w for w, _ in group} and (g.get("dimension") or g.get("kind", "picture")) == what:
                group.append((other, g))
                used.add(j)
        if len(group) > 1:
            used.add(i)
            groups.append({"t": f["t"], "dimension": what, "reviewers": [w for w, _ in group], "notes": [g["note"] for _, g in group]})
    return groups


def plan(video):
    f = Path(video) / "research" / "polish.json"
    if not f.exists():
        raise SystemExit(f"no {f}: write the budget first, {{\"budget\": {{\"hours\": 20, \"agent_runs\": 200}}, \"started\": \"<unix time>\"}} (polish.md)")
    return json.loads(f.read_text())


def status(video, now=None):
    p = plan(video)
    now = time.time() if now is None else now
    started = float(p.get("started") or now)
    runs = {(e.get("lane"), e.get("agent") or e.get("id")) for e in events.read(video)
            if e.get("kind") == "agent.started" and e.get("ts", 0) >= started}
    budget = p.get("budget", {})
    hours = (now - started) / 3600
    lines = [f"hours: {hours:.1f}" + (f" of {budget['hours']}" if "hours" in budget else ""),
             f"agent runs: {len(runs)}" + (f" of {budget['agent_runs']}" if "agent_runs" in budget else "")
             + " (chapter agents the hooks recorded; record others with `studio event VIDEO agent.started`)"]
    for r in p.get("rounds", []):
        scores = ", ".join(f"{k} {v}" for k, v in (r.get("scores") or {}).items())
        lines.append(f"round {r.get('round', '?')}: " + (scores or "no scores")
                     + (f"; restored {', '.join(r['restored'])}" if r.get("restored") else ""))
    rounds = [r.get("scores") for r in p.get("rounds", []) if r.get("scores")]
    if len(rounds) >= 3 and rounds[-1] == rounds[-2] == rounds[-3]:
        lines.append("the scores have not moved for three rounds: change the question rather than run another round (polish.md)")
    return lines


def main_diff(args):
    ranges, n = frame_diff(args.old, args.new, args.every)
    print(json.dumps({"samples": n, "every": args.every, "differ": ranges}))
    for a, b in ranges:
        print(f"differs {a:.1f}-{b:.1f} s")
    if not ranges:
        print(f"no difference in {n} samples")
    return 0


def main_findings(args):
    groups = shared(args.shared)
    for g in groups:
        print(f"{g['t']:.1f} s, {g['dimension']}: " + "; ".join(f"{w}: {n}" for w, n in zip(g["reviewers"], g["notes"])))
    print(f"{len(groups)} finding(s) shared by two or more reviewers")
    return 0


def main_status(args):
    print("\n".join(status(args.video)))
    return 0
