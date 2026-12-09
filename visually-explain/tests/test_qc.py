"""Tests for QC (`film/qc.py`) and its loop inside `make` and `redo`:
frame selection & renderer cue landing, 3x2 sheet layout & SVG ID isolation, prompt text,
strict JSON parsing (code fences, duration bounds, empty valid set, six categories), overall
deadlines & hangs, `agy --output-format json` envelope & staging, interleaved merging &
conservative keep rule, transaction-locked `qc.jsonl`/`faults.txt`, stale-render refusal in
`film qc`, default single-pass report-only QC, `--no-qc` byte-equality, and `--qc-rounds`
(keeping improved rounds, byte-for-byte restore on worse/failed rounds, `--qc-rounds 2` early
stop, concurrent chapters). Never calls a real language model or `agy`."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from film import cast, direction, figure, folder, make, qc, sound, story, words, writers
from film.pictures import figure as pic_figure
from film.pictures import frames, stage
from language import fake_qc
from test_story import HASH, HASH_PLAN
from test_writers import Fake

FIXTURES = Path(__file__).parent / "fixtures" / "qc"
HASH_FIXTURE_DIR = Path(__file__).parent / "fixtures" / "hash"
FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

ONE_PLAN = HASH_PLAN.split("H 1")[0] + "H 1 One key | | opens: a tag | closes: a slot\n"
TWO_PLAN = ONE_PLAN + "H 2 Two keys | | opens: a slot | closes: a chain\n"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _chapter_text_16(word: str) -> str:
    """A 16-sentence (160-word) chapter valid for `ONE_PLAN`/`TWO_PLAN` and all 1..16 fixtures."""
    used = ["> tag.rest", "> hasher.idle", "> table.empty", "> chain.single"]
    return "".join(
        ("B One idea.\n" if i % 4 == 0 else "")
        + f"S The tag and the {word} rest here for sentence number {i}.\n{used[i % 4]}\n"
        for i in range(16)
    )


def _hash_chapter_and_timeline() -> tuple[story.Plan, story.Chapter, stage.Timeline, list[words.Spoken]]:
    plan = story.parse_plan(HASH_PLAN, 1)
    ch = story.parse_chapter(HASH, plan, 1)
    spans: list[tuple[float, float]] = []
    spoken: list[words.Spoken] = []
    t = 1.0
    for sen in ch.sentences:
        dur = max(1.2, 0.35 * len(sen.words))
        spans.append((t, t + dur))
        step = dur / max(len(sen.words), 1)
        starts = tuple(i * step for i in range(len(sen.words)))
        ends = tuple((i + 1) * step for i in range(len(sen.words)))
        spoken.append(words.Spoken(np.zeros(2400, np.float32), starts, ends))
        t += dur + 0.6
    tl = stage.Timeline(
        seconds=t + 2.0,
        sentences=tuple(spans),
        keys=(),
        look=cast.look(plan),
        tracks=(),
    )
    return plan, ch, tl, spoken


def _svg(tag: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
        f'<rect width="1920" height="1080" fill="#111"/><text x="960" y="540">{tag}</text></svg>'
    )


def _fake_ask(text: str) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
    ws = story.split_words(text)
    toks = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
    n_samp = int((0.1 + 0.25 * len(ws)) * words.RATE)
    freq = 220.0 + (sum(map(ord, text)) % 200)
    t = np.arange(n_samp, dtype=np.float32) / words.RATE
    return (0.2 * np.sin(2 * np.pi * freq * t)).astype(np.float32), toks


def _render_hash_fixture(
    monkeypatch: pytest.MonkeyPatch,
    film_dir: Path,
    *,
    chapters: int = 1,
) -> None:
    """Copy `tests/fixtures/hash` (optionally extending to 2 chapters) and render it offline."""
    shutil.copytree(HASH_FIXTURE_DIR, film_dir)
    shutil.rmtree(film_dir / "kokoro_cache", ignore_errors=True)
    if chapters == 2:
        plan_text = (film_dir / "plan.txt").read_text(encoding="utf-8").rstrip("\n")
        plan_text += "\nH 2 Second chapter walkthrough. | | opens: table | closes: chain\n"
        (film_dir / "plan.txt").write_text(plan_text + "\n", encoding="utf-8")
        ch1 = (film_dir / "ch1.txt").read_text(encoding="utf-8")
        ch2 = (
            ch1.replace("*hash table*", "hash table")
            .replace("*buckets*", "buckets")
            .replace("*hash function*", "hash function")
            .replace("*key*", "key")
            .replace("*collision*", "collision")
            .replace("*chain*", "chain")
        )
        (film_dir / "ch2.txt").write_text(ch2, encoding="utf-8")
    (film_dir / "request.txt").write_text("How does a hash table handle collisions?\n", encoding="utf-8")

    monkeypatch.setattr(words, "_ask", _fake_ask)
    monkeypatch.setattr(
        frames,
        "render",
        lambda tl, drawings, out: out.write_bytes(hashlib.sha256(repr(tl).encode()).digest()),
    )
    monkeypatch.setattr(
        frames,
        "encode_audio",
        lambda s, out, cuts=None: out.write_bytes(hashlib.sha256(s.tobytes()).digest()),
    )
    monkeypatch.setattr(
        frames,
        "join",
        lambda pics, audio, out, frame_counts=None: out.write_bytes(
            b"P:" + b"".join(p.read_bytes() for p in pics) + b"|A:" + b"".join(a.read_bytes() for a in audio)
        ),
    )
    asyncio.run(make.render(film_dir))


class _OfflineMakeHarness:
    """Offline fake environment for `make.make` and `make.redo` with controllable writer and QC."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *,
        chapters: int = 1,
        chapter_words: dict[int, list[str]] | None = None,
    ) -> None:
        self.plan_text = TWO_PLAN if chapters == 2 else ONE_PLAN
        self.chapters = chapters
        self.chapter_words: dict[int, list[str]] = (
            {k: list(v) for k, v in chapter_words.items()}
            if chapter_words is not None
            else {n: [f"table{n}v{i}" for i in range(5)] for n in range(1, chapters + 1)}
        )
        self.writer_calls: list[tuple[int, str]] = []
        self.writer_meta: list[tuple[int, str, bool, float | None, int]] = []
        self.sentence_calls: list[tuple[int, int, int, str]] = []
        self.sentence_meta: list[tuple[int, int, int, str, bool, float | None, int]] = []
        self._scoped_word: dict[int, str] = {}
        self._scoped_prev_k: dict[int, int] = {}
        self.join_targets: list[str] = []
        self.lock = threading.Lock()

        mp = monkeypatch
        mp.setattr(writers, "warm", lambda *a, **k: None)
        mp.setattr(words, "start", lambda: None)
        mp.setattr(writers, "plan", self._plan)
        mp.setattr(writers, "chapter", self._chapter)
        mp.setattr(writers, "sentences", self._sentences)
        mp.setattr(writers, "ask", self._ask)
        mp.setattr(folder.Folder, "drawing", lambda self_f, text, m, **kw: f"drawing of {m.id}")
        mp.setattr(cast, "look", lambda plan: cast.Look({}, 3.0, 0))
        mp.setattr(words, "speak", self._speak)
        mp.setattr(stage, "stage", self._stage)
        mp.setattr(frames, "render", self._render)
        mp.setattr(frames, "encode_audio", lambda samples, out, cuts=None: out.write_bytes(b"aac"))
        mp.setattr(frames, "join", self._join)
        mp.setattr(frames, "_png", lambda svg, out: out.write_bytes(FAKE_PNG))
        mp.setattr(stage, "frame", lambda _tl, _d, i: _svg(f"f-{i // 30}"))
        mp.setattr(sound, "track", lambda tl, spoken: (np.zeros(frames.frame_count(tl) * 800, np.float32),) * 2)

    def _plan(self, request, minutes, source=None, log=print, on_line=None, audience=None, warn="", record=None, text_min=None):
        if on_line is not None:
            for ln in self.plan_text.splitlines():
                on_line(ln)
        return story.parse_plan(self.plan_text, self.chapters), self.plan_text

    def _chapter(
        self,
        plan,
        n,
        log=print,
        on_line=None,
        request="",
        audience=None,
        grow=False,
        previous=None,
        keep=None,
        warn="",
        pace=1.0,
        record=None,
        text_min=None,
        validate=None,
        drawings=None,
        prev_fault=None,
        repair_validate=None,
        hedge=True,
        overall_deadline=None,
        max_repairs=1,
    ):
        point = plan.heads[n - 1].point
        with self.lock:
            self.writer_calls.append((n, point))
            self.writer_meta.append((n, point, hedge, overall_deadline, max_repairs))
            queue_words = self.chapter_words.setdefault(n, ["table"])
            word = queue_words.pop(0) if len(queue_words) > 1 else queue_words[0]
        text = _chapter_text_16(word)
        if on_line is not None:
            for ln in text.splitlines():
                on_line(ln)
        ch = story.parse_chapter(text, plan, n)
        if record is not None:
            record(
                attempt=1,
                repair=False,
                accepted=True,
                taken=True,
                refusals=(),
                text=text,
                tokens=len(text) // 4,
                seconds=0.01,
            )
        return ch, text

    def _sentences(
        self,
        plan,
        n,
        previous,
        k_start,
        k_end,
        note,
        log=print,
        on_line=None,
        request="",
        audience=None,
        qc_notes="",
        warn="",
        pace=1.0,
        record=None,
        text_min=None,
        validate=None,
        drawings=None,
        prev_fault=None,
        repair_validate=None,
        preexisting=frozenset(),
        refusals_out=None,
        hedge=True,
        overall_deadline=None,
        max_repairs=1,
    ):
        with self.lock:
            self.sentence_calls.append((n, k_start, k_end, note))
            self.sentence_meta.append((n, k_start, k_end, note, hedge, overall_deadline, max_repairs))
            prev_k = self._scoped_prev_k.get(n, 10**9)
            if k_start <= prev_k or n not in self._scoped_word:
                queue_words = self.chapter_words.setdefault(n, ["table"])
                self._scoped_word[n] = queue_words.pop(0) if len(queue_words) > 1 else queue_words[0]
            self._scoped_prev_k[n] = k_start
            word = self._scoped_word[n]
        used = ["> tag.rest", "> hasher.idle", "> table.empty", "> chain.single"]
        repl_lines: list[str] = []
        for s_num in range(k_start, k_end + 1):
            idx = s_num - 1
            repl_lines.append(f"S The tag and the {word} rest here for sentence number {idx}.")
            repl_lines.append(used[idx % 4])
        repl = "\n".join(repl_lines)
        spliced, _ = writers.splice_sentences(previous, k_start, k_end, repl)
        ch = story.parse_chapter(spliced, plan, n, on_disk=True, text_min=text_min)
        if record is not None:
            record(
                attempt=1,
                repair=False,
                accepted=True,
                taken=True,
                refusals=(),
                text=repl,
                tokens=len(repl) // 4,
                seconds=0.01,
            )
        return ch, spliced

    def _ask(self, prompt, model="sonnet", on_line=None):
        who = prompt.rsplit("Brief: ", 1)[1].split(":")[0]
        return f"drawing text of {who}"

    def _speak(self, text, ws, keep, **kw):
        return words.Spoken(np.zeros(2400, np.float32), (0.0,) * len(ws), (0.1,) * len(ws))

    def _stage(self, ch, plan, drawings, spoken, look, *a, **kw):
        spans = tuple((1.0 + 2.5 * k, 2.8 + 2.5 * k) for k in range(len(ch.sentences)))
        # Deterministic key per chapter text so distinct drafts render distinct bytes while equal drafts match byte-for-byte.
        text_tag = (sum(ord(c) for s in ch.sentences for c in s.text) % 500) / 1000.0
        # 48.0 s = 1440 frames (multiple of ALIGN=32), accommodates all 1..16 fixture timestamps up to 33.4s.
        return stage.Timeline(seconds=48.0, sentences=spans, keys=(0.5 + ch.n / 10 + text_tag,), look=look, tracks=())

    def _render(self, tl, drawings, out):
        digest = hashlib.sha256(repr(tl).encode()).digest()
        out.write_bytes(digest)

    def _join(self, pics, audio, out, frame_counts=None):
        with self.lock:
            self.join_targets.append(out.name)
        out.write_bytes(b"".join(p.read_bytes() for p in pics))


def _folder_snapshot(root: Path, *, ignore_names: frozenset[str] = frozenset()) -> dict[str, bytes]:
    """Read every file in `root` (top-level + `cast/` + `.cache/ch*.from`), excluding `ignore_names`."""
    snap: dict[str, bytes] = {}
    for p in sorted(root.iterdir()):
        if p.name in ignore_names or p.name == ".cache":
            continue
        if p.is_file():
            snap[p.name] = p.read_bytes()
        elif p.is_dir():
            for sub in sorted(p.rglob("*")):
                if sub.is_file():
                    snap[str(sub.relative_to(root))] = sub.read_bytes()
    cache = root / ".cache"
    if cache.is_dir():
        for p in sorted(cache.glob("ch*.from")):
            if p.is_file():
                snap[str(p.relative_to(root))] = p.read_bytes()
    return snap


# --- Section 1: frames chosen, renderer cue landing, sheets, SVG ID isolation, and prompt text ---

