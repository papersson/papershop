"""The stage: who is on screen, where, in which pose, at every moment of a chapter.

This is where the standards live as defaults (DESIGN.md, "What the stage decides"). `stage` turns a
chapter and its spoken sentences into a timeline of tracks; `frame` draws one moment of it as SVG.
Read top to bottom: the numbers, time, who, where, motion, the frame.
"""
from __future__ import annotations

import bisect
import math
import random
import re
from dataclasses import dataclass
from xml.sax.saxutils import escape

from .. import cast, story, words

FPS = 30
WIDTH, HEIGHT = 1920, 1080

# The numbers. Seconds, and pixels of the 1920x1080 frame.
LEAD_IN = 0.6       # quiet before the first word: the seam needs 0.05 s, the first picture a moment to arrive
GAP = 0.55          # between sentences of a beat: the voice comes trimmed, and the verifier's fastest-15-words
                    # limit (265 a minute, each pause counted to 0.25 s) needs this with Kokoro's pace
REST = 1.6          # stillness after a beat: segmenting studies paused 2 s; old Studio settled 1.5-3 s
BREATH = 0.45       # after a beat's exits, before the next voice: the stage is clear before new words
HOLD = 2.0          # the last picture, held still: a consequence needs about a second to be seen
ENTER = 0.45        # an entrance, done as its change begins: old Studio's onsets took 0.3-0.6 s
EXIT = 0.45         # an exit: as calm as an entrance
RISE = 14           # an entrance rises this far into place: arrival without a whoosh
MOVE = 0.9          # a journey: old Studio's travels took 0.7-1.2 s
MOVE_MIN = 0.5      # a journey squeezed by an early word still reads as carried, not thrown
LEAD = 0.35         # a move may set off this long before its sentence, inside the gap (< GAP)
ARC = 0.12          # a move bows by this fraction of its length: a carried thing, not a straight slide
POSE = 0.5          # a pose change, starting on its word
VALUE = 0.3         # a value fades in, starting on its word
LINK = 0.6          # a line grows from one member to the other, starting on its word
FOCUS = 0.35        # light and quiet change over this, ending as the sentence's first change begins
QUIET = 0.38        # opacity of a member the sentence is not about: still there, clearly not the subject
TYPE_PACE = 0.12    # most seconds per character: a person typing code, about 8 characters a second
TYPE_JITTER = 0.35  # each interval varies by up to this fraction, drawn from the look's seed
TYPE_PAUSE = 2.2    # after punctuation and at a line's end a typist stops this many times longer
TYPE_SPACE = 0.6    # a space is quicker than a character, and silent: it changes no pixel
TYPE_SLACK = 0.15   # typing finishes this long before its sentence ends
MARGIN_X, MARGIN_Y = 150, 90  # empty border: room to breathe, and nothing near the edge
GUTTER = 90         # between two members' places
SIZE = {"small": 340, "medium": 520, "wide": 1100}  # longest side of a member: size is importance
WIDE_BAND = 0.55    # the most of the stage a wide member's lower band takes; it shares by natural height
DOCK_FILL = 0.85    # a member arriving in a part takes this share of the part's size
VALUE_FONT = 40     # a value in Geist Mono, readable at 540p
VALUE_ROOM = 80     # kept under each member for its value, so a value never touches a neighbour
CODE_FONT = 34      # code in Geist Mono; the floor is old Studio's 26 px
CODE_FONT_MIN = 26
CODE_LINE = 1.6     # line height in ems: code read while it is spoken needs air
CODE_PAD = 40
CODE_GUTTER = 3.2   # line numbers' column, in ems
MONO = 0.6          # Geist Mono's advance, in ems
MARK = 0.24         # opacity of a marked line's band
LINK_WIDTH = 5
LINK_CLEAR = 22     # a link stops this short of each member's box


@dataclass(frozen=True)
class Timeline:
    """A chapter with every time filled in. `frame(i)` is a pure function of this and nothing else."""
    seconds: float
    sentences: tuple[tuple[float, float], ...]  # when each sentence's speech starts and ends
    keys: tuple[float, ...]  # when each typed character appears and is heard
    look: cast.Look
    tracks: tuple  # Actor per member on stage, code block or link


