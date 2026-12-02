"""A judge has to pass the user's own picks before it may decide (DESIGN.md, "Judging against the user's picks").

Nothing here calls a model. These commands make blind material for whatever fresh judge the polisher has, and
score its answers: against the user's picks (`blind`, `score`, which writes the licence), or on one change
(`pair`, `verdict`); `add` puts the user's own verdict on a pair into their picks.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import random
import re
import shutil
import sys
import tempfile
from pathlib import Path

KINDS = ("eye", "sync", "voice", "breath", "picture", "real", "clean", "look")  # the scorecard's dimensions
CHOICES = ("a", "b", "same", "none")
OTHER = {"a": "b", "b": "a", "old": "new", "new": "old"}
COIN = 0.25  # a coin picks the user's side in one order half the time, in both a quarter
# The licence's three numbers. Measured against this user, model judges sided with him in both orders on about two
# pairs in three (29, 28 and 26 of 42) and were steadily wrong on the rest; such a judge must earn nothing.
LEAST = 12  # decided picks of a kind before a judge may be licensed for it: at 12 it needs 11, which a judge right
            # two times in three reaches by luck 5 % of the time (at 10 needing 9, 10 %)
AGREE = 0.85  # share of them it must decide the user's way in both orders: one miss in 12 or 2 in 14, well past 2/3
AGAINST = 0.05  # largest share it may decide against the user in both orders: a sure wrong pick overturns the user's
                # taste unseen, where a split one goes back to them; under 20 picks of a kind this means none


class Refused(Exception):
    pass


def sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    tmp.replace(path)


def load_picks(where, missing_ok: bool = False) -> tuple[Path, list, list[dict]]:
    """(picks.json, the list as written, each pick with its defaults). PICKS is the file or the folder holding it."""
    f = Path(where) / "picks.json" if Path(where).is_dir() else Path(where)
    try:
        raw = json.loads(f.read_text())
    except FileNotFoundError:
        if missing_ok and f.parent.is_dir():
            return f, [], []
        raise Refused(f"{f} is missing") from None
    except ValueError as e:
        raise Refused(f"{f} is not JSON: {e}") from None
    if not isinstance(raw, list):
        raise Refused(f"{f} must be a list of picks")
    picks, seen = [], set()
    for i, p in enumerate(raw, 1):
        if not isinstance(p, dict) or not {"id", "a", "b", "choice"} <= set(p):
            raise Refused(f"{f} pick {i}: needs id, a, b and choice")
        p = {"about": "", "round": 1, "sure": True, "note": "", **p}
        if p["choice"] not in CHOICES:
            raise Refused(f"{f} pick {p['id']}: choice {p['choice']!r} is not a, b, same or none")
        if p["about"] not in KINDS + ("",):
            raise Refused(f"{f} pick {p['id']}: about {p['about']!r} is not one of {', '.join(KINDS)}")
        if p["id"] in seen:
            raise Refused(f"{f}: two picks are called {p['id']}")
        seen.add(p["id"])
        picks.append(p)
    return f, raw, picks


def fresh(out: Path) -> None:
    if (out / "key.json").exists():
        raise Refused(f"{out} already holds a blind set (key.json); give a new --out, so no old answer meets a new key")


def write_sets(out: Path, pairs: list[tuple[str, Path, Path]]) -> None:
    """Each (NN, first, second) into set1 as it is and into set2 swapped; the files say only their number and place."""
    for s in ("set1", "set2"):
        (out / s).mkdir(parents=True, exist_ok=True)
    for nn, first, second in pairs:
        for s, (one, two) in (("set1", (first, second)), ("set2", (second, first))):
            shutil.copyfile(one, out / s / f"{nn}-first{one.suffix.lower()}")
            shutil.copyfile(two, out / s / f"{nn}-second{two.suffix.lower()}")


def blind(picks, out: Path, round_: int | None = None, seed: int = 1) -> None:
    f, _, ps = load_picks(picks)
    if round_ is not None:
        ps = [p for p in ps if p["round"] == round_]
    if not ps:
        raise Refused(f"{f} has no picks" + (f" in round {round_}" if round_ is not None else ""))
    for p in ps:
        for side in "ab":
            if not (f.parent / p[side]).is_file():
                raise Refused(f"{f} pick {p['id']}: {f.parent / p[side]} is missing")
    fresh(out)
    rng = random.Random(seed)
    order = sorted(ps, key=lambda p: p["id"])
    rng.shuffle(order)
    firsts = (["a", "b"] * len(order))[:len(order)]  # a coin that comes down a as often as b: no side favoured by place
    rng.shuffle(firsts)
    width = max(2, len(str(len(order))))
    key = {"kind": "blind", "picks": str(f.resolve()), "picks_sha256": sha(f), "round": round_, "seed": seed, "pairs": {}}
    sets = []
    for k, (p, first) in enumerate(zip(order, firsts), 1):
        nn = f"{k:0{width}d}"
        sets.append((nn, f.parent / p[first], f.parent / p[OTHER[first]]))
        key["pairs"][nn] = {"id": p["id"], "set1_first": first}
    write_sets(out, sets)
    write_json(out / "key.json", key)
    print(f"blind {len(order)} pairs in {out / 'set1'} and {out / 'set2'} (the same, first and second swapped); "
          f"key {out / 'key.json'}")


def read_key(out: Path, kind: str) -> dict:
    try:
        key = json.loads((out / "key.json").read_text())
    except (OSError, ValueError):
        raise Refused(f"{out / 'key.json'} is missing or not JSON: make the set with `film judge "
                      f"{'blind' if kind == 'blind' else 'pair'}`") from None
    if key.get("kind") != kind:
        raise Refused(f"{out} was made by `film judge {key.get('kind')}`, not `film judge {kind}`")
    return key


def sides(out: Path, name: str, key: dict) -> tuple[dict, list[str]]:
    """For each NN, the side the judge picked in set1 and in set2 (None where it did not answer), and what is missing."""
    got, missing = {}, []
    for s in ("set1", "set2"):
        f = out / s / f"{name}.json"
        try:
            data = json.loads(f.read_text())
            got[s] = {nn: a.get("pick") if isinstance(a, dict) else a for nn, a in data.items()}
        except FileNotFoundError:
            got[s] = None
            missing.append(f"{s}/{name}.json is missing")
        except (ValueError, AttributeError) as e:
            got[s] = None
            missing.append(f"{s}/{name}.json is not an object of answers ({e})")
    rows = {}
    for nn, entry in key["pairs"].items():
        row = []
        for s, first in (("set1", entry["set1_first"]), ("set2", OTHER[entry["set1_first"]])):
            a = got[s].get(nn) if got[s] is not None else None
            a = a.strip().lower() if isinstance(a, str) else a
            row.append(first if a == "first" else OTHER[first] if a == "second" else None)
            if got[s] is not None and row[-1] is None:
                what = "no answer" if nn not in got[s] else f"{got[s][nn]!r} is not first or second"
                missing.append(f"{nn}{' (' + entry['id'] + ')' if 'id' in entry else ''} {s}: {what}")
        rows[nn] = tuple(row)
    return rows, missing


def tally(rows: list[tuple[str, str | None, str | None]]) -> dict:
    """rows of (the user's choice, the judge's side in set1, in set2), decided picks only."""
    return {"decided": len(rows), "set1": sum(c == x for c, x, _ in rows), "set2": sum(c == y for c, _, y in rows),
            "both": sum(c == x == y for c, x, y in rows),
            "against": sum(x is not None and OTHER[c] == x == y for c, x, y in rows),
            "same picture": sum(x is not None and x == y for _, x, y in rows)}


def licensed(t: dict) -> tuple[bool, str]:
    n = t["decided"]
    if n < LEAST:
        return False, f"not enough picks yet ({n} of {LEAST})"
    if t["both"] < AGREE * n:
        return False, f"the user's side in both orders on {share(t['both'], n)}, below {AGREE:.0%}"
    if t["against"] > AGAINST * n:
        return False, f"against the user in both orders on {share(t['against'], n)}, above {AGAINST:.0%}"
    return True, "may decide"


def share(k: int, n: int) -> str:
    return f"{k}/{n} {round(100 * k / n)}%" if n else f"{k}/0 -"


def score(picks, out: Path, name: str) -> None:
    f, _, ps = load_picks(picks)
    by_id = {p["id"]: p for p in ps}
    key = read_key(out, "blind")
    gone = [e["id"] for e in key["pairs"].values() if e["id"] not in by_id]
    if gone:
        raise Refused(f"{f} no longer has {', '.join(gone)}, which this blind set holds")
    rows, missing = sides(out, name, key)
    decided, apart = [], {"same": [], "none": []}
    for nn, (x, y) in rows.items():
        p = by_id[key["pairs"][nn]["id"]]
        (decided if p["choice"] in "ab" else apart[p["choice"]]).append((p, x, y))
    row = lambda group: [(p["choice"], x, y) for p, x, y in group]
    t = tally(row(decided))
    n = t["decided"]
    print(f"judge {name}: {n} pairs the user decided, of {len(rows)} in {out}")
    print(f"  user's side in set1          {share(t['set1'], n)}")
    print(f"  user's side in set2          {share(t['set2'], n)}")
    print(f"  user's side in both orders   {share(t['both'], n)}   (the strict measure; a coin: {COIN:.0%})")
    print(f"  against the user in both     {share(t['against'], n)}")
    print(f"  same picture in both orders  {share(t['same picture'], n)}   (the rest went by place, or are missing)")
    for c, group in apart.items():
        if group:
            print(f"  left out, the user said {c}: {len(group)}; the judge picked one picture in both orders on "
                  f"{sum(x is not None and x == y for _, x, y in group)}")
    print(f"  missing or unreadable: {len(missing)}" + "".join(f"\n    {m}" for m in missing))
    print(f"  strict measure by kind, and the licence (at least {LEAST} decided picks, the user's side in both orders "
          f"on at least {AGREE:.0%}, against in both on at most {AGAINST:.0%}):")
    kinds = {}
    for kind in KINDS + ("",):
        k = tally(row([d for d in decided if d[0]["about"] == kind]))
        if kind or k["decided"]:
            ok, why = licensed(k) if kind else (False, "no kind named: no licence")
            if kind:
                kinds[kind] = {**k, "licence": ok, "why": why}
            print(f"    {kind or '(none)':10} both {share(k['both'], k['decided']):12} against "
                  f"{share(k['against'], k['decided']):12} {why}")
    for label, groups in (("round", sorted({p["round"] for p, _, _ in decided})), ("sure", [True])):
        for g in groups:
            k = tally(row([d for d in decided if d[0][label] == g]))
            print(f"  {label + ' ' + str(g) if label == 'round' else 'sure picks only':16} both {share(k['both'], k['decided'])}")
    write_json(out / f"{name}.licence.json", {
        "judge": name, "picks": str(f.resolve()), "picks_sha256": sha(f),
        "answers_sha256": {s: sha(out / s / f"{name}.json") for s in ("set1", "set2")},
        "rules": {"least": LEAST, "agree": AGREE, "against": AGAINST}, "missing": missing, "overall": t, "kinds": kinds})
    print(f"licence {out / f'{name}.licence.json'}: "
          f"{', '.join(k for k, v in kinds.items() if v['licence']) or 'no kind'} may be decided by {name}")


def pair(old: Path, new: Path, sentence: int | None, at: float | None, out: Path) -> None:
    from . import make  # the still is make's own (film still); imported here, as make imports this module
    fresh(out)
    with tempfile.TemporaryDirectory() as t:
        shots = {}
        for side, root in (("old", old), ("new", new)):
            with contextlib.redirect_stdout(io.StringIO()):
                make.still(root, sentence, at, Path(t) / f"{side}.png")
            shots[side] = (Path(t) / f"{side}.png").read_bytes()
        if shots["old"] == shots["new"]:
            raise Refused(f"the two stills are identical: nothing to judge ({old}, {new}, "
                          f"{f'sentence {sentence}' if at is None else f'{at} s'})")
        first = "old" if hashlib.sha256(shots["old"] + shots["new"]).digest()[0] % 2 == 0 else "new"
        write_sets(out, [("01", Path(t) / f"{first}.png", Path(t) / f"{OTHER[first]}.png")])
    write_json(out / "key.json", {"kind": "pair", "old": str(old.resolve()), "new": str(new.resolve()),
                                  "sentence": sentence, "at": at, "pairs": {"01": {"set1_first": first}}})
    print(f"pair {out / 'set1'} and {out / 'set2'}; key {out / 'key.json'}")


VERDICTS = {"new": 0, "old": 1, "undecided": 3, "ask the user": 4}  # 2: refused


def verdict(out: Path, name: str, licence: Path | None = None, about: str | None = None) -> int:
    key = read_key(out, "pair")
    if (licence is None) != (about is None):
        raise Refused("--licence and --about go together")
    rows, missing = sides(out, name, key)
    if missing:
        raise Refused("a verdict needs both orders: " + "; ".join(missing))
    x, y = rows["01"]
    said = x if x == y else "undecided"
    if licence is not None:
        try:
            lic = json.loads(Path(licence).read_text())
        except (OSError, ValueError):
            raise Refused(f"{licence} is missing or not JSON") from None
        if about not in KINDS:
            raise Refused(f"--about {about!r} is not one of {', '.join(KINDS)}")
        if lic.get("judge") != name:
            raise Refused(f"{licence} is {lic.get('judge')}'s licence, not {name}'s")
        kind = lic.get("kinds", {}).get(about, {})
        if not kind.get("licence"):
            print(f"{name} has no licence for {about}: {kind.get('why', 'not scored')}; it said {said}", file=sys.stderr)
            said = "ask the user"
    print(said)
    return VERDICTS[said]


def add(picks, out: Path, choice: str, about: str, unsure: bool, note: str, new_round: bool) -> None:
    f, raw, ps = load_picks(picks, missing_ok=True)
    key = read_key(out, "pair")
    first = key["pairs"]["01"]["set1_first"]
    shots = {first: out / "set1" / "01-first.png", OTHER[first]: out / "set1" / "01-second.png"}
    if not all(p.is_file() for p in shots.values()):
        raise Refused(f"{out / 'set1'} no longer holds the pair's two stills")
    if choice not in CHOICES or about not in KINDS:
        raise Refused(f"--choice is one of {', '.join(CHOICES)} and --about one of {', '.join(KINDS)}")
    old, new = shots["old"].read_bytes(), shots["new"].read_bytes()
    for p in ps:
        a, b = f.parent / p["a"], f.parent / p["b"]
        if a.is_file() and b.is_file() and a.read_bytes() == old and b.read_bytes() == new:
            raise Refused(f"{f} already has this pair as {p['id']}")
    n = max((int(m[1]) for p in ps if (m := re.fullmatch(r"p(\d+)", str(p["id"])))), default=0) + 1
    taken = {p["id"] for p in ps}
    while f"p{n:02d}" in taken or any((f.parent / f"p{n:02d}-{s}.png").exists() for s in "ab"):
        n += 1
    pid, last = f"p{n:02d}", max((p["round"] for p in ps), default=0)
    entry = {"id": pid, "a": f"{pid}-a.png", "b": f"{pid}-b.png", "choice": choice, "about": about,
             "round": last + 1 if new_round else max(last, 1), "sure": not unsure, "note": note}
    shutil.copyfile(shots["old"], f.parent / entry["a"])
    shutil.copyfile(shots["new"], f.parent / entry["b"])
    tmp = f.with_name(f.name + ".part")
    tmp.write_text(json.dumps(raw + [entry], indent=1, ensure_ascii=False) + "\n")
    tmp.replace(f)
    print(f"added {pid} to {f}: old as a, new as b, {choice}, {about}, round {entry['round']}")


def main(a) -> int:
    """`film judge …` as make.main parsed it: 0 done, 2 refused; a verdict's own codes (VERDICTS)."""
    try:
        if a.act == "blind":
            blind(a.picks, a.out, a.round, a.seed)
        elif a.act == "score":
            score(a.picks, a.dir, a.name)
        elif a.act == "pair":
            pair(a.old, a.new, a.sentence, a.at, a.out)
        elif a.act == "verdict":
            return verdict(a.dir, a.name, a.licence, a.about)
        else:
            add(a.picks, a.dir, a.choice, a.about, a.unsure, a.note, a.new_round)
    except Refused as r:
        print(f"film: {r}", file=sys.stderr)
        return 2
    except SystemExit as e:  # a refusal of film still, already in its own words
        print(e.code if isinstance(e.code, str) else "film: still refused", file=sys.stderr)
        return 2
    return 0
