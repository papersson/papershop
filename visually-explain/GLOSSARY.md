# Glossary

Generated from `glossary.toml` by `script/glossary`. Do not edit by hand.

## The film and its source

A film begins as source, and the making turns it into frames and sound.

- **film** — A film is the delivered whole: ordered chapters joined with frames and sound under one voice and one look.
- **source** — The source is the plan, the chapters and the drawings together, kept as text files before anything is timed or rendered. *Replaces: story (the texts together).*
- **making** — The making is the process that turns source into a film.
- **request** — The request is the viewer's one-sentence prompt stating what the film should explain.
- **audience** — The audience is an optional one-sentence description of who watches the film and what they already know, passed to the plan and chapter writers.

## The plan and its lines

The plan is written first so every chapter of a film starts from the same shared lines.

- **plan** — The plan is the text that fixes what every chapter shares before any chapter is written: the title, the mechanism, the worked example, the look, the cast and the chapter plans.
- **mechanism** — The mechanism is the one sentence in the plan that states how the subject works across the whole film. *Replaces: rule (for the plan's R line).*
- **worked example** — A worked example is the line in the plan that works out one small concrete case with every value computed. *Replaces: example (for the plan's X line).*
- **chapter plan** — A chapter plan is the one H line in the plan that fixes a chapter's point, the terms it owns, and how it opens and closes. *Replaces: head, Head.*
- **ground** — The ground is the surface all pictures of one film are drawn on, from which the look starts. *Replaces: paper (as background colour token), background.*
- **look** — The look is the film's shared colours, line and type, set once in the plan. *Replaces: manner (drawing style), hand (drawing style).*
- **signal choice** — A signal choice specifies the mark to use.

## The script

Each chapter is written as beats of sentences and directions, in order with no times yet.

- **chapter** — A chapter is one minute of the film as text, from one writer: three to five beats.
- **beat** — A beat is a run of sentences on one idea, ending in a pause.
- **title card** — A title card is one silent line of type, alone on the ground, between two beats. *Replaces: card (divider between beats).*
- **sentence** — A sentence is one line of words to be spoken, at most twenty-four words, written in order without times.
- **term** — A term is a word of the subject that the film teaches, owned by one chapter and introduced by one sentence. *Replaces: key term, star mark.*
- **direction** — A direction is a line under a sentence that says what happens on screen, with no time yet. *Replaces: change (for the written line), Change (parsed class), stage direction, stage directions, > line.*
- **cue** — A cue is the word of its sentence that a direction lands on. *Replaces: Change.word, synch point, the word it lands on.*

## The cast and diagrams

The plan declares cast members for the stage and diagrams that take the whole frame for a beat.

- **cast** — The cast is all members the plan declares for the stage: drawings of objects, windows and code blocks, never people or faces. *Replaces: drawn characters (plan prompt).*
- **member** — A member is one thing the plan declares for the stage, drawn or typeset, under a name every chapter shares.
- **drawing** — A drawing is a member drawn once in named parts that turn on pivots, together with its poses.
- **code block** — A code block is a member declared with a programming language and numbered source lines that directions can type or mark.
- **window** — A window is a member depicting an application window, typeset from its declared content and application colours. *Replaces: screen (for an application window), Screen.*
- **diagram** — A diagram is one visual picture drawn to take the whole frame for a beat, with named parts. *Replaces: figure, Figure.*
- **part** — A part is a named component of a drawing, window or diagram that a direction can address. *Replaces: dock, seat, host.*
- **pose** — A pose is a named configuration of a drawing's parts, including their positions, rotations, sizes, visibility and colours.
- **standing name** — A standing name is the first quoted phrase in a cast member's plan line, shown in its drawing's label from its first frame while any written value sits beside it rather than replacing it.

## Speech and timing

Once a writer drafts the sentences, the voice turns each sentence into spoken, and timing produces timed cues and timed directions.

- **writer** — A writer is a language model asked for one text: the plan, one chapter or one drawing. *Replaces: drawer.*
- **voice** — The voice turns a written sentence into spoken: its sound, and the time each word starts. *Replaces: words (speech module).*
- **spoken** — Spoken is a sentence once turned into audio, carrying the start and end second of each word.
- **timed cue** — A timed cue is the instant that cue word is spoken.
- **timed direction** — A timed direction is what a direction becomes once it has a start and end second on screen. *Replaces: Event, landing.*
- **pause** — A pause is a stretch with no voice, short after a sentence and longer after a beat. *Replaces: rest (silence), gap, breath (silence), GAP, REST, BREATH.*
- **hold** — A hold is a stretch where the picture is kept still while the voice may speak.
- **language model** — A language model is the LLM called behind a writer, QC, the listener, or a judge; always written as language model, never a bare model. *Replaces: model (for an LLM).*

## Stage, timeline and sound

In time, instances stand on the stage, one subject is lit while the rest is dimmed, and the timeline renders into frames and sound.

- **stage** — The stage is the place the cast stands, where code decides every position, size and time. *Replaces: pictures (package), whole stage.*
- **instance** — An instance is a member on screen, with a time, position and state of its own. *Replaces: Actor, standing, second instance.*
- **lit** — Lit is the state of what a sentence is about, shown at full strength while it is said.
- **dimmed** — Dimmed is the state of everything else on screen while a sentence's subject is lit, still visible and weaker. *Replaces: quiet (opacity), held back, HELD, stepped back, pushed back, set back, faded (as a state), darkened, veiled, veil, data-quiet.*
- **signal** — A signal is the mark on screen, specified by a signal choice and carried by a lit thing. *Replaces: way, ways, strong (signal option).*
- **camera** — The camera determines which region or regions of the stage fill the frame at a given time.
- **timeline** — A timeline is a chapter with every second filled in: when each word is spoken and when each timed direction starts and ends. *Replaces: Seen, figure.seam.*
- **frame** — A frame is one of the thirty pictures of a second, drawn from the timeline.
- **sound** — Sound is what is heard with the frames: the spoken sentences and key clicks mixed for a whole chapter at one loudness.
- **guest** — A guest is an instance that has moved to rest on a part of another member on the stage, centred on that part and clear of every member other than its host.
- **host** — A host is the member on the stage whose part one or more guest instances rest on.

## Checks and findings

Checks inspect the text and the timeline, reporting faults as refusals or findings.

- **check** — A check is one programmed test, run by code with no language model, that inspects a film's text or timeline for one fault. *Replaces: rule (for a check).*
- **fault** — A fault is a named defect that a check reports on a film's text or timeline.
- **refusal** — A refusal is a fault found in the text, naming the offending line and stopping the making there.
- **finding** — A finding is a fault found in the timeline, naming the moment and reported without stopping the making.
- **lint only** — Lint only marks a finding reported by film lint for inspection without refusing the chapter during making and without changing film lint's exit status.
- **QC** — QC is the inspecting pass on a rendered chapter, where a language model reads labelled frame sheets for concrete faults of fact, legibility and timing, never taste. *Replaces: look (as the inspecting pass), looker.*
- **listener** — The listener is QC's optional pass that watches a chapter's rendered video with its sound, reporting spoken faults alongside visual ones.
- **QC report** — A QC report is the record of one QC pass on a chapter: its round, checker, duration, faults, clean sentences, notes sent, whether the round was kept, and any error. *Replaces: Check (for a QC pass record).*
- **fault (QC)** — A QC fault is one concrete defect of fact, legibility, timing or speech that QC or the listener reports on a rendered chapter, carrying a sentence, time, category, certainty and fix note.
- **sure** — Sure is a QC fault's higher certainty level, used only when the supplied frames or audible passage directly show the fault and a concrete harm to understanding.
- **likely** — Likely is a QC fault's lower certainty level, used when a QC fault depends on an inferred transition, an unsampled interval or an uncertain reading; likely faults are reported but never trigger a rewrite round.
- **round** — A round in QC is one bounded cycle of inspecting a rendered chapter, sending up to three sure faults as notes to a writer, re-rendering, and running QC again to decide whether to keep the rewrite.
- **outside looker** — An outside looker is an independent reader outside the tool that watches a finished film (as frame sheets or video with sound) to count sure and likely faults without knowing how the film was made.

## Scorecards, judges and contexts

Findings and qualities collect under eight principles on a scorecard, while a judge compares two versions of a film and returns a verdict.

- **principle** — A principle is one of the owner's eight taste headings under which findings and qualities are grouped on a scorecard. *Replaces: dimension.*
- **quality** — A quality is a named craft property describing what makes a film good, paired with a named mistake.
- **scorecard** — A scorecard groups a film's findings and measured quantities under eight principles, with notes on what those measurements do not judge. *Replaces: score card, card (scorecard).*
- **judge** — A judge is a language model shown two versions of a film to pick the better one, allowed to decide only while it agrees with the owner's own picks.
- **verdict** — A verdict is the answer a judge returns after comparing two versions of a film.
- **judging** — The judging is the third context, holding findings, scorecards, judges and verdicts, separate from the making and the film because it outlives any one build.
- **context** — A context is one of the three bounded domains of the tool: the making, the film and the judging.
- **baseline** — A baseline is a saved scorecard file against which later polishing runs are compared so measured numbers and shown counts do not drift.
- **pick** — A pick is one pairwise choice made by the user between two versions of a still or film, kept with its principle, sitting and certainty in picks.json.
- **blind set** — A blind set is a shuffled, unlabelled copy of pairs in both orders (set1 and set2), kept apart from its key so a judge is tested without position bias.
- **licence** — A licence is the hash-checked record stating which principles a judge has earned permission to decide after agreeing with the user's sure picks in both orders.

## Drawing and notation details

The finer elements inside a drawing, a diagram or a direction.

- **pivot** — A pivot is the point about which a drawing part rotates and at which an arriving instance is placed.
- **label area** — A label area is the rectangle reserved in a drawing for its displayed name.
- **value** — A value is the short text supplied by a direction for an instance or one of its parts to display.
- **place** — A place is a named, undrawn region specifying where a diagram part goes and how large it becomes.
- **home** — Home is an instance's placement in the current stage layout, or a diagram part's original placement, to which a move returns it.
- **numbered part** — A numbered part is a drawing part whose name ends in a number, on which the stage sets that number automatically.

## Timing, camera and build details

Timed beats and timed title cards, close views of the stage, diagnostic stills and cached pieces of a film.

- **timed beat** — A timed beat is a beat's interval in the film, derived from its sentences' times and the pauses between beats.
- **timed title card** — A timed title card records when a title card appears and disappears.
- **close view** — A close view shows an enlarged region of the stage.
- **still** — A still is a diagnostic image of a sentence's completed visual result, with its highlights preserved and later sentences' actions suppressed.
- **piece** — A piece is a cached unit of the finished film stored under what it was made from, so an edit remakes only what it touches. *Replaces: segment (encoded video piece), segments (encoded video pieces).*
- **sheet** — A sheet is a single full-frame diagnostic PNG showing a grid of labelled stills or sampled QC frames side by side.
- **kept speech** — Kept speech is a film folder's stored local voice audio and word times in kokoro_cache/, saved as 16-bit compressed files so later renders reproduce the exact same timings and frames on any CPU.
- **floor** — The floor is a film's recorded minimum type size in pixels at 1080p, written to floor.txt (48 for new films; absent means legacy 34) so stage layout, diagram checks and lint share one reading limit.
- **shortfall** — A shortfall is a beat where stage text could not fit at the 48 px floor after a writer's repair turn and was accepted between 34 px and 48 px without overlap or clipping, recorded in attempts.jsonl and reported by lint.
- **attempt** — An attempt is one writer call producing a draft plan, chapter or drawing, logged to attempts.jsonl with its refusals, tokens, duration and whether it was accepted and taken.
- **refused attempt** — A refused attempt is a writer attempt whose draft was rejected by parser, staging or sync checks and not accepted.
- **repair** — A repair is the writer's follow-up turn in the same conversation after a refusal, given the exact refusal message so it fixes only the fault and keeps the rest.
- **hedge** — A hedge is a second writer attempt started in parallel when the first writer has not finished within its expected time, with the first accepted answer taken.
- **give up** — Give up is the outcome when all writer attempts and repair turns for a plan or chapter are refused or time out, leaving no film rendered.
- **scoped note** — A scoped note is a revision note bound to a named run of sentences (`--sentence` or `--film-sentence`), spliced into the chapter so every other line stays byte-equal and unchanged speech and video pieces are reused.

## Stage direction verbs

These eight direction verbs act on the stage, and two of them also act inside a diagram.

- **pose direction** — A pose direction tells an instance to take a named pose.
- **light** — Light makes a member's part, or one or more diagram parts, lit: shown at full strength while the rest is dimmed. *Replaces: pointed at, .look (diagram verb), point (the verb, 5 to 6 December 2026).*
- **move** — Move sends an instance to another member, part or home, or shifts a diagram part to a place or home.
- **link** — Link connects two instances on the stage with a line.
- **exit** — Exit removes an instance from the stage.
- **type** — Type enters source lines into a code block on screen, with key clicks in the sound.
- **mark** — Mark highlights one numbered line already shown in a code block.
- **hold direction** — A hold direction requests no new visual action during its sentence.

## Diagram direction verbs

Six more direction verbs act only inside a diagram, followed by slowly and the full list of direction verbs.

- **show** — Show reveals a hidden part inside a diagram.
- **hide** — Hide removes a visible part from view inside a diagram.
- **dim** — Dim lowers a diagram part's visual strength while keeping it visible. *Replaces: .quiet (diagram verb).*
- **draw** — Draw traces a line or path inside a diagram into view along its stroke.
- **tint** — Tint changes the colour of a diagram part to another role in the look.
- **write** — Write replaces the text shown inside a diagram part.
- **slowly** — Slowly doubles a diagram direction's nominal duration, subject to move timing constraints, and has no effect on light.
- **direction verbs** — The fourteen direction verbs are pose, light, move, link, exit, type, mark, hold; in a diagram also show, hide, dim, draw, tint, write.

## The eight principles

In order from one to eight, the eight principles under which every quality and finding is grouped on a scorecard.

- **eye** — “Lead the eye” means the viewer's attention goes straight to the one thing the sentence is about while everything else does not compete for attention through unrelated movement or emphasis.
- **sync** — “Words and picture stay in sync” means what is shown and where it is labelled match what is spoken at that moment, with no spoken narration printed on screen.
- **narration** — “A person is talking to you” means the sentences sound like a person talking, fit the ear, and introduce every unfamiliar term before using it. *Replaces: voice (as a principle name).*
- **breath** — “Let it breathe” means the film gives the viewer pauses, unhurried motion and lasting on-screen facts so each idea can sink in.
- **picture** — “The picture is the explanation” means every idea gets a visual representation shaped and moving like the real subject, with objects keeping their identity.
- **real** — “Real and concrete, in the order a mind needs” means the film teaches through actual code, actual windows and one concrete worked example in learning order.
- **coherence** — “Everything on screen means something” means nothing stays on screen unless it teaches the subject. *Replaces: clean (as a principle name).*
- **palette** — “It looks made, and your films look like one set” means every frame is legible, cleanly laid out and true to the film's look. *Replaces: look (as a principle name).*

## Qualities: eye, sync and narration

Nine qualities under the first three principles—eye, sync and narration.

- **signaling** — A mark shows the eye where to look: the server that is answering lights up as it is named.
- **focus plus context** — The subject stays prominent while its surroundings remain visible and dimmed.
- **staging** — Each moment presents one idea so clearly that it can't be misread: only the query moves, and everything else holds still.
- **temporal contiguity** — Say it and show it at the same moment: the arrow leaves on the word “asks”, not a second later.
- **spatial contiguity** — A name or a number is written on the thing it belongs to: the address on the server, not in a table beside it.
- **redundancy principle** — Don't print the spoken narration on screen while it is being spoken: labels of a few words help, whole sentences hurt.
- **personalization principle** — Talk like one person to another, with “we” and “you”: “we try the next slot”, not “the next slot is tried”.
- **writing for the ear** — Sentences are made to be heard once: short, in the order a person would say them, with no lists read aloud.
- **introduce before use** — Name the parts before the explanation uses them: say what a resolver is before the query reaches it. *Replaces: pre-training (as this quality's name).*

## Qualities: pacing, pictures, examples and coherence

Seven qualities under principles four through seven—breath, picture, real and coherence.

- **segmenting** — The film presents short runs of sentences separated by pauses: the collision lands, a pause, then the fix.
- **transient information effect** — Spoken words are gone the moment they are said, so the visual picture has to hold what the viewer needs next: the first address stays written on its server.
- **apprehension principle** — The representation can be readily and accurately perceived and understood.
- **congruence principle** — The representation's structure and content correspond to the understanding the viewer should form.
- **object constancy** — A thing that persists stays the same thing through a change: the key slides into its slot, and no new key pops up there.
- **worked-example effect** — The worked-example effect is the learning advantage novices can gain from studying worked solutions rather than solving equivalent problems unaided.
- **coherence principle** — Leave out whatever doesn't teach, whether or not it is decorative: no decorative grid behind a diagram that measures nothing.

## Faults: attention and motion

Each fault below reports a problem with what is lit or moving on screen.

- **unread** — A part selected by light is not wholly visible at full strength for the required reading time. *Replaces: read (fault id).*
- **unsaid** — A member named in a sentence is left dimmed instead of lit.
- **movers** — Separated instances move in at least half the frames of a one-second interval while the camera holds and those instances occupy less than half the drawn area.
- **busy** — More than thirty percent of a chapter's spoken frames contain motion.
- **arrives** — An instance enters or moves into another while the camera moves, except for an entrance the camera is moving toward to reveal.
- **moving_under_close** — A member moves while the camera holds a close view. *Replaces: held (fault id).*
- **glide** — A member begins to glide during a spoken sentence while visible in a close view, unless already reported as moving_under_close.

## Faults: camera and timing

Each fault below reports a restless camera, a mistimed close view or timed direction, or a visual picture staying unchanged while the voice speaks.

- **double_move** — More than one camera shift happens within a single sentence. *Replaces: moves (fault id).*
- **swerve** — A camera shift changes course before settling.
- **out_and_back** — The camera pulls out and immediately returns to the same close view. *Replaces: back (fault id).*
- **late** — A timed direction's completed result is visible for less than half the interval from 30% to 95% through its spoken sentence.
- **early** — The camera sets off toward an instance too long before that instance begins to enter.
- **overrun** — A timed direction continues past the start of the next sentence.
- **cut_short** — A close view leaves its subject before the sentence finishes. *Replaces: close (fault id).*
- **frozen** — The visual picture stays unchanged for too long while the voice keeps speaking. *Replaces: still (fault id).*

## Faults: narration and pacing

Each fault below reports repeated wording, early terms, an unseen window, insufficient pauses or an overlong pause without visual change, or a film or chapter out of bounds in pace or length.

- **repeat** — Too high a proportion of eight-word sequences repeats wording used earlier in the film.
- **early_term** — A term owned by a chapter is displayed on screen before the sentence that introduces it. *Replaces: term (fault id).*
- **unseen** — A window used in directions is never shown whole and still in the film.
- **unpaused** — Pauses between sentences and beats are too few or too brief. *Replaces: rests (fault id).*
- **dead_air** — A pause with no visual change runs longer than the permitted duration. *Replaces: dead (fault id).*
- **too_fast** — Average speaking pace exceeds the permitted maximum. *Replaces: rate (fault id).*
- **rushed** — A fifteen-word run is spoken above the permitted pace, counting each intervening pause only up to a quarter second. *Replaces: stretch (fault id).*
- **wrong_length** — A film's duration or spoken word count falls below the minimum for its requested number of minutes. *Replaces: length (fault id).*
- **wrong_word_count** — A chapter's spoken word count falls outside its target range. *Replaces: words (fault id).*
- **spoken_letter** — A sentence narrates standalone single letters in a letter list or after letter, letters, spelled, or spell rather than writing the letter's number or naming the whole word (lint only).

## Faults: picture, layout and look

Each fault below reports an empty or unfilled frame, tiny or piled members, small window text, a drawing off the film's look, or a crowded or clashing diagram.

- **empty** — A frame is empty during speech.
- **crowded** — Too many unrelated previously revealed diagram parts are left lit at once.
- **tiny** — A stationary member at its own position falls below the minimum size, or text outside windows falls below the minimum text size.
- **small** — Window text falls below the minimum size while its sentence reads it.
- **piled** — Two or more members overlap on the stage.
- **unfilled** — The staged members occupy too little of the frame. *Replaces: fill (fault id).*
- **wrong_style** — A drawing's stroke or surface style does not match the film's look. *Replaces: manner (fault id).*
- **diagram_clash** — Structural or timing conflicts occur inside a diagram, such as overlapping show and hide directions; this bundles several faults to be split later. *Replaces: figure (fault id).*
- **unreadable_text** — Text on the stage or in a diagram is below the film's floor, overlaps other text, sits across an edge or gradient, lacks contrast, or leaves the frame.
- **small_subject** — The lit subject is narrower than the width floor and lower than the height floor across one or more consecutive sentences, so it reads small on a phone (lint only).

## Faults: visibility and word-picture sync

Each fault below reports a hidden or empty target on stage, or a mismatch between what a sentence says and what the picture shows.

- **lit_hidden_part** — A direction lights a drawing part that is hidden or absent at that moment on the staged timeline.
- **hidden_target** — A direction moves or links to a drawing part or member that is hidden or absent at that moment on the staged timeline.
- **lit_empty_label** — A direction lights a member's label part or an empty text container (bracket, pill, rounded box or tag) that holds no words at that moment.
- **unshown_value** — A sentence speaks a figure or spelled-out decimal that does not appear visibly on screen as an equivalent quantity during that sentence (refusal for written figures and spelled-out decimals; lint only for number words and single digits).
- **named_offscreen** — A sentence speaks a member's standing name while neither that member nor its name appears visibly on screen during that sentence.
- **shown_unnamed** — A standing-named member, a value-carrying hidden part, or a displayed value appears on screen before the narration first names it (lint only).
- **wordless_part** — A visible drawing or diagram part shaped to hold words never holds words or a value anywhere in the film (lint only).
- **wordless_label** — A drawing member whose drawing declares a label is visible for a whole sentence while its label shows no words (currently lint only).
- **lost_value** — In a later chapter, a drawing member's part that held a value when the previous chapter ended is empty when the member first appears while the chapter writes a value to at least one other part of it (controlled by LOST_VALUE_LINT_ONLY).
- **bare_sentence** — A sentence states a concrete number, quoted phrase, or action while holding the picture, reverting a visible member to its resting pose with no value, or repeating the previous sentence's pose or lit part with no value (lint only).
- **exit_only** — A sentence's only direction is an exit while the narration does not describe leaving, clearing, stepping aside, or a single-clause negated action over another visible member (controlled by STATED_REFUSALS).
- **unchanged_picture** — A sentence of six or more words after sentence 1 authors a non-hold direction whose staged frame state stays identical from start to end (controlled by STATED_REFUSALS).
- **unshown_arithmetic** — A sentence states an arithmetic calculation (requiring binary minus/plus and excluding ratio idioms like N times in M) with two or more numbers while missing a spoken number on screen, or shows only bare operands with no operator symbol or computed result (lint only; controlled by STATED_REFUSALS).
- **absent_member** — A sentence after chapter 1 sentence 1 refers to a declared cast member by a distinctive short standing-name token, unique cast id, numbered-part stem, or definite role phrase while neither that member nor its bare noun or standing words appear visibly on screen (lint only; controlled by STATED_REFUSALS).
- **step_without_motion** — A sentence uses an explicit one-at-a-time sequential-iteration phrase (such as one at a time, one by one, step by step, in turn, one behind the other, one after another, same steps, or for each X) while making fewer than two distinct substantive visual changes (controlled by STATED_REFUSALS).
- **unlit_numbered_part** — A sentence names a declared numbered part such as a slot or bucket number while no direction on that sentence targets it, targets a child part nested inside it, or sets a pose whose drawing uniquely accents or lifts it (lint only after false hits found on 9 Dec; sync.STATED_REFUSALS turns one on).
- **unchanged_answer** — A scoped note answer repeats the same narration words and directions as before once cue words are ignored, changing nothing on screen.
- **held_picture** — A sentence of six or more words keeps the exact same staged frame state from its start to its end while holding the picture or opening a chapter (lint only).
- **loose_step_word** — A sentence uses a loose sequence word (then, first, next, step) or static each-noun phrase while making fewer than two distinct substantive visual changes (lint only).

## Faults: QC categories

The six fault categories that QC and the listener report on a rendered chapter.

- **unshown** — QC fault: the sentence names or describes something the rendered picture does not show while it is spoken, or the picture shows something else. *Replaces: not_shown.*
- **wordless** — QC fault: a box, label or field in the rendered frame that should hold words stands empty. *Replaces: empty_words.*
- **unreadable** — QC fault: text or shapes in the rendered frame overlap, are cut off, or are too small to read on a phone.
- **mistimed** — QC fault: the rendered picture changes too early or too late for the spoken words, or contradicts them.
- **empty_frame** — QC fault: the subject is missing or so small in the rendered frame that the viewer cannot identify or follow what the sentence explains.
- **misspoken** — QC fault (listener only): a word in the chapter's video audio is mispronounced or wrongly stressed, a pause is odd, or a sentence is cut off. *Replaces: voice (as a QC fault category).*
