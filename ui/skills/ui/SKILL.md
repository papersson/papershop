---
name: ui
description: >
  Design, build or review app flows, dashboards, mobile screens, interactive graphics,
  components, utilities and product pages. Keep reviews read-only. Use fix-visual for
  specific defects, polish-ui to refine an accepted direction and walk-me-through for
  step-by-step mechanism explainers.
---

# UI

What does the person need to see together? A runner choosing a privacy radius needs
to see which stretch of the course disappears. A dispatcher needs the whole departure board.
Both can be quiet. Only one should look like a map.

Match the request. For advice or critique, leave files untouched. Lead with blocked tasks
and access barriers. Point to the state and location, what goes wrong, the smallest useful
change and anything unverified. For a build, implement and test the requested scope. Keep a
copy pass or a component change local.

**Start every screen and state with no optional text.** Keep design notes out of the interface.
Paths here are relative to this file.

## Inspect every reference image first

**Every time you use this skill, before giving advice, reviewing, sketching or editing,
open and visually inspect every reference image.** Include every file in
`references/screens/` and every image supplied or linked as a reference for the task.
Use an image viewer or render each image locally at a size where you can see the details.
Captions, filenames, a sample of images and memory from a previous run never count.

Check off each image as you view it. Respect source limits. If an image fails to open,
try another viewer or the same image at its credited source. Identify any image you
still couldn't inspect and report the gap. A substitute cannot count as the original.

In [Linear’s inbox](references/screens/linear-inbox.png), find two rows in different
states. In [Figma’s canvas](references/screens/figma-canvas.png), trace one connection
between screens. What draws your eye first? What can you tell without an explanation?

After the full pass, use the [image and clip guide](references/screens.md) to choose
which examples to study more closely and which clips to play. For a changing
list, compare [late search results](references/clips/vercel-find.mp4) with
[a deliberate sort](references/clips/notion-sort.mp4). Which rows should move?

- Identify the person, the moment, the device and the next action. Find an actual record,
  image, paragraph or trace, including an awkward one. Use representative fixtures when
  necessary. Make sample data, estimates and stale readings distinguishable from live facts.
- Inspect the host in use at the actual container size. Check its accepted decisions,
  product terms and component behavior. Follow its type, navigation, density and theme unless
  the brief changes them. A shipped screen alone can't explain a policy or its rationale.
  In a [conversation](references/screens/claude-artifact.png), keep the question and result in reach.
- For a new direction, inspect two strong human-designed examples doing this job at this scale.
  Count a bundled picture only where it fits. Prefer working states, recordings and product
  screenshots over launch pages. For motion, play the transition. If playback fails, inspect
  successive frames and flag unverified timing. Never invent observations.
- For each example you apply, name **one visible choice, the work it saves and where it would fail**.
  When examples disagree, find the constraint that changes the answer. Does a technician
  need to spot a crack or distinguish two identical-looking lots? Test that choice here.
  A still can show placement. Check dismissal, focus and timing in use.

## Start with the work

Make the first sketch from the real content and controls alone. Include the labels people
need to find and use them. An article, a message and a table of results are all content.
Preserve requested wording, accessible names and required disclosures. Check what the host
already says. Don't reserve space by default for an eyebrow, title, subtitle, hint, badge,
summary or caption. Give that space to the work.

Try the task. Before adding any words, ask **what would someone miss, misread or do wrong
here without them?** If you can't point to a specific loss, leave them out. Try grouping,
position or a clearer control first. If a gap remains, state just the missing fact beside
the thing it clarifies, in the state that needs it.

Under “Delivery”, go straight to dates and prices. Skip “Choose a delivery option below”.
If tomorrow’s delivery depends on ordering by noon, put that cutoff beside tomorrow’s date.

- Use concrete verbs and sentence case. For a close call compare Figma's
  [original tips](references/screens/figma-before.png) with the
  [revision](references/screens/figma-after.png). Which control would you use to add space?
- Attach units once (`200 m`). Two readings of `19 °C` can mean **Room** and **Target**.
  Keep the role clear even with one value. Preserve provenance, necessary instructions,
  risks, error recovery and the scope of irreversible actions.
- Skip recaps of visible choices. Repeat a fact only when it answers a different question.
  A label on a peak locates it. The same reading in an aligned column lets you compare days.
  See Tide Guide’s [day](references/screens/tide-guide.webp) and [tables](references/screens/tide-tables.webp).

## Choose a composition

On open-ended work, sketch two genuinely different arrangements. Change what is simultaneous,
where the hand acts or what the eye can compare. Give both the **same records, actions and
level of finish**. Compare at working size, including the original on a redesign. Which
removes a lookup, a memory step or a detour? Show both if the person is choosing a direction.
For a small addition, extend the host directly.

