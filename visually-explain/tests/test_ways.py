"""A film's ways of leading the eye (the plan's E line): `strong` holds the rest back hard, `underline` draws a line
under the text pointed at in place of a ring. With no E line every film is what it was, frame for frame."""
from __future__ import annotations

import dataclasses
import hashlib
import math
import re
import subprocess
from pathlib import Path

import numpy as np
import pytest

from film import cast, lint, score, screens, story
from film.pictures import frames, stage
from test_legible import speak
from test_polish import copy, voice  # noqa: F401  (voice: the pool replaced by a steady synthetic one)

FIX = Path(__file__).parent / "fixtures"
STAGE_FILMS = ("hash", "closure", "loan", "fridge", "tcp")
FIGURE_FILMS = ("HASH", "TCP")
# sha256 of every 7th frame's SVG, joined, made by the stage at 210fe9a, before a film could choose its ways.
# loan's is from 3d63441: the close shot that cuts no text changed three of its shots on purpose, before the ways
# were merged, and the ways leave it at that digest.
BEFORE = {"hash": "65922477c1f06f94", "closure": "854610bcedf27e29", "loan": "1a02fbcadbf07be1",
          "fridge": "ec484d1a9c592a5f", "tcp": "fcea75c0a9164033", "HASH": "c56e03f1d436c997", "TCP": "89e0a6cd5c7cc53e"}


def with_ways(text: str, ways: str) -> str:
    return re.sub(r"^(L .*)$", lambda m: f"{m[1]}\nE {ways}", text, count=1, flags=re.M) if ways else text


def fixture(name: str, ways: str = "", look: str = ""):
    """A fixture film staged, its plan given the E line `ways` (none: as it is) and the look line `look`."""
    if name in FIGURE_FILMS:
        import test_figure as F
        plan, ch, spoken, tl = F.staged(with_ways(getattr(F, f"{name}_PLAN"), ways), getattr(F, name))
        return plan, ch, F.drawings_for(plan), tl
    text = (FIX / name / "plan.txt").read_text()
    text = re.sub(r"^L .*$", f"L {look}", text, count=1, flags=re.M) if look else text
    plan = story.parse_plan(with_ways(text, ways), 1)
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
                  and abs(stage.light(a, t) - tl.look.quiet) < 1e-6 and not any(m.t0 <= t <= m.t1 for m in a.moves)), None)
        if a and stage.camera(tl, t) == stage.camera(tl, t + 1 / stage.FPS):
            break
    full = dataclasses.replace(tl, tracks=tuple(dataclasses.replace(x, light=()) if x is a else x for x in tl.tracks))
    x, y, w, h = (round(v) for v in lint.view(tl, t, stage.place(a, t)))

    def px(timeline, words=True):
        svg = stage.frame(timeline, d, i)
        frames._png(svg if words else re.sub(r"<text\b.*?</text>", "", svg), tmp / "x.png")
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(tmp / "x.png"), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           capture_output=True, check=True)
        return np.frombuffer(r.stdout, np.uint8).reshape(1080, 1920, 3).astype(float)[y:y + h, x:x + w]
    paper = np.array([int(tl.look.colours["paper"][k:k + 2], 16) for k in (1, 3, 5)], float)
    held, lit = px(tl, False) - paper, px(full, False) - paper  # the drawing alone, its words taken out
    seen = np.abs(lit) > 60  # a channel the drawing moves far from the paper at full strength
    drawing = held[seen] / lit[seen]
    held_w, lit_w = px(tl) - px(tl, False), px(full) - px(full, False)  # what the words add, held and at full
    seen = np.abs(lit_w) > 60
    return drawing, held_w[seen] / lit_w[seen]


@pytest.mark.parametrize("name, kind", [("closure", "code"), ("hash", "drawing")])
def test_strong_holds_words_at_a_sixth_and_leaves_the_drawing_as_it_is(name, kind, tmp_path):
    """Measured from the frame's pixels, the words apart from the drawing: the held-back member's drawing is at the
    look's own quiet, as a film without the way draws it (the owner chose the stage's way for every drawing); its
    words near a sixth, still there."""
    drawing, words = held_back(name, kind, tmp_path)
    quiet = fixture(name, "strong")[3].look.quiet
    assert drawing.size > 200 and words.size > 200
    assert abs(np.median(drawing) - quiet) < 0.04 and drawing.min() > quiet - 0.08
    assert words.min() > 0.08 and abs(np.median(words) - 1 / 6) < 0.05


