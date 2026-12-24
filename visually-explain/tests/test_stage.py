"""stage: time, who is on stage, where, and the code's keys; geometry and arithmetic, no pixels."""
from __future__ import annotations

import dataclasses
from typing import assert_never

import numpy as np
import pytest

from film import cast, direction, story, words
from film.pictures import frames, stage
from film.pictures.stage import FPS

LOOK = cast.Look(colours={"paper": "#17191f", "ink": "#ece6d6", "accent": "#f2a541", "accent2": "#ef6f6c",
                          "muted": "#5d6475"}, stroke=5.0, seed=3)


def drawing(member, w, h, parts):
    """As cast.parse_drawing makes them: the root holds each top-level part's place."""
    frag = {p: f'<rect x="{x}" y="{y}" width="{pw}" height="{ph}" fill="accent"/>' for p, (x, y, pw, ph) in parts.items()}
    frag[""] = "".join(f'<g data-part="{p}"/>' for p in parts)
    pivots = {p: (x + pw / 2, y + ph / 2) for p, (x, y, pw, ph) in parts.items()} | {"": (w / 2, h / 2)}
    return cast.Drawing(member, (0, 0, w, h), frag, pivots, {p: "" for p in parts}, {
        "a": {}, "b": {p: cast.Shift(turn=20, opacity=0.5) for p in parts}})


DRAWINGS = {"tag": drawing("tag", 100, 150, {"card": (0, 0, 100, 150)}),
            "hasher": drawing("hasher", 200, 200, {"hopper": (60, 0, 80, 50), "body": (20, 50, 160, 150)}),
            "table": drawing("table", 300, 100, {"slot1": (40, 10, 50, 80), "slot2": (100, 10, 50, 80), "row": (0, 0, 300, 100)})}
PLAN = story.Plan("t", "r", "x", "warm", {
    "tag": story.Member("tag", "a key", ("card",), ("a", "b"), "small"),
    "hasher": story.Member("hasher", "the hash", ("hopper", "body"), ("a", "b"), "medium"),
    "table": story.Member("table", "the table", ("slot1", "slot2", "row"), ("a", "b"), "wide")},
    {"find": story.Code("find", "python", ("def find(table, key):", "    return table[hash(key) % 5]"))}, ())


def inst(member: str, name: str | None = None) -> direction.InstanceName:
    return direction.InstanceName(direction.MemberId(member), name)


def dock(host: direction.InstanceName, part: str | None = None) -> direction.Target:
    return direction.Target(host, direction.PartName(part) if part is not None else None)


def sentence(text: str, beat: int, *changes: direction.Direction) -> story.Sentence:
    return story.Sentence(text, tuple(text.split()), (), tuple(changes), beat)


CHAPTER = story.Chapter(1, ("one", "two", "three"), (
    sentence("A table keeps keys in slots.", 0, direction.Pose(inst("table"), direction.PoseName("a"), cue=1)),
    sentence("Here is a key called bee.", 0, direction.Pose(inst("tag", "bee"), direction.PoseName("a"), "bee", cue=4)),
    sentence("We hash bee and it lands in slot two.", 1,
             direction.Move(inst("tag", "bee"), dock(inst("hasher"), "hopper"), cue=1),
             direction.Pose(inst("hasher"), direction.PoseName("b"), "2", cue=7)),
    sentence("So bee goes into slot two of the table.", 1,
             direction.Move(inst("tag", "bee"), dock(inst("table"), "slot2"), cue=5),
             direction.Pose(inst("table"), direction.PoseName("b"), cue=7)),
    sentence("Then guy lands in slot two as well.", 1,
             direction.Move(inst("tag", "guy"), dock(inst("table"), "slot2"), cue=4),
             direction.Light(inst("table"), direction.PartName("slot2"), "2 keys", cue=5)),
    sentence("In code the lookup is two short lines.", 2, direction.Type(inst("find"), 1, 2, "1-2", cue=3)),
    sentence("The second line does the hashing.", 2, direction.Mark(inst("find"), 2, "2", cue=5),
             direction.Link(inst("find"), inst("table"), cue=2)),
))


def speak(s: story.Sentence) -> words.Spoken:
    t, starts, ends = 0.0, [], []
    for w in s.words:
        starts.append(t)
        t += 0.1 + 0.05 * len(w)
        ends.append(t)
        t += 0.04
    return words.Spoken(np.zeros(int(ends[-1] * words.RATE), np.float32), tuple(starts), tuple(ends))


