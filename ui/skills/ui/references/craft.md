# UI Craft Recipes

Load these patterns when implementing surfaces, typography, color ramps, layout stability, responsive controls, and motion so subtle browser and ergonomic bugs do not slip in.

## 1. Standalone-safe tokens, OKLCH palettes, and dark-mode surfaces

When building inside an existing app, consume its semantic tokens directly. When building a standalone page, prototype, or embeddable component where host variables might not exist, always pair custom properties with CSS system-color or explicit fallbacks and declare `color-scheme`:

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

Note how `light-dark(oklch(...), oklch(...))` tracks both OS `prefers-color-scheme` and an explicit host `color-scheme: light` or `color-scheme: dark` override without duplicated media-query blocks. - Keep status readouts in plain colored text (`color: var(--ok)` or `color: var(--bad)`) rather than tinted rounded badge pills; avoid naming a text color variable `--muted` because common host themes define `--muted` as a background surface token (use `--soft` or `--muted-foreground`).
- **1:1 color-coupled controls (zero legends):** When a slider, knob, or switch controls one mark on a canvas or SVG (for example, a threshold rail, active focus curve, or target line), apply the exact same accent color to both the mark and the control (`accent-color` / thumb fill) so users perceive the mapping without reading a legend or caption.
- **Direct on-stage manipulation and in-place readouts:** Prefer dragging a handle directly on the curve, timeline, or canvas (with a matching accessible `<input type="range">` or keyboard arrows for parity) and pinning a single crisp numeric value directly beside the active point rather than building a multi-row readouts panel underneath.

Key color rules:

- Always mix neutral grays or foreground alphas in `oklab` or `srgb`, never `color-mix(in oklch, ...)`. In CSS Color 4, `oklch` is polar; low-chroma neutrals with missing or near-zero hue angles can interpolate across the red/pink arc in Chromium.
- Author explicit brand and semantic ramps in OKLCH (`oklch(L C H)`) with constant hue per ramp (`<=10deg` drift), tapering chroma down near white and black so colors stay inside sRGB without unexpected clipping.
- Contrast comes from lightness (`L`), not chroma (`C`). If a label fails `4.5:1` WCAG (`|Lc| >= 75` APCA for body text, `|Lc| >= 60` for short UI labels, `>= 3:1` for large headings and essential UI marks), widen the `L` gap against the actual rendered opaque background rather than pumping saturation.
- Do not mirror light-mode color steps into dark mode (`600 -> 300` washes out; `50 -> 950` turns muddy). On dark surfaces (`L <= 0.22`), neutral primary ink wants `L >= 0.88`, secondary text still needs `>= 4.5:1` (dim charts or fills, never text legibility), colored accent labels sit around `L 0.68-0.75` (`~6:1` contrast), and tinted status fills sit as solid low-lightness steps (`~0.06-0.08 L` above the card surface) rather than muddy transparent washes.
- For photos, maps, or raster thumbnails that can bleed into the page ground, add an inset pure black/white outline (`outline: 1px solid rgb(0 0 0 / 0.08); outline-offset: -1px;`, switching to `rgb(255 255 255 / 0.1)` in dark mode), never a tinted gray border.

## 2. Concentric radii and optical alignment

Nested rounded rectangles with identical radii pinch visibly at the corners. Whenever padding between outer and inner rounded boxes is `24px` or less, derive the inner radius from the outer radius:

```text
innerRadius = max(0, outerRadius - padding)
```

For example, a `12px` container with `3px` padding takes `9px` inner pills (`10px` with `3px` padding -> `7px`). Past `24px` of spacing, the two layers read as independent surfaces and can use normal scale tokens.

Optical adjustments that beat geometric centering:

- On a button with a trailing chevron or external-link icon, reduce inline-end padding by `2px` (`padding-inline: 14px 12px`) so the icon's open whitespace does not make the label look pushed left.
- On a triangular play glyph inside a circle, nudge the path `1-2px` toward its point while keeping the button's hit area centered.
- Size inline SVG icons to match adjacent text weight: `1.5px` stroke alongside `400` regular copy, `1.75-2px` alongside `500-600` medium/semibold labels, using `stroke="currentColor"` from a single consistent icon set.

## 3. Typography and truncation rules

- Enable `-webkit-font-smoothing: antialiased` and `font-synthesis: none` once at the root so missing weights never smear into fake browser bold or oblique.
- Couple line-height and letter-spacing to size, and promote the live answer to a real headline instead of a `13px` toolbar badge:
  - Live verdict / primary answer (`22-36px`, e.g. `clamp(22px, 4.5vw, 34px)`): `line-height: 1.12-1.2`, `letter-spacing: -0.02em` to `-0.03em`, `text-wrap: balance`, `tabular-nums`.
  - Body (`15px` default on focused tools, `14-16px` range): unitless `line-height: 1.48-1.6`, `letter-spacing: 0` (or `-0.005em`), `max-width: 65-72ch`, `text-wrap: pretty`.
  - Section and card titles (`17-22px`): `line-height: 1.22-1.32`, `letter-spacing: -0.015em` to `-0.025em`, `text-wrap: balance`.
  - Large display headings (`32-56px`): `line-height: 1.05-1.15`, `letter-spacing: -0.02em` to `-0.035em` (never past `-0.04em`), `text-wrap: balance`.
  - Small uppercase labels (use sparingly, only for genuine taxonomy such as HTTP verbs or units): `11-12px`, `letter-spacing: +0.05em`.
