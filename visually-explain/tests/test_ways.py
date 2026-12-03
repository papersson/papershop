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
from test_polish import copy, voice  # noqa: F401  (voice: the pool replaced by a steady synthetic one)

FIX = Path(__file__).parent / "fixtures"
STAGE_FILMS = ("hash", "closure", "loan", "fridge", "tcp")
FIGURE_FILMS = ("HASH", "TCP")
# sha256 of every 7th frame's SVG, joined, made by the stage at 210fe9a, before a film could choose its ways
BEFORE = {"hash": "65922477c1f06f94", "closure": "854610bcedf27e29", "loan": "f695f04e5d919fac",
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
                  and abs(stage.light(a, t) - stage.STRONG_FILL) < 1e-6 and not any(m.t0 <= t <= m.t1 for m in a.moves)), None)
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
def test_strong_holds_words_at_a_sixth_and_the_drawing_lines_and_all_at_a_third(name, kind, tmp_path):
    """Measured from the frame's pixels, the words apart from the drawing: every pixel of the held-back member is
    still there (never to nothing); its drawing, a thin outline as much as a mass, near a third; its words near a
    sixth."""
    drawing, words = held_back(name, kind, tmp_path)
    assert drawing.size > 200 and words.size > 200
    assert drawing.min() > 0.25 and drawing.max() < 0.42 and abs(np.median(drawing) - 1 / 3) < 0.04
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
    assert level["card:dog"] == pytest.approx(stage.STRONG_FILL) and level["table"] == pytest.approx(stage.STRONG_FILL)
    _, ch, d, tl, i = still("hash", "strong", 8)  # "two keys, one bucket": owl rests in the bucket pointed at
    level = {a.id: stage.light(a, i / stage.FPS) for a in tl.tracks}
    assert level["card"] == 1 and level["card:dog"] == pytest.approx(stage.STRONG_FILL)


@pytest.mark.parametrize("name", ["hash", "loan", "fridge", "tcp", "closure"])
def test_every_point_is_marked_and_lint_reads_only_what_was_marked(name):
    """Under `underline` every point draws its mark at its middle: an underline under its words, or the part's own
    outline in the accent; lint's `read` asks that the mark was drawn."""
    _, _, d, tl = fixture(name, "underline")
    for a in tl.tracks:
        for s, e, p, v in a.points:
            if e > s:
                assert f'data-mark="{a.id}.{p}"' in stage.frame(tl, d, round((s + e) / 2 * stage.FPS)), (a.id, p, v)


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
    (_, _, w, _), _ = notation.text_box(fig.parts["sum"], fig.matrix[fig.parts["sum"]], "50")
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
    assert not score.against(b, a)[1] and not score.against(a, b)[1]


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
