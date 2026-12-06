"""Static gate for visually-explain/film/.

Enforces:
1. Gated in full (`film/direction.py` and every `.py` under `film/` that imports it):
   - zero diagnostics from `ty check --error all`
   - zero diagnostics from `ruff check --select ANN,PGH003`
   - house rules by AST and `tokenize`:
     a. every `match` with a class pattern naming a `film/direction.py` class ends with
        `case _ as never:` whose only statement is `assert_never(never)`
     b. no bare `case _:` in such a match
     c. no `Any` (import or annotation), no `# type: ignore`, `# ty: ignore`, or `# noqa`
     d. no `isinstance(x, C)` on a `film/direction.py` class (anywhere under `film/` except
        `film/story.py` and `FIGURE_READER_FUNCTIONS` in `film/figure.py`)
     e. outside the reader: no `.verb` attribute access (unless the receiver is explicitly
        annotated as a non-direction type), no splitting `.who`/`.what`, and no comparison
        with a verb string on a direction
2. Ratchet for every other `.py` under `film/`:
   - `ty check --error all` plus `ruff check --select ANN,PGH003` diagnostic count per file
     must not exceed `gate/ratchet.json`. Pass `--lower` to lower recorded ceilings.
"""
from __future__ import annotations

import argparse
import ast
from collections import defaultdict
from dataclasses import dataclass
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tokenize
from typing import override

REPO_ROOT: Path = Path(__file__).resolve().parents[2]
VE_DIR: Path = REPO_ROOT / "visually-explain"
FILM_DIR: Path = VE_DIR / "film"
RATCHET_PATH: Path = Path(__file__).resolve().parent / "ratchet.json"

# Reader boundary where text is parsed into directions (`isinstance` and verb/name parsing live here).
# FIGURE_READER_FUNCTIONS matches the reader split in ~/drafts/studio-rewrite/dsl/build/reports/gemini-3.md.
READER_MODULES: frozenset[str] = frozenset({"film/story.py"})
FIGURE_MODULE: str = "film/figure.py"
FIGURE_READER_FUNCTIONS: frozenset[str] = frozenset({
    # Direction text readers
    "change",
    "asked",
    # SVG text readers and fragment splicers
    "parse",
    "_tree",
    "_float",
    "_num",
    "_transform",
    "_rings",
    "_points",
    "length",
    "_attrs",
    "_node",
    "_fail",
    "refuse",
    "additions",
    "end_of",
    "grown",
    "stubbed",
})

SPLIT_METHODS: frozenset[str] = frozenset({"split", "partition", "rpartition"})
NAME_SEPARATORS: frozenset[str] = frozenset({":", ".", ">", ",", "-"})
DIRECTION_VERBS: frozenset[str] = frozenset({
    "pose", "point", "light", "move", "link", "exit", "type", "mark", "hold",
    "show", "hide", "quiet", "dim", "look", "draw", "tint", "write",
    "f.show", "f.hide", "f.quiet", "f.dim", "f.look", "f.light", "f.draw", "f.move", "f.tint", "f.write",
})
FIGURE_PREFIX_VERBS: frozenset[str] = frozenset(v for v in DIRECTION_VERBS if v.startswith("f."))

IGNORE_COMMENT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"#\s*type:\s*ignore\b", re.IGNORECASE), "# type: ignore"),
    (re.compile(r"#\s*ty:\s*ignore\b", re.IGNORECASE), "# ty: ignore"),
    (re.compile(r"#\s*(?:ruff:\s*)?noqa\b", re.IGNORECASE), "# noqa"),
)
ANY_WORD_RE: re.Pattern[str] = re.compile(r"\bAny\b")


@dataclass(frozen=True)
class Diagnostic:
    path: str
    line: int
    source: str
    message: str

    def format(self) -> str:
        return f"{self.path}:{self.line}: {self.message}"


@dataclass(frozen=True)
class DirectionImports:
    imports_direction: bool
    module_aliases: frozenset[str]
    dotted_modules: frozenset[str]
    class_aliases: dict[str, str]
    symbol_aliases: dict[str, str]


@dataclass(frozen=True)
class GateResult:
    direction_exists: bool
    gated_files: tuple[str, ...]
    ratcheted_files: tuple[str, ...]
    failures: tuple[Diagnostic, ...]
    notes: tuple[str, ...]
    counts: dict[str, int]
    lowered: dict[str, tuple[int, int]]


def find_uv(repo_root: Path = REPO_ROOT) -> str:
    local_uv = repo_root / ".cache" / "tools" / "bin" / "uv"
    if local_uv.is_file():
        return str(local_uv)
    found = shutil.which("uv")
    if found is not None:
        return found
    raise FileNotFoundError("uv not found in .cache/tools/bin or PATH; run script/bootstrap")


