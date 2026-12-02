"""`bin/film score`: lint's findings and measured numbers in eight dimensions, and a round compared with a baseline,
on the fixture films with the steady synthetic voice."""
from __future__ import annotations

import inspect
import json
import re

import pytest

from film import checked, lint, make, score
from test_polish import copy, edit, voice  # noqa: F401  (voice: the pool replaced by a steady synthetic one)


def cli(argv, capsys):
    with pytest.raises(SystemExit) as e:
        make.main(["score", *map(str, argv)])
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


def test_the_table_places_every_rule_of_lint_and_checked_in_one_dimension():
    said = set(re.findall(r'Finding\(.*?"(\w+)"', inspect.getsource(lint), re.S))  # every rule lint can report
    told = set(re.findall(r'(?:out\.append\(\(|return \[\()[^\n]*?"(\w+)"', inspect.getsource(checked)))
    assert told <= set(checked.NAMES)
    assert said | set(checked.NAMES) == set(score.RULES)
    assert {d for d, _ in score.RULES.values()} <= set(score.DIMENSIONS)
    assert all(d in score.DIMENSIONS for d, *_ in score.NUMBERS.values())
    assert list(score.DIMENSIONS) == ["eye", "sync", "voice", "breath", "picture", "real", "clean", "look"]
    stand_ins = lambda text: [m.group(0) for m in score.STAND_IN.finditer(text)]
    assert stand_ins("Item 2, doc1, Part #3, thing A") == ["Item 2", "doc1", "Part #3", "thing A"]
    assert stand_ins("Items on loan, a record I keep, part of it, step 2") == []


def test_a_film_with_a_figure_is_scored_with_its_texts(tmp_path, voice):
    import test_figure as F
    film = tmp_path / "tcp"
    (film / "cast").mkdir(parents=True)
    (film / "plan.txt").write_text(F.TCP_PLAN)
    (film / "ch1.txt").write_text(F.TCP)
    (film / "cast" / "handshake.svg").write_text(F.SVG["handshake"])
    (film / "cast" / "card.txt").write_text(F.CARD)
    c = score.card(film)
    assert c["dimensions"]["look"]["hard"] == 1 and c["dimensions"]["real"]["numbers"] == {"stand-ins": 0}


def test_a_card_is_the_same_twice_and_lint_prints_what_it_did(tmp_path, voice, capsys):
    film = copy(tmp_path, "closure")
    first, again = cli([film, "--json"], capsys), cli([film, "--json"], capsys)
    assert first == again and first[0] == 0
    c = json.loads(first[1])
    assert list(c["dimensions"]) == list(score.DIMENSIONS)
    found = [f for d in c["dimensions"].values() for f in d["findings"]]
    assert sorted(map(json.dumps, found)) == sorted(map(json.dumps, lint.lint(film)))
    text = cli([film], capsys)[1].splitlines()
    assert [x.split()[0] for x in text[:8]] == list(score.DIMENSIONS)
    assert all(f"{d}: not seen: {why}" in text for d, why in score.DIMENSIONS.items())


def test_against_its_own_save_every_dimension_is_the_same(tmp_path, voice, capsys):
    film, base = copy(tmp_path, "closure"), tmp_path / "base.json"
    assert cli([film, "--save", base], capsys)[0] == 0
    code, out, _ = cli([film, "--against", base], capsys)
    assert code == 0 and list(_verdicts(out).values()) == ["same"] * 8


def _verdicts(out):
    return {v.split()[0]: v.split()[1].rstrip(":") for v in out.split("\nagainst ")[-1].splitlines()[1:]}


def test_a_finding_added_is_worse_and_exits_1_and_one_removed_is_better(tmp_path, voice, capsys):
    film, base = copy(tmp_path, "closure"), tmp_path / "base.json"
    as_made = (film / "ch1.txt").read_text()
    fixed = lambda: edit(film / "ch1.txt", "> inner_function.backpack @backpack", "> inner_function.backpack")
    fixed()  # the field said last is lint's `read` finding (test_lint)
    cli([film, "--save", base], capsys)
    (film / "ch1.txt").write_text(as_made)
    code, out, _ = cli([film, "--against", base], capsys)
    assert code == 1 and _verdicts(out)["eye"] == "worse" and "hard 0 -> 1" in out
    cli([film, "--save", base], capsys)
    fixed()
    code, out, _ = cli([film, "--against", base], capsys)
    assert _verdicts(out)["eye"] == "better" and "hard 1 -> 0" in out


def test_a_baseline_made_with_another_set_of_rules_is_refused(tmp_path, voice, capsys):
    film, base = copy(tmp_path, "tcp"), tmp_path / "base.json"
    cli([film, "--save", base], capsys)
    c = json.loads(base.read_text())
    del c["made with"]["rules"]["read"]
    base.write_text(json.dumps(c))
    code, out, err = cli([film, "--against", base], capsys)
    assert code == 2 and out == "" and "save a new baseline" in err
