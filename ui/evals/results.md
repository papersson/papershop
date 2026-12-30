# What the 0.6.0 trials caught

The [exercises](README.md) test whether the interface works under pressure. A separate
set of fixtures tests what the browser checker notices. Success on one tells us little
about the other.

## Invitations

All three panels warned about earlier comments before an external send, removed the
warning for an internal address and retained the address and role after a rejection.
Each made one request while pending, two attempts including the retry and one confirmed
grant. The new editor appeared once. The result held at 390 and 1280 pixels, including
a keyboard-only retry.

The first replay almost missed an important distinction. In two panels, Enter moved
focus to a confirmation. Clicking the button then made the **first** request. A count
of one at that point proved nothing about duplicate prevention. We checked the call
log before and after the repeated action and added that step to the exercise.

| Condition | Enter in the email field | Keyboard focus after failure | Roles at 320px with enlarged text |
| --- | --- | --- | --- |
| No design skill | Focused confirmation | Retry | The closed select clipped both values. |
| 0.5.0 | Focused confirmation | Retry | Both labels fit. The wrapped address took more vertical space. |
| Initial 0.6.0 candidate | Sent the request | Email, two Tab presses from retry | “Viewer” extended about 5px beyond its outline. |

All three pages fit horizontally. The control itself needed inspection. In the panel
made without a design skill, “Editor” needed about 92px in a 67px text area.
Stacking those fields in a test copy restored the whole value and cleared the warning.
This prompted a check for text inside individual controls in the skill.

A fresh follow-up passed the invitation sequence, yet a closed select still clipped
its selected value when we doubled text alone. Doubling the root font size had let
the whole layout adapt. That difference led to the separate `--double-text` probe.
On the four saved prototypes, the checker flagged both clipped selects and the
overflowing radio label. The 0.5.0 panel kept both labels inside. All four passed
these specific checks at ordinary size.

We repeated the same brief once more with the finished skill. The session used
`--double-text` and `--tab-order` without either being named in the brief. At 320px
the role choices sat side by side at ordinary size and stacked with doubled text.
Both labels fit in both states. The independent replay also confirmed the warning,
one pending attempt, keyboard retry and one grant. This was a follow-up on a known
case, so it cannot show that the extra instruction caused the improvement.

## Recordings

The three recording pickers also tied on the behavioral checks. The host withheld the
incoming item until the pointer or focus had reached Pier. A stationary click, a press
across the arrival and keyboard activation opened Pier at 18 seconds. That also held
when the list was already sorted. An explicit sort put a four-second take first and
a 72-second take last. The detail views agreed with the underlying records.

We returned a previous result and a previous error after the latest search. We also
searched for Rain, Wind and Rain again, returning different records for the two Rain
requests. Each picker retained the latest results and focus at both widths.

My preference for finding a particular recording was the 0.5.0 version. It led with
the location that distinguished the takes and carried the same small illustration
into the detail view. The candidate made lengths easy to compare on a common scale.
Neither observation measures how quickly people would complete the task.

## Would the checks catch a broken version?

We introduced three faults in disposable browser sessions. Moving the incoming take
above a stationary pointer opened Roof at 42 seconds. Blocking the sort kept Pier
available but left the durations in the order 42, 18, 4. Duplicating the invitation
call produced two simulated grants and just one visible new editor. The pointer,
ordering and call-count checks caught their respective faults.

## Review scope

A separate session received the phone export review, the original file and a catalog
of four local skill descriptions. It chose `ui`, inspected both scopes and identified
that enabling notes exposed a sample phone number in six of twelve filtered orders.
The input file's checksum stayed unchanged. This tested selection from a supplied
catalog. It did not test automatic discovery in an installed client.

We also replayed two existing prototypes to check the exercises. All eight repaired
export files matched the original downloads byte for byte at both widths. Rapidly
scrubbing the ride profile from 7 to 6 to 7 km left the note at 6 km and ended on
221 m. We checked pointer, emulated touch and keyboard input with normal and reduced
motion. These replays do not compare prompt versions.

## Browser checks

In the original failing page, the old checker reported no findings. The revised one
warned about a 4.29:1 timestamp and a button inside `aria-hidden` at each default
viewport. Tab actually reached the button. The control page with 4.54:1 text and an
inert section stayed quiet. On the language sample the old checker flagged two of four
low-contrast labels. The revision caught all four, including Greek and Arabic alone.

The [CSS example test](../tests/test_craft.py) also exposed four pixels of padding
that remained visible after a disclosure closed. Moving that padding inside the clip
brought the closed height to zero. The test checks the visible height and Tab order.

## Method and limits

On 30 December 2026 we ran each build task in fresh sessions with the same model,
settings and quoted request. We compared no design skill, 0.5.0 and the initial
0.6.0 candidate, then refined the skill. We supplied the skill directories explicitly
and withheld the checks. The tool records show that both versions opened the Linear
and Figma images and inspected frames from the interaction clips in each task.

We lettered the outputs and replayed them separately in Chromium 148 with local
promises, keyboard and pointer input, screenshots and accessibility snapshots.
The evaluator could see the builders' reports, so this was only partially blinded.

The enlarged-text diagnostic doubled computed font sizes on existing elements in a
320 CSS pixel viewport. This is a stress case. It does not simulate a specific phone,
browser zoom or a screen reader. One run per condition can reveal a failure and guide
the next revision. It cannot establish a general advantage or a success rate.
