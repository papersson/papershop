"""Time-t actor state queries, visibility/opacity, and label/part word resolution."""
from __future__ import annotations

import dataclasses
import itertools
import math
import re
from collections.abc import Sequence
from typing import assert_never

from ... import cast, direction, story

from .model import (
    ARC,
    Actor,
    Box,
    ENTER,
    EPS,
    EXIT,
    FADE,
    FOCUS,
    HEIGHT,
    POINTED,
    POSE,
    TEXT_MIN,
    Timeline,
    WIDTH,
    _thin,
    ease,
)


# Who ----------------------------------------------------------------------------------------------

def _named_instances(c: direction.Direction) -> list[direction.InstanceName]:
    """The stage instances a direction names: its subject, where it goes, what it links to."""
    match c:
        case (
            direction.Pose(who=who)
            | direction.Light(who=who)
            | direction.Exit(who=who)
            | direction.Type(who=who)
            | direction.Mark(who=who)
        ):
            return [who]
        case direction.Move(who=who, to=to):
            match to:
                case direction.Home():
                    return [who]
                case direction.Target(host=host):
                    return [who, host]
                case _ as never:
                    assert_never(never)
        case direction.Link(who=who, other=other):
            return [who, other]
        case (
            direction.Hold()
            | direction.Show()
            | direction.Hide()
            | direction.Dim()
            | direction.LightInDiagram()
            | direction.Draw()
            | direction.MoveInDiagram()
            | direction.Tint()
            | direction.Write()
            | direction.SceneCue()
        ):
            return []
        case _ as never:
            assert_never(never)

def _named(c: direction.Direction) -> list[str]:
    """The actors a direction names: its subject, where it goes, what it links to."""
    return [str(inst) for inst in _named_instances(c)]

def _part_opacity(d: cast.Drawing, pose_name: str, part: str) -> float:
    """Effective opacity of `part` in `pose_name`, multiplying through its nesting ancestors."""
    pose = d.poses.get(pose_name, {})
    op = 1.0
    p = part
    while p:
        op *= pose.get(p, cast.Shift()).opacity
        p = d.nesting.get(p, "")
    return op

def _rendered_opacity(a: Actor, t: float, d: cast.Drawing, part: str) -> float:
    """Effective opacity of `part` on `a` as `frame` draws it at `t`, via `shifts` and nesting."""
    sh = shifts(a, t, d)
    op = 1.0
    p = part
    while p:
        op *= max(0.0, sh.get(p, cast.Shift()).opacity)
        p = d.nesting.get(p, "")
    return op

def _rendered_pose(a: Actor, t: float) -> str:
    """The target pose `shifts` has reached or is easing toward on `a` at `t`."""
    _, _, to = a.poses[0]
    for start, _, g in a.poses:
        if t < start - EPS:
            break
        to = g
    return to

# The moment: an actor's state at a time -----------------------------------------------------------

def presence(a: Actor, t: float) -> float:
    return ease((t - a.enter) / ENTER) * ease((a.leave - t) / EXIT) * \
        math.prod(1 - ease((t - t0) / EXIT) * ease((t1 - t) / ENTER) for t0, t1 in a.away)

def light(a: Actor, t: float) -> float:
    level = 1.0
    for at, to in a.light:
        if t >= at - EPS:
            level = to
        else:
            if t > at - FOCUS + EPS:
                level += (to - level) * ease((t - at + FOCUS) / FOCUS)
            break
    return level

def place(a: Actor, t: float) -> tuple[float, float, float, float]:
    """The actor's box on screen at time t: home, travelling on an arc, or resting where it went."""
    x, y, w, h = a.home
    cx, cy, cw = x + w / 2, y + h / 2, w
    offstage = x < 0 or y < 0 or x + w > WIDTH or y + h > HEIGHT
    for i, m in enumerate(a.moves):
        if t < m.t0 - EPS:
            break
        u = 1.0 if t >= m.t1 - EPS else ease((t - m.t0) / (m.t1 - m.t0))
        (ax, ay, aw), (bx, by, bw) = m.a, m.b
        if i and a.moves[i - 1].t1 > m.t0:  # set off before the last journey ended: from where it is, not a jump
            px, py, pw, ph = place(dataclasses.replace(a, moves=a.moves[:i]), m.t0)
            ax, ay, aw = px + pw / 2, py + ph / 2, pw
        mx, my = (ax + bx) / 2, min(ay, by) - ARC * math.hypot(bx - ax, by - ay)
        cx = (1 - u) ** 2 * ax + 2 * u * (1 - u) * mx + u * u * bx
        cy = (1 - u) ** 2 * ay + 2 * u * (1 - u) * my + u * u * by
        cw = aw + (bw - aw) * u
    ch = cw * h / w  # an arc bows up, never out of the picture
    if not offstage:  # an authored entrance keeps its full eased path through the frame edge
        cx, cy = min(max(cx, cw / 2), WIDTH - cw / 2), min(max(cy, ch / 2), HEIGHT - ch / 2)
    return cx - cw / 2, cy - ch / 2, cw, ch