def test_underline_draws_under_the_marked_code_line_and_no_ring_anywhere():
    """The closure film marks code lines: with `underline`, a line in the accent under exactly the line's typed text,
    drawing itself left to right, and no band; in the hash film a pointed part's value is underlined, and no
    ring (lint's ring) is in any frame of either."""
    _, _, d, tl = fixture("closure", "underline")
    code = next(a for a in tl.tracks if a.kind == "code")
    s, r, _ = code.marks[0]
    box = stage.place(code, s + 1)
    ink = re.compile(rf'<line x1="([\d.]+)" y1="([\d.]+)" x2="([\d.]+)" y2="[\d.]+" stroke="{tl.look.colours["accent"]}"')
    half, whole = (ink.search(stage.frame(tl, d, round((s + u) * stage.FPS))) for u in (stage.UNDERLINE / 2, 1.0))
    fs = box[3] / (len(code.lines) * stage.CODE_LINE + 2 * stage.CODE_PAD)
    text = code.lines[r]
    x0 = box[0] + stage.CODE_PAD * fs + (stage.CODE_GUTTER + len(text) - len(text.lstrip())) * stage.MONO * fs
    assert abs(float(whole[1]) - x0) < 1 and abs(float(whole[3]) - x0 - len(text.strip()) * stage.MONO * fs) < 1
    assert float(half[1]) == pytest.approx(x0, abs=1) and float(half[3]) < float(whole[3])
    ringed = re.compile(rf'<rect [^>]*rx="{2.5 * stage.RING}" fill="none" [^>]*/>')
    for name in ("closure", "hash"):  # a ring is drawn only where a film without the way draws it: not round text
        (_, _, d, tl), (_, _, d0, tl0) = fixture(name, "underline"), fixture(name)
        fewer = 0
        for i in range(0, frames.frame_count(tl), 4):
            got, before = set(ringed.findall(stage.frame(tl, d, i))), set(ringed.findall(stage.frame(tl0, d0, i)))
            assert got <= before
            fewer += got < before
        assert fewer or name == "closure"  # hash points at text (owl): its ring is gone, the underline in its place
    _, ch, d, tl = fixture("hash", "underline")
    k = next(k for k, x in enumerate(ch.sentences) if any(c.verb == "point" and c.value for c in x.changes))
    t, i = stage.still(tl, k)
    assert ink.search(stage.frame(t, d, i)), "the value said of the pointed part is underlined"
    from film import figure as notation
    from film.pictures import figure as runtime
    plan, ch, d, tl = fixture("TCP", "underline")  # a figure's text looked at: underlined from its first ink to its last
    k = next(k for k, x in enumerate(ch.sentences) if any(c.verb == "f.look" and c.what == "synack_label" for c in x.changes))
    t, i = stage.still(tl, k)
    fig = plan.figures["handshake"]
    n = fig.parts["synack_label"]
    family, size, weight, anchor = notation.font_of(n)
    text = notation.content(n)
    x0 = float(n.get("x")) - notation.ANCHOR[anchor] * screens.advance(text, size, family, weight)
    left, right = screens.ink_span(text, size, family, weight)
    y = float(n.get("y")) + runtime.INK_DESCENT * size + runtime.UNDER_GAP + stage.LINE_MIN
    ink = re.compile(rf'<line x1="([\d.]+)" y1="([\d.]+)" x2="([\d.]+)" y2="[\d.]+" stroke="{tl.look.colours["accent"]}"')
    lines = ink.findall(stage.frame(t, d, i))
    assert [(float(a), float(b), float(c)) for a, b, c in lines] == [pytest.approx((x0 + left, y, x0 + right), abs=0.1)]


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
    # but where the ways ask more of a film: `unsaid` (strong only), and a mark that cannot be seen (`read`)
    keep = lambda found: [f for f in found if f.rule != "unsaid" and "nothing shows it" not in f.says]
    assert said(keep(lint.check(chosen))) == said(lint.check(plain))


def test_the_plan_writer_cannot_choose_the_ways_and_no_chapter_writer_is_told(monkeypatch):
    from film import writers
    text = with_ways((FIX / "hash" / "plan.txt").read_text(), "strong")
    assert "\nE " not in writers.no_ways(text) and story.parse_plan(writers.no_ways(text), 1).ways == ()
    seen = []
    monkeypatch.setattr(writers, "write", lambda prompt, *a, **k: seen.append(prompt))
    plain = (FIX / "hash" / "plan.txt").read_text()
    for t in (plain, with_ways(plain, "underline"), text):
        writers.chapter(story.parse_plan(t, 1), 1)
    assert seen[0] == seen[1] and "\nE " not in seen[2]  # without strong the prompt is as it was
    assert seen[2] == seen[0] + writers.STRONG_LINE  # with it, one line more: name what each sentence is about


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
    assert not (film / "ways.txt").exists()  # the E line is the one record
    assert "\nE strong, underline\n" in (film / "plan.txt").read_text()
    asyncio.run(make.redo(film, 1, "again"))
    assert "\nE strong, underline\n" in (film / "plan.txt").read_text()
    assert all(tl.look.ways == ("strong", "underline") for _, tl, _ in make.staged(film))


# The breakers' round on c50497b ------------------------------------------------------------------

def still(name, ways, k, look=""):
    plan, ch, d, tl = fixture(name, ways, look)
    t, i = stage.still(tl, k)
    return plan, ch, d, t, i


def luma(px: np.ndarray) -> np.ndarray:
    return px @ np.array([0.299, 0.587, 0.114])


