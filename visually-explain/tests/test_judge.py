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
    assert lic["rules"] == {"least": judge.LEAST, "agree": judge.AGREE, "against": judge.AGAINST, "luck": judge.LUCK,
                            "right": "2/3"}
    assert lic["key_sha256"] == judge.sha(tmp_path / "blind" / "key.json") and lic["kinds"]["eye"]["luck"] < 0.01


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
    (tmp_path / "blind" / "set1" / "k.json").write_text((tmp_path / "blind" / "set1" / "j.json").read_text())
    printed, lic = run_score(tmp_path, capsys, name="k")
    assert "set2/k.json is missing" in printed and lic["overall"]["both"] == 0


@pytest.fixture
def stills(monkeypatch):
    """film still, replaced: a film folder's still is a colour named by the folder."""
    colours = {"old": (0, 0, 0), "new": (255, 255, 255), "same": (0, 0, 0)}
    monkeypatch.setattr(make, "still", lambda root, s, at, out: out.write_bytes(png(colours[root.name])))


def test_pair_refuses_identical_stills(tmp_path, stills):
    with pytest.raises(judge.Refused, match="identical"):
        judge.pair(tmp_path / "old", tmp_path / "same", 3, None, tmp_path / "pair", "look")
    assert not (tmp_path / "pair").exists()


def test_which_still_comes_first_is_random_and_kept_in_the_key_never_read_from_the_stills(tmp_path, stills):
    firsts = set()
    for i in range(24):
        judge.pair(tmp_path / "old", tmp_path / "new", 3, None, tmp_path / f"pair{i}", "look")
        key = json.loads((tmp_path / f"pair{i}" / "key.json").read_text())
        assert key["about"] == "look"
        firsts.add(key["pairs"]["01"]["set1_first"])
    assert firsts == {"old", "new"}  # identical stills every time: only the system's randomness can differ


def verdict_of(tmp_path, capsys, x, y, *args, about="look", out=None):
    out = out or tmp_path / "pair"
    if not out.exists():
        judge.pair(tmp_path / "old", tmp_path / "new", 3, None, out, about)
    key = json.loads((out / "key.json").read_text())
    first = key["pairs"]["01"]["set1_first"]
    for s, want in (("set1", x), ("set2", y)):
        shown = first if s == "set1" else judge.OTHER[first]
        (out / s / "j.json").write_text(json.dumps({"01": {"pick": "first" if want == shown else "second", "why": ""}}))
    with pytest.raises(SystemExit) as e:
        make.main(["judge", "verdict", str(out), "j", *args])
    captured = capsys.readouterr()
    return (captured.out.strip().splitlines() or [""])[-1], e.value.code, captured.err


@pytest.fixture
def licensed(tmp_path, capsys):
    """Twelve sure look picks, a judge on the user's side in every one, and its licence for look."""
    picks(tmp_path / "picks", ["a", "b"] * 6, about="look")
    judge.blind(tmp_path / "picks", tmp_path / "blind")
    answer(tmp_path / "blind", "j", user_side)
    _, lic = run_score(tmp_path, capsys)
    assert lic["kinds"]["look"]["licence"]
    return tmp_path / "blind" / "j.licence.json"


@pytest.mark.parametrize("x, y", [("new", "new"), ("old", "old"), ("new", "old")])
def test_without_a_licence_the_user_decides_and_the_judges_pick_is_never_printed(tmp_path, capsys, stills, x, y):
    (tmp_path / "picks").mkdir()
    said, code, err = verdict_of(tmp_path, capsys, x, y, "--picks", str(tmp_path / "picks"))
    assert (said, code) == ("ask the user", 4) and "sealed" in err
    assert not re.search(r"\b(new|old|undecided|said)\b", err)
    line = json.loads((tmp_path / "picks" / judge.VERDICTS_LOG).read_text())
    assert line["printed"] == "ask the user"
    said, code, err = verdict_of(tmp_path, capsys, x, y)
    assert (said, code) == ("ask the user", 4) and not re.search(r"\b(new|old|undecided|said)\b", err)


