"""The cast: the notation compiled, what code enforces on a drawing, the look, and the drawer's brief.
Drawings are the spike's (opus, variant d: ~/drafts/studio-rewrite/spikes/cast/out/)."""
import re

import pytest

from film import cast, story

KEY_CARD = """part shadow pivot 100 180
 ellipse 100 180 50 7 f=muted
end
part card pivot 100 168
 path M72 32 L128 32 L150 58 L150 158 Q150 168 140 168 L60 168 Q50 168 50 158 L50 58 Z f=accent
 rect 64 80 72 76 r8 f=paper
 line 56 66 144 66 s=accent2
 part hole pivot 100 50
  circle 100 50 9 f=paper
  circle 100 44 15 s=accent2 thick
 end
 part marks pivot 100 118
  curve 74 98 84 92 94 102 106 92 116 102 126 96 thick
  curve 74 120 86 112 98 124 110 112 126 120 thick
  curve 74 142 84 136 94 146 104 136 112 142 thick
 end
end
pose rest
pose falling | card x=4 y=-12 r=-12 | shadow s=0.6 o=0.7
pose landed | card s=0.95 | shadow s=1.3"""
CARD = story.Member("key_card", "one key to be stored", ("card", "hole", "marks", "shadow"), ("rest", "falling", "landed"), "medium")

CLIENT = """part base pivot 100 145
 poly 40 124 160 124 186 166 14 166
 poly 14 166 186 166 182 172 18 172 f=muted
 rep 12 9 0 rect 50 129 7 4 r1 thin
 rect 80 154 40 10 r2 thin
end
part light pivot 168 158
 circle 168 158 2.5 f=muted
end
part screen pivot 100 124
 rect 40 36 120 88 r5
 rect 48 46 104 70 r1 f=muted
 rep 6 0 7 line 94 66 140 66 thin dash
end
part arcs pivot 156 44 hidden
 arc 156 44 10 -80 -10
 arc 156 44 20 -80 -10
 arc 156 44 30 -80 -10
 circle 156 44 2 f=ink
end
pose idle | light f=muted
pose sending | arcs o=1 s=accent | screen y=-6
pose connected | screen f=accent2 | light f=accent"""
LAPTOP = story.Member("client", "the client computer", ("screen", "base", "arcs", "light"), ("idle", "sending", "connected"), "medium")


def plan(look="warm, mechanical", title="How a hash table handles collisions", cast_=(CARD, LAPTOP)):
    return story.Plan(title, "Two keys share a slot.", "bee and guy", look, {m.id: m for m in cast_}, {}, ())


def test_spike_drawings_compile_to_parts_pivots_and_poses():
    d = cast.parse_drawing(KEY_CARD, CARD)
    assert set(CARD.parts) <= set(d.parts) and set(d.poses) == set(CARD.poses)
    assert d.nesting["hole"] == "card" and d.nesting["card"] == "" and d.pivots["hole"] == (100, 50)
    assert d.poses["falling"]["card"].turn == -12 and d.poses["falling"]["shadow"].opacity == 0.7
    assert '<g data-part="hole"/>' in d.parts["card"]  # a nested part sits in its holder, in drawing order
    assert cast.parse_drawing(KEY_CARD, CARD) == d  # the same text compiles to the same drawing


def test_fragments_hold_tokens_only_and_no_widths_or_text():
    text = CLIENT + "\ntext 10 10 hello\nstyle .a{}\n"
    text = text.replace("circle 168 158 2.5 f=muted", "circle 168 158 2.5 f=#ff0000 s=red glow=1")
    d = cast.parse_drawing(text, LAPTOP)
    every = "".join(d.parts.values())
    assert set(re.findall(r'(?:fill|stroke)="([^"]*)"', every)) <= set(cast.TOKENS) | {"none"}
    assert "stroke-width" not in every and "text" not in every and "style" not in every
    assert 'fill="muted" stroke="ink"' in d.parts["light"]  # a foreign colour repaired to a token


def test_rep_and_ring_repeat_a_command():
    d = cast.parse_drawing(CLIENT, LAPTOP)
    assert d.parts["base"].count("<rect") == 13
    ring = "part gear pivot 100 100\n circle 100 100 40 f=accent\n ring 12 100 100 rect 96 52 8 10\nend\npose a\npose b | gear r=15 f=accent2\n"
    g = cast.parse_drawing(ring, story.Member("g", "a gear", ("gear",), ("a", "b"), "small"))
    assert g.parts["gear"].count("<rect") == 12 and g.parts["gear"].count("matrix(") == 11


def test_a_hidden_part_stays_hidden_in_poses_that_do_not_show_it():
    d = cast.parse_drawing(CLIENT, LAPTOP)
    assert d.poses["idle"]["arcs"].opacity == 0 and d.poses["connected"]["arcs"].opacity == 0
    assert d.poses["sending"]["arcs"].opacity == 1 and d.poses["sending"]["arcs"].fill == "accent"


