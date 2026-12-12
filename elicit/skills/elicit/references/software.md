# Software terms of art

Read this whole file after you have written your own fields and terms, never before, so your list is not
anchored on this one. Then add the terms you missed that are load-bearing for this task, and leave the
rest. Each entry names a term, where it comes from, and the idea it stands for in a sentence or two. The
name is what matters: it calls up knowledge you already have.

## House principles

Consider these for any code task. Each is enforced by a type rule where the type system can carry it,
and by a lint rule where it can't.

- **Never drop an error:** no empty handlers, discarded results or floating promises.
- **Make illegal states unrepresentable, and handle every case:** a default arm over a closed union
  doesn't count as handling it.
- **No hidden inputs:** clock, randomness, environment, network and storage enter only through seams.
- **Parse, don't validate:** decode at the boundary into types, with no casts, `any` or `!` past it.
- **Everything has a limit:** every retry, queue, pool, loop and input states its bound.
- **No code or markup built from strings:** HTML, SQL, shell and JS come from typed builders.
- **Values over places:** no module-level mutable state and no mutated parameters.
- **Dependencies point inward:** import boundaries hold and the import graph has no cycles.
- **Checks can't pass dishonestly:** no suppression comments, skipped tests, sleeps or retries in tests.
- **No secrets in plaintext:** secrets are committed encrypted or not at all.

## Verification

Use checks that find what hand-written examples miss, and that can't be passed unless the code is right.

- **Property-based testing** (Claessen and Hughes, QuickCheck, 2000). State a rule that holds for all
  inputs and let a generator hunt for a counterexample, shrunk to the smallest failing case. The
  contrast is example-based testing, which checks only the inputs someone chose.
- **Model-based (stateful) property testing** (Hughes, Quviq QuickCheck). Run random sequences of
  operations against the system and a much simpler model, comparing after each step, to find bugs that
  need a particular order of operations.
- **Fuzzing, coverage-guided** (Miller, 1990; Zalewski, AFL, 2013). Feed mostly malformed input and keep
  the inputs that reach new code. Every parser of outside input deserves a fuzz target.
- **Swarm testing** (Groce et al., 2012). Switch off a random subset of operation types in each run, so
  long runs of one kind occur and the bugs that need them surface.
- **Symbolic and concolic execution** (King, 1976; DART, 2005; KLEE, 2008). Treat inputs as symbols and
  ask a solver for inputs that reach each untaken branch. Pays on small, branchy code.
- **Test oracle problem** (Weyuker, 1982). Knowing the right output is often harder than generating
  inputs, so every automated test should say where its answer comes from.
- **Invariants** (Floyd, 1967; Hoare, 1969). What must hold in every reachable state, enforced by
  assertions, properties and models. A property relates input to output; an invariant constrains state.
- **Assertions in production code** (Holzmann, The Power of Ten, 2006; TigerStyle). Assert
  preconditions, postconditions and invariants and leave them on; they are the oracle that randomised
  tests need.
- **Metamorphic testing** (Chen, Cheung and Yiu, 1998). When the right output is unknown, test how
  outputs must relate when the input changes in a known way.
- **Differential testing** (McKeeman, 1998; Csmith). Run two implementations on the same inputs and
  treat any disagreement as a bug. A slow, obvious version, cheap for an agent to write, checks the fast
  one.
- **Golden, snapshot or approval tests** (Llewellyn Falco). Store a reviewed output and fail when it
  changes. They detect change, not wrongness, so updating one needs a person's approval.
- **Characterization tests** (Feathers, 2004). Pin down what legacy code does now, before changing it or
  letting an agent refactor it.
- **Determinism.** The same inputs and seed give the same run, because clock, randomness, scheduling and
  I/O are injected. Every failure then comes with a way to replay it.
- **Deterministic simulation testing** (FoundationDB, 2014; TigerBeetle; Antithesis). Run the whole
  system with simulated time, network and disk in one process, inject faults chosen by a seed, and check
  invariants throughout. Any failure replays from its seed.
- **Workload.** The traffic a simulation or load test drives the system with: the mix of operations,
  their rate and their concurrency. A test only finds bugs in states its workload reaches.
- **Fault model, after the happy path.** List the faults you design for and the ones you assume away,
  then inject each, once the happy path works.
