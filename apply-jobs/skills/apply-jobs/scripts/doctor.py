#!/usr/bin/env python3
"""OS-aware & harness-aware capability preflight check and browser setup helper for apply-jobs.

Detects:
1. Host OS (Windows, macOS, Linux, WSL) and the exact working Python executable.
2. Which AI harness is currently running (Claude Code, Codex, Cursor, Antigravity,
   T3 Code, Claude Desktop, OpenCode, Windsurf, or unknown).
3. Local LaTeX compilers (xelatex, lualatex, tectonic, pdflatex) across macOS, Windows
   (MiKTeX, TeX Live, WinGet Tectonic), and Linux, plus Chrome/Edge/WeasyPrint fallback.
4. PDF verification tools (pdftotext, pdftoppm, pdfinfo).
5. Active browser tooling and MCP config files (read-only by default).

With `--configure-browser`, previews (`--dry-run`, default) or applies (`--apply`)
idempotent browser-automation configuration for the detected (or `--harness`-specified)
AI client—using Windows `cmd /c npx` wrapper automatically on Windows—and creates a
`.bak` backup before editing any config file.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def detect_platform_info() -> dict[str, Any]:
    """Detect OS, WSL status, architecture, and OS-native install guidance."""
    system = platform.system()  # Darwin | Windows | Linux
    release = platform.release()
    is_wsl = system == "Linux" and ("microsoft" in release.lower() or "wsl" in release.lower())

    if system == "Windows":
        os_family = "windows"
        python_hint = "py -3"
        latex_install = "winget install Tectonic.Tectonic  (lightweight ~15 MB) or winget install MiKTeX.MiKTeX"
        poppler_install = "winget install oschwartz10612.Poppler"
        node_install = "winget install OpenJS.NodeJS.LTS"
    elif system == "Darwin":
        os_family = "macos"
        python_hint = "python3"
        latex_install = "brew install tectonic  (lightweight ~15 MB) or brew install --cask basictex"
        poppler_install = "brew install poppler"
        node_install = "brew install node"
    else:
        os_family = "wsl" if is_wsl else "linux"
        python_hint = "python3"
        latex_install = "sudo apt install texlive-xetex texlive-latex-extra  (or cargo/brew install tectonic)"
        poppler_install = "sudo apt install poppler-utils"
        node_install = "Install Node.js 20+ via your package manager or nvm"

    return {
        "os": system,
        "os_family": os_family,
        "is_wsl": is_wsl,
        "release": release,
        "arch": platform.machine(),
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "python_command_hint": python_hint,
        "install_hints": {
            "latex": latex_install,
            "poppler": poppler_install,
            "node": node_install,
        },
    }


def detect_current_harness() -> dict[str, Any]:
    """Infer the active AI agent harness from runtime environment markers."""
    env = os.environ
    evidence: list[str] = []
    detected: list[str] = []

    if any(env.get(k) for k in ("T3CODE_THREAD_ID", "T3CODE_CLI_PATH", "T3_ACP_MCP_NODE", "T3_ACP_MCP_ENDPOINT")):
        detected.append("t3-code")
        evidence.append("T3 Code runtime environment variables present")

    if any(env.get(k) for k in ("ANTIGRAVITY_AGENT", "ANTIGRAVITY_APP_DATA_DIR", "ANTIGRAVITY_CONVERSATION_ID")):
        detected.append("antigravity")
        evidence.append("Antigravity runtime environment variables present")

    if any(env.get(k) for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")) or (
        env.get("CLAUDE_AGENT_SDK_VERSION") and "antigravity" not in detected and "t3-code" not in detected
    ):
        detected.append("claude-code")
        evidence.append("Claude Code environment markers present")

    if any(env.get(k) for k in ("CODEX_THREAD_ID", "CODEX_SANDBOX", "CODEX_CI", "CODEX_MANAGED_BY_NPM")):
        detected.append("codex")
        evidence.append("OpenAI Codex environment markers present")

    if any(env.get(k) for k in ("CURSOR_TRACE_ID", "CURSOR_AGENT")) or env.get("TERM_PROGRAM", "").lower() == "cursor":
        detected.append("cursor")
        evidence.append("Cursor IDE/Agent environment markers present")

    if any(env.get(k) for k in ("OPENCODE", "OPENCODE_SESSION_ID")):
        detected.append("opencode")
        evidence.append("OpenCode environment markers present")

    if any(env.get(k) for k in ("WINDSURF_SESSION_ID", "CODEIUM_WINDSURF")):
        detected.append("windsurf")
        evidence.append("Windsurf environment markers present")

    primary = detected[0] if detected else "unknown"
    return {
        "primary": primary,
        "all_detected": detected,
        "evidence": evidence,
    }


def find_latex_engines() -> list[dict[str, str]]:
    """Locate XeLaTeX, LuaLaTeX, Tectonic, and pdfLaTeX across macOS, Windows, and Linux."""
    candidates: list[tuple[str, str]] = []
    engine_names = ("xelatex", "lualatex", "tectonic", "pdflatex")

    for name in engine_names:
        found = shutil.which(name)
        if found:
            candidates.append((name, found))

    extra_dirs: list[Path] = []
    system = platform.system()
    if system == "Darwin":
        extra_dirs.extend([Path("/Library/TeX/texbin"), Path("/opt/homebrew/bin"), Path("/usr/local/bin")])
    elif system == "Linux":
        extra_dirs.extend([Path("/usr/local/texlive/bin"), Path("/usr/bin"), Path("/usr/local/bin")])
    elif system == "Windows":
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        if local_app:
            extra_dirs.append(Path(local_app) / "Programs/MiKTeX/miktex/bin/x64")
            extra_dirs.append(Path(local_app) / "Microsoft/WinGet/Links")
        extra_dirs.append(Path(prog_files) / "MiKTeX/miktex/bin/x64")
        for year in ("2026", "2025", "2024", "2023"):
            extra_dirs.append(Path(f"C:/texlive/{year}/bin/windows"))

    for d in extra_dirs:
        if not d.is_dir():
            continue
        for name in engine_names:
            exe = f"{name}.exe" if system == "Windows" else name
            p = d / exe
            if p.is_file():
                candidates.append((name, str(p)))

    rank = {n: i for i, n in enumerate(engine_names)}
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for name, path in sorted(candidates, key=lambda item: rank.get(item[0], 99)):
        resolved = str(Path(path).resolve()) if Path(path).exists() else path
        if resolved not in seen:
            seen.add(resolved)
            unique.append({"name": name, "path": path})
    return unique


def find_chromium_browsers() -> list[dict[str, str]]:
    """Locate Chrome/Chromium/Edge/Brave executables across macOS, Linux, and Windows."""
    candidates: list[tuple[str, str]] = []
    for name in (
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "microsoft-edge",
        "microsoft-edge-stable",
        "brave-browser",
        "chrome",
        "msedge",
    ):
        found = shutil.which(name)
        if found:
            candidates.append((name, found))

    system = platform.system()
    if system == "Darwin":
        mac_apps = [
            ("Google Chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            ("Chromium", "/Applications/Chromium.app/Contents/MacOS/Chromium"),
            ("Microsoft Edge", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            ("Brave Browser", "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
        ]
        for label, path in mac_apps:
            if Path(path).is_file():
                candidates.append((label, path))
    elif system == "Windows":
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        prog_files_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        win_paths = [
            ("Google Chrome", Path(prog_files) / "Google/Chrome/Application/chrome.exe"),
            ("Google Chrome", Path(prog_files_x86) / "Google/Chrome/Application/chrome.exe"),
            ("Google Chrome", Path(local_app) / "Google/Chrome/Application/chrome.exe"),
            ("Microsoft Edge", Path(prog_files_x86) / "Microsoft/Edge/Application/msedge.exe"),
            ("Microsoft Edge", Path(prog_files) / "Microsoft/Edge/Application/msedge.exe"),
            ("Brave Browser", Path(prog_files) / "BraveSoftware/Brave-Browser/Application/brave.exe"),
        ]
        for label, path in win_paths:
            if str(path) and path.is_file():
                candidates.append((label, str(path)))

    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for label, path in candidates:
        resolved = str(Path(path).resolve()) if Path(path).exists() else path
        if resolved not in seen:
            seen.add(resolved)
            unique.append({"name": label, "path": path})
    return unique


def claude_desktop_config_path() -> Path:
    home = Path.home()
    system = platform.system()
    if system == "Darwin":
        return home / "Library/Application Support/Claude/claude_desktop_config.json"
    if system == "Windows":
        appdata = os.environ.get("APPDATA", str(home / "AppData/Roaming"))
        return Path(appdata) / "Claude/claude_desktop_config.json"
    return home / ".config/Claude/claude_desktop_config.json"


def playwright_mcp_entry() -> dict[str, Any]:
    """Build OS-appropriate Playwright MCP server entry (cmd /c wrapper on Windows)."""
    if platform.system() == "Windows":
        return {"command": "cmd", "args": ["/c", "npx", "-y", "@playwright/mcp@latest"]}
    return {"command": "npx", "args": ["-y", "@playwright/mcp@latest"]}


def probe_mcp_browser_configs() -> list[dict[str, Any]]:
    """Inspect known AI client config files read-only for browser MCP entries."""
    home = Path.home()
    cwd = Path.cwd()

    config_candidates: list[tuple[str, Path]] = [
        ("claude-code (user)", home / ".claude.json"),
        ("claude-code (settings)", home / ".claude/settings.json"),
        ("claude-code (project)", cwd / ".mcp.json"),
        ("claude-desktop", claude_desktop_config_path()),
        ("codex (user)", home / ".codex/config.toml"),
        ("codex (project)", cwd / ".codex/config.toml"),
        ("cursor (user)", home / ".cursor/mcp.json"),
        ("cursor (project)", cwd / ".cursor/mcp.json"),
        ("antigravity (user)", home / ".gemini/antigravity/mcp_config.json"),
    ]

    browser_pattern = re.compile(r"(playwright|puppeteer|chrome-devtools|browser-use|browsermcp)", re.IGNORECASE)
    results: list[dict[str, Any]] = []

    for harness, path in config_candidates:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            results.append({"harness": harness, "path": str(path), "readable": False, "browser_mcp_detected": False})
            continue
        matches = sorted({m.group(1).lower() for m in browser_pattern.finditer(text)})
        results.append(
            {
                "harness": harness,
                "path": str(path),
                "readable": True,
                "browser_mcp_detected": bool(matches),
                "matched_keywords": matches,
            }
        )
    return results


def recommend_browser_action(harness: str, has_npx: bool, plat: dict[str, Any]) -> dict[str, Any]:
    """Return concrete OS- and harness-specific browser setup advice."""
    os_family = plat["os_family"]
    if harness == "t3-code":
        return {
            "auto_configurable": False,
            "mode": "native_builtin",
            "summary": "T3 Code provides built-in shared browser tools (`preview_status` / `preview_open`).",
            "steps": [
                "Use T3 Code's built-in `preview_*` browser tools directly (no MCP setup required).",
                "If you also want Playwright MCP attached inside T3 Code, use T3 Code's `t3_mcp_server_update` tool.",
            ],
        }
    if harness == "claude-code":
        chrome_note = (
            "Note: `claude --chrome` does not work inside WSL; use Playwright MCP or native Windows/macOS Claude Code."
            if os_family == "wsl"
            else "For logged-in portals: install the 'Claude in Chrome' extension and launch `claude --chrome`."
        )
        return {
            "auto_configurable": has_npx,
            "mode": "cli_or_extension",
            "summary": "Claude Code supports native `claude --chrome` (shares Chrome/Edge logins) or Playwright MCP.",
            "steps": [
                chrome_note,
                "For isolated browser automation: run `claude mcp add --scope user playwright -- npx -y @playwright/mcp@latest`, restart, and verify with `/mcp`.",
            ],
        }
    if harness == "codex":
        return {
            "auto_configurable": has_npx,
            "mode": "cli_or_toml",
            "summary": "Codex Desktop App includes a built-in browser; Codex CLI uses Playwright MCP in `~/.codex/config.toml`.",
            "config_path": str(Path.home() / ".codex/config.toml"),
            "steps": [
                "In Codex Desktop App: use the built-in in-app browser and sign in there.",
                "In Codex CLI: run `codex mcp add playwright -- npx -y @playwright/mcp@latest` (or patch `~/.codex/config.toml`).",
            ],
        }
    if harness == "cursor":
        return {
            "auto_configurable": has_npx,
            "mode": "json_config",
            "summary": "Cursor uses Playwright MCP via `~/.cursor/mcp.json` (or `.cursor/mcp.json`).",
            "config_path": str(Path.home() / ".cursor/mcp.json"),
            "steps": [
                "Add `playwright` to `~/.cursor/mcp.json` (automatically wrapped with `cmd /c` on Windows) or via Cursor Settings -> MCP.",
            ],
        }
    if harness == "claude-desktop":
        return {
            "auto_configurable": has_npx,
            "mode": "json_config",
            "summary": "Claude Desktop uses Playwright MCP via `claude_desktop_config.json`.",
            "config_path": str(claude_desktop_config_path()),
            "steps": [
                f"Add `playwright` under `mcpServers` in `{claude_desktop_config_path()}` and restart Claude Desktop.",
            ],
        }
    if harness == "antigravity":
        cfg = Path.home() / ".gemini/antigravity/mcp_config.json"
        return {
            "auto_configurable": has_npx and cfg.parent.exists(),
            "mode": "json_config",
            "summary": "Antigravity IDE/CLI supports Playwright MCP via Manage MCP Servers or `mcp_config.json`.",
            "config_path": str(cfg),
            "steps": [
                "Open Antigravity -> Manage MCP Servers -> View raw config, add `playwright`, and restart.",
            ],
        }
    return {
        "auto_configurable": False,
        "mode": "manual",
        "summary": "Unknown harness; check active session tools or configure `@playwright/mcp`.",
        "steps": [
            "See references/browser-setup.md for Claude Code, Codex, Cursor, Antigravity, and Claude Desktop setup.",
            "Or proceed immediately in Copy-Ready Assisted Mode without browser automation.",
        ],
    }


def upsert_json_mcp(config_path: Path, apply: bool) -> dict[str, Any]:
    """Idempotently add playwright MCP server to a JSON mcpServers file."""
    existing: dict[str, Any] = {}
    if config_path.is_file():
        existing = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(existing, dict):
            raise ValueError(f"Expected JSON object in {config_path}")

    servers = existing.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError(f"Expected `mcpServers` object in {config_path}")

    if "playwright" in servers:
        return {"status": "already_configured", "config_path": str(config_path), "entry": servers["playwright"]}

    new_entry = playwright_mcp_entry()
    if not apply:
        return {
            "status": "dry_run",
            "config_path": str(config_path),
            "planned_entry": {"mcpServers": {"playwright": new_entry}},
            "note": "Re-run with --apply after user confirmation to write this change.",
        }

    config_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = None
    if config_path.is_file():
        backup_path = config_path.with_suffix(config_path.suffix + ".bak")
        shutil.copy2(config_path, backup_path)

    servers["playwright"] = new_entry
    tmp = config_path.with_suffix(config_path.suffix + ".tmp")
    tmp.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, config_path)
    return {
        "status": "configured",
        "config_path": str(config_path),
        "backup_path": str(backup_path) if backup_path else None,
        "entry": new_entry,
        "next_step": "Restart your AI client so the new Playwright MCP server loads.",
    }


def upsert_codex_toml(config_path: Path, apply: bool) -> dict[str, Any]:
    """Idempotently add [mcp_servers.playwright] to Codex config.toml."""
    content = config_path.read_text(encoding="utf-8") if config_path.is_file() else ""
    if re.search(r"(?m)^\s*\[mcp_servers\.playwright\]\s*$", content):
        return {"status": "already_configured", "config_path": str(config_path)}

    entry = playwright_mcp_entry()
    args_toml = ", ".join(json.dumps(a) for a in entry["args"])
    block = f'\n[mcp_servers.playwright]\ncommand = {json.dumps(entry["command"])}\nargs = [{args_toml}]\n'

    if not apply:
        return {
            "status": "dry_run",
            "config_path": str(config_path),
            "planned_append": block.strip(),
            "note": "Re-run with --apply after user confirmation to write this change.",
        }

    config_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = None
    if config_path.is_file():
        backup_path = config_path.with_suffix(config_path.suffix + ".bak")
        shutil.copy2(config_path, backup_path)

    new_content = content.rstrip() + "\n" + block if content.strip() else block.lstrip()
    tmp = config_path.with_suffix(config_path.suffix + ".tmp")
    tmp.write_text(new_content, encoding="utf-8")
    os.replace(tmp, config_path)
    return {
        "status": "configured",
        "config_path": str(config_path),
        "backup_path": str(backup_path) if backup_path else None,
        "next_step": "Restart Codex CLI and run `/mcp` to verify Playwright is connected.",
    }


def configure_browser(harness: str, scope: str, apply: bool) -> dict[str, Any]:
    """Configure Playwright MCP for the chosen harness (dry-run by default)."""
    plat = detect_platform_info()
    if not shutil.which("npx") and harness not in ("t3-code",):
        return {
            "status": "missing_prerequisite",
            "harness": harness,
            "error": (
                f"Node.js / `npx` not found on PATH. Install it ({plat['install_hints']['node']}), "
                "or continue immediately in Copy-Ready Assisted Mode."
            ),
        }

    if harness == "t3-code":
        return {
            "status": "already_builtin",
            "harness": harness,
            "note": "T3 Code already provides native `preview_*` browser tools; no config file change needed.",
        }

    if harness == "claude-code":
        claude_bin = shutil.which("claude")
        if not claude_bin:
            target = (Path.cwd() / ".mcp.json") if scope == "project" else (Path.home() / ".claude.json")
            return upsert_json_mcp(target, apply=apply)
        entry = playwright_mcp_entry()
        cmd = [claude_bin, "mcp", "add", "--scope", scope, "playwright", "--", entry["command"], *entry["args"]]
        if not apply:
            return {
                "status": "dry_run",
                "harness": harness,
                "planned_command": " ".join(cmd),
                "note": "Re-run with --apply after user confirmation (or run `claude --chrome` for Chrome extension mode).",
            }
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        if proc.returncode != 0:
            raise RuntimeError(f"`claude mcp add` failed: {(proc.stderr or proc.stdout).strip()}")
        return {
            "status": "configured",
            "harness": harness,
            "command": " ".join(cmd),
            "stdout": proc.stdout.strip(),
            "next_step": "Restart Claude Code and verify with `/mcp`.",
        }

    if harness == "codex":
        codex_bin = shutil.which("codex")
        if codex_bin and scope == "user":
            entry = playwright_mcp_entry()
            cmd = [codex_bin, "mcp", "add", "playwright", "--", entry["command"], *entry["args"]]
            if not apply:
                return {
                    "status": "dry_run",
                    "harness": harness,
                    "planned_command": " ".join(cmd),
                    "note": "Re-run with --apply after user confirmation.",
                }
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            if proc.returncode == 0:
                return {
                    "status": "configured",
                    "harness": harness,
                    "command": " ".join(cmd),
                    "stdout": proc.stdout.strip(),
                    "next_step": "Restart Codex CLI and verify with `codex mcp list`.",
                }
        target = (Path.cwd() / ".codex/config.toml") if scope == "project" else (Path.home() / ".codex/config.toml")
        return upsert_codex_toml(target, apply=apply)

    if harness == "cursor":
        target = (Path.cwd() / ".cursor/mcp.json") if scope == "project" else (Path.home() / ".cursor/mcp.json")
        return upsert_json_mcp(target, apply=apply)

    if harness == "claude-desktop":
        return upsert_json_mcp(claude_desktop_config_path(), apply=apply)

    if harness == "antigravity":
        target = Path.home() / ".gemini/antigravity/mcp_config.json"
        return upsert_json_mcp(target, apply=apply)

    return {
        "status": "unsupported_harness",
        "harness": harness,
        "note": "Specify --harness one of: claude-code, claude-desktop, codex, cursor, antigravity, t3-code.",
    }


def run_probe() -> dict[str, Any]:
    plat = detect_platform_info()
    harness_info = detect_current_harness()
    latex_engines = find_latex_engines()
    chromium_browsers = find_chromium_browsers()
    weasyprint_path = shutil.which("weasyprint")

    pdftotext_path = shutil.which("pdftotext")
    pdftoppm_path = shutil.which("pdftoppm")
    pdfinfo_path = shutil.which("pdfinfo")

    node_path = shutil.which("node")
    npx_path = shutil.which("npx")
    agent_browser_path = shutil.which("agent-browser")
    playwright_cli_path = shutil.which("playwright")

    mcp_configs = probe_mcp_browser_configs()
    any_browser_mcp = any(c.get("browser_mcp_detected") for c in mcp_configs)

    if latex_engines:
        pdf_status = "ready_latex"
        pdf_engine = f"LaTeX ({latex_engines[0]['name']} at {latex_engines[0]['path']})"
    elif chromium_browsers:
        pdf_status = "fallback_html"
        pdf_engine = f"HTML/browser fallback ({chromium_browsers[0]['name']})"
    elif weasyprint_path:
        pdf_status = "fallback_html"
        pdf_engine = "WeasyPrint HTML fallback"
    else:
        pdf_status = "degraded"
        pdf_engine = "no local compiler (keep original PDF or print generated HTML to PDF)"

    recommendation = recommend_browser_action(harness_info["primary"], bool(npx_path), plat)

    return {
        "system": plat,
        "harness": harness_info,
        "cv_rendering": {
            "status": pdf_status,
            "recommended_engine": pdf_engine,
            "latex_engines": latex_engines,
            "chromium_browsers": chromium_browsers,
            "weasyprint": weasyprint_path,
            "latex_install_hint": plat["install_hints"]["latex"],
        },
        "pdf_verification": {
            "pdftotext": pdftotext_path,
            "pdftoppm": pdftoppm_path,
            "pdfinfo": pdfinfo_path,
            "ats_text_check_ready": bool(pdftotext_path),
            "visual_png_check_ready": bool(pdftoppm_path),
            "poppler_install_hint": plat["install_hints"]["poppler"],
        },
        "browser_automation": {
            "detected_on_disk": bool(agent_browser_path or any_browser_mcp),
            "recommendation": recommendation,
            "note": (
                "Check the active agent session's own tool list first: built-in browsers "
                "(T3 `preview_*`, Codex in-app browser, Claude `--chrome`) do not appear in config files."
            ),
            "node": node_path,
            "npx": npx_path,
            "agent_browser_cli": agent_browser_path,
            "playwright_cli": playwright_cli_path,
            "mcp_configs_inspected": mcp_configs,
        },
        "graceful_degradation": {
            "can_prepare_applications_without_browser": True,
            "can_keep_original_cv_without_latex": True,
        },
    }


def format_human(report: dict[str, Any]) -> str:
    sys_info = report["system"]
    har = report["harness"]
    cv = report["cv_rendering"]
    ver = report["pdf_verification"]
    br = report["browser_automation"]
    rec = br["recommendation"]

    lines: list[str] = [
        f"apply-jobs doctor ({sys_info['os_family']} / {sys_info['arch']}, Python {sys_info['python_version']})",
        "-" * 66,
        f"[PLATFORM] OS: {sys_info['os']} ({sys_info['os_family']}) | Python: {sys_info['python_command_hint']}",
        f"[HARNESS]  Detected client: {har['primary']}"
        + (f" ({', '.join(har['all_detected'])})" if len(har["all_detected"]) > 1 else ""),
    ]

    if cv["status"] == "ready_latex":
        lines.append(f"[READY]    LaTeX CV engine: {cv['recommended_engine']}")
    elif cv["status"] == "fallback_html":
        lines.append(f"[FALLBACK] LaTeX not installed; using {cv['recommended_engine']}")
        lines.append(f"           Install LaTeX ({sys_info['os_family']}): {cv['latex_install_hint']}")
    else:
        lines.append("[DEGRADED] No LaTeX or headless browser PDF engine found.")
        lines.append(f"           Install LaTeX ({sys_info['os_family']}): {cv['latex_install_hint']}")

    ver_parts = []
    if ver["ats_text_check_ready"]:
        ver_parts.append("pdftotext (ATS check)")
    if ver["visual_png_check_ready"]:
        ver_parts.append("pdftoppm (PNG preview)")
    if ver_parts:
        lines.append(f"[READY]    PDF checks: {', '.join(ver_parts)}")
    else:
        lines.append(f"[OPTIONAL] PDF checks: install poppler ({ver['poppler_install_hint']}).")

    detected_browser_hints: list[str] = []
    if br["agent_browser_cli"]:
        detected_browser_hints.append("agent-browser CLI")
    for cfg in br["mcp_configs_inspected"]:
        if cfg.get("browser_mcp_detected"):
            detected_browser_hints.append(f"{cfg['harness']} ({', '.join(cfg['matched_keywords'])})")

    if detected_browser_hints:
        lines.append(f"[DETECTED] Local browser tools: {'; '.join(detected_browser_hints)}")
    else:
        lines.append("[CHECK]    No local browser MCP detected in inspected config files.")
    lines.append(f"[BROWSER]  {rec['summary']}")
    if rec.get("auto_configurable"):
        lines.append(
            f"           Auto-setup available: run `{sys_info['python_command_hint']} doctor.py "
            f"--configure-browser --harness {har['primary']}` (preview first, add `--apply` with consent)."
        )

    lines.append("-" * 66)
    lines.append("Copy-ready assisted mode and keeping your original CV always work with zero extra tools.")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="OS- and harness-aware preflight check & browser setup helper.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output.")
    parser.add_argument(
        "--configure-browser",
        action="store_true",
        help="Preview (default) or apply browser MCP configuration for the detected/specified harness.",
    )
    parser.add_argument(
        "--harness",
        choices=["claude-code", "claude-desktop", "codex", "cursor", "antigravity", "t3-code"],
        default=None,
        help="Override detected AI harness for --configure-browser.",
    )
    parser.add_argument(
        "--scope",
        choices=["user", "project"],
        default="user",
        help="Config scope for --configure-browser (default: user).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually write config / run CLI setup (without --apply, --configure-browser is a safe dry-run).",
    )
    args = parser.parse_args()

    if args.configure_browser:
        target_harness = args.harness or detect_current_harness()["primary"]
        res = configure_browser(target_harness, scope=args.scope, apply=args.apply)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("status") not in ("missing_prerequisite", "unsupported_harness") else 1

    report = run_probe()
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(format_human(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
