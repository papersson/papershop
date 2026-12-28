# Where does the picture go?

In an orchard, each tree carries a numbered tag. A boy has to file the card for tree 6.
You have a drawing of the tag, two diagrams of the filing system and the orchard register.
Which should the reader see while he decides where the card goes?

**Keep visible what the reader needs to think with. Let them summon what they only need to look up.**
Cover the register. If the reader can still decide where 6 goes, its planting dates can open from
the words that mention them. Cover the two diagrams in turn. Can you spot the new branch without
memorising the first diagram? Keep both in sight. Later, if the boy needs to work out which trees
went in before the frost, bring the dates onto the page.

The tag has a third job. It makes the orchard a particular place. Later we might recognise the same
piece of string on a bare branch. Give that drawing a place in the prose even if it teaches no rule.

## Study two pages

Find the student in the lab in [*Timeful Texts*](https://numinous.productions/timeful/), written by
Andy Matuschak and Michael Nielsen and illustrated by Maggie Appleton. Follow the left ends of the
lines past the drawing. Then find the timeline. Why does that picture get the whole column?
The first left float starts inside a paragraph. In the
[stylesheet](https://numinous.productions/timeful/style.css) the desktop shape is a small triangle.
Below 768 px the image is 175 px wide and the triangle changes. The large block drawings go from 120 px wider than the
column to its own width. Try both sizes. Borrow the care taken over each edge, leaving their
measurements and artwork there.

Now look at the first set of plots in Wattenberg, Viégas and Johnson's
[*How to Use t-SNE Effectively*](https://distill.pub/2016/misread-tsne/). Find the original pair of
clusters and the plot where they merge. If the second replaced the first, what would you have to
remember? Keep the difference easy to see when the cases stack on a phone.

## Place one drawing at a time

In the chapter plan, put each drawing against the words that first give it meaning. Write one
line saying where it goes, why, and what gives way when the page narrows. Here is the plan for the tag.

> After “a length of twine”, hang the tag on the right so the string leads back to the sentence.
> On a phone put it between the introduction and the filing rule. Leave both diagrams together
> below the question. Open the register from “planting dates”.

Try the placement in the reader with real prose. A regular alternation of left and right can
put a drawing beside the wrong thought. Empty margin is useful. Leave it empty until something
belongs there.

- **Page art.** Start on the paper itself. A transparent ground lets the reader's paper show
  through. Leave off the heading, panel and frame. Label only what the passage calls by name.
  One possible treatment is a single soft ink with fading edges and a deeper stroke where a
  linked word points. Keep any colour the argument depends on and give it a second cue.
- **A diagram or question.** Put labels on the things they name. Step back until you can just
  tell where to act and where the story resumes. Use the [figure guidance](figures.md) if it's
  hard to tell. Avoid a repeated box around every drawing.
- **A source or occasional detail.** Place its full contents immediately after the paragraph in
  the file. Link the claim or the words naming the detail. Keep a qualification that changes
  the claim in the sentence itself. Check the [reader markup](reader.md#sources-and-optional-figures).

## Try a contour

Here is a small working passage. Put it in a chapter after the heading. The tag is page art.
The text gives its number. The string runs out into the margin.

```html
<p>Every apple tree in Mara’s orchard wears a tag on a length of twine.</p>
<p><svg data-art id="tag-six" viewBox="0 0 200 160" aria-hidden="true">
  <g fill="none" stroke="currentColor" stroke-width="1.6">
    <path d="M99 62 Q104 22 164 17 Q184 15 196 6 M99 62 Q125 14 178 21" opacity=".6"/>
    <path d="M24 96 L75 52 L108 49 L125 75 L116 101 L58 146 Z"/>
    <circle cx="99" cy="62" r="5"/>
  </g>
  <text x="74" y="111" text-anchor="middle" fill="currentColor" font-size="40"
    transform="rotate(-38 74 99)">6</text>
</svg>Her son has the card for tree 6 in his pocket. Back at the house he finds
the card for 8 on top of the pile. There are two branches to follow. Smaller
numbers go to the left, larger ones to the right. Which way does he go?</p>
```

In `theme.css`, start with the narrow page. Let the drawing have a line of its own.
On a wide page, trace a smooth envelope along the side facing the words. Skip the little
bays in the string. The shape steers the text and leaves the drawing intact.

```css
#tag-six { display:block; width:100%; max-width:13rem; height:auto; margin:1em auto; color:var(--quiet) }
@media screen and (min-width:52rem) {
  #tag-six {
    float:right; margin:0 -4rem .5rem 0;
    shape-outside:polygon(68% 0,100% 0,100% 100%,20% 100%,5% 58%,38% 26%);
    shape-margin:.65em;
  }
}
```

Let a long diagonal stand if the eye can find the next line. Look for several short lines
in a row. Try moving the drawing further into a free margin, simplifying the contour or
starting it a sentence later. If the words still bunch up, give the drawing its own line.
Check that the float ends before the next heading or figure. A wrapper with `display:flow-root`
around the passage can contain it. Keep the introduction before the image in reading order.

## Bring a drawing back

Keep an approved original. If only the palette, transparency or edge softness changes, derive
the variants in code from that original. For a new scene, use the approved one as a reference.
Keep exact numbers, names and connections in code. Overlay variants at the same size to check
that the parts that should stay still do.

Where two threads cross, a broad outline can light both. Prefer a separate path or mask per
thread. For a flat image, isolate the intended ink from the original pixels and inspect every
crossing. If the inks merge, trace the missing boundary by hand. Try a change in stroke weight
or a nearby label as well as colour. Check the unlit state and the highlighted one on both
papers, at reading size and in print.

## Read the chapter at two scales

Scroll through the whole chapter at reduced scale. Find the longest run of uninterrupted prose
and the stretch with the most demands on the eye. Where would a quiet page help? Does the
drawing return when the story changes, or just because another screen has gone by?

Return to reading size. Open the contents, enlarge the type, and try a phone and both sides of
each layout change. Check the first capital, quotation marks, list numbers and the place where
the words regain the full column. Open a source and find your line again. Finally, read with
the layout removed. If a reader has to see the picture before the words make sense, give them
the same information in the text or its accessible description.
