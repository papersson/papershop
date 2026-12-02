"""The manifest's `screens` (verifier/INTERFACE.md; verifier/DISCLOSED.md, change 5): for every stretch in which a
window stands still on the frame, whole, its seconds, its outline's box after the camera and its labels as
typeset, so the test lets those labels be read before their sentences. On the loan fixture (two windows), with
the voice replaced by a steady synthetic one; the test's own reader, `verifier/model.py`, must accept what is written."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from film import folder, make, screens, story
from film.lint import view
from film.pictures import stage
from test_make import run
from test_polish import copy, quick, voice  # noqa: F401  (fixtures: the voice and the pixels replaced)
from test_screens import plan

FPS = stage.FPS
MODEL = Path(__file__).parents[1] / "verifier" / "model.py"


def model():
    spec = importlib.util.spec_from_file_location("verifier_model", MODEL)
    m = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_a_windows_labels_are_its_names_as_drawn_never_its_values():
    p = plan()
    assert screens.labels(p.screens["desk"]) == (
        "Library / Loans", "File", "Edit", "Patrons", "Items", "Help", "Loan", "Return", "Renew", "Patron",
        "Item barcode", "Due date", "Notes", "Holds", "Title")
    assert screens.labels(p.screens["catalogue"]) == (
        "Catalogue", "Details", "History", "Search", "Items", "Patrons", "Edit", "Check in", "Status")
    # values, the heading, the address and the message's lines are not labels
    for said in ("2207", "Central Library", "New loan", "Available", "Second edition", "Cataloguer"):
        assert said not in screens.labels(p.screens["desk"]) + screens.labels(p.screens["catalogue"])


def test_a_label_the_test_would_not_take_is_left_out():
    text = story.plan_text(plan()).replace(" field due | Due date | readonly",
                                           " field due | The date by which the book is due back | readonly")
    labels = screens.labels(story.parse_plan(text, 1).screens["desk"])
    assert "Due date" not in labels and all(len(t) <= 40 and len(t.split()) <= 4 for t in labels)


@pytest.fixture
def loan(tmp_path, voice, quick, capsys):
    film = copy(tmp_path, "loan")
    run(make.render(film), capsys)
    return film


def test_the_test_reads_every_window_stretch_a_film_declares(loan):
    data = json.loads((loan / "film.json").read_text())
    film = model().load_film(loan / "film.mp4", loan / "film.json", {"request": "a loan", "minutes": 1})
    assert len(film.screens) == len(data["screens"]) >= 4
    assert {sc.labels for sc in film.screens} == {screens.labels(plan().screens[w]) for w in ("desk", "catalogue")}


def test_a_window_is_declared_only_while_it_stands_still_and_whole_where_it_is_drawn(loan):
    declared = json.loads((loan / "film.json").read_text())["screens"]
    (ch, tl, drawings), = make.staged(loan)
    windows = [a for a in tl.tracks if a.id in ("desk", "catalogue")]
    for s in declared:
        for i in range(round(s["start"] * FPS), round(s["end"] * FPS)):
            t = i / FPS  # on every frame of it, a window is drawn within 2 px of the declared box, camera and all
            here =[view(tl, t, stage.place(a, t)) for a in windows if not any(m.t0 <= t < m.t1 for m in a.moves)]
            box = min(here, key=lambda b: max(abs(p - q) for p, q in zip(b, s["box"])))
            assert max(abs(p - q) for p, q in zip(box, s["box"])) <= 2.0, (t, box, s["box"])
            x, y, w, h = s["box"]
            assert x >= 8 and y >= 8 and x + w <= 1912 and y + h <= 1072


def test_no_window_is_declared_while_the_camera_is_inside_it(loan):
    declared = json.loads((loan / "film.json").read_text())["screens"]
    (ch, tl, drawings), = make.staged(loan)
    inside, whole = 0, lambda b: 0 <= b[0] and b[0] + b[2] <= 1920 and 0 <= b[1] and b[1] + b[3] <= 1080
    for i in range(round(tl.seconds * FPS)):
        t = i / FPS
        aim = stage.camera(tl, t)
        boxes = {a.id: view(tl, t, stage.place(a, t)) for a in tl.tracks if a.id in ("desk", "catalogue") and stage.presence(a, t) > 0}
        cut = [w for w, b in boxes.items() if stage._overlaps(b, (0, 0, 1920, 1080)) and not whole(b)]
        if len(aim) == 3 and aim[2] > 1.001 and cut:
            inside += 1  # whatever is declared now is the other window, drawn whole
            for s in (s for s in declared if s["start"] <= t < s["end"]):
                assert any(whole(b) and max(abs(p - q) for p, q in zip(b, s["box"])) <= 2.0 for w, b in boxes.items() if w not in cut)
    assert inside > 0  # the fixture has close shots inside its windows: the case the test does not excuse


def test_a_film_without_a_window_writes_no_screens(tmp_path, voice, quick, capsys):
    film = copy(tmp_path, "closure")  # a code block and drawings, whatever they look like, are never declared
    run(make.render(film), capsys)
    assert list(json.loads((film / "film.json").read_text())) == ["chapters", "sentences", "sounds", "helpers"]


def test_the_windows_declared_together_stay_inside_what_the_test_accepts():
    box = lambda x, y, w, h: {"start": 0.0, "end": 2.0, "box": [x, y, w, h], "labels": ["Name"]}
    kept = folder.windows([box(10, 10, 900, 500), box(500, 300, 900, 500), box(1000, 10, 900, 500),
                           {**box(10, 600, 900, 400), "labels": []}])
    assert [s["box"][0] for s in kept] == [10, 1000]  # the one overlapping the first, and the one with no label, are not
    many = [{**box(10 + 300 * k, 10, 290, 200), "labels": [f"L{j}" for j in range(30)]} for k in range(4)]
    assert len(folder.windows(many)) == 2  # 80 labels at most on screen at once
    wide = [box(10, 10, 1900, 700), box(10, 720, 1900, 350)]
    assert len(folder.windows(wide)) == 1  # 75 % of the frame at most
