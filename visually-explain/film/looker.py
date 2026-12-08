"""The look: a language model inspects each rendered chapter for faults of fact, legibility and timing.

The looker sees frame sheets (at most six 640x360 px frames per 1920x1080 sheet, each labelled with
sentence number and time) alongside the film's request, audience, and per-sentence words, times and
stage directions. With `--listen`, `agy` also watches `chN.mp4` with its sound and its faults are
merged before the top `LOOK_NOTES` sure faults are chosen as one note.

All functions here are typed and pure except for process calls and atomic file writes, so `film look`
(stage A) and `make`/`redo` (stage B) share the same core.
"""
from __future__ import annotations

import base64
import dataclasses
import fcntl
import json
import math
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, assert_never

from . import cast, direction, folder, story, words, writers
from .direction import (
    Dim,
    Direction,
    Draw,
    Exit,
    Hide,
    Hold,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    Pose,
    Show,
    Tint,
    Type,
    Write,
)
from .pictures import figure as pic_figure
from .pictures import frames, stage

LOOK_MODEL: str = writers.MODEL  # same default language model as the writers ("sonnet")
LOOK_NOTES: int = 3  # at most this many sure faults' notes sent to a chapter's writer in one round
LISTEN_MODEL: str = "gemini-4-neon-high"
PROMPTS: Path = Path(__file__).parent / "prompts"

type Category = Literal[
    "not_shown",
    "empty_words",
    "unreadable",
    "mistimed",
    "empty_frame",
    "voice",
]

CATEGORIES: tuple[Category, ...] = (
    "not_shown",
    "empty_words",
    "unreadable",
    "mistimed",
    "empty_frame",
    "voice",
)
VISUAL_CATEGORIES: tuple[Category, ...] = (
    "not_shown",
    "empty_words",
    "unreadable",
    "mistimed",
    "empty_frame",
)
_CATEGORY_MAP: dict[str, Category] = {
    "not_shown": "not_shown",
    "empty_words": "empty_words",
    "unreadable": "unreadable",
    "mistimed": "mistimed",
    "empty_frame": "empty_frame",
    "voice": "voice",
}

type FrameFn = Callable[[stage.Timeline, dict[str, cast.Drawing], int], str]
type AttemptCallback = Callable[[dict[str, object]], object]
type StagedChapter = tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]]

_LOOKS_LOCK = threading.Lock()


class LookParseError(ValueError):
    """A looker's answer did not parse strictly into the fixed JSON schema."""


@dataclass(frozen=True)
class SampleFrame:
    """One frame chosen for a sentence on a looker sheet."""
    sentence: int  # 1-based sentence number within the chapter
    frame: int     # 0-based frame index in the chapter timeline
    time: float    # frame / FPS in seconds
    tag: str       # "start", "mid", "end", or "cue"
    label: str     # e.g. "s7 41.2s start", "s7 43.0s cue"
    svg: str


@dataclass(frozen=True)
class Fault:
    """One fault of fact, legibility, timing or voice reported by a looker."""
    chapter: int
    sentence: int
    time: float
    category: Category
    sure: bool
    what: str
    note: str


@dataclass(frozen=True)
class Look:
    """Result of one look at one chapter; `error` is set when the looker failed without failing the film."""
    chapter: int
    round: int
    looker: str
    seconds: float
    faults: tuple[Fault, ...]
    clean: tuple[int, ...]
    notes_sent: tuple[str, ...] = ()
    kept: bool | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def sure_count(self) -> int:
        return sum(1 for f in self.faults if f.sure)


# Section 1: frame selection, sheets, and prompt text ---------------------------------------------

def _word_cue_time(
    cue: direction.Cue,
    t_start: float,
    t_end: float,
    sen: story.Sentence,
    sp: words.Spoken | None,
) -> float:
    """When a direction's cue word starts in chapter seconds."""
    if cue is None:
        return t_start
    if sp is not None and 0 <= cue < len(sp.starts):
        return t_start + sp.starts[cue]
    n_words = max(len(sen.words), 1)
    return t_start + (t_end - t_start) * (min(max(cue, 0), n_words - 1) / n_words)


