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
| Visual narration and prose clutter | Explaining in a subtitle what the graphic already shows (`"Sharper ball seams with heavy shadow grain."`, `"The +6 kW coil kicks in during peak."`), adding legends, or printing `"Drag the slider to..."` hint footers and unsolicited `"Simulation assumptions"` essays. | Run the silent-stage test: delete every sentence, legend, and field label that the visual, color coupling, or self-describing unit (`1/1000 s`, `-35 dBFS`, `17.5 °C`) already makes obvious. If removing a sentence makes the graphic unclear, sharpen the graphic rather than writing prose. |
| Generic dashboard shells and pre-content symmetry | Opening a tool with three giant KPI tiles above the real task, wrapping cards inside cards inside trays, or forcing unequal items into a three-column bento grid. | Open directly on the work. Let content cardinality set proportions: open ground with vertical rhythm, a focal canvas or chart above plain controls, an asymmetric split (`1.2fr 1fr`), or flat hairline rows. |
| Miniature widget-box framing | Wrapping a focused view inside a rounded outer card with a shaded top toolbar (`border-bottom`), a boxed chart, and a shaded bottom toolbar (`border-top`) crammed with `28px` controls. | Unbox the interface onto the open ground. Separate tiers with vertical space (`16-24px`) and an occasional `1px` horizontal rule; give a bounded surface only to an artifact that needs one (a photo, canvas, map, or trace pane). |
| Status pill confetti | Wrapping readouts (`3 breaths kept`, `+6 kW coil`, `14 min overdue`, `20 shipped`) in tinted rounded background lozenges that visually compete with real buttons. | Reserve rounded bordered or filled shapes strictly for clickable controls. Express status as crisp semantic text (`20 shipped`, `5 of 20 stale`, `Overwrites`) paired with position or a quiet glyph. |
| Kitchen-sink companion panes | Bolting a summary header, an interactive canvas, a ten-row detail table, and a multi-format export viewer onto the same screen to prove thoroughness. | Commit to one focal stage (or one tight cause-and-effect pair) populated with `3-5` concrete items. Tuck full tables, raw exports, and model assumptions inside a native `<details>` disclosure or secondary toggle. |
| Technique pileup | Stacking a recessed outer tray, bevelled gradient CTA, floating glass switcher, hold-to-confirm wipe, and shortcut badges onto one small task. | Pick one deliberate structural move that clarifies the domain. Keep surrounding controls plain, full-sized, and quiet. |

## 3. Execute the craft floor

Apply these fundamentals directly during implementation. Read [craft.md](references/craft.md) whenever you need exact CSS recipes for OKLCH dark-mode ramps, zero-layout-shift width locking, concentric geometry, responsive disclosure, or gesture timing.

### Language, zero-text-noise discipline, and microcopy

Treat every word on a visual interface as a tax on attention. The best interactive visuals carry almost no prose: they let direct visual encoding, physical texture, spatial position, and 1:1 color coupling between control and graphic do the explaining.

- **Never narrate what the eye can already see:** Cut subtitle paragraphs under headlines that restate the visual (`"Sharper ball seams with heavy shadow grain"`, `"Removes 1.4 s of dead air while holding pinned silence"`). Pair the bold live number or state (`43.6 kr`, `1/1000 s`, `12.6 s`) directly with the artifact; add a short sentence only when a critical consequence cannot be shown visually.
- **Let self-describing units replace field labels:** Values such as `1/1000 s`, `ISO 12800`, `-35 dBFS`, `17.5 °C`, and `07:00` already name the quantity. Omit redundant field labels (`"Shutter speed"` above `1/1000 s`, `"Temperature"` above `17.5 °C`) unless two controls share the same unit.
- **Color-couple controls instead of writing legends:** When a slider, knob, or toggle drives one element on the stage (a threshold rail, force vector, or curve), match the control's color directly to that element on the stage so the connection reads instantly with zero legend box.
- **Keep controls and copy sparse:** Label buttons in one to three concrete words (`Pre-warm`, `Copy`, `Sign off`, `Natural`) or a universal icon (`▶`, `❚❚`), never bare `Submit` or `Continue`. Attach a unit once per reading (`93%` under `SpO2`, never `SpO2 %` above `93%`), welded with a non-breaking space (`200\u00a0m`, `14\u00a0ms`). Delete `"Drag X or click Y to..."` instructional hints and unsolicited `"Simulation assumptions"` footers unless the user asked for methodology notes. Default to sentence case unless the host repo uses Title Case, and cut self-referential UI praise (`honest`, `calm`, `quiet`, `thoughtful`, `modern`), negative-parallelism slogans (`Not X. Just Y.`), ` · ` badge chains, and emoji icons (`✨`, `🚀`, `⚡`).

### Spatial grouping, containment, and surfaces

Start open on the ground, without an outer widget box or shaded top/bottom toolbars. Group related elements through vertical rhythm (`16-24px` between tiers, `4-10px` inside a tier) and single-sided `1px` horizontal rules before introducing any card border. Cap nested bordered or shadowed containers at two levels (`outer frame > inner surface`); most focused tools need only one bounded surface (the visual artifact or trace panel itself) and zero outer cards. Give each control tier its own uncluttered horizontal band (artifact, live verdict, primary preset or mode band, fine-tuning inputs, quiet footer action) instead of packing sliders, toggles, and buttons onto one cramped `30px` strip. Keep interactive controls generous (`40-44px` height, `14-16px` type) on desktop as well as touch unless building a genuinely dense multi-row ledger.

