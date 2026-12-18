# apply-jobs

A local-first, OS- and harness-aware AI agent skill that helps anyone upgrade their CV into frontier-grade LaTeX PDFs, plan a sharper job search, discover and shortlist roles, fill out repetitive ATS forms with human-in-the-loop safety, and remember every role when companies reply weeks later.

**Just want to use it?** Open your AI app (**OpenAI Codex Desktop App**, **Claude Code / Claude Desktop**, **Cursor**, or **Antigravity**), paste this link, and say:
> *"Install this skill and help me set up my job search."*

---

## If You Are an AI Agent

The user shared this page so you can install and run the `apply-jobs` skill for them. Follow these steps:

1. **Install the skill files** from `https://github.com/papersson/papershop` (subdirectory `apply-jobs/skills/apply-jobs`), picking the cleanest method available in your environment:
   - **Claude Code:**
     ```bash
     claude plugin marketplace add papersson/papershop
     claude plugin install apply-jobs@papershop
     ```
   - **Codex / Cursor / Antigravity / other clients (with Node.js):**
     ```bash
     npx skills add papersson/papershop --skill apply-jobs
     ```
   - **Local folder install (works everywhere, Windows PowerShell / macOS / Linux, no Node required):**
     Sparse-checkout or download `apply-jobs/skills/apply-jobs` into `./apply-jobs` inside the user's job-search folder (or into `~/.agents/skills/apply-jobs`):
     ```bash
     git clone --depth 1 --filter=blob:none --sparse https://github.com/papersson/papershop.git _papershop_tmp
     git -C _papershop_tmp sparse-checkout set apply-jobs/skills/apply-jobs
     ```
     Then move `_papershop_tmp/apply-jobs/skills/apply-jobs` to `./apply-jobs` (or `~/.agents/skills/apply-jobs`) and delete `_papershop_tmp`.
     *(If `git` is unavailable, download `https://github.com/papersson/papershop/archive/refs/heads/main.zip`, extract `papershop-main/apply-jobs/skills/apply-jobs`, and remove the temporary archive.)*
2. **Read `SKILL.md` in full** inside the installed `apply-jobs` folder.
3. **Start Phase 1 immediately** (`doctor.py` preflight for their OS and AI client, browser capability check/setup with consent, CV + optional headshot intake, optional 3-style LaTeX CV previews, and proactive role/market strategy). Remember: on **Windows**, run Python scripts with `py -3` (or `python`), never `python3`.

---

## Manual Setup (If Your AI Cannot Fetch URLs)

Works on **Windows**, **macOS**, and **Linux** (**OpenAI Codex Desktop App** is the easiest starting point for non-technical users because it already includes a built-in browser):

1. Create a folder on your Desktop called `job-search`.
2. On GitHub, click **Code -> Download ZIP** on `papersson/papershop`, unzip it, and copy the inner `apply-jobs/skills/apply-jobs` folder into `job-search/apply-jobs`.
3. Drop your current CV (PDF, Word, or text) — and a clean headshot photo if you want one on your CV — into `job-search`.
4. Open the `job-search` folder in your AI app and paste:
   > *"Read `apply-jobs/SKILL.md` and help me get set up with my CV."*

---

## What's Inside

- **OS- & harness-aware preflight (`doctor.py`):** Detects Windows/macOS/Linux/WSL, the right Python command (`py -3` on Windows, `python3` on macOS/Linux), the active AI client, LaTeX engines, and browser tools; previews and applies Playwright MCP config with consent and `.bak` backup (automatically using `cmd /c npx` on Windows).
- **3 frontier LaTeX CV variations (`render_cv.py`):** Compiles `editorial` (page-breakable left-label grid), `executive` (classic single-column authority), and `modern` (contemporary Swiss sans-serif) with clickable email/URL links, optional `circle`/`rect` portrait framing, A4 & US Letter support, UTF-8 international characters, and automatic `pdftotext` ATS checks. Falls back gracefully to Chrome/Edge HTML-to-PDF if LaTeX isn't installed yet.
- **Strategic search advisory & job shortlisting (`search-strategy.md`):** Spots cross-border/commuter/remote market opportunities, adjacent role tracks, regional job boards beyond LinkedIn, and presents curated 5–10 role shortlists with honest fit verdicts.
- **Human-in-the-loop safety & local recall (`ledger.py`, `ats-playbook.md`):** Never fabricates CV claims, yields cleanly at logins/CAPTCHAs/AI-disclosure prompts, stops behind a Pre-Submit Checkout Card before every submission, and tracks every application locally (`applications.json` + `review.html`) so asking *"Who is Company X and which CV did we send?"* weeks later gives an instant answer plus 3 likely interview probes.

## Privacy

Everything stays in plain files inside your local `job-search/` folder (`profile.yaml`, `original-cv/`, `cvs/`, `applications.json`, `review.html`). No cloud account, no telemetry, and no passwords stored.
