# Why elicit is shaped this way

A capable model knows far more about a field than it shows unless someone who knows the field asks
for the specific thing. An expert plus a model beats a layperson plus the same model because the
expert supplies what to attend to. Elicit has the model write that down itself, from what it already
knows, as the brief a leading practitioner would write before starting. Each choice below says what
it answers and what it gives up. The evidence is in `references/sources.md`.

## Content of attention, not a persona

"Act as an expert" adds nothing or harms in every study that tested it; a description of what an
expert would attend to, specific to the task, is what helps. So the skill never assigns a role to
the doer. It gets the experts' principles, with reasons, into the prompt. It gives up the brevity
of a persona line.

## Five failures fixed, the remedies left open

An uninstructed model fails in a few stable ways: it solves the request as stated when something
else would serve better, it works shallowly from digested sources and its own judgement, it is
correct and forgettable, it states shaky things as fact, and it adds more instead of better. Methods
for framing a task well are many, and no fixed list of them is complete. So the skill names the
failures and leaves open who prevents them: it names the fields and masters best placed to (the
fields the result depends on, the fields best at each quality of the effect in any medium) and three
stances that cover the rest (someone who questions the premise, someone who tries to break it, a
master of method). The model knows these people and their principles; the skill only makes it name
them. It gives up predictability: the choice is a judgement, and can miss someone.

## The fields and the terms are shown

The fields and the terms of art come before the brief, one line each, so a missing lens or a missing
term is visible and the user can add one before the prompt runs. A user who did not know a term can
recognize it in the list and learn it there. It gives up a clean output that is only the prompt.

## Delight and taste are the largest part

Briefs that covered rigour well still produced work that was correct and plain: a tunnel explainer
whose physics and captions were right read as a diagram until stakes, consequences, a camera that came
close and sound locked to each event were added. Asked only for breadth, the model named the right
fields and stopped at their basics. Asked to make delight and taste the point, it described the
moments the audience would remember, beat by beat, and drew on the fields best at those feelings. So
correctness is the floor and most of the brief goes to the best of its kind, the memorable moments,
the line between delightful and tacky, and one stretch idea. It gives up shorter briefs.

## Breadth through the qualities of the effect

The obvious field for a request is rarely the one that lifts it. Breaking the wanted effect into the
qualities the audience feels, and asking who in any medium is best at each, is what reaches past the
obvious: stage magic for a reveal, sound design for a contact, hospitality for a trip. A field counts
only with its principles; a name alone adds nothing.

## Terms of art, gathered apart from the people

A term of art (idempotency, coyote time, parse don't validate) is the name practitioners use for an
idea with substance, and it carries the idea's mechanism, its reasons and often its test. Naming one
brings to bear knowledge the model already has, the way naming the specific weakness classes cut
insecure code where "act as a security expert" made it worse. Practitioners noticed the same thing in
late 2026: lists of such terms circulated as the words to learn so you can ask an agent for things,
and Kit Langton called it, half joking, buzzword engineering.

The terms a task needs often come from fields nobody would seat for it: a signup form needs an
idempotency key so a double click makes one account, and that is not a forms expert's word. Tied to
the masters, such terms are lost when no master brings them. So the skill gathers them as a step of
its own, from the fields and then from the parts of the work, the qualities of the effect, the named
mistakes and the named failures. The names of mistakes (stringly typed, chartjunk, account
enumeration) are among the strongest, because each carries its own check.

What separates a term of art from a buzzword is that it can be wrong: it names something definite
that the work either does or does not do. Its power comes from the knowledge already filed under the
name, so a term the model coins, or stretches past its meaning, carries none and is a buzzword with a
technical sound; the first trial produced "Zeigarnik loop" and "black-hole preference". Terms must be
ones practitioners use, and an idea without a name the model is sure of is said in plain words. A
term is kept only if it is load-bearing (the work
would come out different without it, and someone could check it was done), mood words and products
the user did not choose are left out, and each term goes into the brief with its reason, so the doer
knows when it holds. A term applied where it does not fit is the bloated failure: naming the weakness
classes in BaxBench gave the best security and cost functional correctness. It gives up a shorter
output and risks a list padded to look thorough, which the cap of ten to twenty and the reason on each
term are there to stop.

## Prose with reasons, not labelled fields

A brief of labelled fragments reads as a form and invites literal compliance; it drops the reasons
and the priorities. A brief in full sentences, as a senior practitioner hands work to a capable
colleague, teaches: a reason lets the doer handle cases the brief did not foresee. Length is fine.
The checks at the end may be a list, because they are meant to be checked.

## Start from raw material, end with outside checks

Experts start from primary material rather than summaries, and judge by evidence other than their
own opinion. The brief names the rawest material and ends with checks someone other than the doer
could make, including one for delight. Stating criteria before the work beats critique after it.

## Question the premise, then write the brief anyway

A request is sometimes not the best way to its goal. The brief says so in one sentence and still
serves what was asked, so the user decides.

## Lightweight on purpose

No research, no files, no verifier agents, no doing the work. Elicit draws only on what the model
already knows, which is the point: the knowledge is there and goes unused. Checking the result
belongs to whoever runs the brief. It gives up the facts research would add and the independent
check a reviewer would give; the brief's uncertainty step marks what must be checked against a
primary source.

## What is not yet known

The skill has been tried on a handful of prompts in fresh agents, and two videos were made from its
briefs, one shot each. That shows what its briefs look like, not that they reliably beat a bare
prompt. The terms-of-art step (0.3.0) was tried once: Gemini wrote briefs for four prompts (webhook
retries, a notification settings page, an onboarding email, a heat-pump explainer) with 0.2.0 and with
0.3.0, and the user preferred 0.3.0 on all four. The pairs were not truly blind (only 0.3.0 has the
fields and terms headings), the 0.3.0 briefs were about a third longer, and the briefs were judged,
not the work made from them. On the backend prompt the 0.2.0 panel already carried the key terms;
on the explainer, the email and the settings page, 0.3.0 named ideas the panel only implied
(contiguity and redundancy from multimedia learning, the righting reflex, effective against
configured state). Long briefs are wanted, even for small work. A fair test runs tasks sampled from many occupations three ways
(bare, with the skill, with an expert's context written in) against criteria sealed from whoever
tunes the skill.
