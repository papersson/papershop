---
name: dare
description: Rethink an engineering problem from first principles, investigate an apparent tool or API limit, or pursue and verify an ambitious improvement. Use for "dare", "think bigger", "what's the best fix if we had infinite time?", "is this really impossible?", eliminating a whole class of failures, moonshots, 10x or 100x targets, major rewrites and ports. Respect requests for advice or investigation only. Skip routine fixes with a known answer.
---

# Dare

Find the possibility we'd dismiss too early. Ask what the user needs to be able to do,
which assumption is costing them the most, and what evidence would change the answer.
A surprising result can be a whole subsystem we can remove, a three-line fix, or a
limit we can finally explain.

## What did the user ask for?

Read only the references that help answer the request. Combine them as needed. Never
ask the user to select a mode.

- **“What would we build if we started over?”** Read [Ideal](references/ideal.md).
  Find a design independent of today's implementation, then recover its most valuable
  property as cheaply as possible.
- **“Are we really stuck with this?”** Read [Limits](references/limits.md). Trace the
  claim to the mechanism. Give evidence for the narrowest limit you can defend.
- **“Why does this keep happening?”** When asked to tackle the whole problem,
  establish what counts and how much you can see. Trace reports back to distinct
  incidents. Group them by demonstrated cause. Similar symptoms can hide different
  faults. For each cause, give a fresh example and its expected result. Check
  each fix on both the original cases and the new example. Account for every
  report, including duplicates and unexplained cases. Say what evidence would
  close each gap. Look for a change that prevents the next incident or catches
  it early. Propose any extra access or recurring jobs separately unless already
  authorized.
- **“How far could we get?”** For a quantitative question use the
  [napkin](references/napkin.md). Check a doubtful premise with Limits. When the user
  only wants the arithmetic, give it directly.
- **“Build it.”** For an ambitious change read [Moonshot](references/moonshot.md)
  before implementation. Consult the relevant [target family](references/catalog.md)
  when designing checks. Give the [audit brief](references/auditor.md) to the
  independent reviewer at the end. For a small known fix, do only the requested
  work and the relevant checks.

A question calls for an answer. Investigate within scope, including reading source
and checking facts. Leave the project untouched for advice or investigation alone.
Describe the decisive experiment if running it would exceed the request. A request
to implement continues through working code and verification. A successful experiment
settles its hypothesis only. Respect the user's limits on cost, external actions,
permissions and irreversible changes throughout.

## What would count as better?

Follow one real use from input to the moment the user gets the benefit. If two readings
of the goal would lead to different work, find the smallest case where they disagree.
Use available evidence to settle it. Ask only when the user has to decide.

Imagine winning the metric while making that experience worse. If you can, fix
the measurement first. Check that both clocks cover the same workload through
the first correct use of the result. Until then keep any target derived from the
baseline conditional and off the chart. Test a change that invalidates old work.

For judgement calls, name the observable failures. Compare real outputs in context
with a reader or viewer who doesn't know which version is yours. Say what would
reverse the recommendation. Report missing judgement as unresolved. Never turn taste into a fabricated score.

## What should the user learn?

Lead with the finding that changes the decision. Show the mechanism on one example,
the evidence, and what you recommend. Explain an unfamiliar technique through the
work it saves. Give the shortest answer that lets the user challenge the conclusion.
Skip the process diary, module names and compulsory lists of alternatives.

Everything linked here is relative to this skill's directory. After a context reset,
reread this file and the active references. For a long run resume from the ledger.