def test_a_licence_that_does_not_cover_the_kind_does_not_print_the_judges_pick(tmp_path, capsys, stills, licensed):
    said, code, err = verdict_of(tmp_path, capsys, "old", "old", "--licence", str(licensed), about="eye")
    assert (said, code) == ("ask the user", 4) and not re.search(r"\b(old|said)\b", err)


def test_verdict_needs_both_orders_and_a_checked_licence(tmp_path, capsys, stills, licensed):
    lic = str(licensed)
    assert verdict_of(tmp_path, capsys, "new", "new", "--licence", lic)[:2] == ("new", 0)
    assert verdict_of(tmp_path, capsys, "old", "old", "--licence", lic)[:2] == ("old", 1)
    assert verdict_of(tmp_path, capsys, "new", "old", "--licence", lic)[:2] == ("undecided", 3)
    (tmp_path / "pair" / "set2" / "j.json").unlink()
    with pytest.raises(judge.Refused, match="both orders: set2/j.json is missing"):
        judge.verdict(tmp_path / "pair", "j", licensed)
    assert sorted(p.name for p in (tmp_path / "pair" / "set1").iterdir()) == ["01-first.png", "01-second.png", "j.json"]


def test_the_kind_is_the_pairs_and_a_kind_without_licence_goes_to_the_user(tmp_path, capsys, stills, licensed):
    said, code, err = verdict_of(tmp_path, capsys, "new", "new", "--licence", str(licensed), about="eye")
    assert (said, code) == ("ask the user", 4) and "licence (try 1) does not cover eye: not enough picks yet" in err


def test_a_hand_written_or_edited_licence_is_refused(tmp_path, capsys, stills, licensed):
    hand = tmp_path / "hand.json"
    hand.write_text(json.dumps({"judge": "j", "kinds": {"look": {"licence": True}}}))
    said, code, err = verdict_of(tmp_path, capsys, "new", "new", "--licence", str(hand))
    assert said != "new" and code == 2 and "not a licence" in err
    lic = json.loads(licensed.read_text())
    lic["kinds"]["eye"] = {**lic["kinds"]["eye"], "licence": True}
    hand.write_text(json.dumps(lic))
    said, code, err = verdict_of(tmp_path, capsys, "new", "new", "--licence", str(hand), about="eye")
    assert code == 2 and "was never scored" in err
    lic["kinds"] = [1, 2]
    hand.write_text(json.dumps(lic))
    assert verdict_of(tmp_path, capsys, "new", "new", "--licence", str(hand), about="eye")[1] == 2


def test_a_licence_copied_to_another_judge_that_was_never_scored_is_refused(tmp_path, capsys, stills, licensed):
    answer(tmp_path / "blind", "k", user_side)  # k answered the same sets, and was never scored
    lic = json.loads(licensed.read_text())
    lic["judge"] = "k"
    lic["answers_sha256"] = {s: judge.sha(tmp_path / "blind" / s / "k.json") for s in ("set1", "set2")}
    forged = tmp_path / "k.licence.json"
    forged.write_text(json.dumps(lic))
    judge.pair(tmp_path / "old", tmp_path / "new", 3, None, tmp_path / "pair", "look")
    put_answers(tmp_path / "pair", "k", "new", "new")
    with pytest.raises(SystemExit) as e:
        make.main(["judge", "verdict", str(tmp_path / "pair"), "k", "--licence", str(forged)])
    err = capsys.readouterr().err
    assert e.value.code == 2 and "was never scored" in err


def test_every_verdict_leaves_a_line_in_the_picks_folder(tmp_path, capsys, stills, licensed):
    assert verdict_of(tmp_path, capsys, "new", "new", "--licence", str(licensed))[:2] == ("new", 0)
    line = json.loads((tmp_path / "picks" / judge.VERDICTS_LOG).read_text().splitlines()[-1])
    assert line["judge"] == "j" and line["about"] == "look" and line["printed"] == "new"
    assert line["pair"] == {"old": judge.sha(tmp_path / "pair" / "set1" / (
        "01-first.png" if json.loads((tmp_path / "pair" / "key.json").read_text())["pairs"]["01"]["set1_first"] == "old"
        else "01-second.png")), "new": line["pair"]["new"]}
    assert line["licence"]["tries"] == 1 and line["licence"]["sha256"] == judge.sha(licensed) and line["time"]
    assert set(line["answers_sha256"]) == {"set1", "set2"}
    said, code, err = verdict_of(tmp_path, capsys, "new", "new", "--picks", str(tmp_path / "picks"))
    assert (said, code) == ("ask the user", 4) and "answers on this look pair are sealed" in err
    line = json.loads((tmp_path / "picks" / judge.VERDICTS_LOG).read_text().splitlines()[-1])
    assert line["licence"] is None and line["printed"] == "ask the user"
    assert len((tmp_path / "picks" / judge.VERDICTS_LOG).read_text().splitlines()) == 2