def _cue_landing_time(
    d: Direction,
    t_start: float,
    t_end: float,
    sen: story.Sentence,
    drawings: dict[str, cast.Drawing],
    sp: words.Spoken | None,
) -> float | None:
    """When the visual change started by `d` has finished moving (landed), or None for Hold."""
    match d:
        case Pose(cue=cue):
            return _word_cue_time(cue, t_start, t_end, sen, sp) + stage.POSE
        case Light(who=who, value=value, cue=cue):
            t_cue = _word_cue_time(cue, t_start, t_end, sen, sp)
            member_id = str(who.member)
            is_screen = member_id in drawings and drawings[member_id].screen is not None
            dur = max(stage.FADE, stage.TYPE_FIELD) if (is_screen and value) else stage.FADE
            return t_cue + dur
        case Move(cue=cue):
            # A move sets off ahead of its cue and arrives directly on the cue word.
            return _word_cue_time(cue, t_start, t_end, sen, sp)
        case Link(cue=cue):
            return _word_cue_time(cue, t_start, t_end, sen, sp) + stage.LINK
        case Exit(cue=cue):
            return _word_cue_time(cue, t_start, t_end, sen, sp) + stage.EXIT
        case Type(cue=cue):
            t_cue = _word_cue_time(cue, t_start, t_end, sen, sp)
            return max(t_cue + stage.POSE, t_end - stage.TYPE_SLACK)
        case Mark(cue=cue):
            return _word_cue_time(cue, t_start, t_end, sen, sp) + stage.FADE
        case Hold():
            return None
        case Show(cue=cue, slow=slow):
            mult = pic_figure.SLOW if slow else 1.0
            return _word_cue_time(cue, t_start, t_end, sen, sp) + stage.ENTER * mult
        case Hide(cue=cue, slow=slow):
            mult = pic_figure.SLOW if slow else 1.0
            return _word_cue_time(cue, t_start, t_end, sen, sp) + stage.EXIT * mult
        case Dim(cue=cue, slow=slow) | LightInDiagram(cue=cue, slow=slow):
            mult = pic_figure.SLOW if slow else 1.0
            return _word_cue_time(cue, t_start, t_end, sen, sp) + stage.FOCUS * mult
        case Draw(cue=cue, slow=slow):
            mult = pic_figure.SLOW if slow else 1.0
            return _word_cue_time(cue, t_start, t_end, sen, sp) + stage.LINK * mult
        case MoveInDiagram(cue=cue):
            return _word_cue_time(cue, t_start, t_end, sen, sp)
        case Tint(cue=cue, slow=slow):
            mult = pic_figure.SLOW if slow else 1.0
            return _word_cue_time(cue, t_start, t_end, sen, sp) + stage.POSE * mult
        case Write(cue=cue, slow=slow):
            mult = pic_figure.SLOW if slow else 1.0
            return _word_cue_time(cue, t_start, t_end, sen, sp) + pic_figure.WRITE * mult
        case _ as never:
            assert_never(never)


def choose_frames(
    chapter: story.Chapter,
    timeline: stage.Timeline,
    drawings: dict[str, cast.Drawing],
    spoken: Sequence[words.Spoken] | None = None,
    *,
    frame_fn: FrameFn | None = None,
) -> list[SampleFrame]:
    """Select start, middle, end, and post-cue landing frames for each sentence in `chapter`.

    Within each sentence, frames are ordered chronologically and any frame whose SVG is identical
    to the immediately preceding kept frame in the same sentence is dropped.
    """
    render_frame: FrameFn = stage.frame if frame_fn is None else frame_fn
    total = frames.frame_count(timeline)
    if total < 1 or not chapter.sentences:
        return []

    def clamp(idx: int) -> int:
        return min(max(idx, 0), total - 1)

    samples: list[SampleFrame] = []
    for k, (sen, span) in enumerate(zip(chapter.sentences, timeline.sentences)):
        s_num = k + 1
        t_start, t_end = span
        t_mid = (t_start + t_end) / 2.0
        sp = spoken[k] if (spoken is not None and k < len(spoken)) else None

        # Priority orders tags when two candidates fall on the same frame: start < cue < mid < end.
        candidates: list[tuple[int, int, str]] = [
            (clamp(round(t_start * stage.FPS)), 0, "start"),
            (clamp(round(t_mid * stage.FPS)), 2, "mid"),
            (clamp(round(t_end * stage.FPS)), 3, "end"),
        ]
        for change in sen.changes:
            landed = _cue_landing_time(change, t_start, t_end, sen, drawings, sp)
            if landed is not None:
                f_idx = clamp(math.ceil(landed * stage.FPS - stage.EPS))
                candidates.append((f_idx, 1, "cue"))
        candidates.sort(key=lambda item: (item[0], item[1]))

        prev_svg: str | None = None
        for f_idx, _, tag in candidates:
            svg = render_frame(timeline, drawings, f_idx)
            if svg == prev_svg:
                continue
            prev_svg = svg
            t_sec = f_idx / stage.FPS
            label = f"s{s_num} {t_sec:.1f}s {tag}"
            samples.append(SampleFrame(sentence=s_num, frame=f_idx, time=t_sec, tag=tag, label=label, svg=svg))
    return samples


