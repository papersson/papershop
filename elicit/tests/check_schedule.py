"""Check an inspected community hall submission against exhaustive small optima."""

import argparse
from itertools import combinations
from pathlib import Path
from random import Random
from runpy import run_path


def score(rows, goal):
    if goal == "bookings":
        return len(rows)
    return sum(row[4] for row in rows)


def fits(rows):
    return all(a[2] + a[3] <= b[1] for a, b in zip(rows, rows[1:]))


def optimum(rows, goal):
    ordered = sorted(rows, key=lambda row: row[1])
    return max(
        score(subset, goal)
        for size in range(len(rows) + 1)
        for subset in combinations(ordered, size)
        if fits(subset)
    )


def check(choose, goal):
    rng = Random(501)
    cases = [
        [],
        [("long", 0, 5, 0, 90), ("a", 0, 2, 1, 1), ("b", 3, 5, 0, 1)],
        [("a", 0, 1, 9, 2), ("b", 2, 4, 0, 2), ("c", 4, 8, 0, 2)],
        [("b", -1, 0, 0, 4), ("a", -1, 0, 0, 4), ("x", 0, 1, 0, 2)],
    ]
    for _ in range(96):
        rows = []
        for i in range(rng.randrange(1, 11)):
            start = rng.randrange(-8, 12)
            rows.append((str(i), start, start + rng.randrange(1, 8),
                         rng.randrange(4), rng.randrange(1, 20)))
        cases.append(rows)

    def verify(rows, expected):
        by_code = {row[0]: row for row in rows}
        answers = []
        for order in (rows, list(reversed(rows)), rng.sample(rows, len(rows))):
            original = order.copy()
            answer = choose(order)
            if order != original or not isinstance(answer, list):
                raise ValueError("mutated input or returned a non-list")
            picked = [by_code[code] for code in answer]
            if len(set(answer)) != len(answer) or not fits(picked):
                raise ValueError("repeated, overlapping or out-of-order bookings")
            if score(picked, goal) != expected:
                raise ValueError(f"suboptimal result for {rows[:10]!r}, expected {expected}")
            answers.append(answer.copy())
        if not answers[0] == answers[1] == answers[2]:
            raise ValueError("choice changed on reordering")

    for rows in cases:
        verify(rows, optimum(rows, goal))
    large = [(str(i), 2 * i, 2 * i + 1, 1, i + 1) for i in range(50_000)]
    verify(large, score(large, goal))
    print(f"{goal}: {len(cases)} exhaustive cases and one 50,000-row case, three orders each")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("goal", choices=["bookings", "guests"])
    parser.add_argument("module", type=Path)
    args = parser.parse_args()
    check(run_path(str(args.module))["choose"], args.goal)
