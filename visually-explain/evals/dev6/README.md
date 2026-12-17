# `dev6` Overnight Regression Suite

Fixed 6-topic development benchmark for `visually-explain/script/eval-suite`.
Run only through `verifier/run check` (never `verifier/run claim`) so the unseen
claim registry (`~/.local/state/visually-explain/verifier/used.jsonl`) stays clean.

| Topic | Mechanism / Coverage | Source / Flags |
|---|---|---|
| `binary-search.toml` | Algorithm + typed code walkthrough | `typing = true`, `sources/binary_search.py` |
| `btree-for-frontend.toml` | Data structure + `--audience` scoping | `audience` (frontend developer) |
| `fridge.toml` | Physical system / thermodynamic cycle | — |
| `git-commit.toml` | Content-addressed storage / object graph | — |
| `raft-election.toml` | Distributed consensus from reference doc | `sources/raft-election.md` |
| `shared-secret.toml` | Multi-actor cryptographic protocol | — |