def parse_direction_symbols(source: str) -> tuple[frozenset[str], frozenset[str]]:
    """Return (class_names, all_type_names) defined at top level in film/direction.py."""
    tree = ast.parse(source)
    classes: set[str] = set()
    all_types: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            classes.add(node.name)
            all_types.add(node.name)
        elif isinstance(node, ast.TypeAlias):
            all_types.add(node.name.id)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id[:1].isupper():
                    all_types.add(target.id)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id[:1].isupper():
                all_types.add(node.target.id)
    return frozenset(classes), frozenset(all_types)


def _package_parts(film_rel: str) -> list[str]:
    parts = list(Path(film_rel).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        return parts[:-1]
    return parts[:-1]


def inspect_direction_imports(
    tree: ast.Module,
    film_rel: str,
    direction_classes: frozenset[str],
    direction_all_types: frozenset[str],
) -> DirectionImports:
    """Detect whether a module imports film/direction.py and collect its local bindings."""
    if film_rel == "film/direction.py":
        return DirectionImports(
            imports_direction=True,
            module_aliases=frozenset(),
            dotted_modules=frozenset(),
            class_aliases={c: c for c in direction_classes},
            symbol_aliases={t: t for t in direction_all_types},
        )

    pkg_parts = _package_parts(film_rel)
    imports_direction = False
    module_aliases: set[str] = set()
    dotted_modules: set[str] = set()
    class_aliases: dict[str, str] = {}
    symbol_aliases: dict[str, str] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "film.direction" or alias.name.startswith("film.direction."):
                    imports_direction = True
                    if alias.asname is not None:
                        module_aliases.add(alias.asname)
                    else:
                        dotted_modules.add("film.direction")
        elif isinstance(node, ast.ImportFrom):
            mod_parts = node.module.split(".") if node.module is not None else []
            if node.level == 0:
                base_parts = mod_parts
            else:
                up = node.level - 1
                if up > len(pkg_parts):
                    continue
                base_parts = pkg_parts[: len(pkg_parts) - up] + mod_parts

            if base_parts == ["film"]:
                for alias in node.names:
                    if alias.name == "direction":
                        imports_direction = True
                        module_aliases.add(alias.asname or "direction")
            elif base_parts == ["film", "direction"]:
                imports_direction = True
                for alias in node.names:
                    if alias.name == "*":
                        for cls_name in direction_classes:
                            class_aliases[cls_name] = cls_name
                        for type_name in direction_all_types:
                            symbol_aliases[type_name] = type_name
                    else:
                        local = alias.asname or alias.name
                        if alias.name in direction_classes:
                            class_aliases[local] = alias.name
                        symbol_aliases[local] = alias.name

    return DirectionImports(
        imports_direction=imports_direction,
        module_aliases=frozenset(module_aliases),
        dotted_modules=frozenset(dotted_modules),
        class_aliases=class_aliases,
        symbol_aliases=symbol_aliases,
    )


def _dotted_name(expr: ast.expr) -> str | None:
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        prefix = _dotted_name(expr.value)
        if prefix is not None:
            return f"{prefix}.{expr.attr}"
    return None


def _is_direction_module_expr(expr: ast.expr, imports: DirectionImports) -> bool:
    dotted = _dotted_name(expr)
    if dotted is None:
        return False
    return dotted in imports.module_aliases or dotted in imports.dotted_modules


def _resolve_direction_class(
    expr: ast.expr,
    direction_classes: frozenset[str],
    imports: DirectionImports,
    allow_story_attr: bool = False,
) -> str | None:
    if isinstance(expr, ast.Name):
        if expr.id in imports.class_aliases:
            return imports.class_aliases[expr.id]
        return None
    if isinstance(expr, ast.Attribute) and expr.attr in direction_classes:
        if _is_direction_module_expr(expr.value, imports):
            return expr.attr
        if allow_story_attr and isinstance(expr.value, ast.Name) and expr.value.id in ("direction", "story"):
            return expr.attr
    return None


def _pattern_has_direction_class(
    pattern: ast.pattern,
    direction_classes: frozenset[str],
    imports: DirectionImports,
) -> bool:
    for node in ast.walk(pattern):
        if isinstance(node, ast.MatchClass):
            if _resolve_direction_class(node.cls, direction_classes, imports) is not None:
                return True
    return False


def _is_bare_wildcard(pattern: ast.pattern) -> bool:
    if isinstance(pattern, ast.MatchAs):
        return pattern.pattern is None and pattern.name is None
    if isinstance(pattern, ast.MatchOr):
        return any(_is_bare_wildcard(alt) for alt in pattern.patterns)
    return False


def _is_assert_never_arm(case: ast.match_case) -> bool:
    if case.guard is not None:
        return False
    pat = case.pattern
    if not (
        isinstance(pat, ast.MatchAs)
        and pat.name == "never"
        and isinstance(pat.pattern, ast.MatchAs)
        and pat.pattern.pattern is None
        and pat.pattern.name is None
    ):
        return False
    if len(case.body) != 1:
        return False
    stmt = case.body[0]
    if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
        return False
    call = stmt.value
    func = call.func
    is_assert_never = (isinstance(func, ast.Name) and func.id == "assert_never") or (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "typing"
        and func.attr == "assert_never"
    )
    if not is_assert_never:
        return False
    return (
        len(call.args) == 1
        and not call.keywords
        and isinstance(call.args[0], ast.Name)
        and call.args[0].id == "never"
    )


def _check_comments(source: str, repo_rel: str) -> list[Diagnostic]:
    out: list[Diagnostic] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for tok in tokens:
            if tok.type != tokenize.COMMENT:
                continue
            for pattern, label in IGNORE_COMMENT_PATTERNS:
                if pattern.search(tok.string) is not None:
                    out.append(
                        Diagnostic(
                            path=repo_rel,
                            line=tok.start[0],
                            source="gate",
                            message=f"forbidden suppression comment `{label}` in gated module",
                        )
                    )
    except tokenize.TokenError as exc:
        line = exc.args[1][0] if len(exc.args) > 1 and isinstance(exc.args[1], tuple) else 1
        out.append(Diagnostic(path=repo_rel, line=line, source="gate", message=f"tokenize error: {exc.args[0]}"))
    return out


def _check_any_usage(tree: ast.Module, repo_rel: str) -> list[Diagnostic]:
    out: list[Diagnostic] = []
    seen_lines: set[tuple[int, str]] = set()

    def report(line: int, msg: str) -> None:
        key = (line, msg)
        if key not in seen_lines:
            seen_lines.add(key)
            out.append(Diagnostic(path=repo_rel, line=line, source="gate", message=msg))

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "Any" or alias.asname == "Any":
                    report(node.lineno, "importing `Any` is forbidden in a gated module")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname == "Any":
                    report(node.lineno, "importing `Any` is forbidden in a gated module")
        elif isinstance(node, ast.Name) and node.id == "Any":
            report(node.lineno, "`Any` is forbidden in a gated module")
        elif isinstance(node, ast.Attribute) and node.attr == "Any":
            report(node.lineno, "`Any` is forbidden in a gated module")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            anns: list[ast.expr | None] = [node.returns]
            all_args = [
                *node.args.posonlyargs,
                *node.args.args,
                *node.args.kwonlyargs,
            ]
            if node.args.vararg is not None:
                all_args.append(node.args.vararg)
            if node.args.kwarg is not None:
                all_args.append(node.args.kwarg)
            anns.extend(a.annotation for a in all_args)
            for ann in anns:
                if ann is not None:
                    for sub in ast.walk(ann):
                        if (
                            isinstance(sub, ast.Constant)
                            and isinstance(sub.value, str)
                            and ANY_WORD_RE.search(sub.value) is not None
                        ):
                            report(sub.lineno, "`Any` in string annotation is forbidden in a gated module")
        elif isinstance(node, ast.AnnAssign):
            for sub in ast.walk(node.annotation):
                if (
                    isinstance(sub, ast.Constant)
                    and isinstance(sub.value, str)
                    and ANY_WORD_RE.search(sub.value) is not None
                ):
                    report(sub.lineno, "`Any` in string annotation is forbidden in a gated module")
    return out


def _annotation_mentions_direction(
    ann: ast.expr,
    direction_all_types: frozenset[str],
    imports: DirectionImports,
) -> bool:
    for node in ast.walk(ann):
        if isinstance(node, ast.Name):
            if (
                node.id in imports.symbol_aliases
                or node.id in imports.class_aliases
                or node.id in imports.module_aliases
                or node.id in direction_all_types
                or node.id == "Change"
                or "Direction" in node.id
            ):
                return True
        elif isinstance(node, ast.Attribute):
            if _is_direction_module_expr(node.value, imports) or node.attr in direction_all_types:
                return True
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            for name in (*direction_all_types, *imports.symbol_aliases, "Change", "Direction"):
                if re.search(rf"\b{re.escape(name)}\b", node.value) is not None:
                    return True
    return False


def _annotation_is_known_non_direction(
    ann: ast.expr,
    direction_all_types: frozenset[str],
    imports: DirectionImports,
) -> bool:
    if _annotation_mentions_direction(ann, direction_all_types, imports):
        return False
    for node in ast.walk(ann):
        if isinstance(node, ast.Name) and node.id in ("Any", "object"):
            return False
    return True


def _extract_direction_class_from_type_arg(
    expr: ast.expr,
    direction_classes: frozenset[str],
    imports: DirectionImports,
    class_consts: dict[str, str],
) -> str | None:
    found = _resolve_direction_class(expr, direction_classes, imports, allow_story_attr=True)
    if found is not None:
        return found
    if isinstance(expr, ast.Name) and expr.id in class_consts:
        return class_consts[expr.id]
    if isinstance(expr, ast.Tuple):
        for elt in expr.elts:
            hit = _extract_direction_class_from_type_arg(elt, direction_classes, imports, class_consts)
            if hit is not None:
                return hit
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.BitOr):
        left = _extract_direction_class_from_type_arg(expr.left, direction_classes, imports, class_consts)
        if left is not None:
            return left
        return _extract_direction_class_from_type_arg(expr.right, direction_classes, imports, class_consts)
    return None


