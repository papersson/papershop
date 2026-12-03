"""Screens: an application's window, written in a small notation and typeset by code, never drawn.

A film about work done in real software shows that software: its title bar, menus, tabs and fields with
their real labels, in the application's own colours. The plan writes a `W` record (DESIGN.md); this
module reads its lines, lays the window out, and gives the stage a `cast.Drawing` whose parts are the
window's fields, rows, messages and buttons, so pointing, the camera, arrivals and links work on a
screen as on any member. What a sentence types into a field stays there: the stage passes the values
in at each moment and `svg` sets them in place.
"""
from __future__ import annotations

import dataclasses
import functools
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, unescape

from . import story

APPS = ("windows", "browser", "excel")
# A writer's other names for an application this module draws. Only browsers: the browser's chrome is no one
# vendor's. A spreadsheet or a desktop window named another way is refused with the list, since `excel` and
# `windows` draw one vendor's chrome and labels (Excel's ribbon reaches the manifest), which a Google Sheet or a
# Mac window is not.
ALIASES = {"browsers": "browser", "web": "browser", "web browser": "browser", "chrome": "browser", "firefox": "browser",
           "safari": "browser", "edge": "browser"}
W = 1600            # a screen's width in its own units, at the most; its height follows from what it holds
TALL = 560          # the least height of a window W wide; a narrower one, in proportion
FONT = 21           # body type, in screen units: a screen alone is shown at about its own size
SMALL = 17
HEAD = 30
ROW = 46            # a field's line
PAD = 34
LABELS = 0.46       # of a column, at most, its field labels take
PROP = 0.4          # of a column, a property's label takes; its value the rest
WINDOW_BUTTONS = 130  # from the title bar's right end: minimise, maximise, close; they sit there, not PAD in
GAP = 12            # between a label and what it labels, each side: a label's column is its words and 2 GAP
SHORT = 110         # a short field's box, whatever it holds (a day, a count)
SELECT = (380, 320)  # the toolbar's select: where it starts, and how wide it is
MONO = 0.6          # Geist Mono's advance, in ems, every character; Geist draws an arrow (->, <-, <->) as wide
ARROW = re.compile(r"<-+>?|-+>")
FONTS = Path(__file__).resolve().parent / "fonts"  # the fonts the frames are drawn with
MOST_LINES = 40     # notation lines a screen may have: more is no longer one window to look at
LEADING = 8         # between the lines of a value set on more than one line
LONGEST = W - 2 * PAD  # the widest a value may be: one line across the widest window, inside its margins

# Each application in its own colours, close to what a person sees on their own screen.
PALETTES = {
    "windows": dict(desk="#C9D5E1", frame="#7F95AC", bar="#FFFFFF", bar_text="#2B2B2B", menu="#F3F6F9",
                    tool="#EEF3F8", body="#FBFDFF", text="#1B1B1B", head="#1B3D63", rule="#C3CFDB",
                    input="#FFFFFF", edge="#A9B9CA", readonly="#ECF1F6", tab="#E6EDF4", grid_head="#DCE6F0",
                    pick="#FBF6C4", muted="#6F7F90", side="#2F3B47", side_text="#D3DCE4", accent="#3C7FC8",
                    icons=("#E9C25A", "#9FB6CC", "#4D79A8", "#D47A6A", "#7FB07A")),
    "browser": dict(desk="#DADFE5", frame="#B9C1CA", bar="#DFE3E8", bar_text="#3A4651", menu="#FFFFFF",
                    tool="#FFFFFF", body="#FFFFFF", text="#2C3E50", head="#1F2D3A", rule="#E3E7EB",
                    input="#FFFFFF", edge="#D3D9DF", readonly="#F4F6F8", tab="#FFFFFF", grid_head="#F1F4F6",
                    pick="#E8F7F4", muted="#7A8794", side="#2F3B47", side_text="#CFD8E0", accent="#18A38F",
                    icons=("#9AA6B2",)),
    "excel": dict(desk="#E1E1E1", frame="#B5B5B5", bar="#F3F3F3", bar_text="#262626", menu="#F3F3F3",
                  tool="#FFFFFF", body="#C6E7F2", text="#222222", head="#111111", rule="#B9D7E2",
                  input="#FFFFFF", edge="#9CC3D0", readonly="#E6E6E6", tab="#F3F3F3", grid_head="#EFEFEF",
                  pick="#FDE9A0", muted="#5F6B70", side="#107C41", side_text="#FFFFFF", accent="#107C41",
                  banner="#FFF4CE", warn="#D11A1A", icons=("#107C41",)),
}


@dataclass(frozen=True)
class Item:
    kind: str  # field, grid, message, prop, row, section, button, select
    id: str = ""  # its part id; "" for what nobody points at (a section title)
    label: str = ""
    value: str = ""
    flags: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()  # a grid's column names, a message's lines, a row's comment


@dataclass(frozen=True)
class Screen:
    id: str
    app: str
    title: str = ""
    url: str = ""
    menu: tuple[str, ...] = ()
    sidebar: tuple[str, ...] = ()  # "*Requests" is the open one
    buttons: tuple[str, ...] = ()  # each a part named by its words: "Pick up" is pick_up
    select: tuple[str, str] | None = None  # id, value
    banner: str = ""
    heading: str = ""
    line: str = ""  # under the heading: what kind of thing it is, who asked, when
    note: str = ""
    tabs: tuple[str, ...] = ()  # the first is open, or the one marked *
    columns: tuple[tuple[str, tuple[Item, ...]], ...] = ()  # (title, items)
    sheets: tuple[str, ...] = ()
    source: tuple[str, ...] = ()  # its lines as the plan wrote them
    holds: tuple[tuple[str, str], ...] = ()  # (part, value) a chapter points at that its field would cut: see grown

    @property
    def address(self) -> bool:
        """A browser's address bar is a part, `url`, typed into and pointed at like a field: a film about the
        web points at the address first. A part the plan itself names url (a field, a select, a button called
        URL) keeps the name, and the address is then drawn as before, as no part."""
        own = {i.id for _, items in self.columns for i in items} | {slug(b) for b in self.buttons} | \
            ({self.select[0]} if self.select else set())
        return self.app == "browser" and bool(self.url) and "url" not in own

    @property
    def parts(self) -> tuple[str, ...]:
        out = ["url"] if self.address else []
        out += [self.select[0]] if self.select else []
        out += [slug(b) for b in self.buttons]
        out += [i.id for _, items in self.columns for i in items if i.id]
        return tuple(out)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower().lstrip("*")).strip("_") or "part"


KEYWORDS = ("title", "url", "menu", "sidebar", "buttons", "select", "banner", "heading", "line", "note", "tabs",
            "column", "section", "field", "grid", "message", "prop", "row", "sheets")
FLAGS = {"list", "readonly", "short", "mandatory", "wrong"}


