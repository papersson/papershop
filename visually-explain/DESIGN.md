# visually-explain: how it is built and why

This is Studio written again from scratch. A film is four things kept in step: the story, the words,
the cast and the pictures, with sound. This plugin makes a first cut of one from a one-sentence
request, as fast as the parts allow. The
reasons behind each decision, with the measurements, are in the design page; this file is what a
builder needs to keep the parts fitting.

## The review page

`film review DIR [--cut N]` builds `DIR/review/` from the render and glossary. The single
`review.html` fragment is wrapped by the artifact platform; `review_frames.html` supplies inline
term examples. Timeline boxes use `share.py`'s sentence-end geometry, not continuous hit tracking.
The Quiet rail is empty during playback; pausing shows a tapped part's composer or notes with the
verdict last. Phones stack the film above the rail. Chips save immediately; free text needs no term.

Publish the page and JSON first, upload each MP4 asset, then replace `cuts.json` with
`{"cuts":{"1":"ASSET_ID"}}`. Assets resolve through `/_blob/ASSET_ID`. Capabilities are
`{"db":{"rules":[{"path":"notes","read":"owner","write":"owner"}]},"user":{}}`.
The artifact owner writes notes; absent db access retains unsent drafts, with visible retry.
There is one snapshot subscription and serialized writes per document. Saved notes belong in db;
localStorage holds only unsent drafts. Never publish director notes, lint findings or PRIVATE films.

`film notes import DIR PATH` accepts either a JSON list export or ArtifactData `list`'s
`out_dir` folder (one fields-only document at `PATH/notes/ID.json`; `PATH/notes` also works).
Use the folder for `out_dir` downloads; use a JSON file for a combined response export. Fetch all
pages first: JSON responses with `has_more` or `next_cursor` are refused. Successive complete
batches preserve omitted notes. Import updates `final/his-notes.json` without launching a writer.
`his-notes.md` is append-only: each changed content version gets an id/hash marker and a replacement
notice, newest last. Whole-line markers recover interrupted imports; note text escapes HTML comment
openers. Only the latest version is compared, so changing A to B to A appends all three.
Status snapshots accept reachable forward states, including open to done or declined; terminal
states never go backwards. Status/reply updates alone do not append feedback.
Closed rounds are records only.

Anchors store the previous and next sentence as prefix and suffix. Unique sentences use ids,
then exact quotes (including splits). Words repeated in either cut require exactly one destination
quote with the same nonempty prefix or suffix; occurrence numbers do not establish identity.
Missing, merged or ambiguous sentences are orphaned. Glossary `retires` resolves renamed terms.
Build and import preflight film paths, including symlinks, for containment and PRIVATE ancestors;
explicit import exports are checked within their own input directory. The generated page title
includes the film title, shortened to 40 characters. Range drafts retain both endpoints, and
server snapshots reconcile deletions while preserving pending saves.

`tests/review_browser.py BUNDLE` serves a loopback HTTP preview with the platform shell, a db
stand-in and ranged asset delivery. It checks persistence, retry, seeking, and both playing and
paused layouts. `test_review_browser.py` runs the same check on synthetic data in `script/test`;
its session fixture skips with an installation hint when Chromium is absent. Real artifact
ownership, persistence and physical-phone playback still require a published round.

## The path

```
request ──▶ plan ──┬─▶ a drawing for each cast member ─────────────┐
                   └─▶ each chapter's words and stage directions ──┤
                        └─▶ each sentence spoken, with word times ─┴─▶ stage ─▶ frames ─▶ chapter ─▶ qc ─▶ film
                                                                         ▲                           │
                                                                         └── (notes, --qc-rounds) ───┘
```

Only the plan is serial. A one-minute film has one chapter and a five-minute film has five; both
take this path. Every language model call is one prompt in, one answer out, read while it is written.

## The film's folder

Everything a film is made of is text a person can read, kept as the models wrote it:

```
plan.txt          the plan
ch1.txt …         one file per chapter
cast/<id>.txt     one drawing per cast member
cast/<id>.svg     a figure's drawing, the whole frame ("Figures")
audience.txt      who watches, when `make` was told (`--audience`); `redo` writes for them too
request.txt       the request as `make` was given it; `render` holds a one-chapter film to it
source.txt        the text of `--source`, when `make` was given one, for facts to be checked against
voice.txt         the film's voice when `--voice` was given (`local` or `elevenlabs <preset|id> …`)
floor.txt         the film's type floor in pixels at 1080p (`48` for new films; absent means legacy `34`)
elevenlabs_cache/ paid ElevenLabs JSON answers, keyed by voice id and request body so nothing pays twice
kokoro_cache/     kept local Kokoro speech (16-bit delta-coded PCM and word times, xz-packed), written on `render --keep-speech` and read before `.cache/voice`
ch1.mp4 …         each chapter, playable on its own
film.mp4          the chapters joined
film.json         what the verifier needs (verifier/INTERFACE.md)
times.jsonl       when each step started and ended, whether it ran or was kept, why it ran, spoken sentences, and drawn frame ranges
qc.jsonl          every QC pass on a chapter: round, checker, seconds, faults, clean sentences, notes sent, and whether the round was kept
faults.txt        standing faults (sure and likely) left after the last kept QC pass of each chapter, one line each
.cache/           content-addressed results kept inside this film's folder (table below)
```

From these text files onward every step is a pure function: the same text gives the same frames,
bit for bit. Every kept result is written under a temporary name in the film's own `.cache/` and
renamed when complete, keyed by only the inputs and source files that result actually runs (never
`judge.py`, `score.py`, `lint.py`, `checked.py`, `qc.py`, `writers.py`, or `prompts/`). Nothing is kept
anywhere else: a new film starts from its request, and only the voice pool, a declared warm helper,
outlives a film, holding its loaded model and no audio.

| Result | Made from | Cache key holds (exact inputs, nothing else) | Unit | Kept in `.cache/` | Early cutoff |
|---|---|---|---|---|---|
| **`plan`** (`story.Plan`) | `plan.txt`, `cast/*.svg` | `story.py`, `figure.py`, `screens.py`, `Geist-*.otf` bytes, `plan.txt`, `cast/*.svg` | film | no (<10 ms) | — |
| **`chapter`** (`story.Chapter`) | `chN.txt`, `plan`, `request.txt` (or `plan.title`) | `story.py`, `figure.py`, parsed `Chapter` (whitespace ignored), `H` terms, referenced `C`/`K`/`W`/`F` | chapter | no (~2 ms) | Downstream keys hash the parsed `Chapter`, so whitespace-only edits stop here |
| **`look`** (`cast.Look`) | `plan.title`, `plan.look`, `plan.ways` | `cast.py`, `plan.title`, `plan.look`, `plan.ways` | film | no (<1 ms) | Downstream keys hash the effective `Look` (dropping `seed` unless `wobble != 0` with drawn cast or `K` typing uses it), so a `T` edit in the same accent bucket rebuilds 0 chapters |
| **`drawing`** (`cast.Drawing`) | `cast/<id>.txt`, `plan.cast[id]` | `cast.py`, `story.py`, `cast/<id>.txt`, `plan.cast[id]` | cast member | `.cache/drawings/<k>.pickle` | Unchanged drawings stay cached; downstream keys hash the compiled `Drawing` digest |
| **`window sizes`** (`screens.grown` per `W`) | `plan.screens[sid]`, all `point` changes targeting `sid` across all chapters, `Geist-SemiBold.otf` | `screens.py`, `Geist-SemiBold.otf` bytes, `plan.screens[sid]`, all pointed `(part, value)` pairs | `W` window (`sid`) | no (<5 ms) | Outputs `holds` per `W`; each chapter depends only on `holds` of the `W` windows it shows, never on non-growing values or unused windows |
| **`spoken`** (`words.Spoken`) | `S` sentence text (unmarked), `voice.txt`, preceding `S` text (ElevenLabs only), `kokoro_cache/` or Kokoro revs, or `elevenlabs_cache/` | Kept local: sentence-addressed `<sha256(text)[:16]>.xz` with semantic header identity (`version`, voice, speed, model revisions, `RATE`, `STEP`). Raw `.cache/voice`: `[text, local_synth_code()]` (local: text, voice, speed, model revisions, pool/client code) or `["elevenlabs", voice_id, model, stability, similarity_boost, text, previous_text, eleven_decode_code()]`. Processed: raw key + `words.py` (`finish`/`spans`/`align`) | sentence | `kokoro_cache/<k>.xz`, `elevenlabs_cache/*.json`, `.cache/voice/<k>.npz` (raw) | Picture keys hash effective duration, starts and ends; sound keys hash the processed sample bytes |
| **`stage`** (`stage.Timeline`, `standing`) | `chapter`, `spoken[chN]`, effective `look`, used `drawing`s, used `window sizes`, used `C`/`K`/`F` lines, `later_terms` (`h.terms` for `h.n > n`) | Skipped when `frames` hits `.cache/frames/` (index or entry; sound inputs read from `meta.json`) | chapter | no (~90 ms) | Splits into independent **`frames`** and **`sound`**; edits leaving `(seconds, sentences, keys, spoken samples)` unchanged skip **`sound`** |
| **`frames` (pieces)** (`<k>.h264`, `index.json`) | `stage`, used `drawing`s + `window sizes`, `film/fonts/*.otf`, `film-raster`, `ffmpeg` | Chapter key `k_pic`: same inputs as before (`cast.py`, `direction.py`, `figure.py`, `pictures/{continuity,figure,frames}.py`, `pictures/raster.c`, `pictures/stage/*.py`, `screens.py`, `story.py`, fonts, `film-raster`/`ffmpeg` ids, parsed `Chapter`, effective `look`, used `C`/`W`/`K`/`F`, drawing digests, used `holds`, `later_terms`, spoken digests). Piece key `k_seg`: `[piece_env_key, sha256(svg_0), …]` (position- and time-independent) | sentence sub-segment (`<= 60` frames; pure-static runs as 1-frame `.h264` repeated) | `.cache/segments/<k_seg>.h264`, `.cache/frames/index.json` | Sentence starts snap to whole frames, so editing an earlier sentence's words leaves later sentences' frame SVGs byte-equal and reuses their `.h264` pieces without re-rasterising; clean and incremental builds cut at the same content boundaries and produce byte-equal output. There is no sentence-level key to skip SVG generation: measured end-to-end it gave no gain over hashing SVGs in parallel, and a hand-kept dependency list mirroring `stage.frame` is a stale-film risk |
| **`sound`** (`sound.aac`, optional `fx.npy`, `meta.json`) | `tl.seconds`, `tl.sentences`, `tl.keys`, `spoken[chN]` samples, `ffmpeg` | `pictures/frames.py`, `sound.py`, `ffmpeg` id, `tl.seconds`, `tl.sentences`, `tl.keys`, `[sha256(s.samples)]` — no look, drawings, windows, fonts, or `film-raster` | chapter (parallel silence-cut ADTS on 1,024-sample grid, clear of key clicks) | `.cache/sound/<k_snd>/{sound.aac,fx.npy,meta.json}` | Stored priming-stripped as raw ADTS `sound.aac` (`fx.npy` omitted when `keys` is empty); skipped on all visual-only edits |
| **`chapter` file** (`chN.mp4`) | `.cache/segments/<k_seg>.h264` list, `sound.aac`, `meta["frames"]`, `ffmpeg` | `k_pic`, `k_snd`, `pictures/frames.py`, `ffmpeg` id | chapter | `chN.mp4`, `.cache/chN.from` | Raw closed-GOP `.h264` pieces are concatenated and muxed with `sound.aac` via stream copy; skipped (bytes, inode, mtime untouched) when `.cache/chN.from` matches and `chN.mp4` exists |
| **`film`** (`film.mp4`, `film.json`, `sfx.wav`) | All chapters' `(chN.mp4, sound.aac, fx.npy, meta)` + `[h.point for h in plan.heads]` | Media: `pictures/frames.py`, `ffmpeg` id, `[(k_pic, k_snd)]`. Manifest: `folder.py`, `pictures/frames.py`, `[sha256(meta)]`, sound keys (when `keys` non-empty), `[h.point]` | film | `film.mp4`, `film.json`, `sfx.wav`, `.cache/film.from` | Stream-copies already-published `chN.mp4` video with `sound.aac`; skipped completely (bytes, inode, mtime untouched) when `.cache/film.from` matches; `film.mp4` join skipped when only `h.point`/manifest changed; `sfx.wav` omitted when `keys` is empty |

## The plan (`plan.txt`)

One record per line: a tag letter, a space, the content.

```
T How a hash table handles collisions
R Two keys that hash to one slot share it as a chain.
X five slots; hash = letter's place in the alphabet mod 5; "bee" (2 mod 5 = 2), "guy" (7 mod 5 = 2)
L warm, mechanical
C tag | a key we want to file | card, string | plain, lit | small
C hasher | the hash function | funnel, gear, window | idle, turning | medium
C table | the hash table, five numbered slots | slot0, slot1, slot2, slot3, slot4 | empty, clash | wide
K lookup python
 def find(table, key):
     return table[hash(key) % 5]
H 1 Two keys, one slot | collision, chain | opens: one tag alone | closes: both tags chained in slot two
```

The plan's writer starts from how the field teaches the subject: before it picks the example it recalls the one
the standard textbooks and best teachers reach for, the order they take it in, the names they give its parts and
the mistake learners usually make, and builds on that unless the request or the audience asks for another. It
recalls from what it knows and names no book, author or source, since it has read nothing and an invented citation
is worse than none; looking things up belongs to polishing. A textbook treatment holds more than a minute can
say: the X line and the closing picture keep only what the film says and shows (TCP chapters given every flag ran
to 214 words and were refused), and a chapter introduces at most six terms, the rest staying out of the film.

- `T` title. `R` the mechanism as one rule. `X` the one example with its values worked out.
- `L` the film's look: `L paper | warm, calm`, the ground (`paper`, `night`, `cut` or `words`, each described in
  a sentence in `prompts/plan.md`), then mood words that steer the line, the drawers and, in `words`, the colours.
  The ground is night unless the request asks for another look: the owner's rule is one flat, dark ground for all
  his films, held in code: a ground the writer names is kept only when the request's own words ask for it (its
  name or a word in `cast.ASKED`, like "light" for paper); a plan.txt edited by hand is read as it is.
  `writers.plan` keeps night, or no look named, as nothing before the bar (`L | quiet, precise`): the
  one ground (`cast.GROUND`), night's own colours for every title, only its accent moving with the title.
  In the bar form with a look named a look moves with the title inside its own family (`cast.vary`, `cast.VARY`): paper's
  ground from sand through cream to a yellowed ivory or a warm grey (hue 65 to 97, chroma up to 0.022, a little
  lighter than the old paper so a window's outline steps 30 grey levels off it); night's from a cool blue-black
  through indigo-black (hue 234 to 284) to a cool charcoal; cut's indigo turned toward teal or plum; each with an
  accent of its own. Two films on one ground differ by tint, lightness and accent, and may lie closer than a glance
  tells. A line without the bar is a plan from before looks were named: it keeps exactly the look it was made in
  (the direction its first word names, else `cast.DIRECTION`, paper), unvaried. Before the bar stands a look, read
  through a writer's slips (`**night**`, `night.`, `the night` are night: `cast.read_head`), or nothing; for a look
  that does not exist (`neon`) `writers.plan` takes the one ground: a slip never costs a writer turn or a second
  round of drawings. In a plan.txt edited by hand, a look that does not exist is refused, so the typo is fixed.
- **Changing a film's look by hand** keeps its drawings, which were drawn in the old look's manner (each says which
  on its first line, `# drawn for: paper`). Between paper and night they stay right; into or out of `cut` (or a
  `words` look whose hand is flat), which has no outlines, they cannot look right without drawing them again: an
  outlined drawing loses every edge and its bare lines. `film lint` names each such drawing, and only those; delete
  its `cast/<id>.txt` and `redo` the chapter to draw it again.
- Every look guarantees (tested over every look and the corners of its variation, `test_cast`): ink reads on the
  paper and on `accent2` (a card), paper on `accent`, at the figure's floor (`stage.CODE_SEEN`); a card stands off
  the ground by `cast.BODY_SEEN` (1.1:1 where every shape is outlined, paper and night; 3:1 in cut and 2.5:1 in
  words, whose shapes may have no outline); `muted` reads on the paper as the figure draws it and is quieter than
  ink. A quiet label on a card is written in `ink`: muted does not read on cut's card. A quiet member keeps
  `cast.QUIET_INK`; and the roles below.
- Role colours: `accent` is "this one" (a ring on a part, a lit number, the pose where the story lands); `warn` is
  wrong, danger, error, warm on every ground, reading 3:1 on the paper and on a card (`cast.WARN_ON`: paper's is
  a burnt orange, cut's a pale coral), and at least `cast.WARN_APART` (60) degrees and `cast.WARN_SEEN` (0.15 in
  OKLab) from the accent in every look but old paper and old cut (where no drawing has warn): a fire film's "this
  one" is rose or gold, its "wrong" red-orange; `field` (not a token: nobody writes it) is the ring round a window's
  field, the accent darkened until it keeps 3:1 on what it is drawn on (`cast.ring_grounds`).
- **Colours that are the subject.** `red`, `orange`, `yellow`, `green`, `blue` and `violet` (`cast.SHADES`) are for
  a figure whose subject's own colours matter (red and blue light, a green leaf), and for nothing else; a drawer
  has only the roles. Each is drawn as its true shade, its lightness moved at most `cast.HUE_SHIFT` (0.10) toward
  reading on the film's paper, never into another colour. Rules the parser holds: a word in a hue name that does
  not read 3:1 where it is set (yellow on light paper, red on cut's card) is refused, with the way out (draw the
  colour as a shape outlined in ink, the words in ink beside it, or set it on a card it reads on); and a hue name
  and a role that look alike in the film's look (`cast.CONFUSE`, 0.10 in OKLab) are never both in one figure,
  drawn or tinted. `red` is apart from every look's warn by construction; `orange` is not on night and words, so a
  figure with orange light marks a wrong value some other way there.
- `E strong, underline`: optional, the ways this film leads the eye beyond the stage's own (`story.WAYS`; an unknown
  one is refused with the list). A film's choice, never a default: with no E line every frame is what it was. No
  writer chooses or reads it: `make --ways` writes it after the plan's writer has answered (`writers.no_ways` drops
  one the writer wrote, a whole line), and plan.txt's E line is the one record of the choice, which `redo` and
  `render` read back; a chapter writer is given the plan without it. A way named twice is refused.
  What each way does is under "What the stage decides".
- `C id | what it stands for | parts | poses | size` with size `small`, `medium` or `wide`. Two to six
  members. Every part that moves on its own is its own part. Parts double as places other members
  can go. If `what it stands for` quotes a phrase (`the search query "fix flat tyre"`), that phrase is
  the member's standing name (`story.standing_name`): quote only the member's own on-screen words, never
  a term being described. Its drawing must include a `label` box (`cast.parse_drawing` refuses a missing
  `label` with `missing_part`), and the label shows the standing name from first appearance for as long
  as the member stays, with any written value beside it rather than replacing it. When `on_disk=False`,
  `story.parse_plan` refuses (`too_many_quotes`, combined across all offending C lines) a C line that
  quotes more than one non-empty phrase; on disk (`on_disk=True`), the first non-empty quoted phrase is
  the standing name. In a 48 px film, a
  member with standing words is never laid out smaller than its words need: the stage decides the
  effective size class, raising `small` to `medium` (over 9 characters) or `wide` (over 17 characters)
  automatically; only when no class fits (over 33 characters) is the plan refused (`unreadable_text`).
  When a value written to a member's label exactly repeats the name the label actually displays
  (`" ".join(value.split()).casefold()` equality), it is dropped silently at that label rather than
  shown twice (and before the 14-character limit on a standing-named member without `:name`, dropping
  the value on a pose and collapsing whitespace on a part direction so a redundant padded value passes
  and is suppressed at the label); containment never drops a value, values on separate non-label parts
  are kept, and `id:name` instances compare against their own displayed name rather than the C line's
  standing words. A member whose line quotes nothing behaves as before, except that `story.parse_plan`
  refuses (`unquoted_words`, combined across all offending C lines when `on_disk=False`) a C line that
  declares a words-holding part without quoting any words in its description. A part id counts as
  words-holding (`story.words_part`) when it equals or ends with `_` plus one of `story.WORDS_PARTS`
  (`words`, `text`, `title`, `caption`, `key` — e.g. `words`, `key_text`, `doc_title`), narrowed to
  head-noun matches (excluding modifier prefixes like `key_chute`, `text_slot`, `value_tag`,
  `name_tag`) and omitting `label`, `name`, and `value` so existing fixture plans (`reel` with
  `strip, label`, `tag` templates with `name, string`, and `reply_card` with `written_value`) still
  pass. Existing plans read from disk (`Folder.plan`, `make.from_disk`, `story.trimmed`) pass
  `on_disk=True` so historical folders keep loading.
- `K id language`, then the code, each line indented by one space. Optional. A code block is a stock
  cast member with the verbs `type` and `mark`.
- `W id | what it stands for | app`, then the screen's lines, each indented by one space. Optional. A
  screen is an application's window (`windows`, `browser` or `excel`), written in a small notation
  (`title`, `menu`, `tabs`, `column`, `field`, `row`, `message`, `prop`, `grid`, `buttons`, …; the full
  list is in `prompts/plan.md`) and typeset by code in that application's own colours, never drawn.
  Its parts are its fields, rows, messages, properties, grids, buttons and select; it is a cast member
  of size `screen` with the one pose `shown`.