def render_sheets(
    samples: Sequence[SampleFrame],
    out_dir: Path,
    *,
    prefix: str = "sheet",
) -> list[tuple[Path, tuple[str, ...]]]:
    """Render `samples` to 3-by-2 labelled PNG sheets in `out_dir` (at most 6 frames per sheet)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    result: list[tuple[Path, tuple[str, ...]]] = []
    for page_idx, start in enumerate(range(0, len(samples), frames.LOOK_SHEET), 1):
        chunk = samples[start : start + frames.LOOK_SHEET]
        path = out_dir / f"{prefix}-{page_idx}.png"
        svgs = [s.svg for s in chunk]
        labels = tuple(s.label for s in chunk)
        frames.labelled_sheet(svgs, labels, path)
        result.append((path, labels))
    return result


def format_direction(d: Direction, sentence_words: Sequence[str]) -> str:
    """Format one direction as written in `chN.txt`, including `@word` (or `@word#k`) when cued."""
    body = direction.written(d)
    cue = d.cue
    if cue is None or not (0 <= cue < len(sentence_words)):
        return f"> {body}"
    word = sentence_words[cue]
    lower = word.lower()
    occ = sum(1 for w in sentence_words[: cue + 1] if w.lower() == lower)
    suffix = f"@{word}" if occ <= 1 else f"@{word}#{occ}"
    return f"> {body} {suffix}"


def build_prompt(
    chapter: story.Chapter,
    timeline: stage.Timeline,
    *,
    request: str,
    audience: str | None = None,
    sheet_labels: Sequence[tuple[str, Sequence[str]]] = (),
    video_name: str | None = None,
) -> str:
    """Build the looker's text prompt: instructions, film metadata, and per-sentence script + directions."""
    instructions = (PROMPTS / "look.md").read_text(encoding="utf-8").strip()
    lines: list[str] = [
        instructions,
        "",
        "## Film",
        f"Request: {request.strip()}",
    ]
    aud = writers.audience_of(audience)
    if aud is not None:
        lines.append(f"Audience: {aud}")
    lines.append(f"Chapter: {chapter.n}")

    if video_name is not None:
        lines.append(
            f"Video: {video_name} (watch with sound; you may report `voice` faults as well as visual faults)."
        )
    elif sheet_labels:
        lines.append("Frame sheets attached (silent; do not report `voice` faults):")
        for name, labels in sheet_labels:
            lines.append(f"- {name}: {', '.join(labels)}")

    lines.append("")
    lines.append("## Chapter script and stage directions")
    for k, (sen, span) in enumerate(zip(chapter.sentences, timeline.sentences)):
        s_num = k + 1
        t_start, t_end = span
        lines.append(f"Sentence {s_num} ({t_start:.1f}s-{t_end:.1f}s): {sen.text}")
        for change in sen.changes:
            lines.append(f"  {format_direction(change, sen.words)}")
    return "\n".join(lines) + "\n"


# Section 2: strict JSON parsing and Claude stream-json session -----------------------------------

def _clean_line(text: str) -> str:
    return " ".join(text.split())


def parse_answer(
    raw: str,
    *,
    chapter: int,
    valid_sentences: frozenset[int],
    allow_voice: bool = False,
) -> tuple[tuple[Fault, ...], tuple[int, ...]]:
    """Strictly parse a looker's JSON reply into `(faults, clean)`.

    Raises `LookParseError` with a specific reason on any syntax, schema, type, or value violation.
    """
    text = raw.strip()
    if not text:
        raise LookParseError("empty answer")
    try:
        loaded: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LookParseError(f"invalid JSON at line {exc.lineno} column {exc.colno}: {exc.msg}") from None

    if not isinstance(loaded, dict):
        raise LookParseError("top-level JSON value must be an object with keys 'faults' and 'clean'")

    keys = {str(k) for k in loaded}
    if keys != {"faults", "clean"}:
        raise LookParseError(f"top-level JSON object must have exact keys 'faults' and 'clean', got {sorted(keys)}")

    raw_faults: object = loaded.get("faults")
    raw_clean: object = loaded.get("clean")
    if not isinstance(raw_faults, list):
        raise LookParseError("'faults' must be a list")
    if not isinstance(raw_clean, list):
        raise LookParseError("'clean' must be a list")

    faults: list[Fault] = []
    faulted_sentences: set[int] = set()
    expected_fault_keys = {"sentence", "time", "category", "sure", "what", "note"}
    for idx, entry in enumerate(raw_faults):
        if not isinstance(entry, dict):
            raise LookParseError(f"faults[{idx}] must be an object")
        entry_keys = {str(k) for k in entry}
        if entry_keys != expected_fault_keys:
            raise LookParseError(
                f"faults[{idx}] must have exact keys {sorted(expected_fault_keys)}, got {sorted(entry_keys)}"
            )

        raw_sent: object = entry.get("sentence")
        if not isinstance(raw_sent, int) or isinstance(raw_sent, bool):
            raise LookParseError(f"faults[{idx}].sentence must be an integer")
        if valid_sentences and raw_sent not in valid_sentences:
            raise LookParseError(
                f"faults[{idx}].sentence {raw_sent} is not in chapter sentences {sorted(valid_sentences)}"
            )

        raw_time: object = entry.get("time")
        if not isinstance(raw_time, (int, float)) or isinstance(raw_time, bool) or not math.isfinite(raw_time):
            raise LookParseError(f"faults[{idx}].time must be a finite number")
        t_val = float(raw_time)
        if t_val < 0.0:
            raise LookParseError(f"faults[{idx}].time must be non-negative, got {t_val}")

        raw_cat: object = entry.get("category")
        if not isinstance(raw_cat, str) or raw_cat not in _CATEGORY_MAP:
            raise LookParseError(
                f"faults[{idx}].category must be one of {', '.join(CATEGORIES)}, got {raw_cat!r}"
            )
        cat = _CATEGORY_MAP[raw_cat]
        if cat == "voice" and not allow_voice:
            raise LookParseError(
                f"faults[{idx}].category 'voice' is only allowed when listening to video with sound"
            )

        raw_sure: object = entry.get("sure")
        if not isinstance(raw_sure, bool):
            raise LookParseError(f"faults[{idx}].sure must be a boolean (true or false)")

        raw_desc: object = entry.get("what")
        if not isinstance(raw_desc, str) or not raw_desc.strip():
            raise LookParseError(f"faults[{idx}].what must be a non-empty string")

        raw_note: object = entry.get("note")
        if not isinstance(raw_note, str) or not raw_note.strip():
            raise LookParseError(f"faults[{idx}].note must be a non-empty string")

        faults.append(
            Fault(
                chapter=chapter,
                sentence=raw_sent,
                time=t_val,
                category=cat,
                sure=raw_sure,
                what=_clean_line(raw_desc),
                note=_clean_line(raw_note),
            )
        )
        faulted_sentences.add(raw_sent)

    clean: list[int] = []
    seen_clean: set[int] = set()
    for idx, item in enumerate(raw_clean):
        if not isinstance(item, int) or isinstance(item, bool):
            raise LookParseError(f"clean[{idx}] must be an integer")
        if valid_sentences and item not in valid_sentences:
            raise LookParseError(
                f"clean[{idx}] {item} is not in chapter sentences {sorted(valid_sentences)}"
            )
        if item in seen_clean:
            raise LookParseError(f"clean lists sentence {item} more than once")
        if item in faulted_sentences:
            raise LookParseError(f"sentence {item} appears in both 'faults' and 'clean'")
        seen_clean.add(item)
        clean.append(item)

    return tuple(faults), tuple(clean)


