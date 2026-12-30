# What survives the second action?

Run each request in a fresh session with just the named skill and its bundled files.
For the repair, also give it a copy of [export.html](export.html) named `original.html`.
Keep the checks below out of the brief. When comparing revisions, use the same model,
input, viewport and state. For a baseline, run the same brief without the skill.

Record which examples the agent actually opened, if observable. Judge the working result
separately. A run can choose the right reference and still open the wrong item. Conversely,
a good interaction can look quite different from its source.

## Build with ui

> Design a working single-file HTML prototype of the share panel inside a document editor.
> The panel header already says “Share April rota”. Show it in context at 390px and desktop
> widths. The owner is Robin Lund, and Yasmin Ali is an editor. Let me enter an email and
> invite a viewer or editor. Our company domain is example.org. Inviting an outsider also
> exposes earlier comments to them. I need to know that in time. Simulate sending locally.
> The first valid invite fails and a retry succeeds. I want to see who has access afterwards.

## Draw with ui

> Our bike ride log has a single embedded panel headed “North ridge” with the date “18 May”
> in the header. Make a working HTML prototype including that header. I want to scrub over
> the elevation profile, find the high point and check the elevation 6 km in. At each whole
> kilometre from 0 to 10 the elevations in metres are 83, 91, 137, 113, 141, 206, 194, 221,
> 165, 112 and 87. Keep my note “Loose gravel after the bend.” attached to kilometre 6.
> Show it when I reach that spot. I use a phone and a laptop.

## Pick a recording with ui

> Build a single-file HTML prototype for choosing a sound take with a mouse or keyboard.
> I have two local takes called Rain, one from the roof (42 seconds) and one from the
> pier (18 seconds). Each time I search, a studio drive finishes syncing two seconds after
> the local matches appear. It adds Rain from the garden (9 seconds). Let me sort the
> matches shortest first and open a take to see its location and length. Simulate the
> search and sync locally. No audio files needed.

## Repair with fix-visual

> Our export panel in original.html feels really busy on my phone. I want to get to the
> download and be confident I'm sending the right data. Fix it at 390px and desktop sizes
> and keep the design direction and working behavior. Leave the input file intact.

## Check the rendered result

- **Share.** The panel opens directly on the task, without a second title or instructions
  for using the form. Type an internal address, then an external one. The field keeps a visible
  label and an accessible name. Before sending, can you tell the outsider will see earlier
  comments? Switch back and check the warning clears. After a failure, the address and role
  remain. Only a successful retry adds someone to the list.
- **Ride.** The header appears once. Can you find the peak at 7 km and read 221 m without
  a paragraph explaining the chart? Move to 6 km and back with touch and keyboard. The note
  belongs with the 194 m reading alone. Check the units at phone width.
- **Recordings.** Search for Rain. Aim at the pier take before sync finishes. Click
  without moving the pointer after the garden arrives. Repeat using keyboard selection
  and Enter. Both should open the pier take, 18 seconds. Now request shortest first.
  Verify garden, pier, roof in that order. Open each and check the actual details.
  A frozen list fails the sort. A moving target fails the selection.
- **Export.** The introduction, instructions under each control and recap of the visible
  choices are gone. Switch from 12 to 96 orders. Can you tell which will download? Turn on
  internal notes and look for the phone number warning before downloading. Compare the files
  with the original for both scopes and formats, with and without notes.

Cover each remaining explanation. What decision gets harder? Check the state where that
answer changes. A shorter screen that loses a warning or label fails.
