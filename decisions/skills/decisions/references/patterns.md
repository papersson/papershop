# Choose the evidence

First check whether any question belongs in the conversation. Then choose the most informative example you can make with the evidence at hand. Each example below is fictional. Paths are relative to this file.

## When to stay quiet

| Situation | What the user should experience |
| --- | --- |
| “Add CSV export.” The other tables share a helper. | Reuse it and test the download. No library questionnaire. |
| A reversible preview needs a sort order. | “The preview lists finishers by time.” Mention it only if the choice matters. |
| “Rename the draft to Autumn 10K.” Exactly one draft matches. | Rename and verify it once. |
| “Publish the results.” Registration records don't establish which fields are public. | Prepare a redacted preview. Ask which fields runners agreed to publish. Hold publication. |

## Worked examples

Open a screenshot when composition matters. Open the corresponding HTML for behavior. Each page works directly from disk with its adjacent assets. Keep the references off the critical path for plain text.

- **Visual direction** · [Desktop comparison](visual-desktop.png) · [Phone feed](visual-mobile.png) · [Live](../examples/visual.html). Compare the same content at the size people actually use. Changing the viewing size must preserve the choice. Check the picture, selected label and reply agree.
- **Code** · [Live](../examples/coding.html) · [SQLite experiment](../examples/import_runs.py). Both implementations pass a valid batch. Put a damaged file between two valid ones. Run the optional experiment with Python 3 to check the displayed code and results against an in-memory database.
- **Access** · [Live](../examples/member-access.html). Move the visibility boundary across a fictional conversation. Show how a new member sees the meeting point while earlier personal messages stay private. Never embed actual restricted messages, even in a hidden state.
- **API change** · [Duplicate after a sync](api.png) · [Live](../examples/api.html). Two successful HTTP responses can still give someone the same run twice. Toggle the watch sync and the paging contract independently. This is a local model. Use recorded or executed responses when available.
- **Architecture** · [Live](../examples/architecture.html). Trace one request through both designs. Change the premise that made the recommendation attractive. A queue saves duplicate work here only because matching jobs are explicitly coalesced. The animation illustrates order, not measured latency.
- **Dependent choices** · [Waitlist](../examples/waitlist.html). Switch from a time-limited invitation to a shared link. Check that the copied reply no longer includes a deadline. Returning to the original branch should restore its draft.
- **Destructive migration** · [Recovery window](recovery.png) · [Live](../examples/recovery.html). Move the time of discovery just past the recovery boundary. Separate reversing code from restoring data. Verify retention, downstream copies and restore capability before making claims about a real system. Keep planning separate from permission to execute.

## Other situations

| Decision | Evidence worth showing | Check |
| --- | --- | --- |
| Code | Run both implementations on the smallest failing input. Pair the changed lines with the observed result. | Did a fixture or a real test produce the output? |
| Price | Give units and time period. Vary usage across the break-even point. | Exploring usage cannot silently change the plan or buy it. |
| Permissions | Show a sanitized example from the affected person's perspective before and after the access boundary. | Can a new member see earlier private messages? |
| Wording | Keep the surrounding draft. Make only the disputed commitment editable. | Does the reply quote the final clause and preserve draft status? |
| Schedule | Show local times on the actual date, including the next clock change for recurring events. | Does the chosen time still fit everyone's working hours? |
| Conflicting records | Compare fields independently with provenance. Allow keeping the originals separate. | Does one correction overwrite unrelated fields? |
| Multiple approvals | Keep targets and consequences explicit for each action. | Can the user defer one without approving the rest? |

## The same choice on smaller hosts

**Text.** “Who gets a vacated spot? I’d give the next runner 12 hours. An open link may fill the spot faster but skips the queue. Reply ‘12 hours’, another duration, or ‘open link’.” If they choose a link and the audience is unknown, ask who may claim it.

**Native options.** Offer “In order — 12 hours per runner” and “Open link — fastest claim wins”. Accept changes to the time. Ask for the audience only on the open branch.

**Unattended.** “Waitlist policy unresolved. Recommend 12 hours per runner. Invitation delivery is paused. Import validation can continue.”

For reference maintenance, capture only states that teach different lessons. Recheck the corresponding interaction when changing an example. Use fictional content, crop to the decision and avoid host-specific controls in the frame.
