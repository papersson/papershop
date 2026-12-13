"""Final stage: diverge with three page-one sketches, record a pick, and keep rewrites that improve the film.

Each language model is started in its own task folder and told to write only there (treatment,
plan, chapters, SVG diagrams, director notes); this module runs the tool's own `lint` and `render`
on what was written and sends their output back for repair turns. `sketch` builds a premise card,
chooses three distinct teaching spines, runs three model families in parallel, makes a frame sheet
per sketch, records a blind judge prediction, and writes a summary. `detail` records the user's
pick and note, loops until a rewrite fails to improve the film, no notes remain or the cap is reached,
and ends with a no-context teach-back report. `note` records a note from Patrik, rewrites from the
latest cut, and runs the same director loop. `resume` continues a stopped detail or note.
All three take independent `--writer` and `--director` options (both default to gpt). The pick
supplies the spine. Terminal family and file errors end the command with one line on stderr.

`sketch` steps:
1. Keep or write `DIR/premise.md` (via `premise-work/`) and `DIR/spines.md` (via `spines-work/`).
2. Run slots `a`, `b`, `c` in parallel in `sketch-<slot>/` (keep rendered slots with their
   existing record; archive incomplete ones under `DIR/.failed/`).
3. Lint and render each film (up to 3 staging/render repairs, then up to 1 rollback-safe lint
   repair backed up under `DIR/.keep/` outside the model's folder).
4. Build `sheet-<slot>.png`, run the blind judge in `DIR/judging/` -> `DIR/prediction.md`, write
   `DIR/sketches.md`, and report rendered films plus any missing outputs.

`detail` steps:
1. Refuse a nonempty `DIR/final/` and suggest `film resume DIR`. An empty folder is reusable.
2. Append any note verbatim with the UTC date to `DIR/his-notes.md` before recording the pick,
   writer and prediction match in `DIR/pick.md`. Indent note continuations in the pick record.
3. Rebuild the pick's sheet and loop from `DIR/final/round1/`: copy `previous/`, `premise.md`,
   `reference/` (`TASTE.md`, `GLOSSARY.md`, `DESIGN.md`, examples) and any `his-notes.md` before
   running the director. Rewrites answering Patrik go straight to review. For director-only
   rewrites, watching directors compare the writer's snapshot with the rewrite in both orders
   using one staged pair in fresh temporary folders. Check the source before voting, save both
   verdicts, film digests and the decision atomically, then verify the winner before publication.
   Keep the source and skip notes unless the rewrite wins twice. Claude reviews sheets only.
   Parse `notes.md` strictly and stop on `Notes: 0` or at the writer-round cap (default 3,
   leaving unanswered notes in that round's folder).
   Otherwise run the selected writer, lint, render, build `sheet.png`, and record each round in
   `DIR/final/rounds.md`. After the sheet attempt and history append, atomically mark a rendered
   writer round in `roundN/rendered.txt` with its duration (or `unknown`) and UTC time.
4. Write the final cut path to `DIR/final/final.txt` and run no-context teach-back in
   `DIR/final/teach-back/` (`film.mp4` only). A nonempty regular `retelling.txt` produces
   `teach-back.md` naming the published film.

`note` steps:
1. Require a published, nonempty film. Refuse before writing if a note is pending or a newer
   marked round awaits publication. Run `film resume DIR` first in either case.
2. Save the text, a fresh random id, UTC date and prior history length in `final/pending-note.md`
   before appending the dated text verbatim to `DIR/his-notes.md`. Remove the pending file only
   after syncing the render marker containing that id and the marker's directory.
3. Run the selected writer in the next `DIR/final/roundN/` (with `his-notes.md` copied in) from the
   cut named in `final.txt`, lint, render, build `sheet.png`, and record the round in
   `DIR/final/rounds.md`.
4. Run the director loop above on that cut (passing all `his-notes.md`, oldest first, to both
   director and writer in every later round; `--rounds`, default 3, caps all writer rounds in the
   command, counting step 3 as the first), update `DIR/final/final.txt` and `teach-back.md`.

`resume` steps:
1. Require `final/`, `premise.md`, the last pick in `pick.md`, and a positive round cap.
2. Consider round1 through round999999 without leading zeros. Choose the highest round with
   a complete comparison decision, even without a render marker, or a valid `rendered.txt`
   and a readable, nonempty regular `film/film.mp4`. Skip a rejected rewrite whose
   `comparison.txt` names the current publication. Verify the films and restore any missing stop row. Repeat both
   calls only with the writer's snapshot and `previous/source.txt`. Keep a newer cut in
   `final.txt`. Stop on inspection errors or a missing or empty marked note cut.
   Refuse an unpublished run with round videos but no markers, or a last failed Patrik
   row without a pending note. Otherwise the fallback is the picked sketch.
3. With no pending note, if this cut is published, retry only a missing or mismatched
   teach-back or one without a nonempty retelling. Otherwise there is nothing to resume.
4. If the selected marker carries the pending id, clear it and continue with the director.
   Otherwise restore a missing last history entry before applying the pending note. Archive
   higher rounds under `.failed/` before reusing them. Only new rewrites count toward the
   `--rounds` cap. Publish and run teach-back as in `detail`.

Before changes, detail, note and resume check run files and directories for links and wrong
types. Pick, history and round appends replace whole files atomically. Each replacement syncs
the file and its parent directory. Sheet failures are nonfatal. Model failures during repairs
belong to the writer. Failed turns identify the command, round (0 for a sketch), role, family, reason and log.

DIR layout: `premise.md`, `premise-work/`, `spines.md`, `spines-work/`, `sketches.md`,
`prediction.md`, `pick.md`, `his-notes.md`, `sketch-{a,b,c}/`, `sheet-{a,b,c}.png`, `judging/`,
`.failed/`, `.keep/`, `final/final.txt`, `final/rounds.md`, `final/roundN/`, `final/teach-back/`,
`final/teach-back.md`, `final/pending-note.md`, `final/roundN/rendered.txt`, `final/roundN/comparison.txt`.
"""
from __future__ import annotations

import argparse
import filecmp
import re
import secrets
import shutil
import stat
import sys
import tempfile
from collections.abc import Callable, Generator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from film.final_io import (
    EARLY_SPINE_NOTE, PACKAGE_ROOT, SLOTS, Comparison, PremiseCard, SketchResult,
    active_render, append_his_note, append_round_record, atomic_write_text, check_path, check_run, check_sketch,
    clear_or_archive, comparison_choice, comparison_source, copy_reference, copy_regular_file,
    copy_tree, film_digest, film_seconds, is_real_dir, is_real_file, make_sheet, newest_cut, one_line,
    numbered_notes, parse_comparison, parse_spines, prepare_film_dir, read_final_cut, read_his_notes, read_last_pick,
    read_premise, read_utf8, readable_video, record_pick, remove_path, restore_rollback,
    run_proc, save_rollback, say, sketch_section, tool, words, write_final_cut, write_premise, write_summary,
)

PROMPTS = Path(__file__).resolve().parent / "prompts"
# Only incremental/fixtures/figure has a full film folder with an SVG; loan adds a second film
# folder, and tests/fixtures/figures supplies standalone SVG figures.
EXAMPLE_FOLDERS = (
    PACKAGE_ROOT / "incremental" / "fixtures" / "figure",
    PACKAGE_ROOT / "tests" / "fixtures" / "loan",
)
TIMEOUT = 40 * 60
REPAIRS = 3
LINT_REPAIRS = 1
DEFAULT_ROUNDS = 3  # 12 Dec: Patrik slightly preferred the round-3 cut to round 7 (taste pair p124)
DEFAULT_DIRECTOR = "gpt"
DEFAULT_WRITER = "gpt"
DEFAULT_FAMILIES: tuple[str, str, str] = ("gemini", "claude", "gpt")


