# Visually explain release history

## 0.16.1

A failed or cancelled render stops queued narration and waits up to 60 seconds for active local voice work. A damaged saved take now stops the render before it requests missing lines. Cancelling one reader leaves a shared take available to the others.

## 0.16.0

Beginner sketches start with one illustrated example. Named word cues guide the spotlight, the same drawings return on the map, and motion shows causes that depend on order or movement. The illustrated guide includes a working paper scene. Revision and voice-only rounds now keep procedural cast files.

## 0.15.0

Writers can replay a comparison from the same starting state and change one action when the alternative could look like the next step. Final review adds one fresh viewing of a silent copy before the usual viewing with sound. Both accounts appear in `teach-back.md`, and either viewer can flag a gap.

## 0.4.0

Added a DIY evals loop (`script/eval-rollup`, `script/eval-suite`, `evals/dev6/`, severity-gated stopping, grounded teach-back, and review page verdict logging), an offline click-through HTML compiler (`script/film-walkthrough`), shared `--basis` overlays and `film status`, cross-chapter stateful figures (`F <id> continue`) with a 15-icon SVG pack, and early-reveal / slow-scan prompt fixes. Split `stage`, `sync`, and `make` into levelized packages, cleared all 441 static gate diagnostics to zero, fixed code-wrapping, light-ground emphasis, and ElevenLabs timing edge cases, and pruned ~5,879 lines of low-signal `sync` heuristics and tests.

## 0.3.0

When the director's only notes are words the local voice says wrongly, the film is not rewritten: each word is fixed where it is spoken, in that one sentence, with sounds a language model supplies and the tool checks, and only the touched sentences are spoken again. Anything less certain goes to the writer as before.

## 0.2.0

The director now writes a note only where someone watching once would misunderstand, lose the thread or be visibly distracted, and the loop stops when a rewrite does not reduce those notes, keeping the earlier cut; three writer rounds remain the ceiling. A rewrite that answers your note is always kept. Values carried from one place to another travel without crossing other text, the original no longer leaves a second copy behind, and a marked code line in a 48 px film is underlined instead of banded.

## 0.1.0

Start with one sentence and an audience. Compare short clips from three narrated sketches and pick the approach to finish. A director watches each cut and a writer revises it, then a fresh viewer retells what the film taught. Give notes in chat or on the review page to revise the latest cut. For a quick draft, make one film in a single pass and redo individual chapters as needed.
