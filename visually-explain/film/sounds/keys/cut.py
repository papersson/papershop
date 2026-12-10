"""Remake the bundled CC0 strokes from the pinned MP3; no download at build time.

Run with the project's Python: cut.py SOURCE.mp3 [--out DIRECTORY]. ffmpeg must be on PATH.
The 24 kHz mono decode uses ffmpeg's default swresample, then only PCM rounding and fades.
Windows were selected from 4 ms RMS rises (>10 dB), then inspected at 1 ms resolution.
Each starts before the strong attack and retains the later impact and decay.
The final 10 ms fades only after the 5 ms RMS envelope falls below -35 dB.
The switch's small internal impacts belong to the same stroke, not another typed character.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import wave
from pathlib import Path

import numpy as np

RATE = 24_000
SOURCE_SHA256 = "92386b0b0d956578ac70ed9740739cc9ef0ec97d760337d9dc7660852573635e"
STARTS = (15493, 24127, 34480, 54262, 62242, 88511, 74355, 136102, 152050, 178573)
# Last above-threshold 5 ms window in the first 300 ms, plus a 10 ms tail fade.
# The old seventh stroke overlaps the following action at 210 ms; use an isolated one.
LENGTHS_MS = (220, 260, 220, 180, 255, 195, 260, 180, 230, 200)
SECOND_MS = (115, 125, 135, 110, 120, 110, 85, 95, 90, 120)


def cut(source: Path, out: Path) -> None:
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("source SHA-256 does not match the pinned Freesound MP3")
    decoded = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", str(source), "-ar", str(RATE), "-ac", "1",
        "-f", "f32le", "-",
    ])
    samples = np.frombuffer(decoded, dtype="<f4")
    out.mkdir(parents=True, exist_ok=True)
    strokes = []
    for i, (start, ms) in enumerate(zip(STARTS, LENGTHS_MS), 1):
        end = start + ms * RATE // 1000
        x = samples[start:end].astype(np.float64).copy()
        x[:12] *= np.linspace(0, 1, 12)  # 0.5 ms, before the attack
        x[-240:] *= np.linspace(1, 0, 240)  # 10 ms, in the decay
        pcm = np.rint(np.clip(x, -1, 32767 / 32768) * 32768).astype("<i2")
        path = out / f"key-{i:02}.wav"
        with wave.open(str(path), "wb") as w:
            w.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            w.writeframes(pcm.tobytes())
        data = path.read_bytes()
        strokes.append({
            "file": path.name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            "start_sample": start, "end_sample": end,
            "start_seconds": start / RATE, "end_seconds": end / RATE,
            "second_impact_ms": SECOND_MS[i - 1],
        })
    provenance = {
        "title": "Mechanical Keyboard Typing Cherry Blue Switches",
        "source_url": "https://cdn.freesound.org/previews/638/638035_2278166-hq.mp3",
        "source_sha256": SOURCE_SHA256, "source_bytes": len(raw),
        "creator": "simeonradivoev",
        "homepage": "https://freesound.org/people/simeonradivoev/sounds/638035/",
        "license": "CC0-1.0", "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "sample_rate": RATE, "channels": 1, "sample_width": 2,
        "fade_in_samples": 12, "fade_out_samples": 240,
        "strokes": strokes,
    }
    (out / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, default=Path(__file__).parent)
    args = parser.parse_args()
    cut(args.source, args.out)
