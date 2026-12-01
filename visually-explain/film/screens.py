"""Screens: an application's window, written in a small notation and typeset by code, never drawn.

A film about work done in real software shows that software: its title bar, menus, tabs and fields with
their real labels, in the application's own colours. The plan writes a `W` record (DESIGN.md); this
module reads its lines, lays the window out, and gives the stage a `cast.Drawing` whose parts are the
window's fields, rows, messages and buttons, so pointing, the camera, arrivals and links work on a
screen as on any member. What a sentence types into a field stays there: the stage passes the values
in at each moment and `svg` sets them in place.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from . import story

APPS = ("windows", "browser", "excel")
W = 1600            # a screen's width in its own units; its height follows from what it holds
VALUE_ROOM = 400    # a fitted window's room for a value: the 40 characters a sentence may type, at FONT, cut past that
FONT = 21           # body type, in screen units: a screen alone is shown at about its own size
SMALL = 17
HEAD = 30
ROW = 46            # a field's line
ADV = 0.5           # Geist's average advance, in ems: enough to cut a long text before it overflows
PAD = 34
MOST_LINES = 40     # notation lines a screen may have: more is no longer one window to look at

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

    @property
    def parts(self) -> tuple[str, ...]:
        out = [self.select[0]] if self.select else []
        out += [slug(b) for b in self.buttons]
        out += [i.id for _, items in self.columns for i in items if i.id]
        return tuple(out)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower().lstrip("*")).strip("_") or "part"


KEYWORDS = ("title", "url", "menu", "sidebar", "buttons", "select", "banner", "heading", "line", "note", "tabs",
            "column", "section", "field", "grid", "message", "prop", "row", "sheets")
FLAGS = {"list", "readonly", "short", "mandatory", "wrong"}


def parse(sid: str, app: str, lines: list[str], k: int = 0) -> Screen:
    """A W record's indented lines, or a Refusal naming the line (k: the W line's number)."""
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
    names = [screen.select[0]] if screen.select else []
    for b in screen.buttons:
        if slug(b) in names or slug(b) in seen:
            raise story.Refusal(k, f"screen {sid}: button {b!r} has the same part id as another part, {slug(b)}")
        names.append(slug(b))
    if not screen.parts:
        raise story.Refusal(k, f"screen {sid} has no parts: give it the fields, rows or messages the film points at")
    return screen


# Laying it out ------------------------------------------------------------------------------------

def fit(text: str, width: float, size: float) -> str:
    """The text cut with an ellipsis where it would run past `width`."""
    most = max(1, int(width / (ADV * size)))
    return text if len(text) <= most else text[:max(1, most - 1)].rstrip() + "…"


@dataclass
class Layout:
    """Where everything is, in screen units: each part's box, and the elements that draw it."""
    height: float
    width: float = W
    boxes: dict[str, tuple[float, float, float, float]] = field(default_factory=dict)
    base: list = field(default_factory=list)  # (part or "", svg) back to front; "" draws with the window
    slots: dict[str, tuple] = field(default_factory=dict)  # part -> (x, y, width, size, colour): where a value is set


def _want(items) -> float:
    """A column's natural width: what its widest kind of item needs."""
    w = 300.0
    for i in items:
        w = max(w, {"field": 470 if "short" not in i.flags else 340, "grid": 560, "message": 760,
                    "prop": 420, "row": 1300}.get(i.kind, 300))
    return w


def width(s: Screen) -> float:
    """A window that is one plain column of fields (no sidebar, grid, sheet row or sheet tabs) is as
    wide as its labels and a value need, so it can be shown larger; every other window keeps W, as an
    application's real window does."""
    if len(s.columns) != 1 or s.sidebar or s.sheets or s.app != "windows" \
            or any(i.kind not in ("field", "section", "message", "prop") for i in s.columns[0][1]):
        return W
    items = s.columns[0][1]
    label = max([len(i.label) * ADV * FONT + 24 for i in items if i.kind == "field"] + [120])
    value = max([VALUE_ROOM] + [len(i.value or "") * ADV * FONT + 24 for i in items])
    body = max(label / 0.46, label + value)  # the label column takes at most 46 % (layout)
    chrome = max(len(s.title) * ADV * FONT + 160, len(s.heading or "") * ADV * HEAD, 10 * 32 + 40)
    return float(min(W, math.ceil(max(body, chrome) + 2 * PAD)))


def fitted(s: Screen) -> bool:
    return width(s) < W


