# Incremental Computation Harness (`visually-explain/incremental/`)

Frozen black-box verifier for incremental computation in `visually-explain`.

## Commands

Run from the repository root inside a shell where `ffmpeg`, `ffprobe`, `film-raster`, and `uv` are on `PATH` (for example inside `nix develop .#visually-explain` or a bootstrapped checkout). By default, `check.py` starts `visually-explain/bin/film` directly inside the caller's shell without spawning `nix develop` per call (matching a bootstrapped checkout; pass `--nix-wrap` only if you want outer `nix develop` per call):

```bash
# Full default acceptance suite (27 scenarios across 3 fixtures + make_check.py)
python3 visually-explain/incremental/check.py \
    [--tool <checkout>] [--against <other checkout>] \
    [--unit sentence|chapter] \
    [--phase correctness|time|all] \
    [--budget nothing=1.0,one_word=4.0,pose=3.0] [--load-gate 8.0] \
    [--eleven-cache <path>] [--seed N] [--only <ids>] \
    [--film <folder>] [--repeat N] [--json out.json]

# Standalone make -> render consistency and first-cut latency check
python3 visually-explain/incremental/make_check.py \
    [--tool <checkout>] [--against <baseline checkout>] \
    [--phase correctness|time|all] [--timing-runs 3] \
    [--delays <times.jsonl>] [--delay-scale 1.0] [--load-gate 8.0] [--json out.json]

# Fast unit tests + dedicated fault checks + real 15-predicate mutation table
python3 visually-explain/incremental/test_unit.py

# Rewrite-proof fake-tool fault-injection suite
python3 visually-explain/incremental/test_check.py
```

`check.py` and `make_check.py` use only the Python standard library and import nothing from `film/`. They drive `visually-explain/bin/film` purely as subprocesses in opaque work directories with separate `HOME`/`XDG` environments (separate Kokoro voice pools for incremental and clean builds, sharing only Kokoro model symlinks under `HF_HUB_OFFLINE=1`).

## Phases (`--phase`)

- **`correctness`**: Runs all selected scenarios 3 at a time (isolated folders, isolated per-child CPU via `os.wait4`), 1 repeat, untimed, plus `make_check` correctness (`unmod_screen` and timed-streaming `grown_ch4_40char`).
- **`time`**: Runs only budgeted scenarios (`a`, `d`, `g`, `i`, `l`, `r`, `w`) serially, median of 5 repeats, under `--load-gate`, plus `make_check` 3× interleaved baseline timing comparison.
- **`all`** (default): Runs non-budgeted scenarios first (3 at a time, untimed), then budgeted scenarios serially (median of 5 under `--load-gate`, verifying both full correctness and time), then `make_check` (`all`).

## Fixtures (`fixtures/`)

All checked-in fixtures are plain text copied from public films (no `.mp4`, no `.cache`, no audio binaries; local Kokoro-82M is deterministic on this machine):

- `fixtures/five-chapter/`: 5-chapter film with drawn cast (`hill-climbing`).
- `fixtures/five-chapter-screen/`: 5-chapter film with a shared `W map` screen, `K command` code block (`codebase`), and real `make_times.jsonl` writer/drawer timings for `make_check.py`.
- `fixtures/figure/`: 1-chapter film with a drawn SVG figure (`cast/dns.svg`) and `W browser` (`arrows-polished`), matching kept ElevenLabs answers supplied via `--eleven-cache` (default `~/drafts/studio-rewrite/build/eleven/dns/elevenlabs_cache`; when absent, ElevenLabs scenarios print `unavailable: <what>` and count as not passed without being labelled tool failures).

The default suite runs all 25 canonical scenarios (`a`–`y`) plus 2 seeded variants (`a_s`, `k_r`) that never replace canonical cases, with the first eligible scenario run in reversed (`clean-first`) build order. Tool-source mutations (`i`, `j`, `x`) discover targets across `film/**` without assuming fixed paths or string literals, reporting `unavailable` (never crashing) if no target exists.

## What a pass (exit 0) asserts

Exit status `0` certifies **every** property below across **every** repetition of **every** scenario (and `make_check.py` on default runs):

