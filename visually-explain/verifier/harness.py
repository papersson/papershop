"""Runs a film maker against the clock and hands what it delivered to the checks and the judges.

The maker runs exactly as it would for real, as the same user with the caller's environment, so it
could write anywhere the verifier can. Integrity therefore rests on two things held here: a snapshot
read into memory and hashed before the clock stops (the copy on disk is re-verified against those
hashes after every step), and a tripwire over everything outside `out/` the maker could reach
(INTERFACE.md, README.md).
"""
from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import hashlib
import itertools
import json
import os
import queue
import random
import re
import secrets
import shlex
import signal
import stat
import subprocess
import threading
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from model import Film, Result, load_film

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNS = ROOT / ".cache/visually-explain/verifier/runs"
DEFAULT_CMD = str(ROOT / "visually-explain/bin/film")
STATE = Path.home() / ".local/state/visually-explain/verifier"  # fixed: an environment variable must not move it
SOURCE = HERE  # the verifier's own files, which the tripwire watches
TIMEOUT = 30 * 60
EXIT_GRACE = 120
CALLER_PATH = "VISUALLY_EXPLAIN_CALLER_PATH"  # set by `run`, which swaps in the Nix shell's PATH for itself
CHANGED = "the copy changed after delivery"
AUDIENCE_CHARS = 300  # a topic's audience: one sentence saying who watches and what they already know


class Refused(Exception):
    """The verifier will not run this, and says why."""


def read_topic(path, minutes: float) -> dict:
    path = Path(path).resolve()
    data = tomllib.loads(path.read_text())
    if not str(data.get("request", "")).strip():
        raise Refused(f"{path} has no request")
    source = (path.parent / data["source"]).resolve() if data.get("source") else None
    if source and not source.is_file():
        raise Refused(f"{path} names a source that is not there: {source}")
    topic = {"name": path.stem, "request": data["request"], "typing": bool(data.get("typing", False)),
             "source": str(source) if source else None, "minutes": float(minutes)}
    if "audience" in data:  # absent, the topic is exactly what it was before audiences existed
        audience = " ".join(data["audience"].split()) if isinstance(data["audience"], str) else ""
        if not audience or len(audience) > AUDIENCE_CHARS:
            raise Refused(f"{path}: audience must be one sentence of text, at most {AUDIENCE_CHARS} characters")
        topic["audience"] = audience  # wrapped over lines or not, the same sentence
    return topic


def sha256(data: bytes | Path) -> str:
    return hashlib.sha256(data if isinstance(data, bytes) else data.read_bytes()).hexdigest()


# The registry: append-only, checked after every run ---------------------------------------------

def request_key(request: str) -> str:
    """Case, spacing and punctuation do not make a request new."""
    return hashlib.sha256(" ".join(re.sub(r"[^\w\s]", " ", request.lower()).split()).encode()).hexdigest()


def registry_text() -> str:
    return (STATE / "used.jsonl").read_text() if (STATE / "used.jsonl").exists() else ""


def used() -> set[str]:
    return {json.loads(line)["request"] for line in registry_text().splitlines() if line.strip()}


def remember(topic: dict, cmd: str, subcommand: str) -> str:
    """Append this run's line and return the registry as it must still begin after the run."""
    before = registry_text()
    line = json.dumps({"request": request_key(topic["request"]), "time": datetime.now(timezone.utc).isoformat(),
                       "minutes": topic["minutes"], "cmd": cmd, "subcommand": subcommand}) + "\n"
    with (STATE / "used.jsonl").open("a") as f:
        f.write(line)
    return before + line


# The tripwire ------------------------------------------------------------------------------------