def test_a_missing_part_or_pose_or_an_unreadable_line_is_refused():
    with pytest.raises(story.Refusal, match="parts hole missing"):
        cast.parse_drawing(KEY_CARD.replace("part hole", "part ring"), CARD)
    with pytest.raises(story.Refusal, match="poses landed missing"):
        cast.parse_drawing(KEY_CARD.replace("pose landed", "pose done"), CARD)
    with pytest.raises(story.Refusal) as e:
        cast.parse_drawing(KEY_CARD.replace(" rect 64 80 72 76 r8 f=paper", " rect 64 80 f=paper"), CARD)
    assert e.value.line == 6
    cast.parse_drawing(KEY_CARD.replace("pose rest", "Here is the card.\npose rest"), CARD)  # prose is dropped


def test_every_pose_is_clamped_inside_the_canvas():
    d = cast.parse_drawing(KEY_CARD.replace("card x=4 y=-12", "card x=90 y=-80"), CARD)
    x, y, w, h = d.box
    assert min(x, y) + cast.PAD >= cast.EDGE - 0.5 and max(x + w, y + h) - cast.PAD <= 200 - cast.EDGE + 0.5
    s = d.poses["falling"]["card"]
    assert s.x < 90 and s.y > -80  # nudged back, still moved and still turned
    wide = story.Member("row", "a row", ("bar",), ("a", "b"), "wide")
    r = cast.parse_drawing("part bar pivot 160 80\n rect 20 60 280 40\nend\npose a\npose b | bar s=1.4\n", wide)
    assert r.box[0] + cast.PAD >= cast.EDGE - 0.5 and r.box[0] + r.box[2] - cast.PAD <= 320 - cast.EDGE + 0.5


def test_backgrounds_go_behind_what_they_sit_with():
    late = "part card pivot 100 100\n rect 50 40 100 120 f=accent\n part glow pivot 100 100\n  circle 100 100 70 f=muted\n end\nend\npose a\npose b | glow o=0 | card r=10\n"
    d = cast.parse_drawing(late, story.Member("c", "a card", ("card", "glow"), ("a", "b"), "medium"))
    assert d.parts["card"].startswith('<g data-part="glow"/>')


def test_a_pose_that_changes_too_little_is_flagged_with_the_drawing_kept():
    with pytest.raises(story.Refusal, match="landed changes") as e:
        cast.parse_drawing(KEY_CARD.replace("pose landed | card s=0.95 | shadow s=1.3", "pose landed | card x=4 y=-12 r=-12 | shadow s=0.6 o=0.7"), CARD)
    assert e.value.drawing.member == "key_card"
    with pytest.raises(story.Refusal, match="sending changes"):  # thin arcs appearing: the spike's commonest miss
        cast.parse_drawing(CLIENT.replace("arcs o=1 s=accent | screen y=-6", "arcs o=1"), LAPTOP)


def test_svg_shifts_each_part_about_its_pivot_in_the_films_colours():
    d, lk = cast.parse_drawing(KEY_CARD, CARD), cast.look(plan())
    out = cast.svg(d, d.poses["falling"], lk)
    assert "translate(104 156) rotate(-12) scale(1.0000) translate(-100 -168)" in out
    assert 'opacity="0.700"' in out and lk.colours["accent"] in out
    assert not re.search(r'="(ink|paper|accent2?|muted)"', out)
    widths = {float(w) / lk.stroke for w in re.findall(r'stroke-width="([^"]*)"', out)}
    assert widths <= {1.0, 0.55, 1.6} and lk.wobble == 0  # one width set by the film, thin and thick from it
    assert cast.svg(d, d.poses["falling"], lk) == out
    lit = cast.svg(d, {"card": cast.Shift(fill="accent2")}, lk)
    assert lit.count(lk.colours["accent2"]) > out.count(lk.colours["accent2"])


def test_the_look_is_the_same_for_the_same_plan_and_follows_its_words(monkeypatch):
    monkeypatch.setattr(cast, "DIRECTION", "words")  # the words direction, whatever the default is
    assert cast.look(plan()) == cast.look(plan())
    blue, toy = cast.look(plan("fine technical blueprint")), cast.look(plan("chunky toy-like, flat colour"))
    assert blue.fill == "line" and blue.stroke < 3 and blue.corner < 1 and blue.wobble == 0
    assert toy.fill == "flat" and toy.stroke > 5 and toy.corner > 1 and toy.shadow > 0
    assert blue.colours["accent"] != toy.colours["accent"]
    other = cast.look(plan(title="How DNS finds an address"))
    assert other.colours != cast.look(plan()).colours  # the same words, another film: its own accents
    assert all(re.fullmatch(r"#[0-9A-F]{6}", c) for c in other.colours.values())


