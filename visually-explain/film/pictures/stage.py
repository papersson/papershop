"""The stage: who is on screen, where, in which pose, at every moment of a chapter.

This is where the standards live as defaults (DESIGN.md, "What the stage decides"). `stage` turns a
chapter and its spoken sentences into a timeline of tracks; `frame` draws one moment of it as SVG.
Read top to bottom: the numbers, time, who, where, motion, the moment, the frame.
"""
from __future__ import annotations

import bisect
import dataclasses
import math
import random
import re
from dataclasses import dataclass
from xml.sax.saxutils import escape

from .. import cast, screens, story, words

FPS = 30
WIDTH, HEIGHT = 1920, 1080

# The numbers. Seconds, and pixels of the 1920x1080 frame.
LEAD_IN = 0.6       # quiet before the first word: the seam needs 0.05 s, the first picture a moment to arrive
GAP = 0.55          # between sentences of a beat: a natural sentence pause, all of it ours, since the voice
                    # comes trimmed of its own silence
REST = 1.6          # stillness after a beat: segmenting studies paused 2 s; old Studio settled 1.5-3 s
BREATH = 0.45       # after a beat's exits, before the next voice: the stage is clear before new words
HOLD = 2.0          # the last picture, held still: a consequence needs about a second to be seen
ENTER = 0.45        # an entrance, done as its change begins: old Studio's onsets took 0.3-0.6 s
EXIT = 0.45         # an exit: as calm as an entrance
RISE = 14           # an entrance rises this far into place: arrival without a whoosh
MOVE = 0.9          # a journey: old Studio's travels took 0.7-1.2 s
CAMERA = 1.1        # a camera move: slower than a member's journey, so the eye is carried, not pulled
WAIT = 1.3          # a member waiting above the part it goes into is at most this many times its resting size
LAND = 0.3          # the camera sets off this long after the change it frames has landed: one motion at a time
CLOSE = 1.8         # the closest the camera comes: a part held large, the stage around it still sensed
NEAR = 1.3          # a close shot brings its subject at least this much closer, or it is motion for nothing
SETTLE = 0.15       # after an arrival, the stage is framed again only if what is left would grow this much
MOVE_MIN = 0.5      # a journey squeezed by an early word still reads as carried, not thrown
LEAD = 0.35         # a move may set off this long before its sentence, inside the gap (< GAP)
ARC = 0.12          # a move bows upward by this fraction of its length: carried, not slid
POSE = 0.5          # a pose change, starting on its word
FADE = 0.35         # a value, a point, a mark or a line number comes and goes over this
LINK = 0.6          # a line grows from one member to the other, starting on its word
FOCUS = 0.35        # light and quiet change over this, ending as the sentence's first change begins
POINTED = 0.42      # the rest of a member while one of its parts is pointed at: "a little quiet"
TYPE_PACE = 0.12    # most seconds per character: a person typing code, about 8 characters a second
TYPE_JITTER = 0.35  # each interval varies by up to this fraction, drawn from the look's seed
TYPE_PAUSE = 2.2    # after punctuation and at a line's end a typist stops this many times longer
TYPE_SPACE = 0.6    # a space is quicker than a character, and silent: it changes no pixel
TYPE_SLACK = 0.15   # typing finishes this long before its sentence ends
SAFE = (0.88, 0.84)  # share of the frame's width and height an arrangement fills: large on a phone, clear of edges
GUTTER = 0.22       # between members, in units of a small member's size
REL = {"small": 1.0, "medium": 1.4, "wide": 3.6, "screen": 5.0}  # longest side (a wide member's width), relative: size is
                    # importance; a screen is read, so it takes most of the row
SCREEN_CLOSE = 2.6  # the closest the camera comes to a screen: its type at about 50 px, a field and its neighbours in view
SCREEN_CONTEXT = (90, 120)  # screen units kept around a pointed part, across and down: the field with the ones beside it
SCREEN_RING = 2.5   # px before the camera's zoom: about 6 px seen close, as a drawing's ring
TYPE_FIELD = 0.6    # s a value takes to be typed into a screen's field
VALUE_ROOM = 0.28   # kept under each row member for its value, relative like REL
DOCK_FILL = 0.85    # a member arriving in a part takes this share of the part's size
DOCK_MIN = 180      # px, and never less: a phone shows it at about 60 px, an app icon's size, so a drop in a pipe is seen
STACK = 1.06        # a second arrival rests this many of its heights above the first: a pile, not a smear
LINE = 2.0          # the film's one line width on screen, in pixels per unit of the look's stroke
VALUE_FONT = 46     # a value in Geist Mono; a phone shows 1080p at about a third
VALUE_MIN = 34      # px at 1080p: the least a value is ever shown at, the smallest type a phone reads at a third
NUMBER_FONT = 40    # a numbered part's digit, under the member: read on a phone, quieter than a value
CODE_FONT, CODE_FONT_MIN = 38, 32  # code read on a phone: never under 32 px at 1080p
CODE_LINE = 1.55    # line height in ems: code read while it is spoken needs air
CODE_PAD = 44
CODE_GUTTER = 3.0   # the line numbers' column, in ems
CODE_SHARE = 0.48   # a code panel is at least this share of the width: half the frame is the code's
MONO = 0.6          # Geist Mono's advance, in ems
MARK = 0.24         # opacity of a marked line's band
RING = 6            # the line around a pointed part, in pixels; it sits this far again outside the part
CUT = 14            # px of ground around a flat member resting in another: the gap of a paper cut-out
LINK_WIDTH, LINK_CLEAR = 6, 22  # a link's line, and how far short of each member's box it stops


@dataclass(frozen=True)
class Timeline:
    """A chapter with every time filled in. `frame(i)` is a pure function of this and nothing else."""
    seconds: float
    sentences: tuple[tuple[float, float], ...]  # when each sentence's speech starts and ends
    keys: tuple[float, ...]  # when each typed character appears and is heard
    look: cast.Look
    tracks: tuple  # Actor per member on stage, code block or link
    camera: tuple = ()  # (from, (centre x, centre y, zoom)): where the camera heads at each time; none is the whole stage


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
    values: tuple[tuple[float, float, str], ...] = ()  # (starts, ends, text)
    points: tuple[tuple[float, float, str, str], ...] = ()  # (starts, ends, part, value)
    light: tuple[tuple[float, float], ...] = ()  # (reached at, level); starts lit
    typed: tuple[tuple[int, ...], ...] = ()  # code: per line, the frame each character first shows on
    marks: tuple[tuple[float, int], ...] = ()  # code: (starts, line index)
    ends: tuple[str, str] = ()  # link: from, to
    lines: tuple[str, ...] = ()  # code: its text
    fills: tuple[tuple[float, str, str], ...] = ()  # screen: (starts, part, value) typed into a field, kept there


def _thin(value: str) -> str:
    """A number and its unit (a symbol, or up to three letters: °C, %, bar, ms) are one thing: a thin
    space between them, as a full mono space reads as two. "2 keys" is a count and keeps its space."""
    return re.sub(r"(?<=\d) (?=(?:[^\w\s]\w{0,2}|[A-Za-zµ]{1,3})(?!\w))", "\u2009", value or "")


