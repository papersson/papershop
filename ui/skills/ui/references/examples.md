# Same material, different interface

Use these pairs to choose what should be visible together. The test in each case is a way
to reject a beautiful but unhelpful layout. Use the actual product's language and style.

## Morning trains

**At the station** the rider already knows the train. Give them departure, destination and
platform in stable columns. Keep the platform in the same place when a delay appears. A
full route map would slow the lookup.

**Planning a connection** they need the last train that arrives by 08:30. The 07:47 local
arrives at 08:34. The 07:55 express arrives at 08:27. Put each journey on a common time
axis with a single deadline crossing every row. Keep the exact minutes to spare aligned
beside the marks. At phone width three minutes can be smaller than the arrival dot.

**Try it.** Move the deadline ten minutes earlier. Keep the rider's selected train visible
even if a different train becomes the best choice. Distinguish the two. A list sorted afresh
on every movement makes the rider chase the selection.

## Heating schedule

**Setting a thermostat** calls for a stable target and an easy adjustment. “Room” and
“Target” can both read 19 °C. Removing the labels makes the two values interchangeable.

**Choosing a schedule** calls for a comparison. Put temperature at wake-up and estimated cost
in two aligned columns. Plot the schedules on the same axes. A solid or dashed line sample
beside each option can be its key. Keep a familiar selection indicator so the option still
looks actionable. Drop the paragraph reporting which line rises earlier.

**Try it.** Set both schedules to nearly the same outcome. Can you tell them apart without
color, see both prices without switching, and tell which schedule would be applied?

## Photography in the mountains

**Choosing a viewpoint** calls for a map. Show the approach and the direction of light
from each location. A lovely image with no bearing leaves the photographer guessing.

**Finding the last direct light** calls for the silhouette from one viewpoint. Give the
ridge room. Draw the sun behind the actual terrain profile. Use atmospheric depth to separate
near and distant slopes. Let time move the light while the skyline stays put. If the terrain
is fictional, identify the simulation. Never present it as a field prediction.

**Try it.** Scrub one step across the last visible sliver. The timestamp and the image must
agree even if the sun reappears through a notch. A big sunset time computed for a flat
horizon would give the wrong answer.

## A crowded inbox

**Triage** needs many rows. Align sender, subject and time. Keep actions in predictable
positions. Let the one message needing attention break the rhythm. A summary count and
a few oversized previews can't show which of two similar messages contains the correction.

**Replying** needs space to read and type. Expand the active item in context or open a
detail pane. On a phone, a separate view can work better. Keep the previous message
visible when quoting it. Save drafts by conversation.

**Try it.** Start a reply halfway down a filtered list. Check another thread, return,
send in a test environment and undo. Check draft, filter, focus and scroll position at
each step. A polished first frame says little about this sequence.

## Inspecting a part

**Finding a crack** requires enough image detail to see a hairline at the base of a lug.
Compare two suspect parts at the same magnification. Keep the point under inspection in
view when switching between them.

**Recalling a batch** requires distinguishing visually identical parts. Lot numbers
`KC-38091-7B` and `KC-38019-7B` differ in the middle. Show the digits together where
the operator makes the choice. Here a larger photograph could push the evidence out of view.

**Try it.** Use the same records, photographs, zoom and selection controls in both versions.
Ask which part has a crack, then which belongs to lot `KC-38019-7B`. At working size,
which answer requires opening records one by one? Let the actual job break the tie.

## Import failure

**Debugging the importer** calls for the transaction block next to the observed effects.
Run a valid file, a broken file, then another valid file. Change the transaction boundary.
Keep file order fixed and show which writes survive. On a narrow screen, put relevant
source and result together instead of stacking two long panes.

**Recovering the import** calls for the affected records, the problem field and a safe retry.
A person correcting a date needs the offending value and accepted format. SQL would be noise.

**Try it.** Start with a single valid `April.csv`. Reset the test store. Now import these
three files, in order, through the same file picker. In this example each contains one
record, the depot is optional and each file commits separately.

| Filename | Date | Depot | Expected |
| --- | --- | --- | --- |
| `North-quay-inspection-2026-04-rev-017-final.csv` | 2026-04-28 | Pier 2 | Saved |
| `North-quay-inspection-2026-04-rev-018-final.csv` | 2026-04-31 | | Rejected |
| `North-quay-inspection-2026-04-rev-019-final.csv` | 2026-04-30 | Pier 2 | Saved |

Use a 320 CSS pixel sidebar and enlarge text to 200%. Can you identify the rejected
revision without hovering? Both ends of these names match. Correct the middle record to
`2026-04-29` and retry. Check the write log for one new save of 018 and no rewrites of
017 or 019. Three rows on screen alone can't prove that. Reset and repeat the simple import.

## Audio editor and product page

**Editing** rewards a waveform, calibrated positions, close controls and instantaneous
audition. Put trim points on the signal. Preserve the playhead when changing zoom. Honor
the host's transport shortcuts.

**Showing the product** rewards a short, well-chosen recording and one audible edit.
Let a visitor hear the same phrase with and without the cut. Use a single strong crop
of the working editor. Leave out settings unrelated to hearing the difference. A long
page can follow if each section proves something new.

**Try it.** Compare at the same playback position and volume. Does the difference survive
when the adjectives disappear? Keep a transcript or equivalent for the spoken content.

## Rehearsing a redesign

Use a real task and freeze its content. Compare the original and the candidate at the same
size, crop, scroll position and theme. Match recordings at the same event, such as the first
keystroke, release or arrival of a response. Check where attention and focus land. Reverse
the viewing order if the difference is close. Record what got easier, what became harder
and what remains untested. If the only gain is fewer words, try again.
