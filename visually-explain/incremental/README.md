# Incremental Computation Harness (`visually-explain/incremental/`)

Frozen black-box verifier for incremental computation in `visually-explain`.

## Commands

Run from the repository root inside `nix develop .#visually-explain` (or outside it; when invoked outside `IN_NIX_SHELL`, `check.py` wraps timed renders in `nix develop <tool>#visually-explain -c ...` unless `--no-nix-wrap` is passed):

```bash
# Full default acceptance suite (27 scenarios across all 3 fixtures + make_check.py)
python3 visually-explain/incremental/check.py \
    [--tool <checkout>] [--against <other checkout>] \
    [--unit sentence|chapter] \
    [--budget one_word=2.0,no_change=1.5,margin=0.3] [--load-gate 8.0] \
    [--eleven-cache <path>] [--seed N] [--only <ids>] \
    [--film <folder>] [--repeat N] [--json out.json]

# Standalone make -> render consistency and first-cut latency check
python3 visually-explain/incremental/make_check.py \
    [--tool <checkout>] [--against <other checkout>] \
    [--delays <times.jsonl>] [--delay-scale 1.0] [--json out.json]

# Fast unit tests for exit predicates, schemas, budgets, proxy, and external evidence
python3 visually-explain/incremental/test_unit.py

# Rewrite-proof fake-tool fault-injection suite + mutation table
python3 visually-explain/incremental/test_check.py
```

`check.py` uses only the Python standard library and imports nothing from `film/`. It drives `visually-explain/bin/film` purely as subprocesses in opaque work directories with isolated `HOME`/`XDG` environments (separate Kokoro voice pools for incremental and clean builds, sharing only read-only Kokoro model symlinks under `HF_HUB_OFFLINE=1`).

## Fixtures (`fixtures/`)

All checked-in fixtures are plain text copied from public films (no `.mp4`, no `.cache`, no audio binaries; local Kokoro-82M is bit-for-bit deterministic on this machine):

- `fixtures/five-chapter/`: 5-chapter film with drawn cast (`hill-climbing`).
- `fixtures/five-chapter-screen/`: 5-chapter film with a shared `W map` screen, `K command` code block (`codebase`), and real `make_times.jsonl` writer/drawer timings for `make_check.py`.
- `fixtures/figure/`: 1-chapter film with a drawn SVG figure (`cast/dns.svg`) and `W browser` (`arrows-polished`), matching kept ElevenLabs answers supplied via `--eleven-cache` (default `~/drafts/studio-rewrite/build/eleven/dns/elevenlabs_cache`; when absent, ElevenLabs scenarios print `unavailable: <what>` and count as not passed without being labelled tool failures).

The default suite runs all 25 canonical scenarios (`a`–`y`) across all three fixtures plus 2 seeded variants (`a_s`, `k_r`) that never replace canonical cases, with the first eligible scenario run in reversed (`clean-first`) build order.

## What a pass (exit 0) asserts

Exit status `0` certifies **every** property below across **every** repetition of **every** scenario (and `make_check.py` on default runs):

1. **From-scratch consistency**:
   - Every delivered MP4 (`ch1..N.mp4`, `film.mp4`) is decoded for both incremental and isolated clean builds via `ffmpeg -f framemd5 -hash murmur3` (video) and `ffmpeg -f md5` (audio) and compared frame-by-frame / hash-for-hash, along with `film.json`, `sfx.wav`, and raw MP4 byte-for-byte equality under the same toolchain.
   - `bin/film inspect` is **required** (no fallback when judging one tool), run on a copy of the film folder (verifying the original folder snapshot is unchanged), validated for complete schema (chapters `1..N`, non-empty `svg_hashes`, `sound_samples`, 64-hex digests), cross-checked against `ffprobe` (`nb_frames`, `sample_rate=24000`, AAC packet count `ceil(sound_samples / 1024)`), and compared against the clean build.
   - Any scenario meant to change media must change **decoded video or audio** relative to base (not merely `film.json`).
   - Clean and incremental builds run with separate `HOME`, `XDG_*`, and Kokoro voice pools, and one scenario runs in reversed (`clean-first`) order.
2. **Output-derived minimality (Rule 1)** for the chosen `--unit` (default `sentence`):
   - Permitted costly work (`chN speak`, `chN frames`, `chN audio`, `chN file`, `film`) is derived from actual `base` vs `clean` differences (per-frame SVG hashes / decoded video, sound samples, spoken inputs `(text, voice, previous_text)` against prior cached states, and `start_from` vs `clean` delivered files). Nothing is mandatory except matching outputs; no step may run twice.
   - Cheap work (`chN stage`, `draw <id>`, `plan`, `look`, `parse`) is permitted when its inputs changed (early cutoff), and no costly step may run after it if outputs did not change.
   - Under `--unit sentence`, non-cached `chN speak` must emit `"sentences"` (non-empty strictly sorted unique in-bounds `int`s, subset of permitted sentences), and non-cached `chN frames` must emit `"frame_ranges"` or `"segments"` (non-empty sorted non-overlapping in-bounds `[lo, hi)` `int` pairs, optional `unit_frames` in `1..120`, default `60`) drawing at most `len(necessary_frames) + 2 * unit_frames * len(runs)` frames inside `[max(0, lo - unit), min(total, hi + unit))` per contiguous changed run, and `0` frames in unchanged chapters. Absent or malformed records fail.
