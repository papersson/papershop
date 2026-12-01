"""The camera on screens, as properties over every scene the breakers wrote (tests/screen_scenes.py): a view is
never held while members move under it, a split ends with its sentence, every field a sentence points at is lit in
view for half a second, a close view shows the sentence's own window, the camera moves at most once a sentence,
and a chapter ends on the whole stage."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from film import cast, screens, story, words
from film.pictures import stage
from screen_scenes import PLANS, SCENES
from test_screens import _inside, _seen

FPS, HOME = stage.FPS, (stage.WIDTH / 2, stage.HEIGHT / 2, 1.0)
CAST = Path(__file__).parent / "fixtures" / "hash" / "cast"  # the card the scenes borrow


def _speak(s):
    """The breakers' voice: a word takes longer the longer it is."""
    t, a, b = 0.0, [], []
    for w in s.words:
        a.append(t)
        t += 0.1 + 0.05 * len(w)
        b.append(t)
        t += 0.04
    return words.Spoken(np.zeros(int(b[-1] * words.RATE), np.float32), tuple(a), tuple(b))


_STAGED = {}


def _staged(name):
    if name not in _STAGED:
        plan_name, text = SCENES[name]
        p = story.parse_plan(PLANS[plan_name], 1)
        beats, ss = [], []

        def fail(why):
            raise story.Refusal(0, why)
        for line in text.strip().splitlines():
            tag, body = line[0], line[2:]
            if tag == "B":
                beats.append(body)
            elif tag == "S":
                ss.append((body, story.split_words(body), [], len(beats) - 1))
            else:
                ss[-1][2].append(story._change(body, p, ss[-1][1], fail))
        ch = story.Chapter(1, tuple(beats), tuple(story.Sentence(t, w, (), tuple(c), b) for t, w, c, b in ss))
        drawings = {i: screens.drawing(s) for i, s in p.screens.items()}
        for m in p.cast:
            if m not in drawings:
                drawings[m] = cast.parse_drawing((CAST / f"{m}.txt").read_text(), p.cast[m])
        _STAGED[name] = ch, stage.stage(ch, p, drawings, [_speak(s) for s in ch.sentences], cast.look(p)), drawings
    return _STAGED[name]


def _views(tl, t):
    """The views at t, each (the stage it shows, its zoom)."""
    aim = stage.camera(tl, t)
    vs = aim if len(aim) == 2 else (aim,)
    tall = stage.HEIGHT / len(vs)
    return [((cx - stage.WIDTH / (2 * z), cy - tall / (2 * z), stage.WIDTH / z, tall / z), z) for cx, cy, z in vs]


def _pointing(ch, drawings, k):
    """The (window, field, word) a sentence points at on screens, if it points at nothing else."""
    cs = ch.sentences[k].changes
    if not cs or any(c.verb != "point" or drawings[c.who.split(":")[0]].screen is None for c in cs):
        return []
    return [(c.who, c.what, c.word) for c in cs]


NAMES = sorted(SCENES)


@pytest.mark.parametrize("name", NAMES)
def test_no_view_is_held_while_members_move_under_it(name):
    _, tl, _ = _staged(name)
    keys = list(tl.camera)
    for j, (t0, aim) in enumerate(keys):
        t1 = keys[j + 1][0] if j + 1 < len(keys) else tl.seconds
        held = t0 if len(aim) == 2 else t0 + stage.CAMERA  # a split is cut to; a close shot has arrived
        if aim == HOME or held >= t1:
            continue
        moving = {a.id for a in tl.tracks for m in a.moves if m.t0 < t1 - 1e-6 and m.t1 > held + 1e-6}
        assert not moving, (round(held, 2), round(t1, 2), aim, moving)


@pytest.mark.parametrize("name", NAMES)
def test_a_split_ends_with_its_sentence_and_the_chapter_on_the_whole_stage(name):
    _, tl, _ = _staged(name)
    keys = list(tl.camera)
    for j, (t0, aim) in enumerate(keys):
        if len(aim) == 2:
            s1 = next(s1 for s0, s1 in tl.sentences if s1 >= t0)
            assert j + 1 < len(keys) and keys[j + 1][0] <= s1 + 0.1, (t0, s1)
    assert stage.camera(tl, (round(tl.seconds * FPS) - 1) / FPS) == pytest.approx(HOME)