def _string_literal(expr: ast.expr) -> str | None:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    return None


def _verb_literals_in_collection(expr: ast.expr) -> list[str]:
    if isinstance(expr, (ast.Tuple, ast.List, ast.Set)):
        out: list[str] = []
        for elt in expr.elts:
            val = _string_literal(elt)
            if val is not None and val in DIRECTION_VERBS:
                out.append(val)
        return out
    return []


def _expr_touches_direction(
    expr: ast.expr,
    scope_annotations: dict[str, ast.expr],
    direction_all_types: frozenset[str],
    imports: DirectionImports,
) -> bool:
    if isinstance(expr, ast.Name):
        if expr.id == "verb":
            return True
        ann = scope_annotations.get(expr.id)
        return ann is not None and _annotation_mentions_direction(ann, direction_all_types, imports)
    if isinstance(expr, ast.Attribute):
        if expr.attr == "verb":
            return True
        return _expr_touches_direction(expr.value, scope_annotations, direction_all_types, imports)
    if isinstance(expr, ast.Call):
        for arg in expr.args:
            if _expr_touches_direction(arg, scope_annotations, direction_all_types, imports):
                return True
        for kw in expr.keywords:
            if _expr_touches_direction(kw.value, scope_annotations, direction_all_types, imports):
                return True
    return False


