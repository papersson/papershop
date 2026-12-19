"""The scorecard: lint's findings and a few measured numbers, sorted into eight dimensions in the owner's order of
importance, so a polishing round can be told better, same or worse in one look (DESIGN.md, "The scorecard").

No model is asked anything. Every rule of `lint` and `checked` is placed in exactly one dimension (RULES, tested);
a number is added only where a dimension has something countable from the film's texts and timeline that no rule
counts. Each dimension also says what it does not see, so a clean line is not read as a good film."""
from __future__ import annotations

import json
import math
import re
import sys
from collections.abc import Callable, Iterator, Mapping, Set as AbstractSet
from pathlib import Path
from typing import NotRequired, TypedDict, assert_never, overload

from . import checked, lint, story
from .direction import (
    Dim,
    Direction,
    Draw,
    Exit,
    Hide,
    Hold,
    Home,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    Pose,
    SceneCue,
    Show,
    Target,
    Tint,
    Type,
    Write,
)
from .figure import content, text_box, visible
from .pictures import figure as runtime
from .pictures import stage
from .pictures.stage import FPS

DIMENSIONS = {  # name: what it does not see
    "eye": "whether the eye lands on the thing the words are about: judged by pairs, not measured here",
    "sync": "whether a label sits on its thing, or a picture means what is said: judged, not measured",
    "voice": "whether a word is plain to this audience, or a sentence sounds spoken: judged by listening",
    "breath": "whether a rest falls after a point, not just anywhere: judged by watching",
    "picture": "whether each idea has a picture built for it, and which explains better: judged by pairs, not measured",
    "real": "whether a name is a stand-in: the possible stand-ins listed are only texts shaped like one (item 2, "
            "Doc-1), for the eye, never counted; others (Widget 2, Lorem ipsum) are missed: judged by reading",
    "clean": "whether each thing on screen is needed by its sentence, outside figures: judged by looking",
    "look": "whether it looks made, colour and composition: judged by pairs, not measured",
}

RULES = {  # a finding's rule: (dimension, why there)
    "read": ("eye", "the part pointed at is not lit in view long enough to find"),
    "moves": ("eye", "the camera moves more than once a sentence: two places to look"),
    "swerve": ("eye", "the camera heads one way and turns: the eye is sent wrong"),
    "back": ("eye", "out and straight back: a look away for nothing"),
    "arrives": ("eye", "something arrives while the camera moves: two changes at once"),
    "held": ("eye", "members move under a held close view: the eye is pulled off"),
    "glide": ("eye", "a member glides under the close shot mid-sentence"),
    "movers": ("eye", "two things move at once far apart"),
    "attention": ("eye", "ambient background motion, distant multi-zone motion, redundant chrome, or excessive text competes for attention"),
    "referent_sync": ("sync", "a named on-screen entity stayed dimmed past +150 ms or competing peers stayed un-dimmed"),
    "close": ("sync", "the close shot leaves before its sentence ends"),
    "early": ("sync", "the camera goes to a member before it arrives"),
    "overrun": ("sync", "a change finishes after its sentence"),
    "late": ("sync", "a change lands too late in its sentence"),
    "still": ("sync", "the picture stands still while the words move on"),
    "term": ("sync", "a term is shown before it is said: picture ahead of words (said early, the parser refuses)"),
    "unseen": ("sync", "a window's labels count as terms shown before they are said"),
    "repeat": ("voice", "the narration says the same words again"),
    "rate": ("breath", "the narration is rushed overall"),
    "stretch": ("breath", "fifteen words in a row are rushed"),
    "rests": ("breath", "too few breaths or rests between sentences"),
    "dead": ("breath", "a rest too long, with nothing said or moving"),
    "busy": ("eye", "something moves in too much of the chapter: the eye is pulled around"),
    "length": ("breath", "too short for its minutes: no time to digest"),
    "words": ("breath", "chapter word count outside the voice's minute range"),
    "empty": ("picture", "nothing on screen while the narrator speaks"),
    "lit_hidden_part": ("picture", "a sentence points at a part that is hidden or absent at that moment"),
    "hidden_target": ("picture", "a sentence moves or links to a part or member that is hidden or absent at that moment"),
    "lit_empty_label": ("picture", "a sentence points at a member's label while it carries no words"),
    "unsaid": ("eye", "under `strong`, the sentence names what is held back: its directions miss what it is about"),
    "crowded": ("clean", "a figure keeps what earlier sentences built at full strength"),
    "small": ("look", "a window's type too small while it is read"),
    "tiny": ("look", "a member or words too small for a phone"),
    "unreadable_text": ("look", "a member's words could not fit at the 48 px floor and were laid out smaller"),
    "piled": ("look", "members rest on top of each other"),
    "fill": ("look", "the picture does not fill the frame"),
    "manner": ("look", "a drawing made for another look's manner"),
    "figure": ("look", "a figure's moment: texts crossing, letters covered, words out of frame"),
}

