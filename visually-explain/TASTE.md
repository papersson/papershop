# Taste

Generated from `taste.toml` by `script/taste`. Do not edit by hand.

## 1. Lead the eye

- **1.1** *(stage)* — One thing is lit and the rest is dimmed, still there; what led to this point is stepped back and never cleared away to make room.
  - *Where:* `stage._stage_base` (`lights` at `1.0` / `look.quiet`), `stage._member`, `stage._screen`, `stage._code`, `pictures/figure.py` (`tracks`, `moment`). Tests: `test_stage.py::test_a_named_member_is_on_stage_and_lit_when_its_change_lands`, `test_stage.py::test_others_go_quiet`, `test_ways.py::test_strong_holds_words_at_a_sixth_and_leaves_the_drawing_as_it_is`.
- **1.2** *(stage)* — The subject is large in the frame; size is not the signal inside a list, so one row is never made larger than its neighbours.
  - *Where:* `stage._layout` (`SAFE`, `FILL`, `MEMBER_MIN`), `lint.unfilled`, `lint.too_small`, `checked.fill`; `screens.svg` keeps uniform `FONT`/`ROW` height and `stage._screen` never enlarges a lit row. Tests: `test_stage.py::test_one_member_alone_is_large_and_centred`, `test_legible.py::test_the_group_on_stage_fills_the_frame_on_every_sentence` (no test directly pins uniform list-row height under lighting).
- **1.3** *(stage)* — One change at a time, and text too arrives one piece at a time.
  - *Where:* `story.parse_chapter` (`MOST_CHANGES = 2`), `stage._pieces`, `stage._type`, `stage._screen` (`TYPE_FIELD`), `pictures/figure.py` (`Write`). Tests: `test_story.py::test_refuses_a_third_change`, `test_legible.py::test_pieces_arrive_one_at_a_time_each_with_its_word`, `test_stage.py::test_one_key_per_typed_character_on_its_frame`, `test_screens.py::test_the_window_shows_its_real_labels_and_what_was_typed`.
- **1.4** *(plan)* — Leading the eye wins over real content.
  - *Say:* Leading the eye wins over real content: drop window titles, fields or rows that blur what is lit, because clear focus teaches better than completeness.
- **1.5** *(stage)* — There are many ways to light a thing and many ways to fade the rest, and a film picks from the collection of good ones.
  - *Where:* `story.WAYS`, `story.Plan.ways`, `cast.Look.ways`, `make.make(..., ways=...)` (`strong`, `underline` on the `E` line). Tests: `test_ways.py::test_the_parser_reads_the_ways_refuses_an_unknown_one_and_writes_them_back`, `test_ways.py::test_make_keeps_the_ways_through_redo_and_render`.
- **1.6** *(stage)* — The light goes on the thing itself, or on a thin line attached to it: an underline for words, a close ring hugging a drawn part; nothing loose is added round or behind it.
  - *Where:* `stage._member`, `stage._screen`, `stage._code`, `stage._underline`, `stage._label_line` (`RING`, `SCREEN_RING`, `_underline`). Tests: `test_ways.py::test_underline_draws_under_the_marked_code_line_and_no_ring_anywhere`, `test_ways.py::test_every_point_is_marked_text_by_its_underline_and_the_rest_by_the_stage_ring`.
- **1.7** *(stage)* — Words the sentence is not about are pushed far back; drawn things keep their strength.
  - *Where:* `stage._held` (`STRONG_TEXT = 1/6` on `<text>` only, drawings stay at `look.quiet`), `stage.veils` (`STRONG_FILL = 1/3`), `stage._code`. Tests: `test_ways.py::test_strong_holds_words_at_a_sixth_and_leaves_the_drawing_as_it_is`, `test_ways.py::test_a_pointed_field_on_a_dark_ground_is_at_full_strength_and_the_rest_of_its_window_held_back`.
- **1.8** *(stage)* — Motion that leads the eye happens once, quickly, where the thing is.
  - *Where:* `stage.FOCUS`, `stage.FADE`, `stage.UNDERLINE` (all `0.35` s), `stage.ease`, `stage.light`, `stage._drawn`; single in-place transition with no looping or sliding pointer. Test: `test_ways.py::test_underline_draws_under_the_marked_code_line_and_no_ring_anywhere` (no test directly pins the 0.35 s cap).

## 2. Words and picture stay in sync

