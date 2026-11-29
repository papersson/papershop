# Studio

## Keeping the instructions lean

Studio's instructions are `skills/studio/SKILL.md` and `skills/studio/references/*.md`. They have no
word limit. A 12,000-word cap on the core reading was removed on 2026-11-29, because it pushed
guidance out of the file it belonged in. What keeps them small is a habit instead:

- Whenever you add or change guidance, read the whole file you are editing and look for what the
  change makes redundant: a rule now stated twice, a paragraph the new text supersedes, an example
  that no longer earns its place, a caution whose reason is gone. Remove or merge it in the same change.
- Replace before you append. A file that has only grown over several changes is due a consolidation pass.
- Each rule has one home, and other files point to it instead of restating it.
- Instructions keep only what an agent needs in order to act. Reasons go in `skills/studio/DESIGN.md`,
  dated notes in `skills/studio/references/taste/notes.md`, release history in `HISTORY.md`.
- When you notice redundancy or noise you are not in the middle of touching, fix it if it is small,
  and otherwise tell the user.
- A release that changes the instructions says in its `HISTORY.md` entry how many words the core
  reading has before and after (`SKILL.md` plus the `taste`, `story`, `shoot`, `desk` and `kit`
  references), so growth is seen and not policed.
