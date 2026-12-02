"""Decide every standard that a measurement of the finished film can decide.

Nothing the maker declares is trusted until the audio or the pixels confirm it: sentence times are
compared with the words the verifier heard itself, terms with what it heard and read on screen,
sounds with the effects stem, the film's own mix and the picture. Every number below is a limit with
its reason in CHECKS.md, and the fixture that proves it.
"""
from __future__ import annotations

import dataclasses
import hashlib
import re
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

import media
from model import Film, Result

# delivery
MIN_FPS, MIN_RATE, AV_SLACK, MAX_JITTER = 29.97, 24000, 0.5, 0.002
MIN_LENGTH, WORDS_PER_MINUTE = 0.95, 110
MIN_DETAIL = 0.15  # median share of edge contrast a half-size round trip loses, per drawn region
RHYTHM_CELL, RHYTHM_EVENTS, RHYTHM_LOCK, RHYTHM_SHARE = 0.05, 6, 0.9, 0.5
EMPTY, EMPTY_RUN = 0.002, 0.5  # share of the frame drawn; seconds of speech over an empty picture
EDGE = 0.05  # seconds of slack in manifest times
# words
MAX_WER, MAX_SENTENCE_WER = 0.15, 0.5
TIME_TOL, TIME_SHARE, SNAP = 0.3, 0.95, 0.4
ABOUT_WORDS, REPEAT_N, REPEAT_WORDS, REPEAT_PICTURES, REPEAT_APART, REPEAT_RUN = 2, 8, 0.2, 0.3, 10.0, 3
# room to breathe
MAX_WPM, MAX_STRETCH_WPM, STRETCH_WORDS, PAUSE = 240, 265, 15, 0.25
GAP, GAP_SHARE, REST, REST_EVERY, MAX_COVER = 0.25, 0.9, 1.0, 35.0, 0.85
DEAD_AIR, MIN_COVER = 4.0, 0.5
# picture and attention
MOVE, MOVED_SHARE, FROZEN = 1e-4, 0.8, 8.0
CELL_ACTIVE, CELL_DRAWN, APART, SPLIT_WINDOW, SPLIT_SHARE = 0.02, 0.02, 3, 1.0, 0.6
# sound
FRAME = 1 / 30
SEEN, MIN_KEYS, PRESENT_Z, PRESENT_GAIN, PRESENT_LAG, PRESENT_SHARE, STEM_SILENT = 5e-5, 10, 6.0, (0.6, 1.6), 0.003, 0.95, -50.0
QUIET_BELOW = 30  # dB under the speech level
# speech, from the trained detector (media.speech_probs), and each sentence heard alone (media.rehear)
VAD_SPEECH = 0.5  # a 32 ms window at or above this is speech: Kokoro and espeak speech reach 0.98, nothing else
                  # measured (keys, whoosh, white or smoothed noise, tones 50 Hz-1 kHz, hum, chords) passes 0.37
VAD_KEEP = 0.1    # next to speech, a window this high is still speech: Silero comes up through 0.1-0.5 on an onset
VAD_BRIDGE = 0.15  # a dip shorter than this inside speech is a stop consonant's closure, as in hear()
ONSET_REACH = 0.25  # loud audio running into speech (dips under VAD_BRIDGE allowed) counts as its onset this
                    # far: Silero gives the first windows of a real onset 0.005-0.1, no more than noise, for up
                    # to 0.2 s on Kokoro's weak first words ("A fluid", "The cold", "Squeezing")
ALONE = 0.3  # share of a detected stretch's windows that must be speech when the stretch is heard alone (0.69-1.0 real, 0.0 buzz)
REHEAR_PAD = TIME_TOL + 0.1  # a span declared up to the tolerance late still holds its first word, and the
                             # recogniser gets 0.1 s of lead-in to hear it whole
# soft first words (soft_onsets), in seconds: an island of sound has no silence of SOFT_GAP inside it ("Raft"
# has a 0.02 s closure) and is heard alone at most SOFT_MOST of it ("Raft" 0.38 s, "Third" 0.28 s), with SOFT_LEAD
# of the audio before it; it may end SOFT_PAUSE before the speech it leads into (a comma's pause), and the
# islands taken back from one stretch reach at most SOFT_REACH before it
SOFT_GAP, SOFT_MOST, SOFT_LEAD, SOFT_PAUSE, SOFT_REACH = 0.05, 0.5, 0.16, 1.0, 2.0
EDGE_JOIN = 0.08  # a misheard edge word must run into the next word with no gap this long: Kokoro and espeak
                  # join words with less; a word said apart, with a rest, does not
UNITS = {"nm": "nanometer", "mm": "millimeter", "cm": "centimeter", "km": "kilometer", "kg": "kilogram",
         "kj": "kilojoule", "ms": "millisecond", "hz": "hertz", "khz": "kilohertz", "mhz": "megahertz",
         "ghz": "gigahertz"}  # written forms of a spoken unit the recogniser may use
LUFS, MAX_TRUE_PEAK, MAX_CLIPPED = (-20.0, -12.0), 1.0, 1e-4
# cast
SAME_IOU, SAME_SHARE, SAME_ASPECT = 0.7, 0.5, 1.25  # fail above half shared

STOP = set("""a an the and or but of to in on at by for with from into onto about as is are was were be been being it its
this that these those what why how when where which who whom whose do does did can could should would will shall may might
must not no yes than then there here so such very just only also each every some any all more most other our your their
his her my me we you they them us i he she explain explains explained explaining show shows showing describe describes
walk through work works working make makes film video minute minutes second seconds short simple simply use using used
like one two get gets let lets happen happens happening""".split())


@dataclass
class Heard:
    words: list  # [(word, start, end)] normalised, as heard, snapped to the voice
    spans: list  # per sentence (start, end) heard, or None
    counts: list  # per sentence: heard words aligned to it
    errors: list  # per sentence: substitutions, deletions and insertions
    sizes: list  # per sentence: declared words
    speech: list  # [(start, end)] where someone is speaking
    env: np.ndarray  # audio level in dB, 10 ms steps
    said: list = field(default_factory=list)  # [(word, start, end)] as plain_words() writes them, snapped like words


def run_checks(film: Film) -> list[Result]:
    m = holes_heard(film, media.measure(film.video, film.work))
    h = hear(film, m)
    return [check(film, m, h) for check in CHECKS]


WORD_MOST = 1.8  # s: no word of the narration lasts longer (the 16 real films, each heard at 9 shifts: a number,
                 # 1.64 s); a word the whole-film pass stretches further marks where it lost its place (2.7 s over
                 # a pause, 7.6 and 8.1 s over dropped sentences), and covers nothing
HOLE_COVER = 0.1  # a stretch of speech whose words cover less of it than this is a hole: over those 144 hearings,
                  # covered stretches run from 0.26 up, the dropped ones are under 0.1
HOLE_GAP = 1.0  # s: so is a stretch with a run this long that no word covers (a sentence dropped but for a word;
                # elsewhere the longest such run is 0.82 s)
LOST_COVER, LOST_GAP = 0.5, 0.5  # under a word stretched past WORD_MOST, a stretch covered less than this, or
                                 # with a run this long (s) uncovered, is thin enough to count as dropped


def holes(film, m, h) -> tuple[list[int], tuple]:
    """The declared sentences holding a hole in the whole-film transcript: a stretch of detected speech in
    the sentence that the transcript's words (none longer than WORD_MOST) cover less than HOLE_COVER of,
    or leave a run of HOLE_GAP uncovered; and every sentence a word longer than WORD_MOST lies over.
    The recogniser decodes the film in 30 s windows, and where a window ends on a timestamp inside speech
    it can skip to after it, writing nothing there or one word stretched over seconds (DISCLOSED.md,
    seventh fix). Returns the sentences and owned()'s stretches, sounding audio and owners."""
    segs, sounding, owner = owned(film, m, h)
    words = [(s, e) for _, s, e in m.words if e - s <= WORD_MOST]
    out = set()
    thin = set()
    for (a, b), k in zip(segs, owner):
        if k < 0:
            continue
        iv, cur, got, gap = sorted((max(s, a), min(e, b)) for s, e in words if e > a and s < b), a, 0.0, 0.0
        for s, e in iv:
            gap = max(gap, s - cur)
            s = max(s, cur)
            if e > s:
                got, cur = got + e - s, e
        gap = max(gap, b - cur)
        if got < HOLE_COVER * (b - a) or gap >= HOLE_GAP:
            out.add(k)
        elif got < LOST_COVER * (b - a) or gap >= LOST_GAP:
            thin.add(k)
    # A word stretched past WORD_MOST shows where the pass lost its place: a sentence it lies over is heard
    # alone when its own words are thin there too (shared-secret-5m-1710b9 heard 0.25 s later: "at" over 7.6
    # s, and a sentence beside it 38% covered, 0.98 s uncovered, failed). A sentence its words cover well
    # keeps them, so a correct whole-film hearing is never traded for one heard alone (the targeted review).
    for _, s, e in m.words:
        if e - s > WORD_MOST:
            out |= {k for k, x in enumerate(film.sentences) if x.start < e and s < x.end and k in thin}
    return sorted(out), (segs, sounding, owner)


def holes_heard(film, m) -> "media.Media":
    """The measurement with each hole filled: in a sentence holding a hole, the whole-film words are
    replaced by the words the recogniser hears in its span alone (as "sentence times are true" hears it),
    as it wrote them. Everywhere else the whole-film transcript stands; the better of the two is never
    taken. Every check that reads the words then reads these."""
    found, (segs, sounding, owner) = holes(film, m, hear(film, m))
    if not found:
        _FILLED.clear()
        _FILLED[id(m)] = []  # looked at, nothing to fill
        return m
    alone = heard_alone(film, m, segs, owner, sounding, raw=True)
    spans = [(film.sentences[k].start, film.sentences[k].end) for k in found]
    new = [w for k in found for w in alone[k]]
    # a whole-film word goes when it lies in a hole sentence's span, is stretched over one, or is the same word
    # heard alone at the same time (overlapping it): each word said is counted once, and no other word goes
    kept = [w for w in m.words if not any(a <= (w[1] + w[2]) / 2 <= b or (w[2] - w[1] > WORD_MOST and w[1] < b and w[2] > a)
                                          for a, b in spans)
            and not any(w[1] < e and w[2] > s and plain_words(x) == plain_words(w[0]) for x, s, e in new)]
    out = dataclasses.replace(m, words=sorted(kept + new, key=lambda w: w[1]))
    _FILLED.clear()
    _FILLED[id(out)] = found  # for voice_says to report
    return out


_FILLED: dict = {}


# --- hearing ---------------------------------------------------------------------------------------

NUMBER_WORDS = set("""zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion
point""".split())


def words(text: str) -> list[str]:
    """Lower-case words. A number is one token '#' however it is written or spoken ('1990', 'nineteen
    ninety', '1,024', 'ten twenty-four'): recognisers and makers write numbers differently, and a
    wrong number is the judges' business, not a transcription error."""
    text = text.lower().replace("%", " percent ").replace("&", " and ")
    text = re.sub(r"\d+(?:[.,^]\d+)*", " # ", text.replace("-", " "))
    out = []
    for w in re.findall(r"#|[a-z]+(?:'[a-z]+)?", text):
        w = "#" if w in NUMBER_WORDS else w
        if not (w == "#" and out and out[-1] == "#"):
            out.append(w)
    return out


