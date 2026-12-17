"""A judge has to pass the user's own picks before it may decide (DESIGN.md, "Judging against the user's picks").

Nothing here calls a model. These commands make blind material for whatever fresh judge the polisher has, and
score its answers: against the user's picks (`blind`, `score`, which writes the licence), or on one change
(`pair`, `verdict`, which checks the licence again itself); `add` puts the user's own verdict into their picks.
They cannot stop an agent that reads the picks from disk; they make the honest path the only one the tools
support, and leave every scoring and every licence checkable afterwards.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import random
import re
import secrets
import shutil
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from fractions import Fraction
from math import comb
from pathlib import Path
from typing import NotRequired, TypedDict

KINDS = ("eye", "sync", "voice", "breath", "picture", "real", "clean", "look")  # the scorecard's dimensions
CHOICES = ("a", "b", "same", "none")
OTHER = {"a": "b", "b": "a", "old": "new", "new": "old"}
COIN = 0.25  # a coin picks the user's side in one order half the time, in both a quarter
# The licence. Measured against this user, model judges sided with him in both orders on about two pairs in three
# (29, 28 and 26 of 42) and were steadily wrong on the rest; such a judge must earn nothing but by rare luck.
LEAST = 12  # sure, distinct, decided picks of a kind before anything is licensed: fewer is "not enough picks yet"
AGREE = 0.85  # share of them on the user's side in both orders. Alone it is not enough, since it rounds in steps:
              # at 12 picks it asks 11, which a judge right two times in three reaches by luck 5.4 % of the time,
              # at 14 it asks 12, 10.5 %; so LUCK below decides, and asks 12 of 12, 14 of 14, 19 of 20, 51 of 60
AGAINST = 0.05  # largest share against the user in both orders: a sure wrong pick overturns the user's taste
                # unseen, where a split one goes back to them; under 20 picks of a kind this means none
RIGHT, LUCK = Fraction(2, 3), 0.01  # licensed only where a judge really right two times in three would do at least
# this well less than 1 % of the time (an exact binomial tail); over eight kinds that some kind passes by luck is
# then under 1 - 0.99**8 = 7.7 %, 6.0 % with 12 picks in each. Every try is another chance to pass by luck, so the
# limit is LUCK divided by the tries (Bonferroni): the scorings of this same set of picks that could have licensed
# that kind, by any judge, counting this one (tries_of).
LOG = "scorings.jsonl"  # beside picks.json: every scoring of these picks, one line each
VERDICTS_LOG = "verdicts.jsonl"  # beside picks.json: every verdict, so what a judge decided can be read afterwards


type PathLike = str | os.PathLike[str]
type SidePair = tuple[str | None, str | None]


class JudgeRecord(TypedDict, total=False):
    set1: str | None
    set2: str | None
    set1_first: str
    sealed: str
    added: str


class PickRecord(TypedDict):
    id: str
    a: str
    b: str
    choice: str
    about: str
    round: int
    sure: bool
    note: str
    judges: NotRequired[dict[str, JudgeRecord]]


TallyRecord = TypedDict(
    "TallyRecord",
    {
        "decided": int,
        "set1": int,
        "set2": int,
        "both": int,
        "against": int,
        "same picture": int,
    },
)

KindMeasure = TypedDict(
    "KindMeasure",
    {
        "decided": int,
        "set1": int,
        "set2": int,
        "both": int,
        "against": int,
        "same picture": int,
        "licence": bool,
        "why": str,
        "luck": float,
        "tries": int,
    },
)

type DecidedItem = tuple[PickRecord, str | None, str | None]


class MeasureResult(TypedDict):
    rows: dict[str, SidePair]
    missing: list[str]
    decided: list[DecidedItem]
    apart: dict[str, list[DecidedItem]]
    overall: TallyRecord
    unsure: TallyRecord
    kinds: dict[str, KindMeasure]
    row: Callable[[list[DecidedItem]], list[tuple[str, str | None, str | None]]]


def _key_pairs(key: Mapping[str, object]) -> dict[str, dict[str, str]]:
    raw = key["pairs"]
    if not isinstance(raw, dict):
        raise TypeError("key['pairs'] must be a dict")
    out: dict[str, dict[str, str]] = {}
    for nn, entry in raw.items():
        if not isinstance(nn, str) or not isinstance(entry, dict):
            raise TypeError("key['pairs'] entries must be dicts")
        out[nn] = {str(k): str(v) for k, v in entry.items()}
    return out


class Refused(Exception):
    pass


def sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def luck(k: int, n: int) -> float:
    """The chance that a judge right in both orders two times in three is right on at least k of n."""
    return float(sum(comb(n, i) * RIGHT ** i * (1 - RIGHT) ** (n - i) for i in range(k, n + 1)))


def needed(n: int, tries: int = 1) -> int | None:
    """How many of n a judge must have on the user's side in both orders to be licensed, at that try."""
    return next((k for k in range(n + 1) if k >= AGREE * n and luck(k, n) < LUCK / tries), None) if n >= LEAST else None


def read_log(path: Path) -> list[dict[str, object]]:
    """A log's lines; one that is not a JSON object is refused with its line, never skipped."""
    if not path.is_file():
        return []
    out: list[dict[str, object]] = []
    for i, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
        if line.strip():
            try:
                obj: object = json.loads(line)
            except ValueError:
                obj = None
            if not isinstance(obj, dict):
                raise Refused(f"{path} line {i} is not a log line (cut short or edited)")
            out.append({str(k): v for k, v in obj.items()})
    return out


