# Incremental Computation Harness (`visually-explain/incremental/`)

Frozen black-box test of incremental computation in `visually-explain`.

## Usage

From the repository root (inside `nix develop .#visually-explain` for zero shell startup overhead, or outside it):

```bash
python3 visually-explain/incremental/check.py \
    [--tool <checkout>] [--against <other checkout>] \
    [--seed N] [--only <scenario>] [--film <folder>] \
    [--json out.json] [--repeat 3]
```

`check.py` uses only the Python standard library and imports nothing from `film/`. It drives `visually-explain/bin/film render` (and read-only `bin/film inspect` when supported) purely as subprocesses so the same script can compare two checkouts.

## Fixtures (`fixtures/`)

All fixtures are plain text copied from public films (no `.mp4`, no `.cache`, no audio binaries; local Kokoro-82M voice is bit-for-bit deterministic on this machine):

- `fixtures/five-chapter/`: 5-chapter film with drawn cast (`hill-climbing`).
- `fixtures/five-chapter-screen/`: 5-chapter film with a `W` screen (`map`) and `K` code block (`codebase`), for cross-chapter `stage._grow` dependency checks.
- `fixtures/figure/`: 1-chapter film with a drawn SVG figure (`cast/dns.svg`) and `W browser` (`arrows-polished`), matching kept ElevenLabs responses for offline voice-switch testing.

## Three checks per scenario

1. **Minimality**: Parses the newly appended lines of `times.jsonl` from the incremental `render`, excluding pure `chN write`/`chN cast` wrappers and any entry marked `"cached": true`. Every expected step must run at most once and no unexpected step may run. Both `chapter` and `sentence` expectations are recorded in plain words on each scenario.
   - **What `times.jsonl` cannot show today**: which individual sentences were synthesized vs loaded from `.cache/voice/`, which drawings were compiled vs loaded from `.cache/drawings/`, which frame segments were rendered, and why each step ran. To pass strict `chapter` and `sentence` minimality, the tool must omit cached steps (or mark `"cached": true`) and emit per-sentence speech (`"sentences": [...]`), per-segment frame (`"segments": [...]`), and invalidation reason (`"reason": ...`) fields.
2. **From-scratch consistency**: Compares the incremental build against a clean build of the changed text in a fresh folder:
   - Per-frame SVG hashes and raw `sound.track` float32 digests via `bin/film inspect` (when supported by the checkout).
   - Decoded video frame hashes (`ffmpeg -f framemd5`) and decoded audio hashes (`ffmpeg -f md5` / `-f framemd5`) for every `chN.mp4` and `film.mp4`.
   - `film.json`, `sfx.wav`, and raw `.mp4` byte-for-byte equality under the same toolchain.
3. **Wall time**: Median of `--repeat` (default 3) incremental runs from fresh copies of the clean base build, with `uptime` load average and the tool's critical-path line.

Exit status is `0` only when every scenario is both minimal and consistent.
