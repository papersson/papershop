# Terms of art mined from my history (December 2026)

Which terms of art I reach for, counted in my own messages, to feed elicit's reference files. It checks the
draft list in `terms-software.md` against what I actually say, proposes terms the list lacks, and groups the
terms from other fields by domain.

## How it was counted

- **My messages:** 4,985 typed messages, 1,974 from Claude Code (on two machines), 605 from Codex,
  538 from claude.ai chats and 1,868 from cloud Claude Code sessions (the claude.ai export). August 2025
  to December 2026; Claude Code transcripts before May 2026 no longer exist.
- **Only what I typed:** fenced code blocks, long quotations, quoted terminal output, markdown-bold lines and
  pasted documents were stripped, each message was cut at 2,500 characters, and repeats were removed.
  Tool results, skill text, agent-to-agent messages and accepted prompt suggestions were never included.
- **The assistant's column** counts 11,191 assistant replies in sessions where I typed something. It is context:
  it shows which terms I am exposed to, not which I use.
- **A count is the number of messages** that contain the term or an obvious variant ("idempotent" for
  idempotency, "DST" for deterministic simulation testing), matched by a case-insensitive regular expression.
  Sessions are the distinct sessions among my matching messages; first and last are the months of my first
  and last use. Broad patterns were checked by reading the matches and tightened until they held, but
  small counts can be off by one.
- **New candidates** came from reading all my messages (three readers, one slice each) and from frequent
  phrases; a candidate is kept only if I used it in at least two messages. Examples are my own words,
  at most 20 words, with … marking a cut.

## What stands out

- **I use 42 of the 168 draft terms at all, and most only once or twice.** The assistant uses
  123 of them. I name a few anchor ideas and leave the rest of the vocabulary to the model.
- **My software vocabulary is verification.** Deterministic simulation testing, fuzzing, model checking,
  property-based and mutation testing lead my use of the draft, and new candidates join them: invariants,
  state space, fault models, swarm testing, example-based testing, determinism.
- **The draft's derivation family is barely mine.** Of the 32 terms marked † (from my notes),
  10 appear in my messages; memoization, change propagation, IVM and Merkle DAGs never
  do. The idea is in the notes, not in how I talk.
- **Outside software, three domains carry most of my terms:** video craft (staging, attention design,
  game feel and tactility, kodawari, sound design), writing for a reader (glossary, established terminology,
  self-contained, cold reader, AI tells) and teaching (pedagogy, mental model, historical context, spaced
  repetition). I described "attention design" as a term I had made up, though I used it for days before saying so.
- **Some domains are one burst of study.** Networking and cryptography (November 2026), game loops (one
  session in October 2026) and football analytics (September to October 2026) each come from a few weeks
  of learning, so their counts measure a burst, not a habit. The first and last months show it.

## The draft's 168 terms

Sorted by my count; the terms I never used follow the table.