def docked(a: Actor, t: float) -> str:
    return next((m.dock for m in reversed(a.moves) if t >= m.t0 - EPS), "")

def docked_to(a: Actor, t: float) -> direction.Target | None:
    return next((m.dock_to for m in reversed(a.moves) if t >= m.t0 - EPS), None)

_docked_to = docked_to

def shifts(a: Actor, t: float, d: cast.Drawing) -> dict[str, cast.Shift]:
    """The parts' shifts at time t, eased between the pose before and the pose after. A piece that comes one
    at a time (a part some pose hides, that a sentence names) shows from its sentence on, whatever the pose
    says, and never before: a chain grows by the bead the narrator names."""
    _, frm, to = a.poses[0]
    u = 1.0
    for start, f, g in a.poses:
        if t < start - EPS:
            break
        frm, to, u = f, g, ease((t - start) / POSE)
    pa, pb = d.poses.get(frm, {}), d.poses.get(to, {})
    mix = lambda p, q: p + (q - p) * u
    out = {p: cast.Shift(mix(s.x, e.x), mix(s.y, e.y), mix(s.turn, e.turn), mix(s.scale, e.scale),
                         mix(s.opacity, e.opacity), e.fill if u >= 0.5 else s.fill)
           for p in sorted(set(pa) | set(pb)) for s, e in [(pa.get(p, cast.Shift()), pb.get(p, cast.Shift()))]}
    for p, s in _pieces(a, d).items():  # until it is named, and then until the member next changes pose
        after = next((start for start, _, _ in a.poses if start > s), math.inf)
        if t < after - EPS:
            out[p] = dataclasses.replace(out.get(p, cast.Shift()), opacity=ease((t - s) / FADE))
    return out

PIECE = re.compile(r"^(.*)_(\d+|one|two|three|four|five|six|seven|eight|nine|ten)$")

def _pieces(a: Actor, d: cast.Drawing) -> dict[str, float]:
    """The pieces that come one at a time, and when each is first named: numbered parts with numbered
    siblings (bead_one, bead_two) that some pose hides. Any other part shows as its pose says."""
    stems = [m[1] for p in d.nesting if (m := PIECE.match(p))]
    out = {}
    for s, _, p, _ in a.points:
        m = PIECE.match(p)
        if p not in out and m and stems.count(m[1]) > 1 and any(q.get(p, cast.Shift()).opacity == 0 for q in d.poses.values()):
            out[p] = s
    return out

def _dock_depth(a: Actor, t: float, byid: dict[str, Actor]) -> int:
    """Nesting depth of `a`'s resting host chain at `t` (0 at home, 1 on a host, 2 on a guest, ...)."""
    depth = 0
    cur: Actor | None = a
    while cur is not None and depth < 16:
        target = _docked_to(cur, t)
        if target is not None:
            host_id = str(target.host)
        elif d_str := docked(cur, t):
            host_id = d_str.split(".", 1)[0]
        else:
            break
        depth += 1
        cur = byid.get(host_id)
    return depth

def scene(timeline: Timeline, t: float) -> list[tuple[Actor, Box, float]]:
    """Everyone visible at time t: (actor, box, opacity), back to front. What `frame` draws and tests measure."""
    byid = {a.id: a for a in timeline.tracks}
    out: list[tuple[Actor, Box, float]] = []
    for a in timeline.tracks:
        p = presence(a, t) if a.kind != "link" else 0.0
        if p > 0:
            target = _docked_to(a, t)
            host = byid.get(str(target.host)) if target is not None else None
            out.append((a, place(a, t), p * max(light(a, t), light(host, t) if host else 0.0)))
    if timeline.text_min > TEXT_MIN:
        return sorted(out, key=lambda e: _dock_depth(e[0], t, byid))
    return sorted(out, key=lambda e: _docked_to(e[0], t) is not None)  # members resting in another are drawn over it

def _key_text(svg: str, prefix: str) -> str:
    indices = itertools.count()
    return re.sub(r"<text\b", lambda _: f'<text data-text-key="{prefix}/{next(indices)}"', svg)

def _pointed(look: cast.Look) -> float:
    """The rest of a member, or of a window, while one of its parts is pointed at: a little quiet (with or without
    the ways: `strong` holds back words, not drawings)."""
    return max(POINTED, look.quiet)

# Words: what is written on a member ---------------------------------------------------------------

def _in_label(d: cast.Drawing, part: str) -> bool:
    return bool(d.label) and (part == d.label[0] or _under(d, d.label[0], part))