class FamilyFailed(RuntimeError):
    """Raised when a language-model turn fails or misses required output."""

    def __init__(self, name: str, why: str) -> None:
        self.name = name
        self.why = why
        self.message = f"film: {name} failed: {why}"
        super().__init__(f"{name}: {why}")


@dataclass(frozen=True)
class Family:
    """One language-model CLI family started in a task folder and told to write only there."""
    name: str
    command: Callable[[str, Path, Sequence[Path]], list[str]]
    stdin: bool
    can_watch: bool = False
    postscript: str = ""
    watch_postscript: str = ""


def _gemini_cmd(prompt: str, folder: Path, videos: Sequence[Path] = ()) -> list[str]:
    """Build `agy` CLI args started in `folder` (`agy` has no flag that confines it)."""
    del videos  # agy reads the path from the prompt.
    # Started in folder and told to write only there; agy has no flag that confines reads or
    # writes. None of the family commands is a hard read boundary.
    return [
        "agy", "-p", prompt, "--model", "gemini-4-neon-high", "--print-timeout", "0",
        "--disable-slash-commands", "--add-dir", str(folder),
    ]


def _claude_cmd(prompt: str, folder: Path, videos: Sequence[Path] = ()) -> list[str]:
    """Build `claude` CLI args: file tools pre-approved, shell and web tools refused."""
    # Started in folder and told to write only there; Read/Write/Edit/Glob/Grep are pre-approved
    # and Bash/WebSearch/WebFetch/Task refused. Not a hard read boundary.
    del folder, videos
    return [
        "claude", "-p", prompt, "--model", "opus", "--permission-mode", "acceptEdits",
        "--allowedTools", "Read,Write,Edit,Glob,Grep",
        "--disallowedTools", "Bash,WebSearch,WebFetch,Task",
    ]


def _gpt_cmd(prompt: str, folder: Path, videos: Sequence[Path] = ()) -> list[str]:
    """Build `codex` CLI args: prompt on stdin, sandbox allows writes only in `folder`."""
    # Started in folder and told to write only there; workspace-write allows writes only in
    # folder. Not a hard read boundary.
    del prompt
    attachments = []
    for video in videos:
        try:
            relative = str(video.resolve().relative_to(folder.resolve()))
        except ValueError:
            raise SystemExit("gpt: video must be inside the task folder") from None
        if "," in relative:
            raise SystemExit("gpt: relative video path contains a comma")
        # Codex consumes multiple -i values until the next flag, including a lone "-".
        attachments += ["-i", f"./{relative}" if relative.startswith("-") else relative]
    return [
        "codex", "exec", "--skip-git-repo-check", "--ephemeral", "-s", "workspace-write",
        "-c", "notify=[]", "-c", 'approval_policy="never"',
        "-m", "gpt-6.3-astra", *attachments, "-C", str(folder), "-",
    ]


# codex reads and writes files through its shell, so "no shell commands" would stop it cold.
GPT_FILE_ACCESS = (
    "\n\nFor you only: you have no separate file tools, so use your shell to read and write "
    "files inside your folder (cat, ls, apply_patch and the like). "
)
GPT_POSTSCRIPT = GPT_FILE_ACCESS + (
    "Run nothing else: no film tool, no network, nothing outside your folder."
)


FAMILIES: dict[str, Family] = {
    "gemini": Family("gemini", _gemini_cmd, stdin=False, can_watch=True),
    "claude": Family("claude", _claude_cmd, stdin=False, can_watch=False),
    "gpt": Family(
        "gpt", _gpt_cmd, stdin=True, can_watch=True, postscript=GPT_POSTSCRIPT,
        watch_postscript=GPT_FILE_ACCESS + (
            "Use your video viewing tool as instructed. You may also run ffprobe and ffmpeg "
            "read-only on attached films to measure them. Run nothing else."
        ),
    ),
}


def _family(name: str) -> Family:
    """Return the configured family for `name`, raising ValueError if unknown."""
    if name not in FAMILIES:
        raise ValueError(f"unknown family {name!r} (valid: {', '.join(FAMILIES)})")
    return FAMILIES[name]


def write(family: Family, prompt: str, folder: Path, *, videos: Sequence[Path] = ()) -> None:
    """Run `family` inside `folder`, appending stdout/stderr to `<folder>/<family>.log`."""
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    prompt += family.watch_postscript if videos else family.postscript
    argv = family.command(prompt, folder, videos)
    for video in videos:
        if not is_real_file(video) or not video.stat().st_size:
            raise SystemExit(f"{family.name}: missing or invalid film {video}")
    stdin_text = prompt if family.stdin else None
    log = folder / f"{family.name}.log"
    try:
        offset = 0
        with suppress(FileNotFoundError):
            offset = log.stat().st_size
        code, _, _, timed_out = run_proc(
            argv, TIMEOUT, cwd=folder, stdin_text=stdin_text,
            log_path=log,
        )
    except (OSError, ValueError) as exc:
        if isinstance(exc, FileNotFoundError):
            why = f"program not found: {argv[0]}"
        else:
            why = str(exc)
        raise FamilyFailed(family.name, why) from None
    if timed_out:
        raise FamilyFailed(family.name, f"timed out after {TIMEOUT} s")
    if code != 0:
        why = f"exited with status {code}"
        if is_real_file(log):
            with suppress(OSError):
                with log.open("rb") as stream:
                    stream.seek(offset)
                    tail = stream.read().decode("utf-8", errors="replace").rstrip()
                if tail:
                    why += f": {tail.splitlines()[-1].strip()[:200]}"
        raise FamilyFailed(family.name, why)


def _prompt(name: str, **fields: str) -> str:
    """Load `prompts/<name>.md` and fill `{placeholder}` fields."""
    text = read_utf8(PROMPTS / f"{name}.md")
    return re.sub(r"\{[a-z_]+\}", lambda m: fields.get(m.group(0)[1:-1], m.group(0)), text)


def _example_paths(subject: str) -> list[Path]:
    """Return off-topic folders from `EXAMPLE_FOLDERS`, skipping shared 4+-letter title words."""
    sub_words = words(subject)
    kept: list[Path] = []
    for folder in EXAMPLE_FOLDERS:
        plan = folder / "plan.txt"
        if not is_real_dir(folder) or not is_real_file(plan):
            continue
        lines = plan.read_text(encoding="utf-8", errors="replace").splitlines()
        title_words = words(lines[0]) if lines else set()
        if not (sub_words & title_words):
            kept.append(folder)
    return kept


def ensure_premise(out_dir: Path, request: str, audience: str, minutes: float) -> PremiseCard:
    """Keep `premise.md`, or ask Claude in fresh `premise-work/` and move the result to `DIR`."""
    path = out_dir / "premise.md"
    if is_real_file(path):
        say("sketch: premise card kept")
        return read_premise(path)
    work = out_dir / "premise-work"
    clear_or_archive(out_dir, work, "premise-work")
    work.mkdir(parents=True, exist_ok=True)
    length = f"{minutes:g} minute" if minutes == 1.0 else f"{minutes:g} minutes"
    tk = work / "takeaway.txt"
    msg = _prompt("premise", subject=request, audience=audience, length=length, output=tk.name)
    write(_family("claude"), msg, work)
    takeaway = " ".join(tk.read_text(encoding="utf-8").split()) if is_real_file(tk) else ""
    if not takeaway:
        raise SystemExit("sketch: language model did not write a takeaway for the premise card")
    card = PremiseCard(request.strip(), audience.strip(), takeaway, length, "nothing", "none")
    staged = work / "premise.md"
    write_premise(staged, card)
    remove_path(path)
    shutil.move(str(staged), str(path))
    say("sketch: premise card written")
    return card


