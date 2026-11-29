# The kit

Run every command through the absolute path to `bin/studio` beside the skill. `studio --help`
lists commands and `studio COMMAND --help` lists arguments. VIDEO is a path containing
`video.json`. File arguments resolve against the caller's working directory.

## Setup and files

`studio preflight [VIDEO]` checks prerequisites without downloads or browser/model launches.
For a new explainer it checks live, Kokoro and alignment; `--silent` omits speech prerequisites. `studio doctor [VIDEO]` diagnoses the environment and
prints fixes. Its `--net` checks download hosts and `--speech` tests synthesis and recognition.

The launcher enters the plugin's Nix environment with Python, uv, Node, ffmpeg and sox, and caches
that environment against its lock file. Python dependencies are pinned in `kit/uv.lock`; engine
packages have their own lock files. Kokoro, audio processing and alignment are Python extras.
Use the printed setup command for missing dependencies. Explain downloads and paid services
before initiating work outside the user's authorization. Never silently substitute a paid voice.

`studio doctor --fetch --engine live --extra kokoro --extra align` prepares the engine and speech
packages. `studio doctor --fetch --sounds` fetches verified CC0 sound packs. Browser discovery uses
`STUDIO_BROWSER` when set, then the headless shell or an installed browser. CPU WebGL is the
stable default; `video.json.gl: "gpu"` uses the machine's GPU. The backend enters render keys.
Blender is needed only for videos configured with plates. Use available tools and report anything
that could not run; a missing renderer is not evidence that its frames passed.

`studio new NAME [--dir PATH] [--title TITLE] [--source REPO]` creates the
folder. `--duration SECONDS` creates a silent scene test. `--from VIDEO` inherits the look and
lexicon for a series, and a kodawari film's flag, bible and ledger; repeat `--include RELATIVE_PATH`
for explicit dependencies. `--kind overview|topic|polished` records the kind (`story.md`);
`--kodawari` opts a new film in to `kodawari.md`. The default engine is live. Existing videos keep
the kit they were made with.

`STUDIO_HOME/models.json` names the models Studio may start, by role, and belongs to the user,
never to a video. `reader` reads briefs (the story panel), `watcher` watches drafts as a fresh
viewer, `judge` decides blind comparisons; `family` lets builder and judges differ, and `video` and
`audio` say what an entry can take. Without the file the reader is `STUDIO_REVIEW_COMMAND`, else
`claude -p`, and watchers and judges are the main session's own agents. `studio preflight` lists
the roles.

```json
{"roles": {"reader": {"command": "claude -p", "family": "a"},
           "watcher": {"command": "my-video-agent --stdin", "family": "b", "video": true, "audio": true}}}
```

| Path | What belongs there |
|---|---|
| `research/brief.md` | The agreed one-page story and its lock decision. |
| `research/style-frames/manifest.json` | Final-quality images, chapter/time mapping and look judgment. |
| `research/sound.json` | Exact permitted tactile events by chapter; omitted chapters are silent. |
| `SCRIPT.md` | Beats, quoted narration, screen notes and source evidence. |
| `narration.json`, `lexicon.json` | Voice, pronunciation and deliberate holds. |
| `audio/timings.json`, `audio/words.json` | Synthesized sentence timing and recognized word alignment. |
| `cues/<clip>.json` | One chapter's named events. An existing `cues.json` is also read. |
| `data/world.json`, `data/cast.json`, `plan.json` | The example, the cast's meanings and the per-sentence plan (`story.md`). |
| `data/<clip>/intended.json`, `intended.json` | A chapter's (or the video's) answers to check looks, written by `studio intended`. |
| `research/decisions.md`, `research/polish.json` | The director's decisions, copied into every review brief; a polish's budget and rounds. |
| `scenes/<clip>.js`, `data/<clip>/` | One live chapter's picture and its data. |
| `layout.json`, `video.json` | Frame, engine, legend and optional plates. |
| `boards/boards.json` | Rough picture layouts held to narration in the reel. |
| `audio/sfx.json`, `audio/tracks.json` | Effects and additional audio tracks, owned by the main session. |
| `timeline.json` | The generated shared timeline; direct edits are replaced on build. |
| `assets/provenance.json` | Sources and licenses of captures, images and recordings. |
| `research/reviews/`, `research/shoot/` | Plain findings, review bundles and chapter jobs. |
| `review/notes.jsonl`, `review/status.json` | The desk's notes and progress. |
| `cuts/cutN/`, `out/`, `.cache/` | Saved versions, publish outputs and disposable build caches. |
| `sims/` | Reproducible evidence or shared build helpers. |
| `STUDIO_HOME/patterns/`, `STUDIO_HOME/films.jsonl` | Proven beats and one line per published film, outside every video and the plugin. |