@dataclass(frozen=True)
class Move:
    t0: float
    t1: float
    a: tuple[float, float, float]  # centre x, centre y, width
    b: tuple[float, float, float]
    dock: str = ""  # "table.slot2" while resting in a part after this move; "" at home


@dataclass(frozen=True)
class Actor:
    id: str  # "tag:guy", a code block's id, or "a--b" for a link
    member: str  # the drawing or code block it shows
    kind: str  # "drawing", "code" or "link"
    home: tuple[float, float, float, float]  # x, y, w, h on screen
    enter: float  # fades in from here, for ENTER
    leave: float  # gone at this time, faded out over the EXIT before it
    moves: tuple[Move, ...] = ()
    poses: tuple[tuple[float, str, str], ...] = ()  # (starts, from, to)
    values: tuple[tuple[float, str], ...] = ()  # (starts, text)
    light: tuple[tuple[float, float], ...] = ()  # (reached at, level); starts lit
    typed: tuple[tuple[int, ...], ...] = ()  # code: per line, the frame each character first shows on
    marks: tuple[tuple[float, int], ...] = ()  # code: (starts, line index)
    ends: tuple[str, str] = ()  # link: from, to
    lines: tuple[str, ...] = ()  # code: its text


def ease(u: float) -> float:
    """Smootherstep: no speed and no acceleration at either end, so nothing jolts or bounces."""
    u = min(max(u, 0.0), 1.0)
    return u * u * u * (u * (6 * u - 15) + 10)


# Time ---------------------------------------------------------------------------------------------

def _times(chapter: story.Chapter, spoken: list[words.Spoken]):
    """Each sentence's speech (start, end), each beat's end of stage, and the chapter's length."""
    from . import frames  # frames imports this module; ALIGN is its business
    spans, t = [], LEAD_IN
    for k, (s, sp) in enumerate(zip(chapter.sentences, spoken)):
        spans.append((t, t + sp.seconds))
        nxt = chapter.sentences[k + 1] if k + 1 < len(chapter.sentences) else None
        t = spans[-1][1] + (GAP if nxt and nxt.beat == s.beat else REST + EXIT + BREATH)
    total = spans[-1][1] + HOLD
    n = math.ceil(total * FPS / frames.ALIGN) * frames.ALIGN  # the held end grows to fill the seam
    beat_out = {}
    for k, s in enumerate(chapter.sentences):  # a beat's members are gone when its rest is over
        nxt = chapter.sentences[k + 1] if k + 1 < len(chapter.sentences) else None
        if nxt is None:
            beat_out[s.beat] = math.inf
        elif nxt.beat != s.beat:
            beat_out[s.beat] = spans[k + 1][0] - BREATH
    return spans, beat_out, n / FPS


def _onset(change: story.Change, span, sp: words.Spoken) -> float:
    return span[0] + (sp.starts[change.word] if change.word is not None else 0.0)


# Who ----------------------------------------------------------------------------------------------

def _named(c: story.Change) -> list[str]:
    """The actors a change names: its subject, where it goes, what it links to."""
    out = [c.who] if c.who else []
    if c.verb == "move" and c.what != "home":
        out.append(c.what.split(".")[0])
    if c.verb == "link":
        out.append(c.what)
    return out


def _cast_of(chapter, plan):
    """First naming time per actor, the beats that name it, and where it rests at the end."""
    order, beats, dock = [], {}, {}
    for s in chapter.sentences:
        for c in s.changes:
            for a in _named(c):
                if a not in beats:
                    order.append(a)
                beats.setdefault(a, set()).add(s.beat)
            if c.verb == "move":
                dock[c.who] = "" if c.what == "home" else c.what.split(".")[0]
    for a, host in dock.items():  # a member resting in another belongs to it: named when it is
        if host:
            beats[a] |= beats[host]
            beats[host] |= beats[a]
    return order, beats, dock


# Where --------------------------------------------------------------------------------------------

