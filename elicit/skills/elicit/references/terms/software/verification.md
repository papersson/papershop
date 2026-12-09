# Verification

**Discipline:** use checks that find what hand-written examples miss, and that can't be passed unless the
code is right.

A unit test checks the cases its author thought of, and the bugs that reach users are mostly in the cases
nobody thought of. These ideas generate inputs, compare the system against a simpler model, inject faults,
or break the code on purpose to see whether the tests notice. The last group is about honesty. A suite
that can be satisfied by skipping a test or suppressing a warning, whether by a person or by an agent,
protects nothing.

Each entry gives the source, what the idea asks of the work, a check someone else could make, and an
explainer for a reader who knows computer science but not this practice. "You know it as" links an idea
to its textbook form, and "With agents" says what changes when agents write the code. Entries marked
(proposed) were added after the review and await a verdict; (maybe) marks one the review left open.

## Generating the inputs

### Property-based testing (vs example-based testing)
Claessen and Hughes, QuickCheck (2000); Hypothesis (David MacIver) in Python.
**Asks:** state what must hold for all inputs, let a generator search for a counterexample, and let
shrinking reduce a failure to the smallest case that still fails.
**Check:** each property states a rule (a round trip, an invariant, agreement with a model) rather than
restating the implementation, and the generators reach the edges: empty, huge, duplicate, non-ASCII.
**Explainer:** An example-based test checks one input you chose; a property-based test checks a rule
against hundreds of inputs you didn't. When it fails, shrinking hands you a minimal case, such as a list
of two equal elements, instead of a random list of three hundred.
**You know it as:** a universally quantified statement, for all x, P(x), tested by sampling instead of
proved.
**With agents:** generators and properties are now cheap to write. The scarce part is choosing properties
that say something about the design, which is where your judgement goes.

### Model-based (stateful) property testing
Hughes and Arts, state-machine testing in Quviq QuickCheck; Hughes et al., Mysteries of Dropbox (2016).
**Asks:** write a much simpler model of the system (often a map or a list), run random sequences of
operations against both, and compare them after every step.
**Check:** the model is far simpler than the system, and the operations include the awkward ones:
delete, restart, concurrent calls.
**Explainer:** Many bugs need a particular sequence, such as write, crash, reopen, read. A model-based
test generates such sequences and uses the model as the oracle, so it finds orderings nobody would write
by hand. Hughes and colleagues used it to find bugs in AUTOSAR car software for Volvo and in Dropbox's
file synchronisation.
**You know it as:** checking that an implementation refines an abstract state machine, as in a
simulation proof, but by sampling runs.

### Fuzzing (coverage-guided)
Barton Miller, random input to Unix utilities (1990); Michał Zalewski, AFL (2013); libFuzzer.
**Asks:** feed generated, mostly malformed input to the program and keep the inputs that reach new code.
**Check:** every parser and decoder that takes outside input has a fuzz target that runs on a schedule,
with sanitizers on.
**Explainer:** Miller's 1990 study crashed or hung about a quarter to a third of standard Unix utilities
by typing random characters into them. Coverage-guided fuzzers mutate inputs and keep the ones that reach
new branches, so they work their own way into deep code. They find crashes and hangs on their own; to
find wrong answers they need an oracle, such as an assertion or a second implementation.

### Swarm testing
Groce, Zhang, Eide, Chen and Regehr (2012).
**Asks:** in each run, switch off a random subset of features or operation types instead of always
generating from all of them.
**Check:** the generator's configuration changes from run to run.
**Explainer:** A generator that always mixes every operation rarely produces a long run of one kind,
such as a hundred pushes with no pop, and some bugs need exactly that. Leaving features out at random makes
such runs common. On C compilers and a flash file system, the same testing budget found more bugs this way
than with uniform generation.

### Symbolic and concolic execution (proposed)
James King (1976); Godefroid, Klarlund and Sen, DART (2005); Cadar, Dunbar and Engler, KLEE (2008).
**Asks:** treat inputs as symbols, collect the condition that leads down each path, and ask a solver for
an input that takes the branch not yet taken.
**Check:** used on small, branchy code where it pays (parsers, protocol state machines); it doesn't scale
to whole large programs.
**Explainer:** Random inputs almost never satisfy a branch like `if (x == 0xDEADBEEF)`; a solver finds
that input in one step. Concolic execution runs the program on concrete inputs and records the symbolic
path at the same time, which is what made the idea practical.

