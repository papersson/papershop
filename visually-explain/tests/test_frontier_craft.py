"""Tests for frontier visual craft, anti-slop enforcement, Emil motion curves, 60 fps, grayscale sheets, and CC0 contact sounds."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from film import cast, figure, lint, sound, story, words
from film.pictures import figure as pic_figure, frames, stage


def _night_look() -> cast.Look:
    return cast.look(story.Plan("MVCC", "r", "x", "night | #0B0B0D | #EDEDEF | #5E9EFF | #E56B6F | #8A8F98", {}, {}, ()))


def _svg(body: str) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080">{body}</svg>'


def _seen_for(svg_text: str, look: cast.Look | None = None) -> lint.Seen:
    from film.direction import Show
    lk = look or _night_look()
    fig = figure.parse("board", "account ledger", svg_text, lk, text_min=stage.FLOOR)
    plan = story.Plan(
        "Snapshot visibility",
        "One sentence.",
        "Account 2 starts at $500 and tx 13 writes $400.",
        f"night | {lk.colours['paper']} | {lk.colours['ink']} | {lk.colours['accent']} | {lk.colours['accent2']} | {lk.colours['muted']}",
        {},
        {},
        (story.Head(1, "Show the ledger", (), "blank", "ledger"),),
        figures={"board": fig},
    )
    sent = story.Sentence(
        "Transaction twelve reads account two.",
        ("Transaction", "twelve", "reads", "account", "two"),
        (),
        (Show("board", ("card",), cue=2),),
        0,
    )
    ch = story.Chapter(1, ("Show the ledger",), (sent,), figures=("board",))
    sp = [words.Spoken(np.zeros(words.RATE, np.float32), (0.0, 0.2, 0.4, 0.6, 0.8), (0.18, 0.38, 0.58, 0.78, 0.98))]
    tl = stage.stage(ch, plan, {}, sp, lk, text_min=stage.FLOOR, allow_shortfall=True)
    return lint.Seen(plan, ch, tl, {}, 0.0, sp, words.LOCAL, text_min=stage.FLOOR)


def test_surface_tokens_and_gradient_refusal() -> None:
    look = _night_look()
    for tok in cast.SURFACE_TOKENS:
        assert tok in look.colours
        assert look.colours[tok].startswith("#") and len(look.colours[tok]) == 7

    # Flat stepped dark surfaces ascend gently in luminance from paper.
    luma = lambda hx: stage._luma(hx)
    assert luma(look.colours["paper"]) < luma(look.colours["surface"]) < luma(look.colours["surface2"]) < luma(look.colours["surface3"])
    assert cast._contrast(look.colours["positive"], look.colours["paper"]) >= 4.5

    # Clean card using new surface + ring + positive tokens parses cleanly.
    clean = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="420" rx="16" fill="surface" stroke="ring" stroke-width="1"/>'
        '<rect x="144" y="220" width="712" height="120" rx="10" fill="surface2" stroke="ring" stroke-width="1"/>'
        '<circle cx="176" cy="280" r="8" fill="positive"/>'
        '<text x="200" y="294" font-family="Geist" font-size="48" fill="ink">Committed row</text>'
        '</g>'
    )
    fig = figure.parse("board", "ledger", clean, look, text_min=stage.FLOOR)
    assert "card" in fig.parts

    # Gradients and filters are refused outright.
    with pytest.raises(story.Refusal) as grad_err:
        figure.parse(
            "board",
            "ledger",
            _svg(
                '<defs><linearGradient id="g"><stop offset="0" stop-color="accent"/></linearGradient></defs>'
                '<rect id="card" x="120" y="140" width="500" height="300" fill="url(#g)"/>'
            ),
            look,
            text_min=stage.FLOOR,
        )
    assert any("gradients and glows are disallowed" in item.reason for item in grad_err.value.items)

    with pytest.raises(story.Refusal) as filt_err:
        figure.parse(
            "board",
            "ledger",
            _svg('<defs><filter id="glow"/></defs><rect id="card" x="120" y="140" width="500" height="300" fill="surface"/>'),
            look,
            text_min=stage.FLOOR,
        )
    assert any("filter" in item.reason and "disallowed" in item.reason for item in filt_err.value.items)


def test_figure_craft_lint_flags_saturated_container_stroke() -> None:
    neon_border = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="600" height="320" rx="14" fill="surface" stroke="accent" stroke-width="2"/>'
        '<text x="160" y="260" font-family="Geist" font-size="48" fill="ink">Account balance</text>'
        '</g>'
    )
    findings = lint.figure_craft([_seen_for(neon_border)])
    assert any("uses saturated stroke=" in f["says"] for f in findings)

    clean = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="600" height="320" rx="14" fill="surface" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="260" font-family="Geist" font-size="48" fill="ink">Account balance</text>'
        '</g>'
    )
    clean_findings = lint.figure_craft([_seen_for(clean)])
    assert not any("uses saturated stroke=" in f["says"] for f in clean_findings)


def test_figure_craft_lint_flags_pill_badges_and_nested_radii() -> None:
    slop = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="700" height="420" rx="16" fill="surface" stroke="ring" stroke-width="1"/>'
        '<rect x="148" y="180" width="644" height="220" rx="16" fill="surface2" stroke="ring" stroke-width="1"/>'
        '<rect x="172" y="204" width="210" height="58" rx="29" fill="surface3" stroke="ring" stroke-width="1"/>'
        '<text x="200" y="248" font-family="Geist" font-size="48" fill="ink">Active</text>'
        '</g>'
    )
    findings = lint.figure_craft([_seen_for(slop)])
    msgs = [f["says"] for f in findings]
    assert any("pill badge" in m for m in msgs)
    assert any("nested rect" in m for m in msgs)


def test_figure_refuses_left_edge_accent_strip() -> None:
    look = _night_look()
    bad = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="640" height="220" rx="12" fill="surface" stroke="ring" stroke-width="1"/>'
        '<rect x="120" y="140" width="4" height="220" rx="2" fill="accent"/>'
        '<text x="160" y="260" font-family="Geist" font-size="48" fill="ink">Transaction row</text>'
        '</g>'
    )
    with pytest.raises(story.Refusal) as err:
        figure.parse("board", "ledger", bad, look, text_min=stage.FLOOR)
    assert any("narrow vertical accent strip" in item.reason for item in err.value.items)


def test_figure_refuses_slop_separators_and_allows_dot_product() -> None:
    look = _night_look()
    bad_middot = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="200" rx="12" fill="surface" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="250" font-family="Geist" font-size="48" fill="ink">Tx 12 \u00b7 Active</text>'
        '</g>'
    )
    with pytest.raises(story.Refusal) as err_mid:
        figure.parse("board", "ledger", bad_middot, look, text_min=stage.FLOOR)
    assert any("middot or em-dash" in item.reason for item in err_mid.value.items)

    bad_emdash = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="200" rx="12" fill="surface" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="250" font-family="Geist" font-size="48" fill="ink">Snapshot \u2014 live</text>'
        '</g>'
    )
    with pytest.raises(story.Refusal) as err_em:
        figure.parse("board", "ledger", bad_emdash, look, text_min=stage.FLOOR)
    assert any("middot or em-dash" in item.reason for item in err_em.value.items)

    # Unspaced math dot products stay allowed.
    math_dot = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="600" height="200" rx="12" fill="surface" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="250" font-family="Geist Mono" font-size="48" fill="ink">query\u00b7A</text>'
        '</g>'
    )
    fig = figure.parse("board", "math", math_dot, look, text_min=stage.FLOOR)
    assert "card" in fig.parts


def test_automatic_display_tracking_in_measurement_and_render() -> None:
    look = _night_look()
    assert figure.tracking_for("Geist", 56.0) < -1.0
    assert figure.tracking_for("Geist", 32.0) < -0.4
    assert figure.tracking_for("Geist", 24.0) < -0.1
    assert figure.tracking_for("Geist", 18.0) == 0.0
    assert figure.tracking_for("Geist Mono", 56.0) == 0.0

    svg_text = _svg(
        '<g id="card">'
        '<text x="120" y="220" font-family="Geist" font-size="56" fill="ink">Snapshot wall</text>'
        '<text x="120" y="340" font-family="Geist Mono" font-size="48" fill="ink">SELECT 500</text>'
        '</g>'
    )
    fig = figure.parse("board", "ledger", svg_text, look, text_min=stage.FLOOR)
    tr = pic_figure.tracks(fig, (), look.quiet)
    rendered = pic_figure.draw(fig, tr, look, 1.0, carry=False)
    assert 'letter-spacing="-1.57"' in rendered
    # Mono text keeps zero tracking (no letter-spacing attribute).
    mono_part = rendered.split("SELECT 500")[0].rsplit("<text", 1)[1]
    assert "letter-spacing=" not in mono_part


def test_emil_motion_curves_monotonic_and_distinct() -> None:
    xs = [k / 100.0 for k in range(101)]
    for curve in (stage.ease_out_expo, stage.ease_in_out_cubic, stage.ease_drawer):
        ys = [curve(x) for x in xs]
        assert ys[0] == 0.0 and ys[-1] == 1.0
        assert all(0.0 <= y <= 1.0 for y in ys)
        assert all(ys[i] <= ys[i + 1] + 1e-12 for i in range(len(ys) - 1))

    # ease-out-expo front-loads motion strongly compared to ease-in-out-cubic.
    assert stage.ease_out_expo(0.25) > 0.75
    assert stage.ease_in_out_cubic(0.25) < 0.20
    assert 0.50 <= stage.ease_in_out_cubic(0.5) <= 0.53

    # Verify optical-center scale(0.965 -> 1.0) applies mid-.show and disappears once landed.
    look = _night_look()
    svg_text = _svg(
        '<g id="card" data-hidden="1">'
        '<rect x="120" y="140" width="600" height="240" rx="12" fill="surface" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="270" font-family="Geist" font-size="48" fill="ink">Visible row</text>'
        '</g>'
    )
    seen = _seen_for(svg_text, look)
    tl = seen.tl
    assert isinstance(tl, pic_figure.Timeline)
    # Sentence starts at LEAD_IN (0.6 s), cue=2 is at 1.0 s, .show lasts ENTER (0.45 s) -> mid at 1.1 s, landed at 1.6 s.
    mid_svg = stage.frame(tl, {}, round(1.1 * stage.FPS))
    landed_svg = stage.frame(tl, {}, round(1.6 * stage.FPS))
    assert "matrix(" in mid_svg  # optical-center scale active during reveal
    assert "matrix(" not in landed_svg  # zero residual transform once settled


def test_cc0_contact_sounds_voice_carved_and_silent_by_default() -> None:
    assert sound.ENTER_FILE.is_file()
    assert sound.CLICK_FILE.is_file()
    prov = json.loads((sound.CONTACT_DIR / "provenance.json").read_text(encoding="utf-8"))
    assert all(item["license"] == "CC0-1.0" for item in prov["sounds"])

    # High-pass + voice-band carve attenuates sub-bass and 2.4 kHz presence band.
    t = np.arange(sound.RATE) / sound.RATE
    rumble = np.sin(2.0 * np.pi * 30.0 * t)
    presence = np.sin(2.0 * np.pi * 2400.0 * t)
    carved_rumble = sound.highpass_and_carve_voice(rumble)
    carved_presence = sound.highpass_and_carve_voice(presence)
    assert np.sqrt(np.mean(carved_rumble ** 2)) < 0.25 * np.sqrt(np.mean(rumble ** 2))
    assert np.sqrt(np.mean(carved_presence ** 2)) < 0.80 * np.sqrt(np.mean(presence ** 2))

    # Default timeline with no keys/enters/clicks stays strictly silent in FX.
    look = _night_look()
    spoken = [words.Spoken(np.zeros(sound.RATE, np.float32), (0.0,), (1.0,))]
    tl_plain = stage.Timeline(2.0, ((0.2, 1.2),), (), look, ())
    _, fx_plain = sound.track(tl_plain, spoken)
    assert float(np.max(np.abs(fx_plain))) == 0.0

    # Opt-in enters and clicks render cleanly inside true-peak ceiling.
    tl_contact = stage.Timeline(2.0, ((0.2, 1.2),), (), look, (), enters=(0.5,), clicks=(1.4,))
    mix, fx_contact = sound.track(tl_contact, spoken)
    assert float(np.max(np.abs(fx_contact))) > 0.05
    assert sound.true_peak(mix) <= sound.CEILING + 1e-6


def test_60fps_alignment_and_render(tmp_path: Path) -> None:
    assert frames.align_frames(30) == 32
    assert frames.align_frames(60) == 64
    assert frames.samples_per_frame(60) == 400
    assert frames.segment_frames(60) == 120

    look = _night_look()
    dur = 64 / 60  # exact ALIGN(60) duration == 32/30 s
    tl60 = stage.Timeline(dur, ((0.1, 0.5),), (), look, (), fps=60)
    assert frames.frame_count(tl60) == 64

    out_mp4 = tmp_path / "ch60.mp4"
    frames.render(tl60, {}, out_mp4)
    assert out_mp4.is_file() and out_mp4.stat().st_size > 0
    probe = subprocess.check_output(
        [
            frames.tool_path("ffprobe"),
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=r_frame_rate,nb_frames",
            "-of", "csv=p=0",
            str(out_mp4),
        ],
        text=True,
    ).strip()
    assert "60/1" in probe
    assert "64" in probe

    # fps.txt round-trip
    (tmp_path / stage.FPS_FILE).write_text("60\n", encoding="utf-8")
    assert stage.read_fps(tmp_path) == 60
    (tmp_path / stage.FPS_FILE).write_text("45\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not supported"):
        stage.read_fps(tmp_path)


def test_grayscale_sheet_renders_luminance_png(tmp_path: Path) -> None:
    look = _night_look()
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
        f'<rect width="1920" height="1080" fill="{look.colours["paper"]}"/>'
        f'<rect x="200" y="200" width="600" height="300" rx="12" fill="{look.colours["accent"]}"/>'
        f'</svg>'
    )
    out = tmp_path / "sheet-gray.png"
    frames.sheet([svg], 1, out, grayscale=True)
    assert out.is_file() and out.stat().st_size > 0
    pix_fmt = subprocess.check_output(
        [
            frames.tool_path("ffprobe"),
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=pix_fmt",
            "-of", "csv=p=0",
            str(out),
        ],
        text=True,
    ).strip()
    assert pix_fmt == "gray"


def test_strict_craft_false_allows_scoring_legacy_middots_and_left_strips() -> None:
    """`strict_craft=False` lets `film score` load pre-0.5.0 folders and report craft tells as `figure` findings."""
    look = _night_look()
    legacy_svg = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="220" rx="12" fill="surface" stroke="ring" stroke-width="1"/>'
        '<rect x="120" y="140" width="4" height="220" rx="2" fill="accent"/>'
        '<text x="160" y="260" font-family="Geist" font-size="48" fill="ink">Tx 12 \u00b7 Active</text>'
        '</g>'
    )
    # Default strict parsing still refuses both.
    with pytest.raises(story.Refusal):
        figure.parse("board", "ledger", legacy_svg, look, text_min=stage.FLOOR)

    # Non-strict parsing succeeds and `lint.figure_craft` reports both tells under `figure`.
    fig = figure.parse("board", "ledger", legacy_svg, look, text_min=stage.FLOOR, strict_craft=False)
    from film.direction import Show
    plan = story.Plan(
        "Snapshot visibility",
        "One sentence.",
        "Account 2 starts at $500 and tx 13 writes $400.",
        f"night | {look.colours['paper']} | {look.colours['ink']} | {look.colours['accent']} | {look.colours['accent2']} | {look.colours['muted']}",
        {},
        {},
        (story.Head(1, "Show the ledger", (), "blank", "ledger"),),
        figures={"board": fig},
    )
    sent = story.Sentence(
        "Transaction twelve reads account two.",
        ("Transaction", "twelve", "reads", "account", "two"),
        (),
        (Show("board", ("card",), cue=2),),
        0,
    )
    ch = story.Chapter(1, ("Show the ledger",), (sent,), figures=("board",))
    sp = [words.Spoken(np.zeros(words.RATE, np.float32), (0.0, 0.2, 0.4, 0.6, 0.8), (0.18, 0.38, 0.58, 0.78, 0.98))]
    tl = stage.stage(ch, plan, {}, sp, look, text_min=stage.FLOOR, allow_shortfall=True)
    seen = lint.Seen(plan, ch, tl, {}, 0.0, sp, words.LOCAL, text_min=stage.FLOOR)
    findings = lint.figure_craft([seen])
    msgs = [f["says"] for f in findings]
    assert any("narrow vertical accent strip" in m for m in msgs)
    assert any("middot or em-dash" in m for m in msgs)