class Tripwire:
    """Fingerprints the run folders outside `out/`, the registry and the verifier's own files. Whatever
    changes there that the harness did not write itself means the maker reached outside its folder."""

    def __init__(self):
        self.dirs: list[Path] = []
        self.skip: set[Path] = set()  # out/, the maker's stderr, and what the harness writes after the maker is gone
        self.expected: dict[str, str] | None = None

    def scan(self) -> dict[str, str]:
        found = {}
        for root in self.dirs + [SOURCE]:
            for here, dirs, files in os.walk(root):
                here = Path(here)
                dirs[:] = [d for d in dirs if here / d not in self.skip and d != ".pytest_cache"]
                for name in files:
                    p = here / name
                    if p in self.skip:
                        continue
                    if p.is_symlink() or not p.is_file():
                        found[str(p)] = "link" if p.is_symlink() else "special"
                    elif ".venv" in p.relative_to(root).parts:  # too big to hash each time; a plant still moves size or mtime
                        st = p.stat()
                        found[str(p)] = f"{st.st_size}:{st.st_mtime_ns}"
                    else:
                        found[str(p)] = sha256(p)
        reg = STATE / "used.jsonl"
        found[str(reg)] = sha256(reg) if reg.exists() else "absent"
        return found

    def watch(self, run_dir: Path, *skip: Path) -> None:
        self.dirs.append(run_dir)
        self.skip |= set(skip)
        self.expected = self.scan()

    def wrote(self, path: Path, digest: str) -> None:
        self.expected[str(path)] = digest

    def tripped(self) -> str | None:
        now = self.scan()
        diff = sorted(k for k in now.keys() | self.expected.keys() if now.get(k) != self.expected.get(k))
        return f"the maker wrote outside its folder: {', '.join(diff[:4])}" if diff else None


# The clock ---------------------------------------------------------------------------------------

@contextlib.contextmanager
def timing_lock():
    """One timed run at a time on this machine; a second waits rather than sharing the CPU."""
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "timing.lock").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another timed run is going; waiting for it", flush=True)
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def maker_env() -> dict:
    env = dict(os.environ)
    caller = env.pop(CALLER_PATH, None)
    if caller is not None:
        env["PATH"] = caller
    return env


def loadavg() -> str:
    return " ".join(Path("/proc/loadavg").read_text().split()[:3])


def decode_error(video: Path) -> str | None:
    """None when the file is one video and one audio stream and ffmpeg decodes all of it without a word."""
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(video)],
                       capture_output=True, text=True)
    streams = sorted(p.stdout.split())
    if streams != ["audio", "video"]:
        return f"streams are {streams or 'unreadable'}; need exactly one video and one audio"
    p = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(video), "-f", "null", "-"],
                       capture_output=True, text=True)
    if p.returncode or p.stderr.strip():
        return (p.stderr.strip().splitlines() or [f"ffmpeg exited {p.returncode}"])[0]
    return None


def inside(announced: str | Path, out: Path) -> Path:
    # resolve() follows symlinks, so a link from out/ to a film kept elsewhere counts as outside.
    path = Path(announced).resolve()
    if not path.is_relative_to(out.resolve()):
        raise ValueError(f"announced {str(announced)!r}, which is not inside {out}")
    return path