STAND_IN = re.compile(  # "item 2", "Doc1", "Item-2", "node_3", "part #3", "item one", "Thing A"; not "Items", "a record I"
    r"\b(?i:item|doc|document|part|thing|object|element|entry|record|node|example|sample)"
    r"(?:[\s_-]?#?\d+|[\s_-](?i:one|two|three|four|five|six|seven|eight|nine|ten)|[\s_-]#?[A-H])\b")


DimCard = TypedDict(
    "DimCard",
    {
        "hard": int,
        "numbers": dict[str, float | None],
        "findings": list[Mapping[str, object]],
        "possible stand-ins": NotRequired[list[str]],
    },
)
MadeWith = TypedDict(
    "MadeWith",
    {
        "rules": dict[str, str],
        "numbers": dict[str, list[str | float]],
    },
)
Card = TypedDict(
    "Card",
    {
        "film": str,
        "made with": MadeWith,
        "chapter": int | None,
        "dimensions": dict[str, DimCard],
        "shown": dict[str, int],
        "ids": list[str],
        "without added": NotRequired[dict[str, float]],
        "cut": NotRequired[str],
        "added": NotRequired[list[str]],
        "history": NotRequired[list[dict[str, object]]],
    },
)


def _figure_lit(
    s: lint.Seen,
    t: float,
    added: AbstractSet[str] = frozenset(),
    had: AbstractSet[str] = frozenset(),
) -> int:
    """A figure's innermost parts at full strength at t, as `pictures.figure.draw` draws them: shown, not quiet,
    drawn, and lit by a look or under none; a figure counts only while it covers the frame. A part named as added on
    request (`--added`), or inside one and not in `had` (the film before), is left out."""
    if not isinstance(s.tl, runtime.Timeline):
        return 0
    figs, tracks, n = dict(s.tl.figures), dict(s.tl.tracks_of), 0
    for o in s.tl.overlays:
        if o.kind != "figure" or o.alpha(t) < 0.999:
            continue
        fig, mo = figs[o.what], runtime.moment(figs[o.what], tracks[o.what], t)
        strength = {q: mo.shown[q] * mo.level[q] for q in fig.parts}
        held = 1 - (1 - s.tl.look.quiet) * mo.look if mo.look > 0 and mo.lit else 1.0
        outer = {a.get("id") for node in fig.parts.values() for a in node.ancestors()}
        for p, node in fig.parts.items():
            if p not in outer and p not in added and (p in had or not {a.get("id") for a in node.ancestors()} & added):
                v = visible(fig, node, strength) * mo.drawn.get(p, 1.0)
                n += int(float(v) * (1.0 if any(a.get("id") in mo.lit for a in [node, *node.ancestors()]) else held) >= checked.FULL)
    return n


def most_lit(
    seens: list[lint.Seen],
    added: AbstractSet[str] = frozenset(),
    had: AbstractSet[str] = frozenset(),
) -> float:
    """The most things at full strength at once in any sentence, stage members and a figure's innermost parts
    (`_figure_lit`), as a viewer glancing mid-sentence sees them: the median of five moments from 30 to 90 % of
    it (as `checked.crowded`), so the frames before its light lands on its word do not count. What is named in
    `added` is not counted."""
    def lit(s: lint.Seen, t: float) -> int:
        on_stage = 0 if s.covered(t) else sum(op >= checked.FULL for a, _, op in stage.scene(s.tl, t)
                                              if a.kind != "link" and a.member not in added)
        return on_stage + _figure_lit(s, t, added, had)
    return max((sorted(lit(s, s0 + u * (s1 - s0)) for u in (0.3, 0.45, 0.6, 0.75, 0.9))[2]
                for s in seens for s0, s1 in s.tl.sentences), default=0)


def longest_sentence(seens: list[lint.Seen]) -> float:
    """In words as they are spoken: split on white space ("www.example.com" and "doesn't" are one each)."""
    return max((len(x.text.split()) for s in seens for x in s.ch.sentences), default=0)


