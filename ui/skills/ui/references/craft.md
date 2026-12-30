# UI craft checks

Pick the checks that fit the surface. Start with the controls in the actual product.
Use an existing preview for states that are hard to reach safely.

## 1. Standalone tokens, responsive drawings and color

Use the host's semantic tokens. Keep roles distinct even when two colors happen to match
today. Supply fallbacks where a host variable might be missing. Declare only the color
schemes the surface supports. This standalone example follows the system in both modes.

```css
:root {
  color-scheme: light dark;
  --ink: var(--foreground, CanvasText);
  --paper: var(--background, Canvas);
  --soft: var(--muted-foreground, color-mix(in oklab, var(--ink) 72%, var(--paper)));
  --rule: var(--border, color-mix(in oklab, var(--ink) 14%, var(--paper)));
  --face: var(--card, color-mix(in oklab, var(--ink) 4%, var(--paper)));
  --ok: var(--success, light-dark(oklch(0.44 0.10 165), oklch(0.80 0.12 165)));
  --bad: var(--destructive, light-dark(oklch(0.49 0.16 32), oklch(0.80 0.13 32)));
  --hairline: 1px;
  --card-ring:
    0 0 0 var(--hairline) rgb(0 0 0 / 0.07),
    0 1px 2px -1px rgb(0 0 0 / 0.06),
    0 3px 8px -2px rgb(0 0 0 / 0.05);
}

@media (min-resolution: 2dppx) {
  :root { --hairline: 0.5px; }
}

@media (prefers-color-scheme: dark) {
  :root {
    /* Drop shadows vanish on dark grounds; use a single crisp white-alpha ring. */
    --card-ring: 0 0 0 1px rgb(255 255 255 / 0.09);
  }
}

/* Prevent author display:flex / display:grid classes from overriding HTML [hidden]. */
[hidden] { display: none !important; }
```

Check the meaning of each token. Many hosts use `--muted` for a background. In an app with
its own theme switch, bind `color-scheme`, the ring and the ink to that setting. Test a
light app on a dark system and vice versa, including native fields and menus outside the
component tree.

### Responsive drawings

- Establish reading size in the final container. For a graph, use a steady plot height and recompute x positions from the actual width. A `viewBox` of 704 units squeezed into 320px turns 12-unit labels into 5.5px text. A non-scaling stroke does nothing for type.
- If the drawing must scale as one piece, place labels in an HTML overlay anchored to the same data coordinates. Keep the coordinate origin, padding and aspect ratio consistent. For canvas, scale the backing store for device pixel ratio while laying out type in CSS pixels. Supply equivalent text or a data view for meaningful graphics.
- On a narrow axis, remove intermediate ticks before shrinking labels. Keep the endpoints, the reference and the active value distinguishable. Flip a callout near an edge. Try coincident points, long localized values and a selection under the thumb. Keep a precise reading available when the difference is narrower than a marker.
- Draw the active control and its mark with a common accent and an independent cue such as shape or stroke. Try putting a line sample inside the corresponding selector. Give the selector its own focus and selected states. Preserve a key when moving labels onto the marks would obscure the data.
- Bind movement to the underlying data. Invert the SVG screen transform for pointer coordinates. Preserve pointer capture, handle cancellation and offer tap and keyboard alternatives. Leave page scrolling available outside the interaction.

A plot with a fluid width and a fixed height can redraw in CSS pixels. Observe a container whose size is independent of the drawing. Clean up the observer on unmount.

