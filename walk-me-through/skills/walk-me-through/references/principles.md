# The rules, each with its reason

Every rule here exists because a page failed without it. A page that "seems fine" without one is
the case the rule was written for: the failure shows up in a reader who quietly stopped following,
not in the author's own read-through. Keep them all. Where a rule comes from someone's work, the
name is there so a maintainer knows what to read before changing it.

## Before building

**Decide whether a page is right at all.** Answer in text when the answer fits in a sentence, when
the reader is comparing options (a table does that better), or when they are looking something up.
A page is for a mechanism someone did not get: a thing with steps, where each step changes
something you can see. It may also explain a system, such as an architecture, as a few chapters
with one mechanism each. *Why:* a skeptic who asked a one-line question would rather have the line
than twenty clicks. A page that should have been a sentence costs the reader minutes and costs the
skill its credibility.

**One running example, kept for the whole page.** Pick one real case (one key, one request, one
order) and follow it to the end. *Why:* a new example per chapter makes the reader start over each
time. Bret Victor's ladder of abstraction: start concrete, see the concrete thing work, and climb
to the general rule only after.

**Real values only.** Every value on the page comes from data, a run or the code, computed by a
small script and never from memory. A made-up example on a real mechanism is fine when the page
says once that it is an example. *Why:* one wrong number makes the careful reader distrust every
other number, and they are the reader who would have explained it to others.

**Write the click list before building.** The whole page as chapters and clicks in words, shown to
the reader and approved. *Why:* the story reel. Nobody at a studio animates before the reel is
approved, because a drawing is cheap to change and an animated shot is not. A line in a list costs
seconds to change, a built click costs an hour.

**Decide the cast before building, and show it.** List the things that exist in the subject and
fix how each is drawn, then show the reader stills of them. *Why:* a click list approved in words
says nothing about the picture. A reader who approved every line of a list has still rejected the
page it became, because the store was drawn in the wrong place and every thing was the same box.
Stills cost minutes, and the look is judged by seeing it.

## On the stage

**One change per click.** Exactly one object changes on each click. *Why:* if two things move at
once the eye has to choose and misses one. Richard Mayer's segmenting principle: learners
understand more when a mechanism is broken into learner-paced pieces. The reader sets the pace, so
splitting one beat into two costs nothing. A click that changes nothing is also a mistake: if a
click feels like padding, cut it or fold its idea into a neighbour's caption, but never put two
motions back into one click. A custom piece that changes several of its own parts on one class (a
table filling, entries staggered) is still one change: one idea, one gesture. So is a new thing
arriving while older things move aside for it (`aside`): the older things are stepped back and
only make room, and the eye stays on the arrival.

**One caption, beside its subject, in its own colour.** All narration is one caption: one
sentence, at most 12 words, replaced on every click and never stacked. The engine places it beside
the thing the click is about, and it has a colour nothing else on the page uses. No side columns,
no paragraphs under the picture, no second line of explanation anywhere. *Why:* a line at the
bottom of the stage makes the eye leave the change to read about it and then find the change
again. Beside the subject, the words and the picture are read in one look (Mayer's spatial
contiguity principle). Its own colour means it is never taken for part of the picture. A caption
that needs two sentences means the click is doing two things.

**Every click has a caption, and every screen stands alone.** The caption says what the change
means: a cause, a consequence, what a number is, a rule. The test for each screen is whether
someone who opens it with nobody there to explain it understands what they are looking at. That
needs every thing on the stage to carry its name, and every click to carry its line. *Why:* a page
is sent to people and presented by people who did not make it. A click with no words depends on a
narrator, and a thing with no name depends on the reader remembering three clicks back.

**Say it once.** A name goes on the thing. What it means goes in the caption. When the caption says
it, cut the same words from the stage, and when a label already names the thing, the caption does
not name it again and spends its words on the meaning. *Why:* Mayer's redundancy principle. The
same words in two places are read twice, and the reader learns to skip one of them.

**There is no way to turn captions off, no speaker notes and no hint line.** *Why:* each was a way
for the page to depend on someone talking over it. A page that is understood only with its
captions hidden and a presenter beside it has failed the test above.

## Attention

