"""A note on a chapter that uses a figure (make.redo with figure.asked, writers.growing, make.grow): the
writer is told the figure's parts; a part it names that the figure lacks is drawn by the drawer after
everything the figure has; a note that cannot be met stops with one line and changes nothing. No model is
called: the writer's and the drawer's answers are given, and the chapter's film is not made."""
from __future__ import annotations

import asyncio

import pytest

from film import figure, make, story, words, writers
from test_figure import CARD, HASH, HASH_PLAN, SVG, swap

NEW = swap(HASH, "> hashing.look sum\n", "> hashing.draw back_arrow\n")  # a sentence draws a part the figure lacks
ARROW = '<path id="back_arrow" data-draw="" d="M 1400 1000 L 300 1000" fill="none" stroke="ink" stroke-width="6"/>'


class Redo:
    """A film folder with the hash figure, and fakes for the writer, the drawer and the chapter's making."""

    def __init__(self, monkeypatch, tmp_path, chapter=HASH, drawer=(ARROW,)):
        self.root, self.prompts, self.drawn, self.drawer = tmp_path / "film", [], [], list(drawer)
        (self.root / "cast").mkdir(parents=True)
        for name, text in {"plan.txt": HASH_PLAN, "ch1.txt": HASH, "cast/hashing.svg": SVG["hashing"],
                           "cast/card.txt": CARD, "request.txt": "where a key goes in a hash table\n"}.items():
            (self.root / name).write_text(text)
        self.before = self.files()
        mp = monkeypatch
        mp.setattr(writers, "warm", lambda *a, **k: None)
        mp.setattr(words, "start", lambda: None)
        mp.setattr(writers, "write", lambda prompt, check, *a, **k: (self.prompts.append(prompt), (check(chapter), chapter))[1])
        mp.setattr(writers, "ask", self.ask)
        mp.setattr(make, "chapter", self.chapter)
        mp.setattr(make, "finish", self.finish)

    def files(self) -> dict:
        return {str(p.relative_to(self.root)): p.read_bytes() for p in sorted(self.root.rglob("*")) if p.is_file()}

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
    assert "    in_arrow: a line drawn along its length" in prompt and "    in_slot0: a place" in prompt
    assert "hashing.write text (new words)" in prompt and "a drawer adds it to the figure" in prompt
    assert "The figure does not draw card" in prompt
    assert prompt.endswith(f"which the note is on; keep what the note does not ask to change:\n{HASH.strip()}\n")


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


def test_a_writer_that_keeps_naming_a_part_wrongly_stops_with_one_line(monkeypatch, tmp_path):
    wrong = swap(HASH, "> hashing.write sum (50) @fifty", "> hashing.write func (50) @fifty")  # func is a group
    r = Redo(monkeypatch, tmp_path, chapter=wrong)
    with pytest.raises(SystemExit) as e:
        r.run()
    line = str(e.value.code)
    assert "\n" not in line and line.startswith("redo: chapter 1's writer twice wrote lines the parser refused")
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


def test_a_note_may_ask_only_so_much_of_a_figure(monkeypatch, tmp_path):
    many = "".join(f"> hashing.show extra_{k}\n" for k in range(figure.MOST_NEW + 1))
    plan = story.parse_plan(HASH_PLAN, 1, SVG)
    with pytest.raises(story.Refusal, match=f"adds at most {figure.MOST_NEW}"):
        writers.growing(swap(HASH, "> hashing.look sum\n", many), plan, 1)
