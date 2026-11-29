"""`studio variant VIDEO --chapter CLIP --scene FILE [--range A B] --out MP4`: render another version
of a chapter's scene without touching the live one.

The chapter's private work folder (chapter.working_copy) gets FILE as scenes/CLIP.js, and the draft
renders from there. FILE lives in the chapter's own data folder, data/CLIP/variants/, so a chapter
agent can build several versions of a moment within the files it owns, then compare them blind
(`studio blind VIDEO NAME --item CLIP v1.mp4 v2.mp4 v3.mp4`).
"""
import shutil
from pathlib import Path

from . import chapter


def render(video, clip, scene, out, span=None, quality="draft"):
    video = Path(video).resolve()
    scene = Path(scene).resolve()
    allowed = video / "data" / clip / "variants"
    if allowed.resolve() not in scene.parents:
        raise SystemExit(f"a variant lives in {allowed}/ (the chapter's own files); got {scene}")
    if not scene.is_file():
        raise SystemExit(f"no variant at {scene}")
    from .engine import Engine
    with chapter.working_copy(video, clip) as (work, _):
        shutil.copyfile(scene, work / "scenes" / f"{clip}.js")
        Engine(work).render(clip, str(out), quality, list(span) if span else None)
    return Path(out)


def main(args):
    out = render(args.video, args.chapter, args.scene, args.out, args.range)
    print(f"variant of {args.chapter} rendered: {out} (scenes/{args.chapter}.js is unchanged)")
    return 0
