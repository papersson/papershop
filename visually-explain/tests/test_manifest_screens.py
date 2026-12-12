"""The manifest's `screens` (verifier/INTERFACE.md; verifier/DISCLOSED.md, change 5; and the close-shot interface,
~/drafts/studio-rewrite/briefs/close-shots-interface.md, whose test side is not merged yet): for every stretch in
which a window stands still on the frame, whole or with a close shot resting inside it, its seconds, its window,
its outline's box after the camera, a split's view and its labels as typeset. On the loan fixture (two windows),
with the voice replaced by a steady synthetic one; today's reader, `verifier/model.py`, must accept the whole entries,
and rendered frames must show the outline and the labels where the boxes say."""
from __future__ import annotations

import importlib.util
import json
import math
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from film import folder, make, screens, story
from film.pictures import frames, stage
from test_make import run
from test_polish import copy, edit, quick, voice  # noqa: F401  (fixtures: the voice and the pixels replaced)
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


def _read(png: Path) -> list[str]:
    """The words tesseract reads on a frame as the test reads its shots (media.frame_words: --psm 11, confidence
    over 30), lower case."""
    tsv = subprocess.run(["tesseract", str(png), "stdout", "--psm", "11", "tsv"], capture_output=True, text=True,
                         check=True).stdout.splitlines()[1:]
    return [r[11].lower() for r in (line.split("\t") for line in tsv) if len(r) == 12 and r[11].strip()
            and float(r[10]) > 30]


@pytest.mark.parametrize("look", ["paper", "night | calm, clerical"])
def test_every_frame_on_which_the_reader_reads_a_label_is_inside_an_entry_of_its_window(tmp_path, voice, quick, capsys, look):
    """A window coming in is readable from its first faint frame (the reader set its own threshold and read the
    loan desk's labels at 1 % opacity): declared from its first drawn frame, and never from a moment later than
    the frame. Checked with tesseract on the frames around each window's entrance, on paper and on a dark look."""
    film = copy(tmp_path, "loan")
    edit(film / "plan.txt", "L paper", f"L {look}")
    run(make.render(film), capsys)
    declared = json.loads((film / "film.json").read_text())["screens"]
    (ch, tl, drawings), = make.staged(film)
    words = {w: {s["window"] for s in declared if any(w in x.lower().split() for x in s["labels"])}
             for s in declared for x in s["labels"] for w in x.lower().split()}
    mine = {w: next(iter(ws)) for w, ws in words.items() if len(ws) == 1 and len(w) > 2}  # a word only one window has
    read = 0
    for a in (a for a in tl.tracks if a.id in ("desk", "catalogue")):
        for i in range(int(a.enter * FPS) - 1, int(a.enter * FPS) + 12):
            frames.still(tl, drawings, i / FPS, tmp_path / f"{i}.png")
            for w in {w for w in _read(tmp_path / f"{i}.png") if w in mine}:
                read += 1
                assert any(s["window"] == mine[w] and s["start"] <= i / FPS < s["end"] for s in declared), (look, i, w)
    assert read > 20  # the reader did read labels on these frames, the faint first ones among them


def kinds(declared):
    """Whole entries; loose ones, still (a close shot held, a quiet window) or moving (`to`); a split's (its `view`
    one of the two halves)."""
    halves = ([0, 0, 1920, 540], [0, 540, 1920, 540])
    return {"whole": [s for s in declared if folder.whole(s) and "view" not in s],
            "still": [s for s in declared if not folder.whole(s) and "to" not in s],
            "moving": [s for s in declared if "to" in s],
            "split": [s for s in declared if s.get("view") in halves]}


def at(s, t):
    """An entry's box at t: from `box` at its start to `to` at its end, in a straight line."""
    u = (t - s["start"]) / (s["end"] - s["start"])
    return [p + (q - p) * u for p, q in zip(s["box"], s.get("to", s["box"]))]