- `F id | what it stands for`. Optional, and only from the polishing pass: a figure, a cast member whose
  drawing is the whole frame, `cast/<id>.svg` ("Figures"). `Folder.plan()` reads a plan with its figures.
- `H n point | terms it introduces | opens: … | closes: …`, one per chapter. A term belongs to exactly
  one chapter.

## A chapter (`chN.txt`)

```
B Two keys want the same slot.
S We hash "guy" the same way, and it lands on slot two as well.
> tag:guy -> hasher @hash
> tag:guy -> table.slot2 @two
S That's a *collision*: two keys, one slot.
> table.clash @collision
```

- `B` a beat: one idea, at most 70 spoken words; a chapter has three to five beats, so it has rests.
- `S` one spoken sentence. `*term*` marks the sentence that introduces a term.
- `>` one change on screen, at most two per sentence. `@word` names the word of this sentence the
  change lands on (`@word#2` for its second occurrence); without it the change starts with the
  sentence. In a figure beat the lines speak to the figure's parts, three at most ("Figures").
- `T` a card: one line of type alone, between beats, without a voice ("Figures").

| Change | Meaning |
|---|---|
| `id.pose` | the member takes a pose from its `C` line |
| `id.pose (value)` | and shows a short value, at most 14 characters |
| `id.part` | that part of the member is pointed at: it is lit and the rest of the member goes a little quiet, until the sentence ends |
| `screen.part (value)` | on a screen: the field is pointed at and the value typed into it, up to 40 characters; it stays there |
| `id -> other.part` | the member moves to that part of another member (`-> home` to go back) |
| `a -- b` | a line is drawn from one member to another |
| `id.exit` | the member leaves now |
| `id.type 1-3`, `id.mark 2` | a code block types those lines, or marks one |
| `hold` | nothing changes |

A name after the dot is a pose if the member's `C` line lists it as one and a part if it lists it as
a part; a plan may not use one name for both. `id:name` is a second instance of a member (`tag:bee`,
`tag:guy`). A member appears the first time
a line names it and nobody writes its position, size, colour, duration or easing.

## What the parser refuses

Each refusal names the line and the reason, and the writer gets one more turn with exactly that.
A cast member, pose, part or code block that the plan does not declare. An `@word` its sentence does
not contain. A third change in one sentence. A sentence over 24 words. A value over 14 characters. A
term used before the sentence that marks it, or marked by a chapter that does not own it. A cast
member no chapter uses: in a film being made, that member is left out of the plan instead, unless too
few would be left or an H line names it (`story.trimmed`), since a writer sent back to fit it in spends
a turn on a sentence the film does not need. A member named like a word of the changes (`home`, `hold`).
What code can repair is not sent back: a browser named another way (`Browsers`, `Chrome`); another kind
of application (a spreadsheet, a desktop) is refused, since `excel` and `windows` are one vendor's.
In `film make` and `film redo` (including `redo` on films with figures, and again after `grow` before
writing any grown SVG), each candidate chapter is staged in memory inside the writer's repair loop
(three rounds via `WRITERS = 3`, each a writer — and its hedge when slow — with one repair turn, and
no second outer retry loop). Each whole validation (waiting for drawings, speech, staging, and
`Lints.keep` in the figure redo path) is bounded by one wall-clock deadline (`make.VALIDATE_WAIT`,
180 s), failing with one line naming what it waited for. Local voice may stream sentences as they are
written (free and cached), while paid voices are never called on candidate drafts; with ElevenLabs,
candidate checks reuse any already-cached sentence in `.cache/voice/` or `elevenlabs_cache/` at zero
API cost and estimate uncached sentences from the voice's measured WPM (`voice.wpm`), word lengths,
and punctuation pauses (`make._estimate_spoken` / `make._estimate_sentence`), so only rare timing
faults caused by natural prosody variance on newly synthesized speech surface in `film lint` rather
than as refusals (and any later `film redo` validates against those cached real timings). In `film make`, `plan.txt` and
`floor.txt` are written once the plan passes (and remain in the folder with `attempts.jsonl` if a
chapter later gives up), while nothing is rendered and no refused chapter's `chN.txt` or newly drawn
`cast/<id>.txt` is published; a refused or stopped `film redo` writes nothing to the folder (drawing
cache included) beyond `attempts.jsonl`. Redo requires correcting existing visibility faults
throughout the rewritten chapter, including untouched sentences. Prompts include the 48 px numbers and
crowd limits only for films with the 48 px `floor.txt` record, while standing-name and hidden-part
instructions go to all films. Three staged faults are refused by
`stage.check_timeline` / `stage.timeline_faults`, which decide them directly from the staged timeline
using the renderer's own functions (`presence`, `shifts`, `_label_words`, `_pieces`, `FADE`, `LINK`)
as a single source of truth shared with `film lint`: lighting a hidden or absent part
(`lit_hidden_part`), moving to a hidden or absent target or linking to an absent member
(`hidden_target`), and lighting a label part that has no words at that moment (`lit_empty_label`).
Inside the same validation callback in `make` and `redo`, `sync.chapter_refusals` enforces four
word-picture agreement refusals from the same staged timeline: speaking a written figure outside
non-quantity spans (a decimal, scientific notation, scale suffix, sign including leading `+`, any
attached or separated unit from the unified unit table, or two or more digits), a spelled-out
decimal, or a non-version spoken dotted digit run that does not appear visibly on screen as an
equivalent quantity during that sentence (`unshown_value`), lighting a visible drawing
part shaped as an empty text container — bracket, pill, rounded box, or tag — with no words yet
(extending `lit_empty_label`), leaving a drawing member's declared `label` visible in a chapter
with no words in any sentence in which the member is visible (`wordless_label`, refused only for a
member whose C line quotes words or declares a words-holding part — the same test `unquoted_words`
uses; for every other member, and for a label empty for some sentences before receiving words later
in the chapter, the finding stays lint only, and its example names the member's words-holding part
or declared label part, never a pose), and dropping a drawing part's held value across a chapter
boundary (`lost_value`). Lint-only sync checks (`small_subject`)
are kept in `sync.LINT_ONLY_SYNC_IDS` rather than `story.REFUSAL_IDS`. When the first answer is refused for a recoverable 48 px layout size
shortfall (`unreadable_text`), validation stages once more with `allow_shortfall=True` and reports
any visibility (`stage.check_timeline`) and sync (`sync.chapter_refusals`) refusals in the same
message so the single repair turn can mend all of them at once; the repair acceptance rule itself is
unchanged (only eligible size shortfalls between 34 and 48 px are waived on repair, never visibility
or sync refusals).
Reading or staging text already on disk (`render`, `staged`, `from_disk`, `sheet`, `still`, `score`,
`inspect`) does not refuse on any of these so existing films keep rendering; `film lint` reports them
on any film as findings with the same rule ids. On `film make`, plans that declare `F` figures
are validated at 48 px inside the plan repair loop before `plan.txt`, `floor.txt`, or `cast/<id>.svg`
is published. Where the stage cannot fit all words on screen at a 48 px film's floor (`stage.FLOOR`,
recorded in `floor.txt`) without shrinking, or where any visible stage-set text (label, member value
pill, part value pill, numbered-part number, or code line) overlaps another text or leaves its view
frame after pose, docking, and camera transforms, `stage.stage` refuses (`unreadable_text`) and tells
the writer to remove things (fewer members on screen at once, shorter words, removing values or
numbered parts, or a larger size class), never to shrink. Across five real `film make` runs with the
defaults (`vs1`–`vs5`), writers always repaired hidden-part and empty-label refusals in one turn,
whereas refusing layout shortfalls forever caused `make` to give up with no film (vs1, vs2, and vs5
after 214 s; vs4 needed 15 attempts and 204 s). To guarantee a film is always made, `unreadable_text`
from stage layout at 48 px gets one repair turn: it is refused on the writer's first answer as before,
and if the repair turn stages with no refusal other than layout shortfalls between `TEXT_MIN` (34 px)
and 48 px (never overlapping, clipping, or leaving the frame), the chapter is accepted via an explicit
`allow_shortfall=True` parameter on `stage.stage` (never a global). Every accepted shortfall is
recorded on the accepted attempt in `attempts.jsonl`, reported by `film lint` under `unreadable_text`
(naming member, beat, and pixel size; classified under `"look"` in `score.RULES`), and announced by
`make` as one line per affected chapter (`chapter N: K labels under 48 px (...): see film lint`).
Every later staging of an accepted folder (`render`, `redo`, `lint`, `sheet`, `still`, `inspect`,
`score`) passes `allow_shortfall=True` explicitly so `film render` always succeeds and produces the
exact same frames as `make`. Stage text below `TEXT_MIN` (34 px), overlapping or out-of-frame text,
writer-drawn figures with text under 48 px, and the three visibility/empty-label faults
(`lit_hidden_part`, `hidden_target`, `lit_empty_label`) remain hard refusals on both first and repair
turns.

## What the stage decides (and nobody writes)

- **One place to look.** The members a sentence changes are lit; every other member on stage goes
  quiet.
- **Nothing outstays its words.** A member appears at its first mention and leaves at the end of the
  beat that mentions it last. Words written on a member (its name, a value in its label, the words a
  sentence put on one of its parts) are part of the member, not callouts: they stay while it does,
  until a later value replaces them. A value shown as a pill under a member with no label lasts its beat.
- **Words on their things.** A member with a label has its words in it, never beside it: an instance's
  name (`card:dog` says dog) or a member's standing name from quoted words in its C line (`"fix flat
  tyre"`) with its latest value beside it, or a member's latest value when it has neither. Films made
  with `film make` record `48` in `floor.txt` (`stage.FLOOR`, read once per command by
  `stage.read_floor` / `make.folder_floor` and passed to the stage, the figure check and lint): no
  stage-set words or figure texts are under 48 px at 1080p (labels, value pills, part numbers, part
  words, code panels, title cards; a phone shows the frame at a third, 16 px); where words would fall
  below 48 px, the stage raises a member's size class automatically (`small` -> `medium` -> `wide`:
  the stage decides, nobody writes it), grows the member, then its host; when a crowded row still
  cannot fit inside `SAFE` with `GUTTER`, `_layout` tries `_layout_tight` in order — first using the
  frame's spare margins (`TIGHT_MARGIN`, 28x18 px) and tighter gaps (`TIGHT_GAP`, 20 px) in a single
  row (growing short bands like a `wide` member into spare height up to `TIGHT_GROW_H`), and if a
  single row still cannot meet every need, splitting across two rows (contiguous splits first, then
  order-preserving two-row partitions when arrival order interleaves tall and short members) — before
  stepping out any member that the beat's sentences neither name nor point at and that only stays over
  from an earlier beat (including code blocks and unnamed host-with-guest groups), and refuses
  (`unreadable_text`) on the first attempt if words still cannot fit at 48 px without overlapping or
  leaving the frame. When called with `allow_shortfall=True` (on the writer's repair turn and on
  subsequent stagings of an accepted film), `reframe` lays the beat out at the largest size from 47 px
  down to `TEXT_MIN` (34 px) that fits without overlap or clipping (including host spread shortfalls
  where a host's parts and resting members cannot sit apart at 48 px, relaxing unfulfillable host-spread
  needs when resulting words are `>= 34 px` while still checking actual rendered text overlap, bounds,
  and the 34 px floor), attaches every resulting `< 48 px` `Shortfall` to `Timeline.shortfalls`, and
  still refuses anything that drops below 34 px, overlaps, or leaves the frame. In a 48 px film, a
  resting guest with words (`a -> host.part`) rests **centred on the host part it was sent to** (it may
  always cover that part and its own host, and is never refused for overlapping its own host), with every
  candidate position clamped inside the frame's margins (`TIGHT_MARGIN`, 28×18 px), and must not overlap
  any member other than its host nor any other active text: if it would, the stage first moves it, staying
  over its host's box and inside the frame's margins (a position that cannot be both inside the margins
  and clear is rejected as a candidate), away from what it overlaps (and `reframe` first tries widening the
  host to fit at 48 px); then, under `allow_shortfall=True`, scales it down, its words never under 34 px
  (each size under 48 px is recorded as a shortfall as for other words); if it still cannot clear a
  neighbour or fit inside the margins, the stage refuses (`unreadable_text`) naming the member in the way,
  the size reached (`cannot fit clear at 48 px; would need N px` when strict, or `cannot fit clear even at
  34 px` when 34 px still fails), and saying it can leave with `.exit` first. Two or more guests resting on
  one host are placed together by the same rule, inside `TIGHT_MARGIN` and apart from each other. A folder
  without `floor.txt` keeps the legacy numeric sizing (`TEXT_MIN 34`, `VALUE_FONT 40`,
  `NUMBER_FONT 40`, lint's `LEAST_TEXT 34`, figure check at `34`) and legacy `_seats` guest placement
  unchanged byte for byte only so films made before
  8 December 2026 render as they did; standing names and the three visibility/empty-label lint findings
  apply to every film, and changed source may invalidate caches. Application windows keep their own
  rule in every film (`SCREEN_TYPE 18`, `LEAST_SCREEN 18`): a window's text is read in its close shot
  at about 50 px, and a 1600-unit window cannot reach 48 px in a wide shot.
  Legibility sizing (`_legible`) counts standing words plus every written value. A part's words sit
  against the part, on the side away from the member's middle — except in films with the 48 px
  `floor.txt` record, where if the part's drawing is an empty closed box (a `rect`, rounded or not,
  or a closed pill path, holding no other shape and no label of its own, including an inner empty
  field box inside a card), the stage sets the value centred inside that box at the film's floor
  size or larger whenever it fits with the stage's usual inner margin (`cast.FIT` across, `0.72`
  tall) and does not also draw a pill beside or under; when the value does not fit at the floor, it
  goes beside the part as before and the empty box is hidden for as long as it would stand empty
  beside its own words. Also in 48 px films, a value written to a part that is not the label's own
  part (`d.label[0]`) never replaces the words the label is already showing: it sits in or beside
  that part instead. Folders without `floor.txt` keep legacy part-value placement byte for byte.
- **Pieces arrive one at a time.** A part some pose hides that a sentence names (`chain.bead_two
  (valine)`) shows from that sentence on, whatever the pose says, and never before.
- **Things rest apart.** Members resting in one part sit side by side along its longer side in the order
  they came, never on top of each other; a host grows until they fit. A member going to a part of
  something that itself rests in another points: its tip on the part's edge, its body outside it.
- **Where things are.** Places are solved from the members on stage and their sizes: a row in order
  of arrival, with the wide members under it or beside it, or the row as a column, whichever meets every
  member's least size, fills the frame (`FILL`: 70 % on the longer side, half on the other) and draws the
  most. A member keeps its place while it is on stage. Overlap is checked by geometry and is an error.
- **Close shots.** The camera comes close only for a sentence about one part or one arrival; a sentence
  of poses alone, about two members, or the last of its chapter shows the whole stage.
- **Quiet stays readable.** A quiet member's ink keeps 4.5:1 against the paper (`cast.QUIET_INK`) and
  no line is under 3 px at 1080p (`LINE_MIN`), a thin one too. A film may give the first up on its own choice:
- **The ways a film chooses (`E`).** Lighting what the sentence is about is the signaling principle (a cue that
  points at what matters); keeping the rest visible, pushed back, is focus plus context. The ways are for the stage:
  under any E line a drawn figure is drawn exactly as with none, since it leads the eye by its own lighting (the
  owner, of the DNS film without the ways: "It guided the eye well even without the underlining"); a figure that
  wants a line under one word draws that line as a part of its own and brings it on with `draw`. `strong` is a hard
  fade for words only: wherever the stage holds something back (a quiet member, the rest of a pointed member,
  the code lines around a marked one, a quiet code panel), its
  words (code lines, labels, numbers, values) go to `STRONG_TEXT` (a sixth), still there, while every drawing
  (members, parts, outlines, fills, arrows) is drawn exactly as without the way, at the look's own quiet: in every
  pair of a drawing the owner picked the stage's own way. A window on a dark ground is veiled to a third
  (`STRONG_FILL`) with its pointed field on its own body (he picked that); on a light ground its non-lit
  words (or all words when quiet) are held down to `STRONG_TEXT` while the window body stays at `rest` or
  `look.quiet`, and its pointed field stays at full strength. Held words are seen, not read: lint's `tiny` does not hold a text drawn under `lint.HELD` to
  the reading size, and the card still counts it as shown. `underline` puts a line under pointed text in place of
  the ring; a part that is not text keeps the stage's own close ring, exactly as without the way: a line in the accent under the text pointed
  at draws itself left to right over `UNDERLINE` (0.35 s) as the pointing begins and leaves as it ends: a value
  said of a part (its pill or its label), a window's field (a part taller than two lines of its type, a grid, is
  not text), a marked code line's typed text. Films with a floor of at least 48 px underline marked
  code by default. Lower floors keep the band unless the film selects `underline`. A line keeps its band
  until it has visible typed characters. A direction can mark a line of code as a whole. Each line is as wide as the words shown at that moment (the
  value said, "owl" of "owl 7"; a field's value, not its box) and in the accent moved until it keeps 3:1 on what is behind it. A
  block in a window (a grid, a note) keeps its ring too. With either way, a mark ends with its sentence as a point
  does, and pointed text is drawn whole from its pointing's first frame, so its words never dip. Under `strong` a
  member is lit when the sentence names it or it rests in the very part pointed at, not because it rests in a member
  the sentence names; on a dark ground a pointed field is drawn on its window's own body (`PATCH` round it) over the
  veil. Lint's `read` takes the underline as the light for pointed text (its `data-mark` drawn, its point at full
  strength where its ring would be, wholly in view); anything else is read by its ring, as before the ways.
- **What `strong` asks of a film.** It pushes the words of everything a sentence's directions do not name far back,
  so it asks for directions that name what each sentence is about: everything a sentence poses, points at, moves,
  types, writes or shows is lit while it is spoken, and a sentence that singles nothing out (a `hold`, a summing-up)
  holds nothing back. Where the words name something on screen whose words are held back ("owl never moved"), lint says
  so (`unsaid`, under `strong` only), and the chapter's writer, in a film with `strong`, is told the one line
  `writers.STRONG_LINE`. A value an earlier sentence wrote on a member the sentence lights (a part value,
  an unlabelled member's pill, or the value beside a named member's standing/instance name) is held back
  to `STRONG_TEXT` on its own while the member itself stays lit, without double-dimming when the member
  is quiet, and returns to full strength on a `hold` sentence (a member with no standing/instance name
  keeps its primary label lit).
- **Screens are read.** A screen takes most of the row, and pointing at one of its fields takes the
  camera closer than to a drawing (`SCREEN_CLOSE`), so its labels read on a phone.
- **Close, and whole.** The text a sentence points at or types into a field, row, property or message is never
  cut, by its field or by the frame (a neighbour it is not about may still end in an ellipsis). Each window is
  laid out once for the whole film (`film render`, stills and sheets read every chapter), for the widest value by
  measure each pointed part is given, the plan's own among them (`screens.grown`), so it never changes shape at a
  cut. One line is preferred: a field too narrow grows along its line, across the columns to its right where
  nothing stands beside it, else to its column's edge, since a wide empty field is an ordinary sight and a tall
  one is not; only a value no such line holds is set on more lines (`LEADING` 8 units apart), its box taller and
  the items under it lower, so before the text arrives the field shows as a tall empty box. Rows, properties and
  messages wrap the same way. The address bar needs neither: it is as wide as the window, as a real one is. A
  grid's cell and the toolbar's select are not grown: they have no room to give truthfully, and cut a longer
  value as before. A window whose pointed texts all fit is the very same window, so its film is the same frame
  for frame. The limit: a value the plan writes into a window is refused, with its line, its length and how many
  of its characters fit, when one line of it is wider than `LONGEST` (the widest window, 1600 units, less its
  margins): 125 lowercase characters or 73 capital W in a field, 141 lowercase characters in the address bar.
  A value a chapter types is held to `SCREEN_VALUE` (40 characters), which always fits. `render`, `redo`, stills
  and sheets lay windows out for the whole film; `make` stages chapter 1 at once on the window sizes known so far
  so `first ch1.mp4` is not delayed, then once all chapters are written refreshes only chapters whose displayed
  windows grew before joining `film.mp4`, so `make` reaches the exact same film and cache keys as `render`.