| Term | Cluster | Mine | Assistant | Sessions | First | Last |
|---|---|--:|--:|--:|---|---|
| Observability: wide structured events | operations | 26 | 137 | 18 | 2026-04 | 2026-11 |
| Deterministic simulation testing | verification | 22 | 31 | 18 | 2026-09 | 2026-11 |
| Property-based testing (shrinking) | verification | 9 | 37 | 7 | 2026-09 | 2026-11 |
| TLA+ / lightweight formal methods (Alloy) | verification | 9 | 17 | 6 | 2026-10 | 2026-12 |
| Fuzzing (coverage-guided) | verification | 8 | 21 | 6 | 2026-09 | 2026-11 |
| Hermetic, reproducible builds† | operations | 6 | 44 | 3 | 2026-10 | 2026-11 |
| Change data capture | state | 5 | 1 | 5 | 2026-11 | 2026-11 |
| Algebraic data types (sum types, tagged unions) | types | 5 | 32 | 3 | 2026-10 | 2026-10 |
| Test doubles: fakes vs mocks; verified fakes | verification | 4 | 28 | 3 | 2026-09 | 2026-11 |
| Timeouts on all I/O | limits | 4 | 47 | 2 | 2026-11 | 2026-11 |
| Rate limiting (token bucket) | limits | 4 | 38 | 2 | 2025-10 | 2026-09 |
| Wall clock vs monotonic clock | concurrency | 3 | 20 | 3 | 2026-10 | 2026-11 |
| Mutation testing | verification | 3 | 10 | 3 | 2026-10 | 2026-11 |
| Ratchet† | verification | 3 | 6 | 3 | 2026-11 | 2026-12 |
| Schema evolution (forward and backward compatibility) | change | 3 | 5 | 3 | 2026-11 | 2026-11 |
| Tracer bullet / walking skeleton | method | 3 | 3 | 2 | 2026-10 | 2026-11 |
| Desired-state reconciliation (control loop) | operations | 2 | 33 | 2 | 2026-09 | 2026-11 |
| Single source of truth† | state | 2 | 20 | 2 | 2026-10 | 2026-11 |
| Crash consistency | errors | 2 | 17 | 2 | 2026-10 | 2026-11 |
| Make illegal states unrepresentable† | types | 2 | 13 | 2 | 2026-10 | 2026-12 |
| Parse, don't validate† | types | 2 | 10 | 2 | 2026-10 | 2026-12 |
| Cohesion and coupling | structure | 2 | 5 | 2 | 2026-11 | 2026-11 |
| Event sourcing† | state | 2 | 4 | 2 | 2026-10 | 2026-11 |
| Model-based (stateful) property testing | verification | 2 | 0 | 2 | 2026-10 | 2026-11 |
| Copy-on-write | state | 2 | 11 | 1 | 2026-09 | 2026-09 |
| Let it crash / supervision trees | errors | 2 | 5 | 1 | 2026-09 | 2026-09 |
| Bounded context / ubiquitous language | structure | 2 | 4 | 1 | 2026-12 | 2026-12 |
| Structured concurrency | concurrency | 2 | 4 | 1 | 2026-09 | 2026-09 |
| Idempotency (idempotency keys) | distribution | 1 | 38 | 1 | 2026-12 | 2026-12 |
| Napkin math (numbers every programmer should know) | limits | 1 | 23 | 1 | 2026-11 | 2026-11 |
| Partitioning and hot keys | distribution | 1 | 20 | 1 | 2025-10 | 2025-10 |
| Statecharts / explicit state machines | state | 1 | 18 | 1 | 2026-07 | 2026-07 |
| At-least-once / at-most-once delivery | distribution | 1 | 13 | 1 | 2026-11 | 2026-11 |
| Pure functions / referential transparency† | derivation | 1 | 13 | 1 | 2026-10 | 2026-10 |
| Dependency tracking / dependency graph† | derivation | 1 | 10 | 1 | 2026-05 | 2026-05 |
| Incremental computation / self-adjusting computation† | derivation | 1 | 10 | 1 | 2026-12 | 2026-12 |
| Optimistic concurrency control (ETags, compare-and-swap) | concurrency | 1 | 8 | 1 | 2026-11 | 2026-11 |
| No hidden inputs (seams)† | structure | 1 | 7 | 1 | 2026-07 | 2026-07 |
| Differential testing | verification | 1 | 6 | 1 | 2026-10 | 2026-10 |
| Feature flags / dark launch / canary | change | 1 | 4 | 1 | 2026-11 | 2026-11 |
| Conway's law (inverse Conway maneuver) | method | 1 | 3 | 1 | 2026-11 | 2026-11 |
| Innovation tokens (choose boring technology) | method | 1 | 0 | 1 | 2026-11 | 2026-11 |

### Never in my messages (126)

By cluster, with the assistant's count in brackets.