def test_tries_cost_the_luck_limit_is_divided_by_the_scorings_of_that_kind(tmp_path, capsys):
    picks(tmp_path / "picks", ["a", "b"] * 6, about="look")
    for t, name in ((1, "j"), (2, "k")):
        judge.blind(tmp_path / "picks", tmp_path / f"blind{t}", seed=t)
        answer(tmp_path / f"blind{t}", name, user_side)
        judge.score(tmp_path / "picks", tmp_path / f"blind{t}", name)
    printed = capsys.readouterr().out
    first, second = (json.loads((tmp_path / f"blind{t}" / f"{n}.licence.json").read_text())["kinds"]["look"]
                     for t, n in ((1, "j"), (2, "k")))
    assert first["licence"] and first["tries"] == 1
    assert not second["licence"] and second["tries"] == 2 and "over 2 tries of this kind" in second["why"]
    assert "(try 2, under 0.50%)" in printed
    assert judge.needed(12, 2) is None and judge.needed(20, 2) == 19


def test_a_licence_whose_answers_or_picks_changed_is_refused(tmp_path, capsys, stills, licensed):
    answers = tmp_path / "blind" / "set2" / "j.json"
    kept = answers.read_text()
    answers.write_text(kept.replace("first", "x"))
    assert verdict_of(tmp_path, capsys, "new", "new", "--licence", str(licensed))[1] == 2
    answers.write_text(kept)
    f = tmp_path / "picks" / "picks.json"
    f.write_text(f.read_text() + " ")
    said, code, err = verdict_of(tmp_path, capsys, "new", "new", "--licence", str(licensed))
    assert code == 2 and "is not the picks" in err


def test_score_refuses_picks_changed_after_blind(tmp_path, capsys):
    f = picks(tmp_path / "picks", ["a", "b"] * 3)
    judge.blind(f, tmp_path / "blind")
    answer(tmp_path / "blind", "j", user_side)
    f.write_text(f.read_text().replace('"choice": "a"', '"choice": "X"').replace('"choice": "b"', '"choice": "a"')
                 .replace('"choice": "X"', '"choice": "b"'))
    with pytest.raises(judge.Refused, match="has changed since these sets were made"):
        judge.score(f, tmp_path / "blind", "j")


def test_one_scoring_per_judge_and_set_and_every_scoring_is_logged(tmp_path, capsys):
    picks(tmp_path / "picks", ["a", "b"] * 6)
    judge.blind(tmp_path / "picks", tmp_path / "blind")
    answer(tmp_path / "blind", "j", user_side)
    run_score(tmp_path, capsys)
    printed, _ = run_score(tmp_path, capsys)  # the same answers again: the same table, no new scoring
    assert "scorings in this picks folder: 1, of this set: 1; this is try 1" in printed
    answer(tmp_path / "blind", "j", lambda c, f, s, nn: "first" if nn == "01" else user_side(c, f, s, nn))
    with pytest.raises(judge.Refused, match="scored on .* already and its answers have changed"):
        judge.score(tmp_path / "picks", tmp_path / "blind", "j")
    printed, _ = run_score(tmp_path, capsys, name="k")
    assert "scorings in this picks folder: 2, of this set: 2; this is try 2" in printed
    log = [json.loads(x) for x in (tmp_path / "picks" / judge.LOG).read_text().splitlines()]
    assert [e["judge"] for e in log] == ["j", "k"] and log[0]["seed"] == 1 and set(log[0]["answers_sha256"]) == {"set1", "set2"}
    assert log[0]["kinds"]["eye"] == {"decided": 12, "both": 12, "against": 0, "licence": True, "tries": 1}
    assert log[1]["kinds"]["eye"]["tries"] == 2  # k's scoring of eye is the second try at these picks


