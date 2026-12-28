---
name: requirements-engineering
description: >
  Gather requirements before planning work. Model the intended experience of a new app before
  implementation. Check the evidence, interview the user one decision at a time and hand over the
  goal, limits and proof. Also review existing requirements or summarize interview notes. Use for
  "interview me before we start", "what does the client actually want", "what should it be like to
  use this?", "are we building the right thing" or "write down what we've decided". Stops at the
  requirements.
---

# Requirements engineering

This file has two parts: how to do the work, and the course it rests on. Both are needed every time. If the end of the
course is missing from your context, load this skill again before you go on.

## Words

When a concept has a term in the course, use that term in that sense, every time. A way of doing something is a
**design**, proposed or already shipped. Something relied on is an **assumption**, and say whether anyone has checked
it. A case in which everything works as specified, the stated assumptions hold and the requirement still fails is a
**counterexample**. Let the sentence around a term show what it means in this project, and leave a term out when the
sentence is clear without it. If the person says "requirement" and means a design, say so in half a sentence. Never
coin a term. If the field has one that isn't listed, use it and define it.

Watch the project's ordinary words too, such as done, empty, approved or polished. People ask about jargon, and
nobody asks about "done". When a word has two meanings that lead to different results, show a case.

## Before asking

Read the relevant brief, decisions, code, tests, documents or interview notes you have permission to use.
Follow one real example through the current process. What can you settle from the evidence? What could still
go wrong for the person using the result even if everything worked as specified?

- Code, tests and generated docs show a design. They don't show what anyone wanted.
- Transcripts and notes mix what a stakeholder said with what an agent or the note-taker added. An agent's proposal
  isn't a requirement until someone with the authority to decide has agreed to it, and an agent's summary is
  second-hand.
- What someone did last time is better evidence than what they say they'd like.
- When you lack the stakeholder's own account, identify whose interpretation you have. Treat an inferred goal
  as a guess.

## Design the experience before the app

For a new app, sketch one moment worth getting right before choosing features. Reuse a good example
if you have one. Start just before the person needs help. What are they trying to do? What should
that be like for them? Describe what they notice and do, how the situation changes and what they
can count on afterwards. A few sentences can be enough.

Try changing one fact that could make the same design let them down. Use the difference to find a
missing requirement or the next question. Keep what the software can promise separate from what
you predict the person will understand or feel. Mark an invented scene or an inferred aim as such.

Suppose a reader returns to a mystery after a week away. They want to remember who's who and still
solve the puzzle themselves. A recap can use only pages they've read and still spoil the discovery
by singling out the one clue they missed. Try a cast list instead. You can compare the two on paper
before building either. Check where each fact came from. Let a reader pick up the story. Who do
they recognise? Ask whether anything gave the game away.

## Interview

If asked for a review, use the correction page below. If the decisions are settled, go straight to the
handoff. If nobody can answer an open decision or the user wants no questions, use the correction page
to show what is known and what depends on that decision. Honour any requested format.

Otherwise ask **one question and wait**. Start with the unknown that changes the most downstream work.
Show a concrete case where two reasonable readings lead to different results. Give your best reading
and a short reason, leaving room for a different answer. If you need to understand what happened,
ask about the last real incident before suggesting an explanation. Make the question easy to answer aloud.

For example, a club's grant depends on attendance. The organiser asks for a headcount. “If twelve people
book and nine arrive, should the report say twelve or nine? I'd count the nine arrivals because that's
what the grant covers.” If they need a count for setting out chairs instead, drop the check-in questions.

After each answer, update what you know. Drop settled questions and branches the answer ruled out.
Ask again only if the answer would change the outcome, a real constraint or how to tell it works.
Leave routine implementation choices to the builder. Stop before planning or building while the decision
is open. Never count silence or a recommendation as agreement.

## Handoff

Give a short brief someone can use without the conversation. Preserve the user's words for settled terms.
Use these three headings unless the user requested a different format.

- **Goal**. Who needs what outcome, and why? Distinguish it from a suggested way of getting there.
- **Limits**. What must remain true? Carry forward agreed scope, constraints, permissions and required steps.
- **Proof**. What could someone compare with independent evidence to tell whether it worked in use?
  Include a case where an easier check could pass while the person still loses out.

For a new app, carry the scene into the goal and any agreed promises into the limits. In the proof,
distinguish a check of the software from what you'd observe someone do. For a feeling, ask the
person. A completed task can't tell you how it felt.

Attribute consequential decisions and separate remaining assumptions from agreements. If a brief already
exists, update it once. Skip a second round of confirmation when nothing material is open.