def ensure_spines(out_dir: Path, premise_text: str) -> dict[str, str]:
    """Keep `spines.md`, or ask Claude in fresh `spines-work/` (with `premise.md`) and move it."""
    path = out_dir / "spines.md"
    if is_real_file(path):
        try:
            spines = parse_spines(path.read_text(encoding="utf-8"))
        except ValueError as err:
            raise SystemExit(f"sketch: {path} did not parse: {err}") from None
        say("sketch: spines kept")
        return spines
    work = out_dir / "spines-work"
    clear_or_archive(out_dir, work, "spines-work")
    work.mkdir(parents=True, exist_ok=True)
    if not copy_regular_file(out_dir / "premise.md", work / "premise.md"):
        (work / "premise.md").write_text(premise_text + "\n", encoding="utf-8")
    work_spines = work / "spines.md"
    base = _prompt("spines", premise=premise_text, output=work_spines.name)
    last_err = "spines.md was not written"
    for attempt in range(2):
        if attempt == 0:
            msg = base
        else:
            msg = (
                f"{base}\n\nYour previous `{work_spines.name}` did not parse ({last_err}). "
                "Rewrite it with `## Chosen` followed by `a: ...`, `b: ...`, `c: ...`."
            )
        write(_family("claude"), msg, work)
        if is_real_file(work_spines):
            try:
                spines = parse_spines(work_spines.read_text(encoding="utf-8"))
                remove_path(path)
                shutil.move(str(work_spines), str(path))
                say("sketch: spines chosen")
                return spines
            except ValueError as err:
                last_err = str(err)
        elif work_spines.is_symlink():
            work_spines.unlink()
            last_err = "spines.md was a symlink"
    raise SystemExit(f"sketch: {path} did not parse after repair: {last_err}")


def _check_and_render(film_dir: Path, card: PremiseCard) -> tuple[int, str, bool, str]:
    """Run local-voice lint and (if stageable) render; return (lint_code, lint_text, ok, err)."""
    if not is_real_dir(film_dir):
        return 2, "", False, "film folder is missing or is a symlink"
    prepare_film_dir(film_dir, card)
    lint_code, lint_text = tool("lint", film_dir)
    if lint_code not in (0, 1):
        return lint_code, lint_text, False, lint_text or f"film lint exited with status {lint_code}"
    if not is_real_dir(film_dir):
        return 2, "", False, "film folder is missing or is a symlink"
    prepare_film_dir(film_dir, card)
    render_code, render_text = tool("render", film_dir)
    if render_code == 0 and readable_video(film_dir):
        return lint_code, lint_text, True, ""
    if render_code == 0:
        return lint_code, lint_text, False, f"missing or empty {film_dir / 'film.mp4'}"
    err = render_text.strip() or f"film render exited with status {render_code}"
    return lint_code, lint_text, False, err


def _lint_and_render(
    work_dir: Path, family: Family, card: PremiseCard, spine: str,
    *, keep_dir: Path | None = None, require_repair: bool = False,
) -> tuple[Path | None, int, str]:
    """Lint and render `work_dir/film`, backing up film and treatment outside `work_dir`."""
    film_dir = work_dir / "film"
    repairs = 0
    lint_code, lint_text, ok, err = _check_and_render(film_dir, card)
    while not ok and repairs < REPAIRS:
        repairs += 1
        msg = _prompt(
            "repair", folder=str(work_dir), film_folder=str(film_dir), spine=spine, findings=err
        )
        write(family, msg, work_dir)
        lint_code, lint_text, ok, err = _check_and_render(film_dir, card)
    if not ok:
        return None, repairs, err
    backup = keep_dir if keep_dir is not None else work_dir.parent / ".keep" / work_dir.name
    for _ in range(LINT_REPAIRS):
        if lint_code == 0:
            break
        save_rollback(work_dir, backup)
        repairs += 1
        findings = lint_text or f"film lint exited with status {lint_code}"
        msg = _prompt(
            "repair", folder=str(work_dir), film_folder=str(film_dir),
            spine=spine, findings=findings,
        )
        new_ok = False
        try:
            write(family, msg, work_dir)
            if is_real_dir(film_dir):
                new_code, new_text, new_ok, _ = _check_and_render(film_dir, card)
                if new_ok:
                    lint_code = new_code
                    lint_text = new_text
        except FamilyFailed:
            if require_repair:
                restore_rollback(work_dir, backup)
                raise
            new_ok = False
        if not new_ok:
            restore_rollback(work_dir, backup)
            break
    lint_path = work_dir / "lint.txt"
    remove_path(lint_path)
    if lint_code != 0 and lint_text:
        lint_path.write_text(lint_text + "\n", encoding="utf-8")
    return film_dir / "film.mp4", repairs, ""


def _run_sketch(
    out_dir: Path, slot: str, spines: dict[str, str], family_order: Sequence[str],
    card: PremiseCard, premise_text: str, minutes: float, examples: Sequence[Path],
) -> SketchResult:
    """Keep an existing rendered sketch or write one in `sketch-<slot>/` with fallback."""
    sdir = out_dir / f"sketch-{slot}"
    vid = sdir / "film" / "film.mp4"
    if is_real_dir(sdir) and readable_video(vid.parent):
        rec_fam, rec_spine = sketch_section(out_dir, slot, FAMILIES)
        fam = rec_fam if rec_fam is not None else "unknown"
        if rec_spine and rec_spine != spines[slot]:
            say(f"sketch: {slot} kept (written for an earlier spine)")
            used_spine = f"{rec_spine}{EARLY_SPINE_NOTE}"
        else:
            say(f"sketch: {slot} kept")
            used_spine = rec_spine if rec_spine else spines[slot]
        return SketchResult(slot, used_spine, fam, vid, film_seconds(vid.parent), 0, ())
    clear_or_archive(out_dir, sdir, f"sketch-{slot}")
    others = "\n".join(f"- {s}: {spines[s]}" for s in SLOTS if s != slot)
    failures: list[str] = []
    for fam_name in family_order:
        sdir.mkdir(parents=True, exist_ok=True)
        docs_md, ex_md = copy_reference(sdir, card.subject, examples)
        family = _family(fam_name)
        msg = _prompt(
            "sketch", premise=premise_text, spine=spines[slot], other_spines=others,
            minutes=f"{minutes:g}", folder=str(sdir), film_folder=str(sdir / "film"),
            docs=docs_md, examples=ex_md, extra="",
        )
        video: Path | None = None
        repairs = 0
        err = ""
        try:
            write(family, msg, sdir)
            if not is_real_file(sdir / "treatment.md"):
                raise FamilyFailed(fam_name, "did not write treatment.md")
            keep_dir = out_dir / ".keep" / sdir.name
            video, repairs, err = _lint_and_render(
                sdir, family, card, spines[slot], keep_dir=keep_dir
            )
        except FamilyFailed as exc:
            err = exc.why
        if video is not None and is_real_dir(sdir / "film") and is_real_file(video):
            say(f"sketch: {slot} rendered by {fam_name} ({repairs} repair turn(s))")
            secs = film_seconds(sdir / "film")
            return SketchResult(slot, spines[slot], fam_name, video, secs, repairs, tuple(failures))
        first_err = err.splitlines()[0] if err else "no film rendered"
        failures.append(f"{fam_name}: {first_err}")
        say(f"sketch: {slot} failed on {fam_name}; trying next family")
        clear_or_archive(out_dir, sdir, f"sketch-{slot}")
    return SketchResult(slot, spines[slot], None, None, None, 0, tuple(failures))