SPOKEN = [speak(s) for s in CHAPTER.sentences]


@pytest.fixture(scope="module")
def tl():
    return stage.stage(CHAPTER, PLAN, DRAWINGS, SPOKEN, LOOK)


def actor(tl, aid):
    return next(a for a in tl.tracks if a.id == aid)


def word_time(tl: stage.Timeline, k: int, c: direction.Direction) -> float:
    return tl.sentences[k][0] + (SPOKEN[k].starts[c.cue] if c.cue is not None else 0.0)


def beat_out(tl, beat):
    """When the beat's rest is over: the next beat's first words, less the breath before them."""
    later = [k for k, s in enumerate(CHAPTER.sentences) if s.beat > beat]
    return tl.sentences[later[0]][0] - stage.BREATH if later else None


def test_time_rests_and_seams(tl):
    n = round(tl.seconds * FPS)
    assert n % frames.ALIGN == 0 and abs(n - tl.seconds * FPS) < 1e-6
    assert tl.sentences[0][0] >= 0.05 and tl.seconds - tl.sentences[-1][1] >= max(0.05, stage.HOLD)
    for start, _ in tl.sentences:
        assert abs(start * FPS - round(start * FPS)) < 1e-9
    for k in range(1, len(tl.sentences)):
        gap = tl.sentences[k][0] - tl.sentences[k - 1][1]
        new_beat = CHAPTER.sentences[k].beat != CHAPTER.sentences[k - 1].beat
        base = stage.REST + stage.EXIT + stage.BREATH if new_beat else stage.GAP
        assert base - 0.5 / FPS - 1e-9 <= gap <= base + 0.5 / FPS + 1e-9
        assert gap >= (1.0 if new_beat else 0.25)  # a rest is felt, a pause is heard


def test_a_named_member_is_on_stage_and_lit_when_its_change_lands(tl: stage.Timeline) -> None:
    for k, s in enumerate(CHAPTER.sentences):
        for c in s.changes:
            t = word_time(tl, k, c)
            seen = {a.id: op for a, _, op in stage.scene(tl, t)}
            for who in stage._named(c):
                if who not in seen and actor(tl, who).kind == "link":
                    continue
                assert seen.get(who) == pytest.approx(1.0), (k, c, who, seen)


def test_others_go_quiet(tl):
    t = word_time(tl, 5, CHAPTER.sentences[5].changes[0]) + 0.1  # typing: the code is the subject
    seen = {a.id: op for a, _, op in stage.scene(tl, t)}
    assert seen["find"] == pytest.approx(1.0)
    assert seen["table"] == pytest.approx(LOOK.quiet)
    assert "hasher" not in seen  # its beat is over


def test_nothing_outlives_the_beat_that_last_names_it(tl: stage.Timeline) -> None:
    for a in tl.tracks:
        if a.kind == "link":
            continue
        last = max(s.beat for s in CHAPTER.sentences for c in s.changes if a.id in stage._named(c))
        docked_in = {str(m.dock_to.host) for m in a.moves if m.dock_to is not None}
        last = max([last] + [s.beat for s in CHAPTER.sentences for c in s.changes for h in docked_in
                             if h in stage._named(c)])
        end = beat_out(tl, last)
        if end is not None:
            assert stage.presence(a, end) == 0.0, a.id
            assert stage.presence(a, end - stage.EXIT - 0.01) > 0.99, a.id  # and it stayed till then


def test_no_two_members_overlap_at_any_sampled_frame(tl):
    for i in range(0, round(tl.seconds * FPS), 3):
        t = i / FPS
        rest = [(a, b) for a, b, _ in stage.scene(tl, t)
                if not stage.docked(a, t) and not any(m.t0 <= t < m.t1 for m in a.moves)]
        for j, (a, p) in enumerate(rest):
            for b, q in rest[j + 1:]:
                assert not stage._overlaps(p, q), (i, a.id, b.id)