def _extent(fragment: str) -> tuple[float, float, float, float]:
    """A rough box around an SVG fragment's coordinates: enough to size an arrival, never drawn."""
    xs, ys = [], []
    for el in re.finditer(r"<(\w+)([^>]*)>", fragment):
        at = dict(re.findall(r'([\w-]+)="([^"]*)"', el.group(2)))
        f = lambda k: float(at.get(k, 0))
        if el.group(1) == "rect":
            xs += [f("x"), f("x") + f("width")]; ys += [f("y"), f("y") + f("height")]
        elif el.group(1) in ("circle", "ellipse"):
            rx, ry = f("r") or f("rx"), f("r") or f("ry")
            xs += [f("cx") - rx, f("cx") + rx]; ys += [f("cy") - ry, f("cy") + ry]
        elif el.group(1) == "line":
            xs += [f("x1"), f("x2")]; ys += [f("y1"), f("y2")]
        elif el.group(1) in ("polygon", "polyline"):
            nums = [float(v) for v in re.findall(r"-?\d*\.?\d+", at.get("points", ""))]
            xs += nums[0::2]; ys += nums[1::2]
        elif el.group(1) == "path":
            for cmd, args in re.findall(r"([A-Za-z])([^A-Za-z]*)", at.get("d", "")):
                nums = [float(v) for v in re.findall(r"-?\d*\.?\d+(?:e-?\d+)?", args)]
                step = {"H": 1, "V": 1, "A": 7}.get(cmd.upper(), 2)
                for j in range(0, len(nums) - step + 1, step):  # end points and control points; an arc's radii are not points
                    if cmd.upper() == "H": xs.append(nums[j])
                    elif cmd.upper() == "V": ys.append(nums[j])
                    else: xs.append(nums[j + step - 2]); ys.append(nums[j + step - 1])
    if not xs:
        return (0.0, 0.0, 1.0, 1.0)
    return (min(xs), min(ys), max(xs) - min(xs) or 1.0, max(ys) - min(ys) or 1.0)


def _code_size(code: story.Code) -> tuple[float, float, float]:
    """Width, height and font size of a code panel: the font shrinks before the panel outgrows half the stage."""
    longest = max((len(l) for l in code.lines), default=1)
    room = (WIDTH - 2 * MARGIN_X) / 2 - GUTTER / 2 - 2 * CODE_PAD
    fs = max(CODE_FONT_MIN, min(CODE_FONT, room / ((longest + CODE_GUTTER) * MONO)))
    return ((longest + CODE_GUTTER) * MONO * fs + 2 * CODE_PAD, len(code.lines) * CODE_LINE * fs + 2 * CODE_PAD, fs)


def _natural(actor: str, plan, drawings, room: dict) -> tuple[float, float, str]:
    """Width, height and size class an actor would like."""
    member = actor.split(":")[0]
    if member in plan.code:
        w, h, _ = _code_size(plan.code[member])
        return w, h, "code"
    size = plan.cast[member].size
    _, _, bw, bh = drawings[member].box
    k = SIZE[size] / max(bw, bh) if size != "wide" else SIZE["wide"] / bw
    return bw * k, (bh + room.get(actor, 0.0)) * k, size


def _room(chapter, drawings) -> dict[str, float]:
    """Drawing units kept free under a member for the chain of others that will rest in one of its parts."""
    into, room = {}, {}
    for s in chapter.sentences:
        for c in s.changes:
            if c.verb == "move" and "." in c.what:
                into.setdefault(c.what, set()).add(c.who)
    for target, movers in into.items():
        host, part = target.split(".", 1)
        d = drawings[host.split(":")[0]]
        _, py0, _, ph = _extent(d.parts[part])
        below = d.pivots[part][1] + DOCK_FILL * ph * (len(movers) - 0.5) * 1.05  # the last one's lower edge
        room[host] = max(room.get(host, 0.0), below - (d.box[1] + d.box[3]), 0.0)
    return room


def _fit(w, h, cx, cy, cw, ch):
    k = min(1.0, cw / w, ch / h)
    return (cx - w * k / 2, cy - h * k / 2, w * k, h * k)


