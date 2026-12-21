---
name: ui
description: >
  Design, build, and verify new UI/UX work across web apps, operational tools, mobile views,
  components, interactive utilities, and product pages, or redesign an interface that needs a new
  direction. Puts the domain's real artifact and direct manipulation at center stage instead of
  generic dashboards, eliminates artificial truncation, redundant copy, and decorative controls,
  and verifies rendered desktop, mobile, and dark states. For budgeted refinement of an existing UI
  whose direction already works, use polish-ui; for targeted defect fixes on an existing visual, use
  fix-visual; for step-by-step click-through mechanism explainers, use walk-me-through.
argument-hint: "[what to design or build]"
---

<!-- Why this skill is shaped this way: DESIGN.md. Implementation recipes: references/craft.md. Cross-domain transfer sketches: references/examples.md. -->

# UI

Most generated interfaces fail before a single color or border radius is chosen. Asked for a route policy tool, a database import screen, a shift handoff view, or an audio trimmer, a model defaults to an administrative dashboard *about* the domain instead of a working instrument *for* it: an eyebrow badge, three summary stat boxes, equal cards with sentences chopped off in `...`, repeated headings, and filter pills or edit buttons wired to nothing.

Dressing that skeleton in fashionable tokens (OKLCH variables, concentric corners, bevelled buttons, custom cubic-beziers) only produces high-polish slop. Surface craft matters, and this skill enforces it, yet craft cannot rescue the wrong representation. Start from the real object the user came to see and act on, derive the layout from its shape, strip every element that carries no task variation, and judge the result rendered in a browser rather than in source code.

Paths below are relative to this file's folder.

## 1. Commit to the real thing before choosing layout

Before writing markup or styles, settle four questions in your working notes (never paste this planning scaffolding into the shipped DOM or comments):

1. Who opens this screen, on what screen size, pointer, and lighting, and what job are they trying to finish?
2. What is the primary domain artifact? Name the concrete object that belongs at the focal center, not a summary table about it: a drawn course over streets and water, actual SQL or code beside observed rows, an HTTP payload beside the client list it produces, a patient handoff timeline sorted by acuity, a waveform with live cut handles, a ledger of real line items.
3. What is the direct-manipulation loop? Name what the user toggles, edits, drags, filters, or compares, and how the primary artifact updates in place to make the consequence visible.
4. What are the two ruts to avoid? Name the stock first-generation template for this category (typically KPI stat tiles over a three-card grid with a glowing purple button) and its predictable second-generation opposite (either a warm cream page with an italic serif word and `01 / 02 / 03` labels, or a near-black neon terminal, or a nested card stuffed with workflow badges). State what geometry your domain artifact actually asks for instead.

Check visual authority and surface role before styling:

- Inside an existing product or repository, inspect its tokens, components, type scale, casing, and layout primitives first. Match and extend the host system unless the user asked to replace its design direction.
- On greenfield work, match the surface role to the user's posture:
  - Operational tools and workspaces (`Operate`) open straight inside the working queue or instrument with quiet chrome, fast keyboard and touch response, and zero page-load choreography.
  - Reading and analytical surfaces (`Read`) protect a comfortable `60-72ch` column, clear typographic hierarchy, and live inline figures or examples where prose alone would force mental simulation.
  - Canvas, map, timeline, and editor tools (`Experience`) give the first viewport to the artifact itself and dock compact controls at its edge.
  - Product pitches and landing pages (`Persuade`) earn attention by putting an authentic, working or data-accurate view of the product in the opening viewport, never invented testimonials, fake logo walls, or abstract gradient orbs.

See [examples.md](references/examples.md) for how unrelated domains and form factors produce completely different layouts, polarities, and densities from the same underlying discipline.

## 2. Guard against the six failure modes that survive token checklists

When a measure becomes a target, models satisfy every CSS rule while still producing conspicuously generated screens. Catch these six structural failures while designing:

| Failure mode | What it looks like | What to build instead |
| --- | --- | --- |
| Administrative proxy instead of the artifact | A four-row key-value card stating `"198 race maps clipped"` with `"Irreversible"` and `"Holding 2 steps"` badges. | Draw the actual race course with start and finish flags, and show the `200 m` ends turning into dashed stubs when trimmed. |
| Decorative controls (false signifiers) | Search boxes, filter tabs, kebab menus, `"Edit inputs"` buttons, or `"Export"` links rendered for realism with no working state change. | Every element that looks interactive must mutate real state or navigate somewhere real. If a control is out of scope, delete it. |
| Artificially truncated prose and blind suffix clipping | Clamping explanations to two lines (`"Keep personal runs intact while..."`) to keep cards even, or cutting `20261221_route_up.sql` and `20261221_route_down.sql` to identical `20261221_route_...` prefixes. | Write concise, front-loaded sentences and let primary text wrap. Never truncate numbers, dates, prices, or tradeoffs. Middle-truncate long paths or hashes so distinguishing suffixes survive, and expose full values on click or focus. |
| Redundant copy and restatement stacks | Eyebrow `"IMPORT SETTINGS"`, heading `"Configure Import Settings"`, subtitle `"Review the options below to configure how files import"`, and pill `"2 Options"`. | Say each fact once at the hierarchy level that owns it. Delete eyebrows above headings, corner `"Example"` notes, and instructions that merely narrate clicking a button. |
| Generic dashboard shells and pre-content symmetry | Opening a tool with three giant KPI tiles above the real task, wrapping cards inside cards inside trays, or forcing unequal items into a three-column bento grid. | Open directly on the work. Let content cardinality set proportions: one focal stage with a compact footer bar, an asymmetric split (`1.2fr 1fr`) pairing cause and effect, or flat hairline rows for peer records. |
| Kitchen-sink companion panes | Bolting a summary header, an interactive canvas, a ten-row detail table, and a multi-format export viewer onto the same screen to prove thoroughness. | Commit to one focal stage (or one tight cause-and-effect pair) populated with `3-5` concrete items. Defer raw exports, editable text, or completed items behind progressive disclosure. |
| Technique pileup | Stacking a recessed outer tray, bevelled gradient CTA, floating glass switcher, hold-to-confirm wipe, and shortcut badges onto one small task. | Pick one deliberate structural move that clarifies the domain. Keep surrounding controls plain, native, and quiet. |

## 3. Execute the craft floor

Apply these fundamentals directly during implementation. Read [craft.md](references/craft.md) whenever you need exact CSS recipes for OKLCH dark-mode ramps, zero-layout-shift width locking, concentric geometry, responsive disclosure, or gesture timing.

### Language and microcopy

Use the ubiquitous language of the domain: exact nouns, real units welded with non-breaking spaces (`200\u00a0m`, `14\u00a0ms`, `48\u00a0kHz`), and concrete verbs. Attach a unit once per reading (either on the value, `93%` under `SpO2`, or in a table column header, `SpO2 (%)` above `93`, never doubled on both). Default to sentence case unless an existing codebase uses Title Case. Label action buttons in two to four words naming verb and object (`Copy reply`, `Retry 3 failed files`, `Assign night nurse`), never bare `Submit` or `Continue`. Cut self-referential praise in UI copy (`honest`, `calm`, `quiet`, `thoughtful`, `modern` used to boast about the product rather than describe a physical signal like a quiet breath), negative-parallelism slogans (`Not X. Just Y.`), ` · ` badge chains, and emoji standing in for UI icons (`✨`, `🚀`, `⚡`).

### Spatial grouping, containment, and surfaces

Group related elements through spatial proximity first: tight gaps inside a functional unit, wide breathing room between distinct sections. Cap nested bordered or shadowed containers at two levels (`outer frame > inner surface`); three levels is visual scaffolding to flatten. Keep passive data flat ("paper") and reserve subtle tactile contrast or elevation for interactive controls ("instruments").

Give each boundary one depth cue:

- In light mode, prefer crisp translucent `1px` (`0.5px` on `2dppx`) shadow rings (`0 0 0 1px rgb(0 0 0 / 0.07)`) plus gentle vertical shadow on floating surfaces, keeping real CSS borders for structural dividers and form inputs.
- In dark mode, drop shadows disappear against dark grounds; collapse them to a `1px` white-alpha hairline (`rgb(255 255 255 / 0.09)`) over flat neutral tonal steps where higher surfaces sit slightly lighter. Never use neon borders or zero-offset colored glows on dark cards.
- When nesting rounded boxes within `24px` of padding, step the inner radius down concentrically (`r_inner = max(0, r_outer - padding)`).
- Keep the outer document frame clean when building a component, focused tool, or embeddable view: avoid wrapping the whole page in an outer card, app-header banner, or `100vh` / `100dvh` body lock, and let content set height naturally.
- Always provide fallback values on CSS custom properties (`var(--foreground, CanvasText)`, `var(--background, Canvas)`, `color-scheme: light dark`, plus `[hidden] { display: none !important; }`) so standalone pages and embedded components never render white-on-white text, vanishing borders, or leaked `[hidden]` elements when host tokens are absent. Media, studio, or CAD instruments that commit intentionally to a dark surface in all schemes should declare `color-scheme: dark` and explicit dark ground and ink tokens on `:root`.

### Typography and numeric alignment

Use the host project's fonts, or a clean native system stack (`-apple-system, BlinkMacSystemFont, system-ui, sans-serif` paired with `ui-monospace, SFMono-Regular, Menlo, monospace` strictly for code, queries, paths, or machine IDs). Two font families is the ceiling for product UI; zero webfonts is often fastest and cleanest.