3. **External (non-self-reported) evidence**:
   - Full folder + `.cache/**` snapshots (`sha256`, `inode`, `mtime_ns`, `size`) before and after every render: every added/modified/deleted output or cache entry must be explained by permitted work, and `times.jsonl` must be strictly append-only.
   - Verifier-owned `ffmpeg` and `film-raster` PATH wrappers log every invocation and probed video frame count and check them against derived permissions and reported steps/ranges. (Seam note: `visually-explain/bin/film:11` prepends `$root/.cache/tools/...` ahead of `PATH`; if present and shadowing wrappers, `check.py` fails with `wrapper_seam_blocked`.)
   - Process-tree CPU seconds (`resource.getrusage(RUSAGE_CHILDREN)` deltas) are bounded on nothing-permitted scenarios relative to the fixture's measured no-op CPU.
   - Offline ElevenLabs scenarios (`k`, `k_r`, `y`) run with a dummy `ELEVENLABS_API_KEY` and a verifier-owned localhost refusing proxy (`HTTPS_PROXY`/`HTTP_PROXY`); any attempted connection or any byte change in `elevenlabs_cache/` is fatal.
4. **Robustness & `make` consistency**:
   - Missing chapter file (`r`) refuses (exits non-zero) without modifying delivered files; mid-build `SIGKILL` (`s`) and two concurrent renders (`t`) end cleanly with outputs equal to clean.
   - `make_check.py` asserts that offline `make` (faking only `writers.{warm,plan,chapter,ask}`) matches an isolated clean `render` of its saved text, an immediate `render` after `make` rebuilds nothing, the 40-char chapter-4 shared-window growth case passes both checks, and with `--against` neither `ch1.mp4` nor `film.mp4` latency regresses by more than 5% and 0.5 s.
5. **Time budgets & process cleanup**:
   - Default `--budget`: 5-chapter scenario `a` (median of 5) `<= 2.0 s`; no-change `l` `<= 1.5 s`; other nothing-permitted scenarios `<= noop + 0.3 s`.
   - Start-of-run 1-minute load average must be `<= 8.0` (`--load-gate`); otherwise the scenario prints `not timed: load N` and counts as **not passed**.
   - Every render runs in its own process group (`start_new_session=True`); delivered outputs snapshotted immediately on exit must not change afterwards, and no process in that group other than the declared `film.words` voice pool may remain alive.
6. **Completeness**: Every repetition is judged independently (only wall and CPU times are aggregated). Any unavailable scenario counts as not passed. Under `--against`, both checkouts must also produce equal outputs.

## What is only printed (diagnostic, non-fatal)

- Legacy hand-written step expectations (printed only as `note:` when they disagree with derived permissions).
- The non-selected minimality column (`s-min` when `--unit chapter`, `ch-min` when `--unit sentence`; both columns are always printed).
- `unobservable` hints (such as missing `"reason"`/`"why"` fields) when not required by the chosen unit.
- `critical_path` stderr summary, `all_wall_seconds`, `all_cpu_seconds`, `wrapper_summary`, and `loadavg` diagnostics.
- Wall time on non-budgeted scenarios (e.g. full-film look change `f` or two-chapter edit `p`), and CPU seconds on scenarios that have permitted costly work.

## What is not tested

- **Unlisted inputs**: no finite black-box suite proves "every possible input and nothing else" — only the tested dependency dimensions (narration, poses, cast drawings, figure SVGs, code blocks, shared screens, looks, titles, fonts, render-source constant, non-render `judge.py`, whitespace no-ops, voice switch, sentence/chapter deletion, kill/concurrency) are certified.
- **Live external services**: no live LLM writer/drawer calls and no paid ElevenLabs API calls are made (`make_check.py` fakes only `writers.*`; ElevenLabs uses kept answers + a refusing localhost proxy).
- **Out-of-band host paths**: a hostile tool writing hidden mutable state outside `HOME`, `XDG_*`, and the film folder (for example into a fixed path under `/tmp`) is not blocked by OS sandboxing.
- **Other subcommands**: `redo`, `sheet`, `still`, `lint`, `score`, and `judge` are not exercised.
- **Nix flake evaluation overhead inside `IN_NIX_SHELL`**: `nix develop .#visually-explain -c true` takes ~6.5 s on a dirty checkout; inside `IN_NIX_SHELL` (or with `--no-nix-wrap`), `check.py` times `visually-explain/bin/film render` directly rather than re-evaluating the flake on every call.
- **Non-Linux `/proc`**: stray process-group scanning reads `/proc/<pid>/{stat,cmdline}` and is Linux-specific.

## Required `times.jsonl` schema for `--unit sentence`

- Omit cached steps or mark `"cached": true` (with no non-empty work list).
- Non-cached `chN speak`: `"sentences": [int, ...]` — non-empty, strictly increasing, unique, in `[0, sentence_count)`.
- Non-cached `chN frames`: `"frame_ranges": [[lo, hi], ...]` (or `"segments"`) — non-empty, sorted, non-overlapping half-open `[lo, hi)` int pairs in `[0, total_frames]`; optional `"unit_frames": int` in `1..120` (default `60`).
