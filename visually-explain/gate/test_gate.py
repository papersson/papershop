"""Fast tests for the visually-explain static gate (house rules, ty exhaustiveness, ruff, ratchet)."""
from __future__ import annotations

import ast
import json
from pathlib import Path

from gate import check

SIXTEEN_KINDS: tuple[str, ...] = tuple(f"Kind{i}" for i in range(1, 17))


def _make_direction_source(extra_kinds: tuple[str, ...] = ()) -> str:
    kinds = (*SIXTEEN_KINDS, *extra_kinds)
    lines = [
        "from __future__ import annotations",
        "from dataclasses import dataclass",
        "",
    ]
    for name in kinds:
        lines.extend([
            "@dataclass(frozen=True)",
            f"class {name}:",
            "    target: str",
            "",
        ])
    union = " | ".join(kinds)
    lines.append(f"type Direction = {union}")
    lines.append("")
    return "\n".join(lines)


def _make_exhaustive_consumer(
    import_stmt: str,
    prefix: str = "",
    skip_kinds: frozenset[str] = frozenset(),
    extra_body: str = "",
) -> str:
    lines = [
        "from __future__ import annotations",
        "from typing import assert_never",
        import_stmt,
        "",
        f"def describe(d: {prefix}Direction) -> str:",
        "    match d:",
    ]
    for name in SIXTEEN_KINDS:
        if name in skip_kinds:
            continue
        lines.append(f"        case {prefix}{name}(target=t):")
        lines.append("            return t")
    lines.append("        case _ as never:")
    lines.append("            assert_never(never)")
    if extra_body:
        lines.append("")
        lines.append(extra_body)
    lines.append("")
    return "\n".join(lines)


def _write_pkg(tmp_path: Path, files: dict[str, str], ratchet: dict[str, int] | None = None) -> tuple[Path, Path, Path]:
    ve_dir = tmp_path / "visually-explain"
    film_dir = ve_dir / "film"
    film_dir.mkdir(parents=True, exist_ok=True)
    (ve_dir / "pyproject.toml").write_text(
        '[project]\nname = "synthetic"\nversion = "0.0.0"\nrequires-python = "==3.12.*"\n',
        encoding="utf-8",
    )
    for rel, content in files.items():
        path = film_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    ratchet_path = tmp_path / "ratchet.json"
    if ratchet is not None:
        ratchet_path.write_text(json.dumps(ratchet, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return ve_dir, film_dir, ratchet_path


def _run_gate(
    tmp_path: Path,
    ve_dir: Path,
    film_dir: Path,
    ratchet_path: Path,
    lower: bool = False,
) -> check.GateResult:
    return check.check_tree(
        repo_root=tmp_path,
        ve_dir=ve_dir,
        film_dir=film_dir,
        ratchet_path=ratchet_path,
        lower=lower,
        uv_bin=check.find_uv(check.REPO_ROOT),
        uv_project=check.VE_DIR,
    )


def _check_snippet(
    source: str,
    film_rel: str = "film/consumer.py",
    is_gated: bool = True,
) -> list[check.Diagnostic]:
    dir_src = _make_direction_source()
    dir_classes, dir_types = check.parse_direction_symbols(dir_src)
    tree = ast.parse(source)
    imports = check.inspect_direction_imports(tree, film_rel, dir_classes, dir_types)
    return check.check_house_rules_on_source(
        source=source,
        repo_rel=f"visually-explain/{film_rel}",
        film_rel=film_rel,
        is_gated=is_gated,
        direction_classes=dir_classes,
        direction_all_types=dir_types,
        imports=imports,
    )


# ---------------------------------------------------------------------------
# End-to-end synthetic package tests (real pinned ty + ruff + house rules)
# ---------------------------------------------------------------------------


def test_clean_sixteen_kind_union_passes(tmp_path: Path) -> None:
    files = {
        "__init__.py": "",
        "direction.py": _make_direction_source(),
        "consumer.py": _make_exhaustive_consumer(
            "from .direction import Direction, " + ", ".join(SIXTEEN_KINDS)
        ),
        "pictures/__init__.py": "",
        "pictures/stage.py": _make_exhaustive_consumer("from .. import direction", prefix="direction."),
        "legacy.py": "def helper(x):\n    return x\n",
    }
    ratchet = {
        "visually-explain/film/__init__.py": 0,
        "visually-explain/film/pictures/__init__.py": 0,
        "visually-explain/film/legacy.py": 2,
    }
    ve_dir, film_dir, ratchet_path = _write_pkg(tmp_path, files, ratchet)
    result = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path)
    assert result.direction_exists is True
    assert set(result.gated_files) == {
        "visually-explain/film/direction.py",
        "visually-explain/film/consumer.py",
        "visually-explain/film/pictures/stage.py",
    }
    assert result.failures == ()


def test_seventeenth_kind_added_fails_ty_at_every_assert_never(tmp_path: Path) -> None:
    consumer_src = _make_exhaustive_consumer(
        "from .direction import Direction, " + ", ".join(SIXTEEN_KINDS)
    )
    stage_src = _make_exhaustive_consumer("from .. import direction", prefix="direction.")
    files = {
        "__init__.py": "",
        "direction.py": _make_direction_source(extra_kinds=("Kind17",)),
        "consumer.py": consumer_src,
        "pictures/__init__.py": "",
        "pictures/stage.py": stage_src,
    }
    ratchet = {
        "visually-explain/film/__init__.py": 0,
        "visually-explain/film/pictures/__init__.py": 0,
    }
    ve_dir, film_dir, ratchet_path = _write_pkg(tmp_path, files, ratchet)
    result = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path)

    consumer_never_line = next(
        i for i, line in enumerate(consumer_src.splitlines(), 1) if "assert_never(never)" in line
    )
    stage_never_line = next(
        i for i, line in enumerate(stage_src.splitlines(), 1) if "assert_never(never)" in line
    )
    ty_failures = [f for f in result.failures if f.source == "ty"]
    assert any(
        f.path == "visually-explain/film/consumer.py" and f.line == consumer_never_line and "Kind17" in f.message
        for f in ty_failures
    )
    assert any(
        f.path == "visually-explain/film/pictures/stage.py" and f.line == stage_never_line and "Kind17" in f.message
        for f in ty_failures
    )


