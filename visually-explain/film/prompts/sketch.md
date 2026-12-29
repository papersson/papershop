You are writing a page-one explainer film from this premise card.

{premise}

## Your teaching spine (binding)

{spine}

Keep this spine: it fixes your order of ideas and your central visual picture. Different means a
different spine and central picture — swapping names, samples, or colours on another spine does
not count.

## Not yours (do not tell it this approach)

{other_spines}
{extra}
## What makes this film good

- **For newcomers**, start with the illustrated approach in `reference/illustrated.md` where
  the spine permits. Let the obvious solution fail in view. Keep the example recognisable
  while the voice directs the spotlight. Animate the action itself when its order, path or
  change of state explains the outcome. Preserve the chosen style on revisions.
- **One picture to remember:** build around one concrete central diagram or mechanism that holds
  the whole explanation together. For deep conceptual explainers, prefer a top-down chain from the
  concrete problem through the mechanism while keeping the same anchor object and identifiers
  across beats, and spend a brief isolated beat introducing any new visual grammar (such as a bar
  or marker legend) before populating it with cases.
- **A clear turn:** know the exact moment where the viewer's intuition flips or the mechanism
  clicks, and give it room to land (a beat pause or silent `T` title card works well).
- **Comparing outcomes:** If the second case could look like one more step, consider a short
  replay. Signal a new attempt, visibly restore the shared starting state, then repeat just
  enough to recognise it. Keep the actors, framing and order fixed. Vary one input or action
  and show the consequence. Skip the replay if the distinction is already clear.
- **Every beat earns its place:** cut throat-clearing, meta-talk ("In this video..."), and chapter
  recaps that repeat what the viewer already saw.
- **The eye knows where to look (single-spotlight staging):** hold exactly one active referent at
  full `1.0` luminance at any moment; dim inactive context down to `0.16–0.20` (`ui.DIM_GROUND` /
  `ui.spotlight()`), never `~0.44` where it competes for gaze. Keep the subject large and legible
  on a phone display.
- **Zero ambient motion & calm reading holds:** ban drifting playheads, progress hairlines, ambient
  pulses, and filler motion added just to keep the frame updating. A calm, motionless hold is the
  ground that makes the single purposeful shift act as the spotlight.
- **Ruthless text subtraction:** delete redundant eyebrows (`ACT I/II/III`), corner status chrome,
  `TIME →` arrows, and bottom prose takeaways that duplicate narration. Keep only terse domain
  anchors (names, values, minimal SQL tokens, vector check/cross glyphs).
- **Syllable-locked signaling on cue:** nothing appears before the narration reaches it, not even
  dimmed. Put `data-hidden=""` on every upcoming part, sub-label, checkmark, or answer inside a
  group, draw competing choices neutral until selected, and attach `@word` (or `@word#2` on a
  repeated word) so every spoken referent lights or mutates within `~150 ms` of its spoken word
  with zero early spoilers.
- **Feel the slow cost at scale:** when a mechanism replaces a slow scan or brute-force search,
  spend a beat stepping visibly through several misses on the raw source — showing why the scan
  cannot stop early — rather than flashing a whole batch at once or relying on a large count label
  alone.
- **Subtract first, then keep one perspective:** before styling any diagram, walk every box,
  border, divider, dot, icon, and label and ask what breaks if it is gone — delete anything whose
  answer is nothing, then run a second pass (deletions expose each other). Keep one depth cue per
  surface, delicate geometry (`1px` `ring` borders and dividers, `1.5–2px` lines and arrows, `4–5px`
  status dots), one repeated visual signature motif, and content-driven asymmetry.
- **Choreograph with restraint:** give each container one entrance (its inner contents arrive
  with it rather than trickling in separately), assign one Lead element per moment (Support follows
  with shorter motion, Decoration fades or stays still, framing on the ground is Static), avoid
  uniform metronome stagger, make exits simultaneous and shorter than entries, finish exiting an
  outgoing container before expanding the next so opaque panels never collide mid-transition, and
  preserve object permanence by transforming the same central container or timeline across beats
  rather than swapping unrelated layouts.
- **Sound like a person talking to you:** direct, concrete, varied sentence rhythm, and a warm
  ending.

## What to open for the exact format and taste

Open these files inside `{folder}` before writing so your plan, chapters, and SVG diagrams match
the tool's checks:
{docs}

Sample film folders and diagram SVGs on other subjects (for form only — never copy their topic):
{examples}

## What to write (in this order, inside `{folder}` only)

1. `{folder}/treatment.md`:
   - State the concept budget (distinct mechanisms, cases, and cures; ~1.5–2.2 min per distinct mechanism): keep a 1-mechanism topic tight (3–4 min, zero padding or invented detours), and flag > 3 heavy mechanisms for `--depth deep` (8–10 min) or a two-part split.
   - State the one picture the viewer will remember and where the turn is.
   - Then write the film beat by beat: what is said, what is on canvas, what shifts, and why each
     beat is there.