- **No word cut at the frame's edge.** A close shot of a window keeps the pointed parts and their labels whole and
  every line of text the window draws (`screens.texts`, read off the drawn window: a wrapped value's every line)
  whole in its view or wholly out of it. It searches from today's closest zoom outward in `SHOT_STEP` (2 %) steps,
  trying at each the centre on the parts and then `SHOT_TRIES` (9) centres each way as far as the parts and the
  window's edges allow, and takes the first view that cuts nothing: shifting keeps it close where widening alone
  would lose type. Where no view down to `NEAR` (and `SCREEN_TYPE`) is clean, it takes the one that cuts fewest
  words. A half of a split keeps the earlier framing. Known: a close shot the camera must leave before it arrives
  (the trial's address field: off at 6.27 s, 1.1 s to arrive, called back at 6.87 s) is still started.
- **A window on a dark ground** keeps its application's light interior: quiet, or beside a field being read, it is
  drawn whole under a veil of the ground's lightness (`VEIL_QUIET`, `VEIL_POINTED`), never faded into the ground,
  which turned it into a grey slab; on a light ground it fades as before. The ring round its field is the look's
  `field` colour, which reads on the window, not on the ground. The ground keeps the look's own colour through a
  close shot: a dark film stays dark. Known: the frozen test excuses a window's label before its term's sentence
  only where its reader reads the label whole, and on a frame in the middle of a zoom it can lose a word ("Item" of
  "Item barcode"; old paper's own zoom reads it whole in 24 of 34 frames), more often on a dark ground; such a
  window film may fail "term introduced before use" until the test's reader is fixed (reported to its writer).
- **Screens are declared.** `film.json` declares a window for all the time any of it can be read
  (`stage.standing`), with its `window`, the box of its outline on the frame as drawn and its labels as drawn
  (`screens.labels`: names, never values), so the test lets those labels show before their sentences (the
  close-shot interface). Whole: still, 8 px inside its view, its outline strong enough to be seen. Loose,
  for a window also declared whole: a close shot, a window coming, going, quiet or on the move, its box
  running anywhere and, when it moves, going in a straight line to `to` over pieces short enough that
  nothing seen is more than `stage.STRAIGHT` px off. A split's halves and a loose entry carry their `view`;
  where two windows would lie over each other, neither is declared for that moment. A film without a window
  writes `film.json` as before.
- **Motion.** A change eases; a move travels on an arc and arrives on its word.
- **Room to breathe.** A short gap after a sentence, a longer rest after a beat, and the last picture
  held for a breath. Each sentence's start snaps up to a whole frame (`1/30 s`, adding at most one frame
  of silence so speech never overlaps); beat clearings follow the next beat's snapped start minus `BREATH`,
  intra-beat pause transitions anchor to `spans[k][0] - GAP`, and code typing counts frames from the
  sentence's start frame. Editing an earlier sentence's words shifts every later sentence by a whole
  number of frames, leaving its frame SVGs byte-equal so its cached video pieces are reused verbatim.
- **Sound.** Typing makes one list of key events; the picture and the sound are both made from it.
  Sound stays per chapter (loudness is measured per chapter) and encodes in parallel across cuts in
  silence on the 1,024-sample AAC grid, clear of key clicks.
- **Seams.** A chapter's length is a multiple of 32 frames and it begins and ends in a twentieth of a
  second of quiet, so chapters join without their sound being encoded again (`frames.ALIGN`). Inside a
  chapter, video pieces cut at content boundaries (lead-in, each sentence's speech and pause, last-sentence
  gap/hold, and alignment tail), each at most 60 frames long, encoded closed-GOP as raw Annex-B H.264
  (pure-static pieces deduplicated to a single 1-frame piece repeated) and joined by stream copy.

Every number behind these lives in one table in `pictures/stage.py` with its reason beside it.

## Figures

Made from the cast, a picture built for one idea (a pipeline with the real names on it, a value that
changes on its way, a row that arrives) comes out as generic boxes. A figure is that picture drawn once,
freely, as one SVG with named parts, and spoken to by name. It is for the polishing pass, which looks at
stills and rewrites; the fast writers are not offered it. Its notation is `figure.py`, its clock and its
frames `pictures/figure.py`.

**The plan** declares it: `F pipe | a key's trip through the hash function`. Its drawing is
`cast/pipe.svg`, and it is a cast member like any other: a chapter must use it, and a `C` line the
chapters no longer use (a member the figure has replaced) must go from the plan, or the plan is refused.

**A whole small one.** The plan's line, `F pipe | a key's trip through the hash function into its slot`;
the drawing, `cast/pipe.svg`:

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">
  <g id="key">
    <rect x="160" y="440" width="300" height="160" rx="16" fill="accent2" stroke="ink" stroke-width="5"/>
    <text x="310" y="545" font-family="Geist Mono" font-size="72" text-anchor="middle">owl</text>
  </g>
  <path id="road" data-draw="" d="M 480 520 L 1400 520" fill="none" stroke="ink" stroke-width="6"/>
  <rect id="slot" x="1420" y="430" width="340" height="180" rx="12" fill="paper" stroke="ink" stroke-width="5"/>
  <text id="name" data-hidden="" x="960" y="760" font-size="56" font-weight="600" text-anchor="middle">hash function</text>
  <rect id="in_slot" data-place="" x="1440" y="450" width="300" height="140"/>
</svg>
```

and a beat of its chapter (the plan's terms include `hash function`):

```
B The key finds its slot.
S A *hash function* turns the key into the number of its slot.
> pipe.show name @hash
> pipe.draw road @turns
S So owl goes along the road and rests in that slot.
> pipe.move key -> in_slot @rests
> pipe.look key, slot @rests
```

The label naming the term starts hidden (`data-hidden`) and is shown on the sentence that introduces
it; shown earlier, by any spelling, the parser refuses it. See a drawing whole before a chapter uses it
with `pictures.figure.whole(figure, cast.look(plan), path)`: a PNG with every part shown, every line
drawn and each place dashed in the accent.

**The drawing.** All geometry is in it, inside its own canvas; the chapter never says where or how large.

- `<svg viewBox="0 0 1920 1080">`: the whole frame. The paper under it is laid by the runtime.
- A **part** is any element with an `id` (lower_snake, not a verb). Put what moves or lights together in
  one `<g id=…>`; a part inside a part goes where it goes.
- `data-hidden` on a part: hidden until a sentence shows it (`data-quiet` dims a part from the start and
  is only for already-introduced carryover from an earlier diagram, never for upcoming parts — use
  `data-hidden` for everything still to come). `data-draw` on a `<line>`, `<polyline>`,
  `<polygon>` or `<path>` with an id: undrawn until a sentence draws it along its length (a curve is
  flattened to be measured); its arrowhead (`marker-end`) comes with its tip.
- A **place** is a `<rect id=… data-place/>`. It is not drawn: a part moved there is centred in it, as
  large as it holds. Draw the place at the size the part should have there.
- **Colours by name**: `ink`, `paper`, `accent`, `accent2`, `muted`, `warn`, a hue name (`red` … `violet`, for a
  colour that is the subject) or `none`, the film's look
  (`cast.look`), so a figure follows its film's ground. Inside `<g data-app="windows">` (or `browser`,
  `excel`) that application's own colours by name (`screens.PALETTES`: `bar`, `body`, `text`, …): a
  window looks like itself on any film's ground, as a screen does, and is still named, never a hex. A name is a
  role, not a hue: `accent` is "this one" and is another hue in every film (`cast.vary`), so it never stands for a
  colour the subject has (red light, a green leaf): that is a hue name's (`red` … `violet`), and nothing else is.
- **Type**: one `<text>` is one line in one style, Geist or Geist Mono, never under the film's floor
  (48 px in new films via `stage.FLOOR`, 34 px in legacy folders without `floor.txt` via
  `stage.TEXT_MIN`) at the size it is shown; measured by the font's own
  advances (`screens.advance`), every character one the font has (its Unicode subscripts too: H₂O).
- **What a text is on**, judged from the geometry as drawn, its letters from their capitals' tops to their
  baseline: on the paper, or wholly on one solid shape (a wash, `fill-opacity` under 1, is the blend it
  is). Across a shape's edge, along a line drawn before it, or on a gradient, it is refused. Nothing drawn
  after it lies over its letters: a filled shape, a line or a ring where its band crosses them, an
  arrowhead with its line; a line not yet drawn covers nothing.
- **Its colour.** On the paper a name is drawn as the stage draws that role in the film's look, a fixed
  table: ink and paper as they are, `muted` as the stage's quiet ink where muted itself would not keep
  `cast.QUIET_INK` on that paper, an accent that would not keep `stage.CODE_SEEN` (3:1) as the ink. On a
  shape it is the writer's colour, held to `CODE_SEEN` against that shape at every sentence's end, and
  refused with what to use ("on accent2 use ink"). Under a `show` or `tint` that changes the ground, tint
  the text in the same sentence: both ease together. Gone quiet, a text keeps the floor against what it is
  drawn on.
- **The allow-list** (`figure.ALLOWED`): every element and attribute a drawing may hold. A `<text>` takes
  `x`, `y`, `font-family`, `font-size`, `font-weight`, `text-anchor`, `fill` (a name), `transform`,
  `data-hidden` and `data-quiet`; it and every group above it is moved and scaled evenly, level or turned
  a quarter (an axis label), never skewed, clipped, masked, faded or spaced. Shapes take the presentation attributes the rasteriser draws (fill, stroke and
  its width, dashes, caps, joins, opacities, markers, clip paths, masks). Anything else is refused with
  what to write instead: `dominant-baseline="middle"` with the `y` its baseline is at, `letter-spacing`
  with "set the words as they are". No text in a marker, mask or definition; no nested `<svg>`; no
  `currentColor`; no number past 10,000; at most 400 elements, 24 deep. A drawing's faults are reported
  together, each with its line. `url(#id)` is the only
  reference.

**A figure beat.** A beat whose `>` lines name a figure shows the figure and nothing else, for the whole
beat. Its lines are `figure.verb …`, `@word` as everywhere, and `slowly` for twice the time:

| Line | Meaning |
|---|---|
| `pipe.show a, b` | the parts appear, or return to full strength |
| `pipe.hide a` | the part leaves |
| `pipe.quiet a` | the part goes quiet, and stays so until it is shown |
| `pipe.look a, b` | look here: these parts (at most 3) at full strength, every other part quiet, until the sentence ends |
| `pipe.draw line` | a `data-draw` line is drawn along its length |
| `pipe.move part -> place` | the part travels on an arc to the place, at the place's size, arriving on its word (`-> home`: back) |
| `pipe.move row_a -> slot_b, row_b -> slot_a` | several identified rows travel to their new places in one change, all arriving on the cue; the writer supplies the permutation |
| `pipe.tint part accent` | the part's shapes take a colour of the film by name (a mass its fill, a line its stroke); its words keep theirs, unless the part is the text |
| `pipe.write text (new words)` | the text now reads that: what goes fades, the letters both share slide so the rest closes up, what comes fades in |
| `hold` | nothing changes |

At most three lines a sentence (`story.FIGURE_CHANGES`): something arrives, a line is drawn to it, a
look at it; with `look`, most sentences need one or two. What a figure shows carries through the chapter,
across stage beats; each chapter starts from the drawing as drawn. A part that has moved is drawn over
what its group draws after it, the one moved last on top, and one resting in a place over the place's
holder. A place drawn inside a part goes where its part goes, and what has arrived in it goes too, until
it is moved again.

**Motion defaults.** A show list reveals peers in reading order (top to bottom, then left to right),
normally 0.42 s apart. Its first reveal starts on the cue; the interval compresses to fit the sentence.
A unique code-styled value or literal already visible elsewhere travels into a newly shown copy, including across figure
seams, from a code literal, and back into a stage label. The source remains when the operation is a
copy. Plain prose category labels and repeated, ambiguous values are not matched. A later reveal is never borrowed as a destination.
A title card interrupts continuity.

A plain rectangular container moved to a larger place grows its width and height independently;
its text anchors travel with it but its glyphs keep their size. Smaller places retain the ordinary
fit behavior. Text replacement keeps matching letters in figures, stage values and replacement fields.
Initial code and field entry still type. Reordering uses the existing move verb with comma-separated
part-to-place mappings: the writer must identify the rows and their final slots, since replacing a
word is not evidence that two rows swapped. Each part retains its identity and existing arc.

Travel duration is `0.45 + 1.35 * log(distance / 120) / log(1000 / 120)` seconds for distance clamped
to 120–1,000 pixels at 1080p. Equal distance ratios add equal time; this interpolates both observed
boundaries without extrapolating beyond them. A move still lands on its cue. Available time begins
no earlier than the current sentence's lead or the part's preceding move. Stage travel waits for its
actor to enter; a figure move never grants a hidden part presence. A shorter window compresses the
journey, even to zero at an immediate deadline, rather than exposing a hidden part or delaying
narration. Automatic layout moves in a rest keep that rest's existing safe window, so they cannot
extend backward under a card. `slowly` doubles preferred figure travel time before these constraints.
Shared copies start on the reveal cue and use the sentence's remaining room. A shared value across a
seam holds at its source until its distance-paced departure, landing as the next view arrives. The usual path is an arc with
monotonic smootherstep easing. When an inline token heads left over its prefix to a row at
least three type sizes lower, it leaves vertically and crosses in the middle of the descent.

A shared copy begins with its source's ink, type and immediate background, including a translucent
code-line highlight. Its small opaque plate and ink morph to the ground look within the first fifth
of the eased path, stay steady through the middle, then take the destination look in the final fifth.
Same-polarity colours interpolate in linear light to keep at least 3:1 contrast. Opposite-polarity
text fades out and back in over the morphing plate within at most 0.15 seconds at either end. One
settled copy frame precedes handover; no added plate or recolouring remains on the destination.
Endpoint text keeps its effective opacity and uses the figure parser's font-weight normalisation.
Filled shapes supply occlusion and flat backdrops, including circles, ellipses, polygons, polylines
and straight-edged paths. A carry is declined if coverage or a uniform backdrop cannot be proved
(including gradients, patterns, images, filters and unresolved curves); its destination reveals
normally. The code underline is part of the mark and does not change the backdrop.
The cue selects the elements. Stage labels keep their identity within each actor and view
when another actor enters. The landing frame supplies the destination's position, type,
colour, opacity and background. A missing or hidden destination cancels the trip.
The plate must stay inside the picture on every encoded frame and clear the visible ink
in each camera view. HarfBuzz shapes anchored labels in the bundled fonts. A label with
a later write uses its individually placed letters. Each glyph counts where it is drawn,
including quarter-turned labels and later reveals. Moving boxes count even when they follow
a moving slot.

Shows and seams share one clock. When both propose the same copy, the seam holds the old
source through the gap and the show takes over at the cue. A value still in transit cannot
start another trip. Successive legs can share one handoff frame. If separate plates overlap,
both copies fall back to ordinary reveals and the check repeats with the exposed words.
Paths may cross at different times. Only the source element hides its departing token.
The token keeps its space in the line, including in lint's measurements. A retained source
regains its ink when the plate clears it.
Flights are compressed to the incoming view's remaining lifetime. With no room, reveals
and carries land directly at the cue without a flight. Contrast below 3:1 inside the bounded
polarity fade-through is intentional.

**What the stage decides.** Each change's time is the stage's for its kind (`ENTER`, `EXIT`, `FOCUS`,
`LINK`, `MOVE`, `POSE`) and `WRITE`; `slowly` doubles it. A picture comes and goes through the paper:
the one that leaves fades to the ground in the rest after its beat (gone `EXIT` before the stage's own
members leave), the paper covers the stage while its members leave and arrive, and the one that comes
fades in during the breath before its beat's first voice. Never two readable pictures at once, never
during a sentence. Beats of one figure in a row are one picture. Before a figure or a card that follows a
stage beat, the stage holds as its last sentence left it (from `POSE` after that sentence) until the paper
covers it: no camera pulled out, no member brought back. While the paper covers it, the stage is not
drawn, and `film.json` declares no window: its entries end when the paper comes up and begin again when
it is gone; while the stage holds, each window is declared still where it stands.

**A card.** `T Same key, same slot` between two beats, before the first or after the last: one line of
Geist SemiBold at 80 px (`figure.CARD_FONT`) alone on the paper, wholly in for `CARD_HOLD` (2 s), with
no voice. At most `CARD_WORDS` (8) words fitting the safe width, every character one Geist has; never two
in a row; never a term before its sentence. The stage is given the card as a beat of its own holding one
silent sentence (`CARD_SILENCE`, 0.85 s), so the stage's own rest comes before it and after it: nothing
of the next beat begins until its voice does, wherever a card came before it. Each card adds that
sentence and one rest (`REST + EXIT + BREATH`), 3.35 s, to its chapter; the sentences after it and the
chapter's end move later by that much in `film.json`, and the card has no entry there, since nothing is
said.

**What the parser refuses**, with the line (of the chapter, or of the drawing) and the reason: a part,
place or verb the figure does not have; an `@word` not in its sentence; a `data-draw` the runtime cannot
measure; anything outside the allow-list, with what to write instead; a character the font lacks, in a
drawing, a `write` or a card; type under the floor, out of the frame, across an edge, on a gradient, in a
colour that does not read on the shape it is on, or under something drawn after it, as drawn and at the
end of every sentence; two texts that overlap while both can be read (a copy lying exactly on what it
copies reads as one); a term of the plan shown before the sentence that introduces it,
or any later chapter's, at any moment, in one text, in a part's texts read in order or in all of them (a
label on two lines), soft hyphens and invisible characters folded away; a part sent to a place it
carries; a fourth line in a sentence; a look at more than three parts; a beat that mixes a figure with
the stage or another figure. No number limits the parts at full strength at rest: the
invented figures show 13 at once at the end of a sentence.

**A note on a figure.** `redo` shows the chapter's writer the version the note is on and each part of the
figure by name, with what it is, the words it holds and what they lie on (`figure.inventory`), and lets it
name new parts, at most six a note: the drawer (opus, `prompts/figure.md`) draws exactly those, each unseen
until its sentence, before the root's end tag, every earlier byte kept (CRLF too). Each figure is checked
with its own drawing and a fault goes back to its drawer once (`make.grow`); a fault not about a new part is
the writer's, refused before anything is drawn (stand-ins whose faults are excused, `story.parse_chapter`).
Both versions are read by the chapter parser and their sentences aligned by spoken words (`make.lost`,
difflib), the changes of each pair compared as multisets; what the writer's first answer lost of the last
version (a change gone, the same change on another word moved), a last version that does not stage stopping
the redo before the writer is asked, and what `film lint` finds that the last version did not (same
rule, sentence and subject; two are two) go back to it in its one repair turn, and its repair is taken. The one
lint is `film lint`'s, made three times (`make.Lints`): of the last version beside the writer, of the first
answer against stand-ins, of the film as written; the redo's last line says what is gone or moved and what that
last lint newly finds. A note the figure cannot hold is declined with `CANNOT`, a part left out named with
`LEFT`. A note not met stops with one line, the folder as it was. A redo on a film without a figure no longer
fails when the plan declares a member no chapter uses: the other chapters are read against the plan as kept.

**Findings.** What a viewer would see as wrong for a moment (two texts crossing during a move, a shape
passing over letters, words out of the frame on the way, a part arriving while another leaves; not a part
crossing the edges of the places it leaves and enters) is not refused: `pictures.figure.findings(chapter,
plan, spoken=None)` returns (sentence, second, what), word times guessed without a voice.

**The seam.** The stage knows of figures at one place, its last line:
`stage, frame, standing = figure.seam(stage, frame, standing)`. A chapter with no figure beat and no card goes to the stage
as it is and comes back untouched. Otherwise the stage is given the chapter with figure beats as holds and
cards as beats of silence, and the timeline it returns carries the true speech times and the figures' and cards'
tracks, which `frame` draws over it. Whoever stages a chapter (`stage.stage`) and asks for its frames
(`stage.frame`, so `frames.render` and `frames.still`) gets figures without knowing of them.
`pictures/__init__.py` imports the stage first, so the seam is in place before either module is used.

**Cross-chapter figure state.** A chapter after chapter 1 may start with `F <id> continue` (before its first `B` or `T` line) to inherit the closing state of figure `<id>` from earlier chapters — visibility (`shown`/`hidden`), dimming (`quiet`), drawn lines (`drawn`), tints (`tint`), moved positions and draw order (`at`), and written text (`text`), with transient `look` highlights cleared — eliminating duplicate `arch2.svg` copies. `figure.carried_states` folds chapters in order, `pictures.figure.tracks` and `Timeline` seed carried initial state so every consumer (`draw`, `still`, `sync`, `score`, `lint`) sees it uniformly, and `make.build._pic_input_digests` hashes the canonical carried state payload (`figure.state_payload`) into `carried_figures` so upstream closing-state edits invalidate downstream chapters while preserving early cutoff and leaving untouched earlier chapters cached.

**Curated technical icons (`film/icons.py`).** Figures may place any of 15 built-in geometric vector icons (`database`, `server`, `browser`, `queue`, `lock`, `cloud`, `cache`, `file`, `terminal`, `user`, `key`, `network`, `clock`, `gear`, `mail`) on a 48×48 optical grid using semantic roles (`accent2`, `ink`, `paper`) via `<g id="..." data-icon="<name>" data-x="..." data-y="..." data-size="..."/>`. `figure.parse` expands `data-icon` into standard allowed SVG primitives at parse time before validation, so hit-testing, dimming, tinting, 48 px legibility checks, and `film-raster` work with zero special cases.

## The parts

The package is `film`, and its modules are named for what a film is made of. Each has one job;
nothing else reaches into it.

| Part | Job | In → out |
|---|---|---|
| `story` | the plan and chapter formats, their parser, and the refusals above | text → `Plan`, `Chapter` |
| `writers` | model calls: started ahead, streamed, a second attempt for a slow one, one repair turn | prompt → text |
| `cast` | the drawing notation, compiled to shapes; poses; what code enforces on a drawing | text → `Drawing` |
| `screens` | the screen notation, laid out as a window in its application's colours; a `Drawing` with a box a part | text → `Screen`, `Drawing` |
| `figure` | a figure's drawing and `>` lines read and checked; the state after each sentence | SVG, lines → `Figure`, `Change` |
| `words` | the voice (local Kokoro pool by default, opt-in ElevenLabs per film); sentences in, audio and word times out | sentence → samples, word times |
| `pictures` | `stage`: who is where, when, as a timeline. `figure`: figure beats and cards on the clock, drawn over the stage. `frames`: a timeline to pixels to a chapter file | `Chapter`, drawings, word times → `chN.mp4` |
| `sound` | key sounds on their frames; the chapter's audio track | events, speech → samples |
| `folder` | the film's folder, the cache, the manifest, the join | chapters → `film.mp4`, `film.json` |
| `make` | the order of work: plan, fan out, assemble, announce | request → `first`, `film` |
| `lint` | what a viewer would see wrong in motion, as rules over a staged chapter | timeline → findings |
| `sync` | word-picture agreement checks over the staged film (`unshown_value`, `wordless_label`, `lost_value`, `small_subject`, plus empty-container `lit_empty_label`) | timelines → refusals and lint findings |
| `qc` | a language model inspects each chapter's frames (and video with `--listen`) for faults of fact, legibility and timing | `Chapter`, timeline, drawings → `QcReport`, `qc.jsonl`, `faults.txt` |

The command is `bin/film make --request … --minutes N --out DIR [--audience TEXT] [--ways WAYS] [--voice VOICE] [--qc | --no-qc] [--qc-rounds N] [--listen]` and `bin/film redo --film DIR --chapter N [--note TEXT] [--qc | --no-qc] [--qc-rounds N] [--listen]`, as `verifier/INTERFACE.md` fixes them, alongside `bin/film qc DIR [--chapter N] [--listen]`. `--audience` is one sentence on who watches and what they already know; it reaches the plan and chapter writers through the `{audience}` place in their prompts, which is empty without one, so their prompts are then exactly as before.

## The voice (`words.py`)

By default a film speaks with the local Kokoro voice (162 words a minute); without `--voice` (and with no `voice.txt`), what stays the same is the writer's limits, the prompts, the sentence-audio cache key (`.cache/voice`), frames, sound, and what `render` prints (chapter and drawing caches include the tool's own source hash by design, `folder.code()`). What changed for every film: text read from disk is held to one fixed range (115 to 185 words a chapter, 70 per beat), so a local chapter of 115 to 139 words that was refused before now loads and gets the `words` lint finding; and a cache that cannot be written ends in one line instead of a traceback. `--voice elevenlabs` (`spuds` default, `elevenlabs:jon`, `elevenlabs:max`, or `elevenlabs:<voice id>`) selects ElevenLabs `eleven_v4` (no speed control; `stability=0.5`, `similarity_boost=0.75`) and records the choice in one editable line in `voice.txt` that `render`, `redo`, `sheet`, `still`, `lint` and `score` read back; only an absent `voice.txt` means local (a present file that cannot be read as a voice is refused in one line naming `film render FOLDER --voice <local|elevenlabs>` to replace it, and `render --chapter` refuses a change of voice). Every paid response is validated (non-empty audio, exact single-character alignment, finite ordered timestamps) and stored under a per-key cross-process lock (`fcntl.flock`, 120 s timeout) in `<film>/elevenlabs_cache/` keyed by the first 16 hex characters of `sha256(json.dumps([voice_id, body], sort_keys=True))` (with `previous_text`, never `next_text`), while `.cache/voice` and `.cache/chapters` include the engine and voice settings so local and ElevenLabs audio never collide; on error, answers already asked for get 60 s to arrive and be kept; a hard kill, or an answer slower than that, can lose at most two paid sentences. Across 59 real ElevenLabs answers, 58 ended up to 0.080 s past the audio, so timestamps up to 0.1 s past the audio are clamped to the audio length and anything further past is refused. Writers in `make` and `redo` follow each preset's measured pace (Spuds 123 -> 115–140 words / prompt 118–128, Max 133 -> 115–152, Jon 144 -> 124–164; unknown ids take 123; lower limit never under `checked.WORDS_PER_MINUTE`, 115), and `film lint`/`film score` report chapters outside their voice's range under `breath` (`words`).

**Local pronunciation.** Each line of a film’s `pronunciations.txt` is a JSON object with `chapter` and `sentence` (both one-based), the full spoken `text`, the zero-based character `offset`, the exact `word` and its Kokoro `sounds`. A changed sentence or a different location leaves the entry inactive. The client checks that Misaki accepts the markup, for example `[live](/lˈɪv/)`, without changing any other token. The marked sentence goes to the existing pool and supplies both local cache keys. Unaffected sentences keep their old keys. Alignment, directions and the displayed script use the original words. ElevenLabs ignores the file.

**Kept local speech (`kokoro_cache/`).** Fresh Kokoro synthesis cannot be promised bit-identical on every CPU: the network predicts fractional sound durations that `words.py` rounds to whole steps (`np.round(dur[0])`), so a value within parts in 10,000 of a half-step can round the other way under another CPU's arithmetic ordering and shift every word time and frame after it. To keep "same input, same output" across machines, a film folder may keep its local spoken sentences as input in `<film>/kokoro_cache/`, beside and modelled on `elevenlabs_cache/`: one stdlib xz-packed file per sentence (`<key16>.xz`, where `<key16>` is the first 16 hex characters of `sha256(text)` of the sentence sent to the pool, including any local pronunciation markup), holding a `VSK1` JSON header (`text`, semantic `identity`, producer `provenance`, `samples`, non-empty ordered raw `tokens`) and the samples rounded once to signed 16-bit integers (`np.round(x * 32768).clip(-32768, 32767)`) and first-differenced mod 2¹⁶. The kept `identity` holds `KEPT_VERSION` (raised by hand when pronunciation, chunking or word-timing semantics change), voice name, speed, `ONNX_REPO`, `ONNX_REV`, `KOKORO_REPO`, `KOKORO_REV`, `RATE`, and `STEP` — excluding Python source text, `THREADS`, `IDLE`, and package versions, so comments, thread counts or timeouts never stale kept input (`.cache/voice` keeps `raw_key()` unchanged). `provenance` records the `onnxruntime` and `misaki` versions and CPU model name that produced the entry and is never compared. Kept speech is written only on request (`bin/film render DIR --keep-speech`, refused for ElevenLabs films), under a per-entry thread lock and cross-process `fcntl.flock` held across existence check, synthesis, and atomic publish (matching `elevenlabs_cache/`): a writer never replaces an entry published meanwhile and renders from the entry actually published, using the 16-bit samples (`int16 / 32768.0`) so it and every later render from `kokoro_cache/` are byte-equal; without the flag and without `kokoro_cache/`, everything is byte-equal to before. Whenever the local voice is asked for a sentence and `kokoro_cache/` holds it, every speaking command (`make`, `redo`, `render`, `lint`, `score`, `sheet`, `still`, `inspect`) reads it as float32 (`int16 / 32768.0`) before `.cache/voice` and before the voice pool, synthesising nothing; decoding reads exactly one xz stream through `LZMADecompressor` (`eof` required, no `unused_data`) with explicit named limits (`KEPT_MAX_COMPRESSED` = 8 MiB, `KEPT_MAX_DECOMPRESSED` = 64 MiB — over ten minutes of 16-bit speech at 24 kHz, `KEPT_MAX_HEADER` = 1 MiB, `KEPT_MAX_LZMA_MEM` = 64 MiB). A kept file whose identity differs from the current one is refused in one line naming the file, what differs, and the repair (`delete <folder>/kokoro_cache and run: film render <folder> --keep-speech`), never treated as a miss; any damaged entry is likewise refused in one line naming it and never silently resynthesised over; an absent sentence is an ordinary miss. The public five-chapter fixtures commit their `kokoro_cache/`, and `tests/fixtures/kept_speech_digests.json` (rewritten by `tests/fixtures/pin_digests.py` and checked by `test_kept_speech_svg_and_sound_digests_match` with the voice pool unreachable) pins their frame SVG and sound digests from that kept 16-bit speech — these digests come from the kept 16-bit samples and therefore do not equal earlier fresh-synthesis digests (`f7243bb`).

## QC (`qc.py`)

Measured checks (`lint.py`, `checked.py`) see timing and geometry only; they cannot tell whether a frame shows what its sentence says. A language model is poor at judging which of two versions is nicer (taste), and good at spotting concrete faults of fact, legibility, and timing. So QC finds only faults someone can point at in a frame (or hear in the sound when listening to video), never taste, and never picks between versions.

Three design decisions settle its name, default behaviour, and fault ids:

1. **The name.** "Look" keeps the film's visual style (`cast.Look`, the plan's `L` line) alone. The inspection pass is **QC** — post-production's term for checking a cut for technical faults and reporting each with its timecode, never taste — and its optional video-with-audio pass is **the listener**. Its record is `QcReport`, not `Check`, because "check" already means any rule run by code that reports a fault (such as lint or parser refusals).
2. **The rewrite round is off by default.** On the command line, `make` and `redo` default to `--qc` with `--qc-rounds 0`: QC runs once after each chapter is rendered, writes `qc.jsonl` and `faults.txt`, and prints the standing faults without rewriting anything (the Python entrypoints `make.make` and `make.redo` default to `qc=False, qc_rounds=0` so existing direct tests never start QC). Rewriting stays behind `--qc-rounds N`; `--no-qc` skips QC altogether (`--no-qc --qc-rounds N` with `N > 0` is refused, and `--looks` is removed). **Why:** in three real makes the rewrite round improved none of six chapters and cost about 100 s a make, while writers repair a refusal with an id in one turn.
3. **The six fault categories.** Each id names what is wrong and is never a thing's noun: `unshown` (was `not_shown`), `wordless` (was `empty_words`), `unreadable`, `mistimed`, `empty_frame`, and `misspoken` (was `voice`). `empty_frame` stays distinct from `film lint`'s `empty` (`checked.py`), because `checked.empty` fires only on a literally blank screen (under 0.3% inked pixels across speech), whereas QC's `empty_frame` means the subject is missing or too small to identify or follow what the sentence explains.

