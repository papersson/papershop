"""Headless Chromium end-to-end integration tests for Cutroom (desktop + mobile)."""
from __future__ import annotations

from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request

from film import cutroom
from review_browser import CDPClient


def _make_mp4(path: Path, *, color: str = "0x182028", duration: float = 4.0) -> Path:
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
            f"color=c={color}:s=640x360:r=30:d={duration}",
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
            "color=c=0x182028:s=640x360:r=30:d=2",
            "-f",
            "lavfi",
            "-i",
            "color=c=0xC2781A:s=640x360:r=30:d=2",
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


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextmanager
def _browser_session(chromium: str, url: str, width: int = 1440, height: int = 900):
    debug_port = _free_port()
    # Chrome's helpers can still be writing here when its main process has gone, so a late file is no failure.
    with tempfile.TemporaryDirectory(prefix="cutroom-chrome-", ignore_cleanup_errors=True) as user_data:
        proc = subprocess.Popen(
            [
                chromium,
                "--headless=new",
                "--no-sandbox",
                "--disable-gpu",
                "--disable-dev-shm-usage",
                "--autoplay-policy=no-user-gesture-required",
                f"--remote-debugging-port={debug_port}",
                f"--user-data-dir={user_data}",
                f"--window-size={width},{height}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            ws_url = None
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json", timeout=1) as r:
                        tabs = json.loads(r.read().decode("utf-8"))
                    page = next((t for t in tabs if t.get("type") == "page"), None)
                    if page and page.get("webSocketDebuggerUrl"):
                        ws_url = page["webSocketDebuggerUrl"]
                        break
                except Exception:
                    time.sleep(0.1)
            assert ws_url is not None, "Chromium CDP failed to start"
            cdp = CDPClient(ws_url)
            try:
                cdp.call("Page.enable")
                cdp.call("Runtime.enable")
                cdp.call("Log.enable")
                cdp.call(
                    "Emulation.setDeviceMetricsOverride",
                    {
                        "width": width,
                        "height": height,
                        "deviceScaleFactor": 1,
                        "mobile": width < 600,
                    },
                )
                cdp.call("Page.navigate", {"url": url})
                yield cdp
            finally:
                cdp.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            with suppress(OSError):  # none left
                os.killpg(proc.pid, signal.SIGKILL)


def _wait_for(cdp: CDPClient, js_expr: str, timeout: float = 8.0) -> object:
    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            val = cdp.eval(js_expr)
            if val:
                return val
            last_err = None
        except RuntimeError as exc:
            last_err = exc
        time.sleep(0.08)
    raise AssertionError(f"Timed out waiting for: {js_expr} (last error: {last_err})")


def test_cutroom_desktop_and_mobile_e2e(tmp_path: Path, chromium: str) -> None:
    # Build two shoots: one rich (2 versions, transcript, walkthrough, sketches) + one minimal single-MP4
    rich = tmp_path / "mvcc-demo"
    _make_mp4(rich / "cutroom" / "versions" / "v1.mp4", color="0x182028", duration=4.0)
    _make_two_part_mp4(rich / "mvcc-demo-60fps.mp4")
    (rich / "mvcc-demo.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nAccount two starts at five hundred.\n\n"
        "2\n00:00:02,000 --> 00:00:04,000\nTransaction thirteen writes four hundred.\n",
        encoding="utf-8",
    )
    (rich / "walkthrough.html").write_text("<html><body>walkthrough</body></html>", encoding="utf-8")
    _make_mp4(rich / "sketch-a" / "film" / "film.mp4", color="0x1D2832", duration=1.5)
    _make_mp4(rich / "sketch-b" / "film" / "film.mp4", color="0x2B2418", duration=1.5)
    _make_mp4(rich / "sketch-c" / "film" / "film.mp4", color="0x182D26", duration=1.5)
    (rich / "sketches.md").write_text(
        "# Sketches\n\n## Sketch a\n- Spine: Multi-version table\n- Length: 1.5 s\n\n"
        "## Sketch b\n- Spine: Horizontal timeline wall\n- Length: 1.5 s\n\n"
        "## Sketch c\n- Spine: Exclusion gates\n- Length: 1.5 s\n",
        encoding="utf-8",
    )

    minimal = tmp_path / "solo-clip"
    _make_mp4(minimal / "clip.mp4", color="0x1A1E24", duration=2.0)

    server = cutroom.CutroomServer(("127.0.0.1", 0), [tmp_path])
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"

    try:
        # 1. Desktop (1440x900) full review loop
        with _browser_session(chromium, f"{base}/", width=1440, height=900) as cdp:
            _wait_for(cdp, "document.querySelectorAll('.film-card').length === 2")
            fonts_ok = cdp.eval(
                "(async () => { await document.fonts.ready; return [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family); })()"
            )
            assert any("Geist" in f for f in fonts_ok), f"Expected Geist font loaded, got {fonts_ok}"

            # Open rich film from fleet
            cdp.eval("document.querySelector('.film-card[data-slug=\"mvcc-demo\"]').click()")
            _wait_for(cdp, "!document.getElementById('room-view').classList.contains('hidden') && document.getElementById('video-main').readyState >= 1")

            # Verify object permanence: right rail geometry stays fixed across playback & tabs
            rail_before = cdp.eval(
                "(() => { const r = document.getElementById('rail').getBoundingClientRect(); return {w: Math.round(r.width), x: Math.round(r.x), vis: getComputedStyle(document.getElementById('rail')).visibility}; })()"
            )
            assert rail_before["w"] == 396
            assert rail_before["vis"] == "visible"

            # Play via Space, check rail unchanged, pause via Space
            cdp.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', bubbles: true}))")
            time.sleep(0.25)
            rail_playing = cdp.eval(
                "(() => { const r = document.getElementById('rail').getBoundingClientRect(); return {w: Math.round(r.width), x: Math.round(r.x), vis: getComputedStyle(document.getElementById('rail')).visibility}; })()"
            )
            assert rail_playing == rail_before
            cdp.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', bubbles: true}))")

            # Frame step via '.' shortcut
            t_before = float(cdp.eval("document.getElementById('video-main').currentTime"))
            cdp.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: '.', bubbles: true}))")
            time.sleep(0.1)
            t_after = float(cdp.eval("document.getElementById('video-main').currentTime"))
            assert t_after > t_before

            # Change-diff track + '>' jump-to-change + 'B' compare slider wipe
            diff_visible = cdp.eval("!document.getElementById('diff-section').classList.contains('hidden')")
            assert diff_visible is True
            cdp.eval("document.getElementById('diff-next-btn').click()")
            time.sleep(0.1)
            cdp.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'b', bubbles: true}))")
            compare_on = cdp.eval(
                "document.getElementById('compare-toggle').getAttribute('aria-pressed') === 'true' && !document.getElementById('compare-overlay').classList.contains('hidden')"
            )
            assert compare_on is True
            # Drag compare wipe via pointer events
            cdp.eval(
                """(() => {
                    const frame = document.getElementById('player-frame').getBoundingClientRect();
                    const div = document.getElementById('wipe-divider');
                    div.dispatchEvent(new PointerEvent('pointerdown', {clientX: frame.left + frame.width * 0.5, clientY: frame.top + 100, pointerId: 1, bubbles: true}));
                    div.dispatchEvent(new PointerEvent('pointermove', {clientX: frame.left + frame.width * 0.35, clientY: frame.top + 100, pointerId: 1, bubbles: true}));
                    div.dispatchEvent(new PointerEvent('pointerup', {clientX: frame.left + frame.width * 0.35, clientY: frame.top + 100, pointerId: 1, bubbles: true}));
                })()"""
            )
            wipe_now = int(cdp.eval("Number(document.getElementById('wipe-divider').getAttribute('aria-valuenow'))"))
            assert 30 <= wipe_now <= 40
            # Turn compare off before drawing
            cdp.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'b', bubbles: true}))")

            # Freehand + arrow drawing on paused frame, undo/redo, + posting a note
            cdp.eval("document.getElementById('draw-tray-toggle').click()")
            cdp.eval(
                """(() => {
                    const c = document.getElementById('draw-canvas');
                    const r = c.getBoundingClientRect();
                    const pts = [[0.3, 0.3], [0.5, 0.28], [0.55, 0.52], [0.32, 0.55], [0.3, 0.3]];
                    c.dispatchEvent(new PointerEvent('pointerdown', {clientX: r.left + r.width * pts[0][0], clientY: r.top + r.height * pts[0][1], pointerId: 2, bubbles: true}));
                    for (let i = 1; i < pts.length; i++) {
                        c.dispatchEvent(new PointerEvent('pointermove', {clientX: r.left + r.width * pts[i][0], clientY: r.top + r.height * pts[i][1], pointerId: 2, bubbles: true}));
                    }
                    c.dispatchEvent(new PointerEvent('pointerup', {clientX: r.left + r.width * pts[pts.length - 1][0], clientY: r.top + r.height * pts[pts.length - 1][1], pointerId: 2, bubbles: true}));
                })()"""
            )
            cdp.eval("document.getElementById('draw-undo-btn').click()")
            cdp.eval("document.getElementById('draw-redo-btn').click()")
            cdp.eval("document.getElementById('note-input').value = 'Hold this frame a little longer.'")
            cdp.eval("document.getElementById('post-note-btn').click()")
            _wait_for(cdp, "document.querySelectorAll('.note-card').length === 1")
            shape_text = cdp.eval("document.querySelector('.note-card .shape-badge').textContent.trim()")
            assert shape_text == "1 shape"
            drawings = list((rich / "cutroom" / "drawings").glob("*.png"))
            assert len(drawings) == 1
            assert drawings[0].read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

            # Custom status popover & theme toggle work cleanly
            cdp.eval("document.getElementById('theme-toggle-room').click()")
            assert cdp.eval("document.documentElement.getAttribute('data-theme')") == "light"
            cdp.eval("document.getElementById('theme-toggle-room').click()")
            assert cdp.eval("document.documentElement.getAttribute('data-theme')") == "dark"

            # Decisions tab: pick b+c merge with guidance
            cdp.eval("document.getElementById('tab-btn-decisions').click()")
            _wait_for(cdp, "document.querySelectorAll('.decision-option').length === 3")
            cdp.eval("document.querySelector('.decision-option[data-option-id=\"b\"]').click()")
            cdp.eval("document.querySelector('.decision-option[data-option-id=\"c\"]').click()")
            cdp.eval(
                """(() => {
                    const ta = document.querySelector('.decision-guidance');
                    ta.value = 'Use B timeline backbone with C exclusion gates.';
                    ta.dispatchEvent(new Event('input', {bubbles: true}));
                    document.querySelector('.decision-card .btn-primary').click();
                })()"""
            )
            time.sleep(0.25)

            # Transcript tab: click cue & check active highlight
            cdp.eval("document.getElementById('tab-btn-transcript').click()")
            _wait_for(cdp, "document.querySelectorAll('.cue-row').length === 2")
            cdp.eval("document.querySelectorAll('.cue-row')[1].click()")
            time.sleep(0.15)
            assert float(cdp.eval("document.getElementById('video-main').currentTime")) >= 1.9

            # Explicit round gate: his-notes.md should NOT exist before clicking Feedback ready
            assert not (rich / "his-notes.md").exists()
            cdp.eval("document.getElementById('feedback-ready-btn').click()")
            _wait_for(cdp, "document.getElementById('status-select').value === 'feedback_ready'")
            assert (rich / "his-notes.md").is_file()
            md = (rich / "his-notes.md").read_text(encoding="utf-8")
            assert "Hold this frame a little longer." in md
            assert "Pick: `b+c`" in md
            assert "cutroom/drawings/" in md

            # Approve -> opens Delivery modal with 3 hero thumbnails
            cdp.eval("document.getElementById('approve-btn').click()")
            _wait_for(cdp, "!document.getElementById('delivery-modal').classList.contains('hidden')")
            thumb_count = int(cdp.eval("document.querySelectorAll('.delivery-thumb-img').length"))
            assert thumb_count == 3
            cdp.eval("document.getElementById('delivery-close-btn').click()")

            # Graceful degradation on minimal single-MP4 shoot
            cdp.eval("document.getElementById('back-fleet-btn').click()")
            _wait_for(cdp, "!document.getElementById('fleet-view').classList.contains('hidden')")
            cdp.eval("document.querySelector('.film-card[data-slug=\"solo-clip\"]').click()")
            _wait_for(cdp, "document.getElementById('room-title').textContent === 'Solo clip'")
            assert cdp.eval("document.getElementById('diff-section').classList.contains('hidden')") is True
            assert cdp.console_errors == [], f"Console errors on desktop: {cdp.console_errors}"

        # 2. Mobile (390x844) layout verification: zero horizontal overflow
        with _browser_session(chromium, f"{base}/film/mvcc-demo", width=390, height=844) as cdp:
            _wait_for(cdp, "document.getElementById('room-view')?.classList.contains('hidden') === false")
            time.sleep(0.2)
            overflow = int(cdp.eval("document.documentElement.scrollWidth - window.innerWidth"))
            assert overflow <= 1, f"Mobile horizontal overflow: {overflow}px"
            assert cdp.console_errors == [], f"Console errors on mobile: {cdp.console_errors}"
    finally:
        server.shutdown()
        server.server_close()