def test_choose_frames_picks_start_mid_end_and_cues_and_drops_identical_svgs():
    plan = story.parse_plan(HASH_PLAN, 1)
    ch = story.Chapter(
        n=1,
        beats=("b1",),
        sentences=(
            story.Sentence(
                text="We slide the tag now.",
                words=("We", "slide", "the", "tag", "now"),
                introduces=(),
                changes=(
                    story.Pose(
                        story.InstanceName(story.MemberId("tag")),
                        story.PoseName("slide"),
                        cue=1,
                    ),
                ),
                beat=0,
            ),
            story.Sentence(
                text="Everything stays still here.",
                words=("Everything", "stays", "still", "here"),
                introduces=(),
                changes=(story.Hold(),),
                beat=0,
            ),
            story.Sentence(
                text="Then the table fills up.",
                words=("Then", "the", "table", "fills", "up"),
                introduces=(),
                changes=(
                    story.Pose(
                        story.InstanceName(story.MemberId("table")),
                        story.PoseName("filled"),
                        cue=3,
                    ),
                ),
                beat=0,
            ),
        ),
    )
    spoken = [
        words.Spoken(np.zeros(100, np.float32), (0.0, 0.4, 0.8, 1.2, 1.6), (0.4, 0.8, 1.2, 1.6, 2.0)),
        words.Spoken(np.zeros(100, np.float32), (0.0, 0.5, 1.0, 1.5), (0.5, 1.0, 1.5, 2.0)),
        words.Spoken(np.zeros(100, np.float32), (0.0, 0.5, 1.0, 1.5, 2.0), (0.5, 1.0, 1.5, 2.0, 2.5)),
    ]
    tl = stage.Timeline(
        seconds=12.0,
        sentences=((1.0, 3.0), (4.0, 6.0), (7.0, 9.5)),
        keys=(),
        look=cast.look(plan),
        tracks=(),
    )

    def fake_frame(_tl: stage.Timeline, _d: dict[str, cast.Drawing], i: int) -> str:
        t = i / stage.FPS
        if t < 1.89:
            return _svg("s1-before")
        if t < 2.5:
            return _svg("s1-after-pose")
        if t < 3.5:
            return _svg("s1-end")
        if t < 8.99:
            return _svg("static-s2")
        return _svg("s3-after-fill")

    samples = qc.choose_frames(ch, tl, {}, spoken, frame_fn=fake_frame)
    by_s: dict[int, list[qc.SampleFrame]] = {}
    for s in samples:
        by_s.setdefault(s.sentence, []).append(s)

    assert [(s.tag, round(s.time, 1)) for s in by_s[1]] == [("start", 1.0), ("cue", 1.9), ("end", 3.0)]
    assert [s.label for s in by_s[1]] == ["s1 1.0s start", "s1 1.9s cue", "s1 3.0s end"]
    assert [(s.tag, round(s.time, 1)) for s in by_s[2]] == [("start", 4.0)]
    assert [(s.tag, round(s.time, 1)) for s in by_s[3]] == [("start", 7.0), ("cue", 9.0)]


def test_choose_frames_uses_renderer_landing_times_and_checks_sentence_count():
    # 1. Stage a real chapter with late long `Type` and a `Pose` value delayed for a later term.
    plan = story.Plan(
        title="Demo typing and delayed values",
        rule="Code types at least one frame per character.",
        example="A long line typed late.",
        look="paper | calm",
        cast={
            "card": story.Member("card", "a card", ("body",), ("idle",), "small"),
            "box": story.Member("box", "a box", ("body",), ("idle",), "small"),
        },
        code={"demo": story.Code("demo", "python", ("x = 'a very long line that takes more than 40 characters'",))},
        heads=(story.Head(1, "Typing and reveal", ("secret",), "card", "code"),),
    )
    card_d = cast.Drawing(
        "card",
        (0.0, 0.0, 200.0, 150.0),
        {"": '<g data-part="body"/>', "body": '<rect x="20" y="30" width="160" height="90" fill="accent2"/>'},
        {"": (100.0, 75.0), "body": (100.0, 75.0)},
        {"body": ""},
        {"idle": {}},
        label=("body", 30.0, 45.0, 140.0, 60.0),
    )
    box_d = cast.Drawing(
        "box",
        (0.0, 0.0, 200.0, 150.0),
        {"": '<g data-part="body"/>', "body": '<rect x="20" y="30" width="160" height="90" fill="accent2"/>'},
        {"": (100.0, 75.0), "body": (100.0, 75.0)},
        {"body": ""},
        {"idle": {}},
    )
    ch = story.Chapter(
        n=1,
        beats=("b1",),
        sentences=(
            story.Sentence(
                text="First the card arrives.",
                words=("First", "the", "card", "arrives"),
                introduces=(),
                changes=(
                    direction.Pose(direction.InstanceName(direction.MemberId("card")), direction.PoseName("idle"), value="secret"),
                ),
                beat=0,
            ),
            story.Sentence(
                text="Now the secret types out.",
                words=("Now", "the", "secret", "types", "out"),
                introduces=("secret",),
                changes=(
                    direction.Type(direction.InstanceName(direction.MemberId("demo")), 1, 1, "1", cue=4),
                ),
                beat=0,
            ),
        ),
    )
    sp = [
        words.Spoken(np.zeros(24000, np.float32), (0.0, 0.25, 0.5, 0.75), (0.25, 0.5, 0.75, 1.0)),
        words.Spoken(np.zeros(28800, np.float32), (0.0, 0.2, 0.4, 0.9, 1.0), (0.2, 0.4, 0.9, 1.0, 1.2)),
    ]
    tl = stage.stage(ch, plan, {"card": card_d, "box": box_d}, sp, cast.look(plan))
    code_actor = next(a for a in tl.tracks if a.kind == "code")
    expected_type_frame = max(code_actor.typed[0]) + 1
    expected_type_done = expected_type_frame / stage.FPS
    # Typing started at 1.0s of a 1.2s sentence with >50 chars -> lands well after sentence end.
    assert expected_type_done > tl.sentences[1][1]
    assert any(abs(c - expected_type_done) < 1e-6 for c in tl.cues[1])
    # Delayed value ("secret") from sentence 0 reveals at start of sentence 1 + FADE.
    expected_reveal = tl.sentences[1][0] + stage.FADE
    assert any(abs(c - expected_reveal) < 1e-6 for c in tl.cues[1])

    samples = qc.choose_frames(ch, tl, {"card": card_d, "box": box_d}, sp, frame_fn=lambda _t, _d, i: _svg(str(i)))
    s2_cue_frames = {s.frame for s in samples if s.sentence == 2 and s.tag == "cue"}
    assert expected_type_frame in s2_cue_frames

    # 2. Figure timeline: LightInDiagram(slow=True) lands at t_cue + FOCUS (not 2*FOCUS), while Dim(slow=True) uses 2*FOCUS.
    fig_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">'
        '<rect id="a" x="100" y="100" width="300" height="200" fill="accent2" stroke="ink" stroke-width="5"/>'
        '<rect id="b" x="600" y="100" width="300" height="200" fill="accent2" stroke="ink" stroke-width="5"/>'
        "</svg>"
    )
    fig_look = cast.look(plan)
    fig_parsed = figure.parse("diag", "two boxes", fig_svg, fig_look)
    fig_plan = story.Plan(
        title="Figure cues",
        rule="Light uses FOCUS; dim slow uses twice FOCUS.",
        example="Two boxes.",
        look="paper | calm",
        cast={},
        code={},
        heads=(story.Head(1, "Two boxes", (), "boxes", "boxes"),),
        figures={"diag": fig_parsed},
    )
    fig_ch = story.Chapter(
        n=1,
        beats=("b1",),
        sentences=(
            story.Sentence(
                text="Focus on box a slowly.",
                words=("Focus", "on", "box", "a", "slowly"),
                introduces=(),
                changes=(direction.LightInDiagram(direction.DiagramId("diag"), (direction.PartName("a"),), cue=1, slow=True),),
                beat=0,
            ),
            story.Sentence(
                text="Quiet box b slowly.",
                words=("Quiet", "box", "b", "slowly"),
                introduces=(),
                changes=(direction.Dim(direction.DiagramId("diag"), (direction.PartName("b"),), cue=1, slow=True),),
                beat=0,
            ),
        ),
        figures=("diag",),
    )
    fig_sp = [
        words.Spoken(np.zeros(48000, np.float32), (0.0, 0.4, 0.8, 1.2, 1.6), (0.4, 0.8, 1.2, 1.6, 2.0)),
        words.Spoken(np.zeros(48000, np.float32), (0.0, 0.5, 1.0, 1.5), (0.5, 1.0, 1.5, 2.0)),
    ]
    fig_tl = stage.stage(fig_ch, fig_plan, {}, fig_sp, fig_look)
    assert abs(fig_tl.cues[0][0] - (fig_tl.sentences[0][0] + 0.4 + stage.FOCUS)) < 1e-6
    assert abs(fig_tl.cues[1][0] - (fig_tl.sentences[1][0] + 0.5 + stage.FOCUS * pic_figure.SLOW)) < 1e-6

    # 3. Sentence/timeline count mismatch raises ValueError instead of silently dropping sentences.
    short_tl = stage.Timeline(
        seconds=10.0,
        sentences=tl.sentences[:1],
        keys=(),
        look=tl.look,
        tracks=(),
    )
    with pytest.raises(ValueError, match="sentence/timeline count mismatch"):
        qc.choose_frames(ch, short_tl, {"card": card_d, "box": box_d}, sp)
    with pytest.raises(ValueError, match="sentence/timeline count mismatch"):
        qc.build_prompt(ch, short_tl, request="test")


def test_labelled_sheet_svg_is_3x2_two_rows_within_bounds_and_isolates_ids():
    svgs = [_svg(f"f{i}") for i in range(6)]
    labels = [
        "s1 0.6s start",
        "s1 1.1s cue",
        "s1 2.4s end",
        "s2 3.0s start",
        "s2 4.2s mid",
        "s2 5.4s end",
    ]
    sheet_svg = frames.labelled_sheet_svg(svgs, labels)
    for label in labels:
        assert f">{label}</text>" in sheet_svg
    tiles = [
        (float(x), float(y), float(w), float(h))
        for x, y, w, h in re.findall(
            r'<svg x="([0-9.]+)" y="([0-9.]+)" width="([0-9.]+)" height="([0-9.]+)"',
            sheet_svg,
        )
    ]
    assert len(tiles) == 6
    # Row 0 and row 1 placements: 3 columns x 2 rows, each 640x360 inside 1920x1080 without overlap.
    assert [t[0] for t in tiles[:3]] == [0.0, 640.0, 1280.0]
    assert [t[0] for t in tiles[3:]] == [0.0, 640.0, 1280.0]
    assert len({t[1] for t in tiles[:3]}) == 1 and len({t[1] for t in tiles[3:]}) == 1
    assert tiles[0][1] + tiles[0][3] < tiles[3][1]
    assert all(w >= 640.0 and h == 360.0 and x + w <= 1920.0 and y + h <= 1080.0 for x, y, w, h in tiles)

    # Two tiles defining the same mask/symbol IDs with visibly different contents stay isolated.
    tile_a = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
        '<defs><mask id="figure-part-reveal"><rect x="0" y="0" width="200" height="1080" fill="#fff"/></mask>'
        '<circle id="dot" cx="10" cy="10" r="5" fill="#f00"/></defs>'
        '<path id="road" d="M 0 500 L 1920 500" stroke-dasharray="10 10" mask="url(#figure-part-reveal)"/>'
        '<use href="#dot" xlink:href="#dot"/></svg>'
    )
    tile_b = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
        '<defs><mask id="figure-part-reveal"><rect x="0" y="0" width="1800" height="1080" fill="#fff"/></mask>'
        '<circle id="dot" cx="20" cy="20" r="9" fill="#0f0"/></defs>'
        '<path id="road" d="M 0 500 L 1920 500" stroke-dasharray="10 10" mask="url(#figure-part-reveal)"/>'
        '<use href="#dot" xlink:href="#dot"/></svg>'
    )
    isolated = frames.labelled_sheet_svg([tile_a, tile_b], ["s1 1.0s cue", "s1 2.0s end"])
    assert 'id="figure-part-reveal"' not in isolated
    assert "url(#figure-part-reveal)" not in isolated
    assert 'href="#dot"' not in isolated
    assert 'xlink:href="#dot"' not in isolated
    assert 'id="qc-0-figure-part-reveal"' in isolated and 'mask="url(#qc-0-figure-part-reveal)"' in isolated
    assert 'id="qc-1-figure-part-reveal"' in isolated and 'mask="url(#qc-1-figure-part-reveal)"' in isolated
    assert 'href="#qc-0-dot"' in isolated and 'xlink:href="#qc-0-dot"' in isolated
    assert 'href="#qc-1-dot"' in isolated and 'xlink:href="#qc-1-dot"' in isolated
    assert 'width="200"' in isolated and 'width="1800"' in isolated

    with pytest.raises(ValueError, match="at most 6"):
        frames.labelled_sheet_svg([_svg("x")] * 7, [f"s{i}" for i in range(7)])
    with pytest.raises(ValueError, match="labels"):
        frames.labelled_sheet_svg([_svg("x")] * 2, ["s1"])


def test_render_sheets_splits_into_pages_of_at_most_six(monkeypatch, tmp_path):
    written: list[tuple[Path, list[str]]] = []

    def fake_labelled_sheet(svgs, labels, out: Path) -> None:
        written.append((out, list(labels)))
        out.write_bytes(FAKE_PNG)

    monkeypatch.setattr(frames, "labelled_sheet", fake_labelled_sheet)
    samples = [
        qc.SampleFrame(sentence=i + 1, frame=i * 30, time=float(i), tag="start", label=f"s{i + 1} {i:.1f}s start", svg=_svg(str(i)))
        for i in range(8)
    ]
    pages = qc.render_sheets(samples, tmp_path / "sheets", prefix="ch1")
    assert len(pages) == 2
    assert len(pages[0][1]) == 6 and len(pages[1][1]) == 2
    assert [p.name for p, _ in pages] == ["ch1-1.png", "ch1-2.png"]


def test_build_prompt_carries_request_audience_words_times_directions_and_updated_rules():
    _, ch, tl, _ = _hash_chapter_and_timeline()
    prompt = qc.build_prompt(
        ch,
        tl,
        request="How does a hash table handle collisions?",
        audience="a software developer learning data structures",
        sheet_labels=[("ch1-sheet-1.png", ["s1 1.0s start", "s1 1.8s cue"])],
    )
    assert "Request: How does a hash table handle collisions?" in prompt
    assert "Audience: a software developer learning data structures" in prompt
    assert "Chapter: 1" in prompt
    assert "ch1-sheet-1.png: s1 1.0s start, s1 1.8s cue" in prompt
    for k, (sen, (a, b)) in enumerate(zip(ch.sentences, tl.sentences), 1):
        assert f"Sentence {k} ({a:.1f}s-{b:.1f}s): {sen.text}" in prompt
    assert "> tag.slide @file" in prompt
    assert "> tag -> table.slot2 @two" in prompt
    assert "> hasher.compute (2) @two" in prompt
    assert "> hold" in prompt
    assert "`unshown`" in prompt and "`wordless`" in prompt and "`misspoken`" in prompt
    assert "Empty space or a small subject alone is not a fault." in prompt
    assert "Do not report a fault caused only by the contact sheet." in prompt
    assert "Sparse sheets alone do not prove that something was absent throughout a sentence." in prompt


# --- Section 2: strict JSON parsing, code fences, duration bounds, deadlines, and repair ---------

