#!/usr/bin/env python3
"""Check a built book. Python 3.9+. The browser checks also need Playwright, and say so when it is missing.

  check.py BOOK_DIR            faults first (exit 1), then observations to judge for yourself
  check.py BOOK_DIR --browser  also open it at phone and desktop sizes, with and without scripts, with type twice the
                               size and as it prints, and answer every question in a figure
  check.py BOOK_DIR --since OLD.html
                               also list the passages of an earlier book.html that are gone, since notes may hang on them
"""
import re, statistics, sys
sys.dont_write_bytecode = True
from html.parser import HTMLParser
from pathlib import Path

VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr", "col", "area", "base", "embed", "track"}


class Book(HTMLParser):
    """Reads <main> in order: ids, links, definitions, the words before each definition, and paragraphs."""
    def __init__(self):
        super().__init__()
        self.stack, self.ids, self.links, self.remote = [], [], [], []
        self.words, self.terms, self.paragraphs, self.figures = [], [], [], []
        self.asks, self.dead = [], []
        self.chapter = self.block = None

    def within(self, name):
        return any(name in (a.get("class") or "").split() for _, a in self.stack)

    def inside(self, *tags):
        return any(t in tags for t, _ in self.stack)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "a" and a.get("href", "").startswith("#"):
            self.links.append(a["href"][1:])
        for name in ("src", "poster") + (("href",) if tag == "link" else ()):
            if re.match(r"(https?:)?//", a.get(name) or ""):
                self.remote.append(a[name])
        if tag in ("section", "header", "article") and self.inside("main") and "id" in a:
            self.chapter = a["id"]
        if tag == "p" and self.inside("main"):
            self.paragraphs.append([a.get("id", "?"), "", self.inside("figure", "details")])
        if tag == "figure":
            self.figures.append({"id": a.get("id", "?"), "caption": False, "svg": False, "named": "aria-label" in a or "aria-labelledby" in a})
        if tag == "figcaption" and self.figures:
            self.figures[-1]["caption"] = True
        if tag == "svg" and self.inside("figure"):
            self.figures[-1]["svg"] = True
            if a.get("aria-hidden") == "true" or "aria-label" in a or "aria-labelledby" in a:
                self.figures[-1]["named"] = True
        classes = (a.get("class") or "").split()
        if "question" in classes:
            self.asks.append({"figure": self.figures[-1]["id"] if self.inside("figure") else None, "options": 0, "right": 0, "why": 0, "verdict": False})
        if self.within("question"):
            ask = self.asks[-1]
            ask["options"] += "option" in classes
            ask["right"] += "data-right" in a
            ask["why"] += "why" in classes or "sum" in classes
            ask["verdict"] |= "sum" in classes or "why" in classes and not self.within("option")
        if tag in ("button", "input", "select") and self.inside("figure") and not self.within("live"):
            self.dead.append(self.figures[-1]["id"])
        if tag == "dfn":
            self.terms.append([a.get("title", ""), self.chapter, len(self.words), a.get("title") is not None])
        if tag not in VOID:
            self.stack.append((tag, a))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.stack.pop()

    def handle_endtag(self, tag):
        while self.stack and self.stack.pop()[0] != tag:
            pass

    def handle_data(self, data):
        if not self.inside("main") or self.inside("script", "style", "svg"):
            return
        if self.inside("dfn") and not self.terms[-1][3]:
            self.terms[-1][0] += data
        if self.inside("p") and self.paragraphs:
            self.paragraphs[-1][1] += data
        self.words += [(w, self.chapter) for w in re.findall(r"[\w'’-]+", data)]