def _collect_function_annotations(func: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, ast.expr]:
    anns: dict[str, ast.expr] = {}
    all_args = [
        *func.args.posonlyargs,
        *func.args.args,
        *func.args.kwonlyargs,
    ]
    if func.args.vararg is not None:
        all_args.append(func.args.vararg)
    if func.args.kwarg is not None:
        all_args.append(func.args.kwarg)
    for arg in all_args:
        if arg.annotation is not None:
            anns[arg.arg] = arg.annotation
    for stmt in func.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            anns[stmt.target.id] = stmt.annotation
    return anns


class _HouseRuleVisitor(ast.NodeVisitor):
    def __init__(
        self,
        repo_rel: str,
        film_rel: str,
        is_gated: bool,
        direction_classes: frozenset[str],
        direction_all_types: frozenset[str],
        imports: DirectionImports,
    ) -> None:
        self.repo_rel = repo_rel
        self.film_rel = film_rel
        self.is_gated = is_gated
        self.direction_classes = direction_classes
        self.direction_all_types = direction_all_types
        self.imports = imports
        self.diagnostics: list[Diagnostic] = []
        self._top_func: str | None = None
        self._func_depth: int = 0
        self._scope_annotations: list[dict[str, ast.expr]] = [{}]
        self._class_consts: list[dict[str, str]] = [{}]

    def _in_reader(self) -> bool:
        if self.film_rel in READER_MODULES:
            return True
        return self.film_rel == FIGURE_MODULE and self._top_func in FIGURE_READER_FUNCTIONS

    def _merged_annotations(self) -> dict[str, ast.expr]:
        merged: dict[str, ast.expr] = {}
        for scope in self._scope_annotations:
            merged.update(scope)
        return merged

    def _merged_class_consts(self) -> dict[str, str]:
        merged: dict[str, str] = {}
        for scope in self._class_consts:
            merged.update(scope)
        return merged

    def _record(self, line: int, message: str) -> None:
        self.diagnostics.append(Diagnostic(path=self.repo_rel, line=line, source="gate", message=message))

    @override
    def visit_Module(self, node: ast.Module) -> None:
        for stmt in node.body:
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                self._scope_annotations[0][stmt.target.id] = stmt.annotation
        self.generic_visit(node)

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        prev_top = self._top_func
        if self._func_depth == 0:
            self._top_func = node.name
        self._func_depth += 1
        self._scope_annotations.append(_collect_function_annotations(node))
        self._class_consts.append({})
        self.generic_visit(node)
        self._class_consts.pop()
        self._scope_annotations.pop()
        self._func_depth -= 1
        self._top_func = prev_top

    @override
    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_func(node)

    @override
    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_func(node)

    @override
    def visit_Assign(self, node: ast.Assign) -> None:
        hit = _extract_direction_class_from_type_arg(
            node.value, self.direction_classes, self.imports, self._merged_class_consts()
        )
        if hit is not None:
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self._class_consts[-1][target.id] = hit
        self.generic_visit(node)

    @override
    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if isinstance(node.target, ast.Name):
            self._scope_annotations[-1][node.target.id] = node.annotation
            if node.value is not None:
                hit = _extract_direction_class_from_type_arg(
                    node.value, self.direction_classes, self.imports, self._merged_class_consts()
                )
                if hit is not None:
                    self._class_consts[-1][node.target.id] = hit
        self.generic_visit(node)

    @override
    def visit_Match(self, node: ast.Match) -> None:
        if self.is_gated:
            has_dir_pattern = any(
                _pattern_has_direction_class(case.pattern, self.direction_classes, self.imports)
                for case in node.cases
            )
            if has_dir_pattern:
                for case in node.cases:
                    if _is_bare_wildcard(case.pattern):
                        self._record(
                            case.pattern.lineno,
                            "bare `case _:` is forbidden in a direction match; end with `case _ as never: assert_never(never)`",
                        )
                if not node.cases or not _is_assert_never_arm(node.cases[-1]):
                    self._record(
                        node.lineno,
                        "match on a direction type must end with `case _ as never:` whose only statement is `assert_never(never)`",
                    )
        self.generic_visit(node)

    @override
    def visit_Call(self, node: ast.Call) -> None:
        # Rule (d): no isinstance(x, C) on direction classes outside the reader.
        if (
            not self._in_reader()
            and isinstance(node.func, ast.Name)
            and node.func.id == "isinstance"
            and len(node.args) >= 2
        ):
            hit = _extract_direction_class_from_type_arg(
                node.args[1], self.direction_classes, self.imports, self._merged_class_consts()
            )
            if hit is not None:
                self._record(
                    node.lineno,
                    f"`isinstance(..., {hit})` on a direction class is forbidden outside the reader; dispatch with `match`",
                )

        # Rule (e2): no splitting .who / .what outside the reader in gated modules.
        if (
            self.is_gated
            and not self._in_reader()
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in SPLIT_METHODS
        ):
            recv = node.func.value
            if isinstance(recv, ast.Attribute) and recv.attr in ("who", "what"):
                self._record(
                    node.lineno,
                    f"splitting `.{recv.attr}` with `.{node.func.attr}()` is forbidden outside the reader; use typed fields",
                )
            elif isinstance(recv, ast.Name) and recv.id in ("who", "what"):
                sep = _string_literal(node.args[0]) if node.args else None
                if sep in NAME_SEPARATORS:
                    self._record(
                        node.lineno,
                        f"splitting `{recv.id}` on {sep!r} is forbidden outside the reader; use typed fields",
                    )

        self.generic_visit(node)

    @override
    def visit_Attribute(self, node: ast.Attribute) -> None:
        # Rule (e1): no .verb access in gated modules outside the reader unless the object
        # is explicitly annotated as a non-direction type.
        if self.is_gated and not self._in_reader() and node.attr == "verb":
            allowed = False
            if isinstance(node.value, ast.Name):
                ann = self._merged_annotations().get(node.value.id)
                if ann is not None and _annotation_is_known_non_direction(
                    ann, self.direction_all_types, self.imports
                ):
                    allowed = True
            if not allowed:
                self._record(
                    node.lineno,
                    "attribute `.verb` is forbidden outside the reader (receiver is not annotated as a non-direction type); dispatch with `match`",
                )
        self.generic_visit(node)

    @override
    def visit_Compare(self, node: ast.Compare) -> None:
        if self.is_gated and not self._in_reader():
            merged_anns = self._merged_annotations()
            left = node.left
            for op, right in zip(node.ops, node.comparators):
                # Rule (e2): separator membership check on .who / .what
                if isinstance(op, (ast.In, ast.NotIn)):
                    left_str = _string_literal(left)
                    if left_str in NAME_SEPARATORS:
                        if isinstance(right, ast.Attribute) and right.attr in ("who", "what"):
                            self._record(
                                node.lineno,
                                f"testing separator {left_str!r} in `.{right.attr}` is forbidden outside the reader; use typed fields",
                            )
                        elif isinstance(right, ast.Name) and right.id in ("who", "what"):
                            self._record(
                                node.lineno,
                                f"testing separator {left_str!r} in `{right.id}` is forbidden outside the reader; use typed fields",
                            )

                # Rule (e3): comparison with a verb string on a direction
                verb_hits: list[str] = []
                subject: ast.expr | None = None
                if isinstance(op, (ast.Eq, ast.NotEq)):
                    ls = _string_literal(left)
                    rs = _string_literal(right)
                    if rs is not None and rs in DIRECTION_VERBS:
                        verb_hits = [rs]
                        subject = left
                    elif ls is not None and ls in DIRECTION_VERBS:
                        verb_hits = [ls]
                        subject = right
                elif isinstance(op, (ast.In, ast.NotIn)):
                    hits = _verb_literals_in_collection(right)
                    if hits:
                        verb_hits = hits
                        subject = left

                if verb_hits and subject is not None:
                    has_fig_prefix = any(v in FIGURE_PREFIX_VERBS for v in verb_hits)
                    if has_fig_prefix or _expr_touches_direction(
                        subject, merged_anns, self.direction_all_types, self.imports
                    ):
                        self._record(
                            node.lineno,
                            f"comparison with direction verb string {verb_hits[0]!r} is forbidden outside the reader; dispatch with `match`",
                        )

                left = right
        self.generic_visit(node)