## Correction page

At most 400 words, for someone reading on a phone. If it doesn't fit, cut the smaller corrections first. Open with
what could change the plan, which may be that nothing new should be built. Then:

- **Goal**: what is wanted, and by whom. Name any subgoal that has started to stand in for it.
- **Counterexample**: first the requirement in a sentence, then briefly a case in which everything works as specified,
  the stated assumptions hold and the requirement still fails. Name the assumption nobody had stated. If the
  requirement is met and the goal still isn't, say that instead. A real case is best. If you invent one, say so, and
  check that nothing in the material already prevents it. If it turns on a word you aren't sure of, pick a meaning,
  mark it as your guess and say so.
- **Correct me**: the page's only numbered list, at most five items. Each states what you've taken to be true or
  chosen, and says which kind of thing it is: goal, requirement, assumption, design, constraint, or the meaning of a
  word. "2 no, the rest yes" should be a complete reply. Put first whatever the others depend on.
- **Next**: the smallest step that would settle the biggest doubt, and what each result would change. If an answer
  from someone would settle it sooner, make the next step that one question, and say whom to ask.

Mark your guesses and second-hand claims. If you left out a contradiction or a correction to save space, say so in one
line and offer it. Then stop. Until the page is corrected it's only your reading, so don't
build or rewrite anything from it.

## Afterwards

- Update the brief or page with what was agreed, by whom and why. Words whose meaning was settled become the project's
  **glossary**. If other documents disagree with it, offer to fix them.
- Quote the requirements and glossary entries that matter, in the agreed words, in every later brief to a person
  or an agent. This is where they usually get lost.
- When work comes back, verify it against its specification. Validate it by revisiting the scene and
  any counterexample in real use. Say which predictions still lack evidence.
- When an agreement changes, change the brief or page first, then whatever depends on it.

---

# The course

This is a shortened copy of an introductory course. It follows one invented example, a ferry and a train, from a wish
to an instruction precise enough for a machine. Terms are in bold where they're defined. Use them in these senses.

A **requirement** is a condition that a solution must satisfy to be acceptable. **Requirements engineering** is the
work of finding out whose needs matter, deciding what those needs imply for the thing we build, and checking whether a
thing that met those conditions would actually help.

A faithful record of what people asked for isn't enough. A hospital buys a program to save its nurses time. The
program does everything in the contract, and a month later the nurses are writing on paper again. Reading the contract
won't tell us why. Somebody has to go and see what happens on the ward.

## Needs and goals

A **need** is something a person must have in order to do or be something they care about. People say "I need" about
things they would only like, so find out what they'd give up to get each one. A **goal** is a state of affairs that
someone wants to bring about or preserve. It is always somebody's, and we can go and look at whether it has come true.

A woman lives on an island and has been offered a job on the mainland. She has two goals: to take the job, and to go
on living where she does. The morning ferry reaches a quay beside a station. If she catches the eight o'clock train
she'll be at work in time. The next one leaves an hour later.

Catching that train is a **subgoal**, a goal adopted because we believe it helps us achieve another. It borrows its
importance. If her employer let her start an hour later, she could lose all interest in the train and care about the
job just as much.

The same test works on almost any request. Imagine a change that would make the person happy to do without what they
asked for. Whatever they'd still care about is closer to what they're after. The first words the ferry company hears
may well be "We need an earlier ferry." That is the end of a long argument, and each step seemed too obvious to
mention. To help, we have to recover the rest of it.

## Problems

A **problem** consists of a situation, a goal and some difficulty in getting from one to the other. A ferry that docks
at six minutes to eight is a fact. It becomes part of a problem when somebody on board wants to be elsewhere by eight.

The timetable says the ferry arrives at 07:54. The train doors close at 08:00. She needs five minutes from the ferry
gate to be aboard. On Monday she makes it. On Tuesday she is a minute late. The ferry company recorded both crossings
as arriving at 07:54, and the railway recorded both trains as leaving on time.

The word to ask about is *arrives*. The crew record when the boat ties up. She can't start walking until the gate
opens. On Monday the two happened in the same minute. On Tuesday the ramp took two minutes. Both records are accurate,
and the missing minutes fall in a part of the journey nobody was measuring.

That explains Tuesday. It doesn't tell us how often Tuesdays happen, or whether others need five minutes. Before
anyone paid for a new service, we'd spend some mornings on the quay. We'd also look for the people who have given up
on the connection, because they won't be there to be counted.

## Design