def ease(u: float) -> float:
    """Smootherstep: no speed and no acceleration at either end, so nothing jolts or bounces."""
    u = min(max(u, 0.0), 1.0)
    return u * u * u * (u * (6 * u - 15) + 10)


def _window(t: float, t0: float, t1: float) -> float:
    """1 between t0 and t1, easing in and out over FADE at each end."""
    return ease((t - t0) / FADE) * ease((t1 - t) / FADE)


# Time ---------------------------------------------------------------------------------------------

def _times(chapter: story.Chapter, spoken: list[words.Spoken]):
    """Each sentence's speech (start, end), when each beat's stage is cleared, and the chapter's length."""
    from . import frames  # frames imports this module; ALIGN is its business
    spans, beat_out, t, ss = [], {}, LEAD_IN, chapter.sentences
    for k, (s, sp) in enumerate(zip(ss, spoken)):
        spans.append((t, t + sp.seconds))
        same = k + 1 < len(ss) and ss[k + 1].beat == s.beat
        t = spans[-1][1] + (GAP if same else REST + EXIT + BREATH)
        if not same:  # a beat's members are gone when its rest is over
            beat_out[s.beat] = t - BREATH if k + 1 < len(ss) else math.inf
    n = math.ceil((spans[-1][1] + HOLD) * FPS / frames.ALIGN) * frames.ALIGN  # the held end grows to fill the seam
    return spans, beat_out, n / FPS


# Who ----------------------------------------------------------------------------------------------

def _named(c: story.Change) -> list[str]:
    """The actors a change names: its subject, where it goes, what it links to."""
    out = [c.who] if c.who else []
    if c.verb == "move" and c.what != "home":
        out.append(c.what.split(".")[0])
    if c.verb == "link":
        out.append(c.what)
    return out


def _beats(chapter) -> tuple[list[str], dict[str, set]]:
    """Actors in order of first naming, and the beats that name each. A member resting in another is
    named whenever its host is, and the host whenever it is: they leave together."""
    order, beats, dock = [], {}, {}
    for s in chapter.sentences:
        for c in s.changes:
            for a in _named(c):
                order += [] if a in beats else [a]
                beats.setdefault(a, set()).add(s.beat)
            if c.verb == "move":
                dock[c.who] = "" if c.what == "home" else c.what.split(".")[0]
    for a, host in dock.items():
        if host:
            beats[a] = beats[host] = beats[a] | beats[host]
    return order, beats


# Where --------------------------------------------------------------------------------------------

def _extent(d: cast.Drawing, part: str) -> tuple[float, float, float, float]:
    """A part's box in drawing units, nested parts and rep/ring copies included: to size an arrival
    and place a number, never drawn."""
    pts = []

    def walk(pid, m):
        for tag, attrs in re.findall(r"<(\w+) ([^>]*?)/>", d.parts[pid]):
            at = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
            if "data-part" in at:
                walk(at["data-part"], m)
                continue
            n = [float(v) for v in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", at.get("transform", ""))]
            mm = _mul(m, n) if len(n) == 6 else m
            f = lambda k: float(at.get(k, 0))
            if tag == "rect":
                xy = [(f("x"), f("y")), (f("x") + f("width"), f("y") + f("height"))]
            elif tag == "ellipse":
                xy = [(f("cx") - f("rx"), f("cy") - f("ry")), (f("cx") + f("rx"), f("cy") + f("ry"))]
            else:
                v = [float(x) for x in re.findall(r"-?\d*\.?\d+", at.get("points", "") + " " +
                                                  re.sub(r"[Aa][^A-Za-z]*", " ", at.get("d", "")).translate(
                                                      str.maketrans("MLCQSTZHVmlcqstzhv", " " * 18)))]
                xy = list(zip(v[0::2], v[1::2]))
            pts.extend((mm[0] * x + mm[2] * y + mm[4], mm[1] * x + mm[3] * y + mm[5]) for x, y in xy)

    walk(part, (1, 0, 0, 1, 0, 0))
    if not pts:
        px, py = d.pivots[part]
        return (px - 10, py - 10, 20, 20)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(max(xs) - min(xs), 1.0), max(max(ys) - min(ys), 1.0))


def _mul(m, n):
    a, b, c, d, e, f = m
    return (a * n[0] + c * n[1], b * n[0] + d * n[1], a * n[2] + c * n[3], b * n[2] + d * n[3],
            a * n[4] + c * n[5] + e, b * n[4] + d * n[5] + f)


def _docked_size(d: cast.Drawing, part: str, mover: cast.Drawing) -> float:
    """A mover's width resting in a part, in the host's drawing units."""
    _, _, pw, ph = _extent(d, part) if part else (0, 0, d.box[2] / 2, d.box[3] / 2)
    return DOCK_FILL * min(pw, ph * mover.box[2] / mover.box[3])


def _code_size(code: story.Code) -> tuple[float, float]:
    """A code panel: half the frame or more, the font shrinking (not under CODE_FONT_MIN) before it
    outgrows the safe width, and only as tall as its lines."""
    cols = max((len(l) for l in code.lines), default=1) + CODE_GUTTER
    fs = max(CODE_FONT_MIN, min(CODE_FONT, (WIDTH * SAFE[0] - 2 * CODE_PAD) / (cols * MONO)))
    return max(cols * MONO * fs + 2 * CODE_PAD, WIDTH * CODE_SHARE), len(code.lines) * CODE_LINE * fs + 2 * CODE_PAD


