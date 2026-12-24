"""Private, portable decision patterns. Only 'add' writes, always to a new file."""

import argparse
import json
import os
from pathlib import Path
import re
import sys


def directory():
    override = os.environ.get("PAPERSHOP_DECISIONS_DIR")
    if override is None:
        return Path.home() / ".papershop" / "decisions" / "patterns"
    if override == "off":
        return None
    if not Path(override).is_absolute():
        raise ValueError("PAPERSHOP_DECISIONS_DIR must be an absolute path or off")
    return Path(override)


def validate(data):
    fields = ("when", "evidence", "check")
    if not isinstance(data, dict) or set(data) != set(fields):
        raise ValueError("provide only when, evidence and check")
    for field in fields:
        value = data[field]
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 320
            or not value.isprintable()
        ):
            raise ValueError(f"{field} needs one short line (up to 320 characters)")
    return {field: data[field].strip() for field in fields}


def record(root, name):
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name) or len(name) > 64:
        raise ValueError("use a short lowercase pattern name with hyphens")
    path = root / f"{name}.json"
    if path.is_symlink() or re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[1-9]", name):
        raise ValueError("invalid pattern path")
    return path


def load(path):
    if not path.is_file() or path.stat().st_size > 8192:
        raise ValueError("expected a small pattern file")
    return validate(json.loads(path.read_text(encoding="utf-8")))


def emit(data):
    sys.stdout.buffer.write((json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="list names and matching situations")
    commands.add_parser("show", help="read one pattern").add_argument("name")
    commands.add_parser("add", help="read a generalized pattern from JSON on stdin").add_argument(
        "name"
    )
    args = parser.parse_args()
    try:
        root = directory()
        if root is None:
            if args.action == "list":
                emit([])
                return
            raise ValueError("local patterns disabled")
        if args.action == "list":
            index = []
            for path in sorted(root.glob("*.json")):
                try:
                    pattern = load(record(root, path.stem))
                except (ValueError, OSError):
                    print("Skipped an unreadable or invalid local pattern", file=sys.stderr)
                    continue
                index.append({"name": path.stem, "when": pattern["when"]})
            emit(index)
            return
        path = record(root, args.name)
        if args.action == "show":
            emit(load(path))
            return
        pattern = validate(json.load(sys.stdin.buffer))
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.fdopen(
            os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8"
        ) as file:
            json.dump(pattern, file, ensure_ascii=False, indent=2)
            file.write("\n")
        emit({"added": args.name})
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
