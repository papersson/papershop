---
name: fix-visual
description: >
  Repair a page, tool, slide, deck, diagram or film frame. Use for /fix-visual, targeted UI
  fixes, clutter, too much text, unclear labels, generic visuals, clipping or "where should I look?"
  Compare the rendered defect with reference images, then check the repaired view in use.
  Preserve the existing direction. For film pacing, sound and voice-picture sync, use
  visually-explain or studio.
---

# fix-visual

Fix the named artifact or, by default, the last visual you produced in this session.
Start with the user's complaint. Keep the visual language and behavior they liked.

## Compare before changing anything

1. **Reproduce the complaint.** Capture the actual view at its intended size, including a
   phone layout when relevant. Save the state where it fails. For a film, inspect stills and
   play through the change. For an interaction, try the step before and the way back.
   Match feedback to the version the person saw. Check whether the current version still fails.
2. **Always open the closest reference below as an image.** Paths are relative to this file.
   Use an image viewer or render the file locally. Inspect any supplied target and the nearest
   working example in the host, too. They set the direction. Pick the detail that explains
   the problem, even if the rest of the picture would be wrong here.

   | Complaint | Images to open | Question for the original |
   | --- | --- | --- |
   | Too busy, too many containers | [Linear sidebar](references/screens/linear-sidebar.png) and [inbox](references/screens/linear-inbox.png) | Which boundary or change in emphasis tells you where you are? |
   | Too much text | [Linear inbox](references/screens/linear-inbox.png) | Which words belong to the work and which are the designer's notes outside it? |
   | Unclear controls | Figma [before](references/screens/figma-before.png) and [after](references/screens/figma-after.png) | Can you predict the effect of each control before touching it? |
   | Wrong result opens | Open [Vercel Find](references/screens/vercel-find.jpg) and play [late matches](references/clips/vercel-find.mp4) | When results arrive, does Enter still act on the item you chose? |
   | Hard to compare choices | [Airbnb homes](references/screens/airbnb-compare.png) or [Stripe currencies](references/screens/stripe-currency.png) | Which difference must stay visible while you decide? |
   | Tools crowd out the work | [Figma canvas](references/screens/figma-canvas.png) or [Claude artifact](references/screens/claude-artifact.png) | What needs to stay visible while editing? |
   | Hard to read a chart | Tide Guide [day](references/screens/tide-guide.webp) and [tables](references/screens/tide-tables.webp) | Can you locate one reading and compare it with another? |
   | A diagram, slide or frame fails to explain | [Moon phases](references/screens/moon-phases.png) | Can you trace one cause to its effect without holding a previous view in memory? |

   The [image and clip guide](references/screens.md) gives sources, limits and more cases.
   For a different medium or problem, inspect a strong example of that job. If a file fails,
   open its credited source or a comparable accessible example within the brief. If you cannot
   see the pictures or reproduce the defect, state the gap. A caption cannot verify a visual.
3. **Locate the failure and name what must survive.** Removing a frame around every result
   should leave the selection unmistakable. Preserve essential controls, accessible names,
   warnings, provenance and required wording. For a UI, try the affected area without
   optional text first. Leave unrelated styling and content alone.
4. **Make the smallest effective repair in the source.** Compare matched captures side by
   side with the same content, size, theme and state. Reopen the reference and check the
   detail you borrowed. Repeat the failing action and check a neighboring state. Keep the
   change only if it helps without creating a new problem.
5. **Show the corrected result** in the requested medium or give a direct link. Say where
   the change helps and what you could verify. Keep design notes off the work itself.

## Which words stay in a UI?

In a working copy, remove optional text **all at once**, including the space for titles,
hints, badges, summaries and captions. Start with the actual content, controls and their
labels. Check what the surrounding app already tells you.

Try the task from that version. **What would someone miss, misread or do wrong here?**
First try moving a label, grouping related items or naming the action more precisely.
Restore only the missing information, beside the thing it explains and when it matters.
Keep risks visible before commitment and show recovery where the error occurs. Cover the
restored words in the final render. Cut anything the layout now makes clear, including
recaps of visible choices. Repeat a fact only when it answers a different question.

“Repeat weekly” needs no sentence explaining the checkbox. If saving will email everyone
again, show that consequence beside the checked option before the person saves.

## What to check

1. **Cut twice.** Cover shortcut hints, counters, secondary status, extra tabs, nested frames
   and repeated captions. Remove what nobody misses. Look again after the first cut.
   Keep tabs if switching gives each drawing room and the task needs one at a time.
   For comparison, keep the differences together.
2. **One place to look.** Give the crucial step enough size, contrast and breathing room.
   Reveal things in the order the story needs them. In motion, watch at normal speed.
   Can you see and read the step before the next change, without having to pause?
3. **Draw the real thing.** Show a document as a page of text, a chunk as a piece cut from it,
   an index as its entries. If two rankings merge, show both rankings and the merge.
   If the subject is a product, show someone using the interface and the result of the action.
   Give that image the space a decorative analogy was taking up.
4. **Match the question.** Draw a relationship or sequence that a wall of words obscures.
   Keep an aligned table when someone needs to look up exact values. Try putting a small
   drawing next to each row if they need to spot a pattern as well.
5. **Distinguish what matters.** Move a label to the object it names. State the unit once per
   scale or column. Distinguish facts, estimates and examples. Preserve the difference between
   values with the same unit, such as a current reading and a target. If a sentence refers
   to A and B, locate both marks in the final picture without using the source file.
6. **Obvious to use.** Try the first action without instructions. On forms, check that labels
   stay visible after placeholders disappear. Can someone collapse “Show all”, dismiss a detail,
   undo an edit or recover their place? Test a repeated action in compact and expanded views.
   Keep required actions reachable without hover and beside long values.
   If the interface says “Saved”, reopen the item to check the change survived.
   When a choice is invalid, check the preview and any replay for contradictory instructions.
7. **Color carries meaning.** Keep a consistent hue for the same object or state. Give it
   another cue too. Check that the meaning survives without color.
8. **Made for the screen it will be seen on.** Do not truncate text or hold it to a narrow column
   without reason. Check the layout at the sizes it will be read at, phone included when that is
   likely. Redraw a small chart at its actual width and check the smallest type at normal zoom.
9. **No visible defects.** Look for flicker, a soft or low-resolution render, text cut off or
   overlapping, an element scaled past its frame, and a label touching a drawing. Check moving
   content at normal speed and pause where two things cross or a label changes.
10. **Check for overcorrection.** A cleaner view should still have character. Spend recovered
    space on the drawing, the important difference or a comfortable pause between groups.
    Restore any number, movement or detail that made the original easier to understand.

When the complaint is “generic”, try removing decorative left borders, repeated pills
and strings of labels separated by centered dots. Replace a stock icon or summary tile with the real
object, such as a proof thumbnail that opens into the artwork. For “flat”, try stronger
separation of foreground and background. Motion can help track an object through a change.
Check the still frame too. Avoid adding idle motion to a screen people need to read.

## Films

Inspect the frame and watch the sequence. Use the film's own checks for pacing, pauses,
sound levels and voice sync where available, including visually-explain's director loop or
studio's `check` and audio checks.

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