def test_a_pointed_field_on_a_dark_ground_is_at_full_strength_and_the_rest_of_its_window_held_back(tmp_path):
    """Loan on night, "its status still reads available": the field's words stand on the window's own body, at the
    window's own contrast, and are the strongest words in the window; the heading above them is held back."""
    plan, ch, d, tl, i = still("loan", "strong", 6, "night | calm")
    catalogue = next(a for a in tl.tracks if a.id == "catalogue")
    t = i / stage.FPS
    box, k = stage.place(catalogue, t), None
    px = luma(pixels(tl, d, i, tmp_path))
    vx, vy, vw, vh = lint.view(tl, t, box)
    k = vw / d["catalogue"].box[2]
    x, y, w, size = screens.words_at(plan.screens["catalogue"], {}, "status")
    field = px[round(vy + (y - size) * k):round(vy + (y + 0.3 * size) * k), round(vx + x * k):round(vx + (x + w) * k)]
    window = px[round(vy):round(vy + vh), round(vx):round(vx + vw)]
    body = luma(np.array([int(screens.PALETTES[plan.screens["catalogue"].app]["body"][j:j + 2], 16) for j in (1, 3, 5)], float))
    assert field.max() >= body - 2, "the field's words are on the window's own body"
    assert field.max() - field.min() > 150 and field.max() - field.min() >= window.max() - window.min() - 30


def test_an_earlier_mark_is_held_back_and_its_underline_leaves_with_its_sentence():
    """Closure: line 4 is marked in one sentence; in the next, nothing of that mark is drawn and no code line is lit
    above the others."""
    for ways in ("strong", "underline", "strong, underline"):
        _, ch, d, tl, i = still("closure", ways, 3)
        accent = tl.look.colours["accent"]
        svg = stage.frame(tl, d, i)
        assert re.search(rf'<line [^>]*stroke="{accent}"', svg) or "underline" not in ways
        _, ch, d, tl, i = still("closure", ways, 4)
        svg = stage.frame(tl, d, i)
        code = svg[svg.index("Geist Mono") - 400:]
        assert not re.search(rf'<line [^>]*stroke="{accent}"', code) and f'fill="{accent}" opacity' not in code


def test_each_member_is_lit_by_whether_the_sentence_is_about_it_not_by_where_it_rests():
    """Hash, "Ant adds up to 35": the ant card and the hash function are lit; the dog card resting in the table is
    held back with it, though no sentence is about either."""
    _, ch, d, tl, i = still("hash", "strong", 7)
    t = i / stage.FPS
    level = {a.id: stage.light(a, t) for a in tl.tracks}
    assert level["card:ant"] == 1 and level["hasher"] == 1
    quiet = tl.look.quiet
    assert level["card:dog"] == pytest.approx(quiet) and level["table"] == pytest.approx(quiet)
    _, ch, d, tl, i = still("hash", "strong", 8)  # "two keys, one bucket": owl rests in the bucket pointed at
    level = {a.id: stage.light(a, i / stage.FPS) for a in tl.tracks}
    assert level["card"] == 1 and level["card:dog"] == pytest.approx(quiet)


@pytest.mark.parametrize("name", ["hash", "loan", "fridge", "tcp", "closure"])
def test_every_point_is_marked_text_by_its_underline_and_the_rest_by_the_stage_ring(name):
    """Under `underline` every point is marked at its middle: pointed text by an underline under its words, and a
    part that is not text (a drawing's part, a grid, a note) by exactly what a film without the way draws there."""
    plan, _, d, tl = fixture(name, "underline")
    _, _, d0, tl0 = fixture(name)
    for a in tl.tracks:
        for s, e, p, v in a.points:
            if e <= s:
                continue
            i = round((s + e) / 2 * stage.FPS)
            svg = stage.frame(tl, d, i)
            if f'data-mark="{a.id}.{p}"' not in svg:
                ring = re.compile(r'<rect [^>]*fill="none" [^>]*stroke-width="[\d.]+"[^>]*/>')
                assert set(ring.findall(svg)) & set(ring.findall(stage.frame(tl0, d0, i))), (a.id, p, v)


def test_an_underline_is_as_wide_as_the_words_shown_now():
    """"owl" of the label "owl 7"; the value of a window's field, not the field's box; a figure text rewritten to
    "50", not the wider text it was."""
    _, ch, d, tl, i = still("hash", "underline", 3)
    svg = stage.frame(tl, d, i)
    x1, x2 = map(float, re.search(r'<line x1="([\d.]+)" y1="[\d.]+" x2="([\d.]+)"[^>]*data-mark="card.key_word"', svg).groups())
    font = float(re.search(r'<text[^>]*font-size="([\d.]+)"[^>]*>owl 7</text>', svg)[1])  # in the drawing's units
    k = stage.place(next(a for a in tl.tracks if a.id == "card"), i / stage.FPS)[2] / d["card"].box[2]
    assert x2 - x1 == pytest.approx(len("owl") * cast.MONO * font * k, rel=0.05)  # "owl", not "owl 7"
    plan, ch, d, tl, i = still("loan", "underline", 6)
    sc = next(a for a in tl.tracks if a.id == "catalogue")
    k = stage.place(sc, i / stage.FPS)[2] / d["catalogue"].box[2]
    x1, x2 = map(float, re.search(r'<line x1="([\d.]+)" y1="[\d.]+" x2="([\d.]+)"[^>]*data-mark="catalogue.status"',
                                  stage.frame(tl, d, i)).groups())
    assert x2 - x1 == pytest.approx(screens.words_at(plan.screens["catalogue"], {}, "status")[2] * k, abs=1)
    from film import figure as notation
    plan, ch, d, tl = fixture("HASH", "underline")
    k = next(k for k, x in enumerate(ch.sentences) if any(c.verb == "f.look" and c.what == "sum" for c in x.changes))
    t, i = stage.still(tl, k)
    fig = plan.figures["hashing"]
    family, size, weight, _ = notation.font_of(fig.parts["sum"])  # written letter by letter: unkerned, its ink
    left, right = screens.ink_span("50", size, family, weight, kerned=False)
    w = right - left
    x1, x2 = map(float, re.search(r'<line x1="([\d.]+)" y1="[\d.]+" x2="([\d.]+)"[^>]*data-mark="sum"', stage.frame(t, d, i)).groups())
    assert x2 - x1 == pytest.approx(w, abs=1)


