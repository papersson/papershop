"""QC: a language model inspects each rendered chapter for faults of fact, legibility and timing.

QC sees frame sheets (at most six 640x360 px frames per 1920x1080 sheet, each labelled with
sentence number and time) alongside the film's request, audience, and per-sentence words, times and
stage directions. With `--listen`, the listener (`agy`) also watches `chN.mp4` with its sound and
its faults are merged before the top `QC_NOTES` sure faults are chosen as one note.

All functions here are typed and pure except for process calls and atomic file writes, so `film qc`
and `make`/`redo` share the same core.
"""
from __future__ import annotations

import base64
import contextlib
import dataclasses
import fcntl
import json
import math
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Generator, Mapping, Sequence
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
    SceneCue,
    Show,
    Tint,
    Type,
    Write,
)
from .pictures import figure as pic_figure
from .pictures import frames, stage

QC_MODEL: str = writers.MODEL  # same default language model as the writers ("sonnet")
QC_NOTES: int = 3  # at most this many sure faults' notes sent to a chapter's writer in one round
SCOPED_RUN_MAX: int = 3  # at most this many adjacent sentences merged into one scoped QC note
QC_DEADLINE: float = 300.0  # s: overall wall-clock deadline per QC pass (including its repair turn)
TIME_TOLERANCE: float = 0.1  # s: rounding tolerance when checking fault times against chapter duration
LISTEN_MODEL: str = "gemini-4-neon-high"
PROMPTS: Path = Path(__file__).parent / "prompts"

type Category = Literal[
    "unshown",
    "wordless",
    "unreadable",
    "mistimed",
    "empty_frame",
    "misspoken",
]

CATEGORIES: tuple[Category, ...] = (
    "unshown",
    "wordless",
    "unreadable",
    "mistimed",
    "empty_frame",
    "misspoken",
)
VISUAL_CATEGORIES: tuple[Category, ...] = (
    "unshown",
    "wordless",
    "unreadable",
    "mistimed",
    "empty_frame",
)
_CATEGORY_MAP: dict[str, Category] = {
    "unshown": "unshown",
    "wordless": "wordless",
    "unreadable": "unreadable",
    "mistimed": "mistimed",
    "empty_frame": "empty_frame",
    "misspoken": "misspoken",
}

type FrameFn = Callable[[stage.Timeline, dict[str, cast.Drawing], int], str]
type AttemptCallback = Callable[[dict[str, object]], object]
type StagedChapter = tuple[story.Chapter, stage.Timeline, dict[str, cast.Drawing], list[words.Spoken]]

_QC_LOCK = threading.Lock()


class QCParseError(ValueError):
    """A QC answer did not parse strictly into the fixed JSON schema."""


@dataclass(frozen=True)
class SampleFrame:
    """One frame chosen for a sentence on a QC sheet."""
    sentence: int  # 1-based sentence number within the chapter
    frame: int     # 0-based frame index in the chapter timeline
    time: float    # frame / FPS in seconds
    tag: str       # "start", "mid", "end", or "cue"
    label: str     # e.g. "s7 41.2s start", "s7 43.0s cue"
    svg: str


@dataclass(frozen=True)
class Fault:
    """One fault of fact, legibility, timing or speech reported by QC or the listener."""
    chapter: int
    sentence: int | None
    time: float
    category: Category
    sure: bool
    what: str
    note: str


@dataclass(frozen=True)
class ScopedNote:
    """One scoped rewrite note targeting an inclusive 1-based sentence span `start..end`."""
    start: int
    end: int
    note: str
    faults: tuple[Fault, ...]


@dataclass(frozen=True)
class QcReport:
    """Result of one QC pass on one chapter; `error` is set when QC failed without failing the film."""
    chapter: int
    round: int
    checker: str
    seconds: float
    faults: tuple[Fault, ...]
    clean: tuple[int, ...]
    notes_sent: tuple[str, ...] = ()
    kept: bool | None = None
    error: str | None = None
    components: tuple[tuple[str, str | None], ...] = ()

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def complete(self) -> bool:
        return self.error is None and all(err is None for _, err in self.components)

    @property
    def failed_components(self) -> tuple[tuple[str, str], ...]:
        return tuple((name, err) for name, err in self.components if err is not None)

    @property
    def sure_count(self) -> int:
        return sum(1 for f in self.faults if f.sure)


def audit_chapter_audio(
    ch: story.Chapter,
    spoken: Sequence[words.Spoken],
    *,
    min_gap_s: float = 0.35,
    max_rms_db: float = -45.0,
) -> tuple[Fault, ...]:
    """Deterministically flag mid-phrase low-RMS silence cutouts (e.g. drifted breath indices) as `misspoken` faults."""
    faults: list[Fault] = []
    for idx, (sen, sp) in enumerate(zip(ch.sentences, spoken), start=1):
        tokens = tuple(sen.text.split())
        for hit in words.audit_mid_phrase_silences(sp, tokens, min_gap_s=min_gap_s, max_rms_db=max_rms_db):
            faults.append(
                Fault(
                    chapter=ch.n,
                    sentence=idx,
                    time=hit.gap_start,
                    category="misspoken",
                    sure=True,
                    what=(
                        f"mid-phrase {hit.gap_s:.2f}s low-RMS silence ({hit.rms_db:.1f} dBFS) between "
                        f"{hit.word!r} and {hit.next_word!r}"
                    ),
                    note=(
                        f"Remove or re-anchor the mid-phrase silence between {hit.word!r} and {hit.next_word!r} "
                        f"using punctuation-anchored `words.insert_breaths_by_anchor`."
                    ),
                )
            )
    return tuple(faults)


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