def _run_judge(
    out_dir: Path, premise_text: str, rendered: Sequence[SketchResult]
) -> tuple[bool, str]:
    """Run the blind judge in fresh `DIR/judging/` and move `prediction.md` to `DIR`."""
    jdir = out_dir / "judging"
    clear_or_archive(out_dir, jdir, "judging")
    jdir.mkdir(parents=True, exist_ok=True)
    copy_regular_file(out_dir / "premise.md", jdir / "premise.md")
    copy_regular_file(PACKAGE_ROOT / "TASTE.md", jdir / "TASTE.md")
    lines: list[str] = []
    for res in rendered:
        if res.film is not None and copy_regular_file(res.film, jdir / f"{res.slot}.mp4"):
            lines.append(f"- {res.slot}: {res.slot}.mp4")
    msg = _prompt(
        "judge", premise=premise_text, taste="TASTE.md",
        films="\n".join(lines), output="prediction.md",
    )
    try:
        write(_family("gemini"), msg, jdir)
    except FamilyFailed as exc:
        return False, str(exc)
    pred_src = jdir / "prediction.md"
    if not is_real_file(pred_src) or not pred_src.read_text(encoding="utf-8").strip():
        return False, "judge did not write prediction.md"
    pred_dst = out_dir / "prediction.md"
    clear_or_archive(out_dir, pred_dst, "prediction")
    shutil.move(str(pred_src), str(pred_dst))
    say("sketch: prediction written")
    return True, ""


def sketch(
    request: str, audience: str, minutes: float, out_dir: Path,
    families: Sequence[str] = DEFAULT_FAMILIES,
) -> int:
    """Write premise card, spines, three parallel sketches, sheets, prediction, summary."""
    chosen = list(dict.fromkeys(families))
    unknown = [f for f in chosen if f not in FAMILIES]
    if not chosen or unknown:
        bad = ", ".join(unknown) if unknown else "(empty)"
        raise SystemExit(f"film: unknown family {bad} (valid: {', '.join(FAMILIES)})")
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    card = ensure_premise(out_dir, request, audience, minutes)
    premise_text = read_utf8(out_dir / "premise.md").strip()
    spines = ensure_spines(out_dir, premise_text)
    examples = _example_paths(card.subject)
    say("sketch: writing sketches a, b, c in parallel")
    with ThreadPoolExecutor(max_workers=len(SLOTS)) as pool:
        futs: list[Future[SketchResult]] = []
        for idx, slot in enumerate(SLOTS):
            order = [chosen[(idx + k) % len(chosen)] for k in range(len(chosen))]
            futs.append(pool.submit(
                _run_sketch, out_dir, slot, spines, order, card, premise_text, minutes, examples
            ))
        results = [fut.result() for fut in futs]
    sheet_ok: dict[str, bool] = {}
    for r in results:
        sheet_path = out_dir / f"sheet-{r.slot}.png"
        if r.film is not None:
            sheet_ok[r.slot] = _try_sheet(r.film.parent, sheet_path)
        else:
            remove_path(sheet_path)
            sheet_ok[r.slot] = False
    missing_sheets = [r.slot for r in results if r.film is not None and not sheet_ok[r.slot]]
    rendered = [r for r in results if r.film is not None]
    if rendered and not missing_sheets:
        say("sketch: frame sheets written")
    if rendered:
        pred_ok, pred_err = _run_judge(out_dir, premise_text, rendered)
    else:
        pred_ok = False
        pred_err = "no rendered sketches to judge"
    write_summary(out_dir, results)
    say("sketch: summary written")
    for r in results:
        if r.film is not None:
            say(f"sketch-{r.slot}: {r.film}")
        else:
            say(f"sketch-{r.slot}: could not be made ({'; '.join(r.failures)})")
    for slot in missing_sheets:
        say(f"sheet-{slot}: could not be made")
    if not pred_ok:
        say(f"prediction: could not be made ({pred_err})")
    all_ok = (
        len(rendered) == len(SLOTS)
        and all(sheet_ok.get(s, False) for s in SLOTS)
        and pred_ok
    )
    return 0 if all_ok else 1


def _utc_stamp(now: str | None) -> str:
    """Return `now` when supplied (tests), else current UTC time in ISO-8601 format."""
    if now is not None:
        return now
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_date(now: str | None) -> str:
    """Return the UTC `YYYY-MM-DD` date from `now` or the system clock."""
    if now is not None and re.match(r"^\d{4}-\d{2}-\d{2}", now) is not None:
        return now[:10]
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _pick_spine(out_dir: Path, pick: str) -> str:
    """Keep the picked sketch's spine independently of the current writer."""
    _, spine = sketch_section(out_dir, pick, FAMILIES)
    if not spine and is_real_file(out_dir / "spines.md"):
        try:
            spine = parse_spines(read_utf8(out_dir / "spines.md"))[pick]
        except ValueError:
            pass
    return spine


def _stage_round_dir(
    rdir: Path, prev_film: Path, prev_sheet: Path | None,
    premise_path: Path, card: PremiseCard, examples: Sequence[Path],
) -> tuple[str, str]:
    """Prepare `roundN/` with `previous/`, `premise.md`, and `reference/` before any model runs."""
    rdir.mkdir(exist_ok=True)
    if not is_real_dir(rdir) or any(rdir.iterdir()):
        raise SystemExit(f"film: occupied round {rdir}")
    prev_dir = rdir / "previous"
    copy_tree(prev_film, prev_dir / "film", include_video=True)
    (prev_dir / "source.txt").write_text(prev_film.parent.name + "\n", encoding="utf-8")
    if prev_sheet is not None:
        copy_regular_file(prev_sheet, prev_dir / "sheet.png")
    copy_regular_file(premise_path, rdir / "premise.md")
    return copy_reference(rdir, card.subject, examples)


def _director_writer_extra(round_num: int, notes_text: str, his_notes: str) -> str:
    """Build the writer instructions for a director-notes rewrite round."""
    his_block = (
        "\nPatrik's notes (highest priority, oldest first — never undo any of these):\n"
        f"{his_notes}\n"
        if his_notes
        else ""
    )
    return (
        f"\n## Detail round {round_num}: rewrite from director notes\n\n"
        "Write a new `treatment.md` and a whole new `film/` in this folder — "
        "rewrite whole chapters and diagrams, not a patch.\n"
        "- Previous film folder: previous/film\n- Previous frame sheet: previous/sheet.png\n"
        f"{his_block}\n"
        f"Director notes:\n{notes_text}\n"
    )


def _his_note_writer_extra(round_num: int, newest_note: str, all_his_notes: str) -> str:
    """Build the writer instructions for a `film note` rewrite round."""
    quoted = "\n".join(f"> {ln}" if ln else ">" for ln in newest_note.splitlines())
    return (
        f"\n## Round {round_num}: rewrite from Patrik's note\n\n"
        "Patrik, who this film is for, watched the previous cut (previous/film, "
        "frame sheet previous/sheet.png) and wrote, in his words:\n\n"
        f"{quoted}\n\n"
        "All of Patrik's notes so far (oldest first, also in his-notes.md — "
        "never undo an earlier note):\n\n"
        f"{all_his_notes}\n\n"
        "What to do:\n"
        "- Fix the moment he named.\n"
        "- Bring the rest of the film in line with what the note says about how he sees films.\n"
        "- Keep what his notes do not touch: the spine and what already works.\n\n"
        "Write a new `treatment.md` and a whole new `film/` in this folder — "
        "rewrite whole chapters and diagrams, not a patch.\n"
    )