def _layout(group: list[str], plan, drawings, room) -> dict[str, tuple]:
    """Places for actors that share the stage: code on the right, wide members in the lower band,
    the rest in a row above in order of arrival. One alone takes the centre."""
    left, top, right, bottom = MARGIN_X, MARGIN_Y, WIDTH - MARGIN_X, HEIGHT - MARGIN_Y
    nat = {a: _natural(a, plan, drawings, room) for a in group}
    code = [a for a in group if nat[a][2] == "code"]
    wide = [a for a in group if nat[a][2] == "wide"]
    row = [a for a in group if a not in code and a not in wide]
    places = {}
    if code and len(group) > 1:
        mid = (left + right) / 2
        for k, a in enumerate(code):
            h = (bottom - top - GUTTER * (len(code) - 1)) / len(code)
            places[a] = _fit(*nat[a][:2], (mid + GUTTER / 2 + right) / 2, top + h * (k + .5) + GUTTER * k,
                             right - mid - GUTTER / 2, h)
        right = mid - GUTTER / 2
    if wide:
        tall = sum(nat[a][1] for a in wide) + max((nat[a][1] for a in row), default=0) + VALUE_ROOM * bool(row)
        band = (bottom - top) * min(WIDE_BAND, sum(nat[a][1] for a in wide) / tall) if row else (bottom - top)
        for k, a in enumerate(wide):
            h = band / len(wide)
            places[a] = _fit(*nat[a][:2], (left + right) / 2, bottom - band + h * (k + .5), right - left, h - GUTTER / 2)
        bottom -= band + GUTTER / 2
    for k, a in enumerate(row):  # equal cells; each member centred in its own, its value under it
        cw = (right - left) / len(row)
        x, y, w, h = _fit(*nat[a][:2], left + cw * (k + .5), (top + bottom - VALUE_ROOM) / 2,
                          cw - GUTTER, bottom - top - VALUE_ROOM)
        places[a] = (x, y, w, h)
    for k, a in enumerate(group):
        for b in group[k + 1:]:
            if _overlaps(places[a], places[b]):
                raise ValueError(f"stage: {a} and {b} overlap at {places[a]} and {places[b]}")
    return places


def _overlaps(p, q, pad=0.0) -> bool:
    return p[0] < q[0] + q[2] + pad and q[0] < p[0] + p[2] + pad and p[1] < q[1] + q[3] + pad and q[1] < p[1] + p[3] + pad


# Motion: building the tracks ----------------------------------------------------------------------

