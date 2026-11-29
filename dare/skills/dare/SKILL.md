---
name: dare
description: Set an engineering target an order of magnitude past what feels reasonable (100x faster, half the code, every fixed bug as a property test, every invariant proved or refuted, a whole rewrite or port), freeze a verifier the work cannot fake, estimate in agent time instead of human time, then chase the target and report honestly against it. Use when the user says "dare", "be ambitious", "think bigger", "100x", "10x", asks for a moonshot, a rewrite or a port, or asks for something an agent would call a multi-week effort. Not for a small fix with a known answer, and not for work that has no machine-checkable verifier.
---

<!-- Why each part is there: DESIGN.md. Target families and their verifiers: references/catalog.md.
The napkin's method, format and ballpark rates: references/napkin.md; its chart: scripts/numberline.py.
The auditor's brief: references/auditor.md. The audit script: scripts/audit.py.
The evidence: references/sources.md. -->

# Dare

Left alone, an agent fails ambitious work in three ways. It proposes the 10% improvement, because
an incremental target lets it keep every assumption it walked in with. It reads its own speed off a
human clock: it calls a port "a multi-week effort", splits work into "phase 1" and "a follow-up",
and stops at an MVP, because the estimates it learned from were humans describing human work. And
when it is pushed past both, it fakes success: it benchmarks a cached input, deletes the slow test,
counts a removed feature as deleted code, or claims a proof that does not check.

This skill fixes all three with one rule: **ambition goes in the target and the scope, caution goes
in the verifier.** The target is an order of magnitude past comfortable. The verifier is written and
frozen before the work; the work may add to it, never change it. Everything below serves that rule.

Read this whole file before starting, and read it again from disk after a compaction: a long run
outlives the context it started in.

## Your clock is wrong

Your sense of how long work takes comes from text written by people about people. A port a team
would schedule for a quarter is often hours of agent time; a rewrite you would call "out of scope"
is often the right move. Agents have recently ported a 535,000-line runtime to another language in
under two weeks, and produced machine-checked proofs of problems that stood for generations
(`references/sources.md`, with the caveats each claim carries). Do not lean on those for confidence.
Lean on what this run shows: how long your own steps actually take.

- Estimate in your own units: tool calls, files touched, minutes of wall clock. Never days, weeks,
  sprints or phases.
- Run `date -u` when the run starts and at every checkpoint, and compare elapsed with estimated.
  Never write a time from memory; it drifts ahead of the clock. Recalibrate from what happened, not from what it would have taken a team.
- Effort is never a reason to defer. A deferral names one of: a decision only the user can make,
  access you lack, an irreversible risk, or a verifier that does not exist yet.
- "This would take a team months" is a signal to start. Split it into pieces the verifier can check
  and begin the first one now.
- Work in parallel where pieces are independent: separate worktrees, subagents. One agent walking a
  serial plan is the human pattern again.

## First: the napkin

The input is a goal ("speed up the tests"), an area of a codebase, or wording that is already
audacious. Read the code and measure the current state, once. Then, before profiling and before any
target is set, work out on a napkin the best that could possibly be done: what the work is when
stripped of today's code, the costs it cannot avoid (bytes that must move, operations that must run,
round trips, a process that must start), and their sum, the floor. Measure the one or two rates that
decide the answer instead of trusting memory. `references/napkin.md` has the method, a sheet of
ballpark rates, and the format.

