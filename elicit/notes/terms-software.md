# Terms of art: software (draft, December 2026)

A flat list for elicit's reference files, gathered from your two notes (marked †) and from software
engineering, computer science and systems. Alphabetical on purpose, so no grouping is assumed yet; the
structure follows below the list. Each term had to name a real idea that practitioners use under that
name, and change what gets built.

168 terms.

| Term | From | What it asks |
|---|---|---|
| Abstraction function and representation invariant | Liskov and Guttag | Say what the data means and what must always hold of it; check the invariant in tests and assertions. |
| Accidental vs essential complexity | Brooks, No Silver Bullet | Separate the problem's own difficulty from the difficulty we added; cut only the second. |
| Algebraic data types (sum types, tagged unions) | ML family; Minsky | Model "one of these" as a closed type with a case per variant, not flags and nullable fields. |
| Aliasing XOR mutability | Rust | A value is either shared or mutable, never both at once. |
| Amdahl's law | Gene Amdahl | The serial part caps the speedup; measure it before parallelizing. |
| Append-only log | Kreps, The Log | Record changes as an ordered, immutable sequence; derive state from it. |
| Assertions as documentation (assertion density) | TigerStyle; Holzmann, Power of Ten | Assert preconditions, postconditions and invariants in production code; a failed one is a bug, found early. |
| At-least-once / at-most-once delivery | distributed systems | Name the delivery guarantee; exactly-once is at-least-once plus idempotence. |
| Backpressure | reactive streams; queueing | A slow consumer slows the producer instead of growing a buffer without bound. |
| Bitemporal data (valid time vs transaction time) | Snodgrass | Store when a fact was true and when we learned it, so history can be corrected without lying. |
| Boolean blindness | Harper | A bare boolean forgets what it proved; return the evidence or a named variant. |
| Bounded context / ubiquitous language | Evans, Domain-Driven Design | One model per context, named in the domain's own words; translate at the edges. |
| Branch by abstraction | Paul Hammant | Put an interface in front of the old thing, build the new behind it, switch, delete. |
| Build systems: early cutoff | Mokhov, Mitchell, Peyton Jones, Build Systems à la Carte | Stop rebuilding when a rebuilt input comes out unchanged. |
| Cache invalidation (as manual work)† | Karlton's joke; your notes | The problem to design away: derive with tracked dependencies instead of invalidating by hand. |
| Cache stampede (thundering herd) | caching | Many misses at once hit the source; coalesce requests or serve stale while one refreshes. |
| CALM theorem (monotonicity) | Hellerstein and Alvaro | Monotonic logic needs no coordination; find the non-monotonic parts and coordinate only there. |
| CAP / PACELC | Brewer; Abadi | During a partition choose consistency or availability; otherwise choose latency or consistency. |
| Capability-based security (object capabilities) | Mark S. Miller; Dennis and Van Horn | Authority comes only from references you were handed; no ambient authority. |
| Cattle, not pets / immutable infrastructure | Bill Baker; Randy Bias | Replace machines from a definition; never hand-mend one. |
| Change data capture | databases | Read changes from the database's log instead of writing twice. |
| Change propagation† | Acar, self-adjusting computation | When an input changes, recompute only what depends on it. |
| Characterization tests | Feathers, Working Effectively with Legacy Code | Pin down what legacy code does now before changing it. |
| Checks can't pass dishonestly† | Minsky; Beck; your top 10 | No suppression comments, skipped tests, sleeps or casts; a check that can be dodged guards nothing. |
| Chesterton's fence | G. K. Chesterton | Find out why something is there before removing it. |
| Circuit breaker / bulkhead | Nygard, Release It! | Stop calling what is failing; isolate failures so one part can't sink the rest. |
| Cohesion and coupling | Constantine and Yourdon | Things that change together live together; things that don't, don't know about each other. |
| Command-query separation | Meyer | A function either changes state or answers a question, not both. |
| Composition over inheritance | Gang of Four | Combine small parts rather than extending a hierarchy. |
| Concept design | Daniel Jackson, The Essence of Software | Each concept has one purpose and its own state; features are concepts synchronized. |
| Confused deputy | Norm Hardy | A privileged program tricked into using its authority for someone else; pass authority with the request. |
| Connascence | Meilir Page-Jones; Jim Weirich | Grade coupling by kind and distance; weaken it as distance grows. |
| Consensus (Paxos, Raft) | Lamport; Ongaro and Ousterhout | Agreement among replicas despite failures; use a proven implementation, never a homemade one. |
| Consistent hashing | Karger et al. | Adding or removing a node moves only a small share of keys. |
| Consumer-driven contracts | Pact; Ian Robinson | Clients state what they rely on; the provider's build checks it. |
| Content-addressed storage† | Git; Nix; IPFS | Name data by the hash of its contents: identical things dedupe, changed things get new names. |
| Conway's law (inverse Conway maneuver) | Melvin Conway | Systems mirror the teams that build them; shape teams for the architecture you want. |
| Coordinated omission | Gil Tene | A load test that waits for slow responses under-reports latency; measure from intended send time. |
| Copy-on-write | OS; persistent data | Share until written; then copy only what changes. |
| CQRS† | Greg Young | Separate the model that accepts changes from the models that answer reads. |
| Crash consistency | Pillai et al., All File Systems Are Not Created Equal | Know what survives a crash at every step; fsync and atomic rename where needed. |
| Crash-only software | Candea and Fox | The only way to stop is to crash, so recovery is the startup path and always tested. |
| CRDTs | Shapiro et al. | Replicated data whose merges commute, so replicas converge without coordination. |
| Data-oriented design | Mike Acton | Design around the data and how it is accessed, not around objects. |
| Dead-letter queue / poison message | messaging | A message that always fails is set aside, not retried forever. |
| Deep modules | Ousterhout, A Philosophy of Software Design | A simple interface over a lot of functionality; shallow modules add cost without hiding anything. |
| Defects vs expected errors | Duffy, The Error Model; Effect | Bugs crash or abort; expected failures are values in the type and are handled. |
| Define errors out of existence | Ousterhout | Change the semantics so the error case can't arise (deleting a missing file succeeds). |
| Dependency rule (dependencies point inward)† | Parnas; Martin; your top 10 | Policy doesn't import detail; check it as an import graph with no cycles. |
| Dependency tracking / dependency graph† | build systems; incremental computation | Record exactly what each result read, so updates follow the graph instead of guesses. |
| Derived data vs system of record | Kleppmann, Designing Data-Intensive Applications | Know which data is the truth and which is recomputable from it. |
| Design by contract | Meyer | Preconditions, postconditions and invariants are part of the interface. |
| Desired-state reconciliation (control loop) | Kubernetes; control theory | Declare the target; a loop repeatedly moves actual state toward it, idempotently. |
| Deterministic simulation testing | FoundationDB (Will Wilson); TigerBeetle | Run the whole system in one seeded process with faults injected, so every failure replays. |
| Differential dataflow† | McSherry | Incremental computation over changing collections, including iteration. |
| Differential testing | McKeeman | Run two implementations on the same input and compare. |
| Dual-write problem† | Kleppmann | Writing to two systems without a transaction leaves them disagreeing; write one and derive the other. |
| End-to-end argument | Saltzer, Reed and Clark | Correctness checks belong at the endpoints; lower layers only help performance. |
| Event sourcing† | Fowler; Greg Young | Store the events that happened; current state is a fold over them. |
| Everything has a limit† | TigerStyle; Hebert; your top 10 | Every retry, queue, pool, loop and input states its bound. |
| Exhaustiveness checking† | Minsky; Harper | The compiler proves every case is handled; a wildcard arm hides new cases. |
| Expand-contract migration (parallel change) | Danilo Sato; Fowler | Add the new shape, migrate readers and writers, then remove the old, so each step is reversible. |
| Exponential backoff with jitter | Marc Brooker (AWS) | Spread retries out in time so they don't synchronize into waves. |
| Expression problem | Wadler | Adding cases vs adding operations: pick which the design makes cheap. |
| Fail fast | Jim Shore | Stop at the first sign of a broken assumption, close to its cause. |
| Fallacies of distributed computing | Peter Deutsch | The network is not reliable, latency is not zero, bandwidth is not infinite, and so on. |
| Falsehoods programmers believe | Patrick McKenzie | Names, time, addresses and money are messier than the obvious model; check against the list. |
| Feature flags / dark launch / canary | continuous delivery | Separate deploy from release; expose change gradually and reversibly. |
| Fencing tokens | Kleppmann | A lease holder's writes carry an increasing token, so a stale holder is rejected. |
| Function coloring | Bob Nystrom | Async splits functions into two kinds that don't mix; decide where the line runs. |
| Functional core, imperative shell | Gary Bernhardt | Decisions in pure functions; I/O in a thin outer layer. |
| Fuzzing (coverage-guided) | Miller; AFL | Generate inputs that reach new code until something breaks. |
| Gall's law | John Gall | A complex system that works evolved from a simple one that worked. |
| Garbage collection of derived data† | incremental systems | Outdated results become unreachable and are reclaimed structurally. |
| Generational caching / versioned values† | caching | Bump a version and let old entries become unreachable instead of deleting them. |
| Glitch freedom | reactive programming | Derived values never show a mix of old and new inputs. |
| Goodhart's law / specification gaming | Goodhart; Krakovna | A measure that becomes a target stops measuring; make the verifier hard to satisfy dishonestly. |
| Graceful degradation / load shedding | SRE | Under overload, drop the least important work first and stay up. |
| Half-open intervals | Dijkstra, EWD831 | Ranges as [start, end): lengths subtract, adjacent ranges meet, no off-by-one. |
| Hermetic, reproducible builds† | Bazel; Nix; reproducible-builds.org | Same declared inputs, same bytes out; nothing read from the machine. |
| Hexagonal architecture (ports and adapters) | Alistair Cockburn | The core defines ports; adapters for the world plug in at the edge. |
| Hyrum's law | Hyrum Wright | With enough users, every observable behaviour is depended on; change what you expose carefully. |
| Idempotency (idempotency keys) | Stripe (Brandur Leach) | Doing it twice equals doing it once; retries become safe. |
| Incremental computation / self-adjusting computation† | Umut Acar; Adapton; Salsa | Recompute only what changed, from recorded dependencies. |
| Incremental view maintenance† | databases | Keep a derived view updated from input deltas instead of recomputing. |
| Information hiding | Parnas, On the Criteria… | Each module hides one design decision likely to change. |
| Innovation tokens (choose boring technology) | Dan McKinley | Spend novelty only where it buys the most; everything else is proven. |
| Isolation anomalies (lost update, write skew, read skew) | Berenson et al., A Critique of ANSI SQL Isolation Levels | Name the anomaly your isolation level allows, and close it where it matters. |
| Lamport clocks / happens-before | Lamport | Order events by causality, not wall-clock time. |
| LangSec / shotgun parsing | Bratus, Patterson, Sassaman | Recognize the whole input with a parser before acting on any of it. |
| Leaky abstractions | Spolsky | Every abstraction leaks under stress; know what's underneath. |
| Leases | Gray and Cheriton | Time-bounded ownership, so a dead holder releases on its own. |
| Let it crash / supervision trees | Joe Armstrong, Erlang | Don't code defensively around every error; restart from a known state under a supervisor. |
| Linearizability vs serializability | Herlihy and Wing; Bailis | Real-time single-object order vs transaction order; know which you need and which you have. |
| Liskov substitution principle | Barbara Liskov | A subtype must honour the supertype's contract. |
| Little's law | John Little | Items in system = arrival rate x time in system; size queues and concurrency with it. |
| Local-first software | Kleppmann et al. | The user's device holds the primary copy; sync is a background concern. |
| Locality of behaviour | Carson Gross | Behaviour visible where it acts, rather than scattered for the sake of reuse. |
| Make illegal states unrepresentable† | Yaron Minsky | Shape the types so invalid combinations can't be built. |
| Make the change easy, then make the easy change | Kent Beck | Refactor first so the feature becomes a small edit. |
| Materialized views† | databases | Store a derived result and keep it maintained automatically. |
| Mechanical sympathy | Martin Thompson | Work with the hardware: caches, branch prediction, memory layout. |
| Memoization† | Michie | Cache a pure function's results keyed by its inputs. |
| Merkle DAG / Merkle tree† | Ralph Merkle | Hash of hashes: compare or sync large structures by comparing roots. |
| Metamorphic testing | T. Y. Chen | When the right output is unknown, test relations between outputs of related inputs. |
| Metastable failures | Bronson et al. | A system that stays down after the trigger is gone, held there by retries or cold caches; design the recovery path. |
| Model-based (stateful) property testing | Hughes, QuickCheck | Run random operation sequences against the system and a simple model; compare. |
| Mutation testing | DeMillo, Lipton, Sayward | Break the code deliberately; a test suite that still passes has a hole. |
| N+1 queries | ORMs | One query per row in a loop; fetch in sets. |
| Napkin math (numbers every programmer should know) | Jeff Dean; Simon Eskildsen | Estimate the floor from hardware numbers before building or optimizing. |
| Never drop an error† | Yuan et al., Simple Testing Can Prevent Most Critical Failures; Duffy | No empty handlers, ignored results or floating promises; most catastrophic failures start in error handling. |
| No hidden inputs (seams)† | Feathers; Jenkins; Hashimoto | Clock, randomness, env, network and storage enter only through declared seams. |
| No markup built from strings† | Minsky | HTML, SQL, shell and JS come from typed builders, not template strings. |
| Normalization (normal forms) | Codd | Each fact stored once; denormalize only as a named, maintained derivation. |
| Null as the billion-dollar mistake (option types) | Tony Hoare | Absence is a case in the type, not a value hiding in every reference. |
| Object-relational impedance mismatch | databases | Objects and relations model differently; choose where the model lives. |
| Observability: wide structured events | Charity Majors | One rich event per unit of work with high-cardinality fields, queried after the fact. |
| One-way vs two-way doors | Jeff Bezos | Go slow only on decisions that are hard to reverse. |
| Opaque types / smart constructors (newtypes) | ML, Haskell | The only way to get a value is through the function that checks it. |
| Optimistic concurrency control (ETags, compare-and-swap) | Kung and Robinson | Read a version, write only if it is unchanged, retry on conflict. |
| Out of the Tar Pit (state as the source of complexity) | Moseley and Marks | Minimize mutable state and control flow; keep essential state, derive the rest. |
| Outbox pattern (transactional outbox) | Chris Richardson | Write the change and the message in one transaction; publish from the table. |
| Parse, don't validate† | Alexis King | Turn unstructured input into a type that proves it is valid, once, at the boundary. |
| Partitioning and hot keys | Kleppmann | Spread load by key; watch for skew that puts everything on one partition. |
| Persistent data structures (structural sharing)† | Driscoll et al.; Okasaki; Bagwell | Updates make new versions that share structure with old ones. |
| Phantom types / typestate | Strom and Yemini | Encode which state an object is in so invalid operations don't type-check. |
| Pit of success | Rico Mariani | Make the easy way the right way. |
| Postel's law, and its critique | Jon Postel; Martin Thomson, RFC 9413 | Liberal acceptance hardens bugs into the protocol; be strict, or tolerant only by design. |
| Premortem | Gary Klein | Assume it failed; write why; fix those causes now. |
| Primitive obsession / stringly typed† | Fowler, Refactoring; Jenkins | Domain values as raw strings and ints lose their meaning; give them types. |
| Principle of least authority (POLA) | Saltzer and Schroeder; Miller | Give each part only the authority it needs. |
| Property-based testing (shrinking) | Claessen and Hughes, QuickCheck | State properties over all inputs; the tool finds and minimizes a counterexample. |
| Pure functions / referential transparency† | functional programming | Same inputs, same output, no effects; safe to cache, reorder and test. |
| Ratchet† | your notes | A count of violations that may only go down. |
| Rate limiting (token bucket) | networking | Bound how fast a caller may proceed, with a burst allowance. |
| Reactive dataflow / signals / FRP† | Elliott and Hudak; signals libraries | Values defined by how they derive from others; the runtime keeps them current. |
| Read-your-writes / monotonic reads (session guarantees) | Terry et al. | The weaker consistency guarantees users actually notice. |
| Rule of least power | Tim Berners-Lee | Use the least powerful language that suffices: data before code. |
| Rule of three | Don Roberts; Fowler | Abstract on the third repetition, not the first. |
| Safety and liveness properties | Lamport; Alpern and Schneider | Something bad never happens; something good eventually happens. State both. |
| Saga | Garcia-Molina and Salem | A long transaction as steps with compensating actions. |
| Schema evolution (forward and backward compatibility) | Avro; Protobuf | Old readers read new data and new readers read old data. |
| Semantic versioning | Tom Preston-Werner | The version number states what kind of change it is. |
| Semipredicate problem (in-band signalling) | computing folklore | A return value that is also the error signal (-1, "", null); separate them. |
| Separation of mechanism and policy | Wulf et al., Hydra | The mechanism doesn't decide; policy is supplied. |
| Simple vs easy (complecting) | Rich Hickey, Simple Made Easy | Simple means not intertwined; don't trade it for familiar. |
| Single source of truth† | data modelling | Each fact has one owner; everything else is derived. |
| Single writer principle | Martin Thompson | One writer per piece of state removes contention and locking. |
| SLOs and error budgets | Google SRE | Reliability target from the user's view; spend the remaining budget on change. |
| Statecharts / explicit state machines | David Harel | Model behaviour as states and transitions, so impossible transitions can't happen. |
| Strangler fig | Fowler | Replace a system piece by piece behind its interface. |
| Structured concurrency | Nathaniel J. Smith; Martin Sústrik | Tasks live inside a scope that waits for them, so nothing leaks and cancellation propagates. |
| Tail latency (tail at scale, hedged requests) | Dean and Barroso | At fan-out, the slowest replica dominates; measure p99 and hedge. |
| Test doubles: fakes vs mocks; verified fakes | Meszaros; your correctness plugin | Prefer a working fake checked against the real thing over mocks of call sequences. |
| Threat modelling (trust boundaries, STRIDE) | Kohnfelder and Garg; Shostack | Draw where trust changes and list what can go wrong at each crossing. |
| Timeouts on all I/O | Nygard | Every call to something outside can hang; bound it. |
| TLA+ / lightweight formal methods (Alloy) | Lamport; Daniel Jackson | Model the design and check it exhaustively on small cases before code. |
| TOCTOU (time-of-check to time-of-use) | security | The world changes between checking and acting; make check and act atomic. |
| Total vs partial functions | functional programming | A function defined for every input it accepts; narrow the input type instead of throwing. |
| Tracer bullet / walking skeleton | Hunt and Thomas; Cockburn | A thin slice through every layer, end to end, first. |
| Trunk-based development (small batches) | continuous integration | Integrate small changes to one branch often; long branches defer the pain. |
| Universal scalability law | Neil Gunther | Contention and coherence cost make throughput fall past a point; fit it to measurements. |
| Values over places† | Rich Hickey, The Value of Values | Immutable values, not memory locations that change underneath you. |
| Wall clock vs monotonic clock | operating systems | Wall clocks jump; measure durations with the monotonic clock and store instants in UTC. |
| Worse is better | Richard Gabriel | Simplicity of implementation can win over completeness; know which you are choosing. |
| Write-ahead log | databases | Log the intent durably before applying it, so recovery replays. |
| Wrong abstraction | Sandi Metz | Duplication is cheaper than the wrong abstraction; inline and start again. |
| YAGNI | Extreme Programming | Don't build for needs you don't have yet. |