# Written forms the pinned recogniser uses for spoken words, each seen on real speech (CHECKS.md,
# "Written forms"), turned back into the words before words() reads them, in what was heard and in
# what was declared alike: a declared "4 °C" is "four degrees Celsius", and a voice that says less
# fails. words() already reads "%" as "percent" and "&" as "and", on both sides.
WRITTEN = ((re.compile(r"°\s*c\b", re.I), " degrees celsius "),  # "4°C." for "4 degrees Celsius" (a real film)
           (re.compile("°"), " degrees "),  # "4°." for "4 degrees" (the same film)
           (re.compile(r"\$\s*(\d[\d,.]*)"), r" \1 dollars "))  # "$5." for "five dollars" (Kokoro, espeak)


def spoken(text: str) -> str:
    """The text with its written forms read back as the words said."""
    for pattern, said in WRITTEN:
        text = pattern.sub(said, text)
    return text


def said_words(text: str) -> list[str]:
    """Declared text as words() reads it, written forms read back."""
    return words(spoken(text))


def heard_words(word: str) -> list[str]:
    """One word the recogniser wrote, as words() reads it, written forms read back. A word it wrote in
    capitals ("UUU", "GUU", "UG") stays in capitals: spelled() takes only those for letters said one
    by one, never a word said whole ("cat")."""
    ws = words(spoken(word))
    return [w.upper() for w in ws] if re.fullmatch(r"[A-Z]{2,}", re.sub(r"[^A-Za-z]", "", word)) else ws


def capitals(text: str) -> set[str]:
    """The declared words written in capitals ("GUU", "TCP"), in words() form, and never otherwise:
    "CAT means cat." holds the word "cat" said whole, so no "CAT" in it may stand for letters."""
    ws = re.findall(r"[A-Za-z]+", text)
    return {w.lower() for w in ws if len(w) > 1 and w.isupper()} - {w.lower() for w in ws if not w.isupper()}


def spelled(ref: list[str], hyp: list, caps: set[str]) -> list:
    """The heard words, in lower case, with letters said one by one matched to the same letters written
    joined in capitals, either way round: "GUU" heard where the text has "G U U" becomes "g" "u" "u",
    and "g" "u" "u" heard where the text has "GUU" (one of `caps`) becomes "guu". The same letters in
    the same order, nothing else: "cat" heard, or declared, is a word, not three letters."""
    vocab, runs_ = set(ref), {}
    k = 0
    while k < len(ref):  # every stretch of two or more single letters in the text, by its letters joined
        j = k
        while j < len(ref) and len(ref[j]) == 1 and ref[j].isalpha():
            j += 1
        for a in range(k, j):
            for b in range(a + 2, j + 1):
                runs_.setdefault("".join(ref[a:b]), ref[a:b])
        k = max(j, k + 1)
    out, i = [], 0
    while i < len(hyp):
        w, a, b = hyp[i]
        if w.isupper() and w.lower() in runs_ and w.lower() not in vocab:
            out += [(x, a, b) for x in runs_[w.lower()]]
            i += 1
            continue
        j = i
        while j < len(hyp) and len(hyp[j][0]) == 1 and hyp[j][0].isalpha():
            j += 1
        # a word the text has both joined and spelled out is left as heard: either reading is a guess
        n = next((n for n in range(j, i + 1, -1)
                  if (x := "".join(h[0] for h in hyp[i:n]).lower()) in caps and x in vocab and x not in runs_), None)
        if n:
            out.append(("".join(h[0] for h in hyp[i:n]).lower(), a, hyp[n - 1][2]))
            i = n
        else:
            out.append((w.lower(), a, b))
            i += 1
    return out


def plain_words(text: str) -> list[str]:
    """Lower-case words as written, a hyphen read as a space, numbers left alone: a term is a name, and
    "point" in "boiling point" is not a number."""
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower().replace("-", " "))


def align(ref: list[str], hyp: list[str]) -> list[tuple[int | None, int | None]]:
    """Levenshtein alignment as (ref index, hyp index) pairs; None on one side is a deletion or insertion."""
    R, H = len(ref), len(hyp)
    hyp_arr = np.array(hyp, dtype=object)
    D = np.zeros((R + 1, H + 1), np.int32)
    D[0] = np.arange(H + 1)
    cols = np.arange(H + 1)
    for i in range(1, R + 1):
        t = np.empty(H + 1, np.int32)
        t[0] = i
        t[1:] = np.minimum(D[i - 1, 1:] + 1, D[i - 1, :-1] + (hyp_arr != ref[i - 1]))
        D[i] = np.minimum.accumulate(t - cols) + cols  # insertions run along the row
    pairs, i, j = [], R, H
    while i or j:
        if i and j and D[i, j] == D[i - 1, j - 1] + (ref[i - 1] != hyp[j - 1]):
            pairs.append((i - 1, j - 1)); i -= 1; j -= 1
        elif i and D[i, j] == D[i - 1, j] + 1:
            pairs.append((i - 1, None)); i -= 1
        else:
            pairs.append((None, j - 1)); j -= 1
    return pairs[::-1]