- **types:** Exhaustiveness checking† (18); Phantom types / typestate (6); Opaque types / smart constructors (newtypes) (4); Liskov substitution principle (3); Null as the billion-dollar mistake (option types) (2); Boolean blindness (1); Half-open intervals (1); Primitive obsession / stringly typed† (1); Total vs partial functions (1); Abstraction function and representation invariant (0); Falsehoods programmers believe (0)
- **errors:** Design by contract (12); Never drop an error† (11); Fail fast (6); Dead-letter queue / poison message (2); Circuit breaker / bulkhead (1); Crash-only software (1); Defects vs expected errors (1); Assertions as documentation (assertion density) (0); Define errors out of existence (0); Metastable failures (0); Semipredicate problem (in-band signalling) (0)
- **state:** Write-ahead log (11); Append-only log (10); Derived data vs system of record (8); Persistent data structures (structural sharing)† (2); Bitemporal data (valid time vs transaction time) (1); CQRS† (1); Dual-write problem† (1); Out of the Tar Pit (state as the source of complexity) (1); Values over places† (1); Normalization (normal forms) (0); Object-relational impedance mismatch (0)
- **derivation:** Content-addressed storage† (16); Garbage collection of derived data† (7); Build systems: early cutoff (4); Cache invalidation (as manual work)† (4); Materialized views† (1); Reactive dataflow / signals / FRP† (1); Change propagation† (0); Differential dataflow† (0); Generational caching / versioned values† (0); Glitch freedom (0); Incremental view maintenance† (0); Memoization† (0); Merkle DAG / Merkle tree† (0)
- **distribution:** Exponential backoff with jitter (25); Leases (12); Outbox pattern (transactional outbox) (8); Consensus (Paxos, Raft) (4); End-to-end argument (4); Saga (4); CALM theorem (monotonicity) (2); Local-first software (2); Read-your-writes / monotonic reads (session guarantees) (2); CAP / PACELC (1); CRDTs (1); Fencing tokens (1); Consistent hashing (0); Fallacies of distributed computing (0)
- **concurrency:** Isolation anomalies (lost update, write skew, read skew) (11); Lamport clocks / happens-before (5); Linearizability vs serializability (5); Single writer principle (4); Aliasing XOR mutability (0); Function coloring (0)
- **limits:** Tail latency (tail at scale, hedged requests) (21); Little's law (13); Backpressure (5); Amdahl's law (4); Data-oriented design (4); Everything has a limit† (3); Coordinated omission (2); Graceful degradation / load shedding (1); Mechanical sympathy (1); N+1 queries (1); Universal scalability law (1); Cache stampede (thundering herd) (0)
- **structure:** Information hiding (5); Deep modules (2); Dependency rule (dependencies point inward)† (2); Composition over inheritance (1); Command-query separation (0); Concept design (0); Connascence (0); Expression problem (0); Functional core, imperative shell (0); Hexagonal architecture (ports and adapters) (0); Leaky abstractions (0); Locality of behaviour (0); Rule of three (0); Separation of mechanism and policy (0); Wrong abstraction (0)
- **change:** Consumer-driven contracts (5); Hyrum's law (4); Make the change easy, then make the easy change (2); Expand-contract migration (parallel change) (1); Strangler fig (1); Trunk-based development (small batches) (1); Branch by abstraction (0); Postel's law, and its critique (0); Semantic versioning (0)
- **verification:** Goodhart's law / specification gaming (12); Checks can't pass dishonestly† (5); Metamorphic testing (3); Characterization tests (2); Safety and liveness properties (1)
- **security:** Threat modelling (trust boundaries, STRIDE) (5); Principle of least authority (POLA) (1); Capability-based security (object capabilities) (0); Confused deputy (0); LangSec / shotgun parsing (0); No markup built from strings† (0); TOCTOU (time-of-check to time-of-use) (0)
- **operations:** SLOs and error budgets (13); Cattle, not pets / immutable infrastructure (0)
- **method:** One-way vs two-way doors (11); Premortem (9); Simple vs easy (complecting) (4); Accidental vs essential complexity (2); Gall's law (1); Rule of least power (1); Worse is better (1); Chesterton's fence (0); Pit of success (0); YAGNI (0)

## New software candidates

Terms the draft lacks, with the cluster each would join. Two the draft already covers under another name:
I say "vertical slice" for tracer bullet, and "reproducible environments" for hermetic builds.

