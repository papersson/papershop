# Sample primer: testing a change-data-capture service

> About this sample: it shows the primer elicit would write for you beside the brief. The task is
> illustrative and its details are assumed. It draws on `references/terms/software/verification.md` and
> on clusters not yet written (distribution, derivation). A fresh agent read the first draft cold, and
> this version fixes what it found: a wrong invariant, undefined terms and a skipped step.

## The task

We are adding tests to a change-data-capture service. Postgres writes every change to a write-ahead log
before applying it, and the service reads that log and delivers each committed change as an event to
consumers such as a search index. Reading the log means the database and the events can't disagree, as
they could if the application wrote to the database and to a queue separately and one of the two writes
failed (the dual-write problem). The service periodically records its position in the log, a checkpoint,
so that after a restart it carries on from there. It must deliver every change, and each consumer must
apply the changes to any one row in commit order, even when the service, its database connection or a
consumer fails partway through. Order across different rows doesn't matter, because changes to different
rows don't depend on each other.

## Why it is hard

A hand-written example test runs the happy path: insert a row and check that an event arrives. The bugs
that matter need a crash at one exact moment, such as after an event is sent but before the checkpoint is
written. Once you know the moment, you can reproduce it on purpose. The hard part is finding it, because
a real run rarely hits it and leaves nothing to replay when it does.

## The ideas that shape it

**Deterministic simulation testing.** If the service reads the clock, the network, its random numbers
and the thread scheduler directly, two runs of the same test differ, and a failure seen once may never
come back. Deterministic simulation testing runs the service and fakes of everything it talks to in one
process, with simulated time and every random choice, including which task runs next, drawn from one
seed. A failing seed then replays exactly. FoundationDB, a distributed database Apple later bought,
built its simulator before the database itself for this reason. Here the simulator can't run Postgres on
simulated time, so it fakes the log stream the service reads, and writing that fake faithfully is most
of the work. The service must take its clock, network, storage and scheduling as parameters, so the
simulator can supply them.

**A fault model.** A claim that a system tolerates faults can't be tested until it names them. For this
service the list might be: the service crashes at any point, including between sending an event and
writing the checkpoint; the database connection drops; a consumer is slow or down. The list decides what
the simulator injects. Anything excluded, such as a corrupted log, is written down as an assumption.

**Invariants as the oracle.** A test's oracle is whatever tells it the right answer. A simulator runs
thousands of scenarios, too many to check by hand, so the oracle has to be invariants that hold in every
run: every committed change is eventually applied by every consumer; no consumer applies an older change
to a row after a newer one; nothing is applied that wasn't committed. The first is a liveness property
("eventually") and the others are safety properties ("never"). You need both, because a service that
delivers nothing breaks no safety property. A finite run checks "eventually" by stopping the faults,
letting the system settle and then checking that every consumer has caught up.

**At-least-once delivery and idempotency.** A crash between sending an event and writing the checkpoint
means the event is sent again after the restart, so consumers will see duplicates. The fix is to make
duplicates harmless: each event carries a stable id, such as its position in the log, and a consumer
stores the last id it applied in the same transaction as the change itself, then skips any event at or
below it. That one rule also keeps a replayed older event from overwriting a newer one. In algebra, an
operation is idempotent when applying it twice equals applying it once. Here the operation is applying
an event to a consumer's state, and storing the id is what makes it idempotent.

## Also in play

- **Swarm testing** varies which faults each simulation run injects, so rare combinations come up.
- **Mutation testing**, once the simulator passes, breaks the service on purpose to check that the
  invariants notice.

## Words for your glossary

Write-ahead log, checkpoint, dual-write problem, deterministic simulation testing, fault model, test
oracle, invariant, safety and liveness, at-least-once delivery, idempotency.
