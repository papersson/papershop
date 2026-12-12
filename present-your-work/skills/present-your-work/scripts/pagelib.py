"""What the page scripts share: the caption and writing rules, the click list's lint, and
a headless Chrome. Standard library only; run the scripts with `python3 -I`."""
import html
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_draft  # noqa: E402  the voice rules the quick mode uses, applied to captions too

SKILL = Path(__file__).resolve().parent.parent
ENGINE = SKILL / "engine"
SIZES = [(2000, 1150), (1440, 900), (1280, 720)]
CAPTION_WORDS = 12

# ---------------------------------------------------------------- writing rules

def strip_code(text):
    """Text with `code` spans removed: code may hold semicolons and dots that are not prose."""
    return re.sub(r"`[^`]*`", "x", text or "")


def plain(text):
    """Text as a run of lower-case words, to see whether one text holds another."""
    return " " + " ".join(re.findall(r"\w+", (text or "").lower())) + " "


def words(text):
    return [w for w in strip_code(text).split() if re.search(r"\w", w)]


def sentences(text):
    """Sentence ends: . ! ? followed by a space and more text. Decimals and code spans don't count."""
    body = strip_code(text).strip()
    return len(re.findall(r"[.!?](?=\s+\S)", body)) + (1 if body else 0)


def punctuation_problems(text):
    problems = []
    bare = strip_code(text)
    if "\u2014" in bare or re.search(r"\s[\u2013-]\s", bare):
        problems.append("has a dash used as punctuation; use a full stop or a comma")
    if ";" in bare:
        problems.append("has a semicolon; split it or cut half")
    return problems


VOICE_IN_CAPTIONS = {"a colon in a sentence", "not X, but Y", "the vocabulary of an audit", "a sign-off offer",
                     "a trailing -ing comment"}


def caption_problems(text, predict=False):
    """Problems with one caption. A click marked `predict` may ask its question; no other may."""
    if not text:
        return []
    problems = []
    n = len(words(text))
    if n > CAPTION_WORDS:
        problems.append(f"caption has {n} words, the limit is {CAPTION_WORDS}")
    if sentences(text) > 1:
        problems.append("caption has more than one sentence: the click is doing two things")
    if "?" in strip_code(text) and not predict:
        problems.append("caption asks a question; say the thing instead (only a predict click may ask)")
    bare = strip_code(text)
    for kind, rx in check_draft.VOICE:
        if kind in VOICE_IN_CAPTIONS and rx.search(bare):
            problems.append(f"caption has {kind}; say it as you would out loud")
    return problems + [f"caption {p}" for p in punctuation_problems(text)]


def title_problems(title):
    problems = []
    if re.match(r"^\s*(chapter\s+)?\d+[.):]?\s", title, re.I):
        problems.append("starts with a number; chapter titles are plain sentences")
    if len(words(title)) > 9:
        problems.append(f"has {len(words(title))} words; keep a chapter title short")
    return problems + punctuation_problems(title)

# ---------------------------------------------------------------- the click list

def load_list(path):
    try:
        return json.loads(Path(path).read_text())
    except json.JSONDecodeError as e:
        raise SystemExit(f"{path}: not valid JSON: {e}")


def lint(spec):
    """(problems, notes) for a click list. Problems block a build; notes are advice."""
    problems, notes = [], []
    if not isinstance(spec.get("title"), str) or not spec["title"].strip():
        problems.append("the list needs a title")
    chapters = spec.get("chapters")
    if not isinstance(chapters, list) or not chapters or not all(isinstance(c, str) and c.strip() for c in chapters):
        problems.append("the list needs chapters: a list of plain sentences")
        chapters = []
    for i, title in enumerate(chapters, 1):
        problems += [f"chapter {i} title '{title}' {p}" for p in title_problems(title)]
    clicks = spec.get("clicks")
    if not isinstance(clicks, list) or not clicks:
        problems.append("the list needs clicks")
        clicks = []
    last = 0
    for n, c in enumerate(clicks, 1):
        if not isinstance(c, dict):
            problems.append(f"click {n} is not an object")
            continue
        ch = c.get("chapter")
        if not isinstance(ch, int) or not 1 <= ch <= len(chapters):
            problems.append(f"click {n} has chapter {ch!r}; chapters run from 1 to {len(chapters)}")
        elif ch < last:
            problems.append(f"click {n} goes back from chapter {last} to {ch}")
        else:
            last = ch
        change = c.get("change")
        if c.get("card"):
            if n > 1 and isinstance(clicks[n - 2], dict) and clicks[n - 2].get("chapter") == ch:
                problems.append(f"click {n} is a card, but it does not open chapter {ch}")
            if c.get("caption"):
                problems.append(f"click {n} is a card: it shows the chapter's title alone, so it takes no caption")
            continue
        if c.get("clear"):
            pass
        elif not isinstance(change, str) or len(words(change)) < 2:
            problems.append(f"click {n} does not say what changes (give it a 'change')")
        elif re.search(r"\b(and then|then|while|as well as)\b", change):
            notes.append(f"click {n}'s change may be two changes: '{change}'")
        if not c.get("caption") and not c.get("clear"):
            problems.append(f"click {n} has no caption: every click says in one line what its change means, "
                            "so each screen can be understood with nobody there to explain it")
        problems += [f"click {n} {p}" for p in caption_problems(c.get("caption", ""), c.get("predict", False))]
    for i in range(1, len(chapters) + 1):
        if clicks and not any(isinstance(c, dict) and c.get("chapter") == i for c in clicks):
            problems.append(f"chapter {i} has no clicks")
    if spec.get("notes") is not None:
        problems.append("speaker notes are gone: put what the reader needs in the captions")
    cover = spec.get("cover")
    if not isinstance(cover, str) or not cover.strip():
        problems.append("cover must be the answer as one sentence: what is now true")
    else:
        problems += [f"cover {p}" for p in caption_problems(cover) if "words" not in p]
    predicts = [n for n, c in enumerate(clicks, 1) if isinstance(c, dict) and c.get("predict")]
    if len(predicts) > 1:
        problems.append(f"clicks {', '.join(map(str, predicts))} all ask for a prediction; one at most, at the turning point")
    shown = [c for c in clicks if not (isinstance(c, dict) and c.get("card"))]
    if shown and not 8 <= len(shown) <= 20:
        notes.append(f"{len(shown)} clicks besides cards; a presentation usually holds 8 to 20, and more usually means it is "
                     "explaining a mechanism rather than presenting work")
    return problems, notes


