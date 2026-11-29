"""Paid narration is cached by a key of its request: re-takes must never move the key of a chunk that
has none, or every response would be bought again. The names below were recorded from the kit before
re-takes existed (Studio 0.39.1)."""
import json

from studio_kit import narration as nr


def settings(tmp_path, cfg):
    (tmp_path / "narration.json").write_text(json.dumps(cfg))
    return nr.Settings(tmp_path)


ELEVEN = {"engine": "elevenlabs", "elevenlabs": {"voice": "Narrator", "voice_id": "abc123"}}


def test_cache_names_without_retakes_are_the_ones_from_before(tmp_path):
    S = settings(tmp_path, ELEVEN)
    assert nr.eleven_request(S, "A shelf holds the books.", "Before.", "After.")[1].name == "240dadac9106d715.json"
    S = settings(tmp_path, {**ELEVEN, "elevenlabs": {**ELEVEN["elevenlabs"], "seed": 7}})
    assert nr.eleven_request(S, "A shelf holds the books.", None, None)[1].name == "f6dca03c9e86d24b.json"
    assert nr.kokoro_key(settings(tmp_path, {}), "A shelf holds the books.") == "959def99a7345670"
