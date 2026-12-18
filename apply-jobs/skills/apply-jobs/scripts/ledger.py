#!/usr/bin/env python3
"""Local-first explicit state-machine ledger for the apply-jobs skill.

Stores every application in an atomic JSON ledger (`applications.json`), prevents
duplicate applications via idempotent upsert, answers post-application recall queries
("who is company X and which CV did we send?"), and renders a clean local HTML review board.
Cross-platform UTF-8 safe (Windows, macOS, Linux).
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

VALID_STATES: tuple[str, ...] = (
    "discovered",
    "skipped",
    "tailored",
    "draft_filled",
    "awaiting_human_submit",
    "awaiting_verification",
    "uncertain_submit",
    "submitted",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
)

TRACKING_QUERY_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "source",
    "gh_src",
    "lever-source",
    "trk",
    "trackingid",
}


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "item"


def normalize_url(url: str) -> str:
    url = url.strip()
    if not url:
        return ""
    parsed = urllib.parse.urlsplit(url)
    query_pairs = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in TRACKING_QUERY_PARAMS
    ]
    clean_query = urllib.parse.urlencode(query_pairs)
    clean_path = parsed.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), clean_path, clean_query, ""))


def dedupe_key(company: str, role: str) -> str:
    return f"{slugify(company)}::{slugify(role)}"


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_ledger(ledger_path: Path) -> dict[str, Any]:
    if not ledger_path.is_file():
        return {"schema_version": 1, "created_at": now_iso(), "updated_at": now_iso(), "applications": []}
    data = json.loads(ledger_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("applications"), list):
        raise ValueError(f"Malformed ledger file: {ledger_path}")
    return data


def cmd_init(workspace: Path) -> int:
    for subdir in ("original-cv", "cvs", "applications", "evidence"):
        (workspace / subdir).mkdir(parents=True, exist_ok=True)
    ledger_path = workspace / "applications.json"
    if not ledger_path.is_file():
        atomic_write_json(ledger_path, load_ledger(ledger_path))
    profile_path = workspace / "profile.yaml"
    example_profile = Path(__file__).resolve().parent.parent / "templates/profile.example.yaml"
    if not profile_path.is_file() and example_profile.is_file():
        profile_path.write_text(example_profile.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"Workspace ready: {workspace}")
    return 0


def find_existing(apps: list[dict[str, Any]], company: str, role: str, url: str) -> dict[str, Any] | None:
    norm_url = normalize_url(url)
    dkey = dedupe_key(company, role)
    for app in apps:
        if norm_url and normalize_url(app.get("url", "")) == norm_url:
            return app
        if app.get("dedupe_key") == dkey:
            return app
    return None


def cmd_upsert(args: argparse.Namespace) -> int:
    if args.status not in VALID_STATES:
        raise ValueError(f"Invalid status {args.status!r}; expected one of: {', '.join(VALID_STATES)}")
    ledger_path = args.workspace / "applications.json"
    ledger = load_ledger(ledger_path)
    apps: list[dict[str, Any]] = ledger["applications"]

    existing = find_existing(apps, args.company, args.role, args.url or "")
    ts = now_iso()

    if existing is None:
        app_id = f"{slugify(args.company)}-{slugify(args.role)}"
        existing_ids = {a["id"] for a in apps}
        suffix = 2
        base_id = app_id
        while app_id in existing_ids:
            app_id = f"{base_id}-{suffix}"
            suffix += 1
        record: dict[str, Any] = {
            "id": app_id,
            "dedupe_key": dedupe_key(args.company, args.role),
            "company": args.company.strip(),
            "role": args.role.strip(),
            "url": (args.url or "").strip(),
            "location": (args.location or "").strip(),
            "status": args.status,
            "cv_file": (args.cv_file or "").strip(),
            "salary_entered": (args.salary or "").strip(),
            "company_summary": (args.summary or "").strip(),
            "notes": (args.notes or "").strip(),
            "evidence_path": (args.evidence or "").strip(),
            "interview_probes": list(args.probe or []),
            "created_at": ts,
            "updated_at": ts,
            "history": [{"status": args.status, "at": ts, "note": (args.notes or "created").strip()}],
        }
        apps.append(record)
        action = "created"
    else:
        record = existing
        prev_status = record.get("status")
        if args.url:
            record["url"] = args.url.strip()
        if args.location:
            record["location"] = args.location.strip()
        if args.cv_file:
            record["cv_file"] = args.cv_file.strip()
        if args.salary:
            record["salary_entered"] = args.salary.strip()
        if args.summary:
            record["company_summary"] = args.summary.strip()
        if args.notes:
            record["notes"] = args.notes.strip()
        if args.evidence:
            record["evidence_path"] = args.evidence.strip()
        if args.probe:
            record["interview_probes"] = list(args.probe)
        record["status"] = args.status
        record["updated_at"] = ts
        if prev_status != args.status or args.notes:
            record.setdefault("history", []).append(
                {"status": args.status, "at": ts, "note": (args.notes or f"{prev_status} -> {args.status}").strip()}
            )
        action = "updated"

    ledger["updated_at"] = ts
    atomic_write_json(ledger_path, ledger)
    print(json.dumps({"action": action, "id": record["id"], "status": record["status"]}, ensure_ascii=False))
    return 0


def cmd_lookup(args: argparse.Namespace) -> int:
    ledger = load_ledger(args.workspace / "applications.json")
    q = args.query.lower().strip()
    matches = []
    for app in ledger["applications"]:
        haystack = " ".join(
            [
                app.get("id", ""),
                app.get("company", ""),
                app.get("role", ""),
                app.get("location", ""),
                app.get("company_summary", ""),
                app.get("notes", ""),
                app.get("url", ""),
            ]
        ).lower()
        if q in haystack:
            matches.append(app)

    if args.json:
        print(json.dumps(matches, indent=2, ensure_ascii=False))
        return 0

    if not matches:
        print(f"No applications matched {args.query!r}.")
        return 0

    for app in matches:
        print(f"=== {app['company']} — {app['role']} [{app['status']}] ===")
        if app.get("location"):
            print(f"  Location: {app['location']}")
        if app.get("url"):
            print(f"  URL:      {app['url']}")
        if app.get("cv_file"):
            print(f"  CV sent:  {app['cv_file']}")
        if app.get("salary_entered"):
            print(f"  Salary:   {app['salary_entered']}")
        if app.get("company_summary"):
            print(f"  About:    {app['company_summary']}")
        if app.get("notes"):
            print(f"  Notes:    {app['notes']}")
        if app.get("evidence_path"):
            print(f"  Evidence: {app['evidence_path']}")
        if app.get("interview_probes"):
            print("  Likely interview probes:")
            for p in app["interview_probes"]:
                print(f"    - {p}")
        print(f"  Updated:  {app.get('updated_at', '')}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    ledger = load_ledger(args.workspace / "applications.json")
    apps = ledger["applications"]
    if args.status:
        apps = [a for a in apps if a.get("status") == args.status]
    if args.json:
        print(json.dumps(apps, indent=2, ensure_ascii=False))
        return 0
    if not apps:
        print("No applications recorded yet.")
        return 0
    for a in apps:
        print(f"[{a['status']:21s}] {a['company']} — {a['role']} ({a.get('cv_file') or 'no CV linked'})")
    return 0


def esc(v: Any) -> str:
    return html.escape(str(v or ""), quote=True)


def cmd_render_review(args: argparse.Namespace) -> int:
    ledger = load_ledger(args.workspace / "applications.json")
    apps = ledger["applications"]
    out_path = args.output or (args.workspace / "review.html")

    counts: dict[str, int] = {}
    for a in apps:
        st = a.get("status", "unknown")
        counts[st] = counts.get(st, 0) + 1

    badges = " ".join(
        f'<span class="pill"><strong>{esc(st)}</strong>: {cnt}</span>' for st, cnt in sorted(counts.items())
    )

    rows = []
    for a in sorted(apps, key=lambda x: x.get("updated_at", ""), reverse=True):
        url = a.get("url", "")
        safe_url = url if url.startswith(("http://", "https://")) else ""
        role_html = f'<a href="{esc(safe_url)}" target="_blank" rel="noopener">{esc(a["role"])}</a>' if safe_url else esc(a["role"])
        probes = a.get("interview_probes") or []
        probes_html = (
            "<ul>" + "".join(f"<li>{esc(p)}</li>" for p in probes) + "</ul>"
            if probes
            else ""
        )
        rows.append(
            "<tr>"
            f"<td><strong>{esc(a['company'])}</strong><br>{role_html}<br><small>{esc(a.get('location'))}</small></td>"
            f"<td><span class=\"status status-{esc(a['status'])}\">{esc(a['status'])}</span></td>"
            f"<td><code>{esc(a.get('cv_file') or '—')}</code></td>"
            f"<td>{esc(a.get('company_summary'))}<br><small>{esc(a.get('notes'))}</small>{probes_html}</td>"
            f"<td><small>{esc(a.get('updated_at', '')[:10])}</small></td>"
            "</tr>"
        )

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Job Application Ledger</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 24px auto; max-width: 1080px; padding: 0 16px; color: #1a1f24; background: #fafbfc; }}
    h1 {{ font-size: 1.5rem; margin-bottom: 6px; }}
    .meta {{ color: #57606a; font-size: 0.9rem; margin-bottom: 16px; }}
    .pills {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }}
    .pill {{ background: #ffffff; border: 1px solid #d0d7de; border-radius: 999px; padding: 4px 10px; font-size: 0.85rem; }}
    table {{ width: 100%; border-collapse: collapse; background: #ffffff; border: 1px solid #d0d7de; }}
    th, td {{ text-align: left; vertical-align: top; padding: 10px 12px; border-bottom: 1px solid #eaeef2; font-size: 0.92rem; }}
    th {{ background: #f6f8fa; font-weight: 600; }}
    .status {{ display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 0.8rem; font-weight: 600; background: #eaeef2; }}
    .status-submitted, .status-interview, .status-offer {{ background: #dafbe1; color: #116329; }}
    .status-awaiting_human_submit, .status-awaiting_verification, .status-uncertain_submit {{ background: #fff8c5; color: #7d4e00; }}
    .status-skipped, .status-rejected, .status-withdrawn {{ background: #f3f4f6; color: #57606a; }}
    code {{ font-size: 0.82rem; }}
    ul {{ margin: 6px 0 0 18px; padding: 0; font-size: 0.85rem; }}
  </style>
</head>
<body>
  <h1>Job Application Ledger</h1>
  <div class="meta">Updated {esc(ledger.get("updated_at", ""))} · {len(apps)} total record(s)</div>
  <div class="pills">{badges or '<span class="pill">No entries yet</span>'}</div>
  <table>
    <thead>
      <tr><th>Company &amp; Role</th><th>State</th><th>CV Attached</th><th>Summary, Notes &amp; Interview Probes</th><th>Updated</th></tr>
    </thead>
    <tbody>{"".join(rows) or '<tr><td colspan="5">No applications recorded yet.</td></tr>'}</tbody>
  </table>
</body>
</html>
"""
    out_path.write_text(doc, encoding="utf-8")
    print(f"Review board written: {out_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Local state-machine ledger for job applications.")
    parser.add_argument("--workspace", type=Path, default=Path.cwd(), help="Job-search workspace directory.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Initialize workspace directories and empty ledger.")

    p_up = sub.add_parser("upsert", help="Create or update an application idempotently.")
    p_up.add_argument("--company", required=True)
    p_up.add_argument("--role", required=True)
    p_up.add_argument("--status", required=True, choices=VALID_STATES)
    p_up.add_argument("--url", default="")
    p_up.add_argument("--location", default="")
    p_up.add_argument("--cv-file", default="")
    p_up.add_argument("--salary", default="")
    p_up.add_argument("--summary", default="")
    p_up.add_argument("--notes", default="")
    p_up.add_argument("--evidence", default="")
    p_up.add_argument("--probe", action="append", default=[], help="Repeatable likely interview probe.")

    p_lu = sub.add_parser("lookup", help="Find application details when a company replies.")
    p_lu.add_argument("query")
    p_lu.add_argument("--json", action="store_true")

    p_ls = sub.add_parser("list", help="List applications, optionally filtered by state.")
    p_ls.add_argument("--status", choices=VALID_STATES, default=None)
    p_ls.add_argument("--json", action="store_true")

    p_rev = sub.add_parser("render-review", help="Generate local HTML review board.")
    p_rev.add_argument("-o", "--output", type=Path, default=None)

    args = parser.parse_args()
    if args.command == "init":
        return cmd_init(args.workspace)
    if args.command == "upsert":
        return cmd_upsert(args)
    if args.command == "lookup":
        return cmd_lookup(args)
    if args.command == "list":
        return cmd_list(args)
    if args.command == "render-review":
        return cmd_render_review(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
