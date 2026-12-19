---
name: visually-explain
description: Make a narrated explainer video with drawings that move with the words. Show short clips from three sketches, develop the viewer's pick, and revise the film from notes. Use for animated explanations, quick drafts, and changes to films made here. For slides or editing unrelated footage, use another tool.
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

Read the summary and look at the sheets (`DIR/sheet-a.png` and likewise for b and c). Diagrams (`F <id>`) may be static SVGs (`cast/<id>.svg`) or pure-Python procedural scenes (`cast/<id>.py` using `from film import ui`, driven by `> <id>.cue name [@word]` for continuous container morphs, live typing, and synced CC0 foley on the same `film-raster` + segment-cache pipeline). Before spending multi-round `film detail` compute, run the 2-second style-frame and grayscale luminance-hierarchy gate on the strongest sketch (and optionally compile the 44 ms interactive click-through check) to confirm squint-test hierarchy, subtract-first restraint (delete any chrome whose removal breaks nothing), flat stepped surfaces (`matte`, `surface`/`surface2`/`surface3`, `1px` `ring`, `1.5–2px` lines, `4–5px` dots, `20–56px` tiered typography, calibrated `accent`/`positive`/`caution`/`warn` + `*_fill`), one entrance per container, and legibility without colour:

```sh
film sheet DIR/sketch-X/film --grayscale
"$SKILL_ROOT/../../script/film-walkthrough" DIR/sketch-X/film --out DIR/sketch-X/walkthrough.html
```

### Attention-budgeting, referent sync, tactile micro-interactions, motivated camera & pacing grammar (0.9.0–0.12.0)

Every explainer follows nine deterministic rules (enforced by `film lint --only attention,referent_sync,figure`, `film.ui`, `film.moments`, and `film.words`):

1. **Single-spotlight staging (`0.16–0.20` dimmed ground):** hold exactly ONE active referent at `1.0` luminance at any moment; inactive context dims cleanly down to `0.16–0.20` (`ui.DIM_GROUND = 0.18`, `ui.spotlight()`, `FIGURE_QUIET = 0.18`), never `~0.44` where context competes for gaze.
2. **Zero ambient motion:** ban drifting playheads, progress hairlines, ambient pulses, and "anti-freeze" filler motion. A calm, motionless hold is intentional ground that makes the single purposeful motion act as the spotlight.
3. **Ruthless text subtraction:** delete redundant eyebrows (`ACT I/II/III`), corner status chrome, `TIME →` arrows, and bottom prose takeaways that duplicate narration. Keep only terse domain anchors (names, values, minimal SQL tokens, vector `ui.check_mark()`/`ui.cross_mark()` glyphs).
4. **Decoupled noun-driven referent spotlight (`80 ms` pre-lap + anti-Goodhart peer dimming):** resolve exact whole-token cues via `words.find_phrase()` (never substring matches like `"all"` in `"wall"`) and `words.extract_entity_mentions()`, and drive actor opacity via `ui.mention_spotlight(t, track, entity_id, prelap=0.08, min_hold=0.60)` while verb cues animate state separately. `film lint --only referent_sync` fails if a named on-screen entity is `< 0.80` at `+150 ms` OR if competing peers stay `> 0.30` outside explicit multi-entity/dual-mention clauses (only typed `REFERENT_EXCEPTIONS` reasons `contrast`, `negation`, `offscreen_setup` are accepted).
5. **Tactile micro-interactions & One-Move-Per-Beat restraint (`0.11.0`):** import deterministic SVG primitives from `film.ui` (or `film.moments`) — `odometer_slot`, `mechanical_padlock`, `stroke_check`, `stroke_cross`, `morph_status_pill`, `square_trace`, `launch_packet`, `damped_recoil`, and `lin` / `linear_progress`:
   - **Explainer timing (`0.60–0.75 s` single `ease_in_out_cubic`, never double-eased):** UI-app speeds (`0.25–0.35 s` `ease_out_expo`) finish 75% of travel in 3–4 frames and look flashed/invisible in a narrated explainer. Always pass **linear** progress `ui.lin(t, t0, 0.64)` over `0.60–0.75 s` into `odometer_slot`, `mechanical_padlock`, `stroke_check`/`stroke_cross`, and `morph_status_pill`.
   - **One-Move-Per-Beat:** fire at most **one** hero tactile micro-interaction per spoken beat (odometer roll OR mechanical padlock OR stroke glyph OR pill morph). Never fire a peripheral pill morph or wide border sweep simultaneously with a hero odometer roll — let secondary badges settle quietly while the viewer tracks the single hero mutation.
   - **Compact-only `square_trace`:** restrict `square_trace` to compact focal chips/badges (`<= 420x160 px`), never full-width cards or large panels. Every primitive fires once on its spoken cue and settles dead-still.
