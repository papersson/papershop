"""The template scenes draw the same pixels after an engine change that should not touch pixels (owners,
box text): their stills at fixed times, decoded, hash as they did when recorded. Hashes depend on the
browser and the fonts, so each machine kind keeps its own record; a machine with none skips, naming
how to record (STUDIO_RECORD_STILLS=1, on an engine known to be right)."""
import hashlib
import json
import os
import platform
import re
import subprocess

import pytest

from studio_kit import proc
from studio_kit import timeline as tl
from studio_kit.engine import Engine
from studio_kit.env import ROOT
from test_live_engine import needs_engine

RECORD = ROOT / "kit" / "tests" / "fixtures" / "template-stills.json"
TIMES = (0.4, 1.2, 2.5, 4.0, 5.6)
CUES = {"open": 1.0, "close": 4.0, "click": 0.5}


def fingerprint():
    """The machine kind: system, processor and the fonts the browser falls back to."""
    fonts = ""
    try:
        fonts = subprocess.run(["fc-match", "-f", "%{file}\n", "sans-serif"], capture_output=True, text=True).stdout
        fonts += subprocess.run(["fc-match", "-f", "%{file}\n", "monospace"], capture_output=True, text=True).stdout
    except OSError:
        pass
    fonts = re.sub(r"/nix/store/[a-z0-9]{32}-", "/nix/store/", fonts)
    return f"{platform.system()}-{platform.machine()}-" + hashlib.sha1(fonts.encode()).hexdigest()[:10]


def fill(scene):
    """A template with its placeholders filled: cue placeholders by the cues above, the rest by their words."""
    scene = scene.replace("{{opens into depth}}", "open").replace("{{flattens again}}", "close").replace("{{the click}}", "click")
    return re.sub(r"'\{\{([^}]*)\}\}'", lambda m: repr(m.group(1)), scene)


def templates():
    return sorted(p for p in (ROOT / "templates" / "live" / "scenes").glob("example-*.js"))


def video(tmp_path, scene):
    (tmp_path / "scenes").mkdir()
    (tmp_path / "scenes" / "s1.js").write_text(fill(scene))
    for f in (ROOT / "templates" / "live" / "scenes").glob("*.js"):       # siblings a template imports
        if not (tmp_path / "scenes" / f.name).exists():
            (tmp_path / "scenes" / f.name).write_text(fill(f.read_text()))
    narration = [{"id": f"s1_0{i}", "clip": "s1", "text": text, "caption": text, "paragraph": 0, "start": a, "end": b, "words": []}
                 for i, (text, a, b) in enumerate([("A phrase in sentence 1 lands here.", 0.3, 1.8),
                                                   ("The second sentence follows.", 2.0, 3.6),
                                                   ("The third one closes.", 3.8, 5.5)], 1)]
    t = {"version": 1, "fps": 30, "duration": 6.0, "cues": CUES,
         "tracks": {"scene": [{"id": "s1", "engine": "live", "title": "One", "start": 0.0, "end": 6.0}],
                    "narration": narration, "captions": tl.chunk_captions(narration), "audio": []}}
    (tmp_path / "timeline.json").write_text(json.dumps(t))
    (tmp_path / "video.json").write_text(json.dumps({"title": "t", "engine": "live"}))


def hashes(tmp_path, scene):
    video(tmp_path, scene)
    reqs = [{"clip": "s1", "t": t, "out": str(tmp_path / f"{t}.png")} for t in TIMES]
    Engine(tmp_path).stills(reqs)
    return [hashlib.sha256(proc.ffmpeg("-i", r["out"], "-f", "rawvideo", "-pix_fmt", "rgba", "-", capture_output=True).stdout)
            .hexdigest()[:16] for r in reqs]


@needs_engine
def test_template_stills_hash_as_recorded(tmp_path):
    record = json.loads(RECORD.read_text()) if RECORD.exists() else {}
    got = {}
    for i, f in enumerate(templates()):
        folder = tmp_path / str(i)
        folder.mkdir()
        try:
            got[f.name] = hashes(folder, f.read_text())
        except Exception as e:                     # a template that needs what this fixture lacks is left out
            got[f.name] = f"not rendered: {type(e).__name__}"
    key = fingerprint()
    if os.environ.get("STUDIO_RECORD_STILLS"):
        record[key] = got
        RECORD.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    if key not in record:
        pytest.skip(f"no template still hashes recorded for {key}; record them with STUDIO_RECORD_STILLS=1 before an engine change")
    assert {name: got.get(name) for name in record[key]} == record[key]      # a template added later has no record