| Term | Cluster | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|---|--:|--:|--:|---|---|---|
| Monorepo | structure | 17 | 8 | 11 | 2026-09 | 2026-11 | To be clear, I will very soon be building all kinds of apps, and the monorepo needs to support that. |
| Preview environments | operations | 14 | 1 | 7 | 2026-10 | 2026-11 | what are the properties we really care about in these preview environments, what are the essential point of them? |
| First principles | method | 13 | 16 | 10 | 2026-09 | 2026-11 | Again, think from first principles, don't overfit to my feeling of surprise |
| Continuous integration (CI) | operations | 12 | 88 | 10 | 2026-09 | 2026-11 | Maybe it shouldn't be part of CI, maybe it should be more like a scheduled thing? |
| Latency vs throughput | limits | 12 | 122 | 10 | 2025-10 | 2026-11 | I'd like to deeply internalize via visualization latency and bandwidth and throughput in computing and data systems. |
| Determinism (seeded, deterministic output) | verification | 11 | 123 | 10 | 2026-07 | 2026-12 | Let's perhaps aim to design some software with this "determinism/testability" in mind. |
| Handover / handoff (prompt, document) | method | 11 | 208 | 10 | 2026-05 | 2026-12 | Then we need to create a handover prompt to continue in a new session |
| Invariants | verification | 10 | 27 | 9 | 2026-10 | 2026-11 | can you explain the difference between "property" and "invariant"? |
| Linters as guardrails | verification | 10 | 10 | 5 | 2026-11 | 2026-11 | But anyway, I really like these principles, which ones can become robust lint rules? |
| Domain-specific language (DSL) | structure | 10 | 29 | 2 | 2026-11 | 2026-12 | Make sure the DSL will also be designed with agents in mind. |
| Bottleneck | limits | 9 | 33 | 9 | 2026-09 | 2026-11 | I have a general thought about software verification that the testing environment is the biggest bottleneck. |
| State space (state-space exploration) | verification | 8 | 4 | 3 | 2026-11 | 2026-11 | But to find bugs we haven't thought of, or just tricky bugs, we have to explore the state space. |
| Iteration speed (tight loop) | method | 6 | 11 | 4 | 2026-09 | 2026-12 | With iteration speed i mean more that i can see stuff, give feedback, see the updated version, give feedback, etc. |
| Event loop / event queue | concurrency | 6 | 23 | 3 | 2026-10 | 2026-11 | Pull meaning I drain from the OS event queue, push meaning that the OS sends stuff to our program. |
| Feedback loop | method | 5 | 13 | 5 | 2026-10 | 2026-11 | We should also visualize the feedback loop with the agent. |
| Dependent / refinement types | types | 5 | 8 | 3 | 2026-11 | 2026-12 | how useful would more powerful type theory stuff like refinement types and dependent types be for this DSL? |
| Metaprogramming / macros / comptime | structure | 5 | 23 | 1 | 2026-12 | 2026-12 | I think you need to ground this in use cases where macros show their value. |
| SSH tunnel / port forwarding | operations | 4 | 23 | 4 | 2026-06 | 2026-11 | Also can you explain clearly what ssh tunneling is and how it works? |
| Fault injection / fault model | verification | 4 | 7 | 3 | 2026-07 | 2026-11 | Should we define things like happy paths, user journeys/flows, fault models, etc? |
| Effect systems | types | 4 | 7 | 2 | 2026-11 | 2026-11 | But I am interested in Scala 3 and powerful type systems as well as effect systems |
| Memory hierarchy / data movement | limits | 3 | 29 | 3 | 2026-09 | 2026-11 | …tie it to general concepts like minimizing data movement, memory hierarchy, etc. |
| Microservices vs monolith | structure | 3 | 11 | 3 | 2026-09 | 2026-11 | A typical service-oriented or microservice organization in the industry. |
| REPL / live programming | method | 3 | 17 | 3 | 2026-11 | 2026-11 | The REPL as an agent feedback loop. |
| Swarm testing | verification | 3 | 0 | 3 | 2026-11 | 2026-11 | What are your thoughts on swarm testing. |
| Correct by construction | types | 2 | 2 | 2 | 2026-11 | 2026-11 | One last thing is a last design pass for correctness by construction. |
| Data pipeline / ETL | state | 2 | 21 | 2 | 2026-11 | 2026-11 | Jobs: orchestration pipelines for doing eg ETL |
| Example-based testing | verification | 2 | 0 | 2 | 2026-11 | 2026-11 | Otherwise just example based testing would be enough. |
| Out-of-core processing | limits | 2 | 2 | 2 | 2026-09 | 2026-09 | Which distinct communities … treat larger-than-memory processing as a first-class problem? |
| Sandboxing | security | 2 | 48 | 2 | 2026-09 | 2026-11 | What kind of program, and what exactly is the sandbox? Is v8 a sandbox? |
| Smoke test | verification | 2 | 45 | 2 | 2025-10 | 2026-05 | For the smoke test, fetch this record's PDF and ask Gemini to summarize it |
| Struct of arrays | limits | 2 | 12 | 2 | 2026-10 | 2026-10 | I think later for performance when we need bunch of rectangles we should use SoA over AoS |
| User story | method | 2 | 2 | 2 | 2026-06 | 2026-06 | For the refactoring where the user story context becomes the star of the show… |
| Cross-site scripting / CORS | security | 2 | 6 | 1 | 2026-11 | 2026-11 | I'm fuzzy on CORS and why it has to exist, but it's for security reasons. |
| Happy path | verification | 2 | 7 | 1 | 2026-11 | 2026-11 | Happy path first. Fault inventory. Assumptions and guarantees we rely on. |
| Throwaway prototype / spike | method | 2 | 3 | 1 | 2026-10 | 2026-10 | I want to make a throwaway project where I implement one vertical slice. |
| Workload (driving the system under test) | verification | 2 | 41 | 1 | 2026-11 | 2026-11 | Workload usually means other things though. What does it usually mean? |

Checked and used fewer than twice: Test oracle (0); Snapshot / golden tests (1); Record and replay (0); Regression test (0); Flaky tests (1); Race condition (0); Deadlock (0); Actor model (1); Edge- vs level-triggered (0); Type-driven development (1); Off-by-one error (1); Code as data (homoiconicity) (1); Separation of concerns (0); Dependency injection (0); Abstraction layer / layering (0); Technical debt (0); Breaking change (0); Architecture decision record (ADR) (1); Path dependence / lock-in (0); Migration (schema / data) (0); Rollback (0); Memory-mapped I/O (mmap) (1); Kernel bypass (0); Profiling / flame graph (0); Caching (cache hit, cache key) (0); Event-driven architecture / pub-sub (0); Secrets management (encrypted at rest) (0); Dry run (1); Runbook (1); Infrastructure as code (0); Spec-driven development (1); Requirements elicitation (1); Test / eval harness (1); Git worktree (parallel agents) (1); Atomic commits (one logical change) (1); Git bisect (0).

## Other domains

### Video and animation

