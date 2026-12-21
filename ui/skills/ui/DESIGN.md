# Why ui is shaped this way

Coding agents know hundreds of CSS and ergonomics details, yet still produce interfaces that look machine-made at a glance. Giving an agent a longer list of token rules does not fix that failure on its own. When a token checklist becomes the target, the agent satisfies every token (OKLCH colors, `tabular-nums`, concentric border radii, custom cubic-bezier curves, tactile button bevels) while building an over-framed administrative card with inert buttons, redundant headings, and truncated strings. Each choice in this skill addresses how that happens and what transfers design judgment to unfamiliar products.

## Representation first, tokens second

Compare two ways of presenting the same product question, such as whether a `200 m` privacy trim on shared running routes should apply to club race maps as well as personal runs.

A checklist-driven build renders an approval card inside a recessed tray: a bold header, an `"Irreversible"` status dot, a four-row key-value table (`Scope`, `Trim radius`, `Excluded`, `Side effect: 198 race maps clipped`), a workflow footer (`Holding 2 steps`), an `"Edit inputs"` button, and a press-and-hold confirmation bar. Every token rule passes, and the screen still reads as generic SaaS scaffolding because the user has to simulate the domain consequence in their head from table text.

A representation-led build draws one real club race course over streets, park paths, and water, with its start and finish flags visible. Toggling between `Personal runs only` and `All routes` turns the first and last `200 m` of the track into dashed gray lines and fades the start and finish pins out. The consequence is seen in a fraction of a second, so four rows of metadata, risk badges, and workflow chrome disappear altogether.

The same structural principle holds across completely different domains:

- On a transaction-boundary choice, show the actual Python `with db:` block beside the observed database states of three concrete test files (`Saved`, `Invalid XML`, `Rolled back`, `Not attempted`).
- On a concurrency architecture choice, animate two simultaneous requests flowing either into a shared keyed queue (`1 render`) or across isolated servers (`Render 1`, `Render 2`) as the assumption inline in the caption changes between identical and distinct inputs.
- On an API pagination choice, run the real query logic in memory and place the HTTP request and JSON payload right beside the client list so toggling a concurrent sync visibly duplicates an item in both panes at once.

What unifies those interfaces is neither a shared color theme nor a split-pane template. It is putting the primary domain object and its live causal relationship at the focal center. Step 1 of `SKILL.md` therefore forces the builder to name the person, the primary artifact, the causal manipulation loop, and the category clichés to avoid before touching layout or tokens.

## Contrasting cases instead of golden templates

Handing an agent four finished examples risks turning every future screen into a `720px`-wide card with a segmented radio pill in the bottom-left and a black button in the bottom-right. Cognitive science research on far transfer (Bransford and Schwartz) shows that people and models generalize an invariant across unrelated domains when shown *contrasting cases* on the same underlying problem rather than isolated exemplars to imitate.

`SKILL.md` teaches the six recurring failure modes as contrasts (administrative proxy vs. domain artifact, decorative signifiers vs. live state transitions, prose truncation vs. front-loaded wrapping and suffix-preserving middle truncation, restatement stacks vs. single-owner hierarchy, stock dashboard shells vs. content-sized geometry, technique pileups vs. one earned structural move). `references/examples.md` then projects that same invariant onto six unrelated domains and form factors (a spatial map utility, a code-and-data workbench, a one-handed mobile clinical/field view, a high-density operational ledger, a time-based media instrument, and a product landing page) whose layouts, polarities, and densities deliberately diverge.

## Guarding against second-generation convergence

First-generation AI UI tells (purple-to-indigo gradients, glowing halos, emoji icons, floating orbs) are easy to ban mechanically. Banning them without positive guidance pushes models straight into second-generation ruts: either a warm cream editorial template with an italic serif accent word and `01 / 02 / 03` counters, a pure-black neon terminal, or a crowded showcase of UI micro-tricks.

The skill handles both generations by separating durable ergonomic and informational laws (which always hurt users when broken) from aesthetic choices (which should vary with the domain, physical environment, and host codebase). Inside an existing project, host tokens and conventions win. On greenfield work, polarity, density, and geometry come from where and how the tool is used: high-glare outdoor mobile use wants crisp light contrast and `44px+` thumb-zone controls; sustained audio or video editing wants quiet dark chrome around the lit timeline; daily operational triage wants flat scannable rows and `0ms` keyboard navigation.

Cold testing on unfamiliar domains also surfaced two subtler structural failure modes even after first- and second-generation stylistic tells were gone:

1. **Kitchen-sink companion panes:** Agents prove effort by stacking three or four companion views of the same state onto one page (for instance, a waveform *plus* a ten-row pause table *plus* a tabbed EDL exporter). `SKILL.md` therefore enforces single-stage economy: commit to one focal stage (or one cause-and-effect split) with three to five representative items, let content size height naturally without `100vh` outer wrappers, and tuck full tables, raw exports, or assumptions inside a native `<details>` disclosure.
2. **Miniature widget-box chrome vs. open editorial flow:** Side-by-side comparison of compact interactive builds revealed a stark gap between two clean implementations of the same rules. Wrapping a tool in a bordered outer card with shaded top and bottom toolbars, `13px` header metrics, tinted rounded status pills, three or four simultaneous accent colors, and `30px` crammed controls still reads like an embedded dashboard widget. Letting the layout breathe directly on the open ground, promoting the live answer to a bold `22-36px` headline, rendering physical phenomena with real texture or pixel math (and stripping decorative chart gridlines), keeping controls `44px` tall in dedicated uncluttered bands, and expressing status in plain semantic text (zero status pills, monochrome chrome outside the artifact) feels immediately calmer, more legible, and more human-designed. `SKILL.md` and `references/craft.md` encode those exact contrasts directly.
3. **Textual noise on interactive visuals (the silent-stage standard):** Studying frontier low-text interactive work (such as Bartosz Ciechanowski's physical simulations, Rauno Freiberg's micro-instruments, Sam Rose's load-balancing visualizations, and tactile hardware UIs) exposed a deeper LLM habit that survives even clean unboxed layouts: models nervously narrate in prose what the graphic already shows. They append explanatory subtitle sentences under every metric, write field labels over self-describing units (`"Shutter speed"` above `1/1000 s`), add legends instead of color-coupling controls to marks, and print `"Drag the slider to..."` hints or unsolicited assumption footers. `SKILL.md` therefore adds a silent-stage pass: delete all non-essential text first, couple control hues 1:1 to on-stage marks, let unit-bearing values speak for themselves, and invest that saved attention in the physical craft and direct manipulation of the visual itself. `check_ui.py` reports visible word counts and warns on instructional hint boilerplate without imposing a rigid numeric cap that could hurt text-native tools like clinical handoffs or documentation.

## Native portability and system fallbacks

A reusable skill has to work across a hundred setups: macOS, Linux, and Windows; React, Svelte, Vue, plain HTML, or server templates; Claude Code, Codex, Antigravity, or Cursor. Two practical failures showed up repeatedly in reference builds:

1. Hardcoding host CSS custom properties (`var(--card)`, `var(--border)`, `var(--destructive)`) with no fallback values made standalone HTML renders collapse to white-on-white invisible buttons and missing borders outside a specific framework wrapper. The craft rules therefore require native CSS system-color or token fallbacks (`var(--foreground, CanvasText)`, `var(--background, Canvas)`, `color-scheme: light dark`) whenever host tokens are not guaranteed.
2. Calling headless Chrome with `--window-size=390,844` silently clamps the layout viewport near `500px` wide on desktop Chromium builds, skipping every phone media query below `500px`. `scripts/check_ui.py` talks directly to Chromium over local DevTools Protocol using only the Python 3 standard library (`python3 -I`), enabling exact `390x844` device metrics and coarse-pointer emulation alongside desktop light and dark checks in a single browser launch. On macOS it checks `UI_CHROME`, `AGENT_BROWSER_EXECUTABLE_PATH`, standalone Chrome for Testing, and Chromium before `/Applications/Google Chrome.app` so unattended checks do not disturb a running personal browser session.

## Mechanical checks as floor, never score

`check_ui.py` catches objective defects that source review misses: uncaught runtime errors, invisible or low-contrast text across light and dark modes, horizontal overflow at `1280px` and `390px`, clamped or truncated primary prose, inert buttons and `href="#"` placeholders, focusable elements trapped inside `opacity: 0` containers without `inert`, sub-`16px` mobile inputs that trigger browser zoom, emoji in chrome, restatement eyebrows, and three-deep nested cards.

It deliberately outputs no numeric "beauty score". Any scalar score invites specification gaming. Passing `check_ui.py` proves the ergonomic and mechanical floor holds; inspecting the rendered PNGs and performing the two-pass subtraction walk is what verifies hierarchy, representational honesty, and character.

## Boundaries with sibling skills

Papershop separates visual work by phase and medium so each skill stays small and sharp:

- `ui` creates new interfaces and redesigns where structure, representation, and visual direction are open.
- `polish-ui` takes an existing interface whose direction the user already likes and runs budgeted, evidence-gated hill climbing with independent visual review.
- `fix-visual` repairs concrete user-flagged defects on a page, slide, diagram, or frame without restyling what was not objected to.
- `walk-me-through` builds step-by-step click-through explanations of a mechanism on its dedicated fixed-stage engine.
