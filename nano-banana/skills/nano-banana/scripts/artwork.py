"""Inspect image bytes without opening an active document or sending data."""

import hashlib
import io
import re
import textwrap
import xml.etree.ElementTree as ET

from PIL import Image, ImageChops, ImageDraw, ImageFont

RASTER = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
SVG = "image/svg+xml"
MAX_BYTES = 64 * 1024 * 1024


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path, limit=MAX_BYTES):
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError(f"Expected a regular file of at most {limit} bytes: {path.name}")
    return path.read_bytes()


def local(name):
    return name.rsplit("}", 1)[-1]


def svg_info(data):
    """Report observable structure. This is deliberately not a sanitizer."""
    text = data.decode("utf-8-sig")
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.IGNORECASE):
        raise ValueError("SVG with a DTD or entity declaration needs manual review")
    root = ET.fromstring(text)
    if local(root.tag) != "svg":
        raise ValueError("Expected SVG markup")
    ids, targets, missing, warnings = set(), [], set(), set()
    links, images, scripts = [], 0, 0
    for node in root.iter():
        tag = local(node.tag)
        if node.get("id"):
            ident = node.get("id")
            if ident in ids:
                warnings.add("duplicate-id")
            ids.add(ident)
        if tag in ("image", "feImage"):
            images += 1
        if tag in ("script", "foreignObject", "iframe", "embed", "object", "audio", "video"):
            warnings.add("active-content")
            scripts += int(tag == "script")
        for key, raw in node.attrib.items():
            name, value = local(key).lower(), raw.strip()
            if name.startswith("on"):
                warnings.add("event-handler")
            if name in ("href", "src", "base"):
                if not value.startswith("#"):
                    warnings.add("nonlocal-resource")
                else:
                    targets.append(value[1:])
                    if tag == "a":
                        links.append(value)
    for match in re.finditer(r"\burl\(\s*([^)]*?)\s*\)", text, re.IGNORECASE):
        value = match[1].strip("'\"")
        if value.startswith("#"):
            targets.append(value[1:])
        else:
            warnings.add("nonlocal-resource")
    if re.search(r"@import|<\?xml-stylesheet|javascript\s*:|expression\s*\(", text, re.IGNORECASE):
        warnings.add("active-or-external-style")
    if images or re.search(r"data:image/", text, re.IGNORECASE):
        warnings.add("embedded-image")
    missing.update(set(targets) - ids)
    if missing:
        warnings.add("unresolved-reference")

    def extent(key):
        value = root.get(key, "")
        if re.fullmatch(r"\d+(?:\.\d+)?(?:px)?", value):
            return float(value.removesuffix("px"))
        return None

    return {
        "format": "SVG",
        "width": extent("width"),
        "height": extent("height"),
        "viewBox": root.get("viewBox"),
        "links": links,
        "images": images,
        "scripts": scripts,
        "unresolved": sorted(missing),
        "targetCSS": ":target" in text,
        "hoverCSS": ":hover" in text,
        "warnings": sorted(warnings),
        "interaction": "untested",
    }


def raster(data):
    im = Image.open(io.BytesIO(data), formats=list(RASTER))
    if im.width * im.height > 70_000_000 or getattr(im, "is_animated", False):
        raise ValueError("Expected a single frame of at most 70 megapixels")
    im.load()
    return im


def describe(data, mime=None):
    info = {"bytes": len(data), "sha256": digest(data)}
    if mime == SVG or (not mime and data.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"<")):
        return {**info, **svg_info(data)}
    im = raster(data)
    if mime and RASTER[im.format] != mime:
        raise ValueError("Declared type differs from image bytes")
    count = im.width * im.height
    info.update(format=im.format, width=im.width, height=im.height)
    if "A" in im.getbands() or "transparency" in im.info:
        a = im.convert("RGBA").getchannel("A")
        h = a.histogram()
        info["alpha"] = {
            "clear": h[0],
            "partial": count - h[0] - h[255],
            "opaque": h[255],
            "bounds": a.getbbox(),
        }
    return info


def layer_issues(assets, roles):
    issues = []
    if len(assets) != len(roles):
        issues.append(f"Expected {len(roles)} layers, received {len(assets)}")
    if any(a.get("format") != "PNG" for a in assets):
        issues.append("Expected original PNGs in back-to-front order")
    if len({(a.get("width"), a.get("height")) for a in assets}) > 1:
        issues.append("The layers have different canvas sizes")
    if len({a["sha256"] for a in assets}) != len(assets):
        issues.append("Duplicate layer bytes")
    for i, a in enumerate(assets):
        alpha = a.get("alpha", {})
        if i == 0:
            if alpha.get("clear") or alpha.get("partial"):
                issues.append("Base layer is not fully opaque")
        elif not alpha.get("clear") or not alpha.get("bounds"):
            issues.append(f"Layer {i + 1} needs both transparent and visible pixels")
    return issues


def save_new(image, path):
    with path.open("xb") as stream:
        image.save(stream, format="PNG")


def stack(paths, out):
    if len(paths) < 2:
        raise ValueError("A stack needs a base and at least one foreground")
    issues = layer_issues([describe(read(p)) for p in paths], paths)
    if issues:
        raise ValueError(". ".join(issues))
    base = raster(read(paths[0])).convert("RGBA")
    for path in paths[1:]:
        base.alpha_composite(raster(read(path)).convert("RGBA"))
    save_new(base, out)


def sheet(paths, out, columns):
    if len(paths) > 48:
        raise ValueError("Use up to 48 files per contact sheet")
    cell, height, pad = 440, 310, 12
    cols = min(columns, len(paths))
    page = Image.new("RGB", (cols * cell, ((len(paths) + cols - 1) // cols) * height), "#faf9f5")
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=17)
    for i, path in enumerate(paths):
        im = raster(read(path)).convert("RGBA")
        im.thumbnail((cell - 2 * pad, height - 60), Image.Resampling.LANCZOS)
        x, y = (i % cols) * cell, (i // cols) * height
        mark = Image.new("RGB", im.size, "#f5f5f5")
        grid = ImageDraw.Draw(mark)
        for top in range(0, im.height, 12):
            for left in range((top // 12 % 2) * 12, im.width, 24):
                grid.rectangle((left, top, left + 11, top + 11), fill="#d9dde1")
        mark.paste(im, mask=im.getchannel("A"))
        page.paste(mark, (x + (cell - im.width) // 2, y + pad + (height - 60 - im.height) // 2))
        label = f"{i + 1}   {path.name}"
        draw.text(
            (x + pad, y + height - 37), textwrap.shorten(label, width=40), font=font, fill="#223339"
        )
    save_new(page, out)


def compare(paths, box=None):
    """Measure changed pixels in two registered rasters, without inferring their meaning."""
    a, b = [raster(read(p)).convert("RGBA") for p in paths]
    if a.size != b.size:
        raise ValueError("Compare the same canvas size")
    if box:
        x, y, right, bottom = box
        if not (0 <= x < right <= a.width and 0 <= y < bottom <= a.height):
            raise ValueError("The region must be nonempty and inside both images")
        a, b = a.crop(box), b.crop(box)
    diff = ImageChops.difference(a, b)
    bands = diff.split()
    peak = bands[0]
    for channel in bands[1:]:
        peak = ImageChops.lighter(peak, channel)
    changed = peak.getbbox()
    if box and changed:
        changed = tuple(v + off for v, off in zip(changed, (x, y, x, y), strict=True))
    return {
        "region": box,
        "bounds": changed,
        "changedPixels": a.width * a.height - peak.histogram()[0],
        "maxChannelChange": peak.getextrema()[1],
    }
