"""The camera on screens, as properties over every scene the breakers wrote (tests/screen_scenes.py): a view is
never held while members move under it, a split ends with its sentence, every field a sentence points at is lit in
view for half a second, a close view shows the sentence's own window, the camera moves at most once a sentence,
and a chapter ends on the whole stage. Three of these are film/lint.py's rules in their older, more lenient form; the
lint the polisher runs reports what they excuse (tests/test_lint.py)."""
from __future__ import annotations

from pathlib import Path
from typing import assert_never

import numpy as np
import pytest

from film import cast, lint, screens, story, words
from film.direction import (
    Dim,
    Draw,
    Exit,
    Hide,
    Hold,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    Pose,
    Show,
    Tint,
    Type,
    Write,
)
from film.pictures import stage
from screen_scenes import PLANS, SCENES, WRONG

FPS, HOME = stage.FPS, lint.HOME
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
        plan_name, text = SCENES[name] if name in SCENES else WRONG[name][:2]
        p = story.parse_plan(PLANS[plan_name], 1)
        beats, ss = [], []

        def fail(id_, why):
            raise story.Refusal(0, why, id_)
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


_views = lint.views


def _pointing(ch: story.Chapter, drawings: dict[str, cast.Drawing], k: int) -> list[tuple[str, str, int | None]]:
    """The (window, field, word) a sentence points at on screens, if it points at nothing else."""
    cs = ch.sentences[k].changes
    if not cs:
        return []
    out: list[tuple[str, str, int | None]] = []
    for c in cs:
        match c:
            case Light(who=who, part=part, cue=cue):
                if drawings[who.member].screen is None:
                    return []
                out.append((str(who), part, cue))
            case (
                Pose() | Move() | Link() | Exit() | Type() | Mark() | Hold()
                | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write()
            ):
                return []
            case _ as never:
                assert_never(never)
    return out


NAMES = sorted(SCENES)


def _seen(name):
    """The scene as the lint reads it: the rules below are film/lint.py's, which `bin/film lint` runs on a film."""
    plan_name = (SCENES[name] if name in SCENES else WRONG[name])[0]
    ch, tl, drawings = _staged(name)
    return lint.Seen(story.parse_plan(PLANS[plan_name], 1), ch, tl, drawings)


@pytest.mark.parametrize("name", NAMES)
def test_no_view_is_held_while_members_move_under_it(name):
    assert lint.held(_seen(name), every=False) == []  # the lint also reports a glide set off under a close shot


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
    # as this test always read it: a sentence that points only at fields of windows, and a word said too late for the
    # ring itself to be at full strength that long excused; the lint reports both (unread's defaults)
    assert lint.unread(_seen(name), excuse_late=True, screens_only=True) == []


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
    assert lint.restless(_seen(name), every=False) == []  # the lint also reports a swerve, and out and straight back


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
