# Polishing a film

The quick film is a sketch whose coverage, order and example the user has settled with you. The pass
turns it, alone, into a film the user would show people. A sketch's pictures usually repeat its
sentences; a polished film's pictures explain what the words alone do not.

Relative to this file: the command is `../../../bin/film`; the figure's rules, with a small whole
example, are in `../../../DESIGN.md` ("Figures").

## Before you start

The folder keeps `request.txt`, `source.txt` and `audience.txt` if `make` had them; add the user's
corrections while sketching and any film named as the bar, to read beside yours. Without a source,
the plan's `R` and `X` lines and the user's words are the source. A subagent running the pass gets
this file and all of these.

Add the user's taste file, if they keep one: their standing preferences about how a film looks,
moves and sounds, one line each with its reason, wherever their own instructions say it is. It is
theirs, not this plugin's, and it is the measure of style for this pass: read it before writing the
notes, and hold every picture to it. Where it and this file disagree on a matter of style, it wins;
on what the tools refuse, the tools win, and the conflict goes on the list for the end.

Copy the folder (`cp -r sketch polished`) and work on the copy; the sketch is the baseline. Notes go
in `polish/`.

The user starts it with something like "polish it". Ask nothing while it runs; say a line when the
notes are written, as each chapter is rebuilt, and when the readers have reported. Decisions that
are theirs (a fact the source does not settle, a correction that fights the thread, a change of look
or cast, a choice of style) go on a list for the end: never guessed, never a reason to stop.

## What may change

All of the text, as the user asked: the narration, and the order of beats and chapters where a light
restructuring makes the film hang together. The look and cast too, but they are the film's character:
the user chooses.

You built the film, so you cannot approve its style yourself, and neither can a reader or a judge.
Where the taste file settles a choice, follow it. Where it does not (a look, a typeface, how dense a
picture may be, a character against a diagram), keep what the sketch had and make a pair for the
user: two stills of one moment, `film still` of the film as it is and of a copy with the one change,
differing in nothing else. One difference a pair; people who cannot list their taste can still say
which of two pictures is theirs. Name the pair by what differs and give your recommendation in a
line.

What holds: it answers the request; it covers all the sketch covered; it states no fact the source does
not; every correction stays in. Never run `make` or `redo`: they write over your text.

## The order of work

**1. Look.** `film sheet DIR` draws one numbered still per sentence, nine to a page. Read every
tile, against the taste file where there is one. Save `film lint DIR` for the sketch; the polish
must end with fewer findings. Write in three lines the gap between what you see and a film worth
showing, by this user's standard, citing the taste file's lines the sketch breaks; named first, it
keeps you from fixing whatever is nearest.

**2. One page of notes** (`polish/notes.md`) before building: who watches and what they know; the
thread, one example, value or question carried from first chapter to last; for each idea, the picture
that would explain it and why; what narration and structure must change for that; and the style
questions the taste file leaves open, each a pair to make. Without it, each picture is polished to
match its sentence and explains nothing more.

**3. A picture for each idea**, by its shape. A path through systems: a map with the real names. A
changing value: it travels and changes as the voice says so. A list: rows arriving. Before and after:
one picture changing in place. An application: its window (a `W` screen). Draw it as a figure (below): assembled from
cast members, it comes out generic.

Characters suit a story of who does what (two people trading messages, an eavesdropper): keep the
film's own, a figure beside them for the working. Numbers, states and paths read better as a
diagram. Replacing a story's characters is a change of cast; dropping a member a figure now draws
is not.

The look is the plan's `L` line (`L words | ocean, glassy`). Colour names are roles, not hues, so a
subject with colours of its own (blue light, a leaf) needs the `words` ground, whose mood words pick
them: a change of look.

**4. Rewrite for the thread.** Open each chapter on the same picture in a new state. Merge sentences
that say one thing over one picture. Add a beat where a rule would explain a change just watched. Keep
`polish/changes.md`: every changed sentence, before and after, with its reason.

**5. Build one chapter at a time, in rounds.** Each round:

- `film render DIR --chapter N`; text that does not parse, or a chapter too short or long, is refused
  with the reason.
- `film sheet DIR`, and `film still DIR --sentence N --out polish/sN.png` for each changed sentence.
- `film lint DIR --chapter N`: one line per finding, `sentence N (S s): what is wrong; what would fix
  it`; nothing printed means nothing found. A still is what a sentence leaves behind; lint sees the
  screen while it is spoken. Clear each finding, or write why it stands, before the next round.

A change you have not looked at and linted is not done.

**6. Check the facts.** Read `changes.md` against the source, sentence by sentence. A rewrite easily
states as fact what the source only proposes, or adds a cause it never gave. Cut it, or list it for
the user.

**7. The whole film.** `film render DIR`, `film lint DIR`: some findings show only over the whole.

**8. Fresh eyes, for faults.** You built it, so you do not see what it fails to say. Still six to
nine moments both films cover, matched by idea; per reader, copy each pair to
`pairK-A.png`/`pairK-B.png` by coin flip into an otherwise empty folder. Give a subagent new to the
work the request, the audience, both narrations as A and B (the `S` lines only: beat titles are not
spoken) and that folder; ask, for each picture and each narration, what that audience would misread,
fail to read, or be left without, and which of A and B leaves less of that. Readers swap letters: map
each fault to the picture its reason describes. Three readers; other model families only if the user
has them and allows it.

Readers find faults; they do not measure the film. A vote for the polish says it confused these
readers less, never that it is good, and a reader's taste is not the user's: a fault that is a matter
of style goes to the taste file, or to a pair. What readers find worse is the next round: fix, lint,
ask new readers. Hand back the film the last readers saw, or name each edit made after they read it.

## Figures and cards

A figure is one SVG over the whole frame (`viewBox="0 0 1920 1080"`), drawn for one idea.
Declare it in the plan (`F loop | the fluid's trip round the fridge`), draw `cast/loop.svg`, and drop
`C` lines no chapter uses now. Read "Figures" first: each `id` is a part and a `<g id>` is one
part, so group what lights together; `data-hidden` waits for `show` (a label naming a term, for its
sentence), `data-draw` for `draw`; `<rect data-place>` is where `move` goes; colours by name; one
`<text>` a line, 48 px or more for a phone.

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

Take as long as it needs, hours if so. Stop when the last readers find nothing worse that the pass
can fix, every lint finding is cleared or answered, and every picture keeps the taste file or is
named with the line it breaks and why. Favourable votes are never the end while what readers found
worse remains.

Hand back: the film and its sheet; the notes; the changed sentences with reasons; the readers'
faults, and which were fixed; lint on sketch and polish, with why each finding left stands; what you
could not draw, and what the tools lacked; the pairs, each one image with its two stills side by
side, with your recommendation; and the user's decisions, each with what it changes. For each pair
the user then picks, offer back one line for the taste file, in plain words, with the reason they
gave or the one the pair showed (for example: "One accent colour in a frame; a second one splits the
eye."), so their taste is written down as it shows. Without a taste file, say so in the hand-back,
and offer to start one from the pairs they pick.
