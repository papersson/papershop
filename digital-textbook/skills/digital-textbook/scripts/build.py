#!/usr/bin/env python3
"""Put a book folder together as one HTML file that works offline. Python 3.9+, nothing to install.

  build.py new BOOK_DIR     start a book folder
  build.py BOOK_DIR         write BOOK_DIR/book.html

BOOK_DIR/book.json   {"id", "title", "lang", "parts": [{"title", "chapters": ["one.html", ...]}],
                      "fonts": [{"family", "file", "weight", "style"}]}      fonts are optional woff2 files
BOOK_DIR/chapters/   one file per chapter: a single <section id="..."> with an <h2>, and <h3> for its sections. The
                     introduction is a <header id> with an <h1>. A book of one chapter is an <article id> with an
                     <h1>, and <h2> for its sections.
BOOK_DIR/figures/    optional drawings written by a script. Where a chapter says <!-- put boat.svg -->, book.html gets
                     figures/boat.svg. The chapter file keeps the comment.
BOOK_DIR/theme.css   the look of this book
BOOK_DIR/figures.js  optional, for figures that respond

Every paragraph, heading, list item and figure gets a permanent id, written back into the chapter file the
first time it is built. Notes and saved places point at these ids, so never renumber or reuse one.
"""
import base64, html, json, re, secrets, sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
BLOCK = re.compile(r"<(p|h1|h2|h3|li|figure|summary|blockquote)\b([^>]*)>")


def fail(message):
    sys.exit("build: " + message)


def stamp(text, chapter):
    """Give every block without an id the next unused number. Existing ids never change."""
    used = [int(n) for n in re.findall(rf'\bid="{re.escape(chapter)}-(\d+)"', text)]
    kept = re.search(r"<!-- ids to (\d+) -->", text)
    top = max(used + [int(kept[1]) if kept else 0])

    def add(m):
        nonlocal top
        if re.search(r'\bid\s*=', m[2]):
            return m[0]
        top += 1
        return f'<{m[1]} id="{chapter}-{top}"{m[2]}>'
    text = re.sub(r"\n?<!-- ids to \d+ -->\n?", "", BLOCK.sub(add, text)).rstrip()
    return f"{text}\n<!-- ids to {top} -->\n"


def plain(markup):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", markup))).strip()


def build(folder):
    folder = Path(folder)
    try:
        book = json.loads((folder / "book.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        fail(f"can't read {folder / 'book.json'}: {e}")
    outline, chapters, number = [], [], 0
    for part in book["parts"]:
        rows = []
        for name in part["chapters"]:
            path = folder / "chapters" / name
            if not path.exists():
                fail(f"{path} is listed in book.json but doesn't exist")
            source = path.read_text(encoding="utf-8")
            opening = re.search(r'<(section|header|article)\b[^>]*\bid="([^"]+)"[^>]*>', source)
            heading = re.search(r"<h[12]\b[^>]*>(.*?)</h[12]>", source, re.S)
            if not opening or not heading:
                fail(f'{name} needs one <section id="..."> with an <h2> in it')
            chapter = opening[2]
            stamped = stamp(source, chapter)
            if stamped != source:
                path.write_text(stamped, encoding="utf-8")
            named = re.search(r'\bdata-title="([^"]+)"', opening[0])
            title = html.unescape(named[1]) if named else plain(heading[1])
            count = ""
            if opening[1] == "section":
                number += 1
                count = f' data-n="{number}"'
            body = stamped
            if not named:
                body = body.replace(opening[0], opening[0][:-1] + f' data-title="{html.escape(title)}">', 1)

            def put(m):
                drawing = folder / "figures" / m[1]
                if not drawing.exists():
                    fail(f"{name} asks for {drawing}, which doesn't exist")
                return drawing.read_text(encoding="utf-8").strip()
            body = re.sub(r"<!-- put (\S+) -->", put, body)
            level = "h2" if opening[1] == "article" else "h3"
            # A heading inside a closed answer would give the answer away.
            visible = re.sub(r"<details\b.*?</details>", "", stamped, flags=re.S)
            sections = []
            for tag, text in re.findall(rf"(<{level}\b[^>]*>)(.*?)</{level}>", visible, re.S):
                short = re.search(r'\bdata-title="([^"]+)"', tag)
                label = html.unescape(short[1]) if short else plain(text)
                anchor = re.search(r'\bid="([^"]+)"', tag)[1]
                sections.append(f'<li><a href="#{anchor}">{html.escape(label)}</a></li>')
            inner = f"<ol>{''.join(sections)}</ol>" if sections else ""
            rows.append(f'<li><a href="#{chapter}"{count}>{html.escape(title)}</a>{inner}</li>')
            chapters.append(body)
        label = f"<h2>{html.escape(part['title'])}</h2>" if part.get("title") else ""
        outline.append(f"<section>{label}<ol>{''.join(rows)}</ol></section>")
    fonts = ""
    for f in book.get("fonts", []):
        data = base64.b64encode((folder / f["file"]).read_bytes()).decode()
        fonts += (f'@font-face{{font-family:"{f["family"]}";font-weight:{f.get("weight", "400")};font-style:{f.get("style", "normal")};'
                  f"font-display:block;src:url(data:font/woff2;base64,{data}) format('woff2')}}\n")
    theme, figures = folder / "theme.css", folder / "figures.js"
    css = fonts + (ASSETS / "reader.css").read_text(encoding="utf-8") + (theme.read_text(encoding="utf-8") if theme.exists() else "")
    js = (ASSETS / "reader.js").read_text(encoding="utf-8")
    if figures.exists():
        js += "\n" + figures.read_text(encoding="utf-8")
    fill = {"lang": html.escape(book.get("lang", "en")), "id": html.escape(book["id"]), "title": html.escape(book["title"]),
            "css": css, "js": js.replace("</script", "<\\/script"), "outline": "\n".join(outline), "chapters": "\n".join(chapters)}
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: fill[m[1]], (ASSETS / "reader.html").read_text(encoding="utf-8"))
    out = folder / "book.html"
    out.write_text(page, encoding="utf-8")
    return out


def new(folder):
    folder = Path(folder)
    if (folder / "book.json").exists():
        fail(f"{folder} already has a book in it")
    (folder / "chapters").mkdir(parents=True, exist_ok=True)
    (folder / "book.json").write_text(json.dumps({"id": f"{folder.resolve().name}-{secrets.token_hex(3)}", "title": "Untitled", "lang": "en",
        "parts": [{"title": "", "chapters": ["introduction.html"]}]}, indent=2) + "\n", encoding="utf-8")
    (folder / "chapters/introduction.html").write_text('<header id="introduction" data-title="Introduction">\n<h1>Untitled</h1>\n<p class="lead"></p>\n</header>\n', encoding="utf-8")
    (folder / "theme.css").write_text("/* Change the variables at the top of the reader's reader.css here. */\n:root{\n}\n", encoding="utf-8")
    return folder


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 2 and args[0] == "new":
        print(new(args[1]))
    elif len(args) == 1 and not args[0].startswith("-"):
        print(build(args[0]))
    else:
        sys.exit(__doc__)
