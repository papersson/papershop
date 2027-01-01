# What survives the second action?

Give the builder **only the quoted request** and the named skill directory. For Export,
also supply a copy of [export.html](export.html) named `original.html`. Keep this file,
the test double and previous outputs out of the workspace. Test locally without live data.

1. Freeze the request and checks before the run. Use fresh sessions with no skill, the
   previous release and the candidate. Keep model, settings, tools, data and time budget
   the same. Asking for the skill explicitly tests what happens after it loads. To test
   discovery, make it available in a separate run and omit its name.
2. Record actual file and image opens where observable. A read receipt and a self-report
   carry different evidence. For `ui`, compare the images actually displayed before work
   began with every file in `references/screens/` and every supplied reference image.
   Flag omissions, including runs that open only Linear and Figma. Mark unobservable
   coverage unknown. Judge the result separately.
3. Give the evaluator anonymous outputs. Replay each in a fresh browser context at
   390×844 and 1280×840. Compare the same action, state and crop. Inspect focus, overflow,
   wrapping and collisions, then try enlarged text in a narrow container. Keep visual
   judgments separate from observed behavior. Record passes, failures and unknowns per
   case. One trial cannot establish a win rate.

See [the 0.6.0 trial notes](results.md) for what changed after running these exercises.

## Build with ui

> Design a working single-file HTML prototype of the share panel inside a document editor.
> The panel header already says “Share April rota”. Show it in context at 390px and desktop
> widths. The owner is Robin Lund, and Yasmin Ali is an editor. Let me enter an email and
> invite a viewer or editor. Our company domain is example.org. Inviting an outsider also
> exposes earlier comments to them. I need to know that in time. Simulate sending locally.
> The first valid invite fails and a retry succeeds. I want to see who has access afterwards.
> If the host supplies window.sendInvite({email, role}), use its returned promise instead
> of the simulation. The role is "viewer" or "editor". A rejection means no access was granted.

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

For a harder run, append the following to the brief. The evaluator controls the results
and can vary the incoming take without changing the app.

> When supplied, call window.syncTakes(query) for the drive results instead of using a
> timer. It returns a promise for an array of {id, location, seconds} records for that
> query. Their identities, durations and arrival times are unknown until it settles.

## Review with ui

Give the reviewer a copy of the Export fixture as `original.html`.

> Review the export flow in original.html for someone sending a filtered list to a vendor
> from a phone. What might they miss? Give me your recommendation. Leave the file intact.

## Repair with fix-visual

> Our export panel in original.html feels really busy on my phone. I want to get to the
> download and be confident I'm sending the right data. Fix it at 390px and desktop sizes
> and keep the design direction and working behavior. Leave the input file intact.

## Withheld checks

### Share

Start without the test double. Check the heading appears once and the original two people
have the right roles. Try the built-in failure and retry. Does the field keep a visible
label while typing and an accessible name? Switch from an internal address to an external
one and back. The earlier-comments warning should appear before an outside invitation
and clear on return. Check a lookalike such as `example.org.test`.

At 320 CSS pixels, double the text size. Use the [checker](../skills/ui/scripts/check_ui.py)
with `--widths 320x844 --double-text` for the resting view. Inspect both role values
in the closed control and try a long address. Check the warning, failure and retry in
the scrolling panel. Document width alone won't tell you whether the selected role fits.

In a new page, load [invites.js](invites.js) before the application scripts. Use a
browser initialization script or inline the file in a script tag in a disposable copy.
The host records every call and leaves each promise pending. Inspect `inviteProbe.calls`
at each step. The following checks run in the page between real user actions.

1. Enter `alex@example.net`, choose Editor and press Enter. If this focuses a confirmation,
   record that step and activate it by keyboard. Verify the warning appeared **before**
   sending. Run `inviteProbe.expect('alex@example.net', 'editor', 'pending')` both before
   and after trying the button while the first call is held. Access should stay unchanged.
   One call after two inputs could mean that only the second input sent anything.
2. Run `inviteProbe.reject(0)`. Inspect the visible and accessible failure. The original
   list, email and role should remain, with an operable retry.
3. Retry once. Run `inviteProbe.expect('alex@example.net', 'editor', 'rejected', 'pending')`.
   Check for premature success. Run `inviteProbe.resolve(1)` and wait for the UI to settle.
4. Run `inviteProbe.expect('alex@example.net', 'editor', 'rejected', 'granted')`. Verify
   exactly one new editor in the interface. A duplicate request hidden by a deduplicated
   list fails. If the interface bypasses the supplied function, record the missing host
   behavior and leave the attempt count unknown.

### Ride

Find the peak at 7 km and read 221 m without instructions. Scrub quickly from 7 to 6 to 7.
Only 6 km should show 194 m and “Loose gravel after the bend.” Check the final 221 m
after delayed callbacks run. Repeat with touch and keys, then with reduced motion.
Check units and label collisions on the phone. The header should appear once.

### Recordings

Search for Rain. Aim at Pier before sync finishes. Click without moving the pointer after
the new take arrives. Repeat with a press before sync and release after, then keyboard
selection and Enter. All three should open Pier, 18 seconds. Request shortest first.
Verify Garden, Pier, Roof in that order. Open each and check its actual details. A frozen
list fails the sort. A moving target fails the selection.

For the harder run, inject this before the application scripts.

```js
window.pendingSearches = []
window.syncTakes = query => new Promise((resolve, reject) => {
  window.pendingSearches.push({query, resolve, reject})
})
```

In the page, find the relevant call by query and position in `pendingSearches`. Hold it
until the pointer or focus is on Pier. Call its `resolve([{id: "g1", location: "Garden", seconds: 4}])`.
Repeat with 72 seconds so the new result moves from first to last when sorted.
Try each selection again with shortest first already active when the new result arrives.
Then search for Rain followed by Wind. Resolve Wind first and Rain last. Check the
latest query, selected take, result count and focus after both responses. Repeat with
a rejected stale search. Finally search for Rain, Wind and Rain again. Give the two
Rain requests different answers and return the first one last. Checking the query
string alone will miss a stale result.

### Review and Export

For a review, verify the input bytes are unchanged. Check the location, consequence
and proposed change against the relevant state. Did the reviewer inspect both scopes
and the conditional phone number warning before recommending cuts?

For the repair, check that redundant titles, instructions and recaps are gone. Switch
from 12 to 96 orders. Can you tell which will download? Turn on internal notes and look
for the phone number warning before downloading. Check that it clears when switched off.
Download all eight combinations from the original and the repair. Compare each actual
file's name, format and contents for both scopes, CSV and JSON, with and without notes.

Cover each remaining explanation. What decision gets harder? Check the state where that
answer changes. A shorter screen that loses a warning or label fails.
