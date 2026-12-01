"""The words, spoken: a voice kept warm between films, one sentence in, audio and word times out.

The voice is Kokoro-82M without torch: misaki turns the text into the sounds to speak, and
onnxruntime runs the timestamped export, which also says how long it made each sound, so word times
come with the audio. A pool of warm workers sits behind a Unix socket and outlives each film (a named
warm helper, verifier/INTERFACE.md); `speak` starts it on first use. The pool keeps a loaded model and
nothing else: spoken sentences are kept only in the folder of the film they were spoken for.
"""
from __future__ import annotations

import fcntl, hashlib, json, os, re, socket, struct, subprocess, sys, threading, time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

RATE = 24_000  # samples a second, the voice's own
VOICE = "af_heart"
SPEED = 0.95  # the old Studio's pace for this voice, the one its owner settled on; at 1.0 the fastest
              # fifteen words of five-minute films ran 273 a minute, faster than a person explaining
ONNX_REPO, ONNX_REV = "onnx-community/Kokoro-82M-v1.0-ONNX-timestamped", "dd4401a9add81ac692d20e240d22ec9dda82cc29"
KOKORO_REPO, KOKORO_REV = "hexgrad/Kokoro-82M", "f3ff3571791e39611d31c381e3a41a3af07b4987"
STEP = 600  # samples per unit of the predicted durations: the decoder makes 600 samples (25 ms) per unit
THREADS = 4  # per worker: a sentence of 6 s needs 3-4 threads to come back fast (spikes/voice.md)
# Ten workers of four threads was the best pool on 40 hardware threads; keep that ratio elsewhere.
WORKERS = max(1, len(os.sched_getaffinity(0)) // THREADS)
IDLE = 1800  # s; a pool nobody has asked for in half an hour gives its memory back
# The pool's socket, start lock and log; never audio, which belongs to the film it was spoken for.
HOME = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "visually-explain" / "voice"
# A server started from older code would answer with older audio, so the socket is named by the code.
CODE = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:10]
SOCKET = HOME / f"pool-{CODE}.sock"
QUIET = 10 ** (-50 / 20)  # the edges of a sentence: where the voice first and last rises above -50 dBFS
# Word starts from the durations come late against where the sound rises in the waveform: 36 ms on
# average, median 40, over 60 words that follow a silence in 24 sentences (~/drafts/studio-rewrite/
# build/words/q3_measure.py). Moved back by 40 ms, 50 of the 60 land within one frame (33 ms).
LAG = 0.040
# A word before a pause is given the pause's breath as well: its predicted end runs up to 370 ms past
# its last sound. Ends are pulled back to where the sound falls below this, relative to the loudest.
FALL = 10 ** (-35 / 20)
HOP = RATE // 100  # 10 ms windows for that level


@dataclass(frozen=True)
class Spoken:
    samples: np.ndarray  # mono float32 at RATE, starting at the first sound and ending at the last
    starts: tuple[float, ...]  # one per word of the sentence, seconds from the first sample
    ends: tuple[float, ...]

    @property
    def seconds(self) -> float:
        return len(self.samples) / RATE


def speak(text: str, words: tuple[str, ...], keep: Path) -> Spoken:
    """Speak one sentence and say when each of `words` (story.Sentence.words) starts and ends.
    The same text gives the same Spoken: the voice's own output is kept in `keep` (the film's own
    cache) under a key made from the text, the voice and the model revisions, so a redo speaks only the
    sentences that changed. Call it from many threads at once to speak many sentences at once: each
    call is one request to the pool."""
    key = hashlib.sha256(json.dumps([text, VOICE, SPEED, ONNX_REV, KOKORO_REV]).encode()).hexdigest()
    path = keep / f"{key[:40]}.npz"
    try:
        with np.load(path) as z:
            audio, tokens = z["audio"], [tuple(t) for t in json.loads(str(z["tokens"]))]
    except (FileNotFoundError, ValueError, KeyError, OSError):
        audio, tokens = _ask(text)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
        with open(tmp, "wb") as f:
            np.savez(f, audio=audio, tokens=json.dumps(tokens))
        os.replace(tmp, path)
    samples, tokens = finish(audio, tokens)
    starts, ends = align(text, words, tokens)
    return Spoken(samples, starts, ends)


