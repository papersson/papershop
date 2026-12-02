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
    "helpers":   ["voice server kept warm between films"]
  }
  ```

  Times are finite seconds into the film with `0 <= start < end`. `chapter` is a 0-based index into
  `chapters`, which is not empty. `introduces` lists the terms a sentence explains for the first time.
  `kind` is `"key"` or `"click"`, and no two sounds share a time. A malformed manifest fails the run,
  naming the field.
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