def test_each_change_lands_on_its_word(tl: stage.Timeline) -> None:
    for k, s in enumerate(CHAPTER.sentences):
        for c in s.changes:
            f = round(word_time(tl, k, c) * FPS)
            match c:
                case direction.Move(who=who, to=to):
                    a = actor(tl, str(who))
                    match to:
                        case direction.Target() as target:
                            m = next(m for m in a.moves if m.dock_to == target)
                        case direction.Home():
                            m = next(m for m in a.moves if m.dock_to is None)
                        case _ as never:
                            assert_never(never)
                    assert abs(round(m.t1 * FPS) - f) <= 1
                    x, y, w, h = stage.place(a, m.t1)
                    assert (x + w / 2, y + h / 2, w) == pytest.approx(m.b)
                case direction.Pose(who=who, pose=pose, value=value):
                    a = actor(tl, str(who))
                    if a.poses[0][0] < 0 and a.poses[0][2] == pose and abs(a.enter + stage.ENTER - word_time(tl, k, c)) < 1e-9:
                        pass  # a first pose is how the member arrives: fully there on its word
                    else:
                        assert any(abs(round(p[0] * FPS) - f) <= 1 for p in a.poses if p[2] == pose)
                        if value:
                            assert any(abs(round(v[0] * FPS) - f) <= 1 for v in a.values if v[2] == value)
                case direction.Light(who=who, part=part):
                    a = actor(tl, str(who))
                    assert any(abs(round(p[0] * FPS) - f) <= 1 and p[2] == part for p in a.points)
                case direction.Mark(who=who):
                    a = actor(tl, str(who))
                    assert abs(round(a.marks[-1][0] * FPS) - f) <= 1
                case direction.Link(who=who, other=other):
                    a = actor(tl, f"{who}--{other}")
                    assert abs(round(a.enter * FPS) - f) <= 1
                case direction.Type(who=who):
                    a = actor(tl, str(who))
                    assert abs(min(a.typed[0]) - f) <= 1
                case (
                    direction.Exit()
                    | direction.Hold()
                    | direction.Show()
                    | direction.Hide()
                    | direction.Dim()
                    | direction.LightInDiagram()
                    | direction.Draw()
                    | direction.MoveInDiagram()
                    | direction.Tint()
                    | direction.Write()
                ):
                    pass
                case _ as never:
                    assert_never(never)


def test_one_key_per_typed_character_on_its_frame(tl):
    code = actor(tl, "find")
    shown = sum(1 for line in PLAN.code["find"].lines for ch in line.strip() if ch != " ")
    assert len(tl.keys) == shown
    frames_of = sorted({f for line, fs in zip(code.lines, code.typed)
                        for ch, f in zip(line, fs) if ch != " "})
    assert [round(k * FPS) for k in tl.keys] == frames_of
    assert all(abs(k * FPS - round(k * FPS)) < 1e-9 for k in tl.keys)
    start, end = tl.sentences[5]
    assert start <= tl.keys[0] and tl.keys[-1] <= end  # typed inside its sentence
    gaps = np.diff(tl.keys)
    assert gaps.min() >= 1 / FPS - 1e-9 and gaps.std() > 0  # one a frame at most, and not a metronome


def test_the_same_inputs_give_the_same_frames(tl, monkeypatch):
    monkeypatch.setattr(cast, "svg", lambda d, shifts, look, words=None: "".join(
        f'<g id="{p}" opacity="{s.opacity:.3f}" transform="rotate({s.turn:.2f})">{d.parts[p]}</g>'
        for p, s in sorted(shifts.items())) or "".join(d.parts.values()))
    again = stage.stage(CHAPTER, PLAN, DRAWINGS, SPOKEN, LOOK)
    assert again == tl
    for i in range(0, round(tl.seconds * FPS), 7):
        a, b = stage.frame(tl, DRAWINGS, i), stage.frame(again, DRAWINGS, i)
        assert a == b and a.startswith("<svg") and 'width="1920" height="1080"' in a


def test_overlapping_places_are_an_error_not_a_picture(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stage, "GUTTER", -0.5)  # a row whose cells overlap
    with pytest.raises(ValueError, match="overlap"):
        stage._layout(
            ["tag:a", "tag:b"],
            PLAN,
            DRAWINGS,
            {},
            {},
            {"tag:a": (0.0, 9.0), "tag:b": (0.0, 9.0)},
            instances={"tag:a": inst("tag", "a"), "tag:b": inst("tag", "b")},
        )


