"""film judge: blind sets from the user's picks, a judge scored against them, its licence, and blind pairs for one
change. Tiny generated images and invented judges; no model is called."""
from __future__ import annotations

import json
import re
import struct
import zlib

import pytest

from film import judge, make


def png(rgb, size=4) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgb) * size for _ in range(size))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def picks(folder, choices, about="eye", rounds=None, sure=None):
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i, c in enumerate(choices, 1):
        pid = f"p{i:02d}"
        (folder / f"{pid}-a.png").write_bytes(png((i, 10, 0)))
        (folder / f"{pid}-b.png").write_bytes(png((i, 200, 255)))
        out.append({"id": pid, "a": f"{pid}-a.png", "b": f"{pid}-b.png", "choice": c, "about": about,
                    "round": rounds[i - 1] if rounds else 1, "sure": sure[i - 1] if sure else True, "note": ""})
    (folder / "picks.json").write_text(json.dumps(out))
    return folder / "picks.json"


def answer(out, name, decide):
    """decide(choice, side shown first, set) -> 'first' | 'second' | anything; written as a judge would."""
    key = json.loads((out / "key.json").read_text())
    by_id = {p["id"]: p for p in json.loads((out.parent / "picks" / "picks.json").read_text())} if "id" in next(
        iter(key["pairs"].values())) else {}
    for s in ("set1", "set2"):
        got = {}
        for nn, e in key["pairs"].items():
            first = e["set1_first"] if s == "set1" else judge.OTHER[e["set1_first"]]
            got[nn] = {"pick": decide(by_id.get(e.get("id"), {}).get("choice"), first, s, nn), "why": "invented"}
        (out / s / f"{name}.json").write_text(json.dumps(got))


def user_side(choice, first, s, nn):
    return "first" if choice == first else "second"


def run_score(tmp_path, capsys, name="j"):
    judge.score(tmp_path / "picks", tmp_path / "blind", name)
    printed = capsys.readouterr().out
    return printed, json.loads((tmp_path / "blind" / f"{name}.licence.json").read_text())


def test_blind_sets_mirror_each_other_and_leak_nothing(tmp_path):
    f = picks(tmp_path / "picks", ["a", "b", "same", "none", "a", "b", "a"])
    judge.blind(f, tmp_path / "blind")
    key = json.loads((tmp_path / "blind" / "key.json").read_text())
    s1, s2 = tmp_path / "blind" / "set1", tmp_path / "blind" / "set2"
    names = sorted(p.name for p in s1.iterdir())
    assert names == sorted(p.name for p in s2.iterdir()) == sorted(f"{nn}-{x}.png" for nn in key["pairs"] for x in ("first", "second"))
    assert all(re.fullmatch(r"\d\d-(first|second)\.png", n) for n in names)
    for nn, e in key["pairs"].items():
        assert (s1 / f"{nn}-first.png").read_bytes() == (s2 / f"{nn}-second.png").read_bytes()
        assert (s1 / f"{nn}-second.png").read_bytes() == (s2 / f"{nn}-first.png").read_bytes()
        assert (s1 / f"{nn}-first.png").read_bytes() == (tmp_path / "picks" / f"{e['id']}-{e['set1_first']}.png").read_bytes()
    for p in [*s1.iterdir(), *s2.iterdir()]:
        data = p.read_bytes()
        assert not any(w in data for w in (b"p0", b"same", b"none", b"round", b"key"))
    assert [e["id"] for e in key["pairs"].values()] != sorted(e["id"] for e in key["pairs"].values())  # shuffled
    assert {e["set1_first"] for e in key["pairs"].values()} == {"a", "b"}


def test_the_same_picks_and_seed_give_the_same_sets_byte_for_byte(tmp_path):
    f = picks(tmp_path / "picks", ["a", "b"] * 5)
    judge.blind(f, tmp_path / "one", seed=7)
    judge.blind(f, tmp_path / "two", seed=7)
    judge.blind(f, tmp_path / "three", seed=8)
    files = lambda d: {p.relative_to(d): p.read_bytes() for p in d.rglob("*") if p.is_file()}
    assert files(tmp_path / "one") == files(tmp_path / "two") != files(tmp_path / "three")
    with pytest.raises(judge.Refused, match="already holds"):
        judge.blind(f, tmp_path / "one")


def test_round_takes_only_that_rounds_picks(tmp_path):
    f = picks(tmp_path / "picks", ["a"] * 5, rounds=[1, 1, 2, 2, 2])
    judge.blind(f, tmp_path / "blind", round_=2)
    key = json.loads((tmp_path / "blind" / "key.json").read_text())
    assert sorted(e["id"] for e in key["pairs"].values()) == ["p03", "p04", "p05"]


