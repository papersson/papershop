# Moonshot

Put ambition in the target and caution in the verifier. Read this file before
implementation. Paths start at the skill root. After a context reset reread
the skill, this file and the ledger.

## Establish the opportunity

Start a ledger outside the code being measured, for example an ignored
`.dare/ledger.md`. Record the original commit, UTC start, targets, estimates,
verifier commit, paths and commands as you go. Read the clock at each checkpoint.
Record elapsed time, the change and its result. Keep the verifier runnable.

Read the code and measure today once. Before profiling or choosing a quantitative
target, follow `references/napkin.md`. Show the napkin as the first substantive
result and save it alongside the ledger. Trace disputed premises with
`references/limits.md`. For qualitative work show a concrete example and how a
reviewer could tell the difference.

What assumption must change for 2×, 10× and 100×, or the equivalent steps?
A 2× improvement might require skipping unchanged files, 10× eliminating a
process per file, 100× eliminating the scan. Use the actual workload. When a
hard bound rules out the goal, show the arithmetic, the best defensible alternative
and which decision could move the bound. Keep the original target visible.

Look for moves that could deliver the whole gain. Eliminate work, do it once,
change the algorithm or representation, move it to a different stage, replace
a layer. Give each plausible move a short verdict. Use `references/ideal.md`
if these all inherit the same assumption. Include the strongest cheap alternative
and the costs of migration and upkeep.

Resolve the uncertainty most likely to change the decision first. Predict what
would disprove the idea. If useful and permitted, test it on a disposable copy.
Preserve the original baseline. Keep experiments out of the measured implementation
until the checks are frozen. A promising prototype still needs to ship and pass.

## Set the target

Choose one to three targets beyond comfortable. Consult the relevant section
of `references/catalog.md`. Show the user the targets, assumptions, checks and
estimated effort. Resolve any consequential open choice before a long run.
Continue when the user has already authorized the goal and its trade-offs.

- Define success precisely. State the command, metric, input distribution, hardware,
  concurrency and cold or warm conditions. Use representative inputs. Compare
  against the original and the strongest option already available, including
  batching or parallel use where allowed. A 30× gain over a serial loop is only
  about 1.8× over an available 17× parallel baseline.
- State the contract, including what happens on failure. Build the original at
  the baseline commit. Preserve that build and its tests. For changed code compare
  outputs against it on recorded and generated inputs. For intended differences,
  derive expectations independently from the new requirements. A mismatch inside
  the contract fails. Disclose other differences for the user's judgement.
- For qualitative work, freeze examples, observable requirements and a comparison
  procedure. Test the objective requirements. Get independent judgement on fresh
  examples and say what remains unjudged. Avoid speed or quality ratios without
  a meaningful reproducible measure.
- Estimate in files, tool calls and elapsed minutes or hours. Use a representative
  unit of work including review. Recalibrate at checkpoints. An inherited estimate
  in human weeks is a reason to check, never grounds for deferral. Name the actual
  obstacle, such as access, a missing verifier, a user decision or irreversible risk.

## Freeze the verifier before changing the product

Provide one command that runs the checks and prints the result. Include the tests,
benchmark or counter, corpus and independent source of expected outputs. Accept
a seed and input as arguments so the auditor can choose unseen cases. Run the
program as in real use. A special environment, working directory or PID namespace
that gives the test away is a weakness.

Give a fresh reviewer only the target and verifier. Ask how to fake a win. Close
the holes and demonstrate that a known violation fails. Commit the verifier alone.
Freeze the thresholds too. Every subsequent commit must preserve these checks,
even on merged branches. Adding cases in a separate strengthening commit is allowed.
For a genuine verifier bug, disclose the error and its effect in the ledger, fix
it in a dedicated commit, rerun affected measurements and flag that commit for audit.

## Implement and challenge

- Profile, change the limiting part and measure again. Compare competing approaches
  in isolated copies against the same checks when worth doing. Use parallel work
  when permitted and independent. Keep reviewers and other heavy work away from
  timings. Record load alongside timings and disclose noise.
- Check whether the corpus actually exercises new paths. Add cases for fast and
  fallback paths, boundaries and unusual inputs. For properties mined from fixed
  bugs, show that reverting each fix breaks its property. Replay counterexamples
  and check proofs mechanically. Use the correctness skill when available for
  stateful and property tests.
- For each substantial change give two independent reviewers the diff, target
  and verifier without the author's reasoning. Ask each to make the change fail
  and report what they tried. Recheck fixes. Stop review after a clean round or
  three rounds, listing residual risks. An unresolved contract failure still fails.
- Commit each verified improvement, rerun the verifier and update the ledger.
  Continue through integration and verification.

### Reject false wins

Record tempting shortcuts and why you declined them. Never detect benchmark inputs,
names, callers or output destinations. Never warm a cold test, reuse results across
runs when real use cannot, defer work past the timer or omit background work.
Never silence errors, type checks or lint, weaken assertions, widen tolerances,
skip tests or claim a proof with holes or new unproved assumptions. Moved,
vendored and generated code never counts as deletion. List removed features
separately and get the user's agreement.

## Audit

1. Run `python3 <skill>/scripts/audit.py --repo <repo> --freeze <commit> --verifier <paths>`
   with repository-relative paths. For timing add `--run "<timed command>"`.
   Give all disclosed hashes after one `--disclosed`. A FAIL blocks the claim.
   Explain every FLAG. Review additions too. An added early return can disable
   a test without deleting a line.
2. Give a fresh independent agent the absolute path to `references/auditor.md`
   and only the claim specified there, including disclosed fixes. Withhold the
   ledger and your reasoning. It reviews the history and verifier and measures
   on inputs it creates. Include its findings unedited. Fix real issues, rerun
   the script after any change and get a new audit after product or verifier edits.
3. If a capability is unavailable or disallowed, do the feasible checks and name
   each gap. Without Git, preserve snapshots and compare at each checkpoint.
   Without delegates, challenge the verifier and changes in separate passes
   yourself. Without Python 3 or Bash, document missing script or timing checks.
   If a required audit step is missing, label the result **unaudited** and supply
   the command and review brief. Self-review never counts as independent.

## Report

Lead with the discovery and revisit the opening estimate. Redraw any number line
with the achieved result. Include the target, original and strongest cheap baseline,
your result, the auditor's result and verdict, and the reproduction command.
Show variation with input size, core count and slow paths where relevant.
Explain which assumptions fell, what still limits the result and which choice
could change it. Compare estimated and elapsed time overall and by major step.
Include audit findings, limitations, declined shortcuts, feature changes and
any deferrals with reasons. Link the ledger for detail.

A verified 23× with a clear account of the missing factor is a useful result.
Report exactly what the checks support, even when the most useful finding is
that the request is impossible under the current contract.