def test_deleted_arm_fails_ty(tmp_path: Path) -> None:
    consumer_src = _make_exhaustive_consumer(
        "from .direction import Direction, " + ", ".join(SIXTEEN_KINDS),
        skip_kinds=frozenset({"Kind3"}),
    )
    files = {
        "__init__.py": "",
        "direction.py": _make_direction_source(),
        "consumer.py": consumer_src,
    }
    ve_dir, film_dir, ratchet_path = _write_pkg(tmp_path, files, {"visually-explain/film/__init__.py": 0})
    result = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path)
    assert any(f.source == "ty" and "Kind3" in f.message for f in result.failures)


def test_unannotated_function_fails_ruff(tmp_path: Path) -> None:
    consumer_src = _make_exhaustive_consumer(
        "from .direction import Direction, " + ", ".join(SIXTEEN_KINDS),
        extra_body="def loose(x):\n    return x\n",
    )
    files = {
        "__init__.py": "",
        "direction.py": _make_direction_source(),
        "consumer.py": consumer_src,
    }
    ve_dir, film_dir, ratchet_path = _write_pkg(tmp_path, files, {"visually-explain/film/__init__.py": 0})
    result = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path)
    ruff_msgs = [f.message for f in result.failures if f.source == "ruff"]
    assert any("ANN001" in m for m in ruff_msgs)
    assert any("ANN201" in m for m in ruff_msgs)


def test_any_fails_ruff_and_house_rule(tmp_path: Path) -> None:
    consumer_src = (
        "from __future__ import annotations\n"
        "from typing import Any\n"
        "from . import direction\n"
        "\n"
        "def bad(x: Any) -> direction.Kind1:\n"
        "    return direction.Kind1(str(x))\n"
    )
    files = {
        "__init__.py": "",
        "direction.py": _make_direction_source(),
        "consumer.py": consumer_src,
    }
    ve_dir, film_dir, ratchet_path = _write_pkg(tmp_path, files, {"visually-explain/film/__init__.py": 0})
    result = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path)
    assert any(f.source == "ruff" and "ANN401" in f.message for f in result.failures)
    assert any(f.source == "gate" and "`Any`" in f.message for f in result.failures)


def test_bare_ignore_comment_fails(tmp_path: Path) -> None:
    consumer_src = (
        "from __future__ import annotations\n"
        "from . import direction\n"
        "\n"
        "def f(d: direction.Kind1) -> str:\n"
        "    return d.target  # type: ignore\n"
        "\n"
        "def g(d: direction.Kind1) -> str:\n"
        "    return d.target  # ty: ignore\n"
        "\n"
        "def h(d: direction.Kind1) -> str:\n"
        "    return d.target  # noqa\n"
    )
    files = {
        "__init__.py": "",
        "direction.py": _make_direction_source(),
        "consumer.py": consumer_src,
    }
    ve_dir, film_dir, ratchet_path = _write_pkg(tmp_path, files, {"visually-explain/film/__init__.py": 0})
    result = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path)
    assert any(f.source == "ruff" and "PGH003" in f.message for f in result.failures)
    gate_failures = [(f.line, f.message) for f in result.failures if f.source == "gate"]
    assert any(line == 5 and "# type: ignore" in msg for line, msg in gate_failures)
    assert any(line == 8 and "# ty: ignore" in msg for line, msg in gate_failures)
    assert any(line == 11 and "# noqa" in msg for line, msg in gate_failures)