2. `{film_folder}/` (ready for `film lint` and `film render`):
   - `request.txt`: the subject line from the premise card.
   - `audience.txt`: the audience line from the premise card.
   - `floor.txt`: `48` (the 48 px type floor at 1920x1080).
   - `plan.txt`: `T`, `R`, `X` (every value worked out), a look line (prefer `L paper | ink and wash` for illustrated beginner sketches and `L matte | <mood>` or `L night | <mood>` for technical diagrams, subject to the request), `F` diagrams (and/or `C`, `K`, `W` members), and `H` chapter lines —
     roughly {minutes} minute(s) total (one chapter per minute, 150 to 165 spoken words per
     chapter; 140 to 185 accepted with the local voice).
   - `ch1.txt` (and `ch2.txt`, … matching your `H` lines): `B` beats (3 to 5 per chapter, at most
     70 spoken words each), `S` sentences (at most 24 spoken words each), `>` directions, and
     optional `T` title card lines (at most 8 words each, never two in a row).
   - `cast/<id>.svg` or `cast/<id>.py` for every `F` diagram you declare (and `cast/<id>.txt` for any `C` member). For rich software UI, timelines, live queries, or continuous container transitions, prefer a pure-Python procedural scene `cast/<id>.py` (`from film import ui`) exporting `render_svg(t, cues, look)` (using Prototype H hardware silhouettes `ui.server_tower_glyph()`, `ui.pgsql_cylinder()`, `ui.recessed_shelf()`, `ui.compact_db_shelf()`, unboxed stepping code + RAM gutters, tactile primitives `ui.odometer_slot()`, `ui.mechanical_padlock()`, `ui.stroke_check()`, `ui.stroke_cross()`, `ui.morph_status_pill()`, compact `ui.square_trace()`, `ui.launch_packet()`, `ui.damped_recoil()`, driven by linear `ui.lin(t, t0, 0.64)` over `0.60–0.75 s` with One-Move-Per-Beat restraint — never double-eased, never simultaneous hero + peripheral morphs — plus motivated focal zoom camera `ui.camera_state()`, `ui.camera_group_open()`, and zoom-fading `ui.header_opacity(z)` / `ui.minimal_header()` scheduled strictly in tactile-free gaps with zero clipped active labels when settled zoomed, plus `ui.check_mark()`, `ui.cross_mark()`, `ui.wipe_group()`, `ui.label_knockout()`, and `ui.rolling_number()`) and optional `contact_sounds(cues)` returning damped studio timestamps (`slides`, `locks`, `stamps`, `severs`, `sweeps`, `faults`/`anomalies` strictly on bad outcomes, `enters`, `clicks`, with optional `(t, emphasis)` tuples), triggered in chapters by `> <id>.cue <name> [@word]` (use a unique semantic cue name per event and anchor it to its owning sentence’s spoken word so earlier edits cannot renumber it). Keep beat-specific callouts ephemeral (fade out after their clause, zero persistent sub-labels). In multi-mechanism films, insert short mid-film recap bridges on one shared progressive map (checking off completed mechanisms with one `ui.stroke_check()` and zero early spoilers) and end on the resolved whole-machine diagram rather than a bare text bullet slide.

## Hard limits the tool checks afterwards

- **Role-tiered typography:** on `L matte`, use a precision UI hierarchy: `20–24 px` for secondary
  metadata (`muted` or `data-role="meta"`), `26–34 px` for primary row and axis labels, and
  `44–56 px` for hero values and headlines so hero figures stand ~2x above metadata. On other
  grounds (`L night` or light grounds), primary `<text>` in a 1920x1080 SVG diagram (`viewBox="0 0 1920 1080"`,
  at most 400 elements, depth 24) stays at least `font-size="48"` in `Geist` or `Geist Mono`,
  while secondary annotations (coloured `muted` or marked `data-role="meta"`) may step down to
  `28 px`. Every text must sit wholly inside the frame, wholly on the ground or one solid shape
  (never across an edge or under another shape/arrow), with no overlapping text. Keep the subject large.
- **Named colours, flat surfaces & restraint:** use ink, paper, accent, accent2, muted, warn, positive, caution, surface, surface2, surface3, ring, accent_fill, positive_fill, caution_fill, warn_fill, or none (or subject hue names `red`..`violet` only when colour is the subject). Reserve semantic hues strictly: `accent` for the reader/focus, `positive` for valid/committed, `caution` for pending/in-progress, `warn` for failed/aborted, and `*_fill` for solid low-luminance semantic surfaces. On dark ground, step raised panels with flat `surface`/`surface2`/`surface3` tones and a single `1px` `stroke="ring"` (dashed `stroke-dasharray` borders are allowed for hidden or inactive containers) — never glows, gradients (`<linearGradient>`/`<radialGradient>`), solid saturated container borders, left-edge colored accent strips on panels, rounded status pill capsules (use open sentence-case labels with a small filled/hollow dot), or spaced ` · ` / `—` separator tics. Derive nested corners (`inner_rx < outer_rx`). Optional `data-sound` (`click`, `enter`, `slide`, `lock`, `stamp`, `sever`, `sweep`) may mark physical barriers, switches, or keys (never abstract concepts). Never hex codes, `style`, `class`, `tspan`, `dominant-baseline`, or raw `✓`/`✗` glyphs inside monospace text (use vector paths instead).
- **Correct, visible numbers:** recompute every number you show or say so every value is exact,
  and show every spoken number visibly on screen during the sentence that says it. Values on drawn
  members take at most 14 characters (40 on windows); never narrate numbers of 7 digits or more.
- **No bare spoken "a":** never narrate a bare "a" as a letter or variable (the local voice says
  bare "a" as "uh"); name it another term or rephrase naturally.
- **Terms and pacing:** mark each term on its `H` line once with `*term*` in the sentence that
  introduces it; keep its label and every upcoming part `data-hidden=""` until its sentence (never
  start upcoming parts dimmed). Use at most 2 directions per sentence on the stage and at most 3
  directions per sentence in a diagram beat, at most 3 parts in `.look`, and hide or `.quiet`
  finished parts so frames never crowd.

Do not run any shell commands. Write only inside `{folder}`.