def test_a_judge_on_the_users_side_scores_all_and_earns_a_licence_with_enough_picks(tmp_path, capsys):
    picks(tmp_path / "picks", ["a", "b"] * 6)
    judge.blind(tmp_path / "picks", tmp_path / "blind")
    answer(tmp_path / "blind", "j", user_side)
    printed, lic = run_score(tmp_path, capsys)
    assert "user's side in both orders   12/12 100%" in printed and "a coin: 25%" in printed
    assert lic["kinds"]["eye"]["licence"] and lic["overall"]["both"] == 12
    assert lic["picks_sha256"] == judge.sha(tmp_path / "picks" / "picks.json")
    assert lic["answers_sha256"]["set2"] == judge.sha(tmp_path / "blind" / "set2" / "j.json")
    assert lic["rules"] == {"least": judge.LEAST, "agree": judge.AGREE, "against": judge.AGAINST}


def test_too_few_picks_of_a_kind_is_not_a_pass(tmp_path, capsys):
    picks(tmp_path / "picks", ["a", "b"] * 3)
    judge.blind(tmp_path / "picks", tmp_path / "blind")
    answer(tmp_path / "blind", "j", user_side)
    printed, lic = run_score(tmp_path, capsys)
    assert not lic["kinds"]["eye"]["licence"] and "not enough picks yet (6 of 12)" in printed


def test_a_judge_that_always_says_first_scores_half_each_order_none_in_both_and_earns_nothing(tmp_path, capsys):
    picks(tmp_path / "picks", ["a"] * 12)
    judge.blind(tmp_path / "picks", tmp_path / "blind")
    answer(tmp_path / "blind", "j", lambda *_: "first")
    printed, lic = run_score(tmp_path, capsys)
    t = lic["overall"]
    assert (t["set1"], t["set2"], t["both"], t["same picture"]) == (6, 6, 0, 0)
    assert not lic["kinds"]["eye"]["licence"]


@pytest.mark.parametrize("wrong", ["against", "split"])
def test_a_judge_right_two_times_in_three_earns_nothing(tmp_path, capsys, wrong):
    picks(tmp_path / "picks", ["a", "b"] * 15)
    judge.blind(tmp_path / "picks", tmp_path / "blind")

    def two_in_three(choice, first, s, nn):
        if int(nn) % 3:
            return user_side(choice, first, s, nn)
        return ("second" if choice == first else "first") if wrong == "against" or s == "set1" else user_side(choice, first, s, nn)

    answer(tmp_path / "blind", "j", two_in_three)
    printed, lic = run_score(tmp_path, capsys)
    assert lic["overall"]["both"] == 20 and lic["overall"]["decided"] == 30
    assert not lic["kinds"]["eye"]["licence"] and "below 85%" in lic["kinds"]["eye"]["why"]


def test_a_judge_sure_and_wrong_too_often_earns_nothing(tmp_path, capsys):
    picks(tmp_path / "picks", ["a", "b"] * 10)
    judge.blind(tmp_path / "picks", tmp_path / "blind")
    answer(tmp_path / "blind", "j", lambda c, f, s, nn: user_side(c, f, s, nn) if nn not in ("01", "02") else
           ("second" if c == f else "first"))
    _, lic = run_score(tmp_path, capsys)
    assert lic["overall"]["both"] == 18 and lic["overall"]["against"] == 2
    assert not lic["kinds"]["eye"]["licence"] and "above 5%" in lic["kinds"]["eye"]["why"]


def test_same_and_none_are_left_out_of_agreement_and_reported_apart(tmp_path, capsys):
    picks(tmp_path / "picks", ["a", "b", "same", "none", "same", "a"], rounds=[1, 1, 1, 2, 2, 2],
          sure=[True, False, True, True, True, True])
    judge.blind(tmp_path / "picks", tmp_path / "blind")
    answer(tmp_path / "blind", "j", lambda c, f, s, nn: user_side(c, f, s, nn) if c in ("a", "b") else "first")
    printed, lic = run_score(tmp_path, capsys)
    assert lic["overall"]["decided"] == 3 and lic["overall"]["both"] == 3
    assert "3 pairs the user decided, of 6" in printed
    assert "left out, the user said same: 2" in printed and "left out, the user said none: 1" in printed
    assert "round 1          both 2/2 100%" in printed and "round 2          both 1/1 100%" in printed
    assert "sure picks only  both 2/2 100%" in printed


