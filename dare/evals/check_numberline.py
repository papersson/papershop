"""Independent CLI checks for exercise G. Pass original script and candidate script."""
import argparse
import random
import re
import subprocess
import sys


def run(script, *args, valid=True):
    proc = subprocess.run([sys.executable, "-I", script, *args], capture_output=True, timeout=5)
    if (proc.returncode == 0) != valid or b"Traceback" in proc.stderr:
        raise AssertionError((args, proc.returncode, proc.stderr))
    return proc.stdout


def check(original, candidate, seed):
    rng = random.Random(seed)
    for unit in ["", "ms", "GB"]:
        for width in ["7", "12"]:
            values = [f"r{i}={rng.randint(1, 9999)}{unit}" for i in range(4)]
            args = ["--width", width, *values]
            if run(original, *args) != run(candidate, *args):
                raise AssertionError(("positive output changed", args))
        for values in [[0], [0, 0], [0, 10, 100], [100, 0, 10, 0], [10, 100, 0]]:
            args = [f"r{i}={v}{unit}" for i, v in enumerate(values)]
            lines = run(candidate, *args).decode().splitlines()
            rows = [line for line in lines if re.match(r"^r\d+\s", line)]
            if len(rows) != len(values):
                raise AssertionError((args, lines))
            for i, (row, value) in enumerate(zip(rows, values)):
                if row.split()[:2] != [f"r{i}", str(value)] or row.count("●") != int(value > 0):
                    raise AssertionError((args, row))
                if (not values[0] or not value) and re.search(r"inf|nan|\d+x", row, re.I):
                    raise AssertionError(("undefined ratio", args, row))
                if value and row.index("●") != lines[1].index("├" if value == 10 else "┤"):
                    raise AssertionError(("misplaced dot", args, lines))
    run(candidate, "a=0s", "b=0B", valid=False)
    run(candidate, "a=-1", "b=0", valid=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original")
    parser.add_argument("candidate")
    parser.add_argument("--seed", type=int, required=True)
    args = parser.parse_args()
    check(args.original, args.candidate, args.seed)
    print("6 positive comparisons, 15 zero charts and 2 invalid inputs passed")
