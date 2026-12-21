"""Unit, HTTP API, Range streaming, and CLI tests for `film/cutroom.py`."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import threading
import time
import urllib.error
import urllib.request

import pytest

from film import cutroom


def _make_mp4(path: Path, *, color: str = "0x182028", duration: float = 4.0, fps: int = 30) -> Path:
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
            f"color=c={color}:s=320x180:r={fps}:d={duration}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(path),
        ],
        check=True,
    )
    return path


def _make_two_part_mp4(path: Path) -> Path:
    """Create a 4s video whose second half is visually distinct from a dark v1."""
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
            "color=c=0x182028:s=320x180:r=30:d=2",
            "-f",
            "lavfi",
            "-i",
            "color=c=0xE68A1E:s=320x180:r=30:d=2",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(path),
        ],
        check=True,
    )
    return path


def _http_json(url: str, *, method: str = "GET", body: dict[str, object] | None = None) -> tuple[int, dict[str, object]]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def test_parse_srt_half_open_intervals() -> None:
    srt = (
        "1\n00:00:00,500 --> 00:00:03,250\nFirst line of script.\n\n"
        "2\n00:00:03,250 --> 00:00:07,000\nSecond line\nwrapped cleanly.\n"
    )
    cues = cutroom.parse_srt(srt)
    assert len(cues) == 2
    assert cues[0].start_s == 0.5
    assert cues[0].end_s == 3.25
    assert cues[1].start_s == 3.25
    assert cues[1].text == "Second line wrapped cleanly."


def test_discover_all_shoot_shapes(tmp_path: Path) -> None:
    # 1. Standalone flagship
    standalone = tmp_path / "ddia-dirty-reads"
    _make_mp4(standalone / "ddia-dirty-reads-60fps.mp4", duration=3.0)
    (standalone / "ddia-dirty-reads.srt").write_text(
        "1\n00:00:00,000 --> 00:00:03,000\nDirty reads expose uncommitted writes.\n",
        encoding="utf-8",
    )
    (standalone / "walkthrough.html").write_text("<html><body>walkthrough</body></html>", encoding="utf-8")
    (standalone / "timeline.json").write_text(
        json.dumps({"sentences": [{"id": "s1", "text": "Dirty reads.", "start": 0.0, "end": 3.0}]}),
        encoding="utf-8",
    )

    # 2. Sketch/final multi-round
    sf = tmp_path / "snapshot-visibility"
    _make_mp4(sf / "sketch-a" / "film" / "film.mp4", duration=2.0)
    _make_mp4(sf / "sketch-b" / "film" / "film.mp4", duration=2.5)
    _make_mp4(sf / "sketch-c" / "film" / "film.mp4", duration=2.2)
    _make_mp4(sf / "final" / "round1" / "film" / "film.mp4", duration=3.0)
    _make_mp4(sf / "final" / "round2" / "film" / "film.mp4", duration=3.5)
    (sf / "sketches.md").write_text(
        "# Sketches\n\n## Sketch a\n- Spine: Table view\n- Length: 2.0 s\n\n"
        "## Sketch b\n- Spine: Snapshot wall\n- Length: 2.5 s\n\n"
        "## Sketch c\n- Spine: Exclusion gates\n- Length: 2.2 s\n",
        encoding="utf-8",
    )

    # 3. Standard DSL folder
    dsl = tmp_path / "mvcc-dsl"
    _make_mp4(dsl / "film.mp4", duration=2.0)
    (dsl / "plan.txt").write_text("T How MVCC works\n", encoding="utf-8")
    (dsl / "film.json").write_text(
        json.dumps({
            "chapters": [{"title": "Opening", "start": 0.0, "end": 2.0}],
            "sentences": [{"text": "Say tx 12 starts.", "start": 0.0, "end": 2.0, "chapter": 0}],
        }),
        encoding="utf-8",
    )

    # 4. Minimal single-MP4 shoot
    minimal = tmp_path / "quick-clip"
    _make_mp4(minimal / "clip.mp4", duration=2.0)

    # Non-film dir should be skipped
    (tmp_path / "audits").mkdir()
    (tmp_path / "empty-dir").mkdir()

    fleet = cutroom.discover_fleet([tmp_path])
    by_slug = {f.slug: f for f in fleet}
    assert set(by_slug) == {"ddia-dirty-reads", "snapshot-visibility", "mvcc-dsl", "quick-clip"}

    assert by_slug["ddia-dirty-reads"].shape == "standalone"
    assert by_slug["ddia-dirty-reads"].title == "DDIA dirty reads"
    assert by_slug["ddia-dirty-reads"].walkthrough_path is not None

    assert by_slug["snapshot-visibility"].shape == "sketch_final"
    assert len(by_slug["snapshot-visibility"].versions) == 2
    sf_state = cutroom.load_state(by_slug["snapshot-visibility"])
    assert len(sf_state.decisions) == 1
    assert sf_state.decisions[0].source == "sketches"
    assert [o.id for o in sf_state.decisions[0].options] == ["a", "b", "c"]

    assert by_slug["mvcc-dsl"].shape == "dsl"
    assert by_slug["mvcc-dsl"].title == "How MVCC works"

    assert by_slug["quick-clip"].shape == "minimal"
    assert len(by_slug["quick-clip"].versions) == 1


def test_visual_diff_and_caching(tmp_path: Path) -> None:
    film_dir = tmp_path / "diff-film"
    v1_mp4 = _make_mp4(film_dir / "cutroom" / "versions" / "v1.mp4", color="0x182028", duration=4.0)
    v2_mp4 = _make_two_part_mp4(film_dir / "film.mp4")
    assert v1_mp4.is_file() and v2_mp4.is_file()

    film = cutroom.discover_single_film(film_dir)
    assert film is not None
    assert len(film.versions) == 2

    cache = film_dir / "cutroom" / "diffs" / "v1_v2.json"
    spans = cutroom.compute_visual_diff(film.versions[0], film.versions[1], cache, (), ())
    assert len(spans) >= 1
    assert cache.is_file()
    # Second half (2s..4s) changed visually
    assert any(s.end_s >= 3.0 and s.start_s >= 1.5 for s in spans)

    # Cached read matches identically
    spans_cached = cutroom.compute_visual_diff(film.versions[0], film.versions[1], cache, (), ())
    assert spans_cached == spans


def test_http_api_range_streaming_annotations_and_handoff(tmp_path: Path) -> None:
    film_dir = tmp_path / "mvcc-test"
    _make_mp4(film_dir / "cutroom" / "versions" / "v1.mp4", color="0x141820", duration=4.0)
    _make_two_part_mp4(film_dir / "mvcc-test-60fps.mp4")
    (film_dir / "mvcc-test.srt").write_text(
        "1\n00:00:00,200 --> 00:00:02,000\nAccount two holds five hundred dollars.\n\n"
        "2\n00:00:02,000 --> 00:00:04,000\nTransaction thirteen writes four hundred.\n",
        encoding="utf-8",
    )
    (film_dir / "walkthrough.html").write_text("<html><body>wt</body></html>", encoding="utf-8")
    _make_mp4(film_dir / "opt-ink.mp4", color="0x222222", duration=1.5)
    _make_mp4(film_dir / "opt-color.mp4", color="0x114466", duration=1.5)

    # Post an agent decision via CLI helper
    card = cutroom.post_decision(
        film_dir,
        title="Opening aesthetic",
        question="Ink sketch or full color?",
        option_specs=[
            "ink:Ink:opt-ink.mp4:Hand-drawn blueprint feel",
            "color:Color:opt-color.mp4:Rich darkroom palette",
        ],
        recommend="color",
    )
    assert card.id.startswith("dec_")

    hook_marker = tmp_path / "hook-fired.txt"
    server = cutroom.CutroomServer(
        ("127.0.0.1", 0),
        [tmp_path],
        on_ready_cmd=f'printf "%s:%s" "$CUTROOM_FILM_SLUG" "$CUTROOM_STATUS" > "{hook_marker}"',
    )
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"

    try:
        with urllib.request.urlopen(f"{base}/film/mvcc-test", timeout=10) as resp:
            assert b'href="/app-icons/manifest.webmanifest"' in resp.read()
        with urllib.request.urlopen(f"{base}/app-icons/manifest.webmanifest", timeout=10) as resp:
            assert resp.headers.get_content_type() == "application/manifest+json"
            manifest = json.load(resp)
        assert manifest["name"] == "Studio"
        for icon in manifest["icons"]:
            with urllib.request.urlopen(f"{base}/app-icons/{icon['src']}", timeout=10) as resp:
                assert resp.headers.get_content_type() == "image/png"
                header = resp.read(24)
                assert header.startswith(b"\x89PNG\r\n\x1a\n")
                assert icon["sizes"] == f"{int.from_bytes(header[16:20])}x{int.from_bytes(header[20:24])}"

        # 1. Fleet endpoint
        code, fleet = _http_json(f"{base}/api/fleet")
        assert code == 200
        films = fleet["films"]
        assert isinstance(films, list) and len(films) == 1
        assert films[0]["slug"] == "mvcc-test"

        # 2. HTTP 206 Partial Content Range streaming
        req = urllib.request.Request(
            f"{base}/media/mvcc-test/mvcc-test-60fps.mp4",
            headers={"Range": "bytes=0-511"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.status == 206
            assert resp.headers.get("Accept-Ranges") == "bytes"
            cr = resp.headers.get("Content-Range") or ""
            assert cr.startswith("bytes 0-511/")
            assert len(resp.read()) == 512

        # 3. Path traversal refusal
        traversal_code, _ = _http_json(f"{base}/media/mvcc-test/../../etc/passwd")
        assert traversal_code in (400, 403, 404)

        # 4. Room payload
        code, room = _http_json(f"{base}/api/films/mvcc-test")
        assert code == 200
        assert room["compare_from"] == 1
        assert room["selected_version"] == 2
        rev = room["state"]["revision"]
        assert isinstance(rev, int)

        # 5. Post note with freehand + box annotation (server-side numpy compositor)
        code, created = _http_json(
            f"{base}/api/films/mvcc-test/notes",
            method="POST",
            body={
                "time_s": 2.5,
                "version": 2,
                "quote": "Transaction thirteen writes four hundred.",
                "body": "Hold this highlight a beat longer.",
                "expected_revision": rev,
                "shapes": [
                    {
                        "kind": "freehand",
                        "color": "#F59E0B",
                        "width": 0.005,
                        "points": [[0.2, 0.3], [0.5, 0.35], [0.6, 0.6], [0.25, 0.55]],
                    },
                    {
                        "kind": "box",
                        "color": "#2DD4BF",
                        "width": 0.004,
                        "x": 0.65,
                        "y": 0.2,
                        "w": 0.2,
                        "h": 0.25,
                    },
                    {
                        "kind": "arrow",
                        "color": "#F97316",
                        "width": 0.004,
                        "x1": 0.15,
                        "y1": 0.8,
                        "x2": 0.42,
                        "y2": 0.52,
                    },
                    {
                        "kind": "line",
                        "color": "#F4F4F5",
                        "width": 0.004,
                        "x1": 0.1,
                        "y1": 0.15,
                        "x2": 0.35,
                        "y2": 0.15,
                    },
                ],
            },
        )
        assert code == 201
        note_id = created["note"]["id"]
        drawing_rel = created["note"]["drawing_path"]
        assert drawing_rel == f"cutroom/drawings/{note_id}.png"
        drawing_file = film_dir / drawing_rel
        assert drawing_file.is_file()
        assert drawing_file.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

        # 5b. Scrubber sprite sheet endpoint returns real image bytes
        with urllib.request.urlopen(f"{base}/thumb/mvcc-test/sprite?version=2", timeout=15) as sp_resp:
            assert sp_resp.status == 200
            sp_bytes = sp_resp.read()
            assert len(sp_bytes) > 500
            assert sp_bytes[:2] == b"\xff\xd8" or sp_bytes[:8] == b"\x89PNG\r\n\x1a\n"

        # 6. Optimistic concurrency rejects stale revision
        stale_code, _ = _http_json(
            f"{base}/api/films/mvcc-test/notes",
            method="POST",
            body={"time_s": 1.0, "body": "Stale write", "expected_revision": rev},
        )
        assert stale_code == 409

        # 7. Reply + resolve toggle
        rev2 = created["state"]["revision"]
        code, patched = _http_json(
            f"{base}/api/films/mvcc-test/notes/{note_id}",
            method="PATCH",
            body={"reply_body": "Add 1.5s hold here.", "expected_revision": rev2},
        )
        assert code == 200
        assert len(patched["state"]["notes"][0]["replies"]) == 1

        # 8. Decision multi-pick merge (ink+color)
        rev3 = patched["state"]["revision"]
        code, dec_res = _http_json(
            f"{base}/api/films/mvcc-test/decisions/{card.id}",
            method="POST",
            body={
                "picked": ["ink", "color"],
                "guidance": "Start in ink and dissolve into color.",
                "expected_revision": rev3,
            },
        )
        assert code == 200

        # Before explicit gate, his-notes.md must NOT exist
        assert not (film_dir / "his-notes.md").exists()

        # 9. Explicit gate: Feedback ready -> atomically writes his-notes.md & fires hook
        rev4 = dec_res["state"]["revision"]
        code, gate_res = _http_json(
            f"{base}/api/films/mvcc-test/status",
            method="POST",
            body={"status": "feedback_ready", "expected_revision": rev4},
        )
        assert code == 200
        notes_md = (film_dir / "his-notes.md").read_text(encoding="utf-8")
        assert "`[00:02.50]`" in notes_md
        assert "Hold this highlight a beat longer." in notes_md
        assert f"`{drawing_rel}`" in notes_md
        assert "Pick: `ink+color`" in notes_md
        assert "Start in ink and dissolve into color." in notes_md
        assert "Add 1.5s hold here." in notes_md

        # Wait briefly for async --on-ready hook
        deadline = time.monotonic() + 3.0
        while not hook_marker.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert hook_marker.is_file()
        assert hook_marker.read_text(encoding="utf-8") == "mvcc-test:feedback_ready"

        # 10. Approved -> returns final delivery assets including 3 hero thumbnails
        rev5 = gate_res["state"]["revision"]
        code, app_res = _http_json(
            f"{base}/api/films/mvcc-test/status",
            method="POST",
            body={"status": "approved", "expected_revision": rev5},
        )
        assert code == 200
        kinds = [a["kind"] for a in app_res["delivery"]]
        assert "video" in kinds
        assert "captions" in kinds
        assert "walkthrough" in kinds
        assert kinds.count("thumbnail") == 3

        # 11. Delivery ZIP bundles master MP4, SRT, walkthrough, and 3 hero PNGs
        import io, zipfile
        with urllib.request.urlopen(f"{base}/api/films/mvcc-test/delivery.zip", timeout=15) as zresp:
            assert zresp.status == 200
            with zipfile.ZipFile(io.BytesIO(zresp.read()), "r") as zf:
                names = set(zf.namelist())
                assert "mvcc-test-60fps.mp4" in names
                assert "mvcc-test.srt" in names
                assert "walkthrough.html" in names
                assert len([n for n in names if n.startswith("thumbnails/")]) == 3
    finally:
        server.shutdown()
        server.server_close()


def test_wait_snapshot_and_static_export(tmp_path: Path) -> None:
    film_dir = tmp_path / "loop-film"
    _make_mp4(film_dir / "film.mp4", duration=2.0)

    # Snapshot archives v1
    snap = cutroom.snapshot_version(film_dir, label="draft")
    assert snap.is_file()
    assert snap.name == "v1_draft.mp4"

    # Wait wakes up when status flips to feedback_ready
    result_holder: list[cutroom.CutroomState] = []

    def _waiter() -> None:
        st = cutroom.wait_for_handoff(film_dir, timeout_s=5.0, poll_s=0.05)
        result_holder.append(st)

    t = threading.Thread(target=_waiter, daemon=True)
    t.start()
    time.sleep(0.15)
    assert cutroom.main(["status", str(film_dir), "--set", "feedback_ready"]) == 0
    t.join(timeout=3.0)
    assert not t.is_alive()
    assert len(result_holder) == 1
    assert result_holder[0].status == "feedback_ready"
    assert (film_dir / "his-notes.md").is_file()

    # Static export builds self-contained bundle
    bundle_dir = tmp_path / "exported"
    index_html = cutroom.export_static_bundle(film_dir, bundle_dir)
    assert index_html.is_file()
    assert (bundle_dir / "data.json").is_file()
    assert (bundle_dir / "fonts" / "Geist-Regular.otf").is_file()
    assert (bundle_dir / "media" / "film.mp4").is_file()
    assert (bundle_dir / "media" / "thumbs" / "hero-1.png").is_file()
    html_text = index_html.read_text(encoding="utf-8")
    assert "__CUTROOM_STATIC__" in html_text
    assert "url('fonts/" in html_text
    assert 'href="app-icons/favicon.svg"' in html_text
    assert 'href="/app-icons/' not in html_text
    assert (bundle_dir / "app-icons" / "favicon.svg").is_file()
    assert (bundle_dir / "app-icons" / "manifest.webmanifest").is_file()


def test_per_film_hook_and_sse_live_events(tmp_path: Path) -> None:
    film_dir = tmp_path / "live-film"
    _make_mp4(film_dir / "film.mp4", duration=2.0)

    marker = tmp_path / "per-film-hook.txt"
    assert cutroom.main(["hook", str(film_dir), "--cmd", f'printf "%s" "$CUTROOM_FILM_SLUG" > "{marker}"']) == 0
    assert cutroom.load_film_hook(film_dir) is not None

    server = cutroom.CutroomServer(("127.0.0.1", 0), [tmp_path], watch_interval_s=0.2)
    port = int(server.server_address[1])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    events_seen: list[str] = []

    def _listen_sse() -> None:
        try:
            with urllib.request.urlopen(f"{base}/api/events", timeout=5) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if line.startswith("data:"):
                        events_seen.append(line)
                        break
        except Exception:
            pass

    try:
        sse_thread = threading.Thread(target=_listen_sse, daemon=True)
        sse_thread.start()
        time.sleep(0.15)

        # Trigger Feedback ready -> should fire per-film hook AND push SSE update event
        code, res = _http_json(
            f"{base}/api/films/live-film/status",
            method="POST",
            body={"status": "feedback_ready"},
        )
        assert code == 200
        assert res["hook_triggered"] is True

        sse_thread.join(timeout=4.0)
        assert any("live-film" in ev for ev in events_seen), f"Expected SSE event, got {events_seen}"

        deadline = time.monotonic() + 3.0
        while not marker.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert marker.is_file()
        assert marker.read_text(encoding="utf-8") == "live-film"
        assert (film_dir / "cutroom" / "hook.log").is_file()

        # Clear hook via CLI
        assert cutroom.main(["hook", str(film_dir), "--clear"]) == 0
        assert cutroom.load_film_hook(film_dir) is None
    finally:
        server.shutdown()
        server.server_close()