def _figure_texts(s: lint.Seen) -> Iterator[tuple[str, float, bool]]:
    """(words, px on the frame) of every text a figure of this chapter ever shows: drawn shown, or brought in by a
    show, and what a write puts in one; and whether a sentence brought it (a value) rather than the drawing."""
    shows: set[tuple[str, str]] = set()
    writes: list[Write] = []
    for x in s.ch.sentences:
        for c in x.changes:
            match c:
                case Show(diagram=diagram, parts=parts):
                    for p in parts:
                        shows.add((diagram, p))
                case Write():
                    writes.append(c)
                case (
                    Pose() | Light() | Move() | Link() | Exit() | Type() | Mark() | Hold()
                    | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | SceneCue()
                ):
                    pass
                case _ as never:
                    assert_never(never)
    if not isinstance(s.tl, runtime.Timeline):
        return
    for fid, fig in s.tl.figures:
        for n in fig.texts:
            ids = [a.get("id") for a in [n, *n.ancestors()]]
            if all(i not in fig.hidden or (fid, i) in shows for i in ids):
                yield content(n), text_box(n, fig.matrix[n])[1], any(i in fig.hidden for i in ids)
            for w in writes:
                if w.diagram == fid and w.part in ids:
                    yield w.text, text_box(n, fig.matrix[n], w.text)[1], True


def rest_per_minute(seens: list[lint.Seen]) -> float:
    """Seconds without a sentence being spoken, per minute of film."""
    length = sum(s.tl.seconds for s in seens)
    said = sum(b - a for s in seens for a, b in s.tl.sentences)
    return round(60 * (length - said) / length, 2) if length else 0.0


def _only(c: Direction, added: AbstractSet[str]) -> bool:
    """A change only about what is named in `added`: every thing it touches is named, the members of a stage change
    (a link's or a move's other end too) or a figure's parts (`dns.draw from_root`); one that also touches another
    (`dns.look root, from_root`, `> new -- old`) still counts."""
    match c:
        case Pose(who=who) | Light(who=who) | Exit(who=who) | Type(who=who) | Mark(who=who):
            return who.member in added
        case Move(who=who, to=to):
            match to:
                case Home():
                    return who.member in added
                case Target(host=host):
                    return {who.member, host.member} <= added
                case _ as never:
                    assert_never(never)
        case Link(who=who, other=other):
            return {who.member, other.member} <= added
        case Hold():
            return False
        case (
            Show(diagram=diagram, parts=parts)
            | Hide(diagram=diagram, parts=parts)
            | Dim(diagram=diagram, parts=parts)
            | LightInDiagram(diagram=diagram, parts=parts)
            | Draw(diagram=diagram, parts=parts)
        ):
            return diagram in added or (bool(parts) and set(parts) <= added)
        case MoveInDiagram(diagram=diagram, part=part, to=to, peers=peers):
            named = {str(p) for p, _ in ((part, to), *peers)}
            for _, target in ((part, to), *peers):
                match target:
                    case Home():
                        named.add("home")
                    case str():
                        named.add(target)
                    case _ as never:
                        assert_never(never)
            return diagram in added or named <= added
        case Tint(diagram=diagram, part=part) | Write(diagram=diagram, part=part):
            return diagram in added or part in added
        case SceneCue(diagram=diagram, names=names):
            return diagram in added or (bool(names) and set(names) <= added)
        case _ as never:
            assert_never(never)


def _is_hold(d: Direction) -> bool:
    match d:
        case Hold():
            return True
        case (
            Pose() | Light() | Move() | Link() | Exit() | Type() | Mark()
            | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue()
        ):
            return False
        case _ as never:
            assert_never(never)


def _stage_value(d: Direction) -> str:
    match d:
        case Pose(value=value) | Light(value=value):
            return value
        case (
            Move() | Link() | Exit() | Type() | Mark() | Hold()
            | Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue()
        ):
            return ""
        case _ as never:
            assert_never(never)


def _shown_things(d: Direction) -> tuple[str, ...]:
    match d:
        case Light(who=who, part=part):
            return (f"{who}.{part}",)
        case (
            Show(diagram=diagram, parts=parts)
            | Hide(diagram=diagram, parts=parts)
            | Dim(diagram=diagram, parts=parts)
            | LightInDiagram(diagram=diagram, parts=parts)
            | Draw(diagram=diagram, parts=parts)
        ):
            return tuple(f"{diagram}.{p}" for p in parts)
        case SceneCue(diagram=diagram, names=names):
            return tuple(f"{diagram}.{p}" for p in names)
        case MoveInDiagram(diagram=diagram, part=part, to=to, peers=peers):
            named: list[str] = []
            for p, target in ((part, to), *peers):
                named.append(f"{diagram}.{p}")
                match target:
                    case Home():
                        pass
                    case str():
                        named.append(f"{diagram}.{target}")
                    case _ as never:
                        assert_never(never)
            return tuple(named)
        case Write(diagram=diagram, part=part):
            return (f"{diagram}.{part}",)
        case Pose() | Move() | Link() | Exit() | Type() | Mark() | Hold() | Tint():
            return ()
        case _ as never:
            assert_never(never)