- Space by relationship rather than uniform gaps: a heading sits closer to the content it governs than to the section that preceded it.
- Put `min-width: 0` on flex and grid children so long URLs, code tokens, or user strings wrap cleanly via `overflow-wrap: anywhere` instead of blowing out mobile width.
- Truncation policy by data role:
  - Primary questions, explanations, tradeoffs, and titles wrap naturally. Never clamp them with `...`.
  - Numbers, prices, counts, timestamps, and status verdicts are never truncated.
  - File paths, commit hashes, UUIDs, and shared-prefix identifiers that must fit a narrow column use middle truncation (`migrations/...route_down.sql`) so the distinguishing suffix stays visible, with the full string selectable or revealed on click/focus.

## 4. Zero-layout-shift (CLS) interactive patterns

Interactive controls must never jump under the user's pointer or shift neighboring buttons horizontally.

### Width-locked multi-state button (`Copy reply` -> `Copied`)

Stack every state label inside a single `inline-grid` cell so the widest label reserves the exact width in all states:

```html
<button type="button" class="btn-lock" data-copied="false">
  <span class="label-default">Copy reply</span>
  <span class="label-done" aria-hidden="true">Copied</span>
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

### Zero-clip progressive disclosure (`inert` when closed)

When expanding an inline editor or detail drawer via `grid-template-rows`, always set `inert` (or `hidden`) while closed so `Tab` never disappears into invisible controls, and either keep `outline-offset: -2px` on fields flush with the viewport edge or add `4px` negative-margin padding bleed inside a padded container so focus rings are not clipped by `overflow: hidden` without widening mobile viewports:

```css
.disclosure {
  display: grid;
  grid-template-rows: 0fr;
  transition: grid-template-rows 220ms cubic-bezier(0.22, 1, 0.36, 1);
}
.disclosure[data-open="true"] { grid-template-rows: 1fr; }
.disclosure-inner {
  min-height: 0;
  overflow: hidden;
  margin: 0 -4px -4px;
  padding: 0 4px 4px;
}
```

Also avoid changing `font-weight` on tab hover or selection without reserving bold width, and set `scrollbar-gutter: stable` on scrollable panels whose content height toggles.

## 5. Touch, keyboard, and form resilience

- Gate hover styling so touch taps never leave sticky hover states:
  `@media (hover: hover) and (pointer: fine) { .row:hover { ... } }`
- Never hide essential row actions behind hover alone; reveal them on `:focus-within` for keyboard users and keep them reachable on touch screens.
- Enforce `min-height: 44px` and `touch-action: manipulation` on interactive targets under `@media (pointer: coarse)`, expanding small visual icon buttons with an invisible `::after { content: ""; position: absolute; inset: -10px; }` hit box (checking neighbors do not overlap).
- Set `font-size: 16px` on `<input>`, `<textarea>`, and `<select>` under `@media (pointer: coarse)` (never gate only on narrow screen width, because tablets have wide viewports and still auto-zoom sub-`16px` inputs on focus).
- Never disable browser pinch-zoom (`maximum-scale=1` or `user-scalable=no`).
- Always give `<button>` an explicit `type="button"` unless it submits a `<form>`.
- Preserve visible `:focus-visible` rings (`2px solid`, `outline-offset: 2px`) on every interactive element, including custom radio/switch labels (`label:has(:focus-visible)`).
- On clipboard actions, fall back cleanly when `navigator.clipboard` is blocked (reveal and select the text inline with a polite `role="status"` message) and guard rapid repeat clicks with a version counter so stale timers never clobber newer edits.
- Isolate drafts from navigation: store user edits in a map keyed by item or option ID (`drafts[itemId] = field.value`) and update targeted DOM slots rather than re-rendering an entire list's `innerHTML`, so switching rows, tabs, or filters never destroys an open note.
- When explaining a disabled option inline (`A-09 (20ft max)`), signal unavailability with a dashed border, subtle hatch, or struck identifier while keeping the explanation text near readable muted contrast (`>=3.5:1`) instead of washing the whole button out with `opacity: 0.35`.

## 6. Motion curves and reduced-motion fidelity

Use CSS transitions (which retarget smoothly if interrupted mid-flight) rather than `@keyframes` on user-reversible controls:

```css
:root {
  --ease-out: cubic-bezier(0.22, 1, 0.36, 1);
  --ease-in-out: cubic-bezier(0.645, 0.045, 0.355, 1);
}
```

- Keyboard list navigation, tab switches, and `Cmd/Ctrl+K` palettes: `0ms`.
- Button press feedback: `transform 120ms var(--ease-out)` to `scale(0.98)` on `:active`.
- Popovers and menus: `160-200ms var(--ease-out)` from `opacity: 0; transform: scale(0.96)` anchored to `transform-origin` of the trigger, closing ~20% faster with `pointer-events: none` applied immediately on close.
- SVG path and diagram animations: drive `stroke-dashoffset` (`pathLength="1"`) or `transform` via `requestAnimationFrame` or scoped transitions, and always provide a clear static resting state when `matchMedia('(prefers-reduced-motion: reduce)').matches` is true (hiding any `"Replay"` button that no longer applies).
- Under `@media (prefers-reduced-motion: reduce)`, disable spatial motion and scaling transitions while preserving instant opacity/color state indicators so active and completed states remain obvious.
