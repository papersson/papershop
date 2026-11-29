"""The example world and the cast: decisions made once, stored as data that every chapter reads.

data/world.json (the main session's, written before the shoot) holds the example's content:

    {"items": [{"id": "a", "text": "..."}, ...],
     "states": {"shelf": ["a", "b"]},
     "steps": [{"chapter": "s2", "sentence": "s2_04", "state": "shelf", "does": "sort by title",
                "before": ["a", "b"], "after": ["b", "a"]}, ...]}

A scene reads it as `await (await fetch(new URL('../data/world.json', import.meta.url))).json()`, a
form the clip keys follow, so an edit re-renders the chapters that read it. `studio world VIDEO`
walks the example through every chapter. The check `world`:

  limit  a step's `before` is not the state the previous step left (or the state's start), a step
         names an unknown item, state or sentence: the example would contradict itself
  look   a step that changes nothing (before equals after), and a string in scenes/*.js of at least
         RETYPED characters that equals an item's text: the scene retyped the example instead of
         reading it

data/cast.json says what each member stands for, what it must never stand for, and which module
draws it: {"members": {"query": {"stands_for": "...", "never": "...", "draw": "scenes/cast.js#drawQuery"}}}.
The shoot copies the meanings into every chapter job and the review pack into both briefs. The check
`cast` is a look: a chapter that defines its own function with a member's draw name, or imports that
name from another module than the cast's, draws the member by itself.
"""
import json
import re
from pathlib import Path

from . import timeline as tl

RETYPED = 12      # characters from which a scene string equal to an item's text counts as retyped; shorter ones (a word, a number) recur by chance


def _read(video, name):
    f = Path(video) / "data" / name
    if not f.exists():
        return None
    try:
        return json.loads(f.read_text())
    except json.JSONDecodeError as e:
        raise SystemExit(f"{f} is not valid JSON: {e}")


def load(video):
    return _read(video, "world.json")


def cast(video):
    return (_read(video, "cast.json") or {}).get("members", {})


def _row(ok, detail, warn=False, clip="world", **kw):
    return {"check": "world", "clip": clip, "ok": ok, **({"severity": "warning"} if warn else {}), "detail": detail, **kw}


def _strings(text):
    """(line, string) for each quoted string literal in a scene's source."""
    for i, line in enumerate(text.splitlines(), 1):
        for m in re.finditer(r"""(['"`])((?:\\.|(?!\1).)*)\1""", line):
            yield i, m.group(2)


def check(video):
    w = load(video)
    if w is None:
        return []
    rows = []
    items = {i["id"]: i for i in w.get("items", [])}
    states = {k: list(v) for k, v in w.get("states", {}).items()}
    try:
        sentences = {s["id"] for s in tl.load(video)["tracks"]["narration"]}
    except (FileNotFoundError, SystemExit, KeyError):
        sentences = None
    current = dict(states)
    for n, step in enumerate(w.get("steps", []), 1):
        where = f"step {n} ({step.get('sentence') or step.get('chapter', '?')}: {step.get('does', '')})"
        clip = step.get("chapter", "world")
        state = step.get("state")
        unknown = sorted({x for x in step.get("before", []) + step.get("after", []) if x not in items})
        if state not in states:
            rows.append(_row(False, f"{where} changes state {state!r}, which world.json does not list", clip=clip))
            continue
        if unknown:
            rows.append(_row(False, f"{where} names {', '.join(unknown)}, which are not items", clip=clip))
        if sentences is not None and step.get("sentence") and step["sentence"] not in sentences:
            rows.append(_row(False, f"{where} is on sentence {step['sentence']}, which the narration does not have", clip=clip))
        if step.get("before") != current[state]:
            rows.append(_row(False, f"{where} starts from {step.get('before')} but the example stands at {current[state]}: "
                                    "a chapter would show a different example", clip=clip))
        if step.get("before") == step.get("after"):
            rows.append(_row(True, f"{where} changes nothing: look whether the step earns its time", warn=True, clip=clip))
        current[state] = list(step.get("after", current[state]))
    texts = {i["text"]: i["id"] for i in items.values() if len(i.get("text", "")) >= RETYPED}
    for f in sorted((Path(video) / "scenes").glob("*.js")) if (Path(video) / "scenes").is_dir() else []:
        if f.name.startswith("example-"):
            continue
        for line, s in _strings(f.read_text()):
            if s in texts:
                rows.append(_row(True, f"scenes/{f.name}:{line} retypes item {texts[s]}'s text: look whether it should read it from data/world.json",
                                 warn=True, clip=f.stem))
    return rows or [_row(True, f"{len(w.get('steps', []))} steps, each starting where the last one left the example")]


def walk(video):
    """Lines: the example through every chapter, state before, the operation and the state after."""
    w = load(video)
    if w is None:
        raise SystemExit(f"{video} has no data/world.json (story.md, \"The example world\")")
    lines = [f"start: " + "; ".join(f"{k} {v}" for k, v in w.get("states", {}).items())]
    for step in w.get("steps", []):
        lines.append(f"{step.get('chapter', '?'):>5} {step.get('sentence', ''):>8}  {step.get('state')}: {step.get('before')} "
                     f"--{step.get('does', '')}--> {step.get('after')}")
    return lines


def cast_check(video):
    members = cast(video)
    if not members:
        return []
    try:
        chapters = [c["id"] for c in tl.load(video)["tracks"]["scene"]]
    except (FileNotFoundError, SystemExit, KeyError):
        chapters = [f.stem for f in (Path(video) / "scenes").glob("*.js")]
    rows = []
    for name, m in members.items():
        module, _, fn = (m.get("draw") or "").partition("#")
        if not fn:
            continue
        for cid in chapters:
            f = Path(video) / "scenes" / f"{cid}.js"
            if not f.exists() or f.as_posix().endswith(module):
                continue
            src = f.read_text()
            if re.search(rf"\bfunction\s+{re.escape(fn)}\b|\b(const|let|var)\s+{re.escape(fn)}\s*=", src):
                rows.append({"check": "cast", "clip": cid, "ok": True, "severity": "warning",
                             "detail": f"scenes/{cid}.js defines its own {fn}, which draws {name}: look whether it should import it from {module}"})
            for imp in re.finditer(rf"import\s*\{{[^}}]*\b{re.escape(fn)}\b[^}}]*\}}\s*from\s*['\"]([^'\"]+)['\"]", src):
                if Path(imp.group(1)).name != Path(module).name:
                    rows.append({"check": "cast", "clip": cid, "ok": True, "severity": "warning",
                                 "detail": f"scenes/{cid}.js imports {fn} from {imp.group(1)}, not {module}: look whether {name} is drawn by the cast"})
    return rows or [{"check": "cast", "clip": "cast", "ok": True, "detail": f"{len(members)} cast members, each drawn by the cast's own module"}]


def meanings(video):
    """Lines for a chapter job or review brief: what each cast member stands for, and must never."""
    members = cast(video)
    return [f"- {name}: stands for {m.get('stands_for', '?')}" + (f"; never {m['never']}" if m.get("never") else "")
            + (f"; drawn by {m['draw']}" if m.get("draw") else "") for name, m in members.items()]


def main(args):
    print("\n".join(walk(args.video)))
    rows = check(args.video)
    for r in rows:
        mark = "FAIL" if not r["ok"] else "LOOK" if r.get("severity") == "warning" else "ok  "
        print(f"{mark}  {r['detail']}")
    return 1 if any(not r["ok"] for r in rows) else 0
