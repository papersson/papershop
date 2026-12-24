# papershop

A small Claude Code plugin marketplace.

| Plugin | What it does |
| --- | --- |
| [`worklog`](./worklog) | Query your Claude Code transcripts as a personal work history — time reports, per-task activity logs and runbooks, friction analysis, resume-context packs, find-and-reopen, and mining recurring corrections into CLAUDE.md rules. The heavy, many-session analyses run as dynamic workflows. |
| [`prose`](./prose) | Improve writing style without changing content. Two modes: `rewrite` returns clean prose silently; `review` returns a located, attributed critique that teaches. Strips AI/LLM and bad-prose signatures, moves toward careful human writing. Grounded in a curated craft corpus. |
| [`studio`](./studio) | Make narrated explainers with a shared story, a parallel chapter shoot and a local desk for sentence notes. Uses the user’s taste, Kokoro narration, recorded sound, one timeline and incremental live scenes. The user locks the story and says when to ship. |
| [`visually-explain`](./visually-explain) | Make a narrated explainer film from one sentence. Compare short clips from three sketches, pick one to finish and give notes in chat or on the review page. |
| [`present-your-work`](./present-your-work) | Present finished work to the person who asked for it, the way a colleague would tell them: what is now true, why it was done this way and its key idea, the one thing that could change their mind beside the answer, and what they now have to decide. Quick mode writes a few paragraphs in the chat in under a minute, with a one-second script for private labels, budgets, superlatives, log-like telling and machine-written prose. Visual mode tells the same story as a click-through page on its own small engine, one change per click with one place to look. It explains the work rather than proving it. |
| [`decisions`](./decisions/skills/decisions/SKILL.md) | Handle routine calls independently. When a trade-off needs your judgment, see one decision at a time. On HTML hosts, [interactive cards](./decisions/skills/decisions/references/patterns.md) keep the recommendation, evidence and editable reply together. Also works in plain chat and native prompts. [Local learning](./decisions/skills/decisions/references/capture.md) saves generalized comparison patterns when permitted. Set `PAPERSHOP_DECISIONS_DIR=off` to disable. |
| [`elicit`](./elicit/skills/elicit/SKILL.md) | Turn a request into an expert brief. Learn the ideas through an example, see which method fits and what would change that judgement, then hand a colleague a self-contained procedure with independent checks. Uses supplied context and existing knowledge. Stops before research or execution. [Comparison with 0.4.4](./elicit/tests/results.md), [teaching examples](./elicit/tests/teaching.md) and [shorter briefs](./elicit/tests/handoffs.md). |
| [`polish-ui`](./polish-ui) | Autonomously hill climb a UI you already like within a scope-sized budget of minutes, hours or days. Preserve its character, evaluate focused candidates with measured checks and independent visual review, and continue until the budget or an evidenced plateau. Returns before/after evidence and a reviewable diff. |
| [`walk-me-through`](./walk-me-through) | Explain a mechanism, or a system as a few chapters, as a local click-through page. Each click changes one thing on a stage drawn from the real data, the eye has one place to look (the subject lit, the rest stepped back), and a caption of at most 12 words sits beside its subject on every click, so each screen is understood with nobody explaining it. It decides first whether a sentence would do, writes the page as a click list for approval, shows stills of the cast, builds it with a small engine (no dependencies, opens from disk), and checks it with a script that enforces the rules at three window sizes, screenshots, an attention reviewer and a fresh reader. |
| [`correctness`](./correctness) | Find the bugs example tests cannot reach in stateful, concurrent or message-driven code. Research a system under test into a catalog of testable properties and assumptions with evidence, fake the dependencies that cannot be run and verify the fakes, build a workload that explores it with faults (a Hegel state machine, or Bombadil for web and terminal UIs), review how well its inputs explore, check the properties with mutation testing, and audit stored data against them. Follows the terminology and strategies of Antithesis's public agent skills, without needing the product. |
| [`dare`](./dare/skills/dare/SKILL.md) | Rethink a design from first principles, trace a supposed limit to its source, or pursue an ambitious engineering target. See which assumptions cost the most, what an ideal solution would change and how cheaply you can get there. For major changes, estimate the bounds, freeze the checks and have an independent reviewer try fresh inputs. |
| [`apply-jobs`](./apply-jobs) | Set up and run a local-first job search on Windows, macOS, or Linux: OS- and harness-aware preflight with browser auto-setup, three frontier LaTeX CV variations with portrait support and ATS checks, proactive market and role advice, curated job shortlisting, human-in-the-loop ATS form filling behind a pre-submit checkout card, and an application ledger for instant recall when companies reply weeks later. |
| [`ui`](./ui) | Design, build, and verify new UI/UX work across web apps, operational tools, mobile views, and standalone pages. Starts from the domain's primary artifact and direct causal controls rather than generic dashboards, strips artificial truncation, redundant copy, and dead controls, and checks rendered desktop, mobile, and dark states with a standard-library browser script. |
| [`digital-textbook`](./digital-textbook) | Turn a subject and trusted sources into a digital book that teaches it from first principles and is a pleasure to read. It finds the chain of problems that leads to the subject, writes around an example that develops, draws the figures, and sets it as one offline HTML file with contents, look-ups, notes and a saved place. It can also set a text you already like without changing its words. |
| [`requirements-engineering`](./requirements-engineering/skills/requirements-engineering/SKILL.md) | Find out what a project's stakeholders want and what a solution must satisfy, in the field's established vocabulary. Works on a new project or an existing one, from a brief, code, docs, notes or interview transcripts. Returns one page of at most 400 words to correct: the goal, a counterexample, numbered corrections and the next step. What you agree on is then carried into later work. A compact course on requirements engineering is part of the skill and loads with it. |

## Install

Add the marketplace once:

```
claude plugin marketplace add papersson/papershop
```

Then install any of them:

```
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
claude plugin install digital-textbook@papershop
claude plugin install requirements-engineering@papershop
```

`worklog` also ships a Nix flake (it has a Python engine to build); see
[`worklog/README.md`](./worklog/README.md) for the flake input and home-manager
wiring. `prose` is pure Markdown — no build, install via the
plugin command above. `present-your-work` is Markdown, standard-library Python scripts, and one JavaScript and one CSS
file for its pages, with nothing to build; its page checks drive an installed Chrome or Chromium. `elicit`, `correctness` and `requirements-engineering` are pure Markdown; `dare` uses Markdown and two standard-library Python scripts. The audit uses Git and its optional timing check uses Bash. `polish-ui` is Markdown and JSON, with no build step; it uses the target project's preview tools. `ui` is Markdown and one standard-library Python script that drives an installed Chrome or Chromium. `walk-me-through` is Markdown, one JavaScript and one CSS file, and standard-library Python scripts that drive an installed Chrome or Chromium. `studio` runs through its own `bin/studio`, which loads its own flake (see
[`studio/README.md`](./studio/README.md)). The retired `tutor` plugin's lessons rebuild with the kit
each one copied; `nix develop .#tutor` still provides that kit's system tools (Manim's cairo and
pango, espeak-ng, ffmpeg, the IBM Plex fonts).

## Archived

`archive/` holds plugins that are no longer in the marketplace: `cartograph`, `groundwork`,
`performance-engineering`, `project-triage` and `screenshot-pane`. They are kept as they were last
released; to bring one back, move it to the root and add its entry to `marketplace.json` again.
