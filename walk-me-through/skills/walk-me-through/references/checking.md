# Checking

A page is done when all four checks pass, in this order. Each catches what the one before cannot.

## 1. The checker prints nothing

```
python3 -I scripts/check.py OUT_DIR
```

It loads the page with `?check` in headless Chrome at 2000x1150, 1440x900 and 1280x720 and prints
one line per problem, exiting 1 on any:

- a click that changes no object, or more than one (a `clear` may hide many and change nothing else)
- a click whose named object is not the one that changed
- a click with no caption (a card and a clear are the exceptions)
- a caption over 12 words, with two sentences, a question, a dash or a semicolon
- three or more words on the stage that the caption repeats
- text that overlaps other text, the caption included, or runs off the stage
- a `part` selector that matches nothing, or points at something hidden
- a card that changes an object
- more than one thing at full ink
- a subject under 0.2% of the stage, too small to find at a glance
- a subject more than 480 px from the last one, in the same chapter, that did not travel there
- text under 20 px on the stage, or a label (a chip's name, a card's title or field) over four words
- an object no click is about and not marked `context`
- a stage that does not fit the window, letterboxed
- a page error: an unknown object or state, a bad tree path, a script error
- drift from the approved `clicks.json`: a different number of clicks, chapter titles, a caption,
  an object or a state
- prose anywhere on the stage (titles, captions, labels) with a dash or a semicolon

Two notes do not fail the check. Placeholders left: a page with placeholders is not done. A caption
that found no room beside its subject and fell to the bottom of the stage: make room for it.

The checker sees text boxes and tones, not meaning. It cannot see a crowded picture, a bright thing
that is not the point, or a caption that does not match its picture. That is checks 2 and 3.

## 2. You have looked at every screenshot

```
python3 -I scripts/shoot.py OUT_DIR --out shots --mid 3,8 --strip
```

This writes every click finished at the three sizes, the chosen clicks frozen mid-motion,
`strip.png` (every click as a small multiple, with its caption) and `captions.md`. Open every image
yourself, the cover and the cards too (the strip first, for the whole argument at a glance), and
look for what a script cannot see:

- a screen that someone opening it cold would not understand: a thing with no name, a caption that
  assumes the click before
- a caption far from its subject, or a stage that has only piled up, with the newest thing wherever
  room was left
- a thing drawn as a box with a word in it that has a shape of its own, or drawn outside the thing
  it belongs to
- a frame that is top-heavy or lopsided, with the subject small in a corner
- more than one thing moving in a mid shot
- a click where you cannot say in a word where the eye should be
- a quiet thing that still competes, or a bright thing that is not the point
- an underline, if any, missing the change, and any ring, box, plate or glow used to point
- a thing entering from a side that says something false about where it comes from
- a crowded or boxy picture: containers where nothing is contained, words in boxes instead of data
- a label that explains (it belongs in the caption)
- a caption that does not match its picture, or repeats it
- a number that differs from the script that computed it

Then be the hostile tester for a minute in a real browser: resize the window, press Back after a
glide, open `page.html#7` fresh, turn on reduced motion. Watch a few clicks move: the shots show
where things settle, not how they got there.

## 3. An attention reviewer finds one place to look on every click

`shoot.py` also writes `shots/attention.md`, a brief for a reviewer who looks only at where the eye
goes. Give it to a fresh subagent (not a fork, which would know what each click means). For every
click it names the place to look and what sends the eye there, then anything that competes, a jump
with nothing to follow, a consequence that does not wait for its own click, an absence that is not
drawn, clutter, and what the order would wrongly teach someone new to the subject. Fix each finding
it can point to in a shot, by dimming, waiting, moving closer, growing or splitting a click, then
shoot again.

This is separate from the fresh reader below, because a reader who understood the page can still
have had to search for every change, and a reader asked about the subject does not report that.

## 4. A fresh reader can explain it back

Give a reader who has not seen the page or the conversation only the finished screenshots at one
size with their captions (`shots/captions.md`, or `shots/strip.png`). A subagent works. Ask:

1. In three sentences: what does it explain, how does it work, and what is the one thing to
   remember?
2. Which screen confused you?
3. Which caption could you not connect to its picture?

Compare their three sentences with what the page was meant to land, written down at the grounding
stage. If they miss the point, fix the click list (order, a missing click, a chapter doing two
things), not the wording. Re-approve the changed list with the reader, rebuild those clicks, and
run all four checks again.

## Then open it

Open the page for the reader (`page.html`, from disk, no server) and tell them in one line that
arrows or a click move and `#N` links to a click.
