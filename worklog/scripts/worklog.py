#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["duckdb==2.0.0"]
# ///
"""
worklog.py — query Claude Code transcripts as a work history.

A persistent, incrementally-built DuckDB index of *distilled* transcript events
feeds three retrieval shapes. The script is LLM-free and deterministic; synthesis
is done by the caller (the `worklog` agent) or, headless, by `report --summarize`
shelling out to `claude -p`.

Subcommands (all auto-refresh the index first; all accept --json):
  index                                build/refresh the index
  report  --since --until [--summarize]   what you worked on in a window
  search  QUERY [--since]                 sessions matching a topic, ranked (BM25)
  task    QUERY                           full dossier for a task across all history
  triage  --since [--threshold]           optional Gemini Decision 2 pre-filter for Mode 6

Index: ~/.claude/worklog.duckdb   Transcripts: ~/.claude/projects/**/*.jsonl
Ranking uses DuckDB's FTS (BM25) when available, falling back to keyword counts offline.

When `atuin` (18.25+, with thread capture) is on PATH, the index also takes the
threads atuin holds that this machine has no transcript for: Codex threads and
threads synced from other machines. Their events have path `atuin:<atuin id>`;
read one whole with `atuin threads show <id>`. Without atuin, or with
WORKLOG_ATUIN=0, only the Claude transcripts are indexed, exactly as before.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb

PROJECTS = Path.home() / ".claude" / "projects"
# DB location is overridable so the nix wrapper can point it at the XDG cache
# while the uv/non-nix path keeps the default under ~/.claude.
DB_PATH = Path(os.environ.get("WORKLOG_DB", Path.home() / ".claude" / "worklog.duckdb"))
SCHEMA_VERSION = 5          # bump to force a full rebuild on distillation changes
TEXT_CAP = 4000
HAY_CAP = 8000

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
READ_TOOLS = {"Read", "NotebookRead"}
# Claude's Bash plus Codex's shell tools; Codex may pass the command as argv.
SHELL_TOOLS = {"Bash", "bash", "Shell", "shell", "exec_command", "local_shell"}
# Files an apply_patch (Codex) adds, updates or deletes.
_PATCH_FILE = re.compile(r"\*\*\* (?:Add|Update|Delete) File: ([^\s\"\\]+)")

# Slash-command plumbing and harness-injected blocks that the transcript records
# as "user" turns but which carry no work-log signal.
_NOISE_BLOCK = re.compile(
    r"<(command-[\w-]+|local-command-[\w-]+)>.*?</\1>", re.S | re.I)
_NOISE_TAG = re.compile(
    r"</?(?:command-[\w-]+|local-command-[\w-]+|system-reminder)[^>]*>", re.I)
_SYS_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S | re.I)

SCHEMA = """
CREATE SEQUENCE IF NOT EXISTS events_id_seq;
CREATE TABLE IF NOT EXISTS events (
    id BIGINT DEFAULT nextval('events_id_seq'),
    path VARCHAR, session VARCHAR, project VARCHAR, branch VARCHAR,
    ts VARCHAR, role VARCHAR, is_sidechain BOOLEAN,
    text VARCHAR, edits VARCHAR, reads VARCHAR, commands VARCHAR, tools VARCHAR, hay VARCHAR,
    event_uuid VARCHAR, user_kind VARCHAR, tool_ids VARCHAR, path_refs VARCHAR
);
CREATE TABLE IF NOT EXISTS titles   (session VARCHAR PRIMARY KEY, title VARCHAR);
CREATE TABLE IF NOT EXISTS ingested (path VARCHAR PRIMARY KEY, mtime DOUBLE, size BIGINT);
CREATE TABLE IF NOT EXISTS meta     (k VARCHAR PRIMARY KEY, v VARCHAR);
-- Audit annotations survive transcript/schema rebuilds. Hosts are explicitly
-- recorded, never guessed from a laptop issuing an SSH command.
CREATE TABLE IF NOT EXISTS session_runs (
    session VARCHAR PRIMARY KEY, execution_host VARCHAR, task_id VARCHAR,
    fallback_reason VARCHAR
);
CREATE TABLE IF NOT EXISTS repositories (root VARCHAR PRIMARY KEY);
-- Cached optional decision-model triage scores survive index rebuilds.
CREATE TABLE IF NOT EXISTS triage_scores (
    turn_key VARCHAR, model VARCHAR, prompt_version VARCHAR,
    p_qual DOUBLE, p_conf DOUBLE, p_paste DOUBLE, score DOUBLE,
    input_tokens BIGINT, scored_at VARCHAR,
    PRIMARY KEY (turn_key, model, prompt_version)
);
"""
INSERT_COLS = "path,session,project,branch,ts,role,is_sidechain,text,edits,reads,commands,tools,hay,event_uuid,user_kind,tool_ids,path_refs"

FTS_OK = False


# ----------------------------------------------------------------------------- time
def parse_since(s: str) -> datetime:
    now = datetime.now(timezone.utc)
    if m := re.fullmatch(r"(\d+)\s*([hdw])", s.strip(), re.I):
        n, u = int(m.group(1)), m.group(2).lower()
        return now - {"h": timedelta(hours=n), "d": timedelta(days=n), "w": timedelta(weeks=n)}[u]
    return parse_iso(s)


def parse_iso(s: str) -> datetime:
    try:
        dt = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except ValueError:
        sys.exit(f"error: cannot parse date {s!r} (use ISO, or 7d/2w/12h)")
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def short_path(cwd: str) -> str:
    home = str(Path.home())
    if not cwd:
        return "(unknown)"
    return "~" + cwd[len(home):] if cwd == home or cwd.startswith(home + "/") else cwd


# ----------------------------------------------------------------------------- distill
def strip_noise(text: str) -> str:
    text = _SYS_REMINDER.sub(" ", text)
    text = _NOISE_BLOCK.sub(" ", text)
    text = _NOISE_TAG.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def unpack(content) -> tuple[str, list[str], list[str], list[str], list[str]]:
    if isinstance(content, str):
        return content.strip(), [], [], [], []
    if not isinstance(content, list):
        return "", [], [], [], []
    prose, edits, reads, cmds, tools = [], [], [], [], []
    for b in content:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text":
            prose.append(b.get("text", ""))
        elif b.get("type") == "tool_use":
            name, inp = b.get("name"), (b.get("input") or {})
            if name:
                tools.append(name)  # every tool, incl. MCP, which the lists below don't cover
            fp = inp.get("file_path") or inp.get("notebook_path")
            if name in EDIT_TOOLS and fp:
                edits.append(fp)
            elif name in READ_TOOLS and fp:
                reads.append(fp)
            elif name == "apply_patch":
                edits += _PATCH_FILE.findall(str(inp.get("patch") or inp.get("input") or ""))
            elif name in SHELL_TOOLS:
                command = inp.get("command") or inp.get("cmd")
                if isinstance(command, list):
                    command = " ".join(str(c) for c in command)
                if isinstance(command, str):
                    cmds.append(command)
    return " ".join(p for p in prose if p).strip(), edits, reads, cmds, tools


def user_kind(event: dict, content, prose: str) -> str:
    """Separate human requests from tool results, SDK jobs and harness messages."""
    if event.get("type") != "user":
        return ""
    if isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in content
    ):
        return "tool_result"
    if event.get("isSidechain"):
        return "agent"
    if prose.startswith("[Request interrupted by user"):
        return "system"
    origin = event.get("origin") or {}
    kind = origin.get("kind", "") if isinstance(origin, dict) else ""
    if event.get("isMeta") or event.get("isCompactSummary") or event.get("promptSource") == "system":
        return "system"
    if kind == "human" or event.get("turnOrigin") == "human":
        return "human"
    if event.get("promptSource") == "sdk" or event.get("turnOrigin") == "sdk":
        return "sdk"
    if kind or re.match(r"\s*<(task-notification|agent-message|cross-session-message)", prose):
        return "system"
    return "human" if prose else "system"


def tool_provenance(content, cwd: str) -> tuple[list[str], list[dict]]:
    """Keep tool IDs and explicit path arguments without copying file bodies.

    Search roots and generic MCP path arguments are references, not proof of a
    file read. Shell paths are extracted separately by the SQL audit and remain
    explicitly labelled as lexical references.
    """
    ids, refs = [], []
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict) or b.get("type") != "tool_use":
            continue
        ids.append(b.get("id", ""))
        name, inp = b.get("name", ""), b.get("input") or {}
        access = "write" if name in EDIT_TOOLS else "read" if name in READ_TOOLS else "reference"
        if name in {"Glob", "Grep"}:
            refs.append({"tool": name, "path": inp.get("path") or cwd, "access": "search"})
        elif name == "apply_patch":
            for p in _PATCH_FILE.findall(str(inp.get("patch") or inp.get("input") or "")):
                refs.append({"tool": name, "path": p, "access": "write"})
        else:
            for key in ("file_path", "notebook_path", "path", "paths", "directory", "root_path"):
                value = inp.get(key)
                for p in value if isinstance(value, list) else [value]:
                    if isinstance(p, str) and p:
                        refs.append({"tool": name, "path": p, "access": access})
    return ids, refs


def distill_file(path: Path) -> tuple[list[tuple], tuple[str, str] | None]:
    rows: list[tuple] = []
    title = None
    stem = path.stem
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                e = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue
            typ = e.get("type")
            if typ == "ai-title":
                title = (e.get("sessionId", stem), e.get("aiTitle", ""))
                continue
            if typ not in ("user", "assistant"):
                continue
            ts = e.get("timestamp")
            if not ts:
                continue
            msg = e.get("message")
            content = msg.get("content") if isinstance(msg, dict) else msg
            prose, edits, reads, cmds, tools = unpack(content)
            kind = user_kind(e, content, prose)
            tool_ids, path_refs = tool_provenance(content, e.get("cwd", ""))
            prose = strip_noise(prose)
            if not (prose or edits or reads or cmds or tools or kind in {"tool_result", "human"}):
                continue  # pure slash-command / system-reminder turn -> drop
            project = short_path(e.get("cwd", ""))
            hay = " ".join(filter(None, [
                prose, project, " ".join(edits), " ".join(reads), " ".join(cmds)]))[:HAY_CAP]
            rows.append((
                str(path), e.get("sessionId", stem), project, e.get("gitBranch", ""),
                ts, typ, bool(e.get("isSidechain", False) or "subagents" in path.parts), prose[:TEXT_CAP],
                json.dumps(edits), json.dumps(reads), json.dumps(cmds), json.dumps(tools), hay,
                e.get("uuid", ""), kind, json.dumps(tool_ids), json.dumps(path_refs),
            ))
    return rows, title


# ----------------------------------------------------------------------------- atuin
# Codex "code mode" runs a JS cell whose source calls exec_command({cmd:"..."})
# and apply_patch; pull those calls out as the tool calls they are.
_CODE_MODE_CMD = re.compile(r'exec_command\(\{\s*"?cmd"?\s*:\s*"((?:[^"\\]|\\.)*)"')


def atuin_bin() -> str | None:
    """The atuin executable, or None when it is absent or WORKLOG_ATUIN=0."""
    if os.environ.get("WORKLOG_ATUIN", "").lower() in {"0", "off", "false", "no"}:
        return None
    return shutil.which("atuin")


def _atuin(*args: str) -> str | None:
    """Run atuin; None if it fails (no daemon, an old atuin without threads)."""
    exe = atuin_bin()
    if not exe:
        return None
    try:
        p = subprocess.run([exe, *args], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


def _z(ts: str) -> str:
    """atuin's +00:00 timestamps in the Z form the transcripts use, so strings compare."""
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return ts or ""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _atuin_blocks(content) -> list[dict]:
    """Translate atuin content blocks into the transcript blocks unpack() reads."""
    out = []
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict):
            continue
        typ = b.get("type")
        if typ == "text":
            out.append({"type": "text", "text": b.get("text", "")})
        elif typ == "tool_result":
            out.append({"type": "tool_result", "tool_use_id": b.get("tool_use_id", "")})
        elif typ == "tool_call":
            raw, name = b.get("input"), b.get("name", "")
            inp = raw
            if isinstance(raw, str):
                try:
                    inp = json.loads(raw)
                except (json.JSONDecodeError, ValueError):
                    inp = None
            if not isinstance(inp, dict):
                inp = {"input": raw if isinstance(raw, str) else json.dumps(raw)}
            out.append({"type": "tool_use", "id": b.get("id", ""), "name": name, "input": inp})
            if name == "exec" and isinstance(raw, str):  # Codex code mode
                for cmd in _CODE_MODE_CMD.findall(raw):
                    try:
                        cmd = json.loads(f'"{cmd}"')
                    except (json.JSONDecodeError, ValueError):
                        pass
                    out.append({"type": "tool_use", "id": "", "name": "exec_command",
                                "input": {"cmd": cmd}})
                if _PATCH_FILE.search(raw):
                    out.append({"type": "tool_use", "id": "", "name": "apply_patch",
                                "input": {"patch": raw}})
    return out


