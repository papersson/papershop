"""One subscription-backed native image tool call in a fresh workspace."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from artwork import read

SETTINGS = ["--no-server", "--settings", '{"useG1Credits":false}']
DROP = {
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_CLOUD_PROJECT",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "GOOGLE_GENAI_USE_VERTEXAI",
}


def invoke(cmd, cwd, env, timeout):
    try:
        return subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("Antigravity timed out. Check its history before retrying.") from None


def eligible(exe, work, env):
    usage = invoke([exe, *SETTINGS, "usage", "--json"], work, env, 40)
    try:
        result = json.loads(usage.stdout)
        return (
            usage.returncode == 0
            and result["status"] == "SUCCESS"
            and bool(result["command"]["data"]["groups"])
        )
    except (ValueError, KeyError, TypeError):
        return False


def generate(prompt, refs, aspect, report, save):
    exe = shutil.which("agy")
    if not exe:
        raise ValueError("Antigravity CLI (agy) is not installed")
    env = {k: v for k, v in os.environ.items() if k not in DROP}
    with tempfile.TemporaryDirectory(prefix="banana-") as tmp:
        control = Path(tmp).resolve()
        work = control / "scene"
        (work / ".agents").mkdir(parents=True)
        if not eligible(exe, work, env):
            raise ValueError("No verifiable subscription usage. Check agy usage and sign-in.")
        paths = []
        for n, (mime, data) in enumerate(refs, 1):
            path = work / f"reference-{n:02d}.{mime.split('/')[-1]}"
            path.write_bytes(data)
            paths.append(str(path))
        fields = {"prompt": prompt, "aspectratio": aspect, "imagename": "picture", "imagepaths": paths}
        (control / "expected.json").write_text(json.dumps(fields), encoding="utf-8")
        hook = Path(__file__).resolve().with_name("agy_hook.py")
        command = shlex.join([sys.executable, "-I", "-B", str(hook), str(control)])
        handler = {"type": "command", "command": command, "timeout": 12}
        hooks = {
            "NanoBanana": {
                "enabled": True,
                "PreToolUse": [{"matcher": ".*", "hooks": [handler]}],
                "PostToolUse": [{"matcher": "^generate_image$", "hooks": [handler]}],
            }
        }
        (work / ".agents/hooks.json").write_text(json.dumps(hooks), encoding="utf-8")
        ask = (
            "Use the built-in image generator for one authorized illustration. "
            "Request Nano Banana 3 on included quota only, overages off. "
            "No API keys, paid services, other tools or retries. Stop on quota or error. "
            "Call generate_image exactly once. Pass Prompt verbatim as picture content. "
            "Return only the native output path. Arguments:\n"
            + json.dumps(
                {
                    "Prompt": prompt,
                    "AspectRatio": aspect,
                    "ImageName": "picture",
                    **({"ImagePaths": paths} if paths else {}),
                },
                ensure_ascii=False,
            )
        )
        cmd = [
            exe,
            *SETTINGS,
            "--disable-slash-commands",
            "--print-timeout",
            "0",
            "--output-format",
            "json",
            "-p",
            ask,
        ]
        report["clientAttempts"] = 1
        child = invoke(cmd, work, env, 600)
        report["cliExit"] = child.returncode
        receipt = control / "observed.json"
        if not receipt.is_file():
            raise ValueError(
                "No image hook receipt. Check workspace hooks and CLI history before retrying."
            )
        seen = json.loads(receipt.read_bytes())
        report["nativeCallObserved"] = True
        report["toolPromptSHA256"] = seen["promptSHA256"]
        if seen["error"]:
            raise ValueError(
                "Native image tool failed. Check capacity and quota. No fallback attempted."
            )
        if not seen["match"]:
            raise ValueError("Tool input did not match the authorized prompt, ratio or references")
        # A mention in tool text is weaker evidence than structured image metadata.
        report["toolMentions"] = seen["mentionedModels"]
        report["returnedModel"] = None
        roots = [
            work,
            Path.home() / ".gemini/antigravity-cli/brain",
            Path.home() / ".gemini/antigravity/brain",
        ]
        if not seen["paths"]:
            raise ValueError("No native image path in the tool receipt")
        for i, raw in enumerate(seen["paths"], 1):
            path = Path(raw).resolve(strict=True)
            if path in map(Path, paths) or not any(path.is_relative_to(r) for r in roots):
                raise ValueError("Unexpected output location. Inspect the native artifact manually.")
            save(f"image-{i:02d}{path.suffix.lower()}", read(path), None, "native image tool")
        if child.returncode:
            report["issues"].append("CLI exited abnormally after returning an image")
