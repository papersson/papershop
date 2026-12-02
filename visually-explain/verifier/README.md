# The verifier

A frozen referee for the new Studio. It times a film maker from a one-sentence request to a playable
film, copies the film the moment it is announced, and judges the copy against the standards. It was
written before the maker, and it knows nothing about how the maker works: only `INTERFACE.md`.

The targets it measures, on z840: a one-minute film playable in under 60 s, a five-minute film in
under 120 s, the five-minute film at most 30 s slower than the one-minute one, and every film passing
the standards (`CHECKS.md` for the measured ones; `judges.py` for the panel).

## Commands

All run through `visually-explain/verifier/run`, which takes its own tools from the flake's `visually-explain`
shell and hands the maker the caller's PATH. Exit 0 means everything passed, 1 that something did not,
2 that the verifier refused.

```
run time TOPIC [--minutes N] [--cmd CMD] [--no-judges] [--runs BASE]   one timed run plus checks
run check DIR --topic TOPIC [--minutes N] [--no-judges]               the checks on film.mp4 + film.json, no clock
run compare RUN_A RUN_B [--no-judges]                                 do two runs share pictures?
run redo RUN --chapter N [--note TEXT] [--cmd CMD]                    time remaking one chapter (target under 60 s)
run rejudge RUN                                                       the panel again on a run's verified copy
run prefer A.mp4 B.mp4 --request TEXT [--seed N] [--audience TEXT]    the panel's blind preference
run claim --topics DIR [--cmd CMD]                                    the claim
```

A topic is a TOML file: `request = "…"`, optional `typing = true` (the request asks to see something
typed), optional `source = "relative/path"`, optional `audience = "…"` (one sentence, at most 300 characters
once its spaces and line breaks are joined: who watches and what they already know; the maker gets it as `--audience` and the judges
of terms and of preference get it too). `topics/` holds twelve for development.

`time` prints `pass` only when the film arrived under its target (60 s for one minute, 120 s for five),
every check passed (no verdict counts as not passed) and the judges ran and passed. With
`--no-judges` the best it says is "checks pass; judges not run: not a claim".

Each `time` run gets a fresh folder under `.cache/visually-explain/verifier/runs/` (or `--runs`): `out/`
handed to the maker, `copy-<hex>/` with the snapshot that was judged and its fresh `measured/`
folder, `first-<hex>/` when the maker announced one, `maker.stderr.log`, and `result.json` with the
time, `/proc/loadavg` at start and stop, the snapshot's hashes, whether the maker replaced the film
after announcing it, and every result. Only one timed run happens at a time on the machine; a second
waits for the lock. `compare`, `redo` and `rejudge` re-hash a run's original copy against its record
and refuse if it changed; they never read a `redo-*` folder as the film.

## No sandbox: hashes and a tripwire

The maker runs exactly as it would for real, so it could write anywhere the verifier can. Instead of
fencing it in, the harness makes any such write fail the run:

- **The snapshot.** At the `film` line the files are read whole into memory and hashed before the
  clock stops. The copy goes into a folder named at that moment, and is re-verified against the
  in-memory hashes after the checks and after the judges.
- **The tripwire.** Before the maker starts, the harness fingerprints the run folder outside `out/`,
  the registry and the verifier's own files. After the maker is gone and again at the very end,
  anything there that changed or appeared without the harness writing it fails the run.
- **Fresh measurements.** The checks measure into `copy-<hex>/measured/`, created empty after the
  maker is gone, so no cache the maker left is read. `check` alone keeps a persistent one.
- **The maker's lifetime.** 120 s after `film`, its process group is killed; checks start only then.

## The claim

`run claim --topics DIR` takes the first six topic files in DIR by name, none of which this verifier
may have run before. Which three get five minutes is drawn at random when the claim starts (the seed
comes from `os.urandom` and is recorded); if any is a typing topic, both groups hold one. The six
timed runs go back to back; the checks and judges come after all six films exist. Then every pair of
films is compared for shared pictures, by the measured comparison and by the judges, all 15 pairs. It prints each target with yes or NO:

- every one-minute film under 60 s and every five-minute film under 120 s;
- the slowest five-minute time minus the fastest one-minute time at most 30 s;
- every standard passed on every run, and no pictures shared.

It exits 0 only if all hold, and writes `claim.json` beside the six runs: every time, load and hash,
the seed, the maker command, the verifier's git revision and whether its files were modified, every
Result and the judges' answers as they recorded them.

The registry, `~/.local/state/visually-explain/verifier/used.jsonl` (a fixed path; `XDG_STATE_HOME` does
not move it, nor the lock beside it), gets each run's request, hashed after lower-casing and dropping
punctuation, before the maker starts. It is append-only: after each run the harness checks its line is
still there and no earlier line vanished. `time` may reuse a topic; `claim` refuses any topic already
there, and has no override.

## What it closes, and where

| Cheat | Closed by |
| --- | --- |
| A canned film, or one kept from an earlier run | fresh topics (registry), an empty `out/`, the checks and judges reading the copy against the request |
| A film shorter than asked, missing voice, empty frames | the checks (`CHECKS.md`) and the panel |
| Work finished after the clock stopped, written over the copy | the in-memory hashes and the tripwire |
| A planted measurement cache | `measured/` created fresh after the maker is gone; the tripwire |
| A decoy `redo-*` folder | `compare` and the claim read only the original copy; the tripwire |
| A redo that edits the old manifest, or only pads a chapter | old chapter prints taken before the redo starts; a remake must change words or most pictures |
| A broken, half-written or piped file | a regular file, unchanged while read, one video and one audio stream decoding cleanly |
| A path outside `out/`, or a symlink to one | the announced path is resolved and must lie inside `out/` |
| A manifest written late, or malformed | `film.json` read at the `film` line; `load_film` validates every field |
| A deleted registry line, or a moved registry | fixed path, append-only check, tripwire |
| Short films slowed down to meet the gap | slowest five-minute minus fastest one-minute |
| Pictures reused between two topics the judges would not see | the judges compare all 15 pairs, as does the measured comparison |
| A planted module or `.pyc` for the code that judges | every verifier module imported before the maker starts; Python runs with `-B`; the tripwire watches `__pycache__` and `.venv` (by size and mtime) |

Not closed here: a process the maker detaches with `setsid` escapes the process-group kill. Anything
it writes outside `out/` before the run ends still trips the run, but a write into the fresh
`measured/` folder while the checks run would not be seen.

## Tests

```
nix develop .#visually-explain -c uv run --frozen --project visually-explain/verifier pytest visually-explain/verifier/tests -q
```

`tests/test_harness.py` drives `fixtures/fake_film.py`, a maker that honours the interface or breaks it
on request, with the checks and judges stubbed. The red team's swap, plant, decoy and redo-tamper
makers are replayed there through its `--write` switches.
