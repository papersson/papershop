#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow==12.3.0"]
# ///
"""Plan one image request, preserve its outputs, or review existing artwork."""

import argparse
import json
import math
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import agy_client
import gemini
from artwork import (
    MAX_BYTES,
    RASTER,
    SVG,
    compare,
    describe,
    digest,
    layer_issues,
    read,
    sheet,
    stack,
)

ASPECTS = ("1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9")
REF_ROLES = ("style", "cast", "prop", "layout", "source")


def emit(obj):
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def brief(path):
    if not path:
        return None
    data = json.loads(read(path, 64 * 1024))
    allowed = {"purpose", "frame", "fixed", "moves", "blank", "anchors"}
    if not isinstance(data, dict) or set(data) - allowed:
        raise ValueError("Check shot fields against examples/film-shot.json")
    if not isinstance(data.get("purpose"), str) or not data["purpose"].strip():
        raise ValueError("The shot needs a teaching purpose")
    frame = data.get("frame")
    if (
        not isinstance(frame, list)
        or len(frame) != 2
        or not all(type(v) is int and v > 0 for v in frame)
    ):
        raise ValueError("Frame must be [width, height] in pixels")
    for field in ("fixed", "moves", "blank"):
        values = data.get(field, [])
        if not isinstance(values, list) or not all(isinstance(s, str) and s.strip() for s in values):
            raise ValueError(f"{field} must list named objects or areas")
    anchors = data.get("anchors", {})
    if not isinstance(anchors, dict) or any(
        not name.strip()
        or not isinstance(xy, list)
        or len(xy) != 2
        or not all(type(x) in (float, int) and 0 <= x <= 1 and math.isfinite(x) for x in xy)
        for name, xy in anchors.items()
    ):
        raise ValueError("Suggested anchors must be named [x, y] fractions from 0 to 1")
    return data


def inputs(refs):
    if len(refs) > 14:
        raise ValueError("Too many references for a single request")
    media, records = [], []
    total = 0
    for arg in refs:
        role, sep, name = arg.partition("=")
        if not sep or role not in REF_ROLES or not name:
            raise ValueError("Use --ref ROLE=FILE with " + ", ".join(REF_ROLES))
        data = read(Path(name), 20_000_000)
        total += len(data)
        if total > 20_000_000:
            raise ValueError("Combined reference data exceeds 20 MB")
        info = describe(data)
        if info["format"] not in RASTER:
            raise ValueError("References must be PNG, JPEG or WebP")
        media.append((RASTER[info["format"]], data))
        records.append({"role": role, "sha256": info["sha256"]})
    return media, records


def plan(args, report):
    prompt = read(args.prompt, 64 * 1024).decode("utf-8")
    if not prompt.strip():
        raise ValueError("The image prompt is empty")
    refs, records = inputs(args.ref)
    report.update(
        promptSHA256=digest(prompt.encode()),
        references=records,
        aspect=args.aspect,
        requestedModel=gemini.MODEL,
    )
    body = None
    if args.route == "gemini":
        body = gemini.request(
            prompt, refs, args.aspect, args.size, args.thinking, args.background, args.svg
        )
        if len(body) > 20_000_000:
            raise ValueError("Request exceeds this helper's 20 MB inline limit")
        report.update(
            requestSHA256=digest(body),
            requestBytes=len(body),
            revision=gemini.REVISION,
            size=args.size,
            thinking=args.thinking,
            task="svg_layering" if args.svg else "image",
        )
        if not args.svg:
            report["background"] = args.background
    else:
        report["useG1Credits"] = False
    return prompt, refs, body


