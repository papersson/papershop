"""A note on a chapter that uses a figure (make.redo with figure.asked, writers.growing, make.grow): the
writer is told the figure's parts; a part it names that the figure lacks is drawn by the drawer after
everything the figure has; a note that cannot be met stops with one line and changes nothing. No model is
called: the writer's and the drawer's answers are given, and the chapter's film is not made."""
from __future__ import annotations

import asyncio
import json

import pytest

from film import figure, make, story, words, writers
from test_figure import CARD, HASH, HASH_PLAN, SVG, swap

NEW = swap(HASH, "> hashing.look sum\n", "> hashing.look sum\n> hashing.draw back_arrow\n")  # a part the figure lacks
ARROW = '<path id="back_arrow" data-draw="" d="M 1400 1000 L 300 1000" fill="none" stroke="ink" stroke-width="6"/>'


class Staged:
    """A chapter as lint.seen stages it, faked: the folder's chapter as parsed, and its text and figure for repr."""

    def __init__(self, root):
        self.text = (root / "ch1.txt").read_text() + (root / "cast/hashing.svg").read_text()
        self.ch = story.parse_chapter((root / "ch1.txt").read_text(), make.Folder(root).plan(), 1, idle=False)

    def __repr__(self):
        return self.text


def parsed(text: str) -> story.Chapter:
    return story.parse_chapter(text, story.parse_plan(HASH_PLAN, 1, SVG), 1)


class Redo:
    """A film folder with the hash figure, and fakes for the writer, the drawer, lint and the chapter's making.
    The writer gives `chapter` (or, given a list, its first answer and then its repaired one), as writers.write does:
    a refused answer gets one repair turn, whose message is kept in `repairs`."""

    def __init__(self, monkeypatch, tmp_path, chapter=HASH, drawer=(ARROW,), lint=None):
        self.root, self.prompts, self.drawn, self.drawer = tmp_path / "film", [], [], list(drawer)
        self.answers, self.repairs, self.lint = chapter if isinstance(chapter, list) else [chapter], [], lint or {}
        (self.root / "cast").mkdir(parents=True)
        for name, text in {"plan.txt": HASH_PLAN, "ch1.txt": HASH, "cast/hashing.svg": SVG["hashing"],
                           "cast/card.txt": CARD, "request.txt": "where a key goes in a hash table\n"}.items():
            (self.root / name).write_text(text)
        self.before = self.files()
        mp = monkeypatch
        mp.setattr(writers, "warm", lambda *a, **k: None)
        mp.setattr(words, "start", lambda: None)
        mp.setattr(writers, "write", self.write)
        mp.setattr(writers, "ask", self.ask)
        mp.setattr(make, "chapter", self.chapter)
        mp.setattr(make, "finish", self.finish)
        # `film lint` faked: a finding (key -> what it says) wherever its key is in what is linted. `lints` records
        # what lint was made of: the last version, the answer, the film as written (with its figure as drawn)
        self.lints = []

        def seen(root, only=None):
            self.lints.append("film" if self.lints else "last")
            return [Staged(root)]
        mp.setattr(make.lint, "seen", seen)
        mp.setattr(make, "findings_of", lambda seens: [((k, i), v) for k, v in self.lint.items()
                                                       for i in range(repr(seens).count(k))])
        mp.setattr(make.Lints, "answer", lambda me, plan, ch: (self.lints.append("answer"), make.fresh(
            make.findings_of(me.seens), make.findings_of([repr(ch)])))[1])

    def write(self, prompt, check, *a, **k):
        self.prompts.append(prompt)
        text = self.answers[0]
        try:
            return check(text), text
        except story.Refusal as r:
            self.repairs.append(str(r))
            text = self.answers[min(1, len(self.answers) - 1)]
            return check(text), text

    def files(self) -> dict[str, bytes]:
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file() and str(p.relative_to(self.root)) != "attempts.jsonl"
        }

    def attempts(self) -> list[dict[str, object]]:
        p = self.root / "attempts.jsonl"
        return [json.loads(line) for line in p.read_text().splitlines()] if p.is_file() else []

    def ask(self, prompt, model="sonnet", on_line=None):
        self.drawn.append(prompt)
        return self.drawer[min(len(self.drawn), len(self.drawer)) - 1]

    async def chapter(self, film, n, write, fresh=True):
        ch, text = write()
        if fresh:
            film.f.write(f"ch{n}.txt", text)
        return ch, None

    async def finish(self, film, entries):
        pass

    def run(self, note="draw the key's way back"):
        asyncio.run(make.redo(self.root, 1, note))