@pytest.mark.parametrize("look", ["night | calm", "paper | calm", "cut | calm", "words | ice"])
def test_an_underline_stands_off_what_it_is_drawn_on(look):
    """The line keeps 3:1 against the window's body under a field and against the paper under a value."""
    for name, mark, behind in (("loan", "catalogue.status", None), ("hash", "card.key_word", "paper")):
        plan, ch, d, tl = fixture(name, "underline", look if name == "loan" else "")
        a = next(a for a in tl.tracks if f'"{a.id}.' in f'"{mark}')
        s, e = next((s, e) for s, e, p, _ in a.points if f"{a.id}.{p}" == mark)
        svg = stage.frame(tl, d, round((s + e) / 2 * stage.FPS))
        colour = re.search(rf'<line [^>]*stroke="(#\w+)"[^>]*data-mark="{re.escape(mark)}"', svg)[1]
        ground = screens.PALETTES[plan.screens[a.id].app]["body"] if behind is None else tl.look.colours["paper"]
        if name == "hash":
            ground = tl.look.colours.get(re.search(r'fill="(\w+)"', d["card"].parts[d["card"].label[0]])[1], ground)
        assert cast._contrast(colour, ground) >= stage.CODE_SEEN


def test_the_pointed_words_never_dip_as_the_pointing_begins(tmp_path):
    """Hash, "turns a key, the word owl": the label's words are drawn at least as strongly on every frame from just
    before the pointing to its full strength: no frame where they drop with the member going quiet."""
    _, ch, d, tl = fixture("hash", "strong, underline")
    card = next(a for a in tl.tracks if a.id == "card")
    s = next(s for s, e, p, _ in card.points if p == "key_word")
    strength = []
    for i in range(round((s - 0.2) * stage.FPS), round((s + 0.5) * stage.FPS)):
        svg = stage.frame(tl, d, i)
        ops = [float(o) for o in re.findall(r'<g opacity="([\d.]+)" transform="[^"]+">(?:(?!</g>).)*?>owl', svg)]
        strength.append(max(ops, default=0.0))
    assert min(strength) >= 0.999, strength


@pytest.mark.parametrize("name", ["closure", "fridge", "hash"])
def test_the_card_counts_what_is_shown_alike_with_and_without_strong(name, tmp_path, voice):
    """`film score --against` in both directions: a film that only gained (or lost) `E strong` passes."""
    plain = copy(tmp_path / "a", name)
    strong = copy(tmp_path / "b", name)
    (strong / "plan.txt").write_text(with_ways((strong / "plan.txt").read_text(), "strong"))
    a, b = score.card(plain), score.card(strong)
    assert a["shown"] == b["shown"]
    # the smallest text and every number but the eye's (where `unsaid` asks more of a strong film) are alike
    num = lambda c: {n: v for d, x in c["dimensions"].items() if d != "eye" for n, v in x["numbers"].items()}
    assert num(a) == num(b)


def test_no_ways_takes_whole_lines_and_a_way_is_named_once():
    from film import make, writers
    text = (FIX / "hash" / "plan.txt").read_text()
    for odd in ("Estrong", "Every"):  # not E lines: kept whole, for the parser to refuse as the writer wrote them
        assert f"\n{odd}\n" in writers.no_ways(text.replace("\nC ", f"\n{odd}\nC ", 1))
    for line in ("E strong", "E\tstrong", "E"):  # E lines: gone whole, nothing of them left
        assert writers.no_ways(text.replace("\nC ", f"\n{line}\nC ", 1)) == text
    with pytest.raises(story.Refusal, match="'strong' named twice"):
        story.parse_plan(with_ways(text, "strong, strong"), 1)
    with pytest.raises(SystemExit, match="named twice"):
        make.ways_of("strong, strong")


# The second breaker's round on 4b3555c -------------------------------------------------------------

GROUNDS = ("paper", "night", "cut", "words")


@pytest.mark.parametrize("ground", GROUNDS)
def test_no_look_crashes_with_both_ways(ground):
    """Every fixture under every ground and three moods (a shadowed print, a hand, a thin ruled line), both ways on:
    every sentence's still is drawn (tcp on words stopped at its first sentence: `_outline` lost the paper)."""
    for mood in ("printed", "hand drawn", "thin ruled"):
        for name in STAGE_FILMS:
            _, ch, d, tl = fixture(name, "strong, underline", f"{ground} | {mood}")
            for k in range(len(ch.sentences)):
                t, i = stage.still(tl, k)
                assert stage.frame(t, d, i).startswith("<svg")


