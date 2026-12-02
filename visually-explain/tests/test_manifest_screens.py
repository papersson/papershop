"""The manifest's `screens` (verifier/INTERFACE.md; verifier/DISCLOSED.md, change 5; and the close-shot interface,
~/drafts/studio-rewrite/briefs/close-shots-interface.md, whose test side is not merged yet): for every stretch in
which a window stands still on the frame, whole or with a close shot resting inside it, its seconds, its window,
its outline's box after the camera, a split's view and its labels as typeset. On the loan fixture (two windows),
with the voice replaced by a steady synthetic one; today's reader, `verifier/model.py`, must accept the whole entries,
and rendered frames must show the outline and the labels where the boxes say."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from film import folder, make, screens, story
from film.pictures import frames, stage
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


def kinds(declared):
    """The entries of a whole window, of a close shot inside one, and of a split (whole or close in its half)."""
    return {"whole": [s for s in declared if "view" not in s and folder.whole(s)],
            "close": [s for s in declared if "view" not in s and not folder.whole(s)],
            "split": [s for s in declared if "view" in s]}


def test_every_entry_names_its_window_and_a_close_one_carries_a_whole_ones_labels(loan):
    """The close-shot interface (~/drafts/studio-rewrite/briefs/close-shots-interface.md): `window` on every entry,
    `view` on a split's two, a close entry's box the outline past its view, its labels a whole entry's."""
    declared = json.loads((loan / "film.json").read_text())["screens"]
    k = kinds(declared)
    assert all(k.values()), {n: len(v) for n, v in k.items()}  # the fixture has whole, close and split entries
    assert {s["window"] for s in declared} == {"desk", "catalogue"}
    labels = {w: screens.labels(plan().screens[w]) for w in ("desk", "catalogue")}
    assert all(tuple(s["labels"]) == labels[s["window"]] for s in declared)
    for s in k["close"]:
        assert any(o["window"] == s["window"] and folder.whole(o) for o in declared)
        (x, y, w, h), (vx, vy, vw, vh) = s["box"], s.get("view", (0, 0, 1920, 1080))
        assert x < vx or y < vy or x + w > vx + vw or y + h > vy + vh  # it runs past its view
    for s in k["split"]:
        twin = [o for o in k["split"] if o["start"] == s["start"] and o is not s]
        assert len(twin) == 1 and {tuple(s["view"]), tuple(twin[0]["view"])} == {(0, 0, 1920, 540), (0, 540, 1920, 540)}
    # today's reader takes the whole entries as it always did; the close ones wait for the test's side
    whole_only = json.dumps({**json.loads((loan / "film.json").read_text()), "screens": [s for s in declared if folder.whole(s)]})
    (loan / "today.json").write_text(whole_only)
    film = model().load_film(loan / "film.mp4", loan / "today.json", {"request": "a loan", "minutes": 1})
    assert len(film.screens) == sum(folder.whole(s) for s in declared) >= 4


def framed(tl, a, t, view_=None):
    """A window's outline on the frame at t, through the camera, in its half of a split when it has one."""
    aim = stage.camera(tl, t)
    views = aim if len(aim) == 2 else (aim,)
    tall, box = stage.HEIGHT / len(views), stage.place(a, t)
    j = 1 if view_ and view_[1] > 0 else 0
    cx, cy, z = views[j]
    return (stage.WIDTH / 2 + (box[0] - cx) * z, j * tall + tall / 2 + (box[1] - cy) * z, box[2] * z, box[3] * z)


def test_a_window_is_declared_only_while_it_and_the_camera_stand_still_where_it_is_drawn(loan):
    declared = json.loads((loan / "film.json").read_text())["screens"]
    (ch, tl, drawings), = make.staged(loan)
    byid = {a.id: a for a in tl.tracks}
    for s in declared:
        a = byid[s["window"]]
        for i in range(round(s["start"] * FPS), round(s["end"] * FPS)):
            t = i / FPS  # on every frame of it, the window is drawn within 2 px of the declared box, camera and all
            assert not any(m.t0 <= t < m.t1 for m in a.moves)
            b = framed(tl, a, t, s.get("view"))
            assert max(abs(p - q) for p, q in zip(b, s["box"])) <= 2.0, (t, b, s["box"])