def test_the_writer_of_a_redo_is_told_the_figures_parts_by_name(monkeypatch, tmp_path):
    r = Redo(monkeypatch, tmp_path)
    r.run()
    prompt = r.prompts[0]
    for part in figure.parse("hashing", "", SVG["hashing"]).parts:
        assert f"    {part}: " in prompt, part
    assert '    sum: a text reading "15 + 23 + 12", lying on func, hidden at first' in prompt
    assert '    title: a text reading "owl goes to slot ?"\n' in prompt  # on the paper
    assert "    in_arrow: a line drawn along its stroke (draw it)" in prompt and "    in_slot0: a place" in prompt
    assert "hashing.write text (new text)" in prompt and "an illustrator adds it to the diagram" in prompt
    assert "The diagram does not draw card" in prompt
    assert prompt.endswith(f"which the note is on; keep what the note does not ask to revise:\n{HASH.strip()}\n")


def test_a_new_part_is_drawn_after_everything_the_figure_had(monkeypatch, tmp_path, capsys):
    r = Redo(monkeypatch, tmp_path, chapter=NEW)
    r.run()
    assert len(r.drawn) == 1
    asked = r.drawn[0].split("The new parts to draw")[1]
    assert "  back_arrow: a line the chapter draws along its length" in asked
    assert asked.count(": a ") == 1  # that one part, and nothing the figure has
    assert "> hashing.draw back_arrow" in asked and "always makes the same number" in asked
    old, now = SVG["hashing"], (r.root / "cast" / "hashing.svg").read_text()
    assert now.startswith(old[:old.rindex("</svg>")]) and now.endswith("</svg>\n")  # every earlier byte, in order
    assert now.count(ARROW) == 1
    assert (r.root / "ch1.txt").read_text() == NEW
    got = make.Folder(r.root).plan().figures["hashing"]  # the folder's figure passes its own parser
    assert "back_arrow" in got.drawn
    assert '"added": {"hashing": ["back_arrow"]}' in capsys.readouterr().err


def test_a_note_that_needs_nothing_new_leaves_the_figure_as_it_was(monkeypatch, tmp_path):
    changed = swap(HASH, "Added up, those three make fifty.", "Added together, those three make fifty.")
    r = Redo(monkeypatch, tmp_path, chapter=changed)
    svg = r.root / "cast" / "hashing.svg"
    stamp = svg.stat().st_mtime_ns
    r.run("say it plainer")
    assert r.drawn == [] and svg.read_bytes() == SVG["hashing"].encode() and svg.stat().st_mtime_ns == stamp
    assert (r.root / "ch1.txt").read_text() == changed


def test_a_drawer_refused_twice_stops_with_one_line_and_changes_nothing(monkeypatch, tmp_path):
    over = '<text id="back_arrow" x="120" y="150" font-size="56">covers the title</text>'  # not a line, and over words
    r = Redo(monkeypatch, tmp_path, chapter=NEW, drawer=(over, over))
    with pytest.raises(SystemExit) as e:
        r.run()
    line = str(e.value.code)
    assert len(r.drawn) == 2 and "The parser refused it:" in r.drawn[1]  # the retry is told why
    assert "\n" not in line and line.startswith("redo: the note needed new parts (back_arrow in the figure hashing)")
    assert f"edit {r.root / 'cast/hashing.svg'} and {r.root / 'ch1.txt'}, then run: film render {r.root}" in line
    assert r.files() == r.before
    rows = r.attempts()
    assert len(rows) == 2
    assert [(row["command"], row["for"], row["chapter"], row["drawing"], row["writer"], row["attempt"], row["repair"], row["accepted"], row["taken"]) for row in rows] == [
        ("redo", "drawing", 1, "hashing", 1, 1, False, False, False),
        ("redo", "drawing", 1, "hashing", 1, 2, True, False, False),
    ]
    assert all(row["text"] == over and row["refusals"] and all(ref["id"] in story.REFUSAL_IDS for ref in row["refusals"]) for row in rows)


