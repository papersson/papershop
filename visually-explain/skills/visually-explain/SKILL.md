---
name: visually-explain
description: Make a short narrated explainer film from one sentence, in about a minute, with drawn pictures that move with the words. Use when someone asks for a video or animated explainer of how something works, or to remake one chapter of such a film. Not for editing other videos, or for slides.
---

# Visually explain

With this folder's absolute path as SKILL_ROOT, one command makes the film:

```
SKILL_ROOT/../../bin/film make --request "<their sentence>" --minutes 1 --out <new empty folder>
```

Pass their sentence as written; every film is on one dark ground, night, unless the sentence asks for another look (on paper, a light film). `--minutes` is the length asked for (1 if unsaid). Add `--source <absolute path>` for a page or code file they gave, and `--audience "<who watches and what they know>"` when they said who it is for. Add `--ways "strong, underline"` (either or both) when the user, or their taste file, chose how a film leads the eye: `strong` holds the words the sentence is not about far back, `underline` draws a thin accent line under the text pointed at instead of a ring; both act on windows and code, and a drawn figure stays as it is. Add `--voice elevenlabs` (`spuds` by default; `elevenlabs:jon`, `elevenlabs:max`, or `elevenlabs:<voice id>`) when the user asks for the proper voice or says the film will be shown to others; ElevenLabs is a paid service where each new sentence costs its characters (responses are cached in `elevenlabs_cache/` so nothing is paid twice), and `bin/film render <folder> --voice ...` switches an existing film's voice.

Run it in the background. `first PATH` means the first chapter plays: send that file at once. `film PATH` means the whole film is ready: send it. Meanwhile, say in one sentence that it is being written, drawn and voiced, about a minute for one minute. Both `make` and `redo` run a language model QC pass once after rendering by default (`--qc` / `--no-qc`; add `--listen` when `agy` is available to also watch and hear `chN.mp4`), writing `qc.jsonl` and `faults.txt` and printing the standing faults at the end. Pass `--qc-rounds N` (default `0`, report only) to rewrite chapters from up to three sure faults per round, keeping only rounds that do not raise the sure-fault count. `bin/film qc <folder> [--chapter N] [--listen]` runs the same QC pass on any rendered film without rewriting it.

To remake one chapter with their note:

```
SKILL_ROOT/../../bin/film redo --film <that folder> --chapter N --note "<their words>"
```

In a film with a drawn figure (`cast/<id>.svg`), the note may ask for something the figure does not show (an arrow back, a new label): the drawer adds it to the figure and leaves everything already drawn as it was. When it cannot, redo stops with one line naming the file to edit by hand and `film render` after it, and the folder is unchanged; a note a figure cannot hold (a photo, a second diagram, motion) is declined in that line. A finished redo ends with a `redo:` line saying what of the last version is gone or moved, what `film lint` newly finds in the finished film and anything of the note left out: pass it on.

To look and polish (no model calls):

- `bin/film render <folder> [--chapter N] [--voice local|elevenlabs[:PRESET|ID]]`: the film again from the text files in its folder, after editing them (with `--voice`, updates `voice.txt` and renders with that voice).
- `bin/film sheet <folder> [--out PNG]`: one numbered still per sentence, nine to a sheet; prints which sheet holds which sentences.
- `bin/film still <folder> --sentence N | --at SECONDS [--out PNG]`: one frame at full size.
- `bin/film lint <folder> [--chapter N] [--json]`: what is wrong in motion, which no still shows (a field lit too briefly, the camera moving twice), one line per finding with the sentence's number and what to rewrite; exit 1 when it finds something.
- `bin/film score <folder> [--chapter N] [--json] [--save FILE [--why TEXT]] [--against FILE [--cut TEXT] [--added IDS]]`: lint's findings and a few measured numbers in eight dimensions (eye, sync, voice, breath, picture, real, clean, look), each saying what it cannot see, and what the film shows; `--save` a baseline, `--against` it to see each dimension better, same or worse. Exit 0 same or better, 1 worse or shows less (name a cut with `--cut`, and with `--added` the ids of what the user asked to be added), 2 could not compare.
- `bin/film judge blind <picks> --out DIR [--round N]`: the user's picks as two blind sets for a fresh judge, one the other with sides swapped; the key stays outside them.
- `bin/film judge score <picks> DIR NAME`: the judge's answers (`DIR/set1/NAME.json`, `set2/NAME.json`) against the user's picks, and its licence: the kinds of difference it may decide. `score <picks> NAME` scores it on every answer it sealed before the user's pick, over all rounds, into `<picks>/NAME.licence.json` (`--round N`: that round only).
- `bin/film judge pair OLD NEW --sentence N | --at SECONDS --about KIND --out DIR`: one moment's still before and after one change, blind in both orders. Give a judge a copy of one set folder and nothing else.
- `bin/film judge verdict DIR NAME [--licence FILE | --picks PICKS]`: `new` only when the judge picked it in both orders and its licence, checked again, covers the pair's kind; `old`, `undecided`, or `ask the user` (exit 0, 1, 3, 4; 2 refused). Without a licence it never says which side the judge took. Each verdict is logged beside the picks; run it right after the judge answers, so `add` can keep the answers as sealed.
- `bin/film judge add <picks> DIR --choice a|b|same|none [--unsure] [--note TEXT] [--new-round]`: the user's own verdict on a pair, added to their picks; never a judge's. Have the judge answer the pair first: `add` keeps its answers with the pick.

To polish: once the user is happy with what the quick film covers, its order and its example, and asks for it to be polished (or made good enough to show people), follow `references/polish.md`. It climbs alone, in rounds of one change each against the scorecard and the user's picks, for the budget they gave (a few hours without one); run it yourself or hand it to a subagent with that file as its brief. It is better with a film to measure against: pass on any film the user holds up as the bar.

On failure, the last stderr lines say why; tell them plainly.