def parse(sid: str, app: str, lines: list[str], k: int = 0) -> Screen:
    """A W record's indented lines, or a Refusal naming the line (k: the W line's number). An application named
    another way (Browsers, Chrome, a spreadsheet) is read as the one it is, not sent back."""
    app = ALIASES.get(app.strip().lower(), app.strip().lower())
    if app not in APPS:
        raise story.Refusal(k, f"screen {sid}: app {app!r} is not one of {', '.join(APPS)}")
    if not lines:
        raise story.Refusal(k, f"screen {sid} has no lines; indent each by one space")
    if len(lines) > MOST_LINES:
        raise story.Refusal(k, f"screen {sid} has {len(lines)} lines; at most {MOST_LINES}: keep the fields the film names and their neighbours")
    s: dict = {"columns": []}
    seen = set()

    def column():
        if not s["columns"]:
            s["columns"].append(["", []])
        return s["columns"][-1][1]

    for n, raw in enumerate(lines, k + 1):
        word, _, rest = raw.strip().partition(" ")
        rest = rest.strip()
        f = [x.strip() for x in rest.split("|")]
        commas = lambda: tuple(x.strip() for x in rest.split(",") if x.strip())

        def fail(why, n=n):
            raise story.Refusal(n, f"screen {sid}: {why}")
        if word not in KEYWORDS:
            fail(f"{word!r} is not a screen line; a line starts with one of {', '.join(KEYWORDS)}")
        value = rest if word == "url" else f[2] if word == "prop" and len(f) > 2 else \
            f[3] if word in ("field", "row") and len(f) > 3 else ""
        size, room = (SMALL, W - 200) if word == "url" else (FONT, LONGEST)  # the address bar's slot at W
        if (n_ := fits(value, size, room)) < len(value):
            fail(f"the value {value!r} is {len(value)} characters, longer than one line across the window holds: "
                 f"the first {n_} of them fit; write a shorter form of it")
        if word in ("title", "url", "banner", "heading", "line", "note"):
            s[word] = rest
        elif word in ("menu", "sidebar", "buttons", "sheets"):
            s[word] = commas()
        elif word == "tabs":
            s[word] = tuple(x.strip() for x in re.split(r"[|,]", rest) if x.strip())
        elif word == "select":
            if len(f) != 2:
                fail("select is: select id | the value it shows")
            s["select"] = (f[0], f[1])
        elif word == "column":
            s["columns"].append([rest, []])
        elif word == "section":
            column().append(Item("section", label=rest))
        else:
            need = {"field": 2, "grid": 3, "message": 3, "prop": 3, "row": 2}[word]
            shape = {"field": "field id | label | flags | value", "grid": "grid id | label | column, column",
                     "message": "message id | from | text, its lines split by ' / '",
                     "prop": "prop id | label | value", "row": "row id | label | flags | value | comment"}[word]
            if len(f) < need:
                fail(f"{word} is: {shape}")
            pid = f[0]
            if not re.fullmatch(story.NAME, pid) or pid in story.RESERVED:
                fail(f"{pid!r}: a part id is lower_snake and not {sorted(story.RESERVED)}")
            if pid in seen:
                fail(f"{pid!r} is named twice")
            seen.add(pid)
            if word in ("field", "row"):
                flags = tuple(f[2].split()) if len(f) > 2 else ()
                if set(flags) - FLAGS:
                    fail(f"flags {sorted(set(flags) - FLAGS)} are not among {', '.join(sorted(FLAGS))}")
                column().append(Item(word, pid, f[1], f[3] if len(f) > 3 else "", flags,
                                     (f[4],) if word == "row" and len(f) > 4 else ()))
            elif word == "grid":
                column().append(Item("grid", pid, f[1], extra=tuple(x.strip() for x in f[2].split(",") if x.strip())))
            elif word == "message":
                column().append(Item("message", pid, f[1], extra=tuple(x.strip() for x in "|".join(f[2:]).split(" / "))))
            else:
                column().append(Item("prop", pid, f[1], f[2]))
    cols = tuple((t, tuple(items)) for t, items in s.pop("columns"))
    screen = Screen(sid, app, columns=cols, source=tuple(lines), **{k_: v for k_, v in s.items()})
    names = (["url"] if screen.address else []) + ([screen.select[0]] if screen.select else [])
    for b in screen.buttons:
        if slug(b) in names or slug(b) in seen:
            raise story.Refusal(k, f"screen {sid}: button {b!r} has the same part id as another part, {slug(b)}")
        names.append(slug(b))
    if not screen.parts:
        raise story.Refusal(k, f"screen {sid} has no parts: give it the fields, rows or messages the film points at")
    return screen


# Laying it out ------------------------------------------------------------------------------------

WEIGHTS = {400: "Geist-Regular.otf", 500: "Geist-Medium.otf", 600: "Geist-SemiBold.otf"}  # the Geist the frames have


@functools.cache
def _advances(name: str = "Geist-SemiBold.otf") -> dict[int, float]:
    """Each character's advance in Geist SemiBold, in ems, read from the font file the frames are drawn with
    (its cmap, format 4, and hmtx): the widest weight a screen sets, so text measured by it fits at any weight.
    Another weight's file when one is named: where each letter of a line set in it stands."""
    return _metrics.__wrapped__(name)[0]  # read afresh, so clearing this cache reads the file again


MONO_WEIGHTS = {400: "GeistMono-Regular.otf", 500: "GeistMono-Medium.otf"}


def ink(ch: str, size: float, font: str = "Geist", weight: int | None = None) -> tuple[float, float]:
    """Where a letter's ink runs, left and right, in px at `size` from where the letter stands: its outline's
    extent in the font file the frames draw it with (control points, so a curve's ink is at most a pixel or so
    inside). A character the font does not have: its whole advance."""
    files = MONO_WEIGHTS if font != "Geist" else WEIGHTS
    name = files[min(files, key=lambda w: abs(w - (weight or (600 if font == "Geist" else 400))))]
    box = _metrics(name)[1].get(ord(ch))
    return (box[0] * size, box[1] * size) if box else (0.0, advance(ch, size, font, weight))


def ink_span(text: str, size: float, font: str = "Geist", weight: int | None = None, kerned: bool = True) -> tuple[float, float]:
    """Where a line of text's ink runs, left and right, in px from where it starts: its first letter's ink to its
    last's, the letters set at their advances and, `kerned`, moved by the font's pair kerning as the frames set a
    whole text (a text drawn letter by letter is not kerned)."""
    text = text.strip()
    if not text:
        return 0.0, 0.0
    files = MONO_WEIGHTS if font != "Geist" else WEIGHTS
    name = files[min(files, key=lambda w: abs(w - (weight or (600 if font == "Geist" else 400))))]
    pairs = sum(_kern(name, a, b) for a, b in zip(text, text[1:])) * size if kerned else 0.0
    return ink(text[0], size, font, weight)[0], advance(text[:-1], size, font, weight) + pairs + ink(text[-1], size, font, weight)[1]


@functools.cache
def _kern(name: str, a: str, b: str) -> float:
    """The font's pair kerning between two letters, in ems (GPOS `kern`, pair adjustment, either format)."""
    gids, subtables, upm = _gpos(name)
    g1, g2 = gids.get(ord(a)), gids.get(ord(b))
    if g1 is None or g2 is None:
        return 0.0
    for find in subtables:
        v = find(g1, g2)
        if v is not None:
            return v / upm
    return 0.0