def append_log(path: Path, entry: Mapping[str, object]) -> None:
    with path.open("a") as w:
        w.write(json.dumps(entry, sort_keys=True) + "\n")


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    tmp.replace(path)


def picks_path(where: PathLike) -> Path:
    """PICKS is the picks folder or its picks.json; a folder that does not exist is refused, never made."""
    p = Path(where)
    if p.is_dir():
        return p / "picks.json"
    if p.suffix == ".json" and p.parent.is_dir():
        return p
    raise Refused(f"there is no picks folder at {p}")


def load_picks(where: PathLike, missing_ok: bool = False) -> tuple[Path, list[dict[str, object]], list[PickRecord]]:
    """(picks.json, the list as written, each pick with its defaults), every field checked."""
    f = picks_path(where)
    try:
        raw: object = json.loads(f.read_text())
    except FileNotFoundError:
        if missing_ok:
            return f, [], []
        raise Refused(f"{f} is missing") from None
    except OSError as e:
        raise Refused(f"{f} cannot be read: {e.strerror}") from None
    except (ValueError, RecursionError) as e:
        raise Refused(f"{f} is not JSON: {e if isinstance(e, ValueError) else 'nested too deep'}") from None
    if not isinstance(raw, list):
        raise Refused(f"{f} must be a list of picks")
    raw_list: list[dict[str, object]] = []
    picks: list[PickRecord] = []
    seen: set[str] = set()
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise Refused(f"{f} pick {i}: not an object")
        raw_item: dict[str, object] = {str(k): v for k, v in item.items()}
        raw_list.append(raw_item)
        raw_id = raw_item.get("id")
        name = raw_id if isinstance(raw_id, str) and raw_id else f"number {i}"
        p: dict[str, object] = {"about": "", "round": 1, "sure": True, "note": "", **raw_item}
        bad = lambda field, what: Refused(f"{f} pick {name}: {field} {p.get(field)!r} {what}")
        pid = p.get("id")
        if not isinstance(pid, str) or not pid:
            raise bad("id", "is not a non-empty string")
        if pid in seen:
            raise bad("id", "is used twice")
        home = f.parent.resolve()
        side_names: dict[str, str] = {}
        for side in ("a", "b"):
            fname = p.get(side)
            if not isinstance(fname, str) or not fname:
                raise bad(side, "is not a file name")
            try:
                inside = (f.parent / fname).resolve().is_relative_to(home)
                there = (f.parent / fname).is_file()
            except (OSError, ValueError):
                raise bad(side, "is not a file name this system can open") from None
            if not inside:
                raise bad(side, f"leaves the picks folder {f.parent}")
            if not there:
                raise bad(side, f"names no file in {f.parent}")
            side_names[side] = fname
        a_name, b_name = side_names["a"], side_names["b"]
        if (f.parent / a_name).resolve() == (f.parent / b_name).resolve() or sha(f.parent / a_name) == sha(f.parent / b_name):
            raise bad("b", f"is the same image as a ({a_name}): nothing to choose between")
        choice = p.get("choice")
        if not isinstance(choice, str) or choice not in CHOICES:
            raise bad("choice", "is not a, b, same or none")
        about = p["about"]
        if not isinstance(about, str) or about not in KINDS + ("",):
            raise bad("about", f"is not one of {', '.join(KINDS)}, or empty")
        round_n = p["round"]
        if type(round_n) is not int or round_n < 1:
            raise bad("round", "is not a whole number from 1")
        sure = p["sure"]
        if type(sure) is not bool:
            raise bad("sure", "is not true or false")
        raw_judges = p.get("judges", {})
        if not isinstance(raw_judges, dict) or not all(
                isinstance(k, str) and isinstance(v, dict) and v.get("set1") in ("a", "b", None)
                and v.get("set2") in ("a", "b", None) and v.get("set1_first") in ("a", "b")
                and all(isinstance(v.get(t, ""), str) for t in ("sealed", "added")) for k, v in raw_judges.items()):
            raise bad("judges", "is not what film judge add writes (a judge's name to its sides, set1_first and times)")
        seen.add(pid)
        rec: PickRecord = {
            "id": pid,
            "a": a_name,
            "b": b_name,
            "choice": choice,
            "about": about,
            "round": round_n,
            "sure": sure,
            "note": str(p["note"]),
        }
        if "judges" in p:
            parsed_judges: dict[str, JudgeRecord] = {}
            for jk, jv in raw_judges.items():
                jrec: JudgeRecord = {
                    "set1": jv.get("set1"),
                    "set2": jv.get("set2"),
                    "set1_first": jv["set1_first"],
                }
                if "sealed" in jv:
                    jrec["sealed"] = jv["sealed"]
                if "added" in jv:
                    jrec["added"] = jv["added"]
                parsed_judges[jk] = jrec
            rec["judges"] = parsed_judges
        picks.append(rec)
    return f, raw_list, picks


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


