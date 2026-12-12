#!/usr/bin/env python3
"""Screenshot every click of a presentation page, finished, at three sizes, plus chosen clicks mid-motion.

    python3 -I scripts/shoot_page.py OUT_DIR --out shots --mid 3,8 [--at 450] [--sizes 1440x900] [--scale 2] [--strip]

Writes shots/<W>x<H>/07.png for click 7 finished (00.png is the cover), shots/mid/08-450ms.png for
click 8 frozen 450 ms into its motion, shots/strip.png for every click as small multiples (--strip),
shots/captions.md: each click's number, chapter and caption beside its screenshot, which is the
packet a fresh reader gets, and shots/attention.md, the brief for the attention reviewer. Runs in parallel, one headless Chrome (with its own temporary profile)
per shot. Virtual time makes the shots deterministic.
"""
import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pagelib  # noqa: E402


ATTENTION = """# Attention review: {title}

You are reviewing a click-through page for where the reader's eye goes, and nothing else. Another
reader checks whether the page explains its subject; leave wording, accuracy and beauty to them.

Read {out}/captions.md, then open every finished shot in {out}/{size}/ in order, and the frozen
mid-motion shots in {out}/mid/ if there are any. Compare each shot with the one before it.

For each click, answer in order:

1. The place. Where should the eye be, and what sends it there: the only bright thing, the only
   thing that moved, the largest new thing? If you cannot tell, that is the finding.
2. The rivals. What else is bright, new or moving? Anything that competes with the place is a
   finding, unless both are one idea in one place.
3. The jump. Is the place near where the eye was on the click before, or carried there by
   something visibly travelling? A jump across the stage with nothing to follow is a finding.
4. The consequence. When this change causes another somewhere else, does the second one wait for
   its own click?
5. The absence. When the point is that something did not happen (no reply, an empty slot, a list
   that ends), is the absence drawn, or does it only fail to appear?
6. The clutter. Is anything on the stage that this click does not need, and that has not stepped
   back? Is anything pointed at with a box, a ring or a glow instead of brightness or a thin
   underline? Is the caption beside the place, or does the eye have to leave the place to read it?
7. The wrong conclusion. What would someone new to the subject conclude from the order, grouping
   or spacing that is not true of it? Name the conclusion and the picture that suggests it.

Report only what you see in the shots, each finding with its click number, and propose one specific
change for it: what should dim, wait, move closer, grow, or get its own click. Say so when every
click had one place to look and nothing misled.
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out_dir")
    ap.add_argument("--out", default=None, help="where the shots go (default OUT_DIR/shots)")
    ap.add_argument("--mid", default="", help="clicks to freeze mid-motion, e.g. 3,8")
    ap.add_argument("--at", type=int, default=450, help="ms into the motion for --mid (default 450)")
    ap.add_argument("--sizes", help="WxH,WxH (default: 2000x1150,1440x900,1280x720)")
    ap.add_argument("--scale", type=int, default=1, help="device scale factor; 2 for shots a person will see")
    ap.add_argument("--strip", action="store_true", help="also shoot the ?strip overview")
    args = ap.parse_args()
    chrome = pagelib.find_chrome()
    if not chrome:
        sys.exit(pagelib.NO_BROWSER)
    sizes = [tuple(int(v) for v in s.split("x")) for s in args.sizes.split(",")] if args.sizes else pagelib.SIZES
    out = Path(args.out) if args.out else Path(args.out_dir) / "shots"

    rep = pagelib.check_report(chrome, args.out_dir, (1440, 900))
    if rep.get("errors"):
        sys.exit("the page has errors; run check_page.py first:\n" + "\n".join(rep["errors"]))
    frames = rep["frames"]
    jobs = []  # (path, size, url, budget)
    for w, h in sizes:
        for f in frames:
            jobs.append((out / f"{w}x{h}" / f"{f['n']:02d}.png", (w, h), pagelib.page_url(args.out_dir, "", str(f["n"])), 3000))
    mids = [int(m) for m in args.mid.split(",") if m.strip()]
    for n in mids:
        if not 1 <= n <= rep["clicks"]:
            sys.exit(f"--mid {n}: clicks run from 1 to {rep['clicks']}")
        w, h = sizes[len(sizes) // 2]
        jobs.append((out / "mid" / f"{n:02d}-{args.at}ms.png", (w, h), pagelib.page_url(args.out_dir, f"mid={n}&at={args.at}"), 3000))
    if args.strip:
        rows = -(-len(frames) // 4)
        jobs.append((out / "strip.png", (1780, 120 + rows * 330), pagelib.page_url(args.out_dir, "strip"), 2000))

    def shoot(job):
        path, size, url, budget = job
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.unlink()
        result = pagelib.run_chrome(chrome, size, url, [f"--screenshot={path.resolve()}"], args.scale, budget)
        return None if path.exists() else f"{path}: no screenshot ({(result.stderr or '').strip().splitlines()[-1:]})"

    with ThreadPoolExecutor(min(8, os.cpu_count() or 2)) as pool:
        failures = [f for f in pool.map(shoot, jobs) if f]

    w, h = sizes[len(sizes) // 2]
    lines = [f"# {rep['title']}", "", f"Finished state of every click at {w}x{h}.", ""]
    for f in frames:
        chapter = rep["chapters"][f["chapter"] - 1] if f["chapter"] else "cover"
        label = "cover" if f["n"] == 0 else f"{f['n']}/{rep['clicks']}"
        lines += [f"## {label}: {chapter}", "", f"![{label}]({w}x{h}/{f['n']:02d}.png)", "",
                  f"> {f['caption']}" if f["caption"] else "_(a card: the chapter's title alone)_" if f.get("card") else "_(no caption)_", ""]
    (out / "captions.md").write_text("\n".join(lines))
    (out / "attention.md").write_text(ATTENTION.format(title=rep["title"], size=f"{w}x{h}", out=out.resolve()))
    for f in failures:
        print(f)
    print(f"{len(jobs) - len(failures)} shots in {out}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