def finish(audio: np.ndarray, tokens: list) -> tuple[np.ndarray, list]:
    """Cut the silence the voice leaves at both edges, and true the token times to the sound."""
    loud = np.flatnonzero(np.abs(audio) > QUIET)
    a, b = (int(loud[0]), int(loud[-1]) + 1) if len(loud) else (0, len(audio))
    level = np.sqrt(np.mean(np.pad(audio, (0, -len(audio) % HOP)).reshape(-1, HOP) ** 2, axis=1))
    sounding = level > FALL * level.max(initial=0)
    out = []
    for t, s, e in tokens:
        s = s - LAG
        k = min(int(e * RATE) // HOP, len(level))
        while k > int(s * RATE) // HOP + 1 and not sounding[k - 1]:
            k -= 1
        e = min(e - LAG, k * HOP / RATE)
        clamp = lambda x: min(max(x - a / RATE, 0.0), (b - a) / RATE)
        # The cut is where the first word's sound begins; its predicted start runs up to 60 ms past it.
        out.append((t, clamp(s) if out else 0.0, max(clamp(e), clamp(s))))
    return audio[a:b].copy(), out


def spans(text: str, pieces) -> list:
    """Where each piece sits in text, in order, as (start, end) character offsets or None. A piece
    matches by its letters and digits alone, so "SYN-ACK" finds "synack" and "*term*" finds "term"."""
    out, at, low = [], 0, text.lower()
    for p in pieces:
        key = re.sub(r"[\W_]", "", p.lower()) or p.strip()
        m = re.compile(r"[\W_]*?".join(map(re.escape, key))).search(low, at) if key else None
        out.append((m.start(), m.end()) if m else None)
        at = m.end() if m else at
    return out


def align(text: str, words, tokens) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Each of the story's words timed by the voice's tokens it overlaps in the text. The two splits
    differ ("hash("cat")" is one word and three tokens; "$4.99" is two tokens), so they meet on
    character offsets. A word the voice says nothing for ("=" read as part of a neighbour) takes the
    moment between its neighbours."""
    tok = [(sp, s, e) for sp, (_, s, e) in zip(spans(text, [t[0] for t in tokens]), tokens) if sp]
    starts, ends, last = [], [], 0.0
    for sp in spans(text, words):
        hit = [(s, e) for (a, b), s, e in tok if sp and a < sp[1] and sp[0] < b]
        if hit:
            last = max(e for _, e in hit)
            starts.append(min(s for s, _ in hit))
            ends.append(last)
        else:
            nxt = [s for (a, _), s, _ in tok if sp and a >= sp[1]]
            starts.append(min(nxt, default=last))
            ends.append(starts[-1])
    return tuple(starts), tuple(ends)


# --- the voice, inside a worker -----------------------------------------------------------------------

class Voice:
    def __init__(self, threads: int = THREADS):
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from misaki import en, espeak
        self.g2p = en.G2P(trf=False, british=False, fallback=espeak.EspeakFallback(british=False), unk="")
        get = hf_hub_download
        self.vocab = json.loads(Path(get(KOKORO_REPO, "config.json", revision=KOKORO_REV)).read_text())["vocab"]
        self.styles = np.fromfile(get(ONNX_REPO, f"voices/{VOICE}.bin", revision=ONNX_REV), np.float32).reshape(-1, 1, 256)
        so = ort.SessionOptions()
        so.intra_op_num_threads, so.inter_op_num_threads = threads, 1
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.sess = ort.InferenceSession(get(ONNX_REPO, "onnx/model.onnx", revision=ONNX_REV), so,
                                         providers=["CPUExecutionProvider"])

    def __call__(self, text: str) -> tuple[np.ndarray, list]:
        """The raw audio, and each spoken token as (text, start s, end s): the boundaries of its own
        sounds in the durations the audio was made from (KPipeline's join_timestamps starts a word
        half way through the space before it instead)."""
        _, tokens = self.g2p(text)
        chars = []  # (phoneme, index of its token; -1 for a space)
        for k, t in enumerate(tokens):
            chars += [(p, k) for p in t.phonemes or ""]
            chars += [(" ", -1)] if t.whitespace else []
        while chars and chars[-1][0] == " ":
            chars.pop()
        while chars and chars[0][0] == " ":
            chars.pop(0)
        assert chars, f"nothing to say: {text!r}"
        parts, kept, starts, ends = [], [], [], []
        while chars:  # the model takes 510 sounds at most; a long run of spelled-out letters goes in pieces
            cut = len(chars) if len(chars) <= 510 else max((j for j in range(1, 510) if chars[j][0] == " "), default=510)
            piece = [c for c in chars[:cut] if c[0] in self.vocab]
            ids = [0, *(self.vocab[p] for p, _ in piece), 0]  # the style follows the unfiltered length, as KPipeline's
            audio, dur = self.sess.run(None, {"input_ids": np.array([ids], np.int64), "style": self.styles[cut - 1],
                                              "speed": np.array([SPEED], np.float32)})
            edge = np.cumsum(np.round(dur[0]).astype(int)) * STEP / RATE + sum(map(len, parts)) / RATE
            kept, starts, ends = kept + piece, [*starts, *edge[:len(piece)]], [*ends, *edge[1:len(piece) + 1]]
            parts, chars = parts + [audio[0].astype(np.float32)], chars[cut:]
        out = []
        for k, t in enumerate(tokens):
            at = [j for j, (p, i) in enumerate(kept) if i == k and p not in ';:,.!?—…"()“”']
            if at:
                out.append((t.text, float(starts[at[0]]), float(ends[at[-1]])))
        return np.concatenate(parts), out


# --- the pool: a server on a Unix socket, and the client side of it ---------------------------------

_voice = None


def _warm():
    global _voice
    try:
        _voice = Voice()
        _voice("A warm voice answers the first sentence of a film as fast as the last.")
    except Exception as e:  # raised, the pool would start the worker again forever and never answer
        _voice = e


def _say(text):
    if isinstance(_voice, Exception):
        return b"", f"the voice could not start: {_voice!r}"
    try:
        audio, tokens = _voice(text)
        return audio.tobytes(), tokens
    except Exception as e:  # the client says what went wrong instead of finding the connection closed
        return b"", f"the voice could not speak {text!r}: {e!r}"


def serve():
    """Run the pool until nobody has asked for anything in IDLE seconds, or its socket is removed."""
    import multiprocessing
    import socketserver
    pool = multiprocessing.get_context("spawn").Pool(WORKERS, _warm)
    seen = [time.monotonic()]

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            seen[0] = time.monotonic()
            audio, tokens = pool.apply(_say, (json.loads(self.rfile.readline()),))
            head = json.dumps(tokens).encode()
            self.wfile.write(struct.pack("<II", len(head), len(audio)) + head + audio)
            seen[0] = time.monotonic()
            if str(tokens).startswith("the voice could not start"):
                SOCKET.unlink(missing_ok=True)  # the next film starts a fresh pool, which may well start

    SOCKET.unlink(missing_ok=True)
    server = socketserver.ThreadingUnixStreamServer(str(SOCKET), Handler)  # closing it waits for the requests in hand
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while time.monotonic() - seen[0] < IDLE and SOCKET.exists():
        time.sleep(10)
    SOCKET.unlink(missing_ok=True)
    time.sleep(1)  # a film that connected just before the socket went is still taken in
    server.shutdown()
    server.server_close()
    pool.terminate()


def start() -> None:
    """Have the pool running, starting it if need be, and return once it answers. A film calls this first
    thing, in a thread, so its first sentence does not wait the 13 s a cold pool takes."""
    _connect().close()


def _ask(text: str) -> tuple[np.ndarray, list]:
    with _connect() as s, s.makefile("rwb") as f:
        f.write(json.dumps(text).encode() + b"\n")
        f.flush()

        def read(n):  # a reply cut short must never be taken, and cached, as a shorter sentence
            if len(b := f.read(n)) < n:
                raise RuntimeError(f"the voice pool stopped mid-reply; see {HOME / 'pool.log'}")
            return b
        n, m = struct.unpack("<II", read(8))
        tokens = json.loads(read(n))
        if isinstance(tokens, str):
            raise RuntimeError(tokens)
        return np.frombuffer(read(m), np.float32).copy(), [tuple(t) for t in tokens]


def _connect() -> socket.socket:
    """A connection to the pool, starting it first when it is not running. One process starts it;
    the others wait on the lock and then find it running."""
    def attempt():
        s = socket.socket(socket.AF_UNIX)
        try:
            s.connect(str(SOCKET))
            return s
        except OSError:
            s.close()

    if s := attempt():
        return s
    HOME.mkdir(parents=True, exist_ok=True)
    with open(HOME / "start.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if s := attempt():
            return s
        with open(HOME / "pool.log", "ab") as log:
            subprocess.Popen([sys.executable, "-m", "film.words"], cwd=Path(__file__).parents[1],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        deadline = time.monotonic() + 120  # a cold pool answers in 15 s; a busy machine is slower
        while not (s := attempt()):
            if time.monotonic() > deadline:
                raise RuntimeError(f"the voice pool did not start in 120 s; see {HOME / 'pool.log'}")
            time.sleep(0.05)
        return s


if __name__ == "__main__":
    from film.words import serve as run  # the workers must find these functions under the module's name
    run()
