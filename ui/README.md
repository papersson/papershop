# ui

One skill for designing, building and reviewing interfaces across products.

The skill asks what a person needs to see together. For a rider catching a connection, that
might mean nine trains on the same time scale with the deadline drawn across them. For a
photographer chasing the last light, it might mean a single ridgeline. Study comparable
interfaces, try different compositions with the same content and verify the next action.
Start each state without optional text. Add words where someone would otherwise miss a
fact, confuse two choices or make a mistake.

Try a second action before the first settles. Reopen a closing menu and check that
the old callback leaves it open. Try sending a second invitation while the first is
pending in a simulation. Count how many went out. One person in the list can hide
two deliveries.

[The prompt](skills/ui/SKILL.md) requires opening and visually inspecting every bundled
and supplied reference image on every use, including reviews. Then choose the closest
examples and check a visible choice against the result.
The [guide](skills/ui/references/screens.md) groups 27 offline images and three short clips
by the decision they help with. For example, compare [Mela’s recipe](skills/ui/references/screens/mela-recipe.png)
with [cooking mode](skills/ui/references/screens/mela-cooking.png), or watch
[late search results](skills/ui/references/clips/vercel-find.mp4) and
[a deliberate sort](skills/ui/references/clips/notion-sort.mp4). Try the relevant action
in the target application.

[Compare example briefs](skills/ui/references/examples.md), [see the design rationale and
sources](skills/ui/DESIGN.md) or [test ui and fix-visual on sample tasks](evals/README.md).

## When to use which visual skill

| Skill | Job |
| --- | --- |
| `ui` | Create a new interface or rethink an existing screen. A request for critique gets prioritized findings and suggested changes, leaving the files intact. |
| `polish-ui` | Iteratively hill-climb an existing UI whose direction you already want to keep, within a time or round budget. |
| `fix-visual` | Fix concrete defects or recurring complaints on a visual artifact an agent already produced, without restyling the rest. |
| `walk-me-through` | Explain how a technical mechanism works step by step as a fixed-stage click-through HTML page (one change per click). |

## Install and invoke

From Claude Code:

```bash
claude plugin marketplace add papersson/papershop
claude plugin install ui@papershop
```

Invoke `/ui` with what to design or build. For example, “Design a phone view to compare two
heating schedules.” Other agents can read `ui/skills/ui/SKILL.md` in place or install the whole
`ui/skills/ui` directory. Keep the references beside the prompt.

## Rendered verification

The [checker](skills/ui/scripts/check_ui.py) uses the Python 3 standard library and an
installed Chromium, Chrome or Edge binary. Set `UI_CHROME` to override discovery. It
renders desktop light and dark at 1280×840 and a coarse-pointer view at 390×844.
It flags likely problems including tiny scaled SVG labels, runtime exceptions, low
contrast, overflow, clipped values in closed selects, text outside bordered radio
or checkbox labels, inert controls, hidden focus and small touch targets.

```bash
python3 -I ui/skills/ui/scripts/check_ui.py path/to/view.html --shots /tmp/ui-shots
python3 -I ui/skills/ui/scripts/check_ui.py path/to/test.html --widths 320x720 --double-text --shots /tmp/ui-shots
python3 -I ui/skills/ui/scripts/check_ui.py path/to/test.html --tab-order --json
```

On a test page, `--double-text` measures the existing HTML elements in the body, then
doubles their computed font sizes. It leaves the root size and viewport alone. Inspect
the `-2x-text.png` captures alongside the ordinary ones. This is a stress test. Check
browser zoom, newly inserted content, drawings and embedded views separately.

By default the checker sends no keys. It warns about possible Tab stops hidden from
assistive technology. Use `--tab-order` only on a trusted test page where keyboard and
focus handlers can safely run. After each screenshot it sends up to 50 Tab presses,
reports observed stops in the main document and checks where focus lands after a
redirect. Both optional probes reload for each viewport. Browser storage can persist
across reloads.

Inspect the captures and test the task separately. These checks cannot verify screen
reader output, the software keyboard on a phone or the effects of a submission. See
[the exercises](evals/README.md) for a repeatable comparison with and without the skill.