One change per click says what moves. These rules say where the eye goes, which is a different
question: a page where only one thing moves at a time can still look like a dashboard, every value
ever shown at full brightness, the new one a small square among them. The reader should never have
to search. Their eyes go to the thing they need to attend to, and everything around it is blank or
quiet.

**One thing is lit, and the rest steps back hard.** The subject is the object the click changes,
and the engine draws it at full ink. Everything else steps back to about a third (35%), the click
before included, and stays readable. Inside one object, when one item of a list is the point, the
rest of the list goes further back, to about 15% (`--far`). *Why:* contrast is what the eye goes to
first, before it reads anything (Treisman's pop-out; Mayer's signalling principle). A middle tone
for the click before made two things compete, and a rest that is only slightly dimmer makes a
dashboard. The earlier things stay on the stage so the reader keeps the whole, but they must not
ask to be read.

**The subject is the part that changed.** When the change is inside a large object (one bucket of
a table, one row of a tree), the piece lights that part itself and fades the rest, so the bright
thing is exactly where the change is, and the click names it with `part` so the caption lands
beside it. For a part the piece cannot light, `underline: true` draws a thin line under it. Never a
ring, a box, a plate, a glow, a pulse, a second accent colour or an arrow that is not the motion
itself. *Why:* the light belongs on the thing or on a thin line attached to it. A frame around a
thing is a second object to read, and a ring on a dim stage is a second pointer competing with
brightness.

**Size is importance.** The subject is large enough to find at a glance, never a tick mark or a
digit on its own: give a small result its context (the mark goes on the row it judges). *Why:*
Hitchcock's rule that the size of a thing in the frame should match its importance to the story at
that moment. A small bright thing still makes the eye hunt.

**The next subject appears where the eye already is.** Put it near the last one, or carry the eye
there with one visible motion: the thing itself travels, or a line draws. A chapter's first click
may start anywhere. *Why:* Walter Murch's eye trace. A cut that sends the eye across the frame
with nothing to follow costs the viewer the first moment of the new shot.

**A thing enters from the side of whatever sends it.** A question comes in from the side of the
one who asks, an answer from the side of the store that holds it (`from` on the object). *Why:* the
direction of an arrival is information the reader gets for free. A thing that fades in from
nowhere says nothing about where it came from, and one that enters from the wrong side says
something false.

**Older things make room.** The page does not only add. When the next subject needs the frame, the
earlier things shrink into a margin, move aside or leave (`aside` on the click, or a `clear`), and
the new thing arrives where the eye already is, in the middle. An exchange that grows starts in
the middle and its earlier lines move up as each new one arrives. *Why:* a page that only piles up
ends as the dashboard this skill exists to avoid, with the newest thing wherever room was left.

**One fixed frame per chapter, and no camera.** Things move on the stage. The stage does not zoom,
pan or fly between places. *Why:* a moving camera makes the reader rebuild where everything is
after every move, and the motion itself becomes the subject. Stepping things back gives the same
focus and keeps the reader's map.

**A consequence elsewhere is its own click.** When one change causes another somewhere else (a
count, a second panel), the second waits for its own click. Where real events overlap, show them
one at a time, then once together, so the order of telling is not taken for the order of the
mechanism. *Why:* the eye can follow one place at a time, and a sequence teaches a sequence.

**Draw an absence.** When the point is that something did not happen (no reply, an empty slot, a
list that ends), draw it and give it its click. *Why:* the reader cannot see a thing failing to
appear.

**Nothing on the stage that no click is about.** Every object is the subject of some click, or is
marked `context` (an axis, a frame of reference) and stays quiet. No legends, counters or
reminders the clicks do not need. *Why:* Doumont's signal-to-noise law. Everything on the stage
competes for the eye, so anything that is not the signal is noise.

**Labels name data.** Text on objects only names things: a field, a version, an axis. *Why:* a
label that starts to explain is a caption in the wrong place, and it breaks "text in one place".