| What the person does | What earns the space | What to check |
| --- | --- | --- |
| Come back after a break | Lead with the goal, the latest meaningful change and any decision still open. Keep the evidence one step away. | Without reading the history, can you tell what needs you and what can proceed? |
| Scan and act repeatedly | Aligned rows, quiet navigation, a clear selection and actions in predictable locations. Keep the worklist visible when useful. | Can you spot the exception, act, then find the next one without starting over? |
| Compare | Open on the comparison when that is the task. Match baseline, crop, units or time scale. Line up differences and keep the reference still. | Can you see what changed without remembering the previous tab? |
| Adjust or explore | Give the image, trace, map or timeline room. Put a handle and its reading at the point of change. A large live value works when that value is the answer. | Move to both limits. Does the effect remain visible around the pointer or thumb? |
| Enter, edit or confirm | Keep labels, input and consequence together. Put recovery beside the field. Show scope and cost before commitment. | Can you correct one error without losing other work? |
| Read, discover or decide to buy | Let the story, imagery or product demonstration lead. Give prose a comfortable measure and each section a fresh piece of evidence. | Is the subject recognizable in the first view? Does the next view earn the scroll? |

Choose one hierarchy per task. Several panes can form one comparison. A second pane that
merely retells the first goes. Let the workload set the item count. When width runs out,
preserve the relationship that matters, even if the layout changes completely. A desktop
inspector might become a detail view that returns to the same filtered row and scroll position.

See [examples.md](references/examples.md) for different jobs involving the same material.

## Give the work character

Decide what should be seen first, what rewards a closer look and what should fade into the
background. Then make one choice that could only have come from this subject.

- **Build from the material.** Crop a photograph to expose the detail being judged. Let the
  actual coastline shape a route view. Use the real pattern of notes as the sequencer's controls.
  Pick a schematic when it reveals a relationship a realistic rendering would obscure.
  Resolve the focal image, illustration, typography or data drawing early. Inspect it at
  delivery size before building the rest around it. If the design depends on a photograph,
  find or make an appropriate one. A placeholder cannot test that composition.
- **Show the product in use.** For a demo, follow one real task from the opening view
  through the action to the changed result. Spend screen space on that change. A familiar
  metaphor can still leave someone wondering what the application looks like.
- **Look for a detail that works at two scales.** In a print studio's inbox, a thumbnail of each
  proof can replace the sender avatar. Open one and the same print becomes the work surface.
  Tap an ink swatch to lift that plate from the image. One detail now helps with recognition,
  navigation and editing. Look for an equivalent opportunity before adding ornament.
- **Compose the negative space.** Find a few shared edges. Align the heading, first meaningful
  glyph, marks and controls to them. Cluster related items tightly and spend larger gaps at
  changes of subject. Check optical alignment of icons, baselines and numerals at full size.
  Use uninterrupted space for a horizon or a photograph. Spend it on more rows in a queue.
  If a cleanup leaves an empty shell, enlarge the part someone came to see. Give a drawing
  the room to show its labels. Let its proportions set the frame.
- **Control visual weight.** Let the work carry the strongest contrast. Quiet persistent chrome
  before enlarging headings. Use size, weight, placement and space selectively. Avoid making
  every label bold or every state a filled pill. A boundary should explain grouping, clipping,
  elevation or interaction. Remove redundant rings, shaded trays and outer widget frames.
  Check again after removal. A card inside a card may need only the same divider as its neighbors.
- **Make color do a job.** A control and its mark can share a hue. Also bind them by position,
  shape or words. Test without color. Let distinctive color come from the subject or brand.
  Match the host, or build tonal ramps in OKLCH and tune lightness separately in each theme.
  Keep text readable over the busiest part of a moving image.
- **Reject interchangeable styling.** Skip decorative tiles, glows, gradient lettering and
  emoji chrome. If replacing the nouns could change industries, revisit the content and
  composition. Familiar platform controls can stay.

Put ordinary and difficult records through the same controls. Try near-identical names,
missing details or values that nearly overlap. Enlarge text in the narrowest real container.
Read the selected value inside each closed control. A page can fit while a choice is clipped.
Can someone still pick the right item, see what changed and recover? Recheck ordinary data.

## Design the second action

Build one complete interaction. **Try the next action before the first settles.**

- **Change of mind.** Reopen a closing menu. Reverse a choice and let the older response
  arrive last. After callbacks finish, content, selection and focus must reflect the latest intent.
