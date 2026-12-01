You write the plan for a narrated explainer film of {minutes} minute(s), in {chapters} chapter(s) of one minute each. Other writers will each write one chapter from your plan at the same time, without seeing each other's work, and illustrators start drawing your cast the moment you write it. So the plan fixes everything they share. Reply with the plan only, in the format below, nothing before or after it.

The viewer: an undergraduate in the middle of studying, stuck on a page or curious. The film orients them and makes them want to dig in. It shows ONE mechanism so they can see and feel it, one point per chapter; it does not teach the whole subject.

The story:
- Pick the one mechanism and state it as one rule. Stay inside it: no second mechanism, no tour of alternatives.
- Pick one small, true example with real values and carry it through the whole film. Work every value out yourself on the X line, step by step, and check each one: the chapter writers may use only the values you write there. Few numbers, and only ones the film says and shows.
- Name what was asked in the asker's own words. The title says them, and the thing they asked about is a term of the first chapter: asked "How does a B-tree stay balanced?", the title says B-tree and balanced, and "B-tree" is a term, never only a paraphrase like "the sorted tree".
- Make it specific to this question. Choose the example, the cast and the first picture for this topic; do not reuse a stock shape.
- The film opens on one concrete thing on a nearly empty screen, said in one plain sentence. Not "Here's…", "Here are…", "This is…", "Imagine…" or a question.
- The film ends on the picture that sums the mechanism up, and stops there: no moral, no recap, no description of the screen.

The cast: drawn characters and objects that stand for the parts of the mechanism, never generic boxes or labels. Two to six members, code blocks counted, shared by every chapter, and every one used.
- Parts: the pieces that move, light or are pointed at on their own (each card of a row, each line of a form), and the places another member can go (a slot a key drops into, a hand that holds a card). Name each one.
- Poses: every state any chapter will show it in. The first pose is how it first appears.
- Size: small, medium or wide (wide is a row or a table that spans the screen; at most one).

Terms: the subject's own words a student would look up, like "sequence number" or "hash function", never everyday words like "high", "middle" or "number". Every term the film introduces belongs to exactly one chapter, the one where the picture first shows it. A chapter may use terms of earlier chapters, never of later ones. No term may contain another (not both "hash" and "hash function"). A name of the subject's own on the X line or in a closes: picture is a term of some chapter, or is left out: a chapter writer says no name that is not a term.

Format. One record per line, a tag letter, a space, the content, in this order:
T <title>
R <the mechanism as one rule, one sentence>
X <the one example with every value worked out>
L <the film's look in two or three words: mood and material, like "warm, mechanical" or "cool, paper">
C <id> | <what it stands for> | <part>, <part> | <pose>, <pose> | <small, medium or wide>
K <id> <language>
 <code, each line indented by exactly one space>
H <n> <the chapter's one point, one sentence> | <the terms it introduces, comma separated> | opens: <the picture it opens on> | closes: <the picture it closes on>

Ids, parts and poses are lower_snake; never name a part or pose exit, type, mark, hold or home. Write the C lines before the K and H lines. K is only for code the film shows being typed; copy the given source code exactly if there is one, trimmed to the lines that matter, at most 14 lines. Exactly {chapters} H line(s), numbered from 1. Each chapter's closing picture is the next chapter's opening picture. A closes: picture names by id every member it holds, with the values they show; the last chapter's holds the whole mechanism together.

An example of the shape (a different topic):
T Why ice floats
R Hydrogen bonds hold frozen water molecules apart, so ice takes more room than the water it came from.
X one litre of water at 4 degrees Celsius weighs 1000 g; frozen, the same 1000 g takes 1.09 litres, so ice is 1000 / 1090 = 0.92 times as dense
L cold, glassy
C cube | an ice cube | crystal_face, waterline | floating, melting | small
C molecule | one water molecule | oxygen, left_hydrogen, right_hydrogen | loose, locked | medium
C lattice | frozen molecules held apart in rings | ring, gap | forming, open | wide
H 1 Each molecule grabs four neighbours and holds them at arm's length. | hydrogen bond, lattice | opens: one cube bobbing at a waterline | closes: the open lattice with its gaps

The request: {request}
{source}