def check_house_rules_on_source(
    source: str,
    repo_rel: str,
    film_rel: str,
    is_gated: bool,
    direction_classes: frozenset[str],
    direction_all_types: frozenset[str],
    imports: DirectionImports,
) -> list[Diagnostic]:
    """Run all AST and comment house rules on one module's source."""
    try:
        tree = ast.parse(source, filename=repo_rel)
    except SyntaxError as exc:
        return [Diagnostic(path=repo_rel, line=exc.lineno or 1, source="gate", message=f"syntax error: {exc.msg}")]

    out: list[Diagnostic] = []
    if is_gated:
        out.extend(_check_comments(source, repo_rel))
        out.extend(_check_any_usage(tree, repo_rel))

    visitor = _HouseRuleVisitor(
        repo_rel=repo_rel,
        film_rel=film_rel,
        is_gated=is_gated,
        direction_classes=direction_classes,
        direction_all_types=direction_all_types,
        imports=imports,
    )
    visitor.visit(tree)
    out.extend(visitor.diagnostics)
    out.sort(key=lambda d: (d.line, d.message))
    return out


def run_ty(
    uv: str,
    ve_dir: Path,
    target: Path,
    repo_root: Path,
    ty_project: Path | None = None,
) -> list[Diagnostic]:
    """Run pinned ty via `uv run --frozen --project` with every rule as an error."""
    project_arg = ty_project if ty_project is not None else ve_dir
    cmd = [
        uv,
        "run",
        "--quiet",
        "--frozen",
        "--project",
        str(ve_dir),
        "ty",
        "check",
        "--error",
        "all",
        "--python-version",
        "3.12",
        "--python-platform",
        "linux",
        "--output-format",
        "gitlab",
        "--no-progress",
        "--color",
        "never",
        "--project",
        str(project_arg),
        str(target),
    ]
    res = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True)
    if res.returncode not in (0, 1):
        raise RuntimeError(f"ty failed (exit {res.returncode}): {res.stderr.strip() or res.stdout.strip()}")
    raw = res.stdout.strip()
    if not raw:
        return []
    items = json.loads(raw)
    if not isinstance(items, list):
        raise RuntimeError(f"unexpected ty output: {raw[:200]}")

    out: list[Diagnostic] = []
    resolved_root = repo_root.resolve()
    for item in items:
        if not isinstance(item, dict):
            continue
        loc = item.get("location")
        if not isinstance(loc, dict):
            continue
        raw_path = loc.get("path")
        if not isinstance(raw_path, str):
            continue
        p = Path(raw_path)
        if p.is_absolute():
            try:
                rel = p.resolve().relative_to(resolved_root).as_posix()
            except ValueError:
                rel = p.as_posix()
        else:
            rel = p.as_posix()
        line = 1
        positions = loc.get("positions")
        if isinstance(positions, dict):
            begin = positions.get("begin")
            if isinstance(begin, dict) and isinstance(begin.get("line"), int):
                line = begin["line"]
        desc = item.get("description")
        check_name = item.get("check_name")
        msg = str(desc) if isinstance(desc, str) else str(check_name or "ty error")
        out.append(Diagnostic(path=rel, line=line, source="ty", message=f"[ty] {msg}"))
    return out


