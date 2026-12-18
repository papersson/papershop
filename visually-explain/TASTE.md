# Taste

Generated from `taste.toml` by `script/taste`. Do not edit by hand.

## 1. Lead the eye

- **1.1** *(stage, covers part, also chapter)* — One thing is lit and the rest is dimmed, still there; what led to this point is stepped back and never cleared away to make room.
  - *Where:* Stage dims unnamed members (`stage._stage_base` at `cast.Look.quiet`, `stage._member`, `stage._screen`, `stage._code`) and dims unlit diagram parts on `.look` and `.quiet` (`pictures/figure.py` `tracks`, `moment`, `FIGURE_QUIET = 0.24` on 48 px / `matte` figures), but lights every member a sentence names, drops members after their last beat (or evicts unnamed carryover when crowded), and leaves diagram dimming to the chapter. Tests: `test_stage.py::test_a_named_member_is_on_stage_and_lit_when_its_change_lands`, `test_stage.py::test_others_go_quiet`, `test_ways.py::test_strong_holds_words_at_a_sixth_and_leaves_the_drawing_as_it_is`, `test_frontier_craft.py::test_figure_deep_quiet_unclamped_at_48px_and_matte`.
  - *Say (`chapter`):* Focus each sentence on one subject so others dim, and dim finished diagram parts instead of clearing them.
- **1.2** *(stage, covers all)* — The subject is large in the frame; size is not the signal inside a list, so one row is never made larger than its neighbours.
  - *Where:* `stage._layout` (`stage.SAFE`, `stage.FILL`, `stage.MEMBER_MIN`), `lint.unfilled`, `lint.too_small`; `screens.svg` keeps uniform `screens.FONT`/`screens.ROW` height and `stage._screen` never enlarges a lit row. Tests: `test_stage.py::test_one_member_alone_is_large_and_centred`, `test_legible.py::test_the_group_on_stage_fills_the_frame_on_every_sentence` (no test directly pins uniform list-row height under lighting).
- **1.3** *(stage, covers part, also chapter)* — One change at a time, and text too arrives one piece at a time.
  - *Where:* Parser caps directions per sentence (`story.parse_chapter`, `story.MOST_CHANGES = 2`, `story.FIGURE_CHANGES = 3`) and stage reveals pieces and typed text gradually (`stage._pieces`, `stage._type`, `stage._screen` `stage.TYPE_FIELD`, `pictures/figure.py` `_written`), but does not stagger two directions placed on the same cue word. Tests: `test_story.py::test_refuses_a_third_change`, `test_legible.py::test_pieces_arrive_one_at_a_time_each_with_its_word`, `test_stage.py::test_one_key_per_typed_character_on_its_frame`, `test_screens.py::test_the_window_shows_its_real_labels_and_what_was_typed`.
  - *Say (`chapter`):* Stagger two directions onto separate cues so the viewer follows one visual step at a time.
- **1.4** *(plan)* — Leading the eye wins over real content.
  - *Say:* Leading the eye wins over real content: drop window titles, fields or rows that blur what is lit, because clear focus teaches better than completeness.
- **1.5** *(stage, covers all)* — There are many ways to light a thing and many ways to fade the rest, and a film picks from the collection of good ones.
  - *Where:* `story.WAYS`, `story.Plan.ways`, `cast.Look.ways`, `make.make(..., ways=...)` (`strong`, `underline` on the `E` line). Tests: `test_ways.py::test_the_parser_reads_the_ways_refuses_an_unknown_one_and_writes_them_back`, `test_ways.py::test_make_keeps_the_ways_through_redo_and_render`.
- **1.6** *(stage, covers part)* — The light goes on the thing itself, or on a thin line attached to it: an underline for words, a close ring hugging a drawn part; nothing loose is added round or behind it.
  - *Where:* Stage draws a close ring on parts and window fields (`stage._member`, `stage._screen`, `stage.RING`, `stage.SCREEN_RING`) and underlines words under `underline` (`stage._underline`, `stage._label_line`), and marks typed code with an underline by default at floors of 48 px or more (`stage._code`). Blank lines and lower floors without `underline` keep the band. Tests: `test_ways.py::test_current_films_mark_code_under_the_typed_words_by_default`, `test_ways.py::test_underline_draws_under_the_marked_code_line_and_no_ring_anywhere`, `test_ways.py::test_every_point_is_marked_text_by_its_underline_and_the_rest_by_the_stage_ring`.