def distill_atuin(lines: list[dict], key: str) -> tuple[list[tuple], tuple[str, str] | None]:
    """Distill one `atuin threads show --style ndjson` thread into index rows."""
    head = next((l for l in lines if l.get("kind") == "session"), {})
    session = head.get("session_id") or key
    sidechain = head.get("parent_kind") == "subagent"
    rows: list[tuple] = []
    for m in lines:
        if m.get("kind") != "message" or m.get("role") not in ("user", "assistant", "tool"):
            continue
        ts = m.get("timestamp")
        if not ts:
            continue
        # Tool results are user turns in Claude transcripts; keep that shape.
        typ = "assistant" if m["role"] == "assistant" else "user"
        content = _atuin_blocks(m.get("content"))
        cwd = m.get("cwd") or head.get("cwd") or ""
        prose, edits, reads, cmds, tools = unpack(content)
        kind = user_kind({"type": typ, "isSidechain": sidechain}, content, prose)
        tool_ids, path_refs = tool_provenance(content, cwd)
        prose = strip_noise(prose)
        if not (prose or edits or reads or cmds or tools or kind in {"tool_result", "human"}):
            continue
        project = short_path(cwd)
        hay = " ".join(filter(None, [
            prose, project, " ".join(edits), " ".join(reads), " ".join(cmds)]))[:HAY_CAP]
        rows.append((
            key, session, project, m.get("git_branch") or head.get("git_branch") or "",
            _z(ts), typ, sidechain, prose[:TEXT_CAP],
            json.dumps(edits), json.dumps(reads), json.dumps(cmds), json.dumps(tools), hay,
            m.get("id", ""), kind, json.dumps(tool_ids), json.dumps(path_refs),
        ))
    title = (session, head.get("title") or "") if head.get("title") else None
    return rows, title