Use `studio run VIDEO SCRIPT [ARGS...]` for Python or Node helpers in the video. Python sees the
kit and its packages. The working directory is VIDEO and arguments pass through unchanged.
Keep temporary work inside the video. Chapter helpers may write only their assigned files.

The implementation is in `kit/src/studio_kit/`, commands in `cli.py`, and tests in `kit/tests/`.
The renderer is `engines/live/`; pure timing and motion helpers also used by the kit’s checks
live in `engines/shared/`. Templates show real API calls.

## Narration, captions and the beat sheet

`studio narrate VIDEO` synthesizes the quoted paragraphs in `SCRIPT.md`, caches each paragraph
and writes the narration and timeline. `--list` prints sentence ids, `--plan` reports cached work,
and `--estimate` builds approximate timings without sound. Use real narration for reels and cuts.

Kokoro defaults to `af_heart` in paragraph mode. New videos use speed 0.95 and explicit chapter
spacing. `[breath N]` after a complete sentence adds N
seconds of silence and marks `pause.breath` in the timeline. Use 1.5–3 s for key points and
about 3 s plus a reset before the next section (3–4 s total). The scene must land before
`pause.start` and stay still until `pause.end` (also `reveal:SENTENCE`); this marker does not
freeze scene code automatically. Pacing reports motion inside breaths and excludes only their
marked intervals from dead-time warnings. The final generated caption phrase stays through the
breath, so it does not disappear mid-rest. Fixed custom captions still need inspection.
`[pause N]`, `[beat]` and `[predict N]` still work.
`narration.json` supports `holds` by
sentence id, `spoken` text replacements, `spoken_by_id`, `phonemes` and `phonemes_by_id`.
A lexicon snapshot supplies shared pronunciations; per-video settings and then per-sentence
settings override it. `studio lexicon add WORD --spoken TEXT [--phonemes IPA]` promotes a fix.

`studio voice-check VIDEO` transcribes sentences and scores them against the script; `--all`
checks all again; normal runs reuse unchanged results. Investigate low scores and missing
speech. `studio align VIDEO` attaches recognized words, rechunks captions. Pronunciation
needs judgment: recognition can't tell an acronym spoken as letters from a word.

A recorded voice: engine `recorded` (`recorded.py`), cleaned by `studio take`.

ElevenLabs remains available in `narration.json.engine`, with its settings under `elevenlabs`.
Choose it before scene timing when the user asks. `--plan` reports work, `--fetch-only` fills the
response cache, and `--yes` authorizes spending beyond the command's confirmation threshold.
Commit `audio/elevenlabs_cache/` with the video, so a rebuild reuses paid responses and a machine without
the key builds. Only text not yet cached needs the key (`ELEVENLABS_API_KEY` in the environment; a
papershop checkout can decrypt it from its own secrets); never print it, echo it or write it inline on a command line. Do not change the voice as
an incidental finishing step.

`studio timeline VIDEO --events` rebuilds the shared timeline and prints each cue's absolute time,
frame, chapter, local time and anchor. A chapter cue file is an object:

```json
{
  "s1-enter": {"sentence": "s1_01", "at": "end", "offset": 0.4, "weight": 3},
  "s1-result": {"sentence": "s1_02", "phrase": "the new colour"}
}
```

A value is seconds or an anchor (`sentence`, `at`: `start`, `end`, `word` or `phrase`, `word`,
`phrase`, `offset`; the contract atop `timeline.py`). `weight` (emphasis) and `hitstop` (a contact's
hold in frames) leave the time unchanged. Cue names are unique; chapter cues stay in their chapter.
A phrase said twice in its sentence stops the build; one the recogniser didn't hear warns and shows
`~` in `--events`, which also lists scene code's literal `c.phrase` and `c.word` calls.

The scene's `cue(name)` and its sound use that one event. Use literal cue names so incremental
keys can identify dependencies. Inline holds create `reveal:s1_01` cues at their end. Times in
source cue files are absolute; scene helpers return clip-local times.

Captions come from narration words, broken at phrase boundaries into up to two lines of about
42 characters, held at least 1.2 seconds. `captions.json` can preserve edited chunks using
`anchor: {sentence, words: [first, last], text}`; fixed start/end chunks warn after narration changes.

Captions are never burned in. They ship as `out/captions.vtt` (publish, `studio captions VIDEO`),
a track players keep off.

## Boards and the reel

`studio reel VIDEO` narrates, builds the timeline and holds boards to the real voice, then prints
a pacing report. `studio boards VIDEO` and `studio animatic VIDEO --boards` remain useful lower
level operations. Scene cuts fall back to boards for a chapter with no scene file.

A rough board uses stage units centered on the picture, y up, eight units high:

```json
{"s1": [{"from": "s1_01", "elements": [
  {"box": "pixel", "at": [0, 0], "w": 5, "h": 5},
  {"text": "input", "at": [-5, 0], "size": 0.4},
  {"arrow": [[-4, 0], [-2.5, 0]]}
]}]}
```

A board holds until the next `from` sentence. Screen notes supply text where a board is missing.
Use enough actual layout to judge scale, then inspect the reel's runtime, long holds and empty
sentences. The schema and renderer live in `boards.py` and the engines' board modules.

## Live scene API

Write `scenes/s1.js` with `export default function draw(c)`. Every frame depends only on time;
use seeded randomness and direct time evaluation. The SVG stage uses pixels, with origin at
the top left, x right and y down. `c.W` and `c.H` are the whole frame; `c.unit` is `H / 8`.
Boards and code components use eight-unit, centre-origin coordinates with y up.

```js
export default function draw(c) {
  const {S, W, H, kit} = c
  c.ground(() => S.rect('floor', 0, H * 0.83, W, 4, {fill: kit.C.edge}))
  c.own('pixel', ['01', '02'], p => {
    S.rect('pixel', W * 0.25, H * 0.12 + 30 * (1 - p), W * 0.5, H * 0.76, {
      fill: kit.C.cold, stroke: kit.C.edge, box: 'pixel', means: 'subject',
    })
    S.text('pixel-label', W / 2, H * 0.52, 'pixel', {size: 56, anchor: 'middle'})
  })
}
```

Write each thing on screen inside `c.own(name, span, draw)`. Its nodes fade in from the span's
start and leave at the first word of the next sentence, so a picture leaves with its sentence
unless its span says otherwise. A span is a sentence id, a range `['01', '02']`, or
`{from, until}` with times or ids; `{leave: 'end'}` leaves at the span's last word. `draw` receives
the fade `p` for a movement that goes with it. Owners nest, and `c.ground(draw)` holds furniture
for the whole chapter. In a chapter that calls `c.own`, `studio check` fails a visible node drawn
outside any owner (`orphan`) and spoken words over nothing but the ground (`owners`).
`studio lifetimes VIDEO --chapter CLIP` prints what is on in each sentence.
`templates/live/scenes/example-lifetimes.js` is a whole chapter. Chapters without `c.own` keep
their hand-timed `c.P` opacities and are not checked this way.