- **2.1** *(stage)* — The picture lives exactly as long as its sentence: nothing stays on screen after the narration has moved on.
  - *Where:* `stage._stage_base` (ends `points`/`marks` at `spans[k][1] + FADE`, removes members via `leave`/`beat_out`, syncs cues to `@word`), `sync.unshown_value`, `sync.named_offscreen`, `lint.late`, `checked.late`. Tests: `test_stage.py::test_nothing_outlives_the_beat_that_last_names_it`, `test_stage.py::test_a_point_lights_its_member_until_its_sentence_ends`, `test_stage.py::test_each_change_lands_on_its_word`, `test_sync.py::test_make_and_redo_refuse_unshown_value_and_accept_repaired_answer`, `test_sync.py::test_make_refuses_named_offscreen_and_accepts_name_written_on_visible_part`.
- **2.2** *(stage)* — A number or a name is written on the thing it belongs to.
  - *Where:* `stage._member`, `stage._label_words`, `stage._part_value_placements`, `stage._part_box`, `stage._said`, `cast.svg`, `screens.svg`. Tests: `test_stage.py::test_a_labelled_member_shows_its_value_in_its_label_never_on_a_pill`, `test_legible.py::test_a_labelled_member_shows_its_name_inside_itself_large_enough_to_read`, `test_sync.py::test_vector_search_score_inside_pill_and_nothing_under_card`.
- **2.3** *(stage)* — No narration printed on screen, no burned-in subtitles.
  - *Where:* `stage._frame_base` and `pictures/figure.py` never render narration or subtitles; `story.MOST_VALUE = 14` caps drawn values. Test: no test (`test_story.py::test_refuses_a_value_over_14_characters` covers the 14-character value cap).
- **2.4** *(stage)* — Sound follows what is seen: key sounds on typed code, no whoosh on an abstraction.
  - *Where:* `stage._type` records key timestamps only on typed characters; `sound.track` and `sound.key` stay silent everywhere else. Tests: `test_stage.py::test_one_key_per_typed_character_on_its_frame`, `test_sound.py::test_the_effects_are_silent_away_from_the_keys`.
- **2.5** *(stage)* — When a voice is speaking, there is no separate line of words beside the picture: it pulls the eye away from the picture.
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
- **3.8** *(stage)* — An unhurried voice: the words a chapter holds follow the voice, and the voice is not sped up.
  - *Where:* `words.ELEVEN_PRESETS` (123-144 wpm at `speed=1.0`), `words.SPEED = 0.95`, `story.word_limits(pace)`, `lint.chapter_words`, `checked.length`. Tests: `test_voice.py::test_writer_limits_spuds_prompt_and_checked_length_agreement`, `test_voice.py::test_presets_are_complete_and_carry_pace`.

## 4. Let it breathe

- **4.1** *(stage)* — Time: a pause after a point that matters, and changes taken slowly.
  - *Where:* `stage._times` (`GAP = 0.6`, `REST = 1.6`, `HOLD = 1.8`), `stage.POSE`/`MOVE`/`CAMERA`, `story.BEATS`/`MOST_BEAT`, `checked.rests`, `lint.busy`. Tests: `test_stage.py::test_time_rests_and_seams`, `test_checked.py::test_the_checked_rules_catch_the_faults_and_pass_the_fixtures`.
- **4.2** *(stage)* — Space: wide margins and empty ground round the subject.
  - *Where:* `stage.SAFE = (0.88, 0.84)`, `stage._layout`, `stage._arrange` (`GUTTER`). Tests: `test_stage.py::test_one_member_alone_is_large_and_centred`, `test_stage.py::test_a_close_shot_frames_its_whole_member_centred_and_cuts_nothing`.
- **4.3** *(stage)* — A turn in the film gets a title card: one bold title in empty space, with at most a small part label above it.
  - *Where:* `figure.card_text` (`CARD_FONT = 72`, `CARD_WORDS = 8`), `pictures/figure.py` (`_card`, `CARD_HOLD = 2.0`); optional small part label above the title is not built yet, and `chapter.md` does not expose `T` lines in first-draft making. Test: `test_figure.py::test_a_card_is_a_beat_of_silence_between_the_stages_own_rests`.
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
  - *Say:* Give each kind of thing its own distinct silhouette so the viewer can tell kinds apart without reading a label.