def _fallback_cue_landing(
    d: Direction,
    t_start: float,
    t_end: float,
    sen: story.Sentence,
    sp: words.Spoken | None,
) -> float | None:
    """Fallback landing time for a synthetic Timeline that did not populate `timeline.cues`.

    Delegates to `stage.direction_landing` and `pictures/figure.diagram_landing` so timing stays
    aligned with the renderer.
    """
    t_cue = _word_cue_time(d.cue, t_start, t_end, sen, sp)
    match d:
        case Pose(value=value) | Light(value=value):
            return stage.direction_landing(
                d, t_cue, t_cue, val_wait=t_cue if value else None, sent_end=t_end,
            )
        case Move() | Link() | Exit() | Mark() | Hold():
            return stage.direction_landing(d, t_cue, t_cue)
        case Type():
            return stage.direction_landing(
                d, t_cue, t_cue, typed_done=max(t_cue + stage.POSE, t_end - stage.TYPE_SLACK),
            )
        case Show() | Hide() | Dim() | LightInDiagram() | Draw() | MoveInDiagram() | Tint() | Write() | SceneCue():
            return pic_figure.diagram_landing(d, t_cue)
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

    Cue landing times come directly from `timeline.cues` (the renderer's own computed `done` and
    figure event times) when present, falling back to the renderer's pure helpers for synthetic
    timelines. Within each sentence, frames are ordered chronologically and any frame whose SVG
    is identical to the immediately preceding kept frame in the same sentence is dropped.
    """
    if len(chapter.sentences) != len(timeline.sentences):
        raise ValueError("qc: sentence/timeline count mismatch")
    if timeline.cues and len(timeline.cues) != len(chapter.sentences):
        raise ValueError("qc: sentence/timeline count mismatch")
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
        if timeline.cues:
            for landed in timeline.cues[k]:
                f_idx = clamp(math.ceil(landed * stage.FPS - stage.EPS))
                candidates.append((f_idx, 1, "cue"))
        else:
            for change in sen.changes:
                landed = _fallback_cue_landing(change, t_start, t_end, sen, sp)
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
    for page_idx, start in enumerate(range(0, len(samples), frames.QC_SHEET), 1):
        chunk = samples[start : start + frames.QC_SHEET]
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
    """Build the QC text prompt: instructions, film metadata, and per-sentence script + directions."""
    if len(chapter.sentences) != len(timeline.sentences):
        raise ValueError("qc: sentence/timeline count mismatch")
    instructions = (PROMPTS / "qc.md").read_text(encoding="utf-8").strip()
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
            f"Video: {video_name} (watch with sound; you may report `misspoken` faults as well as visual faults)."
        )
    elif sheet_labels:
        lines.append("Frame sheets attached (silent; do not report `misspoken` faults):")
        for name, labels in sheet_labels:
            lines.append(f"- {name}: {', '.join(labels)}")

    lines.append("")
    lines.append("## Chapter script and directions")
    for k, (sen, span) in enumerate(zip(chapter.sentences, timeline.sentences)):
        s_num = k + 1
        t_start, t_end = span
        lines.append(f"Sentence {s_num} ({t_start:.1f}s-{t_end:.1f}s): {sen.text}")
        for change in sen.changes:
            lines.append(f"  {format_direction(change, sen.words)}")
    return "\n".join(lines) + "\n"


# Section 2: strict JSON parsing and Claude stream-json session -----------------------------------

_FENCE_RE = re.compile(r"```(?:json|JSON)?[ \t]*(?:\r?\n)?(.*?)(?:\r?\n)?[ \t]*```", re.DOTALL)


def _clean_line(text: str) -> str:
    return " ".join(text.split())


def parse_answer(
    raw: str,
    *,
    chapter: int,
    valid_sentences: frozenset[int],
    allow_misspoken: bool = False,
    duration: float | None = None,
) -> tuple[tuple[Fault, ...], tuple[int, ...]]:
    """Strictly parse a QC JSON reply into `(faults, clean)`.

    Accepts one JSON object, optionally enclosed in one complete JSON code fence; rejects any
    other surrounding prose. Validates times against `duration` with `TIME_TOLERANCE` (0.1 s).
    Raises `QCParseError` with a specific reason on any syntax, schema, type, or value violation.
    """
    text = raw.strip()
    if not text:
        raise QCParseError("empty answer")
    if text.startswith("```"):
        m = _FENCE_RE.fullmatch(text)
        if m is not None and "```" not in m.group(1):
            text = m.group(1).strip()
    try:
        loaded: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise QCParseError(f"invalid JSON at line {exc.lineno} column {exc.colno}: {exc.msg}") from None

    if not isinstance(loaded, dict):
        raise QCParseError("top-level JSON value must be an object with keys 'faults' and 'clean'")

    keys = {str(k) for k in loaded}
    if keys != {"faults", "clean"}:
        raise QCParseError(f"top-level JSON object must have exact keys 'faults' and 'clean', got {sorted(keys)}")

    raw_faults: object = loaded.get("faults")
    raw_clean: object = loaded.get("clean")
    if not isinstance(raw_faults, list):
        raise QCParseError("'faults' must be a list")
    if not isinstance(raw_clean, list):
        raise QCParseError("'clean' must be a list")

    faults: list[Fault] = []
    faulted_sentences: set[int] = set()
    expected_fault_keys = {"sentence", "time", "category", "sure", "what", "note"}
    for idx, entry in enumerate(raw_faults):
        if not isinstance(entry, dict):
            raise QCParseError(f"faults[{idx}] must be an object")
        entry_keys = {str(k) for k in entry}
        if entry_keys != expected_fault_keys:
            raise QCParseError(
                f"faults[{idx}] must have exact keys {sorted(expected_fault_keys)}, got {sorted(entry_keys)}"
            )

        raw_sent: object = entry.get("sentence")
        if not isinstance(raw_sent, int) or isinstance(raw_sent, bool):
            raise QCParseError(f"faults[{idx}].sentence must be an integer")
        if raw_sent not in valid_sentences:
            raise QCParseError(
                f"faults[{idx}].sentence {raw_sent} is not in chapter sentences {sorted(valid_sentences)}"
            )

        raw_time: object = entry.get("time")
        if not isinstance(raw_time, (int, float)) or isinstance(raw_time, bool) or not math.isfinite(raw_time):
            raise QCParseError(f"faults[{idx}].time must be a finite number")
        t_val = float(raw_time)
        if t_val < 0.0:
            raise QCParseError(f"faults[{idx}].time must be non-negative, got {t_val}")
        if duration is not None and t_val > duration + TIME_TOLERANCE:
            raise QCParseError(
                f"faults[{idx}].time {t_val} exceeds chapter duration {duration:.1f}s"
            )

        raw_cat: object = entry.get("category")
        if not isinstance(raw_cat, str) or raw_cat not in _CATEGORY_MAP:
            raise QCParseError(
                f"faults[{idx}].category must be one of {', '.join(CATEGORIES)}, got {raw_cat!r}"
            )
        cat = _CATEGORY_MAP[raw_cat]
        if cat == "misspoken" and not allow_misspoken:
            raise QCParseError(
                f"faults[{idx}].category 'misspoken' is only allowed when listening to video with sound"
            )

        raw_sure: object = entry.get("sure")
        if not isinstance(raw_sure, bool):
            raise QCParseError(f"faults[{idx}].sure must be a boolean (true or false)")

        raw_desc: object = entry.get("what")
        if not isinstance(raw_desc, str) or not raw_desc.strip():
            raise QCParseError(f"faults[{idx}].what must be a non-empty string")

        raw_note: object = entry.get("note")
        if not isinstance(raw_note, str) or not raw_note.strip():
            raise QCParseError(f"faults[{idx}].note must be a non-empty string")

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
            raise QCParseError(f"clean[{idx}] must be an integer")
        if item not in valid_sentences:
            raise QCParseError(
                f"clean[{idx}] {item} is not in chapter sentences {sorted(valid_sentences)}"
            )
        if item in seen_clean:
            raise QCParseError(f"clean lists sentence {item} more than once")
        if item in faulted_sentences:
            raise QCParseError(f"sentence {item} appears in both 'faults' and 'clean'")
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


class _QCSession:
    """One `claude` stream-json process started via `writers.start`, able to send image content blocks.

    Bounded by one overall wall-clock `deadline` across sending requests, reading replies, and the
    repair turn; on timeout kills and reaps the process and closes both pipes.
    """

    def __init__(self, model: str, *, deadline: float | None = None) -> None:
        self._deadline = (time.monotonic() + QC_DEADLINE) if deadline is None else deadline
        self.proc = writers.start(model)
        stdin = self.proc.stdin
        stdout = self.proc.stdout
        if stdin is None or stdout is None:
            self._stdin = stdin
            self._stdout = stdout
            self.close()
            raise RuntimeError("claude process has no stdin/stdout pipes")
        self._stdin = stdin
        self._stdout = stdout
        self._lines: queue.Queue[bytes] = queue.Queue()

        def _pump() -> None:
            try:
                for raw_line in stdout:
                    self._lines.put(raw_line)
            except (OSError, ValueError):
                pass
            finally:
                self._lines.put(b"")

        threading.Thread(target=_pump, daemon=True).start()

    def _remaining(self) -> float:
        left = self._deadline - time.monotonic()
        if left <= 0.0:
            self.close()
            raise RuntimeError(f"claude timed out after {QC_DEADLINE:.0f} s")
        return left

    def _write_bounded(self, payload: bytes) -> None:
        assert self._stdin is not None
        stdin = self._stdin
        err: list[BaseException] = []
        done = threading.Event()

        def _writer() -> None:
            try:
                stdin.write(payload)
                stdin.flush()
            except BaseException as exc:
                err.append(exc)
            finally:
                done.set()

        threading.Thread(target=_writer, daemon=True).start()
        left = self._remaining()
        if not done.wait(timeout=left):
            self.close()
            raise RuntimeError(f"claude timed out after {QC_DEADLINE:.0f} s")
        if err:
            raise err[0]

    def _wait_bounded(self, timeout: float) -> int | None:
        try:
            return self.proc.wait(timeout=max(0.0, timeout))
        except subprocess.TimeoutExpired:
            return None
        except TypeError:
            res: list[int] = []
            done = threading.Event()

            def _waiter() -> None:
                try:
                    res.append(self.proc.wait())
                except OSError:
                    pass
                finally:
                    done.set()

            threading.Thread(target=_waiter, daemon=True).start()
            if not done.wait(timeout=max(0.0, timeout)):
                return None
            return res[0] if res else -1

    def say(self, content: str | list[dict[str, object]]) -> tuple[str, writers.Timing]:
        t0 = time.monotonic()
        first_text: float | None = None
        first_line: float | None = None
        parts: list[str] = []
        buf = ""
        payload = (json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n").encode("utf-8")
        self._write_bounded(payload)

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
        code = self._wait_bounded(max(0.0, self._deadline - time.monotonic()))
        if code is None:
            self.close()
            raise RuntimeError(f"claude timed out after {QC_DEADLINE:.0f} s")
        raise RuntimeError(f"claude exited before answering (code {code})")

    def _next(self) -> bytes:
        left = self._remaining()
        wait_for = min(writers.SILENT, left)
        try:
            return self._lines.get(timeout=wait_for)
        except queue.Empty:
            self.close()
            if time.monotonic() >= self._deadline:
                raise RuntimeError(f"claude timed out after {QC_DEADLINE:.0f} s") from None
            raise RuntimeError(f"claude wrote nothing for {writers.SILENT:.0f} s") from None

    def close(self) -> None:
        try:
            self.proc.kill()
        except OSError:
            pass
        for pipe in (self._stdin, self._stdout):
            if pipe is None:
                continue
            close_fn = getattr(pipe, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except OSError:
                    pass
        try:
            self.proc.wait(timeout=5.0)
        except TypeError:
            try:
                self.proc.wait()
            except OSError:
                pass
        except (OSError, subprocess.TimeoutExpired):
            pass


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    if not text:
        return type(exc).__name__
    return text.splitlines()[0][:200]


def _attempt_record(
    chapter: int,
    round_n: int,
    checker_name: str,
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
        "checker": checker_name,
        "repair": repair,
        "accepted": accepted,
        "error": error,
        "text": text,
        "first_text": timing["first_text"],
        "first_line": timing["first_line"],
        "done": timing["done"],
        "tokens": timing["tokens"],
    }


def qc_chapter(
    chapter: story.Chapter,
    timeline: stage.Timeline,
    drawings: dict[str, cast.Drawing],
    *,
    request: str,
    audience: str | None = None,
    spoken: Sequence[words.Spoken] | None = None,
    round_n: int = 1,
    model: str = QC_MODEL,
    frame_fn: FrameFn | None = None,
    sheets_dir: Path | None = None,
    on_attempt: AttemptCallback | None = None,
) -> QcReport:
    """Have QC (`claude`) inspect one chapter's rendered frame sheets and return a typed `QcReport`.

    On a parse error, asks once more on the same process. If it fails twice or cannot be reached,
    returns a failed `QcReport` (`ok == False`, `error` set) instead of raising so the film is not lost.
    """
    checker_name = f"claude:{model}"
    t0 = time.monotonic()
    if not chapter.sentences:
        return QcReport(chapter=chapter.n, round=round_n, checker=checker_name, seconds=0.0, faults=(), clean=())

    valid_sentences = frozenset(range(1, len(chapter.sentences) + 1))
    deadline = t0 + QC_DEADLINE
    owned_tmp: Path | None = None
    session: _QCSession | None = None
    try:
        samples = choose_frames(chapter, timeline, drawings, spoken, frame_fn=frame_fn)
        if sheets_dir is not None:
            work_dir = sheets_dir
        else:
            owned_tmp = Path(tempfile.mkdtemp(prefix=f"qc-ch{chapter.n}-"))
            work_dir = owned_tmp
        sheets = render_sheets(samples, work_dir, prefix=f"ch{chapter.n}-sheet")
        sheet_meta = [(path.name, labels) for path, labels in sheets]
        prompt = build_prompt(chapter, timeline, request=request, audience=audience, sheet_labels=sheet_meta)
        content = _image_content_blocks(sheets, prompt)

        session = _QCSession(model, deadline=deadline)
        raw, timing = session.say(content)
        try:
            faults, clean = parse_answer(
                raw,
                chapter=chapter.n,
                valid_sentences=valid_sentences,
                allow_misspoken=False,
                duration=timeline.seconds,
            )
            if on_attempt is not None:
                on_attempt(
                    _attempt_record(
                        chapter.n,
                        round_n,
                        checker_name,
                        repair=False,
                        accepted=True,
                        error=None,
                        text=raw,
                        timing=timing,
                    )
                )
            return QcReport(
                chapter=chapter.n,
                round=round_n,
                checker=checker_name,
                seconds=round(time.monotonic() - t0, 3),
                faults=faults,
                clean=clean,
            )
        except QCParseError as first_err:
            if on_attempt is not None:
                on_attempt(
                    _attempt_record(
                        chapter.n,
                        round_n,
                        checker_name,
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
                    raw2,
                    chapter=chapter.n,
                    valid_sentences=valid_sentences,
                    allow_misspoken=False,
                    duration=timeline.seconds,
                )
            except QCParseError as second_err:
                if on_attempt is not None:
                    on_attempt(
                        _attempt_record(
                            chapter.n,
                            round_n,
                            checker_name,
                            repair=True,
                            accepted=False,
                            error=str(second_err),
                            text=raw2,
                            timing=timing2,
                        )
                    )
                return QcReport(
                    chapter=chapter.n,
                    round=round_n,
                    checker=checker_name,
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
                        checker_name,
                        repair=True,
                        accepted=True,
                        error=None,
                        text=raw2,
                        timing=timing2,
                    )
                )
            return QcReport(
                chapter=chapter.n,
                round=round_n,
                checker=checker_name,
                seconds=round(time.monotonic() - t0, 3),
                faults=faults2,
                clean=clean2,
            )
    except Exception as exc:
        return QcReport(
            chapter=chapter.n,
            round=round_n,
            checker=checker_name,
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


def decode_agy_envelope(raw: str) -> str:
    """Decode the `--output-format json` CLI envelope from `agy` (matching `verifier/judges.py`).

    Rejects an error envelope or empty/missing response so CLI diagnostics are never treated as
    language-model answer text.
    """
    idx = raw.find("{")
    if idx < 0:
        raise RuntimeError("agy: missing JSON envelope in stdout")
    try:
        env: object = json.loads(raw[idx:])
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"agy: invalid JSON envelope ({exc.msg})") from None
    if not isinstance(env, dict):
        raise RuntimeError("agy: JSON envelope must be an object")
    if env.get("status") == "ERROR":
        raise RuntimeError(f"agy: {env.get('error') or 'error status'}")
    response: object = env.get("response")
    if not isinstance(response, str) or not response.strip():
        raise RuntimeError(f"agy: {env.get('error') or 'empty response'}")
    return response


def _run_agy(
    agy_bin: str,
    prompt: str,
    model: str,
    add_dir: Path,
    *,
    timeout: float = QC_DEADLINE,
) -> tuple[str, float]:
    if timeout <= 0.0:
        raise RuntimeError(f"agy timed out after {QC_DEADLINE:.0f} s")
    t0 = time.monotonic()
    cmd = [
        agy_bin,
        "-p",
        prompt,
        "--model",
        model,
        "--print-timeout",
        "0",
        "--output-format",
        "json",
        "--disable-slash-commands",
        "--add-dir",
        str(add_dir),
    ]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            cwd=add_dir,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"agy timed out after {QC_DEADLINE:.0f} s") from None
    elapsed = time.monotonic() - t0
    if res.returncode != 0:
        detail = _clean_line(res.stderr.strip() or res.stdout.strip() or f"exit code {res.returncode}")
        raise RuntimeError(f"agy failed: {detail[:200]}")
    return decode_agy_envelope(res.stdout), elapsed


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
) -> QcReport:
    """Have the listener (`agy`) watch `chN.mp4` with its sound and return a typed `QcReport` (`misspoken` faults allowed)."""
    checker_name = f"agy:{model}"
    t0 = time.monotonic()
    if not chapter.sentences:
        return QcReport(chapter=chapter.n, round=round_n, checker=checker_name, seconds=0.0, faults=(), clean=())
    if not video_path.is_file():
        return QcReport(
            chapter=chapter.n,
            round=round_n,
            checker=checker_name,
            seconds=round(time.monotonic() - t0, 3),
            faults=(),
            clean=(),
            error=f"missing chapter video {video_path.name}",
        )
    resolved_agy = agy_bin if agy_bin is not None else find_agy()
    if resolved_agy is None:
        return QcReport(
            chapter=chapter.n,
            round=round_n,
            checker=checker_name,
            seconds=round(time.monotonic() - t0, 3),
            faults=(),
            clean=(),
            error="agy not found on PATH",
        )

    valid_sentences = frozenset(range(1, len(chapter.sentences) + 1))
    deadline = t0 + QC_DEADLINE
    work_dir: Path | None = None
    try:
        work_dir = Path(tempfile.mkdtemp(prefix=f"listen-ch{chapter.n}-"))
        staged_video = _stage_video_into(video_path, work_dir)
        prompt = build_prompt(
            chapter,
            timeline,
            request=request,
            audience=audience,
            video_name=str(staged_video.resolve()),
        )
        (work_dir / "prompt.txt").write_text(prompt, encoding="utf-8")

        raw, sec1 = _run_agy(
            resolved_agy, prompt, model, work_dir, timeout=deadline - time.monotonic(),
        )
        try:
            faults, clean = parse_answer(
                raw,
                chapter=chapter.n,
                valid_sentences=valid_sentences,
                allow_misspoken=True,
                duration=timeline.seconds,
            )
            if on_attempt is not None:
                on_attempt({
                    "chapter": chapter.n,
                    "round": round_n,
                    "checker": checker_name,
                    "repair": False,
                    "accepted": True,
                    "error": None,
                    "text": raw,
                    "done": sec1,
                })
            return QcReport(
                chapter=chapter.n,
                round=round_n,
                checker=checker_name,
                seconds=round(time.monotonic() - t0, 3),
                faults=faults,
                clean=clean,
            )
        except QCParseError as first_err:
            if on_attempt is not None:
                on_attempt({
                    "chapter": chapter.n,
                    "round": round_n,
                    "checker": checker_name,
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
            raw2, sec2 = _run_agy(
                resolved_agy, repair_prompt, model, work_dir, timeout=deadline - time.monotonic(),
            )
            try:
                faults2, clean2 = parse_answer(
                    raw2,
                    chapter=chapter.n,
                    valid_sentences=valid_sentences,
                    allow_misspoken=True,
                    duration=timeline.seconds,
                )
            except QCParseError as second_err:
                if on_attempt is not None:
                    on_attempt({
                        "chapter": chapter.n,
                        "round": round_n,
                        "checker": checker_name,
                        "repair": True,
                        "accepted": False,
                        "error": str(second_err),
                        "text": raw2,
                        "done": sec2,
                    })
                return QcReport(
                    chapter=chapter.n,
                    round=round_n,
                    checker=checker_name,
                    seconds=round(time.monotonic() - t0, 3),
                    faults=(),
                    clean=(),
                    error=f"answer did not parse twice: {second_err}",
                )
            if on_attempt is not None:
                on_attempt({
                    "chapter": chapter.n,
                    "round": round_n,
                    "checker": checker_name,
                    "repair": True,
                    "accepted": True,
                    "error": None,
                    "text": raw2,
                    "done": sec2,
                })
            return QcReport(
                chapter=chapter.n,
                round=round_n,
                checker=checker_name,
                seconds=round(time.monotonic() - t0, 3),
                faults=faults2,
                clean=clean2,
            )
    except Exception as exc:
        return QcReport(
            chapter=chapter.n,
            round=round_n,
            checker=checker_name,
            seconds=round(time.monotonic() - t0, 3),
            faults=(),
            clean=(),
            error=_first_line(exc),
        )
    finally:
        if work_dir is not None:
            shutil.rmtree(work_dir, ignore_errors=True)


def merge_reports(primary: QcReport, listener: QcReport, *, seconds: float | None = None) -> QcReport:
    """Merge a primary (sheet) report and a listener (video) report for the same chapter.

    Preserves each component's success or failure in `components`. A partially successful report
    reports available faults, while `complete` is False so `should_keep` never approves a rewrite
    against a fully successful report.

    When both succeed, faults are interleaved by rank in their own lists (first of each, then
    second of each, primary first), deduplicating on `(sentence, category)` and promoting `sure`
    when either QC or the listener is sure.
    """
    combined_checker = f"{primary.checker}+{listener.checker}"
    elapsed = round(primary.seconds + listener.seconds, 3) if seconds is None else round(seconds, 3)
    comps: tuple[tuple[str, str | None], ...] = (
        (primary.checker, primary.error),
        (listener.checker, listener.error),
    )

    if not primary.ok and not listener.ok:
        return QcReport(
            chapter=primary.chapter,
            round=primary.round,
            checker=combined_checker,
            seconds=elapsed,
            faults=(),
            clean=(),
            error=f"{primary.checker}: {primary.error}; {listener.checker}: {listener.error}",
            components=comps,
        )
    if not primary.ok:
        return dataclasses.replace(listener, checker=combined_checker, seconds=elapsed, components=comps)
    if not listener.ok:
        return dataclasses.replace(primary, checker=combined_checker, seconds=elapsed, components=comps)

    merged: list[Fault] = []
    index_by_key: dict[tuple[int | None, Category], int] = {}
    max_len = max(len(primary.faults), len(listener.faults))
    for rank in range(max_len):
        for source in (primary.faults, listener.faults):
            if rank >= len(source):
                continue
            fault = source[rank]
            key = (fault.sentence, fault.category)
            existing_idx = index_by_key.get(key)
            if existing_idx is None:
                index_by_key[key] = len(merged)
                merged.append(fault)
            else:
                existing = merged[existing_idx]
                if not existing.sure and fault.sure:
                    merged[existing_idx] = fault

    faulted_sentences = {f.sentence for f in merged if f.sentence is not None}
    merged_clean = tuple(sorted((set(primary.clean) | set(listener.clean)) - faulted_sentences))
    return QcReport(
        chapter=primary.chapter,
        round=primary.round,
        checker=combined_checker,
        seconds=elapsed,
        faults=tuple(merged),
        clean=merged_clean,
        components=comps,
    )


# Section 3: notes selection, keep-or-revert rule, `qc.jsonl`, and `faults.txt` -------------------

QC_REWRITE_PREFIX = (
    "Keep every direction that already works; change only what these notes name, "
    "and do not add members to a beat."
)


def selected_notes(report: QcReport, *, limit: int = QC_NOTES) -> tuple[str, ...]:
    """At most `limit` sure faults' notes, most harmful first; likely faults are never chosen."""
    if not report.ok or limit <= 0:
        return ()
    return tuple(_clean_line(f.note) for f in report.faults if f.sure)[:limit]


