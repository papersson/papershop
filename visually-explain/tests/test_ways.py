"""A film's ways of leading the eye (the plan's E line): `strong` holds the rest back hard, `underline` draws a line
under the text pointed at in place of a ring. With no E line every film is what it was, frame for frame."""
from __future__ import annotations

import dataclasses
import hashlib
import re
import subprocess
from pathlib import Path

import numpy as np
import pytest

from film import cast, lint, score, screens, story
from film.pictures import frames, stage
from test_legible import speak

FIX = Path(__file__).parent / "fixtures"
STAGE_FILMS = ("hash", "closure", "loan", "fridge", "tcp")
FIGURE_FILMS = ("HASH", "TCP")
# sha256 of every 7th frame's SVG, joined, made by the stage at 210fe9a, before a film could choose its ways
BEFORE = {"hash": "65922477c1f06f94", "closure": "854610bcedf27e29", "loan": "f695f04e5d919fac",
          "fridge": "ec484d1a9c592a5f", "tcp": "fcea75c0a9164033", "HASH": "c56e03f1d436c997", "TCP": "89e0a6cd5c7cc53e"}


def with_ways(text: str, ways: str) -> str:
    return re.sub(r"^(L .*)$", lambda m: f"{m[1]}\nE {ways}", text, count=1, flags=re.M) if ways else text


def fixture(name: str, ways: str = ""):
    """A fixture film staged, its plan given the E line `ways` (none: as it is)."""
    if name in FIGURE_FILMS:
        import test_figure as F
        plan, ch, spoken, tl = F.staged(with_ways(getattr(F, f"{name}_PLAN"), ways), getattr(F, name))
        return plan, ch, F.drawings_for(plan), tl
    plan = story.parse_plan(with_ways((FIX / name / "plan.txt").read_text(), ways), 1)
    ch = story.parse_chapter((FIX / name / "ch1.txt").read_text(), plan, 1)
    d = {i: screens.drawing(plan.screens[i]) if i in plan.screens else
         cast.parse_drawing((FIX / name / f"cast/{i}.txt").read_text(), plan.cast[i]) for i in story.named(ch) & set(plan.cast)}
    return plan, ch, d, stage.stage(ch, plan, d, [speak(s) for s in ch.sentences], cast.look(plan))


def digest(name: str, ways: str = "", every: int = 7) -> str:
    _, _, d, tl = fixture(name, ways)
    h = hashlib.sha256()
    for i in range(0, frames.frame_count(tl), every):
        h.update(stage.frame(tl, d, i).encode())
    return h.hexdigest()[:16]


@pytest.mark.parametrize("name", STAGE_FILMS + FIGURE_FILMS)
def test_with_no_E_line_every_frame_is_what_it_was(name):
    """The SVG of every 7th frame, byte for byte as before the ways existed: the same SVG is the same pixels."""
    assert digest(name) == BEFORE[name]


def test_the_parser_reads_the_ways_refuses_an_unknown_one_and_writes_them_back():
    text = (FIX / "hash" / "plan.txt").read_text()
    plan = story.parse_plan(with_ways(text, "strong, underline"), 1)
    assert plan.ways == ("strong", "underline") and cast.look(plan).ways == plan.ways
    assert story.parse_plan(story.plan_text(plan), 1).ways == plan.ways
    assert story.parse_plan(text, 1).ways == () and "\nE " not in story.plan_text(story.parse_plan(text, 1))
    with pytest.raises(story.Refusal, match="'glow': no such way of leading the eye; the ways are strong, underline"):
        story.parse_plan(with_ways(text, "strong, glow"), 1)
    with pytest.raises(story.Refusal, match="a second E line"):
        story.parse_plan(with_ways(with_ways(text, "strong"), "underline"), 1)


def pixels(tl, d, i: int, tmp: Path) -> np.ndarray:
    frames.still(tl, d, i / stage.FPS, tmp / "x.png")
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(tmp / "x.png"), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(1080, 1920, 3).astype(float)