When the primary artifact is physical or perceptual (a photograph, map, print layout, audio signal, or thermal curve), render the actual physical phenomenon with real lighting, texture, optical depth, or pixel-level math rather than a schematic diagram about it. Deleting text only looks refined when the visual itself has physical presence and crisp direct manipulation (dragging a handle on the curve, scrubbing a timeline, hovering a bar to read its value in place). On charts and proportional bars, delete unnecessary scaffolding (card frames, gridlines, Y-axis tick stacks, legends) whenever the live headline and direct visual proportions already carry the exact numbers.

Keep passive data flat ("paper") and reserve tactile contrast or borders strictly for clickable controls ("instruments"). Give each boundary one depth cue:

- In light mode, prefer crisp translucent `1px` (`0.5px` on `2dppx`) shadow rings (`0 0 0 1px rgb(0 0 0 / 0.07)`) plus gentle vertical shadow on floating surfaces, keeping real CSS borders for structural dividers and form inputs.
- In dark mode, drop shadows disappear against dark grounds; collapse them to a `1px` white-alpha hairline (`rgb(255 255 255 / 0.09)`) over flat neutral tonal steps where higher surfaces sit slightly lighter. Never use neon borders or zero-offset colored glows on dark cards.
- When nesting rounded boxes within `24px` of padding, step the inner radius down concentrically (`r_inner = max(0, r_outer - padding)`).
- Keep the outer document frame clean when building a component, focused tool, or embeddable view: avoid wrapping the whole page in an outer card, app-header banner, or `100vh` / `100dvh` body lock, and let content set height naturally.
- Always provide fallback values on CSS custom properties (`var(--foreground, CanvasText)`, `var(--background, Canvas)`, `color-scheme: light dark`, plus `[hidden] { display: none !important; }`) so standalone pages and embedded components never render white-on-white text, vanishing borders, or leaked `[hidden]` elements when host tokens are absent. Media, studio, or CAD instruments that commit intentionally to a dark surface in all schemes should declare `color-scheme: dark` and explicit dark ground and ink tokens on `:root`.

### Typography and numeric alignment

Use the host project's fonts, or a clean native system stack (`-apple-system, BlinkMacSystemFont, system-ui, sans-serif` paired with `ui-monospace, SFMono-Regular, Menlo, monospace` strictly for code, queries, paths, or machine IDs). Two font families is the ceiling for product UI; zero webfonts is often fastest and cleanest.

Establish unmistakable hierarchy at a squint: promote the primary answer or live verdict into a commanding `22-36px` bold headline (`-0.02em` to `-0.03em` tracking, updating in place as controls move) rather than shrinking every label into a `13px` toolbar strip. Keep working body copy at a comfortable `14-16px` (`15px` default for focused tools) with `1.45-1.6` unitless line-height, and step secondary metadata down through muted ink (`70-75%` foreground mix, still clearing `4.5:1` contrast) rather than shrinking below `12-13px`. Leave body tracking at `0`, set `text-wrap: balance` on headings and `text-wrap: pretty` on short paragraphs (never `balance` on paragraphs), and enable `font-variant-numeric: tabular-nums` on every compared, aligned, or live-updating number.

### Perceptual color

Keep `90-95%` of an operational interface within monochrome ink and paper (one neutral ramp, warm or cool, never mixed). Spend color strictly in two places: inside the visual artifact itself (a photograph, map, or syntax block) or on a binary semantic divergence (`ok` vs `risk/loss`, expressed as plain colored text rather than tinted pill backgrounds). Never color-code four separate UI chrome categories on the same screen. Author new palettes in OKLCH (`light-dark(oklch(...), oklch(...))` when supporting forced light and dark themes cleanly) so contrast comes from lightness (`L`) differences rather than oversaturation, re-picking dark-mode accent lightness per role instead of blindly inverting light steps. When mixing low-chroma neutrals in CSS, interpolate in `oklab` or `srgb` rather than `oklch` so powerless neutral hues never arc through pink. Never rely on color alone to distinguish state; pair hue with label, shape, icon, or position.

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

1. Render the actual interface in a browser at desktop width (`1280-1440px`), embed/tablet width (`728px` when relevant), phone width (`390px` or `360px`), and dark mode where supported. For standalone HTML files or running local servers, run:

   ```bash
   python3 -I scripts/check_ui.py <html-file-or-url> --shots <scratch-dir>/shots
   python3 -I scripts/check_ui.py <html-file-or-url> --widths 1280x840,728x800,390x844,320x720
   ```

   Note that plain headless Chrome `--window-size=390,844` clamps viewport width near `500px` and misses phone breakpoints; `check_ui.py` sets real mobile and coarse-pointer emulation over DevTools Protocol (or use a `390px` iframe / mobile preview tool).
2. Inspect the captured PNGs with your own eyes and run a **silent-stage subtraction pass** twice. First, cover or delete every non-essential word (subtitles, legends, redundant field labels over unit-bearing values, hint lines, disclaimer footers, cross-pane echoes) and put back only the minimum tokens a cold viewer truly needs. Second, examine every remaining box, border, tinted status pill, shaded toolbar, chart gridline, icon, and button asking what task meaning breaks if it is deleted. Remove everything whose answer is "nothing", then inspect again because the first pass exposes leftover framing clutter.
3. Exercise every interactive control (toggles, edits, keyboard `Tab` / `Escape`, narrow-screen wrapping, and edge-case inputs). Fix every mechanical error reported by `check_ui.py`, remembering that a clean script run is only the floor: the real pass condition is that a cold viewer sees the domain's primary object immediately, understands what each control changes without reading instructions, and spots nothing generic to copy-paste onto an unrelated product.