def test_a_pointed_block_in_a_window_has_nothing_drawn_round_it_and_a_field_its_room():
    """Loan: the holds grid (sentence 3) and the catalogue note (5, 7) are drawn as a film without the way draws them,
    with no new rectangle; on night under strong, the field's lit body reaches PATCH past its box, so it does not
    start at its first letter."""
    for k in (2, 5, 7):
        plan, ch, d, tl, i = still("loan", "underline", k)
        _, _, d0, tl0, i0 = still("loan", "", k)
        rect = re.compile(rf'<rect[^>]*stroke="{tl.look.colours["field"]}"[^>]*/>')
        assert rect.findall(stage.frame(tl, d, i)) == rect.findall(stage.frame(tl0, d0, i0))
    plan, ch, d, tl, i = still("loan", "strong", 6, "night | calm")
    body = screens.PALETTES[plan.screens["catalogue"].app]["body"]
    x, y, w, h = stage._extent(d["catalogue"], "status")
    assert f'<rect x="{x - stage.PATCH:.1f}" y="{y - stage.PATCH:.1f}" width="{w + 2 * stage.PATCH:.1f}"' in stage.frame(tl, d, i)
    assert body in stage.frame(tl, d, i)


def test_a_drawing_is_drawn_with_the_ways_exactly_as_without():
    """Closure, "it waits there, folded up": the inner function's body is pointed at; with both ways the robot and
    its ring are drawn exactly as without (the owner kept the stage's own way for every drawing)."""
    for ways in ("underline", "strong, underline"):
        _, ch, d, tl = fixture("closure", ways)
        _, _, d0, tl0 = fixture("closure")
        a = next(a for a in tl.tracks if a.id == "inner_function")
        s, e = next((s, e) for s, e, p, _ in a.points if p == "body")
        i = round((s + e) / 2 * stage.FPS)
        part = lambda svg: re.findall(r'<rect [^>]*rx="15.0"[^>]*/>', svg)
        assert part(stage.frame(tl, d, i)) == part(stage.frame(tl0, d0, i)) != []


def test_lit_follows_the_sentence():
    """Under `strong`: a figure's look lights what it names and nothing more, as without the way (HASH, "Fifty leaves
    nothing over": the title it writes stays at the quiet a film without the way leaves it at, not raised to full
    strength); a sentence on the stage that singles nothing out (loan's "both windows now agree", a hold) holds
    nothing back."""
    from film.pictures import figure as runtime
    lit = {}
    for ways in ("", "strong"):
        _, ch, d, tl = fixture("HASH", ways)
        k = next(k for k, x in enumerate(ch.sentences) if x.text.startswith("Fifty leaves nothing"))
        t, i = stage.still(tl, k)
        lit[ways] = runtime.moment(dict(t.figures)["hashing"], dict(t.tracks_of)["hashing"], i / stage.FPS).lit
    assert lit["strong"] == lit[""] == ("mod",)
    plan, ch, d, tl = fixture("loan", "strong")
    k = next(k for k, x in enumerate(ch.sentences) if x.text.startswith("Both windows"))
    t, i = stage.still(tl, k)
    assert all(stage.light(a, i / stage.FPS) == 1 for a in tl.tracks)


# A drawn figure with words in it (the DNS film, 39 s and 52 s) ---------------------------------------

DNS_PLAN = """\
T How DNS finds the address for a name
R A resolver starts at the top of the name tree, and each server either points it one level further down or gives the address.
X name to look up: www.example.com; the resolver has nothing cached. Step 1: it asks a root server, which does not give the address but refers it to the .com servers. Step 2: it asks a .com server, which refers it to the example.com name server, ns. Step 3: it asks the example.com name server, which answers that www.example.com is 192.0.2.7 (an illustrative documentation address). Three questions, two referrals, one answer.
L night | quiet, precise
W browser | the web browser where the name is typed | browser
 title New Tab
 url
 field address_bar | Address | |
F dns | the name typed in the browser, the resolver holding its question, and the name tree from root to example.com
H 1 A resolver finds www.example.com by following referrals down from the root until one server knows the address. | DNS, resolver, root server, referral, .com server, name server | opens: the address bar with www.example.com, the resolver below it, the name tree quiet on the right | closes: all three questions drawn and 192.0.2.7 written on the resolver
"""

