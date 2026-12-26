#!/usr/bin/env python3
"""Check a built book. Python 3.9+. The browser checks also need Playwright, and say so when it is missing.

  check.py BOOK_DIR            faults first (exit 1), then observations to judge for yourself
  check.py BOOK_DIR --browser  also test the layout, returning to a saved passage, questions, print,
                               enlarged type and reading without scripts
  check.py BOOK_DIR --since OLD.html
                               also list the passages of an earlier book.html that are gone, since notes may hang on them
"""
import re, statistics, sys
sys.dont_write_bytecode = True
from html.parser import HTMLParser
from pathlib import Path

VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr", "col", "area", "base", "embed", "track"}
PASSAGES = {"p", "h1", "h2", "h3", "li", "figure", "summary", "blockquote"}


class Book(HTMLParser):
    """Reads <main> in order: ids, links, definitions, the words before each definition, and paragraphs."""
    def __init__(self):
        super().__init__()
        self.stack, self.ids, self.links, self.remote = [], [], [], []
        self.words, self.terms, self.paragraphs, self.figures = [], [], [], []
        self.asks, self.dead = [], []
        self.anchors, self.passages = set(), {}
        self.chapter = self.block = None

    def within(self, name):
        return any(name in (a.get("class") or "").split() for _, a in self.stack)

    def inside(self, *tags):
        return any(t in tags for t, _ in self.stack)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.append(a["id"])
            if self.inside("main"):
                self.anchors.add(a["id"])
                if tag in PASSAGES or "data-moved" in a:
                    self.passages[a["id"]] = []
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
        for _, attrs in self.stack:
            excerpt = self.passages.get(attrs.get("id"))
            if excerpt is not None and len(excerpt) < 12:
                excerpt.extend(data.split()[:12 - len(excerpt)])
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
    # A paragraph inside a figure can have its own saved note. An id in
    # the reader's toolbar cannot stand in for one in the book.
    before, after = Book(), Book()
    before.feed(old)
    after.feed(new)
    lines = []
    for i, excerpt in before.passages.items():
        if i not in after.anchors:
            words = " ".join(excerpt)
            lines.append(f'{i} is gone: "{words}...". If another passage took over, put <span id="{i}" data-moved></span> at its start')
    return lines


SHOWN = "s=>[...document.querySelectorAll(s)].filter(e=>!e.closest('details:not([open])')).map(e=>e.checkVisibility())"


# Compare visible outer figures in reading order. Illustrations floating in
# paragraphs can intentionally share a bounding box with the text.
LAYOUT = """async () => {
    await document.fonts.ready;
    const issues = [], root = document.documentElement;
    const excess = root.scrollWidth - root.clientWidth;
    if (excess > 0) issues.push('the page scrolls ' + excess + ' px sideways');
    const nav = document.querySelector('#outline');
    const pinned = nav?.checkVisibility() && matchMedia('(min-width:76rem)').matches;
    if (pinned && nav.scrollWidth > nav.clientWidth + 1)
        issues.push('the contents scroll sideways');
    const edge = pinned ? nav.getBoundingClientRect().right : 0;
    let last;
    for (const el of document.querySelectorAll('main figure, main img')) {
        if (el.parentElement.closest('figure') || !el.checkVisibility()) continue;
        const box = el.getBoundingClientRect();
        if (!box.width || !box.height) continue;
        const name = el.id || el.closest('[id]')?.id || el.tagName;
        if (pinned && box.left < edge - 1)
            issues.push(name + ' extends behind the contents');
        if (el.tagName !== 'FIGURE') continue;
        if (box.left < -1) issues.push(name + ' extends off the left edge');
        if (last && Math.min(last.right, box.right) > Math.max(last.left, box.left) + 1 &&
                    Math.min(last.bottom, box.bottom) > Math.max(last.top, box.top) + 1)
            issues.push('figure boxes overlap: ' + last.name + ' and ' + name);
        last = {name, ...box.toJSON()};
    }
    return issues;
}"""