def test_parse_answer_parses_valid_and_fenced_and_rejects_invalid_and_impossible_times():
    valid = frozenset(range(1, 17))
    raw_good = _fixture("good_ch1.json")
    faults, clean = qc.parse_answer(raw_good, chapter=1, valid_sentences=valid, allow_misspoken=False, duration=40.0)
    assert len(faults) == 5
    assert faults[0].sentence == 7 and faults[0].category == "unshown" and faults[0].sure is True
    assert faults[1].sentence == 3 and faults[1].category == "wordless" and faults[1].sure is True
    assert faults[4].sentence == 6 and faults[4].category == "empty_frame" and faults[4].sure is False
    assert clean == (1, 2, 4, 5, 8, 9, 12, 13, 14, 15, 16)

    # Single complete JSON code fence accepted, surrounding prose rejected.
    fenced_faults, fenced_clean = qc.parse_answer(
        f"```json\n{raw_good}\n```", chapter=1, valid_sentences=valid, duration=40.0
    )
    assert fenced_faults == faults and fenced_clean == clean
    bare_fenced, _ = qc.parse_answer(f"```\n{raw_good}\n```", chapter=1, valid_sentences=valid, duration=40.0)
    assert bare_fenced == faults
    with pytest.raises(qc.QCParseError, match="invalid JSON"):
        qc.parse_answer(f"Here it is:\n```json\n{raw_good}\n```", chapter=1, valid_sentences=valid, duration=40.0)

    # Times validated against chapter duration with 0.1s tolerance.
    at_edge = json.dumps({
        "faults": [{"sentence": 1, "time": 40.05, "category": "unshown", "sure": True, "what": "x", "note": "y"}],
        "clean": [],
    })
    assert len(qc.parse_answer(at_edge, chapter=1, valid_sentences=valid, duration=40.0)[0]) == 1
    impossible_time = json.dumps({
        "faults": [{"sentence": 1, "time": 99999, "category": "unshown", "sure": True, "what": "x", "note": "y"}],
        "clean": [],
    })
    with pytest.raises(qc.QCParseError, match="exceeds chapter duration"):
        qc.parse_answer(impossible_time, chapter=1, valid_sentences=valid, duration=40.0)

    # Empty valid_sentences rejects any sentence number.
    with pytest.raises(qc.QCParseError, match="not in chapter"):
        qc.parse_answer(at_edge, chapter=1, valid_sentences=frozenset())
    with pytest.raises(qc.QCParseError, match="not in chapter"):
        qc.parse_answer(json.dumps({"faults": [], "clean": [1]}), chapter=1, valid_sentences=frozenset())

    # Misspoken fault rejected for silent sheets, allowed for listener.
    with pytest.raises(qc.QCParseError, match="misspoken"):
        qc.parse_answer(_fixture("bad_misspoken_from_sheets.json"), chapter=1, valid_sentences=valid, allow_misspoken=False)
    v_faults, _ = qc.parse_answer(_fixture("listen_ch1.json"), chapter=1, valid_sentences=valid, allow_misspoken=True)
    assert any(f.category == "misspoken" for f in v_faults)

    # Retired category names are rejected.
    for old_cat in ("not_shown", "empty_words", "voice"):
        old_payload = json.dumps({
            "faults": [{"sentence": 1, "time": 1.0, "category": old_cat, "sure": True, "what": "x", "note": "y"}],
            "clean": [],
        })
        with pytest.raises(qc.QCParseError, match="category"):
            qc.parse_answer(old_payload, chapter=1, valid_sentences=valid, allow_misspoken=True)

    with pytest.raises(qc.QCParseError, match="invalid JSON"):
        qc.parse_answer(_fixture("bad_not_json.txt"), chapter=1, valid_sentences=valid)
    with pytest.raises(qc.QCParseError, match="category"):
        qc.parse_answer(_fixture("bad_schema.json"), chapter=1, valid_sentences=valid)

    bad_bool = json.dumps({
        "faults": [{"sentence": True, "time": 1.0, "category": "unshown", "sure": True, "what": "x", "note": "y"}],
        "clean": [],
    })
    with pytest.raises(qc.QCParseError, match="integer"):
        qc.parse_answer(bad_bool, chapter=1, valid_sentences=valid)

    overlap = json.dumps({
        "faults": [{"sentence": 1, "time": 1.0, "category": "unshown", "sure": True, "what": "x", "note": "y"}],
        "clean": [1],
    })
    with pytest.raises(qc.QCParseError, match="both"):
        qc.parse_answer(overlap, chapter=1, valid_sentences=valid)

    out_of_range = json.dumps({"faults": [], "clean": [99]})
    with pytest.raises(qc.QCParseError, match="not in chapter"):
        qc.parse_answer(out_of_range, chapter=1, valid_sentences=valid)


def test_qc_chapter_sends_images_repairs_once_and_gives_up_without_failing(monkeypatch):
    _, ch, tl, spoken = _hash_chapter_and_timeline()
    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(FAKE_PNG))
    frame_fn = lambda _tl, _d, i: _svg(f"f-{i // 30}")

    started: list[fake_qc.FakeClaudeProcess] = []

    def start_repair(model: str) -> fake_qc.FakeClaudeProcess:
        assert model == qc.QC_MODEL
        proc = fake_qc.FakeClaudeProcess([_fixture("bad_not_json.txt"), _fixture("good_ch1.json")])
        started.append(proc)
        return proc

    monkeypatch.setattr(writers, "start", start_repair)
    attempts: list[dict[str, object]] = []
    res = qc.qc_chapter(
        ch, tl, {}, request="How does a hash table handle collisions?",
        spoken=spoken, frame_fn=frame_fn, on_attempt=attempts.append,
    )
    assert res.ok and len(res.faults) == 5 and res.sure_count == 4
    assert len(started) == 1 and len(started[0].contents) == 2
    first_content = started[0].contents[0]
    assert isinstance(first_content, list)
    image_blocks = [b for b in first_content if isinstance(b, dict) and b.get("type") == "image"]
    assert image_blocks and base64.b64decode(image_blocks[0]["source"]["data"]) == FAKE_PNG
    assert isinstance(started[0].contents[1], str) and "invalid JSON" in started[0].contents[1]
    assert [a["accepted"] for a in attempts] == [False, True]
    assert [a["repair"] for a in attempts] == [False, True]

    monkeypatch.setattr(
        writers,
        "start",
        lambda model: fake_qc.FakeClaudeProcess([_fixture("bad_not_json.txt"), _fixture("bad_schema.json")]),
    )
    failed = qc.qc_chapter(
        ch, tl, {}, request="How does a hash table handle collisions?", spoken=spoken, frame_fn=frame_fn
    )
    assert not failed.ok and failed.error is not None and "twice" in failed.error and failed.faults == ()

    def missing_claude(model: str):
        raise FileNotFoundError("No such file or directory: 'claude'")

    monkeypatch.setattr(writers, "start", missing_claude)
    unreachable = qc.qc_chapter(
        ch, tl, {}, request="How does a hash table handle collisions?", spoken=spoken, frame_fn=frame_fn
    )
    assert not unreachable.ok and unreachable.error is not None and "claude" in unreachable.error


def test_claude_qc_deadline_handles_endlessly_active_process_and_blocked_stdin(monkeypatch):
    _, ch, tl, spoken = _hash_chapter_and_timeline()
    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(FAKE_PNG))
    monkeypatch.setattr(qc, "QC_DEADLINE", 0.15)
    frame_fn = lambda _tl, _d, i: _svg(f"f-{i // 30}")

    # 1. Process that keeps emitting non-result status lines forever (defeats a silence-only timeout).
    class _ChattyProcess:
        def __init__(self) -> None:
            self._out: queue.Queue[bytes | None] = queue.Queue()
            self.alive = True
            self.killed = False
            self.reaped = False
            self.stdin_closed = False
            self.stdout_closed = False
            self.stdin = self
            self.stdout = self

        def write(self, data: bytes) -> int:
            threading.Thread(target=self._chatter, daemon=True).start()
            return len(data)

        def flush(self) -> None:
            pass

        def _chatter(self) -> None:
            while self.alive:
                self._out.put(b'{"type":"system","status":"working"}\n')
                time.sleep(0.02)

        def __iter__(self):
            return self

        def __next__(self) -> bytes:
            item = self._out.get()
            if item is None:
                raise StopIteration
            return item

        def close(self) -> None:
            self.stdin_closed = True
            self.stdout_closed = True

        def kill(self) -> None:
            self.alive = False
            self.killed = True
            self._out.put(None)

        def wait(self, timeout: float | None = None) -> int:
            self.reaped = True
            return -9

    chatty = _ChattyProcess()
    monkeypatch.setattr(writers, "start", lambda model: chatty)
    res1 = qc.qc_chapter(ch, tl, {}, request="test", spoken=spoken, frame_fn=frame_fn)
    assert not res1.ok and res1.error is not None and "timed out" in res1.error
    assert chatty.killed and chatty.reaped and chatty.stdin_closed

    # 2. Process whose stdin write blocks forever.
    unblock = threading.Event()

    class _BlockedStdinProcess(_ChattyProcess):
        def write(self, data: bytes) -> int:
            unblock.wait(timeout=5.0)
            return len(data)

    blocked = _BlockedStdinProcess()
    monkeypatch.setattr(writers, "start", lambda model: blocked)
    try:
        res2 = qc.qc_chapter(ch, tl, {}, request="test", spoken=spoken, frame_fn=frame_fn)
    finally:
        unblock.set()
    assert not res2.ok and res2.error is not None and "timed out" in res2.error
    assert blocked.killed and blocked.reaped and blocked.stdin_closed


def test_listen_chapter_timeout_envelope_and_mkdtemp_failure(monkeypatch, tmp_path):
    _, ch, tl, _ = _hash_chapter_and_timeline()
    video = tmp_path / "ch1.mp4"
    video.write_bytes(b"fake-mp4-bytes")

    # 1. Envelope decoder unit tests: banner + valid JSON, error envelope, empty response, missing JSON.
    valid_inner = _fixture("listen_ch1.json")
    with_banner = f"[info] starting agy...\n{json.dumps({'status': 'OK', 'response': valid_inner})}\n"
    assert qc.decode_agy_envelope(with_banner) == valid_inner
    with pytest.raises(RuntimeError, match="quota exceeded"):
        qc.decode_agy_envelope(json.dumps({"status": "ERROR", "error": "quota exceeded"}))
    with pytest.raises(RuntimeError, match="empty response"):
        qc.decode_agy_envelope(json.dumps({"status": "OK", "response": ""}))
    with pytest.raises(RuntimeError, match="missing JSON envelope"):
        qc.decode_agy_envelope("plain diagnostic without json")

    # 2. `mkdtemp` failure returns failed QcReport instead of raising.
    monkeypatch.setattr(tempfile, "mkdtemp", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    err_mkdtemp = qc.listen_chapter(ch, tl, video, request="test", agy_bin="/bin/true")
    assert not err_mkdtemp.ok and err_mkdtemp.error is not None and "disk full" in err_mkdtemp.error
    monkeypatch.undo()

    # 3. Listener timeout under QC_DEADLINE.
    monkeypatch.setattr(qc, "QC_DEADLINE", 0.2)
    cfg_path = tmp_path / "slow.cfg.json"
    cfg_path.write_text(
        json.dumps({
            "log_file": str(tmp_path / "slow.log.jsonl"),
            "state_file": str(tmp_path / "slow.state.json"),
            "agy": [valid_inner],
            "agy_sleep": 2.0,
        }),
        encoding="utf-8",
    )
    bin_dir = fake_qc.install_fake_bins(tmp_path / "bin-slow", cfg_path, with_claude=False, with_agy=True)
    timed_out = qc.listen_chapter(ch, tl, video, request="test", agy_bin=str(bin_dir / "agy"))
    assert not timed_out.ok and timed_out.error is not None and "timed out" in timed_out.error

    # 4. CLI error envelope fails immediately without wasting a repair turn.
    monkeypatch.setattr(qc, "QC_DEADLINE", 30.0)
    err_log = tmp_path / "err.log.jsonl"
    err_cfg = tmp_path / "err.cfg.json"
    err_cfg.write_text(
        json.dumps({
            "log_file": str(err_log),
            "state_file": str(tmp_path / "err.state.json"),
            "agy": [valid_inner],
            "agy_envelope_status": "ERROR",
            "agy_envelope_error": "auth expired",
        }),
        encoding="utf-8",
    )
    err_bin = fake_qc.install_fake_bins(tmp_path / "bin-err", err_cfg, with_claude=False, with_agy=True)
    failed_env = qc.listen_chapter(ch, tl, video, request="test", agy_bin=str(err_bin / "agy"))
    assert not failed_env.ok and failed_env.error is not None and "auth expired" in failed_env.error
    assert len(err_log.read_text(encoding="utf-8").splitlines()) == 1


# --- Subprocess wire-protocol test using language/fake_qc.py -------------------------------------

def test_fake_qc_stages_video_and_prompt_and_speaks_protocol(monkeypatch, tmp_path):
    _, ch, tl, spoken = _hash_chapter_and_timeline()
    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(FAKE_PNG))
    frame_fn = lambda _tl, _d, i: _svg(f"f-{i // 30}")

    log_file = tmp_path / "fake.log.jsonl"
    state_file = tmp_path / "fake.state.json"
    cfg_path = tmp_path / "fake.cfg.json"
    cfg_path.write_text(
        json.dumps({
            "log_file": str(log_file),
            "state_file": str(state_file),
            "claude": [_fixture("bad_not_json.txt"), _fixture("good_ch1.json")],
            "agy": [_fixture("listen_ch1.json")],
            "agy_banner": "[agy] session ready",
        }),
        encoding="utf-8",
    )
    bin_dir = fake_qc.install_fake_bins(tmp_path / "bin", cfg_path, with_claude=True, with_agy=True)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")

    video = tmp_path / "ch1.mp4"
    video.write_bytes(b"fake-mp4-bytes")

    primary = qc.qc_chapter(
        ch, tl, {}, request="How does a hash table handle collisions?", spoken=spoken, frame_fn=frame_fn
    )
    listener = qc.listen_chapter(
        ch, tl, video, request="How does a hash table handle collisions?"
    )
    assert primary.ok and len(primary.faults) == 5
    assert listener.ok and len(listener.faults) == 3

    entries = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    claude_entries = [e for e in entries if e["mode"] == "claude"]
    agy_entries = [e for e in entries if e["mode"] == "agy"]
    assert len(claude_entries) == 2
    assert claude_entries[0]["repair"] is False and claude_entries[0]["image_count"] >= 1
    assert claude_entries[0]["image_bytes"][0] == len(FAKE_PNG)
    assert claude_entries[1]["repair"] is True
    assert "--input-format" in claude_entries[0]["argv"] and "stream-json" in claude_entries[0]["argv"]

    # Verifies video & prompt staging, `--output-format json`, `cwd == add_dir`, and absolute video path.
    assert len(agy_entries) == 1
    assert agy_entries[0]["model"] == qc.LISTEN_MODEL
    assert agy_entries[0]["output_format"] == "json"
    assert Path(agy_entries[0]["cwd"]).resolve() == Path(agy_entries[0]["add_dir"]).resolve()
    assert "--disable-slash-commands" in agy_entries[0]["argv"]
    assert "--print-timeout" in agy_entries[0]["argv"]
    assert sorted(agy_entries[0]["staged_files"]) == ["ch1.mp4", "prompt.txt"]
    expected_abs_video = str((Path(agy_entries[0]["add_dir"]) / "ch1.mp4").resolve())
    assert f"Video: {expected_abs_video} " in agy_entries[0]["prompt"]