| Term | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|--:|--:|--:|---|---|---|
| Explainer video | 39 | 134 | 25 | 2026-09 | 2026-12 | So most of my videos are explainers to explain and understand things for stuff that I understand decently. |
| Juice / game feel / tactility | 16 | 78 | 11 | 2026-09 | 2026-12 | Also use "game feel" ideas to make the video delightful and tactile. |
| Staging | 8 | 83 | 4 | 2026-11 | 2026-11 | Yeah I think it relates to our attention and staging features which I think are super important. |
| Kodawari | 7 | 19 | 6 | 2026-11 | 2026-11 | Start with kodawari on the characters and the world and the 1 minute story. |
| Attention design / directing the eye | 7 | 22 | 4 | 2026-11 | 2026-12 | Like, I think it does a good job of staging and attention design currently. |
| Camera moves (pan, zoom) | 6 | 58 | 5 | 2026-09 | 2026-12 | eh the canvas and the camera movement is too much, let's find some middle ground. |
| Word-picture sync (temporal contiguity) | 5 | 83 | 4 | 2026-10 | 2026-12 | Make it 3D, and make sure it's very well synchronized with the narration |
| Motion design | 4 | 10 | 4 | 2026-09 | 2026-11 | Make it look realistic, and just fantastic motion design. |
| Pacing / breathing room | 3 | 137 | 3 | 2026-10 | 2026-11 | It should never get attention and staging wrong. Room to breathe. |
| World building | 3 | 1 | 3 | 2026-11 | 2026-11 | Should we refine some of the world building based on what has done so far, for future videos |
| Staggering | 2 | 10 | 2 | 2026-11 | 2026-11 | instead of showing them all at once, show one at a time? staggering? |
| Typed code (typewriter effect) | 2 | 24 | 2 | 2026-10 | 2026-11 | Come on, isnt the code typing an amazing opportunity? |
| Visual cast / character design (model sheet) | 2 | 0 | 2 | 2026-11 | 2026-11 | …always start by kind of creating a cast, a visual cast for the things in the video. |

Checked and used fewer than twice: Storyboard / animatic (1); Animating on twos / threes (1); Cold open (1); Exploded view (0); Burned-in captions (1); Contact sheet (1); Hero moment / hero shot (0); Cuts and transitions (jump cut, J-cut) (0).

### Sound

| Term | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|--:|--:|--:|---|---|---|
| Sound design | 8 | 22 | 6 | 2026-10 | 2026-11 | Does studio plugin mention anything about sound design for characters? |
| Sound effects (SFX) / foley | 7 | 25 | 4 | 2026-10 | 2026-11 | let's do that, and let's also stagger the sound effects to match |
| Music bed / sound bed | 5 | 3 | 3 | 2026-11 | 2026-11 | Let's also think about WHEN we should apply bed music. |
| Prosody / delivery | 3 | 20 | 2 | 2026-11 | 2026-12 | …comparing voice quality, prosody, speed, and word-level timing… |
| Noise reduction / dialogue cleanup | 2 | 12 | 2 | 2026-10 | 2026-12 | can you remove the background noise in my recording? |

Checked and used fewer than twice: Room tone (1); Synchresis (0); Ducking / loudness (LUFS) (0).

### Writing

| Term | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|--:|--:|--:|---|---|---|
| Glossary | 29 | 132 | 17 | 2025-10 | 2026-12 | I feel like the architecture and the words we use for the architecture abstractions should come from the glossary. |
| Self-contained (stands alone) | 21 | 42 | 15 | 2025-10 | 2026-12 | Zoom out and re explain this thread in a self contained manner, like you were to explain to someone else |
| AI tells / AI slop / LLMese | 20 | 3 | 8 | 2026-10 | 2026-12 | The writing style is important as well, and I'm just sick of "Claudese". |
| Established terminology (no elegant variation) | 13 | 23 | 9 | 2026-10 | 2026-12 | please use straight forward language with real established terminology, dont paraphrase things or be coy |
| Primer | 9 | 28 | 6 | 2026-09 | 2026-11 | Can you another primer video for how animation works? |
| Cheat sheet | 8 | 18 | 4 | 2026-11 | 2026-11 | Give me a self contained prompt I can paste in Claude code regarding the context and the cheat sheet |
| Cold reader | 7 | 11 | 5 | 2026-09 | 2026-10 | Explain coherently from start to finish; assume target audience is a cold reader |
| Throughline / narrative arc / macro structure | 3 | 8 | 2 | 2026-11 | 2026-12 | And also just the macro story being coherent… |
| Define terms before use | 2 | 11 | 2 | 2026-10 | 2026-11 | A term being introduced before it's used. |

Checked and used fewer than twice: Curse of knowledge (0); Mannered prose (1); Callback (1); Worked example (1).

### Teaching and learning