def _layout(group, plan, drawings, stacks, waits, home_time) -> dict[str, tuple]:
    """Places for actors that share the stage. Code takes the right half; wide members a band at the
    bottom; the rest a row above it in order of arrival. The arrangement is then scaled and centred
    to fill the safe area, so one member alone is large and in the middle. A member that enters only
    to go into another waits above its destination instead of holding a cell, when there is room."""
    if any(t.split(".")[0] not in group or t.split(".")[0] in waits for t in waits.values()):
        return None  # a member waits above a host that is on stage, or not at all
    code = [a for a in group if a in plan.code]
    size = lambda a: plan.cast[a.split(":")[0]].size
    wide = [a for a in group if a not in code and size(a) == "wide"]
    row = [a for a in group if a not in code and a not in wide and a not in waits]
    nat = {}
    for a in group:
        if a in code:
            continue
        _, _, bw, bh = drawings[a.split(":")[0]].box
        k = REL[size(a)] / (bw if size(a) == "wide" else max(bw, bh))
        nat[a] = (bw * k, bh * k, stacks.get(a, 0.0) * k)  # width, height, room kept above for a pile
    for a, target in waits.items():  # a waiter is about the size it will rest at, so its host stays large
        host, part = target.split(".", 1)
        hd, md = drawings[host.split(":")[0]], drawings[a.split(":")[0]]
        hk = nat[host][0] / hd.box[2]
        f = min(1.0, WAIT * _docked_size(hd, part, md) * hk / nat[a][0])
        nat[a] = (nat[a][0] * f, nat[a][1] * f, nat[a][2] * f)
    places = {}
    W, H = WIDTH * SAFE[0], HEIGHT * SAFE[1]
    x0, y0 = (WIDTH - W) / 2, (HEIGHT - H) / 2
    if code:  # one code block takes the side; a second goes under it
        sizes = [_code_size(plan.code[a]) for a in code]
        cw, y = max(w for w, _ in sizes), (HEIGHT - sum(h for _, h in sizes)) / 2
        cx = x0 + W - cw if len(code) < len(group) else (WIDTH - cw) / 2
        for a, (_, h) in zip(code, sizes):
            places[a], y = (cx, y, cw, h), y + h
        W = cx - x0 - 60  # px between the code and the drawings
    rw = sum(nat[a][0] for a in row) + GUTTER * max(0, len(row) - 1)
    under = VALUE_ROOM if any(not drawings[a.split(":")[0]].label for a in row) else 0.0  # a labelled member's value is on it
    rh = max((nat[a][1] + nat[a][2] for a in row), default=0) + (under if row else 0)
    bh = sum(nat[a][1] + nat[a][2] for a in wide) + GUTTER * max(0, len(wide) - 1)
    aw, ah = max([rw] + [nat[a][0] for a in wide]), rh + bh + (GUTTER if row and wide else 0)
    # A waiter hangs over its host's top, in the room kept there for the pile it is about to join: only
    # what reaches higher than that room takes height from the arrangement.
    over = max([nat[a][1] + GUTTER / 2 - nat[t.split(".")[0]][2] for a, t in waits.items()] + [0])
    if nat and aw > 0:
        s = min(W / aw, H / (ah + over))
        left, top = x0 + (W - aw * s) / 2, y0 + (H - (ah + over) * s) / 2 + over * s
        x = left + (aw - rw) * s / 2
        for a in row:
            w, h, room = (v * s for v in nat[a])
            places[a] = (x, top + (rh * s - under * s - h - room) / 2 + room, w, h)
            x += w + GUTTER * s
        y = top + ah * s - bh * s
        for a in wide:
            w, h, room = (v * s for v in nat[a])
            places[a] = (left + (aw * s - w) / 2, y + room, w, h)
            y += h + room + GUTTER * s
        for a, target in waits.items():  # above the part it will go into, clear of its host's pile
            host, part = target.split(".", 1)
            if host not in places or host in waits:
                return None
            d, (hx, hy, hw, hh) = drawings[host.split(":")[0]], places[host]
            k = hw / d.box[2]
            w, h, _ = (v * s for v in nat[a])
            f = max(1.0, DOCK_MIN / w)  # it waits at no less than the size it will rest at
            w, h = w * f, h * f
            px = hx + (d.pivots[part][0] - d.box[0]) * k
            places[a] = (px - w / 2, hy - GUTTER * s / 2 - h, w, h)
            if places[a][1] < 0 or places[a][0] < 0 or places[a][0] + w > WIDTH:
                return None
    for i, a in enumerate(group):
        for b in group[i + 1:]:
            ta, tb = home_time[a], home_time[b]
            if ta[0] < tb[1] and tb[0] < ta[1] and _overlaps(places[a], places[b]):
                if a in waits or b in waits:
                    return None  # no room to wait there: the caller gives it a cell
                raise ValueError(f"stage: {a} and {b} overlap at {places[a]} and {places[b]}")
    return places


def _overlaps(p, q) -> bool:
    return p[0] < q[0] + q[2] and q[0] < p[0] + p[2] and p[1] < q[1] + q[3] and q[1] < p[1] + p[3]


# Motion: building the tracks ----------------------------------------------------------------------

