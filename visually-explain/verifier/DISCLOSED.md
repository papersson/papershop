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