def stage(chapter: story.Chapter, plan: story.Plan, drawings: dict[str, cast.Drawing],
          spoken: list[words.Spoken], look: cast.Look) -> Timeline:
    if len(spoken) != len(chapter.sentences):
        raise ValueError(f"stage: {len(chapter.sentences)} sentences but {len(spoken)} spoken")
    spans, beat_out, seconds = _times(chapter, spoken)
    order, beats, dock = _cast_of(chapter, plan)

    # When each change begins, and when each actor arrives and leaves.
    onsets, enter = {}, {}
    for k, s in enumerate(chapter.sentences):
        for j, c in enumerate(s.changes):
            t = _onset(c, spans[k], spoken[k])
            if c.verb == "move":  # it arrives on its word, so it sets off earlier
                t0 = max(t - MOVE, spans[k][0] - LEAD)
                onsets[k, j] = (min(t0, t - MOVE_MIN), t)
            else:
                onsets[k, j] = (t, t)
            for a in _named(c):
                enter.setdefault(a, onsets[k, j][0] - ENTER)
    leave = {a: max(beat_out[b] for b in beats[a]) for a in order}
    for k, s in enumerate(chapter.sentences):
        for j, c in enumerate(s.changes):
            if c.verb == "exit":
                leave[c.who] = onsets[k, j][0] + EXIT
    leave = {a: min(t, seconds + EXIT) for a, t in leave.items()}

    room = _room(chapter, drawings)
    # Places: actors whose times touch share one layout, so nobody moves to make room.
    homes, group, end = {}, [], -1.0
    actors = [a for a in order if "--" not in a]
    for a in sorted(actors, key=lambda a: enter[a]):
        if group and enter[a] >= end:
            homes.update(_layout(group, plan, drawings, room))
            group = []
        group.append(a)
        end = max(end, leave[a])
    if group:
        homes.update(_layout(group, plan, drawings, room))

    pos = {a: (homes[a][0] + homes[a][2] / 2, homes[a][1] + homes[a][3] / 2, homes[a][2], "") for a in actors}
    tracks = {a: dict(moves=[], poses=[], values=[], typed=None, marks=[]) for a in actors}
    lights = {a: [] for a in actors}
    links, keys = {}, []
    for k, s in enumerate(chapter.sentences):
        now = set()
        for j, c in enumerate(s.changes):
            t0, t1 = onsets[k, j]
            tr = tracks.get(c.who)
            now.update(_named(c))
            if c.verb == "pose":
                last = tr["poses"][-1][2] if tr["poses"] else None
                if last is None and enter[c.who] + ENTER >= t0 - 1e-9:  # it arrives with this change, in this pose
                    tr["poses"].append((-1.0, c.what, c.what))
                else:  # it was already there, in its plan's first pose: the change happens on its word
                    tr["poses"].append((t0, last or plan.cast[c.who.split(":")[0]].poses[0], c.what))
                if c.value:
                    tr["values"].append((t0, c.value))
            elif c.verb == "move":
                tr["moves"].append(_move(c, t0, t1, pos, homes, drawings))
                pos[c.who] = (*tr["moves"][-1].b, tr["moves"][-1].dock)
            elif c.verb == "link":
                lid = f"{c.who}--{c.what}"
                now.add(lid)
                links[lid] = (t0, min(leave[c.who], leave[c.what]), (c.who, c.what))
                lights[lid] = []
            elif c.verb == "type":
                tr["typed"] = _type(plan.code[c.who], c.what, t0, spans[k][1] - TYPE_SLACK, tr["typed"],
                                    random.Random(f"{look.seed}:{c.who}:{k}"), keys)
            elif c.verb == "mark":
                tr["marks"].append((t0, int(c.what) - 1))
        if now:  # this sentence's changes are lit, with whatever rests in them; the rest go quiet
            lit = now | {a for a in actors if pos[a][3].split(".")[0] in now}
            focus = min(onsets[k, j][0] for j in range(len(s.changes)))
            for a, ev in lights.items():
                level = 1.0 if a in lit else QUIET
                if (ev[-1][1] if ev else 1.0) != level:
                    ev.append((focus, level))

    out = []
    for a in actors:
        tr, member = tracks[a], a.split(":")[0]
        if member in plan.code:
            code = plan.code[member]
            typed = tr["typed"] or tuple(() for _ in code.lines)
            typed = tuple(f if f else (0,) * len(code.lines[r]) for r, f in enumerate(typed))  # untyped: there from the start
            out.append(Actor(a, member, "code", homes[a], enter[a], leave[a], light=tuple(lights[a]), typed=typed,
                             marks=tuple(tr["marks"]), lines=code.lines))
        else:
            first = plan.cast[member].poses[0]
            out.append(Actor(a, member, "drawing", homes[a], enter[a], leave[a], tuple(tr["moves"]),
                             tuple(tr["poses"]) or ((-1.0, first, first),), tuple(tr["values"]), tuple(lights[a])))
    for lid, (t0, t1, ends) in links.items():
        out.append(Actor(lid, lid, "link", (0, 0, 0, 0), t0, t1, light=tuple(lights[lid]), ends=ends))
    return Timeline(seconds, tuple(spans), tuple(sorted(set(keys))), look, tuple(out))


