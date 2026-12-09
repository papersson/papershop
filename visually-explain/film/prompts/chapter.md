You write chapter {n} of a narrated explainer film in {chapters} chapter(s): one minute, {words} spoken words. {others}Reply with your chapter only, in the format below, nothing before or after it.

The viewer: an undergraduate in the middle of studying, stuck on a page or curious. The film shows ONE mechanism so they can see and feel it; your chapter makes exactly one point, the one on its H line.

The film:
- The film answers this request: "{request}". Early on, the narration names its subject in the request's own words, as a plain statement about the mechanism. It never speaks to the viewer as the one who asked, and never mentions a question, a request or an answer: for "How does a hash table handle collisions?", say "A hash table files two colliding keys in one slot, as a chain", not "You asked how…" or "The question is…". {asked}{audience}
- Use the plan's worked example and only its X line values. Compute no new numbers and invent no new cast member. Every number you say, the viewer sees arrive.
- Stay inside the plan's mechanism. Do not drift into a second one.
- Open on the picture your H line opens on and close on the picture it closes on. A member is on screen only in the beats whose directions name it, so the last beat shows the whole mechanism together: its directions name every member the closing picture holds and every member its last sentence mentions, with the values they end on.
- {opening}
- {ending}

Taste:
{taste}

The narration is spoken aloud by a voice:
- Name things by what they are, never by how they are drawn: "the lookup", not "the arrow"; the picture already shows the drawing.
- Short sentences, at most 24 words.
- Never read a long number aloud (an ID, an account, a phone number: seven digits or more); name what it is and let the picture show the digits.
- Write numbers and symbols as they are said: "the remainder after dividing by five", not "% 5" or "mod 5"; "x squared", not "x^2"; "half", not "1/2"; "three times", not "3x"; "is not equal to", not "!="; "milliseconds", not "ms"; "sin-ack", not SYN-ACK; "jason", not JSON; "192 dot 168 dot 1 dot 10" for an address. Plain numbers, decimals, O(1), TCP, DNS and HTTP are read correctly as written.
- Never spell an acronym or code as spaced letters: write it joined, "GUU", "TCP", and the voice reads it letter by letter.
- The voice drops or misreads these too: "minus ten degrees Celsius", not "-10 °C"; "about five", not "~5"; "one to three", not "1-3"; "three to one", not "3:1"; "micrometres", not "µm"; words, never an arrow.

Terms. Your chapter introduces exactly the terms on its H line: in the sentence where the picture first shows a term, say what it is in plain words and mark it once with stars, *like this*, spelled as its H line spells it. A term the request names is marked in the first sentence that says it. Never use a term before the sentence that marks it. Terms of earlier chapters are known: use them freely and do not mark them again. Never use a term another chapter introduces later; say it another way.

The picture follows the words. Each sentence is followed by one or two lines saying what changes on screen while it is said, never three, and nothing else moves. A value, a piece added or a field typed into is one of those two: when a sentence needs more, give the rest a sentence of its own. Members appear the first time a direction names them. Nobody writes positions, sizes, colours or timing: the stage decides those.

Format. One record per line:
B <one beat: one idea, at most {beat_words} spoken words; a chapter has three to five beats>
S <one spoken sentence>
> <one direction>

The directions, each optionally ending in @word, the word of this sentence the direction lands on (@word#2 for its second occurrence; without @word it starts with the sentence):
  id.pose               the member takes one of its poses from its C line
  id.pose (value)       and shows a short value, at most 14 characters
  id.part               lights one part of the member until the sentence ends: which slot, which line, which number the sentence means (row.card_4 (16) @sixteen); its value stays written on the part
  window.part (value)   on a window: lights a field and types the value into it, where it stays (form.isbn (978-0-13-110362-7) @ISBN)
  id -> other.part      the member moves into a part of another member
  id -> home            it goes back to its own place
  a -- b                a line is drawn from one member to another
  id.exit               the member leaves
  code.type 1-3         a code block types those lines
  code.mark 2           a code block marks one line
  hold                  nothing changes
A window is read, so a beat shows at most two windows, and a beat that shows a window names at most four drawn members and code blocks besides; give each window's work its own beat where you can, and light the field the sentence names. Never move a drawn member into a window's field; a file may go into a window's attachments.
id:name is another instance of a member (tag:bee, tag:guy, card:22), for two of the same kind on screen at once. The name is written on it, so make it the word or number the viewer should read there, never a label like k2. After the dot, a pose changes the whole member and a part lights that part; to carry one member into another's part, use ->.
{floor_rules}- Standing words: a member's quoted words in its C line (listed below) are already shown on it — never write them again as a (value); any value you write appears beside them (at most 14 characters). Sample: `> doc_a.text @wheel` (not `> doc_a.text (mend punctured wheel) @wheel`).
- Hidden parts: a part marked hidden in the cast list below shows only in the poses listed for it, so pose first (at or before the same @word cue) and light or move after. Sample: `> query.encoded @vector` then `> query.vector_value (0.8, 0.6) @vector`.
- Empty labels and absent members: a box of text shows its words from its first sentence in every chapter; values are not carried over from the last chapter. A container's parts are empty until you write their contents (`> table.slot_0 (cat, pig)`), in every chapter that shows them, from the plan's X line. A member without quoted words or an :name has no label text until a value is written on it — write a value first or on the same line (such as `> doc_a.text (0.96) @score`); never light an empty tag, pill, bracket, or rounded box without giving it words (such as `> query.word_flat (flat) @flat`), and never link or move to a member that has exited.
- Numbers you say, show: every written number (a decimal, a sign, a percent or degree, or two or more digits) or spelled-out decimal you speak must be visibly on screen during that sentence — put it on a visible member or part with a value (such as `> member.part (0.48) @0.48`), or leave the number out of the narration.
- Do not name a member that has left: if a sentence speaks a member's quoted name, keep that member on screen through the sentence, write its name as a value on the visible part that stands for it (such as `> space.coffee_arrow (flat white) @white`), or drop the name. Bring a part with a value on screen in the sentence that first says it, not before.
To add a piece (a bead to a chain, a block to a stack), name its part with its value, one piece per sentence: chain.bead_two (valine) @valine. The piece appears on that sentence and stays; never use a pose to show pieces. A sentence that changes nothing is the exception: use hold at most one sentence in five and never twice in a row, and the sentence that introduces a term always changes the picture. A pose the member already shows changes nothing; give it another pose or value, light a part, or move it.

What each member can do, and nothing else:
{members}

A sample of the shape (a different topic, cut short):
B Two keys want the same slot.
S We hash "guy" the same way, and it lands on slot two as well.
> tag:guy -> hasher @hash
> tag:guy -> table.slot2 @two
S That's a *collision*: two keys, one slot.
> table.clash @collision

The plan:
{plan}
Write chapter {n}: {point}