- **5.5** *(stage)* — Motion is smooth and keeps identity: things transform rather than being swapped like slides.
  - *Where:* `stage.ease`, `stage.place` (eased arcs), `stage.shifts` (pose morphs on one base drawing), `cast.parse_drawing` (all poses share one base drawing), `pictures/figure.py` (`_arc`, `_fold`). Tests: `test_stage.py::test_each_change_lands_on_its_word`, `test_cast.py::test_svg_shifts_each_part_about_its_pivot_in_the_films_colours`, `test_figure.py::test_a_figure_comes_and_goes_in_the_rest_between_beats_without_a_jump`.
- **5.6** *(chapter)* — When one thing asks and another replies, both directions are drawn: the reply comes back as an arrow, as the question went out.
  - *Say:* When one thing asks and another replies, show the reply coming back too so both directions of the exchange are visible.
- **5.7** *(plan, also drawing, figure — for now)* — Diagrams, not characters: the picture is drawn the way a lecturer draws on a board — boxes, arrows, labels and the structure itself, plain on purpose; no characters and no objects standing beside the idea (a tag, a grinder, a pointing hand). Clean vector on the dark ground, not a sketched marker look; a familiar thing keeps its familiar shape where that shape is the idea.
  - *Say (`plan`):* Draw diagrams the way a lecturer draws on a board: boxes, arrows, labels and the structure itself, plain on purpose. Never invent characters or objects standing beside the idea (a tag, a grinder, a pointing hand); keep a familiar shape only where that shape is the idea, otherwise make it a plain labelled box (say "plain labelled box" in its description).
  - *Say (`drawing`):* Draw diagrams the way a lecturer draws on a board: boxes, arrows, labels and the structure itself, plain on purpose, in clean vector on the dark ground (not a sketched marker look), with no characters or objects standing beside the idea. For a plain labelled box, draw an empty closed rect large enough for its words at 48 px, straight lines, plain arrowheads, no decoration, and any pointer as a plain arrow.
  - *Say (`figure`):* Draw diagrams the way a lecturer draws on a board: boxes, arrows, labels and the structure itself, plain on purpose, in clean vector on the dark ground (not a sketched marker look). Never add characters or objects standing beside the idea; keep a familiar shape only where that shape is the idea.

## 6. Real and concrete, in the order a mind needs

- **6.1** *(plan)* — What is shown is real where you can read it: real code, real titles and names, a record shown as the window it lives in.
  - *Say:* Show real content wherever the viewer can read it: real code, real titles and names, and real software work as the window it lives in (a W record), because real material teaches concretely.
- **6.2** *(plan)* — Real wins over clean: real code with more marks beats three clean boxes.
  - *Say:* Real content wins over clean boxes: prefer real code or a real window even with more marks over simplified boxes, because readable reality builds real intuition.
- **6.3** *(plan)* — The concept comes before the detail, carried by one small, true worked example in which every step does visible work.
  - *Say:* Put the concept before the detail, carried by one small, true worked example whose every step does visible work, so details land inside an idea the viewer already grasps.
- **6.4** *(plan)* — The whole before its parts.
  - *Say:* Show the whole before its parts so the viewer sees where each piece belongs before zooming in.
- **6.5** *(plan)* — A cost is felt at its true size: sit through the slow way long enough to want the fast one.
  - *Say:* Let a cost be felt at its true size: where the mechanism speeds work up, let the slow way run long enough for the viewer to want the fast one.
- **6.6** *(plan)* — A general claim shows its real, named instances.
  - *Say:* Back every general claim with real, named instances so the idea stays concrete.
- **6.7** *(none)* — A real product appears with its real mascot or icon.
  - *Why not:* No mascot or icon asset library exists, `<image>` is disallowed in diagrams (`figure.ALLOWED`), and cast drawings use geometric primitives only.
- **6.8** *(chapter)* — An invented value is called supposed in the narration, never tagged "simulated" on screen.
  - *Say:* Call any invented value supposed in the narration, and never tag it "simulated" on screen, so the picture stays clean while the viewer knows it is invented.