def _ingest_atuin(con, prior: dict, local_sessions: set[str]) -> int:
    """Index atuin's threads that no local Claude transcript already covers."""
    listing = _atuin("threads", "list", "--style", "json")
    if listing is None:
        return 0
    try:
        threads = json.loads(listing)
    except (json.JSONDecodeError, ValueError):
        return 0
    changed = 0
    placeholders = ",".join("?" for _ in INSERT_COLS.split(","))
    for t in threads:
        if t.get("harness") == "claude-code" and t.get("session_id") in local_sessions:
            continue  # this machine's own transcript is the richer copy
        key = f"atuin:{t.get('atuin_id', '')}"
        try:
            stamp = datetime.fromisoformat(str(t.get("updated_at")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            stamp = 0.0
        if prior.get(key) == (stamp, t.get("message_count", 0)):
            continue
        shown = _atuin("threads", "show", t.get("atuin_id", ""), "--style", "ndjson")
        if shown is None:
            continue
        lines = []
        for line in shown.splitlines():
            try:
                lines.append(json.loads(line))
            except (json.JSONDecodeError, ValueError):
                continue
        rows, title = distill_atuin(lines, key)
        if not (title and title[1]) and rows and (preview := strip_noise(t.get("preview") or "")):
            title = (rows[0][1], preview[:80])  # Codex threads have no AI title
        con.execute("DELETE FROM events WHERE path = ?", [key])
        if rows:
            con.executemany(f"INSERT INTO events ({INSERT_COLS}) VALUES ({placeholders})", rows)
        if title and title[1]:
            con.execute("INSERT INTO titles VALUES (?,?) ON CONFLICT(session) "
                        "DO UPDATE SET title = excluded.title", list(title))
        con.execute("INSERT INTO ingested VALUES (?,?,?) ON CONFLICT(path) "
                    "DO UPDATE SET mtime = excluded.mtime, size = excluded.size",
                    [key, stamp, t.get("message_count", 0)])
        changed += 1
    return changed


def ensure_index(con) -> int:
    global FTS_OK
    con.execute("CREATE TABLE IF NOT EXISTS meta (k VARCHAR PRIMARY KEY, v VARCHAR)")
    cur = con.execute("SELECT v FROM meta WHERE k = 'schema_version'").fetchone()
    if cur is None or int(cur[0]) != SCHEMA_VERSION:
        for stmt in ("DROP TABLE IF EXISTS events", "DROP SEQUENCE IF EXISTS events_id_seq",
                     "DROP TABLE IF EXISTS titles", "DROP TABLE IF EXISTS ingested"):
            con.execute(stmt)
    con.execute(SCHEMA)
    con.execute("INSERT INTO meta VALUES ('schema_version', ?) "
                "ON CONFLICT(k) DO UPDATE SET v = excluded.v", [str(SCHEMA_VERSION)])
    con.execute("INSERT INTO meta VALUES ('home', ?) "
                "ON CONFLICT(k) DO UPDATE SET v = excluded.v", [str(Path.home())])

    prior = {r[0]: (r[1], r[2]) for r in con.execute("SELECT path, mtime, size FROM ingested").fetchall()}
    changed = 0
    local_sessions: set[str] = set()
    for p in PROJECTS.rglob("*.jsonl"):
        # Keep sidechains for quantitative audits; retrieval below excludes them
        # so worklog's own generated reports do not pollute search results.
        local_sessions.add(p.stem)
        st = p.stat()
        if prior.get(str(p)) == (st.st_mtime, st.st_size):
            continue
        rows, title = distill_file(p)
        con.execute("DELETE FROM events WHERE path = ?", [str(p)])
        if rows:
            placeholders = ",".join("?" for _ in INSERT_COLS.split(","))
            con.executemany(f"INSERT INTO events ({INSERT_COLS}) VALUES ({placeholders})", rows)
        if title and title[1]:
            con.execute("INSERT INTO titles VALUES (?,?) ON CONFLICT(session) "
                        "DO UPDATE SET title = excluded.title", list(title))
        con.execute("INSERT INTO ingested VALUES (?,?,?) ON CONFLICT(path) "
                    "DO UPDATE SET mtime = excluded.mtime, size = excluded.size",
                    [str(p), st.st_mtime, st.st_size])
        changed += 1
    changed += _ingest_atuin(con, prior, local_sessions)

    # Current filesystem evidence for the path audit; historical paths whose
    # checkout has disappeared remain unclassified rather than invented repos.
    for (project,) in con.execute("SELECT DISTINCT project FROM events").fetchall():
        if not project or project == "(unknown)":
            continue
        cwd = Path(project).expanduser()
        for directory in (cwd, *cwd.parents):
            if (directory / ".git").exists():
                con.execute("INSERT INTO repositories VALUES (?) ON CONFLICT DO NOTHING",
                            [short_path(str(directory))])
                break
    _ensure_fts(con, rebuild=changed > 0)
    return changed


def _ensure_fts(con, rebuild: bool) -> None:
    """Build/refresh the BM25 full-text index. Degrades to keyword fallback offline."""
    global FTS_OK
    # On nix, the store-resident duckdb can't write extensions next to itself;
    # point its extension cache at a writable dir before INSTALL/LOAD.
    if ext_dir := os.environ.get("WORKLOG_DUCKDB_EXTENSION_DIR"):
        con.execute(f"SET extension_directory = '{ext_dir}'")
    try:
        con.execute("INSTALL fts; LOAD fts;")
    except duckdb.Error:
        FTS_OK = False
        return
    FTS_OK = True
    if not rebuild:
        try:  # probe: does the index already exist?
            con.execute("SELECT fts_main_events.match_bm25(id, 'probe') FROM events LIMIT 1")
            return
        except duckdb.Error:
            pass
    con.execute("PRAGMA create_fts_index('events', 'id', 'hay', "
                "overwrite=1, stemmer='porter', stopwords='english', lower=1, strip_accents=1)")


# ----------------------------------------------------------------------------- helpers
def jl(s: str) -> list[str]:
    try:
        return json.loads(s) if s else []
    except (json.JSONDecodeError, ValueError):
        return []


def add_transcripts(con, items: list[dict]) -> list[dict]:
    """Set each item's `transcript`: its .jsonl path, or atuin:<id> for an atuin thread."""
    ids = list({i["session"] for i in items})
    if not ids:
        return items
    found = dict(con.execute(
        f"SELECT session, min(path) FROM events WHERE NOT is_sidechain "
        f"AND session IN ({','.join('?' for _ in ids)}) GROUP BY session", ids).fetchall())
    for i in items:
        i["transcript"] = found.get(i["session"], "")
    return items


def fetch_window(con, start: str, end: str) -> list[dict]:
    rows = con.execute(
        """SELECT e.session, e.project, e.branch, e.ts, e.role, e.is_sidechain,
                  e.text, e.edits, e.reads, e.commands, t.title
           FROM events e LEFT JOIN titles t USING(session)
           WHERE NOT e.is_sidechain AND e.user_kind NOT IN ('tool_result', 'system', 'agent')
             AND e.ts >= ? AND e.ts <= ? ORDER BY e.ts""",
        [start, end],
    ).fetchall()
    return [{"session": r[0], "project": r[1], "branch": r[2], "ts": r[3], "role": r[4],
             "sidechain": r[5], "text": r[6], "edits": jl(r[7]), "reads": jl(r[8]),
             "commands": jl(r[9]), "title": r[10]} for r in rows]


def group_sessions(events: list[dict]) -> list[dict]:
    sess: dict[str, dict] = {}
    for e in events:
        s = sess.setdefault(e["session"], {
            "session": e["session"], "title": e["title"] or "(untitled)",
            "project": e["project"], "branch": e["branch"], "sidechain": e["sidechain"],
            "t0": e["ts"], "t1": e["ts"], "asks": [], "edits": [], "reads": [], "commands": [],
        })
        s["t0"], s["t1"] = min(s["t0"], e["ts"]), max(s["t1"], e["ts"])
        s["edits"] += e["edits"]; s["reads"] += e["reads"]; s["commands"] += e["commands"]
        if e["title"]:
            s["title"] = e["title"]
        if e["role"] == "user" and e["text"]:
            s["asks"].append(e["text"])
    for s in sess.values():
        s["edits"] = sorted(set(s["edits"])); s["reads"] = sorted(set(s["reads"]))
    return sorted(sess.values(), key=lambda s: s["t0"])


# ----------------------------------------------------------------------------- report
def render_report(sessions: list[dict]) -> str:
    if not sessions:
        return "_No transcript activity in this window._"
    out = [f"# Work log — {len(sessions)} session(s)\n"]
    for s in sessions:
        span = f"{s['t0'][:16].replace('T', ' ')} → {s['t1'][11:16]}"
        tag = " · sidechain" if s["sidechain"] else ""
        out.append(f"## {s['title']}\n`{s['project']}` · `{s['branch']}` · {span}{tag}\n")
        for a in s["asks"][:12]:
            out.append(f"- {a[:160]}")
        if (more := len(s["asks"]) - 12) > 0:
            out.append(f"- _…+{more} more_")
        if s["edits"]:
            shown = ", ".join(f"`{Path(f).name}`" for f in s["edits"][:10])
            out.append(f"\n  **Edited:** {shown}{' +' + str(len(s['edits']) - 10) if len(s['edits']) > 10 else ''}")
        gits = [c for c in s["commands"] if c.strip().startswith("git ")][:6]
        if gits:
            out.append("  **Git:** " + "; ".join(g[:60] for g in gits))
        out.append("")
    return "\n".join(out)


def claude_summarize(text: str, instruction: str) -> str:
    prompt = f"{instruction}\n\n--- ACTIVITY LOG ---\n{text}"
    try:
        p = subprocess.run(["claude", "-p", prompt], capture_output=True, text=True, timeout=300)
    except FileNotFoundError:
        sys.exit("error: `claude` CLI not found on PATH for --summarize")
    except subprocess.TimeoutExpired:
        sys.exit("error: `claude -p` timed out")
    if p.returncode != 0:
        sys.exit(f"error: claude -p failed: {p.stderr.strip()[:300]}")
    return p.stdout.strip()


# ----------------------------------------------------------------------------- search / task
def score_sessions(con, query: str, since: str | None) -> dict[str, dict]:
    return _score_bm25(con, query, since) if FTS_OK else _score_like(con, query, since)


def _accumulate(sessions: dict, ev: dict, sc: float) -> None:
    s = sessions.setdefault(ev["session"], {
        "session": ev["session"], "title": ev["title"] or "(untitled)",
        "project": ev["project"], "branch": ev["branch"], "score": 0.0,
        "t0": ev["ts"], "t1": ev["ts"], "events": [],
    })
    s["score"] += sc
    s["t0"], s["t1"] = min(s["t0"], ev["ts"]), max(s["t1"], ev["ts"])
    s["events"].append(ev)


def _ev(r) -> dict:
    return {"session": r[0], "project": r[1], "branch": r[2], "ts": r[3], "role": r[4],
            "sidechain": r[5], "text": r[6], "edits": jl(r[7]), "reads": jl(r[8]),
            "commands": jl(r[9]), "title": r[10]}


def _score_bm25(con, query: str, since: str | None) -> dict[str, dict]:
    extra = "AND ts >= ?" if since else ""
    params = [query] + ([since] if since else [])
    rows = con.execute(
        f"""WITH scored AS (
              SELECT e.session, e.project, e.branch, e.ts, e.role, e.is_sidechain,
                     e.text, e.edits, e.reads, e.commands, t.title,
                     fts_main_events.match_bm25(e.id, ?) AS score
              FROM events e LEFT JOIN titles t USING(session)
              WHERE NOT e.is_sidechain AND e.user_kind NOT IN ('tool_result', 'system', 'agent'))
            SELECT * FROM scored WHERE score IS NOT NULL {extra}
            ORDER BY score DESC LIMIT 4000""",
        params,
    ).fetchall()
    sessions: dict[str, dict] = {}
    for r in rows:
        _accumulate(sessions, _ev(r), r[11])
    return sessions


def _score_like(con, query: str, since: str | None) -> dict[str, dict]:
    terms = [t.lower() for t in re.findall(r"\w+", query) if len(t) > 1]
    if not terms:
        sys.exit("error: empty query")
    extra = "AND e.ts >= ?" if since else ""
    params = terms + ([since] if since else [])
    rows = con.execute(
        f"""SELECT e.session, e.project, e.branch, e.ts, e.role, e.is_sidechain,
                   e.text, e.edits, e.reads, e.commands, t.title, lower(e.hay) AS hay
            FROM events e LEFT JOIN titles t USING(session)
            WHERE NOT e.is_sidechain AND e.user_kind NOT IN ('tool_result', 'system', 'agent')
              AND ({" OR ".join("hay LIKE '%'||?||'%'" for _ in terms)}) {extra}
            ORDER BY e.ts""",
        params,
    ).fetchall()
    sessions: dict[str, dict] = {}
    for r in rows:
        _accumulate(sessions, _ev(r), float(sum(1 for t in terms if t in r[11])))
    return sessions


def cmd_search(con, query: str, since: str | None, as_json: bool) -> None:
    ranked = sorted(score_sessions(con, query, since).values(), key=lambda s: -s["score"])[:15]
    if as_json:
        add_transcripts(con, ranked)
        for s in ranked:
            s["score"] = round(s["score"], 2)
            s["snippets"] = [e["text"][:200] for e in s["events"] if e["text"]][:4]
            del s["events"]
        print(json.dumps(ranked, indent=2)); return
    if not ranked:
        print(f"_No sessions matching {query!r}._"); return
    print(f"# Sessions matching {query!r} — {len(ranked)} hit(s)\n")
    for s in ranked:
        print(f"## {s['title']}  (score {s['score']:.1f})")
        print(f"`{s['project']}` · `{s['branch']}` · {s['t0'][:16].replace('T',' ')} → {s['t1'][:10]}\n")
        for e in s["events"][:3]:
            if e["text"]:
                print(f"- {e['text'][:160]}")
        print()


def cmd_task(con, query: str, as_json: bool) -> None:
    sessions = sorted(score_sessions(con, query, None).values(), key=lambda s: -s["score"])
    sessions = [s for s in sessions if s["score"] > 0][:20]
    timeline, edits, reads, cmds = [], {}, {}, []
    for s in sorted(sessions, key=lambda s: s["t0"]):
        for e in s["events"]:
            if e["text"]:
                timeline.append({"ts": e["ts"][:16], "project": e["project"],
                                 "role": e["role"], "text": e["text"][:220]})
            for f in e["edits"]:
                edits[f] = edits.get(f, 0) + 1
            for f in e["reads"]:
                reads[f] = reads.get(f, 0) + 1
            cmds += list(e["commands"])
    dossier = {
        "query": query,
        "sessions": add_transcripts(con, [
            {"session": s["session"], "title": s["title"], "project": s["project"],
             "branch": s["branch"], "from": s["t0"][:16], "to": s["t1"][:16],
             "score": round(s["score"], 2)} for s in sessions]),
        "timeline": timeline[:120],
        "files_edited": sorted(edits.items(), key=lambda kv: -kv[1])[:30],
        "files_read": sorted(reads.items(), key=lambda kv: -kv[1])[:40],
        "commands": cmds[:60],
    }
    if as_json:
        print(json.dumps(dossier, indent=2)); return
    print(f"# Task dossier — {query!r}\n")
    print(f"**{len(sessions)} relevant session(s)** across "
          f"{len({s['project'] for s in sessions})} project(s)\n")
    for s in dossier["sessions"]:
        print(f"- {s['title']} · `{s['project']}` · {s['from']} (score {s['score']})")
    print("\n## Files edited"); [print(f"- {f} ×{n}") for f, n in dossier["files_edited"][:15]]
    print("\n## Files read");   [print(f"- {f} ×{n}") for f, n in dossier["files_read"][:15]]
    print(f"\n## Timeline ({len(dossier['timeline'])} events)")
    for t in dossier["timeline"]:
        print(f"- {t['ts']} [{t['role']}] {t['text'][:140]}")


# ----------------------------------------------------------------------------- triage (optional)
DECISION_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/decisions"
DECISION_MODEL_DEFAULT = "gemini-decision-2"
TRIAGE_PROMPT_VERSION = "v2"
TRIAGE_DEFAULT_THRESHOLD = 0.15

_WAKE_HUMAN = re.compile(
    r"<wake\b[^>]*>.*?<message\b[^>]*\bfrom=[\"']human[\"'][^>]*>(.*?)</message>.*?</wake>",
    re.S | re.I,
)
_WAKE_ENVELOPE = re.compile(r"<wake\b[^>]*>(.*?)</wake>", re.S | re.I)

TRIAGE_QUESTIONS: dict[str, dict[str, str]] = {
    "quality_feedback": {
        "type": "noul",
        "instructions": (
            "Does this human turn express a correction, objection, preference, or explicit praise about "
            "the assistant's TEXT, EXPLANATION, CLARITY, WRITING STYLE, or VISUAL/UI/VIDEO/SLIDE/CHART/AUDIO "
            "output? Answer NO for routine acknowledgements ('ok', 'go ahead', 'thanks'), pure code/tooling/scope "
            "tasks unrelated to text or visuals, pasted agent briefs/handoffs, or replayed duplicate turns."
        ),
    },
    "actionable_confusion": {
        "type": "noul",
        "instructions": (
            "Does this human turn show confusion or an unactionable-reply gap caused by the assistant's "
            "previous reply — including: asking what an unexplained term, label, metric, or option means; "
            "asking for a missing literal command, file path, directory, or URL; asking how to run/test/open "
            "something; asking whether the work is done or whether the user needs to take action; or asking "
            "for a recommendation among unexplained choices? Answer NO for fresh top-level tasks, pasted agent "
            "handoffs, routine 'ok/proceed' replies, or pure new feature requests."
        ),
    },
    "is_pasted_or_replay": {
        "type": "noul",
        "instructions": (
            "Is this turn primarily a machine-written or agent-written handoff/brief/report pasted verbatim "
            "by the user (rather than the user's own reaction), OR a boilerplate automated/replayed turn?"
        ),
    },
}


def unwrap_wake(text: str) -> str:
    """Extract the inner human message from channel `<wake>` XML envelopes."""
    if not text or "<wake" not in text.lower():
        return text
    if m := _WAKE_HUMAN.search(text):
        return m.group(1).strip()
    if m := _WAKE_ENVELOPE.search(text):
        inner = re.sub(r"<[^>]+>", " ", m.group(1))
        return re.sub(r"\s+", " ", inner).strip()
    return text


def decision_model_name(override: str | None = None) -> str | None:
    """Return the configured decision model name, or None when disabled."""
    raw = override if override is not None else os.environ.get("WORKLOG_DECISION_MODEL", "")
    if raw.strip().lower() in {"0", "off", "false", "no"}:
        return None
    return raw.strip() or DECISION_MODEL_DEFAULT


def gemini_api_key() -> str | None:
    """Resolve an optional Gemini API key from env or WORKLOG_GEMINI_KEY_CMD.

    Never fails or touches the network when absent (for example on work machines).
    """
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = os.environ.get(var, "").strip()
        if val:
            return val
    cmd = os.environ.get("WORKLOG_GEMINI_KEY_CMD", "").strip()
    if not cmd:
        return None
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    val = p.stdout.strip()
    return val if p.returncode == 0 and val else None


def triage_score(p_qual: float, p_conf: float, p_paste: float) -> float:
    """Combine the three calibrated probabilities into one escalation score."""
    union = 1.0 - (1.0 - p_qual) * (1.0 - p_conf)
    return max(0.0, min(1.0, union * (1.0 - 0.7 * p_paste)))


def fetch_triage_turns(con, start: str, end: str) -> list[dict]:
    """Return human turns in [start, end] paired with the preceding assistant turn."""
    rows = con.execute(
        """SELECT e.session, e.project, e.branch, e.ts, e.role, e.text, e.user_kind, t.title
           FROM events e LEFT JOIN titles t USING(session)
           WHERE NOT e.is_sidechain AND e.user_kind NOT IN ('tool_result', 'system', 'agent')
             AND e.ts >= ? AND e.ts <= ?
           ORDER BY e.session, e.ts, e.id""",
        [start, end],
    ).fetchall()
    turns: list[dict] = []
    last_asst: dict[str, str] = {}
    turn_idx: dict[str, int] = {}
    for session, project, branch, ts, role, text, kind, title in rows:
        if role == "assistant":
            if text:
                last_asst[session] = text
            continue
        if role != "user" or kind != "human":
            continue
        user_text = unwrap_wake(text or "").strip()
        if not user_text:
            continue
        turn_idx[session] = turn_idx.get(session, 0) + 1
        key = hashlib.sha256(f"{session}\0{ts}\0{user_text}".encode("utf-8", errors="replace")).hexdigest()[:24]
        turns.append({
            "turn_key": key,
            "session": session,
            "title": title or "(untitled)",
            "project": project,
            "branch": branch,
            "ts": ts,
            "turn": turn_idx[session],
            "user_text": user_text,
            "prev_assistant": last_asst.get(session, ""),
        })
    return sorted(turns, key=lambda t: t["ts"])


def _triage_input_text(turn: dict) -> str:
    prev = turn.get("prev_assistant", "")
    if len(prev) > 1400:
        prev = prev[:700] + "\n...\n" + prev[-700:]
    user = turn.get("user_text", "")[:1200]
    parts = [f"Project: {turn.get('project', '')} | Turn #{turn.get('turn', 1)}"]
    if prev:
        parts.append(f"Previous assistant reply:\n{prev}")
    parts.append(f"User turn:\n{user}")
    return "\n\n".join(parts)[:2800]


def _call_gemini_decision(api_key: str, model: str, text: str, max_retries: int = 4) -> dict:
    payload = json.dumps({
        "model": model,
        "input": text,
        "questions": TRIAGE_QUESTIONS,
    }).encode("utf-8")
    last_err: Exception | None = None
    for attempt in range(max_retries):
        req = urllib.request.Request(
            DECISION_ENDPOINT,
            data=payload,
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            ans = data.get("answers") or {}
            p_qual = float(ans["quality_feedback"]["noul"])
            p_conf = float(ans["actionable_confusion"]["noul"])
            p_paste = float(ans["is_pasted_or_replay"]["noul"])
            usage = data.get("usage") or {}
            in_tok = int(usage.get("total_input_tokens") or 0)
            return {
                "p_qual": p_qual,
                "p_conf": p_conf,
                "p_paste": p_paste,
                "score": triage_score(p_qual, p_conf, p_paste),
                "input_tokens": in_tok,
            }
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code not in (408, 409, 429) and exc.code < 500:
                raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError) as exc:
            last_err = exc
        time.sleep(min(15.0, (1.5 ** attempt) + random.uniform(0.1, 0.4)))
    raise RuntimeError(f"Gemini Decisions API call failed after {max_retries} attempts: {last_err}")


def _group_triage_sessions(con, turns: list[dict], kept_keys: set[str], scores: dict[str, dict]) -> list[dict]:
    sess: dict[str, dict] = {}
    for t in turns:
        sid = t["session"]
        s = sess.setdefault(sid, {
            "session": sid,
            "title": t["title"],
            "project": t["project"],
            "branch": t["branch"],
            "t0": t["ts"],
            "t1": t["ts"],
            "total_turns": 0,
            "kept_turns": 0,
            "max_score": None,
            "turns": [],
        })
        s["t0"], s["t1"] = min(s["t0"], t["ts"]), max(s["t1"], t["ts"])
        s["total_turns"] += 1
        if t["turn_key"] not in kept_keys:
            continue
        sc = scores.get(t["turn_key"])
        score_val = round(sc["score"], 4) if sc else None
        if score_val is not None:
            s["max_score"] = score_val if s["max_score"] is None else max(s["max_score"], score_val)
        s["kept_turns"] += 1
        entry = {
            "turn_key": t["turn_key"],
            "ts": t["ts"],
            "turn": t["turn"],
            "text": t["user_text"][:400],
            "score": score_val,
        }
        if sc:
            entry["p_qual"] = round(sc["p_qual"], 4)
            entry["p_conf"] = round(sc["p_conf"], 4)
            entry["p_paste"] = round(sc["p_paste"], 4)
        s["turns"].append(entry)
    kept_sessions = [s for s in sess.values() if s["kept_turns"] > 0]
    add_transcripts(con, kept_sessions)
    kept_sessions.sort(key=lambda s: (-(s["max_score"] if s["max_score"] is not None else -1.0), s["t0"]))
    return kept_sessions


def triage_turns(
    con,
    start: str,
    end: str,
    threshold: float = TRIAGE_DEFAULT_THRESHOLD,
    model_override: str | None = None,
    workers: int = 10,
    limit: int = 0,
) -> dict:
    """Optionally score and filter human turns using Gemini Decision 2.

    When disabled or no API key is present, makes zero network calls and passes
    all turns through un-filtered so Mode 6 falls back cleanly.
    """
    turns = fetch_triage_turns(con, start, end)
    if limit > 0:
        turns = turns[:limit]
    model = decision_model_name(model_override)
    base = {
        "model": model or "off",
        "prompt_version": TRIAGE_PROMPT_VERSION,
        "threshold": threshold,
        "since": start,
        "until": end,
        "total_turns": len(turns),
        "cached_hits": 0,
        "api_calls": 0,
        "total_input_tokens": 0,
        "estimated_cost_usd": 0.0,
    }
    if model is None:
        kept_keys = {t["turn_key"] for t in turns}
        return {
            **base,
            "status": "disabled",
            "reason": "WORKLOG_DECISION_MODEL is disabled; returning all turns un-filtered.",
            "kept_turns": len(turns),
            "filtered_turns": 0,
            "filter_rate": 0.0,
            "sessions": _group_triage_sessions(con, turns, kept_keys, {}),
        }

    api_key = gemini_api_key()
    if not api_key:
        kept_keys = {t["turn_key"] for t in turns}
        return {
            **base,
            "status": "unavailable",
            "reason": "No GEMINI_API_KEY/GOOGLE_API_KEY or WORKLOG_GEMINI_KEY_CMD configured; returning all turns un-filtered.",
            "kept_turns": len(turns),
            "filtered_turns": 0,
            "filter_rate": 0.0,
            "sessions": _group_triage_sessions(con, turns, kept_keys, {}),
        }

    keys = list({t["turn_key"] for t in turns})
    scores: dict[str, dict] = {}
    if keys:
        rows = con.execute(
            f"""SELECT turn_key, p_qual, p_conf, p_paste, score, input_tokens
                FROM triage_scores
                WHERE model = ? AND prompt_version = ?
                  AND turn_key IN ({','.join('?' for _ in keys)})""",
            [model, TRIAGE_PROMPT_VERSION, *keys],
        ).fetchall()
        for k, pq, pc, pp, sc, tok in rows:
            scores[k] = {"p_qual": pq, "p_conf": pc, "p_paste": pp, "score": sc, "input_tokens": tok}

    cached_hits = sum(1 for t in turns if t["turn_key"] in scores)
    pending = [t for t in turns if t["turn_key"] not in scores]
    # Deduplicate identical turn_keys before calling the API.
    pending_unique: dict[str, dict] = {}
    for t in pending:
        pending_unique.setdefault(t["turn_key"], t)

    new_rows: list[tuple] = []
    api_tokens = 0
    if pending_unique:
        now_iso = iso_z(datetime.now(timezone.utc))
        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futs = {
                ex.submit(_call_gemini_decision, api_key, model, _triage_input_text(t)): key
                for key, t in pending_unique.items()
            }
            for fut in as_completed(futs):
                key = futs[fut]
                res = fut.result()
                scores[key] = res
                api_tokens += res["input_tokens"]
                new_rows.append((
                    key, model, TRIAGE_PROMPT_VERSION,
                    res["p_qual"], res["p_conf"], res["p_paste"], res["score"],
                    res["input_tokens"], now_iso,
                ))
        con.executemany(
            """INSERT INTO triage_scores
               (turn_key, model, prompt_version, p_qual, p_conf, p_paste, score, input_tokens, scored_at)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(turn_key, model, prompt_version) DO UPDATE SET
                 p_qual = excluded.p_qual, p_conf = excluded.p_conf, p_paste = excluded.p_paste,
                 score = excluded.score, input_tokens = excluded.input_tokens, scored_at = excluded.scored_at""",
            new_rows,
        )

    kept_keys = {t["turn_key"] for t in turns if scores[t["turn_key"]]["score"] >= threshold}
    kept_count = sum(1 for t in turns if t["turn_key"] in kept_keys)
    filtered_count = len(turns) - kept_count
    filter_rate = round(filtered_count / len(turns), 4) if turns else 0.0
    return {
        **base,
        "status": "ok",
        "kept_turns": kept_count,
        "filtered_turns": filtered_count,
        "filter_rate": filter_rate,
        "cached_hits": cached_hits,
        "api_calls": len(pending_unique),
        "total_input_tokens": api_tokens,
        "estimated_cost_usd": round(api_tokens * 0.10 / 1_000_000.0, 4),
        "sessions": _group_triage_sessions(con, turns, kept_keys, scores),
    }


def render_triage(res: dict) -> str:
    header = (
        f"# Worklog triage ({res['status']}) — {res['kept_turns']}/{res['total_turns']} turn(s) kept "
        f"({res['filter_rate']*100:.1f}% filtered, threshold {res['threshold']:.2f})\n"
    )
    out = [header]
    if res["status"] != "ok":
        out.append(f"_{res.get('reason', '')}_\n")
    else:
        out.append(
            f"model=`{res['model']}` · cached={res['cached_hits']} · api_calls={res['api_calls']} · "
            f"tokens={res['total_input_tokens']} (~${res['estimated_cost_usd']:.4f})\n"
        )
    for s in res["sessions"]:
        score_txt = f" · max={s['max_score']:.2f}" if s["max_score"] is not None else ""
        out.append(f"## {s['title']} ({s['kept_turns']}/{s['total_turns']} turns{score_txt})")
        out.append(f"`{s['project']}` · `{s['branch']}` · `{s['transcript']}`\n")
        for t in s["turns"][:8]:
            sc = f"[{t['score']:.2f}] " if t["score"] is not None else ""
            out.append(f"- {sc}{t['ts'][:16]} {t['text'][:160]}")
        if (more := len(s["turns"]) - 8) > 0:
            out.append(f"- _…+{more} more_")
        out.append("")
    return "\n".join(out)


# ----------------------------------------------------------------------------- main
def main() -> None:
    """Parse args, refresh the index, and dispatch to the requested subcommand.

    Connects to the DuckDB index (creating/migrating it as needed via
    `ensure_index`), then routes to one of `index`, `report`, `search`, or
    `task`. Every path auto-refreshes the index first, so the data is current
    regardless of which subcommand runs.
    """
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index", help="build/refresh the index")
    rp = sub.add_parser("report", help="what you worked on in a time window")
    rp.add_argument("--since", default="7d"); rp.add_argument("--until", default=None)
    rp.add_argument("--summarize", action="store_true"); rp.add_argument("--json", action="store_true")
    se = sub.add_parser("search", help="sessions matching a topic")
    se.add_argument("query"); se.add_argument("--since", default=None); se.add_argument("--json", action="store_true")
    tk = sub.add_parser("task", help="full dossier for a task")
    tk.add_argument("query"); tk.add_argument("--json", action="store_true")
    tr = sub.add_parser("triage", help="optional Gemini Decision 2 pre-filter for Mode 6")
    tr.add_argument("--since", default="7d"); tr.add_argument("--until", default=None)
    tr.add_argument("--threshold", type=float, default=TRIAGE_DEFAULT_THRESHOLD)
    tr.add_argument("--model", default=None)
    tr.add_argument("--workers", type=int, default=10)
    tr.add_argument("--limit", type=int, default=0)
    tr.add_argument("--json", action="store_true")

    args = ap.parse_args()
    con = duckdb.connect(str(DB_PATH))
    changed = ensure_index(con)

    if args.cmd == "index":
        n = con.execute("SELECT count(*) FROM events").fetchone()[0]
        rank = "BM25" if FTS_OK else "keyword-fallback"
        threads = con.execute("SELECT count(*) FROM ingested WHERE path LIKE 'atuin:%'").fetchone()[0]
        source = f"atuin={threads} thread(s)" if atuin_bin() else "atuin=off"
        print(f"indexed: {changed} file(s) refreshed · {n} events · {source} · "
              f"ranking={rank} · {DB_PATH}")
    elif args.cmd == "report":
        since = parse_since(args.since)
        until = parse_iso(args.until) if args.until else datetime.now(timezone.utc)
        sessions = group_sessions(fetch_window(con, iso_z(since), iso_z(until)))
        if args.json:
            print(json.dumps(add_transcripts(con, sessions), indent=2))
        elif args.summarize:
            print(claude_summarize(render_report(sessions),
                  "Turn this developer activity log into a crisp standup report grouped by "
                  "project/theme. Lead with accomplishments, past tense, no filler."))
        else:
            print(render_report(sessions))
    elif args.cmd == "search":
        since = iso_z(parse_since(args.since)) if args.since else None
        cmd_search(con, args.query, since, args.json)
    elif args.cmd == "task":
        cmd_task(con, args.query, args.json)
    elif args.cmd == "triage":
        since = parse_since(args.since)
        until = parse_iso(args.until) if args.until else datetime.now(timezone.utc)
        res = triage_turns(
            con,
            iso_z(since),
            iso_z(until),
            threshold=args.threshold,
            model_override=args.model,
            workers=args.workers,
            limit=args.limit,
        )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(render_triage(res))


if __name__ == "__main__":
    main()
