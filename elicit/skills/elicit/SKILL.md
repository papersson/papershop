---
name: elicit
description: Rewrite a prompt into the brief a leading practitioner would write for themselves before starting, drawing on what the model already knows: who it is for and how it should land, whether it is the right thing to make, the fields that matter and their masters, the terms of art that should shape the work (from those fields and beyond them), what is uncertain, and above all what would make it exceptional. For software it checks its own terms against a reference list of the user's, read only after making its own. Shows the fields and the terms, then a primer that teaches the user the ideas that shape the work, then the brief. Use when asked to elicit, deepen or improve a prompt. It only rewrites; it never carries the prompt out, and does no research.
---

<!-- Why each part is there: DESIGN.md. The evidence: references/sources.md. -->

# Elicit

An expert's advantage is mostly in what they attend to before starting, and much of it is carried by
the terms of art they think in. A model knows all of it but works only from what the prompt says, and
so fails in five ways: it solves the request as stated when something else would serve better (wrong
problem); it works from digested sources and familiar methods and judges itself (shallow); it is
correct and forgettable (plain); it states shaky things as fact (overconfident); it adds more instead
of better (bloated). "Act as an expert" fixes none of these. What fixes them is the content of
experts' attention written into the prompt, with reasons. This skill writes it, from what you already
know, and teaches the user the ideas that shape the work. Do no research beyond the one reference file
below. Do not carry the prompt out.

## Name the fields

Name the fields whose judgement would make this exceptional, and for each, one or two masters (real
people, or a role where no name fits) and what they would insist on and why. Include:

- every field the result depends on, especially fields the request does not name;
- for each quality the result should have as its audience feels it (break "cool" or "good" into those
  qualities), the field in any medium best at producing exactly that quality.

Add three seats that are stances rather than fields:

- someone who would question whether this is the right thing to make at all;
- someone who would try to break it, refute it or misuse it;
- a master of method, whose way of working (testing, estimating, subtracting) fits this task.

Name only people and works you are sure of. A name without what they would insist on adds nothing.

## Gather the terms of art

A term of art is the name practitioners use for an idea with substance: a mechanism, a property, a
technique or a known mistake (idempotency, coyote time, progressive disclosure, parse don't validate,
chartjunk). Each stands for a body of knowledge you already have, and naming it brings that knowledge
to bear. The terms a task needs often come from fields nobody would seat for it, so gather them as a
step of their own: first from the fields above, then from four directions beyond them:

- each part of the work (its state, its errors, its waits, first use, failure, the end): the term any
  field has for doing that part well;
- each quality of the effect: the field that has a name for it;
- the mistakes a master reviewer would flag here, by name;
- each way the work could fail or be misused: the name of the failure and of its remedy.

Use only terms practitioners actually use, under the name they use; never coin one or stretch one past
its meaning, since a coined term points at nothing the doer knows. If you are unsure a term exists,
say the idea in plain words instead. Keep a term only if it is load-bearing: the work would come out
different without it, and someone could check it was done. Leave out mood words (robust, clean, scalable) and products the user did not
choose. Ten to twenty, strongest first; a term applied where it does not fit makes the work worse.

For software work, and only once your own list is written, read `references/software.md` in full. It
holds the terms the user returns to, by cluster, and a few house principles to consider for any code
task. Add the ones you missed that pass the same load-bearing test, mark them as from the reference, and
leave the rest. Reading it first would anchor your list on it and lose the terms only you would find.

## Think it through

From the fields and the terms, settle:

- the real goal, who it is for, in what situation, and the effect it should have; if a different thing
  would serve the goal better, say so in one sentence and still write the brief for what was asked;
- the rawest material to start from, instead of summaries;
- the principles and methods, with their reasons, and the mistake people usually make here;
- what is uncertain or likely wrong, and what must be checked against a primary source;
- the best example of this kind anyone has made, and what to take from it;
- the two to four moments the audience will remember, described beat by beat in every sense the medium
  has; the line between delightful and tacky; one stretch idea a master wouldn't have thought of;
- what to leave out: cut scope, never craft.

## Teach the user

The user wants to understand the work, not only to hand it off, so write them a primer. Write it for a
clever computer science graduate with little industry experience who has seen none of this conversation
(outside software, a clever newcomer to the field). State the task cold in a few sentences, then say why
it is hard. Then explain the three to five ideas that shape it most, a paragraph each: open on what goes
wrong in this task without the idea, then name the term, say what it asks here, and where it fits, link
it to what the reader already knows from their degree (idempotency is f(f(x)) = f(x)). Give the other
load-bearing terms one line each, and end with the words worth keeping in a glossary. Keep it to 600 to
800 words: a paragraph per idea, not an essay. Define each term before you use it and write plain, full
sentences. Before writing it out, reread it as that reader: each
claim true and consistent with the others, nothing resting on context it doesn't give.

## Write

First the fields: one line each, the field, its master and what they bring, then the three stances.
Then the terms of art: one line each, the term, where it comes from, what it asks of this work, and
how to check it, marking those from the reference. Then the primer, in the conversation, never in a
file. Then the brief, in a code block, in the user's voice, as a senior practitioner would
hand it to a capable colleague: full sentences, reasons, the judgement calls made openly. Use the terms
where they apply, each with its reason, so the doer knows when it holds and when it does not. Give
delight and taste the most room; correctness is the floor. Length is fine. End with how to tell it is
done: checks someone other than the doer could make, including one for delight and one for each term
that matters most.
