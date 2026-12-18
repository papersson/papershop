"""Tests for the click-through HTML walkthrough compiler (`film.walkthrough`)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from film import cast, folder, story, walkthrough, words, writers
from film.pictures import stage

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
INC_FIXTURES = ROOT / "incremental" / "fixtures"
CLI_SCRIPT = ROOT / "script" / "film-walkthrough"

_DATA_RE = re.compile(
    r'<script id="walkthrough-data" type="application/json">(.*?)</script>',
    re.DOTALL,
)


def _extract_payload(html_text: str) -> dict[str, object]:
    match = _DATA_RE.search(html_text)
    assert match is not None, "missing walkthrough-data JSON script tag"
    raw = json.loads(match.group(1))
    assert isinstance(raw, dict)
    return raw


def _snapshot_tree(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


def test_compiles_real_fixtures_offline_readonly_and_valid_svg(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Real fixtures compile with zero LLM calls, zero TTS calls, valid SVGs, and zero writes to the film dir."""
    def _forbid(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("walkthrough must never invoke TTS or LLM writers")

    monkeypatch.setattr(words, "speak", _forbid)
    monkeypatch.setattr(writers, "ask", _forbid)
    monkeypatch.setattr(writers, "ask_timed", _forbid)

    for name, fixture_dir in (
        ("hash", FIXTURES / "hash"),
        ("closure", FIXTURES / "closure"),
        ("figure", INC_FIXTURES / "figure"),
    ):
        before = _snapshot_tree(fixture_dir)
        deck = walkthrough.compile_film(fixture_dir, granularity="sentence")
        assert _snapshot_tree(fixture_dir) == before, f"{name}: compiler mutated fixture directory"
        assert deck.steps, f"{name}: expected at least one step"
        assert deck.theme == "night"
        assert walkthrough._rel_luma(deck.palette.page_bg) < 0.15

        prev_frame_by_ch: dict[int, int] = {}
        for idx, step in enumerate(deck.steps):
            assert step.index == idx
            if step.chapter in prev_frame_by_ch:
                assert step.frame_index >= prev_frame_by_ch[step.chapter]
            prev_frame_by_ch[step.chapter] = step.frame_index
            root_el = ET.fromstring(step.svg)
            assert root_el.tag.endswith("svg")
            assert root_el.attrib.get("viewBox") == f"0 0 {stage.WIDTH} {stage.HEIGHT}"
            assert "width" not in root_el.attrib
            assert "height" not in root_el.attrib

        out = tmp_path / f"{name}.html"
        written = walkthrough.build_walkthrough(fixture_dir, out)
        assert written == out
        html_text = out.read_text(encoding="utf-8")
        assert "<!doctype html>" in html_text
        assert "@font-face" in html_text
        urls = set(re.findall(r"https?://[^\s\"'<>\\]+", html_text))
        assert urls <= {"http://www.w3.org/2000/svg"}, f"unexpected external URLs: {urls}"
        payload = _extract_payload(html_text)
        steps_json = payload["steps"]
        assert isinstance(steps_json, list)
        assert len(steps_json) == len(deck.steps)


def test_beat_granularity_and_title_cards_on_figure_fixture() -> None:
    """Figure fixture preserves `T` title cards, and beat granularity yields one step per beat plus cards."""
    fig_dir = INC_FIXTURES / "figure"
    sent_deck = walkthrough.compile_film(fig_dir, granularity="sentence")
    beat_deck = walkthrough.compile_film(fig_dir, granularity="beat")

    sent_cards = [s for s in sent_deck.steps if s.kind == "card"]
    beat_cards = [s for s in beat_deck.steps if s.kind == "card"]
    assert len(sent_cards) == 1
    assert len(beat_cards) == 1
    card = sent_cards[0]
    assert card.card_text == "Three questions, one answer"
    assert card.caption == ""
    assert card.beat_heading == ""
    assert "Three questions, one answer" in card.svg

    sent_non_cards = [s for s in sent_deck.steps if s.kind != "card"]
    beat_non_cards = [s for s in beat_deck.steps if s.kind != "card"]
    assert len(beat_non_cards) == 5
    assert len(beat_non_cards) < len(sent_non_cards)
    # Night film blends seamlessly into its own dark ground.
    assert sent_deck.palette.stage_seamless is True
    assert sent_deck.palette.page_bg == sent_deck.palette.stage_bg


def test_multi_chapter_and_single_chapter_filter() -> None:
    """Multi-chapter film compiles all chapters in order and supports `--chapter N` filtering."""
    five_dir = INC_FIXTURES / "five-chapter"
    full_beat = walkthrough.compile_film(five_dir, granularity="beat")
    assert len(full_beat.chapters) == 5
    chapters_seen = sorted({s.chapter for s in full_beat.steps})
    assert chapters_seen == [1, 2, 3, 4, 5]
    assert any(s.beat_heading for s in full_beat.steps)

    ch2_only = walkthrough.compile_film(five_dir, granularity="beat", only_chapter=2)
    assert len(ch2_only.chapters) == 1
    assert {s.chapter for s in ch2_only.steps} == {2}
    assert len(ch2_only.steps) < len(full_beat.steps)


def test_html_determinism_and_theme_contrast() -> None:
    """Repeated builds are byte-identical, and both `night` and `film` themes satisfy contrast floors."""
    hash_dir = FIXTURES / "hash"
    d1 = walkthrough.compile_film(hash_dir, granularity="beat", theme="night")
    d2 = walkthrough.compile_film(hash_dir, granularity="beat", theme="night")
    h1 = walkthrough.render_html(d1, embed_fonts=False)
    h2 = walkthrough.render_html(d2, embed_fonts=False)
    assert h1 == h2
    assert "@font-face" not in h1

    film_theme = walkthrough.compile_film(hash_dir, granularity="beat", theme="film")
    assert film_theme.palette.stage_seamless is True
    assert d1.palette.stage_seamless is False

    for deck in (d1, film_theme):
        p = deck.palette
        assert walkthrough._contrast(p.ink, p.page_bg) >= 7.0
        assert walkthrough._contrast(p.muted, p.page_bg) >= 4.5
        assert walkthrough._contrast(p.accent, p.page_bg) >= 4.5


def test_xss_and_script_breakout_escaping() -> None:
    """Hostile characters in titles, headings, and captions cannot break out of `<script>` or HTML."""
    evil = "</script><img src=x onerror=alert(1)>&\"'\u2028\u2029"
    look = cast.look(
        story.Plan(
            title=evil,
            rule="r",
            example="x",
            look="night | calm",
            cast={},
            code={},
            heads=(),
        )
    )
    step = walkthrough.WalkthroughStep(
        index=0,
        kind="sentence",
        chapter=1,
        chapter_title=evil,
        beat=0,
        beat_heading=evil,
        sentence=0,
        caption=evil,
        card_text="",
        settled_seconds=1.0,
        frame_index=30,
        svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080"><rect width="1920" height="1080" fill="#131519"/></svg>',
    )
    deck = walkthrough.WalkthroughDeck(
        title=evil,
        granularity="sentence",
        theme="night",
        look_name="night | calm",
        palette=walkthrough.resolve_palette(look, theme="night"),
        chapters=(evil,),
        steps=(step,),
    )
    rendered = walkthrough.render_html(deck, embed_fonts=False)
    # Exactly two script tags: JSON data tag + runtime script tag.
    assert rendered.count("</script>") == 2
    assert "<img src=x" not in rendered
    payload = _extract_payload(rendered)
    assert payload["title"] == evil
    steps_json = payload["steps"]
    assert isinstance(steps_json, list)
    assert isinstance(steps_json[0], dict)
    assert steps_json[0]["caption"] == evil
    assert steps_json[0]["beat_heading"] == evil


def test_placeholder_card_chapter_compiles(tmp_path: Path) -> None:
    """A film folder with a refused placeholder-card chapter compiles cleanly into a card step."""
    film_dir = tmp_path / "card_film"
    (film_dir / "cast").mkdir(parents=True)
    (film_dir / "plan.txt").write_text(
        "T Placeholder test\n"
        "R One sentence rule.\n"
        "X Example value 1.\n"
        "L night | calm\n"
        "C box_a | a plain box | body | idle, active | small\n"
        "C box_b | another plain box | body | idle, active | small\n"
        "H 1 A single chapter point. | term | opens: box_a | closes: box_b\n",
        encoding="utf-8",
    )
    (film_dir / "ch1.txt").write_text(
        "T Chapter 1 couldn't be drawn\nT A single chapter point.\n",
        encoding="utf-8",
    )
    folder.write_refused(
        film_dir,
        {
            1: folder.RefusedChapter(
                chapter=1,
                kind="placeholder_card",
                card="Chapter 1 couldn't be drawn\nA single chapter point.",
                refusals=(),
            )
        },
    )
    deck = walkthrough.compile_film(film_dir)
    assert len(deck.steps) == 1
    assert deck.steps[0].kind == "card"
    assert "Chapter 1" in deck.steps[0].svg


def test_cli_entry_point_script_and_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """`walkthrough.main`, `script/film-walkthrough`, and invalid inputs return expected exit codes."""
    out_py = tmp_path / "from-main.html"
    rc = walkthrough.main([str(FIXTURES / "hash"), "--out", str(out_py), "--granularity", "beat", "--no-embed-fonts"])
    assert rc == 0
    assert out_py.is_file()
    assert f"walkthrough {out_py}" in capsys.readouterr().out

    # Invalid inputs fail cleanly with exit code 1.
    assert walkthrough.main([str(tmp_path / "does-not-exist")]) == 1
    assert "film-walkthrough:" in capsys.readouterr().err

    assert walkthrough.main([str(FIXTURES / "hash"), "--out", str(tmp_path)]) == 1
    assert "directory" in capsys.readouterr().err

    assert walkthrough.main([str(FIXTURES / "hash"), "--chapter", "99"]) == 1
    assert "chapters 1 to 1" in capsys.readouterr().err

    # Executable wrapper script works end-to-end.
    out_sh = tmp_path / "from-script.html"
    proc = subprocess.run(
        [str(CLI_SCRIPT), str(FIXTURES / "hash"), "--out", str(out_sh), "--granularity", "beat"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert out_sh.is_file()
    assert out_sh.read_text(encoding="utf-8").startswith("<!doctype html>")


def test_browser_interaction_responsive_and_spatial_permanence(tmp_path: Path) -> None:
    """Headless Chromium verifies navigation, hash sync, zero overflow, and pixel-locked stage on desktop & phone."""
    chrome = shutil.which("chromium") or shutil.which("google-chrome")
    if chrome is None:
        pytest.skip("no chromium binary on PATH")

    from tests.review_browser import CDPClient

    out_html = tmp_path / "figure.html"
    walkthrough.build_walkthrough(INC_FIXTURES / "figure", out_html, granularity="sentence")

    import socket
    import time
    import urllib.request

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])

    profile = tmp_path / "chrome-profile"
    proc = subprocess.Popen(
        [
            chrome,
            "--headless=new",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-gpu",
            "--no-sandbox",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ws_url: str | None = None
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1) as resp:
                    pages = json.loads(resp.read().decode())
                for page in pages:
                    if page.get("type") == "page" and "webSocketDebuggerUrl" in page:
                        ws_url = str(page["webSocketDebuggerUrl"])
                        break
                if ws_url is not None:
                    break
            except Exception:
                time.sleep(0.1)
        assert ws_url is not None, "headless Chromium did not expose a debug page"

        cdp = CDPClient(ws_url)
        try:
            cdp.call("Page.enable")
            cdp.call("Runtime.enable")
            for width, height in ((1280, 728), (390, 844)):
                cdp.console_errors.clear()
                cdp.call(
                    "Emulation.setDeviceMetricsOverride",
                    {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": width < 500},
                )
                cdp.call("Page.navigate", {"url": out_html.resolve().as_uri()})
                time.sleep(0.35)
                cdp.eval("document.fonts.ready")

                stage_boxes: set[tuple[int, int, int, int]] = set()
                next_boxes: set[tuple[int, int]] = set()
                total = int(cdp.eval("JSON.parse(document.getElementById('walkthrough-data').textContent).steps.length"))
                assert total == 14

                for idx in range(total):
                    if idx > 0:
                        cdp.eval("document.getElementById('next').click()")
                    state = cdp.eval(
                        """(() => {
                          const s = document.getElementById('stage').getBoundingClientRect();
                          const n = document.getElementById('next').getBoundingClientRect();
                          return {
                            step: Number(document.body.dataset.step),
                            hOver: document.documentElement.scrollWidth - window.innerWidth,
                            vOver: document.documentElement.scrollHeight - window.innerHeight,
                            stage: [Math.round(s.x), Math.round(s.y), Math.round(s.width), Math.round(s.height)],
                            next: [Math.round(n.x), Math.round(n.y)],
                            svgOk: !!document.querySelector('#stage svg'),
                            hash: location.hash,
                          };
                        })()"""
                    )
                    assert state["step"] == idx + 1
                    assert state["hOver"] <= 0
                    assert state["vOver"] <= 0
                    assert state["svgOk"] is True
                    assert state["hash"] == ("" if idx == 0 else f"#step={idx + 1}")
                    stage_boxes.add(tuple(state["stage"]))
                    next_boxes.add(tuple(state["next"]))

                assert len(stage_boxes) == 1, f"{width}x{height}: stage shifted across steps: {stage_boxes}"
                assert len(next_boxes) == 1, f"{width}x{height}: controls shifted across steps: {next_boxes}"

                # Keyboard navigation works (ArrowLeft, ArrowRight, Home, Space).
                cdp.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowLeft', bubbles: true}))")
                assert cdp.eval("Number(document.body.dataset.step)") == total - 1
                cdp.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Home', bubbles: true}))")
                assert cdp.eval("Number(document.body.dataset.step)") == 1
                cdp.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', bubbles: true}))")
                assert cdp.eval("Number(document.body.dataset.step)") == 2
                assert not cdp.console_errors, f"console errors at {width}x{height}: {cdp.console_errors}"
        finally:
            cdp.sock.close()
    finally:
        proc.kill()
        proc.wait()


def test_procedural_scene_walkthrough_clip_scoping_grid_and_sandbox(tmp_path: Path) -> None:
    """Procedural cast/<id>.py scenes compile into walkthrough HTML with per-step `<clipPath>`
    ID scoping, `Play all` + 4-column `Grid` controls, >= 5:1 muted contrast, and optional sandbox embed."""
    film_dir = tmp_path / "proc_wt"
    (film_dir / "cast").mkdir(parents=True)
    (film_dir / "floor.txt").write_text("48\n", encoding="utf-8")
    (film_dir / "cast" / "mvcc.py").write_text(
        '''
from film import ui

CUES = ("wipe",)

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    p = ui.prog(t, cues["wipe"], 0.3, ui.EASE_OUT_EXPO)
    body = "\\n".join([
        ui.surface_box(320, 220, 1280, 600, rx=14, fill=pal.surface_1, ring=pal.ring_default),
        ui.wipe_group("vac_clip", ui.text_el(400, 420, "Vacuum wipe", 48, pal.positive), 380, 340, 600, 120, p=max(0.25, p)),
    ])
    return ui.svg_doc(body, ground=pal.ground)
''',
        encoding="utf-8",
    )
    (film_dir / "cast" / "mvcc_sandbox.html").write_text(
        '<div id="custom-mvcc-sandbox">Interactive MVCC Sandbox</div>',
        encoding="utf-8",
    )
    (film_dir / "plan.txt").write_text(
        "T Procedural walkthrough\n"
        "R Snapshot boundary keeps readers consistent.\n"
        "X Account 2 holds 500 across the wipe.\n"
        "L matte | calm\n"
        "F mvcc | procedural MVCC timeline\n"
        "H 1 Show the snapshot wipe | | opens: ledger | closes: wipe\n",
        encoding="utf-8",
    )
    (film_dir / "ch1.txt").write_text(
        "B First beat | F mvcc\n"
        "S Procedural walkthrough sets up the ledger.\n"
        "> mvcc.cue wipe @Procedural\n"
        "\n"
        "B Second beat | F mvcc\n"
        "S Second step runs the vacuum wipe.\n"
        "> mvcc.cue wipe @Second\n"
        "\n"
        "B Third beat | F mvcc\n"
        "S Third step confirms the snapshot stays clean.\n"
        "> mvcc.cue wipe @Third\n",
        encoding="utf-8",
    )

    out_html = walkthrough.build_walkthrough(film_dir, embed_fonts=False)
    html_text = out_html.read_text(encoding="utf-8")
    payload = _extract_payload(html_text)
    steps = payload["steps"]
    assert isinstance(steps, list) and len(steps) == 3

    # Per-step `<clipPath>` IDs are uniquely scoped so simultaneous grid rendering never collides.
    assert 'id="wt_s0_vac_clip"' in steps[0]["svg"]
    assert 'url(#wt_s0_vac_clip)' in steps[0]["svg"]
    assert 'id="wt_s1_vac_clip"' in steps[1]["svg"]
    assert 'url(#wt_s1_vac_clip)' in steps[1]["svg"]

    # Dark-shell toolbar controls, light-table grid, dark scrollbar, and optional sandbox tab are present.
    assert 'id="play-toggle"' in html_text
    assert 'id="grid-toggle"' in html_text
    assert 'id="grid-view"' in html_text
    assert 'id="sandbox-toggle"' in html_text
    assert 'id="custom-mvcc-sandbox"' in html_text
    assert "scrollbar-color:" in html_text

    # Muted contrast on matte dark ground satisfies >= 5:1 floor.
    deck = walkthrough.compile_film(film_dir)
    assert walkthrough._contrast(deck.palette.muted, deck.palette.page_bg) >= 5.0