def run_ruff(uv: str, ve_dir: Path, target: Path, repo_root: Path) -> list[Diagnostic]:
    """Run pinned ruff via `uv run --frozen --project` with ANN and PGH003."""
    cmd = [
        uv,
        "run",
        "--quiet",
        "--frozen",
        "--project",
        str(ve_dir),
        "ruff",
        "check",
        "--isolated",
        "--no-cache",
        "--target-version",
        "py312",
        "--select",
        "ANN,PGH003",
        "--output-format",
        "json",
        str(target),
    ]
    res = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True)
    if res.returncode not in (0, 1):
        raise RuntimeError(f"ruff failed (exit {res.returncode}): {res.stderr.strip() or res.stdout.strip()}")
    raw = res.stdout.strip()
    if not raw:
        return []
    items = json.loads(raw)
    if not isinstance(items, list):
        raise RuntimeError(f"unexpected ruff output: {raw[:200]}")

    out: list[Diagnostic] = []
    resolved_root = repo_root.resolve()
    for item in items:
        if not isinstance(item, dict):
            continue
        filename = item.get("filename")
        if not isinstance(filename, str):
            continue
        p = Path(filename)
        if p.is_absolute():
            try:
                rel = p.resolve().relative_to(resolved_root).as_posix()
            except ValueError:
                rel = p.as_posix()
        else:
            rel = p.as_posix()
        line = 1
        location = item.get("location")
        if isinstance(location, dict) and isinstance(location.get("row"), int):
            line = location["row"]
        code = item.get("code")
        message = item.get("message")
        msg = f"[ruff:{code}] {message}" if isinstance(code, str) else f"[ruff] {message}"
        out.append(Diagnostic(path=rel, line=line, source="ruff", message=msg))
    return out