- **1.7** *(stage, covers part)* — Words the sentence is not about are pushed far back; drawn things keep their strength.
  - *Where:* Stage pushes unlit words to a sixth (`stage._held`, `stage.STRONG_TEXT = 0.17`, `stage._code`) and veils dark windows (`stage.veils`, `stage.STRONG_FILL = 0.33`) while drawings stay at `cast.Look.quiet` only when `strong` is in `cast.Look.ways`; without `strong`, words and drawings dim equally to `cast.Look.quiet`. Tests: `test_ways.py::test_strong_holds_words_at_a_sixth_and_leaves_the_drawing_as_it_is`, `test_ways.py::test_a_pointed_field_on_a_dark_ground_is_at_full_strength_and_the_rest_of_its_window_held_back`.
- **1.8** *(stage, covers all)* — Motion that leads the eye happens once, quickly, where the thing is.
  - *Where:* `stage.FOCUS`, `stage.FADE`, `stage.UNDERLINE` (all `0.35` s), `stage.ease`, `stage.light`, `stage._drawn`; single in-place transition with no looping or sliding pointer. Test: `test_ways.py::test_underline_draws_under_the_marked_code_line_and_no_ring_anywhere` (no test directly pins the 0.35 s cap).
- **1.9** *(stage, covers part, also plan, chapter, figure — for now)* — Nothing is on screen before the narration reaches it, not even dimmed; the film opens on only what the first sentence is about. What was already said may stay dimmed (1.1), never what is still to come. (10 Dec 2026: "i dont like the start anymore. i liked how the previous thing just showed the query and the search box, great staging. now it has bunch of other context, sure it's dimmed out, but i dont like how it starts")
  - *Where:* Stage refuses early diagram term labels (`figure.check_chapter`) and flags unintroduced dimmed diagram parts (`lint.early_quiet`); bundled sub-labels, pre-tinted choices and cue placement remain with the writer. Tests: `test_figure.py::test_refuses_a_term_written_in_the_figure_before_the_sentence_that_introduces_it`, `test_lint.py::test_early_quiet_flags_unintroduced_dimmed_parts_and_allows_carryover`.
  - *Say (`plan`):* Reveal nothing before the narration reaches it, not even dimmed: open the film on only what the first sentence is about, while what was already said may stay dimmed.
  - *Say (`chapter`):* Reveal nothing before the narration reaches it, not even dimmed: keep each upcoming fact, label, checkmark or answer hidden until its own sentence, leave choices neutral until selected, and attach a cue (@word, or @word#2 on a repeated word) whenever a reveal lands mid-sentence rather than at the start.
  - *Say (`figure`):* Keep every upcoming part, sub-label, mark and answer hidden with data-hidden="" (never dimmed before it is introduced), and draw competing choices neutral rather than pre-tinted in accent or warn.

## 2. Words and picture stay in sync

- **2.1** *(stage, covers part, also chapter)* — The picture lives exactly as long as its sentence: nothing stays on screen after the narration has moved on.
  - *Where:* Stage ends points (and code marks under `cast.Look.ways`) at sentence end (`stage._stage_base`, `stage.FADE`), syncs cues to `@word`, drops members at beat end, and checks sync (`sync.unshown_value`, `lint.late`, `checked.late`), but members stay across a beat's sentences until `.exit` or beat end and code marks stay without `cast.Look.ways`. Tests: `test_stage.py::test_nothing_outlives_the_beat_that_last_names_it`, `test_stage.py::test_a_point_lights_its_member_until_its_sentence_ends`, `test_stage.py::test_each_change_lands_on_its_word`, `test_sync.py::test_make_and_redo_refuse_unshown_value_and_accept_repaired_answer`.
  - *Say (`chapter`):* Use .exit or a new beat once a member is done so nothing lingers.
- **2.2** *(stage, covers part, also figure)* — A number or a name is written on the thing it belongs to.
  - *Where:* Stage sets labels, boxed part values and window fields on their things (`stage._member`, `stage._label_words`, `stage._part_value_placements`, `stage._part_box`, `stage._part_pill_box`, `stage._said`, `cast.svg`, `screens.svg`), but falls back to a pill beside unlabelled members and leaves diagram text placement to the diagram writer. Tests: `test_stage.py::test_a_labelled_member_shows_its_value_in_its_label_never_on_a_pill`, `test_legible.py::test_a_labelled_member_shows_its_name_inside_itself_large_enough_to_read`, `test_sync.py::test_vector_search_score_inside_pill_and_nothing_under_card`.
  - *Say (`figure`):* Write each name or number on its shape, never a separate key, so attention stays undivided.
- **2.3** *(stage, covers all)* — No narration printed on screen, no burned-in subtitles.
  - *Where:* `stage._frame_base` and `pictures/figure.py` never render narration or subtitles; `story.MOST_VALUE = 14` caps drawn values. Test: no test (`test_story.py::test_refuses_a_value_over_14_characters` covers the 14-character value cap).
- **2.4** *(stage, covers all)* — Sound follows what is seen: only recorded CC0 physical-contact sounds (keystrokes, Enter, restrained mechanical click) on real physical actions; zero procedural synth SFX, and abstractions stay silent.
  - *Where:* `stage._type` records key timestamps only on typed characters; SVG parts with `data-sound="click"` or `data-sound="enter"` record physical-contact cues (`figure.CONTACT_SOUNDS`, `pictures/figure.py` `_contact_sounds`); `sound.track`, `sound.key_sequence`, and `sound.highpass_and_carve_voice` mix only bundled CC0 WAV assets (`sounds/keys/key-*.wav`, `sounds/contact/{enter,click}.wav`) with zero procedural oscillators, staying silent on abstractions. Tests: `test_stage.py::test_one_key_per_typed_character_on_its_frame`, `test_sound.py::test_the_effects_are_silent_away_from_the_keys`, `test_frontier_craft.py::test_cc0_contact_sounds_voice_carved_and_silent_by_default`, `test_frontier_craft.py::test_declarative_data_sound_cues_flow_to_timeline_and_render`.
- **2.5** *(stage, covers all)* — When a voice is speaking, there is no separate line of words beside the picture: it pulls the eye away from the picture.
  - *Where:* `stage._frame_base` and `pictures/figure.py` provide no side-caption channel during narrated beats (title cards are silent). Test: no test.

## 3. A person is talking to you

- **3.1** *(chapter)* — The film sounds like a person, in the words and in the voice.
  - *Say:* Sound like a person talking to you: use "we", contractions and varied sentence rhythm (a three-word sentence beside a longer one), and avoid lists read aloud or filler like "In this video", "Let's dive in", "But here's the thing", "In this chapter", "Next" or "Now that we've seen".
- **3.2** *(plan, also chapter)* — No word that is not obvious is used before it has been introduced.
  - *Say (`plan`):* Declare every non-obvious term the film uses on the H line of the chapter that first shows it (including names on the X line, in a C line or in a closes: picture), or leave it out, so no chapter writer uses an unexplained term.
  - *Say (`chapter`):* Never use a non-obvious word before the sentence that introduces it in plain words: beyond your H line's terms, earlier chapters' terms and the values on screen, name nothing a student would look up, even if the plan's X line or closing picture does.
- **3.3** *(chapter)* — It is a lecture about the subject.
  - *Say:* Write as a lecture about the subject — direct, focused teaching that speaks to the idea rather than narrating the video itself.
- **3.4** *(none)* — Polishing includes the words: the narration is rewritten too, and lightly restructured so it holds together.
  - *Why not:* Belongs to the polishing workflow rather than the first-draft making prompts or the stage.
- **3.5** *(chapter)* — A warm close.
  - *Say:* Give the last chapter a warm close so the film ends like a human speaker finishing a talk.
- **3.6** *(chapter)* — Room for some fun.
  - *Say:* Leave room for some fun where it helps the idea land without distracting from the explanation.
- **3.7** *(plan)* — The field's own terms are used, each introduced in plain words where it first matters; no private names for things that have an established one.
  - *Say:* Use the field's established terms that a student would look up (like "sequence number" or "hash function"), never a private name coined for the film where the field already has one.
- **3.8** *(stage, covers all)* — An unhurried voice: the words a chapter holds follow the voice, and the voice is not sped up.
  - *Where:* `words.ELEVEN_PRESETS` (123-144 wpm, no speed-up), `words.SPEED = 0.95`, `story.word_limits(pace)`, `lint.chapter_words`, `checked.length`. Tests: `test_voice.py::test_writer_limits_spuds_prompt_and_checked_length_agreement`, `test_voice.py::test_voice_flag_and_voice_txt_roundtrip_and_bad_files`.

## 4. Let it breathe

- **4.1** *(stage, covers part, also chapter)* — Time: a pause after a point that matters, and changes taken slowly.
  - *Where:* Stage inserts fixed pauses (`stage._times`: `stage.GAP = 0.55`, `stage.REST = 1.6`, `stage.HOLD = 2.0`), paces motion (`stage.POSE`, `stage.MOVE`, `stage.CAMERA`), and checks bounds (`story.BEATS`, `story.MOST_BEAT`, `checked.rests`, `lint.busy`), but relies on the chapter writer to place beat boundaries after key ideas. Tests: `test_stage.py::test_time_rests_and_seams`, `test_checked.py::test_the_measured_checks_say_nothing_about_an_honest_fixture`.
  - *Say (`chapter`):* End a beat after a key idea so the pause lets it sink in.
- **4.2** *(stage, covers all)* — Space: wide margins and empty ground round the subject.
  - *Where:* `stage.SAFE = (0.88, 0.84)`, `stage._layout`, `stage._arrange` (`stage.GUTTER`). Tests: `test_stage.py::test_one_member_alone_is_large_and_centred`, `test_stage.py::test_a_close_shot_frames_its_whole_member_centred_and_cuts_nothing`.
- **4.3** *(stage, covers part)* — A turn in the film gets a title card: one bold title in empty space, with at most a small part label above it.
  - *Where:* Stage parses and renders `T` title cards as one bold title on the ground (`story.parse_chapter`, `figure.CARD_FONT = 80`, `figure.CARD_WORDS = 8`, `figure.CARD_WIDTH`, `pictures/figure.py` `_card`, `CARD_HOLD = 2.0`), but the optional small part label above the title is not built yet and `chapter.md` does not expose `T` lines in first-draft making. Test: `test_figure.py::test_a_card_is_a_beat_of_silence_between_the_stages_own_rests`.
- **4.4** *(plan)* — A recap of the whole machine before the end.
  - *Say:* Before the end, recap the whole mechanism on the closing picture so the viewer leaves holding the complete machine in mind.

## 5. The picture is the explanation

- **5.1** *(plan)* — Every idea gets a picture built for it; you could follow the film with the sound off.
  - *Say:* Build a picture for every idea so a viewer could follow the film with the sound off; choose the cast and first picture for this topic rather than a stock shape.
- **5.2** *(drawing)* — The drawing does what the subject does: light and heat may glow.
  - *Say:* Make the drawing do what the subject does (light and heat may glow) so appearance carries how the subject behaves.
- **5.3** *(plan)* — A familiar thing gets its familiar shape: a database is a cylinder, a model is a brain.
  - *Say:* Give a familiar thing its familiar shape where that shape is the idea (a database as a cylinder, a queue as a row of slots, a language model as a brain) so the viewer recognises it at a glance.
- **5.4** *(drawing)* — Each kind of thing has its own shape, told apart without reading a label.
  - *Say:* Tell kinds apart by their labels, their place and their proportions when they are plain boxes, and by shape only where a shape is the idea.
- **5.5** *(stage, covers all)* — Motion is smooth and keeps identity: things transform rather than being swapped like slides.
  - *Where:* `stage.ease`, `stage.place` (eased arcs), `stage.shifts` (pose morphs on one base drawing), `cast.parse_drawing` (all poses share one base drawing), `pictures/figure.py` (`_arc`, `_fold`). Tests: `test_stage.py::test_each_change_lands_on_its_word`, `test_cast.py::test_svg_shifts_each_part_about_its_pivot_in_the_films_colours`, `test_figure.py::test_a_figure_comes_and_goes_in_the_rest_between_beats_without_a_jump`.
- **5.6** *(chapter)* — When one thing asks and another replies, both directions are drawn: the reply comes back as an arrow, as the question went out.
  - *Say:* When one thing asks and another replies, show the reply coming back too so both directions of the exchange are visible.
- **5.7** *(plan, also drawing, figure — for now)* — Diagrams, not characters: the picture is drawn the way a lecturer draws on a board — boxes, arrows, labels and the structure itself, plain on purpose; no characters and no objects standing beside the idea (a tag, a grinder, a pointing hand). Clean vector on the dark ground, not a sketched marker look; a familiar thing keeps its familiar shape where that shape is the idea.
  - *Say (`plan`):* The picture is a diagram, drawn the way a lecturer draws on a board: boxes, arrows, labels and the structure itself, plain on purpose. Every member is a plain labelled box or a row of plain boxes by default, and its description says so in those words (a key is "a plain labelled box holding the key", a table is "a row of eight plain boxes", a function is "a plain labelled box"). Never a character or an object standing for the idea or beside it: no tag, bucket, cup, tray, machine, grinder, magnifying glass or a pointing hand. The one exception is a shape that is the idea itself (a database as a cylinder, axes for a plane, an arrow for a vector), named as that shape.
  - *Say (`drawing`):* The picture is a diagram, drawn the way a lecturer draws on a board, plain on purpose, in clean vector on the dark ground (not a sketched marker look). Draw the member as plain rectangles (corners at most r6), straight lines and plain arrowheads only, unless its brief names a shape that is the idea itself (a cylinder, axes, an arrow). No object shapes: no tag with a hole, bucket, cup, tray, machine, icon or face; no decoration. A box that holds text is an empty closed rect large enough for it at 48 px; a row of things is a row of equal boxes; a pointer is a plain arrow; follow the brief's look for fills.
  - *Say (`figure`):* Draw diagrams the way a lecturer draws on a board: boxes, arrows, labels and the structure itself, plain on purpose, in clean vector on the dark ground (not a sketched marker look). Never add characters or objects standing beside the idea; keep a familiar shape only where that shape is the idea.
- **5.8** *(stage, covers part)* — Patrik currently leans toward carrying the same visible value into its next place, rather than fading between copies (p50, p61).
  - *Where:* `pictures/continuity.py` (`candidates`, `clear_flights`, `carry`), `pictures/figure.py` (`draw`, `seam`): unique code-styled values and literals carry across a reveal or a figure/stage seam, including a literal inside code and settled matching-letter text. Ambiguous values, repeated prose labels and copies that would collide on screen reveal in place. Tests: `test_motion.py::test_shared_value_can_start_from_text_that_a_later_sentence_writes`, `test_motion.py::test_same_value_survives_the_ground_between_figures`, `test_motion.py::test_shared_value_returns_from_a_figure_to_the_stage`, `test_motion.py::test_overlapping_reveals_each_carry_only_their_own_destination`.
- **5.9** *(stage, covers part)* — Patrik currently leans toward a container growing into the view of its contents, with its words staying their own size (p51, p62).
  - *Where:* `figure.container`, `figure.moved`, `figure.matrices`, `pictures/figure.py` (`_moves`, `draw`): moving a plain rectangular container to a larger place grows width and height independently and preserves text metrics. Test: `test_motion.py::test_container_grows_in_two_dimensions_without_scaling_its_words`.
- **5.10** *(stage, covers part)* — Patrik currently leans toward keeping matching letters visible when text changes; only the changed letters leave and arrive (p52, p63).
  - *Where:* `pictures/figure.py` `_written` matches figure letters; `stage._frame_base` and `pictures/continuity.py` `rewrite` match replacement stage values and fields. Initial field entry still types. Tests: `test_motion.py::test_matching_letters_survive_stage_value_replacement`, `test_motion.py::test_replaced_field_keeps_its_letters_and_does_not_resume_typing`, `test_figure.py::test_what_a_figure_looks_like_at_its_moments`.
- **5.11** *(stage, covers all)* — Patrik currently leans toward easing into and out of a move, including an entrance from outside the stage (p53, p64).
  - *Where:* `stage.ease`, `stage.place`, `pictures/figure.py` `_arc`: symmetric quintic smootherstep. Test: `test_motion.py::test_ease_gathers_speed_and_slows_even_when_entering_offstage`.
- **5.12** *(stage, covers part)* — Patrik currently leans toward peers appearing one after another in reading order (p54, p65).
  - *Where:* `pictures/figure.py` `_events`, `STAGGER`: a show list starts on its cue and reveals peers top to bottom, then left to right, 0.42 s apart when the sentence has room; spacing compresses when needed. Test: `test_motion.py::test_peers_stagger_in_reading_order_without_early_reveals`.
- **5.13** *(stage, covers part)* — Patrik currently leans toward each item travelling to its new place when items are reordered (p56, p67).
  - *Where:* `figure.change`, `figure.apply`, `direction.MoveInDiagram.peers`, `pictures/figure.py` (`_events`, `_moves`): one move line can name several row-to-place mappings; identities travel and land on the cue. A permutation cannot be inferred from unrelated replacement words. Test: `test_motion.py::test_rows_travel_together_to_authored_places_and_land_on_the_word`.
- **5.14** *(stage, covers all)* — Patrik currently leans toward arrows drawing from their source toward their target (p58, p69).
  - *Where:* `stage._link`, `pictures/figure.py` `draw`: the stroke reveals along its authored source-to-target path and the arrowhead appears at completion. Test: `test_motion.py::test_arrows_draw_from_source_toward_target`.
- **5.15** *(stage, covers all)* — Patrik currently leans toward settling directly, without overshoot or a spring, even for a small label (p59, p70); figures use `ease_out_expo` for enters/exits and `ease_in_out_cubic` for on-screen moves/morphs with subtle optical-center `scale(0.965)` entrances (18 Dec 2026).
  - *Where:* `stage.ease`, `stage.ease_out_expo`, `stage.ease_in_out_cubic`, `stage.place`, `pictures/figure.py`: all curves are strictly monotonic with zero overshoot. Tests: `test_motion.py::test_settling_has_no_spring_or_overshoot`, `test_frontier_craft.py::test_emil_motion_curves_monotonic_and_distinct`.
- **5.16** *(stage, covers part)* — Patrik's current boundary is that a farther move gets more time: about 0.45 s for 120 px and 1.8 s for 1,000 px at 1080p (p57, p68). Narration still sets the arrival.
  - *Where:* `stage.travel_time`, `stage.travel_start`, `stage._stage_base`, `pictures/figure.py` `_events`: log-linear duration through both picks, clamped outside them. A short cue window compresses the move; it does not advance a reveal or delay speech. Test: `test_motion.py::test_duration_follows_distance_and_compresses_to_a_cue_without_early_presence`.
- **5.17** *(none — open)* — The route remains open: Patrik picked straight for the diagonal move in p55 and curved for the long level move in p66. Neither is a general preference yet.
  - *Why not:* The two moments do not confirm one route. Existing arcs in `stage.place` and `pictures/figure.py` `_arc` stay unchanged.

## 6. Real and concrete, in the order a mind needs

- **6.1** *(plan)* — What is shown is real where you can read it: real code, real titles and names, a record shown as the window it lives in.
  - *Say:* Show real content wherever the viewer can read it: real code, real titles and names, and real software work as the window it lives in (a W record), because real material teaches concretely.
- **6.2** *(plan)* — Real wins over clean: real code with more marks beats three clean boxes.
  - *Say:* Real content wins over clean boxes: prefer real code or a real window even with more marks over simplified boxes, because readable reality builds real intuition.
- **6.3** *(plan)* — The concept comes before the detail, carried by one small, true worked example in which every step does visible work.
  - *Say:* Put the concept before the detail, carried by one small, true worked example whose every step does visible work, so details land inside an idea the viewer already grasps.
- **6.4** *(plan)* — The whole before its parts.
  - *Say:* Show the whole before its parts so the viewer sees where each piece belongs before zooming in.
- **6.5** *(plan, also chapter)* — A cost is felt at its true size: sit through the slow way long enough to want the fast one.
  - *Say (`plan`):* Let a cost be felt at its true size: when the mechanism speeds up a slow search or scan, give the unindexed or brute-force path its own beat on the actual source data rather than only a big number beside the fast result.
  - *Say (`chapter`):* When the film contrasts a fast mechanism with a slow scan, spend a beat stepping through several concrete misses on the raw source before reaching the target — showing why the scan cannot stop early — instead of flashing a whole batch at once or relying on a large count label alone.
- **6.6** *(plan)* — A general claim shows its real, named instances.
  - *Say:* Back every general claim with real, named instances so the idea stays concrete.
- **6.7** *(none)* — A real product appears with its real mascot or icon.
  - *Why not:* No mascot or icon asset library exists, `<image>` is disallowed in diagrams (`figure.ALLOWED`), and cast drawings use geometric primitives only.
- **6.8** *(chapter)* — An invented value is called supposed in the narration, never tagged "simulated" on screen.
  - *Say:* Call any invented value supposed in the narration, and never tag it "simulated" on screen, so the picture stays clean while the viewer knows it is invented.
- **6.9** *(plan, also chapter)* — The subject is taught the way its best teachers and standard textbooks teach it: their worked example, order and terms, unless this audience needs another; a quick film draws on what is known, and a polish looks the sources up and names them.
  - *Say (`plan`):* Start from how standard textbooks and the best teachers explain this mechanism — their worked example, order, terms and usual mistake — unless the request asks otherwise, because canonical teaching builds on proven intuition. Name a real product's internals (how Python's dict, Postgres or Kafka does it) only when the request asks about that product; otherwise teach the mechanism in general, because a wrong claim about a real system is worse than none.
  - *Say (`chapter`):* Name a real product's internals (such as how Python's dict, Postgres or Kafka does it) only when the request asks about that product; otherwise teach the mechanism in general, because a wrong claim about a real system is worse than none.