def test_the_brief_names_the_canvas_the_parts_and_the_other_members(monkeypatch):
    monkeypatch.setattr(cast, "DIRECTION", "words")  # without a direction's manner, the look words are passed on
    wide = story.Member("table", "the hash table, five slots", ("slot0", "slot1"), ("empty", "clash"), "wide")
    b = cast.brief(wide, plan(cast_=(CARD, wide)))
    assert "Canvas 320x160" in b and "Parts: slot0, slot1." in b and "Poses: empty; clash." in b
    assert "key_card (one key to be stored)" in b and "Look: warm, mechanical" in b


# What a breaker from another model family found (~/drafts/studio-rewrite/breakers/parts/cast-codex.md).

SQ = story.Member("m", "a thing", ("p",), ("a", "b"), "medium")


def one(shape, poses="pose a\npose b | p r=30 f=accent2", pivot="100 100"):
    return cast.parse_drawing(f"part p pivot {pivot}\n {shape}\nend\n{poses}\n", SQ)


def drawn(d):
    """The box without the line's reach: the geometry itself."""
    x, y, w, h = d.box
    return x + cast.PAD, y + cast.PAD, x + w - cast.PAD, y + h - cast.PAD


def test_shapes_that_no_pose_moves_are_held_inside_the_canvas_too():
    d = one("rect -20 40 250 80 f=accent", "pose a\npose b | p f=accent2")
    x0, _, x1, _ = drawn(d)
    assert x0 >= cast.EDGE - 0.5 and x1 <= 200 - cast.EDGE + 0.5
    with pytest.raises(story.Refusal) as e:  # the root never moves, so it cannot be nudged: sent back
        cast.parse_drawing("rect -20 40 250 80 f=accent\npart p pivot 100 100\n rect 50 50 9 9\nend\npose a\npose b | p r=40\n", SQ)
    assert e.value.line == 1


def test_curves_arcs_and_open_fills_are_measured_as_drawn():
    _, _, _, y1 = drawn(one("curve 20 20 20 100 180 100 180 20", "pose a\npose b | p f=accent2 o=0.9"))
    assert y1 > 105  # the cubic through those points bulges below its lowest point
    x0, y0, x1, y1 = drawn(one("path M90 100 A40 40 0 1 1 110 100"))
    assert y1 - y0 > 70  # a near-full circle, not a short line between its ends
    x0, y0, x1, y1 = drawn(one("path M20 20 L180 20 L180 180 f=accent s=none", "pose a\npose b | p f=accent2"))
    assert (x0, y0) == (20, 20) and (x1, y1) == (180, 180)  # SVG fills an open path as if closed


def test_the_box_holds_the_thickest_line_and_the_shadow_of_every_look():
    assert cast.PAD >= 6.0 * 1.6 * 1.3 / 2 and cast.PAD >= 4.0
    d = one("rect 10 10 180 180 f=accent s=ink thick", "pose a | p x=100\npose b | p f=accent2")
    assert drawn(d)[2] <= 200 - cast.EDGE + 0.5


def test_the_box_holds_a_turn_on_its_way_between_two_poses():
    x0, y0, x1, y1 = drawn(one("rect 10 10 180 180 f=accent", "pose a\npose b | p r=90 f=accent2"))
    assert x0 < -20 and x1 > 220  # half way round, the square's corners reach 100 ± 127


def test_a_pose_that_draws_the_same_picture_is_refused():
    with pytest.raises(story.Refusal, match="b changes"):
        one("rect 30 30 140 140 f=accent s=ink thick", "pose a\npose b | p f=accent")


def test_a_faint_part_is_still_held_inside_the_canvas():
    d = one("rect 40 40 120 120 f=accent", "pose a | p o=0.4 x=200\npose b")
    assert d.poses["a"]["p"].x < 200 and drawn(d)[2] <= 200 - cast.EDGE + 0.5


def test_path_data_is_read_and_written_again_never_passed_through():
    assert 'd="M20 20 L180 40 L100 180 Z"' in one("path M20  20,L180 40 L100 180 Z f=accent").parts["p"]
    for bad in ('path M20 20L40 40"style="fill:red;stroke:red', "path M20 20 L40 40 &", "path M20 20 L40", "path L20 20 30 30"):
        with pytest.raises(story.Refusal) as e:
            one(bad)
        assert e.value.line == 2


def test_numbers_must_be_finite_and_near_the_canvas():
    for bad in ("circle 100 100 1e999", "rect 0 0 100000 100000 f=accent"):
        with pytest.raises(story.Refusal, match="line 2"):
            one(bad)
    for poses in ("pose a | p r=1e999\npose b", "pose a | p x=1e999\npose b"):
        with pytest.raises(story.Refusal, match="line 4"):
            one("rect 50 50 90 90 f=accent", poses)
    with pytest.raises(story.Refusal, match="line 1"):
        one("rect 50 50 90 90 f=accent", pivot="nan 100")