def collect(args):
    roles = args.layers
    if roles and (len(roles) < 2 or len(set(roles)) != len(roles) or any(not r.strip() for r in roles)):
        raise ValueError("Supply at least two distinct layer names, back to front")
    report = {"schema": 1, "route": args.route, "assets": [], "issues": []}
    if args.brief:
        report["shot"] = brief(args.brief)
    if roles:
        report["expectedLayers"] = roles
    folder = args.out
    if args.route != "extract":
        prompt, refs, body = plan(args, report)
        if not args.send:
            emit({**report, "status": "plan", "sent": False})
            return
        if not folder:
            raise ValueError("Sending requires --out with a new directory")
        if args.route == "gemini":
            if not args.allow_metered:
                raise ValueError("Metered API requires explicit authorization and --allow-metered")
            key = os.environ.get("GEMINI_API_KEY", "")
            if not key or key.startswith("op://") or not key.isascii() or any(c.isspace() for c in key):
                raise ValueError("Inject GEMINI_API_KEY through the local secret manager")
    else:
        raw = read(args.response, 4 * MAX_BYTES)
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    assets = report["assets"]
    issues = report["issues"]

    def save(name, data, mime, source):
        try:
            item = describe(data, mime)
        except (ValueError, OSError, ET.ParseError) as exc:
            item = {"sha256": digest(data), "bytes": len(data), "format": "unverified"}
            issues.append(f"{name} failed inspection ({type(exc).__name__})")
        # Preserve suspect content byte for byte without handing an active file to a viewer.
        if item.get("warnings") or item["format"] == "unverified":
            name += ".txt"
            item["reviewOnly"] = True
        (folder / name).write_bytes(data)
        role = "illustration"
        if args.svg:
            role = "svg-candidate" if mime == SVG else "preview"
        elif roles:
            role = roles[len(assets)] if len(assets) < len(roles) else "unexpected"
        assets.append({"file": name, "role": role, "origin": source, **item})

    def record(status):
        report["status"] = status
        path = folder / "manifest.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)

    record("in-progress")
    try:
        if args.route != "extract":
            (folder / "prompt.txt").write_bytes(prompt.encode())
        if args.route == "agy":
            agy_client.generate(prompt, refs, args.aspect, report, save)
        else:
            if args.route == "gemini":
                if not refs:
                    (folder / "request.json").write_bytes(body)
                report["clientAttempts"] = 1
                raw = gemini.post(body, key, report)
            gemini.unpack(raw, folder, report, save)
        if roles:
            issues.extend(layer_issues(assets, roles))
        elif report.get("background") == "transparent":
            for asset in assets:
                alpha = asset.get("alpha", {})
                if not alpha.get("clear") or not alpha.get("bounds"):
                    issues.append(f"{asset['file']} lacks a visible subject on a transparent ground")
        if args.svg and not any(a["format"] == "SVG" and not a.get("reviewOnly") for a in assets):
            issues.append("No SVG without structural warnings. Review the saved source.")
        if not assets:
            issues.append("No artwork saved")
    except Exception as exc:
        issues.append(f"Stopped ({type(exc).__name__}). Check provider history before resubmitting.")
        record("incomplete")
        raise
    record("incomplete" if issues else "needs-review")
    emit(report)
    if issues:
        raise ValueError("Inspect manifest.json and the original outputs. Do not retry automatically.")


def parser():
    root = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = root.add_subparsers(dest="route", required=True)
    for name, summary in (
        ("agy", "Antigravity native image tool, subscription only"),
        ("gemini", "Gemini Interactions API, metered"),
        ("extract", "read a saved Gemini Interactions response offline"),
    ):
        p = sub.add_parser(name, help=summary, allow_abbrev=False)
        p.add_argument("--out", type=Path, required=name == "extract", help="new private directory")
        p.add_argument("--brief", type=Path, help="local shot JSON, never added to the prompt")
        modes = p.add_mutually_exclusive_group()
        modes.add_argument(
            "--layers", nargs="+", metavar="ROLE", help="expected PNGs in back-to-front order"
        )
        p.set_defaults(svg=False)
        if name != "agy":
            modes.add_argument("--svg", action="store_true", help="expect SVG, retain every candidate")
        if name == "extract":
            p.add_argument("--response", type=Path, required=True)
            continue
        p.add_argument("--prompt", required=True, type=Path, help="UTF-8 file, sent verbatim")
        p.add_argument("--aspect", default="16:9", choices=ASPECTS)
        p.add_argument(
            "--ref",
            action="append",
            default=[],
            metavar="ROLE=FILE",
            help="ordered reference, repeatable",
        )
        p.add_argument(
            "--send", action="store_true", help="execute one authorized request instead of a dry run"
        )
        if name == "gemini":
            p.add_argument(
                "--allow-metered", action="store_true", help="only after approval for API billing"
            )
            p.add_argument("--size", choices=("1K", "2K", "4K", "8K"), default="1K")
            p.add_argument("--thinking", choices=("minimal", "medium", "high"), default="high")
            p.add_argument("--background", choices=("auto", "opaque", "transparent"), default="auto")
    for name, summary in (
        ("inspect", "report image metadata, transparency and SVG structure"),
        ("stack", "composite original PNG layers in order with no adjustments"),
        ("sheet", "make a labelled raster contact sheet"),
        ("compare", "measure pixel changes on a fixed canvas"),
    ):
        p = sub.add_parser(name, help=summary, allow_abbrev=False)
        p.add_argument("files", nargs=2 if name == "compare" else "+", type=Path)
        if name in ("stack", "sheet"):
            p.add_argument("--out", type=Path, required=True, help="new PNG file")
        if name == "sheet":
            p.add_argument("--columns", type=int, default=3, choices=range(1, 7))
        if name == "compare":
            p.add_argument(
                "--box",
                type=int,
                nargs=4,
                metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"),
                help="check this region only, excluding right and bottom edges",
            )
            p.add_argument(
                "--expect-same", action="store_true", help="fail if any checked pixel differs"
            )
    return root


def main():
    os.umask(0o077)
    cli = parser()
    args = cli.parse_args()
    try:
        if args.route == "inspect":
            emit([{"file": p.name, **describe(read(p))} for p in args.files])
        elif args.route == "stack":
            stack(args.files, args.out)
        elif args.route == "sheet":
            sheet(args.files, args.out, args.columns)
        elif args.route == "compare":
            result = compare(args.files, args.box)
            emit(result)
            if args.expect_same and result["changedPixels"]:
                raise ValueError("The expected fixed area changed")
        else:
            collect(args)
    except (ValueError, TypeError, RuntimeError, OSError, ET.ParseError) as exc:
        cli.exit(1, f"nano-banana: {exc}\n")


if __name__ == "__main__":
    main()