def stage(chapter: story.Chapter, plan: story.Plan, drawings: dict[str, cast.Drawing],
          spoken: list[words.Spoken], look: cast.Look) -> Timeline:
    if len(spoken) != len(chapter.sentences):
        raise ValueError(f"stage: {len(chapter.sentences)} sentences but {len(spoken)} spoken")
    spans, beat_out, seconds = _times(chapter, spoken)
    order, beats = _beats(chapter)
    changes = [(k, c) for k, s in enumerate(chapter.sentences) for c in s.changes]

    # When each change begins and lands, and when each actor arrives, leaves, and stops being at home.
    onset, enter, first_move, stacks = {}, {}, {}, {}
    for k, c in changes:
        t = spans[k][0] + (spoken[k].starts[c.word] if c.word is not None else 0.0)
        t0 = min(max(t - MOVE, spans[k][0] - LEAD), t - MOVE_MIN) if c.verb == "move" else t
        onset[id(c)] = (t0, t)  # a move arrives on its word, so it sets off earlier
        for a in _named(c):
            enter[a] = min(enter.get(a, math.inf), t0 - ENTER)  # there before anything lands in it
        if c.verb == "move":
            first_move.setdefault(c.who, (k, c.what))
            if "." in c.what:  # a pile grows upward from the part: room is kept above the host
                host, part = c.what.split(".", 1)
                d = drawings[host.split(":")[0]]
                n = len({e.who for _, e in changes if e.verb == "move" and e.what == c.what  # only like things pile,
                         and e.who.split(":")[0] == c.who.split(":")[0]})  # and one thing coming back is no pile
                h = _docked_size(d, part, drawings[c.who.split(":")[0]]) * \
                    drawings[c.who.split(":")[0]].box[3] / drawings[c.who.split(":")[0]].box[2]
                top = d.pivots[part][1] - h / 2 - (n - 1) * h * STACK
                stacks[host] = max(stacks.get(host, 0.0), d.box[1] - top)
    leave = {a: min(max(beat_out[b] for b in beats[a]), seconds + EXIT) for a in order}
    for k, c in changes:
        if c.verb == "exit":
            leave[c.who] = onset[id(c)][0] + EXIT
    # Never an empty screen under speech: when a sentence starts on an empty stage, the first member it
    # names is already there as its first word is said; its change still lands on its own word.
    for k, sen in enumerate(chapter.sentences):
        t, named = spans[k][0], [a for c in sen.changes for a in _named(c)]
        if named and not any(enter[a] + ENTER <= t < leave[a] for a in order):
            enter[named[0]] = min(enter[named[0]], t - ENTER)
    actors = [a for a in order if "--" not in a]
    home_time = {a: (enter[a], onset[id(next(c for _, c in changes if c.verb == "move" and c.who == a))][0]
                     if a in first_move else leave[a]) for a in actors}
    first_said = {}
    for k, c in changes:
        for a in _named(c):
            first_said.setdefault(a, k)
    first_beat = {a: chapter.sentences[first_said[a]].beat for a in actors}  # its own, not its host's
    waits = {a: w for a, (k, w) in first_move.items() if "." in w and a not in plan.code
             and plan.cast[a.split(":")[0]].size != "wide" and chapter.sentences[k].beat == first_beat[a]
             and not any(c.who == a and c.what == "home" for _, c in changes)}

    # Places are solved for each beat from who is on stage in it, and kept through the beat. In the
    # reset after a beat's rest, a member that stays glides to its new place, and what rests in it goes along.
    homes, first_home, pos = {}, {}, {}
    tr = {a: dict(moves=[], poses=[], values=[], points=[], typed=None, marks=[], fills=[]) for a in actors}
    lights, links, keys = {a: [] for a in actors}, {}, []

    comes_home = {(c.who, s.beat) for s in chapter.sentences for c in s.changes if c.verb == "move" and c.what == "home"}

    def carry(a, old, new, t0, t1):
        """What rests in a member goes along when it moves, and what rests in that."""
        k = new[2] / old[2]
        for o, q in list(pos.items()):
            if q[3].split(".")[0] == a:
                nq = (new[0] + (q[0] - old[0]) * k, new[1] + (q[1] - old[1]) * k, q[2] * k)
                tr[o]["moves"].append(Move(t0, t1, q[:3], nq, q[3]))
                pos[o] = (*nq, q[3])
                carry(o, q[:3], nq, t0, t1)

    def reframe(b, start, until, t0, t1, settle=False):
        # Who shares this beat's stage: not one already arriving for the next beat in this one's rest.
        here = [a for a in actors if enter[a] < until and leave[a] > start and chapter.sentences[first_said[a]].beat <= b
                and (not (a in pos and pos[a][3]) or (a, b) in comes_home)]
        w = {a: t for a, t in waits.items() if a in here and first_beat[a] == b}
        while (places := _layout(here, plan, drawings, stacks, w, home_time)) is None:
            w.pop(next(iter(w)))  # the first that cannot wait above its destination gets a cell of its own
        if settle and all(abs(p[2] / homes[a][2] - 1) < SETTLE and abs(p[0] + p[2] / 2 - homes[a][0] - homes[a][2] / 2)
                          < SETTLE * WIDTH / 4 for a, p in places.items() if a in homes):
            return  # neither larger nor nearer the middle: moving would be motion for nothing
        for a, p in places.items():
            new = (p[0] + p[2] / 2, p[1] + p[3] / 2, p[2])
            if a in pos and pos[a][3]:  # resting in another, home later in this beat: a cell is kept to come back to
                homes[a] = p
                continue
            if a in pos and homes[a] != p:
                tr[a]["moves"].append(Move(t0, t1, pos[a][:3], new))
                carry(a, pos[a][:3], new, t0, t1)
            if a not in pos or homes[a] != p:
                pos[a] = (*new, "")
            homes[a] = p
            first_home.setdefault(a, p)

    # A beat is framed for who is on stage so far, and framed again when a sentence brings someone new:
    # what is there first is large while it is alone, and makes room as the others arrive.
    docks = {k for k, s in enumerate(chapter.sentences) for c in s.changes if c.verb == "move" and "." in c.what}
    news = [k for k, s in enumerate(chapter.sentences) if k == 0 or s.beat != chapter.sentences[k - 1].beat
            or any(first_said.get(a) == k for c in s.changes for a in _named(c) if a in tr) or k - 1 in docks]
    for k, s in enumerate(chapter.sentences):
        if k in news:
            later = [j for j in news if j > k and chapter.sentences[j].beat == s.beat]
            until = min([enter[a] for a in actors if first_said.get(a) == later[0]],
                        default=spans[later[0]][0]) if later else beat_out[s.beat]
            if k == 0 or s.beat != chapter.sentences[k - 1].beat:
                reframe(s.beat, spans[k][0], until, spans[k][0] - BREATH - EXIT, spans[k][0] - 0.1)
            elif any(first_said.get(a) == k for a in actors):  # the others make room in the pause before, begun
                arrive = min(enter[a] for a in actors if first_said.get(a) == k)  # before the newcomer shows,
                t0 = min(spans[k - 1][1] + 0.05, arrive - ENTER / 2)  # so it never fades in over one of them
                reframe(s.beat, arrive, until, t0, max(t0 + MOVE_MIN, arrive + ENTER))
            else:  # something went into another and left its place: what is left grows into the room as soon
                # as it has landed, so the pair is large for the rest of the sentence that put it there
                t0 = max(onset[id(c)][1] for c in chapter.sentences[k - 1].changes if c.verb == "move") + LAND
                reframe(s.beat, spans[k][0], until, t0, t0 + MOVE, settle=True)
        now, out = set(), beat_out[s.beat]
        for c in s.changes:
            (t0, t1), me = onset[id(c)], tr.get(c.who)
            now.update(_named(c))
            if c.verb == "pose":
                last = me["poses"][-1][2] if me["poses"] else None
                if last is None and enter[c.who] + ENTER >= t0 - 1e-9:  # it arrives with this change, in this pose
                    me["poses"].append((-1.0, c.what, c.what))
                else:  # it was there already, in its plan's first pose: the change happens on its word
                    me["poses"].append((t0, last or plan.cast[c.who.split(":")[0]].poses[0], c.what))
            elif c.verb == "point":
                typeset = drawings[c.who.split(":")[0]].screen is not None
                if typeset and c.value:  # typed into the field, and it stays there
                    me["fills"].append((t0, c.what, c.value))
                me["points"].append((t0, spans[k][1] + FADE, c.what, "" if typeset else _thin(c.value)))
            elif c.verb == "move":
                me["moves"].append(_move(c, t0, t1, pos, homes, drawings))
                pos[c.who] = (*me["moves"][-1].b, c.what if c.what != "home" else "")
            elif c.verb == "link":
                links[f"{c.who}--{c.what}"] = (t0, min(leave[c.who], leave[c.what]), (c.who, c.what))
                lights[f"{c.who}--{c.what}"] = []
                now.add(f"{c.who}--{c.what}")
            elif c.verb == "type":
                me["typed"] = _type(plan.code[c.who], c.what, t0, spans[k][1] - TYPE_SLACK, me["typed"],
                                    random.Random(f"{look.seed}:{c.who}:{k}"), keys)
            elif c.verb == "mark":
                me["marks"].append((t0, int(c.what) - 1))
            if c.value and c.verb == "pose":  # a value lasts its beat, unless a later one replaces it
                vs = me["values"]
                if vs and vs[-1][1] > t0:
                    vs[-1] = (vs[-1][0], t0, vs[-1][2])
                vs.append((t0, out, _thin(c.value)))
        if now:  # this sentence's changes are lit, with whatever rests in them; the rest go quiet
            lit = now | {a for a, p in pos.items() if p[3].split(".")[0] in now}
            focus = min(onset[id(c)][0] for c in s.changes)
            for a, ev in lights.items():
                level = 1.0 if a in lit else look.quiet
                if (ev[-1][1] if ev else 1.0) != level:
                    ev.append((focus, level))

    out = []
    for a in actors:
        me, member = tr[a], a.split(":")[0]
        if member in plan.code:
            lines = plan.code[member].lines
            typed = tuple(f if f else (0,) * len(lines[r])  # lines nobody types are there from the start
                          for r, f in enumerate(me["typed"] or [()] * len(lines)))
            out.append(Actor(a, member, "code", first_home[a], enter[a], leave[a], light=tuple(lights[a]),
                             typed=typed, marks=tuple(me["marks"]), lines=lines))
        else:
            first = plan.cast[member].poses[0]
            out.append(Actor(a, member, "drawing", first_home[a], enter[a], leave[a], tuple(me["moves"]),
                             tuple(me["poses"]) or ((-1.0, first, first),), tuple(me["values"]),
                             tuple(me["points"]), tuple(lights[a]), fills=tuple(me["fills"])))
    out += [Actor(lid, lid, "link", (0, 0, 0, 0), t0, t1, light=tuple(lights[lid]), ends=ends)
            for lid, (t0, t1, ends) in links.items()]
    wide = {a for a in actors if a not in plan.code and plan.cast[a.split(":")[0]].size == "wide"}
    return Timeline(seconds, tuple(spans), tuple(sorted(set(keys))), look, tuple(out),
                    _camera(chapter, spans, onset, out, drawings, wide))