def test_a_value_leaves_with_its_beat(tl):
    for a in tl.tracks:
        for s, e, text in a.values:
            beat = next(CHAPTER.sentences[k].beat for k in range(len(tl.sentences)) if tl.sentences[k][0] <= s
                        and (k + 1 == len(tl.sentences) or s < tl.sentences[k + 1][0]))
            assert e == beat_out(tl, beat) or (e == float("inf") and beat_out(tl, beat) is None), (a.id, text)


def test_a_point_lights_its_member_until_its_sentence_ends(tl):
    table = actor(tl, "table")
    s, e, part, value = table.points[0]
    assert (part, value) == ("slot2", "2 keys") and e == pytest.approx(tl.sentences[4][1] + stage.FADE)
    assert {a.id: op for a, _, op in stage.scene(tl, s + 0.01)}["table"] == pytest.approx(1.0)


def test_a_second_arrival_sits_beside_the_first_in_its_part_in_order(tl):
    bee, guy = actor(tl, "tag:bee"), actor(tl, "tag:guy")
    first, second = [m for m in bee.moves if m.dock == "table.slot2"][0], guy.moves[-1]
    t = second.t1 + 0.01
    assert not stage._overlaps(stage.place(bee, t), stage.place(guy, t))
    assert second.b[1] > first.b[1]  # slot two is tall: they line up down it, the first on top


def test_one_member_alone_is_large_and_centred() -> None:
    places = stage._layout(["hasher"], PLAN, DRAWINGS, {}, {}, {"hasher": (0.0, 1.0)}, instances={"hasher": inst("hasher")})
    assert places is not None
    x, y, w, h = places["hasher"]
    assert h == pytest.approx(stage.HEIGHT * stage.SAFE[1], rel=0.02)  # no value: no room kept under it
    assert x + w / 2 == pytest.approx(stage.WIDTH / 2)


def _never_empty(tl, chapter):
    for (b, e) in tl.sentences:
        for t in np.linspace(b, e, 12):
            assert any(p > 0.99 for _, _, p in stage.scene(tl, t)) or any(
                stage.presence(a, t) > 0.99 for a in tl.tracks if a.kind != "link"), f"screen empty at {t:.2f} s under speech"


def test_the_screen_is_never_empty_while_the_narrator_speaks(tl: stage.Timeline) -> None:
    _never_empty(tl, CHAPTER)
    late = story.Chapter(1, ("one",), (  # the first change lands on the sentence's last word
        sentence("Here, at last, is a key called bee.", 0,
                 direction.Pose(inst("tag", "bee"), direction.PoseName("a"), "bee", cue=7)),
        sentence("It goes into slot two of the table.", 0,
                 direction.Move(inst("tag", "bee"), dock(inst("table"), "slot2"), cue=7)),))
    t2 = stage.stage(late, PLAN, DRAWINGS, [speak(s) for s in late.sentences], LOOK)
    _never_empty(t2, late)
    bee = actor(t2, "tag:bee")
    assert bee.enter + stage.ENTER <= t2.sentences[0][0] + 1e-9  # in full view as the first word is said


# Framing: what the camera may show ------------------------------------------------------------------

SLOTS = drawing("shelf", 320, 160, {f"slot{i}": (10 + 60 * i, 40, 50, 100) for i in range(5)})
CROWD_DRAWINGS = DRAWINGS | {"shelf": SLOTS}
CROWD_PLAN = story.Plan("t", "r", "x", "warm", {
    "tag": PLAN.cast["tag"], "hasher": PLAN.cast["hasher"],
    "shelf": story.Member("shelf", "five slots", tuple(SLOTS.nesting), ("a", "b"), "wide")}, {}, ())
CROWD = story.Chapter(1, ("one", "two"), (
    sentence("A shelf has five slots.", 0, direction.Pose(inst("shelf"), direction.PoseName("a"), cue=1)),
    sentence("A hasher sits above it.", 0, direction.Pose(inst("hasher"), direction.PoseName("a"), cue=1)),
    sentence("And a key called bee waits.", 0, direction.Pose(inst("tag", "bee"), direction.PoseName("a"), "bee", cue=4)),
    sentence("The hasher takes bee in at its hopper.", 0,
             direction.Move(inst("tag", "bee"), dock(inst("hasher"), "hopper"), cue=3)),
    sentence("Inside, bee turns into a number.", 0, direction.Pose(inst("tag", "bee"), direction.PoseName("b"), "2", cue=3)),
    sentence("The hopper is where it went in.", 0, direction.Light(inst("hasher"), direction.PartName("hopper"), "in", cue=1)),
    sentence("Then bee lands in slot two.", 1, direction.Move(inst("tag", "bee"), dock(inst("shelf"), "slot2"), cue=3)),
    sentence("Slot two now holds a key.", 1, direction.Light(inst("shelf"), direction.PartName("slot2"), "1 key", cue=1)),
    sentence("And bee is marked as filed there.", 1, direction.Pose(inst("tag", "bee"), direction.PoseName("a"), cue=1)),
))


