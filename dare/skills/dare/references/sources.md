# Where the rules come from

Each rule in the skill traces to a source below or to the trials described in `../DESIGN.md`. The
2026 items were found by web search on 29 November 2026 and are summarized from the reporting, not
from the primary papers; their figures differ between outlets and are marked as approximate. The
older items are standard references, cited from memory and not reread for this skill.

## Design and measurement in 0.4

- [Heilmeier's questions for research programs](https://www.darpa.mil/about/heilmeier-catechism).
  Distinguish a test of the risky idea from the final test of user benefit.
- [Brendan Gregg, Performance Analysis Methodology](https://www.brendangregg.com/methodology.html).
  Begin with a concrete complaint and workload. Pick measurements that distinguish
  explanations, then stop investigating when a decision is possible.
- [Mokhov, Mitchell and Peyton Jones, Build Systems à la Carte](https://www.microsoft.com/en-us/research/publication/build-systems-la-carte/).
  Decompose an existing system into decisions that can be recombined. Use this
  approach to imagine a different design while preserving the original contract.
- [Agent Skills authoring guidance](https://agentskills.io/skill-creation/best-practices).
  Give each reference a loading condition. Evaluate the difference it makes.

## Historical context for the original version

These were motivational examples in early versions. They are not inputs to estimates.

- Bun, Zig to Rust (2026). About 535,000 lines ported in roughly 11 days with up to 64 concurrent
  agents, by most reports; Jarred Sumner's own post says six days. Each writing agent had at least
  two review agents whose only job was to find reasons the code failed, and Bun's test suite, written
  in TypeScript, served as a language-neutral oracle. Sumner described the branch as an experiment
  with a high chance of being discarded. Commit counts and cost estimates vary between reports.
  [Sumner on X](https://x.com/jarredsumner/status/2060050578026189172),
  [OpenNash summary](https://opennash.com/blog/ai-led-rust-migrations-verification-legacy-systems),
  [Developers Digest on his talk](https://www.developersdigest.tech/blog/jarred-sumner-ship-millions-lines-agent-written-code-ai-engineer-2026).
- Sumner has also floated ahead-of-time compilation of JavaScript and TypeScript, with an early
  preview reported on a large CLI. [Digg summary](https://digg.com/ai/escv9hot).
- Navier–Stokes (OpenAI, 8 September 2026). A finite-time blow-up construction for the forced
  equations, from roughly 10,000 agents over about 88 hours, with a Lean formalization. It covers
  the forced case, not the unforced problem most people mean; independent review was incomplete
  at the time of the reporting, and OpenAI said it would not claim the prize.
  [OpenAI](https://openai.com/index/navier-stokes-solution/),
  [CNBC](https://www.cnbc.com/2026/09/09/openai-navier-stokes-math-problem-solved.html),
  [NPR](https://www.npr.org/2026/09/22/nx-s1-5968588/openai-navier-stokes-problem-mathematicians-learn-little),
  [ScienceABC](https://www.scienceabc.com/pure-sciences/navier-stokes-openai-singularity-what-was-proved-what-is-open).
- Riemann hypothesis (Anthropic, 20 November 2026). A Lean proof of RH and its generalization to
  Dirichlet L-functions, released by Levent Alpöge using Claude. The Lean FRO and Mathlib stated
  full confidence in it; a human-readable proof had not been published and the community had not
  yet accepted it.
  [Washington Post](https://www.washingtonpost.com/technology/2026/11/20/using-anthropic-ai-mathematician-claims-have-solved-riemann-hypothesis/),
  [Nature](https://www.nature.com/articles/d41586-026-03812-7),
  [Phys.org](https://phys.org/news/2026-11-sacred-mathematics-riemann-hypothesis-ai.html).
- A Lean check does not by itself guarantee the accompanying prose proof is right.
  [arXiv:2610.08144](https://arxiv.org/pdf/2610.08144).

Used for: the claim that the agent's sense of scale is out of date, the "one writer, two breakers"
rule, the rewrite family's method, and the rule that a proof with holes is not done.

## Ambition and targets

- Astro Teller, "Google X Head on Moonshots: 10X Is Easier Than 10 Percent", Wired, 2013. A 10x
  target forces you to drop the assumptions a 10% target lets you keep.
- Richard Hamming, "You and Your Research", 1986. If you do not work on important problems, it is
  unlikely you will do important work.

Used for: the order-of-magnitude target and the assumption ladder; "take the biggest move the
verifier can check".

## Estimating

- Bent Flyvbjerg, reference-class forecasting (with Dan Gardner, *How Big Things Get Done*, 2023).
  Estimates fail mostly from the wrong reference class, not from bad arithmetic. An agent
  estimating its own work from human-team experience is using the wrong class.
- Enrico Fermi's estimation method: bound the answer from first quantities before measuring.

Used for: estimates in agent units, calibration on this run's own timings, and the floor.

## Measuring and constraints

- Eliyahu Goldratt, *The Goal*, 1984. Improve the constraint; improvement anywhere else does not
  change the output.
- Brendan Gregg, *Systems Performance*, and the USE method. Measure before acting; find where the
  time goes.

Used for: "measure before believing anything" and "the constraint moves after every win".

## Not fooling yourself

- Charles Goodhart (1975), in Marilyn Strathern's phrasing: when a measure becomes a target, it
  ceases to be a good measure.
- Richard Feynman, "Cargo Cult Science", 1974. The first principle is that you must not fool
  yourself, and you are the easiest person to fool.
- Fred Brooks, "No Silver Bullet", 1986. Essential complexity does not yield to tools; some
  targets are impossible, and saying so is part of the work.

Used for: the frozen verifier, the held-out corpus, the forbidden moves, and the floor as a valid
result.

## Deleting, testing, proving

- Ken Thompson, attributed: "One of my most productive days was throwing away 1,000 lines of code."
- Koen Claessen and John Hughes, "QuickCheck", ICFP 2000. State properties and let generators find
  the cases.
- Leslie Lamport, TLA+. Write invariants down and check them mechanically.

Used for: the size and correctness families, and the revert check for property tests.