def test_every_entry_names_its_window_and_a_loose_one_carries_a_whole_ones_labels(loan):
    """The close-shot interface (~/drafts/studio-rewrite/briefs/close-shots-interface.md): `window` on every entry,
    `view` on a split's two, a moving one's `to`, a loose entry's labels those of a whole entry of its window."""
    declared = json.loads((loan / "film.json").read_text())["screens"]
    k = kinds(declared)
    assert all(k.values()), {n: len(v) for n, v in k.items()}  # the fixture has every kind
    assert {s["window"] for s in declared} == {"desk", "catalogue"}
    labels = {w: screens.labels(plan().screens[w]) for w in ("desk", "catalogue")}
    assert all(tuple(s["labels"]) == labels[s["window"]] for s in declared)
    assert all(any(o["window"] == s["window"] and folder.whole(o) for o in declared) for s in declared)
    for s in k["split"]:
        assert any(o["start"] == s["start"] and o["view"] != s["view"] for o in k["split"])
    assert len(declared) < 300  # a minute with two windows: entries a writer can still page through
    # today's reader takes the whole entries as it always did; the loose ones wait for the test's side
    whole_only = json.dumps({**json.loads((loan / "film.json").read_text()), "screens": [s for s in declared if folder.whole(s)]})
    (loan / "today.json").write_text(whole_only)
    film = model().load_film(loan / "film.mp4", loan / "today.json", {"request": "a loan", "minutes": 1})
    assert len(film.screens) == sum(folder.whole(s) for s in declared) >= 4


def drawn(tl, a, t):
    """A window's outline as drawn on the frame at t (rising into place included), in each view it overlaps, with
    that view's part of the frame."""
    aim = stage.camera(tl, t)
    views = aim if len(aim) == 2 else (aim,)
    tall, box = stage.HEIGHT / len(views), stage.place(a, t)
    rise = stage.RISE * (1 - stage.ease((t - a.enter) / stage.ENTER))
    out = [((stage.WIDTH / 2 + (box[0] - cx) * z, j * tall + tall / 2 + (box[1] + rise - cy) * z, box[2] * z, box[3] * z),
            (0, j * tall, stage.WIDTH, tall)) for j, (cx, cy, z) in enumerate(views)]
    return [(b, h) for b, h in out if stage._overlaps(b, h)]


def test_a_window_is_declared_for_all_the_time_it_can_be_read_where_it_is_drawn(loan):
    """Every frame on which a window is drawn (at 0.05 or more) is in an entry of it, and on every frame of an entry
    every point of the window that can be seen is within stage.STRAIGHT px of where the declared box puts it."""
    declared = json.loads((loan / "film.json").read_text())["screens"]
    (ch, tl, drawings), = make.staged(loan)
    byid = {a.id: a for a in tl.tracks}
    for i in range(round(tl.seconds * FPS)):
        t = i / FPS
        for a, box, op in stage.scene(tl, t):
            if a.id in ("desk", "catalogue") and op >= stage.SEEN and drawn(tl, a, t):
                assert any(s["window"] == a.id and round(s["start"] * FPS) <= i < round(s["end"] * FPS) for s in declared), (a.id, t)
    for s in declared:
        for i in range(round(s["start"] * FPS), round(s["end"] * FPS)):
            t = i / FPS
            assert min(stage._off(at(s, t), b, h) for b, h in drawn(tl, byid[s["window"]], t)) <= stage.STRAIGHT + 0.1, (s, t)


def _apart(entries, seconds):
    return [round(i / FPS, 2) for i in range(round(seconds * FPS)) for now in [[s for s in entries if s["start"] <= i / FPS < s["end"]]]
            if any(folder._meet(folder.occupied(p, i / FPS), folder.occupied(q, i / FPS)) for k, p in enumerate(now) for q in now[k + 1:])]