def _framing_faults(tl, chapter, plan):
    """Frames where the camera is at rest and a member is cut by the frame's edge, or a member the
    sentence is about is not wholly in view. A wide host may be cut at its ends during a close shot."""
    faults = []
    for i in range(1, round(tl.seconds * FPS), 2):
        t = i / FPS
        cx, cy, z = stage.camera(tl, t)
        if any(abs(p - q) > 1e-6 for p, q in zip((cx, cy, z), stage.camera(tl, t - 1 / FPS))):
            continue  # a push in crosses whatever it leaves out; the rule is for the pictures it rests on
        vx, vy = stage.WIDTH / (2 * z), stage.HEIGHT / (2 * z)
        x0, y0, x1, y1 = cx - vx - 0.5, cy - vy - 0.5, cx + vx + 0.5, cy + vy + 0.5
        k = next((k for k, (a, b) in enumerate(tl.sentences) if a <= t <= b), None)
        about = {w for c in chapter.sentences[k].changes for w in stage._named(c)} if k is not None else set()
        for a, (x, y, w, h), _ in stage.scene(tl, t):
            inside = x >= x0 and y >= y0 and x + w <= x1 and y + h <= y1
            outside = x + w <= x0 or x >= x1 or y + h <= y0 or y >= y1
            ends = a.kind == "drawing" and plan.cast[a.member].size == "wide" and z > 1 and y >= y0 and y + h <= y1
            if not inside and not ends and (a.id in about or not outside):
                faults.append((round(t, 2), a.id, "about" if a.id in about else "cut", round(z, 2)))
    return faults


def test_a_view_never_cuts_a_member():
    tl = stage.stage(CROWD, CROWD_PLAN, CROWD_DRAWINGS, [speak(s) for s in CROWD.sentences], LOOK)
    assert _framing_faults(tl, CROWD, CROWD_PLAN) == []


def test_the_first_chapter_is_framed_whole(tl):
    assert _framing_faults(tl, CHAPTER, PLAN) == []


# A tag above a wide shelf has room around it: close enough, the shelf is wholly out of view.
LONE = story.Chapter(1, ("one",), (
    sentence("A shelf has five slots.", 0, direction.Pose(inst("shelf"), direction.PoseName("a"), cue=1)),
    sentence("A key called bee comes.", 0, direction.Pose(inst("tag", "bee"), direction.PoseName("a"), cue=3)),
    sentence("Its card holds the key.", 0, direction.Light(inst("tag", "bee"), direction.PartName("card"), cue=1)),
    sentence("The shelf waits.", 0, direction.Pose(inst("shelf"), direction.PoseName("b"), cue=1)),))


def test_a_close_shot_frames_its_whole_member_centred_and_cuts_nothing(monkeypatch):
    monkeypatch.setattr(stage, "CLOSE", 3.0)  # at the film's own limit this stage is too packed for any shot
    under = stage._arrange  # the tag above the shelf, not beside it, so there is room round it to come close
    monkeypatch.setattr(stage, "_arrange", lambda row, wide, nat, room, mode: under(row, wide, nat, room, "under"))
    tl = stage.stage(LONE, CROWD_PLAN, CROWD_DRAWINGS, [speak(s) for s in LONE.sentences], LOOK)
    shots = [(when, aim) for when, aim in tl.camera if aim[2] > 1]
    assert shots, "the lone tag gets its close shot"
    for when, (cx, cy, z) in shots:
        x, y, w, h = stage.place(actor(tl, "tag:bee"), when + stage.CAMERA)
        assert (cx, cy) == pytest.approx((x + w / 2, y + h / 2))  # centred on the member
        assert w * z <= stage.WIDTH * stage.SAFE[0] + 1e-6 and h * z <= stage.HEIGHT * stage.SAFE[1] + 1e-6  # with margin
    assert _framing_faults(tl, LONE, CROWD_PLAN) == []