DNS_SVG = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">
  <defs>
    <marker id="tip" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="ink"/>
    </marker>
  </defs>
  <g id="bar">
    <rect x="140" y="130" width="520" height="110" rx="55" fill="paper" stroke="ink" stroke-width="5"/>
    <text x="400" y="203" font-family="Geist Mono" font-size="48" text-anchor="middle">www.example.com</text>
  </g>
  <path id="typed" data-draw="" d="M 400 245 L 400 395" fill="none" stroke="ink" stroke-width="6" marker-end="url(#tip)"/>
  <g id="resolver">
    <rect x="140" y="410" width="520" height="270" rx="40" fill="accent2" stroke="ink" stroke-width="5"/>
    <text x="400" y="515" font-family="Geist Mono" font-size="48" text-anchor="middle">www.example.com?</text>
  </g>
  <text id="note" data-hidden="" x="400" y="625" font-family="Geist Mono" font-size="50" text-anchor="middle">ask com</text>
  <text id="resolver_label" data-hidden="" x="400" y="770" font-family="Geist" font-size="52" text-anchor="middle">resolver</text>
  <path id="trunk_top" d="M 1250 265 L 1250 465" fill="none" stroke="muted" stroke-width="6" data-quiet=""/>
  <path id="trunk_low" d="M 1250 615 L 1250 815" fill="none" stroke="muted" stroke-width="6" data-quiet=""/>
  <g id="root" data-quiet="">
    <rect x="1040" y="115" width="420" height="150" rx="14" fill="paper" stroke="ink" stroke-width="5"/>
    <text x="1250" y="212" font-family="Geist Mono" font-size="64" text-anchor="middle">root</text>
  </g>
  <g id="com" data-quiet="">
    <rect x="1040" y="465" width="420" height="150" rx="14" fill="paper" stroke="ink" stroke-width="5"/>
    <text x="1250" y="562" font-family="Geist Mono" font-size="64" text-anchor="middle">com</text>
  </g>
  <g id="auth" data-quiet="">
    <rect x="1040" y="815" width="420" height="150" rx="14" fill="paper" stroke="ink" stroke-width="5"/>
    <text x="1250" y="910" font-family="Geist Mono" font-size="54" text-anchor="middle">example.com</text>
  </g>
  <text id="root_label" data-hidden="" x="1500" y="208" font-family="Geist" font-size="52">root server</text>
  <text id="com_label" data-hidden="" x="1500" y="558" font-family="Geist" font-size="52">.com server</text>
  <text id="auth_label" data-hidden="" x="1500" y="908" font-family="Geist" font-size="52">name server</text>
  <path id="to_root" data-draw="" d="M 670 470 L 1020 210" fill="none" stroke="ink" stroke-width="6" marker-end="url(#tip)"/>
  <path id="to_com" data-draw="" d="M 670 545 L 1020 545" fill="none" stroke="ink" stroke-width="6" marker-end="url(#tip)"/>
  <path id="to_auth" data-draw="" d="M 670 620 L 1020 880" fill="none" stroke="ink" stroke-width="6" marker-end="url(#tip)"/>
</svg>
"""

DNS = """\
B A name goes in, and an address has to come out.
S Say you want to open a page in your browser.
> browser.shown
S You type www.example.com, but your computer needs a numeric address before the page can load.
> browser.address_bar (www.example.com) @type

B Someone has to ask.
S *DNS* is the internet's system that finds the address for a name.
> dns.draw typed @DNS
S The asking is done by a *resolver*, and ours has nothing saved yet.
> dns.show resolver_label @asking
> dns.look resolver, resolver_label @asking

B The first question goes to the top.
S It starts at the top of the name tree, with a *root server*.
> dns.draw to_root @starts
> dns.show root_label @top
> dns.look root, root_label, to_root @top
S The root gives no address, only a *referral*: ask the servers for com.
> dns.show note @root
> dns.look root, note @root
S So the resolver asks a *.com server*, one that handles names ending in com.
> dns.draw to_com @So
> dns.show com_label @asks
> dns.look com, com_label, to_com @asks
S That server refers it again, one level lower, to example.com itself.
> dns.write note (ask example.com) @server
> dns.look com, note @server

B The last stop knows.
S Next comes example.com's own *name server*, called ns, which holds that domain's records.
> dns.draw to_auth @Next
> dns.show auth_label @comes
> dns.look auth, auth_label, to_auth @comes
S It answers: 192 dot 0 dot 2 dot 7.
> dns.write note (192.0.2.7) @answers
> dns.look auth, note @answers

T Three questions, one answer