@pytest.mark.parametrize("name", NAMES)
def test_every_field_a_sentence_points_at_is_lit_in_view_for_half_a_second(name):
    ch, tl, drawings = _staged(name)
    accent = tl.look.colours["accent"]
    for k, (s0, s1) in enumerate(tl.sentences):
        for who, part, word in _pointing(ch, drawings, k):
            onset = s0 + _speak(ch.sentences[k]).starts[word] if word is not None else s0
            if onset > s1 - stage.READ - stage.FADE:
                continue  # said too late for the ring itself to be at full strength that long
            a = next(a for a in tl.tracks if a.id == who)
            d = drawings[a.member]
            x, y, w, h = stage._extent(d, part)
            lit = 0
            for i in range(round(onset * FPS), round((s1 + stage.GAP) * FPS), 2):
                t, box = i / FPS, stage.place(a, i / FPS)
                q, r = box[2] / d.box[2], stage.SCREEN_RING
                ring = (box[0] + x * q - r, box[1] + y * q - r, w * q + 2 * r, h * q + 2 * r)
                rings, _ = _seen(stage.frame(tl, drawings, i), accent)
                for (vx, vy, vw, vh), z in _views(tl, t):
                    sw = z * r / 2  # the ring's line, half of it outside the rectangle
                    want = ((ring[0] - vx) * z - sw, (ring[1] - vy) * z - sw, ring[2] * z + 2 * sw)
                    lit += any(op >= 0.9 and _inside(b, v) and abs(b[0] - v[0] - want[0]) < 3
                               and abs(b[1] - v[1] - want[1]) < 3 and abs(b[2] - want[2]) < 3 for b, op, v in rings)
            assert lit * 2 / FPS >= stage.READ, (ch.sentences[k].text, part, lit * 2 / FPS)


@pytest.mark.parametrize("name", NAMES)
def test_a_close_view_shows_the_sentences_own_window_or_the_whole_stage(name):
    ch, tl, drawings = _staged(name)
    for k, (s0, s1) in enumerate(tl.sentences):
        windows = {who for who, _, _ in _pointing(ch, drawings, k)}
        if not windows:
            continue
        for i in range(round(s0 * FPS), round(s1 * FPS), 3):
            t = i / FPS
            if any(t - stage.CAMERA < when <= t for when, _ in tl.camera):
                continue  # on its way
            for (vx, vy, vw, vh), z in _views(tl, t):
                cx, cy = vx + vw / 2, vy + vh / 2
                assert z == pytest.approx(1.0) or any(
                    b[0] <= cx <= b[0] + b[2] and b[1] <= cy <= b[1] + b[3] for a in tl.tracks if a.id in windows
                    for b in [stage.place(a, t)]), (ch.sentences[k].text, round(t, 2))


@pytest.mark.parametrize("name", NAMES)
def test_the_camera_moves_at_most_once_a_sentence(name):
    ch, tl, drawings = _staged(name)
    for k, (s0, s1) in enumerate(tl.sentences):
        start = tl.sentences[k - 1][1] if k else 0.0
        moves = {round(t, 3) for t, aim in tl.camera if start < t <= s1 and len(aim) == 3}
        two = len({who for who, _, _ in _pointing(ch, drawings, k)}) == 1 and len(_pointing(ch, drawings, k)) == 2
        assert len(moves) <= 1 + two, (ch.sentences[k].text, sorted(moves))


def test_the_legibility_checks_read_a_split_frame():
    import test_legible as L
    ch, tl, drawings = _staged("pairs.base")
    t = next(t for t, aim in tl.camera if len(aim) == 2) + 0.5
    texts, _ = L.read(stage.frame(tl, drawings, round(t * FPS)))
    desk = next(a for a in tl.tracks if a.id == "desk")
    label = next(x for x in texts if x[0] == "Item barcode")  # the desk is above: its label in the top half, large
    assert label[2] + label[4] <= stage.HEIGHT / 2 and label[5] >= stage.SCREEN_TYPE
    seen = L.view(tl, t, L.part_box(drawings["desk"], "barcode", stage.place(desk, t)))
    assert abs(seen[1] - label[2]) < 30 and seen[1] + seen[3] <= stage.HEIGHT / 2
