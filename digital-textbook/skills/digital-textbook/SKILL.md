---
name: digital-textbook
description: >
  Turn a subject and trusted sources into a digital book that teaches it from first principles and is a
  pleasure to read, as one HTML file that works offline. Finds the chain of problems that leads to the
  subject, writes the chapters around an example that develops, draws the figures and sets it all in a
  reader with contents, look-ups, notes and a saved place. Also sets and illustrates an existing book
  without changing its words. Use for "write a primer", "make a course on X", "teach me X as a book",
  "turn these notes into a textbook", "make this essay a beautiful digital book". Not for researching
  the subject, a single click-through explanation, slides, a film, reference docs or a style edit.
---

# digital-textbook

The reader should feel that each idea was needed just before it arrived. They start with something they
already understand, meet a difficulty, get the idea that deals with it, and then find what that idea
can't do. By the end the subject seems like something they could have worked out themselves.

This is hard to add afterwards. Good sentences and a lively example don't rescue a book that starts in
the wrong place. One course was written twice on the same subject, with a running story both times. The
first opened on a dilemma in a shop and took 3,500 words to say what the subject was. Its reader disliked
it at once. The second said what the subject was on the first screen, went back to a person wanting
something, and climbed from there. The same reader loved it. Other things
changed between the two, so take this as a strong hint about where to look first.

## Which job is this?

**You have sources or notes.** Do all the steps below. You own the order, the example, the words, the
figures and the page. The author owns what is true and what the book is for.

**You have a text the author likes.** Leave the wording and the order alone. Go to step 4, and add figures
only where they help. List anything that looks wrong for the author instead of fixing it. If you think the
order is the problem, say so once and show the opening you'd try.

If you can't tell which one they want, ask before changing a word.

If the author gives you a book they admire, read its opening and a difficult stretch before choosing
your example. What could the reader work out for themselves there? Give them that opportunity in the
new subject. Let the people, places and look come from this book.

## Steps

1. **Ground.** Write down who reads it, what they already know, and one thing they should be able to do
   afterwards with a case the book never mentions. Write that case and its answer now, before the book can
   influence it, and put them aside for step 5. Make `sources.md`, listing each claim you will use as
   *source* (with the place), *computed*, *invented for the example* or *missing*. When sources are silent
   or disagree, record it and tell the author. Don't fill the hole from memory without saying so.
   In the same file, list the field's own words for every idea the book will teach (*The field's own words* in
   `references/chain.md`).
2. **Chain.** Read `references/chain.md`. Fit the starting point, the steps and the example on one
   screen to check the order. For the first reading, take steps 3 and 4 through the opening and the
   first short chapter. Include the first place the reader has to work something out.
3. **Write.** Read `references/writing.md`. Write in order, in one voice, in one context. Plan each
   figure with the paragraph beside it. Decide where to ask a question before writing the sentence
   that gives the answer away.
4. **Set.** Read `references/reader.md` and, for illustrations or figures, `references/figures.md`.
   Build the first reading with `scripts/build.py`. For an existing book choose a representative
   passage. Include the drawing or interaction that helps the reader over the difficult step.
   Show it in the actual reader before carrying the approach through the book. Ask where they'd
   stop reading. If they've already chosen a sample, use it. If working unattended, continue and
   say which judgement still needs a reader.
5. **Review.** Read `references/review.md`. Fresh readers who haven't seen your reasoning find where they got
   lost, recompute the facts, look for words the field doesn't use, say what each figure told them, and try the idea on a new problem. Fix what they
   find. If the words are yours, make the book shorter (the end of `references/writing.md`). Then read the whole
   of it once more from the first line.

A short piece can be one chapter whose sections are the steps of the chain. The first reading can
then be one section. Some passages are best left to the words alone.

## What to hand over

The book file and its folder, the chain, and a few lines saying what was invented, what the sources left
open, what was checked and what wasn't. Say who or what tested it. An AI reader can find a gap. It can't
show that people learn, so never report that they do.

## Where this stops

Finding out what is true about the subject is a separate job, done before or alongside. For a pass over
sentences alone, for an explanation of one mechanism that someone clicks through, or for a film, a tool
made for that will do better.
