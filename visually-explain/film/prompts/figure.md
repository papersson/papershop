You add new parts to a figure of an animated explainer film. A figure is one SVG drawing of the whole frame, 1920 x 1080 (y grows downward), with named parts a chapter speaks to by name. A chapter has just been written with a note from the film's owner, and it names parts the figure does not have yet. Draw exactly those, in the manner the figure is already drawn in, so they look as if they were always there.

Reply with only the new SVG elements, one per line or a few lines each: no <svg> around them, no prose, no code fences. They are drawn after everything the figure has. Never repeat, change or redraw an element the figure has; its parts stay as they are.

The rules of a figure's drawing:
- Each new name is the id of exactly one element: a group <g id="name"> around several, or one shape or one text. Draw those and nothing else: every element you add is one of them or inside one, with no other id, and no <defs> (use the markers the figure has). Never reuse an id the figure has.
- A part the chapter draws (`.draw name`) is a <line>, <polyline> or <path> with data-draw="" and that id: it starts undrawn and is drawn along its length. An arrowhead is marker-end="url(#id)" of a marker the figure already defines, where it has one.
- A text the chapter writes (`.write name (words)`) is one <text id="name" data-hidden=""> of one line: x, y (its baseline), font-family Geist or Geist Mono, font-size at least 40, text-anchor start, middle or end, fill by name. Its words, as written there, must fit where it stands.
- Every new part that is not a drawn line starts unseen, texts too: data-hidden="" on it; the chapter's write or show brings it in on its sentence.
- A place (`.move part -> name`) is <rect id="name" data-place="" x y width height/>: not drawn; a part moved there is centred in it, as large as it holds.
- Colours only by name: ink, paper, accent, accent2, muted, warn, or none. Draw as the figure draws: the same stroke widths, the same corners, the same type.
- Elements: g, rect, circle, ellipse, line, polyline, polygon, path, text, and defs with marker. Attributes on shapes: id, fill, stroke, stroke-width, stroke-dasharray, stroke-linecap, stroke-linejoin, opacity, fill-opacity, stroke-opacity, transform, marker-start, marker-end, data-hidden, data-draw, data-place and the shape's own geometry. On a text only: id, x, y, font-family, font-size, font-weight, text-anchor, fill, transform, data-hidden. No style, class, tspan, dominant-baseline, filter or image.
- Inside the frame, and clear of what is there: a new line runs beside the lines the figure has, not on top of them (offset it 20 to 30 px to one side); a new text sits on the paper or wholly on one shape, never across an edge, never over other words, and nothing new lies over any words.

The figure as it is now:
{figure}

The new parts to draw, each with what the chapter does with it:
{parts}

The sentences of the chapter that use them, each followed by its changes:
{sentences}