def test_repetition_is_counted_and_bounded():
    with pytest.raises(story.Refusal, match="line 2"):
        one("ring 0 100 100 circle 100 50 10")
    with pytest.raises(story.Refusal, match="line 2"):
        one("rep 72 0 0 rep 72 0 0 rep 72 0 0 rep 72 0 0 circle 100 50 10")
    with pytest.raises(story.Refusal, match="too dense"):  # each line within bounds, the whole far too heavy
        one("\n ".join(["ring 72 100 100 rect -2000 -2000 2000 2000 f=accent"] * 5))
    with pytest.raises(story.Refusal, match="parts"):  # nested ever deeper, past what a drawing can mean
        one("".join(f"part q{i} pivot 1 1\n" for i in range(2000)) + "circle 100 100 50")


def test_a_label_marks_where_the_name_is_set_in_type():
    d = cast.parse_drawing(KEY_CARD.replace(" rect 64 80 72 76 r8 f=paper", " rect 64 80 72 76 r8 f=paper\n label 66 82 68 40"), CARD)
    assert d.label == ("card", 66, 82, 68, 40)
    lk = cast.look(plan(), "night")
    alone, both = cast.svg(d, {}, lk, ("cat", "", 0.0)), cast.svg(d, {}, lk, ("cat", "24", 1.0))
    assert ">cat</text>" in alone and ">24</text>" not in alone and ">24</text>" in both
    size = lambda s: float(re.search(r'font-size="([\d.]+)"[^>]*>cat<', s)[1])
    assert size(alone) > size(both) and size(alone) * 3 * cast.MONO <= 68  # as large as fits, and no wider than the label
    with pytest.raises(story.Refusal):
        cast.parse_drawing(KEY_CARD.replace("end\npose rest", "label 1 2 0 4\nend\npose rest"), CARD)


def test_a_direction_tells_the_drawer_its_manner():
    for name in ("night", "paper", "cut"):
        b = cast.brief(CARD, plan(), cast.look(plan(), name))
        assert cast.MANNERS[name] in b and "Look:" not in b
    assert "Look: warm, mechanical" in cast.brief(CARD, plan(), cast.look(plan(), "words"))


def test_a_label_is_read_like_every_other_number():
    for bad in ("label 66 82 68", "label 66 82 68 nan", "label 66 82 68 1e9", "label 180 82 68 40", "label 66 82 -5 40"):
        with pytest.raises(story.Refusal):
            cast.parse_drawing(KEY_CARD.replace("end\npose rest", f"{bad}\nend\npose rest"), CARD)
    with pytest.raises(story.Refusal):  # one place for the name
        cast.parse_drawing(KEY_CARD.replace("end\npose rest", "label 66 82 68 40\nlabel 66 82 68 40\nend\npose rest"), CARD)


def test_the_accent_stays_only_in_the_last_pose_that_brings_it():
    two = KEY_CARD.replace("pose falling | card x=4 y=-12 r=-12", "pose falling | card x=4 y=-12 r=-12 f=accent").replace(
        "pose landed | card s=0.95", "pose landed | card s=0.95 f=accent")
    d = cast.parse_drawing(two, CARD)
    assert d.poses["falling"]["card"].fill is None and d.poses["falling"]["card"].turn == -12  # moves, uncoloured
    assert d.poses["landed"]["card"].fill == "accent"


def test_a_film_takes_the_default_direction_unless_its_look_line_names_one():
    assert cast.look(plan()) == cast.look(plan(), cast.DIRECTION)
    assert cast.look(plan("paper, calm")).manner == "paper" and cast.look(plan("cut")).fill == "flat"
    assert cast.look(plan("warm, paper-and-string")).manner == cast.look(plan("warm, paper-and-string"), cast.DIRECTION).manner


# The looks: which one a film has, how films vary within one, and what every look guarantees ---------------

TITLES = ("Why is the sky blue?", "How a hash table handles collisions", "How a library loan is recorded",
          "How TCP opens a connection", "Why ice floats", "What a B-tree does to stay balanced", "How mRNA becomes protein")
WORDS_LINES = ("words | warm, mechanical", "words | ice, hand-drawn", "words | fire, urgent", "words | green, organic",
               "words | night, cosmic", "words | rose, playful", "words | chunky toy", "words | fire, hot",
               "words | earth, craft", "words | red light", "words |", "words | bold, poster", "words | rust, iron",
               "words | sunset, amber")