def layout(s: Screen) -> Layout:
    p = PALETTES[s.app]
    W = width(s)
    out = Layout(0, W)
    add = lambda svg, part="": out.base.append((part, svg))
    y = 0.0
    # The chrome: what says which application this is.
    if s.app == "windows":
        add(_rect(0, 0, W, 44, p["bar"]) + _text(18, 29, s.title, FONT, p["bar_text"], 500) + _window_buttons(W, 22, p["muted"]))
        add(_rect(0, 44, W, 34, p["menu"]) + _row_of(s.menu, 18, 68, FONT - 2, p["text"], 30) + _hline(0, 78, W, p["rule"]))
        icons = "".join(_rect(16 + i * 32, 88, 22, 22, p["icons"][i % len(p["icons"])], rx=3) for i in range(10))
        add(_rect(0, 78, W, 42, p["tool"]) + icons + _hline(0, 120, W, p["rule"]))
        y = 120
        if s.select:
            sx = 380
            add(_rect(sx, 85, 320, 30, p["input"], p["edge"], 1.4, 2), s.select[0])
            out.boxes[s.select[0]] = (sx, 85, 320, 30)
            out.slots[s.select[0]] = (sx + 12, 106, 280, FONT - 3, p["text"])
            add(_caret(sx + 306, 101, p["muted"]))
    elif s.app == "browser":
        add(_rect(0, 0, W, 40, p["bar"]) + _rect(70, 6, 300, 34, p["menu"], rx=8) + _text(90, 29, fit(s.title, 260, SMALL), SMALL, p["bar_text"]))
        add(_rect(0, 40, W, 46, p["menu"]) + _text(22, 70, "←", FONT - 2, p["muted"])
            + _rect(110, 48, W - 140, 30, p["readonly"], rx=15) + _text(134, 69, fit(s.url, W - 200, SMALL), SMALL, p["text"])
            + _hline(0, 86, W, p["rule"]))
        y = 86
    else:  # excel
        add(_rect(0, 0, W, 40, p["bar"]) + _rect(14, 9, 24, 24, p["side"], rx=3) + _text(26, 27, "X", SMALL, p["side_text"], 700, "middle")
            + _text(W / 2, 27, fit(s.title, W - 400, SMALL), SMALL, p["bar_text"], anchor="middle"))
        add(_rect(0, 40, W, 34, p["menu"]) + _row_of(s.menu or ("File", "Home", "Insert", "Draw", "Page Layout", "Formulas",
                                                               "Data", "Review", "View", "Help"), 18, 63, SMALL, p["text"], 26))
        y = 74
        if s.banner:
            add(_rect(0, y, W, 40, p["banner"]) + _text(18, y + 26, fit(s.banner, W - 40, SMALL), SMALL, p["text"], 500))
            y += 40
        add(_rect(0, y, W, 32, p["tool"]) + _rect(10, y + 4, 90, 24, p["tool"], p["frame"], 1) + _text(116, y + 22, "fx", SMALL, p["muted"])
            + _hline(0, y + 32, W, p["frame"]))
        y += 32
        add(_rect(0, y, W, 24, p["grid_head"]) + "".join(_text(60 + i * 160, y + 18, chr(65 + i), SMALL - 3, p["muted"], anchor="middle")
                                                         for i in range(10)) + _hline(0, y + 24, W, p["frame"]))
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
            bw = len(b.lstrip("*")) * ADV * (FONT - 2) + 34
            add(_rect(bx, y, bw, 38, p["input"], p["edge"], 1.4, 3) + _text(bx + bw / 2, y + 25, b.lstrip("*"), FONT - 2, p["text"],
                                                                          600 if b.startswith("*") else 400, "middle"), slug(b))
            out.boxes[slug(b)] = (bx, y, bw, 38)
            bx += bw - 1
        y += 56
    if s.heading:
        add(_text(x0, y + HEAD, fit(s.heading, W - x0 - PAD, HEAD), HEAD, p["head"], 600))
        y += HEAD + 14
    if s.line:
        add(_text(x0, y + SMALL, fit(s.line, W - x0 - PAD, SMALL), SMALL, p["muted"]))
        y += SMALL + 16
    if s.note:
        add(_text(x0, y + SMALL, fit(s.note, W - x0 - PAD, SMALL), SMALL, p.get("warn", p["accent"])))
        y += SMALL + 16
    if s.app != "browser" and s.buttons:
        bx = x0
        for b in s.buttons:
            bw = len(b.lstrip("*")) * ADV * (FONT - 2) + 34
            add(_rect(bx, y, bw, 34, p["tab"], p["edge"], 1.4, 3) + _text(bx + bw / 2, y + 23, b.lstrip("*"), FONT - 2, p["text"], anchor="middle"), slug(b))
            out.boxes[slug(b)] = (bx, y, bw, 34)
            bx += bw + 8
        y += 50
    if s.tabs:
        on = next((i for i, t in enumerate(s.tabs) if t.startswith("*") and s.app == "browser"), 0)
        tx = x0
        tabs = ""
        for i, t in enumerate(s.tabs):
            name = t.lstrip("*") if s.app == "browser" else t
            tw = len(name) * ADV * (FONT - 1) + 40
            if s.app == "browser":
                tabs += _text(tx, y + 26, name, FONT - 1, p["accent"] if i == on else p["muted"], 500 if i == on else 400)
                if i == on:
                    tabs += _rect(tx, y + 38, tw - 40, 4, p["accent"])
                tx += tw + 10
            else:
                tabs += _rect(tx, y, tw, 38, p["body"] if i == on else p["tab"], p["edge"], 1.4, 3) + \
                    _text(tx + tw / 2, y + 26, name, FONT - 1, p["text"], 600 if i == on else 400, "middle")
                tx += tw + 3
        add(tabs + _hline(x0 - 10, y + 42, W - x0 - PAD + 20, p["rule"]))
        y += 62
    # The columns: widths from what each holds, scaled to the room there is.
    room = W - x0 - PAD
    wants = [_want(items) for _, items in s.columns]
    gap = 40
    k = (room - gap * (len(wants) - 1)) / sum(wants)
    cx, bottom = x0, y
    for (title, items), want in zip(s.columns, wants):
        cw, cy = want * k, y
        if title:
            add(_text(cx, cy + FONT, title, FONT, p["head"], 600))
            cy += FONT + 16
        label_w = min(cw * 0.46, max([len(i.label) * ADV * FONT + 24 for i in items if i.kind == "field"] + [120]))
        for i in items:
            cy = _item(out, p, s.app, i, cx, cy, cw, label_w)
        bottom = max(bottom, cy)
        cx += cw + gap
    if s.sheets:  # the workbook's sheet tabs along the bottom
        bottom += 20
        tx, tabs = x0, _rect(0, bottom, W, 40, p["bar"])
        for i, t in enumerate(s.sheets):
            tw = len(t) * ADV * SMALL + 34
            tabs += (_rect(tx, bottom, tw, 36, p["tool"]) + _rect(tx, bottom + 33, tw, 3, p["accent"]) if i == 0 else "")
            tabs += _text(tx + tw / 2, bottom + 24, t, SMALL, p["accent"] if i == 0 else p["text"], 600 if i == 0 else 400, "middle")
            tx += tw + 6
        add(tabs)
        bottom += 40
    out.height = bottom + PAD if fitted(s) else max(bottom + PAD, 560)  # a fitted window ends where its fields do
    # The window's body and frame go first, under everything; a sidebar runs its whole height.
    under = _rect(0, body_top, W, out.height - body_top, p["body"])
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
    out.base.append(("", f'<rect x="0" y="0" width="{W}" height="{out.height:.1f}" rx="8" fill="none" stroke="{p["frame"]}" stroke-width="2.5"/>'))
    return out


