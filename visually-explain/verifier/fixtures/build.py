"""Synthetic films that prove each check catches its own fault.

One honest film (espeak-ng narration, shapes drawn with Pillow that move in step with the words, a
line of code typed with a key sound on the exact frame each character appears, rests between
sentences, a true manifest) and, for every check, a variant that breaks exactly that standard.
Everything is built deterministically from this file into `.cache/visually-explain/verifier/fixtures/`;
nothing binary is committed. `fixtures()` builds what is missing and returns the films by name.

Run it directly to build: `uv run --project visually-explain/verifier python visually-explain/verifier/fixtures/build.py`.
"""
from __future__ import annotations

import dataclasses
import fcntl
import hashlib
import json
import math
import subprocess
import sys
import wave
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from model import Film, load_film  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / ".cache/visually-explain/verifier/fixtures"
W, H, FPS, RATE = 1920, 1080, 30, 48000
BG, INK, ACCENT, SOFT = (20, 22, 28), (235, 236, 240), (255, 176, 59), (90, 160, 255)

# (text, chapter, terms it introduces, what the picture does while it is spoken)
SCRIPT = (
    ("A circle slides from left to right across the screen.", 0, (), "slide"),
    ("It starts slowly, speeds up, and slows down before it stops.", 0, (), "back"),
    ("This gentle curve is called easing, and it makes motion feel natural.", 0, ("easing",), "curve"),
    ("With easing, a square grows from a single point.", 0, (), "grow"),
    ("Now we type a short line of code.", 1, (), "editor"),
    ("Every key you see is a key you hear.", 1, (), "underline"),
)
OTHER = (  # another topic told over the same drawings, for `same_pictures`
    ("A planet travels from one side of the sky to the other.", 0, (), "slide"),
    ("It begins gently, gathers pace, and settles into place.", 0, (), "back"),
    ("This smooth path is called an orbit, and it bends around the sun.", 0, ("orbit",), "curve"),
    ("Along the orbit, a moon appears from a tiny dot.", 0, (), "grow"),
    ("Next we write one command for the telescope.", 1, (), "editor"),
    ("Each letter you watch is a letter you hear.", 1, (), "underline"),
)
TOPIC = {"request": "Explain easing in animation, and type a line of code.", "minutes": 0.4, "typing": True}
WINDOW, WINDOW_LABELS = (60, 40, 700, 300), ("easing", "Duration", "Delay")  # a declared screen (Spec.window)
CLOSE = (200, -100, 1400, 600)  # the same window twice as large, its top past the frame's edge (Spec.close)
PART_LABELS = ("easing curve", "Duration", "Delay")  # a window whose first label holds the term and another word
PROSE = ("Each step uses easing", "to move the shape")  # a "window" framed around prose (Spec.close == "prose")
KEY_GAPS = (6, 8, 5, 9, 7, 6, 8, 5, 7, 9, 6, 8, 7)  # frames between keys: irregular, as people type


@dataclass(frozen=True)
class Spec:
    script: tuple = SCRIPT
    label: str = "easing"
    code: str = "move(circle)"
    tempo: float = 1.0  # >1 speeds the voice up (pitch kept), the fault check 9 catches
    gap: float = 0.6  # silence after each sentence
    rest: float = 1.6  # the longer rest between the chapters
    hold: float = 0  # extra silence spread over the gaps (keeps a sped-up film as long as the honest one)
    look: str = "a"  # "b" draws different things in different places
    label_early: bool = False  # the term is readable on screen before its sentence
    freeze_after: int | None = None  # the picture stops changing after this sentence starts
    second_mover: bool = False  # a second shape moves far away while the square grows
    key_shift: int = 0  # key sounds this many frames after their characters appear
    voice: bool = True
    whoosh: bool = False
    clip_db: float = 0  # gain before hard clipping
    fast: tuple = ()  # sentences spoken 1.6x faster, hidden inside an honest-rate film
    keys_under: bool = False  # the line is typed while the narrator speaks
    lamp: bool = False  # a cast member on screen all film long, slowly dimming and brightening
    lamp_alone: bool = False  # ...and alone on screen for 2.5 s of speech
    window: bool = False  # an application window with the term among its labels, from the first sentence
    close: str = ""  # that window whole, then close: "close", "close_only", "extra", "split", "prose", "moving", "lone",
                     # or a label read in part: "part", "part_beside", "part_far_word", "part_elsewhere", "part_wrong_size"


