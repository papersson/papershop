# Interactive decisions

Use one self-contained page per decision. Keep the question, recommendation, evidence, prose and reply controls together inside `.decision`. The shared styles give it a visible border. Keep the outer page transparent.

## Hand off one page

Use the installed skill directory as the base for the relative paths below. Write outputs in a fresh scratch location. Never modify the installed examples to answer a user.

**Simple decision.** If Python 3 is available, pass UTF-8 JSON on stdin to `python3 scripts/render.py -o decision.html` (or the host's Python 3 launcher). The first option is the recommendation. Include the trade-off in the lead and make the short labels meaningful. Use plain text in each field.

```json
{
  "question": "Should the export include archived projects?",
  "recommendation": "I’d include active projects only for next quarter’s staffing. Include archived ones if the report needs historical costs. We can rerun the export either way.",
  "options": [
    {"label": "Active only", "reply": "Export only active projects for the staffing report."},
    {"label": "Include archived", "reply": "Include archived projects in the staffing export and mark them clearly."}
  ]
}
```

For a known sequence, add `"progress": [1, 3]` to the JSON or place `<div class="progress">Decision 1 of 3</div>` just above the heading in a custom page. Omit the counter when the total is unknown or there is just one choice.

Omit `-o` for stdout. Existing files are never overwritten. The helper escapes every field. Don't pass secrets in JSON, command arguments or rendered content.

**Custom evidence.** Adapt the closest [example](patterns.md) in scratch, or author a page from the structure below. Run `python3 scripts/render.py --page my-page.html -o decision.html` to inline the two shared assets. This mode is for trusted code you wrote or reviewed. It does not sandbox HTML or collect other dependencies. Embed only sanitized data. Keep evidence local and side-effect free.

**Without Python.** Inline [the styles](../assets/decision.css) and [the reply controls](../assets/decision.js) directly in place of their tags below. An ordinary browser can also open a bundled example as-is. If there's no file or script support, give the choice in chat with the same labels.

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Export scope</title>
  <link rel="stylesheet" href="../assets/decision.css">
</head>
<body>
  <main><div class="decision">
    <h1 id="question">Which projects belong in the staffing export?</h1>
    <p>I’d keep active projects only. Include archived ones if the report needs historical costs.</p>
    <div id="evidence" hidden>
      <div class="sheet pad" role="status" id="sample"></div>
    </div>
    <p>We can rerun the export if the scope changes.</p>
    <ol id="answers">
      <li><b>Active only</b> — <span>Export the 12 active projects only.</span></li>
      <li><b>Include archived</b> — <span>Export all 16 projects and mark the four archived ones.</span></li>
    </ol>
  </div></main>
  <script>
    window.decisionView = {
      paint(i) {
        document.querySelector('#sample').textContent =
          i === 0 ? '12 active projects' : '12 active + 4 archived projects';
      }
    };
  </script>
  <script src="../assets/decision.js"></script>
</body>
</html>
```

Keep the two asset tags as written. The ordered list is the script-free fallback. Each bold label becomes an option and its span becomes the initial reply. Name the subject, scope and material exclusions. Never hide an extra commitment inside the copy text.

## What changes with the choice

Open on the complete recommendation. For example, if you recommend a shortened label, show that exact label and put it in the first proposed reply. Keep the prose short. Let the evidence explain the result once.

Separate a **premise** (what if the other copy arrived first?) from a **choice** (which copy to keep?). Changing a premise updates the evidence alone. Put values that depend on the scenario in the live comparison, or explicitly qualify them in prose. Read the opening again with the opposite premise selected. A reader should never have to guess which state a sentence describes.

All three methods on `window.decisionView` are optional.

- `bind({choose, update})` runs once before the evidence is revealed. Connect evidence controls here. Call `choose(index)` on a direct selection (zero-based). A premise control such as changing the viewing size should only redraw the example.
- `paint(index)` runs on selection, starting at zero. Show the difference in place. Keep the affected object recognizable. Prefer a real sample, one highlighted failure or a before/after over cards with summary counts.
- `reply(index, base)` returns the complete plain-text proposal if a dependent choice changes it. Call `update()` after changing those inputs, or `choose(index)` to also repaint. Include every live dependency in the proposal. Edits are remembered by option and exact base proposal for this page session. See [the waitlist example](../examples/waitlist.html).

## Before presenting

1. Read the actual host's display and reply contracts. In T3 Code, pass the self-contained page to `html_preview`, inspect the image and console, then use `html_render` with the measured height. Use the thread colors, transparent outer canvas and natural height. No server, unrelated navigation or gallery.
2. Check the real content in the available width and at phone width (about 390 CSS pixels). Check contrast on the active theme, text wrapping, keyboard focus, touch targets, reduced motion and long labels. Preserve distinguishing words. Keep controls steady and secondary detail quiet.
3. Check one outcome against the original data. Edit the reply, switch options and switch back. The evidence and the draft must return together. Change a premise separately. It should leave the choice intact. Check that hidden branches leave no stale terms in the copied text. Labels and consequences must also make sense with scripts disabled.
4. Copy only stages a reply. If clipboard access fails the page selects it for manual copying. Accept an unambiguous chat answer without making the user paste the draft. Never invent delivery, grant consent on a timer or execute an option from the page.
