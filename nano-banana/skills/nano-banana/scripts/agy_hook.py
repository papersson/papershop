"""Temporary Antigravity workspace hook. Standard library only, no network."""

import hashlib
import json
import re
import sys
from pathlib import Path


def deny(reason):
    return {"decision": "deny", "reason": reason}


def record(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file)


def normalized(name):
    return name.replace("_", "").lower()


def guard(control, event):
    stage = event["hookEventName"]
    tool = event.get("toolCall", {})
    name = tool.get("name")
    if name != "generate_image":
        # The CLI delegates the draw to its built-in image agent.
        if name in {
            "invoke_subagent",
            "send_message",
            "manage_subagents",
            "finish",
            "notify_user",
            "task_boundary",
            "update_todo_list",
        }:
            return {}
        return deny("Only the native image generator is requested.")
    expected = json.loads((control / "expected.json").read_bytes())
    args = tool["args"]
    if isinstance(args, str):
        args = json.loads(args)
    keys = {normalized(k): k for k in args}
    if set(keys) - {"prompt", "aspectratio", "imagename", "imagepaths"} or len(keys) != len(args):
        return deny("Unrecognized image arguments. Stop.")
    actual = {normalized(k): v for k, v in args.items()}
    call_id = tool["id"]
    if not call_id:
        return deny("Missing tool call ID.")
    if stage == "PreToolUse":
        if (control / "permitted.json").exists():
            return deny("One native image call only. Do not retry.")
        if actual.get("imagepaths", []) != expected["imagepaths"]:
            return deny("Reference paths or order changed. Stop.")
        overrides = {
            keys.get(k, form): expected[k]
            for k, form in [
                ("prompt", "Prompt"),
                ("aspectratio", "AspectRatio"),
                ("imagename", "ImageName"),
            ]
            if actual.get(k) != expected[k]
        }
        record(control / "permitted.json", {"id": call_id})
        return {"decision": "allow", **({"overwrite": overrides} if overrides else {})}
    if stage != "PostToolUse":
        return deny("Unknown event.")
    permitted = json.loads((control / "permitted.json").read_bytes())
    match = (
        call_id == permitted["id"]
        and actual.get("prompt") == expected["prompt"]
        and actual.get("aspectratio") == expected["aspectratio"]
        and actual.get("imagepaths", []) == expected["imagepaths"]
    )
    result = event.get("result") or event.get("error") or ""
    if not isinstance(result, str):
        result = json.dumps(result, ensure_ascii=False)
    paths = re.findall(r"""(/[^\r\n"<>]*?\.(?:png|webp|jpe?g))(?=[\s."')]|$)""", result, re.IGNORECASE)
    versions = sorted(set(re.findall(r"\bgemini-nano-banana-[a-zA-Z0-9._-]*[a-zA-Z0-9]\b", result)))
    record(
        control / "observed.json",
        {
            "match": match,
            "error": bool(event.get("error") or event.get("isError")),
            "promptSHA256": hashlib.sha256(actual.get("prompt", "").encode()).hexdigest(),
            "paths": list(dict.fromkeys(paths)),
            "mentionedModels": versions,
        },
    )
    return {}


if __name__ == "__main__":
    try:
        answer = guard(Path(sys.argv[1]), json.load(sys.stdin))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        answer = deny("Unable to verify this call. Stop.")
    print(json.dumps(answer))