- **6.9** *(plan)* — The subject is taught the way its best teachers and standard textbooks teach it: their worked example, order and terms, unless this audience needs another; a quick film draws on what is known, and a polish looks the sources up and names them.
  - *Say:* Start from how standard textbooks and the best teachers explain this mechanism — their worked example, order, terms and usual mistake — unless the request asks otherwise, because canonical teaching builds on proven intuition.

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
- **7.6** *(stage)* — A picture needs no title above it, and a title card carries no page number.
  - *Where:* `stage._frame_base` draws no title banner above stage pictures; `figure.card_text` and `pictures/figure.py` (`_card`) draw a title card as one plain title with no page number. Test: no test.
- **7.7** *(chapter)* — Words on screen are plain words: no symbols standing for words, and a step in a system is said in words; notation stays when the film is about the maths itself.
  - *Say:* Keep on-screen words plain — no symbols standing for words, and say each step in a system in words; keep mathematical notation only when the film is about the maths itself.
- **7.8** *(plan, also drawing)* — A plain picture for a plain subject.
  - *Say (`plan`):* Keep the picture plain for a plain subject: choose straightforward, matter-of-fact visuals rather than poetic or ornate metaphors.
  - *Say (`drawing`):* Keep the drawing plain for a plain subject: use straightforward geometry rather than ornate or poetic styling.
- **7.9** *(drawing)* — What does mean something may be rich: to clarify, add detail.
  - *Say:* Detail that carries meaning may be rich — add visual detail whenever it clarifies the subject.

## 8. It looks made, and your films look like one set

- **8.1** *(stage)* — One ground for all films: flat, dark and neutral.
  - *Where:* `cast.GROUND = "night"`, `cast.look_line`, `cast.look`, `writers.look_named`. Tests: `test_cast.py::test_a_film_with_no_word_about_its_look_is_on_night_the_same_ground_for_every_title`, `test_cast.py::test_an_ordinary_word_in_a_request_is_no_ask_for_another_ground`, `test_writers.py::test_a_plan_keeps_a_look_only_where_the_request_asks_for_it`.
- **8.2** *(stage)* — A finished surface, clean vector or rendered; no marker sketches, stick figures or stock footage.
  - *Where:* Vector SVG via `cast.svg`, `screens.svg`, `pictures/figure.py`, and `film-raster`; `cast.DIRECTIONS["night"]` sets `wobble = 0.0`; `figure.ALLOWED` forbids `<image>`. Tests: `test_cast.py::test_svg_shifts_each_part_about_its_pivot_in_the_films_colours`, `test_frames.py::test_a_chapter_is_exact_constant_rate_and_the_same_every_time`, `test_figure.py::test_refuses_what_hides_or_skews_a_text_from_above_it_and_a_text_where_it_is_never_measured`.
- **8.3** *(stage)* — Type is quiet and large enough for a phone; a long line of code is broken rather than shrunk.
  - *Where:* `stage.FLOOR = 48`, `stage._legible`, `stage._code_size`, `stage._check_48px_layout`, `figure.parse(..., text_min=48)`, `lint.too_small`; oversized code blocks are refused with `unreadable_text` rather than shrunk below the floor. Tests: `test_defaults.py::test_stage_emits_no_words_under_48_px_for_labels_values_and_numbers`, `test_defaults.py::test_stage_refuses_oversized_code_panel_at_48_px_and_accepts_short_code`, `test_defaults.py::test_figure_refuses_text_under_48_px_only_with_48_px_floor`, `test_legible.py::test_no_member_and_no_words_are_too_small_to_read`.
- **8.4** *(stage)* — No text cut by the frame's edge, and none cut short to fit a closer shot.
  - *Where:* `stage._read_close`, `stage._check_48px_layout`, `screens.grown`, `figure.parse` (`outside_canvas`), `lint.cut_short`, `checked.close`. Tests: `test_screens.py::test_a_settled_close_shot_cuts_no_word_of_its_window_at_the_frames_edge`, `test_screens.py::test_a_pointed_fields_text_is_whole_inside_its_field_and_the_frame_at_its_sentence`, `test_stage.py::test_a_view_never_cuts_a_member`, `test_defaults.py::test_stage_refuses_unlabelled_long_value_overflowing_frame_at_48_px`.
- **8.5** *(none)* — Overall craft and visual finish across the set of films.
  - *Why not:* Names the overall craft gap across the set of films rather than a concrete stage rule or single prompt instruction.
- **8.6** *(none)* — Things hang from a left margin with small labels beside them, like a page, over the same things centred.
  - *Why not:* Based on one still case of words and lost to the stage layout in a diagram clip; not built into `stage._layout`.
