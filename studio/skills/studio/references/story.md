# Develop the story

Read `taste.md`. Start with the user's question and the viewer's assumed knowledge. Ask about
unknowns that would change the explanation, such as audience, length or a reference.

## Three kinds

Say which kind the request is, and record it with `studio kind VIDEO KIND` (or `studio new NAME
--kind KIND`). A film can move up a kind later without starting over; moving up only adds steps.

| | `overview`: a quick overview | `topic`: the director's own topic | `polished`: a polished film |
|---|---|---|---|
| Director's part | Watch the result | Plan the argument and example, hear the narration | Notes at checkpoints |
| Script | Written, not reviewed by the panel | Agreed before pictures | Locked before polishing |
| Cast and look | Reused from a house look (`studio new --from`) | Designed first | Designed first, from real options (`kodawari.md`) |
| Review | Scripted checks only | One review pass (`shoot.md`) | Hill climbing with blind panels (`polish.md`) |

A film is `polished` when it is the first of a series with a recurring world, cast or look, the
series' flagship, or the director asks for it; write the reason in the brief. A film without a
kind is a `topic`, or `polished` with `"kodawari": true`. Every kind keeps the cast, one place to
look, and word and picture in step.

Settle the argument and the example before anything is drawn. Settle the wording after a rough
read over rough pictures (the reel). Record the final voice last, and lock it before polishing.

Before drafting anything, run `/elicit:elicit` with the user's request and what you know of the
context as its arguments. Follow that skill yourself: its panel and rich brief are raw material,
not a second production plan. Save the panel and its brief in `research/elicit.md`, so the user
can see whose judgement shaped the video. These are model-derived principles, not consultations
with those people. Elicit does no research; verify its factual uncertainties during the story step.

The user's own words in the request win over both. `taste.md` wins wherever
it disagrees with the elicit brief, because the user's taste is the one thing the model cannot
know; elicit draws on what the model knows in general.

If elicit is absent from the available skills, use this short method; never ask for installation:
- Name four to six masters whose judgement this video needs, covering the subject's field,
  explanation, motion, sound, and someone who questions whether this is the right video.
- Say what each would insist on and why; names alone contribute nothing.
- Settle the real goal and audience, including what the viewer should be able to predict.
- Describe two to four memorable moments beat by beat in picture and sound, with breaths at their payoffs.
- Draw the line between delightful and tacky, and decide what to cut.
- Save this panel and raw material in `research/elicit.md`, labelled fallback, then write the brief.

Convert the raw material into a one-page story brief: ideas in textbook order, one example, the
hero moments and explicit omissions. Elicit reaches for more; this conversion cuts scope and never craft.
Keep the action, framing, sound and breathing room that make each retained moment work. For each
chapter, save just its described hero moment and relevant panel principles with their reasons in
`research/story/<clip>.md`. `studio shoot` includes that excerpt in its chapter job, never the whole
elicit brief. Show the short story draft quickly, with picture and sound beside each idea.

Create a video with `studio new NAME`. Write the one-page brief in `research/brief.md` in language
the user would use, keeping the small example and lecture order from `taste.md`. Set `video.json.target_minutes`
when there is an agreed length so the reel can compare its runtime with it. Level and tone are
sentences in the brief. An explicit request for comedy also calls for `taste/comic.md`.

```markdown
# Working title

We are making this for [viewer and prior knowledge]. We will explain [subject and useful insight].
The viewer starts with [current intuition] and leaves able to [explain or predict something].
We will explain it at [level] in about [length], with [tone].

Our ideas are [ideas in the canonical order the viewer needs them]. We will carry them
through [small toy example], using [few meaningful quantities].

Our subject is [abstract or physical]. Our visual language is [2D craft or a justified spatial view].
3D admission test: [the viewer needs to see ___, and the flat diagram hides it; or fails, use 2D].
Any metaphor is [none, or an exact mapping with limits; abstract metaphors stay flat and illustrated].
Our visual references are [the director's style in taste.md plus study references for abstract
subjects; Ciechanowski or Kurzgesagt for physical ones], particularly [typography, lines,
palette, composition, transformations or spatial relationships]. New visual world: [none, or where and why].
Our shots vary through [close-up, overview, comparison and changing layout, with reasons].

Our key points are [named ideas and the sentence after which each lands].
Our section ends are [sentences, rest lengths and the reset before the next section].
Our returns are [stop names; setups and where they return; the act-break recap; in a series,
what we carry in and hand on].

Our hero moments are:
- In [chapter], [action] becomes [visible result]. We see [framing and motion], hear [permitted tactile event or silence],
  while the voice adds [why, cost or failure]; after the payoff, hold still and silent for [1.5–3 s].
  Felt muted: [how a viewer with the sound off feels the mechanism work, or how the boards could let them].

Permitted sound events: [exact touches and named cues, or none]. Abstract operations stay silent.

Our terms are [each term as the field's real tools use it, and the tools checked]; the narration names
any simplification. Our whole path, said once: [what produces what, where it travels, what reads it].

We leave out [details], because [reason]. We need to verify [specific claims or uncertainties].

Story lock: [who agreed, when, and the agreed scope].
```

When the video presents finished work with a `STORY.md`, use its question, results, example and
vocabulary to draft the brief. Keep its facts tied to the same evidence.

Gather evidence for claims that need it. For a repository explanation, read the implementation
and record paths and revisions; run the small example when possible. For unfamiliar facts, use
primary sources. Keep source notes and reproducible helpers in `research/` and `sims/`, results in
`data/`. The script's Evidence table ties claims to their sources. Distinguish measured output,
inference and a deliberately simplified example.

Write the beats before filling the narration. Use this table in `SCRIPT.md`, one row per story
beat. Name key points and section ends in `Breath`, setups and returns in `Sets up or returns`,
and `—` elsewhere; chapter ids tell agents their rows.