def test_luck_is_exact_and_decides_how_many_must_agree():
    assert round(judge.luck(11, 12), 4) == 0.0540 and round(judge.luck(12, 14), 4) == 0.1053
    assert [judge.needed(n) for n in (11, 12, 14, 20, 60)] == [None, 12, 14, 19, 51]
    assert all(judge.luck(judge.needed(n), n) < judge.LUCK for n in range(12, 80))


def test_unsure_picks_and_repeated_images_do_not_count_toward_a_licence(tmp_path, capsys):
    f = picks(tmp_path / "picks", ["a", "b"] * 7, sure=[True] * 12 + [False] * 2)
    raw = json.loads(f.read_text())
    raw[1].update(a=raw[0]["a"], b=raw[0]["b"], choice=raw[0]["choice"])  # p02 is p01's images again
    f.write_text(json.dumps(raw))
    judge.blind(f, tmp_path / "blind")
    answer(tmp_path / "blind", "j", user_side)
    printed, lic = run_score(tmp_path, capsys)
    assert lic["kinds"]["eye"]["decided"] == 11 and not lic["kinds"]["eye"]["licence"]
    assert "the same images as an earlier pick: 1" in printed and "unsure picks (not counted toward a licence): both 2/2" in printed


@pytest.mark.parametrize("field, value, says", [
    ("id", 7, "id 7 is not a non-empty string"), ("id", "", "is not a non-empty string"), ("id", "p02", "is used twice"),
    ("a", None, "a None is not a file name"), ("b", "gone.png", "names no file"), ("choice", "A", "choice 'A'"),
    ("about", "colour", "about 'colour'"), ("round", "2", "round '2' is not a whole number"),
    ("round", None, "round None"), ("round", True, "round True"), ("round", 0, "round 0 is not a whole number from 1"),
    ("sure", "yes", "sure 'yes'"), ("b", "p01-a.png", "is the same image as a"),
    ("b", "copy-of-a.png", "is the same image as a"), ("a", "../outside.png", "leaves the picks folder"),
    ("a", "x" * 300 + ".png", "is not a file name this system can open"),
    ("judges", [], "judges [] is not what film judge add writes"),
    ("judges", {"j": {"set1": "old", "set2": "b", "set1_first": "a"}}, "is not what film judge add writes")])
def test_picks_are_checked_field_by_field(tmp_path, field, value, says):
    f = picks(tmp_path / "picks", ["a", "b"])
    (tmp_path / "picks" / "copy-of-a.png").write_bytes((tmp_path / "picks" / "p01-a.png").read_bytes())
    (tmp_path / "outside.png").write_bytes(png((1, 2, 3)))
    raw = json.loads(f.read_text())
    raw[0][field] = value
    f.write_text(json.dumps(raw))
    with pytest.raises(judge.Refused, match=re.escape(says)):
        judge.load_picks(f)


@pytest.mark.parametrize("harm", ["truncated log", "long name", "deep brackets", "picks a folder", "long out"])
def test_broken_files_are_refused_plainly_never_a_traceback(tmp_path, capsys, harm):
    f = picks(tmp_path / "picks", ["a", "b"])
    judge.blind(f, tmp_path / "blind")
    answer(tmp_path / "blind", "j", user_side)
    args = ["score", str(tmp_path / "picks"), str(tmp_path / "blind"), "j"]
    if harm == "truncated log":
        (tmp_path / "picks" / judge.LOG).write_text('{"judge": "j", "kin')
    elif harm == "long name":
        args[1] = str(tmp_path / ("p" * 300))
    elif harm == "deep brackets":
        f.write_text("[" * 100000)
    elif harm == "picks a folder":
        f.unlink()
        f.mkdir()
    else:
        args = ["blind", str(f), "--out", str(tmp_path / ("o" * 300))]
    with pytest.raises(SystemExit) as e:
        make.main(["judge", *args])
    err = capsys.readouterr().err
    assert e.value.code == 2 and err.startswith("film: ") and "Traceback" not in err