def check(page):
    book = Book()
    book.feed(page)
    faults, notes = [], []
    faults += [f"two elements have the id {i}" for i in sorted({i for i in book.ids if book.ids.count(i) > 1})]
    faults += [f"a link points to #{i}, which doesn't exist" for i in sorted(set(book.links) - set(book.ids))]
    faults += [f"needs the network: {u}" for u in book.remote]
    for f in book.figures:
        if not f["caption"]:
            faults.append(f"figure {f['id']} has no caption")
        if f["svg"] and not f["named"]:
            faults.append(f"figure {f['id']}: give the drawing an aria-label that says what it shows, or aria-hidden if the text already does")
    for q in book.asks:
        where = f"the question in figure {q['figure']}"
        if not q["figure"]:
            faults.append('a <div class="question"> stands outside a figure')
        elif q["options"] < 2:
            faults.append(f'{where} has {q["options"]} choices marked class="option"')
        elif not q["why"]:
            faults.append(f'{where} never says what happens: add class="why" to the outcomes or class="sum" to the conclusion')
        elif q["right"] > 1:
            faults.append(f"{where} has {q['right']} right answers, and only one can be marked data-right")
        elif q["right"] and not q["verdict"]:
            faults.append(f'{where} can\'t say whether the choice was right: put a class="why" under the options or a class="sum" at the end')
    faults += [f'figure {i}: a control outside <div class="live"> does nothing with scripts off' for i in sorted(set(book.dead))]
    text = [w.lower().replace("’", "'") for w, _ in book.words]
    seen = {}
    for term, chapter, at, _ in book.terms:
        words = re.findall(r"[\w'’-]+", term.lower())
        name = " ".join(words)
        if not words:
            continue
        if name in seen and seen[name] != chapter and seen[name] != book.words[0][1]:
            notes.append(f'"{name}" is defined in both {seen[name]} and {chapter}')
        seen.setdefault(name, chapter)
        early = [i for i in range(0, at) if text[i:i + len(words)] == words]
        early = [i for i in early if not any(t[2] <= i < at and " ".join(re.findall(r"[\w'’-]+", t[0].lower())) == name for t in book.terms)]
        if early:
            notes.append(f'"{name}" is used {len(early)} time(s) before its definition in {chapter}, first in {book.words[early[0]][1]}. Fine if the page had explained it by then')
    if book.terms:
        notes.append(f"the first definition arrives after {book.terms[0][2]} words")
    prose = [p[1] for p in book.paragraphs if not p[2] and len(p[1].split()) >= 12]
    sentences = [s for p in prose for s in re.split(r"(?<=[.?!])[\"”]?\s+(?=[\"“]?[A-Z])", re.sub(r"\s+", " ", p.strip()))]
    lengths = [len(s.split()) for s in sentences]
    if lengths:
        total = sum(lengths)
        notes.append(f"{total} words in paragraphs, leaving out lists, figures and answers. Middle sentence {statistics.median(lengths):.0f} words, "
                     f"{100 * sum(n <= 6 for n in lengths) / len(lengths):.0f}% of six words or fewer, "
                     f"{1000 * sum(s.rstrip(chr(34) + '”').endswith('?') for s in sentences) / total:.1f} questions per 1,000 words")
    return faults, notes


def gone(old, new):
    """Passages of an earlier book.html whose ids lead nowhere in the new one."""
    body = old[old.index("<main"):]
    found = re.findall(r'<(p|h1|h2|h3|li|figure|summary|blockquote)\b[^>]*\bid="([^"]+)"[^>]*>(.*?)</\1>', body, re.S)
    now = set(re.findall(r'\bid="([^"]+)"', new))
    lines = []
    for _, i, inner in found:
        if i not in now:
            words = " ".join(re.sub(r"<(svg|style)\b.*?</\1>|<[^>]+>", " ", inner, flags=re.S).split()[:12])
            lines.append(f'{i} is gone: "{words}...". If another passage took over, put <span id="{i}" data-moved></span> at its start')
    return lines


SHOWN = "s=>[...document.querySelectorAll(s)].filter(e=>!e.closest('details:not([open])')).map(e=>e.checkVisibility())"