@contextmanager
def _turn(
    label: str, number: int, role: str, family: Family, folder: Path,
    *, whose: str = "director", count: int = 0, now: str | None = None, outcome: str | None = None,
    log_folder: Callable[[], Path] | None = None,
) -> Generator[None, None, None]:
    """Record a failed round and identify the specific turn even for a shared family."""
    try:
        yield
    except (FamilyFailed, OSError, ValueError, SystemExit) as exc:
        if role == "render" and isinstance(exc, FamilyFailed):
            role = "writer"
        log = (log_folder() if log_folder else folder) / f"{family.name}.log"
        if role == "render":
            log = folder / "render.log"
        reason = one_line(str(exc))
        if isinstance(exc, FamilyFailed):
            reason = (exc.why.splitlines() or ["unknown error"])[0]
        message = f"film: {label} round {number} {role} ({family.name}) failed: {reason}; log {log}"
        if role == "compare" and not is_real_file(log):
            message += " (unavailable)"
        if role != "teach-back":
            try:
                append_round_record(
                    folder.parent, number, whose, count, None, _utc_stamp(now),
                    outcome=outcome or f"{role} failed",
                )
            except (OSError, ValueError, SystemExit) as row_error:
                message += f"; cannot write failure row to {folder.parent / 'rounds.md'}: {row_error}"
        if isinstance(exc, FamilyFailed):
            exc.message = message
            raise
        raise SystemExit(message) from None


def _try_sheet(film: Path, path: Path) -> bool:
    try:
        return make_sheet(film, path)
    except Exception as exc:
        say(f"sheet: {path}: {exc}")
        return False


def _record_success(
    label: str, final_dir: Path, number: int, whose: str, count: int, seconds: float | None, stamp: str,
    *, outcome: str | None = None,
) -> None:
    try:
        append_round_record(final_dir, number, whose, count, seconds, stamp, outcome=outcome)
    except OSError as exc:
        raise OSError(
            f"{label} round {number} succeeded but cannot write {one_line(str(final_dir / 'rounds.md'))}: {exc}"
        ) from None


def _run_writer(
    out_dir: Path, rdir: Path, round_num: int, card: PremiseCard, spine: str, writer: Family,
    docs_md: str, ex_md: str, other_spines: str, extra: str, label: str,
    *, whose: str, note_count: int, now: str | None, note_id: str | None = None,
) -> tuple[Path, Path | None]:
    """Run the writer, lint/render, sheet, and `rounds.md` entry for one `final/roundN/` cut."""
    final_dir = out_dir / "final"
    premise_text = read_utf8(out_dir / "premise.md").strip()
    len_match = re.search(r"\d+(?:\.\d+)?", card.length)
    mins = str(len_match.group(0)) if len_match is not None else "2"
    w_msg = _prompt(
        "sketch", premise=premise_text, spine=spine, other_spines=other_spines, minutes=mins,
        folder=str(rdir), film_folder=str(rdir / "film"), docs=docs_md, examples=ex_md,
        extra=extra,
    )
    with _turn(label, round_num, "writer", writer, rdir, whose=whose, count=note_count, now=now):
        write(writer, w_msg, rdir)
        has_tr = is_real_file(rdir / "treatment.md")
        has_plan = is_real_dir(rdir / "film") and is_real_file(rdir / "film" / "plan.txt")
        if not has_tr or not has_plan:
            raise SystemExit("missing treatment.md or film/plan.txt")
    keep_dir = out_dir / ".keep" / f"final-round{round_num}"
    with _turn(label, round_num, "render", writer, rdir, whose=whose, count=note_count, now=now):
        video, repairs, err = _lint_and_render(
            rdir, writer, card, spine, keep_dir=keep_dir, require_repair=True,
        )
        if video is None or not readable_video(rdir / "film"):
            error = err.rstrip() or "missing output"
            reason = f"did not render a film ({error.splitlines()[-1].strip()})"
            try:
                atomic_write_text(rdir / "render.log", error + "\n")
            except OSError as exc:
                raise SystemExit(f"{reason}; cannot write {rdir / 'render.log'}: {exc}") from None
            raise SystemExit(reason)
    sheet_path = rdir / "sheet.png"
    sheet_made = _try_sheet(rdir / "film", sheet_path)
    if not sheet_made:
        say(f"{label}: round {round_num} sheet could not be made")
    seconds = film_seconds(rdir / "film")
    stamp = _utc_stamp(now)
    _record_success(label, final_dir, round_num, whose, note_count, seconds, stamp)
    duration = f"{seconds:.1f} s" if seconds is not None else "unknown"
    identity = f" note:{note_id}" if note_id is not None else ""
    marker = rdir / "rendered.txt"
    try:
        atomic_write_text(marker, f"{duration} {stamp}{identity}\n")
    except OSError as exc:
        raise OSError(f"{label} round {round_num} cannot write {one_line(str(marker))}: {exc}") from None
    say(f"{label}: round {round_num} rendered ({repairs} repair turn(s))")
    return rdir / "film", (sheet_path if sheet_made else None)


def _snapshot(film: Path) -> tuple[Path, Path]:
    """Get both the cut to compare and its original publication path before voting."""
    previous = film.parent / "previous"
    source = previous / "film"
    if not check_path(previous, directory=True) or not readable_video(source):
        raise SystemExit(f"film: missing or invalid snapshot {source / 'film.mp4'}")
    return source, comparison_source(film.parent)


def _check_source(snapshot: Path, source: Path) -> None:
    """Compare the staged bytes with the original before spending a vote."""
    if (not check_path(source.parent, directory=True) or not readable_video(source)
            or not filecmp.cmp(source / "film.mp4", snapshot, shallow=False)):
        raise SystemExit(f"film: cannot match {source} to {snapshot}")


def _comparison_vote(
    director: Family, prompt: str, sources: tuple[Path, Path], saved: Path,
) -> str:
    """Expose just the two films in a fresh task folder, then save the log and verdict."""
    saved.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        task = Path(tmp).resolve()
        if task.is_relative_to(saved.parents[2]):
            raise SystemExit("comparison needs a temporary directory outside the run")
        videos = [task / "cut-1.mp4", task / "cut-2.mp4"]
        for src, dst in zip(sources, videos, strict=True):
            dst.hardlink_to(src)
        try:
            write(director, prompt, task, videos=videos)
        finally:
            log = f"{director.name}.log"
            with suppress(OSError):
                copy_regular_file(task / log, saved / log)
        answer = saved / "compare.md"
        if not copy_regular_file(task / "compare.md", answer):
            raise SystemExit(f"director did not write {answer}")
    try:
        return parse_comparison(read_utf8(answer))
    except ValueError as exc:
        raise SystemExit(f"malformed {answer}: {exc}") from None


def _compare(
    rdir: Path, earlier: tuple[Path, Path], premise: str, director: Family, label: str, number: int, now: str | None,
) -> int:
    """Compare the writer's snapshot and rewrite in separate, anonymous task folders."""
    snapshot, source = earlier
    writer_round = snapshot.parent.parent
    saved = rdir / "pair-a"
    with (
        _turn(label, number, "compare", director, rdir, now=now, log_folder=lambda: saved),
        tempfile.TemporaryDirectory() as tmp,
    ):
        # Each task gets fresh names for the same two private copies.
        first, second = Path(tmp) / "a", Path(tmp) / "b"
        for src, dst in ((snapshot / "film.mp4", first), (rdir / "previous/film/film.mp4", second)):
            if not is_real_file(src):
                raise SystemExit(f"missing or invalid film {src}")
            shutil.copyfile(src, dst)
        _check_source(first, source)
        before, after = film_digest(first), film_digest(second)
        prompt = _prompt("compare", premise=premise)
        votes = []
        for name, sources in (("pair-a", (first, second)), ("pair-b", (second, first))):
            saved = rdir / name
            votes.append(_comparison_vote(director, prompt, sources, saved))
            if film_digest(first) != before or film_digest(second) != after:
                raise SystemExit("staged films changed during comparison")
        wins = (votes[0] == "2") + (votes[1] == "1")
        choice = writer_round.name if wins == 2 else source.parent.name
        record = writer_round / "comparison.txt"
        text = (
            f"Better: {votes[0]}\nBetter: {votes[1]}\n"
            f"Source SHA256: {before}\nRewrite SHA256: {after}\nKeep: {choice}\n"
        )
        try:
            atomic_write_text(record, text)
            if read_utf8(record) != text:
                raise OSError("decision changed during save")
        except OSError as exc:
            raise OSError(f"cannot save comparison in {record}: {exc}") from None
        return wins


