"""A one-minute film about something with an application window, made every time: the three ways the DNS film
failed in the second audit, each read from the text its writers wrote (fixtures/windows, from
~/drafts/studio-rewrite/audit/2), with no model called.

run 1: the plan was refused twice, each time for a browser screen with no parts (title and address only).
run 2: the chapter left the plan's W browser unused (it used a drawn browser_tab), and the film ended.
run 3: a browser screen whose only part was a button divided by zero laying out its columns.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from film import screens, story, writers
from test_screens import _film

RUNS = Path(__file__).parent / "fixtures" / "windows"
read = lambda name: (RUNS / name).read_text()


# run 3 -----------------------------------------------------------------------------------------------

def test_a_browser_with_no_columns_is_laid_out_and_drawn():
    """Run 3's plan: W browser with a title, url, buttons Reload, heading and line, and no field. Its parts were
    only the button, so the parser took it, and the layout divided the room by the columns' widths, of which
    there were none (ZeroDivisionError, screens.py:373)."""
    plan = story.parse_plan(read("run3-plan.txt"), 1)
    sc = plan.screens["browser"]
    assert sc.columns == () and sc.parts == ("url", "reload")
    d = screens.drawing(sc)
    assert d.box[2] == screens.W and d.box[3] >= screens.TALL
    assert set(screens.laid(sc).boxes) == {"url", "reload"}
    assert "www.example.com" in screens.svg(sc, {})  # the address the plan gave, in its bar
    assert screens.labels(sc) == ("New Tab", "Reload")


@pytest.mark.parametrize("app, lines", [("windows", [" title Confirm", " buttons OK, Cancel"]),
                                        ("excel", [" title Book1", " select range | A1"]),
                                        ("browser", [" title Example", " url example.com"])])
def test_a_window_of_no_columns_lays_out_in_every_application(app, lines):
    d = screens.drawing(screens.parse("w", app, lines))
    assert d.box[3] >= screens.TALL * d.box[2] / screens.W


def test_run_3s_chapter_types_the_address_into_the_browser_and_is_staged():
    """Run 3's first chapter was refused for `browser.url` and `browser.line`: the writer pointed at the address
    bar, which was no part. Now it is one; the chapter, cut to its browser sentences, parses and is staged, and the
    address is typed into the bar."""
    plan_text = read("run3-plan.txt")
    plan = story.parse_plan(plan_text, 1)
    text = read("run3-ch1.txt").replace("> browser.shown (www.example.com) @address", "> browser.url (www.example.com) @address")
    ch = story.parse_chapter(text, plan, 1, read_request())
    assert ch.sentences[0].changes[0] == story.Change("point", "browser", "url", "www.example.com", 4)
    cut = "B The name.\nS That name is a domain name, typed in the address bar.\n> browser.url (www.example.com) @typed\n" \
          "S The page waits for a number.\n> browser.reload @waits\n"
    _, tl, d = _film(cut, plan_text)
    assert [a.fills[0][1:] for a in tl.tracks if a.fills] == [("url", "www.example.com")]  # typed into the bar
    typed = screens.svg(d["browser"].screen, {"url": ("www.example.com", 1.0)}, lit="url")
    assert len(re.findall(r'y="69.0"[^>]*>www\.example\.com<', typed)) == 1  # in the bar once, set as typed


def test_a_member_going_home_beside_a_screen_names_no_member_home():
    """The first fixed run was refused once for 'browser beside 5 drawn members (auth_server, home, resolver, …)':
    `resolver -> home` was counted as a member called home. Run 3's last beat, which names the browser and four
    drawings, with the resolver going home."""
    text = read("run3-ch1.txt").replace("> resolver.notebook @answer", "> resolver -> home @answer")
    ch = story.parse_chapter(text, story.parse_plan(read("run3-plan.txt"), 1), 1, read_request())
    assert story.Change("move", "resolver", "home", word=4) in ch.sentences[-3].changes


def test_a_long_value_on_a_drawing_is_refused_with_what_to_do_instead():
    """The third fixed run was refused four times, twice after repair, for 'www.example.com' on a drawn card: the
    plan's closing picture asked for it, and the refusal said only the limit. The limit stays; the plan's writer is
    told it, and the refusal says where the whole value can go."""
    text = read("run3-ch1.txt").replace("> ip_card.written (93.184.216.34) @93", "> ip_card.written (www.example.com) @93")
    with pytest.raises(story.Refusal, match=r"at most 14 characters, even where the plan writes it longer: show a "
                                            r"shorter form of it on ip_card, and the whole of it typed into a part of browser"):
        story.parse_chapter(text, story.parse_plan(read("run3-plan.txt"), 1), 1, read_request())
    prompt = (Path(writers.__file__).parent / "prompts" / "plan.md").read_text()
    assert "a drawn member shows at most 14 characters" in prompt and story.MOST_VALUE == 14


def read_request():
    return "What happens between typing a web address and my computer knowing which server to talk to?"


# run 1 -----------------------------------------------------------------------------------------------

def test_run_1s_refused_plans_are_taken_as_written():
    """Run 1 was refused at line 11, 'screen browser has no parts', in three of its four plan attempts (and in the
    baseline's and the timing run's): the plan's browser had a title and an address and nothing else, because the
    address bar is what a film about the web points at. Here is that plan as it was first written (run 2's, the one
    refused at line 11, without the field its repair added); and the other two refusals of run 1, an application
    named in the plural and a browser declared both as a drawing and as a screen."""
    first = read("run2-plan.txt").replace(" field address_bar | Address | | www.example.com\n", "")
    assert "field" not in first.split("W browser")[1]
    plan = story.parse_plan(first, 1)
    assert plan.cast["browser"].parts == ("url",) and plan.screens["browser"].app == "browser"

    plural = read("run3-plan.txt").replace("| browser\n title", "| Browsers\n title")
    assert story.parse_plan(plural, 1).screens["browser"].app == "browser"
    with pytest.raises(story.Refusal, match="app 'spreadsheat' is not one of"):
        story.parse_plan(read("run3-plan.txt").replace("| browser\n title", "| spreadsheat\n title"), 1)

    twice = read("run3-plan.txt").replace("W browser |", "C browser | the browser window | address_bar | blank, typed | wide\nW browser |")
    p = story.parse_plan(twice, 1)
    assert "browser" in p.screens and p.cast["browser"].size == "screen"  # the software is the screen, never a drawing of it
    with pytest.raises(story.Refusal, match="'resolver' is declared twice"):  # two drawings of one id are still refused
        story.parse_plan(read("run3-plan.txt").replace("C root_server", "C resolver | again | a | b | small\nC root_server"), 1)


def test_the_plan_prompt_says_the_address_bar_is_a_part_and_the_screen_is_drawn_once():
    prompt = (Path(writers.__file__).parent / "prompts" / "plan.md").read_text()
    assert "a browser's address bar, the part url" in prompt and "no C line draws that application" in prompt


# run 2 -----------------------------------------------------------------------------------------------

def _run2():
    """Run 1's plan and chapter, with run 2's drawn browser_tab added to the plan: a member the chapter, written
    without it, does not use (run 2's chapter used the drawn browser and left the W browser idle)."""
    tab = re.search(r"^C browser_tab .*$", read("run2-plan.txt"), re.M)[0]
    plan_text = read("run1-plan.txt").replace("W browser |", tab + "\nW browser |")
    return story.parse_plan(plan_text, 1), read("run1-ch1.txt")


def test_a_member_no_chapter_uses_was_a_refusal_that_ended_the_film():
    plan, text = _run2()
    with pytest.raises(story.Refusal, match="no chapter uses browser_tab"):
        story.parse_chapter(text, plan, 1)


def test_a_member_no_chapter_uses_is_left_out_of_the_plan_and_the_film_is_made():
    plan, text = _run2()
    ch = writers.kept(text, plan, 1)  # what the writer's answer is checked with: no refusal, so no repair turn
    left = story.trimmed(plan, [story.named(ch)])
    assert "browser_tab" in plan.cast and "browser_tab" not in left.cast and set(left.cast) == set(plan.cast) - {"browser_tab"}
    again = story.parse_plan(story.plan_text(left), 1)  # plan.txt as the film writes it reads back, and holds
    assert story.plan_text(again) == story.plan_text(left)
    story.parse_chapter(text, again, 1)  # render, sheet and lint read the folder with every member used


def test_a_member_is_not_left_out_when_too_few_would_be_left():
    """A chapter that used only the browser would leave a film of one member: then the writer is told, as before."""
    plan = story.parse_plan(read("run3-plan.txt"), 1)
    with pytest.raises(story.Refusal, match="no chapter uses resolver, root_server"):
        story.trimmed(plan, [{"browser"}])
    assert story.trimmed(plan, [set(plan.cast)]) is plan  # nothing idle: the plan as it was
