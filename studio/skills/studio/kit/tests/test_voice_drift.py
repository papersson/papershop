"""The voice as part of the cast: a paragraph in another voice is flagged and paragraphs of one voice
are not; re-takes move only their own chunk's key and are laid out blind. Synthetic audio; nothing is
fetched (the ElevenLabs calls are replaced)."""
import base64
import json

import pytest

np = pytest.importorskip("numpy")
sf = pytest.importorskip("soundfile")

from studio_kit import narration as nr, voice_drift  # noqa: E402

SR = 24000


def voice(f0, tilt, seconds, seed):
    """A buzz of harmonics of f0 whose level falls by `tilt` dB an octave, with a little jitter."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    f = f0 * (1 + 0.01 * rng.standard_normal())
    x = sum((10 ** (-tilt * np.log2(k) / 20)) * np.sin(2 * np.pi * f * k * t + rng.uniform(0, 6)) for k in range(1, 30) if f * k < SR / 2)
    return (0.1 * x / np.abs(x).max()).astype(np.float32)


def video(tmp_path, voices):
    audio, narration, at = [], [], 0.0
    for i, (f0, tilt) in enumerate(voices):
        audio.append(voice(f0, tilt, 2.0, i))
        narration.append({"id": f"s1_0{i + 1}", "clip": "s1", "text": "Words.", "paragraph": i, "start": at, "end": at + 2.0})
        at += 2.0
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio" / "narration.wav", np.concatenate(audio), SR)
    (tmp_path / "timeline.json").write_text(json.dumps({"version": 1, "fps": 30, "duration": at, "cues": {},
        "tracks": {"scene": [{"id": "s1", "engine": "live", "title": "A", "start": 0, "end": at}], "narration": narration}}))


def test_a_paragraph_in_another_voice_is_a_look_and_one_voice_is_not(tmp_path):
    video(tmp_path, [(120, 9), (121, 9), (119, 9), (120, 9), (122, 9), (240, 3)])
    rows, far = voice_drift.check(tmp_path)
    assert [r["paragraph"] for r in rows] == ["s1_06"] and rows[0]["severity"] == "warning"
    assert max(d for k, d in far.items() if k != "s1_06") < voice_drift.DRIFT_MADS


def eleven(tmp_path, retakes=None):
    (tmp_path / "narration.json").write_text(json.dumps({"engine": "elevenlabs", "elevenlabs": {"voice": "Narrator", "voice_id": "abc"},
                                                          **({"retakes": retakes} if retakes else {})}))
    return nr.Settings(tmp_path)


def test_a_retake_moves_only_its_own_key(tmp_path):
    first = nr.eleven_request(eleven(tmp_path), "Text.", "", "")[1].name
    S = eleven(tmp_path, {"s1_01": 2})
    assert nr.take_of(S, [("s1_01", "Text.", 0)]) == 2 and nr.take_of(S, [("s1_02", "Other.", 0)]) == 0
    assert nr.eleven_request(S, "Text.", "", "", 2)[1].name != first
    body, _ = nr.eleven_request(S, "Text.", "", "", 2)
    assert "take" not in json.dumps(body)                      # never sent, only keyed
    (tmp_path / "narration.json").write_text(json.dumps({"engine": "elevenlabs", "elevenlabs": {"voice": "Narrator", "voice_id": "abc", "seed": 5}}))
    assert nr.eleven_request(nr.Settings(tmp_path), "Text.", "", "", 2)[0]["seed"] == 7


def test_takes_are_fetched_only_when_asked_and_laid_out_blind(tmp_path, monkeypatch):
    from studio_kit import blind
    eleven(tmp_path)
    (tmp_path / "SCRIPT.md").write_text("# T\n\n## Script\n\n### 1. One\n\n> A shelf holds the books.\n")
    calls = []
    monkeypatch.setattr(nr, "eleven_key", lambda: "not-a-key")
    monkeypatch.setattr(nr, "eleven_balance", lambda key: 10_000)
    monkeypatch.setattr(nr, "eleven_call", lambda key, method, path, body=None: calls.append(body) or {
        "audio_base64": base64.b64encode(f"audio {len(calls)}".encode()).decode(), "alignment": {}})
    monkeypatch.setattr(blind, "picture", lambda path: path.read_bytes())
    files = voice_drift.takes(tmp_path, "s1_01", count=2)
    assert calls == [] and all(f is None for f in files.values())
    files = voice_drift.takes(tmp_path, "s1_01", count=2, fetch=True)
    assert len(calls) == 3 and all(files.values())
    out = blind.folder(tmp_path, "takes-s1_01-0-1-2")
    assert sorted(p.name for p in out.glob("*.mp3")) == ["s1_01-A.mp3", "s1_01-B.mp3", "s1_01-C.mp3"]
    voice_drift.choose(tmp_path, "s1_01", 2)
    assert json.loads((tmp_path / "narration.json").read_text())["retakes"] == {"s1_01": 2}
    voice_drift.choose(tmp_path, "s1_01", 0)
    assert "retakes" not in json.loads((tmp_path / "narration.json").read_text())