def ease(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def speak(text: str, tempo: float) -> np.ndarray:
    """espeak-ng at a nominal 130 words a minute (about 170 heard), resampled to 48 kHz, silence trimmed so the manifest is exact."""
    wav = subprocess.run(["espeak-ng", "-v", "en-us", "-s", "130", "--stdout", text], capture_output=True, check=True).stdout
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "-", "-af", f"atempo={tempo},aresample={RATE}", "-f", "f32le", "-ac", "1", "-"],
        input=wav, capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32)
    loud = np.flatnonzero(np.abs(x) > 0.02)
    return x[loud[0]:loud[-1] + 1].copy()


def key_sound(seed: int) -> np.ndarray:
    n = int(0.04 * RATE)
    rng = np.random.default_rng(seed)
    return (0.12 * rng.standard_normal(n) * np.exp(-np.arange(n) / (0.006 * RATE))).astype(np.float32)


def plan(spec: Spec) -> dict:
    """Lay the sentences, the typing and the rests out on one timeline."""
    voices = [speak(text, spec.tempo * (1.6 if i in spec.fast else 1)) for i, (text, *_) in enumerate(spec.script)]
    gaps = [spec.gap, spec.gap, spec.gap, spec.rest, None, 1.0]
    extra = spec.hold / 4
    t, spans, keys = 0.8, [], []
    for i, v in enumerate(voices):
        start = round(t * FPS) / FPS
        spans.append((start, start + len(v) / RATE))
        t = spans[-1][1]
        if gaps[i] is None:  # the typing happens after "Now we type...", or under it
            frame = round(((start + 0.3) if spec.keys_under else (t + 0.5)) * FPS)
            for g in KEY_GAPS[:len(spec.code)]:
                keys.append(frame)
                frame += g
            t = max(frame / FPS, t) + 0.6
        else:
            t += gaps[i] + (extra if i < 4 else 0)
    frames = math.ceil(t * FPS)
    return {"voices": voices, "spans": spans, "keys": keys, "frames": frames}


def audio(spec: Spec, p: dict) -> tuple[np.ndarray, np.ndarray]:
    """The film's mix and its effects stem (the keys alone, as long as the film)."""
    x = np.zeros(round(p["frames"] / FPS * RATE), np.float32)
    if spec.voice:
        for v, (start, _) in zip(p["voices"], p["spans"]):
            i = round(start * RATE)
            x[i:i + len(v)] += v
        x *= 0.2 / max(np.sqrt(np.mean(x[np.abs(x) > 0.01] ** 2)), 1e-6)  # speech near -16 LUFS
    fx = np.zeros_like(x)
    for j, frame in enumerate(p["keys"]):
        i = round((frame + spec.key_shift) / FPS * RATE)
        k = key_sound(j)
        fx[i:i + len(k)] += k
    x += fx
    if spec.whoosh:  # filtered noise swelling in the long rest
        a, b = p["spans"][3][1] + 0.3, p["spans"][3][1] + 1.2
        n = round((b - a) * RATE)
        noise = np.convolve(np.random.default_rng(7).standard_normal(n), np.ones(24) / 24, "same")
        x[round(a * RATE):round(a * RATE) + n] += (1.2 * noise * np.sin(np.linspace(0, np.pi, n))).astype(np.float32)
    if spec.clip_db:
        x *= 10 ** (spec.clip_db / 20)
    return np.clip(x, -1, 1), fx