def load_ratchet(ratchet_path: Path) -> dict[str, int]:
    if not ratchet_path.is_file():
        return {}
    data = json.loads(ratchet_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{ratchet_path} must be a JSON object mapping path -> int")
    out: dict[str, int] = {}
    for k, v in data.items():
        if not isinstance(k, str) or not isinstance(v, int) or isinstance(v, bool):
            raise ValueError(f"{ratchet_path}: invalid entry {k!r}: {v!r}")
        out[k] = v
    return out


def save_ratchet(ratchet_path: Path, ratchet: dict[str, int]) -> None:
    ratchet_path.write_text(json.dumps(ratchet, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def check_tree(
    repo_root: Path = REPO_ROOT,
    ve_dir: Path = VE_DIR,
    film_dir: Path = FILM_DIR,
    ratchet_path: Path = RATCHET_PATH,
    lower: bool = False,
    uv_bin: str | None = None,
    uv_project: Path | None = None,
) -> GateResult:
    """Run the full gate on `film_dir` and return a structured GateResult."""
    uv = uv_bin if uv_bin is not None else find_uv(repo_root)
    tool_project = uv_project if uv_project is not None else ve_dir

    py_files = sorted(p for p in film_dir.rglob("*.py") if "__pycache__" not in p.parts)
    direction_path = film_dir / "direction.py"
    direction_exists = direction_path.is_file()

    direction_classes: frozenset[str] = frozenset()
    direction_all_types: frozenset[str] = frozenset()
    if direction_exists:
        direction_classes, direction_all_types = parse_direction_symbols(
            direction_path.read_text(encoding="utf-8")
        )

    imports_by_file: dict[str, DirectionImports] = {}
    gated_set: set[str] = set()
    sources_by_file: dict[str, str] = {}
    film_rel_by_file: dict[str, str] = {}

    for path in py_files:
        repo_rel = path.relative_to(repo_root).as_posix()
        film_rel = path.relative_to(ve_dir).as_posix()
        source = path.read_text(encoding="utf-8")
        sources_by_file[repo_rel] = source
        film_rel_by_file[repo_rel] = film_rel
        if direction_exists:
            try:
                tree = ast.parse(source, filename=repo_rel)
            except SyntaxError:
                imports_by_file[repo_rel] = DirectionImports(False, frozenset(), frozenset(), {}, {})
            else:
                imp = inspect_direction_imports(tree, film_rel, direction_classes, direction_all_types)
                imports_by_file[repo_rel] = imp
                if imp.imports_direction:
                    gated_set.add(repo_rel)
        else:
            imports_by_file[repo_rel] = DirectionImports(False, frozenset(), frozenset(), {}, {})

    all_rels = tuple(p.relative_to(repo_root).as_posix() for p in py_files)
    gated_files = tuple(f for f in all_rels if f in gated_set)
    ratcheted_files = tuple(f for f in all_rels if f not in gated_set)

    # Run ty and ruff once across all of film/.
    ty_diags = run_ty(uv, tool_project, film_dir, repo_root, ty_project=ve_dir)
    ruff_diags = run_ruff(uv, tool_project, film_dir, repo_root)

    diags_by_file: dict[str, list[Diagnostic]] = defaultdict(list)
    for diag in (*ty_diags, *ruff_diags):
        diags_by_file[diag.path].append(diag)
    for items in diags_by_file.values():
        items.sort(key=lambda d: (d.line, d.source, d.message))

    failures: list[Diagnostic] = []
    notes: list[str] = []
    counts: dict[str, int] = {rel: len(diags_by_file.get(rel, [])) for rel in all_rels}

    if not direction_exists:
        notes.append(
            f"note: {direction_path.relative_to(repo_root).as_posix()} does not exist yet; "
            f"nothing is gated in full and the ratchet covers all {len(ratcheted_files)} files under film/"
        )

    # 1. Gated-in-full files: zero ty/ruff diagnostics + all house rules.
    for rel in gated_files:
        failures.extend(diags_by_file.get(rel, []))
        failures.extend(
            check_house_rules_on_source(
                source=sources_by_file[rel],
                repo_rel=rel,
                film_rel=film_rel_by_file[rel],
                is_gated=True,
                direction_classes=direction_classes,
                direction_all_types=direction_all_types,
                imports=imports_by_file[rel],
            )
        )

    # 2. Rule (d) (`isinstance` on a direction class) applies everywhere under film/ except reader.
    if direction_exists:
        for rel in ratcheted_files:
            failures.extend(
                check_house_rules_on_source(
                    source=sources_by_file[rel],
                    repo_rel=rel,
                    film_rel=film_rel_by_file[rel],
                    is_gated=False,
                    direction_classes=direction_classes,
                    direction_all_types=direction_all_types,
                    imports=imports_by_file[rel],
                )
            )

    # 3. Ratchet for every non-gated file.
    ratchet = load_ratchet(ratchet_path)
    updated_ratchet: dict[str, int] = {}
    lowered: dict[str, tuple[int, int]] = {}
    ratchet_changed = False

    for rel in ratcheted_files:
        count = counts[rel]
        if rel in ratchet:
            ceiling = ratchet[rel]
        else:
            ceiling = 0
        if count > ceiling:
            if rel in ratchet:
                msg = f"ratchet exceeded: was {ceiling}, now {count} (+{count - ceiling})"
            else:
                msg = f"file not in gate/ratchet.json (allowed 0, found {count})"
            failures.append(Diagnostic(path=rel, line=1, source="gate", message=msg))
            failures.extend(diags_by_file.get(rel, []))
            if rel in ratchet:
                updated_ratchet[rel] = ceiling
        elif count < ceiling:
            if lower:
                updated_ratchet[rel] = count
                lowered[rel] = (ceiling, count)
                ratchet_changed = True
                notes.append(f"lowered: {rel}: {ceiling} -> {count}")
            else:
                updated_ratchet[rel] = ceiling
                notes.append(
                    f"note: {rel}: ratchet can be lowered ({ceiling} -> {count}); "
                    "run `uv run --frozen --project visually-explain python visually-explain/gate/check.py --lower`"
                )
        else:
            updated_ratchet[rel] = ceiling
            if rel not in ratchet and lower:
                ratchet_changed = True

    if lower:
        removed = set(ratchet) - set(updated_ratchet)
        if removed:
            ratchet_changed = True
            for rel in sorted(removed):
                notes.append(f"removed from ratchet (gated in full or deleted): {rel}")
        if ratchet_changed:
            save_ratchet(ratchet_path, updated_ratchet)

    return GateResult(
        direction_exists=direction_exists,
        gated_files=gated_files,
        ratcheted_files=ratcheted_files,
        failures=tuple(failures),
        notes=tuple(notes),
        counts=counts,
        lowered=lowered,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the visually-explain/film static gate.")
    parser.add_argument(
        "--lower",
        action="store_true",
        help="Rewrite gate/ratchet.json to lower ceilings where diagnostic counts dropped (never raises).",
    )
    args = parser.parse_args(argv)

    result = check_tree(lower=bool(args.lower))
    for note in result.notes:
        print(note)
    if result.failures:
        for failure in result.failures:
            print(failure.format())
        print(f"gate FAILED: {len(result.failures)} failure(s)")
        return 1

    total_ratchet_diags = sum(result.counts[f] for f in result.ratcheted_files)
    suffix = "" if result.direction_exists else " (film/direction.py absent)"
    print(
        f"gate passed: {len(result.gated_files)} gated in full{suffix}, "
        f"{len(result.ratcheted_files)} ratcheted ({total_ratchet_diags} diagnostics)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