def test_no_close_shot_on_a_member_that_already_fills_the_frame() -> None:
    one = story.Chapter(1, ("one",), (
        sentence("A hasher stands alone.", 0, direction.Pose(inst("hasher"), direction.PoseName("a"), cue=1)),
        sentence("Its hopper is at the top.", 0, direction.Light(inst("hasher"), direction.PartName("hopper"), cue=1)),))
    tl = stage.stage(one, PLAN, DRAWINGS, [speak(s) for s in one.sentences], LOOK)
    assert all(len(aim) == 3 and aim[2] == 1 for _, aim in tl.camera)


def test_the_film_ends_on_the_whole_stage():
    tl = stage.stage(CROWD, CROWD_PLAN, CROWD_DRAWINGS, [speak(s) for s in CROWD.sentences], LOOK)
    assert stage.camera(tl, tl.seconds - 1 / FPS) == pytest.approx((stage.WIDTH / 2, stage.HEIGHT / 2, 1.0))


def test_a_resting_member_is_never_smaller_than_an_icon():
    tl = stage.stage(CROWD, CROWD_PLAN, CROWD_DRAWINGS, [speak(s) for s in CROWD.sentences], LOOK)
    bee = actor(tl, "tag:bee")
    assert all(m.b[2] >= stage.DOCK_MIN - 1e-6 for m in bee.moves if m.dock)


def test_a_member_back_in_the_same_part_keeps_no_pile_room() -> None:
    again = story.Chapter(1, ("one",), (
        sentence("Bee goes into the hopper.", 0, direction.Move(inst("tag", "bee"), dock(inst("hasher"), "hopper"), cue=4)),
        sentence("Bee comes back home.", 0, direction.Move(inst("tag", "bee"), direction.Home(), cue=3)),
        sentence("Bee goes into the hopper again.", 0, direction.Move(inst("tag", "bee"), dock(inst("hasher"), "hopper"), cue=4)),))
    once = story.Chapter(1, ("one",), again.sentences[:2])
    size = lambda ch: actor(stage.stage(ch, PLAN, DRAWINGS, [speak(s) for s in ch.sentences], LOOK), "hasher").home[2]
    assert size(again) == pytest.approx(size(once))


def test_a_value_and_its_unit_share_one_thin_space():
    assert stage._thin("4 °C") == "4 °C" and stage._thin("about 8 bar") == "about 8 bar"
    assert stage._thin("2 keys") == "2 keys" and stage._thin("1000") == "1000"


def test_a_labelled_member_shows_its_value_in_its_label_never_on_a_pill():
    d = dataclasses.replace(DRAWINGS["tag"], label=("card", 10, 10, 80, 30))
    a = stage.Actor("tag", "tag", "drawing", (0, 0, 100, 150), 0.0, 9.0, values=((0.0, 9.0, "1000"),),
                    poses=((-1.0, "a", "a"),))
    for size in (600, 60):
        svg = stage._member(a, 1.0, (0, 0, size, size * 1.5), 1.0, d, LOOK, {})
        assert ">1000</text>" in svg and f'font-size="{stage.VALUE_FONT}"' not in svg


def test_sentences_start_on_whole_frames_and_later_sentences_are_shift_invariant():
    """Editing an earlier sentence's duration by a non-integer number of frames shifts every later
    sentence by an exact integer number of frames and leaves every later sentence's SVGs byte-equal
    (including poses, moves, points, values, links, and typed code)."""
    sp0 = [speak(s) for s in CHAPTER.sentences]
    tl0 = stage.stage(CHAPTER, PLAN, dict(DRAWINGS), sp0, LOOK)
    starts0 = [round(a * FPS) for a, _ in tl0.sentences]
    for a, _ in tl0.sentences:
        assert abs(a * FPS - round(a * FPS)) < 1e-9

    for extra_samples in (1397, 27961):  # +1.746 frames and +34.951 frames
        s0 = sp0[0]
        s0_edited = words.Spoken(np.pad(s0.samples, (0, extra_samples)), s0.starts, s0.ends)
        tl1 = stage.stage(CHAPTER, PLAN, dict(DRAWINGS), [s0_edited, *sp0[1:]], LOOK)
        starts1 = [round(a * FPS) for a, _ in tl1.sentences]
        shift = starts1[1] - starts0[1]
        assert shift > 0
        for k in range(1, len(CHAPTER.sentences)):
            assert starts1[k] - starts0[k] == shift
            if k + 1 < len(CHAPTER.sentences):
                a0, b0 = starts0[k], starts0[k + 1]
                a1, b1 = starts1[k], starts1[k + 1]
            else:
                a0 = starts0[k]
                a1 = starts1[k]
                span = round((tl0.sentences[k][1] - tl0.sentences[k][0] + stage.HOLD) * FPS)
                b0, b1 = a0 + span, a1 + span
            assert (b0 - a0) == (b1 - a1)
            svgs0 = [stage.frame(tl0, DRAWINGS, i) for i in range(a0, b0)]
            svgs1 = [stage.frame(tl1, DRAWINGS, i) for i in range(a1, b1)]
            assert svgs0 == svgs1, f"sentence {k} differed for extra_samples={extra_samples}"