## 7. Everything on screen means something

- **7.1** *(plan)* — Clean beats busy: fewer boxes, nothing the sentence does not need.
  - *Say:* Clean beats busy: use fewer boxes and include nothing a sentence does not need, so attention stays on the idea.
- **7.2** *(plan)* — Few numbers.
  - *Say:* Use few numbers, keeping only the ones the film actually says and shows, so digits never crowd the picture.
- **7.3** *(figure)* — The ground is flat unless marks on it measure something: a coordinate plane gets its grid, a diagram gets no engineering paper.
  - *Say:* Keep the ground flat unless marks on it measure something: draw a grid on a coordinate plane, never decorative engineering paper on a diagram.
- **7.4** *(drawing)* — Colour is a code: one meaning per colour for the whole film, and red for what is missing or has failed.
  - *Say:* Use colour as a code with one meaning per colour for the whole film; reserve warn strictly for what is wrong, missing or failed (a broken link, an error, an alarm), never for "this one", which is accent.
- **7.5** *(drawing)* — No decoration round the subject.
  - *Say:* Add no decoration round the subject so every mark on screen means something.
- **7.6** *(stage, covers part, also figure)* — A picture needs no title above it, and a title card carries no page number.
  - *Where:* `stage._frame_base` draws no title banner above stage pictures and `story.parse_chapter` / `pictures/figure.py` (`_card`) draw title cards with no page number, but nothing stops a diagram SVG from drawing a title banner above itself. Test: no test.
  - *Say (`figure`):* Omit any title banner above the diagram so the picture stands alone.
