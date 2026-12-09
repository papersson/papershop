#!/usr/bin/env python3
"""Offline fake `claude` and `agy` CLIs for testing `film/looker.py` without calling any language model.

Speaks:
- `claude` mode (`--mode claude` or argv[0] == "claude"): line-delimited `stream-json` on stdin/stdout,
  accepting multimodal user messages with base64 PNG image content blocks and plain-text repair turns.
- `agy` mode (`--mode agy` or argv[0] == "agy"): parses `-p`, `--model`, `--print-timeout`,
  `--disable-slash-commands`, and `--add-dir`, verifies the files staged in `--add-dir`, and prints the
  next scripted answer to stdout.

Also exposes `FakeClaudeProcess` and `install_fake_bins` for fast in-process and subprocess tests.
"""
from __future__ import annotations

import base64
import fcntl
import json
import os
import queue
import re
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path

type JsonScalar = str | int | float | bool | None
type JsonValue = JsonScalar | list[JsonValue] | dict[str, JsonValue]


def _emit(obj: dict[str, JsonValue]) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _stream_text(text: str) -> None:
    for i in range(0, len(text), 40):
        _emit({
            "type": "stream_event",
            "event": {"delta": {"type": "text_delta", "text": text[i : i + 40]}},
        })


def _append_log(log_path: Path, entry: dict[str, JsonValue]) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry) + "\n"
    with open(log_path, "a", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            fh.write(line)
            fh.flush()
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _next_answer(state_path: Path, key: str, answers: list[str]) -> str:
    """Pull the next scripted answer for `key` using a file-locked counter across concurrent processes."""
    if not answers:
        raise RuntimeError(f"fake_looker: no scripted answer for {key}")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with open(state_path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            fh.seek(0)
            raw = fh.read().strip()
            counts: dict[str, int] = {}
            if raw:
                loaded = json.loads(raw)
                if isinstance(loaded, dict):
                    for k, v in loaded.items():
                        if isinstance(k, str) and isinstance(v, int):
                            counts[k] = v
            idx = counts.get(key, 0)
            counts[key] = idx + 1
            fh.seek(0)
            fh.truncate()
            fh.write(json.dumps(counts))
            fh.flush()
            return answers[min(idx, len(answers) - 1)]
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _extract_chapter(prompt: str) -> str:
    m = re.search(r"^Chapter:\s*(\d+)\b", prompt, re.M)
    return m.group(1) if m else "default"


def _answers_for(cfg: dict[str, JsonValue], section: str, chapter_key: str) -> tuple[str, list[str]]:
    by_ch = cfg.get(f"{section}_by_chapter")
    if isinstance(by_ch, dict):
        raw_list = by_ch.get(chapter_key)
        if isinstance(raw_list, list):
            items = [x for x in raw_list if isinstance(x, str)]
            if items:
                return f"{section}:ch{chapter_key}", items
    raw_default = cfg.get(section)
    if isinstance(raw_default, list):
        items = [x for x in raw_default if isinstance(x, str)]
        if items:
            return f"{section}:all", items
    return f"{section}:empty", []


def _run_claude_mode(cfg: dict[str, JsonValue], cli_args: list[str]) -> int:
    log_path = Path(str(cfg["log_file"]))
    state_path = Path(str(cfg["state_file"]))
    active_chapter = "default"

    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
            content = msg["message"]["content"]
        except Exception as exc:
            _emit({"type": "result", "is_error": True, "result": f"bad stdin json: {exc}"})
            continue

        is_repair = False
        image_sizes: list[int] = []
        text_parts: list[str] = []
        if isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "image":
                    source = block.get("source", {})
                    if isinstance(source, dict) and source.get("type") == "base64":
                        data = source.get("data", "")
                        if isinstance(data, str):
                            image_sizes.append(len(base64.b64decode(data)))
                elif btype == "text":
                    t = block.get("text", "")
                    if isinstance(t, str):
                        text_parts.append(t)
            prompt = "\n".join(text_parts)
            active_chapter = _extract_chapter(prompt)
        elif isinstance(content, str):
            prompt = content
            is_repair = True
        else:
            _emit({"type": "result", "is_error": True, "result": "message.content must be str or list"})
            continue

        state_key, answers = _answers_for(cfg, "claude", active_chapter)
        if not answers:
            _emit({"type": "result", "is_error": True, "result": f"no scripted answer for {state_key}"})
            continue
        answer = _next_answer(state_path, state_key, answers)
        _stream_text(answer)
        out_tokens = max(1, len(answer) // 4)
        _append_log(log_path, {
            "mode": "claude",
            "chapter": active_chapter,
            "repair": is_repair,
            "image_count": len(image_sizes),
            "image_bytes": image_sizes,
            "prompt_len": len(prompt),
            "prompt": prompt,
            "argv": cli_args,
            "answer": answer,
        })
        _emit({"type": "result", "is_error": False, "usage": {"output_tokens": out_tokens}})
    return 0


def _run_agy_mode(cfg: dict[str, JsonValue], cli_args: list[str]) -> int:
    log_path = Path(str(cfg["log_file"]))
    state_path = Path(str(cfg["state_file"]))

    prompt = ""
    model = ""
    add_dir = ""
    output_format = ""
    i = 0
    while i < len(cli_args):
        arg = cli_args[i]
        if arg == "-p" and i + 1 < len(cli_args):
            prompt = cli_args[i + 1]
            i += 2
        elif arg == "--model" and i + 1 < len(cli_args):
            model = cli_args[i + 1]
            i += 2
        elif arg == "--add-dir" and i + 1 < len(cli_args):
            add_dir = cli_args[i + 1]
            i += 2
        elif arg == "--output-format" and i + 1 < len(cli_args):
            output_format = cli_args[i + 1]
            i += 2
        else:
            i += 1

    sleep_s = cfg.get("agy_sleep")
    if isinstance(sleep_s, (int, float)) and not isinstance(sleep_s, bool) and sleep_s > 0:
        time.sleep(float(sleep_s))

    staged_files: list[str] = []
    if add_dir and Path(add_dir).is_dir():
        staged_files = sorted(p.name for p in Path(add_dir).iterdir())

    chapter_key = _extract_chapter(prompt)
    exit_code = cfg.get("agy_exit_code", 0)
    code_int = exit_code if isinstance(exit_code, int) and not isinstance(exit_code, bool) else 0

    state_key, answers = _answers_for(cfg, "agy", chapter_key)
    answer = _next_answer(state_path, state_key, answers) if answers else ""
    _append_log(log_path, {
        "mode": "agy",
        "chapter": chapter_key,
        "model": model,
        "add_dir": add_dir,
        "cwd": os.getcwd(),
        "output_format": output_format,
        "staged_files": staged_files,
        "argv": cli_args,
        "prompt": prompt,
        "answer": answer,
        "exit_code": code_int,
    })
    if code_int != 0:
        sys.stderr.write(answer or f"fake agy error (exit {code_int})\n")
        return code_int
    raw_override = cfg.get("agy_raw_stdout")
    if isinstance(raw_override, str):
        sys.stdout.write(raw_override)
        sys.stdout.flush()
        return 0
    if output_format == "json":
        banner = cfg.get("agy_banner")
        if isinstance(banner, str) and banner:
            sys.stdout.write(banner)
            if not banner.endswith("\n"):
                sys.stdout.write("\n")
        status = cfg.get("agy_envelope_status")
        status_str = status if isinstance(status, str) else "OK"
        env: dict[str, JsonValue] = {"status": status_str}
        if status_str == "ERROR":
            err = cfg.get("agy_envelope_error")
            env["error"] = err if isinstance(err, str) else (answer or "fake agy error")
        else:
            env["response"] = answer
        sys.stdout.write(json.dumps(env) + "\n")
        sys.stdout.flush()
        return 0
    sys.stdout.write(answer)
    sys.stdout.flush()
    return 0


class FakeClaudeProcess:
    """In-process stand-in for `writers.start(model)` speaking the multimodal `stream-json` protocol."""

    def __init__(self, answers: Sequence[str], delay: float = 0.0) -> None:
        self.answers: list[str] = list(answers)
        self.delay = delay
        self.contents: list[object] = []
        self._out: queue.Queue[bytes | None] = queue.Queue()
        self.stdin = self
        self.stdout = iter(self._out.get, None)
        self.alive = True
        self.killed = False
        self.reaped = False
        self.stdin_closed = False

    def write(self, data: bytes) -> int:
        payload = json.loads(data.decode("utf-8"))
        self.contents.append(payload["message"]["content"])
        answer = self.answers.pop(0) if self.answers else ""
        threading.Thread(target=self._speak, args=(answer,), daemon=True).start()
        return len(data)

    def _speak(self, text: str) -> None:
        if self.delay:
            time.sleep(self.delay)
        for i in range(0, len(text), 19):
            if not self.alive:
                return
            delta = {"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": text[i : i + 19]}}}
            self._out.put((json.dumps(delta) + "\n").encode("utf-8"))
        self._out.put(
            (json.dumps({"type": "result", "is_error": False, "usage": {"output_tokens": max(1, len(text) // 4)}}) + "\n").encode("utf-8")
        )

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.stdin_closed = True

    def poll(self) -> int | None:
        return None if self.alive else 0

    def kill(self) -> None:
        self.alive = False
        self.killed = True
        self._out.put(None)

    def wait(self, timeout: float | None = None) -> int:
        self.reaped = True
        return 0


def install_fake_bins(
    bin_dir: Path,
    cfg_path: Path,
    *,
    with_claude: bool = True,
    with_agy: bool = True,
) -> Path:
    """Create executable `claude` and/or `agy` wrapper scripts in `bin_dir` backed by this script."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = Path(__file__).resolve()
    py = sys.executable
    for name, enabled in (("claude", with_claude), ("agy", with_agy)):
        if not enabled:
            continue
        wrapper = bin_dir / name
        wrapper.write_text(
            f"#!/bin/sh\n"
            f'export VE_FAKE_LOOKER_CFG="{cfg_path}"\n'
            f'exec "{py}" "{script}" --mode {name} "$@"\n',
            encoding="utf-8",
        )
        wrapper.chmod(0o755)
    return bin_dir


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    mode = ""
    if len(args) >= 2 and args[0] == "--mode":
        mode = args[1]
        args = args[2:]
    else:
        prog = Path(sys.argv[0]).name
        mode = "agy" if "agy" in prog else "claude"

    cfg_raw = os.environ.get("VE_FAKE_LOOKER_CFG", "")
    if not cfg_raw or not Path(cfg_raw).is_file():
        sys.stderr.write("fake_looker: missing VE_FAKE_LOOKER_CFG\n")
        return 2
    cfg = json.loads(Path(cfg_raw).read_text(encoding="utf-8"))
    if mode == "agy":
        return _run_agy_mode(cfg, args)
    return _run_claude_mode(cfg, args)


if __name__ == "__main__":
    sys.exit(main())