def _image_content_blocks(
    sheets: Sequence[tuple[Path, tuple[str, ...]]],
    prompt: str,
) -> list[dict[str, object]]:
    """Build Anthropic Messages API content blocks: base64 PNG sheets followed by prompt text."""
    blocks: list[dict[str, object]] = []
    for path, labels in sheets:
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        blocks.append({"type": "text", "text": f"Sheet {path.name}: {', '.join(labels)}"})
        blocks.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/png",
                "data": encoded,
            },
        })
    blocks.append({"type": "text", "text": prompt})
    return blocks


class _LookSession:
    """One `claude` stream-json process started via `writers.start`, able to send image content blocks.

    Stage B can fold multimodal `content` support into `writers.Writer.say` so both share one class.
    """

    def __init__(self, model: str) -> None:
        self.proc = writers.start(model)
        stdin = self.proc.stdin
        stdout = self.proc.stdout
        if stdin is None or stdout is None:
            self.close()
            raise RuntimeError("claude process has no stdin/stdout pipes")
        self._stdin = stdin
        self._lines: queue.Queue[bytes] = queue.Queue()

        def _pump() -> None:
            try:
                for raw_line in stdout:
                    if isinstance(raw_line, bytes):
                        self._lines.put(raw_line)
                    elif isinstance(raw_line, str):
                        self._lines.put(raw_line.encode("utf-8"))
            except OSError:
                pass
            finally:
                self._lines.put(b"")

        threading.Thread(target=_pump, daemon=True).start()

    def say(self, content: str | list[dict[str, object]]) -> tuple[str, writers.Timing]:
        t0 = time.monotonic()
        first_text: float | None = None
        first_line: float | None = None
        parts: list[str] = []
        buf = ""
        payload = (json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n").encode("utf-8")
        self._stdin.write(payload)
        self._stdin.flush()

        while True:
            raw = self._next()
            if not raw:
                break
            if not raw.strip():
                continue
            msg: object = json.loads(raw)
            if not isinstance(msg, dict):
                continue
            msg_type = msg.get("type")
            if msg_type == "stream_event":
                event = msg.get("event")
                if isinstance(event, dict):
                    delta = event.get("delta")
                    if isinstance(delta, dict) and delta.get("type") == "text_delta":
                        chunk = delta.get("text")
                        if isinstance(chunk, str):
                            now = time.monotonic() - t0
                            if first_text is None:
                                first_text = now
                            parts.append(chunk)
                            buf += chunk
                            if first_line is None and "\n" in buf:
                                first_line = now
            elif msg_type == "result":
                if msg.get("is_error"):
                    raise RuntimeError(f"claude: {msg.get('result')}")
                usage = msg.get("usage")
                raw_tokens: object = usage.get("output_tokens") if isinstance(usage, dict) else None
                tokens: int | None = (
                    raw_tokens if isinstance(raw_tokens, int) and not isinstance(raw_tokens, bool) else None
                )
                text = "".join(parts)
                if not text:
                    fallback = msg.get("result")
                    if isinstance(fallback, str):
                        text = fallback
                timing: writers.Timing = {
                    "first_text": first_text,
                    "first_line": first_line,
                    "done": time.monotonic() - t0,
                    "tokens": tokens,
                }
                return text, timing
        raise RuntimeError(f"claude exited before answering (code {self.proc.wait()})")

    def _next(self) -> bytes:
        try:
            return self._lines.get(timeout=writers.SILENT)
        except queue.Empty:
            raise RuntimeError(f"claude wrote nothing for {writers.SILENT:.0f} s") from None

    def close(self) -> None:
        try:
            self.proc.kill()
        except OSError:
            pass
        try:
            self.proc.wait()
        except OSError:
            pass


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    if not text:
        return type(exc).__name__
    return text.splitlines()[0][:200]


def _attempt_record(
    chapter: int,
    round_n: int,
    looker_name: str,
    *,
    repair: bool,
    accepted: bool,
    error: str | None,
    text: str,
    timing: writers.Timing,
) -> dict[str, object]:
    return {
        "chapter": chapter,
        "round": round_n,
        "looker": looker_name,
        "repair": repair,
        "accepted": accepted,
        "error": error,
        "text": text,
        "first_text": timing["first_text"],
        "first_line": timing["first_line"],
        "done": timing["done"],
        "tokens": timing["tokens"],
    }


def look_chapter(
    chapter: story.Chapter,
    timeline: stage.Timeline,
    drawings: dict[str, cast.Drawing],
    *,
    request: str,
    audience: str | None = None,
    spoken: Sequence[words.Spoken] | None = None,
    round_n: int = 1,
    model: str = LOOK_MODEL,
    frame_fn: FrameFn | None = None,
    sheets_dir: Path | None = None,
    on_attempt: AttemptCallback | None = None,
) -> Look:
    """Have the `claude` looker inspect one chapter's rendered frame sheets and return a typed `Look`.

    On a parse error, asks once more on the same process. If it fails twice or cannot be reached,
    returns a failed `Look` (`ok == False`, `error` set) instead of raising so the film is not lost.
    """
    looker_name = f"claude:{model}"
    t0 = time.monotonic()
    if not chapter.sentences:
        return Look(chapter=chapter.n, round=round_n, looker=looker_name, seconds=0.0, faults=(), clean=())

    valid_sentences = frozenset(range(1, len(chapter.sentences) + 1))
    owned_tmp: Path | None = None
    session: _LookSession | None = None
    try:
        samples = choose_frames(chapter, timeline, drawings, spoken, frame_fn=frame_fn)
        if sheets_dir is not None:
            work_dir = sheets_dir
        else:
            owned_tmp = Path(tempfile.mkdtemp(prefix=f"look-ch{chapter.n}-"))
            work_dir = owned_tmp
        sheets = render_sheets(samples, work_dir, prefix=f"ch{chapter.n}-sheet")
        sheet_meta = [(path.name, labels) for path, labels in sheets]
        prompt = build_prompt(chapter, timeline, request=request, audience=audience, sheet_labels=sheet_meta)
        content = _image_content_blocks(sheets, prompt)

        session = _LookSession(model)
        raw, timing = session.say(content)
        try:
            faults, clean = parse_answer(raw, chapter=chapter.n, valid_sentences=valid_sentences, allow_voice=False)
            if on_attempt is not None:
                on_attempt(
                    _attempt_record(
                        chapter.n,
                        round_n,
                        looker_name,
                        repair=False,
                        accepted=True,
                        error=None,
                        text=raw,
                        timing=timing,
                    )
                )
            return Look(
                chapter=chapter.n,
                round=round_n,
                looker=looker_name,
                seconds=round(time.monotonic() - t0, 3),
                faults=faults,
                clean=clean,
            )
        except LookParseError as first_err:
            if on_attempt is not None:
                on_attempt(
                    _attempt_record(
                        chapter.n,
                        round_n,
                        looker_name,
                        repair=False,
                        accepted=False,
                        error=str(first_err),
                        text=raw,
                        timing=timing,
                    )
                )
            repair_prompt = (
                f"Your answer did not match the required JSON format ({first_err}). "
                "Reply with valid JSON only, nothing before or after it, with exact top-level keys "
                "'faults' and 'clean'."
            )
            raw2, timing2 = session.say(repair_prompt)
            try:
                faults2, clean2 = parse_answer(
                    raw2, chapter=chapter.n, valid_sentences=valid_sentences, allow_voice=False
                )
            except LookParseError as second_err:
                if on_attempt is not None:
                    on_attempt(
                        _attempt_record(
                            chapter.n,
                            round_n,
                            looker_name,
                            repair=True,
                            accepted=False,
                            error=str(second_err),
                            text=raw2,
                            timing=timing2,
                        )
                    )
                return Look(
                    chapter=chapter.n,
                    round=round_n,
                    looker=looker_name,
                    seconds=round(time.monotonic() - t0, 3),
                    faults=(),
                    clean=(),
                    error=f"answer did not parse twice: {second_err}",
                )
            if on_attempt is not None:
                on_attempt(
                    _attempt_record(
                        chapter.n,
                        round_n,
                        looker_name,
                        repair=True,
                        accepted=True,
                        error=None,
                        text=raw2,
                        timing=timing2,
                    )
                )
            return Look(
                chapter=chapter.n,
                round=round_n,
                looker=looker_name,
                seconds=round(time.monotonic() - t0, 3),
                faults=faults2,
                clean=clean2,
            )
    except Exception as exc:
        return Look(
            chapter=chapter.n,
            round=round_n,
            looker=looker_name,
            seconds=round(time.monotonic() - t0, 3),
            faults=(),
            clean=(),
            error=_first_line(exc),
        )
    finally:
        if session is not None:
            session.close()
        if owned_tmp is not None:
            shutil.rmtree(owned_tmp, ignore_errors=True)


# Section 4: `agy` listener and fault merging -----------------------------------------------------

def find_agy() -> str | None:
    """Return the path to `agy` on PATH, or None if unavailable."""
    return shutil.which("agy")


def require_agy() -> str:
    """Return the path to `agy` on PATH, or refuse in one line before anything is made."""
    found = find_agy()
    if found is None:
        raise SystemExit("film: --listen requires `agy` on PATH, which was not found")
    return found


def _stage_video_into(video_path: Path, work_dir: Path) -> Path:
    dest = work_dir / video_path.name
    try:
        os.link(video_path, dest)
    except OSError:
        shutil.copy2(video_path, dest)
    return dest


def _run_agy(agy_bin: str, prompt: str, model: str, add_dir: Path) -> tuple[str, float]:
    t0 = time.monotonic()
    cmd = [
        agy_bin,
        "-p",
        prompt,
        "--model",
        model,
        "--print-timeout",
        "0",
        "--disable-slash-commands",
        "--add-dir",
        str(add_dir),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    elapsed = time.monotonic() - t0
    if res.returncode != 0:
        detail = _clean_line(res.stderr.strip() or res.stdout.strip() or f"exit code {res.returncode}")
        raise RuntimeError(f"agy failed: {detail[:200]}")
    return res.stdout, elapsed


def listen_chapter(
    chapter: story.Chapter,
    timeline: stage.Timeline,
    video_path: Path,
    *,
    request: str,
    audience: str | None = None,
    round_n: int = 1,
    model: str = LISTEN_MODEL,
    agy_bin: str | None = None,
    on_attempt: AttemptCallback | None = None,
) -> Look:
    """Have `agy` watch `chN.mp4` with its sound and return a typed `Look` (`voice` faults allowed)."""
    looker_name = f"agy:{model}"
    t0 = time.monotonic()
    if not chapter.sentences:
        return Look(chapter=chapter.n, round=round_n, looker=looker_name, seconds=0.0, faults=(), clean=())
    if not video_path.is_file():
        return Look(
            chapter=chapter.n,
            round=round_n,
            looker=looker_name,
            seconds=round(time.monotonic() - t0, 3),
            faults=(),
            clean=(),
            error=f"missing chapter video {video_path.name}",
        )
    resolved_agy = agy_bin if agy_bin is not None else find_agy()
    if resolved_agy is None:
        return Look(
            chapter=chapter.n,
            round=round_n,
            looker=looker_name,
            seconds=round(time.monotonic() - t0, 3),
            faults=(),
            clean=(),
            error="agy not found on PATH",
        )

    valid_sentences = frozenset(range(1, len(chapter.sentences) + 1))
    work_dir = Path(tempfile.mkdtemp(prefix=f"listen-ch{chapter.n}-"))
    try:
        _stage_video_into(video_path, work_dir)
        prompt = build_prompt(
            chapter,
            timeline,
            request=request,
            audience=audience,
            video_name=video_path.name,
        )
        (work_dir / "prompt.txt").write_text(prompt, encoding="utf-8")

        raw, sec1 = _run_agy(resolved_agy, prompt, model, work_dir)
        try:
            faults, clean = parse_answer(raw, chapter=chapter.n, valid_sentences=valid_sentences, allow_voice=True)
            if on_attempt is not None:
                on_attempt({
                    "chapter": chapter.n,
                    "round": round_n,
                    "looker": looker_name,
                    "repair": False,
                    "accepted": True,
                    "error": None,
                    "text": raw,
                    "done": sec1,
                })
            return Look(
                chapter=chapter.n,
                round=round_n,
                looker=looker_name,
                seconds=round(time.monotonic() - t0, 3),
                faults=faults,
                clean=clean,
            )
        except LookParseError as first_err:
            if on_attempt is not None:
                on_attempt({
                    "chapter": chapter.n,
                    "round": round_n,
                    "looker": looker_name,
                    "repair": False,
                    "accepted": False,
                    "error": str(first_err),
                    "text": raw,
                    "done": sec1,
                })
            repair_prompt = (
                f"{prompt}\n"
                f"Your previous answer did not match the required JSON format ({first_err}). "
                "Reply with valid JSON only, nothing before or after it, with exact top-level keys "
                "'faults' and 'clean'.\n"
            )
            (work_dir / "prompt.txt").write_text(repair_prompt, encoding="utf-8")
            raw2, sec2 = _run_agy(resolved_agy, repair_prompt, model, work_dir)
            try:
                faults2, clean2 = parse_answer(
                    raw2, chapter=chapter.n, valid_sentences=valid_sentences, allow_voice=True
                )
            except LookParseError as second_err:
                if on_attempt is not None:
                    on_attempt({
                        "chapter": chapter.n,
                        "round": round_n,
                        "looker": looker_name,
                        "repair": True,
                        "accepted": False,
                        "error": str(second_err),
                        "text": raw2,
                        "done": sec2,
                    })
                return Look(
                    chapter=chapter.n,
                    round=round_n,
                    looker=looker_name,
                    seconds=round(time.monotonic() - t0, 3),
                    faults=(),
                    clean=(),
                    error=f"answer did not parse twice: {second_err}",
                )
            if on_attempt is not None:
                on_attempt({
                    "chapter": chapter.n,
                    "round": round_n,
                    "looker": looker_name,
                    "repair": True,
                    "accepted": True,
                    "error": None,
                    "text": raw2,
                    "done": sec2,
                })
            return Look(
                chapter=chapter.n,
                round=round_n,
                looker=looker_name,
                seconds=round(time.monotonic() - t0, 3),
                faults=faults2,
                clean=clean2,
            )
    except Exception as exc:
        return Look(
            chapter=chapter.n,
            round=round_n,
            looker=looker_name,
            seconds=round(time.monotonic() - t0, 3),
            faults=(),
            clean=(),
            error=_first_line(exc),
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def merge_looks(primary: Look, listener: Look, *, seconds: float | None = None) -> Look:
    """Merge a primary (sheet) look and a listener (video) look for the same chapter.

    Same `(sentence, category)` counts once; `sure` is True if either looker is sure.
    Preserves primary's most-harmful-first order, then appends listener-only faults in order.
    """
    combined_looker = f"{primary.looker}+{listener.looker}"
    elapsed = round(primary.seconds + listener.seconds, 3) if seconds is None else round(seconds, 3)

    if not primary.ok and not listener.ok:
        return Look(
            chapter=primary.chapter,
            round=primary.round,
            looker=combined_looker,
            seconds=elapsed,
            faults=(),
            clean=(),
            error=f"{primary.looker}: {primary.error}; {listener.looker}: {listener.error}",
        )
    if not primary.ok:
        return dataclasses.replace(listener, looker=combined_looker, seconds=elapsed)
    if not listener.ok:
        return dataclasses.replace(primary, looker=combined_looker, seconds=elapsed)

    merged: list[Fault] = []
    index_by_key: dict[tuple[int, Category], int] = {}

    for fault in (*primary.faults, *listener.faults):
        key = (fault.sentence, fault.category)
        existing_idx = index_by_key.get(key)
        if existing_idx is None:
            index_by_key[key] = len(merged)
            merged.append(fault)
        else:
            existing = merged[existing_idx]
            if not existing.sure and fault.sure:
                merged[existing_idx] = fault

    faulted_sentences = {f.sentence for f in merged}
    merged_clean = tuple(sorted((set(primary.clean) | set(listener.clean)) - faulted_sentences))
    return Look(
        chapter=primary.chapter,
        round=primary.round,
        looker=combined_looker,
        seconds=elapsed,
        faults=tuple(merged),
        clean=merged_clean,
    )


# Section 3: notes selection, keep-or-revert rule, `looks.jsonl`, and `faults.txt` ------------------

def selected_notes(look: Look, *, limit: int = LOOK_NOTES) -> tuple[str, ...]:
    """At most `limit` sure faults' notes, most harmful first; likely faults are never chosen."""
    if not look.ok or limit <= 0:
        return ()
    return tuple(_clean_line(f.note) for f in look.faults if f.sure)[:limit]


def notes_for(look: Look, *, limit: int = LOOK_NOTES) -> str | None:
    """One single-line note text combining up to `limit` sure faults' notes, or None if none."""
    notes = selected_notes(look, limit=limit)
    if not notes:
        return None
    if len(notes) == 1:
        return notes[0]
    return " ".join(f"{idx}. {note}" for idx, note in enumerate(notes, 1))


def should_keep(before: Look, after: Look) -> bool:
    """True when a rewrite round should be kept: same or fewer sure faults than before."""
    if not before.ok or not after.ok:
        return True
    return after.sure_count <= before.sure_count


def _root_of(film_folder: Path | folder.Folder) -> Path:
    return film_folder.root if isinstance(film_folder, folder.Folder) else film_folder


def _fault_to_dict(f: Fault) -> dict[str, object]:
    return {
        "chapter": f.chapter,
        "sentence": f.sentence,
        "time": round(f.time, 3),
        "category": f.category,
        "sure": f.sure,
        "what": f.what,
        "note": f.note,
    }


def _look_to_dict(look: Look) -> dict[str, object]:
    return {
        "chapter": look.chapter,
        "round": look.round,
        "looker": look.looker,
        "seconds": round(look.seconds, 3),
        "faults": [_fault_to_dict(f) for f in look.faults],
        "clean": list(look.clean),
        "notes_sent": list(look.notes_sent),
        "kept": look.kept,
        "error": look.error,
    }


def keep(film_folder: Path | folder.Folder, look: Look) -> Path:
    """Append one JSON line for `look` to `<film folder>/looks.jsonl` (locked across threads/processes)."""
    root = _root_of(film_folder)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "looks.jsonl"
    line = json.dumps(_look_to_dict(look)) + "\n"
    with _LOOKS_LOCK:
        with open(path, "a", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                fh.write(line)
                fh.flush()
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    return path


def read_looks(film_folder: Path | folder.Folder) -> list[Look]:
    """Read back typed `Look` records from `<film folder>/looks.jsonl`."""
    path = _root_of(film_folder) / "looks.jsonl"
    if not path.is_file():
        return []
    out: list[Look] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        rec: object = json.loads(raw_line)
        if not isinstance(rec, dict):
            continue
        ch_n: object = rec.get("chapter")
        rnd: object = rec.get("round")
        lkr: object = rec.get("looker")
        secs: object = rec.get("seconds")
        raw_faults: object = rec.get("faults")
        raw_clean: object = rec.get("clean")
        raw_notes: object = rec.get("notes_sent")
        raw_kept: object = rec.get("kept")
        raw_err: object = rec.get("error")
        if (
            not isinstance(ch_n, int)
            or isinstance(ch_n, bool)
            or not isinstance(rnd, int)
            or isinstance(rnd, bool)
            or not isinstance(lkr, str)
            or not isinstance(secs, (int, float))
            or isinstance(secs, bool)
            or not math.isfinite(secs)
            or not isinstance(raw_faults, list)
            or not isinstance(raw_clean, list)
        ):
            continue
        faults: list[Fault] = []
        for item in raw_faults:
            if not isinstance(item, dict):
                continue
            f_ch: object = item.get("chapter")
            f_s: object = item.get("sentence")
            f_t: object = item.get("time")
            f_cat: object = item.get("category")
            f_sure: object = item.get("sure")
            f_desc: object = item.get("what")
            f_note: object = item.get("note")
            if (
                isinstance(f_ch, int)
                and not isinstance(f_ch, bool)
                and isinstance(f_s, int)
                and not isinstance(f_s, bool)
                and isinstance(f_t, (int, float))
                and not isinstance(f_t, bool)
                and math.isfinite(f_t)
                and isinstance(f_cat, str)
                and f_cat in _CATEGORY_MAP
                and isinstance(f_sure, bool)
                and isinstance(f_desc, str)
                and isinstance(f_note, str)
            ):
                faults.append(
                    Fault(
                        chapter=f_ch,
                        sentence=f_s,
                        time=float(f_t),
                        category=_CATEGORY_MAP[f_cat],
                        sure=f_sure,
                        what=f_desc,
                        note=f_note,
                    )
                )
        clean_tuple = tuple(x for x in raw_clean if isinstance(x, int) and not isinstance(x, bool))
        notes_tuple = tuple(x for x in raw_notes if isinstance(x, str)) if isinstance(raw_notes, list) else ()
        kept_val = raw_kept if isinstance(raw_kept, bool) else None
        err_val = raw_err if isinstance(raw_err, str) else None
        out.append(
            Look(
                chapter=ch_n,
                round=rnd,
                looker=lkr,
                seconds=float(secs),
                faults=tuple(faults),
                clean=clean_tuple,
                notes_sent=notes_tuple,
                kept=kept_val,
                error=err_val,
            )
        )
    return out


def standing_faults(looks: Sequence[Look]) -> list[Fault]:
    """Return the faults still standing after the last kept successful look for each chapter."""
    latest_by_chapter: dict[int, Look] = {}
    for lk in looks:
        if lk.ok and lk.kept is not False:
            latest_by_chapter[lk.chapter] = lk
    out: list[Fault] = []
    for ch_n in sorted(latest_by_chapter):
        out.extend(latest_by_chapter[ch_n].faults)
    return out


def format_fault(fault: Fault) -> str:
    """Format one standing fault line for `faults.txt` and terminal output."""
    level = "sure" if fault.sure else "likely"
    return f"ch{fault.chapter} s{fault.sentence} {fault.time:.1f}s {fault.category} {level}: {fault.what}"


def standing(film_folder: Path | folder.Folder, looks: Sequence[Look]) -> list[Fault]:
    """Compute standing faults from `looks`, write `<film folder>/faults.txt`, and return them."""
    root = _root_of(film_folder)
    faults = standing_faults(looks)
    text = "".join(f"{format_fault(f)}\n" for f in faults)
    folder.put(root / "faults.txt", text)
    return faults


def format_report(faults: Sequence[Fault], looks: Sequence[Look]) -> list[str]:
    """Format the summary lines printed by `film look` (and at the end of `make`/`redo`)."""
    lines: list[str] = []
    for lk in looks:
        if not lk.ok:
            lines.append(f"look: chapter {lk.chapter} did not run ({lk.error})")

    timings = ", ".join(
        f"ch{lk.chapter} {lk.seconds:.1f}s" if lk.ok else f"ch{lk.chapter} failed {lk.seconds:.1f}s"
        for lk in looks
    )
    timing_suffix = f" [{timings}]" if timings else ""
    if not faults:
        lines.append(f"look: no faults{timing_suffix}")
        return lines

    sure_n = sum(1 for f in faults if f.sure)
    likely_n = len(faults) - sure_n
    noun = "fault" if len(faults) == 1 else "faults"
    lines.append(f"look: {len(faults)} {noun} ({sure_n} sure, {likely_n} likely){timing_suffix}")
    for fault in faults:
        lines.append(format_fault(fault))
    return lines


# Standalone `film look` runner -------------------------------------------------------------------

def look_film(
    film_folder: Path | folder.Folder,
    chapters: Sequence[StagedChapter],
    *,
    request: str,
    audience: str | None = None,
    listen: bool = False,
    model: str = LOOK_MODEL,
    listen_model: str = LISTEN_MODEL,
    round_n: int = 1,
    say: Callable[[str], object] = print,
) -> tuple[list[Look], list[Fault]]:
    """Look at all given staged chapters in parallel, append to `looks.jsonl`, write `faults.txt`, and print."""
    agy_bin = require_agy() if listen else None
    root = _root_of(film_folder)
    if not chapters:
        faults = standing(root, ())
        for line in format_report(faults, ()):
            say(line)
        return [], faults

    def _inspect_one(item: StagedChapter) -> Look:
        ch, tl, d, said = item
        if not listen:
            return look_chapter(
                ch,
                tl,
                d,
                request=request,
                audience=audience,
                spoken=said,
                round_n=round_n,
                model=model,
            )
        t0 = time.monotonic()
        video = root / f"ch{ch.n}.mp4"
        with ThreadPoolExecutor(max_workers=2) as pair_ex:
            fut_primary = pair_ex.submit(
                look_chapter,
                ch,
                tl,
                d,
                request=request,
                audience=audience,
                spoken=said,
                round_n=round_n,
                model=model,
            )
            fut_listen = pair_ex.submit(
                listen_chapter,
                ch,
                tl,
                video,
                request=request,
                audience=audience,
                round_n=round_n,
                model=listen_model,
                agy_bin=agy_bin,
            )
            primary = fut_primary.result()
            listener = fut_listen.result()
        return merge_looks(primary, listener, seconds=time.monotonic() - t0)

    with ThreadPoolExecutor(max_workers=len(chapters)) as ex:
        looks = list(ex.map(_inspect_one, chapters))

    looks.sort(key=lambda lk: lk.chapter)
    for lk in looks:
        keep(root, lk)
    faults = standing(root, looks)
    for line in format_report(faults, looks):
        say(line)
    return looks, faults