def notes_for(report: QcReport, *, limit: int = QC_NOTES) -> str | None:
    """One single-line note text combining the fixed rewrite guard and up to `limit` sure faults' notes, or None if none."""
    notes = selected_notes(report, limit=limit)
    if not notes:
        return None
    body = notes[0] if len(notes) == 1 else " ".join(f"{idx}. {note}" for idx, note in enumerate(notes, 1))
    return f"{QC_REWRITE_PREFIX} {body}"


def scoped_notes_for(
    report: QcReport,
    *,
    max_sentence: int | None = None,
    max_run: int = SCOPED_RUN_MAX,
) -> tuple[tuple[ScopedNote, ...], int]:
    """Group a QC report's sure faults into scoped notes, merging faults on the same or adjacent
    sentences into runs of at most `max_run` (3) sentences (splitting longer runs).

    Likely faults are never sent. Sure faults naming no valid sentence (`sentence is None`,
    `sentence < 1`, or `sentence > max_sentence`) are not sent and are returned as the count."""
    if not report.ok or max_run <= 0:
        return (), 0
    by_sent: dict[int, list[Fault]] = {}
    unnamed = 0
    for flt in report.faults:
        if not flt.sure:
            continue
        sent = flt.sentence
        if sent is None or sent < 1 or (max_sentence is not None and sent > max_sentence):
            unnamed += 1
            continue
        by_sent.setdefault(sent, []).append(flt)
    if not by_sent:
        return (), unnamed
    runs: list[list[int]] = []
    for sent in sorted(by_sent):
        if (
            runs
            and sent == runs[-1][-1] + 1
            and (sent - runs[-1][0] + 1) <= max_run
        ):
            runs[-1].append(sent)
        else:
            runs.append([sent])
    notes: list[ScopedNote] = []
    for run in runs:
        start, end = run[0], run[-1]
        run_faults: list[Fault] = [flt for s_num in run for flt in by_sent[s_num]]
        if len(run_faults) == 1:
            note_text = _clean_line(run_faults[0].note)
        else:
            parts: list[str] = []
            seen_notes: set[str] = set()
            for flt in run_faults:
                cleaned = _clean_line(flt.note)
                if cleaned in seen_notes:
                    continue
                seen_notes.add(cleaned)
                if start == end:
                    parts.append(cleaned)
                else:
                    parts.append(f"s{flt.sentence}: {cleaned}")
            note_text = parts[0] if len(parts) == 1 else "; ".join(parts)
        notes.append(ScopedNote(start=start, end=end, note=note_text, faults=tuple(run_faults)))
    return tuple(notes), unnamed


