---
name: visually-explain
description: Make narrated explainer videos with illustrated scenes, word-timed focus and animation where movement explains the idea. Show short clips from three sketches, develop the viewer's pick, and revise the film from notes. Use for animated explanations, quick drafts, and changes to films made here. For slides or editing unrelated footage, use another tool.
---

# Visually explain

Ask for whatever is missing in one message. “What should the film explain in one sentence? Who will watch it, and what do they already know? What depth fits best — `quick` (~2–4 min, 1 core mechanism), `mechanism` (~4–7 min, 2–3 mechanisms, default), or `deep` (~7–11 min, full tradeoffs & comparisons)?” Keep their wording. Default to `--depth mechanism` if they have no preference (an explicit `--minutes N` remains supported as an optional ceiling).

## Before you start

Use a new folder for each request. Set `SKILL_ROOT` to the absolute path of the folder containing this file, then put the command on your path.

```sh
export PATH="$SKILL_ROOT/../../bin:$PATH"
```

For the full flow, have all three CLIs on PATH and signed in.

- `claude` writes the premise, teaching spines and one sketch. It also handles quick drafts and QC. Install Claude Code and sign in before starting if missing.
- `codex` writes a sketch and handles detail, revisions and teach-back by default. Install or update to 0.177.1 or newer for `gpt-6.3-astra` and sign in. Without it, use `--writer gemini --director gemini` on detail, note and resume.
- `agy` runs Gemini for one sketch and the blind prediction. Install it and sign in if missing. Without it, sketch can exit with an error even if all three films are ready. Check the summary and proceed if only the prediction is missing.
- **Quota or single-provider fallback:** If one CLI hits a usage cap, stay inside this skill rather than building an ad-hoc script outside it. Pass `--families gemini` (or `--families claude,gemini`) to `film sketch`, and pass `--writer gemini --director gemini` (or `--writer claude --director gemini`) to `film detail`, `film note`, and `film resume`. If `film sketch` exits nonzero only because one slot or the prediction failed, check `DIR/sketches.md` and proceed with the rendered slots.
- The local voice needs no key. If weights or build tools are missing, run `script/bootstrap` from the marketplace root. Use its Nix shell (`nix develop .#visually-explain`) if you need ffmpeg for clips.

## Choose what needs to move

For a beginner, **start with an illustrated explanation**. Read [the illustrated workflow](references/illustrated.md) before sketching. Try the obvious idea first and let its failure motivate the next step. Keep a familiar example in view. Use mostly still ink drawings with exact type set in code. For generated art, the guide covers the optional `nano-banana` handoff. Guide the eye with the narrator’s words, a spotlight and occasional camera moves. Reuse those same drawings on a small map as the explanation grows.

If the viewer must follow a handoff, a race, a physical path or a changing state to understand the cause, animate that action directly. Keep the surrounding drawing stable. Respect an explicit visual direction and the style of a film under revision. The three sketches still need distinct teaching approaches.

## Show three ways to explain it

Substitute the person's answers, depth (`quick`, `mechanism`, or `deep`; optional `--minutes N` ceiling) and output folder for the placeholders. Keep using the same DIR through delivery and revisions. Run long steps in the background and tell the person what you're preparing.

Before generating scripts, run a **Concept Budget** check (`mechanisms`, `cases`, `cures` — budget `~180–240` words / `~1.5–2.2 min` per distinct mechanism via `film.story.estimate_concept_budget`):
- **1 core mechanism:** stay tight (`3–4 min`, `--depth quick`) — never pad with invented detours to hit a longer runtime.
- **2–3 mechanisms:** `--depth mechanism` (`4–7 min`).
- **> 3 heavy mechanisms:** flag upfront and either run `--depth deep` (`8–10 min`) or propose a clean two-part split.

```sh
film sketch --request "SENTENCE" --audience "AUDIENCE" --depth mechanism --out DIR
```

The premise card names the one thing to remember. Three teaching spines give different ways to get there. Gemini, Claude and GPT each write one sketch in parallel. If a family fails on a sketch, the next tries it. The run makes frame sheets, records a blind judge's prediction in `DIR/prediction.md` and lists the results in `DIR/sketches.md`.