def _move(c, t0, t1, pos, homes, drawings) -> Move:
    """A journey from where the actor is to its home, or into a part of another member: centred on
    the part's pivot, shrunk to fit the part, below whoever already rests there."""
    cx, cy, w, _ = pos[c.who]
    hx, hy, hw, hh = homes[c.who]
    if c.what == "home":
        return Move(t0, t1, (cx, cy, w), (hx + hw / 2, hy + hh / 2, hw))
    host, _, part = c.what.partition(".")
    d = drawings[host.split(":")[0]]
    bx, by, bw, bh = d.box
    x, y, W, H = homes[host]
    k = W / bw
    if part:
        px, py = d.pivots[part]
        _, _, pw, ph = _extent(d.parts[part])
    else:
        px, py, pw, ph = bx + bw / 2, by + bh / 2, bw / 2, bh / 2
    tw = min(hw, DOCK_FILL * pw * k, DOCK_FILL * ph * k * hw / hh)
    below = sum(1 for a, p in pos.items() if a != c.who and p[3] == c.what)
    ty = y + (py - by) * k + below * tw * hh / hw * 1.05
    return Move(t0, t1, (cx, cy, w), (x + (px - bx) * k, ty, tw), c.what)


def _type(code: story.Code, lines: str, t0: float, t1: float, typed, rnd: random.Random, keys: list):
    """Frames on which each character of the lines appears: a person's rhythm from a seed, sped up
    only as much as the sentence needs. Each shown character is one key, on a frame of its own."""
    lo, _, hi = lines.partition("-")
    rows = range(int(lo) - 1, int(hi or lo))
    typed = [list(r) for r in typed] if typed else [[] for _ in code.lines]
    weights = []
    for r in rows:
        text = code.lines[r]
        body = len(text) - len(text.lstrip())
        for i, ch in enumerate(text):
            if i < body:
                weights.append((r, 0.0, False))  # indentation arrives with the line's first character
            elif ch == " ":
                weights.append((r, TYPE_SPACE, False))
            else:
                w = rnd.uniform(1 - TYPE_JITTER, 1 + TYPE_JITTER)
                if i == len(text) - 1 or ch in ",:;.)":
                    w *= TYPE_PAUSE
                weights.append((r, w, True))
    pace = min(TYPE_PACE, (t1 - t0) / max(1e-9, sum(w for _, w, _ in weights)))
    t, last = t0, math.ceil(t0 * FPS) - 1
    for r in rows:
        typed[r] = []
    pending = []
    for r, w, key in weights:
        pending.append(r)
        if key:
            last = max(last + 1, math.ceil(t * FPS))
            keys.append(last / FPS)
            for rr in pending:
                typed[rr].append(last)
            pending = []
        t += w * pace
    for rr in pending:
        typed[rr].append(last)
    return tuple(tuple(r) for r in typed)


# The moment: an actor's state at a time -----------------------------------------------------------

def presence(a: Actor, t: float) -> float:
    return ease((t - a.enter) / ENTER) * ease((a.leave - t) / EXIT)


def light(a: Actor, t: float) -> float:
    level = 1.0
    for at, to in a.light:
        if t >= at:
            level = to
        else:
            if t > at - FOCUS:
                level += (to - level) * ease((t - at + FOCUS) / FOCUS)
            break
    return level


def place(a: Actor, t: float) -> tuple[float, float, float, float]:
    """The actor's box on screen at time t: home, travelling on an arc, or resting where it went."""
    x, y, w, h = a.home
    cx, cy, cw = x + w / 2, y + h / 2, w
    for m in a.moves:
        if t < m.t0:
            break
        u = ease((t - m.t0) / (m.t1 - m.t0))
        (ax, ay, aw), (bx, by, bw) = m.a, m.b
        lift = ARC * math.hypot(bx - ax, by - ay)  # the arc bows upward: things are carried over, never under
        mx, my = (ax + bx) / 2, min(ay, by) - lift
        cx = (1 - u) ** 2 * ax + 2 * u * (1 - u) * mx + u * u * bx
        cy = (1 - u) ** 2 * ay + 2 * u * (1 - u) * my + u * u * by
        cw = aw + (bw - aw) * u
    ch = cw * h / w
    return cx - cw / 2, cy - ch / 2, cw, ch


def docked(a: Actor, t: float) -> str:
    host = ""
    for m in a.moves:
        if t >= m.t0:
            host = m.dock
    return host