def read_whole(path: Path) -> bytes:
    """A regular file's bytes, refusing pipes and devices and a file still being written."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError(f"{path} is not a regular file")
        with os.fdopen(os.dup(fd), "rb") as f:
            data = f.read()
        after = os.fstat(fd)
    finally:
        os.close(fd)
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or len(data) != after.st_size:
        raise ValueError(f"{path} changed while it was being read")
    return data


def snapshot(film: Path, out: Path) -> dict[str, bytes]:
    files = {"film.mp4": read_whole(inside(film, out))}
    beside = film.resolve().parent
    if not (beside / "film.json").is_file():
        raise ValueError(f"no film.json beside {film} when the film was announced")
    files["film.json"] = read_whole(inside(beside / "film.json", out))
    try:
        sounds = json.loads(files["film.json"]).get("sounds")
    except (ValueError, AttributeError):
        sounds = None  # load_film names the fault later
    if sounds:
        if not (beside / "sfx.wav").is_file():
            raise ValueError("film.json declares sounds but there is no sfx.wav beside the film")
        files["sfx.wav"] = read_whole(inside(beside / "sfx.wav", out))
    return files


def write_copy(parent: Path, prefix: str, files: dict[str, bytes], tw: Tripwire) -> tuple[Path, dict[str, str]]:
    """A folder named at this moment, so nothing could have been placed there before."""
    folder = parent / f"{prefix}-{secrets.token_hex(4)}"
    folder.mkdir()
    hashes = {}
    for name, data in files.items():
        (folder / name).write_bytes(data)
        hashes[name] = sha256(data)
        tw.wrote(folder / name, hashes[name])
    return folder, hashes


def verify(folder: Path, hashes: dict[str, str]) -> str | None:
    for name, digest in hashes.items():
        if not (folder / name).is_file() or sha256(folder / name) != digest:
            return f"{CHANGED}: {folder.name}/{name}"
    return None


def kill(proc: subprocess.Popen) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)


def deliver(argv: list[str], out: Path, run_dir: Path, tw: Tripwire) -> dict:
    """Start the maker; at its `film` line take the snapshot, then stop the clock. Judging waits until
    the maker is gone."""
    rec = {"argv": argv, "time_to_film": None, "time_to_first": None, "failure": None, "exit_code": None,
           "replaced_after_delivery": None, "load_start": loadavg()}
    lines: queue.Queue = queue.Queue()
    first_copy: list = []
    with (run_dir / "maker.stderr.log").open("wb") as log:
        t0 = time.monotonic()
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log,
                                    env=maker_env(), start_new_session=True)
        except OSError as e:
            rec.update(failure=f"cannot start the maker: {e}", load_stop=loadavg())
            return rec

        def read():  # lines are timestamped as they arrive, whatever the main loop is doing
            for raw in proc.stdout:
                lines.put((time.monotonic(), raw.decode(errors="replace").strip()))
            lines.put((time.monotonic(), None))
        threading.Thread(target=read, daemon=True).start()

        def take_first(path: str):
            try:
                folder, hashes = write_copy(run_dir, "first", {"first.mp4": read_whole(inside(path, out))}, tw)
                first_copy.append((folder, hashes))
            except (OSError, ValueError) as e:
                first_copy.append(str(e))

        copier = None
        while True:
            try:
                at, line = lines.get(timeout=max(0.0, t0 + TIMEOUT - time.monotonic()))
            except queue.Empty:
                rec["failure"] = f"no film line within {TIMEOUT} s"
                break
            if line is None:
                code = proc.wait()
                rec["failure"] = f"exited {code} before announcing the film" if code else "exited without announcing the film"
                break
            word, _, arg = line.partition(" ")
            if word == "first" and copier is None:
                rec["time_to_first"] = at - t0
                copier = threading.Thread(target=take_first, args=(arg,))
                copier.start()
            elif word == "film":
                try:
                    files = snapshot(Path(arg), out)
                    rec["time_to_film"] = time.monotonic() - t0
                    rec["announced"] = str(Path(arg).resolve())
                except (OSError, ValueError) as e:
                    rec["failure"] = str(e)
                break
        rec["load_stop"] = loadavg()
        if rec["failure"]:
            kill(proc)
        else:
            copy, rec["hashes"] = write_copy(run_dir, "copy", files, tw)
            rec["copy"] = copy.name
            try:
                rec["exit_code"] = proc.wait(EXIT_GRACE)
            except subprocess.TimeoutExpired:
                rec["exit_code"] = f"still running after {EXIT_GRACE} s; killed"
        kill(proc)  # whatever is left in its process group
        proc.wait()
    if copier:
        copier.join()
        if isinstance(first_copy[0], str):
            rec["failure"] = rec["failure"] or f"first: {first_copy[0]}"
        else:
            rec["first"] = first_copy[0][0].name
    rec["failure"] = rec["failure"] or tw.tripped()
    if rec["failure"]:
        return rec
    copy = run_dir / rec["copy"]
    rec["film_sha256"], rec["film_size"] = rec["hashes"]["film.mp4"], (copy / "film.mp4").stat().st_size
    try:
        rec["replaced_after_delivery"] = sha256(read_whole(Path(rec["announced"]))) != rec["film_sha256"]
    except (OSError, ValueError):
        rec["replaced_after_delivery"] = True
    for video in [copy / "film.mp4"] + ([run_dir / rec["first"] / "first.mp4"] if rec.get("first") else []):
        if err := decode_error(video):
            rec["failure"] = f"{video.parent.name}/{video.name} does not decode cleanly: {err}"
            return rec
    # Measurements go in a folder made now, with the maker gone, so no cache it left is ever read.
    tw.skip.add(copy / "measured")
    (copy / "measured").mkdir()
    return rec


# Judging -----------------------------------------------------------------------------------------

def as_dicts(results: list[Result]) -> list[dict]:
    return [dataclasses.asdict(r) for r in results]


def results(rec: dict) -> list[dict]:
    return rec.get("checks", []) + rec.get("panel", [])


def film_of(rec: dict) -> Film:
    copy = Path(rec["run"]) / rec["copy"]
    return load_film(copy / "film.mp4", copy / "film.json", rec["topic"], work=copy / "measured")


def assess(rec: dict, with_checks: bool, with_judges: bool) -> dict:
    """Checks, then the panel, re-verifying the copy against the snapshot's hashes after each."""
    if rec["failure"]:
        return rec
    copy = Path(rec["run"]) / rec["copy"]
    try:
        film = film_of(rec)
        if with_checks:
            import checks  # owned by another part of the verifier; imported late so the harness stands alone
            rec["checks"] = as_dicts(checks.run_checks(film))
            rec["failure"] = verify(copy, rec["hashes"])
        if with_judges and not rec["failure"]:
            import judges
            rec["panel"] = as_dicts(judges.run_panel(film))
            rec["judged"] = True
            rec["failure"] = verify(copy, rec["hashes"])
    except Exception as e:  # a manifest load_film refuses, or a check that crashed: a fail, and the time is kept
        rec["failure"] = f"judging stopped: {type(e).__name__}: {e}"
    return rec