def format_unnamed_sure(count: int) -> str:
    """Format the one-line notice for sure faults that named no sentence and were not sent."""
    if count == 1:
        return "qc: 1 sure fault names no sentence and was not sent"
    return f"qc: {count} sure faults name no sentence and were not sent"


def should_keep(before: QcReport, after: QcReport) -> bool:
    """True when a rewrite round should be kept: both reports succeeded, an incomplete report never
    approves against a complete one, and sure faults strictly went down."""
    if not before.ok or not after.ok:
        return False
    if before.complete and not after.complete:
        return False
    if not before.complete and not after.complete:
        before_ok = {name for name, err in before.components if err is None}
        after_ok = {name for name, err in after.components if err is None}
        if before_ok and not before_ok.issubset(after_ok):
            return False
    return after.sure_count < before.sure_count


def _root_of(film_folder: Path | folder.Folder) -> Path:
    return film_folder.root if isinstance(film_folder, folder.Folder) else film_folder


@contextlib.contextmanager
def _qc_transaction(root: Path) -> Generator[None]:
    """Serialize `qc.jsonl` append, history read, and `faults.txt` replacement across threads and processes."""
    lock_dir = root / ".cache"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with _QC_LOCK:
        with open(lock_dir / ".qc.lock", "a+b") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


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


