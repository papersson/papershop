"""Final stage: diverge with three page-one sketches, record a pick, and deepen it in detail rounds.

Each language model is started in its own task folder and told to write only there (treatment,
plan, chapters, SVG diagrams, director notes); this module runs the tool's own `lint` and `render`
on what was written and sends their output back for repair turns. `sketch` builds a premise card,
chooses three distinct teaching spines, runs three model families in parallel, makes a frame sheet
per sketch, records a blind judge prediction, and writes a summary. `detail` records the user's
pick and note, runs director and writer rewrite rounds on the pick, and ends with a no-context
teach-back report.

`sketch` steps:
1. Keep or write `DIR/premise.md` (via `premise-work/`) and `DIR/spines.md` (via `spines-work/`).
2. Run slots `a`, `b`, `c` in parallel in `sketch-<slot>/` (keep rendered slots with their
   existing record; archive incomplete ones under `DIR/.failed/`).
3. Lint and render each film (up to 3 staging/render repairs, then up to 1 rollback-safe lint
   repair backed up under `DIR/.keep/` outside the model's folder).
4. Build `sheet-<slot>.png`, run the blind judge in `DIR/judging/` -> `DIR/prediction.md`, write
   `DIR/sketches.md`, and report rendered films plus any missing outputs.

`detail` steps:
1. Refuse if `DIR/final/` already exists (never overwrite prior rounds).
2. Append any note to `DIR/premise.md` and append the pick + prediction match to `DIR/pick.md`.
3. Rebuild the pick's sheet; for each round N, run the director in `DIR/final/roundN/`
   (`previous/` and `premise.md` only), copy `reference/`, then run the writer, lint, render,
   and build `sheet.png`.
4. Run no-context teach-back in `DIR/final/teach-back/` (`film.mp4` only) -> `teach-back.md`.

DIR layout: `premise.md`, `premise-work/`, `spines.md`, `spines-work/`, `sketches.md`,
`prediction.md`, `pick.md`, `sketch-{a,b,c}/`, `sheet-{a,b,c}.png`, `judging/`, `.failed/`,
`.keep/`, `final/roundN/`, `final/teach-back/`, `final/teach-back.md`.
"""
from __future__ import annotations