```js
const observer = new ResizeObserver(([entry]) => {
  const { width, height } = entry.contentRect
  if (!width || !height) return
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`)
  drawPlot(width, height)
})
observer.observe(plotContainer)
```

### Color and contrast

- Mix neutral grays in `oklab` or `srgb` to avoid an unintended tint between two hues.
- For new brand and semantic ramps, start in OKLCH. Taper chroma near white and black and check the result in sRGB.
- Check the result over the actual background. Aim for 4.5:1 or better for normal text and 3:1 for large text and essential control graphics. Widen the lightness gap first. Test focus, selected, error, disabled explanations and dark states individually.
- Choose dark-mode accents by role on their own ground. Keep high contrast for text and lower the emphasis of decorative lines and inactive surfaces. Use a single translucent light ring over flat tonal steps where a light-mode shadow no longer separates surfaces.
- If an image edge disappears into the page, try a translucent inset outline. Check that it preserves detail at the crop boundary.

## 2. Concentric radii and optical alignment

If nested rounded corners look pinched, try concentric arcs.

```text
innerRadius = max(0, outerRadius - padding)
```

For example, a container with a 12px radius and 3px padding takes a 9px inner radius.
With a much larger gap the two surfaces may read independently.

Check these adjustments at the final size.

- On a button with a trailing chevron or external-link icon, reduce inline-end padding by `2px` (`padding-inline: 14px 12px`) so the icon's open whitespace does not make the label look pushed left.
- On a triangular play glyph inside a circle, nudge the path `1-2px` toward its point while keeping the button's hit area centered.
- Size inline SVG icons to match adjacent text weight: `1.5px` stroke alongside `400` regular copy, `1.75-2px` alongside `500-600` medium/semibold labels, using `stroke="currentColor"` from a single consistent icon set.

## 3. Typography and truncation rules

- Check the real font at the delivered size. Align numeric columns on a common edge and use `font-variant-numeric: tabular-nums`. A queue can use one working size with differences in ink, weight and placement. If starting without a type system, try these ranges and adjust to the actual face and task.
  - A single reading that is the main answer (`22-36px`, e.g. `clamp(22px, 4.5vw, 34px)`): `line-height: 1.12-1.2`, `letter-spacing: -0.02em` to `-0.03em`, `text-wrap: balance`, `tabular-nums`.
  - Body (`15px` default on focused tools, `14-16px` range): unitless `line-height: 1.48-1.6`, `letter-spacing: 0` (or `-0.005em`), `max-width: 65-72ch`, `text-wrap: pretty`.
  - Section and card titles (`17-22px`): `line-height: 1.22-1.32`, `letter-spacing: -0.015em` to `-0.025em`, `text-wrap: balance`.
  - Large display headings (`32-56px`): `line-height: 1.05-1.15`, `letter-spacing: -0.02em` to `-0.035em` (never past `-0.04em`), `text-wrap: balance`.
  - Small uppercase labels (use sparingly, only for genuine taxonomy such as HTTP verbs or units): `11-12px`, `letter-spacing: +0.05em`.
- Test the fallback font while the real one loads. Enlarge text, then try the longest supported translation. In right-to-left layouts, check mixed-direction identifiers and units. Isolate an inserted name with `<bdi>` where its direction could reorder nearby punctuation.
- Select the longest option and close the menu. Can you still read the value beside its arrow? Check each label against its own hit area. If the controls fit only at the default text size, try stacking them and repeat the task.
- Space by relationship. A heading sits closer to the content it governs than to the section that preceded it.
- Put `min-width: 0` on flex and grid children so long URLs, code tokens, or user strings wrap cleanly via `overflow-wrap: anywhere` instead of blowing out mobile width.
- Truncation policy by data role:
  - Primary questions, explanations, tradeoffs, and titles wrap naturally. Never clamp them with `...`.
  - Numbers, prices, counts, timestamps, and status verdicts are never truncated.
  - Find where identifiers differ before shortening them. Middle truncation can preserve a suffix or hide the only distinguishing digits. Wrap the value or expose that difference directly. Keep the full string accessible to touch and keyboard users.

## 4. Keep targets stable

Point at the next action before a preview loads. Delay the media, then press before it
arrives and release after. Check which item actually opens. Reserve space using known
dimensions. Repeat after typing, validation and a user-requested reorder.

### Width-locked multi-state button (`Copy reply` -> `Copied`)

Stack every state label inside a single `inline-grid` cell so the widest label reserves the exact width in all states:

```html
<button type="button" class="btn-lock" data-copied="false">
  <span class="label-default">Copy reply</span>
  <span class="label-done">Copied</span>
</button>
```

```css
.btn-lock {
  display: inline-grid;
  place-items: center;
}
.btn-lock > span {
  grid-area: 1 / 1;
  white-space: nowrap;
}
.btn-lock .label-done { visibility: hidden; }
.btn-lock[data-copied="true"] .label-default { visibility: hidden; }
.btn-lock[data-copied="true"] .label-done { visibility: visible; }
```

Keep `font-weight` constant across states on `.btn-lock` (changing weight on `[aria-pressed="true"]` also widens the hidden sibling span and shifts the button).

### Widest-digit lock on live counters (`9:59` -> `10:00`)

`font-variant-numeric: tabular-nums` equalizes `0-9` widths, yet gaining a digit still shifts neighbors unless the maximum template is reserved in the same grid cell:

```html
<span class="num-lock">
  <span class="num-tpl" aria-hidden="true">00:00</span>
  <span id="live-clock">9:59</span>
