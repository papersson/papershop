# ui

A general UI/UX skill for creating and redesigning software interfaces across web applications, operational tools, mobile screens, interactive explainers, and standalone HTML utilities.

The skill asks what a person needs to see together. For a rider catching a connection, that
might mean nine trains on the same time scale with the deadline drawn across them. For a
photographer chasing the last light, it might mean a single ridgeline. Study comparable
interfaces, try different compositions with the same content and verify the next action.
Start each state without optional text. Add words where someone would otherwise miss a
fact, confuse two choices or make a mistake.

Start with [the prompt](skills/ui/SKILL.md). It requires looking at Linear's inbox and
Figma's canvas before design work, then checking a visible choice against the result.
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
| `ui` | Create a new interface, component, screen, or interactive page, or replace an existing UI's structure and design direction. |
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

`ui/skills/ui/scripts/check_ui.py` uses only the Python 3 standard library (`python3 -I`) and an installed Chromium, Google Chrome, or Microsoft Edge binary (`UI_CHROME` overrides discovery). It renders a local HTML file or live localhost URL across desktop light (`1280x840`), desktop dark (`1280x840`), and mobile coarse-pointer (`390x844`) states, saves optional PNG captures, and flags likely problems including tiny scaled SVG labels, runtime exceptions, low contrast, horizontal overflow, truncation, inert controls, focus traps and small touch inputs. Inspect the screenshots and try the interactions separately.

```bash
python3 -I ui/skills/ui/scripts/check_ui.py path/to/view.html --shots /tmp/ui-shots
python3 -I ui/skills/ui/scripts/check_ui.py http://localhost:3000/schedule --shots /tmp/ui-shots
```
