"""`bin/film lint`: what a viewer would see wrong in motion. The rules themselves are film/lint.py's, which the scene
tests (test_camera_scenes.py) and the legibility tests (test_legible.py) run in their older, more lenient form; here
the lint must find each fault the breakers showed on a scene, and the command must read a film's folder, number its
sentences as `sheet` does, and say with its exit status whether it found anything."""
from __future__ import annotations

import json
import time

import pytest

from film import lint, make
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
    found = {f.rule: f for f in lint.check(_seen("intro_noat"))}
    assert {"close", "glide", "swerve"} <= set(found)
    assert found["close"].sentence == 1 and "make room for catalogue" in found["close"].says
    assert found["close"].fix.startswith("give that change an @word")


def test_the_middle_one_of_three_fields_is_never_lit():
    f = next(f for f in lint.check(_seen("three_fields")) if f.rule == "read")
    assert "for 0.00 s" in f.says and f.fix == "point at two at most in a sentence"


def _figure_seen(plan_text, text):
    import test_figure as F
    plan, ch, spoken, tl = F.staged(plan_text, text)
    return lint.Seen(plan, ch, tl, F.drawings_for(plan), spoken=spoken)


def test_a_figure_fault_is_reported_and_an_honest_figure_chapter_is_clean():
    """A figure's own findings (pictures/figure.findings) join the stage's; the stage's rules say nothing about
    a figure beat or a card, which they do not draw."""
    import test_figure as F
    tcp = lint.check(_figure_seen(F.TCP_PLAN, F.TCP))
    assert [(f.sentence, f.rule, f.who, f.says) for f in tcp] == [
        (2, "figure", "handshake", FALSE_COVER),
        (3, "figure", "handshake", "figure handshake: synack_label arrives while packet leaves")]
    raft = lint.check(_figure_seen(F.RAFT_PLAN, F.RAFT))  # the copies leaving the leader cross the other x=9
    assert raft and {f.rule for f in raft} == {"figure"} and {5, 6} <= {f.sentence for f in raft} <= {4, 5, 6}
    hash_ = lint.check(_figure_seen(F.HASH_PLAN, F.HASH))  # two cards and a figure beat between stage beats: the
    # stage's rules say nothing; the figure's do, truly (the owl card passes over "add the letters" at 54.46 s and
    # across slot 0's edge as it lands, seen on full-size stills)
    assert {(f.sentence, f.rule) for f in hash_} == {(9, "figure")}
    assert any(" lies over func_label" in f.says for f in hash_)


# A false finding of the figure's (pictures/figure.findings, as of 09aa020), expected here so that this test says when
# it goes: on every frame of it (19.70 to 19.77 s of the invented TCP chapter) the packet's border passes 2 to 3 px
# under the baseline of "SYN seq=100", left of the q's descender, and covers no pixel of a letter (counted on
# full-size stills against a frame without the packet). The text's box it is measured against includes the room
# under the baseline.
FALSE_COVER = "figure handshake: the <rect> on line 43 lies over syn_label ('SYN seq=100')"


def test_a_film_with_a_figure_is_linted_from_its_folder_with_its_voice(tmp_path, voice, capsys):
    import test_figure as F
    film = tmp_path / "tcp"
    (film / "cast").mkdir(parents=True)
    (film / "plan.txt").write_text(F.TCP_PLAN)
    (film / "ch1.txt").write_text(F.TCP)
    (film / "cast" / "handshake.svg").write_text(F.SVG["handshake"])
    (film / "cast" / "card.txt").write_text(F.CARD)
    code, out, _ = lint_cli([film, "--json"], capsys)
    found = json.loads(out)
    assert code == 1 and [(f["sentence"], f["rule"], f["who"], f["says"]) for f in found if f["says"] != FALSE_COVER] == [
        (4, "figure", "handshake", "figure handshake: synack_label arrives while packet leaves")]
    assert len(found) <= 2  # and, while the figure's check measures the room under a baseline, FALSE_COVER


def lint_cli(argv, capsys):
    with pytest.raises(SystemExit) as e:
        make.main(["lint", *map(str, argv)])
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


def test_a_clean_film_exits_0_and_prints_nothing(tmp_path, voice, capsys):
    film = copy(tmp_path, "tcp")
    assert lint_cli([film], capsys)[:2] == (0, "")


def test_a_film_with_findings_exits_1_with_one_line_each_numbered_as_the_sheet_numbers_them(tmp_path, voice, capsys):
    film = copy(tmp_path, "closure")
    code, out, _ = lint_cli([film], capsys)
    assert code == 1 and out.splitlines() == [
        'sentence 14 (40.2 s): the part inner_function.backpack is lit in view for 0.13 s of the 0.5 s it needs, '
        'because "backpack" is the sentence\'s last word; say it earlier in the sentence']
    code, out, _ = lint_cli([film, "--json"], capsys)
    found = json.loads(out)
    assert code == 1 and len(found) == 1 and found[0]["sentence"] == 14 and found[0]["chapter"] == 1 \
        and found[0]["rule"] == "read" and found[0]["who"] == "inner_function.backpack" and found[0]["seconds"] == 40.21


def test_an_edit_is_linted_before_it_is_rendered(tmp_path, voice, capsys):
    """The lint stages the folder's text as it is now: a fault written into a sentence is found at once."""
    film = copy(tmp_path, "closure")
    edit(film / "ch1.txt", "> inner_function.backpack @backpack", "> inner_function.backpack")
    assert lint_cli([film], capsys)[0] == 0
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