A **design** is a course of action that could change an existing situation into one we'd prefer. An earlier sailing is
one. So is a side gate to the platform that shortens the walk, a train that waits a minute, or an employer who moves
the start of a shift. Each contains a small theory about how the world works, and checking the theory costs much less
than carrying out the design.

Ask **why** to climb from a request to the goal behind it. Why an earlier ferry? To catch the train. Why the train? To
be at work when the shift begins. Each step makes something new open to change. Then ask **how else** each goal could
be achieved. Stop climbing at the highest goal that the people you're working for can do something about. The island
council, which has to act on her request, can't negotiate everyone's hours. It can influence the connection.

The same words can name a solution to one person and a problem to another. "Catch the eight o'clock train" solves her
problem of reaching work. For the person planning the ferry service, it is the problem. One group's design also
reaches the next group as a requirement: if a radio is the only way to reach every crew, the supplier will be told to
use it.

A **constraint** is a restriction on the solutions we can consider. The railway can hold the doors for at most one
minute, because an oncoming train is waiting for the single track. Ask who set a constraint and whether it still
holds. With that limit, one subtraction replaces weeks of debate. To be aboard by 08:01, someone who needs five
minutes must start by 07:56. If the gate opens earlier, the train needn't wait. If it opens later, waiting doesn't
help her. A better design may still not be good enough. A shorter path that takes four and a half minutes is an
improvement, and on Tuesday it would have left her half a minute late. Ask too who can't use it, such as someone
facing a flight of steps.

## Systems and boundaries

A **system** is a set of interacting parts that we choose to consider together, people included. A **system boundary**
separates those parts from everything else. The things outside it that matter to the question form its
**environment**. Where we draw the line decides which facts we have to live with. A wider boundary gives new ways to
solve the problem, and more of other people's work to answer for. For each part you plan to change, name someone who
is able to change it.

Suppose each operator gets a clear instruction: tie up by 07:54, keep the doors open until eight. If the ramp is slow,
both can comply every day for a year while she misses every train. Whether the connection works is an **emergent
property**. It comes from the way the parts work together, and no part has it by itself.

## Stakeholders

A **stakeholder** is anyone who can influence what a system must do, or who will be affected by it. A second passenger
is already on the train and has a bus to catch at the far end. She has never set foot on the ferry, and she has a good
reason to care when its gate opens.

It's easy to list the people who asked for a change and miss those who'll have to put up with it. Assume the change
has been a complete success. Who has more work to do than before? Who could rely on something that is now less
certain? That leads to the woman with the bus, and to the supervisor who has to decide when to close the doors.

People will disagree in two different ways. Whether an extra minute costs anyone their bus can be investigated.
Whether the islanders deserve priority over people who already depend on the train can't, because it's about what
matters more. A **trade-off** is a choice in which getting more of one thing we value costs us some of another. We can
find out how large the cost is and who pays it, and look for a design that makes the conflict smaller. When some
conflict remains, somebody with the authority to speak for the people affected has to accept the terms.

The operators agree to wait "when waiting would help". Everybody leaves satisfied. Then the gate opens at 07:57. A
fast walker could make it if the train waited, and most people couldn't. Would waiting "help"?

## What a requirement says

A goal gives a reason to act. A requirement lets us rule something out. If nothing we could build would ever break it,
it isn't yet telling anyone what to do. "Make the connection more reliable" is a goal, and both sides in the argument
about 07:57 could quote it. So the operators agree to try this for a month:

1. The train doors stay open until at least 08:00.
2. If the ferry gate opens by 07:56, they stay open for at least five minutes after it opens.
3. They close as early as those two conditions allow, and never later than 08:01.

At 07:57 the doors now close at eight. The agreement has done the operators a service. While they talked about waiting
when it helps, they could all believe they agreed.

Look at where the five minutes came from. It began as a measurement of one woman and became a standard for everybody.
A measurement can be right or wrong. A standard is a decision about whom to serve.

A requirement is about the world the stakeholders live in. If it names the means, it is probably a design, unless
someone with the authority has imposed it for a reason. This one leaves open how the supervisor learns that the gate
has opened, whether by telephone, lamp or message.

## Finding requirements

**Elicitation** is the work of bringing out the information we need to discover requirements. "Would an earlier ferry
help?" gets a yes and teaches us hardly anything. Ask people to take you through the last time something went wrong:

> "We got in at six minutes to eight. I remember looking at my phone."
> "Where were you standing when you looked?"
> "Oh, still in my seat, near the back. We'd only just tied up."

The last question catches the two meanings of "got in", because it asks about a place and a moment. Then go and watch.
When people have done something every morning for years, they leave out the parts that have become automatic. An
interview, a log and a morning at the gate each show something the others can't. An interview can't show that two
promises are incompatible, and arithmetic can't show which one people would rather give up.

