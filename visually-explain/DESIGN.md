# visually-explain: how it is built and why

This is Studio written again from scratch. A film is four things kept in step: the story, the words,
the cast and the pictures, with sound. This plugin makes a first cut of one from a one-sentence
request, as fast as the parts allow. The
reasons behind each decision, with the measurements, are in the design page; this file is what a
builder needs to keep the parts fitting.

## The path

```
request ──▶ plan ──┬─▶ a drawing for each cast member ─────────────┐
                   └─▶ each chapter's words and stage directions ──┤
                        └─▶ each sentence spoken, with word times ─┴─▶ stage ─▶ frames ─▶ chapter ─▶ film
```

Only the plan is serial. A one-minute film has one chapter and a five-minute film has five; both
take this path. Every model call is one prompt in, one answer out, read while it is written.

## The film's folder

Everything a film is made of is text a person can read, kept as the models wrote it:

```
plan.txt          the plan
ch1.txt …         one file per chapter
cast/<id>.txt     one drawing per cast member
audience.txt      who watches, when `make` was told (`--audience`); `redo` writes for them too
ch1.mp4 …         each chapter, playable on its own
film.mp4          the chapters joined
film.json         what the verifier needs (verifier/INTERFACE.md)
times.jsonl       when each step started and ended, for finding the slowest part
.cache/           spoken sentences, compiled drawings and rendered chapters, for a redo
```

From these text files onward every step is a pure function: the same text gives the same frames,
bit for bit. Spoken sentences, compiled drawings and rendered chapters are stored in the film's own
`.cache/` under a key made from their content, written under a temporary name and renamed when
complete, so a redo makes only what changed. Nothing is kept anywhere else: a new film starts from its
request, and only the voice pool, a declared warm helper, outlives a film, holding its loaded model
and no audio.

## The plan (`plan.txt`)

One record per line: a tag letter, a space, the content.

```
T How a hash table handles collisions
R Two keys that hash to one slot share it as a chain.
X five slots; hash = letter's place in the alphabet mod 5; "bee" (2 mod 5 = 2), "guy" (7 mod 5 = 2)
L warm, mechanical
C tag | a key we want to file | card, string | plain, lit | small
C hasher | the hash function | funnel, gear, window | idle, turning | medium
C table | the hash table, five numbered slots | slot0, slot1, slot2, slot3, slot4 | empty, clash | wide
K lookup python
 def find(table, key):
     return table[hash(key) % 5]
H 1 Two keys, one slot | collision, chain | opens: one tag alone | closes: both tags chained in slot two
```

- `T` title. `R` the mechanism as one rule. `X` the one example with its values worked out.
- `L` the film's look in two or three words; it steers the palette, the line and the drawers.
  A first word that names a direction (`night`, `paper`, `cut`, `words`) takes that whole look;
  otherwise the film has `cast.DIRECTION`.
- `C id | what it stands for | parts | poses | size` with size `small`, `medium` or `wide`. Two to six
  members. Every part that moves on its own is its own part. Parts double as places other members
  can go.
- `K id language`, then the code, each line indented by one space. Optional. A code block is a stock
  cast member with the verbs `type` and `mark`.
- `W id | what it stands for | app`, then the screen's lines, each indented by one space. Optional. A
  screen is an application's window (`windows`, `browser` or `excel`), written in a small notation
  (`title`, `menu`, `tabs`, `column`, `field`, `row`, `message`, `prop`, `grid`, `buttons`, …; the full
  list is in `prompts/plan.md`) and typeset by code in that application's own colours, never drawn.
  Its parts are its fields, rows, messages, properties, grids, buttons and select; it is a cast member
  of size `screen` with the one pose `shown`.
- `H n point | terms it introduces | opens: … | closes: …`, one per chapter. A term belongs to exactly
  one chapter.

## A chapter (`chN.txt`)

```
B Two keys want the same slot.
S We hash "guy" the same way, and it lands on slot two as well.
> tag:guy -> hasher @hash
> tag:guy -> table.slot2 @two
S That's a *collision*: two keys, one slot.
> table.clash @collision
```

- `B` a beat: one idea, at most 70 spoken words; a chapter has three to five beats, so it has rests.
- `S` one spoken sentence. `*term*` marks the sentence that introduces a term.
- `>` one change on screen, at most two per sentence. `@word` names the word of this sentence the
  change lands on (`@word#2` for its second occurrence); without it the change starts with the
  sentence.

