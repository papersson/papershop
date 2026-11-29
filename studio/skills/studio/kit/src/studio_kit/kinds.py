"""The film's kind: what a request asks of the director, the script and the review.

  overview   a quick overview: the director watches the result; the script is written, not reviewed;
             the cast and look are reused from a house look; scripted checks only
  topic      the director's own topic: the argument and example are planned with the director, who
             hears the narration; the script is agreed before pictures; one review pass
  polished   a polished film: notes at checkpoints; the script is locked before polishing; a cast
             and look designed first (the kodawari bible); hill climbing with blind panels (polish.md)

`video.json` "kind" records it. A film without one is what the kit made before kinds existed: a
`topic`, or `polished` when it has "kodawari": true, so every such film shoots and checks as before.
Moving up a kind only adds requirements; nothing is made again.
"""
from . import settings

KINDS = {
    "overview": {"panel": False, "story_lock": False, "reviewers": 0, "bible": False, "polish": False, "self_watch": True},
    "topic": {"panel": True, "story_lock": True, "reviewers": 2, "bible": False, "polish": False, "self_watch": True},
    "polished": {"panel": True, "story_lock": True, "reviewers": 2, "bible": True, "polish": True, "self_watch": True},
}
ORDER = list(KINDS)

SAYS = {
    "panel": "the story panel reads the brief and script before the shoot (`studio panel`)",
    "story_lock": "the director agrees the story before pictures",
    "bible": "the shoot obeys a bible of the film's own world, cast and look (references/kodawari.md)",
    "polish": "the review is a polish with blind panels (references/polish.md)",
    "self_watch": "each chapter is watched muted by its builder before `studio done`",
}


def declared(video):
    """The kind video.json names, or None for a film made before kinds."""
    return settings.raw(video).get("kind")


def kind(video):
    """The film's kind: video.json "kind", else "polished" when it opted in to kodawari, else "topic"."""
    raw = settings.raw(video)
    k = raw.get("kind")
    if k is not None:
        if k not in KINDS:
            raise SystemExit(f"video.json kind must be one of {', '.join(KINDS)} (got {k!r})")
        return k
    return "polished" if raw.get("kodawari") else "topic"


def needs(video, what):
    """What the film's kind asks: a requirement (panel, bible...) as a bool, or the reviewer count."""
    k = kind(video)
    if what == "bible" and settings.raw(video).get("kodawari"):
        return True       # an opted-in film keeps its bible whatever kind it names
    return KINDS[k][what]


def describe(video):
    k = kind(video)
    lines = [f"{video}: {k}" + ("" if declared(video) else " (no kind in video.json; derived)")]
    lines += [f"  needs: {SAYS[w]}" for w in SAYS if needs(video, w)]
    lines.append(f"  reviewers per chapter: {needs(video, 'reviewers')}")
    return "\n".join(lines)


def main(args):
    if args.kind:
        old = kind(args.video)
        if args.kind not in KINDS:
            raise SystemExit(f"kind must be one of {', '.join(KINDS)}")
        if ORDER.index(args.kind) < ORDER.index(old) and not args.down:
            raise SystemExit(f"{args.video} is {old}; moving down to {args.kind} drops requirements. Pass --down if the director asked for it.")
        settings.update(args.video, kind=args.kind)
    print(describe(args.video))
    return 0
