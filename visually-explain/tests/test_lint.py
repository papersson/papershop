"""`bin/film lint`: what a viewer would see wrong in motion. The rules themselves are film/lint.py's, which the scene
tests (test_camera_scenes.py) and the legibility tests (test_legible.py) run in their older, more lenient form; here
the lint must find each fault the breakers showed on a scene, and the command must read a film's folder, number its
sentences as `sheet` does, and say with its exit status whether it found anything."""
from __future__ import annotations

import json
import time

import pytest

from film import checked, lint, make
from screen_scenes import WRONG
from test_camera_scenes import _seen
from test_polish import copy, edit, voice  # noqa: F401  (voice: the pool replaced by a steady synthetic one)


@pytest.mark.parametrize("name", sorted(WRONG) + ["pairs.base"])
def test_every_scene_known_to_be_wrong_gets_the_finding_its_breaker_described(name):
    rule, who = WRONG[name][2:] if name in WRONG else ("read", "desk.barcode")
    found = lint.check(_seen(name))
    assert any(f.rule == rule and f.who == who for f in found), [(f.rule, f.who, f.says) for f in found]


def test_a_field_said_last_is_reported_with_its_word_and_the_fix():
    f = next(f for f in lint.check(_seen("pairs.base")) if f.rule == "read")
    assert '"desk" is the sentence\'s last word' in f.says and f.fix == "say it earlier in the sentence"
    assert f.sentence == 2 and f.who == "desk.barcode"


def test_a_close_shot_left_inside_its_sentence_is_reported_with_the_newcomer_that_caused_it():
    # Distance pacing repairs this scene's old close-shot fault. Move its exit
    # and newcomer into the preceding sentence to retain a faulty fixture.
    from dataclasses import replace
    s = _seen("intro_noat")
    assert not {"close", "swerve"} & {f.rule for f in lint.check(s)}
    keys = list(s.tl.camera)
    keys[2] = (s.tl.sentences[1][1] - .2, keys[2][1])
    tracks = tuple(replace(a, enter=keys[2][0]) if a.id == "catalogue" else a for a in s.tl.tracks)
    bad = lint.Seen(s.plan, s.ch, replace(s.tl, camera=tuple(keys), tracks=tracks), s.drawings)
    found = {f.rule: f for f in lint.check(bad)}
    assert {"close", "glide", "swerve"} <= set(found)
    assert found["close"].sentence == 1 and "make room for catalogue" in found["close"].says
    assert found["close"].fix.startswith("give that change an @word")


def test_the_middle_one_of_three_fields_is_never_lit():
    f = next(f for f in lint.check(_seen("three_fields")) if f.rule == "read")
    assert "for 0.00 s" in f.says and f.fix == "point at two at most in a sentence"


def _loan_seen(look_line: str):
    """The loan fixture (two windows) staged with its plan's look line replaced."""
    from pathlib import Path

    from film import cast, screens, story
    from film.pictures import stage
    from test_legible import speak
    root = Path(__file__).parent / "fixtures" / "loan"
    plan = story.parse_plan((root / "plan.txt").read_text().replace("L paper\n", f"L {look_line}\n"), 1)
    ch = story.parse_chapter((root / "ch1.txt").read_text(), plan, 1)
    d = {i: screens.drawing(plan.screens[i]) for i in plan.screens}
    return lint.Seen(plan, ch, stage.stage(ch, plan, d, [speak(s) for s in ch.sentences], cast.look(plan)), d)


@pytest.mark.parametrize("look", ["night | calm", "cut | calm", "words | ice", "paper | calm"])
def test_a_ring_is_known_by_its_role_so_a_window_film_lints_alike_in_every_look(look):
    """A ring round a window's field is stroked in the look's `field`, not its accent: lint finds it in every look,
    and the loan film's findings are the paper film's (it reported every field as never lit on dark looks)."""
    said = lambda found: sorted((f.sentence, f.rule, f.who) for f in found)
    assert said(lint.check(_loan_seen(look))) == said(lint.check(_loan_seen("paper")))


