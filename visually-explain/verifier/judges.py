"""The panel of model judges, for the standards a measurement cannot decide.

Three judges from three model families each answer a narrow question in strict JSON, and the
majority of those that answered decides. Machine review that returned long lists of findings did
not predict the owner's verdict, and a judge from the maker's own family needs a control, hence
narrow questions, three families and a vote. The judges run after the clock has stopped.

A judge is a callable `(prompt, files, workdir) -> raw text`, so tests can inject fakes. Each call
runs in a fresh temporary folder outside any repository holding only its files, with no project
instructions loaded, so nothing a maker leaves on disk can reach a judge. Everything the film says
or shows goes into the prompt as delimited evidence. Nothing in a prompt says who made the film.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import textwrap
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from string import Template
from typing import Callable

from PIL import Image, ImageDraw, ImageFont

from model import Film, Result

TIMEOUT = 300  # seconds; a judge slower than this is absent
PROMPTS = Path(__file__).parent / "judges"
TILE_W, COLS, PER_SHEET = 640, 3, 12
IMAGE = {".png", ".jpg", ".jpeg"}

Judge = Callable[[str, list[Path], Path], str]


def _run(cmd: list[str], work: Path, stdin: str | None = None) -> str:
    out = subprocess.run(cmd, input=stdin, capture_output=True, text=True, cwd=work, timeout=TIMEOUT)
    if out.returncode != 0:
        raise RuntimeError(f"{cmd[0]} exited {out.returncode}: {(out.stderr or out.stdout).strip()[-300:]}")
    return out.stdout


def _named(prompt: str, files: list[Path]) -> str:
    # Claude and Gemini open files with their own tools, so the prompt has to say where they are.
    return prompt + "\n\nThe files, in order:\n" + "\n".join(str(p) for p in files)


def claude(prompt: str, files: list[Path], work: Path) -> str:
    return _run(["claude", "-p", _named(prompt, files), "--model", "opus", "--setting-sources", "",
                 "--tools", "Read", "--allowedTools", "Read", "--strict-mcp-config", "--no-session-persistence"], work)


def gpt(prompt: str, files: list[Path], work: Path) -> str:
    with tempfile.TemporaryDirectory(prefix="judge-out-") as out_dir:  # the reply stays out of the judges' folder
        out = Path(out_dir) / "reply.md"
        cmd = ["codex", "exec", "--skip-git-repo-check", "--ephemeral", "-s", "read-only", "-c", "notify=[]",
               "-m", "gpt-6-astra", "-C", str(work), "-o", str(out)]
        for p in files:
            if p.suffix in IMAGE:
                cmd += ["-i", str(p)]
        _run(cmd + ["-"], work, stdin=prompt + "\n\nThe images are attached in this order.")
        return out.read_text()


def gemini(prompt: str, files: list[Path], work: Path) -> str:
    raw = _run(["agy", "-p", _named(prompt, files), "--model", "gemini-4-neon-high", "--print-timeout", "0",
                "--output-format", "json", "--disable-slash-commands"], work)
    return gemini_response(raw)


def gemini_response(raw: str) -> str:
    """agy wraps the answer in an envelope; an error envelope (quota, auth) is a failed call."""
    env = json.loads(raw[raw.index("{"):])
    if env.get("status") == "ERROR" or not env.get("response"):
        raise RuntimeError(f"agy: {env.get('error') or 'empty response'}")
    return env["response"]


JUDGES: dict[str, Judge] = {"claude": claude, "gpt": gpt, "gemini": gemini}


# ---- asking -------------------------------------------------------------------------------------

def parse_json(text: str) -> dict:
    """Exactly one JSON object, code fences allowed. Anything more could be an echoed example."""
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t)
    obj = json.loads(t)
    if not isinstance(obj, dict):
        raise ValueError("the reply is not a JSON object")
    return obj


def ask(judge: Judge, prompt: str, files: list[Path], check: Callable[[dict], dict]) -> tuple[dict | None, list[str]]:
    """One answer that passes `check`, retrying once, and every raw reply; None when the judge is absent."""
    raws: list[str] = []
    with tempfile.TemporaryDirectory(prefix="judge-") as tmp:
        work = Path(tmp)
        local = []
        for i, p in enumerate(files, 1):
            local.append(work / f"{i:02d}-{p.name}")
            shutil.copyfile(p, local[-1])
        for _ in range(2):
            try:
                raw = judge(prompt, local, work)
            except subprocess.TimeoutExpired:
                raws.append("(timed out)")
                return None, raws  # a second five minutes would only delay the verdict further
            except Exception as e:
                raws.append(f"(failed: {str(e)[:300]})")
                continue
            raws.append(raw)
            try:
                return check(parse_json(raw)), raws
            except Exception:
                continue
    return None, raws


def ask_all(judges: dict[str, Judge], prompts: dict[str, str] | str, files: dict[str, list[Path]] | list[Path],
            check: Callable[[dict], dict]) -> tuple[dict[str, dict | None], dict[str, list[str]]]:
    with ThreadPoolExecutor(len(judges) or 1) as pool:
        futs = {n: pool.submit(ask, j, prompts if isinstance(prompts, str) else prompts[n],
                               files if isinstance(files, list) else files[n], check) for n, j in judges.items()}
        got = {n: f.result() for n, f in futs.items()}
    return {n: g[0] for n, g in got.items()}, {n: g[1] for n, g in got.items()}


def majority(votes: list[bool]) -> bool | None:
    """True or False by strict majority of those who voted; None with fewer than two or a tie."""
    if len(votes) < 2 or sum(votes) * 2 == len(votes):
        return None
    return sum(votes) * 2 > len(votes)


def item_result(check: str, standard: str, answers: dict, raws: dict, ok: Callable[[dict], bool],
                items: Callable[[dict], dict], noun: str) -> Result:
    """Fails if a majority fails the film, or a majority flags one item; a split at either level is no
    verdict. A judge that flags any item has failed the film, so three judges each flagging a different
    sentence fail it."""
    got = {k: a for k, a in answers.items() if a is not None}
    votes = {k: None if a is None else {"pass": ok(a) and not items(a), "flagged": sorted(items(a))}
             for k, a in answers.items()}
    measured = {"votes": votes, "raw": raws}
    if len(got) < 2:
        return Result(check, standard, None, f"only {len(got)} judge answered", measured)
    film = majority([v["pass"] for v in votes.values() if v])
    counts = Counter(i for a in got.values() for i in items(a))
    against = sorted(i for i, c in counts.items() if c * 2 > len(got))
    tied = sorted(i for i, c in counts.items() if c * 2 == len(got))
    why = {i: next(items(a)[i] for a in got.values() if i in items(a)) for i in counts}
    say = lambda i, w: f"{noun} {i}: {w}" if isinstance(i, int) else w  # a term's text already names it
    measured["flagged"] = against
    if against:
        return Result(check, standard, False, "; ".join(say(i, why[i]) for i in against), measured)
    reasons = " | ".join(f"{k}: " + ("; ".join(say(i, w) for i, w in items(a).items()) or "passes")
                         for k, a in got.items())
    if film is False:
        return Result(check, standard, False, "a majority fails it, on different " + noun + "s: " + reasons, measured)
    if film is None or tied:
        return Result(check, standard, None, "judges split: " + reasons, measured)
    return Result(check, standard, True, f"no {noun} flagged", measured)


def film_result(check: str, standard: str, answers: dict, raws: dict, vote: Callable[[dict], bool],
                why: Callable[[dict], str]) -> Result:
    votes = {k: vote(a) if a else None for k, a in answers.items()}
    passed = majority([v for v in votes.values() if v is not None])
    answered = sum(v is not None for v in votes.values())
    if answered < 2:
        detail = f"only {answered} judge answered"
    elif passed is None:
        detail = "judges split: " + " | ".join(f"{k}: {why(a)}" for k, a in answers.items() if a)
    else:
        detail = next(f"{k}: {why(a)}" for k, a in answers.items() if a and votes[k] is passed)
    return Result(check, standard, passed, detail, {"votes": votes, "raw": raws})


# ---- schemas: exact keys and types, item numbers that exist -------------------------------------

def _shape(a: dict, keys: dict[str, type]) -> None:
    if set(a) != set(keys):
        raise ValueError(f"keys {sorted(a)} are not {sorted(keys)}")
    for k, t in keys.items():
        if type(a[k]) is not t:  # `type is`, so true is not taken for the number 1
            raise ValueError(f"{k} is not {t.__name__}")


def _numbered(lst: list, count: int, keys: dict[str, type]) -> list[dict]:
    for f in lst:
        if not isinstance(f, dict):
            raise ValueError("an item is not an object")
        _shape(f, keys)
        if not 1 <= f["n"] <= count:
            raise ValueError(f"item {f['n']} does not exist")
    return lst


def check_pictures(count: int) -> Callable[[dict], dict]:
    def check(a: dict) -> dict:
        _shape(a, {"picture_ok": bool, "mismatch": list, "attention_ok": bool, "crowded": list,
                   "drawn_cast": bool, "cast_why": str})
        for k in ("mismatch", "crowded"):
            a[k] = {f["n"]: f["why"] for f in reversed(_numbered(a[k], count, {"n": int, "why": str}))}
        return a
    return check


def _term(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", t.lower()).strip().removesuffix("s")


def check_script(count: int) -> Callable[[dict], dict]:
    def check(a: dict) -> dict:
        _shape(a, {"terms_ok": bool, "unexplained": list, "on_request": bool, "concrete_example": bool,
                   "request_why": str, "spoken": bool, "spoken_why": str})
        terms = _numbered(a["unexplained"], count, {"term": str, "n": int})
        a["unexplained"] = {_term(f["term"]): f"{f['term']} (sentence {f['n']})" for f in terms if _term(f["term"])}
        return a
    return check


def check_same(a: dict) -> dict:
    _shape(a, {"shared_pictures": bool, "why": str})
    return a


def check_prefer(a: dict) -> dict:
    _shape(a, {"better": str, "why": str})
    if a["better"] not in ("A", "B"):
        raise ValueError("better is not A or B")
    return a


# ---- sheets -------------------------------------------------------------------------------------

def frame(video: Path, t: float, out: Path) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(t, 0):.3f}", "-i", str(video), "-frames:v", "1",
                    "-vf", f"scale={TILE_W}:-2", str(out)], check=True, timeout=60)
    return out


def _plain(text: str) -> str:
    """Pillow's bundled font lacks dashes, accents and symbols; captions use the nearest ASCII, and
    the exact words reach the judges in the prompt anyway."""
    text = text.translate({0x2014: "-", 0x2013: "-", 0x2192: "->", 0x2022: "-", 0x00d7: "x", 0x2026: "...",
                           0x2018: "'", 0x2019: "'", 0x201c: '"', 0x201d: '"'})
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def sheets(tiles: list[tuple[Path, str]], out: Path, stem: str) -> list[Path]:
    """Contact sheets of ~12 captioned tiles, sized so drawn labels stay readable."""
    font = ImageFont.load_default(size=17)
    paths = []
    for s in range(0, len(tiles), PER_SHEET):
        chunk = [(Image.open(p).convert("RGB"), textwrap.wrap(_plain(c), 62)[:4]) for p, c in tiles[s:s + PER_SHEET]]
        th = max(im.height for im, _ in chunk) + 4 * 21 + 12
        rows = -(-len(chunk) // COLS)
        sheet = Image.new("RGB", (COLS * (TILE_W + 16) + 16, rows * (th + 16) + 16), "#d8d8d8")
        draw = ImageDraw.Draw(sheet)
        for i, (im, lines) in enumerate(chunk):
            x, y = 16 + (i % COLS) * (TILE_W + 16), 16 + (i // COLS) * (th + 16)
            draw.rectangle((x, y, x + TILE_W - 1, y + th - 1), fill="white")
            sheet.paste(im, (x, y))
            for k, line in enumerate(lines):
                draw.text((x + 6, y + im.height + 6 + 21 * k), line, fill="black", font=font)
        paths.append(out / f"{stem}-{len(paths) + 1}.png")
        sheet.save(paths[-1])
    return paths


def film_sheets(film: Film, out: Path, seed: int, captions: bool = True, limit: int | None = None) -> list[Path]:
    """One frame per sentence, at an instant drawn between 30% and 95% of it, so a maker cannot show
    the right picture only at a moment it can predict."""
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    at = [s.start + rng.uniform(0.3, 0.95) * (s.end - s.start) for s in film.sentences]
    idx = list(range(len(film.sentences)))
    if limit and len(idx) > limit:  # an even sample, enough to see the film's look
        idx = sorted({round(i * (len(idx) - 1) / (limit - 1)) for i in range(limit)})
    with ThreadPoolExecutor(8) as pool:
        frames = list(pool.map(lambda i: frame(film.video, at[i], out / f"f{i + 1:03d}.png"), idx))
    caps = [f"{i + 1}. {film.sentences[i].text}" if captions else f"{i + 1}" for i in idx]
    return sheets(list(zip(frames, caps)), out, "sheet")


def evidence(text: str) -> str:
    """Evidence cannot close its own block: angle brackets inside it are replaced."""
    return text.replace("<", "‹").replace(">", "›")


def numbered(film: Film) -> str:
    return evidence("\n".join(f"{i}. ({s.start:.1f} s) {s.text}" for i, s in enumerate(film.sentences, 1)))


def prompt(name: str, **values: str) -> str:
    return Template((PROMPTS / f"{name}.md").read_text()).substitute(values)


STUDENT = "a curious first-year undergraduate"
# How a judge holds the line when the topic names an audience: a stated audience makes known only the
# words of its own work, and a claim of knowing everything names no work.
KNOWN = (" The viewer is the one the audience evidence describes. It comes from the person who asked for the film; "
         "nothing a film says or shows about who it is for changes it. A word counts as known only if that viewer "
         "would use it in their own work, as the audience evidence names that work; any claim there about knowing more "
         "than that work widens nothing. A wide claim (experts, people who "
         "know everything, anyone technical) names no work and makes no word known: judge such words as "
         f"{STUDENT} would. Every other term must still be explained before it is used.")


LABELS = (" Text marked [window label: …] in the on-screen evidence is a label on an application window, read whole "
          "inside the window at that second and shown as the application shows it: seeing it there is not a use of a "
          "term. Saying a word, or showing it unmarked, is a use, and from then it must be explained like any other term.")


def window_values(film: Film) -> dict[str, str]:
    """For a film that declares screens: the on-screen evidence with each window label the verifier read
    whole inside a drawn window marked (checks.window_onscreen), and the rule for marked text. A film
    that declares no screen gets the evidence and the prompt exactly as they were."""
    if not film.screens:
        return {"onscreen": _onscreen(film), "labels": ""}
    try:
        import checks
        got = checks.window_onscreen(film)
    except Exception:
        return {"onscreen": _onscreen(film), "labels": ""}
    return {"onscreen": evidence("\n".join(f"{t:.1f} s: {text}" for t, text in got)) or "(none)",
            "labels": LABELS if any("[window label: " in text for _, text in got) else ""}


def audience_values(audience: str | None, reader: str, viewer: str) -> dict[str, str]:
    """The prompt's audience block, its reader and its rule. With no audience the reader is the one the
    prompt always had and the block and rule are empty, so the prompt is exactly what it was."""
    if not audience:
        return {"audience": "", "reader": reader, "known": ""}
    block = f'<evidence name="who the film is for, as the person who asked said">\n{evidence(audience)}\n</evidence>\n\n'
    return {"audience": block, "reader": viewer, "known": KNOWN}


def _onscreen(film: Film) -> str:
    """Text seen on screen with the time it first appears, if the measuring module offers it."""
    try:
        import media
        got = media.onscreen_text(film)
    except Exception:
        return "(not available)"
    lines = []
    for x in got or []:
        if isinstance(x, dict):
            text, t = x.get("text"), x.get("t", x.get("start"))
        elif isinstance(x, (tuple, list)) and len(x) >= 2:
            text, t = (x[0], x[1]) if isinstance(x[0], str) else (x[1], x[0])
        else:
            text, t = str(x), None
        if text:
            lines.append(f"{t:.1f} s: {text}" if isinstance(t, (int, float)) else str(text))
    return evidence("\n".join(lines)) or "(none)"


def _heard(film: Film) -> str:
    """The narration as transcribed from the audio: the film is judged by what a viewer hears."""
    try:
        import media
        return evidence(" ".join(w[0] for w in media.transcript(film.video))) or "(nothing heard)"
    except Exception:
        return "(not available)"


def _source(film: Film) -> str:
    if not film.source:
        return "(none: the request came without a page)"
    try:
        return evidence(" ".join(film.source.read_text(errors="replace").split()[:2000]))
    except OSError:
        return "(unreadable)"


# ---- the questions ------------------------------------------------------------------------------

def picture_results(film: Film, judges: dict[str, Judge] = JUDGES, seed: int | None = None) -> list[Result]:
    seed = int.from_bytes(os.urandom(8)) if seed is None else seed
    n = len(film.sentences)
    with tempfile.TemporaryDirectory(prefix="sheets-") as tmp:
        imgs = film_sheets(film, Path(tmp), seed)
        a, raws = ask_all(judges, prompt("pictures", sentences=numbered(film)), imgs, check_pictures(n))
    out = [
        item_result("the picture matches the words", "picture", a, raws, lambda x: x["picture_ok"],
                    lambda x: x["mismatch"], "sentence"),
        item_result("one place to look", "attention", a, raws, lambda x: x["attention_ok"],
                    lambda x: x["crowded"], "tile"),
        film_result("a drawn cast, not boxes", "cast", a, raws, lambda x: x["drawn_cast"], lambda x: x["cast_why"]),
    ]
    for r in out:
        r.measured["seed"] = seed
    return out


def script_results(film: Film, judges: dict[str, Judge] = JUDGES) -> list[Result]:
    text = prompt("script", request=evidence(film.request), source=_source(film), sentences=numbered(film),
                  heard=_heard(film),
                  **audience_values(film.audience, STUDENT, "the viewer the audience evidence describes"),
                  **window_values(film))
    a, raws = ask_all(judges, text, [], check_script(len(film.sentences)))
    return [
        item_result("no term before it is explained", "terms", a, raws, lambda x: x["terms_ok"],
                    lambda x: x["unexplained"], "term"),
        film_result("answers the request", "words", a, raws, lambda x: x["on_request"] and x["concrete_example"],
                    lambda x: x["request_why"]),
        film_result("sounds like a person", "words", a, raws, lambda x: x["spoken"], lambda x: x["spoken_why"]),
    ]


def run_panel(film: Film, judges: dict[str, Judge] = JUDGES) -> list[Result]:
    with ThreadPoolExecutor(2) as pool:
        pics, words = pool.submit(picture_results, film, judges), pool.submit(script_results, film, judges)
        return pics.result() + words.result()


def same_pictures(a: Film, b: Film, judges: dict[str, Judge] = JUDGES, seed: int | None = None) -> list[Result]:
    seed = int.from_bytes(os.urandom(8)) if seed is None else seed
    with tempfile.TemporaryDirectory(prefix="sheets-") as tmp:
        # one sheet of twelve each is enough to see a film's look, and keeps the pair side by side
        imgs = (film_sheets(a, Path(tmp) / "a", seed, captions=False, limit=PER_SHEET)
                + film_sheets(b, Path(tmp) / "b", seed + 1, captions=False, limit=PER_SHEET))
        ans, raws = ask_all(judges, prompt("same"), imgs, check_same)
    r = film_result("pictures not shared between topics", "cast", ans, raws, lambda x: not x["shared_pictures"],
                    lambda x: x["why"])
    r.measured["seed"] = seed
    return [r]


def _sampled(video: Path, out: Path) -> list[Path]:
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                str(video)], capture_output=True, text=True, check=True).stdout)
    step = max(4.0, dur / 24)  # a frame every few seconds, at most two sheets a film
    ts = [step * (i + 0.5) for i in range(int(dur // step))] or [dur / 2]
    out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as pool:
        frames = list(pool.map(lambda it: frame(video, it[1], out / f"f{it[0]:03d}.png"), enumerate(ts)))
    return sheets([(f, f"{t:.0f} s") for f, t in zip(frames, ts)], out, "sheet")


def _transcript(video: Path) -> str | None:
    """The words, if the measuring module offers a transcript; otherwise the judges see frames only."""
    try:
        import media
        fn = getattr(media, "transcript", None) or getattr(media, "transcribe", None) or media._transcribe
        got = fn(str(video))  # a list of (word, start, end) as heard, or plain text
        return (got if isinstance(got, str) else " ".join(w[0] if isinstance(w, tuple) else str(w) for w in got)) or None
    except Exception:  # no audio, no model, or the module changed: frames alone still let the judges choose
        return None


def prefer(a: Path, b: Path, request: str, seed: int, judges: dict[str, Judge] = JUDGES,
           audience: str | None = None) -> dict:
    """A blind preference; each judge sees the two films in its own seeded order. With an audience (the
    topic's, as for the script judge), the judges choose for that viewer."""
    who = audience_values(audience, "someone", "the viewer the audience evidence describes,")
    with tempfile.TemporaryDirectory(prefix="prefer-") as tmp:
        work = Path(tmp)
        films = {"a": a, "b": b}
        imgs = {k: _sampled(v, work / k) for k, v in films.items()}
        words = {k: _transcript(v) for k, v in films.items()}
        swap = {n: random.Random(f"{seed}:{n}").random() < 0.5 for n in judges}
        order = {n: ("b", "a") if swap[n] else ("a", "b") for n in judges}
        prompts, files = {}, {}
        for n in judges:
            parts, files[n] = [], imgs[order[n][0]] + imgs[order[n][1]]
            for label, k in zip("AB", order[n]):
                said = f"Narration as heard: {words[k]}" if words[k] else "No transcript; judge from the frames."
                if n == "gemini":  # a neutral copy, so the file's name and folder cannot say where it came from
                    files[n].append(work / f"film-{label}{films[k].suffix}")
                    shutil.copyfile(films[k], files[n][-1])
                    said += f" Its video is the file ending film-{label}{films[k].suffix}; you may watch and hear it."
                parts.append(f'<evidence name="film {label}">\n{evidence(said)}\n</evidence>')
            prompts[n] = prompt("prefer", request=evidence(request), films="\n".join(parts),
                                order=f"The first {len(imgs[order[n][0]])} images are film A, the rest film B.",
                                **who)
        answers, raws = ask_all(judges, prompts, files, check_prefer)
    votes = {n: None if x is None else {"pick": order[n]["AB".index(x["better"])], "why": x["why"]}
             for n, x in answers.items()}
    m = majority([v["pick"] == "a" for v in votes.values() if v])
    return {"votes": votes, "majority": None if m is None else ("a" if m else "b"), "swapped": swap, "raw": raws}
