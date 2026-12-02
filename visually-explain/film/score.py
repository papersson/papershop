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
    "real": "names that are real but wrong, or vague words that match no pattern: judged by reading",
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
    "term": ("voice", "a term is on screen before the sentence that introduces it"),
    "unseen": ("voice", "a window's labels count as terms shown early"),
    "repeat": ("voice", "the narration says the same words again"),
    "rate": ("breath", "the narration is rushed overall"),
    "stretch": ("breath", "fifteen words in a row are rushed"),
    "rests": ("breath", "too few breaths or rests between sentences"),
    "dead": ("breath", "a rest too long, with nothing said or moving"),
    "busy": ("breath", "something moves in too much of the chapter"),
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

STAND_IN = re.compile(r"\b(?i:item|doc|document|part|thing|object|element|entry|record|node|example|sample)"
                      r"(?:\s?#?\d+|\s#?[A-H])\b")  # "item 2", "Doc1", "part #3", "Thing A"; not "Items", "a record I"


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


NUMBERS = {  # name: (dimension, unit, which way is better, how)
    "most lit": ("eye", "members", "less", most_lit),
    "longest sentence": ("voice", "words", "less", longest_sentence),
    "rest a minute": ("breath", "s", "more", rest_per_minute),
    "busiest ten seconds": ("breath", "changes", "less", busiest_ten),
    "stand-ins": ("real", "names", "less", stand_ins),
    "smallest text": ("look", "px", "more", smallest_text),
}


def made_with() -> dict:
    return {"rules": {r: d for r, (d, _) in sorted(RULES.items())},
            "numbers": {n: [d, u, b] for n, (d, u, b, _) in sorted(NUMBERS.items())}}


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
    for name, (d, _, _, how) in NUMBERS.items():
        v = how(over)
        dims[d]["numbers"][name] = None if v is None else round(float(v), 2)
    return {"made with": made_with(), "chapter": only, "dimensions": dims}


def _g(v) -> str:
    return "none" if v is None else f"{v:g}"


def printed(c: dict) -> str:
    out = []
    for d, x in c["dimensions"].items():
        nums = ", ".join(f"{n} {_g(v)} {NUMBERS[n][1]} ({NUMBERS[n][2]} is better)" for n, v in x["numbers"].items())
        out.append(f"{d:8} {x['hard']} hard" + (f"   {nums}" if nums else ""))
    for d, x in c["dimensions"].items():
        out += ["", f"{d}: not seen: {DIMENSIONS[d]}"] + [f"  {lint.line(f)}" for f in x["findings"]]
    return "\n".join(out)


def against(c: dict, base: dict) -> tuple[list[str], bool]:
    """Each dimension better, same or worse than the baseline, with what moved; and whether any is worse."""
    if base.get("made with") != c["made with"] or base.get("chapter") != c["chapter"]:
        raise SystemExit("film: the baseline was made with other rules, numbers or chapter; save a new baseline "
                         "(--save) from the version it stands for, with the rules as they are now")
    out, worse = [], False
    for d, x in c["dimensions"].items():
        b, moved, bad, good = base["dimensions"][d], [], False, False
        if x["hard"] != b["hard"]:
            moved.append(f"hard {b['hard']} -> {x['hard']}")
            bad, good = bad or x["hard"] > b["hard"], good or x["hard"] < b["hard"]
        for n, v in x["numbers"].items():
            was = b["numbers"][n]
            if v != was:
                moved.append(f"{n} {_g(was)} -> {_g(v)}")
                if None not in (v, was):  # a number that appears or goes has no direction
                    up = (v > was) == (NUMBERS[n][2] == "more")
                    bad, good = bad or not up, good or up
        worse |= bad
        verdict = "worse" if bad else "better" if good else "same"
        out.append(f"{d:8} {verdict}" + (f": {'; '.join(moved)}" if moved else ""))
    return out, worse


def main(root: Path, only: int | None, as_json: bool, save: Path | None, base: Path | None) -> int:
    """0, or 1 when a dimension is worse than the baseline; 2 when the folder cannot be staged or the baseline is
    refused."""
    try:
        old = json.loads(base.read_text()) if base else None
    except (OSError, ValueError) as e:
        print(f"film: the baseline {base} cannot be read: {e}", file=sys.stderr)
        return 2
    try:
        c = card(root, only)
        compared = against(c, old) if base else None
    except SystemExit as e:
        print(e.code if isinstance(e.code, str) else f"film: {root} cannot be staged", file=sys.stderr)
        return 2
    except Exception as e:  # as lint: a text that stages to an error
        print(f"film: {root} cannot be staged: {e}", file=sys.stderr)
        return 2
    if save:
        save.parent.mkdir(parents=True, exist_ok=True)
        save.write_text(json.dumps(c, indent=1) + "\n")
    if as_json:
        print(json.dumps(c | ({"against": compared[0]} if compared else {}), indent=1))
    else:
        print(printed(c) + (f"\n\nagainst {base}:\n" + "\n".join(compared[0]) if compared else ""))
    return 1 if compared and compared[1] else 0
