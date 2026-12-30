# Why ui asks for a comparison

A prompt can teach a model to avoid a generic dashboard and accidentally teach it to build
the same small instrument every time. An early version favored a large live answer, a
short set of items, separate bands of controls and almost no labels. That combination can
work beautifully for one value. A schedule, a full inbox and an editorial spread need
different shapes.

The skill now asks what the user needs to see together and what can recede. A useful answer
determines geometry, typography, interaction and what can safely disappear. The examples
change the job while holding the subject still, so copying the last layout fails the next
test. The host still has authority over a local addition.

## Learn from the decision behind the pixels

Start with the two required images in the [image guide](references/screens.md).
In Linear, one row stands out from close neighbors. In Figma, the work stands out
between two quiet panels. The question for both is what someone needs to notice
while everything else stays within reach. The guide, images and clips also ship inside
`fix-visual` so either plugin works on its own. Use the examples for critique only.

The rest of the guide pairs a decision with a way it could go wrong. For instance, an
unsolicited update can put a different result under your pointer. A deliberate sort
should move the rows. A rule that says “keep lists still” fails one of those cases.
The [Vercel and Notion recordings](references/screens.md) let you tell them apart.

John Phamous describes how Vercel [teaches agents product design](https://vercel.com/blog/teaching-agents-product-design-at-vercel).
One lesson for a general skill is to keep the conditions of a decision with its source.
A published screen can have a useful layout and inconsistent sample dates. Check whether
the user can do the work, independently of how closely the result resembles the screen.

The following sources offer further examples and tests for particular tasks.

- [GOV.UK's guidance on interface writing](https://www.gov.uk/service-manual/design/writing-for-user-interfaces)
  starts a form with the questions alone. In its [single question example](https://design-system.service.gov.uk/components/text-input/),
  the page heading doubles as the field label. Try typing an answer. The question stays in
  view and the field keeps its accessible name.
- [Linear's interface refresh](https://linear.app/now/behind-the-latest-design-refresh)
  reduces emphasis on persistent navigation. In the before and after images, some toolbar
  icons **gain** words while losing individual enclosures. Compare the weight of the tools
  with the work. When an icon takes longer to recognize than its label, try spending the word.
- [Linear's inbox](https://linear.app/docs/inbox) uses recurring positions for the subject,
  secondary line and time. Which visual cue identifies an item depends on the work. In a
  proof inbox, try the actual print at thumbnail size in place of a portrait. Can you pick
  out the right job when several have the same sender?
- [Things](https://culturedcode.com/things/features/) shows a checklist open in a project.
  The editor grows around the active task while nearby tasks remain recognizable. Try opening,
  editing and closing a real item. Can the user resume without hunting? A small phone may
  require a separate screen with equally careful return behavior.
- [Lightroom's Compare view](https://helpx.adobe.com/lightroom-classic/desktop/viewing-photos/browse-compare-photos.html)
  supports linked zoom. If two versions differ by a hair, synchronize the view before
  highlighting the difference. When the objects occupy different parts of the frame,
  independent alignment may be necessary first.
- [Tide Guide](https://tideguide.com/) gives the day's curve nearly the full width of the
  phone and labels the turning points directly. Its multi-day view repeats smaller curves
  beside readings. Change the time horizon and the right unit of composition changes too.
- [Transit](https://resources.transitapp.com/article/456-how-transit-displays-gtfs-data)
  uses route identities and a consistent location for departure information.
  [Octopus Energy](https://octopus.energy/blog/cosy-controls/) distinguishes a room reading
  from its target. A minute or a degree gives the unit. Context supplies the role.
- [PeakVisor's mountain light study](https://peakvisor.com/en/news/plan-mountain-light-photography.html)
  shows the sun's path against the terrain. A landscape can be the measuring instrument.
  Test the point of contact. Generic sunset artwork would lose the very fact being sought.

## What the prototypes changed

A heating prototype had very little text and passed the original browser checks. Its
704-unit SVG shrank a 12-unit label to about 6.6 CSS pixels at 390px. Switching schedules
also required remembering the first price. Redrawing at container width and placing both
outcomes together solved separate problems. The rows then needed a clearer selection cue.
A line sample can identify a curve without telling the viewer that the row is actionable.

In a train timetable, drawing a common deadline made express trains easier to compare.
On a small screen the marker itself could cover the difference between arriving early and
missing the connection. Exact margins earned their column. That is a reason to keep a
number in a specific design, not a rule to add another column to every chart.

In a proof inbox, a neat list hid a clipped row and several prints were hard to distinguish
as thumbnails. Checking the small images separately led to stronger silhouettes. Returning
from a detail view also had to preserve the hidden ink plate, note, filter and list position.

Across these cases, the important check was what the viewer could still tell after subtraction.
These are design exercises and screenshot judgments. They do not measure user performance
or establish that a different model will follow the prompt.

## Verification has limits

The optional checker uses Python's standard library and an installed Chromium-family
browser. DevTools device metrics exercise actual narrow layout widths, including coarse
pointer emulation. The checker samples rendered states and flags likely defects. Its SVG
warning estimates the em size after transforms, with a deliberately low warning threshold.
It cannot judge the meaning of a label, text baked into an image, or whether someone can
read a particular typeface over changing imagery. Its word count is a diagnostic.

A clean capture can still show the wrong object, hide a tradeoff or lose a draft on return.
Inspect the image and exercise the task. Use the project's own tools for native surfaces.
No particular browser harness, network service, paid font or sibling plugin is required by
the core prompt.

## Neighboring skills

Use `ui` when the structure or direction is open. Use `polish-ui` for sustained comparison
and refinement of an accepted direction, `fix-visual` for a specific defect, and
`walk-me-through` for a click-through explanation of a mechanism.