Establish unmistakable hierarchy at a squint: focal titles step clearly above working body copy (`14-16px` with `1.45-1.6` unitless line-height), while secondary metadata steps down through muted ink (`70-80%` foreground mix, still clearing `4.5:1` contrast) rather than shrinking below `11-12px`. Tighten heading tracking modestly as size grows (`-0.01em` at `20px` to `-0.03em` at `48px+`, never tighter than `-0.04em`), leave body tracking at `0`, set `text-wrap: balance` on headings and `text-wrap: pretty` on short paragraphs (never `balance` on paragraphs), and enable `font-variant-numeric: tabular-nums` on every compared, aligned, or live-updating number.

### Perceptual color

Keep `90-95%` of an operational interface within one coherent neutral family (warm or cool, never mixed), unless the artifact itself is a map, chart, photo, or syntax block. Lock one primary accent hue for focal emphasis or active state, distinct from semantic status colors (`success`, `warning`, `danger`). Author new palettes in OKLCH so contrast comes from lightness (`L`) differences rather than oversaturation, re-picking dark-mode accent lightness per role instead of blindly inverting light steps. When mixing low-chroma neutrals in CSS, interpolate in `oklab` or `srgb` rather than `oklch` so powerless neutral hues never arc through pink. Never rely on color alone to distinguish state; pair hue with label, shape, icon, or position.

### Explicit states, layout stability, and input parity

Design the full state graph the user can reach: initial populated view, direct-manipulation updates, empty or zero state (distinguishing `0` items from `unknown / not run`), loading (delay indicators `150-300ms` so fast operations never flash, and keep prior data visible during refresh), and inline recovery on errors. Isolate user input per scope so switching tabs, rows, or options never silently wipes an edited draft or note.

Prevent layout shift on interaction: never change `font-weight` on hover or active tabs without reserving width, lock dynamic button labels (`Copy` / `Copied`, `Save` / `Saving...`) in a single `inline-grid` cell (`grid-area: 1 / 1` with inactive text `visibility: hidden`), and reserve widest digit templates (`00:00`) on live timers. Ensure keyboard `:focus-visible` outlines on every control, mark collapsed drawers or hidden panels `inert`, gate hover effects behind `@media (hover: hover) and (pointer: fine)`, provide `>=44px` tap targets and `>=16px` text inputs on `(pointer: coarse)` (preventing mobile browser auto-zoom), and verify `0px` horizontal overflow down to `320-390px`.

### Motion restraint

Gate animation by daily frequency before choosing curves:

- High-frequency and keyboard-driven actions (`100+/day`: arrow-key list traversal, tab switches, command palettes) run in `0ms`.
- Routine control feedback runs in `100-160ms` on color, opacity, or subtle `:active` press (`scale(0.98)`).
- Occasional spatial transitions (disclosures, popovers, sheets, explanatory flows) stay under `150-280ms` using a brisk custom `ease-out` (`cubic-bezier(0.22, 1, 0.36, 1)`), with exits faster than entrances.
- Never use `ease-in` on entrances, never scale from `0` (start near `0.96` with `opacity: 0`), never write `transition: all`, and animate `transform` and `opacity` (or SVG path stroke/opacity for explanatory diagrams) rather than layout geometry. Under `prefers-reduced-motion: reduce`, remove spatial travel and scaling while keeping clear instant state confirmation.

## 4. Subtract twice, then verify rendered pixels

Never declare UI work done from source code alone.

1. Render the actual interface in a browser at desktop width (`1280-1440px`), phone width (`390px`), and dark mode where supported. For standalone HTML files or running local servers, run:

   ```bash
   python3 -I scripts/check_ui.py <html-file-or-url> --shots <scratch-dir>/shots
   ```

   Note that plain headless Chrome `--window-size=390,844` clamps viewport width near `500px` and misses phone breakpoints; `check_ui.py` sets real `390x844` mobile and coarse-pointer emulation over DevTools Protocol (or use a `390px` iframe / mobile preview tool).
2. Inspect the captured PNGs with your own eyes and run a two-pass subtraction walk. For every box, border, pill, icon, subheading, and button on screen, ask what task meaning breaks if it is deleted. Check for cross-pane echo as well as adjacent headings: when a schematic, a control row, and an output pane sit on the same screen, give each region one distinct job rather than repeating `"Cooling restored"` in three places. Remove everything whose answer is "nothing", then inspect again because the first pass exposes leftover framing clutter.
3. Exercise every interactive control (toggles, edits, keyboard `Tab` / `Escape`, narrow-screen wrapping, and edge-case inputs). Fix every mechanical error reported by `check_ui.py`, remembering that a clean script run is only the floor: the real pass condition is that a cold viewer sees the domain's primary object immediately, understands what each control changes without reading instructions, and spots nothing generic to copy-paste onto an unrelated product.