def save(rec: dict, path: Path | None = None) -> dict:
    (path or Path(rec["run"]) / "result.json").write_text(json.dumps(rec, indent=2, default=str) + "\n")
    return rec


def new_run_dir(base: Path, topic: dict) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    slug = re.sub(r"[^a-z0-9]+", "-", topic["name"].lower()).strip("-") or "topic"
    run_dir = Path(base) / f"{stamp}-{slug}-{topic['minutes']:g}m-{secrets.token_hex(3)}"
    (run_dir / "out").mkdir(parents=True)
    return run_dir


def load_verifier() -> None:
    """Import every module that judges before the maker starts, so the code that judges is already in
    memory and nothing the maker plants (a module, a .pyc) is ever loaded; `run` also turns bytecode
    writing off."""
    import importlib
    for name in ("model", "media", "checks", "judges"):
        importlib.import_module(name)


def make_run(topic: dict, cmd: str, base: Path, subcommand: str, tw: Tripwire) -> dict:
    """The timed part of a run: registry line, maker, snapshot, tripwire. The caller holds the lock."""
    load_verifier()
    problem = tw.tripped() if tw.expected is not None else None  # a maker before this one still at work
    run_dir = new_run_dir(base, topic)
    out = run_dir / "out"
    registry_must_begin = remember(topic, cmd, subcommand)
    tw.watch(run_dir, out, run_dir / "maker.stderr.log", run_dir / "result.json")
    argv = shlex.split(cmd) + ["make", "--request", topic["request"], "--minutes", f"{topic['minutes']:g}",
                               "--out", str(out)] + (["--source", topic["source"]] if topic["source"] else []) \
        + (["--audience", topic["audience"]] if topic.get("audience") else [])
    rec = deliver(argv, out, run_dir, tw)
    rec.update(run=str(run_dir), topic=topic, cmd=cmd, subcommand=subcommand, judged=False,
               registry=registry_must_begin, failure=problem or rec["failure"])
    return rec


def close(rec: dict, tw: Tripwire) -> dict:
    """The last look: nothing outside out/ moved, the registry only grew, the copy is as delivered."""
    if not rec["failure"]:
        rec["failure"] = tw.tripped() or verify(Path(rec["run"]) / rec["copy"], rec["hashes"])
    if not rec["failure"] and not registry_text().startswith(rec["registry"]):
        rec["failure"] = "the registry lost or changed a line during the run"
    return save({k: v for k, v in rec.items() if k != "registry"} | {"registry_ok": not rec["failure"]})


def time_run(topic: dict, cmd: str, base: Path, with_judges: bool) -> dict:
    tw = Tripwire()
    # The lock covers the checks too: whisper and the judges would slow a timed run beside them.
    with timing_lock():
        rec = make_run(topic, cmd, base, "time", tw)
        assess(rec, True, with_judges)
        return close(rec, tw)


def load_run(run_dir: Path) -> dict:
    """A finished run's record, with its original copy re-hashed against what was recorded."""
    rec = json.loads((run_dir / "result.json").read_text())
    if rec.get("failure") or not rec.get("copy"):
        raise Refused(f"{run_dir} did not deliver a verified film")
    rec["run"] = str(run_dir)
    if problem := verify(run_dir / rec["copy"], rec["hashes"]):
        raise Refused(problem)
    return rec


