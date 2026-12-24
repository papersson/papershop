"""`bin/film score`: lint's findings and measured numbers in eight dimensions, what the film shows, and a round
compared with a baseline, on the fixture films with the steady synthetic voice."""
from __future__ import annotations

import ast
import inspect
import json
from typing import assert_never

import pytest

from film import checked, lint, make, score
from film.direction import (
    DiagramId,
    Dim,
    Direction,
    Draw,
    Exit,
    Hide,
    Hold,
    Home,
    InstanceName,
    Light,
    LightInDiagram,
    Link,
    Mark,
    MemberId,
    Move,
    MoveInDiagram,
    PartName,
    Pose,
    PoseName,
    Show,
    Target,
    Tint,
    Type,
    Write,
)
from test_polish import copy, edit, voice  # noqa: F401  (voice: the pool replaced by a steady synthetic one)


def cli(argv, capsys):
    with pytest.raises(SystemExit) as e:
        make.main(["score", *map(str, argv)])
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


def _verdicts(out):
    return {v.split()[0]: v.split()[1].rstrip(":") for v in out.split("\nagainst ")[-1].splitlines()[1:10]}


def rule_names(source: str, tuples: bool = False) -> set[str]:
    """Every rule name a module reports, read where it is reported: lint's `Finding(…, rule, …)` or
    `{…, "rule": rule, …}`, checked's `(sentence, t, rule, who, says, fix)`. A name that is not written there, as a
    string, fails."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if not tuples and isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Finding":
            arg = node.args[2] if len(node.args) > 2 else next((k.value for k in node.keywords if k.arg == "rule"), None)
        elif not tuples and isinstance(node, ast.Dict) and "rule" in (
                keys := [k.value if isinstance(k, ast.Constant) else None for k in node.keys]):
            arg = node.values[keys.index("rule")]
            if isinstance(arg, ast.Attribute) and arg.attr == "rule":  # a Finding passed on: read where it was made
                continue
        elif tuples and isinstance(node, ast.Tuple) and len(node.elts) == 6:
            arg = node.elts[2]
        else:
            continue
        assert isinstance(arg, ast.Constant) and isinstance(arg.value, str), \
            f"line {node.lineno}: a rule reported under a name that is not written there"
        names.add(arg.value)
    return names


def test_the_table_places_every_rule_of_lint_and_checked_in_one_dimension():
    # Left out: `measured` passes on what checked reports, read below; `refused_findings` lists chapters that could
    # not be built, which score.card never reads.
    source = inspect.getsource(lint)
    for apart in (lint.measured, lint.refused_findings):
        source = source.replace(inspect.getsource(apart), "")
    said = rule_names(source)
    told = set().union(*(rule_names(inspect.getsource(rule), tuples=True) for rule in checked.RULES))
    assert told == set(checked.NAMES) and said | told == set(score.RULES)
    assert {d for d, _ in score.RULES.values()} <= set(score.DIMENSIONS)
    assert all(d in score.DIMENSIONS for d, *_ in score.NUMBERS.values())
    assert list(score.DIMENSIONS) == ["eye", "sync", "voice", "breath", "picture", "real", "clean", "look"]
    with pytest.raises(AssertionError):  # a rule whose name is not written where it is reported is not read past
        rule_names('def jitter(s):\n    name = "jitter"\n    return [Finding(0, 0.0, name, name, name)]')
    with pytest.raises(AssertionError):
        rule_names('def jitter(s):\n    name = "jitter"\n    return [{"rule": name}]')


def test_every_rule_name_the_fixture_films_bring_out_is_placed(tmp_path, voice):
    """Reading the source misses a rule reported another way (an alias, a list, a starred tuple), so every rule set
    is also run over every fixture film. And `score.card` itself refuses, at run time, a finding whose rule the
    table does not place."""
    from test_polish import FIXTURES
    for plan in sorted(FIXTURES.glob("*/plan.txt")):
        film = copy(tmp_path, plan.parent.name)
        assert {f["rule"] for f in lint.lint(film)} <= set(score.RULES), film.name


def test_stand_ins_in_their_common_forms_and_not_real_names():
    found = lambda text: [m.group(0) for m in score.STAND_IN.finditer(text)]
    assert found("Item 2, doc1, Part #3, thing A, item one, Doc-2, Item-2, node_3") == \
        ["Item 2", "doc1", "Part #3", "thing A", "item one", "Doc-2", "Item-2", "node_3"]
    assert found("Items on loan, a record I keep, part of it, node_modules, sampled at 44 kHz, step 2, someone") == []


def test_a_film_with_a_figure_is_scored_with_its_texts(tmp_path, voice):
    import test_figure as F
    film = tmp_path / "tcp"
    (film / "cast").mkdir(parents=True)
    (film / "plan.txt").write_text(F.TCP_PLAN)
    (film / "ch1.txt").write_text(F.TCP)
    (film / "cast" / "handshake.svg").write_text(F.SVG["handshake"])
    (film / "cast" / "card.txt").write_text(F.CARD)
    c = score.card(film)
    assert c["dimensions"]["look"]["hard"] == 1 and c["dimensions"]["real"]["numbers"] == {}
    assert c["dimensions"]["real"]["possible stand-ins"] == []
    assert c["shown"]["things"] > len(c["shown"]) and c["shown"]["texts"] > 0


def _figure_film(tmp_path):
    import test_figure as F
    film = tmp_path / "tcp"
    (film / "cast").mkdir(parents=True)
    (film / "plan.txt").write_text(F.TCP_PLAN)
    (film / "ch1.txt").write_text(F.TCP)
    (film / "cast" / "handshake.svg").write_text(F.SVG["handshake"])
    (film / "cast" / "card.txt").write_text(F.CARD)
    return film


def test_a_figures_texts_and_values_count_as_a_stage_members_do(tmp_path, voice):
    film = _figure_film(tmp_path)
    seens = lint.seen(film)
    said = score.values(seens)  # a write, and a text hidden until a show brings it, are values like a member's
    assert {"next=101", "connected", "SYN seq=100", "three-way handshake"} <= said and "client" not in said
    assert "client" in set(score._texts(seens))  # drawn shown: a text on screen, not a value
    assert score.smallest_text(seens) == 36  # the figure's own "example.com" and "SYN", at their size on the frame
    small = film / "cast" / "handshake.svg"
    small.write_text(small.read_text().replace('font-size="44" font-weight="600" text-anchor="middle">client',
                                               'font-size="35" font-weight="600" text-anchor="middle">client'))
    assert score.smallest_text(lint.seen(film)) == 35


def _is_look_for(c: Direction, part: str) -> bool:
    match c:
        case LightInDiagram(parts=parts):
            return parts == (part,)
        case (
            Pose() | Light() | Move() | Link() | Exit() | Type() | Mark() | Hold()
            | Show() | Hide() | Dim() | Draw() | MoveInDiagram() | Tint() | Write()
        ):
            return False
        case _ as never:
            assert_never(never)


def test_a_figures_parts_at_full_strength_count_and_a_look_quiets_them(tmp_path, voice):
    film = _figure_film(tmp_path)
    s = lint.seen(film)[0]
    k = next(k for k, x in enumerate(s.ch.sentences) if any(_is_look_for(c, "synack_label") for c in x.changes))
    at = lambda k: s.tl.sentences[k][0] + 0.8 * (s.tl.sentences[k][1] - s.tl.sentences[k][0])
    assert 1 <= score._figure_lit(s, at(k)) < score._figure_lit(s, at(k - 1))
    assert score.most_lit([s]) >= max(score._figure_lit(s, at(j)) for j in range(len(s.ch.sentences)))


def test_words_are_counted_as_spoken():
    from types import SimpleNamespace as N
    film = N(ch=N(sentences=[N(text="You type www.example.com, but the page doesn't load.")]))
    assert score.longest_sentence([film]) == 8


def test_what_is_shown_is_held_to_the_first_card_too(tmp_path, voice, capsys):
    film = copy(tmp_path, "closure")

    def cut_twice(c):  # two changes cut, one a round, each against a latest card that already lacked it
        first = json.loads(json.dumps(c))
        first["shown"]["changes"] += 2
        c["history"] = [{"card": first, "why": "the sketch as made"}]
    base = _base(tmp_path, film, capsys, cut_twice)
    code, out, _ = cli([film, "--against", base], capsys)
    assert code == 1 and _verdicts(out)["shown"] == "same" and "since the first card: shows less: changes" in out
    assert cli([film, "--against", base, "--cut", "changes: two repeated boxes cut"], capsys)[0] == 0


def test_a_card_is_the_same_twice_and_holds_what_lint_found(tmp_path, voice, capsys):
    film = copy(tmp_path, "closure")
    first, again = cli([film, "--json"], capsys), cli([film, "--json"], capsys)
    assert first == again and first[0] == 0
    c = json.loads(first[1])
    assert list(c["dimensions"]) == list(score.DIMENSIONS) and c["film"] == score.film_of(film)
    found = [f for d in c["dimensions"].values() for f in d["findings"]]
    assert sorted(map(json.dumps, found)) == sorted(map(json.dumps, lint.lint(film)))
    text = cli([film], capsys)[1].splitlines()
    assert [x.split()[0] for x in text[:9]] == [*score.DIMENSIONS, "shown"]
    assert all(f"{d}: not seen: {why}" in text for d, why in score.DIMENSIONS.items())


def test_against_its_own_save_everything_is_the_same(tmp_path, voice, capsys):
    film, base = copy(tmp_path, "closure"), tmp_path / "base.json"
    assert cli([film, "--save", base], capsys)[0] == 0
    code, out, _ = cli([film, "--against", base], capsys)
    assert code == 0 and list(_verdicts(out).values()) == ["same"] * 9


def test_a_finding_added_is_worse_and_exits_1_and_one_removed_is_better(tmp_path, voice, capsys):
    film, base = copy(tmp_path, "closure"), tmp_path / "base.json"
    as_made = (film / "ch1.txt").read_text()
    fixed = lambda: edit(film / "ch1.txt", "> inner_function.backpack @backpack", "> inner_function.backpack")
    fixed()  # the field said last is lint's `read` finding (test_lint)
    cli([film, "--save", base], capsys)
    (film / "ch1.txt").write_text(as_made)
    code, out, _ = cli([film, "--against", base], capsys)
    assert code == 1 and _verdicts(out)["eye"] == "worse" and "hard 0 -> 1" in out
    base = tmp_path / "sketch.json"
    cli([film, "--save", base], capsys)
    fixed()
    code, out, _ = cli([film, "--against", base], capsys)
    assert code == 0 and _verdicts(out)["eye"] == "better" and "hard 1 -> 0" in out


def test_a_film_that_shows_less_fails_unless_the_cut_is_named(tmp_path, voice, capsys):
    film, base = copy(tmp_path, "closure"), tmp_path / "base.json"
    cli([film, "--save", base], capsys)
    edit(film / "ch1.txt", "> inner_function.backpack @backpack", "> hold")  # the payoff no longer shown
    edit(film / "ch1.txt", "> count_box.one @one", "> workshop.door")
    edit(film / "ch1.txt", "> count_box.two @two\n", "")
    code, out, _ = cli([film, "--against", base], capsys)
    assert code == 1 and _verdicts(out)["shown"] == "shows" and "changes" in out.split("shows less")[1]
    code, out, _ = cli([film, "--against", base, "--cut", "values: the count shown once"], capsys)
    assert code == 1 and "not named in a cut: changes" in out  # a cut covers only the counts it names
    for empty in (" ", "x", "changes: x", "the backpack beat said twice"):
        assert cli([film, "--against", base, "--cut", empty], capsys)[0] == 2
    saved = tmp_path / "cut.json"
    cut = "changes: the backpack beat said twice"
    code, out, _ = cli([film, "--against", base, "--cut", cut, "--save", saved], capsys)
    assert code == 0 and "cut (changes): the backpack beat said twice" in out and score.SAME in out
    assert json.loads(saved.read_text())["cut"] == cut
    tcp, base = copy(tmp_path, "tcp"), tmp_path / "tcp.json"
    cli([tcp, "--save", base], capsys)
    text = (tcp / "ch1.txt").read_text()
    (tcp / "ch1.txt").write_text("\n".join(x.split(" (")[0] + (" @" + x.split(" @")[1] if " @" in x else "")
                                           if x.startswith(">") and "(" in x else x for x in text.splitlines()) + "\n")
    code, out, _ = cli([tcp, "--against", base], capsys)
    assert code == 1 and "shows less" in out and "values" in out.split("shows less")[1]


def _base(tmp_path, film, capsys, change):
    base = tmp_path / f"base{len(list(tmp_path.glob('base*.json')))}.json"  # a new baseline each time
    cli([film, "--save", base], capsys)
    c = json.loads(base.read_text())
    change(c)
    base.write_text(json.dumps(c))
    return base


def test_a_move_under_its_step_is_the_same_and_a_lost_number_is_worse(tmp_path, voice, capsys):
    film = copy(tmp_path, "closure")
    rest = lambda c: c["dimensions"]["breath"]["numbers"].update({"rest a minute": c["dimensions"]["breath"]["numbers"]["rest a minute"] + 1e-7})
    code, out, _ = cli([film, "--against", _base(tmp_path, film, capsys, rest)], capsys)
    assert code == 0 and _verdicts(out)["breath"] == "same"
    gone = lambda c: c["dimensions"]["look"]["numbers"].update({"smallest text": None})
    code, out, _ = cli([film, "--against", _base(tmp_path, film, capsys, gone)], capsys)
    assert code == 0 and _verdicts(out)["look"] == "appeared"
    loan = copy(tmp_path, "loan")  # its words are all a window's: no smallest text on the stage
    had = lambda c: c["dimensions"]["look"]["numbers"].update({"smallest text": 40})
    code, out, _ = cli([loan, "--against", _base(tmp_path, loan, capsys, had)], capsys)
    assert code == 1 and _verdicts(out)["look"] == "worse" and "none, lost" in out


def test_a_number_is_held_to_the_first_card_so_it_cannot_drift_a_little_each_round(tmp_path, voice, capsys):
    film = copy(tmp_path, "closure")

    def drifted(c):  # saved twice, each time 0.4 s of rest a minute down, under the step of 0.5 s
        rest = lambda by: json.loads(json.dumps(c)) | {"dimensions": {**c["dimensions"], "breath": {
            **c["dimensions"]["breath"], "numbers": {**c["dimensions"]["breath"]["numbers"],
                                                     "rest a minute": c["dimensions"]["breath"]["numbers"]["rest a minute"] + by}}}}
        first = rest(0.8)
        c.update(rest(0.4), history=[{"card": first, "why": "the sketch as made"}])
    code, out, _ = cli([film, "--against", _base(tmp_path, film, capsys, drifted)], capsys)
    assert code == 1 and _verdicts(out)["breath"] == "same" and "since the first card: worse by a step or more: rest a minute" in out


def test_another_films_card_and_another_rule_set_are_refused_saying_which(tmp_path, voice, capsys):
    closure, tcp = copy(tmp_path, "closure"), copy(tmp_path, "tcp")
    base = tmp_path / "tcp.json"
    cli([tcp, "--save", base], capsys)
    code, out, err = cli([closure, "--against", base], capsys)
    assert code == 2 and out == "" and "another film" in err
    for change, says in ((lambda c: c["made with"]["rules"].pop("read"), "another rule table"),
                         (lambda c: c["made with"]["numbers"].pop("most lit"), "another number set"),
                         (lambda c: c.update(chapter=1), "another chapter")):
        code, out, err = cli([tcp, "--against", _base(tmp_path, tcp, capsys, change)], capsys)
        assert code == 2 and says in err and "save a new baseline" in err


@pytest.mark.parametrize("broken", [[], None, 3, "drop eye", "drop a number", "hard as text", "drop shown", "nan",
                                    "hard not its findings"])
def test_a_broken_baseline_is_named_broken_not_the_film(tmp_path, voice, capsys, broken):
    film = copy(tmp_path, "tcp")
    base = tmp_path / "base.json"
    cli([film, "--save", base], capsys)
    c = json.loads(base.read_text())
    if broken == "drop eye":
        del c["dimensions"]["eye"]
    elif broken == "drop a number":
        del c["dimensions"]["voice"]["numbers"]["longest sentence"]
    elif broken == "hard as text":
        c["dimensions"]["sync"]["hard"] = "9"
    elif broken == "drop shown":
        del c["shown"]
    elif broken == "nan":
        c["dimensions"]["voice"]["numbers"]["longest sentence"] = float("nan")
    elif broken == "hard not its findings":
        c["dimensions"]["eye"]["hard"] = 70
    else:
        c = broken
    base.write_text(json.dumps(c))
    code, out, err = cli([film, "--against", base], capsys)
    assert code == 2 and out == "" and "is broken" in err and "cannot be staged" not in err


def test_a_baseline_is_not_replaced_quietly(tmp_path, voice, capsys):
    film, base = copy(tmp_path, "closure"), tmp_path / "base.json"
    cli([film, "--save", base], capsys)
    first = base.read_text()
    code, _, err = cli([film, "--save", base], capsys)
    assert code == 2 and "--why" in err and base.read_text() == first
    for why in (" ", "fresh look"):  # a reason of three words at least
        assert cli([film, "--against", base, "--save", base, "--why", why], capsys)[0] == 2
    edit(film / "ch1.txt", "> inner_function.backpack @backpack", "> hold")  # shows less
    code, _, err = cli([film, "--save", base, "--why", "a better film now"], capsys)  # not beaten: not replaced
    assert code == 2 and "--against" in err and base.read_text() == first
    code, _, err = cli([film, "--against", base, "--save", base, "--why", "a better film now"], capsys)
    assert code == 1 and base.read_text() == first and "not saved" in err
    why = "the backpack beat said twice"
    assert cli([film, "--against", base, "--save", base, "--why", why, "--cut", f"changes, things: {why}"], capsys)[0] == 0
    history = json.loads(base.read_text())["history"]
    assert history == [{"card": json.loads(first), "why": why}]
    code, _, err = cli([film, "--save", tmp_path], capsys)
    assert code == 2 and "is a folder" in err
    code, _, err = cli([film, "--save", base / "card.json"], capsys)  # under a file: cannot be written
    assert code == 2 and "cannot be saved" in err


def test_a_part_added_on_request_is_left_out_of_the_counts_it_only_grows_by_being_there(tmp_path, voice, capsys):
    """The owner asked for three reply arrows; drawn, they made "most lit" and "busiest ten seconds" grow and the
    card called the film worse. With --added naming them the comparison counts the film without them in those two
    numbers, says so in one line, and exits on that; the card as saved keeps every count. A baseline standing for the
    film before has the members as they were: here the closure film's card with one member taken out of its ids and
    its two numbers as counted without it."""
    film = copy(tmp_path, "closure")
    seens = lint.seen(film)
    member = next(m for m in score.ids(seens) if score.most_lit(seens, {m}) < score.most_lit(seens)
                  or score.busiest_ten(seens, {m}) < score.busiest_ten(seens))

    def before(c):  # the film before the member was added on request
        c["ids"].remove(member)
        c["dimensions"]["eye"]["numbers"]["most lit"] = score.most_lit(seens, {member})
        c["dimensions"]["breath"]["numbers"]["busiest ten seconds"] = score.busiest_ten(seens, {member})
    base = _base(tmp_path, film, capsys, before)
    code, out, _ = cli([film, "--against", base], capsys)
    assert code == 1 and "worse" in out.split("\nagainst ")[1]
    saved = tmp_path / "added.json"
    code, out, _ = cli([film, "--against", base, "--added", f" {member} ", "--save", saved], capsys)
    assert code == 0 and f"added on request, left out of most lit and busiest ten seconds here: {member}" in out
    assert " worse" not in out.split("\nagainst ")[1]
    kept = json.loads(saved.read_text())  # the card keeps every count, so the next round compares like with like
    assert kept["added"] == [member] and member in kept["ids"]
    assert kept["without added"] == {"most lit": score.most_lit(seens, {member}),
                                     "busiest ten seconds": score.busiest_ten(seens, {member})}
    assert kept["dimensions"]["eye"]["numbers"]["most lit"] == score.most_lit(seens)
    other = next(m for m in score.ids(seens) if m != member and m in json.loads(base.read_text())["ids"])
    code, _, err = cli([film, "--against", base, "--added", other], capsys)  # the base had it: refused
    assert code == 2 and "already had" in err and other in err
    code, _, err = cli([film, "--against", base, "--added", "no_such_part"], capsys)
    assert code == 2 and "not in this film" in err
    for wrong in ([film, "--added", member], [film, "--against", base, "--added", " , "]):
        assert cli(wrong, capsys)[0] == 2
    old = json.loads(base.read_text())
    del old["ids"]
    (tmp_path / "old.json").write_text(json.dumps(old))
    code, _, err = cli([film, "--against", tmp_path / "old.json", "--added", member], capsys)
    assert code == 2 and "does not list its ids" in err


def test_an_addition_saved_into_the_baseline_stays_left_out_in_every_later_round(tmp_path, voice, capsys):
    """Breaker 33, F1: the polisher names the addition and raises the bar in one call (polish.md); the next plain
    score of the unchanged film was held to the first card with full counts and failed, and naming the additions
    again was refused. The saved card carries what was added on request, and every comparison along its history,
    the first card included, leaves it out of the two numbers."""
    film = copy(tmp_path, "closure")
    seens = lint.seen(film)
    member = next(m for m in score.ids(seens) if score.most_lit(seens, {m}) < score.most_lit(seens)
                  or score.busiest_ten(seens, {m}) < score.busiest_ten(seens))

    def before(c):
        c["ids"].remove(member)
        c["dimensions"]["eye"]["numbers"]["most lit"] = score.most_lit(seens, {member})
        c["dimensions"]["breath"]["numbers"]["busiest ten seconds"] = score.busiest_ten(seens, {member})
    chain = _base(tmp_path, film, capsys, before)
    why = "the member added on request"
    assert cli([film, "--against", chain, "--added", member, "--save", chain, "--why", why], capsys)[0] == 0
    assert json.loads(chain.read_text())["history"][0]["card"].get("added") is None
    code, out, _ = cli([film, "--against", chain], capsys)  # the same film, no flag
    assert code == 0 and "since the first card" not in out and f"left out of most lit and busiest ten seconds here: {member}" in out
    assert " worse" not in out.split("\nagainst ", 1)[1]
    code, _, err = cli([film, "--against", chain, "--added", member], capsys)  # named again: no flag needed
    assert code == 2 and "earlier round" in err
    assert cli([film, "--against", chain, "--save", chain, "--why", "the same film saved again"], capsys)[0] == 0
    assert json.loads(chain.read_text())["added"] == [member]  # carried on, round after round
    assert cli([film, "--against", chain], capsys)[0] == 0


def test_a_change_is_only_about_an_addition_when_everything_it_touches_is_named():
    """Breaker 33, F2: a link or a move from a named member to an old one touches the old one: it counts."""
    new, old = InstanceName(MemberId("new")), InstanceName(MemberId("old"))
    assert score._only(Pose(new, PoseName("up")), {"new"}) and score._only(Light(new, PartName("slot")), {"new"})
    assert not score._only(Link(new, old), {"new"}) and score._only(Link(new, old), {"new", "old"})
    assert not score._only(Move(new, Target(old, PartName("slot"))), {"new"}) and score._only(Move(new, Home()), {"new"})
    assert not score._only(LightInDiagram(DiagramId("fig"), (PartName("a"), PartName("b"))), {"a"}) and score._only(
        Draw(DiagramId("fig"), (PartName("a"),)), {"a"}
    )


def test_a_new_group_named_as_added_never_hides_a_part_the_film_had(tmp_path, voice):
    """Breaker 33, F3: a group wrapped round old parts and named as added hid the old parts from "most lit". A
    part inside a named group is left out only when the film before (`had`) did not have it."""
    film = _figure_film(tmp_path)
    seens = lint.seen(film)
    fig = next(f for _, f in seens[0].tl.figures)
    group = next(g for g, node in fig.parts.items() if any(g in {a.get("id") for a in n.ancestors()} for n in fig.parts.values()))
    inside = {p for p, n in fig.parts.items() if group in {a.get("id") for a in n.ancestors()}}
    had = set(score.ids(seens)) - {group}
    assert score.most_lit(seens, {group}, had) == score.most_lit(seens)  # the old parts in it still count
    assert score.most_lit(seens, {group}, had - inside) <= score.most_lit(seens)  # new parts inside it: left out


def test_a_figures_part_named_as_added_is_not_lit_and_its_own_changes_are_not_counted(tmp_path, voice):
    film = _figure_film(tmp_path)
    seens = lint.seen(film)
    s = seens[0]
    parts = {p for _, fig in s.tl.figures for p in fig.parts}
    assert parts <= set(score.ids(seens))
    assert score.most_lit(seens, parts) < score.most_lit(seens)
    only: set[PartName] = set()
    mixed: LightInDiagram | None = None
    for x in s.ch.sentences:
        for c in x.changes:
            match c:
                case Draw(parts=draw_parts):
                    if len(draw_parts) == 1:
                        only.add(draw_parts[0])
                case LightInDiagram(parts=look_parts):
                    if len(look_parts) > 1 and mixed is None:
                        mixed = c
                case (
                    Pose() | Light() | Move() | Link() | Exit() | Type() | Mark() | Hold()
                    | Show() | Hide() | Dim() | MoveInDiagram() | Tint() | Write()
                ):
                    pass
                case _ as never:
                    assert_never(never)
    assert only and score.busiest_ten(seens, only) < score.busiest_ten(seens)
    assert mixed is not None
    assert not score._only(mixed, {mixed.parts[0]})  # a look at another part as well still counts
