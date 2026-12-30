# papershop

A small Claude Code plugin marketplace.

| Plugin | What it does |
| --- | --- |
| [`nano-banana`](./nano-banana/skills/nano-banana/SKILL.md) | Draw an illustration or a consistent series, create a complete page, or test transparent layers and interactive SVG. Includes offline extraction and review tools. |
| [`worklog`](./worklog) | Query your Claude Code transcripts as a personal work history — time reports, per-task activity logs and runbooks, friction analysis, resume-context packs, find-and-reopen, and mining recurring corrections into CLAUDE.md rules. The heavy, many-session analyses run as dynamic workflows. |
| [`prose`](./prose) | Improve writing style without changing content. Two modes: `rewrite` returns clean prose silently; `review` returns a located, attributed critique that teaches. Strips AI/LLM and bad-prose signatures, moves toward careful human writing. Grounded in a curated craft corpus. |
| [`studio`](./studio) | Make narrated explainers with a shared story, a parallel chapter shoot and a local desk for sentence notes. Uses the user’s taste, Kokoro narration, recorded sound, one timeline and incremental live scenes. The user locks the story and says when to ship. |
| [`visually-explain`](./visually-explain) | Make a narrated explainer film from one sentence. Compare short clips from three sketches, pick one to finish and give notes in chat or on the review page. |
| [`present-your-work`](./present-your-work) | Present finished work to the person who asked for it, the way a colleague would tell them: what is now true, why it was done this way and its key idea, the one thing that could change their mind beside the answer, and what they now have to decide. Quick mode writes a few paragraphs in the chat in under a minute, with a one-second script for private labels, budgets, superlatives, log-like telling and machine-written prose. Visual mode tells the same story as a click-through page on its own small engine, one change per click with one place to look. It explains the work rather than proving it. |
| [`decisions`](./decisions/skills/decisions/SKILL.md) | Handle routine calls independently. When a trade-off needs your judgment, see one decision at a time. On HTML hosts, [interactive cards](./decisions/skills/decisions/references/patterns.md) keep the recommendation, evidence and editable reply together. Also works in plain chat and native prompts. [Local learning](./decisions/skills/decisions/references/capture.md) saves generalized comparison patterns when permitted. Set `PAPERSHOP_DECISIONS_DIR=off` to disable. |
| [`elicit`](./elicit/skills/elicit/SKILL.md) | Turn a request or conversation into an expert brief with a goal, limits and proof. Learn the key ideas, see which judgement changes the work and give a colleague an independent check. Spot recurring work while keeping the brief within scope. Uses supplied context and existing knowledge. Stops before research or execution. [Comparison with 0.4.4](./elicit/tests/results.md), [teaching examples](./elicit/tests/teaching.md) and [shorter briefs](./elicit/tests/handoffs.md). |
| [`polish-ui`](./polish-ui) | Autonomously hill climb a UI you already like within a scope-sized budget of minutes, hours or days. Preserve its character, evaluate focused candidates with measured checks and independent visual review, and continue until the budget or an evidenced plateau. Returns before/after evidence and a reviewable diff. |
| [`walk-me-through`](./walk-me-through) | Explain a mechanism, or a system as a few chapters, as a local click-through page. Each click changes one thing on a stage drawn from the real data, the eye has one place to look (the subject lit, the rest stepped back), and a caption of at most 12 words sits beside its subject on every click, so each screen is understood with nobody explaining it. It decides first whether a sentence would do, writes the page as a click list for approval, shows stills of the cast, builds it with a small engine (no dependencies, opens from disk), and checks it with a script that enforces the rules at three window sizes, screenshots, an attention reviewer and a fresh reader. |
| [`correctness`](./correctness) | Find the bugs example tests cannot reach in stateful, concurrent or message-driven code. Research a system under test into a catalog of testable properties and assumptions with evidence, fake the dependencies that cannot be run and verify the fakes, build a workload that explores it with faults (a Hegel state machine, or Bombadil for web and terminal UIs), review how well its inputs explore, check the properties with mutation testing, and audit stored data against them. Follows the terminology and strategies of Antithesis's public agent skills, without needing the product. |
| [`dare`](./dare/skills/dare/SKILL.md) | Rethink a design from first principles, trace a supposed limit to its source, tackle recurring failures across a system, or pursue an ambitious engineering target. See which assumptions cost the most, what an ideal solution would change and how cheaply you can get there. For major changes, estimate the bounds, freeze the checks and have an independent reviewer try fresh inputs. |
| [`apply-jobs`](./apply-jobs) | Set up and run a local-first job search on Windows, macOS, or Linux: OS- and harness-aware preflight with browser auto-setup, three frontier LaTeX CV variations with portrait support and ATS checks, proactive market and role advice, curated job shortlisting, human-in-the-loop ATS form filling behind a pre-submit checkout card, and an application ledger for instant recall when companies reply weeks later. |
| [`ui`](./ui) | Design, build or review an interface. Study [real products](./ui/skills/ui/references/screens.md), compare layouts on the same task and test interrupted actions, difficult content and recovery. |
| [`fix-visual`](./fix-visual/skills/fix-visual/SKILL.md) | Fix a specific visual defect. Open the relevant images, compare the same view before and after the repair and preserve the parts that already work. |
| [`digital-textbook`](./digital-textbook) | Teach a subject from first principles in one offline HTML book. Show a working opening, follow an example through the illustrations and review each chapter against passages from published writers. Compare revisions without telling the reader which came first. Compose each page around its illustrations. Includes contents, citations, optional figures, personal notes and a saved place. Can also set and illustrate an existing book without changing its words. |
| [`requirements-engineering`](./requirements-engineering/skills/requirements-engineering/SKILL.md) | Gather requirements in conversation. For a new app, model a moment of use before choosing features. Separate what the software can promise from what someone might understand or feel. Ask one question at a time about decisions that change the work. Hand over the goal, limits and proof, or a short page to correct. Includes a compact requirements engineering course. |

