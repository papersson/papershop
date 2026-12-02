# Polishing a film

The quick film is a sketch whose coverage, order and example the user has settled with you. The pass turns it, alone, over an hour or more, into a film the user would show people. A sketch's
pictures usually repeat its sentences; a polished film's pictures explain what the words alone do not.

Relative to this file: the command is `../../../bin/film`, the figure's rules `../../../DESIGN.md`
("Figures"), worked figures `../../../tests/fixtures/figures/` with chapters in `tests/test_figure.py`.

## Before you start

Collect what the folder does not keep: the request as written, the source, every
correction the user made while sketching, who it is for, and any film named as the bar. With no source,
the plan's `R` and `X` lines and the user's words are the source. A subagent running the pass gets
this file and all of these.

Copy the folder (`cp -r sketch polished`) and work on the copy; the sketch is the baseline.
Keep notes in a `polish/` folder beside both.

The user starts it with something like "polish it for an hour". Ask nothing while it runs; say a line
when the notes are written, as each chapter is rebuilt, and when the
votes are in. A decision that is theirs (a fact the source does not settle, a correction that fights
the thread) goes on a list for the end: never guess it, never stop for it.

## What may change

Every sentence, beat and chapter opening, the order, the cast, new figures and cards: the user asked
for the script to change, and for light restructuring.

What holds: it answers the request; it covers all the sketch covered; it states no fact the source does
not; every correction stays in; its running time (`jq '.chapters[-1].end' film.json`) stays within a
fifth of the sketch's. Never run `make` or `redo`: they write over your text.

## The order of work

**1. Look.** `film sheet DIR` draws one numbered still per sentence, nine to a page, and prints each
page's sentences. Read every tile, and the bar film's stills if any. Write in three lines the gap between what you see and a film worth showing; named first, it keeps
you from fixing whatever is nearest.

**2. One page of notes** (`polish/notes.md`) before building: who watches and what they know; the
thread, one example, value or question carried from the first chapter to the last; for each idea, the
picture that would explain it and why; what must change in narration and structure for that. Without
it, each picture is polished to match its sentence and explains nothing more.

**3. A picture for each idea**, by its shape. A path through several systems: a map with the real
names. A value that changes on its way: it travels and changes while the voice says so. A list read
out: rows arriving one by one. Before and after: one picture changing in place. An application the
viewers use: its window (a `W` screen in the plan). When every sentence gets the same kind of picture,
the pictures have stopped explaining. Draw it as a figure (below): assembled from cast members, it
comes out small and generic.

**4. Rewrite for the thread.** Open each chapter on the same picture in a new state. Merge sentences
that say one thing over one picture. Add a beat where a rule would explain a change just watched. Keep
`polish/changes.md`: every changed sentence, before and after, with its reason.

**5. Build one chapter at a time, in rounds.**

- `film render DIR --chapter N`. Text that does not parse is refused with its line and reason, and
  nothing is written.
- `film sheet DIR`, then `film still DIR --sentence N --out polish/sN.png` for each changed sentence at
  full size.
- `film lint DIR --chapter N`: one line per fault in motion, which no still shows,
  `sentence N (S s): what is wrong; what would fix it`. Nothing printed means nothing found.

Fix and render again: a change you have not looked at is not done.

**6. Check the facts.** Read `changes.md` against the source, sentence by sentence. A rewrite easily
states as fact what the source only proposes, or adds a cause it never gave. Cut what the source does
not support, or put it on the user's list.

**7. The whole film.** `film render DIR`, `film lint DIR`; fix each finding or write why it stands.

**8. Fresh eyes.** You built it, so you are not its judge. Still six to nine moments both films cover
(matched by idea, not number). Per reader, copy each pair to `pairK-A.png` and `pairK-B.png` by
coin flip into an otherwise empty folder, the key kept elsewhere. Give a subagent new to the work
the request, the audience, both narrations pasted in as A and B, and that folder; ask which
picture of each pair and which narration explains better to that audience, why, and what is worse in
its choice. Readers swap letters: check each reason against the picture it names. Three readers, own
flips each; other model families only if the user has them and allows it. Keep the version they
prefer, even the sketch, and report every vote: fault checks find faults, only preference says whether
it explains, and what readers find worse is your next round.

## Figures and cards

A figure is one SVG over the whole frame (`viewBox="0 0 1920 1080"`), drawn for one idea, spoken to by
name. Declare it in the plan (`F loop | the fluid's trip round the fridge`), draw `cast/loop.svg`, and
drop `C` lines no chapter uses now (the plan refuses them). Read "Figures" before your first:

- any element with an `id` is a part; group what moves or lights together in one `<g id=…>`;
- `data-hidden` holds a part back until a sentence shows it (a label naming a term must wait for the
  sentence that introduces it); `data-draw` on a line or path lets a sentence draw it;
  `<rect id=… data-place/>` is an unseen place a part can move to, at that size;
- colours by name only (`ink`, `paper`, `accent`, `accent2`, `muted`, `none`);
- one `<text>` per line, Geist or Geist Mono, 40 px or more.

A beat whose `>` lines name the figure shows only it, three lines a sentence at most (verbs in
DESIGN's table); `look a, b` lights up to three parts and quiets the rest for one sentence. Look at
every figure sentence's still at full size.

A card (`T Squeezed, it runs hot`, its own line between beats) is at most eight words alone on the paper
for two seconds, without voice. Use one where the film turns, not to head each beat.

## When to stop, and what to hand back

Stop when every step above is done, or when the user's time is spent, at the last rendered state. A
round that changes nothing a viewer would notice means you are done.

Hand back: the film and its sheet; the notes; the changed sentences with reasons; every vote; the lint
findings left, each with why; what you wanted to draw and could not, and exactly what the tools lacked;
and the user's decisions.