def browse(path):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return ["browser checks skipped: install Playwright and a browser for Python, or open the book at 390 and 1440 pixels yourself"], []
    import shutil
    faults = []
    with sync_playwright() as p:
        own = shutil.which("chromium") or shutil.which("google-chrome")
        browser = p.chromium.launch(**({"executable_path": own} if own else {}))
        for scripts in (True, False):
            for width, height in ((320, 640), (390, 844), (820, 1100), (1440, 900)):
                context = browser.new_context(viewport={"width": width, "height": height}, java_script_enabled=scripts)
                tab = context.new_page()
                where = f"{width} px" + ("" if scripts else ", scripts off")
                tab.on("pageerror", lambda e: faults.append(f"{where}: {e}"))
                tab.on("request", lambda r: r.url.startswith("http") and faults.append(f"{where}: asked the network for {r.url}"))
                tab.goto(path.resolve().as_uri())
                if scripts:
                    for size in ("", "3"):
                        wide = tab.evaluate("s=>{s?document.documentElement.dataset.size=s:0;return document.documentElement.scrollWidth-innerWidth}", size)
                        if wide > 0:
                            faults.append(f"{where}{', largest type' if size else ''}: the page scrolls {wide} px sideways")
                    tab.evaluate("delete document.documentElement.dataset.size;document.querySelectorAll('main details').forEach(d=>d.open=true)")
                    if any(tab.evaluate(SHOWN, ".question :is(.why,.sum)")):
                        faults.append(f"{where}: a figure shows its answer before anyone has chosen")
                    tab.emulate_media(media="print")
                    if not all(tab.evaluate(SHOWN, ".question :is(.option,.why,.sum)")):
                        faults.append(f"{where}: on paper a figure loses its options or its answer")
                    tab.emulate_media(media="screen")
                    for ask in tab.locator(".question").all():
                        ask.locator("button.option").first.click()
                    if not all(tab.evaluate(SHOWN, ".question :is(.why,.sum)")):
                        faults.append(f"{where}: choosing doesn't show every outcome")
                    wide = tab.evaluate("document.documentElement.scrollWidth-innerWidth")
                    if wide > 0:
                        faults.append(f"{where}, after answering: the page scrolls {wide} px sideways")
                elif tab.locator("main p").first.is_hidden() or tab.locator("main .live:visible").count():
                    faults.append(f"{where}: the text is hidden, or a control that needs scripts is showing")
                elif not all(tab.evaluate(SHOWN, ".question :is(.option,.why,.sum)")):
                    faults.append(f"{where}: a figure hides its options or its answer")
                context.close()
        browser.close()
        # Somebody who has set their browser's own type to twice the usual size.
        browser = p.chromium.launch(args=["--blink-settings=defaultFontSize=32"], **({"executable_path": own} if own else {}))
        for width in (320, 390, 820, 1440):
            tab = browser.new_page(viewport={"width": width, "height": 800})
            tab.goto(path.resolve().as_uri())
            tab.evaluate("document.querySelectorAll('main details').forEach(d=>d.open=true)")
            for ask in tab.locator(".question").all():
                ask.locator("button.option").first.click()
            wide = tab.evaluate("document.documentElement.scrollWidth-innerWidth")
            if wide > 0:
                faults.append(f"{width} px, browser type at 200%: the page scrolls {wide} px sideways")
            tab.close()
        browser.close()
    return [], sorted(set(faults))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--browser"]
    since = None
    if "--since" in args:
        at = args.index("--since")
        since = Path(args[at + 1]) if len(args) > at + 1 else sys.exit(__doc__)
        del args[at:at + 2]
    if len(args) != 1:
        sys.exit(__doc__)
    page = Path(args[0]) / "book.html"
    if not page.exists():
        sys.exit(f"check: build the book first, {page} doesn't exist")
    faults, notes = check(page.read_text(encoding="utf-8"))
    if since:
        if not since.exists():
            sys.exit(f"check: {since} doesn't exist")
        notes += gone(since.read_text(encoding="utf-8"), page.read_text(encoding="utf-8"))
    if "--browser" in sys.argv:
        skipped, found = browse(page)
        notes += skipped
        faults += found
    for f in faults:
        print("FAULT  " + f)
    for n in notes:
        print("look   " + n)
    print(f"{len(faults)} faults")
    sys.exit(bool(faults))