def _in_label_value(d: cast.Drawing, part: str, text_min: int = TEXT_MIN) -> bool:
    """Whether a value written to `part` belongs in `d.label` (in 48 px films, only `d.label[0]` itself)."""
    if d.label is None:
        return False
    if text_min > TEXT_MIN:
        return part == d.label[0]
    return part == d.label[0] or _under(d, d.label[0], part)

def _strip(name: str, value: str) -> str:
    """A value less the name it repeats: "ant 3" on the card called ant says 3."""
    if story.redundant_value(value, name):
        return ""
    return value[len(name) + 1:] if value.startswith(name + " ") else value

def _actor_name(inst: direction.InstanceName, plan: story.Plan) -> str | None:
    """An instance's own name (`id:name`), else its member's standing name from the plan's C line, else None."""
    if inst.name is not None:
        return inst.name
    member = plan.cast.get(inst.member)
    if member is None:
        return None
    return story.standing_name(member) or None

def _label_words(a: Actor, t: float, d: cast.Drawing, *, text_min: int = TEXT_MIN) -> tuple[str, str, float]:
    """What a labelled member's label says at t: (name, value, how far the value is in). An instance's
    name or a member's standing name (from quoted words in its C line) stays on it, with its latest value
    beside; a member without either shows its latest value. Words on a member stay as long as it does,
    until a later value replaces them."""
    s, v = 0.0, ""
    name = a.name if a.name is not None else ""
    for s1, v1 in sorted([(s, v) for s, _, v in a.values] + [(s, v) for s, _, p, v in a.points if v and _in_label_value(d, p, text_min)]):
        if s1 <= t + EPS and not (name != "" and story.redundant_value(v1, name)) and not set(v1.split()) <= set(v.split()):  # words it already shows are not news
            s, v = s1, v1
    return (name, _strip(name, v), ease((t - s) / FADE)) if name != "" else (v, "", 0.0)

def _part_words(a: Actor, t: float, d: cast.Drawing, *, text_min: int = TEXT_MIN) -> list[tuple[str, str, float]]:
    """The words a sentence put on a part, (part, words, how far in): there from that sentence on, while
    the member is, until a later value on the same part replaces them."""
    out = {}
    for s, _, p, v in a.points:
        if v and s - FADE < t and not _in_label_value(d, p, text_min):
            out[p] = (p, v, ease((t - s) / FADE))
    return list(out.values())

def _legible(
    d: cast.Drawing,
    inst: direction.InstanceName,
    changes: Sequence[tuple[int, direction.Direction]],
    standing: str = "",
    *,
    text_min: int = TEXT_MIN,
) -> float:
    """The least width in px at which a labelled member's words are set at text_min: 0 for one with none."""
    said: list[str] = []
    for _, c in changes:
        match c:
            case direction.Pose(who=who, value=value):
                if who == inst and value:
                    said.append(_thin(value))
            case direction.Light(who=who, part=part, value=value):
                if who == inst and value and _in_label_value(d, str(part), text_min):
                    said.append(_thin(value))
            case (
                direction.Move()
                | direction.Link()
                | direction.Exit()
                | direction.Type()
                | direction.Mark()
                | direction.Hold()
                | direction.Show()
                | direction.Hide()
                | direction.Dim()
                | direction.LightInDiagram()
                | direction.Draw()
                | direction.MoveInDiagram()
                | direction.Tint()
                | direction.Write()
            | direction.SceneCue()
            ):
                pass
            case _ as never:
                assert_never(never)
    name = inst.name or standing
    if d.label is None or not (name or said):
        return 0.0
    label = d.label
    grown = min((math.prod(q.get(p, cast.Shift()).scale for p in [label[0]] + [p for p in d.nesting if _under(d, label[0], p)])
                 for q in d.poses.values()), default=1.0)  # a pose that shrinks the label shrinks its type
    shown = [(name, _strip(name, v)) for v in ["", *said]] if name else [(v, "") for v in said]
    return text_min / grown / min(_label_font(label, *w) for w in shown) * d.box[2]

def _label_font(label: tuple[str, float, float, float, float], name: str, value: str) -> float:
    """The smallest type cast._words sets in a label, in drawing units: its sizing, read back."""
    _, _, _, w, h = label
    n1, n2 = max(len(name), 1), len(value)
    def fit(n: int) -> float:
        return cast.FIT * w / (cast.MONO * n)
    if not value:
        return min(0.72 * h, fit(n1))
    side, stack = min(0.72 * h, fit(n1 + 1 + n2)), min(0.5 * h, fit(n1))
    return side if side >= stack else min(0.34 * h, fit(n2), stack)

def _under(d: cast.Drawing, p: str, ancestor: str) -> bool:
    while p:
        p = d.nesting.get(p, "")
        if p == ancestor:
            return True
    return False
