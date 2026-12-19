"""Tests for Cutroom's self-describing local control RPC, `media.levels`, and `frame.grab`."""
from __future__ import annotations

import json
import stat
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from film import cutroom, cutroom_rpc


def _make_video_with_audio_envelope(path: Path) -> Path:
    """Create a 3s MP4: [0..1s] loud 440Hz tone, [1..2s] silence, [2..3s] quiet 440Hz tone."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x102080:s=320x180:r=30:d=1.5",
            "-f",
            "lavfi",
            "-i",
            "color=c=0xE68A1E:s=320x180:r=30:d=1.5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=1",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=mono:d=1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=1",
            "-filter_complex",
            (
                "[0:v][1:v]concat=n=2:v=1:a=0[v];"
                "[2:a]volume=6.0[a0];"
                "[3:a]atrim=duration=1[a1];"
                "[4:a]volume=1.6[a2];"
                "[a0][a1][a2]concat=n=3:v=0:a=1[a]"
            ),
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(path),
        ],
        check=True,
    )
    return path


def _make_silent_video(path: Path, *, color: str = "0x182028", duration: float = 2.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=320x180:r=30:d={duration}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
    )
    return path


def _raw_http(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, object]]:
    req_headers = dict(headers or {})
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def test_command_catalog_matches_server_handlers(tmp_path: Path) -> None:
    film_dir = tmp_path / "catalog-film"
    _make_silent_video(film_dir / "film.mp4", duration=1.0)
    server = cutroom.CutroomServer(("127.0.0.1", 0), [tmp_path])
    try:
        builtins = {"ping", "commands.list", "types.list", "batch"}
        documented = set(cutroom_rpc.COMMAND_NAMES)
        implemented = set(server._rpc_handlers()) | builtins
        assert documented == implemented
    finally:
        server.server_close()


def test_media_levels_envelope_and_bounds(tmp_path: Path) -> None:
    mp4 = _make_video_with_audio_envelope(tmp_path / "tone_gap.mp4")

    full = cutroom_rpc.extract_media_levels(mp4, points=30)
    assert full.has_audio is True
    assert len(full.peak) == 30
    assert len(full.rms) == 30
    # First second: loud tone (~0.8); second second: silence (~0.0); third second: quiet tone (~0.2)
    first_peak = max(full.peak[1:9])
    valley_peak = max(full.peak[12:18])
    third_peak = max(full.peak[21:28])
    assert first_peak > 0.55
    assert valley_peak < 0.02
    assert 0.12 < third_peak < first_peak * 0.5

    # Sub-window strictly inside the silent breath valley
    valley = cutroom_rpc.extract_media_levels(
        mp4,
        from_ns=1_100_000_000,
        to_ns=1_900_000_000,
        points=10,
    )
    assert valley.has_audio is True
    assert len(valley.peak) == 10
    assert valley.max_peak < 0.02

    # Video without audio stream returns clean has_audio=False
    silent_mp4 = _make_silent_video(tmp_path / "no_audio.mp4", duration=1.0)
    no_aud = cutroom_rpc.extract_media_levels(silent_mp4, points=10)
    assert no_aud.has_audio is False
    assert no_aud.peak == ()
    assert no_aud.rms == ()

    # Bounds enforcement
    for bad_call in (
        lambda: cutroom_rpc.extract_media_levels(mp4, points=0),
        lambda: cutroom_rpc.extract_media_levels(mp4, points=cutroom_rpc.MAX_LEVEL_POINTS + 1),
        lambda: cutroom_rpc.extract_media_levels(mp4, from_ns=-1),
        lambda: cutroom_rpc.extract_media_levels(mp4, from_ns=1_000_000_000, to_ns=1_000_000_000),
        lambda: cutroom_rpc.extract_media_levels(mp4, from_ns=5_000_000_000),
    ):
        with pytest.raises(cutroom_rpc.RpcError) as exc_info:
            bad_call()
        assert exc_info.value.code == "bad_params"


def test_frame_grab_extracts_exact_png_and_caches(tmp_path: Path) -> None:
    mp4 = _make_video_with_audio_envelope(tmp_path / "split_color.mp4")
    out1 = tmp_path / "f1.png"
    out2 = tmp_path / "f2.png"

    g1 = cutroom_rpc.grab_frame_png(mp4, at_ns=500_000_000, out_path=out1, max_width=160)
    assert g1.cached is False
    assert g1.width == 160
    assert g1.height == 90
    assert out1.is_file()
    assert out1.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    # Re-grabbing with cache_mtime reuses cached PNG
    g1_cached = cutroom_rpc.grab_frame_png(
        mp4,
        at_ns=500_000_000,
        out_path=out1,
        max_width=160,
        cache_mtime=mp4.stat().st_mtime,
    )
    assert g1_cached.cached is True
    assert g1_cached.size_bytes == g1.size_bytes

    # Second half (orange) produces a distinct PNG from first half (blue)
    g2 = cutroom_rpc.grab_frame_png(mp4, at_ns=2_200_000_000, out_path=out2, max_width=160)
    assert g2.width == 160 and g2.height == 90
    assert out1.read_bytes() != out2.read_bytes()

    with pytest.raises(cutroom_rpc.RpcError) as exc_info:
        cutroom_rpc.grab_frame_png(mp4, at_ns=-10, out_path=tmp_path / "bad.png")
    assert exc_info.value.code == "bad_params"

    with pytest.raises(cutroom_rpc.RpcError) as exc_info2:
        cutroom_rpc.grab_frame_png(mp4, at_ns=0, out_path=tmp_path / "bad2.png", max_width=16)
    assert exc_info2.value.code == "bad_params"


def test_live_rpc_auth_discovery_batch_and_inspection(tmp_path: Path) -> None:
    film_dir = tmp_path / "rpc-film"
    _make_silent_video(film_dir / "cutroom" / "versions" / "v1.mp4", color="0x102080", duration=3.0)
    _make_video_with_audio_envelope(film_dir / "film.mp4")
    _make_silent_video(film_dir / "opt-a.mp4", color="0x111111", duration=1.0)
    _make_silent_video(film_dir / "opt-b.mp4", color="0x224466", duration=1.0)

    card = cutroom.post_decision(
        film_dir,
        title="Hook choice",
        question="A or B?",
        option_specs=["a:Option A:opt-a.mp4:Quiet", "b:Option B:opt-b.mp4:Bold"],
        recommend="b",
    )

    ctrl_path = tmp_path / "runtime" / "server.json"
    server = cutroom.CutroomServer(("127.0.0.1", 0), [tmp_path], control_file=ctrl_path)
    port = int(server.server_address[1])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    try:
        # 1. Discovery file written with owner-only 0600 permissions
        assert ctrl_path.is_file()
        assert stat.S_IMODE(ctrl_path.stat().st_mode) == 0o600
        ctrl_info = cutroom_rpc.read_control_file(ctrl_path)
        assert ctrl_info.port == port
        assert ctrl_info.token == server.rpc_token

        # 2. Auth enforcement on /api/rpc and introspection GET shortcuts
        st_no_auth, body_no_auth = _raw_http(f"{base}/api/rpc", method="POST", body={"method": "ping"})
        assert st_no_auth == 401
        assert body_no_auth["error"]["code"] == "unauthorized"

        st_bad_auth, _ = _raw_http(
            f"{base}/api/rpc/commands",
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert st_bad_auth == 401

        st_cmds, body_cmds = _raw_http(
            f"{base}/api/rpc/commands?prefix=note.",
            headers={"Authorization": f"Bearer {ctrl_info.token}"},
        )
        assert st_cmds == 200
        cmd_names = [c["name"] for c in body_cmds["result"]]
        assert cmd_names == ["note.add", "note.update", "note.delete"]

        st_types, body_types = _raw_http(
            f"{base}/api/rpc/types?name=MediaLevels",
            headers={"Authorization": f"Bearer {ctrl_info.token}"},
        )
        assert st_types == 200
        assert len(body_types["result"]) == 1
        assert body_types["result"][0]["name"] == "MediaLevels"

        # 3. Zero-dependency CutroomClient end-to-end
        client = cutroom_rpc.CutroomClient.from_control_file(ctrl_path)
        assert client.call("ping") == "pong"

        info = client.call("app.info")
        assert isinstance(info, dict)
        assert info["rpc_version"] == cutroom_rpc.RPC_VERSION
        assert info["film_count"] == 1

        films = client.call("films.list", {"brief": True})
        assert isinstance(films, list) and len(films) == 1
        assert films[0]["slug"] == "rpc-film"

        # 4. Bounded media.levels & frame.grab over RPC
        levels = client.call("media.levels", {"slug": "rpc-film", "points": 30})
        assert isinstance(levels, dict)
        assert levels["has_audio"] is True
        assert levels["points"] == 30
        assert max(levels["peak"][12:18]) < 0.02

        frame = client.call("frame.grab", {"slug": "rpc-film", "time_s": 2.2, "max_width": 160})
        assert isinstance(frame, dict)
        assert frame["cached"] is False
        assert frame["width"] == 160
        assert frame["height"] == 90
        # Grabbed PNG is directly servable via Cutroom's /media/ route
        with urllib.request.urlopen(f"{base}{frame['url']}", timeout=10) as fresp:
            assert fresp.status == 200
            assert fresp.read()[:8] == b"\x89PNG\r\n\x1a\n"

        # Second grab hits disk cache
        frame2 = client.call("frame.grab", {"slug": "rpc-film", "at_ns": 2_200_000_000, "max_width": 160})
        assert isinstance(frame2, dict) and frame2["cached"] is True

        # 5. Diff over RPC
        diff = client.call("film.diff", {"slug": "rpc-film", "from_version": 1, "to_version": 2})
        assert isinstance(diff, dict)
        assert diff["from"] == 1 and diff["to"] == 2
        assert len(diff["spans"]) >= 1

        # 6. Atomic batch: add two notes, list them, pick decision
        batch_res = client.batch([
            {"method": "note.add", "params": {"slug": "rpc-film", "time_s": 1.2, "body": "Breath valley looks clean."}},
            {"method": "note.add", "params": {"slug": "rpc-film", "at_ns": 2_400_000_000, "body": "Tighten orange cut."}},
            {"method": "notes.list", "params": {"slug": "rpc-film", "brief": True}},
            {"method": "decision.pick", "params": {"slug": "rpc-film", "decision_id": card.id, "picked": ["b"]}},
        ])
        assert isinstance(batch_res, dict)
        assert batch_res["ok"] is True
        assert batch_res["completed"] == 4
        listed_notes = batch_res["results"][2]["result"]
        assert len(listed_notes) == 2

        note_id = listed_notes[0]["id"]
        client.call("note.update", {"slug": "rpc-film", "note_id": note_id, "resolved": True, "reply_body": "Done."})
        open_notes = client.call("notes.list", {"slug": "rpc-film", "resolved": False, "brief": True})
        assert isinstance(open_notes, list) and len(open_notes) == 1

        # 7. Batch stops at first error (stale optimistic concurrency revision -> conflict)
        bad_batch = client.batch([
            {"method": "ping"},
            {"method": "status.set", "params": {"slug": "rpc-film", "status": "approved", "expected_revision": 0}},
            {"method": "ping"},
        ])
        assert isinstance(bad_batch, dict)
        assert bad_batch["ok"] is False
        assert bad_batch["completed"] == 1
        assert len(bad_batch["results"]) == 2
        assert bad_batch["results"][1]["error"]["code"] == "conflict"

        # 8. Nested batch, empty batch, oversized batch, and unknown method errors
        nested_out = client.batch([{"method": "batch", "params": {"commands": [{"method": "ping"}]}}])
        assert isinstance(nested_out, dict) and nested_out["ok"] is False
        assert nested_out["results"][0]["error"]["code"] == "bad_params"

        with pytest.raises(cutroom_rpc.RpcError) as empty_err:
            client.batch([])
        assert empty_err.value.code == "bad_params"

        with pytest.raises(cutroom_rpc.RpcError) as unk_err:
            client.call("does.not.exist")
        assert unk_err.value.code == "unknown_method"

        # 9. Delete note + handoff status.set
        client.call("note.delete", {"slug": "rpc-film", "note_id": note_id})
        handoff = client.call("status.set", {"slug": "rpc-film", "status": "feedback_ready"})
        assert isinstance(handoff, dict)
        assert (film_dir / "his-notes.md").is_file()
    finally:
        server.shutdown()
        server.server_close()

    # Discovery file removed cleanly on shutdown
    assert not ctrl_path.exists()


def test_control_file_removal_respects_newer_server_token(tmp_path: Path) -> None:
    ctrl_path = tmp_path / "server.json"
    info_new = cutroom_rpc.make_control_info(host="127.0.0.1", port=9999, token="new-token", roots=[tmp_path])
    cutroom_rpc.write_control_file(ctrl_path, info_new)
    cutroom_rpc.remove_control_file(ctrl_path, expected_token="old-token")
    assert ctrl_path.is_file()
    cutroom_rpc.remove_control_file(ctrl_path, expected_token="new-token")
    assert not ctrl_path.exists()


def test_cli_rpc_levels_and_frame_subcommands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    film_dir = tmp_path / "cli-film"
    _make_video_with_audio_envelope(film_dir / "film.mp4")

    # Offline `levels`
    assert cutroom.main(["levels", str(film_dir), "--points", "12"]) == 0
    levels_json = json.loads(capsys.readouterr().out)
    assert levels_json["slug"] == "cli-film"
    assert levels_json["points"] == 12
    assert levels_json["has_audio"] is True

    # Offline `frame`
    out_png = tmp_path / "grabbed.png"
    assert cutroom.main(["frame", str(film_dir), "--at", "2.0", "--max-width", "160", "--out", str(out_png)]) == 0
    frame_json = json.loads(capsys.readouterr().out)
    assert frame_json["width"] == 160
    assert frame_json["height"] == 90
    assert Path(frame_json["path"]) == out_png
    assert out_png.is_file()

    # Live `rpc` CLI against server.json
    ctrl_path = tmp_path / "server.json"
    server = cutroom.CutroomServer(("127.0.0.1", 0), [tmp_path], control_file=ctrl_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert cutroom.main(["rpc", "films.list", "--param", "brief=true", "--control-file", str(ctrl_path)]) == 0
        rpc_out = json.loads(capsys.readouterr().out)
        assert isinstance(rpc_out, list) and rpc_out[0]["slug"] == "cli-film"
    finally:
        server.shutdown()
        server.server_close()
