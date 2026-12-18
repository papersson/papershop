# apply-jobs

A local-first, OS- and harness-aware AI agent skill that helps anyone upgrade their CV into frontier-grade LaTeX PDFs, plan a sharper job search, discover and shortlist roles, fill out repetitive ATS forms with human-in-the-loop safety, and remember every role when companies reply weeks later.

---

## Quick Start for Friends (No Terminal Required)

Works on **Windows**, **macOS**, and **Linux** with any local AI coding/desktop app (**OpenAI Codex Desktop App**, **Claude Code / Claude Desktop**, **Cursor**, or **Antigravity**). *(OpenAI Codex Desktop App is the easiest starting point for non-technical users because it already includes a built-in browser.)*

1. Create a folder on your Desktop called `job-search`.
2. Get the `apply-jobs` skill folder into `job-search/apply-jobs` using whichever is easiest:
   - **No terminal:** On GitHub, click **Code -> Download ZIP** on `papersson/papershop`, unzip it, and copy the inner `apply-jobs/skills/apply-jobs` folder into `job-search/apply-jobs`.
   - **Or one command (Claude Code / Codex / Cursor):** see the CLI install commands below.
3. Drop your current CV (PDF, Word, or text) — and a clean headshot photo if you want one on your CV — into `job-search`.
4. Open the `job-search` folder in your AI app and paste:
   > *"Read `apply-jobs/SKILL.md` and help me get set up with my CV."*

On first run, the agent checks what your computer already has, helps turn on browser control for your specific AI app if you want it (or starts right away in copy-ready mode), offers 3 LaTeX CV previews side by side (always optional—you can keep your original PDF), and suggests high-leverage roles and markets before you start applying.

---

## Install via Claude Code / CLI

**Claude Code (via papershop marketplace):**
```bash
claude plugin marketplace add papersson/papershop
claude plugin install apply-jobs@papershop
```

**Codex / Cursor / Antigravity (via Skills CLI):**
```bash
npx skills add papersson/papershop --skill apply-jobs
```

## What's Inside

- **OS- & harness-aware preflight (`doctor.py`):** Detects Windows/macOS/Linux/WSL, the right Python command (`py -3` on Windows, `python3` on macOS/Linux), the active AI client, LaTeX engines, and browser tools; previews and applies Playwright MCP config with consent and `.bak` backup (automatically using `cmd /c npx` on Windows).
- **3 frontier LaTeX CV variations (`render_cv.py`):** Compiles `editorial` (page-breakable left-label grid), `executive` (classic single-column authority), and `modern` (contemporary Swiss sans-serif) with clickable email/URL links, optional `circle`/`rect` portrait framing, A4 & US Letter support, UTF-8 international characters, and automatic `pdftotext` ATS checks. Falls back gracefully to Chrome/Edge HTML-to-PDF if LaTeX isn't installed yet.
- **Strategic search advisory & job shortlisting (`search-strategy.md`):** Spots cross-border/commuter/remote market opportunities, adjacent role tracks, regional job boards beyond LinkedIn, and presents curated 5–10 role shortlists with honest fit verdicts.
- **Human-in-the-loop safety & local recall (`ledger.py`, `ats-playbook.md`):** Never fabricates CV claims, yields cleanly at logins/CAPTCHAs/AI-disclosure prompts, stops behind a Pre-Submit Checkout Card before every submission, and tracks every application locally (`applications.json` + `review.html`) so asking *"Who is Company X and which CV did we send?"* weeks later gives an instant answer plus 3 likely interview probes.

## Privacy

Everything stays in plain files inside your local `job-search/` folder (`profile.yaml`, `original-cv/`, `cvs/`, `applications.json`, `review.html`). No cloud account, no telemetry, and no passwords stored.
