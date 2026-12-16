---
name: fix-visual
description: >
  Fix a page, tool, slide, deck, diagram or film frame the agent made, against the corrections the
  user keeps making: anything the job does not need, no single place to look, generic boxes instead
  of the real thing, text where a picture would do, unlabelled things, unclear what to do, colour
  without meaning, the wrong screen size, and visible defects. Use when the user invokes /fix-visual
  or says it is cluttered, confusing, generic, "where should I look", "keep it clean". For film
  pacing, sound and voice-picture sync, use the checks in visually-explain or studio.
---

# fix-visual

The user invokes this when something you made looks wrong to them. Look at it as they will see it,
find what they keep objecting to, fix it, and show them the result.

## What to fix

By default, the last visual thing you produced in this session. If the user names a file, page,
slide or frame, fix that. If they add a complaint ("too many tabs", "where do I look?"), fix that
first and then go through the rest.

## How

1. **Look at it rendered, as the user will see it.** Open it at the size they will use: the desktop
   window, and a phone if it is a page someone will read on one. Take screenshots with
   `agent-browser` (see `agent-browser --help`). Judge only what you have seen. For a film, look at
   stills from each scene and at short motion clips around every change.
2. **List the problems against the checklist below**, each tied to a place ("top bar: three rows of
   tabs", "slide 4: title, caption and body text at once").
3. **Fix them in the source**, then render again and compare before and after side by side. Keep a
   fix only if the after is better at the thing the user asked for.
4. **Open the result where the user can see it**: `open <path>` on the Mac, or their browser for a
   served page. Then say in a few lines what you changed and why, by place.

Fix only the problems. Do not take the occasion to restyle what the user has not objected to.

## Checklist, most common first

1. **Nothing the job does not need.** Go through every element that is not the content or a control
   the task needs, and remove it unless you can say who needs it. The usual offenders are:
   - keyboard-shortcut labels, counters, status fields, chapter or page numbers;
   - extra rows of tabs, corner labels, footnotes, notes about the page itself;
   - duplicated navigation, and annotations that restate what is drawn.
2. **One place to look.** At each moment, one thing should hold the eye. Reveal things in the order
   the story needs them rather than laying everything out at the start. Give the thing that matters
   size, position and contrast; let the rest step back. A slide or frame carries one short line of
   text at most when the picture does the work.
3. **Draw the real thing.** Show what an object actually is, not a labelled box: a document as a
   page of text, a chunk as a piece cut from it, an index as its entries. Draw the step that carries
   the point: if two rankings are merged, show both rankings and the merge.
4. **A picture where a picture explains better.** When a concept, a structure or a comparison
   reaches the viewer as paragraphs, a term list or a table, draw it instead and keep the words for
   what only words can say.
5. **Everything shown is named.** Each thing on screen that the viewer must tell apart gets a short
   label saying what it is, and each number gets its unit. Mark an example as an example.
6. **Obvious to use.** A page or tool someone will work in says on its first screen, in one line,
   what to do there. It has a visible control for each action the job needs, including the basic
   ones (delete, undo, go back). The whole task fits on one page with nothing to run elsewhere.
7. **Colour carries meaning.** Use a few colours, each standing for one kind of thing, consistently
   across the piece. Do not strip colour out so that everything looks alike, and do not add hues for
   decoration.
8. **Made for the screen it will be seen on.** Do not truncate text or hold it to a narrow column
   without reason. Check the layout at the sizes it will be read at, phone included when that is
   likely.
9. **No visible defects.** Look for flicker, a soft or low-resolution render, text cut off or
   overlapping, an element scaled past its frame, and a label touching a drawing.
10. **Do not swing to the other extreme.** If the last correction was "too much", the fix is less of
    it, not none: keep the numbers, motion or detail the piece needs. If the user asked for a middle
    ground, find one.

Two corrections are matters of taste and apply only when the user raises them. When they say it looks
generic or like a default AI look, make one deliberate choice of your own (a typeface, a palette, a
drawing style) and say what it is. When they call it flat or sterile, add depth, texture and small
ongoing motion where the medium allows it.

## Films

This skill covers what is on screen in a frame or a scene: clutter, focus, what is drawn, labels,
colour and defects. Pacing, pauses, sound levels and keeping the picture in step with the voice
belong to the film plugins' own checks (visually-explain's director loop, studio's `check` and
audio checks); run those as well when the piece is a film.

## Examples

These are anonymised from real corrections.

A data page had three sets of tabs on one view and a legend explaining a dashed line nobody needed.
The fix kept one row of tabs and removed the legend and the line.

An explainer film drew its search system as a row of labelled rectangles. The user called it "a lot
of generic boxes". The fix drew each part as what it holds: pages of text, the pieces cut from
them, and a list of entries for the index.

A slide had a title, a caption and two paragraphs over a diagram. The user said there was too much
text and that the eye should go to one thing. The fix kept the diagram and one short line.

A labelling tool opened on an empty canvas. The user asked what they were supposed to do and how to
delete an item. The fix added one line at the top saying what to do and a visible delete button on
each item.