def _union(p, q):
    x0, y0 = min(p[0], q[0]), min(p[1], q[1])
    return (x0, y0, max(p[0] + p[2], q[0] + q[2]) - x0, max(p[1] + p[3], q[1] + q[3]) - y0)


def _reach(a: Actor, t: float, box, d: cast.Drawing, boxes) -> tuple:
    """A member's box with the values it shows at t: what a view must hold to hold the member."""
    pill = lambda text: (len(text) * MONO * VALUE_FONT + VALUE_FONT, VALUE_FONT * 1.5)
    for s, e, part, text in a.points:
        if text and s - FADE < t < e + FADE:
            x, y, w, _ = _extent(d, part)
            k = box[2] / d.box[2]
            pw, ph = pill(text)
            box = _union(box, (box[0] + (x - d.box[0] + w / 2) * k - pw / 2, box[1] + (y - d.box[1]) * k - 2 * RING - 10 - ph, pw, ph))
    for s, e, text in a.values:
        if s - FADE < t < e + FADE and not d.label:
            pw, ph = pill(text)
            hid = docked(a, t).split(".")[0]
            box = _union(box, _beside(a.id, box, hid, text, boxes) if hid in boxes else
                         (box[0] + box[2] / 2 - pw / 2, box[1] + box[3] + 14, pw, ph))
    return box


def _beside(me: str, box, host: str, text: str, boxes) -> tuple:
    """Where a resting member's value goes: beside its host, outside it, level with the member; under the
    host when that would leave the frame or cover another member."""
    pw, ph, hb = len(text) * MONO * VALUE_FONT + VALUE_FONT, VALUE_FONT * 1.5, boxes[host]
    r = (hb[0] + hb[2] + 16, box[1] + box[3] / 2 - ph / 2, pw, ph)
    if r[0] + pw <= WIDTH and not any(_overlaps(r, b) for i, b in boxes.items() if i not in (me, host)):
        return r
    return (hb[0] + hb[2] / 2 - pw / 2, hb[1] + hb[3] + 14, pw, ph)


def _camera(chapter, spans, onset, tracks, drawings, wide) -> tuple:
    """At most one close shot a beat, so a phone reads what rests in a part: it starts where the beat
    points at a part, puts something in one, or changes something resting in one, follows that host
    through the beat, and goes back to the whole stage before anyone new arrives or the beat rests.
    A shot frames its whole host, centred, with margin (a wide host: the part and its neighbours, cut
    only at its ends), and every other member is wholly in view or wholly out; a shot that cannot keep
    that is not taken. The film ends on the whole stage: the last picture is the whole mechanism."""
    byid, keys, home = {a.id: a for a in tracks}, [], (WIDTH / 2, HEIGHT / 2, 1.0)
    look = Timeline(0, (), (), None, tracks)

    def aim(t, host, part):
        a, d = byid.get(host), drawings.get(host.split(":")[0])
        if a is None or d is None:
            return None
        t += CAMERA
        seen = {o.id: (o, ob) for o, ob, _ in scene(look, t)}
        boxes = {i: ob for i, (_, ob) in seen.items()}
        hb = boxes.get(host) or place(a, t)
        box, k = hb, hb[2] / d.box[2]
        close = CLOSE
        if d.screen is not None and part in d.pivots:  # a screen is read: the field and those around it, close
            x, y, w, h = _extent(d, part)
            cxm, cym = SCREEN_CONTEXT
            box, close = (hb[0] + (x - cxm) * k, hb[1] + (y - cym) * k, (w + 2 * cxm) * k, (h + 2 * cym) * k), SCREEN_CLOSE
        elif host in wide and part in d.pivots:  # the part with a neighbour each side, the host's whole height
            sib = sorted((p for p in d.nesting if d.nesting[p] == d.nesting.get(part, "")), key=lambda p: d.pivots[p][0])
            i = sib.index(part) if part in sib else 0
            ext = [_extent(d, p) for p in sib[max(0, i - 1):i + 2]] or [_extent(d, part)]
            x0, x1 = min(e[0] for e in ext), max(e[0] + e[2] for e in ext)
            box = (hb[0] + (x0 - d.box[0]) * k, hb[1], (x1 - x0) * k, hb[3])
        inside = {host}
        for i, (o, ob) in seen.items():  # what rests in it is part of the shot
            dock = docked(o, t)
            if dock.split(".")[0] == host and (host not in wide or dock == f"{host}.{part}"):
                box, _ = _union(box, _reach(o, t, ob, drawings[o.member], boxes)), inside.add(i)
        if host not in wide and d.screen is None:
            box = _union(box, _reach(a, t, hb, d, boxes))
        cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
        z = min(close, WIDTH * SAFE[0] / box[2], HEIGHT * SAFE[1] / box[3])  # framed as the stage frames its arrangement
        while z >= NEAR:
            vx, vy = WIDTH / (2 * z), HEIGHT / (2 * z)
            cut = lambda b: not (b[0] + b[2] <= cx - vx or b[0] >= cx + vx or b[1] + b[3] <= cy - vy or b[1] >= cy + vy) \
                and not (b[0] >= cx - vx and b[0] + b[2] <= cx + vx and b[1] >= cy - vy and b[1] + b[3] <= cy + vy)
            if not any(cut(ob) for i, (o, ob) in seen.items() if i not in inside and o.kind != "link"):
                return cx, cy, z
            z /= 1.04  # a wider view, until whoever was cut is wholly in it
        return None

    def hit(k):
        hs = []
        for c in chapter.sentences[k].changes:
            t = onset[id(c)][1]
            if c.verb == "point" or (c.verb == "move" and "." in c.what):
                hs.append((t, c.who if c.verb == "point" else c.what.split(".")[0], c.what.split(".")[-1], c.verb))
            elif c.verb == "pose" and c.who in byid and (dock := docked(byid[c.who], t)):
                hs.append((t, *dock.split(".", 1), "point"))  # a change to what rests in a part is about that part
        return hs[-1] if hs else None

    ss, first = chapter.sentences, {}
    for k, s in enumerate(ss):
        for c in s.changes:
            for a in _named(c):
                first.setdefault(a, k)
    for b in range(len(chapter.beats)):
        ks = [k for k, s in enumerate(ss) if s.beat == b]
        hits = {k: h for k in ks if (h := hit(k))}
        if not hits:
            continue
        k0 = next((k for k, h in hits.items() if h[3] == "point"), min(hits))
        host, shot, end = hits[k0][1], [], None
        for k in ks[ks.index(k0):]:
            new = k != k0 and any(first[a] == k for c in ss[k].changes for a in _named(c) if a in first)
            if new:  # a newcomer needs the whole stage to arrive on
                end = spans[k - 1][1] + 0.05
                break
            if k in hits and hits[k][1] == host:
                shot.append((hits[k][0] + LAND, aim(*hits[k][:3])))  # after it lands, not with it
                continue
            t = spans[k][0]
            if k != k0 and not all(a == host or docked(byid[a], t).startswith(host + ".") if a in byid else False
                                   for c in ss[k].changes for a in _named(c)):
                end = spans[k - 1][1] + 0.05  # someone else is the subject now: the whole stage again
                break
        shot = [(t, a) for t, a in shot if a]
        if not shot:
            continue
        keys += shot
        last = spans[ks[-1]][1] + (REST * 0.6 if b + 1 < len(chapter.beats) else 0.05)  # the end is held on the whole
        keys.append((end if end is not None else last, home))
    return tuple(sorted(keys, key=lambda e: e[0]))


