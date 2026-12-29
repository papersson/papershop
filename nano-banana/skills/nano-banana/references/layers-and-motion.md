# Layers and motion

Decide which parts actually need to move independently. Start with one changing object against a complete background. If a boat must move independently of the sea, ask for separate files for them. If water follows the exact profile of a cliff, keep the shoreline together or design extra overlap. Scenery drift can obscure the explanation when a reader is tracking a value.

## One coordinated request

Specify the number of separate full-canvas PNGs and their order from back to front. Name one role per file. Ask for the same viewpoint, scale, baseline and exact positions in all of them. Give an observable anchor, for example “waterline at 68 percent of frame height”. Ask for a fully painted background behind the foreground objects, real transparency on the other layers, and no contact sheet. Use an authorized source image when separating an existing illustration. For [layer decomposition](https://aistudio.google.com/docs/image-generation#layer-decomposition), request three to six layers with automatic background selection. Forced transparency can affect the base too.

Inspect the returned order. The helper treats supplied role names as **expected** positions in the stack. It cannot recognize a boat. Confirm the order visually before using the names. Preserve each original. Composite at the original origin without adjustment first. Hide each foreground in turn and check the newly exposed space. A strip of sky between distant rocks and the sea can be invisible in the assembled frame. Check each extreme of the move for seams, clipped edges, new collisions and unsupported objects. Keep fixes in the compositor and report them separately.

## Working with Visually Explain

Use [the sample shot](../examples/film-shot.json) to agree on the picture. Pass the shot to the helper with `--brief`. The shot describes the destination. It stays local. Include the relevant drawing instructions in the prompt yourself.

The [matching picture brief](../examples/film-shot.txt) leaves out the shelf and the measurement. In the 1920 × 1080 film frame, the desk is at y = 840. At ten pixels per centimetre the shelf is at 840 − 460 = 380. The short and tall shades reach y = 520 and y = 190. Check those landmarks before marking the first answer. A changed camera requires transforming the entire scene together.

- Request the purpose, target frame, approved references in order, areas to leave blank, fixed features and what moves. Mark anchor positions as fractions of the frame from the top left. They are requested positions until measured on the result.
- Return the selected asset paths, original files and `manifest.json`. Note the real canvas, optional layer roles, measured positions, any shift relative to the brief and which states were checked. Keep the approved reference with the project.
- Treat the pictures as art direction or source artwork. Visually Explain owns exact dimensions, scores, typography, cues, camera and the final renderer test. For a renderer that accepts only a subset of SVG, use approved vector parts or trace the art into supported primitives. Never embed raw bitmap data, interactive browser code, file reads or remote links in those scenes. Preserve any one-call test separately.
- A still comparison often teaches more than a new drawing. If two products keep the same scores while a cutoff changes, keep the products and scale fixed. Reuse those same landmarks in an overview. Have the film owner check the word that triggers the change after script edits.