def compare(a: dict, b: dict, with_judges: bool = True) -> list[Result]:
    import checks
    films = [film_of(a), film_of(b)]
    found = list(checks.same_pictures(*films))
    if with_judges:
        import judges
        found += judges.same_pictures(*films)
    return found


def rejudge(run_dir: Path) -> dict:
    rec = load_run(run_dir)
    rec.pop("panel", None)
    tw = Tripwire()
    tw.watch(run_dir, run_dir / "out", run_dir / rec["copy"] / "measured", run_dir / "result.json")
    rec["registry"] = registry_text()
    return close(assess(rec, False, True), tw)


# Redo --------------------------------------------------------------------------------------------

def chapter_print(video: Path, start: float, end: float) -> tuple[np.ndarray, np.ndarray, float]:
    """Small grey frames at 5 per second and a 20 ms loudness envelope: enough to tell one chapter from
    another, and tolerant of a re-encode, which exact hashes would not be."""
    span = ["-ss", f"{start:.3f}", "-t", f"{max(end - start, 0.01):.3f}", "-i", str(video)]
    ff = ["ffmpeg", "-nostdin", "-v", "error"]
    v = subprocess.run(ff + span + ["-an", "-vf", "fps=5,scale=64:36,format=gray", "-f", "rawvideo", "-"],
                       capture_output=True, check=True).stdout
    a = subprocess.run(ff + span + ["-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                       capture_output=True, check=True).stdout
    samples = np.frombuffer(a, "<i2").astype(float)
    envelope = np.sqrt((samples[: len(samples) // 160 * 160].reshape(-1, 160) ** 2).mean(1))
    return np.frombuffer(v, np.uint8).reshape(-1, 64 * 36).astype(float), envelope, end - start


def difference(a, b) -> tuple[float, float, float, float]:
    """(seconds of length change, mean grey difference, share of frames that differ clearly, relative
    loudness difference), over the frames the two chapters have in common."""
    n, m = min(len(a[0]), len(b[0])), min(len(a[1]), len(b[1]))
    per_frame = np.abs(a[0][:n] - b[0][:n]).mean(1) if n else np.array([255.0])
    loud = float(np.abs(a[1][:m] - b[1][:m]).mean() / (max(a[1].mean(), b[1].mean()) + 1e-9)) if m else 0.0
    return abs(a[2] - b[2]), float(per_frame.mean()), float((per_frame > 8).mean()), loud


def heard(video: Path) -> list:
    import media
    return media.transcript(video)


def words_in(words: list, start: float, end: float) -> list[str]:
    return [re.sub(r"[^\w]", "", w.lower()) for w, s, e in words if start <= (s + e) / 2 < end]


def chapters_of(manifest: bytes) -> list[tuple[float, float]]:
    return [(float(c["start"]), float(c["end"])) for c in json.loads(manifest)["chapters"]]


def compare_chapters(old: dict, new_copy: Path, chapter: int) -> list[Result]:
    after = chapters_of((new_copy / "film.json").read_bytes())
    if len(old["spans"]) != len(after):
        return [Result("chapters kept", "redo", False, f"{len(old['spans'])} chapters before, {len(after)} after")]
    found = []
    for i, (span, prints) in enumerate(zip(after, old["prints"]), 1):
        length, picture, share, loud = difference(prints, chapter_print(new_copy / "film.mp4", *span))
        measured = {"length": length, "picture": picture, "frames_changed": share, "sound": loud}
        detail = (f"chapter {i}: length changed {length:.2f} s, pictures differ {picture:.1f}/255 "
                  f"({share:.0%} of frames clearly), sound differs {loud:.0%}")
        if i != chapter:
            found.append(Result(f"chapter {i} is unchanged", "redo", length <= 0.25 and picture <= 4 and loud <= 0.15,
                                detail, measured))
            continue
        # A remake changes what is said or most of what is seen; a pad of silence is not one.
        said = words_in(old["words"], *old["spans"][i - 1]) != words_in(heard(new_copy / "film.mp4"), *span)
        found.append(Result(f"chapter {i} was remade", "redo", share >= 0.5 or said,
                            detail + f", words {'changed' if said else 'the same'}", measured))
    return found


def redo_run(run_dir: Path, chapter: int, note: str | None, cmd: str) -> dict:
    prior = load_run(run_dir)
    original = run_dir / prior["copy"]
    spans = chapters_of((original / "film.json").read_bytes())
    if not 1 <= chapter <= len(spans):
        raise Refused(f"the film has {len(spans)} chapters; there is no chapter {chapter}")
    # Everything about the old film is taken now, before the maker can touch anything.
    old = {"spans": spans, "prints": [chapter_print(original / "film.mp4", *s) for s in spans],
           "words": heard(original / "film.mp4")}
    if problem := verify(original, prior["hashes"]):
        raise Refused(problem)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    redo_dir = run_dir / f"redo-{stamp}-{chapter}-{secrets.token_hex(3)}"
    redo_dir.mkdir()
    argv = shlex.split(cmd) + ["redo", "--film", str(run_dir / "out"), "--chapter", str(chapter)] + (["--note", note] if note else [])
    load_verifier()
    tw = Tripwire()
    with timing_lock():
        tw.watch(run_dir, run_dir / "out", redo_dir / "maker.stderr.log", redo_dir / "result.json")
        rec = deliver(argv, run_dir / "out", redo_dir, tw)
        rec.update(run=str(redo_dir), topic=prior["topic"], cmd=cmd, subcommand="redo", chapter=chapter, note=note,
                   judged=False, registry=registry_text())
        if not rec["failure"]:
            try:
                rec["checks"] = as_dicts(compare_chapters(old, redo_dir / rec["copy"], chapter))
            except Exception as e:
                rec["failure"] = f"comparing chapters stopped: {type(e).__name__}: {e}"
        redone = rec.pop("checks", [])
        assess(rec, True, False)
        rec["checks"] = redone + rec.get("checks", [])
        return close(rec, tw)


# The claim ---------------------------------------------------------------------------------------

def claim_topics(topics_dir: Path, rng: random.Random) -> list[dict]:
    """The first six topic files by name, never run before; which three get five minutes is drawn."""
    files = sorted(Path(topics_dir).glob("*.toml"))
    if len(files) < 6:
        raise Refused(f"a claim needs six topic files; {topics_dir} has {len(files)}")
    topics = [read_topic(f, 1) for f in files[:6]]
    seen, keys = used(), [request_key(t["request"]) for t in topics]
    if stale := [t["name"] for t, k in zip(topics, keys) if k in seen]:
        raise Refused(f"already run by this verifier, so they cannot back a claim: {', '.join(stale)}")
    if len(set(keys)) < 6:
        raise Refused("two of the six topics ask the same thing")
    typing = {i for i, t in enumerate(topics) if t["typing"]}
    draws = [set(c) for c in itertools.combinations(range(6), 3)
             if not typing or (typing & set(c) and typing - set(c))]
    if not draws:
        raise Refused("typing topics must be able to fall in both the 1-minute and the 5-minute group")
    for i in rng.choice(draws):
        topics[i]["minutes"] = 5.0
    return topics


def git_state() -> dict:
    def git(*a):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True).stdout.strip()
    return {"revision": git("rev-parse", "HEAD"), "modified": bool(git("status", "--porcelain", "--", str(HERE)))}


def claim(topics_dir: Path, cmd: str, base: Path) -> dict:
    seed = int.from_bytes(os.urandom(8), "big")
    rng = random.Random(seed)
    topics = claim_topics(topics_dir, rng)
    folder = Path(base) / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-claim-{secrets.token_hex(3)}"
    folder.mkdir(parents=True)
    tw = Tripwire()
    with timing_lock():
        # Six timed runs back to back, so no maker works on a later film while an earlier one is judged.
        runs = [make_run(t, cmd, folder, "claim", tw) for t in topics]
        for rec in runs:
            close(assess(rec, True, True), tw)
        good = [i for i, r in enumerate(runs) if not r["failure"]]
        pairs = []
        for i, j in itertools.combinations(range(6), 2):  # all 15, measured and judged: any pair could share pictures
            if i in good and j in good:
                found = compare(runs[i], runs[j], with_judges=True)
                pairs.append({"a": runs[i]["topic"]["name"], "b": runs[j]["topic"]["name"], "judged": True,
                              "results": as_dicts(found)})
        runs = [close(rec, tw) for rec in runs]
    out = {"seed": seed, "cmd": cmd, "verifier": git_state(), "runs": runs, "pairs": pairs}
    save(out, folder / "claim.json")
    return out