Nodes have stable keys. A node not drawn in a frame is hidden, and attributes reset between
frames. Text keys identify text to the checks; name a shape with `{box: 'pixel'}` so bounds and
visibility checks can see it. `means` tags a legend meaning. Declare the meaning-to-theme-colour
mapping in `video.json.legend` and keep it consistent in every chapter.

| Context or helper | Use |
|---|---|
| `c.t`, `c.dur` | Current clip time and duration in seconds. |
| `c.at('01')`, `c.end('01')`, `c.word('01', 2)`, `c.phrase('01', 'new colour')` | Narration times within the clip. |
| `c.cue('s1-enter')`, `c.P(start, seconds, ease)` | An event's local time and animation progress. |
| `c.own(name, span, draw)`, `c.ground(draw)` | Declared lifetimes: what each thing is for and how long it stays. |
| `c.S.rect`, `circle`, `text`, `line`, `path` | Keyed SVG primitives; templates show signatures and options. |
| `c.S.strike`, `callout`, `closeUp`, `blur`, `el` | Subject treatments and an escape hatch for SVG elements. |
| `c.asset(file)` | An asset URL that works on the desk and in the renderer. |
| `c.header`, `c.view` | Reserved header height and the usable `[x, y, w, h]` below it. |
| `c.camAt(keys)`, `c.frameOn(region, options)` | A time-based camera and a region fitted into the view. |
| `c.focus`, `c.shots`, `c.recall`, `c.scene`, `export const join` | Film grammar (`grammar.md`). |
| `c.sentences`, `c.chapters`, `c.title`, `c.index` | Context from the shared timeline. |

`c.camAt([[t0, {x, y, z}], [t1, c.frameOn([x0, y0, x1, y1]), 'heavy']])` moves between keyed
camera states. The center is in pixels and `z` is zoom. `bg`, `main` and `fx` layers move with the
camera; `over` and `ui` stay fixed. An optional `scenes/overlay.js` draws over all chapters and
is owned by the main session.

`c.kit` supplies `C` theme colours, `ease`, `lerp`, `clamp`, `keyed`, `stagger`, `pulse`, `spring`,
`track`, `countUp`, `follow`, `settle`, `wobble` and `rng(seed)`. `keyed` interpolates
numbers or arrays, `follow` trails a time-based source and `settle` adds a decaying physical settle. Named eases include `out`, `in`, `inOut`, `smooth`, `back`, `heavy`,
`float` and `snap`. `studio glossary [--term WORD]` connects motion words to helpers and examples.

Import live helpers through `@studio/`, such as `@studio/kit.js`. Import three.js through `three`
or `three/addons/...`. Absolute `/engine/` imports break the desk
and renderer. Full signatures: `templates/live/scenes/example-chapter.js`, `engines/live/src/`.

## Depth, light and plates

3D only after the admission test in `taste.md`; abstract subjects stay 2D, physical metaphors unlit.
`c.L` draws glowing points and lines for scale: `references/light.md`.

`c.G` draws keyed 3D objects below the SVG stage. `G.mesh(key, kind, params, options)` supports
box, cylinder, tube, sphere, ring and extrude geometry. Options include `at`, `rot` in degrees,
`scale`, `color`, `op`, `edges`, `box`, `means` and `view`. `G.line` draws a 3D polyline.
The flat look uses three face tones and pixel outlines. Call `G.lit({key, intensity, shadows})`
before the solids to use physical materials, soft shadows, roughness and metalness.

A shot is `{target: [x, y, z], az, el, span, fov}`, with world y up. `c.shot(keys)` interpolates
shots; `G.camera(shot)` sets one directly. `c.flatShot()` maps world `(x, 0, z)` onto stage `(x, z)`.
Use the same coordinates to open a diagram into depth. `G.project(point)` returns stage pixels
for an upright SVG label; `G.scaleAt(point)` gives its scale. `c.frameOn3(points, options)` fits
world points in view. `G.camera(shot, {view, rect})` creates a separate panel camera. The worked
example is `templates/live/scenes/example-3d.js`; physical impact helpers are in `example-feel.js`.

