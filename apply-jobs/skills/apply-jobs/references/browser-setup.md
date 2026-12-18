# OS- & Harness-Aware Browser Setup (Ports & Adapters)

Always detect **both the operating system** (Windows, macOS, Linux, WSL) and **which AI
client (harness)** is running before showing commands or editing config files. Never show
`brew` commands to a Windows user or silently modify global config files.

## Step 1: Detect OS, Python Command, Harness & Active Browser Tools

1. **Inspect your own active tool list first:**
   - Built-in / native browser tools (`preview_*` in T3 Code, Codex Desktop in-app browser, Claude `--chrome` tools, IDE built-in browser tools).
   - Connected MCP browser tools (`browser_navigate`, `browser_snapshot`, `browser_click`, `browser_type`, `browser_file_upload`, etc.).
2. **Run the OS- and harness-aware preflight script:**
   - On **macOS / Linux:** `python3 <skill_dir>/scripts/doctor.py --json`
   - On **Windows (PowerShell / CMD):** `py -3 <skill_dir>\scripts\doctor.py --json` (or `python ...` if `py` is absent; avoid `python3`, which can open the Microsoft Store stub on Windows).

   `doctor.py` identifies the host OS (`windows`, `macos`, `linux`, `wsl`), the exact Python executable, the active harness (`t3-code`, `antigravity`, `claude-code`, `codex`, `cursor`, `claude-desktop`, `opencode`, `windsurf`), local LaTeX compilers, and existing browser MCP configs read-only.

## Step 2: Configure Browser Control (Consent-Gated)

If your active session already exposes working browser tools, report `[READY]` and move straight to CV setup.

If browser control is missing, preview the exact OS-appropriate change for the detected harness:
```bash
<python> <skill_dir>/scripts/doctor.py --configure-browser --harness <detected_harness>
```
Show the previewed command or config snippet to the user (noting that Playwright MCP requires **Node.js 20+**, e.g. `winget install OpenJS.NodeJS.LTS` on Windows or `brew install node` on macOS) and offer three choices:
- **Enable now (`--apply`):** Re-run with `--apply` (writes a `.bak` backup first, is idempotent, and automatically uses `cmd /c npx` on Windows JSON/TOML configs so Electron apps like Claude Desktop and Cursor find `npx` reliably). Tell the user to restart their client if an MCP config file changed.
- **Use native browser extension / built-in browser** (for harnesses that support it below).
- **Skip for now -> Copy-Ready Assisted Mode:** Start immediately with zero browser setup.

### Harness-Specific Notes

- **OpenAI Codex Desktop App (Windows & macOS):** Includes a built-in in-app browser—usually the easiest option for non-technical users. Ask the user to sign into job portals inside the in-app browser.
- **OpenAI Codex CLI:** `codex mcp add playwright -- npx -y @playwright/mcp@latest` or `[mcp_servers.playwright]` in `~/.codex/config.toml` (auto-handled by `doctor.py --configure-browser --harness codex --apply`).
- **Claude Code:**
  - *Best for logged-in portals on native macOS & Windows:* install the **Claude in Chrome** extension and launch `claude --chrome`. *(Note: `claude --chrome` does not work inside WSL—use Playwright MCP or native Windows/macOS Claude Code instead.)*
  - *Playwright MCP (requires Node.js 20+):* `claude mcp add --scope user playwright -- npx -y @playwright/mcp@latest`, restart, and verify with `/mcp`.
- **Claude Desktop (macOS / Windows / Linux):** Auto-handled by `doctor.py --configure-browser --harness claude-desktop --apply` (updates `claude_desktop_config.json`, using `cmd /c npx` on Windows). Restart Claude Desktop after applying.
- **Cursor:** Auto-handled by `doctor.py --configure-browser --harness cursor --apply` (`~/.cursor/mcp.json` or `.cursor/mcp.json`), or via Settings -> MCP -> Add new MCP Server.
- **T3 Code:** Native `preview_*` tools (`preview_status` -> `preview_open`) are built in and shared with the user. If an extra MCP server is desired, use T3 Code's `t3_mcp_server_update` tool rather than editing `settings.json`.
- **Antigravity IDE / CLI:** Open **Manage MCP Servers** -> **View raw config** and add `mcpServers.playwright`, or run `doctor.py --configure-browser --harness antigravity --apply`.
- **CLI Fallback (`agent-browser`):** If `doctor.py` detects `agent-browser` on PATH, the agent can drive browser sessions via `agent-browser --help`.

## Step 3: Copy-Ready Assisted Mode (Graceful Degradation)

When browser automation is unavailable or declined:
1. Search postings via web search or take pasted job descriptions / URLs.
2. Run the same fit check, CV tailoring, provenance diff, and interview-probe generation.
3. Write a crisp **Copy-Ready Application Packet** to `applications/<slug>/packet.md` with the exact PDF file path and ready-to-paste short answers in the posting's language.
4. Record the role in `applications.json` as `awaiting_human_submit` until the user confirms submission.