def test_a_writer_that_keeps_naming_a_part_wrongly_stops_with_one_line(monkeypatch, tmp_path):
    wrong = swap(HASH, "> hashing.write sum (50) @fifty", "> hashing.write func (50) @fifty")  # func is a group
    r = Redo(monkeypatch, tmp_path, chapter=wrong)
    with pytest.raises(SystemExit) as e:
        r.run()
    line = str(e.value.code)
    assert "\n" not in line and line.startswith("redo: chapter 1's 3 writers each wrote lines the parser refused")
    assert len(r.prompts) == 3 and "A writer before you was refused for this" in r.prompts[2]
    assert r.drawn == [] and r.files() == r.before


def test_a_new_part_starts_unseen_and_a_sentence_brings_it_in():
    """A new text the drawer left showing would give its words away before their sentence; one the writer only
    writes, never shows, would never be seen."""
    fig = figure.parse("hashing", "", SVG["hashing"])
    seen = figure.parse("hashing", "", figure.grown(SVG["hashing"], '<text id="answer" x="960" y="1000" font-size="48">0</text>'))
    with pytest.raises(story.Refusal, match="answer would be seen before its sentence: mark it data-hidden"):
        figure.check_added(fig, {"answer": "text"}, seen)
    plan = story.parse_plan(HASH_PLAN, 1, SVG)
    only_written = swap(HASH, "> hashing.look sum\n", "> hashing.write answer (50)\n")
    with pytest.raises(story.Refusal, match="answer: new in hashing, so unseen until a sentence brings it in"):
        writers.growing(only_written, plan, 1)


# Round two: the breakers' probes (break-28, break-29), as what must hold --------------------------------

def stops(r, note="draw the key's way back") -> str:
    """redo stops with one plain line, and the folder is as it was."""
    with pytest.raises(SystemExit) as e:
        r.run(note)
    line = str(e.value.code)
    assert "\n" not in line and line.startswith("redo:"), line
    assert r.files() == r.before
    return line


LOOSE = '<text x="1500" y="1060" font-family="Geist" font-size="48" fill="ink">seen at once</text>'
EXTRA = '<rect id="extra_box" x="1500" y="700" width="200" height="120" fill="accent"/>'
MANY = "\n".join(f'<rect id="x{k}" data-hidden="" x="{1450 + 30 * k}" y="700" width="20" height="20" fill="muted"/>'
                 for k in range(10))


@pytest.mark.parametrize("extra,why", [(LOOSE, "a <text> with no id was not asked for"),
                                       (EXTRA, "id='extra_box' was not asked for"),
                                       (MANY, "id='x0' was not asked for")])
def test_a_drawer_adds_only_the_parts_asked_for(monkeypatch, tmp_path, extra, why):
    """A: an element with no id, with another id, or more of them, is refused, and the retry is told why."""
    r = Redo(monkeypatch, tmp_path, chapter=NEW, drawer=(ARROW + "\n" + extra, ARROW))
    r.run()
    assert len(r.drawn) == 2 and why in r.drawn[1].split("The parser refused it:")[1]
    assert (r.root / "cast/hashing.svg").read_text() == figure.grown(SVG["hashing"], ARROW)


TWO_PLAN = HASH_PLAN.replace("F hashing |", "F replication | a log entry copied from the leader to its followers\nF hashing |")


def test_the_cap_is_for_one_note_across_its_figures():
    plan = story.parse_plan(TWO_PLAN, 1, SVG)
    text = swap(HASH, "> hashing.look sum\n", "> hashing.show extra_0, extra_1, extra_2, extra_3\nB More.\nS The copies "
                "go out to every follower now.\n> replication.show extra_0, extra_1, extra_2, extra_3\n")
    with pytest.raises(story.Refusal, match=f"8 new parts .* a note adds at most {figure.MOST_NEW}"):
        writers.growing(text, plan, 1)