6. **Motivated SVG camera zoom-ins, header fade & change-blindness guard (`0.12.0`):**
   - Open every scene wide (`1.0x`) so the viewer maps the whole mechanism first (`TASTE 6.4`), then use `ui.camera_state(t, keyframes, move_dur=0.75)` and `ui.camera_group_open(cx, cy, z, is_moving)` to ease smoothly (`ease_in_out_cubic`) into motivated focal close-ups (`1.30x–1.46x`) and hold dead-still (zero drift, zero yoyo-ing), pulling back to wide `1.0x` for recaps and verdicts.
   - Fade top scene headers cleanly out when zoomed (`ui.header_opacity(z)` or `ui.minimal_header(title, z=z)`) so page titles never hover or clip in close-ups.
   - **Change-blindness & zoomed-rest lint:** `film lint` enforces zero frames with both `data-camera-moving="1"` and `data-moment-active="1"` (camera settles before tactile moments fire, and moves strictly in quiet gaps between tactile beats) and enforces `TASTE 8.4` at every zoomed rest (`data-camera="1"` & `data-camera-moving="0"`): every active label (`opacity >= 0.35`) sits wholly inside or wholly outside `1920x1080` with full affine `translate` + `scale` composition.
7. **Mid-film & closing return-to-map recaps + zero-waste ElevenLabs cache preservation (`0.12.0`):**
   - For multi-mechanism or multi-cure films, place short spoken + visual **mid-film recap bridges** between major sections that return to ONE shared progressive map (checking off completed mechanisms with a single `ui.stroke_check()`, zero early spoilers on upcoming slots, and a crisp pivot to the next mechanism).
   - On the closing beat (`TASTE 4.4`), return to the actual whole-machine schematic resolving the mechanism visually rather than ending on a bare text bullet slide.
   - When inserting new recap sentences into an existing cached ElevenLabs script, keep a `CACHE_PREV_OVERRIDE` map pinning each unchanged following sentence's `previous_text` to its original predecessor so 100% of unchanged sentences hit `elevenlabs_cache/` at `$0` extra spend.
8. **Calm dwell breaths (`0.50–0.80 s`):** between dense causal steps, insert silence breaths via `film.words.insert_breaths(spoken, [(word_idx, 0.60), ...])` (pre-consonant-onset quiet-valley splicing with 14 ms raised-cosine fades, zero extra paid ElevenLabs credits).
9. **Concept-budget-driven runtime:** pick `--depth quick|mechanism|deep` from intrinsic conceptual load (`~1.5–2.2 min` per distinct mechanism), keeping `--minutes` only as an explicit ceiling.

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

Tell the person the film is ready and give them **the MP4 named in final.txt**. A fresh instance of the director model watches only the film and retells it in three sentences. Compare that retelling with the intended takeaway in the report. Say briefly what landed and what the viewer missed.

## Take notes and recover interrupted work

For each new note in chat, run `film note DIR "THEIR WORDS"`. It rewrites from the latest published cut and repeats the director loop and teach-back. Read the updated files and deliver the new MP4 as above.

For notes on the picture, run `film review DIR --cut 1`. Increase the number to keep earlier editions. This builds `DIR/review/` locally. For an authorized owner-only review, follow “The review page” in `../../DESIGN.md` to publish the bundle and connect the video. If hosting is unavailable, take notes in chat.

Fetch all pages of notes. Run `film notes import DIR PATH` with the complete JSON export or download folder. Review and import need no model. Import records feedback in `DIR/his-notes.md` and `DIR/final/his-notes.json`. To start a rewrite for new feedback, run `film note DIR "Apply the new review notes from cut 1."` using the relevant edition.

After a crash or usage limit, explain the last error. Once resolved, run `film resume DIR` for interrupted detail, note or teach-back, keeping any role overrides. If only teach-back failed, deliver the published MP4 while waiting. For an interrupted sketch, repeat the original sketch command in the same folder to reuse finished sketches.

## Quick one-shot draft

When they ask for a quick draft, use a separate folder. For a chapter change, use the second command on that draft.

```sh
film make --request "SENTENCE" --audience "AUDIENCE" --depth mechanism --out DIR
film redo --film DIR --chapter N --note "THEIR WORDS"
```

On make, add `--source FILE` for supplied material or `--ways "strong, underline"` for emphasis. Use paid `--voice elevenlabs` only with authorization and a configured key. Send the file printed after `film` and relay the redo summary.

Both commands report QC faults by default. Add `--qc-rounds N` for repairs or `--listen` with agy for sound and video. Once they like the coverage, order and example and ask for polish, follow `references/polish.md` for rendering, sheets, stills, lint, scoring and blind comparisons.
