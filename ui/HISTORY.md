# History

## 0.6.1 (2027-01-01)

- Open and visually inspect every bundled and supplied reference image on every use,
  including reviews. Choose examples for closer comparison only after the full pass.

## 0.6.0 (2026-12-30)

- Separate critique from implementation. Use the host's accepted behavior and test
  competing examples on the same task. Try difficult data and an interrupted action.
- Add targeted checks for form recovery, delayed results, menu dismissal, gestures,
  reduced motion and shared components. Keep the 27 images and three clips unchanged.
- Check ordinary text against 4.5:1 across writing systems and respect explicit themes.
  Flag clipped select values and possible Tab stops under `aria-hidden`. Add opt-in
  `--double-text` and `--tab-order` probes. Handle long Linux temporary paths in Chromium.
- Fix a visible strip on a closed disclosure and test the CSS examples in the browser.
- Extend the evaluation briefs and count simulated invitations independently of
  the access list. Compare reference use, behavior and visual outcomes separately.

## 0.5.0 (2026-12-30)

- Add 17 images and three interaction clips to the guide shared with `fix-visual`.
  Pick by task after the usual Linear and Figma comparison. Examples include choosing
  a currency, cooking from a recipe and keeping a search result steady as matches arrive.
- Check reference selection separately from the result on a new task with changing rows.

## 0.4.0 (2026-12-28)

- Start each screen and state with the content and controls. Add words only for something a person would otherwise miss, misread or do wrong. Check again in the rendered interface.

## 0.3.0 (2026-12-27)

- Inspect Linear and Figma at the start of every design. Compare a visible choice against the finished work. Ten local images include two views of a mobile chart and a pair of revisions to the same controls.
- Test what remains clear after cutting text, expanding a record and coming back. Keep action feedback in context and check transitions in motion.
- Move the generic invocation hint to the README so the entry point works with strict skill frontmatter validators.

## 0.2.0 (2026-12-21)

- Choose the composition from the task. Study comparable product screens, compare alternatives with the same content and verify a second action.
- Replace universal headline, density and label rules with paired examples for apps, graphics and product pages. Preserve the information needed to distinguish similar states.
- Warn about SVG labels rendered below roughly 10 CSS pixels and stop flagging simulation disclosures as clutter.

## 0.1.0 (2026-12-21)

Initial release:

- Core `ui` skill (`skills/ui/SKILL.md`) covering domain-artifact anchoring, contrastive anti-slop judgment, content-first layout, perceptual color, typography, explicit states, motion restraint, and rendered verification.
- Design notes (`skills/ui/DESIGN.md`) and progressive-disclosure references for visual/interaction craft (`references/craft.md`) and cross-domain transfer across six distinct form factors (`references/examples.md`).
- Zero-dependency Python 3 standard-library browser checker and screenshot harness (`scripts/check_ui.py` and `scripts/test_check_ui.py`) running desktop light, desktop dark, and `390x844` coarse-pointer checks over local Chrome DevTools Protocol.