def blind(picks: PathLike, out: Path, round_: int | None = None, seed: int = 1) -> None:
    f, _, ps = load_picks(picks)
    if round_ is not None:
        ps = [p for p in ps if p["round"] == round_]
    if not ps:
        raise Refused(f"{f} has no picks" + (f" in round {round_}" if round_ is not None else ""))
    for p in ps:
        if Path(p["a"]).suffix.lower() != Path(p["b"]).suffix.lower():
            raise Refused(f"{f} pick {p['id']}: a and b are different kinds of file ({p['a']}, {p['b']}), "
                          "which would tell the judge the side")
    fresh(out)
    rng = random.Random(seed)
    order = sorted(ps, key=lambda p: p["id"])
    rng.shuffle(order)
    firsts = (["a", "b"] * len(order))[:len(order)]  # a coin that comes down a as often as b: no side favoured by place
    rng.shuffle(firsts)
    width = max(2, len(str(len(order))))
    key_pairs: dict[str, dict[str, str]] = {}
    key: dict[str, object] = {
        "kind": "blind",
        "picks": str(f.resolve()),
        "picks_sha256": sha(f),
        "round": round_,
        "seed": seed,
        "pairs": key_pairs,
    }
    sets: list[tuple[str, Path, Path]] = []
    for k, (p, first) in enumerate(zip(order, firsts), 1):
        nn = f"{k:0{width}d}"
        first_file = p["a"] if first == "a" else p["b"]
        second_file = p["b"] if first == "a" else p["a"]
        sets.append((nn, f.parent / first_file, f.parent / second_file))
        key_pairs[nn] = {"id": p["id"], "set1_first": first}
    write_sets(out, sets)
    write_json(out / "key.json", key)
    print(f"blind {len(order)} pairs in {out / 'set1'} and {out / 'set2'} (the same, first and second swapped); "
          f"key {out / 'key.json'}. Give a judge a copy of one set folder and nothing else.")


def read_key(out: Path, kind: str) -> dict[str, object]:
    try:
        key: object = json.loads((out / "key.json").read_text())
    except (OSError, ValueError):
        raise Refused(f"{out / 'key.json'} is missing or not JSON: make the set with `film judge "
                      f"{'blind' if kind == 'blind' else 'pair'}`") from None
    if not isinstance(key, dict):
        raise Refused(f"{out / 'key.json'} is missing or not JSON: make the set with `film judge "
                      f"{'blind' if kind == 'blind' else 'pair'}`")
    if key.get("kind") != kind:
        raise Refused(f"{out} was made by `film judge {key.get('kind')}`, not `film judge {kind}`")
    return {str(k): v for k, v in key.items()}


def sides(out: Path, name: str, key: Mapping[str, object]) -> tuple[dict[str, SidePair], list[str]]:
    """For each NN, the side the judge picked in set1 and in set2 (None where it did not answer), and what is missing."""
    got: dict[str, dict[str, object] | None] = {}
    missing: list[str] = []
    for s in ("set1", "set2"):
        f = out / s / f"{name}.json"
        try:
            data = json.loads(f.read_text())
            got[s] = {str(nn): a.get("pick") if isinstance(a, dict) else a for nn, a in data.items()}
        except FileNotFoundError:
            got[s] = None
            missing.append(f"{s}/{name}.json is missing")
        except (ValueError, AttributeError) as e:
            got[s] = None
            missing.append(f"{s}/{name}.json is not an object of answers ({e})")
    rows: dict[str, SidePair] = {}
    for nn, entry in _key_pairs(key).items():
        picks_pair: list[str | None] = []
        for s, first in (("set1", entry["set1_first"]), ("set2", OTHER[entry["set1_first"]])):
            got_s = got[s]
            a: object = got_s.get(nn) if got_s is not None else None
            a = a.strip().lower() if isinstance(a, str) else a
            picks_pair.append(first if a == "first" else OTHER[first] if a == "second" else None)
            if got_s is not None and picks_pair[-1] is None:
                near = [k for k in got_s if k != nn and k.strip().lstrip("0") == nn.lstrip("0")]
                what = (f"no answer (there is one under {near[0]!r}: the numbers are written {nn!r})" if near
                        else "no answer" if nn not in got_s else f"{got_s[nn]!r} is not first or second")
                missing.append(f"{nn}{' (' + entry['id'] + ')' if 'id' in entry else ''} {s}: {what}")
        rows[nn] = (picks_pair[0], picks_pair[1])
    return rows, missing


def tally(rows: list[tuple[str, str | None, str | None]]) -> TallyRecord:
    """rows of (the user's choice, the judge's side in set1, in set2), decided picks only."""
    return {"decided": len(rows), "set1": sum(c == x for c, x, _ in rows), "set2": sum(c == y for c, _, y in rows),
            "both": sum(c == x == y for c, x, y in rows),
            "against": sum(x is not None and OTHER[c] == x == y for c, x, y in rows),
            "same picture": sum(x is not None and x == y for _, x, y in rows)}


def licensed(t: TallyRecord, tries: int = 1) -> tuple[bool, str, float]:
    n, k, limit = t["decided"], t["both"], LUCK / tries
    chance = luck(k, n) if n else 1.0
    if n < LEAST:
        return False, f"not enough picks yet ({n} of {LEAST})", chance
    if k < AGREE * n:
        return False, f"the user's side in both orders on {share(k, n)}, below {AGREE:.0%}", chance
    if t["against"] > AGAINST * n:
        return False, f"against the user in both orders on {share(t['against'], n)}, above {AGAINST:.0%}", chance
    if chance >= limit:
        return False, (f"a judge right two times in three does this well {chance:.2%} of the time, not under "
                       f"{limit:.2%} (1% over {tries} tries of this kind)"), chance
    return True, "may decide", chance