def shifts(a: Actor, t: float, d: cast.Drawing) -> dict[str, cast.Shift]:
    """The parts' shifts at time t, eased between the pose before and the pose after."""
    _, frm, to = a.poses[0]
    u = 1.0
    for start, f, g in a.poses:
        if t < start:
            break
        frm, to, u = f, g, ease((t - start) / POSE)
    pa, pb = d.poses.get(frm, {}), d.poses.get(to, {})
    out = {}
    for part in sorted(set(pa) | set(pb)):
        s, e = pa.get(part, cast.Shift()), pb.get(part, cast.Shift())
        mix = lambda p, q: p + (q - p) * u
        out[part] = cast.Shift(mix(s.x, e.x), mix(s.y, e.y), mix(s.turn, e.turn), mix(s.scale, e.scale),
                               mix(s.opacity, e.opacity), e.fill if u >= 0.5 else s.fill)
    return out


def scene(timeline: Timeline, t: float):
    """Everyone visible at time t: (actor, box, opacity), back to front. What `frame` draws and tests measure."""
    byid = {a.id: a for a in timeline.tracks}
    out = []
    for a in timeline.tracks:
        if a.kind == "link":
            continue
        p = presence(a, t)
        if p <= 0:
            continue
        host = byid.get(docked(a, t).split(".")[0])
        lvl = max(light(a, t), light(host, t)) if host else light(a, t)
        out.append((a, place(a, t), p * lvl))
    out.sort(key=lambda e: bool(docked(e[0], t)))  # members resting in another are drawn over it
    return out


# The frame ----------------------------------------------------------------------------------------

def frame(timeline: Timeline, drawings: dict[str, cast.Drawing], i: int) -> str:
    """Frame i as an SVG document of WIDTH x HEIGHT."""
    t, look = i / FPS, timeline.look
    col = look.colours
    seen = scene(timeline, t)
    boxes = {a.id: b for a, b, _ in seen}
    body = []
    for a in timeline.tracks:  # links first, under everything they join
        if a.kind == "link" and a.ends[0] in boxes and a.ends[1] in boxes:
            body.append(_link(a, t, boxes[a.ends[0]], boxes[a.ends[1]], col))
    for a, box, op in seen:
        if a.kind == "code":
            body.append(_code(a, t, i, box, op, col))
            continue
        d = drawings[a.member]
        bx, by, bw, bh = d.box
        k = box[2] / bw
        rise = RISE * (1 - ease((t - a.enter) / ENTER))
        body.append(f'<g opacity="{op:.3f}" transform="translate({box[0]:.2f} {box[1] + rise:.2f}) scale({k:.4f}) '
                    f'translate({-bx:.2f} {-by:.2f})">{cast.svg(d, shifts(a, t, d), look)}</g>')
        body.append(_value(a, t, box, op, col))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
            f'viewBox="0 0 {WIDTH} {HEIGHT}"><rect width="{WIDTH}" height="{HEIGHT}" fill="{col["paper"]}"/>'
            + "".join(body) + "</svg>")


def _value(a: Actor, t: float, box, op: float, col) -> str:
    shown = [(s, v) for s, v in a.values if s <= t]
    if not shown:
        return ""
    start, text = shown[-1]
    u = ease((t - start) / VALUE)
    w, h = len(text) * MONO * VALUE_FONT + VALUE_FONT, VALUE_FONT * 1.5
    x, y = box[0] + box[2] / 2 - w / 2, box[1] + box[3] + 12
    if docked(a, t):  # resting in another member: the value goes beside it, clear of the host's middle
        x, y = box[0] + box[2] + 12, box[1] + box[3] / 2 - h / 2
    elif y + h > HEIGHT - MARGIN_Y / 3:
        y = box[1] - 12 - h
    return (f'<g opacity="{op * u:.3f}"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
            f'rx="{h / 2:.1f}" fill="{col["paper"]}"/><text x="{x + w / 2:.1f}" y="{y + h * 0.68:.1f}" '
            f'font-family="Geist Mono" font-weight="500" font-size="{VALUE_FONT}" fill="{col["ink"]}" '
            f'text-anchor="middle">{escape(text)}</text></g>')