def _record_stop(label: str, final_dir: Path, number: int, wins: int, now: str | None) -> str:
    outcome = f"not better ({wins} of 2)"
    path = final_dir / "rounds.md"
    prefix = f"| {number} | director | 0 | {outcome} |"
    rows = read_utf8(path).splitlines() if check_path(path) else []
    if not any(row.startswith(prefix) and row.endswith(" |") for row in rows):
        _record_success(label, final_dir, number, "director", 0, None, _utc_stamp(now), outcome=outcome)
    return outcome


def _run_director_loop(
    out_dir: Path, start_round: int, start_film: Path, start_sheet: Path | None,
    card: PremiseCard, spine: str, writer: Family, examples: Sequence[Path],
    cap: int, label: str, *, director: Family, writer_rounds: int = 0, now: str | None = None,
    earlier: tuple[Path, Path] | None = None, decision: Comparison | None = None,
) -> Path:
    """Return the chosen film after recording each comparison in the writer round."""

    def review(rdir: Path, d_msg: str, video: Path | None) -> tuple[str, list[str]]:
        write(director, d_msg, rdir, videos=[video] if video else [])
        notes_path = rdir / "notes.md"
        if not is_real_file(notes_path):
            raise SystemExit(f"director did not write {notes_path}")
        try:
            notes_text = notes_path.read_text(encoding="utf-8")
            return notes_text, numbered_notes(notes_text)
        except ValueError as err:
            raise SystemExit(f"malformed {notes_path}: {err}") from None
        except OSError:
            raise SystemExit(f"cannot read {notes_path}") from None

    round_num = start_round
    cur_film = start_film
    cur_sheet = start_sheet
    final_dir = out_dir / "final"
    premise_path = out_dir / "premise.md"
    while True:
        rdir = final_dir / f"round{round_num}"
        premise_text = read_utf8(premise_path).strip()
        docs_md, ex_md = _stage_round_dir(
            rdir, cur_film, cur_sheet, premise_path, card, examples
        )
        his_notes = read_his_notes(out_dir)
        if his_notes:
            copy_regular_file(out_dir / "his-notes.md", rdir / "reference" / "his-notes.md")
        if director.can_watch and earlier is not None:
            wins = _compare(rdir, earlier, premise_text, director, label, round_num, now)
            with _turn(label, round_num, "compare", director, rdir, now=now):
                decision = comparison_choice(cur_film.parent)
            if wins < 2:
                retained = earlier[1]
                outcome = _record_stop(label, final_dir, round_num, wins, now)
                say(f"{label}: round {round_num} {outcome}, keeping {retained}")
                return retained
        video = rdir / "previous/film/film.mp4" if director.can_watch else None
        if video:
            watch = (
                "The cut is attached at previous/film/film.mp4. Use your video viewing tool "
                "to watch the whole cut with sound. Sample densely wherever anything is in motion."
            )
        else:
            if not is_real_file(rdir / "previous/sheet.png"):
                with _turn(label, round_num, "director", director, rdir, now=now,
                           outcome=f"no sheet for {director.name}"):
                    raise SystemExit(f"missing previous/sheet.png for {director.name}")
            watch = "Inspect the cut's frame sheet: previous/sheet.png"
        notes_path = rdir / "notes.md"
        d_msg = _prompt(
            "detail", his_notes=his_notes or "(none yet)", premise=premise_text, spine=spine,
            watch=watch, output="notes.md",
        )
        with _turn(label, round_num, "director", director, rdir, now=now):
            notes_text, items = review(rdir, d_msg, video)
        note_count = len(items)
        say(f"{label}: round {round_num} director wrote {note_count} note(s)")
        if note_count == 0 or writer_rounds >= cap:
            _record_success(
                label, final_dir, round_num, "director", note_count, film_seconds(cur_film), _utc_stamp(now),
            )
            if note_count:
                say(
                    f"{label}: reached cap of {cap} writer round(s) with {note_count} note(s) left "
                    f"(see {notes_path})"
                )
            if decision:
                # The director review can take long enough for a rerender.
                with _turn(label, round_num, "compare", director, rdir, now=now):
                    if not readable_video(cur_film) or film_digest(cur_film / "film.mp4") != decision.rewrite_digest:
                        raise SystemExit(f"cannot match {cur_film} to {cur_film.parent / 'comparison.txt'}")
            return cur_film
        decision = None
        entries = re.split(r"^## [0-9]{4}-[0-9]{2}-[0-9]{2}$", his_notes, flags=re.M)
        cited = any(entry.strip() for entry in entries[1:]) and any(
            re.match(r"\[\s*his\s+note\s*\]", item, re.I) for item in items
        )
        extra = _director_writer_extra(round_num, notes_text.strip(), his_notes)
        cur_film, cur_sheet = _run_writer(
            out_dir, rdir, round_num, card, spine, writer, docs_md, ex_md,
            "- (keep your spine; deepen it from the director notes)", extra, label,
            whose="director", note_count=note_count, now=now, note_id="his" if cited else None,
        )
        earlier = _snapshot(cur_film) if director.can_watch and not cited else None
        writer_rounds += 1
        round_num += 1


def _publish_cut(final_dir: Path, final_video: Path) -> None:
    """Publish atomically and retain the old pointer until its report is retired."""
    if not readable_video(final_video.parent):
        raise SystemExit(f"cannot publish missing or empty film {final_video}")
    tb_dir = final_dir / "teach-back"
    teach_path = final_dir / "teach-back.md"
    try:
        mode = teach_path.lstat().st_mode
    except FileNotFoundError:
        pass
    except OSError:
        raise SystemExit(f"teach-back: cannot inspect {teach_path}") from None
    else:
        if not (stat.S_ISREG(mode) or stat.S_ISLNK(mode)):
            raise SystemExit(f"teach-back: cannot remove {teach_path}")
    pointer = final_dir / "final.txt"
    target = pointer
    try:
        with tempfile.TemporaryDirectory(dir=final_dir) as backup:
            old = Path(backup) / "final.txt"
            had_pointer = check_path(pointer)
            if had_pointer:
                old.hardlink_to(pointer)
            staged = Path(backup) / "teach-back"
            moved = False
            try:
                write_final_cut(final_dir, final_video)
                target = tb_dir
                with suppress(FileNotFoundError):
                    tb_dir.rename(staged)
                    moved = True
                target = teach_path
                teach_path.unlink(missing_ok=True)
            except OSError:
                if had_pointer:
                    old.rename(pointer)
                else:
                    pointer.unlink(missing_ok=True)
                if moved:
                    staged.rename(tb_dir)
                raise
            target = tb_dir
    except OSError as exc:
        if target == pointer:
            raise SystemExit(f"cannot publish {pointer}: {exc}") from None
        raise SystemExit(f"teach-back: cannot remove {target}") from None


def _run_teachback(final_dir: Path, final_video: Path, takeaway: str, director: Family) -> Path:
    """Run no-context teach-back in `final_dir/teach-back/` holding only `film.mp4`."""
    tb_dir = final_dir / "teach-back"
    teach_path = final_dir / "teach-back.md"
    if not director.can_watch:
        raise SystemExit(f"teach-back: {director.name} cannot watch the film")
    try:
        copied = copy_regular_file(final_video, tb_dir / "film.mp4")
    except OSError:
        copied = False
    if not copied:
        raise SystemExit(f"teach-back: cannot copy {final_video} to {tb_dir / 'film.mp4'}")
    retelling_path = tb_dir / "retelling.txt"
    msg = _prompt("teachback", video="film.mp4", output="retelling.txt")
    write(director, msg, tb_dir, videos=[tb_dir / "film.mp4"])
    try:
        raw = (
            retelling_path.read_text(encoding="utf-8").strip()
            if is_real_file(retelling_path)
            else ""
        )
        if not raw:
            raise SystemExit(f"teach-back: missing or empty {retelling_path}")
    except (OSError, UnicodeError):
        raise SystemExit(f"teach-back: cannot read {retelling_path}") from None
    try:
        atomic_write_text(
            teach_path, f"# Teach-back\nFilm: {final_video}\n\n## Premise takeaway\n{takeaway}\n\n## Retelling\n{raw}\n",
        )
    except OSError as exc:
        raise SystemExit(f"teach-back: cannot write {teach_path}: {exc}") from None
    return teach_path


