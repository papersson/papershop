"""Models by role: which command reads, watches and judges, as the user configures it.

STUDIO_HOME/models.json belongs to the user, like machine.json, and never to a video:

    {"roles": {
      "reader":  {"command": "...", "family": "a"},
      "watcher": {"command": "...", "family": "b", "video": true, "audio": true},
      "judge":   [{"command": "...", "family": "a"}, {"command": "...", "family": "b", "video": true}]
    }}

A command reads its prompt on standard input and prints its answer. `family` names the model family,
so a builder and its judges can differ when the user has more than one. `reader` falls back to
STUDIO_REVIEW_COMMAND, then to `claude -p`, so the story panel works as it always has. `watcher` and
`judge` have no default: when one is missing the kit says so, and the main session looks at frames
and sheets with its own agents, as it does without this file. The kit never assumes a model.
"""
import json
import os
import shlex

from .env import studio_home

ROLES = ("reader", "watcher", "judge")


def path():
    return studio_home() / "models.json"


def load():
    """{role: [entry, ...]} from models.json, or {} when there is none."""
    f = path()
    if not f.is_file():
        return {}
    try:
        data = json.loads(f.read_text())
    except (OSError, ValueError) as e:
        raise SystemExit(f"{f} is not readable JSON: {e}")
    roles = data.get("roles") if isinstance(data, dict) else None
    if not isinstance(roles, dict):
        raise SystemExit(f'{f} needs a "roles" object, such as {{"roles": {{"reader": {{"command": "claude -p"}}}}}}')
    out = {}
    for role, entries in roles.items():
        if role not in ROLES:
            raise SystemExit(f"{f}: unknown role {role!r}; the roles are {', '.join(ROLES)}")
        entries = entries if isinstance(entries, list) else [entries]
        for e in entries:
            if not isinstance(e, dict) or not isinstance(e.get("command"), str) or not e["command"].strip():
                raise SystemExit(f"{f}: each {role} needs a \"command\" string")
        out[role] = entries
    return out


def all(role):
    """Every configured entry for a role; the reader's fallback when none is configured."""
    entries = load().get(role, [])
    if not entries and role == "reader":
        entries = [{"command": os.environ.get("STUDIO_REVIEW_COMMAND") or "claude -p", "fallback": True}]
    return entries


def command(role):
    """The first command for a role as an argument list, or None when the role is not configured."""
    entries = all(role)
    return shlex.split(entries[0]["command"]) if entries else None


def different_family(role, than):
    """The entries for a role whose family differs from `than`, else all of them (one family is all
    the user has)."""
    entries = all(role)
    other = [e for e in entries if e.get("family") and e.get("family") != than]
    return other or entries


def describe():
    """Lines for preflight: each role and what it can do."""
    lines = []
    for role in ROLES:
        entries = all(role)
        if not entries:
            lines.append((role, "not configured: the main session looks with its own agents", False))
            continue
        for e in entries:
            can = [w for w in ("video", "audio") if e.get(w)]
            lines.append((role, f"{e['command']}" + (f" ({e['family']})" if e.get("family") else "")
                          + (f", can {' and '.join(can)}" if can else "") + (" (default)" if e.get("fallback") else ""), True))
    return lines


def can_watch():
    """Whether a configured watcher or judge takes video."""
    return any(e.get("video") for role in ("watcher", "judge") for e in all(role))