def test_bare_case_wildcard_fails(tmp_path: Path) -> None:
    consumer_src = (
        "from __future__ import annotations\n"
        "from .direction import Direction, Kind1\n"
        "\n"
        "def f(d: Direction) -> str:\n"
        "    match d:\n"
        "        case Kind1(target=t):\n"
        "            return t\n"
        "        case _:\n"
        "            return ''\n"
    )
    files = {
        "__init__.py": "",
        "direction.py": _make_direction_source(),
        "consumer.py": consumer_src,
    }
    ve_dir, film_dir, ratchet_path = _write_pkg(tmp_path, files, {"visually-explain/film/__init__.py": 0})
    result = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path)
    gate_msgs = [f.message for f in result.failures if f.source == "gate"]
    assert any("bare `case _:`" in m for m in gate_msgs)
    assert any("assert_never(never)" in m for m in gate_msgs)


def test_direction_absent_ratchets_everything(tmp_path: Path) -> None:
    files = {
        "__init__.py": "",
        "legacy.py": "def helper(x):\n    return x\n",
    }
    ratchet = {
        "visually-explain/film/__init__.py": 0,
        "visually-explain/film/legacy.py": 2,
    }
    ve_dir, film_dir, ratchet_path = _write_pkg(tmp_path, files, ratchet)
    result = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path)
    assert result.direction_exists is False
    assert result.gated_files == ()
    assert result.failures == ()
    assert any("does not exist yet" in note for note in result.notes)


def test_ratchet_exceeded_and_lowered(tmp_path: Path) -> None:
    files = {
        "__init__.py": "",
        "legacy.py": "def a(x):\n    return x\n\ndef b(y):\n    return y\n",
    }
    ratchet = {
        "visually-explain/film/__init__.py": 0,
        "visually-explain/film/legacy.py": 2,
    }
    ve_dir, film_dir, ratchet_path = _write_pkg(tmp_path, files, ratchet)

    # Exceeded: 4 diagnostics > 2 ceiling -> fails and prints new diagnostics.
    failed = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path)
    assert any("ratchet exceeded: was 2, now 4" in f.message for f in failed.failures)
    assert any(f.source == "ruff" and f.path == "visually-explain/film/legacy.py" for f in failed.failures)

    # --lower must NEVER raise a failing ceiling.
    still_failed = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path, lower=True)
    assert still_failed.failures != ()
    assert check.load_ratchet(ratchet_path)["visually-explain/film/legacy.py"] == 2

    # Fix all annotations -> 0 diagnostics < 2 ceiling -> passes with a note, and --lower rewrites ratchet.json.
    (film_dir / "legacy.py").write_text(
        "def a(x: int) -> int:\n    return x\n\ndef b(y: int) -> int:\n    return y\n",
        encoding="utf-8",
    )
    passed = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path)
    assert passed.failures == ()
    assert any("ratchet can be lowered (2 -> 0)" in note for note in passed.notes)
    assert check.load_ratchet(ratchet_path)["visually-explain/film/legacy.py"] == 2

    lowered = _run_gate(tmp_path, ve_dir, film_dir, ratchet_path, lower=True)
    assert lowered.failures == ()
    assert lowered.lowered == {"visually-explain/film/legacy.py": (2, 0)}
    assert check.load_ratchet(ratchet_path)["visually-explain/film/legacy.py"] == 0


# ---------------------------------------------------------------------------
# Fast pure AST / tokenize house-rule tests
# ---------------------------------------------------------------------------


def test_import_discovery_all_forms() -> None:
    dir_classes, dir_types = check.parse_direction_symbols(_make_direction_source())
    cases = [
        ("film/a.py", "from . import direction\n"),
        ("film/a.py", "from .direction import Kind1\n"),
        ("film/a.py", "from film import direction\n"),
        ("film/a.py", "import film.direction\n"),
        ("film/pictures/stage.py", "from .. import direction\n"),
        ("film/pictures/stage.py", "from ..direction import Kind1 as K1\n"),
        ("film/pictures/deep/mod.py", "from ...direction import Kind2\n"),
        ("film/a.py", "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from . import direction\n"),
    ]
    for film_rel, src in cases:
        imp = check.inspect_direction_imports(ast.parse(src), film_rel, dir_classes, dir_types)
        assert imp.imports_direction is True, f"failed to detect import in {film_rel}: {src!r}"

    non_dir = check.inspect_direction_imports(
        ast.parse("from . import story\nimport math\n"), "film/a.py", dir_classes, dir_types
    )
    assert non_dir.imports_direction is False


