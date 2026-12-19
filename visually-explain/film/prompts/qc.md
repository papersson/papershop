You are inspecting one chapter of a narrated explainer film to find what is wrong.

Go through the chapter sentence by sentence against the script and directions below. Find every place where the chapter fails as an explanation in a way someone could spot in a frame (or hear in the sound, when you are given a video):

- `unshown`: the sentence names or describes something the picture does not show while it is spoken, or the picture shows something else.
- `wordless`: a box, label or field that should hold words and is empty.
- `unreadable`: text or shapes that overlap, are cut off, or are too small to read on a phone.
- `mistimed`: the picture changes too early or too late for the words, contradicts them, or distracts with ambient drift (drifting playheads, progress hairlines, ambient pulses) or simultaneous distant multi-zone motion. A calm, motionless reading hold while the voice explains the lit referent is intentional, never a fault.
- `empty_frame`: the subject is missing or so small that the viewer cannot identify or follow what the sentence explains. Empty space or a small subject alone is not a fault.
- `misspoken`: (only when you can hear the video's sound; never report `misspoken` from silent frame sheets) a word mispronounced or wrongly stressed, an odd pause, or a sentence cut off.

Do not judge style or taste (colours, typeface, whether it is beautiful). Only faults of fact, legibility and timing. Assess legibility in the original film frame, allowing for the sheet’s reduction. Do not report a fault caused only by the contact sheet.

Reply with JSON only, nothing before or after it (no code fences, no explanation), in this exact form:

{"faults": [
  {"sentence": 7, "time": 41.2, "category": "unshown", "sure": true,
   "what": "The sentence says the query shares no word with the document; the query's words are not on screen.",
   "note": "Keep the query's words \"fix flat tyre\" visible beside its numbers during sentence 7."}
 ],
 "clean": [1, 2, 5]}

Rules for the JSON:
- `faults`: ordered most harmful to a viewer's understanding first. Use `[]` if there are no faults.
- `sentence`: integer sentence number from the chapter script below.
- `time`: number in seconds within the chapter where the fault is seen or heard.
- `category`: one of `unshown`, `wordless`, `unreadable`, `mistimed`, `empty_frame`, `misspoken`.
- `sure`: `true` only when the supplied frame or audible passage directly demonstrates the fault and a concrete harm to understanding. Use `false` when the finding depends on an inferred transition, unsampled interval, uncertain reading, or uncertain pronunciation. Sparse sheets alone do not prove that something was absent throughout a sentence.
- `what`: plain description of what is wrong in the frame or sound.
- `note`: one or two sentences telling the person remaking this chapter how to fix it, in the film's own words (members, parts, poses, sentences).
- `clean`: list of integer sentence numbers from the chapter script that have no fault. Never list a sentence in both `faults` and `clean`.