DROPPED = swap(swap(NEW, "> hashing.look func, key @fifteen\n", ""), "> hashing.show mod @remainder", "> hashing.show mod @divide")


def test_what_the_note_did_not_ask_to_change_goes_back_to_the_writer_once(monkeypatch, tmp_path, capsys):
    """B: a writer that drops a look and moves an anchor is told so in its one repair turn, with lint's new findings;
    its second answer is taken as it is, and the last line says truly what is gone or moved and what lint finds."""
    r = Redo(monkeypatch, tmp_path, chapter=[DROPPED, DROPPED], lint={"twenty-three": "read: a ring lit too briefly"})
    (r.root / "ch1.txt").write_text(HASH.replace("fifteen, twenty-three", "fifteen, twenty-two"))
    r.before = r.files()
    r.run()
    told = r.repairs[0]
    assert "hashing.look func,key" not in told  # its sentence's words changed: not held to it
    assert "sentence 8: `hashing.show mod` moved from @remainder to @divide" in told
    assert "a sentence may carry three changes" in told.lower() and "read: a ring lit too briefly" in told
    assert "Keep as you have it any change the note itself asks to remove or move; restore only the others" in told
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert line.startswith("redo: kept ") and "gone or moved: sentence 8" in line and "new lint: read: a ring" in line
    assert (r.root / "ch1.txt").read_text() == DROPPED


def test_lint_is_made_of_the_last_version_the_answer_and_the_film_as_written(monkeypatch, tmp_path, capsys):
    """The one lint, three times: the last line's is of the folder, with the figure as the drawer drew it."""
    r = Redo(monkeypatch, tmp_path, chapter=NEW, lint={"M 1400 1000": "late: the arrow lands late"})
    r.run()
    assert r.lints == ["last", "answer", "film"]  # with a repair too: the repaired answer is taken, not linted
    assert "new lint: late: the arrow lands late" in capsys.readouterr().out  # only the drawn arrow carries it
    steps = [json.loads(x)["step"] for x in (r.root / "times.jsonl").read_text().splitlines()]
    assert {"ch1 lint last", "ch1 answer", "ch1 lint answer", "ch1 grow", "ch1 lint film"} <= set(steps)


def test_two_findings_of_one_rule_in_one_sentence_are_two():
    was = [(("late", (1, ("a",), 1), "dns"), "one")]
    assert make.fresh(was, was + was) == ["one"] and make.fresh(was, was) == []
    other = [(("late", (1, ("a",), 1), "key"), "about another thing")]
    assert make.fresh(was, other) == ["about another thing"]


def test_a_card_that_is_gone_or_reworded_between_kept_sentences_is_named():
    """Audit 4, finding 2: a redo lost its end card while the last line said `kept 20 of 20 changes`. A card of the
    last version whose sentences round it are kept is counted and named like any change that is gone."""
    ended = HASH + "T Three questions, one answer\n"
    base = make.lost(parsed(ended), parsed(ended))
    assert base[0] == base[1] and base[2] == []
    n = len(parsed(ended).sentences)
    kept_, total, gone = make.lost(parsed(ended), parsed(HASH))  # the end card dropped
    assert total == base[1] and kept_ == total - 1
    assert gone == [f"the card after sentence {n}: `T Three questions, one answer` is gone"]
    mid = swap(swap(ended, "T Same key, same slot\n", ""), "T Where does owl go?", "T Where does an owl go?")
    kept_, total, gone = make.lost(parsed(ended), parsed(mid), first=4)
    assert kept_ == total - 2 and gone == ["the card before sentence 5: `T Where does owl go?` became `T Where does an owl go?`",
                                           "the card before sentence 15: `T Same key, same slot` is gone"]
    # a sentence beside the card rewritten: where the card goes is the note's, and it is not counted
    moved = swap(ended, "S So owl travels along the road to slot zero, and rests there.",
                 "S So owl travels to slot zero, and rests there.")
    kept_, total, gone = make.lost(parsed(ended), parsed(swap(moved, "T Same key, same slot\n", "")))
    assert not [g for g in gone if "card" in g]