Read the summary and look at the sheets (`DIR/sheet-a.png` and likewise for b and c). Diagrams (`F <id>`) may be static SVGs (`cast/<id>.svg`) or pure-Python procedural scenes (`cast/<id>.py` using `from film import ui`, driven by `> <id>.cue name [@word]` for continuous container morphs, live typing, and synced CC0 foley on the same `film-raster` + segment-cache pipeline). Before spending multi-round `film detail` compute, run the 2-second style-frame and grayscale luminance-hierarchy gate on the strongest sketch (and optionally compile the 44 ms interactive click-through check) to confirm squint-test hierarchy, subtract-first restraint (delete any chrome whose removal breaks nothing), consistent ink and readable lettering on paper (or the calibrated surfaces and type scale on matte), one entrance per container, and legibility without colour:

```sh
film sheet DIR/sketch-X/film --grayscale
"$SKILL_ROOT/../../script/film-walkthrough" DIR/sketch-X/film --out DIR/sketch-X/walkthrough.html
```

### Attention-budgeting, referent sync, tactile micro-interactions, Prototype H craft & audio verification grammar (0.9.0–0.14.0)

Every explainer follows eleven deterministic rules (enforced by `film lint --only attention,referent_sync,figure`, `film.ui`, `film.icons`, `film.moments`, `film.sound`, `film.words`, and `film.qc`):

1. **Single-spotlight staging (`0.16–0.20` dimmed ground):** hold exactly ONE active referent at `1.0` luminance at any moment; inactive context dims cleanly down to `0.16–0.20` (`ui.DIM_GROUND = 0.18`, `ui.spotlight()`, `FIGURE_QUIET = 0.18`), never `~0.44` where context competes for gaze.
2. **Zero ambient motion:** ban drifting playheads, progress hairlines, ambient pulses, and "anti-freeze" filler motion. A calm, motionless hold is intentional ground that makes the single purposeful motion act as the spotlight.
3. **Ruthless text subtraction & strict ephemeral clutter (`0.14.0`):** delete redundant eyebrows (`ACT I/II/III`), corner status chrome, `TIME →` arrows, and bottom prose takeaways that duplicate narration. Keep resting surfaces minimal: beat-specific callouts (`RAM only`, `stale copy`, `brief write lock`, divergence splits) appear **only during the exact spoken clause** and fade smoothly out once narration advances — never leave persistent sub-labels pinned or duplicate verdict numbers.
4. **Prototype H domain-authentic silhouettes & pedagogical polish (`0.14.0`):** prefer physical silhouettes and recessed shelves (`ui.server_tower_glyph`, unboxed stepping code + inline RAM gutter, `ui.pgsql_cylinder`, `ui.recessed_shelf`, `ui.compact_db_shelf`, `ui.ram_chip_glyph`, `ui.caution_mark`, `ui.shield_glyph`, real storefront/app windows) over generic rounded actor boxes. Introduce jargon before relying on it, keep timeline endpoints visible from scene start (highlighting each on its beat), and show side-by-side before/after code or SQL diffs highlighting exact clause differences.
5. **Decoupled noun-driven referent spotlight (`80 ms` pre-lap + anti-Goodhart peer dimming):** resolve exact whole-token cues via `words.find_phrase()` (never substring matches like `"all"` in `"wall"`) and `words.extract_entity_mentions()`, and drive actor opacity via `ui.mention_spotlight(t, track, entity_id, prelap=0.08, min_hold=0.60)` while verb cues animate state separately. `film lint --only referent_sync` fails if a named on-screen entity is `< 0.80` at `+150 ms` OR if competing peers stay `> 0.30` outside explicit multi-entity/dual-mention clauses (only typed `REFERENT_EXCEPTIONS` reasons `contrast`, `negation`, `offscreen_setup` are accepted).
6. **Tactile micro-interactions & One-Move-Per-Beat restraint (`0.11.0`):** import deterministic SVG primitives from `film.ui` (or `film.moments`) — `odometer_slot`, `mechanical_padlock`, `stroke_check`, `stroke_cross`, `morph_status_pill`, `square_trace`, `launch_packet`, `damped_recoil`, and `lin` / `linear_progress`:
   - **Explainer timing (`0.60–0.75 s` single `ease_in_out_cubic`, never double-eased):** always pass **linear** progress `ui.lin(t, t0, 0.64)` over `0.60–0.75 s`.
   - **One-Move-Per-Beat:** fire at most **one** hero tactile micro-interaction per spoken beat while secondary badges settle quietly.
   - **Compact-only `square_trace`:** restrict `square_trace` to compact focal chips/badges (`<= 420x160 px`), never large panels. Every primitive fires once on its spoken cue and settles dead-still.