import argparse
import re
import shutil
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from film.final_io import (
    EARLY_SPINE_NOTE, PACKAGE_ROOT, SLOTS, PremiseCard, SketchResult,
    clear_or_archive, copy_reference, copy_regular_file, copy_tree, film_seconds, is_real_dir,
    is_real_file, make_sheet, parse_spines, prepare_film_dir, read_premise, record_pick,
    remove_path, restore_rollback, run_proc, save_rollback, say, sketch_section, tool, words,
    write_premise, write_summary,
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
DEFAULT_FAMILIES: tuple[str, str, str] = ("gemini", "claude", "gpt")


class FamilyFailed(RuntimeError):
    """Raised when a language-model turn fails or misses required output."""

    def __init__(self, name: str, why: str) -> None:
        self.name = name
        self.why = why
        super().__init__(f"{name}: {why}")


@dataclass(frozen=True)
class Family:
    """One language-model CLI family started in a task folder and told to write only there."""
    name: str
    command: Callable[[str, Path], list[str]]
    stdin: bool
    can_watch: bool = False
    postscript: str = ""  # added to every prompt for this family


def _gemini_cmd(prompt: str, folder: Path) -> list[str]:
    """Build `agy` CLI args started in `folder` (`agy` has no flag that confines it)."""
    # Started in folder and told to write only there; agy has no flag that confines reads or
    # writes. None of the family commands is a hard read boundary.
    return [
        "agy", "-p", prompt, "--model", "gemini-4-neon-high", "--print-timeout", "0",
        "--disable-slash-commands", "--add-dir", str(folder),
    ]


def _claude_cmd(prompt: str, folder: Path) -> list[str]:
    """Build `claude` CLI args: file tools pre-approved, shell and web tools refused."""
    # Started in folder and told to write only there; Read/Write/Edit/Glob/Grep are pre-approved
    # and Bash/WebSearch/WebFetch/Task refused. Not a hard read boundary.
    del folder
    return [
        "claude", "-p", prompt, "--model", "opus", "--permission-mode", "acceptEdits",
        "--allowedTools", "Read,Write,Edit,Glob,Grep",
        "--disallowedTools", "Bash,WebSearch,WebFetch,Task",
    ]


def _gpt_cmd(prompt: str, folder: Path) -> list[str]:
    """Build `codex` CLI args: prompt on stdin, sandbox allows writes only in `folder`."""
    # Started in folder and told to write only there; workspace-write allows writes only in
    # folder. Not a hard read boundary.
    del prompt
    return [
        "codex", "exec", "--skip-git-repo-check", "--ephemeral", "-s", "workspace-write",
        "-c", "notify=[]", "-c", 'approval_policy="never"',
        "-m", "gpt-6-astra", "-C", str(folder), "-",
    ]


# codex reads and writes files through its shell, so "no shell commands" would stop it cold.
GPT_POSTSCRIPT = (
    "\n\nFor you only: you have no separate file tools, so use your shell to read and write "
    "files inside your folder (cat, ls, apply_patch and the like). Run nothing else: no film "
    "tool, no network, nothing outside your folder."
)


FAMILIES: dict[str, Family] = {
    "gemini": Family("gemini", _gemini_cmd, stdin=False, can_watch=True),
    "claude": Family("claude", _claude_cmd, stdin=False, can_watch=False),
    "gpt": Family("gpt", _gpt_cmd, stdin=True, can_watch=False, postscript=GPT_POSTSCRIPT),
}


def _family(name: str) -> Family:
    """Return the configured family for `name`, raising ValueError if unknown."""
    if name not in FAMILIES:
        raise ValueError(f"unknown family {name!r} (valid: {', '.join(FAMILIES)})")
    return FAMILIES[name]


def write(family: Family, prompt: str, folder: Path) -> None:
    """Run `family` inside `folder`, appending stdout/stderr to `<folder>/<family>.log`."""
    folder.mkdir(parents=True, exist_ok=True)
    prompt = prompt + family.postscript
    argv = family.command(prompt, folder)
    stdin_text = prompt if family.stdin else None
    try:
        code, _, _, timed_out = run_proc(
            argv, TIMEOUT, cwd=folder, stdin_text=stdin_text,
            log_path=folder / f"{family.name}.log",
        )
    except OSError as exc:
        if isinstance(exc, FileNotFoundError):
            why = f"program not found: {argv[0]}"
        else:
            why = str(exc)
        raise FamilyFailed(family.name, why) from None
    if timed_out:
        raise FamilyFailed(family.name, f"timed out after {TIMEOUT} s")
    if code != 0:
        raise FamilyFailed(family.name, f"exited with status {code}")


def _prompt(name: str, **fields: str) -> str:
    """Load `prompts/<name>.md` and fill `{placeholder}` fields."""
    text = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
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
    if render_code == 0 and is_real_dir(film_dir) and is_real_file(film_dir / "film.mp4"):
        return lint_code, lint_text, True, ""
    err = render_text or lint_text or f"film render exited with status {render_code}"
    return lint_code, lint_text, False, err


def _lint_and_render(
    work_dir: Path, family: Family, card: PremiseCard, spine: str,
    *, keep_dir: Path | None = None,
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
    if is_real_dir(sdir) and is_real_dir(sdir / "film") and is_real_file(vid):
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
    premise_text = (out_dir / "premise.md").read_text(encoding="utf-8").strip()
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
            sheet_ok[r.slot] = make_sheet(r.film.parent, sheet_path)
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


def _run_detail_round(
    out_dir: Path, round_num: int, prev_film: Path, prev_sheet: Path | None,
    card: PremiseCard, spine: str, writer: Family, examples: Sequence[Path],
) -> tuple[Path, Path | None]:
    """Run one director + writer rewrite round in `DIR/final/roundN/`."""
    rdir = out_dir / "final" / f"round{round_num}"
    premise_path = out_dir / "premise.md"
    premise_text = premise_path.read_text(encoding="utf-8").strip()
    rdir.mkdir(parents=True, exist_ok=True)
    prev_dir = rdir / "previous"
    remove_path(prev_dir)
    copy_tree(prev_film, prev_dir / "film", include_video=True)
    if prev_sheet is not None:
        copy_regular_file(prev_sheet, prev_dir / "sheet.png")
    copy_regular_file(premise_path, rdir / "premise.md")
    director = _family("gemini")
    if director.can_watch:
        watch = "Watch the whole cut with sound: previous/film/film.mp4"
    else:
        watch = "Inspect the cut's frame sheet: previous/sheet.png"
    notes_path = rdir / "notes.md"
    d_msg = _prompt("detail", premise=premise_text, spine=spine, watch=watch, output="notes.md")
    write(director, d_msg, rdir)
    if not is_real_file(notes_path):
        raise SystemExit(f"detail: director did not write {notes_path}")
    say(f"detail: round {round_num} director notes written")
    docs_md, ex_md = copy_reference(rdir, card.subject, examples)
    notes_text = notes_path.read_text(encoding="utf-8").strip()
    extra = (
        f"\n## Detail round {round_num}: rewrite from director notes\n\n"
        "Write a new `treatment.md` and a whole new `film/` in this folder — "
        "rewrite whole chapters and diagrams, not a patch.\n"
        "- Previous film folder: previous/film\n- Previous frame sheet: previous/sheet.png\n\n"
        f"Director notes:\n{notes_text}\n"
    )
    len_match = re.search(r"\d+(?:\.\d+)?", card.length)
    mins = str(len_match.group(0)) if len_match is not None else "2"
    w_msg = _prompt(
        "sketch", premise=premise_text, spine=spine,
        other_spines="- (keep your spine; deepen it from the director notes)", minutes=mins,
        folder=str(rdir), film_folder=str(rdir / "film"),
        docs=docs_md, examples=ex_md, extra=extra,
    )
    write(writer, w_msg, rdir)
    has_tr = is_real_file(rdir / "treatment.md")
    has_plan = is_real_dir(rdir / "film") and is_real_file(rdir / "film" / "plan.txt")
    if not has_tr or not has_plan:
        raise SystemExit(f"detail: round {round_num} writer missed treatment.md or film/plan.txt")
    keep_dir = out_dir / ".keep" / f"final-round{round_num}"
    video, repairs, err = _lint_and_render(rdir, writer, card, spine, keep_dir=keep_dir)
    if video is None or not is_real_dir(rdir / "film") or not is_real_file(video):
        raise SystemExit(f"detail: round {round_num} did not render a film ({err})")
    sheet_path = rdir / "sheet.png"
    sheet_made = make_sheet(rdir / "film", sheet_path)
    if not sheet_made:
        say(f"detail: round {round_num} sheet could not be made")
    say(f"detail: round {round_num} rendered ({repairs} repair turn(s))")
    return rdir / "film", (sheet_path if sheet_made else None)


def _run_teachback(final_dir: Path, final_video: Path, takeaway: str) -> Path:
    """Run no-context teach-back in `final_dir/teach-back/` holding only `film.mp4`."""
    tb_dir = final_dir / "teach-back"
    remove_path(tb_dir)
    tb_dir.mkdir(parents=True, exist_ok=True)
    copy_regular_file(final_video, tb_dir / "film.mp4")
    retelling_path = tb_dir / "retelling.txt"
    try:
        msg = _prompt("teachback", video="film.mp4", output="retelling.txt")
        write(_family("gemini"), msg, tb_dir)
        raw = (
            retelling_path.read_text(encoding="utf-8").strip()
            if is_real_file(retelling_path)
            else ""
        )
        retelling = raw if raw else "(teach-back produced no output)"
    except FamilyFailed as exc:
        retelling = f"(teach-back did not run: {exc})"
    teach_path = final_dir / "teach-back.md"
    teach_path.write_text(
        f"# Teach-back\n\n## Premise takeaway\n{takeaway}\n\n## Retelling\n{retelling}\n",
        encoding="utf-8",
    )
    return teach_path


def detail(
    out_dir: Path, pick: str, note: str | None = None, rounds: int = 2, now: str | None = None
) -> int:
    """Record a pick and note, run N director + writer rewrite rounds, and write teach-back."""
    if pick not in SLOTS or rounds < 1:
        raise SystemExit(f"detail: invalid --pick {pick!r} or --rounds {rounds}")
    out_dir = out_dir.resolve()
    final_dir = out_dir / "final"
    if final_dir.exists() or final_dir.is_symlink():
        raise SystemExit(f"detail: {final_dir} already exists; move it away first")
    premise_path = out_dir / "premise.md"
    start_film = out_dir / f"sketch-{pick}" / "film"
    if (
        not is_real_file(premise_path)
        or not is_real_dir(start_film)
        or not is_real_file(start_film / "film.mp4")
    ):
        raise SystemExit(f"detail: missing premise.md or {start_film / 'film.mp4'}")
    card = read_premise(premise_path)
    if note is not None and note.strip():
        clean = note.strip()
        notes = f"- {clean}" if card.notes.lower() == "none" else f"{card.notes}\n- {clean}"
        card = replace(card, notes=notes)
        write_premise(premise_path, card)
    stamp = now if now is not None else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    record_pick(out_dir, pick, note, stamp)
    say(f"detail: recorded pick {pick}")
    found_family, spine = sketch_section(out_dir, pick, FAMILIES)
    writer_name = found_family if found_family is not None else DEFAULT_FAMILIES[SLOTS.index(pick)]
    if not spine and is_real_file(out_dir / "spines.md"):
        try:
            spine = parse_spines((out_dir / "spines.md").read_text(encoding="utf-8"))[pick]
        except ValueError:
            pass
    writer = _family(writer_name)
    examples = _example_paths(card.subject)
    prev_film = start_film
    pick_sheet = out_dir / f"sheet-{pick}.png"
    prev_sheet: Path | None = pick_sheet if make_sheet(start_film, pick_sheet) else None
    if prev_sheet is None:
        say(f"detail: sheet-{pick} could not be made")
    for round_num in range(1, rounds + 1):
        prev_film, prev_sheet = _run_detail_round(
            out_dir, round_num, prev_film, prev_sheet, card, spine, writer, examples
        )
    teach_path = _run_teachback(final_dir, prev_film / "film.mp4", card.takeaway)
    say(f"detail: teach-back written ({teach_path})\nfinal: {prev_film / 'film.mp4'}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments for `film sketch` and `film detail` and dispatch."""
    parser = argparse.ArgumentParser(prog="film", description="Final stage: sketches and detail.")
    sub = parser.add_subparsers(dest="command", required=True)
    sk = sub.add_parser("sketch", help="write premise card, spines, sketches, and prediction")
    sk.add_argument("--request", required=True)
    sk.add_argument("--audience", required=True)
    sk.add_argument("--minutes", type=float, required=True)
    sk.add_argument("--out", type=Path, required=True)
    sk.add_argument("--families", default=",".join(DEFAULT_FAMILIES))
    dt = sub.add_parser("detail", help="run director and writer rounds on the picked sketch")
    dt.add_argument("dir", type=Path)
    dt.add_argument("--pick", required=True, choices=SLOTS)
    dt.add_argument("--note")
    dt.add_argument("--rounds", type=int, default=2)
    args = parser.parse_args(argv)
    if args.command == "sketch":
        fams = [n.strip() for n in str(args.families).split(",") if n.strip()]
        return sketch(args.request, args.audience, float(args.minutes), args.out, fams)
    return detail(args.dir, args.pick, args.note, int(args.rounds))


if __name__ == "__main__":
    raise SystemExit(main())