def test_a_redo_that_drops_a_card_has_it_named_in_its_repair_turn(monkeypatch, tmp_path):
    dropped = swap(HASH, "T Same key, same slot\n", "")
    r = Redo(monkeypatch, tmp_path, chapter=[dropped, HASH])
    r.run("say it plainer")
    assert len(r.repairs) == 1 and "`T Same key, same slot` is gone" in r.repairs[0]


def test_a_sentence_said_twice_pairs_in_order_and_commas_do_not_count():
    twice = swap(HASH, "> card.matched @there\n", "> card.matched @there\nS Fifty leaves remainder zero again, so we look "
                 "in slot zero first.\n> card.in_hand (slot 1) @zero\n")
    assert make.lost(parsed(twice), parsed(twice))[2] == []
    comma = swap(swap(HASH, "Added up, those three make fifty.", "Added up those  three, make fifty."),
                 "> hashing.write sum (50) @fifty\n", "> hold\n")
    assert make.lost(parsed(HASH), parsed(comma))[2] == ["sentence 6: `hashing.write sum (50)` is gone"]


def test_an_inserted_copy_of_a_sentence_shifts_nothing():
    """Breaker 32, finding 2: a copy of one sentence inserted before it; every change of the last version is kept."""
    x = "S Fifty leaves remainder zero again, so we look in slot zero first.\n"
    twice = swap(HASH, "> card.matched @there\n", "> card.matched @there\n" + x + "> card.in_hand (slot 1) @zero\n")
    ins = swap(twice, "S To find owl later", x.rstrip("\n") + "\n> hold\nS To find owl later")
    kept_, total, gone = make.lost(parsed(twice), parsed(ins))
    assert gone == [] and kept_ == total


@pytest.mark.parametrize("old,new", [
    ("> hashing.look func, key @fifteen", "> hashing.look key, func @fifteen"),  # the parts in another order
    ("> hashing.look func, key @fifteen", "> hashing.look func,key @fifteen"),  # spacing
    ("> hashing.write sum (50) @fifty", "> hashing.write sum (50) @Fifty"),  # case of the anchor
    ("> hashing.write title (owl goes to slot 0) @zero", "> hashing.write title (owl goes to slot 0) @zero#1")])
def test_the_same_change_as_parsed_is_kept(old, new):
    """Breaker 32, finding 3."""
    kept_, total, gone = make.lost(parsed(HASH), parsed(swap(HASH, old, new)))
    assert gone == [] and kept_ == total


def test_one_of_two_identical_changes_removed_is_one_gone():
    """Breaker 32, finding 4."""
    dup = swap(HASH, "> hashing.look func, key @fifteen\n", "> hashing.look func, key @fifteen\n> hashing.look func, key @fifteen\n")
    one = swap(dup, "> hashing.look func, key @fifteen\n> hashing.look func, key @fifteen\n", "> hashing.look func, key @fifteen\n")
    kept_, total, gone = make.lost(parsed(dup), parsed(one))
    assert (kept_, total) == (total - 1, total) and gone == ["sentence 5: `hashing.look func,key` is gone"]


def test_a_value_with_an_at_sign_does_not_garble_a_move():
    """Breaker 32, finding 9: the move names the words, whatever the value holds."""
    at = swap(HASH, "> hashing.write title (owl goes to slot 0) @zero", "> hashing.write title (owl @ slot 0) @zero")
    moved = swap(at, "(owl @ slot 0) @zero", "(owl @ slot 0) @Fifty")
    assert make.lost(parsed(at), parsed(moved))[2] == ["sentence 9: `hashing.write title (owl @ slot 0)` moved from @zero to @Fifty"]


def test_sentences_are_numbered_as_film_lint_numbers_them():
    gone = swap(HASH, "> hashing.look func, key @fifteen\n", "")
    assert make.lost(parsed(HASH), parsed(gone), first=12)[2] == ["sentence 17: `hashing.look func,key` is gone"]