def test_no_two_windows_occupy_one_place_at_any_moment(loan):
    """Each entry's box at a moment, clipped to its view: no two overlap (the interface, revised twice), on the loan
    film and on every scene the camera tests stage."""
    declared = json.loads((loan / "film.json").read_text())["screens"]
    assert _apart(declared, json.loads((loan / "film.json").read_text())["chapters"][-1]["end"]) == []
    import test_camera_scenes as C
    for name in sorted(C.SCENES) + sorted(C.WRONG):
        ch, tl, drawings = C._staged(name)
        got = folder.windows([{"start": a, "end": b, "box": list(box), "window": w, "labels": ["Name"],
                               **({"view": list(v)} if v else {}), **({"to": list(to)} if to else {})}
                              for w, a, b, box, v, to in stage.standing(tl, drawings)])
        assert _apart(got, tl.seconds) == [], name


def test_two_windows_that_would_overlap_are_both_left_out_for_that_moment():
    e = lambda w, x0, x1: {"start": 0.0, "end": 1.0, "box": [x0, 100, 600, 400], "to": [x1, 100, 600, 400], "window": w,
                           "view": [0, 0, 1920, 1080], "labels": ["Name"]}
    whole = {"start": 0.0, "end": 1.0, "box": [1300, 600, 500, 300], "window": "c", "labels": ["Name"]}
    got = folder._apart([e("a", 0, 0), e("b", 1200, 300), whole])  # b glides over a from two thirds in: neither then
    a_, b_ = [s for s in got if s["window"] == "a"], [s for s in got if s["window"] == "b"]
    assert max(s["end"] for s in a_) == max(s["end"] for s in b_) == round(21 / FPS, 4)  # it reaches a after frame 20
    assert [s for s in got if s["window"] == "c"] == [whole]  # the whole one, apart from both, keeps all its time
    assert _apart(got, 1.0) == []


LABEL_INK = 0.5  # of a label's place, read through the box, that its ink's own box covers, at the least (a still box)
LABEL_OFF = stage.STRAIGHT, 0.15  # px between a label's ink and its place, at the most, while the box moves: the declared
                               # line's error, and this share of the label's height for a letter's side bearing


def _grey(tl, drawings, t, tmp: Path, frame=None) -> np.ndarray:
    out = tmp / f"still-{t:.2f}.png"
    frames.still(tl, drawings, t, out, **({'frame': frame} if frame is not None else {}))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(stage.HEIGHT, stage.WIDTH).astype(int)


def _label_clip(svg, labels, view):
    """Isolate the sample's label ink, retaining the actual viewport/clip ancestry."""
    root = ET.fromstring(svg)
    def keep(node):
        tag = node.tag.rsplit('}', 1)[-1]
        if tag == 'svg' and node is not root and float(node.get('y', '0')) != view[1]:
            node.set('opacity', '0')
        if tag == 'text':
            if ''.join(node.itertext()) not in labels:
                node.set('opacity', '0')
            else:
                node.set('fill', '#000000')
            return
        for child in list(node):
            if child.tag.rsplit('}', 1)[-1] in ('rect', 'path', 'ellipse', 'circle', 'line', 'polygon', 'polyline') and tag not in ('defs', 'clipPath', 'mask'):
                node.remove(child)
            else:
                keep(child)
    keep(root)
    root.insert(0, ET.Element('rect', {'width': '1920', 'height': '1080', 'fill': '#ffffff'}))
    return ET.tostring(root, encoding='unicode')


def _assert_no_ink_outside(img, view):
    x, y, w, h = map(round, view)
    outside = np.ones(img.shape, dtype=bool)
    outside[y:y+h, x:x+w] = False
    assert not np.any(img[outside] < 250), 'label ink escaped its declared view'


def _assert_cropped_label_ink(img, view, labels):
    assert labels, 'sample has no labels to check'
    _assert_no_ink_outside(img, view)
    x, y, w, h = map(round, view)
    assert np.any(img[y:y+h, x:x+w] < 250), 'sample has no label ink inside its view'