def _selected_family(name: str) -> Family:
    try:
        return _family(name)
    except ValueError as exc:
        raise SystemExit(f"film: {exc}") from None


def _finish(
    final_dir: Path, film: Path, card: PremiseCard, reviewer: Family, label: str, *, publish: bool = True,
) -> int:
    video = film / "film.mp4"
    if publish:
        _publish_cut(final_dir, video)
    else:
        # A previous teach-back may have left logs or a stale retelling in the task folder.
        clear_or_archive(final_dir.parent, final_dir / "teach-back", "teach-back")
        clear_or_archive(final_dir.parent, final_dir / "teach-back.md", "teach-back.md")
    number = int(film.parent.name[5:]) if film.parent.parent == final_dir else 0
    with _turn(label, number, "teach-back", reviewer, final_dir / "teach-back"):
        teach_path = _run_teachback(final_dir, video, card.takeaway, reviewer)
    say(f"{label}: teach-back written ({teach_path})")
    say(f"final: {video}")
    return 0


def detail(
    out_dir: Path, pick: str, note: str | None = None, rounds: int = DEFAULT_ROUNDS,
    now: str | None = None, *, director: str = DEFAULT_DIRECTOR, writer: str = DEFAULT_WRITER,
) -> int:
    """Record a pick and note, loop director/writer rounds until no notes, and write teach-back."""
    reviewer = _selected_family(director)
    author = _selected_family(writer)
    if pick not in SLOTS or rounds < 1:
        raise SystemExit(f"detail: invalid --pick {pick!r} or --rounds {rounds}")
    out_dir = out_dir.resolve()
    final_dir = out_dir / "final"
    _check_round_limit(0, rounds)
    check_run(out_dir)
    check_sketch(out_dir, pick)
    if final_dir.exists() and any(final_dir.iterdir()):
        raise SystemExit(f"detail: {final_dir} already exists; run film resume {out_dir}")
    premise_path = out_dir / "premise.md"
    start_film = out_dir / f"sketch-{pick}" / "film"
    if not is_real_file(premise_path) or not readable_video(start_film):
        raise SystemExit(f"detail: missing premise.md or {start_film / 'film.mp4'}")
    card = read_premise(premise_path)
    final_dir.mkdir(exist_ok=True)
    if note is not None and note.strip():
        append_his_note(out_dir, note, _utc_date(now))
    record_pick(out_dir, pick, note, _utc_stamp(now), writer)
    # Once the pick is recorded, an interruption must lead to resume, even during sheet creation.
    (final_dir / "round1").mkdir()
    say(f"detail: recorded pick {pick}, writer {writer}, director {director}")
    spine = _pick_spine(out_dir, pick)
    examples = _example_paths(card.subject)
    pick_sheet = out_dir / f"sheet-{pick}.png"
    start_sheet: Path | None = pick_sheet if _try_sheet(start_film, pick_sheet) else None
    if start_sheet is None:
        say(f"detail: sheet-{pick} could not be made")
    final_film = _run_director_loop(
        out_dir, 1, start_film, start_sheet, card, spine, author, examples, rounds, "detail",
        director=reviewer, now=now,
    )
    return _finish(final_dir, final_film, card, reviewer, "detail")


def _recorded_inputs(out_dir: Path, label: str) -> tuple[str, Path]:
    premise_path = out_dir / "premise.md"
    if not is_real_file(premise_path):
        raise SystemExit(f"{label}: missing {premise_path}")
    pick = read_last_pick(out_dir)
    if pick is None:
        raise SystemExit(f"{label}: missing pick in {out_dir / 'pick.md'}")
    check_sketch(out_dir, pick)
    return pick, premise_path


def _check_round_limit(number: int, cap: int) -> None:
    if number + cap + 1 > 999999:
        raise SystemExit("film: requested rounds would exceed round999999")


def _check_publication(out_dir: Path, pick: str, film: Path, folders: Sequence[tuple[int, Path]]) -> None:
    if film != out_dir / f"sketch-{pick}/film" and not any(film == folder / "film" for _, folder in folders):
        raise SystemExit(f"film: unexpected cut in {out_dir / 'final/final.txt'}: {film}")


@dataclass(frozen=True)
class PendingNote:
    token: str
    date: str
    history_length: int
    text: str

    def save(self, path: Path) -> None:
        atomic_write_text(path, f"Note: {self.token} {self.date} {self.history_length}\n{self.text}")

    @classmethod
    def load(cls, path: Path) -> PendingNote:
        header, _, text = read_utf8(path).partition("\n")
        match = re.fullmatch(r"Note: ([0-9a-f]{32}) (\d{4}-\d{2}-\d{2}) ([0-9]{1,20})", header)
        if not match or not text.strip():
            raise SystemExit(f"resume: invalid {path}")
        return cls(match[1], match[2], int(match[3]), text)

    def restore_history(self, out_dir: Path) -> None:
        # The previous entry can have exactly the same date and wording.
        path = out_dir / "his-notes.md"
        history = read_utf8(path) if check_path(path) else ""
        if len(history) == self.history_length:
            append_his_note(out_dir, self.text, self.date)
            return
        text = self.text.removesuffix("\n")
        if not history[self.history_length:].endswith(f"## {self.date}\n\n{text}\n"):
            raise SystemExit(f"resume: pending note conflicts with {path}")


def _check_legacy_note(final_dir: Path) -> None:
    path = final_dir / "rounds.md"
    if check_path(path):
        last = read_utf8(path).rstrip().rpartition("\n")[2]
        row = [field.strip() for field in last.split("|")]
        if len(row) == 7 and row[2] == "patrik" and row[4].endswith(" failed"):
            raise SystemExit(
                f"resume: the note in round {row[1]} failed before notes were kept for resume; run film note again"
            )


def note(
    out_dir: Path, text: str, rounds: int = DEFAULT_ROUNDS, now: str | None = None,
    *, director: str = DEFAULT_DIRECTOR, writer: str = DEFAULT_WRITER,
) -> int:
    """Append Patrik's note, rewrite from the latest cut, and run the director loop."""
    reviewer = _selected_family(director)
    author = _selected_family(writer)
    if rounds < 1 or not text.strip():
        raise SystemExit("note: note text must be non-empty and --rounds must be at least 1")
    out_dir = out_dir.resolve()
    final_dir = out_dir / "final"
    folders = check_run(out_dir)
    pending = final_dir / "pending-note.md"
    unfinished = f"note: {out_dir} has unfinished work; run film resume {out_dir} first"
    if check_path(pending):
        raise SystemExit(unfinished)
    latest_film, latest_sheet = read_final_cut(final_dir)
    for _, folder in folders:
        if folder / "film" == latest_film:
            break
        if active_render(folder, latest_film) is not None:
            raise SystemExit(unfinished)
    if not check_path(final_dir / "final.txt"):
        raise SystemExit(f"note: {final_dir} has no cut yet; run film detail first")
    pick, premise_path = _recorded_inputs(out_dir, "note")
    if latest_film is None:
        raise SystemExit(f"note: {final_dir / 'final.txt'} has no cut yet; run film detail first")
    max_round = folders[0][0] if folders else 0
    _check_round_limit(max_round, rounds)
    _check_publication(out_dir, pick, latest_film, folders)
    card = read_premise(premise_path)
    spine = _pick_spine(out_dir, pick)
    examples = _example_paths(card.subject)
    history = out_dir / "his-notes.md"
    length = len(read_utf8(history)) if check_path(history) else 0
    request = PendingNote(secrets.token_hex(16), _utc_date(now), length, text)
    request.save(pending)
    his_path = append_his_note(out_dir, text, request.date)
    say(f"note: appended Patrik's note to {his_path}, writer {writer}, director {director}")
    return _apply_note(
        out_dir, request, max_round + 1, latest_film, latest_sheet, card, spine, author,
        examples, rounds, "note", reviewer, now,
    )


