"""Stage timing measures the wait the user experiences without controlling the work."""
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from .workspace import locked


def log_path(video):
    return Path(video) / "research" / "timing.jsonl"


def read(video):
    f = log_path(video)
    if not f.exists():
        return []
    return [json.loads(line) for line in f.read_text().splitlines() if line.strip()]


def fmt(seconds):
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}m{s:02d}s" if m < 60 else f"{m // 60}h{m % 60:02d}m"


def durations(marks, now=None):
    """[(stage, seconds)] for each mark, the last one running until `now`."""
    now = now if now is not None else time.time()
    out = []
    for a, b in zip(marks, marks[1:] + [{"t": now}]):
        out.append((a["stage"], max(0, b["t"] - a["t"]) if a["stage"] != "finished" else 0))
    return out


def report(video, now=None):
    marks = read(video)
    if not marks:
        return ["no stages marked yet (studio stage VIDEO NAME)"]
    rows = durations(marks, now)
    total = sum(s for _, s in rows)
    width = max(len(n) for n, _ in rows)
    out = [f"{n:<{width}}  {fmt(s):>7}  {100 * s / max(total, 1):4.0f}%" for n, s in rows]
    active = sum(s for n, s in rows if n not in ("waiting", "finished"))
    return out + [f"{'total':<{width}}  {fmt(total):>7}", f"active {fmt(active)} · waiting {fmt(total - active)}"]


SLOW = 1.5     # times the median seconds a frame of the earlier cuts at the same quality from which a cut is flagged slow; a look, compared with this video's own cuts, never a fixed number


def renders(video):
    """Lines: each rendered cut's frames, browser seconds a frame, workers and wall time, with a cut
    flagged slow against the median of the earlier cuts of this video at the same quality."""
    import statistics
    from . import cuts
    rows = []
    for n, rec in sorted(cuts.records(video).items()):
        done = [c for c in rec.get("clips", []) if c.get("rendered") and c.get("frames")]
        frames = sum(c["frames"] for c in done)
        if not frames:
            continue
        per = sum(c.get("seconds", 0) for c in done) / frames
        rows.append((n, rec.get("quality", "?"), frames, per, rec.get("workers"), (rec.get("seconds") or {}).get("render")))
    if not rows:
        return []
    out = ["", f"{'cut':>4} {'quality':>7} {'frames':>7} {'s/frame':>8} {'workers':>7} {'wall':>8}"]
    for i, (n, q, frames, per, workers, wall) in enumerate(rows):
        earlier = [r[3] for r in rows[:i] if r[1] == q]
        slow = earlier and per > SLOW * statistics.median(earlier)
        out.append(f"{n:>4} {q:>7} {frames:>7} {per:>8.3f} {workers if workers is not None else '-':>7} "
                   f"{fmt(wall) if wall is not None else '-':>8}"
                   + (f"  slow: {per / statistics.median(earlier):.1f} times the earlier {q} cuts; look at what changed" if slow else ""))
    return out


def films():
    """Lines: the published films in STUDIO_HOME/films.jsonl, with the findings in their first cut."""
    from . import patterns
    past = patterns.history()
    if not past:
        return []
    return ["", "films (STUDIO_HOME/films.jsonl): first-cut findings across films"] + [
        f"  {f['published'][:10]} {f['film']} ({f['kind']}, {f['minutes']} min): "
        + (f"{f['first_cut_findings']} in cut {f['first_cut']}" if f.get("first_cut") is not None else "no review")
        + f", {f['rounds']} round(s), {f.get('intended', 0)} answered looks" for f in past]


def mark(video, name, now=None):
    """Append the start of a stage and report the preceding stage's elapsed time."""
    now = time.time() if now is None else now
    with locked(video):
        marks = read(video)
        entry = {"stage": name, "t": now, "at": datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="seconds")}
        f = log_path(video)
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a") as out:
            out.write(json.dumps(entry) + "\n")
    lines = [f"{marks[-1]['stage']}: {fmt(now - marks[-1]['t'])}"] if marks else []
    from . import events
    events.emit(video, 'stage', name, ts=now, source='research/timing.jsonl')
    return lines + [f"now: {name}"]


def main(args):
    print("\n".join(report(args.video) + renders(args.video) + films() if args.report or not args.name else mark(args.video, args.name)))
    return 0
