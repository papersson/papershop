"""The scorecard: lint's findings and a few measured numbers, sorted into eight dimensions in the owner's order of
importance, so a polishing round can be told better, same or worse in one look (DESIGN.md, "The scorecard").

No model is asked anything. Every rule of `lint` and `checked` is placed in exactly one dimension (RULES, tested);
a number is added only where a dimension has something countable from the film's texts and timeline that no rule
counts. Each dimension also says what it does not see, so a clean line is not read as a good film."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from . import checked, lint
from .figure import content
from .pictures import stage
from .pictures.stage import FPS

DIMENSIONS = {  # name: what it does not see
    "eye": "whether the eye lands on the thing the words are about: judged by pairs, not measured here",
    "sync": "whether a label sits on its thing, or a picture means what is said: judged, not measured",
    "voice": "whether a word is plain to this audience, or a sentence sounds spoken: judged by listening",
    "breath": "whether a rest falls after a point, not just anywhere: judged by watching",
    "picture": "whether each idea has a picture built for it, and which explains better: judged by pairs, not measured",
    "real": "only the common stand-in patterns are caught (item 2, Doc-1, node_3, part one); a real name that is "
            "wrong, or any other vague name: judged by reading",
    "clean": "whether each thing on screen is needed by its sentence, outside figures: judged by looking",
    "look": "whether it looks made, colour and composition: judged by pairs, not measured",
}

RULES = {  # a finding's rule: (dimension, why there)
    "read": ("eye", "the part pointed at is not lit in view long enough to find"),
    "moves": ("eye", "the camera moves more than once a sentence: two places to look"),
    "swerve": ("eye", "the camera heads one way and turns: the eye is sent wrong"),
    "back": ("eye", "out and straight back: a look away for nothing"),
    "arrives": ("eye", "something arrives while the camera moves: two changes at once"),
    "held": ("eye", "members move under a held close view: the eye is pulled off"),
    "glide": ("eye", "a member glides under the close shot mid-sentence"),
    "movers": ("eye", "two things move at once far apart"),
    "close": ("sync", "the close shot leaves before its sentence ends"),
    "early": ("sync", "the camera goes to a member before it arrives"),
    "overrun": ("sync", "a change finishes after its sentence"),
    "late": ("sync", "a change lands too late in its sentence"),
    "still": ("sync", "the picture stands still while the words move on"),
    "term": ("sync", "a term is shown before it is said: picture ahead of words (said early, the parser refuses)"),
    "unseen": ("sync", "a window's labels count as terms shown before they are said"),
    "repeat": ("voice", "the narration says the same words again"),
    "rate": ("breath", "the narration is rushed overall"),
    "stretch": ("breath", "fifteen words in a row are rushed"),
    "rests": ("breath", "too few breaths or rests between sentences"),
    "dead": ("breath", "a rest too long, with nothing said or moving"),
    "busy": ("eye", "something moves in too much of the chapter: the eye is pulled around"),
    "length": ("breath", "too short for its minutes: no time to digest"),
    "empty": ("picture", "nothing on screen while the narrator speaks"),
    "crowded": ("clean", "a figure keeps what earlier sentences built at full strength"),
    "small": ("look", "a window's type too small while it is read"),
    "tiny": ("look", "a member or words too small for a phone"),
    "piled": ("look", "members rest on top of each other"),
    "fill": ("look", "the picture does not fill the frame"),
    "manner": ("look", "a drawing made for another look's manner"),
    "figure": ("look", "a figure's moment: texts crossing, letters covered, words out of frame"),
}

STAND_IN = re.compile(  # "item 2", "Doc1", "Item-2", "node_3", "part #3", "item one", "Thing A"; not "Items", "a record I"
    r"\b(?i:item|doc|document|part|thing|object|element|entry|record|node|example|sample)"
    r"(?:[\s_-]?#?\d+|[\s_-](?i:one|two|three|four|five|six|seven|eight|nine|ten)|[\s_-]#?[A-H])\b")


def most_lit(seens) -> float:
    """The most stage members at full strength at once while a sentence is spoken, figures and cards aside."""
    most = 0
    for s in seens:
        for s0, s1 in s.tl.sentences:
            for i in range(round(s0 * FPS), round(s1 * FPS), 3):
                if not s.covered(i / FPS):
                    most = max(most, sum(op >= checked.FULL for a, _, op in stage.scene(s.tl, i / FPS) if a.kind != "link"))
    return most


def longest_sentence(seens) -> float:
    return max((len(x.words) for s in seens for x in s.ch.sentences), default=0)


def rest_per_minute(seens) -> float:
    """Seconds without a sentence being spoken, per minute of film."""
    length = sum(s.tl.seconds for s in seens)
    said = sum(b - a for s in seens for a, b in s.tl.sentences)
    return round(60 * (length - said) / length, 2) if length else 0.0


def busiest_ten(seens) -> float:
    """The most changes (`>` lines but holds) that land within any ten seconds, at their words."""
    at = sorted(s.start + a + (s.spoken[k].starts[c.word] if s.spoken and c.word is not None else 0.0)
                for s in seens for k, (a, _) in enumerate(s.tl.sentences) for c in s.ch.sentences[k].changes if c.verb != "hold")
    return max((sum(t <= u < t + 10 for u in at) for t in at), default=0)


def _texts(seens):
    """Every text the film shows: the stage's frames every half second, values, cards, and figures' texts."""
    for s in seens:
        for i in range(0, round(s.tl.seconds * FPS), FPS // 2):
            if not s.covered(i / FPS):
                yield from (x[0] for x in s.frame(i)[0])
        yield from (c.value for x in s.ch.sentences for c in x.changes if c.value)
        yield from (line for _, line in s.ch.cards)
        for _, fig in getattr(s.tl, "figures", ()):
            yield from (content(n) for n in fig.texts)


def stand_ins(seens) -> float:
    return len({m.group(0).lower() for x in _texts(seens) for m in STAND_IN.finditer(x)})


def smallest_text(seens) -> float | None:
    """The smallest words on the stage's frames every half second, in px at 1080p, a window's own type aside; None
    when the stage shows no words but a window's."""
    least = None
    for s in seens:
        for i in range(0, round(s.tl.seconds * FPS), FPS // 2):
            t = i / FPS
            if s.covered(t):
                continue
            windows = [lint.view(s.tl, t, b) for a, b, _ in stage.scene(s.tl, t) if a.kind == "drawing" and s.screen(a.member)]
            for x in s.frame(i)[0]:
                if x[0].strip() and not any(lint.inside(x[1:5], w, 4) for w in windows):
                    least = x[5] if least is None else min(least, x[5])
    return round(least, 1) if least is not None else None


NUMBERS = {  # name: (dimension, unit, which way is better, the least move that counts, how)
    "most lit": ("eye", "members", "less", 1, most_lit),
    "longest sentence": ("voice", "words", "less", 1, longest_sentence),
    "rest a minute": ("breath", "s", "more", 0.5, rest_per_minute),  # about a pause of one sentence's breath
    "busiest ten seconds": ("breath", "changes", "less", 1, busiest_ten),
    "stand-ins": ("real", "names", "less", 1, stand_ins),
    "smallest text": ("look", "px", "more", 1, smallest_text),
}


def shown(seens) -> dict:
    """What the film says and shows, not a dimension: a polish that drops a change, a value or a picture has fewer.
    Things are the stage's members, the parts pointed at, and a figure's parts its lines name."""
    sens = [x for s in seens for x in s.ch.sentences]
    changes = [c for x in sens for c in x.changes if c.verb != "hold"]
    things = {a.id for s in seens for a in s.tl.tracks if a.kind != "link"} | \
        {f"{c.who}.{p.strip()}" for c in changes if c.verb == "point" or c.verb.startswith("f.") and c.verb != "f.tint"
         for p in re.split(r"[,>]", c.what) if p.strip() and p.strip() != "home"}
    return {"sentences": len(sens), "words": sum(len(x.words) for x in sens), "changes": len(changes),
            "things": len(things), "values": len({(c.who, c.value) for c in changes if c.value and c.verb != "f.tint"}),
            "texts": len(set(_texts(seens))), "cards": sum(len(s.ch.cards) for s in seens)}


def made_with() -> dict:
    return {"rules": {r: d for r, (d, _) in sorted(RULES.items())},
            "numbers": {n: [d, u, b, step] for n, (d, u, b, step, _) in sorted(NUMBERS.items())}}


def film_of(root: Path) -> str:
    """Which film this is, through a polish and from one copy of its folder to another: what was asked
    (request.txt), else the plan's title, as `make.from_disk` holds a film to it."""
    if (root / "request.txt").is_file():
        return (root / "request.txt").read_text().strip()
    plan = root / "plan.txt"
    lines = plan.read_text().splitlines() if plan.is_file() else []
    return next((x[2:].strip() for x in lines if x.startswith("T ")), "")


def card(root: Path, only: int | None = None) -> dict:
    seens = lint.seen(root, only)
    found = lint.findings(seens, only)
    unplaced = sorted({f["rule"] for f in found} - set(RULES))
    if unplaced:
        raise SystemExit(f"film: score does not place the rule {', '.join(unplaced)}; add it to score.RULES")
    over = seens if only is None else [seens[only - 1]]
    dims = {d: {"hard": 0, "numbers": {}, "findings": []} for d in DIMENSIONS}
    for f in found:
        dims[RULES[f["rule"]][0]]["hard"] += 1
        dims[RULES[f["rule"]][0]]["findings"].append(f)
    for name, (d, *_, how) in NUMBERS.items():
        v = how(over)
        dims[d]["numbers"][name] = None if v is None else round(float(v), 2)
    return {"film": film_of(root), "made with": made_with(), "chapter": only, "dimensions": dims, "shown": shown(over)}


SHOWN = ("sentences", "words", "changes", "things", "values", "texts", "cards")


def check(base, path: Path, film: str, only: int | None) -> None:
    """Refuse, before anything is staged, a baseline that is not a whole card of this film, made as cards are now."""
    broken = lambda why: SystemExit(f"film: the baseline {path} is broken: {why}; save a new one with --save")
    if not isinstance(base, dict) or not isinstance(base.get("made with"), dict):
        raise broken('it is not a card (no "made with")')
    now = made_with()
    differs = [what for what, key in (("rule table", "rules"), ("number set", "numbers")) if base["made with"].get(key) != now[key]]
    differs += [f"chapter ({base.get('chapter') or 'the whole film'})"] if base.get("chapter") != only else []
    if differs:
        raise SystemExit(f"film: the baseline {path} was made with another {' and another '.join(differs)}; save a new "
                         "baseline (--save, --why) from the version it stands for, with the rules as they are now")
    if base.get("film") != film:
        raise SystemExit(f"film: the baseline {path} is a card of another film ({base.get('film')!r}), not {film!r}")
    dims = base.get("dimensions")
    for d in DIMENSIONS:
        x = dims.get(d) if isinstance(dims, dict) else None
        if not isinstance(x, dict):
            raise broken(f"it lacks the dimension {d}")
        if type(x.get("hard")) is not int:
            raise broken(f"{d}'s hard findings are {x.get('hard')!r}, not a count")
        want, nums = {n for n, v in NUMBERS.items() if v[0] == d}, x.get("numbers")
        if not isinstance(nums, dict) or set(nums) != want or \
                any(v is not None and type(v) not in (int, float) for v in nums.values()):
            raise broken(f"{d}'s numbers are not {', '.join(sorted(want)) or 'none'}, each a number or null")
    sh = base.get("shown")
    if not isinstance(sh, dict) or set(sh) != set(SHOWN) or any(type(v) is not int for v in sh.values()):
        raise broken(f'its "shown" is not the counts {", ".join(SHOWN)}')


def _g(v) -> str:
    return "none" if v is None else f"{v:g}"


def printed(c: dict) -> str:
    out = []
    for d, x in c["dimensions"].items():
        nums = ", ".join(f"{n} {_g(v)}{'' if v is None else ' ' + NUMBERS[n][1]} ({NUMBERS[n][2]} is better)"
                         for n, v in x["numbers"].items())
        out.append(f"{d:8} {x['hard']} hard" + (f"   {nums}" if nums else ""))
    out.append(f"{'shown':8} " + ", ".join(f"{k} {v}" for k, v in c["shown"].items()) + "   (not a dimension: what the film "
               "says and shows; less is a cut, to be named with --cut)")
    for d, x in c["dimensions"].items():
        out += ["", f"{d}: not seen: {DIMENSIONS[d]}"] + [f"  {lint.line(f)}" for f in x["findings"]]
    return "\n".join(out)


def against(c: dict, base: dict, cut: str | None = None) -> tuple[list[str], bool]:
    """Each dimension better, same or worse than the baseline (`check`ed), with what moved, then what the film shows;
    and whether it failed: a dimension worse, or less shown with no --cut naming it."""
    out, failed = [], False
    for d, x in c["dimensions"].items():
        b, moved, bad, good, came = base["dimensions"][d], [], False, False, False
        if x["hard"] != b["hard"]:
            moved.append(f"hard {b['hard']} -> {x['hard']}")
            bad, good = bad or x["hard"] > b["hard"], good or x["hard"] < b["hard"]
        for n, v in x["numbers"].items():
            was = b["numbers"][n]
            if v is None and was is not None:  # what it was counted on is gone from the film
                moved.append(f"{n} {_g(was)} -> none, lost")
                bad = True
            elif was is None and v is not None:
                moved.append(f"{n} appeared, {_g(v)}")
                came = True
            elif v is not None and abs(v - was) >= NUMBERS[n][3] - 1e-9:  # a move under its step is the same
                moved.append(f"{n} {_g(was)} -> {_g(v)}")
                up = (v > was) == (NUMBERS[n][2] == "more")
                bad, good = bad or not up, good or up
        failed |= bad
        verdict = "worse" if bad else "better" if good else "appeared" if came else "same"
        out.append(f"{d:8} {verdict}" + (f": {'; '.join(moved)}" if moved else ""))
    fell = [f"{k} {base['shown'][k]} -> {v}" for k, v in c["shown"].items() if v < base["shown"][k]]
    rose = [f"{k} {base['shown'][k]} -> {v}" for k, v in c["shown"].items() if v > base["shown"][k]]
    if fell:
        out.append(f"{'shown':8} shows less: {'; '.join(fell)}" + (f"; cut: {cut}" if cut else
                                                                   '; name the cut with --cut "what and why"'))
    else:
        out.append(f"{'shown':8} " + (f"more: {'; '.join(rose)}" if rose else "same"))
    return out, failed or bool(fell and not cut)


def main(root: Path, only: int | None, as_json: bool, save: Path | None = None, base: Path | None = None,
         cut: str | None = None, why: str | None = None) -> int:
    """0 same or better, 1 worse or shows less, 2 could not compare (or stage, or save)."""
    def fail(what: str) -> int:
        print(what, file=sys.stderr)
        return 2
    old = kept = None
    if base:
        try:
            old = json.loads(base.read_text())
        except (OSError, ValueError) as e:
            return fail(f"film: the baseline {base} cannot be read: {e}")
    if save and save.is_dir():
        return fail(f"film: --save {save} is a folder; give it a file name, like {save / 'card.json'}")
    if save and save.exists():
        if not why:
            return fail(f'film: {save} already holds a card; replacing a baseline needs --why "what changed and why"')
        try:
            kept = json.loads(save.read_text())
        except (OSError, ValueError):
            kept = None
        if not isinstance(kept, dict) or "dimensions" not in kept:
            return fail(f"film: {save} is not a card; nothing was replaced")
    try:
        if base:
            check(old, base, film_of(root), only)
        c = card(root, only)
        compared = against(c, old, cut) if base else None
    except SystemExit as e:
        return fail(e.code if isinstance(e.code, str) else f"film: {root} cannot be staged")
    except Exception as e:  # as lint: a text that stages to an error
        return fail(f"film: {root} cannot be staged: {e}")
    if cut:
        c["cut"] = cut
    failed = bool(compared and compared[1])
    if save and not failed:
        if kept is not None:
            c["history"] = kept.pop("history", []) + [{"card": kept, "why": why}]
        try:
            save.parent.mkdir(parents=True, exist_ok=True)
            save.write_text(json.dumps(c, indent=1) + "\n")
        except OSError as e:
            return fail(f"film: the card cannot be saved to {save}: {e.strerror}")
    if as_json:
        print(json.dumps(c | ({"against": compared[0]} if compared else {}), indent=1))
    else:
        print(printed(c) + (f"\n\nagainst {base}:\n" + "\n".join(compared[0]) if compared else ""))
    if save and failed:
        print(f"film: {save} was not saved: the film is worse than its baseline or shows less", file=sys.stderr)
    return 1 if failed else 0
