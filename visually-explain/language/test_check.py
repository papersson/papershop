#!/usr/bin/env python3
"""Fast self-tests for visually-explain/language/check.py AST scans, mutations, and validators.

Runnable as:
    python3 visually-explain/language/test_check.py
"""
from __future__ import annotations

import ast
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import check  # noqa: E402


def _write(root: Path, rel: str, content: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


class TestConsumerScan(unittest.TestCase):
    def test_known_counts_and_allowlist(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ve-lang-tcons-") as td_s:
            ve = Path(td_s) / "visually-explain"
            film = ve / "film"
            _write(
                film,
                "direction.py",
                """
from __future__ import annotations
from dataclasses import dataclass

@dataclass(frozen=True)
class Pose:
    actor: str

@dataclass(frozen=True)
class Point:
    actor: str

@dataclass(frozen=True)
class Quiet:
    fig: str

type Direction = Pose | Point | Quiet
""".lstrip(),
            )
            # Reader hits are counted separately and never fail the target
            _write(
                film,
                "story.py",
                """
def parse(c: object) -> bool:
    v = getattr(c, "verb", "")
    _ = c.verb
    _ = c.who
    _ = v == "pose"
    _ = "a:b".split(":")
    return bool(v)
""".lstrip(),
            )
            # Consumer with exact known hits across (a)-(e)
            _write(
                film,
                "consumer.py",
                """
from typing import assert_never
from .direction import Direction, Pose as P, Point, Quiet
from . import direction as dmod

def bad_hits(c: object, s: str, d: Direction) -> int:
    _a1 = c.verb
    _b1 = c.who
    _b2 = c.what
    _c1 = (s == "pose")
    _c2 = (s in ("quiet", "look"))
    _c3 = s.startswith("f.")
    _c4 = (s == "link")  # allowlisted
    _d1 = s.split(":")
    _d2 = (":" in s)
    _d3 = s.partition(",")  # allowlisted
    _e1 = isinstance(d, P)
    _e2 = isinstance(d, (Point, dmod.Quiet))
    _e3 = isinstance(d, P | Point)
    match s:
        case "f.tint":
            return 1
        case _:
            pass
    return 0

def good_match(d: Direction) -> int:
    match d:
        case P():
            return 1
        case Point():
            return 2
        case dmod.Quiet():
            return 3
        case _ as never:
            assert_never(never)

def bare_wildcard_match(d: Direction) -> int:
    match d:
        case P():
            return 1
        case _:
            return 2

def missing_last_arm_match(d: Direction) -> int:
    match d:
        case P():
            return 1
        case Point():
            return 2
    return 0

def capture_wildcard_match(d: Direction) -> int:
    match d:
        case P():
            return 1
        case other:
            return 9
""".lstrip(),
            )
            allow = {
                ("film/consumer.py", '_c4 = (s == "link")  # allowlisted'),
                ("film/consumer.py", '_d3 = s.partition(",")  # allowlisted'),
                # Putting an (a) line on allowlist must NOT excuse (a)
                ("film/consumer.py", "_a1 = c.verb"),
            }
            res = check.scan_consumers(film, allow)
            self.assertTrue(res.has_direction_module)
            self.assertEqual(res.direction_union_classes, {"Pose", "Point", "Quiet"})
            # Reader counts (story.py)
            self.assertEqual(len(res.reader_hits["a"]), 1)
            self.assertEqual(len(res.reader_hits["b"]), 1)
            self.assertEqual(len(res.reader_hits["c"]), 1)
            self.assertEqual(len(res.reader_hits["d"]), 1)
            # Outside counts (after allowlist)
            self.assertEqual(len(res.outside_hits["a"]), 1)  # _a1 not excused by allowlist
            self.assertEqual(len(res.outside_hits["b"]), 2)  # _b1, _b2
            self.assertEqual(len(res.outside_hits["c"]), 4)  # _c1, _c2, _c3, case "f.tint" (_c4 allowlisted)
            self.assertEqual(len(res.outside_hits["d"]), 2)  # _d1, _d2 (_d3 allowlisted)
            # (e): 3 isinstance + 3 bad matches (bare_wildcard, missing_last_arm, capture_wildcard) = 6; good_match = 0
            self.assertEqual(len(res.outside_hits["e"]), 6)
            self.assertEqual(len(res.allowlisted_hits["c"]), 1)
            self.assertEqual(len(res.allowlisted_hits["d"]), 1)
            # 4 match sites naming Direction union classes
            self.assertEqual(len(res.match_sites), 4)

    def test_clean_match_passes_with_zero_hits(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ve-lang-tclean-") as td_s:
            film = Path(td_s) / "visually-explain" / "film"
            _write(
                film,
                "direction.py",
                """
from dataclasses import dataclass

@dataclass(frozen=True)
class Hold:
    word: int | None = None

@dataclass(frozen=True)
class Exit:
    actor: str = ""

StageDir = Hold | Exit
Direction = StageDir
""".lstrip(),
            )
            _write(
                film,
                "use.py",
                """
from typing import assert_never
from .direction import Direction, Exit, Hold

def handle(d: Direction) -> int:
    match d:
        case Hold():
            return 0
        case Exit():
            return 1
        case _ as never:
            assert_never(never)
""".lstrip(),
            )
            res = check.scan_consumers(film, set())
            for cat in ("a", "b", "c", "d", "e"):
                self.assertEqual(res.outside_hits[cat], [], f"unexpected hit in {cat}")
            self.assertEqual(len(res.match_sites), 1)
            self.assertEqual(res.direction_union_classes, {"Hold", "Exit"})


class TestRefusalScan(unittest.TestCase):
    def test_refusal_without_id_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ve-lang-tref0-") as td_s:
            film = Path(td_s) / "visually-explain" / "film"
            _write(
                film,
                "story.py",
                """
class Refusal(ValueError):
    def __init__(self, line: int, reason: str) -> None:
        super().__init__(reason)
        self.line, self.reason = line, reason

def parse() -> None:
    raise Refusal(1, "bad")
""".lstrip(),
            )
            res = check.scan_refusals(film)
            self.assertFalse(res.init_has_id)
            self.assertIsNone(res.table_ids)
            self.assertEqual(len(res.sites), 1)
            self.assertEqual(res.sites[0].id_kind, "missing")

    def test_refusal_with_default_id_detected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ve-lang-trefdef-") as td_s:
            film = Path(td_s) / "visually-explain" / "film"
            _write(
                film,
                "story.py",
                """
REFUSAL_IDS = ("bad_line",)

class Refusal(ValueError):
    def __init__(self, line: int, reason: str, id: str = "bad_line") -> None:
        self.line, self.reason, self.id = line, reason, id

def parse() -> None:
    raise Refusal(1, "bad", "bad_line")
""".lstrip(),
            )
            res = check.scan_refusals(film)
            self.assertTrue(res.init_has_id)
            self.assertTrue(res.init_id_has_default)

    def test_refusal_valid_with_literal_and_passthrough(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ve-lang-trefok-") as td_s:
            film = Path(td_s) / "visually-explain" / "film"
            _write(
                film,
                "story.py",
                """
from typing import Literal

type REFUSAL_IDS = Literal["bad_tag", "missing_part"]

class Refusal(ValueError):
    def __init__(self, line: int, reason: str, id: str) -> None:
        super().__init__(f"line {line}: {reason}")
        self.line, self.reason, self.id = line, reason, id

def parse(x: int) -> None:
    if x == 0:
        raise Refusal(1, "bad tag", "bad_tag")
    try:
        raise Refusal(2, "missing", id="missing_part")
    except Refusal as r:
        raise Refusal(3, r.reason, r.id)
""".lstrip(),
            )
            res = check.scan_refusals(film)
            self.assertTrue(res.init_has_id)
            self.assertFalse(res.init_id_has_default)
            self.assertEqual(res.table_ids, {"bad_tag", "missing_part"})
            self.assertEqual(res.unknown_literal_ids, set())
            self.assertEqual(res.unused_table_ids, set())
            self.assertEqual(res.subclasses, [])
            self.assertEqual(res.non_literal_functions, [])
            self.assertEqual([s.id_kind for s in res.sites], ["literal", "literal", "passthrough"])

    def test_refusal_factory_and_subclass_and_unused(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ve-lang-trefbad-") as td_s:
            film = Path(td_s) / "visually-explain" / "film"
            _write(
                film,
                "story.py",
                """
REFUSAL_IDS = frozenset({"bad_tag", "unused_id"})

class Refusal(ValueError):
    def __init__(self, line: int, reason: str, id: str) -> None:
        self.line, self.reason, self.id = line, reason, id
""".lstrip(),
            )
            _write(
                film,
                "other.py",
                """
from .story import Refusal as R

class SubRefusal(R):
    pass

def factory(rid: str) -> R:
    return R(1, "x", rid)

def bad_lit() -> None:
    raise R(1, "x", "BadCase")
    raise R(2, "x", "not_in_table")
""".lstrip(),
            )
            res = check.scan_refusals(film)
            self.assertEqual(len(res.subclasses), 1)
            self.assertEqual(len(res.non_literal_functions), 1)
            self.assertIn("factory", res.non_literal_functions[0])
            self.assertEqual(res.unused_table_ids, {"bad_tag", "unused_id"})
            self.assertEqual(res.unknown_literal_ids, {"not_in_table"})
            kinds = {s.id_kind for s in res.sites}
            self.assertIn("non_literal", kinds)
            self.assertIn("invalid_literal", kinds)


class TestRecordAndMask(unittest.TestCase):
    def test_mask_stderr_handles_times_and_order(self) -> None:
        s1 = (
            '{"what": "plan", "attempt": 1, "started": 0.0, "first_text": 0.084, "first_line": 0.085, "done": 0.11, "tokens": 1358, "won": true}\n'
            '{"what": "ch2", "attempt": 1, "started": 0.01, "first_text": 0.02, "first_line": 0.02, "done": 0.05, "tokens": 408, "refused": "line 3: bad"}\n'
            '{"what": "ch1", "attempt": 1, "started": 0.0, "first_text": 0.01, "first_line": 0.01, "done": 0.04, "tokens": 320, "won": true}\n'
            "the film waited longest on ch5 speak: 101.9 s of 108.7 s (path: film < ch5)\n"
        )
        s2 = (
            '{"what": "plan", "attempt": 1, "started": 0.0, "first_text": 0.033, "first_line": 0.034, "done": 0.05, "tokens": 1358, "won": true}\n'
            '{"what": "ch1", "attempt": 1, "started": 0.0, "first_text": 0.013, "first_line": 0.014, "done": 0.02, "tokens": 320, "won": true}\n'
            '{"what": "ch2", "attempt": 1, "started": 0.0, "first_text": 0.002, "first_line": 0.003, "done": 0.004, "tokens": 408, "refused": "line 3: bad"}\n'
            "the film waited longest on ch5 speak: 53.6 s of 59.9 s (path: film < ch5)\n"
        )
        self.assertEqual(check.mask_stderr(s1), check.mask_stderr(s2))
        s3 = s2.replace("line 3: bad", "line 3: changed")
        self.assertNotEqual(check.mask_stderr(s1), check.mask_stderr(s3))

    def test_validate_record_lines(self) -> None:
        good = [
            json.dumps({
                "for": "chapter",
                "chapter": 2,
                "drawing": None,
                "attempt": 1,
                "repair": False,
                "accepted": False,
                "refusals": [{"id": "bad_pose", "line": 3, "reason": "no such pose"}],
                "text": "B x\nS y\n> a.b\n",
                "tokens": {"output_tokens": 10},
                "seconds": 0.12,
            }),
            json.dumps({
                "for": "chapter",
                "chapter": 2,
                "drawing": None,
                "attempt": 1,
                "repair": True,
                "accepted": True,
                "refusals": [],
                "text": "B x\nS y\n> a.ok\n",
                "tokens": None,
                "seconds": 0.15,
            }),
        ]
        recs, errs = check.validate_record_lines(good, {"bad_pose"})
        self.assertEqual(errs, [])
        self.assertEqual(len(recs), 2)

        bad = [
            json.dumps({
                "for": "chapter",
                "chapter": True,  # bool is not int
                "drawing": None,
                "attempt": 0,  # < 1
                "repair": False,
                "accepted": False,
                "refusals": [],  # empty on refused
                "text": "x",
                "tokens": None,
                "seconds": -1,
            })
        ]
        _, bad_errs = check.validate_record_lines(bad, {"bad_pose"})
        self.assertGreaterEqual(len(bad_errs), 4)


class TestMutations(unittest.TestCase):
    def test_seventeenth_kind_and_arm_mutations(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ve-lang-tmut-") as td_s:
            dpy = Path(td_s) / "direction.py"
            dpy.write_text(
                "from __future__ import annotations\n"
                "from dataclasses import dataclass\n\n"
                "@dataclass(frozen=True)\nclass A:\n    x: int\n\n"
                "@dataclass(frozen=True)\nclass B:\n    y: int\n\n"
                "type Direction = A | B\n",
                encoding="utf-8",
            )
            ok, msg = check.mutate_seventeenth_kind(dpy)
            self.assertTrue(ok, msg)
            all_c, union_c = check.extract_direction_classes(dpy)
            self.assertIn("_VerifierSeventeenthKind", all_c)
            self.assertIn("_VerifierSeventeenthKind", union_c)

            mpy = Path(td_s) / "use.py"
            mpy.write_text(
                "def f(d):\n"
                "    match d:\n"
                "        case A():\n"
                "            return 1\n"
                "        case B():\n"
                "            return 2\n"
                "        case _ as never:\n"
                "            assert_never(never)\n",
                encoding="utf-8",
            )
            ms = check.MatchSite(path="film/use.py", start_line=2, end_line=8)
            ok2, _, _, msg2 = check.mutate_delete_match_arm(mpy, ms, random.Random(1))
            self.assertTrue(ok2, msg2)
            tree = ast.parse(mpy.read_text(encoding="utf-8"))
            match_node = tree.body[0].body[0]
            self.assertIsInstance(match_node, ast.Match)
            assert isinstance(match_node, ast.Match)
            self.assertEqual(len(match_node.cases), 2)

            ok3, _, _, msg3 = check.mutate_bare_case(mpy, check.MatchSite("film/use.py", 2, 6))
            self.assertTrue(ok3, msg3)
            tree2 = ast.parse(mpy.read_text(encoding="utf-8"))
            match_node2 = tree2.body[0].body[0]
            assert isinstance(match_node2, ast.Match)
            self.assertFalse(check._is_valid_assert_never_case(match_node2.cases[-1]))


class TestVerifierOwnHygiene(unittest.TestCase):
    def test_no_any_and_fully_annotated(self) -> None:
        for fname in ("check.py", "fake_writer.py", "test_check.py"):
            p = HERE / fname
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.Name):
                    self.assertNotEqual(node.id, "Any", f"{fname}:{node.lineno} references Any")
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.assertIsNotNone(node.returns, f"{fname}:{node.lineno} {node.name} missing return annotation")
                    for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
                        if arg.arg not in ("self", "cls"):
                            self.assertIsNotNone(
                                arg.annotation,
                                f"{fname}:{node.lineno} {node.name}({arg.arg}) missing annotation",
                            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