def test_cropped_geometry_rejects_empty_labels_empty_ink_and_escaped_ink():
    image = np.full((100, 100), 255)
    view = (0, 0, 50, 50)
    with pytest.raises(AssertionError, match='no label ink'):
        _assert_cropped_label_ink(image, view, ['value42'])
    image[20:30, 20:30] = 0
    with pytest.raises(AssertionError, match='no labels'):
        _assert_cropped_label_ink(image, view, [])
    _assert_cropped_label_ink(image, view, ['value42'])
    image[70, 70] = 0
    with pytest.raises(AssertionError, match='escaped'):
        _assert_cropped_label_ink(image, view, ['value42'])


def test_a_cropped_label_sample_detects_ink_escaping_its_view(tmp_path):
    from film import cast
    look = cast.look(plan())
    tl = stage.Timeline(1, (), (), look, ())
    label = '<text x="100" y="600" font-size="48" fill="black">Patron</text>'
    clipped = '<svg width="1920" height="1080"><svg width="1920" height="540">' + label + '</svg></svg>'
    escaped = '<svg width="1920" height="1080">' + label + '</svg>'
    view = (0, 0, 1920, 540)
    for source, bad in ((clipped, False), (escaped, True)):
        isolated = _label_clip(source, ['Patron'], view)
        img = _grey(tl, {}, 0, tmp_path, frame=lambda *_: isolated)
        if bad:
            with pytest.raises(AssertionError, match='escaped'):
                _assert_no_ink_outside(img, view)
        else:
            _assert_no_ink_outside(img, view)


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
                out[text] = (s["box"][0] + x * k, s["box"][1] + (y - 0.75 * size) * k, w * k, 0.95 * size * k, anchor)
    return out


def _ink_box(img, r):
    # a little round the place, and no more: a field's ring sits a few px outside its label
    x0, y0, x1, y1 = (int(round(v)) for v in (r[0], r[1] - 0.1 * r[3], r[0] + r[2], r[1] + 1.1 * r[3]))
    crop = img[max(0, y0):y1, max(0, x0):x1]
    ys, xs = np.nonzero(crop < crop.max() - 60)
    if not len(xs):
        return None
    return (max(0, x0) + xs.min(), max(0, y0) + ys.min(), xs.max() - xs.min() + 1, ys.max() - ys.min() + 1)


def _iou(p, q):
    i = max(0, min(p[0] + p[2], q[0] + q[2]) - max(p[0], q[0])) * max(0, min(p[1] + p[3], q[1] + q[3]) - max(p[1], q[1]))
    return i / (p[2] * p[3] + q[2] * q[3] - i)