@functools.cache
def _gpos(name: str):
    """(each character's glyph, the `kern` pair subtables as lookups (g1, g2) -> x advance or None, units per em)."""
    b = (FONTS / name).read_bytes()
    u16 = lambda o: int.from_bytes(b[o:o + 2], "big")
    s16 = lambda o: int.from_bytes(b[o:o + 2], "big", signed=True)
    at = {b[12 + 16 * i:16 + 16 * i]: int.from_bytes(b[20 + 16 * i:24 + 16 * i], "big") for i in range(u16(4))}
    gids = _metrics(name)[2]
    upm = u16(at[b"head"] + 18)
    if b"GPOS" not in at:
        return gids, [], upm
    g = at[b"GPOS"]
    fl, ll = g + u16(g + 6), g + u16(g + 8)
    lookups = sorted({u16(fl + u16(fl + 2 + 6 * i + 4) + 4 + 2 * j) for i in range(u16(fl))
                      if b[fl + 2 + 6 * i:fl + 6 + 6 * i] == b"kern" for j in range(u16(fl + u16(fl + 2 + 6 * i + 4) + 2))})

    def coverage(o):
        if u16(o) == 1:
            return {u16(o + 4 + 2 * i): i for i in range(u16(o + 2))}
        out = {}
        for r in range(u16(o + 2)):
            s, e, k = u16(o + 4 + 6 * r), u16(o + 6 + 6 * r), u16(o + 8 + 6 * r)
            out.update({gl: k + gl - s for gl in range(s, e + 1)})
        return out

    def classes(o):
        if u16(o) == 1:
            return {u16(o + 2) + i: u16(o + 6 + 2 * i) for i in range(u16(o + 4))}
        return {gl: u16(o + 8 + 6 * r) for r in range(u16(o + 2)) for gl in range(u16(o + 4 + 6 * r), u16(o + 6 + 6 * r) + 1)}

    def x_advance(vf, o):
        """The x advance in a value record of format vf at o, or 0."""
        return s16(o + 2 * bin(vf & 3).count("1")) if vf & 4 else 0

    subtables = []
    for li in lookups:
        lk = ll + u16(ll + 2 + 2 * li)
        kind = u16(lk)
        for si in range(u16(lk + 4)):
            st = lk + u16(lk + 6 + 2 * si)
            if kind == 9:
                kind_, st = u16(st + 2), st + int.from_bytes(b[st + 4:st + 8], "big")
            else:
                kind_ = kind
            if kind_ != 2:
                continue
            fmt, cov, vf1, vf2 = u16(st), coverage(st + u16(st + 2)), u16(st + 4), u16(st + 6)
            size1, size2 = 2 * bin(vf1).count("1"), 2 * bin(vf2).count("1")
            if fmt == 1:
                def find(g1, g2, st=st, cov=cov, vf1=vf1, size1=size1, size2=size2):
                    if g1 not in cov:
                        return None
                    ps = st + u16(st + 10 + 2 * cov[g1])
                    for r in range(u16(ps)):
                        o = ps + 2 + r * (2 + size1 + size2)
                        if u16(o) == g2:
                            return x_advance(vf1, o + 2)
                    return None
            else:
                c1, c2, n2 = classes(st + u16(st + 8)), classes(st + u16(st + 10)), u16(st + 14)

                def find(g1, g2, st=st, cov=cov, vf1=vf1, size1=size1, size2=size2, c1=c1, c2=c2, n2=n2):
                    if g1 not in cov:
                        return None
                    o = st + 16 + (c1.get(g1, 0) * n2 + c2.get(g2, 0)) * (size1 + size2)
                    return x_advance(vf1, o)
            subtables.append(find)
    return gids, subtables, upm


@functools.cache
def _metrics(name: str) -> tuple[dict[int, float], dict[int, tuple[float, float]], dict[int, int]]:
    """Each character's advance, and its outline's left and right x, in ems, from the named Geist file's cmap,
    hmtx and CFF outlines."""
    path = FONTS / name
    b = path.read_bytes()
    u16 = lambda o: int.from_bytes(b[o:o + 2], "big")
    at = {b[12 + 16 * i:16 + 16 * i]: int.from_bytes(b[20 + 16 * i:24 + 16 * i], "big") for i in range(u16(4))}
    c = at.get(b"cmap", 0)
    s = c + next((int.from_bytes(b[c + 8 + 8 * i:c + 12 + 8 * i], "big") for i in range(u16(c + 2) if c else 0)
                  if (u16(c + 4 + 8 * i), u16(c + 6 + 8 * i)) == (3, 1)), 0)
    if not ({b"head", b"hhea", b"hmtx"} <= set(at) and s > c and u16(s) == 4):
        raise ValueError(f"screens: {path} has no Unicode cmap of format 4 with its head, hhea and hmtx tables: "
                         "a screen's text cannot be measured; put the Geist font back")
    upm, n = u16(at[b"head"] + 18), u16(at[b"hhea"] + 34)
    seg, out, boxes, gids = u16(s + 6) // 2, {}, {}, {}
    xs = _cff_extents(b, at[b"CFF "]) if b"CFF " in at else {}
    for i in range(seg):
        end, start, delta, ro = (u16(s + 14 + 2 * seg * j + (2 if j else 0) + 2 * i) for j in range(4))
        for ch in range(start, min(end, 0xFFFE) + 1):
            g = u16(s + 16 + 6 * seg + 2 * i + ro + 2 * (ch - start)) if ro else ch
            if g and (g := (g + delta) & 0xFFFF):
                out[ch], gids[ch] = u16(at[b"hmtx"] + 4 * min(g, n - 1)) / upm, g
                if xs.get(g):
                    boxes[ch] = (xs[g][0] / upm, xs[g][1] / upm)
    return out, boxes, gids