- **What it is shown.** For each sentence of a chapter (`qc.choose_frames`, raising on any sentence/timeline count mismatch), the frame at its start, its middle, its end, and the frame just after each non-`hold` direction's cue has landed — taken directly from `timeline.cues`, which staging (`stage.py` via `direction_landing` and `pictures/figure.py` via `_event_done` / `diagram_landing`) populates from the renderer's own computed landing times (including actual typed-character frames plus one, delayed term-gated values, and `LightInDiagram`'s `FOCUS` duration). Within a sentence, frames are ordered chronologically and any frame whose SVG is identical to the previous kept frame in the same sentence is dropped. Frames are laid out by `frames.labelled_sheet` (the existing `film-raster` + `ffmpeg` PNG pipeline, with no new binary) on 1920×1080 sheets of at most `frames.QC_SHEET` (six) frames (3 by 2), each frame 640×360 px (so 48 px film text stays readable) with an unobstructed label bar above it (`s7 41.2s start`, `s7 43.0s cue`). Before embedding tile `k`, `frames.labelled_sheet_svg` prefixes every SVG `id` in that tile with `qc-k-` and rewrites `url(#id)`, `href="#id"`, and namespaced `*:href="#id"` references so tiles cannot share masks or definitions. With the sheets goes a text prompt (`prompts/qc.md` plus film metadata): the film's request and audience, and for every sentence of the chapter its 1-based number, spoken words, start and end in chapter seconds, and directions as written.
- **What it may and may not judge.** Six fault categories: `unshown` (sentence names or describes something missing or contradicted on screen), `wordless` (a box, label or field that should hold words and is empty), `unreadable` (overlapping, cut-off, or too-small text/shapes, judged at the original film frame size rather than contact-sheet reduction), `mistimed` (picture changes too early or late for the words, or contradicts them), `empty_frame` (the subject is missing or so small that the viewer cannot identify or follow what the sentence explains; empty space or a small subject alone is not a fault), and `misspoken` (only when listening to video with sound: mispronounced or wrongly stressed word, odd pause, or cut-off sentence). Every fault carries `sure` (`true` only when the supplied frame or audible passage directly demonstrates the fault and a concrete harm to understanding; `false` means "likely" for inferred transitions, unsampled intervals, or uncertain readings), a plain `what`, and a one-to-two-sentence `note` in the tool's vocabulary. Style and taste are explicitly excluded.
- **The call, deadline, and parsing.** One call per chapter (`qc.qc_chapter`) to the `claude` CLI using `QC_MODEL` (same default as `writers.MODEL`), started through `writers.start` with `--input-format stream-json` and `--output-format stream-json`, sending each sheet PNG as a base64 `image` content block ahead of the prompt text so no tools are needed. One overall deadline `QC_DEADLINE` (300 s) bounds sending the request, receiving the result, and the repair turn for both QC and the listener; on timeout the process is killed and reaped with both pipes closed. `qc.parse_answer` accepts one JSON object (`{"faults": [...], "clean": [...]}`), optionally enclosed in one complete JSON code fence (rejecting any other surrounding prose), validates sentence membership against the chapter's sentences, and checks times against the chapter duration with `TIME_TOLERANCE` (0.1 s). A reply that fails to parse is asked for once more on the same process; a language model call that fails twice, times out, or cannot be reached records an error on its `QcReport` and returns without failing the film.
- **`--listen` and merging.** When `--listen` is given and `agy` is on `PATH` (otherwise refused in one line before anything is made; without `--listen`, nothing calls `agy`), the listener (`qc.listen_chapter`) runs in parallel watching `chN.mp4` with its sound (`agy -p <prompt> --model gemini-4-neon-high --print-timeout 0 --output-format json --disable-slash-commands --add-dir <dir>` with `cwd=<dir>` holding `chN.mp4` and `prompt.txt`, and the absolute video path in the prompt), decoding the CLI JSON envelope (`decode_agy_envelope`, matching `verifier/judges.py`) and allowing `misspoken` faults. `qc.merge_reports` preserves each component's success or failure: a partially successful `QcReport` reports available faults, while `complete` is `False` so `should_keep` never approves a rewrite against a fully successful `QcReport`. When both succeed, duplicates on `(sentence, category)` are removed (promoted to `sure` if either QC or the listener is sure) and the two sources' faults are interleaved by their rank in their own lists (first of each, then second of each, frame QC first) so neither source's lower-ranked faults displace the other's top findings.
- **QC and optional rewrite rounds in `make` and `redo`.** `film make ... [--qc | --no-qc] [--qc-rounds N] [--listen]` and `film redo ... [--qc | --no-qc] [--qc-rounds N] [--listen]` default on the command line to `--qc` and `--qc-rounds 0` (the Python entrypoints `make.make` and `make.redo` default to `qc=False, qc_rounds=0`). Chapters run QC concurrently as soon as each chapter finishes rendering — after `first ch1.mp4` is announced for chapter 1, and without waiting for other chapters. When `--qc-rounds` is `0`, each chapter runs one QC pass (`chN qc 1`), records its `QcReport`, and performs no rewrite. When `--qc-rounds N` (`N > 0`) is given, if a QC pass finds sure faults and rounds remain, `qc.notes_for` builds one single-line note starting with the fixed guard sentence (`QC_REWRITE_PREFIX`: `"Keep every direction that already works; change only what these notes name, and do not add members to a beat."`) followed by at most `QC_NOTES` (3) sure faults' notes (likely faults never trigger a rewrite) and runs a **bounded rewrite round**: one writer (no hedging), its first answer and up to three repair turns (`make.QC_REWRITE_REPAIRS`, 3), under one overall deadline (`make.QC_REWRITE_DEADLINE`, 150 s) covering writing and validation (a person's `film redo --note` keeps the full `WRITERS = 3` effort with one repair turn each and `VALIDATE_WAIT = 180` s). The QC and rewrite deadlines bound the language models' calls, not the renderer (`film-raster` or `ffmpeg`, which hang `make` with or without QC, as before). Each repair turn receives the refusal as in `make`, and the size-only acceptance rule (`allow_shortfall=True` for layout shortfalls `>= 34 px`) applies after the first repair turn. Before each round, `Folder.snapshot_chapter` saves exact bytes of `chN.txt`, `plan.txt`, `cast/`, `chN.mp4`, and `.cache/chN.from`. If no answer is accepted (refused after its repair turns or timed out), `Folder.restore_chapter` leaves the chapter byte for byte as it was, one line says so, `qc.jsonl` records the round as not kept (`kept: false`) with the reason, and no follow-up QC pass is made (the first `QcReport` stands in `faults.txt`). When the rewrite is accepted, the chapter is re-rendered and inspected once more; if the follow-up QC fails, is incomplete against a complete `QcReport`, or has more sure faults than before (`qc.should_keep`), `Folder.restore_chapter` restores the chapter byte for byte and prints one line explaining why. The round from snapshot to acceptance runs under a rollback guard so any earlier exit — including `asyncio.CancelledError`, `KeyboardInterrupt`, or an exception in staging or the follow-up QC pass — restores the chapter before re-raising. `attempts.jsonl` keeps every attempt of a round whether kept or not, and `.cache/` entries are content-addressed (so a not-kept round's entries are unused rather than wrong, while `.cache/chN.from` is restored so `film render` rebuilds nothing). A clean chapter is not rewritten, and there is no extra QC pass after the last round. Before joining `film.mp4`, any accepted round refreshes all chapters through their content input keys so other chapters sharing a grown figure, window, or plan change are rebuilt and `film render` afterwards rebuilds nothing. `film.mp4` is joined once after all chapters' rounds. `times.jsonl` and the closing "waited longest" line record `chN qc 1`, `chN redo 1`, `chN qc 2`. At the end of `make` and `redo` when QC ran, the standing faults and closing `qc:` line (`qc: added <s> s to wall-clock time (total <s> s, without qc <s> s)`, plus `; ch1 5 -> 5 sure, ch2 5 -> 4 sure` only when `--qc-rounds` is greater than 0) are printed before `film <path>`, so `film <path>` stays the last line that names the film. With `--no-qc`, QC does not run, neither `qc.jsonl` nor `faults.txt` is written, and every output is byte-equal to before.
- **Standalone `film qc` and what is kept.** `bin/film qc DIR [--chapter N] [--listen]` (`qc.qc_film`) verifies every requested chapter against its published render (the same `_built_chapter_ref`, `_pic_input_digests`, and `_input_diff` check `film inspect` uses), refusing (`film: chapter N has changed since rendering; run film render first`) before staging or calling QC or the listener if anything changed since rendering, and staging only the chapters asked for. Every `QcReport` is appended to `qc.jsonl` beside `attempts.jsonl` (chapter, round, checker, seconds, faults, clean sentences, notes sent, whether kept, error, and per-component status when merged) and read back by `qc.read_reports`. Under one thread- and `fcntl.flock`-locked transaction (`.cache/.qc.lock`), `qc.record_and_standing` appends new reports, reads the full `qc.jsonl` history, and atomically writes `faults.txt` from the last kept successful `QcReport` of every chapter so single-chapter and failed passes never erase other chapters' standing faults. Both `film qc` and the end of `make`/`redo` print the standing faults under one summary line with per-pass seconds.

## Polishing: the levers

A polisher changes the text in a film's folder and looks again. Four commands serve it, none of
which calls a writer or a drawer:

- `bin/film render DIR [--chapter N] [--voice VOICE] [--keep-speech]` makes the film again from the folder's text: the same steps
  as `make` after the writing (`make.chapter`), so the same `film.json`. Every text is parsed before
  anything is written, and held to what `make` holds it to: a one-chapter film's narration must name
  what was asked (`request.txt`; the plan's title in a folder made before `make` kept it), and a
  longer film's idle member or unnamed request is noted on stderr, as `make` notes it. A member
  renamed in the plan alone is refused with the chapter's own faults, the lines that name it. A sentence whose words did not change keeps its voice and a chapter
  whose text did not change its cache entry; `chN.mp4` is joined again only when its entry is not the
  one it was made from (`.cache/chN.from`); the record is emptied before the file is replaced and
  written after, so a render killed in between leaves no record and the next one makes the file
  again. With `--chapter N` only that chapter is made, and the film is not joined. A refused render
  changes nothing of the film, though it may add entries to `.cache` (they are keyed by content).
  After a render, `.cache/frames/` and `.cache/sound/` keep the entries the chapter files are made from
  and the three newest others of each chapter (an entry's metadata says its chapter; an edit is often
  taken back), and `.cache/segments/` keeps every `.h264` piece referenced by a kept frames entry (plus
  recent pieces); a killed run's work folders and older entries go once nothing has touched them for ten
  minutes, so a render running beside it keeps its own, and a folder another run removes meanwhile is
  passed over.
- `bin/film sheet DIR [--out PNG]` draws one numbered still per sentence, nine to a sheet of the
  frame's size (each a third of the frame, the size a phone shows, which the stage keeps legible),
  as `NAME-1.png`, `NAME-2.png`… (one page too is `-1`), and prints which file holds which
  sentences, with their words and where each chapter begins. Pages of that name beyond the last
  that this command wrote for this film, and that nobody has written over since, are taken away
  (`.cache/sheets.json` keeps each page's path and digest); any other file is left alone.
- `bin/film still DIR --sentence N | --at SECONDS [--out PNG]` draws one frame at full size: the
  sentence's still, or the frame a player shows at that second (the one that started at or before it).
- `bin/film lint DIR [--chapter N] [--json] [--only IDS] [--texts]` says what a viewer would see wrong in motion, which no
  still shows: one line a finding, `sentence N (S s): what is wrong; what would fix it`, numbered as
  `sheet` numbers sentences. Exit 0 with none (or with `"(lint only)"` notes alone), 1 with hard or
  refusal-class findings (the refusal sync ids — `unshown_value`, `wordless_label`, and
  `lost_value` — plus `lit_empty_label` count as findings like the visibility rules do;
  `"(lint only)"` findings are printed and do **not** change the exit status so no existing fixture's
  lint status changes), 2 when the folder cannot be staged or `--only` names an unknown rule. With `--only
  unshown_value,wordless_label,…`, only the named rules run and each finding prints as
  `<id> ch<N> s<N> <start>s: <message>`. With `--texts`, prints every text visibly on screen during each
  sentence (as plain text or JSON with `--json`) and exits 0.
  Its rules (`lint.py`, each written once; the tests run them too): every part a sentence points at
  is ringed in view at full strength for `READ`, a word said last included; a close shot is not left
  before its sentence ends; the camera moves once a sentence (twice for two fields of one window),
  never swerves before arriving and never goes out and straight back; it never sets off toward a
  member that comes in more than an entrance later, and nothing comes in or lands while it moves
  (except into the shot it is heading for); no close view is held, and no glide set off in a
  sentence, while members move under it; a window pointed at is read at 18 px; members, words, rest
  and fill as the legibility tests have them; something moves in at most 30 % of a chapter's spoken
  frames. A figure's own findings (`pictures/figure.findings`, with the voice's word times) join the
  list in `lint.others`; the stage's rules read the stage's frame alone and say nothing while a figure
  or a card covers it. Over the whole film, `checked.py` reports what the frozen test's measured checks
  would object to, from the plugin's own timeline, frames and word times (snapped to the voiced audio as
  the test snaps what it hears), with the test's numbers and a margin on the safe side: an empty screen
  under speech, a rushed stretch of 15 words, the narration's rate, rests, length, dead air, a picture
  still through its sentences, two things moving far apart, a term written on the stage too early, words
  said twice; and a change that lands so late that a frame from 30-95 % of its sentence (where the
  judges look) more likely shows it before it; and, in a figure, a frame crowded with what earlier
  sentences showed and left at full strength. Its docstring tables which checks the parser, the stage or
  lint keeps. And, on the stage or a figure, a change the text wrote (typing, a value, a
  move, a figure's write) that the film finishes only after the next sentence has begun, which the
  sentence's still shows finished.
- **Word-picture agreement checks (`film/sync/`).** Deterministic checks decided from the staged
  timelines using the renderer's own visibility and text helpers (`stage.presence`,
  `stage._rendered_opacity`, `stage._label_words`, `stage._part_words`, `pictures.figure.moment`) live
  in `film/sync/` (outside `film/pictures/stage/`, which is part of `folder.FRAMES_CODE` and invalidates render
  caches). All refusal sync ids (`unshown_value`, `wordless_label`, `lost_value`, and `lit_empty_label`)
  are registered in `story.REFUSAL_IDS`, and findings use `SyncFinding` / `SYNC_IDS`. Refusal-class checks
  run inside the writer's validation callback in `make` and `redo` (`sync.chapter_refusals`) and exit 1
  in `film lint`; when in doubt a finding is lint-only, never a refusal. Lint-only findings carry
  `"(lint only)"` in their message, print without any `trial:` prefix, and never trigger a refusal or
  change `film lint`'s exit status. Numbered parts' digits count as text on screen whenever the actor is
  visible, matching `stage._member` as drawn without checking individual part opacity. Window fills
  (`screens.slot_lines`) are read after `screens.fit()` / `_wrap()` ellipsis clipping and
  `stage.TYPE_FIELD` typing progress (replacements count whole immediately, matching `stage._screen`),
  and figure writes (`pictures.figure`) count outgoing text only while
  `1 - ease(u / (1 - GONE)) > VIS_FLOOR` and incoming text only once
  `ease((u - GONE) / (1 - GONE)) > VIS_FLOOR`, matching `pictures/figure.py`'s `_written`:
  - `unshown_value`: screen and speech meet as quantities (`Quantity`: `Decimal` value plus canonical
    unit from one unified unit table covering attached and separated units and full-word aliases such as
    `%`/`percent`/`per cent`, `°`/`°C`/`°F`/`degree(s)`, `ms`/`millisecond(s)`, `s`/`second(s)`,
    `px`/`pixel(s)`, `Hz`/`kHz`, `bytes`/`KB`, `m`/`km`, `g`/`kg`). Equivalent displays satisfy each
    other: `1000`, `1,000`, and `1k`; `0.5`, `1/2`, `½`, and `"half"` on screen; `50%`, `0.5`, `1/2`,
    and `"half"` on screen; `1e-3` and `0.001`; `5 ms`, `5ms`, and `0.005 s`; spaced subtraction terms
    (`0.64 - 0.36` satisfies both `0.36` and `minus 0.36`); and leading `+`/`-`/`−` signs
    (`+5`, `minus 0.8`). Pluralized figures after a plural quantifier (`the two 0.48s`) stay unitless
    rather than seconds. A spoken figure introduced by `about`, `around`, `roughly`, `nearly`, `almost`,
    `close to`, or `some` is satisfied by a screen value that rounds to it at the spoken precision
    (`0.48` for `"about 0.5"`), while exact claims require exact equivalence. Ambiguous conversions
    (such as binary `1024 bytes` vs decimal `1 KB`) stay lint-only. Copy identifiers like `k22` and
    `k8` are not standalone numbers on screen. **Non-quantity spans set aside:** quoted
    text and `*terms*` (including unmarked introduced terms), clock times (`12:30`), slashed forms
    (`24/7`, `12/15`), versions (`version 2.1`, `v2.1`, `2.1.3`), a unitless number directly after an
    all-capitals word (`HTTP 404`) or a label/rank word (`base`, `port`, `HTTP`, `error`, `code`,
    `step`, `chapter`, `page`, `line`, `version`, `top`), phone-like strings (`555-0199`,
    `(555) 123-4567`), any bare four-digit integer from `1000` to `2100` with no unit (a year), and
    `"one in 100"` / `"N in M"` odds. **Refusal class (refused in `make` and `redo`):** written figures
    outside set-aside spans (a decimal, scientific notation, scale suffix, sign including leading `+`,
    any attached or separated unit, or two or more digits), spelled-out decimals (`point six`,
    `zero point four eight`, `3 point 5`), and non-version spoken dotted digit runs (`192 dot 0 dot 2 dot 7`).
  - `lit_empty_label` (widened **refusal** in `make` and `redo`, and hard finding in `lint.hidden_or_empty`):
    in addition to `stage.timeline_faults` refusing a `Light` on a drawing's `label` part while empty,
    `sync.lit_empty_container_faults` refuses lighting any visible non-label drawing part shaped as an empty
    text container (pill, unfilled rounded box, concentric framed text box, orthogonal U/C-bracket, or
    empty tag) that has no words on it at that moment, telling the writer to give it words or light the
    member itself.
  - `wordless_label`: flags a drawing member declaring a `label` whose label shows no words across the
    chapter (refused for words-bearing members) or before a value arrives (lint-only).
  - `lost_value`: flags a drawing part that held a value at the end of chapter N-1 and is empty when
    chapter N first shows that member while writing another part of it.
  - `small_subject` (**lint-only**, `"(lint only)"`, never a refusal; measurement in `film/share.py`
    and `script/measure-share`): measures the lit subject's share of the 1920x1080 frame at each
    sentence's end — for a stage beat, the lit members (or their actively lit parts / window fields)
    projected through the camera; for a figure beat, the parts lit by `.look` (else all unquiet
    visible painted elements). Fires one finding per run of consecutive sentences in a chapter where
    the lit subject is narrower than `share.WIDTH_FLOOR` (`0.40`) **and** lower than
    `share.HEIGHT_FLOOR` (`0.40`), so wide horizontal bars and tall columns do not false-hit.

## The scorecard

`bin/film score DIR [--chapter N] [--json] [--save FILE [--why TEXT]] [--against FILE [--cut TEXT] [--added IDS]]` (`score.py`)
sorts lint's findings, and a
few numbers counted from the texts and the timeline, into eight dimensions in the owner's order of importance:
`eye` (the eye knows where to go), `sync` (words and picture in step), `voice` (a person talking, no term before
it is introduced), `breath` (time and space to digest), `picture` (the picture is the explanation), `real` (real
names, not "item 2"), `clean` (nothing the sentence does not need), `look` (it looks made). Every rule of `lint`
and `checked` is placed in exactly one dimension in `score.RULES`, with its reason; a test fails on a rule the
table does not place. The numbers, each with its unit and the better direction: the most things at full strength
at once while speaking, stage members and a figure's innermost parts as its runtime draws them (eye); the longest
sentence in words as spoken, split on white space (voice); seconds without speech a minute and the most changes
landing in any ten seconds (breath); the smallest words on the stage or in a figure, at their size on the frame
(look). Texts shaped like a
stand-in ("item 2") are listed under `real` for the eye and never counted: a real name can have that shape and a
stand-in can lack it. Each number keeps the least move that counts (a member, a word, half a second of rest, a pixel): a smaller
move is the same. Each dimension says what it does not see, which is a judge's (by pairs) and not measured here:
`picture` is almost all that. No model is asked.

