"""Pure-Python procedural SVG scenes (`cast/<id>.py`) rendered through the shared film-raster pipeline.

A procedural scene module exports:
- `render_svg(t: float, cues: Mapping[str, float], look: cast.Look) -> str` (or 2-arg `(t, cues)`)
- optional `contact_sounds(cues: Mapping[str, float], look: cast.Look) -> Mapping[str, Sequence[float]]`
  (or 1-arg `(cues)`) returning optional `"keys"`, `"enters"`, `"clicks"`, `"slides"`, `"locks"`,
  `"stamps"`, `"severs"`, and `"sweeps"` timestamps in seconds
- optional `CUES: tuple[str, ...]` declaring the valid named cues for chapter validation

Before execution, the source AST is validated against a strict pure-computation allowlist (stdlib
math/typing/xml/dataclasses + `film.ui`, zero filesystem/network/subprocess/dunder escapes) and a
smoke-rendered SVG at `t = 0.0` is checked for well-formed 1920x1080 XML and disallowed SVG tags.
"""
from __future__ import annotations

import ast
import builtins as _py_builtins
import collections
import collections.abc
import dataclasses
import functools
import inspect
import itertools
import math
import re
import types
import typing
import xml.etree.ElementTree as ET
import xml.sax.saxutils as saxutils
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from . import cast, icons, moments, story, ui

W: int = 1920
H: int = 1080

ALLOWED_IMPORTS: frozenset[str] = frozenset({
    "__future__",
    "math",
    "functools",
    "itertools",
    "dataclasses",
    "collections",
    "collections.abc",
    "typing",
    "xml.sax.saxutils",
    "film",
    "film.ui",
    "film.moments",
    "film.icons",
    "film.cast",
})

_SAFE_MODULES: dict[str, types.ModuleType] = {
    "math": math,
    "functools": functools,
    "itertools": itertools,
    "dataclasses": dataclasses,
    "collections": collections,
    "collections.abc": collections.abc,
    "typing": typing,
    "xml.sax.saxutils": saxutils,
    "film.ui": ui,
    "film.moments": moments,
    "film.icons": icons,
    "film.cast": cast,
}

FORBIDDEN_CALLS: frozenset[str] = frozenset({
    "open",
    "exec",
    "eval",
    "compile",
    "__import__",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "breakpoint",
    "input",
    "memoryview",
    "type",
})

_SAFE_BUILTIN_NAMES: tuple[str, ...] = (
    "abs", "all", "any", "bool", "chr", "dict", "divmod", "enumerate", "filter",
    "float", "frozenset", "int", "isinstance", "len", "list", "map", "max", "min",
    "ord", "pow", "range", "repr", "reversed", "round", "set", "slice", "sorted",
    "str", "sum", "tuple", "zip",
    "Exception", "ValueError", "TypeError", "KeyError", "IndexError", "ZeroDivisionError",
)

DISALLOWED_SVG_TAGS: frozenset[str] = frozenset({
    "script",
    "image",
    "foreignObject",
    "linearGradient",
    "radialGradient",
    "stop",
    "filter",
    "animate",
    "animateTransform",
    "set",
})

_EXT_URL_RE: re.Pattern[str] = re.compile(r"url\s*\(\s*['\"]?(?!#)", re.IGNORECASE)
_SVG_OPEN_RE: re.Pattern[str] = re.compile(r"^\s*<svg\b[^>]*>", re.DOTALL)
_SVG_CLOSE_RE: re.Pattern[str] = re.compile(r"</svg>\s*$", re.DOTALL)
_DEFAULT_UNFIRED_CUE: float = 9999.0


class _CueMap(dict[str, float]):
    """Read-only-friendly cue lookup that returns a far-future timestamp for cues not yet fired."""

    def __missing__(self, _key: str) -> float:
        return _DEFAULT_UNFIRED_CUE


REFERENT_EXCEPTION_REASONS: frozenset[str] = frozenset({
    "contrast",
    "negation",
    "offscreen_setup",
})


@dataclass(frozen=True)
class ReferentException:
    """Typed, audited exception for `lint.referent_sync` (no blanket suppressions)."""
    entity_id: str
    sentence: int  # 1-based sentence number within the chapter
    reason: str    # one of REFERENT_EXCEPTION_REASONS
    note: str