def test_a_film_wide_finding_is_not_new_when_a_sentence_is_reworded(monkeypatch):
    """Breaker 32, finding 6: `length` is about the film, whichever sentence it is put on."""
    class S:
        def __init__(self, text):
            self.ch = parsed(text)
    reworded = swap(HASH, "Here is a card with one key on it, the word owl.", "Here is one card, and the key on it is owl.")
    f = {"sentence": 1, "seconds": 0.0, "chapter": 1, "rule": "length", "who": "film", "says": "the film runs 70.0 s of the 60 s asked", "fix": ""}
    monkeypatch.setattr(make.lint, "findings", lambda seens, only=None: [f])
    assert make.fresh(make.findings_of([S(HASH)]), make.findings_of([S(reworded)])) == []
    assert make.findings_of([]) == []


def test_a_last_version_that_does_not_stage_stops_before_anything(monkeypatch, tmp_path):
    """Breaker 32, finding 1: one line, the writer never asked, the folder as it was."""
    r = Redo(monkeypatch, tmp_path, chapter=NEW)

    def seen(root, only=None):
        raise make.refused(f"{root / 'ch1.txt'} line 17: func is not a <text>")
    monkeypatch.setattr(make.lint, "seen", seen)
    line = stops(r)
    assert line.startswith("redo: the last version does not stage") and "func is not a <text>" in line
    assert r.prompts == [] and r.drawn == []


@pytest.mark.parametrize("change", ['stroke-opacity="0"', 'fill-opacity="0" stroke-opacity="0"', 'stroke="none"',
                                    'stroke-width="0"'])
def test_an_added_line_that_draws_nothing_is_refused(monkeypatch, tmp_path, change):
    """Breaker 32, finding 7."""
    ghost = (ARROW.replace('stroke="ink"', change) if change == 'stroke="none"' else
             ARROW.replace('stroke-width="6"', change) if change == 'stroke-width="0"' else ARROW.replace("/>", f" {change}/>"))
    r = Redo(monkeypatch, tmp_path, chapter=NEW, drawer=(ghost, ARROW))
    r.run()
    assert "back_arrow draws nothing" in r.drawn[1] and ghost not in (r.root / "cast/hashing.svg").read_text()


def test_a_bare_left_is_dropped_and_keep_is_no_aside():
    _, said = writers.asides(NEW + "LEFT\nLEFT |\n")
    assert said["LEFT"] == [] and "KEEP" not in writers.ASIDES


def test_an_added_part_hidden_for_good_is_refused(monkeypatch, tmp_path):
    ghost = ARROW.replace('stroke-width="6"', 'stroke-width="6" opacity="0"')
    r = Redo(monkeypatch, tmp_path, chapter=NEW, drawer=(ghost, ARROW))
    r.run()
    assert "back_arrow has opacity under 1" in r.drawn[1]


def test_a_dropped_look_in_a_sentence_left_as_it_was_is_named():
    gone = swap(HASH, "> hashing.look func, key @fifteen\n", "")
    kept_, total, lost = make.lost(parsed(HASH), parsed(gone))
    assert (kept_, total) == (total - 1, total) and lost == ["sentence 5: `hashing.look func,key` is gone"]


def test_a_note_the_film_cannot_hold_is_declined_in_one_line(monkeypatch, tmp_path):
    """C: the writer may answer that the note asks for what a figure cannot hold; redo stops with its line."""
    r = Redo(monkeypatch, tmp_path, chapter="CANNOT a photo of a server | a figure holds drawn lines, shapes and texts, no photo\n")
    line = stops(r, "add a photo of a server")
    assert line.startswith("redo: the note cannot be met in this film: a photo of a server | a figure holds") and r.drawn == []
    assert "no photo or image, no second picture" in r.prompts[0] and "CANNOT <what the note asks>" in r.prompts[0]