| Change | Meaning |
|---|---|
| `id.pose` | the member takes a pose from its `C` line |
| `id.pose (value)` | and shows a short value, at most 14 characters |
| `id.part` | that part of the member is pointed at: it is lit and the rest of the member goes a little quiet, until the sentence ends |
| `screen.part (value)` | on a screen: the field is pointed at and the value typed into it, up to 40 characters; it stays there |
| `id -> other.part` | the member moves to that part of another member (`-> home` to go back) |
| `a -- b` | a line is drawn from one member to another |
| `id.exit` | the member leaves now |
| `id.type 1-3`, `id.mark 2` | a code block types those lines, or marks one |
| `hold` | nothing changes |

A name after the dot is a pose if the member's `C` line lists it as one and a part if it lists it as
a part; a plan may not use one name for both. `id:name` is a second instance of a member (`tag:bee`,
`tag:guy`). A member appears the first time
a line names it and nobody writes its position, size, colour, duration or easing.

## What the parser refuses

Each refusal names the line and the reason, and the writer gets one more turn with exactly that.
A cast member, pose, part or code block that the plan does not declare. An `@word` its sentence does
not contain. A third change in one sentence. A sentence over 24 words. A value over 14 characters. A
term used before the sentence that marks it, or marked by a chapter that does not own it. A cast
member no chapter uses.

## What the stage decides (and nobody writes)

- **One place to look.** The members a sentence changes are lit; every other member on stage goes
  quiet.
- **Nothing outstays its words.** A member appears at its first mention and leaves at the end of the
  beat that mentions it last. Words written on a member (its name, a value in its label, the words a
  sentence put on one of its parts) are part of the member, not callouts: they stay while it does,
  until a later value replaces them. A value shown as a pill under a member with no label lasts its beat.
- **Words on their things.** A member with a label has its words in it, never beside it: an instance's
  name (`card:dog` says dog) with its latest value, or a member's latest value. No words are set under
  34 px of font at 1080p (`TEXT_MIN`: a phone shows the frame at a third, 11 px); where they would be,
  the stage grows the member, then its host, before anything else. A part's words sit against the
  part, on the side away from the member's middle.
- **Pieces arrive one at a time.** A part some pose hides that a sentence names (`chain.bead_two
  (valine)`) shows from that sentence on, whatever the pose says, and never before.
- **Things rest apart.** Members resting in one part sit side by side along its longer side in the order
  they came, never on top of each other; a host grows until they fit. A member going to a part of
  something that itself rests in another points: its tip on the part's edge, its body outside it.
- **Where things are.** Places are solved from the members on stage and their sizes: a row in order
  of arrival, with the wide members under it or beside it, or the row as a column, whichever meets every
  member's least size, fills the frame (`FILL`: 70 % on the longer side, half on the other) and draws the
  most. A member keeps its place while it is on stage. Overlap is checked by geometry and is an error.
- **Close shots.** The camera comes close only for a sentence about one part or one arrival; a sentence
  of poses alone, about two members, or the last of its chapter shows the whole stage.
- **Quiet stays readable.** A quiet member's ink keeps 4.5:1 against the paper (`cast.QUIET_INK`) and
  no line is under 3 px at 1080p (`LINE_MIN`), a thin one too.
- **Screens are read.** A screen takes most of the row, and pointing at one of its fields takes the
  camera closer than to a drawing (`SCREEN_CLOSE`), so its labels read on a phone.
- **Screens are declared.** `film.json` lists each stretch in which a window stands still on the frame,
  whole and 8 px inside it, its outline strong enough to be seen (`stage.standing`), with the box after
  the camera and its labels as drawn (`screens.labels`: names, never values), so the test lets those
  labels show before their sentences. None while it moves or the camera does, while it is faint, or
  while the camera is inside it; a film without a window writes `film.json` as before.
- **Motion.** A change eases; a move travels on an arc and arrives on its word.
- **Room to breathe.** A short gap after a sentence, a longer rest after a beat, and the last picture
  held for a breath.
- **Sound.** Typing makes one list of key events; the picture and the sound are both made from it.
- **Seams.** A chapter's length is a multiple of 32 frames and it begins and ends in a twentieth of a
  second of quiet, so chapters join without their sound being encoded again (`frames.ALIGN`).

Every number behind these lives in one table in `pictures/stage.py` with its reason beside it.

