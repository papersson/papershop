"""Build one offline decision from UTF-8 JSON or inline assets in an authored page."""

import argparse
import html
import json
from pathlib import Path
import re
import sys

ASSETS = Path(__file__).resolve().parents[1] / "assets"
STYLE = '<link rel="stylesheet" href="../assets/decision.css">'
SCRIPT = '<script src="../assets/decision.js"></script>'


def text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} needs nonempty text")
    return html.escape(value.strip())


def from_json(data):
    if not isinstance(data, dict) or set(data) - {"question", "recommendation", "options", "progress"}:
        raise ValueError("use question, recommendation, options and optional progress")
    counter = ""
    if "progress" in data:
        pair = data["progress"]
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or any(type(n) is not int for n in pair)
            or not 1 <= pair[0] <= pair[1]
        ):
            raise ValueError("progress needs [current, total] starting at 1")
        if pair[1] > 1:
            counter = f'<div class="progress">Decision {pair[0]} of {pair[1]}</div>'
    question = text(data.get("question"), "question")
    lead = text(data.get("recommendation"), "recommendation")
    options = data.get("options")
    if not isinstance(options, list) or len(options) < 2:
        raise ValueError("provide at least two genuine options")
    labels = set()
    rows = []
    for option in options:
        if not isinstance(option, dict) or set(option) != {"label", "reply"}:
            raise ValueError("each option needs label and reply")
        label = text(option["label"], "label")
        if label.casefold() in labels:
            raise ValueError("use distinct option labels")
        labels.add(label.casefold())
        reply = text(option["reply"], "reply")
        rows.append(f"<li><b>{label}</b> — <span>{reply}</span></li>")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{question}</title>
{STYLE}
</head><body><main><div class="decision">
{counter}
<h1 id="question">{question}</h1>
<p>{lead}</p>
<ol id="answers">{"".join(rows)}</ol>
</div></main>
{SCRIPT}
</body></html>"""


def inline(page):
    # Only insert the two packaged assets. Never resolve references from the input.
    for marker, filename, tag in [
        (STYLE, "decision.css", "style"),
        (SCRIPT, "decision.js", "script"),
    ]:
        pattern = re.escape(marker).replace(">", r"\s*/?>", 1)
        source = (ASSETS / filename).read_text(encoding="utf-8")
        page, count = re.subn(pattern, lambda _: f"<{tag}>\n{source}\n</{tag}>", page)
        if count != 1:
            raise ValueError(f"expected exactly one {marker}")
    return page


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page", type=Path, help="trusted HTML instead of JSON on stdin")
    parser.add_argument("-o", "--output", type=Path, help="new HTML file (default stdout)")
    args = parser.parse_args()
    try:
        if args.page:
            page = args.page.read_text(encoding="utf-8")
        else:
            page = from_json(json.load(sys.stdin.buffer))
        result = inline(page).encode("utf-8")
        if args.output:
            with args.output.open("xb") as file:
                file.write(result)
        else:
            sys.stdout.buffer.write(result)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