def tries_of(before: list[dict[str, object]], kind: str, picks_sha: str | None) -> int:
    """This scoring's try at a kind: the scorings of this same set of picks (picks.json with this hash) before it
    that could have licensed that kind (at least LEAST picks of it), by any judge, + 1. Picks that have grown are a
    new set, and its first scoring is try 1; a scoring of one round too small to license anything is no try."""
    count = 1
    for e in before:
        if e.get("picks_sha256") != picks_sha:
            continue
        kinds = e.get("kinds")
        if not isinstance(kinds, dict):
            continue
        krec = kinds.get(kind)
        if not isinstance(krec, dict):
            continue
        decided = krec.get("decided", 0)
        if isinstance(decided, int) and not isinstance(decided, bool) and decided >= LEAST:
            count += 1
    return count


def share(k: int, n: int) -> str:
    return f"{k}/{n} {round(100 * k / n)}%" if n else f"{k}/0 -"


def from_blind(out: Path, name: str, key: Mapping[str, object]) -> tuple[dict[str, str], dict[str, SidePair], list[str]]:
    """(label to pick id, label to the judge's sides, what is missing) from a blind set's answer files."""
    rows, missing = sides(out, name, key)
    return {nn: e["id"] for nn, e in _key_pairs(key).items()}, rows, missing


def from_picks(ps: list[PickRecord], name: str, round_: int | None) -> tuple[dict[str, str], dict[str, SidePair], list[str]]:
    """The same from the answers `add` recorded with the picks: given and sealed before the user picked. With a
    round, every pick of it (one the judge did not answer counts as missing); with none, every pick of any round
    that holds this judge's sealed answers."""
    pairs: dict[str, str] = {}
    rows: dict[str, SidePair] = {}
    missing: list[str] = []
    for p in ps:
        judges_map = p.get("judges")
        rec = judges_map.get(name) if isinstance(judges_map, dict) else None
        sealed = isinstance(rec, dict) and bool(rec.get("sealed"))
        if p["round"] == round_ or (round_ is None and sealed):
            pairs[p["id"]] = p["id"]
            if rec is not None and sealed:
                s1 = rec.get("set1")
                s2 = rec.get("set2")
                pair_val: SidePair = (s1 if s1 in ("a", "b") else None, s2 if s2 in ("a", "b") else None)
            else:
                pair_val = (None, None)
            rows[p["id"]] = pair_val
            if None in pair_val:
                missing.append(f"{p['id']}: no answer from {name} recorded" + (
                    " (none when the user picked)" if rec is None or not rec else
                    " (answered, but not sealed by `film judge verdict` before the pick)" if not sealed else ""))
    return pairs, rows, missing


def answered(rows: Mapping[str, object]) -> str:
    """The hash of a recorded scoring's answers, for its licence and its log."""
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def measure(
    f: Path,
    ps: list[PickRecord],
    pairs: dict[str, str],
    rows: dict[str, SidePair],
    missing: list[str],
    tries: dict[str, int] | None = None,
) -> MeasureResult:
    """Everything score prints and the licence holds, from the files alone: verdict calls it again to check."""
    by_id = {p["id"]: p for p in ps}
    gone = [i for i in pairs.values() if i not in by_id]
    if gone:
        raise Refused(f"{f} no longer has {', '.join(gone)}, which this blind set holds")
    seen: dict[frozenset[str | None], str] = {}
    decided: list[DecidedItem] = []
    apart: dict[str, list[DecidedItem]] = {"same": [], "none": [], "repeated": []}
    for label, pid in sorted(pairs.items(), key=lambda kv: kv[1]):  # the first id of a repeated pair counts
        p, (x, y) = by_id[pid], rows[label]
        if p["choice"] not in ("a", "b"):
            apart[p["choice"]].append((p, x, y))
        elif (both := frozenset((sha(f.parent / p["a"]), sha(f.parent / p["b"])))) in seen:
            apart["repeated"].append((p, x, y))  # the same two images under another id count once
        else:
            seen[both] = p["id"]
            decided.append((p, x, y))
    row = lambda group: [(p["choice"], x, y) for p, x, y in group]
    kinds: dict[str, KindMeasure] = {}
    for kind in KINDS:
        t = tally(row([d for d in decided if d[0]["about"] == kind and d[0]["sure"]]))
        tried = (tries or {}).get(kind, 1)
        ok, why, chance = licensed(t, tried)
        kinds[kind] = {**t, "licence": ok, "why": why, "luck": round(chance, 6), "tries": tried}
    return {"rows": rows, "missing": missing, "decided": decided, "apart": apart, "overall": tally(row(decided)),
            "unsure": tally(row([d for d in decided if not d[0]["sure"]])), "kinds": kinds, "row": row}


COUNTS = ("decided", "both", "against", "licence", "tries")  # a kind's result, as the log and the licence keep it