| Chapter | Beat | Insight | Picture introduced | Action and sound | Breath | Voice adds | Sets up or returns | Exit state | Felt, muted |
|---|---|---|---|---|---|---|---|---|---|
| s1 | s1-open | An input selects a colour. | One large pixel and its input. | The input changes with a key click. | Key point: 2 s after s1_01. | Explain how the input selects it. | Returns in s3. | The viewer can predict a second input. | 2: the colour follows the input. |

`Felt, muted` scores each chapter's main idea from 0 (only the voice carries it) to 3 (a viewer
with the sound off can feel how it works), with the picture that does it. For the moments that
matter, build several versions (`studio variant`) and let blind judges choose (`studio blind`).

Plan flowing action inside each idea, then stillness and silence when it lands: 1.5–3 s after
key points and hero payoffs, 3–4 s between sections including a stage reset. Do not add a hold
after every small change or pad the runtime with unchanged pictures. Read `script.md`, then write
spoken paragraphs beneath `## Script` and `### 1. Chapter title`, revising them by ear as it describes. Each `> ` line is a narration paragraph. Add `*Screen:*`
notes with the picture, framing, sound and hero event; `s1_01` means the first sentence of chapter
one. A note without ids belongs to the paragraph above it. Use `[breath 2]` after a complete
sentence for a key point, or `[breath 3]` at a section end
with reset time in `narration.json` chapter_gap. `[pause 2]` and `[beat]` reserve ordinary silence;
`[predict 3]` reserves thinking time after a real question. Only breaths and predictions mark
intentional rests for pacing.

Draw rough frames in `boards/boards.json` so the user can judge the picture's scale and density.
The schema is in `kit.md`. Screen notes fill gaps, but a page of notes cannot show whether the
subject fills the frame. Make the main picture and each hero moment visible in the boards.

Run `studio reel VIDEO`. It synthesizes the real voice, builds the timeline and holds the boards
to it. Read the pacing report for runtime, chapter lengths, long unchanged pictures and missing
pictures. Boards are coarse; revise crowded sections and unjustified empty time rather than stretching
holds to reach the target duration. Start `studio desk VIDEO`,
give the user its local address and show the reel within minutes of the first draft.

Fill the terms line from real tools' documentation before the panel: a clear definition the
field uses differently still misleads.

Run `studio panel VIDEO` once during this story session; `studio shoot` refuses to start without it unless the film is an overview. Expert, viewer and editor each read the
brief and the script if present, in parallel and in an empty working folder. They ask about factual
claims, prerequisites and the shape of the explanation. The viewer also says, for each screen
note, what its order or grouping would wrongly teach, where a fix still costs one sentence. Their findings are saved together as
`research/reviews/panel-<n>.md`. Bring the useful questions and missing readings to the user.
A model viewer's
reaction is a diagnostic, and the real user's response settles the level and pace.

Revise the brief, beats, script and boards together from the user's response. Run the reel again
when the story changes; unchanged paragraphs reuse speech. Apply fact corrections or narrow the
claim. Let the user see disputed advice. The panel has one reading per role and makes no decision
about whether production may continue.

Ask for story lock when the user has seen the brief and reel and the open questions are clear.
Record their agreement in the brief. Then make the style frames below before proceeding to `shoot.md`.

## The example world, the cast and the plan

Before the shoot, store what every chapter must agree on as data, once. `data/world.json` holds
the example: its items and their text, its states and each chapter's step from one state to the
next (`kit.md`). Walk it with `studio world VIDEO`: every step starts where the last one left the
example and changes something. `data/cast.json` says what each cast member stands for, what it
must never stand for, and the module that draws it. `plan.json` may name, per sentence, the
subject, what it keeps, what enters and what leaves, using the owners of `c.own`. Write
the director's decisions in `research/decisions.md`, one line each; every review brief carries them.

## Style frames, before the shoot

Render three to five stills at final delivery resolution in the video’s real engine: the opening,
the hero moment of each part and the closing (a frame may serve two roles). Use the actual look,
typography, line weights, palette, composition and scale (plus materials and light for physical
subjects), not boards or a model sheet. Apply the hard 3D admission test in `taste.md`. Build shared geometry
and look helpers now so chapter agents can animate those same objects. Use `studio still` with
the final layout, or, for physical subjects that pass the test, final-quality Blender plates plus live labels. No new engine is needed.

Keep the PNGs and a short manifest at `research/style-frames/manifest.json`. Each `frames` entry
has `file` (video-relative PNG), `clip`, `t` (clip-local seconds) and `role`; also record `reference`,
`judgment` and `accepted_by`. Keep borrowed reference stills and their URLs in `research/` for
comparison only, never in the film. Arrange them side by side at comparable display sizes.
Use references of the same kind: study references for abstract subjects, Ciechanowski or
Kurzgesagt for physical ones. Judge typography, line weights, colour, composition and the planned
continuity of forms; for physical subjects also judge light, material and depth. Ask honestly:
are these beautiful and in the director's style, or a slide deck or a copy of the reference? A
kodawari film also judges them against its bible and runs the blind comparison in `kodawari.md`. If they look like a diagram tool, revise before shooting. Check the set for close-ups,
overviews, comparisons and changing layouts; a polished single view is not a film. Record changes and the reason for accepting the frames; honor prior delegation.

Write `research/sound.json` as a chapter-to-event-list mapping, for example
`{"s1": [], "s2": [{"cue": "s2-click", "event": "finger presses the run button"}]}`.
Only listed tactile events may have sound; omission means none. `studio shoot` includes these
lists and the matching style-frame paths in each job. Chapters are built to match the frames,
including their drawing style, typography, camera, palette and scale, and the existing cut review compares them.