def _apply_note(
    out_dir: Path, request: PendingNote, round_num: int, latest_film: Path, latest_sheet: Path | None,
    card: PremiseCard, spine: str, author: Family, examples: Sequence[Path], rounds: int,
    label: str, reviewer: Family, now: str | None,
) -> int:
    """Apply the already recorded note, including on a retry after a writer failure."""
    final_dir = out_dir / "final"
    premise_path = out_dir / "premise.md"
    his_path = out_dir / "his-notes.md"
    all_his_notes = read_his_notes(out_dir)
    rdir = final_dir / f"round{round_num}"
    docs_md, ex_md = _stage_round_dir(
        rdir, latest_film, latest_sheet, premise_path, card, examples
    )
    if latest_sheet is None:
        _try_sheet(latest_film, rdir / "previous" / "sheet.png")
    copy_regular_file(his_path, rdir / "his-notes.md")
    extra = _his_note_writer_extra(round_num, request.text, all_his_notes)
    new_film, new_sheet = _run_writer(
        out_dir, rdir, round_num, card, spine, author, docs_md, ex_md,
        "- (keep your spine; apply Patrik's note)", extra, label,
        whose="patrik", note_count=1, now=now, note_id=request.token,
    )
    (final_dir / "pending-note.md").unlink()
    final_film = _run_director_loop(
        out_dir, round_num + 1, new_film, new_sheet, card, spine, author, examples, rounds, label,
        director=reviewer, writer_rounds=1, now=now,
    )
    return _finish(final_dir, final_film, card, reviewer, label)


def resume(
    out_dir: Path, rounds: int = DEFAULT_ROUNDS, now: str | None = None,
    *, director: str = DEFAULT_DIRECTOR, writer: str = DEFAULT_WRITER,
) -> int:
    """Review the most recent complete cut, or finish its pending teach-back."""
    reviewer = _selected_family(director)
    author = _selected_family(writer)
    if rounds < 1:
        raise SystemExit("resume: --rounds must be at least 1")
    out_dir = out_dir.resolve()
    final_dir = out_dir / "final"
    folders = check_run(out_dir)
    if not is_real_dir(final_dir):
        raise SystemExit(f"resume: missing {final_dir}")
    pick, premise_path = _recorded_inputs(out_dir, "resume")
    published, _ = read_final_cut(final_dir)
    if published is None and check_path(final_dir / "final.txt"):
        raise SystemExit(f"resume: invalid {final_dir / 'final.txt'}")
    if published is not None:
        _check_publication(out_dir, pick, published, folders)
    pending = final_dir / "pending-note.md"
    request = PendingNote.load(pending) if check_path(pending) else None
    if request is None:
        _check_legacy_note(final_dir)
    number, film, sheet, note_id, decision = newest_cut(out_dir, pick, folders, published)
    if decision and decision.wins < 2:
        film, wins = decision.winner, decision.wins
        _record_stop("resume", final_dir, number + 1, wins, now)
        if published != film:
            return _finish(final_dir, film, read_premise(premise_path), reviewer, "resume")
        sheet = film.parent / "sheet.png"
    if request is None and published == film:
        report = final_dir / "teach-back.md"
        body = read_utf8(report) if is_real_file(report) else ""
        header = f"# Teach-back\nFilm: {film / 'film.mp4'}\n"
        retelling = body.partition("\n## Retelling\n")[2].split("\n## ", 1)[0]
        if body.startswith(header) and retelling.strip():
            say(f"resume: nothing to resume ({film / 'film.mp4'})")
            return 0
        return _finish(final_dir, film, read_premise(premise_path), reviewer, "resume", publish=False)

    _check_round_limit(number, rounds)
    card = read_premise(premise_path)
    spine = _pick_spine(out_dir, pick)
    examples = _example_paths(card.subject)
    earlier = None
    if number and request is None and note_id == "" and decision is None and reviewer.can_watch:
        earlier = _snapshot(film)
    if request is not None:
        if note_id == request.token:
            pending.unlink()
            request = None
        else:
            request.restore_history(out_dir)
    for n, folder in folders:
        if n > number:
            clear_or_archive(out_dir, folder, folder.name)
    say(f"resume: round {number + 1} from {film}, writer {writer}, director {director}")
    start_sheet = sheet if is_real_file(sheet) else None
    if request is not None:
        return _apply_note(
            out_dir, request, number + 1, film, start_sheet, card, spine, author,
            examples, rounds, "resume", reviewer, now,
        )
    final_film = _run_director_loop(
        out_dir, number + 1, film, start_sheet,
        card, spine, author, examples, rounds, "resume", director=reviewer, now=now, earlier=earlier,
        decision=decision,
    )
    return _finish(final_dir, final_film, card, reviewer, "resume")


def main(argv: Sequence[str] | None = None) -> int:
    """Dispatch the final-stage commands and report terminal failures in one line."""
    parser = argparse.ArgumentParser(
        prog="film", description="Final stage: sketches, detail loop, and notes."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sk = sub.add_parser("sketch", help="write premise card, spines, sketches, and prediction")
    sk.add_argument("--request", required=True)
    sk.add_argument("--audience", required=True)
    sk.add_argument("--minutes", type=float, required=True)
    sk.add_argument("--out", type=Path, required=True)
    sk.add_argument("--families", default=",".join(DEFAULT_FAMILIES))
    rounds_help = "cap on all writer rounds in one command (default: %(default)s)"
    dt = sub.add_parser("detail", help="loop director and writer rounds on the picked sketch")
    dt.add_argument("dir", type=Path)
    dt.add_argument("--pick", required=True, choices=SLOTS)
    dt.add_argument("--note")
    nt = sub.add_parser("note", help="apply Patrik's note and run the director loop")
    nt.add_argument("dir", type=Path)
    nt.add_argument("text")
    rs = sub.add_parser("resume", help="continue a stopped detail or note")
    rs.add_argument("dir", type=Path)
    for command in (dt, nt, rs):
        command.add_argument("--rounds", type=int, default=DEFAULT_ROUNDS, help=rounds_help)
        command.add_argument("--writer", default=DEFAULT_WRITER, metavar="NAME",
                             help="writer family (default: %(default)s)")
        command.add_argument("--director", default=DEFAULT_DIRECTOR, metavar="NAME",
                             help="director and teach-back family (default: %(default)s)")
    args = parser.parse_args(argv)
    try:
        if args.command == "sketch":
            fams = [n.strip() for n in str(args.families).split(",") if n.strip()]
            return sketch(args.request, args.audience, float(args.minutes), args.out, fams)
        if args.command == "note":
            return note(args.dir, args.text, args.rounds, director=args.director, writer=args.writer)
        if args.command == "resume":
            return resume(args.dir, args.rounds, director=args.director, writer=args.writer)
        return detail(args.dir, args.pick, args.note, args.rounds, director=args.director, writer=args.writer)
    except SystemExit as exc:
        if isinstance(exc.code, str):
            raise SystemExit(one_line(exc.code)) from None
        raise
    except FamilyFailed as exc:
        message = exc.message
    except (OSError, ValueError, RuntimeError) as exc:
        message = f"film: {args.command} failed: {exc}".splitlines()[0]
    print(one_line(message), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