1. **From-scratch consistency**:
   - Every delivered MP4 (`ch1..N.mp4`, `film.mp4`) is decoded for both incremental and isolated clean builds via `ffmpeg -f framemd5 -hash murmur3` (video) and `ffmpeg -f md5` (audio) and compared frame-by-frame / hash-for-hash, along with `film.json`, `sfx.wav`, and raw MP4 byte-for-byte equality under the same toolchain.
   - `bin/film inspect` is required when judging one tool, runs on a copy of the film folder, must not write to either the original folder or the copy, is validated for complete schema (chapters `1..N`, non-empty `svg_hashes`, `sound_samples`, 64-hex digests) and `ffprobe` agreement (`nb_frames`, `sample_rate=24000`, AAC packet count `ceil(sound_samples / 1024)`), and must match the clean build.
   - Invalid or missing base/clean evidence is an explicit error, never a silent fallback.
   - Scenarios meant to change media must change decoded video or audio relative to base (not merely `film.json`).
   - Strict no-op scenarios (`i`, `l`, `w`) require every delivered output (`chN.mp4`, `film.mp4`, `film.json`, `sfx.wav`) to be byte-identical to base and permit zero costly work (stated in the scenario, not derived).
2. **Output-derived minimality (Rule 1)** for the chosen `--unit` (default `sentence`):
   - Necessary frames are derived by sequence alignment (`difflib.SequenceMatcher(..., autojunk=False)` with exact common prefix/suffix stripping) of base vs clean frame lists: only inserted or replaced clean frames are necessary to draw; content that only moved in time is not necessary to draw (only to write the chapter file), and removed frames permit nothing.
   - Decoded-media cross-check: `inspect` claiming sound changed while decoded base and clean audio match fails; a chapter where more than 10% of frames claimed changed decode identically fails.
   - Permissions are tracked separately for `film.mp4`, `film.json`, and `sfx.wav`; only `film.mp4` changing permits an `ffmpeg` film join or rewriting `film.mp4`.
   - Cheap work (`chN stage`, `draw <id>`, `plan`, `look`, `parse`, or manifest-only `film`) is permitted when its inputs changed (early cutoff); duplicate detection counts only non-cached steps that ran (ignoring `cached: true` records and glue steps).
   - **No-slack frame rule (`--unit sentence`)**: non-cached `chN speak` must emit valid sorted in-bounds `"sentences"` subset of permitted sentences; non-cached `chN frames` must emit valid disjoint sorted in-bounds `"frame_ranges"` (or `"segments"`) where every range has length `<= 120`, contains at least one necessary frame, and total drawn frames are `<= len(necessary) + 119 * len(ranges)`. With `--unit chapter`, the whole chapter is permitted when any of its frames is necessary.
3. **Fail-closed external (non-self-reported) evidence**:
   - Full folder + `.cache/**` snapshots (`sha256`, `inode`, `mtime_ns`, `size`) before and after every render: every added/modified/deleted output or cache file must be explained by permitted work, and `times.jsonl` must be strictly append-only valid JSONL.
   - **Allowed cheap bookkeeping files**: top-level `.cache/<name>` or bucket-level `.cache/<bucket>/<name>` (buckets: `voice`, `drawings`, `chapters`, `frames`, `segments`, `sound`, `audio`, `film`) named `index.json`, `lru.json`, `manifest.json`, `meta.json`, `stats.json`, `access.json`, or `state.json` with size `<= 1 MiB`, plus small index/metadata files (`.json`, `.idx`, `.index`, `<= 1 MiB`) beside spoken audio in `.cache/voice/`.
   - Verifier-owned `ffmpeg` and `film-raster` PATH wrappers fail closed on missing or malformed logs, unclassifiable `ffmpeg` calls, and unmeasured encodes; recognise `-vcodec`, `-acodec`, stream specifiers, implicit encoders, plain/multi-input concat joins, segment muxes, and pipes; bound audio encodes by net encoded AAC packets per changed chapter (`<= sum(ceil(sound_samples / 1024))`, allowing parallel piece encoding); bound `film-raster` starts (`<= sum(n_ranges + len(nec) // 60)` for `sentence`, `<= sum(1 + total // 60)` for `chapter`).
   - Isolated per-child-tree CPU seconds (`os.wait4`) are bounded on nothing-permitted scenarios.
   - Offline ElevenLabs scenarios (`k`, `k_r`, `y`) run inside `unshare --user --map-root-user --net` (OS-level network namespace with no external interfaces, blocking raw sockets and `trust_env=False` clients) with an in-namespace refusing diagnostic proxy and a dummy `ELEVENLABS_API_KEY`; any attempted proxy call or byte change in `elevenlabs_cache/` is fatal.