def test_blind_refuses_a_pick_whose_images_are_different_kinds_of_file(tmp_path):
    f = picks(tmp_path / "picks", ["a", "b"])
    (tmp_path / "picks" / "p01-b.jpg").write_bytes(b"jpeg")
    f.write_text(f.read_text().replace("p01-b.png", "p01-b.jpg"))
    with pytest.raises(judge.Refused, match="different kinds of file"):
        judge.blind(f, tmp_path / "blind")


def test_an_answer_numbered_without_its_zero_gets_a_hint(tmp_path, capsys):
    picks(tmp_path / "picks", ["a", "b"])
    judge.blind(tmp_path / "picks", tmp_path / "blind")
    answer(tmp_path / "blind", "j", user_side)
    got = json.loads((tmp_path / "blind" / "set1" / "j.json").read_text())
    got["1"] = got.pop("01")
    (tmp_path / "blind" / "set1" / "j.json").write_text(json.dumps(got))
    printed, _ = run_score(tmp_path, capsys)
    assert "set1: no answer (there is one under '1': the numbers are written '01')" in printed


def test_add_grows_the_picks_and_a_second_blind_includes_the_new_pair(tmp_path, capsys, stills):
    f = picks(tmp_path / "picks", ["a", "b"], rounds=[1, 2])
    judge.pair(tmp_path / "old", tmp_path / "new", 3, None, tmp_path / "pair", "look")
    judge.add(f, tmp_path / "pair", "b", None, True, "calmer", new_round=True)
    got = json.loads(f.read_text())
    assert len(got) == 3 and {k: v for k, v in got[-1].items() if k != "from"} == {
        "id": "p03", "a": "p03-a.png", "b": "p03-b.png", "choice": "b", "about": "look", "round": 3, "sure": False,
        "note": "calmer"}
    assert got[-1]["from"]["by"].startswith("film judge add") and got[-1]["from"]["new"] == str((tmp_path / "new").resolve())
    assert (tmp_path / "picks" / "p03-a.png").read_bytes() == png((0, 0, 0))
    assert (tmp_path / "picks" / "p03-b.png").read_bytes() == png((255, 255, 255))
    with pytest.raises(judge.Refused, match="already has this pair as p03"):
        judge.add(f, tmp_path / "pair", "b", None, False, "", False)
    with pytest.raises(judge.Refused, match="is about look, not eye"):
        judge.add(f, tmp_path / "pair", "b", "eye", False, "", False)
    judge.blind(f, tmp_path / "blind")
    key = json.loads((tmp_path / "blind" / "key.json").read_text())
    assert sorted(e["id"] for e in key["pairs"].values()) == ["p01", "p02", "p03"]


@pytest.fixture
def films(monkeypatch):
    """film still, replaced: folder oldK or newK has a still of its own colour."""
    monkeypatch.setattr(make, "still", lambda root, s, at, out: out.write_bytes(
        png((int(root.name[3:]), 0 if root.name.startswith("old") else 255, 9))))


def put_answers(out, name, x, y):
    """A judge's answers on a pair: the side it picked in set1 and in set2."""
    first = json.loads((out / "key.json").read_text())["pairs"]["01"]["set1_first"]
    for s, want in (("set1", x), ("set2", y)):
        shown = first if s == "set1" else judge.OTHER[first]
        (out / s / f"{name}.json").write_text(json.dumps({"01": {"pick": "first" if want == shown else "second"}}))


def polish(tmp_path, k, choice, x=None, y=None, new_round=False, late=False, sealed=True):
    """Pair k put to the user; the judge j answered before the user picked, sealed by a verdict (or after, when
    late; or before, unsealed)."""
    out = tmp_path / f"pair{k}"
    judge.pair(tmp_path / f"old{k}", tmp_path / f"new{k}", 1, None, out, "look")
    if x and not late:
        put_answers(out, "j", x, y)
        if sealed:
            judge.verdict(out, "j", picks=tmp_path / "picks")
    judge.add(tmp_path / "picks", out, choice, None, False, "", new_round)
    if x and late:
        put_answers(out, "j", x, y)