# --- Section 3 & 4: notes_for, should_keep, merge_reports (interleaved + partial), persistence ----

def test_notes_for_picks_at_most_three_sure_faults_most_harmful_first_never_likely():
    valid = frozenset(range(1, 17))
    faults, clean = qc.parse_answer(_fixture("good_ch1.json"), chapter=1, valid_sentences=valid)
    rep = qc.QcReport(chapter=1, round=1, checker="claude:sonnet", seconds=1.2, faults=faults, clean=clean)

    chosen = qc.selected_notes(rep)
    assert len(chosen) == qc.QC_NOTES == 3
    assert chosen == (faults[0].note, faults[1].note, faults[2].note)
    note = qc.notes_for(rep)
    assert note is not None and "\n" not in note
    assert note.startswith(qc.QC_REWRITE_PREFIX)
    assert faults[0].note in note and faults[1].note in note and faults[2].note in note
    assert faults[3].note not in note and faults[4].note not in note

    one_sure = qc.QcReport(
        chapter=1, round=1, checker="claude:sonnet", seconds=0.5, faults=(faults[0],), clean=clean,
    )
    one_note = qc.notes_for(one_sure)
    assert one_note == f"{qc.QC_REWRITE_PREFIX} {faults[0].note}"

    likely_only = qc.QcReport(
        chapter=1, round=1, checker="claude:sonnet", seconds=0.5, faults=(faults[4],), clean=clean,
    )
    assert qc.selected_notes(likely_only) == ()
    assert qc.notes_for(likely_only) is None


def test_should_keep_rejects_worse_failed_or_partial_followup_report():
    valid = frozenset(range(1, 17))
    f_before, c_before = qc.parse_answer(_fixture("good_ch1.json"), chapter=1, valid_sentences=valid)
    f_worse, c_worse = qc.parse_answer(_fixture("worse_ch1.json"), chapter=1, valid_sentences=valid)
    f_clean, c_clean = qc.parse_answer(_fixture("clean_ch1.json"), chapter=1, valid_sentences=valid)
    f_listen, c_listen = qc.parse_answer(_fixture("listen_ch1.json"), chapter=1, valid_sentences=valid, allow_misspoken=True)

    before = qc.QcReport(chapter=1, round=1, checker="claude:sonnet", seconds=1.0, faults=f_before, clean=c_before)
    worse = qc.QcReport(chapter=1, round=2, checker="claude:sonnet", seconds=1.0, faults=f_worse, clean=c_worse)
    same = qc.QcReport(chapter=1, round=2, checker="claude:sonnet", seconds=1.0, faults=f_before, clean=c_before)
    better = qc.QcReport(chapter=1, round=2, checker="claude:sonnet", seconds=1.0, faults=f_clean, clean=c_clean)
    failed = qc.QcReport(chapter=1, round=2, checker="claude:sonnet", seconds=1.0, faults=(), clean=(), error="timed out")

    assert before.sure_count == 4 and worse.sure_count == 5
    assert qc.should_keep(before, worse) is False
    assert qc.should_keep(before, same) is False
    assert qc.should_keep(before, better) is True
    assert qc.should_keep(before, failed) is False
    assert qc.should_keep(failed, better) is False

    # Partial follow-up (listener failed) reports available faults but never approves against a complete report.
    full_before = qc.merge_reports(
        before,
        qc.QcReport(chapter=1, round=1, checker="agy:gemini-4-neon-high", seconds=2.0, faults=f_listen, clean=c_listen),
    )
    partial_after = qc.merge_reports(
        better,
        qc.QcReport(chapter=1, round=2, checker="agy:gemini-4-neon-high", seconds=0.5, faults=(), clean=(), error="agy timed out"),
    )
    assert full_before.ok and full_before.complete
    assert partial_after.ok and not partial_after.complete
    assert partial_after.failed_components == (("agy:gemini-4-neon-high", "agy timed out"),)
    assert qc.should_keep(full_before, partial_after) is False
    report = qc.format_report(partial_after.faults, [partial_after])
    assert any("agy:gemini-4-neon-high did not run (agy timed out)" in ln for ln in report)


def test_merge_reports_dedups_promotes_sure_and_interleaves_by_rank():
    valid = frozenset(range(1, 17))
    p_faults, p_clean = qc.parse_answer(_fixture("good_ch1.json"), chapter=1, valid_sentences=valid)
    l_faults, l_clean = qc.parse_answer(_fixture("listen_ch1.json"), chapter=1, valid_sentences=valid, allow_misspoken=True)

    primary = qc.QcReport(chapter=1, round=1, checker="claude:sonnet", seconds=2.0, faults=p_faults, clean=p_clean)
    listener = qc.QcReport(chapter=1, round=1, checker="agy:gemini-4-neon-high", seconds=3.5, faults=l_faults, clean=l_clean)

    merged = qc.merge_reports(primary, listener, seconds=3.5)
    assert len(merged.faults) == 6
    keys = [(f.sentence, f.category) for f in merged.faults]
    assert len(keys) == len(set(keys))
    s6 = next(f for f in merged.faults if f.sentence == 6 and f.category == "empty_frame")
    assert s6.sure is True
    assert 3 not in merged.clean and 12 not in merged.clean and 1 in merged.clean
    # Interleaved order: P0(s7), P1(s3), L1(s6 sure), P2(s10), L2(s12 misspoken), P3(s11)
    assert [(f.sentence, f.category) for f in merged.faults] == [
        (7, "unshown"),
        (3, "wordless"),
        (6, "empty_frame"),
        (10, "unreadable"),
        (12, "misspoken"),
        (11, "mistimed"),
    ]

    # Disjoint lists: listener's #1 fault is interleaved at index 1 so 3 visual faults cannot displace it.
    p3 = qc.QcReport(chapter=1, round=1, checker="claude:sonnet", seconds=1.0, faults=p_faults[:3], clean=())
    l1 = qc.QcReport(chapter=1, round=1, checker="agy:gemini-4-neon-high", seconds=1.0, faults=(l_faults[2],), clean=())
    interleaved = qc.merge_reports(p3, l1)
    assert [(f.sentence, f.category) for f in interleaved.faults] == [
        (7, "unshown"),
        (12, "misspoken"),
        (3, "wordless"),
        (10, "unreadable"),
    ]
    top3 = qc.selected_notes(interleaved)
    assert l_faults[2].note in top3


def test_keep_writes_qc_jsonl_and_standing_writes_faults_txt_and_concurrent_lock(tmp_path):
    valid = frozenset(range(1, 17))
    f_r1, c_r1 = qc.parse_answer(_fixture("good_ch1.json"), chapter=1, valid_sentences=valid)
    f_worse, c_worse = qc.parse_answer(_fixture("worse_ch1.json"), chapter=1, valid_sentences=valid)

    rep1 = qc.QcReport(
        chapter=1, round=1, checker="claude:sonnet", seconds=2.4, faults=f_r1, clean=c_r1,
        notes_sent=qc.selected_notes(
            qc.QcReport(chapter=1, round=1, checker="claude:sonnet", seconds=2.4, faults=f_r1, clean=c_r1)
        ),
        kept=True,
    )
    rep2 = qc.QcReport(
        chapter=1, round=2, checker="claude:sonnet", seconds=2.1, faults=f_worse, clean=c_worse, kept=False,
    )
    qc.keep(tmp_path, rep1)
    qc.keep(tmp_path, rep2)

    lines = (tmp_path / "qc.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    rec1 = json.loads(lines[0])
    assert rec1["chapter"] == 1 and rec1["round"] == 1 and rec1["checker"] == "claude:sonnet"
    assert rec1["seconds"] == 2.4 and len(rec1["notes_sent"]) == 3 and rec1["kept"] is True
    assert qc.read_reports(tmp_path) == [rep1, rep2]

    standing = qc.standing(tmp_path, [rep1, rep2])
    assert standing == list(f_r1)
    fault_lines = (tmp_path / "faults.txt").read_text(encoding="utf-8").splitlines()
    assert len(fault_lines) == 5
    assert "ch1 s7 18.4s unshown sure:" in fault_lines[0]
    assert "ch1 s6 15.1s empty_frame likely:" in fault_lines[4]

    # Concurrent record_and_standing across 4 threads: no torn lines, all chapters kept.
    conc_dir = tmp_path / "concurrent"
    conc_dir.mkdir()
    barrier = threading.Barrier(4, timeout=5.0)
    errors: list[BaseException] = []

    def worker(ch_n: int) -> None:
        try:
            flt = qc.Fault(
                chapter=ch_n, sentence=1, time=1.0, category="unshown", sure=True,
                what=f"fault in ch{ch_n}", note=f"fix ch{ch_n}",
            )
            rep = qc.QcReport(chapter=ch_n, round=1, checker="claude:sonnet", seconds=0.5, faults=(flt,), clean=(), kept=True)
            barrier.wait()
            qc.record_and_standing(conc_dir, [rep])
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(k,)) for k in range(1, 5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10.0)
    assert not errors
    assert len(qc.read_reports(conc_dir)) == 4
    final_faults = (conc_dir / "faults.txt").read_text(encoding="utf-8").splitlines()
    assert len(final_faults) == 4
    assert [ln.split()[0] for ln in final_faults] == ["ch1", "ch2", "ch3", "ch4"]


def test_listen_without_agy_is_refused_before_any_work(monkeypatch, tmp_path):
    _, ch, tl, sp = _hash_chapter_and_timeline()
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    with pytest.raises(SystemExit, match="agy"):
        qc.require_agy()

    entered: list[str] = []
    monkeypatch.setattr(writers, "start", lambda model: entered.append("writers.start"))
    monkeypatch.setattr(qc, "qc_chapter", lambda *a, **k: entered.append("qc_chapter"))
    monkeypatch.setattr(qc, "listen_chapter", lambda *a, **k: entered.append("listen_chapter"))
    with pytest.raises(SystemExit, match="agy"):
        qc.qc_film(tmp_path, [(ch, tl, {}, sp)], request="test", listen=True)
    assert entered == []


# --- `film qc` subcommand (rendered check, partial-chapter retention, parallel) ------------------

def _hash_14_faults_json() -> str:
    return json.dumps({
        "faults": [
            {"sentence": 2, "time": 4.0, "category": "unshown", "sure": True, "what": "Missing table.", "note": "Show table."},
            {"sentence": 4, "time": 8.0, "category": "wordless", "sure": True, "what": "Empty slot.", "note": "Fill slot."},
            {"sentence": 7, "time": 14.0, "category": "unreadable", "sure": True, "what": "Overlap.", "note": "Separate cards."},
            {"sentence": 10, "time": 20.0, "category": "mistimed", "sure": True, "what": "Early pose.", "note": "Cue later."},
            {"sentence": 6, "time": 12.0, "category": "empty_frame", "sure": False, "what": "Small card.", "note": "Keep table."},
        ],
        "clean": [1, 3, 5, 8, 9, 11, 12, 13, 14],
    })


def _hash_14_clean_json() -> str:
    return json.dumps({"faults": [], "clean": list(range(1, 15))})


def _hash_14_listen_json() -> str:
    return json.dumps({
        "faults": [
            {"sentence": 2, "time": 4.1, "category": "unshown", "sure": True, "what": "Missing table.", "note": "Show table."},
            {"sentence": 6, "time": 12.0, "category": "empty_frame", "sure": True, "what": "Confirmed small.", "note": "Keep table."},
            {"sentence": 12, "time": 24.0, "category": "misspoken", "sure": True, "what": "Odd pause.", "note": "Reword s12."},
        ],
        "clean": [1, 3, 4, 5, 7, 8, 9, 10, 11, 13, 14],
    })