- **7.7** *(chapter)* — Words on screen are plain words: no symbols standing for words, and a step in a system is said in words; notation stays when the film is about the maths itself.
  - *Say:* Keep on-screen words plain — no symbols standing for words, and say each step in a system in words; keep mathematical notation only when the film is about the maths itself.
- **7.8** *(plan, also drawing)* — A plain picture for a plain subject.
  - *Say (`plan`):* Keep the picture plain for a plain subject: choose straightforward, matter-of-fact visuals rather than poetic or ornate metaphors.
  - *Say (`drawing`):* Keep the drawing plain for a plain subject: use straightforward geometry rather than ornate or poetic styling.
- **7.9** *(drawing)* — What does mean something may be rich: to clarify, add detail.
  - *Say:* Detail that carries meaning may be rich — add visual detail whenever it clarifies the subject.

## 8. It looks made, and your films look like one set

- **8.1** *(stage, covers all)* — One ground for all films: flat, dark and neutral.
  - *Where:* `cast.GROUND = "night"`, `cast.look_line`, `cast.look`, `writers.look_named`. Tests: `test_cast.py::test_a_film_with_no_word_about_its_look_is_on_night_the_same_ground_for_every_title`, `test_cast.py::test_an_ordinary_word_in_a_request_is_no_ask_for_another_ground`, `test_writers.py::test_a_plan_keeps_a_look_only_where_the_request_asks_for_it`.
