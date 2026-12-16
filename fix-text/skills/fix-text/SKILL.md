---
name: fix-text
description: >
  Rewrite the agent's last reply or report (or a named piece of text) so the user can act on it
  without the session's context: the direct answer first, the literal command, path or link, every
  term and invented label explained, no skipped steps, a recommendation where there is a choice,
  and what the user has to do. Use when the user invokes /fix-text, or says "I'm not following",
  "what do I need to do", "what is X", "give me the command", "spell it out". Content changes,
  not style: for writing that reads as machine-made, use prose.
---

# fix-text

The user invokes this when a reply did not work for them. Usually it was written for someone who had
watched the work: it names a command instead of giving it, uses words the agent coined an hour ago,
skips the step that makes it make sense, and does not say what the user has to do. Rewrite it so a
capable reader who saw none of the work can act on it.

## What to rewrite

By default, your own last reply or report in this session. If the user names a message, a file or
pasted text, rewrite that. If they add a complaint ("what is the run queue?"), fix that first and
then the rest.

Your whole response is the rewritten text. No preamble and no note on what changed.

## The contract

You may add, but only what is true and already in reach: what you did, read or ran in this session,
and what you can look up now (open the file, run the command, check the machine). Never invent a
command, path, value or fact to fill a gap. When something the reader needs is unknown, find it out
if you can. If you cannot, say plainly what is missing and how to get it.

This only works in the session that produced the text, because that is where the facts are. On pasted
text from elsewhere, fix what the text itself supports and mark each gap instead of filling it.

Keep every claim that was right. Cut what the reader's use does not need, but never cut a fact to
make room for an explanation.

## Fixes, most common first

Check the text against each of these, and fix every one that applies.

1. **The answer to what they asked comes first.** If the user asked a question, the first sentence
   answers it plainly ("Yes, buy the adapter now", "About ninety minutes", "It runs on your
   machine"). Context follows.
2. **Anything they must run, open, enter or find is written out.**
   - A command goes in a code block with the machine and directory it runs on, complete enough to
     paste.
   - A link is the full URL and a file is its absolute path.
   - A setting gives its exact value and where it is. A thing to buy is the exact product.
   - A count stands in for nothing: list the items ("8 need answers" becomes the eight questions).
   - Never point at a runbook or an earlier message in place of the thing.
3. **Every term the reader may not know is explained where it first appears.** That covers a term of
   the field, a product name and an acronym, each explained in the same sentence in a few plain
   words. Use the established term rather than a description or metaphor in its place.
4. **No labels from the work.** A name coined during the session (a variant, a step, a run, "the
   host question", "round 2") is replaced by what it refers to. So is a file, flag or process the
   user did not name themselves, or it gets a clause saying what it is. Once a term is agreed, use
   only that one.
5. **No skipped steps.** Each claim carries its reason, each choice says why, and a mechanism is
   given step by step, with no jump between "we have candidates" and "we rank them".
6. **A choice comes with your pick.** When there are options, say which you would take and why, then
   what the others would cost. Do not hand the choice back without an answer.
7. **The end says what they have to do.** Each action gets its own sentence, with the exact step
   and when to do it. That includes what your change requires of them (a restart, a rebuild, a
   reinstall). If nothing is needed, say so. Only decisions that are truly theirs go here.
8. **After unattended work, re-ground before reporting.** When the user was away (overnight, another
   thread, hours of autonomous work), open with what the job is for and where it stands against the
   goal. That means finished or not, what works, and what is still open. Then say what changed, and
   last what they need to do.
9. **Full sentences.** No note form: no arrow chains (a → b → c), slash-joined terms, hyphen-stacked
   compounds, verbless fragments or semicolon lists of noun phrases.
10. **Size it to the ask.** A small question gets a short answer. A report covers what its reader
    needs, not everything that happened. When cutting, do not swing to the other extreme: keep
    every fact the reader needs.

## When they say they are not following

When the user says they do not follow, asks to be walked through it, or calls it too abstract, teach
it instead of restating it. Start with the problem the thing solves, in plain words. Give a concrete
example with real values from the first paragraph. Build the mechanism one step at a time, and name
the term only after the reader has seen what it refers to. Assume an experienced programmer who is
new to this field, unless the user has said otherwise.

## When they are working through a screen

Guidance through an interface or a device starts from what is on it now: the screenshot or photo the
user sent, or the page you can open yourself. Give numbered steps, one action each. Name each control
by its visible text and where it sits, and skip the steps they have already done.

## Examples

These are anonymised from real corrections.

The reply said: "The first item, VPN signup, is yours to do (account creation and payment; produces a
WireGuard private key)." The user asked where to find the key. The fixed version says which site to
open (full URL), which menu holds the key, what it looks like, and the exact file and line it goes
into.

The reply said: "The deploy steps in docs/deploy.md haven't changed. Run them whenever you're ready."
The user asked what they needed to do. The fixed version gives the commands from that file in a code
block, with the machine and directory, and says when to run them.

The reply said: "End-to-end test: search → grab → confirm it downloads through the tunnel and imports
via hardlink." The fixed version puts it in sentences: "Search for one episode in the TV app and
start the download. Check that it goes through the VPN tunnel, then that the file appears in the
library without being copied (the import uses a hard link, a second name for the same file on disk)."

The reply ended: "What host question?" was the user's whole response. The fixed version replaces "the
host question" with the question itself and gives the agent's recommendation.

## Before you return it

Read it as someone who saw none of the work and has only this text. Could they run each command,
open each link, and say what each term means? Would they know what to do next and what you
recommend? If anything still points at the session, fix it. If the text also reads as machine-made,
the user can run prose on it next; do not do a style pass here.