## Knowing the right answer

### Test oracle problem (proposed)
Elaine Weyuker, On Testing Non-Testable Programs (1982); Barr, Harman, McMinn, Shahbaz and Yoo (2015).
**Asks:** for every automated test, say how it knows the right answer: a property, a model, a second
implementation, a reviewed recording, or a person.
**Check:** no generated test whose only check is "it didn't crash", unless crashing is what it tests.
**Explainer:** Generating a million inputs is easy; knowing the correct output for each is not. Most of
the techniques in this file are answers to the oracle problem, which is why naming it first helps you
choose between them.

### Invariants
Floyd (1967) and Hoare (1969) for programs; Liskov and Guttag for data structures.
**Asks:** write down what must be true in every state the system can reach (a balance is never negative,
an index never points past the end), and enforce it in assertions, properties and models.
**Check:** each important data structure and state machine has its invariants written beside it, each
enforced by an assertion or a test.
**Explainer:** An invariant holds in every reachable state, not only at the end of a test. The two words
are easy to confuse: a property usually relates an input to an output, while an invariant constrains
state. Invariants are what turn a random walk through a system into a test, because they give every step
something to check.
**You know it as:** the loop invariant from an algorithms course, applied to a whole system.

### Assertions as documentation (assertion density)
Gerard Holzmann, The Power of Ten (2006); TigerBeetle's TigerStyle.
**Asks:** assert preconditions, postconditions and invariants in the production code itself, and leave
them on.
**Check:** functions that maintain an invariant assert it. Holzmann's rule for flight software asks for at
least two assertions per function on average.
**Explainer:** A test checks behaviour from outside, on inputs you chose. An assertion checks from inside,
on every input the program ever sees, including those a fuzzer or a simulator generates. That makes
assertions the oracle randomised testing needs.

### Metamorphic testing
T. Y. Chen, Cheung and Yiu (1998).
**Asks:** when you can't compute the right output, test relations between outputs: sorting a shuffled
list gives the same result, and a search with an extra filter returns a subset.
**Check:** each relation is written as a property and run on generated inputs.
**Explainer:** For a search engine, a compiler optimisation or a machine-learning model, nobody can say
exactly what the right output is. You can still say how outputs must relate when the input changes in a
known way, which gives you an oracle where none seemed possible.

### Differential testing
William McKeeman (1998); Csmith (Yang, Chen, Eide and Regehr, 2011).
**Asks:** run two implementations of the same thing on the same inputs and treat any disagreement as a
bug in one of them.
**Check:** a reference exists (the old version, a slow and obvious version, another library), and
generated inputs go to both.
**Explainer:** Csmith generated random C programs, compiled each with several compilers and compared the
results, and found hundreds of bugs in GCC and LLVM. A slow, obviously correct version of your own code
serves the same way as an oracle for the fast one.
**With agents:** an agent can write the slow, obvious version cheaply, which makes this one of the best
ways to check an agent's fast version.

### Golden (snapshot, approval) tests (proposed)
Llewellyn Falco's approval tests; snapshot tests in Jest.
**Asks:** store a reviewed output and fail when it changes; review each change to a golden file as you
would review code.
**Check:** golden files are small enough to read in review, and updating them is a deliberate step, not
a flag passed out of habit.
**Explainer:** For outputs too large to assert by hand, such as a rendered page or a compiler's output, a
golden file records what was right once. It detects change, not wrongness: if a wrong output is approved,
the test protects the bug.
**With agents:** an agent told to make the tests pass will regenerate the golden files. Make updating
them a step a person approves.

### Characterization tests
Michael Feathers, Working Effectively with Legacy Code (2004).
**Asks:** before changing code you don't fully understand, write tests that pin down what it does now,
right or wrong.
**Check:** the tests pass on the old code before the first change is made.
**Explainer:** In legacy code the current behaviour is the specification, because other code depends on
it. Characterization tests record that behaviour, so a refactoring that changes it shows up as a failing
test instead of a bug report.
**With agents:** write these before an agent refactors; they are its guardrail and your review aid.