def held_back(name: str, kind: str, tmp: Path):
    """Under `strong`, a moment one member of `kind` is wholly held back and still: how strong each of its pixels is
    drawn, as a share of the same frame with that member at full strength, against the paper."""
    _, _, d, tl = fixture(name, "strong")
    for i in range(0, frames.frame_count(tl), 5):
        t = i / stage.FPS
        a = next((a for a in tl.tracks if a.kind == kind and stage.presence(a, t) == 1
                  and abs(stage.light(a, t) - stage.STRONG_FILL) < 1e-6 and not any(m.t0 <= t <= m.t1 for m in a.moves)), None)
        if a and stage.camera(tl, t) == stage.camera(tl, t + 1 / stage.FPS):
            break
    full = dataclasses.replace(tl, tracks=tuple(dataclasses.replace(x, light=()) if x is a else x for x in tl.tracks))
    paper = np.array([int(tl.look.colours["paper"][k:k + 2], 16) for k in (1, 3, 5)], float)
    x, y, w, h = (round(v) for v in lint.view(tl, t, stage.place(a, t)))
    held, lit = (pixels(x_, d, i, tmp)[y:y + h, x:x + w] - paper for x_ in (tl, full))
    seen = np.abs(lit) > 60  # a channel the member moves far from the paper at full strength
    return held[seen] / lit[seen]


@pytest.mark.parametrize("name, kind", [("closure", "code"), ("hash", "drawing")])
def test_strong_holds_words_and_lines_at_a_sixth_and_masses_at_a_third(name, kind, tmp_path):
    """Measured from the frame's pixels: every pixel of the held-back member is still there (never to nothing) and
    none near full strength; its words and thin lines sit near a sixth, its panel or masses near a third."""
    share = held_back(name, kind, tmp_path)
    assert share.size > 500 and share.min() > 0.08 and share.max() < 0.45
    sixth, third = np.mean(np.abs(share - 1 / 6) < 0.05), np.mean(np.abs(share - 1 / 3) < 0.05)
    assert sixth > 0.2, f"{sixth:.2f} of its pixels near a sixth"
    if kind == "drawing":
        assert third > 0.2, f"{third:.2f} of its pixels near a third"


def test_underline_draws_under_the_marked_code_line_and_no_ring_anywhere():
    """The closure film marks code lines: with `underline`, a line in the accent under exactly the line's typed text,
    drawing itself left to right, and no band; in the hash film a pointed part's value is underlined, and no
    ring (lint's ring) is in any frame of either."""
    _, _, d, tl = fixture("closure", "underline")
    code = next(a for a in tl.tracks if a.kind == "code")
    s, r = code.marks[0]
    box = stage.place(code, s + 1)
    ink = re.compile(rf'<line x1="([\d.]+)" y1="([\d.]+)" x2="([\d.]+)" y2="[\d.]+" stroke="{tl.look.colours["accent"]}"')
    half, whole = (ink.search(stage.frame(tl, d, round((s + u) * stage.FPS))) for u in (stage.UNDERLINE / 2, 1.0))
    fs = box[3] / (len(code.lines) * stage.CODE_LINE + 2 * stage.CODE_PAD)
    text = code.lines[r]
    x0 = box[0] + stage.CODE_PAD * fs + (stage.CODE_GUTTER + len(text) - len(text.lstrip())) * stage.MONO * fs
    assert abs(float(whole[1]) - x0) < 1 and abs(float(whole[3]) - x0 - len(text.strip()) * stage.MONO * fs) < 1
    assert float(half[1]) == pytest.approx(x0, abs=1) and float(half[3]) < float(whole[3])
    for name in ("closure", "hash"):
        _, _, d, tl = fixture(name, "underline")
        accent = {tl.look.colours["accent"], tl.look.colours["field"]}
        assert not any(lint._walk(stage.frame(tl, d, i), accent)[2] for i in range(0, frames.frame_count(tl), 4))
    _, ch, d, tl = fixture("hash", "underline")
    k = next(k for k, x in enumerate(ch.sentences) if any(c.verb == "point" and c.value for c in x.changes))
    t, i = stage.still(tl, k)
    assert ink.search(stage.frame(t, d, i)), "the value said of the pointed part is underlined"
    from film import figure as notation
    plan, ch, d, tl = fixture("TCP", "underline")  # a figure's text looked at: underlined from its first letter to its last
    k = next(k for k, x in enumerate(ch.sentences) if any(c.verb == "f.look" and c.what == "synack_label" for c in x.changes))
    t, i = stage.still(tl, k)
    fig = plan.figures["handshake"]
    (x, y, w, h), _ = notation.text_box(fig.parts["synack_label"], fig.matrix[fig.parts["synack_label"]])
    ink = re.compile(rf'<line x1="([\d.]+)" y1="([\d.]+)" x2="([\d.]+)" y2="[\d.]+" stroke="{tl.look.colours["accent"]}"')
    lines = ink.findall(stage.frame(t, d, i))
    assert [(float(a), float(b), float(c)) for a, b, c in lines] == [pytest.approx((x, y + h, x + w), abs=0.1)]