def extremes(n):
    """Every corner of a look's variation (each end of the turn, of the tint and of the lightness, and the middle),
    with every accent it allows: (name, colours)."""
    v, out = cast.VARY[n], []
    ends = lambda r: (0.0, 1.0) if r and r[0] != r[1] else (0.5,)
    for turn in (*v["ground"], 0):
        for tint in ends(v["chroma"]) + (0.5,):
            for light in ends(v["light"]):
                for k in range(len(v["accents"])):
                    out.append((f"{n} {turn:+} t{tint} l{light} #{k}", cast.vary(n, turn, (k + 0.5) / len(v["accents"]), tint, light)))
    return out


def every_look(words=None):
    """(name, look) for every look a film can have: the three directions as they were, the corners of their
    variation (`extremes`), and the words look for several titles and look words (its warm, cold, green, violet and
    pink hues, fire and red light): each title with each line, or with `words`="paired", each title with one line."""
    out = [(n, cast.look(plan(), n)) for n in ("paper", "night", "cut")]
    for n in cast.VARY:
        out += [(name, cast._readable(cast.Look(seed=0, **{**cast.DIRECTIONS[n], "colours": c}))) for name, c in extremes(n)]
    pairs = zip(TITLES, WORDS_LINES) if words == "paired" else ((t, w) for t in TITLES for w in WORDS_LINES)
    out += [(f"{t[:12]} {w}", cast.look(plan(w, t))) for t, w in pairs]
    v = cast.VARY["night"]["accents"]  # the one ground (nothing before the bar): night's own, every accent it allows
    out += [(f"night one #{k}", cast._readable(cast.Look(seed=0, **{**cast.DIRECTIONS["night"], "colours": cast.vary(
        "night", 0, (k + 0.5) / len(v), ground=False)}))) for k in range(len(v))]
    return out


QUIETER = 1.5  # ink against a ground, at the least, times what muted has there: a quiet label is seen to be quiet


def look_name(name):
    return next((n for n in ("paper", "night", "cut") if name.startswith(n)), "words")


def test_every_look_keeps_every_floor_the_stage_and_the_figure_hold():
    """In every look and every corner of a film's variation: the ink reads on the paper and on a card (accent2),
    the paper on a marked card (accent), at the figure's floor (stage.CODE_SEEN); a card stands off the ground by its
    look's BODY_SEEN; muted, as the figure draws it, reads on the paper at QUIET_INK and is visibly quieter than ink;
    a quiet member keeps QUIET_INK; the accent reads on the paper and on the code panel; the warn reads on the paper
    and is warm; a ring on a window's field reads on what it is drawn on (cast.ring_grounds: the rest of the window,
    veiled or faded while the field is read); each hue name reads on the paper and on a card, near its hue."""
    from film import figure
    from film.pictures import stage
    floor = stage.CODE_SEEN
    for name, lk in every_look():
        c, C = lk.colours, cast._contrast
        muted = figure.role_of(c["muted"], lk)
        panel = cast._mix(c["paper"], c["ink"], 0.05)
        checks = {
            "ink on paper": C(c["ink"], c["paper"]) >= floor, "ink on accent2": C(c["ink"], c["accent2"]) >= floor,
            "paper on accent": C(c["paper"], c["accent"]) >= floor, "muted on paper": C(muted, c["paper"]) >= cast.QUIET_INK,
            "body on ground": C(c["accent2"], c["paper"]) >= cast.BODY_SEEN[look_name(name)] - 0.01,
            "muted quieter on paper": C(c["ink"], c["paper"]) >= QUIETER * C(muted, c["paper"]),
            "quiet ink": C(cast._mix(c["paper"], c["ink"], lk.quiet), c["paper"]) >= cast.QUIET_INK,
            "accent on panel": C(c["accent"], panel) >= floor,
            "warn on paper and on a card": min(C(c["warn"], c["paper"]), C(c["warn"], c["accent2"])) >= cast.WARN_ON,
            "warn is warm": 0 <= cast._lch(c["warn"])[2] <= 60,
            "field where it is drawn": min(C(c["field"], g) for g in cast.ring_grounds(c)) >= cast.RING_SEEN,
            "hue names are their hue": all(cast._apart(cast._lch(c[h])[2], cast.SHADES[h][2]) <= 2
                                           and abs(cast._lch(c[h])[0] - cast.SHADES[h][0]) <= cast.HUE_SHIFT + 0.005
                                           for h in cast.SHADES),
            "red is not warn": cast.distance(c["red"], c["warn"]) >= cast.CONFUSE,
        }
        assert all(checks.values()), f"{name}: {[k for k, ok in checks.items() if not ok]} {c}"