def test_film_qc_runs_parallel_retains_standing_faults_and_refuses_stale_render(monkeypatch, tmp_path, capsys):
    film_dir = tmp_path / "film"
    _render_hash_fixture(monkeypatch, film_dir, chapters=2)
    _ = capsys.readouterr()
    before_bytes = {name: (film_dir / name).read_bytes() for name in ("plan.txt", "ch1.txt", "ch2.txt")}

    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(FAKE_PNG))
    monkeypatch.setattr(stage, "frame", lambda _tl, _d, i: _svg(f"f-{i // 30}"))
    monkeypatch.setattr(qc, "find_agy", lambda: (_ for _ in ()).throw(AssertionError("agy called without --listen")))

    # Both chapters overlap in flight.
    barrier = threading.Barrier(2, timeout=5.0)

    def start_parallel(model: str) -> fake_qc.FakeClaudeProcess:
        barrier.wait()
        return fake_qc.FakeClaudeProcess([_hash_14_faults_json()])

    monkeypatch.setattr(writers, "start", start_parallel)

    make.qc(film_dir)
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("qc: 10 faults (8 sure, 2 likely)")
    assert "ch1 " in out[0] and "ch2 " in out[0]
    assert len(out) == 11
    assert len((film_dir / "qc.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    assert len((film_dir / "faults.txt").read_text(encoding="utf-8").splitlines()) == 10
    assert {name: (film_dir / name).read_bytes() for name in before_bytes} == before_bytes

    # `--chapter 2` stages ONLY chapter 2 and retains chapter 1's 5 faults in faults.txt.
    staged_chapters: list[int] = []
    orig_stage = stage.stage

    def spy_stage(ch, *a, **kw):
        staged_chapters.append(ch.n)
        return orig_stage(ch, *a, **kw)

    monkeypatch.setattr(stage, "stage", spy_stage)
    monkeypatch.setattr(
        writers, "start", lambda model: fake_qc.FakeClaudeProcess([_hash_14_clean_json()])
    )
    make.qc(film_dir, chapter_n=2)
    assert staged_chapters == [2]
    out2 = capsys.readouterr().out.splitlines()
    assert out2[0].startswith("qc: 5 faults (4 sure, 1 likely) [ch2 ")
    assert len((film_dir / "qc.jsonl").read_text(encoding="utf-8").splitlines()) == 3
    faults_after_ch2 = (film_dir / "faults.txt").read_text(encoding="utf-8").splitlines()
    assert len(faults_after_ch2) == 5 and all(ln.startswith("ch1 ") for ln in faults_after_ch2)

    # A failed repeat QC pass of chapter 1 preserves chapter 1's 5 standing faults.
    monkeypatch.setattr(
        writers, "start", lambda model: (_ for _ in ()).throw(FileNotFoundError("claude missing"))
    )
    make.qc(film_dir, chapter_n=1)
    _ = capsys.readouterr()
    faults_after_fail = (film_dir / "faults.txt").read_text(encoding="utf-8").splitlines()
    assert len(faults_after_fail) == 5 and all(ln.startswith("ch1 ") for ln in faults_after_fail)

    # Editing ch1.txt without re-rendering refuses BEFORE staging or calling QC or listener.
    staged_chapters.clear()
    monkeypatch.setattr(qc, "qc_chapter", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not run qc")))
    monkeypatch.setattr(qc, "listen_chapter", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not listen")))
    ch1_path = film_dir / "ch1.txt"
    ch1_orig = ch1_path.read_text(encoding="utf-8")
    ch1_path.write_text(ch1_orig.replace("carries the value 7.", "carries the value 8."), encoding="utf-8")
    with pytest.raises(SystemExit, match="film: chapter 1 has changed since rendering; run film render first"):
        make.qc(film_dir)
    assert staged_chapters == []

    # Unrendered ch2 (missing ch2.mp4) is also refused before staging or calling QC or listener.
    (film_dir / "ch2.mp4").unlink()
    with pytest.raises(SystemExit, match="film: chapter 2 has changed since rendering; run film render first"):
        make.qc(film_dir, chapter_n=2)
    assert staged_chapters == []


def test_film_qc_with_listen_merges_claude_and_agy_faults(monkeypatch, tmp_path, capsys):
    film_dir = tmp_path / "film"
    _render_hash_fixture(monkeypatch, film_dir, chapters=1)
    _ = capsys.readouterr()
    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(FAKE_PNG))
    monkeypatch.setattr(stage, "frame", lambda _tl, _d, i: _svg(f"f-{i // 30}"))

    cfg_path = tmp_path / "listen.cfg.json"
    cfg_path.write_text(
        json.dumps({
            "log_file": str(tmp_path / "listen.log.jsonl"),
            "state_file": str(tmp_path / "listen.state.json"),
            "claude": [_hash_14_faults_json()],
            "agy": [_hash_14_listen_json()],
        }),
        encoding="utf-8",
    )
    bin_dir = fake_qc.install_fake_bins(tmp_path / "bin", cfg_path, with_claude=True, with_agy=True)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")

    make.qc(film_dir, listen=True)
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("qc: 6 faults (6 sure, 0 likely)")
    assert len(out) == 7
    faults_txt = (film_dir / "faults.txt").read_text(encoding="utf-8")
    assert "ch1 s6 12.0s empty_frame sure:" in faults_txt
    assert "ch1 s12 24.0s misspoken sure:" in faults_txt
    rec = json.loads((film_dir / "qc.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert rec["checker"] == f"claude:{qc.QC_MODEL}+agy:{qc.LISTEN_MODEL}"
    assert len(rec["faults"]) == 6


def test_film_qc_cli_missing_folder_and_missing_agy(monkeypatch, tmp_path, capfd):
    monkeypatch.setattr(make.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)

    with pytest.raises(SystemExit) as exc1:
        make.main(["qc", str(tmp_path / "missing")])
    err1 = capfd.readouterr().err
    assert exc1.value.code == 1 and "Traceback" not in err1 and len(err1.strip().splitlines()) == 1

    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    with pytest.raises(SystemExit) as exc2:
        make.main(["qc", str(tmp_path / "missing"), "--listen"])
    err2 = capfd.readouterr().err
    assert exc2.value.code == 1 and "agy" in err2 and "Traceback" not in err2


# --- QC inside `make` and `redo`: default single pass, `--no-qc`, and `--qc-rounds` --------------

def test_make_default_function_and_no_qc_call_nothing_and_are_byte_equal(monkeypatch, tmp_path, capsys):
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["table"]})
    monkeypatch.setattr(qc, "qc_chapter", lambda *a, **k: pytest.fail("qc_chapter called with qc off"))
    monkeypatch.setattr(qc, "listen_chapter", lambda *a, **k: pytest.fail("listen_chapter called with qc off"))

    dir_default = tmp_path / "default"
    dir_off = tmp_path / "off"
    asyncio.run(make.make("hash collisions", 1, dir_default))
    out_default = capsys.readouterr().out
    asyncio.run(make.make("hash collisions", 1, dir_off, qc=False, qc_rounds=0))
    out_off = capsys.readouterr().out

    assert not (dir_off / "qc.jsonl").exists()
    assert not (dir_off / "faults.txt").exists()
    assert out_off.replace(str(dir_off), "DIR") == out_default.replace(str(dir_default), "DIR")
    ignore = frozenset({"times.jsonl", "attempts.jsonl"})
    assert _folder_snapshot(dir_off, ignore_names=ignore) == _folder_snapshot(dir_default, ignore_names=ignore)


def test_cli_default_runs_qc_once_no_rewrite_and_no_qc_and_qc_rounds_1(monkeypatch, tmp_path, capfd):
    monkeypatch.setattr(make.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)

    # 1. Default CLI (`film make ...`): runs QC once, writes qc.jsonl and faults.txt, prints standing faults
    # and closing wall-clock line with NO "before -> after" part, and runs NO rewrite round.
    h_def = _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial", "must_not_run"]})
    qc_calls: list[int] = []

    def start_one_qc(model: str) -> fake_qc.FakeClaudeProcess:
        qc_calls.append(1)
        return fake_qc.FakeClaudeProcess([_fixture("good_ch1.json")])

    monkeypatch.setattr(writers, "start", start_one_qc)
    dir_def = tmp_path / "cli-default"
    with pytest.raises(SystemExit) as e_def:
        make.main(["make", "--request", "hash collisions", "--minutes", "1", "--out", str(dir_def)])
    assert e_def.value.code == 0
    out_def = capfd.readouterr().out.splitlines()
    assert len(h_def.writer_calls) == 1
    assert len(qc_calls) == 1
    assert "initial" in (dir_def / "ch1.txt").read_text(encoding="utf-8")
    saved_def = qc.read_reports(dir_def)
    assert len(saved_def) == 1
    assert saved_def[0].round == 1 and saved_def[0].notes_sent == () and saved_def[0].kept is True
    assert len((dir_def / "faults.txt").read_text(encoding="utf-8").splitlines()) == 5
    step_names = {json.loads(ln)["step"] for ln in (dir_def / "times.jsonl").read_text(encoding="utf-8").splitlines()}
    assert "ch1 qc 1" in step_names and "ch1 redo 1" not in step_names and "ch1 qc 2" not in step_names
    assert out_def[-1] == f"film {dir_def / 'film.mp4'}"
    assert out_def[-2].startswith("qc: added ") and " s to wall-clock time (" in out_def[-2]
    assert "->" not in out_def[-2]
    assert any(ln.startswith("qc: 5 faults (4 sure, 1 likely)") for ln in out_def)

    # 2. `--no-qc`: starts nothing, writes neither qc.jsonl nor faults.txt, byte-equal to function default.
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial"]})
    monkeypatch.setattr(qc, "qc_chapter", lambda *a, **k: pytest.fail("qc_chapter called with --no-qc"))
    monkeypatch.setattr(qc, "listen_chapter", lambda *a, **k: pytest.fail("listen_chapter called with --no-qc"))
    dir_fn = tmp_path / "fn-off"
    asyncio.run(make.make("hash collisions", 1, dir_fn))
    out_fn = capfd.readouterr().out
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial"]})
    dir_noqc = tmp_path / "cli-no-qc"
    with pytest.raises(SystemExit) as e_noqc:
        make.main(["make", "--request", "hash collisions", "--minutes", "1", "--out", str(dir_noqc), "--no-qc"])
    assert e_noqc.value.code == 0
    out_noqc = capfd.readouterr().out
    assert not (dir_noqc / "qc.jsonl").exists()
    assert not (dir_noqc / "faults.txt").exists()
    assert out_noqc.replace(str(dir_noqc), "DIR") == out_fn.replace(str(dir_fn), "DIR")
    ignore = frozenset({"times.jsonl", "attempts.jsonl"})
    assert _folder_snapshot(dir_noqc, ignore_names=ignore) == _folder_snapshot(dir_fn, ignore_names=ignore)

    # 3. `--qc-rounds 1`: behaves as `--looks 1` did (rewrites once, follow-up QC, prints before -> after).
    monkeypatch.undo()
    monkeypatch.setattr(make.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)
    h_r1 = _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial", "improved"]})
    answers = [_fixture("good_ch1.json"), _fixture("clean_ch1.json")]
    monkeypatch.setattr(writers, "start", lambda model: fake_qc.FakeClaudeProcess([answers.pop(0)]))
    dir_r1 = tmp_path / "cli-rounds-1"
    with pytest.raises(SystemExit) as e_r1:
        make.main(["make", "--request", "hash collisions", "--minutes", "1", "--out", str(dir_r1), "--qc-rounds", "1"])
    assert e_r1.value.code == 0
    out_r1 = capfd.readouterr().out.splitlines()
    assert len(h_r1.writer_calls) == 1
    assert [(c[1], c[2]) for c in h_r1.sentence_calls] == [(3, 3), (7, 7), (10, 11)]
    ch1_r1 = (dir_r1 / "ch1.txt").read_text(encoding="utf-8")
    assert "improved" in ch1_r1 and "initial" in ch1_r1
    assert (dir_r1 / "faults.txt").read_text(encoding="utf-8") == ""
    assert out_r1[-1] == f"film {dir_r1 / 'film.mp4'}"
    assert out_r1[-2].startswith("qc: added ") and " s to wall-clock time (" in out_r1[-2]
    assert "ch1 4 -> 0 sure" in out_r1[-2]

    # 4. `--looks` is removed (no alias) and `--no-qc --qc-rounds 1` is refused.
    with pytest.raises(SystemExit) as e_old:
        make.main(["make", "--request", "x", "--minutes", "1", "--out", str(tmp_path / "old"), "--looks", "1"])
    assert e_old.value.code == 2
    _ = capfd.readouterr()

    with pytest.raises(SystemExit) as e_clash:
        make.main(["make", "--request", "x", "--minutes", "1", "--out", str(tmp_path / "clash"), "--no-qc", "--qc-rounds", "1"])
    assert e_clash.value.code == 1
    assert "--no-qc" in capfd.readouterr().err


def test_make_qc_rounds_1_sends_scoped_sure_notes_and_keeps_improved_round(monkeypatch, tmp_path, capsys):
    h = _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial", "improved"]})
    answers = [_fixture("good_ch1.json"), _fixture("clean_ch1.json")]
    monkeypatch.setattr(writers, "start", lambda model: fake_qc.FakeClaudeProcess([answers.pop(0)]))

    events: list[str] = []
    orig_say = make.say
    orig_qc = qc.qc_chapter

    def spy_say(line: str) -> None:
        if line.startswith("first "):
            events.append("first")
        elif line.startswith("film "):
            events.append("film")
        orig_say(line)

    def spy_qc(*a, **k):
        events.append(f"qc-{k.get('round_n', 1)}")
        return orig_qc(*a, **k)

    monkeypatch.setattr(make, "say", spy_say)
    monkeypatch.setattr(qc, "qc_chapter", spy_qc)

    film_dir = tmp_path / "film"
    asyncio.run(make.make("hash collisions", 1, film_dir, qc_rounds=1))
    captured = capsys.readouterr()
    out_lines = captured.out.splitlines()
    err_lines = captured.err.strip().splitlines()

    # `first` came before any QC pass; film joined ONCE at the end.
    assert events == ["first", "qc-1", "qc-2", "film"]
    assert h.join_targets.count("film.mp4") == 1

    # Whole-chapter writer ran ONCE (full effort); QC round sent 3 scoped notes (s3, s7, s10-11), never likely s6.
    assert len(h.writer_calls) == 1
    assert make.QC_REWRITE_DEADLINE == 150.0 and make.QC_REWRITE_REPAIRS == 3
    assert h.writer_meta[0][2:] == (True, None, 1)
    assert [(c[1], c[2]) for c in h.sentence_calls] == [(3, 3), (7, 7), (10, 11)]
    for _, _, _, _, hedge_v, dl_v, rep_v in h.sentence_meta:
        assert hedge_v is False
        assert dl_v is not None and 0.0 < dl_v <= make.QC_REWRITE_DEADLINE
        assert rep_v == make.QC_REWRITE_REPAIRS
    valid = frozenset(range(1, 17))
    f_good, _ = qc.parse_answer(_fixture("good_ch1.json"), chapter=1, valid_sentences=valid)
    notes_by_span = {(c[1], c[2]): c[3] for c in h.sentence_calls}
    assert f_good[1].note in notes_by_span[(3, 3)]
    assert f_good[0].note in notes_by_span[(7, 7)]
    assert f_good[2].note in notes_by_span[(10, 11)] and f_good[3].note in notes_by_span[(10, 11)]
    assert all(f_good[4].note not in txt for txt in notes_by_span.values())

    # Only faulted sentences changed; untouched sentences stayed byte-equal; polish.jsonl recorded the round.
    ch1_text = (film_dir / "ch1.txt").read_text(encoding="utf-8")
    assert "improved" in ch1_text and "initial" in ch1_text
    polish_rows = [json.loads(ln) for ln in (film_dir / "polish.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(polish_rows) == 1
    assert polish_rows[0]["kind"] == "qc_round" and polish_rows[0]["round"] == 1
    assert polish_rows[0]["sentences_changed"] == [3, 7, 10, 11]
    assert polish_rows[0]["sure_before_n"] == 4 and polish_rows[0]["sure_after_n"] == 0
    assert len(polish_rows[0]["sure_before"]) == 4 and polish_rows[0]["sure_after"] == []
    assert polish_rows[0]["dropped"] == 0
    assert polish_rows[0]["kept"] is True and len(polish_rows[0]["notes"]) == 3

    reports_saved = qc.read_reports(film_dir)
    assert len(reports_saved) == 2
    assert reports_saved[0].round == 1 and len(reports_saved[0].notes_sent) == 3 and reports_saved[0].kept is True
    assert reports_saved[1].round == 2 and reports_saved[1].notes_sent == () and reports_saved[1].kept is True
    assert (film_dir / "faults.txt").read_text(encoding="utf-8") == ""

    # times.jsonl and closing "waited longest" include qc/redo steps; printed lines have `qc:` before `film <path>` (last).
    step_names = {json.loads(ln)["step"] for ln in (film_dir / "times.jsonl").read_text(encoding="utf-8").splitlines()}
    assert {"ch1 qc 1", "ch1 redo 1", "ch1 qc 2", "film"} <= step_names
    assert err_lines[-1].startswith("the film waited longest on ")
    assert "ch1 qc 2" in err_lines[-1] and "ch1 redo 1" in err_lines[-1] and "ch1 qc 1" in err_lines[-1]
    assert out_lines[-1] == f"film {film_dir / 'film.mp4'}"
    assert out_lines[-2].startswith("qc: added ") and " s to wall-clock time" in out_lines[-2]
    assert "ch1 4 -> 0 sure" in out_lines[-2]
    assert out_lines[-3].startswith("qc: no faults [")


def test_make_qc_rounds_1_worse_round_restores_byte_for_byte(monkeypatch, tmp_path, capsys):
    # Reference baseline with QC off (exact same initial writer output).
    base_dir = tmp_path / "base"
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial"]})
    asyncio.run(make.make("hash collisions", 1, base_dir, qc=False, qc_rounds=0))
    _ = capsys.readouterr()

    # Now run qc_rounds=1 where round 2 worsens sure count (4 -> 5) and must restore byte for byte.
    h = _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial", "worse_draft"]})
    answers = [_fixture("good_ch1.json"), _fixture("worse_ch1.json")]
    monkeypatch.setattr(writers, "start", lambda model: fake_qc.FakeClaudeProcess([answers.pop(0)]))

    film_dir = tmp_path / "film"
    asyncio.run(make.make("hash collisions", 1, film_dir, qc_rounds=1))
    out = capsys.readouterr().out.splitlines()

    assert len(h.writer_calls) == 1 and len(h.sentence_calls) == 3
    assert any("restored previous version" in ln and "5 sure faults (was 4)" in ln for ln in out)
    assert out[-1] == f"film {film_dir / 'film.mp4'}"
    assert out[-2].startswith("qc: added ") and "ch1 4 -> 4 sure" in out[-2]
    # Compare every file in the folder except logs/faults against baseline.
    ignore = frozenset({"qc.jsonl", "attempts.jsonl", "times.jsonl", "faults.txt", "polish.jsonl"})
    assert _folder_snapshot(film_dir, ignore_names=ignore) == _folder_snapshot(base_dir, ignore_names=ignore)

    # Standing faults remain round 1's 5 faults (4 sure, 1 likely); round 2 recorded with kept=False.
    reports_saved = qc.read_reports(film_dir)
    assert [rep.kept for rep in reports_saved] == [True, False]
    fault_lines = (film_dir / "faults.txt").read_text(encoding="utf-8").splitlines()
    assert len(fault_lines) == 5
    polish_rows = [json.loads(ln) for ln in (film_dir / "polish.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(polish_rows) == 1 and polish_rows[0]["kept"] is False
    assert polish_rows[0]["sure_before_n"] == 4 and polish_rows[0]["sure_after_n"] == 5
    assert len(polish_rows[0]["sure_before"]) == 4 and len(polish_rows[0]["sure_after"]) == 5


def test_make_qc_rounds_1_failed_second_qc_restores_and_first_failure_does_not_fail_make(monkeypatch, tmp_path, capsys):
    # 1. Failed second QC restores byte for byte.
    base_dir = tmp_path / "base"
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial"]})
    asyncio.run(make.make("hash collisions", 1, base_dir, qc=False, qc_rounds=0))
    _ = capsys.readouterr()

    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial", "second_draft"]})
    call_n = [0]

    def start_fail_second(model: str):
        call_n[0] += 1
        if call_n[0] == 1:
            return fake_qc.FakeClaudeProcess([_fixture("good_ch1.json")])
        raise FileNotFoundError("claude died")

    monkeypatch.setattr(writers, "start", start_fail_second)
    film_dir = tmp_path / "film-fail2"
    asyncio.run(make.make("hash collisions", 1, film_dir, qc_rounds=1))
    out = capsys.readouterr().out.splitlines()
    assert any("qc failed" in ln and "restored previous version" in ln for ln in out)
    ignore = frozenset({"qc.jsonl", "attempts.jsonl", "times.jsonl", "faults.txt", "polish.jsonl"})
    assert _folder_snapshot(film_dir, ignore_names=ignore) == _folder_snapshot(base_dir, ignore_names=ignore)
    assert [rep.kept for rep in qc.read_reports(film_dir)] == [True, False]

    # 2. Failed first QC does not fail `make`, prints one line why, and leaves film intact.
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial"]})
    monkeypatch.setattr(writers, "start", lambda model: (_ for _ in ()).throw(FileNotFoundError("claude unreachable")))
    film_dir2 = tmp_path / "film-fail1"
    asyncio.run(make.make("hash collisions", 1, film_dir2, qc=True))
    out2 = capsys.readouterr().out.splitlines()
    assert (film_dir2 / "film.mp4").is_file()
    assert any("qc: chapter 1 did not run" in ln and "claude unreachable" in ln for ln in out2)


def test_make_qc_rounds_2_runs_at_most_two_rounds_and_stops_when_clean(monkeypatch, tmp_path, capsys):
    # Case A: clean after round 1 -> stops early (1 round of scoped notes, 2 reports, no 3rd report).
    h_a = _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["v0", "v1", "v2"]})
    ans_a = [_fixture("good_ch1.json"), _fixture("clean_ch1.json")]
    monkeypatch.setattr(writers, "start", lambda model: fake_qc.FakeClaudeProcess([ans_a.pop(0)]))
    dir_a = tmp_path / "stop_clean"
    asyncio.run(make.make("hash collisions", 1, dir_a, qc_rounds=2))
    _ = capsys.readouterr()
    assert len(h_a.writer_calls) == 1 and len(h_a.sentence_calls) == 3
    assert [rep.round for rep in qc.read_reports(dir_a)] == [1, 2]

    # Case B: faults strictly decrease across both rounds (4 -> 2 -> 1) -> keeps both rounds and writes 2 polish rows.
    one_sure = json.dumps({
        "faults": [{
            "sentence": 10,
            "time": 26.5,
            "category": "unreadable",
            "sure": True,
            "what": "Label still tight.",
            "note": "Keep tag:guy clear of table.slot2's label in sentence 10.",
        }],
        "clean": [1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16],
    })
    h_b = _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["v0", "v1", "v2"]})
    ans_b = [_fixture("good_ch1.json"), _fixture("two_sure_ch1.json"), one_sure]
    monkeypatch.setattr(writers, "start", lambda model: fake_qc.FakeClaudeProcess([ans_b.pop(0)]))
    dir_b = tmp_path / "two_rounds"
    asyncio.run(make.make("hash collisions", 1, dir_b, qc_rounds=2))
    _ = capsys.readouterr()
    assert len(h_b.writer_calls) == 1 and len(h_b.sentence_calls) == 5
    assert [rep.round for rep in qc.read_reports(dir_b)] == [1, 2, 3]
    assert "v2" in (dir_b / "ch1.txt").read_text(encoding="utf-8")

    # Case C: flat round 2 (4 -> 2 -> 2) is NOT kept and restores round 1's version.
    h_c = _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["v0", "v1", "v2"]})
    ans_c = [_fixture("good_ch1.json"), _fixture("two_sure_ch1.json"), _fixture("two_sure_ch1.json")]
    monkeypatch.setattr(writers, "start", lambda model: fake_qc.FakeClaudeProcess([ans_c.pop(0)]))
    dir_c = tmp_path / "flat_second"
    asyncio.run(make.make("hash collisions", 1, dir_c, qc_rounds=2))
    _ = capsys.readouterr()
    assert len(h_c.writer_calls) == 1
    assert [rep.kept for rep in qc.read_reports(dir_c)] == [True, True, False]
    ch1_c = (dir_c / "ch1.txt").read_text(encoding="utf-8")
    assert "v1" in ch1_c and "v2" not in ch1_c


def test_make_chapters_qc_run_concurrently_and_join_film_once(monkeypatch, tmp_path, capsys):
    h = _OfflineMakeHarness(monkeypatch, chapters=2, chapter_words={1: ["ch1v0"], 2: ["ch2v0"]})
    barrier = threading.Barrier(2, timeout=5.0)
    started_chapters: list[int] = []

    def concurrent_qc(ch, tl, drawings, **kw) -> qc.QcReport:
        started_chapters.append(ch.n)
        barrier.wait()
        return qc.QcReport(chapter=ch.n, round=kw.get("round_n", 1), checker="claude:sonnet", seconds=0.1, faults=(), clean=tuple(range(1, 17)))

    monkeypatch.setattr(qc, "qc_chapter", concurrent_qc)
    film_dir = tmp_path / "concurrent"
    asyncio.run(make.make("hash collisions", 2, film_dir, qc=True))
    _ = capsys.readouterr()
    assert sorted(started_chapters) == [1, 2]
    assert h.join_targets.count("film.mp4") == 1


def test_redo_qc_loop_keeps_improved_and_restores_worse_to_post_note_state(monkeypatch, tmp_path, capsys):
    # Initial film made with QC off.
    film_dir = tmp_path / "film"
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["orig"]})
    asyncio.run(make.make("hash collisions", 1, film_dir, qc=False))
    _ = capsys.readouterr()

    # Copy for exact baseline comparison of redo --no-qc ("as the person's note left it").
    baseline_dir = tmp_path / "baseline"
    shutil.copytree(film_dir, baseline_dir)
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["person_note_v1"]})
    asyncio.run(make.redo(baseline_dir, 1, "apply person note", qc=False))
    _ = capsys.readouterr()
    assert not (baseline_dir / "qc.jsonl").exists()
    assert not (baseline_dir / "faults.txt").exists()

    # 1. Redo with qc=True, qc_rounds=0 (default CLI behaviour): runs QC once, no rewrite, no before->after.
    report_dir = tmp_path / "report_only"
    shutil.copytree(film_dir, report_dir)
    h_rep = _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["person_note_v1", "unused"]})
    monkeypatch.setattr(writers, "start", lambda model: fake_qc.FakeClaudeProcess([_fixture("good_ch1.json")]))
    asyncio.run(make.redo(report_dir, 1, "apply person note", qc=True, qc_rounds=0))
    out_rep = capsys.readouterr().out.splitlines()
    assert len(h_rep.writer_calls) == 1
    assert "person_note_v1" in (report_dir / "ch1.txt").read_text(encoding="utf-8")
    assert out_rep[-1] == f"film {report_dir / 'film.mp4'}"
    assert out_rep[-2].startswith("qc: added ") and "->" not in out_rep[-2]
    assert len((report_dir / "faults.txt").read_text(encoding="utf-8").splitlines()) == 5

    # 2. Redo with qc_rounds=1 where round 2 worsens -> restores byte for byte to `baseline_dir` (the person's note).
    worse_dir = tmp_path / "worse"
    shutil.copytree(film_dir, worse_dir)
    h_w = _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["person_note_v1", "bad_qc_rewrite"]})
    ans_w = [_fixture("good_ch1.json"), _fixture("worse_ch1.json")]
    monkeypatch.setattr(writers, "start", lambda model: fake_qc.FakeClaudeProcess([ans_w.pop(0)]))
    asyncio.run(make.redo(worse_dir, 1, "apply person note", qc_rounds=1))
    out_w = capsys.readouterr().out.splitlines()
    assert "apply person note" in h_w.writer_calls[0][1]
    assert len(h_w.writer_calls) == 1 and len(h_w.sentence_calls) == 3
    assert any("restored previous version" in ln for ln in out_w)
    assert out_w[-1] == f"film {worse_dir / 'film.mp4'}"
    assert out_w[-2].startswith("qc: added ") and "ch1 4 -> 4 sure" in out_w[-2]
    assert "person_note_v1" in (worse_dir / "ch1.txt").read_text(encoding="utf-8")
    ignore = frozenset({"qc.jsonl", "attempts.jsonl", "times.jsonl", "faults.txt", "polish.jsonl"})
    assert _folder_snapshot(worse_dir, ignore_names=ignore) == _folder_snapshot(baseline_dir, ignore_names=ignore)
    assert h_w.join_targets.count("film.mp4") == 1

    # 3. Redo with qc_rounds=1 where round 2 improves -> keeps improved chapter (only faulted sentences changed).
    good_dir = tmp_path / "good"
    shutil.copytree(film_dir, good_dir)
    h_g = _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["person_note_v1", "improved_after_qc"]})
    ans_g = [_fixture("good_ch1.json"), _fixture("clean_ch1.json")]
    monkeypatch.setattr(writers, "start", lambda model: fake_qc.FakeClaudeProcess([ans_g.pop(0)]))
    asyncio.run(make.redo(good_dir, 1, "apply person note", qc_rounds=1))
    out_g = capsys.readouterr().out.splitlines()
    ch1_g = (good_dir / "ch1.txt").read_text(encoding="utf-8")
    assert "improved_after_qc" in ch1_g and "person_note_v1" in ch1_g
    assert out_g[-1] == f"film {good_dir / 'film.mp4'}"
    assert out_g[-2].startswith("qc: added ") and "ch1 4 -> 0 sure" in out_g[-2]
    assert out_g[-3].startswith("qc: no faults [")
    assert (good_dir / "faults.txt").read_text(encoding="utf-8") == ""