def test_match_missing_or_malformed_assert_never() -> None:
    bad_no_never = (
        "from .direction import Direction, Kind1\n"
        "def f(d: Direction) -> None:\n"
        "    match d:\n"
        "        case Kind1(target=_):\n"
        "            pass\n"
    )
    diags = _check_snippet(bad_no_never)
    assert any("assert_never(never)" in d.message for d in diags)

    bad_extra_stmt = (
        "from typing import assert_never\n"
        "from .direction import Direction, Kind1\n"
        "def f(d: Direction) -> None:\n"
        "    match d:\n"
        "        case Kind1(target=_):\n"
        "            pass\n"
        "        case _ as never:\n"
        "            print(never)\n"
        "            assert_never(never)\n"
    )
    diags2 = _check_snippet(bad_extra_stmt)
    assert any("assert_never(never)" in d.message for d in diags2)

    bad_bare_capture = (
        "from typing import assert_never\n"
        "from .direction import Direction, Kind1\n"
        "def f(d: Direction) -> None:\n"
        "    match d:\n"
        "        case Kind1(target=_):\n"
        "            pass\n"
        "        case never:\n"
        "            assert_never(never)\n"
    )
    diags3 = _check_snippet(bad_bare_capture)
    assert any("assert_never(never)" in d.message for d in diags3)


def test_non_direction_match_allows_wildcard() -> None:
    src = (
        "from . import direction\n"
        "def colour(name: str) -> int:\n"
        "    match name:\n"
        "        case 'ink':\n"
        "            return 1\n"
        "        case _:\n"
        "            return 0\n"
    )
    assert _check_snippet(src) == []


def test_isinstance_rules_and_reader_boundary() -> None:
    bad_consumer = (
        "from . import direction\n"
        "from .direction import Kind1, Kind2\n"
        "PAIR = (Kind1, Kind2)\n"
        "def f(x: object) -> bool:\n"
        "    return (\n"
        "        isinstance(x, Kind1)\n"
        "        or isinstance(x, (Kind1, int))\n"
        "        or isinstance(x, direction.Kind2)\n"
        "        or isinstance(x, Kind1 | Kind2)\n"
        "        or isinstance(x, PAIR)\n"
        "    )\n"
    )
    diags = _check_snippet(bad_consumer, film_rel="film/consumer.py", is_gated=True)
    assert len([d for d in diags if "isinstance" in d.message]) == 5

    # Allowed inside film/story.py.
    story_src = "from .direction import Kind1\ndef parse(x: object) -> bool:\n    return isinstance(x, Kind1)\n"
    assert _check_snippet(story_src, film_rel="film/story.py", is_gated=True) == []

    # Allowed inside FIGURE_READER_FUNCTIONS of film/figure.py, forbidden in other functions of film/figure.py.
    figure_src = (
        "from .direction import Kind1\n"
        "def change(x: object) -> bool:\n"
        "    return isinstance(x, Kind1)\n"
        "\n"
        "def asked(x: object) -> bool:\n"
        "    return isinstance(x, Kind1)\n"
        "\n"
        "def check_chapter(x: object) -> bool:\n"
        "    return isinstance(x, Kind1)\n"
    )
    fig_diags = _check_snippet(figure_src, film_rel="film/figure.py", is_gated=True)
    assert len(fig_diags) == 1
    assert fig_diags[0].line == 9


def test_rule_e_verb_who_what_and_verb_comparisons() -> None:
    bad_src = (
        "from .direction import Direction\n"
        "def f(d: Direction, raw: object) -> bool:\n"
        "    a = d.verb\n"
        "    b = raw.verb\n"
        "    c = d.who.split(':')\n"
        "    e = d.what.partition('-')\n"
        "    g = '.' in d.what\n"
        "    h = d.kind == 'move'\n"
        "    i = raw == 'f.show'\n"
        "    verb = 'x'\n"
        "    j = verb == 'pose'\n"
        "    return bool(a or b or c or e or g or h or i or j)\n"
    )
    diags = _check_snippet(bad_src, film_rel="film/consumer.py", is_gated=True)
    lines = {d.line for d in diags}
    assert {3, 4, 5, 6, 7, 8, 9, 11}.issubset(lines)

    # Non-direction receiver annotated explicitly is allowed for .verb and non-direction .kind == 'link'.
    ok_src = (
        "from dataclasses import dataclass\n"
        "from . import direction\n"
        "@dataclass(frozen=True)\n"
        "class Track:\n"
        "    kind: str\n"
        "    verb: str\n"
        "def ok(t: Track) -> bool:\n"
        "    note = '# type: ignore inside a string is not a comment'\n"
        "    return t.kind != 'link' and bool(t.verb) and bool(note)\n"
    )
    assert _check_snippet(ok_src, film_rel="film/consumer.py", is_gated=True) == []