def check_return(tab):
    """Leave a passage in view, reload and follow the reader's own link back."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    # Use a paragraph in normal flow, far enough from either end to scroll
    # to the top. Short books may have no such paragraph.
    target = tab.evaluate("""() => {
        const root = document.documentElement;
        if (!root.dataset.book) return null;
        const bar = document.querySelector('.bar').getBoundingClientRect().bottom;
        const places = [...document.querySelectorAll('main > :is(header,section,article) > p[id]')]
            .filter(p => p.checkVisibility() && p.id !== 'resume')
            .map(p => ({id:p.id, y:p.getBoundingClientRect().top + scrollY - bar - 4}))
            .filter(p => p.y > 200 && p.y < root.scrollHeight - innerHeight);
        if (!places.length) return null;
        const place = places[Math.floor(places.length / 2)];
        scrollTo({top:place.y, behavior:'instant'});
        return place.id;
    }""")
    if not target:
        return []
    try:
        tab.wait_for_function("""id => localStorage.getItem('book/' +
            document.documentElement.dataset.book + '/place') === JSON.stringify(id)""",
            arg=target, timeout=3000)
    except PlaywrightTimeout:
        return [f"the reader didn't save the passage at #{target}"]
    tab.reload()
    resume = tab.locator("#resume a")
    if not resume.is_visible() or resume.get_attribute("href") != "#" + target:
        return [f"after reloading, the link back to #{target} is missing or points elsewhere"]
    resume.click()
    visible = tab.evaluate("""id => {
        const box = document.getElementById(id).getBoundingClientRect();
        return box.top >= document.querySelector('.bar').getBoundingClientRect().bottom - 1 &&
               box.top < innerHeight;
    }""", target)
    return [] if visible else [f"returning to #{target} leaves its start out of view"]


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
            for width, height in ((320, 640), (390, 844), (820, 1100), (1216, 900), (1440, 900)):
                context = browser.new_context(viewport={"width": width, "height": height}, java_script_enabled=scripts)
                tab = context.new_page()
                where = f"{width} px" + ("" if scripts else ", scripts off")
                tab.on("pageerror", lambda e: faults.append(f"{where}: {e}"))
                tab.on("request", lambda r: r.url.startswith("http") and faults.append(f"{where}: asked the network for {r.url}"))
                tab.goto(path.resolve().as_uri())
                if scripts:
                    if width == 390:
                        faults.extend(check_return(tab))
                    for size in ("", "3"):
                        if size:
                            tab.evaluate("document.documentElement.dataset.size='3'")
                        label = where + (", largest type" if size else "")
                        faults.extend(f"{label}: {issue}" for issue in tab.evaluate(LAYOUT))
                    tab.evaluate("delete document.documentElement.dataset.size;document.querySelectorAll('main details').forEach(d=>d.open=true)")
                    if any(tab.evaluate(SHOWN, ".question :is(.why,.sum)")):
                        faults.append(f"{where}: a figure shows its answer before anyone has chosen")
                    tab.emulate_media(media="print")
                    if not all(tab.evaluate(SHOWN, ".question :is(.option,.why,.sum)")):
                        faults.append(f"{where}: on paper a figure loses its options or its answer")
                    tab.emulate_media(media="screen")
                    for ask in tab.locator("main figure .question").all():
                        ask.locator("button.option").first.click()
                    if not all(tab.evaluate(SHOWN, ".question :is(.why,.sum)")):
                        faults.append(f"{where}: choosing doesn't show every outcome")
                    faults.extend(f"{where}, after answering: {issue}" for issue in tab.evaluate(LAYOUT))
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
            for ask in tab.locator("main figure .question").all():
                ask.locator("button.option").first.click()
            faults.extend(f"{width} px, browser type at 200%: {issue}" for issue in tab.evaluate(LAYOUT))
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