def test_cli_defaults_qc_on_with_zero_rounds_for_make_and_redo(monkeypatch, tmp_path):
    monkeypatch.setattr(make.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)

    seen_make: list[tuple[bool, int, bool]] = []
    seen_redo: list[tuple[bool, int, bool]] = []

    async def fake_make(req, mins, out, src=None, aud=None, ways=None, voice=None, qc=False, qc_rounds=0, listen=False):
        seen_make.append((qc, qc_rounds, listen))

    async def fake_redo(root, ch, note, qc=False, qc_rounds=0, listen=False):
        seen_redo.append((qc, qc_rounds, listen))

    monkeypatch.setattr(make, "make", fake_make)
    monkeypatch.setattr(make, "redo", fake_redo)

    with pytest.raises(SystemExit) as e1:
        make.main(["make", "--request", "x", "--minutes", "1", "--out", str(tmp_path / "m1")])
    assert e1.value.code == 0
    with pytest.raises(SystemExit) as e2:
        make.main(["make", "--request", "x", "--minutes", "1", "--out", str(tmp_path / "m2"), "--no-qc", "--listen"])
    assert e2.value.code == 0
    with pytest.raises(SystemExit) as e3:
        make.main(["make", "--request", "x", "--minutes", "1", "--out", str(tmp_path / "m3"), "--qc-rounds", "1"])
    assert e3.value.code == 0
    with pytest.raises(SystemExit) as e4:
        make.main(["redo", "--film", str(tmp_path / "r1"), "--chapter", "1"])
    assert e4.value.code == 0
    with pytest.raises(SystemExit) as e5:
        make.main(["redo", "--film", str(tmp_path / "r2"), "--chapter", "1", "--qc-rounds", "2", "--listen"])
    assert e5.value.code == 0
    with pytest.raises(SystemExit) as e6:
        make.main(["redo", "--film", str(tmp_path / "r3"), "--chapter", "1", "--no-qc"])
    assert e6.value.code == 0

    assert seen_make == [(True, 0, False), (False, 0, True), (True, 1, False)]
    assert seen_redo == [(True, 0, False), (True, 2, True), (False, 0, False)]


