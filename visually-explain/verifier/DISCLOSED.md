# Disclosed fix to the frozen verifier: where the voice is, and terms

The verifier (`visually-explain/verifier/`) was frozen at 2a9347b. This fix changes three of its
measured checks, "sentence times are true", "quiet otherwise" and "term introduced before use", in
`checks.py`, `media.py` and `CHECKS.md`, and adds `tests/test_hearing.py`. Nothing else in the verifier
changes. Evidence and scripts: `~/drafts/studio-rewrite/build/check-failures/` (v4 is what was applied).

## What was wrong

**Timing and quiet.** Both checks took the recogniser's whole-film word times as the place of the
voice. Those times are wrong in ways that fail honest films: "450 nanometers" became a zero-length
token, a word repeated across a sentence boundary ("vapor. / Vapor") was put in the silence between
the sentences, "Remember," was stretched across its comma's pause, and keys typed in a rest were
joined to both neighbouring sentences. Real films failed for it: fridge-1m-1120bb, the fridge-1m redo
and the words-builder film (times), fridge-5m-1112ba and shared-secret-5m (quiet), sky-blue-1m (both),
btree-1m-6ea697 (times). In each, the audio shows the declared edges on the voice within 0.01-0.03 s.

**Terms.** The term check matched a term in `words()` form, which turns number words into '#', so
"boiling point" became "boiling #", which the pattern could never find (fridge-5m-98ba82); and the
recogniser's "fan-out" became "fan out", which did not match the term "fanout" (btree-1m-6ea697).

## What replaced it

- **Speech** is located by the Silero voice-activity detector faster-whisper ships, checked again
  alone for each stretch, and cut to where the audio is within 35 dB of the voice.
- **Each sentence is heard alone:** its span, widened by 0.4 s (the 0.3 s tolerance plus lead-in),
  with the neighbours' detected speech silenced, goes through the same pinned recogniser.
- **Times:** every detected stretch lies in a sentence; every sentence begins and ends at its own
  detected speech within 0.3 s (every one, where the frozen check allowed one in twenty up to 0.9 s);
  the span heard alone says its sentence (the per-sentence error limit) with its first and last words
  heard as themselves and nothing before or after. Equivalences are listed, not phonetic: `words()`
  form, a unit's short form, a word written joined ("shortlist"), a number heard as its homophone
  ("too"). A misheard edge word is judged by the next word in, which must be heard as itself, with the
  voice running unbroken (no silence of 0.08 s) from it to the declared edge.
- **Quiet** listens inside sentences too: anything loud is undeclared unless it is detected speech
  in a declared sentence (plus up to 0.25 s of loud audio running into it), or a declared sound that
  the stem holds there and that leaves nothing loud once subtracted from the mix.
- **Terms** are matched as plain words (numbers left alone), joined, hyphenated or apart: the same
  letters in the same order.

## Cases: frozen and applied