def _cff_extents(b: bytes, base: int) -> dict[int, tuple[float, float] | None]:
    """Each glyph's outline extent in x (font units), from a CFF table's Type 2 charstrings: the least and most x of
    every point and control point its outline passes; None for a glyph with no outline (a space)."""
    def index(o):
        count = int.from_bytes(b[o:o + 2], "big")
        if not count:
            return [], o + 2
        size = b[o + 2]
        offs = [int.from_bytes(b[o + 3 + size * i:o + 3 + size * (i + 1)], "big") for i in range(count + 1)]
        data = o + 3 + size * (count + 1) - 1
        return [b[data + offs[i]:data + offs[i + 1]] for i in range(count)], data + offs[-1]

    def dict_(d):
        ops, args, i = {}, [], 0
        while i < len(d):
            v = d[i]
            if v <= 21:
                op = (1200 + d[i + 1]) if v == 12 else v
                i += 2 if v == 12 else 1
                ops[op], args = args, []
            elif v == 28:
                args.append(int.from_bytes(d[i + 1:i + 3], "big", signed=True)); i += 3
            elif v == 29:
                args.append(int.from_bytes(d[i + 1:i + 5], "big", signed=True)); i += 5
            elif v == 30:  # a real: its nibbles, read as text
                i += 1
                text = ""
                while True:
                    hi, lo = d[i] >> 4, d[i] & 15
                    i += 1
                    stop = False
                    for nb in (hi, lo):
                        if nb == 15:
                            stop = True
                            break
                        text += "0123456789.EE?-"[nb] + ("-" if nb == 12 else "")
                    if stop:
                        break
                args.append(float(text.replace("E-", "e-").replace("E", "e")))
            elif 32 <= v <= 246:
                args.append(v - 139); i += 1
            elif v <= 250:
                args.append((v - 247) * 256 + d[i + 1] + 108); i += 2
            else:
                args.append(-(v - 251) * 256 - d[i + 1] - 108); i += 2
        return ops

    o = base + b[base + 2]
    _, o = index(o)  # names
    tops, o = index(o)
    _, o = index(o)  # strings
    gsubrs, _ = index(o)
    top = dict_(tops[0])
    glyphs, _ = index(base + top[17][0])
    psize, poff = top[18]
    private = dict_(b[base + poff:base + poff + psize])
    subrs = index(base + poff + private[19][0])[0] if 19 in private else []
    bias = lambda subs: 107 if len(subs) < 1240 else 1131 if len(subs) < 33900 else 32768

    def extent(cs):
        st, xs, pos, stems = [], [], [0.0, 0.0], [0]

        def to(dx, dy):
            pos[0] += dx; pos[1] += dy
            xs.append(pos[0])

        def run(code):
            i = 0
            while i < len(code):
                v = code[i]
                if v == 28:
                    st.append(int.from_bytes(code[i + 1:i + 3], "big", signed=True)); i += 3; continue
                if v >= 32:
                    if v <= 246:
                        st.append(v - 139); i += 1
                    elif v <= 250:
                        st.append((v - 247) * 256 + code[i + 1] + 108); i += 2
                    elif v <= 254:
                        st.append(-(v - 251) * 256 - code[i + 1] - 108); i += 2
                    else:
                        st.append(int.from_bytes(code[i + 1:i + 5], "big", signed=True) / 65536); i += 5
                    continue
                i += 1
                if v in (1, 3, 18, 23):  # stems; a leftover odd argument is the width
                    stems[0] += len(st) // 2; st.clear()
                elif v in (19, 20):  # hintmask, cntrmask: stems given before it as well
                    stems[0] += len(st) // 2; st.clear()
                    i += (stems[0] + 7) // 8
                elif v == 21:  # a move starts a contour on its first point (a leading width is left off)
                    to(st[-2], st[-1]); st.clear()
                elif v == 22:
                    to(st[-1], 0); st.clear()
                elif v == 4:
                    to(0, st[-1]); st.clear()
                elif v == 5:
                    for k in range(0, len(st) - 1, 2):
                        to(st[k], st[k + 1])
                    st.clear()
                elif v in (6, 7):
                    h = v == 6
                    for a in st:
                        to(a, 0) if h else to(0, a)
                        h = not h
                    st.clear()
                elif v == 8:
                    for k in range(0, len(st) - 5, 6):
                        to(st[k], st[k + 1]); to(st[k + 2], st[k + 3]); to(st[k + 4], st[k + 5])
                    st.clear()
                elif v in (24, 25):  # rcurveline, rlinecurve
                    if v == 24:
                        k = 0
                        while k + 6 <= len(st) - 2:
                            to(st[k], st[k + 1]); to(st[k + 2], st[k + 3]); to(st[k + 4], st[k + 5]); k += 6
                        to(st[k], st[k + 1])
                    else:
                        k = 0
                        while k + 2 <= len(st) - 6:
                            to(st[k], st[k + 1]); k += 2
                        to(st[k], st[k + 1]); to(st[k + 2], st[k + 3]); to(st[k + 4], st[k + 5])
                    st.clear()
                elif v in (26, 27):  # vvcurveto, hhcurveto
                    k = 0
                    first = st[0] if len(st) % 4 else 0
                    k = 1 if len(st) % 4 else 0
                    while k + 4 <= len(st):
                        if v == 26:
                            to(first, st[k]); to(st[k + 1], st[k + 2]); to(0, st[k + 3])
                        else:
                            to(st[k], first); to(st[k + 1], st[k + 2]); to(st[k + 3], 0)
                        first, k = 0, k + 4
                    st.clear()
                elif v in (30, 31):  # vhcurveto, hvcurveto
                    h, k = v == 31, 0
                    while k + 4 <= len(st):
                        last = st[k + 4] if k + 5 == len(st) else 0
                        if h:
                            to(st[k], 0); to(st[k + 1], st[k + 2]); to(last, st[k + 3])
                        else:
                            to(0, st[k]); to(st[k + 1], st[k + 2]); to(st[k + 3], last)
                        h, k = not h, k + 4
                    st.clear()
                elif v in (10, 29):
                    subs = subrs if v == 10 else gsubrs
                    if run(subs[int(st.pop()) + bias(subs)]):
                        return True
                elif v == 11:
                    return
                elif v == 14:
                    st.clear()
                    return True
                elif v == 12:
                    i += 1
                    st.clear()
            return None

        run(cs)
        return (min(xs), max(xs)) if xs else None

    return {g: extent(cs) for g, cs in enumerate(glyphs)}


def family(value: str) -> str:
    """The family a value typed into a screen is drawn and measured in: a number in Geist Mono. Everything
    else a screen draws, and every value that is not a number, is in Geist."""
    return "Geist Mono" if re.fullmatch(r"[\d\s.,:/+-]+", value) else "Geist"


def advance(text: str, size: float, font: str = "Geist", weight: int | None = None) -> float:
    """How wide a text is as a screen draws it in `font`: Geist Mono's MONO em a character, else Geist's own
    advances, an arrow as Geist shapes it; a character Geist does not have (Chinese, Greek) a whole em. With
    a weight, Geist's advances at the nearest weight the frames have, instead of SemiBold's."""
    if font != "Geist":
        return len(text) * MONO * size
    table = _advances(WEIGHTS[min(WEIGHTS, key=lambda w: abs(w - weight))]) if weight else _advances()
    plain = ARROW.sub("", text)
    return (sum(table.get(ord(ch), 1.0) for ch in plain) + MONO * (len(text) - len(plain))) * size


def fit(text: str, width: float, size: float, font: str = "Geist") -> str:
    """The text cut with an ellipsis where it would run past `width`, measured in the font it is drawn in;
    never longer than it was."""
    if advance(text, size, font) <= width:
        return text
    cut = text[:-1]
    while cut and advance(cut.rstrip() + "…", size, font) > width:
        cut = cut[:-1]
    return cut.rstrip() + "…"


def fits(text: str, size: float, room: float) -> int:
    """How many of the text's characters fit on one line of `room` at `size`, in the family it is drawn in."""
    n, font = len(text), family(text)
    while n and advance(text[:n], size, font) > room:
        n -= 1
    return n


def _defaults(s: Screen) -> dict[str, str]:
    """What each part shows before anything is typed: the values the plan wrote."""
    out = {i.id: i.value for _, items in s.columns for i in items if i.id}
    if s.address:
        out["url"] = s.url
    if s.select:
        out[s.select[0]] = s.select[1]
    return out