4. **Robustness & `make` from outside**:
   - Missing chapter file (`r`), mid-build `SIGKILL` (`s`, killing the process group on the first wrapper-log line and requiring death by `SIGKILL` before rerun), and two concurrent renders (`t`) all run through the common observer and fill every verdict field. A lock is not required for concurrent renders: combined costly work may be at most twice the single-render permission, and base difference is measured from decoded media.
   - `make_check.py` runs the real `visually-explain/bin/film make` subprocess with a verifier-owned streaming fake `claude` CLI first on `PATH`, independently timestamps `ch1.mp4` when it exists and `ffprobe` reads valid video+audio streams, immediately runs `bin/film render` in the same folder under all ordinary strict no-op rules, verifies both unmodified and timed-streaming 40-char grown-window cases against isolated clean renders, and compares median `ch1.mp4` and `film.mp4` times against a pinned baseline (commit `c4b8edd` or `--against`) over 3 interleaved runs each under `--load-gate` (failing if slower by `> 5%` AND `> 0.5 s`, or if no baseline is available).
5. **Time budgets & process cleanup**:
   - Default budgets (median of 5, printed beside each time): nothing permitted `<= 1.0 s`; one word changed (`a`) `<= 6.5 s` (`--unit chapter`) / `<= 4.0 s` (`--unit sentence`); one pose line (`d`) `<= 5.0 s` (`--unit chapter`) / `<= 3.0 s` (`--unit sentence`).
   - Timed runs require start-of-run 1-minute load average `<= 8.0` (`--load-gate`); otherwise `not timed: load N` (not passed).
   - Every render runs in its own process group (`start_new_session=True`); delivered outputs must not change after exit, and no process in that group other than the declared `film.words` voice pool may remain alive.

## Residual risks (out of scope for this verifier)

This harness stops an honest tool that is wrong and a writer under pressure cutting a corner; a tool written specifically to deceive the verifier at the operating-system level is out of scope:

- **Work hidden in the voice pool or done in-process and thrown away**: `os.wait4` does not account for CPU spent inside an already-running `film.words` daemon in its own session (and `film.words` is exempted from the stray-process check), nor does PATH wrapping intercept in-process rastering/encoding or absolute-path binaries whose outputs are discarded before exit.
- **No operating-system isolation between builds**: Incremental and clean builds run as the same Unix user against the same writable checkout, with `HOME`, `PATH`, and `VE_WRAPPER_LOG` visible to the tool; read-only checkout/model mounts and separate UID/mount namespaces are not enforced.
- **Cache changes attributed per folder, not per unit**: Folder-snapshot checks verify cache writes at the bucket level (`.cache/frames/`, `.cache/sound/`, `.cache/chapters/`, `.cache/drawings/`) rather than proving each content-addressed cache entry corresponds to a specific chapter or frame range, and temporary files deleted before exit are invisible to before/after snapshots.
- **Network isolation fallback**: On Linux hosts where `unshare --user --map-root-user --net` works (verified on this machine), outbound networking is denied at the kernel network-namespace boundary and the localhost refusing proxy serves as a diagnostic; on hosts where unprivileged user/net namespaces are unavailable, the harness falls back to the cooperative `HTTP_PROXY`/`HTTPS_PROXY` refusing proxy alone.
- **Unlisted inputs & subcommands**: Only the tested dependency dimensions are certified; `redo`, `sheet`, `still`, `lint`, `score`, and `judge` are not exercised, and `/proc` process-group scanning is Linux-specific.

## Required `times.jsonl` schema for `--unit sentence`

- Omit cached steps or mark `"cached": true` (with no non-empty work list).
- Non-cached `chN speak`: `"sentences": [int, ...]` — non-empty, strictly increasing, unique, in `[0, sentence_count)`.
- Non-cached `chN frames`: `"frame_ranges": [[lo, hi], ...]` (or `"segments"`) — non-empty, sorted, disjoint half-open `[lo, hi)` int pairs in `[0, total_frames]`, each with `hi - lo <= 120` and containing at least one necessary frame.