def test_a_note_met_in_part_says_what_was_left_out(monkeypatch, tmp_path, capsys):
    r = Redo(monkeypatch, tmp_path, chapter=NEW + "LEFT the spinning | a figure's parts do not spin\n")
    r.run()
    assert "left out: the spinning | a figure's parts do not spin" in capsys.readouterr().out
    assert "LEFT" not in (r.root / "ch1.txt").read_text()


@pytest.mark.parametrize("who,error", [("drawer", TimeoutError("the drawer took too long")),
                                       ("drawer", RuntimeError("claude exited before answering (code 1)")),
                                       ("writer", RuntimeError("claude wrote nothing for 60 s"))])
def test_a_call_that_raises_is_one_line(monkeypatch, tmp_path, who, error):
    """D: never a traceback."""
    r = Redo(monkeypatch, tmp_path, chapter=NEW)

    def boom(*a, **k):
        raise error
    monkeypatch.setattr(writers, "ask" if who == "drawer" else "write", boom)
    assert str(error).split(" (")[0] in stops(r)


@pytest.mark.parametrize("ending", ["</svg >\n", "</svg>\n<!-- the end, </svg> -->\n", "</svg>"])
def test_the_root_end_is_found_by_the_parser(monkeypatch, tmp_path, ending):
    """D: the new part goes before the root's own end tag, however it is written and whatever comes after it."""
    r = Redo(monkeypatch, tmp_path, chapter=NEW)
    svg = SVG["hashing"].replace("</svg>\n", ending)
    (r.root / "cast/hashing.svg").write_text(svg)
    r.run()
    now = (r.root / "cast/hashing.svg").read_text()
    cut = svg.index("</svg")
    assert now.startswith(svg[:cut]) and now.endswith(svg[cut:]) and "back_arrow" in make.Folder(r.root).plan().figures["hashing"].drawn


def test_a_crlf_figure_keeps_every_byte_and_its_new_lines_end_in_crlf(monkeypatch, tmp_path):
    """E."""
    r = Redo(monkeypatch, tmp_path, chapter=NEW)
    crlf = SVG["hashing"].replace("\n", "\r\n").encode()
    (r.root / "cast/hashing.svg").write_bytes(crlf)
    r.run()
    now = (r.root / "cast/hashing.svg").read_bytes()
    assert now == crlf[:crlf.rindex(b"</svg>")] + f"  {ARROW}\r\n".encode() + b"</svg>\r\n"


LONG = swap(NEW, "> hashing.write title (owl goes to slot 0) @zero",
            "> hashing.write title (owl goes to slot 0 and then very far along beyond every edge of the frame) @zero")


def test_a_fault_that_is_not_about_a_new_part_is_the_writers(monkeypatch, tmp_path):
    """F: refused to the writer before anything is drawn; the drawer is never asked to mend it."""
    r = Redo(monkeypatch, tmp_path, chapter=LONG)
    line = stops(r)
    assert r.drawn == [] and "runs out of" in r.repairs[0] and "drawer" not in line


THROUGH = '<path id="back_arrow" data-draw="" d="M 0 150 L 1920 150" fill="none" stroke="ink" stroke-width="40"/>'


def test_what_a_new_part_does_to_the_figure_is_checked_after_drawing(monkeypatch, tmp_path):
    """G: a drawing that passes the additions' own checks but lies over the title's words, once drawn, is refused to
    its drawer: a grow that skipped this check would keep it."""
    r = Redo(monkeypatch, tmp_path, chapter=NEW, drawer=(THROUGH, THROUGH))
    stops(r)
    assert "back_arrow" in r.drawn[1].split("The parser refused it:")[1] and "title" in r.drawn[1].split("The parser refused it:")[1]
    rows = r.attempts()
    assert len(rows) == 2
    assert [row["repair"] for row in rows] == [False, True]
    assert all(row["text"] == THROUGH and not row["accepted"] and not row["taken"] for row in rows)
    assert all(any(ref["id"] == "unreadable_text" for ref in row["refusals"]) for row in rows)


REP_ARROW = '<path id="rep_line" data-draw="" d="M 100 1040 L 600 1040" fill="none" stroke="ink" stroke-width="6"/>'