def score(picks: PathLike, out: Path | None, name: str, round_: int | None = None) -> None:
    """A judge scored on a blind set (out), or, with no set, on the answers `add` recorded in that round's picks."""
    f, _, ps = load_picks(picks)
    log = read_log(f.parent / LOG)
    answers: dict[str, str | None] | str
    if out is not None:
        key = read_key(out, "blind")
        if sha(f) != key["picks_sha256"]:
            raise Refused(f"{f} has changed since these sets were made from it: make new sets with `film judge blind`")
        answers, key_sha, source = {s: sha(out / s / f"{name}.json") for s in ("set1", "set2")}, sha(out / "key.json"), None
        pairs, rows, missing = from_blind(out, name, key)
        earlier = [e for e in log if e.get("key_sha256") == key_sha and e["judge"] == name]
        if earlier and earlier[-1]["answers_sha256"] != answers:
            raise Refused(f"{name} was scored on {out} already and its answers have changed since: one scoring per "
                          "judge and set; a new try needs new sets (another --seed) and another name")
        where, licence, rounds = str(out), out / f"{name}.licence.json", None
    else:
        pairs, rows, missing = from_picks(ps, name, round_)
        if not pairs:
            raise Refused(f"{f} has no picks in round {round_}" if round_ is not None else
                          f"{f} has no pick with answers from {name} sealed before it: run `film judge verdict` on each "
                          "pair right after the judge answers, before `add`")
        span = f"round {round_}" if round_ is not None else "all rounds"
        key, key_sha, source = {}, None, f"answers given on pairs before the user picked, recorded by film judge add; {span}"
        answers = answered({k: list(v) for k, v in rows.items()})
        earlier = [e for e in log if e.get("source") == source and e["judge"] == name]
        prev_answers = earlier[-1].get("answers") if earlier else None
        if isinstance(prev_answers, dict) and any(prev_answers.get(k) not in (None, list(v)) for k, v in rows.items()):
            raise Refused(f"{name}'s recorded answers ({span}) differ from when it was last scored: {f} was edited")
        rounds = sorted({p["round"] for p in ps if p["id"] in pairs})
        where = f"{span} ({len(rounds)} round{'s' * (len(rounds) != 1)}: {', '.join(map(str, rounds))}), answers sealed before the user picked"
        licence = f.parent / (f"{name}.round-{round_}.licence.json" if round_ is not None else f"{name}.licence.json")
    new_line = not earlier or bool(source and earlier[-1]["answers_sha256"] != answers)  # grown picks: a new line
    before = log if new_line else log[:next(i for i, e in enumerate(log) if e is earlier[-1])]
    m = measure(f, ps, pairs, rows, missing, {kind: tries_of(before, kind, sha(f)) for kind in KINDS})
    t, n, row = m["overall"], m["overall"]["decided"], m["row"]
    print(f"judge {name}: {n} pairs the user decided, of {len(rows)} in {where}")
    if out is None:
        print(f"  answers sealed by verdict before their pick: {sum(None not in r for r in rows.values())} of {len(rows)}")
    print(f"  user's side in set1          {share(t['set1'], n)}")
    print(f"  user's side in set2          {share(t['set2'], n)}")
    print(f"  user's side in both orders   {share(t['both'], n)}   (the strict measure; a coin: {COIN:.0%})")
    print(f"  against the user in both     {share(t['against'], n)}")
    print(f"  same picture in both orders  {share(t['same picture'], n)}   (the rest went by place, or are missing)")
    for c, group in m["apart"].items():
        if group:
            print(f"  left out, {'the same images as an earlier pick' if c == 'repeated' else 'the user said ' + c}: "
                  f"{len(group)}; the judge picked one picture in both orders on "
                  f"{sum(x is not None and x == y for _, x, y in group)}")
    print(f"  unsure picks (not counted toward a licence): both {share(m['unsure']['both'], m['unsure']['decided'])}")
    print(f"  missing or unreadable: {len(m['missing'])}" + "".join(f"\n    {x}" for x in m["missing"]))
    print(f"  the licence, over sure picks: at least {LEAST}, the user's side in both orders on at least {AGREE:.0%}, "
          f"against in both on at most {AGAINST:.0%}, and luck (the chance a judge right two times in three does "
          f"this well) under {LUCK:.0%} divided by the scorings of that kind these picks have had, this one counted:")
    for kind, k in m["kinds"].items():
        need = needed(k["decided"], k["tries"])
        print(f"    {kind:8} both {share(k['both'], k['decided']):11} against {share(k['against'], k['decided']):10} "
              f"luck {k['luck']:6.2%} (try {k['tries']}, under {LUCK / k['tries']:.2%})  "
              f"{'needs ' + str(need) + ' of ' + str(k['decided']) + '; ' if need is not None else ''}{k['why']}")
    unnamed = tally(row([d for d in m["decided"] if not d[0]["about"]]))
    if unnamed["decided"]:
        print(f"    (none)   both {share(unnamed['both'], unnamed['decided'])}: no kind named, no licence")
    for g in sorted({p["round"] for p, _, _ in m["decided"]}):
        k_t = tally(row([d for d in m["decided"] if d[0]["round"] == g]))
        print(f"  {'round ' + str(g):16} both {share(k_t['both'], k_t['decided'])}")
    k_sure = tally(row([d for d in m["decided"] if d[0]["sure"]]))
    print(f"  {'sure picks only':16} both {share(k_sure['both'], k_sure['decided'])}")
    kinds_out: dict[str, dict[str, object]] = {kind: {x: k[x] for x in COUNTS + ("why", "luck")} for kind, k in m["kinds"].items()}
    counts: dict[str, dict[str, object]] = {kind: {x: k[x] for x in COUNTS} for kind, k in kinds_out.items()}
    if new_line:
        entry: dict[str, object] = {
            "judge": name, "picks_sha256": sha(f), "answers_sha256": answers, "kinds": counts,
            **({"blind": str(out.resolve()), "seed": key.get("seed"), "key_sha256": key_sha} if out is not None
               else {"source": source, "round": round_, "rounds": rounds,
                     "answers": {k: list(v) for k, v in rows.items()}}),
        }
        append_log(f.parent / LOG, entry)
        log.append(entry)
    write_json(licence, {
        "judge": name, "picks": str(f.resolve()), "picks_sha256": sha(f), "answers_sha256": answers,
        "missing": m["missing"], "overall": t, "kinds": kinds_out,
        **({"blind": str(out.resolve()), "key_sha256": key_sha} if out is not None
           else {"source": source, "round": round_, "rounds": rounds}),
        "rules": {"least": LEAST, "agree": AGREE, "against": AGAINST, "luck": LUCK, "right": str(RIGHT)}})
    same: Callable[[dict[str, object]], bool] = (
        (lambda e: e.get("key_sha256") == key_sha) if out is not None else (lambda e: e.get("source") == source)
    )
    tried = max(k["tries"] for k in m["kinds"].values())
    print(f"scorings in this picks folder: {len(log)}, of this {'set' if out is not None else 'span'}: "
          f"{sum(map(same, log))}; this is try {tried} on this set of picks (every one is in {f.parent / LOG})")
    if rounds is not None and rounds:
        print(f"covers {len(rounds)} round{'s' * (len(rounds) != 1)}: {', '.join(map(str, rounds))}")
    print(f"licence {licence}: "
          f"{', '.join(k for k, v in m['kinds'].items() if v['licence']) or 'no kind'} may be decided by {name}")


