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

from film import direction, screens, story, writers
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
    assert ch.sentences[0].changes[0] == direction.Light(
        direction.InstanceName(direction.MemberId("browser")), direction.PartName("url"), "www.example.com", cue=4
    )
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
    assert direction.Move(direction.InstanceName(direction.MemberId("resolver")), direction.Home(), cue=4) in ch.sentences[-3].changes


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

    with pytest.raises(story.Refusal, match="'resolver' is declared twice"):  # two drawings of one id are still refused
        story.parse_plan(read("run3-plan.txt").replace("C root_server", "C resolver | again | a | b | small\nC root_server"), 1)


# the breaker's findings on the first fixes (build/break-windows/found.txt) --------------------------------

FX = Path(__file__).parent / "fixtures"
HASH_PLAN, HASH_CH = (FX / "hash" / "plan.txt").read_text(), (FX / "hash" / "ch1.txt").read_text()
HASH_ASKED = "How does a hash table handle collisions?"
LAMP = "C lamp | a lamp that lights on a match | bulb | off, on | small\n"
PAGE = "W page | a browser page showing the table | browser\n title Table\n url example.com/table\n buttons Refresh\n"


def _add(text, *lines):
    a, b = text.split("H 1 ", 1)
    return a + "".join(lines) + "H 1 " + b


def test_finding_1_a_member_called_home_is_refused_in_the_plan():
    """The hash film with its finger called home: `home` counted as never used (story.named skips the place home),
    was left out, and the stage crashed on KeyError 'home'. Refused in the plan, it cannot reach the stage; counting
    it as used would still leave `x -> home` meaning two things."""
    with pytest.raises(story.Refusal, match=r"line 8: 'home' is a word of the changes .* like home_page"):
        story.parse_plan(read("home-plan.txt"), 1)
    for word in ("hold", "exit"):  # every word of the changes, as any kind of member
        with pytest.raises(story.Refusal, match=f"'{word}' is a word of the changes"):
            story.parse_plan(_add(HASH_PLAN, f"K {word} python\n x = 1\n"), 1)
    page = story.parse_plan(read("home-plan.txt").replace("C home |", "C home_page |"), 1)
    story.parse_chapter(read("home-ch1.txt").replace("home", "home_page"), page, 1)  # named another way, it works


@pytest.mark.parametrize("own, parts", [("buttons Back, URL", ("back", "url", "q")), ("buttons Url", ("url", "q")),
                                        ("select url | example.org", ("url", "q"))])
def test_finding_2_a_part_the_plan_names_url_wins_over_the_address_bar(own, parts):
    """Browser records that parsed at 3ca9267 parse the same: the plan's own part called url is that part, and the
    address is drawn in its bar as before, as no part."""
    s = screens.parse("p", "browser", ["title T", "url example.com", own, "column", "field q | Search"], 1)
    assert s.parts == parts and not s.address
    assert screens.laid(s).boxes.get("url") != (110, 48, screens.W - 140, 30)  # p.url is the plan's part, not the bar
    assert ">example.com<" in screens.svg(s, {})


def test_finding_3_a_member_the_h_line_names_is_not_left_out():
    """The hash plan with a lamp nobody uses, which the closing picture names: left out, plan.txt would still say
    'the lamp on'. The writer is told to use it instead; a lamp the H line does not name is left out as before."""
    named = _add(HASH_PLAN, LAMP).replace("the hasher idle", "the hasher idle, the lamp on")
    with pytest.raises(story.Refusal, match=r"no chapter uses lamp; .*the plan's H line names lamp"):
        writers.kept(HASH_CH, story.parse_plan(named, 1), 1, HASH_ASKED)
    plan = story.parse_plan(_add(HASH_PLAN, LAMP), 1)
    left = story.trimmed(plan, [story.named(writers.kept(HASH_CH, plan, 1, HASH_ASKED))])
    assert "lamp" not in left.cast and "lamp" not in story.plan_text(left)


