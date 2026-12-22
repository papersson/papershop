# Elicit 0.5.0 compared with 0.4.4

The six [main cases](cases.md) took 48% fewer words to hand off. Both blind readers
preferred the new version's finished work on three of the four writing tasks. They preferred
the original request on the film. All three approaches solved both programming tasks.

The most useful difference was a decision the user hadn't made. The support lead wanted
the highest resolution rate but had no workload forecast. Version 0.4.4 told the worker
“Give me a pick anyway.” It introduced a preference for limiting the worst possible loss.
The worker picked B. Version 0.5.0 gave the lead a rule they could use even with a rough
bound on the workload. Pick B below two-thirds quick tickets, A above, and either at the tie.

We repeated this case twice after seeing the difference. With fresh writers and workers,
the same split held across all three runs. All nine notes got the rates and threshold right.

| What the worker received | Kept the decision conditional | Picked B by adding a risk preference |
| --- | ---: | ---: |
| Original request | 0 of 3 | 3 of 3 |
| 0.4.4 | 0 of 3 | 3 of 3 |
| 0.5.0 | 3 of 3 | 0 of 3 |

All three older briefs suggested or required that fallback. Some readers in earlier rounds
considered it reasonable for a lead who needs to book today. The scoring rule fixed before
the first test required the recommendation to stay conditional. Repeating one example checks
consistency on that example. It gives no estimate of the effect on other tasks.

## What reached the worker and what reached the user

The brief reviewer compared only the two handoffs. Two other readers compared the finished
writing with a third option, a worker receiving the original request directly. The readers
agreed on all four favourites. A three-way preference tells us nothing about the ordering of
the other two answers.

| Assignment | Preferred brief | Preferred result or test outcome | Reason |
| --- | --- | --- | --- |
| Most bookings | 0.5.0 | All passed | The new brief traced a rejected booking that must leave the hall's release time unchanged. |
| Most guests | Tie | All passed | All changed from choosing the earliest release to comparing the guest totals for taking or skipping each booking. |
| Known workload | 0.4.4 | 0.5.0 | The older brief protected against rounding. The newer answer showed why a ten-point advantage offsets a five-point deficit at two-thirds. |
| Unknown workload | 0.5.0 | 0.5.0 | Only this answer kept the recommendation conditional under the original scoring rule. |
| Silent museum film | 0.5.0 | Direct | Paired dots let a child see the cup and marble travel together. The newer script tracked only the marble. |
| Ferry alert | Tie | 0.5.0 | The three lines separated the new pier, shuttle and access help. |

The [schedule checker](check_schedule.py) enumerated all subsets on 100 small inputs per
goal, then checked an instance with 50,000 requests. Each input ran in three orders. It
rejected six deliberately broken solutions, including one that maximized booking count when
asked to maximize guests. The successful submissions also met the interface and explanation
requirements. These tasks gave little information about how much the skill helped.

All three approaches met the writing limits and got the desk rates, switch and tie right.
The projections at 60% quick were 67% for B and 66% for A. One reader flagged the older
answer's explanation of the pilot lead as causal. The other accepted it as arithmetic. The
different workloads do explain the reversal in the totals. Neither reader changed their
preference. All three scripts and alerts met the stated checks. Nobody showed a child the
film or tested the alert with travellers.

## Length

| Across six prompts | 0.4.4 | 0.5.0 | Reduction |
| --- | ---: | ---: | ---: |
| Full replies, including the briefs | 12,225 words | 4,657 words | 62% |
| Briefs given to workers | 4,634 words | 2,388 words | 48% |

Each new brief was shorter. The six full replies still taught the problem through examples,
explained the judgement and ended with a usable brief. For instance, adding a minute of
cleanup changed which groups could share a hall. These are whitespace counts. We didn't
measure token charges, latency, or whether someone could apply the lesson a week later.

## What changed during testing

The first draft cut too much. A blind reviewer preferred 0.4.4 on four of six handoffs.
Some drafts left useful technique in the explanation where the worker couldn't see it.
The next version put the difficult operation in the block and made checks that require
extra people optional. Its reviewer preferred four of six revised handoffs, with one tie.
But the unknown-workload answer again picked B. The last revision separated choosing a
technique from choosing a new objective for the user.

## Two additional checks

The [closeout and explicit choice cases](extra.md) answer different questions. We kept
them out of the six-case totals.

- Can the worker find a hidden error when the writer has never seen the source? All three
  scored 20/20 on the April closeout. The display showed 99.90% availability, yet 43 minutes
  of downtime exceeded the 42.96 minutes allowed. The worker had to distinguish paying
  today's invoice from claiming a credit on the next one.
- Would the new rule stop the worker choosing even when it should? This time the lead
  explicitly wanted to limit the worst shortfall. All three picked B and correctly gave
  five percentage points of potential loss for B versus ten for A.

## Limits of this comparison

The six main prompts and checks were fixed before testing. We used fresh Codex agents
(GPT-6.3-astra, max reasoning) throughout. The 0.4.4 instructions and software reference
matched commit `991eb372`. Writers read each skill directly, with a 3,000-word ceiling.
This bypassed skill discovery, including the old description's YAML parsing problem.
Workers received the final block verbatim or the original prompt, plus any named attachment.
Each writer and worker had one submission per case per round. We kept the same direct and
0.4.4 submissions across drafts. Reviewers got shuffled, anonymous outputs and the original
requests. They were agents from the same model family. Their agreement says little about
what a human reader or a different model would prefer.

The six cases influenced revisions. Treat them as regression cases. A useful next test would
freeze both versions, commission new tasks from practitioners and repeat the comparison on
another model. Include tasks where a user has already chosen the method and cases in which
the requested evidence is inaccessible.
