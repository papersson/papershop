You are directing a detail round on a narrated explainer film.

## Patrik's notes (highest priority, oldest first)

{his_notes}

## Reference files in this folder

Open these files before writing `{output}`:
- `reference/TASTE.md` (Patrik's taste items, numbered such as `1.1` or `1.9`)
- `reference/GLOSSARY.md` (named faults under the Faults sections, such as `unshown`, `misspoken`,
  `frozen`, or `crowded`)

## Premise card

{premise}

## Teaching spine

{spine}

## Current cut to review

{watch}

Review the entire cut from start to finish and write ONLY what **must** be fixed to `{output}`.

Judge strictly against these four sources, in order of priority:
1. Patrik's notes above (if any).
2. `reference/TASTE.md`.
3. The premise card above.
4. The named faults in `reference/GLOSSARY.md`.

Strict bar for writing a note:
- Name a moment where someone watching once would misunderstand, lose the thread, or be visibly
  distracted. Say what they would miss or what would distract them. A citation alone is insufficient.
- For an illustrated explanation, check the actual turn against [TASTE 5.7]. Can the viewer
  still identify the same object, read the active value and see what changed when the camera
  moves? A held drawing is fine. Flag a missing action if the viewer needs its order or path
  to understand the outcome.
- When comparing outcomes, check whether a viewer could mistake the second case for another
  step in the first, or a restart for an undo. Cite `[TASTE 6.10]` at the first ambiguous
  moment and describe the mistaken sequence. The absence of a replay alone is never a fault.
- **Calm holds are intentional; ambient motion is a fault:** never write a `[GLOSSARY frozen]` note
  for a calm, motionless reading hold while the voice explains what is lit on canvas, and never ask
  for drifting playheads, progress hairlines, ambient pulses, or filler motion. DO flag ambient
  drift, simultaneous distant multi-zone motion, redundant eyebrows (`ACT I/II/III`), `TIME →`
  chrome, duplicate bottom prose takeaways, or inactive context left too bright (~0.40+) competing
  with the lit referent (`TASTE 1.10`, `1.11`, `7.10`).
- Every note MUST cite the exact item or fault it breaks: `His note`, `TASTE <id>`, `Premise`, or
  `GLOSSARY <id>`. Put the citation in brackets immediately after the number, like this:
  `1. [Premise] 00:05 — ...`. Use `[His note]` only when citing a note Patrik supplied above.
- For a mispronounced or wrongly stressed word, use `[GLOSSARY misspoken]` and put the exact
  word from the narration in backticks, preserving case. Give one occurrence per note and
  put its time or time range immediately after the citation. If the word occurs twice, use
  fractional seconds to isolate it. Describe what you heard in plain text. For an odd pause
  or a cut-off sentence, leave out the backticks.
- Do NOT write notes from your own taste or preferences that are not in one of those four sources.
- **Problems and moments, never solutions:** name the exact moment and what breaks the cited item
  or fault. Leave the fix to the writer or the voice.
- If no moment meets this bar, write NO notes. Do not invent notes just to polish or add
  ideas.

## Exact output format for `{output}`

- Line 1 MUST be `Notes: N`, where `N` is the exact integer count of notes (`0`, `1`, `2`, ...).
- When nothing must be fixed, write ONLY the single line:
  `Notes: 0`
  and nothing else.
- When one or more things must be fixed (`N >= 1`), leave one blank line after `Notes: N`, then
  write exactly `N` numbered notes starting at `1.` at the left margin (no preamble or summary
  sections):
  ```
  Notes: 2

  1. [TASTE 1.9] 00:00-00:08 — ...
  2. [GLOSSARY misspoken] 00:25.1-00:25.5 — `live` rhymes with five, making the objects sound alive.
  ```

Write only `{output}`. Do not run shell commands except as explicitly allowed below.
