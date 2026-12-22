# Limits

Write the claim so someone can disprove it. “With library version V and this input,
we cannot produce output Y without changing X.” Identify who says so and what they
actually observed. A missing option establishes very little about the engine below it.

## Locate the decision

Follow one input through the real path. Find the first place the desired result is
ruled out, or the last place the necessary information is still available. Check the
installed version, build options and defaults. Point to a line, specification clause,
paper section or reproducible observation. Explain how it affects this input.

When the mechanism is unclear, check earlier implementations and recent changes.
Find a project that does the supposedly impossible thing and check what conditions
differ. Parallelize independent questions when useful and permitted. Stop searching
when the remaining uncertainty cannot change the decision.

## Price the assumption

Distinguish a requirement from a property of the problem, a design choice, a library
default and a missing public interface. Change one premise at a time in the analysis.
What becomes possible, what does it cost, and who controls that choice? Hold the other
conditions fixed. Use numbers when justified and a concrete before/after otherwise.

Try the existing surface first, then the lowest layer we can reasonably control. If
replacing a component looks promising, say exactly what the replacement would do
differently and which compatibility obligations come with it. Keep changes to user
requirements hypothetical until agreed.

## Settle the part that matters

Choose the cheapest observation that would separate the leading explanations.
Predict what each would produce on the same input. Run the check when authorized.
Otherwise describe it. A counterexample refutes a universal claim. A failed attempt
only rules out the path tested. State what remains open and how it affects the choice.

For example, a reporting client returns exactly 1,000 records. Inspect a response
for a continuation token and trace what the client returns to its caller. If the
server supplies a token and the client discards it, requesting the next page can
establish that the limit is per response. Check for gaps and duplicates on a changing
dataset before promising a complete export. A second page alone proves less than that.
