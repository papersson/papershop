# Generate and inspect

Set `NB` to the directory containing this skill’s `SKILL.md` and work from a writable project directory. Keep results outside the skill. The helper uses Python 3.10+ and a pinned Pillow via uv. Run `uv run --script "$NB/scripts/banana.py" --help` to check setup. After the first setup, `uv run --offline --script` also works for inspection and replay.

## Plan before sending

Use the prompt file exactly as supplied, including whitespace. A plan checks local inputs and reports settings and hashes. It sends nothing, does not read a key and creates no output directory. Review who may receive the content before sending it. Pick an unused directory for every live attempt.

```sh
uv run --script "$NB/scripts/banana.py" agy \
  --prompt "$NB/examples/film-shot.txt" --brief "$NB/examples/film-shot.json" \
  --aspect 16:9 --out art/lamps
```

Repeat `--ref cast=people.png --ref prop=case.jpg` to supply approved references in order. Other roles are `style`, `layout` and `source`. For an edit, put the source first. The model receives the pictures in that order. Write their roles and what to ignore in the actual prompt. The helper never appends text to it.

`--brief` takes a local [shot](../examples/film-shot.json) with a purpose and target frame in pixels. Lists of blank areas, fixed objects and moving parts, and named anchor points, are optional. Match the requested aspect to the shot or plan the crop. The brief is for the receiving artist or renderer and is never uploaded. Keep it free of sensitive data.

## Antigravity

For a requested illustration within the authorized subscription, append `--send` to the `agy` plan. Use a signed-in Antigravity CLI with [usage reporting](https://antigravity.google/docs/cli/commands/usage/) and [workspace hooks](https://antigravity.google/docs/hooks/?tab=cli). The helper requires a subscription quota summary, removes API key variables, disables [credit overages](https://antigravity.google/docs/plans/) for the session and requests the native generator in a temporary workspace. It does not change account settings or grant trust.

A local hook allows one native image call, pins the prompt and ratio, checks reference order and reads the returned image paths. This measures tool calls, not internal service retries. If the hook is unsupported or the receipt is incomplete, check the CLI history before doing anything else. Never count the CLI’s final message or the agent model as proof of the image version. If you already have the built-in generator in a compatible host, you may use it directly under the same quota and permission constraints. State which controls were actually available.

## Gemini API

Use the direct [Gemini Interactions API](https://aistudio.google.com/docs/image-generation) when its controls matter. Check the user’s existing approval, including scope and limits. Check [current rates](https://aistudio.google.com/docs/pricing#gemini-nano-banana-3) before quoting costs. A single call can bill multiple images and thinking. Record per-call usage and track the running total for an approved batch. Stop before exceeding the limit. The helper has no billing dashboard or automatic budget enforcement.

The following are local plans. To actually generate, only with permission, inject `GEMINI_API_KEY` for the sending process using a secret manager and add **both** `--send --allow-metered`. Never pass a key as an argument, write it to the prompt, save it in project files or print it.

```sh
uv run --script "$NB/scripts/banana.py" gemini \
  --prompt "$NB/examples/coast.txt" --size 1K --aspect 16:9 \
  --background transparent --layers sky rocks beacon waves pines --out art/coast

uv run --script "$NB/scripts/banana.py" gemini \
  --prompt "$NB/examples/power.txt" --svg --size 2K --thinking high --out art/ticket
```

The layer list describes expected outputs. The prompt must request the files and order. The coast example deliberately tries forced transparency. Check the first image for an opaque background. Prefer `--background auto` for an existing scene that needs a solid base. The SVG route requests both text and image, with no tool use or prior turn. Each live invocation uses one POST, disables interaction storage and never retries.

## Offline work

```sh
uv run --script "$NB/scripts/banana.py" extract --response saved-interaction.json --svg --out recovered
uv run --script "$NB/scripts/banana.py" inspect recovered/*.svg
uv run --script "$NB/scripts/banana.py" stack art/coast/image-*.png --out coast.png
uv run --script "$NB/scripts/banana.py" sheet --columns 3 --out review.png art/coast/image-*.png coast.png
uv run --script "$NB/scripts/banana.py" compare before.png after.png
uv run --script "$NB/scripts/banana.py" compare before.png after.png --box 40 80 220 310 --expect-same
```

`extract` reads the final model output of a saved Interactions response. Use `--layers` there too if needed. `inspect` reports dimensions and actual alpha counts, or structural clues for SVG. Treat incoming files as untrusted. Never render a suspect document. `stack` checks sizes, uniqueness, a solid base and real foreground transparency. `sheet` labels raster candidates in supplied order. `compare` gives the changed bounding box and pixel count, including invisible colour changes. Review meaning visually.

For a fixed region, give pixel coordinates from the top left. The right and bottom edges are exclusive. Compare lossless captures at the same scale. `--expect-same` fails on any changed pixel in the region. Use the plain comparison and a visual check if compression or text rasterization can vary.

## Read the result

- `manifest.json` records route, request or response hashes, reported model when available, usage, issues and assets. `assets[].role` is the intended role. `shot.anchors` are suggestions. Verify both. A status of `needs-review` means mechanical collection finished. It does not approve the art.
- `image-*` files are unaltered image returns. `response-*.txt` contains final text, and `source-*.svg` is extracted from it. Check each. Files that failed inspection or raised structural warnings have an extra `.txt` extension for review. Intermediate processing and private reasoning are excluded. `prompt.txt` is saved locally on a live run. Gemini requests with no reference data also save `request.json` without authentication headers.
- An existing destination is never reused. If an operation ends with an incomplete manifest, an uncertain network result or a provider error, preserve what arrived and reconcile it with the provider before another attempt. A separate request needs remaining authorization. Never replace the first attempt.