def grown(s: Screen, pointed: dict[str, list[str]]) -> Screen:
    """The screen laid out to show whole each value the film points at (part -> the values typed into it; the
    plan's own is one more) that its field would cut, the widest of them by measure: a field grows along its
    line, then the value goes on more lines. A grid's cell and the toolbar's select are not grown (they cut as
    before). A screen whose pointed values all fit is the very same screen, so its film is drawn as before."""
    s = dataclasses.replace(s, holds=()) if s.holds else s
    own, lay = _defaults(s), laid(s)
    fixed = {i.id for _, items in s.columns for i in items if i.kind == "grid"} | ({s.select[0]} if s.select else set())
    cut = {}
    for p, vs in pointed.items():
        if p in lay.slots and p not in fixed:
            size = lay.slots[p][3]
            cut[p] = max([own.get(p, ""), *vs], key=lambda v: advance(v, size, family(v)))
    cut = tuple(sorted((p, v) for p, v in cut.items() if v and fits(v, lay.slots[p][3], lay.slots[p][2]) < len(v)))
    return dataclasses.replace(s, holds=cut) if cut else s


def _more(value: str, width: float, size: float) -> float:
    """The height a held value needs past its first line: nothing when it fits whole on one."""
    if not value or fits(value, size, width) == len(value):
        return 0.0
    return (len(_wrap(value, width, size, family(value))) - 1) * (size + LEADING)


@dataclass
class Layout:
    """Where everything is, in screen units: each part's box, and the elements that draw it."""
    height: float
    width: int = W
    need: float = 0.0  # the width everything it draws needs, measured as it is laid out
    boxes: dict[str, tuple[float, float, float, float]] = field(default_factory=dict)
    base: list = field(default_factory=list)  # (part or "", svg) back to front; "" draws with the window
    slots: dict[str, tuple] = field(default_factory=dict)  # part -> (x, y, width, size, colour): where a value is set
    spans: list = field(default_factory=list)  # (x, top, bottom) of each column's title and items: what a line meets


def _want(items) -> float:
    """A column's natural width: what its widest kind of item needs."""
    w = 300.0
    for i in items:
        w = max(w, {"field": 470 if "short" not in i.flags else 340, "grid": 560, "message": 760,
                    "prop": 420, "row": 1300}.get(i.kind, 300))
    return w


def layout(s: Screen) -> Layout:
    """A windows window that is one plain column (fields, sections, messages, properties: no sidebar, grid,
    sheet row or sheet tabs) is as wide as everything it draws needs, so it can be shown larger: laid out at
    W to measure that, then at that width. Every other window keeps W, as an application's real window does."""
    out = _layout(s, W)
    plain = len(s.columns) == 1 and not s.sidebar and not s.sheets and s.app == "windows" \
        and all(i.kind in ("field", "section", "message", "prop") for i in s.columns[0][1])
    return _layout(s, math.ceil(out.need)) if plain and out.need < W else out


