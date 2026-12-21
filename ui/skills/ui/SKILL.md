---
name: ui
description: >
  Design, build and verify new interfaces or rethink an existing screen. Use for app flows,
  dashboards, mobile views, interactive graphics, components, utilities and product pages.
  Study comparable work, compose around real content, remove noise and test the result in use.
  For sustained refinement of a direction the user likes use polish-ui, for specific visual
  defects use fix-visual, for step-by-step mechanism explainers use walk-me-through.
argument-hint: "[what to design or build]"
---

# UI

Start with what the person needs to see together. A runner choosing a privacy radius needs
to see which stretch of the course disappears. A dispatcher needs the whole departure board.
Both can be quiet. Only one should look like a map.

Keep design notes out of the interface. Use the requested medium and deliver the working result.
Paths here are relative to this file.

## Look before drawing

- Identify the person, the moment, the device and the next action. Find an actual record,
  image, paragraph or trace, including an awkward one. Use representative fixtures when
  necessary. Make sample data, estimates and stale readings distinguishable from live facts.
- Inspect the host in use. Follow its typography, components, navigation, density, interaction
  conventions and theme unless changing them is part of the brief. Check the actual container
  size. An embedded tool inherits a frame.
- For a new direction, inspect two strong human-designed examples doing this job at this scale.
  Prefer working states, recordings and product screenshots over launch pages and gallery shots.
  Use supplied or local work where available. If access is limited, work from what you can see
  and state the gap. Never invent observations.
- For each example, name **one visible choice, the work it saves, and where it would fail**.
  Look at what stays fixed when something opens, which marks get the strongest contrast, which
  edges line up, and what the designer left out. Turn the observation into a test for this screen.
  “Keeps the selected message in view while replying” can be checked. “Make it feel premium” can't.

## Choose a composition

On open-ended work, sketch two genuinely different arrangements with the **same content**.
Try changing what is simultaneous, where the hand acts or what the eye can compare.
A palette swap doesn't count. Pick the one that removes a lookup, a memory step or a detour
while preserving the clearest first impression. For a small addition, extend the host directly.

| What the person does | What earns the space | What to check |
| --- | --- | --- |
| Scan and act repeatedly | Aligned rows, quiet navigation, a clear selection and actions in predictable locations. Keep the worklist visible when useful. | Can you spot the exception, act, then find the next one without starting over? |
| Compare | Put alternatives on the same baseline, crop, units or time scale. Line up differences and keep the reference still. | Can you see what changed without remembering the previous tab? |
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
- **Look for a detail that works at two scales.** In a print studio's inbox, a thumbnail of each
  proof can replace the sender avatar. Open one and the same print becomes the work surface.
  Tap an ink swatch to lift that plate from the image. One detail now helps with recognition,
  navigation and editing. Look for an equivalent opportunity before adding ornament.
- **Compose the negative space.** Find a few shared edges. Align the heading, first meaningful
  glyph, marks and controls to them. Cluster related items tightly and spend larger gaps at
  changes of subject. Check optical alignment of icons, baselines and numerals at full size.
  Use uninterrupted space for a horizon or a photograph. Spend it on more rows in a queue.
- **Control visual weight.** Let the work carry the strongest contrast. Quiet persistent chrome
  before enlarging headings. Use size, weight, placement and space selectively. Avoid making
  every label bold or every state a filled pill. A boundary should explain grouping, clipping,
  elevation or interaction. Remove redundant rings, shaded trays and outer widget frames.
- **Make color do a job.** A control and its mark can share a hue. Also bind them by position,
  shape or words. Test without color. Let distinctive color come from the subject or brand.
  Match the host, or build tonal ramps in OKLCH and tune lightness separately in each theme.
  Keep text readable over the busiest part of a moving image.
- **Reject interchangeable styling.** Skip decorative KPI tiles, equal feature cards, glows,
  floating orbs, gradient lettering, emoji chrome and ornamental numbering. A cream page with
  italic type or a neon terminal can be just as generic. If the screen could change industries
  by replacing the nouns, revisit the content and composition. Familiar platform controls can stay.