def test_this_one_is_never_mistaken_for_wrong():
    """In every look, every corner of its variation and every words line (fire, red light, rust, sunset among them),
    the accent and warn are WARN_APART degrees and WARN_SEEN in OKLab apart. A film from before keeps its look: old
    paper's vermilion and old cut's saffron accent stay (no old drawing has warn, which came with the bar form)."""
    worst = (360.0, 9.0, "")
    for name, lk in every_look():
        c = lk.colours
        if name in ("paper", "cut"):  # old plans, unvaried: their drawings have no warn (it came with the bar form)
            assert c["accent"] in ("#D9482B", "#F5B53F")
            continue
        hue, dist = cast._apart(cast._lch(c["accent"])[2], cast._lch(c["warn"])[2]), cast.distance(c["accent"], c["warn"])
        worst = min(worst, (hue, dist, name))
        assert hue >= cast.WARN_APART - 0.5 and dist >= cast.WARN_SEEN, (name, c["accent"], c["warn"], hue, dist)
    fire = cast.look(plan("words | fire, hot", "Why does fire glow?")).colours
    assert cast._lch(fire["warn"])[2] < 60 and cast._apart(cast._lch(fire["accent"])[2], cast._lch(fire["warn"])[2]) >= 59


def test_a_varied_look_is_still_that_look_and_films_on_one_ground_are_told_apart():
    """Within a look a film's ground keeps the look's lightness (within VARY's light) and its family: paper warm (hue
    60 to 100, sand to cream, or a warm grey), night blue-black to indigo-black (hue 230 to 290) or a cool charcoal;
    ink and warn stay; the ground's extremes lie at least 0.02 apart in OKLab (what a person sees), and seven titles
    get at least three accents."""
    family = {"paper": (60, 100), "night": (230, 290), "cut": (190, 320)}
    for n, v in cast.VARY.items():
        base = cast.DIRECTIONS[n]["colours"]
        grounds = []
        for name, c in extremes(n):
            l, ch, h = cast._lch(c["paper"])
            assert abs(l - cast._lch(base["paper"])[0]) <= max(map(abs, v["light"])) + 0.01, name
            assert family[n][0] <= h <= family[n][1] or ch < 0.008, (name, c["paper"], h)
            assert c["ink"] == base["ink"] and c["warn"] == base["warn"]
            grounds.append(c["paper"])
        assert max(cast.distance(a, b) for a in grounds for b in grounds) >= 0.02, n
    seen = {n: {cast.look(plan(f"{n} | calm", t)).colours["accent"] for t in TITLES} for n in cast.VARY}
    assert all(len(s) >= 3 for s in seen.values()), seen  # films in one look differ


@pytest.mark.parametrize("line, kept", [("| calm", "| calm"), ("|", "|"), ("Night | cool", "| cool"),
                                        ("night, cool", "| cool"), ("warm, mechanical", "| warm, mechanical"),
                                        ("Paper | warm", "paper | warm"), ("cut, bold", "cut | bold")])
def test_a_look_line_becomes_one_that_names_a_look_or_the_one_ground(line, kept):
    t = "How a hash table handles collisions"
    assert cast.look_line(t, line) == kept
    if "|" in line and "ight" not in line:  # a line in the bar form reads as what it becomes (one without is a plan
        assert cast.look(plan(line, t)) == cast.look(plan(cast.look_line(t, line), t))  # from before, unvaried)


PLAN_WITH = "T t\nR r\nX 1\nL {}\nC a | a | p | q | small\nC b | b | p | q | small\nH 1 p | x | opens: a | closes: b\n"


@pytest.mark.parametrize("line, read", [("**night** | cool", "night"), ("night. | cool", "night"), ("night: | cool", "night"),
                                        ("the night | cool", "night"), ("`night` | cool", "night"), ("night-time | cool", "night"),
                                        ("paper/night | warm", "paper")])
def test_a_slip_before_the_bar_is_read_as_the_look_it_names(line, read):
    kept = "" if read == "night" else f"{read} "  # night, from a writer, is the one ground: nothing before the bar
    assert cast.read_head(line.partition("|")[0]) == read and cast.look_line("t", line).startswith(f"{kept}| ")
    assert story.parse_plan(PLAN_WITH.format(line), 1).look == line  # the parser takes it as written
    assert cast.look(plan(line, "t")).manner == cast.look(plan(cast.look_line("t", line), "t")).manner == read


@pytest.mark.parametrize("line", ["neon | calm", "nigth | cool"])
def test_a_look_that_does_not_exist_is_the_one_ground_for_a_writer_and_refused_in_a_plan_edited_by_hand(line):
    assert cast.look_line("t", line) == f"| {line.partition('|')[2].strip()}"  # never refused in make
    with pytest.raises(story.Refusal, match="before its bar; name one of paper, night, matte, cut, words"):
        story.parse_plan(PLAN_WITH.format(line), 1)  # a polisher's typo in plan.txt is named


