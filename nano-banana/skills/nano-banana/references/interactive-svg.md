# Interactive SVG

First name what a reader can do and what each state must preserve. A static picture with two named groups does not establish that the switch works.

For a native test, use the direct [layered SVG task](https://aistudio.google.com/docs/image-generation#svg-layering) with both text and image output. Describe the composition, then the initial state, action, transition, stable end state and a second cycle. Specify whether the user needs hover, click, touch or keyboard use. For persistent states, local fragment links and CSS `:target` can work without JavaScript. A hover-only control needs another way to operate it on a phone.

## Try what was actually delivered

1. Save each image attachment, the preview and the final response text. The helper also extracts standalone SVG and complete SVG/XML code fences from final text. The attachment and code can differ. The preview can show controls absent from the attached SVG. Check both versions before choosing one.
2. Treat model output as untrusted. Review the XML and CSS. Flag scripts, event handlers, external resources, embedded bitmaps, foreign content and missing local targets. The static report is a triage aid, never a sanitizer or proof of safety. Do not execute returned code or open unreviewed output in a signed-in browser.
3. In an isolated offline browser with page JavaScript disabled, open the reviewed SVG as a document. An image element can display it without enabling interaction. A responsive HTML host may embed the original markup directly and size it with CSS. Test that exact host too, including fragment navigation inside any frame.
4. Click the visible control, wait longer than its transition and check the held state. Click the return control, sample a frame **during** the change and check the final state. Repeat. Use real taps at phone width, and keyboard input when required. Navigating directly to a fragment only diagnoses a missing trigger.
5. Compare the facts across frames. Does the original paper stay legible while a copy travels? Does the status announce completion too early? Does the apparent lever work, or only the labelled buttons?

Deliver the exact working source with its provenance. If neither candidate works, say what failed. Separate any allowed repair from the native result. Keep browser SVG separate from a film renderer’s supported drawing subset.