def camera(timeline: Timeline, t: float) -> tuple[float, float, float]:
    """The camera at time t: centre and zoom, eased from where it was toward each new aim over CAMERA."""
    at, frm, to, start = (WIDTH / 2, HEIGHT / 2, 1.0), None, None, 0.0
    for when, aim in timeline.camera:
        if when > t:
            break
        if to is not None:  # a new aim before the last was reached starts from where the camera is
            u = ease((when - start) / CAMERA)
            at = tuple(p + (q - p) * u for p, q in zip(frm, to))
        frm, to, start = at, aim, when
    if to is None:
        return at
    u = ease((t - start) / CAMERA)
    return tuple(p + (q - p) * u for p, q in zip(frm, to))


def _move(c, t0, t1, pos, homes, drawings) -> Move:
    """A journey from where the actor is to its home, or into a part of another member: centred on
    the part's pivot, sized to the part, piled above whoever already rests there."""
    cx, cy, w, _ = pos[c.who]
    hx, hy, hw, hh = homes[c.who]
    if c.what == "home":
        return Move(t0, t1, (cx, cy, w), (hx + hw / 2, hy + hh / 2, hw))
    host, _, part = c.what.partition(".")
    d, mover = drawings[host.split(":")[0]], drawings[c.who.split(":")[0]]
    hc = pos.get(host, (homes[host][0] + homes[host][2] / 2, homes[host][1] + homes[host][3] / 2, homes[host][2]))
    W = hc[2]  # where the host is now: it may itself rest in another
    x, y, k = hc[0] - W / 2, hc[1] - W * homes[host][3] / homes[host][2] / 2, W / d.box[2]
    px, py = d.pivots[part] if part else (d.box[0] + d.box[2] / 2, d.box[1] + d.box[3] / 2)
    tw = max(min(hw, _docked_size(d, part, mover) * k), DOCK_MIN)
    here = [(a, p) for a, p in pos.items() if a != c.who and p[3] == c.what]
    like = [p for a, p in here if a.split(":")[0] == c.who.split(":")[0]]
    ty = y + (py - d.box[1]) * k - len(like) * tw * hh / hw * STACK
    other = [p for a, p in here if a.split(":")[0] != c.who.split(":")[0]]
    if other:  # something else rests there: arrive beside it, touching, never over it (a finger on a tag),
        # on the side its own parts reach toward: a fingertip drawn at the left comes in from the right
        tips = [mover.pivots[p][0] for p in mover.nesting] or [mover.box[0] + mover.box[2] / 2]
        side = 1 if sum(tips) / len(tips) < mover.box[0] + mover.box[2] / 2 else -1
        q = max(other, key=lambda p: side * p[0] + p[2] / 2)
        return Move(t0, t1, (cx, cy, w), _framed(q[0] + side * (q[2] / 2 + tw * 0.45), q[1], tw, hh / hw), c.what)
    return Move(t0, t1, (cx, cy, w), _framed(x + (px - d.box[0]) * k, ty, tw, hh / hw), c.what)


def _framed(x, y, w, aspect):
    """A resting place nudged wholly into the frame: one at the floor's size in a part at its host's
    edge would otherwise hang out of the picture."""
    h = w * aspect
    return (min(max(x, w / 2), WIDTH - w / 2), min(max(y, h / 2), HEIGHT - h / 2), w)


def _type(code: story.Code, lines: str, t0: float, t1: float, typed, rnd: random.Random, keys: list):
    """Frames on which each character of the lines appears: a person's rhythm from a seed, sped up
    only as much as the sentence needs. Each shown character is one key, on a frame of its own."""
    lo, _, hi = lines.partition("-")
    rows = range(int(lo) - 1, int(hi or lo))
    typed = [list(r) for r in typed] if typed else [[] for _ in code.lines]
    steps = []  # (row, weight, is a key)
    for r in rows:
        text, typed[r] = code.lines[r], []
        indent = len(text) - len(text.lstrip())
        for i, ch in enumerate(text):
            if i < indent or ch == " ":  # indentation comes with the first character; a space is silent
                steps.append((r, 0.0 if i < indent else TYPE_SPACE, False))
            else:
                pause = TYPE_PAUSE if i == len(text) - 1 or ch in ",:;.)" else 1.0
                steps.append((r, rnd.uniform(1 - TYPE_JITTER, 1 + TYPE_JITTER) * pause, True))
    pace = min(TYPE_PACE, (t1 - t0) / max(1e-9, sum(w for _, w, _ in steps)))
    t, last, waiting = t0, math.ceil(t0 * FPS) - 1, []
    for r, w, key in steps:
        waiting.append(r)
        if key:
            last = max(last + 1, math.ceil(t * FPS))
            keys.append(last / FPS)
            for rr in waiting:
                typed[rr].append(last)
            waiting = []
        t += w * pace
    for rr in waiting:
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
    for i, m in enumerate(a.moves):
        if t < m.t0:
            break
        u = ease((t - m.t0) / (m.t1 - m.t0))
        (ax, ay, aw), (bx, by, bw) = m.a, m.b
        if i and a.moves[i - 1].t1 > m.t0:  # set off before the last journey ended: from where it is, not a jump
            px, py, pw, ph = place(dataclasses.replace(a, moves=a.moves[:i]), m.t0)
            ax, ay, aw = px + pw / 2, py + ph / 2, pw
        mx, my = (ax + bx) / 2, min(ay, by) - ARC * math.hypot(bx - ax, by - ay)
        cx = (1 - u) ** 2 * ax + 2 * u * (1 - u) * mx + u * u * bx
        cy = (1 - u) ** 2 * ay + 2 * u * (1 - u) * my + u * u * by
        cw = aw + (bw - aw) * u
    ch = cw * h / w  # an arc bows up, never out of the picture
    cx, cy = min(max(cx, cw / 2), WIDTH - cw / 2), min(max(cy, ch / 2), HEIGHT - ch / 2)
    return cx - cw / 2, cy - ch / 2, cw, ch


def docked(a: Actor, t: float) -> str:
    return next((m.dock for m in reversed(a.moves) if t >= m.t0), "")