def test_a_plan_from_before_keeps_its_look_and_a_new_one_names_its_own():
    """A plan whose look line has no bar was made before looks were named and varied: it keeps exactly the look
    it had (DIRECTION, or the direction it named). A new plan's line names its look, `<look> | <mood>`, the
    writer's, or nothing before the bar for the one ground, and only such a line varies."""
    for t in TITLES:
        assert cast.look(plan("warm, paper-and-brass", t)).colours == cast.look(plan(), "paper").colours
        assert cast.look(plan("night, glassy", t)).colours == cast.look(plan(), "night").colours
        assert cast.look_line(t, "warm, mechanical") == "| warm, mechanical"
    assert cast.look_line("x", "night, glassy") == "| glassy" and cast.look_line("x", "cut | bold") == "cut | bold"
    assert cast.look_line("x", "paper") == "paper |"


def test_a_film_with_no_word_about_its_look_is_on_night_the_same_ground_for_every_title():
    """His rule: one ground for all his films, flat, dark and neutral. A plan whose look line names nothing before its
    bar (what writers.plan keeps for night, for none and for a look that does not exist) is on night's own ground,
    accent2 and muted for every title; only its accent moves with the title, as before."""
    night = cast.DIRECTIONS["night"]["colours"]
    looks = [cast.look(plan("| quiet, precise", t)) for t in TITLES]
    assert {lk.manner for lk in looks} == {"night"} and cast.GROUND == "night"
    for k in ("paper", "accent2", "muted", "ink", "warn"):
        assert {lk.colours[k] for lk in looks} == {night[k]}, k
    assert len({lk.colours["accent"] for lk in looks}) >= 3  # the accent still varies by title
    for line in ("|", "neon | calm", "| warm, mechanical"):
        assert cast.look(plan(line, TITLES[0])).colours["paper"] == night["paper"]


def test_a_request_for_another_look_still_gets_it_and_an_old_night_line_keeps_its_varied_ground():
    """`L paper | ...` is paper, varied by its title as before; a `night | ...` line in a plan from before today
    stages exactly as it was made, its ground moved by its title."""
    for t in TITLES[:3]:
        lk = cast.look(plan("paper | warm, calm", t))
        assert lk.manner == "paper" and cast._lch(lk.colours["paper"])[0] > 0.9
    old = {cast.look(plan("night | quiet, precise", t)).colours["paper"] for t in TITLES}
    assert len(old) > 1 and cast.DIRECTIONS["night"]["colours"]["paper"] not in old


@pytest.mark.parametrize("request_", ["Why does light bend in water?", "How do white blood cells find a germ?",
                                      "I'm stuck on this page: how does Raft elect a leader?", "how to cut a mango",
                                      "Why do leaves change colour?", "How are words stored in a trie?"])
def test_an_ordinary_word_in_a_request_is_no_ask_for_another_ground(request_):
    """Audit 4, finding 6: `light`, `white`, `page`, `cut`, `colour` and `words` alone say nothing about the look."""
    assert cast.asked(request_) == set()
    for line in ("paper | calm", "cut | bold", "words | fire"):
        assert cast.look_line("t", line, request_) == f"| {line.partition('|')[2].strip()}"


@pytest.mark.parametrize("request_, ground", [
    ("How a hash table works, on paper", "paper"), ("a light background, please: how DNS works", "paper"),
    ("How DNS works, as a light film", "paper"), ("TCP on a white background", "paper"),
    ("A paper look for how Raft works", "paper"), ("Raft in a paper-style film", "paper"),
    ("How a CPU cache works, as a cut-out collage", "cut"), ("Paxos in cutout shapes", "cut"),
    ("A sorting network, in colour", "words"), ("Merge sort in color", "words"),
    ("A colourful look for how GC works", "words"), ("A colorful style for TLS", "words")])
def test_a_phrase_about_the_look_still_asks_for_its_ground(request_, ground):
    assert ground in cast.asked(request_)
    line = {"paper": "paper | calm", "cut": "cut | bold", "words": "words | fire"}[ground]
    assert cast.look_line("t", line, request_) == line


# films-5/hash-table/cast/key.txt: label inside a pose-coloured part (s=accent on f=accent2)
FILMS5_KEY = """# drawn for: night
part key pivot 100 100
 part label pivot 100 100
  rect 30 65 140 70 r6 f=accent2 s=ink
  label 45 80 110 40
 end
end
pose plain
pose lit | label s=accent s=1.1"""

FILMS5_KEY_MEMBER = story.Member(
    "key", 'a plain labelled box holding the key "kiwi"', ("label",), ("plain", "lit"), "small",
)