B The whole trip.
S Three questions went down the tree: two servers pointed lower, and the last one knew.
> dns.look to_root, to_com, to_auth
S Now the resolver holds 192 dot 0 dot 2 dot 7, and the page can load.
> dns.look resolver, note, bar
S That's the whole trip, start to finish, so thanks for listening, and happy browsing.
> hold
"""


def dns(ways: str):
    """The DNS film (a figure with words in its parts, on night) staged with the E line `ways`, without a voice."""
    import test_figure as F
    plan = story.parse_plan(with_ways(DNS_PLAN, ways), 1, {"dns": DNS_SVG})
    ch = story.parse_chapter(DNS, plan, 1)
    d = {i: screens.drawing(plan.screens[i]) for i in story.named(ch) & set(plan.cast) if i in plan.screens}
    return ch, d, stage.stage(ch, plan, d, [F.speak(s) for s in ch.sentences], cast.look(plan))


LINE = re.compile(r'<line x1="([\d.]+)" y1="([\d.]+)" x2="([\d.]+)" y2="[\d.]+" [^>]*opacity="([\d.]+)"[^>]*/>')


def drawn_figure(tl, t: float) -> str:
    """Every figure of a timeline as `figure.draw` draws it at t (the paper over the stage is the same either way)."""
    from film.pictures import figure as runtime
    tracks = dict(tl.tracks_of)
    return "".join(runtime.draw(fig, tracks[f], tl.look, t) for f, fig in tl.figures)


def texts_of(svg: str) -> list:
    """Each <text> of a drawn figure: (x, y, its words, how strongly it is drawn, every opacity on and over it)."""
    import xml.etree.ElementTree as ET
    out = []

    def walk(n, o):
        o *= float(n.get("opacity", "1")) * float(n.get("fill-opacity", "1"))
        if n.tag.split("}")[-1] == "text":
            out.append((float(n.get("x")), float(n.get("y")), n.text or "", o))
        for c in n:
            walk(c, o)
    walk(ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>'), 1.0)
    return out


def test_a_figure_is_drawn_under_the_ways_byte_for_byte_as_without_but_for_its_underlines():
    """The DNS film, every second frame: each figure as drawn under `strong` is the SVG with no E line, byte for byte;
    under `strong, underline` and `underline` too, once the underline elements are taken out."""
    _, _, tl0 = dns("")
    for ways in ("strong", "strong, underline", "underline"):
        _, _, tl = dns(ways)
        for i in range(0, frames.frame_count(tl0), 2):
            got, want = drawn_figure(tl, i / stage.FPS), drawn_figure(tl0, i / stage.FPS)
            assert (re.sub(r"<line [^>]*/>", "", got) if "underline" in ways else got) == want, (ways, i)


def test_a_figure_underlines_exactly_its_pointed_texts_under_their_ink_as_strong_as_they_are():
    """The DNS film under `strong, underline`, every second frame: one line under each text a look points at (a
    text part looked at, or the one text shown in a part looked at), none under any other; each under the words
    drawn over it, as strong as they are, at one distance under the baseline for every word, inside the word's
    advance box. While a write changes the note, no line is drawn stronger than the letters over it (frame 1517:
    a full line under one fading dot)."""
    from film import figure as notation
    from film.pictures import figure as runtime
    ch, d, tl = dns("strong, underline")
    fig, tr = dict(tl.figures)["dns"], dict(tl.tracks_of)["dns"]
    width = stage.LINE_MIN * 2
    checked = 0
    for i in range(0, frames.frame_count(tl), 2):
        t = i / stage.FPS
        svg = drawn_figure(tl, t)
        lines = [tuple(map(float, x)) for x in LINE.findall(svg)]
        drawn = texts_of(re.sub(r"<line [^>]*/>", "", svg))
        mo = runtime.moment(fig, tr, t)
        pointed = []
        for p in mo.lit:
            shown = [x for x in fig.parts[p].walk() if x.tag == "text" and notation.visible(fig, x, mo.shown) > 0.002]
            pointed += shown if len(shown) == 1 else []
        for x1, y, x2, o in lines:  # each line under a pointed text, the words drawn over it at least as strong
            under = [n for n in pointed
                     if abs(y - (float(n.get("y")) + runtime.INK_DESCENT * notation.font_of(n)[1] + runtime.UNDER_GAP + width / 2)) < 0.6]
            assert len(under) == 1, (i, (x1, y, x2), [notation.content(n) for n in under])
            n = under[0]
            family, size, weight, anchor = notation.font_of(n)
            box = [(tx, ty, w, s) for tx, ty, w, s in drawn if ty == float(n.get("y")) and x1 - size <= tx <= x1 + 1000]
            assert box and max(s for *_, s in box) >= o - 0.002, (i, notation.content(n), o, box)
            checked += 1
        for n in pointed:  # each pointed text, drawn and the look in, has its line
            family, size, weight, anchor = notation.font_of(n)
            words = [(tx, s) for tx, ty, w, s in drawn if ty == float(n.get("y"))]
            p = next(q for q in fig.parts if n in list(fig.parts[q].walk()))
            whole = p not in tr.written and max((s for _, s in words), default=0) > 0.01 and mo.look > 0.01
            if whole:
                mine = [ln for ln in lines if abs(ln[1] - (float(n.get("y")) + runtime.INK_DESCENT * size + runtime.UNDER_GAP + width / 2)) < 0.6]
                assert len(mine) == 1 and mine[0][3] == pytest.approx(max(s for _, s in words), abs=0.002), (i, notation.content(n), mine)
                w = screens.advance(notation.content(n), size, family, weight)
                x0 = float(n.get("x")) - notation.ANCHOR[anchor] * w
                assert x0 - 0.5 <= mine[0][0] < mine[0][2] <= x0 + w + 0.5
    assert checked > 300


def test_while_a_write_changes_a_pointed_text_its_line_goes_with_the_old_word_and_comes_with_the_new():
    """The DNS film, "It answers": the note goes from "ask example.com" to "192.0.2.7" while it is looked at. At
    frame 1517 (the old word gone, the new not yet in: one dot drawn) no line is under the note; through the whole
    write a line under it is never stronger than the letters only one of the two words has, and is as wide as the
    ink of the word it belongs to (the old one going, the new one coming)."""
    from film import figure as notation
    from film.pictures import figure as runtime
    ch, d, tl = dns("strong, underline")
    fig, tr = dict(tl.figures)["dns"], dict(tl.tracks_of)["dns"]
    n = fig.parts["note"]
    family, size, weight, _ = notation.font_of(n)
    base = float(n.get("y")) + runtime.INK_DESCENT * size + runtime.UNDER_GAP + stage.LINE_MIN
    span = lambda w: screens.ink_span(w, size, family, weight, kerned=False)
    write = next(e for e in tl.events if e.verb == "write" and e.value == "192.0.2.7")
    seen = 0
    for i in range(math.floor(write.t0 * stage.FPS), math.ceil(write.t1 * stage.FPS) + 1):
        svg = drawn_figure(tl, i / stage.FPS)
        mine = [tuple(map(float, x)) for x in LINE.findall(svg) if abs(float(x[1]) - base) < 0.6]
        frm, to, u = runtime.moment(fig, tr, i / stage.FPS).text["note"]
        own = set(frm) ^ set(to)  # the letters only one word has: they alone go or come
        letters = [s for tx, ty, w, s in texts_of(re.sub(r"<line [^>]*/>", "", svg)) if ty == float(n.get("y")) and w in own]
        if i == 1517:
            assert not mine, mine
            assert sum(s > 0.1 for s in letters) == 0
        for x1, _, x2, o in mine:
            seen += 1
            assert o <= max(letters, default=0.0) + 0.002, (i, o, letters)
            word = frm if u < 1 - runtime.GONE else to  # the old word while it goes, the new once it comes
            assert u <= 1 - runtime.GONE or u >= runtime.GONE, (i, u)  # between the two, no line
            x0 = float(n.get("x")) - notation.ANCHOR[n.get("text-anchor")] * screens.advance(word, size, family, weight)
            left, right = span(word)
            assert abs(x1 - (x0 + left)) < 1 and x2 <= x0 + right + 1, (i, word, x1, x2, x0 + left, x0 + right)
    assert seen > 5


@pytest.mark.parametrize("start, word", [("The asking", "www.example.com?"), ("The asking", "resolver"),
                                         ("It starts", "root server"), ("That server", "com"), ("It answers", "192.0.2.7")])
def test_a_figure_underline_spans_its_ink_and_clears_its_tails(start, word, tmp_path):
    """Measured from the pixels of the frame with no E line: the line runs from the word's first ink to its last
    within 4 px each side, in Geist and in Geist Mono, and no ink of the word (the p of www.example.com?) reaches the
    line's rows; its top is within a fifth of the font's size and 4 px under the baseline."""
    from film import figure as notation
    ch, d, tl = dns("strong, underline")
    _, d0, tl0 = dns("")
    k = next(k for k, s in enumerate(ch.sentences) if s.text.startswith(start))
    (t, i), (t0, i0) = stage.still(tl, k), stage.still(tl0, k)
    fig = dict(tl.figures)["dns"]
    n = fig.parts["note"] if word == "192.0.2.7" else next(x for x in fig.texts if notation.content(x) == word)
    size, base = notation.font_of(n)[1], float(n.get("y"))
    lines = [tuple(map(float, x)) for x in LINE.findall(stage.frame(t, d, i))]
    x1, y, x2, _ = next(ln for ln in lines if base < ln[1] < base + size * 0.5 and
                        abs((ln[0] + ln[2]) / 2 - float(n.get("x")) - (0 if n.get("text-anchor") == "middle" else (ln[2] - ln[0]) / 2)) < 60)
    px = luma(pixels(t0, d0, i0, tmp_path))
    band = px[round(base - 0.8 * size):round(base + 0.3 * size), round(x1) - 12:round(x2) + 12]
    ink = np.abs(band - np.median(band)) > 40
    cols = np.where(ink.any(0))[0] + round(x1) - 12
    assert abs(cols.min() - x1) <= 4 and abs(cols.max() + 1 - x2) <= 4, (word, cols.min(), cols.max() + 1, x1, x2)
    rows = px[round(y - stage.LINE_MIN) - 1:round(y + stage.LINE_MIN) + 1, round(x1):round(x2)]
    assert not (np.abs(rows - np.median(band)) > 40).any(), f"{word}: its ink reaches the line's rows"
    assert y - stage.LINE_MIN <= base + 0.2 * size + 4, "the line stays the word's: within its descent and a small gap"


def test_a_turned_text_and_a_part_with_one_text_shown_of_two():
    """A text turned a quarter gets no line (not a stub at its foot); a part looked at with one text shown and one
    still hidden underlines the one shown."""
    import test_figure as F
    from film import figure as notation
    from film.pictures import figure as runtime
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">'
           '<g id="pair"><text x="300" y="300" font-size="52">shown</text>'
           '<text id="later" data-hidden="" x="300" y="420" font-size="52">later</text></g>'
           '<text id="tilted" x="1500" y="700" font-size="52" transform="rotate(90 1500 700)">turned</text></svg>')
    plan = F.plan_of(F.HASH_PLAN, hashing=svg)
    fig = plan.figures["hashing"]
    look = dataclasses.replace(cast.look(plan), ways=("underline",))
    tr = runtime.Tracks({}, ((0.0, 9.0, ("pair", "tilted")),), frozenset())
    out = runtime.draw(fig, tr, look, 2.0)
    lines = [tuple(map(float, x)) for x in LINE.findall(out)]
    (x0, y, w, h), _ = notation.text_box(next(x for x in fig.texts if notation.content(x) == "shown"), fig.matrix[fig.texts[0]])
    assert len(lines) == 1 and x0 - 1 < lines[0][0] < lines[0][2] < x0 + w + 1 and 300 < lines[0][1] < 330, lines


def test_unsaid_flags_a_sentence_that_names_what_is_held_back():
    """Under `strong` only, a polisher learns where the directions do not say what the sentence is about."""
    counts = {}
    for name in STAGE_FILMS:
        plan, ch, d, tl = fixture(name, "strong")
        found = [f for f in lint.check(lint.Seen(plan, ch, tl, d)) if f.rule == "unsaid"]
        counts[name] = len({f.sentence for f in found})
        plan, ch, d, tl = fixture(name)
        assert not [f for f in lint.check(lint.Seen(plan, ch, tl, d)) if f.rule == "unsaid"]
    print("unsaid sentences under strong:", counts)
    assert counts["hash"] >= 1  # "owl never moved", owl held back