- **Record and replay** (rr, 2017). Record a run's nondeterministic inputs, so a failure replays exactly
  and can be debugged backwards.
- **Chaos engineering** (Netflix, 2011). Inject real failures into a running system to test a stated
  hypothesis about how it degrades. It complements simulation.
- **Linearizability checking** (Kingsbury's Jepsen; Elle, 2020). Record a concurrent history under
  faults and check it against the consistency model the system claims.
- **Conservation invariant, the bank test** (Kingsbury's Jepsen). A total no operation may change, such
  as money or stock, checked after every step under concurrency; lost updates show up as a wrong sum.
- **Compile-fail tests** (Rust `compile_fail` doctests; trybuild). Keep each misuse the types forbid as a
  test that must go on failing to compile, so a loosened type is noticed.
- **Typeclass laws, law testing** (cats-laws, discipline). Test every instance you write against its
  laws as properties; an unlawful instance breaks every generic function that relies on it.
- **Sanitizers: ASan, TSan, UBSan** (Google). Instrument test and fuzz builds so memory errors, data
  races and undefined behaviour crash at their cause instead of corrupting data quietly.
- **Smoke test.** A fast end-to-end check that the system starts and its main path works, run before
  the slower suites.
- **TLA+ and lightweight formal methods** (Lamport; Jackson's Alloy; Newcombe et al. at AWS, 2015).
  Specify the design as a state machine and model-check every interleaving at small sizes, before code.
- **State-space exploration** (Clarke, Emerson and Sifakis). Testing is a search of reachable states.
  Know which dimensions your tests vary (nodes, message orders, faults), because the space explodes.
- **Safety and liveness** (Lamport, 1977; Alpern and Schneider, 1985). State what must never happen and
  what must eventually happen. A system that does nothing satisfies every safety property.
- **Checks can't pass dishonestly.** Ban suppressions, skipped tests, sleeps, casts and retries with
  tooling, since an agent under pressure reaches for exactly these.
- **Goodhart's law, specification gaming** (Goodhart, 1975; Strathern, 1997; Krakovna et al., 2020). A
  measure that becomes a target stops measuring. Keep the verifier independent, and hold some checks back
  from whoever is measured.
- **Lint rules as guardrails.** Turn each principle into a mechanical rule, at the type layer where
  possible and the lint layer otherwise, precise enough to need no suppressions.
- **Ratchet.** Fail the build when the count of violations rises, so a new rule applies to new code now
  and to old code gradually.
- **Mutation testing** (Lipton, 1971; DeMillo, Lipton and Sayward, 1978). Make small changes to the code;
  a change no test catches marks a gap. A good audit of tests an agent wrote.
- **Coverage, and its limits; MC/DC** (Inozemtseva and Holmes, 2014; DO-178C). Coverage shows what
  never ran, not what was checked. Read it as a list of gaps, not a target.
- **Flaky tests** (Luo et al., 2014). A test that passes and fails on the same code is a bug, usually from
  async waits, concurrency or test order. Make retries visible.
- **Test doubles: fakes over mocks, verified fakes** (Meszaros, 2007; Fowler, Mocks Aren't Stubs). Prefer
  a small working fake, checked against the real dependency by shared contract tests, over mocks that
  script calls.

## Types and boundaries

Shape the data so invalid states can't be built, and check input once, where it enters.

- **Algebraic data types: sum types, tagged unions** (Hope, 1980; ML). Model "one of these" as variants
  that each carry only their own data, not a kind field plus optional fields.
- **Make illegal states unrepresentable** (Minsky, 2010). Choose types so every value the program can
  build is valid. If an invalid value compiles, the type is too loose.
- **Exhaustiveness checking.** The compiler proves every variant is handled. A default arm over a closed
  union hides new cases, so it doesn't count.
- **Statecharts, explicit state machines** (Harel, 1987). States and allowed transitions in one
  definition, instead of booleans whose combinations nobody designed.
- **Typestate, phantom types** (Strom and Yemini, 1986). Put an object's state in its type, so an
  operation in the wrong state doesn't compile.
- **Boolean blindness** (Harper, 2011). A bare boolean forgets what it proved; return the evidence or a
  named variant.
- **Option types instead of null** (Hoare's "billion-dollar mistake"). Absence is a case in the type, so
  every caller has to handle it.
- **Semipredicate problem.** An ordinary value doubling as an error signal, such as -1, "" or null.
  Return a separate case.
- **Half-open intervals** (Dijkstra, EWD831, 1982). Ranges as [start, end): lengths subtract, neighbours
  meet without overlap, and empty is start equal to end.
- **Parse, don't validate** (Alexis King, 2019). Turn input into a type that proves it valid, once, at
  the boundary. The failure it prevents is shotgun parsing, checks scattered through the code.
- **Opaque types, smart constructors, newtypes, branded types.** The constructor is private to one
  module, so only the checking function can produce a value.
- **Primitive obsession, stringly typed code** (Fowler and Beck, Refactoring, 1999). Give domain values
  their own types; a `string -> string` signature documents nothing.
- **Nominal vs structural typing.** Structural languages such as TypeScript treat same-shaped types as
  one type; brand the ones that must not mix.
- **Units of measure** (Kennedy; F#; the Mars Climate Orbiter, 1999). Carry units in types or names, so
  incompatible quantities can't combine.
- **Total vs partial functions** (Turner, 2004). Answer for every input the type admits; narrow the
  input or widen the output instead of throwing.
- **Design by contract** (Meyer, 1988). Preconditions, postconditions and invariants are part of the
  interface, and they are checked.
- **Abstraction function, representation invariant** (Hoare, 1972; Liskov and Guttag, 1986). Say what a
  concrete value means and which concrete values are legal; check the invariant after every operation.
- **Liskov substitution principle** (Liskov, 1987). A subtype accepts at least what its supertype
  accepts and promises at least what it promises.
- **Variance: covariance and contravariance.** Read-only containers can be covariant, mutable ones must
  be invariant, and function parameters vary contravariantly.
- **Correct by construction** (Dijkstra). Make a property hold because of how the program is built,
  instead of testing for it afterwards.
- **Curry–Howard correspondence, propositions as types** (Curry; Howard; Wadler, 2015). A type is a
  claim and a program its proof, so richer types carry richer guarantees.
- **Type-driven development** (Brady, 2017). Write and review the types first, then fill the bodies; a
  good division of labour when an agent writes the bodies.
- **Dependent and refinement types** (Liquid Haskell; Idris, Agda, Lean). State properties such as a
  length or a range in the type, checked by the compiler or a solver.
- **Linear and affine types** (Girard, 1987; Wadler, 1990; Rust's ownership). Track how often a value is
  used, so resources are released once and mutation is never aliased.
- **Effect systems** (Lucassen and Gifford, 1988; Koka; ZIO; Effect). A function's side effects appear
  in its type, so hidden inputs become compile errors.
- **Rule of least power** (Berners-Lee, 2006; Functor < Applicative < Monad). Ask for the weakest
  interface that does the job: Applicative steps can run in parallel and accumulate errors, Monad's
  can't.
- **Tagless final vs a concrete effect type** (Carette, Kiselyov and Shan, 2009; ZIO). Abstracting over
  `F[_]` pays in libraries and rarely in applications; prefer one effect with a typed error channel to
  stacked monad transformers such as `EitherT`.
- **Traverse, sequence.** Turn a list of results into a result of a list instead of looping by hand;
  with an applicative, the whole batch reports every failure.
- **Soundness and escape hatches.** Casts, `any`, non-null assertions and suppressions void every
  guarantee above. Ban or confine them, since agents use them to make errors go away.

## Derived data and incremental computation

Make dependencies explicit and results immutable or versioned, so updates and clean-up follow the
structure instead of hand-written rules.

- **Derived data vs system of record** (Kleppmann, Designing Data-Intensive Applications, 2017). Know
  which data is the truth and which can be recomputed from it and thrown away.
- **Incremental computation, self-adjusting computation** (Acar; Adapton; Salsa). Record what each result
  read, and recompute only what depends on a change.
- **Dependency tracking, dependency graphs.** Precise records of what each result read, so updates
  follow the graph instead of guesses.
- **Change propagation.** When an input changes, push the change through the graph to exactly the
  results it affects.
- **Memoization** (Michie, 1968). Cache a pure function's result, keyed by its inputs.
- **Early cutoff** (Mokhov, Mitchell and Peyton Jones, Build Systems à la Carte, 2018). Stop propagating
  when a recomputed result comes out unchanged.
- **Content-addressed storage** (Git; Nix). Name data by the hash of its content, so identical things
  dedupe and changed things get new names. Key caches on content, never on modification time.
- **Merkle trees, Merkle DAGs** (Merkle, 1979). Hashes of hashes, so two large structures can be compared
  or synced by comparing their roots.
- **Generational caching, versioned values.** Bump a version so stale entries become unreachable,
  instead of deleting them.
- **Garbage collection of derived data.** Outdated results become unreachable and are reclaimed by the
  structure, not by hand.
- **Cache invalidation as manual work.** The problem to design away: invalidation by hand fails
  silently, while derivation with tracked dependencies can't forget.
- **Materialized views.** A derived result stored by the database and kept current.
- **Incremental view maintenance.** Update a derived view from input deltas instead of recomputing it.
- **Differential dataflow** (McSherry, 2013). Incremental computation over changing collections,
  including iterative ones.
- **Reactive dataflow, signals, FRP** (Elliott and Hudak, 1997). Values defined by how they derive from
  others, kept current by the runtime.
- **Glitch freedom.** A derived value never shows a mix of old and new inputs.
- **Dual-write problem** (Kleppmann). Writing to two systems without a shared transaction leaves them
  disagreeing after a partial failure.
- **Change data capture.** Derive other systems' copies from the database's log instead of writing to
  them separately.
- **Transactional outbox** (Richardson). Write the change and its message in one transaction, then
  publish from the table.
- **CQRS** (Greg Young). Separate the model that accepts writes from the models that serve reads, which
  are derived from it.
- **Data pipelines, ETL.** A chain of derivations from raw data; each stage should be idempotent and safe
  to rerun.

## State, values and data

Each fact has one owner, values don't change underneath you, and history is kept rather than overwritten.

- **Single source of truth.** Each fact has one owner, and everything else is derived from it.
- **Values over places** (Hickey, The Value of Values, 2012). Immutable values, not memory locations
  that change underneath you.
- **Out of the Tar Pit** (Moseley and Marks, 2006). Mutable state and control flow are the main sources
  of complexity; keep the essential state and derive the rest.
- **Pure functions, referential transparency.** Same inputs, same output, no effects, so a result can
  be cached, reordered and tested alone.
- **Event sourcing** (Greg Young; Fowler). Store the events that happened; current state is a fold over
  them.
- **Append-only log** (Kreps, The Log, 2013). Record changes as an ordered, immutable sequence and derive
  state from it.
- **Double-entry ledger** (Pacioli, 1494). Record each movement as an entry whose two legs cancel, and
  derive balances from the entries, so money cannot appear from nothing.
- **Bitemporal data** (Snodgrass). Store when a fact was true and when it was recorded, so history can
  be corrected without being rewritten.
- **Normalization** (Codd, 1970). Store each fact once; denormalize only as a maintained derivation.
- **Persistent data structures, structural sharing** (Driscoll et al., 1989; Okasaki, 1998). An update
  makes a new version that shares its unchanged parts with the old one.
- **Copy-on-write.** Share until written, then copy only what changes.
- **Object-relational impedance mismatch.** Objects and relations model data differently; decide which
  model is primary.
- **Wall clock vs monotonic clock.** Wall clocks jump. Measure durations with a monotonic clock and
  store instants in UTC.
- **Falsehoods programmers believe** (McKenzie, 2010). Names, time, addresses and money break the
  obvious model; check designs against the lists.
- **Money in integer minor units.** Hold amounts as whole cents in an integer, never a float, so
  arithmetic is exact and rounding is a parsing rule.

## Errors, crashes and recovery

Every failure is either a value someone handles or a crash the system restarts from. None is dropped.

- **Never drop an error** (Yuan et al., 2014; Duffy). Almost all the catastrophic failures Yuan's team
  studied came from mishandled errors that the code had signalled.
- **Defects vs expected errors** (Duffy, The Error Model, 2016). Bugs abort; expected failures are
  values in the type that callers handle.
- **Input, business, infrastructure, bug.** Four kinds of failure with four homes: input errors come
  back as a list, business errors one at a time, infrastructure errors in their own type to be retried,
  and bugs abort with no variant.
- **Accumulate vs short-circuit: applicative vs monadic validation** (McBride and Paterson, 2008; cats
  `Validated`). Independent checks report together; a check that needs an earlier result stops the run.
- **Fail fast** (Shore, 2004). Stop at the first broken assumption, close to its cause.
- **Define errors out of existence** (Ousterhout, 2018). Change the semantics so the error can't happen,
  as when deleting a missing file counts as success.
- **Crash-only software** (Candea and Fox, 2003). The only way to stop is to crash, so recovery is the
  start-up path and always exercised.
- **Let it crash, supervision trees** (Armstrong, Erlang). Restart a failed process from a known state
  under a supervisor, instead of coding around every error.
- **Write-ahead log.** Make the intent durable before applying it, so recovery can replay it.
- **Crash consistency** (Pillai et al., 2014). Know what survives a crash at every step; use fsync and
  atomic rename where it matters.
- **Dead-letter queue, poison message.** Set aside a message that always fails, instead of retrying it
  forever.

## Distributed systems

The network loses, delays, reorders and repeats messages. Make operations safe to repeat and name the
consistency you need.

- **Fallacies of distributed computing** (Deutsch). The network is unreliable, latency isn't zero,
  bandwidth isn't infinite, and the rest of the list.
- **At-least-once and at-most-once delivery.** Name the guarantee; "exactly once" is at-least-once
  delivery plus idempotent handling.
- **Idempotency, idempotency keys** (Stripe). Doing it twice equals doing it once, which makes retries
  safe.
  Decide whether a rejection is stored under its key too, or a retry can later succeed.
- **End-to-end argument** (Saltzer, Reed and Clark, 1984). Correctness checks belong at the endpoints;
  lower layers can only help with performance.
- **Linearizability vs serializability** (Herlihy and Wing, 1990; Papadimitriou, 1979). Real-time order
  on single objects, versus an equivalent serial order of transactions.
- **Read-your-writes, monotonic reads** (Terry et al., 1994). Session guarantees, the weaker kinds of
  consistency that users actually notice.
- **CAP and PACELC** (Brewer, 2000; Abadi, 2012). During a partition choose consistency or availability;
  otherwise choose latency or consistency.
- **CALM theorem** (Hellerstein and Alvaro). Monotonic computations need no coordination, so coordinate
  only where the logic isn't monotonic.
- **CRDTs** (Shapiro et al., 2011). Replicated data types whose merges commute, so replicas converge
  without coordination.
- **Local-first software** (Kleppmann et al., 2019). The user's device holds the primary copy, and sync
  is a background concern.
- **Consensus: Paxos, Raft** (Lamport, 1998; Ongaro and Ousterhout, 2014). Agreement among replicas
  despite failures. Use a proven implementation.
- **Leases** (Gray and Cheriton, 1989). Ownership that expires, so a dead holder releases it without
  help.
- **Fencing tokens** (Kleppmann). A lease holder's writes carry an increasing token, so a stale holder's
  writes are rejected.
- **Lamport clocks, happens-before** (Lamport, 1978). Order events by causality, not by wall-clock time.
- **Saga** (Garcia-Molina and Salem, 1987). A long transaction as a chain of steps with compensating
  actions.
- **Consistent hashing** (Karger et al., 1997). Adding or removing a node moves only a small share of the
  keys.
- **Partitioning, hot keys.** Spread load by key, and watch for skew that puts everything on one
  partition.

## Concurrency and transactions

Give each piece of mutable state one owner, keep tasks inside scopes that wait for them, and say which
isolation you rely on.

- **Isolation anomalies: lost update, write skew, read skew** (Berenson et al., 1995). Name the anomaly
  your isolation level allows and close it where it matters.
- **Optimistic concurrency control, compare-and-swap, ETags** (Kung and Robinson, 1981). Read a version,
  write only if it is unchanged, and retry on conflict.
- **Atomic check-and-write, conditional update.** A rule about shared state holds only if its check and
  its write are one step in the store (`UPDATE … WHERE balance >= $1`). A type or a `CHECK` constraint
  sees one value, never the race between two transactions.
- **Pessimistic locking, lock ordering** (`SELECT … FOR UPDATE`). Lock the rows you will change, from read
  to commit, always in the same order, so opposite operations cannot deadlock.
- **Single writer principle** (Thompson). One writer per piece of state removes contention and locks.
- **Structured concurrency** (Smith, 2018). Tasks live in a scope that waits for them, so none leaks and
  cancellation propagates.
- **Function coloring** (Nystrom, 2015). Async splits functions into two kinds that don't mix; decide
  where the line runs.
- **Aliasing XOR mutability** (Rust). A value is either shared or mutable, never both at once.
- **Event loop, event queue.** One thread takes events from a queue and runs each handler to
  completion, so a slow handler blocks everything behind it.

## Limits, overload and performance

Everything has a stated bound, and you estimate the best possible result before you optimize.

- **Everything has a limit** (TigerStyle). Every retry, queue, pool, loop and input states its bound.
- **Timeouts on all I/O** (Nygard, Release It!, 2007). Any call to something outside can hang; bound it.
- **Backpressure.** A slow consumer slows the producer, instead of a buffer growing without bound.
- **Exponential backoff with jitter** (Brooker, AWS). Spread retries out in time, so they don't
  synchronise into waves.
- **Circuit breaker, bulkhead** (Nygard). Stop calling what is failing, and isolate parts so one failure
  can't sink the rest.
- **Graceful degradation, load shedding.** Under overload, drop the least important work first and stay
  up.
- **Rate limiting, token bucket.** Bound how fast a caller may proceed, with an allowance for bursts.
- **Metastable failures** (Bronson et al., 2021). A system stays down after its trigger is gone, held
  there by retries or cold caches; design the way back.
- **Cache stampede, thundering herd.** Many misses at once hit the source; coalesce the requests or serve
  stale data while one refreshes.
- **Latency vs throughput.** Time per request versus requests per second; improving one often costs the
  other.
- **Little's law** (Little, 1961). Items in the system equal arrival rate times time in the system; use
  it to size queues and concurrency.
- **Tail latency, hedged requests** (Dean and Barroso, The Tail at Scale, 2013). With fan-out, the
  slowest response dominates; measure p99 and hedge.
- **Coordinated omission** (Tene). A load test that waits for slow responses under-reports latency;
  measure from the intended send time.
- **Napkin math, numbers every programmer should know** (Dean; Eskildsen). Estimate the floor from
  hardware numbers before building or optimising.
- **Bottleneck** (Goldratt, theory of constraints). Find the one constraint; speeding up anything else
  changes nothing.
- **Amdahl's law, universal scalability law** (Amdahl, 1967; Gunther). The serial part caps speedup, and
  contention and coherence costs make throughput fall past a point.
- **Mechanical sympathy** (Thompson). Work with the hardware: caches, prefetching, branch prediction.
- **Memory hierarchy, data movement.** Moving data costs more than computing on it; keep work close to
  its data.
- **Data-oriented design, struct of arrays** (Acton, 2014). Lay data out by how it is accessed, not by
  object.
- **Out-of-core processing.** Process data larger than memory by streaming it from disk in chunks.
- **N+1 queries.** One query per row inside a loop; fetch in sets.

## Modules and dependencies

Each module hides a decision likely to change, and dependencies point from the details toward the core.

- **Information hiding** (Parnas, 1972). Each module hides one design decision that is likely to change.
- **Deep modules** (Ousterhout, A Philosophy of Software Design, 2018). A simple interface over a lot of
  functionality; a shallow module adds cost without hiding anything.
- **Cohesion and coupling** (Constantine). Things that change together live together, and things that
  don't stay unaware of each other.
- **Connascence** (Page-Jones). Grade coupling by kind and distance, and weaken it as distance grows.
- **Dependency rule: dependencies point inward.** Policy never imports detail; check it as an import
  graph with no cycles.
- **Hexagonal architecture, ports and adapters** (Cockburn, 2005). The core defines ports, and adapters
  to the outside world plug in at the edge.
- **Functional core, imperative shell** (Bernhardt, 2012). Decisions in pure functions, I/O in a thin
  outer layer.
- **No hidden inputs, seams** (Feathers). Clock, randomness, environment, network and storage enter only
  through declared seams, so code can be tested and replayed.
- **Separation of mechanism and policy** (Hydra, 1975). The mechanism doesn't decide; the policy is
  supplied to it.
- **Command-query separation** (Meyer). A function either changes state or answers a question, not
  both.
- **Composition over inheritance** (Gang of Four, 1994). Combine small parts rather than extend a
  hierarchy.
- **Expression problem** (Wadler, 1998). Adding cases versus adding operations; choose which one the
  design makes cheap.
- **Leaky abstractions** (Spolsky, 2002). Every abstraction leaks under stress; know what is underneath.
- **Locality of behaviour** (Gross). Put behaviour where it acts, instead of scattering it for reuse.
- **Simple vs easy, complecting** (Hickey, 2011). Simple means not intertwined; don't trade it for
  familiar.
- **Rule of least power** (Berners-Lee). Use the least powerful language that suffices, data before
  code.
- **Concept design** (Daniel Jackson, The Essence of Software, 2021). Each concept has one purpose and
  its own state, and features are concepts synchronised.
- **Bounded context, ubiquitous language** (Evans, Domain-Driven Design, 2003). One model per context,
  named in the domain's own words, translated at the edges.
- **Conway's law** (Conway, 1968). Systems mirror the communication structure of the teams that build
  them.
- **Domain-specific languages.** A small language for one problem, where the domain's rules become the
  grammar.
- **Metaprogramming: macros, comptime.** Code that writes code at compile time; worth it when it removes
  repetition the type system can't.
- **Monorepo.** One repository for many projects, so changes across them are atomic and tooling is
  shared.
- **Modular monolith vs microservices.** Module boundaries inside one deployable, versus a network
  boundary per service with its operational cost.

## Change and compatibility

Everything other people can observe is a contract. Change it in small steps you can reverse.

- **Hyrum's law** (Hyrum Wright). With enough users, every observable behaviour is depended on, whatever
  the documentation says.
- **Schema evolution: forward and backward compatibility** (Avro; Protocol Buffers). Old readers read new
  data and new readers read old data.
- **Expand-contract migration, parallel change** (Sato; Fowler). Add the new shape, move readers and
  writers over, then remove the old, so each step can be undone.
- **Postel's law and its critique** (Postel; Thomson, RFC 9413, 2023). Liberal acceptance hardens bugs
  into the protocol; be strict, or tolerant only by design.
- **Semantic versioning** (Preston-Werner). The version number says what kind of change it is.
- **Consumer-driven contracts** (Robinson; Pact). Clients state what they rely on, and the provider's
  build checks it.
- **Feature flags, dark launches, canary releases.** Separate deploying from releasing, and expose a
  change gradually and reversibly.
- **Branch by abstraction** (Hammant). Put an interface in front of the old thing, build the new one
  behind it, switch, then delete the old.
- **Strangler fig** (Fowler, 2004). Replace a system piece by piece behind its existing interface.
- **Trunk-based development, small batches.** Integrate small changes into one branch often; long-lived
  branches defer the pain.

## Security

Authority is explicit and minimal, and input is fully parsed before anything acts on it.

- **Threat modelling: trust boundaries, STRIDE** (Kohnfelder and Garg, 1999; Shostack). Draw where trust
  changes, and list what can go wrong at each crossing.
- **Principle of least authority** (Saltzer and Schroeder, 1975). Give each part only the authority it
  needs.
- **Capability-based security, object capabilities** (Dennis and Van Horn, 1966; Mark Miller). Authority
  comes only from references you were handed; there is no ambient authority.
- **Confused deputy** (Hardy, 1988). A privileged program tricked into using its authority for someone
  else; pass authority along with the request.
- **LangSec, shotgun parsing** (Bratus, Patterson and Sassaman). Recognise the whole input with a parser
  before acting on any of it.
- **Injection: no code or markup built from strings.** SQL, HTML, shell and JS assembled from strings
  let input become code; use typed builders and parameters.
- **TOCTOU, time of check to time of use.** The world changes between checking and acting; make the
  check and the act one atomic step.
- **Blast radius.** How much one failure or one compromised part can damage; limit it with scoped
  credentials, sandbox accounts and isolation.
- **Pwn request** (GitHub Security Lab). A CI workflow that runs a fork's code with the repository's
  secrets, as `pull_request_target` can; untrusted pull requests build without secrets.
- **Sandboxing.** Run untrusted code with only the capabilities it needs, behind a boundary that limits
  the damage it can do.
- **Same-origin policy, XSS, CORS.** Browsers isolate sites by origin; XSS runs an attacker's script
  inside your origin, and CORS is how a server deliberately relaxes the isolation.
- **Secrets encrypted at rest.** Commit secrets encrypted to per-machine keys, never in plain text, and
  never print their values.

## Builds and operations

Declare the desired state, build it reproducibly, and record events rich enough to answer questions
nobody has asked yet.

- **Hermetic, reproducible builds** (Bazel; Nix; reproducible-builds.org). The same declared inputs give
  the same bytes, with nothing read from the machine.
- **Build once, deploy many; immutable artifacts** (Humble and Farley, Continuous Delivery, 2010). Build
  the artifact once and promote those exact bytes through every environment, so what was tested is
  what ships.
- **Dev/prod parity, configuration drift** (Wiggins, The Twelve-Factor App, 2011). Environments differ
  only in a short, declared list and are generated from one definition; hand edits make them drift
  apart.
- **Desired-state reconciliation, control loop** (Kubernetes). Declare the target, and let a loop move
  actual state toward it, idempotently and repeatedly.
- **Cattle, not pets; immutable infrastructure** (Bill Baker; Randy Bias). Replace machines from a
  definition; never mend one by hand.
- **Observability: wide structured events** (Charity Majors). One rich event per unit of work, with
  high-cardinality fields, queried after the fact.
- **SLOs and error budgets** (Google SRE, 2016). A reliability target measured from the user's side; the
  budget left over is spent on change.
- **Continuous integration** (Beck; Fowler). Every change is built and tested on merge, and a red build
  is fixed before anything else.
- **Preview environments.** A short-lived deployment per change, so it can be seen and tested before it
  merges.
- **SSH tunnels, port forwarding.** Reach a service on another machine through an encrypted connection,
  without exposing it to the network.

## Method and judgement

Start small and working, find out why something is there before removing it, and go slowly only on
decisions you can't undo. With agents, writing code is cheap and reading and judging it is the cost,
which shifts several of these; the entries say how.

- **One-way vs two-way doors** (Bezos). Go slowly only on decisions that are hard to reverse.
- **Chesterton's fence** (Chesterton). Find out why something is there before removing it; this matters
  more when an agent deletes code it doesn't understand.
- **Gall's law** (Gall, 1975). A complex system that works evolved from a simple system that worked.
- **Closed types, open world** (Hickey, Effective Programs, 2017). Business rules keep changing, and a
  rule held in a type costs more to change, so put in types what is stable.
- **Tracer bullet, walking skeleton, vertical slice** (Hunt and Thomas; Cockburn). A thin slice through
  every layer, end to end, first.
- **Throwaway prototype, spike.** Build to learn, then discard; agents make this cheap, so prototype
  more and keep less.
- **Make the change easy, then make the easy change** (Beck). Refactor first, so the feature becomes a
  small edit.
- **Accidental vs essential complexity** (Brooks, No Silver Bullet, 1986). Separate the problem's own
  difficulty from the difficulty we added, and cut only the second.
- **Worse is better** (Gabriel, 1989). Simplicity of implementation can win over completeness; know
  which you are choosing.
- **The wrong abstraction** (Sandi Metz). Duplication is cheaper than the wrong abstraction. With agents
  duplication is cheaper still, but it is the reader who pays for it.
- **Rule of three** (Roberts; Fowler). Abstract on the third repetition, not the first.
- **YAGNI** (Extreme Programming). Don't build for needs you don't have yet. Agents lower the cost of
  building but not of maintaining, so the rule still holds.
- **Premortem** (Klein, 2007). Assume the project failed, write down why, and fix those causes now.
- **Pit of success** (Mariani). Make the easy way the right way.
- **First principles.** Reason from what must be true rather than from analogy with what was done
  before.
- **Feedback loop, iteration speed.** The time from change to seeing its effect sets how fast anything
  improves; shorten it first.
- **REPL, live programming.** Evaluate code against a running system and see the result at once.
- **Handover document.** Write down the state, decisions and next steps so a fresh session or person can
  continue without the conversation.