def markdown(spec):
    """The click list as the reader will follow it."""
    chapters, clicks = spec.get("chapters", []), spec.get("clicks", [])
    out = [f"# {spec.get('title', '(untitled)')}", ""]
    cover = spec.get("cover")
    shape = f"{len(clicks)} clicks in {len(chapters)} chapters"
    if cover:
        shape += f", opening on a cover: \"{cover if isinstance(cover, str) else spec.get('title')}\""
    out += [shape + ".", ""]
    for i, title in enumerate(chapters, 1):
        out += [f"## {title}", ""]
        for n, c in enumerate(clicks, 1):
            if not isinstance(c, dict) or c.get("chapter") != i:
                continue
            if c.get("card"):
                out.append(f"{n}. A card: the chapter's title, alone on the stage.")
                continue
            change = "The stage clears." if c.get("clear") else c.get("change", "(no change given)")
            out.append(f"{n}. {change}")
            out.append(f"   > {c['caption']}" if c.get("caption") else "   _(no caption)_")
        out.append("")
    return "\n".join(out)

# ---------------------------------------------------------------- headless Chrome

CHROME_PATHS = {
    "Darwin": ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
               "/Applications/Chromium.app/Contents/MacOS/Chromium",
               "~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"],
    "Linux": ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"],
    "Windows": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
}
NO_BROWSER = "no headless Chrome found: install Google Chrome or Chromium, or set PRESENT_CHROME to one"


def find_chrome():
    """Path of a Chrome or Chromium: PRESENT_CHROME, then the usual places for this system."""
    if os.environ.get("PRESENT_CHROME"):
        return os.environ["PRESENT_CHROME"]
    for candidate in CHROME_PATHS.get(platform.system(), []):
        if "/" in candidate or "\\" in candidate:
            path = os.path.expanduser(candidate)
            if os.path.isfile(path):
                return path
        elif shutil.which(candidate):
            return shutil.which(candidate)
    return None


def chrome_args(chrome, size, extra, scale=1, budget=4000):
    # chrome-headless-shell only knows the old --headless; a full Chrome needs --headless=new.
    headless = "--headless" if "headless" in Path(chrome).name else "--headless=new"
    args = [chrome, headless, "--disable-gpu", "--hide-scrollbars", "--mute-audio", "--no-first-run",
            "--no-default-browser-check", "--disable-extensions", "--allow-file-access-from-files",
            f"--window-size={size[0]},{size[1]}", f"--force-device-scale-factor={scale}",
            f"--virtual-time-budget={budget}", "--run-all-compositor-stages-before-draw"]
    if platform.system() == "Linux":
        args.append("--no-sandbox")
    return args + extra


def run_chrome(chrome, size, url, extra, scale=1, budget=4000, timeout=60):
    """One headless run. New headless gives every process its own temporary profile, so runs can go in
    parallel. No --user-data-dir: with one, Chrome 153 in a container loaded the page and never exited
    (measured on 2026-11-09), which --headless=new without it does not do."""
    args = chrome_args(chrome, size, [*extra, url], scale, budget)
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"chrome did not finish in {timeout}s")


def page_url(out_dir, query="", fragment=""):
    page = Path(out_dir).resolve() / "page.html"
    if not page.exists():
        raise SystemExit(f"{page} does not exist")
    return page.as_uri() + (f"?{query}" if query else "") + (f"#{fragment}" if fragment else "")


_offset = {}


def dom_offset(chrome):
    """How much smaller than --window-size the page's viewport is under --dump-dom. Chrome 153 takes
    87 pixels of height for a window frame there (a screenshot resizes to the full size before it
    captures), so the checker asks for that much more to measure the size it means."""
    if chrome not in _offset:
        # A file, not a data: URL: Chromium 148 on NixOS dumps an empty DOM for data: URLs
        # (measured on 2026-11-23), which read as no offset at all.
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / "probe.html"
            probe.write_text("<script>document.write('<p id=v>'+innerWidth+'x'+innerHeight+'</p>')</script>")
            out = run_chrome(chrome, (1000, 1000), probe.as_uri(), ["--dump-dom"]).stdout
        found = re.search(r"id=\"?v\"?>(\d+)x(\d+)<", out)
        _offset[chrome] = (1000 - int(found.group(1)), 1000 - int(found.group(2))) if found else (0, 0)
    return _offset[chrome]


def check_report(chrome, out_dir, size):
    """The page's ?check report at one window size, or {'errors': [...]} when there is none."""
    dx, dy = dom_offset(chrome)
    result = run_chrome(chrome, (size[0] + dx, size[1] + dy), page_url(out_dir, "check"), ["--dump-dom"])
    found = re.search(r'<pre id="stage-report"[^>]*>(.*?)</pre>', result.stdout, re.S)
    if not found:
        tail = (result.stderr or "").strip().splitlines()[-1:] or ["no output"]
        return {"errors": [f"no report: the page did not run (chrome said: {tail[0][:160]})"]}
    return json.loads(html.unescape(found.group(1)))