| Term | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|--:|--:|--:|---|---|---|
| Pedagogy | 35 | 36 | 25 | 2026-01 | 2026-12 | I probably need you to dive deeper into this and explain it clearly and pedagogically, step by step. |
| Spaced repetition / flashcards | 15 | 3 | 5 | 2026-10 | 2026-11 | Also I think it's super important to curate what things should be flash cards… |
| Mental model | 11 | 15 | 8 | 2026-09 | 2026-11 | This also gives you a mental model of where I stand, so use it to shape future guidance. |
| Historical approach (how we got here) | 11 | 25 | 5 | 2026-09 | 2026-11 | Historical context is extremely important for understanding technical concepts deeply |
| Top-down vs bottom-up | 9 | 16 | 5 | 2026-09 | 2026-11 | But I wonder if we should do it top down instead? |
| Socratic method | 6 | 3 | 4 | 2026-11 | 2026-11 | That I can kind of click a button and then I go into Socratic mode. |
| Knowledge graph / skill map | 4 | 16 | 4 | 2026-11 | 2026-11 | Should we draw out the study map for this question? |
| Intuition (visual intuition) | 3 | 1 | 3 | 2026-11 | 2026-11 | I need a stronger visual intuition for many of these things. |
| Cognitive offloading | 3 | 1 | 2 | 2026-09 | 2026-11 | What does "cognitive surrender" mean? |
| Tacit knowledge | 3 | 1 | 2 | 2026-09 | 2026-09 | Elaborate more so I can get a more tacit feeling for this |

Checked and used fewer than twice: Cognitive load (0); Scaffolding (1); Predict-observe-explain (0); Desirable difficulty (0); Running example (1).

### Visual and UI design

| Term | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|--:|--:|--:|---|---|---|
| Visual noise / clutter / chartjunk | 8 | 23 | 8 | 2026-10 | 2026-12 | optimize the readability, remove all noise and clutter, really make it a pleasant reading experience |
| Design system / design tokens | 4 | 23 | 4 | 2026-11 | 2026-11 | But we also need to lock down a design system and design standards before we create anything real. |
| Whitespace / negative space | 4 | 13 | 4 | 2026-09 | 2026-11 | I just want more whitespace between nodes. |
| Colour palette | 3 | 64 | 2 | 2026-11 | 2026-11 | I think we could re-consider our whole color palette/design system to make it less sterile… |
| Usability testing | 2 | 0 | 2 | 2026-11 | 2026-11 | Have we mentioned e.g. usability testing anywhere? should we? |

Checked and used fewer than twice: Visual hierarchy (0); Progressive disclosure (0); Sidenotes / marginalia (1); Mobile-first / responsive (0); Micro-interactions (0); Typography (type scale, measure) (0); Information density (1); Affordance (0).

### LLMs, agents and evaluation

| Term | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|--:|--:|--:|---|---|---|
| Subagents / orchestrator-worker | 54 | 135 | 36 | 2026-04 | 2026-12 | …look at the implementation afterwards with an independent subagent and look for signs of cheating. |
| Overfitting | 23 | 13 | 21 | 2026-07 | 2026-12 | And let's be relatively high level, let's not overfit to the things we have done. |
| Hill climbing | 14 | 21 | 7 | 2026-10 | 2026-12 | Hill climb to get these numbers down while preserving correctness |
| Fine-tuning (SFT) | 9 | 59 | 7 | 2026-01 | 2026-12 | I still don't understand the supervised fine tuning. |
| Eval suite / ground truth | 7 | 153 | 6 | 2026-09 | 2026-10 | We need to set up some kind of eval harness where we can easily and ergonomically and quickly e… |
| Frame sampling (video-native models) | 6 | 9 | 4 | 2026-09 | 2026-11 | do you know anything about argon, and it it's video native? |
| Post-training / RL environments | 6 | 38 | 3 | 2026-09 | 2026-09 | I'd like to understand LLM mid and post training much better. |
| LLM-as-a-judge | 5 | 3 | 4 | 2026-10 | 2026-12 | Which ones are objective vs llm as a judge? |
| Action spotting | 5 | 88 | 3 | 2026-09 | 2026-09 | Can you explain a bit clearer what the spotter is? |
| Context engineering / context window | 4 | 34 | 3 | 2026-06 | 2026-11 | And maybe we should say we add this context to the LLMs context window. |
| Embeddings | 4 | 62 | 2 | 2026-11 | 2026-12 | btw should we say that an embedding model is a small language model? |
| Action space | 4 | 7 | 1 | 2026-09 | 2026-09 | Should we e.g. give the agent the action space we discussed previously as well? |
| Agentic coding | 3 | 0 | 3 | 2026-10 | 2026-11 | …in particular I'm interested about agentic coding. |
| Distillation | 3 | 24 | 2 | 2026-01 | 2026-01 | How can we apply distillation (is it really distillation? feels more like fine tuning) given the traces? |
| Pose estimation | 3 | 1 | 1 | 2026-09 | 2026-09 | What do you think about pose estimation? |
| Agent traces / trajectories | 2 | 22 | 2 | 2026-01 | 2026-11 | …the benefit of reproducing the trajectory that produced the bug… |
| Go-Explore | 2 | 0 | 2 | 2026-11 | 2026-11 | I don't know if we should necessarily apply my go explore ideas to the CDC thing immediately. |
| Re-identification | 2 | 39 | 2 | 2026-09 | 2026-12 | …uses jersey number based identification? How confident are we that this does not work? |
| Prompt optimization | 2 | 12 | 1 | 2026-09 | 2026-09 | …using either post-training or prompt optimization techiques to improve the agent, maybe both. |
| Rubric | 2 | 38 | 1 | 2026-10 | 2026-10 | Figure out which rubrics/categories/dimensions we should hill climb on |

