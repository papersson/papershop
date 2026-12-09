"""Tests for standalone `film qc FILM [--chapter N] --rounds N` polishing rounds."""
from __future__ import annotations

import asyncio
import hashlib
import json
import queue
import re
import shutil
import threading
from pathlib import Path

import numpy as np
import pytest

from film import cast, make, qc, sound, story, words, writers
from film.pictures import frames, stage

FIXTURES = Path(__file__).parent / "fixtures"

_CH1_GOOD_S2 = (
    "S Scanning checks entries one by one, and that grows painful as they pile up.\n"
    "> key.plain"
)
_CH1_TRY1_S2 = (
    "S Scanning checks entries one after another, and that gets painful as they pile up.\n"
    "> key.plain"
)
_CH1_GOOD_S5 = (
    "S Kiwi waits in slot four.\n"
    "> table.slot_4 (kiwi) @four"
)
_CH1_BAD_LINT_S14 = (
    "S Right there sits kiwi.\n"
    "> table.slot_4 (kiwi) @kiwi"
)
_CH1_FIXED_LINT_S14 = (
    "S Kiwi is waiting right there.\n"
    "> table.slot_4 (kiwi) @kiwi"
)
_CH1_STILL_BAD_LINT_S14 = (
    "S Look right there at kiwi.\n"
    "> table.slot_4 (kiwi) @kiwi"
)