def described(root: Path, sentence: int | None) -> dict[str, str | None]:
    """What a film folder held when its still was taken, kept because the folder is not: its request (or its
    plan's title) and the words of that sentence."""
    from . import story
    read = lambda name: (root / name).read_text(errors="replace") if (root / name).is_file() else ""
    title = next((x[2:].strip() for x in read("plan.txt").splitlines() if x.startswith("T ")), None)
    said = [story.unmarked(x[2:].strip()) for n in range(1, 100) if (root / f"ch{n}.txt").is_file()
            for x in read(f"ch{n}.txt").splitlines() if x.startswith("S ")]
    return {"request": read("request.txt").strip() or None, "title": title,
            "sentence_words": said[sentence - 1] if sentence is not None and 1 <= sentence <= len(said) else None}


def pair(old: Path, new: Path, sentence: int | None, at: float | None, out: Path, about: str) -> None:
    from . import make  # the still is make's own (film still); imported here, as make imports this module
    if about not in KINDS:
        raise Refused(f"--about {about!r} is not one of {', '.join(KINDS)}")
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
        first = secrets.choice(("old", "new"))  # system randomness, kept in the key: nothing in the stills tells it
        write_sets(out, [("01", Path(t) / f"{first}.png", Path(t) / f"{OTHER[first]}.png")])
    write_json(out / "key.json", {"kind": "pair", "old": str(old.resolve()), "new": str(new.resolve()), "about": about,
                                  "sentence": sentence, "at": at, "first": "drawn by the system's randomness",
                                  "stills": {s: hashlib.sha256(b).hexdigest() for s, b in shots.items()},
                                  "films": {"old": described(old, sentence), "new": described(new, sentence)},
                                  "folders": "kept by path only; they may hold other content later",
                                  "pairs": {"01": {"set1_first": first}}})
    print(f"pair {out / 'set1'} and {out / 'set2'}; key {out / 'key.json'}")


VERDICTS = {"new": 0, "old": 1, "undecided": 3, "ask the user": 4}  # 2: refused