For a Blender plate, configure `video.json.plates`:

```json
{"s1": {"script": "sims/object.py", "inputs": ["sims/object/*.py"],
        "project": ["head"], "draft": {"samples": 16}, "final": {"samples": 64}}}
```

The plate script defines `build(scene, ctx)` and `pose(scene, t, ctx)`; pose is a function of clip
time. `ctx["cues"]` is a dictionary of local cue times. Start from
`templates/blender/scene.py`. `c.plate()` draws the plate behind the live scene and
`c.plate.at('head')` gives the projected point for a live label. Hide unseen objects rather than
fading transparent geometry. `studio plate VIDEO s1 --probe` measures a few frames before a long
render; `--quality final` renders full-resolution frames. Plate caches key on the script, inputs,
profile and cues and can resume missing frames.

## Code performed live

Call `c.kit.Editor(c, props)`, `RunTerminal(c, props)` and `ProgramWindow(c, props)` from a live
chapter. They replay `data/typing.json`, the same stream that times the keys. Code components use
`at: [x, y]`, `w` and `h` in eight-unit coordinates centered on the picture, y up. Their `size`
uses the established code type scale and has an 18 px floor. Ordinary `c.S` drawing stays in pixels.

`Editor` takes `typing`, `ids` (burst names), `at`, `w`, `rows`, `title`, optional `from`/`focus`
and `view` from `data/codeview.json`. It preserves wrong text, corrections, caret, mode and save
states. The view adds open intervals, folds, line highlights and a full-program payoff.
`HelperCard(c, {view, id, at, w})` shows a timed explanation of a folded or external piece.
`RunTerminal` takes the same typing/ids and displays the captured command and output.
`ProgramWindow` takes typing/ids, at/w/h and `draw(id, pop, context)`. Draw the actual result in
`context.window` (`x, y, w, h` in pixels); the kit clips, closes and opens it on the run’s frames.
Use stable, distinct `name` values for multiple
instances. See `templates/live/scenes/example-code.js` and `engines/live/src/code.js`.

`CodePanel` shows recorded `source: {text, sha256}`, an optional 1-based `range`, `current` line,
`plumbing` line numbers, `markers` and token highlights. `Terminal` shows captured
`runs: [{argv, stdout, stderr, exit}]` with `progress` and `maxLines`. Both take at/w/size/name.

`studio typing VIDEO PLAN.json` replays edits between recorded file versions, verifies the final
buffer byte for byte and schedules keystrokes with human rhythm. The main session runs it because
it writes shared `data/typing.json`, typing cues and `audio/sfx.json`. Plans list `sources`,
`bursts` and optional run output; operations include paste, open, put, change, subst, delete,
yank, save and run. Each can have an anchor it is `due` by, a `start` anchor and `think` time.
A text segment's `typo` asks for characters to be mistyped and corrected. Keep actual program
versions and captured run output in data. The full schema is at the top of `typecode.py`.
`codeview.py` documents optional editor folds and highlights, checked with `--only code-view`.

## Screens

A screen film keeps one log of its desktops, `data/screens.json`, drawn by `screens-draw.js`;
`studio screens VIDEO` writes its sounds. See `screens.md`.

## Sound and the mix

New videos start with an empty `audio/sfx.json`. Default to silence. Add only the exact tactile
events listed in `research/sound.json`; never add sounds to abstract arrivals or reveals.
For mouse clicks, use `kit:mouse-click-pixeliota` (Pixeliota’s CC0 computer-mouse recording,
audition B selected by Patrik). It is the kit’s `click` default and the screens layer’s default;
keep its press/release pair together. Use an explicit `sound` as below: a bare `type: "click"`
retains the legacy synth voice. Use `studio sound-lab VIDEO` to audition other permitted effects
in context; change the mouse recording only for a deliberate, auditioned choice. `studio sfx VIDEO FILE`
accepts a JSON list of effects and stores them in `audio/sfx.json`:

```json
[{"t": "s1-button-press", "type": "click", "sound": "kit:mouse-click-pixeliota",
  "gain": 0, "visual": "land"}]
```

The time can be a cue name, beat name, absolute second or narration anchor. `sound` selects
`synth:NAME`, `kit:ID`, `kit` for a type's default recording, or `asset:PATH`. A list is a varied
sample pool. A type without a sound selects its synth voice when available. Recorded sounds land
on their measured transient peak, with a trim that preserves perceived level. The kit copies
recordings into the video's assets with provenance, so rendering never depends on a loose cache.
`visual` (`cut`, `move`, `land`, `appear`) tells audio-check what picture event to measure.

Dense activity uses streams: one effect with `events`, each relative to its cue and carrying a
kind, and a `sounds` mapping for those kinds. Streams preserve their exact visual event times;
recorded key grains provide texture, with accents for Enter and run. `streams.py` documents the
schema. Use gain 0 as the starting point for typing streams; their grain levels are calibrated.
Generated typing effects retain their `source` tag when other effects are replaced.

The mix bus sums narration, effects and other tracks with shared room, presence and
ducking. `audio/tracks.json` accepts `{file, start, gain, in, out, role}`; music comes from the
palette (music.py; `"music": false` drops it). `studio beats VIDEO TRACK` records a beat grid for a supplied track. `audio.py` holds the mix contract. A finish applies one fixed gain to the whole mix, with a
true-peak limiter, preserving quiet pauses. `studio audio VIDEO` defaults to −16 LUFS and
−1.5 dBTP; `--lufs -14` suits a requested social export.

`studio audio-check VIDEO [--cut N]` measures sync, transient-to-picture timing, audibility,
loud effects, music level, masking, pauses and loudness. It writes `out/audio-check.json`, a sound
sheet and listening timecodes, heroes first. It compares the saved cut with
its source keys. Typed streams also check each key's frame against its sound,
then correlate recorded attacks with the cut audio. Masked keys stay unverified.
Inspect warnings and listen; measurements do not establish
that pronunciation or balance sounds right. A missing listening pass never blocks a cut.

## Commands for the loop