</span>
```

```css
.num-lock {
  display: inline-grid;
  font-variant-numeric: tabular-nums;
}
.num-lock > span {
  grid-area: 1 / 1;
  justify-self: end;
}
.num-lock .num-tpl { visibility: hidden; }
```

### Closing a disclosure

Move focus back to the trigger if it was inside. Set `aria-expanded` on the trigger and
`hidden` or `inert` on the closed content. `aria-hidden` alone lets the keyboard enter.
For a collapsing grid track, put the padding for focus rings on a child inside the
clipped element. Padding on the clip itself can leave a strip visible at zero height.

```html
<div class="disclosure" data-open="false" inert>
  <div class="disclosure-inner">
    <div class="disclosure-content"><button type="button">Edit shift</button></div>
  </div>
</div>
```

```css
.disclosure {
  display: grid;
  grid-template-rows: 0fr;
}
.disclosure[data-open="true"] { grid-template-rows: 1fr; }
.disclosure-inner { min-height: 0; overflow: hidden; }
.disclosure-content { padding: 4px; }
```

Also avoid changing `font-weight` on tab hover or selection without reserving bold width, and set `scrollbar-gutter: stable` on scrollable panels whose content height toggles.

## 5. Exercise the interaction

Use native controls and the host's proven components. Check their actual behavior after
wrapping them. Give non-submit buttons an explicit type. Keep focus rings visible inside
scrollers and beside sticky controls. Make essential actions reachable without hover.
Aim for 44px touch targets without overlapping neighbors. On coarse pointers, try at least
16px for text fields, textareas and selects, even on wide tablets. Keep pinch zoom available.

| Surface | Try | Look for |
| --- | --- | --- |
| Form | Press Enter while composing a character with an input method. Submit an invalid value, then correct it. | Enter accepts the character without submitting. After the first attempt, associate the error with the field, explain the fix and clear it promptly when corrected. Keep other values. |
| Submission | Send with the keyboard. If Enter moves focus to a confirmation, activate that too. Hold the first request in a test double, then try the button. Reject, edit and retry. | Guard both paths at submission. Check requests, their arguments and actual effects. Keep the draft and a usable retry. Announce the outcome once in context. |
| Search or preview | Request A, then B. Return B first, then A. Repeat with an older failure. | The current record, focus and status still belong to B. Key drafts by record and ignore superseded results. |
| Menu in a dialog | Press Escape once, then again. Reopen during dismissal. | Close one layer per press. Return focus to the appropriate trigger. A late callback must leave the reopened panel usable, with no stray backdrop. Use a focusable popup for actions inside a hint. |
| Horizontal gesture | Grab away from center, cross an edge, scroll vertically over the control and cancel a drag. Then tap and use the keys. | Preserve the grab offset. Handle `pointercancel` separately from release. No stray click or drop. Try `touch-action: pan-y pinch-zoom` so vertical scroll and zoom still work. |
| Mobile form | Focus the last field with the software keyboard open. Scroll to the action and dismiss the keyboard. | Field, error and action stay reachable beyond sticky bars and safe area insets. Keep zoom and scroll position usable. Say which cases still need a device. |
| Shared component | Open it in its host beside other controls, with a realistic record count. Check another consumer of any changed token. | Wrappers preserve the accessible name, native behavior and focus order. Check icons, errors and disabled explanations in each supported theme. |

Keep a disabled option's explanation readable. When copying is blocked, reveal selectable
text and explain how to recover. Update one operation's feedback in place. A timer from a
previous attempt must never clear newer feedback.

## 6. Motion and interruption

Leave frequent actions instant. When a change needs orientation, anchor a short transition
to its trigger. This example assumes a positioned overlay outside normal flow. Use a
disclosure for inline content that should give its space back when closed.

```css
.panel {
  transition: transform 160ms cubic-bezier(0.22, 1, 0.36, 1), opacity 120ms ease-out;
  transform-origin: var(--trigger-position, top left);
}
.panel[data-open="false"] {
  opacity: 0;
  transform: scale(0.98);
  pointer-events: none;
}
@media (prefers-reduced-motion: reduce) {
  .panel { transition: none; }
  .panel[data-open="false"] { transform: none; }
}
```

Pair the closed state with `inert`. Set state, focus and availability independently of
`transitionend` or `animationend`. The event can disappear when a transition is cancelled
or disabled. Check a reversal at normal speed and repeat with reduced motion. The first
action should be usable even while other items appear. Verify the final value, visible
content and keyboard path in both cases. Keep direct manipulation coupled to the pointer.