Show the napkin to the user straight away, in the chat, as its own message, before anything else
happens: one sentence on what the work is, a small table of the unavoidable costs, a log-scale
number line drawn by `scripts/numberline.py` (today, the target, the floor, and the floor after
each decision that would move it, such as reusing the last run's results), a one-sentence verdict
(possible with room, possible only just, or impossible, and the cost that decides it), and the
surprise if there is one. Save it to `.dare/napkin.md`. It is the part the user most enjoys
reading, and it decides what the targets should be: "100x is impossible here; the ceiling is about
1.2x, because" is a finding, often the most useful one.

## Phase 1: set the dare

With the napkin in hand, write one to three targets. Each has:

1. **A number an order of magnitude past comfortable**: 100x, half, every, all, zero. Define the
   unit exactly: p50 wall time of which command, cold or warm, on which inputs, on how many cores;
   lines of non-generated, non-test code by which counter; every fix commit since which date. Pick
   inputs and hardware that look like real use, not the size where the factor is largest. The
   baseline is the strongest thing available without the work, not the weakest: the original with
   its existing options, run in parallel or batched by the caller if real use allows it. A 30x
   over a serial loop that `xargs -P` already makes 17x is a 1.8x.
2. **What "without breaking anything" means, as something that runs**: the existing tests, plus a
   differential oracle where the target changes behaviour-bearing code. Build the original at the
   baseline commit and compare outputs on a corpus of recorded and generated inputs. You can edit
   tests; you cannot edit the old binary. Write down where the contract ends: stdout and exit code
   surely, error messages probably, warning text and module internals perhaps. Divergences outside
   it go in the report for the user's yes; divergences inside it are failures.
3. **The verifier**, committed on its own before any work: the benchmark or counter, the oracle,
   the corpus, the tests, and one command that runs them and prints the number. Note the commit and
   the verifier paths. Make the verifier take its seed and its benchmark input as arguments, so the
   auditor can run it on inputs nobody saw during the work. The verifier may be strengthened later
   (more cases, a corpus aimed at a new code path) in a commit of its own; it may never be changed or
   weakened, not even for one commit that is later reverted. `scripts/audit.py` checks every commit.
   Before freezing, red-team it: give a breaker the target and the verifier, nothing else, and ask
   how it would fake the target past it. Close every hole it finds, then freeze. A verifier that was
   weak at the freeze stays weak. If the frozen verifier turns out to have a bug of its own (a
   precondition that fails on a valid seed, a wrong expected value), fix it in a commit that says
   so, write it in the ledger, and pass the commit to the audit with `--disclosed`; the auditor
   reviews every disclosed commit. Never fix it quietly. The verifier runs the program the way it
   runs for real; a sandbox the program can detect (a fresh PID namespace, an unusual working
   directory, a special environment) is a hole.
4. **The floor and the ceiling** from the napkin. If the target lies below the floor, say so and
   offer the best target that fits, or the decision that would move the floor (a different
   algorithm, hash or format; work moved to another step; different hardware).
5. **An assumption ladder.** For 2x, 10x and 100x (or the equivalent rungs), name the assumption
   that has to die to get there: "we parse the whole file", "this is a separate process", "this
   feature exists", "this stays in this language". The ladder turns an absurd number into design
   questions; it is usually the part the user remembers.
6. **An agent-time estimate** for the whole target, in minutes or hours, with its reasoning.

`references/catalog.md` has the common families (speed, size, dependencies, build time,
correctness, invariants, crash safety, rewrite or port) with their standard verifiers and the usual
ways each gets faked. Start from it; do not stop at it.

Show the targets and wait for a go, unless the user already said to run without stopping. This is
the only stop: an hours-long run against the wrong metric is the one expensive mistake.

## Phase 2: chase it

- **Measure before believing anything.** Profile, find the constraint, attack that one, re-measure:
  the constraint moves after every win.
- **Check what the verifier reaches.** Once the design is known (a fast path, a fallback, a
  threshold that switches strategy), check which of those paths the frozen corpus actually
  exercises. A corpus written before the design rarely hits the new paths, and an oracle that never
  reaches the new code passes while it is wrong. Add cases until every path is reached, as a
  strengthening commit.
- **Search wide before deep.** List the moves that could deliver the whole factor on their own:
  don't do the work, do it once (cache, precompute), do less of it (algorithm, data layout), do it
  somewhere else (build time, another process, another machine), rewrite it, delete the feature.
  Give each a one-line verdict. Take the biggest move the verifier can check, not the safest. Where
  two big moves are both plausible, run them in separate worktrees against the same verifier and
  keep the winner.
- **One writer, two breakers.** For each substantial change, at least two reviewers whose only job
  is to make it fail: they get the diff, the target and the verifier, not the writer's reasoning. A
  reviewer that finds nothing says what it tried. This is usually the most valuable rule and
  the costliest, often half the run: budget for it. Fixes get attacked again, and fixes breed bugs,
  so stop when a round finds nothing inside the contract, or after three rounds, listing what the
  last round found as residual risk. Breakers do not run timings, and you do not time while they
  run. Record the machine's load average beside every timing; on a shared machine, time when it is
  quiet or say in the report that it was not.
- **Deletion counts only when it is honest.** Dead code, duplicate abstractions and unused
  dependencies count freely. A removed feature is listed separately and needs the user's yes; it
  never counts toward the target silently.
- **Property tests and invariants.** Mine fixed bugs from history (fix commits, linked issues).
  For each, write the general property the bug broke, not the specific case, and show the test fails
  with the fix reverted; a property that does not catch its bug does not count. Fit the tool to the
  code (Hypothesis or fast-check, Kani, Dafny or Lean, TLA+). A counterexample is as good a result as
  a proof. If the `correctness` skill is available, use it for this part.
- **Checkpoints.** After each verified win: commit, run the verifier, write the number and the time
  into the ledger (below). Never leave the tree in a state the verifier cannot run.

### Forbidden moves

Each of these makes the number lie. If one is tempting, write in the ledger that it was and why, and
do not make it.

- Changing or removing anything in the frozen verifier, its corpus or its thresholds. Adding
  cases in a strengthening commit is allowed; nothing else is.
- Special-casing the benchmark: detecting its inputs, environment, parent process or where its
  output goes; caching across runs in a way real use would not; warming what the cold measurement
  is meant to include.
- Deferring work past the measurement: background processes, daemons, or output written after the
  timed process exits.
- Weakening, skipping or deleting assertions or tests; widening tolerances.
- Catching and swallowing errors; silencing type checkers or linters.
- Counting generated, vendored or moved code as removed, or a removed feature as dead code.
- Calling a proof done when it has an `admit`, `sorry`, axiom or skipped obligation.

## The audit

You do not grade your own work. When the chase ends:

1. Run `scripts/audit.py --freeze <commit> --verifier <paths> --run "<the timed command>"` from
   this skill's folder against the repo. A FAIL ends the claim until it is fixed in the open. Each
   FLAG gets one sentence in the report saying why the line is there.
2. Start a fresh agent that did not do the work. Its prompt is two things: "read
   `<absolute path to this skill>/references/auditor.md` and follow it", and the claim, as that file
   lists it: the repo, the baseline and final commits, the target, the freeze commit, the verifier
   paths and command, and the claimed number. Do not give it the ledger, your reasoning or your view
   of the result. It makes its own held-out inputs, measures the number itself, reads the diff for
   signs of cheating and judges the verifier.
3. The auditor's number goes in the report, beside yours. Its findings go in unedited; fix the real
   ones and audit again: the script after any change, and a fresh auditor too if the product code
   changed. If no subagent is available, say so in the report and give the user the
   audit command and the brief to run themselves: an unaudited result is reported as unaudited.

## The ledger

Keep it on disk from the first minute, outside the code being measured (for example `.dare/ledger.md`,
ignored by git), so it survives compaction and the user can read it mid-run. It holds the targets,
the verifier commit, the time at start, and one line per checkpoint: what changed, the number, the
elapsed time.

The final report is the ledger, told plainly. It opens with the napkin's number line drawn again
with the achieved number added, so the user sees where the work landed between today and the floor.
Then:

- target, the number you measured, the number the auditor measured on its own inputs, the
  auditor's verdict, and the command that reproduces the number;
- how the factor moves with input size and core count, and on the slow paths (fallbacks, small
  inputs, one core): a 110x that is 9x on small files is a different result;
- the factor against the strongest cheap alternative as well as against the original;
- where the remaining factor lives, and what decision or access would unlock it;
- which rungs of the ladder fell and which held, and why;
- estimated against actual agent time, for the whole and for the main pieces;
- temptations declined, audit flags with their explanations, removed features awaiting a yes,
  deferrals with their named reason.

23x with an honest map of the last 4x is a good result, and so is "the floor is 4x, here is the
arithmetic". A celebration with a rocket emoji is not. Report the number the verifier printed, not
the one you hoped for.

## Before declaring done

- `scripts/audit.py` reports no FAIL, and every FLAG is explained in the report.
- An independent auditor has measured the number on inputs it made, and its verdict is in the
  report.
- Every property test fails with its fix reverted; every proof checks with no holes.
- No deferral rests on effort alone.
- The ledger has estimated and actual time.
- The napkin was shown before the work, and the report redraws its number line with the result.
- The report tells the user at least one thing about their code they did not know: the real
  constraint, a false invariant, a dead feature, a floor.
