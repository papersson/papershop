"""The builder's own watch, and the gate a chapter passes before it is done.

  studio watch VIDEO --chapter CLIP            render the chapter's draft in its private work folder
                                               and a muted strip of it (STRIP_FPS frames a second), to
                                               watch once, muted, at full speed
  studio watch VIDEO --chapter CLIP --note F   record what the builder saw (the file's text) for the
                                               chapter's current version: .cache/chapters/CLIP/watch.json
  studio watch VIDEO --fresh                   a fresh viewer for every chapter draft: the configured
                                               watcher role (roles.py), from a different model family
                                               where there is one; skipped, saying why, without one
  studio done VIDEO --chapter CLIP             the chapter is done: emits chapter.done, or refuses

`done` refuses unless the chapter's last check (studio check --chapter) ran on its current version
with no limit, every look in it is fixed or answered (studio intended), and a watch is recorded for
the current version. It can prove that a record exists, not that anyone watched.
"""
import json
import shlex
import time
from pathlib import Path

from . import chapter, keys, timeline as tl

STRIP_FPS = 2       # frames a second in the muted strip; the analysis's proposal, enough to see what is on screen when
STRIP_WIDTH = 320   # px per strip frame; the sheets' strip width


def cache(video, clip):
    return Path(video) / ".cache" / "chapters" / clip


def current_key(video, clip):
    """The chapter's clip key as its private work folder computes it (the version a check ran on)."""
    with chapter.working_copy(video, clip) as (work, timeline):
        return keys.clip_key(work, timeline, clip, "check")


def record_check(video, clip, key):
    """Stored beside check.json by `studio check --chapter`: the version its rows are for."""
    f = cache(video, clip) / "check-key.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"key": key}) + "\n")


def render(video, clip):
    """The chapter's draft and its strip, rendered in the work folder: (movie, strip)."""
    from . import proc
    from .engine import Engine
    out = cache(video, clip) / "watch"
    out.mkdir(parents=True, exist_ok=True)
    movie = out / f"{clip}.mp4"
    with chapter.working_copy(video, clip) as (work, _):
        Engine(work).render(clip, str(movie), "draft")
    strip = out / "strip.png"
    proc.ffmpeg("-i", str(movie), "-vf", f"fps={STRIP_FPS},scale={STRIP_WIDTH}:-2,tile=8x100:padding=4:margin=4",
                "-frames:v", "1", str(strip))
    return movie, strip


def note(video, clip, text):
    key = current_key(video, clip)
    if not text.strip():
        raise SystemExit("the note is empty: write what you saw, muted, at full speed")
    f = cache(video, clip) / "watch.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"key": key, "seen": text.strip(), "at": time.strftime("%Y-%m-%d %H:%M")}, indent=1) + "\n")
    return f


def fresh(video):
    """Send each chapter's draft to the watcher role; write research/reviews/fresh-N.md. Returns lines."""
    from . import review, roles
    watchers = [e for e in roles.all("watcher") if e.get("video")]
    if not watchers:
        return ["fresh viewer skipped: no watcher that takes video is named in " + str(roles.path())
                + "; ask a fresh agent of the main session to watch the drafts muted instead"]
    builder = roles.all("reader")[0].get("family")
    chosen = next((e for e in watchers if e.get("family") and e.get("family") != builder), watchers[0])
    reviews = Path(video) / "research" / "reviews"
    reviews.mkdir(parents=True, exist_ok=True)
    n = 1 + max([int(p.stem.split("-")[1]) for p in reviews.glob("fresh-*.md") if p.stem.split("-")[1].isdigit()] or [0])
    parts = []
    for c in tl.load(video)["tracks"]["scene"]:
        movie, _ = render(video, c["id"])
        prompt = (f"Watch {movie} once, muted, at full speed, as a viewer who has never seen this film. Say what you "
                  "understood, where you were lost, and every moment the picture was empty, still while something new "
                  "was said, or hard to read. Name each moment by its second. Do not suggest wording.")
        answer = review.run_reviewer(prompt, role="watcher", entry=chosen)
        parts.append(f"## {c['id']}\n\n{answer.strip()}\n")
    out = reviews / f"fresh-{n}.md"
    out.write_text(f"# Fresh viewer {n}\n\nWatcher: {chosen['command']}" + (f" ({chosen['family']})" if chosen.get("family") else "")
                   + "\n\n" + "\n".join(parts))
    return [f"fresh viewer: {out}"]


def gate(video, clip):
    """[] when the chapter may be done, else one line per reason."""
    from . import intended
    from .check import tier
    reasons, here = [], cache(video, clip)
    key = current_key(video, clip)
    v = shlex.quote(str(video))
    rows_file, key_file = here / "check.json", here / "check-key.json"
    if not rows_file.exists() or not key_file.exists():
        return [f"no check of this chapter recorded: run `studio check {v} --chapter {clip}`"]
    if json.loads(key_file.read_text()).get("key") != key:
        reasons.append(f"the last check ran on an earlier version of the chapter: run `studio check {v} --chapter {clip}` again")
    else:
        rows = [{k: x for k, x in r.items() if k != "intended"} for r in json.loads(rows_file.read_text()) if r.get("tier") != "note"]
        rows = intended.apply(video, rows)
        for r in rows:
            if tier(r) == "limit":
                reasons.append(f"limit: {r['check']} at {r.get('t', '-')}: {r.get('detail', '')} (fix it)")
        for r in intended.open_looks(rows):
            at = r.get("t")
            reasons.append(f"look: {r['check']} at {at if at is not None else '-'}: {r.get('detail', '')}\n"
                           f"  fix it and check again, or answer: studio intended {v} --chapter {clip} --check {r['check']}"
                           + (f" --at {at}" if at is not None else "") + (f" --to {r['end']}" if r.get("end") is not None else "")
                           + ' --reason "why it is meant"')
    watch = here / "watch.json"
    if not watch.exists() or json.loads(watch.read_text()).get("key") != key:
        reasons.append(f"no watch recorded for this version: `studio watch {v} --chapter {clip}`, watch it muted at full speed, "
                       f"then `studio watch {v} --chapter {clip} --note FILE` with what you saw")
    return reasons


def main_watch(args):
    if args.fresh:
        print("\n".join(fresh(args.video)))
        return 0
    if not args.chapter:
        raise SystemExit("studio watch needs --chapter CLIP, or --fresh")
    chapter.validate(Path(args.video).resolve(), args.chapter)
    if args.note:
        f = note(args.video, args.chapter, Path(args.note).read_text())
        print(f"watch recorded for this version of {args.chapter}: {f}")
        return 0
    movie, strip = render(args.video, args.chapter)
    print(f"Watch {movie} once, muted, at full speed; the strip is {strip}.\n"
          f"Then write what you saw, as a viewer would, and record it: studio watch {shlex.quote(str(args.video))} --chapter {args.chapter} --note FILE")
    return 0


def main_done(args):
    from . import events
    chapter.validate(Path(args.video).resolve(), args.chapter)
    reasons = gate(args.video, args.chapter)
    if reasons:
        print(f"{args.chapter} is not done yet:\n" + "\n".join(f"- {r}" for r in reasons))
        return 1
    events.emit(args.video, "chapter.done", " ".join(args.message) or "Checked, answered and watched", lane=args.chapter)
    print(f"{args.chapter} is done")
    return 0