7. **Motivated SVG camera zoom-ins, header fade & change-blindness guard (`0.12.0`):** open wide (`1.0x`), ease smoothly (`0.75 s` `ease_in_out_cubic`) into focal close-ups (`1.30x–1.46x`) via `ui.camera_state()` and `ui.camera_group_open()` strictly in tactile-free gaps, fade top headers via `ui.header_opacity(z)` / `ui.minimal_header()`, hold dead-still while tactile primitives fire (zero `data-camera-moving="1"` + `data-moment-active="1"` overlap), and enforce `TASTE 8.4` zoomed-rest bounds (every active label wholly inside or wholly outside `1920x1080`).
8. **Mid-film & closing return-to-map recaps + `CACHE_PREV_OVERRIDE` (`0.12.0`):** in multi-mechanism films, place short spoken + visual recap bridges between major sections on ONE shared progressive map (single `ui.stroke_check()`, zero early spoilers), close on the resolved whole-machine schematic (`TASTE 4.4`), and preserve `CACHE_PREV_OVERRIDE` when inserting sentences into a cached ElevenLabs script so unchanged sentences stay 100% cached.
9. **Consistent CC0 acoustic grammar — `fault`/`anomaly` vs. safe guards (`0.13.0–0.14.0`):** use `film.sound.render_contact(kind, emphasis, index)` (100% recorded CC0 samples with seeded `±1.5%` pitch / `±1.2 dB` level jitter and `subtle`/`normal`/`strong` layers, zero oscillators). Reserve the bundled CC0 **`fault`** (alias **`anomaly`**) descending double-thud strictly for bad outcomes (lost updates, oversells, deadlocks, stale overwrites), distinct from `sever`/`lock`/`click` on safe defensive guards.
10. **Punctuation-anchored breaths, mid-phrase silence audit & mandatory direct audio listening (`0.14.0`):** never splice breaths by brittle hardcoded integer word indices — always use `words.insert_breaths_by_anchor(spoken, tokens, [(word_with_punct, occ, extra_s), ...])` (which enforces punctuation endings, post-word valleys, and `-70 dBFS` studio room tone). Run `words.audit_mid_phrase_silences` / `qc.audit_chapter_audio` to catch any `>= 0.35 s` mid-phrase dead-air cutout, **and always listen directly to rendered mixed MP4 audio slices** (via `read_file` on extracted WAV/MP4 audio or `--listen`) before marking a cut ready!
11. **Concept-budget-driven runtime:** pick `--depth quick|mechanism|deep` from intrinsic conceptual load (`~1.5–2.2 min` per distinct mechanism), keeping `--minutes` only as an explicit ceiling.

For a procedural picture, tie each event to a unique named cue on the spoken word, such as `> lamps.cue fits @fits`. Keep that direction with its sentence during edits. Check the actual rendered turn after inserting or moving narration.

### Comparing outcomes

If two alternatives could look like successive steps, consider a short replay. Signal a new attempt and visibly restore the shared starting state. Keep the actors, camera and order fixed. Vary one input or action and show the consequence. Skip the replay when the comparison is already clear.

For example, two workers see 7. A saves 8. B sends its own 8 and the total stays at 8. To show the alternative, return to 7, repeat A’s write and let B send `+1` instead. The database reaches 9. A viewer should see two ways to count the same sales, without mistaking the reset for a database rollback.

### Choose the clips

For each sketch, find the turn where the viewer can first see how the explanation works. Use the sentence times in `film.json` beside each MP4 to cut on complete thoughts.