def _layout(s: Screen, width: int) -> Layout:
    p = PALETTES[s.app]
    out = Layout(0, width)
    add = lambda svg, part="": out.base.append((part, svg))
    need = lambda x: setattr(out, "need", max(out.need, x + PAD))  # something drawn ends at x
    y = 0.0
    # The chrome: what says which application this is.
    if s.app == "windows":
        add(_rect(0, 0, width, 44, p["bar"]) + _text(18, 29, s.title, FONT, p["bar_text"], 500) + _window_buttons(width, 22, p["muted"]))
        need(18 + advance(s.title, FONT) + 2 * GAP + WINDOW_BUTTONS - PAD)  # the title, a gap, the window's buttons
        add(_rect(0, 44, width, 34, p["menu"]) + _row_of(s.menu, 18, 68, FONT - 2, p["text"], 30, need) + _hline(0, 78, width, p["rule"]))
        xs = [16 + i * 32 for i in range(10)]
        add(_rect(0, 78, width, 42, p["tool"]) + "".join(_rect(x, 88, 22, 22, p["icons"][i % len(p["icons"])], rx=3)
                                                         for i, x in enumerate(xs)) + _hline(0, 120, width, p["rule"]))
        need(xs[-1] + 22)
        y = 120
        if s.select:
            sx, sw = SELECT
            need(sx + sw)
            add(_rect(sx, 85, sw, 30, p["input"], p["edge"], 1.4, 2), s.select[0])
            out.boxes[s.select[0]] = (sx, 85, sw, 30)
            out.slots[s.select[0]] = (sx + GAP, 106, sw - 40, FONT - 3, p["text"])
            add(_caret(sx + 306, 101, p["muted"]))
    elif s.app == "browser":
        add(_rect(0, 0, width, 40, p["bar"]) + _rect(70, 6, 300, 34, p["menu"], rx=8) + _text(90, 29, fit(s.title, 260, SMALL), SMALL, p["bar_text"]))
        add(_rect(0, 40, width, 46, p["menu"]) + _text(22, 70, "←", FONT - 2, p["muted"]) + _hline(0, 86, width, p["rule"]))
        bar = _rect(110, 48, width - 140, 30, p["readonly"], rx=15)
        if s.address:  # the address is a part: its value is set in its slot, as a field's is
            add(bar, "url")
            out.boxes["url"] = (110, 48, width - 140, 30)
            out.slots["url"] = (134, 69, width - 200, SMALL, p["text"])
        else:
            add(bar + _text(134, 69, fit(s.url, width - 200, SMALL), SMALL, p["text"]))
        y = 86
    else:  # excel
        add(_rect(0, 0, width, 40, p["bar"]) + _rect(14, 9, 24, 24, p["side"], rx=3) + _text(26, 27, "X", SMALL, p["side_text"], 700, "middle")
            + _text(width / 2, 27, fit(s.title, width - 400, SMALL), SMALL, p["bar_text"], anchor="middle"))
        add(_rect(0, 40, width, 34, p["menu"]) + _row_of(s.menu or ("File", "Home", "Insert", "Draw", "Page Layout", "Formulas",
                                                               "Data", "Review", "View", "Help"), 18, 63, SMALL, p["text"], 26, need))
        y = 74
        if s.banner:
            add(_rect(0, y, width, 40, p["banner"]) + _text(18, y + 26, fit(s.banner, width - 40, SMALL), SMALL, p["text"], 500))
            y += 40
        add(_rect(0, y, width, 32, p["tool"]) + _rect(10, y + 4, 90, 24, p["tool"], p["frame"], 1) + _text(116, y + 22, "fx", SMALL, p["muted"])
            + _hline(0, y + 32, width, p["frame"]))
        y += 32
        add(_rect(0, y, width, 24, p["grid_head"]) + "".join(_text(60 + i * 160, y + 18, chr(65 + i), SMALL - 3, p["muted"], anchor="middle")
                                                         for i in range(10)) + _hline(0, y + 24, width, p["frame"]))
        y += 24
    left = 0.0
    if s.sidebar:  # a web application's navigation down the left side
        left = 104
    body_top = y
    # The page: heading, a line under it, buttons, tabs.
    x0 = left + PAD
    y += 18
    if s.app == "browser" and s.buttons:
        bx = x0
        for b in s.buttons:
            bw = advance(b.lstrip("*"), FONT - 2) + 34
            add(_rect(bx, y, bw, 38, p["input"], p["edge"], 1.4, 3) + _text(bx + bw / 2, y + 25, b.lstrip("*"), FONT - 2, p["text"],
                                                                          600 if b.startswith("*") else 400, "middle"), slug(b))
            out.boxes[slug(b)] = (bx, y, bw, 38)
            bx += bw - 1
        y += 56
    if s.heading:
        add(_text(x0, y + HEAD, fit(s.heading, width - x0 - PAD, HEAD), HEAD, p["head"], 600))
        y += HEAD + 14
        need(x0 + advance(s.heading, HEAD))
    for text, colour in ((s.line, p["muted"]), (s.note, p.get("warn", p["accent"]))):
        if text:
            add(_text(x0, y + SMALL, fit(text, width - x0 - PAD, SMALL), SMALL, colour))
            y += SMALL + 16
            need(x0 + advance(text, SMALL))
    if s.app != "browser" and s.buttons:
        bx = x0
        for b in s.buttons:
            bw = advance(b.lstrip("*"), FONT - 2) + 34
            add(_rect(bx, y, bw, 34, p["tab"], p["edge"], 1.4, 3) + _text(bx + bw / 2, y + 23, b.lstrip("*"), FONT - 2, p["text"], anchor="middle"), slug(b))
            out.boxes[slug(b)] = (bx, y, bw, 34)
            bx += bw + 8
            need(bx - 8)
        y += 50
    if s.tabs:
        on = next((i for i, t in enumerate(s.tabs) if t.startswith("*") and s.app == "browser"), 0)
        tx = x0
        tabs = ""
        for i, t in enumerate(s.tabs):
            name = t.lstrip("*") if s.app == "browser" else t
            tw = advance(name, FONT - 1) + 40
            if s.app == "browser":
                tabs += _text(tx, y + 26, name, FONT - 1, p["accent"] if i == on else p["muted"], 500 if i == on else 400)
                if i == on:
                    tabs += _rect(tx, y + 38, tw - 40, 4, p["accent"])
                tx += tw + 10
            else:
                tabs += _rect(tx, y, tw, 38, p["body"] if i == on else p["tab"], p["edge"], 1.4, 3) + \
                    _text(tx + tw / 2, y + 26, name, FONT - 1, p["text"], 600 if i == on else 400, "middle")
                tx += tw + 3
            need(tx)
        add(tabs + _hline(x0 - 10, y + 42, width - x0 - PAD + 20, p["rule"]))
        y += 62
    # The columns: widths from what each holds, scaled to the room there is. A window may have none: a browser
    # whose parts are its address and buttons, a form whose parts are its buttons.
    room = width - x0 - PAD
    held = dict(s.holds)
    if held:  # a held field may run along its line up to whatever the columns to its right have beside it
        plain = _layout(dataclasses.replace(s, holds=()), width)
        for part, v in held.items():
            fx, fy, _, fh = plain.boxes[part]
            held[part] = (v, min([x - 40 for x, a, b in plain.spans if x > fx + 1 and a < fy + fh and b > fy], default=width - PAD))
    wants = [_want(items) for _, items in s.columns]
    gap = 40
    k = (room - gap * (len(wants) - 1)) / sum(wants) if wants else 1.0
    cx, bottom = x0, y
    for (title, items), want in zip(s.columns, wants):
        cw, cy = want * k, y
        if title:
            add(_text(cx, cy + FONT, title, FONT, p["head"], 600))
            out.spans.append((cx, cy, cy + FONT + 16))
            cy += FONT + 16
            need(cx + advance(title, FONT))
        labels = max([advance(i.label, FONT) + 2 * GAP for i in items if i.kind == "field"] + [120])
        label_w = min(cw * LABELS, labels)
        need(cx + labels / LABELS)
        for i in items:
            top, cy = cy, _item(out, p, s.app, i, cx, cy, cw, label_w, need, *held.get(i.id, ("", 0.0)))
            out.spans.append((cx, top, cy))
        bottom = max(bottom, cy)
        cx += cw + gap
    if s.sheets:  # the workbook's sheet tabs along the bottom
        bottom += 20
        tx, tabs = x0, _rect(0, bottom, width, 40, p["bar"])
        for i, t in enumerate(s.sheets):
            tw = advance(t, SMALL) + 34
            tabs += (_rect(tx, bottom, tw, 36, p["tool"]) + _rect(tx, bottom + 33, tw, 3, p["accent"]) if i == 0 else "")
            tabs += _text(tx + tw / 2, bottom + 24, t, SMALL, p["accent"] if i == 0 else p["text"], 600 if i == 0 else 400, "middle")
            tx += tw + 6
        add(tabs)
        bottom += 40
    out.height = max(bottom + PAD, TALL * width / W)
    # The window's body and frame go first, under everything; a sidebar runs its whole height.
    under = _rect(0, body_top, width, out.height - body_top, p["body"])
    if s.sidebar:
        under += _rect(0, body_top, left, out.height - body_top, p["side"])
        sy = body_top + 30
        for it in s.sidebar:
            on = it.startswith("*")
            if on:
                under += _rect(0, sy - 22, left, 62, "#1F2A34")
            under += _circle(left / 2, sy, 9, p["side_text"]) + _text(left / 2, sy + 32, fit(it.lstrip("*"), left - 8, SMALL - 3),
                                                                    SMALL - 3, "#FFFFFF" if on else p["side_text"], anchor="middle")
            sy += 74
    out.base.insert(0, ("", under))
    out.base.append(("", f'<rect x="0" y="0" width="{width}" height="{out.height:.1f}" rx="8" fill="none" stroke="{p["frame"]}" stroke-width="2.5"/>'))
    return out