def check_licence(path: Path, name: str, about: str) -> tuple[bool, str, int, Path]:
    """The licence checked against the files it names and scored again: (licensed for that kind, why, tries, picks_path)."""
    try:
        lic: object = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        raise Refused(f"{path} is missing or not JSON") from None
    recorded = isinstance(lic, dict) and "blind" not in lic and "round" in lic
    need = ("judge", "picks", "picks_sha256", "answers_sha256", "kinds") + (("round",) if recorded else ("blind", "key_sha256"))
    if not isinstance(lic, dict):
        raise Refused(f"{path} is not a licence `film judge score` wrote (it has no {', '.join(need)})")
    if lacks := [x for x in need if x not in lic]:
        raise Refused(f"{path} is not a licence `film judge score` wrote (it has no {', '.join(lacks)})")
    if lic["judge"] != name:
        raise Refused(f"{path} is {lic['judge']}'s licence, not {name}'s")
    lic_picks = lic["picks"]
    if not isinstance(lic_picks, str):
        raise Refused(f"{path} is not a licence `film judge score` wrote (its picks path is not a string)")
    f, _, ps = load_picks(lic_picks)
    lic_picks_sha = lic["picks_sha256"]
    if sha(f) != lic_picks_sha:
        raise Refused(f"{f} is not the picks {path} was scored on: score the judge again")
    if recorded:
        lic_round = lic["round"]
        if lic_round is not None and (isinstance(lic_round, bool) or not isinstance(lic_round, int)):
            raise Refused(f"{path} is not a licence `film judge score` wrote (its round is not an integer)")
        pairs, rows, missing = from_picks(ps, name, lic_round)
        if answered({k: list(v) for k, v in rows.items()}) != lic["answers_sha256"]:
            raise Refused(f"the answers recorded in {f} are not the ones {path} was scored on")
    else:
        lic_blind = lic["blind"]
        if not isinstance(lic_blind, str):
            raise Refused(f"{path} is not a licence `film judge score` wrote (its blind path is not a string)")
        out = Path(lic_blind)
        key = read_key(out, "blind")
        if key.get("picks_sha256") != lic_picks_sha:
            raise Refused(f"{f} is not the picks {path} was scored on: score the judge again on new sets")
        if sha(out / "key.json") != lic["key_sha256"]:
            raise Refused(f"{out / 'key.json'} is not the key {path} was scored with")
        ans_sha = lic["answers_sha256"]
        ans_map = ans_sha if isinstance(ans_sha, dict) else {}
        for s in ("set1", "set2"):
            if sha(out / s / f"{name}.json") != ans_map.get(s):
                raise Refused(f"{out / s / f'{name}.json'} is not the answer file {path} was scored on")
        pairs, rows, missing = from_blind(out, name, key)
    claimed = lic["kinds"]
    if not isinstance(claimed, dict) or not all(isinstance(v, dict) for v in claimed.values()):
        raise Refused(f"{path} is not a licence `film judge score` wrote (its kinds are not an object of kinds)")
    # it must have been scored: a line of the picks' own log with exactly its judge, picks, answers and result
    log = read_log(f.parent / LOG)
    at = next((i for i, e in enumerate(log) if e.get("judge") == name and e.get("picks_sha256") == lic_picks_sha
               and e.get("answers_sha256") == lic["answers_sha256"]
               and e.get("kinds") == {k: {x: v.get(x) for x in COUNTS} for k, v in claimed.items()}), None)
    if at is None:
        raise Refused(f"{path} was never scored: no line of {f.parent / LOG} has its judge, picks, answers and result")
    sha_arg = lic_picks_sha if isinstance(lic_picks_sha, str) else None
    again = measure(f, ps, pairs, rows, missing, {kind: tries_of(log[:at], kind, sha_arg) for kind in KINDS})["kinds"]
    for kind, k in again.items():
        claimed_kind = claimed.get(kind)
        claimed_map = claimed_kind if isinstance(claimed_kind, dict) else {}
        if any(claimed_map.get(x) != k[x] for x in COUNTS):
            raise Refused(f"{path} does not match its own files: scored again, {kind} is {k['both']}/{k['decided']} "
                          f"({'licensed' if k['licence'] else 'not licensed'})")
    return again[about]["licence"], again[about]["why"], again[about]["tries"], f


def verdict(out: Path, name: str, licence: Path | None = None, picks: PathLike | None = None) -> int:
    """new, old or undecided only on a licence checked here; every verdict is a line of the picks' verdicts log."""
    key = read_key(out, "pair")
    about = key.get("about")
    if not isinstance(about, str) or about not in KINDS:
        raise Refused(f"{out / 'key.json'} names no kind of difference: make the pair again with --about")
    rows, missing = sides(out, name, key)
    if missing:
        raise Refused("a verdict needs both orders: " + "; ".join(missing))
    x, y = rows["01"]
    said = x if (x is not None and x == y) else "undecided"
    tries: int | None = None
    f = picks_path(picks) if picks is not None else None
    # Unlicensed, the judge's side is never printed: whoever runs this must not carry it to the user. How often the
    # judge agreed with the user comes out later, from `score`.
    sealed = f"{name}'s answers on this {about} pair are sealed" if f is not None else f"{name}'s answers are not sealed (no --picks)"
    if licence is None:
        print(f"{sealed}; without a licence the user decides", file=sys.stderr)
        said = "ask the user"
    else:
        ok, why, tries, f = check_licence(licence, name, about)
        if not ok:
            said = "ask the user"
            print(f"{name}'s answers on this {about} pair are sealed; its licence (try {tries}) does not cover {about}: "
                  f"{why}; the user decides", file=sys.stderr)
        else:
            print(f"{name}'s licence for {about}, try {tries}: {why}", file=sys.stderr)
    if f is not None:
        first = _key_pairs(key)["01"]["set1_first"]
        stills = {first: out / "set1" / "01-first.png", OTHER[first]: out / "set1" / "01-second.png"}
        append_log(f.parent / VERDICTS_LOG, {
            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "judge": name, "about": about,
            "pair": {side: sha(p) for side, p in stills.items()}, "pair_folder": str(out.resolve()),
            "answers_sha256": {s: sha(out / s / f"{name}.json") for s in ("set1", "set2")},
            "licence": None if licence is None else {"path": str(Path(licence).resolve()), "sha256": sha(Path(licence)),
                                                     "tries": tries},
            "printed": said})
    print(said)
    return VERDICTS[said]


