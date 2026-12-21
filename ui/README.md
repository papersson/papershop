# ui

A general UI/UX skill for creating and redesigning software interfaces across web applications, operational tools, mobile screens, interactive explainers, and standalone HTML utilities.

Most generated interfaces fail by building an administrative dashboard about a problem instead of a working instrument for it. Even when given a long list of CSS tokens, an unguided model tends to wrap key-value tables in nested cards, add decorative controls that do nothing, repeat the same fact across eyebrow, heading, subtitle, and badge, and chop sentences with `...` to force equal box heights. `ui` teaches the structural alternative: put the real domain object at the focal center, wire controls directly to visible consequences in the domain's own words and units, subtract every mark whose removal loses no meaning, and verify the rendered pixels across desktop, mobile, and dark states before finishing.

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

Invoke `/ui` (or ask naturally to design or build an interface, screen, component, or tool). In other coding agents (Codex, Antigravity, Cursor), point the agent at `ui/skills/ui/SKILL.md` or copy `ui/skills/ui` into your skills directory.

## Rendered verification

`ui/skills/ui/scripts/check_ui.py` uses only the Python 3 standard library (`python3 -I`) and an installed Chromium, Google Chrome, or Microsoft Edge binary (`UI_CHROME` overrides discovery). It renders a local HTML file or live localhost URL across desktop light (`1280x840`), desktop dark (`1280x840`), and mobile coarse-pointer (`390x844`) states, saves optional PNG captures, and flags runtime exceptions, invisible or low-contrast text, horizontal overflow, artificial prose truncation, dead controls, focus traps in hidden layers, and sub-16px touch inputs:

```bash
python3 -I ui/skills/ui/scripts/check_ui.py path/to/view.html --shots /tmp/ui-shots
python3 -I ui/skills/ui/scripts/check_ui.py http://localhost:3000/schedule --shots /tmp/ui-shots
```