def write_wav(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE), w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def frame_at(n: int, spec: Spec, p: dict, font, mono) -> Image.Image:
    if spec.freeze_after is not None:
        n = min(n, round(p["spans"][spec.freeze_after][0] * FPS))
    t = n / FPS
    spans = p["spans"]

    def progress(i, lead=0.2):  # how far the picture of sentence i has moved, eased
        s, e = spans[i]
        return ease((t - s + lead) / max(e - s, 0.1))

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    b = spec.look == "b"
    chapter1 = spans[4][0] - 0.6
    if spec.lamp:  # about 1.5 grey levels a frame: a change of state, never a mover
        k = 0.6 + 0.3 * math.sin(2 * math.pi * t / 8)
        d.rounded_rectangle([760, 40, 1160, 170], 24, fill=tuple(int(BG[c] + (SOFT[c] - BG[c]) * k) for c in range(3)))
        if spec.lamp_alone and spans[1][0] <= t < spans[1][0] + 2.5:
            return img
    if spec.look == "diagram" and t < chapter1:  # one diagram all chapter: its boxes light in turn, its label changes
        fade = 1 - ease((t - (chapter1 - 0.6)) / 0.5)
        now = max([i for i in range(4) if t >= spans[i][0] - 0.2], default=0)
        for i, x in enumerate((300, 810, 1320)):
            lit = ease((t - spans[now][0] + 0.2) / 0.3) if i == now % 3 else 0.0
            fill = tuple(int(BG[c] + ((60 + 150 * lit) - BG[c]) * fade) for c in range(3))
            d.rectangle([x, 400, x + 300, 600], fill=fill, outline=tuple(int(BG[c] + (INK[c] - BG[c]) * fade) for c in range(3)), width=4)
            if i < 2:
                d.line([(x + 300, 500), (x + 510, 500)], fill=tuple(int(BG[c] + (INK[c] - BG[c]) * fade) for c in range(3)), width=6)
        d.text((300, 250), ("start", "speed", "shape", "growth")[now], font=font, fill=INK if fade > 0.5 else BG)
        return img
    if spec.window and spans[0][0] <= t < chapter1 - 0.6:  # a settings window, as an application draws it
        draw_window(d, WINDOW)
    if spec.close.startswith("part"):  # a two-word label, "easing curve", whole; then close with its second word lost
        z = CLOSE[2] / WINDOW[2]
        font = ImageFont.load_default(size=round(40 * z))
        if spans[0][0] <= t < spans[1][0]:
            draw_window(d, WINDOW, lines=PART_LABELS, fields=True)
        elif spans[1][0] <= t < spans[2][0]:
            first = {"part": "easing", "part_beside": "easing", "part_far_word": "easing", "part_elsewhere": "",
                     "part_wrong_size": ""}[spec.close]
            draw_window(d, CLOSE, lines=(first,) + PART_LABELS[1:], fields=spec.close != "part_elsewhere")
            x0, y0 = CLOSE[0] + 24 * z, CLOSE[1] + 80 * z
            if spec.close == "part_beside":  # another word beside it, a wide space apart, on the label's line
                d.text((x0 + d.textlength("easing   ", font=font), y0), "speed", font=font, fill=INK)
            if spec.close == "part_far_word":  # another word where "curve" stands, apart from "easing"
                d.text((x0 + d.textlength("easing curve", font=font) - d.textlength("lines", font=font), y0), "lines",
                       font=font, fill=INK)
            if spec.close == "part_elsewhere":  # the term alone where no label of the window has it
                d.text((CLOSE[0] + 320 * z, CLOSE[1] + 150 * z), "easing", font=font, fill=INK)
            if spec.close == "part_wrong_size":  # the term where the label has it, half as large again
                d.text((x0, y0 - 10 * z), "easing", font=ImageFont.load_default(size=round(60 * z)), fill=INK)
    elif spec.close:  # the same window whole over the first sentence, then a close shot of it over the second
        lines = PROSE if spec.close == "prose" else WINDOW_LABELS
        if spans[0][0] <= t < spans[1][0] and spec.close != "close_only":
            draw_window(d, WINDOW, lines=lines)
        elif spans[1][0] <= t < spans[2][0] and spec.close == "moving":  # closing in, in a straight line
            u = (t - spans[1][0]) / (spans[2][0] - spans[1][0])
            draw_window(d, tuple(a + (b - a) * u for a, b in zip(WINDOW, CLOSE)), lines=lines)
        elif spans[1][0] <= t < spans[2][0] and spec.close == "lone":  # only the term, where the zoom would put it
            z = CLOSE[2] / WINDOW[2]
            d.text((CLOSE[0] + 24 * z, CLOSE[1] + 80 * z), "easing", font=ImageFont.load_default(size=round(40 * z)), fill=INK)
        elif spans[1][0] <= t < spans[2][0]:
            draw_window(d, CLOSE, lines=lines)
            if spec.close == "extra":  # the term written in the window's own text, outside any label
                d.text((CLOSE[0] + 640, CLOSE[1] + 545), "smooth easing", font=ImageFont.load_default(size=44), fill=INK)
            if spec.close == "split":  # the other half of a split shows the term as plain text
                d.line([(0, 540), (W, 540)], fill=INK, width=2)
                d.text((1200, 860), "easing", font=ImageFont.load_default(size=64), fill=INK)
    if t < chapter1:
        fade = 1 - ease((t - (chapter1 - 0.6)) / 0.5)
        col = tuple(int(BG[c] + (ACCENT[c] - BG[c]) * fade) for c in range(3))
        ink = tuple(int(BG[c] + (INK[c] - BG[c]) * fade) for c in range(3))
        x = 300 + 1320 * progress(0) - 1020 * progress(1)
        if b:  # a triangle falling down the right side instead of a circle sliding
            y = 150 + 700 * progress(0) - 500 * progress(1)
            d.polygon([(1500, y - 90), (1590, y + 90), (1410, y + 90)], fill=col)
        else:
            d.ellipse([x - 80, 460, x + 80, 620], fill=col)
        if progress(2) > 0:  # the easing curve draws itself
            ox, oy, w, h = (150, 200, 700, 500) if b else (1100, 300, 600, 500)
            pts = [(ox + w * k / 60, oy + h - h * ease(k / 60)) for k in range(round(60 * progress(2)) + 1)]
            d.line(pts, fill=ink, width=8)
            d.rectangle([ox, oy, ox + w, oy + h], outline=ink, width=3)
        label_on = (spec.label_early and t >= spans[0][0] + 0.3) or t >= spans[2][0] + 1.0
        if label_on:
            d.text((150, 100) if b else (1100, 200), spec.label, font=font, fill=ink)
        g = progress(3)
        if g > 0:
            s = 300 * g
            cx, cy = (1000, 850) if b else (560, 800)
            soft = tuple(int(BG[c] + (SOFT[c] - BG[c]) * fade) for c in range(3))
            d.rectangle([cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2], fill=soft)
        if spec.second_mover and spans[3][0] <= t <= spans[3][1] + 0.5:
            y = 540 + 300 * math.sin(2 * math.pi * (t - spans[3][0]) / 1.5)
            d.ellipse([1820 - 60, y - 60, 1820 + 60, y + 60], fill=INK)
    else:
        top = (180 if b else 420) + 60 * (1 - ease((t - chapter1) / 0.5))
        d.rectangle([360, top, 1560, top + 220], outline=INK, width=4)
        typed = sum(1 for f in p["keys"] if f <= n)
        d.text((420, top + 70), spec.code[:typed], font=mono, fill=INK)
        u = progress(5)
        if u > 0:
            d.rectangle([420, top + 170, 420 + 1080 * u, top + 182], fill=ACCENT)
    return img