def add(picks: PathLike, out: Path, choice: str, about: str | None, unsure: bool, note: str, new_round: bool) -> None:
    """The user's own verdict on a pair, and only theirs: a judge's answer is never a pick."""
    f, raw, ps = load_picks(picks, missing_ok=True)
    key = read_key(out, "pair")
    raw_about = key.get("about")
    if about is not None and about != raw_about:
        raise Refused(f"the pair in {out} is about {raw_about}, not {about}")
    about = raw_about if isinstance(raw_about, str) else None
    first = _key_pairs(key)["01"]["set1_first"]
    shots = {first: out / "set1" / "01-first.png", OTHER[first]: out / "set1" / "01-second.png"}
    if not all(p.is_file() for p in shots.values()):
        raise Refused(f"{out / 'set1'} no longer holds the pair's two stills")
    if choice not in CHOICES or about not in KINDS:
        raise Refused(f"--choice is one of {', '.join(CHOICES)} and the pair's kind one of {', '.join(KINDS)}")
    old, new = sha(shots["old"]), sha(shots["new"])
    for p in ps:
        a, b = sha(f.parent / p["a"]), sha(f.parent / p["b"])
        if {a, b} == {old, new}:
            raise Refused(f"{f} already has this pair as {p['id']}" + ("" if (a, b) == (old, new) else ", old and new the other way round"))
    n = max((int(m[1]) for p in ps if (m := re.fullmatch(r"p(\d+)", p["id"]))), default=0) + 1
    taken = {p["id"] for p in ps}
    while f"p{n:02d}" in taken or any((f.parent / f"p{n:02d}-{s}.png").exists() for s in "ab"):
        n += 1
    pid, last = f"p{n:02d}", max((p["round"] for p in ps), default=0)
    a_file, b_file = f"{pid}-a.png", f"{pid}-b.png"
    entry: dict[str, object] = {
        "id": pid, "a": a_file, "b": b_file, "choice": choice, "about": about,
        "round": last + 1 if new_round else max(last, 1), "sure": not unsure, "note": note,
        "from": {"by": "film judge add, the user's own verdict", "old": key["old"], "new": key["new"],
                 "sentence": key.get("sentence"), "at": key.get("at")},
    }
    # Every judge that answered this pair in both orders before the user picked sits its test here: its sides kept
    # with the pick (old a, new b; set1_first the side it saw first in set1), for `score PICKS NAME --round N`. Only
    # answers sealed before the pick count: a line of the verdicts log for this pair, this judge and these very
    # answer files; others are kept as unsealed, with no sides.
    side, now = {"old": "a", "new": "b"}, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    seals = read_log(f.parent / VERDICTS_LOG)
    judges: dict[str, JudgeRecord] = {}
    for answers in sorted((out / "set1").glob("*.json")):
        if (out / "set2" / answers.name).is_file():
            hashes = {s: sha(out / s / answers.name) for s in ("set1", "set2")}
            seal = next((v for v in reversed(seals) if v.get("judge") == answers.stem and v.get("answers_sha256") == hashes
                         and v.get("pair") == {"old": old, "new": new}), None)
            x, y = sides(out, answers.stem, key)[0]["01"] if seal is not None else (None, None)
            jrec: JudgeRecord = {
                "set1": side.get(x) if x is not None else None,
                "set2": side.get(y) if y is not None else None,
                "set1_first": side[first],
                "added": now,
            }
            if seal is not None:
                jrec["sealed"] = str(seal.get("time"))
            judges[answers.stem] = jrec
    if judges:
        entry["judges"] = judges
    shutil.copyfile(shots["old"], f.parent / a_file)
    shutil.copyfile(shots["new"], f.parent / b_file)
    tmp = f.with_name(f.name + ".part")
    tmp.write_text(json.dumps(raw + [entry], indent=1, ensure_ascii=False) + "\n")
    tmp.replace(f)
    print(f"added {pid} to {f}: old as a, new as b, {choice}, {about}, round {entry['round']}"
          + "".join(
              f"; {j}'s answers {'kept, sealed ' + v['sealed'] if 'sealed' in v else 'not sealed by verdict: not kept'}"
              for j, v in judges.items()
          ))


def main(a: argparse.Namespace) -> int:
    """`film judge …` as make.main parsed it: 0 done, 2 refused; a verdict's own codes (VERDICTS)."""
    try:
        if a.act == "blind":
            blind(a.picks, a.out, a.round, a.seed)
        elif a.act == "score":  # PICKS DIR NAME, or PICKS NAME --round N on the answers add recorded
            score(a.picks, Path(a.dir) if a.name else None, a.name or a.dir, a.round)
        elif a.act == "pair":
            pair(a.old, a.new, a.sentence, a.at, a.out, a.about)
        elif a.act == "verdict":
            return verdict(a.dir, a.name, a.licence, a.picks)
        else:
            add(a.picks, a.dir, a.choice, a.about, a.unsure, a.note, a.new_round)
    except Refused as r:
        print(f"film: {r}", file=sys.stderr)
        return 2
    except RecursionError:
        print("film: a file given is nested too deep to read", file=sys.stderr)
        return 2
    except OSError as e:  # a name too long, a folder where a file was meant, …
        print(f"film: {e.filename or 'a file'} cannot be used: {e.strerror}", file=sys.stderr)
        return 2
    except (ValueError, TypeError, KeyError, AttributeError) as e:  # a file not as these commands write it
        print(f"film: a file given is not as film judge writes it ({type(e).__name__}: {e})", file=sys.stderr)
        return 2
    except SystemExit as e:  # a refusal of film still, already in its own words
        print(e.code if isinstance(e.code, str) else "film: still refused", file=sys.stderr)
        return 2
    return 0