Show **two clips per sketch**, about 10–30 seconds each. Never send three whole films. Run these commands for X = a, b and c, replacing OPEN_LENGTH, TURN_START and TURN_LENGTH with seconds for that sketch.

```sh
cat DIR/sketch-X/film/film.json
ffmpeg -i DIR/sketch-X/film/film.mp4 -t OPEN_LENGTH DIR/X-opening.mp4
ffmpeg -ss TURN_START -i DIR/sketch-X/film/film.mp4 -t TURN_LENGTH DIR/X-turn.mp4
```

Label each pair with its letter and one sentence on how it teaches. Keep the authors and prediction out of the choice. Ask “Which should we finish, a, b or c? Anything to keep or change?” **Wait for their pick.**

## Finish the chosen film

Use the chosen letter and omit `--note` if they gave none.

```sh
film detail DIR --pick X --note "THEIR WORDS"
cat DIR/final/final.txt
cat DIR/final/teach-back.md
```

The pick supplies the spine. Finals render at **60 fps** by default (pass `--fps 30` for quicker draft iterations; sketches stay at 30 fps). GPT directs and writes by default. A rewrite answering your note becomes the new baseline, including when the director cites a note in `his-notes.md` by starting a numbered item with `[His note]`. The director reviews each cut on its own. If a rewrite based on director feedback alone draws as many must-fix notes as it answered or more, the loop stops and keeps the earlier cut. The loop also stops at zero notes or after three writer rounds by default. Flag any unanswered notes at the cap. Choose roles independently with `--writer` and `--director`. Claude can write, but as director it sees only sheets and cannot do teach-back.

Read both accounts in `teach-back.md`. A fresh viewer sees only the silent film and recounts events in order. A second fresh viewer watches with sound. Compare both accounts with the intended sequence and takeaway. Did the silent viewer join two alternatives into one sequence, invent an extra action or mistake a replay for an undo? Flag the first misleading moment with its timestamp even if narration resolved it. A fact explained only in speech is fine when the visible sequence is clear.

Give the person **the MP4 named in final.txt**. Say briefly what landed and what the viewers missed. If a viewing failed, say which check is still pending.

## Take notes and recover interrupted work

For each new note in chat, run `film note DIR "THEIR WORDS"`. It rewrites from the latest published cut and repeats the director loop and teach-back. Read the updated files and deliver the new MP4 as above.

For notes on the picture, run `film review DIR --cut 1`. Increase the number to keep earlier editions. This builds `DIR/review/` locally. For an authorized owner-only review, follow “The review page” in `../../DESIGN.md` to publish the bundle and connect the video. If hosting is unavailable, take notes in chat.

Fetch all pages of notes. Run `film notes import DIR PATH` with the complete JSON export or download folder. Review and import need no model. Import records feedback in `DIR/his-notes.md` and `DIR/final/his-notes.json`. To start a rewrite for new feedback, run `film note DIR "Apply the new review notes from cut 1."` using the relevant edition.

After a crash or usage limit, explain the last error. Once resolved, run `film resume DIR` for interrupted detail, note or teach-back, keeping any role overrides. If only teach-back failed, deliver the published MP4 while waiting. For an interrupted sketch, repeat the original sketch command in the same folder to reuse finished sketches.

## Quick one-shot draft

When they ask for a quick draft, use a separate folder. Apply the same beginner-first treatment with the native cast and the requested look. The quick planner keeps its night ground unless the request specifies another style. For a chapter change, use the second command on that draft.

```sh
film make --request "SENTENCE" --audience "AUDIENCE" --depth mechanism --out DIR
film redo --film DIR --chapter N --note "THEIR WORDS"
```

On make, add `--source FILE` for supplied material or `--ways "strong, underline"` for emphasis. Use paid `--voice elevenlabs` only with authorization and a configured key. Send the file printed after `film` and relay the redo summary.

Both commands report QC faults by default. Add `--qc-rounds N` for repairs or `--listen` with agy for sound and video. Once they like the coverage, order and example and ask for polish, follow `references/polish.md` for rendering, sheets, stills, lint, scoring and blind comparisons.
