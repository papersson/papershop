# The film language check (`visually-explain/language/`)

One command that compares a checkout of the tool with a base checkout, written before the typed
model of a direction and the attempts record existed (6 December 2026, base 6b3b5fa).

    nix develop .#visually-explain -c python3 visually-explain/language/check.py \
        --tool <checkout> --base <base checkout> [--seed N] \
        [--only bytes,refusal_text,consumers,refusals,record,gate,frozen]

What each section does:

- `bytes`: renders every fixture film (and two edited states) with both checkouts and compares
  every output file by sha256. It then starts `incremental/check.py` with a 900 s limit, which a
  busy machine exceeds; run that check directly instead.
- `refusal_text`: feeds seeded damaged texts to both readers and compares accepted or refused,
  and each refusal's `str`, line and reason.
- `consumers`: an AST scan for reads of `.verb`, tests against a verb string and splits of a
  name, with the base's counts beside the checkout's.
- `refusals`: every place that builds a `Refusal` passes an id from `story.REFUSAL_IDS`.
- `record`: a `make` through a fake writer whose first answer for one chapter is refused; the
  attempt must be in `attempts.jsonl` with its id and text, stderr and bytes equal to the base's.
- `gate`: plants faults in a copy of the tree and expects `script/test gate` to refuse each.
- `frozen`: no file under `film/` renamed or removed; prompts and frozen tests unchanged.

Read its numbers, not its PASS and FAIL, in four places where the code was decided differently
after this check was written:

- `consumers` (b) counts every attribute named `who` or `what`; `who` is a typed field of a
  direction, and an overlay and a finding have fields of those names.
- `refusals` calls a helper that passes its `id` argument on "non-literal"; the literal is at the
  helper's call.
- `record` expects `tokens` to be an object (it is an int) and an accepted row to hold no refusal
  (an accepted drawing keeps its weak-pose refusal).
- `gate`'s seventeenth kind counts every `match` that names a `direction.py` class; a kind added
  to `Direction` reaches only the matches that range over `Direction`.