Checked and used fewer than twice: Prompt caching (0); Held-out set (0); Human in the loop (0); Levels of autonomy (1); World models (1); Bitter lesson (0); Verifiable rewards (0); Pairwise preference (A/B) (1); Reward hacking (0).

### Search and retrieval

| Term | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|--:|--:|--:|---|---|---|
| Agentic search | 8 | 17 | 3 | 2026-11 | 2026-11 | And agentic search is when you need more than one iteration. |
| Hybrid search / reranking | 5 | 73 | 3 | 2026-09 | 2026-11 | Not sure what reciprocal rank fusion means. |
| Inverted index | 4 | 49 | 1 | 2026-11 | 2026-11 | i feel like we could make this paragraph and explain inverted index much clearer |
| RAG | 4 | 20 | 1 | 2026-11 | 2026-11 | RAG feels not so popular of a term anymore so I don't even know if we should use it. |
| Semantic search | 3 | 25 | 2 | 2026-11 | 2026-12 | should we call it semantic search? |
| Chunking | 2 | 9 | 2 | 2026-11 | 2026-12 | …what chunks look like (do we have overlapping chunks btw? also why dont we use stemming, should we?) |

Checked and used fewer than twice: BM25 (1).

### Networking

| Term | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|--:|--:|--:|---|---|---|
| ACK / acknowledgement | 34 | 82 | 4 | 2026-11 | 2026-11 | The issue is that there is a gap due to the lost segment, so ACK should still be 900. |
| Handshake | 13 | 56 | 5 | 2026-11 | 2026-11 | The drawing is the start of the TLS handshake, and the bank's reply carries three things. |
| Fast retransmit / duplicate ACKs | 11 | 29 | 2 | 2026-11 | 2026-11 | There won't be a fast retransmit because we don't have three duplicate ACKs. |
| Round-trip time (RTT) | 8 | 59 | 5 | 2026-09 | 2026-11 | So I guess from the browser's perspective, it's first one round trip for the TCP handshake, or is it two? |
| Sequence numbers | 7 | 26 | 2 | 2026-11 | 2026-11 | Why does sin consume a sequence number? |
| Checksum | 6 | 44 | 2 | 2026-06 | 2026-11 | There is a checksum and the one that covers for data sits in the TCP header. |
| Message framing / length prefix | 3 | 13 | 1 | 2026-11 | 2026-11 | Are you saying framing is a general protocol term? |
| Retransmission timeout (RTO) | 2 | 9 | 2 | 2026-11 | 2026-11 | So we will wait until the retransmission timer goes out, and then the sender sends it again |
| Byte stream / message boundaries | 2 | 14 | 1 | 2026-11 | 2026-11 | You're trying to say this is just a stream, a byte stream. |

Checked and used fewer than twice: Head-of-line blocking (1); Congestion control / flow control (0).

### Cryptography

| Term | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|--:|--:|--:|---|---|---|
| Public-key cryptography (key pair) | 42 | 27 | 6 | 2026-05 | 2026-11 | I was thinking maybe add the trusted parties public key, but can't the router just modify whatever it wants? |
| Digital signature | 34 | 37 | 2 | 2026-11 | 2026-11 | …the data is the certificate's contents and the signature is the CA's, which travels inside the certificate. |
| Key share | 26 | 0 | 1 | 2026-11 | 2026-11 | Making the bank's signature on that key share requires the key share and then the bank's private key. |
| Shared secret | 19 | 0 | 1 | 2026-11 | 2026-11 | Or is the tag also made with shared secret, which is made with the private key in some manner? |
| Certificate / certificate authority | 17 | 13 | 2 | 2026-11 | 2026-12 | In check one, the data is the certificate's contents and the signature is the CA's… |
| Ephemeral keys / forward secrecy | 7 | 0 | 1 | 2026-11 | 2026-11 | The browser sends the public generator to the power of its private ephemeral secret. |
| Key exchange (Diffie-Hellman) | 7 | 3 | 1 | 2026-11 | 2026-11 | The router sits in the middle and did the key exchange with the browser itself. |
| Man in the middle | 2 | 0 | 1 | 2026-11 | 2026-11 | That position has a name, man in the middle. |
| Symmetric encryption | 2 | 0 | 1 | 2026-11 | 2026-11 | What crosses is the ciphertext, and using one key for both directions is symmetric encryption. |