def _report_to_dict(report: QcReport) -> dict[str, object]:
    rec: dict[str, object] = {
        "chapter": report.chapter,
        "round": report.round,
        "checker": report.checker,
        "seconds": round(report.seconds, 3),
        "faults": [_fault_to_dict(f) for f in report.faults],
        "clean": list(report.clean),
        "notes_sent": list(report.notes_sent),
        "kept": report.kept,
        "error": report.error,
    }
    if report.components:
        rec["components"] = [
            {"checker": name, "ok": err is None, "error": err}
            for name, err in report.components
        ]
    return rec


def _append_reports_unlocked(root: Path, reports: Sequence[QcReport]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "qc.jsonl"
    if not reports:
        return path
    payload = "".join(json.dumps(_report_to_dict(rep)) + "\n" for rep in reports)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(payload)
        fh.flush()
    return path


def format_build_refusals(refused: Mapping[int, folder.RefusedChapter]) -> list[str]:
    """Format build-time chapter refusals (and placeholder title cards) for `faults.txt`."""
    lines: list[str] = []
    for ch_n in sorted(refused):
        rc = refused[ch_n]
        if rc.kind == "placeholder_card":
            if rc.card is not None and rc.card.strip():
                card_desc = " / ".join(_clean_line(ln) for ln in rc.card.splitlines() if ln.strip())
            else:
                card_desc = f"Chapter {ch_n} couldn't be drawn"
            lines.append(
                f'ch{ch_n} refusal unstageable: no attempt could be staged; '
                f'replaced by a 3s title card ("{card_desc}")'
            )
        for rec in rc.refusals:
            reason = _clean_line(rec.reason)
            if rec.sentence is not None and rec.sentence > 0:
                where = f"ch{ch_n} s{rec.sentence}"
            elif rec.line > 0:
                where = f"ch{ch_n} line {rec.line}"
            else:
                where = f"ch{ch_n}"
            lines.append(f"{where} refusal {rec.id}: {reason}")
    return lines


def _write_standing_unlocked(root: Path, reports: Sequence[QcReport]) -> list[Fault]:
    faults = standing_faults(reports)
    refused = folder.read_refused(root)
    lines = [*format_build_refusals(refused), *(format_fault(f) for f in faults)]
    text = "".join(f"{ln}\n" for ln in lines)
    folder.put(root / "faults.txt", text)
    return faults


def keep(film_folder: Path | folder.Folder, report: QcReport) -> Path:
    """Append one JSON line for `report` to `<film folder>/qc.jsonl` (locked across threads/processes)."""
    root = _root_of(film_folder)
    with _qc_transaction(root):
        return _append_reports_unlocked(root, (report,))


def read_reports(film_folder: Path | folder.Folder) -> list[QcReport]:
    """Read back typed `QcReport` records from `<film folder>/qc.jsonl`."""
    path = _root_of(film_folder) / "qc.jsonl"
    if not path.is_file():
        return []
    out: list[QcReport] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        rec: object = json.loads(raw_line)
        if not isinstance(rec, dict):
            continue
        ch_n: object = rec.get("chapter")
        rnd: object = rec.get("round")
        chk: object = rec.get("checker")
        secs: object = rec.get("seconds")
        raw_faults: object = rec.get("faults")
        raw_clean: object = rec.get("clean")
        raw_notes: object = rec.get("notes_sent")
        raw_kept: object = rec.get("kept")
        raw_err: object = rec.get("error")
        raw_comps: object = rec.get("components")
        if (
            not isinstance(ch_n, int)
            or isinstance(ch_n, bool)
            or not isinstance(rnd, int)
            or isinstance(rnd, bool)
            or not isinstance(chk, str)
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
                and (f_s is None or (isinstance(f_s, int) and not isinstance(f_s, bool)))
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
        comps: list[tuple[str, str | None]] = []
        if isinstance(raw_comps, list):
            for c_item in raw_comps:
                if not isinstance(c_item, dict):
                    continue
                c_name: object = c_item.get("checker")
                c_err: object = c_item.get("error")
                if isinstance(c_name, str) and (c_err is None or isinstance(c_err, str)):
                    comps.append((c_name, c_err))
        clean_tuple = tuple(x for x in raw_clean if isinstance(x, int) and not isinstance(x, bool))
        notes_tuple = tuple(x for x in raw_notes if isinstance(x, str)) if isinstance(raw_notes, list) else ()
        kept_val = raw_kept if isinstance(raw_kept, bool) else None
        err_val = raw_err if isinstance(raw_err, str) else None
        out.append(
            QcReport(
                chapter=ch_n,
                round=rnd,
                checker=chk,
                seconds=float(secs),
                faults=tuple(faults),
                clean=clean_tuple,
                notes_sent=notes_tuple,
                kept=kept_val,
                error=err_val,
                components=tuple(comps),
            )
        )
    return out


def standing_faults(reports: Sequence[QcReport]) -> list[Fault]:
    """Return the faults still standing after the last kept successful QC report for each chapter."""
    latest_by_chapter: dict[int, QcReport] = {}
    for rep in reports:
        if rep.ok and rep.kept is not False:
            latest_by_chapter[rep.chapter] = rep
    out: list[Fault] = []
    for ch_n in sorted(latest_by_chapter):
        out.extend(latest_by_chapter[ch_n].faults)
    return out


def format_fault(fault: Fault) -> str:
    """Format one standing fault line for `faults.txt` and terminal output."""
    level = "sure" if fault.sure else "likely"
    where = (
        f"ch{fault.chapter} s{fault.sentence}"
        if fault.sentence is not None and fault.sentence > 0
        else f"ch{fault.chapter}"
    )
    return f"{where} {fault.time:.1f}s {fault.category} {level}: {fault.what}"


def standing(film_folder: Path | folder.Folder, reports: Sequence[QcReport]) -> list[Fault]:
    """Compute standing faults from `reports`, write `<film folder>/faults.txt`, and return them."""
    root = _root_of(film_folder)
    with _qc_transaction(root):
        return _write_standing_unlocked(root, reports)


def record_and_standing(film_folder: Path | folder.Folder, new_reports: Sequence[QcReport]) -> list[Fault]:
    """Atomically append `new_reports` to `qc.jsonl`, read full history, update `faults.txt`, and return standing faults."""
    root = _root_of(film_folder)
    with _qc_transaction(root):
        if new_reports:
            _append_reports_unlocked(root, new_reports)
        return _write_standing_unlocked(root, read_reports(root))


def refresh_standing(film_folder: Path | folder.Folder) -> list[Fault]:
    """Read full `qc.jsonl` history under lock, update `faults.txt`, and return standing faults."""
    root = _root_of(film_folder)
    with _qc_transaction(root):
        return _write_standing_unlocked(root, read_reports(root))


def format_sure_changes(reports: Sequence[QcReport]) -> str:
    """Format per-chapter before/after sure-fault counts for the closing `qc:` line."""
    by_ch: dict[int, list[QcReport]] = {}
    for rep in reports:
        if rep.checker == "rewrite":
            continue
        by_ch.setdefault(rep.chapter, []).append(rep)
    parts: list[str] = []
    for ch_n in sorted(by_ch):
        ch_reps = by_ch[ch_n]
        first_ok = next((rep for rep in ch_reps if rep.ok), None)
        if first_ok is None:
            continue
        last_kept = first_ok
        for rep in ch_reps:
            if rep.ok and rep.kept is not False:
                last_kept = rep
        parts.append(f"ch{ch_n} {first_ok.sure_count} -> {last_kept.sure_count} sure")
    return ", ".join(parts)


def format_report(faults: Sequence[Fault], reports: Sequence[QcReport]) -> list[str]:
    """Format the summary lines printed by `film qc` (and at the end of `make`/`redo`)."""
    actual_reports = [rep for rep in reports if rep.checker != "rewrite"]
    lines: list[str] = []
    for rep in actual_reports:
        if not rep.ok:
            lines.append(f"qc: chapter {rep.chapter} did not run ({rep.error})")
        elif rep.failed_components:
            for comp_name, comp_err in rep.failed_components:
                lines.append(f"qc: chapter {rep.chapter} {comp_name} did not run ({comp_err})")

    multi_round = any(rep.round > 1 for rep in actual_reports) or len({rep.chapter for rep in actual_reports}) < len(actual_reports)
    timing_parts: list[str] = []
    for rep in actual_reports:
        tag = f"ch{rep.chapter} r{rep.round}" if multi_round else f"ch{rep.chapter}"
        if rep.ok:
            timing_parts.append(f"{tag} {rep.seconds:.1f}s")
        else:
            timing_parts.append(f"{tag} failed {rep.seconds:.1f}s")
    timings = ", ".join(timing_parts)
    timing_suffix = f" [{timings}]" if timings else ""
    if not faults:
        lines.append(f"qc: no faults{timing_suffix}")
        return lines

    sure_n = sum(1 for f in faults if f.sure)
    likely_n = len(faults) - sure_n
    noun = "fault" if len(faults) == 1 else "faults"
    lines.append(f"qc: {len(faults)} {noun} ({sure_n} sure, {likely_n} likely){timing_suffix}")
    for fault in faults:
        lines.append(format_fault(fault))
    return lines


# Standalone `film qc` runner ---------------------------------------------------------------------

def qc_film(
    film_folder: Path | folder.Folder,
    chapters: Sequence[StagedChapter],
    *,
    request: str,
    audience: str | None = None,
    listen: bool = False,
    model: str = QC_MODEL,
    listen_model: str = LISTEN_MODEL,
    round_n: int = 1,
    say: Callable[[str], object] = print,
) -> tuple[list[QcReport], list[Fault]]:
    """Run QC on all given staged chapters in parallel, append to `qc.jsonl`, write `faults.txt`, and print."""
    agy_bin = require_agy() if listen else None
    root = _root_of(film_folder)
    if not chapters:
        faults = refresh_standing(root)
        for line in format_report(faults, ()):
            say(line)
        return [], faults

    def _inspect_one(item: StagedChapter) -> QcReport:
        ch, tl, d, said = item
        if not listen:
            return qc_chapter(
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
                qc_chapter,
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
        return merge_reports(primary, listener, seconds=time.monotonic() - t0)

    with ThreadPoolExecutor(max_workers=len(chapters)) as ex:
        reports = list(ex.map(_inspect_one, chapters))

    reports.sort(key=lambda rep: rep.chapter)
    faults = record_and_standing(root, reports)
    for line in format_report(faults, reports):
        say(line)
    return reports, faults