def _item(out: Layout, p, app, i: Item, x, y, w, label_w) -> float:
    add = lambda svg, part=i.id: out.base.append((part, svg))
    if i.kind == "section":
        add(_text(x, y + FONT + 6, i.label, FONT, p["head"], 600), "")
        return y + FONT + 22
    if i.kind == "field":
        fw = 110 if "short" in i.flags else w - label_w
        fill = p["readonly"] if "readonly" in i.flags else p["pick"] if "mandatory" in i.flags else p["input"]
        svg = _text(x, y + 28, fit(i.label, label_w - 12, FONT), FONT, p["text"]) + _rect(x + label_w, y + 4, fw, 34, fill, p["edge"], 1.4, 2)
        if "list" in i.flags:
            svg += _caret(x + label_w + fw - 14, y + 20, p["muted"])
        add(svg)
        out.boxes[i.id] = (x, y, label_w + fw, 42)
        out.slots[i.id] = (x + label_w + 10, y + 28, fw - (36 if "list" in i.flags else 18), FONT, p["text"])
        return y + ROW
    if i.kind == "row":  # a form in a sheet: the label cell, the input cell, a comment
        lw, iw = w * 0.3, w * 0.28
        fill = "#F4B6C2" if "wrong" in i.flags else p["pick"] if "mandatory" in i.flags else p["input"]
        svg = (_rect(x, y, lw, 40, p["readonly"]) + _text(x + 10, y + 27, fit(i.label, lw - 20, FONT - 1), FONT - 1, p["text"])
               + _rect(x + lw, y, iw, 40, fill, p["edge"], 1) + _hline(x, y + 40, w, p["rule"]))
        if i.extra:
            svg += _text(x + lw + iw + 14, y + 26, fit(i.extra[0], w - lw - iw - 24, SMALL - 1), SMALL - 1, p["muted"])
        add(svg)
        out.boxes[i.id] = (x, y, lw + iw, 40)
        out.slots[i.id] = (x + lw + 10, y + 27, iw - 20, FONT - 1, p["text"])
        return y + 41
    if i.kind == "prop":
        lw = w * 0.4
        add(_text(x, y + 28, fit(i.label, lw - 10, FONT - 1), FONT - 1, p["muted"]) + _hline(x, y + 44, w, p["rule"]))
        out.boxes[i.id] = (x - 6, y + 2, w + 12, 42)
        out.slots[i.id] = (x + lw, y + 28, w - lw, FONT - 1, p["accent"] if "approv" in i.value.lower() else p["text"])
        return y + 46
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
    per = max(10, int((w - 50) / (ADV * size)))
    rows = [r for line in i.extra for r in (_wrap(line, per) or [""])]
    h = 56 + len(rows) * (size + 9) + 12
    svg = (_rect(x, y, w, h, p["readonly"] if app != "browser" else "#FAFEFD", p["edge"], 1.2, 4) + _rect(x, y, 5, h, p["accent"])
           + _text(x + 24, y + 36, i.label, FONT, p["accent"], 600))
    svg += "".join(_text(x + 24, y + 70 + r * (size + 9), t, size, p["text"]) for r, t in enumerate(rows))
    add(svg)
    out.boxes[i.id] = (x, y, w, h)
    out.slots[i.id] = (x + 24, y + 70 + len(rows) * (size + 9), w - 48, size, p["text"])
    return y + h + 18