def test_snap_is_nearest_frame_and_translation_invariant():
    """A2: _snap rounds to the nearest frame (<= 0.5/FPS) and is strictly translation-invariant
    across integer-frame shifts, including exact .5 half-frame boundaries."""
    for base_f in range(0, 200):
        for frac in (0.0, 0.25, 0.499, 0.5, 0.501, 0.75):
            t = (base_f + frac) / FPS
            snapped = stage._snap(t)
            assert abs(snapped * FPS - round(snapped * FPS)) < 1e-9
            assert abs(snapped - t) <= 0.5 / FPS + 1e-9
            for shift in (1, 2, 7):
                assert abs(stage._snap(t + shift / FPS) - (snapped + shift / FPS)) < 1e-9


def test_a1_fade_windows_preserve_selection_colour_value_and_reach_without_zero_op_ghosts():
    """A1: restore exact 248b121 selection, numbered-part accent colour, _part_words value timing,
    and _reach bounds across (s - FADE, e + FADE), omitting only zero-opacity ghost SVG elements."""
    # 1. _reach includes value pill during (s - FADE, e + FADE) even when _window == 0
    d_tag = DRAWINGS["tag"]
    a_val = stage.Actor("tag", "tag", "drawing", (0, 0, 600, 300), 0.0, 10.0,
                        values=((2.0, 3.0, "hello"),), poses=((-1.0, "a", "a"),))
    r_before = stage._reach(a_val, 1.8, (0, 0, 600, 300), d_tag)
    r_after = stage._reach(a_val, 3.2, (0, 0, 600, 300), d_tag)
    r_far = stage._reach(a_val, 1.0, (0, 0, 600, 300), d_tag)
    assert r_before[3] > r_far[3] and r_after[3] > r_far[3]
    # Yet _member must not emit a zero-opacity ghost pill at t=1.8 or t=3.2
    svg_val = stage._member(a_val, 1.8, (0, 0, 600, 300), 1.0, d_tag, LOOK, {})
    assert 'opacity="0.000"' not in svg_val

    # 2. Numbered part keeps accent colour during (s - FADE, e + FADE), without zero-opacity <g>
    d_num = dataclasses.replace(
        d_tag,
        parts={"": '<g data-part="bucket_1"/><g data-part="bucket_2"/>',
               "bucket_1": '<rect x="0" y="0" width="40" height="40"/>',
               "bucket_2": '<rect x="60" y="0" width="40" height="40"/>'},
        pivots={"": (50.0, 20.0), "bucket_1": (20.0, 20.0), "bucket_2": (80.0, 20.0)},
        nesting={"bucket_1": "", "bucket_2": ""},
    )
    a_num = stage.Actor("bins", "bins", "drawing", (0, 0, 200, 100), 0.0, 10.0,
                        points=((2.0, 3.0, "bucket_1", ""),), poses=((-1.0, "a", "a"),))
    for t_check in (1.8, 3.2):
        svg_num = stage._member(a_num, t_check, (0, 0, 200, 100), 1.0, d_num, LOOK, {})
        assert f'fill="{LOOK.colours["accent"]}"' in svg_num
        assert 'opacity="0.000"' not in svg_num

    # 3. _part_words replaces an earlier value at s - FADE < t (not s < t), without zero-opacity pill
    a_rep = stage.Actor("bins", "bins", "drawing", (0, 0, 200, 100), 0.0, 10.0,
                        points=((0.5, 1.5, "bucket_1", "old"), (2.0, 3.0, "bucket_1", "new")),
                        poses=((-1.0, "a", "a"),))
    pw = stage._part_words(a_rep, 1.8, d_num)
    assert pw == [("bucket_1", "new", 0.0)]
    svg_rep = stage._member(a_rep, 1.8, (0, 0, 200, 100), 1.0, d_num, LOOK, {})
    assert ">old</text>" not in svg_rep and ">new</text>" not in svg_rep and 'opacity="0.000"' not in svg_rep