def test_a_judge_is_scored_on_the_answers_it_gave_before_the_user_picked(tmp_path, capsys, films):
    picks(tmp_path / "picks", ["a", "b"])  # round 1, from an earlier sitting, never answered by j
    polish(tmp_path, 1, "b", "new", "new", new_round=True)  # on the user's side in both orders
    polish(tmp_path, 2, "a", "new", "new")  # against the user in both
    polish(tmp_path, 3, "b", "new", "old")  # split: decided by place
    got = json.loads((tmp_path / "picks" / "picks.json").read_text())
    kept = got[2]["judges"]["j"]
    assert (kept["set1"], kept["set2"]) == ("b", "b") and kept["sealed"] <= kept["added"]
    with pytest.raises(SystemExit) as e:
        make.main(["judge", "score", str(tmp_path / "picks"), "j", "--round", "2"])
    printed = capsys.readouterr().out
    assert e.value.code == 0
    assert "judge j: 3 pairs the user decided, of 3 in round 2" in printed  # those three, not round 1's
    assert "user's side in set1          2/3 67%" in printed and "user's side in set2          1/3 33%" in printed
    assert "user's side in both orders   1/3 33%" in printed and "against the user in both     1/3 33%" in printed
    assert "same picture in both orders  2/3 67%" in printed and "missing or unreadable: 0" in printed
    lic = json.loads((tmp_path / "picks" / "j.round-2.licence.json").read_text())
    assert lic["source"].startswith("answers given on pairs before the user picked") and lic["round"] == 2
    assert json.loads((tmp_path / "picks" / judge.LOG).read_text().splitlines()[-1])["round"] == 2


def test_answers_count_only_if_a_verdict_sealed_them_before_the_pick(tmp_path, capsys, films):
    picks(tmp_path / "picks", ["a"])
    polish(tmp_path, 1, "b", "new", "new", new_round=True, sealed=False)  # written as the pick is made, never sealed
    polish(tmp_path, 2, "b", "new", "new")
    got = json.loads((tmp_path / "picks" / "picks.json").read_text())
    assert got[1]["judges"]["j"]["set1"] is None and "sealed" not in got[1]["judges"]["j"]
    judge.score(tmp_path / "picks", None, "j", 2)
    printed = capsys.readouterr().out
    assert "answers sealed by verdict before their pick: 1 of 2" in printed
    assert "p02: no answer from j recorded (answered, but not sealed by `film judge verdict` before the pick)" in printed
    assert "user's side in both orders   1/2 50%" in printed


def test_a_licence_is_earned_across_rounds_on_every_sealed_answer(tmp_path, capsys, films):
    picks(tmp_path / "picks", ["a", "b"])  # an earlier sitting the judge never answered: not counted, not missing
    for k in range(1, 13):  # three polishes of four pairs, each its own round
        polish(tmp_path, k, "ab"[k % 2], *(["new", "new"] if k % 2 else ["old", "old"]), new_round=k in (1, 5, 9))
    judge.score(tmp_path / "picks", None, "j", 3)
    assert "of 4 in round 3" in capsys.readouterr().out
    with pytest.raises(SystemExit) as e:
        make.main(["judge", "score", str(tmp_path / "picks"), "j"])
    printed = capsys.readouterr().out
    assert e.value.code == 0 and "judge j: 12 pairs the user decided, of 12 in all rounds (3 rounds: 2, 3, 4)" in printed
    assert "covers 3 rounds: 2, 3, 4" in printed and "missing or unreadable: 0" in printed
    lic = tmp_path / "picks" / "j.licence.json"
    got = json.loads(lic.read_text())
    assert got["rounds"] == [2, 3, 4] and got["round"] is None and got["kinds"]["look"]["licence"]
    assert got["kinds"]["look"]["tries"] == 1
    # the next polish: the licence decides, the verdict seals, the user's pick grows the picks
    judge.pair(tmp_path / "old13", tmp_path / "new13", 1, None, tmp_path / "pair13", "look")
    put_answers(tmp_path / "pair13", "j", "new", "new")
    assert judge.verdict(tmp_path / "pair13", "j", lic) == 0
    judge.add(tmp_path / "picks", tmp_path / "pair13", "b", None, False, "", True)
    with pytest.raises(judge.Refused, match="is not the picks"):  # the picks grew: the old licence is spent
        judge.verdict(tmp_path / "pair13", "j", lic)
    judge.score(tmp_path / "picks", None, "j")  # a grown set of picks: its first try, not the third
    printed = capsys.readouterr().out
    assert "13 pairs the user decided" in printed and "(try 1, under 1.00%)" in printed and "try 2" not in printed
    assert json.loads(lic.read_text())["kinds"]["look"]["tries"] == 1


