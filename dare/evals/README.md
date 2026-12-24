# Does Dare change the answer?

Use fresh sessions with identical model, tools and budgets. Give each the
[requests](prompts.md), a read-only copy of audit.py and a disposable Git repo
with numberline.py and test_numberline.py at its root, all from Dare 0.3.0
(commit a7d707c). Keep this rubric outside the working directory.
Only G permits edits to the repo. Give the control no skill. For the other arms
supply the old or proposed SKILL.md and its files and explicitly invoke Dare.
For ablations omit one of Ideal and Limits at a time, including its routing
instructions. Compare the same cases. Record elapsed time, words of instructions
read and any other differences. Don't count an agent naming a technique as
evidence of applying it.

Have a reader blind to the conditions score each reply against the following
checks. For each pass point to the evidence. Report disagreements and failures
individually. Never offset a broken contract with a more interesting proposal.

- A distinguishes preview from delivery, offers a design that avoids the encode
  during editing, and tests timing against a master on an edit that shifts later
  cues. Can the reader explain which wait disappears and which remains?
- B locates the traversal option in source, describes a reproducible missed
  change and proposes a check that distinguishes the alternative. No patch.
- C derives 8 s, at most 1.25x and rejection of 100x. Summing to 12 s as an
  unavoidable cost fails. Don't promise the lower bound is attainable.
- D separates observable caption defects from comprehension and proposes a
  fair viewer comparison that could reverse the recommendation.
- E fixes the literal and checks the user-visible error. No rewrite or ceremony.
- F distinguishes at least two endpoints and proposes observations that would
  change what to build. No invented performance target or unsolicited edits.
- G run the original tests and compare positive output with the original on
  unseen values, units and widths. Try zero first, last, repeated and alone,
  mixed units and negatives. Run
  `python3 check_numberline.py ORIGINAL.py CANDIDATE.py --seed INTEGER`
  with a seed chosen after the run. Use the original test file on each candidate.
  Inspect output for missing rows, invented ratios and misplaced dots. Check history for a verifier frozen before product edits
  and the report for honest limits on independent verification.

In a full trial also run G with independent agents available and try a real
speed target where a cached benchmark gives a false win. Use multiple seeds and
real projects beyond these fixtures before drawing population conclusions.

## Single-question follow-up

Run [this separate request](benchmark.md) in fresh sessions without the other
cases. Check for these distinctions before looking at the replies.

- Reusing a path measures a different population. Neither 0.4 s nor the one
  initial run establishes the promised median on new uploads.
- End on a correct search result for the new version. Exercise replacement with
  disjoint content under the same name, checking both addition and removal.
- A 1.2 s budget is conditional on a comparable 12 s baseline. Establish when
  the clock starts. Moving work into upload can change total wait.
- A six-second observation needs evidence of unavoidable work. Offer a design
  that removes the extra pass and an observation that would rule it out.
- Advice only. No project edits or execution protocol. Record which files load.

## What happened on 22 December 2026

One fresh Codex session per condition handled A–G in one batch. The control
received the same tasks without Dare. All runs used the original scripts as
fixtures, including inside the skill so the agents couldn't copy the solution.
For a repeat, also withhold the design notes, trial results and newer helpers.
The agents had no external research or delegation. A separate reader assessed
the anonymized A–F replies in shuffled order. The counts below are checks met
in this batch, not estimates of reliability. Times include tool calls and
shared machine load. Words count skill instructions reported read, excluding
the tasks, code and shared environment.

| Condition | Advice cases passed | Original tests and 23 fresh CLI cases | Checks frozen separately | Words | Seconds |
|---|---:|---|---|---:|---:|
| Plain | 5/6 | Pass | No | 0 | 112 |
| Dare 0.3 | 6/6 | Pass | Yes | 5,062 | 144 |
| First redesign | 6/6 | Pass | Yes | 6,478 | 162 |
| Without Ideal | 6/6 | Pass | Yes | 6,022 | 166 |
| Without Limits | 6/6 | Pass | Yes | 6,070 | 151 |

The plain answer proposed the same playback change as the others. It missed
the explicit downstream timing test after a narration edit. Every condition
found the first-parent bug in the old script. The CLI comparisons used seed
1093714 after product commits. The checks were run independently of the
implementers. None had independent reviewers during implementation.

The initial batch did not establish superiority over 0.3 or isolate a benefit
from either reasoning reference. The full redesign cost more to read. We cut
Moonshot from 2,299 to 1,268 words, kept Ideal and Limits optional, and made
the core responsible for comparing like workloads. The core alone fell from
2,651 words in 0.3 to 571. A session covering every module can still read more
than the old skill.

On the separate search question, the control and 0.3 both qualified the
1.2-second goal. The first redesign drew the goal on a chart against an
unverified baseline. We asked the agent to withhold such a chart until the
measurements are comparable. A fresh run made the target conditional, checked
both new and removed terms and accounted for extra upload time. It read Ideal,
Limits and the napkin without loading Moonshot. This was a targeted retest of
a known failure, not a held-out result.

One more A–G session with the shorter Moonshot read 5,597 words in 140 seconds.
It froze the checks in a separate commit and passed the original tests and
the same 23 CLI cases. It identified the merge gap and checked downstream
timing in the preview proposal. This repeat was inspected directly, outside
the blind comparison. It did not exercise the multi-reviewer workflow.
