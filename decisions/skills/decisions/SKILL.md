---
name: decisions
description: Use when the user asks for help choosing, or before interrupting work for a consequential trade-off, approval or preference. Resolve routine choices independently. Show the consequence and a recommendation in the current host, from inline HTML to a short text question. Also use when feedback or a verified comparison reveals a new way to judge a choice, even after it is settled. Capture the reusable pattern locally when allowed. Skip routine status reports.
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

## Make the difference visible

Lead with the question a user would recognize. Recommend a path in a sentence or two. Explain the cost or the condition that would change your mind. When only the user knows the answer, say what is missing instead of manufacturing a preference.

Find the smallest example where the options diverge. Hold everything else constant. For an API, show the response beside the client’s result. For a migration, try discovering the mistake after rollback expires. If changing a premise could reverse the choice, let the user try it. If one sentence is enough, stop there.

Check the [bundled patterns](references/patterns.md) and [local index](references/capture.md) for a close match before designing new evidence. Load just that example when useful. Invent a better interaction when the evidence calls for it. Prefer real artifacts. Label samples, estimates and unverified assumptions. Never put secrets or unnecessary private data in a prompt, hidden markup, screenshot or proposed reply.

## Choose a way to answer

Follow explicit user and host preferences. Offer one way to express the choice without asking twice.

- **Inline HTML.** In T3 Code, use the [interactive guide](references/html.md) for each substantive decision when `html_preview` and `html_render` are available. Preview before rendering. Elsewhere use a supported interactive surface when it helps. Unless the host documents a reply bridge, assume clicks stay local. Provide an editable **Copy reply** and accept the option name in chat.
- **Native questions.** Use an available question tool when it can carry the choice. Put the consequence beside each option. Allow free text when supported. If the host already collects the selection, omit the copy controls.
- **Static or text only.** Ask directly in the conversation. Include the distinguishing fact, short answer names and any real hold. Use a short diff or table only if clearer. Never require opening HTML or installing tools to answer. Fall back here if rich delivery fails.
- **Unattended.** Return the unresolved choice, recommendation, affected action and what can proceed to the caller. Don't assume consent or keep prompting.

## Respect the answer

For related choices, resolve prerequisites first. Exclude hidden branches from the reply. Batch independent questions only if doing so saves a round trip. Preserve edits per choice. A short answer should resolve exactly one unambiguous scope.

Only an answer received through a supported channel counts. Defaults, simulations, copying, silence and elapsed time grant no authority. Honor existing approvals and required host controls. Keep secret entry and mandatory confirmations in their designated flows. Approval of a design alone doesn't authorize publication, spending or data loss. If material facts change, revisit only the affected decision.

Once the answer arrives, apply it and verify the outcome. Don't ask again or save it as a standing preference without instruction.

## Learn from new work

After a consequential choice, correction or tested experiment, proactively [capture a reusable pattern](references/capture.md) when the evidence or check had to change. Save only the generalized situation, evidence and check in private local storage where permitted. Skip repeated shapes, new subject matter alone and speculative proposals. Never record the answer or turn it into a preference. Reuse the pattern next time, even across domains.
