"""The voice as part of the cast: whether one paragraph sounds unlike the rest, and other takes of it.

  studio voice-check VIDEO --drift
        per paragraph of audio/narration.wav, a timbre vector from numpy alone (mean log energy in
        BANDS mel-spaced bands, the spectral centroid and the median pitch by autocorrelation); a
        paragraph whose distance from the film's median, in median absolute deviations per feature,
        exceeds DRIFT_MADS is a look ("listen to it beside its neighbours"). Synthesised voices can
        drift in accent or timbre from one request to the next. This measure is a hint at a different
        voice or setting, not at an accent: on one film's real accent drift (three paragraphs, twenty
        takes labelled by blind listening) it raised none of the seven drifting takes and one sound
        paragraph, though a drifting take sat farther from the film's voice than a sound one four
        times in five. For an accent, have a listener who can hear go through the paragraphs.
  studio takes VIDEO --paragraph ID [--count 3] [--fetch] [--yes]
        takes 0..count of the paragraph that begins at sentence ID (ElevenLabs: narration.json
        "retakes" and the seed, narration.py), which are cached, and with --fetch the missing ones,
        asking before spending as narrate does; the cached takes are written as audio files and laid
        out for a blind choice (`studio blind VIDEO takes-ID --tally`)
  studio takes VIDEO --paragraph ID --choose N
        record take N in narration.json retakes (0 is the first take); the next narrate uses it
"""
import base64
import json
from pathlib import Path

from . import timeline as tl

BANDS = 20          # mel bands in the timbre vector; enough to see spectral tilt without chasing phonemes
DRIFT_MADS = 4.0    # median absolute deviations from the film's median timbre past which a paragraph is a look; set so two paragraphs of one synthetic voice stay under it. One film's real accent drift scored 1.6 to 2.5 against a film median of 1.4, so no value of this number separates an accent
FRAME = 2048        # samples per analysis frame at the narration's rate
MIN_SECONDS = 1.0   # a paragraph shorter than this is too short to judge


def _np():
    import numpy as np
    return np


def features(x, sr):
    """The timbre vector of one stretch of audio."""
    np = _np()
    x = np.asarray(x, float)
    n = len(x) // FRAME
    frames = x[: n * FRAME].reshape(n, FRAME) * np.hanning(FRAME)
    loud = frames[np.sqrt((frames ** 2).mean(1)) > 1e-3] if n else frames
    if len(loud) == 0:
        return None
    spec = np.abs(np.fft.rfft(loud, axis=1)) ** 2
    freqs = np.fft.rfftfreq(FRAME, 1 / sr)
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    edges = 700 * (10 ** (np.linspace(mel(80), mel(min(8000, sr / 2)), BANDS + 1) / 2595) - 1)
    bands = [np.log(spec[:, (freqs >= a) & (freqs < b)].sum(1) + 1e-9).mean() for a, b in zip(edges, edges[1:])]
    total = spec.sum(1) + 1e-12
    centroid = float(((spec * freqs).sum(1) / total).mean())
    pitches = []
    lo, hi = int(sr / 400), int(sr / 60)
    for f in loud:
        ac = np.correlate(f, f, "full")[FRAME - 1:]
        if ac[0] <= 0:
            continue
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] > 0.3 * ac[0]:
            pitches.append(sr / lag)
    pitch = float(np.median(pitches)) if pitches else 0.0
    bands = np.array(bands) - np.mean(bands)           # spectral shape, not loudness
    return np.concatenate([bands, [np.log(centroid + 1), np.log(pitch + 1)]])


def drift(vectors):
    """{name: distance} of each vector from the median, each feature scaled by its median absolute deviation."""
    np = _np()
    names = [k for k, v in vectors.items() if v is not None]
    if len(names) < 3:
        return {}
    m = np.array([vectors[k] for k in names])
    med = np.median(m, 0)
    mad = np.median(np.abs(m - med), 0) + 1e-6
    scaled = np.abs(m - med) / mad
    return {k: float(np.sqrt((s ** 2).mean())) for k, s in zip(names, scaled)}


def paragraphs(t):
    """[(first sentence id, start, end)] of each paragraph, in video seconds."""
    out = []
    for s in t["tracks"]["narration"]:
        if out and out[-1][3] == (s["clip"], s.get("paragraph")):
            out[-1][2] = s["end"]
        else:
            out.append([s["id"], s["start"], s["end"], (s["clip"], s.get("paragraph"))])
    return [(a, b, c) for a, b, c, _ in out]


