#!/usr/bin/env python3
"""Verifier-owned fake `claude` CLI for driving `bin/film make` and `bin/film redo` offline.

Speaks the line-delimited stream-json protocol expected by `film/writers.py`, streams
fixture or configured damaged/repaired texts, and logs every answer given to a JSONL file
of its own (protected by flock across concurrent writer processes).
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import sys
from pathlib import Path

type JsonScalar = str | int | float | bool | None
type JsonValue = JsonScalar | list[JsonValue] | dict[str, JsonValue]


def _emit(obj: dict[str, JsonValue]) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _stream_text(text: str) -> None:
    for ln in text.splitlines(keepends=True):
        _emit({
            "type": "stream_event",
            "event": {"delta": {"type": "text_delta", "text": ln}},
        })


def _as_str_dict(val: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(val, dict):
        raise ValueError("expected JSON object")
    return val


def _claim_first_damage(state_path: Path, key: str) -> bool:
    """Return True on the very first call for `key`, False on subsequent calls (file-locked)."""
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with open(state_path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            fh.seek(0)
            raw = fh.read().strip()
            seen: dict[str, int] = {}
            if raw:
                loaded = json.loads(raw)
                if isinstance(loaded, dict):
                    for k, v in loaded.items():
                        if isinstance(k, str) and isinstance(v, int):
                            seen[k] = v
            count = seen.get(key, 0)
            seen[key] = count + 1
            fh.seek(0)
            fh.truncate()
            fh.write(json.dumps(seen))
            fh.flush()
            return count == 0
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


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


def _load_drawing_text(src: Path, who: str) -> str:
    text = (src / "cast" / f"{who}.txt").read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    if lines and lines[0].startswith("# drawn for: "):
        return "".join(lines[1:])
    return text


def main() -> int:
    cfg_raw = os.environ.get("VE_LANG_FAKE_CLAUDE_CFG", "")
    if not cfg_raw or not Path(cfg_raw).is_file():
        sys.stderr.write("fake_writer: missing VE_LANG_FAKE_CLAUDE_CFG\n")
        return 2

    cfg = _as_str_dict(json.loads(Path(cfg_raw).read_text(encoding="utf-8")))
    src_val = cfg.get("src")
    log_val = cfg.get("log_file")
    state_val = cfg.get("state_file")
    if not isinstance(src_val, str) or not isinstance(log_val, str) or not isinstance(state_val, str):
        sys.stderr.write("fake_writer: invalid config paths\n")
        return 2

    src = Path(src_val)
    log_path = Path(log_val)
    state_path = Path(state_val)

    damage_map: dict[str, str] = {}
    raw_damage = cfg.get("damage")
    if isinstance(raw_damage, dict):
        for k, v in raw_damage.items():
            if isinstance(k, str) and isinstance(v, str):
                damage_map[k] = v

    override_map: dict[str, str] = {}
    raw_overrides = cfg.get("overrides")
    if isinstance(raw_overrides, dict):
        for k, v in raw_overrides.items():
            if isinstance(k, str) and isinstance(v, str):
                override_map[k] = v

    # Track the active conversation target in this claude subprocess so repair turns know what to send.
    current_kind: str = ""
    current_chapter: int | None = None
    current_drawing: str | None = None
    current_good_text: str = ""

    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = _as_str_dict(json.loads(raw))
            inner = _as_str_dict(msg.get("message"))
            prompt_val = inner.get("content")
            if not isinstance(prompt_val, str):
                raise ValueError("missing string message.content")
            prompt = prompt_val
        except Exception as exc:
            _emit({"type": "result", "is_error": True, "result": f"bad stdin json: {exc}"})
            continue

        is_repair = False
        kind = ""
        chapter_n: int | None = None
        drawing_id: str | None = None
        text = ""

        if prompt.startswith("The parser refused your answer at ") and current_kind:
            is_repair = True
            kind = current_kind
            chapter_n = current_chapter
            drawing_id = current_drawing
            text = current_good_text
        elif prompt.startswith("You write the plan for a narrated explainer film"):
            kind = "plan"
            good = override_map.get("plan", (src / "plan.txt").read_text(encoding="utf-8"))
            current_kind, current_chapter, current_drawing, current_good_text = kind, None, None, good
            if "plan" in damage_map and _claim_first_damage(state_path, "plan"):
                text = damage_map["plan"]
            else:
                text = good
        elif (m := re.match(r"^You write chapter (\d+) of a narrated explainer film", prompt)):
            kind = "chapter"
            chapter_n = int(m.group(1))
            ch_key = f"ch{chapter_n}"
            good = override_map.get(ch_key, (src / f"ch{chapter_n}.txt").read_text(encoding="utf-8"))
            current_kind, current_chapter, current_drawing, current_good_text = kind, chapter_n, None, good
            if ch_key in damage_map and _claim_first_damage(state_path, ch_key):
                text = damage_map[ch_key]
            else:
                text = good
        elif "Brief: " in prompt:
            kind = "drawing"
            drawing_id = prompt.rsplit("Brief: ", 1)[1].split(":", 1)[0].strip()
            draw_key = f"draw:{drawing_id}"
            good = override_map.get(draw_key, _load_drawing_text(src, drawing_id))
            current_kind, current_chapter, current_drawing, current_good_text = kind, None, drawing_id, good
            if draw_key in damage_map and _claim_first_damage(state_path, draw_key):
                text = damage_map[draw_key]
            else:
                text = good
        else:
            _emit({"type": "result", "is_error": True, "result": "unexpected prompt: " + prompt[:160]})
            continue

        _stream_text(text)
        out_tokens = max(1, len(text) // 4)
        _append_log(log_path, {
            "for": kind,
            "chapter": chapter_n,
            "drawing": drawing_id,
            "repair": is_repair,
            "text": text,
            "output_tokens": out_tokens,
        })
        _emit({"type": "result", "is_error": False, "usage": {"output_tokens": out_tokens}})

    return 0


if __name__ == "__main__":
    sys.exit(main())