@pytest.mark.parametrize("look, found", [("cut | bold", {"card"}), ("paper | calm", set()), ("paper", set()),
                                         ("night | calm", set())])  # paper to night: it stays right (DESIGN.md)
def test_a_drawing_made_for_another_looks_manner_is_reported(look, found):
    """A look changed by hand keeps the drawings made for the old one: lint says which, and how to draw it again.
    The hash film's card is marked as drawn for paper (cast.drawn_for); its other drawings, from before the mark,
    are not judged."""
    from pathlib import Path

    from film import cast, story
    from film.pictures import stage
    from test_legible import speak
    root = Path(__file__).parent / "fixtures" / "hash"
    text = (root / "plan.txt").read_text()
    plan = story.parse_plan(text.replace(next(x for x in text.splitlines() if x.startswith("L ")), f"L {look}"), 1)
    ch = story.parse_chapter((root / "ch1.txt").read_text(), plan, 1)
    d = {m: cast.parse_drawing(("# drawn for: paper\n" if m == "card" else "") + (root / f"cast/{m}.txt").read_text(), plan.cast[m])
         for m in plan.cast}
    assert d["card"].manner == "paper" and not d["table"].manner
    seen = lint.Seen(plan, ch, stage.stage(ch, plan, d, [speak(s) for s in ch.sentences], cast.look(plan)), d)
    got = [f for f in lint.check(seen) if f.rule == "manner"]
    assert {f.who for f in got} == found and all("drawn for the paper look" in f.says and "draw it again" in f.fix for f in got)


def _figure_seen(plan_text, text):
    import test_figure as F
    plan, ch, spoken, tl = F.staged(plan_text, text)
    return lint.Seen(plan, ch, tl, F.drawings_for(plan), spoken=spoken)


def test_a_figure_fault_is_reported_and_an_honest_figure_chapter_is_clean():
    """A figure's own findings (pictures/figure.findings) join the stage's; the stage's rules say nothing about
    a figure beat or a card, which they do not draw."""
    import test_figure as F
    tcp = lint.check(_figure_seen(F.TCP_PLAN, F.TCP))
    assert [(f.sentence, f.rule, f.who, f.says) for f in tcp] == [  # the packet skimming under "SYN seq=100": gone
        (3, "figure", "handshake", "figure handshake: synack_label arrives while packet leaves")]
    raft = lint.check(_figure_seen(F.RAFT_PLAN, F.RAFT))  # the copies leaving the leader cross the other x=9
    assert raft and {f.rule for f in raft} == {"figure"} and {5, 6} <= {f.sentence for f in raft} <= {4, 5, 6}
    hash_ = lint.check(_figure_seen(F.HASH_PLAN, F.HASH))
    # test_hash_key_func_label_crossing_is_bounded_between_video_frames pins
    # this pair to subframes 16153..16156 at 300 Hz (4/300 s maximum), with
    # no overlap on an encoded frame. Lint still reports the continuous crossing.
    assert [(f.sentence, f.rule, f.who, f.says) for f in hash_] == [
        (9, "figure", "hashing", "figure hashing: the <rect> on line 13 lies over func_label ('add the letters')")]


def test_a_film_with_a_figure_is_linted_from_its_folder_with_its_voice(tmp_path, voice, capsys):
    import test_figure as F
    film = tmp_path / "tcp"
    (film / "cast").mkdir(parents=True)
    (film / "plan.txt").write_text(F.TCP_PLAN)
    (film / "ch1.txt").write_text(F.TCP)
    (film / "cast" / "handshake.svg").write_text(F.SVG["handshake"])
    (film / "cast" / "card.txt").write_text(F.CARD)
    code, out, _ = lint_cli([film, "--json"], capsys)
    # the steady synthetic voice says a word every 0.25 s, 240 a minute, and the invented chapter runs 52 s: the
    # measured checks (film/checked.py, tests/test_checked.py) rightly report both, and late changes; left out here
    found = [f for f in json.loads(out) if f["rule"] not in checked.NAMES]
    assert code == 1 and [(f["sentence"], f["rule"], f["who"], f["says"]) for f in found] == [
        (4, "figure", "handshake", "figure handshake: synack_label arrives while packet leaves")]