- **8.2** *(stage, covers all)* — A finished surface, clean vector or rendered; no marker sketches, stick figures or stock footage.
  - *Where:* Vector SVG via `cast.svg`, `screens.svg`, `pictures/figure.py`, and `film-raster`; `cast.DIRECTIONS["night"]` sets `wobble = 0.0`; `figure.ALLOWED` forbids `<image>`. Tests: `test_cast.py::test_svg_shifts_each_part_about_its_pivot_in_the_films_colours`, `test_frames.py::test_a_chapter_is_exact_constant_rate_and_the_same_every_time`, `test_figure.py::test_refuses_what_hides_or_skews_a_text_from_above_it_and_a_text_where_it_is_never_measured`.
- **8.3** *(stage, covers all)* — Type is quiet and large enough for a phone; a long line of code is broken rather than shrunk.
  - *Where:* Stage enforces the 48 px floor (`stage.FLOOR = 48`, `stage._legible`, `stage._code_size`, `stage._choose_code_cols`, `stage._wrap_code_line`, `stage._code_rows`, `stage._check_48px_layout`, `figure.parse(..., text_min=48)` with `figure.META_FLOOR = 28` for `fill="muted"` / `data-role="meta"` secondary annotations, `lint.too_small`), automatically wraps oversized code lines at whitespace/delimiter boundaries with hanging indent (and hard-break fallback) while keeping logical line numbers, typing, syntax colours and underlines intact, and refuses panels that still overflow vertically with `unreadable_text` rather than shrinking below the floor. Tests: `test_defaults.py::test_stage_emits_no_words_under_48_px_for_labels_values_and_numbers`, `test_defaults.py::test_stage_refuses_oversized_code_panel_at_48_px_and_accepts_short_code`, `test_defaults.py::test_stage_auto_wraps_long_code_lines_at_48_px_preserving_marks_tokens_and_overflow_refusal`, `test_defaults.py::test_figure_refuses_text_under_48_px_only_with_48_px_floor`, `test_frontier_craft.py::test_tiered_figure_typography_floor`, `test_legible.py::test_no_member_and_no_words_are_too_small_to_read`.