def test_a_pose_coloured_label_keeps_word_contrast_on_stage():
    """T10: films-5 hash-table `key` staged in `plain` and `lit` poses. In `lit`, `_hand` keeps the
    rect's fill as `accent2` and puts `accent` on its stroke, so the label's text stays `ink` (not
    knocked out to `paper`) and keeps >= QUIET_INK contrast with the rect's fill; `plain` is unchanged."""
    from film.direction import InstanceName, MemberId, Pose, PoseName
    from film.pictures import stage
    from test_legible import speak

    p = plan("| thin, technical", "How a hash table finds a key without looking at every entry", (FILMS5_KEY_MEMBER,))
    lk = cast.look(p)
    d = cast.parse_drawing(FILMS5_KEY, FILMS5_KEY_MEMBER)
    key = InstanceName(MemberId("key"))
    sent = lambda text, pose: story.Sentence(text, tuple(text.split()), (), (Pose(key, PoseName(pose), cue=0),), 0)
    ch = story.Chapter(1, ("lookup",), (
        sent("First the key box arrives on stage.", "plain"),
        sent("Then the key box lights up for lookup.", "lit"),
    ))
    spoken = [speak(s) for s in ch.sentences]
    tl = stage.stage(ch, p, {"key": d}, spoken, lk, text_min=stage.FLOOR)

    def read_key_colours(t: float) -> tuple[str, str, str]:
        doc = stage.frame(tl, {"key": d}, round(t * stage.FPS))
        rect = re.search(r'<rect x="30" y="65"[^>]*fill="(#[0-9A-Fa-f]{6})"[^>]*stroke="(#[0-9A-Fa-f]{6})"', doc)
        text = re.search(r'<text[^>]*fill="(#[0-9A-Fa-f]{6})"[^>]*>kiwi</text>', doc)
        assert rect is not None and text is not None, doc
        return rect[1], rect[2], text[1]

    plain_fill, plain_stroke, plain_text = read_key_colours(tl.sentences[0][1] - 0.1)
    lit_fill, lit_stroke, lit_text = read_key_colours(tl.sentences[1][1] - 0.1)

    assert plain_fill == lk.colours["accent2"]
    assert plain_stroke == lk.colours["ink"]
    assert plain_text == lk.colours["ink"]
    assert cast._contrast(plain_text, plain_fill) >= cast.QUIET_INK

    assert lit_fill == lk.colours["accent2"]
    assert lit_stroke == lk.colours["accent"]
    assert lit_text == plain_text == lk.colours["ink"]
    assert cast._contrast(lit_text, lit_fill) >= cast.QUIET_INK


def test_a_label_keeps_readable_contrast_under_every_look_and_pose_colour():
    """Whatever colour token a pose gives a part (via `s=` or `f=`), and in every look and hand,
    words set in a label keep readable contrast against the fill directly beneath them."""
    d = cast.parse_drawing(FILMS5_KEY, FILMS5_KEY_MEMBER)
    looks = [
        cast.look(plan("| thin, technical"), "night"),
        cast.look(plan("paper | calm"), "paper"),
        cast.look(plan("cut | bold"), "cut"),
        cast.look(plan("words | fine technical blueprint"), "words"),  # line hand
        cast.look(plan("words | chunky toy, flat colour"), "words"),  # flat hand
        cast.look(plan("words | warm, soft, solid"), "words"),  # solid hand
    ]
    for lk in looks:
        for tok in (None, *cast.DRAWN):
            sh = {"label": cast.Shift(scale=1.1, fill=tok)} if tok is not None else {}
            for words_arg in (("kiwi", "", 0.0), ("kiwi", "4", 1.0)):
                out = cast.svg(d, sh, lk, words_arg)
                rects = re.findall(r'<rect[^>]*fill="(#[0-9A-Fa-f]{6})"([^>]*)/>', out)
                assert rects
                bg, tail = rects[-1]
                op_m = re.search(r'fill-opacity="([\d.]+)"', tail)
                if op_m is not None:
                    bg = cast._mix(lk.colours["paper"], bg, float(op_m[1]))
                texts = re.findall(r'<text[^>]*fill="(#[0-9A-Fa-f]{6})"[^>]*>([^<]+)</text>', out)
                assert texts
                for tf, word in texts:
                    assert cast._contrast(tf, bg) >= cast.VARIED_SEEN, (lk.manner, lk.fill, tok, word, tf, bg)
            if lk.fill == "flat" and tok == "accent":
                out = cast.svg(d, sh, lk, ("kiwi", "", 0.0))
                assert f'fill="{lk.colours["paper"]}"' in out.split("<text", 1)[1]

    # Inner paper rect directly under the label inside an accent-filled part stays ink on paper (not paper on paper).
    card_with_label = cast.parse_drawing(
        KEY_CARD.replace(" rect 64 80 72 76 r8 f=paper", " rect 64 80 72 76 r8 f=paper\n label 66 82 68 40"),
        CARD,
    )
    lk_night = cast.look(plan(), "night")
    out = cast.svg(card_with_label, {"card": cast.Shift(fill="accent")}, lk_night, ("kiwi", "", 0.0))
    text_fill = re.search(r'<text[^>]*fill="(#[0-9A-Fa-f]{6})"[^>]*>kiwi</text>', out)[1]
    assert text_fill == lk_night.colours["ink"]
    assert cast._contrast(text_fill, lk_night.colours["paper"]) >= cast.QUIET_INK
