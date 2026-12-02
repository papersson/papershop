"""The verifier's command line; `run` is its entry. See README.md for the subcommands, INTERFACE.md for
what a film maker must do. Exit 0 means everything passed; 1 means something did not; 2 means the
verifier refused to run."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import harness

MARK = {True: "pass", False: "FAIL", None: "no verdict"}


def table(results: list[dict]) -> None:
    groups: dict[str, list[dict]] = {}
    for r in results:
        groups.setdefault(r["standard"], []).append(r)
    for standard, rs in groups.items():
        print(f"{standard}")
        for r in rs:
            print(f"  {MARK[r['passed']]:<10}  {r['check']}")
            if r["passed"] is not True:  # no verdict is not a pass
                print(f"  {'':<10}  {r['detail']}")


def seconds(t) -> str:
    return "-" if t is None else f"{t:.1f} s"


def target_for(minutes: float) -> float:
    return 60 if minutes <= 1 else 120


def holds(rec: dict) -> bool:
    found = harness.results(rec)
    return not rec["failure"] and bool(found) and all(r["passed"] is True for r in found)


def report(rec: dict, target: float | None) -> int:
    """Pass only when the film arrived under its target, every check passed and the judges ran and passed."""
    print(f"run           {rec['run']}")
    slow = target is not None and (rec["time_to_film"] is None or rec["time_to_film"] >= target)
    under = "" if target is None else f"  under {target:g} s: {'NO' if slow else 'yes'}"
    print(f"time to film  {seconds(rec['time_to_film'])}{under}   load {rec.get('load_start', '-')} -> {rec.get('load_stop', '-')}")
    print(f"time to first {seconds(rec['time_to_first'])}")
    if rec.get("replaced_after_delivery") is not None:
        print(f"replaced after delivery: {'yes' if rec['replaced_after_delivery'] else 'no'} (reported, not judged)")
    found = harness.results(rec)
    table(found)
    bad = sum(r["passed"] is not True for r in found)
    if rec["failure"]:
        print(f"verdict: FAIL, {rec['failure']}")
    elif bad or slow or not found:
        print(f"verdict: FAIL, {len(found) - bad} of {len(found)} results passed" + (", over the time target" if slow else ""))
    elif not rec.get("judged"):
        print("verdict: checks pass; judges not run: not a claim")
        return 0
    else:
        print(f"verdict: pass, {len(found)} of {len(found)} results passed")
        return 0
    return 1


def cmd_check(a) -> int:
    topic = harness.read_topic(a.topic, a.minutes)
    folder = a.dir.resolve()
    rec = {"run": str(folder), "copy": ".", "topic": topic, "time_to_film": None, "time_to_first": None, "failure": None}
    if not (folder / "film.json").is_file() or not (folder / "film.mp4").is_file():
        rec["failure"] = f"{folder} needs film.mp4 and film.json"
    elif err := harness.decode_error(folder / "film.mp4"):
        rec["failure"] = f"film.mp4 does not decode cleanly: {err}"
    else:
        try:  # the same snapshot rules as a timed run, against the folder itself
            rec["hashes"] = {k: harness.sha256(v) for k, v in harness.snapshot(folder / "film.mp4", folder).items()}
        except (OSError, ValueError) as e:
            rec["failure"] = str(e)
        harness.assess(rec, True, not a.no_judges)
    return report(rec, None)


def cmd_compare(a) -> int:
    found = harness.as_dicts(harness.compare(harness.load_run(a.run_a.resolve()), harness.load_run(a.run_b.resolve()),
                                             not a.no_judges))
    table(found)
    bad = sum(r["passed"] is not True for r in found)
    print(f"verdict: {'pictures not shared' if found and not bad else 'FAIL, pictures shared or undecided'}"
          + ("; judges not run" if a.no_judges else ""))
    return 0 if found and not bad else 1


def cmd_prefer(a) -> int:
    import judges
    print(json.dumps(judges.prefer(a.a.resolve(), a.b.resolve(), a.request, a.seed,
                                    audience=a.audience), indent=2, default=str))
    return 0


def cmd_claim(a) -> int:
    out = harness.claim(a.topics, a.cmd, harness.RUNS)
    runs, ok = out["runs"], True
    times = {}
    for minutes in (1, 5):
        target = target_for(minutes)
        print(f"{minutes}-minute films (target under {target} s)")
        for rec in (r for r in runs if r["topic"]["minutes"] == minutes):
            t = rec["time_to_film"]
            fast = t is not None and t < target
            ok &= fast
            times.setdefault(minutes, []).append(t if t is not None else float("inf"))
            print(f"  {rec['topic']['name']:<20} {seconds(t):>8}  under {target} s: {'yes' if fast else 'NO'}"
                  f"   load {rec['load_start']} -> {rec.get('load_stop', '-')}")
    gap = max(times[5]) - min(times[1])
    ok &= gap <= 30
    print(f"slowest 5-minute minus fastest 1-minute: {gap:.1f} s  at most 30 s: {'yes' if gap <= 30 else 'NO'}")
    failed = [f"{r['topic']['name']}: {r['failure'] or ', '.join(x['check'] for x in harness.results(r) if x['passed'] is not True)}"
              for r in runs if not holds(r)]
    ok &= not failed
    print("standards: passed on every run" if not failed else "standards: FAILED\n  " + "\n  ".join(failed))
    shared = [f"{p['a']} / {p['b']}: {x['check']} ({x['detail']})" for p in out["pairs"] for x in p["results"] if x["passed"] is not True]
    whole = len(out["pairs"]) == 15 and all(p["results"] for p in out["pairs"])
    ok &= not shared and whole
    print("pictures: not shared" if not shared and whole else
          "pictures: SHARED OR UNCOMPARED\n  " + "\n  ".join(shared or [f"only {len(out['pairs'])} of 15 pairs compared"]))
    print(f"record: {Path(runs[0]['run']).parent / 'claim.json'}")
    print(f"claim: {'holds' if ok else 'DOES NOT HOLD'}")
    return 0 if ok else 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="run", description="The frozen verifier for visually-explain's film maker.")
    sub = p.add_subparsers(dest="command", required=True)
    t = sub.add_parser("time", help="one timed run plus checks")
    t.add_argument("topic", type=Path)
    t.add_argument("--minutes", type=float, default=1)
    t.add_argument("--cmd", default=harness.DEFAULT_CMD)
    t.add_argument("--no-judges", action="store_true")
    t.add_argument("--runs", type=Path)
    c = sub.add_parser("check", help="the checks on an existing film folder, no clock")
    c.add_argument("dir", type=Path)
    c.add_argument("--topic", type=Path, required=True)
    c.add_argument("--minutes", type=float, default=1)
    c.add_argument("--no-judges", action="store_true")
    m = sub.add_parser("compare", help="do two runs share pictures?")
    m.add_argument("run_a", type=Path)
    m.add_argument("run_b", type=Path)
    m.add_argument("--no-judges", action="store_true")
    r = sub.add_parser("redo", help="time remaking one chapter of a run")
    r.add_argument("run", type=Path)
    r.add_argument("--chapter", type=int, required=True)
    r.add_argument("--note")
    r.add_argument("--cmd", default=harness.DEFAULT_CMD)
    j = sub.add_parser("rejudge", help="run the panel again on a run's verified copy")
    j.add_argument("run", type=Path)
    f = sub.add_parser("prefer", help="the panel's blind preference between two films")
    f.add_argument("a", type=Path)
    f.add_argument("b", type=Path)
    f.add_argument("--request", required=True)
    f.add_argument("--seed", type=int, default=0)
    f.add_argument("--audience", help="who the films are for, as a topic's audience says it")
    k = sub.add_parser("claim", help="six fresh topics, timed and judged: the claim")
    k.add_argument("--topics", type=Path, required=True)
    k.add_argument("--cmd", default=harness.DEFAULT_CMD)
    a = p.parse_args(argv)
    try:
        if a.command == "time":
            topic = harness.read_topic(a.topic, a.minutes)
            return report(harness.time_run(topic, a.cmd, a.runs or harness.RUNS, not a.no_judges), target_for(a.minutes))
        if a.command == "redo":
            return report(harness.redo_run(a.run.resolve(), a.chapter, a.note, a.cmd), 60)
        if a.command == "rejudge":
            rec = harness.rejudge(a.run.resolve())
            return report(rec, target_for(rec["topic"]["minutes"]))
        return {"check": cmd_check, "compare": cmd_compare, "prefer": cmd_prefer, "claim": cmd_claim}[a.command](a)
    except harness.Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
