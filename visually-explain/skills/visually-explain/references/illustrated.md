# A drawing the viewer can reason with

Start here for a newcomer who can understand the idea by looking at the same example in several states. Respect the requested style and any existing cut. If motion answers the question, show the motion. Two lamps under a height limit make a comparison. Two parcels jamming a chute because of their arrival order need the actual sequence. One film can need both.

## Plan the picture around the first wrong guess

1. Pick a situation the viewer already understands. Try the obvious solution and let one failure create the need for the next idea. Carry the same people, objects, names and units through the explanation.
2. Choose a moment where the viewer can predict an answer. Keep the evidence visible, change one condition, pause, then reveal what happens. Hold the scale and viewpoint fixed across the comparison.
3. For several steps, show a small map early. Reuse an actual detail of each drawing as its landmark. Return to the same positions after each step, showing only what the viewer has learned. Finish by using that map to explain a real decision or tool.

In a search lesson, a shopper types `bily` and finds nothing. Trying every possible edit works until the list explodes. A familiar index becomes a way to narrow the list. Reuse that index for retrieval, the same products in score order for ranking, and a movable bar for the cutoff. With scores 0.57, 0.25 and 0.22, ask what survives at 0.30. Then raise the bar to 0.60. All three products stay in place while the entire set falls below the bar. Give the viewer time to notice before naming the error. Carry these pictures into the closing comparison with real systems.

## Draw once, direct attention with the voice

- Start with a finished ink illustration on a light, quiet ground. Give an accent a job and repeat it. Reuse the same drawing for every state. Include a person only when their action explains the mechanism, like lifting the cutoff bar.
- For generated ink drawings, use the optional `nano-banana` skill for Gemini Nano Banana 3 when available and authorized. Give it one shot at a time, its teaching purpose, target frame and dimensions, approved references, blank areas for type, what stays fixed and what moves. Ask for the originals and a small asset manifest with each asset’s role, format, dimensions, provenance and suggested anchors. Use included quota. A metered call needs separate permission.
- Keep the approved originals with the project. Verify counts, connections and which side of a boundary each object occupies. Visually Explain owns the final lettering, geometry, word timing and renderer checks. Trace approved art into native cast shapes or vector paths when appropriate. Keep raw bitmaps, arbitrary interactive SVG, file reads and remote links out of scenes.
- When the user is testing a particular generation method, preserve it. If that path is unavailable, explain the gap. A hand drawing cannot validate that test. When the method is open, native ink drawings work without an image tool.
- Typeset every word, label, score and table in code. Derive measured positions and labels from the same values. Anchor each label to what it names. Check the smallest sign and unit at phone size, including while a foreground object passes.
- Introduce the scene wide. On the spoken noun, keep its object clear and let the rest recede. Use a closer view only when the viewer needs detail. Place art, labels and emphasis in one coordinate system so they travel together. Let the camera settle before changing the evidence. Hold a useful still for as long as it takes to read. A new picture earns its place when the idea changes.

## Make a cue survive a rewrite

Give each event a stable name that says what happens. Put the direction with the sentence that owns it. A named cue resolves to the spoken word even when an earlier sentence is inserted. Use a fresh name on each return to a scene. A repeated name resolves to the first occurrence. Use `@word#2` for the second occurrence within a sentence.

This excerpt demonstrates timing. A full chapter needs its own narration and length checks. Declare the figure as `F lamps | two lamps and a proposed shelf` on `L paper | ink and wash`. Both lamps keep their original proportions. The optional `nano-banana` skill ships a matching brief in `examples/film-shot.json`. Its anchors are fractions of the frame measured from the top left. Multiply by the frame width and height, then check against the actual drawing before placing type. For instance, the proposed shelf sits at 0.351852 of 1080 px, or 380 px from the top.

```text
B Two lamps | F lamps
S Two lamps stand on a desk.
> lamps.cue pair @Two

B The limit | F lamps
S The shelf would sit forty-six centimetres above the desk.
> lamps.cue limit @shelf
> lamps.cue reading @forty-six

B Compare the shades | F lamps
S Compare the top of each shade with the line.
> lamps.cue inspect @Compare

B The result | F lamps
S Only the shorter lamp fits under the shelf.
> lamps.cue fits @fits
```

The corresponding `cast/lamps.py` draws two desk lamps and the underside of a shelf on one scale. The limit arrives before the answer. Follow the eye through the change, then try it muted.

```python
from film import ui

CUES = ("pair", "limit", "reading", "inspect", "fits")


def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    camera = ui.camera_group_open(*ui.camera_state(t, [(cues["inspect"], 960, 525, 1.30)]))
    art = [camera]
    floor, limit, scale = 840, 46, 10
    bar = floor - limit * scale
    if t >= cues["pair"]:
        art.append(f'<path d="M265 {floor} H1655" stroke="{pal.ink_primary}" stroke-width="5"/>')
        for x, cm in ((610, 32), (1310, 65)):
            height = cm * scale
            focus = 1.0 if cm <= limit else 1 - ui.prog(t, cues["fits"], 0.14)
            art.append(
                f'<g transform="translate({x} {floor-height})" opacity="{ui.spotlight(focus)}" '
                f'stroke="{pal.ink_primary}" stroke-width="6" stroke-linejoin="round">'
                f'<path d="M-12 130 H12 V{height-25} H-12 Z" fill="{pal.surface_1}"/>'
                f'<path d="M-137 {height} q6 -33 119 -33 h36 q113 0 119 33 Z" fill="{pal.accent}"/>'
                f'<path d="M112 130 V215" fill="none"/><circle cx="112" cy="224" r="9" fill="{pal.ink_primary}"/>'
                f'<path d="M-195 150 Q-181 0 0 0 Q181 0 195 150 Z" fill="{pal.accent}"/>'
                f'<path d="M-147 111 Q-121 46 -53 39" stroke="{pal.ground}" fill="none"/></g>'
            )
    if t >= cues["limit"]:
        art.append(f'<path d="M265 {bar} H1655" stroke="{pal.accent}" stroke-width="8" stroke-dasharray="24 12"/>')
    if t >= cues["reading"]:
        art.append(ui.text_el(410, bar - 26, f"{limit} cm", 64, pal.ink_primary, mono=True))
    if camera:
        art.append("</g>")
    return ui.svg_doc("".join(art), ground=pal.ground)
```

Verify the cue word in the recorded take. After a script edit, render from the preceding sentence through the next focus change. Check the timing against the new speech. Avoid positional sentence numbers, hardcoded seconds and word indices for story events.

## Watch the turn

For a newcomer, start near 140 spoken words per minute including pauses, within the selected voice’s chapter limits. Measure the finished cut. Let comparisons and new terms breathe. Keep the approved narrator across revisions. Use the local preview voice unless another is authorized. Where the narrator supports paragraph takes, cache each paragraph with its word times. Refresh the changed take and recheck both joins. Listen for hiss and clipped word endings. Reserve recorded effects for visible contact. Keep camera moves silent and any authorized music well below speech.

At normal speed, can a viewer locate the named thing, see what changed and put it back on the map? Watch the transition on a phone and in grayscale. Check the independent silent account for chronology and the narrated one for meaning. With a newcomer, change the input once and ask them to predict the result and explain why. Model review alone cannot establish that transfer.