def test_a1_snap_off_matches_step1_figure_ways_and_emits_no_zero_op_ghosts(monkeypatch):
    """With _snap disabled, figure test_ways films match the motion-default pins, and
    _member never emits a point overlay when its point window is identically zero."""
    import test_ways as tw

    monkeypatch.setattr(stage, "_snap", lambda t: t)
    # Re-pinned with test_ways.BEFORE's HASH and TCP for the 0.5.0 figure defaults: update both together.
    assert tw.digest("HASH") == "86899d8013f175ab"
    assert tw.digest("TCP") == "20260a546d89edb3"
    # Verify on a stage actor with an expired point (t in [e, e + FADE)) that no overlay <g> is emitted
    d_tag = DRAWINGS["tag"]
    a = stage.Actor("tag", "tag", "drawing", (0, 0, 100, 150), 0.0, 9.0,
                    points=((1.0, 2.0, next(iter(d_tag.nesting)), ""),), poses=((-1.0, "a", "a"),))
    svg = stage._member(a, 2.1, (0, 0, 100, 150), 1.0, d_tag, LOOK, {})
    assert 'opacity="0.000"' not in svg


def test_camera_exits_split_on_exact_cut_frame():
    """Brief 27 #6 (review 26 finding 2): leaving a split cuts to whole stage on the cut frame itself,
    never holding an extra visible split frame on a frame-aligned exit."""
    split = ((480.0, 540.0, 2.0), (1440.0, 540.0, 2.0))
    home = (stage.WIDTH / 2, stage.HEIGHT / 2, 1.0)
    tl = stage.Timeline(
        seconds=10.0,
        sentences=(),
        keys=(),
        look=LOOK,
        tracks=(),
        camera=((187 / FPS, split), (251 / FPS, home)),
    )
    assert stage.camera(tl, 250 / FPS) == split
    assert stage.camera(tl, 251 / FPS) == home


def test_double_hyphen_instance_name_is_omitted_from_actors_as_at_base():
    """Old base bug kept on purpose: an instance name holding `--` is omitted from drawn and actors."""
    ch = story.Chapter(1, ("one",), (
        sentence("Two things link.", 0, direction.Link(inst("tag", "a--b"), inst("table"))),
    ))
    got = stage.stage(ch, PLAN, DRAWINGS, [speak(ch.sentences[0])], LOOK)
    ids = [a.id for a in got.tracks if a.kind != "link"]
    assert ids == ["table"]


def test_mark_written_spelling_kept_in_stage_rests_label():
    ch = story.Chapter(1, ("one",), (
        sentence("Mark line one.", 0, direction.Mark(inst("find"), 1, "01")),
    ))
    got = stage.stage(ch, PLAN, DRAWINGS, [speak(ch.sentences[0])], LOOK)
    assert got.rests[0][3][1] == "find.01"


def test_hidden_typed_fields_do_not_change_repr_or_equality():
    m1 = stage.Move(0.0, 1.0, (0.0, 0.0, 10.0), (1.0, 1.0, 10.0), "table.slot2")
    m2 = stage.Move(0.0, 1.0, (0.0, 0.0, 10.0), (1.0, 1.0, 10.0), "table.slot2", dock(inst("table"), "slot2"))
    assert m1 == m2 and repr(m1) == repr(m2) and "dock_to" not in repr(m2)
    a1 = stage.Actor("tag:guy", "tag", "drawing", (0, 0, 10, 10), 0.0, 1.0)
    a2 = stage.Actor("tag:guy", "tag", "drawing", (0, 0, 10, 10), 0.0, 1.0, name="guy")
    assert a1 == a2 and repr(a1) == repr(a2) and "name=" not in repr(a2)

