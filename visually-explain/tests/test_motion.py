"""Confirmed motion picks: positions, glyphs and clocks, without screenshot tolerances."""
import dataclasses
import math
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from film import cast, direction as d, figure, story, words
from film.pictures import continuity, figure as runtime, stage
from test_figure import HASH_PLAN, plan_of


LOOK = cast.look(plan_of(HASH_PLAN))
SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080">
<g id="box"><rect x="100" y="200" width="300" height="120" fill="none" stroke="ink"/>
<text id="value" x="115" y="280" font-family="Geist Mono" font-size="48">port=8080</text></g>
<rect id="wide" data-place="" x="700" y="400" width="900" height="300"/>
<rect id="left" data-place="" x="100" y="600" width="300" height="120"/>
<g id="other"><rect x="700" y="700" width="300" height="120" fill="none" stroke="ink"/>
<text x="750" y="780" font-family="Geist Mono" font-size="48">other</text></g>
<g id="peer_a" data-hidden=""><text x="100" y="900" font-size="48">first</text></g>
<g id="peer_b" data-hidden=""><text x="700" y="900" font-size="48">second</text></g>
<g id="peer_c" data-hidden=""><text x="1300" y="900" font-size="48">third</text></g>
<path id="arrow" data-draw="" d="M 400 150 L 1400 150" stroke="ink" fill="none"/>
</svg>'''


def fig():
    return figure.parse("sample", "a value", SVG, LOOK)


def read(text, f=None):
    def fail(code, why):
        raise ValueError(f"{code}: {why}")
    return figure.change("sample." + text, f or fig(), 2, fail)


def events(*changes, end=7):
    ch = story.Chapter(1, ("one",), (story.Sentence("It comes here", ("It", "comes", "here"), (), changes, 0),), figures=("sample",))
    said = words.Spoken(np.zeros(4 * words.RATE, np.float32), (0., 1., 2.), (.5, 1.5, 2.5))
    return runtime._events(ch, ((2., end),), [said], {"sample": fig()})


def xml(text):
    return ET.fromstring(text if text.startswith("<svg") else f"<svg>{text}</svg>")


@pytest.mark.parametrize('shape', [
    '<rect x="50px" y="50px" width="650px" height="300px" rx="25px" ry="25px"/>',
    '<circle cx="350px" cy="200px" r="330px"/>',
    '<ellipse cx="350px" cy="200px" rx="330px" ry="160px"/>',
    '<polygon points="50px,50px 700px,50px 700px,350px 50px,350px"/>',
])
def test_carry_lengths_use_the_figure_parser(shape):
    source = shape.replace('/>', ' fill="#91d9ac"/>') + '<text x="100px" y="200px" font-size="48px">value42</text>'
    target = '<text x="1100px" y="600px" font-size="48px">value42</text>'
    pair, = continuity.pairs(source, target)
    assert (pair[0].x, pair[0].y, pair[0].size) == (100, 200, 48)
    assert continuity._background(pair[0], '#fff') == '#91d9ac'
    assert not continuity.pairs(source.replace('100px', 'garbage'), target)
    assert not continuity.pairs(source.replace('48px', 'NaN'), target)


def test_carry_offsets_use_the_figure_length_parser():
    source = '<text x="90px" y="180px" dx="10px" dy="20px" font-size="48px">value42</text>'
    value, = continuity.texts(source)
    assert (value.x, value.y) == (100, 200)
    assert not continuity.texts(source.replace('10px', 'bad'))


def test_parser_accepted_pixel_coordinates_render_a_carry():
    source = '<svg viewBox="0 0 1920 1080"><text id="v" x="100px" y="200px" font-size="48px">value42</text><text id="next" x="1100px" y="600px" font-size="48px" data-hidden="">value42</text></svg>'
    f = figure.parse('sample', 'a value', source, LOOK)
    tr = runtime.tracks(f, (runtime.Event(1, 2, read('show next', f), 0),), LOOK.quiet)
    assert 'data-carry' in runtime.draw(f, tr, LOOK, 1.5)


@pytest.mark.parametrize('unit', ['', ' clipPathUnits="userSpaceOnUse"'])
def test_transformed_clips_control_cover_and_backdrop(unit):
    label = '<text x="100" y="200" font-size="48">value42</text>'
    target = label.replace('100', '1100')
    cover = '<rect width="700" height="400" fill="#91d9ac" clip-path="url(#c)"/>'
    clipped_in = f'<defs><clipPath id="c"{unit}><rect x="1000px" width="700px" height="400px" transform="translate(-1000 0)"/></clipPath></defs>'
    assert not continuity.pairs(clipped_in + label + cover, target)
    clipped_out = f'<defs><clipPath id="c"{unit}><rect width="700" height="400" transform="translate(1000 0)"/></clipPath></defs>'
    pair, = continuity.pairs(clipped_out + cover + label, target)
    assert continuity._background(pair[0], '#ffffff') == '#ffffff'


@pytest.mark.parametrize('clip', [
    '<rect width="700" height="400" transform="rotate(20)"/>',
    '<rect width="700" height="400" rx="50"/>',
    '<circle r="400"/>',
])
def test_unresolved_clips_decline_carry(clip):
    label = '<text x="100" y="200" font-size="48">value42</text>'
    for units in ('userSpaceOnUse', 'objectBoundingBox'):
        source = f'<defs><clipPath id="c" clipPathUnits="{units}">{clip}</clipPath></defs><g clip-path="url(#c)">{label}</g>'
        assert not continuity.pairs(source, label.replace('100', '1100'))


@pytest.mark.parametrize('shape', [
    '<path d="M50 180H700"/>', '<line x1="50px" y1="180px" x2="700px" y2="180px"/>',
    '<rect x="50" y="180" width="650" height="400"/>',
    '<polyline points="50,180 700,180 700,400"/>', '<polygon points="50,180 700,180 700,400"/>',
    '<circle cx="350" cy="480" r="300"/>', '<ellipse cx="350" cy="480" rx="350" ry="300"/>',
])
@pytest.mark.parametrize('after', [False, True])
def test_strokes_touching_a_label_decline_carry(shape, after):
    label = '<text x="100" y="200" font-size="48">value42</text>'
    stroke = '<g fill="none" stroke="#ffffff" stroke-width="100px">' + shape + '</g>'
    source = label + stroke if after else stroke + label
    assert not continuity.pairs(source, label.replace('100', '1100'))


@pytest.mark.parametrize('after', [False, True])
@pytest.mark.parametrize('transform', ['', 'translate(50 100) scale(1.5 .8)'])
def test_box_border_around_letters_still_carries(after, transform):
    label = '<text x="100px" y="200px" font-size="48px">value42</text>'
    border = '<rect x="50px" y="100px" width="650px" height="200px" rx="15px" fill="none" stroke="#111111" stroke-width="2px"/>'
    source = '<g transform="' + transform + '">' + (label + border if after else border + label) + '</g>'
    assert continuity.pairs(source, label.replace('100px', '1100px'))


def test_scaled_stroke_and_miter_bounds_decline_carry():
    label = '<text x="100" y="200" font-size="48">value42</text>'
    for shape in ('<line x1="10" y1="26" x2="100" y2="26" transform="scale(5)"/>',
                  '<path d="M50 100L300 130L50 140" stroke-miterlimit="10"/>'):
        source = label + shape.replace('/>', ' fill="none" stroke="#fff" stroke-width="20px"/>')
        assert not continuity.pairs(source, label.replace('100', '1100'))


@pytest.mark.parametrize('after', [False, True])
def test_diagonal_stroke_beside_a_label_still_carries(after):
    label = '<text x="100" y="200" font-size="48">value42</text>'
    line = '<line x1="50" y1="205" x2="700" y2="500" stroke="#fff" stroke-width="5"/>'
    source = label + line if after else line + label
    assert continuity.pairs(source, label.replace('100', '1100'))


@pytest.mark.parametrize('path', ['M50 180Q350 180 700 180', 'M50 180C250 180 500 180 700 180'])
def test_curved_stroke_bounds_cover_ink_without_covering_distant_labels(path):
    label = '<text x="100" y="200" font-size="48">value42</text>'
    target = label.replace('100', '1100')
    curve = f'<path d="{path}" fill="none" stroke="#fff" stroke-width="100"/>'
    assert not continuity.pairs(label + curve, target)
    assert continuity.pairs(label + '<g transform="translate(0 400)">' + curve + '</g>', target)


def test_marker_viewports_cover_their_ink_without_covering_distant_labels():
    label = '<text x="100" y="200" font-size="48">value42</text>'
    target = label.replace('100', '1100')
    marker = '<defs><marker id="tip" viewBox="0 0 10 10" refX="0px" refY="5px" markerWidth="10px" markerHeight="10px" orient="auto"><rect width="10" height="10"/></marker></defs>'
    line = '<path d="M50 180L70 180" fill="none" stroke="#fff" stroke-width="10px" marker-end="url(#tip)"/>'
    assert not continuity.pairs(marker + label + line, target)
    assert continuity.pairs(marker + label + '<g transform="translate(0 400)">' + line + '</g>', target)


@pytest.mark.parametrize('ink,paper', [('#000000', '#ffffff'), ('#ffffff', '#000000')])
def test_translucent_groups_do_not_composite_each_child(ink, paper):
    rect = f'<rect width="700" height="400" fill="{ink}"/>'
    label = '<text x="100" y="200" font-size="48">value42</text>'
    source = '<g opacity="0.5">' + rect * 2 + '</g>' + label
    matched = continuity.pairs(source, label.replace('100', '1100'))
    assert not matched or continuity._background(matched[0][0], paper) == '#808080'
    one, = continuity.pairs('<g opacity="0.5">' + rect + '</g>' + label, label.replace('100', '1100'))
    assert continuity._background(one[0], paper) == '#808080'


@pytest.mark.parametrize('cue,end', [(3.9, 3.92), (3.925, 3.945)])
def test_subframe_seams_render_only_the_ordinary_reveal(monkeypatch, cue, end):
    def single(name, x):
        return figure.parse(name, 'a value', f'<svg viewBox="0 0 1920 1080"><text id="v" x="{x}" y="500" font-size="48">value42</text></svg>', LOOK)
    a, b = single('a', 100), single('b', 1100)
    tl = runtime.Timeline(8, (), (), LOOK, (),
        overlays=(runtime.Overlay('figure', 'a', 0, .45, 3, .45), runtime.Overlay('figure', 'b', cue, .45, end, .45)),
        figures=(('a', a), ('b', b)), tracks_of=(('a', runtime.tracks(a, (), LOOK.quiet)), ('b', runtime.tracks(b, (), LOOK.quiet))))
    indices = range(math.floor(cue * stage.FPS) - 2, math.ceil(end * stage.FPS) + 4)
    actual = [stage.frame(tl, {}, i) for i in indices]
    monkeypatch.setattr(continuity, 'carry', lambda before, after, canvas, *args, **kwargs: canvas)
    ordinary = [stage.frame(tl, {}, i) for i in indices]
    assert actual == ordinary  # before the cue too: no parked or travelling copy
    assert all('data-carry' not in frame for frame in actual)
    assert any(n.get('id') == 'b-v' for frame in actual for n in xml(frame).iter())


@pytest.mark.parametrize('weight,expected', [('normal', '400'), ('bold', '700'), ('500', '500'), (None, '400')])
def test_carry_weights_use_the_figure_font_normalisation(weight, expected):
    attr = '' if weight is None else f' font-weight="{weight}"'
    f = figure.parse('sample', 'a value', SVG.replace('id="value"', 'id="value"' + attr), LOOK)
    tr = runtime.tracks(f, (runtime.Event(1, 2, read('show peer_a', f), 0),), LOOK.quiet)
    runtime.draw(f, tr, LOOK, 1.5)
    source = f'<text x="100" y="200" font-size="48"{attr}>value42</text>'
    target = '<text x="1100" y="600" font-size="48">value42</text>'
    assert continuity.pairs(source, target)[0][0].weight == expected


@pytest.mark.parametrize('matching', [False, True])
def test_zero_room_figure_reveals_and_moves_land_at_the_cue(matching):
    f = figure.parse('sample', 'a value', SVG.replace('>first<', '>port=8080<' if matching else '>first<'), LOOK)
    es = events(read('show peer_a, peer_b'), end=4)
    assert all(e.t0 == e.t1 == 4 for e in es)
    tr = runtime.tracks(f, es, LOOK.quiet)
    assert 'data-carry' not in runtime.draw(f, tr, LOOK, 3.99)
    at = runtime.draw(f, tr, LOOK, 4)
    assert 'data-carry' not in at
    assert runtime.moment(f, tr, 4).shown['peer_a'] == 1
    move = runtime.tracks(f, (runtime.Event(4, 4, read('move box -> wide'), 0),), LOOK.quiet)
    assert runtime.moment(f, move, 4).moves != runtime.moment(f, move, 3.99).moves


@pytest.mark.parametrize('duration', [0., 1e-12, .03])
def test_zero_and_tiny_carry_and_fade_durations_are_finite(duration):
    source = surface_value(100, 200, '#182020', '#91d9ac')
    target = surface_value(1100, 600, '#f4f4f4', '#182020')
    for u in (0., .1, .5, .9, 1.):
        result = continuity.carry(source, target, target, u, '#f4f4f4', duration=duration)
        if duration < 1 / stage.FPS:
            assert result == target
        a, b = continuity.pairs(source, target)[0]
        assert all(math.isfinite(v) for v in continuity._look(a, b, u, duration, '#f4f4f4', '#182020')[2:])


SHAPED_BACKDROPS = [
    '<rect x="50" y="50" width="650" height="300" rx="25"/>',
    '<circle cx="350" cy="200" r="330"/>',
    '<ellipse cx="350" cy="200" rx="330" ry="160"/>',
    '<polygon points="50,50 700,50 700,350 50,350"/>',
    '<polyline points="50,50 700,50 700,350 50,350"/>',
    '<path d="M50 50H700V350H50Z"/>',
]


@pytest.mark.parametrize('shape', SHAPED_BACKDROPS)
def test_every_filled_shape_blocks_a_covered_value(shape):
    source = '<text x="100" y="200" font-size="48">value42</text>'
    target = '<text x="1100" y="600" font-size="48">value42</text>'
    assert continuity.pairs(source, target)
    assert not continuity.pairs(source + shape, target)
    assert continuity.carry(source + shape, target, target, 0, '#fff') == target


@pytest.mark.parametrize('shape', SHAPED_BACKDROPS)
def test_every_filled_shape_supplies_both_endpoint_backdrops(shape):
    surface = shape.replace('/>', ' fill="#91d9ac"/>')
    source = surface + '<text x="100" y="200" font-size="48" fill="#182020">value42</text>'
    target = '<g transform="translate(900 400)">' + source + '</g>'
    for u in (0, 1):
        plate, copy = carried_look(source, target, u)
        assert plate.get('fill') == '#91d9ac'
        assert copy.get('fill') == '#182020'


@pytest.mark.parametrize('surface', [
    '<rect width="700" height="400" fill="url(#gradient)"/>',
    '<ellipse cx="350" cy="200" rx="350" ry="200" fill="url(#pattern)"/>',
    '<image x="0" y="0" width="700" height="400" href="picture.png"/>',
    '<rect width="700" height="400" filter="url(#blur)"/>',
    '<g mask="url(#mask)"><rect width="700" height="400"/></g>',
    '<path d="M0 0C700 0 700 400 0 400Z"/>',
    '<path fill-rule="evenodd" d="M0 0H700V400H0Z M200 100H250V220H200Z"/>',
    '<rect x="200" width="50" height="400"/>',
])
def test_unresolved_or_nonuniform_endpoint_surfaces_fail_closed(surface):
    text = '<text x="100" y="200" font-size="48">value42</text>'
    target = '<text x="1100" y="600" font-size="48">value42</text>'
    assert not continuity.pairs(surface + text, target)
    assert not continuity.pairs(target, surface + text)
    assert not continuity.pairs(text + surface, target)


@pytest.mark.parametrize('u,expected', [(0., .4), (1., .6)])
def test_endpoint_copy_preserves_effective_text_opacity(u, expected):
    source = '<g opacity="0.8"><g opacity="0.5">' + surface_value(100, 200, '#f4f4f4', '#182020') + '</g></g>'
    target = surface_value(1100, 600, '#f4f4f4', '#182020').replace('<text ', '<text fill-opacity="0.6" ')
    _, copy = carried_look(source, target, u)
    assert float(copy.get('opacity', '1')) == pytest.approx(expected)


@pytest.mark.parametrize('end', [3.9, 4.5])
def test_seam_flight_is_compressed_to_the_incoming_views_lifetime(monkeypatch, end):
    def single(name, x):
        return figure.parse(name, 'a value', f'<svg viewBox="0 0 1920 1080"><text id="v" x="{x}" y="500" font-size="48">value42</text></svg>', LOOK)
    a, b = single('a', 100), single('b', 1100)
    tl = runtime.Timeline(8, (), (), LOOK, (),
        overlays=(runtime.Overlay('figure', 'a', 0, .45, 3, .45), runtime.Overlay('figure', 'b', 3.9, .45, end, .45)),
        figures=(('a', a), ('b', b)), tracks_of=(('a', runtime.tracks(a, (), LOOK.quiet)), ('b', runtime.tracks(b, (), LOOK.quiet))))
    observed = []
    original = continuity.carry
    def record(*args, **kwargs):
        observed.append((args[3], kwargs['duration']))
        return original(*args, **kwargs)
    monkeypatch.setattr(continuity, 'carry', record)
    stage.frame(tl, {}, 110 if end == 3.9 else 134)
    assert observed and all(duration == pytest.approx(end - 3.9) for _, duration in observed)
    assert all(math.isfinite(u) for u, _ in observed)


def test_same_value_travels_from_a_visible_source_on_show():
    source = '<text x="100" y="200" font-size="48">value42</text>'
    target = '<text x="1100" y="600" font-size="48">value42</text>'
    result = continuity.carry(source, source + target, source + target, .5, "#ffffff")
    moving = next(n for n in xml(result).iter() if "data-carry" in n.attrib)
    assert float(moving.get("x")) == pytest.approx(600)
    assert 200 < float(moving.get("y")) < 600
    assert moving.text == "value42" and moving.get("opacity") is None
    assert continuity.carry(source + source, target, target, .5, "#ffffff") == target


def test_shared_value_crosses_a_code_to_figure_seam():
    # A query's literal is inside a syntax-coloured span, with a transformed panel.
    old = '<g transform="translate(80 20)"><text x="100" y="500" font-family="Geist Mono" font-size="48">find <tspan fill="#aaa">value42</tspan></text></g>'
    new = '<text x="1000" y="200" font-family="Geist Mono" font-size="48">value42</text>'
    a, b = continuity.pairs(old, new)[0]
    assert a.x > 180 and a.y == 520 and b.x == 1000
    mid = continuity.carry(old, new, new, .5, "#fff")
    assert 'data-carry=""' in mid
    assert 'opacity="0"' in mid


def test_shared_text_is_drawn_once_even_while_its_container_moves():
    old = '<text x="100" y="200" font-size="48">value42</text>'
    after = '<g id="destination" transform="translate(1000 0)"><text x="100" y="200" font-size="48">value42</text></g>'
    current = after.replace('translate(1000 0)', 'translate(500 0)')
    result = continuity.carry(old, after, current, .5, "#fff", copy=False)
    visible = continuity.texts(result)
    assert len(visible) == 1 and visible[0].words == "value42"


def test_same_value_survives_the_ground_between_figures():
    def single(name, x):
        return figure.parse(name, "a shared value", f'<svg viewBox="0 0 1920 1080"><text id="v" x="{x}" y="500" font-size="48">value42</text></svg>', LOOK)
    a, b = single("a", 100), single("b", 1100)
    tl = runtime.Timeline(8, (), (), LOOK, (),
        overlays=(runtime.Overlay("figure", "a", 0, .45, 3, .45),
                  runtime.Overlay("figure", "b", 3.9, .45, math.inf, .45)),
        figures=(("a", a), ("b", b)),
        tracks_of=(("a", runtime.tracks(a, (), LOOK.quiet)), ("b", runtime.tracks(b, (), LOOK.quiet))))
    held = next(n for n in xml(stage.frame(tl, {}, 110)).iter() if 'data-carry' in n.attrib)
    assert float(held.get('x')) == 100  # destination has not begun: source stays parked
    moving = [n for n in xml(stage.frame(tl, {}, 132)).iter() if "data-carry" in n.attrib]
    assert len(moving) == 1 and moving[0].text == "value42"
    assert 100 < float(moving[0].get("x")) < 1100
    assert not any("data-carry" in n.attrib for n in xml(stage.frame(tl, {}, 180)).iter())


def test_shared_value_returns_from_a_figure_to_the_stage():
    from test_stage import DRAWINGS
    f = figure.parse("source", "a value", '<svg viewBox="0 0 1920 1080"><text id="v" x="100" y="500" font-size="48">value42</text></svg>', LOOK)
    drawing = dataclasses.replace(DRAWINGS["tag"], label=("card", 0, 0, 100, 150))
    actor = stage.Actor("tag", "tag", "drawing", (1000, 200, 400, 600), 3.9, 8,
                        poses=((-1, "a", "a"),), values=((4.35, 8, "value42"),))
    tl = runtime.Timeline(8, ((0, 2), (4.35, 7)), (), LOOK, (actor,),
        overlays=(runtime.Overlay("figure", "source", 0, .45, 3, .45),),
        figures=(("source", f),), tracks_of=(("source", runtime.tracks(f, (), LOOK.quiet)),))
    held = next(n for n in xml(stage.frame(tl, {'tag': drawing}, 120)).iter() if 'data-carry' in n.attrib)
    assert float(held.get('x')) == 100
    mid = [n for n in xml(stage.frame(tl, {"tag": drawing}, 145)).iter() if "data-carry" in n.attrib]
    assert len(mid) == 1 and mid[0].text == "value42"
    assert 100 < float(mid[0].get("x")) < 1400


def test_container_grows_in_two_dimensions_without_scaling_its_words():
    f = fig()
    tr = runtime.tracks(f, (runtime.Event(1, 3, read("move box -> wide"), 0),), LOOK.quiet)
    for t, w, h in ((1, 300, 120), (2, 600, 210), (3, 900, 300)):
        mo = runtime.moment(f, tr, t)
        matrices = figure.matrices(f, mo.moves)
        rect = f.parts["box"].children[0]
        assert figure.box_of(f, [rect], matrices)[2:] == pytest.approx((w, h))
        assert figure.scale_of(matrices[f.parts["value"]]) == pytest.approx(1)
        drawn = continuity.texts(runtime.draw(f, tr, LOOK, t))
        assert next(n.size for n in drawn if n.words == "port=8080") == pytest.approx(48, abs=.001)
    settled = figure.view(f, figure.apply(f, figure.initial(f), read("move box -> wide")))[0]
    assert settled[f.parts["value"]] == pytest.approx(matrices[f.parts["value"]])


def test_matching_letters_survive_stage_value_replacement():
    from test_stage import DRAWINGS, LOOK as STAGE_LOOK
    drawing = dataclasses.replace(DRAWINGS["tag"], label=("card", 0, 0, 100, 150))
    actor = stage.Actor("tag", "tag", "drawing", (100, 200, 400, 600), -1, 20,
                        poses=((-1, "a", "a"),),
                        values=((0, 20, "port=8080"), (2, 20, "port=8081")))
    tl = stage.Timeline(10, (), (), STAGE_LOOK, (actor,))
    svg = stage._frame_base(tl, {"tag": drawing}, round(2.15 * stage.FPS))
    matching = [n for n in xml(svg).iter() if "data-match" in n.attrib]
    assert "".join(n.text or "" for n in matching if float(n.get("opacity")) == 1) == "port=808"


def test_replaced_field_keeps_its_letters_and_does_not_resume_typing():
    from film import screens
    from test_screens import plan
    p = plan()
    drawing = screens.drawing(p.screens["desk"])
    actor = stage.Actor("desk", "desk", "drawing", (100, 100, drawing.box[2], drawing.box[3]), -1, 10,
                        fills=((0, "barcode", "31234000567"), (2, "barcode", "31234000568")))
    tl = stage.Timeline(10, (), (), cast.look(p), (actor,))
    mid = xml(stage._frame_base(tl, {"desk": drawing}, 65))
    matching = [n for n in mid.iter() if "data-match" in n.attrib and float(n.get("opacity")) == 1]
    assert "".join(n.text or "" for n in matching) == "3123400056"
    for frame in (71, 74, 80):
        assert "31234000568" in stage._frame_base(tl, {"desk": drawing}, frame)
    assert "31234000567" not in stage._frame_base(tl, {"desk": drawing}, 3)


def test_text_replacement_serialization_does_not_depend_on_an_earlier_carry():
    a = '<svg xmlns="http://www.w3.org/2000/svg"><text x="100" y="200" font-size="48">port=8080</text></svg>'
    b = a.replace('8080', '8081')
    before = continuity.rewrite(a, b, .5)
    continuity.carry(a, a.replace('x="100"', 'x="1000"'), a, .5, '#fff')
    assert continuity.rewrite(a, b, .5) == before


def test_ease_gathers_speed_and_slows_even_when_entering_offstage():
    actor = stage.Actor("tag", "tag", "drawing", (-660, 440, 120, 120), 0, 10,
                        moves=(stage.Move(0, 1, (-600, 500, 120), (1000, 500, 120)),))
    xs = [stage.place(actor, i / 10)[0] + 60 for i in range(11)]
    steps = np.diff(xs)
    assert steps[0] < steps[1] < steps[2] < steps[3] < steps[4]
    assert steps == pytest.approx(steps[::-1])
    assert xs[0] == -600 and xs[-1] == 1000


@pytest.mark.parametrize("source,family,destination,accepted", [
    ("value420", "Geist Mono", "value42", False),
    ("8080", "Geist Mono", "808", False),
    ("There are 120 requests.", "Geist", "120", False),
    ("There are 120 requests.", "Geist Mono", "120", False),
    ("A port=8080 label", "Geist", "port=8080", False),
    ("12.3%", "Geist", "12.3", True),
    ("find value42", "Geist Mono", "value42", True),
    ("42", "Geist", "42", True),
    ("value42 value42", "Geist Mono", "value42", False),
])
def test_identity_requires_a_unique_whole_token_in_code_or_a_value(source, family, destination, accepted):
    before = f'<text x="100" y="200" font-family="{family}" font-size="48">{source}</text>'
    after = f'<text x="1100" y="600" font-family="Geist Mono" font-size="48">{destination}</text>'
    assert bool(continuity.pairs(before, after)) == accepted
    assert continuity.pairs(before, after + after) == []


@pytest.mark.parametrize("wrapper", [
    '<g transform="translate(-2000 0)">{}</g>',
    '<svg x="0" y="540" width="1920" height="540" viewBox="0 500 1920 540">{}</svg>',
    '<defs><clipPath id="c"><rect x="0" y="0" width="50" height="50"/></clipPath></defs><g clip-path="url(#c)">{}</g>',
    '<defs><mask id="m"><rect width="1920" height="1080" fill="black"/></mask></defs><g mask="url(#m)">{}</g>',
    '<g opacity=".29">{}</g>',
    '<g fill-opacity=".29">{}</g>',
    '<g>{}<rect x="90" y="100" width="500" height="200" fill="#ffffff"/></g>',
])
def test_a_source_must_be_visible_in_its_view_and_clip(wrapper):
    source = '<text x="100" y="200" font-size="48">value42</text>'
    after = source.replace('x="100"', 'x="1100"')
    assert continuity.pairs(wrapper.format(source), after) == []
    assert 'data-carry=""' not in continuity.carry(wrapper.format(source), after, after, .5, '#fff')


def test_replacement_glyphs_keep_nested_viewports_opacity_and_clipping():
    before = '''<svg width="1920" height="1080" viewBox="0 0 1920 1080">
      <svg x="0" y="540" width="1920" height="540" viewBox="-180 365 960 270">
        <g opacity=".31" clip-path="url(#clip)" transform="translate(10 5)">
          <text x="120" y="520" font-family="Geist Mono" font-size="48">port=8080</text>
        </g></svg></svg>'''
    after = before.replace('8080', '8081')
    root = xml(continuity.rewrite(before, after, .25))
    glyphs = [(n, v) for n, v in continuity._texts(root, min_opacity=.001, visible=False) if 'data-match' in n.attrib]
    assert ''.join(n.text for n, _ in glyphs) == 'port=8080'
    first = glyphs[0][1]
    assert (first.x, first.y, first.size) == pytest.approx((620, 860, 96), abs=.002)
    parents = {c: p for p in root.iter() for c in p}
    for node, value in glyphs:
        assert 540 <= value.y - value.size < value.y <= 1080
        chain = []
        while node in parents:
            node = parents[node]
            chain.append(node)
        assert any(n.get('opacity') == '.31' for n in chain)
        assert any(n.get('clip-path') == 'url(#clip)' for n in chain)
        assert sum(n.tag.rsplit('}', 1)[-1] == 'svg' for n in chain) == 2


def test_concurrent_replacements_keep_their_own_clocks():
    from test_stage import DRAWINGS
    drawing = dataclasses.replace(DRAWINGS['tag'], label=('card', 0, 0, 100, 150))
    a = stage.Actor('a', 'tag', 'drawing', (100, 200, 400, 600), -1, 10,
                    poses=((-1, 'a', 'a'),), values=((0, 10, 'port=8080'), (2, 10, 'port=8081')))
    b = dataclasses.replace(a, id='b', home=(1100, 200, 400, 600), values=((0, 10, 'port=9090'), (2.2, 10, 'port=9091')))
    for i in (66, 67, 68, 69):
        together = continuity._texts(xml(stage._frame_base(stage.Timeline(10, (), (), LOOK, (a, b)), {'tag': drawing}, i)), .001, visible=False)
        for actor, left, right in ((a, 0, 900), (b, 900, 1920)):
            alone = continuity._texts(xml(stage._frame_base(stage.Timeline(10, (), (), LOOK, (actor,)), {'tag': drawing}, i)), .001, visible=False)
            measure = lambda items: [(n.text, v.x, v.y, n.get('opacity')) for n, v in items if left <= v.x < right and 'data-match' in n.attrib]
            assert measure(together) == measure(alone)


def test_grown_container_starts_next_move_at_its_actual_size():
    f = figure.parse('sample', 'a value', SVG.replace('width="300" height="120"/>', 'width="150" height="60"/>'), LOOK)
    tr = runtime.tracks(f, (runtime.Event(1, 2, read('move box -> wide', f), 0),
                            runtime.Event(3, 4, read('move box -> left', f), 0)), LOOK.quiet)
    bounds = lambda t: figure.box_of(f, [f.parts['box'].children[0]], figure.matrices(f, runtime.moment(f, tr, t).moves))
    assert bounds(3) == pytest.approx(bounds(2.999))
    assert bounds(3) == pytest.approx((700, 400, 900, 300))
    assert bounds(3.001)[2] == pytest.approx(900, abs=.01)
    assert bounds(4)[2:] == pytest.approx((150, 60))


@pytest.mark.parametrize('written', [False, True])
def test_reveal_pacing_uses_the_rendered_identity_matcher(written):
    source = 'port=8080' if written else 'find value42'
    target = 'port=8081' if written else 'value42'
    svg = f'''<svg viewBox="0 0 1920 1080"><text id="source" x="100" y="200" font-size="48" font-family="Geist Mono">{source}</text>
    <text id="target" data-hidden="" x="1300" y="600" font-size="48" font-family="Geist Mono">{target}</text></svg>'''
    f = figure.parse('sample', 'a value', svg, LOOK)
    changes = ((dataclasses.replace(read('write source (port=8081)', f), cue=0),) if written else ()) + (read('show target', f),)
    ch = story.Chapter(1, ('one',), (story.Sentence('It comes here', ('It', 'comes', 'here'), (), changes, 0),), figures=('sample',))
    said = words.Spoken(np.zeros(4 * words.RATE, np.float32), (0., 1., 2.), (.5, 1.5, 2.5))
    es = runtime._events(ch, ((2., 7.),), [said], {'sample': f}, LOOK)
    shown = next(e for e in es if isinstance(e.direction, d.Show))
    assert shown.t1 - shown.t0 == pytest.approx(1.8)
    tr = runtime.tracks(f, es, LOOK.quiet)
    assert 'data-carry=""' in runtime.draw(f, tr, LOOK, 4.9)


def test_a_seam_waits_for_the_destinations_own_show_cue():
    a = figure.parse('a', 'value', '<svg viewBox="0 0 1920 1080"><text id="v" x="100" y="500" font-size="48">value42</text></svg>', LOOK)
    b = figure.parse('b', 'value', a.source.replace('x="100"', 'x="1100"').replace('id="v"', 'id="v" data-hidden=""'), LOOK)
    change = dataclasses.replace(read('show peer_a'), diagram='b', parts=('v',))
    tr = runtime.tracks(b, (runtime.Event(4.1, 4.55, change, 0),), LOOK.quiet)
    tl = runtime.Timeline(8, (), (), LOOK, (), overlays=(runtime.Overlay('figure', 'a', 0, .45, 3, .45),
        runtime.Overlay('figure', 'b', 3.9, .45, math.inf, .45)), figures=(('a', a), ('b', b)),
        tracks_of=(('a', runtime.tracks(a, (), LOOK.quiet)), ('b', tr)))
    for i in (105, 117, 120, 122):
        held = next(n for n in xml(stage.frame(tl, {}, i)).iter() if 'data-carry' in n.attrib)
        assert float(held.get('x')) == 100
    start = next(n for n in xml(stage.frame(tl, {}, 123)).iter() if 'data-carry' in n.attrib)
    assert float(start.get('x')) == pytest.approx(100)
    mid = next(n for n in xml(stage.frame(tl, {}, 140)).iter() if 'data-carry' in n.attrib)
    assert 100 < float(mid.get('x')) < 1100


def test_carry_is_registered_and_has_an_opaque_ground_plate_in_flight():
    source = '<text id="source" x="100" y="200" font-family="Geist Mono" font-size="48" font-weight="500" fill="#fff">value42</text>'
    target = '<text id="dest" x="1100" y="600" font-family="Geist" font-size="54" fill="#fff">value42</text>'
    for u in (0, .01, .5, .99):
        result = xml(continuity.carry(source, source + target, source + target, u, '#fff', paper='#182020'))
        plates = [n for n in result.iter() if 'data-carry-plate' in n.attrib]
        assert len(plates) == 1 and plates[0].get('fill') == '#182020' and plates[0].get('opacity') is None
        moving = next((n for n in result.iter() if 'data-carry' in n.attrib), None)
        if u == 0:
            assert (moving.get('x'), moving.get('y'), moving.get('font-family'), moving.get('font-weight')) == ('100.000', '200.000', 'Geist Mono', '500')
            assert moving.get('fill') == '#fff'
        if u in (0, .01):
            assert next(n for n in result.iter() if n.get('id') == 'source').get('opacity') == '0'
        if u >= .5:
            assert next(n for n in result.iter() if n.get('id') == 'source').get('opacity') is None
        text = moving if moving is not None else next(n for n in result.iter() if n.get('id') == 'dest')
        assert text.get('fill') == '#fff'
        assert float(plates[0].get('x')) < float(text.get('x'))
        assert float(plates[0].get('y')) < float(text.get('y'))
        assert float(plates[0].get('width')) >= 7 * float(text.get('font-size')) * .5
    assert continuity.carry(source, source + target, source + target, 1.1, '#fff', paper='#182020') == source + target


def carried_look(source, target, u, duration=1.8):
    result = xml(continuity.carry(source, target, target, u, '#f4f4f4', paper='#182020', duration=duration, copy=False))
    plate = next(n for n in result.iter() if 'data-carry-plate' in n.attrib)
    text = next(n for n in result.iter() if 'data-carry' in n.attrib)
    return plate, text


def surface_value(x, y, ink, plate, *, size=48, weight=500, family='Geist Mono'):
    return (f'<g fill="{ink}" font-family="{family}" font-weight="{weight}">'
            f'<rect x="{x-20}" y="{y-70}" width="500" height="100" fill="{plate}"/>'
            f'<text x="{x}" y="{y}" font-size="{size}">value42</text></g>')


@pytest.mark.parametrize('ink,plate', [('#182020', '#91d9ac'), ('#d4e5e5', '#394343'), ('#f4f4f4', '#182020')])
def test_departure_copy_matches_the_previous_drawn_source(ink, plate):
    source = surface_value(100, 200, ink, plate)
    target = surface_value(1100, 600, '#f4f4f4', '#182020', size=54, weight=400, family='Geist')
    previous = continuity.texts(source)[0]
    backing, copy = carried_look(source, target, 0)
    assert (float(copy.get('x')), float(copy.get('y')), float(copy.get('font-size'))) == (previous.x, previous.y, previous.size)
    assert (copy.get('fill'), copy.get('font-weight'), copy.get('font-family')) == (previous.colour, previous.weight, previous.family)
    assert float(copy.get('opacity', '1')) == 1
    assert backing.get('fill') == plate


@pytest.mark.parametrize('cue', [.001, .017, .031])
@pytest.mark.parametrize('duration', [.45, 1.8])
def test_first_encoded_copy_matches_source_for_between_frame_cues(cue, duration):
    source = surface_value(100, 200, '#182020', '#91d9ac')
    target = surface_value(1100, 600, '#f4f4f4', '#182020', size=54)
    first_time = math.ceil(cue * stage.FPS) / stage.FPS
    plate, copy = carried_look(source, target, (first_time - cue) / duration, duration)
    assert (float(copy.get('x')), float(copy.get('y')), float(copy.get('font-size'))) == (100, 200, 48)
    assert (copy.get('fill'), plate.get('fill'), float(copy.get('opacity', '1'))) == ('#182020', '#91d9ac', 1)
    _, following = carried_look(source, target, (first_time + 1 / stage.FPS - cue) / duration, duration)
    assert float(following.get('x')) > 100


@pytest.mark.parametrize('alpha', ['fill-opacity="0.1"', 'opacity="0.1"'])
def test_departure_uses_the_composited_line_highlight_and_token_ink(alpha):
    source = ('<rect width="1920" height="1080" fill="#182020"/>'
              f'<g transform="translate(30 20)"><rect x="80" y="130" width="800" height="100" fill="#ffffff" {alpha}/>'
              '<text x="100" y="200" font-size="48" font-family="Geist Mono" fill="#f4f4f4">find '
              '<tspan fill="#aadfba">value42</tspan></text></g>')
    target = surface_value(1100, 600, '#f4f4f4', '#182020')
    backing, copy = carried_look(source, target, 0)
    assert backing.get('fill') == '#2f3636'
    assert copy.get('fill') == '#aadfba'
    assert float(copy.get('x')) == pytest.approx(130 + continuity.screens.advance('find ', 48, 'Geist Mono', 400), abs=.001)
    assert float(copy.get('y')) == 220


@pytest.mark.parametrize('ink,plate', [('#182020', '#91d9ac'), ('#d4e5e5', '#394343'), ('#f4f4f4', '#182020')])
def test_last_flight_frame_matches_the_destination_handover(ink, plate):
    source = surface_value(100, 200, '#f4f4f4', '#182020')
    target = surface_value(1100, 600, ink, plate, size=54, weight=400, family='Geist')
    # The first frame at/after the cue draws the settled copy. The next hands over.
    backing, copy = carried_look(source, target, 1)
    handed = continuity.carry(source, target, target, 1 + 1 / 54, '#f4f4f4', paper='#182020')
    destination = continuity.texts(handed)[0]
    assert handed == target  # no permanent plate or recolouring after the flight
    assert (float(copy.get('x')), float(copy.get('y')), float(copy.get('font-size'))) == (destination.x, destination.y, destination.size)
    assert (copy.get('fill'), copy.get('font-family'), copy.get('font-weight')) == (destination.colour, destination.family, destination.weight)
    assert float(copy.get('opacity', '1')) == pytest.approx(1)
    assert backing.get('fill') == plate


def test_endpoint_handover_is_pixel_identical():
    import subprocess
    from film.pictures import frames
    source = surface_value(100, 200, '#182020', '#91d9ac')
    target = surface_value(1100, 600, '#182020', '#91d9ac', size=54, weight=400, family='Geist')
    before = '<rect width="1920" height="1080" fill="#182020"/>' + source
    after = '<rect width="1920" height="1080" fill="#182020"/>' + target
    def pixels(body):
        doc = ('<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080">' + body + '</svg>').encode()
        return subprocess.run(['film-raster', str(frames.FONTS), '--rgba'],
                              input=len(doc).to_bytes(4, 'little') + doc, capture_output=True, check=True).stdout
    for u, canvas in ((0, before), (1, after)):
        copied = continuity.carry(before, after, canvas, u, '#f4f4f4', paper='#182020', copy=False)
        assert pixels(copied) == pixels(canvas)


@pytest.mark.parametrize('source_ink,source_plate,dest_ink,dest_plate', [
    ('#d4e5e5', '#394343', '#aadfba', '#2f3636'),
    ('#182020', '#91d9ac', '#182020', '#91d9ac'),
    ('#f4f4f4', '#182020', '#f4f4f4', '#182020'),
])
def test_carry_contrast_on_every_frame_and_steady_middle(source_ink, source_plate, dest_ink, dest_plate):
    source = surface_value(100, 200, source_ink, source_plate)
    target = surface_value(1100, 600, dest_ink, dest_plate)
    for i in range(54):
        u = i / 54
        backing, copy = carried_look(source, target, u)
        alpha = float(copy.get('opacity', '1'))
        if alpha == 1:
            assert continuity.contrast(copy.get('fill'), backing.get('fill')) >= 3
        if .2 <= stage.ease(u) <= .8 or (source_ink == dest_ink == '#f4f4f4' and source_plate == dest_plate == '#182020'):
            assert (backing.get('fill'), copy.get('fill'), alpha) == ('#182020', '#f4f4f4', 1)


def test_same_polarity_colour_morph_keeps_contrast_between_readable_endpoints():
    # Both endpoints exceed 3:1, but a naive RGB interpolation falls to 2.4:1.
    source = surface_value(100, 200, '#098680', '#1f1f2b')
    target = surface_value(1100, 600, '#f91f6b', '#333812')
    for i in range(54):
        svg = xml(continuity.carry(source, target, target, i / 54, '#f91f6b', paper='#333812', copy=False))
        plate = next(n for n in svg.iter() if 'data-carry-plate' in n.attrib)
        text = next(n for n in svg.iter() if 'data-carry' in n.attrib)
        assert float(text.get('opacity', '1')) == 1
        assert continuity.contrast(text.get('fill'), plate.get('fill')) >= 3


@pytest.mark.parametrize('duration', [.03, .45, 1.8, 4.])
def test_opposite_polarity_fades_through_within_150ms_and_endpoint_fifths(duration):
    source = surface_value(100, 200, '#182020', '#91d9ac')
    target = surface_value(1100, 600, '#182020', '#91d9ac')
    windows = [[], []]
    lowest = [1., 1.]
    for i in range(1001):
        u = i / 1000
        # Inspect the same look used by the drawn copy at subframe resolution.
        a, b = continuity.pairs(source, target)[0]
        plate, ink, alpha = continuity._look(a, b, u, duration, '#f4f4f4', '#182020')
        if alpha < 1:
            side = int(u > .5)
            windows[side].append(u * duration)
            lowest[side] = min(lowest[side], alpha)
            assert stage.ease(u) < .2 or stage.ease(u) > .8
        else:
            assert continuity.contrast(ink, plate) >= 3
    for window, low in zip(windows, lowest):
        assert window and max(window) - min(window) <= .15
        assert low < .08  # fades out before the other polarity fades in


@pytest.mark.parametrize('phase', [0., .003, .017, .031])
def test_encoded_fade_window_including_frame_exposure_is_at_most_150ms(phase):
    source = surface_value(100, 200, '#182020', '#91d9ac')
    target = surface_value(1100, 600, '#182020', '#91d9ac')
    a, b = continuity.pairs(source, target)[0]
    fading = [0, 0]
    for i in range(55):
        u = (i / 30 + phase) / 1.8
        _, _, alpha = continuity._look(a, b, u, 1.8, '#f4f4f4', '#182020')
        if alpha < 1:
            fading[int(u > .5)] += 1
    assert all(0 < count / 30 <= .15 for count in fading)


def test_stagger_follows_positions_after_prior_moves():
    f = fig()
    changes = (dataclasses.replace(read('move peer_c -> left'), cue=0), read('show peer_a, peer_b, peer_c'))
    ch = story.Chapter(1, ('one',), (story.Sentence('It comes here', ('It', 'comes', 'here'), (), changes, 0),), figures=('sample',))
    said = words.Spoken(np.zeros(4 * words.RATE, np.float32), (0., 1., 2.), (.5, 1.5, 2.5))
    es = runtime._events(ch, ((2., 7.),), [said], {'sample': f}, LOOK)
    assert [str(e.direction.parts[0]) for e in es if isinstance(e.direction, d.Show)] == ['peer_c', 'peer_a', 'peer_b']


def test_peers_stagger_in_reading_order_without_early_reveals():
    es = events(read("show peer_c, peer_a, peer_b"))
    assert [str(e.direction.parts[0]) for e in es] == ["peer_a", "peer_b", "peer_c"]
    assert [e.t0 for e in es] == pytest.approx([4, 4.42, 4.84])
    tr = runtime.tracks(fig(), es, LOOK.quiet)
    assert runtime.moment(fig(), tr, 3.99).shown["peer_a"] == 0
    mo = runtime.moment(fig(), tr, 4.3)
    assert mo.shown["peer_a"] > 0 and mo.shown["peer_b"] == mo.shown["peer_c"] == 0
    assert max(e.t1 for e in events(read("show peer_c, peer_a, peer_b"), end=4.8)) <= 4.8


def test_rows_travel_together_to_authored_places_and_land_on_the_word():
    f = fig()
    change = read("move box -> wide, other -> left")
    es = events(change)
    assert len(es) == 2 and all(e.t1 == 4 for e in es)
    tr = runtime.tracks(f, es, LOOK.quiet)
    for e in es:
        part = e.direction.part
        t = (e.t0 + e.t1) / 2
        before = figure.box_of(f, [f.parts[part]], f.matrix)
        mid = figure.box_of(f, list(f.parts[part].walk()), figure.matrices(f, runtime.moment(f, tr, t).moves))
        end = figure.box_of(f, list(f.parts[part].walk()), figure.matrices(f, runtime.moment(f, tr, 4).moves))
        assert mid != before and mid != end
    assert figure.apply(f, figure.initial(f), change).at == {"box": "wide", "other": "left"}
    assert ", other -> left" in d.written(change)


def test_arrows_draw_from_source_toward_target():
    f = fig()
    tr = runtime.tracks(f, (runtime.Event(1, 2, read("draw arrow"), 0),), LOOK.quiet)
    offsets = []
    for t in (1.1, 1.5, 1.9):
        path = next(n for n in xml(runtime.draw(f, tr, LOOK, t)).iter() if n.get("id") == "sample-arrow")
        assert path.get("d") == "M 400 150 L 1400 150"
        offsets.append(float(path.get("stroke-dashoffset")))
    assert offsets[0] > offsets[1] > offsets[2] > 0


def test_settling_has_no_spring_or_overshoot():
    xs = [runtime._arc((0, 0, 1), (120, 0, 1), stage.ease(i / 200))[0] for i in range(-10, 211)]
    assert min(xs) == 0 and max(xs) == 120
    assert all(a <= b for a, b in zip(xs, xs[1:]))
    assert stage.ease(.25) == pytest.approx(.103515625)


def test_duration_follows_distance_and_compresses_to_a_cue_without_early_presence():
    assert stage.travel_time(120) == pytest.approx(.45)
    assert stage.travel_time(1000) == pytest.approx(1.8)
    distances = [0, 60, 120, 200, 500, 1000, 2000]
    durations = [stage.travel_time(x) for x in distances]
    assert durations == sorted(durations) and durations[:3] == [.45] * 3 and durations[-1] == 1.8
    assert stage.travel_start(3, 2.8, 1000) == 2.8
    assert stage.travel_start(3, 3, 1000) == 3
    es = events(read("move box -> wide"))
    assert es[0].t1 == 4
    assert es[0].t1 - es[0].t0 == pytest.approx(stage.travel_time(math.hypot(1150 - 250, 550 - 260)))


def test_zero_room_move_lands_without_dividing_by_zero():
    actor = stage.Actor("tag", "tag", "drawing", (100, 200, 120, 120), 3, 10,
                        moves=(stage.Move(3, 3, (160, 260, 120), (1160, 260, 120)),))
    assert stage.place(actor, 2.99) == (100, 200, 120, 120)
    assert stage.place(actor, 3) == (1100, 200, 120, 120)
    assert stage.presence(actor, 2.99) == stage.presence(actor, 3) == 0


def test_a_still_does_not_borrow_a_long_move_toward_a_later_cue():
    actor = stage.Actor("tag", "tag", "drawing", (100, 200, 120, 120), 0, 10,
                        moves=(stage.Move(2.4, 4, (160, 260, 120), (1160, 260, 120)),))
    tl = stage.Timeline(10, ((1, 3), (3.55, 5)), (), LOOK, (actor,))
    stopped = stage._stopped(tl, 3.2, 3, 90)
    assert stopped.tracks[0].moves == ()
    assert stage.place(stopped.tracks[0], 3) == stage.place(stopped.tracks[0], 9)


def test_shared_reveal_never_borrows_a_later_reveals_text():
    svg = SVG.replace('>first<', '>port=8080<').replace('>second<', '>other<')
    f = figure.parse("sample", "a value", svg, LOOK)
    es = (runtime.Event(1, 2.8, read("show peer_a", f), 0),
          runtime.Event(2, 2.45, read("show peer_b", f), 0))
    tr = runtime.tracks(f, es, LOOK.quiet)
    for t in (1, 1.4, 1.9):
        carried = [n.text for n in xml(runtime.draw(f, tr, LOOK, t)).iter() if "data-carry" in n.attrib]
        assert carried == ["port=8080"]
    assert 'data-carry' not in runtime.draw(f, tr, LOOK, .99)


def test_shared_value_can_start_from_text_that_a_later_sentence_writes():
    f = figure.parse("sample", "a value", SVG.replace('>first<', '>port=8080<'), LOOK)
    tr = runtime.tracks(f, (runtime.Event(1, 2.8, read("show peer_a", f), 0),
                            runtime.Event(5, 5.9, read("write value (port=8081)", f), 1)), LOOK.quiet)
    moving = [n for n in xml(runtime.draw(f, tr, LOOK, 1.8)).iter() if "data-carry" in n.attrib]
    assert len(moving) == 1 and moving[0].text == "port=8080"


def test_overlapping_reveals_each_carry_only_their_own_destination():
    svg = SVG.replace('>first<', '>port=8080<').replace('>second<', '>other42<').replace('>other<', '>other42<')
    f = figure.parse("sample", "two values", svg, LOOK)
    tr = runtime.tracks(f, (runtime.Event(1, 2.8, read("show peer_a", f), 0),
                            runtime.Event(1.4, 2.4, read("show peer_b", f), 0)), LOOK.quiet)
    moving = [n.text for n in xml(runtime.draw(f, tr, LOOK, 1.8)).iter() if "data-carry" in n.attrib]
    assert sorted(moving) == ["other42", "port=8080"]


def test_category_labels_are_not_inferred_to_be_shared_values():
    old = '<text x="100" y="200" font-size="48">container</text>'
    new = old.replace('x="100"', 'x="1000"')
    assert continuity.pairs(old, new) == []


def test_multi_move_survives_cache_keys_reporting_and_target_accounting():
    from film import make, score, sync
    change = read("move box -> wide, other -> left")
    changed = read("move box -> wide, other -> home")
    assert make._direction_key(change) != make._direction_key(changed)
    assert "other -> left" in make.shown(change)
    assert {("sample", "other"), ("sample", "left")} <= sync._targeted_parts((change,))
    assert {"sample.other", "sample.left"} <= set(score._shown_things(change))
    assert not score._only(change, {"box", "wide"})


def test_container_can_grow_only_vertically_and_return_without_a_type_jump():
    f = figure.parse("sample", "a value", SVG.replace('width="900" height="300"', 'width="300" height="300"'), LOOK)
    tr = runtime.tracks(f, (runtime.Event(1, 2, read("move box -> wide", f), 0),
                            runtime.Event(3, 4, read("move box -> home", f), 0)), LOOK.quiet)
    for t in (1, 1.5, 2, 3, 3.5, 3.99, 4):
        text = next(n for n in continuity.texts(runtime.draw(f, tr, LOOK, t)) if n.words == "port=8080")
        assert text.size == pytest.approx(48, abs=.001)
