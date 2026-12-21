# Domain and Form-Factor Transfer

A general UI skill fails if every task comes out looking like the same `720px` developer card or dark SaaS dashboard. The transferable principle is structural: identify the domain's primary artifact, put it at the focal center, wire controls directly to its causal consequences in the field's own nouns and units, and let the physical context set polarity, density, and geometry.

Use these six contrasting blueprints to calibrate how unrelated domains and form factors diverge.

## 1. Spatial or physical consumer utility (map, optics, thermal, trail, venue)

- Stock AI mistake: Three stat tiles (`Distance`, `Shutter`, `Cost`) above a boxed form explaining physical consequences in prose.
- Primary artifact: The actual physical phenomenon drawn directly on open ground: a street-and-water map, a `<canvas>` photo crop running real motion-blur and sensor-grain pixel math, or a clean proportional bar/curve chart with zero decorative gridlines or legend chrome.
- Direct-manipulation loop: Changing the setting visibly transforms the physical rendering and updates a commanding `22-36px` live value (`1/1000 s  ISO 12800`, `43.6 kr`, `2 000 kr`) directly beside or above it, with zero narrating subtitle sentence, zero legend box, and zero redundant field labels over self-describing units.
- Form factor & aesthetic: Monochrome neutral chrome on open ground so 100% of visual richness lives in the artifact (or one color-coupled control-to-mark pair and binary good/risk ink), `44px` full-sized preset and slider bands separated by breathing room rather than a cramped `30px` footer toolbar, and zero unsolicited assumption footers unless the user asked for methodology notes.

## 2. Code, query, or protocol workbench (SQL, API contract, compiler, config)

- Stock AI mistake: Pros-and-cons bullet cards or an abstract architecture diagram of boxes labeled `"Backend"` and `"Database"` with no real code or output.
- Primary artifact: Asymmetric two-pane figure (`~1.2fr 1fr`, stacking cleanly to `1fr` on mobile) pairing the exact source artifact (Python transaction block, SQL `WHERE` clause, `GET /runs?after=42` + JSON response) right beside the observed runtime outcome (SQLite row states, client history list, query plan latencies).
- Direct-manipulation loop: Switching the implementation strategy or toggling a race/fault assumption (`Watch syncs between requests`) recomputes the output from a real in-memory model and highlights only the lines and rows whose behavior changed (`inset 2px 0` accent bar + soft tint).
- Form factor & aesthetic: System sans chrome paired with crisp monospace (`12.5-13px`, line numbers or HTTP status header), neutral surface (`2.8%` foreground tint on source pane, flat ground on output pane), syntax colors reserved strictly for tokens and semantic row verdicts (`Saved`, `Rolled back`, `Repeated`).

## 3. Mobile-first field or clinical handoff (glare, one-handed, time-pressured)

- Stock AI mistake: Shrinking a multi-column desktop dashboard onto a `390px` screen with tiny `12px` filter chips, hover tooltips, decorative sparklines, and truncated clinical notes (`"Patient reported dizziness after..."`).
- Primary artifact: A single-column priority stream ordered by urgency or sequence (triage acuity, room route, inspection stop), where every item displays its complete actionable note, exact unit-bearing vital or reading (`BP 88/54 mmHg`, `14 min overdue`), and what changes when handed off.
- Direct-manipulation loop: Tapping a filter (`Needs sign-off (3)`) or recording a reading updates the live handoff count and moves resolved items into a compact, undoable `"Signed off"` group below without losing any typed note on another row.
- Form factor & aesthetic: High-contrast daylight palette (`>=7:1` primary values), zero hover-only controls, `48px` thumb-reachable action rows, `16px` note inputs so mobile browsers never zoom on focus, sticky bottom summary bar respecting `env(safe-area-inset-bottom)`. When the same screen also serves a `1280px` desktop station, expand each stream item horizontally into aligned zones (`identity & urgency | tabular readings | action & note`) in the same DOM order rather than centering a narrow phone column in empty whitespace or splitting into a bento grid.

## 4. High-density operational ledger or triage desk (finance, logistics, incidents)

- Stock AI mistake: Wrapping every row in a puffy `16px`-padded card with shadows, avatars, and three status pills, fitting only four items per screen above the fold, topped by four vanity KPI cards.
- Primary artifact: Dense, flat tabular rows (`34-42px` row height) opening straight inside the active exception queue, with right-aligned `tabular-nums` amounts, explicit units/currencies, onset timestamps, and both sides of any reallocation visible (`From bay 4 -> Bay 7; displaces #108 by +12 min`).
- Direct-manipulation loop: Instant `0ms` keyboard traversal (`Up`/`Down` or `J`/`K`), inline parameter adjustment without modal detours, live subtotal/delta recalculation from raw integer units, and immediate `Undo` that preserves audit history.
- Form factor & aesthetic: Restrained `14-15px` UI scale sitting directly on open ground with `1px` top row hairlines (no outer widget card or status pill lozenges), a single bounded trace or detail panel only where grouped event logs need containment, and plain semantic text (`20 shipped`, `5 of 20 stale`, `Overwrites`) for health and risk.

## 5. Time-based media, audio, or creative instrument (waveform, cut list, lighting cue)

- Stock AI mistake: A white SaaS settings form with sliders labeled `"Trim Start (sec)"` and `"Fade Duration"` detached from any visual or temporal representation of the clip.
- Primary artifact: A dark, low-glare stage dominated by the waveform, frame strip, or cue timeline itself, with calibrated timecode ticks (`00:14.2`, widest-digit locked) and direct trim/cue markers sitting on the signal.
- Direct-manipulation loop: Dragging a threshold line or trim handle directly on the waveform (`ArrowLeft`/`ArrowRight`/`ArrowUp`/`ArrowDown` keyboard parity) updates the active signal overlay, kept/cut runtime (`12.6 s`), and audible preview in real time (`1:1` pointer tracking with zero transition lag during drag), using one accent color on the active line and slider thumb so zero legend or prose hint is needed.
- Form factor & aesthetic: Purposeful dark ground (`oklch(0.15 0.005 260)`) so the signal and active region carry all luminance contrast, `1px` white-alpha (`0.09`) surface hairlines, zero marketing prose, compact transport and parameter strip docked directly beneath the timeline.

## 6. Product pitch or editorial landing surface (`Persuade` / `Read`)

- Stock AI mistake: Centered `✨ Introducing Acme AI` pill, `" Supercharge your workflow. Fast. Seamless."`, purple gradient button beside `"Learn more"`, three icon-title-blurb cards, and `"Trusted by 10,000+ teams"`.
- Primary artifact: One clear sentence naming what the product actually does and for whom, immediately backed in the first viewport by a real, interactive or data-faithful working specimen of the product (under ~35 words of pitch framing a live working view).
- Direct-manipulation loop: Visitors can poke a real sample right on the opening screen (toggle a real query, scrub a real transformation, inspect real output) before signing up or installing.
- Form factor & aesthetic: One committed typographic and surface point of view (for instance, crisp native or geometric sans with tight `-0.03em` display headline and generous vertical air, or an editorial reading column with computed inline figures), one accent hue locked to the primary action and active product signal, zero fabricated social proof, and asymmetric section rhythm where each scroll beat proves one concrete capability.