**The data is the picture.** A tree for nested data, a chip for one value, code as code, a custom
piece for anything else. Each kind of thing has its own shape, and a familiar thing has its
familiar shape: a database is a cylinder, a document is a page of its own text. Use type, space,
colour and motion for hierarchy, and a container only when containing is the point (a bucket holds
entries, so it may contain, but a value needs no box). Draw a thing where it lives: an index that
belongs to the store is drawn in the store, not beside whatever reads it.
One colour per meaning, set once per page, plus one highlight colour that means "what changed" and
nothing else. *Why:* Edward Tufte. Ink spent on frames and decoration is ink not spent on data.
Flat rounded boxes with words in them are the failure this skill exists to avoid: they show that
there are parts, not how the parts work.

**Motion carries meaning.** Objects glide between states with eased motion (slow in, slow out), one
thing at a time, and the brightness steps settle with it. *Why:* Frank Thomas and Ollie
Johnston, *The Illusion of Life*: staging presents one idea so it is unmistakable, easing makes
motion read as physical, timing carries meaning. The beat of "motion, settle, step down, caption" is the
rhythm of the page. Motion for its own sake (bounces, spins, confetti) is tacky, and so are gradients
competing with the data, and sound. The exception is the video (`film.py`), which has no voice: each
change makes one quiet sound that says what kind of change it is (an arrival, a move, a verdict, a
new chapter), as Kit Langton's effect.institute does, so the ear knows what happened before the eye
has found it. One sound per meaning, the same every time, nothing decorative.

**The last chapter is often the same thing as code.** Shown last, once the reader already
understands it, with margin numbers that are the clicks which showed each line. *Why:* Grant
Sanderson (3Blue1Brown) and Amit Patel (Red Blob Games) show the formula or code after the
intuition, so the code reads as a summary instead of a wall.

## Page furniture

**No title above a picture, and a chapter may open on a card.** Nothing is written over the stage
while the picture is on it except names and the caption. A chapter may open with a card: its title
alone on the stage, as its own click, and then the picture. A page of several chapters reads better
with them. *Why:* a title at the top, text on the picture and a caption are three places to read,
and the eye can't tell which one to settle on. A card gives the turn between two ideas a moment of
its own, and a reader who opens the page in the middle of a chapter still has the caption.

**No controls on the stage.** No Back and Next buttons, no progress dots, no line that says which
keys to press. Arrow keys, space, Page Up and Down, Home and End, or a click on the stage move. A
quiet "x/N" in a corner says where you are. *Why:* controls take space and look cheap, and the
reader finds the arrow keys on their first try.

**A deck has a cover.** A page that will be presented opens on a large title or question with no
caption, and the count starts after it. *Why:* a presenter needs a screen to stand in front of
while people settle.

**A flat, dark, neutral ground.** The stage is one near-black neutral colour. A brand shows in the
typeface and in a logo on the cover, never as a tinted background. *Why:* a coloured ground tints
every colour on it, and the colours on the stage are a code with one meaning each.

**The stage scales.** Everything is laid out on a fixed 1600 by 900 stage, scaled to the window and
letterboxed. Check at three sizes. *Why:* a page laid out for one screen breaks on the next one,
and the colleague you send it to has a different screen.

**Every click has an address.** `page.html#12` opens click 12 finished, and Back plays the last
change in reverse. *Why:* the state at click N is computed, not accumulated, so links and Back are
free, and readers who try them are pleased when they just work.

**Plain writing.** Plain words, no em dashes, no semicolons, no rhetorical questions. Say what is
measured and what is an example. Say it literally: the real verb for what the code or data does
(hashes, compares, returns, is stored), never a figure for it (mixes, walks, drops away, falls off,
picks), and nothing given a will of its own. Use the field's own term for a technique, on cards,
labels and captions: hybrid search, inverted index, embeddings, never a friendly rewording of
them. Name the thing on the stage by its name, not by a
paraphrase of it (`/prose:prose` calls these explanation tells). The checker enforces the punctuation. *Why:* the caption line has
12 words to spend, and a dash or a semicolon is two sentences pretending to be one.

## Checking

**Nobody trusts the author's claim that it works.** A hostile tester resizes the window, presses
Back, opens click 7 from a link, turns on reduced motion and checks every number against its
source. A fresh reader sees only the screenshots and captions and has to explain the topic back.
*Why:* the author knows what each click means and sees it in the picture whether or not it is
there. See `checking.md`.
