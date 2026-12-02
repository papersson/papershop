# What a film maker must do

The verifier runs a film maker as a command and judges what it delivers. This page is the whole
contract; anything not written here is up to the maker.

## Making a film

```
CMD make --request TEXT --minutes N --out DIR [--source FILE] [--audience TEXT]
```

`CMD` is `visually-explain/bin/film` under the repo root unless the verifier is given `--cmd`. `DIR` exists
and is empty. `--source` is an absolute path to a page, code file or article the request came with.
`--audience` is one sentence, from the person who asked, saying who will watch and what they already
know; it is given only when the topic has one. A maker must accept it and may ignore it. The judges
are given the same sentence, and nothing the maker writes (the film, `film.json`) can set or change it.
The maker runs as it would for real: the caller's user, working directory, environment and PATH, with
no sandbox. stdin is closed, stderr is kept, and nothing tells it that it is timed.

**The maker writes only inside `DIR`.** The verifier fingerprints everything else it could reach (the
run folder around `DIR`, the verifier's own files, its registry) before the maker starts, and again
after the maker is gone and at the very end. Any change there fails the run: "the maker wrote outside
its folder".

While it runs it prints lines on stdout, each ending in a newline and flushed at once:

- `first PATH` (optional; only the first such line counts): a file holding at least the first chapter
  is playable. Its time is reported, and it must decode like the film.
- `film PATH`: the whole film is playable.

`PATH` must resolve, after following symlinks, to a regular file inside `DIR`. When `film` is printed,
these must already be complete in the same folder as the film:

- `film.json`, the manifest:

  ```json
  {
    "chapters":  [{"title": "…", "start": 0.0, "end": 31.5}],
    "sentences": [{"text": "…", "start": 0.4, "end": 4.1, "chapter": 0, "introduces": ["hash"]}],
    "sounds":    [{"kind": "key", "t": 12.3}, {"kind": "click", "t": 20.0}],
    "helpers":   ["voice server kept warm between films"],
    "screens":   [{"start": 12.0, "end": 31.5, "box": [160, 90, 1600, 900], "labels": ["Current term", "Voted for"]}]
  }
  ```

  Times are finite seconds into the film with `0 <= start < end`. `chapter` is a 0-based index into
  `chapters`, which is not empty. `introduces` lists the terms a sentence explains for the first time.
  `kind` is `"key"` or `"click"`, and no two sounds share a time. `screens` is optional: one entry for
  each stretch of time an application's window (a cast member the plan declares as a screen) stands
  still on screen, from `start` to `end`. `box` is its outline in the 1920x1080 frame, `[x, y, width,
  height]`, drawn there for the whole stretch: within 6 px of each declared edge, seen along 90% of each
  side (16 px at each corner left out), and at least 8 px inside the frame. A screen is shown from
  `start` up to but not at `end`. The windows on screen at once cover at most 75% of the frame together,
  do not overlap, and hold at most 80 labels together. A window that moves or resizes needs one entry per
  still position. `labels` are the texts the window shows as labels, exactly as they are written on it
  (field names, column heads, tabs, buttons, its title), each on one line and apart from what is next to
  it: 1 to 80 of them, each at most 4 words and 40 characters. A declared term may be read on screen
  before the sentence that introduces it where it is part of one of these labels, read whole inside that
  box as a phrase of its own; anywhere else on the frame (in the window's other text too) it still
  counts, and the narrator must still not say it before then.

  The same window wherever the camera is (decided 2 December 2026): an entry may also carry
  `"window": "<name>"` (entries with one name are one window), `"view": [x, y, width, height]` (the part
  of the frame the window is shown in, default the whole frame; a split declares one entry per half)
  and `"to": [x, y, width, height]` (its box at `end`; between `start` and `end` the box goes in a
  straight line from `box`; a movement that is not straight is declared as short pieces, each within a
  few pixels of the drawn box at every frame). An entry is **whole** when it has no `to` and its box
  lies 8 px inside its view; everything said above is about whole entries, and their limits (75%, no
  overlap, 80 labels) count whole entries only. Any other entry is **loose** (a close shot, a window
  moving, coming or going): its `box` is the outline as if the frame had no edge, and may run anywhere;
  it must name its `window`, and its `labels` must be exactly the labels of a whole entry of that window.
  Declare a window for all the time any of it can be read. At every moment, each entry shown, whole or
  loose, taken as its box then clipped to its view, must not overlap another: where two windows lie
  over each other, declare neither. A term may be read before its sentence inside a loose entry's view
  only where it is part of one of the window's labels, read whole as a phrase of its own, at the place
  and size its box at that moment puts it (mapped from where a whole entry of the window, seen drawn,
  showed that label; within a quarter of the text's height, and a quarter of its size), and only while at
  least one, and at least 30%, of the window's other labels that the box puts wholly inside the view are
  read in place too. A window never shown whole gets nothing. A malformed manifest fails the run, naming
  the field.
- `sfx.wav`, when `sounds` is not empty: the sound effects alone, on a track as long as the film. The
  checks use it to find each declared sound in the mix.

The film is exactly one video stream and one audio stream, at a constant 30 frames a second, and at
least 95% of the length asked for. Every declaration is cross-checked against its audio and pixels.

## The clock and the snapshot

At the `film` line the verifier reads the film, `film.json` and `sfx.wav` whole into memory, hashes
them, and only then stops the clock: taking the snapshot is part of the time. A file that changes
size or modification time while it is read fails the run. The snapshot is written to a folder named
at that moment, and is re-verified against the in-memory hashes after the checks and after the
judges; any difference fails the run: "the copy changed after delivery". Only the snapshot is judged.

The maker may keep running after `film` (a fix pass that replaces its file, say). It has 120 s to
exit; then its whole process group is killed. The checks start only when it is gone. Whether the
announced file was replaced is reported and never judged.

A run fails when: no `film` line arrives within 30 minutes; the maker exits before printing it, with
any code; `PATH` is outside `DIR` or not a regular file; `film.json` or a needed `sfx.wav` is missing;
the snapshot or the `first` copy is not exactly one video and one audio stream decoding without error
(`ffmpeg -v error -i film.mp4 -f null -` prints nothing); the manifest is malformed; or the tripwire
or the snapshot hashes say something changed.

## Remaking a chapter

```
CMD redo --film DIR --chapter N [--note TEXT]
```

`DIR` is the folder the film was made in, `N` is 1-based. The maker prints `film PATH` (inside `DIR`,
with a fresh `film.json`, and `sfx.wav` when sounds are declared) when the whole film plays again; the
clock, snapshot and tripwire work as above. The other chapters must come out the same in picture and
sound (their positions may shift). Chapter `N` must change in substance: different words heard, or
most of its pictures clearly different. A longer pause alone is not a remake. The verifier compares
against the snapshot of the original film, taken before the redo starts.

## Warm helpers

Processes kept running between films (a voice model, a renderer) are allowed. Each must be named in
`helpers`. Nothing else may carry work from one film to the next: every film starts from its request.