- **8.4** *(stage, covers all)* — No text cut by the frame's edge, and none cut short to fit a closer shot.
  - *Where:* `stage._read_close`, `stage._check_48px_layout`, `screens.grown`, `figure.parse` (`outside_canvas`), `lint.left_early`, `lint.unread`. Tests: `test_screens.py::test_a_settled_close_shot_cuts_no_word_of_its_window_at_the_frames_edge`, `test_screens.py::test_a_pointed_fields_text_is_whole_inside_its_field_and_the_frame_at_its_sentence`, `test_stage.py::test_a_view_never_cuts_a_member`, `test_defaults.py::test_stage_refuses_unlabelled_long_value_overflowing_frame_at_48_px`.
- **8.5** *(none)* — Overall craft and visual finish across the set of films.
  - *Why not:* Names the overall craft gap across the set of films rather than a concrete stage rule or single prompt instruction.
- **8.6** *(none)* — Things hang from a left margin with small labels beside them, like a page, over the same things centred.
  - *Why not:* Based on one still case of words and lost to the stage layout in a diagram clip; not built into `stage._layout`.
- **8.7** *(stage, covers part, also figure)* — Flat neutral dark surfaces, zero glows or gradients: separate raised dark panels with flat tonal steps (`surface`, `surface2`, `surface3`), calibrated `matte` ground with solid low-luminance semantic tints (`accent_fill`, `positive_fill`, `caution_fill`, `warn_fill`) and a single 1px `ring` border (dashed borders allowed for hidden states), never radial blobs, gradient fills, or solid saturated container strokes (18 Dec 2026).
  - *Where:* `cast.DIRECTIONS["matte"]` and `cast._surfaces` supply neutral dark surfaces (`surface`, `surface2`, `surface3`, `ring`), 4 semantic accents (`accent`, `positive`, `caution`, `warn`), and low-luminance tints (`accent_fill`, `positive_fill`, `caution_fill`, `warn_fill`); `figure.ALLOWED` refuses `<linearGradient>`, `<radialGradient>`, `<stop>`, and `<filter>`; `lint.figure_craft` flags solid saturated strokes on large filled containers while allowing explicit dashed borders. Tests: `test_frontier_craft.py::test_surface_tokens_and_gradient_refusal`, `test_frontier_craft.py::test_matte_look_palette_and_zero_hue_drift`, `test_frontier_craft.py::test_figure_craft_lint_flags_saturated_container_stroke`.
  - *Say (`figure`):* Use flat stepped surface tokens (`surface`, `surface2`, `surface3`) with a 1px `stroke="ring"` (or `*_fill` solid low-luminance semantic tints and dashed borders for hidden states); never gradients, glows, or solid saturated container borders.