- **Commitment.** In a local test, submit with the keyboard. Check that the first request
  has actually started. While it's pending, try the button. Count requests and confirmed
  effects. One visible row could hide two sends. Fail the request, keep the draft, retry
  and confirm one effect. If the service accepts repeat requests, verify its guarantee
  directly. Only show success after confirmation. Never make a live transaction to test this.

Follow the work through the states that matter.

- Give every apparent control a real effect, destination or explained unavailable state.
  Remove decorative search boxes, inert tabs and fake menus. Avoid inventing a sign-off step
  for someone who asked to inspect or annotate. Never invent social proof.
- Show the consequence next to its cause. Keep the relevant object, scale and control stable
  as other details change. A new recommendation must never silently change the selection.
  Show what has focus, what is selected and what has actually been applied. For a small
  success like Copy, try changing the control in place and announcing the result accessibly.
  Reserve space for it beside the longest value. Keep failures visible until resolved.
- Expand the full record, collapse it and continue from the same spot. Exercise shared
  actions in preview and full view. Save, close and reopen to verify persistence. Return
  after the data changes. Restore focus and position after closing, undoing or removing.
- When timing is part of the task, decide what the person should know before they act.
  A quiz can hide the answer on screen and give it away in audio. Check the picture, sound
  and accessible announcements before the reveal, after it and on replay.
- Match an empty view to its cause. Create a first record, clear a filter or retry a failed
  load. Preserve drafts by item and valid context during refresh. Signal stale results.
  Try an input the product cannot handle. If the main view stops, check that a preview,
  export or replay cannot silently carry on with the example values.
- Follow the pointer directly during drag. Provide a tap and keyboard equivalent. Keep frequent
  and keyboard actions instant. Use short motion only to explain where something went or what
  caused a change. Anchor it to the trigger, allow reversal and respect reduced motion.
  Prefer transform and opacity. Watch a transition at normal speed and interrupt it midway.
  Skip perpetual activity on a reading surface and page-load choreography in daily tools.

For web work use semantic elements, visible focus, generous touch targets (aim for 44 CSS px),
16px or larger touch inputs and zoomable layouts. Reflow drawings at container size so SVG
labels stay readable. Reserve changing label widths and use tabular figures for comparisons.
Supply fallbacks for missing host tokens. Use the relevant [craft checks](references/craft.md)
for graphics, forms, overlays, gestures, shared components and motion.

## Judge the rendered result

1. Capture the working view in its real host or closest available renderer. For responsive web
   work check wide, intermediate and narrow widths, supported themes and the point where the
   content barely fits. Inspect actual pixels. A scaled desktop screenshot hides mobile failures.
2. **At a glance**, does attention land on the work? Squint or reduce the image. Remove competing
   accents, rules and containers. **At reading size**, cover the added copy and try the task
   again. Cut what the layout now makes clear. Can you spot the action and predict its effect
   without hovering? On forms, type into the fields. Labels must stay visible after placeholders
   disappear. If the text says “B”, find B in the picture without guessing. Check contrast,
   wrapping and collisions. Keep prices, differences, questions and tradeoffs fully visible.
   Keep long identifiers distinguishable and their full values accessible.
3. Exercise controls, keyboard and touch paths, interruptions and recovery.
   Move the pending item away from the top of a queue. Can you still find it? Opening a
   record, selecting it and finishing the work may all be different events.
   Compare before, during and after. Check for jumping targets, stale output and a thumb
   or popover covering the result. Verify the effect outside the visible feedback.
4. Reopen the most relevant image beside the render. Test the choice you took from it.
   Name the biggest remaining visible gap. Try a focused alternative and compare matched
   captures at the same size and state. Reuse the exact artwork and data so a better
   illustration can't win a layout comparison. Keep a change only if you can point to
   the benefit without losing clarity or behavior elsewhere.
   Recheck a different state. In the handoff, point to one visible result of the comparison
   and any untested behavior. Leave the critique out of the interface.

For local web pages the optional checker uses Python 3 and installed Chromium, Chrome or Edge.
Run from this skill directory with absolute target and output paths, or use the project's tools.

```sh
python3 -I scripts/check_ui.py <html-file-or-url> --shots <scratch-dir>/shots
python3 -I scripts/check_ui.py <html-file-or-url> --widths 1280x840,728x800,390x844,320x720
python3 -I scripts/check_ui.py <test-page> --widths 320x720 --double-text --shots <scratch-dir>/shots
```

On disposable pages, `--double-text` enlarges existing HTML text with the root size fixed.
Check actual zoom separately. `--tab-order` sends Tab and runs focus handlers. Verify findings
in use. A clean run cannot establish accessibility, visual quality or correct behavior.
