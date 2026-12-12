# Visuals: the cast, which piece for which data, where things go, and colour

The page format and every piece's options are in the header comments of `engine/walk.js`. This file
is about choosing.

## The cast, before anything is built

List every thing that exists in the subject: the store, a document, a chunk, a query, the model.
For each, write what it is, where it lives (what contains it, what it belongs to) and how it is
drawn. Then draw them and show stills.

- A familiar thing gets its familiar shape. A database is a cylinder. A document is a page with
  its real text. A language model is a brain.
- Each kind of thing gets its own shape, so two kinds are never told apart by a label alone. Five
  sources are five shapes, not five boxes with five words.
- A record is shown as itself: the real fields with real values, not a rectangle named "record".
- A thing that is transformed is shown transforming: the page is cut into chunks, the chunk gets
  its numbers. Do not draw a second, unrelated picture for the result.
- Draw a thing where it lives. What belongs to the store is inside the store.
- The whole before the parts: show the complete thing once before a click goes into one part.

Build the cast as a small page with one thing per click, run `shoot.py --strip`, and show the
strip. A reader who would reject the look rejects it here, in minutes.

## Which piece

| The data | The piece | Moves by |
|---|---|---|
| one value: a key, a hash, a path, a count | `chip` (label names it, value in mono) | gliding from where it is made to where it is used |
| a record with named fields | `card`, with chips docking into `Walk.slot(card, state, field)` | a chip taking a slot (add class `no-label`) |
| nested data: JSON, a config, a protobuf message | `tree` with `data` or `text` (protobuf text format) | `at:PATH` marker moving between rows, `lit:PATH`, `under:PATH` |
| code, usually the last chapter | `code` with `[mark, line]` margin numbers | `lit:3-5` lighting lines and dimming the rest |
| code that changes: an argument, a result, a line added | `code` with `{{name}}` slots and lines `{ id, text, hidden: true }` | `set:name=value` swapping one part while the rest slides; `show:ID` opening a line |
| a thing with a familiar shape: a store, a document, a model | a custom piece that draws the shape (inline SVG) | classes the piece's CSS transitions |
| a yes or no about one thing | `text` with `verdict: 'yes'` or `'no'`; about a part of a piece (an entry, a row), the piece draws the mark on that part | appearing beside the thing |
| a measured number with its name | `text`, larger `size` | appearing |
| a structure with its own shape: a table of buckets, a queue, a grid, a timeline | a custom piece | classes the piece's CSS transitions |

A custom piece is one function that renders once and returns an update for its classes:

```js
Walk.piece('buckets', (el, object, page) => {
  // build rows from object.fruit, using page.make(tag, cls, parent, html) and page.esc(text)
  return cls => { /* toggle row classes from tokens like 'focus:5' */ };
});
```

It stays one object, so filling it, lighting a part or fading the rest is one change per click.
When the change is inside the piece (one bucket, one row), the piece lights that part itself and
fades the rest, from a class token such as `focus:5`, so the brightness lands exactly where the
change is. Give parts a data attribute (`data-entry="5.1"`) so the click can name the part it is
about, `part: '[data-entry="5.1"]'`: the caption then goes beside that part, and `underline: true`
draws a thin line under it when the piece cannot light it. Fade the rest of a list with
`opacity: var(--far)`. A group arrives one item at a time (a stagger): tree
rows, card fields and code lines do it by themselves when their object appears. In a custom piece,
add the class `w-part` to each item for the same, or stagger a class change with a CSS variable per
element (`style.setProperty('--i', i)`) and `transition-delay: calc(var(--i) * 110ms)`: one
change, read as one gesture. `assets/example/page.html` has a complete one.

Do not build pieces for data nobody has asked to explain yet.

Change code in place rather than drawing a second copy: when only a value or one line differs,
the reader should see that part move and nothing else. `assets/slots` does this for a cache.

## Layout on the 1600 by 900 stage

Objects may use the whole stage inside a margin of about 80 px. The count sits in the bottom right
corner. There is no title zone and no caption band: the caption goes beside its subject, so leave
room there. The engine tries, in order, one line above or below the subject, then a few lines to
its right or left, then the same places around the subject's row and its whole object. Only when
none is free does the line fall to the bottom of the stage, and `check.py` notes which clicks did.
Make room for those instead of accepting it.

The checker reports text off the stage, text overlapping other text (the caption included), text
under 20 px on the stage, labels over four words, and words on the stage that the caption repeats.
It also reports a subject smaller than 0.2% of the stage (about a short chip) and a subject more
than 480 px from the last one that did not travel there.

Compose each chapter in one fixed frame:

- The subject is large and near the middle. A lone first thing starts in the middle, not at the
  top with empty space under it.
- Left to right is the order of the mechanism: what is made on the left, where it goes on the right.
- Give each actor a side, and let what it sends enter from that side: `from: [-340, 0]` on an
  object makes it start that far to the left and travel in.
- When the next thing needs the room, move the earlier ones with `aside` on the click that brings
  it: `{ object: 'answer', state: 'shown', aside: { question: 'up', sources: 'margin' } }`. A state
  such as `margin: { x: 40, y: 360, s: 0.3 }` shrinks a finished group into the edge of the stage,
  where it stays as a reminder of the whole. `clear` hides what the chapter no longer needs.
- A growing exchange (question, context, question, answer) is a stack centred on the middle: each
  new line arrives at the bottom and the earlier lines move up.

## Colour

- `--ink` for data. It is the brightest thing on the stage.
- `--dim` for names, labels and chrome. `--faint` for lines and rules.
- Three meaning colours, `--a`, `--b`, `--c` (classes `tone-a` and so on). Give each a meaning once
  per page and keep it: in the example, `--a` is a key, `--b` is a stored value, `--c` is a bucket
  number.
- `--hi` means "what changed" and nothing else: a lit row, a lit line, the marker, the underline.
- `--note` is the caption's colour and nothing else uses it.
- Brightness is the pointer. The engine draws the click's subject at full ink and everything else
  at `--back` (0.35), so do not set opacity to point. Inside a piece, the rest of a list goes to
  `--far` (0.15). `context: true` on an object marks a frame of reference that no click is about.
- The ground is flat, dark and neutral. A brand goes in the typeface (set `--sans` on the page)
  and a logo on the cover, never in the background.
- `--yes` and `--no`, green and red, for verdicts only.
- One sans stack (`system-ui` and friends) and one mono stack. No gradients, no shadows, no
  decoration. A surface (`--tint`) only when a value needs to read as one thing.

## Motion

Objects move with `transform` and `opacity` over 0.9 s on `cubic-bezier(.4, 0, .2, 1)`, fading in
0.5 s. Objects appearing as a chapter opens wait 0.5 s for the old ones to fade. An object with
`from` travels in from that offset as it fades in. An underline, when a
click names one, arrives after `settle` (by default the motion's length plus a beat, longer for a
group that staggers in). Raise `settle` on a click whose custom piece runs a longer staggered motion. `prefers-reduced-motion` jumps instead of moving.
