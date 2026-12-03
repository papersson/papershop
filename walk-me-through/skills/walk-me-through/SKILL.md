---
name: walk-me-through
description: >
  Explain a mechanism, or a system as a few chapters, as a local click-through HTML page: each click
  changes one thing on a stage drawn from the real data (a database as a cylinder, a tree for nested
  data, code as code), the thing it is about is lit while the rest steps back, and one caption line
  of at most 12 words sits beside it, so every screen is understood with nobody there to explain it.
  Decides first whether a sentence would do, writes the whole page as a click list for approval,
  shows stills of the things it will draw, builds, then checks it with a script, screenshots and a
  fresh reader. Use when someone says "show me how X works", "walk me through this", "I don't get
  it", "explain it visually", asks for a deck that explains an architecture, asks for a short silent
  explainer video (the same page, played as a film with typed captions and sound), or asks to turn a
  deck or document into a walkthrough. Not for a one-line answer, a comparison of options or a lookup.
---

# walk-me-through

A page that a colleague who did not get something clicks through and can explain back, with nobody
narrating. Every rule below has its reason in `references/principles.md`; each exists because a page
failed without it. Paths are relative to this file's folder. Run scripts with `python3 -I`; they
need only Python 3 and a Chrome or Chromium (`WALK_CHROME` points at one).

**First, should this be a page?** Answer in text when it fits in a sentence, when the reader is
comparing options, or when they are looking something up. A page is for a mechanism with steps, or
for a system of a few mechanisms, one per chapter.

## 1. Ground

Write down who reads it, what they already know, and what did not land. Find the raw material:
real data, real code, real output, not a summary. Pick one running example and keep it for the
whole page. Compute every value the page will show with a small script, never from memory.

## 2. Click list

Write the page as chapters and clicks: each click names the one thing that changes and has a
caption of at most 12 words that says what the change means. Show the reader the markdown from
`new_page.py clicks.json --markdown` and change it until they approve. Format and what makes a good
list: `references/click-list.md`, which also covers converting a deck (a faithful copy first).

## 3. Cast

Before building, list the things that exist in the subject and decide how each is drawn: a database
as a cylinder, a document as its own text, each kind of thing its own shape. Draw them, shoot
stills, and show the reader the stills. Words in a list do not show a picture, and the reader
judges the look by seeing it. `references/visuals.md` has the choices.

## 4. Build

`new_page.py clicks.json OUT_DIR` writes a page that runs at once, one placeholder per click. Replace
placeholders one at a time with real pieces and states (`references/visuals.md`, and the format in
`engine/walk.js`'s header). `assets/example/` is a finished page, `assets/pieces/` a tour.

## 5. Check

`check.py OUT_DIR` prints nothing. You have looked at every shot from `shoot.py OUT_DIR --mid 3,8
--strip`, the cover and the cards included. A fresh reviewer given `shots/attention.md` finds one
place to look on every click. A fresh reader, given only the shots and captions, explains it back.
Then open the page. Details: `references/checking.md`.

## 6. Film, when it will be sent or posted

`film.py OUT_DIR` plays the checked page as a video with no voice, `OUT_DIR/film.mp4`: each caption
types out beside the thing it is about, its one change starts a moment after the line is finished,
then the picture rests while the reader catches up, longer for a longer line. Each change makes the
sound of its kind: an arrival, a change in place, a move, a yes, a no, an underline, a clear, a new
chapter; a group arriving one item at a time ticks once per item, each a step higher. A click with
`on: 'word'` fires its change as the line types that word, for a caption that names the change
mid-line ("the call waits two seconds" moves on "waits").
Each line types with a soft key per letter (`--sounds events` leaves the keys out, `none` is silent). Words and motion never
overlap, because with no voice they compete for the same eyes. Nothing new
to build: the page is the source, and a page that passes `check.py` makes a sound video. The beat is
`FILM` in `engine/walk.js`, measured on shadcn's UI SDK video. Needs ffmpeg as well as Chrome.

## The rules in one breath

One change per click. One thing lit: the subject at full ink, everything else stepped back to about
a third, the rest of a list further. Point with brightness or a thin underline on the thing itself,
never a ring, a box or a glow. Every click has a caption: one sentence, 12 words, beside its
subject, in its own colour, and always on. Each screen is understood with nobody explaining it. Say
a thing once: a name on the thing, its meaning in the caption. Use the field's own terms, never a
paraphrase of them. The subject is the part that changed, large enough to find, near where the eye
already was. A new thing enters from the side of whatever sends it, and older things move aside or
shrink to make room, so the page does not only pile up. One fixed frame per chapter, no camera. A
chapter may open on a card: its title alone. Nothing on the stage that no click is about. Labels
name data. The data is the picture, each kind of thing its own shape, boxes only when containing is
the point. Real values only. No title above a picture, no controls, no speaker notes, no hint line.
A deck has a cover. The stage is 1600 by 900, scaled, on a flat dark neutral ground. Plain words, no
dashes or semicolons. Motion carries meaning: no bounces, no gradients, no sound on the page (the
video gives each kind of change its own quiet sound).

## Files

`engine/walk.js`, `walk.css` (copied into every page) · `scripts/new_page.py`, `check.py`,
`shoot.py`, `film.py`, `walklib.py`, `test_walk.py` · `references/principles.md`, `click-list.md`,
`visuals.md`, `checking.md` · `assets/example/` (hash table, with `values.py`) · `assets/pieces/`.
Keys on a page: arrows, space, Page Up and Down, Home, End or a click move, and `page.html#12` opens
click 12 finished.