def test_finding_4_a_drawing_and_a_window_of_one_id_are_refused_in_either_order():
    """The hash plan with a spreadsheet also called table: the window won, and the chapter, about the drawn table,
    was refused. Which one is meant cannot be told while the plan is read, so it is refused, whichever comes first."""
    window = "W table | the table in a spreadsheet | excel\n buttons Sort\n column\n field b0 | Bucket 0\n"
    with pytest.raises(story.Refusal, match="'table' is declared twice"):
        story.parse_plan(_add(HASH_PLAN, window), 1)
    with pytest.raises(story.Refusal, match="'table' is declared twice"):
        story.parse_plan(HASH_PLAN.replace("C card |", window + "C card |"), 1)


def test_finding_5_the_log_names_only_what_was_left_out():
    plan = story.parse_plan(_add(HASH_PLAN, LAMP, PAGE), 1)
    left = story.trimmed(plan, [story.named(writers.kept(HASH_CH, plan, 1, HASH_ASKED))])
    assert story.left_out(plan, left) == ["lamp", "page"]


@pytest.mark.parametrize("app", ["sheets", "spreadsheet", "Spreadsheets", "desktop", "window", "win", "Google Sheets"])
def test_finding_6_another_kind_of_application_is_refused_not_drawn_as_one_vendors(app):
    with pytest.raises(story.Refusal, match=f"app {app.strip().lower()!r} is not one of windows, browser, excel"):
        screens.parse("w", app, ["title T", "column", "field a | A"])


@pytest.mark.parametrize("app", ["Browsers", "web browser", "Chrome", "firefox", "Safari", "Edge"])
def test_finding_6_a_browser_named_another_way_is_the_browser(app):
    assert screens.parse("w", app, ["title T", "url example.com"]).app == "browser"


def test_the_plan_prompt_says_the_address_bar_is_a_part_and_the_screen_is_drawn_once():
    prompt = (Path(writers.__file__).parent / "prompts" / "plan.md").read_text()
    assert "a browser's address bar, the part url" in prompt and "no C line draws that application" in prompt


def test_the_plan_prompt_starts_from_how_the_field_teaches_it_and_names_no_source():
    """The owner, 2 December: ground a film in canonical, established knowledge and terminology. The plan's writer
    recalls the field's own example, order and terms from what it knows, and names no source: it has read nothing,
    and an invented citation is worse than none."""
    from film import taste
    rules = {r.id: r for r in taste.load()}
    say_69 = rules["6.9"].say_for("plan")
    say_37 = rules["3.7"].say_for("plan")
    assert say_69 is not None and say_37 is not None
    raw_plan = (Path(writers.__file__).parent / "prompts" / "plan.md").read_text()
    prompt = " ".join(taste.fill_prompt(raw_plan, "plan").split())
    assert " ".join(say_69.split()) in prompt
    assert " ".join(say_37.split()) in prompt
    assert "name no book, author or source" in prompt and "an invented citation is worse than none" in prompt
    # what the field's treatment cost when measured: TCP chapters ran to 214 words carrying every flag, and more terms
    # meant more refused chapters. A minute carries little of a textbook treatment, a chapter keeps to six terms, and
    # a plural or hyphened form is the term itself (plans nesting "public key" in "public-key encryption" were refused)
    assert "Leave most textbook treatment out" in prompt and "only what one minute can say and show" in prompt
    assert "Terms: up to six per chapter" in prompt
    assert "a plural or hyphened form is the same term" in prompt
    raw_chapter = (Path(writers.__file__).parent / "prompts" / "chapter.md").read_text()
    chapter = " ".join(taste.fill_prompt(raw_chapter, "chapter").split())
    assert "*like this*, spelled as its H line spells it" in chapter
    assert "A term the request names is marked in the first sentence that says it" in chapter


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
    with pytest.raises(story.Refusal, match="no chapter uses auth_server, ip_card, resolver, root_server"):
        story.trimmed(plan, [{"browser"}])
    assert story.trimmed(plan, [set(plan.cast)]) is plan  # nothing idle: the plan as it was
