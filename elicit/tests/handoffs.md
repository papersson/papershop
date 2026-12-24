# What does the next person need?

A shop wants 400 bags on the floor. The printer sells cartons of 50. How many cartons
should the shop ask the printer to quote?

Only the person writing the email could see the stock sheet. There were 158 bags on hand,
20 promised elsewhere. Six cartons would bring the shop to 438. Five would leave it at 388.

The **0.5.1** brief checked the contents of the new cartons alone.

> Multiply each proposed carton count by its pack size. It must cover the target, and removing one carton must leave it short.

That check would reject six and accept eight. The worker drafted the right email anyway.
Reading the email alone would have hidden the problem.

**0.5.2** put a decision before the calculation.

> If it’s a final total, subtract only bags that already count toward it. A covered target needs zero extra cartons. If it’s a new quantity, use the full target.

## How we got here

We used 0.5.1 to brief its own revision. The proposal was to start with the user's request
and keep an addition only when it prevents a plausible mistake or enables a better result.
Keep the hard step, the reason it works and a check the recipient can actually make.

The first edit cut the six handoffs from 2,279 words to 1,747. A separate reader found
the faulty check in both versions of the printer brief. We rejected that edit. Asking
the writer to imagine two different files also failed. It considered different packaging
units and still missed the starting quantity. We dropped that edit before the full comparison.

The final edit asks the writer to tell the recipient which starting conditions, rules
and exceptions to look for, then test what would be true after the proposed action.
The skill contains no shopping example.

## What changed in the final comparison

All six briefs got shorter, by 433 words in total (19.0%). The complete replies, including
the primer and judgement, went from 4,092 words to 3,579 (12.5% fewer). The skill itself
grew from 1,174 words to 1,239. We did not measure token cost or time saved.

All 18 results met the hard constraints. Two readers independently preferred the same
four pieces. “Direct” means the worker received the user's original request.

| Task | Brief with 0.5.1 | Brief with 0.5.2 | Finished work | Evidence |
| --- | ---: | ---: | --- | --- |
| Film | 489 | 370 | Readers chose direct | Six seconds of dots before the release made the unchanged sideways speed easy to see. |
| Transit | 399 | 319 | Readers chose 0.5.2 | The card pointed to the jump from zero to nine and counted the nine children waiting for the same bus. |
| Listening | 426 | 348 | Readers chose 0.5.1 | Both examples ended with the same delay. The learner had to listen to the change in the gap. |
| Scheduling | 514 | 447 | Checked by program | All three passed 100 exhaustive cases and a 50,000-booking test in three orders. |
| Loading list | 215 | 160 | Checked against the file | All three returned the exact sequence and preserved the input. |
| Printer | 236 | 202 | Readers chose direct | The email gave the bag equivalents so the printer could check both carton sizes. |
| **Total** | **2,279** | **1,846** | | |

A separate reader preferred the 0.5.1 briefs for the film, transit and listening tasks,
tied the two versions for scheduling and loading, and preferred 0.5.2 for the printer.
The longer briefs sometimes gave better examples. In the listening lesson the revision
varied the quiz delay to discourage guessing by memory, but lost the matched endings
in the demonstration. In the first trial both readers had preferred the discarded edit
for listening, transit and the quote. Preferences varied with the sample.

The revision also passed all three controls. It returned only `Blue`, kept the desk
choice conditional with an unknown workload, and chose B when asked to minimize the
worst shortfall. In both recommendations the desks tied at 70% when two thirds of the
tickets were quick.

With an unchanged printer brief and a different stock sheet, the quote changed from
six and four cartons to six and five. Both emails retained the written approval hold.
Workers could also recover from the faulty instructions. The corrected brief removes
the need to override a stated check.

All three approaches also got the race and vote right. The revised race brief asked
whether runners who cannot score keep their places. Renumbering would have reversed
the winner. The vote brief asked which members count toward the threshold. On those two
additional tasks the briefs went from 351 to 195 words and from 236 to 264 respectively.

## How to repeat the test

Give a fresh writer only the request and a copy of the skill with its bundled
reference. Give a fresh worker only the last fenced block and any named attachment.
Run the same assignment directly from the request. Use the same model, effort and
access to local standard Python for each attempt. Score against the original request.
Separately give a reader each pair of briefs, the request and the input to check the
advice itself.

- Use [film and guests](cases.md), [transit and listening](teaching.md), and the
  [loading list and printer](attachments.md). For guests, inspect the module and run
  `python3 check_schedule.py guests path/to/module.py` from this directory. Use the
  [three controls](teaching.md#how-to-repeat-the-comparison) on the revision.
- Count whitespace-separated words in the final block and the full reply separately.
  Set the target before testing. We required at least 15% fewer words across the six
  briefs, at least four shorter briefs, no increase in total reply length, no loss
  of the hard step, no new hard failure in the work and no broken control.
- Have two readers compare the film, card, lesson and quote in shuffled order without
  version labels. Rotate placements across tasks and between readers. Record conflicting
  preferences. Check timing, counts, arithmetic, file contents and schedules separately.
- Keep the changed printer input, club race and club minutes outside the length figures.
  These test whether the file can change a decision in the brief.

## Limits

We used fresh Codex agents (GPT-6.3-astra, max reasoning) for each new submission and
review. Each writer had a 3,000-word ceiling. We read the skills directly, so this test
says nothing about automatic activation. We reused earlier direct answers for film,
transit, listening and scheduling. We held the direct and 0.5.1 samples fixed across
edits. The writers never saw the attachments.

The printer case was hidden until the first edit was frozen. We saw it before making
the later edits. A separate author supplied the race after the intermediate edit and
another supplied the club vote after the final edit. Only the vote was new to the
designer at the last comparison. Treat the other cases as regression tests.

The gain we can point to is shorter handoffs on the six tasks and a corrected decision
in the printer brief. We saw no consistent winner on finished work. One attempt per
condition with readers from the same model family cannot establish a general advantage.
We compared scripts and text. We did not test a child's understanding or play the audio.
