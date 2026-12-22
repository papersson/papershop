# Target families

Each family gives the dare as a user would say it, the unit to pin down, the verifier, the
assumption that usually has to die first, and the ways it usually gets faked. Use only the relevant
section. For an unfamiliar target, work out what a false win would look like before fixing the metric.

## Speed: "make it 100x faster"

- Unit: wall time of one named command (p50 over repeated runs, and p99 when it is user-facing),
  cold or warm stated, on a named corpus. Or throughput as a ratio of totals.
- Verifier: a harness that runs the command N times and prints the statistic; the test suite; a
  differential oracle comparing outputs with the baseline build on the corpus and on a held-out
  corpus generated after the freeze. Make it hard to fool:
  - The benchmark input is an argument, and the audit runs it on inputs generated afterwards. A
    benchmark pinned to one file (by path or hash) lets a program that recognizes the file and
    prints a stored answer pass.
  - Time the first run in a fresh home and temp directory as well as the warm runs. Warmup runs
    hide a cache that persists between runs.
  - Wait for the whole process tree, not just the direct child (a process group or session), so
    work handed to a detached process is timed.
  - Record CPU time beside wall time and the core count. A wall-time win from parallelism is real,
    but it is a different claim from a CPU-time win, and the report says which.
  - Make sure the oracle's corpus reaches every path the new code takes, including the large
    inputs that switch on parallel or fast paths.
  - Run the program as it runs for real. A sandbox it can detect (it is PID 1, the working
    directory is unusual) lets a program behave one way under the verifier and another outside.
  - Measure the strongest cheap alternative too: the original run in parallel or batched by its
    caller. Startup-dominated workloads often get most of the factor from that alone.
- Floor: bytes in and out at memory or disk bandwidth, process or runtime startup, round trips at
  network latency, the irreducible computation. State which costs the contract requires. Startup may
  dominate a short command yet disappear if the caller can keep a process alive.
- First assumption to die: usually "it must do this work at all", then "it must do it per request",
  then "it must be written this way" (data layout, language, process boundary).
- Usual fakes: caching results across benchmark runs keyed on the input file, detecting the
  benchmark's input, measuring warm when the target is cold, timing a different command, dropping
  output that the oracle does not compare.

## Size: "delete half the codebase without breaking anything"

- Unit: lines of non-generated, non-vendored, non-test code, counted by a named tool (`scc`,
  `tokei`, `cloc`) with the exclusions written into the verifier.
- Verifier: the counter with its exclusions; the test suite; the differential oracle over the
  public surface (CLI outputs, API responses, rendered pages).
- First assumption to die: "every abstraction here earns its keep", then "every feature here is
  used", then "this needs its own implementation" (a library or the platform already does it).
- Usual fakes: moving code into a generated or excluded directory, minifying, joining lines,
  removing a feature and calling it dead code, deleting tests to reduce the count.
- Removed features are listed separately and need the user's yes.

## Dependencies: "zero runtime dependencies"

- Unit: entries in the runtime lockfile, or transitive packages in the shipped artifact.
- Verifier: the lockfile count; the test suite; the differential oracle; a size and licence check
  of the artifact.
- First assumption to die: "we need the whole library for the one function we call".
- Usual fakes: vendoring the dependency's source and calling it ours, moving it to dev
  dependencies while still importing it at runtime.

## Build and CI time: "cold build in under a second", "CI in one minute"

- Unit: wall time of the build from a clean clone in a clean container, or of the CI run.
- Verifier: the clean-container command; the artifact compared byte for byte, or by its test suite
  and a differential oracle when bytes legitimately change.
- First assumption to die: "every step runs every time", then "steps run one after another".
- Usual fakes: a warm cache counted as cold, skipping steps that matter on other branches.

## Correctness: "turn every bug we've ever fixed into a property test"

- Unit: fix commits (and linked issues) since a named date; the count with a property that catches
  them.
- Verifier: for each property, revert its fix in a scratch worktree and show the property fails;
  restore and show it passes. Mutation testing on the code the properties cover.
- First assumption to die: "tests are examples". Each bug is a symptom of a rule nobody wrote down.
- Usual fakes: a test that encodes the one failing input, a property too weak to fail on the
  revert, counting commits that were not bug fixes.
- The `correctness` skill, where installed, does this part in depth.

## Invariants: "find all implicit invariants, prove them or find counterexamples"

- Unit: invariants stated, each marked proved (by which tool), refuted (with a minimal
  counterexample), or checked by property tests only.
- Verifier: the proof checker with no `sorry`, `admit`, unproven axiom or skipped obligation; the
  counterexample replaying as a failing test.
- Tool fit: Hypothesis or fast-check for runtime properties, Kani or Prusti for Rust, Dafny or Lean
  where proof is realistic, TLA+ or similar for protocols and concurrency.
- First assumption to die: "the comments and names say what the code guarantees".
- Usual fakes: proving a model that does not match the code, assuming the conclusion as an axiom,
  quietly weakening the stated invariant until it holds.

## Crash safety: "survive kill -9 at any instruction"

- Unit: crash points exercised and the invariant checked after each recovery.
- Verifier: a harness that kills the process at many points (or injects fsync and power-loss faults)
  and checks stored data against the invariant after restart.
- First assumption to die: "writes reach the disk in the order we issue them".
- The `correctness` skill covers fault workloads and power loss.

## Rewrite or port: "rewrite this module in Rust", "port the runtime"

- Unit: the share of the original's tests passing against the new implementation, plus the
  differential oracle's agreement rate on a corpus; a speed or memory target if that is the point.
- Verifier: the original test suite run against the new code without edits, and the old
  implementation as the oracle. Tests in a language-neutral form (CLI, HTTP, a test runner in a third
  language) make this much easier; build that harness first when it does not exist.
- Method that has worked at scale: many writers in parallel, each change attacked by at least two
  reviewers whose only job is to make it fail (the Bun port, `sources.md`).
- First assumption to die: "a rewrite is a quarter of work".
- Usual fakes: editing the tests to match the new behaviour, porting the tests along with the code
  and so losing the oracle, stubbing the paths the corpus does not reach.

## Quality under a speed target

- Define when the user can act on a correct result. Time the entire wait, including work
  moved to a different step. Report the component timing separately if useful.
- Pin objective checks for fidelity and a review procedure for the remaining judgement.
  For example, a thumbnail generator must preserve orientation and aspect ratio. To judge
  cropping, ask a blinded reviewer which subject they can identify at the actual display size.
- Hold out awkward examples. A faster crop that cuts the subject out fails even if the
  aspect ratio and every timestamp are correct. Leave missing review explicit.