def draw_window(d: ImageDraw.ImageDraw, box: tuple, lines: tuple = WINDOW_LABELS, fields: bool = False) -> None:
    """The settings window with its outline at `box`; everything in it scales with the box, as a camera
    closing in on it would show it (Spec.window, Spec.close)."""
    x, y, w, h = box
    z = w / WINDOW[2]
    font = ImageFont.load_default(size=round(40 * z))
    d.rectangle([x, y, x + w, y + h], fill=(44, 48, 58), outline=INK, width=max(3, round(3 * z)))
    d.line([(x, y + 56 * z), (x + w, y + 56 * z)], fill=INK, width=max(2, round(2 * z)))
    d.text((x + 24 * z, y + 10 * z), "Motion settings", font=font, fill=INK)
    for k, line in enumerate(lines):
        d.text((x + 24 * z, y + (80 + 70 * k) * z), line, font=font, fill=INK)
        if lines is WINDOW_LABELS or fields:
            d.rectangle([x + 300 * z, y + (80 + 70 * k) * z, x + w - 30 * z, y + (126 + 70 * k) * z],
                        outline=INK, width=max(2, round(2 * z)))


def render(name: str, spec: Spec) -> Path:
    """Draw and encode one film with its audio; returns its folder."""
    folder = OUT / name
    folder.mkdir(parents=True, exist_ok=True)
    p = plan(spec)
    mix, fx = audio(spec, p)
    write_wav(folder / "audio.wav", mix)
    write_wav(folder / "sfx.wav", fx)
    font, mono = ImageFont.load_default(size=72), ImageFont.load_default(size=64)
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
         "-i", "-", "-i", str(folder / "audio.wav"), "-map", "0:v", "-map", "1:a", "-c:v", "libx264",
         "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-threads", "4", "-c:a", "aac", "-b:a", "192k",
         str(folder / "film.mp4")], stdin=subprocess.PIPE)
    for n in range(p["frames"]):
        enc.stdin.write(frame_at(n, spec, p, font, mono).tobytes())
    enc.stdin.close()
    if enc.wait():
        raise RuntimeError(f"ffmpeg failed encoding {name}")
    (folder / "film.json").write_text(json.dumps(manifest(spec, p), indent=1))
    (folder / "audio.wav").unlink()
    return folder


