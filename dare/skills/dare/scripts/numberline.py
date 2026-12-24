#!/usr/bin/env python3
"""Draw values on a log-scale number line for the napkin. Standard library only.

    numberline.py "today=8.5s" "target=85ms" "floor=~60ms" [--width 10]

The first value is the reference. Only positive values get dots on the log scale.
Zero rows display their value alone. Ratios require a positive reference and value.
Units can be time (ns, us, µs, ms, s, min, h), bytes (B, KB, MB, GB, TB) or a plain count (k, M, G, T). A
leading ~ marks an estimate and is kept in the label. All values must share one kind of unit.
"""
import argparse
import math
import re
import sys

TIME = {"ns": 1e-9, "us": 1e-6, "µs": 1e-6, "ms": 1e-3, "s": 1.0, "min": 60.0, "h": 3600.0}
BYTES = {"B": 1.0, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}
COUNT = {"": 1.0, "k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}
KINDS = [("time", TIME), ("bytes", BYTES), ("count", COUNT)]


def parse(arg):
    if "=" not in arg:
        sys.exit(f"numberline: expected label=value, got {arg!r}")
    label, raw = arg.split("=", 1)
    m = re.fullmatch(r"\s*(~?)\s*([0-9]*\.?[0-9]+(?:e-?[0-9]+)?)\s*([A-Za-zµ]*)\s*", raw)
    if not m:
        sys.exit(f"numberline: cannot read the value {raw!r}")
    approx, number, unit = m.groups()
    for kind, table in KINDS:
        if unit in table:
            value = float(number) * table[unit]
            # A positive number that underflowed must not be reported as zero.
            if value == 0 and re.search("[1-9]", number.partition("e")[0]):
                sys.exit(f"numberline: {raw!r} is too small to represent")
            return label.strip(), value, kind, f"{approx}{number} {unit}".strip()
    sys.exit(f"numberline: unknown unit {unit!r} in {raw!r}")


def tick_label(exp, kind):
    v = 10.0 ** exp
    if kind == "time":
        for unit, scale in (("h", 3600.0), ("min", 60.0), ("s", 1.0), ("ms", 1e-3), ("µs", 1e-6), ("ns", 1e-9)):
            if v >= scale * 0.999 and (unit not in ("h", "min") or v >= scale * 0.999):
                n = v / scale
                if unit in ("h", "min") and abs(n - round(n)) > 1e-9:
                    continue
                return f"{n:g} {unit}"
        return f"{v:g} s"
    units = BYTES if kind == "bytes" else COUNT
    for unit, scale in sorted(units.items(), key=lambda kv: -kv[1]):
        if v >= scale * 0.999:
            return f"{v / scale:g} {unit}".strip()
    return f"{v:g}"


def ratio_text(ref_label, ref, value):
    r = ref / value
    big = r if r >= 1 else 1 / r
    n = f"{big:.0f}" if big >= 10 else f"{big:.1f}".rstrip("0").rstrip(".")
    if n == "1":
        return f"about the same as {ref_label}"
    return f"{n}x below {ref_label}" if r >= 1 else f"{n}x above {ref_label}"


def draw(items, width):
    kinds = {k for _, _, k, _ in items}
    if len(kinds) != 1:
        sys.exit("numberline: all values need the same kind of unit (time, bytes or count)")
    kind = kinds.pop()
    lab_w = max(len(l) for l, _, _, _ in items)
    val_w = max(len(t) for _, _, _, t in items)
    rows = [f"{label:<{lab_w}}  {text:>{val_w}}" for label, _, _, text in items]
    positive = [v for _, v, _, _ in items if v > 0]
    if not positive:
        return "\n".join(rows)

    lo = math.floor(math.log10(min(positive)) + 1e-9)
    hi = math.ceil(math.log10(max(positive)) - 1e-9)
    hi = max(hi, lo + 1)
    span = (hi - lo) * width
    margin = 3  # room for the first tick's label to center on the axis start
    pad = lab_w + val_w + 4 + margin

    def col(v):
        return round((math.log10(v) - lo) * width)

    ticks = [(e, tick_label(e, kind)) for e in range(lo, hi + 1)]
    head = [" "] * (span + 2 * margin + 12)
    for e, t in ticks:
        start = margin + (e - lo) * width - len(t) // 2
        for i, ch in enumerate(t):
            if start + i < len(head):
                head[start + i] = ch
    axis = ["─"] * (span + 1)
    for e, _ in ticks:
        axis[(e - lo) * width] = "┼"
    axis[0], axis[-1] = "├", "┤"
    lines = [" " * (pad - margin) + "".join(head).rstrip(), " " * pad + "".join(axis)]
    ref_label, ref = items[0][0], items[0][1]
    for i, (_, value, _, _) in enumerate(items):
        if value == 0:
            continue
        c = col(value)
        rows[i] += " " * (2 + margin + c) + "●"
        if i > 0 and ref > 0:
            rows[i] += " " * (span - c + 2) + ratio_text(ref_label, ref, value).rstrip()
    return "\n".join(lines + rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("values", nargs="+", help="label=value, the reference first")
    ap.add_argument("--width", type=int, default=10, help="characters per factor of ten")
    a = ap.parse_args()
    print(draw([parse(v) for v in a.values], max(4, a.width)))


if __name__ == "__main__":
    main()