def lint_cli(argv, capsys):
    with pytest.raises(SystemExit) as e:
        make.main(["lint", *map(str, argv)])
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


def test_a_clean_film_exits_0_and_prints_nothing(tmp_path, voice, capsys):
    film = copy(tmp_path, "tcp")
    code, out, _ = lint_cli([film], capsys)
    non_lint_only = [x for x in out.splitlines() if "(lint only)" not in x]
    assert code == 0 and non_lint_only == []


def test_a_film_with_findings_exits_1_with_one_line_each_numbered_as_the_sheet_numbers_them(tmp_path, voice, capsys):
    film = copy(tmp_path, "closure")  # its late changes (the measured checks, tests/test_checked.py) set aside
    code, out, _ = lint_cli([film], capsys)
    lines = [x for x in out.splitlines() if "(lint only)" not in x]
    assert code == 1 and [x for x in lines if "lit in view" in x] == [
        'sentence 14 (40.3 s): the part inner_function.backpack is lit in view for 0.13 s of the 0.5 s it needs, '
        'because "backpack" is the sentence\'s last word; say it earlier in the sentence']
    code, out, _ = lint_cli([film, "--json"], capsys)
    found = json.loads(out)
    assert len(found) == len(lines) and [lint.line(f) for f in found] == lines
    found = [f for f in found if f["rule"] not in checked.NAMES]
    assert code == 1 and len(found) == 1 and found[0]["sentence"] == 14 and found[0]["chapter"] == 1 \
        and found[0]["rule"] == "read" and found[0]["who"] == "inner_function.backpack" and found[0]["seconds"] == 40.28


def test_an_edit_is_linted_before_it_is_rendered(tmp_path, voice, capsys):
    """The lint stages the folder's text as it is now: a fault written into a sentence is found at once."""
    film = copy(tmp_path, "closure")
    edit(film / "ch1.txt", "> inner_function.backpack @backpack", "> inner_function.backpack")
    assert not [f for f in json.loads(lint_cli([film, "--json"], capsys)[1]) if f["sentence"] == 14]
    assert not (film / "film.mp4").exists() and not list(film.glob("ch*.mp4"))


def test_only_one_chapter_is_reported_with_the_films_numbers(tmp_path, voice, capsys):
    film = copy(tmp_path, "raft")
    whole = json.loads(lint_cli([film, "--json"], capsys)[1])
    three = json.loads(lint_cli([film, "--json", "--chapter", "3"], capsys)[1])
    assert three and three == [f for f in whole if f["chapter"] == 3]
    assert min(f["sentence"] for f in three) > 40  # numbered across the film, as `sheet` numbers them


def test_a_folder_that_cannot_be_staged_exits_2(tmp_path, voice, capsys):
    film = copy(tmp_path, "tcp")
    assert lint_cli([film, "--chapter", "4"], capsys)[0] == 2
    assert lint_cli([tmp_path / "nothing"], capsys)[0] == 2 and not (tmp_path / "nothing").exists()
    edit(film / "ch1.txt", "B Both sides need a starting number.\n", "B Both sides need a starting number.\n> nobody.here\n")
    code, out, err = lint_cli([film], capsys)
    assert code == 2 and out == "" and "ch1.txt" in err


def test_a_one_minute_film_is_linted_in_under_five_seconds(tmp_path, voice, capsys):
    film = copy(tmp_path, "hash")
    lint_cli([film], capsys)  # its sentences spoken into its cache, as a finished film has them
    t = time.monotonic()
    lint_cli([film], capsys)
    assert time.monotonic() - t < 5.0