def _samples(declared, tl):
    """Moments to look at: the middle of two entries of each kind, and, inside entries of three frames or more (never
    at their ends), the window's first one (rising and fading in) and first encoded frames of moving pieces spread over the film (sampling an
    entering segment once entered rather than at its faint midpoint)."""
    k, out = kinds(declared), []
    entered = {a.id: a.enter + stage.ENTER for a in tl.tracks}
    for kind in ("whole", "still", "split"):
        out += [(kind, s, (s["start"] + s["end"]) / 2) for s in k[kind][:2]]
    long = [s for s in k["moving"] if round((s["end"] - s["start"]) * FPS) >= 3]
    for w in ("desk", "catalogue"):  # 0.3 s into its entrance, rising and most of the way in (a window is declared
        at = min(s["start"] for s in declared if s["window"] == w) + round(0.3 * FPS) / FPS  # from its first faint
        out += [("coming in", s, at) for s in declared if s["window"] == w and s["start"] <= at < s["end"]][:1]  # frame)
    for s in long[::max(1, len(long) // 6)]:
        # The first encoded frame of each selected moving piece tests the
        # cropped ink as it leaves the view, before the piece can be all blank.
        # Empty samples still fail the ink assertion; none are silently skipped.
        t = math.ceil(s["start"] * FPS) / FPS
        if t < entered[s["window"]]:
            t = min((round(s["end"] * FPS) - 1) / FPS, math.ceil(entered[s["window"]] * FPS) / FPS)
        out.append(("moving", s, t))
    return out


def _in_place(img, s, t, d, change=lambda b: b):
    """Check predicted positions, using a label's visible portion when all labels are cropped."""
    assert s['labels'], 'sample has no labels to check'
    v = s.get("view", (0, 0, 1920, 1080))
    predicted = _label_places({**s, "box": change(at(s, t))}, d)
    places = _whole_places(predicted, v)
    if not places:
        for label, (x, y, w, h, _) in predicted.items():
            left, top = max(x, v[0]), max(y, v[1])
            right, bottom = min(x + w, v[0] + v[2]), min(y + h, v[1] + v[3])
            if right > left and bottom > top:
                places[label] = (left, top, right - left, bottom - top, 'start')
    assert places, 'sample has no predicted labels inside its view'
    # a place is measured by Geist SemiBold's advances, the widest weight, so lighter ink is narrower: its start is
    # compared (its middle, for a centred label), and its middle down the frame
    across = lambda b, r: b[0] - r[0] if r[4] == "start" else b[0] + b[2] / 2 - r[0] - r[2] / 2
    near = lambda label: LABEL_OFF[0] + LABEL_OFF[1] * predicted[label][3]
    return sum((b := _ink_box(img, r)) is not None and _iou(b, r) >= LABEL_INK / 2 and abs(across(b, r)) <= near(label)
               and abs(b[1] + b[3] / 2 - r[1] - r[3] / 2) <= near(label) for label, r in places.items()), len(places)


def _whole_places(predicted, v):
    return {label: r for label, r in predicted.items()
            if r[0] >= v[0] and r[1] >= v[1] and r[0] + r[2] <= v[0] + v[2] and r[1] + r[3] <= v[1] + v[3]}


def test_geometry_rejects_a_declared_box_with_all_labels_outside_the_view():
    d = screens.drawing(plan().screens['desk'])
    entry = {'start': 0., 'end': 1., 'box': [10000, 10000, d.box[2], d.box[3]],
             'labels': list(screens.labels(d.screen)), 'view': [0, 0, 1920, 1080]}
    img = np.full((1080, 1920), 255)
    img[100:120, 100:200] = 0  # unrelated actual ink cannot validate the declared position
    with pytest.raises(AssertionError, match='no predicted labels'):
        _in_place(img, entry, .5, d)


@pytest.mark.parametrize('how', ['moved', 'grown'])
def test_geometry_rejects_moved_and_grown_paths_without_labels(how):
    d = screens.drawing(plan().screens['desk'])
    entry = {'start': 0., 'end': 1., 'box': [0, 0, d.box[2], d.box[3]],
             'labels': list(screens.labels(d.screen)), 'view': [0, 0, 1920, 1080]}
    change = (lambda b: [b[0] + 10000, b[1] + 10000, b[2], b[3]]) if how == 'moved' else (
              lambda b: [b[0], b[1], b[2] * 10000, b[3] * 10000])
    with pytest.raises(AssertionError, match='no predicted labels'):
        _in_place(np.full((1080, 1920), 255), entry, .5, d, change)


def test_the_boxes_are_where_the_outline_and_the_labels_really_are_on_the_rendered_frames(loan, tmp_path):
    """On drawn frames (the stage's own frames, as rendered to PNG), sampled inside whole, still, split, moving and
    incoming entries: a whole entry's outline is a step of more than 24 grey levels along each side, and every label
    the declared box puts wholly inside the view is drawn where it puts it (its ink's box over its place). The same
    check fails when the box is moved 12 px or made 5 % larger."""
    declared = json.loads((loan / "film.json").read_text())["screens"]
    (ch, tl, drawings), = make.staged(loan)
    passed_changed = []
    checked_kinds = set()
    for kind, s, t in _samples(declared, tl):
        if next(op for a, _, op in stage.scene(tl, t) if a.id == s["window"]) < 0.3:
            continue  # too faint for this ink count; the reader's own test above covers the faint frames
        img, d = _grey(tl, drawings, t, tmp_path), drawings[s["window"]]
        if folder.whole(s):
            x, y, w, h = (int(round(v)) for v in s["box"])
            g = img.astype(int)
            sides = [g[y - 6:y + 7, x + 16:x + w - 16].T, g[y + h - 6:y + h + 7, x + 16:x + w - 16].T,
                     g[y + 16:y + h - 16, x - 6:x + 7], g[y + 16:y + h - 16, x + w - 6:x + w + 7]]
            assert all((np.abs(np.diff(side, axis=1)).max(axis=1) > 24).mean() >= 0.9 for side in sides), (kind, s)
        assert s['labels'], 'sample has no labels to check'
        view = s.get('view', (0, 0, 1920, 1080))
        if not _whole_places(_label_places({**s, 'box': at(s, t)}, d), view):
            isolated = _label_clip(stage.frame(tl, drawings, round(t * FPS)), s['labels'], view)
            img = _grey(tl, drawings, t, tmp_path, frame=lambda *_: isolated)
            _assert_cropped_label_ink(img, view, s['labels'])
        found, n = _in_place(img, s, t, d)
        checked_kinds.add(kind)
        assert n and found >= 0.9 * n, (kind, round(t, 2), s, found, n)
        for how, change in (("moved 12 px", lambda b: [b[0] + 12, b[1] + 12, b[2], b[3]]),
                            ("grown 5 %", lambda b: [b[0], b[1], b[2] * 1.05, b[3] * 1.05])):
            f, m = _in_place(img, s, t, d, change)
            if m >= 3 and f >= 0.9 * m:
                passed_changed.append((kind, round(t, 2), how, f, m))
    assert passed_changed == []  # a box moved or grown a little puts too many labels where they are not
    assert checked_kinds == {"whole", "still", "split", "moving", "coming in"}


def test_a_film_without_a_window_writes_no_screens(tmp_path, voice, quick, capsys):
    film = copy(tmp_path, "closure")  # a code block and drawings, whatever they look like, are never declared
    run(make.render(film), capsys)
    assert list(json.loads((film / "film.json").read_text())) == ["chapters", "sentences", "sounds", "helpers"]


def test_rendered_geometry_rejects_a_corrupted_empty_label_entry(loan, tmp_path, monkeypatch):
    samples = _samples
    def corrupted(declared, tl):
        return [(kind, {**entry, 'labels': []}, t) for kind, entry, t in samples(declared, tl)]
    monkeypatch.setattr(sys.modules[__name__], '_samples', corrupted)
    with pytest.raises(AssertionError, match='no labels'):
        test_the_boxes_are_where_the_outline_and_the_labels_really_are_on_the_rendered_frames(loan, tmp_path)


def test_rendered_geometry_rejects_a_corrupted_off_view_box(loan, tmp_path, monkeypatch):
    samples = _samples
    def corrupted(declared, tl):
        kind, entry, t = next(sample for sample in samples(declared, tl) if sample[0] == 'moving')
        box = [10000, 10000, entry['box'][2], entry['box'][3]]
        return [(kind, {**entry, 'box': box, 'to': box}, t)]
    monkeypatch.setattr(sys.modules[__name__], '_samples', corrupted)
    with pytest.raises(AssertionError, match='no predicted labels'):
        test_the_boxes_are_where_the_outline_and_the_labels_really_are_on_the_rendered_frames(loan, tmp_path)


def test_the_windows_declared_together_stay_inside_what_the_test_accepts():
    box = lambda x, y, w, h: {"start": 0.0, "end": 2.0, "box": [x, y, w, h], "labels": ["Name"]}
    kept = folder.windows([box(10, 10, 900, 500), box(500, 300, 900, 500), box(1000, 10, 900, 500),
                           {**box(10, 600, 900, 400), "labels": []}])
    assert [s["box"][0] for s in kept] == [10, 1000]  # the one overlapping the first, and the one with no label, are not
    many = [{**box(10 + 300 * k, 10, 290, 200), "labels": [f"L{j}" for j in range(30)]} for k in range(4)]
    assert len(folder.windows(many)) == 2  # 80 labels at most on screen at once
    wide = [box(10, 10, 1900, 700), box(10, 720, 1900, 350)]
    assert len(folder.windows(wide)) == 1  # 75 % of the frame at most