@pytest.mark.parametrize("name", ["hash", "closure", "loan", "HASH"])
def test_lint_and_the_card_give_the_same_answers_with_and_without_the_ways(name):
    """The rules that read what is lit, quiet or pointed answer alike: an underline is the light (lint's `read`
    finds a pointed field lit though no ring is drawn), and held-back words are seen, not read."""
    said = lambda found: sorted((f.sentence, f.rule, f.who) for f in found)
    seens = {}
    for ways in ("", "strong, underline"):
        plan, ch, d, tl = fixture(name, ways)
        seens[ways] = lint.Seen(plan, ch, tl, d)
    plain, chosen = seens[""], seens["strong, underline"]
    assert said(lint.check(chosen)) == said(lint.check(plain))
    assert score.most_lit([chosen]) == score.most_lit([plain])


def test_the_plan_writer_cannot_choose_the_ways_and_no_chapter_writer_is_told(monkeypatch):
    from film import writers
    text = with_ways((FIX / "hash" / "plan.txt").read_text(), "strong")
    assert "\nE " not in writers.no_ways(text) and story.parse_plan(writers.no_ways(text), 1).ways == ()
    seen = {}
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: seen.setdefault("prompt", prompt))
    writers.chapter(story.parse_plan(text, 1), 1)
    assert "strong" not in seen["prompt"] and "\nE " not in seen["prompt"]


def test_make_keeps_the_ways_through_redo_and_render(monkeypatch, tmp_path):
    """`make --ways` keeps the choice in the film's folder and writes the E line after the plan's writer answered;
    a redo and a render read it back from plan.txt."""
    import asyncio

    import test_figure as F
    from film import make, words, writers
    monkeypatch.setattr(writers, "warm", lambda *a, **k: None)
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(writers, "plan", lambda *a, **k: (F.plan_of(F.HASH_PLAN), F.HASH_PLAN))
    monkeypatch.setattr(writers, "chapter", lambda plan, n, **k: (story.parse_chapter(F.HASH, plan, n), F.HASH))
    monkeypatch.setattr(writers, "ask", lambda prompt, model="sonnet", on_line=None: F.CARD)
    monkeypatch.setattr(words, "speak", lambda text, ws, keep: F.speak(story.Sentence(text, tuple(ws), (), (), 0)))
    with pytest.raises(SystemExit, match="glow: no such way"):
        asyncio.run(make.make("a hash table", 1, tmp_path / "no", ways="glow"))
    film = tmp_path / "film"
    asyncio.run(make.make("where a key goes in a hash table", 1, film, ways="strong, underline"))
    assert (film / "ways.txt").read_text() == "strong, underline\n"
    assert "\nE strong, underline\n" in (film / "plan.txt").read_text()
    asyncio.run(make.redo(film, 1, "again"))
    assert "\nE strong, underline\n" in (film / "plan.txt").read_text()
    assert all(tl.look.ways == ("strong", "underline") for _, tl, _ in make.staged(film))