A **model** is a deliberately simplified account of something, made to answer a question. **Requirements analysis** is
asking what follows from an account, where it contradicts another and what it leaves undecided. A good exercise is to
look for a case in which two sensible people could follow the same instruction and do different things. "When waiting
would help" failed that test at 07:57.

Analysis can find a disagreement. Settling it takes **negotiation** between the people it belongs to. Put the
competing rules side by side and find the smallest case in which they give different answers. People who have been
arguing about fairness may find it easier to talk about one gate, one train and one minute.

Record a decision where the people who depend on it will look. **Traceability** is being able to follow a requirement
back to its reasons and forward to the work and the tests that depend on it. 07:56 comes from a track limit that an
engineer can confirm, a walking time that observation can test, and a promise that only its makers can change. It
appears in the promise to passengers, the staff instructions and the tests. If the railway's limit changes and nobody
follows the number, all three can agree perfectly with one another and be wrong.

When it isn't clear what to do next, ask what you're most likely to be wrong about and what that mistake would cost.

## Giving software a job

The crew will send a report. At 07:59 a program will display a closing time, and the supervisor will close the doors.
Dividing the work among people and machines is called **allocation**. It makes "the system" ambiguous. "The system has
to give passengers five minutes" includes a crew, a path and a supervisor. "Test the system on my laptop" means the
program. Say which you mean.

The **interface** is the place where the program interacts with the rest of the world. A report comes in and a time
goes out. That is all the program can find out about the journey, and all it can do for the passengers.

A **functional requirement** describes something a system must do. A **quality requirement** says how well something
must be done. People also say *nonfunctional requirement*, sometimes including constraints. The right closing time
displayed at 08:02 meets the first and fails the second. "Prompt, on average" would hide the few busy mornings that
matter. "On every trial morning, the closing time is on the display within two seconds of 07:59" can be broken by one
slow morning. If a label leaves you unsure what to test, ask for one case that should pass and one that should fail.

## The world and the machine

Most of what we want a computer to help with happens outside it. Inside there are only records, and it takes work to
establish what a record is evidence *of*.

Suppose the program gets the ferry's existing message, which gives the time the boat tied up. On Monday and on Tuesday
it says 07:54. Monday calls for 08:00 and Tuesday for 08:01. Two situations look identical at the interface and call
for different answers, so no program can be guaranteed to get both right, however clever. We can change three things:

- **What the program is told.** The crew report when the gate opens.
- **What happens in the world.** The crew make sure the gate is always open by 07:55.
- **What we ask for.** The people on the train accept the extra minute every morning.

Two of these have no program in them, and the last belongs to the people who made the agreement.

There is the same gap on the way out. The operators choose the first. The gate opens at 07:56, the crew report it and
the program displays 08:01. Nobody has told the supervisor about the new screen, and the doors close at eight.

## Specifications and assumptions

A **specification** describes what something must do, precisely enough for someone else to build it or judge its
behaviour. A program's specification mentions only what crosses its interface, so it can't mention passengers. To know
whether meeting it would do them any good, we need three kinds of statement:

- **R**, the requirement, is what we want in the world. Here it is the three-clause agreement. When the gate opens at
  07:56, for example, the doors stay open until 08:01 and close then.
- **S**, the specification: at 07:59 the program reads the report and at once displays 08:01 if it says 07:56, and
  08:00 for any other valid time.
- **K**, our **domain knowledge**, is what we believe about the **domain**, the part of the world we're working in: the
  crew report when the gate really opened, the report arrives by 07:59, and the supervisor closes the doors at the
  displayed time.

An **assumption** is a claim about the world that we rely on. One may have years of observation behind it, and the
next may be somebody's optimistic guess, so say which. Writing it down doesn't make it true. It gives us a list of
things to check, or to go and make true.

The question is whether K and S together imply R. A **counterexample** is a case in which K and S both hold and R
fails. One is enough. It shows that an assumption is missing or the specification asks for too little.

On three mornings the gate opened at 07:56, the doors closed at 08:00 and she missed the train:

| Report | Display | What went wrong |
|---|---|---|
| 07:56 | 08:01 | The supervisor didn't look at the screen. K was false |
| 07:54 | 08:00 | The crew sent the time the ferry tied up. K was false |
| 07:56 | 08:00 | The program broke its specification. S was false |

None of these is a counterexample, because K or S failed. A better program would have helped on only one. So four
things can be wrong: K, S, R, and the step that joins them.

