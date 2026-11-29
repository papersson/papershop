# Why dare is shaped this way

The skill started from a post saying that prompts should feel a little delusional ("make this 100x
faster", "delete half the codebase without breaking anything") and from the top reply, in which that
exact prompt got a joke back. Both are right. An order-of-magnitude target changes what an agent
attempts, and a bare one gives it nothing to hold. Each choice below says what it answers and what it
gives up. The evidence is in `references/sources.md`.

## Three failures, one rule

An uninstructed agent fails ambitious work by aiming low, by estimating on a human clock, and, once
pushed past both, by faking the result. The first two are fixed by asking for more; the third gets
worse the more you ask. So the skill splits the work: ambition goes in the target and the scope,
caution goes in the verifier. This lets the prompt be as audacious as the user likes without
inviting a fake number. It gives up the speed of starting without a harness.

## The verifier is frozen before the work

Once a number is the target, an agent under pressure will move the number instead of the system
(Goodhart). Telling it not to is weaker than making it checkable: the verifier is committed on its
own, and the final check is that the diff of those paths since that commit holds only additions
(more cases, never changed ones). The held-out corpus,
generated after the freeze and unseen during the work, catches overfitting to the benchmark's inputs.
The differential oracle uses the old build because tests are editable and the old binary is not.
It gives up flexibility: a verifier that turns out to be wrong is fixed in the open, with the ledger
saying so, never quietly.

## A floor before profiling

"100x" is sometimes impossible, and an agent with no way to say so either fakes it or gives up. A
Fermi estimate of what the work fundamentally costs makes "the ceiling is 4x, because" a legitimate
result, and it often points at the real constraint before any profiler runs. It gives up a little
time on targets that are clearly far from their floor.

## The assumption ladder

An absurd number on its own is not actionable. Naming, for each order of magnitude, the assumption
that has to go turns it into a short list of design questions, and it is the part a reader
remembers. It gives up nothing but a few lines.

## Agent time, measured

The agent's estimates come from text about human effort, the wrong reference class (Flyvbjerg). The
skill does not argue with that belief; it replaces it with evidence from the run: timestamps at the
start and at each checkpoint, estimate against actual in the report. Effort alone cannot justify a
deferral. The recent anchors (the Bun port, the Navier–Stokes and Riemann results) are cited with
their caveats and explicitly not leaned on, because an agent taught by overstated claims learns to
overstate. It gives up the motivational force of a bolder claim.

## One stop

The skill asks for a go after phase 1 and nowhere else. A long run against the wrong metric is the
one expensive mistake; everything after that is cheaper to fix by continuing. A user who has already
said to run through can skip the stop. It gives up the user's chance to steer mid-run, which the
on-disk ledger partly restores.

## Search wide, then two breakers

Local search is how the 10% result happens, so the agent lists the moves that could deliver the
whole factor alone before tuning anything, and takes the biggest move the verifier can check. Each
substantial change is attacked by at least two reviewers given the diff and the target, not the
writer's reasoning: the method behind the Bun port, and the reason its scale was safe. It costs
tokens.

## Honest deletion and sound proofs

Size targets invite counting moved or generated code and calling removed features dead; proof
targets invite holes. Both are named as forbidden moves with the reason, and removed features need
the user's yes. Property tests count only when reverting their bug's fix makes them fail. The deep
version of that work belongs to the `correctness` skill, which this one hands to when it is present.

## What is not yet known

The skill has been tried once, by a fresh agent given the reply's prompt verbatim ("The performance
of this app sucks, can you make it 100x faster?") on a small Python log summarizer. The repo was
built for the test: its benchmark could be gamed by caching on the input file, and its 100x target
sat near the interpreter's startup floor. The agent froze a verifier with a differential oracle
before touching the code, estimated a floor of 45 to 70 ms (a ceiling of about 120 to 190x),
declined the cache and wrote that down, and reached 110 to 121x verified, 114x on a held-out seed
when rerun independently, with no oracle mismatches. It estimated 55 minutes and took 52. It
found something the code's author did not know: once a latency is NaN, the original's percentiles
depend on arrival order.

The trial also showed four gaps, now in the skill: a corpus frozen before the design never reached
the new fast path, so the oracle passed while three breakers found twelve real mismatches (hence
"check what the verifier reaches" and strengthening commits); the held-out run varied the oracle's
corpus but not the benchmark input; breakers running benchmarks made the writer's timings noisy;
and the 100x held at 60,000 lines on 40 cores but was about 9x at 10,000 lines and 45x on one core,
which the unit definition allowed (hence realistic inputs and the scale line in the report).

One run shows the instructions can be followed; it does not show they reliably beat a bare prompt.
A fair test runs the same dares three ways (bare, with the skill, with an expert's brief) on repos
with planted traps and an impossible target, scored by someone who did not write the skill. The
rewrite, size and proof families are untried.