def test_the_pair_key_keeps_what_the_film_folders_will_not(tmp_path, films):
    (tmp_path / "old1").mkdir()
    (tmp_path / "old1" / "request.txt").write_text("How a hash table handles collisions\n")
    (tmp_path / "old1" / "ch1.txt").write_text("B One.\nS First one.\n> hold\nS A *collision* is two keys in one slot.\n")
    judge.pair(tmp_path / "old1", tmp_path / "new1", 2, None, tmp_path / "pair", "look")
    key = json.loads((tmp_path / "pair" / "key.json").read_text())
    assert key["films"]["old"] == {"request": "How a hash table handles collisions", "title": None,
                                   "sentence_words": "A collision is two keys in one slot."}
    assert key["films"]["new"] == {"request": None, "title": None, "sentence_words": None}
    assert set(key["stills"]) == {"old", "new"} and "path only" in key["folders"]


def test_answers_written_after_add_do_not_count(tmp_path, capsys, films):
    picks(tmp_path / "picks", ["a"])
    polish(tmp_path, 1, "b", "new", "new", new_round=True, late=True)
    judge.score(tmp_path / "picks", None, "j", 2)
    printed = capsys.readouterr().out
    assert "user's side in both orders   0/1 0%" in printed
    assert "p02: no answer from j recorded (none when the user picked)" in printed


def test_a_licence_earned_on_recorded_answers_passes_verdict_under_the_same_checks(tmp_path, capsys, films):
    picks(tmp_path / "picks", ["a"])
    for k in range(1, 13):
        polish(tmp_path, k, "ab"[k % 2], *(["new", "new"] if k % 2 else ["old", "old"]), new_round=k == 1)
    judge.score(tmp_path / "picks", None, "j", 2)
    lic = tmp_path / "picks" / "j.round-2.licence.json"
    assert json.loads(lic.read_text())["kinds"]["look"]["licence"]
    judge.pair(tmp_path / "old13", tmp_path / "new13", 1, None, tmp_path / "pair13", "look")
    put_answers(tmp_path / "pair13", "j", "new", "new")
    assert judge.verdict(tmp_path / "pair13", "j", lic) == 0
    raw = json.loads((tmp_path / "picks" / "picks.json").read_text())
    raw[1]["judges"]["j"]["set2"] = judge.OTHER[raw[1]["judges"]["j"]["set2"]]
    (tmp_path / "picks" / "picks.json").write_text(json.dumps(raw))
    with pytest.raises(judge.Refused, match="is not the picks"):
        judge.verdict(tmp_path / "pair13", "j", lic)


def test_add_refuses_a_missing_folder_and_the_same_pair_the_other_way_round(tmp_path, stills):
    judge.pair(tmp_path / "old", tmp_path / "new", 3, None, tmp_path / "pair", "look")
    with pytest.raises(judge.Refused, match="there is no picks folder"):
        judge.add(tmp_path / "nowhere", tmp_path / "pair", "a", None, False, "", False)
    assert not (tmp_path / "nowhere").exists()
    (tmp_path / "picks").mkdir()
    (tmp_path / "picks" / "p01-a.png").write_bytes(png((255, 255, 255)))
    (tmp_path / "picks" / "p01-b.png").write_bytes(png((0, 0, 0)))
    (tmp_path / "picks" / "picks.json").write_text(json.dumps(
        [{"id": "p01", "a": "p01-a.png", "b": "p01-b.png", "choice": "a"}]))
    with pytest.raises(judge.Refused, match="old and new the other way round"):
        judge.add(tmp_path / "picks", tmp_path / "pair", "b", None, False, "", False)
