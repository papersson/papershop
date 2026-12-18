# Frontier LaTeX CV Craft, 3 Variations, Portrait Framing & Provenance

This skill compiles three genuinely distinct, frontier-grade **LaTeX** CV variations from
one canonical candidate profile (`templates/latex/*.tex` + `scripts/render_cv.py`).
Adopting a generated CV is always optional—users may keep their original PDF untouched at
any time.

## 1. What Frontier-Level CVs Look and Read Like

Top-decile CVs look **quietly authoritative and effortless to scan in 6 seconds**, never
cluttered or gimmicky:
- **Typography:** Deliberate cross-platform typefaces (Iowan Old Style, Charter, Palatino Linotype, Georgia, Avenir Next, Segoe UI, TeX Gyre, Liberation—never default Computer Modern), crisp size scaling, restrained single accent color, clickable email/LinkedIn/portfolio links (`\href`), and zero decorative skill bars or background boxes.
- **ATS-safe reading order:** Every template keeps linear, selectable text extraction (no multi-column sidebar traps or text rendered as images), verified automatically with `pdftotext`.
- **Impact over duties (X-Y-Z bullets):** Rewrite passive responsibility lines (*"Responsible for managing logistics"*) into concrete, verified outcomes (*"Reduced temperature-excursion incidents by 38% across 140 sites by redesigning lane qualification protocols"*), leading with strong active verbs (*Led, Reduced, Built, Architected, Negotiated*)—using **only** metrics and facts verified by the candidate.
- **Intentional page count:** Aim for 1 crisp page under ~8–10 years of experience, or 2 full intentional pages for senior/executive/academic careers (all 3 templates break cleanly across 2 pages!). Never ship a PDF with 2–6 dangling lines spilled onto a trailing overflow page—use `--density compact` or tighten wording.

## 2. Three Diverse LaTeX Variations (`--style editorial|executive|modern|all`)

During onboarding, when the user opts into a CV upgrade, compile **all three** side by side with `--style all --preview-png` so they can compare the rendered PNG previews and choose their favorite:

1. **`editorial` — Page-Breakable Left-Label Editorial Grid** (`templates/latex/editorial.tex`)
   - Classic book serif body paired with uppercase sans section labels in a narrow left margin (`2.85cm`) and wide single-column body that flows cleanly across 1 or 2 pages.
   - Portrait (`circle` or `rect`) sits inside the left label column so the candidate's name and headline align onto the exact x-axis of the body column below.
   - *Best for:* European/Nordic roles, senior ICs, consultants, product/design/operations leads.
2. **`executive` — Single-Column Classic Authority** (`templates/latex/executive.tex`)
   - Strict full-width single-column consulting/Butterick/Harvard layout with authoritative serif typography, deep navy accent rule, and right-aligned tabular dates.
   - Portrait sits cleanly in the top-right header without breaking the single-column body below.
   - *Best for:* Leadership, consulting, finance, operations, staff/principal engineering, international & US/UK hybrid roles.
3. **`modern` — Contemporary Swiss Sans-Serif** (`templates/latex/modern.tex`)
   - Clean humanist sans-serif typography, left accent bar on section headings, crisp bold/muted weight contrast, and top-left integrated portrait beside the name and role headline.
   - *Best for:* Software/AI/data engineering, startups, product, growth, and contemporary digital teams.

## 3. Portrait / Avatar Photo Guidance

- **Ask explicitly during CV setup:** Ask the user if they have a clean portrait/headshot image (e.g., their LinkedIn photo or a clear headshot file) and whether they prefer `circle` (default) or rounded `rect` framing.
- **Regional adaptation:** Headshots are common and expected across much of Europe/Nordics/DACH, while US/UK/Canada recruiters generally prefer no photo. If a user applies across both regions, render one `portrait_style: "circle"` PDF and one `portrait_style: "none"` PDF from the same `cv.json`.
- **Never fabricate or alter a person's face:** Use only an image file the user provides.

## 4. Provenance & Anti-Fabrication Protocol

- **Untouched original:** Copy the user's uploaded CV into `original-cv/` and never overwrite it.
- **System of record:** Store verified facts in `profile.yaml`. Every bullet, date, title, certification, and metric in `cv.json` must trace to `original-cv/` or an explicit confirmation from the user.
- **Ask instead of inventing:** Flag 1–3 vague bullets as brief optional questions (*"Do you remember roughly how much faster or how many users?"*) rather than fabricating numbers.
- **Mandatory before-and-after review:** Show the rendered PNG previews alongside a concise 3–5 bullet diff explaining what was tightened or reordered (confirming zero invented claims), and offer: **pick a variation (`editorial` / `executive` / `modern`)**, **tweak details**, or **keep your original PDF**.

## 5. Multi-Track CVs & International Norms

- Derive separate role tracks under `cvs/<track-id>/` from `profile.yaml` and record the exact PDF filename attached to every application in `applications.json`.
- Support `a4` (Europe/Nordics/most of the world) and `letter` (US/Canada), full UTF-8 scripts (Å/Ä/Ö, accents), and industry-appropriate headings.
- **Voice Fingerprint & Anti-Slop:** Match the user's short writing samples when drafting summaries or portal answers; ban AI clichés (*"I am thrilled to apply"*, *"passionate self-starter"*, *"leverage my diverse skillset"*, *"fast-paced environment"*).