def test_missing_and_unreadable_answers_are_named_never_guessed(tmp_path, capsys):
    picks(tmp_path / "picks", ["a", "b"] * 3)
    judge.blind(tmp_path / "picks", tmp_path / "blind")
    answer(tmp_path / "blind", "j", lambda c, f, s, nn: "maybe" if (nn, s) == ("02", "set1") else user_side(c, f, s, nn))
    got = json.loads((tmp_path / "blind" / "set2" / "j.json").read_text())
    del got["03"]
    (tmp_path / "blind" / "set2" / "j.json").write_text(json.dumps(got))
    key = json.loads((tmp_path / "blind" / "key.json").read_text())
    printed, lic = run_score(tmp_path, capsys)
    assert "missing or unreadable: 2" in printed
    assert f"02 ({key['pairs']['02']['id']}) set1: 'maybe' is not first or second" in printed
    assert f"03 ({key['pairs']['03']['id']}) set2: no answer" in printed
    assert lic["overall"]["both"] == 4
    (tmp_path / "blind" / "set2" / "j.json").unlink()
    printed, lic = run_score(tmp_path, capsys)
    assert "set2/j.json is missing" in printed and lic["overall"]["both"] == 0


@pytest.fixture
def stills(monkeypatch):
    """film still, replaced: a film folder's still is a colour named by the folder."""
    colours = {"old": (0, 0, 0), "new": (255, 255, 255), "same": (0, 0, 0)}
    monkeypatch.setattr(make, "still", lambda root, s, at, out: out.write_bytes(png(colours[root.name])))


def test_pair_refuses_identical_stills(tmp_path, stills):
    with pytest.raises(judge.Refused, match="identical"):
        judge.pair(tmp_path / "old", tmp_path / "same", 3, None, tmp_path / "pair")
    assert not (tmp_path / "pair").exists()


def verdict_of(tmp_path, capsys, x, y, *args):
    out = tmp_path / "pair"
    if not out.exists():
        judge.pair(tmp_path / "old", tmp_path / "new", 3, None, out)
    key = json.loads((out / "key.json").read_text())
    first = key["pairs"]["01"]["set1_first"]
    for s, want in (("set1", x), ("set2", y)):
        shown = first if s == "set1" else judge.OTHER[first]
        (out / s / "j.json").write_text(json.dumps({"01": {"pick": "first" if want == shown else "second", "why": ""}}))
    with pytest.raises(SystemExit) as e:
        make.main(["judge", "verdict", str(out), "j", *args])
    return capsys.readouterr().out.strip().splitlines()[-1], e.value.code


def test_verdict_needs_both_orders(tmp_path, capsys, stills):
    assert verdict_of(tmp_path, capsys, "new", "new") == ("new", 0)
    assert verdict_of(tmp_path, capsys, "old", "old") == ("old", 1)
    assert verdict_of(tmp_path, capsys, "new", "old") == ("undecided", 3)
    (tmp_path / "pair" / "set2" / "j.json").unlink()
    with pytest.raises(judge.Refused, match="both orders: set2/j.json is missing"):
        judge.verdict(tmp_path / "pair", "j")
    set1 = sorted(p.name for p in (tmp_path / "pair" / "set1").iterdir())
    assert set1 == ["01-first.png", "01-second.png", "j.json"]


def test_a_judge_without_a_licence_for_the_kind_gets_ask_the_user(tmp_path, capsys, stills):
    lic = tmp_path / "j.licence.json"
    lic.write_text(json.dumps({"judge": "j", "kinds": {"eye": {"licence": True}, "look": {"licence": False, "why": "x"}}}))
    assert verdict_of(tmp_path, capsys, "new", "new", "--licence", str(lic), "--about", "eye") == ("new", 0)
    assert verdict_of(tmp_path, capsys, "new", "new", "--licence", str(lic), "--about", "look") == ("ask the user", 4)
    assert verdict_of(tmp_path, capsys, "new", "new", "--licence", str(lic), "--about", "sync") == ("ask the user", 4)


def test_add_grows_the_picks_and_a_second_blind_includes_the_new_pair(tmp_path, capsys, stills):
    f = picks(tmp_path / "picks", ["a", "b"], rounds=[1, 2])
    judge.pair(tmp_path / "old", tmp_path / "new", 3, None, tmp_path / "pair")
    judge.add(f, tmp_path / "pair", "b", "look", True, "calmer", new_round=True)
    got = json.loads(f.read_text())
    assert len(got) == 3 and got[-1] == {"id": "p03", "a": "p03-a.png", "b": "p03-b.png", "choice": "b",
                                         "about": "look", "round": 3, "sure": False, "note": "calmer"}
    assert (tmp_path / "picks" / "p03-a.png").read_bytes() == png((0, 0, 0))
    assert (tmp_path / "picks" / "p03-b.png").read_bytes() == png((255, 255, 255))
    with pytest.raises(judge.Refused, match="already has this pair as p03"):
        judge.add(f, tmp_path / "pair", "b", "look", False, "", False)
    judge.blind(f, tmp_path / "blind")
    key = json.loads((tmp_path / "blind" / "key.json").read_text())
    assert sorted(e["id"] for e in key["pairs"].values()) == ["p01", "p02", "p03"]
