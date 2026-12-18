"""A direction: the line under a sentence that says what happens on screen while it is said.

The closed list of kinds, one type each, holding only its own typed fields. The reader (story.py,
and figure.py for a diagram's directions) fills these once from the text; nothing after the reader
tests a verb as a string or splits a name. Every place that asks "which kind?" is a `match` on
`Direction` that ends in `case _ as never: assert_never(never)`, so a new kind is a type error in
every one of them until it is handled.

Words are the glossary's. Where today's notation spells a verb differently, the type says so:
`Light` is written `id.part` (the code used to call it "point"), `Dim` is written `quiet`, and
`LightInDiagram` is written `look`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import NewType, assert_never, override

MemberId = NewType("MemberId", str)    # a cast member's id as the plan declares it: a drawing, a window or a code block
DiagramId = NewType("DiagramId", str)  # a diagram's id as the plan declares it
PoseName = NewType("PoseName", str)    # a pose of a drawing
PartName = NewType("PartName", str)    # a part of a drawing, of a window or of a diagram
PlaceName = NewType("PlaceName", str)  # a place in a diagram that a part can move to
Colour = NewType("Colour", str)        # a colour of the film, by name

type Cue = int | None  # the index of the word of its sentence a direction lands on; None starts with the sentence


@dataclass(frozen=True)
class InstanceName:
    """A member on the stage as a direction names it: `card`, or `card:ant` for a named second instance."""
    member: MemberId
    name: str | None = None

    @override
    def __str__(self) -> str:
        return self.member if self.name is None else f"{self.member}:{self.name}"


@dataclass(frozen=True)
class Home:
    """Where a moved thing came from: `-> home`."""


@dataclass(frozen=True)
class Target:
    """Where a member moves to: another instance, or one of its parts (`table.slot2`)."""
    host: InstanceName
    part: PartName | None = None

    @override
    def __str__(self) -> str:
        return str(self.host) if self.part is None else f"{self.host}.{self.part}"


# On the stage -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Pose:
    """`id.pose` or `id.pose (value)`: the member takes a pose, with a short text it shows."""
    who: InstanceName
    pose: PoseName
    value: str = ""
    cue: Cue = None


@dataclass(frozen=True)
class Light:
    """`id.part` or `id.part (value)`: one part of the member is lit and the rest of it dimmed."""
    who: InstanceName
    part: PartName
    value: str = ""
    cue: Cue = None


@dataclass(frozen=True)
class Move:
    """`id -> other.part`, `id -> other` or `id -> home`."""
    who: InstanceName
    to: Target | Home
    cue: Cue = None


@dataclass(frozen=True)
class Link:
    """`a -- b`: a line between two instances."""
    who: InstanceName
    other: InstanceName
    cue: Cue = None


@dataclass(frozen=True)
class Exit:
    """`id.exit`: the instance leaves the stage."""
    who: InstanceName
    cue: Cue = None


@dataclass(frozen=True)
class Type:
    """`code.type 1-3`: lines of a code block are typed out. `written` is the range as the text has it."""
    who: InstanceName
    first: int
    last: int
    written: str
    cue: Cue = None


@dataclass(frozen=True)
class Mark:
    """`code.mark 2`: one line of a code block is marked. `written` is the line number as the text has it."""
    who: InstanceName
    line: int
    written: str
    cue: Cue = None


@dataclass(frozen=True)
class Hold:
    """`hold`: the picture is kept still."""
    cue: Cue = None


# In a diagram -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Show:
    diagram: DiagramId
    parts: tuple[PartName, ...]
    cue: Cue = None
    slow: bool = False


@dataclass(frozen=True)
class Hide:
    diagram: DiagramId
    parts: tuple[PartName, ...]
    cue: Cue = None
    slow: bool = False


@dataclass(frozen=True)
class Dim:
    """Written `quiet`."""
    diagram: DiagramId
    parts: tuple[PartName, ...]
    cue: Cue = None
    slow: bool = False


@dataclass(frozen=True)
class LightInDiagram:
    """Written `look`: these parts of the diagram are lit and the rest dimmed."""
    diagram: DiagramId
    parts: tuple[PartName, ...]
    cue: Cue = None
    slow: bool = False


@dataclass(frozen=True)
class Draw:
    diagram: DiagramId
    parts: tuple[PartName, ...]
    cue: Cue = None
    slow: bool = False


@dataclass(frozen=True)
class MoveInDiagram:
    diagram: DiagramId
    part: PartName
    to: PlaceName | Home
    cue: Cue = None
    slow: bool = False
    peers: tuple[tuple[PartName, PlaceName | Home], ...] = ()


@dataclass(frozen=True)
class Tint:
    diagram: DiagramId
    part: PartName
    colour: Colour
    cue: Cue = None
    slow: bool = False


@dataclass(frozen=True)
class Write:
    diagram: DiagramId
    part: PartName
    text: str
    cue: Cue = None
    slow: bool = False


@dataclass(frozen=True)
class SceneCue:
    """Written `id.cue name` (or `id.cue a, b`): named timing cue(s) for a procedural Python scene."""
    diagram: DiagramId
    names: tuple[PartName, ...]
    cue: Cue = None


type OnStage = Pose | Light | Move | Link | Exit | Type | Mark | Hold
type InDiagram = Show | Hide | Dim | LightInDiagram | Draw | MoveInDiagram | Tint | Write | SceneCue
type Direction = Pose | Light | Move | Link | Exit | Type | Mark | Hold | Show | Hide | Dim | LightInDiagram | Draw | MoveInDiagram | Tint | Write | SceneCue


def written(d: Direction) -> str:
    """The direction as today's chapter notation spells it (without leading `> ` or `@cue`).

    For output only (prompts, notes, log lines, manifests); never branch on the returned string.
    """
    match d:
        case Pose(who=who, pose=pose, value=value):
            return f"{who}.{pose} ({value})" if value else f"{who}.{pose}"
        case Light(who=who, part=part, value=value):
            return f"{who}.{part} ({value})" if value else f"{who}.{part}"
        case Move(who=who, to=to):
            match to:
                case Home():
                    dest = "home"
                case Target():
                    dest = str(to)
                case _ as never:
                    assert_never(never)
            return f"{who} -> {dest}"
        case Link(who=who, other=other):
            return f"{who} -- {other}"
        case Exit(who=who):
            return f"{who}.exit"
        case Type(who=who, written=text):
            return f"{who}.type {text}"
        case Mark(who=who, written=text):
            return f"{who}.mark {text}"
        case Hold():
            return "hold"
        case Show(diagram=diagram, parts=parts, slow=slow):
            return f"{diagram}.show {', '.join(parts)}{' slowly' if slow else ''}"
        case Hide(diagram=diagram, parts=parts, slow=slow):
            return f"{diagram}.hide {', '.join(parts)}{' slowly' if slow else ''}"
        case Dim(diagram=diagram, parts=parts, slow=slow):
            return f"{diagram}.quiet {', '.join(parts)}{' slowly' if slow else ''}"
        case LightInDiagram(diagram=diagram, parts=parts, slow=slow):
            return f"{diagram}.look {', '.join(parts)}{' slowly' if slow else ''}"
        case Draw(diagram=diagram, parts=parts, slow=slow):
            return f"{diagram}.draw {', '.join(parts)}{' slowly' if slow else ''}"
        case MoveInDiagram(diagram=diagram, part=part, to=to, slow=slow, peers=peers):
            match to:
                case Home():
                    dest = "home"
                case str():
                    dest = to
                case _ as never:
                    assert_never(never)
            rest = ""
            for p, w in peers:
                match w:
                    case Home():
                        target = "home"
                    case str():
                        target = w
                    case _ as never:
                        assert_never(never)
                rest += f", {p} -> {target}"
            return f"{diagram}.move {part} -> {dest}{rest}{' slowly' if slow else ''}"
        case Tint(diagram=diagram, part=part, colour=colour, slow=slow):
            return f"{diagram}.tint {part} {colour}{' slowly' if slow else ''}"
        case Write(diagram=diagram, part=part, text=text, slow=slow):
            return f"{diagram}.write {part} ({text}){' slowly' if slow else ''}"
        case SceneCue(diagram=diagram, names=names):
            return f"{diagram}.cue {', '.join(names)}"
        case _ as never:
            assert_never(never)
