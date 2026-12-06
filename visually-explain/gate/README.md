# The `visually-explain/film/` static gate

`script/test gate` runs the gate self-tests (`gate/test_gate.py`) and checks every `.py` file under `visually-explain/film/` (`gate/check.py`). It is also part of `script/test`'s default suite list.

## Tools

`ty==1.2.0` and `ruff==0.17.6` are pinned in `visually-explain/pyproject.toml` and locked in `visually-explain/uv.lock`. `gate/check.py` always runs them through `uv run --frozen --project visually-explain`, never from `PATH`:

- `ty check --error all --python-version 3.12 --python-platform linux --output-format gitlab --no-progress --color never --project visually-explain visually-explain/film`
- `ruff check --isolated --no-cache --target-version py312 --select ANN,PGH003 --output-format json visually-explain/film`

Pinning `--python-version 3.12 --python-platform linux` for `ty` and `--isolated --target-version py312` for `ruff` keeps diagnostic counts identical across macOS, Linux, and CI.

## Gated in full vs ratcheted

When `visually-explain/film/direction.py` exists, `film/direction.py` and every `.py` file under `visually-explain/film/` (at any depth) that imports it by AST (`from . import direction`, `from .direction import ...`, `from film import direction`, `import film.direction`, `from .. import direction`, etc.) are **gated in full**:

- Zero diagnostics from `ty check --error all`.
- Zero diagnostics from `ruff check --select ANN,PGH003` (`ANN401` forbids `Any`, `PGH003` forbids bare `# type: ignore`).
- House rules checked by `gate/check.py`:
  - **(a)** Every `match` statement with a class pattern naming a class defined in `film/direction.py` (directly or through a module alias such as `direction.X`) ends with `case _ as never:` whose only statement is `assert_never(never)`.
  - **(b)** No bare `case _:` in such a `match`.
  - **(c)** No `Any` (import, annotation, or string annotation) and no `# type: ignore`, `# ty: ignore`, or `# noqa` comments (checked with `tokenize`).
  - **(d)** No `isinstance(x, C)` where `C` is a `film/direction.py` class (or a tuple/union holding one) anywhere under `film/`, except `film/story.py` and the text-reading functions of `film/figure.py` listed in `FIGURE_READER_FUNCTIONS` in `gate/check.py`.
  - **(e)** Outside the reader (`film/story.py` and `FIGURE_READER_FUNCTIONS` in `film/figure.py`):
    - No `.verb` attribute access unless the receiver is a local name explicitly annotated with a non-direction type (no `direction.py` type, not `Change`, not `*Direction*`, not `object`/`Any`). Any unannotated receiver or direction-typed receiver is rejected.
    - No splitting `.who` or `.what` (`.split`, `.partition`, `.rpartition`, or separator membership test with `:`, `.`, `>`, `,`, `-`).
    - No comparison (`==`, `!=`, `in`, `not in`) against a direction verb string on a direction-typed expression, on a variable named `verb`, or against an `f.*` diagram verb string.

When `visually-explain/film/direction.py` does not exist yet, nothing is gated in full and the ratchet covers every `.py` file under `visually-explain/film/`.

## The ratchet (`gate/ratchet.json`)

Every `.py` file under `visually-explain/film/` that is not gated in full has a recorded ceiling in `gate/ratchet.json` equal to its `ty` + `ruff` diagnostic count:

- If a file's count rises above its ceiling (or a new non-gated file has > 0 diagnostics), the gate fails, names the file, old and new counts, and prints every diagnostic as `path:line: what is wrong`.
- If a file's count drops below its ceiling, the gate passes and prints a note to lower it.

To lower recorded ceilings after cleaning up files (this never raises a ceiling):

```bash
uv run --frozen --project visually-explain python visually-explain/gate/check.py --lower
```