# --- Bounded QC rewrite round & printed order ----------------------------------------------------


def test_make_qc_rewrite_is_bounded_to_one_writer_and_skips_second_qc_on_refusal(monkeypatch, tmp_path, capsys):
    # Reference baseline with QC off
    base_dir = tmp_path / "base"
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial"]})
    asyncio.run(make.make("hash collisions", 1, base_dir, qc=False))
    _ = capsys.readouterr()

    # Now make with qc_rounds=1 where every scoped note is refused after its repair turns.
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial"]})
    rewrite_attempts: list[tuple[int, int, bool, float | None, int]] = []

    def failing_scoped(
        plan,
        n,
        previous,
        k_start,
        k_end,
        note,
        *a,
        hedge=True,
        overall_deadline=None,
        max_repairs=1,
        **kw,
    ):
        rewrite_attempts.append((k_start, k_end, hedge, overall_deadline, max_repairs))
        raise story.Refusal(1, "beat 1: too crowded at 48 px", "unreadable_text")

    monkeypatch.setattr(writers, "sentences", failing_scoped)

    qc_calls = 0

    def one_qc(model: str):
        nonlocal qc_calls
        qc_calls += 1
        return fake_qc.FakeClaudeProcess([_fixture("good_ch1.json")])

    monkeypatch.setattr(writers, "start", one_qc)

    film_dir = tmp_path / "film"
    asyncio.run(make.make("hash collisions", 1, film_dir, qc_rounds=1))
    out = capsys.readouterr().out.splitlines()

    # Each of the 3 scoped notes ran ONE writer (no hedge, bounded deadline, 3 repairs); NO second QC ran.
    assert [(a[0], a[1], a[2], a[4]) for a in rewrite_attempts] == [
        (3, 3, False, make.QC_REWRITE_REPAIRS),
        (7, 7, False, make.QC_REWRITE_REPAIRS),
        (10, 11, False, make.QC_REWRITE_REPAIRS),
    ]
    assert all(a[3] is not None and 0.0 < a[3] <= make.QC_REWRITE_DEADLINE for a in rewrite_attempts)
    assert qc_calls == 1
    assert any("rewrite not kept" in ln and "stayed as it was" in ln for ln in out)
    assert out[-1] == f"film {film_dir / 'film.mp4'}"
    assert out[-2].startswith("qc: added ") and "ch1 4 -> 4 sure" in out[-2]

    # Chapter stayed byte-for-byte identical to baseline; first QC pass stands in faults.txt.
    ignore = frozenset({"qc.jsonl", "attempts.jsonl", "times.jsonl", "faults.txt", "polish.jsonl"})
    assert _folder_snapshot(film_dir, ignore_names=ignore) == _folder_snapshot(base_dir, ignore_names=ignore)
    saved = qc.read_reports(film_dir)
    assert len(saved) == 2
    assert saved[0].round == 1 and saved[0].kept is True and saved[0].sure_count == 4
    assert saved[1].round == 2 and saved[1].checker == "rewrite" and saved[1].kept is False
    assert saved[1].error is not None and "too crowded" in saved[1].error
    fault_lines = (film_dir / "faults.txt").read_text(encoding="utf-8").splitlines()
    assert len(fault_lines) == 5
    polish_rows = [json.loads(ln) for ln in (film_dir / "polish.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(polish_rows) == 1 and polish_rows[0]["kept"] is False and polish_rows[0]["skipped"] == 3


def test_make_qc_rewrite_deadline_and_person_redo_keeps_three_writers(monkeypatch, tmp_path, capsys):
    # 1. Direct `writers.write(..., hedge=False, overall_deadline=...)`: one process only, killed on deadline.
    started: list[Fake] = []
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(writers, "AHEAD", 0)

    def start_slow(model: str) -> Fake:
        f = Fake(["delayed answer"], 2.0)
        started.append(f)
        return f

    monkeypatch.setattr(writers, "start", start_slow)
    t0 = time.monotonic()
    with pytest.raises(TimeoutError, match="no answer"):
        writers.write(
            "prompt",
            lambda s: s,
            0.05,
            "qc-ch1",
            lambda _e: None,
            hedge=False,
            overall_deadline=0.15,
        )
    assert time.monotonic() - t0 < 1.0
    assert len(started) == 1 and not started[0].alive

    # 2. End-to-end `make(..., qc_rounds=1)`: slow scoped rewrite hits `QC_REWRITE_DEADLINE`, restores chapter, no 2nd QC.
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial"]})
    unblock = threading.Event()
    qc_calls = 0

    def slow_scoped_rewrite(plan, n, previous, k_start, k_end, note, *a, **kw):
        unblock.wait(timeout=5.0)
        raise AssertionError("should have timed out")

    def one_qc(model: str):
        nonlocal qc_calls
        qc_calls += 1
        return fake_qc.FakeClaudeProcess([_fixture("good_ch1.json")])

    monkeypatch.setattr(writers, "sentences", slow_scoped_rewrite)
    monkeypatch.setattr(writers, "start", one_qc)
    monkeypatch.setattr(make, "QC_REWRITE_DEADLINE", 0.15)

    film_dir = tmp_path / "timeout-film"
    t1 = time.monotonic()
    try:
        asyncio.run(make.make("hash collisions", 1, film_dir, qc_rounds=1))
    finally:
        unblock.set()
    assert time.monotonic() - t1 < 2.0
    out = capsys.readouterr().out.splitlines()
    assert qc_calls == 1
    assert "initial" in (film_dir / "ch1.txt").read_text(encoding="utf-8")
    assert any("rewrite not kept" in ln and "timed out" in ln for ln in out)
    assert out[-1] == f"film {film_dir / 'film.mp4'}"
    saved = qc.read_reports(film_dir)
    assert len(saved) == 2 and saved[1].checker == "rewrite" and saved[1].kept is False
    assert saved[1].error is not None and "timed out" in saved[1].error
    assert len((film_dir / "faults.txt").read_text(encoding="utf-8").splitlines()) == 5

    # 3. Person's `film redo --note` keeps full effort (WRITERS = 3, hedge=True, overall_deadline=None).
    redo_dir = tmp_path / "person-redo"
    _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["orig"]})
    asyncio.run(make.make("hash collisions", 1, redo_dir, qc=False))
    _ = capsys.readouterr()

    h_r = _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["third_writer_wins"]})
    orig_r = h_r._chapter
    person_calls: list[tuple[bool, float | None, int]] = []

    def two_fail_then_pass(
        plan,
        n,
        *a,
        validate=None,
        drawings=None,
        prev_fault=None,
        repair_validate=None,
        hedge=True,
        overall_deadline=None,
        max_repairs=1,
        **kw,
    ):
        person_calls.append((hedge, overall_deadline, max_repairs))
        if len(person_calls) < make.WRITERS:
            raise story.Refusal(1, f"writer {len(person_calls)} refused", "unreadable_text")
        return orig_r(
            plan,
            n,
            *a,
            validate=validate,
            drawings=drawings,
            prev_fault=prev_fault,
            repair_validate=repair_validate,
            hedge=hedge,
            overall_deadline=overall_deadline,
            max_repairs=max_repairs,
            **kw,
        )

    monkeypatch.setattr(writers, "chapter", two_fail_then_pass)
    asyncio.run(make.redo(redo_dir, 1, "person note", qc=False))
    _ = capsys.readouterr()
    assert len(person_calls) == make.WRITERS == 3
    assert all(m == (True, None, 1) for m in person_calls)
    assert "third_writer_wins" in (redo_dir / "ch1.txt").read_text(encoding="utf-8")


def test_make_qc_rewrite_allows_three_repairs_and_rejects_fourth_refusal(monkeypatch, tmp_path, capsys):
    """QC scoped rewrite bound: one writer, its first answer and up to three repair turns (150 s total),
    with size-only acceptance after the first repair turn: a writer refused three times then accepted is kept;
    refused four times is not kept."""
    real_sentences = writers.sentences
    real_warm = writers.warm

    one_sure_s3 = json.dumps({
        "faults": [{
            "sentence": 3,
            "time": 7.2,
            "category": "wordless",
            "sure": True,
            "what": "The hasher number window is empty.",
            "note": "Write the slot number inside sentence 3.",
        }],
        "clean": [1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16],
    })
    bad1 = "S The tag and the bad1 rest here for sentence number 2.\n> table.bogus1"
    bad2 = "S The tag and the bad2 rest here for sentence number 2.\n> table.bogus2"
    bad3 = "S The tag and the bad3 rest here for sentence number 2.\n> table.bogus3"
    bad4 = "S The tag and the bad4 rest here for sentence number 2.\n> table.bogus4"
    good = "S The tag and the improved rest here for sentence number 2.\n> table.empty"

    def run_case(out_dir: Path, writer_answers: list[str]) -> tuple[list[str], list[Fake], int]:
        _OfflineMakeHarness(monkeypatch, chapters=1, chapter_words={1: ["initial"]})
        monkeypatch.setattr(writers, "warm", real_warm)
        monkeypatch.setattr(writers, "_pool", {})
        monkeypatch.setattr(writers, "AHEAD", 0)
        monkeypatch.setattr(make, "warm", lambda *a, **k: None)
        monkeypatch.setattr(make, "_ready_drawings", lambda *a, **k: {})
        monkeypatch.setattr(writers, "sentences", real_sentences)

        qc_answers = [one_sure_s3, _fixture("clean_ch1.json")]
        writer_procs: list[Fake] = []
        qc_calls = 0
        call_idx = 0

        def scripted_start(model: str):
            nonlocal qc_calls, call_idx
            call_idx += 1
            if call_idx == 2:
                proc = Fake(writer_answers, 0.0)
                writer_procs.append(proc)
                return proc
            qc_calls += 1
            return fake_qc.FakeClaudeProcess([qc_answers.pop(0)])

        monkeypatch.setattr(writers, "start", scripted_start)
        asyncio.run(make.make("tag rest", 1, out_dir, qc_rounds=1))
        return capsys.readouterr().out.splitlines(), writer_procs, qc_calls

    # 1. Refused three times (1st answer + 2 repairs), accepted on 3rd repair turn -> KEPT.
    dir_ok = tmp_path / "three-refusals-then-ok"
    out_ok, procs_ok, reports_ok = run_case(dir_ok, [bad1, bad2, bad3, good])
    assert len(procs_ok) == 1
    assert len(procs_ok[0].prompts) == 4
    assert "Write the slot number inside sentence 3." in procs_ok[0].prompts[0]
    assert "bogus1" in procs_ok[0].prompts[1]
    assert "bogus2" in procs_ok[0].prompts[2]
    assert "bogus3" in procs_ok[0].prompts[3]
    assert reports_ok == 2
    ch1_ok = (dir_ok / "ch1.txt").read_text(encoding="utf-8")
    assert "improved" in ch1_ok and "initial" in ch1_ok
    assert (dir_ok / "faults.txt").read_text(encoding="utf-8") == ""
    assert out_ok[-1] == f"film {dir_ok / 'film.mp4'}"
    assert out_ok[-2].startswith("qc: added ") and "ch1 1 -> 0 sure" in out_ok[-2]

    # 2. Refused four times (1st answer + all 3 repair turns) -> NOT KEPT, chapter stays, no 2nd QC.
    dir_fail = tmp_path / "four-refusals"
    out_fail, procs_fail, reports_fail = run_case(dir_fail, [bad1, bad2, bad3, bad4])
    assert len(procs_fail) == 1
    assert len(procs_fail[0].prompts) == 4
    assert reports_fail == 1
    assert "initial" in (dir_fail / "ch1.txt").read_text(encoding="utf-8")
    assert "improved" not in (dir_fail / "ch1.txt").read_text(encoding="utf-8")
    assert any("rewrite not kept" in ln and "stayed as it was" in ln for ln in out_fail)
    assert out_fail[-1] == f"film {dir_fail / 'film.mp4'}"
    assert out_fail[-2].startswith("qc: added ") and "ch1 1 -> 1 sure" in out_fail[-2]
    saved_fail = qc.read_reports(dir_fail)
    assert len(saved_fail) == 2 and saved_fail[1].checker == "rewrite" and saved_fail[1].kept is False
    assert saved_fail[1].error is not None and "bogus4" in saved_fail[1].error

    # 3. Size-only acceptance rule applies after the first repair turn (`repair_check` used on turns 2..4).
    monkeypatch.setattr(writers, "warm", real_warm)
    monkeypatch.setattr(writers, "_pool", {})
    monkeypatch.setattr(writers, "AHEAD", 0)
    sf_proc = Fake(["a1", "a2", "a3"], 0.0)
    monkeypatch.setattr(writers, "start", lambda model: sf_proc)
    strict_seen: list[str] = []
    repair_seen: list[str] = []
    recorded: list[tuple[bool, bool, bool, tuple[story.Refusal, ...]]] = []

    def strict_check(text: str) -> str:
        strict_seen.append(text)
        raise story.Refusal(1, "beat 1: shortfall 42 px", "unreadable_text")

    def repair_check(text: str, obs: list[story.Refusal]) -> str:
        repair_seen.append(text)
        if text == "a2":
            raise story.Refusal(2, "hidden part", "lit_hidden_part")
        obs.append(story.Refusal(1, "beat 1: set at 44 px", "unreadable_text"))
        return text

    def rec_attempt(
        *,
        attempt: int,
        repair: bool,
        accepted: bool,
        taken: bool,
        refusals: tuple[story.Refusal, ...],
        text: str,
        tokens: int | None,
        seconds: float,
    ) -> None:
        recorded.append((repair, accepted, taken, refusals))

    val, raw = writers.write(
        "prompt",
        strict_check,
        5.0,
        "qc-ch1",
        lambda _e: None,
        record=rec_attempt,
        repair_check=repair_check,
        hedge=False,
        overall_deadline=30.0,
        max_repairs=3,
    )
    assert val == "a3" and raw == "a3"
    assert strict_seen == ["a1"] and repair_seen == ["a2", "a3"]
    assert len(sf_proc.prompts) == 3
    assert recorded[-1][0] is True and recorded[-1][1] is True and recorded[-1][2] is True
    assert len(recorded[-1][3]) == 1