@dataclass(frozen=True)
class Scene:
    """Validated pure-Python procedural SVG scene (`cast/<id>.py`)."""
    id: str
    stands_for: str
    source: str
    cues: frozenset[str] = frozenset()
    entities: tuple[tuple[str, tuple[str, ...]], ...] = ()
    referent_exceptions: tuple[ReferentException, ...] = ()
    render_fn: Callable[..., object] = field(default=lambda *_a: "", compare=False, hash=False, repr=False)
    render_arity: int = field(default=2, compare=False, hash=False, repr=False)
    sounds_fn: Callable[..., object] | None = field(default=None, compare=False, hash=False, repr=False)
    sounds_arity: int = field(default=1, compare=False, hash=False, repr=False)


def _refuse(fid: str, line: int, rid: str, msg: str) -> story.Refusal:
    return story.Refusal(line, f"cast/{fid}.py: {msg}", rid)


def _check_ast(fid: str, tree: ast.AST) -> None:
    """Reject imports, calls, or attribute accesses outside the pure procedural SVG sandbox."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in ALLOWED_IMPORTS:
                    raise _refuse(
                        fid,
                        node.lineno,
                        "disallowed_svg",
                        f"import {alias.name!r} is not allowed in procedural scenes; allowed: {', '.join(sorted(ALLOWED_IMPORTS))}",
                    )
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level > 0 or mod not in ALLOWED_IMPORTS:
                raise _refuse(
                    fid,
                    node.lineno,
                    "disallowed_svg",
                    f"from {mod!r} import ... is not allowed in procedural scenes",
                )
            if mod == "film":
                for alias in node.names:
                    if alias.name not in ("ui", "moments", "icons", "cast"):
                        raise _refuse(
                            fid,
                            node.lineno,
                            "disallowed_svg",
                            f"from film import {alias.name!r} is not allowed; use `from film import ui`, `moments`, or `icons`",
                        )
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__"):
                raise _refuse(
                    fid,
                    node.lineno,
                    "disallowed_svg",
                    f"dunder attribute access {node.attr!r} is not allowed in procedural scenes",
                )
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_CALLS:
                raise _refuse(
                    fid,
                    node.lineno,
                    "disallowed_svg",
                    f"{node.id!r} is not allowed in procedural scenes",
                )
            if node.id.startswith("__") and node.id.endswith("__") and node.id != "__annotations__":
                raise _refuse(
                    fid,
                    node.lineno,
                    "disallowed_svg",
                    f"dunder name {node.id!r} is not allowed in procedural scenes",
                )


def _safe_import(
    name: str,
    globals_: Mapping[str, object] | None = None,
    locals_: Mapping[str, object] | None = None,
    fromlist: Sequence[str] = (),
    level: int = 0,
) -> object:
    del globals_, locals_
    if level != 0 or name not in ALLOWED_IMPORTS:
        raise ImportError(f"disallowed import in procedural scene: {name!r}")
    if name == "__future__":
        return __import__("__future__", fromlist=tuple(fromlist))
    if name == "film":
        pkg = types.ModuleType("film")
        for sub in fromlist:
            if sub == "ui":
                setattr(pkg, "ui", ui)
            elif sub == "moments":
                setattr(pkg, "moments", moments)
            elif sub == "icons":
                setattr(pkg, "icons", icons)
            elif sub == "cast":
                setattr(pkg, "cast", cast)
            else:
                raise ImportError(f"disallowed submodule film.{sub!r}")
        return pkg
    if name == "film.ui":
        if fromlist:
            return ui
        pkg = types.ModuleType("film")
        setattr(pkg, "ui", ui)
        return pkg
    if name == "film.moments":
        if fromlist:
            return moments
        pkg = types.ModuleType("film")
        setattr(pkg, "moments", moments)
        return pkg
    if name == "film.icons":
        if fromlist:
            return icons
        pkg = types.ModuleType("film")
        setattr(pkg, "icons", icons)
        return pkg
    if name == "film.cast":
        if fromlist:
            return cast
        pkg = types.ModuleType("film")
        setattr(pkg, "cast", cast)
        return pkg
    if name == "xml.sax.saxutils":
        if fromlist:
            return saxutils
        xml_pkg = types.ModuleType("xml")
        sax_pkg = types.ModuleType("xml.sax")
        setattr(sax_pkg, "saxutils", saxutils)
        setattr(xml_pkg, "sax", sax_pkg)
        return xml_pkg
    if name == "collections.abc":
        if fromlist:
            return collections.abc
        return collections
    return _SAFE_MODULES[name]


def _sandbox_builtins() -> dict[str, object]:
    out: dict[str, object] = {
        name: getattr(_py_builtins, name) for name in _SAFE_BUILTIN_NAMES
    }
    out["__import__"] = _safe_import
    return out


def _validate_svg_output(fid: str, raw: object) -> str:
    """Validate that a rendered procedural frame is clean 1920x1080 SVG XML with zero disallowed tags."""
    if not isinstance(raw, str) or not raw.strip():
        raise _refuse(fid, 1, "malformed_xml", "render_svg must return a non-empty SVG string")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise _refuse(fid, 1, "malformed_xml", f"render_svg returned invalid XML: {exc}") from None
    tag = root.tag.split("}", 1)[-1]
    if tag != "svg":
        raise _refuse(fid, 1, "wrong_element_kind", f"render_svg root element must be <svg>, got <{tag}>")
    vb = (root.attrib.get("viewBox") or "").replace(",", " ").split()
    if len(vb) != 4 or [float(x) for x in vb] != [0.0, 0.0, float(W), float(H)]:
        raise _refuse(fid, 1, "wrong_canvas_size", f'render_svg <svg> must declare viewBox="0 0 {W} {H}"')
    for el in root.iter():
        el_tag = el.tag.split("}", 1)[-1]
        if el_tag in DISALLOWED_SVG_TAGS:
            raise _refuse(
                fid,
                1,
                "disallowed_svg",
                f"<{el_tag}> is disallowed in procedural scenes (no scripts, external images, gradients, or glows)",
            )
        for k, v in el.attrib.items():
            attr = k.split("}", 1)[-1]
            if attr.startswith("on") or attr.endswith("href") or _EXT_URL_RE.search(v):
                raise _refuse(
                    fid,
                    1,
                    "disallowed_svg",
                    f"attribute {attr}={v!r} is disallowed in procedural scenes",
                )
    return raw


def _callable_arity(fid: str, name: str, fn: Callable[..., object], allowed: tuple[int, ...]) -> int:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        raise _refuse(fid, 1, "no_form", f"cannot inspect signature of {name}") from None
    positional = [
        p for p in sig.parameters.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    required = sum(1 for p in positional if p.default is inspect.Parameter.empty)
    has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
    for n in reversed(allowed):
        if required <= n and (has_varargs or len(positional) >= n):
            return n
    opts = " or ".join(str(n) for n in allowed)
    raise _refuse(fid, 1, "wrong_arguments", f"{name} must accept {opts} positional arguments")


def parse(fid: str, stands_for: str, source: str, look: cast.Look | None = None) -> Scene:
    """Parse, AST-validate, execute, and smoke-test a procedural scene module (`cast/<id>.py`)."""
    try:
        tree = ast.parse(source, filename=f"cast/{fid}.py")
    except SyntaxError as exc:
        raise _refuse(fid, exc.lineno or 1, "malformed_xml", f"Python syntax error: {exc.msg}") from None
    _check_ast(fid, tree)
    code_obj = compile(tree, f"cast/{fid}.py", "exec")
    ns: dict[str, object] = {"__builtins__": _sandbox_builtins(), "__name__": f"film_scene_{fid}"}
    try:
        exec(code_obj, ns)  # AST-validated pure sandbox with whitelisted builtins & imports
    except story.Refusal:
        raise
    except Exception as exc:
        raise _refuse(fid, 1, "no_form", f"error loading procedural scene: {type(exc).__name__}: {exc}") from None

    raw_render = ns.get("render_svg")
    if not callable(raw_render):
        raise _refuse(fid, 1, "missing_part", "procedural scene must define `render_svg(t, cues, look)`")
    render_fn = raw_render
    render_arity = _callable_arity(fid, "render_svg", render_fn, (2, 3))

    raw_sounds = ns.get("contact_sounds")
    sounds_fn: Callable[..., object] | None = None
    sounds_arity = 1
    if raw_sounds is not None:
        if not callable(raw_sounds):
            raise _refuse(fid, 1, "wrong_arguments", "contact_sounds must be callable")
        sounds_fn = raw_sounds
        sounds_arity = _callable_arity(fid, "contact_sounds", sounds_fn, (1, 2))

    raw_cues = ns.get("CUES")
    declared_cues: set[str] = set()
    if raw_cues is not None:
        if not isinstance(raw_cues, (tuple, list, set, frozenset)) or not all(isinstance(c, str) for c in raw_cues):
            raise _refuse(fid, 1, "no_form", "CUES must be a tuple or list of lower_snake cue names")
        for c in raw_cues:
            if not re.fullmatch(story.NAME, c):
                raise _refuse(fid, 1, "malformed_name", f"cue name {c!r} in CUES must be lower_snake")
            declared_cues.add(c)

    raw_entities = ns.get("ENTITIES")
    declared_entities: list[tuple[str, tuple[str, ...]]] = []
    if raw_entities is not None:
        if not isinstance(raw_entities, Mapping):
            raise _refuse(fid, 1, "no_form", "ENTITIES must be a dict mapping entity_id -> list/tuple of spoken aliases")
        for eid, aliases in raw_entities.items():
            if not isinstance(eid, str) or not eid.strip():
                raise _refuse(fid, 1, "malformed_name", f"invalid entity key {eid!r} in ENTITIES")
            if not isinstance(aliases, (tuple, list)) or not all(isinstance(a, str) and a.strip() for a in aliases):
                raise _refuse(fid, 1, "no_form", f"ENTITIES[{eid!r}] must be a list/tuple of non-empty alias strings")
            declared_entities.append((eid, tuple(aliases)))

    raw_exc = ns.get("REFERENT_EXCEPTIONS")
    declared_exceptions: list[ReferentException] = []
    if raw_exc is not None:
        if not isinstance(raw_exc, (tuple, list)):
            raise _refuse(fid, 1, "no_form", "REFERENT_EXCEPTIONS must be a list/tuple of (entity_id, sentence, reason, note)")
        for item in raw_exc:
            if not isinstance(item, (tuple, list)) or len(item) != 4:
                raise _refuse(fid, 1, "no_form", "each REFERENT_EXCEPTIONS entry must be (entity_id, sentence, reason, note)")
            e_id, e_sent, e_reason, e_note = item
            if not isinstance(e_id, str) or not e_id.strip():
                raise _refuse(fid, 1, "malformed_name", f"invalid entity_id {e_id!r} in REFERENT_EXCEPTIONS")
            if not isinstance(e_sent, int) or isinstance(e_sent, bool) or e_sent < 1:
                raise _refuse(fid, 1, "malformed_number", f"invalid 1-based sentence {e_sent!r} in REFERENT_EXCEPTIONS")
            if not isinstance(e_reason, str) or e_reason not in REFERENT_EXCEPTION_REASONS:
                allowed = ", ".join(sorted(REFERENT_EXCEPTION_REASONS))
                raise _refuse(
                    fid,
                    1,
                    "wrong_arguments",
                    f"invalid referent exception reason {e_reason!r}; allowed: {allowed} (no blanket suppressions)",
                )
            if not isinstance(e_note, str) or not e_note.strip():
                raise _refuse(fid, 1, "no_form", "REFERENT_EXCEPTIONS entries require a non-empty audit note")
            declared_exceptions.append(ReferentException(e_id, e_sent, e_reason, e_note.strip()))

    scene = Scene(
        id=fid,
        stands_for=stands_for,
        source=source,
        cues=frozenset(declared_cues),
        entities=tuple(declared_entities),
        referent_exceptions=tuple(declared_exceptions),
        render_fn=render_fn,
        render_arity=render_arity,
        sounds_fn=sounds_fn,
        sounds_arity=sounds_arity,
    )
    smoke_look = look or cast.look(story.Plan(fid, "r", "1", "matte | calm", {}, {}, ()))
    _ = render_svg(scene, 0.0, {}, smoke_look)
    return scene


def render_svg(scene: Scene, t: float, cues: Mapping[str, float], look: cast.Look) -> str:
    """Render one full 1920x1080 `<svg>` frame for `scene` at time `t`."""
    cue_map = _CueMap((k, float(v)) for k, v in cues.items())
    try:
        out = (
            scene.render_fn(t, cue_map, look)
            if scene.render_arity >= 3
            else scene.render_fn(t, cue_map)
        )
    except Exception as exc:
        raise _refuse(
            scene.id, 1, "no_form", f"render_svg failed at t={t:.3f}s: {type(exc).__name__}: {exc}",
        ) from None
    return _validate_svg_output(scene.id, out)


def render_body(scene: Scene, t: float, cues: Mapping[str, float], look: cast.Look) -> str:
    """Render inner SVG body elements (stripping outer `<svg ...>...</svg>`) for compositing in `canvas()`."""
    full = render_svg(scene, t, cues, look)
    inner = _SVG_OPEN_RE.sub("", full, count=1)
    return _SVG_CLOSE_RE.sub("", inner, count=1)


def sounds(
    scene: Scene,
    cues: Mapping[str, float],
    look: cast.Look,
) -> tuple[tuple[float, ...], tuple[float, ...], tuple[float, ...], tuple[tuple[str, float], ...]]:
    """Collect optional `(keys, enters, clicks, contacts)` contact-sound timestamps from `scene.contact_sounds`."""
    if scene.sounds_fn is None:
        return (), (), (), ()
    cue_map = _CueMap((k, float(v)) for k, v in cues.items())
    raw = (
        scene.sounds_fn(cue_map, look)
        if scene.sounds_arity >= 2
        else scene.sounds_fn(cue_map)
    )
    if not isinstance(raw, Mapping):
        raise _refuse(
            scene.id,
            1,
            "wrong_arguments",
            "contact_sounds must return a dict with keys/enters/clicks/slides/locks/stamps/severs/sweeps",
        )

    _VALID_EMPHASES = frozenset({"subtle", "normal", "strong"})

    def _floats(bucket: str) -> tuple[float, ...]:
        vals = raw.get(bucket)
        if vals is None:
            return ()
        if not isinstance(vals, (list, tuple)):
            raise _refuse(scene.id, 1, "wrong_arguments", f"contact_sounds[{bucket!r}] must be a list or tuple of numbers")
        out: list[float] = []
        for x in vals:
            if not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(x) or x < 0.0:
                raise _refuse(scene.id, 1, "malformed_number", f"invalid sound timestamp {x!r} in {bucket!r}")
            out.append(float(x))
        return tuple(sorted(out))

    def _contact_entries(bucket: str, default_emphasis: str = "normal") -> list[tuple[float, str]]:
        vals = raw.get(bucket)
        if vals is None:
            return []
        if not isinstance(vals, (list, tuple)):
            raise _refuse(
                scene.id,
                1,
                "wrong_arguments",
                f"contact_sounds[{bucket!r}] must be a list or tuple of numbers or (timestamp, emphasis) pairs",
            )
        out: list[tuple[float, str]] = []
        for x in vals:
            if isinstance(x, (tuple, list)) and len(x) == 2:
                t_raw, emph_raw = x
                if not isinstance(t_raw, (int, float)) or isinstance(t_raw, bool) or not math.isfinite(t_raw) or t_raw < 0.0:
                    raise _refuse(scene.id, 1, "malformed_number", f"invalid sound timestamp {t_raw!r} in {bucket!r}")
                if not isinstance(emph_raw, str) or emph_raw not in _VALID_EMPHASES:
                    raise _refuse(
                        scene.id,
                        1,
                        "wrong_arguments",
                        f"invalid sound emphasis {emph_raw!r} in {bucket!r}; expected subtle, normal, or strong",
                    )
                out.append((float(t_raw), emph_raw))
            elif isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x >= 0.0:
                out.append((float(x), default_emphasis))
            else:
                raise _refuse(scene.id, 1, "malformed_number", f"invalid sound timestamp {x!r} in {bucket!r}")
        return out

    def _tag(kind: str, emphasis: str) -> str:
        return kind if emphasis == "normal" else f"{kind}:{emphasis}"

    enters_plain: list[float] = []
    clicks_plain: list[float] = []
    extra: list[tuple[str, float]] = []

    for kind, plural, target in (
        ("enter", "enters", enters_plain),
        ("click", "clicks", clicks_plain),
    ):
        for t_val, emph in (*_contact_entries(plural), *_contact_entries(kind)):
            if emph == "normal":
                target.append(t_val)
            else:
                extra.append((_tag(kind, emph), t_val))
        for emph in ("subtle", "strong"):
            for t_val, eff in (*_contact_entries(f"{plural}_{emph}", emph), *_contact_entries(f"{kind}_{emph}", emph)):
                extra.append((_tag(kind, eff), t_val))

    for kind, plural in (
        ("slide", "slides"),
        ("lock", "locks"),
        ("stamp", "stamps"),
        ("sever", "severs"),
        ("sweep", "sweeps"),
        ("fault", "faults"),
        ("fault", "anomalies"),
    ):
        sing = "anomaly" if plural == "anomalies" else kind
        for t_val, emph in (*_contact_entries(plural), *_contact_entries(sing)):
            extra.append((_tag(kind, emph), t_val))
        for emph in ("subtle", "strong"):
            for t_val, eff in (*_contact_entries(f"{plural}_{emph}", emph), *_contact_entries(f"{sing}_{emph}", emph)):
                extra.append((_tag(kind, eff), t_val))

    extra.sort(key=lambda pair: (pair[1], pair[0]))
    return _floats("keys"), tuple(sorted(enters_plain)), tuple(sorted(clicks_plain)), tuple(extra)
