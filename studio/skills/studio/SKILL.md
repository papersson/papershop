---
name: studio
description: >
  Create and revise narrated explainer videos. Develop the story with the user, shoot chapters
  in parallel on one timeline, and review versions on a local desk with notes on sentences.
  Use for video creation, narration, rendering, desk feedback, publishing and Studio setup.
---

# Studio

Make the visuals the centerpiece: finished illustrations, continuous transformations and
full explanatory sentences. Get the film onto the desk quickly. The user develops the story with you and judges the video by watching it.

Use the absolute path to this folder as SKILL_ROOT. Run commands through `SKILL_ROOT/bin/studio`.
VIDEO is a folder containing `video.json`; new videos go under `$STUDIO_HOME/films` when that folder exists, else `$STUDIO_HOME`, default `~/studio`.
Run `studio preflight [VIDEO]` once before production. It reads prerequisites without installing
anything. If something is missing, use the setup guidance in `references/kit.md`.

## Develop the story, with the user

Read `references/taste.md`, `references/staging.md` and `references/story.md`. For an origins film, historical journey,
or a request to explain a modern system through its history, also read
[`references/origins.md`](references/origins.md). Its story order and reference selection take
precedence over the lecture defaults below. When `video.json` has `"kodawari": true` or the
user asks for kodawari or a film that is unmistakably theirs (new or existing), also read
[`references/kodawari.md`](references/kodawari.md): an opt-in process for a series' own world,
cast and look, ending in a bible the shoot obeys. Ask only what changes the story and cannot
be inferred. Otherwise default to a canonical undergraduate lecture with one small example and few numbers.
Three or four ideas is guidance, not a cap; breadth is welcome when each idea has room. Put the level and tone into ordinary sentences in the brief.

First run `/elicit:elicit` on the request and known context (or the short fallback in `story.md`).
Known context includes every "never" in `taste.md` and in the director's style sheet. Before
showing the brief, drop each line of it that one of those rules forbids, and say which.
Then show a draft quickly. If the user asked for a draft first, show it in chat before production.
Convert the panel and brief into `research/brief.md`: the viewer, story order (historical route for origins films), ideas, hero moments, the subject-appropriate visual language and any exact metaphor mapping, permitted tactile sounds (none by default), omissions, length and level. Name key points, section ends and returns. Write `SCRIPT.md` with a beat table including breaths,
narration and screen notes. Write and revise the narration to `references/script.md`, and read it aloud before anyone else hears it. Draw rough boards that make the picture and its scale visible.

Run `studio reel VIDEO` for boards held to the real narration and its pacing report. Start
`studio desk VIDEO` and give the user its address within minutes of the first draft. Run
`studio panel VIDEO` once: expert, viewer and editor read the brief and script in parallel; `studio shoot` needs it.
Bring their findings and uncertainties to the user alongside the reel. Revise the story together.

**Decision 1 is story lock.** Record the user's agreement in the brief. Existing authorization
counts. After lock, render three to five final-quality style frames in the real engine: opening,
chapter heroes and closing. Follow the style-frame step in `story.md`, compare beside a reference
of the same kind: the selected historical-journey reference for origins films, otherwise
a study reference for abstract subjects (`taste.md`), Ciechanowski or Kurzgesagt for physical ones.
Apply the hard 3D admission test in `taste.md` and record the judgment. Then shoot to those frames. This is
preparation within the existing story decision, not another routine approval stop.
When the director has not seen the style frames, write down each "never" in `taste.md` and
whether every frame obeys it, and fix what does not, before shooting.

## Shoot, in one go

Read `references/shoot.md`; use `references/kit.md` for commands and scene APIs. Run
`studio shoot VIDEO`. It narrates with the configured voice, rebuilds the timeline and writes
one short chapter job in `research/shoot/<clip>.md`.

Use the main session's Agent tool to spawn one agent per chapter in parallel, each with that
job and the taste file. Each agent writes only `scenes/<clip>.js`, `cues/<clip>.json` and
`data/<clip>/`, runs `studio check` and `studio attention` with `--chapter CLIP`, and inspects its rendered frames.
A needed shared change comes back to you to apply. Live supplies the code editor, terminal and
program-window components as well as diagrams and 3D; screen films use
`references/screens.md`.

Build the performed hero moments to match the accepted style frames. Sound is absent unless a
listed tactile event earns it; that picture and sound use the same named cue. For mouse clicks,
use the auditioned `kit:mouse-click-pixeliota` recording (see `references/kit.md`).
Keep one voice and speed, readable subjects that fill the frame, and time for each idea to settle.

As chapters land, apply their reported shared changes and sound plans. Run the voice check,
build the timeline and make one `studio cut VIDEO`. Aim for a first playable version on the desk
10–15 minutes after story lock. Measure with `studio stage`; report actual elapsed time.

Make `studio review-pack VIDEO --chapter CLIP` for every chapter. Dispatch two reviewers per
chapter in parallel, once: one inspects motion and frames together, the other only where the
viewer's eye is and what the picture's order would wrongly teach. Import their findings with
`studio suggest VIDEO FILE`. They appear as suggested notes that the user accepts or dismisses.
Review findings are plain files under `research/reviews/`; they never authorize production.

## Review on the desk

Read `references/desk.md`. Keep the desk open on the computer. The user watches, leaves notes
on sentences and sees your replies. Keep `studio wait VIDEO` running in the background while
working so new notes reach you. A whole-story comment in chat deserves a whole-story response.

Take each accepted note, make the smallest coherent change (narration changes follow `references/script.md`), run the relevant checks and put a
new version on the desk in minutes. Use cached narration and incremental cuts. Keep your status
current and answer the note with what changed. Continue through the requested work.

**Decision 2 is ship it.** After the user says it, run `studio publish VIDEO --by "NAME"`.
This records who decided and when in `SHIP.md`, renders the final, finishes the mix and writes
the local master, web page, poster and colophon. Upload only to a destination the user requested.

## Keep the work understandable

Keep `timeline.json` generated. Its sources are narration, chapter cues, captions and audio
tracks. Keep source evidence and asset provenance in the video, and keep production details out
of the spoken explanation. Frames are pure functions of time, so stills, cuts and checks agree.

The main session owns shared files. Chapter agents own disjoint files. Commands that change
shared products wait on a file lock. Timing records measure story, shoot, desk, waiting and
finished; they impose no work limit.

Use `studio commit VIDEO "message"` for source checkpoints and `studio clean VIDEO --dry-run`
to inspect expendable caches. After recording or shipping, `studio media push VIDEO`; elsewhere,
`studio media pull VIDEO`. Keep the kit unchanged while making a video. Put reproducible
helpers in `sims/` or the chapter's data folder and run them through `studio run`.

Read `references/taste/comic.md` only when the user asks for comedy. For other kinds of video,
use `references/by-hand.md`. `DESIGN.md` records the reasons behind the tools.

## Keep these instructions lean

After the video, fold lasting lessons from the user's notes into `references/taste.md` and log the
note with its reason in `references/taste/notes.md`. Whenever you change this file or a reference,
read the whole file and remove or merge what the change makes redundant, in the same change:
replace before you append, and give each rule one home that other files point to. Instructions
hold what an agent needs in order to act; reasons go in `DESIGN.md`. Fix small redundancy you
notice in passing and tell the user about the rest. There is no word limit, only this habit.