def _link(a: Actor, t: float, p, q, col) -> str:
    (ax, ay), (bx, by) = (p[0] + p[2] / 2, p[1] + p[3] / 2), (q[0] + q[2] / 2, q[1] + q[3] / 2)
    dx, dy = bx - ax, by - ay
    n = math.hypot(dx, dy) or 1.0

    def leave_box(b, sign):  # how far along the line its end clears a box
        hx, hy = b[2] / 2 + LINK_CLEAR, b[3] / 2 + LINK_CLEAR
        return min(hx / abs(dx) if dx else math.inf, hy / abs(dy) if dy else math.inf) * n

    s0, s1 = leave_box(p, 1), n - leave_box(q, -1)
    if s1 <= s0:
        return ""
    grow = ease((t - a.enter) / LINK)
    e = s0 + (s1 - s0) * grow
    op = min(ease((a.leave - t) / EXIT), 1.0) * light(a, t)
    return (f'<line x1="{ax + dx / n * s0:.1f}" y1="{ay + dy / n * s0:.1f}" x2="{ax + dx / n * e:.1f}" '
            f'y2="{ay + dy / n * e:.1f}" stroke="{col["ink"]}" stroke-width="{LINK_WIDTH}" '
            f'stroke-linecap="round" opacity="{op:.3f}"/>')


KEYWORDS = set("def return if elif else for while in not and or class import from as with try except "
               "let const var function fn pub match struct int void None True False null true false".split())
TOKEN = re.compile(r"(#.*|//.*)|(\"[^\"]*\"?|'[^']*'?)|(\b\d+\b)|([A-Za-z_]\w*)|(\s+)|(.)")


def _tokens(line: str, col) -> list[tuple[str, str]]:
    """A line as (text, colour): keywords in the accent, strings and numbers in the second, comments muted."""
    out = []
    for m in TOKEN.finditer(line):
        comment, string, number, word = m.group(1), m.group(2), m.group(3), m.group(4)
        c = (col["muted"] if comment else col["accent2"] if string or number else
             col["accent"] if word in KEYWORDS else col["ink"])
        out.append((m.group(0), c))
    return out


def _code(a: Actor, t: float, i: int, box, op: float, col) -> str:
    """A quiet editor panel: line numbers, the typed part of each line, and a marked line's band."""
    lines = len(a.typed)
    fs = (box[3] - 2 * CODE_PAD) / (lines * CODE_LINE)
    lh = fs * CODE_LINE
    x, y = box[0], box[1]
    out = [f'<g opacity="{op:.3f}"><rect x="{x:.1f}" y="{y:.1f}" width="{box[2]:.1f}" height="{box[3]:.1f}" rx="18" '
           f'fill="{col["ink"]}" fill-opacity="0.05" stroke="{col["muted"]}" stroke-opacity="0.6" stroke-width="2"/>']
    shown = [(s, r) for s, r in a.marks if s <= t]
    if shown:
        start, r = shown[-1]
        out.append(f'<rect x="{x + 8:.1f}" y="{y + CODE_PAD + r * lh:.1f}" width="{box[2] - 16:.1f}" height="{lh:.1f}" '
                   f'rx="8" fill="{col["accent"]}" opacity="{MARK * ease((t - start) / VALUE):.3f}"/>')
    for r, frames_of in enumerate(a.typed):
        n = bisect.bisect_right(frames_of, i)
        if not n:
            continue
        base = y + CODE_PAD + r * lh + lh * 0.7
        spans = [f'<tspan fill="{c}">{escape(p)}</tspan>' for p, c in _tokens(a.lines[r][:n], col)]
        out.append(f'<text x="{x + CODE_PAD:.1f}" y="{base:.1f}" font-family="Geist Mono" font-size="{fs:.1f}" '
                   f'fill="{col["muted"]}">{r + 1}</text>'
                   f'<text x="{x + CODE_PAD + CODE_GUTTER * MONO * fs:.1f}" y="{base:.1f}" font-family="Geist Mono" '
                   f'font-size="{fs:.1f}" xml:space="preserve">{"".join(spans)}</text>')
    return "".join(out) + "</g>"
