# Figures

A figure belongs where the reader would otherwise have to hold several things in their head, or picture
something they've never seen. A picture of the setting may also be there because it's lovely, and makes the
book a place to come back to. Know which of the two you're drawing.
[Compose the page](composition.md) around the passage. Page art can sit directly in the prose.
Use the guidance on labels and frames below when the reader must distinguish instructions,
results or data from the story.

The step that is hardest to follow needs the picture most, and it's usually drawn last or forgotten. If the reader must
remember who had what from a drawing two screens back, draw it again as it stands now, and crop it to the part that matters.

## Follow something through the book

Look for something that changes hands, changes meaning or goes missing. Find the sentence that
introduces it. Where could seeing it again let the reader notice a change? In a Christmas draw, once
Vera has taken the slip bearing Maj's name, nobody else can draw Maj. At the end a child studies a
slip. We see only the back. She gets to keep her secret.

Try a scene where a gesture, expression or viewpoint matters. Show it beside the words that
introduce it. For a series, use the approved drawing as a reference so people and objects stay
recognisable. Use supplied art or draw it yourself. If an image model is available and appropriate,
try it here, within the author's permissions for sharing references and spending money.

Keep exact values, labels and connections in code. You can draw one slip and let a calculation
place one copy for every possible draw. Check the facts the picture implies too. A scene showing
four people with just two presents contradicts a promise that everyone gets one.

## Show every case, or ask one question