Checked and used fewer than twice: Message authentication code (0).

### Game development

| Term | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|--:|--:|--:|---|---|---|
| Refresh rate / vsync / judder | 6 | 15 | 1 | 2026-10 | 2026-10 | It will have 60fps regardless of the display's refresh rate. |
| Fixed timestep (accumulator) | 4 | 23 | 1 | 2026-10 | 2026-10 | I don't think I fully understand the fixed timestep idea, even though I have also read the chapter. |
| Framebuffer | 4 | 50 | 1 | 2026-10 | 2026-10 | Oh wait I think I also need to reset the old green pixels to the framebuffer "background color". |
| Game loop | 4 | 29 | 1 | 2026-10 | 2026-10 | Maybe I should read the game loop chapter now. |
| Platform layer | 4 | 20 | 1 | 2026-10 | 2026-10 | I want to get rid of minifb and write my own platform layer at some point. |
| Tick rate vs frame rate | 3 | 43 | 1 | 2026-10 | 2026-10 | Like why not just set tick rate to 10 if it looks identical as 60 currently? |
| Clipping | 2 | 75 | 1 | 2026-10 | 2026-10 | Choose test cases to test our clipping functionality. |

Checked and used fewer than twice: Interpolation (0); Painter's algorithm (1).

### Football analytics

| Term | Mine | Assistant | Sessions | First | Last | Example (mine) |
|---|--:|--:|--:|---|---|---|
| Tracking data vs event data | 11 | 75 | 4 | 2026-09 | 2026-10 | Start from the beginning: how do you extract tracking data from (broadcast) video data? |
| Scanning (scan coding) | 4 | 28 | 3 | 2026-05 | 2026-10 | For the scan coding, does the scan have to happen before he touches the ball? |

Checked and used fewer than twice: Per-90 / possession-adjusted (0); Expected goals (xG) (1).

## Shell history (atuin)

14,828 commands I typed between December 2024 and December 2026. Agents' commands are not in this history,
so it shows my own hands. It names tools more than terms; each row says which term or cluster the habit
points to.

| Tool or practice | Commands | First | Last | Points to |
|---|--:|---|---|---|
| `git commit` / `status` / `push` | 771 / 476 / 393 | 2024-12 | 2026-12 | Trunk-based development, small batches (change): many small commits pushed often. `rebase`, `bisect` and `worktree` never appear and `stash` three times; agents do the branch work. |
| `claude` (and `--resume`/`--continue`), `codex` | 1,022 (89), 58 | 2025-05 | 2026-12 | Agentic coding, handover between sessions, subagents (LLMs, agents and evaluation). |
| `uv` (`run` 343, `add` 77, `sync` 10) | 480 | 2024-12 | 2026-09 | Declared, pinned dependencies; hermetic, reproducible builds (operations). |
| `nix`, `nh`, `nix flake` | 45, 27, 7 | 2025-06 | 2026-11 | Reproducible environments and declared desired state for a machine (operations). |
| `kubectl` (`logs` 83), `helm`, `terraform` (`plan` 4) | 471, 45, 51 | 2024-12 | 2026-06 | Desired-state reconciliation, infrastructure as code, cattle not pets (operations); mostly before May 2025. |
| `docker` (`compose` 79), `az`, `databricks` | 275, 200, 110 | 2024-12 | 2026-07 | Containers and cloud data platforms: data pipelines, ETL (state). |
| `alembic` (`revision` 44, `upgrade` 12), `psql`, `pg_dump` | 99, 99, 12 | 2024-12 | 2025-10 | Schema evolution and expand-contract migrations (change); my messages say "backwards compatible" three times and never name the migration pattern. |
| `sops`, `age` | 11, 10 | 2026-06 | 2026-11 | Secrets encrypted at rest, one key per machine (security); also absent from my messages. |
| `rg`, `jq`, `ast-grep` | 150, 39, 10 | 2024-12 | 2026-06 | Structural search over code and data; no term of art behind it. |
| `ssh` | 115 | 2024-12 | 2026-11 | SSH tunnels and port forwarding (operations), which I asked about in messages too. |
| `zfs`, `smartctl` | 15, 18 | 2026-05 | 2026-10 | Storage integrity: checksums and scrubs, near crash consistency (errors). |
| `pytest`, `ruff`, `mypy`/`pyright`, `cargo test`/`clippy` | 11, 14, 9, 10 | 2024-12 | 2026-10 | Checks I rarely run by hand any more; agents run them. Verification is the cluster I talk about most and type least. |
| `caffeinate` | 21 | 2025-08 | 2026-11 | Long unattended agent runs overnight. |

Absent: `hyperfine` and other benchmark tools (no measured performance work by hand), `git bisect`,
`git worktree`, `perf` and flame graphs (one `perf` command).