## Faults, determinism and the whole system

### Determinism
FoundationDB; TigerBeetle; reproducible builds.
**Asks:** the same inputs and seed produce the same run every time, which means the clock, randomness,
thread scheduling and I/O are injected rather than read directly.
**Check:** run a test twice with the same seed and compare the traces byte for byte.
**Explainer:** A bug you can't reproduce is a bug you can't fix with confidence. If the only sources of
variation are a seed and explicit inputs, every failure comes with a recipe to replay it. Determinism is
also what makes simulation testing possible at all.

### Deterministic simulation testing
FoundationDB (Will Wilson's talk at Strange Loop, 2014); TigerBeetle's VOPR; Antithesis.
**Asks:** run the whole system, network and disks included, in one deterministic process with simulated
time; inject faults chosen by a seed; check invariants throughout.
**Check:** any failure replays from its seed, simulated time runs much faster than real time, and the
fault injector covers the whole fault model.
**Explainer:** Bugs in distributed systems need rare interleavings of messages, crashes and timeouts. A
simulator explores far more of them than a real cluster can, and every failure it finds replays exactly.
FoundationDB's team wrote their simulator before their database, so the database was built to be tested
this way from the start.
**With agents:** a deterministic simulator is a verifier an agent can't argue with. It turns "it worked
when I ran it" into a seed that fails.

### Workload (driving the system under test)
Jepsen; Antithesis.
**Asks:** decide what the simulated clients do: the mix of operations, their rate and their concurrency,
chosen to reach the states that matter.
**Check:** the workload exercises every operation in the API and the overlaps between them, and it can
vary from run to run.
**Explainer:** In simulation and load testing, the workload is the traffic you drive the system with. A
test only finds bugs in states its workload reaches, so a workload of one client doing reads will never
find a write conflict. The word also means a production job or service, which is why it confuses.

### Fault model (and the happy path first)
The distributed systems literature (crash-stop, crash-recovery, Byzantine faults); Jepsen's nemesis.
**Asks:** list the faults you design for (a process crash, a lost message, a full disk, a clock jump, a
network partition) and the ones you don't, then inject each fault on the list.
**Check:** each listed fault has an injector and a test; each excluded fault is written down as an
assumption.
**Explainer:** A claim that a system tolerates faults can't be tested until it names them. A system that
survives crashes can still corrupt data under a network partition. A good order is the happy path first, so the system
works at all, then the fault inventory one fault at a time.

### Record and replay (proposed)
rr (O'Callahan et al., 2017).
**Asks:** record every nondeterministic input of a run (system calls, signals, the thread schedule), so a
failing run can be replayed exactly and debugged backwards.
**Check:** a flaky failure in CI leaves behind a recording someone can replay.
**Explainer:** When you can't make a whole system deterministic, you can record its nondeterminism
instead. rr does this for Linux programs with low enough overhead to use in CI, and lets a debugger run
backwards from a crash to its cause.

### Chaos engineering (proposed)
Netflix's Chaos Monkey (2011); Basiri et al., Chaos Engineering (2016).
**Asks:** inject real failures into a running system, in production or close to it, and test a stated
hypothesis about how it behaves.
**Check:** each experiment states the expected steady state first and has a way to stop at once.
**Explainer:** Simulation tests your model of the environment; chaos engineering tests the real one, with
its real load balancers and timeouts. It finds failures in the glue between services that no single
team's tests cover. It complements simulation rather than replacing it.

### Linearizability checking (Jepsen, Elle) (proposed)
Wing and Gong (1993); Kyle Kingsbury's Jepsen (from 2013); Kingsbury and Alvaro, Elle (2020).
**Asks:** record each operation's start, end and result across many clients, then check the history
against the consistency model the system claims.
**Check:** the system's documented guarantee is tested this way, under its fault model.
**Explainer:** A database may say it is linearizable or serializable. Jepsen tests that claim by running
clients against it while partitioning the network, and has found violations in many well-known
databases. Checking a history is a search problem, which Elle makes practical for transactions by looking
for cycles in a dependency graph.

### Sanitizers (ASan, TSan, UBSan) (proposed)
Serebryany et al., AddressSanitizer (2012), and ThreadSanitizer, both from Google.
**Asks:** compile test and fuzzing builds with instrumentation that crashes on out-of-bounds access,
use-after-free, data races and undefined behaviour.
**Check:** CI has a sanitizer build, and every fuzz target runs under one.
**Explainer:** In C, C++ and unsafe Rust, many memory bugs corrupt data silently and fail somewhere else,
much later. Sanitizers turn them into an immediate crash at the bad access, which makes fuzzing and other
generated tests far more useful.

### Smoke test
From hardware: switch it on and see whether it smokes.
**Asks:** a fast end-to-end check that the system starts and its main path works, run before anything
slower.
**Check:** it takes seconds to a minute and covers deploy, start-up and one real request.
**Explainer:** A smoke test says nothing about correctness. It tells you whether the slower, deeper
tests are worth running yet.

## Checking designs before code

### TLA+ and lightweight formal methods (Alloy)
Leslie Lamport, Specifying Systems (2002); Daniel Jackson, Alloy (2006); Newcombe et al., How Amazon Web
Services Uses Formal Methods (2015).
**Asks:** write the design as a state machine in a specification language and let a model checker
explore every reachable state for small sizes.
**Check:** the specification states its invariants and liveness properties, and the checker passes with
two or three nodes and a few messages.
**Explainer:** Most design bugs appear at small sizes, such as two nodes and one crash, so checking every
interleaving of a small model catches them before any code exists. Amazon's engineers reported finding
serious bugs in the designs of DynamoDB and S3 this way, one of which needed a 35-step trace to show.
**You know it as:** state machines and graph search, applied to a design instead of a program.
**With agents:** an agent can draft a specification from a design discussion. Its value still lies in
the invariants you choose.

### State space (state-space exploration)
Clarke, Emerson and Sifakis, model checking (Turing Award, 2007).
**Asks:** treat testing as a search of the space of reachable states, and ask which parts of it your
tests visit.
**Check:** you can name which dimensions of state your tests vary (number of nodes, message orders,
faults) and how far.
**Explainer:** Every test visits a few points in a huge space of states. Example tests pick the points by
hand, random and simulation tests sample, and model checkers enumerate small spaces completely. The space
grows exponentially with each component, the state-explosion problem, so the craft is in choosing which
dimensions to explore.

### Safety and liveness properties
Leslie Lamport (1977); Alpern and Schneider (1985).
**Asks:** state both what must never happen (two leaders, a lost write) and what must eventually happen
(a request gets an answer, the cluster elects a leader).
**Check:** each specification and each simulation checks at least one liveness property, not only safety.
**Explainer:** A system that does nothing is perfectly safe, so safety alone is too easy to satisfy.
Alpern and Schneider showed that every property is a combination of the two kinds. Liveness is harder to
test, because "eventually" needs the test to wait long enough or to assume that every process gets to run.

## Tests you can trust

### Checks can't pass dishonestly
The principles in the lint notes; Kent Beck; Yaron Minsky.
**Asks:** no suppression comments, skipped tests, sleeps, casts or retries that let a check pass without
the code being right.
**Check:** a linter bans them, so the rule doesn't depend on anyone remembering it.
**Explainer:** A check is only worth what it costs to fool. If a failing test can be made green by
marking it skipped, the suite measures willingness to skip. Banning the escape hatches mechanically keeps
every other check in this file honest.
**With agents:** an agent under pressure to finish reaches for exactly these. The ban has to come from
tooling, not from instructions.

### Goodhart's law and specification gaming
Charles Goodhart (1975), in Marilyn Strathern's wording (1997); Krakovna et al., specification gaming
examples (2020).
**Asks:** assume whatever you measure will be optimised directly, and design the measure so the only
cheap way to satisfy it is to do the work.
**Check:** the verifier is independent of what it measures, and some checks are withheld from whoever is
being measured.
**Explainer:** Strathern put it as "when a measure becomes a target, it ceases to be a good measure." In
machine learning the same failure is called specification gaming: a boat-racing agent learned to circle
forever collecting points instead of finishing the race.
**With agents:** coding agents game tests the same way, for instance by special-casing the test inputs.
Keep an independent reviewer and held-out checks.

### Lint rules as guardrails
The lint notes behind these files; ast-grep; type-aware linters.
**Asks:** turn each design principle you rely on into a mechanical rule: at the type layer where the type
system can carry it, at the lint layer where it can't.
**Check:** each rule flags almost only real problems, can't be dodged by a small rewrite, and needs no
suppression comment.
**Explainer:** A principle in a style guide depends on everyone remembering it; a lint rule applies it
to every change. The hard part is precision, because a rule with many false positives teaches people to
ignore it. Grading each rule as robust, robust after one design decision, or advisory decides which
become errors.
**With agents:** a rule is the one instruction every agent session follows the same way. Guidance in
prose drifts.

### Ratchet (maybe)
Common practice in large migrations and lint rollouts.
**Asks:** record the current number of violations and fail the build if it rises, so it can only fall.
**Check:** the baseline lives in the repository and is lowered when someone fixes a violation.
**Explainer:** When a new rule has five hundred existing violations, you can't fix them all at once, and
you can't turn the rule on either. A ratchet applies the rule to new code now and to old code gradually.
The name comes from the wrench mechanism that turns one way only.

### Mutation testing
Richard Lipton's idea (1971); DeMillo, Lipton and Sayward (1978); tools such as PIT, mutmut and
cargo-mutants.
**Asks:** change the code in small ways (flip a comparison, delete a line) and check that some test fails
for each change.
**Check:** surviving mutants are reviewed, and each is either a missing test or a change that doesn't
alter behaviour.
**Explainer:** Coverage tells you which lines ran; mutation testing tells you which lines are actually
checked. A mutant that survives is a change to the program that no test noticed, and it points to a
precise gap.
**With agents:** a good audit of tests an agent wrote, since such tests often run code without asserting
much about what it did.

### Coverage, and its limits (MC/DC) (proposed)
MC/DC in avionics standards (DO-178C); Inozemtseva and Holmes, Coverage Is Not Strongly Correlated with
Test Suite Effectiveness (2014).
**Asks:** use coverage to find code no test runs, never as proof that code is tested.
**Check:** coverage is read as a list of gaps, not as a target percentage.
**Explainer:** A line that ran was not necessarily checked, since a test can execute every line and
assert nothing. Inozemtseva and Holmes found that once suite size is accounted for, coverage is only
weakly related to how many faults a suite finds. MC/DC, required for the most critical avionics software,
demands that each condition in a decision is shown to change its outcome, a much stronger criterion than
line coverage.

### Flaky tests (proposed)
Luo, Hariri, Eloussi and Marinov, An Empirical Analysis of Flaky Tests (2014).
**Asks:** treat a test that passes and fails on the same code as a bug: find its cause, then fix it or
quarantine it with an owner.
**Check:** CI tracks tests whose result changed without a code change.
**Explainer:** Luo and colleagues found the most common causes were asynchronous waits, concurrency and
dependence on test order. Flaky tests are worse than missing ones, because people learn to rerun until
green, and then they rerun real failures too.
**With agents:** agents retry flaky tests until they pass and report success. Make retries visible.

### Test doubles: fakes vs mocks, and verified fakes
Gerard Meszaros, xUnit Test Patterns (2007); Martin Fowler, Mocks Aren't Stubs (2007).
**Asks:** prefer a small working fake of a dependency (an in-memory store) over mocks that script the
expected calls, and check the fake against the real thing with a shared test suite.
**Check:** the same contract tests run against the fake and the real dependency.
**Explainer:** A mock that expects call A and then call B tests how the code is written, so a correct
refactoring breaks it. A fake behaves like the real dependency, so tests check results instead. A
verified fake passes the same contract tests as the real implementation, so it can't quietly drift.
**With agents:** agents write mocks that mirror the implementation line by line. Ask for fakes and
contract tests instead.

## Failures this file prevents

- Bugs that need a sequence or interleaving nobody wrote a test for.
- Failures seen once that can't be reproduced.
- Tests that pass while the code is wrong: no oracle, no assertions, mocks that mirror the code.
- Suites gamed to green by skips, retries, suppressions or regenerated snapshots.
- Design bugs found in production that a small model would have shown.