def check(video):
    import soundfile as sf
    video = Path(video)
    wav = video / "audio" / "narration.wav"
    if not wav.exists():
        raise SystemExit("no audio/narration.wav: run `studio narrate` first")
    audio, sr = sf.read(wav, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(1)
    t = tl.load(video)
    vectors = {pid: features(audio[int(a * sr): int(b * sr)], sr) if b - a >= MIN_SECONDS else None
               for pid, a, b in paragraphs(t)}
    far = drift(vectors)
    rows = []
    for pid, a, b in paragraphs(t):
        d = far.get(pid)
        if d is not None and d > DRIFT_MADS:
            rows.append({"check": "drift", "clip": pid.split("_")[0], "t": round(a, 2), "end": round(b, 2), "ok": True,
                         "severity": "warning", "paragraph": pid,
                         "detail": f"paragraph {pid} sounds unlike the rest ({d:.1f} deviations from the film's voice): "
                                   "listen to it beside its neighbours; `studio takes` makes another take. A quiet result here does not clear an accent"})
    return rows, far


def main_drift(args):
    rows, far = check(args.video)
    for r in rows:
        print(f"LOOK  {r['detail']}")
    print(f"{len(far)} paragraphs measured; {len(rows)} sound unlike the rest")
    return 0


def _chunk(S, paragraph):
    from . import narration as nr, script as sc
    for chunk, prev, nxt in nr.all_chunks(S, sc.load(S.video)):
        if chunk[0][0] == paragraph:
            return chunk, prev, nxt
    raise SystemExit(f"no paragraph begins at {paragraph}; `studio narrate VIDEO --list` lists the sentence ids")


def takes(video, paragraph, count=3, fetch=False, yes=False):
    """{take: cache file or None}: the cached takes written as audio and laid out blind."""
    from . import blind, narration as nr
    S = nr.Settings(video)
    if S.engine != "elevenlabs":
        raise SystemExit(f"takes are for synthesised narration from ElevenLabs; this video's engine is {S.engine}, "
                         "whose same text always gives the same audio")
    chunk, prev, nxt = _chunk(S, paragraph)
    tags = nr.delivery_tags(S)
    text = nr.voiced(chunk, tags)[0]
    saved = dict(S.retakes)
    files = {}
    for n in range(count + 1):
        S.retakes = {**saved, paragraph: n}
        if fetch:
            nr.eleven_fetch(S, [(chunk, prev, nxt)], yes, tags)
        f = nr.eleven_request(S, text, prev, nxt, n)[1]
        files[n] = f if f.exists() else None
    S.retakes = saved
    have = {n: f for n, f in files.items() if f}
    if len(have) >= 2:
        out = Path(video) / "research" / "takes" / paragraph
        out.mkdir(parents=True, exist_ok=True)
        items = {}
        for n, f in have.items():
            mp3 = out / f"take{n}.mp3"
            mp3.write_bytes(base64.b64decode(json.loads(f.read_text())["audio_base64"]))
            items[f"take{n}"] = mp3
        name = f"takes-{paragraph}-" + "-".join(map(str, sorted(have)))
        if not blind.folder(video, name).exists():
            blind.make(video, name, [blind.Item(paragraph, items)],
                       question="Which take sounds most like the same narrator as the rest of the film, with the clearest delivery?")
    return files


def choose(video, paragraph, n):
    f = Path(video) / "narration.json"
    cfg = json.loads(f.read_text()) if f.exists() else {}
    retakes = {k: v for k, v in cfg.get("retakes", {}).items() if k != paragraph}
    if n:
        retakes[paragraph] = n
    cfg["retakes"] = retakes
    if not retakes:
        cfg.pop("retakes")
    f.write_text(json.dumps(cfg, indent=1) + "\n")


def main_takes(args):
    if args.choose is not None:
        choose(args.video, args.paragraph, args.choose)
        print(f"{args.paragraph}: take {args.choose} recorded in narration.json; `studio narrate` uses it")
        return 0
    files = takes(args.video, args.paragraph, args.count, args.fetch, args.yes)
    for n, f in files.items():
        print(f"take {n}: " + (f"cached ({f.name})" if f else "not fetched" + ("" if args.fetch else "; --fetch fetches it")))
    if sum(1 for f in files.values() if f) >= 2:
        print(f"laid out for a blind choice in {Path(args.video) / 'research' / 'blind'}; then `studio takes VIDEO --paragraph {args.paragraph} --choose N`")
    return 0
