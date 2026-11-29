# Polish

A long polish is opt-in: read this for a `polished` film (`studio kind`), or when the director asks
for one. It is hill climbing on a film that already plays well. Each round finds what is still
wrong, fixes the shared findings, and keeps a change only when a blind comparison prefers it.
Most films stop after one review pass (`shoot.md`).

## Before the first round

Write `research/polish.json` with the budget in hours and agent runs, and the start time:
`{"budget": {"hours": 20, "agent_runs": 200}, "started": <unix time>, "rounds": []}`.
`studio polish VIDEO --status` prints what is used. Write the director's decisions in
`research/decisions.md`, one line each. Every review pack carries them, so reviewers do not
relitigate them. Keep a playable cut at every checkpoint, and say on the desk which cut it is.

## A round

1. **Watch first.** Each reviewer watches the chapter once at normal speed before anything else.
   Only what they noticed then counts as a finding; a second look may explain it, not add to it.
   Mark those findings `"seen_at_speed": true`. Never give an expected number of findings: a
   quota makes reviewers fill it.
2. **Two reviewers, one dimension each finding.** Reviewers write findings JSON (`review-pack`'s
   shape) with a `dimension` per finding, from the list below. Act only on findings two
   independent reviewers share: `studio findings VIDEO --shared DIR` lists them.
3. **Fix small.** After the first rounds, a fix changes one element. `studio frame-diff VIDEO
   OLD.mp4 NEW.mp4` shows the ranges that differ; every range must be one the fix meant to change.
4. **Compare blind.** Each changed chapter goes against its previous version:
   `studio blind VIDEO roundN --pair CLIP OLD.mp4 NEW.mp4 ...`. Give three judges the brief and
   the folder only, from a model family other than the builder's when `models.json` has one
   (`kit.md`), then `studio blind VIDEO roundN --tally`. A chapter that loses is restored to its
   previous version. A tie keeps the old one.
5. **Record the round** in `polish.json` (`round`, `scores` per chapter, `restored`).

When the scores stop moving, change the question the reviewers answer rather than run another
round of the same one. Stop at the budget, or when a round finds only matters of taste.

## Dimensions

Word and picture together; each thing's lifetime (`c.own`); where the eye is; scale and frame
fill; rhythm and rests; motion; type and grid; one cast member, one meaning; what can be taken
away; openings and joins; the film watched muted; the film heard without the picture, by a
listener who can hear, paragraph by paragraph, for a voice that changes accent; whether the mechanism
is felt, not only told.

## After the film

Fold what the rounds taught into `taste.md` and its notes (`desk.md`).
