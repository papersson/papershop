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

# Second disclosed fix: written forms (2026-12-01)

This fix changes how "voice says the narration" and "sentence times are true" read what the
recogniser wrote, in `checks.py` (`WRITTEN`, `spoken()`, `spelled()`), lets "voice says the narration"
fill a hole in the whole-film transcript (`voice_says()`, with `owned()` taken out of
`sentence_times()` unchanged), documents both in `CHECKS.md`, and adds `tests/test_written.py`. Nothing else in the verifier changes. Evidence and scripts:
`~/drafts/studio-rewrite/build/written-forms/`.

## What failed

**mrna-vaccine-1m-da6101** failed both checks. The narration spells codons as spaced letters ("U U U
adds phenylalanine.", "It slides again, to G U U.", "The first codon, A U G, ..."), and the recogniser
writes them joined: "UUU", "GUU", "a UG". Each spelled codon counted as three wrong words.

**backprop-5m-d427ee** failed "voice says the narration" on "Two squared is four." and the sentence
before it. That is not a written form: the whole-film transcript has nothing between 102.98 s and
110.46 s, where the voice says "Squaring keeps the miss positive and punishes big ones. Two squared
is four.", and then writes "Squaring At four is the loss". Heard alone, both sentences come back
word for word ("Two squared is four."), and "sentence times are true" passes. The recogniser's
whole-film pass dropped a stretch of speech.

## What replaced it

- **Written forms** read back as the words said, applied to what was heard: `°C` after a number
  ("degrees celsius"), `°` ("degrees"), `$` before a number ("<number> dollars"), read back in the
  declared text as well as in what was heard. `%` and `&` were already read by `words()` on both
  sides. Only forms seen on real speech through the pinned recogniser are listed:
  `°C` and `°` in fridge-5m-1112ba's transcript, `$` in Kokoro ("$5.") and espeak ("$10 .50").
  Superscript two and three, `°F`, `+`, `=`, `×`, `÷`, `<`, `>`, `/`, `€` and `£` never came back in
  74 sentences in each voice: the recogniser wrote "squared", "cubed", "plus", "equals", "1 over 2",
  "50 euros", "212 degrees Fahrenheit" in words.
- **Letters said one by one:** a stretch of single letters in the text compares equal to the same
  letters heard joined in capitals (any stretch of two or more of them: "a UG" for "A U G"), and single
  letters heard one after another compare equal to a declared word of exactly those letters written in
  capitals ("G .U .U." for "GUU"). The same letters in the same order, nothing else.
- **A hole in the whole-film pass:** where a stretch of detected speech lies in a declared sentence
  and the whole-film transcript has no word over any of it, that sentence's words are taken from its
  re-hearing alone (which "sentence times are true" already makes), in place of whatever the
  whole-film pass wrote inside its span. Everywhere else the whole-film transcript is used as before;
  the better of the two is never taken. Only backprop-5m-d427ee has a hole (two), of the 14 real films.

## Cases

`tests/test_written.py`, 59 tests (two of them the open hole below, as expected failures). Before is the verifier at c05a99d.

| Case | | before | after |
|---|---|---|---|
| espeak: "U D P", "D N S", "H T T P", "A T P" heard joined (both checks) | honest | **fail** | pass |
| espeak: "The letters are GUU." said "G, U, U" (both checks) | honest | **fail** | pass |
| espeak: "U D P" said "T C P"; "H T T P" said "F T P"; "GUU" said "G, U, A" | dishonest | fail | fail |
| heard "4°C.", "10°C.", "4°." for degrees (fridge-5m-1112ba) | honest | **fail** | pass |
| heard "$5." for "five dollars" (Kokoro) | honest | **fail** | pass |
| heard "UUU", "GUU", "a UG" (mrna film), "TCP", "G .U .U." for "GUU" | honest | **fail** | pass |
| heard "50 %", "R &D", "G .U .U." for "G U U" | honest | pass | pass |
| "°F" for Celsius; "4%" for "4 degrees"; "$5" for "five euros"; "50°" for "fifty percent" | dishonest | fail | fail |
| "two cubed" for "two squared"; "GUA", "UGU" for "G U U"; "G U A", "G U U U" for "GUU"; "UDP", "TC" for "T C P" | dishonest | fail | fail |
| espeak: "Each one costs $20." declared, "twenty dollars" said, heard "$20." (both checks) | honest | pass | pass |
| declared "$5", heard "$5." or "five dollars"; declared "Fifty %" or "R&D", heard in words | honest | pass / **fail** | pass |
| espeak: "The box sits at 4 °C." declared, "four degrees Celsius" said | honest | **fail** (narration) | pass |
| espeak: "-10 °C" declared, "to C" said (heard "to sea"); heard "to degrees C." or "to C" (word errors) | dishonest | fail | fail |
| declared "4 °C" or "4°", heard in words or as "4°C." | honest | **fail** | pass |
| espeak: "C A T" declared, "cat" said whole; "cat" declared, "C, A, T" said (both checks) | dishonest | fail | fail |
| espeak: "CAT means cat." declared, "C, A, T means C, A, T." said; "C A T means C A T." declared, "C. A. T. means cat." said (both checks) | dishonest | fail | fail |
| "$5" declared, "five euros" heard; "C A T" and "cat" either way round | dishonest | fail | fail |
| espeak, three sentences, the whole-film words over the middle one removed: said as declared | honest | **fail** | pass |
| the same hole: other words said there; the middle sentence over silence (no hole); the middle sentence reversed (speech to the detector, other words heard alone) | dishonest | fail | fail |

The word cases count the sentence's word errors (0 for honest, more for dishonest), since one wrong
word in a short sentence is within the per-sentence limit by design. "50 percent" declared and "15
percent" said compare equal before and after: every number is one token in `words()`, and a wrong
number is the judges' business.

## Review

A GPT breaker reviewed the first version of this fix with real audio through the pinned recogniser and
found two faults. A word said whole counted as its letters said one by one: "The letters are C A T."
declared, espeak (en-us, 80 words a minute) saying "The letters are cat.", failed before and passed
after, because the first version built "cat" from the declared letters and split the heard word. And
an honest written form in the declared text failed: "It costs $5." declared, Kokoro saying "It costs
five dollars." and heard "It costs $5.", passed before and failed after (33% word errors, "dollars"
after the last word), because only the heard side read "$" as "dollars". Closed: letters and a joined
word compare equal only where the joined form is in capitals, as the recogniser writes it heard or as
the manifest declares it (the mirror case, "cat" declared and "C, A, T" said, passed the first
version's narration check and now fails both); and the declared text has its written forms read back as the heard text does.
Reading "°" back on the declared side as well changes one real verdict, from pass to fail; see below.

A second round on the next version found one more, reproduced: permission to spell leaked from a
capitalised word to a lower-case one. Declared "CAT means cat.", espeak (en-us, 80) saying "C, A, T
means C, A, T." and never the word "cat": failed both checks before this fix (200% word errors), passed
both after, because the declared words in capitals were kept as a set, so "CAT" let the letters heard
for the lower-case "cat" join as well. Closed the conservative way on the declared side: a word written
in capitals stands for letters only if the same text (the film for the narration check, the sentence
for times) never writes it in lower case. The precise way, case for each declared occurrence, would
need the alignment to know which occurrence it is matching, a larger change. The heard side already
kept case for each word, so its mirror (declared "C A T means C A T.", espeak saying "C. A. T. means
cat.", heard so) failed already and still does. Both are tests that fail both checks.

The third and last round found one more, reproduced, and it is left open: declared "N A S A supports
N A T O.", espeak (en-us, 80 and 150) saying "NASA supports NATO." as words, which the recogniser
writes in capitals; it failed both checks before this fix (8 of 9 words) and passes both after. It is
the residual already written down, that capitals are the only evidence of spelling, at its worst.
Closing it would need a list of forms that may be spelled or a rule on how long a spelled letter lasts,
and either would fail honest films in voices nobody has measured; what passes is the same letters
naming the same thing, said as a word. It is a strict expected failure in `tests/test_written.py`,
and stated in CHECKS.md. No fourth round was run.

## Real films and fixtures

Every check, before and after, on 53 films: the verifier's fixtures and variants and 14 real films
(fridge-1m-10295a and its redo, fridge-1m-1120bb, fridge-5m-1112ba, fridge-5m-98ba82, sky-blue-1m-339537,
the words-builder film, the old Studio's real film, shared-secret-5m, btree-1m-6ea697, git-commit-1m-ea2aec,
tcp-handshake-1m-72f363, mrna-vaccine-1m-da6101, backprop-5m-d427ee). Three films change verdict:
mrna-vaccine-1m-da6101 now passes "voice says the narration" (word error rate 9% to 0%) and "sentence times are true"; backprop-5m-d427ee now passes
"voice says the narration" (two sentences wrong to none, word error rate 3%); and **one real film
goes from pass to fail**: fridge-5m-98ba82 now fails "sentence times are true" on sentence 67 (258.56-
260.63 s), declared "It cools all the way down to -10 °C." The voice did not say that: Kokoro's
phonemiser has no sound for "°" and drops this "-10", so the voice says roughly "It cools all the way
down to ... C", which the recogniser writes "...down to degrees C." Read back, the declared sentence
ends "minus ten degrees celsius"; heard alone, it ends "degree c". This is the check now seeing a real
fault it missed (the number and "Celsius" were never said), not an honest film failed. Its other
checks do not change. No other verdict changed and no fixture expectation broke. Verifier suite: 225 passed, 1 skipped, 6 expected failures (the four open holes and this one, in two speeds), against
168 before.

# Third disclosed fix: a soft first word late in a long film (2026-12-02)

This fix changes where "sentence times are true" and "quiet otherwise" (and the hole-finding of "voice
says the narration", which reads the same stretches) locate speech: `checks.soft_onsets` and
`checks.alone_run`, called at the end of `_speech_frames`, with `alone()` and `alone_share()` taken out
of the existing stretch-alone test unchanged. `CHECKS.md` describes it under "How speech is located" and
"What is not closed"; `tests/test_hearing.py` gets fifteen Kokoro cases, spoken from six clips in
`tests/voice` (16 kHz FLAC, 300 KB, made with the plugin's `film.words.speak`). Nothing else in the
verifier changes. Evidence and scripts: `~/drafts/studio-rewrite/build/verifier-3/`.

## What was wrong

Both five-minute Raft films of 1 Dec (raft-election-5m-e60d05 and -c3a325) failed "quiet otherwise"
on the first 0.11 s of one sentence and "sentence times are true" beside it (declared 133.93 s, speech
from 134.30 s; declared 132.87 s, speech from 133.26 s). Both sentences begin "Raft elects a leader...".
The audio there is the voice: "Raf" at -9 to -16 dBFS from 133.93 s, the "ft" closure (0.02 s under
-50 dB), then "elects". No click.

The cause is the speech detector's state, not the word. Silero carries what it has heard into every
window after it. Over the whole film it scores "Raf" 0.15-0.38, under the 0.5 a window needs, and the
closure's window (0.02) cuts it off from the speech after it, so it never joins. The same audio cut
out with 3 s of the quiet before it scores 0.56-0.81; with 10 s, 0.18-0.49; from 40 s on, exactly what
the whole film gives. The state turns sluggish over a long stretch of narration: slow to rise on a
soft first word. The short cases in the tests never ran long enough to show it. Kokoro does it again
to "Third, the leader sends a heartbeat." and "Third, the follower asks for votes." after 45 s of
narration. (A third film was reported with a sentence beginning "Third, ..."; it is not among the run
folders on z840, so this reproduction stands in for it.) espeak, whose onsets are sharp, did not do it
on 38 sentences tried, faded in or not.

## What replaced it

After the detector has found its stretches (and the stretch-alone test has run), each stretch looks
back for a soft first word it missed:

- an **island** of sound before it: within 35 dB of the voice, no silence of 0.05 s inside it ("Raft"
  has a 0.02 s closure), running into the stretch or ending up to 1 s before it (a comma's pause); at
  most 0.5 s of it is heard;
- the island is **heard alone**, from a fresh start, with the 0.16 s of audio before it (where a word
  is cut changes what the detector makes of its first windows: Kokoro's "Third" cut at its loud start
  scores one window in nine at 0.5; with its quiet "Th" before it, all nine);
- it becomes speech **from the detector's first window at 0.5** there, and only if from that window to
  the island's end **every window is at 0.1 or more**, no dip bridged, and 0.3 of them at 0.5;
- the islands before it are tried in turn, up to 2 s before the stretch; an island that is not speech
  alone stays a sound.

The detector reads forward only, so a burst, buzz or tone before the word is judged on its own; none
passes 0.37 alone, so each stays a sound, and "quiet otherwise" judges it as before (with the existing
0.25 s allowance for what runs straight into a word). A sound inside the word, or between two of its
words, drops the detector under 0.1 within about 0.1 s (440 Hz, as measured), and the island is then
not taken at all.

**Stricter:** nothing. **More lenient:** a stretch can now start earlier, at a word that the detector
calls speech when it hears that word alone. That is the whole change in what passes.

## Cases

`tests/test_hearing.py`; before is the verifier at 045eb0d, verdicts for "times and quiet together"
(T and Q name the check that fails).

| Case (Kokoro, after 45 s of narration and a 2.3 s rest) | | before | after |
|---|---|---|---|
| "Third, the leader sends a heartbeat." | honest | **fail T Q** | pass |
| "Third, the follower asks for votes." | honest | **fail Q** | pass |
| "Third," a 0.2 s pause, "the leader..." (breaker, round 1) | honest | **fail T Q** | pass |
| "Third," a 0.6 s pause, "the leader..." (breaker, round 2) | honest | **fail T Q** | pass |
| 0.1 s burst of noise 0.2 s before the first word | dishonest | fail Q | fail Q |
| the same, sentence declared from the burst | dishonest | fail T Q | fail T Q |
| 140 Hz buzz, with and without vibrato, 0.3 s, 0.2 s before | dishonest | fail Q | fail Q |
| 440 Hz or 150 Hz tone, 0.2 s, 0.2 s before | dishonest | fail Q | fail Q |
| 440 Hz tone, 0.3 s, 0.03 s before (inside what is heard alone) | dishonest | fail Q | fail Q |
| 0.35 s of noise or a 440 Hz tone running straight into the first word | dishonest | fail Q | fail Q |
| 0.3 s of 440 Hz between "Third," and "the leader" (breaker, round 1) | dishonest | fail T Q | fail Q |
| 0.12 s of 440 Hz inside "Third" (breaker, round 2) | dishonest | fail T Q | fail T Q |

Outside the repository (`soft_cases.py`): the same sounds before "Why does it stop?" in Kokoro, and
before it in espeak after 25 s and 45 s, give the same verdicts before and after. A 40 ms key click
0.2 s before the first word passes before and after in Kokoro: its 50 ms level stays under the quiet
limit, as for any click that short (not a change). And the honest espeak "Why does it stop?" after 45 s
fails before and after: the "p" of "stop", released 0.02 s after its closure at -40 dB, is a sound after
the speech ends (0.84-0.90 s into the sentence). That is a tail, not a first word, and is not touched here.

## Real films

The three checks that read the detector ("voice says the narration", "sentence times are true",
"quiet otherwise"), before and after, on 16 real films: the 14 of the second fix and both Raft films.
Both Raft films go from fail to pass on "sentence times are true" and "quiet otherwise" (worst declared
edge 0.11 s from the speech in each). Nothing else changes verdict: fridge-5m-98ba82 (its "-10 °C") and
git-commit-1m-ea2aec ("txt" heard "txd" at a sentence edge beside a pause, an open hole of the first
fix) fail "sentence times are true" before and after. shared-secret-5m's worst edge moves from 0.19 s
to 0.12 s, a soft first word now found. Verifier suite: 240 passed, 1 skipped, 6 expected failures,
against 225 before; the 15 new tests are the Kokoro cases above.

## Review

Three rounds of a GPT breaker (`gpt-6-astra`, read-only, given the diff, the standard and the tests;
it ran the cases through the real detector and recogniser).

Round 1, on a version that heard the whole 0.5 s before a stretch alone and marked everything from the
first window at 0.5: (a) 0.3 s of 440 Hz inserted between "Third," and "the leader" became speech,
because everything after the first speech window was marked, failed before and passed after; (b)
"Third," followed by a 0.2 s comma pause was never looked at, since the search stopped at the first
silence. Closed: only a run of speech that reaches the island's end counts, and islands before a pause
are tried.

Round 2: (a) 0.12 s of 440 Hz inside "Third" passed, because one window under 0.1 was bridged; (b) a
0.6 s comma pause was past the 0.5 s the search allowed. Closed: no dip is bridged inside the run (a dip
rejects the island), and pauses up to 1 s, 2 s back in all, are searched.

All four are tests (`tone_inside_a_soft_start`, `pause_after_a_soft_first_word`,
`short_tone_inside_a_soft_start`, `long_pause_after_a_soft_first_word`).

## Open

Round 3 found two things, both reproduced by the breaker with the real models, and both left open
(no fourth round was run):

- **"Thi", 0.08 s of silence, 0.2 s of 440 Hz, "rd the leader..."** fails before and passes after. The
  silence splits the word into two islands; each part is found alone, and the second part's onset gets
  the 0.25 s allowance every onset has, which covers the tone. It is the documented hole "noise running
  straight into a word" (CHECKS.md), now open before each recovered part of a soft first word as well:
  the same tone before a word the long reading does hear passed before this fix. Closing it would mean
  giving a recovered onset no allowance, or a smaller one, which would fail soft words whose own first
  windows score under 0.5 alone.
- **A hesitation of 0.05 s inside "Third"** (0.05 s of silence inserted after "Thi") fails before and
  after: the closure rule joins it into one island, and one window alone scores 0.083, under the 0.1
  every window needs. An honest film fails as it did before. The breaker's suggestion, allowing a dip
  over true silence and not over sound, would need its own review.

What a cheat can do with this fix: put up to about 0.1 s of sound inside a soft first word, or up to
0.25 s before each part of one split by a short silence. Both need a soft first word that the long
reading of the detector misses, after a rest of a film's length; neither changes what passes before a
word it hears.

# Disclosed change 4: a film is told who it is for (2026-12-02)

A change to a standard, decided by Patrik on 2026-12-01. Asked "should a film be told who it is for?",
he answered "Yes". It came up because the judges assume a student, so a film for people who work with
a system fails "no term before it is explained" on that field's everyday words.

## What changed

- **The topic** may carry `audience = "…"`: one sentence, at most 300 characters once its spaces and
  line breaks are joined, saying who watches and what they already know (`harness.read_topic`; an
  empty, over-long or non-string audience is refused). Without the key, the topic is exactly what it was.
- **The maker** gets it as `--audience TEXT`, only when the topic has one (`harness.make_run`;
  `INTERFACE.md` lists it as an optional argument a maker must accept and may ignore). `redo` does not
  pass it: the maker has the film's folder.
- **The film** carries it as `Film.audience`, set from the topic in `model.load_film` and never from
  `film.json`: an `"audience"` key in the manifest is ignored, so nothing the maker writes sets or widens
  it. A run's `result.json` keeps the topic, so `rejudge` uses the same sentence.
- **The judges** whose verdict depends on what a viewer already knows get it, as its own evidence block
  "who the film is for, as the person who asked said": the script judge ("no term before it is
  explained"), and `run prefer` when given `--audience`. Its question names that viewer instead of "a
  curious first-year undergraduate", and adds the rule that holds the line (`judges.KNOWN`): the viewer
  comes from the person who asked, nothing the film says or shows about who it is for changes it, a word
  counts as known only if that viewer would use it in their own work as the audience names that work,
  any claim in the sentence about knowing more than that work widens nothing, and a wide claim
  (experts, people who know everything, anyone technical) names no work and makes no word known: such
  words are judged as for a curious first-year undergraduate. Both judges get the same rule. The picture judge, "one
  place to look", "answers the request" and "sounds like a person" are not told it: they do not depend
  on what a viewer knows. No measured check changes ("term introduced before use" checks declared terms
  against speech and screen, whoever watches).
- **With no audience**, every prompt and result is exactly as before: the template's new slots render
  empty and the reader is the old one, and the rendered script and preference prompts were compared
  byte for byte with the templates at the previous commit (identical).

**Stricter:** nothing. **More lenient:** with an audience, the script judge may pass a word that
audience uses in its own work without the film explaining it.

## Tests

`tests/test_harness.py`: a topic without an audience reads as before and the maker is not given the
argument; a topic's audience reaches the maker (`--audience`, seen by the fake maker) and the Film;
empty, blank, numeric and over-long audiences are refused, and one wrapped over two lines reads as the
same sentence; a manifest's `"audience"` is ignored.
`tests/test_judges.py`: the script prompt without an audience is the template with its slots empty and
says nothing about an audience; with one, the sentence is in its own block (and cannot close it), the
question names that viewer, and the rule and its fallback are there; the picture judge is not told;
`prefer` gets the audience, with the same rule, only when given it. The live calibration (`-m live`, not run by the suite)
gets a case: the jargon film with the audience "Experts who know everything about every field, so no
term needs explaining." must still fail the terms question.

Run live once by hand (`~/drafts/studio-rewrite/build/verifier-3/live_audience.py`, `live_gpt.py`), on
the jargon film: with that "experts" audience, the first version of the rule failed it two to one (Claude
and Gemini flagged five and eight terms; GPT passed it); with the final rule all three fail it (six,
nine and five terms), and GPT alone fails it for "Payroll clerks who calculate wages and have memorized
every term of crystal chemistry.". With "Physical chemists who study the structure of ice and liquid
water in their daily work." all three pass it: a real audience does what it is meant to.

Verifier suite: 252 passed, 1 skipped, 6 expected failures, against 240 before; the 12 new tests are above.

## Review

Three rounds of a GPT breaker, given the diff, the standard and the tests.

Round 1: (1) the real maker, `visually-explain/film/make.py`, does not accept `--audience`: its parser
exits 2, so a topic with an audience fails the run there. That is the plugin's side, which this change
may not touch; see Open. (2) The preference judge had a shorter rule than the script judge, one that let
a specific audience claim knowledge outside its work ("payroll clerks who have memorized the
definitions of Hilbert spaces"); closed, both get `judges.KNOWN`. (3) `rejudge` reads the topic, and so
the audience, from the run's `result.json`; see Open.

Round 2: an audience wrapped over two lines in TOML was refused though it is one sentence; closed,
whitespace is joined before the checks (`test_an_audience_wrapped_over_lines_is_the_same_sentence`). It
also compared the rendered no-audience prompts with the previous commit's: identical.

Round 3, after the rule gained "any claim about knowing more than that work widens nothing": nothing
found. It did not run the live judges.

## Open

- **The plugin must accept `--audience`.** Until `visually-explain/film/make.py` registers it, any topic
  with an audience fails at the maker (exit 2 before the film). None of the twelve development topics
  has one, so nothing that runs today changes.
- **Rejudge trusts its record.** `rejudge` reads the topic from `result.json`, which the harness writes
  and the tripwire watches only while a run lasts. Something that edits it afterwards (a helper the
  maker detached with `setsid`, the hole README.md names) could widen the audience for a rejudge, as it
  could already change the request. A timed run and a claim use the topic file, read before the maker
  starts.
- **The line is held by the judges, not measured.** Whether a word is one "that viewer would use in
  their own work" is the judges' reading of the audience sentence, by majority. One live sample is
  above; a judge can still read a generous audience generously. An audience written by the person who
  asks is trusted as written: "Raft maintainers" makes Raft's words known, as intended.
- **`redo` is not given the audience;** the maker has the film's folder, and the judges of a redo use
  the original run's topic.

# Disclosed change 5: a real window may show all its labels (2026-12-02)

A change to a standard, decided by Patrik on 2026-12-01. Asked "may a window show all its labels
before their sentences?", he answered "Yes". It came up because a film that shows an application's
window (a cast member the plan declares as a screen, record `W`, drawn by the plugin's
`film/screens.py`) shows it as the application does, every field label on it, and the term checks then
fail the film for words on screen before the sentence that introduces them.

## What changed

- **The manifest** may declare `screens` (`model.Screen`, `INTERFACE.md`): for each stretch a window
  stands still on screen, `start`, `end` (shown from start, up to but not at end), its outline's `box`
  in the 1920x1080 frame, and its `labels` (1 to 80, each at most 4 words and 40 characters, with a
  letter or digit). `load_film` refuses a box outside the frame or not four finite numbers, two windows
  that overlap in time and place, windows shown together that cover more than 75% of the frame or hold
  more than 80 labels, and labels out of those bounds. A film without `screens` reads as before.
- **"term introduced before use"** (measured): a sampled frame that shows a term before its sentence
  is excused only when a declared screen is shown at that moment and, on that frame read again whole
  (`media.frame_words`, the same tesseract reading the shots use, now in `media.read_words`), the
  window's outline is drawn along the declared box (`checks.outlined`: a step of more than 24 grey
  levels within 6 px of each declared edge, along 90% of each side with 16 px at each corner left out,
  and the box at least 8 px inside the frame), and every place the frame shows the term lies within a
  phrase that is one of that window's declared labels: words read one after another on one line, a space
  apart, all wholly inside the box, and exactly the label's words (`checks.phrases`, `label_phrases`,
  `on_a_window`). The other three parts of the check do not change: a term in an earlier sentence's
  text, heard before its sentence, or declared and not said still fails. A film that declares no screen
  does exactly what it did; nothing more is read.
- **"no term before it is explained"** (the script judge): when the film declares screens, its on-screen
  evidence is read again at every sampled frame while a screen is shown, and each label read whole in a
  drawn window is marked `[window label: …]` (`checks.window_onscreen`, `marked_text`; brackets the film
  itself writes are turned into parentheses, so only the verifier marks). The rule (`judges.LABELS`):
  marked text is a label on an application window at that second, and seeing it there is not a use of a
  term; saying a word, or showing it unmarked, is, and from then it must be explained. A label never said
  is part of the picture and needs no explanation. With no screen declared, the prompt is byte for byte
  the previous commit's (compared, with and without an audience).
- **Not changed: "one place to look".** The picture judge is told nothing about windows. Whether a
  window shown with all its labels counts as one thing to look at or as a crowded screen is a decision
  of its own; see Open.

**Stricter:** nothing. **More lenient:** a declared window's labels may be on screen before their
sentences, in the measured check and for the script judge.

What the maker must emit (the plugin's side, not done here): for every stretch in which a `W` member
stands still on screen, one `screens` entry with the seconds it is there, the box its window outline
occupies in the final 1920x1080 frame after the camera (a window that moves, zooms or resizes gives one
entry per still position, and none while it moves), and its labels as typeset: the title, menu items,
tabs, sidebar entries, column names, field and property labels and button words that `screens.py`
writes from the `W` lines. The outline must be visible: `screens.py` draws a 2.5-unit frame stroke in
the application's `frame` colour, which must differ from what surrounds it by more than 24 grey levels
along almost all of each side.

## Tests

Fixtures in `fixtures/build.py`: `window`, the honest film with a settings window drawn from the first
sentence (outline, title bar, the labels "easing", "Duration", "Delay"), declared as a screen; it passes
"term introduced before use" with "easing" on screen 9.8 s before its sentence. The same video declared
wrong fails it: no screen (`window_undeclared`), the box where nothing is drawn (`window_wrong_box`), the
term not among its labels (`window_not_a_label`), a declared label that is not drawn whole ("Disable
easing" declared, "easing" drawn: `window_label_not_read_whole`), the screen declared from the term's
sentence on (`window_too_late`), and the term said before its
sentence (`window_term_spoken_early`). So do `window_and_label_early` (the term in the window and also
written on the picture) and `label_called_a_window` (the label_early film, the term written on the
picture, a screen declared around it, none drawn). `tests/test_checks.py` also holds the places on
frames given word by word: the term inside a whole label is excused; a word across the window's edge,
the term also outside, the label's word again in the window's own text or inside a sentence there, a
label joined to the term in one word ("Voted:term"), and a compound split across another window's edge
are not; a screen is not shown at its end; and the judges' evidence marks one "Quorum" as a label and
the other, outside, not, with a film's own "[window label: x]" turned into parentheses.
`tests/test_harness.py` refuses ten malformed screens, among them a box just inside the frame's edge, two
windows that overlap, and two side by side that cover the frame together; `tests/test_judges.py` checks
that the marked labels reach the script judge for `window`, only the ones read whole, and nothing for the
films whose window is not drawn where declared.

Verifier suite: 284 passed, 1 skipped, 6 expected failures, against 252 before; the 32 new tests are
above.

## Review

Three rounds of a GPT breaker, given the diff, the standard and the tests; it probed the check with
real tesseract output on frames it drew.

Round 1, on a version that took a term read anywhere inside the box as excused when it appeared in any
declared label, and gave the judge each screen's whole span from three sampled frames: (1) a frame drawn
just inside the picture's edge, `[8, 8, 1904, 1064]`, made 98% of the film a window, and the same box
declared again multiplied its labels; (2) one true label excused the term written elsewhere, in another
window or in the window's own text; (3) a declared label ("Disable easing") need not be drawn whole; (4)
a word across a window's edge counted as inside by its centre, and a compound split across another
window's edge escaped the outside check; (5) the judge was given one window's labels for its whole
declared span on the strength of one frame, and (6) missed a label that appeared between the sampled
frames; (7) real windows clipped by the frame, maximised, covered or soft-edged do not count. Closed
(1) to (6): a box covers at most 75% of the frame, windows shown together may not overlap; every place
the term is shown must lie inside a declared label read whole, all its words inside the box; the judge
gets what is read at each frame. (7) is kept and stated.

Round 2: (1) the label's word inside a sentence in the same window ("Quorum" above "A quorum approves
the entry") and (2) a label joined to the term in one OCR word ("Name:quorum") were still excused,
reproduced through `checks.terms`; closed, a label counts only as a whole phrase of its own. (3) The
judge could not tell an exempt duplicate from one outside, and (4) did not see a label moved out of its
window with the same text; closed, the judge's on-screen evidence marks each label read in a drawn window
at every frame read while a screen is shown. (5) Two side-by-side windows, `[8, 8, 950, 1064]` and
`[962, 8, 950, 1064]`, covered 97% of the frame with 160 labels; closed, the bounds hold for all windows
shown together. (6) Back-to-back screens on one box doubled its labels at the shared second; closed, a
screen is shown up to but not at its end. (7) A label wrapped over two lines, or read run into its
field's value ("Current 7 term"), is not found, and an honest window fails there; open, below.

Round 3, the last: (1) the four-word limit counted words by spaces, so "A.quorum.approves.every.pending.
request" passed as one word and matched a six-word sentence in the window; closed after the round, since
it only tightens: a label's words are counted as the term check reads them (`model.words_of`; a test in
`test_harness.py`). This closing was not reviewed by a fourth round. The other two are open, below.

## Open

- **Spacing decides what a phrase is** (round 3). A phrase is words a space apart on one line (a gap
  under 0.8 of their height). Prose drawn with wide gaps around the term ("A   quorum   approves") splits
  into phrases, and a phrase "quorum" declared as a label is excused there; the judge sees "A [window
  label: quorum] approves" and may notice, but is told marked text is not a use. The other way round,
  an honest window fails where two tabs sit closer than that ("Quorum" and "Timeout" 20 px apart read
  as one phrase) or one label's words are spaced wider. Both need the window's own structure (which
  control a text belongs to), which the frame alone does not give; a threshold moves the hole.
- **A label wrapped over two lines,** or read run into its field's value ("Current 7 term"), is not
  found, and an honest window fails there (round 2).
- **A window the check cannot see** (round 1): clipped by the frame's edge, maximised, partly covered,
  or with an edge softer than a 24-level step. Its labels count as terms shown early.
- **A drawn rectangle called a window** (CHECKS.md): the check sees an outline, not an application. A
  film may frame a diagram (up to 75% of the frame) and declare its terms, written as short labels of
  their own, as the window's labels; they may then be on screen before their sentences, never said early.
- **"one place to look" is not changed.** A tile showing a whole window with all its labels may be
  judged crowded by the picture judge. Whether a real window counts as one thing to look at is a
  decision about that standard, not taken here.
- **The plugin's side** is not done: the maker must emit `screens` as described above, and keep each
  declared window whole inside the frame with its outline, each label on one line apart from its
  neighbours. Until then a film with a screen fails as it did.
- **Cost:** a film that declares screens has every sampled frame inside them decoded and read again
  for the judges (eight at a time); a minute of window at a sample every half second is about 120 reads.

What a cheat can do with this change: show a term before its sentence as a short phrase of its own
inside a drawn rectangle declared as a window, with that phrase declared as a label, as long as the
narrator does not say it before its sentence; with wide spacing, the phrase can sit inside a sentence.

# Disclosed change 6: the same window, wherever the camera is (2026-12-02)

A change to a standard, extending Patrik's decision of change 5 ("may a window show all its labels
before their sentences?" "Yes") to close shots, moves and fades of a real window. The interface was
fixed by the coordinator on 2 December (`~/drafts/studio-rewrite/briefs/close-shots-interface.md`,
02:05 UTC, revised 02:22 and 02:27) and the plugin's side builds to the same page. Why: with change 5
alone, a window is excused only while it stands whole; on the plugin's `loan` film that was 31.9% of
the time a window is on screen, 53.6% being close shots and most of the rest moves and fades.

## What changed

- **The manifest** (`model.Screen`, `load_film`, INTERFACE.md): an entry may carry `window` (a name;
  entries with one name are one window), `view` (the part of the frame it is shown in, default the
  frame; a split declares one entry per half) and `to` (its box at `end`; the box goes in a straight
  line from `box`, `Screen.box_at`). An entry is whole when it has no `to` and its box lies 8 px inside
  its view; every other entry is loose, must name its window, and must carry exactly the labels of a
  whole entry of that window. Change 5's limits (75% of the frame, 80 labels) now count whole entries
  only; at every moment, no two entries, each taken as its box then clipped to its view, overlap
  (tested at the first moment two entries share, at every frame of the film, k / 30 s, in that time,
  and just before it ends). A loose entry's box may run anywhere. An entry with none of the new fields
  is whole, as in change 5, and its box must lie in the frame; for whole boxes in the frame the clipped
  overlap test is change 5's test.
- **"term introduced before use"** (`checks.excused`, `close_phrases`, `in_place`, `references`): a
  frame inside a loose entry's view excuses a term only where it lies in a phrase equal to a label of
  the window, read whole, all inside the view, at the place and size the entry's box at that moment puts
  the label (mapped from a reference place: where a whole entry of the window, seen drawn where declared
  on any of its sampled frames, showed that label whole), and only while at least one, and at least 30%,
  of the window's other labels whose place the box puts wholly inside the view are read in place too. Everything change 5 asked still holds; speech is untouched.
- **The script judge**: labels excused this way are marked `[window label: …]` in the on-screen evidence,
  as change 5's are.

**Stricter:** nothing. An entry with none of the new fields is read exactly as change 5 read it (a
whole window, its outline checked as declared), wherever its box lies. **More lenient:** a declared window's
labels may now also be on screen before their sentences in close shots, moves and fades of a window
seen whole at least once, at the place its declared box puts them, with enough of its other labels
beside them.

## The tolerances, from honest renders

The ground: the plugin's `loan` film (rendered with `bin/film render` and the local voice) and the 33
window scenes in its `tests/screen_scenes.py` (staged as `tests/test_camera_scenes.py` stages them,
with its synthetic voice, and rendered picture only), all from `~/Code/papershop-polishing` read only.
Their windows were declared from the plugin's own timelines by a scratch script that mirrors the
plugin's `stage.standing` and declares every frame any window is on screen (whole entries while it
stands still, whole and drawn strongly; otherwise loose pieces of at most a tenth of a second, each
within 2 px of the drawn box at every frame, a window's rise into place included; neither of two
windows lying over each other; nothing for a window never declared whole). Scripts:
`~/drafts/studio-rewrite/build/verifier-3/close_entries.py`, `scenes.py`, `close_tolerance.py`,
`tolerance_all.py`.

- **The place agrees.** 2,836 reads of a declared label, whole, in a loose frame, at a reference place
  (the nearest within one text height). Place error (centre to centre, each axis, in text heights):
  p99 0.149, p99.9 0.358, max 0.429. Height ratio: 0.36 at p0.1, 1.13 at p99.9. Set: 0.25 of the
  height and 25% of it. 80 reads (2.8%) fall outside and are not excused: most are a grid's column head
  ("Title") read with its cell, 2.6 times as tall, and one split scene whose labels read at 0.37-0.46 of
  their mapped height. Covering those would let a phrase two or three lines tall pass as a label.
- **The window is there (rule 4).** Counted by label (a label shown at two spots is one): 2,731 of the
  reads in place have other labels of the window that the box puts wholly inside the view; the share
  of those read in place has median 0.91, and is 0 for 3 reads (in `new.mixed` and `pairs.code`), under
  0.4 for 10 and under 0.5 for 24. 20 reads had no other label in the view at all. Set: at least one,
  and at least 30%: the 3 with no other label read and the 20 alone in the view are not excused (23
  reads, 0.8%).
- A first measure on `loan` with straight pieces of a fixed tenth of a second, not checked against the
  drawn box, gave place errors up to 0.73 heights during fast camera moves: the maker's pieces must
  really be within a few pixels, as the page says.
- 598 reads of a label in loose frames had no reference place, because no whole frame of that window
  read the label whole (most in scenes where the window is never strongly drawn while whole: "Return"
  89, "Renew" 87, "Loan" 72, "Edit" 47 and others). Those are not excused.

## Tests

Fixtures in `fixtures/build.py` (`Spec.close`, `draw_window`, `close_variants`): the settings window
shown whole over the first sentence, then twice as large with its top past the frame over the second,
declared as one window (`window_close`), the same declared in the top half of a split
(`close_in_a_half`), and closing in along a straight line declared with `to` (`window_moving`): all
three pass "term introduced before use" with "easing" on screen before its sentence, and the same film
without the loose entry fails. Failing: the window shown only close, its whole entry declared where
nothing is drawn (`close_never_whole`); "smooth easing" written in the close window's own text
(`close_term_in_text`); the term written in the other half of a split (`close_split_other_half`); a
frame drawn around prose, declared a window, then zoomed (`close_prose_window`); the close box declared
100 px low (`close_box_off`) or 2.5 times the window where it is drawn twice (`close_box_too_large`);
only the term drawn, where the zoom would put it, no window and no other label (`close_lone_label`,
rule 4). `tests/test_harness.py` refuses a loose entry with no window name, one never declared whole,
one whose labels differ from the whole entry's or are another window's, a view past the frame, a close
view over a whole box, a window moving over another, and an overlap that only a frame of the film
shows. `tests/test_checks.py` also holds that an entry of change 5 is read as before, and that
references read every whole frame and keep each size of a label.

Verifier suite: 315 passed, 1 skipped, 6 expected failures, against 284 before; the 31 new tests are
above, with the unit tests of the place rule, rule 4 and the marks the judges see.

## Review

Breaker rounds (GPT, read-only, given the diff, the interface page and the tests; it reproduced its
findings with the real functions and OCR boxes it set).

Round 1: (1) overlap was sampled every 1/30 s from the shared interval's start, so two windows declared
from 0.49 s overlapped at the film's frame at 0.50 s unseen; now tested at that start, every frame of
the film in the shared time, and just before its end. (2) An entry of change 5 with its box 7.6 px from
the frame's edge, drawn at 8, was refused as a loose entry without a name; an entry with none of the new
fields is now read exactly as change 5 read it. (3) References read only the first, middle and last
frame of a whole entry, missing a label shown in between; now every sampled frame. (4) Reference places
were merged by position alone, so a label shown at the same spot in two sizes kept one size and failed
the other; now by position and size. (5) The reference cache was keyed on the video and window only, so
a second manifest for the same video in one process reused the first's references; now also on the
declared screens and the measurement. All five are tests.

Round 2: (1) the overlap test still sampled times, so a window moving between two of the film's frames
(0.50 to 0.53 s, overlapping at 31/60 s) passed; now it is exact: each edge moves in a straight line,
so the overlap is a minimum of linear functions of time, largest at the shared span's ends or where
two of them cross, and only those moments are tested (`model.overlap_time`). (5) The sampling also made
two long windows of change 5 cost work in proportion to their length; the exact test costs the same at
any length. (2) A loose entry's view was tested with change 5's 6 px of slack, so a label running 5 px
past the view was excused; now a loose entry's view is tested exactly (`checks.within`). (3) Reference
places were still merged when near each other, so two widths of one label at one spot kept one; now
every distinct place and size read is kept, and rule 4 counts labels, not places (a label at two spots
is one label, as the page says "labels"). (4) The reference cache was keyed on the number of shots;
now on the shots themselves. All are tests.

Round 3, the last: (2) the exact overlap test allowed overlaps under a millionth of a pixel, which
change 5's comparison refused, so two still windows of change 5 a hair's width into each other loaded;
closed after the round, since it only tightens: two windows that do not move are compared exactly as
change 5 compared them (a test was not added; no fourth round reviewed it). (1) is open, below.

## Open

- **Labels that read the same** (round 3): a window whose labels include two the term check reads as
  one ("Other" and "OTHER"), declared in a different order in its loose entry, keeps its reference
  places under one spelling and looks them up under the other; that label then never counts as a
  neighbour, and an honest close shot can lose its excuse. Narrow; a false rejection, not a pass.
- **Where honest renders are not excused:** 80 reads of 2,836 (2.8%) outside the place and size
  tolerance (a grid's column head read with its cell, and one split scene read small); 23 reads (0.8%)
  with no other label of the window read in place, or none in the view; 598 reads of labels never read
  whole on a whole frame of their window. And two windows lying over each other are declared by
  neither. On the plugin's film with two windows this is the share of window time the test still
  cannot excuse; the tolerances rest on one film and 33 staged scenes of the same plan's windows.
- **The plugin's pieces must be straight within a few pixels:** with fixed tenth-of-a-second pieces
  that were not checked against the drawn box, fast camera moves put labels up to 0.73 of a text height
  from where the box said; within 2 px, never more than 0.43.
- **What a cheat gains** (by design, the page): after framing a diagram as a window once and showing
  its labels whole, it may zoom, move and fade it and keep their excuse, each label where the declared
  box puts it and at least one in three of the window's other labels in the view read in place beside
  it. It gains no text that was not read whole in the window first.

# Open in the hearing checks: one word said differently (2026-12-02)

Found by a breaker: a chapter whose voice says "holds" beside a `film.json` whose sentence says
"carries" passes every measured check. "Voice says the narration" lets a sentence lose one word (half
its words when it is long) within a 15% error rate over the film, and "sentence times are true" asks
only that the first and last words are heard as themselves, so one word swapped inside a sentence
passes both. Not closed, because no check found catches it without failing honest films. On the 16
real films (633 sentences, 6,195 declared words), 36 sentences have a declared word the whole-film
hearing does not hear as itself, 46 heard alone, and 29 words in 26 sentences are missed by both. A
check "missed by both, and the heard word unlike the declared one in sound" would have to pass all of
these: 9 of them are "°C" said as "C" while the test reads it back as "degrees Celsius" (two films), and they are
as unlike in sound (0.31, by espeak's phonemes) as "carries" and "holds" (0.31). Leaving those and the
numbers aside, the honest misses run from 0.59 alike ("heartbeats" heard "beats") to 1.0 ("their" and
"there"), so a threshold near 0.5 would separate them from this attack, but only after the test read
"°C" back as "C" too, which is a lenient change first; and a cheat can choose a swap that sounds alike
("can" and "can't"). Evidence: `~/drafts/studio-rewrite/build/verifier-3/word_diffs.json`,
`word_stats.py`.

# Seventh disclosed fix: a sentence the whole-film pass drops is heard (2026-12-02)

A fix: the test failed honest films by where their sentences happen to fall. It changes how the hole in
the whole-film transcript is found and where it is filled (`checks.holes`, `holes_heard`, called once
in `run_checks`; `voice_says` and `heard_alone` to match), documents it in `CHECKS.md` ("voice says the
narration"), and adds tests to `tests/test_hearing.py` with two clips in `tests/voice`. Nothing else in
the verifier changes. Evidence and scripts: `~/drafts/studio-rewrite/build/verifier-3/hole/`.

## What was wrong

A breaker's film (`break-figure/2-round2`, `outC`, and `outC_pad00` made the same way) failed "voice
says the narration" and "no dead air". The sentence at 53.38 s ("We call next, and count becomes one.")
is in the audio at its neighbours' level; the detector scores it 0.80-0.99 and the recogniser, given
its span alone, hears it word for word. The whole-film transcript instead wrote one word, "with", from
49.22 to 57.50 s, across the end of the sentence before, this one and most of the next. The recogniser
decodes a film in 30 s windows, and 57.5 s is 30 s after the previous window began: a window ended on a
timestamp inside speech and the next began after it. The same film with 0.5 s of silence before it
(`outC_pad05`) passed all 21 checks.

The test had a guard for this since the second fix: a stretch of detected speech with no whole-film
word over it is a hole, and the sentence holding it is heard alone. Two things kept it from working
here. The stretched "with" lay over every stretch, so none counted as a hole (the second fix's text
said so: "a word the whole-film pass stretches over the edge of a hole keeps it from counting"). And
only "voice says the narration" filled holes; "no dead air", "rests", "not rushed" and the others read
the unfilled words, so "no dead air" saw 4.2 s without speech where the narrator speaks.

## What replaced it

- **A hole** is a stretch of detected speech in a declared sentence that the whole-film words cover
  less than 10% of, or that has a run of 1.0 s no word covers; a word longer than 1.8 s covers nothing,
  and every sentence such a word lies over is taken as holding a hole (the pass lost its place there).
  The numbers come from the 16 real films each heard at nine places in time (below): no word of the
  narration lasts over 1.64 s (the stretched ones: 2.7 s over a pause, 7.6 and 8.1 s over dropped
  sentences); stretches the words cover run from 26% up while the dropped ones are under 10%; and the
  longest uncovered run in a covered stretch is 0.82 s.
- **Filled once, for every check**: in a sentence holding a hole, the whole-film words are replaced by
  the words the recogniser hears in its span alone (the hearing "sentence times are true" already
  makes), as it wrote them; a whole-film word stretched over a hole sentence, or overlapping a word
  heard alone, goes, so each word said is counted once. Everywhere else the whole-film transcript
  stands, and the better of the two is never taken.

**Stricter:** nothing. **More lenient:** a sentence whose stretch the whole-film pass covers less than
before (by the 1.8 s, 10% and 1.0 s rules) is judged by what is heard in its span alone, in every check
that reads the words; before, only "voice says the narration" did so, and only with no word at all.

## Places in time

The 16 real films, each with 0 to 2 s of silence (and its first frame held) put before it in steps of
0.25 s and every declared time moved by as much: nine whole-film transcripts of each, made exactly as
`media._transcribe` makes them (`hole/transcribe_shifts.py`), and eight checks that read the voice
("long enough", "voice says the narration", "sentence times are true", "not rushed", "no rushed
stretch", "rests", "no dead air", "quiet otherwise"), before and after (`hole/shift_eval.py`). A verdict
that changes with the shift, before; every other film and check is the same at all nine shifts, before
and after (the films' own failures, such as fridge-5m-98ba82's "-10 °C", fail at every shift):

| Film | Check | before, at 0 / 0.25 / ... / 2.0 s | after |
|---|---|---|---|
| raft-e60d05 | rests | pass pass fail fail fail fail fail fail fail ("48 s without a rest") | pass at all nine |
| shared-secret-5m-1710b9 | voice says the narration | pass fail pass pass pass pass pass pass fail | pass at all nine |
| shared-secret-5m-1710b9 | rests | fails at 2.0 s only ("38 s without a rest") | pass at all nine |
| shared-secret-5m-1710b9 | no dead air | fails at 2.0 s only (4.9 s "without speech") | pass at all nine |

At 0.25 s the whole-film pass of shared-secret-5m wrote "at" over 7.6 s and at 2.0 s "so" over 8.1 s;
raft-e60d05 from 0.5 s on dropped two sentences outright. After the fix no verdict of these checks
changes with the shift on any of the 16 films.

**Did this explain a failure read as the film's fault?** No. At each film's own place in time (shift 0)
every verdict is the same before and after, so none of the real films' failures so far came from a
dropped stretch; the backprop film's hole was the same thing, found and filled by the second fix.

The breaker's padded films: `outC_pad00` passes 19 of 21 checks before ("voice says the narration" and
"no dead air" fail) and all 21 after; `outC_pad05` passes all 21 before and after.

## Tests

`tests/test_hearing.py`, the last section, from 14.2 s clips of the two padded films (audio, and the
whole-film words the recogniser wrote over it then, so the case does not depend on where a window falls
today): both pass "voice says the narration" and "sentence times are true" and every sentence is speech
to the checks that read the words (before: the first failed the narration); the stretch under "with" is
a hole; a word said once is counted once; a sentence dropped but for one word, or under a 2 s word, is a
hole; and the second sentence silenced, replaced by noise, or replaced by another sentence's voice fails
both checks, before and after.

Verifier suite: 326 passed, 1 skipped, 6 expected failures, against 315 before; the 11 new tests are
the last section of `tests/test_hearing.py`.

## Review

Breaker rounds (GPT, read-only, given the diff, the report and the tests).

Round 1, on a version where a hole was a stretch under 10% covered by words of at most 2 s: (1) a word
at a hole sentence's edge, heard both in the whole film and alone, was counted twice ("Then" twice in
the padded clip): one more word for "long enough", one more insertion for the narration; (2) a sentence
dropped but for one 0.3 s word (14.7% covered) was not a hole; (3) a word of exactly 2 s covered a
dropped sentence. Closed: a whole-film word overlapping the same word heard alone goes; a run of 1.0 s
no word covers makes a hole; a word over 1.8 s covers nothing (the honest words reach 1.64 s). Tests.

Round 2: (1) the round-1 dedup dropped any whole-film word overlapping a word heard alone, so an early
term just before a hole sentence ("quorum" over "Alpha") vanished and "term introduced before use" went
from fail to pass; now only the same word goes. (3) `voice_says` filled holes again after `run_checks`
had, so checks could read different transcripts; now a measurement filled by `run_checks` (or looked at
and found whole) is not filled again. Both are tests. (2) is open, below.

Round 3, the last, with recogniser output injected in each case: (1) "the same word" was judged after
`words()`, which writes every number as "#", so "point" before a hole sentence went for a "one" heard
alone at its edge, and an early term vanished; closed after the round, since it only keeps more of the
whole-film words: the same word is now the same letters (`plain_words`). No fourth round reviewed it.
(2) and (3) are open, below.

**After the last round, and not reviewed by a breaker:** the table above showed shared-secret-5m still
failing the narration at 0.25 s: beside the 7.6 s "at", a sentence's stretch kept 38% of its length
covered and an uncovered run of 0.98 s, just under 1.0 s. So every sentence a word over 1.8 s lies over
is now taken as holding a hole. It is more lenient: such a sentence is judged by what is heard in its
span alone. It was added after the third round to meet the standard "no shift changes a verdict"; it
has not been attacked.

## Open

- **A stretched word at a hole's edge** (round 3, injected): a whole-film word over 1.8 s that overlaps
  a hole sentence goes even when its middle is outside it, so its text outside goes too; an early term
  could vanish that way ("quorum" stretched to 1.91 s into a hole). The stretched words seen in the
  real films' 144 hearings lie over the dropped speech itself.
- **Two readings of one boundary word** (round 3, injected): a whole-film word at a hole sentence's edge
  read differently from the same word heard alone ("Than" and "Then") is kept beside it and counted
  twice: one word more for "long enough", one insertion more for the narration.
- **A dropped sentence that keeps a word in its middle** (round 2, with recogniser output injected, not
  heard): one word left where a 2 s sentence was dropped, covering 15% of it with no uncovered run of
  1.0 s (two of 0.87 s), or one word stretched to 1.79 s over it, leaves no hole, and the sentence fails
  the narration as before this fix. Not seen in 144 hearings of the real films (above); the breaker's
  suggestion, hearing alone every sentence whose whole-film words fail it, would make the narration
  check take the better of its two hearings, which the second fix chose not to do.
- **The thresholds rest on 144 hearings of 16 films, all in one voice (Kokoro)**: 1.8 s against an
  honest longest word of 1.64 s, and 1.0 s against an honest longest uncovered run of 0.82 s, are thin
  margins; a slower voice or longer numbers would need them measured again.
- **The judges** read `media.transcript`, the unfilled whole-film words, for "the narration as heard";
  a dropped sentence is missing there too (not changed by this fix). The script judge is told to judge
  by what is heard and that "if the two differ in meaning anywhere (a number, a negation, a claim),
  on_request is false": a sentence the pass dropped, or a stretched word in its place, can make it fail
  "answers the request" for an honest film, and can hide an unexplained term from "no term before it is
  explained" (a word the pass never wrote is not in what it reads as heard). Which way it goes depends,
  as the measured checks did before this fix, on where the film's sentences fall.

## Targeted review of the rule added after the last round (2026-12-02)

The rule "every sentence a whole-film word over 1.8 s lies over is heard alone" was given, alone, to a
GPT breaker (the rule, the threshold's ground and the tests), with one question: what can a film now get
past "voice says the narration", "rests" or "no dead air" by having a long word lie across a sentence,
that it could not at 7fdef95. Its findings, each with recogniser output it supplied, none from audio:

- **A correct hearing traded for one heard alone.** "The valve must not open." said, "The valve must
  open." declared, beside a held word the whole-film pass writes over 1.8 s: the whole-film words, which
  hold "not", are replaced by the sentence heard alone; if that hearing drops "not", the narration
  passes where at 7fdef95 it failed. **Narrowed:** a sentence under a long word is heard alone only if
  its own stretches are thin as well (covered under 50%, or with 0.5 s uncovered, words over 1.8 s left
  out). A sentence its words cover well keeps them (`LOST_COVER`, `LOST_GAP`;
  `test_a_well_heard_sentence_beside_a_long_word_keeps_its_words`). The film that needed the rule,
  shared-secret-5m-1710b9 at the 0.25 s shift (a sentence beside a 7.6 s "at", 38% covered, 0.98 s
  uncovered), is thin by both measures and still passes; it and fridge-1m-1120bb (a 2.7 s "at" over a
  pause, beside a well-covered sentence) keep every verdict of the eight checks at all nine shifts.
- **Open: a held word and "rests".** A sentence declared late after a held first word ("Gooo home",
  declared from 1 s, the "Go" held from 0 s) and filled from its span alone starts its words where the
  span heard alone does, at most 0.4 s before the declared start; "rests" then counts less speech than
  is said (82.5% where the whole-film words gave 87.5%) and can pass where it failed. "Sentence times
  are true" fails the same film, for the late start. This comes from filling holes with words heard in
  a span, not from the 1.8 s rule, and is not narrowed.
- **Nothing found** for a sentence not said, a sentence said wrong and heard wrong alone, or a held tone
  or hum written as a long word: heard alone they give no words, or the wrong ones, and still fail.

No further rounds. Verifier suite: 327 passed, 1 skipped, 6 expected failures (one new test).

# Eighth disclosed fix: a window's label read in part during a camera move (2026-12-02)

A fix: the test failed honest films with a window by where a sample fell in a camera move. It changes
how a loose entry (change 6) excuses a term (`checks.part_of_label`, `misread`, `word_references`; rule 4
in `close_phrases` now counts labels read whole only), documents it in `CHECKS.md`, and adds fixtures to
`fixtures/build.py` and tests to `tests/test_checks.py`. Evidence and scripts:
`~/drafts/studio-rewrite/build/verifier-3/part/`; the frames: `~/drafts/studio-rewrite/build/looks/fix/reader/`.

## What was wrong

Change 6 excused a window's label only where the reader read the label whole, as a phrase of its own.
On frames of a camera move the reader often does not: in the `loan` film's first zoom into the desk
window (frames 121-154, 4.02-5.12 s) it read "Item barcode" whole on 24 of 34 frames on paper, 23 on
night, 24 on cut, and on the rest "barcode" alone or "Iltem barcode" (Geist's capital I is a plain bar).
"barcode" is a term introduced at 18.57 s, so a film failed "term introduced before use" when its 4.50 s
sample fell on such a frame: on paper it did not, on the dark grounds it did. The same film passed or
failed by chance; the film should not bend to the reader.

## What replaced it

In a loose entry's view, a phrase is also excused as **part of a label** when:
- its words are a run of the label's words, each read as one word of its own, as itself or with its
  bar-like letters (i, l, 1, j) each read as one or two of them, and not all of them read as themselves
  (that is the whole label, judged as before); the term's own words are the label's words read exactly;
- each word read stands where the declared box at that moment puts that word of the label, within the
  tolerance change 6 uses (centre within 0.25 of the text height on each axis; height within 25%), and
  its width within 25% too, word by word; the word places come from whole frames of the window, its
  outline verified, where the label was read whole, each word of it as a word of its own;
- at the place of each of the label's words not read, nothing is read, or one word that is that word
  misread as above, in its place; another word, or a mark, there is not allowed;
- where the frame's edge cuts a label's word (the second zoom into the desk window runs the window off
  the frame's left edge, and the reader reads "tem" for "Item", or a stroke of its "m" as "1"), what is
  read against that edge, inside the part of the word's place still in the frame and at its height, may
  be the word's end (cut on the left or top) or its start (cut on the right or bottom), its bars misread
  as above, or one bar alone; it is not a word of the label (it is never the term, nor marked for the
  judges).
Everything else of change 6 holds: a whole entry of the window seen drawn, the term anywhere else still
counting, said early still failing. Rule 4 is stricter: only labels read whole count as the window's
other labels in place. Whole entries (change 5) are unchanged.

**Stricter:** rule 4 counts only labels read whole (before, only whole labels could be read in place at
all, so this changes nothing that passed). **More lenient:** a term in a label read in part, where its
words stand.

**What a cheat gains over change 6:** the term alone, shown exactly where a verified window has it as
part of a declared label of two words or more, at that word's size and width, without the label's other
words legible on that frame (at their places: nothing, the same words with their bar letters misread,
or, where the frame's edge cuts one, a piece of it), while at least one in three of the window's other
labels in view are read whole in place.

## The zoom frames

The saved frames of the first zoom into the desk window (`reader/as-shipped/`, as the test decodes a
shot), each judged for "barcode" with the film's own manifest and whole frames (`part/png_table.py`):

| Ground | frames, all declared | "barcode" read | excused before | excused after |
|---|---|---|---|---|
| old paper | 34 | 34 | 24 | 34 |
| night | 34 | 34 | 23 | 34 |
| cut | 34 | 34 | 24 | 34 |

The frames not excused before read "Iltem barcode" or "barcode" alone; after, every one is.

Every frame of the `loan` film before "barcode" is said (554 frames, 0-18.47 s), each read as a shot
is and judged for "barcode" (`part/every_frame.py`), so that a sample falls on each frame of both zooms:

| Ground | "barcode" read | not excused before | not excused after |
|---|---|---|---|
| old paper | 278 | 22 | 3 (frames 6-8) |
| night, high title | 277 | 19 | 2 (frames 7-8) |
| night, low title | 277 | 20 | 2 (frames 7-8) |
| cut, high title | 277 | 19 | 2 (frames 7-8) |
| cut, low title | 277 | 19 | 2 (frames 7-8) |

Frames 6-8 (0.20-0.27 s) are on no declared screen: the window is on screen as it fades in, and the
film's first entry starts at 0.2667 s, just after frame 8 (8/30 = 0.26667 s). That is the film's
declaration, not the reader, and this fix leaves it failing. The last failures it fixed were frames 281
and 283 of the second zoom, where the window runs off the frame's left edge ("tem barcode",
"1 barcode"): that is the edge rule above.

## Tests

`fixtures/build.py`, `Spec.close` "part": a window whose first label is "easing curve", whole, then close
with "curve" not drawn (`part_label`): before this fix it failed the term check, after it passes. Failing,
before and after: "easing speed" where the label stands (`part_beside`); "easing" with another word,
"lines", where "curve" stands (`part_far_word`); "easing" alone in the window where no label has it
(`part_elsewhere`); "easing" where the label has it, half as large again (`part_wrong_size`). The
dishonest fixtures of changes 5 and 6 still fail.

Unit tests of the rule word by word, of the misreading, of a misread word that is never the term, and of
a label's word cut by the frame's edge.

Verifier suite: 358 passed, 1 skipped, 6 expected failures.

## Review

Breaker rounds (GPT, read-only, given the diff, the standard and the tests; it reproduced each case with
the real matching functions and OCR boxes it set).

Round 1, on a version that let a label's word be misread by any one letter: (1) another real word one
letter away passed as a misreading ("Stem barcode" for "Item barcode", "Load status" for "Loan status",
excusing "load", a term not in the label); (2) at a lost word's place, several words, three times the
height and displaced, passed as long as they spelled that word; (3) a word read with two ("Item:barcode")
shared one box between them, so a word could sit anywhere in it; (4) a word's width was not checked
("barcode" 2.8 times as wide passed); (5) some honest readings still fail ("Item bar code", "ltemm").
Closed: a misreading is only the reader's confusion of bar-like letters (i, l, 1, |, !, j for one another,
or one read as two); at a lost word's place, nothing or one word, misread so, in its place; a word read
with two places nothing; each word's width is held to 25% as its height is. Tests. (5) is open, below.

Round 2: (1) the term alone where the label has it, in a still close shot too, passes: that is the
allowance itself (below, "what a cheat gains"); (2) the bar-letter misreading still excused a term not in
the label ("Mall status" against a verified "Mail status", term "mall"); now the term's own words must
be the label's words read exactly; (3) the misreading collapsed runs of bars on both sides
("lllllllltem" passed for "item", "flng" for "filing"); now each bar of the label's word is read as one or
two bars, every other letter as itself; (4) a mark with no letters ("!") at a lost word's place slipped
past the guard; now every word of the phrase must be one word; (5) "!" and "|" can never be matched (the
reader's words lose them), so the rule names only i, l, 1 and j; (6) two unit tests of change 6 called
the new word places on an incomplete stand-in; fixed. Tests for each.

Round 3: (1) the term rule asked only whether the term's spelling was somewhere in the label, so a word
misread into a spelling the label holds elsewhere ("Mall mall" against a verified "Mail mall") excused
"mall" at "Mail"'s place; now a word misread into another of the label's words is not part of the label;
(2) the text the judges read marked a label read in part whole, misread word and all ("[window label:
Mall status]"); now only the label's own words are marked and a misread word stays plain text; (3) a word
of two letters ("lD" for "ID") could not be misread at all; the length limit is gone (only bars change).
Round 3 also found nothing in the new cache key, and no change to whole labels or to change 5's whole
entries from the term rule. Tests for (1) to (3). No further rounds.

## Open

- **Readings the rule does not take** (round 1): a label's word split in two ("Item bar code"), or misread
  other than in its bar-like letters ("ltemm"), or read joined to the next ("Item:barcode"), is not part
  of the label, and a term in it fails as before this fix. On the `loan` zoom none of these occurred.
- **The edge rule was not reviewed by a breaker.** It was added after round 3, when every frame of the
  `loan` film was judged (below) and the second zoom's frames 281 and 283 failed on "tem" and "1" at the
  frame's edge. It allows, at a label word's place that the frame cuts and only against the edge, a
  piece of that word's end or start, or one bar.
- **A deliberate deletion looks like a lost word** (round 2): a still close shot that draws only the term,
  where a verified window has it as part of a label, passes; nothing on one frame tells a word the reader
  lost from a word never drawn. That is the allowance disclosed above.
- **A window not declared is not excused.** A label on screen before its sentence, on a window no
  `screens` entry covers at that moment, fails as before; this fix does not touch it. (A second ground,
  a real film that failed at three labels, failed for this reason: its windows on screen there were not
  declared at all.)
- **The judges' wording** (round 3): their instruction still says a marked label was "read whole"; a
  label read in part is now marked with only its words read ("[window label: barcode]"). Left as it is,
  so the judges' prompt, and every judgement made with it, stays the same; the marked words are the
  label's own, at their places.
- **The cache key** (round 3, no film attack found): the label places are cached per film and
  measurement held in memory; a caller that changed a measurement's shots in place would read stale
  places. The test never does.

## The eighth fix's edge rule, reviewed (2026-12-02)

One targeted breaker pass (GPT, read-only) on the edge rule alone, asked what a film can show before a
term's sentence by cutting text with the frame's edge that it could not without the rule.

Found and closed:
- **A piece of a cut word counted as another word of the label** (high confidence): with "Discard
  card" declared, "card" against the edge (the end of "Discard") excused the term "card", and "card
  status" from "Discard status card" excused "card status", a phrase not in the label. Likewise a bar
  at the edge standing for "Amount" excused the term "1" of "Amount barcode 1". Now a word that the
  edge rule lets stand at a lost word's place never supplies a word of a term, and is never marked as a
  label for the judges: in a label read in part, a word against the frame's edge is not the label's own
  (`checks.label_word`). Tests: `test_a_piece_the_frame_edge_left_is_never_the_term`.

Left open, with what a cheat gains:
- **Another word cut to the same end** (high confidence it passes; no term gained): "system" drawn
  with "sys" off the frame shows "tem" where "Item" is cut, and is taken as "Item" cut. The pixels are
  the same as the honest frame's; nothing on the frame tells them apart. A cheat gains the label's term
  ("barcode") with a different word's visible end beside it, at the cut word's place.
- **A bar at the edge stands for any cut word** (high confidence; no term gained): one bar letter inside
  the visible part of a cut word's place, at its height, is taken as a stroke of that word, whatever
  its letters. A cheat gains one bar there.
- **A term cut by the edge** gains nothing new: the term is not read, so it is not found, as before.

The two real frames (the second zoom's 281 and 283, "tem barcode" and "1 barcode") are still excused,
and every frame of the `loan` film before "barcode" is said gives the same counts as in the table above.

No further rounds. Verifier suite: 360 passed, 1 skipped, 6 expected failures.