def busiest_ten(
    seens: list[lint.Seen],
    added: AbstractSet[str] = frozenset(),
    had: AbstractSet[str] = frozenset(),
) -> float:
    """The most changes (`>` lines but holds) that land within any ten seconds, at their words; a change only about
    what is named in `added` (`_only`) is not counted."""
    at = sorted(s.start + a + (s.spoken[k].starts[c.cue] if s.spoken is not None and s.spoken and c.cue is not None else 0.0)
                for s in seens for k, (a, _) in enumerate(s.tl.sentences) for c in s.ch.sentences[k].changes
                if not _is_hold(c) and not _only(c, added))
    return max((sum(t <= u < t + 10 for u in at) for t in at), default=0)


def _texts(seens: list[lint.Seen]) -> Iterator[str]:
    """Every text the film shows: the stage's frames every half second, values, cards, and figures' texts."""
    for s in seens:
        for i in range(0, round(s.tl.seconds * FPS), FPS // 2):
            if not s.covered(i / FPS):
                yield from (str(x[0]) for x in s.frame(i)[0])
        yield from (v for x in s.ch.sentences for c in x.changes if (v := _stage_value(c)))
        yield from (line for _, line in s.ch.cards)
        yield from (words for words, _, _ in _figure_texts(s))


def values(seens: list[lint.Seen]) -> set[str]:
    """The texts a sentence brings onto the screen, the same whoever shows them: a stage member's value, a figure's
    write, or a figure's text hidden until a show brings it; counted once each, whoever shows them."""
    return {v for s in seens for x in s.ch.sentences for c in x.changes if (v := _stage_value(c))} | \
        {words for s in seens for words, _, brought in _figure_texts(s) if brought}


def stand_ins(seens: list[lint.Seen]) -> list[str]:
    """Texts on screen shaped like a stand-in ("item 2"): candidates for the polisher's eye, never a verdict, since
    a real name can have that shape (Node 2 of a Raft cluster) and a stand-in can lack it (Widget 2)."""
    return sorted({m.group(0) for x in _texts(seens) for m in STAND_IN.finditer(x)})


def smallest_text(seens: list[lint.Seen]) -> float | None:
    """The smallest words on the stage's frames every half second, in px at 1080p, a window's own type aside; None
    when the stage shows no words but a window's."""
    least = None
    for s in seens:
        for i in range(0, round(s.tl.seconds * FPS), FPS // 2):
            t = i / FPS
            if s.covered(t):
                continue
            windows = [lint.view(s.tl, t, b) for a, b, _ in stage.scene(s.tl, t) if a.kind == "drawing" and s.screen(a.member)]
            for x in s.frame(i)[0]:
                if x[0].strip() and not any(lint.inside(x[1:5], w, 4) for w in windows):
                    least = x[5] if least is None else min(least, x[5])
        for words, px, _ in _figure_texts(s):  # at the size it is drawn on the frame; a move only enlarges it
            if words.strip():
                least = px if least is None else min(least, px)
    return round(least, 1) if least is not None else None


NUMBERS: dict[str, tuple[str, str, str, float, Callable[[list[lint.Seen]], float | None]]] = {  # name: (dimension, unit, which way is better, the least move that counts, how)
    "most lit": ("eye", "things", "less", 1, most_lit),
    "longest sentence": ("voice", "words", "less", 1, longest_sentence),
    "rest a minute": ("breath", "s", "more", 0.5, rest_per_minute),  # about a pause of one sentence's breath
    "busiest ten seconds": ("breath", "changes", "less", 1, busiest_ten),
    "smallest text": ("look", "px", "more", 1, smallest_text),
}
_ADDED_NUMBERS: dict[str, Callable[[list[lint.Seen], AbstractSet[str], AbstractSet[str]], float]] = {
    "most lit": most_lit,
    "busiest ten seconds": busiest_ten,
}


def shown(seens: list[lint.Seen]) -> dict[str, int]:
    """What the film says and shows, not a dimension: a polish that drops a change, a value or a picture has fewer.
    Things are the stage's members, the parts pointed at, and a figure's parts its lines name."""
    sens = [x for s in seens for x in s.ch.sentences]
    changes = [c for x in sens for c in x.changes if not _is_hold(c)]
    things = {a.id for s in seens for a in s.tl.tracks if a.kind != "link"} | \
        {thing for c in changes for thing in _shown_things(c)}
    return {"sentences": len(sens), "words": sum(len(x.text.split()) for x in sens), "changes": len(changes),
            "things": len(things), "values": len(values(seens)),
            "texts": len(set(_texts(seens))), "cards": sum(len(s.ch.cards) for s in seens)}


def made_with() -> MadeWith:
    return {"rules": {r: d for r, (d, _) in sorted(RULES.items())},
            "numbers": {n: [d, u, b, step] for n, (d, u, b, step, _) in sorted(NUMBERS.items())}}


def film_of(root: Path) -> str:
    """Which film this is, through a polish and from one copy of its folder to another: what was asked
    (request.txt), else the plan's title, as `make.from_disk` holds a film to it."""
    if (root / "request.txt").is_file():
        return (root / "request.txt").read_text().strip()
    plan = root / "plan.txt"
    lines = plan.read_text().splitlines() if plan.is_file() else []
    return next((x[2:].strip() for x in lines if x.startswith("T ")), "")


ADDED = ("most lit", "busiest ten seconds")  # the numbers a part grows only by being there: what --added leaves out


def ids(seens: list[lint.Seen]) -> list[str]:
    """What `--added` may name: the stage's members and every part of the film's figures."""
    return sorted({a.member for s in seens for a in s.tl.tracks if a.kind != "link"} |
                  {p for s in seens if isinstance(s.tl, runtime.Timeline) for _, fig in s.tl.figures for p in fig.parts})


def card(
    root: Path,
    only: int | None = None,
    added: AbstractSet[str] = frozenset(),
    had: AbstractSet[str] = frozenset(),
) -> Card:
    """The film's card; with `added`, also the ADDED numbers counted without what it names (`"without added"`, which
    the comparison reads; `had`, the ids of the film before any addition, are never left out)."""
    seens = lint.seen(root, only, strict_craft=False)
    found = lint.findings(seens, only)
    unplaced = sorted({str(f["rule"]) for f in found} - set(RULES))
    if unplaced:
        raise SystemExit(f"film: score does not place the rule {', '.join(unplaced)}; add it to score.RULES")
    over = seens if only is None else [seens[only - 1]]
    dims: dict[str, DimCard] = {d: {"hard": 0, "numbers": {}, "findings": []} for d in DIMENSIONS}
    for f in found:
        rule_name = str(f["rule"])
        dims[RULES[rule_name][0]]["hard"] += 1
        dims[RULES[rule_name][0]]["findings"].append(f)
    for name, (d, *_, how) in NUMBERS.items():
        v = how(over)
        dims[d]["numbers"][name] = None if v is None else round(float(v), 2)
    dims["real"]["possible stand-ins"] = stand_ins(over)
    c: Card = {"film": film_of(root), "made with": made_with(), "chapter": only, "dimensions": dims, "shown": shown(over),
               "ids": ids(over)}
    if added:
        c["without added"] = {n: round(float(_ADDED_NUMBERS[n](over, added, had)), 2) for n in ADDED}
    return c


SHOWN = ("sentences", "words", "changes", "things", "values", "texts", "cards")


def _validate_card(base: object, path: Path, film: str, only: int | None) -> Card:
    """Validate and return a loaded card, or raise SystemExit with `check`'s exact messages."""
    broken = lambda why: SystemExit(f"film: the baseline {path} is broken: {why}; save a new one with --save")
    if not isinstance(base, dict) or not isinstance(base.get("made with"), dict):
        raise broken('it is not a card (no "made with")')
    now = made_with()
    mw_raw = base["made with"]
    differs = [what for what, key in (("rule table", "rules"), ("number set", "numbers")) if mw_raw.get(key) != now[key]]
    differs += [f"chapter ({base.get('chapter') or 'the whole film'})"] if base.get("chapter") != only else []
    if differs:
        raise SystemExit(f"film: the baseline {path} was made with another {' and another '.join(differs)}; save a new "
                         "baseline (--save, --why) from the version it stands for, with the rules as they are now")
    if base.get("film") != film:
        raise SystemExit(f"film: the baseline {path} is a card of another film ({base.get('film')!r}), not {film!r}")
    dims_raw = base.get("dimensions")
    dims_out: dict[str, DimCard] = {}
    for d in DIMENSIONS:
        x = dims_raw.get(d) if isinstance(dims_raw, dict) else None
        if not isinstance(x, dict):
            raise broken(f"it lacks the dimension {d}")
        hard = x.get("hard")
        findings = x.get("findings")
        if type(hard) is not int or not isinstance(findings, list) or hard != len(findings):
            raise broken(f"{d}'s hard findings are {hard!r}, not the count of the findings it lists")
        want, nums = {n for n, v in NUMBERS.items() if v[0] == d}, x.get("numbers")
        if not isinstance(nums, dict) or set(nums) != want or \
                any(v is not None and (type(v) not in (int, float) or not math.isfinite(v)) for v in nums.values()):
            raise broken(f"{d}'s numbers are not {', '.join(sorted(want)) or 'none'}, each a finite number or null")
        typed_nums: dict[str, float | None] = {str(k): (None if v is None else float(v)) for k, v in nums.items()}
        dim_entry: DimCard = {
            "hard": hard,
            "numbers": typed_nums,
            "findings": [f for f in findings if isinstance(f, dict)],
        }
        if isinstance(x.get("possible stand-ins"), list):
            dim_entry["possible stand-ins"] = [str(item) for item in x["possible stand-ins"]]
        dims_out[d] = dim_entry
    sh = base.get("shown")
    if not isinstance(sh, dict) or set(sh) != set(SHOWN) or any(type(v) is not int for v in sh.values()):
        raise broken(f'its "shown" is not the counts {", ".join(SHOWN)}')
    out: Card = {
        "film": film,
        "made with": now,
        "chapter": only,
        "dimensions": dims_out,
        "shown": {str(k): int(v) for k, v in sh.items()},
        "ids": [str(item) for item in base["ids"]] if isinstance(base.get("ids"), list) else [],
    }
    if "without added" in base:
        wa = base["without added"]
        if isinstance(wa, dict):
            out["without added"] = wa
    if isinstance(base.get("added"), list):
        out["added"] = [str(item) for item in base["added"]]
    if isinstance(base.get("cut"), str):
        out["cut"] = base["cut"]
    if isinstance(base.get("history"), list):
        out["history"] = base["history"]
    return out


def check(base: object, path: Path, film: str, only: int | None) -> None:
    """Refuse, before anything is staged, a baseline that is not a whole card of this film, made as cards are now."""
    _validate_card(base, path, film, only)


def _g(v: float | None) -> str:
    return "none" if v is None else f"{v:g}"


def printed(c: Card) -> str:
    out: list[str] = []
    for d, x in c["dimensions"].items():
        nums = ", ".join(f"{n} {_g(v)}{'' if v is None else ' ' + NUMBERS[n][1]} ({NUMBERS[n][2]} is better)"
                         for n, v in x["numbers"].items())
        if "possible stand-ins" in x:
            nums = "possible stand-ins, for the eye: " + (", ".join(x["possible stand-ins"]) or "none")
        out.append(f"{d:8} {x['hard']} hard" + (f"   {nums}" if nums else ""))
    out.append(f"{'shown':8} " + ", ".join(f"{k} {v}" for k, v in c["shown"].items()) + "   (not a dimension: what the film "
               "says and shows; less is a cut, to be named with --cut)")
    for d, x in c["dimensions"].items():
        out += ["", f"{d}: not seen: {DIMENSIONS[d]}"] + [f"  {lint.line(f)}" for f in x["findings"]]
    return "\n".join(out)


SAME = ("same means nothing the card counts has moved; whether the film still says the right thing is for the fact "
        "check, the readers and the user's pairs")


def against(
    c: Card,
    base: Card,
    cut: tuple[set[str], str] | None = None,
    origin: Card | None = None,
) -> tuple[list[str], bool]:
    """Each dimension better, same or worse than the baseline (`check`ed), with what moved, then what the film shows;
    and whether it failed: a dimension worse, a count shown less that the cut does not name, or a number worse by a
    step or more than the first card (`origin`), whatever was saved between."""
    out: list[str] = []
    failed = False
    ref = origin if origin is not None else base
    drift = [f"{n} {_g(o)} -> {_g(v)}" for d, x in c["dimensions"].items() for n, v in x["numbers"].items()
             for o in [ref["dimensions"][d]["numbers"][n]] if o is not None and
             (v is None or ((o - v) if NUMBERS[n][2] == "more" else (v - o)) >= NUMBERS[n][3] - 1e-9)]
    drift += [f"{d} hard {ref['dimensions'][d]['hard']} -> {x['hard']}" for d, x in c["dimensions"].items()
              if x["hard"] > ref["dimensions"][d]["hard"]]
    for d, x in c["dimensions"].items():
        b, moved, bad, good, came = base["dimensions"][d], [], False, False, False
        if x["hard"] != b["hard"]:
            moved.append(f"hard {b['hard']} -> {x['hard']}")
            bad, good = bad or x["hard"] > b["hard"], good or x["hard"] < b["hard"]
        for n, v in x["numbers"].items():
            was = b["numbers"][n]
            if v is None and was is not None:  # what it was counted on is gone from the film
                moved.append(f"{n} {_g(was)} -> none, lost")
                bad = True
            elif was is None and v is not None:
                moved.append(f"{n} appeared, {_g(v)}")
                came = True
            elif v is not None and was is not None and abs(v - was) >= NUMBERS[n][3] - 1e-9:  # a move under its step is the same
                moved.append(f"{n} {_g(was)} -> {_g(v)}")
                up = (v > was) == (NUMBERS[n][2] == "more")
                bad, good = bad or not up, good or up
        failed |= bad
        verdict = "worse" if bad else "better" if good else "appeared" if came else "same"
        out.append(f"{d:8} {verdict}" + (f": {'; '.join(moved)}" if moved else ""))
    named, why = cut or (set(), "")
    fell = [k for k, v in c["shown"].items() if v < base["shown"][k]]
    rose = [f"{k} {base['shown'][k]} -> {v}" for k, v in c["shown"].items() if v > base["shown"][k]]
    loose = [k for k in fell if k not in named]
    if fell:
        out.append(f"{'shown':8} shows less: " + "; ".join(f"{k} {base['shown'][k]} -> {c['shown'][k]}" for k in fell)
                   + (f"; cut ({', '.join(sorted(named & set(fell)))}): {why}" if named & set(fell) else "")
                   + (f'; not named in a cut: {", ".join(loose)} (--cut "{", ".join(loose)}: what and why")' if loose else ""))
    else:
        out.append(f"{'shown':8} " + (f"more: {'; '.join(rose)}" if rose else "same"))
    if drift and origin is not None:
        out.append(f"since the first card: worse by a step or more: {'; '.join(drift)}")
    cut_since = [f"{k} {origin['shown'][k]} -> {v}" for k, v in c["shown"].items()
                 if origin is not None and v < origin["shown"][k] and k not in named]  # cut a little each round
    if cut_since:
        out.append(f"since the first card: shows less: {'; '.join(cut_since)}; name each in --cut")
    out.append(SAME)
    return out, failed or bool(loose) or bool(drift and origin is not None) or bool(cut_since)


@overload
def counted(c: Card) -> Card: ...
@overload
def counted(c: None) -> None: ...


def counted(c: Card | None) -> Card | None:
    """A card as a comparison reads it: its ADDED numbers counted without what was added on request at any round of
    its history (`"without added"`, kept beside the full counts in a saved card), everything else as counted."""
    if c is None:
        return None
    without: object = c.get("without added")
    if without is None or not without:
        return c
    if not isinstance(without, dict) or set(without) != set(ADDED) or \
            any(type(v) not in (int, float) or not math.isfinite(v) for v in without.values()):
        raise SystemExit(f'film: a card\'s "without added" is not the numbers {", ".join(ADDED)}; save a new baseline')
    dims: dict[str, DimCard] = {
        d: {**x, "numbers": dict(x["numbers"])} for d, x in c["dimensions"].items()
    }
    for n, v in without.items():
        dims[NUMBERS[n][0]]["numbers"][n] = float(v)
    return {**c, "dimensions": dims}


def _refused(c: Card, base: dict[str, object] | None, new: frozenset[str], path: Path | None) -> None:
    """Each id named by --added must be in the film and not in the baseline, and the baseline must list its ids."""
    if not new:
        return
    if missing := sorted(new - set(c["ids"])):
        raise SystemExit(f"film: --added names {', '.join(missing)}, not in this film; name a member or a figure's part "
                         f"as its lines do, one of: {', '.join(c['ids'])}")
    base_ids = base.get("ids") if base is not None else None
    if not isinstance(base_ids, list):
        raise SystemExit(f"film: the baseline {path} does not list its ids, so an addition cannot be told from it; save "
                         "a new baseline (--save) from the version before the addition")
    base_added = base.get("added") if base is not None else None
    if again := sorted(new & set(base_added if isinstance(base_added, list) else ())):
        raise SystemExit(f"film: --added names {', '.join(again)}, named at an earlier round: the baseline keeps them "
                         "left out; drop --added")
    if had := sorted(new & set(base_ids)):
        raise SystemExit(f"film: --added names {', '.join(had)}, which the baseline already had: it counts as before; "
                         "leave it out of --added")


def main(root: Path, only: int | None, as_json: bool, save: Path | None = None, base: Path | None = None,
         cut: str | None = None, why: str | None = None, added: str | None = None) -> int:
    """0 same or better, 1 worse or shows less, 2 could not compare (or stage, or save)."""
    def fail(what: str) -> int:
        print(what, file=sys.stderr)
        return 2
    old_raw: object = None
    kept: dict[str, object] | None = None
    named: tuple[set[str], str] | None = None
    new = frozenset(k.strip() for k in (added or "").split(",") if k.strip())
    if added is not None and (not new or not base):
        return fail('film: --added names the ids of parts or members added on request, against a baseline from '
                    'before: --against BASE --added "from_root, from_com"')
    enough = lambda text: len(re.findall(r"\w+", text or "")) >= 3
    if why is not None and not enough(why):
        return fail("film: --why needs a reason of three words at least")
    if cut is not None:
        counts, _, reason = cut.partition(":")
        cut_names = {k.strip() for k in counts.split(",")}
        if not _ or not cut_names <= set(SHOWN) or not enough(reason):
            return fail(f'film: --cut names the counts it covers, then why, in three words at least: --cut "changes, '
                        f'values: the second box repeated the first"; the counts are {", ".join(SHOWN)}')
        named = (cut_names, reason.strip())
    if base is not None:
        try:
            old_raw = json.loads(base.read_text())
        except (OSError, ValueError) as e:
            return fail(f"film: the baseline {base} cannot be read: {e}")
    if save is not None and save.is_dir():
        return fail(f"film: --save {save} is a folder; give it a file name, like {save / 'card.json'}")
    if save is not None and save.exists():
        if why is None or not why or base is None or base.resolve() != save.resolve():
            return fail(f'film: {save} already holds a card; it is replaced only by a film that beats it: --against '
                        f'{save} --save {save} --why "what changed and why"')
        try:
            loaded: object = json.loads(save.read_text())
            kept = {str(k): v for k, v in loaded.items()} if isinstance(loaded, dict) else None
        except (OSError, ValueError):
            kept = None
        if kept is None or "dimensions" not in kept:
            return fail(f"film: {save} is not a card; nothing was replaced")
    try:
        old_card: Card | None = None
        origin: Card | None = None
        origin_raw: dict[str, object] | None = None
        if base is not None:
            old_card = _validate_card(old_raw, base, film_of(root), only)
            assert isinstance(old_raw, dict)
            history = old_raw.get("history") or []
            if not isinstance(history, list) or not all(isinstance(h, dict) for h in history):
                raise SystemExit(f"film: the baseline {base} is broken: its history is not a list of cards")
            if history:  # the first card: what every later one is held to, so nothing drifts a little each round
                first_card_raw: object = history[0].get("card")
                origin = _validate_card(first_card_raw, base, film_of(root), only)
                if isinstance(first_card_raw, dict):
                    origin_raw = {str(k): v for k, v in first_card_raw.items()}
        prior: frozenset[str] = frozenset(old_card.get("added", ())) if old_card is not None else frozenset()  # named at an earlier round
        old_dict = old_raw if isinstance(old_raw, dict) else None
        first_raw = origin_raw if origin_raw is not None and isinstance(origin_raw.get("ids"), list) else old_dict  # the film before any addition
        first_ids = first_raw.get("ids") if first_raw is not None else None
        c = card(root, only, new | prior, frozenset(str(x) for x in first_ids) if isinstance(first_ids, list) else frozenset())
        _refused(c, old_dict, new, base)
        compared = against(counted(c), counted(old_card), named, counted(origin)) if old_card is not None else None
        if (new | prior) and compared is not None:
            compared[0].insert(0, f"added on request, left out of {' and '.join(ADDED)} here: "
                                  f"{', '.join(sorted(new | prior))}")
    except SystemExit as e:
        return fail(e.code if isinstance(e.code, str) else f"film: {root} cannot be staged")
    except Exception as e:  # as lint: a text that stages to an error
        return fail(f"film: {root} cannot be staged: {e}")
    if cut is not None and cut:
        c["cut"] = cut.strip()
    if new | prior:
        c["added"] = sorted(new | prior)
    failed = bool(compared and compared[1])
    if save is not None and not failed:
        if kept is not None:
            prev_history = kept.pop("history", [])
            hist_list = list(prev_history) if isinstance(prev_history, list) else []
            c["history"] = hist_list + [{"card": kept, "why": why}]
        try:
            save.parent.mkdir(parents=True, exist_ok=True)
            save.write_text(json.dumps(c, indent=1) + "\n")
        except OSError as e:
            return fail(f"film: the card cannot be saved to {save}: {e.strerror}")
    if as_json:
        print(json.dumps(dict(c) | ({"against": compared[0]} if compared else {}), indent=1))
    else:
        print(printed(c) + (f"\n\nagainst {base}:\n" + "\n".join(compared[0]) if compared else ""))
    if save is not None and failed:
        print(f"film: {save} was not saved: the film is worse than its baseline or shows less", file=sys.stderr)
    return 1 if failed else 0