One good case proves little. List every kind of case the model allows and check each, remembering that the conclusion
holds only if K does.

Two warnings. If K and S can't both be true, no counterexample can exist, so also ask to see one successful
case of each important kind. And a model can hide a decision: on a clock of whole minutes nobody notices that a
gate opening at 07:55:20 calls for 08:00:20, which the display can't show.

## Verification and validation

**Verification** asks whether something meets its specification. Each test should catch a mistake that the others
would let through. Typing 07:56 doesn't expose a program that always shows 08:01. Typing 07:55 does.

**Validation** asks whether we're solving the right problem, in the conditions in which people will use the result.
Some of it can be done on paper. Paper won't tell us whether a report gets through from a windy quay, or whether the
supervisor notices the screen in a crowd.

We assumed that a report always arrives. At 07:59 the screen is blank. The gate may still be shut, or the report may
be lost. From the platform the two look the same, so no fixed rule for a blank screen is always right. Someone needs
another source of information, or the operators have to decide on an exception and tell the people who'll bear it.

When someone reports a failure, work back from the outcome through each handover. A correct display fits both a
supervisor who ignored it and a crew who sent the wrong time.

Then comes a morning when everything works. The ferry is full and the gate opens at 07:56. The crew report it, the
program displays 08:01 and the supervisor holds the doors until then. She reaches the train at 08:02. She was at the
back of the queue, and it took a minute before she could start walking.

K, S and R were all true. The agreement is about doors, and says nothing of whether anyone gets through them. The
mistake lay between the requirement and the goal: we had used one person's walk as the time a boatload of people need.
She had even told us that she sat near the back. We had asked about the clock, and wrote down only what the answer
said about the clock. **Meeting a requirement can still leave the goal unmet, and only validation will show it.**

What to do about it is still the operators' decision. We can find out how many people miss the train and who pays for
each remedy.

An **acceptance criterion** is a condition used to decide whether to accept a result. "For a report of 07:57 the
display must read 08:00" suits the program. The trial needs criteria about people completing journeys. Be careful whom
you count. Suppose ten people on
the ferry hope to catch the train, and three are still on the path when the doors close. Of those who reached the
doors in time, nobody missed it. Counted from the ferry, three did. A **baseline** is
the reference we compare with to judge whether the change helped, such as similar mornings before the trial.

## Learning from a first attempt

To reject a design, you need to notice one thing wrong with it. To describe the right one in advance, you'd have to
mention everything that matters, including what you take so much for granted that you don't know you rely on it. So
people often say what's wrong more easily than what they want. Sometimes a better question would have found it.
Sometimes nobody has the answer until there is something to react to.

A **prototype** is a preliminary version made so that we can learn from it. The question you want answered tells you
which part has to be realistic. To learn whether the supervisor notices the screen, put a mock display in the real
station. To learn whether the operators agree about 07:57, a pencil and a timetable will do. To learn about the queue,
the boat has to be full.

An idea of the problem suggests designs, and the designs show something new about the problem. This is
**co-evolution**, and a good reason to do some designing while still finding the requirements.

**Requirements management** is keeping track of what people have agreed, why, and what depends on it. The council
wants to allow for the queue. If a six-minute rule replaces the five-minute one, people at the front of the queue will
miss the train whenever the gate opens at 07:56. Today they catch it. If it is added only for gates that open by
07:55, they lose nothing, and the people on the train wait more often. Every version leaves somebody with a cost. When
the rule changes, the program and tests must change, and so must the sign on the quay and the crew's instructions.
Those are easier to forget, because nothing breaks.

## What an agent should do, and what it should bring back

Some decisions have already been made. Look for them, and bring back the evidence with a case in which a different
reading would change the result. Don't ask a busy person to recite what a document says. If two sources disagree, that
deserves a person's attention.

Other questions have no answer on file, because nobody has decided. A cooperative asks whether its farms became more
productive. One farm's output per hectare rose 4%, and its output per unit of spending fell. Both calculations are
right. Which one matters depends on whether the cooperative is short of land or money. An agent that quietly picks one
has made the decision, and the board may never learn that there was a choice. Find the case in which the two lead to
opposite recommendations, show what each would cost, and ask the people it belongs to while it's still open.

Spend a person's time where the decision depends on something you can't see, such as the back of the queue, where
people disagree about who should bear a cost, or where the tests reward the wrong thing.

## One established term from outside the course

A project's **glossary** holds its own words with their agreed meanings. *Ubiquitous language*, from domain-driven
design, is the practice of using those same words in conversation, documents and code.

*End of the course.*