def level_db(x: np.ndarray, hop: int) -> np.ndarray:
    if not len(x):
        return np.zeros(0)
    return 10 * np.log10(np.mean(x[: len(x) // hop * hop].reshape(-1, hop) ** 2, axis=1) + 1e-10)


def hear(film: Film, m: media.Media) -> Heard:
    ref, owner = [], []
    for k, s in enumerate(film.sentences):
        ws = said_words(s.text)
        ref += ws
        owner += [k] * len(ws)
    caps = capitals(" ".join(s.text for s in film.sentences))
    hyp = spelled(ref, [(w, s, e) for word, s, e in m.words for w in heard_words(word)], caps)
    n = len(film.sentences)
    got, errors, counts, ref_of = [[] for _ in range(n)], [0] * n, [0] * n, {}
    last = 0
    for r, j in align(ref, [w for w, _, _ in hyp]):
        k = owner[r] if r is not None else last
        last = k
        if r is None or j is None or ref[r] != hyp[j][0]:
            errors[k] += 1
        if r is not None and j is not None:
            got[k].append(j)
            ref_of[j] = {ref[r]}
            counts[k] += 1
    env = level_db(m.audio, media.SR // 100)
    level = np.percentile(env[[int(s * 100) for _, s, _ in hyp if int(s * 100) < len(env)]], 90) if hyp else -20
    loud = env > level - 35
    for a, b in runs(~loud):  # a stop consonant's closure (the p in "stops") is silence inside a word
        if a and b < len(loud) and b - a < 15:
            loud[a:b] = True
    on, off = (np.array(x, float) / 100 for x in zip(*runs(loud))) if loud.any() else (np.zeros(0), np.zeros(0))

    def snap(s: float, e: float) -> tuple[float, float]:
        # Whisper starts a word early or late and ends it early; sound contiguous with a word is that
        # word (within 0.4 s), so the voice's own first syllable is never taken for another sound.
        inside = np.flatnonzero((off > s) & (on <= e))
        if len(inside):
            begins = on[inside][on[inside] > s]  # whisper also stretches a word back over a pause
            s = begins[-1] if len(begins) else max(on[inside[0]], s - SNAP)
            e = min(off[inside[-1]], e + SNAP)
        return s, e

    hyp = [(w, *snap(s, e)) for w, s, e in hyp]
    said = [(w, *snap(s, e)) for word, s, e in m.words for w in plain_words(word)]
    # Time a sentence by its words heard exactly where there are any: a substituted word at a sentence
    # edge is often the neighbour's word aligned across the boundary.
    exact = [[j for j in g if hyp[j][0] in ref_of[j]] or g for g in got]
    spans = [(hyp[min(g)][1], hyp[max(g)][2]) if g else None for g in exact]
    speech = merge([(s - 0.08, e + 0.08) for _, s, e in hyp])
    return Heard(hyp, spans, counts, errors, [owner.count(k) for k in range(n)], speech, env, said)


def merge(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def ok(name, standard, bad: list[str], good: str, **measured) -> Result:
    return Result(name, standard, not bad, "; ".join(bad[:3]) if bad else good, measured)


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """(start, end) index pairs of the True runs in a boolean array."""
    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def frames_in(m, spans, fps) -> np.ndarray:
    mask = np.zeros(len(m.change), bool)
    for s, e in spans:
        mask[max(int(s * fps), 0):max(int(np.ceil(e * fps)), 0)] = True
    return mask


# --- delivery ----------------------------------------------------------------------------------------

def plays(film, m, h):
    p, bad = m.probe, []
    if (p["width"], p["height"]) != (1920, 1080):
        bad.append(f"picture is {p['width']}x{p['height']}; render at 1920x1080")
    if p["fps"] < MIN_FPS:
        bad.append(f"{p['fps']:.2f} frames a second; render at 30")
    if not p["audio"] or p["rate"] < MIN_RATE:
        bad.append(f"audio track {'missing' if not p['audio'] else str(p['rate']) + ' Hz'}; mux the voice at 24 kHz or more")
    if abs(p["vdur"] - p["adur"]) > AV_SLACK:
        bad.append(f"video is {p['vdur']:.2f} s and audio {p['adur']:.2f} s; trim them to the same length")
    return ok("plays as a film", "delivery", bad, f"1920x1080 at {p['fps']:.2f} fps, {p['rate']} Hz audio",
              **{k: p[k] for k in ("width", "height", "fps", "vdur", "adur", "rate")})


def streams(film, m, h):
    p, bad = m.probe, []
    if p["videos"] != 1 or p["audios"] != 1:
        bad.append(f"{p['videos']} video and {p['audios']} audio streams; deliver exactly one of each")
    if p["start"] > 0.5 / max(p["fps"], 1) or p["jitter"] > MAX_JITTER:
        bad.append(f"frame times start at {p['start']:.3f} s and stray {p['jitter'] * 1000:.1f} ms from even spacing; "
                   "encode at a constant 30 fps from zero")
    return ok("one stream each, constant frame rate", "delivery", bad, "one video and one audio stream, frames evenly spaced",
              videos=p["videos"], audios=p["audios"], start=p["start"], jitter=p["jitter"])


def long_enough(film, m, h):
    dur, heard = m.probe["vdur"], len(h.words)
    need_s, need_w = MIN_LENGTH * film.minutes * 60, WORDS_PER_MINUTE * film.minutes
    bad = []
    if dur < need_s:
        bad.append(f"film is {dur:.1f} s; {film.minutes:g} min asked needs at least {need_s:.1f} s")
    if heard < need_w:
        bad.append(f"{heard} words heard; {film.minutes:g} min asked needs at least {need_w:.0f}: write more narration")
    return ok("long enough", "delivery", bad, f"{dur:.1f} s and {heard} words heard", seconds=dur, words=heard)


def really_1080p(film, m, h):
    detail = [d for s in m.shots for d in s["detail"]]
    if not detail:
        return Result("really 1080p", "delivery", False, "no sampled frame has edges to measure; nothing sharp is drawn", {})
    score = float(np.median(detail))
    bad = [f"the median drawn region loses only {score:.3f} of its edge contrast through half size (need {MIN_DETAIL}); "
           "draw at 1920x1080, do not scale up"] if score < MIN_DETAIL else []
    return ok("really 1080p", "delivery", bad, f"drawn regions carry full-size detail ({score:.3f})", detail=score,
              regions=len(detail))


def really_30fps(film, m, h):
    """Per cell: a picture drawn at 30/k fps changes each cell on one phase of k. A small thing moving on
    every frame in a corner moves few cells, so it cannot cover for the rest of the picture."""
    active = m.grid > RHYTHM_CELL
    events = active.reshape(len(active), -1)
    counts = events.sum(axis=0)
    cells = np.flatnonzero(counts >= RHYTHM_EVENTS)
    if not len(cells):
        return Result("really 30 frames a second", "delivery", True, "too few changing regions to show a rhythm", {"cells": 0})
    total, worst = counts[cells].sum(), (0.0, 2)
    for k in range(2, 7):
        locked = 0
        for c in cells:
            phase = np.bincount(np.flatnonzero(events[:, c]) % k, minlength=k).max()
            if phase >= RHYTHM_LOCK * counts[c]:
                locked += counts[c]
        worst = max(worst, (locked / total, k))
    bad = [f"{worst[0]:.0%} of the changing picture changes on one frame in {worst[1]}; it is drawn at "
           f"{30 / worst[1]:.0f} fps and repeated: draw every frame"] if worst[0] >= RHYTHM_SHARE else []
    return ok("really 30 frames a second", "delivery", bad, f"at most {worst[0]:.0%} of changes locked to one phase",
              share=float(worst[0]), k=int(worst[1]), cells=int(len(cells)))


def no_empty_frames(film, m, h):
    fps = m.probe["fps"] or 30
    speaking = frames_in(m, h.speech, fps)
    long = [(a / fps, b / fps) for a, b in runs(m.content < EMPTY) if speaking[a:b].sum() / fps > EMPTY_RUN]
    bad = [f"screen is empty from {a:.2f} to {b:.2f} s while the narrator speaks" for a, b in long]
    return ok("no empty frames", "delivery", bad, "something is drawn whenever the narrator speaks",
              empty_seconds=float(sum(b - a for a, b in long)))


def manifest_coherent(film, m, h):
    bad, ch, dur = [], film.chapters, m.probe["vdur"]
    if not ch or not film.sentences:
        bad.append("manifest has no chapters or no sentences")
    else:
        if abs(ch[0].start) > EDGE or abs(ch[-1].end - dur) > AV_SLACK:
            bad.append(f"chapters run {ch[0].start:.2f}-{ch[-1].end:.2f} s; they must cover the film, 0-{dur:.2f} s")
        for a, b in zip(ch, ch[1:]):
            if abs(b.start - a.end) > EDGE:
                bad.append(f"chapter '{b.title}' starts at {b.start:.2f} s but '{a.title}' ends at {a.end:.2f} s")
        for c in ch:
            if c.end <= c.start:
                bad.append(f"chapter '{c.title}' ends at {c.end:.2f} s, before it starts")
        for i, s in enumerate(film.sentences):
            if s.end <= s.start or not s.text.strip():
                bad.append(f"sentence {i + 1} at {s.start:.2f} s is empty or ends before it starts")
            if i and s.start < film.sentences[i - 1].end - EDGE:
                bad.append(f"sentence {i + 1} starts at {s.start:.2f} s, before sentence {i} ends at {film.sentences[i - 1].end:.2f} s")
            if not 0 <= s.chapter < len(ch):
                bad.append(f"sentence {i + 1} names chapter {s.chapter}, which does not exist")
            elif not (ch[s.chapter].start - EDGE <= s.start and s.end <= ch[s.chapter].end + EDGE):
                bad.append(f"sentence {i + 1} ({s.start:.2f}-{s.end:.2f} s) lies outside its chapter '{ch[s.chapter].title}'")
    return ok("manifest is coherent", "delivery", bad, f"{len(ch)} chapters and {len(film.sentences)} sentences in order",
              problems=len(bad))


# --- words -------------------------------------------------------------------------------------------

def voice_says(film, m, h):
    # A hole in the recogniser's whole-film pass (holes()): detected speech inside a declared sentence that
    # the words written cover almost none of (backprop-5m-d427ee: 7.5 s of speech, two sentences, dropped).
    # Only there, the sentence's words are the ones it is heard saying alone; everywhere else the whole-film
    # transcript. run_checks() fills them before any check (holes_heard); a caller that did not is served here.
    if id(m) in _FILLED:  # run_checks filled the holes once, for every check: nothing more is done here
        holes_n = len(_FILLED[id(m)])
    else:  # a caller that did not (a test): filled here, once
        found, _ = holes(film, m, h)
        if found:
            m = holes_heard(film, m)
            h = hear(film, m)
        holes_n = len(found)
    total = sum(h.sizes)
    wer = sum(h.errors) / max(total, 1)
    # A short sentence may lose one word to the recogniser; beyond that, at most half its words.
    wrong = [(e / max(n, 1), i) for i, (e, n) in enumerate(zip(h.errors, h.sizes)) if e > max(1, MAX_SENTENCE_WER * n)]
    bad = []
    if wer > MAX_WER:
        bad.append(f"word error rate {wer:.0%} between the voice and the declared narration (limit {MAX_WER:.0%})")
    if wrong:
        s = film.sentences[max(wrong)[1]]
        bad.append(f"{len(wrong)} sentences are not what the voice says, e.g. at {s.start:.2f} s \"{s.text[:60]}\"")
    return ok("voice says the narration", "words", bad, f"word error rate {wer:.0%}", wer=wer, wrong_sentences=len(wrong),
              holes=holes_n)


_FRAMES: dict = {}


def speech_frames(m) -> np.ndarray:
    """Where the detector hears speech, as 10 ms frames: windows at VAD_SPEECH, grown through
    neighbours at VAD_KEEP, dips under VAD_BRIDGE closed. Both checks ask; it is worked out once."""
    key = hashlib.sha256(m.audio.tobytes()).hexdigest()
    if key not in _FRAMES:
        _FRAMES.clear()
        _FRAMES[key] = _speech_frames(m)
    return _FRAMES[key].copy()


def _speech_frames(m) -> np.ndarray:
    p = media.speech_probs(m.audio)
    core = p >= VAD_SPEECH
    keep = p >= VAD_KEEP
    for a, b in runs(keep):
        if core[a:b].any():
            core[a:b] = True
    n = int(np.ceil(len(m.audio) / (media.SR // 100)))
    frames = np.zeros(n, bool)
    step = media.VAD_WIN / media.SR * 100
    for a, b in runs(core):
        frames[int(a * step):min(int(np.ceil(b * step)), n)] = True
    for a, b in runs(~frames):
        if a and b < n and b - a < VAD_BRIDGE * 100:
            frames[a:b] = True
    # The detector reads a window in the light of its neighbours: a steady buzz a quarter second before
    # a sentence scores as speech beside it and 0.0 on its own. Each stretch must be speech alone too:
    # every one of 272 stretches of real speech (seven films, Kokoro and espeak cases) keeps 0.69 or more
    # of its windows alone; the buzz keeps none.
    hop = media.SR // 100
    for a, b in runs(frames):
        if alone_share(m.audio[a * hop:b * hop]) < ALONE:
            frames[a:b] = False
    soft_onsets(m.audio, frames)  # after: what it adds has been heard alone already, with the audio before it
    return frames


def alone(x: np.ndarray) -> np.ndarray:
    """The detector's windows over x heard alone, from a fresh start, with half a second of quiet around."""
    quiet = np.zeros(media.SR // 2, np.float32)
    return media.speech_probs(np.concatenate([quiet, x, quiet]))[16:16 + int(np.ceil(len(x) / media.VAD_WIN))]


def alone_share(x: np.ndarray) -> float:
    """The share of the detector's windows at VAD_SPEECH when it hears x alone."""
    p = alone(x)
    return float((p >= VAD_SPEECH).mean()) if len(p) else 0.0


def soft_onsets(audio: np.ndarray, frames: np.ndarray) -> None:
    """Grow each stretch of speech back over a soft first word the detector missed (in place).

    The detector carries what it has heard into every window after, and over a long film its state
    turns sluggish: a soft first word after a rest ("Raft elects...", "Third, the...") scores 0.01-0.4
    where the same audio after a few seconds of quiet scores 0.4-0.9, and was taken for a sound before
    the sentence (two real films). So each island of sounding audio just before a stretch (running
    into it, or after a pause of up to SOFT_PAUSE, as "Third," before "the leader") is heard alone,
    from a fresh start (alone_run). It becomes speech from the detector's first window at VAD_SPEECH
    there, only if the detector hears speech without a dip from that window to the island's end; then
    the island before it is tried, up to SOFT_REACH back. The detector reads forward only, so a burst,
    tone or buzz is judged on its own (none passes 0.37) and stays a sound; ONSET_REACH covers what runs
    into a word, as for any onset."""
    hop = media.SR // 100
    env = level_db(audio, hop)[:len(frames)]
    if not frames[:len(env)].any():
        return
    sounding = np.zeros(len(frames), bool)
    sounding[:len(env)] = env > np.percentile(env[frames[:len(env)]], 95) - 35  # hear()'s measure of silence
    for a, b in runs(~sounding):  # a stop's closure inside a word is not a silence
        if a and b < len(sounding) and b - a < SOFT_GAP * 100:
            sounding[a:b] = True
    for a, _ in list(runs(frames)):
        start = a
        while True:
            e = start  # the island's end: back over a pause, if there is one
            while e > 0 and start - e < SOFT_PAUSE * 100 and not sounding[e - 1] and not frames[e - 1]:
                e -= 1
            if e == 0 or not sounding[e - 1] or frames[e - 1]:
                break
            k = e
            while k > 0 and e - k < SOFT_MOST * 100 and sounding[k - 1] and not frames[k - 1]:
                k -= 1
            if a - k > SOFT_REACH * 100:
                break
            first = alone_run(audio, k, e)
            if first is not None:
                frames[first:e] = True
            start = k  # an island that is not speech alone stays a sound, and the search goes on before it


def alone_run(audio: np.ndarray, k: int, e: int) -> int | None:
    """Where the detector, hearing frames k..e alone, hears speech that runs to e: from its first window
    at VAD_SPEECH, every window at VAD_KEEP and ALONE of them at VAD_SPEECH. The 10 ms frame of that
    first window, or None. Heard with SOFT_LEAD of the audio before k: where a word is cut changes what
    the detector makes of its first windows (Kokoro's "Third" from its loud start: one window of nine at
    0.5; with its quiet "Th" before it: all nine)."""
    hop, win = media.SR // 100, media.VAD_WIN
    lead = min(round(SOFT_LEAD * media.SR), k * hop) // win * win
    p = alone(audio[k * hop - lead:e * hop])[lead // win:]
    if not (p >= VAD_SPEECH).any():
        return None
    first = int(np.argmax(p >= VAD_SPEECH))
    run = p[first:len(p) - 1] if len(p) - first > 1 else p[first:]  # its last window may be partly past the island
    # From its first window at VAD_SPEECH to the island's end, every window at VAD_KEEP, no dip bridged: a
    # tone inside the word drops under it within 0.1 s, and the island is then not taken at all.
    if (run < VAD_KEEP).any() or (p[first:] >= VAD_SPEECH).mean() < ALONE:
        return None
    return k + first * win // hop


def voiced(m, h) -> tuple[list[tuple[float, float]], np.ndarray]:
    """Stretches of speech for timing sentences: the detector's frames where the audio is also within
    35 dB of the voice (hear()'s measure of silence), dips under VAD_BRIDGE closed. The detector runs
    on for up to 0.06 s after a voice stops and bridges a rest of a quarter second between two
    sentences; the level marks both silences exactly. It only ever removes silence from speech."""
    frames = speech_frames(m)[:len(h.env)]
    frames = np.pad(frames, (0, len(h.env) - len(frames)))
    level = np.percentile(h.env[frames], 95) if frames.any() else -20
    frames &= h.env > level - 35
    for a, b in runs(~frames):
        if a and b < len(frames) and b - a < VAD_BRIDGE * 100:
            frames[a:b] = True
    return [(a / 100, b / 100) for a, b in runs(frames)], h.env > level - 35


def heard_alone(film, m, segs, owner, sounding, raw: bool = False) -> list[list[tuple[str, float, float]]]:
    """Each declared span, widened by REHEAR_PAD, through the recogniser alone: [(word, start, end)]
    normalised as words() does (as the recogniser wrote them, with raw), in film time. Speech in the
    widening that belongs to another sentence (detected there, from where its sound begins) is silenced
    first: the next sentence's first syllable is not something said after this one's last word."""
    clips = []
    for i, s in enumerate(film.sentences):
        lo, hi = max(int((s.start - REHEAR_PAD) * media.SR), 0), max(int((s.end + REHEAR_PAD) * media.SR), 0)
        x = m.audio[lo:hi].copy()
        for (a, b), k in zip(segs, owner):
            if k == i:
                continue
            f = int(a * 100)
            while f > 0 and a * 100 - f < ONSET_REACH * 100 and sounding[f - 1]:  # the onset the detector hears late
                f -= 1
            cut_a, cut_b = f / 100, b
            cut_a, cut_b = (max(cut_a, s.end), cut_b) if cut_b > s.end else (cut_a, min(cut_b, s.start))
            if cut_b > cut_a:
                x[max(int(cut_a * media.SR) - lo, 0):max(int(cut_b * media.SR) - lo, 0)] = 0
        clips.append(x)
    out = []
    for s, heard in zip(film.sentences, media.rehear(clips, film.work)):
        t0, ws = max(s.start - REHEAR_PAD, 0.0), []
        for word, a, b in heard:
            if raw:
                ws.append((word, t0 + a, t0 + b))
                continue
            for w in heard_words(word):
                if not (w == "#" and ws and ws[-1][0] == "#"):  # "four" "fifty" is one number, as words() makes it
                    ws.append((w, t0 + a, t0 + b))
        out.append(ws)
    return out


def canon(w: str) -> str:
    """The only spellings taken as the same word: a unit's short form and its word, singular or plural
    ("nm", "nanometer", "nanometers"). A number is already one token, '#', in words()."""
    for short, word in UNITS.items():
        if w in (short, word, word + "s"):
            return short
    return w


NUMBER_SOUNDS = {"to", "too", "for", "won", "ate"}  # a spoken number the recogniser writes as another word


def heard_as(said: str, heard: str) -> bool:
    """A declared word heard as itself: the same after words() and canon(), or a number heard as the
    word that sounds like it ("2" as "too", as in "the same number, 2.")."""
    return said == heard or (said == "#" and heard in NUMBER_SOUNDS)


def joined(ref: list[str], hyp: list) -> list:
    """The heard words with a word that is two declared neighbours written together split in two
    ("shortlist" for "short list"), as words() already reads "short-list". Same letters, nothing else."""
    pairs = {ref[k] + ref[k + 1]: (ref[k], ref[k + 1]) for k in range(len(ref) - 1)}
    out = []
    for w, a, b in hyp:
        out += [(x, a, b) for x in pairs[w]] if w in pairs and w not in ref else [(w, a, b)]
    return out


def edge(ref, hyp, pairs, at, runs_, declared) -> str | None:
    """Why the sentence's first (at=0) or last (at=-1) word is not where it should be, or None.

    The edge word must be heard as itself. When the recogniser mishears it (into up to two other
    words, or none: "red's" as "reds", "colours" as "colors", "two" as "too"), the next word in must be
    heard as itself, and the voice must run without a break from that word to within the tolerance of
    the declared edge. A different word said apart ("Wrong.", a rest, "beta...", declared "Bring
    beta...") cannot lend the sentence its edge: the break shows."""
    seq = pairs if at == 0 else pairs[::-1]
    name = "first" if at == 0 else "last"
    n = next((n for n, (r, j) in enumerate(seq) if r is not None and j is not None and heard_as(ref[r], hyp[j][0])), None)
    if n == 0:
        return None
    if n is None:
        return "none of its words is heard"
    lost = [ref[r] for r, _ in seq[:n] if r is not None]
    extra = [hyp[j][0] for _, j in seq[:n] if j is not None]
    if not lost:
        return f"'{' '.join(extra)}' is heard {'before its first' if at == 0 else 'after its last'} word"
    if len(lost) > 1 or len(extra) > 2:
        return f"its {name} words '{' '.join(lost)}' are heard as '{' '.join(extra)}'"
    w = hyp[seq[n][1]]
    mid = (w[1] + w[2]) / 2
    run = min(runs_, key=lambda ab: max(ab[0] - mid, mid - ab[1], 0), default=None)
    reach = None if run is None else run[0] if at == 0 else run[1]
    if reach is None or abs(reach - declared) > TIME_TOL:
        return (f"its {name} word '{lost[0]}' is heard as '{' '.join(extra)}', and the voice runs unbroken into "
                f"'{w[0]}' only from {reach if reach is not None else 0:.2f} s" if at == 0 else
                f"its {name} word '{lost[0]}' is heard as '{' '.join(extra)}', and the voice runs unbroken from "
                f"'{w[0]}' only to {reach if reach is not None else 0:.2f} s")
    return None


def owned(film, m, h):
    """The stretches of detected speech, the sounding audio, and the sentence each stretch lies in (the
    most overlap, give or take TIME_TOL), or -1."""
    segs, sounding = voiced(m, h)
    owner = []
    for a, b in segs:
        over = [min(b, s.end + TIME_TOL) - max(a, s.start - TIME_TOL) for s in film.sentences]
        k = int(np.argmax(over)) if over else -1
        owner.append(k if k >= 0 and over[k] > 0 else -1)
    return segs, sounding, owner


def sentence_times(film, m, h):
    """Every stretch of detected speech lies in a declared sentence, each sentence begins and ends at
    detected speech, and each declared span, heard alone, says its own sentence from first to last word."""
    ss = film.sentences
    segs, sounding, owner = owned(film, m, h)
    bad = [f"speech at {a:.2f}-{b:.2f} s is in no declared sentence" for (a, b), k in zip(segs, owner) if k < 0]
    off = []
    for i, s in enumerate(ss):
        o = [ab for ab, k in zip(segs, owner) if k == i]
        if not o:
            bad.append(f"sentence {i + 1} ({s.start:.2f}-{s.end:.2f} s) has no speech in it")
            continue
        a, b = o[0][0], o[-1][1]
        off.append((max(abs(s.start - a), abs(s.end - b)), i, a, b))
    if off:
        good = sum(x[0] <= TIME_TOL for x in off) / len(off)
        worst = max(off)
        for o, i, a, b in off:  # every sentence: the detector's edges are within 0.2 s on every real film
            if o > TIME_TOL:
                bad.append(f"sentence {i + 1} is declared {ss[i].start:.2f}-{ss[i].end:.2f} s but speech runs {a:.2f}-{b:.2f} s")
    else:
        good, worst = 0.0, (0.0,)
    # The voice without a break: sounding audio, joined only across a gap shorter than EDGE_JOIN.
    unbroken = sounding.copy()
    for a, b in runs(~sounding):
        if a and b < len(unbroken) and b - a < EDGE_JOIN * 100:
            unbroken[a:b] = True
    unbroken = [(a / 100, b / 100) for a, b in runs(unbroken)]
    for i, (s, heard) in enumerate(zip(ss, heard_alone(film, m, segs, owner, sounding))):
        declared = said_words(s.text)
        ref = [canon(w) for w in declared]
        hyp = [(canon(w), a, b) for w, a, b in spelled(declared, joined(declared, heard), capitals(s.text))]
        pairs = align(ref, [w for w, _, _ in hyp])
        # Declared words not heard: an inserted word inside is the narration check's business, at the edges
        # it is this one's (edge()).
        lost = sum(r is not None and (j is None or not heard_as(ref[r], hyp[j][0])) for r, j in pairs)
        why = [edge(ref, hyp, pairs, 0, unbroken, s.start), edge(ref, hyp, pairs, -1, unbroken, s.end)] if hyp \
            else ["it says nothing"]
        if lost > max(1, MAX_SENTENCE_WER * len(ref)):
            why.append(f"{lost} of its {len(ref)} words are not heard")
        why = [w for w in why if w]
        if why:
            said = " ".join(w for w, _, _ in hyp)[:60]
            bad.append(f"sentence {i + 1}, heard alone in its span {s.start:.2f}-{s.end:.2f} s (\"{said}\"): {'; '.join(why)}")
    return ok("sentence times are true", "words", bad, f"declared times within {worst[0]:.2f} s of the detected speech",
              worst=float(worst[0]), share_within=float(good), problems=len(bad))


def stem_of(w: str) -> str:
    return w[:5] if len(w) >= 5 else w


def about_request(film, m, h):
    wanted = sorted({w for w in words(film.request) if len(w) >= 3 and w not in STOP and w != "#"})
    heard = {stem_of(w) for w, _, _ in h.words}
    found = [w for w in wanted if stem_of(w) in heard]
    # Requests carry instructions ("without equations", "to a child"), so a film on the subject need not
    # say most of their words; it must say two of them (one, when the request has only one or two).
    need = 0 if not wanted else 1 if len(wanted) <= 2 else ABOUT_WORDS
    share = len(found) / len(wanted) if wanted else 1.0
    missing = [w for w in wanted if w not in found]
    bad = [f"the narration says {len(found)} of the request's key words ({', '.join(wanted[:8])}); it must say at least "
           f"{need}"] if len(found) < need else []
    return ok("is about the request", "words", bad, f"{len(found)} of {len(wanted)} key words of the request are heard",
              share=share, wanted=wanted, found=found)


def no_repeats(film, m, h):
    ws = [w for w, _, _ in h.words]
    grams = [tuple(ws[i:i + REPEAT_N]) for i in range(len(ws) - REPEAT_N + 1)]
    seen, again = set(), 0
    for g in grams:
        again += g in seen
        seen.add(g)
    said = again / len(grams) if grams else 0.0
    # A diagram that stays while its labels and values change is not repetition; a run of several
    # still pictures shown again in the same order, at least 10 s later, is.
    def same(a, b):
        return (a & b).sum() >= 0.9 * max((a | b).sum(), 1)
    stills = [(s["t"], mk) for s, mk in zip(m.shots, m.masks) if s["settled"] and mk.mean() >= 0.005]
    pics = []
    for t, mk in stills:
        if not pics or not same(mk, pics[-1][1]):
            pics.append((t, mk))
    again_at = set()
    for i in range(len(pics) - REPEAT_RUN + 1):
        for j in range(i):
            if pics[i][0] - pics[j][0] >= REPEAT_APART and j + REPEAT_RUN <= i and \
                    all(same(pics[i + k][1], pics[j + k][1]) for k in range(REPEAT_RUN)):
                again_at.update(range(i, i + REPEAT_RUN))
                break
    shown_share = len(again_at) / len(pics) if pics else 0.0
    bad = []
    if said > REPEAT_WORDS:
        bad.append(f"{said:.0%} of the narration's {REPEAT_N}-word runs were already said earlier in the film")
    if shown_share > REPEAT_PICTURES:
        bad.append(f"{shown_share:.0%} of the still pictures belong to runs of {REPEAT_RUN} shown again in the same order")
    return ok("does not repeat itself", "words", bad, f"{said:.0%} of word runs and {shown_share:.0%} of pictures repeat",
              words=said, pictures=shown_share)


# --- room to breathe ---------------------------------------------------------------------------------

def not_rushed(film, m, h):
    timed = [(c, sp[1] - sp[0]) for c, sp in zip(h.counts, h.spans) if sp and sp[1] > sp[0]]
    if not timed:
        return Result("not rushed", "room to breathe", False, "no narration heard to time", {})
    wpm = 60 * sum(c for c, _ in timed) / sum(d for _, d in timed)
    bad = [f"narration runs at {wpm:.0f} words a minute while speaking (limit {MAX_WPM}); never speed the voice up"] \
        if wpm > MAX_WPM else []
    return ok("not rushed", "room to breathe", bad, f"{wpm:.0f} words a minute while speaking", wpm=wpm)


def no_rushed_stretch(film, m, h):
    """Speaking rate over every run of 15 heard words, whatever the manifest calls a sentence. Each pause
    counts up to 0.25 s and no more: a sped-up voice shortens its pauses below that, while a longer
    rest can only lower the rate, never raise it, so more breathing room never reads as more rush."""
    w, worst = h.words, (0.0, 0.0)
    for i in range(len(w) - STRETCH_WORDS + 1):
        run = w[i:i + STRETCH_WORDS]
        pauses = sum(max(b[1] - a[2] - PAUSE, 0) for a, b in zip(run, run[1:]))
        span = run[-1][2] - run[0][1] - pauses
        if span > 0:
            worst = max(worst, (60 * STRETCH_WORDS / span, run[0][1]))
    bad = [f"{STRETCH_WORDS} words from {worst[1]:.2f} s run at {worst[0]:.0f} words a minute (limit {MAX_STRETCH_WPM}); "
           "never speed the voice up"] if worst[0] > MAX_STRETCH_WPM else []
    return ok("no rushed stretch", "room to breathe", bad, f"fastest {STRETCH_WORDS} words at {worst[0]:.0f} a minute",
              fastest=worst[0])


def rests(film, m, h):
    spans, dur = [sp for sp in h.spans if sp], m.probe["vdur"]
    if not spans:
        return Result("rests", "room to breathe", False, "no narration heard", {})
    gaps = [(b[0] - a[1], a[1]) for a, b in zip(spans, spans[1:])]
    short = [(g, t) for g, t in gaps if g < GAP]
    edges = [0.0] + [t + g / 2 for g, t in gaps if g >= REST] + [dur]
    stretch = max(np.diff(edges))
    cover = sum(e - s for s, e in spans) / dur
    bad = []
    if len(short) > int((1 - GAP_SHARE) * len(gaps)):
        bad.append(f"{len(short)} of {len(gaps)} sentences run into the next, first at {short[0][1]:.2f} s; leave {GAP} s after each")
    if stretch > REST_EVERY:
        bad.append(f"{stretch:.0f} s without a rest of {REST} s; rest at least every {REST_EVERY:.0f} s")
    if cover > MAX_COVER:
        bad.append(f"speech fills {cover:.0%} of the film (limit {MAX_COVER:.0%})")
    return ok("rests", "room to breathe", bad, f"speech fills {cover:.0%}; longest stretch without a rest {stretch:.0f} s",
              short=len(short), stretch=float(stretch), cover=float(cover))


def no_dead_air(film, m, h):
    fps, dur = m.probe["fps"] or 30, m.probe["vdur"]
    alive = frames_in(m, h.speech, fps) | (m.change > MOVE)
    dead = max(((b - a) / fps, a / fps) for a, b in runs(~alive)) if (~alive).any() else (0.0, 0.0)
    cover = sum(e - s for s, e in h.speech) / max(dur, 1e-6)
    bad = []
    if dead[0] > DEAD_AIR:
        bad.append(f"{dead[0]:.1f} s from {dead[1]:.2f} s with neither speech nor change (limit {DEAD_AIR:g} s)")
    if cover < MIN_COVER:
        bad.append(f"the narrator speaks for only {cover:.0%} of the film (at least {MIN_COVER:.0%})")
    return ok("no dead air", "room to breathe", bad, f"longest still silence {dead[0]:.1f} s; speech {cover:.0%}",
              dead=float(dead[0]), cover=float(cover))


# --- terms -------------------------------------------------------------------------------------------

def term_pattern(term: str) -> re.Pattern:
    """The term's own words in plain_words() form. A plural still names the term; a longer word does
    not ("net" is not "network"). The recogniser writes a compound joined, hyphenated or apart ("fanout",
    "fan-out", "fan out"), so the term's words may be heard joined, and one of its words may be heard
    split once into two parts of two letters or more: the same letters in the same order, nothing else."""
    def word(w: str) -> str:
        return "(?:" + "|".join([re.escape(w)] + [re.escape(w[:i]) + r"\s" + re.escape(w[i:]) for i in range(2, len(w) - 1)]) + ")"
    return re.compile(r"\b" + r"\s*".join(map(word, plain_words(term))) + r"(?:s|es)?\b")


def terms(film, m, h):
    declared = [(i, t) for i, s in enumerate(film.sentences) for t in s.introduces]
    if not declared:
        return Result("term introduced before use", "terms", True,
                      "no terms declared; the judges look for any term used without explanation", {"terms": 0})
    bad = []
    for i, term in declared:
        pat, s = term_pattern(term), film.sentences[i]
        start, end = h.spans[i] if h.spans[i] else (s.start, s.end)
        start = min(start, s.start)
        said = lambda a, b: " ".join(w for w, ws, we in h.said if ws >= a and we <= b)  # noqa: E731
        earlier = [j + 1 for j in range(i) if pat.search(" ".join(plain_words(film.sentences[j].text)))]
        if earlier:
            bad.append(f"'{term}' is in sentence {earlier[0]}, before sentence {i + 1} introduces it")
        if pat.search(said(-1, start - 0.1)):
            bad.append(f"'{term}' is heard before {start:.2f} s, where sentence {i + 1} introduces it")
        if not (pat.search(" ".join(plain_words(s.text))) and pat.search(said(start - 0.3, end + 0.3))):
            bad.append(f"sentence {i + 1} at {s.start:.2f} s declares '{term}' but does not say it")
        shown = [x["t"] for x in m.shots if x["t"] < start - 0.1 and pat.search(" ".join(plain_words(x["text"])))
                 and not on_a_window(film, m, x, pat)]
        if shown:
            bad.append(f"'{term}' is on screen at {shown[0]:.2f} s, before sentence {i + 1} introduces it at {start:.2f} s")
    return ok("term introduced before use", "terms", bad, f"{len(declared)} terms introduced before use", terms=len(declared))


# A declared screen (film.screens, INTERFACE.md): an application's window, shown as the application shows
# it, with all its labels. A term that is one of its labels may be on screen there before its sentence
# (decided 2026-12-01, DISCLOSED.md). The window must be really drawn where declared: an outline along its
# whole box, inside the frame.
WINDOW_EDGE = 6  # px: the outline lies within this of the declared box's edge
WINDOW_SIDE = 0.9  # share of each side, corners left out, where the outline is seen
WINDOW_CORNER = 16  # px left out at each corner (a window's corners may be rounded)
WINDOW_MARGIN = 8  # px: the whole outline lies at least this far inside the frame
_WORDS: dict = {}


def outlined(img: np.ndarray, box: tuple) -> bool:
    """True when a drawn outline runs along all four sides of box (x, y, width, height) on a full-size
    grey frame: on each side, at WINDOW_SIDE of the positions, a step of more than media.INK grey levels
    across the edge within WINDOW_EDGE px of it."""
    x, y, w, h = (int(round(v)) for v in box)
    H, W = img.shape
    if x < WINDOW_MARGIN or y < WINDOW_MARGIN or x + w > W - WINDOW_MARGIN or y + h > H - WINDOW_MARGIN \
            or w <= 2 * WINDOW_CORNER or h <= 2 * WINDOW_CORNER:
        return False
    g, e = img.astype(np.int16), WINDOW_EDGE
    def seen(strips: np.ndarray) -> float:  # strips: [positions, across the edge]
        return float((np.abs(np.diff(strips, axis=1)).max(axis=1) > media.INK).mean())
    xs, ys = slice(x + WINDOW_CORNER, x + w - WINDOW_CORNER), slice(y + WINDOW_CORNER, y + h - WINDOW_CORNER)
    sides = [g[y - e:y + e + 1, xs].T, g[y + h - e:y + h + e + 1, xs].T, g[ys, x - e:x + e + 1], g[ys, x + w - e:x + w + e + 1]]
    return all(seen(s) >= WINDOW_SIDE for s in sides)


def frame_words(film, m, shot) -> tuple[np.ndarray, list]:
    key = (str(film.video), shot["frame"])
    got = _WORDS.get(key)
    if got is None:
        got = media.frame_words(film.video, m.probe["fps"] or 30, shot["frame"])
        if len(_WORDS) > 512:
            _WORDS.clear()
        _WORDS[key] = got
    return got


def inside(word: tuple, box: tuple) -> bool:
    """The word's whole box lies in the window's, give or take WINDOW_EDGE."""
    _, x, y, w, h = word
    return box[0] - WINDOW_EDGE <= x and x + w <= box[0] + box[2] + WINDOW_EDGE \
        and box[1] - WINDOW_EDGE <= y and y + h <= box[1] + box[3] + WINDOW_EDGE


def windows_at(film, m, shot) -> tuple[list, list]:
    """The declared screens shown at this shot (from start, up to but not at end): the whole ones whose
    outline is drawn where declared, and every close one (judged by its labels' places, close_phrases);
    and the words read on the frame."""
    active = [sc for sc in film.screens if sc.start <= shot["t"] < sc.end]
    if not active:
        return [], []
    img, words = frame_words(film, m, shot)
    return [sc for sc in active if not sc.whole or outlined(img, sc.box)], words


def phrases(words: list) -> list[int]:
    """A phrase number for each word: words read one after another on one line, a space apart (a gap
    under 0.8 of their height), are one phrase. "Current term" is one; "Current" above "term" is two."""
    out, k = [], 0
    for i, (_, x, y, w, h) in enumerate(words):
        if i:
            _, px, py, pw, ph = words[i - 1]
            same_line = min(y + h, py + ph) - max(y, py) >= 0.5 * min(h, ph)
            k += not (same_line and 0 <= x - (px + pw) <= 0.8 * max(h, ph))
        out.append(k)
    return out


def tokens(words: list) -> tuple[str, list[int]]:
    """The words as plain_words() text, and for each of its tokens the word it came from."""
    out, owner = [], []
    for i, wd in enumerate(words):
        for t in plain_words(wd[0]):
            out.append(t)
            owner.append(i)
    return " ".join(out), owner


def matches(pat: re.Pattern, text: str) -> list[range]:
    """Each place pat matches in text, as the range of tokens it spans."""
    starts = np.cumsum([0] + [len(t) + 1 for t in text.split(" ")[:-1]]) if text else np.zeros(0)
    return [range(int(np.searchsorted(starts, mt.start(), "right")) - 1,
                  int(np.searchsorted(starts, max(mt.end() - 1, mt.start()), "right")))
            for mt in pat.finditer(text)]


def label_phrases(screens: list, words: list) -> dict[int, str]:
    """The phrases that are a declared label of a shown screen, read whole: every token of the phrase,
    and nothing else, is the label, and every word of it lies wholly inside that screen's box. A label
    inside a sentence ("A quorum approves...") or joined to another word ("Name:quorum") is not one."""
    ph = phrases(words)
    found = {}
    for p, said in phrase_texts(words, ph).items():
        ws = [i for i in range(len(words)) if ph[i] == p]
        for sc in screens:
            if sc.whole and all(inside(words[i], sc.box) for i in ws):
                hit = next((label for label in sc.labels if plain_words(label) and " ".join(plain_words(label)) == said), None)
                if hit:
                    found[p] = hit
                    break
    return found


def phrase_texts(words: list, ph: list[int]) -> dict[int, str]:
    """Each phrase's words as plain_words() text."""
    out: dict[int, list[str]] = {}
    for i, wd in enumerate(words):
        out.setdefault(ph[i], []).extend(plain_words(wd[0]))
    return {p: " ".join(ts) for p, ts in out.items()}


def phrase_box(words: list, ws: list[int]) -> tuple[float, float, float, float]:
    x0 = min(words[i][1] for i in ws)
    y0 = min(words[i][2] for i in ws)
    return x0, y0, max(words[i][1] + words[i][3] for i in ws) - x0, max(words[i][2] + words[i][4] for i in ws) - y0


# A loose entry (INTERFACE.md, `window`, `view`, `to`): the same window closer, moving, coming or going.
# Its labels are excused only where a whole entry of the window showed them, mapped through the whole
# entry's box and the loose entry's box at that moment. The place agrees when the phrase read in the loose
# frame lies within CLOSE_PLACE of its height from where the mapping puts it (centre to centre, each
# axis), and its height is within CLOSE_SIZE of the mapped height (as a ratio). And the window is there:
# of the window's other labels whose place the box puts wholly inside the view, at least one, and at least
# CLOSE_SHARE of them, are read in place too. Measured on honest renders (DISCLOSED.md, sixth change).
CLOSE_PLACE, CLOSE_SIZE, CLOSE_SHARE = 0.25, 0.25, 0.3
_REFS: dict = {}


def references(film, m, window: str) -> dict[str, list[tuple[float, float, float, float]]]:
    """Where each label of `window` stands in the window, as a share of its box: read whole as a phrase
    of its own on any sampled frame where a whole entry of that window has its outline drawn where
    declared. A place read again at the same spot and size is one place; another size is another."""
    key = _refs_key(film, m, window)
    if key in _REFS:
        return _REFS[key][0]
    out: dict[str, list] = {}
    by_word: dict[str, list] = {}
    for sc in film.screens:
        if not sc.whole or sc.window != window:
            continue
        for x in [s for s in m.shots if sc.start <= s["t"] < sc.end]:
            img, words = frame_words(film, m, x)
            if not outlined(img, sc.box):
                continue
            ph = phrases(words)
            bx, by, bw, bh = sc.box
            share = lambda r: ((r[0] - bx) / bw, (r[1] - by) / bh, r[2] / bw, r[3] / bh)  # noqa: E731
            for p, label in label_phrases([sc], words).items():
                ws = [i for i in range(len(words)) if ph[i] == p]
                place = share(phrase_box(words, ws))
                if place not in out.get(label, ()):  # every place and size read is kept; only the same one is one
                    out.setdefault(label, []).append(place)
                # and where each of its words stands, when the reader read each as a word of its own
                if any(len(plain_words(words[i][0])) != 1 for i in ws):
                    continue
                per = tuple(share(words[i][1:]) for i in ws)
                if per not in by_word.get(label, ()):
                    by_word.setdefault(label, []).append(per)
    _REFS[key] = (out, by_word)
    return out


def word_references(film, m, window: str) -> dict[str, list[tuple]]:
    """Where each word of each label of `window` stands, as a share of its box, on the whole frames
    references() reads: per label, one tuple of word places for each time it was read whole."""
    references(film, m, window)
    return _REFS.get(_refs_key(film, m, window), ({}, {}))[1]


_KEYS: dict = {}


def _refs_key(film, m, window: str) -> tuple:
    """The references' cache key: the video, the declared screens and the shots themselves (worked out once
    for a film and a measurement held in memory)."""
    held = (id(film.screens), id(m.shots), str(film.video))
    if held not in _KEYS:
        _KEYS.clear()
        _KEYS[held] = (film.screens, m.shots, hashlib.sha256(repr((film.screens, [(s["frame"], s["t"], s["text"])
                                                                                   for s in m.shots])).encode()).hexdigest())
    return str(film.video), _KEYS[held][2], window


def mapped(ref: tuple, box: tuple) -> tuple[float, float, float, float]:
    """A place in the window (a share of its box) on the frame, for the window's box there."""
    bx, by, bw, bh = box
    return bx + ref[0] * bw, by + ref[1] * bh, ref[2] * bw, ref[3] * bh


def place_agrees(seen: tuple, ref: tuple, box: tuple) -> bool:
    """Whether a phrase seen at `seen` in a close frame is where the window's box puts the place `ref`
    (a share of the box) read in a whole frame, and as large."""
    px, py, pw, phh = mapped(ref, box)
    sx, sy, sw, sh = seen
    return abs((sx + sw / 2) - (px + pw / 2)) <= CLOSE_PLACE * phh and abs((sy + sh / 2) - (py + phh / 2)) <= CLOSE_PLACE * phh \
        and abs(sh / phh - 1) <= CLOSE_SIZE


def within(rect: tuple, view: tuple) -> bool:
    """Wholly inside the view, no slack: a loose entry's view is where its window is shown, and nothing
    past its edge belongs to it."""
    x, y, w, h = rect
    return x >= view[0] and y >= view[1] and x + w <= view[0] + view[2] and y + h <= view[1] + view[3]


def in_place(film, m, sc, t: float, words: list) -> tuple[dict[int, tuple], set[str]]:
    """For a loose entry at time t: the phrases read in place (phrase -> (label, place)), and the labels
    of the window whose place (one of them, for a label shown in two) its box then puts wholly inside its
    view."""
    box = sc.box_at(t)
    refs = references(film, m, sc.window)
    expected = {label for label, rs in refs.items() if label in sc.labels and any(within(mapped(r, box), sc.view) for r in rs)}
    ph = phrases(words)
    found = {}
    for p, said in phrase_texts(words, ph).items():
        ws = [i for i in range(len(words)) if ph[i] == p]
        if not all(within(words[i][1:], sc.view) for i in ws):
            continue
        label = next((label for label in sc.labels if plain_words(label) and " ".join(plain_words(label)) == said), None)
        r = next((r for r in refs.get(label, ()) if place_agrees(phrase_box(words, ws), r, box)), None) if label else None
        if r is not None:
            found[p] = (label, r, True)
        elif (part := part_of_label(film, m, sc, box, words, ws)) is not None:
            found[p] = (*part, False)
    return found, expected


def part_of_label(film, m, sc, box: tuple, words: list, ws: list[int]) -> tuple | None:
    """A phrase that is some of a label's words, read where those words stand, when the reader lost the
    label's others on this frame (on frames of a camera move it reads "Item barcode" as "barcode"; the
    eighth disclosed fix). The phrase's words are a run of the label's words, in order and nothing else;
    each word read stands where the window's box puts that word of the label (as read whole on a whole
    frame), at its size, within CLOSE_PLACE and CLOSE_SIZE, word by word; and at the place of each of the
    label's words not read, nothing is read: a lost word is allowed, another word there is not. Returns
    (label, the label's word places), or None."""
    # each word read must be one word (a word read with two, "Item:barcode", has no place of its own for each)
    # a word against the frame's edge may be what the edge left of a lost word: judged with the lost words below
    edge = [i for i in ws if at_edge(words[i][1:])]
    core = [i for i in ws if i not in edge]
    per_word = [plain_words(words[i][0]) for i in core]
    if any(len(t) != 1 for t in per_word):  # and a mark with no letters or digits ("!") is not a word of the label
        return None
    pairs = [(i, t[0]) for i, t in zip(core, per_word)]
    said = [t for _, t in pairs]
    if not said:
        return None
    for label, places in word_references(film, m, sc.window).items():
        lt = plain_words(label)
        if label not in sc.labels or len(lt) < 2 or len(said) > len(lt):
            continue
        # a run of the label's words, each read as itself or as the reader confuses its bar-like letters
        # ("Iltem" for "Item": Geist's capital I is a plain bar), and not all read as themselves (that is the
        # whole label, judged as before)
        # (a word misread into a spelling the label holds elsewhere, "Mall" for "Mail" in "Mail mall", is not taken:
        # every word of the label then read stands at its own place)
        runs_ = [k for k in range(len(lt) - len(said) + 1)
                 if all(a == b or (misread(a, b) and a not in lt) for a, b in zip(said, lt[k:k + len(said)]))]
        for i0 in [k for k in runs_ if said != lt]:
            for per in places:
                if len(per) != len(lt):
                    continue
                if not all(word_agrees(words[i][1:], mapped(per[i0 + n], box)) for n, (i, _) in enumerate(pairs)):
                    continue
                # at the place of a label word not read: nothing, or that one word, misread as above, in its place
                lost = [(lt[k], mapped(per[k], box)) for k in range(len(lt)) if not i0 <= k < i0 + len(said)]
                # or, where the frame's edge cuts that word, the part of it still in the frame ("tem" for "Item")
                bad = False
                for w, r in lost:
                    there = [j for j in range(len(words)) if j not in core and overlaps(words[j][1:], r)]
                    if len(there) > 1 or any(not (len(plain_words(words[j][0])) == 1 and misread(plain_words(words[j][0])[0], w)
                                                  and word_agrees(words[j][1:], r))
                                             and not cut_part(words[j], w, r) for j in there):
                        bad = True
                if not bad and all(any(overlaps(words[j][1:], r) for _, r in lost) for j in edge):
                    return label, per
    return None


PICTURE = (1920, 1080)  # the frame's width and height (delivery holds every film to it)


def at_edge(b: tuple) -> bool:
    """A word read against the frame's edge: the edge may have cut it."""
    return b[0] <= 2 or b[1] <= 2 or b[0] + b[2] >= PICTURE[0] - 2 or b[1] + b[3] >= PICTURE[1] - 2


def cut_part(word: tuple, w: str, r: tuple) -> bool:
    """What the reader read of a label's word w whose place r the frame's edge cuts: against that edge, inside
    the part of r still in the frame (within CLOSE_PLACE of the text height), at its height (CLOSE_SIZE), and
    reading as the word's end (cut on the left or top) or its start (cut on the right or bottom), its bars as
    misread() takes them, or as one bar alone (a letter's stroke)."""
    b, t = word[1:], plain_words(word[0])
    if len(t) != 1 or not at_edge(b) or not (r[0] < 0 or r[1] < 0 or r[0] + r[2] > PICTURE[0] or r[1] + r[3] > PICTURE[1]):
        return False
    slack = CLOSE_PLACE * r[3]
    x0, y0 = max(r[0], 0) - slack, max(r[1], 0) - slack
    x1, y1 = min(r[0] + r[2], PICTURE[0]) + slack, min(r[1] + r[3], PICTURE[1]) + slack
    if not (x0 <= b[0] and y0 <= b[1] and b[0] + b[2] <= x1 and b[1] + b[3] <= y1 and abs(b[3] / r[3] - 1) <= CLOSE_SIZE):
        return False
    t = t[0]
    if len(t) == 1 and t in BARS:
        return True
    ends = [w[k:] for k in range(1, len(w))] if r[0] < 0 or r[1] < 0 else [w[:k] for k in range(1, len(w))]
    return any(misread(t, e) for e in ends)


def word_agrees(seen: tuple, place: tuple) -> bool:
    """One word read where a word of a label stands: centre within CLOSE_PLACE of the text height on each
    axis, height and width each within CLOSE_SIZE."""
    sx, sy, sw, sh = seen
    px, py, pw, ph = place
    return abs((sx + sw / 2) - (px + pw / 2)) <= CLOSE_PLACE * ph and abs((sy + sh / 2) - (py + ph / 2)) <= CLOSE_PLACE * ph \
        and abs(sh / ph - 1) <= CLOSE_SIZE and abs(sw / pw - 1) <= CLOSE_SIZE


BARS = "il1j"  # letters drawn as a plain bar, which the reader takes for one another (as plain_words() keeps them)


def misread(read: str, word: str) -> bool:
    """The word as read, or read with the reader's confusion of bar-like letters: each bar of the word read
    as one or two bars (i, l, 1, j: "Iltem" for "Item"), every other letter as itself. Nothing else: another
    real word one letter away ("Stem", "Load" for "Loan") is another word."""
    if read == word:
        return True
    pattern = "".join(f"[{BARS}]{{1,2}}" if c in BARS else re.escape(c) for c in word)
    return re.fullmatch(pattern, read) is not None


def overlaps(a: tuple, b: tuple) -> bool:
    return max(a[0], b[0]) < min(a[0] + a[2], b[0] + b[2]) and max(a[1], b[1]) < min(a[1] + a[3], b[1] + b[3])


def close_phrases(film, m, screens: list, words: list, t: float) -> dict[int, str]:
    """The phrases a loose entry excuses: a declared label read whole, every word wholly inside the
    entry's view, where a whole entry of the same window showed it, mapped through the two boxes; and
    the window is there, not one label of it: of the window's other labels the box puts wholly inside
    the view, at least one, and at least CLOSE_SHARE of them, are read in place too."""
    found = {}
    for sc in screens:
        if sc.whole:
            continue
        got, expected = in_place(film, m, sc, t, words)
        for p, (label, _, _) in got.items():
            others = expected - {label}
            seen = {v[0] for v in got.values() if v[2]} - {label}  # neighbours count only when read whole
            if others and len(others & seen) >= max(1, CLOSE_SHARE * len(others)):
                found.setdefault(p, label)
    return found


def excused(film, m, shot) -> tuple[list, list[int], dict[int, str]]:
    """The words read on the frame, their phrases, and the phrases that are window labels: read whole in a
    whole window drawn where declared (label_phrases), or in a close shot where the zoom puts them
    (close_phrases)."""
    shown, words = windows_at(film, m, shot)
    if not shown:
        return words, phrases(words), {}
    labels = label_phrases([sc for sc in shown if sc.whole], words)
    close = [sc for sc in shown if not sc.whole]
    if close:
        labels = {**close_phrases(film, m, close, words, shot["t"]), **labels}
    return words, phrases(words), labels


def on_a_window(film, m, shot, pat) -> bool:
    """True when every place this shot shows the term (before its sentence) is inside a phrase that is
    one of a shown window's declared labels: read whole inside a window drawn where declared, or in a
    close shot of a window already seen whole, where the zoom puts it. One label does not excuse the term
    written elsewhere: in the window's other text, in another window, or outside. Speech is not touched:
    a term heard early fails as before."""
    if not film.screens:
        return False
    words, ph, labels = excused(film, m, shot)
    if not labels:
        return False
    text, owner = tokens(words)
    places = matches(pat, text)
    split = text.split(" ") if text else []
    # every word of the term, as read, is a word of the label itself: a label read in part may hold a
    # misread neighbour ("Iltem"), never a misread term ("Mall" in "Mail status"), and never a piece the
    # frame's edge left of a word ("card" from "Discard")
    return bool(places) and all(len({ph[owner[k]] for k in r}) == 1 and ph[owner[r[0]]] in labels
                                and all(split[k] in plain_words(labels[ph[owner[r[0]]]])
                                        and label_word(words, ph, labels, owner[k]) for k in r) for r in places)


def label_word(words: list, ph: list[int], labels: dict[int, str], i: int) -> bool:
    """Word i is a word of its phrase's label as written: each of its letters' words is one of the label's,
    and, when the label was read in part, it is not against the frame's edge (where it may be a piece of a
    lost word the edge cut, which cut_part() lets stand but never counts as the label's own)."""
    label = labels.get(ph[i])
    if label is None or not all(t in plain_words(label) for t in plain_words(words[i][0])):
        return False
    whole = [t for j, w in enumerate(words) if ph[j] == ph[i] for t in plain_words(w[0])] == plain_words(label)
    return whole or not at_edge(words[i][1:])


def marked_text(film, m, shot) -> str:
    """The shot's text on screen with each window label read whole inside a drawn window marked
    "[window label: …]", for the judges; the plain text when no declared window is shown."""
    plain = lambda t: t.replace("[", "(").replace("]", ")")  # noqa: E731  only the verifier writes a mark
    if not any(sc.start <= shot["t"] < sc.end for sc in film.screens):
        return plain(shot["text"])
    words, ph, labels = excused(film, m, shot)
    out, done = [], set()
    for i, wd in enumerate(words):
        p = ph[i]
        # a word of a label read in part that is not the label's word as written ("Iltem"), or a piece the
        # frame's edge left, is shown unmarked
        if p in labels and label_word(words, ph, labels, i):
            if p not in done:
                out.append(f"[window label: {plain(' '.join(w[0] for j, w in enumerate(words) if ph[j] == p and label_word(words, ph, labels, j)))}]")
                done.add(p)
        else:
            out.append(plain(wd[0]))
    return " ".join(out)


def window_onscreen(film) -> list[tuple[float, str]]:
    """For the judges, in place of media.onscreen_text when the film declares screens: the text on screen
    with window labels marked (marked_text), each time it changes. Every shot inside a declared screen's
    time is read, so a label moved out of its window, or a window that stops being drawn, shows."""
    from concurrent.futures import ThreadPoolExecutor
    m = media.measure(film.video, film.work)
    within = [x for x in m.shots if any(sc.start <= x["t"] < sc.end for sc in film.screens)]
    with ThreadPoolExecutor(8) as pool:
        marked = dict(zip((x["frame"] for x in within), pool.map(lambda x: marked_text(film, m, x), within)))
    out, last = [], ""
    for x in m.shots:
        text = marked.get(x["frame"], x["text"].replace("[", "(").replace("]", ")"))
        if text and text != last:
            out.append((round(x["t"], 2), text))
        last = text
    return out


# --- picture and attention ---------------------------------------------------------------------------

def picture_moves(film, m, h):
    fps = m.probe["fps"] or 30
    timed = [(sp, i) for i, sp in enumerate(h.spans) if sp]
    still = [(sp, i) for sp, i in timed if m.change[max(int((sp[0] - 0.5) * fps), 0):int(sp[1] * fps) + 1].max(initial=0) < MOVE]
    speaking = frames_in(m, h.speech, fps)
    frozen = max(((speaking[a:b].sum() / fps, a / fps, b / fps) for a, b in runs(m.change < MOVE)), default=(0.0, 0, 0))
    moved = 1 - len(still) / max(len(timed), 1)
    bad = []
    if moved < MOVED_SHARE:
        bad.append(f"nothing changes on screen during {len(still)} of {len(timed)} sentences, first at {still[0][0][0]:.2f} s")
    if frozen[0] > FROZEN:
        bad.append(f"the picture is frozen from {frozen[1]:.2f} to {frozen[2]:.2f} s through {frozen[0]:.1f} s of speech")
    return ok("picture moves with the words", "picture", bad, f"the picture changes during {moved:.0%} of sentences",
              moved=moved, frozen_speech=float(frozen[0]))


def split(active: np.ndarray, drawn: np.ndarray) -> bool:
    """True when the moving cells form two groups far apart that no drawn thing connects. Film-static
    texture is not drawn (media leaves it out), so a dot grid cannot join two movers."""
    nodes = active | drawn
    if active.sum() >= 0.5 * nodes.sum():  # most of the picture changes at once: a cut or a fade, one event
        return False
    seen, groups = np.zeros_like(nodes), []
    for y, x in zip(*np.nonzero(active)):
        if seen[y, x]:
            continue
        stack, cells = [(y, x)], []
        seen[y, x] = True
        while stack:
            cy, cx = stack.pop()
            if active[cy, cx]:
                cells.append((cy, cx))
            for ny in range(max(cy - 1, 0), min(cy + 2, 9)):
                for nx in range(max(cx - 1, 0), min(cx + 2, 16)):
                    if nodes[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        groups.append(np.array(cells))
    if len(groups) < 2:
        return False
    a, b = sorted(groups, key=len)[-2:]
    return np.abs(a[:, None, :] - b[None, :, :]).max(axis=2).min() >= APART


def one_mover(film, m, h):
    fps = m.probe["fps"] or 30
    active, drawn = m.grid > CELL_ACTIVE, m.drawn > CELL_DRAWN
    flags = np.array([active[n].sum() >= 2 and split(active[n], drawn[n]) for n in range(len(active))], bool)
    w = max(int(SPLIT_WINDOW * fps), 1)
    share = np.convolve(flags, np.ones(w), "valid") / w if len(flags) >= w else np.zeros(1)
    worst = int(share.argmax())
    bad = [f"two things far apart move at once from {worst / fps:.2f} to {(worst + w) / fps:.2f} s; move one at a time"] \
        if share[worst] >= SPLIT_SHARE else []
    return ok("one thing moves at a time", "attention", bad, f"at most {share[worst]:.0%} of any second has two movers",
              worst_share=float(share[worst]), split_frames=int(flags.sum()))


# --- sound -------------------------------------------------------------------------------------------

def onsets(audio: np.ndarray) -> np.ndarray:
    """Times where high-frequency energy jumps tenfold over the 50 ms before: clicks and key strikes."""
    hop = media.SR // 500
    hp = np.diff(audio[: len(audio) // hop * hop + 1])
    e = (hp[: len(hp) // hop * hop].reshape(-1, hop) ** 2).sum(axis=1)
    if not len(e) or e.max() <= 1e-9:
        return np.zeros(0)
    floor = 1e-3 * np.percentile(e, 99.9)
    base = np.array([np.median(e[max(k - 25, 0):max(k - 2, 1)]) for k in range(len(e))])
    hit = (e > 10 * base) & (e > floor)
    return np.flatnonzero(hit & ~np.concatenate([[False], hit[:-1]])) / 500


def in_mix(fx: np.ndarray, mix: np.ndarray, t: float) -> tuple[float, float]:
    """Matched filter: how clearly the stem's event at t stands in the film's own audio (z against
    the correlation elsewhere in the next half second), and at what gain. High-passed so the voice,
    mostly low, does not drown a key typed under it."""
    lead, body, reach = 80, 640, 4000
    pad = reach + body + lead  # an event near the film's start or end: zeros outside, never counted as evidence
    fx, mix = np.pad(fx, pad), np.pad(mix[:len(fx)], (pad, pad + max(len(fx) - len(mix), 0)))
    i = int(t * media.SR) + pad
    tmpl = np.diff(fx[i - lead:i + body])
    seg = np.diff(mix[i - reach - lead:i + reach + body])
    c = np.correlate(seg, tmpl, "valid")
    lag = np.arange(len(c)) - reach
    start = i - reach - lead + np.arange(len(c))  # where each lag's window starts in the padded mix
    real = (start >= pad) & (start + body + lead <= len(mix) - pad)
    near = np.abs(lag) <= int(PRESENT_LAG * media.SR)  # stem and mix share one timeline
    far = (np.abs(lag) > 2 * int(FRAME * media.SR)) & real
    if far.sum() < 1000:
        return 0.0, 0.0
    spread = 1.4826 * np.median(np.abs(c[far] - np.median(c[far]))) + 1e-12
    k = np.flatnonzero(near)[np.abs(c[near]).argmax()]
    return float(abs(c[k]) / spread), float(c[k] / (tmpl @ tmpl + 1e-12))


def sounds(film, m, h):
    fps, dur = m.probe["fps"] or 30, m.probe["vdur"]
    fx = media.stem(film.sfx)
    keys = sum(s.kind == "key" for s in film.sounds)
    bad = []
    if film.typing and keys < MIN_KEYS:
        bad.append(f"{keys} key sounds declared; typing needs at least {MIN_KEYS}, one per character")
    if fx is not None and abs(len(fx) / media.SR - dur) > AV_SLACK:
        bad.append(f"sfx.wav is {len(fx) / media.SR:.2f} s, the film {dur:.2f} s; render the stem as long as the film")
    if not film.sounds:
        loud = fx is not None and level_db(fx, media.SR // 20).max(initial=-100) > STEM_SILENT
        if loud:
            bad.append("sfx.wav holds sound but no sounds are declared; declare each one")
        return ok("sounds on their frames", "sound", bad, "no sounds declared and the effects stem is silent or absent", sounds=0)
    if fx is None:
        bad.append("sounds are declared but there is no sfx.wav; deliver the effects alone beside the film")
        return ok("sounds on their frames", "sound", bad, "", sounds=len(film.sounds))
    times = np.sort([s.t for s in film.sounds])
    dup = times[1:][np.diff(times) < FRAME / 2]
    if len(dup):
        bad.append(f"{len(dup)} declared sounds repeat a time already declared, first at {dup[0]:.2f} s; declare each sound once")
    heard, mix = onsets(fx), m.audio
    silent, offbeat, unseen, absent = [], [], [], []
    for t in times:
        near = heard[np.abs(heard - t) <= 0.1]
        if not len(near):
            silent.append(t)
            continue
        on = near[np.abs(near - t).argmin()]
        n0 = int(round(t * fps))
        seen = [n for n in range(max(n0 - 2, 0), min(n0 + 3, len(m.change))) if m.change[n] >= SEEN]
        if not seen:
            unseen.append(t)
        else:
            frame = min(seen, key=lambda n: abs(n / fps - on))
            if abs(on - frame / fps) > FRAME:
                offbeat.append((t, on - frame / fps))
        z, gain = in_mix(fx, mix, on)
        if z < PRESENT_Z or not PRESENT_GAIN[0] <= gain <= PRESENT_GAIN[1]:
            absent.append(t)
    undeclared = [x for x in heard if np.abs(times - x).min() > FRAME]
    allowed = np.zeros(len(fx) // (media.SR // 20) + 1, bool)
    for t in times:
        allowed[max(int((t - 0.03) * 20), 0):int((t + 0.3) * 20) + 1] = True
    noise = np.flatnonzero((level_db(fx, media.SR // 20) > STEM_SILENT) & ~allowed[:len(fx) // (media.SR // 20)])
    for name, found in (("are silent in sfx.wav", silent), ("have no change on screen", unseen)):
        if found:
            bad.append(f"{len(found)} declared sounds {name}, first at {found[0]:.2f} s")
    if offbeat:
        bad.append(f"{len(offbeat)} sounds are heard more than a frame from their picture change, first at {offbeat[0][0]:.2f} s "
                   f"({offbeat[0][1]:+.3f} s)")
    if len(absent) > (1 - PRESENT_SHARE) * len(times):
        bad.append(f"{len(absent)} sounds in sfx.wav are not in the film's audio, first at {absent[0]:.2f} s")
    if undeclared:
        bad.append(f"{len(undeclared)} sounds in sfx.wav are not declared, first at {undeclared[0]:.2f} s")
    if len(noise):
        bad.append(f"sfx.wav is not silent between sounds, e.g. at {noise[0] / 20:.2f} s")
    return ok("sounds on their frames", "sound", bad, f"{len(times)} sounds in the stem, the mix and the picture on their frames",
              sounds=len(times), keys=keys, silent=len(silent), offbeat=len(offbeat), unseen=len(unseen),
              absent=len(absent), undeclared=len(undeclared))


def quiet(film, m, h):
    """Anything loud that is neither detected speech inside a declared sentence nor a declared sound
    the effects stem holds at that moment (and nothing else under it) is an undeclared sound."""
    env = h.env
    if not len(env):
        return Result("quiet otherwise", "sound", False, "no audio", {})
    t = np.arange(len(env)) / 100
    speech = speech_frames(m)[:len(env)]
    speech = np.pad(speech, (0, len(env) - len(speech)))
    level = np.percentile(env[speech], 95) if speech.any() else -20
    smooth = np.convolve(env, np.ones(5) / 5, "same")  # 50 ms
    floor = max(level - QUIET_BELOW, -60)
    # An onset Silero hears late: loud audio running without a break into speech, at most ONSET_REACH.
    reach = int(ONSET_REACH * 100)
    sounding = smooth > floor  # the very measure the undeclared-sound test uses
    for a, b in runs(~sounding):
        if a and b < len(sounding) and b - a < VAD_BRIDGE * 100:
            sounding[a:b] = True
    grown = speech.copy()
    for a, b in runs(speech):
        k = a
        while k > 0 and a - k < reach and sounding[k - 1]:
            k -= 1
        grown[k:a] = True
    inside = np.zeros(len(env), bool)
    for s in film.sentences:
        inside[(t >= s.start - TIME_TOL) & (t <= s.end + TIME_TOL)] = True
    allowed = grown & inside
    fx = media.stem(film.sfx) if film.sounds else None
    if fx is not None:
        hop = media.SR // 100
        mix = m.audio
        for s in film.sounds:
            a, b = max(int((s.t - 0.03) * media.SR), 0), int((s.t + 0.25) * media.SR)
            f, x = fx[a:b], mix[a:b]
            n = min(len(f), len(x)) // hop * hop
            if not n or level_db(fx[max(int((s.t - 0.01) * media.SR), 0):int((s.t + 0.05) * media.SR)], hop).max(initial=-100) <= STEM_SILENT:
                continue  # declared, but the stem holds nothing there: it excuses nothing
            g = float(np.clip((x[:n] @ f[:n]) / (f[:n] @ f[:n] + 1e-12), 0, 2))
            rest = np.convolve(level_db(x[:n] - g * f[:n], hop), np.ones(5) / 5, "same")
            i0 = a // hop
            allowed[i0:i0 + len(rest)] |= rest[:max(0, len(env) - i0)] <= floor  # the key, and nothing else under it
    loud = (~allowed) & (smooth > floor)
    found = runs(loud)
    bad = [f"undeclared sound at {a / 100:.2f}-{b / 100:.2f} s, {smooth[a:b].max() - level:+.0f} dB from the voice; "
           "remove it or declare it" for a, b in found]
    return ok("quiet otherwise", "sound", bad, f"gaps stay {QUIET_BELOW} dB under the voice",
              loud_seconds=float(sum(b - a for a, b in found) / 100), speech_db=float(level))


def loudness(film, m, h):
    L, bad = m.loudness, []
    if L["lufs"] is None:
        bad.append("no loudness could be measured: the audio track is missing or silent")
    elif not LUFS[0] <= L["lufs"] <= LUFS[1]:
        bad.append(f"integrated loudness {L['lufs']} LUFS; normalise to about -16 (range {LUFS[0]:g} to {LUFS[1]:g})")
    if L["clipped"] > MAX_CLIPPED or (L["true_peak"] or 0) > MAX_TRUE_PEAK:
        bad.append(f"audio clips: {L['clipped']:.2%} of samples at full scale, true peak {L['true_peak']} dBTP; lower the gain")
    return ok("loudness", "sound", bad, f"{L['lufs']} LUFS, true peak {L['true_peak']} dBTP", **L)


CHECKS = (plays, streams, long_enough, really_1080p, really_30fps, no_empty_frames, manifest_coherent, voice_says,
          sentence_times, about_request, no_repeats, not_rushed, no_rushed_stretch, rests, no_dead_air, terms,
          picture_moves, one_mover, sounds, quiet, loudness)


# --- cast --------------------------------------------------------------------------------------------

def compositions(film: Film) -> list[tuple[np.ndarray, float, float]]:
    """Each still picture as what is drawn, cropped to its bounds and scaled to 32x32, with its aspect:
    the same drawings moved, resized or mirrored give the same composition. A film that never settles
    uses its sampled frames instead."""
    m = media.measure(film.video, film.work)
    drawn = [i for i, mk in enumerate(m.masks) if mk.mean() >= 0.005]
    keep = [i for i in drawn if m.shots[i]["settled"]]
    out = []
    for i in keep if len(keep) >= 3 else drawn:
        ys, xs = np.nonzero(m.masks[i])
        crop = m.masks[i][ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        small = np.asarray(Image.fromarray(crop.astype(np.uint8) * 255).resize((32, 32), Image.Resampling.BILINEAR)) > 127
        pic = (small, crop.shape[1] / crop.shape[0], m.shots[i]["t"])
        if all(likeness(pic, o) < 0.9 for o in out):  # each distinct picture once, however long it stays
            out.append(pic)
    return out


def likeness(a, b) -> float:
    if max(a[1], b[1]) / min(a[1], b[1]) > SAME_ASPECT:
        return 0.0
    best = 0.0
    for flip in (b[0], b[0][:, ::-1], b[0][::-1], b[0][::-1, ::-1]):
        best = max(best, (a[0] & flip).sum() / max((a[0] | flip).sum(), 1))
    return best


def same_pictures(a: Film, b: Film) -> list[Result]:
    """Two films on different topics must not be the same drawings with the words swapped."""
    A, B = compositions(a), compositions(b)
    if not A or not B:
        return [Result("pictures not shared", "cast", False, "a film has nothing drawn to compare", {})]
    sim = np.array([[likeness(x, y) for y in B] for x in A])
    share_a, share_b = float((sim.max(1) >= SAME_IOU).mean()), float((sim.max(0) >= SAME_IOU).mean())
    i, j = np.unravel_index(sim.argmax(), sim.shape)
    bad = [f"{max(share_a, share_b):.0%} of the pictures are the same drawing in both films, moved, scaled or mirrored "
           f"(e.g. {A[i][2]:.2f} s and {B[j][2]:.2f} s); draw each topic its own pictures"] \
        if max(share_a, share_b) > SAME_SHARE else []
    return [ok("pictures not shared", "cast", bad, f"{max(share_a, share_b):.0%} of pictures shared",
               share_a=share_a, share_b=share_b)]