def shifts(a: Actor, t: float, d: cast.Drawing) -> dict[str, cast.Shift]:
    """The parts' shifts at time t, eased between the pose before and the pose after."""
    _, frm, to = a.poses[0]
    u = 1.0
    for start, f, g in a.poses:
        if t < start:
            break
        frm, to, u = f, g, ease((t - start) / POSE)
    pa, pb = d.poses.get(frm, {}), d.poses.get(to, {})
    mix = lambda p, q: p + (q - p) * u
    return {p: cast.Shift(mix(s.x, e.x), mix(s.y, e.y), mix(s.turn, e.turn), mix(s.scale, e.scale),
                          mix(s.opacity, e.opacity), e.fill if u >= 0.5 else s.fill)
            for p in sorted(set(pa) | set(pb)) for s, e in [(pa.get(p, cast.Shift()), pb.get(p, cast.Shift()))]}


def scene(timeline: Timeline, t: float):
    """Everyone visible at time t: (actor, box, opacity), back to front. What `frame` draws and tests measure."""
    byid = {a.id: a for a in timeline.tracks}
    out = []
    for a in timeline.tracks:
        p = presence(a, t) if a.kind != "link" else 0.0
        if p > 0:
            host = byid.get(docked(a, t).split(".")[0])
            out.append((a, place(a, t), p * max(light(a, t), light(host, t) if host else 0.0)))
    return sorted(out, key=lambda e: bool(docked(e[0], t)))  # members resting in another are drawn over it


# The frame ----------------------------------------------------------------------------------------

def frame(timeline: Timeline, drawings: dict[str, cast.Drawing], i: int) -> str:
    """Frame i as an SVG document of WIDTH x HEIGHT."""
    t, look = i / FPS, timeline.look
    seen = scene(timeline, t)
    boxes = {a.id: b for a, b, _ in seen}
    body = [_link(a, t, boxes[a.ends[0]], boxes[a.ends[1]], look.colours) for a in timeline.tracks
            if a.kind == "link" and a.ends[0] in boxes and a.ends[1] in boxes]  # under what they join
    top = []  # values: over everything, so what comes to rest in a member never covers its words
    cx, cy, z = camera(timeline, t)
    for a, box, op in seen:
        body.append(_code(a, t, i, box, op, look.colours) if a.kind == "code" else
                    _member(a, t, box, op, drawings[a.member], look, boxes, top, z))
    view = (f'<g transform="translate({WIDTH / 2} {HEIGHT / 2}) scale({z:.4f}) translate({-cx:.2f} {-cy:.2f})">', "</g>") \
        if abs(z - 1) > 1e-4 else ("", "")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
            f'viewBox="0 0 {WIDTH} {HEIGHT}"><rect width="{WIDTH}" height="{HEIGHT}" fill="{look.colours["paper"]}"/>'
            + view[0] + "".join(body + top) + view[1] + "</svg>")


def _member(a: Actor, t, box, op, d: cast.Drawing, look: cast.Look, boxes, top=None, zoom=1.0) -> str:
    """A drawing placed in its box at the film's one line width, with what it points at, its
    numbered parts and its value. A name or value set on the member that would show smaller than
    VALUE_MIN goes on pills instead, like a member that has no label."""
    k = box[2] / d.box[2]
    if d.screen is not None:
        return _screen(a, t, box, op, d, look, k)
    look = dataclasses.replace(look, stroke=round(look.stroke * LINE / k / 0.05) * 0.05)  # scale the drawing, not its line
    sh = shifts(a, t, d)
    at = f'translate({box[0]:.2f} {box[1] + RISE * (1 - ease((t - a.enter) / ENTER)):.2f}) scale({k:.4f}) ' \
         f'translate({-d.box[0]:.2f} {-d.box[1]:.2f})'
    point = next(((p, _window(t, s, e), v) for s, e, p, v in a.points if s - FADE < t < e + FADE), None)
    rest = op * (1 - (1 - max(POINTED, look.quiet)) * point[1]) if point else op
    words, pills = None, a.values
    if d.label:  # its name on it, in type: the instance's name, or else the first value it was given
        name = a.id.partition(":")[2] or (a.values[0][2] if a.values else "")
        now = max(((_window(t, s, e), text) for s, e, text in a.values if text != name and s - FADE < t < e + FADE),
                  default=(0.0, ""))
        words = (name, now[1], now[0]) if name else None
        grown, part = 1.0, d.label[0]
        while part:  # a pose that shrinks the label's part shrinks its type with it
            grown, part = grown * sh.get(part, cast.Shift()).scale, d.nesting.get(part, "")
        if words and _label_font(d.label, name, now[1] if now[0] > 0 else "") * k * zoom * grown < VALUE_MIN:
            inst = a.id.partition(":")[2]
            pills, words = a.values or ((a.enter, a.leave, inst),), None
    cut = ""
    if look.fill == "flat" and docked(a, t):  # flat shapes on flat shapes merge: a gap of ground cuts it out
        ground = dataclasses.replace(look, stroke=CUT / k, colours={c: look.colours["paper"] for c in look.colours})
        cut = cast.svg(d, sh, ground).replace('stroke="none"', f'stroke="{look.colours["paper"]}"')
    out = [f'<g opacity="{rest:.3f}" transform="{at}">{cut}{cast.svg(d, sh, look, words)}</g>']
    col = look.colours
    if point:
        part, u, value = point
        family = {part} | {p for p in d.nesting if _under(d, p, part)}
        alone = dataclasses.replace(d, parts={p: f if p in family else "".join(
            f'<g data-part="{c}"/>' for c in cast.PLACE.findall(f)) for p, f in d.parts.items()})  # its shapes only
        x, y, w, h = _extent(d, part)
        out.append(f'<g opacity="{op * u:.3f}"><g transform="{at}">{cast.svg(alone, sh, look)}</g>'
                   f'<rect x="{box[0] + (x - d.box[0]) * k - 2 * RING:.1f}" y="{box[1] + (y - d.box[1]) * k - 2 * RING:.1f}" '
                   f'width="{w * k + 4 * RING:.1f}" height="{h * k + 4 * RING:.1f}" rx="{2.5 * RING}" fill="none" '
                   f'stroke="{col["accent"]}" stroke-width="{RING}"/></g>')
        if value:
            (out if top is None else top).append(_pill(box[0] + (x - d.box[0] + w / 2) * k, box[1] + (y - d.box[1]) * k - 2 * RING - 10,
                             value, op * u, col, above=True))
    numbered = [p for p in d.nesting if re.search(r"\d+$", p)]
    for p in numbered if len(numbered) > 1 else ():  # "bucket three" can be seen to be bucket three
        x, y, w, h = _extent(d, p)
        lit = point is not None and point[0] == p
        out.append(f'<text x="{box[0] + (x - d.box[0] + w / 2) * k:.1f}" y="{box[1] + (d.box[3] - cast.PAD) * k + NUMBER_FONT:.1f}" '
                   f'font-family="Geist" font-weight="500" font-size="{NUMBER_FONT}" text-anchor="middle" '
                   f'fill="{col["accent"] if lit else col["muted"]}" opacity="{op:.3f}">{re.search(r"\d+$", p)[0]}</text>')
    for s, e, text in () if words else pills:
        if s - FADE < t < e + FADE:
            last = next((m for m in reversed(a.moves) if t >= m.t0), None)
            # resting in another: beside it, outside the host's box, level with the member; on the way
            # there it rides under the member, or it would be a second thing moving far from the first
            host = boxes.get(last.dock.split(".")[0]) if last and t >= last.t1 else None
            if host:
                r = _beside(a.id, box, last.dock.split(".")[0], text, boxes)
                out.append(_pill(r[0], r[1] + r[3] / 2, text, op * _window(t, s, e), col, side=True))
            else:
                out.append(_pill(box[0] + box[2] / 2, box[1] + box[3] + 14, text, op * _window(t, s, e), col))
    return "".join(out)


