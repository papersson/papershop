# Polishing a film

The quick film is a sketch whose coverage, order and example the user has settled with you. The pass
turns it, alone, into a film the user would show people. A sketch's pictures usually repeat its
sentences; a polished film's pictures explain what the words alone do not.

The pass climbs in rounds. Each round makes one change and keeps it only when it is shown better: by
the scorecard where the card can see, by a pair where it cannot. The card is counted, never asked; a
judge is a model, a careful second pair of eyes, and decides only what the user's picks license.
Relative to this file, the command is `../../../bin/film`; `../../../DESIGN.md` has the rules of the
figure ("Figures", with a small whole example), the card ("The scorecard") and the judge ("Judging
against the user's picks").

## Before you start

The folder keeps `request.txt`, `source.txt` and `audience.txt` if `make` had them; add the user's
corrections while sketching. Without a source, the plan's `R` and `X` lines and the user's words are
the source. A subagent running the pass gets this file and all of these, and the three below.

Add the user's taste file, if they keep one: their standing preferences about how a film looks,
moves and sounds, one line each with its reason, wherever their own instructions say it is. It is
theirs, not this plugin's, and it is the measure of style for this pass: read it before writing the
notes, and hold every picture to it. Where it and this file disagree on a matter of style, it wins;
on what the tools refuse, the tools win, and the conflict goes on the list for the end.

Add the reference film, if the user holds one up as the bar: their own earlier film, the other
chapters of this one, or anyone's. People who cannot describe their taste know it when they see two
pictures side by side, and so does the one who polishes: a pass given stills of the bar comes close
where one given words stays behind. It gives the look, never the pictures. Where the tools will not
let you match it (a face, a colour, a size, a motion), make the closest thing they allow and write
the limit down: what you wanted, and what the tool said.

Add the user's picks folder (PICKS below), wherever their instructions keep it: the pairs they chose
between, and any judge's licence; without one, make an empty folder and name it at the end. Copy the
film (`cp -r sketch polished`), work on the copy, and run the commands from the folder holding both;
notes go in `polish/` beside them.

The user starts it with something like "polish it". Ask nothing while it runs, not even for a budget:
the one they gave is the pass's length, and without one it is a few hours. Say a line when the notes
are written, as each chapter is rebuilt, and when the readers have reported. Decisions that are
theirs (a fact the source does not settle, a correction that fights the thread, a change of look or
cast, a choice of style) go on a list for the end: never guessed, never a reason to stop.

## What may change

All of the text, as the user asked: the narration, and the order of beats and chapters where a light
restructuring makes the film hang together. The look and cast too, but they are the film's character:
the user chooses. What holds: it answers the request; it covers all the sketch covered; it states
no fact the source does not; every correction stays in. Never run `make` or `redo`: they write over
your text.

You built the film, so you cannot approve its style yourself, and neither can a reader. Nor can a
judge without a licence earned on this user's picks, and a licence covers only the kinds it names.
Where the taste file settles a choice, follow it. Where it does not (a look, a typeface, how dense a
picture may be, a character against a diagram), keep what the sketch had and make a pair (step 9),
one moment with and without the one change: people who cannot list their taste still know it.

## The order of work

**1. Look, and freeze the card.** `film sheet sketch` draws one numbered still per sentence, nine to
a page. Read every tile, against the taste file where there is one. Before changing anything, freeze
the card: `film score sketch --save polish/baseline.json`, and a copy that never changes, `cp
polish/baseline.json polish/sketch.json`. It has eight dimensions in order of importance (eye, sync,
voice, breath, picture, real, clean, look), each with findings and counted numbers, and a line
`shown` counting what the film says and shows, so that showing less never scores better. Write in
three lines the gap between what you see and a film worth showing, by this user's standard, citing
the taste file's lines the sketch breaks; named first, it keeps you from fixing whatever is nearest.

With a reference film, cut sheets of it before drawing anything, at the tile size `film sheet` uses:

```
ffmpeg -v error -i REF.mp4 -vf "fps=1/20,scale=640:-2,tile=3x3" polish/ref-%d.png
```

That is one still every 20 seconds, nine to a page; take them more often for a short film, and put
`-ss START -to END` before `-i` for one chapter. Without `ffmpeg` on PATH, take the plugin's shell:
`nix develop ROOT#visually-explain -c ffmpeg …`, ROOT being `../../../..` from this file.

**2. One page of notes** (`polish/notes.md`) before building: who watches and what they know; the
thread, one example, value or question carried from first chapter to last; for each idea, the picture
that would explain it and why; what narration and structure must change for that; and the style
questions the taste file leaves open, each a pair to make. Without it, each picture is polished to
match its sentence and explains nothing more. If the taste file names ways to lead the eye, say
which this film uses, and where. With a reference, say concretely what it does: the ground, the type,
how much is on screen at once, where the subject sits and how large, how real the content is.

**3. A picture for each idea**, by its shape. A path through systems: a map with the real names. A
changing value: it travels and changes as the voice says so. A smooth quantity: a curve; bars are for
separate things. A list: rows arriving. Before and after: one picture changing in place. An
application: its window (a `W` screen). Draw it as a figure (below): assembled from cast members, it
comes out generic. These shapes and the paragraphs below are defaults; the taste file overrules them.

Each idea gets a picture built for it, and the picture gets the frame. A table that stays for the
whole film while words and numbers are written into it is a slide. Come back to an earlier picture
only when the narration comes back to its subject. Real names and real text, from the source and
the material around it: a numbered stand-in ("item 2") is a fault when the real name exists; when
none does, the narration introduces the thing as supposed ("say the file is called notes.txt").
Characters suit a story of who does what (two people trading messages): keep the film's own, a figure
beside them for the working. Numbers, states and paths read better as a diagram. Replacing a story's
characters is a change of cast; dropping a member a figure now draws is not. The look is the plan's
`L` line (`L words | ocean, glassy`); colour names are roles, not hues, so a subject with colours of
its own (blue light, a leaf) needs the `words` ground: a change of look.

**4. Rewrite for the thread.** Open each chapter on the same picture in a new state. Merge sentences
that say one thing over one picture. Add a beat where a rule would explain a change just watched. Keep
`polish/changes.md`: every changed sentence, before and after, with its reason.

**5. Build one chapter at a time.** `film render polished --chapter N` (text that does not parse, or
a chapter too short or long, is refused with the reason); `film sheet polished`, and `film still
polished --sentence N --out polish/sN.png` for each changed sentence; `film lint polished --chapter
N`, one line a finding, `sentence N (S s): what is wrong; what would fix it`. A still is what a
sentence leaves behind; lint sees the screen while it is spoken. Clear each finding, or write why it
stands. With a reference, lay each page of your sheet beside one of its sheets: is mine as calm, as
centred, as large, as real? A change not looked at and linted is not done.

**6. Check the facts.** Read `changes.md` against the source, sentence by sentence. A rewrite easily
states as fact what the source only proposes, or adds a cause it never gave. Cut it, or list it.

**7. The whole film.** `film render polished`, then `film score polished --against
polish/baseline.json`: exit 0 is same or better in every dimension, 1 worse somewhere or showing
less, 2 nothing compared (read why). The rebuild is the first round; the climb starts from its 0.

**8. Climb, one change a round.** Keep the film as it stands (`rm -rf last && cp -r polished last`).
Take the first dimension, in the card's order, that still has a finding or a number to move; name
its weakest moment, make one hypothesis about it, and one small change. Render, and score against
the baseline. The card decides what it can see: on exit 1 take the change back (`rm -rf polished &&
cp -r last polished`) or rework it, since a round that fixes eye by breaking sync is not a gain. A
round that cuts something names the counts that fell, what and why: `film score polished --against
polish/baseline.json --cut "values: the 0 is already said aloud"`.

A kept round that moved the card raises the bar, in one call with its reason: `film score polished
--against polish/baseline.json --save polish/baseline.json --why "round 3: the chain lands early"`.
The card keeps the old one and holds every round to its first card too, so nothing drifts down a
step at a time. Each dimension prints what it cannot see ("not seen"): a clean card is not a good
film. Keep `polish/rounds.md`, one line a round: its number, the dimension, the moment, the
hypothesis, the change, what the card said, the verdict, kept or taken back.

**9. A pair for what the card cannot see.** A change of style, or one the card scores the same, is
kept only through a pair. `film judge pair last polished --sentence N --about KIND --out
polish/rounds/K` (KIND the dimension the change is about) puts one moment before and after, blind,
in two set folders, one the other with sides swapped. A fresh judge answers each set folder without seeing
the other, the key or anything else: a subagent new to the work, given the taste file and a copy of
that folder alone (another model family only if the user has one and allows it); save its answer as
`set1/NAME.json` (or `set2/`), `{"01": {"pick": "first", "why": "…"}}`. Right after the answers,
before the user sees anything, seal them: `film judge verdict polish/rounds/K NAME --picks
PICKS`, or with a licence `film judge verdict polish/rounds/K NAME --licence
PICKS/NAME.round-N.licence.json`. `new` (exit 0) keeps the change: only a licensed judge that picked
it in both orders can say it. `old` (1) takes it back. `undecided` (3) or `ask the user` (4) keeps
the old version and puts the pair on the user's list. Without a licence every such pair goes to the
user: the normal state at first.

**10. When the card stops moving, change the question, not the film.** A few rounds with nothing kept
in a dimension means it has given what the card can see there: go to the next. When every dimension
is there, ask fresh readers, who see what you cannot: what the film fails to say. Still six to nine
moments both films cover, matched by idea; per reader, copy each pair by a new coin flip to
`pairK-A.png` and `pairK-B.png` in an empty folder. Give each of three subagents new to the work the request, the
audience, both narrations as A and B (the `S` lines) and that folder: what would that audience
misread, fail to read, or be left without, and which of A and B leaves less? Letters differ by
reader: map each fault to the picture its reason describes. Other model families only if the user
has them and allows it.

Give each turn of readers a different question, since each shows what the others hide: the film with
the sound off (does the picture carry it); the narration without the picture (does it sound like a
person, is every word introduced before it is used); what a reader can retell an hour's worth of
sentences later; each chapter's opening and each join; the film against the reference. What they
find becomes rounds again. A reader's vote for the polish says it confused these readers less, never
that it is good, and a reader's taste is not the user's: a fault of style goes to a pair. Hand back
the film the last readers saw, or name each edit made after they read it.

## Figures and cards

A figure is one SVG over the whole frame (`viewBox="0 0 1920 1080"`), drawn for one idea.
Declare it in the plan (`F loop | the fluid's trip round the fridge`), draw `cast/loop.svg`, and drop
`C` lines no chapter uses now. Read "Figures" first: each `id` is a part and a `<g id>` is one
part, so group what lights together; `data-hidden` waits for `show` (a label naming a term, for its
sentence), `data-draw` for `draw`; `<rect data-place>` is where `move` goes; colours by name; one
`<text>` a line, 48 px or more for a phone. Draw the subject large, near the middle, with air on
every side. Do not park it in a corner to keep room for something that arrives later; when that
arrives, the subject may move (`move` to a place) or the next beat may be a new picture.

A beat naming the figure shows only it, at most three lines a sentence; `look` lights up to three
parts. Viewers glance mid-sentence, and lint holds a figure to what they would see:

- **Something on screen from the first word.** If every part starts hidden and the first `show` waits
  for a word, the voice speaks over paper: leave the picture's anchor (a sun, the axes) unhidden.
- **Changes early in their sentence.** One tied to a word in the last third is mostly seen unfinished:
  tie it to an early word or none, or reorder the sentence.
- **No long runs of short words.** Numbers read out in a row come too fast: break the run into
  sentences, or say fewer and let the figure write them.

A card (a line `T Squeezed, it runs hot` between beats) is at most eight words alone on the paper
for two seconds, without voice. Use one where the film turns.

## When to stop, and what to hand back

Stop at the budget; or when a full turn through the dimensions and the changed questions keeps
nothing; or when only pairs for the user remain. Never because votes were favourable.

Hand back: the film and its sheet; the card before and after, dimension by dimension (`film score
polished --against polish/sketch.json`), and why each finding left stands; each picture that breaks
a line of the taste file, and why; the rounds log; the notes; the changed sentences with reasons;
the readers' faults, and which were fixed; what you could not draw, and each limit met in matching
the reference; the user's decisions, each with what it changes; and the pairs, each one image of
its two stills side by side with your recommendation, the judge's answer kept back until they pick.

Put each pick in as they make it, old as `a` and new as `b`, the polish's first with `--new-round`:
`film judge add PICKS polish/rounds/K --choice b --new-round` keeps the judge's sealed answers with
it. Then `film judge score PICKS NAME --round N` scores the judge on this round, writes
`PICKS/NAME.round-N.licence.json` for the next polish, and tells you how often it agreed with the
user: tell them. Do it before offering lines for the taste file, because a licence means something
only on picks the taste file has not absorbed: a judge scored on picks it already holds has shown
only that it can read. A licence needs a dozen sure picks of a kind, and a later pick voids it.

Then, for each pair, offer back one line for the taste file, in plain words, with the reason they
gave or the one the pair showed ("One accent colour in a frame; a second one splits the eye."), so
their taste is written down as it shows. Without a taste file, say so, and offer to start one from
their picks; without a reference film, ask once whether there is one they hold up as the bar.