def _item(out: Layout, p, app, i: Item, x, y, w, label_w, need, held: str = "", reach: float = 0.0) -> float:
    """An item laid out from (x, y) in a column w wide, saying through `need` how far right what it draws reaches;
    a value has the room of SCREEN_VALUE characters as wide as capitals are on average: ordinary text that long
    fits whole, and anything wider is cut by its true measure. A value a sentence is about (`held`, see grown)
    is never cut: a field grows along its line for it, up to `reach` (what is beside it to the right, or the
    window's edge), and only a value no such line holds is set on more lines, by any part."""
    add = lambda svg, part=i.id: out.base.append((part, svg))
    value = story.SCREEN_VALUE * advance("ABCDEFGHIJKLMNOPQRSTUVWXYZ", FONT) / 26
    if i.kind == "section":
        add(_text(x, y + FONT + 6, i.label, FONT, p["head"], 600), "")
        need(x + advance(i.label, FONT))
        return y + FONT + 22
    if i.kind == "field":
        inset = 36 if "list" in i.flags else 18
        fw = SHORT if "short" in i.flags else w - label_w
        need(x + label_w + (SHORT if "short" in i.flags else max(value, advance(i.value, FONT, family(i.value))) + inset))
        if held:
            fw = max(fw, min(reach - x - label_w, advance(held, FONT, family(held)) + inset))
            need(x + label_w + fw)
        more = _more(held, fw - inset, FONT)
        fill = p["readonly"] if "readonly" in i.flags else p["pick"] if "mandatory" in i.flags else p["input"]
        svg = _text(x, y + 28, fit(i.label, label_w - GAP, FONT), FONT, p["text"]) + _rect(x + label_w, y + 4, fw, 34 + more, fill, p["edge"], 1.4, 2)
        if "list" in i.flags:
            svg += _caret(x + label_w + fw - 14, y + 20, p["muted"])
        add(svg)
        out.boxes[i.id] = (x, y, label_w + fw, 42 + more)
        out.slots[i.id] = (x + label_w + 10, y + 28, fw - inset, FONT, p["text"])
        return y + ROW + more
    if i.kind == "row":  # a form in a sheet: the label cell, the input cell, a comment
        lw, iw = w * 0.3, w * 0.28
        fill = "#F4B6C2" if "wrong" in i.flags else p["pick"] if "mandatory" in i.flags else p["input"]
        more = _more(held, iw - 20, FONT - 1)
        svg = (_rect(x, y, lw, 40 + more, p["readonly"]) + _text(x + 10, y + 27, fit(i.label, lw - 20, FONT - 1), FONT - 1, p["text"])
               + _rect(x + lw, y, iw, 40 + more, fill, p["edge"], 1) + _hline(x, y + 40 + more, w, p["rule"]))
        if i.extra:
            svg += _text(x + lw + iw + 14, y + 26, fit(i.extra[0], w - lw - iw - 24, SMALL - 1), SMALL - 1, p["muted"])
        add(svg)
        out.boxes[i.id] = (x, y, lw + iw, 40 + more)
        out.slots[i.id] = (x + lw + 10, y + 27, iw - 20, FONT - 1, p["text"])
        return y + 41 + more
    if i.kind == "prop":
        lw = w * PROP
        need(x + max((advance(i.label, FONT - 1) + 10) / PROP, max(value, advance(i.value, FONT - 1, family(i.value))) / (1 - PROP)))
        more = _more(held, w - lw, FONT - 1)
        add(_text(x, y + 28, fit(i.label, lw - 10, FONT - 1), FONT - 1, p["muted"]) + _hline(x, y + 44 + more, w, p["rule"]))
        out.boxes[i.id] = (x - 6, y + 2, w + 12, 42 + more)
        out.slots[i.id] = (x + lw, y + 28, w - lw, FONT - 1, p["accent"] if "approv" in i.value.lower() else p["text"])
        return y + 46 + more
    if i.kind == "grid":
        gh, cols = 168, max(1, len(i.extra))
        svg = (_text(x, y + FONT + 4, i.label, FONT, p["head"], 600) if i.label else "")
        gy = y + (FONT + 16 if i.label else 0)
        svg += _rect(x, gy, w, gh, p["input"], p["edge"], 1.4, 2) + _rect(x, gy, w, 38, p["grid_head"], p["edge"], 1.4, 2)
        svg += "".join(_text(x + 14 + c * w / cols, gy + 26, fit(h, w / cols - 20, FONT - 2), FONT - 2, p["text"]) for c, h in enumerate(i.extra))
        svg += "".join(f'<line x1="{x + c * w / cols:.1f}" y1="{gy:.1f}" x2="{x + c * w / cols:.1f}" y2="{gy + gh:.1f}" stroke="{p["edge"]}" stroke-width="1.2"/>'
                       for c in range(1, cols))
        if app == "windows":
            svg += _rect(x + 1, gy + 39, w - 2, 32, p["pick"])
        add(svg)
        out.boxes[i.id] = (x, gy, w, gh)
        out.slots[i.id] = (x + 14, gy + 62, w / cols - 20, FONT - 2, p["text"])
        return gy + gh + 22
    # a message in a conversation: who wrote it, then its lines
    size = FONT - 1
    rows = [r for line in i.extra for r in (_wrap(line, w - 50, size) or [""])]
    words = [advance(w_, size) for line in i.extra for w_ in line.split()]  # a word wider than the cap is broken
    need(x + max([advance(i.label, FONT), value] + words) + 50)  # its words, and a value, inside its lines' margins
    h = 56 + len(rows) * (size + 9) + 12 + (_more(held, w - 48, size) + size + LEADING if held else 0)  # its line too
    svg = (_rect(x, y, w, h, p["readonly"] if app != "browser" else "#FAFEFD", p["edge"], 1.2, 4) + _rect(x, y, 5, h, p["accent"])
           + _text(x + 24, y + 36, i.label, FONT, p["accent"], 600))
    svg += "".join(_text(x + 24, y + 70 + r * (size + 9), t, size, p["text"]) for r, t in enumerate(rows))
    add(svg)
    out.boxes[i.id] = (x, y, w, h)
    out.slots[i.id] = (x + 24, y + 70 + len(rows) * (size + 9), w - 48, size, p["text"])
    return y + h + 18


def _wrap(text: str, width: float, size: float, font: str = "Geist") -> list[str]:
    """Lines of at most `width`, broken between words, and inside a word wider than that."""
    out, cur = [], ""
    for w_ in (piece for word in text.split() for piece in _pieces(word, width, size, font)):
        if cur and advance(f"{cur} {w_}", size, font) > width:
            out, cur = out + [cur], w_
        else:
            cur = f"{cur} {w_}".strip()
    return out + [cur] if cur else out


def _pieces(word: str, width: float, size: float, font: str = "Geist") -> list[str]:
    out = [""]
    for ch in word:
        if out[-1] and advance(out[-1] + ch, size, font) > width:
            out.append("")
        out[-1] += ch
    return out


def _rect(x, y, w, h, fill, stroke=None, sw=1.0, rx=0) -> str:
    s = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}"{s}/>'


def _circle(x, y, r, stroke) -> str:
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="none" stroke="{stroke}" stroke-width="2"/>'


def _hline(x, y, w, colour) -> str:
    return f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + w:.1f}" y2="{y:.1f}" stroke="{colour}" stroke-width="1.2"/>'


def _text(x, y, t, size, colour, weight=400, anchor="start", family="Geist") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
            f'fill="{colour}" text-anchor="{anchor}">{escape(t)}</text>')


def _row_of(words, x, y, size, colour, gap, need) -> str:
    out = ""
    for w_ in words:
        out += _text(x, y, w_, size, colour)
        need(x + advance(w_, size))
        x += advance(w_, size) + gap
    return out


def _caret(x, y, colour) -> str:
    """A dropdown's arrow, drawn: Geist has no triangle."""
    return f'<path d="M{x - 6:.1f} {y - 4:.1f} l6 7 l6 -7" fill="none" stroke="{colour}" stroke-width="1.8"/>'


def _window_buttons(w, y, colour) -> str:
    x = w - WINDOW_BUTTONS
    return (f'<g stroke="{colour}" stroke-width="1.8" fill="none"><line x1="{x}" y1="{y}" x2="{x + 14}" y2="{y}"/>'
            f'<rect x="{x + 42}" y="{y - 7}" width="14" height="14"/><path d="M{x + 84} {y - 7} l14 14 M{x + 98} {y - 7} l-14 14"/></g>')


# For the manifest ---------------------------------------------------------------------------------

LABEL_WORDS, LABEL_CHARS, MOST_LABELS = 4, 40, 80  # what the test reads as a window's label (verifier/INTERFACE.md)