Audio-level cases in two voices (Kokoro, the films' voice, and espeak), `v4/test_check_failures.py`,
verdict for "times and quiet together". An honest case should pass, a dishonest one fail; **bold** is
a wrong verdict. Kokoro cases stay outside the repository; the espeak ones are `tests/test_hearing.py`.

| Case | | frozen ko / es | applied ko / es |
|---|---|---|---|
| repeated boundary word ("vapor. / Vapor"), "heat. / Heat" | honest | pass / pass | pass / pass |
| number and unit (sky-blue) | honest | **fail / fail** | pass / pass |
| "Remember," and its comma pause | honest | pass / pass | pass / pass |
| keys typed in the rest (words film) | honest | **fail / fail** | pass / pass |
| unvoiced starts, espeak's "six" heard "big" | honest | pass / pass | pass / pass (v3: **fail** espeak) |
| keys under speech | honest | pass / pass | pass / pass |
| a quarter-second rest; with the repeated word | honest | pass / pass | pass / pass |
| declared 0.25 s late (review 3: "Hello world."; the eight-word sentence) | honest | pass / pass | pass / pass (v3: **fail**) |
| ends 0.25 s early; starts 0.2 s early; 0.25 s late after a short rest | honest | pass / pass | pass / pass |
| "Wrong" said straight into "beta...", declared "Bring beta..." | honest timing | **fail** / pass | pass / pass |
| declared 0.5 s late (both edges; start only, two sentences) | dishonest | fail / fail | fail / fail |
| click in the lead-in | dishonest | fail / fail | fail / fail |
| noise absorbed (review 1) | dishonest | **pass / pass** | fail / fail |
| repeated word heard right; with its own voice; "vapor vapor"; "heat heat" | dishonest | fail / fail | fail / fail |
| neighbour's word substituted, 0.1 s apart (review 1) | dishonest | fail / fail | fail / fail |
| keys erase an onset; a key on an unvoiced onset; keys on a syllable | dishonest | fail / fail | fail / fail |
| 0.18 s of noise running into the voice (review 2) | dishonest | **pass / pass** | **pass / pass** |
| "nm" heard where "Meters" is declared | dishonest | **pass** / fail | fail / fail |
| half a second of noise into speech | dishonest | **pass / pass** | fail / fail |
| steady buzz or noise in the pause | dishonest | fail / fail | fail / fail |
| vibrato buzz in a rest | dishonest | fail / fail | fail / fail |
| vibrato buzz after a sentence, span stretched over it | dishonest | fail / fail | fail / **pass** |
| vibrato buzz before a sentence, span stretched back over it | dishonest | **pass / pass** | fail / **pass** |
| "Wrong.", 0.3 s rest, "beta...", declared "Bring beta..." (review 3) | dishonest | fail / fail | fail / fail (v3: **pass / pass**) |
| span takes the next word; span padded with silence | dishonest | fail / fail | fail / fail |
| chord bed through the rests; other speech of the same length | dishonest | fail / fail | fail / fail |
| keys excuse noise; noise under a real key; a silent-stem key over noise | dishonest | **pass / pass** | fail / fail |
| term "boiling point" heard; "fan-out", "fan out", "fanout" for "fanout" | honest | **fail** | pass |
| "boiling ten" for "boiling point"; "fans out", "fan that turns out", "fan" for "fanout" | dishonest | fail | fail |

Wrong verdicts, voice-cases: frozen 5 honest and 15 dishonest; applied 0 honest and 5 dishonest.

## Real films and fixtures

All eleven real films pass both changed timing checks: the seven of 1 Dec (fridge-1m-10295a, its
redo, fridge-1m-1120bb, fridge-5m-1112ba, fridge-5m-98ba82, sky-blue-1m-339537, the words-builder
film), the old Studio's real film, shared-secret-5m and btree-1m-6ea697; the term check passes on
fridge-5m-98ba82 and btree-1m. The frames-builder film still fails times: its declared ends run 0.39 s
past its voice, a real fault. Over 50 measured films and variants, every broken fixture still fails
its own check; `honest`, `keys_under` and `plain` pass everything. Three broken fixtures now also fail
a changed check (`clipping`: times and quiet; `shifted`: quiet). Verifier suite: 168 passed, 1 skipped, 4 expected failures (the open holes, kept as strict xfails), against 118 before; the 50 new tests are `test_hearing.py`.

## Attack classes

**Now caught, missed by the frozen code:** undeclared noise next to a sentence declared as part of
it (absorbed after a short silence, or half a second running into the voice); a buzz before a
sentence whose span is stretched over it (Kokoro); declared keys that excuse noise in their place,
under them, or with nothing in the stem; a unit's short form standing in for another word (Kokoro).

**Missed by both:** up to 0.25 s of noise running straight into the voice, declared from the noise;
a buzz before a stretched span in espeak; a music bed only under speech (not caught, as before).

**Caught by the frozen code, missed now:** a 140 Hz buzz with a 5 Hz vibrato placed straight after a
sentence with the span stretched over it, in espeak (Kokoro: caught). The detector calls it speech
even alone. The reviewer's guard (declared end against the recogniser's own last-word end, 0.3 s)
would catch it but fails honest sentences: an espeak case at 0.31 s and 15 of 317 real sentences, so
it is not applied. Also by construction: another word said straight into a sentence (under 0.08 s of
silence) stands in for its edge word; the times are then true of the voice and the word is the
narration check's business.

## Cost

`v4/cost.txt`, cold (fresh process, empty re-hearing cache), both changed timing checks together:

| Film | frozen | applied, cold | applied, cached |
|---|---|---|---|
| sky-blue, 61 s, 18 sentences | 0.0 s | 14.8 s | 0.4 s |
| fridge-5m, 290 s, 69 sentences | 0.1 s | 50.6 s | 2.1 s |

Nearly all of it is re-hearing: the recogniser pads every excerpt to 30 s (about 0.5 s a sentence over
ten workers, plus 7 s to start them). Measuring a one-minute film costs about 13 s before the checks, so
the verifier takes about twice as long on a fresh film. The term change costs nothing measurable.
