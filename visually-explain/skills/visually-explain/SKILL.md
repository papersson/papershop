---
name: visually-explain
description: Make a short narrated explainer film from one sentence, in about a minute, with drawn pictures that move with the words. Use when someone asks for a video or animated explainer of how something works, or to remake one chapter of such a film. Not for editing other videos, or for slides.
---

# Visually explain

With this folder's absolute path as SKILL_ROOT, one command makes the film:

```
SKILL_ROOT/../../bin/film make --request "<their sentence>" --minutes 1 --out <new empty folder>
```

Pass their sentence as written. `--minutes` is the length asked for (1 if unsaid). Add `--source <absolute path>` for a page or code file they gave, and `--audience "<who watches and what they know>"` when they said who it is for.

Run it in the background. `first PATH` means the first chapter plays: send that file at once. `film PATH` means the whole film is ready: send it. Meanwhile, say in one sentence that it is being written, drawn and voiced, about a minute for one minute.

To remake one chapter with their note:

```
SKILL_ROOT/../../bin/film redo --film <that folder> --chapter N --note "<their words>"
```

To look and polish (no model calls):

- `bin/film render <folder> [--chapter N]`: the film again from the text files in its folder, after editing them.
- `bin/film sheet <folder> [--out PNG]`: one numbered still per sentence, nine to a sheet; prints which sheet holds which sentences.
- `bin/film still <folder> --sentence N | --at SECONDS [--out PNG]`: one frame at full size.

On failure, the last stderr lines say why; tell them plainly.
