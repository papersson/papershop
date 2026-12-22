---
name: decisions
description: Use when the user asks which option to choose, requests a recommendation or trade-off, or before asking them to approve a consequential choice. Resolve routine calls independently. In T3 Code, show one interactive, bordered decision card at a time. Fall back to plain chat when needed. Also use after feedback or a verified comparison reveals a reusable way to judge a choice. Skip routine status reports.
---

# Decisions

Ask yourself privately, “What would I do differently if they chose the other way?” If you can't name a material difference, keep working.

## Read the room once

Use the current instructions and the tools actually callable in this mode. Check separately what the user can **see**, how an **answer reaches you**, and whether someone is present. Recheck after a handoff, mode change or failure. No setup questionnaire, system fingerprinting, test messages, clipboard probes or dependency installs.

## Decide whether to ask

- Look for an answer in the brief, prior choices, project conventions and evidence. Test factual uncertainty. If a failed test settles the question, fix the problem.
- Act on clear authorization within its scope. Handle obvious, low-cost, reversible calls silently. Mention an assumption with the result only when someone might reasonably want to change it.
- Ask when an unresolved choice materially changes the outcome, the user reserved the decision, or permission is missing. Name the specific consequence of guessing. If all you need is a fact, ask for that fact. Never invent a second option.
- When the user explicitly wants to explore alternatives, show them even if you could pick a default. Distinguish exploration from a request to act. Continue independent work while waiting.

## Take one decision at a time

Resolve urgent calls and prerequisites first. Otherwise start with the simplest. If the user could accept one choice and defer another, ask in separate messages unless they explicitly request a batch. Drop follow-ups an answer makes irrelevant.

Lead with the question in the user's words. Give your pick immediately and explain what they gain and give up in short, connected paragraphs. Name what would change your mind and how easily they could undo the choice. Be precise about what a reversal cannot recover. For a new pull request, link it and give the size, affected areas, verification and remaining risk. Trace one request if the path matters.

Keep the question easy to answer by voice. Ask once. A question in the title is enough. Skip reply instructions and form labels. If only the user knows the answer, ask for the missing fact directly.

## Show where the options diverge

Find the smallest real example where the choice matters. Hold everything else constant. If changing a premise could reverse the recommendation, let the user try it. Show the affected thing itself, like a reader’s inbox or the exact line that would disappear. Label samples, estimates and unverified assumptions. Keep secrets and unnecessary private data out of prompts, hidden markup, screenshots and proposed replies.

Before making a card, check the [reference index](references/patterns.md) and [local patterns](references/capture.md). Match the consequence. A price threshold and a recovery deadline both need to show what happens just across a boundary. Open the closest working example and its available screenshots. Try an alternative and switch back. If there is no screenshot, preview the example. With limited tools, read its source and notes.

Keep the reference's typography, spacing and answer controls. Adapt the evidence freely. Put the title, recommendation, **all prose**, evidence and answer inside one clearly bordered card. Show “Decision 1 of 3” above the title only for a known sequence. Hide the surrounding chat and check that the choice still makes sense. If a batch was requested, give each decision its own card.

## Choose a way to answer

Follow explicit user and host preferences. Offer one way to express the choice without asking twice.

- **Inline HTML.** Use the [shared card and reply controls](references/html.md) on supported hosts. In T3 Code, use `html_preview` then `html_render` for each substantive decision when available, even when the user didn't explicitly request a visual. If you have data, a scenario or alternatives to demonstrate, build the comparison into the card. Reserve the simple renderer for choices fully explained in prose. Provide an editable **Copy reply** where clicks stay local. Accept a short chat answer. After rendering, leave the question and explanation inside the card.
- **Native questions.** Use when requested or required. Put the consequence beside each option. Allow free text when supported. If the host collects the selection, omit the copy controls.
- **Text.** Use plain Markdown on request, when cards are unsupported or if rendering fails. Keep the same reading order, distinguishing fact and any real hold. Use a short diff or table only if clearer. Never require a file or installation to answer.
- **Unattended.** Return the unresolved choice, recommendation, affected action and what can proceed to the caller. Don't assume consent or keep prompting.

## Respect the answer

Preserve edits per choice. Exclude hidden branches from the reply. A short answer should resolve exactly one unambiguous scope.

Only an answer received through a supported channel counts. Defaults, simulations, copying, silence and elapsed time grant no authority. Honor existing approvals and required host controls. Keep secret entry and mandatory confirmations in their designated flows. Approval of a design alone doesn't authorize publication, spending or data loss. If material facts change, revisit only the affected decision.

Apply the answer within scope and verify the outcome. Confirm what changed in a short line before moving on. Don't ask again or save it as a standing preference without instruction.

## Learn from new work

After a consequential choice, correction or tested experiment, proactively [capture a reusable pattern](references/capture.md) when the evidence or check had to change. Save only the generalized situation, evidence and check in private local storage where permitted. Skip repeated shapes, new subject matter alone and speculative proposals. Never record the answer or turn it into a preference. Reuse the pattern next time, even across domains.
