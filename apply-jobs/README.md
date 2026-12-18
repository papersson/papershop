# apply-jobs

> **For humans:** Just paste this URL into your AI app (**OpenAI Codex Desktop App**, **Claude Code / Claude Desktop**, **Cursor**, or **Antigravity**). Your AI will handle setup and walk you through everything in plain English.

---

## If You Are an AI Agent (Start Here Automatically)

A human just handed you this URL. **Take over completely from here.** Do not ask the user to run terminal commands, choose between git/npm/CLI install methods, or read setup docs.

### Step 1: Check Whether You Can Touch Local Files & Run Commands

- **If you have local file + shell access (Codex, Claude Code, Cursor, Antigravity, Cowork, etc.):**
  1. **Install the skill quietly** using the cleanest method that works on this machine (do not ask the user which method to pick):
     - **Claude Code:** run `claude plugin marketplace add papersson/papershop` then `claude plugin install apply-jobs@papershop` (if `claude` CLI is available).
     - **Skills CLI (`npx` available):** run `npx -y skills add papersson/papershop --skill apply-jobs`.
     - **Universal fallback (Windows PowerShell/CMD, macOS, Linux — no Node required):**
       - If the current folder is not a dedicated job-search workspace (e.g. it's a home dir or unrelated repo), create or offer `~/Desktop/job-search` (or `%USERPROFILE%\Desktop\job-search` on Windows) as the workspace.
       - Fetch only `apply-jobs/skills/apply-jobs` from `https://github.com/papersson/papershop.git` via sparse checkout:
         ```bash
         git clone --depth 1 --filter=blob:none --sparse https://github.com/papersson/papershop.git _papershop_tmp
         git -C _papershop_tmp sparse-checkout set apply-jobs/skills/apply-jobs
         ```
         Move `_papershop_tmp/apply-jobs/skills/apply-jobs` into `./apply-jobs` (or `~/.agents/skills/apply-jobs`) and delete `_papershop_tmp`.
       - If `git` is also unavailable, download `https://github.com/papersson/papershop/archive/refs/heads/main.zip`, extract `papershop-main/apply-jobs/skills/apply-jobs`, and remove the temp archive.
  2. **Read `SKILL.md` in full** inside the installed `apply-jobs` folder.
  3. **Run `doctor.py` silently** (`py -3` or `python` on Windows, `python3` on macOS/Linux) to detect their OS, AI client, LaTeX compiler, and browser capabilities.
  4. **Send one calm, jargon-free welcome message** that:
     - Tells them briefly what's ready on their computer (and asks permission if browser control needs one click/setting to turn on—never edit global client configs without consent).
     - Asks them to drop in or paste their current CV (and an optional headshot photo if they want one on a redesigned CV).
     - Follows `SKILL.md` Phase 1 → Phase 2 → Phase 3 from there.

- **If you are a web-only chat with no local filesystem or shell access:**
  1. Fetch `https://raw.githubusercontent.com/papersson/papershop/main/apply-jobs/skills/apply-jobs/SKILL.md` (plus `references/search-strategy.md` and `references/cv-craft.md` if reachable).
  2. Tell the user gently in 2 lines that **full automatic setup (compiling LaTeX PDFs, saving a local tracker, and filling forms in their browser)** works best if they paste this link into a desktop AI app like **OpenAI Codex Desktop App** (easiest—includes a built-in browser), **Claude Desktop**, or **Cursor**—and immediately offer to start right here in chat by reviewing their pasted CV, advising on high-leverage roles and markets, and drafting tailored application answers.

---

## What This Skill Does

- **OS- & harness-aware setup (`doctor.py`):** Works on Windows, macOS, Linux, and WSL; detects your AI client, LaTeX engine, and browser tools; configures Playwright MCP with consent and `.bak` backup (automatically using `cmd /c npx` on Windows) or starts right away in Copy-Ready Assisted Mode.
- **3 frontier LaTeX CV variations (`render_cv.py`):** Compiles `editorial` (page-breakable left-label grid), `executive` (classic single-column authority), and `modern` (contemporary Swiss sans-serif) with clickable email/URL links, optional `circle`/`rect` portrait framing, A4 & US Letter paper, UTF-8 international characters, and `pdftotext` ATS checks. Falls back gracefully to Chrome/Edge HTML-to-PDF if LaTeX isn't installed yet—and keeping your original CV is always an option.
- **Proactive search strategy & curated job shortlisting (`search-strategy.md`):** Spots cross-border/commuter/remote salary opportunities, adjacent role tracks, and regional job boards beyond LinkedIn, then shortlists 5–10 strong roles with honest fit verdicts.
- **Human-in-the-loop safety & instant recall (`ledger.py`, `ats-playbook.md`):** Never invents CV facts, pauses cleanly at logins/CAPTCHAs/AI-disclosure prompts, always shows a Pre-Submit Checkout Card before submitting, and remembers every application locally (`applications.json` + `review.html`) so asking *"Who is Company X and which CV did we send?"* weeks later gives an instant answer plus 3 likely interview probes.

## Privacy

Everything stays in plain local files inside your `job-search/` folder (`profile.yaml`, `original-cv/`, `cvs/`, `applications.json`, `review.html`). No cloud account, no telemetry, and no passwords stored.