## The parts

The package is `film`, and its modules are named for what a film is made of. Each has one job;
nothing else reaches into it.

| Part | Job | In → out |
|---|---|---|
| `story` | the plan and chapter formats, their parser, and the refusals above | text → `Plan`, `Chapter` |
| `writers` | model calls: started ahead, streamed, a second attempt for a slow one, one repair turn | prompt → text |
| `cast` | the drawing notation, compiled to shapes; poses; what code enforces on a drawing | text → `Drawing` |
| `screens` | the screen notation, laid out as a window in its application's colours; a `Drawing` with a box a part | text → `Screen`, `Drawing` |
| `words` | the voice kept warm; sentences in, audio and word times out | sentence → samples, word times |
| `pictures` | `stage`: who is where, when, as a timeline. `frames`: a timeline to pixels to a chapter file | `Chapter`, drawings, word times → `chN.mp4` |
| `sound` | key sounds on their frames; the chapter's audio track | events, speech → samples |
| `folder` | the film's folder, the cache, the manifest, the join | chapters → `film.mp4`, `film.json` |
| `make` | the order of work: plan, fan out, assemble, announce | request → `first`, `film` |
| `lint` | what a viewer would see wrong in motion, as rules over a staged chapter | timeline → findings |

The command is `bin/film make --request … --minutes N --out DIR [--audience TEXT]` and `bin/film redo
--film DIR --chapter N`, as `verifier/INTERFACE.md` fixes them. `--audience` is one sentence on who
watches and what they already know; it reaches the plan and chapter writers through the `{audience}`
place in their prompts, which is empty without one, so their prompts are then exactly as before.

## Polishing: the levers

A polisher changes the text in a film's folder and looks again. Four commands serve it, none of
which calls a writer or a drawer:

- `bin/film render DIR [--chapter N]` makes the film again from the folder's text: the same steps
  as `make` after the writing (`make.chapter`), so the same `film.json`. Every text is parsed before
  anything is written; one that no longer parses is refused with the parser's message and its line,
  and the film stays as it was. A sentence whose words did not change keeps its voice and a chapter
  whose text did not change its cache entry; `chN.mp4` is joined again only when its entry is not the
  one it was made from (`.cache/chN.from`). With `--chapter N` only that chapter is made, and the
  film is not joined.
- `bin/film sheet DIR [--out PNG]` draws one numbered still per sentence, nine to a sheet of the
  frame's size (each a third of the frame, the size a phone shows, which the stage keeps legible),
  and prints which file holds which sentences, with their words.
- `bin/film still DIR --sentence N | --at SECONDS [--out PNG]` draws one frame at full size.
- `bin/film lint DIR [--chapter N] [--json]` says what a viewer would see wrong in motion, which no
  still shows: one line a finding, `sentence N (S s): what is wrong; what would fix it`, numbered as
  `sheet` numbers sentences. Exit 0 with none, 1 with findings, 2 when the folder cannot be staged.
  Its rules (`lint.py`, each written once; the tests run them too): every part a sentence points at
  is ringed in view at full strength for `READ`, a word said last included; a close shot is not left
  before its sentence ends; the camera moves once a sentence (twice for two fields of one window),
  never swerves before arriving and never goes out and straight back; it never sets off toward a
  member that comes in more than an entrance later, and nothing comes in or lands while it moves
  (except into the shot it is heading for); no close view is held, and no glide set off in a
  sentence, while members move under it; a window pointed at is read at 18 px; members, words, rest
  and fill as the legibility tests have them; something moves in at most 30 % of a chapter's spoken
  frames. Findings another module makes about its own cast members join the list in `lint.others`.

Stills and lint come from the stage, not the video: `make.staged` builds each chapter's timeline from
the text as it is now, so an edit can be looked at and linted before rendering. A sentence's still is taken where
its picture has settled (`stage.settled`): the frame nearest its last word that matches the frame
before it, before the next sentence starts, a later one before an earlier one.

## Rules for whoever changes this

- A standard goes into the language or the stage, never into a prompt alone and never into a review
  step.
- The prompts in `prompts/` are part of the code: every word a writer needs is in its prompt, and a
  writer never reads a file or calls a tool.
- No coordinates, sizes, colours or times in anything a model writes, drawings excepted, and there
  only inside the drawing's own canvas.
- `verifier/` is frozen. It can be added to in a commit of its own and never changed.