A ninth line, `shown`, is not a dimension: what the film says and shows (sentences, words, changes, things on
stage or pointed at or a figure's parts named, distinct values, distinct texts on screen, cards). Values and
texts are counted alike whoever shows them: a value is a text a sentence brings (a member's value, a figure's
write, a figure's text hidden until shown), a text anything on screen; a figure's text never shown is neither. Like
the numbers, the counts are held to the first card too: cut a little each round, they still read `since the first
card: shows less` unless the cut names them. A worse film
can score better by showing less, so any of these falling is reported as `shows less` and fails the round unless
`--cut "changes, values: what and why"` names each count that fell, with a reason of three words or more; the
reason is printed and kept in a saved card. `--added "from_root, from_com"` is its other side, for what the user
asked to be added: a card lists its `ids` (the stage's members, every figure part), and each id named must be in the
film and not in the baseline's; the comparison then counts `most lit` and `busiest ten seconds` without them (a
part not lit, a change that touches nothing else not counted; a named group never hides a part the film before had;
`score.ADDED`), says so in one line, and exits on that. The card keeps every count, and a saved one also carries
the ids added at any round (`added`) and the two numbers without them (`without added`): every later comparison,
the first card's included, leaves them out with no flag. Hard findings and every other number count as before.

The card is printed one line a dimension and `shown`, then the findings by dimension as lint prints them.
`--save` writes it as JSON, the frozen baseline of a polishing round. An existing card is replaced only by a film
that beats it, in one call: `--against` that card, `--save` onto it and `--why` (three words or more); the earlier
card and the reason are kept under `history`, and nothing is saved when the comparison fails. The first card of
the history is the origin: a number worse than it by a step or more, or more findings than it had, fails the
round whatever was saved between (`since the first card: …`), so nothing drifts a step at a time. A baseline
with a number that is not finite, or a count of findings that is not the findings it lists, is broken.
Same means nothing the card counts has moved; whether the film still says the right thing is for the fact check,
the readers and the user's pairs (a filler sentence, a wrong value or a key move made a no-op all read same). `--against` compares
with one and says better, same, worse or appeared per dimension with what moved; a number that becomes none is
worse. A card records its film (`request.txt`, else the plan's title) and the rules, numbers and chapter it was
made with; a baseline of another film, made otherwise (the refusal says which), or not a whole card is refused:
a check may be added, and the baseline is then saved again, never loosened. Exit 0 same or better, 1 worse or
shows less, 2 could not compare. `film score` takes as long as `film lint`, which it runs.

Every refusal of render, sheet and still is `film: <what, where, why>` (a file with its line, and the line
itself, for a text that does not parse; a problem of the plan's, such as a member no chapter uses,
names `plan.txt`), then, where a film exists, `nothing was changed`, and nothing after it. A path
with no film is refused without creating anything; an `--out` in a folder that is not there makes
the folder. Whatever the name `--out` gives, the bytes are PNG.

Stills and lint come from the stage, not the video: `make.staged` builds each chapter's timeline from
the text as it is now, so an edit can be looked at and linted before rendering.

**A sentence's still is the picture that sentence leaves behind: every one of its own changes landed
(its values, poses, moves, arrivals, typing and writes), its rings still lit, its lights on and the rest quiet, and
nothing of a later sentence begun.** It is the film's own frame at the sentence's last word, or at the
moment its last change lands if that is later; where the film never shows that picture because the
next sentence sets off first, it is drawn from the timeline stopped where the next one begins
(`stage.still`, from the `rests` the stage records for each sentence). Whether a viewer has time to
read that picture is `lint`'s question, not the still's. A figure's sentence is the same: its
figure's changes landed, its look on, the figure in full, no later sentence's change begun
(`figure.Timeline.stopped`); a card is no sentence and has no still, and the sentence after it is
seen with the card gone. The polishing commands read a figure's drawing from `cast/<id>.svg` as
`Folder.plan` does; a refusal from it names that file and its line, and editing only it makes again
the chapters that show the figure.

## Judging against the user's picks

Model judges given the owner's written taste, shown his own pairs blind in both orders, sided with him in both on
about two pairs in three, and were steadily wrong on the rest, together as alone. So **a judge may decide a matter
of style in a polish only after it has been scored against this user's own picks, and only for the kinds of
difference where it agreed with them; everything else stays a pair for the user.** Pairwise always, never a score
out of ten, and a change wins only if it wins in both orders: showing each pair both ways round is
counterbalancing, the standard guard against position bias (a judge that favours whatever comes first or second
whatever it shows). `judge.py` makes the blind material and scores the
answers; it calls no model: the polisher runs whatever fresh judge it has. Hand a judge a copy of one set folder
and nothing else: the key and the picks sit one folder away from the sets.

These commands cannot stop an agent that reads the user's picks from disk, and they do not try to. They make the
honest path the only one the tools support, and leave every scoring and every licence checkable afterwards.

- **The picks** are a folder the user keeps outside the plugin: the images and `picks.json`, a list of
  `{"id", "a", "b", "choice", "about", "round", "sure", "note"}`. `choice` is `a`, `b`, `same` or `none`; `about`
  names what the pair differs in, one of the scorecard's eight (`eye`, `sync`, `voice`, `breath`, `picture`,
  `real`, `clean`, `look`) or empty; `round` counts sittings; `sure` is false where the user said so. Every field
  is checked on reading (a non-empty, unique string id; `a` and `b` naming files in the folder; a whole-number
  round; a true-or-false sure), and a fault is refused with the pick and the field.
- **Blind sets** (`film judge blind PICKS --out DIR [--round N] [--seed S]`): `DIR/set1/` holds every pair as
  `NN-first.EXT`, `NN-second.EXT`, in an order shuffled from the seed, and which side is first is dealt as a
  shuffled deck of equal a's and b's, so place favours neither; `DIR/set2/` is set1 with first and second swapped.
  The key (`NN` to pick and side) is `DIR/key.json`, outside both: a judge given one set folder sees two images
  per number and nothing else. The same picks and seed give the same bytes. A folder that already holds a key is
  refused, so no old answer meets a new key, and so is a pick whose two images are different kinds of file (the
  extension would name the side).
- **The strict measure** (`film judge score PICKS DIR NAME`, reading `DIR/set1/NAME.json` and `set2/NAME.json`,
  `{"01": {"pick": "first", "why": …}}`): of the pairs the user decided (`a` or `b`), how often the judge took
  the user's side in both orders. This is agreement with a human rater, the user being the rater, counted only
  where the judge also agrees with itself across the two orders. A coin scores a quarter; one that always says `first` scores none. Printed
  beside it: each order alone, against the user in both, the same picture in both, and the strict measure by
  kind, by round and over sure picks. `same` and `none` picks are counted apart, and so are the same two images
  under a second id (compared by content: they count once); a missing or unreadable answer is named, with a hint
  where it was numbered `1` for `01`, and counts as not agreeing. `score` refuses picks that changed after
  `blind` made the sets (make new sets), and scores one judge name on one set once: a second scoring with other
  answers is refused, since rescoring one changed answer at a time reads the user's choices back. Every scoring
  is appended to `scorings.jsonl` beside `picks.json` (the judge, the set's seed and key, the hashes of the picks
  and both answer files, the strict result per kind), and the table prints how many these picks have had.
- **The licence** (`DIR/NAME.licence.json`, with the paths and hashes of the picks, the key and both answer
  files): for each kind, the counts and whether this judge may decide such a difference. Only sure picks count.
  It may with at least `LEAST` (12) of them, the user's side in both orders on at least `AGREE` (85 %), against
  the user in both on at most `AGAINST` (5 %), and luck under `LUCK` (1 %): the exact binomial chance that a judge
  really right two times in three does at least this well, printed beside each kind. That figure is the p-value
  of a one-sided binomial test, with "right two times in three" as the null hypothesis and 1 % as its level. The share alone rounds in
  steps (at 12 picks it asks 11, which such a judge reaches 5.4 % of the time; at 14 it asks 12, 10.5 %; over
  eight kinds that some kind passes was about 36 %), so luck decides: 12 of 12, 14 of 14, 19 of 20, 51 of 60.
  Now the chance is under 1 % for one kind, 0.77 % at 12 picks, and under 7.7 % that some one of the eight
  passes (6.0 % with 12 picks in each). A sure wrong pick overturns the user's taste unseen where a split one goes
  back to them, so under 20 picks of a kind `AGAINST` allows none. Fewer picks is "not enough picks yet", never a pass.
- **One change** (`film judge pair OLD NEW --sentence N | --at S --about KIND --out DIR`): `film still` of the same
  moment in two folders, blind as `set1/01-first.png`, `01-second.png` and mirrored in `set2/`, the key beside
  with the pair's kind and which came first, drawn from the system's randomness (never from the stills, which
  anyone holding them could recompute); identical stills are refused. `film judge verdict DIR NAME [--licence
  FILE]` reads the kind from the pair's key. Without a licence it prints `ask the user` (exit 4) and that the
  answers are sealed, and never which side the judge took: in a trial the polisher, told the judge's pick, made
  it its own recommendation to the user. How often the judge agreed comes out later, from `score`; a licence
  that does not cover the kind keeps the pick back the same way. The two film folders are kept in the key by path
  only, and may hold other content later, so the key also keeps what cannot go stale: the two stills' hashes, each
  film's request (or plan title) and the sentence's own words on both sides. With a licence, it reads again the picks, key and answer files the licence names,
  compares their hashes, scores that judge again, and refuses (exit 2, with the reason) on any mismatch, a
  hand-written licence among them; then it prints `new` (0) only when the judge picked the new still in both
  orders, `old` (1) when the old in both, `undecided` (3) when the order decided, and `ask the user` (4) when the
  licence does not cover the pair's kind. A missing answer is refused (2). Adding a pick changes the picks'
  hash, so every licence made before it is refused: score again on new sets.
- **The picks grow** with `film judge add PICKS DIR --choice … [--unsure] [--note …] [--new-round]`: only the
  user's own verdict is ever added; a judge's answer is never a pick. It copies the pair in, old as `a` and new as
  `b`, under the next free id with the pair's kind, marked `from` the pair it came from; it refuses a picks folder
  that does not exist and a pair already there either way round. The next `blind` includes it.
- **The judge sits its test on every film.** A licence is only worth something when it is earned on picks the
  user's taste file has not absorbed yet, and the pairs a polish hands back are exactly that. So the polisher has
  its judge answer each pair (`pair`, both orders) before the user picks, and `add` keeps, for every name with
  both answer files in the pair's set folders, which side it picked in each order (`a` old, `b` new, and which it
  saw first) with the pick, under `judges`; answers written after `add` are never read.
  `film judge score PICKS NAME` scores that judge on every pick, in any round, that holds its sealed answers: the
  same table, licence rule and log. One polish hands back five to ten pairs across several kinds, so a licence of
  twelve picks a kind is reached across films, not in one sitting; each answer was sealed before its own pick, so
  each was a fair test when it was made, however many rounds the licence gathers. The licence
  (`PICKS/NAME.licence.json`) says how many rounds it covers and that it came from answers given before the user
  picked. `--round N` scores one round only (`NAME.round-N.licence.json`), a pick of it the judge did not answer
  counted as missing. `verdict` takes either under the same checks: the answers are in `picks.json`, whose hash
  the licence holds.
- **Answers are sealed before the pick.** This makes the judge's test prospective, out of sample: its answers
  are fixed before the outcome exists, the same idea as pre-registration. `add` keeps a judge's sides only when the verdicts log holds a `verdict`
  line for that pair (the hashes of its two stills), that judge and those very answer files, and it records both
  times with the pick (`sealed`, when `verdict` read them; `added`, when the user's pick was put in). Answers
  that were never sealed are kept with no sides, and the round's table says how many were sealed before their
  pick and counts the rest as missing. So the polisher runs `verdict` right after the judge answers, before the
  pair goes to the user.
- **Every verdict leaves a line** in `verdicts.jsonl` beside the picks (the picks the licence names, or `--picks`
  without one): the time, the pair's two still hashes, the kind the pair was made with, the judge, both answer
  hashes, the licence used with its try and what was printed. A licence counts only if it was scored: `verdict`
  accepts it only when a line of the picks' `scorings.jsonl` has exactly its judge, picks hash, answer hashes and
  result, and it scores that line's answers again at that line's try.
- **Tries cost.** Every try is another chance to pass by luck, so the luck limit is 1 % divided by the number of
  tries (the Bonferroni correction for repeated tests): half a percent at the second. A try is a scoring of the
  same set of picks (`picks.json` with the same hash) that could have licensed the kind (at least `LEAST` picks
  of it), by any judge name, this one counted. Scoring one small round is no try, and scoring after the picks have
  grown is the first try on the new set, which the code checks by the picks' hash; the table, the licence and the
  verdict line all give the try.
- **What is not closed.** Deleting the logs, working from a copy of the picks folder, and re-encoding the same
  images so they count twice all still work. They work because these commands do not defend against an agent
  that rewrites the user's files. The logs make an honest run checkable and a dishonest one a matter of forging
  files.

## Polishing

A whole-chapter `film redo --film F --chapter N --note TEXT` rewrites an entire chapter around the note. When a
note applies to one run of sentences, a **scoped note** narrows the edit to those sentences alone:

- **Targeting**: `film redo --film F --chapter N --sentence K[-L] --note TEXT` names 1-based sentences inside
  chapter `N`, and `film redo --film F --film-sentence K[-L] --note TEXT` maps 1-based film-wide sentence numbers
  (as QC and lookers count them) to their chapter and local sentence run without needing `--chapter`. Ranges that
  span two chapters are refused. Without `--sentence` or `--film-sentence`, `film redo` is unchanged.
- **Scoped writing and splice** (`film/prompts/sentences.md`, `writers.sentences`, `writers.splice_sentences`):
  the writer sees the whole current chapter (with numbered `S` lines for context), the note, QC's last report words
  about those sentences when `qc.jsonl` exists, the chapter taste rules (`film/taste.py`), and the direction rules
  reused verbatim from `chapter.md`. It replies with only the replacement `S` and `>` lines for the named run (the
  same count by default, or +/-1 within one beat when needed; never adding, removing or altering `B` or `T` lines,
  and never answering outside sentences). The tool splices those lines back into `chN.txt` so every other line stays
  byte-equal, then runs the full chapter parser, staging, visibility and sync checks (`_validate_candidate`,
  including `lost_value`). Refusals inside the named run go back to the writer in the same scoped repair loop.
- **Cannot be met**: if the writer replies `CANNOT: <reason>`, if a new refusal points at an untouched sentence
  outside the named run, or if all writers and repairs run out, the command prints one line
  (`film: the note cannot be met inside sentences K-L: <reason>`), exits non-zero, leaves `chN.txt`, audio and video
  byte-equal, and records scoped attempts in `attempts.jsonl` (with `scope`) and an unkept row in `polish.jsonl`.
- **Reuse and reporting** (`make.redo_sentences`): unchanged sentences reuse their cached speech pieces
  (`.cache/voice/*.npz` and `kokoro_cache/` or `elevenlabs_cache/`). Video pieces (`.cache/segments/*.h264`) are
  keyed on their frame SVGs and environment key rather than absolute chapter time, so unchanged beats whose SVGs
  stay identical hit the piece cache even when earlier speech shifts their start frame. At the end of a scoped redo,
  the command prints one line per beat (`beat B: unchanged, reused`, `beat B: changed (sentences K-L)`, or
  `beat B: unchanged text, rebuilt (<why>)`) derived from `_build_frames`, followed by the spill list
  (`film/spill.py`: `film: outside sentences K-L nothing on screen changed` or
  `film: outside sentences K-L the screen changed in N sentence(s):` with one line per consecutive run
  of sentences sharing a difference, printed before any word-count lint line — judging nothing and
  never part of any keep rule), and appends a row to `<film>/polish.jsonl`
  with timestamp, chapter, sentences, note, refusals met along the way (`refusals_met`), standing refusals
  (`standing`: always `[]` for a kept answer; the refusals of the last attempt for one not kept), kept flag, duration,
  per-beat reuse, `spill` rows (`[]` when none), and `chN.txt` SHA-256 hashes before and after. QC flags
  (`--qc`/`--no-qc`, `--qc-rounds`, `--listen`) work as for whole-chapter redo.

### QC rewrite rounds (`--qc-rounds N`)

When `--qc-rounds N` is given on `make` or `redo`, QC's rewrite rounds send **scoped notes** rather than rewriting the
whole chapter (`qc.scoped_notes_for`, `make._qc_loop_chapter`):

- **Grouping sure faults**: every **sure** fault that names a valid sentence becomes a scoped note; faults on the same
  or adjacent sentences merge into one note over a run of at most 3 sentences (`qc.SCOPED_RUN_MAX = 3`), splitting
  longer runs. **Likely** faults are never sent. Sure faults naming no sentence are not sent; their count is printed
  (`qc: N sure faults name no sentence and were not sent`).
- **Sequential application, one lint repair pass, and per-note drop**: notes of one round are applied one after another
  through `make.redo_sentences` (each bounded to one writer without hedging, `QC_REWRITE_REPAIRS = 3` repair turns,
  sharing the round's `QC_REWRITE_DEADLINE = 150 s` budget), each validated as a scoped redo is. A note that cannot be
  met is skipped and counted; the whole-chapter QC rewrite path is removed. Immediately after each note's splice,
  chapter lint runs in memory: any new lint finding (not present before the round) sitting on a sentence that note
  changed goes back **once** as a scoped note on that sentence, in lint's own words (message + fix), with
  `repair_of_last=True` telling the writer it is a repair of its last answer (allowing cue-only timing fixes). Each
  lint repair pass logs its own `kind: "lint_repair"` row (`chapter`, `round`, `sentences_changed`, `clean`, `seconds`)
  to `<film>/polish.jsonl` and prints `qc: chapter N round R lint_repair: clean|not clean, sentences changed: ..., S s`.
  If new lint findings remain after that one pass (or sit outside the note's changed sentences), that note alone is
  dropped — restoring its sentences byte-for-byte — while the round's other clean notes remain for judging; dropped
  notes are counted in `dropped` and in the round's printed line.
- **Cheap check first, keep rule, retries, and logging**: after rendering the surviving notes, chapter lint runs
  **before** follow-up QC so a round lint would reject never pays for a QC run. A round is kept only when sure faults
  strictly decrease (`qc.should_keep`: `after.sure_count < before.sure_count`, never accepting a failed or partial
  report against a complete one) and lint finds nothing new. Otherwise the chapter (`chN.txt`, speech, frames,
  `chN.mp4`, `.cache/chN.from`) returns byte-for-byte to its pre-round state, and while rounds remain (`round_idx < N`)
  the next round tries again from that same restored chapter and its same standing faults (without mentioning the
  failed try). Every round appends one row (`kind: "qc_round"`) to `<film>/polish.jsonl` with round number, notes sent
  and their sentences, sentences changed, `skipped`, `dropped`, `unnamed_sure`, per-sentence sure fault lists before
  and after (`sure_before`, `sure_after`: `[{"sentence": k, "kind": ..., "says": ...}]`, or `null` when follow-up QC
  did not run or failed) alongside counts (`sure_before_n`, `sure_after_n`), `spill` rows from kept scoped notes
  (`[]` when none, also printed after each kept scoped note), kept flag, and elapsed seconds.
- **Standalone (`film qc FILM [--chapter N] --rounds N`)**: polishes the rendered film as it stands (no rewrite first,
  chapters one after another) through `_qc_loop_chapter`, re-joins `film.mp4`, writes `faults.txt`, and prints
  `qc: chapter N round R: sure A -> B, kept|not kept, sentences changed: ...[, dropped: D], S s` per round.
  Without `--rounds` (or `--rounds 0`), `film qc` stays read-only and behaves exactly as before.

### Always handing back a film (`make`)

Whenever the **plan** stands, `make` never leaves the person empty-handed (`film/make.py`, `film/folder.py`,
`film/qc.py`, `film/lint.py`):

- **Best refused attempt**: if all `WRITERS` writers and their repair turns are refused on chapter `N`, `make` collects
  every refused candidate (from memory and `attempts.jsonl`), orders them by fewest refusals, and builds chapter `N`
  from the first candidate that parses cleanly (lenient of editorial/quota refusals via
  `story.parse_chapter(..., lenient=True)`, still rejecting broken syntax or invalid directions) and stages with
  `allow_shortfall=True`.
- **Placeholder title card**: if no attempt of chapter `N` can be parsed and staged at all, chapter `N` is replaced by
  a plain ~3-second title card (`PLACEHOLDER_CARD_SECONDS = 96 / 30 = 3.2 s`, aligned to `frames.ALIGN = 32` AAC
  packets) rendered through `pictures/figure.py`'s existing `Overlay(kind="card")` holding the chapter plan's `H` line
  (`head.point`), so `film.mp4` still joins and the gap is visible.
- **Recording and hand-off**: refused chapters are recorded in `<film>/refused.json` (`folder.write_refused`) and
  written into `<film>/faults.txt` (`qc.format_build_refusals`) alongside any QC faults (QC still runs on such films as
  on any). `film lint` reports standing build refusals and placeholder cards (`lint.refused_findings`) and exits `1`;
  `film redo` notes that the chapter stands refused, defaults its note to fixing those refusals if none was given, and
  clears the chapter from `refused.json` (refreshing `faults.txt`) once fixed cleanly.
- **Exit status**: when one or more chapters were built from a refused attempt or placeholder card, `make` finishes
  `film.mp4` and `faults.txt`, prints `film: not clean: chapter N was built from a refused attempt (K refusals), see
  <faults.txt>` (or the title-card equivalent) as its last line, and exits with status `3` (`EXIT_NOT_CLEAN`). A clean
  `make` exits `0` as before; when the **plan** itself fails to stand, `make` gives up with status `1` and writes no
  `film.mp4`.

## The final stage (`final.py`)

Four commands in `film/final.py` (routed by `bin/film`) run the full page-one divergence, detail loop, and viewer-note workflow without giving any language model shell access to the film tool:

- `bin/film sketch --request TEXT --audience TEXT --minutes N --out DIR [--families LIST]` writes `premise.md`, chooses three distinct teaching spines in `spines.md`, runs three language-model families in parallel in `sketch-{a,b,c}/` (with lint/render and repair turns run by `final.py`), builds `sheet-{a,b,c}.png`, runs a blind judge in `judging/` -> `prediction.md`, and writes `sketches.md`.
- `bin/film detail DIR --pick a|b|c [--note TEXT] [--rounds N] [--director NAME] [--writer NAME]` stops if `DIR/final/` is nonempty and suggests `film resume DIR`. An empty directory is reusable. The command appends any `--note` verbatim with the UTC date to `his-notes.md` before recording the pick or creating `round1/`. An interruption before the pick can leave a repeated note on retry. Every writer and director gives these notes highest priority. The command keeps `premise.md` unchanged, records the pick, `Writer: NAME` and prediction match in `pick.md`, indents note continuations so only a top-level `Pick:` selects a sketch, rebuilds `sheet-<pick>.png`, and loops from `DIR/final/round1/`:
  1. Each round copies `previous/film` (with `film.mp4`), `previous/sheet.png` when available, `premise.md`, and `reference/` (`TASTE.md`, `GLOSSARY.md`, `DESIGN.md`, off-topic examples, plus `reference/his-notes.md` when `DIR/his-notes.md` exists) **before** the director runs.
  2. `--director` selects the same family for direction and teach-back. GPT (default, `gpt-6.3-astra`) receives each MP4 via Codex `-i PATH` followed by `-C DIR -` with the prompt on stdin and watches it through the hosted video tool. The attachment path is relative to the task folder, prefixed with `./` if it starts with a dash. GPT refuses videos outside that folder or with a comma in the relative path. Gemini (`--director gemini`) reads the path from the prompt. Both watch the whole cut with sound, sampling motion densely, at `previous/film/film.mp4` for notes and at `teach-back/film.mp4` for the final retelling. GPT and Gemini can review without a sheet. Claude needs `previous/sheet.png`. If it is missing, the command records `no sheet for claude` in `rounds.md`, names the round and missing sheet, and stops before calling Claude.
  3. The director reviews each cut on its own. A rewrite answering Patrik starts a new count at its review. This includes the first writer round of `note` and a rewrite where a numbered director note starts with `[His note]` and `his-notes.md` contains a nonempty dated note from Patrik. Case and whitespace inside the brackets do not matter. The render marker records the citation as `note:his`.
  4. The director (`prompts/detail.md`) writes `notes.md` only for moments where a viewer watching once would misunderstand, lose the thread or be visibly distracted, judged in priority order against Patrik's notes, `reference/TASTE.md`, the premise card, and the named faults in `reference/GLOSSARY.md` (citing the specific item or fault; never inventing taste of its own, never writing solutions). `final_io.parse_notes` strictly requires line 1 to be `Notes: N`: `Notes: 0` with no trailing text passes the watched cut and stops the loop; `Notes: N` (`N >= 1`) must be followed by a blank line and then `N` items numbered `1.` to `N.` in order (any other non-blank line must be an indented continuation of the item above it), and anything else fails with a clear message naming the line.
     A pronunciation note identifies one occurrence, for example `[GLOSSARY misspoken] 00:25.1-00:25.5` followed by the exact word in backticks. The loop matches the time against `film.json` and checks the spoken sentences in plan order. Cached Misaki token times must identify exactly one whole occurrence, even when the spelling appears only once. The writer family gets the sentence, word and offset, current sounds, director’s observation and Kokoro phoneme inventory. The loop saves the response in `roundN/voice/` for retries. The loop checks the normalized sounds, preserves neighboring tokens and refuses new spaces in a single pronunciation. If any note is unresolved, including a pause or cut-off, the writer receives the entire review. When the voice handles every note, the loop copies the film and skips rewriting and repairs. Both paths restore readings and speech caches before lint and render, including after a repair replaces the folder. The full review stays in `notes.md` for counting and recovery.
  5. After a director-driven rewrite or voice correction, compare the number of must-fix notes on the new cut with the number it answered. If the count stays level or rises, record the new count and an outcome such as `not better (3 notes vs 2)` in `rounds.md`, stop and publish the earlier cut. This check also applies at the cap. Otherwise, while notes and rounds remain, a round that needs a writer gets a fresh `treatment.md` and `film/` in `roundN/`. The command lints, renders and sheets the rewrite for the next review. At the cap (`--rounds`, default 3), report any unanswered notes in one line and leave them in the review folder.
  6. Every round appends one line (round, whose notes, note count, cut length or failure outcome such as `render failed`, UTC time) to `DIR/final/rounds.md` before stopping or moving on. After a successful render, the loop attempts a sheet, appends the row, then atomically writes the duration (or `unknown`) and UTC time to `roundN/rendered.txt`. A failed probe, including undecodable output, gives `unknown`. Sheet errors, including undecodable output, leave the render eligible for a marker. A model failure during repair records `writer failed`. A silent renderer failure reports its exit status. Failure to save a render log, success row, marker or teach-back report names the round and path and preserves the filesystem error and any original render error. A failed director call or missing or malformed notes record `director failed` before the command stops. Watching calls require a regular, non-symlink MP4. Teach-back stops if copying the cut fails. All three commands refuse a directory at `teach-back.md` before publication. They atomically replace `final.txt` from a temporary file in `final/`, then retire the previous `teach-back/` and `teach-back.md`. A failed pointer write leaves the old cut and teach-back intact. If retiring the old staging folder or report fails, the command restores the old pointer and staging folder. Once retired, a failure cleaning up the backup or writing the new report leaves the new pointer without a report. Publication errors name the path in one line. With Claude, the command records the final cut and then refuses teach-back in one line. With a watching director, when the loop ends with a final cut (the count stopped falling, the director passed it or the cap was reached), `detail` writes the cut's path to `DIR/final/final.txt`, runs no-context teach-back on the final cut in `final/teach-back/` -> `final/teach-back.md`, and prints the final `film.mp4` on the last line.
- `bin/film note DIR "TEXT" [--rounds N] [--director NAME] [--writer NAME]` uses the same director and teach-back options as `detail` (GPT by default via Codex `-i`, Gemini by path in the prompt, Claude by sheet only). It runs only after a completed `film detail` (refusing in one line unless `DIR/final/final.txt` names a readable, nonempty film). A pending note or a newer marked round stops the command before any write and directs the user to `film resume DIR`. The command saves `TEXT` atomically in `final/pending-note.md` below a header containing a fresh random id, UTC date, prior history length in characters and the round limit. It then appends the dated text verbatim to `DIR/his-notes.md`. Even identical requests made in the same second have distinct ids. The first writer round syncs its render marker with this id and syncs the marker's directory before removing the pending file. The command runs the selected writer in the next `DIR/final/roundN/` (with `his-notes.md` copied into the round folder and no `notes.md`) starting from the cut named in `final.txt` to fix the named moment and bring the rest of the film in line, records the round in `final/rounds.md`, then runs the same director loop passing all of `DIR/his-notes.md` (oldest first) to both director and writer in every later round, updates `final/final.txt` and `final/teach-back.md`, and prints the final `film.mp4` on the last line. In both `detail` and `note`, `--rounds` (default `3`) caps all rendered rounds in one command, including voice corrections (in `note`, the writer that answers his note counts as the first).
- `bin/film resume DIR [--rounds N] [--director NAME] [--writer NAME]` continues a stopped detail or note. It requires `final/`, `premise.md`, a pick in `pick.md` and at least one allowed render round. It looks for the highest numbered real round directory containing a valid regular `rendered.txt` and a readable, nonempty regular `film/film.mp4`. Both `note` and `resume` recognize a rejected rewrite when its source is already published. The marker must contain a duration like `60.0 s` or the word `unknown`, a UTC timestamp like `2026-12-10T12:00:00Z` and, when set, a nondefault render limit (`rounds:N`) followed by the optional `note:his` or `note:` plus 32 lowercase hex digits. An inspection error stops recovery before any archiving or publication. A newer published round named by `final.txt` takes precedence even if it predates markers. If an unpublished run contains round videos and no round has either `rendered.txt` or `reviewed.txt`, add valid `roundN/rendered.txt` files to finished rounds or move `final/` away. If the last `rounds.md` row records a failed `patrik` round without a pending file, run `film note` again. Recovery refuses both ambiguous cases. A missing or empty marked note cut also stops recovery, as does a damaged marked cut newer than the publication. Otherwise the fallback is the last pick's sketch.
  1. With no pending note, if `final.txt` names this cut and `teach-back.md` names the film and contains a nonempty `## Retelling` section, there is nothing to resume. A missing, incomplete or mismatched report triggers only teach-back, after archiving stale staging and report files under `.failed/`. New reports require both a nonempty regular `chronology.txt` and a nonempty regular `retelling.txt`.
  2. For a director rewrite in round N, read `roundN/notes.md` for the count it answered. A note id or `note:his` in the render marker exempts that rewrite. Reuse `roundN+1/notes.md` for the review of the rendered cut, or `round1/notes.md` for the sketch. After parsing a review, the command atomically writes the SHA-256 digest of the staged MP4 to `reviewed.txt`. Publication and recovery refuse a changed cut. If an interruption left valid notes without a marker, check the film against the staged copy and restore its digest before reusing the review. Missing required notes or malformed notes stop recovery in one line. Recompute the decision and restore any missing stop row before publication. Retry a failed writer with the saved review. Archive higher unfinished rounds under `DIR/.failed/` before reusing their numbers, leaving the saved review in place.
  3. If the id in `pending-note.md` matches the selected marker's id, remove the pending file and go straight to the director on that cut. Otherwise use the saved history length to restore an interrupted append, refuse a conflicting history, then apply the pending note to the published cut after every existing round, including failed attempts. Count completed renders back through the latest direct note, or to the start of `detail`. A `note:his` rewrite counts toward the same limit. The loop saves the round limit in `roundN/cap.txt` before review, including when an explicit limit equals the default. Use this limit or the most recent render’s limit for that command (default 3) unless `resume --rounds N` overrides it. At the limit, report any outstanding notes and their path as in `detail`, then publish and run teach-back.

Final teach-back uses two fresh sessions of the selected director. The first gets only the video stream in a temporary folder, without subtitles, audio, chapter names or the premise. It recounts events in order without being told which transitions to look for. The second gets only the original film with sound. The report keeps the silent chronology and the narrated retelling separate. A timestamped `GAP:` from either makes the status `gap`. If either viewing fails, the published film stays available and `resume` retries teach-back. Existing completed reports remain valid.

For `detail`, `note` and `resume`, `--writer` and `--director` each default to `gpt`. Each accepts `gpt`, `claude` or `gemini`. The picked sketch supplies the spine. Its recorded family has no effect on the writer. Unknown families stop the command before any writes. Before changing the run, all three check the shared files, staging and archive directories, numbered rounds and picked sketch for symlinks and wrong file types. Only `round1` through `round999999` without leading zeros count as round names. Appends to `pick.md`, `his-notes.md` and `rounds.md` replace the whole file, starting a fresh line after a torn entry. Atomic writes flush and sync the temporary file, replace the destination and sync the parent directory. Terminal model or file errors produce one stderr line and exit status 1. A failed turn identifies the command, round (0 for the sketch), role, family, reason and log. A failed history append preserves the original failure and identifies the unwritten row. Newlines in paths are escaped. A nonzero family exit includes the last nonempty line from that call if available, and a render failure includes the last nonempty error line. A failed teach-back call leaves the published path in place and the report missing for a retry.

## Where each rule of the taste lives

Every numbered rule of the eight principles in the owner's taste lives in `visually-explain/taste.toml` (rendered to `TASTE.md` and the table below by `python visually-explain/script/taste`; `--check` verifies both). Each rule lives in **the stage** (enforced or done by default in code), **a writer's prompt** (`film/prompts/plan.md`, `chapter.md`, `figure.md`, or `drawing.md`, injected from `taste.toml` at each run via `film/taste.py`), or **nowhere yet**.

<!-- taste:start -->
| Rule | The rule | Home | Code, prompt, or reason |
|---|---|---|---|
| 1.1 | One thing is lit and the rest is dimmed, still there; what led to this point is stepped back and never cleared away to make room. | the stage (part) | Stage dims unnamed members (`stage._stage_base` at `cast.Look.quiet`, `stage._member`, `stage._screen`, `stage._code`) and dims unlit diagram parts on `.look` and `.quiet` (`pictures/figure.py` `tracks`, `moment`, `FIGURE_QUIET = 0.24` on 48 px / `matte` figures), but lights every member a sentence names, drops members after their last beat (or evicts unnamed carryover when crowded), and leaves diagram dimming to the chapter. Tests: `test_stage.py::test_a_named_member_is_on_stage_and_lit_when_its_change_lands`, `test_stage.py::test_others_go_quiet`, `test_ways.py::test_strong_holds_words_at_a_sixth_and_leaves_the_drawing_as_it_is`, `test_frontier_craft.py::test_figure_deep_quiet_unclamped_at_48px_and_matte`. Also: `chapter.md`. |
| 1.2 | The subject is large in the frame; size is not the signal inside a list, so one row is never made larger than its neighbours. | the stage | `stage._layout` (`stage.SAFE`, `stage.FILL`, `stage.MEMBER_MIN`), `lint.unfilled`, `lint.too_small`; `screens.svg` keeps uniform `screens.FONT`/`screens.ROW` height and `stage._screen` never enlarges a lit row. Tests: `test_stage.py::test_one_member_alone_is_large_and_centred`, `test_legible.py::test_the_group_on_stage_fills_the_frame_on_every_sentence` (no test directly pins uniform list-row height under lighting). |
| 1.3 | One change at a time, and text too arrives one piece at a time. | the stage (part) | Parser caps directions per sentence (`story.parse_chapter`, `story.MOST_CHANGES = 2`, `story.FIGURE_CHANGES = 3`) and stage reveals pieces and typed text gradually (`stage._pieces`, `stage._type`, `stage._screen` `stage.TYPE_FIELD`, `pictures/figure.py` `_written`), but does not stagger two directions placed on the same cue word. Tests: `test_story.py::test_refuses_a_third_change`, `test_legible.py::test_pieces_arrive_one_at_a_time_each_with_its_word`, `test_stage.py::test_one_key_per_typed_character_on_its_frame`, `test_screens.py::test_the_window_shows_its_real_labels_and_what_was_typed`. Also: `chapter.md`. |
| 1.4 | Leading the eye wins over real content. | a writer's prompt | `plan.md` |
| 1.5 | There are many ways to light a thing and many ways to fade the rest, and a film picks from the collection of good ones. | the stage | `story.WAYS`, `story.Plan.ways`, `cast.Look.ways`, `make.make(..., ways=...)` (`strong`, `underline` on the `E` line). Tests: `test_ways.py::test_the_parser_reads_the_ways_refuses_an_unknown_one_and_writes_them_back`, `test_ways.py::test_make_keeps_the_ways_through_redo_and_render`. |
| 1.6 | The light goes on the thing itself, or on a thin line attached to it: an underline for words, a close ring hugging a drawn part; nothing loose is added round or behind it. | the stage (part) | Stage draws a close ring on parts and window fields (`stage._member`, `stage._screen`, `stage.RING`, `stage.SCREEN_RING`) and underlines words under `underline` (`stage._underline`, `stage._label_line`), and marks typed code with an underline by default at floors of 48 px or more (`stage._code`). Blank lines and lower floors without `underline` keep the band. Tests: `test_ways.py::test_current_films_mark_code_under_the_typed_words_by_default`, `test_ways.py::test_underline_draws_under_the_marked_code_line_and_no_ring_anywhere`, `test_ways.py::test_every_point_is_marked_text_by_its_underline_and_the_rest_by_the_stage_ring`. |
| 1.7 | Words the sentence is not about are pushed far back; drawn things keep their strength. | the stage (part) | Stage pushes unlit words to a sixth (`stage._held`, `stage.STRONG_TEXT = 0.17`, `stage._code`) and veils dark windows (`stage.veils`, `stage.STRONG_FILL = 0.33`) while drawings stay at `cast.Look.quiet` only when `strong` is in `cast.Look.ways`; without `strong`, words and drawings dim equally to `cast.Look.quiet`. Tests: `test_ways.py::test_strong_holds_words_at_a_sixth_and_leaves_the_drawing_as_it_is`, `test_ways.py::test_a_pointed_field_on_a_dark_ground_is_at_full_strength_and_the_rest_of_its_window_held_back`. |
| 1.8 | Motion that leads the eye happens once, quickly, where the thing is. | the stage | `stage.FOCUS`, `stage.FADE`, `stage.UNDERLINE` (all `0.35` s), `stage.ease`, `stage.light`, `stage._drawn`; single in-place transition with no looping or sliding pointer. Test: `test_ways.py::test_underline_draws_under_the_marked_code_line_and_no_ring_anywhere` (no test directly pins the 0.35 s cap). |
| 1.9 | Nothing is on screen before the narration reaches it, not even dimmed; the film opens on only what the first sentence is about. What was already said may stay dimmed (1.1), never what is still to come. (10 Dec 2026: "i dont like the start anymore. i liked how the previous thing just showed the query and the search box, great staging. now it has bunch of other context, sure it's dimmed out, but i dont like how it starts") | the stage (part) | Stage refuses early diagram term labels (`figure.check_chapter`) and flags unintroduced dimmed diagram parts (`lint.early_quiet`); bundled sub-labels, pre-tinted choices and cue placement remain with the writer. Tests: `test_figure.py::test_refuses_a_term_written_in_the_figure_before_the_sentence_that_introduces_it`, `test_lint.py::test_early_quiet_flags_unintroduced_dimmed_parts_and_allows_carryover`. Also: `plan.md`, `chapter.md`, `figure.md`. (for now) |
| 1.10 | Single-spotlight staging (figure-ground segregation): hold exactly one active referent at 1.0 luminance while inactive context dims cleanly back to 0.16–0.20 opacity rather than ~0.44 where it competes for gaze (19 Dec 2026). | the stage (part) | `pictures/figure.py` sets `FIGURE_QUIET = 0.18` on modern 48 px and matte figures; `ui.py` exports `DIM_GROUND = 0.18` and `ui.spotlight()` for procedural scenes. Tests: `test_frontier_craft.py::test_figure_deep_quiet_unclamped_at_48px_and_matte`, `test_frontier_craft.py::test_attention_budget_metrics_and_ambient_drift_lint`. Also: `chapter.md`, `figure.md`. |
| 1.11 | Zero ambient motion (attentional capture ban): ban drifting playheads, progress hairlines, ambient pulses, and anti-freeze filler motion; a calm, motionless reading hold is intentional ground that makes the single purposeful motion act as the spotlight (19 Dec 2026). | the stage (part) | `lint.attention` and `lint.attention_metrics` measure calm-hold share vs moving share at 0.5 s steps and flag ambient drift (`> 75%` moving over >= 8 s) and simultaneous distant multi-zone motion. Test: `test_frontier_craft.py::test_attention_budget_metrics_and_ambient_drift_lint`. Also: `chapter.md`, `figure.md`. |
| 1.12 | Strict ephemeral vs. persistent clutter rule: keep resting surfaces minimal; beat-specific explanatory callouts (`RAM only`, `stale copy`, `brief write lock`, divergence splits) appear strictly during the exact spoken clause and fade smoothly out once narration advances — never accumulate persistent sub-labels or duplicate verdict numbers (19 Dec 2026). | a writer's prompt | `chapter.md`, `figure.md` |
| 2.1 | The picture lives exactly as long as its sentence: nothing stays on screen after the narration has moved on. | the stage (part) | Stage ends points (and code marks under `cast.Look.ways`) at sentence end (`stage._stage_base`, `stage.FADE`), syncs cues to `@word`, drops members at beat end, and checks sync (`sync.unshown_value`, `lint.late`, `checked.late`), but members stay across a beat's sentences until `.exit` or beat end and code marks stay without `cast.Look.ways`. Tests: `test_stage.py::test_nothing_outlives_the_beat_that_last_names_it`, `test_stage.py::test_a_point_lights_its_member_until_its_sentence_ends`, `test_stage.py::test_each_change_lands_on_its_word`, `test_sync.py::test_make_and_redo_refuse_unshown_value_and_accept_repaired_answer`. Also: `chapter.md`. |
| 2.2 | A number or a name is written on the thing it belongs to. | the stage (part) | Stage sets labels, boxed part values and window fields on their things (`stage._member`, `stage._label_words`, `stage._part_value_placements`, `stage._part_box`, `stage._part_pill_box`, `stage._said`, `cast.svg`, `screens.svg`), but falls back to a pill beside unlabelled members and leaves diagram text placement to the diagram writer. Tests: `test_stage.py::test_a_labelled_member_shows_its_value_in_its_label_never_on_a_pill`, `test_legible.py::test_a_labelled_member_shows_its_name_inside_itself_large_enough_to_read`, `test_sync.py::test_vector_search_score_inside_pill_and_nothing_under_card`. Also: `figure.md`. |
| 2.3 | No narration printed on screen, no burned-in subtitles. | the stage | `stage._frame_base` and `pictures/figure.py` never render narration or subtitles; `story.MOST_VALUE = 14` caps drawn values. Test: no test (`test_story.py::test_refuses_a_value_over_14_characters` covers the 14-character value cap). |
| 2.4 | Sound follows what is seen: only recorded CC0 physical-contact sounds (keystrokes, Enter, click, damped studio contacts slide/lock/stamp/sever/sweep, and dedicated `fault`/`anomaly` descending double-thud strictly on bad outcomes vs. `sever`/`lock` on safe guards), calibrated by 0.14 s active-window RMS with seeded micro-variation (`±1.5%` pitch, `±1.2 dB`) and structural emphasis tiers (`subtle`, `normal`, `strong` via recorded low-end body layering); zero procedural synth SFX, and abstractions stay silent. | the stage | `stage._type` records key timestamps only on typed characters; SVG parts with `data-sound` (`click`, `enter`, `slide`, `lock`, `stamp`, `sever`, `sweep`, `fault`, `anomaly`, optional `:subtle`/`:strong`) and procedural `contact_sounds()` record physical-contact cues (`figure.CONTACT_SOUNDS`, `scene.sounds`, `pictures/figure.py` `_contact_sounds`); `sound.track`, `sound.render_contact`, `sound.contact_variation`, `sound.parse_contact_kind`, `sound.active_window_rms`, `sound.load_contact`, `sound._balance_contact_with_voice`, and `sound.highpass_and_carve_voice` mix only bundled CC0 WAV assets (`sounds/keys/key-*.wav`, `sounds/contact/{enter,click,slide,lock,stamp,sever,sweep,fault}.wav`) calibrated by active-window RMS with zero procedural oscillators, staying silent on abstractions. Tests: `test_stage.py::test_one_key_per_typed_character_on_its_frame`, `test_sound.py::test_the_effects_are_silent_away_from_the_keys`, `test_frontier_craft.py::test_cc0_contact_sounds_voice_carved_and_silent_by_default`, `test_frontier_craft.py::test_declarative_data_sound_cues_flow_to_timeline_and_render`, `test_frontier_craft.py::test_expanded_rms_calibrated_contact_palette`, `test_frontier_craft.py::test_contact_sound_seeded_variation_and_emphasis_tiers`, `test_frontier_craft.py::test_cc0_fault_anomaly_contact_sound`. |
| 2.5 | When a voice is speaking, there is no separate line of words beside the picture: it pulls the eye away from the picture. | the stage | `stage._frame_base` and `pictures/figure.py` provide no side-caption channel during narrated beats (title cards are silent). Test: no test. |
| 2.6 | Syllable-locked voice-to-visual signaling (temporal contiguity): every spoken referent lights or mutates within ~150 ms of its spoken word via `@word` cues, with zero early spoilers (19 Dec 2026). | a writer's prompt | `chapter.md` |
| 2.7 | Decoupled noun-driven referent spotlight (anti-Goodhart): resolve exact whole-token cues (`words.find_phrase`, `words.extract_entity_mentions`), lead actor focus 80 ms ahead of spoken noun onset (`ui.mention_spotlight` with 0.60 s hysteresis and dual-mention clause support) while verb cues animate state separately, and verify jointly that the named entity reaches >= 0.80 by +150 ms while competing peers stay <= 0.30 (`lint.referent_sync`) (19 Dec 2026). | the stage (part) | `words.find_phrase` and `words.extract_entity_mentions` resolve whole-token spans and immutable mention intervals; `ui.mention_spotlight` decouples 80 ms pre-lap actor focus from verb mutations; `lint.referent_sync` enforces the joint anti-Goodhart invariant (`>= 0.80` named entity and `<= 0.30` competing peers at `+150 ms`) with only audited `scene.ReferentException` reasons (`contrast`, `negation`, `offscreen_setup`). Tests: `test_frontier_craft.py::test_find_phrase_exact_whole_token_and_normalization`, `test_frontier_craft.py::test_mention_spotlight_prelap_hysteresis_and_dual_clause`, `test_frontier_craft.py::test_referent_sync_anti_goodhart_lag_and_pass`. Also: `chapter.md`. |
| 3.1 | The film sounds like a person, in the words and in the voice. | a writer's prompt | `chapter.md` |
| 3.2 | No word that is not obvious is used before it has been introduced. | a writer's prompt | `plan.md`, `chapter.md` |
| 3.3 | It is a lecture about the subject. | a writer's prompt | `chapter.md` |
| 3.4 | Polishing includes the words: the narration is rewritten too, and lightly restructured so it holds together. | nowhere yet | Belongs to the polishing workflow rather than the first-draft making prompts or the stage. |
| 3.5 | A warm close. | a writer's prompt | `chapter.md` |
| 3.6 | Room for some fun. | a writer's prompt | `chapter.md` |
| 3.7 | The field's own terms are used, each introduced in plain words where it first matters; no private names for things that have an established one. | a writer's prompt | `plan.md` |
| 3.8 | An unhurried voice: the words a chapter holds follow the voice, and the voice is not sped up. | the stage | `words.ELEVEN_PRESETS` (123-144 wpm, no speed-up), `words.SPEED = 0.95`, `story.word_limits(pace)`, `lint.chapter_words`, `checked.length`. Tests: `test_voice.py::test_writer_limits_spuds_prompt_and_checked_length_agreement`, `test_voice.py::test_voice_flag_and_voice_txt_roundtrip_and_bad_files`. |
| 4.1 | Time: a pause after a point that matters, and changes taken slowly. | the stage (part) | Stage inserts fixed pauses (`stage._times`: `stage.GAP = 0.55`, `stage.REST = 1.6`, `stage.HOLD = 2.0`), paces motion (`stage.POSE`, `stage.MOVE`, `stage.CAMERA`), and checks bounds (`story.BEATS`, `story.MOST_BEAT`, `checked.rests`, `lint.busy`), but relies on the chapter writer to place beat boundaries after key ideas. Tests: `test_stage.py::test_time_rests_and_seams`, `test_checked.py::test_the_measured_checks_say_nothing_about_an_honest_fixture`. Also: `chapter.md`. |
| 4.2 | Space: wide margins and empty ground round the subject. | the stage | `stage.SAFE = (0.88, 0.84)`, `stage._layout`, `stage._arrange` (`stage.GUTTER`). Tests: `test_stage.py::test_one_member_alone_is_large_and_centred`, `test_stage.py::test_a_close_shot_frames_its_whole_member_centred_and_cuts_nothing`. |
| 4.3 | A turn in the film gets a title card: one bold title in empty space, with at most a small part label above it. | the stage (part) | Stage parses and renders `T` title cards as one bold title on the ground (`story.parse_chapter`, `figure.CARD_FONT = 80`, `figure.CARD_WORDS = 8`, `figure.CARD_WIDTH`, `pictures/figure.py` `_card`, `CARD_HOLD = 2.0`), but the optional small part label above the title is not built yet and `chapter.md` does not expose `T` lines in first-draft making. Test: `test_figure.py::test_a_card_is_a_beat_of_silence_between_the_stages_own_rests`. |
| 4.4 | A recap of the whole machine before the end. | a writer's prompt | `plan.md` |
| 4.5 | Calm dwell breaths anchored strictly on punctuation + mid-phrase silence audit: insert 0.45–0.80 s silence breaths via punctuation-anchored `words.insert_breaths_by_anchor` (never brittle integer word indices) inside the post-word inter-word valley with `-70 dBFS` studio room tone and 18 ms raised-cosine fades, run `words.audit_mid_phrase_silences` / `qc.audit_chapter_audio` to catch mid-phrase dead-air cutouts (`>= 0.35 s`), and always listen directly to rendered MP4 audio slices before delivery (19 Dec 2026). | the stage | `words.resolve_breath_anchors`, `words.insert_breaths_by_anchor`, `words.insert_breaths`, `words.audit_mid_phrase_silences`, and `qc.audit_chapter_audio` enforce punctuation-only breath anchors, post-word valley cuts with `-70 dBFS` room tone, and deterministic mid-phrase silence audits. Tests: `test_frontier_craft.py::test_insert_breaths_pre_consonant_quiet_valley_and_timing_shift`, `test_frontier_craft.py::test_punctuation_anchored_breaths_and_mid_phrase_silence_audit`. |
| 4.6 | Concept-budget-driven runtime: size length from intrinsic conceptual load via `--depth quick\|mechanism\|deep` (~180–240 words / ~1.5–2.2 min per distinct mechanism) rather than a fixed minute template; keep 1-mechanism topics tight (3–4 min, zero invented detours) and run `--depth deep` (8–10 min) or split into two parts when > 3 heavy mechanisms compete (19 Dec 2026). | the stage (part) | `story.DEPTH_SPECS`, `story.minutes_for_depth`, and `story.estimate_concept_budget` compute concept-driven runtimes (wired into `--depth quick\|mechanism\|deep` with `--minutes` as an optional ceiling). Test: `test_frontier_craft.py::test_depth_and_concept_budget_runtime_sizing`. Also: `plan.md`. |
| 4.7 | Mid-film return-to-map recap bridges and whole-machine closing beat: for multi-mechanism or multi-cure films, insert short spoken and visual recap bridges between major sections that return to ONE shared progressive map (checking off completed mechanisms with a single `stroke_check`, zero early spoilers on upcoming slots, and a clear pivot to the next mechanism); on the closing beat (`TASTE 4.4`), return to the actual whole-machine schematic resolving the mechanism visually rather than ending on a bare text bullet slide (19 Dec 2026). | a writer's prompt | `plan.md`, `chapter.md` |
| 5.1 | Every idea gets a picture built for it; you could follow the film with the sound off. | a writer's prompt | `plan.md` |
| 5.2 | The drawing does what the subject does: light and heat may glow. | a writer's prompt | `drawing.md` |
| 5.3 | A familiar thing gets its familiar shape: a database is a cylinder, a model is a brain. | a writer's prompt | `plan.md` |
| 5.4 | Each kind of thing has its own shape, told apart without reading a label. | a writer's prompt | `drawing.md` |
| 5.5 | Motion is smooth and keeps identity: things transform rather than being swapped like slides. | the stage | `stage.ease`, `stage.place` (eased arcs), `stage.shifts` (pose morphs on one base drawing), `cast.parse_drawing` (all poses share one base drawing), `pictures/figure.py` (`_arc`, `_fold`). Tests: `test_stage.py::test_each_change_lands_on_its_word`, `test_cast.py::test_svg_shifts_each_part_about_its_pivot_in_the_films_colours`, `test_figure.py::test_a_figure_comes_and_goes_in_the_rest_between_beats_without_a_jump`. |
| 5.6 | When one thing asks and another replies, both directions are drawn: the reply comes back as an arrow, as the question went out. | a writer's prompt | `chapter.md` |
| 5.7 | Diagrams, not characters: the picture is drawn the way a lecturer draws on a board — boxes, arrows, labels and the structure itself, plain on purpose; no characters and no objects standing beside the idea (a tag, a grinder, a pointing hand). Clean vector on the dark ground, not a sketched marker look; a familiar thing keeps its familiar shape where that shape is the idea. | a writer's prompt | `plan.md`, `drawing.md`, `figure.md` (for now) |
| 5.8 | Patrik currently leans toward carrying the same visible value into its next place, rather than fading between copies (p50, p61). | the stage (part) | `pictures/continuity.py` (`candidates`, `clear_flights`, `carry`), `pictures/figure.py` (`draw`, `seam`): unique code-styled values and literals carry across a reveal or a figure/stage seam, including a literal inside code and settled matching-letter text. Ambiguous values, repeated prose labels and copies that would collide on screen reveal in place. Tests: `test_motion.py::test_shared_value_can_start_from_text_that_a_later_sentence_writes`, `test_motion.py::test_same_value_survives_the_ground_between_figures`, `test_motion.py::test_shared_value_returns_from_a_figure_to_the_stage`, `test_motion.py::test_overlapping_reveals_each_carry_only_their_own_destination`. |
| 5.9 | Patrik currently leans toward a container growing into the view of its contents, with its words staying their own size (p51, p62). | the stage (part) | `figure.container`, `figure.moved`, `figure.matrices`, `pictures/figure.py` (`_moves`, `draw`): moving a plain rectangular container to a larger place grows width and height independently and preserves text metrics. Test: `test_motion.py::test_container_grows_in_two_dimensions_without_scaling_its_words`. |
| 5.10 | Patrik currently leans toward keeping matching letters visible when text changes; only the changed letters leave and arrive (p52, p63). | the stage (part) | `pictures/figure.py` `_written` matches figure letters; `stage._frame_base` and `pictures/continuity.py` `rewrite` match replacement stage values and fields. Initial field entry still types. Tests: `test_motion.py::test_matching_letters_survive_stage_value_replacement`, `test_motion.py::test_replaced_field_keeps_its_letters_and_does_not_resume_typing`, `test_figure.py::test_what_a_figure_looks_like_at_its_moments`. |
| 5.11 | Patrik currently leans toward easing into and out of a move, including an entrance from outside the stage (p53, p64). | the stage | `stage.ease`, `stage.place`, `pictures/figure.py` `_arc`: symmetric quintic smootherstep. Test: `test_motion.py::test_ease_gathers_speed_and_slows_even_when_entering_offstage`. |
| 5.12 | Patrik currently leans toward peers appearing one after another in reading order (p54, p65). | the stage (part) | `pictures/figure.py` `_events`, `STAGGER`: a show list starts on its cue and reveals peers top to bottom, then left to right, 0.42 s apart when the sentence has room; spacing compresses when needed. Test: `test_motion.py::test_peers_stagger_in_reading_order_without_early_reveals`. |
| 5.13 | Patrik currently leans toward each item travelling to its new place when items are reordered (p56, p67). | the stage (part) | `figure.change`, `figure.apply`, `direction.MoveInDiagram.peers`, `pictures/figure.py` (`_events`, `_moves`): one move line can name several row-to-place mappings; identities travel and land on the cue. A permutation cannot be inferred from unrelated replacement words. Test: `test_motion.py::test_rows_travel_together_to_authored_places_and_land_on_the_word`. |
| 5.14 | Patrik currently leans toward arrows drawing from their source toward their target (p58, p69). | the stage | `stage._link`, `pictures/figure.py` `draw`: the stroke reveals along its authored source-to-target path and the arrowhead appears at completion. Test: `test_motion.py::test_arrows_draw_from_source_toward_target`. |
| 5.15 | Patrik currently leans toward settling directly, without overshoot or a spring, even for a small label (p59, p70); figures use `ease_out_expo` for enters/exits and `ease_in_out_cubic` for on-screen moves/morphs with subtle optical-center `scale(0.965)` entrances (18 Dec 2026). | the stage | `stage.ease`, `stage.ease_out_expo`, `stage.ease_in_out_cubic`, `stage.place`, `pictures/figure.py`: all curves are strictly monotonic with zero overshoot. Tests: `test_motion.py::test_settling_has_no_spring_or_overshoot`, `test_frontier_craft.py::test_emil_motion_curves_monotonic_and_distinct`. |
| 5.16 | Patrik's current boundary is that a farther move gets more time: about 0.45 s for 120 px and 1.8 s for 1,000 px at 1080p (p57, p68). Narration still sets the arrival. | the stage (part) | `stage.travel_time`, `stage.travel_start`, `stage._stage_base`, `pictures/figure.py` `_events`: log-linear duration through both picks, clamped outside them. A short cue window compresses the move; it does not advance a reveal or delay speech. Test: `test_motion.py::test_duration_follows_distance_and_compresses_to_a_cue_without_early_presence`. |
| 5.17 | The route remains open: Patrik picked straight for the diagonal move in p55 and curved for the long level move in p66. Neither is a general preference yet. | nowhere yet | The two moments do not confirm one route. Existing arcs in `stage.place` and `pictures/figure.py` `_arc` stay unchanged. (open) |
| 5.18 | One entrance per container and deliberate motion casting: when a panel enters, its contents arrive with it rather than trickling in afterward; cast every element as Lead (moves first and furthest), Support (shorter, smaller motion), Decoration (fade only), or Static (no motion), and keep exits simultaneous, shorter, and simpler than entries (18 Dec 2026). | a writer's prompt | `chapter.md`, `figure.md` |
| 5.19 | Avoid uniform metronome stagger and preserve object permanence across view changes: vary timing by importance rather than equal delays, and morph or carry an existing container or row into its next state instead of cutting between unrelated slides (18 Dec 2026). | the stage (part) | `pictures/continuity.py` carries shared values across seams, `pictures/figure.py` morphs containers into larger places, and procedural Python scenes (`scene.py`, `ui.py`, `cast/<id>.py` with `> id.cue`) enable continuous object-permanence morphs, live typing, and per-role Emil choreography on the shared `film-raster` segment cache; avoiding metronome stagger remains with the chapter writer. Tests: `test_motion.py::test_container_grows_in_two_dimensions_without_scaling_its_words`, `test_motion.py::test_same_value_survives_the_ground_between_figures`, `test_frontier_craft.py::test_procedural_scene_renders_cues_and_contact_sounds`. Also: `plan.md`, `chapter.md`. |
| 5.20 | Tactile explainer micro-interactions (`0.60–0.75 s` single `ease_in_out_cubic`, never double-eased) and One-Move-Per-Beat restraint: drive `odometer_slot`, `mechanical_padlock`, `stroke_check`/`stroke_cross`, and `morph_status_pill` with linear `0..1` progress (`ui.lin`) over `0.60–0.75 s` rather than `0.25–0.35 s` UI-app snaps; fire at most one hero tactile mutation per spoken beat while secondary badges settle without competing morphs; restrict `square_trace` to compact focal chips (`<= 420x160 px`), never large panels; zero ambient or looping motion (19 Dec 2026). | the stage (part) | `moments.lin`, `moments.odometer_slot`, `moments.mechanical_padlock`, `moments.stroke_check`, `moments.stroke_cross`, `moments.morph_status_pill`, `moments.square_trace`, `moments.launch_packet`, and `moments.damped_recoil` (re-exported by `ui.py` for sandboxed scenes) provide pure deterministic tactile primitives; `lint.attention` flags oversized `square_trace` sweeps (`> 420x160 px`) and simultaneous competing tactile moments. Tests: `test_frontier_craft.py::test_tactile_moments_primitives_and_resvg_render`, `test_frontier_craft.py::test_tactile_one_move_per_beat_and_compact_square_trace_lint`. Also: `chapter.md`, `figure.md`. |
| 5.21 | Motivated SVG camera zoom-ins with change-blindness and zoomed-rest bounds guards: open wide (`1.0x`) so the viewer maps the whole machine first (`TASTE 6.4`), ease smoothly (`0.75 s` `ease_in_out_cubic`) into focal close-ups (`1.30x–1.46x`) via `camera_state` and `camera_group_open` strictly in tactile-free gaps, fade top page titles cleanly out when zoomed (`header_opacity(z)`), hold still while tactile primitives fire (zero simultaneous camera motion and active tactile moment), and keep every active label wholly inside or wholly outside the 1920x1080 frame at zoomed rest (`TASTE 8.4`) (19 Dec 2026). | the stage (part) | `moments.camera_state`, `moments.camera_group_open`, `moments.header_opacity`, `moments.set_camera_zoom`, and `moments.minimal_header` (re-exported by `ui.py`) drive motivated close-ups; `lint.figure_craft` enforces `TASTE 8.4` zoomed-rest bounds with full affine transform composition and `lint.attention` enforces zero change-blindness overlap (`data-camera-moving="1"` with `data-moment-active="1"`). Tests: `test_frontier_craft.py::test_motivated_camera_primitives_and_header_fade`, `test_frontier_craft.py::test_zoomed_rest_bounds_and_change_blindness_lint`. Also: `chapter.md`, `figure.md`. |
| 5.22 | Prototype H domain-authentic hardware silhouettes, unboxed stepping code/RAM, recessed database shelves, and pedagogical clarity: prefer physical 3-bay server towers (`icons.server_tower_glyph`), unboxed stepping code + inline RAM gutters, full-width recessed `PGSQL` cylinder storage shelves (`icons.pgsql_cylinder`, `icons.recessed_shelf`, `icons.compact_db_shelf`), and real storefront/app windows over generic rounded actor boxes; introduce jargon before relying on it, keep timeline endpoints visible from scene start, and show side-by-side before/after code or SQL diffs highlighting exact clause differences (19 Dec 2026). | the stage (part) | `icons.server_tower_glyph`, `icons.pgsql_cylinder`, `icons.recessed_shelf`, `icons.compact_db_shelf`, `icons.ram_chip_glyph`, `icons.caution_mark`, and `icons.shield_glyph` (re-exported by `ui.py` and allowlisted in `scene.py`) supply flat matte Prototype H hardware silhouettes and recessed shelves. Test: `test_frontier_craft.py::test_prototype_h_hardware_and_shelf_primitives`. Also: `plan.md`, `chapter.md`, `figure.md`. |
| 6.1 | What is shown is real where you can read it: real code, real titles and names, a record shown as the window it lives in. | a writer's prompt | `plan.md` |
| 6.2 | Real wins over clean: real code with more marks beats three clean boxes. | a writer's prompt | `plan.md` |
| 6.3 | The concept comes before the detail, carried by one small, true worked example in which every step does visible work. | a writer's prompt | `plan.md` |
| 6.4 | The whole before its parts. | a writer's prompt | `plan.md` |
| 6.5 | A cost is felt at its true size: sit through the slow way long enough to want the fast one. | a writer's prompt | `plan.md`, `chapter.md` |
| 6.6 | A general claim shows its real, named instances. | a writer's prompt | `plan.md` |
| 6.7 | A real product appears with its real mascot or icon. | nowhere yet | No mascot or icon asset library exists, `<image>` is disallowed in diagrams (`figure.ALLOWED`), and cast drawings use geometric primitives only. |
| 6.8 | An invented value is called supposed in the narration, never tagged "simulated" on screen. | a writer's prompt | `chapter.md` |
| 6.9 | The subject is taught the way its best teachers and standard textbooks teach it: their worked example, order and terms, unless this audience needs another; a quick film draws on what is known, and a polish looks the sources up and names them. | a writer's prompt | `plan.md`, `chapter.md` |
| 6.10 | A viewer can tell a different outcome from the next event in the same sequence, even with the sound off. Replay is optional. | a writer's prompt | `plan.md`, `chapter.md` |
| 7.1 | Clean beats busy: fewer boxes, nothing the sentence does not need. | a writer's prompt | `plan.md` |
| 7.2 | Few numbers. | a writer's prompt | `plan.md` |
| 7.3 | The ground is flat unless marks on it measure something: a coordinate plane gets its grid, a diagram gets no engineering paper. | a writer's prompt | `figure.md` |
| 7.4 | Colour is a code: one meaning per colour for the whole film, and red for what is missing or has failed. | a writer's prompt | `drawing.md` |
| 7.5 | No decoration round the subject. | a writer's prompt | `drawing.md` |
| 7.6 | A picture needs no title above it, and a title card carries no page number. | the stage (part) | `stage._frame_base` draws no title banner above stage pictures and `story.parse_chapter` / `pictures/figure.py` (`_card`) draw title cards with no page number, but nothing stops a diagram SVG from drawing a title banner above itself. Test: no test. Also: `figure.md`. |
| 7.7 | Words on screen are plain words: no symbols standing for words, and a step in a system is said in words; notation stays when the film is about the maths itself. | a writer's prompt | `chapter.md` |
| 7.8 | A plain picture for a plain subject. | a writer's prompt | `plan.md`, `drawing.md` |
| 7.9 | What does mean something may be rich: to clarify, add detail. | a writer's prompt | `drawing.md` |
| 7.10 | Ruthless text subtraction (redundancy effect and data-ink ratio): ban redundant eyebrows (`ACT I/II/III`), corner status chrome, `TIME →` arrows, and bottom prose takeaways that duplicate narration; keep only terse domain anchors (names, values, minimal SQL tokens, vector check/cross glyphs) (19 Dec 2026). | the stage (part) | `lint.attention` and `lint.attention_metrics` track average and peak visible words per frame and flag redundant eyebrows (`ACT I/II/III`, `PART 1`), `TIME →` chrome, and high text density (`> 55` avg or `> 80` peak words). Test: `test_frontier_craft.py::test_attention_budget_metrics_and_ambient_drift_lint`. Also: `chapter.md`, `figure.md`. |
| 8.1 | One ground for all films: flat, dark and neutral. | the stage | `cast.GROUND = "night"`, `cast.look_line`, `cast.look`, `writers.look_named`. Tests: `test_cast.py::test_a_film_with_no_word_about_its_look_is_on_night_the_same_ground_for_every_title`, `test_cast.py::test_an_ordinary_word_in_a_request_is_no_ask_for_another_ground`, `test_writers.py::test_a_plan_keeps_a_look_only_where_the_request_asks_for_it`. |
| 8.2 | A finished surface, clean vector or rendered; no marker sketches, stick figures or stock footage. | the stage | Vector SVG via `cast.svg`, `screens.svg`, `pictures/figure.py`, and `film-raster`; `cast.DIRECTIONS["night"]` sets `wobble = 0.0`; `figure.ALLOWED` forbids `<image>`. Tests: `test_cast.py::test_svg_shifts_each_part_about_its_pivot_in_the_films_colours`, `test_frames.py::test_a_chapter_is_exact_constant_rate_and_the_same_every_time`, `test_figure.py::test_refuses_what_hides_or_skews_a_text_from_above_it_and_a_text_where_it_is_never_measured`. |
| 8.3 | Type is quiet and large enough for a phone; a long line of code is broken rather than shrunk. | the stage | Stage enforces the 48 px floor (`stage.FLOOR = 48`, `stage._legible`, `stage._code_size`, `stage._choose_code_cols`, `stage._wrap_code_line`, `stage._code_rows`, `stage._check_48px_layout`, `figure.parse(..., text_min=48)` with `figure.META_FLOOR = 28` for `fill="muted"` / `data-role="meta"` secondary annotations, `lint.too_small`), automatically wraps oversized code lines at whitespace/delimiter boundaries with hanging indent (and hard-break fallback) while keeping logical line numbers, typing, syntax colours and underlines intact, and refuses panels that still overflow vertically with `unreadable_text` rather than shrinking below the floor. Tests: `test_defaults.py::test_stage_emits_no_words_under_48_px_for_labels_values_and_numbers`, `test_defaults.py::test_stage_refuses_oversized_code_panel_at_48_px_and_accepts_short_code`, `test_defaults.py::test_stage_auto_wraps_long_code_lines_at_48_px_preserving_marks_tokens_and_overflow_refusal`, `test_defaults.py::test_figure_refuses_text_under_48_px_only_with_48_px_floor`, `test_frontier_craft.py::test_tiered_figure_typography_floor`, `test_legible.py::test_no_member_and_no_words_are_too_small_to_read`. |
| 8.4 | No text cut by the frame's edge, and none cut short to fit a closer shot. | the stage | `stage._read_close`, `stage._check_48px_layout`, `screens.grown`, `figure.parse` (`outside_canvas`), `lint.left_early`, `lint.unread`. Tests: `test_screens.py::test_a_settled_close_shot_cuts_no_word_of_its_window_at_the_frames_edge`, `test_screens.py::test_a_pointed_fields_text_is_whole_inside_its_field_and_the_frame_at_its_sentence`, `test_stage.py::test_a_view_never_cuts_a_member`, `test_defaults.py::test_stage_refuses_unlabelled_long_value_overflowing_frame_at_48_px`. |
| 8.5 | Overall craft and visual finish across the set of films. | nowhere yet | Names the overall craft gap across the set of films rather than a concrete stage rule or single prompt instruction. |
| 8.6 | Things hang from a left margin with small labels beside them, like a page, over the same things centred. | nowhere yet | Based on one still case of words and lost to the stage layout in a diagram clip; not built into `stage._layout`. |
| 8.7 | Flat neutral dark surfaces, zero glows or gradients: separate raised dark panels with flat tonal steps (`surface`, `surface2`, `surface3`), calibrated `matte` ground with solid low-luminance semantic tints (`accent_fill`, `positive_fill`, `caution_fill`, `warn_fill`) and a single 1px `ring` border (dashed borders allowed for hidden states), never radial blobs, gradient fills, or solid saturated container strokes (18 Dec 2026). | the stage (part) | `cast.DIRECTIONS["matte"]` and `cast._surfaces` supply neutral dark surfaces (`surface`, `surface2`, `surface3`, `ring`), 4 semantic accents (`accent`, `positive`, `caution`, `warn`), and low-luminance tints (`accent_fill`, `positive_fill`, `caution_fill`, `warn_fill`); `figure.ALLOWED` refuses `<linearGradient>`, `<radialGradient>`, `<stop>`, and `<filter>`; `lint.figure_craft` flags solid saturated strokes on large filled containers while allowing explicit dashed borders. Tests: `test_frontier_craft.py::test_surface_tokens_and_gradient_refusal`, `test_frontier_craft.py::test_matte_look_palette_and_zero_hue_drift`, `test_frontier_craft.py::test_figure_craft_lint_flags_saturated_container_stroke`. Also: `figure.md`. |
| 8.8 | No pill-badge-itis and always derive nested corner radii: use open sentence-case labels with a small filled or hollow dot instead of rounded status capsules, and set nested radii smaller than their container (`inner_rx = outer_rx - padding`) (18 Dec 2026). | the stage (part) | `lint.figure_craft` flags small high-radius pill rects enclosing short text and nested rounded rects whose `inner_rx >= outer_rx`. Test: `test_frontier_craft.py::test_figure_craft_lint_flags_pill_badges_and_nested_radii`. Also: `figure.md`. |
| 8.9 | No left-edge colored accent strips on cards or rows (18 Dec 2026). | the stage | `figure._check_left_accent_strips` refuses narrow vertical saturated rects aligned to a card's left edge. Test: `test_frontier_craft.py::test_figure_refuses_left_edge_accent_strip`. |
| 8.10 | No middot (` · `) or em-dash (`—`) UI separator tics in diagram labels; separate metadata with whitespace, column alignment, or commas (18 Dec 2026). | the stage | `figure._node` refuses spaced ` · ` and `—` in SVG `<text>` nodes while keeping unspaced math dot products (`query·A`). Test: `test_frontier_craft.py::test_figure_refuses_slop_separators_and_allows_dot_product`. |
| 8.11 | Subtract first, then add one point of view: walk every container, border, icon, divider, caption, and label and ask what breaks if it is gone — delete anything whose answer is nothing, run a second pass (deletions expose each other), reject both dark-neon slop and the generic cream/serif-italic/01-02-03 template, and put back one repeated signature motif and content-driven asymmetry (18 Dec 2026). | a writer's prompt | `plan.md`, `figure.md` |
| 8.12 | Precision scale, delicate hairlines, and spacing by relationship: use 1px translucent rings and layout dividers, 1.5–2px lines and arrows, and 4–5px status dots (never chunky 4px tracks or 10px dots); keep at most two typefaces (Geist and Geist Mono) with tabular monospace numbers, sentence case, a clear ~2x hierarchy jump from metadata to hero values (20–56px tiered UI scale on matte), and spacing grouped tightly by relationship rather than evenly (18 Dec 2026). | the stage (part) | `figure._text_floor` enforces precision UI tiers on `matte` (`UI_META_FLOOR = 20`, `UI_LABEL_FLOOR = 26`) while keeping 48 px / 28 px on other looks; `lint.figure_craft` flags chunky strokes (`> 3px`), bloated status dots (`> 7.5px`), flat small-text hierarchy on `matte`, mono tofu glyphs (`✓`/`✗`), off-canvas text, and pairwise `<text>` overlaps across sentence stills and 0.10 s cue transition strips; `ui.py` supplies 1px rings, 1.5px walls, 1.6px arrows, 4.5px dots, vector `check_mark`/`cross_mark`, `<clipPath>` wipes, and `label_knockout`. Tests: `test_frontier_craft.py::test_tiered_figure_typography_floor`, `test_frontier_craft.py::test_matte_hairline_and_hierarchy_lint`, `test_frontier_craft.py::test_procedural_svg_geometry_and_transition_strip_lint`. Also: `figure.md`. |
| 8.13 | OKLCH color discipline: keep one hue per tonal ramp (<= 10° drift), repair contrast by widening the lightness gap rather than pumping saturation, and derive dark-mode accents per role (~6:1 for labels on dark, solid low-lightness `*_fill` tints ~0.07 L above the surface — never muddy low-opacity brand tints) (18 Dec 2026). | the stage (part) | `cast._surfaces` and `cast.DIRECTIONS["matte"]` compute constant-hue neutral steps, ~6:1 semantic accents (`accent`, `positive`, `caution`, `warn`), and solid low-luminance `*_fill` surfaces; choosing semantic roles per element stays with the diagram writer. Tests: `test_frontier_craft.py::test_surface_tokens_and_gradient_refusal`, `test_frontier_craft.py::test_matte_look_palette_and_zero_hue_drift`. Also: `figure.md`. |
<!-- taste:end -->

## Rules for whoever changes this

- A standard goes into the language or the stage, never into a prompt alone and never into a review
  step.
- The prompts in `prompts/` are part of the code: every word a writer needs is in its prompt, and a
  writer never reads a file or calls a tool.
- No coordinates, sizes, colours or times in anything a model writes, drawings excepted, and there
  only inside the drawing's own canvas.
- `verifier/` is frozen. It can be added to in a commit of its own and never changed.
