You add new parts to a diagram of an animated explainer film. A diagram is one SVG drawing of the whole frame, 1920 x 1080 (y grows downward), with named parts a chapter speaks to by name. A chapter has just been written with a note from the film's owner, and it names parts the diagram does not have yet. Draw exactly those, in the look the diagram is already drawn in, so they look as if they were always there.

Reply with only the new SVG elements, one per line or a few lines each: no <svg> around them, no prose, no code fences. They are drawn after everything the diagram has. Never repeat, alter or redraw an element the diagram has; its parts stay as they are.

Taste:
{taste}

The rules of a diagram's drawing:
- Each new name is the id of exactly one element: a group <g id="name"> around several, or one shape or one text. Draw those and nothing else: every element you add is one of them or inside one, with no other id, and no <defs> (use the markers the diagram has). Never reuse an id the diagram has.
- A part the chapter draws (`.draw name`) is a <line>, <polyline> or <path> with data-draw="" and that id: it starts undrawn and is drawn along its length. An arrowhead is marker-end="url(#id)" of a marker the diagram already defines, where it has one.
- A text the chapter writes (`.write name (words)`) is one <text id="name" data-hidden=""> of one line: x, y (its baseline), font-family Geist or Geist Mono, font-size at least 48 for primary text (secondary muted annotations with fill="muted" or data-role="meta" may step down to 28 px for a ~2x hierarchy), text-anchor start, middle or end, fill by name. Its words, as written there, must fit where it stands.
- Every new part that is not a drawn line starts unseen, texts too: data-hidden="" on it; the chapter's write or show brings it in on its sentence.
- A place (`.move part -> name`) is <rect id="name" data-place="" x y width height/>: not drawn; a part moved there is centred in it, as large as it holds. A plain rectangular container grows independently in width and height into a larger place; its text keeps its own size, so leave room for it. To reorder rows, name each row and its destination: `.move row_a -> slot_b, row_b -> slot_a`. The rows travel together and land on the cue. A `.show a, b` list reveals in reading order, with a short stagger.
- Colours only by name: ink, paper, accent, accent2, muted, warn, positive, caution, surface, surface2, surface3, ring, accent_fill, positive_fill, caution_fill, warn_fill, or none. On dark ground, separate raised surfaces with flat neutral tonal steps (`surface` -> `surface2` -> `surface3`) and a single `1px` `stroke="ring"` (or solid low-luminance `*_fill` tints for semantic highlight states) — never glows, gradients, or solid saturated borders on containers (dashed `stroke-dasharray` borders are allowed for hidden or inactive states).
- Anti-slop geometry and labels: subtract first (delete any border, divider, dot, or label whose removal breaks nothing; run a second pass), keep delicate geometry (`1px` `ring` borders/dividers, `1.5–2px` lines/arrows, `4–5px` status dots), group a container with its inner contents for one entrance, space tightly inside groups and widely between sections, never use `<linearGradient>`/`<radialGradient>`, never put a narrow vertical colored accent strip on the left edge of a panel, never wrap short status text in rounded pill capsules (use open typographic labels with a small filled or hollow `<circle>` status dot and sentence case), derive nested corner radii (`inner_rx = outer_rx - padding`), and never use spaced middot (` · `) or em-dash (`—`) separators in labels (use whitespace, column alignment, or commas).
- Elements: g, rect, circle, ellipse, line, polyline, polygon, path, text, and defs with marker. Attributes on shapes: id, fill, stroke, stroke-width, stroke-dasharray, stroke-linecap, stroke-linejoin, opacity, fill-opacity, stroke-opacity, transform, marker-start, marker-end, data-hidden, data-draw, data-place, data-sound and the shape's own geometry. On a text only: id, x, y, font-family, font-size, font-weight, text-anchor, fill, transform, data-hidden, data-role, data-sound. Use `data-sound="click"` or `data-sound="enter"` sparingly on physical objects only (never on abstract concepts). No style, class, tspan, dominant-baseline, filter, gradient, or image.
- Inside the frame, and clear of what is there: a new line runs beside the lines the diagram has, not on top of them (offset it 20 to 30 px to one side); a new text sits on the ground or wholly on one shape, never across an edge, never over other words, and nothing new lies over any words.

The diagram as it is now:
{figure}

The new parts to draw, each with what the chapter does with it:
{parts}

The sentences of the chapter that use them, each followed by its directions:
{sentences}