Before extending a design, try it with the most demanding real content. A full inbox can
look calmer after adding a word to an ambiguous icon and removing its surrounding box.
A chart may need the precise difference printed beside two points that almost touch.
A landscape can carry the whole interaction if the sun actually disappears behind the ridge
at the time the control claims. Let the detail prove its value in use.

## Cut the narration

Cover the subtitle, hints, badges and legend. Restore only what someone would otherwise
have to guess. First try moving a label onto the thing it identifies, grouping by proximity
or making an action visible. Then use the shortest natural wording that settles the ambiguity.

- Say each fact once where it's used. Drop the eyebrow that repeats the title, the caption
  describing the chart and the paragraph explaining how to click. Keep editorial prose when
  reading is the task.
- Units alone can leave the role unclear. A camera dial can say `1/1000 s`.
  Two readings of `19 °C` can mean **Room** and **Target**. Keep labels that change a decision,
  even when there's only one value. Keep accessible names, necessary instructions, data provenance,
  risks, error recovery and the scope of irreversible actions.
- Use concrete verbs and sentence case. Attach units once (`200 m`). Write shorter sentences
  and let them wrap. Never clip a price, difference, primary question or tradeoff to fit a box.
  Keep distinguishing parts of long identifiers visible and make full values accessible.
- Give every apparent control a real effect, destination or explained unavailable state.
  Remove decorative search boxes, inert tabs and fake menus. Never invent social proof.

## Design the second action

Build one complete interaction before repeating the pattern. Try it twice.

- Show the consequence next to its cause. Keep the relevant object, scale and control stable
  as other details change. A new recommendation must never silently change the selection.
  Show what has focus, what is selected and what has actually been applied.
  After closing, undoing or removing an item, restore focus and position deliberately.
- Design for a full list, one item, no matches, unknown data, pending work and failure where
  relevant. Preserve drafts by item. Keep valid context during refresh, signal stale results
  and make retry safe. Avoid a full-page spinner for a local change.
- Follow the pointer directly during drag. Provide a tap and keyboard equivalent. Keep frequent
  and keyboard actions instant. Use short motion only to explain where something went or what
  caused a change. Anchor it to the trigger, allow reversal and respect reduced motion.
  Prefer transform and opacity. Skip page-load choreography in daily tools.

For web work use semantic elements, visible focus, generous touch targets (aim for 44 CSS px),
16px or larger touch inputs and zoomable layouts. Reflow drawings at container size so SVG
labels stay readable. Reserve changing label widths and use tabular figures for comparisons.
Supply fallbacks for missing host tokens. See
[craft.md](references/craft.md) for concrete CSS, contrast, responsive graphics and input recipes.

## Judge the rendered result

1. Capture the working view in its real host or closest available renderer. For responsive web
   work check wide, intermediate and narrow widths, supported themes and the point where the
   content barely fits. Inspect actual pixels. A scaled desktop screenshot hides mobile failures.
2. **At a glance**, does attention land on the work? Squint or reduce the image. Remove competing
   accents, rules and containers. **At reading size**, cut redundant words, check contrast,
   wrapping and collisions, then inspect again. Did an action start looking like passive text?
   Can someone tell what a control changes before touching it? Does the distinctive detail
   still carry meaning?
3. Exercise controls, keyboard and touch paths, awkward content, extremes and recovery.
   Compare before, during and after the action. Look for jumping targets, lost selection,
   stale output and a thumb or popover covering the result.
4. Revisit the strongest reference. Name the biggest remaining visible gap. Try a focused
   alternative and compare matched captures at the same size, state and content. Keep a change
   only if you can point to the benefit without losing clarity or behavior elsewhere.
   Recheck a different state. Report limitations honestly when rendering or interaction testing
   isn't possible.

For local web pages the optional checker uses Python 3 and installed Chromium, Chrome or Edge.
Run from this skill directory with absolute target and output paths, or use the project's tools.

```sh
python3 -I scripts/check_ui.py <html-file-or-url> --shots <scratch-dir>/shots
python3 -I scripts/check_ui.py <html-file-or-url> --widths 1280x840,728x800,390x844,320x720
```

Investigate findings in the rendered page. The checker samples resting states. Neither the word
count nor a clean run measures taste, verifies accessibility or proves an interaction works.
