The tool checked your film folder and reported these refusals or findings (verbatim):

```
{findings}
```

Mend the files in `{film_folder}` (and `{folder}/treatment.md` if you alter the staging) so the
folder passes `film lint` and `film render` with zero refusals. You may restage or redraw
diagrams, while keeping your teaching spine:

{spine}

Remember:
- Keep every `<text>` at least 48 px at 1920x1080, wholly on the ground or one solid shape, with
  no overlapping text and no forbidden SVG attributes (`style`, `class`, `tspan`,
  `dominant-baseline`).
- Keep every number exact and visible during the sentence that speaks it.
- Never narrate a bare "a" as a letter or variable (the local voice says it as "uh").

Do not run any shell commands. Write only inside `{folder}`.