class _RoutedWriterProcess:
    """Stand-in claude process that routes each prompt by marker and repeats its last answer."""

    def __init__(
        self,
        routes: dict[str, list[str]],
        counts: dict[str, int],
        lock: threading.Lock,
        default_answer: str = "CANNOT: unmatched prompt",
    ) -> None:
        self._routes = routes
        self._counts = counts
        self._lock = lock
        self._default = default_answer
        self._route_key: str | None = None
        self.prompts: list[str] = []
        self._out: queue.Queue[bytes | None] = queue.Queue()
        self.stdin = self
        self.stdout = iter(self._out.get, None)
        self.alive = True

    def write(self, data: bytes) -> int:
        content: object = json.loads(data)["message"]["content"]
        prompt = content if isinstance(content, str) else json.dumps(content)
        self.prompts.append(prompt)
        with self._lock:
            key = next((marker for marker in self._routes if marker in prompt), self._route_key)
            if key is not None:
                self._route_key = key
                answers = self._routes[key]
                idx = self._counts.get(key, 0)
                self._counts[key] = idx + 1
                reply = answers[min(idx, len(answers) - 1)]
            else:
                reply = self._default
        threading.Thread(target=self._speak, args=(reply,), daemon=True).start()
        return len(data)

    def _speak(self, text: str) -> None:
        for i in range(0, len(text), 11):
            if not self.alive:
                return
            delta = {"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": text[i:i + 11]}}}
            self._out.put((json.dumps(delta) + "\n").encode())
        self._out.put((json.dumps({"type": "result", "usage": {"output_tokens": len(text) // 4}}) + "\n").encode())

    def flush(self) -> None:
        pass

    def poll(self) -> int | None:
        return None if self.alive else 0

    def kill(self) -> None:
        self.alive = False
        self._out.put(None)

    def wait(self) -> int:
        return 0


def _offline_env(
    monkeypatch: pytest.MonkeyPatch,
    routes: dict[str, list[str]],
) -> list[_RoutedWriterProcess]:
    """Offline voice, piece rendering, and deterministic prompt-routed writer stand-in."""
    def ask_voice(text: str) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
        ws = story.split_words(text)
        tokens = [(w, 0.05 + 0.25 * k, 0.05 + 0.25 * k + 0.2) for k, w in enumerate(ws)]
        return np.full(int((0.1 + 0.25 * len(ws)) * words.RATE), 0.1, np.float32), tokens

    monkeypatch.setattr(words, "_ask", ask_voice)
    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(make, "warm", lambda *a, **k: None)
    monkeypatch.setattr(make, "WRITERS", 1)
    monkeypatch.setattr(writers, "AHEAD", 0)
    monkeypatch.setattr(writers, "_pool", {})

    counts: dict[str, int] = {}
    lock = threading.Lock()
    started: list[_RoutedWriterProcess] = []

    def fake_start(model: str) -> _RoutedWriterProcess:
        proc = _RoutedWriterProcess(routes, counts, lock)
        started.append(proc)
        return proc

    monkeypatch.setattr(writers, "start", fake_start)

    async def skip_unused_drawing(*_a: object, **_k: object) -> tuple[str, object]:
        return "", None

    monkeypatch.setattr(make, "drawing", skip_unused_drawing)

    def fast_render_pieces(
        tl: stage.Timeline,
        drawings: dict[str, cast.Drawing],
        cache_dir: Path,
        env_key: str,
        frame: object = stage.frame,
        *,
        referenced: set[str] | None = None,
    ) -> tuple[list[str], list[tuple[int, int]]]:
        body, tail = frames.piece_ranges(tl)
        cache_dir.mkdir(parents=True, exist_ok=True)
        items = list(body) + ([tail] if tail is not None else [])
        piece_keys: list[str] = []
        rendered_ranges: list[tuple[int, int]] = []
        seen_miss: set[str] = set()
        render_fn = stage.frame if not callable(frame) else frame
        for lo, hi in items:
            svgs = [str(render_fn(tl, drawings, i)) for i in range(lo, hi)]
            pk = frames._piece_key(env_key, svgs)
            piece_keys.append(pk)
            if not frames.piece_valid(cache_dir, pk, expected_frames=hi - lo) and pk not in seen_miss:
                seen_miss.add(pk)
                tmp = cache_dir / f".test.{pk}.tmp"
                tmp.write_bytes(pk.encode())
                frames._publish_piece(tmp, cache_dir / f"{pk}.h264", hi - lo)
                rendered_ranges.append((lo, hi))
        return piece_keys, sorted(rendered_ranges)

    def fast_join(
        chapters: list[Path | list[Path]],
        audio: list[Path],
        out: Path,
        frame_counts: list[int] | None = None,
    ) -> None:
        buf = bytearray()
        for ch_src in chapters:
            srcs = ch_src if isinstance(ch_src, list) else [ch_src]
            for p in srcs:
                buf.extend(Path(p).read_bytes())
        for a in audio:
            buf.extend(Path(a).read_bytes())
        out.write_bytes(bytes(buf))

    monkeypatch.setattr(frames, "render_pieces", fast_render_pieces)
    monkeypatch.setattr(
        sound,
        "track",
        lambda tl, spoken: (
            np.zeros(frames.frame_count(tl) * frames.SAMPLES_PER_FRAME, np.float32),
            np.zeros(frames.frame_count(tl) * frames.SAMPLES_PER_FRAME, np.float32),
        ),
    )
    monkeypatch.setattr(
        frames,
        "encode_audio",
        lambda s, out, cuts=None: out.write_bytes(hashlib.sha256(s.tobytes()).digest()),
    )
    monkeypatch.setattr(frames, "join", fast_join)
    return started


def _two_chapter_film(tmp_path: Path) -> Path:
    """Two-chapter rendered fixture built cleanly from `sync/hash-table-lost-value`."""
    film = Path(
        shutil.copytree(
            FIXTURES / "sync" / "hash-table-lost-value",
            tmp_path / "hash-two-ch",
            ignore=shutil.ignore_patterns(".cache"),
        )
    )
    plan_lines = (film / "plan.txt").read_text(encoding="utf-8").splitlines()
    updated_plan = [
        "H 2 Second chapter walkthrough. | | opens: key | closes: table" if ln.startswith("H 2 ") else ln
        for ln in plan_lines
    ]
    (film / "plan.txt").write_text("\n".join(updated_plan) + "\n", encoding="utf-8")
    ch1_text = (film / "ch1.txt").read_text(encoding="utf-8")
    ch2_text = (
        ch1_text.replace("*hash table*", "hash table")
        .replace("*slots*", "slots")
        .replace("*hash function*", "hash function")
        .replace("*mod*", "mod")
        .replace("*index*", "index")
    )
    (film / "ch2.txt").write_text(ch2_text, encoding="utf-8")
    return film


def test_film_qc_rounds_polishes_as_it_stands_keeps_improved_restores_flat_and_joins(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`film qc FILM --rounds N` runs QC without rewriting first, applies scoped notes chapter by
    chapter through `_qc_loop_chapter`, keeps rounds that strictly lower sure faults, restores flat
    rounds byte-for-byte, re-joins `film.mp4`, writes `faults.txt` and `polish.jsonl`, prints one
    closing line per chapter per round, and leaves `--rounds 0` identical to today."""
    routes: dict[str, list[str]] = {
        "Clarify ch1 s2.": [_CH1_GOOD_S2],
        "Tighten ch1 s5.": [_CH1_GOOD_S5],
        "Clarify ch2 s2.": [_CH1_GOOD_S2],
    }
    started = _offline_env(monkeypatch, routes)
    film = _two_chapter_film(tmp_path)
    asyncio.run(make.render(film))
    _ = capsys.readouterr()

    orig_ch1 = (film / "ch1.txt").read_text(encoding="utf-8")
    orig_ch1_lines = orig_ch1.splitlines(keepends=True)
    orig_ch1_blocks = writers.parse_sentence_blocks(orig_ch1)
    ch2_txt_before = (film / "ch2.txt").read_bytes()
    ch2_mp4_before = (film / "ch2.mp4").read_bytes()
    ch2_from_before = (film / ".cache" / "ch2.from").read_bytes()
    film_mp4_before = (film / "film.mp4").read_bytes()

    # Must never rewrite a whole chapter before or during `film qc --rounds`.
    def forbid_whole_chapter(*a: object, **kw: object) -> object:
        raise AssertionError("film qc --rounds must not call writers.chapter")

    monkeypatch.setattr(writers, "chapter", forbid_whole_chapter)

    ch1_reports = [
        qc.QcReport(
            chapter=1,
            round=1,
            checker="claude:sonnet",
            seconds=0.4,
            faults=(
                qc.Fault(1, 2, 4.0, "unshown", True, "Slow way unclear.", "Clarify ch1 s2."),
                qc.Fault(1, 5, 11.0, "mistimed", True, "Slot four timing.", "Tighten ch1 s5."),
                qc.Fault(1, None, 0.0, "unreadable", True, "Whole-chapter note.", "Untargeted fix."),
                qc.Fault(1, 4, 8.0, "empty_frame", False, "Likely issue.", "Ignore likely ch1 s4."),
            ),
            clean=(1, 3, 6, 7),
        ),
        qc.QcReport(
            chapter=1,
            round=2,
            checker="claude:sonnet",
            seconds=0.4,
            faults=(),
            clean=tuple(range(1, len(orig_ch1_blocks) + 1)),
        ),
    ]
    ch2_fault = qc.Fault(2, 2, 4.0, "unshown", True, "Slow way still unclear.", "Clarify ch2 s2.")
    ch2_reports = [
        qc.QcReport(chapter=2, round=1, checker="claude:sonnet", seconds=0.4, faults=(ch2_fault,), clean=(1, 3)),
        qc.QcReport(chapter=2, round=2, checker="claude:sonnet", seconds=0.4, faults=(ch2_fault,), clean=(1, 3)),
        qc.QcReport(chapter=2, round=3, checker="claude:sonnet", seconds=0.4, faults=(ch2_fault,), clean=(1, 3)),
    ]
    qc_by_chapter: dict[int, list[qc.QcReport]] = {1: ch1_reports, 2: ch2_reports}
    qc_counts: dict[int, int] = {}
    qc_order: list[tuple[int, int]] = []

    def stand_in_qc(
        ch: story.Chapter,
        tl: stage.Timeline,
        drawings: dict[str, cast.Drawing],
        **kw: object,
    ) -> qc.QcReport:
        raw_round = kw.get("round_n", 1)
        round_n = raw_round if isinstance(raw_round, int) else 1
        qc_order.append((ch.n, round_n))
        seq = qc_by_chapter[ch.n]
        idx = qc_counts.get(ch.n, 0)
        qc_counts[ch.n] = idx + 1
        return seq[min(idx, len(seq) - 1)]

    monkeypatch.setattr(qc, "qc_chapter", stand_in_qc)
    monkeypatch.setattr(make.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)

    with pytest.raises(SystemExit) as exc:
        make.main(["qc", str(film), "--rounds", "2"])
    assert exc.value.code == 0
    out_lines = capsys.readouterr().out.splitlines()

    # Chapters ran sequentially (ch1 finished before ch2 began); ch1 stopped early after clean round 1;
    # ch2 tried round 2 from the same restored chapter after round 1 was not kept.
    assert qc_order == [(1, 1), (1, 2), (2, 1), (2, 2), (2, 3)]
    first_prompts = [proc.prompts[0] for proc in started if proc.prompts]
    assert any("Clarify ch1 s2." in pr for pr in first_prompts)
    assert any("Tighten ch1 s5." in pr for pr in first_prompts)
    assert any("Clarify ch2 s2." in pr for pr in first_prompts)
    assert all("Ignore likely ch1 s4." not in pr for pr in first_prompts)
    assert "qc: 1 sure fault names no sentence and was not sent" in out_lines

    # Chapter 1 changed only sentences 2 and 5; every other line stayed byte-equal.
    after_ch1_lines = (film / "ch1.txt").read_text(encoding="utf-8").splitlines(keepends=True)
    b2, b5 = orig_ch1_blocks[1], orig_ch1_blocks[4]
    assert after_ch1_lines[: b2.start_line] == orig_ch1_lines[: b2.start_line]
    assert after_ch1_lines[b2.end_line : b5.start_line] == orig_ch1_lines[b2.end_line : b5.start_line]
    assert after_ch1_lines[b5.end_line :] == orig_ch1_lines[b5.end_line :]
    assert "one by one, and that grows painful" in "".join(after_ch1_lines[b2.start_line : b2.end_line])
    assert "Kiwi waits in slot four." in "".join(after_ch1_lines[b5.start_line : b5.end_line])

    # Chapter 2 did not lower sure faults (1 -> 1 in both rounds) and returned byte-for-byte to its pre-round state.
    assert (film / "ch2.txt").read_bytes() == ch2_txt_before
    assert (film / "ch2.mp4").read_bytes() == ch2_mp4_before
    assert (film / ".cache" / "ch2.from").read_bytes() == ch2_from_before

    # Film was re-joined and faults.txt holds standing faults (0 from ch1, 1 from ch2).
    film_mp4_after = (film / "film.mp4").read_bytes()
    assert film_mp4_after != film_mp4_before
    fault_lines = (film / "faults.txt").read_text(encoding="utf-8").splitlines()
    assert fault_lines == ["ch2 s2 4.0s unshown sure: Slow way still unclear."]

    # polish.jsonl recorded one qc_round row per executed round, with per-sentence sure fault lists and counts.
    polish_rows = [json.loads(ln) for ln in (film / "polish.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(polish_rows) == 3
    assert polish_rows[0]["kind"] == "qc_round" and polish_rows[0]["chapter"] == 1 and polish_rows[0]["round"] == 1
    assert polish_rows[0]["kept"] is True and polish_rows[0]["dropped"] == 0
    assert polish_rows[0]["sure_before_n"] == 3 and polish_rows[0]["sure_after_n"] == 0
    assert polish_rows[0]["sure_before"] == [
        {"sentence": 2, "kind": "unshown", "says": "Slow way unclear."},
        {"sentence": 5, "kind": "mistimed", "says": "Slot four timing."},
        {"sentence": None, "kind": "unreadable", "says": "Whole-chapter note."},
    ]
    assert polish_rows[0]["sure_after"] == []
    assert polish_rows[0]["sentences_changed"] == [2, 5] and polish_rows[0]["unnamed_sure"] == 1
    expected_ch2_sure = [{"sentence": 2, "kind": "unshown", "says": "Slow way still unclear."}]
    for r_idx, row in ((1, polish_rows[1]), (2, polish_rows[2])):
        assert row["kind"] == "qc_round" and row["chapter"] == 2 and row["round"] == r_idx
        assert row["kept"] is False and row["dropped"] == 0
        assert row["sure_before_n"] == 1 and row["sure_after_n"] == 1
        assert row["sure_before"] == expected_ch2_sure and row["sure_after"] == expected_ch2_sure
        assert row["sentences_changed"] == [2]

    # Closing output includes one line per chapter per round in the required format before `film <path>`.
    assert out_lines[-1] == f"film {film / 'film.mp4'}"
    assert re.fullmatch(
        r"qc: chapter 1 round 1: sure 3 -> 0, kept, sentences changed: 2, 5, \d+\.\d s",
        out_lines[-4],
    ), out_lines[-5:]
    assert re.fullmatch(
        r"qc: chapter 2 round 1: sure 1 -> 1, not kept, sentences changed: 2, \d+\.\d s",
        out_lines[-3],
    ), out_lines[-5:]
    assert re.fullmatch(
        r"qc: chapter 2 round 2: sure 1 -> 1, not kept, sentences changed: 2, \d+\.\d s",
        out_lines[-2],
    ), out_lines[-5:]

    # Without `--rounds` (or with `--rounds 0`), `film qc` stays read-only and behaves as today.
    qc_order.clear()
    with pytest.raises(SystemExit) as exc0:
        make.main(["qc", str(film), "--chapter", "2", "--rounds", "0"])
    assert exc0.value.code == 0
    out0 = capsys.readouterr().out.splitlines()
    assert qc_order == [(2, 1)]
    assert len(started) == 4
    assert (film / "film.mp4").read_bytes() == film_mp4_after
    assert len((film / "polish.jsonl").read_text(encoding="utf-8").splitlines()) == 3
    assert not any(ln.startswith("qc: chapter ") for ln in out0)

    # Negative `--rounds` is refused cleanly.
    with pytest.raises(SystemExit) as exc_neg:
        make.main(["qc", str(film), "--rounds", "-1"])
    assert exc_neg.value.code == 1
    assert "--rounds" in capsys.readouterr().err


def _install_qc_sequence(
    monkeypatch: pytest.MonkeyPatch,
    qc_by_chapter: dict[int, list[qc.QcReport]],
) -> list[tuple[int, int]]:
    """Install a deterministic `qc.qc_chapter` stand-in that repeats its last report per chapter."""
    qc_counts: dict[int, int] = {}
    qc_order: list[tuple[int, int]] = []

    def stand_in_qc(
        ch: story.Chapter,
        tl: stage.Timeline,
        drawings: dict[str, cast.Drawing],
        **kw: object,
    ) -> qc.QcReport:
        raw_round = kw.get("round_n", 1)
        round_n = raw_round if isinstance(raw_round, int) else 1
        qc_order.append((ch.n, round_n))
        seq = qc_by_chapter[ch.n]
        idx = qc_counts.get(ch.n, 0)
        qc_counts[ch.n] = idx + 1
        return seq[min(idx, len(seq) - 1)]

    monkeypatch.setattr(qc, "qc_chapter", stand_in_qc)
    monkeypatch.setattr(make.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    monkeypatch.setattr(make.atexit, "_run_exitfuncs", lambda: None)
    return qc_order


def test_qc_round_new_lint_finding_repaired_in_one_pass_lets_round_be_kept(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When a round's note introduces a new lint finding on a changed sentence, one scoped repair
    pass sends lint's own message back to the writer as a repair of its last answer; when that pass
    clears the finding, the round is judged by QC and kept, with a `lint_repair` row and line."""
    routes: dict[str, list[str]] = {
        "This is a repair of your last answer": [_CH1_FIXED_LINT_S14],
        "Clarify ch1 s14.": [_CH1_BAD_LINT_S14],
    }
    started = _offline_env(monkeypatch, routes)
    film = _two_chapter_film(tmp_path)
    asyncio.run(make.render(film))
    _ = capsys.readouterr()

    orig_ch1 = (film / "ch1.txt").read_text(encoding="utf-8")
    orig_ch1_lines = orig_ch1.splitlines(keepends=True)
    orig_ch1_blocks = writers.parse_sentence_blocks(orig_ch1)

    s14_fault = qc.Fault(1, 14, 30.0, "mistimed", True, "Kiwi reveal unclear.", "Clarify ch1 s14.")
    qc_order = _install_qc_sequence(
        monkeypatch,
        {
            1: [
                qc.QcReport(chapter=1, round=1, checker="claude:sonnet", seconds=0.4, faults=(s14_fault,), clean=(1, 2)),
                qc.QcReport(
                    chapter=1,
                    round=2,
                    checker="claude:sonnet",
                    seconds=0.4,
                    faults=(),
                    clean=tuple(range(1, len(orig_ch1_blocks) + 1)),
                ),
            ],
        },
    )

    with pytest.raises(SystemExit) as exc:
        make.main(["qc", str(film), "--chapter", "1", "--rounds", "1"])
    assert exc.value.code == 0
    out_lines = capsys.readouterr().out.splitlines()

    assert qc_order == [(1, 1), (1, 2)]
    assert len(started) == 2
    repair_prompt = started[1].prompts[0]
    assert "This is a repair of your last answer for sentence 14." in repair_prompt
    assert "table.slot_4" in repair_prompt
    assert "say it earlier in the sentence" in repair_prompt

    # Only sentence 14 changed (to the lint-repaired version); every other line stayed byte-equal.
    after_ch1_lines = (film / "ch1.txt").read_text(encoding="utf-8").splitlines(keepends=True)
    b14 = orig_ch1_blocks[13]
    assert after_ch1_lines[: b14.start_line] == orig_ch1_lines[: b14.start_line]
    assert after_ch1_lines[b14.end_line :] == orig_ch1_lines[b14.end_line :]
    assert "Kiwi is waiting right there." in "".join(after_ch1_lines[b14.start_line : b14.end_line])

    polish_rows = [json.loads(ln) for ln in (film / "polish.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(polish_rows) == 2
    rep_row, round_row = polish_rows
    assert rep_row["kind"] == "lint_repair"
    assert rep_row["chapter"] == 1 and rep_row["round"] == 1
    assert rep_row["sentences_changed"] == [14] and rep_row["clean"] is True
    assert isinstance(rep_row["seconds"], (int, float))
    assert round_row["kind"] == "qc_round"
    assert round_row["chapter"] == 1 and round_row["round"] == 1
    assert round_row["kept"] is True and round_row["dropped"] == 0
    assert round_row["sentences_changed"] == [14]
    assert round_row["sure_before_n"] == 1 and round_row["sure_after_n"] == 0
    assert round_row["sure_before"] == [{"sentence": 14, "kind": "mistimed", "says": "Kiwi reveal unclear."}]
    assert round_row["sure_after"] == []

    assert any(
        re.fullmatch(r"qc: chapter 1 round 1 lint_repair: clean, sentences changed: 14, \d+\.\d s", ln)
        for ln in out_lines
    ), out_lines
    assert re.fullmatch(
        r"qc: chapter 1 round 1: sure 1 -> 0, kept, sentences changed: 14, \d+\.\d s",
        out_lines[-2],
    ), out_lines[-4:]
    assert (film / "faults.txt").read_text(encoding="utf-8") == ""


def test_qc_round_not_kept_round_1_is_followed_by_round_2_from_same_chapter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When round 1 is not kept under `--rounds 2`, round 2 starts from the same restored chapter
    and the same standing faults, without mentioning the failed first try, and is kept once sure
    faults strictly decrease."""
    routes: dict[str, list[str]] = {
        "Clarify ch1 s2.": [_CH1_TRY1_S2, _CH1_GOOD_S2],
    }
    started = _offline_env(monkeypatch, routes)
    film = _two_chapter_film(tmp_path)
    asyncio.run(make.render(film))
    _ = capsys.readouterr()

    orig_ch1 = (film / "ch1.txt").read_text(encoding="utf-8")
    orig_ch1_lines = orig_ch1.splitlines(keepends=True)
    orig_ch1_blocks = writers.parse_sentence_blocks(orig_ch1)

    s2_fault = qc.Fault(1, 2, 4.0, "unshown", True, "Slow way unclear.", "Clarify ch1 s2.")
    qc_order = _install_qc_sequence(
        monkeypatch,
        {
            1: [
                qc.QcReport(chapter=1, round=1, checker="claude:sonnet", seconds=0.4, faults=(s2_fault,), clean=(1, 3)),
                qc.QcReport(chapter=1, round=2, checker="claude:sonnet", seconds=0.4, faults=(s2_fault,), clean=(1, 3)),
                qc.QcReport(
                    chapter=1,
                    round=3,
                    checker="claude:sonnet",
                    seconds=0.4,
                    faults=(),
                    clean=tuple(range(1, len(orig_ch1_blocks) + 1)),
                ),
            ],
        },
    )

    with pytest.raises(SystemExit) as exc:
        make.main(["qc", str(film), "--chapter", "1", "--rounds", "2"])
    assert exc.value.code == 0
    out_lines = capsys.readouterr().out.splitlines()

    assert qc_order == [(1, 1), (1, 2), (1, 3)]
    first_prompts = [proc.prompts[0] for proc in started if proc.prompts]
    assert len(first_prompts) >= 2
    r2_prompt = first_prompts[-1]
    # Round 2 sees the original restored chapter (not round 1's rejected edit) and nothing about round 1 failing.
    assert "checks entries one at a time" in r2_prompt
    assert "one after another" not in r2_prompt
    assert "not kept" not in r2_prompt.lower()
    assert "round 1" not in r2_prompt.lower()
    assert "failed" not in r2_prompt.lower()

    after_ch1_lines = (film / "ch1.txt").read_text(encoding="utf-8").splitlines(keepends=True)
    b2 = orig_ch1_blocks[1]
    assert after_ch1_lines[: b2.start_line] == orig_ch1_lines[: b2.start_line]
    assert after_ch1_lines[b2.end_line :] == orig_ch1_lines[b2.end_line :]
    assert "one by one, and that grows painful" in "".join(after_ch1_lines[b2.start_line : b2.end_line])

    polish_rows = [json.loads(ln) for ln in (film / "polish.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(polish_rows) == 2
    r1_row, r2_row = polish_rows
    expected_s2 = [{"sentence": 2, "kind": "unshown", "says": "Slow way unclear."}]
    assert r1_row["kind"] == "qc_round" and r1_row["round"] == 1 and r1_row["kept"] is False and r1_row["dropped"] == 0
    assert r1_row["sure_before_n"] == 1 and r1_row["sure_after_n"] == 1
    assert r1_row["sure_before"] == expected_s2 and r1_row["sure_after"] == expected_s2
    assert r2_row["kind"] == "qc_round" and r2_row["round"] == 2 and r2_row["kept"] is True and r2_row["dropped"] == 0
    assert r2_row["sure_before_n"] == 1 and r2_row["sure_after_n"] == 0
    assert r2_row["sure_before"] == expected_s2 and r2_row["sure_after"] == []

    assert re.fullmatch(
        r"qc: chapter 1 round 1: sure 1 -> 1, not kept, sentences changed: 2, \d+\.\d s",
        out_lines[-3],
    ), out_lines[-4:]
    assert re.fullmatch(
        r"qc: chapter 1 round 2: sure 1 -> 0, kept, sentences changed: 2, \d+\.\d s",
        out_lines[-2],
    ), out_lines[-4:]
    assert (film / "faults.txt").read_text(encoding="utf-8") == ""


def test_qc_round_uncleared_lint_drops_only_bad_note_and_keeps_other_note(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When one note in a multi-note round raises a new lint finding that the single repair pass
    does not clear, that note alone is dropped (restoring its sentences byte-for-byte) while the
    round's other clean note stays for QC judging and is kept."""
    routes: dict[str, list[str]] = {
        "This is a repair of your last answer": [_CH1_STILL_BAD_LINT_S14],
        "Clarify ch1 s2.": [_CH1_GOOD_S2],
        "Clarify ch1 s14.": [_CH1_BAD_LINT_S14],
    }
    started = _offline_env(monkeypatch, routes)
    film = _two_chapter_film(tmp_path)
    asyncio.run(make.render(film))
    _ = capsys.readouterr()

    orig_ch1 = (film / "ch1.txt").read_text(encoding="utf-8")
    orig_ch1_lines = orig_ch1.splitlines(keepends=True)
    orig_ch1_blocks = writers.parse_sentence_blocks(orig_ch1)

    s2_fault = qc.Fault(1, 2, 4.0, "unshown", True, "Slow way unclear.", "Clarify ch1 s2.")
    s14_fault = qc.Fault(1, 14, 30.0, "mistimed", True, "Kiwi reveal unclear.", "Clarify ch1 s14.")
    qc_order = _install_qc_sequence(
        monkeypatch,
        {
            1: [
                qc.QcReport(
                    chapter=1, round=1, checker="claude:sonnet", seconds=0.4,
                    faults=(s2_fault, s14_fault), clean=(1, 3),
                ),
                qc.QcReport(
                    chapter=1, round=2, checker="claude:sonnet", seconds=0.4,
                    faults=(s14_fault,), clean=(1, 2, 3),
                ),
            ],
        },
    )

    with pytest.raises(SystemExit) as exc:
        make.main(["qc", str(film), "--chapter", "1", "--rounds", "1"])
    assert exc.value.code == 0
    out_lines = capsys.readouterr().out.splitlines()

    # Note 1 (s2) + Note 2 (s14) + one lint repair pass on s14.
    assert qc_order == [(1, 1), (1, 2)]
    first_prompts = [proc.prompts[0] for proc in started if proc.prompts]
    assert any("Clarify ch1 s2." in pr for pr in first_prompts)
    assert any("Clarify ch1 s14." in pr for pr in first_prompts)
    assert any("This is a repair of your last answer" in pr for pr in first_prompts)

    # Sentence 2 keeps Note 1's edit; sentence 14 (and every other line) is restored byte-for-byte.
    after_ch1_lines = (film / "ch1.txt").read_text(encoding="utf-8").splitlines(keepends=True)
    b2, b14 = orig_ch1_blocks[1], orig_ch1_blocks[13]
    assert after_ch1_lines[: b2.start_line] == orig_ch1_lines[: b2.start_line]
    assert after_ch1_lines[b2.end_line :] == orig_ch1_lines[b2.end_line :]
    assert after_ch1_lines[b14.start_line : b14.end_line] == orig_ch1_lines[b14.start_line : b14.end_line]
    assert "one by one, and that grows painful" in "".join(after_ch1_lines[b2.start_line : b2.end_line])

    polish_rows = [json.loads(ln) for ln in (film / "polish.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(polish_rows) == 2
    rep_row, round_row = polish_rows
    assert rep_row["kind"] == "lint_repair"
    assert rep_row["chapter"] == 1 and rep_row["round"] == 1
    assert rep_row["sentences_changed"] == [14] and rep_row["clean"] is False
    assert round_row["kind"] == "qc_round"
    assert round_row["kept"] is True and round_row["dropped"] == 1
    assert round_row["sentences_changed"] == [2]
    assert round_row["sure_before_n"] == 2 and round_row["sure_after_n"] == 1
    assert round_row["sure_before"] == [
        {"sentence": 2, "kind": "unshown", "says": "Slow way unclear."},
        {"sentence": 14, "kind": "mistimed", "says": "Kiwi reveal unclear."},
    ]
    assert round_row["sure_after"] == [
        {"sentence": 14, "kind": "mistimed", "says": "Kiwi reveal unclear."},
    ]

    assert any(
        re.fullmatch(r"qc: chapter 1 round 1 lint_repair: not clean, sentences changed: 14, \d+\.\d s", ln)
        for ln in out_lines
    ), out_lines
    assert re.fullmatch(
        r"qc: chapter 1 round 1: sure 2 -> 1, kept, sentences changed: 2, dropped: 1, \d+\.\d s",
        out_lines[-2],
    ), out_lines[-4:]
    assert (film / "faults.txt").read_text(encoding="utf-8").splitlines() == [
        "ch1 s14 30.0s mistimed sure: Kiwi reveal unclear."
    ]


def test_qc_round_lint_reject_skips_followup_qc(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Lint runs before follow-up QC: when a round's only note is dropped for uncleared lint, the
    chapter is restored byte-for-byte without paying for a follow-up QC run."""
    routes: dict[str, list[str]] = {
        "This is a repair of your last answer": [_CH1_STILL_BAD_LINT_S14],
        "Clarify ch1 s14.": [_CH1_BAD_LINT_S14],
    }
    started = _offline_env(monkeypatch, routes)
    film = _two_chapter_film(tmp_path)
    asyncio.run(make.render(film))
    _ = capsys.readouterr()

    ch1_txt_before = (film / "ch1.txt").read_bytes()
    ch1_mp4_before = (film / "ch1.mp4").read_bytes()
    s14_fault = qc.Fault(1, 14, 30.0, "mistimed", True, "Kiwi reveal unclear.", "Clarify ch1 s14.")
    qc_order = _install_qc_sequence(
        monkeypatch,
        {
            1: [
                qc.QcReport(chapter=1, round=1, checker="claude:sonnet", seconds=0.4, faults=(s14_fault,), clean=(1, 2)),
                qc.QcReport(chapter=1, round=2, checker="claude:sonnet", seconds=0.4, faults=(), clean=(1, 2)),
            ],
        },
    )

    with pytest.raises(SystemExit) as exc:
        make.main(["qc", str(film), "--chapter", "1", "--rounds", "1"])
    assert exc.value.code == 0
    out_lines = capsys.readouterr().out.splitlines()

    # Follow-up QC was never called because lint rejected the sole note first.
    assert qc_order == [(1, 1)]
    assert len(started) == 2
    assert (film / "ch1.txt").read_bytes() == ch1_txt_before
    assert (film / "ch1.mp4").read_bytes() == ch1_mp4_before

    polish_rows = [json.loads(ln) for ln in (film / "polish.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(polish_rows) == 2
    assert polish_rows[0]["kind"] == "lint_repair" and polish_rows[0]["clean"] is False
    assert polish_rows[1]["kind"] == "qc_round" and polish_rows[1]["kept"] is False
    assert polish_rows[1]["dropped"] == 1 and polish_rows[1]["sentences_changed"] == []
    assert polish_rows[1]["sure_before_n"] == 1 and polish_rows[1]["sure_after_n"] == 1
    assert re.fullmatch(
        r"qc: chapter 1 round 1: sure 1 -> 1, not kept, sentences changed: none, dropped: 1, \d+\.\d s",
        out_lines[-2],
    ), out_lines[-4:]