## How to structure them

### What the list shows

- **Terms come in families, and each family has one discipline behind it.** Your second note ends on
  it: "make dependencies explicit and results immutable (or versioned), so that updates and
  reclamation become structural rather than manual." A dozen terms (memoization, Merkle DAG, IVM,
  early cutoff, glitch freedom) are that one sentence seen from different sides. The sentence is what
  carries over to a new task; the terms are how you check it was applied.
- **Many terms are a failure and its remedy.** Dual write → outbox or CDC; cache invalidation by hand
  → derivation with tracked dependencies; metastable failure → backoff with jitter and load shedding;
  shotgun parsing → parse, don't validate. Elicit already asks for "the name of the failure and of its
  remedy", so the files should keep the pairs together.
- **Your lint notes add a third layer: the mechanical check.** Principle → rule → which layer carries
  it (type, lint, graph, file check). That is the most useful part of a term for elicit's "how to
  check".

### Split by the part of the work, not by field

Field files (distributed systems, PL, databases) would match how the terms were learned but not how
elicit uses them. Elicit's second pass asks about the parts of the work: its state, its errors, its
waits, its boundaries. So each file is one discipline, opened when the task has that part. Draft split
for software, about 15 to 25 terms each:

| File | Discipline in one sentence |
|---|---|
| `core` | Your house principles (the top 10): always read for any code task. |
| `state` | Each fact has one owner; everything else is derived, and values don't change underneath you. |
| `types` | Shape the data so invalid states can't be built, and prove validity once, at the boundary. |
| `errors` | Every failure is either a value someone handles or a crash someone restarts from; never dropped. |
| `derivation` | Make dependencies explicit and results immutable, so updates and reclamation are structural. |
| `distribution` | The network drops, delays and repeats; make operations idempotent and name the consistency you need. |
| `concurrency` | One owner per piece of mutable state, scoped tasks, and orderings stated, not assumed. |
| `limits` | Everything has a bound, and you know the floor from napkin math before you optimize. |
| `structure` | Modules hide decisions likely to change, and dependencies point inward. |
| `change` | Everything observable is a contract; change it in reversible steps. |
| `verification` | Checks find what examples can't and can't be passed dishonestly. |
| `security` | Authority is explicit and minimal; input is parsed before it is trusted. |
| `operations` | Declared desired state, reproducible builds, and events rich enough to ask new questions. |
| `method` | Start small and working, find out why before removing, and go slow only on one-way doors. |

