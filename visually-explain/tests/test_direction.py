"""Typed directions: every kind built by the reader and written back to notation."""
from __future__ import annotations

from pathlib import Path
from typing import NoReturn

import pytest

from film import direction, story
from film.direction import (
    Colour,
    DiagramId,
    Dim,
    Direction,
    Draw,
    Exit,
    Hide,
    Hold,
    Home,
    InstanceName,
    Light,
    LightInDiagram,
    Link,
    Mark,
    MemberId,
    Move,
    MoveInDiagram,
    PartName,
    PlaceName,
    Pose,
    PoseName,
    Show,
    Target,
    Tint,
    Type,
    Write,
    written,
)
from test_figure import HASH_PLAN as FIGURE_PLAN
from test_story import CODE_PLAN

HASHING_SVG = (Path(__file__).parent / "fixtures" / "figures" / "hashing.svg").read_text()


def _fail(why: str) -> NoReturn:
    raise AssertionError(why)


def test_story_change_is_gone() -> None:
    assert not hasattr(story, "Change")
    assert direction.written is written


def test_instance_and_dock_strings() -> None:
    card = InstanceName(MemberId("card"))
    ant = InstanceName(MemberId("card"), "ant")
    table = InstanceName(MemberId("table"))
    assert str(card) == "card"
    assert str(ant) == "card:ant"
    assert str(Target(table)) == "table"
    assert str(Target(table, PartName("slot2"))) == "table.slot2"


@pytest.mark.parametrize(
    "line, expected",
    [
        ("tag.slide", Pose(InstanceName(MemberId("tag")), PoseName("slide"))),
        ("tag:guy.rest (bee)", Pose(InstanceName(MemberId("tag"), "guy"), PoseName("rest"), "bee")),
        ("table.slot2", Light(InstanceName(MemberId("table")), PartName("slot2"))),
        ("table.slot2 (bee)", Light(InstanceName(MemberId("table")), PartName("slot2"), "bee")),
        ("tag -> table.slot2", Move(InstanceName(MemberId("tag")), Target(InstanceName(MemberId("table")), PartName("slot2")))),
        ("tag:guy -> table", Move(InstanceName(MemberId("tag"), "guy"), Target(InstanceName(MemberId("table"))))),
        ("tag -> home", Move(InstanceName(MemberId("tag")), Home())),
        ("tag -- table", Link(InstanceName(MemberId("tag")), InstanceName(MemberId("table")))),
        ("tag:guy.exit", Exit(InstanceName(MemberId("tag"), "guy"))),
        ("find.type 1-3", Type(InstanceName(MemberId("find")), 1, 3, "1-3")),
        ("find.type 2", Type(InstanceName(MemberId("find")), 2, 2, "2")),
        ("find.mark 2", Mark(InstanceName(MemberId("find")), 2, "2")),
        ("find.mark 01", Mark(InstanceName(MemberId("find")), 1, "01")),
        ("hold", Hold()),
    ],
)
def test_stage_directions_parse_and_round_trip(line: str, expected: Direction) -> None:
    plan = story.parse_plan(CODE_PLAN, 1)
    got = story._change(line, plan, ("one", "two"), _fail)
    assert got == expected
    assert written(got) == line


@pytest.mark.parametrize(
    "line, expected",
    [
        ("hashing.show sum, mod", Show(DiagramId("hashing"), (PartName("sum"), PartName("mod")))),
        ("hashing.hide sum slowly", Hide(DiagramId("hashing"), (PartName("sum"),), slow=True)),
        ("hashing.quiet func_label", Dim(DiagramId("hashing"), (PartName("func_label"),))),
        ("hashing.look func, key", LightInDiagram(DiagramId("hashing"), (PartName("func"), PartName("key")))),
        ("hashing.draw in_arrow, out_arrow slowly", Draw(DiagramId("hashing"), (PartName("in_arrow"), PartName("out_arrow")), slow=True)),
        ("hashing.move key -> in_slot0 slowly", MoveInDiagram(DiagramId("hashing"), PartName("key"), PlaceName("in_slot0"), slow=True)),
        ("hashing.move key -> home", MoveInDiagram(DiagramId("hashing"), PartName("key"), Home())),
        ("hashing.tint slot0 accent", Tint(DiagramId("hashing"), PartName("slot0"), Colour("accent"))),
        ("hashing.write sum (50)", Write(DiagramId("hashing"), PartName("sum"), "50")),
    ],
)
def test_diagram_directions_parse_and_round_trip(line: str, expected: Direction) -> None:
    plan = story.parse_plan(FIGURE_PLAN, 1, {"hashing": HASHING_SVG})
    got = story._change(line, plan, ("one", "two"), _fail)
    assert got == expected
    assert written(got) == line