def test_early_quiet_flags_unintroduced_dimmed_parts_and_allows_carryover():
    """TASTE 1.9: `lint.early_quiet` flags diagram parts that start dimmed (`data-quiet`) before
    narration reaches them (including on the film's opening sentence or carrying unspoken text),
    while allowing parts carried over dimmed from an earlier diagram or earlier spoken text, and
    ignoring `data-quiet` parts nested inside a `data-hidden` ancestor."""
    from film import cast, story
    from film.pictures import stage
    from test_legible import speak

    # 1. Opening diagram with `data-quiet` parts (shapes and unspoken text) -> flagged;
    #    nested `data-quiet` inside a `data-hidden` ancestor -> ignored.
    svg_open = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">\n'
        '  <g id="query">\n'
        '    <rect x="100" y="100" width="460" height="140" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '    <text x="330" y="186" font-family="Geist Mono" font-size="48" text-anchor="middle" fill="ink">find kim</text>\n'
        '  </g>\n'
        '  <g id="future_tree" data-quiet="">\n'
        '    <rect x="700" y="100" width="420" height="140" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '  </g>\n'
        '  <g id="future_row" data-quiet="">\n'
        '    <rect x="700" y="340" width="520" height="140" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '    <text x="960" y="426" font-family="Geist" font-size="48" text-anchor="middle" fill="ink">row 812 Oslo</text>\n'
        '  </g>\n'
        '  <g id="later_group" data-hidden="">\n'
        '    <g id="nested_quiet" data-quiet="">\n'
        '      <rect x="700" y="560" width="320" height="120" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '    </g>\n'
        '  </g>\n'
        '</svg>\n'
    )
    plan_text = (
        "T Index lookup\n"
        "R An index finds a row without scanning the whole table.\n"
        "X row 812 Oslo\n"
        "L night | crisp, technical\n"
        "F btree | an index tree\n"
        "F summary | closing summary\n"
        "H 1 A query opens alone before the tree appears. | | opens: query | closes: summary\n"
    )
    svg_summary = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">\n'
        '  <g id="done">\n'
        '    <rect x="660" y="440" width="600" height="180" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '    <text x="960" y="546" font-family="Geist" font-size="52" text-anchor="middle" fill="ink">Four reads</text>\n'
        '  </g>\n'
        '</svg>\n'
    )
    ch1_text = (
        "B Open on the query.\n"
        "S Suppose we search for one user.\n"
        "> btree.look query\n"
        "B Follow the path.\n"
        "S Later we land on row 812 in Oslo.\n"
        "> btree.show future_tree, future_row @812\n"
        "B Close cleanly.\n"
        "S Four reads finish the lookup.\n"
        "> summary.look done\n"
    )
    plan = story.parse_plan(plan_text, 1, {"btree": svg_open, "summary": svg_summary})
    ch1 = story.parse_chapter(ch1_text, plan, 1, on_disk=True)
    look = cast.look(plan)
    spoken1 = [speak(s) for s in ch1.sentences]
    tl1 = stage.stage(ch1, plan, {}, spoken1, look, text_min=stage.FLOOR)
    seens1 = [lint.Seen(plan, ch1, tl1, {}, spoken=spoken1, text_min=stage.FLOOR)]

    found = lint.early_quiet(seens1)
    assert len(found) == 1
    assert found[0]["rule"] == "figure" and found[0]["who"] == "btree" and found[0]["sentence"] == 1
    assert "future_tree" in found[0]["says"] and "future_row" in found[0]["says"]
    assert "nested_quiet" not in found[0]["says"]
    assert any(f["who"] == "btree" and "data-quiet" in f["says"] for f in lint.findings(seens1))

    # 2. Two-chapter film: ch2's diagram carries over `gift` (already shown in ch1 and spoken in ch1)
    #    with `data-quiet=""` -> allowed; a second `data-quiet=""` part with unspoken text ("Oslo")
    #    or brand-new geometry (`unseen_box`) -> still flagged.
    svg_ch1 = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">\n'
        '  <g id="gift">\n'
        '    <rect x="100" y="100" width="320" height="160" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '    <text x="260" y="196" font-family="Geist" font-size="52" text-anchor="middle" fill="ink">Gift</text>\n'
        '  </g>\n'
        '  <g id="slot_shape">\n'
        '    <rect x="520" y="100" width="320" height="160" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '  </g>\n'
        '</svg>\n'
    )
    svg_ch2_ok = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">\n'
        '  <g id="gift" data-quiet="">\n'
        '    <rect x="100" y="100" width="320" height="160" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '    <text x="260" y="196" font-family="Geist" font-size="52" text-anchor="middle" fill="ink">Gift</text>\n'
        '  </g>\n'
        '  <g id="slot_shape" data-quiet="">\n'
        '    <rect x="520" y="100" width="320" height="160" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '  </g>\n'
        '  <g id="trace_box">\n'
        '    <rect x="940" y="100" width="360" height="160" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '    <text x="1120" y="196" font-family="Geist" font-size="52" text-anchor="middle" fill="ink">Trace</text>\n'
        '  </g>\n'
        '</svg>\n'
    )
    svg_ch2_bad = svg_ch2_ok.replace(
        "</svg>",
        '  <g id="unseen_box" data-quiet="">\n'
        '    <rect x="940" y="340" width="360" height="160" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '  </g>\n'
        '  <g id="future_note" data-quiet="">\n'
        '    <rect x="940" y="560" width="360" height="160" rx="12" fill="accent2" stroke="ink" stroke-width="4"/>\n'
        '    <text x="1120" y="656" font-family="Geist" font-size="52" text-anchor="middle" fill="ink">Oslo</text>\n'
        '  </g>\n'
        "</svg>",
    )
    plan2_text = (
        "T Carryover test\n"
        "R Already introduced parts may stay dimmed across diagrams.\n"
        "X 1 Gift, 1 Trace, 1 Oslo\n"
        "L night | crisp, technical\n"
        "F scan | chapter one diagram\n"
        "F trace | chapter two diagram\n"
        "H 1 Introduce Gift on scan. | | opens: scan | closes: scan\n"
        "H 2 Continue with Trace while Gift waits dimmed. | | opens: trace | closes: trace\n"
    )
    c1_txt = (
        "B Introduce Gift.\n"
        "S We allocate Gift in memory.\n"
        "> scan.look gift\n"
        "B Check the slot.\n"
        "S The slot beside it stays open.\n"
        "> scan.look slot_shape\n"
        "B Wait for space.\n"
        "S Gift waits while the collector runs.\n"
        "> scan.quiet gift\n"
    )
    c2_txt = (
        "B Trace next.\n"
        "S The collector starts Trace.\n"
        "> trace.look trace_box\n"
        "B Reach Oslo.\n"
        "S Later it reaches Oslo.\n"
        "> trace.show gift @reaches\n"
        "B Finish up.\n"
        "S Both objects settle.\n"
        "> trace.look gift, trace_box\n"
    )

    def stage_pair(second_svg: str) -> list[lint.Seen]:
        p = story.parse_plan(plan2_text, 2, {"scan": svg_ch1, "trace": second_svg})
        lk = cast.look(p)
        ch_a = story.parse_chapter(c1_txt, p, 1, on_disk=True)
        ch_b = story.parse_chapter(c2_txt, p, 2, on_disk=True)
        sp_a = [speak(s) for s in ch_a.sentences]
        sp_b = [speak(s) for s in ch_b.sentences]
        tl_a = stage.stage(ch_a, p, {}, sp_a, lk, text_min=stage.FLOOR)
        tl_b = stage.stage(ch_b, p, {}, sp_b, lk, text_min=stage.FLOOR)
        return [
            lint.Seen(p, ch_a, tl_a, {}, start=0.0, spoken=sp_a, text_min=stage.FLOOR),
            lint.Seen(p, ch_b, tl_b, {}, start=tl_a.seconds, spoken=sp_b, text_min=stage.FLOOR),
        ]

    assert lint.early_quiet(stage_pair(svg_ch2_ok)) == []
    bad_found = lint.early_quiet(stage_pair(svg_ch2_bad))
    assert len(bad_found) == 1
    assert bad_found[0]["chapter"] == 2 and bad_found[0]["who"] == "trace"
    assert "unseen_box" in bad_found[0]["says"] and "future_note" in bad_found[0]["says"]
    assert "gift" not in bad_found[0]["says"] and "slot_shape" not in bad_found[0]["says"]