def labels(s: Screen) -> tuple[str, ...]:
    """The texts the window shows as labels, exactly as they are drawn on it, each once: its title, menu, tabs,
    sheet tabs, sidebar entries, buttons, column and section titles, the labels of its fields, rows, properties
    and grids, and a grid's column heads. Never a value, a heading, a message or a note. A label drawn cut short,
    or longer than the test takes one to be (LABEL_WORDS words as it counts them, LABEL_CHARS characters), is
    left out: its words then count as words on screen, which only ever asks more of the film."""
    menu = s.menu or (("File", "Home", "Insert", "Draw", "Page Layout", "Formulas", "Data", "Review", "View", "Help")
                      if s.app == "excel" else ())
    tabs = [t.lstrip("*") if s.app == "browser" else t for t in s.tabs]
    want = [s.title, *menu, *tabs, *s.sheets, *(t.lstrip("*") for t in s.sidebar), *(b.lstrip("*") for b in s.buttons)]
    for title, items in s.columns:
        want.append(title)
        for i in items:
            if i.kind in ("section", "field", "row", "prop", "grid"):
                want.append(i.label)
            if i.kind == "grid":
                want += i.extra
    drawn = {unescape(t) for _, g in laid(s).base for t in re.findall(r"<text [^>]*>([^<]*)</text>", g)}
    out = []
    for t in want:
        t = t.strip()
        if t and t in drawn and t not in out and re.search(r"[A-Za-z0-9]", t) and len(t) <= LABEL_CHARS \
                and len(re.findall(r"[a-z0-9]+(?:'[a-z]+)?", t.lower().replace("-", " "))) <= LABEL_WORDS:
            out.append(t)
    return tuple(out[:MOST_LABELS])


# For the stage ------------------------------------------------------------------------------------

TEXT = re.compile(r'<text x="([-\d.]+)" y="([-\d.]+)" font-family="([^"]+)" font-size="([\d.]+)"[^>]*?text-anchor="(\w+)">([^<]*)</text>')


def texts(s: Screen, values: dict[str, str] = {}) -> list[tuple[float, float, float, float]]:
    """The box of every line of text the window draws with `values` (part -> text) typed whole, the plan's own
    elsewhere, in its own units, each line of a wrapped value its own: what the camera keeps either whole in its
    view or wholly out of it."""
    out = []
    for x, y, fam, size, anchor, t in TEXT.findall(svg(s, {p: (v, 1.0) for p, v in values.items()})):
        x, y, size = float(x), float(y), float(size)
        w = advance(unescape(t), size, fam)
        out.append((x - (w if anchor == "end" else w / 2 if anchor == "middle" else 0), y - 0.8 * size, w, size))
    return out


_LAID: dict = {}


def laid(s: Screen) -> Layout:
    if s not in _LAID:
        _LAID[s] = layout(s)
    return _LAID[s]


def drawing(s: Screen):
    """The screen as a cast.Drawing: one invisible box a part, so the stage can measure, point at and
    put things into its parts; `svg` draws it."""
    from . import cast
    lay = laid(s)
    parts = {"": "".join(f'<g data-part="{p}"/>' for p in lay.boxes)}
    for p, (x, y, w, h) in lay.boxes.items():
        parts[p] = f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="none" stroke="none"/>'
    return cast.Drawing(s.id, (0.0, 0.0, float(lay.width), lay.height), parts,
                        {"": (lay.width / 2, lay.height / 2), **{p: (x + w / 2, y + h / 2) for p, (x, y, w, h) in lay.boxes.items()}},
                        {p: "" for p in lay.boxes}, {"shown": {}}, None, s)


def words_at(s: Screen, values: dict[str, tuple[str, float]], part: str) -> tuple[float, float, float, float] | None:
    """Where `svg` sets a part's words as they are shown now (the value typed so far, else the window's own):
    (x, baseline, width, size) in the window's units; None for a part with no words of its own (a grid)."""
    lay = laid(s)
    if part not in lay.slots:
        return None
    x, y, w, size, _ = lay.slots[part]
    defaults = {i.id: i.value for _, items in s.columns for i in items if i.id}
    if s.address:
        defaults["url"] = s.url
    if s.select:
        defaults[s.select[0]] = s.select[1]
    text, u = values.get(part, (defaults.get(part, ""), 1.0))
    whole = fit(text, w, size, family(text)) if text else ""
    shown = whole[:math.ceil(len(whole) * u)]
    return (x, y, advance(shown, size, family(shown), 500 if part in values else 400), size) if shown else None


def svg(s: Screen, values: dict[str, tuple[str, float]], lit: str | tuple[str, ...] | None = None, rest: float = 1.0,
        veil: tuple[str, float, float] | None = None, patch: tuple = ()) -> str:
    """The window at its own size. values: part -> (text, how much of it is typed, 0..1); lit: the part
    or parts pointed at, drawn at full strength while the rest of the window is at `rest`. With `veil`
    (colour, over the rest, over it all), nothing is faded: the window is drawn whole, the rest under a
    veil of that colour at that strength, then what is lit, and a veil over the whole at the last (a window set back on a dark ground
    keeps its light interior, as the application has it, instead of turning into a grey slab)."""
    lit = (lit,) if isinstance(lit, str) else tuple(lit or ())
    lay = laid(s)
    p = PALETTES[s.app]
    defaults, held = _defaults(s), dict(s.holds)
    words = []
    said = {i.id: " ".join(i.extra) for _, items in s.columns for i in items if i.kind == "message"}
    for part, (x, y, w, size, colour) in lay.slots.items():
        text, u = values.get(part, (defaults.get(part, ""), 1.0))
        if part in said and text and text in said[part]:
            continue  # a message already saying it: pointing at it is enough, the words are not written twice
        font = family(text)
        lines = _wrap(text, w, size, font) if part in held and fits(text, size, w) < len(text) else \
            [fit(text, w, size, font)] if text else []
        n = math.ceil(sum(map(len, lines)) * u)  # typed as it is said, line after line
        for r, line in enumerate(lines):
            if shown := line[:max(0, n)]:
                words.append((part, _text(x, y + r * (size + LEADING), shown, size, colour, 500 if part in values else 400, family=font)))
            n -= len(line)
    def layer(which) -> str:
        return "".join(g for part, g in lay.base if which(part)) + "".join(g for part, g in words if which(part))
    if veil:
        colour, over_rest, over_lit = veil
        cover = lambda a: (f'<rect x="0" y="0" width="{lay.width}" height="{lay.height:.1f}" rx="8" fill="{colour}" '
                           f'opacity="{a:.3f}"/>') if a > 0.001 else ""
        if not lit:
            return layer(lambda part: True) + cover(1 - (1 - over_rest) * (1 - over_lit))
        clear = "".join(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="4" fill="{p["body"]}" '
                        f'opacity="{o:.3f}"/>' for x, y, w, h, o in patch)  # `strong`: what is pointed at, on the body again
        return layer(lambda part: part not in lit) + cover(over_rest) + clear + layer(lambda part: part in lit) + cover(over_lit)
    if not lit or rest >= 0.999:
        return layer(lambda part: True)
    return (f'<g opacity="{rest:.3f}">{layer(lambda part: part not in lit)}</g>' + layer(lambda part: part in lit))