def test_a_close_shot_inside_a_window_is_declared_and_only_a_window_is(loan):
    declared = json.loads((loan / "film.json").read_text())["screens"]
    (ch, tl, drawings), = make.staged(loan)
    close = [s for s in declared if not folder.whole(s)]
    assert sum(s["end"] - s["start"] for s in close) > 10  # most of what was a close shot nothing excused
    for s in close:  # the view's middle is on the window
        (x, y, w, h), (vx, vy, vw, vh) = s["box"], s.get("view", (0, 0, 1920, 1080))
        assert x <= vx + vw / 2 <= x + w and y <= vy + vh / 2 <= y + h
    assert {s["window"] for s in declared} <= set(plan().screens)


LABEL_INK = 0.5  # of a label's place, read through the box, that its ink's own box covers, at the least


def _grey(tl, drawings, t, tmp: Path) -> np.ndarray:
    out = tmp / f"still-{t:.2f}.png"
    frames.still(tl, drawings, t, out)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(stage.HEIGHT, stage.WIDTH).astype(int)


def _label_places(s, d):
    """Each label's place on the frame, read through the entry's box from where the layout sets it."""
    k = s["box"][2] / d.box[2]
    out = {}
    for _, g in screens.laid(d.screen).base:
        for x, y, size, anchor, text in re.findall(r'<text x="([\d.]+)" y="([\d.]+)" [^>]*font-size="([\d.]+)"[^>]*'
                                                   r'text-anchor="(\w+)">([^<]*)</text>', g):
            if text in s["labels"] and text not in out:
                x, y, size, w = float(x), float(y), float(size), screens.advance(text, float(size))
                x -= w / 2 if anchor == "middle" else 0
                out[text] = (s["box"][0] + x * k, s["box"][1] + (y - 0.75 * size) * k, w * k, 0.95 * size * k)
    return out


def _ink_box(img, r):
    x0, y0, x1, y1 = (int(round(v)) for v in (r[0] - 0.2 * r[3], r[1] - 0.2 * r[3], r[0] + r[2] + 0.2 * r[3], r[1] + 1.2 * r[3]))
    crop = img[max(0, y0):y1, max(0, x0):x1]
    ys, xs = np.nonzero(crop < crop.max() - 60)
    if not len(xs):
        return None
    return (max(0, x0) + xs.min(), max(0, y0) + ys.min(), xs.max() - xs.min() + 1, ys.max() - ys.min() + 1)


def _iou(p, q):
    i = max(0, min(p[0] + p[2], q[0] + q[2]) - max(p[0], q[0])) * max(0, min(p[1] + p[3], q[1] + q[3]) - max(p[1], q[1]))
    return i / (p[2] * p[3] + q[2] * q[3] - i)


def test_the_boxes_are_where_the_outline_and_the_labels_really_are_on_the_rendered_frames(loan, tmp_path):
    """On drawn frames (the stage's own frames, as rendered to PNG): a whole entry's outline is a step of more
    than 24 grey levels along each side, and in whole, close and split entries every label that lies inside the
    view is drawn where the box puts it (its ink's box over its place)."""
    declared = json.loads((loan / "film.json").read_text())["screens"]
    (ch, tl, drawings), = make.staged(loan)
    for kind, entries in kinds(declared).items():
        for s in entries[:2]:
            t = (s["start"] + s["end"]) / 2
            img, d = _grey(tl, drawings, t, tmp_path), drawings[s["window"]]
            x, y, w, h = (int(round(v)) for v in s["box"])
            if folder.whole(s):
                g = img.astype(int)
                sides = [g[y - 6:y + 7, x + 16:x + w - 16].T, g[y + h - 6:y + h + 7, x + 16:x + w - 16].T,
                         g[y + 16:y + h - 16, x - 6:x + 7], g[y + 16:y + h - 16, x + w - 6:x + w + 7]]
                assert all((np.abs(np.diff(side, axis=1)).max(axis=1) > 24).mean() >= 0.9 for side in sides), (kind, s)
            v = s.get("view", (0, 0, 1920, 1080))
            places = {t_: r for t_, r in _label_places(s, d).items()
                      if r[0] >= v[0] and r[1] >= v[1] and r[0] + r[2] <= v[0] + v[2] and r[1] + r[3] <= v[1] + v[3]}
            assert places, (kind, s)
            found = {t_: (b := _ink_box(img, r)) is not None and _iou(b, r) >= LABEL_INK for t_, r in places.items()}
            assert sum(found.values()) >= 0.9 * len(found), (kind, t, found)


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