- **8.8** *(stage, covers part, also figure)* — No pill-badge-itis and always derive nested corner radii: use open sentence-case labels with a small filled or hollow dot instead of rounded status capsules, and set nested radii smaller than their container (`inner_rx = outer_rx - padding`) (18 Dec 2026).
  - *Where:* `lint.figure_craft` flags small high-radius pill rects enclosing short text and nested rounded rects whose `inner_rx >= outer_rx`. Test: `test_frontier_craft.py::test_figure_craft_lint_flags_pill_badges_and_nested_radii`.
  - *Say (`figure`):* Use open sentence-case labels with a small filled or hollow circle dot instead of rounded status pills, and derive nested corner radii (`inner_rx < outer_rx`).
- **8.9** *(stage, covers all)* — No left-edge colored accent strips on cards or rows (18 Dec 2026).
  - *Where:* `figure._check_left_accent_strips` refuses narrow vertical saturated rects aligned to a card's left edge. Test: `test_frontier_craft.py::test_figure_refuses_left_edge_accent_strip`.
- **8.10** *(stage, covers all)* — No middot (` · `) or em-dash (`—`) UI separator tics in diagram labels; separate metadata with whitespace, column alignment, or commas (18 Dec 2026).
  - *Where:* `figure._node` refuses spaced ` · ` and `—` in SVG `<text>` nodes while keeping unspaced math dot products (`query·A`). Test: `test_frontier_craft.py::test_figure_refuses_slop_separators_and_allows_dot_product`.
