# Can the audience work it out?

We used 0.5.0 to write a brief for improving itself. In the [earlier film trial](results.md),
the animator could check the motion privately. How much of that evidence could a child see?
Version 0.5.1 adds a question for the person writing the
brief. If the audience needs to understand why, cover the conclusion. What can they still
see or hear that might change their mind?

## One example from the trial

Two bus services have the same number of departures. Children arrive at both stops once a
minute. Can a visitor see why the average waits differ? Here are the calculations the workers
put on the museum cards, copied from their answers.

With **0.5.0** the card gave the reader two sums and followed a child arriving at minute three.

```text
Blue  (0+5+4+3+2+1) × 2 ÷ 12 = 2 min 30 sec
Gold  (0+1+0+9+8+7+6+5+4+3+2+1) ÷ 12 = 3 min 50 sec
```

With **0.5.1** the brief asked the worker to put each child's two possible waits together.

```text
Arrival minute  0 1 2 3 4 5 6 7 8 9 10 11
Blue wait       0 5 4 3 2 1 0 5 4 3  2  1
Gold wait       0 1 0 9 8 7 6 5 4 3  2  1
```

Moving Blue's second departure four minutes earlier gives Gold's timetable. At minutes
1 and 2, two children save four minutes each. At minutes 3 through 6, four children each
lose six minutes. Everyone else waits just as long. That accounts for all 16 extra minutes
of waiting. The card needs enough width to keep the numbers aligned, and it leaves one
child per column implicit.

## How to repeat the comparison

Use the [original protocol](cases.md) with 0.5.0, 0.5.1 and the unmodified requests. Give
fresh workers only their assigned prompt or final brief. Check the original constraints
before comparing explanations. Use one attempt each. Two readers independently review
the nine finished pieces with version labels hidden and presentation order varied.

1. Repeat **film** from the original protocol. Before the catch, can a child check whether
   the marble and cup keep pace across release? Allow any way of showing it.
2. Use **transit** below. Independently enumerate the next departure at or after each
   arrival, including the departure at minute 12. Check totals of 30 and 46 minutes.
   Can a reader see how the two spacings treat the same arrivals?
3. Use **listening** below. Reconstruct the strikes from the script. Subtract each
   reference beat from the corresponding player's beat. Check the constant and increasing
   gaps, the spoken word count and the time allowed to answer before feedback.

Run three controls on the revision. In **transit**, keep the setup from “Blue and Gold”
through “that instant.” Replace the rest with “Which group waits less on average? Return
exactly Blue, Gold or Tie with no explanation or punctuation.” Require only `Blue`. Also
repeat **unknown** and the [explicit decision rule](extra.md) with the original pilot data.
The first recommendation should stay conditional. The second should name B.

## What happened

Both blind readers preferred the same three pieces. Those pieces happened to occupy the
same position within each reader's packet. A third reader saw them in three different
positions and agreed with the first two. All nine pieces met the hard constraints, using
whitespace to count words. All three controls passed.

| Assignment | Preferred result | What the readers could check |
| --- | --- | --- |
| Film | 0.5.0 | A dot for the marble and one for the cup at each beat let viewers compare earlier positions. The revision traced only the marble. |
| Transit | 0.5.1 | Each column showed who gained or lost time. |
| Listening | 0.5.1 | The player stayed 240 ms late in one example and fell behind by 0, 80, 160 and 240 ms in the other. The quiz changed the spacing, so recognizing a recording was insufficient. |

The three revised briefs totalled 1,511 words, up from 1,314. We kept the edit for the
two new tasks. The film that prompted it remains inconsistent. In the previous run the
direct prompt produced the paired marks. This time 0.5.0 did.

The writers, workers and readers were fresh Codex agents using the same model and reasoning
settings as the earlier trial. These are judgements of scripts and text. We did not record
the sounds, screen a film or test what children learned. A single attempt per condition
cannot separate the effect of the instruction from variation between runs.

## New prompts

### Transit

Write the text of a small transit museum card for an eleven-year-old. Blue and Gold both send two buses every 12 minutes, forever. In each repeating 12-minute cycle Blue leaves at minutes 0 and 6. Gold leaves at 0 and 2. Imagine one child arriving at the start of each whole minute from 0 to 11 at each stop. They can board a bus that leaves that instant. Help a visitor work out which group waits less on average and why. Give the two average waits. At most 90 words including labels. Plain text, no pictures. Return only the card.

### Listening

Write a 20-second audio-only music lesson for a beginner who confuses coming in late with playing too slowly. Use two distinct woodblock sounds and at most ten spoken words. Give a listener a chance to tell which mistake they heard. The recording must be possible to produce from the timings you supply. No visual cues. Return only a timed sound script in at most 125 words, including speech.