# --- Rollback on any abort & shared-figure refresh before final join -----------------------------


def _run_second_qc_abort(
    monkeypatch: pytest.MonkeyPatch,
    film_dir: Path,
    exc_factory: Callable[[], BaseException],
) -> tuple[dict[str, bytes], dict[str, bytes], dict[str, bytes]]:
    ignore = frozenset({"qc.jsonl", "attempts.jsonl", "times.jsonl", "faults.txt", "polish.jsonl"})
    before_round: dict[str, bytes] = {}
    during_round: dict[str, bytes] = {}
    with monkeypatch.context() as mp:
        _OfflineMakeHarness(mp, chapters=1, chapter_words={1: ["initial", "unaccepted_candidate"]})
        orig_qc = qc.qc_chapter
        qc_calls = 0

        def scripted_qc(ch, tl, drawings, **kw):
            nonlocal qc_calls
            qc_calls += 1
            if qc_calls == 1:
                before_round.update(_folder_snapshot(film_dir, ignore_names=ignore))
                return orig_qc(ch, tl, drawings, **kw)
            during_round.update(_folder_snapshot(film_dir, ignore_names=ignore))
            raise exc_factory()

        mp.setattr(qc, "qc_chapter", scripted_qc)
        mp.setattr(
            writers, "start", lambda model: fake_qc.FakeClaudeProcess([_fixture("good_ch1.json")])
        )

        exc_type = type(exc_factory())
        with pytest.raises(exc_type):
            asyncio.run(make.make("hash collisions", 1, film_dir, qc_rounds=1))

    after_abort = _folder_snapshot(film_dir, ignore_names=ignore)
    return before_round, during_round, after_abort


def test_make_qc_second_qc_exception_restores_byte_for_byte(monkeypatch, tmp_path, capsys):
    """An unexpected exception in the second QC pass restores every file byte for byte before re-raising."""
    film_dir = tmp_path / "second-qc-error"
    before, during, after = _run_second_qc_abort(
        monkeypatch, film_dir, lambda: RuntimeError("second qc exploded")
    )
    _ = capsys.readouterr()
    assert during["ch1.txt"] != before["ch1.txt"]
    assert during["ch1.mp4"] != before["ch1.mp4"]
    assert during[".cache/ch1.from"] != before[".cache/ch1.from"]
    assert after == before
    assert b"initial" in after["ch1.txt"] and b"unaccepted_candidate" not in after["ch1.txt"]
    assert len(qc.read_reports(film_dir)) == 1
    assert len((film_dir / "faults.txt").read_text(encoding="utf-8").splitlines()) == 5


def test_make_qc_second_qc_cancelled_restores_byte_for_byte(monkeypatch, tmp_path, capsys):
    """`asyncio.CancelledError` during the second QC pass (raised directly or via task cancellation)
    restores every file byte for byte before propagating."""
    film_dir = tmp_path / "second-qc-cancel-raise"
    before, during, after = _run_second_qc_abort(
        monkeypatch, film_dir, lambda: asyncio.CancelledError("cancelled in second qc")
    )
    _ = capsys.readouterr()
    assert during["ch1.txt"] != before["ch1.txt"]
    assert during["ch1.mp4"] != before["ch1.mp4"]
    assert during[".cache/ch1.from"] != before[".cache/ch1.from"]
    assert after == before
    assert b"initial" in after["ch1.txt"] and b"unaccepted_candidate" not in after["ch1.txt"]
    assert len(qc.read_reports(film_dir)) == 1

    # Verify external task cancellation while the second QC pass is in flight completes rollback before exiting,
    # and the still-running worker thread writes nothing into the folder afterwards.
    film_dir2 = tmp_path / "second-qc-cancel-task"
    ignore = frozenset({"qc.jsonl", "attempts.jsonl", "times.jsonl", "faults.txt", "polish.jsonl"})
    before2: dict[str, bytes] = {}
    during2: dict[str, bytes] = {}
    after_exit_all: dict[str, bytes] = {}
    entered_second = threading.Event()
    release_second = threading.Event()
    second_finished = threading.Event()
    calls = 0

    with monkeypatch.context() as mp:
        h2 = _OfflineMakeHarness(mp, chapters=1, chapter_words={1: ["initial", "unaccepted_candidate"]})
        orig_qc = qc.qc_chapter

        def blocking_second_qc(ch, tl, drawings, **kw):
            nonlocal calls
            calls += 1
            if calls == 1:
                before2.update(_folder_snapshot(film_dir2, ignore_names=ignore))
                return orig_qc(ch, tl, drawings, **kw)
            during2.update(_folder_snapshot(film_dir2, ignore_names=ignore))
            entered_second.set()
            release_second.wait(timeout=5.0)
            second_finished.set()
            return qc.QcReport(chapter=ch.n, round=kw.get("round_n", 2), checker="claude:sonnet", seconds=0.0, faults=(), clean=())

        mp.setattr(qc, "qc_chapter", blocking_second_qc)
        mp.setattr(
            writers, "start", lambda model: fake_qc.FakeClaudeProcess([_fixture("good_ch1.json")])
        )

        async def _cancel_mid_second_qc() -> None:
            task = asyncio.create_task(make.make("hash collisions", 1, film_dir2, qc_rounds=1))
            try:
                while not entered_second.is_set() and not task.done():
                    await asyncio.sleep(0.01)
                assert entered_second.is_set()
                assert not task.done()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert not second_finished.is_set()
                assert _folder_snapshot(film_dir2, ignore_names=ignore) == before2
                after_exit_all.update(_folder_snapshot(film_dir2))
            finally:
                release_second.set()

        asyncio.run(_cancel_mid_second_qc())

    _ = capsys.readouterr()
    assert second_finished.is_set()
    assert calls == 2 and len(h2.writer_calls) == 1 and len(h2.sentence_calls) == 3
    assert during2["ch1.txt"] != before2["ch1.txt"]
    assert during2["ch1.mp4"] != before2["ch1.mp4"]
    assert during2[".cache/ch1.from"] != before2[".cache/ch1.from"]
    assert _folder_snapshot(film_dir2) == after_exit_all
    assert _folder_snapshot(film_dir2, ignore_names=ignore) == before2
    assert b"initial" in before2["ch1.txt"] and b"unaccepted_candidate" in during2["ch1.txt"]
    assert len(qc.read_reports(film_dir2)) == 1
    assert len((film_dir2 / "faults.txt").read_text(encoding="utf-8").splitlines()) == 5


def test_shared_figure_grown_in_accepted_qc_round_rebuilds_other_chapter_and_render_is_noop(
    monkeypatch, tmp_path, capsys,
):
    """When two chapters share a figure and chapter 1's accepted QC round grows it in `cast/`,
    chapter 2 is rebuilt before the final join so `film render` afterwards rebuilds nothing and bytes match."""
    film_dir = tmp_path / "shared-fig"
    (film_dir / "cast").mkdir(parents=True)

    diag_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">\n'
        '  <rect id="a" x="100" y="200" width="300" height="200" fill="accent2" stroke="ink" stroke-width="5"/>\n'
        '  <rect id="b" x="600" y="200" width="300" height="200" fill="accent2" stroke="ink" stroke-width="5"/>\n'
        "</svg>\n"
    )
    aux_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">\n'
        '  <rect id="x" x="100" y="200" width="300" height="200" fill="accent2" stroke="ink" stroke-width="5"/>\n'
        "</svg>\n"
    )
    plan_text = (
        "T Two chapters sharing a diagram\n"
        "R Two boxes show step one and step two clearly.\n"
        "X box 1 and box 2\n"
        "L paper | calm\n"
        "F diag | two boxes in a diagram\n"
        "F aux | an auxiliary box\n"
        "H 1 First chapter on diagram | | opens: box a | closes: box b\n"
        "H 2 Second chapter on diagram | | opens: box a | closes: box b\n"
    )
    ordinals = (
        "one", "two", "three", "four", "five", "six", "seven", "eight",
        "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    )

    def fig_chapter(word: str, *, show_c: bool = False) -> str:
        lines: list[str] = []
        for idx, ord_w in enumerate(ordinals):
            if idx % 4 == 0:
                lines.append(f"B Beat {ordinals[idx // 4]} explains the shared boxes.")
            lines.append(f"S The shared diagram shows box {word} at step number {ord_w}.")
            if idx < 12:
                if show_c and idx == 0:
                    lines.append("> diag.show c")
                else:
                    lines.append("> diag.look a" if idx % 2 == 0 else "> diag.look b")
            else:
                lines.append("> aux.look x")
        return "\n".join(lines) + "\n"

    ch1_init = fig_chapter("initial")
    ch1_grown = fig_chapter("grown", show_c=True)
    ch2_init = fig_chapter("second")

    (film_dir / "plan.txt").write_text(plan_text, encoding="utf-8")
    (film_dir / "request.txt").write_text("shared diagram\n", encoding="utf-8")
    (film_dir / "floor.txt").write_text(f"{stage.FLOOR}\n", encoding="utf-8")
    (film_dir / "cast" / "diag.svg").write_text(diag_svg, encoding="utf-8")
    (film_dir / "cast" / "aux.svg").write_text(aux_svg, encoding="utf-8")
    (film_dir / "ch1.txt").write_text(ch1_init, encoding="utf-8")
    (film_dir / "ch2.txt").write_text(ch2_init, encoding="utf-8")

    render_calls: list[int] = []
    audio_calls: list[int] = []
    join_calls: list[str] = []

    def spy_render(tl, drawings, out: Path) -> None:
        render_calls.append(len(tl.sentences))
        out.write_bytes(hashlib.sha256(repr(tl).encode()).digest())

    def spy_audio(samples, out: Path, cuts=None) -> None:
        audio_calls.append(len(samples))
        out.write_bytes(hashlib.sha256(samples.tobytes()).digest())

    def spy_join(pics, audio, out: Path, frame_counts=None) -> None:
        join_calls.append(out.name)
        out.write_bytes(
            b"P:" + b"".join(p.read_bytes() for p in pics) + b"|A:" + b"".join(a.read_bytes() for a in audio)
        )

    monkeypatch.setattr(writers, "warm", lambda *a, **k: None)
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(words, "_ask", _fake_ask)
    monkeypatch.setattr(frames, "render", spy_render)
    monkeypatch.setattr(frames, "encode_audio", spy_audio)
    monkeypatch.setattr(frames, "join", spy_join)
    monkeypatch.setattr(frames, "_png", lambda svg, out: out.write_bytes(FAKE_PNG))

    asyncio.run(make.render(film_dir))
    _ = capsys.readouterr()
    ch2_mp4_before = (film_dir / "ch2.mp4").read_bytes()
    ch2_from_before = (film_dir / ".cache" / "ch2.from").read_bytes()

    def fake_chapter(
        plan,
        n,
        log=print,
        on_line=None,
        request="",
        audience=None,
        grow=False,
        previous=None,
        keep=None,
        warn="",
        pace=1.0,
        record=None,
        text_min=None,
        validate=None,
        drawings=None,
        prev_fault=None,
        repair_validate=None,
        hedge=True,
        overall_deadline=None,
        max_repairs=1,
    ):
        new = figure.asked(ch1_grown, plan)
        used = writers.stand_ins(plan, new, text_min=text_min)
        ch = story.parse_chapter(
            ch1_grown, used, n, excuse=frozenset(p for v in new.values() for p in v), text_min=text_min
        )
        return ch, ch1_grown

    def fake_sentences(
        plan,
        n,
        previous,
        k_start,
        k_end,
        note,
        *a,
        text_min=None,
        **kw,
    ):
        blocks = writers.parse_sentence_blocks(previous)
        repl_lines: list[str] = []
        for s_num in range(k_start, k_end + 1):
            blk = blocks[s_num - 1]
            repl_lines.extend(ln.rstrip("\r\n").replace("box grown", "box polished") for ln in blk.raw_lines)
        spliced, _ = writers.splice_sentences(previous, k_start, k_end, "\n".join(repl_lines))
        return story.parse_chapter(spliced, plan, n, on_disk=True, text_min=text_min), spliced

    added_rect = (
        '<rect id="c" data-hidden="" x="1100" y="200" width="300" height="200" '
        'fill="accent2" stroke="ink" stroke-width="5"/>'
    )
    monkeypatch.setattr(writers, "chapter", fake_chapter)
    monkeypatch.setattr(writers, "sentences", fake_sentences)
    monkeypatch.setattr(writers, "ask", lambda prompt, model="sonnet", on_line=None: added_rect)

    qc_answers = [_fixture("good_ch1.json"), _fixture("clean_ch1.json")]
    monkeypatch.setattr(writers, "start", lambda model: fake_qc.FakeClaudeProcess([qc_answers.pop(0)]))

    asyncio.run(make.redo(film_dir, 1, "reword chapter one", qc_rounds=1))
    _ = capsys.readouterr()

    assert 'id="c"' in (film_dir / "cast" / "diag.svg").read_text(encoding="utf-8")
    assert "box polished" in (film_dir / "ch1.txt").read_text(encoding="utf-8")
    assert (film_dir / "ch2.mp4").read_bytes() != ch2_mp4_before
    assert (film_dir / ".cache" / "ch2.from").read_bytes() != ch2_from_before

    render_calls.clear()
    audio_calls.clear()
    join_calls.clear()
    ignore = frozenset({"times.jsonl"})
    before_render = _folder_snapshot(film_dir, ignore_names=ignore)
    film_from_before = (film_dir / ".cache" / "film.from").read_bytes()

    asyncio.run(make.render(film_dir))
    _ = capsys.readouterr()

    assert render_calls == []
    assert audio_calls == []
    assert join_calls == []
    assert _folder_snapshot(film_dir, ignore_names=ignore) == before_render
    assert (film_dir / ".cache" / "film.from").read_bytes() == film_from_before
