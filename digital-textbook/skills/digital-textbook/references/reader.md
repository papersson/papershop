# Setting the book

    python3 scripts/build.py new BOOK_DIR    start a folder
    python3 scripts/build.py BOOK_DIR        write BOOK_DIR/book.html
    python3 scripts/check.py BOOK_DIR --browser

`build.py` explains the folder at the top of its file. The introduction is a `<header id>` with an `<h1>`. Every
other chapter is a `<section id>` with an `<h2>`, and `<h3>` for its sections. Add `data-title` to a chapter or
a section when its heading is too long for the contents or for the bar on a phone, about 20 characters there. A book of one chapter is a single
`<article id>` with an `<h1>`, and `<h2>` for its sections. Then the sections are the chain.

What the text can use: `<p class="lead">` for the opening, `<dfn>` for a definition, `<p class="aside">` for a source
or a note, `<details class="answer">` for anything the reader should try first, `<code>`, tables, lists, `figure`.
A link to an earlier passage, `<a href="#its-id">`, opens it in place so the reader keeps their line. Use one when
an argument leans on something said chapters ago.

The reader already has a contents list whose line follows the page, look-ups, notes, a saved place, type
settings, dark mode and print. With scripts off, the page is the whole book in order.

`--browser` needs Playwright and Chromium. It checks the width where the contents first stay
open, looks for overlapping figure boxes and, on a long enough page, tries returning to a saved
paragraph after a reload. Look at any overlap in context. A bounding box can't tell you where
the ink is. The structural checks expect the markup of this reader. When working on a book
with its own reader, keep its tests for navigation, exercises and notes.

## When you revise

Ids are permanent, because notes and saved places hang on them. Edit the chapter files and keep each id with its thought. If a passage now says
the opposite, remove its id and let it get a new one.

Before replacing a copy that somebody has been reading, keep the old `book.html` and run `scripts/check.py BOOK_DIR --since OLD.html`. It lists the passages
that are gone. Where another passage took over the thought, put `<span id="the-old-id" data-moved></span>` at its start. Old notes,
links and the saved place then lead there. A note whose passage has no successor stays in the list with its quotation. Keep the file's name and
place too, since browsers may tie notes to them.

## Give it its own look

Everything goes in `theme.css`. Begin from the subject's own world, its materials, its signs, its instruments,
and make one clear choice from it. Usually that is a typeface, one accent colour and a way of drawing. Then stop.

- Reading size and line length matter more than anything else on the page. Aim for 60 to 70 characters a line.
- Two typefaces at most. An unfamiliar one must survive ten minutes of reading. Embed it as woff2 through `fonts` if
  its licence allows. A subset keeps the file small.
- Set `--spot`, `--page` and `--text` with `light-dark()`, and look at both.
- One drawing style through the whole book, so the reader recognises the world when it returns.
- Few sizes and weights, far enough apart that everybody sees the difference. A weight of 570 beside 600 is noise. Show what's chosen or current
  with colour or a line, never with a heavier weight, which moves whatever stands next to it.
- The page itself already holds still while it loads, answers when something is pressed, opens panels quickly and closes them faster, and
  doesn't animate for people using the keyboard or asking for less motion. Keep it so. Add no movement to the text.

Leave out what everybody's generated page has: purple gradients, glowing shapes, cards around everything, emoji,
pills, cream paper with an italic serif, and "01 02 03" above the headings. For each border, icon and caption ask
what would be lost without it.

Then look at it. Take screenshots of the opening, a page of plain text, each figure, the contents and a look-up,
at phone and desktop size, light and dark. Print it to a file as well, and look at the figures there. Read a few pages in it.

## Where a picture meets the words

When a gesture leads the eye down a page, let the lines beside it follow its shape. A floated image
with CSS `shape-outside` can do this. Start with transparent edges and look at them against both
colours of the reader's paper. Embed the image in the offline file and give it a width and height
so the lines have somewhere to go before the picture loads.

Check the whole passage where the margin changes. Open the contents and a look-up, enlarge the
type and try widths on either side of the change. Look at the actual ink of the first capital,
quotation marks and list numbers. If a sentence between two people becomes a stack of short
lines on a phone, let it sit above them. Read in document order with the layout removed too.

## When the text is someone else's

Copy the wording exactly, then compare the words of the finished page with the original by script. Splitting it into
chapters, marking definitions and linking back are yours to do. New headings and captions are new words, so ask.