| Command | Result |
|---|---|
| `panel VIDEO` | Parallel expert, viewer and editor findings in a plain review file. |
| `shoot VIDEO` | Narration, timeline and chapter briefs with spawn prompts. |
| `check VIDEO --chapter CLIP` | Private chapter checks and stills under `.cache/chapters/CLIP/`: a FAIL is a limit to fix, a LOOK a place to inspect. |
| `intended VIDEO [--chapter CLIP] --check NAME --at T [--to T] --reason TEXT` | Answers a LOOK with why it is meant; a changed sentence reopens it, and a limit cannot be answered. |
| `watch VIDEO --chapter CLIP [--note FILE]`, `watch VIDEO --fresh`, `done VIDEO --chapter CLIP` | The muted self-watch and its record, a fresh viewer, and the gate that ends a chapter job. |
| `kind VIDEO [KIND]`, `world VIDEO`, `lifetimes VIDEO --chapter CLIP` | The film's kind and what it needs; the example walked through every chapter; the owners on screen per sentence. |
| `attention VIDEO [--chapter CLIP] [--movie FILE [--range A B]]` | staging.md's audit, of a fresh draft or an existing file. |
| `variant VIDEO --chapter CLIP --scene FILE --out MP4`, `blind VIDEO NAME --pair CLIP OLD NEW` / `--tally` | Another version of a moment from `data/CLIP/variants/`, and a blind comparison with its tally. |
| `frame-diff VIDEO OLD NEW`, `findings VIDEO --shared DIR`, `polish VIDEO --status` | The polish tools (`polish.md`). |
| `voice-check VIDEO --drift`, `takes VIDEO --paragraph ID [--fetch] [--choose N]` | A hint at a paragraph in a different voice or setting (it misses a drifting accent, which a listener hears), and other takes of a paragraph chosen blind. |
| `pattern add VIDEO --chapter CLIP --range A B --name NAME --reason TEXT`, `pattern list` | Proven beats kept in the user's Studio home. |
| `cut VIDEO [--stills-only] [--quality draft|final]` | Saved stills and an incremental playable version. |
| `review-pack VIDEO --chapter CLIP [--cut N]` | Frame, motion and sound evidence from that cut, with one brief for the combined review and one for attention. |
| `suggest VIDEO FILE` | Reviewer findings as suggested desk notes. |
| `desk VIDEO`, `serve VIDEO` | The local desktop review page. |
| `notes VIDEO`, `wait VIDEO`, `status VIDEO TEXT` | The note loop described in `desk.md`. |
| `still VIDEO CLIP T --out PNG`, `boxes VIDEO CLIP T` | A clip-local frame and its named-element bounds. |
| `duration VIDEO CLIP`, `render VIDEO CLIP --out MP4` | Engine frame count and a silent chapter render. |
| `check VIDEO [--all] [--only CHECKS] [--format FORMAT]` | Length, determinism, bounds, legibility, overlaps, pacing and other diagnostics. |
| `sheets VIDEO OUTDIR [--strip CLIP T] [--windows FILE]` | Contact sheets, strips and label crops from a cut. |
| `look-sheet VIDEO` | Optional element and state sheets in the video's own engine. |
| `capture URL VIDEO`, `asset add|library|restore|list VIDEO` | Images and sound assets with provenance; `list --credits` prints credits. |
| `stage VIDEO NAME`, `stage VIDEO --report` | Timing marks and elapsed time; `waiting` separates user wait; the render times of each cut and the first-cut findings of past films. |
| `publish VIDEO --by NAME` | The shipping decision, final master, caption file, web copy, poster, page and colophon. |
| `captions VIDEO` | The caption file `out/captions.vtt` from the timeline, without rendering. |
| `export VIDEO --formats 16:9,9:16,1:1` | Reframed formats on the same timeline with separate layout checks and caches. |
| `clean VIDEO --dry-run`, `clean VIDEO [--videos]` | Expendable caches and previews; deleting eligible old movies is explicit. |
| `commit VIDEO MESSAGE` | A source checkpoint that respects signing and preserves unrelated staged work. |
| `media push VIDEO [PATH...]`, `media pull VIDEO [--dry-run]` | Media Git ignores, kept by SHA-256 in the bucket and listed in `media.json`. |

Shared commands wait on file locks. Chapter checks and review packs have disjoint work folders.
The deterministic checks catch actual frame and audio problems. Full-video checks retain optional
staging and code-view diagnostics where those files exist. Long holds and motion warnings need
interpretation against the story. Unchanged chapters reuse checks, narration and render keys.

Cuts retain their records and saved movies by default. Opened, noted, final and protected cuts
remain protected during cleanup. Inspect `clean --dry-run`; avoid manual cache deletion while
agents are using it. `studio commit` uses the video's ignore rules for generated media and caches;
asset provenance and paid narration responses remain checkpointable.

## The standing ablation

Run `studio ablation [--topic "shaders"]`. It creates two separate folders under
`$STUDIO_HOME/ablation/<date>/<run>/`, prints their prompts and launch commands, and writes
`comparison.json` for timings and user notes. The bare launch uses Claude's safe mode with skills
disabled; the Studio launch explicitly loads this plugin. Neither agent runs until a later
session launches it. Use the same model, initial topic and length. Record user waiting separately
and save the briefs each approach develops. Compare playable videos side by side for clarity,
level, breathing room, frame occupancy, performed events and sound. Keep the user's own verdict.