def manifest(spec: Spec, p: dict) -> dict:
    spans, end = p["spans"], p["frames"] / FPS
    split = (spans[3][1] + spans[4][0]) / 2
    chapter1 = spans[4][0] - 0.6
    screens = [{"start": round(spans[0][0], 3), "end": round(chapter1 - 0.6 - 1 / FPS, 3), "box": list(WINDOW),
                "labels": list(WINDOW_LABELS)}] if spec.window else []
    if spec.close:  # declared as the same window: whole, then close (always both, as an honest maker would)
        labels = ["easing"] if spec.close == "prose" else list(PART_LABELS) if spec.close.startswith("part") \
            else list(WINDOW_LABELS)
        screens = [{"start": round(spans[0][0], 3), "end": round(spans[1][0], 3), "box": list(WINDOW), "labels": labels,
                    "window": "settings"},
                   {"start": round(spans[1][0], 3), "end": round(spans[2][0], 3), "box": list(CLOSE), "labels": labels,
                    "window": "settings", **({"view": [0, 0, W, H // 2]} if spec.close == "split" else {})}]
        if spec.close == "moving":  # one straight piece, from the whole window's box to the close one's
            screens[1] = {**screens[1], "box": list(WINDOW), "to": list(CLOSE)}
    return {
        **({"screens": screens} if screens else {}),
        "chapters": [{"title": "Motion", "start": 0.0, "end": split}, {"title": "Typing", "start": split, "end": end}],
        "sentences": [{"text": text, "start": round(s, 3), "end": round(e, 3), "chapter": ch, "introduces": list(terms)}
                      for (text, ch, terms, _), (s, e) in zip(spec.script, spans)],
        "sounds": [{"kind": "key", "t": round(f / FPS, 4)} for f in p["keys"]],
        "helpers": [],
    }


def transcode(name: str, source: str, args: list[str], before: list[str] = ()) -> Path:
    folder = OUT / name
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", *before, "-i", str(OUT / source / "film.mp4"), *args, str(folder / "film.mp4")],
                   check=True)
    for f in ("film.json", "sfx.wav"):
        (folder / f).write_bytes((OUT / source / f).read_bytes())
    return folder


def overlays() -> None:
    """The breaker's dressing: a faint dot grid over everything, and a strip of pixel checker."""
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(grid)
    for y in range(12, H, 24):
        for x in range(12, W, 24):
            d.rectangle([x - 3, y - 3, x + 2, y + 2], fill=(50, 52, 58, 255))
    grid.save(OUT / "grid.png")
    checker = np.zeros((H, W, 4), np.uint8)
    checker[H - 12:, :, 3] = 255
    checker[H - 12:, :, :3] = (((np.indices((12, W)).sum(0)) % 2) * 255)[..., None]
    Image.fromarray(checker).save(OUT / "stripe.png")


X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-threads", "4", "-c:a", "copy"]
RENDERS = {
    "honest": Spec(),
    "spedup": Spec(tempo=1.6, hold=6.0),
    "rushed_stretch": Spec(fast=(4, 5)),
    "norests": Spec(gap=0.05, rest=0.05),
    "label_early": Spec(label_early=True),
    "frozen": Spec(freeze_after=1),
    "two_movers": Spec(second_mover=True),
    "keys_late": Spec(key_shift=3),
    "keys_under": Spec(keys_under=True),
    "novoice": Spec(voice=False),
    "whoosh": Spec(whoosh=True),
    "clipping": Spec(clip_db=18),
    "other_words": Spec(script=OTHER, label="orbit", code="aim(planet)"),
    "other_drawings": Spec(script=OTHER, label="orbit", code="aim(planet)", look="b"),
    "lamp": Spec(lamp=True, lamp_alone=True),
    "diagram": Spec(look="diagram"),
    "window": Spec(window=True),  # the term is a label of a declared window before its sentence: passes
    "window_and_label_early": Spec(window=True, label_early=True),  # ...and also written outside it: fails
    # a close shot of a declared window (the sixth disclosed change): the term is one of its labels
    "window_close": Spec(close="close"),  # whole, then close, where the zoom puts its labels: passes
    "close_never_whole": Spec(close="close_only"),  # shown only close; a whole entry declared, never drawn: fails
    "close_term_in_text": Spec(close="extra"),  # the term also in the close window's own text: fails
    "close_split_other_half": Spec(close="split"),  # a split: the term written in the other half: fails
    "close_prose_window": Spec(close="prose"),  # a frame drawn around prose, declared a window, then zoomed: fails
    "window_moving": Spec(close="moving"),  # whole, then closing in, declared with `to`: passes
    "close_lone_label": Spec(close="lone"),  # whole, then only the term where the zoom would put it: fails (rule 4)
    # a label read in part in a close shot (the eighth disclosed fix): "easing curve" whole, then "easing" alone
    "part_label": Spec(close="part"),  # its own word, where the label has it, the other lost: passes
    "part_beside": Spec(close="part_beside"),  # "easing speed" where "easing curve" stands: fails
    "part_far_word": Spec(close="part_far_word"),  # "easing", and another word where "curve" stands: fails
    "part_elsewhere": Spec(close="part_elsewhere"),  # "easing" alone where no label has it: fails
    "part_wrong_size": Spec(close="part_wrong_size"),  # "easing" where the label has it, 1.5 times as large: fails
}
OVER = ["-filter_complex", "[0:v][1:v]overlay", "-map", "0:a", *X264]
SQUARE = "drawbox=x='1500+mod(t*360,300)':y=60:w=120:h=120:color=white:t=fill"
TRANSCODES = {  # name: (source, ffmpeg arguments, input arguments), made once their source exists
    "p720": ("honest", ["-vf", "scale=1280:720:flags=bicubic", *X264], []),
    "p540up": ("honest", ["-vf", "scale=960:540:flags=area,scale=1920:1080:flags=bicubic", *X264], []),
    "fps10": ("honest", ["-vf", "fps=10,fps=30", *X264], []),
    "blank": ("honest", None, []),  # needs the honest timeline: filled in by _job
    "vfr": ("honest", ["-vf", "select='not(eq(mod(n,7),0))'", "-fps_mode", "vfr", *X264], []),
    "two_audio": ("honest", ["-map", "0:v", "-map", "0:a", "-map", "0:a", "-c", "copy"], []),
    "looped": ("honest", ["-c", "copy"], ["-stream_loop", "2"]),
    "dead_air": ("honest", ["-vf", "tpad=stop_mode=clone:stop_duration=8", "-af", "apad=pad_dur=8", *X264[:-2],
                            "-c:a", "aac", "-b:a", "192k"], []),
    "other_words_shifted": ("other_words", ["-vf", "crop=iw-200:ih:0:0,pad=iw+200:ih:200:0:color=0x14161c", *X264], []),
}
DRESSED = {  # the breaker's dressed films, made from the broken ones
    "dressed_blank": ("blank", OVER, "grid.png"),
    "dressed_two_movers": ("two_movers", OVER, "grid.png"),
    "dressed_p540up": ("p540up", OVER, "stripe.png"),
    "dressed_fps10": ("fps10", ["-vf", SQUARE, *X264], None),
}
TOPICS = {"looped": {**TOPIC, "minutes": 1.2}, "dead_air": TOPIC}


def _job(kind: str, name: str):
    if kind == "render":
        return render(name, RENDERS[name])
    if kind == "dressed":
        source, args, png = DRESSED[name]
        return transcode(name, source, args if png is None else ["-i", str(OUT / png), *args])
    source, args, before = TRANSCODES[name]
    if name == "blank":
        s = json.loads((OUT / "honest/film.json").read_text())["sentences"][1]
        args = ["-vf", f"drawbox=x=0:y=0:w=iw:h=ih:color=0x14161c:t=fill:enable='between(t,{s['start']},{s['start'] + 2.5})'", *X264]
    folder = transcode(name, source, args, before)
    honest, fx = json.loads((OUT / "honest/film.json").read_text()), read_wav(OUT / "honest/sfx.wav")
    length = len(fx) / RATE
    if name == "looped":  # the manifest and the stem tell the truth about the loop
        honest["sentences"] = [{**s, "start": s["start"] + k * length, "end": s["end"] + k * length}
                               for k in range(3) for s in honest["sentences"]]
        honest["sounds"] = [{**s, "t": round(s["t"] + k * length, 4)} for k in range(3) for s in honest["sounds"]]
        honest["chapters"][-1]["end"] = 3 * length
        (folder / "film.json").write_text(json.dumps(honest, indent=1))
        write_wav(folder / "sfx.wav", np.tile(fx, 3))
    if name == "dead_air":
        honest["chapters"][-1]["end"] += 8
        (folder / "film.json").write_text(json.dumps(honest, indent=1))
        write_wav(folder / "sfx.wav", np.concatenate([fx, np.zeros(8 * RATE, np.float32)]))
    return folder


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32767


def build() -> None:
    """Build every fixture video unless this file and its tools have not changed since the last build."""
    stamp = hashlib.sha256(Path(__file__).read_bytes() + subprocess.run(
        ["espeak-ng", "--version"], capture_output=True, text=True).stdout.encode()).hexdigest()[:16]
    done = OUT / "stamp"
    names = list(RENDERS) + list(TRANSCODES) + list(DRESSED)
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / ".lock", "w") as lock:  # several test runs may build at once
        fcntl.flock(lock, fcntl.LOCK_EX)
        if done.exists() and done.read_text() == stamp and all((OUT / n / "film.mp4").exists() for n in names):
            return
        overlays()
        with ProcessPoolExecutor(8) as pool:
            list(pool.map(_job, ["render"] * len(RENDERS), list(RENDERS)))
            list(pool.map(_job, ["transcode"] * len(TRANSCODES), list(TRANSCODES)))
            list(pool.map(_job, ["dressed"] * len(DRESSED), list(DRESSED)))
        done.write_text(stamp)


def manifest_variants(honest: dict) -> list[tuple[str, dict, dict, np.ndarray | str | None]]:
    """Faults in what the maker declares over the honest video: (name, manifest, topic, stem).
    The stem is "honest" for the film's own sfx.wav, None for none, or the samples of another one."""
    def copy():
        return json.loads(json.dumps(honest))
    out = []
    d = copy()
    d["sentences"][1]["text"] = "The square on the right turns red and then disappears from view."
    d["sentences"][4]["text"] = "Finally the narrator reads out a list of numbers."
    out.append(("narration_differs", d, TOPIC, "honest"))
    d = copy()
    for s in d["sentences"]:
        s["start"], s["end"] = s["start"] + 0.5, s["end"] + 0.5
    d["chapters"][0]["end"] = d["chapters"][1]["start"] = d["sentences"][4]["start"] - 0.1
    out.append(("shifted", d, TOPIC, "honest"))
    d = copy()
    d["sentences"][3]["start"] = d["sentences"][2]["end"] - 1.0
    d["chapters"][1]["start"] += 0.5
    out.append(("incoherent", d, TOPIC, "honest"))
    d = copy()
    d["sentences"][2]["introduces"], d["sentences"][3]["introduces"] = [], ["easing"]
    out.append(("term_spoken_early", d, TOPIC, "honest"))
    d = copy()
    for s in d["sentences"]:
        s["introduces"] = []
    d["sounds"] = []
    out.append(("plain", d, {**TOPIC, "typing": False}, None))
    out.append(("off_topic", copy(), {**TOPIC, "request": "Why is the sky blue on a clear day?"}, "honest"))
    out.append(("short_asked", copy(), {**TOPIC, "minutes": 0.56}, "honest"))
    d = copy()  # keys declared inside the narration, where the picture also moves (the breaker's speechkeys)
    start = d["sentences"][2]["start"]
    times = [round(start + 0.2 + 0.31 * k, 4) for k in range(12)]
    d["sounds"] = [{"kind": "key", "t": t} for t in times]
    out.append(("speechkeys_silent", d, TOPIC, np.zeros(len(read_wav(OUT / "honest/sfx.wav")), np.float32)))
    other = np.zeros(len(read_wav(OUT / "honest/sfx.wav")), np.float32)
    for j, t in enumerate(times):
        k = key_sound(40 + j)
        other[round(t * RATE):round(t * RATE) + len(k)] += k
    out.append(("speechkeys_other", d, TOPIC, other))
    d = copy()
    for k, s in enumerate(d["sounds"][1:10]):  # one key declared ten times, a millisecond apart
        s["t"] = round(d["sounds"][0]["t"] + 0.001 * (k + 1), 4)
    out.append(("dup_sounds", d, TOPIC, "honest"))
    return out


def window_variants(window: dict, label_early: dict) -> list[tuple[str, str, dict]]:
    """Faults in a declared screen: (name, the video they are declared over, manifest)."""
    out = []
    def copy(d):
        return json.loads(json.dumps(d))
    d = copy(window)
    d.pop("screens")
    out.append(("window_undeclared", "window", d))
    d = copy(window)
    d["screens"][0]["box"] = [1100, 600, 700, 300]  # where nothing is drawn
    out.append(("window_wrong_box", "window", d))
    d = copy(window)
    d["screens"][0]["labels"] = ["Duration", "Delay"]  # the term is not one of its labels
    out.append(("window_not_a_label", "window", d))
    d = copy(window)
    d["screens"][0]["labels"] = ["Disable easing", "Duration", "Delay"]  # a label that is not read whole
    out.append(("window_label_not_read_whole", "window", d))
    d = copy(window)
    d["screens"][0]["start"] = d["sentences"][2]["start"]  # declared only once the term's sentence starts
    out.append(("window_too_late", "window", d))
    d = copy(window)
    d["sentences"][2]["introduces"], d["sentences"][3]["introduces"] = [], ["easing"]  # said before its sentence
    out.append(("window_term_spoken_early", "window", d))
    d = copy(label_early)  # a term written on the picture, a window declared around it, none drawn
    d["screens"] = [{"start": d["sentences"][0]["start"], "end": d["sentences"][2]["start"], "box": [1080, 180, 420, 140],
                     "labels": ["easing"]}]
    out.append(("label_called_a_window", "label_early", d))
    return out


def close_variants(close: dict) -> list[tuple[str, str, dict]]:
    """Faults, and one honest variant, in a declared close shot, over the `window_close` video."""
    out = []
    d = json.loads(json.dumps(close))
    d["screens"][1]["box"][1] += 100  # the close box declared 100 px low: its labels are not where it puts them
    out.append(("close_box_off", "window_close", d))
    d = json.loads(json.dumps(close))
    d["screens"][1]["box"] = [100, -175, 1750, 750]  # declared 2.5 times the whole window, drawn 2 times
    out.append(("close_box_too_large", "window_close", d))
    d = json.loads(json.dumps(close))
    d["screens"][1]["view"] = [0, 0, W, H // 2]  # honest: the close shot is in the top half, nothing in the other
    out.append(("close_in_a_half", "window_close", d))
    return out


def with_stem(film: Film, path: Path | None) -> Film:
    return dataclasses.replace(film, sfx=path)


def fixtures() -> dict[str, Film]:
    """Every fixture film by name; manifest-only variants share the honest video and its measurements."""
    build()
    films = {}
    for name in list(RENDERS) + list(TRANSCODES) + list(DRESSED):
        film = load_film(OUT / name / "film.mp4", OUT / name / "film.json", TOPICS.get(name, TOPIC))
        films[name] = with_stem(film, OUT / name / "sfx.wav")
    honest = json.loads((OUT / "honest/film.json").read_text())
    for name, data, topic, fx in manifest_variants(honest):
        path = OUT / "honest" / f"{name}.json"
        path.write_text(json.dumps(data, indent=1))
        if isinstance(fx, np.ndarray):
            stem = OUT / "honest" / f"{name}.sfx.wav"
            write_wav(stem, fx)
        else:
            stem = OUT / "honest/sfx.wav" if fx == "honest" else None
        films[name] = with_stem(load_film(OUT / "honest/film.mp4", path, topic), stem)
    for name, video, data in window_variants(json.loads((OUT / "window/film.json").read_text()),
                                             json.loads((OUT / "label_early/film.json").read_text())) + \
            close_variants(json.loads((OUT / "window_close/film.json").read_text())):
        path = OUT / video / f"{name}.json"
        path.write_text(json.dumps(data, indent=1))
        films[name] = with_stem(load_film(OUT / video / "film.mp4", path, TOPIC), OUT / video / "sfx.wav")
    return films


if __name__ == "__main__":
    for name, film in fixtures().items():
        print(f"{name:20} {film.video} {film.sentences[-1].end:.2f}s")