First decide what the reader needs in sight. A register they might consult can
[open from its name](reader.md#sources-and-optional-figures). If the reader needs two
entries to work something out, show those two together in the passage. There is no quota
per section. Use the choices below for the figures that do the teaching.

Most figures in the ferry and train course once had something to press or drag. The person it was written for tried them and
said they weren't intuitive most of the time: before a control could teach anything, they had to work out what it was for. Of sixteen figures,
nine became still pictures, five became one question each, one was cut and one stayed. So take the first of these that works.

1. **Nothing.** Cut the figure if the text beside it already says the same. Some chapters need none, and a quiet chapter after a busy one is a
   relief.
2. **Every case, side by side, with nothing to press.** This is the usual answer. Two mornings one above the other, three repairs in
   three rows. If there are too many to draw, draw the two or three that differ in an interesting way.
3. **One question.** When the reader can work the answer out from what's on the page, and the wrong answers are tempting. See below.
4. **A control.** Only when there are too many cases to print and how the thing behaves between them is the lesson, such as a curve with a surprising
   bend. Put it on the thing it changes, say in words what to do and what to look for, and have it change one assumption while
   every result stays in view.

Make the still version first. What could someone notice after one action? If many cases are worth
exploring, start with a revealing pair. In the Christmas draw, changing just one name gives the
person left out a present. Show the overall result even if the reader never touches a slip.

In one study readers preferred
interactive figures and learned about the same from still ones, so liking a figure is no proof that it teaches
([study](https://onlinelibrary.wiley.com/doi/10.1111/test.12324)).

### Asking the question

    <figure class="panel"><figcaption>Where do twelve pure fifths land?</figcaption>
    <div class="question">
    <p>Each fifth multiplies the frequency by 3/2. Seven octaves multiply it by 128. <strong>Choose where the twelfth fifth lands.</strong></p>
    <ol>
    <li><div class="option">Exactly on the seventh octave</div><p class="why">128 is a power of two, and no power of three can be one.</p></li>
    <li data-right><div class="option">Above it</div><p class="why">Twelve fifths multiply it by 129.7.</p></li>
    </ol>
    <p class="sum">Something will have to give.</p>
    </div></figure>

The page turns each `option` into a button. The first choice, right or wrong, brings up every `why` and the `sum`, and marks the choice and
the right answer. An option can hold a drawing, and a `why` can sit inside it as a `<span>` when the outcome is a word or two. Leave out `data-right` when
no option works and that's the point. In a book that isn't in English add `data-words="Yes.|Not this one.|This one."` in its language.

- Give everything needed to answer above the options, and end with what to do in one bold sentence. "Choose the morning when
  waiting gets her aboard."
- Offer two to four answers of the same kind. Each wrong one is a mistake somebody would make.
- Say what happened first and name it after. "The supervisor closed at eight without looking at the screen, so K was false."
- The reader may skip it. Never hide anything the next paragraph depends on.

## What goes wrong

- **Showing one case at a time.** The reader has to remember the last one to compare.
- **A colour that changes its meaning.** Decide what the accent stands for and use it for nothing else, in any figure. If
  yellow means counted in one drawing, a yellow card elsewhere tells the reader it counts.
- **Giving away the answer.** The usual culprit is the paragraph just before the figure, which has already done the sum. The caption, the
  starting state, the contents list and the next paragraph can do it too. When the question is in the text and not in a figure, put
  the answer in `<details class="answer">`.
- **A drawing that disagrees with the story.** A queue that walks away from the train. The woman on the bus, borrowed to fill out
  a crowd she was never in. Give each person one drawing, keep directions the same throughout, and check who is in
  every picture.
- **A label that has to be decoded.** "3 at 4" makes sense to whoever drew it. "3 wasted walks, each as bad as 4 missed rides" does to
  everyone. Write the label on the thing it names. For anything technical, use the word the text uses, even when the drawing is a picture of
  something else: "deleted by 42" on a crossed-out card.
- **Leaving out who pays.** If a repair costs somebody something in the text, they're in the drawing too.
- **Making a guess look measured.** Say in the figure when a value is invented or hypothetical.
- **Words that could belong to the page.** Labels, results and captions in the same type, size and column as the text
  read like stray paragraphs. Give the figure its own typeface or size, set its words in from its edges, and make it a
  little wider than the text. `<figure class="panel">` does this with a plain tinted ground.
- **Things jumping.** When a control changes something, the figure keeps its size, so the eye can stay on one spot. Don't make a
  chosen label bolder either, since it pushes its neighbours. Answers to a question may open below it.
- **Every figure with its own habits.** The page has one look for buttons, menus, boxes to tick and sliders. Use them as they come. Use one title size and
  one text size in all figures, with one smaller size for labels. By the time the course had 38 figures its controls came in 39 variants.
- **Generic boxes and arrows.** Draw the ferry, the shelf, the row of names. Use the book's own world.

## A frame of the book's own

Cover the pictures. Can you tell where to act, where the answer appears and where the story resumes?
If the instructions or results could pass for the next paragraph, give these figures a common frame.
A timetable with several choices might need a ticket around it. A question under four portraits
can sit directly on the page if the distinction is already clear.

Take the frame from the setting of the example. List the things in that place which people already use to hold or show
information, such as what they'd carry, hang up, fill in or look through. Choose the one whose parts match what your figures
have: the contents, a title or a caption, and the controls if there are any. A course told through a woman on a ferry and a
train used a ticket, with clipped corners and the title on the stub above a tear line. A chapter set in a museum used a
glass case, with the drawing behind the glass and the caption and buttons on the base. A ticket would mean nothing in a book
about bees.

Between an object everyone knows at a glance and one whose parts fit, take the one whose parts fit. Then check it against
the story. It shouldn't contradict what happens (a clipboard, when the list is on a phone) or give away something the reader
is meant to discover later.

Look at how the real thing is made before drawing it, and keep only what makes it recognisable. Then try it where it could
fail.

- **The smallest and the tallest figure.** It has to work at any height, so build it from corners and edges.
- **The figure that already contains the object.** Tickets drawn on a ticket confuse. Choose something else, or make sure
  the frame and the drawing can't be mistaken for each other. An object that naturally holds the thing drawn is fine, such
  as cards in a glass case.
- **The edge of a phone.** A lid, a foot or anything else that sticks out needs room there. A screenshot of the figure alone
  cuts those parts off, so photograph the page around it.
- **The whole book, scrolled quickly.** It will be seen in every chapter. The lightest line that still says what it is wins.
- **Dark mode, a phone, and paper.** A warm paper can turn to mud in the dark, so choose that surface separately.

If the frame is in doubt, show two or three on the same real figure. If there's nobody to ask, choose,
and write down in the plan what you tried and why you chose it. If nothing
in the setting fits, the plain ground is better than a costume.

## Make an aside look like one

An aside is a `<details>` the reader can skip. Open, it must look different from the chapter and from the figures, and show
where it ends. Otherwise the reader can't tell which paragraph the chapter resumes with. The page sets it a little smaller,
steps it in, and draws a thin line beside it that turns back at the end. A book can use a line of its own: the ferry and
train course let the line from its contents list branch off beside the aside and rejoin where the chapter goes on. Try it
with one aside inside another, and with a figure inside. A frame that's wider than the chapter's text will cover the line, so
keep it within the aside there.

## Make it true

The values come from the script that worked out the example. It can write the drawings too: save them in `figures/` and put
`<!-- put name.svg -->` in the chapter, so a rebuilt drawing never overwrites the text. For anything that responds,
calculate every state a second way from the rules in the text and compare what is drawn, positions as well as words. Two
pieces of code sharing a wrong assumption will agree, so derive the second from the prose.

## Make it work for everyone

Use a `<figure>` with a `<figcaption>` for a diagram or question. A spot illustration can be an
`<img>` in the passage. Give it alternative text for what the reader needs from it, or `alt=""`
when the words already convey it. Use the page's own variables (`--text`, `--quiet`,
`--rule`, `--spot`, `--wash`, `--page`, `--raised`, and `--edge` round anything that can be pressed) so light and dark both work. Look at every drawing in the dark: a
figure drawn in the accent on a ground of the accent disappears there. Never let colour be the only difference.
Give a drawing an `aria-label` that says what it shows, or `aria-hidden="true"` if the text beside it already does.
Text inside an SVG shrinks on a phone, so check it at 390 pixels and restack if it falls under about 12 pixels. Some readers double the
type in their browser. Rows of fixed width then run off a phone, so let them wrap, or give the figure
`container-type:inline-size` and restack it with `@container (max-width:20rem)`.

Browsers leave out backgrounds when they print. If a colour carries meaning, add `print-color-adjust:exact` and don't let
the caption depend on it alone. With scripts off and on paper, the figure should still show one complete, sensible state. A
question shows all its answers there, and `check.py --browser` makes sure of it. Put other controls inside `<div class="live">`, which stays hidden without scripts. Buttons use `aria-pressed`, and the result
goes in an element with `role="status"`. Put the code in `figures.js`, one small function per figure.
