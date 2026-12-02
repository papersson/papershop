# The measured checks

`checks.run_checks(film)` decides every standard a measurement of the finished film can decide;
`checks.same_pictures(a, b)` compares two films. Each check below names what it measures, its limit,
why the limit is that number, and the fixture in `fixtures/build.py` that proves it fails. Nothing the
maker declares is believed on its own: sentence times are compared with the words the verifier hears,
terms with what it hears and reads on screen, sounds with the effects stem, the film's mix and the
picture.

**What is measured** (`media.py`, cached under `film.work`, which the harness makes fresh and empty for
a timed run, keyed on the film's bytes):
- **Decode facts:** ffprobe facts and the video packets' timestamps.
- **Change and drawn area:** for every frame on a 640x360 grey copy, the share of pixels that changed by more than 10 grey levels. On a 16x9 grid of 40 px cells, which cells changed and which hold something drawn (more than 24 levels from the frame's background colour).
- **Background:** a pixel within 10 grey levels of its usual (median) value in 97% or more of the film's half-second samples is background, and is never counted as drawn, as detail, or as joining movers. This covers a dot grid, a frame or a texture. Anything lit, dimmed, moved or redrawn is foreground, however long it stays on screen (fixture `lamp`, a cast member present all film that dims and brightens). Not 100%, because a shape passing over a dot of the grid changes that pixel for a moment; 3% is about 2 s of a one-minute film, longer than anything passes over one spot.
- **Text on screen:** full-size frames every 0.5 s while the picture changes, and at every still picture, read by `tesseract --psm 11` with word boxes.
- **Sound:** mono 16 kHz audio, ebur128 loudness and true peak, and the share of samples at full scale.
- **Words:** what `Systran/faster-whisper-small.en` at revision `d1d751a5f8271d482d14ca55d9e2deeebbae577f` hears, with word times.

Whisper puts word edges in the wrong place: it stretches a word back over a pause, starts a word late and ends it early. So each heard word is snapped to the voiced audio under it:
- if a voiced run begins inside the word, the word starts there;
- otherwise it extends back through the run it starts in, by at most 0.4 s;
- its end extends to the end of its run, by at most 0.4 s.

Gaps under 150 ms (a stop consonant) are closed first. `media.transcript(video)` and `media.onscreen_text(film)` give the judges the same measurements.

### How speech is located

The two checks that ask where the voice is ("sentence times are true", "quiet otherwise") do not use
the whole-film word times above. Those times put a number into an instant, a word repeated across a
sentence boundary into the rest between the sentences, and a word across a comma's pause, and the
first version of these checks failed honest films for it (five of seven real films in the first runs;
fixed openly after the freeze, see the git log). They use two other measurements instead.

- **Speech, from a trained detector** (`media.speech_probs`): the Silero voice-activity model that
  faster-whisper ships, one probability per 32 ms window. A window at 0.5 or more is speech: Kokoro and
  espeak speech reach 0.98; key clicks, whooshes, white or smoothed noise, tones from 50 Hz to 1 kHz,
  hum and chords never pass 0.37. Next to speech, a window at 0.1 or more is still speech, since an
  onset comes up through 0.1-0.5; dips under 0.15 s are a stop's closure and are closed. The detector
  reads a window in the light of its neighbours, so a steady buzz just before a sentence scores as
  speech beside it: each stretch must also be speech when run through the detector alone, with at
  least 0.3 of its windows at 0.5 (272 stretches of real speech keep 0.69-1.0; that buzz keeps none).
  The detector carries what it has heard into every window after, and over a long film it turns
  sluggish: a soft first word after a rest (Kokoro's "Raft elects..." in two real five-minute films,
  "Third, the..." after 45 s of narration) scores 0.01-0.4 where the same audio after a few seconds
  of quiet scores 0.5-0.9. So each island of sound just before a stretch (within 35 dB of the voice, no
  silence of 0.05 s inside it, at most 0.5 s of it heard), running into the stretch or ending up to
  1 s before it (a comma's pause, as in "Third, the leader..."), is heard alone from a fresh start,
  with the 0.16 s of audio before it. It becomes speech from the detector's first window at 0.5 there,
  if from that window to the island's end every window is at 0.1 or more (no dip) and 0.3 of them at
  0.5. The islands before are tried in turn, up to 2 s before the stretch. The detector reads forward
  only, so a burst, buzz or tone before the word is judged on its own and stays a sound, and one inside
  the word drops the detector under 0.1 within about 0.1 s, so the island is not taken at all (`checks.soft_onsets`; the Kokoro cases in `tests/test_hearing.py`, from clips in
  `tests/voice`). For timing, a stretch is then cut back to where the audio is within 35 dB of the voice (as for the
  words above): the detector runs on about 0.05 s past a voice's end and bridges a quarter-second rest
  between two sentences; the level marks both silences exactly. On the real films the detector's edges
  lie within 0.2 s of the declared ones; its onset is late by 0.02-0.06 s (median), up to 0.19 s on a
  weak first word.
- **Each sentence heard alone** (`media.rehear`): the declared span, widened by 0.4 s on each side
  (the 0.3 s tolerance, so a span declared that much late still holds its first word, plus 0.1 s for
  the recogniser to hear that word whole), is cut out and given to the same pinned recogniser alone.
  Speech in the widening that belongs to another sentence (detected there, from up to 0.25 s before
  the detector's onset, through loud audio) is silenced first, so a neighbour's first or last syllable
  is not taken for a word said before or after this sentence. Spans run in ten worker processes and are
  cached by their audio.

Words heard alone are compared with the declared words after `words()` (lower case, every number one
token) and only these further equivalences: a unit's short form and its word ("nm", "nanometer",
"nanometers"); a word the recogniser writes joined where the text has two ("shortlist", "short list"),
as `words()` already reads a hyphen as a space; a number heard as the word that sounds like it ("2" as
"too", "to", "for", "won", "ate"); and the two below ("Written forms"), which apply to both checks.
Nothing else: a different word is a different word, however alike they sound.

### Written forms

The recogniser writes some spoken words in a written form. Before `words()` reads what was heard,
these are read back as the words said (`checks.WRITTEN`), each one seen on real speech through the
pinned recogniser:

| Written | Read as | Seen |
|---|---|---|
| `°C` after a number | "degrees celsius" | "4°C.", "10°C." in a real film (fridge-5m-1112ba, Kokoro, whole-film transcript) |
| `°` | "degrees" | "4°." in the same film |
| `$` before a number | "<number> dollars" | "$5." for "It costs five dollars." (Kokoro); "$10 .50" for "ten dollars and fifty cents" (Kokoro, espeak) |
| `%` | "percent" | "50 %", "15 %", "75 %" (Kokoro, espeak); already in `words()` |
| `&` | "and" | "R &D", "Q &A" (Kokoro, espeak); already in `words()` |

Not listed, because the recogniser did not produce them on speech in either voice (evidence:
`~/drafts/studio-rewrite/build/written-forms/heard*.json`, 74 sentences in each voice): `²` and `³` ("two squared",
"x squared", "ten centimeters cubed" are written in words), `°F` ("212 degrees Fahrenheit"), `+`, `=`,
`×`, `÷`, `<`, `>`, `/` ("1 over 2"), `€`, `£` ("50 euros", "40 pounds"). "Ten dollars and fifty cents"
still loses "and" and "cents": the cents come as a separate token, ".50".

The declared text is read back the same way, in both checks: a declared "$5" is "<number> dollars",
"4 °C" is "<number> degrees celsius", "4°" is "<number> degrees" ("%" and "&" were already read on both
sides by `words()`). A voice that says less fails: Kokoro's phonemiser has no sound for "°", and
fridge-5m-98ba82's "-10 °C" is spoken "to ... C", heard "degrees C.", which is not "degrees celsius".

**Letters said one by one** (`checks.spelled`). A stretch of single letters in the declared text
compares equal to the same letters heard joined, in the same order, when the recogniser wrote them in
capitals: declared "U U U", heard "UUU"; declared "A U G", heard "a UG" (any stretch of two or more of
its letters). The other way round, single letters heard one after another compare equal to a declared
word that is exactly those letters written in capitals, and nowhere in the text in lower case ("CAT means cat." holds the word said whole, so neither is letters): declared "GUU", heard "G .U .U.". Nothing else:
"GUA" or "UGU" for "G U U" is still a different word, and so is a word in lower case on either side:
declared "C A T", heard "cat" (the word said whole), or declared "cat", heard "C, A, T". Case is kept for each word the recogniser writes, so a heard "CAT" lets only itself stand for letters;
the declared side is judged per text (the film for the narration check, the sentence for times). Capitals are
the only evidence of spelling: the recogniser writes letters said one by one in capitals and a word said
whole in lower case on every case measured, but nothing else tells them apart, so letters it wrote in
lower case ("ug" for espeak's "A U G") are not taken as spelled, and a word declared in capitals and
said whole ("TCP" said as one word) would pass. The same hole the other way round: a pronounceable
acronym declared as spaced letters and said as a word passes, because the recogniser writes it in
capitals either way: declared "N A S A supports N A T O.", espeak saying "NASA supports NATO." as two
words (`test_acronym_said_as_a_word_fails`, a strict expected failure). Closing it would need a list of
forms that may be spelled or a rule on how long a spelled letter lasts, and either would fail honest
films in voices nobody has measured; what passes is the same letters naming the same thing.
A word the text has both joined and spelled out is left as heard. Seen: "UUU", "GUU", "a UG" in a real
film (mrna-vaccine-1m-da6101, Kokoro); "TCP", "UDP", "DNS", "HTTP", "a TP" for the letters spoken
apart (Kokoro, espeak); "G .U .U." and "G, U, U" for letters said one by one.

Measured on z840: a 31 s fixture in about 9 s, the real one-minute film in 13 s.

## The real film

`~/drafts/studio-rewrite/baseline/hash-collisions-old-studio.mp4` is a 68 s film from the old Studio,
spoken by Kokoro. Its scores fix the limits for the voice. The film is 960x540, so it rightly fails
"plays as a film" and "really 1080p". Everything else passes:

| Check | Real film | Limit |
|---|---|---|
| Word error rate | 0.6% | 15% |
| Sentence times | within 0.02 s | 0.3 s |
| Speaking rate | 218 a minute | 240 |
| Fastest 15 words | 241 a minute | 265 |
| Speech fills | 68%, longest stretch without a rest 18 s | 85%, 35 s |
| Longest still silence | 2.4 s | 4 s |
| Speech coverage | 71% | at least 50% |
| Quiet otherwise | clean | 30 dB under the voice |
| Loudness | -16.0 LUFS, true peak -1.6 dBTP | -20 to -12 LUFS, +1 dBTP |
| Pictures repeating | 0% | 30% |
| Two movers | 13% of the worst second | 60% |

## Delivery

**plays as a film.** 1920x1080, at least 29.97 frames a second (NTSC's "30"), an audio track of at
least 24 kHz, video and audio lengths within 0.5 s. 0.5 s is the longest mismatch that is still a
muxing slip, not a missing piece. Fixture: `p720`.

**one stream each, constant frame rate.** Exactly one video and one audio stream. The first frame's
timestamp is within half a frame of zero, and no two neighbouring frames are further than 2 ms from
1/fps apart. 2 ms covers a container's timestamp rounding (an honest x264 film strays 0.0 ms); a
dropped or held frame is 33 ms. Fixtures: `vfr` (every 7th frame dropped; also fails "plays") and
`two_audio`. A stream-copied loop also fails it (`looped`, 21 ms at the joins).

**long enough.** The film runs at least 95% of the length asked for, and at least 110 words per minute
asked for are heard. 95%: the length cannot be exact before the voice exists, and the voice is never
sped up to fit, but a 1-minute film may not be 54 s. 110 words: the real film says 168 words in a
1-minute request (148 a minute over its 68 s); counting heard words means silence cannot pad the
film. Fixtures: `novoice` (keys only) and `short_asked` (0.56 min asked of a 31 s film).

**really 1080p.** Every sampled full-size frame is shrunk to 960x540 and enlarged back. For each 120 px
region that has edges and is not background, the detail is what the round trip loses on its edges,
as a share of their contrast. Dividing by contrast means faint or soft drawing is not mistaken for
low resolution. The median region must lose at least 0.15. Taking the median means one sharp strip
cannot vouch for a film that was scaled up.

Measured on native 1920x1080 stills from the film maker's rasterisers
(`spikes/raster/stills/*-full.png`: a title, code and a drawn object): resvg 0.240, skia 0.234,
blend2d 0.238. The same stills shrunk to 960x540 and enlarged back: 0.086 bicubic, 0.071
bilinear, 0.108 Lanczos (the sharpest upscaler, so the hardest to catch). 0.15 sits between them,
with about 40% of margin either way. The old measure in grey levels scored the same native stills
24.8 to 25.6 against a limit of 20, too close; a soft vector circle scored 16.8 on it. Fixtures:
`p540up` (0.091), `dressed_p540up` (0.094); the real 540p film 0.070. The honest fixture, Pillow drawing through x264, scores 0.239.

**really 30 frames a second.** Per grid cell: frames where more than 5% of the cell changed (a typed key
changes less). A cell with at least 6 such frames, 90% of them on one phase of every k-th frame
(k = 2 to 6), is locked. The film fails when locked cells hold half or more of all the changes:
the picture was drawn at 30/k fps and repeated. Done per cell, a small thing moving on every frame
in a corner cannot cover for the rest. Honest 0% locked (the real film 0%); 10 fps 100%; 10 fps
with the breaker's square sliding on every frame, still 100%. Fixtures: `fps10`, `dressed_fps10`
(both also fail "sounds", since keys land up to two frames from their change).

**no empty frames.** A frame is empty when less than 0.2% of it is drawn (about one short word at
1080p), background left out. A run of empty frames holding more than 0.5 s of speech fails. 0.5 s
because the real film's first picture arrives 0.35 s into its first words, which is ordinary
staging. Fixtures: `blank` (2.5 s blank while speaking) and `dressed_blank` (the same, under the
breaker's dot grid).

**manifest is coherent.** Chapters start at 0, meet within 0.05 s, end within 0.5 s of the film's end;
sentences are non-empty, in order, overlap by no more than 0.05 s, and lie inside the chapter they
name. 0.05 s is rounding slack. `model.load_film` already refuses non-finite numbers, unknown chapters
and two sounds declared at exactly one time (test: `test_one_time_declared_twice_is_refused_at_load`).
Fixture: `incoherent` (also fails "sentence times").

## Words

**voice says the narration.** Declared sentences and the transcript are lower-cased, punctuation is
dropped, and every number becomes one token however it is written or spoken ("1990" = "nineteen
ninety", "1,024" = "ten twenty-four"). They are then aligned word by word. Overall word error rate at
most 15%. No sentence may have more than half its words wrong, and a sentence under four words may
lose only one, so an invented sentence of any length cannot hide in a long film. Real film 0.6%,
honest fixture 2%, two of six sentences replaced 34%. With Kokoro at 0.6%, 15% has a wide margin; it
stays there because a recogniser mishears jargon ("SYN-ACK", "HMAC"), and the per-sentence rule does
the catching. Fixture: `narration_differs`.

A hole in the whole-film transcript is filled, and nothing else (`checks.holes`, `holes_heard`, done
once before every check, so "no dead air" and the other checks that read the words read the filled
transcript too): where a stretch of detected speech ("How speech is located") lies in a declared
sentence and the recogniser's whole-film words cover less than 10% of it or leave a run of 1.0 s
uncovered (words over 1.8 s left out), and in a sentence a word over 1.8 s lies over whose stretches
the words cover under 50% or leave 0.5 s uncovered, that
sentence's words are the ones it is heard saying alone (as for "sentence times are true"), in place of
whatever the whole-film pass wrote inside its span. The recogniser decodes a film in 30 s windows; where
one ends on a timestamp inside speech it can skip to after it, writing nothing there, or one word
stretched over seconds: a breaker's film got "with" from 49.2 to 57.5 s over three sentences, and the
same film 0.5 s later had none (DISCLOSED.md, seventh fix). On the 16 real films, each heard at nine
places in time, no word of the narration lasts over 1.64 s, covered stretches run from 26% up with no
uncovered run over 0.82 s, and dropped ones are under 10%; backprop-5m-d427ee's whole-film pass
wrote nothing for 7.5 s of speech, two sentences that heard alone are word for word. A sentence declared
over silence or noise has no detected speech and so no hole, and speech in a hole that is heard alone as
other words still fails (`tests/test_written.py`, `tests/test_hearing.py`).

**sentence times are true.** 0.3 s is the delay at which a viewer notices the picture leading or
trailing its words. Against detected speech and each sentence heard alone ("How speech is located"):
- every stretch of detected speech lies in a declared sentence, give or take 0.3 s;
- every sentence begins and ends at its own detected speech within 0.3 s; every sentence, since the
  detector's edges are within 0.2 s on every real film (the first version allowed one in twenty up to
  0.9 s, because the recogniser's times needed it);
- each span heard alone says its sentence: at most half its words not heard (one, under four words),
  as in "voice says the narration";
- its first and last words are heard as themselves, with nothing heard before or after them. When the
  recogniser mishears an edge word (into up to two other words, or none: "red's" as "reds", "colours"
  as "colors", "b's" as "bees" on real films, 7 of 317 sentences), the next word in must be heard as
  itself, and the voice must run from that word to within 0.3 s of the declared edge with no silence
  of 0.08 s or more. A word said apart cannot lend the sentence its edge: "Wrong.", a 0.3 s rest, then
  "beta gamma...", declared as "Bring beta gamma...", fails. 0.08 s: within a sentence Kokoro and
  espeak leave a silence of 0.08-0.15 s between words 2 to 16 times a film, and a substituted word
  set 0.1 s apart (the reviews' cases) is caught.

Real films within 0.21 s, honest fixture 0.01 s. Fixtures: `shifted` (all 0.5 s late); the cases in
`tests/test_hearing.py`, honest (declared 0.25 s late, ending 0.25 s early, a quarter-second rest, a
number and unit, a comma's pause, keys in the rest) and dishonest (0.5 s late, noise or a buzz
declared as part of a sentence, a neighbour's word taken or given, another word standing in for the
first one, keys or noise over an onset). With quiet otherwise it costs 15 s for a one-minute film and
51 s for a five-minute one the first time, almost all of it re-hearing (the recogniser pads every
excerpt to 30 s, about 0.5 s of work per sentence over ten workers, plus 7 s to start them), and under
half a second a minute once the re-hearing is cached. The first version cost 0.1 s.

**is about the request.** The request's content words (three letters or more, minus function words and
request verbs such as "explain" or "show") are looked for in the transcript, matching on the first
five letters ("collisions" ~ "collision"). At least two must be heard, or one when the request has
only one or two. Requests carry instructions ("without equations", "to a curious child"), so a film
on the subject need not say most of their words. Two still separates a canned film: the real film
says 3 of its request's words, the honest fixture 4, and a film on another topic none. The judges
remain the main guard against an off-topic film. Fixture: `off_topic` (the honest film delivered
for "Why is the sky blue on a clear day?"); test: the sky request with "child" and "without
equations" passes on a film that says "sky" and "blue".

**does not repeat itself.** At most 20% of the transcript's 8-word runs may have been said earlier in
the film. Eight words is a phrase, not a common pair. Pictures count as repeated only in runs: the
still pictures (text blanked; consecutive identical ones counted once) are listed in order, and a run
of three of them shown again in the same order, 10 s or more later, repeats. At most 30% of the still
pictures may belong to such runs. One diagram that stays while its labels, values or lighting change
is one picture, not a repeat (fixture `diagram`, which passes). Returning to an overview once is a run
of one. Three copies of the honest film repeat 65% of word runs and most of their pictures. Fixture:
`looped` (also fails the timing, term and sound checks, which see the copies as late repeats).

## Room to breathe

**not rushed.** Heard words per minute of heard sentence time, at most 240. The brief guessed 150 to 175
for Kokoro at natural speed; the real film measures 218 on this definition, so 240 is 10% over the
natural voice. A 1.15x speed-up of that voice fails. The honest espeak fixture reads 162; sped up 1.6x,
256. Fixture: `spedup` (the time saved goes into the gaps, so only the rate differs).

**no rushed stretch.** The speaking rate over every run of 15 heard words, whatever the manifest calls a
sentence. Each pause between words counts up to 0.25 s and no further. A sped-up voice shortens its
pauses below that, so they shrink with it. A longer rest adds nothing past 0.25 s, so more breathing
room can only lower the rate, never raise it; a test pins that at pauses of 0.2, 0.69, 0.70 and
2.0 s. At most 265: the real film's fastest stretch is 241, so 265 is 10% over the natural voice's
fastest moment. Honest fixture 193; its two fastest sentences sped up 1.6x, 282 (the film overall
stays at 175 and passes "not rushed"); the whole voice sped up 1.6x, 280. Fixture: `rushed_stretch`.

**rests.** At least 0.25 s between consecutive heard sentences, for all but one in ten. A rest of
1.0 s or more at least every 35 s (the film's start and end count). Speech fills at most 85% of the
film. 0.25 s is the shortest pause heard as a breath; one longer rest about every 30 s is the owner's
rhythm, plus 5 s of slack. The real film: 68%, 18 s. Fixture: `norests`.

**no dead air.** No stretch longer than 4 s with neither speech nor any change on screen, and speech
covers at least half the film. The real film's longest still silence is 2.4 s, and its rests run
1-2 s; 4 s is beyond any rest and short of a padded ending. Its speech covers 71%. Fixture:
`dead_air` (8 s still and silent after the honest film).

## Terms

**term introduced before use.** For each declared term:
- no earlier sentence's declared text contains it;
- the verifier does not hear it before its introducing sentence starts;
- the sentence both declares and audibly says it;
- OCR of sampled frames does not read it on screen before the sentence starts, except as a label of a
  declared screen (below).

Matching is on whole words as written, numbers left alone ("point" in "boiling point" is a word, not
a number as in `words()`), allowing a plural ("net" does not match "network"; "nets" matches). The
recogniser writes a compound joined, hyphenated or apart, so a term's words may be heard joined
("b tree" as "btree"), and one of its words may be heard split once into parts of two letters or more
("fanout" as "fan-out" or "fan out"): the same letters in the same order. "fans out" or "fan that turns
out" is not "fanout".
A film that declares no terms passes, with the note that the judges look for any term used without
explanation.

**A window's labels** (decided 2026-12-01: a real window may show all its labels before their
sentences). A frame that shows the term before its sentence is excused only when the film declares a
screen (`film.json` `screens`, INTERFACE.md) shown at that moment (from its start, up to but not at its
end), and on that frame, read again whole (`media.frame_words`): the window's outline is drawn along the
declared box (`checks.outlined`: a step of more than 24 grey levels within 6 px of each edge, along 90%
of each side, the box 8 px or more inside the frame), and every place the frame shows the term lies
within a phrase that is one of that window's declared labels: words read one after another on one line,
a space apart, every word of the phrase wholly inside the box, and the phrase's words exactly the label's
(`checks.phrases`, `label_phrases`, `on_a_window`). So the same word in a sentence inside the window ("A
quorum approves..."), joined to a label ("Name:quorum"), in another window or outside any window still
counts. The windows shown at once may cover at most 75% of the frame, may not overlap, and hold at most
80 labels together. Speech is not touched: a term heard before its sentence fails as before. Fixtures:
`window` passes; `window_undeclared`, `window_wrong_box`, `window_not_a_label`,
`window_label_not_read_whole`, `window_too_late`, `window_term_spoken_early`, `window_and_label_early`
and `label_called_a_window` (a term written on the picture, a window declared around it, none drawn)
fail; `test_a_term_is_excused_only_inside_a_whole_label` and the tests after it hold the places. The
script judge's on-screen evidence marks each label read this way, `[window label: …]`, at every frame
read while a screen is declared (`checks.window_onscreen`), and the judge is told that marked text is not
a use of a term; unmarked text, or a word said, is.

**The same window, wherever the camera is** (decided 2 December 2026: a close shot of a real window,
and the window on its way there, is still that window). A loose entry (`window`, `view`, `to`;
INTERFACE.md) excuses a term read before its sentence inside its view only when (`checks.close_phrases`,
`in_place`, `references`):
- a whole entry of the same window was seen drawn where declared (`outlined`, on any of its sampled
  frames) and showed the label there, read whole as a phrase of its own: its place and size, as a share
  of that box, is a reference place of the label;
- every place the term is read lies in a phrase equal to the label, read whole, all of it inside the
  view;
- the place agrees: mapped through the loose entry's box at that moment (`Screen.box_at`, a straight
  line from `box` to `to`), the reference place lands within 0.25 of the text's height of the phrase,
  centre to centre on each axis, and the phrase's height is within 25% of the mapped one;
- the window is there, not one label of it: of the window's other labels whose reference place the box
  puts wholly inside the view (exactly inside, no slack), at least one, and at least 30%, are read in
  place too, each read whole.
- **A label read in part** (the eighth disclosed fix; `checks.part_of_label`): on frames of a camera move
  the reader often loses a word of a two-word label, or misreads it ("Item barcode" read "barcode", or
  "Iltem barcode": a capital I drawn as a bar). The term is then excused too when its phrase is a run of
  the label's words, each read as one word of its own, as itself or with its bar-like letters (i, l, 1, j)
  each read as one or two of them, and not all read as themselves; the term's own words are read as the
  label's words exactly; each word read stands where the box puts that word of the label (its place on a
  whole frame where the label was read whole), its centre within 0.25 of the text height, its height and
  width within 25%, word by word; and at the place of each of the label's words not read, nothing is
  read, or one word that is that word misread so, in its place, or, where the frame's edge cuts that
  word, against the edge and inside the part of its place still in the frame, the word's end or start
  (misread so) or one bar alone ("tem" for "Item"). Rule 4 counts only labels read whole.
  On the `loan` film's first zoom into the desk window (34 frames, 4.02-5.12 s; paper, night, cut), the
  reader read "Item barcode" whole on 23-24 frames and the rest in part; before this fix the term was
  excused on 23-24 frames of 34, after it on all 34, on every ground.
On honest renders (the plugin's `loan` film and its 33 window scenes, declared for every frame a window
is on screen; 2,836 label reads in loose frames at a reference place, moving and fading ones among
them; DISCLOSED.md, sixth change): place error p99 0.15 of the text height, height ratio p0.1-p99.9
0.36-1.13; 80 reads (2.8%) fall outside the tolerance and are not excused, most of them a grid's
column head read with its cell, or one split scene. Of the other labels in the view, the share read in
place is 0 for 3 reads of 2,731 and at least 0.3 for the rest; 20 reads had no other label in the view. The limits of whole entries
are as above; at every moment no two entries, each its box clipped to its view, overlap. Fixtures:
`window_close`, `close_in_a_half` and `window_moving` pass; `close_never_whole`, `close_term_in_text`,
`close_split_other_half`, `close_prose_window`, `close_box_off`, `close_box_too_large` and
`close_lone_label` fail.

## Picture

**picture moves with the words.** A sentence moves the picture if, from 0.5 s before it starts to its
end, some frame changes by more than 0.01% of the frame. At least 80% of sentences must, and no still
stretch may hold more than 8 s of speech, about two sentences. The real film: 94% of sentences.
Fixture: `frozen` (also fails 1080p, since its sharp parts never change, and sounds).

## Attention

**one thing moves at a time.** In each frame, grid cells where more than 2% changed are grouped,
joining neighbours and drawn cells between them, so a large shape moving shows as one thing.
Background is never drawn, so the breaker's dot grid no longer joins two movers. A frame is split
when the two largest groups are at least three cells (about 360 px) apart and less than half the
drawn picture is changing (a cut or fade changes it all at once). The film fails when 60% of the
frames in any one-second window are split: a cross-fade lasts under 0.6 s. Honest 0%, the real film
13%, two movers 100%. Fixtures: `two_movers`, `dressed_two_movers`.

## Sound

**sounds on their frames.** A film that declares sounds delivers `sfx.wav`, the effects alone and as
long as the film (`Film.sfx`).
- **Length:** the stem is within 0.5 s of the film's length.
- **Each sound once:** no two declared times are within half a frame of each other.
- **A change to sync with:** each declared sound has an onset in the stem (a tenfold jump in
  high-frequency energy) within 0.1 s, and a visible change within two frames.
- **On its frame:** the stem's onset is within one frame (1/30 s) of that change. Picture and sound
  are compared to each other, not each to the declared time.
- **In the film's own audio:** a matched filter of the stem's event (high-passed, -5 to +40 ms)
  against the mix stands at least 6 times above the filter's spread elsewhere in the surrounding
  half second. Near the film's start or end the window is padded with silence, and only real audio
  counts towards the spread (test: a key 0.1 s into the film is found). That is within 3 ms of the stem's timing, since they share one timeline, and at a gain
  of 0.6 to 1.6 (the mix may be normalised by up to 4 dB). Keys typed under narration score z 8 to
  64 at gain 0.72 to 1.02. Unrelated events at the same times scored up to z 23, but at gains of 0.81
  and 0.87 only twice in 12. So 95% of sounds must be present, and a fake cannot reach that by
  chance.
- **Everything declared:** every onset in the stem is declared.
- **Nothing else in the stem:** it is silent (under -50 dBFS) except from 30 ms before to 300 ms after
  each sound.
- **Typing:** if the request asks for typing, there are at least 10 key sounds.

A film that declares no sounds and is not on a typing topic passes if its stem, when there is one, is
silent. Fixtures: `keys_late` (3 frames late), `speechkeys_silent` and `speechkeys_other` (the
breaker's keys declared inside the narration over a silent or an unrelated stem), `dup_sounds` (one
key declared ten times a millisecond apart); `keys_under` (typing under narration) passes.

**quiet otherwise.** No 50 ms stretch may come within 30 dB of the voice's level (the 95th percentile
of detected speech), between sentences or inside one, unless it is:
- detected speech inside a declared sentence (give or take 0.3 s), or up to 0.25 s of loud audio
  running without a break into such speech: the detector scores the first windows of a real onset
  0.005-0.1, no higher than noise, for up to 0.2 s on Kokoro's weak first words;
- a declared sound, from 30 ms before to 250 ms after it, that the effects stem holds at that moment
  (above -50 dBFS) and that leaves nothing within 30 dB of the voice once the stem, scaled to fit, is
  subtracted from the mix: a key excuses itself, not noise under it or in its place.

Thirty dB under the voice is where a sound stops being heard over a phone speaker in a quiet room.
The real films are clean. Fixtures: `whoosh`; the noise, buzz, bed and key cases in
`tests/test_hearing.py`.

**loudness.** Integrated loudness from -20 to -12 LUFS; under 0.01% of samples at full scale; true peak
at most +1 dBTP. -16 LUFS is the usual target for speech on phones (the real film is -16.0, peak
-1.6 dBTP). AAC lifts the true peak of clean audio just over 0 dBTP (the honest fixture +0.1). The
clipping variant: -5 LUFS, 0.36% at full scale. Fixture: `clipping` (also fails sounds: its keys are
clipped out of shape).

## Cast

**pictures not shared** (`same_pictures(a, b)`). From each film, its distinct still pictures (a third
of a second without change), with text and background blanked. A film that never settles uses its
sampled frames instead, so constant motion still gets a verdict. Each picture is cropped to what is
drawn and scaled to 32x32, keeping its aspect. Two pictures match at overlap 0.7 or more in any
mirroring, with aspects within 1.25x, so moving, resizing or mirroring the same drawings does not
hide them. The films fail when more than half of either film's distinct pictures match. A shared
house element such as an editor frame is allowed: the different-drawings fixture shares exactly half,
its editor box. Fixtures: `other_words` (100%) and `other_words_shifted` (the same drawings 200 px
to the right, 100%) fail; `other_drawings` (50%) passes.

## What is not closed

- **Noise running straight into a word:** up to 0.25 s of noise ending exactly where the voice begins
  passes both checks, and a sentence may be declared from the noise's start (0.18 s in the test case).
  The detector cannot tell it from the onset it hears late. The first version passed it too. A soft
  first word found by hearing it alone gets the same 0.25 s, counted from where the detector alone
  first hears speech in it.
- **A short sound inside a soft first word:** heard alone, the detector carries speech over a sound
  inside a word for a few windows before it drops under 0.1, so a tone or noise of about 0.1 s between
  the syllables of a soft first word the long reading missed can be taken as part of it (0.12 s of
  440 Hz is not: `short_tone_inside_a_soft_start`). And each part of a word found this way is an onset
  with its own 0.25 s allowance, as every onset has: "Thi", 0.08 s of silence, 0.2 s of 440 Hz, "rd"
  passes (the third review), where before this fix it failed. The same sound before a word the long
  reading does hear passed before and passes now.
- **A soft first word the detector does not hear whole:** a soft first word is found only if, heard
  alone, every window from its first one at 0.5 stays at 0.1 or more. A hesitation of 0.05 s inside it
  can drop one window under 0.1 ("Third" with 0.05 s of silence inserted: 0.083), and the word is then a
  sound, as before this fix. So is a soft first word followed by a pause of more than 1 s, or found
  more than 2 s before the speech the detector did hear.
- **A music bed only under speech:** it is under detected speech, so quiet otherwise allows it. One
  that runs on through the rests fails.
- **A speech-like buzz against a sentence:** a 140 Hz buzz with a 5 Hz vibrato is speech to the
  detector even alone. Placed straight after a sentence with the span stretched over it, or straight
  before one with the span stretched back, it passes in the espeak voice (not in Kokoro's). The first
  version caught the first of these and not the second. Comparing the declared end with the end of
  the last word as heard alone would catch it, but the recogniser ends a last word early: by more than
  0.3 s on 15 of 317 real sentences, and on an honest espeak case, so that guard is not used.
- **Another word for the first or last word, said straight into the sentence:** a word that runs into
  the sentence with less than 0.08 s of silence stands in for a misheard edge word ("Wrong beta...",
  declared "Bring beta..."). The times are then true of the voice; whether the word is right is the
  narration check's business, which allows one wrong word in a short sentence.
- **A word the recogniser cannot hear in this voice, at a sentence edge with a pause beside it:** a
  misheard edge word next to a silence of 0.08 s or more fails an honest sentence.
- **Speech-alike sounds:** a key sound declared exactly on a picture change and also mixed into the
  film passes, as it should. The checks cannot tell whether it sounds like a key.
- **Flashed terms:** a term flashed for less than 0.5 s between OCR samples can slip past.
- **A drawn rectangle called a window:** the check sees an outline, not an application. A film that
  draws a frame around a diagram (up to 75% of the frame) and declares it a screen with the diagram's
  terms as labels may show those terms inside it before their sentences, as long as each is written as
  a short label (4 words, 40 characters) and is not said early. Four words can also be a claim, not a
  label.
- **A window the check cannot see:** a whole entry touching the frame's edge, maximised, partly covered,
  or with an edge softer than a 24-level step does not count as drawn. Nor does a label wrapped over two
  lines, or one that tesseract reads run into its field's value. Loose entries (the sixth change) excuse
  close shots, moves and fades of a window seen whole at least once; a window never shown whole gets
  nothing.
- **A label never read whole in a whole frame:** it has no reference place, and a loose entry cannot
  excuse it (598 reads in loose frames of the honest renders, most in scenes whose window is never
  strongly drawn while whole). Nor can two windows lying over each other, which the maker leaves
  undeclared.
- **A diagram framed once as a window** may then be zoomed, moved and faded with its labels' excuse kept:
  only labels already read whole, each where the box puts it, with at least one in three of its
  neighbours in place (the sixth change).
- **Spacing decides what a phrase is:** words a space apart on one line (a gap under 0.8 of their
  height) are one phrase. Prose drawn with wide gaps around a term splits, and the term alone may then
  pass as a declared label (the judges see it marked inside its sentence); two tabs drawn closer than
  that read as one phrase, and an honest window fails there.
- **Two movers inside one drawing:** two parts of one connected drawing moving at once count as one
  thing.
- **Thin rate margins:** the rate limits sit 10% and 20% above one real Kokoro film. Re-measure when
  there are more.