## Install

Add the marketplace once:

```
claude plugin marketplace add papersson/papershop
```

Then install any of them:

```
claude plugin install nano-banana@papershop
claude plugin install worklog@papershop
claude plugin install prose@papershop
claude plugin install studio@papershop
claude plugin install visually-explain@papershop
claude plugin install present-your-work@papershop
claude plugin install decisions@papershop
claude plugin install elicit@papershop
claude plugin install polish-ui@papershop
claude plugin install walk-me-through@papershop
claude plugin install correctness@papershop
claude plugin install dare@papershop
claude plugin install apply-jobs@papershop
claude plugin install ui@papershop
claude plugin install fix-visual@papershop
claude plugin install digital-textbook@papershop
claude plugin install requirements-engineering@papershop
```

`nano-banana` uses uv and pinned Pillow for inspection. Live generation needs a signed-in Antigravity CLI
with included quota or an authorized Gemini API key. Both are optional for offline checks.
See [generation and review](./nano-banana/skills/nano-banana/references/generation.md).

`worklog` also ships a Nix flake (it has a Python engine to build); see
[`worklog/README.md`](./worklog/README.md) for the flake input and home-manager
wiring. `prose` is pure Markdown — no build, install via the
plugin command above. `present-your-work` is Markdown, standard-library Python scripts, and one JavaScript and one CSS
file for its pages, with nothing to build; its page checks drive an installed Chrome or Chromium. `elicit`, `correctness` and `requirements-engineering` are pure Markdown; `dare` uses Markdown and two standard-library Python scripts. The audit uses Git and its optional timing check uses Bash. `polish-ui` is Markdown and JSON, with no build step; it uses the target project's preview tools. `ui` and `fix-visual` each include 27 offline reference images and three short interaction clips. The optional `ui` checker uses standard-library Python and installed Chrome or Chromium. `walk-me-through` is Markdown, one JavaScript and one CSS file, and standard-library Python scripts that drive an installed Chrome or Chromium. `studio` runs through its own `bin/studio`, which loads its own flake (see
[`studio/README.md`](./studio/README.md)). The retired `tutor` plugin's lessons rebuild with the kit
each one copied; `nix develop .#tutor` still provides that kit's system tools (Manim's cairo and
pango, espeak-ng, ffmpeg, the IBM Plex fonts).

## Archived

`archive/` holds plugins that are no longer in the marketplace: `cartograph`, `groundwork`,
`performance-engineering`, `project-triage` and `screenshot-pane`. They are kept as they were last
released; to bring one back, move it to the root and add its entry to `marketplace.json` again.