def _two(monkeypatch, tmp_path, drawer):
    text = swap(NEW, "B The remainder picks the slot.\n", "B Copies go out.\nS The copies go out to every follower "
                "now.\n> replication.draw rep_line\nB The remainder picks the slot.\n")
    r = Redo(monkeypatch, tmp_path, chapter=text, drawer=drawer)
    (r.root / "plan.txt").write_text(TWO_PLAN)
    (r.root / "cast/replication.svg").write_text(SVG["replication"])
    (r.root / "ch1.txt").write_text(text.replace("> hashing.draw back_arrow\n", "").replace("> replication.draw rep_line",
                                                                                             "> hold"))
    r.before = r.files()
    return r


def test_with_two_figures_each_is_checked_after_its_own_drawing(monkeypatch, tmp_path):
    """F: hashing's fault goes back to hashing's drawer, and replication's drawer is asked once, for its own."""
    r = _two(monkeypatch, tmp_path, (THROUGH, ARROW, REP_ARROW))
    r.run()
    assert ["The diagram as it is now:\n<svg" in p for p in r.drawn] == [True] * 3
    assert "back_arrow" in r.drawn[1] and "rep_line" in r.drawn[2].split("The new parts to draw")[1]
    figs = make.Folder(r.root).plan().figures
    assert "back_arrow" in figs["hashing"].drawn and "rep_line" in figs["replication"].drawn


@pytest.mark.parametrize("line,said", [
    ("> hashing.show in_slot0", "hashing has no part 'in_slot0'"),  # a place
    ("> hashing.show head", "hashing has no part 'head'"),  # a marker in <defs>
    ("> hashing.show card", "hashing has no part 'card'"),  # another member's id
    ("> hashing.move key -> sum", "hashing has no place 'sum'"),  # a part used as a place
    ("> hashing.show sum_", "hashing has no part 'sum_' (did you mean sum?)"),  # an old part's near name
])
def test_a_name_in_another_role_is_no_new_part(line, said):
    """F: refused in the full parser's words, never with a line of the drawing or a stand-in among the parts."""
    plan = story.parse_plan(HASH_PLAN, 1, SVG)
    assert figure.asked(line + "\n", plan) == {}
    with pytest.raises(story.Refusal) as e:
        writers.growing(swap(NEW, "> hashing.look sum\n", line + "\n"), plan, 1)
    assert said in str(e.value) and "cast/hashing.svg" not in str(e.value) and "back_arrow" not in str(e.value)


def test_lints_keep_preserves_mark_written_spelling():
    """`code.mark 01` rewritten as `code.mark 1` is reported as ``code.mark 01` is gone` by lost() and Lints.keep."""
    from film.direction import InstanceName, Mark, MemberId
    plan = story.parse_plan(
        "T Code mark\nR Rule.\nX Example 1.\nL paper\n"
        "C card | card | face | rest, lit | small\n"
        "K code python\n line one\n line two\n"
        "H 1 Point. | | opens: card | closes: code\n",
        1,
    )
    s_old = story.Sentence("Mark the first line.", ("Mark", "the", "first", "line"), (), (Mark(InstanceName(MemberId("code")), 1, "01"),), 0)
    s_new = story.Sentence("Mark the first line.", ("Mark", "the", "first", "line"), (), (Mark(InstanceName(MemberId("code")), 1, "1"),), 0)
    ch_old = story.Chapter(1, ("b",), (s_old,))
    ch_new = story.Chapter(1, ("b",), (s_new,))
    assert make.lost(ch_old, ch_new) == (0, 1, ["sentence 1: `code.mark 01` is gone"])

    lints = object.__new__(make.Lints)
    lints.n, lints.first, lints.lastCh, lints.before, lints.steps = 1, True, ch_old, 0, []
    lints.answer = lambda used, ch: []
    with pytest.raises(story.Refusal) as exc:
        lints.keep("B b\nS Mark the first line.\n> code.mark 1\n", ch_new, plan)
    assert exc.value.id == "kept_lost"
    assert "`code.mark 01` is gone" in exc.value.reason