Video and the other domains you use often get their own folder with the same shape
(`terms/video/…`); a cross-domain idea such as single source of truth lives in one file and is
linked from the others.

### Format of an entry

One line, so the model can scan a file in seconds:

```
- **Dual write** → **outbox** / **CDC** (Kleppmann; Richardson). Two systems written without a shared
  transaction drift apart; write once, derive the other. Check: no request handler writes two stores.
```

Term (and remedy, if it is a failure), source, what it asks, the check. Each file opens with its
discipline sentence and ends with the failures it prevents.

### How elicit reads them

1. Elicit writes its own fields and terms first, without having seen any file.
2. It reads `terms/index.md`: one line per file, the discipline and when to open it.
3. It opens `core` for any code task, and the files for the parts this task has.
4. It merges: adds terms it missed that are load-bearing here, and marks each term in the output as
   found on its own or added from the references.

The marking is the feedback loop: terms added from the references show what the model misses on its
own; terms it never needs are candidates to cut.

### Open questions

- **"Always come up" applies to `core` only.** The rest of the library is looked up as needed, still
  subject to the load-bearing rule. Is that the split you meant?
- **Sharing with the design skills.** The data-modelling and API-design skills would want `state`,
  `types`, `change` and `distribution` as their checklists. Plugins install separately, so either
  the skills live in one plugin or a sync script copies the files (as `script/sync-engines` does for
  the click-through engine).
- **Pruning.** This draft has about 170 terms. The `core` file and the index matter more than
  completeness; cutting to the strongest 10 to 15 per file is the next pass.