def _screen(a: Actor, t, box, op, d: cast.Drawing, look: cast.Look, k: float) -> str:
    """A screen in its box: the values typed into it so far, the part pointed at full strength with a
    ring round it, the rest of the window a little quiet."""
    values = {}
    for s, part, text in a.fills:
        if t >= s:
            values[part] = (text, min(1.0, (t - s) / TYPE_FIELD))
    point = next(((p, _window(t, s, e)) for s, e, p, _ in a.points if s - FADE < t < e + FADE), None)
    rest = 1 - (1 - max(POINTED, look.quiet)) * point[1] if point else 1.0
    at = f'translate({box[0]:.2f} {box[1] + RISE * (1 - ease((t - a.enter) / ENTER)):.2f}) scale({k:.4f})'
    out = [f'<g opacity="{op:.3f}" transform="{at}">{screens.svg(d.screen, values, point[0] if point else None, rest)}</g>']
    if point:
        x, y, w, h = _extent(d, point[0])
        r = SCREEN_RING  # the camera comes close to a screen: a drawing's ring would cover the neighbouring rows
        out.append(f'<rect x="{box[0] + x * k - r:.1f}" y="{box[1] + y * k - r:.1f}" width="{w * k + 2 * r:.1f}" '
                   f'height="{h * k + 2 * r:.1f}" rx="{r}" fill="none" stroke="{look.colours["accent"]}" '
                   f'stroke-width="{r}" opacity="{op * point[1]:.3f}"/>')
    return "".join(out)


def _label_font(label, name: str, value: str) -> float:
    """The smallest type cast._words sets in a label, in drawing units: its sizing, read back."""
    _, _, _, w, h = label
    n1, n2 = max(len(name), 1), len(value)
    fit = lambda n: cast.FIT * w / (cast.MONO * n)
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


def _pill(x, y, text, op, col, above=False, side=False) -> str:
    """A value on a knockout in the ground's own colour, no border: centred under (or over, or beside) a point."""
    w, h = len(text) * MONO * VALUE_FONT + VALUE_FONT, VALUE_FONT * 1.5
    x, y = (x, y - h / 2) if side else (x - w / 2, y - h if above else y)
    return (f'<g opacity="{op:.3f}"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h / 2:.1f}" '
            f'fill="{col["paper"]}"/><text x="{x + w / 2:.1f}" y="{y + h * 0.68:.1f}" font-family="Geist Mono" '
            f'font-weight="500" font-size="{VALUE_FONT}" fill="{col["ink"]}" text-anchor="middle">{escape(text)}</text></g>')


def _link(a: Actor, t: float, p, q, col) -> str:
    (ax, ay), (bx, by) = (p[0] + p[2] / 2, p[1] + p[3] / 2), (q[0] + q[2] / 2, q[1] + q[3] / 2)
    dx, dy = bx - ax, by - ay
    n = math.hypot(dx, dy) or 1.0
    clear = lambda b: min((b[2] / 2 + LINK_CLEAR) / abs(dx) if dx else math.inf,
                          (b[3] / 2 + LINK_CLEAR) / abs(dy) if dy else math.inf) * n
    s0, s1 = clear(p), n - clear(q)
    if s1 <= s0:
        return ""
    e = s0 + (s1 - s0) * ease((t - a.enter) / LINK)
    return (f'<line x1="{ax + dx / n * s0:.1f}" y1="{ay + dy / n * s0:.1f}" x2="{ax + dx / n * e:.1f}" '
            f'y2="{ay + dy / n * e:.1f}" stroke="{col["ink"]}" stroke-width="{LINK_WIDTH}" stroke-linecap="round" '
            f'opacity="{ease((a.leave - t) / EXIT) * light(a, t):.3f}"/>')


KEYWORDS = set("def return if elif else for while in not and or class import from as with try except "
               "let const var function fn pub match struct int void None True False null true false".split())
TOKEN = re.compile(r"(#.*|//.*)|(\"[^\"]*\"?|'[^']*'?)|(\b\d+\b)|([A-Za-z_]\w*)|(\s+)|(.)")


def _code(a: Actor, t: float, i: int, box, op: float, col) -> str:
    """A quiet editor panel: line numbers, the typed part of each line, and a marked line's band.
    Keywords in the accent, strings and numbers in the second accent, comments muted."""
    fs = (box[3] - 2 * CODE_PAD) / (len(a.lines) * CODE_LINE)
    lh, (x, y) = fs * CODE_LINE, box[:2]
    out = [f'<g opacity="{op:.3f}"><rect x="{x:.1f}" y="{y:.1f}" width="{box[2]:.1f}" height="{box[3]:.1f}" rx="18" '
           f'fill="{col["ink"]}" fill-opacity="0.05" stroke="{col["muted"]}" stroke-opacity="0.6" stroke-width="2"/>']
    for s, r in [m for m in a.marks if m[0] <= t][-1:]:  # the latest mark; a new one replaces it
        out.append(f'<rect x="{x + 10:.1f}" y="{y + CODE_PAD + r * lh:.1f}" width="{box[2] - 20:.1f}" height="{lh:.1f}" '
                   f'rx="8" fill="{col["accent"]}" opacity="{MARK * ease((t - s) / FADE):.3f}"/>')
    for r, frames_of in enumerate(a.typed):
        n = bisect.bisect_right(frames_of, i)
        if not n:
            continue
        spans = []
        for m in TOKEN.finditer(a.lines[r][:n]):
            c = (col["muted"] if m[1] else col["accent2"] if m[2] or m[3] else
                 col["accent"] if m[4] in KEYWORDS else col["ink"])
            spans.append(f'<tspan fill="{c}">{escape(m[0])}</tspan>')
        base = y + CODE_PAD + r * lh + lh * 0.7
        out.append(f'<text x="{x + CODE_PAD:.1f}" y="{base:.1f}" font-family="Geist Mono" font-size="{fs:.1f}" '
                   f'fill="{col["muted"]}">{r + 1}</text><text x="{x + CODE_PAD + CODE_GUTTER * MONO * fs:.1f}" '
                   f'y="{base:.1f}" font-family="Geist Mono" font-size="{fs:.1f}" xml:space="preserve">{"".join(spans)}</text>')
    return "".join(out) + "</g>"