def _wrap(text: str, per: int) -> list[str]:
    out, cur = [], ""
    for w_ in text.split():
        if cur and len(cur) + 1 + len(w_) > per:
            out, cur = out + [cur], w_
        else:
            cur = f"{cur} {w_}".strip()
    return out + [cur] if cur else out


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


def _row_of(words, x, y, size, colour, gap) -> str:
    out = ""
    for w_ in words:
        out += _text(x, y, w_, size, colour)
        x += len(w_) * ADV * size + gap
    return out


def _caret(x, y, colour) -> str:
    """A dropdown's arrow, drawn: Geist has no triangle."""
    return f'<path d="M{x - 6:.1f} {y - 4:.1f} l6 7 l6 -7" fill="none" stroke="{colour}" stroke-width="1.8"/>'


def _window_buttons(w, y, colour) -> str:
    x = w - 130
    return (f'<g stroke="{colour}" stroke-width="1.8" fill="none"><line x1="{x}" y1="{y}" x2="{x + 14}" y2="{y}"/>'
            f'<rect x="{x + 42}" y="{y - 7}" width="14" height="14"/><path d="M{x + 84} {y - 7} l14 14 M{x + 98} {y - 7} l-14 14"/></g>')


# For the stage ------------------------------------------------------------------------------------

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


def svg(s: Screen, values: dict[str, tuple[str, float]], lit: str | tuple[str, ...] | None = None, rest: float = 1.0) -> str:
    """The window at its own size. values: part -> (text, how much of it is typed, 0..1); lit: the part
    or parts pointed at, drawn at full strength while the rest of the window is at `rest`."""
    lit = (lit,) if isinstance(lit, str) else tuple(lit or ())
    lay = laid(s)
    p = PALETTES[s.app]
    defaults = {i.id: i.value for _, items in s.columns for i in items if i.id}
    if s.select:
        defaults[s.select[0]] = s.select[1]
    words = []
    said = {i.id: " ".join(i.extra) for _, items in s.columns for i in items if i.kind == "message"}
    for part, (x, y, w, size, colour) in lay.slots.items():
        text, u = values.get(part, (defaults.get(part, ""), 1.0))
        if part in said and text and text in said[part]:
            continue  # a message already saying it: pointing at it is enough, the words are not written twice
        shown = fit(text, w, size)[:math.ceil(len(fit(text, w, size)) * u)] if text else ""
        if shown:
            family = "Geist Mono" if re.fullmatch(r"[\d\s.,:/+-]+", text) else "Geist"
            words.append((part, _text(x, y, shown, size, colour, 500 if part in values else 400, family=family)))
    def layer(which) -> str:
        return "".join(g for part, g in lay.base if which(part)) + "".join(g for part, g in words if which(part))
    if not lit or rest >= 0.999:
        return layer(lambda part: True)
    return (f'<g opacity="{rest:.3f}">{layer(lambda part: part not in lit)}</g>' + layer(lambda part: part in lit))
